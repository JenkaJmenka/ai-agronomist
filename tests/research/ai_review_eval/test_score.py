"""Tests of the two-arm exploration report and the agent_provisional file (ADR-094 4.4, ADR-096 6 and 7) on
synthetic verdicts."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.research.ai_review_eval import run, score
from tests.research.kb_eval.score import wilson

EXPLORATION = (
    "EXPLORATION, not a gate reading (ADR-096 section 1; ADR-072 section 9.1 'One read, still'); "
    "dev and test parts are both read."
)
PROVISIONAL_NOTE = (
    "AI review, not a human label and not ground truth. Provisional labels from an AI review (ADR-096 section 6); "
    "never merged with the rule labels of REAL-1 or with human labels."
)
PHRASE = "AI review, not a human label and not ground truth"
KB13 = (
    "KB-13 (from ADR-072 section 9.1, not recomputed): arm kb 0 of 68 likely_false_alarm, cannot_tell for all 78; "
    "arm no_kb 29 of 68 likely_false_alarm (first run)."
)
SUPERSEDED = "ADR-094's one-arm run (AG3-2) was not made; it is superseded by this run."
SPEND_NOTE = (
    "spend_usd covers recorded answers only; a failed call may still be billed by the provider; "
    "the provider's bill is the authority."
)
GATE_WORDS = re.compile(r"\b(keep|hold|retire|decision|gate)\b", re.IGNORECASE)
ARMS = ("with_repeats", "no_repeats")
W, N = ARMS
OUTCOME_NAMES = ("plausible_fault", "likely_false_alarm", "cannot_tell", "unknown")
PF, LFA, CT = "plausible_fault", "likely_false_alarm", "cannot_tell"
SCHEMA, REF = "ungrounded_output:schema", "ungrounded_output:unknown_evidence_ref"

# (episode_id, label, split, repeat, same_level_count); the list order is the onset order.
EPISODES = [
    ("t1", "true", "test", True, None),
    ("t2", "true", "test", False, 0),
    ("f1", "false", "test", True, 1),
    ("f2", "false", "test", False, 2),
    ("f3", "false", "test", False, 3),
    ("f4", "false", "test", False, 5),
    ("f5", "false", "test", False, 2),
    ("u1", "unclear", "test", False, 0),
    ("d1", "false", "dev", False, None),
    ("d2", "false", "dev", False, 3),
    ("d3", "true", "dev", False, 0),
    ("d4", "unclear", "dev", False, 1),
]


def _rec(eid: str, arm: str, run: int, verdict: str | None, refs: list[str] | None = None, *, reason: str | None = None,
         tokens: tuple[int | None, int | None] = (1000, 50)) -> dict[str, Any]:
    reviewed = verdict is not None
    return {
        "episode_id": eid, "arm": arm, "run": run, "status": "reviewed" if reviewed else "unknown", "verdict": verdict,
        "confidence": "medium" if reviewed else None, "unknown_reason": None if reviewed else reason,
        "evidence_refs": (refs or ["ev1"]) if reviewed else None, "input_tokens": tokens[0], "output_tokens": tokens[1],
    }


# ev9 is every episode's repeats_ref in the facts file.
RECORDS = [
    # arm with_repeats: test run 1, test run 2, dev run 1 (the runner's plan order)
    _rec("t1", W, 1, PF, ["ev9"]),
    _rec("t2", W, 1, LFA, ["ev1"]),
    _rec("f1", W, 1, LFA, ["ev9", "ev1"]),
    _rec("f2", W, 1, LFA, ["ev9"]),
    _rec("f3", W, 1, CT, ["ev2"]),
    _rec("f4", W, 1, None, reason=SCHEMA, tokens=(None, None)),
    _rec("f5", W, 1, None, reason=REF),
    _rec("u1", W, 1, CT, ["ev9"]),
    _rec("t1", W, 2, None, reason=SCHEMA),
    _rec("f1", W, 2, LFA, ["ev9"]),
    _rec("d1", W, 1, LFA, ["ev9"]),
    _rec("d2", W, 1, LFA, ["ev1"]),
    _rec("d3", W, 1, LFA, ["ev9"]),
    _rec("d4", W, 1, CT),
    # arm no_repeats
    _rec("t1", N, 1, PF),
    _rec("t2", N, 1, CT),
    _rec("f1", N, 1, LFA),
    _rec("f2", N, 1, CT),
    _rec("f3", N, 1, CT),
    _rec("f4", N, 1, None, reason=SCHEMA, tokens=(None, None)),
    _rec("f5", N, 1, LFA),
    _rec("u1", N, 1, PF),
    _rec("t1", N, 2, PF),
    _rec("f1", N, 2, LFA),
    _rec("d1", N, 1, LFA),
    _rec("d2", N, 1, CT),
    _rec("d3", N, 1, PF),
    _rec("d4", N, 1, None, reason=REF),
]

# The runner's meta for RECORDS (ADR-095 N2): 26 records of (1000, 50) and the two f4 records without counts,
# taken at their bound (an estimate of 2500 input tokens, MAX_OUTPUT_TOKENS output); two failed calls.
ARM_IN, ARM_OUT = 13 * 1000 + 2500, 13 * 50 + 1024
META_IN, META_OUT = 2 * ARM_IN, 2 * ARM_OUT
ARM_USD = round((ARM_IN * 4 + ARM_OUT * 20) / 1_000_000, 6)
SOURCE = {
    "model": "claude-test-model", "prompt_version": "ai_review/v-test", "commit": "c0ffee1",
    "episodes_sha256": "e" * 64, "cards_sha256": "c" * 64, "price_input": 4.0, "price_output": 20.0,
}
META = {
    **SOURCE,
    "arms": list(ARMS),
    "tokens": {"input": META_IN, "output": META_OUT, "records_without_counts": 2},
    "calls": {"planned": 28, "recorded": 28, "failed": 2},
    "spend_usd": round((META_IN * 4 + META_OUT * 20) / 1_000_000, 6),
    "by_arm": {arm: {"input": ARM_IN, "output": ARM_OUT, "spend_usd": ARM_USD} for arm in ARMS},
    "stop": None,
}
CEILING_STOP = "stopped: ceiling; recorded spend USD 19.99 (both arms) plus the next call's bound USD 0.03 would pass"


def _write(tmp: Path, *, records: list[dict[str, Any]] = RECORDS, limit: int = 2, drop_fact: str | None = None,
           episodes: list[tuple[Any, ...]] = EPISODES, meta: dict[str, Any] = META) -> list[str]:
    eps = [{"episode_id": e, "channel": "humidity", "onset": f"2025-01-{i + 1:02d}T00:00:00+00:00",
            "end": f"2025-01-{i + 1:02d}T03:00:00+00:00", "label": lab, "split": sp, "repeat": rep,
            "arm_order": ["no_kb", "kb"]} for i, (e, lab, sp, rep, _c) in enumerate(episodes)]
    (tmp / "episodes.json").write_text(json.dumps({"source": {}, "episodes": eps}), encoding="utf-8")
    (tmp / "verdicts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    facts = [{"episode_id": e, "repeats_ref": "ev9", "source": "site_detector_episodes", "same_detector_count": 6,
              "same_detector_earlier_count": 3, "same_level_count": c, "same_level_earlier_count": None if c is None else 0,
              "no_level_reason": None if c is not None else "level_missing", "others_without_level": 0, "split": sp}
             for e, _l, sp, _r, c in episodes if e != drop_fact]
    (tmp / "facts.json").write_text(json.dumps({"meta": {"s3_same_level_limit": limit}, "episodes": facts}), encoding="utf-8")
    (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return [
        "--episodes", str(tmp / "episodes.json"), "--verdicts", str(tmp / "verdicts.jsonl"), "--facts", str(tmp / "facts.json"),
        "--meta", str(tmp / "meta.json"), "--out-json", str(tmp / "report.json"), "--out-md", str(tmp / "report.md"),
        "--out-provisional", str(tmp / "provisional.json"),
    ]


def _run(tmp: Path, **kw: Any) -> tuple[dict[str, Any], str]:
    assert score.main(_write(tmp, **kw)) == 0
    return json.loads((tmp / "report.json").read_text(encoding="utf-8")), (tmp / "report.md").read_text(encoding="utf-8")


def _provisional(tmp: Path) -> dict[str, Any]:
    return json.loads((tmp / "provisional.json").read_text(encoding="utf-8"))


def _row(pf: int = 0, lfa: int = 0, ct: int = 0, unk: int = 0, missing: int = 0) -> dict[str, int]:
    return {PF: pf, LFA: lfa, CT: ct, "unknown": unk, "missing": missing}


def _tables(md: str) -> list[list[str]]:
    """The Markdown tables: runs of consecutive lines that start with '|'."""
    out: list[list[str]] = []
    inside = False
    for line in md.splitlines():
        if line.startswith("|"):
            if inside:
                out[-1].append(line)
            else:
                out.append([line])
        inside = line.startswith("|")
    return out


# ---------------------------------------------------------------------------- figures


def test_figures_per_arm_and_part(tmp_path: Path) -> None:
    """Replaces test_headline_figures_on_a_synthetic_run: every figure is per arm and per part (ADR-096 7)."""
    rep, md = _run(tmp_path)
    assert rep["outcomes"] == {
        W: {
            "test": {"true": _row(pf=1, lfa=1), "false": _row(lfa=2, ct=1, unk=2), "unclear": _row(ct=1)},
            "dev": {"true": _row(lfa=1), "false": _row(lfa=2), "unclear": _row(ct=1)},
        },
        N: {
            "test": {"true": _row(pf=1, ct=1), "false": _row(lfa=2, ct=2, unk=1), "unclear": _row(pf=1)},
            "dev": {"true": _row(pf=1), "false": _row(lfa=1, ct=1), "unclear": _row(unk=1)},
        },
    }
    lo, hi = wilson(2, 5)
    assert 0 < lo < 0.4 < hi < 1
    fr = rep["false_recognised"]
    assert fr[W]["test"] == {"k": 2, "n": 5, "wilson_lower": lo, "wilson_upper": hi, "missing": 0}
    assert fr[N]["test"] == {"k": 2, "n": 5, "wilson_lower": lo, "wilson_upper": hi, "missing": 0}
    lo2, hi2 = wilson(2, 2)
    lo1, hi1 = wilson(1, 2)
    assert fr[W]["dev"] == {"k": 2, "n": 2, "wilson_lower": lo2, "wilson_upper": hi2, "missing": 0}
    assert fr[N]["dev"] == {"k": 1, "n": 2, "wilson_lower": lo1, "wilson_upper": hi1, "missing": 0}
    assert rep["unknown"] == {
        "run_1": {W: {"test": {SCHEMA: 1, REF: 1}, "dev": {}}, N: {"test": {SCHEMA: 1}, "dev": {REF: 1}}},
        "all_records": {SCHEMA: 3, REF: 2},
    }
    assert rep["stability"] == {W: {"equal": 1, "compared": 2}, N: {"equal": 2, "compared": 2}}
    assert rep["repeats_cited"] == {W: {"test": {"k": 4, "n": 6}, "dev": {"k": 2, "n": 4}}}
    assert rep["completeness"] == {arm: {"planned": 14, "recorded": 14, "stop": None} for arm in ARMS}
    assert rep["labels_note"] == "The labels are REAL-1's rules, not ground truth."
    assert set(rep) == {
        "exploration_note", "provisional_note", "labels_note", "outcomes", "false_recognised", "true_lost", "unknown",
        "agreement", "stability", "repeats_cited", "fact_table", "cost", "completeness",
    }
    lines = md.splitlines()
    assert "- arm with_repeats, part test: label false called likely_false_alarm: 2 of 5" in "\n".join(lines)
    assert any(line.startswith("- arm no_repeats, part dev: label false called likely_false_alarm: 1 of 2") for line in lines)
    assert "- arm with_repeats, part dev: answers with a verdict naming the repeats item: 2 of 4" in lines
    assert "- arm no_repeats, test part: same status and verdict in runs 1 and 2: 2 of 2" in lines


def test_true_lost_per_arm_and_part(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    assert rep["true_lost"] == {W: {"test": ["t2"], "dev": ["d3"]}, N: {"test": [], "dev": []}}
    lines = md.splitlines()
    assert "- arm with_repeats, part test: label true called likely_false_alarm: t2" in lines
    assert "- arm with_repeats, part dev: label true called likely_false_alarm: d3" in lines
    assert "- arm no_repeats, part test: label true called likely_false_alarm: none" in lines
    assert "- arm no_repeats, part dev: label true called likely_false_alarm: none" in lines


def test_agreement_between_arms(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    ag = rep["agreement"]
    zero = dict.fromkeys(OUTCOME_NAMES, 0)
    test_table = {o: dict(zero) for o in OUTCOME_NAMES}
    test_table[PF][PF] = 1                     # t1
    test_table[LFA][CT] = 2                    # t2, f2
    test_table[LFA][LFA] = 1                   # f1
    test_table[CT][CT] = 1                     # f3
    test_table[CT][PF] = 1                     # u1
    test_table["unknown"]["unknown"] = 1       # f4
    test_table["unknown"][LFA] = 1             # f5
    assert ag["test"] == {
        "equal": 4, "compared": 8, "table": test_table,
        "per_label": {"true": {"equal": 1, "compared": 2}, "false": {"equal": 3, "compared": 5},
                      "unclear": {"equal": 0, "compared": 1}},
        "per_episode": [
            {"episode_id": e, "part": "test", "equal": eq}
            for e, eq in (("t1", True), ("t2", False), ("f1", True), ("f2", False), ("f3", True), ("f4", True),
                          ("f5", False), ("u1", False))
        ],
    }
    dev_table = {o: dict(zero) for o in OUTCOME_NAMES}
    dev_table[LFA][LFA] = 1                    # d1
    dev_table[LFA][CT] = 1                     # d2
    dev_table[LFA][PF] = 1                     # d3
    dev_table[CT]["unknown"] = 1               # d4
    assert ag["dev"] == {
        "equal": 1, "compared": 4, "table": dev_table,
        "per_label": {"true": {"equal": 0, "compared": 1}, "false": {"equal": 1, "compared": 2},
                      "unclear": {"equal": 0, "compared": 1}},
        "per_episode": [{"episode_id": e, "part": "dev", "equal": e == "d1"} for e in ("d1", "d2", "d3", "d4")],
    }
    assert any(line.startswith("- part test: same status and verdict in both arms: 4 of 8") for line in md.splitlines())
    assert any(line.startswith("- part dev: same status and verdict in both arms: 1 of 4") for line in md.splitlines())


def test_fact_table_buckets(tmp_path: Path) -> None:
    assert score.buckets(2) == ["null", "0", "1", ">=2"]
    assert score.buckets(4) == ["null", "0", "1", "2..3", ">=4"]
    assert [score.bucket_of(c, 2) for c in (None, 0, 1, 2, 7)] == ["null", "0", "1", ">=2", ">=2"]
    assert [score.bucket_of(c, 4) for c in (None, 0, 1, 2, 3, 4)] == ["null", "0", "1", "2..3", "2..3", ">=4"]

    rep, md = _run(tmp_path)
    ft = rep["fact_table"]
    assert ft["s3_same_level_limit"] == 2 and ft["buckets"] == ["null", "0", "1", ">=2"]
    assert "S3 limit 2" in md

    t4 = tmp_path / "limit4"
    t4.mkdir()
    rep4, _ = _run(t4, limit=4)
    assert rep4["fact_table"]["label_by_bucket"]["test"]["false"] == {"null": 0, "0": 0, "1": 1, "2..3": 3, ">=4": 1}
    assert rep4["fact_table"]["label_by_bucket"]["dev"]["false"] == {"null": 1, "0": 0, "1": 0, "2..3": 1, ">=4": 0}

    t1 = tmp_path / "limit1"
    t1.mkdir()
    assert score.main(_write(t1, limit=1)) == 2


def test_fact_table_per_part(tmp_path: Path) -> None:
    rep, _md = _run(tmp_path)
    ft = rep["fact_table"]

    def b(null: int = 0, zero: int = 0, one: int = 0, many: int = 0) -> dict[str, int]:
        return {"null": null, "0": zero, "1": one, ">=2": many}

    assert ft["label_by_bucket"] == {
        "test": {"true": b(null=1, zero=1), "false": b(one=1, many=4), "unclear": b(zero=1)},
        "dev": {"true": b(zero=1), "false": b(null=1, many=1), "unclear": b(one=1)},
    }
    assert ft["outcome_by_bucket"] == {
        W: {
            "test": {PF: b(null=1), LFA: b(zero=1, one=1, many=1), CT: b(zero=1, many=1), "unknown": b(many=2)},
            "dev": {PF: b(), LFA: b(null=1, zero=1, many=1), CT: b(one=1), "unknown": b()},
        },
        N: {
            "test": {PF: b(null=1, zero=1), LFA: b(one=1, many=1), CT: b(zero=1, many=2), "unknown": b(many=1)},
            "dev": {PF: b(zero=1), LFA: b(null=1), CT: b(many=1), "unknown": b(one=1)},
        },
    }
    # The parts are apart: no cell sums the two.
    assert sum(sum(r.values()) for r in ft["label_by_bucket"]["test"].values()) == 8
    assert sum(sum(r.values()) for r in ft["label_by_bucket"]["dev"].values()) == 4


def test_report_starts_with_the_exploration_line(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    lines = md.splitlines()
    assert lines[0] == EXPLORATION
    assert lines[1] == "" and lines[2] == PROVISIONAL_NOTE and lines[3] == ""
    assert rep["exploration_note"] == EXPLORATION == score.EXPLORATION_NOTE
    assert rep["provisional_note"] == PROVISIONAL_NOTE == score.PROVISIONAL_NOTE
    assert KB13 in lines
    assert SUPERSEDED in lines


# ---------------------------------------------------------------------------- refusals


def _bad(records: list[dict[str, Any]], index: int, **change: Any) -> list[dict[str, Any]]:
    out = [dict(r) for r in records]
    out[index].update(change)
    return out


DEV_REPEAT = [(*e[:3], True, e[4]) if e[0] == "d1" else e for e in EPISODES]
OTHER_SPLIT = [(*e[:2], "holdout", *e[3:]) if e[0] == "d4" else e for e in EPISODES]


@pytest.mark.parametrize(
    "case, kw, needle",
    [
        ("missing key", {"records": [{k: v for k, v in r.items() if k != "confidence"} if i == 0 else r
                                     for i, r in enumerate(RECORDS)]}, "keys must be exactly"),
        ("missing arm key", {"records": [{k: v for k, v in r.items() if k != "arm"} if i == 0 else r
                                         for i, r in enumerate(RECORDS)]}, "keys must be exactly"),
        ("extra reason key", {"records": _bad(RECORDS, 0, reason="text")}, "keys must be exactly"),
        ("unknown arm", {"records": _bad(RECORDS, 0, arm="with_repeats_playbook")}, "arm must be one of"),
        ("unknown with a verdict", {"records": _bad(RECORDS, 5, verdict="cannot_tell")}, "unknown record"),
        ("bad run", {"records": _bad(RECORDS, 0, run=3)}, "run must be 1 or 2"),
        ("not in the file", {"records": [*RECORDS, _rec("zz", W, 1, "cannot_tell")]}, "not in the episode file"),
        ("repeated", {"records": [*RECORDS, _rec("t2", N, 1, "cannot_tell")]}, "repeated record for episode 't2', arm no_repeats"),
        ("no run 1", {"records": [r for r in RECORDS if (r["episode_id"], r["arm"]) != ("u1", N)]}, "lacks run 1"),
        ("run 2 without repeat", {"records": [*RECORDS, _rec("f3", W, 2, "cannot_tell")]}, "no repeat true"),
        ("run 2 of a dev episode", {"records": [*RECORDS, _rec("d1", N, 2, "cannot_tell")]}, "no repeat true"),
        ("dev episode with repeat true", {"episodes": DEV_REPEAT}, "dev episode with repeat true"),
        ("split other than dev or test", {"episodes": OTHER_SPLIT}, "split 'holdout'"),
        ("facts lack an episode", {"drop_fact": "f2"}, "facts file lacks episode 'f2'"),
        ("facts lack a dev episode", {"drop_fact": "d3"}, "facts file lacks episode 'd3'"),
        ("episode_id not a string", {"records": _bad(RECORDS, 0, episode_id=7)}, "episode_id must be a string"),
        ("tokens not integers", {"records": _bad(RECORDS, 0, input_tokens="many")}, "must be an integer or null"),
        ("reviewed, bad verdict", {"records": _bad(RECORDS, 0, verdict="keep")}, "needs a verdict"),
        ("reviewed, bad confidence", {"records": _bad(RECORDS, 0, confidence=0.9)}, "needs a confidence"),
        ("reviewed, no refs", {"records": _bad(RECORDS, 0, evidence_refs=[])}, "non-empty list of evidence_refs"),
        ("reviewed with a reason code", {"records": _bad(RECORDS, 0, unknown_reason="x")}, "has no unknown_reason"),
        ("unknown without a reason code", {"records": _bad(RECORDS, 5, unknown_reason=None)}, "needs an unknown_reason"),
        ("bad status", {"records": _bad(RECORDS, 0, status="maybe")}, "status must be one of"),
    ],
)
def test_refusals(case: str, kw: dict[str, Any], needle: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert score.main(_write(tmp_path, **kw)) == 2, case
    err = capsys.readouterr().err
    assert err.startswith("refused:") and needle in err, err
    for name in ("report.json", "report.md", "provisional.json"):
        assert not (tmp_path / name).exists()


def test_dev_records_are_scored(tmp_path: Path) -> None:
    rep, _md = _run(tmp_path)
    assert rep["completeness"][W]["recorded"] == 14
    assert sum(sum(row.values()) for row in rep["outcomes"][N]["dev"].values()) == 4
    assert [e["episode_id"] for e in rep["agreement"]["dev"]["per_episode"]] == ["d1", "d2", "d3", "d4"]


def _without_tail(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Arm no_repeats stopped after f5 run 1: u1 run 1, both test run 2 calls and every dev call have no record."""
    return records[: records.index(_rec("u1", N, 1, PF))]


