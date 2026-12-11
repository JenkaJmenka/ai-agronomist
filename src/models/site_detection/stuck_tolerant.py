"""Jitter-tolerant stuck detector on any measured channel (ADR-030 §6).

A frozen sensor that still reports a little noise ("jittered freeze") is not
found by the wall-clock stuck gate of ``stuck_fault_detector.py``: that gate
compares each sample with the frozen value inside a fixed per-channel epsilon.
This detector instead asks whether the channel's *robust spread* over a
trailing wall-clock window is at or below a tolerance learned from the
channel's own clean weeks.

Spread statistic: the 5th-95th percentile range of the finite samples in the
window. A percentile range rather than max-min, because a single jitter
outlier (or a single quantisation flip) inside an otherwise frozen window must
not hide the freeze; rather than the standard deviation, because the range is
on the same footing as the channel's quantisation step (a window holding one
value has range exactly 0, whatever the unit) and is less pulled by a few
large deviations.

Second statistic, inside the same test: the window must also have
std(x) <= std(dx), i.e. lag-1 autocorrelation <= 1/2 (see
``_MAX_PERSISTENCE_RATIO``). The spread alone cannot tell a jittered freeze
from a clean quiet period (a diurnal peak is flat within noise for about two
hours): white jitter has no persistence, a real signal does.

A window resting at one of the channel's clean dwell values (a level the clean
data itself rests at in at least two weeks, e.g. a sensor floor at night) is
not a fault.

Nothing here names a channel, a quantity, a unit or a vendor: the channel is
whatever ``selection.scorable`` returns, and every number the test compares
against is calibrated per channel from its clean weeks (search grids in
``src/config.py``). Event time only: no clock is read.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
    SITE_DETECTOR_EVIDENCE_MAX_LIST,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
    STUCK_TOLERANT_MIN_HOURS_GRID,
    STUCK_TOLERANT_TOLERANCE_FACTORS,
)
from src.models.site_detection.budget import budget_stats, meets_budget, merge_runs
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, PlanEntry
from src.models.site_detection.selection import calibrating_reason, scorable

# Definition of the spread statistic (see module docstring): the range between
# these two quantiles of the window's finite samples. A statistic definition,
# not a tuned threshold.
_SPREAD_LOW_Q = 0.05
_SPREAD_HIGH_Q = 0.95

# Quantiles of the clean rolling spread reported in params and evidence, so a
# reader can see how far below clean behaviour a flagged window sits. Reporting
# levels only; nothing is compared against them.
_CLEAN_SPREAD_REPORT_QS: Tuple[float, ...] = (0.01, 0.05, 0.5)

# Normal-consistency factor: 1.4826 * MAD estimates the standard deviation of
# Gaussian data. A mathematical constant, not a tuned value.
_MAD_TO_STD = 1.4826

# min_samples is at least this fraction of the samples the clean cadence
# expects in min_hours (ADR-030 §6 / PR-7 brief: "at least half").
_MIN_SAMPLES_FRACTION = 0.5

# A dwell value must be seen in at least this many distinct clean weeks
# (PR-7 brief): one week alone could be an unnoticed fault.
_DWELL_MIN_WEEKS = 2

# Tolerance factor 0.0 means "half the smallest non-zero step" (exact freeze
# on quantised data); see STUCK_TOLERANT_TOLERANCE_FACTORS.
_HALF = 0.5

# Second statistic of the same test (PR-7 brief item 4): a window is flat only
# if std(x) <= _MAX_PERSISTENCE_RATIO * std(first differences). For a series
# with lag-1 autocorrelation r, var(dx) = 2 var(x) (1 - r), so a ratio of 1
# is exactly r <= 1/2: white jitter around a frozen level (r = 0, ratio
# 1/sqrt(2)) passes, a real slowly varying signal (r near 1) does not. The
# bound follows from that identity; it is not tuned to any measurement. Only
# first differences of at most ``tolerance`` enter std(dx): a step larger than
# the tolerance cannot be the jitter of a flat window, and one such step at the
# window's edge (the last sample of a fault, say) would otherwise inflate
# std(dx) and pass a clean window. A window of zero spread is flat without
# this check (both stds are 0).
_MAX_PERSISTENCE_RATIO = 1.0

# Decision per finite sample.
_FLAG = 1
_CLEAR = 0
_UNDECIDED = -1


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _finite_series(frame: pd.DataFrame, key: str) -> pd.Series:
    """The channel's finite samples, sorted by UTC timestamp."""
    if key not in frame.columns or frame.empty:
        return pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))
    s = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    idx = pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))
    s = pd.Series(s.to_numpy(), index=idx).sort_index()
    s = s[np.isfinite(s.to_numpy())]
    return s[~s.index.duplicated(keep="first")]


