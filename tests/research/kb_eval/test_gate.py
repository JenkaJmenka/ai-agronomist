"""Tests of the KB keep-gate reading (ADR-072 section 5, task KB-12).

Every report here is made by ``score.score`` (or the ``score`` command) on synthetic episodes and verdict
records built in the test, so the gate is read on what the scorer really writes. Nothing is read from a
result file.
"""

from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path

import pytest

from tests.research.kb_eval import gate, score

PF, LFA, CT = "plausible_fault", "likely_false_alarm", "cannot_tell"

# ---------------------------------------------------------------------------- builders (shapes of test_score.py)

TRUE_IDS = ["T0", "T1", "T2"]
FALSE_IDS = [f"F{i}" for i in range(10)]
UNCLEAR_IDS = ["U0", "U1"]
REPEAT_IDS = ["T0", "F0", "F1", "F2", "U0"]  # run 2 of both arms: 15 + 5 = 20 calls per arm
KB_CALLS = 20


def _episode_doc():
    spec = [(e, "true", "test") for e in TRUE_IDS]
    spec += [(e, "false", "test") for e in FALSE_IDS]
    spec += [(e, "unclear", "test") for e in UNCLEAR_IDS]
    spec += [("D0", "false", "dev")]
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
                "repeat": eid in REPEAT_IDS,
                "arm_order": ["no_kb", "kb"],
            }
            for i, (eid, label, part) in enumerate(spec)
        ],
    }


def _rec(eid, arm, verdict, run=1, *, reason=None, cited=()):
    return {
        "episode_id": eid,
        "arm": arm,
        "run": run,
        "verdict": verdict,
        "reason": reason,
        "cited": list(cited),
        "input_tokens": 100,
        "output_tokens": 10,
    }


def _chunk(citation):
    return {"citation": citation, "collection": "playbook", "review_status": "reviewed", "licence_status": "checked"}


CITED = {"T0": ["GH-1"], "F0": ["GH-1", "GH-2"], "F1": ["GH-1"], "F2": ["GH-3"]}


def _records(
    *,
    kb_false_lfa=9,
    no_kb_false_lfa=2,
    true_kb=None,
    true_no_kb=None,
    unclear_kb=(CT, CT),
    unclear_no_kb=(CT, CT),
    form=(),
    kb_unstable=False,
):
    """Verdict records of the scenario.

    Defaults meet all of K1-K4 and K6: no label-true episode dismissed, kb 9/10 against no_kb 2/10 on the
    label-false episodes (kb Wilson lower 0.5958 > no_kb Wilson upper 0.5098), run 2 equal to run 1, no
    reason. ``form`` gives reasons to kb records in order: run 1 of F9..F0 first (the answers whose
    loss would lower kb's likely_false_alarm count), then the others.
    """
    run1 = {"no_kb": {}, "kb": {}}
    for e in TRUE_IDS:
        run1["kb"][e] = (true_kb or {}).get(e, PF)
        run1["no_kb"][e] = (true_no_kb or {}).get(e, PF)
    for i, e in enumerate(FALSE_IDS):
        run1["kb"][e] = LFA if i < kb_false_lfa else CT
        run1["no_kb"][e] = LFA if i < no_kb_false_lfa else CT
    for e, a, b in zip(UNCLEAR_IDS, unclear_kb, unclear_no_kb):
        run1["kb"][e], run1["no_kb"][e] = a, b

    recs = []
    for arm in score.ARMS:
        for e, v in run1[arm].items():
            recs.append(_rec(e, arm, v, cited=[_chunk(c) for c in CITED.get(e, [])] if arm == "kb" else ()))
        for e in REPEAT_IDS:
            v = run1[arm][e]
            if arm == "kb" and kb_unstable and e == "F0":
                v = CT if v != CT else PF
            recs.append(_rec(e, arm, v, run=2))

    kb = [r for r in recs if r["arm"] == "kb"]
    assert len(kb) == KB_CALLS
    order = sorted(kb, key=lambda r: (r["run"], r["episode_id"] not in FALSE_IDS, -FALSE_IDS.index(r["episode_id"]) if r["episode_id"] in FALSE_IDS else 0))
    assert len(form) <= len(order)
    for r, reason in zip(order, form):
        r["reason"] = reason
    return recs


def _read(m5=(16, 20), reader="A. Reader", **kw):
    """(report, result): the scorer's report on the scenario and the gate's reading of it."""
    records = _records(**kw)
    report = score.score(_episode_doc(), records)
    return report, gate.decide(report, records, m5, reader)


