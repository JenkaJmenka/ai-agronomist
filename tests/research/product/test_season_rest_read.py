"""Tests of the read of ADR-090 section 6 (task HI-5) on small JSON documents built here. No tenant file."""

from __future__ import annotations

import ast
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from tests.research.injection.metrics import wilson_interval
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_season_rest_read as run
from tests.research.product import season_rest_read as sr

REPO_ROOT = Path(__file__).resolve().parents[3]
STUCK = rr.STUCK_ID
PAIR = rr.PAIR_ID
# The humidity channel's key on purpose holds no "humidity"; a decoy key does.
HUM = "rh_air"
DECOY = "humidity_deficit"
OTHER = "temperature"
PAIR_KEY = "temperature|measured_plant_temp"
BASE = pd.Timestamp("2026-03-01T00:00:00+00:00")


def t(hours: float) -> str:
    return (BASE + pd.Timedelta(hours=hours)).isoformat()


def ep(start_h: float, end_h: float, verdict: str = "false", key: str = HUM, detector: str = STUCK,
       mode: str = "shadow") -> dict:
    return {"detector": detector, "binding_key": key, "onset": t(start_h), "end": t(end_h), "verdict": verdict,
            "mode": mode}


def day_eps(days, verdict: str, key: str = HUM, detector: str = STUCK) -> list[dict]:
    """One two-hour episode per day index; days far apart, so no two overlap."""
    return [ep(24.0 * d, 24.0 * d + 2.0, verdict, key, detector) for d in days]


def doc(episodes, bindings=(), commit: str = "c0ffee", config_source: str = "code default") -> dict:
    return {"meta": {"commit": commit, "config_source": config_source},
            "arms": {"full": {"episodes": list(episodes), "bindings": list(bindings)},
                     "no_config": {"episodes": [], "bindings": []}}}


def inventory(*pairs) -> dict:
    return {"channels": [{"channel_key": k, "quantity": q, "role": "indoor_sensor"} for k, q in pairs]}


INV = inventory(("temperature", "air_temperature"), (DECOY, "humidity_deficit"), (HUM, "relative_humidity"))
PATHS = {"reference": "ref.json", "current": "cur.json", "inventory": "inv.json"}


def read(ref_eps, cur_eps, cur_bindings=(), inv=INV) -> dict:
    return sr.build_read(doc(ref_eps, commit="ref1"), doc(cur_eps, cur_bindings, commit="cur1"), inv, PATHS)


def write_inputs(tmp_path: Path, ref: dict, cur: dict, inv: dict) -> dict[str, Path]:
    files = {"reference": tmp_path / "ref.json", "current": tmp_path / "cur.json", "inventory": tmp_path / "inv.json"}
    for side, d in (("reference", ref), ("current", cur), ("inventory", inv)):
        files[side].write_text(json.dumps(d), encoding="utf-8")
    return files


def cli_args(files: dict[str, Path], out: Path) -> list[str]:
    return ["--current", str(files["current"]), "--out", str(out), "--reference", str(files["reference"]),
            "--inventory", str(files["inventory"])]


def separated_scenario() -> tuple[list[dict], list[dict]]:
    """Ten false episodes all cleared, ten true all kept: line cleared met; guards hold."""
    ref = day_eps(range(0, 10), "false") + day_eps(range(20, 30), "true") + day_eps([40], "true", OTHER) \
        + day_eps([41], "true", PAIR_KEY, PAIR)
    cur = day_eps(range(20, 30), "true") + day_eps([40], "true", OTHER) + day_eps([41], "true", PAIR_KEY, PAIR)
    return ref, cur


# ---------------------------------------------------------------------------
# the humidity binding
# ---------------------------------------------------------------------------


