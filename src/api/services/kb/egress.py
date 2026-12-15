"""What the knowledge-base embedder may send to a hosted provider (ADR-068 D6).

Pure: no I/O, no logging. ``VoyageEmbedder`` calls these checks before any
request, so the limit of ADR-066 section 7 (public chunk text and enumerated
alert fields only) holds at the provider's door for every caller:

- ``check_query_text``: the text must be exactly ``QUERY_TEMPLATE`` of
  ``retrieve.py`` filled with allowed values. Rules in order: ``empty``,
  ``email``, ``query_shape``.
- ``check_document_texts``: per text, ``empty``, ``too_long`` (longer than the
  longest text ``ingest.py`` can build from one chunk), ``email``.

A violation raises ``KbEgressViolation(rule)``; its message names the rule and
never the text. What the check cannot see: a short per-site text given to
``embed_documents`` looks like a chunk; that limit is kept by ``ingest_directory``,
which never embeds a per-site run (ADR-068 D6).
"""

from __future__ import annotations

import re
import string

from src.api.services.kb.chunk_format import MAX_CHUNK_CHARS, MAX_TITLE_CHARS
from src.api.services.kb.embedder import KbEmbedderError
from src.api.services.kb.retrieve import (
    CODE_PATTERN,
    MAX_CODE_CHARS,
    QUERY_TEMPLATE,
    UNKNOWN_VALUE,
)
from src.vendors.channel_vocabulary import QUANTITIES

# The longest text ingest builds from a chunk: title, blank line, body (ingest.py _embedding_text).
MAX_DOCUMENT_CHARS = MAX_TITLE_CHARS + 2 + MAX_CHUNK_CHARS

# Equal in effect to the email rule of the LLM guard (src/api/services/llm/guard.py); own pattern.
_EMAIL = re.compile(r"[\w.%+\-]+@[\w\-]+(?:\.[\w\-]+)+")

_CODE = re.compile(CODE_PATTERN)
# CODE_PATTERN without its anchors, for use inside the template pattern.
_CODE_BODY = CODE_PATTERN.removeprefix("^").removesuffix("$")


def _alternation(values: tuple[str, ...]) -> str:
    ordered = sorted(set(values), key=lambda value: (-len(value), value))
    return "(?:" + "|".join(re.escape(value) for value in ordered) + ")"


_FIELD_PATTERNS: dict[str, str] = {
    "detector": _CODE_BODY,
    "sensor_type": _alternation((*QUANTITIES, UNKNOWN_VALUE)),
    "fault_label": _CODE_BODY,
    "crop": _CODE_BODY,
    "stage": _CODE_BODY,
    "period": _alternation(("day", "night", UNKNOWN_VALUE)),
    "season": _alternation(("winter", "summer", UNKNOWN_VALUE)),
}
# Fields whose value is a code and so has the MAX_CODE_CHARS limit.
_CODE_FIELDS: tuple[str, ...] = ("detector", "fault_label", "crop", "stage")


def _query_pattern() -> re.Pattern[str]:
    """One pattern built from QUERY_TEMPLATE: its literal text escaped, each field its allowed values."""
    parts: list[str] = []
    seen: set[str] = set()
    for literal, name, format_spec, conversion in string.Formatter().parse(QUERY_TEMPLATE):
        parts.append(re.escape(literal))
        if name is None:
            continue
        if name not in _FIELD_PATTERNS or name in seen or format_spec or conversion:
            raise RuntimeError(f"QUERY_TEMPLATE field {name!r} has no egress rule")
        seen.add(name)
        parts.append(f"(?P<{name}>{_FIELD_PATTERNS[name]})")
    if seen != set(_FIELD_PATTERNS):
        raise RuntimeError("QUERY_TEMPLATE and the egress rules name different fields")
    return re.compile("".join(parts))


_QUERY = _query_pattern()


class KbEgressViolation(KbEmbedderError):
    """A text the embedder must not send; ``rule`` names the rule, the message never holds the text."""

    def __init__(self, rule: str) -> None:
        self.rule = rule
        super().__init__(f"kb egress violation: {rule}")


def _is_empty(text: str) -> bool:
    return not text or not text.strip()


def check_query_text(text: str) -> None:
    """Raise KbEgressViolation unless ``text`` is QUERY_TEMPLATE filled with allowed values."""
    if _is_empty(text):
        raise KbEgressViolation("empty")
    if _EMAIL.search(text):
        raise KbEgressViolation("email")
    match = _QUERY.fullmatch(text)
    if match is None:
        raise KbEgressViolation("query_shape")
    for name in _CODE_FIELDS:
        value = match.group(name)
        if len(value) > MAX_CODE_CHARS or not _CODE.fullmatch(value):
            raise KbEgressViolation("query_shape")


def check_document_texts(texts: list[str]) -> None:
    """Raise KbEgressViolation on the first text that is empty, too long or holds an email."""
    for text in texts:
        if _is_empty(text):
            raise KbEgressViolation("empty")
        if len(text) > MAX_DOCUMENT_CHARS:
            raise KbEgressViolation("too_long")
        if _EMAIL.search(text):
            raise KbEgressViolation("email")
