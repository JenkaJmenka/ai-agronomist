"""Probe of the setpoint rule D24a on the real upload (ADR-101 sections 11.8.4, 11.8.5, 11.8.9; T-SP-1, T-SP-1b).

The rule is applied in test code to what the product computed and stored in the
scratch site of ONE real upload, and the rule episodes are scored against R14 and
counted in the windows of R02, R11, R12 and R13. Counts only: no file under
``src/`` changes and no behaviour changes. Nothing of the rule is a parameter of
this module; the one typed number is the day (and the half of it).

Rule D24a: rule D24 as fixed by ADR-101 section 11.8.4, with the one sentence on
merging amended by section 11.8.9:

- air = the usable binding (status in ``SITE_DETECTOR_USABLE_STATUSES``) of
  (role, quantity) ``SITE_HEATING_DEMAND_AIR``; with several, the one whose
  channel_key is an expected channel of R14. setpoint = the first usable binding
  in inventory order of ``SITE_HEATING_DEMAND_SETPOINT`` (their count is reported);
- ``deficit(t) = setpoint(t) - air(t)`` where both are finite;
- cadence = the median positive gap in seconds between consecutive finite air
  samples of the calibration weeks; ``min_samples = ceil(0.5 * 86400 / cadence)``;
- ``deficit24(t)`` = the mean of deficit over the trailing window ``(t - 24 h, t]``,
  defined when that window holds at least ``min_samples`` deficit samples, computed
  inside the frame it is given (a week frame starts with no history);
- calibration weeks = the keys of ``budget['week_counts']`` of the stored
  ``stuck_tolerant`` row whose channels are exactly ``[air]``, each the frame
  ``[start, start + 7 days)``; noise = ``max(robust_std, step)`` of
  ``light_level.noise_floor`` over the air samples of those weeks; peak = the largest
  defined deficit24 over them, each week by itself; ``threshold = max(peak, noise)``;
  not usable when no deficit24 is defined in any calibration week or noise is not
  above 0;
- detection on ONE frame of [air, setpoint] over the whole file: a sample is
  flagged when ``deficit24(t) > threshold``; flagged samples less than one window
  (24 h) apart are merged by ``budget.merge_runs`` at the window in minutes (D24a);
  one merged run is one rule episode, from its first to its last flagged sample.

The verdict is one word, the first that applies: ``no_binding``, ``not_usable``,
``missed``, ``pieces``, ``limits``, ``normal_week``, ``go``.

To re-measure what the Mac run M5 counted (rule D24), the report also scores the
target on the same flagged samples merged at ``SITE_DETECTOR_EPISODE_GAP_MINUTES``
(``site_gap_runs``); the verdict never reads them.

The probe's raw result HOLDS LEVELS (threshold, noise, peaks, timestamps) and never
leaves the process; only the counts-only report is written and printed (ids,
names, counts, integer week numbers, integer percents, booleans and three length
words; checked by ``score._check_value`` before the file is written).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.setpoint_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports
are inside functions and limited to ``src.config``
(``SITE_DETECTOR_EPISODE_GAP_MINUTES``, read by ``site_gap_runs`` only;
``SITE_DETECTOR_USABLE_STATUSES``, ``SITE_HEATING_DEMAND_AIR``, ``SITE_HEATING_DEMAND_SETPOINT``),
``src.models.site_detection.light_level`` (``noise_floor``),
``src.models.site_detection.budget`` (``merge_runs``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``),
``src.api.services.site_detection_data`` (``load_channel_frame``) and
``src.db.models`` (``SiteDetector``); plus ``episodes`` of this package (which
imports the product), imported inside functions too.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.control_set import run, schema, score, stuck_probe

MODULE = "tests.research.control_set.setpoint_probe"
REPORT_FILE = "control_set_setpoint_probe.json"

RULE = "D24a"
SOURCE = "setpoint_not_reached"
CALIBRATION_DETECTOR = "stuck_tolerant"
TARGET_ID = "R14"
WINDOW_IDS: tuple[str, ...] = ("R02", "R11", "R12", "R13")
NORMAL_IDS: tuple[str, ...] = ("R11", "R12", "R13")

# Rule D24's one typed number: the day; deficit24 needs half of the samples a day holds at the clean cadence.
DAY = pd.Timedelta(hours=24)
DAY_SECONDS = 86400
HALF = 0.5

NO_BINDING = "no_binding"
NOT_USABLE = "not_usable"
MISSED = "missed"
PIECES = "pieces"
LIMITS = "limits"
NORMAL_WEEK = "normal_week"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NOT_USABLE, MISSED, PIECES, LIMITS, NORMAL_WEEK, GO)

# Report bands (words only reach the report).
LENGTH_UNDER_1_DAY = "under_1_day"
LENGTH_1_TO_7_DAYS = "1_to_7_days"
LENGTH_OVER_7_DAYS = "over_7_days"
GAP_BANDS: tuple[str, ...] = ("under_60_min", "60_to_360_min", "360_min_to_1_day", "over_1_day")

WEEK = dt.timedelta(days=7)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# the statistic (pure; no product import)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def finite_series(frame: pd.DataFrame, key: str) -> pd.Series:
    """The finite samples of column ``key``, sorted by UTC timestamp, the first of a duplicate kept."""
    if key not in frame.columns or frame.empty:
        return pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))
    values = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    s = pd.Series(values.to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))).sort_index()
    s = s[np.isfinite(s.to_numpy())]
    return s[~s.index.duplicated(keep="first")]


def deficit(frame: pd.DataFrame, air: str, setpoint: str) -> pd.Series:
    """``setpoint(t) - air(t)`` at the samples where both are finite."""
    a = finite_series(frame, air)
    s = finite_series(frame, setpoint)
    both = a.index.intersection(s.index)
    return (s.loc[both] - a.loc[both]).sort_index()


def cadence_seconds(frames: Sequence[pd.DataFrame], air: str) -> float | None:
    """The median positive gap in seconds between consecutive finite air samples, pooled over ``frames``."""
    gaps = []
    for f in frames:
        s = finite_series(f, air)
        if s.size > 1:
            g = np.diff(s.index.asi8) / 1e9
            gaps.append(g[g > 0])
    if not gaps:
        return None
    g = np.concatenate(gaps)
    return float(np.median(g)) if g.size else None


def min_samples_for(cadence: float | None) -> int | None:
    """``ceil(0.5 * 86400 / cadence)``; None without a positive cadence."""
    if cadence is None or not cadence > 0:
        return None
    return int(math.ceil(HALF * DAY_SECONDS / cadence))


def deficit24(deficit_series: pd.Series, min_samples: int | None) -> pd.Series:
    """The mean of ``deficit_series`` over ``(t - 24 h, t]`` at each of its samples; NaN with fewer than ``min_samples``.

    Computed on the series it is given only (no history before its first sample).
    """
    s = deficit_series.sort_index().astype("float64")
    if s.empty or min_samples is None:
        return pd.Series(np.nan, index=s.index, dtype="float64")
    return s.rolling(DAY, closed="right", min_periods=min_samples).mean()


def _largest(series: pd.Series) -> float | None:
    values = series.to_numpy(dtype="float64")
    values = values[np.isfinite(values)]
    return float(values.max()) if values.size else None


def calibrate(frame: pd.DataFrame, air: str, setpoint: str, week_starts: Sequence[dt.datetime]) -> dict[str, Any]:
    """Rule D24's calibration on the weeks ``[start, start + 7 days)`` of ``frame`` (HOLDS LEVELS).

    ``{'cadence', 'min_samples', 'noise', 'peak', 'week_peaks', 'threshold', 'usable'}``.
    """
    from src.models.site_detection.light_level import noise_floor

    weeks = [stuck_probe.week_frame(frame, start) for start in week_starts]
    cadence = cadence_seconds(weeks, air)
    min_samples = min_samples_for(cadence)
    robust_std, step = noise_floor([finite_series(w, air).to_numpy() for w in weeks])
    noise = max(robust_std, step)
    week_peaks = [_largest(deficit24(deficit(w, air, setpoint), min_samples)) for w in weeks]
    defined = [p for p in week_peaks if p is not None]
    peak = max(defined) if defined else None
    usable = peak is not None and noise > 0.0
    return {
        "cadence": cadence,
        "min_samples": min_samples,
        "noise": float(noise),
        "peak": peak,
        "week_peaks": week_peaks,
        "threshold": max(peak, noise) if usable else None,
        "usable": usable,
    }


def flagged_samples(frame: pd.DataFrame, air: str, setpoint: str, threshold: float,
                    min_samples: int | None) -> pd.DatetimeIndex:
    """The samples of ``frame`` where ``deficit24(t) > threshold``."""
    d24 = deficit24(deficit(frame, air, setpoint), min_samples)
    return d24.index[(d24 > threshold).to_numpy()]


def merged_runs(flagged: Sequence[Any]) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Rule D24a: ``budget.merge_runs`` of the flagged samples at the window :data:`DAY` in minutes.

    Flagged samples less than one window apart are judged on partly the same readings, so they are one episode.
    """
    from src.models.site_detection.budget import merge_runs

    return merge_runs(list(flagged), DAY / pd.Timedelta(minutes=1))


