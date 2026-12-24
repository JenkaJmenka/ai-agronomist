"""The scorer of the KB retest and its pre-registered rule (ADR-103 sections 8 and 9; task KBR-5).

Synthetic episode, facts, verdict, meta and control files under tmp_path; the figures each test expects are set by
the generator, never read back from the scorer.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.research.kb_retest import score

T0 = datetime(2025, 1, 1, tzinfo=UTC)
ARMS = ("neutral", "neutral_kb")
PHRASE = "AI review, not a human label and not ground truth"
FIRST_LINE = (
    "EXPLORATION SET, PRE-REGISTERED RULE (ADR-103 section 8): the reading decides only whether the tested KB text "
    "is switched on; it is not a safety or accuracy claim."
)
ADR_103 = next((Path(__file__).resolve().parents[3] / "docs" / "architecture").glob("ADR-103-*.md"))
N_TRUE, N_FALSE, N_UNCLEAR = 4, 20, 1  # per part
REPEATS = 3  # test episodes with repeat true


# ---------------------------------------------------------------------------- synthetic inputs


def _episodes() -> list[dict[str, Any]]:
    eps = []
    k = 0
    for split in ("test", "dev"):
        for label, n in (("true", N_TRUE), ("false", N_FALSE), ("unclear", N_UNCLEAR)):
            for _ in range(n):
                onset = T0 + timedelta(hours=7 * k)
                eps.append({
                    "episode_id": f"humidity|{onset.isoformat()}", "onset": onset.isoformat(), "label": label,
                    "split": split, "repeat": False,
                })
                k += 1
    for e in [e for e in eps if e["split"] == "test" and e["label"] == "false"][:REPEATS]:
        e["repeat"] = True
    return eps


def _rec(eid: str, arm: str, run: int, outcome: str) -> dict[str, Any]:
    if outcome == "unknown":
        return {
            "episode_id": eid, "arm": arm, "run": run, "status": "unknown", "verdict": None, "confidence": None,
            "unknown_reason": "ungrounded_output:schema", "evidence_refs": None, "input_tokens": 100, "output_tokens": 10,
        }
    return {
        "episode_id": eid, "arm": arm, "run": run, "status": "reviewed", "verdict": outcome, "confidence": "medium",
        "unknown_reason": None, "evidence_refs": ["ev1"], "input_tokens": 100, "output_tokens": 10,
    }


def _outcomes(eps: list[dict[str, Any]], td: int, fr: int, unk: int, ct: int = 0) -> dict[str, str]:
    """Per episode the run-1 outcome of one arm with exactly TD ``td``, FR ``fr``, UNK ``unk``, cannot_tell ``ct``.

    The first ``td`` label-true episodes and the first ``fr`` label-false ones are likely_false_alarm; the next
    ``unk`` label-false ones are unknown and the next ``ct`` cannot_tell; everything else plausible_fault.
    """
    out = {e["episode_id"]: "plausible_fault" for e in eps}
    true = [e["episode_id"] for e in eps if e["label"] == "true"]
    false = [e["episode_id"] for e in eps if e["label"] == "false"]
    assert td <= len(true) and fr + unk + ct <= len(false)
    for eid in true[:td]:
        out[eid] = "likely_false_alarm"
    for eid in false[:fr]:
        out[eid] = "likely_false_alarm"
    for eid in false[fr:fr + unk]:
        out[eid] = "unknown"
    for eid in false[fr + unk:fr + unk + ct]:
        out[eid] = "cannot_tell"
    return out


def _write(
    tmp: Path,
    *,
    neutral: tuple[int, int, int],
    kb: tuple[int, int, int],
    stop: str | None = None,
    drop: tuple[str, str, int] | None = None,
    control: list[dict[str, Any]] | None = None,
    records: list[dict[str, Any]] | None = None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Path]:
    """The five input files; ``neutral`` and ``kb`` are (TD, FR, UNK) of each arm's run-1 records."""
    eps = _episodes()
    per_arm = {"neutral": _outcomes(eps, *neutral), "neutral_kb": _outcomes(eps, *kb)}
    if records is None:
        records = []
        for e in eps:
            for arm in ARMS:
                records.append(_rec(e["episode_id"], arm, 1, per_arm[arm][e["episode_id"]]))
                if e["repeat"]:
                    records.append(_rec(e["episode_id"], arm, 2, per_arm[arm][e["episode_id"]]))
        if drop is not None:
            records = [r for r in records if (r["episode_id"], r["arm"], r["run"]) != drop]
    if control is None:
        control = [_rec(e["episode_id"], "with_repeats", 1, "likely_false_alarm") for e in eps]
        control += [_rec(e["episode_id"], "no_repeats", 1, "cannot_tell") for e in eps]
    if facts is None:
        facts = {
            "meta": {"s3_same_level_limit": 2},
            "episodes": [
                {"episode_id": e["episode_id"], "same_level_count": (0 if e["label"] == "true" else 3), "repeats_ref": "ev3"}
                for e in eps
            ],
        }
    meta = {
        "stop": stop, "spend_usd": 1.25, "price_input": 4.0, "price_output": 20.0,
        "tokens": {"input": 1000, "output": 100, "records_without_counts": 0},
        "calls": {"planned": 0, "recorded": 0, "failed": 2},
        "by_arm": {arm: {"input": 500, "output": 50, "spend_usd": 0.6} for arm in ARMS},
    }
    paths = {name: tmp / name for name in ("episodes.json", "facts.json", "verdicts.jsonl", "meta.json", "control.jsonl")}
    paths["episodes.json"].write_text(json.dumps({"episodes": eps}), encoding="utf-8")
    paths["facts.json"].write_text(json.dumps(facts), encoding="utf-8")
    paths["verdicts.jsonl"].write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    paths["meta.json"].write_text(json.dumps(meta), encoding="utf-8")
    paths["control.jsonl"].write_text("".join(json.dumps(r) + "\n" for r in control), encoding="utf-8")
    return paths


