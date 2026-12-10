"""The committed PR-13 report is complete (acceptance 2, 4, 5). Reads the committed files; no tenant file."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.research.injection.faults import FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.product import product_faults as pf
from tests.research.product import run_product_pairs as rpp

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT_JSON = RESULTS / "product_pairs.json"
REPORT_MD = RESULTS / "product_pairs.md"
SPLIT_WEEKS = (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION))
COUNT_KEYS = ("events", "hits", "clean_coincidence")


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads(REPORT_JSON.read_text())


@pytest.fixture(scope="module")
def baseline() -> dict:
    return json.loads(rpp.BASELINE_JSON.read_text())


def _expected_variants(report: dict) -> dict[str, set[str]]:
    out = {f: set(FAMILIES[f]) for f in rpp.RR1_FAMILIES}
    for fam in pf.PAIR_FAMILIES:
        info = report["pair_fault_channels"][fam]
        out[fam] = set(pf.pair_variant_names(fam)) if info["channel"] else set()
    return out


def test_product_pairs_report_is_complete(report: dict, baseline: dict) -> None:
    meta = report["meta"]
    assert meta["selection"] == "all"
    assert re.fullmatch(r"[0-9a-f]{40}", meta["commit"])
    assert meta["commit_date"]
    assert report["detector_ids"] == list(rpp.PAIR_DETECTOR_IDS)

    # Per detector id: state and reason at the site, (window, k) when calibrated.
    assert set(report["checks"]) == set(rpp.PAIR_DETECTOR_IDS)
    for did, c in report["checks"].items():
        assert isinstance(c["active"], bool) and c["status"] and c["reason"], did
        if c["active"]:
            assert c["window_minutes"] in (60.0, 180.0, 360.0) and c["k"] > 0, did
        else:
            assert c["window_minutes"] is None and c["k"] is None, did
        for b in c["bindings"]:
            assert set(b["params"]) <= set(rpp.CHECK_PARAMS), (did, b["params"])
    assert any(c["active"] for c in report["checks"].values()), "no pair check is active: nothing was measured"

    expected = _expected_variants(report)
    assert set(report["families"]) == set(rpp.ALL_FAMILIES)
    assert any(expected[f] for f in pf.PAIR_FAMILIES), "no pair-fault family has a channel at the site"
    for family, variants in expected.items():
        fam = report["families"][family]
        assert set(fam["variants"]) == variants, family
        if not variants:
            assert fam["reason"], family
            assert report["pair_fault_channels"][family]["reason"] == fam["reason"]
        for variant in variants:
            entry = fam["variants"][variant]
            assert entry["events_scheduled"] == 2 * (len(CLEAN_WEEKS_TEST) + len(CLEAN_WEEKS_CALIBRATION))
            assert isinstance(entry["clipped_samples"], int) and entry["clipped_samples"] >= 0
            assert set(entry["by_detector"]) == {*rpp.PAIR_DETECTOR_IDS, rpp.TOTAL}
            for did, block in entry["by_detector"].items():
                for split, weeks in SPLIT_WEEKS:
                    s = block[split]
                    for k in COUNT_KEYS:
                        assert isinstance(s[k], int), (family, variant, did, split, k)
                    assert 0 < s["events"] <= 2 * len(weeks), (family, variant, did, split)
                    assert 0 <= s["hits"] <= s["events"] and 0 <= s["clean_coincidence"] <= s["events"]
                    for rate, w in (("recall", "recall_wilson95"),
                                    ("clean_coincidence_rate", "clean_coincidence_wilson95")):
                        lo, hi = s[w]
                        # metrics.wilson_interval gives a lower bound of ~1e-17 for 0 hits (float rounding).
                        assert 0.0 <= lo <= s[rate] + 1e-12 and s[rate] <= hi <= 1.0, (family, variant, did, split, w)
                assert isinstance(entry["found_on_test_weeks"][did], bool)
            # The total is the union of the three checks' alerts.
            for split, _ in SPLIT_WEEKS:
                per = [entry["by_detector"][d][split]["hits"] for d in rpp.PAIR_DETECTOR_IDS]
                assert max(per) <= entry["by_detector"][rpp.TOTAL][split]["hits"] <= sum(per)
            rules = baseline["families"].get(family, {}).get(variant)
            if rules is None:
                assert entry["rules"] is None
            else:
                for split in rpp.SPLITS_SHOWN:
                    assert entry["rules"][split] == {k: rules[split][k] for k in rpp.RULES_KEYS}, (variant, split)
    for family in rpp.RR1_FAMILIES:
        for entry in report["families"][family]["variants"].values():
            assert entry["rules"] is not None, family

    # Budget per check on the test (and calibration) weeks.
    for split, weeks in SPLIT_WEEKS:
        b = report["budget"][split]
        assert set(b) == {*rpp.PAIR_DETECTOR_IDS, rpp.TOTAL}
        for did, v in b.items():
            assert v["weeks"] == len(weeks), (split, did)
            assert {"median", "p90", "max", "sum"} <= set(v)
        assert b[rpp.TOTAL]["sum"] == sum(b[d]["sum"] for d in rpp.PAIR_DETECTOR_IDS)
    assert report["repeated_frames_identical"] is True


def test_product_pairs_markdown_states_checks_and_recall_per_family(report: dict) -> None:
    md = REPORT_MD.read_text()
    assert report["meta"]["commit"] in md and report["meta"]["commit_date"] in md
    for did, c in report["checks"].items():
        row = next(line for line in md.splitlines() if line.startswith(f"| {did} | {'yes' if c['active'] else 'no'} |"))
        assert c["reason"] in row and c["status"] in row
        assert f"- **{did}**:" in md
    for family, fam in report["families"].items():
        assert f"## {family}" in md
        section = md.split(f"## {family}\n", 1)[1].split("\n## ", 1)[0]
        if not fam["variants"]:
            assert fam["reason"] in section
        for variant, entry in fam["variants"].items():
            for did in (*rpp.PAIR_DETECTOR_IDS, rpp.TOTAL):
                row = next(line for line in section.splitlines() if line.startswith(f"| {variant} | {did} |"))
                t = entry["by_detector"][did]["test"]
                assert f"{t['hits']}/{t['events']}" in row and f"{t['clean_coincidence']}/{t['events']}" in row
            assert any(line.startswith(f"| {variant} | rules (RR-2) |") for line in section.splitlines())
    assert "## Budget per check" in md


def test_product_pairs_report_holds_no_reading_values(report: dict) -> None:
    """Acceptance 5: settings, counts and rates only; no residual statistics, hour scale or timestamps."""
    text = REPORT_JSON.read_text() + REPORT_MD.read_text()
    for key in ("residual_robust_std", "hour_scale", "\"centre\"", "\"scale\"", "residual_mean", "clean_band",
                "noise_floor", "dwell_values\"", "\"tolerance\"", "metrics"):
        assert key not in text, key
    stamps = re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", REPORT_JSON.read_text())
    assert len(stamps) <= 2, stamps  # commit_date and run_started_utc
    for row in report["inventory"]:
        assert set(row) == {"channel_key", "role", "quantity", "status", "location"}