def site_gap_runs(flagged: Sequence[Any]) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """``budget.merge_runs`` at ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` (rule D24): only to re-measure what M5 counted."""
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES
    from src.models.site_detection.budget import merge_runs

    return merge_runs(list(flagged), SITE_DETECTOR_EPISODE_GAP_MINUTES)


def rule_episode(air: str, start: Any, end: Any) -> dict[str, Any]:
    """The normalised form the score reads."""
    return {"channels": [str(air)], "start": _utc(start).isoformat(), "end": _utc(end).isoformat(),
            "sources": [SOURCE]}


def length_band(start: Any, end: Any) -> str:
    """under_1_day (< 1 day), 1_to_7_days (1 to 7 days, both included), over_7_days (> 7 days)."""
    length = _utc(end) - _utc(start)
    if length < DAY:
        return LENGTH_UNDER_1_DAY
    if length <= WEEK:
        return LENGTH_1_TO_7_DAYS
    return LENGTH_OVER_7_DAYS


def gap_band(minutes: float) -> str:
    """under_60_min (< 60), 60_to_360_min (60 to < 360), 360_min_to_1_day (360 to < 1440), over_1_day (>= 1440)."""
    if minutes < 60:
        return GAP_BANDS[0]
    if minutes < 360:
        return GAP_BANDS[1]
    if minutes < 1440:
        return GAP_BANDS[2]
    return GAP_BANDS[3]


