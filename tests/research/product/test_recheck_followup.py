"""CTX-7: the follow-up of the real-data recheck after CTX-6 (ADR-048 section 9.6). No tenant file needed."""

from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path

import pytest

from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import recheck_followup as rf
from tests.research.product import run_recheck_followup as run_mod

RESULTS = Path(__file__).resolve().parents[1] / "results"
REAL1 = RESULTS / "real_data_check.json"
PREVIOUS = RESULTS / "real_data_recheck.json"
CTX7 = RESULTS / "real_data_recheck_ctx7.json"
CTX7_FOLLOWUP = RESULTS / "real_data_recheck_ctx7_followup.json"
SAVED = RESULTS / "real_data_recheck_ctx7_saved_config.json"
SAVED_FOLLOWUP = RESULTS / "real_data_recheck_ctx7_saved_config_followup.json"
PATHS = {"before": "b.json", "previous": "p.json", "current": "c.json"}
DOC = {"day_window": {"start_hour": 6, "end_hour": 22}, "season_map": {"1": "winter"},
       "humidity_bands": {"day_reaches_100": False, "night_reaches_100": None}}
STUCK_B = "humidity"
PAIR_B = "temperature|plant"


def ep(detector: str = rr.STUCK_ID, binding: str = STUCK_B, day: str = "2026-03-01", start: str = "00:00",
       end: str = "06:00", mode: str = "shadow", verdict: str = "true", rule: str = "S6") -> dict:
    measures = ({"flat_ratio": 0.1, "coverage": 1.0, "same_level_episodes": 0, "level_position": "inside"}
                if detector == rr.STUCK_ID else {"excess_in_ref_sd": 4.0, "excess": 1.2, "coverage": 0.9})
    return {"detector": detector, "binding_key": binding, "channels": binding.split("|"), "mode": mode,
            "onset": f"{day}T{start}:00+00:00", "end": f"{day}T{end}:00+00:00", "duration_hours": 6.0,
            "measures": measures, "verdict": verdict, "rule": rule, "reason": "r", "note": ""}


def pair(day: str, verdict: str = "true", start: str = "10:00", end: str = "12:00") -> dict:
    return ep(rr.PAIR_ID, PAIR_B, day, start, end, "alert", verdict, "P4" if verdict == "true" else "P3")


def real1(episodes: list[dict], sha: str = "f00") -> dict:
    return {"meta": {"commit": "r1", "tenant": {"sha256": sha}}, "counts": rdc.tally(episodes),
            "episodes": episodes}


def recheck(arm_episodes: dict[str, list[dict]], *, commit: str = "c", sha: str = "f00",
            source: str = "code default", doc: dict | None = None, true_lost: list[dict] | None = None) -> dict:
    return {
        "meta": {"commit": commit, "tenant": {"sha256": sha}, "config_source": source,
                 "document": copy.deepcopy(DOC if doc is None else doc), "run_started_utc": "2026-12-11T00:00:00+00:00",
                 "duration_seconds": 1.0},
        "arms": {arm: {"counts": rdc.tally(eps), "episodes": [dict(e) for e in eps]}
                 for arm, eps in arm_episodes.items()},
        "true_lost": true_lost or [],
    }


def same_in_all_arms(episodes: list[dict], **kw) -> dict:
    return recheck({arm: list(episodes) for arm in rr.ARMS}, **kw)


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
# a synthetic set of three reports
# ---------------------------------------------------------------------------

# REAL-1 true stuck episodes, one per kind, plus one still true and one overlapped only by another binding.
LOST = ep(day="2026-03-01")
SAME_SPAN = ep(day="2026-03-02")
OVERLAPPED = ep(day="2026-03-03", start="02:00", end="04:00")
STILL_TRUE = ep(day="2026-03-04")
OTHER_BINDING_ONLY = ep(day="2026-03-05")
STUCK_FALSE = ep(day="2026-03-06", verdict="false", rule="S2")
LOST_REASON = f"{rr.REASON_LIGHT}; REAL-1 verdict true by S6: flat_ratio 0.10"


