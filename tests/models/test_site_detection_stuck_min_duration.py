"""stuck_tolerant and a minimum duration per channel class (ADR-061 D2; task SN-4).

For a bound channel whose inventory quantity is a key of
``SITE_STUCK_MIN_DURATION_HOURS`` (humidity deficit only; relative humidity has
no row, ADR-061 section 11), calibration is unchanged but for ``params["min_duration_hours"]``,
and a flagged run is reported only once it has lasted that long from its
onset. Onset, end and evidence stay the run's own; ``detected`` moves to the
first flagged sample at which the run has lasted the minimum.

All data are synthetic, built here: 8 clean UTC weeks at a 5 minute cadence of
a humidity-like channel ``rh`` (daily cycle between about 60 and 90 plus noise,
never at 100), a humidity deficit ``hd`` (never 0), an indoor air temperature
``air`` and a heating pipe ``pipe``. The "empty table" state monkeypatches the
table to ``{}``, which gives the behaviour before ADR-061 D2.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import pytest

from src.config import SITE_STUCK_MIN_DURATION_HOURS, STUCK_TOLERANT_MIN_HOURS_GRID
from src.models.site_detection import Bound, ChannelBinding, assert_json_value, site_context
from src.models.site_detection import stuck_tolerant
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

RH, HD, AIR, PIPE = "rh", "hd", "air", "pipe"
WEEK = 2016  # 5-minute samples per week
CLEAN_WEEKS = 8
T0 = pd.Timestamp("2026-07-06", tz="UTC")  # a Monday; 8 weeks of July and August
TEST_DAY = pd.Timestamp("2026-07-20", tz="UTC")  # held-out July day (other noise seed)
SAMPLE = pd.Timedelta(minutes=5)
STEP = 0.1
MINIMUM = 4.0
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


RH_B = _binding(RH, "indoor_sensor", "relative_humidity", "%")
HD_B = _binding(HD, "indoor_sensor", "humidity_deficit", "g/m³")
AIR_B = _binding(AIR, "indoor_sensor", "air_temperature", "°C")
PIPE_B = _binding(PIPE, "heating_circuit", "pipe_temperature", "°C")
ALL = (RH_B, HD_B, AIR_B, PIPE_B)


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


def _air(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Indoor air between about 18 and 26 °C (warm at 14:00) plus noise."""
    h = _hours(idx)
    x = 22.0 + 4.0 * np.cos(2 * np.pi * (h - 14.0) / 24.0) + rng.normal(0.0, 0.15, h.size)
    return np.round(x / STEP) * STEP