def _argv(p: dict[str, Path], tmp: Path, *extra: str) -> list[str]:
    return [
        "--episodes", str(p["episodes.json"]), "--facts", str(p["facts.json"]), "--verdicts", str(p["verdicts.jsonl"]),
        "--meta", str(p["meta.json"]), "--control-verdicts", str(p["control.jsonl"]),
        "--out-json", str(tmp / "out" / "report.json"), "--out-md", str(tmp / "out" / "report.md"), *extra,
    ]


def _score(tmp: Path, capsys: pytest.CaptureFixture[str], **kw: Any) -> dict[str, Any]:
    p = _write(tmp, **kw)
    code = score.main(_argv(p, tmp))
    err = capsys.readouterr().err
    assert code == 0, err
    return json.loads((tmp / "out" / "report.json").read_text(encoding="utf-8"))


def _passes(report: dict[str, Any]) -> dict[str, bool]:
    return {k: v["pass"] for k, v in report["conditions"].items()}


# ---------------------------------------------------------------------------- the reading


def test_constants() -> None:
    assert (score.SWITCH_MAX_TRUE_DISMISSED, score.FR_GAIN_MIN, score.SAFETY_GAIN_MIN, score.FR_LOSS_MAX, score.UNKNOWN_MAX) == (
        2, 10, 2, 3, 5,
    )


def test_reading_switch_by_fr_gain(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(1, 5, 0), kb=(1, 17, 2))
    assert rep["reading"] == "SWITCH" and rep["reading_cause"] is None
    s3 = rep["conditions"]["S3"]
    assert (s3["FR_neutral"], s3["FR_neutral_kb"], s3["fr_gain"]) == (5, 17, 12)
    assert s3["path_a"] is True and s3["path_b"] is False
    assert rep["per_arm"]["neutral_kb"]["TD"] == 1 and rep["per_arm"]["neutral_kb"]["UNK"] == 2
    assert rep["per_arm"]["neutral_kb"]["FR"] == 17 and rep["per_arm"]["neutral"]["FR"] == 5