def test_ceiling_stop_report_counts_missing(tmp_path: Path) -> None:
    records = _without_tail(RECORDS)
    assert len(records) == 14 + 7
    full = tmp_path / "full"
    full.mkdir()
    full_rep, _ = _run(full)
    rep, md = _run(tmp_path, records=records, meta={**META, "stop": CEILING_STOP})
    out = rep["outcomes"]
    # Arm with_repeats is complete and scored as in the full run; arm no_repeats counts its missing calls per
    # part and rule label.
    assert out[W] == full_rep["outcomes"][W]
    assert all(row["missing"] == 0 for part in out[W].values() for row in part.values())
    assert out[N]["test"] == {"true": _row(pf=1, ct=1), "false": _row(lfa=2, ct=2, unk=1), "unclear": _row(missing=1)}
    assert out[N]["dev"] == {"true": _row(missing=1), "false": _row(missing=2), "unclear": _row(missing=1)}
    fr = rep["false_recognised"][N]
    lo, hi = wilson(2, 5)
    assert fr["test"] == {"k": 2, "n": 5, "wilson_lower": lo, "wilson_upper": hi, "missing": 0}
    assert fr["dev"] == {"k": 0, "n": 0, "wilson_lower": None, "wilson_upper": None, "missing": 2}
    # Agreement only over episodes with run 1 in both arms.
    assert rep["agreement"]["test"]["compared"] == 7 and rep["agreement"]["test"]["equal"] == 4
    assert rep["agreement"]["dev"] == {
        "equal": 0, "compared": 0, "table": {o: dict.fromkeys(OUTCOME_NAMES, 0) for o in OUTCOME_NAMES},
        "per_label": {lab: {"equal": 0, "compared": 0} for lab in ("true", "false", "unclear")}, "per_episode": [],
    }
    assert rep["stability"][N] == {"equal": 0, "compared": 0}
    assert rep["stability"][W] == {"equal": 1, "compared": 2}
    # ADR-097 N3: the run's stop line only on the arm that was cut; the complete arm has none.
    assert rep["completeness"] == {
        W: {"planned": 14, "recorded": 14, "stop": None},
        N: {"planned": 14, "recorded": 7, "stop": CEILING_STOP},
    }
    assert "- arm with_repeats: 14 of 14 planned calls recorded; stop: none" in md.splitlines()
    assert f"- arm no_repeats: 7 of 14 planned calls recorded; stop: {CEILING_STOP}" in md.splitlines()
    assert len(_provisional(tmp_path)["agent_provisional"]) == 21


