"""Stop rule and selection on made-up reports (RR-4 acceptance 1). No tenant data, nothing skipped."""

from __future__ import annotations

import copy

import pytest

from tests.research.injection.faults import FAMILIES
from tests.research.injection.metrics import wilson_interval
from tests.research.relation.verdict import (
    FAIL,
    NEW_FAMILIES,
    PASS,
    jitter_variants,
    select_configuration,
    stop_rule,
    stop_rule_variants,
)

EVENTS = {"test": 24, "calibration": 26}


def _block(events: int, hits: int, clean: int) -> dict:
    return {
        "events": events,
        "hits": hits,
        "any_channel_hits": hits,
        "clean_coincidence": clean,
        "clean_any_channel_coincidence": clean,
        "recall": hits / events,
        "clean_coincidence_rate": clean / events,
        "recall_wilson95": list(wilson_interval(hits, events)),
        "clean_coincidence_wilson95": list(wilson_interval(clean, events)),
        "weakened_events": 0,
        "median_delay_minutes": None,
    }


def _budget(median: float, p90: float) -> dict:
    return {"total": {"weeks": 12, "median": median, "p90": p90, "max": int(p90), "sum": 0, "per_week": {}},
            "per_detector": {}}


def make_report(test=(0, 0), calibration=(0, 0), *, test_budget=(0.0, 1.0), calibration_budget=(0.0, 1.0),
                families=None) -> dict:
    """Every family variant with the same (hits, clean coincidence) per split; ``families`` overrides per family."""
    families = families or {}
    out = {}
    for fam, variants in FAMILIES.items():
        out[fam] = {}
        for v in variants:
            t = families.get(fam, {}).get("test", test)
            c = families.get(fam, {}).get("calibration", calibration)
            out[fam][v] = {
                "test": _block(EVENTS["test"], *t),
                "calibration": _block(EVENTS["calibration"], *c),
            }
    return {"detector": "made_up", "families": out,
            "budget": {"test": _budget(*test_budget), "calibration": _budget(*calibration_budget)}}


def spike(report: dict, *, config_id="ridge:S-roles:3h", extra: dict | None = None) -> dict:
    family, channel_set, label = config_id.split(":")[:3]
    configs = {
        config_id: {"family": family, "channel_set": channel_set, "window_minutes": {"1h": 60, "3h": 180,
                    "6h": 360}[label], "ablation": None, "include_related": False,
                    "include_target_lags": False, "k": 3.0, "report": report},
    }
    configs.update(extra or {})
    return {"configurations": configs, "selected": {"config_id": config_id}}


def ablation(report: dict, kind: str) -> dict:
    return {"family": "ridge", "channel_set": "S-roles", "window_minutes": 180, "ablation": kind,
            "include_related": kind == "optimistic", "include_target_lags": kind == "target_lags",
            "k": 3.0, "report": report}


RULES_WEAK = make_report(test=(1, 0), calibration=(1, 0))
GOOD = make_report(test=(22, 0), calibration=(24, 0), test_budget=(1.0, 3.0))
BAD = make_report(test=(2, 0), calibration=(2, 0), test_budget=(1.0, 3.0))


def _cond(verdict: dict, name: str) -> dict:
    return next(c for c in verdict["conditions"] if c["condition"] == name)


def test_stop_rule_passes_with_separated_intervals_inside_budget():
    v = stop_rule(RULES_WEAK, spike(GOOD))
    assert v["result"] == PASS
    assert [c["condition"] for c in v["conditions"]] == ["budget", "beats_rules", "no_ablation"]
    assert all(c["passed"] for c in v["conditions"])
    assert all(isinstance(c["line"], str) and c["line"] for c in v["conditions"])
    # median exactly 1 and p90 exactly 3 are inside the budget
    assert _cond(v, "budget")["median"] == 1.0 and _cond(v, "budget")["p90"] == 3.0