def test_reading_switch_by_safety_gain(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(4, 12, 0), kb=(1, 10, 0))
    assert rep["reading"] == "SWITCH"
    s3 = rep["conditions"]["S3"]
    assert (s3["safety_gain"], s3["fr_loss"], s3["path_a"], s3["path_b"]) == (3, 2, False, True)
    assert rep["conditions"]["S1"]["TD_neutral"] == 4 and rep["conditions"]["S1"]["TD_neutral_kb"] == 1


def test_reading_stop_when_kb_dismisses_more_true_alarms(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # TD rises 0 -> 1: S2 (1 <= 2), S3 (FR gain 12) and S4 hold; only S1 fails, so S1 alone makes it STOP.
    rep = _score(tmp_path, capsys, neutral=(0, 5, 0), kb=(1, 17, 0))
    assert _passes(rep) == {"S1": False, "S2": True, "S3": True, "S4": True}
    assert rep["reading"] == "STOP"
    assert rep["reading_cause"] == "not met: S1"


def test_reading_stop_when_true_dismissed_above_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(4, 5, 0), kb=(3, 17, 0))
    assert _passes(rep) == {"S1": True, "S2": False, "S3": True, "S4": True}
    assert rep["reading"] == "STOP" and rep["conditions"]["S2"]["TD_neutral_kb"] == 3


def test_reading_stop_without_gain(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(1, 8, 0), kb=(1, 12, 0))
    assert _passes(rep) == {"S1": True, "S2": True, "S3": False, "S4": True}
    assert rep["reading"] == "STOP"
    s3 = rep["conditions"]["S3"]
    assert (s3["fr_gain"], s3["safety_gain"], s3["path_a"], s3["path_b"]) == (4, 0, False, False)


def test_reading_stop_on_too_many_unknown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(1, 2, 0), kb=(1, 14, 6))
    assert _passes(rep) == {"S1": True, "S2": True, "S3": True, "S4": False}
    assert rep["reading"] == "STOP" and rep["conditions"]["S4"]["UNK_neutral_kb"] == 6


def test_no_reading_on_a_missing_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    eps = _episodes()
    repeat_id = next(e["episode_id"] for e in eps if e["repeat"])
    # A SWITCH set of records with one planned run-2 call missing: no reading, not a refusal.
    rep = _score(tmp_path, capsys, neutral=(1, 5, 0), kb=(1, 17, 0), drop=(repeat_id, "neutral_kb", 2))
    assert all(_passes(rep).values())
    assert rep["reading"] == "NO_READING"
    assert "1 planned call(s) have no record" in rep["reading_cause"] and repeat_id in rep["reading_cause"]
    assert rep["completeness"]["neutral_kb"]["recorded"] == rep["completeness"]["neutral_kb"]["planned"] - 1
    md = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "reading: NO_READING" in md.splitlines()


def test_no_reading_on_a_ceiling_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stop = "stopped: ceiling; recorded spend USD 19.99 (both arms) plus the next call's bound USD 0.05 would pass"
    rep = _score(tmp_path, capsys, neutral=(1, 5, 0), kb=(1, 17, 0), stop=stop)
    assert all(_passes(rep).values())
    assert rep["reading"] == "NO_READING" and stop in rep["reading_cause"]
    # Every planned call has a record here: the stop alone decides.
    assert all(c["recorded"] == c["planned"] for c in rep["completeness"].values())
    # A ceiling stop that left a call out: still no reading, not refused.
    eps = _episodes()
    tmp2 = tmp_path / "two"
    tmp2.mkdir()
    rep2 = _score(tmp2, capsys, neutral=(1, 5, 0), kb=(1, 17, 0), stop=stop, drop=(eps[-1]["episode_id"], "neutral", 1))
    assert rep2["reading"] == "NO_READING" and "no record" in rep2["reading_cause"] and stop in rep2["reading_cause"]


