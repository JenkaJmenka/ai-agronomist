"""stuck_tolerant: a heating pipe at rest while heating is not demanded (ADR-055 section 4; task HR-1).

A flat window of a heating pipe (``heating_circuit`` / ``pipe_temperature``) is
left alone, at any level, when over the same trailing window heating is not
demanded: the indoor air is above the heating setpoint by more than the air
channel's clean noise floor, or, without setpoint data, the outdoor air is
warmer than the indoor air by more than that margin. Without a context, or
without the demand channels, params and episodes are today's.

All data are synthetic, built here: 8 clean UTC weeks at a 5 minute cadence in
which heating is always demanded (air between 14 and 18 °C, heating setpoint
19.0, outdoor between 0 and 8 °C) and the pipe modulates with noise (never
flat). A humidity-like channel ``rh`` and a light channel ``sun`` are there for
the bindings that are not pipes.
"""

from __future__ import annotations

import functools
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import pytest

from src.config import SITE_LIMIT_REST_WITHOUT_EXPLANATION, SITE_STUCK_MIN_DURATION_HOURS
from src.models.site_detection import Bound, ChannelBinding, assert_json_value
from src.models.site_detection import site_context
from src.models.site_detection import stuck_tolerant
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

PIPE, AIR, SP, OUT, SUN, RH, WATER = "pipe", "air", "sp", "out", "sun", "rh", "water"
WEEK = 2016  # 5-minute samples per week
CLEAN_WEEKS = 8
T0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday; 8 winter weeks
TEST_DAY = pd.Timestamp("2026-03-11", tz="UTC")  # held-out day after the clean weeks (other seed)
SETPOINT = 19.0
STEP = 0.1
DET = StuckTolerantDetector()

EVIDENCE_KEYS = {
    "frozen_level",
    "spread",
    "tolerance",
    "dwell_width",
    "min_hours",
    "clean_spread_quantiles",
    "duration_hours",
    "sample_count",
}


# ---------------------------------------------------------------------------
# synthetic data
# ---------------------------------------------------------------------------


def _binding(key: str, role: str, quantity: str, unit: str) -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status="measured")


PIPE_B = _binding(PIPE, "heating_circuit", "pipe_temperature", "°C")
AIR_B = _binding(AIR, "indoor_sensor", "air_temperature", "°C")
SP_B = _binding(SP, "setpoint", "heating_temperature_setpoint", "°C")
OUT_B = _binding(OUT, "exogenous_weather", "air_temperature", "°C")
SUN_B = _binding(SUN, "exogenous_weather", "global_radiation", "W/m²")
RH_B = _binding(RH, "indoor_sensor", "relative_humidity", "%")
WATER_B = _binding(WATER, "heating_circuit", "water_temperature", "°C")

ALL = (PIPE_B, AIR_B, SP_B, OUT_B)
ALL_SUN = (PIPE_B, AIR_B, SP_B, OUT_B, SUN_B)
NO_SP = (PIPE_B, AIR_B, OUT_B)


def _hours(idx: pd.DatetimeIndex) -> np.ndarray:
    return idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0


def _q(x: np.ndarray) -> np.ndarray:
    return np.round(x / STEP) * STEP


def _frame(start: pd.Timestamp, periods: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq="5min", tz="UTC")
    h = _hours(idx)
    t = np.arange(periods) * 5.0 / 60.0  # hours since start
    pipe = 45.0 + 8.0 * np.sin(2 * np.pi * t / 5.0) + 3.0 * np.sin(2 * np.pi * h / 24.0) + rng.normal(0.0, 0.3, periods)
    air = np.clip(16.0 + 1.8 * np.sin(2 * np.pi * (h - 8.0) / 24.0) + rng.normal(0.0, 0.1, periods), 14.0, 18.0)
    out = np.clip(4.0 + 3.5 * np.sin(2 * np.pi * (h - 9.0) / 24.0) + rng.normal(0.0, 0.2, periods), 0.0, 8.0)
    day = (h > 6.0) & (h < 18.0)
    sun = np.where(day, np.maximum(700.0 * np.sin(np.pi * (h - 6.0) / 12.0) + 30.0 + rng.normal(0.0, 5.0, periods), 1.0), 0.0)
    rh = np.clip(75.0 + 13.0 * np.cos(2 * np.pi * (h - 3.0) / 24.0) + rng.normal(0.0, 0.4, periods), 55.0, 95.0)
    return pd.DataFrame(
        {
            PIPE: _q(pipe),
            AIR: _q(air),
            SP: np.full(periods, SETPOINT),
            OUT: _q(out),
            SUN: sun.round(1),
            RH: _q(rh),
        },
        index=idx,
    )


