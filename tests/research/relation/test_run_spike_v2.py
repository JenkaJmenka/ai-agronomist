"""RR-8 machinery end to end on a simulated site with all 13 calibration weeks (no tenant data)."""

from __future__ import annotations

import pandas as pd
import pytest

from tests.research.injection.detector_api import evaluate
from tests.research.injection.faults import FAMILIES
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, week_of, week_start
from tests.research.relation.response import VERDICTS
from tests.research.relation.response_diagnosis import CAUSES
from tests.research.relation.rule_v2 import EARLY_WEEKS, LATE_WEEKS
from tests.research.relation.run_spike_v2 import main, per_target_budget, response_figures
from tests.research.relation.spike import SpikeDetector
from tests.research.relation.spike_v2 import ModelSetPair, SpikeDetectorV2
from tests.research.relation.test_relation_residual import TABLE, sim_week

TEST_WEEK = 25
# The RR-8 end-to-end tests (response figures over every family) read the first RR8_HOURS_PER_WEEK hours of
# each simulated week, 5-minute samples, all 13 calibration weeks and the test week (ADR-036, RR-9). Day 3
# 18:00 is the end of the latest fixed-hour event (decouple_temp_up, 14:00 + 4 h), so every family still has
# events and alert windows in the frame; the day-5 events and the tails of the 24 h and 72 h humidity events
# fall outside it. On the whole weeks those tails held most of the ~380 000 alert-window reads of
# response_report.collect (about 3 minutes).
RR8_HOURS_PER_WEEK = 66


def first_hours(frame: pd.DataFrame, week: int, hours: float) -> pd.DataFrame:
    """Rows of one simulated week whose timestamp lies in its first ``hours`` hours."""
    return frame[frame["Timestamp"] < week_start(week) + pd.Timedelta(hours=hours)].reset_index(drop=True)


@pytest.fixture(scope="module")
def site():
    return pd.concat([sim_week(k) for k in (*CLEAN_WEEKS_CALIBRATION, TEST_WEEK)], ignore_index=True)


@pytest.fixture(scope="module")
def pair(site):
    return ModelSetPair(TABLE, "ridge").fit(site)


@pytest.fixture(scope="module")
def rr8_site():
    return pd.concat([first_hours(sim_week(k), k, RR8_HOURS_PER_WEEK)
                      for k in (*CLEAN_WEEKS_CALIBRATION, TEST_WEEK)], ignore_index=True)


@pytest.fixture(scope="module")
def rr8_pair(rr8_site):
    return ModelSetPair(TABLE, "ridge").fit(rr8_site)


def test_pair_fits_forward_on_early_weeks_and_scores_late_weeks(pair):
    assert pair.all.weeks == CLEAN_WEEKS_CALIBRATION
    assert pair.forward.weeks == EARLY_WEEKS
    assert len(pair.late_residuals) == len(LATE_WEEKS)
    assert all(list(r.columns) == list(pair.all.plan.target_keys) for r in pair.late_residuals)
    s = pair.settings()
    assert s["forward"]["fit_weeks"] == list(EARLY_WEEKS) and s["forward"]["scored_weeks"] == list(LATE_WEEKS)


def test_v2_detector_at_d0_equals_rr4_detector(site, pair):
    checks = pair.calibrate(60, 0.8, [0, 180])
    k = checks[0]["k"]
    assert k is not None
    rr4 = SpikeDetector(pair.all, 60, k=k).fit()
    v2 = SpikeDetectorV2(pair, 60, 0.8, 0, k, name=rr4.name)
    assert [(a.channel, a.timestamp) for a in v2.alerts(site)] == [(a.channel, a.timestamp) for a in rr4.alerts(site)]
    # D 180 keeps a subset of the D 0 alerts at the same k.
    d180 = SpikeDetectorV2(pair, 60, 0.8, 180, k, name="d180")
    assert {(a.channel, a.timestamp) for a in d180.alerts(site)} <= {(a.channel, a.timestamp) for a in v2.alerts(site)}
    for D in (0, 180):
        res = checks[D]
        assert set(res["all_weeks"]) >= {"median", "p90", "meets_budget", "episodes_per_week", "at_k"}
        assert len(res["forward"]["episodes_per_week"]) == len(LATE_WEEKS)