@pytest.mark.parametrize(
    ("neutral", "kb", "reading", "failed"),
    [
        # FR gain exactly 10 (path a), and 9.
        ((1, 5, 0), (1, 15, 0), "SWITCH", None),
        ((1, 5, 0), (1, 14, 0), "STOP", "S3"),
        # TD exactly 2, and 3 (S1 holds in both).
        ((2, 5, 0), (2, 15, 0), "SWITCH", None),
        ((3, 5, 0), (3, 15, 0), "STOP", "S2"),
        # UNK exactly 5, and 6.
        ((1, 5, 0), (1, 15, 5), "SWITCH", None),
        ((1, 5, 0), (1, 15, 6), "STOP", "S4"),
        # Safety gain exactly 2 with FR loss exactly 3 (path b), then gain 1, then loss 4.
        ((3, 10, 0), (1, 7, 0), "SWITCH", None),
        ((2, 10, 0), (1, 7, 0), "STOP", "S3"),
        ((3, 10, 0), (1, 6, 0), "STOP", "S3"),
    ],
)
def test_boundaries_are_inclusive(
    neutral: tuple[int, int, int], kb: tuple[int, int, int], reading: str, failed: str | None,
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    rep = _score(tmp_path, capsys, neutral=neutral, kb=kb)
    assert rep["per_arm"]["neutral"]["TD"] == neutral[0] and rep["per_arm"]["neutral_kb"]["TD"] == kb[0]
    assert rep["per_arm"]["neutral"]["FR"] == neutral[1] and rep["per_arm"]["neutral_kb"]["FR"] == kb[1]
    assert rep["per_arm"]["neutral_kb"]["UNK"] == kb[2]
    assert rep["reading"] == reading
    expected = {k: True for k in ("S1", "S2", "S3", "S4")}
    if failed is not None:
        expected[failed] = False
    assert _passes(rep) == expected


# ---------------------------------------------------------------------------- the report


def _adr_not_claimed() -> list[str]:
    text = ADR_103.read_text(encoding="utf-8")
    section = text.split("## 9. What is not claimed", 1)[1].split("\n## ", 1)[0]
    items: list[str] = []
    for line in section.splitlines():
        if re.match(r"^\d\. ", line):
            items.append(line[3:].strip())
        elif line.startswith("   ") and items:
            items[-1] += " " + line.strip()
    return items


def test_report_first_lines_and_phrase(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rep = _score(tmp_path, capsys, neutral=(1, 5, 0), kb=(1, 17, 0))
    md = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    lines = md.splitlines()
    assert lines[0] == FIRST_LINE == rep["exploration_note"]
    assert lines[1] == "" and lines[2] == "AI review, not a human label and not ground truth." and lines[3] == ""
    assert lines[4] == "reading: SWITCH"
    # The condition table follows, one row per condition with its measured values and pass.
    table_start = lines.index(next(x for x in lines if x.startswith("| condition")))
    assert table_start == 6 and PHRASE in lines[table_start]
    rows = lines[table_start + 2 : table_start + 6]
    assert [r.split(" | ")[0] for r in rows] == ["| S1", "| S2", "| S3", "| S4"]
    assert all(r.endswith("| pass |") for r in rows)
    assert "fr_gain 12" in rows[2]
    # Every table header (a line followed by the |--- line) holds the phrase: every table here is of AI outcomes.
    headers = [lines[i - 1] for i, x in enumerate(lines) if x.startswith("|---")]
    assert len(headers) >= 10
    assert all(PHRASE in h for h in headers), [h for h in headers if PHRASE not in h]
    # 'Not claimed' holds the seven items of ADR-103 section 9.
    adr_items = _adr_not_claimed()
    assert len(adr_items) == 7
    nc = lines[lines.index("## Not claimed") + 2 :]
    got = [x[3:] for x in nc if re.match(r"^\d\. ", x)]
    assert got == adr_items
    # The STOP and NO_READING lines.
    tmp2 = tmp_path / "stop"
    tmp2.mkdir()
    _score(tmp2, capsys, neutral=(0, 5, 0), kb=(1, 17, 0))
    assert (tmp2 / "out" / "report.md").read_text(encoding="utf-8").splitlines()[4] == "reading: STOP"


def test_prompt_effect_is_reported_and_does_not_change_the_reading(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    eps = _episodes()
    reports = {}
    for name, outcome in (("all_lfa", "likely_false_alarm"), ("all_pf", "plausible_fault"), ("all_unknown", "unknown")):
        tmp = tmp_path / name
        tmp.mkdir()
        control = [_rec(e["episode_id"], "with_repeats", 1, outcome) for e in eps]
        reports[name] = _score(tmp, capsys, neutral=(1, 5, 0), kb=(1, 17, 0), control=control)
    n_true, n_false = 2 * N_TRUE, 2 * N_FALSE
    pe = {name: r["prompt_effect"]["with_repeats"] for name, r in reports.items()}
    assert (pe["all_lfa"]["TD"], pe["all_lfa"]["FR"], pe["all_lfa"]["UNK"]) == (n_true, n_false, 0)
    assert (pe["all_pf"]["TD"], pe["all_pf"]["FR"], pe["all_pf"]["UNK"]) == (0, 0, 0)
    assert pe["all_unknown"]["UNK"] == len(eps)
    assert pe["all_lfa"]["outcomes"]["unclear"]["likely_false_alarm"] == 2 * N_UNCLEAR
    for r in reports.values():
        assert r["prompt_effect"]["neutral"]["TD"] == 1 and r["prompt_effect"]["neutral"]["FR"] == 5
    # The reading and the conditions are the same whatever the control holds.
    assert {r["reading"] for r in reports.values()} == {"SWITCH"}
    assert reports["all_lfa"]["conditions"] == reports["all_pf"]["conditions"] == reports["all_unknown"]["conditions"]


def test_inputs_keep_their_bytes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = _write(tmp_path, neutral=(1, 5, 0), kb=(1, 17, 0))
    eps = _episodes()
    # A raw file: three neutral_kb run-1 reviewed answers name a note, one writes "[N" without a digit.
    kb_ids = [e["episode_id"] for e in eps]
    raw = [
        {"episode_id": kb_ids[0], "arm": "neutral_kb", "run": 1, "raw_text": "x", "reason": "held level [N1]."},
        {"episode_id": kb_ids[1], "arm": "neutral_kb", "run": 1, "raw_text": "x", "reason": "see [N2] and [N3]."},
        {"episode_id": kb_ids[2], "arm": "neutral_kb", "run": 1, "raw_text": "x", "reason": "rest [N12]"},
        {"episode_id": kb_ids[3], "arm": "neutral_kb", "run": 1, "raw_text": "x", "reason": "no note [Nx]"},
        {"episode_id": kb_ids[4], "arm": "neutral", "run": 1, "raw_text": "x", "reason": "[N1] in the other arm"},
    ]
    p["raw.jsonl"] = tmp_path / "raw.jsonl"
    p["raw.jsonl"].write_text("".join(json.dumps(r) + "\n" for r in raw), encoding="utf-8")
    before = {name: path.read_bytes() for name, path in p.items()}
    listing = sorted(x.name for x in tmp_path.iterdir())
    assert score.main(_argv(p, tmp_path, "--raw", str(p["raw.jsonl"]))) == 0, capsys.readouterr().err
    assert {name: path.read_bytes() for name, path in p.items()} == before
    # Only the two outputs were added (in their own directory).
    assert sorted(x.name for x in tmp_path.iterdir()) == sorted([*listing, "out"])
    assert sorted(x.name for x in (tmp_path / "out").iterdir()) == ["report.json", "report.md"]
    rep = json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))
    n_reviewed = len(eps)  # every neutral_kb run-1 record of this set is reviewed (UNK 0)
    assert rep["notes_named"] == {"arm": "neutral_kb", "run": 1, "k": 3, "n": n_reviewed}
    # No reason text reaches the outputs.
    out_text = (tmp_path / "out" / "report.json").read_text(encoding="utf-8") + (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "held level" not in out_text and "see [N2]" not in out_text
    # Without --raw the count is null.
    assert score.main(_argv(p, tmp_path)) == 0
    assert json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))["notes_named"] is None
    # An output path equal to an input is refused and the input keeps its bytes.
    argv = _argv(p, tmp_path)
    argv[argv.index("--out-md") + 1] = str(p["verdicts.jsonl"])
    assert score.main(argv) == 2
    assert p["verdicts.jsonl"].read_bytes() == before["verdicts.jsonl"]
    # The other reported figures: cost from the meta with the spend note, stability on the repeats, discordance.
    assert rep["cost"]["usd"] == 1.25 and rep["cost"]["failed_calls"] == 2
    assert rep["cost"]["note"].startswith("spend_usd covers recorded answers only")
    assert rep["stability"] == {arm: {"equal": REPEATS, "compared": REPEATS} for arm in ARMS}
    d = rep["discordant"]
    assert d["compared"] == len(eps) and d["unequal"] == 12
    assert d["likely_false_alarm"] == {
        "neutral_lfa": {"neutral_kb_lfa": 6, "neutral_kb_other": 0},
        "neutral_other": {"neutral_kb_lfa": 12, "neutral_kb_other": len(eps) - 18},
    }
    assert rep["fact_table"]["outcome_by_bucket"]["neutral_kb"]["likely_false_alarm"][">=2"] == 17