# ---------------------------------------------------------------------------
# channels and the raw result (HOLDS LEVELS: never leaves the process)
# ---------------------------------------------------------------------------


def choose_channels(bindings: Sequence[Any], target_channels: Sequence[str]) -> dict[str, Any]:
    """``{'air', 'setpoint', 'setpoint_channels'}`` from the inventory bindings (rule D24's channels)."""
    from src.config import SITE_DETECTOR_USABLE_STATUSES, SITE_HEATING_DEMAND_AIR, SITE_HEATING_DEMAND_SETPOINT

    usable = [b for b in bindings if str(b.status) in tuple(SITE_DETECTOR_USABLE_STATUSES)]
    airs = [b for b in usable if (b.role, b.quantity) == tuple(SITE_HEATING_DEMAND_AIR)]
    setpoints = [b for b in usable if (b.role, b.quantity) == tuple(SITE_HEATING_DEMAND_SETPOINT)]
    if len(airs) > 1:
        wanted = {str(c) for c in target_channels}
        airs = [b for b in airs if str(b.channel_key) in wanted]
    return {
        "air": str(airs[0].channel_key) if airs else None,
        "setpoint": str(setpoints[0].channel_key) if setpoints else None,
        "setpoint_channels": len(setpoints),
    }


def raw_base(channels: Mapping[str, Any], file_start: Any, file_end: Any) -> dict[str, Any]:
    """The raw result of a probe that found no binding (no frame read, nothing computed)."""
    return {
        "no_binding": True,
        "air_channel": channels.get("air"),
        "setpoint_channel": channels.get("setpoint"),
        "setpoint_channels": int(channels.get("setpoint_channels") or 0),
        "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
        "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
        "calibration_weeks": [],
        "usable": False,
        "threshold": None,
        "cadence": None,
        "air_samples": 0,
        "deficit_samples": 0,
        "flagged": [],
        "episodes": [],
        "episode_facts": [],
        "episodes_at_site_gap": [],
        "weeks": [],
    }