@functools.lru_cache(maxsize=1)
def _full_clean() -> pd.DataFrame:
    return _frame(T0, CLEAN_WEEKS * WEEK, seed=7)


def _clean_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    full = _full_clean()
    return {T0 + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(CLEAN_WEEKS)}


def _test_frame() -> pd.DataFrame:
    """Three days from the day before TEST_DAY (so a trailing window always fits), another seed."""
    return _frame(TEST_DAY - pd.Timedelta(days=1), 3 * 288, seed=101)


def _span(start_h: float, hours: float) -> Tuple[pd.Timestamp, pd.Timestamp]:
    f0 = TEST_DAY + pd.Timedelta(hours=start_h)
    return f0, f0 + pd.Timedelta(hours=hours)


def _in(frame: pd.DataFrame, f0, f1) -> np.ndarray:
    return (frame.index >= f0) & (frame.index < f1)


def _set(frame: pd.DataFrame, key: str, f0, f1, value) -> pd.DataFrame:
    out = frame.copy()
    out.loc[_in(out, f0, f1), key] = value
    return out


def _overlaps(ep, f0, f1) -> bool:
    end = ep.end if ep.end is not None else pd.Timestamp.max.tz_localize("UTC")
    return ep.onset < f1 and end >= f0


def _hits(eps, f0, f1) -> List:
    return [e for e in eps if _overlaps(e, f0, f1)]


def _context(bindings: Sequence[ChannelBinding]) -> SiteContext:
    return SiteContext(bindings=tuple(bindings))


def _bound(bindings: Sequence[ChannelBinding], key: str) -> Bound:
    return next(e for e in DET.plan(bindings) if isinstance(e, Bound) and e.binding_key == key)


@functools.lru_cache(maxsize=None)
def _params(bindings: Tuple[ChannelBinding, ...], key: str = PIPE, with_context: bool = True) -> Dict:
    bound = _bound(bindings, key)
    return DET.calibrate(bound, _clean_weeks(), context=_context(bindings) if with_context else None)


# The held-out rest: pipe flat at 35.0 from 10:00 to 18:00 on TEST_DAY.
REST = _span(10.0, 8.0)


def _rest_frame(air_above: bool = True) -> pd.DataFrame:
    frame = _set(_test_frame(), PIPE, *REST, 35.0)
    if air_above:
        frame = _set(frame, AIR, *REST, 21.0)
    return frame


def _detect(bindings: Sequence[ChannelBinding], frame: pd.DataFrame, params: Dict) -> List:
    return DET.detect(_bound(bindings, PIPE), frame, params)


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_no_demand_channels_is_todays_behaviour():
    bindings = [PIPE_B]
    plan = DET.plan(bindings)
    assert plan == [Bound(PIPE, (PIPE,))]
    bound = plan[0]
    assert bound.context_channels == ()
    weeks = _clean_weeks()
    params = DET.calibrate(bound, weeks)
    assert params == DET.calibrate(bound, weeks, context=_context(bindings))
    assert params["usable"] is True
    assert "heating_rest" not in params
    assert "site_context_signature" not in params
    eps = DET.detect(bound, _rest_frame(), params)
    assert len(_hits(eps, *REST)) >= 1


def test_plan_adds_heating_context_only_for_pipe_bindings():
    with_sun = [PIPE_B, AIR_B, SP_B, OUT_B, SUN_B, WATER_B]
    assert _bound(with_sun, PIPE).context_channels == (SUN, AIR, SP, OUT)
    assert _bound(with_sun, PIPE) == Bound(PIPE, (PIPE,), (SUN, AIR, SP, OUT))
    assert _bound(with_sun, AIR) == Bound(AIR, (AIR,), (SUN,))
    assert _bound(with_sun, WATER) == Bound(WATER, (WATER,), (SUN,))

    without_sun = [PIPE_B, AIR_B, SP_B, OUT_B, WATER_B]
    assert _bound(without_sun, PIPE) == Bound(PIPE, (PIPE,), (AIR, SP, OUT))
    assert _bound(without_sun, AIR) == Bound(AIR, (AIR,), ())
    assert _bound(without_sun, WATER) == Bound(WATER, (WATER,), ())
    # Only bindings that are present are added, in the fixed order.
    assert _bound([OUT_B, PIPE_B, AIR_B], PIPE) == Bound(PIPE, (PIPE,), (AIR, OUT))


