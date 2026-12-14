"""HR-2: the real-data recheck after the heating-rest rule (ADR-055 4.6). No tenant file needed."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.research.product import heating_rest_check as hrc
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import recheck_followup as rf
from tests.research.product import run_heating_rest_check as run_mod
from tests.research.product.run_recheck_followup import repo_relative

RESULTS = Path(__file__).resolve().parents[1] / "results"
REAL1 = RESULTS / "real_data_check.json"
CTX7 = RESULTS / "real_data_recheck_ctx7.json"
HEATING_REST = RESULTS / "real_data_recheck_heating_rest.json"
HEATING_REST_FOLLOWUP = RESULTS / "real_data_recheck_heating_rest_followup.json"
CHECK = RESULTS / "heating_rest_check.json"
PATHS = {"before": "b.json", "previous": "p.json", "current": "c.json"}

PIPE = "circuit_a"                    # a pipe declared under a name without "pipe"
NOT_PIPE = "measured_pipe_9_temp"     # named like a pipe, declared as air temperature
HUM = "humidity"
OTHER = "temperature"


def ep(binding: str, day: str, start: str = "06:00", end: str = "12:00", verdict: str = "true",
       detector: str = rr.STUCK_ID, mode: str = "shadow") -> dict:
    return {"detector": detector, "binding_key": binding, "channels": binding.split("|"), "mode": mode,
            "onset": f"{day}T{start}:00+00:00", "end": f"{day}T{end}:00+00:00", "duration_hours": 6.0,
            "measures": {"flat_ratio": 0.1, "coverage": 1.0, "same_level_episodes": 0, "level_position": "inside"},
            "verdict": verdict, "rule": {"true": "S6", "false": "S3", "unclear": "S7"}[verdict], "reason": "r",
            "note": ""}


CHANNELS = [
    {"channel_key": HUM, "role": "indoor_sensor", "quantity": "relative_humidity"},
    {"channel_key": NOT_PIPE, "role": "indoor_sensor", "quantity": "air_temperature"},
    {"channel_key": "heat_water", "role": "heating_circuit", "quantity": "water_temperature"},
    {"channel_key": PIPE, "role": "heating_circuit", "quantity": "pipe_temperature"},
]

PIPE_TRUE = ep(PIPE, "2026-03-01")
PIPE_FALSE_1 = ep(PIPE, "2026-03-02", verdict="false")
PIPE_FALSE_2 = ep(PIPE, "2026-03-03", verdict="false")
PIPE_UNCLEAR = ep(PIPE, "2026-03-04", verdict="unclear")
HUM_TRUE = ep(HUM, "2026-03-05")
NOT_PIPE_FALSE = ep(NOT_PIPE, "2026-03-06", verdict="false")
PAIR_ON_PIPE = ep(f"{OTHER}|{PIPE}", "2026-03-01", verdict="false", detector=rr.PAIR_ID, mode="alert")

BEFORE_EPS = [PIPE_TRUE, PIPE_FALSE_1, PIPE_FALSE_2, PIPE_UNCLEAR, HUM_TRUE, NOT_PIPE_FALSE, PAIR_ON_PIPE]

# Current episodes: one pipe episode (false) overlapping PIPE_TRUE; over HUM_TRUE only an episode of another
# binding and a humidity episode that ends before HUM_TRUE's onset.
COVER_PIPE = ep(PIPE, "2026-03-01", "10:00", "15:00", verdict="false")
OTHER_OVER_HUM = ep(OTHER, "2026-03-05", "07:00", "11:00")
HUM_BEFORE_ONSET = ep(HUM, "2026-03-05", "01:00", "05:55")
COVER_HUM = ep(HUM, "2026-03-05", "11:00", "13:00", verdict="unclear")
EXTRA_PIPE_TRUE = ep(PIPE, "2026-03-10")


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


def real1(episodes: list[dict], sha: str = "f00") -> dict:
    return {"meta": {"commit": "r1", "tenant": {"sha256": sha}, "run_started_utc": "2026-12-01T00:00:00+00:00",
                     "duration_seconds": 3.0},
            "channels": copy.deepcopy(CHANNELS), "counts": rdc.tally(episodes),
            "episodes": [dict(e) for e in episodes]}


def recheck(arm_episodes: dict[str, list[dict]], *, commit: str, sha: str = "f00") -> dict:
    return {
        "meta": {"commit": commit, "tenant": {"sha256": sha}, "config_source": "code default",
                 "run_started_utc": "2026-12-11T00:00:00+00:00", "duration_seconds": 1.0, "hostname": "h"},
        "arms": {arm: {"counts": rdc.tally(eps), "episodes": [dict(e) for e in eps]}
                 for arm, eps in arm_episodes.items()},
    }


def _three(cover_hum: bool = False) -> tuple[dict, dict, dict]:
    before = real1(BEFORE_EPS)
    previous = recheck({arm: list(BEFORE_EPS) for arm in rr.ARMS}, commit="p")
    current_eps = [COVER_PIPE, OTHER_OVER_HUM, HUM_BEFORE_ONSET, NOT_PIPE_FALSE, PAIR_ON_PIPE]
    if cover_hum:
        current_eps.append(COVER_HUM)
    arms = {arm: list(current_eps) for arm in rr.ARMS}
    arms["no_config"] = arms["no_config"] + [EXTRA_PIPE_TRUE]
    current = recheck(arms, commit="c")
    return before, previous, current


def _counts(true: int, false: int, unclear: int) -> dict:
    return {"true": true, "false": false, "unclear": unclear, "total": true + false + unclear}


def _entry(e: dict) -> dict:
    return {k: e[k] for k in ("detector", "binding_key", "onset", "end", "duration_hours", "rule")}


# ---------------------------------------------------------------------------
# pure functions
# ---------------------------------------------------------------------------


def test_pipe_keys_come_from_role_and_quantity() -> None:
    before, _, _ = _three()
    assert hrc.pipe_keys(before) == [PIPE]
    # a channel named like a pipe but declared otherwise is not a pipe key, a pipe under another name is
    assert NOT_PIPE not in hrc.pipe_keys(before)
    renamed = copy.deepcopy(before)
    renamed["channels"].append({"channel_key": "loop_b", "role": "heating_circuit", "quantity": "pipe_temperature"})
    assert hrc.pipe_keys(renamed) == [PIPE, "loop_b"]
    declared_off = copy.deepcopy(before)
    declared_off["channels"][-1]["quantity"] = "water_temperature"
    assert hrc.pipe_keys(declared_off) == []


def test_channel_table_lists_every_arm_and_pipe_channel() -> None:
    before, previous, current = _three()
    before["channels"].append({"channel_key": "loop_b", "role": "heating_circuit", "quantity": "pipe_temperature"})
    rows = hrc.channel_table(before, previous, current)
    assert [r["binding_key"] for r in rows] == [PIPE, "loop_b"]
    pipe = rows[0]
    assert pipe["before"] == _counts(1, 2, 1)
    assert list(pipe["arms"]) == list(rr.ARMS)
    for arm in rr.ARMS:
        assert pipe["arms"][arm]["previous"] == _counts(1, 2, 1), arm
    assert pipe["arms"]["no_config"]["current"] == _counts(1, 1, 0)
    for arm in rr.ARMS[1:]:
        assert pipe["arms"][arm]["current"] == _counts(0, 1, 0), arm
    empty = rows[1]
    assert empty["before"] == _counts(0, 0, 0)
    assert all(empty["arms"][arm] == {"previous": _counts(0, 0, 0), "current": _counts(0, 0, 0)}
               for arm in rr.ARMS)


def test_true_coverage_counts_overlap_by_binding_and_span() -> None:
    before, _, current = _three()
    cov = hrc.true_coverage(before, current)
    assert list(cov) == list(rr.ARMS)
    for arm in rr.ARMS:
        c = cov[arm]
        # PIPE_TRUE is covered by a pipe episode (any verdict); HUM_TRUE only by another binding or an episode
        # ending before its onset, so it is not covered
        assert c["true_before"] == 2, arm
        assert c["covered"] == 1, arm
        assert c["not_covered"] == [_entry(HUM_TRUE)], arm
        assert c["pipe"] == {"true_before": 1, "covered": 1, "not_covered": []}, arm

    _, _, covered = _three(cover_hum=True)
    assert all(hrc.true_coverage(before, covered)[arm]["covered"] == 2 for arm in rr.ARMS)

    lost_pipe = copy.deepcopy(current)
    lost_pipe["arms"]["full"]["episodes"] = [e for e in lost_pipe["arms"]["full"]["episodes"] if e != COVER_PIPE]
    full = hrc.true_coverage(before, lost_pipe)["full"]
    assert full["covered"] == 0
    assert full["pipe"] == {"true_before": 1, "covered": 0, "not_covered": [_entry(PIPE_TRUE)]}


def test_summary_reads_the_baselines_from_the_reports() -> None:
    before, previous, current = _three(cover_hum=True)
    s = hrc.summary(before, previous, current)
    assert list(s) == list(rr.ARMS)
    for arm in rr.ARMS:
        assert set(s[arm]) == set(hrc.SUMMARY_KEYS)
        assert s[arm]["pipe_false_previous"] == 2, arm
        assert s[arm]["pipe_false_now"] == 1, arm
        assert s[arm]["pipe_false_dropped"] is True, arm
        assert s[arm]["pipe_true_previous"] == 1, arm
        assert s[arm]["stuck_true_before"] == 2, arm
        assert s[arm]["stuck_true_covered"] == 2, arm
        assert s[arm]["all_true_covered"] is True, arm
    assert s["no_config"]["pipe_true_now"] == 1
    assert s["full"]["pipe_true_now"] == 0

    # the previous report's pipe false count is the baseline
    fewer = copy.deepcopy(previous)
    for arm in rr.ARMS:
        fewer["arms"][arm]["episodes"] = [e for e in fewer["arms"][arm]["episodes"]
                                          if e not in (PIPE_FALSE_1, PIPE_FALSE_2)]
    s2 = hrc.summary(before, fewer, current)
    for arm in rr.ARMS:
        assert s2[arm]["pipe_false_previous"] == 0, arm
        assert s2[arm]["pipe_false_dropped"] is False, arm

    # REAL-1's true count is read from its episode list
    more = copy.deepcopy(before)
    more["episodes"].append(ep(HUM, "2026-04-01"))
    assert all(hrc.summary(more, previous, current)[arm]["stuck_true_before"] == 3 for arm in rr.ARMS)

    # removing a covering current episode makes all_true_covered False
    uncovered = copy.deepcopy(current)
    uncovered["arms"]["full"]["episodes"] = [e for e in uncovered["arms"]["full"]["episodes"] if e != COVER_HUM]
    s3 = hrc.summary(before, previous, uncovered)
    assert s3["full"]["stuck_true_covered"] == 1
    assert s3["full"]["all_true_covered"] is False
    assert s3["no_config"]["all_true_covered"] is True


def test_report_is_deterministic_and_holds_no_level() -> None:
    before, previous, current = _three()
    a = hrc.build_report(before, previous, current, PATHS)
    b = hrc.build_report(copy.deepcopy(before), copy.deepcopy(previous), copy.deepcopy(current), dict(PATHS))
    assert a == b
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert list(a) == list(hrc.REPORT_KEYS)
    assert a["meta"]["paths"] == PATHS
    assert a["meta"]["commits"] == {"before": "r1", "previous": "p", "current": "c"}
    assert a["meta"]["config_source"] == {"before": None, "previous": "code default", "current": "code default"}
    assert a["meta"]["limits"] == [
        "the code default document is not the greenhouse's saved config",
        rr.LIMIT_NEIGHBOUR_DAYS,
        ("a pipe probe that freezes while heating is not demanded cannot be told from a resting pipe by these "
         "readings (ADR-055 4.5)"),
        "the success test is computed and reported; whether the drop is clear is Eugene's judgement",
        hrc.LIMIT_FOLLOWUP_MET,
    ]
    assert a["summary"] == hrc.summary(before, previous, current)
    assert a["channel_table"] == hrc.channel_table(before, previous, current)
    assert a["true_coverage"] == hrc.true_coverage(before, current)
    keys = _all_keys(a)
    for k in ("run_started_utc", "duration_seconds", "hostname"):
        assert k not in keys, k
    assert rr.forbidden_keys(a) == []

    planted = copy.deepcopy(current)
    planted["meta"]["config_source"] = {"dark_level": 3.0}
    with pytest.raises(RuntimeError, match="dark_level"):
        hrc.build_report(before, previous, planted, PATHS)


def test_markdown_has_the_four_parts_in_order() -> None:
    before, previous, current = _three()
    report = hrc.build_report(before, previous, current, PATHS)
    md = hrc.render_report(report)
    headings = [line for line in md.splitlines() if line.startswith("#")]
    assert headings == [
        "## Summary per arm, stuck_tolerant (counts summed over modes)",
        "## Pipe channels, stuck_tolerant (counts summed over modes)",
        "## REAL-1 true stuck_tolerant episodes not covered now",
        "## Limits",
    ]
    parts = md.split("\n## ")
    summary_part, channel_part, not_covered_part, limits_part = parts
    for arm in rr.ARMS:
        assert f"| {arm} | 2 | 1 | yes | 1 | " in summary_part, arm
        assert f"| {PIPE} | {arm} | CTX-7 | 1 | 2 | 1 | 4 |" in channel_part, arm
        assert f"| {arm} | stuck_tolerant | {HUM} | {HUM_TRUE['onset']} |" in not_covered_part, arm
    assert f"| {PIPE} | | REAL-1 | 1 | 2 | 1 | 4 |" in channel_part
    assert f"| {PIPE} | no_config | now | 1 | 1 | 0 | 2 |" in channel_part
    limit_lines = [line for line in limits_part.splitlines() if line.startswith("- ")]
    assert limit_lines == [f"- {x}" for x in report["meta"]["limits"]]
    assert md.rstrip().endswith(report["meta"]["limits"][-1])
    lower = md.lower()
    assert "recommend" not in lower and "conclusion" not in lower

    _, _, covered = _three(cover_hum=True)
    md_none = hrc.render_report(hrc.build_report(before, previous, covered, PATHS))
    for arm in rr.ARMS:
        assert f"| {arm} | none | | | | | |" in md_none, arm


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
    out = tmp_path / "out" / "h.json"
    assert run_mod.main(["--current", str(c_bad), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 3
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "tenant sha256" in err[0]
    assert not out.exists() and not out.with_suffix(".md").exists()
    assert not out.parent.exists()

    # equal hashes: both files written, the JSON is build_report's
    c = _write(tmp_path / "c.json", current)
    assert run_mod.main(["--current", str(c), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 0
    expected = hrc.build_report(before, previous, current, {"before": str(b), "previous": str(p), "current": str(c)})
    assert out.read_text(encoding="utf-8") == json.dumps(expected, indent=1, ensure_ascii=False) + "\n"
    assert out.with_suffix(".md").read_text(encoding="utf-8") == hrc.render_report(expected)


def test_run_stops_when_a_tenant_hash_is_missing(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    before, previous, current = _three()

    def without_hash(report: dict) -> dict:
        r = copy.deepcopy(report)
        r["meta"].pop("tenant")
        return r

    cases = {
        "all": (without_hash(before), without_hash(previous), without_hash(current)),
        "one": (before, previous, without_hash(current)),
    }
    for name, (b_rep, p_rep, c_rep) in cases.items():
        b = _write(tmp_path / f"b_{name}.json", b_rep)
        p = _write(tmp_path / f"p_{name}.json", p_rep)
        c = _write(tmp_path / f"c_{name}.json", c_rep)
        out = tmp_path / f"out_{name}" / "h.json"
        assert run_mod.main(["--current", str(c), "--previous", str(p), "--before", str(b), "--out", str(out)]) == 3
        err = capsys.readouterr().err.strip().splitlines()
        assert len(err) == 1 and err[0].startswith("blocked: the tenant sha256"), (name, err)
        assert not out.exists() and not out.with_suffix(".md").exists(), name
        assert not out.parent.exists(), name


SUMMARY_HEADER = (
    "| arm | pipe false CTX-7 | pipe false now | pipe_false_dropped | pipe true CTX-7 | pipe true now | true REAL-1 | "
    "true covered now | all_true_covered | pipe true REAL-1 | pipe true covered now |"
)


def _summary_rows(md: str) -> dict[str, list[str]]:
    part = md.split("\n## ")[0]
    rows = {}
    for line in part.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells and cells[0] in rr.ARMS:
            rows[cells[0]] = cells
    return rows


def test_markdown_summary_has_pipe_coverage_columns() -> None:
    before, previous, current = _three()
    report = hrc.build_report(before, previous, current, PATHS)
    md = hrc.render_report(report)
    lines = md.splitlines()
    assert SUMMARY_HEADER in lines
    i = lines.index(SUMMARY_HEADER)
    assert lines[i + 1] == "|" + "---|" * 11
    rows = _summary_rows(md)
    assert list(rows) == list(rr.ARMS)
    for arm in rr.ARMS:
        pipe = report["true_coverage"][arm]["pipe"]
        assert len(rows[arm]) == 11, arm
        assert rows[arm][-2:] == [str(pipe["true_before"]), str(pipe["covered"])], arm
        assert rows[arm][-2:] == ["1", "1"], arm

    # the cells follow the pipe coverage: without the covering pipe episode in full, full shows 0 covered
    lost_pipe = copy.deepcopy(current)
    lost_pipe["arms"]["full"]["episodes"] = [e for e in lost_pipe["arms"]["full"]["episodes"] if e != COVER_PIPE]
    rows2 = _summary_rows(hrc.render_report(hrc.build_report(before, previous, lost_pipe, PATHS)))
    assert rows2["full"][-2:] == ["1", "0"]
    assert rows2["no_config"][-2:] == ["1", "1"]
    # and they are read from true_coverage[arm]["pipe"]
    planted = copy.deepcopy(report)
    planted["true_coverage"]["day_window_only"]["pipe"].update({"true_before": 16, "covered": 7})
    rows3 = _summary_rows(hrc.render_report(planted))
    assert rows3["day_window_only"][-2:] == ["16", "7"]
    assert rows3["full"][-2:] == ["1", "1"]
    assert set(hrc.SUMMARY_KEYS) == set(report["summary"]["full"])
    assert report["meta"]["limits"][-1] == hrc.LIMIT_FOLLOWUP_MET == (
        "the follow-up's met counts a REAL-1 true episode lost to the heating-rest rule as explained because a "
        "reason is stated (CTX-7's definition); true covered here counts only overlap")


# ---------------------------------------------------------------------------
# the committed files
# ---------------------------------------------------------------------------


def _load(path: Path) -> dict:
    assert path.is_file(), f"{path} must be committed"
    return json.loads(path.read_text(encoding="utf-8"))


def _paths(current: Path) -> dict[str, str]:
    paths = {side: repo_relative(p) for side, p in (("before", REAL1), ("previous", CTX7), ("current", current))}
    assert paths["current"] == f"tests/research/results/{current.name}"
    return paths


def test_committed_heating_rest_recheck_is_complete() -> None:
    rep = _load(HEATING_REST)
    real1_report = _load(REAL1)
    assert set(rep) == set(rr.REPORT_KEYS)
    assert list(rep["arms"]) == list(rr.ARMS)
    assert rep["meta"]["config_source"] == "code default"
    assert rep["meta"]["tenant"]["sha256"] == real1_report["meta"]["tenant"]["sha256"]
    for arm in rr.ARMS:
        a = rep["arms"][arm]
        assert a["episodes"], arm
        assert a["counts"] == rdc.tally(a["episodes"]), arm
    assert rr.forbidden_keys(rep) == []


def test_committed_heating_rest_check_is_reproducible() -> None:
    before, previous, current = _load(REAL1), _load(CTX7), _load(HEATING_REST)
    report = hrc.build_report(before, previous, current, _paths(HEATING_REST))
    assert report["channel_table"], "the committed REAL-1 inventory must hold pipe channels"
    assert CHECK.read_text(encoding="utf-8") == json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    assert CHECK.with_suffix(".md").read_text(encoding="utf-8") == hrc.render_report(report)


def test_committed_heating_rest_followup_is_reproducible() -> None:
    before, previous, current = _load(REAL1), _load(CTX7), _load(HEATING_REST)
    followup = rf.build_followup(before, previous, current, _paths(HEATING_REST))
    assert followup["success"]
    assert HEATING_REST_FOLLOWUP.read_text(encoding="utf-8") == json.dumps(followup, indent=1,
                                                                            ensure_ascii=False) + "\n"
    assert HEATING_REST_FOLLOWUP.with_suffix(".md").read_text(encoding="utf-8") == rf.render_followup(followup)


def test_committed_heating_rest_recheck_has_baseline_reasons() -> None:
    rep = _load(HEATING_REST)
    ctx7 = _load(CTX7)
    assert rep["meta"]["baseline"]["path"] == "tests/research/results/real_data_recheck_ctx7.json"
    assert rep["meta"]["baseline"]["commit"] == ctx7["meta"]["commit"]
    for arm in rr.ARMS:
        bindings = rep["arms"][arm]["bindings"]
        assert bindings, arm
        assert all(list(b) == list(rr.HEATING_REST_BINDING_KEYS) for b in bindings), arm
    heating_rest = {b["binding_key"]: b["params_has_heating_rest"]
                    for b in rep["arms"]["no_config"]["bindings"] if b["detector_id"] == rr.STUCK_ID}
    ctx7_bases = {}
    for e in ctx7["true_lost"]:
        if "no_config" in e["lost_in"]:
            ctx7_bases.setdefault((e["detector"], e["binding_key"], e["onset"]), e["reason"].split("; ", 1)[0])
    checked = 0
    for e in rep["true_lost"]:
        if e["detector"] != rr.STUCK_ID:
            continue
        assert e["note"] == "", e
        if "no_config" not in e["lost_in"]:
            continue
        base = rr._reason_base(e["detector"], e["lost_in"], heating_rest=heating_rest[e["binding_key"]],
                               baseline_base=ctx7_bases.get((e["detector"], e["binding_key"], e["onset"]), ""))
        assert e["reason"].startswith(base + "; "), e
        checked += 1
    assert checked > 0, "the committed recheck must hold stuck_tolerant losses without a stored config"