def analyse(frame: pd.DataFrame, *, air: str, setpoint: str, setpoint_channels: int,
            week_starts: Sequence[dt.datetime], file_start: Any, file_end: Any) -> dict[str, Any]:
    """Rule D24a on ``frame`` (the whole file) with the calibration weeks ``week_starts``: the raw result.

    ``episodes_at_site_gap`` holds the same flagged samples merged by :func:`site_gap_runs` (M5's count).
    """
    from tests.research.control_set import episodes

    raw = raw_base({"air": air, "setpoint": setpoint, "setpoint_channels": setpoint_channels},
                   file_start, file_end)
    origin = episodes.week_origin(file_start)
    starts = sorted({_utc(s) for s in week_starts})
    raw["no_binding"] = origin is None or not starts
    if raw["no_binding"]:
        return raw
    calib = calibrate(frame, air, setpoint, starts)
    calibration_weeks = sorted({int(episodes.week_index(origin, s)) for s in starts})
    d = deficit(frame, air, setpoint)
    raw.update(
        calibration_weeks=calibration_weeks,
        usable=bool(calib["usable"]),
        threshold=calib["threshold"],
        noise=calib["noise"],
        peak=calib["peak"],
        cadence=calib["cadence"],
        min_samples=calib["min_samples"],
        air_samples=int(finite_series(frame, air).size),
        deficit_samples=int(d.size),
    )
    flagged = (flagged_samples(frame, air, setpoint, calib["threshold"], calib["min_samples"])
               if calib["usable"] else pd.DatetimeIndex([], tz="UTC"))
    last_deficit = d.index[-1] if d.size else None
    first_deficit = d.index[0] if d.size else None
    runs = merged_runs(flagged)
    raw["flagged"] = [t.to_pydatetime() for t in flagged]
    raw["episodes"] = [rule_episode(air, s, e) for s, e in runs]
    raw["episode_facts"] = [
        {"week": int(episodes.week_index(origin, s)), "length": length_band(s, e),
         "reaches_file_end": last_deficit is not None and pd.Timestamp(e) == last_deficit,
         # The trailing window is shorter than a day by construction in the frame's first day.
         "starts_in_first_day": first_deficit is not None and pd.Timestamp(s) - first_deficit < DAY}
        for s, e in runs
    ]
    raw["episodes_at_site_gap"] = [rule_episode(air, s, e) for s, e in site_gap_runs(flagged)]
    weeks: list[dict[str, Any]] = []
    end = _utc(file_end)
    last_week = int(episodes.week_index(origin, end)) if end is not None else -1
    flagged_series = pd.Series(1, index=flagged)
    for w in range(0, last_week + 1):
        start = origin + w * WEEK
        week_peak = _largest(deficit24(deficit(stuck_probe.week_frame(frame, start), air, setpoint),
                                       calib["min_samples"]))
        idx = flagged_series.index
        weeks.append({
            "week": w,
            "in_calibration": w in calibration_weeks,
            "defined": week_peak is not None,
            "peak": week_peak,
            "flagged_samples": int(((idx >= start) & (idx < start + WEEK)).sum()),
        })
    raw["weeks"] = weeks
    return raw


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def _target_channels(cases: Sequence[Mapping[str, Any]], target_id: str = TARGET_ID) -> list[str]:
    for c in cases:
        if c.get("id") == target_id:
            return [str(k) for k in (c["expected"].get("channels") or [])]
    return []


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings
    from src.db.models import SiteDetector
    from tests.research.control_set import episodes

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    channels = choose_channels(bindings, _target_channels(cases))
    raw = raw_base(channels, file_start, file_end)
    air, setpoint = channels["air"], channels["setpoint"]
    if air is None or setpoint is None or file_start is None or file_end is None:
        return raw
    rows = (await db.execute(select(SiteDetector).where(
        SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
        SiteDetector.detector_id == CALIBRATION_DETECTOR,
    ))).scalars().all()
    mine = sorted((r for r in rows if [str(c) for c in (r.channels or [])] == [air]), key=lambda r: str(r.binding_key))
    week_starts = stuck_probe._week_starts(copy.deepcopy(mine[0].budget)) if mine else []
    if not week_starts:
        return raw
    frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                     until=file_end + _TICK, channel_keys=[air, setpoint])
    return await asyncio.to_thread(
        analyse, frame, air=air, setpoint=setpoint, setpoint_channels=channels["setpoint_channels"],
        week_starts=week_starts, file_start=file_start, file_end=file_end,
    )


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, usable: bool, r14: Mapping[str, Any], windows: Mapping[str, int],
               normal_ids: Sequence[str] = NORMAL_IDS) -> str:
    """The first that applies: no_binding, not_usable, missed, pieces, limits, normal_week, go."""
    if no_binding:
        return NO_BINDING
    if not usable:
        return NOT_USABLE
    matched = int(r14.get("matched") or 0)
    if matched == 0:
        return MISSED
    if matched > 1:
        return PIECES
    if r14.get("result") == score.FAIL:
        return LIMITS
    if sum(int(windows.get(i) or 0) for i in normal_ids) > 0:
        return NORMAL_WEEK
    return GO


