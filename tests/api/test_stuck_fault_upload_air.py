"""Stuck rows stay out of a NON-EMPTY statistical summary at the product allow-list (T-ST-3).

tests/api/test_stuck_fault_upload.py::TestStuckRowsNeverReachStatisticalSummary
pins the stuck/statistical split on fixture A, whose statistical rows are all
on pipe, deficit and canopy columns, so it runs on the path before ADR-101
section 11.7.9. This file asserts the same split at the product default
(rolling z alerts on ``temperature`` and ``humidity`` only) on an upload with a
stuck humidity run and a statistical temperature hit: the collision rows of
tests/api/test_collision_coverage.py (``_build_collision_csv``, imported, not
edited). Only stateless helpers are imported; no pin and no cache reach it.
"""

from __future__ import annotations

from pathlib import Path

from src import config
from tests.api.test_collision_coverage import _build_collision_csv, _onset_timestamp
from tests.api.test_stuck_fault_upload import _run_fixture_through_upload

AIR_COLUMNS = ("temperature", "humidity")
STUCK_CHANNEL = "humidity"


def _is_stuck(row: dict) -> bool:
    return "stuck_fault" in str(row.get("detector") or "").split("+")


def test_stuck_rows_stay_out_of_a_non_empty_statistical_summary(tmp_path: Path) -> None:
    assert config.ROLLING_Z_ALERT_COLUMNS == AIR_COLUMNS
    csv_path = tmp_path / "stuck_humidity_and_temperature_hit.csv"
    csv_path.write_text(_build_collision_csv(), encoding="utf-8")

    response, _ = _run_fixture_through_upload(csv_path)
    results = response.model_dump(mode="json")

    stuck = [r for r in results["high_anomalies"] if _is_stuck(r)]
    assert stuck, "the upload gave no stuck row -- the split below would be vacuous"
    assert {r["column"] for r in stuck} == {STUCK_CHANNEL}
    assert min(r["timestamp"] for r in stuck) == _onset_timestamp()

    stat_rows = list((results.get("statistical_summary") or {}).get("anomalies") or [])
    assert stat_rows, "Statistical list is empty -- pin would be vacuous"
    assert {r["column"] for r in stat_rows} <= set(AIR_COLUMNS), stat_rows
    # No stuck row, and no row of the stuck run (humidity from the onset on).
    assert [r for r in stat_rows if _is_stuck(r)] == []
    assert [
        r for r in stat_rows
        if r["column"] == STUCK_CHANNEL and r["timestamp"] >= _onset_timestamp()
    ] == []
    # Every statistical row carries the z score the score formula needs.
    unusable = [r for r in stat_rows if not isinstance(r.get("z_score"), float)]
    assert unusable == [], unusable[:3]
