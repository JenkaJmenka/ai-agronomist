"""Knowledge-base file format: parse and validate one Markdown file (ADR-066 section 4).

Pure: no database, no I/O. A file is a flat front matter block between a first
line ``---`` and the next line ``---`` (``key: value`` lines, no nesting, no
lists, no multi-line value; parsed here, deliberately without a YAML package),
followed by chunks. A chunk starts at a line ``## <title> {#<slug>}`` and runs
to the next such line or the end of the file.

``parse_file`` checks the structure (front matter syntax, duplicate keys,
headings, chunk bodies); ``validate`` checks the metadata and returns the
chunks ready to store. Both raise ``KbFormatError(path, rule, detail)``.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Iterable, Optional, Protocol

from src.vendors.channel_vocabulary import QUANTITIES

MAX_CHUNK_CHARS = 2000
MAX_TITLE_CHARS = 255
MAX_CHUNK_ID_CHARS = 255
MAX_LICENCE_CHARS = 64

SHARED_COLLECTIONS: frozenset[str] = frozenset(
    {"crop_climate", "sensor_relations", "fault_patterns", "alert_playbooks"}
)
PER_SITE_COLLECTIONS: frozenset[str] = frozenset({"greenhouse_profile"})
# Written by a sync step from episode_verdicts, never from a file (ADR-066 section 6.4).
OPERATOR_VERDICTS_COLLECTION = "operator_verdicts"

ALLOWED_KEYS: tuple[str, ...] = (
    "collection",
    "source",
    "licence",
    "licence_status",
    "text_origin",
    "language",
    "crop",
    "stage",
    "detector",
    "sensor_type",
    "version",
    "review_status",
    "reviewed_by",
    "review_date",
    "reviewed_sha256",
)
REQUIRED_KEYS: tuple[str, ...] = (
    "collection",
    "source",
    "licence",
    "licence_status",
    "text_origin",
    "language",
    "version",
    "review_status",
)
# Scope is set by the ingest command, never by a file (ADR-066 section 6.4).
FORBIDDEN_KEYS: frozenset[str] = frozenset({"tenant_id", "greenhouse_id", "site_id"})

TEXT_ORIGINS: frozenset[str] = frozenset({"own", "paraphrase", "verbatim"})
LICENCE_STATUSES: frozenset[str] = frozenset({"unchecked", "checked"})
REVIEW_STATUSES: frozenset[str] = frozenset({"unreviewed", "reviewed", "rejected"})

_FRONT_MATTER_DELIM = "---"
_KEY_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_HEADING_RE = re.compile(r"^## (?P<title>.*?)\s*\{#(?P<slug>[^}]*)\}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_LANGUAGE_RE = re.compile(r"^[a-z]{2}$")
_VERSION_RE = re.compile(r"^[0-9]+$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class KbFormatError(ValueError):
    """A knowledge-base file breaks a format rule."""

    def __init__(self, path: str, rule: str, detail: str) -> None:
        self.path = str(path)
        self.rule = rule
        self.detail = detail
        super().__init__(f"{self.path}: {rule}: {detail}")


@dataclass(frozen=True)
class ParsedChunk:
    """One chunk as written in the file; ``body`` is already normalised."""

    slug: str
    title: str
    body: str


@dataclass(frozen=True)
class ParsedFile:
    path: str
    meta: dict[str, str]
    chunks: tuple[ParsedChunk, ...]


@dataclass(frozen=True)
class Chunk:
    """One validated chunk with the metadata of its file, ready to store."""

    chunk_id: str
    slug: str
    title: str
    body: str
    collection: str
    source: str
    licence: str
    licence_status: str
    text_origin: str
    language: str
    crop: Optional[str]
    stage: Optional[str]
    detector: Optional[str]
    sensor_type: Optional[str]
    version: int
    review_status: str
    reviewed_by: Optional[str]
    review_date: Optional[datetime.date]
    stale_review: bool
    path: str = field(compare=False)


class _HasSlugTitleBody(Protocol):
    slug: str
    title: str
    body: str


def normalise_text(text: str) -> str:
    """Line endings to ``\\n``, trailing whitespace per line removed, outer blank lines removed."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def _split_front_matter(lines: list[str], path: str) -> tuple[dict[str, str], list[str]]:
    if not lines or lines[0].rstrip() != _FRONT_MATTER_DELIM:
        raise KbFormatError(path, "no_front_matter", "the first line must be '---'")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].rstrip() == _FRONT_MATTER_DELIM)
    except StopIteration:
        raise KbFormatError(
            path, "unclosed_front_matter", "no closing '---' line after the front matter"
        ) from None
    meta: dict[str, str] = {}
    for lineno, raw in enumerate(lines[1:end], start=2):
        line = raw.rstrip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep or not _KEY_RE.match(key):
            raise KbFormatError(
                path,
                "bad_front_matter_line",
                f"line {lineno}: expected a flat 'key: value' line, got {line!r}",
            )
        if key in meta:
            raise KbFormatError(path, "duplicate_key", f"key {key!r} appears more than once")
        meta[key] = value.strip()
    return meta, lines[end + 1 :]


