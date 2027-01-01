"""Tests of ai_check/score.py (ADR-113 D8; PC-4). No paid call: every input is built in tmp_path.

The committed run-1 report is read (never written) where a test names it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest

from tests.research.ai_review_eval.run import ARMS, RECORD_KEYS
from tests.research.control_set.ai_check import score
from tests.research.control_set.run import REPO_ROOT

WITH, WITHOUT = ARMS
RUN1_REPORT = REPO_ROOT / "tests" / "research" / "results" / "ai_review_run1_report.json"
PHRASE = "AI review, not a human label and not ground truth"
GATE_WORDS = re.compile(r"keep|hold|retire|decision|gate", re.IGNORECASE)
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")

PF, LFA, CT, UNK = "plausible_fault", "likely_false_alarm", "cannot_tell", "unknown"


# ---------------------------------------------------------------------------- builders


def eid(n: int) -> str:
    """An episode id of the form of ADR-113 section 4.1, with a timestamp in it."""
    return f"site_detector_episodes|stuck_tolerant|temperature|2026-10-{n:02d}T02:05:00+00:00"


def case(cid: str, expected: str, status: str = "proposed") -> dict[str, Any]:
    return {"case_id": cid, "expected_episodes": "0" if expected == "false" else "1",
            "expected_verdict": expected, "label_status": status, "episodes": 0}


def entry(n: int, cases: Iterable[dict[str, Any]], expected: str | None = None, status: str | None = None) -> dict[str, Any]:
    cs = [{k: c[k] for k in ("case_id", "expected_episodes", "expected_verdict", "label_status")} for c in cases]
    verdicts = {c["expected_verdict"] for c in cs}
    exp = expected or (verdicts.pop() if len(verdicts) == 1 else "conflict")
    st = status or ("confirmed_by_eugene" if all(c["label_status"] == "confirmed_by_eugene" for c in cs) else "proposed")
    onset = eid(n).rsplit("|", 1)[1]
    return {
        "episode_id": eid(n), "channel": "temperature", "channels": ["temperature"], "onset": onset,
        "end": onset.replace("02:05", "05:20"), "table": "site_detector_episodes", "sources": ["stuck_tolerant"],
        "mode": "shadow", "ongoing": False, "cases": cs, "expected_verdict": exp, "label_status": st,
        "split": "test", "repeat": False,
    }


def episode_doc(cases: list[dict[str, Any]], entries: list[dict[str, Any]]) -> dict[str, Any]:
    for c in cases:
        c["episodes"] = sum(1 for e in entries if any(x["case_id"] == c["case_id"] for x in e["cases"]))
    return {
        "source": {"tenant_sha256": "ab" * 32, "control_set_commit": "c0ffee" * 6 + "abcd", "set_version": 2,
                   "cases_sha256": "cd" * 32, "episodes_today_sha256": "ef" * 32},
        "note": "Expected verdicts are proposals taken from the control-set cases, not labels and not ground truth.",
        "episodes": entries,
        "cases": cases,
        "meta": {"episodes": len(entries), "pairs": 0, "in_several_cases": 0, "conflict": 0, "merged_duplicates": 0},
    }


def rec(episode_id: str, arm: str, outcome: str, run: int = 1) -> dict[str, Any]:
    base = {"episode_id": episode_id, "arm": arm, "run": run, "input_tokens": 3000, "output_tokens": 500}
    if outcome == UNK:
        return {**base, "status": UNK, "verdict": None, "confidence": None, "unknown_reason": "no_answer",
                "evidence_refs": None}
    return {**base, "status": "reviewed", "verdict": outcome, "confidence": "medium", "unknown_reason": None,
            "evidence_refs": ["window:episode"]}


def records(outcomes: Mapping[int, str], arms: Iterable[str] = ARMS) -> list[dict[str, Any]]:
    return [rec(eid(n), arm, o) for arm in arms for n, o in outcomes.items()]


def meta(stop: str | None = None) -> dict[str, Any]:
    return {
        "model": "claude-opus-5-5", "prompt_version": "ai-review-2026-12-16.1", "max_output_tokens": 1024,
        "cards_sha256": "12" * 32, "episodes_sha256": "34" * 32, "commit": "56" * 20,
        "price_input": 4.0, "price_output": 20.0, "arms": list(ARMS), "ceiling_usd": 12,
        "go": "go", "go_recorded_utc": "2026-12-30T11:07:54+00:00", "started_utc": "2026-12-30T11:07:54+00:00",
        "ended_utc": "2026-12-30T11:49:13+00:00",
        "calls": {"planned": 10, "recorded": 10, "failed": 0},
        "tokens": {"input": 30000, "output": 5000, "records_without_counts": 0},
        "spend_usd": 0.22,
        "by_arm": {arm: {"input": 15000, "output": 2500, "spend_usd": 0.11} for arm in ARMS},
        "stop": stop,
    }


class Run:
    def __init__(self, tmp_path: Path, doc: Mapping[str, Any], recs: list[dict[str, Any]], meta_doc: Mapping[str, Any]):
        self.dir = tmp_path
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.episodes = tmp_path / "episodes.json"
        self.verdicts = tmp_path / "verdicts.jsonl"
        self.meta = tmp_path / "meta.json"
        self.out_json = tmp_path / "out" / "report.json"
        self.out_md = tmp_path / "out" / "report.md"
        self.out_episodes = tmp_path / "out" / "episodes_ai.json"
        self.episodes.write_text(json.dumps(doc), encoding="utf-8")
        self.verdicts.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
        self.meta.write_text(json.dumps(meta_doc), encoding="utf-8")

    def argv(self, **override: Any) -> list[str]:
        args = {
            "--episodes": self.episodes, "--verdicts": self.verdicts, "--meta": self.meta,
            "--out-json": self.out_json, "--out-md": self.out_md, "--out-episodes": self.out_episodes,
        }
        args.update({"--" + k.replace("_", "-"): v for k, v in override.items()})
        return [x for k, v in args.items() for x in (k, str(v))]

    def __call__(self, capsys: pytest.CaptureFixture[str], **override: Any) -> tuple[int, str]:
        code = score.main(self.argv(**override))
        return code, capsys.readouterr().err

    def report(self) -> dict[str, Any]:
        return json.loads(self.out_json.read_text(encoding="utf-8"))

    def no_output(self) -> bool:
        return not any(p.exists() for p in (self.out_json, self.out_md, self.out_episodes))


def scored(tmp_path: Path, capsys: pytest.CaptureFixture[str], doc: Mapping[str, Any], recs: list[dict[str, Any]],
           meta_doc: Mapping[str, Any] | None = None) -> tuple[Run, dict[str, Any]]:
    run = Run(tmp_path, doc, recs, meta_doc or meta())
    code, err = run(capsys)
    assert code == 0, err
    return run, run.report()


def by_case(report: Mapping[str, Any], arm: str) -> dict[str, dict[str, Any]]:
    cases = report["arms"][arm]["cases"]
    assert cases, "the report has no case line"
    return {c["case_id"]: c for c in cases}


def keys_of(obj: Any) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys_of(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys_of(v)


def mixed_fixture() -> tuple[dict[str, Any], dict[int, str]]:
    """Cases of every kind: false and true readings, a case without episodes, two cases per episode, a conflict."""
    rf, rt, rn, rc = case("R01", "false"), case("R02", "true"), case("R03", "true"), case("R04", "false", "confirmed_by_eugene")
    rp = case("R05", "false")
    entries = [entry(1, [rf]), entry(2, [rf, rt]), entry(3, [rt]), entry(4, [rc]), entry(5, [rt]), entry(6, [rp])]
    return episode_doc([rf, rt, rn, rc, rp], entries), {1: LFA, 2: PF, 3: CT, 4: LFA, 5: UNK, 6: CT}


# ---------------------------------------------------------------------------- readings


def test_case_reading_for_a_false_case(tmp_path, capsys):
    a, d, p, q = case("RF1", "false"), case("RF2", "false"), case("RF3", "false"), case("RF4", "false")
    entries = [entry(1, [a]), entry(2, [a]), entry(3, [d]), entry(4, [d]), entry(5, [p]), entry(6, [p]),
               entry(7, [q]), entry(8, [q])]
    outcomes = {1: LFA, 2: LFA, 3: LFA, 4: PF, 5: LFA, 6: CT, 7: LFA, 8: UNK}
    _, report = scored(tmp_path, capsys, episode_doc([a, d, p, q], entries), records(outcomes))
    for arm in ARMS:
        cases = by_case(report, arm)
        assert cases["RF1"]["reading"] == "agrees"
        assert cases["RF2"]["reading"] == "disagrees"
        assert cases["RF3"]["reading"] == "partly"
        assert cases["RF4"]["reading"] == "partly"
        assert {k: cases["RF3"][k] for k in ("episodes", PF, LFA, CT, UNK, "missing")} == {
            "episodes": 2, PF: 0, LFA: 1, CT: 1, UNK: 0, "missing": 0}
        assert cases["RF2"][PF] == 1 and cases["RF2"][LFA] == 1
        assert cases["RF4"][UNK] == 1
        assert [c["case_id"] for c in report["arms"][arm]["cases"]] == ["RF1", "RF2", "RF3", "RF4"]


def test_case_reading_for_a_true_case(tmp_path, capsys):
    a, d, p = case("RT1", "true"), case("RT2", "true"), case("RT3", "true")
    entries = [entry(1, [a]), entry(2, [a]), entry(3, [d]), entry(4, [d]), entry(5, [p]), entry(6, [p])]
    outcomes = {1: PF, 2: CT, 3: PF, 4: LFA, 5: CT, 6: UNK}
    _, report = scored(tmp_path, capsys, episode_doc([a, d, p], entries), records(outcomes))
    for arm in ARMS:
        cases = by_case(report, arm)
        assert cases["RT1"]["reading"] == "agrees"
        assert cases["RT2"]["reading"] == "disagrees"
        assert cases["RT3"]["reading"] == "partly"
        assert cases["RT3"][PF] == 0 and cases["RT3"][CT] == 1 and cases["RT3"][UNK] == 1
        assert cases["RT1"]["expected_verdict"] == "true"


def test_case_without_episodes_reads_no_episode_today(tmp_path, capsys):
    full, empty = case("R10", "true"), case("R14", "true")
    _, report = scored(tmp_path, capsys, episode_doc([full, empty], [entry(1, [full])]), records({1: PF}))
    for arm in ARMS:
        cases = by_case(report, arm)
        assert cases["R14"]["reading"] == "no episode today"
        assert {k: cases["R14"][k] for k in ("episodes", PF, LFA, CT, UNK, "missing")} == dict.fromkeys(
            ("episodes", PF, LFA, CT, UNK, "missing"), 0)
        assert cases["R10"]["reading"] == "agrees"


# ---------------------------------------------------------------------------- totals


def test_totals_are_split_by_label_status(tmp_path, capsys):
    rp, rt, rc = case("R01", "false"), case("R02", "true"), case("R09", "false", "confirmed_by_eugene")
    entries = [entry(1, [rp]), entry(2, [rp]), entry(3, [rt]), entry(4, [rc]), entry(5, [rc])]
    assert entries[3]["label_status"] == entries[4]["label_status"] == "confirmed_by_eugene"
    outcomes = {1: LFA, 2: CT, 3: PF, 4: LFA, 5: PF}
    _, report = scored(tmp_path, capsys, episode_doc([rp, rt, rc], entries), records(outcomes))
    for arm in ARMS:
        totals = report["arms"][arm]["totals"]
        assert set(totals) == {"proposed", "confirmed_by_eugene"}
        prop, conf = totals["proposed"], totals["confirmed_by_eugene"]
        assert {k: prop["false_called_false"][k] for k in ("k", "n")} == {"k": 1, "n": 2}
        assert prop["true_called_true"] == {"k": 1, "n": 1}
        assert prop["table"] == {"false": {PF: 0, LFA: 1, CT: 1, UNK: 0}, "true": {PF: 1, LFA: 0, CT: 0, UNK: 0}}
        assert {k: conf["false_called_false"][k] for k in ("k", "n")} == {"k": 1, "n": 2}
        assert conf["true_called_true"] == {"k": 0, "n": 0}
        assert conf["table"] == {"false": {PF: 1, LFA: 1, CT: 0, UNK: 0}, "true": dict.fromkeys((PF, LFA, CT, UNK), 0)}
        assert 0 < prop["false_called_false"]["wilson_lower"] < 0.5 < prop["false_called_false"]["wilson_upper"] <= 1


def test_confirmed_block_is_present_and_empty_when_no_case_is_confirmed(tmp_path, capsys):
    rp = case("R01", "false")
    _, report = scored(tmp_path, capsys, episode_doc([rp], [entry(1, [rp])]), records({1: LFA}))
    conf = report["arms"][WITH]["totals"]["confirmed_by_eugene"]
    assert conf["false_called_false"] == {"k": 0, "n": 0, "wilson_lower": None, "wilson_upper": None}
    assert conf["true_called_true"] == {"k": 0, "n": 0} and conf["true_called_false"] == {"k": 0, "n": 0}
    assert report["arms"][WITH]["totals"]["proposed"]["false_called_false"]["n"] == 1


def test_episode_in_two_cases_counts_once_in_the_totals(tmp_path, capsys):
    r1, r2 = case("R01", "false"), case("R02", "false")
    entries = [entry(1, [r1, r2]), entry(2, [r1])]
    _, report = scored(tmp_path, capsys, episode_doc([r1, r2], entries), records({1: LFA, 2: CT}))
    for arm in ARMS:
        cases = by_case(report, arm)
        assert cases["R01"]["episodes"] == 2 and cases["R02"]["episodes"] == 1
        assert cases["R01"][LFA] == 1 and cases["R02"][LFA] == 1
        prop = report["arms"][arm]["totals"]["proposed"]
        assert {k: prop["false_called_false"][k] for k in ("k", "n")} == {"k": 1, "n": 2}
        assert sum(prop["table"]["false"].values()) == 2


def test_conflict_entries_are_in_no_total(tmp_path, capsys):
    rf, rt = case("RA", "false"), case("RB", "true")
    entries = [entry(1, [rf, rt]), entry(2, [rf])]
    assert entries[0]["expected_verdict"] == "conflict"
    _, report = scored(tmp_path, capsys, episode_doc([rf, rt], entries), records({1: PF, 2: LFA}))
    for arm in ARMS:
        block = report["arms"][arm]
        cases = by_case(report, arm)
        # counted under each case with that case's own expectation
        assert cases["RA"]["episodes"] == 2 and cases["RA"]["reading"] == "disagrees"
        assert cases["RB"]["episodes"] == 1 and cases["RB"]["reading"] == "agrees"
        assert block["conflict"] == {"n": 1}
        for status, t in block["totals"].items():
            assert t["table"]["true"] == dict.fromkeys((PF, LFA, CT, UNK), 0), status
        prop = block["totals"]["proposed"]
        assert prop["table"]["false"] == {PF: 0, LFA: 1, CT: 0, UNK: 0}
        assert {k: prop["false_called_false"][k] for k in ("k", "n")} == {"k": 1, "n": 1}
        assert prop["true_called_true"] == {"k": 0, "n": 0}


# ---------------------------------------------------------------------------- run 1


def _run1_expected(report: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for arm in ("with_repeats", "no_repeats"):
        for part in ("test", "dev"):
            fr = report["false_recognised"][arm][part]
            true_row = report["outcomes"][arm][part]["true"]
            n_true = sum(v for k, v in true_row.items() if k != "missing")
            out[f"{arm}/{part}"] = {
                "false_called_false": (fr["k"], fr["n"]),
                "true_called_false": (len(report["true_lost"][arm][part]), n_true),
                "true_called_true": (true_row["plausible_fault"], n_true),
            }
    return out


def _run1_seen(block: Mapping[str, Any]) -> dict[str, Any]:
    return {
        f"{arm}/{part}": {name: (f[name]["k"], f[name]["n"]) for name in ("false_called_false", "true_called_false", "true_called_true")}
        for arm, parts in block.items() for part, f in parts.items()
    }


def test_run_1_figures_are_read_from_the_committed_report(tmp_path, capsys):
    committed = json.loads(RUN1_REPORT.read_text(encoding="utf-8"))
    expected = _run1_expected(committed)
    assert len(expected) == 4 and all(v["false_called_false"][1] > 0 and v["true_called_false"][1] > 0 for v in expected.values())
    rp = case("R01", "false")
    run, report = scored(tmp_path, capsys, episode_doc([rp], [entry(1, [rp])]), records({1: LFA}))
    assert _run1_seen(report["run_1"]) == expected
    fr = committed["false_recognised"]["with_repeats"]["test"]
    assert report["run_1"]["with_repeats"]["test"]["false_called_false"]["wilson_lower"] == fr["wilson_lower"]
    md = run.out_md.read_text(encoding="utf-8")
    ff = expected["with_repeats/test"]["false_called_false"]
    assert f"false called false {ff[0]} of {ff[1]}" in md

    # A changed report gives changed figures: they are read at score time, not typed.
    changed = json.loads(json.dumps(committed))
    changed["false_recognised"]["no_repeats"]["dev"]["k"] += 1
    changed["true_lost"]["with_repeats"]["test"].append("x")
    changed["outcomes"]["with_repeats"]["test"]["true"]["plausible_fault"] += 2
    other = tmp_path / "run1_changed.json"
    other.write_text(json.dumps(changed), encoding="utf-8")
    code, err = run(capsys, run1_report=other)
    assert code == 0, err
    seen = _run1_seen(run.report()["run_1"])
    assert seen == _run1_expected(changed) != expected


# ---------------------------------------------------------------------------- completeness


def test_one_arm_run_reports_the_other_arm_as_not_run(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    _, report = scored(tmp_path, capsys, doc, records(outcomes, arms=[WITH]))
    assert report["arms"][WITH]["completeness"] == "complete"
    assert report["arms"][WITHOUT]["completeness"] == "not run"
    without = by_case(report, WITHOUT)
    assert without["R01"]["missing"] == 2 and without["R01"]["reading"] == "incomplete"
    assert without["R03"]["reading"] == "no episode today"
    assert by_case(report, WITH)["R01"]["reading"] == "disagrees"
    assert report["cost"]["calls"] == len(outcomes)


def test_ceiling_stop_counts_missing(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    recs = records(outcomes, arms=[WITH]) + records({1: LFA, 2: PF}, arms=[WITHOUT])
    _, report = scored(tmp_path, capsys, doc, recs, meta("stopped: ceiling; recorded spend USD 11.9 plus the next call's bound"))
    assert report["arms"][WITH]["completeness"] == "complete"
    block = report["arms"][WITHOUT]
    assert block["completeness"] == "stopped at the ceiling"
    cases = by_case(report, WITHOUT)
    assert cases["R01"]["missing"] == 0 and cases["R01"]["reading"] == "disagrees"
    assert cases["R02"]["missing"] == 2 and cases["R02"][PF] == 1 and cases["R02"]["reading"] == "incomplete"
    assert cases["R04"]["missing"] == 1 and cases["R04"]["reading"] == "incomplete"
    assert block["totals"]["proposed"]["missing"] == {"false": 1, "true": 2}
    assert block["totals"]["confirmed_by_eugene"]["missing"] == {"false": 1, "true": 0}
    assert block["totals"]["proposed"]["false_called_false"]["n"] == 1


@pytest.mark.parametrize("stop", [None, "stopped: 3 calls failed in a row (last: timeout)"])
def test_missing_record_without_ceiling_stop_is_refused(tmp_path, capsys, stop):
    doc, outcomes = mixed_fixture()
    recs = records(outcomes, arms=[WITH]) + records({1: LFA, 2: PF}, arms=[WITHOUT])
    run = Run(tmp_path, doc, recs, meta(stop))
    code, err = run(capsys)
    assert code == 2
    assert err.startswith("refused:") and "no_repeats" in err and "stopped: ceiling" in err
    assert run.no_output()


# ---------------------------------------------------------------------------- refusals


def _drop(r: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in r.items() if k != key}


BAD_RECORDS = {
    "a verdict outside the three": lambda: [rec(eid(1), WITH, "maybe")],
    "a key missing": lambda: [_drop(rec(eid(1), WITH, LFA), "confidence")],
    "a reviewed record without evidence_refs": lambda: [{**rec(eid(1), WITH, LFA), "evidence_refs": []}],
    "an unknown record without a reason": lambda: [{**rec(eid(1), WITH, UNK), "unknown_reason": ""}],
    "a status outside the two": lambda: [{**rec(eid(1), WITH, LFA), "status": "done"}],
    "a token count that is text": lambda: [{**rec(eid(1), WITH, LFA), "input_tokens": "3000"}],
    "an episode id that is no string": lambda: [{**rec(eid(1), WITH, LFA), "episode_id": 1}],
    "a run outside 1 and 2": lambda: [rec(eid(1), WITH, LFA, run=3)],
    "a reviewed record with a confidence outside the three": lambda: [{**rec(eid(1), WITH, LFA), "confidence": "sure"}],
    "a reviewed record with an unknown_reason": lambda: [{**rec(eid(1), WITH, LFA), "unknown_reason": "x"}],
    "an unknown record with a verdict": lambda: [{**rec(eid(1), WITH, UNK), "verdict": LFA}],
    "an unknown arm": lambda: [rec(eid(1), "kb", LFA)],
    "an episode id not in the file": lambda: [rec(eid(1), WITH, LFA), rec(eid(9), WITH, LFA)],
    "a repeated record": lambda: [rec(eid(1), WITH, LFA), rec(eid(1), WITH, CT)],
    "a record with run 2": lambda: [rec(eid(1), WITH, LFA), rec(eid(1), WITH, LFA, run=2)],
}


@pytest.mark.parametrize("name", list(BAD_RECORDS))
def test_malformed_or_repeated_record_is_refused(tmp_path, capsys, name):
    rf = case("R01", "false")
    recs = BAD_RECORDS[name]()
    assert all(set(r) <= set(RECORD_KEYS) | {"_line"} for r in recs)
    run = Run(tmp_path, episode_doc([rf], [entry(1, [rf])]), recs, meta())
    code, err = run(capsys)
    assert code == 2, name
    assert err.startswith("refused:"), err
    assert run.no_output()


def test_a_well_formed_record_set_is_not_refused(tmp_path, capsys):
    """The control of the refusal tests: the same fixture with good records scores."""
    rf = case("R01", "false")
    _, report = scored(tmp_path, capsys, episode_doc([rf], [entry(1, [rf])]), [rec(eid(1), WITH, LFA)])
    assert by_case(report, WITH)["R01"]["reading"] == "agrees"


@pytest.mark.parametrize("what", ["price_input", "price_output", "spend_usd", "run1", "episodes", "verdicts-json"])
def test_other_unusable_inputs_are_refused(tmp_path, capsys, what):
    rf = case("R01", "false")
    doc = episode_doc([rf], [entry(1, [rf])])
    m = meta()
    if what in ("price_input", "price_output", "spend_usd"):
        m[what] = "4"
    if what == "episodes":
        doc["episodes"][0]["cases"][0]["case_id"] = "R99"
    run = Run(tmp_path, doc, records({1: LFA}), m)
    override: dict[str, Any] = {}
    if what == "run1":
        bad = json.loads(RUN1_REPORT.read_text(encoding="utf-8"))
        del bad["true_lost"]
        override["run1_report"] = tmp_path / "run1.json"
        override["run1_report"].write_text(json.dumps(bad), encoding="utf-8")
    if what == "verdicts-json":
        run.verdicts.write_text("{not json\n", encoding="utf-8")
    code, err = run(capsys, **override)
    assert code == 2 and err.startswith("refused:"), err
    assert run.no_output()


def _bad_doc(name: str) -> Any:
    rf = case("R01", "false")
    doc = episode_doc([rf], [entry(1, [rf])])
    ep, cs = doc["episodes"][0], doc["cases"][0]
    if name == "no cases list":
        del doc["cases"]
    elif name == "a case without an id":
        del cs["case_id"]
    elif name == "a case listed twice":
        doc["cases"].append(dict(cs))
    elif name == "a case with expected_verdict conflict":
        cs["expected_verdict"] = "conflict"
    elif name == "a case with another label status":
        cs["label_status"] = "confirmed"
    elif name == "an entry without an id":
        del ep["episode_id"]
    elif name == "an entry listed twice":
        doc["episodes"].append(dict(ep))
    elif name == "an entry with expected_verdict unclear":
        ep["expected_verdict"] = "unclear"
    elif name == "an entry with another label status":
        ep["label_status"] = "rule"
    elif name == "an entry without cases":
        ep["cases"] = []
    return doc


BAD_DOCS = [
    "no cases list", "a case without an id", "a case listed twice", "a case with expected_verdict conflict",
    "a case with another label status", "an entry without an id", "an entry listed twice",
    "an entry with expected_verdict unclear", "an entry with another label status", "an entry without cases",
]


@pytest.mark.parametrize("name", BAD_DOCS)
def test_malformed_episode_file_is_refused(tmp_path, capsys, name):
    run = Run(tmp_path, _bad_doc(name), records({1: LFA}, arms=[WITH]), meta())
    code, err = run(capsys)
    assert code == 2 and err.startswith("refused:"), (name, err)
    assert run.no_output()


@pytest.mark.parametrize("what", ["meta-not-object", "run1-part-missing", "run1-k-text", "verdicts-missing"])
def test_unusable_meta_or_run1_shape_is_refused(tmp_path, capsys, what):
    rf = case("R01", "false")
    run = Run(tmp_path, episode_doc([rf], [entry(1, [rf])]), records({1: LFA}), meta())
    override: dict[str, Any] = {}
    bad = json.loads(RUN1_REPORT.read_text(encoding="utf-8"))
    if what == "meta-not-object":
        run.meta.write_text("[1, 2]", encoding="utf-8")
    elif what == "run1-part-missing":
        del bad["outcomes"]["no_repeats"]["dev"]
    elif what == "run1-k-text":
        bad["false_recognised"]["with_repeats"]["test"]["k"] = "many"
    elif what == "verdicts-missing":
        run.verdicts.unlink()
    if what.startswith("run1"):
        override["run1_report"] = tmp_path / "run1.json"
        override["run1_report"].write_text(json.dumps(bad), encoding="utf-8")
    code, err = run(capsys, **override)
    assert code == 2 and err.startswith("refused:"), err
    assert run.no_output()


def test_two_equal_output_paths_are_refused(tmp_path, capsys):
    rf = case("R01", "false")
    run = Run(tmp_path, episode_doc([rf], [entry(1, [rf])]), records({1: LFA}), meta())
    code, err = run(capsys, out_md=run.out_json)
    assert code == 2 and err.startswith("refused:")
    assert run.no_output()


@pytest.mark.parametrize("out", ["out_json", "out_md", "out_episodes"])
def test_output_path_equal_to_an_input_is_refused(tmp_path, capsys, out):
    rf = case("R01", "false")
    run = Run(tmp_path, episode_doc([rf], [entry(1, [rf])]), records({1: LFA}), meta())
    before = run.verdicts.read_bytes()
    code, err = run(capsys, **{out: run.verdicts})
    assert code == 2 and err.startswith("refused:")
    assert run.verdicts.read_bytes() == before


def test_out_episodes_inside_the_repository_is_refused(tmp_path, capsys):
    rf = case("R01", "false")
    run = Run(tmp_path, episode_doc([rf], [entry(1, [rf])]), records({1: LFA}), meta())
    inside = REPO_ROOT / "tests" / "research" / "control_set" / "ai_check" / "_pc4_must_not_exist.json"
    assert not inside.exists()
    code, err = run(capsys, out_episodes=inside)
    assert code == 2 and err.startswith("refused:") and "inside the repository" in err
    assert not inside.exists()
    assert not run.out_json.exists() and not run.out_md.exists()
    # the control: outside the repository it scores
    code, err = run(capsys)
    assert code == 0, err


# ---------------------------------------------------------------------------- outputs


def test_out_json_holds_no_episode_id_and_no_timestamp(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    run, report = scored(tmp_path, capsys, doc, records(outcomes))
    text = run.out_json.read_text(encoding="utf-8")
    md = run.out_md.read_text(encoding="utf-8")
    ids = [e["episode_id"] for e in doc["episodes"]]
    assert ids and all(TIMESTAMP.search(i) for i in ids)
    # the per-episode file is where the ids go: the check below can find them when they leak
    per = json.loads(run.out_episodes.read_text(encoding="utf-8"))
    assert {r["episode_id"] for r in per["records"]} == set(ids)
    for out in (text, md):
        for i in ids:
            assert i not in out
            assert i.rsplit("|", 1)[1] not in out
        assert not TIMESTAMP.search(out), TIMESTAMP.search(out)
    label_keys = {k for k in keys_of(report) if "label" in k}
    assert label_keys == {"label_status", "labels_note"}
    assert "episode_id" not in set(keys_of(report))
    assert report["source"]["model"] == "claude-opus-5-5" and report["source"]["set_version"] == 2
    assert report["source"]["ceiling_usd"] == 12 and report["source"]["control_set_commit"] == doc["source"]["control_set_commit"]


def test_fixed_texts_lead_the_report(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    run, report = scored(tmp_path, capsys, doc, records(outcomes))
    assert report["note"] == score.NOTE and report["labels_note"] == score.LABELS_NOTE
    assert report["run1_note"] == score.RUN1_NOTE
    assert report["cost"]["note"] == score.SPEND_NOTE
    paragraphs = run.out_md.read_text(encoding="utf-8").split("\n\n")
    assert paragraphs[:3] == [score.NOTE, score.LABELS_NOTE, score.RUN1_NOTE]
    per = json.loads(run.out_episodes.read_text(encoding="utf-8"))
    assert per["note"] == score.NOTE
    first = per["records"][0]
    assert list(first) == list(score.EPISODE_OUT_KEYS)
    assert len(per["records"]) == 2 * len(outcomes)


def test_provisional_phrase_marks_every_ai_table(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    run, _ = scored(tmp_path, capsys, doc, records(outcomes))
    lines = run.out_md.read_text(encoding="utf-8").splitlines()
    headers = [lines[i] for i in range(len(lines)) if lines[i].startswith("|") and (i == 0 or not lines[i - 1].startswith("|"))]
    # per arm: the case table and one 2 x 4 table per label status
    assert len(headers) == len(ARMS) * (1 + 2)
    for h in headers:
        assert PHRASE in h.split("|")[1], h


def test_report_has_no_gate_word(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    texts = []
    run, _ = scored(tmp_path / "a", capsys, doc, records(outcomes, arms=[WITH]))
    texts += [p.read_text(encoding="utf-8") for p in (run.out_json, run.out_md, run.out_episodes)]
    recs = records(outcomes, arms=[WITH]) + records({1: LFA}, arms=[WITHOUT])
    run, _ = scored(tmp_path / "b", capsys, doc, recs, meta("stopped: ceiling; next call"))
    texts += [p.read_text(encoding="utf-8") for p in (run.out_json, run.out_md, run.out_episodes)]
    joined = "\n".join(texts)
    for word in ("complete", "not run", "stopped at the ceiling", "agrees", "disagrees", "partly", "incomplete",
                 "no episode today"):
        assert word in joined, word
    for t in texts:
        assert t.strip()
        assert not GATE_WORDS.search(t), GATE_WORDS.search(t)


def test_inputs_keep_their_bytes(tmp_path, capsys):
    doc, outcomes = mixed_fixture()
    run = Run(tmp_path, doc, records(outcomes), meta())
    inputs = [run.episodes, run.verdicts, run.meta, RUN1_REPORT]
    cases_json = REPO_ROOT / "tests" / "research" / "control_set" / "cases.json"
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in [*inputs, cases_json]}
    code, err = run(capsys)
    assert code == 0, err
    assert all(p.stat().st_size > 0 for p in (run.out_json, run.out_md, run.out_episodes))
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before} == before
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == sorted(
        ["episodes.json", "verdicts.jsonl", "meta.json", "report.json", "report.md", "episodes_ai.json"])


def test_help_names_every_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        score.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for flag in ("--episodes", "--verdicts", "--meta", "--run1-report", "--out-json", "--out-md", "--out-episodes"):
        assert flag in out
