"""One greenhouse's file as a frame of levels per channel key, and the clean weeks (ADR-064 §5, §7; RG-6).

``site_frame(path)`` reads the vendor CSV with the injection harness's reader
(``corpus.read_raw_csv``, the upload path's own CSV properties) and returns a
frame with a tz-aware UTC ``DatetimeIndex`` and one float column per CHANNEL
KEY (``corpus.channel_columns``: the key the upload path stores the column
under), on the file's own cadence. Nothing is resampled, trimmed or filled.

``weeks(split)`` returns ``{week: (start, end)}`` for the calibration or the
test weeks of ``tests/research/injection/weeks.py``. The week lists are that
module's data, read by reference and never copied here (ADR-029 §2.5).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from tests.research.injection import corpus
from tests.research.injection import weeks as weeks_mod

SPLITS: tuple[str, ...] = ("calibration", "test")


def week_list(split: str) -> tuple[int, ...]:
    """The injection harness's week tuple for ``split`` (the same object, not a copy)."""
    if split == "calibration":
        return weeks_mod.CLEAN_WEEKS_CALIBRATION
    if split == "test":
        return weeks_mod.CLEAN_WEEKS_TEST
    raise ValueError(f"unknown split {split!r}; expected one of {SPLITS}")


def weeks(split: str) -> dict[int, tuple[pd.Timestamp, pd.Timestamp]]:
    """``{week: (start, end)}``, samples with ``start <= t < end``, for every week of ``split``."""
    return {k: (weeks_mod.week_start(k), weeks_mod.week_start(k + 1)) for k in week_list(split)}


def site_frame(path: str | Path) -> pd.DataFrame:
    """Levels per channel key on a tz-aware UTC index, the file's own cadence.

    Rows are put in time order. A timestamp that occurs more than once keeps its
    first row, as the upload path's ``ON CONFLICT ... DO NOTHING`` does; the
    number of dropped rows is in ``frame.attrs['duplicate_rows_dropped']`` (a
    count, never a level).
    """
    return levels_from_raw(corpus.read_raw_csv(path))


def levels_from_raw(raw: pd.DataFrame) -> pd.DataFrame:
    """``site_frame`` on a raw frame already read (``corpus.read_raw_csv``): the same columns, order and drops.

    The detector of RG-7 converts every frame RR-1's ``evaluate`` hands it with this function, so a scored
    frame is built exactly as the clean one was.
    """
    mapping = corpus.channel_columns(raw)
    ts = corpus.timestamps(raw)
    data = {key: raw[col].to_numpy(dtype="float64") for key, col in mapping.items()}
    frame = pd.DataFrame(data, index=pd.DatetimeIndex(ts, name="timestamp"))
    frame.index = frame.index.tz_convert("UTC")
    frame = frame.sort_index(kind="mergesort")
    dup = frame.index.duplicated(keep="first")
    dropped = int(dup.sum())
    if dropped:
        frame = frame.loc[~dup]
    frame.attrs["duplicate_rows_dropped"] = dropped
    return frame
