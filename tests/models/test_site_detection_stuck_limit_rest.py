"""stuck_tolerant: a rest at the physical limit of air moisture needs no explanation (ADR-061 D1, task SN-2).

For an inventory quantity listed in ``SITE_LIMIT_REST_WITHOUT_EXPLANATION``
(relative humidity at 100 %, humidity deficit at 0) a flat window whose median
lies within ``dwell_width`` of the level is left alone by day and by night,
with or without a light channel or a stored humidity band. An empty tuple gives
ADR-048 D5 exactly.

All data are synthetic, built here (generators copied from
``test_site_detection_stuck_context.py``): 8 clean UTC weeks at a 5 minute
cadence of a humidity-like channel ``rh`` (never at 100), a humidity-deficit
channel ``hd`` (never at 0) and a light channel ``sun`` (0.0 at night).
"""

from __future__ import annotations

from typing import Dict, List, Sequence

import numpy as np
import pandas as pd

from src.config import SITE_LIMIT_REST_WITHOUT_EXPLANATION, SITE_SATURATION_REST_LEVELS
from src.models.site_detection import Bound, ChannelBinding, assert_json_value, site_context, stuck_tolerant
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

RH, SUN, HD = "rh", "sun", "hd"
WEEK = 2016  # 5-minute samples per week
CLEAN_WEEKS = 8
T0 = pd.Timestamp("2026-07-06", tz="UTC")  # a Monday
TEST_DAY = pd.Timestamp("2026-07-20", tz="UTC")  # held-out day (other noise seed)
STEP = 0.1
DET = StuckTolerantDetector()

# The seven evidence keys pinned by
# tests/models/test_site_detection_stuck_tolerant.py::test_evidence_is_json_and_has_no_series.
EVIDENCE_KEYS = {"frozen_level", "spread", "tolerance", "dwell_width", "min_hours", "clean_spread_quantiles", "duration_hours", "sample_count"}


# ---------------------------------------------------------------------------
# synthetic data
# ---------------------------------------------------------------------------


def _binding(key: str, role: str, quantity: str, unit: str) -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status="measured")


RH_BINDING = _binding(RH, "indoor_sensor", "relative_humidity", "%")
SUN_BINDING = _binding(SUN, "exogenous_weather", "global_radiation", "W/m²")
HD_BINDING = _binding(HD, "indoor_sensor", "humidity_deficit", "g/m³")


def _hours(idx: pd.DatetimeIndex) -> np.ndarray:
    return idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0


