"""CTX-5: the REAL-1 check repeated with a stored operational config (ADR-048 D6). No tenant file needed."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import select

from src.api.services import cold_run_upload as upload_mod
from src.db.models import OperationalConfig
from src.models.operational_config_store import default_operational_config
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_real_data_check as real1
from tests.research.product import run_real_data_recheck as run_mod
from tests.research.product.test_real_data_check import _synthetic_csv

RESULTS = Path(__file__).resolve().parents[1] / "results"
COMMITTED = RESULTS / "real_data_recheck.json"
REAL1 = RESULTS / "real_data_check.json"
CHECKED_KEYS = ("frozen_level", "residual_mean", "clean_band", "hour_scale", "dwell_values", "noise_floor",
                "tolerance", "dwell_width", "dark_level")


def ep(detector: str = rr.STUCK_ID, binding: str = "temperature", onset: str = "2026-03-01T00:00:00+00:00",
       end: str = "2026-03-01T06:00:00+00:00", mode: str = "shadow", verdict: str = "true", rule: str = "S6",
       channels: list[str] | None = None) -> dict:
    if channels is None:
        channels = binding.split("|")
    measures = ({"flat_ratio": 0.1, "coverage": 1.0, "same_level_episodes": 0, "level_position": "inside"}
                if detector == rr.STUCK_ID else {"excess_in_ref_sd": 4.0, "excess": 1.2, "coverage": 0.9})
    return {"detector": detector, "binding_key": binding, "channels": channels, "mode": mode, "onset": onset,
            "end": end, "duration_hours": 6.0, "measures": measures, "verdict": verdict, "rule": rule,
            "reason": "r", "note": ""}


def report_of(episodes: list[dict], bindings: list[dict] | None = None, old_totals: dict | None = None) -> dict:
    return {"meta": {"commit": "abc", "tenant": {"sha256": "f00"}}, "bindings": bindings or [],
            "counts": rdc.tally(episodes), "old_totals": old_totals or {"noise": 1}, "episodes": episodes}


def _all_keys(obj) -> set:
    out: set = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            out |= _all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _all_keys(v)
    return out


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------


def test_config_arms_split_the_document() -> None:
    doc = default_operational_config()
    arms = rr.config_arms(doc)
    assert list(arms) == list(rr.ARMS) == ["no_config", "day_window_only", "season_map_only", "full"]
    assert arms["no_config"] is None
    assert arms["day_window_only"] == {"day_window": doc["day_window"]}
    assert arms["season_map_only"] == {"season_map": doc["season_map"]}
    assert list(arms["day_window_only"]) == ["day_window"] and list(arms["season_map_only"]) == ["season_map"]
    assert arms["full"] == doc and "setpoints" in arms["full"]
    arms["full"]["day_window"]["start_hour"] = 99
    assert doc["day_window"]["start_hour"] != 99


def test_overlapping_matches_by_detector_binding_and_span() -> None:
    before = ep(onset="2026-03-01T00:00:00+00:00", end="2026-03-01T06:00:00+00:00")
    same = ep(onset="2026-03-01T05:00:00+00:00", end="2026-03-01T09:00:00+00:00")
    touching = ep(onset="2026-03-01T06:00:00+00:00", end="2026-03-01T07:00:00+00:00")
    other_binding = ep(binding="humidity", onset="2026-03-01T01:00:00+00:00", end="2026-03-01T02:00:00+00:00")
    other_detector = ep(detector=rr.PAIR_ID, binding="temperature", channels=["temperature", "plant"],
                        onset="2026-03-01T01:00:00+00:00", end="2026-03-01T02:00:00+00:00")
    ends_before = ep(onset="2026-02-28T20:00:00+00:00", end="2026-02-28T23:55:00+00:00")
    starts_after = ep(onset="2026-03-01T06:05:00+00:00", end="2026-03-01T08:00:00+00:00")
    got = rr.overlapping(before, [same, touching, other_binding, other_detector, ends_before, starts_after])
    assert [(g["onset"], g["binding_key"], g["detector"]) for g in got] == [
        (same["onset"], "temperature", rr.STUCK_ID), (touching["onset"], "temperature", rr.STUCK_ID)]
    assert rr.overlapping(before, [other_binding, other_detector, ends_before]) == []


def _three_true_alerts() -> tuple[dict, dict]:
    pair = "temperature|plant"
    b = [ep(rr.PAIR_ID, pair, f"2026-03-0{d}T10:00:00+00:00", f"2026-03-0{d}T12:00:00+00:00", "alert", "true", "P4")
         for d in (1, 2, 3)]
    b.append(ep(rr.PAIR_ID, pair, "2026-03-05T10:00:00+00:00", "2026-03-05T12:00:00+00:00", "alert", "false", "P3"))
    a = [
        ep(rr.PAIR_ID, pair, "2026-03-01T11:00:00+00:00", "2026-03-01T13:00:00+00:00", "alert", "true", "P4"),
        ep(rr.PAIR_ID, pair, "2026-03-02T09:00:00+00:00", "2026-03-02T10:30:00+00:00", "shadow", "unclear", "P5"),
    ]
    return report_of(b), report_of(a)


def test_compare_counts_covered_shadow_only_and_lost() -> None:
    before, after = _three_true_alerts()
    cmp = rr.compare(before, after)
    d = cmp["detectors"][rr.PAIR_ID]
    assert d["true_before"] == 3
    assert d["true_still_covered"] == 2
    assert d["true_only_shadow_now"] == 1
    assert [(x["onset"], x["rule"]) for x in d["true_lost"]] == [("2026-03-03T10:00:00+00:00", "P4")]
    lost = d["true_lost"][0]
    for k in ("detector", "binding_key", "onset", "end", "duration_hours", "rule", "deciding_measures"):
        assert k in lost
    assert lost["deciding_measures"]["excess_in_ref_sd"] == 4.0
    assert d["counts_before"]["alert"] == {"true": 3, "false": 1, "unclear": 0, "total": 4}
    assert d["counts_after"]["alert"]["true"] == 1 and d["counts_after"]["shadow"]["unclear"] == 1
    assert cmp["detectors"][rr.STUCK_ID]["true_before"] == 0
    assert {(r["channels"], r["total"]) for r in cmp["channels_after"]} == {("temperature,plant", 2)}


def test_compare_lists_unchanged_spans_whose_verdict_changed() -> None:
    kept = ep(onset="2026-04-01T00:00:00+00:00", end="2026-04-01T04:00:00+00:00", verdict="unclear", rule="S5")
    same_verdict = ep(onset="2026-04-02T00:00:00+00:00", end="2026-04-02T04:00:00+00:00", verdict="false", rule="S2")
    moved = ep(onset="2026-04-03T00:00:00+00:00", end="2026-04-03T04:00:00+00:00", verdict="false", rule="S2")
    after = [
        {**kept, "verdict": "true", "rule": "S6"},
        dict(same_verdict),
        {**moved, "end": "2026-04-03T05:00:00+00:00", "verdict": "true", "rule": "S6"},
    ]
    d = rr.compare(report_of([kept, same_verdict, moved]), report_of(after))["detectors"][rr.STUCK_ID]
    assert [(c["onset"], c["verdict_before"], c["verdict_after"], c["rule_before"], c["rule_after"])
            for c in d["unchanged_span_verdict_changed"]] == [(kept["onset"], "unclear", "true", "S5", "S6")]


def _lost(detector: str, onset: str) -> dict:
    binding = "temperature|plant" if detector == rr.PAIR_ID else "humidity"
    return rr._entry(ep(detector, binding, onset, onset.replace("T00", "T05"),
                        "alert" if detector == rr.PAIR_ID else "shadow", "true",
                        "P4" if detector == rr.PAIR_ID else "S6"))


def test_attribute_names_the_first_arm_and_flags_a_pair_loss_without_config() -> None:
    dw = _lost(rr.STUCK_ID, "2026-05-01T00:00:00+00:00")
    sm = _lost(rr.PAIR_ID, "2026-05-02T00:00:00+00:00")
    full = _lost(rr.PAIR_ID, "2026-05-03T00:00:00+00:00")
    pair_nc = _lost(rr.PAIR_ID, "2026-05-04T00:00:00+00:00")
    stuck_nc = _lost(rr.STUCK_ID, "2026-05-05T00:00:00+00:00")
    out = rr.attribute({
        "no_config": [pair_nc, stuck_nc],
        "day_window_only": [dw],
        "season_map_only": [sm],
        "full": [full, sm, dw, pair_nc, stuck_nc],
    })
    by = {e["onset"]: e for e in out}
    assert len(out) == 5
    assert by[dw["onset"]]["lost_in"] == ["day_window_only", "full"]
    assert by[dw["onset"]]["reason"].startswith(rr.REASON_REGIME)
    assert by[sm["onset"]]["lost_in"] == ["season_map_only", "full"]
    assert by[sm["onset"]]["reason"].startswith(rr.REASON_SEASON)
    assert by[full["onset"]]["lost_in"] == ["full"]
    assert by[full["onset"]]["reason"].startswith(rr.REASON_TOGETHER)
    assert by[pair_nc["onset"]]["lost_in"] == ["no_config", "full"]
    assert by[pair_nc["onset"]]["reason"].startswith("UNEXPECTED")
    assert by[stuck_nc["onset"]]["reason"].startswith(rr.REASON_LIGHT)
    # the reason names the before episode's deciding numbers
    assert "excess_in_ref_sd 4.0" in by[full["onset"]]["reason"] and "P4" in by[full["onset"]]["reason"]
    assert "flat_ratio 0.10" in by[dw["onset"]]["reason"]


def _synthetic_arms() -> tuple[dict, dict, dict, dict]:
    pair, stuck = "temperature|plant", "humidity"
    b_eps = [
        ep(rr.STUCK_ID, stuck, "2026-06-01T00:00:00+00:00", "2026-06-01T05:00:00+00:00"),
        ep(rr.STUCK_ID, stuck, "2026-06-02T00:00:00+00:00", "2026-06-02T05:00:00+00:00"),
        ep(rr.PAIR_ID, pair, "2026-06-03T00:00:00+00:00", "2026-06-03T05:00:00+00:00", "alert", "true", "P4"),
        ep(rr.PAIR_ID, pair, "2026-06-04T00:00:00+00:00", "2026-06-04T05:00:00+00:00", "alert", "true", "P4"),
        ep(rr.PAIR_ID, pair, "2026-06-05T00:00:00+00:00", "2026-06-05T05:00:00+00:00", "alert", "false", "P3"),
    ]
    bindings = [
        {"detector_id": rr.STUCK_ID, "binding_key": stuck, "channels": [stuck], "state": "shadow",
         "state_reason": "shadow: over budget", "clean_weeks_used": 8, "calibrated_from": None,
         "calibrated_to": None, "params": {"usable": True, "weeks": 8}},
        {"detector_id": rr.PAIR_ID, "binding_key": pair, "channels": pair.split("|"), "state": "alerting",
         "state_reason": None, "clean_weeks_used": 8, "calibrated_from": None, "calibrated_to": None,
         "params": {"usable": True}},
    ]
    before = report_of(b_eps, bindings)
    arms = {
        "no_config": report_of([b_eps[1], b_eps[2], b_eps[3], b_eps[4]], bindings),       # stuck #1 lost
        "day_window_only": report_of([b_eps[1], b_eps[2], b_eps[4]], bindings),           # + pair #2 lost
        "season_map_only": report_of([b_eps[1], b_eps[3]], bindings, {"noise": 2}),       # + pair #1 lost
        "full": report_of([b_eps[2]], bindings),                                          # + stuck #2, pair #2
    }
    facts = {arm: {(rr.STUCK_ID, stuck): rr.params_facts({
        "regime": {"centre": 1.0, "scale": 2.0}, "seasonal": {"seasons": {"summer": {"usable": True, "tolerance": 3},
                                                                           "winter": {"usable": False}}},
        "limit_rest": {"level": 100.0, "dark_level": 5.0}})} for arm in arms}
    docs = rr.config_arms(default_operational_config())
    return before, arms, facts, docs


def test_every_lost_true_episode_has_a_reason() -> None:
    before, arms, facts, docs = _synthetic_arms()
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs)
    lost = report["true_lost"]
    assert len(lost) == 4
    assert all(e["lost_in"] and e["reason"] for e in lost)
    by = {(e["detector"], e["onset"][:10]): e for e in lost}
    assert by[(rr.STUCK_ID, "2026-06-01")]["lost_in"] == list(rr.ARMS)
    assert by[(rr.STUCK_ID, "2026-06-02")]["lost_in"] == ["full"]
    assert by[(rr.PAIR_ID, "2026-06-04")]["lost_in"] == ["day_window_only", "full"]
    assert by[(rr.PAIR_ID, "2026-06-03")]["lost_in"] == ["season_map_only"]
    for arm in rr.ARMS:
        for det in rr.DETECTOR_IDS:
            d = report["arms"][arm]["compare"]["detectors"][det]
            assert d["true_still_covered"] + len(d["true_lost"]) == d["true_before"] == 2
    assert report["pair_fallback_equal"] is True
    assert report["old_totals_differ"] == ["season_map_only"]
    # a pair episode missing from no_config breaks the fallback and is listed
    arms["no_config"] = report_of([b for b in arms["no_config"]["episodes"] if b["onset"][:10] != "2026-06-03"])
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs)
    assert report["pair_fallback_equal"] is False
    assert [d["onset"][:10] for d in report["pair_fallback_differences"]["only_before"]] == ["2026-06-03"]
    assert [e["reason"] for e in report["true_lost"] if e["onset"][:10] == "2026-06-03"][0].startswith("UNEXPECTED")


def test_recheck_report_holds_no_channel_level() -> None:
    before, arms, facts, docs = _synthetic_arms()
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs)
    b = report["arms"]["full"]["bindings"][0]
    assert (b["params_has_regime"], b["params_has_seasonal"], b["params_has_limit_rest"]) == (True, True, True)
    assert b["usable_seasons"] == ["summer"]
    assert set(b) == set(rr.BINDING_KEYS)
    keys = _all_keys(report)
    for key in CHECKED_KEYS:
        assert key not in keys, key
    assert "params" not in keys
    assert rr.forbidden_keys(report) == []
    md = rr.render_markdown(report, before["episodes"])
    assert "dark_level" not in md and "tolerance" not in md
    # the guard itself finds a level at any depth
    assert rr.forbidden_keys({"a": [{"b": {"dark_level": 1}}]}) == ["$.a[0].b.dark_level"]


def test_markdown_has_the_seven_parts_in_order() -> None:
    before, arms, facts, docs = _synthetic_arms()
    report = rr.build_recheck_report(meta={"limits": ["limit one"], "config_source": "code default"},
                                     before_report=before, arm_reports=arms, arm_facts=facts, arm_documents=docs)
    md = rr.render_markdown(report, before["episodes"])
    marks = ["| arm | detector | mode |", "| detector | arm | true_before |", "Bindings per arm:",
             "Channels x verdict, before:", "Channels x verdict, full:", "Lost REAL-1 true episodes:",
             "pair_fallback_equal: yes", "old_totals_differ: season_map_only", "config_source: code default",
             "- limit one"]
    pos = [md.index(m) for m in marks]
    assert pos == sorted(pos)
    assert md.index("| before | stuck_tolerant | shadow | 2 |") < md.index("| no_config | stuck_tolerant | shadow |")
    assert "| pair_air_canopy | day_window_only | 2 | 1 | 0 | 1 | 0 |" in md


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------


def test_run_is_blocked_without_the_tenant_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture) -> None:
    out = tmp_path / "r.json"
    monkeypatch.delenv(run_mod.TENANT_ENV, raising=False)
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)
    assert run_mod.main(["--out", str(out)]) == 3
    assert "blocked: PASS1_TENANT_CSV is unset or names no file" in capsys.readouterr().err
    monkeypatch.setenv(run_mod.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert run_mod.main(["--out", str(out)]) == 3
    csv = tmp_path / "s.csv"
    csv.write_text("x\n")
    monkeypatch.setenv(run_mod.FORCE_OFF_ENV, "all")
    assert run_mod.main(["--out", str(out)], source=csv) == 3
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV)
    # a config document inside the repository is refused
    monkeypatch.setenv(run_mod.CONFIG_ENV, str(run_mod.BEFORE_PATH))
    assert run_mod.main(["--out", str(out)], source=csv) == 3
    assert "inside the repository" in capsys.readouterr().err
    # a tenant file whose hash differs from REAL-1's is refused
    monkeypatch.delenv(run_mod.CONFIG_ENV)
    monkeypatch.setenv(run_mod.TENANT_ENV, str(csv))
    assert run_mod.main(["--out", str(out)]) == 3
    assert "differs from REAL-1" in capsys.readouterr().err
    assert not out.exists()


def test_run_stores_the_arm_document_before_the_one_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)
    source = _synthetic_csv(tmp_path / "synthetic.csv")
    doc = default_operational_config()
    doc_path = tmp_path / "config.json"
    doc_path.write_text(json.dumps(doc))
    monkeypatch.setenv(run_mod.CONFIG_ENV, str(doc_path))
    expected = rr.config_arms(doc)
    seen: list[list] = []
    real_upload = upload_mod.run_cold_run_upload
    original_upload, original_read = real1._upload, real1._read_tables

    async def upload_spy(**kw):
        db = kw["persist_db"]
        rows = (await db.execute(select(OperationalConfig))).scalars().all()
        seen.append([(r.tenant_id, r.greenhouse_id, r.config_json) for r in rows])
        return await real_upload(**kw)

    monkeypatch.setattr(upload_mod, "run_cold_run_upload", upload_spy)
    out = tmp_path / "out" / "recheck.json"
    assert run_mod.main(["--out", str(out)], source=source) == 0

    assert len(seen) == 4, "one upload per arm"
    for arm, rows in zip(rr.ARMS, seen):
        if expected[arm] is None:
            assert rows == [], arm
        else:
            assert rows == [(real1.TENANT_ID, real1.GREENHOUSE_ID, expected[arm])], arm
    assert real1._upload is original_upload
    assert real1._read_tables is original_read

    report = json.loads(out.read_text())
    assert out.with_suffix(".md").is_file()
    assert list(report["arms"]) == list(rr.ARMS)
    assert set(report) == set(rr.REPORT_KEYS)
    assert report["meta"]["config_source"] == "file"
    assert report["meta"]["tenant"]["sha256"] == real1.file_sha256(source)
    assert set(report["meta"]["duration_seconds_per_arm"]) == set(rr.ARMS)
    assert any(e["detector"] == rr.STUCK_ID for e in report["arms"]["no_config"]["episodes"])
    for arm in rr.ARMS:
        assert {b["detector_id"] for b in report["arms"][arm]["bindings"]} == set(rr.DETECTOR_IDS)
        assert report["arms"][arm]["counts"] == rdc.tally(report["arms"][arm]["episodes"])
    full_seasonal = [b["params_has_seasonal"] for b in report["arms"]["full"]["bindings"]
                     if b["detector_id"] == rr.PAIR_ID]
    none_seasonal = [b["params_has_seasonal"] for b in report["arms"]["no_config"]["bindings"]]
    assert full_seasonal and all(full_seasonal) and not any(none_seasonal)
    assert rr.forbidden_keys(report) == []


# ---------------------------------------------------------------------------
# the committed result
# ---------------------------------------------------------------------------


def _committed() -> dict:
    assert COMMITTED.is_file(), f"{COMMITTED} must be committed"
    return json.loads(COMMITTED.read_text())


def test_committed_recheck_is_complete() -> None:
    rep = _committed()
    real1_report = json.loads(REAL1.read_text())
    assert set(rep) == set(rr.REPORT_KEYS)
    assert list(rep["arms"]) == list(rr.ARMS)
    for key in ("commit", "run_started_utc", "tenant", "config_source", "document", "duration_seconds_per_arm",
                "alerting", "limits", "before"):
        assert key in rep["meta"], key
    assert rep["meta"]["tenant"]["sha256"] == real1_report["meta"]["tenant"]["sha256"]
    assert rep["meta"]["before"]["commit"] == real1_report["meta"]["commit"]
    assert rep["before"]["counts"] == real1_report["counts"]
    assert set(rep["meta"]["document"]) == {"day_window", "season_map", "humidity_bands"}
    for limit in (rr.LIMIT_NEIGHBOUR_DAYS, rr.LIMIT_OLD_DETECTORS, *rdc.D1_LIMITS):
        assert limit in rep["meta"]["limits"]
    if rep["meta"]["config_source"] == "code default":
        assert rr.LIMIT_CODE_DEFAULT in rep["meta"]["limits"]
    true_real1 = Counter(e["detector"] for e in real1_report["episodes"] if e["verdict"] == "true")
    assert sum(true_real1.values()) > 0
    for arm in rr.ARMS:
        a = rep["arms"][arm]
        assert set(a) == set(rr.ARM_KEYS)
        assert a["counts"] == rdc.tally(a["episodes"])
        assert a["bindings"] and all(set(b) == set(rr.LEGACY_BINDING_KEYS) for b in a["bindings"])
        for det in rr.DETECTOR_IDS:
            d = a["compare"]["detectors"][det]
            assert d["true_before"] == true_real1[det]
            assert d["true_still_covered"] + len(d["true_lost"]) == d["true_before"]
    assert isinstance(rep["pair_fallback_equal"], bool)
    assert isinstance(rep["old_totals_differ"], list)
    lost_keys = {(e["detector"], e["binding_key"], e["onset"]) for e in rep["true_lost"]}
    per_arm = {(x["detector"], x["binding_key"], x["onset"])
               for arm in rr.ARMS for det in rr.DETECTOR_IDS
               for x in rep["arms"][arm]["compare"]["detectors"][det]["true_lost"]}
    assert lost_keys == per_arm


def test_committed_lost_true_episodes_all_have_reasons() -> None:
    rep = _committed()
    for e in rep["true_lost"]:
        assert e["lost_in"] and all(arm in rr.ARMS for arm in e["lost_in"]), e
        assert isinstance(e["reason"], str) and e["reason"].strip(), e
        expected = rr._reason_base(e["detector"], e["lost_in"])
        assert e["reason"].startswith(expected), e


def test_committed_recheck_holds_no_channel_level() -> None:
    rep = _committed()
    keys = _all_keys(rep)
    for key in CHECKED_KEYS:
        assert key not in keys, key
    assert rr.forbidden_keys(rep) == []
    text = COMMITTED.read_text()
    md = COMMITTED.with_suffix(".md").read_text()
    for key in CHECKED_KEYS:
        assert f'"{key}"' not in text, key
        assert key not in md, key


# ---------------------------------------------------------------------------
# HR-3 (ADR-058 2.1, 2.3): losses without a stored config against a named baseline
# ---------------------------------------------------------------------------


PIPE_B = "measured_pipe_1_temp"


def _pipe_lost(onset: str, binding: str = PIPE_B) -> dict:
    return rr._entry(ep(rr.STUCK_ID, binding, onset, onset.replace("T00", "T05")))


def _baseline(true_lost: list[dict], sha: str = "f00") -> dict:
    return {"meta": {"commit": "base", "tenant": {"sha256": sha}}, "true_lost": true_lost}


def _baseline_entry(e: dict, lost_in: list[str], base: str) -> dict:
    return {"detector": e["detector"], "binding_key": e["binding_key"], "onset": e["onset"], "lost_in": lost_in,
            "reason": f"{base}; REAL-1 verdict true by S6: flat_ratio 0.10", "note": ""}


def _with_heating_rest(facts: dict, arm: str) -> dict:
    out = {a: dict(f) for a, f in facts.items()}
    out[arm] = {k: {**v, "params_has_heating_rest": True} for k, v in out[arm].items()}
    return out


def test_reason_keeps_the_light_rule_without_baseline_or_heating_rest() -> None:
    nc = ["no_config", "full"]
    assert rr._reason_base(rr.STUCK_ID, nc) == rr.REASON_LIGHT
    assert rr._reason_base(rr.STUCK_ID, nc, heating_rest=False, baseline_base=None) == rr.REASON_LIGHT
    # the other branches keep CTX-5's logic, whatever the new facts say
    for kw in ({}, {"heating_rest": True, "baseline_base": ""}, {"heating_rest": True, "baseline_base": "x"}):
        assert rr._reason_base(rr.PAIR_ID, nc, **kw) == rr.REASON_PAIR_WITHOUT_CONFIG
        assert rr._reason_base("other", nc, **kw) == "UNEXPECTED: other lost without a stored config"
        assert rr._reason_base(rr.STUCK_ID, ["day_window_only", "full"], **kw) == rr.REASON_REGIME
        assert rr._reason_base(rr.STUCK_ID, ["season_map_only"], **kw) == rr.REASON_SEASON
        assert rr._reason_base(rr.STUCK_ID, ["full"], **kw) == rr.REASON_TOGETHER
    # attribute without the new inputs, and the whole report without a baseline or heating_rest: the light rule
    lost = _pipe_lost("2026-11-06T00:00:00+00:00")
    out = rr.attribute({"no_config": [lost], "full": [lost]})
    assert len(out) == 1 and out[0]["reason"].startswith(rr.REASON_LIGHT + "; ")
    before, arms, facts, docs = _synthetic_arms()
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs)
    stuck_nc = [e for e in report["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert len(stuck_nc) == 1 and stuck_nc[0]["reason"].startswith(rr.REASON_LIGHT + "; ")


def test_reason_without_baseline_on_a_heating_rest_binding_names_both_rules() -> None:
    assert rr.REASON_LIGHT_OR_HEATING == (
        "light rule or heating-rest rule of stuck_tolerant (no baseline recheck named)")
    assert rr._reason_base(rr.STUCK_ID, ["no_config"], heating_rest=True) == rr.REASON_LIGHT_OR_HEATING
    lost = _pipe_lost("2026-11-06T00:00:00+00:00")
    out = rr.attribute({"no_config": [lost]}, heating_rest_of={(rr.STUCK_ID, PIPE_B): True})
    assert out[0]["reason"].startswith(rr.REASON_LIGHT_OR_HEATING + "; ")
    # build_recheck_report reads heating_rest from the no_config arm's bindings, not from another arm's
    before, arms, facts, docs = _synthetic_arms()
    for arm, expected in (("no_config", rr.REASON_LIGHT_OR_HEATING), ("full", rr.REASON_LIGHT)):
        report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms,
                                         arm_facts=_with_heating_rest(facts, arm), arm_documents=docs)
        stuck_nc = [e for e in report["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
        assert len(stuck_nc) == 1 and stuck_nc[0]["reason"].startswith(expected + "; "), arm
        nc_binding = [b for b in report["arms"]["no_config"]["bindings"] if b["detector_id"] == rr.STUCK_ID][0]
        assert nc_binding["params_has_heating_rest"] is (arm == "no_config")


def test_reason_names_heating_rest_for_a_pipe_loss_new_since_the_baseline() -> None:
    assert rr.REASON_HEATING_REST == "heating-rest rule of stuck_tolerant (ADR-055 section 4)"
    new = _pipe_lost("2026-11-06T00:00:00+00:00")
    other = _pipe_lost("2026-08-01T00:00:00+00:00", binding="humidity")
    baseline = _baseline([_baseline_entry(other, ["no_config", "full"], rr.REASON_LIGHT)])
    lost = {"no_config": [new], "full": [new]}
    out = rr.attribute(lost, heating_rest_of={(rr.STUCK_ID, PIPE_B): True}, baseline=baseline)
    assert len(out) == 1
    assert out[0]["reason"].startswith(rr.REASON_HEATING_REST + "; REAL-1 verdict true by S6")
    # the twin on a binding without heating_rest is flagged
    twin = rr.attribute(lost, heating_rest_of={(rr.STUCK_ID, PIPE_B): False}, baseline=baseline)
    assert twin[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ")
    # a baseline that lost the episode only in an arm with a stored config does not count as lost there
    only_full = _baseline([_baseline_entry(new, ["full"], rr.REASON_TOGETHER)])
    out = rr.attribute(lost, heating_rest_of={(rr.STUCK_ID, PIPE_B): True}, baseline=only_full)
    assert out[0]["reason"].startswith(rr.REASON_HEATING_REST + "; ")


def test_reason_keeps_the_baseline_reason_when_lost_there_too() -> None:
    assert rr._reason_base(rr.STUCK_ID, ["no_config"], heating_rest=True, baseline_base="some base") == "some base"
    assert rr._reason_base(rr.STUCK_ID, ["no_config"], heating_rest=False, baseline_base="some base") == "some base"
    e = _pipe_lost("2026-11-06T00:00:00+00:00")
    baseline = _baseline([_baseline_entry(e, ["no_config", "season_map_only"], rr.REASON_LIGHT)])
    for hr in (True, False):
        out = rr.attribute({"no_config": [e]}, heating_rest_of={(rr.STUCK_ID, PIPE_B): hr}, baseline=baseline)
        assert out[0]["reason"].startswith(rr.REASON_LIGHT + "; REAL-1 verdict true by S6"), hr
        assert not out[0]["reason"].startswith(rr.REASON_HEATING_REST)
    # the base is cut at the first "; " of the baseline's reason
    assert rr.baseline_bases(baseline) == {(rr.STUCK_ID, PIPE_B, e["onset"]): rr.REASON_LIGHT}
    assert rr.baseline_bases(None) is None


def test_reason_is_unexpected_when_lost_since_the_baseline_without_heating_rest() -> None:
    assert rr.REASON_UNEXPECTED_SINCE_BASELINE == (
        "UNEXPECTED: stuck_tolerant lost without a stored config since the baseline recheck, on a binding without "
        "heating_rest")
    assert rr._reason_base(rr.STUCK_ID, ["no_config"], baseline_base="") == rr.REASON_UNEXPECTED_SINCE_BASELINE
    assert rr._reason_base(rr.STUCK_ID, ["no_config"], heating_rest=True, baseline_base="") == rr.REASON_HEATING_REST
    # through the report: a baseline that did not lose it, and no heating_rest on the binding
    before, arms, facts, docs = _synthetic_arms()
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs, baseline=_baseline([]))
    stuck_nc = [e for e in report["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert len(stuck_nc) == 1 and stuck_nc[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ")
    # a missing binding in heating_rest_of means False
    e = _pipe_lost("2026-11-06T00:00:00+00:00")
    out = rr.attribute({"no_config": [e]}, heating_rest_of={}, baseline=_baseline([]))
    assert out[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE)
    # the other losses keep their reasons with a baseline
    by = {e["onset"][:10]: e for e in report["true_lost"]}
    assert by["2026-06-02"]["reason"].startswith(rr.REASON_TOGETHER)
    assert by["2026-06-04"]["reason"].startswith(rr.REASON_REGIME)


def test_params_facts_has_heating_rest_and_margin_is_forbidden() -> None:
    with_rule = rr.params_facts({"limit_rest": {"level": 1.0}, "heating_rest": {"air": "temperature", "margin": 0.4}})
    without = rr.params_facts({"limit_rest": {"level": 1.0}})
    assert with_rule["params_has_heating_rest"] is True
    assert without["params_has_heating_rest"] is False
    assert rr.params_facts({})["params_has_heating_rest"] is False
    assert set(with_rule) == {"params_has_regime", "params_has_seasonal", "params_has_limit_rest",
                              "params_has_heating_rest", "params_has_limit_always", "params_has_min_duration",
                              "usable_seasons"}
    assert "margin" not in json.dumps(with_rule)
    b = {"detector_id": rr.STUCK_ID, "binding_key": PIPE_B, "channels": [PIPE_B], "state": "shadow"}
    assert rr.arm_binding(b, {**with_rule, "params_has_heating_rest": 1})["params_has_heating_rest"] is True
    assert rr.arm_binding(b, without)["params_has_heating_rest"] is False
    assert list(rr.arm_binding(b, with_rule)) == list(rr.BINDING_KEYS)
    keys = list(rr.BINDING_KEYS)
    assert keys[keys.index("params_has_limit_rest") + 1] == "params_has_heating_rest"
    assert keys[keys.index("params_has_heating_rest") + 1:][:2] == ["params_has_limit_always",
                                                                     "params_has_min_duration"]
    assert [k for k in rr.HEATING_REST_BINDING_KEYS if k != "params_has_heating_rest"] == list(
        rr.LEGACY_BINDING_KEYS)
    # margin is HR-1's calibrated heating_rest threshold (ADR-047 D5, ADR-058 D3)
    assert "margin" in rdc.FORBIDDEN_KEYS and "margin" in rr.FORBIDDEN_KEYS
    assert rr.forbidden_keys({"a": {"margin": 1}}) == ["$.a.margin"]
    assert rdc.forbidden_keys({"a": [{"heating_rest": {"margin": 1}}]}) == ["$.a[0].heating_rest.margin"]


def test_notes_for_a_baseline_run_hold_only_pair_notes() -> None:
    assert rr.notes_for_run(False) == rr.NOTES
    notes = rr.notes_for_run(True)
    pair_notes = {k: v for k, v in rr.NOTES.items() if k.startswith(f"{rr.PAIR_ID}|")}
    stuck_keys = [k for k in rr.NOTES if k.startswith(f"{rr.STUCK_ID}|")]
    assert notes and stuck_keys
    assert notes == pair_notes
    assert all(k.startswith(f"{rr.PAIR_ID}|") for k in notes)
    assert f"{rr.STUCK_ID}|measured_pipe_1_temp|2026-11-06T00:45:00+00:00" not in notes
    assert len(notes) == len(rr.NOTES) - len(stuck_keys)
    # the with_notes of a baseline run leaves the stuck note empty and keeps a pair note
    pair_key = next(iter(pair_notes))
    binding, onset = pair_key[len(rr.PAIR_ID) + 1:].rsplit("|", 1)
    entries = [{"detector": rr.STUCK_ID, "binding_key": "measured_pipe_1_temp", "onset": "2026-11-06T00:45:00+00:00"},
               {"detector": rr.PAIR_ID, "binding_key": binding, "onset": onset}]
    assert [e["note"] for e in rr.with_notes(entries, notes)] == ["", pair_notes[pair_key]]
    assert rr.with_notes(entries, rr.notes_for_run(False))[0]["note"] != ""


def test_run_refuses_a_baseline_without_the_same_tenant_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             capsys: pytest.CaptureFixture) -> None:
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)
    monkeypatch.delenv(run_mod.CONFIG_ENV, raising=False)
    csv = tmp_path / "s.csv"
    csv.write_text("timestamp,temperature\n2026-01-01T00:00:00Z,20.0\n")
    real1_report = json.loads(REAL1.read_text(encoding="utf-8"))
    real1_sha = real1_report["meta"]["tenant"]["sha256"]
    arm_calls: list[str] = []

    def fake_arm(source, meta, document):
        arm_calls.append(meta["arm"])
        return report_of([], bindings=[]), {}

    monkeypatch.setattr(run_mod, "run_arm", fake_arm)
    out = tmp_path / "out" / "r.json"
    no_hash = tmp_path / "no_hash.json"
    no_hash.write_text(json.dumps({"meta": {"commit": "b"}, "true_lost": []}))
    other_hash = tmp_path / "other_hash.json"
    other_hash.write_text(json.dumps(_baseline([], sha="other")))
    for path in (no_hash, other_hash):
        assert run_mod.main(["--out", str(out), "--baseline", str(path)], source=csv) == 3
        err = capsys.readouterr().err.strip().splitlines()
        assert len(err) == 1 and err[0].startswith("blocked: the baseline"), err
        assert arm_calls == []
        assert not out.exists() and not out.with_suffix(".md").exists()
        assert not out.parent.exists()

    # the same hash: the arms run, meta.baseline names the file, the reasons and notes follow the baseline
    same = tmp_path / "same.json"
    same.write_text(json.dumps(_baseline([], sha=real1_sha)))
    assert run_mod.main(["--out", str(out), "--baseline", str(same)], source=csv) == 0
    assert arm_calls == list(rr.ARMS)
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["meta"]["baseline"] == {"path": str(same), "commit": "base"}
    stuck_nc = [e for e in rep["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert stuck_nc
    assert all(e["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ") for e in stuck_nc)
    assert all(e["note"] == "" for e in rep["true_lost"] if e["detector"] == rr.STUCK_ID)

    # without a baseline: no meta key, CTX-5's reasons and notes
    capsys.readouterr()
    arm_calls.clear()
    assert run_mod.main(["--out", str(out)], source=csv) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert "baseline" not in rep["meta"]
    stuck_nc = [e for e in rep["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert stuck_nc and all(e["reason"].startswith(rr.REASON_LIGHT + "; ") for e in stuck_nc)
    assert any(e["note"] for e in rep["true_lost"] if e["detector"] == rr.STUCK_ID)


# ---------------------------------------------------------------------------
# SN-3 (ADR-061 section 6): the two rules of stuck_tolerant that act without a stored config
# ---------------------------------------------------------------------------


def test_params_facts_report_the_two_adr_061_rules() -> None:
    always = rr.params_facts({"limit_rest": {"level": 100.0, "always": True}})
    assert always["params_has_limit_always"] is True
    assert always["params_has_min_duration"] is False
    for limit_rest in ({"level": 100.0}, {"level": 100.0, "always": False}, {"level": 100.0, "always": 1},
                       {"always": "true"}, True):
        facts = rr.params_facts({"limit_rest": limit_rest})
        assert facts["params_has_limit_always"] is False, limit_rest
        assert facts["params_has_limit_rest"] is True, limit_rest
    duration = rr.params_facts({"min_duration_hours": 6.0})
    assert duration["params_has_min_duration"] is True
    assert duration["params_has_limit_always"] is False
    empty = rr.params_facts({})
    assert (empty["params_has_limit_always"], empty["params_has_min_duration"]) == (False, False)
    # booleans and season names only: the calibrated value of min_duration_hours does not leave the run
    both = rr.params_facts({"limit_rest": {"level": 100.0, "always": True}, "min_duration_hours": 7.5})
    assert (both["params_has_limit_always"], both["params_has_min_duration"]) == (True, True)
    assert "7.5" not in json.dumps(both) and "100.0" not in json.dumps(both)
    # arm_binding writes both, in the order of BINDING_KEYS, and accepts a facts mapping without them
    b = {"detector_id": rr.STUCK_ID, "binding_key": "humidity", "channels": ["humidity"], "state": "shadow"}
    written = rr.arm_binding(b, both)
    assert list(written) == list(rr.BINDING_KEYS)
    assert (written["params_has_limit_always"], written["params_has_min_duration"]) == (True, True)
    assert rr.arm_binding(b, {**both, "params_has_min_duration": 1})["params_has_min_duration"] is True
    old_facts = {k: v for k, v in both.items() if k not in ("params_has_limit_always", "params_has_min_duration")}
    old = rr.arm_binding(b, old_facts)
    assert list(old) == list(rr.BINDING_KEYS)
    assert (old["params_has_limit_always"], old["params_has_min_duration"]) == (False, False)
    assert rr.arm_binding(b, None)["params_has_limit_always"] is False


def test_binding_key_lists_keep_the_committed_shapes() -> None:
    new = ("params_has_limit_always", "params_has_min_duration")
    assert all(k in rr.BINDING_KEYS for k in new)
    assert list(rr.HEATING_REST_BINDING_KEYS) == [k for k in rr.BINDING_KEYS if k not in new]
    assert list(rr.LEGACY_BINDING_KEYS) == [k for k in rr.HEATING_REST_BINDING_KEYS if k != "params_has_heating_rest"]
    keys = list(rr.BINDING_KEYS)
    i = keys.index("params_has_heating_rest")
    assert keys[i + 1:i + 3] == list(new)
    assert len(rr.HEATING_REST_BINDING_KEYS) == 13 and len(rr.BINDING_KEYS) == 15


def _new_since_baseline(**flags: bool) -> str:
    return rr._reason_base(rr.STUCK_ID, ["no_config", "full"], baseline_base="", **flags)


def test_reason_names_the_limit_rule_for_a_loss_new_since_the_baseline() -> None:
    assert rr.REASON_LIMIT_ALWAYS == "limit rest without explanation of stuck_tolerant (ADR-061 D1)"
    assert _new_since_baseline(limit_always=True) == rr.REASON_LIMIT_ALWAYS
    assert _new_since_baseline(limit_always=True, min_duration=False) == rr.REASON_LIMIT_ALWAYS
    lost = _pipe_lost("2026-11-06T00:00:00+00:00", binding="humidity")
    other = _pipe_lost("2026-08-01T00:00:00+00:00", binding="humidity")
    baseline = _baseline([_baseline_entry(other, ["no_config"], rr.REASON_LIGHT)])
    out = rr.attribute({"no_config": [lost], "full": [lost]}, baseline=baseline,
                       limit_always_of={(rr.STUCK_ID, "humidity"): True})
    assert len(out) == 1
    assert out[0]["reason"].startswith(rr.REASON_LIMIT_ALWAYS + "; REAL-1 verdict true by S6")
    # the flag of another binding does not count
    out = rr.attribute({"no_config": [lost]}, baseline=baseline, limit_always_of={(rr.STUCK_ID, PIPE_B): True})
    assert out[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ")


def test_reason_names_the_minimum_duration_rule_for_a_loss_new_since_the_baseline() -> None:
    assert rr.REASON_MIN_DURATION == "minimum-duration rule of stuck_tolerant (ADR-061 D2)"
    assert _new_since_baseline(min_duration=True) == rr.REASON_MIN_DURATION
    assert _new_since_baseline(min_duration=True, limit_always=False) == rr.REASON_MIN_DURATION
    lost = _pipe_lost("2026-11-06T00:00:00+00:00", binding="humidity")
    out = rr.attribute({"no_config": [lost], "full": [lost]}, baseline=_baseline([]),
                       min_duration_of={(rr.STUCK_ID, "humidity"): True})
    assert len(out) == 1
    assert out[0]["reason"].startswith(rr.REASON_MIN_DURATION + "; REAL-1 verdict true by S6")
    out = rr.attribute({"no_config": [lost]}, baseline=_baseline([]), min_duration_of={(rr.STUCK_ID, PIPE_B): True})
    assert out[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ")


def test_reason_lists_every_rule_the_binding_carries() -> None:
    two = _new_since_baseline(limit_always=True, min_duration=True)
    assert two == f"one of: {rr.REASON_LIMIT_ALWAYS}, {rr.REASON_MIN_DURATION}"
    three = _new_since_baseline(heating_rest=True, limit_always=True, min_duration=True)
    assert three == f"one of: {rr.REASON_HEATING_REST}, {rr.REASON_LIMIT_ALWAYS}, {rr.REASON_MIN_DURATION}"
    assert _new_since_baseline(heating_rest=True, min_duration=True) == (
        f"one of: {rr.REASON_HEATING_REST}, {rr.REASON_MIN_DURATION}")
    assert _new_since_baseline(heating_rest=True, limit_always=True) == (
        f"one of: {rr.REASON_HEATING_REST}, {rr.REASON_LIMIT_ALWAYS}")
    # through attribute, and baseline_bases reads the whole base back
    lost = _pipe_lost("2026-11-06T00:00:00+00:00", binding="humidity")
    key = (rr.STUCK_ID, "humidity")
    out = rr.attribute({"no_config": [lost]}, baseline=_baseline([]), heating_rest_of={key: True},
                       limit_always_of={key: True}, min_duration_of={key: True})
    assert out[0]["reason"].startswith(three + "; REAL-1 verdict true by S6")
    assert rr.baseline_bases(_baseline(out)) == {(rr.STUCK_ID, "humidity", lost["onset"]): three}
    # no reason base holds "; " (baseline_bases cuts there)
    bases = [v for k, v in vars(rr).items() if k.startswith("REASON_") and isinstance(v, str)]
    assert len(bases) >= 10
    for hr in (False, True):
        for la in (False, True):
            for md in (False, True):
                for bb in (None, ""):
                    bases.append(rr._reason_base(rr.STUCK_ID, ["no_config"], heating_rest=hr, baseline_base=bb,
                                                 limit_always=la, min_duration=md))
    assert all("; " not in b for b in bases), [b for b in bases if "; " in b]


def test_reason_without_a_baseline_lists_the_light_rule_first() -> None:
    nc = ["no_config"]
    limit = rr._reason_base(rr.STUCK_ID, nc, limit_always=True)
    assert limit == f"one of: {rr.REASON_LIGHT}, {rr.REASON_LIMIT_ALWAYS} (no baseline recheck named)"
    assert limit.startswith("one of: " + rr.REASON_LIGHT)
    assert limit.endswith(" (no baseline recheck named)")
    assert rr._reason_base(rr.STUCK_ID, nc, min_duration=True) == (
        f"one of: {rr.REASON_LIGHT}, {rr.REASON_MIN_DURATION} (no baseline recheck named)")
    assert rr._reason_base(rr.STUCK_ID, nc, heating_rest=True, limit_always=True, min_duration=True) == (
        f"one of: {rr.REASON_LIGHT}, {rr.REASON_HEATING_REST}, {rr.REASON_LIMIT_ALWAYS}, {rr.REASON_MIN_DURATION}"
        " (no baseline recheck named)")
    lost = _pipe_lost("2026-11-06T00:00:00+00:00", binding="humidity")
    out = rr.attribute({"no_config": [lost]}, limit_always_of={(rr.STUCK_ID, "humidity"): True})
    assert out[0]["reason"].startswith(limit + "; ")


def test_reason_keeps_the_baseline_reason_with_the_new_flags() -> None:
    for hr in (False, True):
        for la in (False, True):
            for md in (False, True):
                got = rr._reason_base(rr.STUCK_ID, ["no_config", "full"], heating_rest=hr, baseline_base="x",
                                      limit_always=la, min_duration=md)
                assert got == "x", (hr, la, md)
    lost = _pipe_lost("2026-11-06T00:00:00+00:00", binding="humidity")
    key = (rr.STUCK_ID, "humidity")
    baseline = _baseline([_baseline_entry(lost, ["no_config"], rr.REASON_LIGHT)])
    out = rr.attribute({"no_config": [lost]}, baseline=baseline, limit_always_of={key: True},
                       min_duration_of={key: True})
    assert out[0]["reason"].startswith(rr.REASON_LIGHT + "; REAL-1 verdict true by S6")
    # the other detectors and arms keep their logic with the new flags
    kw = {"limit_always": True, "min_duration": True}
    assert rr._reason_base(rr.PAIR_ID, ["no_config"], baseline_base="", **kw) == rr.REASON_PAIR_WITHOUT_CONFIG
    assert rr._reason_base("other", ["no_config"], **kw) == "UNEXPECTED: other lost without a stored config"
    assert rr._reason_base(rr.STUCK_ID, ["day_window_only", "full"], baseline_base="", **kw) == rr.REASON_REGIME
    assert rr._reason_base(rr.STUCK_ID, ["season_map_only"], **kw) == rr.REASON_SEASON
    assert rr._reason_base(rr.STUCK_ID, ["full"], baseline_base="", **kw) == rr.REASON_TOGETHER


def test_reasons_without_the_new_flags_are_unchanged() -> None:
    pinned = {
        (False, None): rr.REASON_LIGHT,
        (True, None): rr.REASON_LIGHT_OR_HEATING,
        (False, ""): rr.REASON_UNEXPECTED_SINCE_BASELINE,
        (True, ""): rr.REASON_HEATING_REST,
        (False, "x"): "x",
        (True, "x"): "x",
    }
    for (hr, bb), expected in pinned.items():
        for lost_in in (["no_config"], ["no_config", "season_map_only", "full"]):
            left_out = rr._reason_base(rr.STUCK_ID, lost_in, heating_rest=hr, baseline_base=bb)
            both_false = rr._reason_base(rr.STUCK_ID, lost_in, heating_rest=hr, baseline_base=bb,
                                         limit_always=False, min_duration=False)
            assert left_out == both_false == expected, (hr, bb, lost_in)


def test_recheck_report_passes_the_new_facts_to_the_reason() -> None:
    before, arms, facts, docs = _synthetic_arms()
    key = (rr.STUCK_ID, "humidity")
    facts = {a: dict(f) for a, f in facts.items()}
    facts["no_config"][key] = {**facts["no_config"][key], "params_has_min_duration": True}
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs, baseline=_baseline([]))
    stuck_nc = [e for e in report["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert len(stuck_nc) == 1
    assert stuck_nc[0]["binding_key"] == "humidity"
    assert stuck_nc[0]["reason"].startswith(rr.REASON_MIN_DURATION + "; ")
    nc_binding = [b for b in report["arms"]["no_config"]["bindings"] if b["detector_id"] == rr.STUCK_ID][0]
    assert (nc_binding["params_has_min_duration"], nc_binding["params_has_limit_always"]) == (True, False)
    full_binding = [b for b in report["arms"]["full"]["bindings"] if b["detector_id"] == rr.STUCK_ID][0]
    assert full_binding["params_has_min_duration"] is False
    # the same fact in another arm only does not reach the reason (the reason reads arm no_config)
    facts["no_config"][key] = {**facts["no_config"][key], "params_has_min_duration": False}
    facts["full"][key] = {**facts["full"][key], "params_has_min_duration": True}
    report = rr.build_recheck_report(meta={"limits": []}, before_report=before, arm_reports=arms, arm_facts=facts,
                                     arm_documents=docs, baseline=_baseline([]))
    stuck_nc = [e for e in report["true_lost"] if e["detector"] == rr.STUCK_ID and "no_config" in e["lost_in"]]
    assert stuck_nc[0]["reason"].startswith(rr.REASON_UNEXPECTED_SINCE_BASELINE + "; ")