def _three() -> tuple[dict, dict, dict]:
    before_eps = [LOST, SAME_SPAN, OVERLAPPED, STILL_TRUE, OTHER_BINDING_ONLY, STUCK_FALSE,
                  pair("2026-03-01"), pair("2026-03-02", "false")]
    current_eps = [
        {**SAME_SPAN, "verdict": "unclear", "rule": "S5"},
        ep(day="2026-03-03", start="03:00", end="08:00", verdict="false", rule="S2"),
        ep(day="2026-03-04", start="01:00", end="05:00"),
        ep(binding="temperature", day="2026-03-05", verdict="true"),     # another binding over OTHER_BINDING_ONLY
        dict(STUCK_FALSE),
        pair("2026-03-01"), pair("2026-03-02", "false"),
    ]
    arms = {arm: list(current_eps) for arm in rr.ARMS}
    arms["no_config"] = [{**e, "verdict": "true", "rule": "S6"} if e["onset"] == SAME_SPAN["onset"] else e
                         for e in current_eps]
    true_lost = [{"detector": rr.STUCK_ID, "binding_key": STUCK_B, "onset": LOST["onset"], "lost_in": list(rr.ARMS),
                  "reason": LOST_REASON}]
    before = real1(before_eps)
    previous = same_in_all_arms([STUCK_FALSE, pair("2026-03-01"), pair("2026-03-02", "false")], commit="p")
    current = recheck(arms, commit="c", true_lost=true_lost)
    return before, previous, current


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------


def test_counts_side_by_side_lists_every_arm_detector_and_mode() -> None:
    _, previous, current = _three()
    rows = rf.counts_side_by_side(previous, current)
    assert [(r["arm"], r["detector"], r["mode"]) for r in rows] == list(
        itertools.product(rr.ARMS, rr.DETECTOR_IDS, rr.MODES))
    assert len(rows) == 16
    by = {(r["arm"], r["detector"], r["mode"]): r for r in rows}
    full_stuck = by[("full", rr.STUCK_ID, "shadow")]
    assert full_stuck["previous"] == {"true": 0, "false": 1, "unclear": 0, "total": 1}
    assert full_stuck["current"] == {"true": 2, "false": 2, "unclear": 1, "total": 5}
    assert by[("no_config", rr.STUCK_ID, "shadow")]["current"] == {"true": 3, "false": 2, "unclear": 0, "total": 5}
    assert by[("full", rr.PAIR_ID, "alert")]["current"] == {"true": 1, "false": 1, "unclear": 0, "total": 2}
    assert by[("full", rr.STUCK_ID, "alert")]["current"]["total"] == 0


def test_stuck_season_ignored_compares_the_two_arm_pairs() -> None:
    base = [ep(day="2026-04-01"), ep(day="2026-04-02", verdict="false"), pair("2026-04-03")]
    got = rf.stuck_season_ignored(same_in_all_arms(base))
    assert got["season_map_only_equals_no_config"] is True
    assert got["full_equals_day_window_only"] is True
    assert got["season_map_only_vs_no_config"] == {"only_season_map_only": [], "only_no_config": []}

    extra = ep(day="2026-04-09", start="01:00", end="02:00", verdict="false")
    arms = {arm: list(base) for arm in rr.ARMS}
    arms["season_map_only"] = base + [extra]
    got = rf.stuck_season_ignored(recheck(arms))
    assert got["season_map_only_equals_no_config"] is False
    assert got["full_equals_day_window_only"] is True
    assert got["season_map_only_vs_no_config"]["only_season_map_only"] == [
        {"binding_key": STUCK_B, "onset": extra["onset"], "end": extra["end"], "mode": "shadow"}]
    assert got["season_map_only_vs_no_config"]["only_no_config"] == []

    # a pair_air_canopy difference does not matter
    arms = {arm: list(base) for arm in rr.ARMS}
    arms["full"] = base[:2] + [pair("2026-04-20")]
    arms["season_map_only"] = base[:2]
    got = rf.stuck_season_ignored(recheck(arms))
    assert got["season_map_only_equals_no_config"] is True
    assert got["full_equals_day_window_only"] is True


