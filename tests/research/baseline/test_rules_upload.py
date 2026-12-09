"""``RulesUploadDetector``: the real upload path as a harness detector. No tenant data.

Fixtures: ``tests/fixtures/native_dec_stuck_fault.csv`` (fixture A, four
humidity freezes that cross the stuck gate) and
``tests/fixtures/native_july_clearsky.csv`` (a clean July week).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from tests.api.test_fixture_a_stuck_contract import EXPECTED_ONSETS, FIXTURE_A
from tests.research.baseline import rules_upload
from tests.research.baseline.rules_upload import (
    RulesUploadDetector,
    alerts_from_response,
    rule_label,
)
from tests.research.injection.conftest import JULY_FIXTURE
from tests.research.injection.corpus import column_for, read_raw_csv, timestamps
from tests.research.injection.detector_api import Detector

SPIKE_ROW = 1000  # 2026-07-04 11:20 UTC, mid-week, daylight
SPIKE_AMOUNT = 6.0


@pytest.fixture(scope="module")
def july_frame() -> pd.DataFrame:
    return read_raw_csv(JULY_FIXTURE)


@pytest.fixture(scope="module")
def july_clean_alerts(july_frame):
    return RulesUploadDetector().alerts(july_frame)


def test_detector_satisfies_the_harness_protocol() -> None:
    assert isinstance(RulesUploadDetector(), Detector)


def test_adapter_reports_fixture_a_stuck_onsets() -> None:
    alerts = RulesUploadDetector().alerts(read_raw_csv(FIXTURE_A))
    stuck_humidity = sorted(
        a.timestamp for a in alerts if a.channel == "humidity" and "stuck_fault" in a.detector.split("+")
    )
    assert stuck_humidity == [pd.Timestamp(t) for t in EXPECTED_ONSETS]
    # No stuck alert on any other channel: the freezes are on humidity only.
    assert [a for a in alerts if "stuck_fault" in a.detector and a.channel != "humidity"] == []


def test_adapter_returns_non_stuck_rule_alerts(july_frame, july_clean_alerts) -> None:
    spike_ts = timestamps(july_frame).iloc[SPIKE_ROW]
    edited = july_frame.copy()
    col = column_for(edited, "temperature")
    edited.loc[SPIKE_ROW, col] = edited.loc[SPIKE_ROW, col] + SPIKE_AMOUNT

    alerts = RulesUploadDetector().alerts(edited)
    at_spike = {a.detector for a in alerts if a.channel == "temperature" and a.timestamp == spike_ts}

    # The clean week has no temperature alert at that sample, so the alert is the spike's.
    assert not [a for a in july_clean_alerts if a.channel == "temperature" and a.timestamp == spike_ts]
    assert at_spike, f"no temperature alert at the spike sample {spike_ts}"
    assert "stuck_fault" not in at_spike
    assert all(label for label in at_spike)


def _watch_temp_files(monkeypatch, tmp_path: Path) -> tuple[Path, list[Path]]:
    temp_dir = tmp_path / "system_tmp"
    temp_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_dir))
    written: list[Path] = []
    real_write = rules_upload.write_raw_csv

    def spy(frame, path):
        written.append(Path(path))
        assert Path(path).parent == temp_dir.resolve()
        return real_write(frame, path)

    monkeypatch.setattr(rules_upload, "write_raw_csv", spy)
    return temp_dir, written


def test_adapter_leaves_no_temp_file(monkeypatch, tmp_path, july_frame) -> None:
    temp_dir, written = _watch_temp_files(monkeypatch, tmp_path)
    detector = RulesUploadDetector()
    detector.alerts(july_frame)

    assert len(written) == 1, "the upload must go through exactly one temporary file"
    assert not written[0].exists()
    assert list(temp_dir.iterdir()) == []
    assert not written[0].is_relative_to(rules_upload.REPO_ROOT)
    assert detector.last_response is not None
    assert detector.last_response.sequences_processed > 0


def test_temp_file_is_deleted_when_the_upload_raises(monkeypatch, tmp_path, july_frame) -> None:
    temp_dir, written = _watch_temp_files(monkeypatch, tmp_path)

    async def boom(**_kwargs):
        raise RuntimeError("upload failed")

    monkeypatch.setattr(rules_upload, "run_cold_run_upload", boom)
    with pytest.raises(RuntimeError, match="upload failed"):
        RulesUploadDetector().alerts(july_frame)
    assert len(written) == 1
    assert list(temp_dir.iterdir()) == []


def test_temp_file_inside_the_repository_is_refused(monkeypatch, tmp_path) -> None:
    fake_repo = tmp_path / "repo"
    inside = fake_repo / "tmp"
    inside.mkdir(parents=True)
    monkeypatch.setattr(rules_upload, "REPO_ROOT", fake_repo.resolve())
    monkeypatch.setattr(tempfile, "tempdir", str(inside))
    with pytest.raises(RuntimeError, match="inside the repository"):
        rules_upload._temp_csv_path()
    assert list(inside.iterdir()) == []


def test_chunk_size_is_passed_to_the_upload(monkeypatch, july_frame) -> None:
    seen: dict = {}

    async def fake_upload(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(high_anomalies=[]), []

    monkeypatch.setattr(rules_upload, "run_cold_run_upload", fake_upload)
    RulesUploadDetector(chunk_size=288).alerts(july_frame)
    assert seen["chunk_size"] == 288
    assert seen.get("persist_db") is None
    seen.clear()
    RulesUploadDetector().alerts(july_frame)
    assert "chunk_size" not in seen  # run_cold_run_upload's own default


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("lstm", None),
        (None, None),
        ("statistical", "statistical"),
        ("lstm+statistical", "statistical"),
        ("stuck_fault", "stuck_fault"),
        ("noise+spike_mad", "noise+spike_mad"),
    ],
)
def test_rule_label(label, expected) -> None:
    assert rule_label(label) == expected


def test_alerts_from_response_keeps_rule_rows_only() -> None:
    def hit(detector, column, ts):
        return SimpleNamespace(detector=detector, column=column, timestamp=ts)

    response = SimpleNamespace(high_anomalies=[
        hit("lstm", None, "2026-07-01T00:00:00+00:00"),
        hit("lstm+statistical", "humidity", "2026-07-01T00:05:00+00:00"),
        hit("stuck_fault", "temperature", "2026-07-01T00:10:00"),
        hit("statistical", None, "2026-07-01T00:15:00+00:00"),
    ])
    alerts = alerts_from_response(response)
    assert [(a.detector, a.channel, a.timestamp.isoformat()) for a in alerts] == [
        ("statistical", "humidity", "2026-07-01T00:05:00+00:00"),
        ("stuck_fault", "temperature", "2026-07-01T00:10:00+00:00"),
    ]