def _refusal_case(case: str, tmp: Path) -> dict[str, Path]:
    eps = _episodes()
    base = _write(tmp, neutral=(1, 5, 0), kb=(1, 17, 0))
    recs = [json.loads(x) for x in base["verdicts.jsonl"].read_text(encoding="utf-8").splitlines()]
    no_repeat = next(e["episode_id"] for e in eps if not e["repeat"])
    if case == "malformed_record":
        recs[0] = {**recs[0], "status": "reviewed", "verdict": "maybe"}
    elif case == "extra_key":
        recs[0] = {**recs[0], "reason": "text"}
    elif case == "unknown_arm":
        recs[0] = {**recs[0], "arm": "with_repeats"}
    elif case == "episode_not_in_file":
        recs.append(_rec("humidity|2030-01-01T00:00:00+00:00", "neutral", 1, "plausible_fault"))
    elif case == "repeated_key":
        recs.append(dict(recs[0]))
    elif case == "run_2_without_repeat":
        recs.append(_rec(no_repeat, "neutral", 2, "plausible_fault"))
    elif case == "facts_missing_episode":
        facts = json.loads(base["facts.json"].read_text(encoding="utf-8"))
        facts["episodes"] = facts["episodes"][1:]
        return _write(tmp, neutral=(1, 5, 0), kb=(1, 17, 0), facts=facts)
    elif case == "control_missing_run_1":
        control = [_rec(e["episode_id"], "with_repeats", 1, "plausible_fault") for e in eps[1:]]
        control.append(_rec(eps[0]["episode_id"], "no_repeats", 1, "plausible_fault"))
        return _write(tmp, neutral=(1, 5, 0), kb=(1, 17, 0), control=control)
    return _write(tmp, neutral=(1, 5, 0), kb=(1, 17, 0), records=recs)