def test_pair_unchanged_is_none_when_the_documents_differ() -> None:
    eps = [pair("2026-05-01"), ep(day="2026-05-02")]
    previous = same_in_all_arms(eps)
    other_doc = {**DOC, "day_window": {"start_hour": 5, "end_hour": 21}}
    assert rf.comparable(previous, same_in_all_arms(eps, doc=other_doc)) is False
    assert rf.pair_unchanged_vs_previous(previous, same_in_all_arms(eps, doc=other_doc)) is None
    assert rf.pair_unchanged_vs_previous(previous, same_in_all_arms(eps, source="file")) is None

    current = same_in_all_arms(eps)
    got = rf.pair_unchanged_vs_previous(previous, current)
    assert list(got) == list(rr.ARMS)
    assert all(got[a]["unchanged"] is True for a in rr.ARMS)

    arms = {arm: list(eps) for arm in rr.ARMS}
    moved = pair("2026-05-01", start="10:00", end="13:00")
    arms["day_window_only"] = [moved, eps[1]]
    arms["full"] = [eps[0]]                      # a stuck difference does not matter here
    got = rf.pair_unchanged_vs_previous(previous, recheck(arms))
    assert [a for a in rr.ARMS if not got[a]["unchanged"]] == ["day_window_only"]
    assert got["day_window_only"]["only_previous"] == [
        {"binding_key": PAIR_B, "onset": eps[0]["onset"], "end": eps[0]["end"], "mode": "alert"}]
    assert got["day_window_only"]["only_current"] == [
        {"binding_key": PAIR_B, "onset": moved["onset"], "end": moved["end"], "mode": "alert"}]
    assert got["full"]["unchanged"] is True


def test_not_true_now_names_the_three_kinds() -> None:
    before, _, current = _three()
    out = rf.not_true_now(before, current, notes={})
    by = {(e["detector"], e["onset"]): e for e in out}
    assert set(by) == {(rr.STUCK_ID, LOST["onset"]), (rr.STUCK_ID, SAME_SPAN["onset"]),
                       (rr.STUCK_ID, OVERLAPPED["onset"]), (rr.STUCK_ID, OTHER_BINDING_ONLY["onset"])}
    assert (rr.STUCK_ID, STILL_TRUE["onset"]) not in by           # overlapped by a true episode
    assert (rr.PAIR_ID, pair("2026-03-01")["onset"]) not in by   # same span, still true

    lost = by[(rr.STUCK_ID, LOST["onset"])]
    assert lost["arms"] == list(rr.ARMS)
    assert {lost["per_arm"][a]["kind"] for a in rr.ARMS} == {"lost"}
    assert lost["per_arm"]["full"]["reason"] == LOST_REASON
    assert lost["rule"] == "S6" and lost["deciding"].startswith("flat_ratio 0.10")

    same = by[(rr.STUCK_ID, SAME_SPAN["onset"])]
    assert same["arms"] == ["day_window_only", "season_map_only", "full"]   # true again in no_config
    assert same["per_arm"]["full"]["kind"] == "same_span_verdict_changed"
    assert "verdict now unclear by S5" in same["per_arm"]["full"]["reason"]
    assert "episodes of the binding: REAL-1 6, this arm 4" in same["per_arm"]["full"]["reason"]

    over = by[(rr.STUCK_ID, OVERLAPPED["onset"])]
    assert over["per_arm"]["full"]["kind"] == "overlapped_not_true"
    assert "2026-03-03T03:00:00+00:00 to 2026-03-03T08:00:00+00:00: false by S2" in over["per_arm"]["full"]["reason"]

    # another binding's true episode over the span does not count as overlap
    other = by[(rr.STUCK_ID, OTHER_BINDING_ONLY["onset"])]
    assert {other["per_arm"][a]["kind"] for a in other["arms"]} == {"lost"}
    assert other["arms"] == list(rr.ARMS)