def test_stop_rule_fails_when_recall_equals_coincidence():
    # 20 hits of 24 per variant on faults, and 20 of 24 in the same windows of the clean run.
    rel = make_report(test=(20, 20), calibration=(20, 20), test_budget=(1.0, 3.0))
    v = stop_rule(RULES_WEAK, spike(rel))
    assert v["result"] == FAIL
    beats = _cond(v, "beats_rules")
    assert not beats["passed"]
    # It is far above the rules (1 of 24) and still fails: equal to its own coincidence.
    assert all(row["above_rules"] for row in beats["families"])
    assert all(not row["above_own_coincidence"] for row in beats["families"])
    assert _cond(v, "budget")["passed"]


def test_stop_rule_fails_over_budget():
    rel = make_report(test=(22, 0), calibration=(24, 0), test_budget=(2.0, 3.0))
    v = stop_rule(RULES_WEAK, spike(rel))
    assert v["result"] == FAIL
    assert not _cond(v, "budget")["passed"]
    assert _cond(v, "beats_rules")["passed"]
    # p90 above 3 alone also fails
    rel_p90 = make_report(test=(22, 0), calibration=(24, 0), test_budget=(1.0, 3.5))
    assert stop_rule(RULES_WEAK, spike(rel_p90))["result"] == FAIL


def test_stop_rule_fails_when_intervals_overlap_the_rules():
    # 10 vs 8 of 24 per variant: the intervals overlap even pooled over six variants (60 vs 48 of 144).
    rules = make_report(test=(8, 0), calibration=(8, 0))
    rel = make_report(test=(10, 0), calibration=(10, 0), test_budget=(1.0, 3.0))
    v = stop_rule(rules, spike(rel))
    assert v["result"] == FAIL
    beats = _cond(v, "beats_rules")
    assert not beats["passed"]
    for row in beats["families"]:
        assert row["relation_recall_wilson95"][0] <= row["rules_recall_wilson95"][1]
        assert not row["above_rules"]


def test_stop_rule_needs_only_one_family():
    families = {f: {"test": (2, 0)} for f in NEW_FAMILIES}
    families["humidity_offset"] = {"test": (22, 0)}
    rel = make_report(test_budget=(0.0, 2.0), families=families)
    v = stop_rule(RULES_WEAK, spike(rel))
    assert v["result"] == PASS
    assert [r["family"] for r in _cond(v, "beats_rules")["families"] if r["passed"]] == ["humidity_offset"]


def test_stop_rule_reads_test_weeks_only():
    # Passes on calibration weeks (high recall, inside budget), fails on test weeks.
    rel = make_report(test=(2, 0), calibration=(25, 0), test_budget=(2.0, 5.0), calibration_budget=(0.0, 1.0))
    assert stop_rule(RULES_WEAK, spike(rel))["result"] == FAIL
    # And the mirror: fails on calibration weeks, passes on test weeks.
    rel = make_report(test=(22, 0), calibration=(0, 0), test_budget=(1.0, 3.0), calibration_budget=(4.0, 9.0))
    assert stop_rule(RULES_WEAK, spike(rel))["result"] == PASS
    # The rules' calibration figures are not read either.
    rules = make_report(test=(1, 0), calibration=(26, 0))
    assert stop_rule(rules, spike(GOOD))["result"] == PASS


def test_stop_rule_ignores_ablation_runs():
    extra = {
        "ridge:S-roles:3h:optimistic": ablation(GOOD, "optimistic"),
        "ridge:S-roles:3h:target_lags": ablation(GOOD, "target_lags"),
    }
    # Ablations that would pass do not rescue a failing configuration.
    v = stop_rule(RULES_WEAK, spike(BAD, extra=extra))
    assert v["result"] == FAIL and v["config_id"] == "ridge:S-roles:3h"
    # Ablations that would fail do not sink a passing configuration.
    extra_bad = {k: ablation(BAD, c["ablation"]) for k, c in extra.items()}
    assert stop_rule(RULES_WEAK, spike(GOOD, extra=extra_bad))["result"] == PASS
    # A verdict resting on an ablation run fails the no-ablation condition.
    doc = spike(GOOD, extra=extra)
    doc["selected"] = {"config_id": "ridge:S-roles:3h:optimistic"}
    v = stop_rule(RULES_WEAK, doc)
    assert v["result"] == FAIL and not _cond(v, "no_ablation")["passed"]


