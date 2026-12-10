"""The PR-13 runner on a synthetic site (no tenant file): per-check figures, states, selection, gating."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from src.models.site_detection.pair_checks import DERIVED_REASON, REDUNDANT_MISSING_REASON, _humidity_deficit_series
from tests.research.injection import detector_api
from tests.research.injection.conftest import RH_COL, TEMP_COL
from tests.research.injection.corpus import timestamps
from tests.research.injection.faults import FAMILIES, inject, schedule_events
from tests.research.injection.metrics import Alert
from tests.research.product import product_faults as pf
from tests.research.product import run_product_pairs as rpp
from tests.research.product.conftest import PLANT_COL, product_frame

HD_COL = "Measured Humidity Deficit (g/m³) [connext2:Compartment 1]"
ONLY = ["canopy_offset:plus_3", "deficit_offset:plus_1", "level_shift:default"]


def pair_frame() -> pd.DataFrame:
    """RR-1's synthetic site plus plant temperature and a deficit derived from T and RH.

    Air and plant temperature wander together from day to day (±4 °C), so the
    clean hour band of the plant channel is wide and a +3 °C offset is mostly
    not clipped; the canopy - air residual does not see the wander.
    """
    f = product_frame()
    rng = np.random.default_rng(21)
    ts = timestamps(f)
    days = ((ts - ts.iloc[0]) // pd.Timedelta(days=1)).to_numpy()
    wander = rng.uniform(-4.0, 4.0, days.max() + 1)[days]
    f[TEMP_COL] = np.round(f[TEMP_COL] + wander, 2)
    f[PLANT_COL] = np.round(f[PLANT_COL] + wander, 2)
    f[HD_COL] = np.round(_humidity_deficit_series(f[TEMP_COL].to_numpy(), f[RH_COL].to_numpy()), 1)
    return f


@pytest.fixture(scope="module")
def synthetic_run(tmp_path_factory):
    saved = dict(pf.PRODUCT_FAMILIES)
    saved_reasons = dict(pf.PAIR_FAULT_REASONS)
    out = tmp_path_factory.mktemp("pr13_runner") / "report.json"
    argv = ["--out", str(out)]
    for item in ONLY:
        argv += ["--only", item]
    code = rpp.main(argv, frame=pair_frame())
    report = json.loads(out.read_text())
    md_written = out.with_suffix(".md").exists()
    pf.PRODUCT_FAMILIES.clear()
    pf.PRODUCT_FAMILIES.update(saved)
    pf.PAIR_FAULT_REASONS.clear()
    pf.PAIR_FAULT_REASONS.update(saved_reasons)
    return {"code": code, "report": report, "md_written": md_written}


def test_runner_reports_each_check_state_and_reason(synthetic_run) -> None:
    assert synthetic_run["code"] == 0
    checks = synthetic_run["report"]["checks"]
    assert set(checks) == set(rpp.PAIR_DETECTOR_IDS)
    ac = checks["pair_air_canopy"]
    assert ac["active"] is True and ac["status"] == "active"
    assert ac["window_minutes"] in (60.0, 180.0, 360.0) and ac["k"] > 0
    assert ac["bindings"][0]["channels"] == ["temperature", "measured_plant_temp"]
    # The 13 calibration spans are passed; the synthetic frame holds data in 4 of them (0, 1, 4, 5).
    assert ac["bindings"][0]["clean_weeks_used"] == 13
    assert ac["bindings"][0]["params"]["weeks"] == 4
    ps = checks["pair_psychrometric"]
    assert (ps["active"], ps["status"], ps["reason"]) == (False, "unusable", DERIVED_REASON)
    assert ps["window_minutes"] is None and ps["k"] is None
    rd = checks["pair_redundant"]
    assert (rd["active"], rd["status"], rd["reason"]) == (False, "inactive", REDUNDANT_MISSING_REASON)
    for c in checks.values():
        for b in c["bindings"]:
            assert set(b["params"]) <= set(rpp.CHECK_PARAMS)


def test_runner_reports_recall_per_detector_id(synthetic_run) -> None:
    r = synthetic_run["report"]
    assert set(r["families"]) == {"canopy_offset", "deficit_offset", "level_shift"}
    canopy = r["families"]["canopy_offset"]["variants"]["plus_3"]
    assert canopy["channel"] == "measured_plant_temp" and canopy["quantity"] == "canopy_temperature"
    assert set(canopy["by_detector"]) == {*rpp.PAIR_DETECTOR_IDS, rpp.TOTAL}
    t = canopy["by_detector"]["pair_air_canopy"]["test"]
    # Synthetic weeks 0..5 + 25: only week 25 is a test week -> 2 events there.
    assert t["events"] == 2
    assert t["hits"] == 2, "a +3 °C canopy offset for 12 h must be found by pair_air_canopy"
    assert t["clean_coincidence"] == 0
    assert canopy["found_on_test_weeks"]["pair_air_canopy"] is True
    for did in ("pair_psychrometric", "pair_redundant"):
        assert canopy["by_detector"][did]["test"]["hits"] == 0
        assert canopy["found_on_test_weeks"][did] is False
    assert canopy["by_detector"][rpp.TOTAL]["test"]["hits"] == 2
    assert canopy["rules"] is None
    # level_shift edits temperature, the other channel of the same pair episode.
    ls = r["families"]["level_shift"]["variants"]["default"]
    assert ls["by_detector"]["pair_air_canopy"]["test"]["hits"] == 2
    baseline = json.loads(rpp.BASELINE_JSON.read_text())
    assert ls["rules"]["test"] == {k: baseline["families"]["level_shift"]["default"]["test"][k] for k in rpp.RULES_KEYS}
    # The deficit is derived, so the psychrometric check is unusable and finds nothing.
    hd = r["families"]["deficit_offset"]["variants"]["plus_1"]
    assert hd["channel"] == "measured_hd"
    assert all(hd["by_detector"][d]["test"]["hits"] == 0 for d in rpp.PAIR_DETECTOR_IDS)
    for fam in ("canopy_offset", "deficit_offset"):
        assert r["families"][fam]["reason"] is None


def test_runner_budget_per_check_and_metadata(synthetic_run) -> None:
    r = synthetic_run["report"]
    for split, n in (("test", 12), ("calibration", 13)):  # every listed week, empty or not (metrics.budget)
        b = r["budget"][split]
        assert set(b) == {*rpp.PAIR_DETECTOR_IDS, rpp.TOTAL}
        for did in rpp.PAIR_DETECTOR_IDS:
            assert b[did]["weeks"] == n
        assert b["pair_redundant"]["sum"] == 0 and b["pair_psychrometric"]["sum"] == 0
        assert b[rpp.TOTAL]["sum"] == b["pair_air_canopy"]["sum"]
    assert r["repeated_frames_identical"] is True
    # evaluate() runs the clean frame once per family (3) plus one run per variant (3); the
    # per-id figures were replayed, not re-run. The repeated clean runs gave identical episodes.
    assert r["product_path_calls"] == 6
    assert r["pair_fault_channels"]["canopy_offset"]["channel"] == "measured_plant_temp"
    assert r["pair_fault_channels"]["deficit_offset"]["channel"] == "measured_hd"
    assert len(r["meta"]["commit"]) == 40 and r["meta"]["selection"] == ONLY
    assert synthetic_run["md_written"] is False


def test_runner_leaves_rr1_evaluate_untouched(synthetic_run) -> None:
    assert detector_api.FAMILIES is FAMILIES
    assert detector_api.schedule_events is schedule_events
    assert detector_api.inject is inject


def test_markdown_states_checks_and_recall_next_to_coincidence(synthetic_run) -> None:
    r = dict(synthetic_run["report"])
    r["meta"] = {**r["meta"], "tenant_sha256": "0" * 64}
    md = rpp.render_markdown(r)
    assert "| pair_air_canopy | yes | active |" in md
    state_row = next(line for line in md.splitlines() if line.startswith("| pair_air_canopy | yes |"))
    assert "temperature\\|measured_plant_temp" in state_row  # a binding key's "|" must not split the cell
    assert state_row.replace("\\|", "").count("|") == 9
    assert f"| pair_psychrometric | no | unusable | {DERIVED_REASON} |" in md
    assert f"| pair_redundant | no | inactive | {REDUNDANT_MISSING_REASON} |" in md
    for family in r["families"]:
        assert f"## {family}" in md
    row = next(line for line in md.splitlines() if line.startswith("| plus_3 | pair_air_canopy |"))
    assert "2/2 = 100 %" in row and "0/2 = 0 %" in row
    assert "| default | rules (RR-2) |" in md and "| plus_3 | rules (RR-2) | not measured |" in md
    assert "## Budget per check" in md
    # A family without variants is reported with its reason.
    r2 = dict(r)
    r2["families"] = {"deficit_offset": {"variants": {}, "reason": "missing: x"}}
    assert "No variant at this site: missing: x." in rpp.render_markdown(r2)


def test_runner_reports_a_missing_quantity_instead_of_figures(tmp_path) -> None:
    saved = dict(pf.PRODUCT_FAMILIES)
    saved_reasons = dict(pf.PAIR_FAULT_REASONS)
    try:
        report = rpp.run(pair_frame().drop(columns=[HD_COL]), rpp.parse_only(["deficit_offset", "canopy_offset:plus_2"]))
    finally:
        pf.PRODUCT_FAMILIES.clear()
        pf.PRODUCT_FAMILIES.update(saved)
        pf.PAIR_FAULT_REASONS.clear()
        pf.PAIR_FAULT_REASONS.update(saved_reasons)
    reason = "missing: no site_channels row with quantity humidity_deficit"
    assert report["families"]["deficit_offset"] == {"variants": {}, "reason": reason}
    assert report["pair_fault_channels"]["deficit_offset"] == {
        "quantity": "humidity_deficit", "channel": None, "reason": reason}
    assert report["families"]["canopy_offset"]["variants"]["plus_2"]["by_detector"]["pair_air_canopy"]["test"]["events"] == 2
    ps = report["checks"]["pair_psychrometric"]
    assert (ps["active"], ps["status"], ps["reason"]) == (False, "inactive", "missing: indoor_sensor/humidity_deficit")
    with pytest.raises(ValueError, match="evaluated nothing"):
        try:
            rpp.run(pair_frame().drop(columns=[HD_COL]), rpp.parse_only(["deficit_offset"]))
        finally:
            pf.PRODUCT_FAMILIES.clear()
            pf.PRODUCT_FAMILIES.update(saved)
            pf.PAIR_FAULT_REASONS.clear()
            pf.PAIR_FAULT_REASONS.update(saved_reasons)


def test_recording_and_replay() -> None:
    class Fake:
        name = "fake"

        def __init__(self):
            self.n = 0
            self.last_episodes = []

        def alerts(self, frame):
            self.n += 1
            ts = pd.Timestamp("2026-06-01T00:00Z")
            self.last_episodes = [("pair_a", "x", ("x", "y"), ts + pd.Timedelta(minutes=self.n))]
            return [Alert("x", ts, "pair_a"), Alert("y", ts, "pair_a"), Alert("z", ts, "pair_b")]

    frame = pair_frame().iloc[:50]
    rec = rpp.RecordingDetector(Fake())
    assert len(rec.alerts(frame)) == 3
    assert [a.channel for a in rpp.ReplayDetector(rec, "pair_a").alerts(frame)] == ["x", "y"]
    assert [a.channel for a in rpp.ReplayDetector(rec, "pair_b").alerts(frame)] == ["z"]
    rec.alerts(frame)  # the fake's episode moves by one minute: not identical
    assert rec.repeats_identical is False and rec.calls == 2
    with pytest.raises(KeyError):
        rpp.ReplayDetector(rec, "pair_a").alerts(frame.iloc[:10])
    assert rpp.frame_digest(frame) != rpp.frame_digest(frame.assign(**{TEMP_COL: frame[TEMP_COL] + 1}))
    # Budget counts one episode per row, not one per listed channel.
    b = rpp.budget_per_check([("pair_a", "x", ("x", "y"), pd.Timestamp("2026-06-27T01:00Z"))], ["pair_a", "pair_b"])
    assert b["test"]["pair_a"]["sum"] == 1 and b["test"]["pair_b"]["sum"] == 0 and b["test"][rpp.TOTAL]["sum"] == 1


def test_check_states_without_rows_and_calibrating() -> None:
    rows = [{"detector_id": "pair_air_canopy", "binding_key": "a|b", "channels": ["a", "b"], "state": "calibrating",
             "state_reason": "calibrating: 2 of 4 clean weeks", "clean_weeks_used": None,
             "calibrated_weeks": None, "params": {}}]
    s = rpp.check_states(rows)
    assert s["pair_air_canopy"]["status"] == "calibrating" and s["pair_air_canopy"]["active"] is False
    assert s["pair_redundant"] == {"active": False, "status": "absent", "reason": "no site_detectors row",
                                   "window_minutes": None, "k": None, "bindings": []}


def test_parse_and_resolve_selection(monkeypatch) -> None:
    assert rpp.parse_only([]) == []
    monkeypatch.setitem(pf.PRODUCT_FAMILIES, "canopy_offset", {"plus_2": object(), "plus_3": object()})
    monkeypatch.setitem(pf.PRODUCT_FAMILIES, "deficit_offset", {})
    assert rpp.resolve_selection([]) == {
        "canopy_offset": ["canopy_offset"], "deficit_offset": [],
        **{f: [f] for f in rpp.RR1_FAMILIES},
    }
    sel = rpp.parse_only(["decouple_temp_up:delta_2", "decouple_temp_up:delta_4", "canopy_offset:plus_3",
                          "humidity_offset"])
    assert rpp.resolve_selection(sel) == {
        "decouple_temp_up": [("decouple_temp_up", "delta_2"), ("decouple_temp_up", "delta_4")],
        "canopy_offset": [("canopy_offset", "plus_3")],
        "humidity_offset": ["humidity_offset"],
    }
    assert rpp.resolve_selection(rpp.parse_only(["rh_offset", "rh_offset:default"])) == {"rh_offset": ["rh_offset"]}
    for bad in ("spike", "canopy_offset:plus_9", "level_shift:nope", "rh_offset:", "channel_stuck"):
        with pytest.raises(ValueError):
            rpp.parse_only([bad])


def test_without_tenant_file_runner_reports_blocked(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv(rpp.TENANT_ENV, raising=False)
    out = tmp_path / "r.json"
    assert rpp.main(["--out", str(out)]) == rpp.EXIT_BLOCKED
    monkeypatch.setenv(rpp.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert rpp.main(["--out", str(out)]) == rpp.EXIT_BLOCKED
    assert not out.exists()
    assert "blocked" in capsys.readouterr().err