@pytest.mark.parametrize("stop", [None, "stopped: 3 calls failed in a row (last: HTTP 400)", "stopped: HTTP 401"])
def test_missing_record_without_ceiling_stop_is_refused(
    stop: str | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _write(tmp_path, records=_without_tail(RECORDS), meta={**META, "stop": stop})
    assert score.main(args) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "lacks run 1 in arm no_repeats" in err and "'u1'" in err, err
    for name in ("report.json", "report.md", "provisional.json"):
        assert not (tmp_path / name).exists()
    # The same records with a ceiling stop are scored.
    (tmp_path / "meta.json").write_text(json.dumps({**META, "stop": CEILING_STOP}), encoding="utf-8")
    assert score.main(args) == 0


def test_markdown_labels_the_summed_unknown_figure(tmp_path: Path) -> None:
    """ADR-097 N4: the figure of unknown.all_records adds arms and parts, and its Markdown line says so."""
    rep, md = _run(tmp_path)
    assert rep["unknown"]["all_records"] == {SCHEMA: 3, REF: 2}
    label = "- unknown, all records (summed over arms and parts, not a per-part figure): "
    lines = md.splitlines()
    assert [line for line in lines if line.startswith(label)] == [f"{label}{SCHEMA} 3, {REF} 2"]
    assert [line for line in lines if line.startswith("- unknown, all records: ")] == []


# ---------------------------------------------------------------------------- the provisional file


def test_provisional_order_follows_the_runner_plan(tmp_path: Path) -> None:
    """ADR-097 N5: score orders the provisional run-1 entries of each arm and part as ``run.plan_calls`` orders
    that arm's and part's run-1 calls.

    Fixture: EPISODES with the dev episodes given in reverse onset order (d4 first), so that in BOTH parts the
    onset order differs from the episode_id order (test: t1, t2, f1 ... by onset; dev: d4 ... d1 by onset).
    """
    dev = [e for e in EPISODES if e[2] == "dev"]
    episodes = [e for e in EPISODES if e[2] == "test"] + dev[::-1]
    _run(tmp_path, episodes=episodes)
    episode_doc = json.loads((tmp_path / "episodes.json").read_text(encoding="utf-8"))
    split = {e["episode_id"]: e["split"] for e in episode_doc["episodes"]}
    plan = run.plan_calls(episode_doc)
    entries = _provisional(tmp_path)["agent_provisional"]
    for arm in ARMS:
        for part in ("test", "dev"):
            planned = [c.episode_id for c in plan if c.arm == arm and c.run == 1 and split[c.episode_id] == part]
            # The fixture's condition: the onset order is not the episode_id order.
            assert len(planned) >= 2 and planned != sorted(planned), (arm, part, planned)
            written = [e["episode_id"] for e in entries if e["arm"] == arm and e["split"] == part and e["run"] == 1]
            assert written == planned, (arm, part)


def _keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def test_provisional_file_has_no_label_key(tmp_path: Path) -> None:
    _run(tmp_path)
    prov = _provisional(tmp_path)
    keys = list(_keys(prov))
    # The walk reaches the entries' keys.
    assert "unknown_reason" in keys and "episode_id" in keys and "split" in keys
    assert [k for k in keys if "label" in k.lower()] == []
    assert list(prov) == ["note", "exploration_note", "source", "arms", "agent_provisional"]
    assert prov["note"] == PROVISIONAL_NOTE and prov["note"].startswith(PHRASE)
    assert prov["exploration_note"] == EXPLORATION
    assert prov["source"] == SOURCE
    assert list(prov["arms"]) == list(ARMS) and all(isinstance(v, str) and v for v in prov["arms"].values())
    entries = prov["agent_provisional"]
    assert len(entries) == len(RECORDS)
    for e in entries:
        assert list(e) == ["episode_id", "split", "arm", "run", "status", "verdict", "confidence", "unknown_reason"]
        # The rule label is never copied in.
        assert not ({"true", "false", "unclear"} & {v for v in e.values() if isinstance(v, str)})
    order = [(e["arm"], e["split"], e["episode_id"], e["run"]) for e in entries]
    test_part = [("t1", 1), ("t1", 2), ("t2", 1), ("f1", 1), ("f1", 2), ("f2", 1), ("f3", 1), ("f4", 1), ("f5", 1),
                 ("u1", 1)]
    dev_part = [("d1", 1), ("d2", 1), ("d3", 1), ("d4", 1)]
    assert order == [(arm, part, eid, r) for arm in ARMS for part, ids in (("test", test_part), ("dev", dev_part))
                     for eid, r in ids]
    by_key = {(e["episode_id"], e["arm"], e["run"]): e for e in entries}
    assert by_key[("d3", W, 1)]["verdict"] == LFA and by_key[("d3", W, 1)]["split"] == "dev"
    assert by_key[("f4", N, 1)]["status"] == "unknown" and by_key[("f4", N, 1)]["unknown_reason"] == SCHEMA


def test_provisional_phrase_marks_every_ai_table(tmp_path: Path) -> None:
    _rep, md = _run(tmp_path)
    tables = _tables(md)
    ai, other = [], []
    for table in tables:
        cells = {c.strip() for line in table for c in line.strip("|").split("|")}
        (ai if cells & set(OUTCOME_NAMES) else other).append(table)
    # Outcomes per arm and part (4), agreement per part (2), run-1 outcome by bucket per arm and part (4).
    assert len(ai) == 10
    for table in ai:
        assert PHRASE in table[0], table[0]
    # The free fact tables (rule label by bucket, one per part) hold no AI outcome.
    assert len(other) == 2 and all("rule label" in t[0] for t in other)
    # Every line that names an AI figure comes after the provisional note.
    assert md.index(PROVISIONAL_NOTE) < md.index("likely_false_alarm")


def test_inputs_keep_their_bytes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = _write(tmp_path)
    inputs = [tmp_path / n for n in ("episodes.json", "facts.json", "verdicts.jsonl", "meta.json")]
    before = {p: p.read_bytes() for p in inputs}
    assert all(before.values())
    assert score.main(args) == 0
    assert {p: p.read_bytes() for p in inputs} == before
    for name in ("report.json", "report.md", "provisional.json"):
        assert (tmp_path / name).stat().st_size > 0
    # An output path that is an input file is refused before anything is written.
    for flag in ("--out-json", "--out-md", "--out-provisional"):
        bad = list(args)
        bad[bad.index(flag) + 1] = str(tmp_path / "meta.json")
        assert score.main(bad) == 2
        assert "output path is one of the input files" in capsys.readouterr().err
        assert {p: p.read_bytes() for p in inputs} == before


# ---------------------------------------------------------------------------- words, inputs, cost


def _strings(value: Any, skip: str = "exploration_note") -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            if k != skip:
                yield from _strings(v, skip)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, skip)
    elif isinstance(value, str):
        yield value