def test_humidity_binding_is_selected_by_inventory_quantity(tmp_path, capsys):
    assert sr.humidity_key(INV) == HUM

    ref, cur = separated_scenario()
    out = tmp_path / "r.json"
    none_inv = inventory(("temperature", "air_temperature"), (DECOY, "humidity_deficit"))
    files = write_inputs(tmp_path, doc(ref), doc(cur), none_inv)
    assert run.main(cli_args(files, out)) == run.EXIT_BLOCKED == 3
    err = capsys.readouterr().err
    assert err.startswith("blocked: ") and "found 0: []" in err
    assert not out.exists()

    two_inv = inventory((HUM, "relative_humidity"), ("rh_2", "relative_humidity"), (DECOY, "humidity_deficit"))
    files = write_inputs(tmp_path, doc(ref), doc(cur), two_inv)
    assert run.main(cli_args(files, out)) == 3
    err = capsys.readouterr().err
    assert err.startswith("blocked: ") and "found 2: ['rh_2', 'rh_air']" in err
    assert not out.exists()

    with pytest.raises(sr.Blocked):
        sr.humidity_key({"channels": []})

    report = read(ref, cur)
    assert report["meta"]["humidity_key"] == HUM
    assert report["lines"]["cleared"]["n_false"] == 10


# ---------------------------------------------------------------------------
# line cleared
# ---------------------------------------------------------------------------


def test_cleared_counts_reference_episodes_without_overlap():
    a, b, c = ep(0, 2), ep(24, 26), ep(48, 50)
    d = ep(72, 74, "true")
    e = ep(96, 98, "unclear")
    cur = [
        ep(2, 3, "false"),                        # touches a at its end: closed spans overlap
        ep(73, 80, "true"),                       # overlaps d
        ep(24, 26, "false", key=OTHER),           # b's span on another binding: does not cover b
        ep(48, 50, "true", key=PAIR_KEY, detector=PAIR),  # c's span on the pair: does not cover c
    ]
    c_line = read([a, b, c, d, e], cur)["lines"]["cleared"]
    assert (c_line["f"], c_line["n_false"]) == (2, 3)
    assert (c_line["t"], c_line["n_true"]) == (0, 1)
    assert (c_line["u"], c_line["n_unclear"]) == (1, 1)
    assert c_line["interval_false"] == list(wilson_interval(2, 3))
    assert c_line["interval_true"] == list(wilson_interval(0, 1))


def test_cleared_uses_reference_verdicts_not_current_ones():
    a = ep(0, 2, "false")     # covered by a current "true" episode
    b = ep(24, 26, "true")    # covered by a current "unclear" episode
    d = ep(48, 50, "false")   # not covered
    cur = [ep(1, 3, "true"), ep(25, 27, "unclear")]
    c_line = read([a, b, d], cur)["lines"]["cleared"]
    assert (c_line["f"], c_line["n_false"]) == (1, 2)
    assert (c_line["t"], c_line["n_true"]) == (0, 1)
    assert (c_line["u"], c_line["n_unclear"]) == (0, 0)


def test_line_met_needs_separated_wilson_intervals():
    ref, cur = separated_scenario()
    c_line = read(ref, cur)["lines"]["cleared"]
    assert (c_line["f"], c_line["n_false"], c_line["t"], c_line["n_true"]) == (10, 10, 0, 10)
    lo_false, _ = wilson_interval(10, 10)
    _, hi_true = wilson_interval(0, 10)
    assert c_line["interval_false"][0] == lo_false and c_line["interval_true"][1] == hi_true
    assert lo_false > hi_true
    assert c_line["word"] == "met"


def test_line_not_met_when_intervals_overlap():
    ref = day_eps(range(0, 5), "false") + day_eps(range(10, 15), "true")
    cur = day_eps(range(0, 2), "false") + day_eps(range(10, 14), "true")   # f = 3/5, t = 1/5
    c_line = read(ref, cur)["lines"]["cleared"]
    assert (c_line["f"], c_line["n_false"], c_line["t"], c_line["n_true"]) == (3, 5, 1, 5)
    # the point shares are apart, the intervals are not
    assert c_line["f"] / c_line["n_false"] > c_line["t"] / c_line["n_true"]
    assert c_line["interval_false"][0] <= c_line["interval_true"][1]
    assert c_line["word"] == "not met"
    assert c_line["reason"] == sr.REASON_NOT_SEPARATED