def _split_chunks(body_lines: list[str], path: str) -> tuple[ParsedChunk, ...]:
    pending: list[tuple[str, str, list[str]]] = []
    before: list[str] = []
    for line in body_lines:
        stripped = line.rstrip()
        match = _HEADING_RE.match(stripped) if stripped.startswith("## ") else None
        if match:
            title, slug = match.group("title").strip(), match.group("slug")
            if not _SLUG_RE.match(slug):
                raise KbFormatError(
                    path, "bad_heading", f"slug {slug!r} does not match ^[a-z0-9][a-z0-9-]*$"
                )
            if not title or len(title) > MAX_TITLE_CHARS:
                raise KbFormatError(
                    path,
                    "bad_heading",
                    f"chunk {slug!r}: the title must be 1 to {MAX_TITLE_CHARS} characters",
                )
            pending.append((slug, title, []))
        elif pending:
            pending[-1][2].append(line)
        else:
            before.append(line)
    if any(line.strip() for line in before):
        raise KbFormatError(
            path, "text_before_first_chunk", "non-blank text before the first '## title {#slug}'"
        )
    if not pending:
        raise KbFormatError(path, "no_chunk", "no '## <title> {#<slug>}' heading in the file")
    chunks: list[ParsedChunk] = []
    seen: set[str] = set()
    for slug, title, lines in pending:
        if slug in seen:
            raise KbFormatError(path, "duplicate_slug", f"slug {slug!r} appears more than once")
        seen.add(slug)
        body = normalise_text("\n".join(lines))
        if not body:
            raise KbFormatError(path, "empty_chunk", f"chunk {slug!r} has no body")
        if len(body) > MAX_CHUNK_CHARS:
            raise KbFormatError(
                path,
                "chunk_too_long",
                f"chunk {slug!r} has {len(body)} characters, at most {MAX_CHUNK_CHARS}",
            )
        chunks.append(ParsedChunk(slug=slug, title=title, body=body))
    return tuple(chunks)


def parse_file(text: str, path: str | PurePath) -> ParsedFile:
    """Split ``text`` into front matter and chunks; raise ``KbFormatError`` on a structural error."""
    path = str(path)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    meta, body_lines = _split_front_matter(text.split("\n"), path)
    return ParsedFile(path=path, meta=meta, chunks=_split_chunks(body_lines, path))


def review_hash(chunks: Iterable[_HasSlugTitleBody]) -> str:
    """SHA-256 hex over slug, title and normalised body of each chunk, in file order."""
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(f"{chunk.slug}\n{chunk.title}\n{normalise_text(chunk.body)}\n".encode())
    return digest.hexdigest()


