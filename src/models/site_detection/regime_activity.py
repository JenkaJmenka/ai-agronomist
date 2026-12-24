"""Activity in a greenhouse a user marked empty (ADR-107 D7, D8).

One kind, ``activity_in_empty_house``, four rules. Each rule is one binding per
subject channel, so a missing sensor shows as an ``Inactive`` entry with its
reason:

| rule       | subject (role / quantity)                          | witnesses (context channels, in order)           |
|------------|----------------------------------------------------|--------------------------------------------------|
| ``pipe``     | ``heating_circuit`` / ``pipe_temperature``             | indoor air temperature                          |
| ``opening``  | ``actuator_state`` / ``vent_position``, ``screen_position`` | none                                       |
| ``air_rise`` | ``indoor_sensor`` / ``air_temperature``               | a light channel (outdoor before indoor), outdoor air temperature |
| ``light``    | ``indoor_sensor`` / a light quantity                  | an outdoor light channel                        |

A sample can fire only where ``site_context.regime_at`` gives a period of a kind
the class declares in ``active_only_in_regimes`` (``REGIME_EMPTY`` only, read by
``site_context.in_regime(..., kinds=active_only_in_regimes)`` here and by
``site_context.active_regime_kinds`` in the regime pass, ADR-109 D5): a
``no_crop`` house may be heated, lit or aired on purpose (ADR-107 D4). Firing
samples less than ``SITE_REGIME_EPISODE_GAP_HOURS`` apart are one episode.
``continued_from`` gives the runner a continued episode whose
``duration_hours`` counts from the stored onset (ADR-109 D8).

"Dark" is ``light_level.dark_level`` of the light channel's clean weeks
(ADR-048 D5), the only learned part. Every margin, step and time is a typed
default of ``src/config.py``, NOT calibrated and NOT measured (ADR-107 section 9
item 3): an episode carries the facts and makes no claim about the cause.

Channels are chosen by inventory role, quantity and status only
(``selection.by_quantity``); no channel is chosen by its key. Pure: this module
imports nothing from ``src.api``, ``src.db``, ``src.live`` or ``src.vendors`` and
reads no clock. It never reads the periods of a context except through
``site_context``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    SITE_CONTEXT_LIGHT_QUANTITIES,
    SITE_REGIME_AIR_RISE_C,
    SITE_REGIME_AIR_RISE_WINDOW_MINUTES,
    SITE_REGIME_EPISODE_GAP_HOURS,
    SITE_REGIME_MIN_MINUTES,
    SITE_REGIME_OUTDOOR_RISE_C,
    SITE_REGIME_PIPE_ABOVE_AIR_C,
    SITE_REGIME_POSITION_STEP,
)
from src.models.site_detection import light_level, site_context
from src.models.site_detection.budget import merge_runs
from src.models.site_detection.contracts import (
    REGIME_EMPTY,
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    PlanEntry,
    SiteContext,
    assert_json_value,
)
from src.models.site_detection.selection import by_quantity, missing_reason

DETECTOR_ID = "activity_in_empty_house"

# ADR-016 vocabulary (role and quantity values of the channel inventory).
ROLE_INDOOR = "indoor_sensor"
ROLE_HEATING = "heating_circuit"
ROLE_ACTUATOR = "actuator_state"
ROLE_OUTDOOR = "exogenous_weather"
Q_AIR_T = "air_temperature"
Q_PIPE_T = "pipe_temperature"
Q_POSITIONS: Tuple[str, ...] = ("vent_position", "screen_position")

RULE_PIPE = "pipe"
RULE_OPENING = "opening"
RULE_AIR_RISE = "air_rise"
RULE_LIGHT = "light"
RULES: Tuple[str, ...] = (RULE_PIPE, RULE_OPENING, RULE_AIR_RISE, RULE_LIGHT)

_BINDING_SEP = ":"
_SECONDS_PER_HOUR = 3600.0
_MINUTES_PER_HOUR = 60.0

# What every ``_rule_*`` function returns: the fire mask, the measure compared
# with the limit, the expected values, and whether the mask must be held.
RuleResult = Tuple[np.ndarray, np.ndarray, Dict[str, Any], bool]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _first(bindings: Sequence[ChannelBinding], role: str, quantities: Sequence[str]) -> Optional[ChannelBinding]:
    """The first usable binding (inventory order) of ``role`` with a quantity in ``quantities``."""
    for q in quantities:
        found = by_quantity(bindings, role, q)
        if found:
            return found[0]
    return None


def _light_witness(bindings: Sequence[ChannelBinding]) -> Optional[ChannelBinding]:
    """A light channel for ``air_rise``: an outdoor light before an indoor one."""
    return _first(bindings, ROLE_OUTDOOR, SITE_CONTEXT_LIGHT_QUANTITIES) or _first(
        bindings, ROLE_INDOOR, SITE_CONTEXT_LIGHT_QUANTITIES
    )


def _rule_of(bound: Bound) -> str:
    return bound.binding_key.split(_BINDING_SEP, 1)[0]


def _witnesses(bound: Bound) -> Dict[str, str]:
    """Witness name -> channel key, from the context channels in the order ``plan`` writes them."""
    names = {
        RULE_PIPE: ("air",),
        RULE_OPENING: (),
        RULE_AIR_RISE: ("light", "outdoor_air"),
        RULE_LIGHT: ("outdoor_light",),
    }.get(_rule_of(bound), ())
    return {name: key for name, key in zip(names, bound.context_channels)}


def _light_channels(bound: Bound) -> List[str]:
    """The channels of the binding whose dark level the rule needs."""
    rule = _rule_of(bound)
    w = _witnesses(bound)
    if rule == RULE_AIR_RISE and "light" in w:
        return [w["light"]]
    if rule == RULE_LIGHT and bound.channels and "outdoor_light" in w:
        return [bound.channels[0], w["outdoor_light"]]
    return []


def _finite_values(frame: pd.DataFrame, key: str) -> np.ndarray:
    if frame is None or key not in frame.columns or frame.empty:
        return np.array([], dtype="float64")
    s = pd.to_numeric(frame[key], errors="coerce").astype("float64")
    s = pd.Series(s.to_numpy(), index=pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))).sort_index()
    v = s.to_numpy()
    return v[np.isfinite(v)]


def _prepare(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` on a sorted UTC index without duplicate timestamps, values as float."""
    idx = pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))
    out = frame.apply(pd.to_numeric, errors="coerce").astype("float64")
    out.index = idx
    out = out.sort_index()
    return out[~out.index.duplicated(keep="first")]


