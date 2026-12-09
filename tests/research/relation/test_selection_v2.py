"""Selection and per-family reading of RR-8 (ADR-029 §9A.6, §9A.7) on made-up reports. No tenant data."""

from __future__ import annotations

import copy

from tests.research.relation.run_spike_v2 import config_id_v2, main_config_ids_v2, parse_config_id_v2
from tests.research.relation.selection_v2 import (
    COVARIATE_FAMILY,
    INFORMATIONAL,
    family_reading,
    select_configuration_v2,
    selection_table_v2,
)
from tests.research.relation.test_verdict import _block, make_report
from tests.research.relation.verdict import NEW_FAMILIES, stop_rule

RULES_WEAK = make_report(test=(1, 0), calibration=(1, 0))


def _config(cid: str, report: dict | None, *, eligible: bool = True) -> dict:
    family, channel_set, L, m, D, ablation = parse_config_id_v2(cid)
    c = {"family": family, "channel_set": channel_set, "window_minutes": L, "share": m, "min_episode_minutes": D,
         "ablation": ablation, "include_related": ablation == "optimistic",
         "include_target_lags": ablation == "target_lags", "k": 3.0 if eligible else None, "eligible": eligible,
         "calibration_checks": {"all_weeks": {"median": 0.0, "p90": 1.0, "meets_budget": True},
                                "forward": {"median": 0.0, "p90": 2.0, "meets_budget": True}},
         "report": report if eligible else None}
    if not eligible:
        c["reason"] = "no k in 1..30 meets the budget on both checks"
    return c


def _configs(calibration: dict[str, tuple] | None = None, test: dict[str, tuple] | None = None,
             ineligible: tuple[str, ...] = ()) -> dict:
    calibration, test = calibration or {}, test or {}
    return {cid: _config(cid, make_report(test=test.get(cid, (0, 0)), calibration=calibration.get(cid, (0, 0)),
                                          test_budget=(1.0, 3.0)), eligible=cid not in ineligible)
            for cid in main_config_ids_v2()}


def test_selection_v2_reads_calibration_weeks_only():
    configs = _configs(calibration={"boosted_trees:S-roles:3h:m0.8:d60": (20, 2),
                                    "ridge:S-roles:1h:m0.6:d0": (10, 0)},
                       test={"ridge:S-roles:6h:m0.95:d360": (24, 0)})
    selected, table = select_configuration_v2(configs)
    assert selected == "boosted_trees:S-roles:3h:m0.8:d60"
    assert len(table) == 96 and {row["split"] for row in table} == {"calibration"}
    # Changing every test-week figure (and the test budget) changes neither the selection nor the table.
    changed = copy.deepcopy(configs)
    for c in changed.values():
        for fam in c["report"]["families"].values():
            for block in fam.values():
                block["test"] = _block(24, 24, 0)
        c["report"]["budget"]["test"]["total"].update({"median": 9.0, "p90": 20.0})
    assert select_configuration_v2(changed) == (selected, table)
    # Changing calibration figures does.
    changed["ridge:S-roles:12h:m0.95:d360"]["report"] = make_report(calibration=(26, 0))
    assert select_configuration_v2(changed)[0] == "ridge:S-roles:12h:m0.95:d360"
    row = next(r for r in table if r["config_id"] == selected)
    assert abs(row["score"] - len(NEW_FAMILIES) * (20 - 2) / 26) < 1e-12


