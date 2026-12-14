"""Validation of relation hypotheses on a site's clean data (ADR-064 §5).

A hypothesis (``relation_catalogue.Hypothesis``) becomes a link of a
greenhouse's relation graph only when that greenhouse's clean weeks confirm
it. Everything in a greenhouse follows the day, so a raw correlation confirms
every pair. The rule here removes the shared daily cycle (trailing
time-of-day profile, causal) and tests the lagged correlation against a null
that keeps that cycle (the driver shifted by whole days).

The rule and its levels are FIXED in ADR-064 §5 before any run on real data;
they live in ``src/config.py`` (``RELATION_GRAPH_*``) and nothing here tunes
them. Nothing in the product calls this module in stage 1 (ADR-064 §8).

Pure functions on pandas frames. A *frame* has a tz-aware UTC DatetimeIndex
at a regular cadence and one float column per channel key; a channel key is
opaque and is never read to decide anything. This module imports nothing from
the vendor, API or database packages. No function can tell injected or faulty
data from clean data: it sees frames and weeks only.
"""

from __future__ import annotations

import logging
import math
import types
import warnings
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from src.config import (
    RELATION_GRAPH_LAG_GRID_MINUTES,
    RELATION_GRAPH_MIN_ABS_CORRELATION,
    RELATION_GRAPH_MIN_WEEK_HOURS,
    RELATION_GRAPH_NULL_SHIFT_DAYS,
    RELATION_GRAPH_PROFILE_DAYS,
    RELATION_GRAPH_PROFILE_MIN_DAYS,
    RELATION_GRAPH_SIGN_CONSISTENCY,
    SITE_CONTEXT_LIGHT_QUANTITIES,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
)
from src.models.site_detection import light_level
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import Hypothesis
from src.models.site_detection.selection import usable

# A week: key -> (start, end), samples with start <= t < end.
Weeks = Mapping[str, Tuple[Any, Any]]

# The outdoor light sensor goes before every other light channel (ADR-064 §16.2).
_OUTDOOR_ROLE: str = "exogenous_weather"

STATUSES: Tuple[str, ...] = ("confirmed", "rejected", "untestable")
# Rejection reasons in the order they are checked: the first failing one is reported.
REJECT_REASONS: Tuple[str, ...] = ("wrong_sign", "below_null", "weak", "unstable")
UNTESTABLE_REASON: str = "too_few_weeks"
# Stability block only: the calibration found no lag* to keep.
NO_LAG_REASON: str = "no_lag_star"

_DAY = pd.Timedelta(days=1)

_LOG = logging.getLogger(__name__)


# -- frame helpers -------------------------------------------------------------


def _check_order(index: pd.Index) -> None:
    """A tz-aware DatetimeIndex, sorted and unique (any length); ValueError otherwise."""
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
        raise ValueError("frame index must be a tz-aware DatetimeIndex")
    if not index.is_monotonic_increasing or not index.is_unique:
        raise ValueError("frame index must be sorted and unique")


def _check_index(index: pd.Index) -> pd.DatetimeIndex:
    _check_order(index)
    if len(index) < 2:
        raise ValueError("frame needs at least two samples")
    return index.tz_convert("UTC")


def sample_interval(index: pd.Index) -> pd.Timedelta:
    """The frame's median sample interval (its cadence)."""
    idx = _check_index(index)
    step = pd.Timedelta(np.median(np.diff(idx.asi8)), unit="ns")
    if step <= pd.Timedelta(0):
        raise ValueError("frame cadence must be positive")
    return step


def _round_to_interval(minutes: float, interval: pd.Timedelta) -> pd.Timedelta:
    """A lag in minutes rounded to the nearest multiple of the sample interval."""
    steps = math.floor(pd.Timedelta(minutes=minutes) / interval + 0.5)
    return interval * steps


def _whole(value: float) -> float:
    """A number of minutes: an int when it is whole, else a float."""
    return int(value) if float(value).is_integer() else float(value)


def _minutes(delta: pd.Timedelta) -> float:
    """A lag in minutes: an int when it is whole, else a float."""
    return _whole(delta / pd.Timedelta(minutes=1))