def _frame_start(frame: pd.DataFrame) -> Optional[pd.Timestamp]:
    if frame.empty:
        return None
    return pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True)).min()


def _spread(values: np.ndarray) -> float:
    if values.size == 0:
        return 0.0
    lo, hi = np.quantile(values, [_SPREAD_LOW_Q, _SPREAD_HIGH_Q])
    return float(hi - lo)


def _window_var(
    values: np.ndarray, lo: np.ndarray, hi: np.ndarray, keep: Optional[np.ndarray] = None
) -> np.ndarray:
    """Sample variance of the kept ``values[lo:hi + 1]`` per position (NaN when fewer than 2)."""
    if keep is None:
        keep = np.ones(values.shape, dtype=bool)
    v = np.where(keep, values, 0.0)
    c0 = np.concatenate(([0.0], np.cumsum(keep.astype("float64"))))
    c1 = np.concatenate(([0.0], np.cumsum(v)))
    c2 = np.concatenate(([0.0], np.cumsum(v * v)))
    n = c0[hi + 1] - c0[lo]
    s1 = c1[hi + 1] - c1[lo]
    s2 = c2[hi + 1] - c2[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        var = (s2 - s1 * s1 / n) / (n - 1.0)
    var = np.where(n >= 2, np.maximum(var, 0.0), np.nan)
    return var


def _rolling(s: pd.Series, min_hours: float) -> Tuple[np.ndarray, ...]:
    """Per finite sample t, over the finite samples in [t - min_hours, t]:
    (spread, count, median, window-start index, var(x), first differences).

    The tolerance-free parts of the test, computed once per ``min_hours``.
    """
    if s.empty:
        empty = np.array([], dtype="float64")
        return empty, empty, empty, np.array([], dtype="int64"), empty, empty
    window = pd.Timedelta(hours=min_hours)
    r = s.rolling(window, closed="both")
    spread = (r.quantile(_SPREAD_HIGH_Q) - r.quantile(_SPREAD_LOW_Q)).to_numpy()
    median = r.median().to_numpy()
    ts = s.index.asi8
    pos = np.arange(ts.size)
    start_idx = np.searchsorted(ts, (s.index - window).asi8, side="left")
    count = (pos - start_idx + 1).astype("float64")
    vals = s.to_numpy()
    centred = vals - float(np.median(vals))
    var_x = _window_var(centred, start_idx, pos)
    return spread, count, median, start_idx, var_x, np.diff(vals)


def _persistence_ok(rolled: Tuple[np.ndarray, ...], tolerance: float) -> np.ndarray:
    """std(x) <= _MAX_PERSISTENCE_RATIO * std(dx) per window (see the constant).

    ``dx`` are the differences between consecutive samples both inside the
    window, so the statistic depends on nothing outside it, and only those of
    magnitude at most ``tolerance``.
    """
    spread, _, _, start_idx, var_x, diffs = rolled
    n = spread.size
    pos = np.arange(n)
    # diffs[j] = x[j + 1] - x[j]; inside the window: j in [start_idx, pos - 1].
    hi = pos - 1
    has_two = (hi - start_idx + 1) >= 2
    var_d = np.full(n, np.nan)
    if has_two.any():
        keep = np.abs(diffs) <= tolerance
        var_d[has_two] = _window_var(diffs, start_idx[has_two], hi[has_two], keep)
    with np.errstate(invalid="ignore"):
        ok = var_x <= (_MAX_PERSISTENCE_RATIO ** 2) * var_d
    return np.where(np.isnan(var_x) | np.isnan(var_d), False, ok) | (spread == 0.0)


def _near_any(levels: np.ndarray, dwell_values: Sequence[float], width: float) -> np.ndarray:
    out = np.zeros(levels.shape, dtype=bool)
    for d in dwell_values:
        out |= np.abs(levels - float(d)) <= width
    return out


def _decisions(
    s: pd.Series,
    frame_start: Optional[pd.Timestamp],
    rolled: Tuple[np.ndarray, ...],
    min_hours: float,
    min_samples: int,
    tolerance: float,
    dwell_values: Sequence[float],
    dwell_width: float,
) -> np.ndarray:
    """``_FLAG`` / ``_CLEAR`` / ``_UNDECIDED`` per finite sample.

    Flagged: the trailing window lies inside the frame, holds at least
    ``min_samples`` finite samples, its spread is at or below ``tolerance``
    and its median is not within ``dwell_width`` of a dwell value.
    Cleared: the spread is above ``tolerance`` (decisive whatever the sample
    count) or the window rests at a dwell value. Undecided otherwise (window
    starts before the frame, or too few samples to call it flat): an
    undecided sample neither extends nor breaks a run, like a NaN.
    """
    spread, count, median = rolled[0], rolled[1], rolled[2]
    persistent_ok = _persistence_ok(rolled, tolerance)
    n = spread.size
    out = np.full(n, _UNDECIDED, dtype="int8")
    if n == 0:
        return out
    inside = np.ones(n, dtype=bool)
    if frame_start is not None:
        inside = (s.index - pd.Timedelta(hours=min_hours)) >= frame_start
    flat = (spread <= tolerance) & persistent_ok
    at_dwell = _near_any(median, dwell_values, dwell_width)
    out[~flat] = _CLEAR
    # Persistence alone is undecidable on too few samples: only a spread
    # above tolerance is decisive whatever the count.
    out[(spread <= tolerance) & ~persistent_ok & (count < min_samples)] = _UNDECIDED
    out[flat & at_dwell & inside] = _CLEAR
    out[flat & ~at_dwell & inside & (count >= min_samples)] = _FLAG
    return out


def _runs(
    s: pd.Series, decisions: np.ndarray
) -> List[Tuple[int, int, bool]]:
    """Maximal flagged runs as (first flagged pos, last flagged pos, ongoing).

    Positions index the finite samples. Flagged samples less than
    ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` apart are one run (``merge_runs``);
    so are flagged samples separated only by NaN or undecided samples.
    """
    flag_pos = np.flatnonzero(decisions == _FLAG)
    if flag_pos.size == 0:
        return []
    ts = s.index
    # group id: increments at each cleared sample, so flagged samples with no
    # cleared sample between them share a group (NaN/undecided bridge).
    group = np.cumsum(decisions == _CLEAR)
    pos_of_ts = {ts[p]: p for p in flag_pos}
    spans = merge_runs([ts[p] for p in flag_pos], SITE_DETECTOR_EPISODE_GAP_MINUTES)
    merged: List[List[int]] = []
    for start, end in spans:
        a, b = pos_of_ts[start], pos_of_ts[end]
        if merged and group[merged[-1][1]] == group[a]:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    cleared_after = np.flatnonzero(decisions == _CLEAR)
    last_clear = int(cleared_after[-1]) if cleared_after.size else -1
    out: List[Tuple[int, int, bool]] = []
    for i, (a, b) in enumerate(merged):
        ongoing = i == len(merged) - 1 and last_clear < b
        out.append((a, b, ongoing))
    return out


def _core(
    frame: pd.DataFrame,
    key: str,
    min_hours: float,
    min_samples: int,
    tolerance: float,
    dwell_values: Sequence[float],
    dwell_width: float,
    rolled_cache: Optional[Tuple[pd.Series, Tuple]] = None,
) -> Tuple[pd.Series, Tuple, List[Tuple[int, int, int, bool]]]:
    """Runs as (onset pos, detected pos, end pos, ongoing) over the finite samples."""
    if rolled_cache is None:
        s = _finite_series(frame, key)
        rolled = _rolling(s, min_hours)
    else:
        s, rolled = rolled_cache
    dec = _decisions(s, _frame_start(frame), rolled, min_hours, min_samples, tolerance, dwell_values, dwell_width)
    start_idx = rolled[3]
    out = [(int(start_idx[a]), a, b, ongoing) for a, b, ongoing in _runs(s, dec)]
    return s, rolled, out


def _noise_floor(frames: Sequence[pd.DataFrame], key: str) -> Tuple[float, float]:
    """(robust std of first differences, smallest non-zero step) over clean frames."""
    diffs = []
    for f in frames:
        s = _finite_series(f, key)
        if s.size > 1:
            diffs.append(np.diff(s.to_numpy()))
    if not diffs:
        return 0.0, 0.0
    d = np.concatenate(diffs)
    mad = float(np.median(np.abs(d - np.median(d))))
    robust_std = _MAD_TO_STD * mad
    absd = np.abs(d)
    nonzero = absd[absd > 0.0]
    step = float(nonzero.min()) if nonzero.size else 0.0
    return robust_std, step


def _cadence_seconds(frames: Sequence[pd.DataFrame], key: str) -> Optional[float]:
    gaps = []
    for f in frames:
        s = _finite_series(f, key)
        if s.size > 1:
            g = np.diff(s.index.asi8) / 1e9
            gaps.append(g[g > 0])
    if not gaps:
        return None
    g = np.concatenate(gaps)
    return float(np.median(g)) if g.size else None


def _dwell_values(
    levels_by_week: Sequence[List[float]], width: float
) -> List[float]:
    """Levels the clean data rests at in at least ``_DWELL_MIN_WEEKS`` weeks.

    ``levels_by_week`` holds, per clean week, the median level of each run in
    which the clean data rested within the candidate tolerance for at least
    the candidate duration. Two rests are at the same value when their levels
    differ by at most ``width`` = min(tolerance, noise floor): a real rest
    level (a sensor floor, a saturation, an exact setpoint) repeats to within
    the channel's noise, whereas quiet windows that happen to be flat at a
    different level each day would, at a wide tolerance, coincide by chance
    and excuse most of the channel's range. Levels are sorted and grouped so
    that a group spans at most ``width`` (no chaining). A group seen in enough
    distinct weeks is a dwell value (its median). Most frequent first, at most
    ``SITE_DETECTOR_EVIDENCE_MAX_LIST``.
    """
    pairs = sorted((lvl, w) for w, levels in enumerate(levels_by_week) for lvl in levels)
    groups: List[List[Tuple[float, int]]] = []
    for lvl, w in pairs:
        if groups and lvl - groups[-1][0][0] <= width:
            groups[-1].append((lvl, w))
        else:
            groups.append([(lvl, w)])
    found = []
    for g in groups:
        weeks = {w for _, w in g}
        if len(weeks) >= _DWELL_MIN_WEEKS:
            found.append((len(g), float(np.median([lvl for lvl, _ in g]))))
    found.sort(key=lambda x: (-x[0], x[1]))
    return [v for _, v in found[:SITE_DETECTOR_EVIDENCE_MAX_LIST]]


def _clean_spread_quantiles(spreads: Sequence[np.ndarray]) -> Dict[str, float]:
    vals = [v[np.isfinite(v)] for v in spreads]
    vals = [v for v in vals if v.size]
    if not vals:
        return {}
    allv = np.concatenate(vals)
    return {f"q{int(round(q * 100)):02d}": float(np.quantile(allv, q)) for q in _CLEAN_SPREAD_REPORT_QS}


# ---------------------------------------------------------------------------
# detector
# ---------------------------------------------------------------------------


class StuckTolerantDetector:
    """Jitter-tolerant stuck detector (SiteDetector, ADR-030 §6)."""

    detector_id = "stuck_tolerant"
    lookback_hours: float = float(max(STUCK_TOLERANT_MIN_HOURS_GRID))

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per scorable binding, binding_key = channel_key."""
        return [Bound(b.channel_key, (b.channel_key,)) for b in scorable(bindings)]

    # -- calibrate ---------------------------------------------------------

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        """Learn (min_hours, tolerance, dwell values) from clean weeks only."""
        key = bound.channels[0]
        frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
        n_weeks = len(frames)
        if n_weeks < SITE_DETECTOR_MIN_CLEAN_WEEKS:
            return {"usable": False, "reason": calibrating_reason(n_weeks, SITE_DETECTOR_MIN_CLEAN_WEEKS)}
        robust_std, step = _noise_floor(frames, key)
        noise_floor = max(robust_std, step)
        cadence = _cadence_seconds(frames, key)
        base = {
            "noise_floor": float(noise_floor),
            "diff_robust_std": float(robust_std),
            "smallest_step": float(step),
            "cadence_seconds": None if cadence is None else float(cadence),
            "weeks": n_weeks,
        }
        if cadence is None or noise_floor <= 0.0:
            return {"usable": False, "reason": "no varying clean data", **base}

        for min_hours in sorted(STUCK_TOLERANT_MIN_HOURS_GRID):
            expected = min_hours * 3600.0 / cadence + 1.0
            min_samples = int(math.ceil(_MIN_SAMPLES_FRACTION * expected))
            cached = []
            for f in frames:
                s = _finite_series(f, key)
                cached.append((s, _rolling(s, min_hours)))
            for factor in sorted(STUCK_TOLERANT_TOLERANCE_FACTORS, reverse=True):
                tolerance = _HALF * step if factor == 0.0 else factor * noise_floor
                dwell_width = min(tolerance, noise_floor)
                # Rest levels per week with no dwell exclusion.
                levels_by_week = []
                for f, c in zip(frames, cached, strict=True):
                    s, _, runs = _core(f, key, min_hours, min_samples, tolerance, (), dwell_width, c)
                    vals = s.to_numpy()
                    levels_by_week.append([float(np.median(vals[o : e + 1])) for o, _, e, _ in runs])
                dwell = _dwell_values(levels_by_week, dwell_width)
                counts = []
                for f, c in zip(frames, cached, strict=True):
                    _, _, runs = _core(f, key, min_hours, min_samples, tolerance, dwell, dwell_width, c)
                    counts.append(len(runs))
                stats = budget_stats(counts)
                if meets_budget(stats):
                    return {
                        "usable": True,
                        **base,
                        "min_hours": float(min_hours),
                        "tolerance_factor": float(factor),
                        "tolerance": float(tolerance),
                        "min_samples": min_samples,
                        "dwell_values": dwell,
                        "dwell_width": float(dwell_width),
                        "clean_spread_quantiles": _clean_spread_quantiles([c[1][0] for c in cached]),
                        "clean_budget": stats,
                    }
        return {
            "usable": False,
            "reason": f"no (min_hours, tolerance) pair of "
            f"{len(STUCK_TOLERANT_MIN_HOURS_GRID) * len(STUCK_TOLERANT_TOLERANCE_FACTORS)} meets the alert budget on clean weeks",
            **base,
        }

    # -- detect ------------------------------------------------------------

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """Episodes where the trailing min_hours window is flat within tolerance."""
        if not params.get("usable"):
            return []
        key = bound.channels[0]
        min_hours = float(params["min_hours"])
        tolerance = float(params["tolerance"])
        dwell = [float(v) for v in params.get("dwell_values", [])]
        dwell_width = float(params.get("dwell_width", tolerance))
        s, _, runs = _core(frame, key, min_hours, int(params["min_samples"]), tolerance, dwell, dwell_width)
        vals = s.to_numpy()
        ts = s.index
        episodes = []
        for onset_p, det_p, end_p, ongoing in runs:
            seg = vals[onset_p : end_p + 1]
            evidence = {
                "frozen_level": float(np.median(seg)),
                "spread": _spread(seg),
                "tolerance": tolerance,
                "min_hours": min_hours,
                "clean_spread_quantiles": dict(params.get("clean_spread_quantiles", {})),
                "duration_hours": float((ts[end_p] - ts[onset_p]).total_seconds() / 3600.0),
                "sample_count": int(seg.size),
            }
            episodes.append(
                Episode(
                    channel=key,
                    channels=(key,),
                    onset=ts[onset_p],
                    detected=ts[det_p],
                    end=None if ongoing else ts[end_p],
                    ongoing=bool(ongoing),
                    evidence=evidence,
                )
            )
        return episodes