def test_v2_evaluate_and_response_figures(rr8_site, rr8_pair, sim_response):
    site, pair = rr8_site, rr8_pair
    # The shortened weeks keep the split the pair needs: fit on the 13 calibration weeks, forward on the early ones.
    assert sorted({week_of(ts) for ts in site["Timestamp"]}) == sorted((*CLEAN_WEEKS_CALIBRATION, TEST_WEEK))
    assert pair.all.weeks == CLEAN_WEEKS_CALIBRATION and pair.forward.weeks == EARLY_WEEKS
    k = pair.calibrate(180, 0.8, [0])[0]["k"]
    det = SpikeDetectorV2(pair, 180, 0.8, 0, k, name="sim")
    rep = evaluate(det, site, ["humidity_offset", "humidity_stuck"], seed=0)
    assert set(rep["families"]) == {"humidity_offset", "humidity_stuck"}
    for fam in ("humidity_offset", "humidity_stuck"):
        assert sum(b["all"]["events"] for b in rep["families"][fam].values()) > 0
    pt = per_target_budget(det.alerts(site))
    assert set(pt) == {"test", "calibration"}
    assert all(set(b) >= {"median", "p90", "per_week"} for split in pt.values() for b in split.values())
    fams = list(FAMILIES)
    resp = sim_response
    assert resp["k"] == k and resp["window_minutes"] == 180
    assert resp["response_window_choice"]["chosen"]["response_minutes"] > 180
    for phase in ("before", "after"):
        # Every source has alert windows to read except spike (one 5-minute sample never fills a 180-minute window,
        # on the whole weeks either), so the checks below are not 0 <= 0 <= 0.
        for source in ("clean", *(f for f in fams if f != "spike")):
            assert sum(resp["undefined_share"][phase][source][s]["alert_windows"] for s in ("test", "calibration")) > 0
        for source in ("clean", *fams):
            for split in ("test", "calibration"):
                block = resp["undefined_share"][phase][source][split]
                assert 0 <= block["undefined"] <= block["alert_windows"]
                for t in pair.all.plan.target_keys:
                    c = resp["causes"][phase][source][split][t]
                    assert sum(c["causes"][x] for x in CAUSES) == c["undefined"]
        for fam in ("humidity_offset", "humidity_stuck"):
            for split in ("test", "calibration"):
                assert set(resp["verdicts"][phase][fam][split]["alert_window_verdicts"]) == set(VERDICTS)
        for t in pair.all.plan.target_keys:
            assert resp["clean_calibration_windows"][phase][t]["windows"] > 0
    # The response reading never changes the alerts.
    assert [a.timestamp for a in det.alerts(site)] == [a.timestamp for a in
                                                       SpikeDetectorV2(pair, 180, 0.8, 0, k, name="x").alerts(site)]
    assert set(FAMILIES) >= set(fams)


def test_cli_v2_without_tenant_file_exits_2(monkeypatch, tmp_path):
    monkeypatch.delenv("PASS1_TENANT_CSV", raising=False)
    assert main(["--out", str(tmp_path / "x.json")]) == 2
    monkeypatch.setenv("PASS1_TENANT_CSV", str(tmp_path / "absent.csv"))
    assert main(["--out", str(tmp_path / "x.json")]) == 2
    assert not (tmp_path / "x.json").exists()


@pytest.fixture(scope="module")
def sim_response(rr8_site, rr8_pair):
    k = rr8_pair.calibrate(180, 0.8, [0])[0]["k"]
    det = SpikeDetectorV2(rr8_pair, 180, 0.8, 0, k, name="sim")
    return response_figures(rr8_site, rr8_pair.all, det.score, 180, k, seed=0, families=list(FAMILIES))