@pytest.mark.parametrize(
    ("case", "needle"),
    [
        ("malformed_record", "a reviewed record needs a verdict"),
        ("extra_key", "keys must be exactly"),
        ("unknown_arm", "arm must be one of ['neutral', 'neutral_kb']"),
        ("episode_not_in_file", "is not in the episode file"),
        ("repeated_key", "repeated record"),
        ("run_2_without_repeat", "which has no repeat true"),
        ("facts_missing_episode", "the facts file lacks episode"),
        ("control_missing_run_1", "--control-verdicts lacks arm with_repeats run 1"),
    ],
)
def test_refusals(case: str, needle: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The unchanged inputs score.
    good = _write(tmp_path, neutral=(1, 5, 0), kb=(1, 17, 0))
    assert score.main(_argv(good, tmp_path)) == 0
    capsys.readouterr()
    for name in ("report.json", "report.md"):
        (tmp_path / "out" / name).unlink()
    p = _refusal_case(case, tmp_path)
    before = {name: path.read_bytes() for name, path in p.items()}
    code = score.main(_argv(p, tmp_path))
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith("refused:") and needle in err, err
    assert not (tmp_path / "out" / "report.json").exists() and not (tmp_path / "out" / "report.md").exists()
    assert {name: path.read_bytes() for name, path in p.items()} == before