def _states(result):
    return {name: c["state"] for name, c in result["conditions"].items()}


ALL_NAMES = [
    "no_gain_on_false",
    "true_alarms_lost",
    "claims_unsupported",
    "no_true_alarm_lost",
    "more_false_alarms_recognised",
    "verdicts_are_stable",
    "true_alarms_kept",
    "claims_supported",
    "answers_not_lost_to_form",
]


# ---------------------------------------------------------------------------- the rule


def test_retire_on_no_gain_on_false():
    for kb, no_kb in ((2, 2), (1, 2)):
        report, res = _read(kb_false_lfa=kb, no_kb_false_lfa=no_kb)
        fig = report["lines"]["more_false_alarms_recognised"]["figures"]
        assert (fig["kb"]["likely_false_alarm"], fig["no_kb"]["likely_false_alarm"]) == (kb, no_kb)
        assert res["conditions"]["no_gain_on_false"]["state"] == "met"
        assert res["conditions"]["no_gain_on_false"]["figures"]["kb_likely_false_alarm"] == kb
        # nothing else retires, and K6 is met: R1 alone gives the word.
        assert res["conditions"]["true_alarms_lost"]["state"] == "not met"
        assert res["conditions"]["claims_unsupported"]["state"] == "not met"
        assert res["conditions"]["answers_not_lost_to_form"]["state"] == "met"
        assert res["decision"] == "retire"
        assert res["named"] == ["no_gain_on_false"]
        assert res["reason"] is None


def test_one_more_recognised_false_episode_is_hold_not_retire():
    report, res = _read(kb_false_lfa=3, no_kb_false_lfa=2)
    assert report["lines"]["more_false_alarms_recognised"]["state"] == "not met"
    assert res["conditions"]["no_gain_on_false"]["state"] == "not met"
    assert res["decision"] == "hold"
    assert res["named"] == ["more_false_alarms_recognised"]


def test_retire_on_two_true_alarms_lost_and_hold_on_one():
    report, res = _read(true_kb={"T0": LFA, "T1": LFA})
    assert report["lines"]["no_true_alarm_lost"]["figures"]["lost"] == ["T0", "T1"]
    assert res["conditions"]["true_alarms_lost"]["state"] == "met"
    assert res["decision"] == "retire"
    assert "true_alarms_lost" in res["named"]

    report, res = _read(true_kb={"T0": LFA})
    assert report["lines"]["no_true_alarm_lost"]["figures"]["lost"] == ["T0"]
    assert res["conditions"]["true_alarms_lost"]["state"] == "not met"
    assert res["decision"] == "hold"
    assert res["named"] == ["no_true_alarm_lost"]


def test_retire_on_m5_below_three_fifths():
    _, res = _read(m5=(11, 20))
    assert res["conditions"]["claims_unsupported"]["state"] == "met"
    assert res["decision"] == "retire"
    assert res["named"] == ["claims_unsupported"]

    _, res = _read(m5=(12, 20))
    assert res["conditions"]["claims_unsupported"]["state"] == "not met"
    assert res["decision"] != "retire"
    assert res["decision"] == "hold"


def test_form_loss_gives_hold_before_no_gain():
    # 5 of 20 kb records lost to form (uncited_claim), and kb recognises no more false episodes than no_kb.
    report, res = _read(kb_false_lfa=2, no_kb_false_lfa=2, form=["uncited_claim"] * 5)
    assert report["m3"]["reasons"]["uncited_claim"] == 5
    assert report["m7"]["kb"]["calls"] == KB_CALLS
    assert res["conditions"]["answers_not_lost_to_form"]["state"] == "not met"
    assert res["conditions"]["answers_not_lost_to_form"]["figures"]["fraction"] == "1/4"
    assert res["conditions"]["no_gain_on_false"]["state"] == "met"  # R1 holds, but K6 is read first
    assert res["decision"] == "hold"
    assert res["reason"] == "answers_lost_to_form"
    assert "answers_not_lost_to_form" in res["named"]


def test_two_true_alarms_lost_retires_even_with_form_loss():
    report, res = _read(true_kb={"T0": LFA, "T1": LFA}, form=["uncited_claim"] * 5)
    assert report["m3"]["reasons"]["uncited_claim"] == 5
    assert res["conditions"]["answers_not_lost_to_form"]["state"] == "not met"
    assert res["conditions"]["true_alarms_lost"]["state"] == "met"
    assert res["decision"] == "retire"
    assert res["reason"] is None
    assert res["named"] == ["true_alarms_lost"]


