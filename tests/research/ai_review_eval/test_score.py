"""Tests of the exploration report (ADR-094 section 4.4) on synthetic verdicts."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.research.ai_review_eval import score
from tests.research.kb_eval.score import wilson

EXPLORATION = "EXPLORATION, not a gate reading (ADR-094 section 1; ADR-072 section 9.1 'One read, still')."
KB13 = (
    "KB-13 (from ADR-072 section 9.1, not recomputed): arm kb 0 of 68 likely_false_alarm, cannot_tell for all 78; "
    "arm no_kb 29 of 68 likely_false_alarm (first run)."
)
SPEND_NOTE = (
    "spend_usd covers recorded answers only; a failed call may still be billed by the provider; "
    "the provider's bill is the authority."
)
GATE_WORDS = re.compile(r"\b(keep|hold|retire|decision|gate)\b", re.IGNORECASE)

# (episode_id, label, split, repeat, same_level_count)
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
]


def _rec(eid: str, run: int, verdict: str | None, refs: list[str] | None = None, *, reason: str | None = None,
         tokens: tuple[int | None, int | None] = (1000, 50)) -> dict[str, Any]:
    reviewed = verdict is not None
    return {
        "episode_id": eid, "run": run, "status": "reviewed" if reviewed else "unknown", "verdict": verdict,
        "confidence": "medium" if reviewed else None, "unknown_reason": None if reviewed else reason,
        "evidence_refs": (refs or ["ev1"]) if reviewed else None, "input_tokens": tokens[0], "output_tokens": tokens[1],
    }


# The runner's meta for RECORDS (ADR-095 N2): nine records of (1000, 50) and f4 without counts, taken at its
# bound (an estimate of 2500 input tokens, MAX_OUTPUT_TOKENS output); two failed calls.
META_IN, META_OUT = 9000 + 2500, 450 + 1024
META = {
    "price_input": 4.0, "price_output": 20.0,
    "tokens": {"input": META_IN, "output": META_OUT, "records_without_counts": 1},
    "calls": {"planned": 10, "recorded": 10, "failed": 2},
    "spend_usd": round((META_IN * 4 + META_OUT * 20) / 1_000_000, 6),
}

RECORDS = [
    _rec("t1", 1, "plausible_fault", ["ev9"]),
    _rec("t2", 1, "likely_false_alarm", ["ev1"]),
    _rec("f1", 1, "likely_false_alarm", ["ev9", "ev1"]),
    _rec("f2", 1, "likely_false_alarm", ["ev9"]),
    _rec("f3", 1, "cannot_tell", ["ev2"]),
    _rec("f4", 1, None, reason="ungrounded_output:schema", tokens=(None, None)),
    _rec("f5", 1, None, reason="ungrounded_output:unknown_evidence_ref"),
    _rec("u1", 1, "cannot_tell", ["ev9"]),
    _rec("f1", 2, "likely_false_alarm", ["ev9"]),
    _rec("t1", 2, None, reason="ungrounded_output:schema"),
]


def _write(tmp: Path, *, records: list[dict[str, Any]] = RECORDS, limit: int = 2, drop_fact: str | None = None,
           episodes: list[tuple[Any, ...]] = EPISODES, meta: dict[str, Any] = META) -> list[str]:
    eps = [{"episode_id": e, "channel": "humidity", "onset": f"2025-01-{i + 1:02d}T00:00:00+00:00",
            "end": f"2025-01-{i + 1:02d}T03:00:00+00:00", "label": lab, "split": sp, "repeat": rep,
            "arm_order": ["no_kb", "kb"]} for i, (e, lab, sp, rep, _c) in enumerate(episodes)]
    (tmp / "episodes.json").write_text(json.dumps({"source": {}, "episodes": eps}), encoding="utf-8")
    (tmp / "verdicts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    facts = [{"episode_id": e, "repeats_ref": "ev9", "source": "site_detector_episodes", "same_detector_count": 6,
              "same_detector_earlier_count": 3, "same_level_count": c, "same_level_earlier_count": None if c is None else 0,
              "no_level_reason": None if c is not None else "level_missing", "others_without_level": 0}
             for e, _l, sp, _r, c in episodes if sp == "test" and e != drop_fact]
    (tmp / "facts.json").write_text(json.dumps({"meta": {"s3_same_level_limit": limit}, "episodes": facts}), encoding="utf-8")
    (tmp / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return [
        "--episodes", str(tmp / "episodes.json"), "--verdicts", str(tmp / "verdicts.jsonl"), "--facts", str(tmp / "facts.json"),
        "--meta", str(tmp / "meta.json"), "--out-json", str(tmp / "report.json"), "--out-md", str(tmp / "report.md"),
    ]


def _run(tmp: Path, **kw: Any) -> tuple[dict[str, Any], str]:
    assert score.main(_write(tmp, **kw)) == 0
    return json.loads((tmp / "report.json").read_text(encoding="utf-8")), (tmp / "report.md").read_text(encoding="utf-8")


def test_headline_figures_on_a_synthetic_run(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    lo, hi = wilson(2, 5)
    assert rep["false_recognised"] == {"k": 2, "n": 5, "wilson_lower": lo, "wilson_upper": hi}
    assert 0 < lo < 0.4 < hi < 1
    assert rep["true_kept"] == {"plausible_fault": 1, "n": 2, "lost": ["t2"]}
    assert rep["cannot_tell"] == {"total": 2, "per_label": {"true": 0, "false": 1, "unclear": 1}}
    assert rep["unknown"] == {
        "run_1": {"ungrounded_output:schema": 1, "ungrounded_output:unknown_evidence_ref": 1},
        "all_records": {"ungrounded_output:schema": 2, "ungrounded_output:unknown_evidence_ref": 1},
    }
    assert rep["m1"] == {
        "true": {"plausible_fault": 1, "likely_false_alarm": 1, "cannot_tell": 0, "unknown": 0},
        "false": {"plausible_fault": 0, "likely_false_alarm": 2, "cannot_tell": 1, "unknown": 2},
        "unclear": {"plausible_fault": 0, "likely_false_alarm": 0, "cannot_tell": 1, "unknown": 0},
    }
    assert rep["stability"] == {"equal": 1, "compared": 2}
    assert rep["repeats_cited"] == {"k": 4, "n": 6}
    assert rep["cost"]["calls"] == 10
    # ADR-095 N2: the tokens and USD are the meta's (null counted at its bound), not recomputed as 0.
    assert (rep["cost"]["input_tokens"], rep["cost"]["output_tokens"]) == (META_IN, META_OUT)
    assert rep["cost"]["usd"] == pytest.approx((META_IN * 4 + META_OUT * 20) / 1_000_000)
    assert rep["labels_note"] == "The labels are REAL-1's rules, not ground truth."
    assert "label false called likely_false_alarm: 2 of 5" in md
    assert "label true called likely_false_alarm: t2" in md


def test_report_starts_with_the_exploration_line(tmp_path: Path) -> None:
    rep, md = _run(tmp_path)
    assert md.splitlines()[0] == EXPLORATION
    assert rep["exploration_note"] == EXPLORATION
    assert KB13 in md.splitlines()


def _bad(records: list[dict[str, Any]], index: int, **change: Any) -> list[dict[str, Any]]:
    out = [dict(r) for r in records]
    out[index].update(change)
    return out


@pytest.mark.parametrize(
    "case, kw, needle",
    [
        ("missing key", {"records": [{k: v for k, v in r.items() if k != "confidence"} if i == 0 else r
                                     for i, r in enumerate(RECORDS)]}, "keys must be exactly"),
        ("extra reason key", {"records": _bad(RECORDS, 0, reason="text")}, "keys must be exactly"),
        ("unknown with a verdict", {"records": _bad(RECORDS, 5, verdict="cannot_tell")}, "unknown record"),
        ("bad run", {"records": _bad(RECORDS, 0, run=3)}, "run must be 1 or 2"),
        ("not in the file", {"records": [*RECORDS, _rec("zz", 1, "cannot_tell")]}, "not in the episode file"),
        ("dev episode", {"records": [*RECORDS, _rec("d1", 1, "cannot_tell")]}, "dev episode"),
        ("repeated", {"records": [*RECORDS, _rec("t2", 1, "cannot_tell")]}, "repeated record"),
        ("no run 1", {"records": [r for r in RECORDS if r["episode_id"] != "u1"]}, "lacks run 1"),
        ("run 2 without repeat", {"records": [*RECORDS, _rec("f3", 2, "cannot_tell")]}, "no repeat true"),
        ("facts lack an episode", {"drop_fact": "f2"}, "facts file lacks test episode 'f2'"),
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
    assert not (tmp_path / "report.json").exists() and not (tmp_path / "report.md").exists()


def test_fact_table_buckets(tmp_path: Path) -> None:
    assert score.buckets(2) == ["null", "0", "1", ">=2"]
    assert score.buckets(4) == ["null", "0", "1", "2..3", ">=4"]
    assert [score.bucket_of(c, 2) for c in (None, 0, 1, 2, 7)] == ["null", "0", "1", ">=2", ">=2"]
    assert [score.bucket_of(c, 4) for c in (None, 0, 1, 2, 3, 4)] == ["null", "0", "1", "2..3", "2..3", ">=4"]

    rep, md = _run(tmp_path)
    ft = rep["fact_table"]
    assert ft["s3_same_level_limit"] == 2 and ft["buckets"] == ["null", "0", "1", ">=2"]
    assert ft["label_by_bucket"] == {
        "true": {"null": 1, "0": 1, "1": 0, ">=2": 0},
        "false": {"null": 0, "0": 0, "1": 1, ">=2": 4},
        "unclear": {"null": 0, "0": 1, "1": 0, ">=2": 0},
    }
    assert ft["outcome_by_bucket"] == {
        "plausible_fault": {"null": 1, "0": 0, "1": 0, ">=2": 0},
        "likely_false_alarm": {"null": 0, "0": 1, "1": 1, ">=2": 1},
        "cannot_tell": {"null": 0, "0": 1, "1": 0, ">=2": 1},
        "unknown": {"null": 0, "0": 0, "1": 0, ">=2": 2},
    }
    assert "S3 limit 2" in md

    t4 = tmp_path / "limit4"
    t4.mkdir()
    rep4, _ = _run(t4, limit=4)
    assert rep4["fact_table"]["label_by_bucket"]["false"] == {"null": 0, "0": 0, "1": 1, "2..3": 3, ">=4": 1}

    t1 = tmp_path / "limit1"
    t1.mkdir()
    assert score.main(_write(t1, limit=1)) == 2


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
    assert "false_recognised" in texts and "ungrounded_output:schema" in texts
    assert [t for t in texts if GATE_WORDS.search(t)] == []
    lines = md.splitlines()
    assert len(lines) > 20
    assert [line for line in lines[1:] if GATE_WORDS.search(line)] == []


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
        "calls": 10, "input_tokens": META_IN, "output_tokens": META_OUT, "usd": META["spend_usd"],
        "price_input": 4.0, "price_output": 20.0, "records_without_counts": 1, "failed_calls": 2, "note": SPEND_NOTE,
    }
    assert score.SPEND_NOTE == SPEND_NOTE
    lines = md.splitlines()
    cost_line = next(line for line in lines if line.startswith("- calls 10,"))
    assert f"input tokens {META_IN}, output tokens {META_OUT}" in cost_line
    assert f"USD {META['spend_usd']:.2f} at 4 / 20 per million tokens" in cost_line
    assert "1 records without a token count counted at their bound" in cost_line
    assert "failed calls 2" in cost_line
    assert f"- {SPEND_NOTE}" in lines

    # Another meta, the same verdicts: the report follows the meta; the null count still comes from the records.
    t2 = tmp_path / "other"
    t2.mkdir()
    other = {**META, "tokens": {"input": 7, "output": 3, "records_without_counts": 0}, "spend_usd": 1.5,
             "calls": {"failed": 0}}
    rep2, md2 = _run(t2, meta=other)
    assert (rep2["cost"]["input_tokens"], rep2["cost"]["output_tokens"], rep2["cost"]["usd"]) == (7, 3, 1.5)
    assert rep2["cost"]["records_without_counts"] == 1 and rep2["cost"]["failed_calls"] == 0
    assert "USD 1.50" in md2 and "failed calls 0" in md2


@pytest.mark.parametrize(
    "change, needle",
    [
        ({"tokens": {"output": META_OUT, "records_without_counts": 1}}, "integer tokens.input"),
        ({"tokens": {"input": 1.5, "output": META_OUT, "records_without_counts": 1}}, "integer tokens.input"),
        ({"tokens": {"input": META_IN, "output": "many", "records_without_counts": 1}}, "integer tokens.output"),
        ({"tokens": {"input": META_IN, "output": META_OUT}}, "integer tokens.records_without_counts"),
        ({"tokens": {"input": META_IN, "output": META_OUT, "records_without_counts": True}},
         "integer tokens.records_without_counts"),
        ({"calls": {"planned": 10}}, "integer calls.failed"),
        ({"calls": None}, "integer calls.failed"),
        ({"spend_usd": None}, "numeric spend_usd"),
        ({"spend_usd": "1.0"}, "numeric spend_usd"),
        ({"spend_usd": False}, "numeric spend_usd"),
    ],
)
def test_meta_without_cost_fields_is_refused(
    change: dict[str, Any], needle: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert score.main(_write(tmp_path, meta={**META, **change})) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and needle in err, err
    assert not (tmp_path / "report.json").exists() and not (tmp_path / "report.md").exists()
