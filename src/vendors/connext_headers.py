"""Original Connext column headers per channel key (ADR-062 §4).

``connext_vendor_fields`` maps the channel key a Connext column is stored under
in ``raw_readings.data`` to the column's original header, so the site
inventory can keep it as the channel's ``vendor_field``. It declares nothing:
role, quantity, unit and location still come from ``declare_interim`` alone.

No database or API import: a pure function over header strings. The key is
built by the same two functions ``parse_raw_rows`` calls
(``_clean_col_name`` then ``_canonicalize_raw_column``); the cleaning is not
re-implemented here.

The header-level rules of ``parse_raw_rows`` (``csv_adapter.py``, the column
loop of ``parse_raw_rows``) are mirrored in ``_stored_column_claims``: the
non-data skip, the timestamp-candidate skip, the minimum key length and "first
column wins" on a key collision. The timestamp keywords are literals inside
``parse_raw_rows``, so they are copied here; ``tests/vendors/
test_connext_headers.py`` pins this copy against ``parse_raw_rows`` itself
(review N5). A follow-up may expose one public key function from
``csv_adapter`` (not editable by PR-23).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from src.vendors.csv_adapter import (
    _NON_DATA_PATTERNS,
    _canonicalize_raw_column,
    _clean_col_name,
)

# A Connext export header ends with "[connext2:<tag>]", e.g.
# "Measured Greenhouse Temp (°C) [connext2:Compartment 1]".
_CONNEXT_SUFFIX = re.compile(r"\[connext2:[^\[\]]+\]\s*$")

# The timestamp-candidate rule of parse_raw_rows: a header containing one of the
# keywords and none of the exclusions is a timestamp candidate, and every
# header that contains a candidate's lower-cased name is skipped as non-data.
_TIMESTAMP_KEYWORDS: tuple[str, ...] = ("timestamp", "datetime", "date", "time")
_TIMESTAMP_EXCLUSIONS: tuple[str, ...] = ("update", "created")

# Storage cap for a kept header (review N3): the header is tenant-controlled
# text. Equal to the F2 evidence pack's VENDOR_FIELD_MAX
# (src/api/services/llm/types.py), pinned equal by a test; not imported from
# there because this module takes no API import. Real Connext headers are far
# shorter (the July fixture's longest is 70 characters), so a real header is
# kept exactly as given.
VENDOR_FIELD_MAX_CHARS = 128


def _stored_column_claims(headers: list[str]) -> Iterator[tuple[str, str]]:
    """(header, key) in column order for every header parse_raw_rows may store.

    A header is skipped when its lower-cased form contains a
    ``_NON_DATA_PATTERNS`` substring or the lower-cased name of a timestamp
    candidate, or when its key is shorter than 2 characters. Collisions are
    not resolved here.
    """
    ts_candidates = [
        h for h in headers
        if any(kw in h.lower() for kw in _TIMESTAMP_KEYWORDS)
        and not any(ex in h.lower() for ex in _TIMESTAMP_EXCLUSIONS)
    ]
    skip_patterns = _NON_DATA_PATTERNS + tuple(c.lower() for c in ts_candidates)
    for header in headers:
        if any(pat in header.lower() for pat in skip_patterns):
            continue
        key = _canonicalize_raw_column(_clean_col_name(header))
        if not key or len(key) < 2:
            continue
        yield header, key


def connext_vendor_fields(header_columns: Iterable[str]) -> dict[str, str]:
    """Channel key -> original header, for keys whose stored column is tagged.

    Every header is walked, tagged or not (review N1). The first header that
    claims a key owns it, as in ``parse_raw_rows``; the key is returned only
    when that first claimant ends with a ``[connext2:<tag>]`` suffix. So an
    untagged column that ``parse_raw_rows`` stores under a key keeps a later
    tagged header of the same key out of the result. A header
    ``parse_raw_rows`` skips (non-data such as ``Rain [connext2:METEO]``, or a
    timestamp candidate) claims no key.

    Limit: ``parse_raw_rows`` also skips a column that is entirely empty in
    its chunk, before its collision check, so a later column of the same key
    then supplies the data. A header-only function cannot see that; in that
    case the first claimant's header is returned.

    The value is the header as given, cut to ``VENDOR_FIELD_MAX_CHARS``.
    Non-string entries (e.g. from a malformed job payload) are ignored.
    """
    headers = [h for h in header_columns if isinstance(h, str)]
    out: dict[str, str] = {}
    claimed: set[str] = set()
    for header, key in _stored_column_claims(headers):
        if key in claimed:
            continue
        claimed.add(key)
        if _CONNEXT_SUFFIX.search(header) is not None:
            out[key] = header[:VENDOR_FIELD_MAX_CHARS]
    return out
