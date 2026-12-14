"""SN-5: stuck_tolerant noise per channel and true episodes kept (ADR-061 section 6). No tenant file needed."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src import config
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_stuck_noise_check as run_mod
from tests.research.product import stuck_noise_check as snc
from tests.research.product.run_recheck_followup import repo_relative

RESULTS = Path(__file__).resolve().parents[1] / "results"
REAL1 = RESULTS / "real_data_check.json"
CTX7 = RESULTS / "real_data_recheck_ctx7.json"
HEATING_REST = RESULTS / "real_data_recheck_heating_rest.json"

HUM = "humidity"          # named like air moisture, declared as air temperature: no minimum
RH = "rh_probe"           # another name, declared relative_humidity: the table's minimum
HD = "hd"                 # declared humidity_deficit
PIPE = "pipe"             # declared pipe_temperature: no minimum
ONLY_NOW = "co2_x"        # a stuck key only current has, not in REAL-1's inventory
ONLY_REF = "temp_ref"     # a stuck key only reference ref_b has

FIXED_TABLE = {"relative_humidity": 4.0, "humidity_deficit": 4.0}
PATHS = {"before": "b.json", "ref_a": "a.json", "ref_b": "rb.json", "current": "c.json"}

CHANNELS = [
    {"channel_key": HUM, "role": "indoor_sensor", "quantity": "air_temperature"},
    {"channel_key": RH, "role": "indoor_sensor", "quantity": "relative_humidity"},
    {"channel_key": HD, "role": "indoor_sensor", "quantity": "humidity_deficit"},
    {"channel_key": PIPE, "role": "heating_circuit", "quantity": "pipe_temperature"},
    {"channel_key": "wind", "role": "exogenous_weather", "quantity": None},
]


def ep(binding: str, day: int, start: str = "06:00", end: str = "12:00", verdict: str = "true",
       mode: str = "shadow", detector: str = rr.STUCK_ID, position: str = "inside") -> dict:
    h0, m0 = (int(x) for x in start.split(":"))
    h1, m1 = (int(x) for x in end.split(":"))
    d = f"2026-03-{day:02d}"
    return {"detector": detector, "binding_key": binding, "channels": binding.split("|"), "mode": mode,
            "onset": f"{d}T{start}:00+00:00", "end": f"{d}T{end}:00+00:00",
            "duration_hours": round((h1 * 60 + m1 - h0 * 60 - m0) / 60.0, 6),
            "measures": {"flat_ratio": 0.1, "coverage": 1.0, "same_level_episodes": 0, "level_position": position},
            "verdict": verdict, "rule": {"true": "S6", "false": "S3", "unclear": "S7"}[verdict], "reason": "r",
            "note": ""}


# REAL-1: five true episodes, four false, one unclear, and one pair episode that is never read.
B_RH_TRUE = ep(RH, 1, "06:00", "09:00")                       # 3 h, covered
B_RH_LONG_TRUE = ep(RH, 2, "06:00", "12:00")                  # 6 h, not covered: not shorter than 4 h
B_PIPE_TRUE = ep(PIPE, 3, "06:00", "08:00")                   # not covered, no minimum
B_HUM_TRUE = ep(HUM, 4, "06:00", "12:00")                     # covered
B_HD_TRUE = ep(HD, 11, "01:00", "03:00", position="at_min")   # 2 h, not covered: shorter than 4 h
B_RH_FALSE = ep(RH, 5, verdict="false")
B_PIPE_FALSE_1 = ep(PIPE, 6, verdict="false")
B_PIPE_FALSE_2 = ep(PIPE, 7, verdict="false")
B_HUM_FALSE = ep(HUM, 13, verdict="false")
B_HD_UNCLEAR = ep(HD, 8, verdict="unclear")
B_PAIR = ep(f"{HUM}|{PIPE}", 1, verdict="false", detector=rr.PAIR_ID, mode="alert")
BEFORE_EPS = [B_RH_TRUE, B_RH_LONG_TRUE, B_PIPE_TRUE, B_HUM_TRUE, B_HD_TRUE, B_RH_FALSE, B_PIPE_FALSE_1,
              B_PIPE_FALSE_2, B_HUM_FALSE, B_HD_UNCLEAR, B_PAIR]

# ref_a: its own true episodes differ from REAL-1's (one shared, one of its own).
R_PIPE_TRUE = ep(PIPE, 9, "06:00", "10:00")
REF_A_EPS = [B_RH_TRUE, R_PIPE_TRUE, B_PIPE_FALSE_1, B_RH_FALSE]
# ref_b: one true episode nobody covers, three false.
R_HD_TRUE = ep(HD, 10, "06:00", "12:00")
R_TEMP_FALSE = ep(ONLY_REF, 12, verdict="false")
REF_B_EPS = [R_HD_TRUE, B_PIPE_FALSE_1, B_PIPE_FALSE_2, R_TEMP_FALSE]

# current
C_COVER_RH = ep(RH, 1, "08:00", "10:00", verdict="false")            # covers B_RH_TRUE (a false episode)
C_OTHER_BINDING = ep(PIPE, 2, "06:00", "12:00", verdict="false")     # over B_RH_LONG_TRUE, another binding
C_RH_BEFORE_ONSET = ep(RH, 2, "01:00", "05:55")                       # same binding, ends before the onset
C_COVER_PIPE9 = ep(PIPE, 9, "09:00", "11:00", mode="alert")           # covers R_PIPE_TRUE only
C_COVER_HUM = ep(HUM, 4, "11:00", "13:00", verdict="unclear")        # covers B_HUM_TRUE
C_PIPE_FALSE = ep(PIPE, 6, verdict="false")
C_PAIR = ep(f"{HUM}|{PIPE}", 2, verdict="true", detector=rr.PAIR_ID, mode="alert")
CURRENT_EPS = [C_COVER_RH, C_OTHER_BINDING, C_RH_BEFORE_ONSET, C_COVER_PIPE9, C_COVER_HUM, C_PIPE_FALSE, C_PAIR]
C_EXTRA_PIPE = ep(PIPE, 14, verdict="false")                         # no_config only
C_ONLY_NOW = ep(ONLY_NOW, 15, verdict="false")                       # season_map_only only

STUCK_KEYS = sorted([HUM, RH, HD, PIPE, ONLY_NOW, ONLY_REF])


def bindings(*, new_keys: bool = True) -> list[dict]:
    rows = []
    for key, always, minimum in ((RH, True, True), (PIPE, False, False)):
        b = {"detector_id": rr.STUCK_ID, "binding_key": key, "channels": [key], "state": "shadow",
             "state_reason": "shadow: budget not yet met"}
        if new_keys:
            b.update(params_has_limit_always=always, params_has_min_duration=minimum)
        rows.append(b)
    rows.append({"detector_id": rr.PAIR_ID, "binding_key": f"{HUM}|{PIPE}", "channels": [HUM, PIPE],
                 "state": "alerting", "state_reason": "x", "params_has_limit_always": False,
                 "params_has_min_duration": False})
    return rows


def real1(episodes: list[dict], sha: str = "f00") -> dict:
    return {"meta": {"commit": "r1", "tenant": {"sha256": sha}, "run_started_utc": "2026-12-01T00:00:00+00:00",
                     "duration_seconds": 3.0},
            "channels": copy.deepcopy(CHANNELS), "counts": rdc.tally(episodes),
            "episodes": [dict(e) for e in episodes]}


def recheck(arm_episodes: dict[str, list[dict]], *, commit: str, sha: str = "f00", new_keys: bool = True) -> dict:
    return {
        "meta": {"commit": commit, "tenant": {"sha256": sha}, "config_source": "code default",
                 "run_started_utc": "2026-12-11T00:00:00+00:00", "duration_seconds": 1.0, "hostname": "h"},
        "arms": {arm: {"bindings": bindings(new_keys=new_keys), "counts": rdc.tally(eps),
                       "episodes": [dict(e) for e in eps]}
                 for arm, eps in arm_episodes.items()},
    }


def _sides(sha: str = "f00") -> tuple[dict, dict, dict]:
    before = real1(BEFORE_EPS, sha)
    refs = {
        "ref_a": recheck({arm: list(REF_A_EPS) for arm in rr.ARMS}, commit="a", sha=sha),
        "ref_b": recheck({arm: list(REF_B_EPS) for arm in rr.ARMS}, commit="b", sha=sha),
    }
    arms = {arm: list(CURRENT_EPS) for arm in rr.ARMS}
    arms["no_config"].append(C_EXTRA_PIPE)
    arms["season_map_only"].append(C_ONLY_NOW)
    current = recheck(arms, commit="c", sha=sha)
    return before, refs, current


def _counts(true: int, false: int, unclear: int) -> dict:
    return {"true": true, "false": false, "unclear": unclear, "total": true + false + unclear}


def _without(report: dict, arm: str, episode: dict) -> dict:
    r = copy.deepcopy(report)
    r["arms"][arm]["episodes"] = [e for e in r["arms"][arm]["episodes"] if e != episode]
    return r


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


@pytest.fixture
def fixed_table(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "SITE_STUCK_MIN_DURATION_HOURS", dict(FIXED_TABLE))


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------


def test_min_duration_comes_from_the_quantity_and_the_config_table(monkeypatch: pytest.MonkeyPatch) -> None:
    before, _, _ = _sides()
    table = config.SITE_STUCK_MIN_DURATION_HOURS
    assert table.get("humidity_deficit") is not None, "the ADR-061 D2 table must hold humidity_deficit"
    got = snc.min_duration_by_key(before)
    assert list(got) == [c["channel_key"] for c in CHANNELS]
    # named humidity but declared air temperature: no minimum; another name declared a quantity: the table's row, if any
    assert got[HUM] is None
    assert got[RH] == table.get("relative_humidity")
    assert got[HD] == table["humidity_deficit"]
    assert got[PIPE] is None and got["wind"] is None

    monkeypatch.setattr(config, "SITE_STUCK_MIN_DURATION_HOURS", {"relative_humidity": 7.5})
    patched = snc.min_duration_by_key(before)
    assert patched[RH] == 7.5
    assert patched[HD] is None and patched[HUM] is None
    monkeypatch.setattr(config, "SITE_STUCK_MIN_DURATION_HOURS", {})
    assert set(snc.min_duration_by_key(before).values()) == {None}


def test_channel_table_lists_every_side_arm_and_stuck_channel() -> None:
    before, refs, current = _sides()
    assert snc.stuck_keys(before, refs, current) == STUCK_KEYS
    rows = snc.channel_table(before, refs, current)
    assert [r["binding_key"] for r in rows] == STUCK_KEYS
    by_key = {r["binding_key"]: r for r in rows}
    for r in rows:
        assert list(r["arms"]) == list(rr.ARMS), r["binding_key"]
        for arm in rr.ARMS:
            assert list(r["arms"][arm]["references"]) == ["ref_a", "ref_b"]

    pipe = by_key[PIPE]
    assert pipe["before"] == _counts(1, 2, 0)
    for arm in rr.ARMS:
        assert pipe["arms"][arm]["references"] == {"ref_a": _counts(1, 1, 0), "ref_b": _counts(0, 2, 0)}, arm
    assert pipe["arms"]["no_config"]["current"] == _counts(1, 3, 0)
    for arm in rr.ARMS[1:]:
        assert pipe["arms"][arm]["current"] == _counts(1, 2, 0), arm

    assert by_key[RH]["before"] == _counts(2, 1, 0)
    assert by_key[HD]["before"] == _counts(1, 0, 1)
    assert by_key[HD]["arms"]["full"]["references"]["ref_b"] == _counts(1, 0, 0)
    # a key only one side holds is listed with zeros elsewhere
    only_now = by_key[ONLY_NOW]
    assert only_now["before"] == _counts(0, 0, 0)
    assert only_now["arms"]["season_map_only"]["current"] == _counts(0, 1, 0)
    assert only_now["arms"]["full"]["current"] == _counts(0, 0, 0)
    only_ref = by_key[ONLY_REF]
    assert only_ref["arms"]["full"]["references"] == {"ref_a": _counts(0, 0, 0), "ref_b": _counts(0, 1, 0)}
    assert only_ref["arms"]["full"]["current"] == _counts(0, 0, 0)
    # the pair detector is never read
    assert f"{HUM}|{PIPE}" not in by_key


def test_true_kept_counts_overlap_by_binding_and_span_for_every_side(fixed_table: None) -> None:
    before, refs, current = _sides()
    kept = snc.true_kept(before, refs, current)
    assert list(kept) == list(rr.ARMS)
    for arm in rr.ARMS:
        assert list(kept[arm]) == ["before", "ref_a", "ref_b"], arm
        b = kept[arm]["before"]
        # REAL-1's own five true episodes; B_RH_TRUE and B_HUM_TRUE covered. B_RH_LONG_TRUE has an episode of
        # another binding over it and one of its binding that ends before its onset: not covered
        assert b["true"] == 5, arm
        assert b["covered"] == 2, arm
        assert list(b["by_channel"]) == STUCK_KEYS
        assert b["by_channel"][RH] == {"true": 2, "covered": 1}, arm
        assert b["by_channel"][HUM] == {"true": 1, "covered": 1}, arm
        assert b["by_channel"][PIPE] == {"true": 1, "covered": 0}, arm
        assert b["by_channel"][HD] == {"true": 1, "covered": 0}, arm
        assert b["by_channel"][ONLY_NOW] == {"true": 0, "covered": 0}, arm
        assert [(e["binding_key"], e["onset"]) for e in b["not_covered"]] == [
            (HD, B_HD_TRUE["onset"]), (PIPE, B_PIPE_TRUE["onset"]), (RH, B_RH_LONG_TRUE["onset"])]
        # ref_a is counted from its own true episodes, not REAL-1's: R_PIPE_TRUE is covered by an alert episode
        a = kept[arm]["ref_a"]
        assert (a["true"], a["covered"]) == (2, 2), arm
        assert a["by_channel"][PIPE] == {"true": 1, "covered": 1}, arm
        assert a["by_channel"][RH] == {"true": 1, "covered": 1}, arm
        assert a["not_covered"] == [], arm
        rb = kept[arm]["ref_b"]
        assert (rb["true"], rb["covered"]) == (1, 0), arm
        assert rb["by_channel"][HD] == {"true": 1, "covered": 0}, arm
        assert [e["onset"] for e in rb["not_covered"]] == [R_HD_TRUE["onset"]], arm

    # a current episode of the same binding that starts at the true episode's end covers it (closed spans)
    touching = copy.deepcopy(current)
    touching["arms"]["full"]["episodes"].append(ep(PIPE, 3, "08:00", "09:00", verdict="false"))
    full = snc.true_kept(before, refs, touching)["full"]["before"]
    assert full["covered"] == 3
    assert full["by_channel"][PIPE] == {"true": 1, "covered": 1}


def test_not_covered_says_whether_the_episode_is_shorter_than_its_minimum(
    fixed_table: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    before, refs, current = _sides()
    entries = {e["binding_key"]: e for e in snc.true_kept(before, refs, current)["full"]["before"]["not_covered"]}
    assert entries[HD] == {
        "binding_key": HD, "onset": B_HD_TRUE["onset"], "end": B_HD_TRUE["end"], "duration_hours": 2.0,
        "rule": "S6", "level_position": "at_min", "min_duration_hours": 4.0, "shorter_than_min_duration": True,
    }
    assert entries[RH]["duration_hours"] == 6.0
    assert entries[RH]["min_duration_hours"] == 4.0
    assert entries[RH]["shorter_than_min_duration"] is False
    assert entries[RH]["level_position"] == "inside"
    assert entries[PIPE]["min_duration_hours"] is None
    assert entries[PIPE]["shorter_than_min_duration"] is None
    states = [e["shorter_than_min_duration"] for e in entries.values()]
    assert True in states and False in states and None in states

    # exactly the minimum is not shorter; the minimum is read from the table
    exact = real1([ep(RH, 20, "06:00", "10:00")])
    e = snc.true_kept(exact, {}, recheck({arm: [] for arm in rr.ARMS}, commit="c"))["full"]["before"]
    assert e["not_covered"][0]["shorter_than_min_duration"] is False
    monkeypatch.setitem(config.SITE_STUCK_MIN_DURATION_HOURS, "relative_humidity", 4.5)
    e = snc.true_kept(exact, {}, recheck({arm: [] for arm in rr.ARMS}, commit="c"))["full"]["before"]
    assert e["not_covered"][0]["min_duration_hours"] == 4.5
    assert e["not_covered"][0]["shorter_than_min_duration"] is True


def test_binding_states_count_alert_and_shadow_episodes() -> None:
    _, _, current = _sides()
    states = snc.binding_states(current)
    assert list(states) == list(rr.ARMS)
    for arm in rr.ARMS:
        rows = {r["binding_key"]: r for r in states[arm]}
        assert list(rows) == [RH, PIPE], arm  # the pair binding is not listed
        assert rows[RH] == {"binding_key": RH, "state": "shadow", "state_reason": "shadow: budget not yet met",
                            "params_has_limit_always": True, "params_has_min_duration": True,
                            "episodes_per_mode": {"alert": 0, "shadow": 2}}, arm
        assert rows[PIPE]["params_has_limit_always"] is False, arm
        assert rows[PIPE]["params_has_min_duration"] is False, arm
        assert rows[PIPE]["episodes_per_mode"]["alert"] == 1, arm
    assert {r["binding_key"]: r for r in states["no_config"]}[PIPE]["episodes_per_mode"]["shadow"] == 3
    assert {r["binding_key"]: r for r in states["full"]}[PIPE]["episodes_per_mode"]["shadow"] == 2

    legacy = recheck({arm: list(CURRENT_EPS) for arm in rr.ARMS}, commit="c", new_keys=False)
    for arm in rr.ARMS:
        for r in snc.binding_states(legacy)[arm]:
            assert r["params_has_limit_always"] is None, (arm, r["binding_key"])
            assert r["params_has_min_duration"] is None, (arm, r["binding_key"])
            assert r["state"] == "shadow"


def test_summary_reads_every_baseline_from_the_reports(fixed_table: None) -> None:
    before, refs, current = _sides()
    s = snc.summary(before, refs, current)
    assert list(s) == list(rr.ARMS)
    for arm in rr.ARMS:
        assert list(s[arm]) == ["before", "ref_a", "ref_b", "current", "alert_mode_episodes"], arm
        assert s[arm]["before"] == {**_counts(5, 4, 1), "covered": 2}, arm
        assert s[arm]["ref_a"] == {**_counts(2, 2, 0), "covered": 2}, arm
        assert s[arm]["ref_b"] == {**_counts(1, 3, 0), "covered": 0}, arm
        assert s[arm]["alert_mode_episodes"] == 1, arm
    assert s["full"]["current"] == _counts(2, 3, 1)
    assert s["no_config"]["current"] == _counts(2, 4, 1)

    # a reference's false count is read from that reference
    fewer = copy.deepcopy(refs)
    fewer["ref_b"] = _without(fewer["ref_b"], "full", B_PIPE_FALSE_2)
    s2 = snc.summary(before, fewer, current)
    assert s2["full"]["ref_b"]["false"] == 2
    assert s2["day_window_only"]["ref_b"]["false"] == 3
    assert s2["full"]["ref_a"]["false"] == 2

    # removing a covering current episode lowers covered
    uncovered = _without(current, "full", C_COVER_HUM)
    s3 = snc.summary(before, refs, uncovered)
    assert s3["full"]["before"]["covered"] == 1
    assert s3["no_config"]["before"]["covered"] == 2
    lost_pipe9 = _without(current, "full", C_COVER_PIPE9)
    s4 = snc.summary(before, refs, lost_pipe9)
    assert s4["full"]["ref_a"]["covered"] == 1
    assert s4["full"]["alert_mode_episodes"] == 0
    assert s4["full"]["before"]["covered"] == 2

    # REAL-1's counts are read from its episode list
    more = copy.deepcopy(before)
    more["episodes"].append(ep(HUM, 21))
    assert all(snc.summary(more, refs, current)[arm]["before"]["true"] == 6 for arm in rr.ARMS)

    with pytest.raises(ValueError, match="reserved"):
        snc.summary(before, {"current": refs["ref_a"]}, current)


def test_report_is_deterministic_and_holds_no_level(fixed_table: None) -> None:
    before, refs, current = _sides()
    a = snc.build_report(before, refs, current, PATHS)
    b = snc.build_report(copy.deepcopy(before), copy.deepcopy(refs), copy.deepcopy(current), dict(PATHS))
    assert a == b
    assert json.dumps(a, indent=1, ensure_ascii=False) == json.dumps(b, indent=1, ensure_ascii=False)
    assert list(a) == ["meta", "summary", "channel_table", "true_kept", "binding_states"]
    meta = a["meta"]
    assert meta["paths"] == PATHS and list(meta["paths"]) == ["before", "ref_a", "ref_b", "current"]
    assert meta["commits"] == {"before": "r1", "ref_a": "a", "ref_b": "b", "current": "c"}
    assert meta["config_source"] == {"before": None, "ref_a": "code default", "ref_b": "code default",
                                     "current": "code default"}
    assert meta["references"] == ["ref_a", "ref_b"]
    assert meta["min_duration_by_key"] == {HD: 4.0, HUM: None, ONLY_NOW: None, PIPE: None, RH: 4.0,
                                           ONLY_REF: None}
    assert list(meta["min_duration_by_key"]) == STUCK_KEYS
    assert meta["limits"] == [
        "the code default document is not the greenhouse's saved config",
        rr.LIMIT_NEIGHBOUR_DAYS,
        "true kept counts overlap by a current episode of the same binding, whatever that episode's verdict",
        ("the minimum duration of ADR-061 D2 was chosen on this tenant file, so this measurement is in-sample "
         "for it"),
        "a moisture probe stuck at exactly its physical limit is not flagged by stuck_tolerant since ADR-061 D1",
        "the figures are reported; whether the trade is acceptable is Eugene's judgement",
    ]
    assert a["summary"] == snc.summary(before, refs, current)
    assert a["channel_table"] == snc.channel_table(before, refs, current)
    assert a["true_kept"] == snc.true_kept(before, refs, current)
    assert a["binding_states"] == snc.binding_states(current)
    keys = _all_keys(a)
    for k in ("run_started_utc", "duration_seconds", "hostname"):
        assert k not in keys, k
    text = json.dumps(a)
    for word in ("2026-12-01T00:00:00", "2026-12-11T00:00:00"):
        assert word not in text, word
    assert rr.forbidden_keys(a) == []

    planted = copy.deepcopy(current)
    planted["meta"]["config_source"] = {"dark_level": 3.0}
    with pytest.raises(RuntimeError, match="dark_level"):
        snc.build_report(before, refs, planted, PATHS)


SUMMARY_HEADING = "## Summary per arm, stuck_tolerant (counts summed over modes)"
HEADINGS = [
    SUMMARY_HEADING,
    "## False episodes per channel, stuck_tolerant (counts summed over modes)",
    "## Channel table, stuck_tolerant (counts summed over modes)",
    "## True episodes kept now, per arm, side and channel",
    "## True episodes not covered now",
    "## Binding states now, stuck_tolerant",
    "## Limits",
]


def test_markdown_has_the_seven_parts_in_order(fixed_table: None) -> None:
    before, refs, current = _sides()
    report = snc.build_report(before, refs, current, PATHS)
    md = snc.render_report(report)
    assert md.startswith(SUMMARY_HEADING)
    assert [line for line in md.splitlines() if line.startswith("#")] == HEADINGS
    parts = md.split("\n## ")
    assert len(parts) == 7
    summary_p, false_p, table_p, kept_p, not_cov_p, states_p, limits_p = parts

    assert "| full | REAL-1 | 5 | 4 | 1 | 10 | 2 | |" in summary_p
    assert "| full | ref_a | 2 | 2 | 0 | 4 | 2 | |" in summary_p
    assert "| full | ref_b | 1 | 3 | 0 | 4 | 0 | |" in summary_p
    assert "| full | now | 2 | 3 | 1 | 6 | | 1 |" in summary_p
    assert "| no_config | now | 2 | 4 | 1 | 7 | | 1 |" in summary_p

    assert "| channel | arm | REAL-1 | ref_a | ref_b | now |" in false_p
    assert f"| {PIPE} | no_config | 2 | 1 | 2 | 3 |" in false_p
    assert f"| {PIPE} | full | 2 | 1 | 2 | 2 |" in false_p
    assert f"| {ONLY_NOW} | season_map_only | 0 | 0 | 0 | 1 |" in false_p

    assert f"| {PIPE} | | REAL-1 | 1 | 2 | 0 | 3 |" in table_p
    assert f"| {PIPE} | full | ref_b | 0 | 2 | 0 | 2 |" in table_p
    assert f"| {PIPE} | no_config | now | 1 | 3 | 0 | 4 |" in table_p

    assert "| full | REAL-1 | all | 5 | 2 |" in kept_p
    assert f"| full | REAL-1 | {RH} | 2 | 1 |" in kept_p
    assert f"| full | ref_a | {PIPE} | 1 | 1 |" in kept_p

    assert (f"| full | REAL-1 | {HD} | {B_HD_TRUE['onset']} | {B_HD_TRUE['end']} | 2.0 | S6 | at_min | 4.0 | yes |"
            in not_cov_p)
    assert (f"| full | REAL-1 | {PIPE} | {B_PIPE_TRUE['onset']} | {B_PIPE_TRUE['end']} | 2.0 | S6 | inside | "
            "null | null |") in not_cov_p
    assert "| full | ref_a | none | | | | | | | |" in not_cov_p

    assert f"| full | {RH} | shadow | shadow: budget not yet met | yes | yes | 0 | 2 |" in states_p
    assert f"| no_config | {PIPE} | shadow | shadow: budget not yet met | no | no | 1 | 3 |" in states_p

    limit_lines = [line for line in limits_p.splitlines() if line.startswith("- ")]
    assert limit_lines == [f"- {x}" for x in report["meta"]["limits"]]
    assert md.rstrip().endswith(report["meta"]["limits"][-1])
    lower = md.lower()
    assert "recommend" not in lower and "conclusion" not in lower


# ---------------------------------------------------------------------------
# the CLI
# ---------------------------------------------------------------------------


def _write(path: Path, obj: dict) -> Path:
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _files(tmp_path: Path, sha: str = "f00", current_sha: str | None = None) -> dict[str, Path]:
    before, refs, current = _sides(sha)
    if current_sha is not None:
        current["meta"]["tenant"]["sha256"] = current_sha
    files = {"before": _write(tmp_path / "b.json", before), "current": _write(tmp_path / "c.json", current)}
    for name, rep in refs.items():
        files[name] = _write(tmp_path / f"{name}.json", rep)
    return files


def test_run_stops_when_the_tenant_hashes_differ(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  capsys: pytest.CaptureFixture) -> None:
    files = _files(tmp_path, current_sha="other")
    monkeypatch.setattr(run_mod, "DEFAULT_REFERENCES", (("ref_a", files["ref_a"]), ("ref_b", files["ref_b"])))
    out = tmp_path / "out" / "s.json"
    argv = ["--current", str(files["current"]), "--before", str(files["before"]), "--out", str(out)]
    assert run_mod.main(argv) == 3
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "tenant sha256" in err[0]
    assert not out.parent.exists()

    # a missing hash also stops
    missing = json.loads(files["ref_b"].read_text())
    missing["meta"].pop("tenant")
    _write(files["ref_b"], missing)
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    files_ok = _files(ok_dir)
    monkeypatch.setattr(run_mod, "DEFAULT_REFERENCES", (("ref_a", files_ok["ref_a"]), ("ref_b", files["ref_b"])))
    argv = ["--current", str(files_ok["current"]), "--before", str(files_ok["before"]), "--out", str(out)]
    assert run_mod.main(argv) == 3
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    assert not out.parent.exists()

    # equal hashes: both files written, the JSON is build_report's
    monkeypatch.setattr(run_mod, "DEFAULT_REFERENCES", (("ref_a", files_ok["ref_a"]), ("ref_b", files_ok["ref_b"])))
    assert run_mod.main(argv) == 0
    before, refs, current = _sides()
    expected = snc.build_report(before, refs, current, {k: str(files_ok[k]) for k in PATHS})
    assert out.read_text(encoding="utf-8") == json.dumps(expected, indent=1, ensure_ascii=False) + "\n"
    assert out.with_suffix(".md").read_text(encoding="utf-8") == snc.render_report(expected)


def test_run_appends_given_references_after_the_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert [(n, repo_relative(p)) for n, p in run_mod.DEFAULT_REFERENCES] == [
        ("ctx7", "tests/research/results/real_data_recheck_ctx7.json"),
        ("heating_rest", "tests/research/results/real_data_recheck_heating_rest.json"),
    ]
    assert repo_relative(run_mod.DEFAULT_BEFORE) == "tests/research/results/real_data_check.json"

    files = _files(tmp_path)
    monkeypatch.setattr(run_mod, "DEFAULT_REFERENCES", (("ctx7", files["ref_a"]), ("heating_rest", files["ref_b"])))
    extra = _write(tmp_path / "extra.json", json.loads(files["ref_b"].read_text()))
    more = _write(tmp_path / "more.json", json.loads(files["ref_a"].read_text()))
    out = tmp_path / "out" / "s.json"
    base = ["--current", str(files["current"]), "--before", str(files["before"]), "--out", str(out)]
    assert run_mod.main([*base, "--reference", f"zz={extra}", "--reference", f"aa={more}"]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["meta"]["references"] == ["ctx7", "heating_rest", "zz", "aa"]
    assert list(report["meta"]["paths"]) == ["before", "ctx7", "heating_rest", "zz", "aa", "current"]
    assert report["meta"]["paths"]["zz"] == str(extra)
    assert report["meta"]["paths"]["heating_rest"] == str(files["ref_b"])
    assert list(report["true_kept"]["full"]) == ["before", "ctx7", "heating_rest", "zz", "aa"]
    assert report["summary"]["full"]["zz"] == report["summary"]["full"]["heating_rest"]

    # a repeated name, a reserved name or an argument without '=' exits 2 and writes nothing
    out2 = tmp_path / "out2" / "s.json"
    base2 = ["--current", str(files["current"]), "--before", str(files["before"]), "--out", str(out2)]
    for bad in (["--reference", f"ctx7={extra}"], ["--reference", f"x={extra}", "--reference", f"x={more}"],
                ["--reference", str(extra)], ["--reference", f"current={extra}"]):
        with pytest.raises(SystemExit) as exc:
            run_mod.main([*base2, *bad])
        assert exc.value.code == 2, bad
    assert not out2.parent.exists()


# ---------------------------------------------------------------------------
# the committed files
# ---------------------------------------------------------------------------


def _load(path: Path) -> dict:
    assert path.is_file(), f"{path} must be committed"
    return json.loads(path.read_text(encoding="utf-8"))


def test_tool_reads_the_committed_heating_rest_recheck() -> None:
    before, ctx7, current = _load(REAL1), _load(CTX7), _load(HEATING_REST)
    paths = {"before": repo_relative(REAL1), "ctx7": repo_relative(CTX7), "current": repo_relative(HEATING_REST)}
    report = snc.build_report(before, {"ctx7": ctx7}, current, paths)
    assert rr.forbidden_keys(report) == []
    s = report["summary"]
    assert list(s) == list(rr.ARMS)

    real1_true = sum(1 for e in before["episodes"] if e["detector"] == rr.STUCK_ID and e["verdict"] == "true")
    assert real1_true > 0
    for arm in rr.ARMS:
        rows = [r for r in current["arms"][arm]["counts"] if r["detector"] == rr.STUCK_ID]
        assert sorted(r["mode"] for r in rows) == sorted(rr.MODES), arm
        expected = {k: sum(r[k] for r in rows) for k in ("true", "false", "unclear", "total")}
        assert expected["total"] > 0, arm
        assert s[arm]["current"] == expected, arm
        assert s[arm]["before"]["true"] == real1_true, arm
        assert s[arm]["alert_mode_episodes"] == sum(r["total"] for r in rows if r["mode"] == "alert"), arm
        assert 0 <= s[arm]["before"]["covered"] <= real1_true, arm
    md = snc.render_report(report)
    assert [line for line in md.splitlines() if line.startswith("#")] == HEADINGS