def test_line_not_met_with_an_empty_side():
    no_true = read(day_eps(range(0, 20), "false"), [])["lines"]["cleared"]
    assert (no_true["f"], no_true["n_false"], no_true["n_true"]) == (20, 20, 0)
    assert no_true["word"] == "not met" and "n_true is 0" in no_true["reason"]

    no_false = read(day_eps(range(0, 5), "true"), day_eps(range(0, 5), "true"))["lines"]["cleared"]
    assert (no_false["n_false"], no_false["t"], no_false["n_true"]) == (0, 0, 5)
    assert no_false["word"] == "not met" and "n_false is 0" in no_false["reason"]


# ---------------------------------------------------------------------------
# guards
# ---------------------------------------------------------------------------


def test_new_span_fails_the_guard():
    ref = [ep(0, 2, "false")]
    cur = [ep(1, 2, "false"), ep(120, 125, "true")]
    report = read(ref, cur)
    g = report["guards"]["no_new_span"]
    assert g["holds"] is False and g["count"] == 1
    assert g["new_spans"] == [{"onset": t(120), "end": t(125)}]
    assert "no_new_span" in report["word"]["failed"]


def test_a_split_is_not_a_new_span():
    ref = [ep(0, 10, "false"), ep(48, 50, "true")]
    cur = [ep(1, 3, "false"), ep(5, 8, "false"), ep(48, 50, "true")]
    report = read(ref, cur)
    g = report["guards"]["no_new_span"]
    assert g["holds"] is True and g["count"] == 0 and g["new_spans"] == []
    assert report["lines"]["cleared"]["f"] == 0 and report["lines"]["cleared"]["n_false"] == 1


def test_other_channel_change_fails_the_guard():
    ref = [ep(0, 2), ep(24, 26, "true", key=OTHER)]
    cur = [ep(0, 2), ep(24, 26.5, "true", key=OTHER)]   # the other channel's episode ends later
    report = read(ref, cur)
    g = report["guards"]["others_unchanged"]
    assert g["holds"] is False
    assert g["stuck_tolerant_differences"] == [
        {"detector": STUCK, "binding_key": OTHER, "onset": t(24), "end": t(26), "side": "reference only"},
        {"detector": STUCK, "binding_key": OTHER, "onset": t(24), "end": t(26.5), "side": "current only"},
    ]
    assert g["pair_air_canopy_differences"] == []
    assert report["guards"]["no_new_span"]["holds"] is True
    assert report["word"]["failed"] == ["cleared", "others_unchanged"]


def test_pair_change_fails_the_guard():
    ref = [ep(0, 2), ep(24, 26, "true", key=PAIR_KEY, detector=PAIR)]
    cur = [ep(0, 2)]
    g = read(ref, cur)["guards"]["others_unchanged"]
    assert g["holds"] is False
    assert g["pair_air_canopy_differences"] == [
        {"detector": PAIR, "binding_key": PAIR_KEY, "onset": t(24), "end": t(26), "side": "reference only"},
    ]
    assert g["stuck_tolerant_differences"] == []


def test_verdict_change_with_equal_span_is_listed_and_does_not_fail():
    ref = [ep(0, 2), ep(24, 26, "false", key=OTHER), ep(48, 50, "true", key=PAIR_KEY, detector=PAIR)]
    cur = [ep(0, 2), ep(24, 26, "true", key=OTHER), ep(48, 50, "unclear", key=PAIR_KEY, detector=PAIR)]
    g = read(ref, cur)["guards"]["others_unchanged"]
    assert g["holds"] is True
    assert g["stuck_tolerant_differences"] == [] and g["pair_air_canopy_differences"] == []
    assert g["verdict_changes_not_judged"] == [
        {"detector": STUCK, "binding_key": OTHER, "onset": t(24), "end": t(26),
         "reference_verdict": "false", "current_verdict": "true"},
        {"detector": PAIR, "binding_key": PAIR_KEY, "onset": t(48), "end": t(50),
         "reference_verdict": "true", "current_verdict": "unclear"},
    ]


def test_humidity_change_is_not_judged_by_others_unchanged():
    ref = [ep(0, 2), ep(24, 26, key=OTHER)]
    cur = [ep(24, 26, key=OTHER)]           # the humidity episode is cleared: idea B's own change
    g = read(ref, cur)["guards"]["others_unchanged"]
    assert g["holds"] is True and g["stuck_tolerant_differences"] == []


# ---------------------------------------------------------------------------
# the word
# ---------------------------------------------------------------------------


