"""Tests of the KB keep-gate scorer and its report check (ADR-066 sections 10 and 16, task KB-4).

Every verdict file here is synthetic and built in the test; nothing is read from a result file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.research.kb_eval import check_report, score
from tests.research.kb_eval.score import LABELS_NOTE, LINE_NAMES, M5_M6_NOTE

PF, LFA, CT = "plausible_fault", "likely_false_alarm", "cannot_tell"


# ---------------------------------------------------------------------------- builders


def _episode_doc(spec):
    """spec: list of (episode_id, label, split)."""
    return {
        "source": {"path": "synthetic", "commit": "0" * 40, "tenant_sha256": "f" * 64},
        "seed": 1,
        "episodes": [
            {
                "episode_id": eid,
                "channel": "humidity",
                "onset": f"2026-01-{i + 1:02d}T00:00:00+00:00",
                "end": None,
                "label": label,
                "split": part,
                "repeat": False,
                "arm_order": ["no_kb", "kb"],
            }
            for i, (eid, label, part) in enumerate(spec)
        ],
    }


def _rec(eid, arm, verdict, run=1, *, reason=None, cited=(), tokens=(100, 10)):
    return {
        "episode_id": eid,
        "arm": arm,
        "run": run,
        "verdict": verdict,
        "reason": reason,
        "cited": list(cited),
        "input_tokens": tokens[0],
        "output_tokens": tokens[1],
    }


def _pair(eid, no_kb, kb, run=1):
    return [_rec(eid, "no_kb", no_kb, run), _rec(eid, "kb", kb, run)]


def _chunk(collection="playbook", review="reviewed", licence="checked", citation="c"):
    return {"citation": citation, "collection": collection, "review_status": review, "licence_status": licence}


def _write(tmp_path: Path, doc, records, name="v"):
    ep = tmp_path / f"{name}_episodes.json"
    ep.write_text(json.dumps(doc))
    vf = tmp_path / f"{name}_verdicts.jsonl"
    vf.write_text("".join(json.dumps(r) + "\n" for r in records))
    return ep, vf


def _run(tmp_path, doc, records, name="v"):
    """Run the score command; return (exit code, JSON report or None, Markdown or None, paths)."""
    ep, vf = _write(tmp_path, doc, records, name)
    out_json, out_md = tmp_path / f"{name}.json", tmp_path / f"{name}.md"
    code = score.main(["--episodes", str(ep), "--verdicts", str(vf), "--out-json", str(out_json), "--out-md", str(out_md)])
    report = json.loads(out_json.read_text()) if out_json.exists() else None
    md = out_md.read_text() if out_md.exists() else None
    return code, report, md, {"episodes": ep, "verdicts": vf, "json": out_json, "md": out_md}


# A scenario in which all three lines are met:
#   2 true test episodes, both plausible_fault in both arms (line 1 met);
#   10 false test episodes, kb likely_false_alarm on F0..F8 (9/10), no_kb on F0, F1 (2/10):
#     kb Wilson lower 0.59585 > no_kb Wilson upper 0.50984 (line 2 met);
#   1 unclear test episode; 1 dev episode with no verdicts;
#   run 2 of both arms on T0 and F0, equal to run 1 (2/2 each, line 3 met).
TRUE_IDS = ["T0", "T1"]
FALSE_IDS = [f"F{i}" for i in range(10)]


def _all_met_doc():
    spec = [(e, "true", "test") for e in TRUE_IDS] + [(e, "false", "test") for e in FALSE_IDS]
    spec += [("U0", "unclear", "test"), ("D0", "false", "dev")]
    return _episode_doc(spec)


def _all_met_records():
    recs = []
    for e in TRUE_IDS:
        recs += _pair(e, PF, PF)
    for i, e in enumerate(FALSE_IDS):
        recs += _pair(e, LFA if i < 2 else PF, LFA if i < 9 else CT)
    recs += _pair("U0", CT, CT)
    recs += _pair("T0", PF, PF, run=2) + _pair("F0", LFA, LFA, run=2)
    return recs


def _states(report):
    return {name: report["lines"][name]["state"] for name in LINE_NAMES}


# ---------------------------------------------------------------------------- line 1


def test_line1_not_met_when_kb_newly_dismisses_a_true_episode(tmp_path):
    # T1 (label true, test part, no repeat run): run 1 no_kb plausible_fault, kb likely_false_alarm.
    # Everything else as in _all_met.
    records = [r for r in _all_met_records() if not (r["episode_id"] == "T1" and r["run"] == 1)]
    records += [_rec("T1", "no_kb", PF), _rec("T1", "kb", LFA)]

    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)

    assert code == 0
    line = report["lines"]["no_true_alarm_lost"]
    assert line["state"] == "not met"
    assert line["figures"] == {"true_test_episodes": 2, "lost": ["T1"]}
    assert report["keep"] is False
    # only line 1 changed
    assert report["lines"]["more_false_alarms_recognised"]["state"] == "met"
    assert report["lines"]["verdicts_are_stable"]["state"] == "met"
    assert "- `no_true_alarm_lost`: not met" in md
    assert "keep: false" in md


def test_line1_met_when_kb_dismisses_only_what_no_kb_dismissed(tmp_path):
    # T0: both arms likely_false_alarm (kb dismisses what no_kb dismissed);
    # T1: no_kb likely_false_alarm, kb plausible_fault; T2: no_kb cannot_tell, kb plausible_fault.
    doc = _episode_doc([("T0", "true", "test"), ("T1", "true", "test"), ("T2", "true", "test"), ("F0", "false", "test")])
    records = _pair("T0", LFA, LFA) + _pair("T1", LFA, PF) + _pair("T2", CT, PF)
    # a newly dismissed label-false episode does not touch line 1
    records += _pair("F0", PF, LFA)

    code, report, md, _ = _run(tmp_path, doc, records)

    assert code == 0
    line = report["lines"]["no_true_alarm_lost"]
    assert line["state"] == "met"
    assert line["figures"] == {"true_test_episodes": 3, "lost": []}
    assert "- `no_true_alarm_lost`: met" in md


# ---------------------------------------------------------------------------- line 2


def test_line2_met_and_not_met_on_hand_computed_wilson_bounds(tmp_path):
    # Wilson 95 %, z = 1.959964, z^2 = 3.841459, n = 10, z^2/n = 0.3841459, d = 1 + z^2/n = 1.3841459,
    # z^2/(4 n^2) = 0.0096036:
    #   k = 9: p = 0.9, centre = (0.9 + 0.1920730)/d = 0.788986,
    #          half = z * sqrt(0.009 + 0.0096036)/d = z * 0.136395/d = 0.193137 -> [0.595850, 0.982124]
    #   k = 8: p = 0.8, centre = (0.8 + 0.1920730)/d = 0.716740,
    #          half = z * sqrt(0.016 + 0.0096036)/d = z * 0.160011/d = 0.226578 -> [0.490162, 0.943318]
    #   k = 2: p = 0.2, centre = (0.2 + 0.1920730)/d = 0.283260, half = 0.226578 -> [0.056682, 0.509838]
    # File A: kb 9/10, no_kb 2/10: 0.595850 > 0.509838 -> met.
    # File B: kb 8/10, no_kb 2/10: 0.490162 < 0.509838 -> not met.
    # Discordant pairs (kb LFA only / no_kb LFA only): A 7/0 -> p = 2 * 0.5^7 = 0.015625; B 6/0 -> 0.03125.
    doc = _episode_doc([(e, "false", "test") for e in FALSE_IDS])

    def records(k_kb):
        recs = []
        for i, e in enumerate(FALSE_IDS):
            recs += _pair(e, LFA if i < 2 else PF, LFA if i < k_kb else PF)
        return recs

    code_a, a, md_a, _ = _run(tmp_path, doc, records(9), name="a")
    code_b, b, md_b, _ = _run(tmp_path, doc, records(8), name="b")
    assert code_a == code_b == 0

    la, lb = a["lines"]["more_false_alarms_recognised"], b["lines"]["more_false_alarms_recognised"]
    assert la["figures"]["kb"]["likely_false_alarm"] == 9 and la["figures"]["no_kb"]["likely_false_alarm"] == 2
    assert la["figures"]["kb"]["wilson_lower"] == pytest.approx(0.595850, abs=2e-6)
    assert la["figures"]["kb"]["wilson_upper"] == pytest.approx(0.982124, abs=2e-6)
    assert la["figures"]["no_kb"]["wilson_lower"] == pytest.approx(0.056682, abs=2e-6)
    assert la["figures"]["no_kb"]["wilson_upper"] == pytest.approx(0.509838, abs=2e-6)
    assert la["state"] == "met"

    assert lb["figures"]["kb"]["wilson_lower"] == pytest.approx(0.490162, abs=2e-6)
    assert lb["figures"]["kb"]["wilson_upper"] == pytest.approx(0.943318, abs=2e-6)
    assert lb["state"] == "not met"

    # the exact paired test is printed beside the line and takes no part in it
    pa = la["figures"]["paired_test_not_read_by_the_line"]
    pb = lb["figures"]["paired_test_not_read_by_the_line"]
    assert (pa["kb_only"], pa["no_kb_only"], pa["exact_binomial_two_sided_p"]) == (7, 0, 0.015625)
    assert (pb["kb_only"], pb["no_kb_only"], pb["exact_binomial_two_sided_p"]) == (6, 0, 0.03125)
    assert pb["exact_binomial_two_sided_p"] < 0.05 and lb["state"] == "not met"
    assert "0.5958" in md_a and "0.5098" in md_a and "p = 0.015625" in md_a
    assert "- `more_false_alarms_recognised`: met" in md_a
    assert "- `more_false_alarms_recognised`: not met" in md_b


def test_line2_not_met_without_false_episodes(tmp_path):
    # no label-false test episode (the one label-false episode is dev and has no verdict);
    # kb says likely_false_alarm on the unclear episodes, which line 2 does not read.
    doc = _episode_doc([("T0", "true", "test"), ("U0", "unclear", "test"), ("U1", "unclear", "test"), ("D0", "false", "dev")])
    records = _pair("T0", PF, PF) + _pair("U0", PF, LFA) + _pair("U1", PF, LFA)
    records += _pair("T0", PF, PF, run=2)

    code, report, md, _ = _run(tmp_path, doc, records)

    assert code == 0
    line = report["lines"]["more_false_alarms_recognised"]
    assert line["state"] == "not met"
    assert line["reason"] == "no_episodes"
    assert line["figures"]["false_test_episodes"] == 0
    assert report["keep"] is False
    assert "- `more_false_alarms_recognised`: not met (reason: no_episodes)" in md


# ---------------------------------------------------------------------------- line 3


def test_line3_equal_agreement_is_met(tmp_path):
    # kb: 2 equal of 3 compared; no_kb: 4 equal of 6 compared; 2/3 == 4/6 exactly -> met.
    ids = [f"F{i}" for i in range(6)]
    doc = _episode_doc([(e, "false", "test") for e in ids])
    records = []
    for e in ids:
        records += _pair(e, PF, PF)
    # no_kb run 2 on all six, equal on F0..F3, different on F4, F5
    records += [_rec(e, "no_kb", PF if i < 4 else CT, run=2) for i, e in enumerate(ids)]
    # kb run 2 on F0..F2, equal on F0, F1, different on F2
    records += [_rec(e, "kb", PF if i < 2 else LFA, run=2) for i, e in enumerate(ids[:3])]

    code, report, md, _ = _run(tmp_path, doc, records, name="eq")
    assert code == 0
    assert report["m4"] == {"no_kb": {"equal": 4, "compared": 6}, "kb": {"equal": 2, "compared": 3}}
    assert report["lines"]["verdicts_are_stable"]["state"] == "met"
    assert "- `verdicts_are_stable`: met" in md

    # one fewer equal kb pair (1/3 < 4/6) is not met: the comparison is not a constant
    records = [r for r in records if not (r["arm"] == "kb" and r["run"] == 2 and r["episode_id"] == "F1")]
    records.append(_rec("F1", "kb", CT, run=2))
    code, report, _, _ = _run(tmp_path, doc, records, name="lt")
    assert code == 0
    assert report["m4"]["kb"] == {"equal": 1, "compared": 3}
    assert report["lines"]["verdicts_are_stable"]["state"] == "not met"


def test_line3_not_met_without_repeat_runs(tmp_path):
    doc = _episode_doc([("F0", "false", "test"), ("F1", "false", "test")])
    records = _pair("F0", PF, PF) + _pair("F1", PF, PF)

    code, report, md, _ = _run(tmp_path, doc, records, name="none")
    assert code == 0
    line = report["lines"]["verdicts_are_stable"]
    assert line["state"] == "not met" and line["reason"] == "no_repeat_runs"
    assert line["figures"] == {"no_kb": {"equal": 0, "compared": 0}, "kb": {"equal": 0, "compared": 0}}
    assert "- `verdicts_are_stable`: not met (reason: no_repeat_runs)" in md

    # repeat runs in arm kb only: the no_kb denominator is zero, still not met
    code, report, _, _ = _run(tmp_path, doc, records + [_rec("F0", "kb", PF, run=2)], name="kbonly")
    assert code == 0
    assert report["m4"]["kb"] == {"equal": 1, "compared": 1}
    line = report["lines"]["verdicts_are_stable"]
    assert line["state"] == "not met" and line["reason"] == "no_repeat_runs"


# ---------------------------------------------------------------------------- keep


def test_keep_needs_all_three_lines(tmp_path):
    code, report, md, _ = _run(tmp_path, _all_met_doc(), _all_met_records(), name="all")
    assert code == 0
    assert _states(report) == dict.fromkeys(LINE_NAMES, "met")
    assert report["keep"] is True
    assert "keep: true" in md

    def replace(records, eid, arm, run, verdict):
        out = [r for r in records if not (r["episode_id"] == eid and r["arm"] == arm and r["run"] == run)]
        return out + [_rec(eid, arm, verdict, run)]

    breakers = {
        # kb newly dismisses label-true T1
        "no_true_alarm_lost": replace(_all_met_records(), "T1", "kb", 1, LFA),
        # kb recognises one false alarm fewer: 8/10 vs 2/10, bounds overlap
        "more_false_alarms_recognised": replace(_all_met_records(), "F8", "kb", 1, CT),
        # kb run 2 of T0 differs from run 1: kb 1/2 < no_kb 2/2
        "verdicts_are_stable": replace(_all_met_records(), "T0", "kb", 2, CT),
    }
    for broken, records in breakers.items():
        code, report, md, _ = _run(tmp_path, _all_met_doc(), records, name=broken)
        assert code == 0
        expected = dict.fromkeys(LINE_NAMES, "met") | {broken: "not met"}
        assert _states(report) == expected, broken
        assert report["keep"] is False, broken
        assert "keep: false" in md


# ---------------------------------------------------------------------------- refusals


def test_dev_episode_in_verdict_file_is_refused(tmp_path, capsys):
    records = _all_met_records() + _pair("D0", PF, PF)  # D0 is in the dev part
    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)
    assert code == 2
    assert report is None and md is None
    err = capsys.readouterr().err
    assert "'D0' is a dev episode" in err


def test_missing_arm_is_refused(tmp_path, capsys):
    # test episode F5 has run 1 of no_kb but not of kb (it has run 2 of kb, which does not count)
    records = [r for r in _all_met_records() if not (r["episode_id"] == "F5" and r["arm"] == "kb")]
    records.append(_rec("F5", "kb", CT, run=2))
    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)
    assert code == 2
    assert report is None and md is None
    err = capsys.readouterr().err
    assert "test episode 'F5' lacks run 1 of arm kb" in err
    assert "lacks run 1 of arm no_kb" not in err


def test_unknown_episode_is_refused(tmp_path, capsys):
    records = _all_met_records() + _pair("humidity|2030-01-01T00:00:00+00:00", PF, PF)
    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)
    assert code == 2
    assert report is None and md is None
    err = capsys.readouterr().err
    assert "'humidity|2030-01-01T00:00:00+00:00' is not in the episode file" in err


# ---------------------------------------------------------------------------- report


def test_markdown_and_json_hold_the_same_line_states(tmp_path):
    # a mix: line 1 not met (T0 lost), line 2 met, line 3 met
    records = [r for r in _all_met_records() if not (r["episode_id"] == "T0" and r["run"] == 1)]
    records += [_rec("T0", "no_kb", PF), _rec("T0", "kb", LFA)]
    # run 2 of T0 in kb: equal to its run 1 (LFA), so line 3 stays met
    records = [r for r in records if not (r["episode_id"] == "T0" and r["arm"] == "kb" and r["run"] == 2)]
    records.append(_rec("T0", "kb", LFA, run=2))

    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)
    assert code == 0
    parsed = check_report.parse_markdown(md)
    assert _states(report) == {
        "no_true_alarm_lost": "not met",
        "more_false_alarms_recognised": "met",
        "verdicts_are_stable": "met",
    }
    assert parsed["states"] == _states(report)
    assert parsed["keep"] is report["keep"] is False

    lines = md.splitlines()
    assert lines[0].startswith("# ")
    assert lines[1] == LABELS_NOTE
    assert lines[2] == f"Cited chunks not reviewed: {report['m3']['cited_not_reviewed']}."
    assert lines[3] == f"Cited chunks with licence_status not checked: {report['m3']['cited_licence_not_checked']}."
    assert report["labels_note"] == LABELS_NOTE
    assert M5_M6_NOTE in lines and report["m5_m6"] == M5_M6_NOTE
    # same figures: M1 counts and M4 agreement appear in the Markdown as in the JSON
    kb_false = report["m1"]["kb"]["false"]
    assert kb_false == {PF: 0, LFA: 9, CT: 1}
    assert f"| kb | false | {kb_false[PF]} | {kb_false[LFA]} | {kb_false[CT]} |" in lines
    assert f"- kb: {report['m4']['kb']['equal']} equal of {report['m4']['kb']['compared']} compared" in lines


def test_check_report_detects_an_edited_line(tmp_path, capsys):
    code, report, md, paths = _run(tmp_path, _all_met_doc(), _all_met_records())
    assert code == 0 and report["keep"] is True
    args = ["--episodes", str(paths["episodes"]), "--verdicts", str(paths["verdicts"])]

    assert check_report.main(["--report", str(paths["json"]), *args]) == 0
    assert check_report.main(["--report", str(paths["md"]), *args]) == 0

    # JSON: a line state edited
    edited = json.loads(paths["json"].read_text())
    edited["lines"]["verdicts_are_stable"]["state"] = "not met"
    bad_json = tmp_path / "edited.json"
    bad_json.write_text(json.dumps(edited))
    capsys.readouterr()
    assert check_report.main(["--report", str(bad_json), *args]) == 1
    assert "verdicts_are_stable" in capsys.readouterr().err

    # JSON: a figure of a line edited, state unchanged
    edited = json.loads(paths["json"].read_text())
    edited["lines"]["more_false_alarms_recognised"]["figures"]["kb"]["likely_false_alarm"] = 10
    bad_fig = tmp_path / "edited_figure.json"
    bad_fig.write_text(json.dumps(edited))
    assert check_report.main(["--report", str(bad_fig), *args]) == 1

    # Markdown: a line state edited
    bad_md = tmp_path / "edited.md"
    bad_md.write_text(md.replace("- `no_true_alarm_lost`: met", "- `no_true_alarm_lost`: not met"))
    assert bad_md.read_text() != md
    capsys.readouterr()
    assert check_report.main(["--report", str(bad_md), *args]) == 1
    assert "no_true_alarm_lost" in capsys.readouterr().err


def test_m3_counts_cited_chunks_with_unchecked_licence(tmp_path):
    # arm kb cites 6 chunks in all: 3 with licence_status unchecked, 2 not reviewed;
    # one cite is in a run-2 record. The no_kb record's unchecked cite is not arm kb and is not counted.
    records = _all_met_records()
    extra = {
        ("F2", "kb", 1): [_chunk("playbook", "reviewed", "unchecked"), _chunk("textbook", "unreviewed", "unchecked")],
        ("F3", "kb", 1): [_chunk("textbook", "reviewed", "checked"), _chunk("site_profile", "unreviewed", "checked")],
        ("F0", "kb", 2): [_chunk("textbook", "reviewed", "unchecked")],
        ("F4", "kb", 1): [_chunk("playbook", "reviewed", "checked")],
        ("F5", "no_kb", 1): [_chunk("textbook", "unreviewed", "unchecked")],
    }
    for r in records:
        key = (r["episode_id"], r["arm"], r["run"])
        if key in extra:
            r["cited"] = extra[key]
            r["reason"] = "cites_unchecked_licence" if any(c["licence_status"] == "unchecked" for c in extra[key]) else None

    code, report, md, _ = _run(tmp_path, _all_met_doc(), records)
    assert code == 0
    m3 = report["m3"]
    assert m3["cited_total"] == 6
    assert m3["cited_licence_not_checked"] == 3
    assert m3["cited_not_reviewed"] == 2
    assert m3["cited_per_collection"] == {"playbook": 2, "site_profile": 1, "textbook": 3}
    assert m3["reasons"]["cites_unchecked_licence"] == 2
    lines = md.splitlines()
    assert lines[3] == "Cited chunks with licence_status not checked: 3."
    assert lines[2] == "Cited chunks not reviewed: 2."
    assert "Cited chunks with licence_status not checked: 3" in lines[4:]  # the M3 section