def made_up_full_report(response_block: dict) -> dict:
    """A report with the full run's shape: made-up configurations, real selection, rule and renderer inputs."""
    import json

    from tests.research.relation.run_spike import BASELINE_JSON
    from tests.research.relation.run_spike_v2 import (
        config_id_v2,
        main_config_ids_v2,
        rr4_figures,
        run_settings_v2,
    )
    from tests.research.relation.selection_v2 import SELECTION_RULE, family_reading, select_configuration_v2
    from tests.research.relation.test_selection_v2 import _config
    from tests.research.relation.test_verdict import make_report
    from tests.research.relation.verdict import stop_rule

    baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    configs = {}
    for i, cid in enumerate(main_config_ids_v2()):
        c = _config(cid, make_report(test=(i % 5, 1), calibration=(i % 7, 1), test_budget=(1.0, 4.0)),
                    eligible=i % 11 != 3)
        if c["report"]:
            c["clean_budget_by_target"] = {s: {t: {"weeks": 12, "median": 0.0, "p90": 1.0, "max": 2, "sum": 3,
                                                   "per_week": {"25": 1}} for t in ("humidity", "temperature")}
                                           for s in ("test", "calibration")}
        configs[cid] = c
    selected, table = select_configuration_v2(configs)
    sel = configs[selected]
    for a in ("optimistic", "target_lags", None):
        cs = "S-interim" if a is None else "S-roles"
        cid = config_id_v2(sel["family"], cs, sel["window_minutes"], sel["share"], sel["min_episode_minutes"], a)
        configs[cid] = _config(cid, make_report(test=(3, 1), calibration=(3, 1)), eligible=a != "target_lags")
    report = {
        "meta": {"commit": "0" * 40, "commit_date": "2026-12-09T00:00:00+00:00", "tracked_changes_at_run": False,
                 "run_started_utc": "2026-12-09T00:00:00+00:00", "tenant_rows": 1, "tenant_sha256": "f" * 64,
                 "duration_seconds": 1.0},
        "settings": run_settings_v2(0),
        "selection": {"rule": SELECTION_RULE, "table": table, "selected": selected,
                      "eligible": sum(r["eligible"] for r in table),
                      "ineligible": sum(not r["eligible"] for r in table)},
        "family_reading": family_reading(configs, baseline),
        "selected": {"config_id": selected, "family": sel["family"], "channel_set": "S-roles",
                     "window_minutes": sel["window_minutes"], "share": sel["share"],
                     "min_episode_minutes": sel["min_episode_minutes"], "k": sel["k"]},
        "configurations": configs,
        "response": {"selected": response_block, "boosted_trees:S-roles:1h": response_block,
                     "ridge:S-interim:1h": response_block},
        "rr4": rr4_figures(),
        "baseline": {"file": "tests/research/results/baseline_rules.json", "commit": "x"},
    }
    report["verdict"] = stop_rule(baseline, report)
    return report


def test_markdown_v2_renders_sections_in_order(sim_response):
    import json
    import re

    from tests.research.relation.spike_v2_markdown import CLOSING_SENTENCE, render_markdown_v2

    report = made_up_full_report(sim_response)
    json.dumps(report)  # serialisable
    text = render_markdown_v2(report)
    heads = re.findall(r"^## (.+)$", text, flags=re.M)
    order = ["Verdict", "Run", "Response test", "Selection", "Selected configuration", "Per-family reading",
             "Ablations and S-interim", "RR-4 beside RR-8"]
    assert [next(i for i, h in enumerate(heads) if h.startswith(o)) for o in order] == list(range(len(order)))
    first = re.split(r"^## ", text, flags=re.M)[1]
    assert f"Stop rule: {report['verdict']['result'].upper()}" in first
    assert (CLOSING_SENTENCE in first) == (report["verdict"]["result"] == "fail")
    assert "informational, not the verdict" in heads[5]
    for fam in ("decouple_temp_up", "decouple_light_down", "humidity_stuck", "humidity_offset"):
        assert f"- **{fam}**" in text


def test_markdown_v2_renders_an_only_run_without_verdict():
    from tests.research.relation.spike_v2_markdown import render_markdown_v2
    from tests.research.relation.test_selection_v2 import _config
    from tests.research.relation.test_verdict import make_report

    configs = {"ridge:S-roles:6h:m0.8:d180": _config("ridge:S-roles:6h:m0.8:d180", make_report()),
               "ridge:S-roles:6h:m0.8:d0": _config("ridge:S-roles:6h:m0.8:d0", None, eligible=False)}
    text = render_markdown_v2({"configurations": configs, "only": list(configs)})
    assert "Not a stop-rule read" in text and "Stop rule:" not in text
    assert "`ridge:S-roles:6h:m0.8:d180` | 3.0 | yes" in text and "`ridge:S-roles:6h:m0.8:d0` | None | no" in text