def _column(frame: pd.DataFrame, key: Optional[str]) -> pd.Series:
    if key is None or key not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype="float64")
    return frame[key]


def _held(cond: np.ndarray, index: pd.DatetimeIndex, minutes: float) -> np.ndarray:
    """Samples of runs of consecutive true samples that last at least ``minutes`` (first to last sample).

    Vectorised from the run boundaries of the mask: ``np.diff`` of the mask
    padded with False on both sides gives +1 at each run's first sample and -1
    after its last one.
    """
    mask = np.asarray(cond).astype(bool)
    out = np.zeros(mask.shape, dtype=bool)
    if mask.size == 0:
        return out
    step = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    starts = np.flatnonzero(step == 1)
    lasts = np.flatnonzero(step == -1) - 1
    if starts.size == 0:
        return out
    long_enough = np.asarray(index[lasts] - index[starts] >= pd.Timedelta(minutes=minutes), dtype=bool)
    starts, lasts = starts[long_enough], lasts[long_enough]
    marks = np.zeros(mask.size + 1, dtype=np.int64)
    np.add.at(marks, starts, 1)
    np.add.at(marks, lasts + 1, -1)
    out[:] = np.cumsum(marks[:-1]) > 0
    return out


def _value(x: Any) -> Optional[float]:
    v = float(x)
    return v if np.isfinite(v) else None


def _iso(ts: Any) -> Optional[str]:
    return None if ts is None else pd.Timestamp(ts).isoformat()


# ---------------------------------------------------------------------------
# rules: each returns a RuleResult (fire mask, measure compared with the limit, expected, held)
# ---------------------------------------------------------------------------


def _rule_pipe(f: pd.DataFrame, subject: str, w: Mapping[str, str], dark: Mapping[str, float]) -> RuleResult:
    pipe = _column(f, subject).to_numpy()
    air = _column(f, w.get("air")).to_numpy()
    with np.errstate(invalid="ignore"):
        margin = pipe - air
        cond = np.isfinite(margin) & (margin >= SITE_REGIME_PIPE_ABOVE_AIR_C)
    expected = {"pipe_above_air_c": float(SITE_REGIME_PIPE_ABOVE_AIR_C), "min_minutes": SITE_REGIME_MIN_MINUTES}
    return cond, margin, expected, True