def test_pipe_rest_while_air_above_heating_setpoint_is_not_flagged():
    params = _params(ALL)
    assert params["usable"] is True
    assert params["heating_rest"]["air"] == AIR
    assert params["heating_rest"]["setpoint"] == SP
    frame = _rest_frame()
    assert _hits(_detect(ALL, frame, params), *REST) == []
    # Not vacuous: without the explanation the same rest is flagged.
    plain = _params(ALL, with_context=False)
    assert "heating_rest" not in plain
    assert len(_hits(_detect(ALL, frame, plain), *REST)) >= 1


def test_pipe_freeze_while_heating_is_demanded_is_flagged():
    params = _params(ALL)
    span = _span(9.0, 8.0)
    frame = _set(_test_frame(), PIPE, *span, 50.0)
    assert (frame.loc[_in(frame, *span), AIR] < SETPOINT).all()
    assert len(_hits(_detect(ALL, frame, params), *span)) >= 1


def test_rest_that_runs_into_heating_demand_is_flagged_once_demand_dominates_the_window():
    params = _params(ALL)
    margin = params["heating_rest"]["margin"]
    min_hours = params["min_hours"]
    rest = _span(10.0, 14.0)
    demand_returns = TEST_DAY + pd.Timedelta(hours=16.0)
    frame = _set(_test_frame(), PIPE, *rest, 35.0)
    frame = _set(frame, AIR, rest[0], demand_returns, 21.0)
    eps = _hits(_detect(ALL, frame, params), *rest)
    assert len(eps) == 1

    # First sample whose trailing min_hours window has a not-demanded share below 0.5.
    not_demanded = (frame[AIR] - frame[SP]) > margin
    window = pd.Timedelta(hours=min_hours)
    first: Optional[pd.Timestamp] = None
    for t in frame.index[frame.index >= frame.index[0] + window]:
        w = not_demanded[(not_demanded.index >= t - window) & (not_demanded.index <= t)]
        if t >= rest[0] and w.mean() < 0.5:
            first = t
            break
    assert first is not None
    assert eps[0].detected >= first
    # The trailing window, not the rest since its start, decides (ADR-055 4.2):
    # the flag rises within about min_hours / 2 of demand returning, whatever
    # happened earlier in the rest.
    assert eps[0].detected <= demand_returns + window


def test_outdoor_warmer_than_air_explains_when_no_setpoint_channel():
    params = _params(NO_SP)
    assert params["heating_rest"]["setpoint"] is None
    assert params["heating_rest"]["outdoor"] == OUT
    base = _rest_frame(air_above=False)
    rest_air = base.loc[_in(base, *REST), AIR].to_numpy()
    warm = base.copy()
    warm.loc[_in(warm, *REST), OUT] = rest_air + 3.0
    assert _hits(_detect(NO_SP, warm, params), *REST) == []
    cold = base.copy()
    cold.loc[_in(cold, *REST), OUT] = rest_air - 3.0
    assert len(_hits(_detect(NO_SP, cold, params), *REST)) >= 1


def test_setpoint_takes_precedence_over_outdoor_per_sample():
    params = _params(ALL)
    frame = _rest_frame(air_above=False)
    rest_air = frame.loc[_in(frame, *REST), AIR].to_numpy()
    assert (rest_air < SETPOINT).all()
    frame.loc[_in(frame, *REST), OUT] = rest_air + 3.0
    assert len(_hits(_detect(ALL, frame, params), *REST)) >= 1


def test_air_within_margin_of_setpoint_counts_as_demanded():
    params = _params(ALL)
    margin = params["heating_rest"]["margin"]
    assert margin > 0.0
    frame = _set(_test_frame(), PIPE, *REST, 35.0)
    frame = _set(frame, AIR, *REST, SETPOINT + margin / 2.0)
    assert len(_hits(_detect(ALL, frame, params), *REST)) >= 1


def test_missing_demand_columns_at_detection_explain_nothing():
    params = _params(ALL)
    frame = _rest_frame()
    no_air = frame.drop(columns=[AIR])
    assert len(_hits(_detect(ALL, no_air, params), *REST)) >= 1
    nan_air = frame.copy()
    nan_air[AIR] = np.nan
    assert len(_hits(_detect(ALL, nan_air, params), *REST)) >= 1


def test_low_demand_coverage_explains_nothing():
    params = _params(ALL)
    frame = _rest_frame()
    pos = np.flatnonzero(_in(frame, *REST))
    nan_pos = pos[(np.arange(pos.size) % 5) < 3]  # 60 % of the rest's samples
    assert abs(nan_pos.size / pos.size - 0.6) < 0.01
    col = frame.columns.get_loc(AIR)
    frame.iloc[nan_pos, col] = np.nan
    assert len(_hits(_detect(ALL, frame, params), *REST)) >= 1


