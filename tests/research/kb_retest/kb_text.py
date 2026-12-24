"""The note text of arm ``neutral_kb``, read through the product's own fetch (ADR-103 sections 4.2, 7.4, D6; KBR-5).

    python -m tests.research.kb_retest.kb_text --kb-dir DIR --out FILE [--round {1,2}]

One scratch store per run, as ``kb_eval/retrieval.py`` builds it: an in-memory SQLite database (StaticPool),
tables from ``Base.metadata``, filled by the product's ``ingest_directory`` from ``--kb-dir`` in the shared
scope with the hash-test embedder (no paid call). The playbooks are then read by the product's
``fetch_kb_chunks_by_key`` exactly as ADR-103 D6 says: detector ``stuck_tolerant``, quantity
``relative_humidity``, limit ``DEFAULT_MAX_PLAYBOOK`` of ``src/api/services/kb/retrieve.py``,
``include_unreviewed=True`` (the one difference from the product: no person has signed a chunk yet) and
``include_unchecked_licence=False`` (the product's licence gate).

Blocked (exit 3, one stderr line starting ``blocked:``, nothing written) when the fetch returns no chunk; when a
returned chunk's detector is not ``stuck_tolerant`` or its ``sensor_type`` is not ``relative_humidity``; when the
set of returned chunk ids differs from the chunks of ``--kb-dir`` with collection ``alert_playbooks``, that
detector and that quantity (a cut by the limit, or a chunk the licence gate held back); when a returned chunk's
``licence_status`` is not ``checked``.

The output JSON holds ``meta`` (commit, ``tracked_changes_at_run``, limit, both switches, ``kb_version``),
``notes`` (``note_id`` N1.., ``chunk_id``, ``version``, ``content_hash``, ``title``, ``review_status``, in fetch
order), ``text`` (``prompts.render_notes`` of the fetched chunks in fetch order) and ``text_sha256`` (SHA-256 of
``text`` as UTF-8). Exit 2 on a usage error or an invalid knowledge-base file. Nothing under ``src/`` imports
this module; the tool writes only ``--out``.

``--round`` (ADR-110, default 1) sets only ``meta.kb_version``: ``prompts.KB_VERSION`` for round 1,
``prompts.KB2_VERSION`` for round 2. The fetch, the checks and the text are the same for both rounds.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.kb.chunk_format import KbFormatError
from src.api.services.kb.embedder import HASH_TEST_MODEL_ID, KbConfigError, get_embedder
from src.api.services.kb.ingest import ingest_directory, load_directory
from src.api.services.kb.retrieve import (
    DEFAULT_MAX_PLAYBOOK,
    PLAYBOOK_COLLECTION,
    KbQuery,
)
from src.db.kb_search import fetch_kb_chunks_by_key
from src.db.models import Base
from tests.research.kb_eval.gitinfo import run_state
from tests.research.kb_eval.retrieval import (
    DEFAULT_KB_DIR,
    SCRATCH_GREENHOUSE,
    SCRATCH_TENANT,
)
from tests.research.kb_retest.prompts import KB2_VERSION, KB_VERSION, render_notes

DETECTOR = "stuck_tolerant"
SENSOR_TYPE = "relative_humidity"
CHECKED = "checked"
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_BLOCKED = 3
# ADR-110: the kb prompt version a round writes into meta.kb_version.
KB_VERSION_OF_ROUND = {1: KB_VERSION, 2: KB2_VERSION}


class Blocked(Exception):
    """The fetched notes are not the text the product would send; nothing is written."""


def expected_chunk_ids(kb_dir: Path | str) -> set[str]:
    """The chunk ids of ``kb_dir`` with collection alert_playbooks, detector stuck_tolerant, relative humidity."""
    return {
        c.chunk_id
        for f in load_directory(kb_dir, per_site=False)
        for c in f.chunks
        if c.collection == PLAYBOOK_COLLECTION and c.detector == DETECTOR and c.sensor_type == SENSOR_TYPE
    }


def check_fetched(chunks: Sequence[Any], expected: set[str]) -> None:
    """Raise Blocked by the four rules of ADR-103 section 7.4, in that order."""
    if not chunks:
        raise Blocked(f"the fetch returned no chunk for detector {DETECTOR}, sensor_type {SENSOR_TYPE}")
    for c in chunks:
        if c.detector != DETECTOR or c.sensor_type != SENSOR_TYPE:
            raise Blocked(
                f"the fetch returned {c.chunk_id} with detector {c.detector!r} and sensor_type {c.sensor_type!r}, "
                f"not {DETECTOR} / {SENSOR_TYPE}; fewer {SENSOR_TYPE} chunks than the limit {DEFAULT_MAX_PLAYBOOK} "
                "let a generic chunk in"
            )
    got = {c.chunk_id for c in chunks}
    if got != expected:
        missing = sorted(expected - got)
        extra = sorted(got - expected)
        raise Blocked(
            f"cut: the fetch (limit {DEFAULT_MAX_PLAYBOOK}) returned {len(got)} chunks, the kb directory has "
            f"{len(expected)} {DETECTOR} / {SENSOR_TYPE} chunks; not returned: {missing}; not in the directory: {extra}"
        )
    for c in chunks:
        if c.licence_status != CHECKED:
            raise Blocked(f"{c.chunk_id} has licence_status {c.licence_status!r}, not {CHECKED!r}")


async def fetch_notes(kb_dir: Path | str) -> list[Any]:
    """Ingest ``kb_dir`` into a scratch store and fetch the playbooks as ADR-103 D6 says; checked by check_fetched."""
    expected = expected_chunk_ids(kb_dir)
    embedder = get_embedder(HASH_TEST_MODEL_ID)
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            await ingest_directory(session, kb_dir, embedder=embedder)
        async with factory() as session:
            chunks = await fetch_kb_chunks_by_key(
                session,
                tenant_id=SCRATCH_TENANT,
                greenhouse_id=SCRATCH_GREENHOUSE,
                collection=PLAYBOOK_COLLECTION,
                filters=KbQuery(detector=DETECTOR, sensor_type=SENSOR_TYPE).filters(),
                limit=DEFAULT_MAX_PLAYBOOK,
                include_unreviewed=True,
                include_unchecked_licence=False,
            )
    finally:
        await engine.dispose()
    check_fetched(chunks, expected)
    return chunks


def build_document(chunks: Sequence[Any], round_: int = 1) -> dict[str, Any]:
    """The output JSON of the fetched chunks, in fetch order; ``round_`` sets ``meta.kb_version`` only."""
    text = render_notes(chunks)
    commit, tracked_changes = run_state()
    return {
        "meta": {
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "limit": DEFAULT_MAX_PLAYBOOK,
            "include_unreviewed": True,
            "include_unchecked_licence": False,
            "kb_version": KB_VERSION_OF_ROUND[round_],
        },
        "notes": [
            {
                "note_id": f"N{i}",
                "chunk_id": c.chunk_id,
                "version": c.version,
                "content_hash": c.content_hash,
                "title": c.title,
                "review_status": c.review_status,
            }
            for i, c in enumerate(chunks, start=1)
        ],
        "text": text,
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m tests.research.kb_retest.kb_text",
        description=__doc__.split("\n\n")[0],
    )
    ap.add_argument("--kb-dir", type=Path, default=DEFAULT_KB_DIR, help="knowledge-base directory (default: kb/)")
    ap.add_argument("--out", required=True, type=Path, help="the note text file to write")
    ap.add_argument(
        "--round", type=int, choices=sorted(KB_VERSION_OF_ROUND), default=1,
        help="1: meta.kb_version is the round-1 kb prompt version (ADR-103); 2: the round-2 one (ADR-110)",
    )
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        chunks = asyncio.run(fetch_notes(args.kb_dir))
    except Blocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED
    except KbFormatError as exc:
        print(f"invalid: path={exc.path} rule={exc.rule}", file=sys.stderr)
        return EXIT_USAGE
    except KbConfigError:
        print(f"error: --kb-dir {args.kb_dir} is not a knowledge-base directory", file=sys.stderr)
        return EXIT_USAGE
    doc = build_document(chunks, args.round)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(doc['notes'])} notes to {args.out} (text_sha256 {doc['text_sha256']})", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