def _rule_opening(f: pd.DataFrame, subject: str, w: Mapping[str, str], dark: Mapping[str, float]) -> RuleResult:
    pos = _column(f, subject).to_numpy()
    step = np.full(pos.shape, np.nan)
    finite = np.flatnonzero(np.isfinite(pos))
    if finite.size > 1:
        step[finite[1:]] = np.abs(np.diff(pos[finite]))
    with np.errstate(invalid="ignore"):
        cond = np.isfinite(step) & (step >= SITE_REGIME_POSITION_STEP)
    return cond, step, {"position_step": float(SITE_REGIME_POSITION_STEP)}, False


def _rolling(s: pd.Series, how: str) -> np.ndarray:
    r = s.rolling(pd.Timedelta(minutes=SITE_REGIME_AIR_RISE_WINDOW_MINUTES), closed="both", min_periods=1)
    return getattr(r, how)().to_numpy(dtype="float64")


def _rule_air_rise(f: pd.DataFrame, subject: str, w: Mapping[str, str], dark: Mapping[str, float]) -> RuleResult:
    air_s = _column(f, subject)
    light_s = _column(f, w.get("light"))
    out_s = _column(f, w.get("outdoor_air"))
    air = air_s.to_numpy()
    rise = air - _rolling(air_s, "min")
    dark_level = dark.get(str(w.get("light")))
    light_count = _rolling(light_s, "count")
    light_max = _rolling(light_s, "max")
    out_count = _rolling(out_s, "count")
    out_min = _rolling(out_s, "min")
    out_max = _rolling(out_s, "max")
    # Last finite outdoor sample of the window (count > 0 guarantees it lies inside).
    out_last = out_s.ffill().to_numpy(dtype="float64")
    with np.errstate(invalid="ignore"):
        cond = (
            np.isfinite(air)
            & (rise >= SITE_REGIME_AIR_RISE_C)
            # Every finite light sample of the window is dark; a window without one does not fire.
            & (light_count > 0)
            & (dark_level is not None)
            & (light_max <= (np.inf if dark_level is None else float(dark_level)))
            # Outdoor air rose less than the limit and no outdoor sample of the window reached indoor air.
            & (out_count > 0)
            & ((out_last - out_min) < SITE_REGIME_OUTDOOR_RISE_C)
            & (out_max < air)
        )
    expected = {
        "air_rise_c": float(SITE_REGIME_AIR_RISE_C),
        "window_minutes": SITE_REGIME_AIR_RISE_WINDOW_MINUTES,
        "outdoor_rise_below_c": float(SITE_REGIME_OUTDOOR_RISE_C),
        "light_at_or_below": None if dark_level is None else float(dark_level),
    }
    return cond, rise, expected, False


def _rule_light(f: pd.DataFrame, subject: str, w: Mapping[str, str], dark: Mapping[str, float]) -> RuleResult:
    inside = _column(f, subject).to_numpy()
    outside = _column(f, w.get("outdoor_light")).to_numpy()
    d_in = dark.get(subject)
    d_out = dark.get(str(w.get("outdoor_light")))
    if d_in is None or d_out is None:
        return np.zeros(inside.shape, dtype=bool), inside, {}, True
    with np.errstate(invalid="ignore"):
        excess = inside - float(d_in)
        cond = np.isfinite(inside) & np.isfinite(outside) & (excess > 0.0) & (outside <= float(d_out))
    expected = {
        "indoor_above": float(d_in),
        "outdoor_at_or_below": float(d_out),
        "min_minutes": SITE_REGIME_MIN_MINUTES,
    }
    return cond, excess, expected, True


_RULE_FNS = {
    RULE_PIPE: _rule_pipe,
    RULE_OPENING: _rule_opening,
    RULE_AIR_RISE: _rule_air_rise,
    RULE_LIGHT: _rule_light,
}


# ---------------------------------------------------------------------------
# detector
# ---------------------------------------------------------------------------


