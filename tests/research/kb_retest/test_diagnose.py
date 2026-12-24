"""The round-1 / round-2 diagnosis of lost and kept answers (ADR-110 section 6; task KB2-3). Offline, no call.

Synthetic verdict and raw files under tmp_path; each test sets the class of every record by construction and
expects the counts it built, never read back from the tool. The schema limits used to build the answers are read
from ``AiReviewVerdict``'s JSON schema, as the tool must read them from the model.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.api.services.llm.ai_review import UNKNOWN_EVIDENCE_REF, UNKNOWN_SCHEMA, AiReviewVerdict
from tests.research.kb_retest import diagnose

SCHEMA = AiReviewVerdict.model_json_schema()["properties"]
REASON_MAX = SCHEMA["reason"]["maxLength"]
REFS_MAX = SCHEMA["evidence_refs"]["maxItems"]
CAP = 1024
SENTINEL = "SENTINEL-REASON-TEXT-9d1c"
CLASSES = (
    "at_cap", "unknown_evidence_ref", "no_answer_object", "reason_too_long", "refs_count", "bad_value",
    "extra_or_missing_key", "other",
)
NOTE_LINE = "counts only; no reason or raw text is written"


def _eid(i: int) -> str:
    return f"humidity|2025-02-{i % 28 + 1:02d}T{i % 24:02d}:00:00+00:00"


def _unknown(eid: str, arm: str, run: int, *, tokens: int | None = 300, reason: str = UNKNOWN_SCHEMA) -> dict[str, Any]:
    return {
        "episode_id": eid, "arm": arm, "run": run, "status": "unknown", "verdict": None, "confidence": None,
        "unknown_reason": reason, "evidence_refs": None, "input_tokens": 4000, "output_tokens": tokens,
    }


def _reviewed(eid: str, arm: str, run: int, verdict: str, *, tokens: int = 200) -> dict[str, Any]:
    return {
        "episode_id": eid, "arm": arm, "run": run, "status": "reviewed", "verdict": verdict, "confidence": "medium",
        "unknown_reason": None, "evidence_refs": ["ev1"], "input_tokens": 4000, "output_tokens": tokens,
    }


def _answer(**changes: Any) -> dict[str, Any]:
    ans: dict[str, Any] = {
        "verdict": "likely_false_alarm", "reason": "The level repeats.", "confidence": "medium", "evidence_refs": ["ev1"],
    }
    ans.update(changes)
    return ans


def _raw(eid: str, arm: str, run: int, raw_text: str | None, reason: str | None = None) -> dict[str, Any]:
    return {"episode_id": eid, "arm": arm, "run": run, "raw_text": raw_text, "reason": reason}


def _files(tmp: Path, records: list[dict[str, Any]], raw: list[dict[str, Any]]) -> dict[str, Path]:
    paths = {"verdicts": tmp / "verdicts.jsonl", "raw": tmp / "raw.jsonl"}
    paths["verdicts"].write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    paths["raw"].write_text("".join(json.dumps(r) + "\n" for r in raw), encoding="utf-8")
    return paths


def _run(p: dict[str, Path], capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, str, str]:
    code = diagnose.main(["--verdicts", str(p["verdicts"]), "--raw", str(p["raw"]), *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def _zero() -> dict[str, int]:
    return dict.fromkeys(CLASSES, 0)


def test_diagnose_classes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (REASON_MAX, REFS_MAX) == (600, 8)  # the schema of ADR-085 section 5.1; the tool reads it from the model
    kb, ne = "neutral_kb", "neutral"
    long_reason = "x" * (REASON_MAX + 1)
    records: list[dict[str, Any]] = []
    raw: list[dict[str, Any]] = []

    def add(rec: dict[str, Any], raw_text: str | None, *, no_raw: bool = False) -> None:
        records.append(rec)
        if not no_raw:
            raw.append(_raw(rec["episode_id"], rec["arm"], rec["run"], raw_text))

    # Arm neutral_kb run 1: one unknown per class, each answer built so that only its own class applies.
    # at_cap: a long-reason object at the cap is at_cap, never reason_too_long (the cap is tested first).
    add(_unknown(_eid(0), kb, 1, tokens=CAP), json.dumps(_answer(reason=long_reason)))
    # unknown_evidence_ref: a valid object with a ref not in the card (tested before the raw text).
    add(_unknown(_eid(1), kb, 1, reason=UNKNOWN_EVIDENCE_REF), json.dumps(_answer(evidence_refs=["N1"])))
    add(_unknown(_eid(2), kb, 1), "I weigh the card first. " + json.dumps(_answer()))
    add(_unknown(_eid(3), kb, 1, tokens=CAP - 1), json.dumps(_answer(reason=long_reason)))
    add(_unknown(_eid(4), kb, 1), json.dumps(_answer(evidence_refs=[f"ev{i}" for i in range(1, REFS_MAX + 2)])))
    add(_unknown(_eid(5), kb, 1), json.dumps(_answer(verdict="maybe")))
    add(_unknown(_eid(6), kb, 1), json.dumps(_answer(note="[N1]")))
    add(_unknown(_eid(7), kb, 1), json.dumps(_answer(reason="")))
    # Kept answers are not classed.
    add(_reviewed(_eid(8), kb, 1, "cannot_tell", tokens=CAP), json.dumps(_answer(verdict="cannot_tell")))
    # Arm neutral_kb run 2: an at-cap unknown with no raw line at all.
    add(_unknown(_eid(0), kb, 2, tokens=CAP + 50), None, no_raw=True)
    # Arm neutral run 1: the other shapes of each class.
    add(_unknown(_eid(10), ne, 1), None, no_raw=True)  # no raw line
    add(_unknown(_eid(11), ne, 1), None)  # raw_text null
    add(_unknown(_eid(12), ne, 1), json.dumps([_answer()]))  # JSON, not an object
    add(_unknown(_eid(13), ne, 1), json.dumps(_answer(evidence_refs=[])))  # too few refs
    add(_unknown(_eid(14), ne, 1), json.dumps({k: v for k, v in _answer().items() if k != "confidence"}))  # missing
    add(_unknown(_eid(15), ne, 1), json.dumps(_answer(confidence="0.8")))  # bad value
    add(_unknown(_eid(16), ne, 1), json.dumps(_answer()))  # a valid object: other
    add(_unknown(_eid(17), ne, 1, tokens=None, reason=UNKNOWN_EVIDENCE_REF), "not json")  # null tokens, ref first
    # A refs list over the limit with a reason over the limit: reason is the earlier field, so its error comes first.
    add(
        _unknown(_eid(18), ne, 1),
        json.dumps(_answer(reason=long_reason, evidence_refs=[f"ev{i}" for i in range(REFS_MAX + 1)])),
    )
    # The last raw line of a key counts: first a valid object, then a cut one.
    add(_unknown(_eid(19), ne, 1), json.dumps(_answer()))
    raw.append(_raw(_eid(19), ne, 1, json.dumps(_answer())[:30]))
    p = _files(tmp_path, records, raw)
    out_json = tmp_path / "out" / "diagnosis.json"
    code, out, err = _run(p, capsys, "--out-json", str(out_json))
    assert code == 0, err
    rep = json.loads(out)
    assert json.loads(out_json.read_text(encoding="utf-8")) == rep

    one_each = {c: 1 for c in CLASSES}
    assert rep["unknown_classes"] == {
        "neutral": {"1": {
            **_zero(), "unknown_evidence_ref": 1, "no_answer_object": 4, "reason_too_long": 1, "refs_count": 1,
            "bad_value": 1, "extra_or_missing_key": 1, "other": 1,
        }},
        "neutral_kb": {"1": one_each, "2": {**_zero(), "at_cap": 1}},
    }
    # Every unknown record is in exactly one class.
    total = sum(n for runs in rep["unknown_classes"].values() for cls in runs.values() for n in cls.values())
    assert total == sum(1 for r in records if r["status"] == "unknown") == 19
    assert rep["note"] == NOTE_LINE
    assert set(rep) == {"source", "unknown_classes", "notes_named", "cannot_tell_by_note", "note"}
    assert rep["source"] == {
        "verdicts": {"name": "verdicts.jsonl", "sha256": hashlib.sha256(p["verdicts"].read_bytes()).hexdigest()},
        "raw": {"name": "raw.jsonl", "sha256": hashlib.sha256(p["raw"].read_bytes()).hexdigest()},
    }
    # The at_cap line uses the runner's cap: a record one token below it is classed by its answer.
    assert diagnose.runner.MAX_OUTPUT_TOKENS == CAP


def test_diagnose_counts_notes_named_and_cannot_tell_by_note(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    kb, ne = "neutral_kb", "neutral"
    rows = [
        # (arm, run, status/verdict, reason)
        (kb, 1, "likely_false_alarm", "The level repeats [N1]."),  # named, not cannot_tell
        (kb, 1, "cannot_tell", "Both sides hold [N2] and [N3]."),  # named; N2, N3
        (kb, 1, "cannot_tell", "See [N1, N4]."),  # named; N1, N4
        (kb, 1, "cannot_tell", "No note was used."),  # not named
        (kb, 1, "cannot_tell", "Wrong form [Nx] and N5 without brackets."),  # not named, no note id
        (kb, 2, "cannot_tell", "Run two [N2]."),  # named; N2 (every run counts)
        (kb, 1, "plausible_fault", "Moves with air [N3][N3]."),  # named once, not cannot_tell
        (ne, 1, "likely_false_alarm", "Odd [N1] in the no-notes arm."),  # named in arm neutral
        (ne, 1, "cannot_tell", "Odd [N6] in the no-notes arm."),  # named in arm neutral, not counted per note
        (ne, 1, "plausible_fault", "No note."),
    ]
    records, raw = [], []
    for i, (arm, run, verdict, reason) in enumerate(rows):
        records.append(_reviewed(_eid(i), arm, run, verdict))
        raw.append(_raw(_eid(i), arm, run, json.dumps(_answer(verdict=verdict, reason=reason)), reason))
    # An unknown answer that names a note is not a kept answer.
    records.append(_unknown(_eid(30), kb, 1))
    raw.append(_raw(_eid(30), kb, 1, "x", "Lost answer [N7]."))
    # A kept answer whose raw line was replaced: the last line counts (first [N9], then no note).
    records.append(_reviewed(_eid(31), kb, 1, "cannot_tell"))
    raw.append(_raw(_eid(31), kb, 1, "x", "First line [N9]."))
    raw.append(_raw(_eid(31), kb, 1, "x", "Last line, no note."))
    # A kept answer without a raw line counts nowhere.
    records.append(_reviewed(_eid(32), kb, 1, "cannot_tell"))
    p = _files(tmp_path, records, raw)
    code, out, err = _run(p, capsys)
    assert code == 0, err
    rep = json.loads(out)
    assert rep["notes_named"] == {"neutral": 2, "neutral_kb": 5}
    assert rep["cannot_tell_by_note"] == {"N1": 1, "N2": 2, "N3": 1, "N4": 1}
    assert list(rep["cannot_tell_by_note"]) == sorted(rep["cannot_tell_by_note"])
    # The one unknown is classed (its raw text is not an object).
    assert rep["unknown_classes"]["neutral_kb"]["1"]["no_answer_object"] == 1


def test_diagnose_prints_no_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    records, raw = [], []
    secret_ids = []
    for i, (arm, status) in enumerate([("neutral", "reviewed"), ("neutral_kb", "reviewed"), ("neutral_kb", "unknown"),
                                       ("neutral", "unknown"), ("neutral_kb", "cannot_tell")]):
        eid = f"humidity|{SENTINEL}-ID-{i}"
        secret_ids.append(eid)
        reason = f"{SENTINEL} reason {i} [N1]."
        if status == "unknown":
            records.append(_unknown(eid, arm, 1, tokens=CAP if i == 2 else 300))
            raw.append(_raw(eid, arm, 1, f"{SENTINEL} raw text {i} " + json.dumps(_answer(reason=reason)), None))
        else:
            verdict = "cannot_tell" if status == "cannot_tell" else "likely_false_alarm"
            records.append(_reviewed(eid, arm, 1, verdict))
            raw.append(_raw(eid, arm, 1, json.dumps(_answer(verdict=verdict, reason=reason)), reason))
    p = _files(tmp_path, records, raw)
    out_json = tmp_path / "diagnosis.json"
    code, out, err = _run(p, capsys, "--out-json", str(out_json))
    assert code == 0, err
    written = out_json.read_text(encoding="utf-8")
    # The counts are there (so the check below reads a real report) ...
    rep = json.loads(written)
    assert rep["notes_named"] == {"neutral": 1, "neutral_kb": 2} and rep["cannot_tell_by_note"] == {"N1": 1}
    assert rep["unknown_classes"]["neutral_kb"]["1"]["at_cap"] == 1
    assert rep["unknown_classes"]["neutral"]["1"]["no_answer_object"] == 1
    # ... and no reason, raw text or id is.
    for text in (out, err, written):
        assert SENTINEL not in text
        assert "reason 0" not in text and "raw text 0" not in text and "humidity|" not in text
    # A refusal prints no text either: a verdict line that is not JSON holds the sentinel.
    p["verdicts"].write_text(p["verdicts"].read_text(encoding="utf-8") + f"{SENTINEL} not json\n", encoding="utf-8")
    code, out, err = _run(p, capsys)
    assert code == 2 and err.startswith("refused:") and SENTINEL not in out + err


@pytest.mark.parametrize(
    "case",
    ["verdicts_not_json", "verdicts_not_object", "verdicts_missing_key", "verdicts_not_utf8", "verdicts_missing",
     "raw_not_json", "raw_not_object", "raw_missing", "out_is_verdicts", "out_is_raw"],
)
def test_diagnose_refuses_a_bad_line(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    records = [_unknown(_eid(0), "neutral_kb", 1), _reviewed(_eid(1), "neutral", 1, "likely_false_alarm")]
    raw = [_raw(_eid(0), "neutral_kb", 1, "{"), _raw(_eid(1), "neutral", 1, json.dumps(_answer()), "ok")]
    p = _files(tmp_path, records, raw)
    out_json = tmp_path / "out" / "diagnosis.json"
    # The good files run.
    code, out, err = _run(p, capsys, "--out-json", str(out_json))
    assert code == 0, err
    assert json.loads(out)["unknown_classes"]["neutral_kb"]["1"]["no_answer_object"] == 1
    out_json.unlink()
    target = out_json
    needle = {"verdicts": "--verdicts", "raw": "--raw"}[case.split("_")[0]] if not case.startswith("out") else "--out-json"
    if case == "verdicts_not_json":
        p["verdicts"].write_text(p["verdicts"].read_text(encoding="utf-8") + "{not json\n", encoding="utf-8")
    elif case == "verdicts_not_object":
        p["verdicts"].write_text(p["verdicts"].read_text(encoding="utf-8") + "[1, 2]\n", encoding="utf-8")
    elif case == "verdicts_missing_key":
        bad = {k: v for k, v in records[0].items() if k != "output_tokens"}
        p["verdicts"].write_text(json.dumps(bad) + "\n", encoding="utf-8")
    elif case == "verdicts_not_utf8":
        p["verdicts"].write_bytes(b"\xff\xfe\x00 not utf-8\n")
    elif case == "verdicts_missing":
        p["verdicts"].unlink()
    elif case == "raw_not_json":
        p["raw"].write_text(p["raw"].read_text(encoding="utf-8") + '{"episode_id": "torn\n', encoding="utf-8")
    elif case == "raw_not_object":
        p["raw"].write_text(p["raw"].read_text(encoding="utf-8") + '"a string"\n', encoding="utf-8")
    elif case == "raw_missing":
        p["raw"].unlink()
    elif case == "out_is_verdicts":
        target = p["verdicts"]
    else:
        target = p["raw"]
    before = {name: path.read_bytes() for name, path in p.items() if path.exists()}
    code, out, err = _run(p, capsys, "--out-json", str(target))
    assert code == 2
    assert err.startswith("refused:") and needle in err, err
    assert out == ""
    if not case.startswith("out"):
        assert not out_json.exists()
    assert {name: path.read_bytes() for name, path in p.items() if path.exists()} == before
    if case == "verdicts_missing_key":
        assert "output_tokens" in err
