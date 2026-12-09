"""Alerts, episodes, recall with clean coincidence, Wilson interval, alert budget.

Definitions (ADR-029 §2.3 step 5, §3.2; ADR-016 A.1):

* **Episode:** a maximal run of alerts on one channel (and one detector tag);
  alerts less than ``gap_minutes`` (60) apart belong to the same episode.
* **Hit:** an alert on one of the event's channels with a timestamp in
  ``[onset, end + 60 min]`` (both ends included). An *any-channel hit* is an
  alert on any channel in the same window.
* **Clean coincidence:** the same windows scored on the alerts of the clean run.
* **Budget:** episodes per clean week, counted by episode start: median, p90
  (linear interpolation), max and sum, per detector tag and in total.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from tests.research.injection.faults import HIT_WINDOW_AFTER_END, FaultEvent
from tests.research.injection.weeks import WEEK, week_start

WILSON_Z_95 = 1.959963984540054


def _utc(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


@dataclass(frozen=True)
class Alert:
    """One flagged sample. ``detector`` is an optional tag for the budget breakdown."""

    channel: str
    timestamp: pd.Timestamp
    detector: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "timestamp", _utc(self.timestamp))


@dataclass(frozen=True)
class Episode:
    channel: str
    start: pd.Timestamp
    end: pd.Timestamp
    alerts: int
    detector: str = ""


def episodes(alerts: Iterable[Alert], gap_minutes: float = 60) -> list[Episode]:
    """Maximal runs per (detector, channel); runs less than ``gap_minutes`` apart merge."""
    gap = pd.Timedelta(minutes=gap_minutes)
    by_key: dict[tuple[str, str], list[pd.Timestamp]] = defaultdict(list)
    for a in alerts:
        by_key[(a.detector, a.channel)].append(a.timestamp)
    out: list[Episode] = []
    for (detector, channel), stamps in sorted(by_key.items()):
        stamps = sorted(set(stamps))
        start = prev = stamps[0]
        count = 1
        for ts in stamps[1:]:
            if ts - prev < gap:
                count += 1
            else:
                out.append(Episode(channel, start, prev, count, detector))
                start, count = ts, 1
            prev = ts
        out.append(Episode(channel, start, prev, count, detector))
    return sorted(out, key=lambda e: (e.start, e.detector, e.channel))


def hit_window(event: FaultEvent) -> tuple[pd.Timestamp, pd.Timestamp]:
    """``[onset, end + 60 min]``, both ends included."""
    return _utc(event.onset), _utc(event.end) + HIT_WINDOW_AFTER_END


def _first_in_window(event: FaultEvent, stamps_by_channel, any_stamps) -> tuple:
    lo, hi = hit_window(event)
    first_channel = None
    for ch in event.channels:
        for ts in stamps_by_channel.get(ch, ()):
            if lo <= ts <= hi and (first_channel is None or ts < first_channel):
                first_channel = ts
    any_hit = any(lo <= ts <= hi for ts in any_stamps)
    return first_channel, any_hit


@dataclass(frozen=True)
class RecallResult:
    events: int
    hits: int
    any_channel_hits: int
    clean_hits: int
    clean_any_channel_hits: int
    delays_minutes: tuple[float, ...]  # onset -> first channel alert, per hit event

    @property
    def median_delay_minutes(self) -> float | None:
        return float(np.median(self.delays_minutes)) if self.delays_minutes else None


def recall_and_coincidence(
    events: Sequence[FaultEvent], fault_alerts: Iterable[Alert], clean_alerts: Iterable[Alert]
) -> RecallResult:
    """Hits on the fault run and on the clean run, in the same windows."""

    def index(alerts):
        by_ch: dict[str, list[pd.Timestamp]] = defaultdict(list)
        every: list[pd.Timestamp] = []
        for a in alerts:
            by_ch[a.channel].append(a.timestamp)
            every.append(a.timestamp)
        return by_ch, every

    fault_ch, fault_any = index(fault_alerts)
    clean_ch, clean_any = index(clean_alerts)
    hits = any_hits = clean_hits = clean_any_hits = 0
    delays: list[float] = []
    for event in events:
        first, any_hit = _first_in_window(event, fault_ch, fault_any)
        if first is not None:
            hits += 1
            delays.append((first - _utc(event.onset)).total_seconds() / 60.0)
        any_hits += any_hit
        c_first, c_any = _first_in_window(event, clean_ch, clean_any)
        clean_hits += c_first is not None
        clean_any_hits += c_any
    return RecallResult(len(events), hits, any_hits, clean_hits, clean_any_hits, tuple(delays))


def wilson_interval(hits: int, n: int, z: float = WILSON_Z_95) -> tuple[float, float]:
    """Wilson score interval for ``hits / n`` (95 % by default). ``n == 0`` gives (0, 1)."""
    if n <= 0:
        return (0.0, 1.0)
    if not 0 <= hits <= n:
        raise ValueError(f"hits={hits} outside 0..{n}")
    p = hits / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _summary(counts: Sequence[int]) -> dict:
    arr = np.asarray(counts, dtype="float64")
    if arr.size == 0:
        return {"weeks": 0, "median": None, "p90": None, "max": None, "sum": 0}
    return {
        "weeks": int(arr.size),
        "median": float(np.median(arr)),
        "p90": float(np.percentile(arr, 90)),
        "max": int(arr.max()),
        "sum": int(arr.sum()),
    }


def budget(clean_alerts: Iterable[Alert], weeks: Sequence[int]) -> dict:
    """Episodes per clean week (by episode start), per detector tag and in total."""
    eps = episodes(clean_alerts)
    weeks = list(weeks)

    def per_week(selected: list[Episode]) -> list[int]:
        counts = []
        for k in weeks:
            start = week_start(k)
            counts.append(sum(1 for e in selected if start <= e.start < start + WEEK))
        return counts

    detectors = sorted({e.detector for e in eps})
    total = per_week(eps)
    return {
        "total": {**_summary(total), "per_week": dict(zip(map(str, weeks), total))},
        "per_detector": {
            d: _summary(per_week([e for e in eps if e.detector == d])) for d in detectors
        },
    }
