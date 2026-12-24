"""ADR-101 sections 3.5.4, 8.4, 11.3, 11.5.4 and 11.5.5: the BEFORE snapshot of PhysicsValidator.

T-PV-2 and T-PV-3 remove the five rules of ``src/models/physics_validator.py``.
This module pins what they do today on eleven named 20-row windows built from
committed fixtures only (``build_corpus`` of the golden corpus, imported
read-only), at three layers:

* ``validator``  -- ``PhysicsValidator.validate(window, window_end)``;
* ``rules_only`` -- ``ComprehensiveInferencePipeline.run_rules`` called as the
  live tick calls it (``src/live/enrichment.py``: ``normalize_data`` with
  ``SENSOR_RANGES``, ``PIPELINE_PROFILE``, ``sequence_timestamp`` = window end,
  no climate context);
* ``api``        -- ``ComprehensiveInferencePipeline.run`` with the same input;
  the two ``hd_*`` cases, and only they, also send ``measured_hd``.

Every pipeline call gets its own fresh pipeline and scratch SQLite database.
The committed file ``tests/fixtures/physics_validator_snapshot.json`` is the
BEFORE snapshot; ``PHYSICS_SNAPSHOT_UPDATE=1`` rewrites it. Each later T-PV
task prints the per-case table with ``tests/parity/_physics_before_after.py``.

The ``situation`` and ``expect`` fields are copied word for word from the case
table of ADR-101 section 11.5.4. The labels are the architect's proposal; this
module does not choose them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.parity import _golden_corpus as gc
from tests.parity import _physics_before_after as before_after

SNAPSHOT = gc.FIXTURES / "physics_validator_snapshot.json"
UPDATE_ENV = "PHYSICS_SNAPSHOT_UPDATE"
GREENHOUSE = "default"
TENANT_PREFIX = "pv-snapshot-"

# --------------------------------------------------------------------------
# Window constants (physical units; columns temperature, humidity, co2, light)
# --------------------------------------------------------------------------

# diurnal_opposed_day: temperature up, humidity down.
OPPOSED_TEMP_RAMP_C = 2.0
OPPOSED_HUM_RAMP_PTS = -5.0
# co_rise_slow_day (ADR-101 section 11.5.5): +2 C and +15 points.
SLOW_TEMP_RAMP_C = 2.0
SLOW_HUM_RAMP_PTS = 15.0
# co_rise_fast_day: mean steps above rule 1's 0.5 C and 1.0 point.
FAST_TEMP_RAMP_C = 8.0
FAST_HUM_RAMP_PTS = 32.0
CO2_LOW_MEAN_PPM = 150.0
CO2_HIGH_MEAN_PPM = 2500.0
COLD_HOUSE_MIN_C = 3.0
# hd_mismatch_api: measured HD off by this many PSYCHROMETRIC_HD_TOLERANCE.
HD_MISMATCH_TOLERANCES = 3.0
# co_rise_slow_band_breach: the operator's saved humidity day band. The last
# row of the co_rise_slow_day window reads 72.87 %RH (measured), above 70.0;
# the tomato default humidity day band [60, 80] is not breached.
BAND_CHANNEL = "humidity"
BAND_DAY_LIMITS = (60.0, 70.0)
BAND_SETPOINTS: dict[str, Any] = {
    BAND_CHANNEL: {"day": [BAND_DAY_LIMITS[0], BAND_DAY_LIMITS[1]], "night": None}
}

# Copied word for word from the table of ADR-101 section 11.5.4.
LABELS: dict[str, tuple[str, str]] = {
    "diurnal_opposed_day": ("Normal day: temperature up, humidity down", "quiet"),
    "co_rise_slow_day": ("Misting, slow: T and RH rise together", "quiet"),
    "co_rise_fast_day": ("Misting, fast", "quiet"),
    "night_lamp": ("Lamp light at 02:00 UTC", "quiet"),
    "co2_low": ("CO2 window mean 150 ppm", "alarm"),
    "co2_high": ("CO2 window mean 2500 ppm", "alarm"),
    "cold_house": ("Air down to 3 °C", "alarm"),
    "hot_house": (
        "Air about 55 °C for the whole window (the golden `heat_excursion` window)",
        "alarm",
    ),
    "co_rise_slow_band_breach": (
        "Slow joint rise that breaches the operator's saved band",
        "alarm",
    ),
    "hd_mismatch_api": (
        "API caller sends a measured humidity deficit that disagrees with the computed one",
        "alarm",
    ),
    "hd_agree_api": (
        "The same with a deficit that agrees",
        "quiet",
    ),
}
CASE_IDS: tuple[str, ...] = tuple(LABELS)
LAYERS: tuple[str, ...] = ("validator", "rules_only", "api")


@dataclass(frozen=True)
class PhysicsCase:
    """One named window and how the pipeline calls of the case are made."""

    case_id: str
    window: np.ndarray
    window_end: datetime
    note: str
    api_climate_context: dict[str, float] | None = None
    setpoints: dict[str, Any] | None = None

    @property
    def tenant(self) -> str:
        return f"{TENANT_PREFIX}{self.case_id}"


def _ramped(base: np.ndarray, temp_ramp: float, hum_ramp: float) -> np.ndarray:
    out = base.copy()
    out[:, 0] += np.linspace(0.0, temp_ramp, gc.SEQ_LEN)
    out[:, 1] += np.linspace(0.0, hum_ramp, gc.SEQ_LEN)
    return out


def _shifted(base: np.ndarray, column: int, delta: float) -> np.ndarray:
    out = base.copy()
    out[:, column] += delta
    return out


def mean_step(window: np.ndarray, column: int) -> float:
    """Mean of the per-row differences of one column (rule 1 reads it)."""
    return float(np.mean(np.diff(window[:, column])))


def build_cases() -> list[PhysicsCase]:
    """The eleven windows of ADR-101 section 11.5.4, in table order."""
    from src.config import PSYCHROMETRIC_HD_TOLERANCE
    from src.models.psychrometric_validator import calculate_humidity_deficit

    corpus = {c.case_id: c for c in gc.build_corpus()}
    day = corpus["clean_day"]
    base, day_end = day.window_array, day.window_end

    opposed = _ramped(base, OPPOSED_TEMP_RAMP_C, OPPOSED_HUM_RAMP_PTS)
    slow = _ramped(base, SLOW_TEMP_RAMP_C, SLOW_HUM_RAMP_PTS)
    fast = _ramped(base, FAST_TEMP_RAMP_C, FAST_HUM_RAMP_PTS)
    co2_low = _shifted(base, 2, CO2_LOW_MEAN_PPM - float(np.mean(base[:, 2])))
    co2_high = _shifted(base, 2, CO2_HIGH_MEAN_PPM - float(np.mean(base[:, 2])))
    cold = _shifted(base, 0, COLD_HOUSE_MIN_C - float(np.min(base[:, 0])))
    night, heat = corpus["night_light"], corpus["heat_excursion"]

    # _run_physics_check compares the last row of the window with measured_hd.
    hd_agree = calculate_humidity_deficit(float(opposed[-1, 0]), float(opposed[-1, 1]))
    hd_mismatch = hd_agree + HD_MISMATCH_TOLERANCES * PSYCHROMETRIC_HD_TOLERANCE

    opposed_note = (
        f"clean_day + linspace(0, {OPPOSED_TEMP_RAMP_C}) C on temperature and "
        f"linspace(0, {OPPOSED_HUM_RAMP_PTS}) points on humidity"
    )
    slow_note = (
        f"clean_day + linspace(0, {SLOW_TEMP_RAMP_C}) C on temperature and "
        f"linspace(0, {SLOW_HUM_RAMP_PTS}) points on humidity (ADR-101 11.5.5)"
    )
    return [
        PhysicsCase("diurnal_opposed_day", opposed, day_end, opposed_note),
        PhysicsCase("co_rise_slow_day", slow, day_end, slow_note),
        PhysicsCase(
            "co_rise_fast_day", fast, day_end,
            f"clean_day + linspace(0, {FAST_TEMP_RAMP_C}) C on temperature and "
            f"linspace(0, {FAST_HUM_RAMP_PTS}) points on humidity",
        ),
        PhysicsCase("night_lamp", night.window_array, night.window_end, f"golden night_light: {night.note}"),
        PhysicsCase(
            "co2_low", co2_low, day_end,
            f"clean_day with co2 shifted to a window mean of {CO2_LOW_MEAN_PPM} ppm",
        ),
        PhysicsCase(
            "co2_high", co2_high, day_end,
            f"clean_day with co2 shifted to a window mean of {CO2_HIGH_MEAN_PPM} ppm",
        ),
        PhysicsCase(
            "cold_house", cold, day_end,
            f"clean_day with temperature shifted to a window minimum of {COLD_HOUSE_MIN_C} C",
        ),
        PhysicsCase("hot_house", heat.window_array, heat.window_end, f"golden heat_excursion: {heat.note}"),
        PhysicsCase(
            "co_rise_slow_band_breach", slow, day_end,
            f"window of co_rise_slow_day ({slow_note}); tenant {TENANT_PREFIX}co_rise_slow_band_breach "
            f"has the saved band {BAND_CHANNEL} day [{BAND_DAY_LIMITS[0]}, {BAND_DAY_LIMITS[1]}] %RH, "
            f"night none, seeded with set_overrides for every pipeline call of the case",
            setpoints=BAND_SETPOINTS,
        ),
        PhysicsCase(
            "hd_mismatch_api", opposed, day_end,
            f"window of diurnal_opposed_day; api gets measured_hd = calculate_humidity_deficit(last row) "
            f"+ {HD_MISMATCH_TOLERANCES} x PSYCHROMETRIC_HD_TOLERANCE ({PSYCHROMETRIC_HD_TOLERANCE}); "
            f"rules_only gets no climate context",
            api_climate_context={"measured_hd": hd_mismatch},
        ),
        PhysicsCase(
            "hd_agree_api", opposed, day_end,
            "window of diurnal_opposed_day; api gets measured_hd = calculate_humidity_deficit(last row); "
            "rules_only gets no climate context",
            api_climate_context={"measured_hd": hd_agree},
        ),
    ]


# --------------------------------------------------------------------------
# The three layers
# --------------------------------------------------------------------------


def validator_record(case: PhysicsCase) -> dict[str, Any]:
    from src.models.physics_validator import PhysicsValidator

    result = PhysicsValidator.validate(case.window, case.window_end)
    return {"suppressed": bool(result.suppressed), "confirmed": bool(result.confirmed), "reason": result.reason}


@contextlib.contextmanager
def _seeded_store(case: PhysicsCase) -> Iterator[None]:
    from src.models.operational_config_store import get_operational_config_store

    store = get_operational_config_store()
    store.reset(case.tenant, GREENHOUSE)
    if case.setpoints is not None:
        store.set_overrides(case.tenant, GREENHOUSE, {"setpoints": case.setpoints})
    try:
        yield
    finally:
        store.reset(case.tenant, GREENHOUSE)


async def _pipeline_call(case: PhysicsCase, db_path: Path, *, layer: str) -> dict[str, Any]:
    from src.api.services.comprehensive_pipeline import (
        PIPELINE_PROFILE,
        ComprehensiveInferencePipeline,
    )
    from src.api.services.detector_cache import get_cached_detector
    from src.db.models import Base
    from src.models.data_utils import SENSOR_RANGES, normalize_data

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    pipeline = ComprehensiveInferencePipeline(
        detector=get_cached_detector(str(gc.CHECKPOINT)), profile=PIPELINE_PROFILE,
    )
    normalized = normalize_data(case.window, SENSOR_RANGES)
    try:
        with patch("src.db.session.AsyncSessionLocal", factory):
            async with factory() as session:
                if layer == "rules_only":
                    return dict(await pipeline.run_rules(
                        customer_id=case.tenant,
                        sequence=normalized.tolist(),
                        db=session,
                        greenhouse_id=GREENHOUSE,
                        sequence_timestamp=case.window_end.isoformat(),
                    ))
                return dict(await pipeline.run(
                    customer_id=case.tenant,
                    sequence=normalized.tolist(),
                    db=session,
                    greenhouse_id=GREENHOUSE,
                    sequence_timestamp=case.window_end.isoformat(),
                    climate_context=case.api_climate_context,
                ))
    finally:
        await engine.dispose()


def pipeline_result(case: PhysicsCase, db_path: Path, *, layer: str) -> dict[str, Any]:
    """One pipeline call on a fresh pipeline and database, frozen wall clock, quiet logs."""
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with gc.frozen_clock(), _seeded_store(case):
            return asyncio.run(_pipeline_call(case, db_path, layer=layer))
    finally:
        logging.disable(previous)


def rules_only_record(result: dict[str, Any]) -> dict[str, Any]:
    fault = result.get("fault_type")
    return {
        "is_anomaly": bool(result["is_anomaly"]),
        "fault_type": None if fault is None else str(fault),
        "affected_sensors": [str(s) for s in result.get("affected_sensors") or []],
        "detectors": sorted(str(k) for k in (result.get("detector_scores") or {})),
        "physics_validation": result.get("physics_validation"),
        "root_cause": result.get("root_cause"),
        "reasoning": str(result.get("reasoning") or ""),
    }


def api_record(result: dict[str, Any]) -> dict[str, Any]:
    fault = result.get("fault_type")
    return {
        "is_anomaly": bool(result["is_anomaly"]),
        "fault_type": None if fault is None else str(fault),
        "physics_validation": result.get("physics_validation"),
        "root_cause": result.get("root_cause"),
    }


def build_snapshot(workdir: Path) -> dict[str, Any]:
    cases: dict[str, Any] = {}
    for case in build_cases():
        situation, expect = LABELS[case.case_id]
        cases[case.case_id] = {
            "situation": situation,
            "expect": expect,
            "note": case.note,
            "window_end": case.window_end.isoformat(),
            "api_climate_context": case.api_climate_context,
            "validator": validator_record(case),
            "rules_only": rules_only_record(
                pipeline_result(case, workdir / f"{case.case_id}-rules.db", layer="rules_only")
            ),
            "api": api_record(pipeline_result(case, workdir / f"{case.case_id}-api.db", layer="api")),
        }
    return {"adr": "ADR-101 11.5.4", "cases": cases}


def serialise(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return build_snapshot(tmp_path_factory.mktemp("physics_snapshot"))


@pytest.fixture(scope="module")
def cases_by_id() -> dict[str, PhysicsCase]:
    return {c.case_id: c for c in build_cases()}


# --------------------------------------------------------------------------
# Snapshot and rule tests
# --------------------------------------------------------------------------


def test_physics_snapshot_reproduced_exactly(snapshot: dict[str, Any]) -> None:
    """Today's three-layer records equal the committed BEFORE snapshot, byte for byte."""
    assert list(snapshot["cases"]) == list(CASE_IDS)
    for case_id, record in snapshot["cases"].items():
        assert all(isinstance(record[layer], dict) and record[layer] for layer in LAYERS), case_id
        assert (record["situation"], record["expect"]) == LABELS[case_id]
    text = serialise(snapshot)
    if os.environ.get(UPDATE_ENV, "").strip() == "1":
        SNAPSHOT.write_text(text, encoding="utf-8")
        pytest.skip(f"snapshot regenerated at {SNAPSHOT}; review the diff")
    assert SNAPSHOT.is_file(), f"missing {SNAPSHOT}; run with {UPDATE_ENV}=1"
    expected = SNAPSHOT.read_text(encoding="utf-8")
    if text != expected:
        committed = json.loads(expected)
        rows, _ = before_after.compare(committed, json.loads(text))
        diff = [r for r in rows if r.verdict != "same"]
        pytest.fail(
            "PhysicsValidator snapshot changed (committed -> today):\n"
            + before_after.render(diff or rows)
        )