def _by_id(cases: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(c["id"]): c for c in cases}


def gaps_in_period(flagged: Sequence[Any], cadence: float | None, case: Mapping[str, Any]) -> dict[str, int]:
    """Gaps between consecutive flagged samples longer than one cadence step, both ends in ``expected.period``."""
    lo, hi = score._ts(case["expected"]["period"]["start"]), score._ts(case["expected"]["period"]["end"])
    return gaps_between(flagged, cadence, lo, hi)


def gaps_in_window(flagged: Sequence[Any], cadence: float | None, case: Mapping[str, Any]) -> dict[str, int]:
    """As :func:`gaps_in_period`, both ends in ``score._window`` of the case (the period with its tolerances)."""
    lo, hi = score._window(case)
    return gaps_between(flagged, cadence, lo, hi)


def gaps_between(flagged: Sequence[Any], cadence: float | None, lo: dt.datetime, hi: dt.datetime) -> dict[str, int]:
    """Gaps between consecutive flagged samples longer than one cadence step, both ends in ``[lo, hi]``, per band."""
    out = {band: 0 for band in GAP_BANDS}
    if cadence is None:
        return out
    stamps = sorted(_utc(t) for t in flagged)
    for a, b in zip(stamps, stamps[1:]):
        seconds = (b - a).total_seconds()
        if seconds > cadence and lo <= a and b <= hi:
            out[gap_band(seconds / 60.0)] += 1
    return out


