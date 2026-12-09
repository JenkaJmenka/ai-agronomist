"""The tenant corpus as a raw frame, and a writer back to the source CSV format.

The tenant file is customer data. It is read in place from the path in
``PASS1_TENANT_CSV`` and never copied into the repository.

A *raw frame* keeps the file's original columns and header names. The timestamp
column holds tz-aware UTC timestamps (the upload path localises naive stamps to
UTC, ``src/vendors/csv_adapter.py`` ``normalize``); every other column holds
floats. ``channel_columns`` maps a channel key (the name the upload path stores
the column under in ``raw_readings``: ``temperature``, ``humidity``, ``light``,
``outdoor_temp`` ...) to the original column name.

``write_raw_csv`` writes a raw frame in the Connext export format of
``tests/fixtures/native_july_clearsky.csv:1-2`` (semicolon separator, decimal
comma, ``dd.mm.yyyy HH:MM``) so the upload path reads an edited year like the
original.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.vendors.csv_adapter import (
    TIMESTAMP_COL,
    _canonicalize_raw_column,
    _clean_col_name,
    _detect_csv_properties,
    _smart_column_map,
    pandas_csv_reader_kwargs,
)

RAW_TIMESTAMP_FORMAT = "%d.%m.%Y %H:%M"
RAW_SEPARATOR = ";"

_PASS1_MODULE = "tests.models.test_pass1_tenant_corpus"


def __getattr__(name: str) -> Any:
    # ``TENANT_CSV_ENV_VAR`` is re-exported lazily: the module that defines it
    # imports torch (about 17 s), which unit tests of this harness never need.
    if name == "TENANT_CSV_ENV_VAR":
        import importlib

        return importlib.import_module(_PASS1_MODULE).TENANT_CSV_ENV_VAR
    raise AttributeError(name)


def tenant_csv_path() -> Path:
    """Path of the tenant file, or a pytest skip when ``PASS1_TENANT_CSV`` is unset."""
    import importlib

    return importlib.import_module(_PASS1_MODULE)._tenant_csv_path()


def load_tenant_frame() -> pd.DataFrame:
    """The tenant year as a raw frame, read in place (skips without the file)."""
    return read_raw_csv(tenant_csv_path())


def read_raw_csv(path: str | Path) -> pd.DataFrame:
    """Read a vendor CSV the way the upload path does, keeping its columns."""
    props = _detect_csv_properties(str(path))
    frame = pd.read_csv(path, **pandas_csv_reader_kwargs(props))
    ts_col = timestamp_column(frame)
    ts = pd.to_datetime(frame[ts_col], errors="raise", format="mixed", dayfirst=True)
    frame[ts_col] = ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")
    for col in frame.columns:
        if col != ts_col:
            frame[col] = pd.to_numeric(frame[col], errors="coerce").astype("float64")
    return frame.reset_index(drop=True)


def timestamp_column(frame: pd.DataFrame) -> str:
    """The column the upload path maps to ``timestamp``."""
    for original, canonical in _smart_column_map(list(frame.columns)).items():
        if canonical == TIMESTAMP_COL:
            return original
    raise KeyError(f"no timestamp column in {list(frame.columns)}")


def timestamps(frame: pd.DataFrame) -> pd.Series:
    """The frame's timestamps as a tz-aware UTC series."""
    ts = pd.to_datetime(frame[timestamp_column(frame)])
    return ts.dt.tz_localize("UTC") if ts.dt.tz is None else ts.dt.tz_convert("UTC")


def channel_columns(frame: pd.DataFrame) -> dict[str, str]:
    """Map channel key -> original column name, for every non-timestamp column.

    The key is the name the upload path gives the column in ``raw_readings``
    (``_canonicalize_raw_column(_clean_col_name(col))``). When two columns give
    the same key, the first one keeps it.
    """
    ts_col = timestamp_column(frame)
    mapping: dict[str, str] = {}
    for col in frame.columns:
        if col == ts_col:
            continue
        key = _canonicalize_raw_column(_clean_col_name(str(col)))
        mapping.setdefault(key, col)
    return mapping


def column_for(frame: pd.DataFrame, channel: str) -> str:
    """The original column of a channel key; ``KeyError`` when absent."""
    mapping = channel_columns(frame)
    if channel not in mapping:
        raise KeyError(f"channel {channel!r} not in frame; available: {sorted(mapping)}")
    return mapping[channel]


def _format_number(value: float) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    text = np.format_float_positional(float(value), trim="-")
    return text.replace(".", ",")


def write_raw_csv(frame: pd.DataFrame, path: str | Path) -> Path:
    """Write a raw frame in the source format (``;``, decimal comma, dd.mm.yyyy HH:MM).

    Numbers are written in their shortest round-trip form (``14,19``, ``14``),
    missing values as empty fields, the header unchanged.
    """
    path = Path(path)
    ts_col = timestamp_column(frame)
    ts_text = timestamps(frame).dt.strftime(RAW_TIMESTAMP_FORMAT).tolist()
    columns = [str(c) for c in frame.columns]
    data_cols = [c for c in frame.columns if c != ts_col]
    formatted = {c: [_format_number(v) for v in frame[c].to_numpy(dtype="float64")] for c in data_cols}
    lines = [RAW_SEPARATOR.join(columns)]
    for i, stamp in enumerate(ts_text):
        row = [stamp if c == ts_col else formatted[c][i] for c in frame.columns]
        lines.append(RAW_SEPARATOR.join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