def test_every_not_true_entry_has_a_reason() -> None:
    before, _, current = _three()
    out = rf.not_true_now(before, current)
    assert len(out) == 4
    for e in out:
        assert e["arms"] and set(e["per_arm"]) == set(e["arms"]), e
        assert e["arms"] == [a for a in rr.ARMS if a in e["arms"]]
        for arm in e["arms"]:
            assert e["per_arm"][arm]["kind"] in rf.KINDS
            assert isinstance(e["per_arm"][arm]["reason"], str) and e["per_arm"][arm]["reason"].strip()
    # a lost episode missing from the current true_lost still gets a (flagged) reason
    other = next(e for e in out if e["onset"] == OTHER_BINDING_ONLY["onset"])
    assert other["per_arm"]["no_config"]["reason"].startswith("UNEXPECTED")
    # a note is taken by note key and changes nothing else
    key = rdc.note_key(rr.STUCK_ID, STUCK_B, LOST["onset"])
    noted = rf.not_true_now(before, current, notes={key: "read"})
    assert [e["note"] for e in noted if e["onset"] == LOST["onset"]] == ["read"]
    assert [{k: v for k, v in e.items() if k != "note"} for e in noted] == [
        {k: v for k, v in e.items() if k != "note"} for e in out]


def test_success_reads_the_baseline_from_the_before_report() -> None:
    before, _, current = _three()
    not_true = rf.not_true_now(before, current)
    s = rf.success(before, current, not_true)
    assert list(s) == list(rr.ARMS)
    full = s["full"]
    # before: 5 stuck true, 1 false; full now: 2 true, 2 false; 4 listed entries, all with a reason
    assert (full["false_before"], full["true_before"], full["false_now"], full["true_now"]) == (1, 5, 2, 2)
    assert (full["not_true_now"], full["with_reason"]) == (4, 4)
    assert full["false_ok"] is False and full["true_ok"] is True and full["met"] is False
    assert s["no_config"]["true_now"] == 3 and s["no_config"]["not_true_now"] == 3

    # the baseline is read from before['counts']: raise its false count and false_ok turns
    raised = copy.deepcopy(before)
    for row in raised["counts"]:
        if row["detector"] == rr.STUCK_ID and row["mode"] == "shadow":
            row["false"] += 1
            row["total"] += 1
    s2 = rf.success(raised, current, not_true)["full"]
    assert s2["false_before"] == 2 and s2["false_ok"] is True and s2["true_ok"] is True and s2["met"] is True

    # true_ok is False when true_now is below true_before minus the listed entries
    fewer = [e for e in not_true if e["onset"] not in (LOST["onset"], OTHER_BINDING_ONLY["onset"])]
    s3 = rf.success(raised, current, fewer)["full"]
    assert (s3["not_true_now"], s3["with_reason"]) == (2, 2)
    assert s3["true_ok"] is False and s3["false_ok"] is True and s3["met"] is False


def test_followup_is_deterministic_and_holds_no_level() -> None:
    before, previous, current = _three()
    a = rf.build_followup(before, previous, current, PATHS)
    b = rf.build_followup(copy.deepcopy(before), copy.deepcopy(previous), copy.deepcopy(current), dict(PATHS))
    assert a == b
    assert json.dumps(a, indent=1) == json.dumps(b, indent=1)
    assert list(a) == list(rf.FOLLOWUP_KEYS)
    keys = _all_keys(a)
    for k in ("run_started_utc", "duration_seconds", "hostname", "measures"):
        assert k not in keys, k
    assert rr.forbidden_keys(a) == []
    assert a["meta"]["paths"] == PATHS
    assert a["meta"]["commits"] == {"before": "r1", "previous": "p", "current": "c"}
    assert a["meta"]["comparable"] is True
    assert rr.LIMIT_NEIGHBOUR_DAYS in a["meta"]["limits"] and rf.LIMIT_SUCCESS_REASON in a["meta"]["limits"]
    assert sum(rr.LIMIT_CODE_DEFAULT in x for x in a["meta"]["limits"]) == 2
    assert a["not_true_now"] and a["success"]["full"]["true_before"] == 5

    planted = copy.deepcopy(before)
    planted["counts"][0]["dark_level"] = 3.0
    with pytest.raises(RuntimeError, match="dark_level"):
        rf.build_followup(planted, previous, current, PATHS)