# T-PV-2 (ADR-101 D1, 11.5.6): rules 3, 4 and 5 are gone; only rules 1 and 2
# name a reason, and nothing is suppressed.
_EXPECTED_VALIDATOR: dict[str, tuple[bool, bool, str]] = {
    "diurnal_opposed_day": (False, False, ""),
    "hd_mismatch_api": (False, False, ""),
    "hd_agree_api": (False, False, ""),
    "co_rise_slow_day": (False, False, ""),
    "co_rise_slow_band_breach": (False, False, ""),
    "co_rise_fast_day": (False, True, "psychrometric_impossibility"),
    "night_lamp": (False, True, "nocturnal_light"),
    "co2_low": (False, False, ""),
    "co2_high": (False, False, ""),
    "cold_house": (False, False, ""),
    "hot_house": (False, False, ""),
}

# The reason src/models/physical_limits.check_physical_limits gives each limit case.
_EXPECTED_LIMIT_REASON: dict[str, str] = {
    "co2_low": "co2_out_of_range",
    "co2_high": "co2_out_of_range",
    "cold_house": "temperature_out_of_range",
    "hot_house": "temperature_out_of_range",
}


def test_each_case_hits_the_rule_it_is_named_for(
    snapshot: dict[str, Any], cases_by_id: dict[str, PhysicsCase]
) -> None:
    """Validator layer per case: rules 1 and 2 still name their reason; the limit and slow cases are neutral."""
    assert set(_EXPECTED_VALIDATOR) == set(CASE_IDS)
    for case_id, (suppressed, confirmed, reason) in _EXPECTED_VALIDATOR.items():
        recorded = snapshot["cases"][case_id]["validator"]
        assert recorded == {"suppressed": suppressed, "confirmed": confirmed, "reason": reason}, (
            case_id, recorded,
        )
        # The live call, not only the recorded one.
        assert validator_record(cases_by_id[case_id]) == recorded, case_id

    # The limit cases are really outside PLAUSIBILITY_LIMITS (checked by physical_limits now).
    co2 = {k: float(np.mean(cases_by_id[k].window[:, 2])) for k in ("co2_low", "co2_high")}
    assert co2["co2_low"] < 200.0, co2
    assert co2["co2_high"] > 2000.0, co2
    assert float(np.min(cases_by_id["cold_house"].window[:, 0])) < 5.0
    assert float(np.max(cases_by_id["cold_house"].window[:, 0])) <= 45.0
    assert float(np.min(cases_by_id["hot_house"].window[:, 0])) > 45.0

    # The window facts co_rise_slow_day stands on (ADR-101 section 11.5.5).
    assert SLOW_TEMP_RAMP_C == 2.0 and SLOW_HUM_RAMP_PTS == 15.0
    slow = cases_by_id["co_rise_slow_day"].window
    temp_step, hum_step = mean_step(slow, 0), mean_step(slow, 1)
    assert 0.0 < temp_step < 0.5, temp_step
    assert 0.0 < hum_step < 1.0, hum_step
    assert float(np.max(slow[:, 1])) < 98.0
    assert float(np.max(slow[:, 0])) < 40.0
    np.testing.assert_array_equal(cases_by_id["co_rise_slow_band_breach"].window, slow)

    # co_rise_fast_day stays inside the temperature limit and the humidity scale while beating rule 1.
    fast = cases_by_id["co_rise_fast_day"].window
    assert mean_step(fast, 0) > 0.5 and mean_step(fast, 1) > 1.0
    assert float(np.max(fast[:, 0])) <= 45.0 and float(np.max(fast[:, 1])) <= 98.0