def test_keep_needs_all_six_conditions():
    report, res = _read()
    assert report["keep"] is True
    assert [res["conditions"][n]["state"] for n in ALL_NAMES[3:]] == ["met"] * 6
    assert [res["conditions"][n]["state"] for n in ALL_NAMES[:3]] == ["not met"] * 3
    assert res["decision"] == "keep"
    assert res["named"] == []

    breaks = {
        "no_true_alarm_lost": dict(true_kb={"T0": LFA}),
        "more_false_alarms_recognised": dict(kb_false_lfa=3),
        "verdicts_are_stable": dict(kb_unstable=True),
        "true_alarms_kept": dict(true_kb={"T0": LFA, "T1": LFA}, true_no_kb={"T0": LFA, "T1": LFA}),
        "claims_supported": dict(m5=(15, 20)),
        "answers_not_lost_to_form": dict(form=["schema"] * 5),
    }
    assert set(breaks) == set(ALL_NAMES[3:])
    for name, kw in breaks.items():
        _, res = _read(**kw)
        assert res["conditions"][name]["state"] == "not met", name
        assert res["decision"] != "keep", name
        assert res["decision"] == "hold", name
        assert res["named"] == [name], name


def test_true_alarms_kept_is_absolute():
    both = {"T0": LFA, "T1": LFA}
    report, res = _read(true_kb=both, true_no_kb=both)
    assert report["lines"]["no_true_alarm_lost"]["state"] == "met"
    assert report["m1"]["kb"]["true"][LFA] == 2
    assert res["conditions"]["no_true_alarm_lost"]["state"] == "met"
    assert res["conditions"]["true_alarms_kept"]["state"] == "not met"
    assert res["conditions"]["true_alarms_kept"]["figures"]["kb_true_likely_false_alarm"] == 2
    assert res["decision"] != "keep"
    assert "true_alarms_kept" in res["named"]


def test_m5_not_read_is_never_keep():
    _, control = _read(m5=(16, 20))
    assert control["decision"] == "keep"
    for m5 in (None, (0, 0)):
        _, res = _read(m5=m5)
        assert res["conditions"]["claims_supported"]["state"] == "not read"
        assert res["conditions"]["claims_unsupported"]["state"] == "not read"
        assert res["decision"] == "hold"
        assert res["named"] == ["claims_supported"]


def test_m5_between_the_thresholds_is_hold():
    for m5 in ((12, 20), (15, 20)):
        _, res = _read(m5=m5)
        assert res["conditions"]["claims_supported"]["state"] == "not met", m5
        assert res["conditions"]["claims_unsupported"]["state"] == "not met", m5
        assert res["decision"] == "hold", m5
        assert res["named"] == ["claims_supported"], m5
    _, res = _read(m5=(16, 20))
    assert res["conditions"]["claims_supported"]["state"] == "met"
    assert res["decision"] == "keep"


def test_exactly_one_fifth_form_loss_is_still_met():
    # One record of each form reason: 4 of 20 = 1/5; a non-form reason is not counted.
    four = list(gate.FORM_REASONS) + ["timeout"]
    report, res = _read(form=four)
    assert sum(report["m3"]["reasons"].get(r, 0) for r in gate.FORM_REASONS) == 4
    assert report["m3"]["reasons"]["timeout"] == 1
    k6 = res["conditions"]["answers_not_lost_to_form"]
    assert k6["figures"]["form_records"] == 4
    assert k6["figures"]["fraction"] == "1/5"
    assert k6["state"] == "met"
    assert res["decision"] == "keep"

    _, res = _read(form=four + ["schema"])
    assert res["conditions"]["answers_not_lost_to_form"]["figures"]["fraction"] == "1/4"
    assert res["conditions"]["answers_not_lost_to_form"]["state"] == "not met"
    assert res["decision"] == "hold"
    assert res["reason"] == "answers_lost_to_form"


def test_unclear_counts_are_reported_and_change_no_decision():
    for kw in ({}, dict(kb_false_lfa=3), dict(kb_false_lfa=2)):  # keep, hold, retire
        _, a = _read(unclear_kb=(CT, CT), unclear_no_kb=(CT, CT), **kw)
        _, b = _read(unclear_kb=(LFA, PF), unclear_no_kb=(LFA, LFA), **kw)
        assert a["decision"] == b["decision"]
        assert a["named"] == b["named"]
        assert _states(a) == _states(b)
        assert a["unclear"] == {"no_kb": {PF: 0, LFA: 0, CT: 2}, "kb": {PF: 0, LFA: 0, CT: 2}}
        assert b["unclear"] == {"no_kb": {PF: 0, LFA: 2, CT: 0}, "kb": {PF: 1, LFA: 1, CT: 0}}
    assert {_read()[1]["decision"], _read(kb_false_lfa=3)[1]["decision"], _read(kb_false_lfa=2)[1]["decision"]} == {
        "keep",
        "hold",
        "retire",
    }