class RegimeActivityDetector:
    """Activity in a house marked empty (SiteDetector, ADR-107 D7)."""

    detector_id = DETECTOR_ID
    accepts_site_context = True
    detects_with_context = True
    continues_episodes = True
    # The regime kinds this kind is active in only (ADR-107 D4, ADR-109 D5).
    active_only_in_regimes: Tuple[str, ...] = (REGIME_EMPTY,)
    episode_gap_hours: float = float(SITE_REGIME_EPISODE_GAP_HOURS)
    lookback_hours: float = float(SITE_REGIME_AIR_RISE_WINDOW_MINUTES) / _MINUTES_PER_HOUR

    # -- plan --------------------------------------------------------------

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per subject channel (``'<rule>:<channel_key>'``), or one Inactive per rule (``'<rule>'``)."""
        out: List[PlanEntry] = []

        def emit(rule: str, subjects: List[ChannelBinding], subject_reason: str, witnesses: Sequence[Tuple[Optional[ChannelBinding], str]]) -> None:
            if not subjects:
                out.append(Inactive(rule, subject_reason))
                return
            keys: List[str] = []
            for found, reason in witnesses:
                if found is None:
                    out.append(Inactive(rule, reason))
                    return
                keys.append(found.channel_key)
            for b in subjects:
                out.append(Bound(f"{rule}{_BINDING_SEP}{b.channel_key}", (b.channel_key,), tuple(keys)))

        emit(
            RULE_PIPE,
            by_quantity(bindings, ROLE_HEATING, Q_PIPE_T),
            missing_reason(ROLE_HEATING, Q_PIPE_T),
            [(_first(bindings, ROLE_INDOOR, (Q_AIR_T,)), missing_reason(ROLE_INDOOR, Q_AIR_T))],
        )
        emit(
            RULE_OPENING,
            [b for q in Q_POSITIONS for b in by_quantity(bindings, ROLE_ACTUATOR, q)],
            missing_reason(ROLE_ACTUATOR, Q_POSITIONS[0]),
            [],
        )
        emit(
            RULE_AIR_RISE,
            by_quantity(bindings, ROLE_INDOOR, Q_AIR_T),
            missing_reason(ROLE_INDOOR, Q_AIR_T),
            [
                (_light_witness(bindings), missing_reason(ROLE_OUTDOOR, SITE_CONTEXT_LIGHT_QUANTITIES[0])),
                (_first(bindings, ROLE_OUTDOOR, (Q_AIR_T,)), missing_reason(ROLE_OUTDOOR, Q_AIR_T)),
            ],
        )
        emit(
            RULE_LIGHT,
            [b for q in SITE_CONTEXT_LIGHT_QUANTITIES for b in by_quantity(bindings, ROLE_INDOOR, q)],
            missing_reason(ROLE_INDOOR, SITE_CONTEXT_LIGHT_QUANTITIES[0]),
            [
                (
                    _first(bindings, ROLE_OUTDOOR, SITE_CONTEXT_LIGHT_QUANTITIES),
                    missing_reason(ROLE_OUTDOOR, SITE_CONTEXT_LIGHT_QUANTITIES[0]),
                )
            ],
        )
        return out

    # -- site context ------------------------------------------------------

    def context_signature(self, bound: Bound, context: Optional[SiteContext]) -> Optional[str]:
        """None: calibration reads no part of the context (the periods are read at detection)."""
        return None

    # -- calibrate ---------------------------------------------------------

    def calibrate(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
    ) -> Dict[str, Any]:
        """``{'usable': True, 'dark_levels': {channel_key: level}}``; usable False when a needed dark level is None."""
        frames = [clean_frames_by_week[k] for k in sorted(clean_frames_by_week, key=str)]
        dark_levels: Dict[str, float] = {}
        for key in _light_channels(bound):
            level = light_level.dark_level([_finite_values(f, key) for f in frames])
            if level is None:
                return {"usable": False, "reason": f"no clean light samples on channel {key}", "dark_levels": {}}
            dark_levels[key] = float(level)
        return {"usable": True, "dark_levels": dark_levels}

    # -- detect ------------------------------------------------------------

    def detect(
        self,
        bound: Bound,
        frame: pd.DataFrame,
        params: Mapping[str, Any],
        context: Optional[SiteContext] = None,
    ) -> List[Episode]:
        """Episodes of the binding's rule inside periods of the declared kinds; [] without context or usable params."""
        if context is None or not isinstance(params, Mapping) or params.get("usable") is not True:
            return []
        rule_fn = _RULE_FNS.get(_rule_of(bound))
        if rule_fn is None or not bound.channels or frame is None or frame.empty:
            return []
        f = _prepare(frame)
        active = site_context.in_regime(context, f.index, kinds=self.active_only_in_regimes)
        if not active.any():
            return []
        subject = bound.channels[0]
        w = _witnesses(bound)
        raw_dark = params.get("dark_levels")
        dark = {str(k): float(v) for k, v in raw_dark.items()} if isinstance(raw_dark, Mapping) else {}
        if any(key not in dark for key in _light_channels(bound)):
            return []
        cond, measure, expected, held = rule_fn(f, subject, w, dark)
        cond = np.asarray(cond, dtype=bool) & active
        if held:
            cond = _held(cond, f.index, SITE_REGIME_MIN_MINUTES)
        fire_pos = np.flatnonzero(cond)
        if fire_pos.size == 0:
            return []
        pos_of_ts = {f.index[p]: int(p) for p in fire_pos}
        last_ts = f.index[-1]
        calibration = {"dark_levels": dict(dark)} if dark else None
        episodes: List[Episode] = []
        for start, end in merge_runs([f.index[p] for p in fire_pos], self.episode_gap_hours * _MINUTES_PER_HOUR):
            a, b = pos_of_ts[start], pos_of_ts[end]
            in_run = fire_pos[(fire_pos >= a) & (fire_pos <= b)]
            peak = int(in_run[np.nanargmax(np.asarray(measure, dtype="float64")[in_run])])
            ongoing = end == last_ts
            evidence = self._evidence(
                bound, context, f, subject, w, expected, calibration, peak, in_run, start, end, measure
            )
            assert_json_value(evidence)
            episodes.append(
                Episode(
                    channel=subject,
                    channels=(subject,),
                    onset=start,
                    detected=start,
                    end=None if ongoing else end,
                    ongoing=bool(ongoing),
                    evidence=evidence,
                )
            )
        return episodes

    # -- continuation ------------------------------------------------------

    def continued_from(self, episode: Episode, onset: pd.Timestamp) -> Episode:
        """``episode`` moved onto the earlier stored ``onset`` of the episode it continues (ADR-109 D8).

        A copy whose ``evidence['observed']['duration_hours']`` grows by the
        hours from ``onset`` to the episode's own onset, so the duration counts
        from the final onset; every other evidence value is unchanged and the
        input episode and its evidence dicts are not mutated. ``firing_samples``,
        the peak and the witnesses stay those of the latest run. When ``onset``
        is not earlier than the episode's onset, the episode is returned
        unchanged.
        """
        new_onset = pd.Timestamp(onset)
        if not new_onset < pd.Timestamp(episode.onset):
            return episode
        added = float((pd.Timestamp(episode.onset) - new_onset).total_seconds() / _SECONDS_PER_HOUR)
        evidence = dict(episode.evidence or {})
        observed = evidence.get("observed")
        if isinstance(observed, Mapping):
            observed = dict(observed)
            duration = observed.get("duration_hours")
            if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                observed["duration_hours"] = float(duration) + added
            evidence["observed"] = observed
        return replace(episode, onset=new_onset, evidence=evidence)

    def _evidence(
        self,
        bound: Bound,
        context: SiteContext,
        f: pd.DataFrame,
        subject: str,
        w: Mapping[str, str],
        expected: Dict[str, Any],
        calibration: Optional[Dict[str, Any]],
        peak: int,
        in_run: np.ndarray,
        start: pd.Timestamp,
        end: pd.Timestamp,
        measure: Any,
    ) -> Dict[str, Any]:
        """The ADR-101 section 5.1 shape (ADR-107 D7): aggregates and the peak sample only, never a series."""
        rule = _rule_of(bound)
        binding = next((b for b in context.bindings if b.channel_key == subject), None)
        peak_ts = f.index[peak]
        value = _value(_column(f, subject).iloc[peak])
        period = site_context.regime_at(context, start)
        regime = (
            None
            if period is None
            else {
                "period_id": period.period_id,
                "kind": period.kind,
                "start": _iso(period.start),
                "end": _iso(period.end),
            }
        )
        witnesses = {name: {"channel": key, "value": _value(_column(f, key).iloc[peak])} for name, key in w.items()}
        return {
            "type": DETECTOR_ID,
            "owner": DETECTOR_ID,
            "rule": rule,
            "subject": {
                "channel": subject,
                "role": None if binding is None else binding.role,
                "quantity": None if binding is None else binding.quantity,
            },
            "observed": {
                "peak_value": value,
                "peak_time": _iso(peak_ts),
                "peak_measure": _value(np.asarray(measure, dtype="float64")[peak]),
                "firing_samples": int(in_run.size),
                "duration_hours": float((end - start).total_seconds() / _SECONDS_PER_HOUR),
            },
            "expected": expected,
            "calibration": calibration,
            "context": {"regime": regime, "witnesses": witnesses},
            "facts": {"channel": subject, "value": value, "time": _iso(peak_ts), "rule": rule},
        }