def test_band_breach_is_promoted_without_rule_5(
    snapshot: dict[str, Any], cases_by_id: dict[str, PhysicsCase], tmp_path: Path
) -> None:
    """Without rule 5 the window that breaches the saved band is promoted by the band, unpatched."""
    case = cases_by_id["co_rise_slow_band_breach"]
    assert case.setpoints == BAND_SETPOINTS
    assert float(case.window[-1, 1]) > BAND_DAY_LIMITS[1]

    recorded = snapshot["cases"]["co_rise_slow_band_breach"]["rules_only"]
    live = rules_only_record(pipeline_result(case, tmp_path / "banded.db", layer="rules_only"))
    assert live == recorded, (live, recorded)
    assert live["is_anomaly"] is True, live
    assert live["physics_validation"] == "", live
    assert live["detectors"] == [], live  # promoted by the band, not by a rule vote
    assert BAND_CHANNEL in live["affected_sensors"], live
    assert live["fault_type"] is not None, live

    # The band is what promotes: the same window without the saved band stays quiet.
    unbanded = PhysicsCase(case.case_id, case.window, case.window_end, case.note)
    plain = rules_only_record(pipeline_result(unbanded, tmp_path / "plain.db", layer="rules_only"))
    assert plain["is_anomaly"] is False, plain