def test_word_met_needs_line_and_both_guards():
    ref, cur = separated_scenario()
    report = read(ref, cur)
    assert report["word"] == {"word": "met", "failed": []}

    new_span = read(ref, cur + [ep(24.0 * 60, 24.0 * 60 + 2)])
    assert new_span["lines"]["cleared"]["word"] == "met"
    assert new_span["guards"]["others_unchanged"]["holds"] is True
    assert new_span["word"] == {"word": "not met", "failed": ["no_new_span"]}

    other = read(ref, [e for e in cur if e["binding_key"] != OTHER])
    assert other["word"] == {"word": "not met", "failed": ["others_unchanged"]}

    line = read(ref, cur + day_eps(range(0, 10), "false"))
    assert line["guards"]["no_new_span"]["holds"] is True
    assert line["word"] == {"word": "not met", "failed": ["cleared"]}


# ---------------------------------------------------------------------------
# beside, Markdown, output
# ---------------------------------------------------------------------------


def test_beside_counts_true_episodes_and_alerting():
    ref = [ep(0, 2, "true"), ep(24, 26, "true"), ep(48, 50, "false")]
    cur = [ep(1, 2, "false"), ep(48, 50, "false"), ep(72, 74, "unclear", key=OTHER, mode="alert"),
           ep(96, 98, "true", key=PAIR_KEY, detector=PAIR, mode="alert")]
    bindings = [{"detector_id": STUCK, "binding_key": OTHER, "state": "alerting"},
                {"detector_id": STUCK, "binding_key": HUM, "state": "shadow"},
                {"detector_id": PAIR, "binding_key": PAIR_KEY, "state": "alerting"}]
    b = read(ref, cur, bindings)["beside"]
    assert b["reference_true_humidity"] == [
        {"onset": t(0), "end": t(2), "covered": "yes"},
        {"onset": t(24), "end": t(26), "covered": "no"},
    ]
    assert b["current_counts"]["humidity"] == {"true": 0, "false": 2, "unclear": 0, "total": 2}
    assert b["current_counts"]["stuck_tolerant"] == {"true": 0, "false": 2, "unclear": 1, "total": 3}
    assert b["alerting_bindings"] == [OTHER]
    assert b["alert_mode_episodes"] == 1


def test_alerting_facts_come_first_in_the_markdown():
    ref, cur = separated_scenario()
    bindings = [{"detector_id": STUCK, "binding_key": OTHER, "state": "alerting"}]
    md = sr.render_markdown(read(ref, cur, bindings))
    assert "## Alerting facts" in md
    first = md.index("## Alerting facts")
    assert first < md.index("## Word of the read") < md.index("## Line cleared") \
        < md.index("## Guard no_new_span") < md.index("## Guard others_unchanged") \
        < md.index("## Beside, not read") < md.index("## Limits of the read")
    assert f"state `alerting`: {OTHER}" in md[first:md.index("## Word of the read")]

    alert_cur = [dict(e, mode="alert") if e["binding_key"] == OTHER else e for e in cur]
    mode_only = sr.render_markdown(read(ref, alert_cur))
    assert mode_only.index("## Alerting facts") < mode_only.index("## Word of the read")
    assert "mode `alert`: 1" in mode_only.split("## Word of the read")[0]

    quiet = sr.render_markdown(read(ref, cur))
    assert "## Alerting facts" not in quiet
    assert quiet.index("## Word of the read") < quiet.index("## Line cleared")
    for limit in sr.LIMITS:
        assert f"- {limit}" in quiet


def test_report_keys_meta_and_limits():
    ref, cur = separated_scenario()
    report = read(ref, cur)
    assert sr.ARM == "full"
    assert tuple(report) == sr.REPORT_KEYS == ("meta", "word", "lines", "guards", "beside", "limits")
    assert report["meta"] == {"inputs": PATHS, "reference_commit": "ref1", "current_commit": "cur1",
                              "current_config_source": "code default", "humidity_key": HUM, "arm": "full"}
    assert report["limits"] == list(sr.LIMITS) and len(sr.LIMITS) == 5