def _humidity(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Daily cycle between about 60 and 90 plus noise; never 100."""
    h = _hours(idx)
    x = 75.0 + 13.0 * np.cos(2 * np.pi * (h - 3.0) / 24.0) + rng.normal(0.0, 0.4, h.size)
    return np.round(np.clip(x, 55.0, 95.0) / STEP) * STEP


def _deficit(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Humidity deficit between about 2 and 8 g/m³ plus noise; never 0."""
    h = _hours(idx)
    x = 5.0 + 3.0 * np.cos(2 * np.pi * (h - 15.0) / 24.0) + rng.normal(0.0, 0.1, h.size)
    return np.round(np.clip(x, 1.0, 10.0) / STEP) * STEP


def _sun(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """0.0 from 18:00 to 06:00 UTC, positive with a midday peak otherwise."""
    h = _hours(idx)
    day = (h > 6.0) & (h < 18.0)
    peak = 700.0 * np.sin(np.pi * (h - 6.0) / 12.0) + 30.0
    return np.where(day, np.maximum(peak + rng.normal(0.0, 5.0, h.size), 1.0), 0.0).round(1)


def _frame(start: pd.Timestamp, periods: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq="5min", tz="UTC")
    return pd.DataFrame({RH: _humidity(idx, rng), HD: _deficit(idx, rng), SUN: _sun(idx, rng)}, index=idx)


def _clean_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    full = _frame(T0, CLEAN_WEEKS * WEEK, seed=7)
    return {T0 + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(CLEAN_WEEKS)}


def _test_frame(days: int = 3) -> pd.DataFrame:
    """``days`` days from the day before TEST_DAY (so a trailing window always fits), another seed."""
    return _frame(TEST_DAY - pd.Timedelta(days=1), days * 288, seed=101)


def _span(start_h: float, hours: float):
    f0 = TEST_DAY + pd.Timedelta(hours=start_h)
    return f0, f0 + pd.Timedelta(hours=hours)


def _set(frame: pd.DataFrame, key: str, f0, f1, value: float) -> pd.DataFrame:
    out = frame.copy()
    out.loc[(out.index >= f0) & (out.index < f1), key] = value
    return out


def _hits(eps, f0, f1) -> List:
    far = pd.Timestamp.max.tz_localize("UTC")
    return [e for e in eps if e.onset < f1 and (e.end if e.end is not None else far) >= f0]


def _context(bindings: Sequence[ChannelBinding], setpoints=None, day_window=None) -> SiteContext:
    return SiteContext(day_window=day_window, season_map=None, setpoints=setpoints, bindings=tuple(bindings))


def _bound(bindings: Sequence[ChannelBinding], key: str) -> Bound:
    return next(e for e in DET.plan(bindings) if isinstance(e, Bound) and e.binding_key == key)


DAY = _span(8.0, 8.0)  # 08:00 to 16:00, the light column is positive
NIGHT = _span(20.0, 9.0)  # 20:00 to 05:00 the next day, dark
WEEKS = _clean_weeks()


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_default_tuple_lists_the_two_saturation_quantities():
    assert SITE_LIMIT_REST_WITHOUT_EXPLANATION == ("relative_humidity", "humidity_deficit")
    for quantity in SITE_LIMIT_REST_WITHOUT_EXPLANATION:
        assert quantity in SITE_SATURATION_REST_LEVELS


def test_rest_at_saturation_is_not_flagged_by_day_or_night_without_light_or_setpoint():
    bindings = [RH_BINDING]
    bound = _bound(bindings, RH)
    assert bound.context_channels == ()
    params = DET.calibrate(bound, WEEKS, context=_context(bindings))
    assert params["usable"] is True
    assert params["limit_rest"] == {"level": 100.0, "side": "upper", "always": True}
    plain = DET.calibrate(bound, WEEKS)
    assert "limit_rest" not in plain
    for span in (DAY, NIGHT):
        frame = _set(_test_frame(), RH, *span, 100.0)
        assert _hits(DET.detect(bound, frame, params), *span) == []
        # Not vacuous: the same frame with params calibrated without a context is flagged.
        assert len(_hits(DET.detect(bound, frame, plain), *span)) >= 1


def test_light_and_setpoint_parts_are_kept_beside_always():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    assert bound.context_channels == (SUN,)
    params = DET.calibrate(bound, WEEKS, context=_context(bindings))
    limit_rest = params["limit_rest"]
    assert limit_rest["always"] is True
    assert limit_rest["light"]["channel"] == SUN
    assert isinstance(limit_rest["light"]["dark_level"], float)
    frame = _set(_test_frame(), RH, *DAY, 100.0)
    assert (frame.loc[(frame.index >= DAY[0]) & (frame.index < DAY[1]), SUN] > 0.0).all()
    assert _hits(DET.detect(bound, frame, params), *DAY) == []

    band = {"humidity": {"day": [70.0, 100.0], "night": None}}
    window = {"start_hour": 6, "end_hour": 22}
    with_band = DET.calibrate(bound, WEEKS, context=_context(bindings, setpoints=band, day_window=window))
    assert with_band["limit_rest"]["always"] is True
    assert with_band["limit_rest"]["light"]["channel"] == SUN
    assert with_band["limit_rest"]["setpoint"] == {"day_reaches": True, "night_reaches": True, "day_window": window}


def test_humidity_deficit_rest_at_zero_is_not_flagged_in_daylight():
    bindings = [HD_BINDING]
    bound = _bound(bindings, HD)
    params = DET.calibrate(bound, WEEKS, context=_context(bindings))
    assert params["usable"] is True
    assert params["limit_rest"] == {"level": 0.0, "side": "lower", "always": True}
    frame = _set(_test_frame(), HD, *DAY, 0.0)
    assert _hits(DET.detect(bound, frame, params), *DAY) == []
    plain = DET.calibrate(bound, WEEKS)
    assert len(_hits(DET.detect(bound, frame, plain), *DAY)) >= 1


def test_freeze_away_from_the_limit_is_still_flagged():
    bindings = [RH_BINDING]
    bound = _bound(bindings, RH)
    params = DET.calibrate(bound, WEEKS, context=_context(bindings))
    assert params["limit_rest"]["always"] is True
    span = _span(8.0, 9.0)
    near = round((100.0 - 5.0 * params["dwell_width"]) / STEP) * STEP
    assert abs(near - 100.0) > params["dwell_width"]
    for value in (70.0, near):
        frame = _set(_test_frame(), RH, *span, value)
        assert len(_hits(DET.detect(bound, frame, params), *span)) >= 1, value


def test_unit_or_quantity_outside_the_table_gets_no_always_rule():
    for rh_binding in (
        _binding(RH, "indoor_sensor", "relative_humidity", ""),
        _binding(RH, "indoor_sensor", "air_temperature", "%"),
    ):
        bindings = [rh_binding]
        bound = _bound(bindings, RH)
        params = DET.calibrate(bound, WEEKS, context=_context(bindings))
        assert "limit_rest" not in params
        for span in (DAY, NIGHT):
            frame = _set(_test_frame(), RH, *span, 100.0)
            assert len(_hits(DET.detect(bound, frame, params), *span)) >= 1


def test_empty_tuple_restores_the_explained_rule(monkeypatch):
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {})  # pins ADR-061 D1 alone; D2 has its own file
    monkeypatch.setattr(stuck_tolerant, "SITE_LIMIT_REST_WITHOUT_EXPLANATION", ())
    rh_only = [RH_BINDING]
    bound = _bound(rh_only, RH)
    assert DET.calibrate(bound, WEEKS, context=_context(rh_only)) == DET.calibrate(bound, WEEKS)

    with_sun = [RH_BINDING, SUN_BINDING]
    bound = _bound(with_sun, RH)
    params = DET.calibrate(bound, WEEKS, context=_context(with_sun))
    assert "always" not in params["limit_rest"]
    assert params["limit_rest"]["light"]["channel"] == SUN
    day = _set(_test_frame(), RH, *DAY, 100.0)
    assert len(_hits(DET.detect(bound, day, params), *DAY)) >= 1
    night = _set(_test_frame(), RH, *NIGHT, 100.0)
    assert _hits(DET.detect(bound, night, params), *NIGHT) == []


def test_signature_changes_with_the_always_flag(monkeypatch):
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {})  # pins ADR-061 D1 alone; D2 has its own file
    rh_only = [RH_BINDING]
    bound = _bound(rh_only, RH)
    expected = site_context.context_signature({"limit_rest": {"level": 100.0, "side": "upper", "always": True}})
    assert expected is not None
    assert DET.context_signature(bound, _context(rh_only)) == expected
    assert DET.calibrate(bound, WEEKS, context=_context(rh_only))["site_context_signature"] == expected

    temp = [_binding(RH, "indoor_sensor", "air_temperature", "%")]
    temp_bound = _bound(temp, RH)
    assert DET.context_signature(temp_bound, _context(temp)) is None

    monkeypatch.setattr(stuck_tolerant, "SITE_LIMIT_REST_WITHOUT_EXPLANATION", ())
    assert DET.context_signature(bound, _context(rh_only)) is None
    assert "site_context_signature" not in DET.calibrate(bound, WEEKS, context=_context(rh_only))
    assert DET.context_signature(temp_bound, _context(temp)) is None


def test_always_params_and_evidence_are_json_values():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    params = DET.calibrate(bound, WEEKS, context=_context(bindings))
    assert params["limit_rest"]["always"] is True
    assert_json_value(params)
    span = _span(8.0, 9.0)
    eps = DET.detect(bound, _set(_test_frame(), RH, *span, 70.0), params)
    assert _hits(eps, *span)
    for ep in eps:
        assert_json_value(ep.evidence)
        assert set(ep.evidence) == EVIDENCE_KEYS