LIMIT_CASES: tuple[str, ...] = ("co2_low", "co2_high", "cold_house", "hot_house")


def test_limit_cases_alert_without_rules_3_and_4(
    cases_by_id: dict[str, PhysicsCase], tmp_path: Path
) -> None:
    """The limits check alone gives the alarm rules 3 and 4 gave (ADR-101 section 11.5.6).

    Rules 3 and 4 are deleted (T-PV-2); nothing is patched. The real run_rules
    (as the live tick calls it) and run must reproduce the committed rules_only
    and api records of co2_low, co2_high, cold_house and hot_house (the golden
    heat_excursion window) field for field: anomalies with the reason of
    check_physical_limits and the committed fault type. On diurnal_opposed_day,
    a normal day, both layers also equal their committed records: the check
    adds no alarm.
    """
    committed = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["cases"]
    for case_id in (*LIMIT_CASES, "diurnal_opposed_day"):
        case = cases_by_id[case_id]
        rules = rules_only_record(
            pipeline_result(case, tmp_path / f"{case_id}-rules.db", layer="rules_only")
        )
        api = api_record(pipeline_result(case, tmp_path / f"{case_id}-api.db", layer="api"))
        assert rules == committed[case_id]["rules_only"], (case_id, rules)
        assert api == committed[case_id]["api"], (case_id, api)
        if case_id in LIMIT_CASES:
            reason = _EXPECTED_LIMIT_REASON[case_id]
            for layer, record in (("rules_only", rules), ("api", api)):
                assert record["is_anomaly"] is True, (case_id, layer, record)
                assert record["physics_validation"] == reason, (case_id, layer, record)
                assert record["fault_type"] is not None, (case_id, layer, record)
        else:
            assert rules["is_anomaly"] is False and api["is_anomaly"] is False, case_id