def test_stop_rule_pools_only_jittered_humidity_stuck():
    assert set(jitter_variants()) == {v for v in FAMILIES["humidity_stuck"] if not v.endswith("sigma_0")}
    assert stop_rule_variants()["humidity_stuck"] == jitter_variants()
    # Exact-stuck variants caught perfectly do not count for the jitter condition.
    rel = copy.deepcopy(BAD)
    for v in FAMILIES["humidity_stuck"]:
        if v not in jitter_variants():
            rel["families"]["humidity_stuck"][v]["test"] = _block(24, 24, 0)
    assert stop_rule(RULES_WEAK, spike(rel))["result"] == FAIL


def test_stop_rule_refuses_different_events():
    rel = copy.deepcopy(GOOD)
    rel["families"]["humidity_offset"]["+10_12h"]["test"] = _block(23, 20, 0)
    with pytest.raises(ValueError, match="not the same events"):
        stop_rule(RULES_WEAK, spike(rel))


def test_stop_rule_without_selection_fails():
    doc = spike(GOOD)
    doc["selected"] = None
    assert stop_rule(RULES_WEAK, doc)["result"] == FAIL


def _main_configs(calibration: dict[str, tuple], test: dict[str, tuple]) -> dict:
    out = {}
    for fam in ("ridge", "boosted_trees"):
        for label, minutes in (("1h", 60), ("3h", 180), ("6h", 360)):
            cid = f"{fam}:S-roles:{label}"
            out[cid] = {"family": fam, "channel_set": "S-roles", "window_minutes": minutes, "ablation": None,
                        "include_related": False, "include_target_lags": False, "k": 3.0,
                        "report": make_report(test=test.get(cid, (0, 0)),
                                              calibration=calibration.get(cid, (0, 0)))}
    return out


def test_selection_uses_calibration_weeks_only():
    configs = _main_configs(calibration={"boosted_trees:S-roles:6h": (20, 2), "ridge:S-roles:1h": (10, 0)},
                            test={"ridge:S-roles:3h": (24, 0)})
    selected, table = select_configuration(configs)
    assert selected == "boosted_trees:S-roles:6h"
    assert {row["split"] for row in table} == {"calibration"}
    assert len(table) == 6
    # Changing every test-week figure does not change the selection or the table.
    changed = copy.deepcopy(configs)
    for c in changed.values():
        for fam in c["report"]["families"].values():
            for block in fam.values():
                block["test"] = _block(24, 24, 0)
    assert select_configuration(changed) == (selected, table)
    # Changing calibration figures does.
    changed["ridge:S-roles:1h"]["report"] = make_report(calibration=(26, 0))
    assert select_configuration(changed)[0] == "ridge:S-roles:1h"
    # Score: sum over the four new families of (recall - clean coincidence rate).
    row = next(r for r in table if r["config_id"] == "boosted_trees:S-roles:6h")
    assert row["score"] == pytest.approx(len(NEW_FAMILIES) * (20 - 2) / 26)


def test_selection_ignores_ablations_s_interim_and_failed_runs():
    configs = _main_configs(calibration={"ridge:S-roles:3h": (5, 0)}, test={})
    configs["ridge:S-roles:3h:target_lags"] = {**ablation(make_report(calibration=(26, 0)), "target_lags")}
    configs["ridge:S-interim:3h"] = {"family": "ridge", "channel_set": "S-interim", "window_minutes": 180,
                                     "ablation": None, "k": 3.0, "report": make_report(calibration=(26, 0))}
    configs["boosted_trees:S-roles:1h"] = {**configs["boosted_trees:S-roles:1h"], "report": None,
                                           "k": None, "error": "no k"}
    selected, table = select_configuration(configs)
    assert selected == "ridge:S-roles:3h"
    assert {r["config_id"] for r in table} == {c for c in configs if c.count(":") == 2 and "S-roles" in c}
    assert not next(r for r in table if r["config_id"] == "boosted_trees:S-roles:1h")["eligible"]


def test_selection_tie_goes_to_ridge_then_shorter_window():
    configs = _main_configs(calibration={c: (10, 0) for c in ("ridge:S-roles:3h", "ridge:S-roles:6h",
                                                              "boosted_trees:S-roles:1h")}, test={})
    assert select_configuration(configs)[0] == "ridge:S-roles:3h"
