"""The committed hour-input report is complete (RR-7). Reads the committed files; no tenant file."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from tests.research.injection.faults import FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.lstm.hour_input import HOUR_INPUT_DIM, SENSOR_DIM, training_settings
from tests.research.lstm.run_hour_input import MODELS, SEEDS, compare, render_markdown

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT_JSON = RESULTS / "lstm_hour_input.json"
REPORT_MD = RESULTS / "lstm_hour_input.md"
SPLIT_KEYS = ("events", "hits", "any_channel_hits", "clean_coincidence", "clean_any_channel_coincidence")
INPUT_DIMS = {"input4": SENSOR_DIM, "input6": HOUR_INPUT_DIM}


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT_JSON.read_text())


def _check_rr1_report(r: dict) -> None:
    for family, variants in FAMILIES.items():
        assert set(r["families"][family]) == set(variants), family
        for variant in variants:
            block = r["families"][family][variant]
            assert block["events_scheduled"] == 2 * (len(CLEAN_WEEKS_TEST) + len(CLEAN_WEEKS_CALIBRATION))
            for split in ("test", "calibration"):
                for k in SPLIT_KEYS:
                    assert isinstance(block[split][k], int), (family, variant, split, k)
                assert block[split]["hits"] == 0  # the LSTM alert has no sensor channel
            assert 0 < block["test"]["events"] <= 2 * len(CLEAN_WEEKS_TEST), (family, variant)
    for split in ("test", "calibration"):
        t = r["budget"][split]["total"]
        for k in ("median", "p90", "max", "sum"):
            assert isinstance(t[k], (int, float)), (split, k)


def test_hour_input_report_is_complete(report):
    assert report["meta"]["task"] == "RR-7"
    assert report["meta"]["selection"] == "all"
    assert report["meta"]["weeks"] == {"calibration": list(CLEAN_WEEKS_CALIBRATION), "test": list(CLEAN_WEEKS_TEST)}
    assert report["training_settings"] == training_settings()
    assert set(report["seeds"]) == {f"seed{s}" for s in SEEDS}
    assert "within this training loop only" in report["definitions"]["control"]
    assert "sensor channels only" in report["definitions"]["score"]

    for seed in SEEDS:
        s = report["seeds"][f"seed{seed}"]
        assert set(s["models"]) == set(MODELS)
        m4, m6 = s["models"]["input4"], s["models"]["input6"]
        for key, m in s["models"].items():
            assert m["input_dim"] == INPUT_DIMS[key]
            assert m["seed"] == seed
            assert m["training_settings"] == report["training_settings"]
            assert m["train_sequences"] == report["training_rows"]["train_sequences"] > 0
            assert isinstance(m["calibrated_threshold"], float) and math.isfinite(m["calibrated_threshold"])
            assert set(m["calibration_episodes_per_week"]) == {str(k) for k in CLEAN_WEEKS_CALIBRATION}
            d = m["day_night_test"]
            assert d["day_windows"] > 0 and d["night_windows"] > 0
            assert d["mean_difference"] == pytest.approx(d["day_mean"] - d["night_mean"])
            _check_rr1_report(m["report"])
            assert set(m["any_channel"]) == set(FAMILIES)
        # Paired: same rows and settings; only the input differs.
        assert m4["sensor_windows_sha256"] == m6["sensor_windows_sha256"]
        assert m4["state_sha256"] != m6["state_sha256"]
        for family, variants in FAMILIES.items():
            for variant in variants:
                for split in ("test", "calibration"):
                    p = s["paired"][family][variant][split]
                    b4 = m4["any_channel"][family][variant][split]
                    b6 = m6["any_channel"][family][variant][split]
                    assert p["events"] == b4["events"] == b6["events"]
                    assert p["hits_difference"] == b6["hits"] - b4["hits"]
                    assert p["clean_coincidence_difference"] == b6["clean_coincidence"] - b4["clean_coincidence"]

    # Self-compare is empty (the reproduction check reads these fields).
    assert compare(report, report) == []


def test_hour_input_markdown_matches_json(report):
    md = REPORT_MD.read_text()
    assert md == render_markdown(report)
    assert "within this training loop only" in md
    assert "not a significance claim" in md
    assert "four sensor channels only" in md
    for family in FAMILIES:
        assert f"### {family}" in md
    assert md.count("| seed0 | input4 |") == 2 and md.count("| seed2 | input6 |") == 2


def test_hour_input_report_holds_no_readings(report):
    text = REPORT_JSON.read_text() + REPORT_MD.read_text()
    assert "ranges" not in json.dumps(report["seeds"])
    # No timestamp of the tenant year (dates only appear as run metadata).
    stamps = re.findall(r"2026-\d\d-\d\dT\d\d:\d\d", text)
    assert all(s.startswith(report["meta"]["run_started_utc"][:16]) or
               s.startswith(report["meta"]["commit_date"][:16]) for s in stamps), stamps