def _percent(peak: Any, threshold: Any, usable: bool) -> int | None:
    if not usable or peak is None or threshold is None or not threshold > 0:
        return None
    return max(0, int(math.floor(100.0 * float(peak) / float(threshold))))


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], *,
                 set_version: Any, cases_sha256: str, commit: str, target_id: str | None = None,
                 window_ids: Sequence[str] | None = None, normal_ids: Sequence[str] | None = None) -> dict[str, Any]:
    """The counts-only report of a raw result; checked by ``score._check_value`` before it is returned.

    The case ids default to :data:`TARGET_ID`, :data:`WINDOW_IDS` and :data:`NORMAL_IDS`.
    """
    target_id = TARGET_ID if target_id is None else target_id
    window_ids = WINDOW_IDS if window_ids is None else tuple(window_ids)
    normal_ids = NORMAL_IDS if normal_ids is None else tuple(normal_ids)
    by_id = _by_id(cases)
    target = by_id[target_id]
    eps = [dict(e) for e in raw.get("episodes") or []]
    facts = list(raw.get("episode_facts") or [])
    if raw.get("file_start") is None or raw.get("file_end") is None:
        scored = score.score_case(target, eps, types, file_start=None, file_end=None, error="no_file_span")
    else:
        scored = score.score_case(target, eps, types, file_start=raw["file_start"], file_end=raw["file_end"])
    r14 = {"result": str(scored["result"]), "reason": scored["reason"], "matched": int(scored["matched"])}
    # M5's count again: the same flagged samples merged at SITE_DETECTOR_EPISODE_GAP_MINUTES (site_gap_runs).
    site_eps = [dict(e) for e in raw.get("episodes_at_site_gap") or []]
    if raw.get("file_start") is None or raw.get("file_end") is None:
        site_scored = score.score_case(target, site_eps, types, file_start=None, file_end=None, error="no_file_span")
    else:
        site_scored = score.score_case(target, site_eps, types, file_start=raw["file_start"],
                                       file_end=raw["file_end"])
    windows = {}
    for cid in window_ids:
        lo, hi = score._window(by_id[cid])
        windows[cid] = sum(1 for e in eps if score._overlaps(e, lo, hi))
    t_lo, t_hi = score._window(target)
    outside = [
        {"week": int(f["week"]), "length": str(f["length"]), "reaches_file_end": bool(f["reaches_file_end"])}
        for e, f in zip(eps, facts, strict=True) if not score._overlaps(e, t_lo, t_hi)
    ]
    every_episode = [
        {"week": int(f["week"]), "length": str(f["length"]), "reaches_file_end": bool(f["reaches_file_end"]),
         "starts_in_first_day": bool(f["starts_in_first_day"]), "overlaps_r14": bool(score._overlaps(e, t_lo, t_hi))}
        for e, f in sorted(zip(eps, facts, strict=True), key=lambda pair: score._ts(pair[0]["start"]))
    ]
    no_binding = bool(raw.get("no_binding"))
    usable = bool(raw.get("usable")) and not no_binding
    air_samples = int(raw.get("air_samples") or 0)
    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(no_binding=no_binding, usable=usable, r14=r14, windows=windows,
                              normal_ids=normal_ids),
        "air_channel": None if raw.get("air_channel") is None else str(raw["air_channel"]),
        "setpoint_channel": None if raw.get("setpoint_channel") is None else str(raw["setpoint_channel"]),
        "setpoint_channels": int(raw.get("setpoint_channels") or 0),
        "calibration_weeks": [int(w) for w in raw.get("calibration_weeks") or []],
        "usable": usable,
        "coverage_percent": (int(math.floor(100.0 * int(raw.get("deficit_samples") or 0) / air_samples))
                             if air_samples else None),
        "r14": r14,
        "windows": windows,
        "episodes_total": len(eps),
        "episodes_outside_r14": outside,
        "episodes": every_episode,
        "r14_matched_at_site_gap": int(site_scored["matched"]),
        "episodes_total_at_site_gap": len(site_eps),
        "gaps_in_r14": gaps_in_period(raw.get("flagged") or [], raw.get("cadence"), target),
        "gaps_in_r14_window": gaps_in_window(raw.get("flagged") or [], raw.get("cadence"), target),
        "weeks": [
            {
                "week": int(w["week"]),
                "in_calibration": bool(w["in_calibration"]),
                "defined": bool(w["defined"]),
                "peak_percent": _percent(w.get("peak"), raw.get("threshold"), usable) if w["defined"] else None,
                "flagged_samples": int(w["flagged_samples"]),
            }
            for w in raw.get("weeks") or []
        ],
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (as ``stuck_probe.check_counts_only``)."""
    stuck_probe.check_counts_only(report)


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict and the rule, one ``outside`` line per episode outside R14, one ``episode``
    line per rule episode, one ``gaps`` and one ``gaps_window`` line, one ``week`` line per week."""
    r14 = report["r14"]
    windows = " ".join(f"{k}={v}" for k, v in report["windows"].items())
    lines = [
        f"setpoint probe: verdict={report['verdict']} r14={r14['result']} reason={r14['reason'] or '-'} "
        f"matched={r14['matched']} {windows} air={report['air_channel']} setpoint={report['setpoint_channel']} "
        f"setpoint_channels={report['setpoint_channels']} usable={report['usable']} "
        f"coverage_percent={report['coverage_percent']} episodes_total={report['episodes_total']} "
        f"calibration_weeks={','.join(str(w) for w in report['calibration_weeks']) or '-'} "
        f"rule={report['rule']} matched_at_site_gap={report['r14_matched_at_site_gap']}"
    ]
    for e in report["episodes_outside_r14"]:
        lines.append(f"outside week={e['week']} length={e['length']} reaches_file_end={e['reaches_file_end']}")
    for e in report["episodes"]:
        lines.append(f"episode week={e['week']} length={e['length']} reaches_file_end={e['reaches_file_end']} "
                     f"starts_in_first_day={e['starts_in_first_day']} overlaps_r14={e['overlaps_r14']}")
    lines.append("gaps " + " ".join(f"{k}={v}" for k, v in report["gaps_in_r14"].items()))
    lines.append("gaps_window " + " ".join(f"{k}={v}" for k, v in report["gaps_in_r14_window"].items()))
    for w in report["weeks"]:
        lines.append(f"week {w['week']} in_calibration={w['in_calibration']} defined={w['defined']} "
                     f"peak_percent={w['peak_percent']} flagged_samples={w['flagged_samples']}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", type=Path, required=True, help="directory outside the repository")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    args = parser.parse_args(argv)

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the setpoint probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    from tests.research.control_set import episodes

    cases_path = Path(args.cases)
    doc = schema.load_cases(cases_path)
    types = schema.load_types(cases_path.with_name("types.json"))
    cases = list(doc["cases"])
    result = episodes.run_upload(tenant, calibration=True, probe=make_probe(cases))
    report = build_report(result["probe"], cases, types, set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(cases_path), commit=run._git("rev-parse", "HEAD"))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