def _pipe(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Heating pipe between about 35 and 55 °C (warm at 05:00) plus noise."""
    h = _hours(idx)
    x = 45.0 + 10.0 * np.cos(2 * np.pi * (h - 5.0) / 24.0) + rng.normal(0.0, 0.3, h.size)
    return np.round(x / STEP) * STEP


def _frame(start: pd.Timestamp, periods: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq="5min", tz="UTC")
    data = {RH: _humidity(idx, rng), HD: _deficit(idx, rng), AIR: _air(idx, rng), PIPE: _pipe(idx, rng)}
    return pd.DataFrame(data, index=idx)


_WEEKS: Dict[str, Dict[pd.Timestamp, pd.DataFrame]] = {}


def _clean_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    if not _WEEKS:
        full = _frame(T0, CLEAN_WEEKS * WEEK, seed=7)
        _WEEKS.update(
            {"weeks": {T0 + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(CLEAN_WEEKS)}}
        )
    return _WEEKS["weeks"]


def _test_frame() -> pd.DataFrame:
    """Three days from the day before TEST_DAY (so a trailing window always fits), another seed."""
    return _frame(TEST_DAY - pd.Timedelta(days=1), 3 * 288, seed=101)


def _span(start_h: float, hours: float) -> Tuple[pd.Timestamp, pd.Timestamp]:
    f0 = TEST_DAY + pd.Timedelta(hours=start_h)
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


def _context(bindings: Sequence[ChannelBinding]) -> SiteContext:
    return SiteContext(day_window=None, season_map=None, setpoints=None, bindings=tuple(bindings))


def _bound(bindings: Sequence[ChannelBinding], key: str) -> Bound:
    return next(e for e in DET.plan(bindings) if isinstance(e, Bound) and e.binding_key == key)


_PARAMS: Dict[Tuple[str, bool, bool], Dict[str, Any]] = {}


def _params(key: str, table: bool = True, context: bool = True) -> Dict[str, Any]:
    """Params of ``key`` over ALL, with the table as configured or emptied, with or without a context (cached)."""
    cache_key = (key, table, context)
    if cache_key not in _PARAMS:
        bound = _bound(ALL, key)
        ctx: Optional[SiteContext] = _context(ALL) if context else None
        with pytest.MonkeyPatch.context() as mp:
            if not table:
                mp.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {})
            _PARAMS[cache_key] = DET.calibrate(bound, _clean_weeks(), context=ctx)
    return _PARAMS[cache_key]


def _signature(key: str, table: bool = True) -> Optional[str]:
    with pytest.MonkeyPatch.context() as mp:
        if not table:
            mp.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {})
        return DET.context_signature(_bound(ALL, key), _context(ALL))


def _detect(key: str, frame: pd.DataFrame, params: Mapping[str, Any]):
    return DET.detect(_bound(ALL, key), frame, params)


def _without(params: Mapping[str, Any], *keys: str) -> Dict[str, Any]:
    return {k: v for k, v in params.items() if k not in keys}


SHORT = _span(10.0, 3.0)  # a 3 h freeze, 10:00 to 13:00 on TEST_DAY
LONG = _span(10.0, 8.0)  # an 8 h freeze, 10:00 to 18:00 on TEST_DAY


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_table_lists_humidity_deficit_alone_within_the_lookback():
    assert SITE_STUCK_MIN_DURATION_HOURS == {"humidity_deficit": 4.0}
    assert max(STUCK_TOLERANT_MIN_HOURS_GRID) == StuckTolerantDetector.lookback_hours
    for value in SITE_STUCK_MIN_DURATION_HOURS.values():
        assert 0.0 < value <= max(STUCK_TOLERANT_MIN_HOURS_GRID)


def test_calibration_is_unchanged_but_for_the_new_key():
    with_table = _params(HD)
    empty = _params(HD, table=False)
    assert with_table["usable"] is True
    assert "min_duration_hours" not in empty
    assert _without(with_table, "min_duration_hours", "site_context_signature") == _without(
        empty, "site_context_signature"
    )
    assert with_table["min_duration_hours"] == 4.0
    assert with_table["min_hours"] < 4.0


def test_freeze_shorter_than_the_minimum_is_not_reported():
    params = _params(HD)
    empty = _params(HD, table=False)
    assert params["min_hours"] < 4.0
    frame = _set(_test_frame(), HD, *SHORT, 5.0)
    assert _hits(_detect(HD, frame, params), *SHORT) == []
    # Not vacuous: the same frame with params calibrated under the empty table is flagged.
    assert len(_hits(_detect(HD, frame, empty), *SHORT)) >= 1


def test_freeze_longer_than_the_minimum_keeps_its_onset_and_end_and_is_detected_later():
    params = _params(HD)
    empty = _params(HD, table=False)
    assert params["min_hours"] < 4.0
    frame = _set(_test_frame(), HD, *LONG, 5.0)
    (ep,) = _hits(_detect(HD, frame, params), *LONG)
    (ep0,) = _hits(_detect(HD, frame, empty), *LONG)
    assert ep.onset == ep0.onset
    assert ep.end == ep0.end
    assert ep.ongoing == ep0.ongoing
    assert ep.evidence == ep0.evidence
    lag = ep.detected - ep.onset
    assert pd.Timedelta(hours=MINIMUM) <= lag < pd.Timedelta(hours=MINIMUM) + 2 * SAMPLE
    assert ep0.detected - ep0.onset == pd.Timedelta(hours=empty["min_hours"])


def test_ongoing_freeze_is_reported_only_once_it_has_lasted_the_minimum():
    params = _params(HD)
    assert params["min_hours"] < 4.0
    frame = _set(_test_frame(), HD, *LONG, 5.0)
    (full,) = _hits(_detect(HD, frame, params), *LONG)
    f0 = LONG[0]
    early = frame[frame.index <= f0 + pd.Timedelta(hours=3.0)]
    assert _hits(_detect(HD, early, params), *LONG) == []
    # Not vacuous: the same early frame is flagged with the params of the empty table.
    assert _hits(_detect(HD, early, _params(HD, table=False)), *LONG)
    later = frame[frame.index <= f0 + pd.Timedelta(hours=5.0)]
    (ep,) = _hits(_detect(HD, later, params), *LONG)
    assert ep.ongoing is True
    assert ep.end is None
    assert ep.onset == full.onset


def test_channel_class_without_a_row_is_unchanged():
    for key in (RH, AIR, PIPE):
        params = _params(key)
        assert "min_duration_hours" not in params
        assert _signature(key) == _signature(key, table=False)
    params = _params(AIR)
    assert params["usable"] is True
    assert params["min_hours"] < 3.0
    frame = _set(_test_frame(), AIR, *SHORT, 21.0)
    assert len(_hits(_detect(AIR, frame, params), *SHORT)) >= 1


def test_no_context_is_unchanged():
    params = _params(HD, context=False)
    assert params["usable"] is True
    assert "min_duration_hours" not in params
    assert "site_context_signature" not in params
    assert params["min_hours"] < 4.0
    frame = _set(_test_frame(), HD, *SHORT, 5.0)
    assert len(_hits(_detect(HD, frame, params), *SHORT)) >= 1


def test_relative_humidity_has_no_minimum():
    # ADR-061 section 11: the configured table has no relative_humidity row.
    params = _params(RH)
    assert params["usable"] is True
    assert "min_duration_hours" not in params
    assert params == _params(RH, table=False)
    assert _signature(RH) == site_context.context_signature(
        {"limit_rest": {"level": 100.0, "side": "upper", "always": True}}
    )
    frame = _set(_test_frame(), RH, *SHORT, 70.0)
    assert len(_hits(_detect(RH, frame, params), *SHORT)) >= 1
    # Control: the missing row is what makes the difference. Calibrated directly, not through the
    # _params cache, so the patched result is not kept for later tests.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {"relative_humidity": 4.0})
        patched = DET.calibrate(_bound(ALL, RH), _clean_weeks(), context=_context(ALL))
    assert patched["min_duration_hours"] == 4.0
    assert _hits(_detect(RH, frame, patched), *SHORT) == []


def test_signature_changes_only_for_listed_quantities():
    with_table = _signature(HD)
    empty = _signature(HD, table=False)
    assert with_table is not None and empty is not None
    assert with_table != empty
    limit_rest = {"level": 0.0, "side": "lower", "always": True}
    assert empty == site_context.context_signature({"limit_rest": limit_rest})
    assert with_table == site_context.context_signature({"limit_rest": limit_rest, "min_duration": {"hours": 4.0}})
    assert _params(HD)["site_context_signature"] == with_table


def test_min_duration_params_and_evidence_are_json_values():
    params = _params(HD)
    assert "min_duration_hours" in params
    assert_json_value(params)
    assert isinstance(params["min_duration_hours"], float) and math.isfinite(params["min_duration_hours"])
    frame = _set(_test_frame(), HD, *LONG, 5.0)
    eps = _hits(_detect(HD, frame, params), *LONG)
    assert eps
    for ep in eps:
        assert set(ep.evidence) == EVIDENCE_KEYS
        assert_json_value(ep.evidence)


def test_minimum_duration_is_keyed_by_quantity_whatever_the_unit(monkeypatch: pytest.MonkeyPatch):
    # The configured table has no relative_humidity row since ADR-061 section 11; patch one in.
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_MIN_DURATION_HOURS", {"relative_humidity": 4.0})
    # ADR-061 section 4: D2 reads the quantity alone; D1's limit rule needs the unit '%'.
    bindings = (_binding(RH, "indoor_sensor", "relative_humidity", ""), HD_B, AIR_B, PIPE_B)
    bound = _bound(bindings, RH)
    ctx = _context(bindings)
    params = DET.calibrate(bound, _clean_weeks(), context=ctx)
    assert params["min_duration_hours"] == 4.0
    assert "limit_rest" not in params
    assert DET.context_signature(bound, ctx) == site_context.context_signature({"min_duration": {"hours": 4.0}})
    # Control: the same channel with unit '%' does get the limit rule.
    assert _params(RH, table=False)["limit_rest"]["always"] is True
