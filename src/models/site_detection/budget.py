"""Episode merging and the per-week alert budget (ADR-030 §5, ADR-016 §4.4, ADR-029 §2.3 item 5).

Pure functions over the timestamps and episodes they are given; no clock.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import SITE_DETECTOR_BUDGET_MEDIAN, SITE_DETECTOR_BUDGET_P90
from src.models.site_detection.contracts import Episode

_WEEK = pd.Timedelta(days=7)


def _utc(value) -> pd.Timestamp:
    """``value`` as a UTC timestamp; a naive value is taken to be UTC already."""
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def merge_runs(timestamps: Sequence, gap_minutes: float) -> List[Tuple[pd.Timestamp, pd.Timestamp]]:
    """Merge alert-sample timestamps into maximal runs (ADR-029 §2.3 item 5).

    Returns ``(start, end)`` pairs, sorted. Consecutive samples less than
    ``gap_minutes`` apart belong to the same episode; a gap of exactly
    ``gap_minutes`` or more starts a new one.
    """
    if len(timestamps) == 0:
        return []
    ts = pd.DatetimeIndex(pd.to_datetime(list(timestamps), utc=True)).sort_values()
    gap = pd.Timedelta(minutes=gap_minutes)
    runs: List[Tuple[pd.Timestamp, pd.Timestamp]] = []
    start = prev = ts[0]
    for t in ts[1:]:
        if t - prev >= gap:
            runs.append((start, prev))
            start = t
        prev = t
    runs.append((start, prev))
    return runs


def episodes_per_week(episodes: Sequence[Episode], weeks: Sequence) -> List[int]:
    """Count episodes per week by onset.

    ``weeks`` are the week starts (UTC); an episode counts for the week whose
    ``[start, start + 7 days)`` holds its ``onset``. Episodes outside every
    given week are not counted.
    """
    starts = [_utc(w) for w in weeks]
    onsets = [_utc(e.onset) for e in episodes]
    return [sum(1 for o in onsets if s <= o < s + _WEEK) for s in starts]


def budget_stats(counts: Sequence[int]) -> Dict[str, Optional[float]]:
    """``{median, p90, max, weeks}`` of episodes per week (``numpy.percentile`` linear p90).

    With no weeks, median, p90 and max are None and ``weeks`` is 0.
    """
    arr = np.asarray(list(counts), dtype="float64")
    if arr.size == 0:
        return {"median": None, "p90": None, "max": None, "weeks": 0}
    return {
        "median": float(np.median(arr)),
        "p90": float(np.percentile(arr, 90)),
        "max": float(arr.max()),
        "weeks": int(arr.size),
    }


def meets_budget(stats: Dict[str, Optional[float]]) -> bool:
    """True when median <= SITE_DETECTOR_BUDGET_MEDIAN and p90 <= SITE_DETECTOR_BUDGET_P90.

    Stats without weeks never meet the budget.
    """
    median, p90 = stats.get("median"), stats.get("p90")
    if not stats.get("weeks") or median is None or p90 is None:
        return False
    return median <= SITE_DETECTOR_BUDGET_MEDIAN and p90 <= SITE_DETECTOR_BUDGET_P90
