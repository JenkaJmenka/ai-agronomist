"""The 25 clean weeks of ADR-016 Appendix A.1 and week slicing.

Week ``k`` starts at 2026-01-01T00:00Z + 7k days. The two lists are data taken
from ADR-016 A.1 (and ADR-029 §2.5); they are not derived here and must not be
changed.
"""

from __future__ import annotations

import pandas as pd

CLEAN_WEEKS_CALIBRATION: tuple[int, ...] = (0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24)
CLEAN_WEEKS_TEST: tuple[int, ...] = (25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42)
CLEAN_WEEKS: tuple[int, ...] = CLEAN_WEEKS_CALIBRATION + CLEAN_WEEKS_TEST

YEAR_START = pd.Timestamp("2026-01-01T00:00:00Z")
WEEK = pd.Timedelta(days=7)


def week_start(k: int) -> pd.Timestamp:
    """UTC start of week ``k``."""
    return YEAR_START + k * WEEK


def week_of(ts: pd.Timestamp) -> int:
    """The week index that contains ``ts`` (UTC)."""
    return int((_utc(ts) - YEAR_START) // WEEK)


def split_of(week: int) -> str:
    """``"calibration"``, ``"test"`` or ``"other"`` for a week index."""
    if week in CLEAN_WEEKS_CALIBRATION:
        return "calibration"
    if week in CLEAN_WEEKS_TEST:
        return "test"
    return "other"


def week_slice(frame: pd.DataFrame, k: int) -> pd.DataFrame:
    """Rows of a raw frame whose timestamp lies in ``[week_start(k), week_start(k+1))``."""
    from tests.research.injection.corpus import timestamps

    ts = timestamps(frame)
    start = week_start(k)
    return frame.loc[((ts >= start) & (ts < start + WEEK)).to_numpy()]


def _utc(ts: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