def test_measured_hd_cases_reach_the_overlay_today(snapshot: dict[str, Any]) -> None:
    """The validate_row overlay that T-PV-4b removes: mismatch alerts, agreement is recorded."""
    mismatch = snapshot["cases"]["hd_mismatch_api"]
    agree = snapshot["cases"]["hd_agree_api"]
    assert mismatch["api"]["is_anomaly"] is True, mismatch
    assert mismatch["api"]["fault_type"] == "humidity_fault", mismatch
    assert mismatch["api"]["physics_validation"] == "psychrometric_inconsistency", mismatch
    assert agree["api"]["physics_validation"] == "psychrometric_consistent", agree
    # The live tick sends no climate context: the overlay never reaches rules_only.
    for record in (mismatch, agree):
        assert record["rules_only"]["physics_validation"] == "", record
    assert mismatch["api_climate_context"]["measured_hd"] > agree["api_climate_context"]["measured_hd"]


_PIPELINE_LAYERS: tuple[str, ...] = ("rules_only", "api")
_OVERLAY_REASON: dict[str, str] = {
    "hd_mismatch_api": "psychrometric_inconsistency",
    "hd_agree_api": "psychrometric_consistent",
}
_VALIDATOR_ONLY_REASONS: tuple[str, ...] = (
    "psychrometric_impossibility",
    "nocturnal_light",
    "normal_diurnal_variation",
)