def test_markdown_has_the_seven_parts_in_order() -> None:
    before, previous, current = _three()
    md = rf.render_followup(rf.build_followup(before, previous, current, PATHS))
    marks = [
        "config_source: previous code default, current code default", "stuck_season_ignored:",
        "pair_unchanged_vs_previous: yes",
        ("| arm | false REAL-1 | false now | false_ok | true REAL-1 | true now | not true now | with reason | "
        "true_ok | met |"),
        "| arm | detector | mode | true prev | true now |",
        "REAL-1 true episodes not true now, stuck_tolerant",
        "REAL-1 true episodes not true now, pair_air_canopy",
        "How to run with the greenhouse's saved config",
        "## Limits",
    ]
    pos = [md.index(m) for m in marks]
    assert pos == sorted(pos)
    assert md.startswith("config_source:")
    assert "not the greenhouse's saved config" in md.splitlines()[0]
    assert "| full | 1 | 2 | no | 5 | 2 | 4 | 4 | yes | no |" in md
    assert md.index("| REAL-1 | stuck_tolerant | shadow |") < md.index("| no_config | stuck_tolerant | shadow |")
    assert md.index("| REAL-1 | pair_air_canopy | alert |") < md.index("| no_config | pair_air_canopy | alert |")
    assert md.index("| no_config | stuck_tolerant |") < md.index("| REAL-1 | pair_air_canopy |")
    # one row when all listed arms agree, one per differing arm otherwise
    assert f"| {LOST['onset']} | 6.00 | no_config, day_window_only, season_map_only, full | lost |" in md
    part6 = md[md.index("How to run"):md.index("## Limits")]
    assert "operational_config" in part6 and "sources" in part6
    assert "run_real_data_recheck" in part6 and "run_recheck_followup" in part6
    assert "REAL_CHECK_OPERATIONAL_CONFIG" in part6
    assert "| none |" in md[md.index("pair_air_canopy\n"):md.index("How to run")]
    # documents differ: not compared
    other = copy.deepcopy(current)
    other["meta"]["config_source"] = "file"
    md2 = rf.render_followup(rf.build_followup(before, previous, other, PATHS))
    assert "pair_unchanged_vs_previous: not compared: other document" in md2
    assert "comparable: no" in md2.splitlines()[0]


# ---------------------------------------------------------------------------
# the CLI
# ---------------------------------------------------------------------------


def _write(path: Path, obj: dict) -> Path:
    path.write_text(json.dumps(obj))
    return path


