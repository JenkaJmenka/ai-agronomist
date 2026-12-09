"""The committed RR-8 report is complete, its selection and verdict are the rules' (RR-8 acceptance 3, 4, 6, 7, 11).

Reads only committed files; never needs the tenant file.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from tests.research.relation.response_diagnosis import CAUSES
from tests.research.relation.response_report import PHASES, SPLITS
from tests.research.relation.run_spike import ABLATIONS
from tests.research.relation.run_spike_v2 import DIAGNOSIS_CONFIGS, config_id_v2, main_config_ids_v2
from tests.research.relation.selection_v2 import INFORMATIONAL, family_reading, select_configuration_v2
from tests.research.relation.spike_v2_markdown import CLOSING_SENTENCE, NOT_USABLE_SHARE, response_usable
from tests.research.relation.test_spike_report import _check_report
from tests.research.relation.verdict import NEW_FAMILIES, SELECTION_CHANNEL_SET, stop_rule

RESULTS = Path(__file__).resolve().parents[1] / "results"
V2_JSON = RESULTS / "relation_spike_v2.json"
V2_MD = RESULTS / "relation_spike_v2.md"
BASELINE_JSON = RESULTS / "baseline_rules.json"
DIAGNOSIS_IDS = tuple(f"{f}:{s}:1h" for f, s, _ in DIAGNOSIS_CONFIGS)


@pytest.fixture(scope="module")
def v2() -> dict:
    assert V2_JSON.is_file(), f"missing {V2_JSON}"
    return json.loads(V2_JSON.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def md() -> str:
    assert V2_MD.is_file(), f"missing {V2_MD}"
    return V2_MD.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def baseline() -> dict:
    return json.loads(BASELINE_JSON.read_text(encoding="utf-8"))


def test_v2_report_is_complete(v2):
    configs = v2["configurations"]
    for cid in main_config_ids_v2():
        assert cid in configs, f"missing configuration {cid}"
        c = configs[cid]
        checks = c["calibration_checks"]
        for name in ("all_weeks", "forward"):
            assert {"median", "p90", "meets_budget", "episodes_per_week", "at_k"} <= set(checks[name]), (cid, name)
        assert len(checks["all_weeks"]["episodes_per_week"]) == 13 and len(checks["forward"]["episodes_per_week"]) == 6
        if c["k"] is None:
            assert not c["eligible"] and c.get("reason") and c.get("report") is None, cid
            continue
        assert c["eligible"] and checks["all_weeks"]["meets_budget"] and checks["forward"]["meets_budget"], cid
        _check_report(cid, c["report"])
        assert set(c["clean_budget_by_target"]) == set(SPLITS)

    table = v2["selection"]["table"]
    assert len(table) == 96 and {r["split"] for r in table} == {"calibration"}
    assert v2["selection"]["eligible"] + v2["selection"]["ineligible"] == 96
    sel = v2["selected"]
    if sel is not None:
        assert sel["config_id"] in main_config_ids_v2() and v2["selection"]["selected"] == sel["config_id"]
        extra = [config_id_v2(sel["family"], SELECTION_CHANNEL_SET, sel["window_minutes"], sel["share"],
                              sel["min_episode_minutes"], a) for a in ABLATIONS]
        extra.append(config_id_v2(sel["family"], "S-interim", sel["window_minutes"], sel["share"],
                                  sel["min_episode_minutes"]))
        for cid in extra:
            assert cid in configs, f"missing {cid}"
            assert configs[cid]["calibration_checks"]["forward"] is not None
            if configs[cid]["report"] is not None:
                _check_report(cid, configs[cid]["report"])
            else:
                assert configs[cid]["reason"]
        assert len(configs) == 96 + len(extra)

    reading = v2["family_reading"]
    assert set(reading) == set(NEW_FAMILIES)
    assert all(e[INFORMATIONAL] is True for e in reading.values())
    for e in reading.values():
        if e["config_id"] is not None:
            assert [c["condition"] for c in e["stop_rule_test_weeks"]["conditions"]] == [
                "budget", "beats_rules", "no_ablation"]

    resp = v2["response"]
    for name in DIAGNOSIS_IDS + (("selected",) if sel else ()):
        r = resp[name]
        targets = list(r["levels"]["before"])
        for phase in PHASES:
            for source in ("clean", "humidity_offset", "humidity_stuck"):
                for split in SPLITS:
                    for t in targets:
                        block = r["causes"][phase][source][split][t]
                        assert sum(block["causes"][c] for c in CAUSES) == block["undefined"]
                    assert "undefined_share" in r["undefined_share"][phase][source][split]
            for t in targets:
                assert r["clean_calibration_windows"][phase][t]["windows"] > 0
            for fam in ("humidity_stuck", "humidity_offset"):
                for split in SPLITS:
                    assert set(r["verdicts"][phase][fam][split]) == {"alert_window_verdicts", "hit_verdicts"}
    assert resp[DIAGNOSIS_IDS[0]]["k"] == 4.5  # RR-4's k

    verdict = v2["verdict"]
    assert verdict["result"] in ("pass", "fail")
    if sel is not None:
        assert [c["condition"] for c in verdict["conditions"]] == ["budget", "beats_rules", "no_ablation"]
    assert all(c["line"] for c in verdict["conditions"])


def test_v2_committed_selection_matches_rule(v2, baseline):
    selected, table = select_configuration_v2(v2["configurations"])
    assert selected == v2["selection"]["selected"]
    assert selected == (v2["selected"] or {}).get("config_id")
    assert table == v2["selection"]["table"]
    assert family_reading(v2["configurations"], baseline) == v2["family_reading"]


def test_v2_committed_verdict_matches_stop_rule(v2, baseline):
    assert stop_rule(baseline, v2) == v2["verdict"]
    assert v2["verdict"]["config_id"] == (v2["selected"] or {}).get("config_id")


def test_v2_markdown_states_the_verdict_first(v2, md):
    sections = re.split(r"^## ", md, flags=re.M)
    first = sections[1]
    assert first.startswith("Verdict")
    result = v2["verdict"]["result"]
    assert f"Stop rule: {result.upper()}" in first
    other = "PASS" if result == "fail" else "FAIL"
    assert f"Stop rule: {other}" not in md
    for c in v2["verdict"]["conditions"]:
        assert c["line"] in first
    assert (CLOSING_SENTENCE in first) == (result == "fail")


def test_v2_markdown_response_section_matches_json(v2, md):
    section = next(s for s in re.split(r"^## ", md, flags=re.M) if s.startswith("Response test"))
    assert "ADR-029 §9A.2 item 2" in section
    for name in DIAGNOSIS_IDS:
        assert f"Cause counts, `{name}`, before the fix" in section
        r = v2["response"][name]
        for source in ("clean", "humidity_offset", "humidity_stuck"):
            for split in SPLITS:
                for t, b in r["causes"]["before"][source][split].items():
                    row = (f"| {source} alert windows | {split} | {t} | {b['windows']} | {b['undefined']} | "
                           + " | ".join(str(b["causes"][c]) for c in CAUSES))
                    assert row in section, row
    for name, r in v2["response"].items():
        for phase in PHASES:
            for source, splits in r["undefined_share"][phase].items():
                for split in SPLITS:
                    s = splits[split]["undefined_share"]
                    if s is not None:
                        assert f"{100 * s:.1f} %" in section
    usable = response_usable(v2)
    for name, u in usable.items():
        if u["undefined_share"] is not None and u["undefined_share"] >= NOT_USABLE_SHARE:
            assert f"`{name}`: after the fix" in section and "**not usable on this site**" in section


def test_v2_markdown_selected_and_family_sections(v2, md):
    if v2["selected"] is None:
        return
    for fam in NEW_FAMILIES:
        assert f"- **{fam}**" in md
    heads = re.findall(r"^## (.+)$", md, flags=re.M)
    assert any(h.startswith("Per-family reading") and "informational, not the verdict" in h for h in heads)
    assert "| test | **total** |" in md and "| calibration | **total** |" in md


def test_v2_committed_files_hold_no_tenant_row(v2, md):
    """No timestamp other than the run's, no reading-like key, no long numeric list (a series of readings)."""
    text = V2_JSON.read_text(encoding="utf-8")
    allowed = {v2["meta"]["run_started_utc"], v2["meta"]["commit_date"]}
    assert set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[^\"]*", text)) <= allowed
    assert set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", md)) <= allowed
    forbidden = re.compile(r'"(value|reading|readings|observed|predicted|residuals?)"\s*:')
    assert not forbidden.search(text)
    longest_allowed = len(v2["settings"]["ridge_alphas"])

    def walk(node, path="$"):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            if node and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in node):
                assert len(node) <= longest_allowed, f"{path}: numeric list of {len(node)}"
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        elif isinstance(node, float):
            assert math.isfinite(node) or path.endswith("gain_z"), path

    walk(v2)