def test_only_the_limits_check_and_the_overlay_give_a_physics_reason(
    snapshot: dict[str, Any],
) -> None:
    """T-PV-3 (ADR-101 D1, 8.4 C3/C4): the pipeline no longer calls PhysicsValidator.

    In the rules_only and api layers a physics reason comes only from
    check_physical_limits (the four limit cases, which still alert) or, in
    the api layer of the two hd cases, from the measured-HD overlay. Every
    other case and layer carries no physics reason, and no reason of the
    validator's rules shows up anywhere in a pipeline layer.
    """
    for case_id in CASE_IDS:
        record = snapshot["cases"][case_id]
        for layer in _PIPELINE_LAYERS:
            result = record[layer]
            reason = result["physics_validation"]
            if case_id in _EXPECTED_LIMIT_REASON:
                assert reason == _EXPECTED_LIMIT_REASON[case_id], (case_id, layer, result)
                assert result["is_anomaly"] is True, (case_id, layer, result)
            elif layer == "api" and case_id in _OVERLAY_REASON:
                assert reason == _OVERLAY_REASON[case_id], (case_id, layer, result)
            else:
                assert reason in ("", None), (case_id, layer, result)
            text = json.dumps(result)
            for forbidden in _VALIDATOR_ONLY_REASONS:
                assert forbidden not in text, (case_id, layer, forbidden, result)