def test_report_has_no_gate_word(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    # The pattern finds the word where it is: in the mandated exploration line.
    assert GATE_WORDS.search(rep["exploration_note"])
    texts = list(_strings(rep))
    assert "false_recognised" in texts and "ungrounded_output:schema" in texts and "agreement" in texts
    assert [t for t in texts if GATE_WORDS.search(t)] == []
    lines = md.splitlines()
    assert len(lines) > 60
    assert [line for line in lines[1:] if GATE_WORDS.search(line)] == []
    prov = _provisional(tmp_path)
    assert GATE_WORDS.search(prov["exploration_note"])
    prov_texts = list(_strings(prov))
    assert "agent_provisional" in prov_texts and PROVISIONAL_NOTE in prov_texts
    assert [t for t in prov_texts if GATE_WORDS.search(t)] == []


def test_unreadable_inputs_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = _write(tmp_path)
    (tmp_path / "meta.json").write_text(json.dumps({"price_input": "four"}), encoding="utf-8")
    assert score.main(args) == 2
    assert "numeric price_input" in capsys.readouterr().err
    (tmp_path / "meta.json").write_text("{not json", encoding="utf-8")
    assert score.main(args) == 2
    assert "--meta" in capsys.readouterr().err
    (tmp_path / "episodes.json").write_text("{not json", encoding="utf-8")
    assert score.main(args) == 2
    assert capsys.readouterr().err.startswith("refused:")
    assert not (tmp_path / "report.json").exists()


def test_cost_comes_from_the_meta(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    cost = rep["cost"]
    assert cost == {
        "calls": 28, "input_tokens": META_IN, "output_tokens": META_OUT, "usd": META["spend_usd"],
        "price_input": 4.0, "price_output": 20.0,
        "by_arm": {arm: {"input": ARM_IN, "output": ARM_OUT, "spend_usd": ARM_USD} for arm in ARMS},
        "records_without_counts": 2, "failed_calls": 2, "note": SPEND_NOTE,
    }
    assert score.SPEND_NOTE == SPEND_NOTE
    lines = md.splitlines()
    cost_line = next(line for line in lines if line.startswith("- calls 28,"))
    assert f"input tokens {META_IN}, output tokens {META_OUT}" in cost_line
    assert f"USD {META['spend_usd']:.2f} at 4 / 20 per million tokens" in cost_line
    assert "2 records without a token count counted at their bound" in cost_line
    assert "failed calls 2" in cost_line
    assert f"- by arm: arm with_repeats input {ARM_IN}, output {ARM_OUT}, USD {ARM_USD:.2f}; " in "\n".join(lines)
    assert f"- {SPEND_NOTE}" in lines

    # Another meta, the same verdicts: the report follows the meta; the null count still comes from the records.
    t2 = tmp_path / "other"
    t2.mkdir()
    other = {**META, "tokens": {"input": 7, "output": 3, "records_without_counts": 0}, "spend_usd": 1.5,
             "calls": {"failed": 0},
             "by_arm": {W: {"input": 5, "output": 2, "spend_usd": 1.0}, N: {"input": 2, "output": 1, "spend_usd": 0.5}}}
    rep2, md2 = _run(t2, meta=other)
    assert (rep2["cost"]["input_tokens"], rep2["cost"]["output_tokens"], rep2["cost"]["usd"]) == (7, 3, 1.5)
    assert rep2["cost"]["by_arm"][N] == {"input": 2, "output": 1, "spend_usd": 0.5}
    assert rep2["cost"]["records_without_counts"] == 2 and rep2["cost"]["failed_calls"] == 0
    assert "USD 1.50" in md2 and "failed calls 0" in md2


@pytest.mark.parametrize(
    "change, needle",
    [
        ({"tokens": {"output": META_OUT, "records_without_counts": 2}}, "integer tokens.input"),
        ({"tokens": {"input": 1.5, "output": META_OUT, "records_without_counts": 2}}, "integer tokens.input"),
        ({"tokens": {"input": META_IN, "output": "many", "records_without_counts": 2}}, "integer tokens.output"),
        ({"tokens": {"input": META_IN, "output": META_OUT}}, "integer tokens.records_without_counts"),
        ({"tokens": {"input": META_IN, "output": META_OUT, "records_without_counts": True}},
         "integer tokens.records_without_counts"),
        ({"calls": {"planned": 28}}, "integer calls.failed"),
        ({"calls": None}, "integer calls.failed"),
        ({"spend_usd": None}, "numeric spend_usd"),
        ({"spend_usd": "1.0"}, "numeric spend_usd"),
        ({"spend_usd": False}, "numeric spend_usd"),
        ({"by_arm": None}, "by_arm.with_repeats"),
        ({"by_arm": {W: META["by_arm"][W]}}, "by_arm.no_repeats"),
        ({"by_arm": {**META["by_arm"], N: {"input": 1, "output": 1, "spend_usd": "0.1"}}}, "by_arm.no_repeats"),
        ({"by_arm": {**META["by_arm"], W: {"input": 1.0, "output": 1, "spend_usd": 0.1}}}, "by_arm.with_repeats"),
    ],
)
def test_meta_without_cost_fields_is_refused(
    change: dict[str, Any], needle: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert score.main(_write(tmp_path, meta={**META, **change})) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and needle in err, err
    for name in ("report.json", "report.md", "provisional.json"):
        assert not (tmp_path / name).exists()