def _shifted(series: pd.Series, delta: pd.Timedelta, interval: pd.Timedelta) -> np.ndarray:
    """Values v with v[t] = series[t - delta], on the series' own index (NaN where absent)."""
    if delta == pd.Timedelta(0):
        return series.to_numpy(dtype=float)
    moved = pd.Series(series.to_numpy(dtype=float), index=series.index + delta)
    out = moved.reindex(series.index, method="nearest", tolerance=interval / 2)
    return out.to_numpy(dtype=float)


# -- (a) anomalies -------------------------------------------------------------


def anomalies(frame: pd.DataFrame) -> pd.DataFrame:
    """Per column: value minus the trailing time-of-day profile (ADR-064 §5.1).

    The profile at t is the median of the same time-of-day bin (bin = the
    frame's median sample interval) over the ``RELATION_GRAPH_PROFILE_DAYS``
    UTC days before t's day; t's own day is excluded. NaN where fewer than
    ``RELATION_GRAPH_PROFILE_MIN_DAYS`` of those days hold a finite value in
    the bin, and where the value itself is not finite. Causal: the anomaly at
    t reads no sample at or after the start of t's day other than t itself.
    """
    idx = _check_index(frame.index)
    interval = sample_interval(idx)
    day = idx.normalize()
    day_pos = ((day - day[0]) // _DAY).to_numpy(dtype=np.int64)
    bin_pos = ((idx - day) // interval).to_numpy(dtype=np.int64)
    n_days = int(day_pos.max()) + 1
    n_bins = int(bin_pos.max()) + 1

    cell = day_pos * n_bins + bin_pos
    out: Dict[str, np.ndarray] = {}
    for col in frame.columns:
        values = frame[col].to_numpy(dtype=float)
        finite = np.isfinite(values)
        # Two samples in one (day, bin) cell: only the last enters the profile.
        # Expected never on a regular cadence; logged so an irregular frame is
        # visible (code review round 2, N5).
        collisions = int(finite.sum()) - int(np.unique(cell[finite]).size)
        if collisions:
            _LOG.debug("anomalies: column %s has %d samples sharing a (day, bin) cell", col, collisions)
        grid = np.full((n_days, n_bins), np.nan)
        grid[day_pos[finite], bin_pos[finite]] = values[finite]
        history = np.full((RELATION_GRAPH_PROFILE_DAYS, n_days, n_bins), np.nan)
        for k in range(1, RELATION_GRAPH_PROFILE_DAYS + 1):
            if k < n_days:
                history[k - 1, k:, :] = grid[:-k, :]
        count = np.isfinite(history).sum(axis=0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            profile = np.nanmedian(history, axis=0)
        profile[count < RELATION_GRAPH_PROFILE_MIN_DAYS] = np.nan
        anom = values - profile[day_pos, bin_pos]
        anom[~finite] = np.nan
        out[col] = anom
    return pd.DataFrame(out, index=frame.index, columns=frame.columns)


# -- (b) condition -------------------------------------------------------------


def light_binding_of(bindings: Sequence[ChannelBinding]) -> Optional[ChannelBinding]:
    """The site's light channel as its binding (ADR-064 §16.2); None when there is none.

    Candidates: the usable bindings whose quantity is in
    ``SITE_CONTEXT_LIGHT_QUANTITIES``. Role ``exogenous_weather`` (the outdoor
    sensor) goes before every other candidate; inside each group ascending
    ``channel_key`` (the inventory order ``stuck_tolerant`` reads). Chosen by
    role, quantity and status: the key only orders, it never decides what a
    channel measures, and the order of ``bindings`` does not change the result.
    """
    lights = [b for b in usable(bindings) if b.quantity in SITE_CONTEXT_LIGHT_QUANTITIES]
    if not lights:
        return None
    return min(lights, key=lambda b: (b.role != _OUTDOOR_ROLE, b.channel_key))


def light_key_of(bindings: Sequence[ChannelBinding]) -> Optional[str]:
    """The channel key of ``light_binding_of`` (ADR-064 §16.2); None when the site has no light channel."""
    binding = light_binding_of(bindings)
    return binding.channel_key if binding is not None else None


def dark_level_of(frames: Union[pd.DataFrame, Sequence[pd.DataFrame]], light_key: str) -> float:
    """The light channel's dark level over the calibration weeks (ADR-048 D5, ADR-064 §16.1).

    ``frames``: one frame per calibration week (a single DataFrame counts as
    one frame). Each frame's finite light samples, in time order, go to the
    shared ``light_level.dark_level`` (the quantile plus the noise floor, first
    differences taken inside each week), the same helper ``stuck_tolerant``
    uses. Each frame's index must be tz-aware, sorted and unique (ValueError
    otherwise; a frame may be empty): a duplicated timestamp would put a zero
    difference into the noise floor, which ``stuck_tolerant`` drops, and the
    two modules would no longer agree (code review round 2, N1). Raises
    ValueError when no frame holds a finite light sample.
    """
    if isinstance(frames, pd.DataFrame):
        frames = [frames]
    samples = []
    for frame in frames:
        _check_order(frame.index)
        values = frame[light_key].to_numpy(dtype=float)
        samples.append(values[np.isfinite(values)])
    level = light_level.dark_level(samples)
    if level is None:
        raise ValueError("light channel holds no finite sample")
    return level


def condition_mask(
    frame: pd.DataFrame,
    condition: str,
    light_key: Optional[str],
    dark_level: Optional[float],
) -> pd.Series:
    """Boolean mask of the samples that meet ``condition`` (ADR-064 §5.2).

    ``always``: all True. ``day``: light above ``dark_level``; ``night``: light
    at or below it (a non-finite light sample is neither). With ``light_key``
    None every condition returns all True; the caller records
    ``condition_unavailable``.
    """
    if condition not in ("always", "day", "night"):
        raise ValueError(f"unknown condition {condition!r}")
    if condition == "always" or light_key is None:
        return pd.Series(True, index=frame.index)
    if dark_level is None:
        raise ValueError("dark_level is required for a day or night condition")
    light = frame[light_key].to_numpy(dtype=float)
    finite = np.isfinite(light)
    if condition == "day":
        keep = finite & (light > dark_level)
    else:
        keep = finite & (light <= dark_level)
    return pd.Series(keep, index=frame.index)


# -- (c) weekly correlations ---------------------------------------------------


def _spearman(x: np.ndarray, y: np.ndarray) -> Optional[float]:
    if x.size < 2 or np.all(x == x[0]) or np.all(y == y[0]):
        return None
    rx = rankdata(x)
    ry = rankdata(y)
    rx = rx - rx.mean()
    ry = ry - ry.mean()
    denom = math.sqrt(float(np.dot(rx, rx)) * float(np.dot(ry, ry)))
    if denom == 0.0:
        return None
    return float(np.dot(rx, ry) / denom)


def _week_slices(index: pd.DatetimeIndex, weeks: Weeks) -> Dict[str, slice]:
    out: Dict[str, slice] = {}
    for key, (start, end) in weeks.items():
        a = int(index.searchsorted(pd.Timestamp(start), side="left"))
        b = int(index.searchsorted(pd.Timestamp(end), side="left"))
        out[key] = slice(a, b)
    return out


def _weekly(
    driver_values: np.ndarray,
    response_values: np.ndarray,
    mask: np.ndarray,
    slices: Mapping[str, slice],
    interval: pd.Timedelta,
) -> Dict[str, Optional[float]]:
    min_samples = pd.Timedelta(hours=RELATION_GRAPH_MIN_WEEK_HOURS) / interval
    out: Dict[str, Optional[float]] = {}
    for key, sl in slices.items():
        x = driver_values[sl]
        y = response_values[sl]
        keep = mask[sl] & np.isfinite(x) & np.isfinite(y)
        if keep.sum() < min_samples:
            out[key] = None
            continue
        out[key] = _spearman(x[keep], y[keep])
    return out


def _mask_array(mask: Optional[pd.Series], index: pd.Index) -> np.ndarray:
    if mask is None:
        return np.ones(len(index), dtype=bool)
    return mask.reindex(index, fill_value=False).to_numpy(dtype=bool)


def weekly_correlations(
    anom: pd.DataFrame,
    driver: str,
    response: str,
    lag_minutes: float,
    weeks: Weeks,
    mask: Optional[pd.Series] = None,
) -> Dict[str, Optional[float]]:
    """Per week: Spearman correlation of the driver at t - lag with the response at t.

    Over the samples of the week where ``mask`` is True and both values are
    finite. None for a week with less than ``RELATION_GRAPH_MIN_WEEK_HOURS``
    of such samples or a constant side. The lag is rounded to the nearest
    multiple of the sample interval.
    """
    return _Pair(anom, driver, response, mask).weekly(lag_minutes, 0, weeks)


class _Pair:
    """One driver/response pair on one anomaly frame, prepared once.

    The index check, the sample interval, the mask array and each week set's
    slices are computed once, and the driver shifted by a given delta is kept,
    so the lag search, the calibration null and the test-week null (the same
    deltas) do not rebuild them per call (code review round 2, N4). The values
    are those of a fresh computation per call.
    """

    def __init__(self, anom: pd.DataFrame, driver: str, response: str, mask: Optional[pd.Series]) -> None:
        self.index = _check_index(anom.index)
        self.interval = sample_interval(self.index)
        self._driver = anom[driver]
        self._response = anom[response].to_numpy(dtype=float)
        self._mask = _mask_array(mask, anom.index)
        self._moved: Dict[pd.Timedelta, np.ndarray] = {}
        self._slices: Dict[int, Tuple[Weeks, Dict[str, slice]]] = {}

    def _week_slices(self, weeks: Weeks) -> Dict[str, slice]:
        # Keyed by identity; the mapping is held so its id cannot be reused.
        held = self._slices.get(id(weeks))
        if held is None or held[0] is not weeks:
            held = (weeks, _week_slices(self.index, weeks))
            self._slices[id(weeks)] = held
        return held[1]

    def weekly(self, lag_minutes: float, shift_days: int, weeks: Weeks) -> Dict[str, Optional[float]]:
        delta = _round_to_interval(lag_minutes, self.interval) + _DAY * shift_days
        x = self._moved.get(delta)
        if x is None:
            x = _shifted(self._driver, delta, self.interval)
            self._moved[delta] = x
        return _weekly(x, self._response, self._mask, self._week_slices(weeks), self.interval)


# -- (d) one hypothesis --------------------------------------------------------


@dataclass(frozen=True)
class EdgeResult:
    """The validation of one hypothesis (ADR-064 §5). No series, no level."""

    driver: str
    response: str
    relation_id: Optional[str]
    sign: str
    lag_min_minutes: int
    lag_max_minutes: int
    condition: str
    kind: str
    source: str
    status: str
    reason: Optional[str]
    lag_star_minutes: Optional[float]
    r: Optional[float]
    weeks_counted: int
    sign_share: Optional[float]
    null_max_abs: Optional[float]
    margin_over_null: Optional[float]
    condition_unavailable: bool = False
    # Read-only (MappingProxyType) and left out of the hash, so a result can be
    # hashed and its stability cannot change after the fact; it still takes
    # part in equality (ADR-064 §16.4, review note N4).
    stability: Optional[Mapping[str, Any]] = field(default=None, hash=False)

    def __post_init__(self) -> None:
        if self.stability is not None and not isinstance(self.stability, types.MappingProxyType):
            object.__setattr__(self, "stability", types.MappingProxyType(dict(self.stability)))

    def as_json(self) -> Dict[str, Any]:
        """Counts, shares, correlations, lags and strings only; ``stability`` as a plain dict copy."""
        lag_star = self.lag_star_minutes
        return {
            "driver": self.driver,
            "response": self.response,
            "relation_id": self.relation_id,
            "sign": self.sign,
            "lag_min_minutes": int(self.lag_min_minutes),
            "lag_max_minutes": int(self.lag_max_minutes),
            "condition": self.condition,
            "kind": self.kind,
            "source": self.source,
            "status": self.status,
            "reason": self.reason,
            "lag_star_minutes": _whole(lag_star) if lag_star is not None else None,
            "r": self.r,
            "weeks_counted": int(self.weeks_counted),
            "sign_share": self.sign_share,
            "null_max_abs": self.null_max_abs,
            "margin_over_null": self.margin_over_null,
            "condition_unavailable": bool(self.condition_unavailable),
            "stability": dict(self.stability) if self.stability is not None else None,
        }


def _median(values: Mapping[str, Optional[float]]) -> Tuple[Optional[float], List[float]]:
    counting = [v for v in values.values() if v is not None]
    if not counting:
        return None, counting
    return float(np.median(counting)), counting


def _sign_ok(r: float, sign: str) -> bool:
    if sign == "either":
        return True
    if sign == "positive":
        return r > 0
    if sign == "negative":
        return r < 0
    raise ValueError(f"unknown sign {sign!r}")


def _judge(
    weekly: Mapping[str, Optional[float]],
    nulls: Sequence[Optional[float]],
    sign: str,
) -> Dict[str, Any]:
    """The five checks of ADR-064 §5.5 on one set of weekly values and its null."""
    r, counting = _median(weekly)
    finite_nulls = [abs(v) for v in nulls if v is not None]
    null_max_abs = max(finite_nulls) if finite_nulls else None
    sign_share: Optional[float] = None
    margin: Optional[float] = None
    if r is not None:
        sign_share = float(np.mean([np.sign(v) == np.sign(r) for v in counting]))
        if null_max_abs is not None:
            margin = abs(r) - null_max_abs
    out: Dict[str, Any] = {
        "r": r,
        "weeks_counted": len(counting),
        "sign_share": sign_share,
        "null_max_abs": null_max_abs,
        "margin_over_null": margin,
    }
    if r is None or len(counting) < SITE_DETECTOR_MIN_CLEAN_WEEKS:
        out.update(status="untestable", reason=UNTESTABLE_REASON)
        return out
    failing: Optional[str] = None
    if not _sign_ok(r, sign):
        failing = "wrong_sign"
    elif null_max_abs is None or not abs(r) > null_max_abs:
        # No computable null value: the link cannot be shown above the null.
        failing = "below_null"
    elif not abs(r) >= RELATION_GRAPH_MIN_ABS_CORRELATION:
        failing = "weak"
    elif sign_share is None or not sign_share >= RELATION_GRAPH_SIGN_CONSISTENCY:
        failing = "unstable"
    if failing is None:
        out.update(status="confirmed", reason=None)
    else:
        out.update(status="rejected", reason=failing)
    return out


def _null_values(pair: _Pair, lag_star: float, weeks: Weeks) -> List[Optional[float]]:
    values: List[Optional[float]] = []
    for days in RELATION_GRAPH_NULL_SHIFT_DAYS:
        for shift in (days, -days):
            values.append(_median(pair.weekly(lag_star, shift, weeks))[0])
    return values


def applied_lags(hypothesis: Hypothesis, interval: pd.Timedelta) -> Tuple[float, ...]:
    """The distinct applied lags of a hypothesis in minutes, ascending (ADR-064 §5.3, §16.3).

    The grid values inside ``[lag_min_minutes, lag_max_minutes]``, each rounded
    to the nearest multiple of the sample interval; grid values that round to
    the same applied lag appear once. At a coarse cadence an applied lag may lie
    outside the range by less than one interval. Empty when the range holds no
    grid value.
    """
    applied = {
        _round_to_interval(lag, interval)
        for lag in RELATION_GRAPH_LAG_GRID_MINUTES
        if hypothesis.lag_min_minutes <= lag <= hypothesis.lag_max_minutes
    }
    return tuple(_minutes(delta) for delta in sorted(applied))


def validate_hypothesis(
    anom: pd.DataFrame,
    hypothesis: Hypothesis,
    calibration_weeks: Weeks,
    mask: Optional[pd.Series],
    test_weeks: Optional[Weeks] = None,
) -> EdgeResult:
    """Validate one hypothesis on the calibration weeks (ADR-064 §5.3-§5.6).

    ``anom`` is the output of ``anomalies``; ``mask`` the condition mask (None:
    every sample). The candidates are ``applied_lags`` (grid values inside the
    hypothesis's range, rounded to the sample interval, each applied lag tested
    once); lag* is the applied lag with the largest |r| (ties: the smaller
    applied lag), and ``lag_star_minutes`` holds that applied lag, never the
    grid value (ADR-064 §16.3). The status comes from the calibration weeks
    only; with ``test_weeks`` the same checks at the same lag* are reported as
    a read-only ``stability`` block and never change the status.
    """
    pair = _Pair(anom, hypothesis.driver, hypothesis.response, mask)
    best_lag: Optional[float] = None
    best_r: Optional[float] = None
    best_weekly: Dict[str, Optional[float]] = {}
    for lag in applied_lags(hypothesis, pair.interval):
        weekly = pair.weekly(lag, 0, calibration_weeks)
        r, _ = _median(weekly)
        if r is None:
            continue
        if best_r is None or abs(r) > abs(best_r):
            best_lag, best_r, best_weekly = lag, r, weekly

    if best_lag is None:
        verdict = _judge({}, [], hypothesis.sign)
    else:
        nulls = _null_values(pair, best_lag, calibration_weeks)
        verdict = _judge(best_weekly, nulls, hypothesis.sign)

    stability: Optional[Dict[str, Any]] = None
    if test_weeks is not None:
        if best_lag is None:
            stability = {
                "status": "untestable",
                "reason": NO_LAG_REASON,
                "lag_star_minutes": None,
                "r": None,
                "weeks_counted": 0,
                "sign_share": None,
                "null_max_abs": None,
                "margin_over_null": None,
            }
        else:
            weekly_test = pair.weekly(best_lag, 0, test_weeks)
            nulls_test = _null_values(pair, best_lag, test_weeks)
            stability = dict(_judge(weekly_test, nulls_test, hypothesis.sign))
            stability["lag_star_minutes"] = best_lag

    return EdgeResult(
        driver=hypothesis.driver,
        response=hypothesis.response,
        relation_id=hypothesis.relation_id,
        sign=hypothesis.sign,
        lag_min_minutes=hypothesis.lag_min_minutes,
        lag_max_minutes=hypothesis.lag_max_minutes,
        condition=hypothesis.condition,
        kind=hypothesis.kind,
        source=hypothesis.source,
        status=verdict["status"],
        reason=verdict["reason"],
        lag_star_minutes=best_lag,
        r=verdict["r"],
        weeks_counted=verdict["weeks_counted"],
        sign_share=verdict["sign_share"],
        null_max_abs=verdict["null_max_abs"],
        margin_over_null=verdict["margin_over_null"],
        condition_unavailable=False,
        stability=stability,
    )


# -- (e) the graph -------------------------------------------------------------


def validate_graph(
    anom: pd.DataFrame,
    hypotheses: Sequence[Hypothesis],
    calibration_weeks: Weeks,
    light_key: Optional[str],
    dark_level: Optional[float],
    test_weeks: Optional[Weeks] = None,
    *,
    frame: Optional[pd.DataFrame] = None,
) -> List[EdgeResult]:
    """Validate every hypothesis, results in hypothesis order (ADR-064 §5).

    ``frame`` is the frame of levels the anomalies were computed from: the
    ``day``/``night`` condition reads the light channel's level there, never
    its anomaly. With ``light_key`` set it is required and its index must equal
    ``anom.index`` (ValueError otherwise: a frame cut or resampled differently
    would silently drop samples; ADR-064 §16.4). With ``light_key`` None a
    ``day`` or ``night`` hypothesis is tested as ``always`` and flagged
    ``condition_unavailable``. With ``dark_level`` None it is ``dark_level_of``
    the frame cut into the calibration weeks, one frame per week (ADR-064
    §16.1).
    """
    if light_key is not None:
        if frame is None:
            raise ValueError("frame (levels) is required when light_key is set")
        if not frame.index.equals(anom.index):
            raise ValueError("frame (levels) and anom must have the same index")
        if dark_level is None:
            idx = _check_index(frame.index)
            weekly = [frame.iloc[sl] for sl in _week_slices(idx, calibration_weeks).values()]
            dark_level = dark_level_of(weekly, light_key)

    masks: Dict[str, pd.Series] = {}
    results: List[EdgeResult] = []
    for hypothesis in hypotheses:
        unavailable = light_key is None and hypothesis.condition != "always"
        if hypothesis.condition not in masks:
            levels = frame if light_key is not None else anom
            masks[hypothesis.condition] = condition_mask(
                levels, hypothesis.condition, light_key, dark_level
            ).reindex(anom.index, fill_value=False)
        result = validate_hypothesis(anom, hypothesis, calibration_weeks, masks[hypothesis.condition], test_weeks)
        if unavailable:
            result = replace(result, condition_unavailable=True)
        results.append(result)
    return results