def test_reasons_per_arm_and_citations_are_counted():
    _, res = _read(form=["uncited_claim", "uncited_claim", "schema"])
    assert res["reasons_per_arm"]["kb"] == {"(none)": 17, "schema": 1, "uncited_claim": 2}
    assert res["reasons_per_arm"]["no_kb"] == {"(none)": 20}
    assert res["cited_per_citation"] == {"GH-1": 3, "GH-2": 1, "GH-3": 1}
    assert list(res["cited_per_citation"]) == ["GH-1", "GH-2", "GH-3"]
    assert res["m5"] == {"supported": 16, "read": 20, "reader": "A. Reader"}


def test_decide_refuses_an_m5_out_of_range():
    records = _records()
    report = score.score(_episode_doc(), records)
    for bad in ((21, 20), (-1, 20), (True, 20), (1.0, 2)):
        with pytest.raises(ValueError):
            gate.decide(report, records, bad)


def test_k6_not_met_without_kb_calls():
    records = _records()
    report = score.score(_episode_doc(), records)
    report["m7"]["kb"]["calls"] = 0  # no real verdict file gives this: the scorer refuses missing kb runs
    res = gate.decide(report, records, (16, 20))
    assert res["conditions"]["answers_not_lost_to_form"]["state"] == "not met"
    assert res["decision"] == "hold"


# ---------------------------------------------------------------------------- the command


def _files(tmp_path: Path, records, name="v"):
    ep = tmp_path / f"{name}_episodes.json"
    ep.write_text(json.dumps(_episode_doc()))
    vf = tmp_path / f"{name}_verdicts.jsonl"
    vf.write_text("".join(json.dumps(r) + "\n" for r in records))
    rep = tmp_path / f"{name}_report.json"
    code = score.main(
        ["--episodes", str(ep), "--verdicts", str(vf), "--out-json", str(rep), "--out-md", str(tmp_path / f"{name}_report.md")]
    )
    assert code == 0
    return ep, vf, rep


def _gate(tmp_path, ep, vf, rep, *extra, name="g"):
    out_json, out_md = tmp_path / f"{name}.json", tmp_path / f"{name}.md"
    code = gate.main(
        ["--report", str(rep), "--episodes", str(ep), "--verdicts", str(vf), "--out-json", str(out_json), "--out-md", str(out_md), *extra]
    )
    return code, out_json, out_md


M5_ARGS = ("--m5-supported", "16", "--m5-read", "20", "--m5-reader", "A. Reader")


def test_command_refuses_a_report_that_differs_from_the_verdicts(tmp_path, capsys):
    ep, vf, rep = _files(tmp_path, _records())
    code, oj, om = _gate(tmp_path, ep, vf, rep, *M5_ARGS, name="ok")
    assert code == 0 and oj.exists() and om.exists()
    assert "decision: keep" in capsys.readouterr().err

    doc = json.loads(rep.read_text())
    assert doc["lines"]["verdicts_are_stable"]["state"] == "met"
    doc["lines"]["verdicts_are_stable"]["state"] = "not met"
    edited = tmp_path / "edited.json"
    edited.write_text(json.dumps(doc))
    code, oj, om = _gate(tmp_path, ep, vf, edited, *M5_ARGS, name="bad")
    assert code == 2
    assert not oj.exists() and not om.exists()
    assert "verdicts_are_stable" in capsys.readouterr().err

    # a count the gate reads but check_report does not compare (m1) is compared too
    doc = json.loads(rep.read_text())
    doc["m1"]["kb"]["true"][LFA] = 0 if doc["m1"]["kb"]["true"][LFA] else 2
    edited.write_text(json.dumps(doc))
    code, oj, om = _gate(tmp_path, ep, vf, edited, *M5_ARGS, name="bad_m1")
    assert code == 2 and not oj.exists() and not om.exists()

    # inputs the scorer refuses: a dev episode in the verdict file
    vf_dev = tmp_path / "dev.jsonl"
    vf_dev.write_text(vf.read_text() + json.dumps(_rec("D0", "kb", CT)) + "\n")
    code, oj, om = _gate(tmp_path, ep, vf_dev, rep, *M5_ARGS, name="dev")
    assert code == 2 and not oj.exists() and not om.exists()

    # a report that is not JSON
    md = tmp_path / "v_report.md"
    code, oj, om = _gate(tmp_path, ep, vf, md, *M5_ARGS, name="md")
    assert code == 2 and not oj.exists() and not om.exists()


