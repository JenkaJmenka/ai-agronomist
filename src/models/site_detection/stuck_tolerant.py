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

A rest at saturation (ADR-048 D5). When the bound channel's inventory quantity
(and, where required, unit) is in ``SITE_SATURATION_REST_LEVELS``, a flat window
whose median lies within ``dwell_width`` of that level is cleared like a dwell
value when the rest so far is explained: by the light channel (most of the
rest's light samples are dark) or by the stored humidity band of the regime in
force (it reaches saturation). Everything needed is frozen into
``params["limit_rest"]`` at calibration. Calibration is one pool over all the
clean weeks given; the pooled calibration does not read the season map of the
site context (ADR-048 section 9.2). Without a site context params and episodes
are today's.

Rest levels per season (ADR-090 D1, D2, D3). For a quantity listed in
``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` (read at call time) and a context
with a season map, ``season_rest_levels`` adds, after the pooled calibration,
``params["dwell_values_by_season"]``: per season of the map, the rest levels
the clean weeks of that season rest at in at least two of them, found with the
pooled ``min_hours``, ``tolerance``, ``min_samples`` and ``dwell_width`` and
not cut at ``SITE_DETECTOR_EVIDENCE_MAX_LIST``. A season with more levels than
``SITE_DETECTOR_PARAMS_MAX_LIST`` gets none (never a truncated list). At
detection a flat window is also cleared when its median is within
``dwell_width`` of a level of its sample's season (UTC month): it can only
clear a window. The pooled params, tolerance and window are unchanged; for such
a quantity the season map joins the context signature (ADR-090 D5). An empty
tuple gives the detector of before ADR-090.
Each season level also carries ``max_rest_hours``, the longest rest of its
group in the clean weeks; a flat stretch at that level is cleared by the season
term only while it has rested no longer than that, and is judged as if the level
were not there afterwards (ADR-090 section 9.6.5). Stored params without the
list clear without a bound in time, as before.
For a quantity listed in ``SITE_LIMIT_REST_WITHOUT_EXPLANATION`` the physical
limit is a rest level by itself (ADR-061 D1): ``params["limit_rest"]`` gains
``"always": True`` and such a window is cleared by day and by night, without a
light channel or a stored band. An empty tuple gives ADR-048 D5 exactly.

A heating pipe at rest while heating is not demanded (ADR-055 section 4). When
the bound channel's inventory (role, quantity) is in
``SITE_HEATING_REST_CHANNELS``, a flat window is cleared like a dwell value, at
any level, when heating is not demanded over the same trailing window: per
sample, the indoor air is above the heating setpoint by more than the air
channel's clean noise floor, or (without setpoint data at that sample) the
outdoor air is warmer than the indoor air by more than that margin; the window
is explained when demand data cover at least ``SITE_HEATING_REST_MIN_COVERAGE``
of its samples and at least ``SITE_HEATING_REST_SHARE`` of those are not
demanded. The air, setpoint and outdoor channels are found by inventory role
and quantity and frozen into ``params["heating_rest"]`` at calibration. Without
a site context, or without an air channel and at least one of setpoint and
outdoor, params and episodes are today's.

A minimum duration per channel class (ADR-061 D2). When the bound channel's
inventory quantity is a key of ``SITE_STUCK_MIN_DURATION_HOURS`` (read at call
time), calibration is unchanged but for ``params["min_duration_hours"]``, and a
flagged run is reported only once it has lasted that long from its onset: the
episode's ``detected`` is the first flagged sample at which it has, its onset,
end and evidence are the run's own, and a run that ends earlier is dropped.
Unlike the definitions above, this minimum is a TUNED VALUE (chosen on
2026-12-14 from the episode durations of one tenant file). Without a context,
or for a quantity outside the table, params and episodes are today's.

Nothing here names a channel, a quantity, a unit or a vendor: the channel is
whatever ``selection.scorable`` returns, and every number the test compares
against is calibrated per channel from its clean weeks (search grids in
``src/config.py``). Event time only: no clock is read.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Mapping, MutableMapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    SITE_CONTEXT_LIGHT_QUANTITIES,
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
    SITE_DETECTOR_EVIDENCE_MAX_LIST,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
    SITE_DETECTOR_PARAMS_MAX_LIST,
    SITE_HEATING_DEMAND_AIR,
    SITE_HEATING_DEMAND_OUTDOOR,
    SITE_HEATING_DEMAND_SETPOINT,
    SITE_HEATING_REST_CHANNELS,
    SITE_HEATING_REST_MIN_COVERAGE,
    SITE_HEATING_REST_SHARE,
    SITE_LIMIT_REST_WITHOUT_EXPLANATION,
    SITE_SATURATION_DARK_SHARE,
    SITE_SATURATION_MIN_LIGHT_COVERAGE,
    SITE_SATURATION_REST_LEVELS,
    SITE_SATURATION_SETPOINT_KEY,
    SITE_SATURATION_SETPOINT_LEVEL,
    SITE_STUCK_MIN_DURATION_HOURS,
    SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES,
    STUCK_TOLERANT_MIN_HOURS_GRID,
    STUCK_TOLERANT_TOLERANCE_FACTORS,
)
from src.models.site_detection import light_level, site_context
from src.models.site_detection.budget import budget_stats, meets_budget, merge_runs
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, PlanEntry, SiteContext
from src.models.site_detection.selection import calibrating_reason, scorable, usable

# Definition of the spread statistic (see module docstring): the range between
# these two quantiles of the window's finite samples. A statistic definition,
# not a tuned threshold.
_SPREAD_LOW_Q = 0.05
_SPREAD_HIGH_Q = 0.95

# Quantiles of the clean rolling spread reported in params and evidence, so a
# reader can see how far below clean behaviour a flagged window sits. Reporting
# levels only; nothing is compared against them.
_CLEAN_SPREAD_REPORT_QS: Tuple[float, ...] = (0.01, 0.05, 0.5)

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


def _utc_hours(index: pd.Index) -> np.ndarray:
    """Hour of day of ``index`` in UTC; a naive index is UTC (as ``residual_rule._utc_index``)."""
    idx = pd.DatetimeIndex(index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return idx.hour.to_numpy()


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
    limit_level: Optional[float] = None,
    explained: Optional[np.ndarray] = None,
    heating_explained: Optional[np.ndarray] = None,
    season_dwell: Optional[Tuple[Any, ...]] = None,
) -> np.ndarray:
    """``_FLAG`` / ``_CLEAR`` / ``_UNDECIDED`` per finite sample.

    Flagged: the trailing window lies inside the frame, holds at least
    ``min_samples`` finite samples, its spread is at or below ``tolerance``
    and its median is not within ``dwell_width`` of a dwell value.
    Cleared: the spread is above ``tolerance`` (decisive whatever the sample
    count) or the window rests at a dwell value. Undecided otherwise (window
    starts before the frame, or too few samples to call it flat): an
    undecided sample neither extends nor breaks a run, like a NaN.

    With ``limit_level`` and ``explained`` (ADR-048 D5): a window whose median
    is within ``dwell_width`` of the limit level, at a sample whose rest is
    explained, is treated exactly like a window at a dwell value. Without
    them the result is today's.

    With ``heating_explained`` (ADR-055 section 4): a window at a sample where
    it is true is treated exactly like a window at a dwell value, at any
    level. None gives today's result.

    With ``season_dwell`` = (season name per finite sample, rest levels per
    season name) (ADR-090 D2): a window whose median is within ``dwell_width``
    of a level of its own sample's season is treated exactly like a window at
    a dwell value. None gives today's result.

    A third element of ``season_dwell``, caps per season name (one cap per
    level for a season that has caps; a season without caps has no entry and
    clears without a bound in time), bounds that clear in time (ADR-090
    section 9.6.5): a sample that is flat, inside the frame, with at least
    ``min_samples`` samples and its median within ``dwell_width`` of a capped
    level L is cleared for L only while the time from the window start of the
    first sample of its unbroken stretch of such samples to the sample is at
    most the cap; beyond it L does not clear it. Only samples up to the
    current one are read.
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
    if limit_level is not None and explained is not None:
        at_dwell = at_dwell | (_at_limit(median, limit_level, dwell_width) & explained)
    if heating_explained is not None:
        at_dwell = at_dwell | heating_explained
    if season_dwell is not None:
        seasons, levels_by_season = season_dwell[0], season_dwell[1]
        caps_by_season: Mapping[str, Sequence[float]] = season_dwell[2] if len(season_dwell) > 2 else {}
        for name, levels in levels_by_season.items():
            if not len(levels):
                continue
            in_season = seasons == name
            caps = caps_by_season.get(name)
            if caps is None:
                at_dwell = at_dwell | (in_season & _near_any(median, levels, dwell_width))
                continue
            for level, cap in zip(levels, caps, strict=True):
                near = in_season & _near_any(median, [level], dwell_width)
                near = near & ~_beyond_cap(s, rolled[3], flat & inside & (count >= min_samples) & near, cap)
                at_dwell = at_dwell | near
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
    limit_rest: Optional[Mapping[str, Any]] = None,
    heating_rest: Optional[Mapping[str, Any]] = None,
    season_rest: Optional[Mapping[str, Any]] = None,
) -> Tuple[pd.Series, Tuple[np.ndarray, ...], List[Tuple[int, int, int, bool]], np.ndarray]:
    """Runs as (onset pos, detected pos, end pos, ongoing) over the finite samples.

    The fourth element is the decision per finite sample that the runs were built from.
    ``season_rest`` is a stored ``dwell_values_by_season`` block (ADR-090 D2):
    each finite sample gets the rest levels of its season (UTC month). None
    gives today's result.
    """
    if rolled_cache is None:
        s = _finite_series(frame, key)
        rolled = _rolling(s, min_hours)
    else:
        s, rolled = rolled_cache
    limit_level: Optional[float] = None
    explained: Optional[np.ndarray] = None
    if limit_rest is not None:
        limit_level = float(limit_rest["level"])
        explained = _explained_rest(s, frame, limit_rest, dwell_width)
    heating_explained: Optional[np.ndarray] = None
    if heating_rest is not None:
        heating_explained = _heating_explained(s, frame, heating_rest, rolled[3])
    season_dwell = _season_dwell(s, season_rest) if season_rest is not None else None
    dec = _decisions(
        s,
        _frame_start(frame),
        rolled,
        min_hours,
        min_samples,
        tolerance,
        dwell_values,
        dwell_width,
        limit_level,
        explained,
        heating_explained,
        season_dwell,
    )
    start_idx = rolled[3]
    out = [(int(start_idx[a]), a, b, ongoing) for a, b, ongoing in _runs(s, dec)]
    return s, rolled, out, dec


def _hours_between(index: pd.DatetimeIndex, later: np.ndarray, earlier: np.ndarray) -> np.ndarray:
    """Hours from ``index[earlier]`` to ``index[later]`` per position pair (one formula for calibration and detection)."""
    later = np.asarray(later, dtype="int64")
    earlier = np.asarray(earlier, dtype="int64")
    if later.size == 0:
        return np.zeros(0, dtype="float64")
    return np.asarray((index[later] - index[earlier]) / pd.Timedelta(hours=1), dtype="float64")


def _beyond_cap(s: pd.Series, start_idx: np.ndarray, at_level: np.ndarray, cap: float) -> np.ndarray:
    """Per finite sample: at the level and rested there longer than ``cap`` hours (ADR-090 section 9.6.5).

    The rest so far of an at-level sample i is the time from the window start
    (``start_idx``) of the first sample of the unbroken stretch of at-level
    positions that ends at i, to i. Causal: only positions up to i are read.
    """
    n = at_level.size
    out = np.zeros(n, dtype=bool)
    if n == 0 or not at_level.any():
        return out
    pos = np.flatnonzero(at_level)
    first = _rest_start(at_level)[pos]
    rested = _hours_between(s.index, pos, start_idx[first])
    out[pos] = rested > cap
    return out


def _season_caps(entry: Mapping[str, Any], n_levels: int) -> Optional[List[float]]:
    """The entry's ``max_rest_hours`` as floats when it is a list of ``n_levels`` numbers, else None (no cap).

    Each value must be a number that is not NaN and not below zero; one value
    that is not makes the whole list malformed, and the season has no cap.
    """
    raw = entry.get("max_rest_hours")
    if not isinstance(raw, (list, tuple)) or len(raw) != n_levels:
        return None
    caps: List[float] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or math.isnan(float(v)) or float(v) < 0:
            return None
        caps.append(float(v))
    return caps


def _season_dwell(
    s: pd.Series, season_rest: Mapping[str, Any]
) -> Optional[Tuple[np.ndarray, Dict[str, List[float]], Dict[str, List[float]]]]:
    """(season name per finite sample of ``s``, levels per season, caps per season) from a ``dwell_values_by_season`` block.

    The season of a sample is ``site_context.season_of`` of its timestamp
    with the stored season map (UTC month). None when the block holds no
    season map or no level at all. A season's caps are its stored
    ``max_rest_hours`` when that is a list of numbers, not NaN and not below
    zero, as long as its levels (ADR-090 section 9.6.5); otherwise the
    season has no cap and clears without a bound in time, as params stored
    before the cap do.
    """
    season_map = season_rest.get("season_map")
    seasons = season_rest.get("seasons")
    if not isinstance(season_map, Mapping) or not isinstance(seasons, Mapping):
        return None
    levels: Dict[str, List[float]] = {}
    caps: Dict[str, List[float]] = {}
    for name, entry in seasons.items():
        if isinstance(entry, Mapping):
            values = [float(v) for v in entry.get("levels") or []]
            if values:
                levels[str(name)] = values
                season_caps = _season_caps(entry, len(values))
                if season_caps is not None:
                    caps[str(name)] = season_caps
    if not levels:
        return None
    return site_context.season_of(s.index, season_map), levels, caps


def _week_rests(
    frame: pd.DataFrame,
    key: str,
    min_hours: float,
    min_samples: int,
    tolerance: float,
    dwell_width: float,
    rolled_cache: Optional[Tuple[pd.Series, Tuple]] = None,
) -> List[Tuple[float, float]]:
    """(median level, hours) of each run of one clean week with no dwell exclusion.

    The level is the one ``_week_rest_levels`` gives; the hours run from the
    run's onset (its first flagged sample's window start) to its last flagged
    sample (ADR-090 section 9.6.5).
    """
    s, _, runs, _ = _core(frame, key, min_hours, min_samples, tolerance, (), dwell_width, rolled_cache)
    vals = s.to_numpy()
    if not runs:
        return []
    onsets = np.array([o for o, _, _, _ in runs], dtype="int64")
    ends = np.array([e for _, _, e, _ in runs], dtype="int64")
    hours = _hours_between(s.index, ends, onsets)
    return [(float(np.median(vals[o : e + 1])), float(h)) for (o, _, e, _), h in zip(runs, hours, strict=True)]


def _week_rest_levels(
    frame: pd.DataFrame,
    key: str,
    min_hours: float,
    min_samples: int,
    tolerance: float,
    dwell_width: float,
    rolled_cache: Optional[Tuple[pd.Series, Tuple]] = None,
) -> List[float]:
    """The median level of each run of one clean week with no dwell exclusion.

    The per-week rest levels of the pooled calibration, shared with the rest
    levels per season (ADR-090 D2): the levels of ``_week_rests``.
    """
    return [lvl for lvl, _ in _week_rests(frame, key, min_hours, min_samples, tolerance, dwell_width, rolled_cache)]


def _noise_floor(frames: Sequence[pd.DataFrame], key: str) -> Tuple[float, float]:
    """(robust std of first differences, smallest non-zero step) over clean frames.

    Computed by the shared ``light_level.noise_floor`` (ADR-064 §16.1).
    """
    return light_level.noise_floor([_finite_series(f, key).to_numpy() for f in frames])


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
    levels_by_week: Sequence[List[float]], width: float, cut: bool = True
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
    ``SITE_DETECTOR_EVIDENCE_MAX_LIST`` (the module attribute, read at call
    time); with ``cut=False`` every such value, uncut (the rest levels per
    season, ADR-090 D3).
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
    if cut:
        found = found[:SITE_DETECTOR_EVIDENCE_MAX_LIST]
    return [v for _, v in found]


def _dwell_values_with_rest(
    rests_by_week: Sequence[Sequence[Tuple[float, float]]], width: float
) -> List[Tuple[float, float]]:
    """(dwell value, longest hours of its group's runs) per value of ``_dwell_values(levels, width, cut=False)``.

    ``rests_by_week`` holds per week the (level, hours) pairs of ``_week_rests``.
    The groups, values and order are exactly those of ``_dwell_values`` with
    ``cut=False`` over the levels alone (same sort, same grouping, same
    ranking); each value also carries the longest run of its group, the cap
    of ADR-090 section 9.6.5.
    """
    triples = sorted((lvl, w, hours) for w, rests in enumerate(rests_by_week) for lvl, hours in rests)
    groups: List[List[Tuple[float, int, float]]] = []
    for lvl, w, hours in triples:
        if groups and lvl - groups[-1][0][0] <= width:
            groups[-1].append((lvl, w, hours))
        else:
            groups.append([(lvl, w, hours)])
    found = []
    for g in groups:
        weeks = {w for _, w, _ in g}
        if len(weeks) >= _DWELL_MIN_WEEKS:
            found.append((len(g), float(np.median([lvl for lvl, _, _ in g])), float(max(h for _, _, h in g))))
    found.sort(key=lambda x: (-x[0], x[1]))
    return [(v, h) for _, v, h in found]


def _clean_spread_quantiles(spreads: Sequence[np.ndarray]) -> Dict[str, float]:
    vals = [v[np.isfinite(v)] for v in spreads]
    vals = [v for v in vals if v.size]
    if not vals:
        return {}
    allv = np.concatenate(vals)
    return {f"q{int(round(q * 100)):02d}": float(np.quantile(allv, q)) for q in _CLEAN_SPREAD_REPORT_QS}


# ---------------------------------------------------------------------------
# rest at saturation (ADR-048 D5)
# ---------------------------------------------------------------------------


def _at_limit(values: np.ndarray, level: float, width: float) -> np.ndarray:
    """Within ``width`` of the saturation ``level`` (both the window median and the rest's samples)."""
    return np.abs(np.asarray(values, dtype="float64") - level) <= width


def _aligned_column(frame: pd.DataFrame, key: str, index: pd.DatetimeIndex) -> np.ndarray:
    """``frame[key]`` at the timestamps of ``index`` (NaN where missing; the first finite value per timestamp)."""
    if key not in frame.columns or frame.empty or len(index) == 0:
        return np.full(len(index), np.nan)
    v = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    ser = pd.Series(v.to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True)))
    ser = ser.groupby(level=0).first()
    return ser.reindex(index).to_numpy(dtype="float64")


def _rest_start(at_level: np.ndarray) -> np.ndarray:
    """Per position t, the first position of the run of consecutive at-level samples ending at t (t + 1 when t is not at level)."""
    n = at_level.size
    pos = np.arange(n)
    # Last position <= t that is not at level; the rest starts right after it.
    last_off = np.where(~at_level, pos, -1)
    last_off = np.maximum.accumulate(last_off) if n else last_off
    return last_off + 1


def _explained_rest(
    s: pd.Series, frame: pd.DataFrame, limit_rest: Mapping[str, Any], width: float
) -> np.ndarray:
    """Per finite sample t: is the rest ending at t explained (ADR-048 D5).

    The rest of t is the run of consecutive finite samples within ``width`` of
    the level that ends at t; when t itself is just off the level, the rest
    that ended last before t (the caller clears only while the trailing
    window's median is still at the level). Light:
    the light column is finite for at least ``SITE_SATURATION_MIN_LIGHT_COVERAGE``
    of the rest's samples and at least ``SITE_SATURATION_DARK_SHARE`` of those
    finite light samples are at or below ``dark_level``. Setpoint: the stored
    flag of t's regime, whatever t's own value (the caller already requires
    the window median at the level). Causal: only samples up to t are used.

    With ``limit_rest["always"] is True`` (ADR-061 D1) every sample is
    explained: the physical limit is a rest level by itself.
    """
    n = len(s)
    if n == 0:
        return np.zeros(0, dtype=bool)
    if limit_rest.get("always") is True:
        return np.ones(n, dtype=bool)
    at_level = _at_limit(s.to_numpy(), float(limit_rest["level"]), width)
    explained = np.zeros(n, dtype=bool)

    light = limit_rest.get("light")
    if isinstance(light, Mapping):
        lv = _aligned_column(frame, str(light["channel"]), s.index)
        finite = np.isfinite(lv)
        dark = finite & (np.where(finite, lv, np.inf) <= float(light["dark_level"]))
        cf = np.concatenate(([0], np.cumsum(finite)))
        cd = np.concatenate(([0], np.cumsum(dark)))
        pos = np.arange(n)
        start = _rest_start(at_level)
        n_rest = pos - start + 1
        n_fin = cf[pos + 1] - cf[np.minimum(start, pos + 1)]
        n_dark = cd[pos + 1] - cd[np.minimum(start, pos + 1)]
        covered = (n_fin > 0) & (n_fin >= SITE_SATURATION_MIN_LIGHT_COVERAGE * n_rest)
        mostly_dark = n_dark >= SITE_SATURATION_DARK_SHARE * n_fin
        light_ok = at_level & covered & mostly_dark
        # A sample just off the level whose trailing window still rests there
        # (the first sample after the rest, a single jitter sample) keeps the
        # answer of the rest that ended last before it; still causal.
        last_at = np.maximum.accumulate(np.where(at_level, pos, -1))
        explained |= np.where(last_at >= 0, light_ok[np.maximum(last_at, 0)], False)

    setpoint = limit_rest.get("setpoint")
    if isinstance(setpoint, Mapping):
        day_reaches = bool(setpoint.get("day_reaches"))
        night_reaches = bool(setpoint.get("night_reaches"))
        window = setpoint.get("day_window")
        if isinstance(window, Mapping):
            # The day window is in UTC hours: convert here, not through _finite_series.
            day = site_context.is_day(_utc_hours(s.index), window)
            explained |= np.where(day, day_reaches, night_reaches)
        else:
            explained |= day_reaches

    return explained


def _binding_of(context: SiteContext, key: str) -> Optional[ChannelBinding]:
    """The binding of channel ``key`` in ``context.bindings`` (None when absent)."""
    return next((b for b in context.bindings if b.channel_key == key), None)


def _saturation_level(context: SiteContext, key: str) -> Optional[Tuple[float, str]]:
    """(level, side) when the channel's inventory quantity (and required unit) has a saturation level."""
    binding = _binding_of(context, key)
    if binding is None or binding.quantity not in SITE_SATURATION_REST_LEVELS:
        return None
    level, side, unit = SITE_SATURATION_REST_LEVELS[binding.quantity]
    if unit is not None and binding.unit != unit:
        return None
    return float(level), str(side)


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _band(raw: Any) -> Optional[Tuple[float, float]]:
    """[lo, hi] of two finite numbers with lo < hi, else None."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    lo, hi = _number(raw[0]), _number(raw[1])
    if lo is None or hi is None or not lo < hi:
        return None
    return lo, hi


def _setpoint_explanation(context: SiteContext) -> Optional[Dict[str, Any]]:
    """``{'day_reaches', 'night_reaches', 'day_window'}`` when a stored humidity band reaches saturation.

    The night band falls back to the day band when it is None or absent; a
    night band that is present but malformed does not reach saturation.
    """
    setpoints = context.setpoints
    if not isinstance(setpoints, Mapping):
        return None
    entry = setpoints.get(SITE_SATURATION_SETPOINT_KEY)
    if not isinstance(entry, Mapping):
        return None
    day = _band(entry.get("day"))
    if day is None:
        return None
    day_reaches = day[1] >= SITE_SATURATION_SETPOINT_LEVEL
    night_raw = entry.get("night")
    if night_raw is None:
        night_reaches = day_reaches
    else:
        night = _band(night_raw)
        night_reaches = night is not None and night[1] >= SITE_SATURATION_SETPOINT_LEVEL
    if not (day_reaches or night_reaches):
        return None
    return {
        "day_reaches": bool(day_reaches),
        "night_reaches": bool(night_reaches),
        "day_window": site_context._valid_day_window(context.day_window),
    }


def _limit_rest_spec(bound: Bound, context: Optional[SiteContext]) -> Optional[Dict[str, Any]]:
    """The ``limit_rest`` block computable from ``bound`` and ``context`` alone (light without ``dark_level``).

    None without context, without a saturation level for the bound channel's
    quantity and unit, or without any explanation. A quantity listed in
    ``SITE_LIMIT_REST_WITHOUT_EXPLANATION`` (read at call time) needs none: its
    block gains ``"always": True`` and is returned without light or setpoint
    (ADR-061 D1).
    """
    if context is None or not bound.channels:
        return None
    level = _saturation_level(context, bound.channels[0])
    if level is None:
        return None
    binding = _binding_of(context, bound.channels[0])
    always = binding is not None and binding.quantity in SITE_LIMIT_REST_WITHOUT_EXPLANATION
    block: Dict[str, Any] = {"level": level[0], "side": level[1]}
    light_key = next(
        (
            key
            for key in bound.context_channels
            if (cb := _binding_of(context, key)) is not None and cb.quantity in SITE_CONTEXT_LIGHT_QUANTITIES
        ),
        None,
    )
    if light_key is not None:
        block["light"] = {"channel": light_key}
    setpoint = _setpoint_explanation(context)
    if setpoint is not None:
        block["setpoint"] = setpoint
    if always:
        block["always"] = True
        return block
    if "light" not in block and "setpoint" not in block:
        return None
    return block


def _limit_rest(
    bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame], context: Optional[SiteContext]
) -> Optional[Dict[str, Any]]:
    """The calibrated ``limit_rest`` block: the spec plus the light channel's ``dark_level`` from clean weeks.

    The dark level comes from the shared ``light_level.dark_level`` (ADR-048 D5, ADR-064 §16.1).
    """
    block = _limit_rest_spec(bound, context)
    if block is None:
        return None
    light = block.pop("light", None)
    if light is not None:
        frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
        key = str(light["channel"])
        samples = [_finite_series(f, key).to_numpy() for f in frames]
        dark_level = light_level.dark_level(samples)
        if dark_level is not None:
            block["light"] = {"channel": key, "dark_level": float(dark_level)}
    if block.get("always") is not True and "light" not in block and "setpoint" not in block:
        return None
    return block


# ---------------------------------------------------------------------------
# heating pipe at rest while heating is not demanded (ADR-055 section 4)
# ---------------------------------------------------------------------------


def _role_quantity(binding: ChannelBinding) -> Tuple[str, str]:
    return (binding.role, binding.quantity)


def _is_heating_rest_binding(binding: Optional[ChannelBinding]) -> bool:
    return binding is not None and _role_quantity(binding) in SITE_HEATING_REST_CHANNELS


def _heating_rest_spec(bound: Bound, context: Optional[SiteContext]) -> Optional[Dict[str, Any]]:
    """``{'air', 'setpoint', 'outdoor'}`` (context channel keys, None for a missing source) of a heating pipe.

    Computable from ``bound`` and ``context`` alone. None without context, when
    the bound channel is not a heating pipe, when no context channel is the
    indoor air channel, or when neither a setpoint nor an outdoor channel is
    among the context channels. Roles come from ``context.bindings``.
    """
    if context is None or not bound.channels:
        return None
    if not _is_heating_rest_binding(_binding_of(context, bound.channels[0])):
        return None
    found: Dict[str, Optional[str]] = {"air": None, "setpoint": None, "outdoor": None}
    sources = (
        ("air", tuple(SITE_HEATING_DEMAND_AIR)),
        ("setpoint", tuple(SITE_HEATING_DEMAND_SETPOINT)),
        ("outdoor", tuple(SITE_HEATING_DEMAND_OUTDOOR)),
    )
    for key in bound.context_channels:
        binding = _binding_of(context, key)
        if binding is None:
            continue
        for name, pair in sources:
            if found[name] is None and _role_quantity(binding) == pair:
                found[name] = key
                break
    if found["air"] is None or (found["setpoint"] is None and found["outdoor"] is None):
        return None
    return dict(found)


def _heating_rest(
    bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame], context: Optional[SiteContext]
) -> Optional[Dict[str, Any]]:
    """The calibrated ``heating_rest`` block: the spec plus ``margin`` = the air channel's clean noise floor."""
    spec = _heating_rest_spec(bound, context)
    if spec is None:
        return None
    frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
    air = str(spec["air"])
    if not any(_finite_series(f, air).size for f in frames):
        return None
    robust_std, step = _noise_floor(frames, air)
    margin = max(robust_std, step)
    if not margin > 0.0:
        return None
    return {**spec, "margin": float(margin)}


# ---------------------------------------------------------------------------
# minimum duration per channel class (ADR-061 D2)
# ---------------------------------------------------------------------------


def _min_duration_spec(bound: Bound, context: Optional[SiteContext]) -> Optional[Dict[str, Any]]:
    """``{'hours'}`` when the bound channel's inventory quantity is a key of ``SITE_STUCK_MIN_DURATION_HOURS``.

    The table is read at call time. None without context, without a bound
    channel, when the bound channel has no binding in ``context.bindings`` or
    its quantity is not in the table. The unit is not read, unlike
    ``_saturation_level``, because a duration does not depend on the unit
    (ADR-061 section 4).
    """
    if context is None or not bound.channels:
        return None
    binding = _binding_of(context, bound.channels[0])
    if binding is None or binding.quantity not in SITE_STUCK_MIN_DURATION_HOURS:
        return None
    return {"hours": float(SITE_STUCK_MIN_DURATION_HOURS[binding.quantity])}


def _min_duration(params: Mapping[str, Any]) -> Optional[float]:
    """``params["min_duration_hours"]`` when it is a finite number above 0, else None."""
    value = _number(params.get("min_duration_hours"))
    return value if value is not None and value > 0.0 else None


def _heating_explained(
    s: pd.Series, frame: pd.DataFrame, heating_rest: Mapping[str, Any], start_idx: np.ndarray
) -> np.ndarray:
    """Per finite sample t: is heating not demanded over the trailing window ``[start_idx[t], t]``.

    Per sample i: with setpoint data at i, not demanded = air - setpoint >
    margin; else with outdoor data at i, not demanded = outdoor - air >
    margin; else i has no demand data. A missing or all-NaN column is a
    source without data. Explained when the window's samples with demand
    data are at least ``SITE_HEATING_REST_MIN_COVERAGE`` of its samples and at
    least ``SITE_HEATING_REST_SHARE`` of them are not demanded. Causal.
    """
    n = len(s)
    if n == 0:
        return np.zeros(0, dtype=bool)
    margin = float(heating_rest["margin"])

    def column(name: str) -> np.ndarray:
        key = heating_rest.get(name)
        if key is None:
            return np.full(n, np.nan)
        return _aligned_column(frame, str(key), s.index)

    air, setpoint, outdoor = column("air"), column("setpoint"), column("outdoor")
    air_ok = np.isfinite(air)
    by_setpoint = air_ok & np.isfinite(setpoint)
    by_outdoor = air_ok & np.isfinite(outdoor) & ~by_setpoint
    with np.errstate(invalid="ignore"):
        not_demanded = np.where(
            by_setpoint,
            (air - setpoint) > margin,
            np.where(by_outdoor, (outdoor - air) > margin, False),
        )
    known = by_setpoint | by_outdoor
    ck = np.concatenate(([0], np.cumsum(known)))
    cn = np.concatenate(([0], np.cumsum(not_demanded & known)))
    pos = np.arange(n)
    window_count = pos - start_idx + 1
    known_count = ck[pos + 1] - ck[start_idx]
    not_demanded_count = cn[pos + 1] - cn[start_idx]
    return (
        (known_count > 0)
        & (known_count >= SITE_HEATING_REST_MIN_COVERAGE * window_count)
        & (not_demanded_count >= SITE_HEATING_REST_SHARE * known_count)
    )


# ---------------------------------------------------------------------------
# rest levels per season (ADR-090 D1, D2, D3, D5)
# ---------------------------------------------------------------------------


def _season_rest_spec(bound: Bound, context: Optional[SiteContext]) -> Optional[Dict[str, Any]]:
    """``{'season_map': {str month: name}, 'rest_cap': 'longest_clean_rest'}`` when the bound quantity gets rest levels per season.

    The table ``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` is read at call time.
    None without context, without a season map, without a bound channel, when
    the bound channel has no binding in ``context.bindings`` or its quantity
    is not in the table. The constant ``rest_cap`` mark changes the context
    signature of such a binding once, so it recalibrates and gets the caps
    (ADR-090 section 9.6.5, D5).
    """
    if context is None or context.season_map is None or not bound.channels:
        return None
    binding = _binding_of(context, bound.channels[0])
    if binding is None or binding.quantity not in SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES:
        return None
    return {
        "season_map": {str(k): str(v) for k, v in context.season_map.items()},
        "rest_cap": "longest_clean_rest",
    }


# ---------------------------------------------------------------------------
# detector
# ---------------------------------------------------------------------------


class StuckTolerantDetector:
    """Jitter-tolerant stuck detector (SiteDetector, ADR-030 §6)."""

    detector_id = "stuck_tolerant"
    lookback_hours: float = float(max(STUCK_TOLERANT_MIN_HOURS_GRID))
    accepts_site_context = True
    # ADR-090 D2, D4: the runner may call ``season_rest_levels`` after
    # ``calibrate`` with rest weeks per season (tested with ``is True``).
    rest_levels_per_season = True
    # A humidity episode at its saturation limit assumes a transpiring crop (ADR-107 D6).
    declares_crop_assumption = True

    def assumes_crop(self, bound: Bound, context: Optional[SiteContext], episode: Episode) -> bool:
        """True only for an episode frozen in the limit-rest zone of a quantity that needs no explanation.

        The bound channel's binding quantity must be in
        ``SITE_LIMIT_REST_WITHOUT_EXPLANATION`` (read at call time) and have a
        saturation level (``_saturation_level``, quantity and unit), and the
        evidence ``frozen_level`` must lie within the evidence ``dwell_width``
        of that level, as ``_at_limit`` defines the zone (ADR-107 D6, ADR-108
        D1). False without context, for any other binding, and when either
        evidence value is missing or not finite (an episode stored before
        ``dwell_width`` joined the evidence). ``tolerance`` is never the width.
        """
        if context is None or not bound.channels:
            return False
        key = bound.channels[0]
        binding = _binding_of(context, key)
        if binding is None or binding.quantity not in SITE_LIMIT_REST_WITHOUT_EXPLANATION:
            return False
        level = _saturation_level(context, key)
        if level is None:
            return False
        evidence = episode.evidence if isinstance(episode.evidence, Mapping) else {}
        frozen = _number(evidence.get("frozen_level"))
        width = _number(evidence.get("dwell_width"))
        if frozen is None or width is None:
            return False
        return bool(_at_limit(np.array([frozen]), level[0], width)[0])

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per scorable binding, binding_key = channel_key.

        ``context_channels`` holds the first usable light binding (inventory
        order, quantity in ``SITE_CONTEXT_LIGHT_QUANTITIES``) other than the
        bound channel itself, or () when there is none (ADR-048 D5). For a
        heating pipe (``SITE_HEATING_REST_CHANNELS``) it is followed by the
        first usable indoor air, heating setpoint and outdoor air binding,
        each only when present (ADR-055 section 4).
        """
        lights = [b for b in usable(bindings) if b.quantity in SITE_CONTEXT_LIGHT_QUANTITIES]
        demand_pairs = (
            tuple(SITE_HEATING_DEMAND_AIR),
            tuple(SITE_HEATING_DEMAND_SETPOINT),
            tuple(SITE_HEATING_DEMAND_OUTDOOR),
        )
        out: List[PlanEntry] = []
        for b in scorable(bindings):
            light = next((lb for lb in lights if lb is not b and lb != b), None)
            context_channels: Tuple[str, ...] = (light.channel_key,) if light is not None else ()
            if _is_heating_rest_binding(b):
                for pair in demand_pairs:
                    match = next(
                        (
                            db
                            for db in usable(bindings)
                            if db is not b and db != b and _role_quantity(db) == pair
                        ),
                        None,
                    )
                    if match is not None and match.channel_key not in context_channels:
                        context_channels = context_channels + (match.channel_key,)
            out.append(Bound(b.channel_key, (b.channel_key,), context_channels))
        return out

    # -- site context (ADR-048 D1, D5, section 9.2; ADR-090 D5) --------------

    def context_signature(self, bound: Bound, context: Optional[SiteContext]) -> Optional[str]:
        """Digest of the ``limit_rest`` rule (without ``dark_level``) and the ``heating_rest`` rule (without ``margin``).

        None when nothing applies; a binding without a heating spec gets the
        same value as from ``limit_rest`` alone (None parts are dropped). The
        pooled calibration does not read the season map (ADR-048 section 9.2);
        the rest levels per season of a quantity in
        ``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` do, so for such a quantity
        the context's season map is the part ``season_rest`` (ADR-090 D5). For
        any other quantity, or without a season map, that part is None and is
        dropped: the signature is the one of before ADR-090.
        """
        if context is None:
            return None
        return site_context.context_signature(
            {
                "limit_rest": _limit_rest_spec(bound, context),
                "heating_rest": _heating_rest_spec(bound, context),
                "min_duration": _min_duration_spec(bound, context),
                "season_rest": _season_rest_spec(bound, context),
            }
        )

    # -- calibrate ---------------------------------------------------------

    def calibrate(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
    ) -> Dict[str, Any]:
        """One calibration over all the clean weeks given; ``limit_rest`` when explained (ADR-048 D5, section 9.2).

        The search does not read the season map of ``context`` (its only
        effect here is the signature of a quantity with rest levels per season,
        ADR-090 D5; the levels themselves are added by ``season_rest_levels``).
        Without context, or with a
        context that gives no ``limit_rest``, the params are today's, key for key.
        ``heating_rest`` is added for a heating pipe with an indoor air channel
        of positive clean noise floor and a setpoint or outdoor channel
        (ADR-055 section 4), whether or not the params are usable.
        ``min_duration_hours`` is added for a quantity in
        ``SITE_STUCK_MIN_DURATION_HOURS`` (ADR-061 D2), whether or not the
        params are usable; the search itself is unchanged.
        """
        params = self._calibrate_weeks(bound, clean_frames_by_week)
        limit_rest = _limit_rest(bound, clean_frames_by_week, context)
        if limit_rest is not None:
            params["limit_rest"] = copy.deepcopy(limit_rest)
        signature = self.context_signature(bound, context)
        if signature is not None:
            params["site_context_signature"] = signature
        heating_rest = _heating_rest(bound, clean_frames_by_week, context)
        if heating_rest is not None:
            params["heating_rest"] = copy.deepcopy(heating_rest)
        min_duration = _min_duration_spec(bound, context)
        if min_duration is not None:
            params["min_duration_hours"] = min_duration["hours"]
        return params

    def _calibrate_weeks(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        """Learn (min_hours, tolerance, dwell values) from one set of clean weeks."""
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
                levels_by_week = [
                    _week_rest_levels(f, key, min_hours, min_samples, tolerance, dwell_width, c)
                    for f, c in zip(frames, cached, strict=True)
                ]
                dwell = _dwell_values(levels_by_week, dwell_width)
                counts = []
                for f, c in zip(frames, cached, strict=True):
                    _, _, runs, _ = _core(f, key, min_hours, min_samples, tolerance, dwell, dwell_width, c)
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

    # -- rest levels per season (ADR-090 D2, D3) ----------------------------

    def wants_season_rest_levels(self, bound: Bound, context: Optional[SiteContext]) -> bool:
        """True when ``season_rest_levels`` would add levels for this binding (ADR-090 section 9.5.2, A1).

        True only for a bound channel whose inventory quantity is in
        ``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` (read at call time) and a
        ``context`` with a season map. The runner asks it per binding before
        it chooses rest weeks. It rests on the same rule as
        ``season_rest_levels`` and ``context_signature``, so the three agree.
        """
        return _season_rest_spec(bound, context) is not None

    def season_rest_levels(
        self,
        bound: Bound,
        params: Mapping[str, Any],
        rest_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
        week_levels_cache: Optional[MutableMapping[Any, Any]] = None,
    ) -> Dict[str, Any]:
        """A deep copy of ``params``, plus ``dwell_values_by_season`` for a listed quantity (ADR-090 D2).

        The key is added only when the bound channel's inventory quantity is in
        ``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` (read at call time),
        ``params["usable"]`` is true, ``context`` has a season map and
        ``rest_frames_by_week`` is not empty; otherwise the copy equals
        ``params``. The inputs are never mutated; every pooled key keeps its
        value.

        Per season name of the map: the rest weeks whose season
        (``site_context.week_season`` of a timestamp key, else of the frame's
        first sample) is that season; per week, the median levels of the runs
        that the pooled calibration builds for its dwell values, with the
        pooled ``min_hours``, ``min_samples``, ``tolerance`` and
        ``dwell_width``; the season's levels are ``_dwell_values`` of those
        weeks **without** the cut at ``SITE_DETECTOR_EVIDENCE_MAX_LIST`` (D3).
        When a season has more levels than ``SITE_DETECTOR_PARAMS_MAX_LIST``
        (read at call time) its ``levels`` are ``[]`` and ``over_limit`` is
        true: the list is never truncated.

        Value: ``{"season_map": {str month: name}, "seasons": {name: {"weeks":
        n, "count": k, "over_limit": bool, "levels": [...], "max_rest_hours":
        [...]}}}``. ``max_rest_hours`` is parallel to ``levels`` (``[]`` when
        over the limit): per level, the longest run, in hours from onset to
        last flagged sample, among the runs of its group, the cap that
        detection applies to that level (ADR-090 section 9.6.5).

        ``week_levels_cache`` (ADR-090 section 9.5.2, A2): None computes every
        rest week's rests, as before. With a mapping, a week's (level, hours)
        list is looked up under ``(channel key, week key, min_hours,
        min_samples, tolerance, dwell_width)`` (the four values as used above),
        computed and stored on a miss; a new list is always taken into the
        result, so a cached list is never shared with it. The caller owns the mapping and
        guarantees that within one mapping a week key always names the same
        frame; the detector stores nothing between calls (ADR-030 section 3.2).
        The returned value is the same with or without a cache.
        """
        out = copy.deepcopy(dict(params))
        spec = _season_rest_spec(bound, context)
        if spec is None or not params.get("usable") or not rest_frames_by_week:
            return out
        smap: Dict[str, str] = spec["season_map"]
        key = bound.channels[0]
        min_hours = float(params["min_hours"])
        min_samples = int(params["min_samples"])
        tolerance = float(params["tolerance"])
        dwell_width = float(params.get("dwell_width", tolerance))
        by_season: Dict[str, List[List[Tuple[float, float]]]] = {name: [] for name in site_context.season_names(smap)}
        for week in sorted(rest_frames_by_week, key=str):
            frame = rest_frames_by_week[week]
            name = site_context.week_season_of(week, frame, smap)
            if name is None:
                continue
            if week_levels_cache is None:
                by_season[name].append(_week_rests(frame, key, min_hours, min_samples, tolerance, dwell_width))
                continue
            cache_key = (key, week, min_hours, min_samples, tolerance, dwell_width)
            cached = week_levels_cache.get(cache_key)
            if cached is None:
                cached = _week_rests(frame, key, min_hours, min_samples, tolerance, dwell_width)
                week_levels_cache[cache_key] = cached
            by_season[name].append(list(cached))
        seasons: Dict[str, Dict[str, Any]] = {}
        for name, rests_by_week in by_season.items():
            found = _dwell_values_with_rest(rests_by_week, dwell_width)
            over_limit = len(found) > SITE_DETECTOR_PARAMS_MAX_LIST
            seasons[name] = {
                "weeks": len(rests_by_week),
                "count": len(found),
                "over_limit": bool(over_limit),
                "levels": [] if over_limit else [float(v) for v, _ in found],
                "max_rest_hours": [] if over_limit else [float(h) for _, h in found],
            }
        out["dwell_values_by_season"] = {"season_map": dict(smap), "seasons": seasons}
        return out

    # -- detect ------------------------------------------------------------

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """Episodes where the trailing min_hours window is flat within tolerance."""
        return self._detect_one(bound, frame, params)

    def _detect_one(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        if not params.get("usable"):
            return []
        key = bound.channels[0]
        min_hours = float(params["min_hours"])
        tolerance = float(params["tolerance"])
        dwell = [float(v) for v in params.get("dwell_values", [])]
        dwell_width = float(params.get("dwell_width", tolerance))
        limit_rest = params.get("limit_rest")
        heating_rest = params.get("heating_rest")
        season_rest = params.get("dwell_values_by_season")
        s, _, runs, dec = _core(
            frame,
            key,
            min_hours,
            int(params["min_samples"]),
            tolerance,
            dwell,
            dwell_width,
            limit_rest=limit_rest if isinstance(limit_rest, Mapping) else None,
            heating_rest=heating_rest if isinstance(heating_rest, Mapping) else None,
            season_rest=season_rest if isinstance(season_rest, Mapping) else None,
        )
        vals = s.to_numpy()
        ts = s.index
        min_duration = _min_duration(params)
        flagged: Optional[np.ndarray] = None
        if min_duration is not None and runs:
            flagged = dec == _FLAG
        episodes = []
        for onset_p, det_p, end_p, ongoing in runs:
            if flagged is not None and min_duration is not None:
                # ADR-061 D2: reported at the first flagged sample at which the
                # run has lasted the minimum from its onset; dropped otherwise.
                need = pd.Timedelta(hours=min_duration)
                pos = np.arange(det_p, end_p + 1)
                ok = flagged[det_p : end_p + 1] & ((ts[det_p : end_p + 1] - ts[onset_p]) >= need)
                if not ok.any():
                    continue
                det_p = int(pos[np.argmax(ok)])
            seg = vals[onset_p : end_p + 1]
            evidence = {
                "frozen_level": float(np.median(seg)),
                "spread": _spread(seg),
                "tolerance": tolerance,
                # The width the limit-rest rule used: assumes_crop reads it (ADR-108 D1).
                "dwell_width": dwell_width,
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
