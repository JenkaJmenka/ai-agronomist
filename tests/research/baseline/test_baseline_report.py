"""The committed baseline report is complete (RR-2 acceptance 2, 4). Reads only committed files."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.research.baseline.run_baseline import ADR016_C3, C3_EXPLANATIONS
from tests.research.injection.faults import A1_FAMILIES, FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT_JSON = RESULTS / "baseline_rules.json"
REPORT_MD = RESULTS / "baseline_rules.md"

SPLIT_KEYS = (
    "events", "hits", "any_channel_hits", "clean_coincidence", "clean_any_channel_coincidence",
    "recall", "clean_coincidence_rate", "recall_wilson95", "clean_coincidence_wilson95",
    "weakened_events", "median_delay_minutes",
)
# Two events per clean week: 12 test weeks, 13 calibration weeks.
EXPECTED_EVENTS = {"test": 24, "calibration": 26}


@pytest.fixture(scope="module")
def report() -> dict:
    assert REPORT_JSON.is_file(), f"missing {REPORT_JSON}"
    return json.loads(REPORT_JSON.read_text(encoding="utf-8"))


def _check_interval(interval, hits: int, n: int) -> None:
    # RR-1's wilson_interval leaves float residue (about 1e-17) at hits == 0.
    lo, hi = interval
    p = hits / n
    assert 0.0 <= lo <= p + 1e-12 and p - 1e-12 <= hi <= 1.0
    assert hi - lo > 0.01, "a 95 % interval on at most 26 events cannot be this narrow"


def test_baseline_report_is_complete(report) -> None:
    assert report["detector"] == "rules_upload"
    assert re.fullmatch(r"[0-9a-f]{40}", report["meta"]["commit"])
    assert report["meta"]["run_started_utc"]
    assert report["runs"] == 1 + sum(len(v) for v in FAMILIES.values())

    assert set(report["families"]) == set(FAMILIES)
    for family, variants in FAMILIES.items():
        assert set(report["families"][family]) == set(variants), family
        for variant in variants:
            block = report["families"][family][variant]
            for split, expected in EXPECTED_EVENTS.items():
                s = block[split]
                assert set(SPLIT_KEYS) <= set(s), (family, variant, split)
                assert s["events"] == expected, (family, variant, split)
                assert 0 <= s["hits"] <= s["any_channel_hits"] <= s["events"]
                assert 0 <= s["clean_coincidence"] <= s["clean_any_channel_coincidence"] <= s["events"]
                _check_interval(s["recall_wilson95"], s["hits"], s["events"])
                _check_interval(s["clean_coincidence_wilson95"], s["clean_coincidence"], s["events"])

    for split in ("test", "calibration"):
        budget = report["budget"][split]
        assert budget["total"]["weeks"] == EXPECTED_EVENTS[split] // 2
        for stats in (budget["total"], *budget["per_detector"].values()):
            assert {"median", "p90", "max"} <= set(stats)
            assert stats["median"] is not None and stats["p90"] is not None and stats["max"] is not None
        assert budget["per_detector"], "budget per detector is empty"


def test_report_holds_the_a1_day3_view(report) -> None:
    for family in A1_FAMILIES:
        d = report["families"][family]["default"]["day3"]
        assert d["events"] == len(CLEAN_WEEKS) == ADR016_C3[family]["events"]
        assert len(d["per_event"]) == d["events"]
        assert d["hits"] == sum(e["hit"] for e in d["per_event"])
        assert d["clean_coincidence"] == sum(e["clean_hit"] for e in d["per_event"])


def test_report_states_production_path_and_week_quality(report) -> None:
    assert report["production_path_check"]["identical"] is True
    weeks = [r["week"] for r in report["week_quality"]]
    assert weeks == list(CLEAN_WEEKS)


def test_markdown_shows_every_family_and_explains_every_c3_difference(report) -> None:
    md = REPORT_MD.read_text(encoding="utf-8")
    for family in FAMILIES:
        assert f"### {family}\n" in md
    assert "## Comparison with ADR-016 A.3 row C3" in md
    assert report["meta"]["commit"] in md
    assert "STALE" not in md
    assert "No explanation recorded" not in md
    for family in A1_FAMILIES:
        d = report["families"][family]["default"]["day3"]
        note = C3_EXPLANATIONS[family]
        assert (note["hits"], note["clean_coincidence"]) == (d["hits"], d["clean_coincidence"]), family
        assert note["text"] in md