def test_run_stops_when_the_tenant_hashes_differ(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    before, previous, current = _three()
    b = _write(tmp_path / "b.json", before)
    p = _write(tmp_path / "p.json", previous)
    bad = copy.deepcopy(current)
    bad["meta"]["tenant"]["sha256"] = "other"
    c_bad = _write(tmp_path / "c_bad.json", bad)
    out = tmp_path / "out" / "f.json"
    assert run_mod.main(["--current", str(c_bad), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 3
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "tenant sha256" in err[0]
    assert not out.exists() and not out.with_suffix(".md").exists()
    assert not out.parent.exists()

    # equal hashes: both files written, the JSON is build_followup's
    c = _write(tmp_path / "c.json", current)
    assert run_mod.main(["--current", str(c), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 0
    expected = rf.build_followup(before, previous, current, {"before": str(b), "previous": str(p), "current": str(c)})
    assert out.read_text() == json.dumps(expected, indent=1, ensure_ascii=False) + "\n"
    assert out.with_suffix(".md").read_text() == rf.render_followup(expected)


def test_followup_run_stops_when_a_tenant_hash_is_missing(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    # the helper: a missing hash or unequal hashes block, three equal hashes do not
    assert run_mod.tenants_differ({"a": None, "b": None, "c": None}) is True
    assert run_mod.tenants_differ({"a": "f00", "b": None, "c": "f00"}) is True
    assert run_mod.tenants_differ({"a": "f00", "b": "f01", "c": "f00"}) is True
    assert run_mod.tenants_differ({"a": "f00", "b": "f00", "c": "f00"}) is False
    before, previous, current = _three()

    def without_hash(report: dict) -> dict:
        r = copy.deepcopy(report)
        del r["meta"]["tenant"]
        return r

    cases = {
        "all": (without_hash(before), without_hash(previous), without_hash(current)),
        "one": (before, without_hash(previous), current),
    }
    for name, (b_rep, p_rep, c_rep) in cases.items():
        b = _write(tmp_path / f"b_{name}.json", b_rep)
        p = _write(tmp_path / f"p_{name}.json", p_rep)
        c = _write(tmp_path / f"c_{name}.json", c_rep)
        out = tmp_path / f"out_{name}" / "f.json"
        assert run_mod.main(["--current", str(c), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 3
        err = capsys.readouterr().err.strip().splitlines()
        assert len(err) == 1 and err[0].startswith("blocked: the tenant sha256"), (name, err)
        assert not out.exists() and not out.with_suffix(".md").exists(), name
        assert not out.parent.exists(), name


# ---------------------------------------------------------------------------
# the committed files
# ---------------------------------------------------------------------------


def _load(path: Path) -> dict:
    assert path.is_file(), f"{path} must be committed"
    return json.loads(path.read_text(encoding="utf-8"))


def test_committed_ctx7_recheck_is_complete() -> None:
    rep = _load(CTX7)
    real1_report = _load(REAL1)
    assert set(rep) == set(rr.REPORT_KEYS)
    assert list(rep["arms"]) == list(rr.ARMS)
    assert rep["meta"]["config_source"] == "code default"
    assert rep["meta"]["tenant"]["sha256"] == real1_report["meta"]["tenant"]["sha256"]
    assert rep["meta"]["before"]["commit"] == real1_report["meta"]["commit"]
    for arm in rr.ARMS:
        a = rep["arms"][arm]
        assert a["episodes"], arm
        assert a["counts"] == rdc.tally(a["episodes"]), arm
        assert {b["detector_id"] for b in a["bindings"]} == set(rr.DETECTOR_IDS), arm
    assert rr.forbidden_keys(rep) == []


def _reproduce(current_path: Path, followup_path: Path) -> None:
    before, previous, current = _load(REAL1), _load(PREVIOUS), _load(current_path)
    paths = {side: run_mod.repo_relative(p) for side, p in
             (("before", REAL1), ("previous", PREVIOUS), ("current", current_path))}
    assert paths["current"] == f"tests/research/results/{current_path.name}"
    followup = rf.build_followup(before, previous, current, paths)
    assert followup_path.read_text(encoding="utf-8") == json.dumps(followup, indent=1, ensure_ascii=False) + "\n"
    assert followup_path.with_suffix(".md").read_text(encoding="utf-8") == rf.render_followup(followup)


def test_committed_followup_is_reproducible() -> None:
    _reproduce(CTX7, CTX7_FOLLOWUP)
    assert SAVED.is_file() == SAVED_FOLLOWUP.is_file()
    if SAVED.is_file():
        _reproduce(SAVED, SAVED_FOLLOWUP)


def test_committed_followup_explains_every_not_true_episode() -> None:
    real1_report, current, followup = _load(REAL1), _load(CTX7), _load(CTX7_FOLLOWUP)
    entries = followup["not_true_now"]
    for e in entries:
        assert e["arms"], e
        for arm in e["arms"]:
            assert e["per_arm"][arm]["kind"] in ("lost", "same_span_verdict_changed", "overlapped_not_true"), e
            assert str(e["per_arm"][arm]["reason"]).strip(), e

    def overlaps(a: dict, b: dict) -> bool:
        return (a["detector"] == b["detector"] and a["binding_key"] == b["binding_key"]
                and rdc.utc(a["onset"]) <= rdc.utc(b["end"]) and rdc.utc(b["onset"]) <= rdc.utc(a["end"]))

    trues = [e for e in real1_report["episodes"] if e["verdict"] == "true"]
    assert trues
    for arm in rr.ARMS:
        now_true = [x for x in current["arms"][arm]["episodes"] if x["verdict"] == "true"]
        for det in rr.DETECTOR_IDS:
            expected = {(e["binding_key"], e["onset"]) for e in trues
                        if e["detector"] == det and not any(overlaps(e, x) for x in now_true)}
            listed = {(e["binding_key"], e["onset"]) for e in entries if e["detector"] == det and arm in e["arms"]}
            assert listed == expected, (arm, det)
