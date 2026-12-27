"""The air below its heating setpoint for a day (``setpoint_not_reached``; ADR-101 sections 11.8.4, 11.8.9).

Rule D24a, shadow (its alerting switch is False):

- Channels. The air is a usable binding of (role, quantity)
  ``SITE_HEATING_DEMAND_AIR``; the setpoint is the first usable binding, in
  inventory order, of ``SITE_HEATING_DEMAND_SETPOINT``. The binding is on the
  air; the setpoint is a context channel, never an episode subject (ADR-101
  section 6 R5). Without either: one ``Inactive`` with the reason.
- Statistic. ``deficit(t) = setpoint(t) - air(t)`` where both are finite;
  ``deficit24(t)`` is its mean over the trailing window ``(t - 24 h, t]``,
  defined when the window holds at least ``ceil(0.5 * 86400 / cadence)``
  samples, with ``cadence`` the median positive gap between the finite air
  samples of the clean weeks. It is computed on the frame as given (no history
  before the frame's first sample).
- Calibration, clean weeks only. ``noise = max(robust_std, step)`` of
  ``light_level.noise_floor`` over the clean air samples; ``peak`` = the
  largest ``deficit24`` of the clean weeks, each week by itself;
  ``threshold = max(peak, noise)``. Not usable when no ``deficit24`` is
  defined in any clean week or ``noise`` is not above 0.
- Detection. A sample is flagged when ``deficit24(t) > threshold``. Flagged
  samples less than one window apart are one episode (``budget.merge_runs`` at
  the window in minutes, D24a): the statistic at a sample is the mean of the
  day before it, so two flagged samples less than a day apart are judged on
  partly the same readings.

What an episode says: the air stayed below its heating setpoint, on the
average of a day, by more than in any clean week. It does not say why.

Channels are chosen by inventory role, quantity and status only; no channel
key, column name or vendor is named. Pure: this module imports nothing from
``src.api``, ``src.db``, ``src.live`` or ``src.vendors`` and reads no clock.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import SITE_HEATING_DEMAND_AIR, SITE_HEATING_DEMAND_SETPOINT
from src.models.site_detection.budget import merge_runs
from src.models.site_detection.contracts import (
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    PlanEntry,
    assert_json_value,
    assert_params_value,
)
from src.models.site_detection.light_level import noise_floor
from src.models.site_detection.selection import missing_reason, usable

DETECTOR_ID = "setpoint_not_reached"

# The rule's window: one day, because the setpoint and the sun both have a
# daily cycle (ADR-101 section 11.8.4). A definition of rule D24, not a tuned value.
WINDOW_HOURS: float = 24.0
# deficit24 is defined when its window holds at least this share of the samples
# a window holds at the clean cadence (ADR-101 section 11.8.4, the "at least
# half" rule). A definition of rule D24, not a tuned value.
HALF_WINDOW_SHARE: float = 0.5

# Unit conversions (not tuned values).
_SECONDS_PER_HOUR = 3600.0
_MINUTES_PER_HOUR = 60.0
_WINDOW = pd.Timedelta(hours=WINDOW_HOURS)
_WINDOW_SECONDS = WINDOW_HOURS * _SECONDS_PER_HOUR
_WINDOW_MINUTES = WINDOW_HOURS * _MINUTES_PER_HOUR

SIGN = (
    "Look at the air temperature line against its heating setpoint line: on the average of a day the air "
    "stayed below the setpoint by more than in any clean week."
)


# ---------------------------------------------------------------------------
# the statistic (pure)
# ---------------------------------------------------------------------------


def _finite_series(frame: pd.DataFrame, key: str) -> pd.Series:
    """The finite samples of column ``key``, sorted by UTC timestamp, the first of a duplicate kept."""
    if frame is None or key not in frame.columns or frame.empty:
        return pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))
    values = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    s = pd.Series(values.to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))).sort_index()
    s = s[np.isfinite(s.to_numpy())]
    return s[~s.index.duplicated(keep="first")]


def _deficit(frame: pd.DataFrame, air: str, setpoint: str) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """``(deficit, air, setpoint)`` at the samples where both channels are finite; deficit = setpoint - air."""
    a = _finite_series(frame, air)
    s = _finite_series(frame, setpoint)
    both = a.index.intersection(s.index).sort_values()
    a, s = a.loc[both], s.loc[both]
    return (s - a), a, s


def _deficit24(deficit: pd.Series, min_samples: Optional[int]) -> pd.Series:
    """The mean of ``deficit`` over ``(t - window, t]`` at each of its samples; NaN with fewer than ``min_samples``."""
    s = deficit.sort_index().astype("float64")
    if s.empty or min_samples is None:
        return pd.Series(np.nan, index=s.index, dtype="float64")
    return s.rolling(_WINDOW, closed="right", min_periods=min_samples).mean()


def _cadence_seconds(frames: Sequence[pd.DataFrame], air: str) -> Optional[float]:
    """The median positive gap in seconds between consecutive finite air samples, pooled over ``frames``."""
    gaps = []
    for f in frames:
        s = _finite_series(f, air)
        if s.size > 1:
            g = np.diff(s.index.asi8) / 1e9
            gaps.append(g[g > 0])
    if not gaps:
        return None
    g = np.concatenate(gaps)
    return float(np.median(g)) if g.size else None


def _min_samples(cadence: Optional[float]) -> Optional[int]:
    """``ceil(HALF_WINDOW_SHARE * window seconds / cadence)``; None without a positive cadence."""
    if cadence is None or not cadence > 0:
        return None
    return int(math.ceil(HALF_WINDOW_SHARE * _WINDOW_SECONDS / cadence))


def _largest(series: pd.Series) -> Optional[float]:
    values = series.to_numpy(dtype="float64")
    values = values[np.isfinite(values)]
    return float(values.max()) if values.size else None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _mean(values: np.ndarray) -> Optional[float]:
    v = values[np.isfinite(values)]
    return float(np.mean(v)) if v.size else None


# ---------------------------------------------------------------------------
# detector
# ---------------------------------------------------------------------------


class SetpointNotReachedCheck:
    """The air below its heating setpoint on the average of a day (SiteDetector, rule D24a; shadow)."""

    detector_id = DETECTOR_ID
    # Two windows: one so that deficit24 is complete at span_start, one so that a
    # flagged sample one merge gap before span_start is seen with a complete
    # statistic (ADR-101 section 11.8.9). Derived from the window, not typed.
    lookback_hours: float = 2 * WINDOW_HOURS
    # The kind's lookback does not widen the frame of the other kinds (T-SP-2a).
    private_lookback = True
    # The runner continues the stored episode across runs (ADR-101 section 11.8.9 Decision 3).
    continues_episodes = True
    episode_gap_hours: float = WINDOW_HOURS

    # -- plan --------------------------------------------------------------

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per usable air binding (binding_key = the air channel key) with the setpoint as context.

        The setpoint is the first usable setpoint binding in inventory order.
        Without an air or without a setpoint binding: one
        ``Inactive(detector_id, 'missing: <role>/<quantity>')`` (the air is
        reported first).
        """
        ok = usable(bindings)
        air_pair = tuple(SITE_HEATING_DEMAND_AIR)
        setpoint_pair = tuple(SITE_HEATING_DEMAND_SETPOINT)
        airs = [b for b in ok if (b.role, b.quantity) == air_pair]
        setpoint = next((b for b in ok if (b.role, b.quantity) == setpoint_pair), None)
        if not airs:
            return [Inactive(self.detector_id, missing_reason(air_pair[0], air_pair[1]))]
        if setpoint is None:
            return [Inactive(self.detector_id, missing_reason(setpoint_pair[0], setpoint_pair[1]))]
        return [Bound(b.channel_key, (b.channel_key,), (setpoint.channel_key,)) for b in airs]

    # -- calibrate ---------------------------------------------------------

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        """Rule D24's calibration on the clean week frames, each week by itself.

        ``{'usable', 'threshold', 'noise_floor', 'min_samples', 'window_hours',
        'setpoint_channel', 'clean_weeks'}``, plus ``'reason'`` when not usable.
        """
        air = bound.channels[0]
        setpoint = bound.context_channels[0] if bound.context_channels else None
        frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
        base: Dict[str, Any] = {
            "usable": False,
            "threshold": None,
            "noise_floor": None,
            "min_samples": None,
            "window_hours": float(WINDOW_HOURS),
            "setpoint_channel": setpoint,
            "clean_weeks": len(frames),
        }
        if setpoint is None:
            base["reason"] = "no setpoint channel"
            assert_params_value(base)
            return base
        cadence = _cadence_seconds(frames, air)
        min_samples = _min_samples(cadence)
        robust_std, step = noise_floor([_finite_series(f, air).to_numpy() for f in frames])
        noise = float(max(robust_std, step))
        peaks = [_largest(_deficit24(_deficit(f, air, setpoint)[0], min_samples)) for f in frames]
        defined = [p for p in peaks if p is not None]
        base.update(noise_floor=noise, min_samples=min_samples)
        if not defined:
            base["reason"] = "no day window defined in the clean weeks"
        elif not noise > 0.0:
            base["reason"] = "the clean noise floor of the air is not above 0"
        else:
            base.update(usable=True, threshold=float(max(max(defined), noise)))
        assert_params_value(base)
        return base

    # -- detect ------------------------------------------------------------

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """One episode per run of flagged samples less than one window apart; [] without usable params."""
        if not isinstance(params, Mapping) or params.get("usable") is not True:
            return []
        threshold = _number(params.get("threshold"))
        min_samples = params.get("min_samples")
        if threshold is None or type(min_samples) is not int or not bound.channels or not bound.context_channels:
            return []
        air, setpoint = bound.channels[0], bound.context_channels[0]
        deficit, air_values, setpoint_values = _deficit(frame, air, setpoint)
        if deficit.empty:
            return []
        d24 = _deficit24(deficit, min_samples)
        flagged_mask = (d24 > threshold).to_numpy()
        flagged = d24.index[flagged_mask]
        if flagged.size == 0:
            return []
        last_deficit = deficit.index[-1]
        d24_values = d24.to_numpy(dtype="float64")
        a_values = air_values.to_numpy(dtype="float64")
        s_values = setpoint_values.to_numpy(dtype="float64")
        idx = d24.index
        clean_weeks = params.get("clean_weeks")
        episodes: List[Episode] = []
        for start, end in merge_runs(list(flagged), _WINDOW_MINUTES):
            in_run = flagged_mask & np.asarray((idx >= start) & (idx <= end), dtype=bool)
            ongoing = bool(end == last_deficit)
            evidence = {
                "mean_air": _mean(a_values[in_run]),
                "mean_setpoint": _mean(s_values[in_run]),
                "mean_deficit24": _mean(d24_values[in_run]),
                "threshold": float(threshold),
                "duration_hours": float((end - start).total_seconds() / _SECONDS_PER_HOUR),
                "window_hours": float(WINDOW_HOURS),
                "clean_weeks": clean_weeks if type(clean_weeks) is int else None,
                "flagged_samples": int(in_run.sum()),
                "sign": SIGN,
            }
            assert_json_value(evidence)
            episodes.append(
                Episode(
                    channel=air,
                    channels=(air,),
                    onset=start,
                    detected=start,
                    end=None if ongoing else end,
                    ongoing=ongoing,
                    evidence=evidence,
                )
            )
        return episodes

    # -- continuation ------------------------------------------------------

    def continued_from(self, episode: Episode, onset: pd.Timestamp) -> Episode:
        """``episode`` moved onto the earlier stored ``onset`` of the episode it continues (ADR-101 section 11.8.9).

        A copy whose ``evidence['duration_hours']`` grows by the hours from
        ``onset`` to the episode's own onset, so the duration counts from the
        stored onset; every other evidence value is unchanged and the input
        episode and its evidence are not mutated. The means
        (``mean_air``, ``mean_setpoint``, ``mean_deficit24``) and
        ``flagged_samples`` then describe the part read in the latest run
        only. When ``onset`` is not earlier than the episode's onset, the
        episode is returned unchanged.
        """
        new_onset = pd.Timestamp(onset)
        if not new_onset < pd.Timestamp(episode.onset):
            return episode
        added = float((pd.Timestamp(episode.onset) - new_onset).total_seconds() / _SECONDS_PER_HOUR)
        evidence = dict(episode.evidence or {})
        duration = evidence.get("duration_hours")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            evidence["duration_hours"] = float(duration) + added
        return replace(episode, onset=new_onset, evidence=evidence)
