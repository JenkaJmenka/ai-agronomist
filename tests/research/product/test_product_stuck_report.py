"""The committed PR-12 report is complete (acceptance 2, 4, 5). Reads the committed files; no tenant file."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.research.injection.faults import FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.product import product_faults as pf
from tests.research.product import run_product_stuck as rps

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT_JSON = RESULTS / "product_stuck.json"
REPORT_MD = RESULTS / "product_stuck.md"
COUNT_KEYS = ("events", "hits", "clean_coincidence")
ALLOWED_PARAMS = {"usable", "min_hours", "tolerance_factor", "min_samples", "weeks", "reason", "dwell_values_count"}


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT_JSON.read_text())


@pytest.fixture(scope="module")
def baseline() -> dict:
    return json.loads(rps.BASELINE_JSON.read_text())


def _stuck_bindings(report: dict) -> list[dict]:
    return [b for b in report["bindings"] if b["detector_id"] == "stuck_tolerant"]


def _expected_channel_stuck(report: dict) -> set[str]:
    rows = [{"detector_id": b["detector_id"], "channels": b["channels"]} for b in _stuck_bindings(report)]
    return set(pf.channel_stuck_specs(pf.stuck_bound_channels(rows)))


def test_product_stuck_report_is_complete(report: dict, baseline: dict) -> None:
    assert report["meta"]["selection"] == "all"
    assert re.fullmatch(r"[0-9a-f]{40}", report["meta"]["commit"])
    assert report["meta"]["commit_date"]

    expected = {
        "temperature_stuck": set(FAMILIES["temperature_stuck"]),
        "humidity_stuck": set(FAMILIES["humidity_stuck"]),
        "channel_stuck": _expected_channel_stuck(report),
    }
    assert expected["channel_stuck"], "no channel_stuck variant: the inventory bound no other channel"
    assert {k: set(v) for k, v in report["families"].items()} == expected

    for family, variants in expected.items():
        for variant in variants:
            block = report["families"][family][variant]
            assert block["events_scheduled"] == 2 * (len(CLEAN_WEEKS_TEST) + len(CLEAN_WEEKS_CALIBRATION))
            for split, weeks in (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION)):
                s = block[split]
                for k in COUNT_KEYS:
                    assert isinstance(s[k], int), (family, variant, split, k)
                assert 0 < s["events"] <= 2 * len(weeks), (family, variant, split)
                assert 0 <= s["hits"] <= s["events"] and 0 <= s["clean_coincidence"] <= s["events"]
                for w in ("recall_wilson95", "clean_coincidence_wilson95"):
                    lo, hi = s[w]
                    assert 0.0 <= lo <= hi <= 1.0, (family, variant, split, w)
            assert isinstance(block["detected_on_test_weeks"], bool)
            if family in rps.RR1_FAMILIES:
                rules = baseline["families"][family][variant]
                for split in rps.SPLITS_SHOWN:
                    assert block["rules"][split] == {k: rules[split][k] for k in rps.RULES_KEYS}, (variant, split)
            else:
                assert block["rules"] is None
                assert block["channel"] not in pf.RR1_STUCK_CHANNELS

    for split, weeks in (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION)):
        b = report["budget"][split]
        assert b["weeks"] == len(weeks)
        assert {"median", "p90", "max", "sum"} <= set(b)

    bindings = _stuck_bindings(report)
    assert bindings
    for b in bindings:
        assert b["state"]
        assert set(b["params"]) <= ALLOWED_PARAMS, b["binding_key"]
        if b["params"].get("usable"):
            assert {"min_hours", "tolerance_factor", "dwell_values_count"} <= set(b["params"])
            assert b["clean_weeks_used"] == len(CLEAN_WEEKS_CALIBRATION)

    # Every variant is either found or not found, and the two lists agree with the blocks.
    j = report["jitter"]
    named = {(e["family"], e["variant"]) for e in j["found"] + j["not_found"]}
    assert named == {(f, v) for f, vs in expected.items() for v in vs}
    for e in j["not_found"]:
        assert report["families"][e["family"]][e["variant"]]["detected_on_test_weeks"] is False


def test_product_stuck_markdown_shows_every_variant_budget_and_misses(report: dict) -> None:
    md = REPORT_MD.read_text()
    assert report["meta"]["commit"] in md
    for family, variants in report["families"].items():
        assert f"## {family}" in md
        for variant in variants:
            row = next(line for line in md.splitlines() if line.startswith(f"| {variant} |"))
            assert row.count("|") >= 14, row  # recall, coincidence and rules columns all present
    b = report["budget"]["test"]
    assert f"Test weeks: median {rps._num(b['median'])}, p90 {rps._num(b['p90'])}, max {rps._num(b['max'])}" in md
    not_found = md.split("Not found")[1]
    for e in report["jitter"]["not_found"]:
        assert f"`{e['variant']}`" in not_found


def test_product_stuck_report_holds_no_reading_values(report: dict) -> None:
    """Acceptance 5: no params that are values (noise floor, tolerance, dwell values, quantiles)."""
    text = REPORT_JSON.read_text() + REPORT_MD.read_text()
    for key in ("noise_floor", "dwell_values\"", "\"tolerance\"", "clean_spread_quantiles",
                "diff_robust_std", "smallest_step", "frozen_level"):
        assert key not in text, key
    # No timestamps of the tenant file (only week numbers and run metadata dates).
    stamps = re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", REPORT_JSON.read_text())
    assert len(stamps) <= 2, stamps  # commit_date and run_started_utc