def test_other_arms_are_not_read():
    ref, cur = separated_scenario()
    r, c = doc(ref), doc(cur)
    c["arms"]["no_config"]["episodes"] = [ep(24.0 * 90, 24.0 * 90 + 2)]
    report = sr.build_read(r, c, INV, PATHS)
    assert report["guards"]["no_new_span"]["holds"] is True
    assert report["word"]["word"] == "met"


def test_output_is_byte_identical_on_a_second_run(tmp_path, capsys):
    ref, cur = separated_scenario()
    cur = cur + [ep(24.0 * 70, 24.0 * 70 + 1), ep(24.0 * 71, 24.0 * 71 + 1, key="measured_hd"),
                 ep(24.0 * 72, 24.0 * 72 + 1, key="measured_pipe_1_temp")]
    files = write_inputs(tmp_path, doc(ref, commit="r"), doc(cur, commit="c"), INV)
    outs = []
    for seed in ("0", "1"):
        out = tmp_path / f"seed{seed}" / "read.json"
        proc = subprocess.run([sys.executable, "-m", "tests.research.product.run_season_rest_read",
                               *cli_args(files, out)], cwd=REPO_ROOT, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, check=False)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.splitlines() == [f"wrote {out}", f"wrote {out.with_suffix('.md')}"]
        outs.append((out.read_bytes(), out.with_suffix(".md").read_bytes()))
    assert outs[0][0] and outs[0][1]
    assert outs[0] == outs[1]
    assert len(json.loads(outs[0][0])["guards"]["others_unchanged"]["stuck_tolerant_differences"]) == 2

    # in-process, the same bytes again
    out3 = tmp_path / "inproc" / "read.json"
    assert run.main(cli_args(files, out3)) == 0
    assert capsys.readouterr().out.count("wrote ") == 2
    assert (out3.read_bytes(), out3.with_suffix(".md").read_bytes()) == outs[0]


def test_forbidden_key_raises(monkeypatch):
    with pytest.raises(RuntimeError, match="dwell_width"):
        sr.check_no_forbidden({"beside": [{"dwell_width": 0.5}]})
    sr.check_no_forbidden({"beside": [{"onset": "x"}]})

    ref, cur = separated_scenario()
    assert read(ref, cur)["word"]["word"] == "met"
    real_beside = sr.beside
    monkeypatch.setattr(sr, "beside", lambda *a: {**real_beside(*a), "tolerance": 0.1})
    with pytest.raises(RuntimeError, match=r"\$\.beside\.tolerance"):
        read(ref, cur)


def _int_literals(source: str) -> set[int]:
    return {n.value for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Constant) and isinstance(n.value, int) and not isinstance(n.value, bool)}


def test_no_count_is_typed():
    banned = {136, 77, 41, 8}
    assert _int_literals("n_false = 136\nx = True") & banned == {136}   # the check can fail
    for module in (sr, run):
        found = _int_literals(inspect.getsource(module)) & banned
        assert found == set(), f"{module.__name__} types a count: {found}"


def test_no_clock_is_read():
    for module in (sr, run):
        src = inspect.getsource(module)
        for name in ("datetime.now", "utcnow", "date.today", "time.time", "import time", "import datetime",
                     "perf_counter", "Timestamp.now"):
            assert name not in src, f"{module.__name__} reads a clock: {name}"


def test_self_read_on_the_committed_reference_clears_nothing(tmp_path, capsys):
    out = tmp_path / "self.json"
    assert run.main(["--current", str(run.DEFAULT_REFERENCE), "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    c_line = report["lines"]["cleared"]
    assert (c_line["f"], c_line["t"], c_line["u"]) == (0, 0, 0)
    assert c_line["n_false"] > 0 and c_line["n_true"] > 0
    assert report["guards"]["no_new_span"]["holds"] is True
    assert report["guards"]["others_unchanged"]["holds"] is True
    assert report["word"] == {"word": "not met", "failed": ["cleared"]}
    assert report["meta"]["inputs"]["reference"] == "tests/research/results/real_data_recheck_deficit_min_duration.json"
    assert report["meta"]["humidity_key"] == "humidity"
    true_rows = report["beside"]["reference_true_humidity"]
    assert len(true_rows) == c_line["n_true"] and {r["covered"] for r in true_rows} == {"yes"}
