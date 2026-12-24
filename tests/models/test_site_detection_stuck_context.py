"""stuck_tolerant with a site context (ADR-048 D5, section 9.2; tasks CTX-3, CTX-6).

A flat rest at saturation (relative humidity 100 %, humidity deficit 0) is
left alone when the light channel says it is dark for most of the rest, or
when the stored humidity band of the regime in force reaches 100. The season
map is not read: calibration is one pool over the clean weeks given (ADR-048
section 9.2, CTX-6). Without a context params and episodes are today's.

All data are synthetic, built here: 8 clean UTC weeks at a 5 minute cadence of
a humidity-like channel ``rh`` (daily cycle between about 60 and 90 plus noise,
never at 100) and a light channel ``sun`` (0.0 from 18:00 to 06:00 UTC,
positive with a midday peak otherwise).
"""

from __future__ import annotations

import inspect
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
import pytest

from src.config import DEFAULT_SEASON_MAP
from src.models.site_detection import Bound, ChannelBinding, assert_json_value
from src.models.site_detection import stuck_tolerant
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

RH, SUN, HD = "rh", "sun", "hd"
WEEK = 2016  # 5-minute samples per week
CLEAN_WEEKS = 8
T0 = pd.Timestamp("2026-07-06", tz="UTC")  # a Monday; 8 weeks of July and August
TEST_DAY = pd.Timestamp("2026-07-20", tz="UTC")  # held-out July day (other noise seed)
DECEMBER_DAY = pd.Timestamp("2026-12-14", tz="UTC")
STEP = 0.1
DET = StuckTolerantDetector()


@pytest.fixture(autouse=True)
def _explained_limit_rule(monkeypatch):
    """This file tests the explained path of ADR-048 D5 (dark, or a stored band that
    reaches 100), which a quantity outside SITE_LIMIT_REST_WITHOUT_EXPLANATION still
    takes; the tuple is emptied here so the path is reached (ADR-061 D1). The
    table of rest levels per season is emptied too, so the season map is not read here, as ADR-048
    section 9.2 keeps it for every quantity outside that table (ADR-090 D6); the
    minimum duration table is emptied too, so episodes are reported as by ADR-048 D5 (ADR-061 D2)."""
    monkeypatch.setattr(stuck_tolerant, "SITE_LIMIT_REST_WITHOUT_EXPLANATION", ())
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {})
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES", ())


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
    """Daily cycle between about 60 and 90 (low at 15:00, high at 03:00) plus noise; never 100."""
    h = _hours(idx)
    x = 75.0 + 13.0 * np.cos(2 * np.pi * (h - 3.0) / 24.0) + rng.normal(0.0, 0.4, h.size)
    return np.round(np.clip(x, 55.0, 95.0) / STEP) * STEP