def test_selection_v2_tie_order():
    tied = ["boosted_trees:S-roles:1h:m0.6:d0", "ridge:S-roles:3h:m0.6:d0", "ridge:S-roles:1h:m0.8:d0",
            "ridge:S-roles:1h:m0.6:d60", "ridge:S-roles:12h:m0.95:d360"]
    configs = _configs(calibration={c: (10, 0) for c in tied})
    # ridge before boosted trees; then shorter L; then smaller m; then smaller D.
    assert select_configuration_v2(configs)[0] == "ridge:S-roles:1h:m0.6:d60"
    del configs["ridge:S-roles:1h:m0.6:d60"]
    assert select_configuration_v2(configs)[0] == "ridge:S-roles:1h:m0.8:d0"
    del configs["ridge:S-roles:1h:m0.8:d0"]
    assert select_configuration_v2(configs)[0] == "ridge:S-roles:3h:m0.6:d0"
    del configs["ridge:S-roles:3h:m0.6:d0"]
    assert select_configuration_v2(configs)[0] == "ridge:S-roles:12h:m0.95:d360"
    del configs["ridge:S-roles:12h:m0.95:d360"]
    assert select_configuration_v2(configs)[0] == "boosted_trees:S-roles:1h:m0.6:d0"
    # The table is in that order whatever the dict order.
    shuffled = dict(reversed(list(_configs().items())))
    assert [r["config_id"] for r in selection_table_v2(shuffled)] == main_config_ids_v2()


def test_selection_v2_skips_ineligible_configurations():
    best = "ridge:S-roles:1h:m0.6:d0"
    configs = _configs(calibration={best: (26, 0), "ridge:S-roles:3h:m0.6:d0": (12, 0)}, ineligible=(best,))
    # An ablation and an S-interim run with perfect calibration figures are never candidates.
    for extra in (config_id_v2("ridge", "S-roles", 60, 0.6, 0, "optimistic"),
                  config_id_v2("ridge", "S-interim", 60, 0.6, 0)):
        configs[extra] = _config(extra, make_report(calibration=(26, 0)))
    selected, table = select_configuration_v2(configs)
    assert selected == "ridge:S-roles:3h:m0.6:d0"
    row = next(r for r in table if r["config_id"] == best)
    assert row["eligible"] is False and row["score"] is None and "both checks" in row["reason"]
    assert len(table) == 96
    # An eligible flag without a report, or a report without the eligible flag, is not eligible either.
    configs["ridge:S-roles:3h:m0.6:d0"]["eligible"] = False
    assert select_configuration_v2(configs)[0] != "ridge:S-roles:3h:m0.6:d0"
    # No eligible configuration: no selection.
    none = {cid: {**c, "eligible": False, "report": None, "k": None} for cid, c in configs.items()}
    assert select_configuration_v2(none)[0] is None


def test_family_reading_is_informational():
    families = {f: {"calibration": (2, 0), "test": (2, 0)} for f in NEW_FAMILIES}
    configs = {}
    for cid in main_config_ids_v2():
        configs[cid] = _config(cid, make_report(test_budget=(1.0, 3.0), families=families))
    # The selected configuration is best in total; another one is best for humidity_offset alone.
    sel = "ridge:S-roles:3h:m0.8:d0"
    configs[sel]["report"] = make_report(calibration=(12, 0), test=(2, 0), test_budget=(1.0, 3.0))
    off = "boosted_trees:S-roles:6h:m0.6:d180"
    fam_off = dict(families)
    fam_off["humidity_offset"] = {"calibration": (25, 0), "test": (22, 0)}
    configs[off]["report"] = make_report(test_budget=(1.0, 3.0), families=fam_off)
    selected, _ = select_configuration_v2(configs)
    assert selected == sel
    reading = family_reading(configs, RULES_WEAK)
    assert set(reading) == set(NEW_FAMILIES)
    assert all(e[INFORMATIONAL] is True and "not the verdict" in e["note"] for e in reading.values())
    assert reading["humidity_offset"]["config_id"] == off
    assert reading["humidity_offset"]["stop_rule_test_weeks"]["result"] == "pass"
    assert "by_construction" in reading[COVARIATE_FAMILY]
    # The verdict reads the selected configuration only: its config_id is the selected one, and it fails
    # although the informational humidity_offset reading passes.
    doc = {"configurations": configs, "selected": {"config_id": selected}, "family_reading": reading}
    verdict = stop_rule(RULES_WEAK, doc)
    assert verdict["config_id"] == selected != reading["humidity_offset"]["config_id"]
    assert verdict["result"] == "fail"