def _optional_identifier(meta: dict[str, str], key: str, path: str) -> Optional[str]:
    value = meta.get(key, "")
    if not value:
        return None
    if not _IDENTIFIER_RE.match(value):
        raise KbFormatError(path, "bad_identifier", f"{key} {value!r} does not match ^[a-z][a-z0-9_]*$")
    return value


def _parse_iso_date(value: str) -> Optional[datetime.date]:
    if not _ISO_DATE_RE.match(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        return None


def validate(parsed: ParsedFile, *, per_site: bool) -> list[Chunk]:
    """Check the metadata of ``parsed`` and return its chunks; raise ``KbFormatError``."""
    path, meta = parsed.path, parsed.meta

    for key in meta:
        if key in FORBIDDEN_KEYS:
            raise KbFormatError(
                path, "forbidden_key", f"{key!r} is set by the ingest command, never by a file"
            )
    for key in meta:
        if key not in ALLOWED_KEYS:
            raise KbFormatError(path, "unknown_key", f"key {key!r} is not allowed")
    for key in REQUIRED_KEYS:
        if key not in meta:
            raise KbFormatError(path, "missing_key", f"required key {key!r} is missing")

    collection = meta["collection"]
    if collection not in SHARED_COLLECTIONS and collection not in PER_SITE_COLLECTIONS:
        raise KbFormatError(
            path,
            "bad_collection",
            f"collection {collection!r} cannot come from a file; allowed: "
            + ", ".join(sorted(SHARED_COLLECTIONS | PER_SITE_COLLECTIONS)),
        )
    if per_site and collection in SHARED_COLLECTIONS:
        raise KbFormatError(
            path, "scope_mismatch", f"shared collection {collection!r} in a per-site ingest"
        )
    if not per_site and collection in PER_SITE_COLLECTIONS:
        raise KbFormatError(
            path, "scope_mismatch", f"per-site collection {collection!r} in a shared ingest"
        )

    source = meta["source"]
    if not source.strip():
        raise KbFormatError(path, "empty_source", "source must name a document, section or page")

    licence = meta["licence"]
    if not licence or len(licence) > MAX_LICENCE_CHARS:
        raise KbFormatError(
            path, "bad_licence", f"licence must be 1 to {MAX_LICENCE_CHARS} characters"
        )
    licence_status = meta["licence_status"]
    if licence_status not in LICENCE_STATUSES:
        raise KbFormatError(
            path, "bad_licence_status", f"licence_status {licence_status!r}: unchecked or checked"
        )
    text_origin = meta["text_origin"]
    if text_origin not in TEXT_ORIGINS:
        raise KbFormatError(
            path, "bad_text_origin", f"text_origin {text_origin!r}: own, paraphrase or verbatim"
        )
    if text_origin == "verbatim" and licence == "cited-only":
        raise KbFormatError(
            path, "verbatim_needs_licence", "licence 'cited-only' grants no right to copy text verbatim"
        )
    if licence_status == "checked" and licence == "unknown":
        raise KbFormatError(
            path,
            "checked_needs_known_licence",
            "licence_status 'checked' needs a licence other than 'unknown'",
        )

    language = meta["language"]
    if not _LANGUAGE_RE.match(language):
        raise KbFormatError(path, "bad_language", f"language {language!r}: two lowercase letters")

    version_text = meta["version"]
    if not _VERSION_RE.match(version_text) or int(version_text) < 1:
        raise KbFormatError(path, "bad_version", f"version {version_text!r}: an integer of at least 1")
    version = int(version_text)

    crop = _optional_identifier(meta, "crop", path)
    stage = _optional_identifier(meta, "stage", path)
    detector = _optional_identifier(meta, "detector", path)

    sensor_type = meta.get("sensor_type", "") or None
    if sensor_type is not None and sensor_type not in QUANTITIES:
        raise KbFormatError(
            path, "bad_sensor_type", f"sensor_type {sensor_type!r} is not a quantity of QUANTITIES"
        )

    review_status = meta["review_status"]
    if review_status not in REVIEW_STATUSES:
        raise KbFormatError(
            path,
            "bad_review_status",
            f"review_status {review_status!r}: unreviewed, reviewed or rejected",
        )
    reviewed_by = meta.get("reviewed_by", "") or None
    review_date_text = meta.get("review_date", "")
    review_date = _parse_iso_date(review_date_text) if review_date_text else None
    reviewed_sha256 = meta.get("reviewed_sha256", "")
    if review_status == "reviewed":
        problems = []
        if not reviewed_by:
            problems.append("reviewed_by is empty")
        if review_date is None:
            problems.append("review_date is empty or not an ISO date (YYYY-MM-DD)")
        if not _SHA256_RE.match(reviewed_sha256):
            problems.append("reviewed_sha256 is empty or not 64 lowercase hex characters")
        if problems:
            raise KbFormatError(path, "reviewed_needs_reviewer", "; ".join(problems))
    elif review_date_text and review_date is None:
        raise KbFormatError(path, "bad_review_date", f"review_date {review_date_text!r}: YYYY-MM-DD")

    stale_review = False
    if review_status == "reviewed" and reviewed_sha256 != review_hash(parsed.chunks):
        # An edit after the review: the reviewer's name must not stay on the new
        # text (ADR-066 section 4.3). Not an error; ingest reports it.
        review_status, reviewed_by, review_date, stale_review = "unreviewed", None, None, True

    stem = PurePath(path).stem
    chunks: list[Chunk] = []
    for parsed_chunk in parsed.chunks:
        chunk_id = f"{collection}/{stem}#{parsed_chunk.slug}"
        if len(chunk_id) > MAX_CHUNK_ID_CHARS:
            raise KbFormatError(
                path, "chunk_id_too_long", f"{chunk_id!r} exceeds {MAX_CHUNK_ID_CHARS} characters"
            )
        chunks.append(
            Chunk(
                chunk_id=chunk_id,
                slug=parsed_chunk.slug,
                title=parsed_chunk.title,
                body=parsed_chunk.body,
                collection=collection,
                source=source,
                licence=licence,
                licence_status=licence_status,
                text_origin=text_origin,
                language=language,
                crop=crop,
                stage=stage,
                detector=detector,
                sensor_type=sensor_type,
                version=version,
                review_status=review_status,
                reviewed_by=reviewed_by,
                review_date=review_date,
                stale_review=stale_review,
                path=path,
            )
        )
    return chunks


def _canonical_sha256(payload: dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def content_hash(chunk: Chunk) -> str:
    """SHA-256 hex over every stored field of the chunk; a change means the row is rewritten."""
    return _canonical_sha256(
        {
            "title": chunk.title,
            "body": normalise_text(chunk.body),
            "collection": chunk.collection,
            "source": chunk.source,
            "licence": chunk.licence,
            "licence_status": chunk.licence_status,
            "text_origin": chunk.text_origin,
            "language": chunk.language,
            "crop": chunk.crop,
            "stage": chunk.stage,
            "detector": chunk.detector,
            "sensor_type": chunk.sensor_type,
            "version": chunk.version,
            "review_status": chunk.review_status,
            "reviewed_by": chunk.reviewed_by,
            "review_date": chunk.review_date.isoformat() if chunk.review_date else None,
            "stale_review": chunk.stale_review,
        }
    )


def text_hash(chunk: Chunk) -> str:
    """SHA-256 hex over what a reviewer judges (ADR-066 section 15.2).

    Licence, licence_status, text_origin and every review field are left out, so
    a licence check or a review changes ``content_hash`` and never ``text_hash``.
    """
    return _canonical_sha256(
        {
            "collection": chunk.collection,
            "title": chunk.title,
            "body": normalise_text(chunk.body),
            "source": chunk.source,
            "language": chunk.language,
            "crop": chunk.crop,
            "stage": chunk.stage,
            "detector": chunk.detector,
            "sensor_type": chunk.sensor_type,
            "version": chunk.version,
        }
    )
