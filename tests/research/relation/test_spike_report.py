"""The committed spike report is complete and its verdict is the stop rule's (RR-4 acceptance 2, 3, 5).

Reads only committed files; never needs the tenant file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.research.injection.faults import FAMILIES
from tests.research.relation.run_spike import ABLATIONS, config_id, main_config_ids
from tests.research.relation.verdict import (
    NEW_FAMILIES,
    SELECTION_CHANNEL_SET,
    select_configuration,
    stop_rule,
)

RESULTS = Path(__file__).resolve().parents[1] / "results"
SPIKE_JSON = RESULTS / "relation_spike.json"
SPIKE_MD = RESULTS / "relation_spike.md"
BASELINE_JSON = RESULTS / "baseline_rules.json"

EXPECTED_EVENTS = {"test": 24, "calibration": 26}
SPLIT_KEYS = ("events", "hits", "any_channel_hits", "clean_coincidence", "recall", "clean_coincidence_rate",
              "recall_wilson95", "clean_coincidence_wilson95", "median_delay_minutes")


@pytest.fixture(scope="module")
def spike() -> dict:
    assert SPIKE_JSON.is_file(), f"missing {SPIKE_JSON}"
    return json.loads(SPIKE_JSON.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def baseline() -> dict:
    return json.loads(BASELINE_JSON.read_text(encoding="utf-8"))


def _check_report(cid: str, report: dict) -> None:
    assert set(report["families"]) == set(FAMILIES), cid
    for fam, variants in FAMILIES.items():
        assert set(report["families"][fam]) == set(variants), f"{cid} {fam}"
        for v in variants:
            for split, n in EXPECTED_EVENTS.items():
                block = report["families"][fam][v][split]
                assert all(k in block for k in SPLIT_KEYS), f"{cid} {fam}/{v} {split}"
                assert block["events"] == n, f"{cid} {fam}/{v} {split}"
                assert 0 <= block["hits"] <= n and 0 <= block["clean_coincidence"] <= n
    for split in ("test", "calibration"):
        total = report["budget"][split]["total"]
        assert total["weeks"] == {"test": 12, "calibration": 13}[split]
        assert total["median"] is not None and total["p90"] is not None


def test_spike_report_is_complete(spike):
    configs = spike["configurations"]
    for cid in main_config_ids():
        assert cid in configs, f"missing configuration {cid}"
        c = configs[cid]
        if c.get("report") is None:
            assert c.get("error"), f"{cid}: no report and no reason"
            continue
        assert c["k"] is not None
        _check_report(cid, c["report"])

    sel = spike["selected"]
    assert sel and sel["config_id"] in main_config_ids()
    assert configs[sel["config_id"]]["channel_set"] == SELECTION_CHANNEL_SET
    for a in ABLATIONS:
        cid = config_id(sel["family"], SELECTION_CHANNEL_SET, sel["window_minutes"], a)
        assert cid in configs, f"missing ablation {cid}"
        assert configs[cid]["ablation"] == a
        assert configs[cid]["include_related"] == (a == "optimistic")
        assert configs[cid]["include_target_lags"] == (a == "target_lags")
        if configs[cid].get("report") is not None:
            _check_report(cid, configs[cid]["report"])
    assert len(configs) == len(main_config_ids()) + len(ABLATIONS)

    table = spike["selection"]["table"]
    assert len(table) == 6 and {r["split"] for r in table} == {"calibration"}
    assert spike["selection"]["selected"] == sel["config_id"]
    for row in table:
        if row["eligible"]:
            assert set(row["per_family"]) == set(NEW_FAMILIES)

    verdict = spike["verdict"]
    assert verdict["result"] in ("pass", "fail")
    assert [c["condition"] for c in verdict["conditions"]] == ["budget", "beats_rules", "no_ablation"]
    assert all(c["line"] for c in verdict["conditions"])
    # the selected configuration carries the response figures and per-event detail
    chosen = configs[sel["config_id"]]
    assert set(chosen["response"]) == set(FAMILIES)
    assert len(chosen["events"]) == sum(2 * 25 for fam in FAMILIES.values() for _ in fam)


def test_committed_selection_matches_select_configuration(spike):
    selected, table = select_configuration(spike["configurations"])
    assert selected == spike["selected"]["config_id"]
    assert table == spike["selection"]["table"]


def test_committed_verdict_matches_stop_rule(spike, baseline):
    assert stop_rule(baseline, spike) == spike["verdict"]


def test_markdown_states_the_verdict_first(spike):
    text = SPIKE_MD.read_text(encoding="utf-8")
    sections = re.split(r"^## ", text, flags=re.M)
    first = sections[1]
    assert first.startswith("Verdict")
    assert f"Stop rule: {spike['verdict']['result'].upper()}" in first
    for fam in NEW_FAMILIES:
        assert f"| {fam} |" in text
    assert "rules: hits (recall, Wilson 95 %)" in text and "relation: hits (recall, Wilson 95 %)" in text


def test_committed_files_hold_no_tenant_row(spike):
    """No timestamp other than event onsets/ends and run times, no long float lists (readings)."""
    text = SPIKE_JSON.read_text(encoding="utf-8")
    stamps = set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[^\"]*", text))
    allowed = {spike["meta"]["run_started_utc"], spike["meta"]["commit_date"]}
    for e in spike["configurations"][spike["selected"]["config_id"]]["events"]:
        allowed.update({e["onset"], e["end"]})
    assert stamps <= allowed
    forbidden = re.compile(r'"(value|reading|readings|observed|predicted|residuals?)"\s*:')
    assert not forbidden.search(text)

    # No series of numbers: the longest numeric list allowed is the ridge penalty grid.
    longest_allowed = len(spike["settings"]["ridge_alphas"])

    def walk(node, path="$"):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            if node and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in node):
                assert len(node) <= longest_allowed, f"{path}: numeric list of {len(node)}"
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(spike)
