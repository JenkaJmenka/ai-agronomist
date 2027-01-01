"""Relative humidity pinned at its physical limit (``pinned_at_limit``; ADR-101 sections 11.9.2, 11.9.8).

Rule D25a, shadow (its alerting switch is False). What an episode says: the
humidity reading stayed at its physical limit for longer than in any clean
week of this site; the humidity sensor is probably faulty (a data-quality
episode).

- Channels. Every scorable binding (``selection.scorable``) whose
  (role, quantity) is in ``SITE_PINNED_AT_LIMIT_CHANNELS`` and whose quantity
  has an entry ``(level, side, unit)`` in ``SITE_SATURATION_REST_LEVELS``, with
  the binding's unit equal to the entry's unit when that is not None. One
  ``Bound('<quantity>:<channel_key>', (channel_key,), ())`` per channel;
  without any, one ``Inactive`` with the reason of the first pair.
- At the limit. ``step`` = the second value of ``light_level.noise_floor``
  over the channel's finite clean samples, one array per clean week. A finite
  sample is at the limit when ``x >= level - step`` (side ``upper``) or
  ``x <= level + step`` (side ``lower``): one-sided.
- An UNBROKEN RUN: one run of ``budget.merge_runs`` over the at-limit
  timestamps at ``SITE_DETECTOR_EPISODE_GAP_MINUTES``, from its first to its
  last at-limit sample.
- The CAP: the longest unbroken run of the clean weeks, each week frame by
  itself (``cap_source`` ``clean_weeks``); ``STUCK_WALLCLOCK_MIN_HOURS`` when
  no clean week holds an at-limit sample (``cap_source`` ``exact_gate``). The
  cap is measured on unbroken runs and on nothing else.
- A STAY (D25a): one run of ``budget.merge_runs`` over the at-limit timestamps
  at the larger of ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` and the cap. Only the
  timestamps of at-limit samples are read: what lies inside a gap (readings off
  the limit, or no rows) does not matter.
- Not usable: no saturation level for the channel's quantity; the step is not
  above 0; a clean-week unbroken run spans that week frame's first to last
  finite sample (the cap is cut by the week); or, tested last, a clean week
  frame read by itself holds a stay longer than the cap.
- Detection. A stay longer than the cap (strict) is one episode: onset = its
  first at-limit sample, detected = its first at-limit sample later than the
  onset by more than the cap, end = its last at-limit sample (ongoing when
  that is the channel's last finite sample of the frame).

Channels are chosen by inventory role, quantity, unit and status only; no
channel key, column name or vendor is named. Pure: this module imports nothing
from ``src.api``, ``src.db``, ``src.live`` or ``src.vendors``, reads no clock
and no environment variable.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
    SITE_PINNED_AT_LIMIT_CHANNELS,
    SITE_SATURATION_REST_LEVELS,
    STUCK_WALLCLOCK_MIN_HOURS,
)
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
from src.models.site_detection.selection import missing_reason, scorable

DETECTOR_ID = "pinned_at_limit"

UPPER, LOWER = "upper", "lower"
CLEAN_WEEKS = "clean_weeks"
EXACT_GATE = "exact_gate"
PROBABLE_CAUSE = "sensor_fault"
# binding_key = '<quantity>:<channel_key>' (the form of regime_activity.py, the quantity as the prefix).
_BINDING_SEP = ":"

# Units (not tuned values).
_HOUR = pd.Timedelta(hours=1)
_MINUTE = pd.Timedelta(minutes=1)
_SITE_GAP = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES)

SIGN = (
    "Look at the humidity line: it stayed at its physical limit for longer than in any clean week of this site. "
    "The humidity sensor is probably faulty."
)

REASON_NO_LEVEL = "the channel's quantity has no saturation level"
REASON_NO_STEP = "the clean step of the channel is not above 0"
REASON_CAP_FILLS_A_WEEK = (
    "a clean week is at the limit from its first to its last sample: the cap is cut by the week"
)
REASON_CLEAN_STAYS_JOIN = (
    "the clean weeks leave the limit for less than the cap and come back: a clean week holds a stay "
    "longer than the cap"
)


# ---------------------------------------------------------------------------
# the rule (pure)
# ---------------------------------------------------------------------------


def _finite_series(frame: Optional[pd.DataFrame], key: str) -> pd.Series:
    """The finite samples of column ``key``, sorted by UTC timestamp, the first of a duplicate kept."""
    if frame is None or key not in frame.columns or frame.empty:
        return pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))
    values = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    s = pd.Series(values.to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))).sort_index()
    s = s[np.isfinite(s.to_numpy())]
    return s[~s.index.duplicated(keep="first")]


def at_the_limit(values: Any, level: float, side: str, step: float) -> np.ndarray:
    """One bool per value: finite and at or beyond the limit, or no more than one step short of it."""
    x = np.asarray(values, dtype="float64")
    if side == UPPER:
        return np.isfinite(x) & (x >= level - step)
    if side == LOWER:
        return np.isfinite(x) & (x <= level + step)
    raise ValueError(f"side must be {UPPER!r} or {LOWER!r}, got {side!r}")


def _at_limit_times(series: pd.Series, level: float, side: str, step: float) -> pd.DatetimeIndex:
    return series.index[at_the_limit(series.to_numpy(), level, side, step)]


def unbroken_runs(series: pd.Series, level: float, side: str, step: float) -> List[Tuple[pd.Timestamp, pd.Timestamp]]:
    """The at-limit samples of ``series`` merged at ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` (the cap is measured on them)."""
    return merge_runs(list(_at_limit_times(series, level, side, step)), SITE_DETECTOR_EPISODE_GAP_MINUTES)


def merge_gap(cap: pd.Timedelta) -> pd.Timedelta:
    """Rule D25a: the larger of ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` and ``cap``."""
    return max(_SITE_GAP, pd.Timedelta(cap))


def stays(series: pd.Series, level: float, side: str, step: float, cap: pd.Timedelta) -> List[Tuple[pd.Timestamp, pd.Timestamp]]:
    """The stays of rule D25a: the at-limit timestamps merged at :func:`merge_gap` of ``cap``.

    Only the timestamps of at-limit samples are read; what lies inside a gap is not.
    """
    return merge_runs(list(_at_limit_times(series, level, side, step)), merge_gap(cap) / _MINUTE)


def _length(run: Tuple[Any, Any]) -> pd.Timedelta:
    return pd.Timestamp(run[1]) - pd.Timestamp(run[0])


def _hours(td: pd.Timedelta) -> float:
    return float(pd.Timedelta(td) / _HOUR)


def _from_hours(hours: float) -> pd.Timedelta:
    """``hours`` back to a Timedelta, rounded to the nanosecond (exact for a value written by :func:`_hours`)."""
    return pd.Timedelta(int(round(float(hours) * _HOUR.value)), unit="ns")


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _level_of(binding_key: str) -> Optional[Tuple[float, str]]:
    """``(level, side)`` of the quantity that prefixes ``binding_key``; None when it has no usable entry."""
    if _BINDING_SEP not in str(binding_key):
        return None
    quantity = str(binding_key).split(_BINDING_SEP, 1)[0]
    entry = SITE_SATURATION_REST_LEVELS.get(quantity)
    if entry is None or entry[1] not in (UPPER, LOWER):
        return None
    return float(entry[0]), str(entry[1])


# ---------------------------------------------------------------------------
# detector
# ---------------------------------------------------------------------------


class PinnedAtLimitCheck:
    """Relative humidity at its physical limit for longer than in any clean week (SiteDetector, rule D25a; shadow)."""

    detector_id = DETECTOR_ID
    # Seven days in hours: the calibration unit. A cap is measured inside a week
    # frame; under D25a a week of history shows an old stay for longer than the
    # cap while the cap is under half a week (ADR-101 section 11.9.8 Decision 4).
    # Derived, not tuned.
    lookback_hours: float = float(pd.Timedelta(days=7) / _HOUR)
    # The kind's lookback does not widen the frame of the other kinds (T-SP-2a).
    private_lookback = True
    # The runner continues the stored episode across runs (ADR-101 section 11.9.2).
    continues_episodes = True
    # The site gap in hours (ADR-101 section 11.9.8 Decision 4).
    episode_gap_hours: float = float(_SITE_GAP / _HOUR)

    # -- plan --------------------------------------------------------------

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per scorable channel of ``SITE_PINNED_AT_LIMIT_CHANNELS`` with a saturation level in its unit.

        Without any: one ``Inactive(detector_id, 'missing: <role>/<quantity>')`` of the first pair.
        """
        pairs = {tuple(p) for p in SITE_PINNED_AT_LIMIT_CHANNELS}
        out: List[PlanEntry] = []
        for b in scorable(bindings):
            if (b.role, b.quantity) not in pairs:
                continue
            entry = SITE_SATURATION_REST_LEVELS.get(b.quantity)
            if entry is None or (entry[2] is not None and b.unit != entry[2]):
                continue
            out.append(Bound(f"{b.quantity}{_BINDING_SEP}{b.channel_key}", (b.channel_key,), ()))
        if not out:
            role, quantity = SITE_PINNED_AT_LIMIT_CHANNELS[0]
            return [Inactive(self.detector_id, missing_reason(role, quantity))]
        return out

    # -- calibrate ---------------------------------------------------------

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        """Rule D25a's calibration on the clean week frames, each week by itself.

        ``{'usable', 'level', 'side', 'step', 'cap_hours', 'cap_source',
        'merge_gap_hours', 'clean_weeks', 'clean_weeks_with_a_stay'}``, plus
        ``'reason'`` when not usable.
        """
        channel = bound.channels[0]
        frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
        base: Dict[str, Any] = {
            "usable": False,
            "level": None,
            "side": None,
            "step": None,
            "cap_hours": None,
            "cap_source": None,
            "merge_gap_hours": None,
            "clean_weeks": len(frames),
            "clean_weeks_with_a_stay": 0,
        }
        found = _level_of(bound.binding_key)
        if found is None:
            base["reason"] = REASON_NO_LEVEL
            assert_params_value(base)
            return base
        level, side = found
        weeks = [_finite_series(f, channel) for f in frames]
        _, step = noise_floor([s.to_numpy() for s in weeks])
        step = float(step)
        base.update(level=level, side=side, step=step)
        if not step > 0.0:
            base["reason"] = REASON_NO_STEP
            assert_params_value(base)
            return base

        longest: Optional[pd.Timedelta] = None
        fills = False
        with_a_stay = 0
        for s in weeks:
            runs = unbroken_runs(s, level, side, step)
            if runs:
                with_a_stay += 1
            for run in runs:
                if pd.Timestamp(run[0]) == s.index[0] and pd.Timestamp(run[1]) == s.index[-1]:
                    fills = True
                if longest is None or _length(run) > longest:
                    longest = _length(run)
        if longest is None:
            cap, source = pd.Timedelta(hours=float(STUCK_WALLCLOCK_MIN_HOURS)), EXACT_GATE
        else:
            cap, source = longest, CLEAN_WEEKS
        base.update(
            cap_hours=_hours(cap),
            cap_source=source,
            merge_gap_hours=_hours(merge_gap(cap)),
            clean_weeks_with_a_stay=with_a_stay,
        )
        if fills:
            base["reason"] = REASON_CAP_FILLS_A_WEEK
        elif any(_length(st) > cap for s in weeks for st in stays(s, level, side, step, cap)):
            base["reason"] = REASON_CLEAN_STAYS_JOIN
        else:
            base["usable"] = True
        assert_params_value(base)
        return base

    # -- detect ------------------------------------------------------------

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """One episode per stay (D25a) longer than the cap; [] without usable params."""
        if not isinstance(params, Mapping) or params.get("usable") is not True or not bound.channels:
            return []
        level, step, cap_hours = _number(params.get("level")), _number(params.get("step")), _number(params.get("cap_hours"))
        side = params.get("side")
        if level is None or step is None or cap_hours is None or side not in (UPPER, LOWER) or not step > 0.0:
            return []
        channel = bound.channels[0]
        cap = _from_hours(cap_hours)
        series = _finite_series(frame, channel)
        if series.empty:
            return []
        at = _at_limit_times(series, level, side, step)
        if at.size == 0:
            return []
        last_sample = series.index[-1]
        at_ns = at.asi8
        site_gap_ns = _SITE_GAP.value
        clean_weeks = params.get("clean_weeks")
        cap_source = params.get("cap_source")
        episodes: List[Episode] = []
        for start, end in stays(series, level, side, step, cap):
            if not _length((start, end)) > cap:
                continue
            inside = at_ns[(at_ns >= start.value) & (at_ns <= end.value)]
            past_cap = inside[inside - start.value > cap.value]
            detected = pd.Timestamp(int(past_cap[0]), tz="UTC")
            ongoing = bool(end == last_sample)
            evidence = {
                "level": float(level),
                "side": str(side),
                "duration_hours": _hours(_length((start, end))),
                "cap_hours": float(cap_hours),
                "cap_source": cap_source if isinstance(cap_source, str) else None,
                "merge_gap_hours": _hours(merge_gap(cap)),
                "clean_weeks": clean_weeks if type(clean_weeks) is int else None,
                "at_limit_samples": int(inside.size),
                "interruptions": int(np.count_nonzero(np.diff(inside) >= site_gap_ns)),
                "data_quality": True,
                "probable_cause": PROBABLE_CAUSE,
                "sign": SIGN,
            }
            assert_json_value(evidence)
            episodes.append(
                Episode(
                    channel=channel,
                    channels=(channel,),
                    onset=start,
                    detected=detected,
                    end=None if ongoing else end,
                    ongoing=ongoing,
                    evidence=evidence,
                )
            )
        return episodes

    # -- continuation ------------------------------------------------------

    def continued_from(self, episode: Episode, onset: pd.Timestamp) -> Episode:
        """``episode`` moved onto the earlier stored ``onset`` of the episode it continues (ADR-101 section 11.9.2).

        A copy whose ``evidence['duration_hours']`` grows by the hours from
        ``onset`` to the episode's own onset; every other evidence value is
        unchanged (``at_limit_samples`` and ``interruptions`` then describe the
        part read in the latest run only) and the input episode and its
        evidence are not mutated. When ``onset`` is not earlier than the
        episode's onset, the episode is returned unchanged.
        """
        new_onset = pd.Timestamp(onset)
        if not new_onset < pd.Timestamp(episode.onset):
            return episode
        added = _hours(pd.Timestamp(episode.onset) - new_onset)
        evidence = dict(episode.evidence or {})
        duration = evidence.get("duration_hours")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            evidence["duration_hours"] = float(duration) + added
        return replace(episode, onset=new_onset, evidence=evidence)