def _deficit(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Humidity deficit between about 2 and 8 g/m³ (high in the afternoon) plus noise; never 0."""
    h = _hours(idx)
    x = 5.0 + 3.0 * np.cos(2 * np.pi * (h - 15.0) / 24.0) + rng.normal(0.0, 0.1, h.size)
    return np.round(np.clip(x, 1.0, 10.0) / STEP) * STEP


def _sun(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """0.0 from 18:00 to 06:00 UTC, positive with a midday peak otherwise."""
    h = _hours(idx)
    day = (h > 6.0) & (h < 18.0)
    peak = 700.0 * np.sin(np.pi * (h - 6.0) / 12.0) + 30.0
    return np.where(day, np.maximum(peak + rng.normal(0.0, 5.0, h.size), 1.0), 0.0).round(1)


def _frame(start: pd.Timestamp, periods: int, seed: int, sun: bool = True, hd: bool = False) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq="5min", tz="UTC")
    data = {RH: _humidity(idx, rng)}
    if hd:
        data[HD] = _deficit(idx, rng)
    if sun:
        data[SUN] = _sun(idx, rng)
    return pd.DataFrame(data, index=idx)


def _clean_weeks(sun: bool = True, hd: bool = False) -> Dict[pd.Timestamp, pd.DataFrame]:
    full = _frame(T0, CLEAN_WEEKS * WEEK, seed=7, sun=sun, hd=hd)
    return {T0 + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(CLEAN_WEEKS)}


def _test_frame(day: pd.Timestamp = TEST_DAY, sun: bool = True, hd: bool = False, days: int = 3) -> pd.DataFrame:
    """``days`` days from the day before ``day`` (so a trailing window always fits), another seed."""
    return _frame(day - pd.Timedelta(days=1), days * 288, seed=101, sun=sun, hd=hd)


def _span(day: pd.Timestamp, start_h: float, hours: float):
    f0 = day + pd.Timedelta(hours=start_h)
    return f0, f0 + pd.Timedelta(hours=hours)


def _set(frame: pd.DataFrame, key: str, f0, f1, value: float) -> pd.DataFrame:
    out = frame.copy()
    out.loc[(out.index >= f0) & (out.index < f1), key] = value
    return out


def _overlaps(ep, f0, f1) -> bool:
    end = ep.end if ep.end is not None else pd.Timestamp.max.tz_localize("UTC")
    return ep.onset < f1 and end >= f0


def _hits(eps, f0, f1) -> List:
    return [e for e in eps if _overlaps(e, f0, f1)]


def _context(
    bindings: Sequence[ChannelBinding],
    season_map=None,
    setpoints=None,
    day_window=None,
) -> SiteContext:
    return SiteContext(day_window=day_window, season_map=season_map, setpoints=setpoints, bindings=tuple(bindings))


def _bound(bindings: Sequence[ChannelBinding], key: str) -> Bound:
    return next(e for e in DET.plan(bindings) if isinstance(e, Bound) and e.binding_key == key)


# A night rest at saturation: 20:00 on TEST_DAY to 05:00 the next day.
NIGHT = _span(TEST_DAY, 20.0, 9.0)


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_no_context_is_todays_behaviour():
    bindings = [RH_BINDING]
    plan = DET.plan(bindings)
    assert plan == [Bound(RH, (RH,))]
    bound = plan[0]
    assert bound.context_channels == ()
    weeks = _clean_weeks(sun=False)
    params = DET.calibrate(bound, weeks)
    assert params == DET.calibrate(bound, weeks, context=None)
    assert params["usable"] is True
    for key in ("limit_rest", "seasonal", "site_context_signature", "pooled_usable"):
        assert key not in params
    frame = _set(_test_frame(sun=False), RH, *NIGHT, 100.0)
    assert len(_hits(DET.detect(bound, frame, params), *NIGHT)) >= 1
    assert list(inspect.signature(StuckTolerantDetector.detect).parameters) == ["self", "bound", "frame", "params"]


def test_plan_reads_the_light_channel_as_context_only():
    plan = DET.plan([RH_BINDING, SUN_BINDING])
    bounds = [e for e in plan if isinstance(e, Bound)]
    assert [b.binding_key for b in bounds] == [RH]
    (bound,) = bounds
    assert bound.channels == (RH,)
    assert bound.context_channels == (SUN,)
    assert all(SUN not in b.channels for b in bounds)


def test_night_rest_at_saturation_is_not_flagged_when_light_is_dark():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    weeks = _clean_weeks()
    params = DET.calibrate(bound, weeks, context=_context(bindings))
    assert params["usable"] is True
    light = params["limit_rest"]["light"]
    assert light["channel"] == SUN
    assert params["limit_rest"]["level"] == 100.0 and params["limit_rest"]["side"] == "upper"

    rest = _set(_test_frame(), RH, *NIGHT, 100.0)
    assert _hits(DET.detect(bound, rest, params), *NIGHT) == []
    # Not vacuous: the same frame without the explanation is flagged.
    plain = DET.calibrate(bound, weeks)
    assert "limit_rest" not in plain
    assert len(_hits(DET.detect(bound, rest, plain), *NIGHT)) >= 1
    # A freeze at a level that is not saturation, same hours, same params: flagged.
    frozen = _set(_test_frame(), RH, *NIGHT, 70.0)
    assert len(_hits(DET.detect(bound, frozen, params), *NIGHT)) >= 1


def test_day_rest_at_saturation_in_light_is_flagged():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    weeks = _clean_weeks()
    span = _span(TEST_DAY, 8.0, 8.0)
    frame = _set(_test_frame(), RH, *span, 100.0)
    assert (frame.loc[(frame.index >= span[0]) & (frame.index < span[1]), SUN] > 0.0).all()
    with_context = DET.calibrate(bound, weeks, context=_context(bindings))
    assert "light" in with_context["limit_rest"]
    assert len(_hits(DET.detect(bound, frame, with_context), *span)) >= 1
    assert len(_hits(DET.detect(bound, frame, DET.calibrate(bound, weeks)), *span)) >= 1


def test_long_rest_is_flagged_once_light_outweighs_dark():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    params = DET.calibrate(bound, _clean_weeks(), context=_context(bindings))
    span = _span(TEST_DAY, 20.0, 24.0)
    frame = _set(_test_frame(days=4), RH, *span, 100.0)
    eps = _hits(DET.detect(bound, frame, params), *span)
    assert len(eps) == 1
    (ep,) = eps
    second_day = TEST_DAY + pd.Timedelta(days=1)
    # 10 h of dark then light: the dark share of the rest first drops below
    # one half after 16:00 of the second day.
    assert ep.detected >= second_day + pd.Timedelta(hours=16)
    # Nothing starts in the night part of the rest (20:00 to 06:00).
    assert ep.onset >= second_day + pd.Timedelta(hours=6)


def test_humidity_deficit_rest_at_zero_is_explained_too():
    bindings = [HD_BINDING, SUN_BINDING]
    bound = _bound(bindings, HD)
    assert bound.context_channels == (SUN,)
    weeks = _clean_weeks(hd=True)
    params = DET.calibrate(bound, weeks, context=_context(bindings))
    assert params["usable"] is True
    assert params["limit_rest"]["level"] == 0.0 and params["limit_rest"]["side"] == "lower"
    frame = _set(_test_frame(hd=True), HD, *NIGHT, 0.0)
    assert _hits(DET.detect(bound, frame, params), *NIGHT) == []
    plain = DET.calibrate(bound, weeks)
    assert len(_hits(DET.detect(bound, frame, plain), *NIGHT)) >= 1


def test_unknown_unit_or_quantity_gets_no_limit_rule():
    weeks = _clean_weeks()
    frame = _set(_test_frame(), RH, *NIGHT, 100.0)
    for rh_binding in (
        _binding(RH, "indoor_sensor", "relative_humidity", ""),
        _binding(RH, "indoor_sensor", "", "%"),
    ):
        bindings = [rh_binding, SUN_BINDING]
        bound = _bound(bindings, RH)
        params = DET.calibrate(bound, weeks, context=_context(bindings))
        assert "limit_rest" not in params
        assert "site_context_signature" not in params
        assert params == DET.calibrate(bound, weeks)
        assert len(_hits(DET.detect(bound, frame, params), *NIGHT)) >= 1


def test_missing_light_column_at_detection_explains_nothing():
    bindings = [RH_BINDING, SUN_BINDING]
    bound = _bound(bindings, RH)
    params = DET.calibrate(bound, _clean_weeks(), context=_context(bindings))
    assert "light" in params["limit_rest"]
    rest = _set(_test_frame(), RH, *NIGHT, 100.0)
    no_column = rest.drop(columns=[SUN])
    assert len(_hits(DET.detect(bound, no_column, params), *NIGHT)) >= 1
    all_nan = rest.assign(**{SUN: np.nan})
    assert len(_hits(DET.detect(bound, all_nan, params), *NIGHT)) >= 1


def test_setpoint_band_that_reaches_saturation_explains_the_rest():
    bindings = [RH_BINDING]
    bound = _bound(bindings, RH)
    assert bound.context_channels == ()
    weeks = _clean_weeks(sun=False)
    window = {"start_hour": 6, "end_hour": 22}
    frame = _set(_test_frame(sun=False), RH, *NIGHT, 100.0)

    reaches = _context(bindings, setpoints={"humidity": {"day": [70.0, 100.0], "night": None}}, day_window=window)
    params = DET.calibrate(bound, weeks, context=reaches)
    assert params["limit_rest"]["setpoint"] == {"day_reaches": True, "night_reaches": True, "day_window": window}
    assert "light" not in params["limit_rest"]
    assert _hits(DET.detect(bound, frame, params), *NIGHT) == []

    # Not vacuous: a band that ends at 80 explains nothing, the same rest is flagged.
    short = _context(bindings, setpoints={"humidity": {"day": [60.0, 80.0], "night": None}}, day_window=window)
    params = DET.calibrate(bound, weeks, context=short)
    assert "limit_rest" not in params
    assert len(_hits(DET.detect(bound, frame, params), *NIGHT)) >= 1

    # A night band that is present but malformed does not reach saturation.
    malformed = _context(bindings, setpoints={"humidity": {"day": [70.0, 100.0], "night": [100.0]}}, day_window=window)
    params = DET.calibrate(bound, weeks, context=malformed)
    assert params["limit_rest"]["setpoint"]["day_reaches"] is True
    assert params["limit_rest"]["setpoint"]["night_reaches"] is False
    assert len(_hits(DET.detect(bound, frame, params), *NIGHT)) >= 1


def test_season_map_does_not_change_stuck_tolerant():
    """ADR-048 section 9.2: the season map is not read; params and episodes are the no-context ones."""
    bindings = [RH_BINDING]
    bound = _bound(bindings, RH)
    weeks = _clean_weeks(sun=False)
    plain = DET.calibrate(bound, weeks)
    params = DET.calibrate(bound, weeks, context=_context(bindings, season_map=DEFAULT_SEASON_MAP))
    assert plain["usable"] is True
    assert set(params) == set(plain)
    for key in plain:
        assert params[key] == plain[key], key
    assert params == plain
    for key in ("seasonal", "pooled_usable", "site_context_signature", "limit_rest"):
        assert key not in params

    freeze = _span(DECEMBER_DAY, 8.0, 9.0)
    december = _set(_test_frame(DECEMBER_DAY, sun=False), RH, *freeze, 70.0)
    eps = DET.detect(bound, december, params)
    hits = _hits(eps, *freeze)
    assert len(hits) >= 1
    for e in eps:
        assert e.shadow_only is False
        assert "season" not in e.evidence and "calibration" not in e.evidence
    assert eps == DET.detect(bound, december, plain)


def _noisy_weeks(start: pd.Timestamp, n: int, seed: int, sd: float) -> Dict[pd.Timestamp, pd.DataFrame]:
    """``n`` clean weeks of ``rh`` from ``start`` whose noise standard deviation is ``sd``."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n * WEEK, freq="5min", tz="UTC")
    h = _hours(idx)
    x = 75.0 + 13.0 * np.cos(2 * np.pi * (h - 3.0) / 24.0) + rng.normal(0.0, sd, h.size)
    full = pd.DataFrame({RH: np.round(np.clip(x, 55.0, 95.0) / STEP) * STEP}, index=idx)
    return {start + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(n)}


def test_calibration_is_one_pool_over_all_given_weeks():
    bindings = [RH_BINDING]
    bound = _bound(bindings, RH)
    july = _noisy_weeks(pd.Timestamp("2026-07-06", tz="UTC"), 4, seed=11, sd=0.4)
    december = _noisy_weeks(pd.Timestamp("2026-12-07", tz="UTC"), 4, seed=12, sd=1.6)  # a Monday; to 2027-01-03
    assert {k.month for k in july} == {7} and {k.month for k in december} == {12}
    assert {DEFAULT_SEASON_MAP[str(k.month)] for k in july} == {"summer"}
    assert {DEFAULT_SEASON_MAP[str(k.month)] for k in december} == {"winter"}
    weeks = {**july, **december}

    # Not vacuous: a calibration per block gives other values than one over both.
    july_only = DET.calibrate(bound, july)
    december_only = DET.calibrate(bound, december)
    assert july_only["noise_floor"] != december_only["noise_floor"]

    plain = DET.calibrate(bound, weeks)
    params = DET.calibrate(bound, weeks, context=_context(bindings, season_map=DEFAULT_SEASON_MAP))
    assert params == plain
    assert params["weeks"] == len(weeks) == 8
    assert params["noise_floor"] not in (july_only["noise_floor"], december_only["noise_floor"])
    assert "seasonal" not in params and "pooled_usable" not in params


def test_signature_follows_light_and_setpoint_not_the_season_map():
    no_light = [RH_BINDING]
    light = [RH_BINDING, SUN_BINDING]
    b_plain = _bound(no_light, RH)
    b_light = _bound(light, RH)
    band = {"humidity": {"day": [70.0, 100.0], "night": None}}
    assert DET.context_signature(b_plain, None) is None
    assert DET.context_signature(b_light, None) is None

    sigs: Dict[str, Optional[str]] = {
        "no_light": DET.context_signature(b_plain, _context(no_light)),
        "light": DET.context_signature(b_light, _context(light)),
        "setpoint": DET.context_signature(b_plain, _context(no_light, setpoints=band)),
        "light_setpoint": DET.context_signature(b_light, _context(light, setpoints=band)),
    }
    assert sigs["no_light"] is None
    present = [v for k, v in sigs.items() if k != "no_light"]
    assert all(isinstance(v, str) and v for v in present)
    assert len(set(present)) == len(present)

    # The season map is not part of the signature.
    assert DET.context_signature(b_light, _context(light, season_map=DEFAULT_SEASON_MAP)) == sigs["light"]
    assert DET.context_signature(b_plain, _context(no_light, season_map=DEFAULT_SEASON_MAP)) is None

    weeks = _clean_weeks()
    assert "site_context_signature" not in DET.calibrate(b_plain, weeks, context=_context(no_light))
    assert "site_context_signature" not in DET.calibrate(
        b_plain, weeks, context=_context(no_light, season_map=DEFAULT_SEASON_MAP)
    )
    assert DET.calibrate(b_light, weeks, context=_context(light))["site_context_signature"] == sigs["light"]
    with_season = DET.calibrate(b_light, weeks, context=_context(light, season_map=DEFAULT_SEASON_MAP))
    assert with_season["site_context_signature"] == sigs["light"]


def test_context_params_and_evidence_are_json_values():
    light = [RH_BINDING, SUN_BINDING]
    bound = _bound(light, RH)
    context = _context(
        light,
        season_map=DEFAULT_SEASON_MAP,
        setpoints={"humidity": {"day": [70.0, 100.0], "night": [60.0, 90.0]}},
        day_window={"start_hour": 6, "end_hour": 22},
    )
    params = DET.calibrate(bound, _clean_weeks(), context=context)
    assert_json_value(params)
    assert 'seasonal' not in params and 'pooled_usable' not in params
    assert params["limit_rest"]["setpoint"]["night_reaches"] is False
    freeze = _span(TEST_DAY, 8.0, 9.0)
    eps = DET.detect(bound, _set(_test_frame(), RH, *freeze, 70.0), params)
    assert _hits(eps, *freeze)
    for ep in eps:
        assert_json_value(ep.evidence)