# --------------------------------------------------------------------------
# Before/after table tool
# --------------------------------------------------------------------------


def _pair_case(expect: str, alert_before: bool, alert_after: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    def layer(alert: bool) -> dict[str, Any]:
        return {"is_anomaly": alert, "fault_type": "spike_fault" if alert else None,
                "physics_validation": "", "root_cause": "x" if alert else "normal"}

    def case(alert: bool) -> dict[str, Any]:
        return {"situation": f"s-{expect}", "expect": expect,
                "validator": {"suppressed": False, "confirmed": False, "reason": ""},
                "rules_only": {**layer(alert), "detectors": []}, "api": layer(alert)}

    return case(alert_before), case(alert_after)


def test_before_after_flags_a_lost_alarm() -> None:
    b_alarm, a_alarm = _pair_case("alarm", True, False)
    b_quiet, a_quiet = _pair_case("quiet", True, True)
    before = {"cases": {"a": b_alarm, "q": b_quiet}}
    after = {"cases": {"a": {**a_alarm, "api": b_alarm["api"]}, "q": a_quiet}}
    rows, status = before_after.compare(before, after)
    assert status == 3
    verdicts = {(r.case, r.layer): r.verdict for r in rows}
    assert verdicts == {
        ("a", "validator"): "same", ("a", "rules_only"): "LOST", ("a", "api"): "same",
        ("q", "validator"): "same", ("q", "rules_only"): "same", ("q", "api"): "same",
    }
    assert before_after.render(rows).splitlines()[-1] == "lost: 1"

    # The same change on an expect-quiet case is quieted, and nothing is lost.
    b_q, a_q = _pair_case("quiet", True, False)
    rows, status = before_after.compare({"cases": {"q": b_q}}, {"cases": {"q": a_q}})
    assert status == 0
    assert [r.verdict for r in rows if r.layer != "validator"] == ["quieted", "quieted"]
    assert before_after.render(rows).splitlines()[-1] == "lost: 0"

    # gained and changed, and the validator layer never says LOST.
    b_g, a_g = _pair_case("alarm", False, True)
    a_g["rules_only"]["fault_type"] = None
    a_g["validator"] = {"suppressed": False, "confirmed": True, "reason": "x"}
    b_g["api"] = {**a_g["api"], "fault_type": "other"}
    rows, status = before_after.compare({"cases": {"g": b_g}}, {"cases": {"g": a_g}})
    assert status == 0
    assert [(r.layer, r.verdict) for r in rows] == [
        ("validator", "changed"), ("rules_only", "gained"), ("api", "changed"),
    ]

    # A validator layer present on one side only gives no validator row.
    no_validator = {k: v for k, v in a_g.items() if k != "validator"}
    rows, _ = before_after.compare({"cases": {"g": b_g}}, {"cases": {"g": no_validator}})
    assert [r.layer for r in rows] == ["rules_only", "api"]


def test_before_after_refuses_a_changed_label(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b, a = _pair_case("alarm", True, True)
    rows, status = before_after.compare({"cases": {"c": b}}, {"cases": {"c": {**a, "expect": "quiet"}}})
    assert (rows, status) == ([], 2)
    problems = before_after.label_problems({"cases": {"c": b}}, {"cases": {"c": {**a, "expect": "quiet"}}})
    assert problems and "c" in problems[0] and "expect" in problems[0]
    for after in (
        {"cases": {"c": {**a, "situation": "other"}}},
        {"cases": {"c": a, "extra": a}},
        {"cases": {"c": {k: v for k, v in a.items() if k != "api"}}},
    ):
        assert before_after.compare({"cases": {"c": b}}, after) == ([], 2), after
    assert before_after.compare({"cases": {"c": b}}, {"cases": {"c": a}})[1] == 0
    assert before_after.compare({}, {"cases": {"c": a}}) == ([], 2)
    assert before_after.compare({"cases": {"c": b}}, {"cases": {}}) == ([], 2)

    # By the command-line entry: exit 2 and a message that names the case.
    before_path, after_path = tmp_path / "before.json", tmp_path / "after.json"
    before_path.write_text(json.dumps({"cases": {"c": b}}), encoding="utf-8")
    after_path.write_text(json.dumps({"cases": {"c": {**a, "expect": "quiet"}}}), encoding="utf-8")
    assert before_after.main([str(before_path), str(after_path)]) == 2
    assert "refused: case c: expect changed" in capsys.readouterr().out
    assert before_after.main([str(before_path)]) == 2


def test_before_after_of_the_committed_snapshot_with_itself_is_all_same(
    capsys: pytest.CaptureFixture[str],
) -> None:
    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert list(document["cases"]) == sorted(CASE_IDS)
    rows, status = before_after.compare(document, document)
    assert status == 0
    assert len(rows) == len(CASE_IDS) * len(LAYERS)
    assert {(r.case, r.layer) for r in rows} == {(c, layer) for c in CASE_IDS for layer in LAYERS}
    assert all(r.verdict == "same" for r in rows), [r for r in rows if r.verdict != "same"]
    text = before_after.render(rows)
    assert text.splitlines()[-1] == "lost: 0"
    assert len(text.splitlines()) == 2 + len(rows) + 1
    assert before_after.main([str(SNAPSHOT), str(SNAPSHOT)]) == 0
    assert capsys.readouterr().out == text + "\n"