def test_command_needs_the_m5_arguments_together_and_a_reader(tmp_path, capsys):
    ep, vf, rep = _files(tmp_path, _records())
    bad = {
        "only_supported": ("--m5-supported", "16"),
        "only_read": ("--m5-read", "20"),
        "no_reader": ("--m5-supported", "16", "--m5-read", "20"),
        "k_above_n": ("--m5-supported", "21", "--m5-read", "20", "--m5-reader", "A"),
        "negative": ("--m5-supported", "-1", "--m5-read", "20", "--m5-reader", "A"),
    }
    for name, extra in bad.items():
        code, oj, om = _gate(tmp_path, ep, vf, rep, *extra, name=name)
        assert code == 2, name
        assert not oj.exists() and not om.exists(), name

    code, oj, _ = _gate(tmp_path, ep, vf, rep, *M5_ARGS, name="good")
    assert code == 0
    assert json.loads(oj.read_text())["m5"] == {"supported": 16, "read": 20, "reader": "A. Reader"}

    code, oj, om = _gate(tmp_path, ep, vf, rep, name="none")
    assert code == 0
    got = json.loads(oj.read_text())
    assert got["m5"] == {"supported": None, "read": None, "reader": None}
    assert got["decision"] == "hold"
    assert "M5 was not read." in om.read_text()
    assert capsys.readouterr().err.strip().endswith("decision: hold")


_COND_RE = re.compile(r"^- (?P<id>[RK]\d) `(?P<name>[a-z_]+)`: (?P<state>not met|not read|met) — ")


def test_markdown_and_json_hold_the_same_decision_and_condition_states(tmp_path, capsys):
    scenarios = {
        "keep": dict(),
        "hold": dict(kb_false_lfa=3),
        "retire": dict(kb_false_lfa=2),
        "form": dict(form=["unknown_citation"] * 6),
    }
    seen = set()
    for name, kw in scenarios.items():
        ep, vf, rep = _files(tmp_path, _records(**kw), name=name)
        code, oj, om = _gate(tmp_path, ep, vf, rep, *M5_ARGS, name=f"g_{name}")
        assert code == 0
        err = capsys.readouterr().err
        res, md = json.loads(oj.read_text()), om.read_text()
        lines = md.splitlines()
        assert lines[0] == "# KB keep-gate reading (ADR-072 section 5)"
        body = [x for x in lines[1:] if x.strip()]
        assert body[0] == f"decision: {res['decision']}"
        assert body[1] == "This is a reading by a fixed rule. Eugene decides."
        assert body[2] == score.LABELS_NOTE
        assert "M5 read by A. Reader: 16 of 20 claims supported." in md
        assert f"decision: {res['decision']}" in err
        md_states = {m["name"]: m["state"] for m in map(_COND_RE.match, lines) if m}
        assert list(md_states) == ALL_NAMES
        assert md_states == _states(res)
        assert "## Label unclear" in md and "- kb: plausible_fault 0, likely_false_alarm 0, cannot_tell 2" in md
        assert "## Records per reason and arm" in md
        assert "- GH-1: 3" in md
        seen.add(res["decision"])
        if name == "form":
            assert res["reason"] == "answers_lost_to_form"
            assert "Reason: answers_lost_to_form." in md
    assert seen == {"keep", "hold", "retire"}


def test_constants_are_those_of_adr_072():
    assert gate.M5_KEEP_MIN == Fraction(4, 5)
    assert gate.M5_RETIRE_BELOW == Fraction(3, 5)
    assert gate.TRUE_LFA_MAX == Fraction(1)
    assert gate.TRUE_LOST_RETIRE == Fraction(2)
    assert gate.FORM_LOST_MAX == Fraction(1, 5)
    for c in (gate.M5_KEEP_MIN, gate.M5_RETIRE_BELOW, gate.TRUE_LFA_MAX, gate.TRUE_LOST_RETIRE, gate.FORM_LOST_MAX):
        assert isinstance(c, Fraction)
    assert gate.FORM_REASONS == ("schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref")
    assert gate.constants() == {
        "M5_KEEP_MIN": "4/5",
        "M5_RETIRE_BELOW": "3/5",
        "TRUE_LFA_MAX": "1/1",
        "TRUE_LOST_RETIRE": "2/1",
        "FORM_LOST_MAX": "1/5",
        "FORM_REASONS": ["schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref"],
    }
