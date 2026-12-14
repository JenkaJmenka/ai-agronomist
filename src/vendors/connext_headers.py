"""Original Connext column headers per channel key (ADR-062 §4).

``connext_vendor_fields`` maps the channel key a Connext column is stored under
in ``raw_readings.data`` to the column's original header, so the site
inventory can keep it as the channel's ``vendor_field``. It declares nothing:
role, quantity, unit and location still come from ``declare_interim`` alone.

No database or API import: a pure function over header strings. The key is
built by the same two functions ``parse_raw_rows`` calls, so it equals the key
of the stored reading; the cleaning is not re-implemented here.
"""

from __future__ import annotations

import re
from typing import Iterable

from src.vendors.csv_adapter import (
    _NON_DATA_PATTERNS,
    _canonicalize_raw_column,
    _clean_col_name,
)

# A Connext export header ends with "[connext2:<tag>]", e.g.
# "Measured Greenhouse Temp (°C) [connext2:Compartment 1]".
_CONNEXT_SUFFIX = re.compile(r"\[connext2:[^\[\]]+\]\s*$")


def connext_vendor_fields(header_columns: Iterable[str]) -> dict[str, str]:
    """Channel key -> original header, for headers with a Connext tag suffix.

    A header ``parse_raw_rows`` skips as non-data (a ``_NON_DATA_PATTERNS``
    substring of the lower-cased header, e.g. ``Rain [connext2:METEO]``) is not
    returned, nor is a key shorter than 2 characters. On a key collision the
    first header wins, as in ``parse_raw_rows``. The value is the header
    exactly as given.
    """
    out: dict[str, str] = {}
    for header in header_columns:
        if not isinstance(header, str) or _CONNEXT_SUFFIX.search(header) is None:
            continue
        lowered = header.lower()
        if any(pat in lowered for pat in _NON_DATA_PATTERNS):
            continue
        key = _canonicalize_raw_column(_clean_col_name(header))
        if not key or len(key) < 2:
            continue
        if key in out:
            continue
        out[key] = header
    return out