def test_signature_unchanged_for_other_bindings_and_set_for_pipes():
    limit_rest = {"level": 100.0, "side": "upper", "light": {"channel": SUN}}
    if "relative_humidity" in SITE_LIMIT_REST_WITHOUT_EXPLANATION:
        limit_rest["always"] = True
    parts = {"limit_rest": limit_rest}
    if "relative_humidity" in SITE_STUCK_MIN_DURATION_HOURS:
        parts["min_duration"] = {"hours": float(SITE_STUCK_MIN_DURATION_HOURS["relative_humidity"])}
    expected = site_context.context_signature(parts)
    assert expected is not None
    for bindings in ([RH_B, SUN_B], [RH_B, SUN_B, PIPE_B, AIR_B, SP_B, OUT_B]):
        bound = _bound(bindings, RH)
        assert DET.context_signature(bound, _context(bindings)) == expected

    with_sp = [PIPE_B, AIR_B, SP_B, OUT_B]
    without_sp = [PIPE_B, AIR_B, OUT_B]
    sig_sp = DET.context_signature(_bound(with_sp, PIPE), _context(with_sp))
    sig_no_sp = DET.context_signature(_bound(without_sp, PIPE), _context(without_sp))
    assert sig_sp is not None
    assert sig_no_sp is not None
    assert sig_sp != sig_no_sp
    assert _params(ALL)["site_context_signature"] == sig_sp
    assert _params(NO_SP)["site_context_signature"] == sig_no_sp


def test_saturation_rule_unchanged_with_heating_bindings_present():
    plain = _params((RH_B, SUN_B), key=RH)
    crowded = _params((RH_B, SUN_B, AIR_B, SP_B, OUT_B, PIPE_B), key=RH)
    assert "limit_rest" in plain
    assert "heating_rest" not in crowded
    assert crowded == plain


def test_heating_params_and_evidence_are_json_values():
    params = _params(ALL_SUN)
    assert "heating_rest" in params
    assert set(params["heating_rest"]) == {"air", "setpoint", "outdoor", "margin"}
    assert_json_value(params)
    span = _span(9.0, 8.0)
    frame = _set(_test_frame(), PIPE, *span, 50.0)
    eps = _hits(_detect(ALL_SUN, frame, params), *span)
    assert eps
    for ep in eps:
        assert set(ep.evidence) == EVIDENCE_KEYS
        assert_json_value(ep.evidence)


def _weeks_with_air(value: float) -> Dict[pd.Timestamp, pd.DataFrame]:
    """The clean weeks, copied, with the AIR column set to ``value`` in every week."""
    weeks = {}
    for start, frame in _clean_weeks().items():
        week = frame.copy()
        week[AIR] = value
        weeks[start] = week
    return weeks


@pytest.mark.parametrize(
    "bindings, air_value",
    [
        pytest.param((PIPE_B, AIR_B), None, id="no_setpoint_nor_outdoor"),
        pytest.param(ALL, np.nan, id="air_never_finite_in_clean_weeks"),
        pytest.param(ALL, 17.0, id="constant_air_gives_zero_margin"),
    ],
)
def test_heating_rest_is_absent_without_usable_demand_data(bindings, air_value):
    clean_before = _full_clean().copy()
    bound = _bound(bindings, PIPE)
    weeks = _clean_weeks() if air_value is None else _weeks_with_air(air_value)
    if air_value is None:
        assert bound.context_channels == (AIR,)
        assert stuck_tolerant._heating_rest_spec(bound, _context(bindings)) is None
    params = DET.calibrate(bound, weeks, context=_context(bindings))
    assert params["usable"] is True
    assert "heating_rest" not in params
    # A rest with air above the setpoint is flagged, as without the rule.
    assert len(_hits(DET.detect(bound, _rest_frame(), params), *REST)) >= 1

    # Positive twin: ALL with the unmodified clean weeks explains the same rest.
    full_bound = _bound(ALL, PIPE)
    twin = DET.calibrate(full_bound, _clean_weeks(), context=_context(ALL))
    assert "heating_rest" in twin
    assert _hits(DET.detect(full_bound, _rest_frame(), twin), *REST) == []
    # The cached clean frame stays unchanged for the other tests.
    pd.testing.assert_frame_equal(_full_clean(), clean_before)
