"""Build ``kb_chunks`` from knowledge-base Markdown files (ADR-066 sections 6.3 and 6.4).

Command line::

    python -m src.api.services.kb.ingest --check DIR [--per-site]
    python -m src.api.services.kb.ingest --print-hash FILE
    python -m src.api.services.kb.ingest --source-dir DIR --embedder NAME \\
        [--tenant-id T [--greenhouse-id G]] [--dry-run]

The files are the source of truth for shared content. A run validates every
file first and writes nothing when one is invalid; then, in one transaction, it
inserts new chunks, rewrites changed ones (by ``content_hash``), leaves unchanged
ones alone, and retires chunks of the run's collections that no file holds any
more. Only shared chunks are embedded; per-site chunks never are (section 6.4).
A run is a deliberate step by a person, never part of API start.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.kb.chunk_format import (
    OPERATOR_VERDICTS_COLLECTION,
    PER_SITE_COLLECTIONS,
    SHARED_COLLECTIONS,
    Chunk,
    KbFormatError,
    content_hash,
    parse_file,
    review_hash,
    text_hash,
    validate,
)
from src.api.services.kb.embedder import Embedder, KbConfigError, get_embedder
from src.db.models import KB_EMBEDDING_DIM, KbChunk, KbChunkReview

# Files in a knowledge-base directory that describe it and hold no chunks.
SKIPPED_FILE_NAMES: frozenset[str] = frozenset({"README.md", "SOURCES.md"})
SHARED_SCOPE_KEY = "shared"
# A page decision reset by ingest is recorded under this reviewer (ADR-066 section 15.4).
INGEST_REVIEWER_ID = "ingest"
INGEST_RESET_ACTION = "ingest_reset"
UNREVIEWED = "unreviewed"


@dataclass
class IngestReport:
    files: int = 0
    chunks: int = 0
    added: int = 0
    changed: int = 0
    unchanged: int = 0
    retired: int = 0
    embedded: int = 0
    unreviewed: int = 0
    stale_reviews: int = 0
    unchecked_licence: int = 0
    reviews_reset: int = 0
    dry_run: bool = False

    def render(self) -> str:
        head = "dry run, nothing written" if self.dry_run else "committed"
        body = " ".join(f"{key}={value}" for key, value in asdict(self).items() if key != "dry_run")
        return f"kb ingest ({head}): {body}"


@dataclass(frozen=True)
class LoadedFile:
    source_path: str  # relative to the source directory, POSIX separators
    chunks: tuple[Chunk, ...]


def _kb_files(source_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in source_dir.rglob("*.md")
        if path.is_file() and path.name not in SKIPPED_FILE_NAMES
    )


def load_directory(source_dir: Path | str, *, per_site: bool) -> list[LoadedFile]:
    """Parse and validate every knowledge-base file under ``source_dir``.

    Raises ``KbFormatError`` on the first invalid file, and on a chunk id that two
    files of the directory produce.
    """
    source_dir = Path(source_dir)
    if not source_dir.is_dir():
        raise KbConfigError(f"{source_dir} is not a directory")
    loaded: list[LoadedFile] = []
    seen: dict[str, str] = {}
    for path in _kb_files(source_dir):
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise KbFormatError(str(path), "not_utf8", str(exc)) from None
        chunks = validate(parse_file(text, path), per_site=per_site)
        for chunk in chunks:
            if chunk.chunk_id in seen:
                raise KbFormatError(
                    str(path),
                    "duplicate_chunk_id",
                    f"{chunk.chunk_id!r} is also produced by {seen[chunk.chunk_id]}",
                )
            seen[chunk.chunk_id] = str(path)
        loaded.append(
            LoadedFile(source_path=path.relative_to(source_dir).as_posix(), chunks=tuple(chunks))
        )
    return loaded


def scope_of(tenant_id: Optional[str], greenhouse_id: Optional[str]) -> tuple[str, bool]:
    """Return ``(scope_key, per_site)`` for an ingest run."""
    if greenhouse_id is not None and tenant_id is None:
        raise KbConfigError("a greenhouse_id needs a tenant_id")
    if tenant_id is None:
        return SHARED_SCOPE_KEY, False
    if not tenant_id or "|" in tenant_id:
        raise KbConfigError(f"tenant_id {tenant_id!r} is empty or holds '|'")
    if greenhouse_id is None:
        return f"t:{tenant_id}", True
    if not greenhouse_id:
        raise KbConfigError("greenhouse_id is empty")
    return f"t:{tenant_id}|g:{greenhouse_id}", True


def _embedding_text(chunk: Chunk) -> str:
    return f"{chunk.title}\n\n{chunk.body}"


def _write_content(
    row: KbChunk, chunk: Chunk, c_hash: str, source_path: str, now: datetime.datetime
) -> None:
    row.collection = chunk.collection
    row.title = chunk.title
    row.body = chunk.body
    row.source = chunk.source
    row.licence = chunk.licence
    row.licence_status = chunk.licence_status
    row.text_origin = chunk.text_origin
    row.language = chunk.language
    row.crop = chunk.crop
    row.stage = chunk.stage
    row.detector = chunk.detector
    row.sensor_type = chunk.sensor_type
    row.version = chunk.version
    row.review_status = chunk.review_status
    row.reviewed_by = chunk.reviewed_by
    row.review_date = chunk.review_date
    row.stale_review = chunk.stale_review
    row.content_hash = c_hash
    row.text_hash = text_hash(chunk)
    row.source_path = source_path
    row.retired_at = None
    row.updated_at = now


def _rewrite_changed(
    session: AsyncSession,
    row: KbChunk,
    chunk: Chunk,
    c_hash: str,
    source_path: str,
    now: datetime.datetime,
) -> bool:
    """Rewrite a row whose content_hash differs; honour a page decision (ADR-066 section 15.4).

    - ``reviewed_text_hash`` NULL: the file's state applies, as KB-2 built it.
    - ``reviewed_text_hash`` equal to the new text_hash: every content column is
      rewritten from the file except the review columns, which keep their values.
    - ``reviewed_text_hash`` different: the file's state applies, the page decision
      is dropped (``reviewed_text_hash`` NULL, ``stale_review`` set when the result
      is unreviewed) and one ``ingest_reset`` record is inserted in the run's
      transaction. Returns True only in this case.
    """
    decided_on = row.reviewed_text_hash
    new_text_hash = text_hash(chunk)
    if decided_on is None:
        _write_content(row, chunk, c_hash, source_path, now)
        return False
    if decided_on == new_text_hash:
        kept = (row.review_status, row.reviewed_by, row.review_date, row.stale_review)
        _write_content(row, chunk, c_hash, source_path, now)
        row.review_status, row.reviewed_by, row.review_date, row.stale_review = kept
        row.reviewed_text_hash = decided_on
        return False
    previous_status = row.review_status
    _write_content(row, chunk, c_hash, source_path, now)
    row.reviewed_text_hash = None
    if row.review_status == UNREVIEWED:
        row.stale_review = True
    session.add(
        KbChunkReview(
            chunk_row_id=row.id,
            scope_key=row.scope_key,
            chunk_id=row.chunk_id,
            chunk_version=row.version,
            text_hash=new_text_hash,
            action=INGEST_RESET_ACTION,
            previous_status=previous_status,
            new_status=row.review_status,
            reviewer_id=INGEST_REVIEWER_ID,
            created_at=now,
        )
    )
    return True


async def ingest_directory(
    session: AsyncSession,
    source_dir: Path | str,
    *,
    embedder: Embedder,
    tenant_id: Optional[str] = None,
    greenhouse_id: Optional[str] = None,
    dry_run: bool = False,
) -> IngestReport:
    """Bring the rows of one scope in line with the files under ``source_dir``.

    ``tenant_id`` None is the shared scope; with a tenant the run is per-site and
    validates files as such. Everything is validated before the first write; the
    run is one transaction, committed unless ``dry_run``, which rolls back and
    calls no embedder (``embedded`` then counts what would be embedded).

    On an error (``Exception``) the session is rolled back and the error is
    re-raised. On a cancel or an interrupt (``CancelledError``,
    ``KeyboardInterrupt``, ``SystemExit``) the function awaits nothing more:
    nothing is committed, and the session's owner discards the transaction when
    it closes or rolls back the session (ADR-067 D8).
    """
    scope_key, per_site = scope_of(tenant_id, greenhouse_id)
    if not per_site and embedder.dim != KB_EMBEDDING_DIM:
        raise KbConfigError(
            f"embedder {embedder.model_id!r} has dim {embedder.dim}, kb_chunks holds {KB_EMBEDDING_DIM}"
        )
    files = load_directory(source_dir, per_site=per_site)

    report = IngestReport(dry_run=dry_run, files=len(files))
    handled = PER_SITE_COLLECTIONS if per_site else SHARED_COLLECTIONS
    now = datetime.datetime.now(datetime.timezone.utc)

    try:
        scope_filter = [
            KbChunk.scope_key == scope_key,
            KbChunk.tenant_id.is_(None) if tenant_id is None else KbChunk.tenant_id == tenant_id,
            (
                KbChunk.greenhouse_id.is_(None)
                if greenhouse_id is None
                else KbChunk.greenhouse_id == greenhouse_id
            ),
        ]
        existing_rows = list((await session.scalars(select(KbChunk).where(*scope_filter))).all())
        existing = {row.chunk_id: row for row in existing_rows}

        run_ids: set[str] = set()
        to_embed: list[tuple[KbChunk, str]] = []
        for loaded in files:
            for chunk in loaded.chunks:
                report.chunks += 1
                run_ids.add(chunk.chunk_id)
                if chunk.review_status == "unreviewed":
                    report.unreviewed += 1
                if chunk.stale_review:
                    report.stale_reviews += 1
                if chunk.licence_status == "unchecked":
                    report.unchecked_licence += 1

                c_hash = content_hash(chunk)
                row = existing.get(chunk.chunk_id)
                content_written = True
                if row is None:
                    row = KbChunk(
                        scope_key=scope_key,
                        chunk_id=chunk.chunk_id,
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        stale_review=False,
                    )
                    _write_content(row, chunk, c_hash, loaded.source_path, now)
                    session.add(row)
                    report.added += 1
                elif row.content_hash == c_hash:
                    content_written = False
                    if row.retired_at is not None:
                        row.retired_at = None
                        row.updated_at = now
                        report.changed += 1
                    else:
                        report.unchanged += 1
                else:
                    if _rewrite_changed(session, row, chunk, c_hash, loaded.source_path, now):
                        report.reviews_reset += 1
                    report.changed += 1

                if per_site:
                    # Per-site text never reaches an embedder (ADR-066 section 6.4).
                    if row.embedding is not None or row.embedding_model is not None:
                        row.embedding = None
                        row.embedding_model = None
                elif (
                    content_written
                    or row.embedding is None
                    or row.embedding_model != embedder.model_id
                ):
                    to_embed.append((row, _embedding_text(chunk)))

        for row in existing_rows:
            if (
                row.retired_at is None
                and row.collection != OPERATOR_VERDICTS_COLLECTION
                and row.collection in handled
                and row.chunk_id not in run_ids
            ):
                row.retired_at = now
                row.updated_at = now
                report.retired += 1

        report.embedded = len(to_embed)
        if to_embed and not dry_run:
            vectors = embedder.embed_documents([text for _, text in to_embed])
            if len(vectors) != len(to_embed):
                raise KbConfigError(
                    f"embedder {embedder.model_id!r} returned {len(vectors)} vectors for {len(to_embed)} texts"
                )
            for (row, _), vector in zip(to_embed, vectors):
                row.embedding = list(vector)
                row.embedding_model = embedder.model_id

        if dry_run:
            await session.rollback()
        else:
            await session.commit()
    except Exception:
        await session.rollback()
        raise
    return report


def _check(directory: str, *, per_site: bool) -> int:
    try:
        files = load_directory(directory, per_site=per_site)
    except KbFormatError as exc:
        print(f"invalid: path={exc.path} rule={exc.rule} detail={exc.detail}")
        return 1
    except KbConfigError as exc:
        print(f"error: {exc}")
        return 1
    chunk_count = sum(len(loaded.chunks) for loaded in files)
    print(f"ok: files={len(files)} chunks={chunk_count}")
    return 0


def _print_hash(file_path: str) -> int:
    path = Path(file_path)
    try:
        parsed = parse_file(path.read_text(encoding="utf-8"), path)
    except KbFormatError as exc:
        print(f"invalid: path={exc.path} rule={exc.rule} detail={exc.detail}")
        return 1
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: {exc}")
        return 1
    print(review_hash(parsed.chunks))
    return 0


async def _ingest(args: argparse.Namespace) -> IngestReport:
    from src.db.session import AsyncSessionLocal

    embedder = get_embedder(args.embedder)
    async with AsyncSessionLocal() as session:
        return await ingest_directory(
            session,
            args.source_dir,
            embedder=embedder,
            tenant_id=args.tenant_id,
            greenhouse_id=args.greenhouse_id,
            dry_run=args.dry_run,
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.api.services.kb.ingest",
        description="Validate knowledge-base files or ingest them into kb_chunks (ADR-066).",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", metavar="DIR", help="validate every *.md under DIR; no database")
    mode.add_argument("--print-hash", metavar="FILE", help="print reviewed_sha256 for FILE")
    mode.add_argument("--source-dir", metavar="DIR", help="ingest every *.md under DIR")
    parser.add_argument("--per-site", action="store_true", help="with --check: per-site content")
    parser.add_argument("--embedder", metavar="NAME", help="with --source-dir: embedder name")
    parser.add_argument("--tenant-id", metavar="T", help="with --source-dir: per-site tenant")
    parser.add_argument("--greenhouse-id", metavar="G", help="with --source-dir and --tenant-id")
    parser.add_argument("--dry-run", action="store_true", help="with --source-dir: write nothing")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.check is not None:
        return _check(args.check, per_site=args.per_site)
    if args.print_hash is not None:
        return _print_hash(args.print_hash)
    if args.per_site:
        parser.error("--per-site applies to --check; an ingest is per-site through --tenant-id")
    if not args.embedder:
        parser.error("--source-dir needs --embedder")
    if args.greenhouse_id is not None and args.tenant_id is None:
        parser.error("--greenhouse-id needs --tenant-id")
    try:
        report = asyncio.run(_ingest(args))
    except KbFormatError as exc:
        print(f"invalid: path={exc.path} rule={exc.rule} detail={exc.detail}")
        return 1
    except KbConfigError as exc:
        print(f"error: {exc}")
        return 1
    print(report.render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
