"""Per case, does the AI review agree with the case's proposed expectation (ADR-113 D8; PC-4).

    python -m tests.research.control_set.ai_check.score --episodes FILE --verdicts FILE --meta FILE \\
        --out-json FILE --out-md FILE --out-episodes FILE [--run1-report FILE]

EXPLORATION: the report gives counts only and computes no verdict word about the review or the product.

Inputs: the episode file of ADR-113 section 4.1 (``ai_check/episodes.py``), the verdict file of
``ai_review_eval/run.py`` (one JSON line per answered call with exactly ``run.RECORD_KEYS``), the run meta of
``run.py`` and run 1's committed report (``--run1-report``, read at score time; no figure of run 1 is typed here).

Rules (ADR-113 D8, fixed before any run): the outcome of an episode in an arm is its run-1 record's verdict when
its status is ``reviewed``, else ``unknown``. Per arm and per case: the counts and one reading word (``agrees``,
``disagrees``, ``partly``, ``no episode today`` or ``incomplete``). Totals per arm over distinct episodes, one
block per ``label_status``; ``conflict`` entries are counted apart and are in no total.

Refused (exit 2, a ``refused:`` line on stderr): a malformed record (the checks of
``ai_review_eval/score.py`` by the same rules, written out here), an unknown arm, an episode id not in the episode
file, a repeated (episode_id, arm, run), a record with run 2, an arm with some records and missing ones when the
meta's ``stop`` does not start with ``stopped: ceiling``, a meta without numeric ``price_input``,
``price_output`` and ``spend_usd``, a run-1 report without ``false_recognised``, ``true_lost`` and ``outcomes``,
an output path equal to an input path, and ``--out-episodes`` inside the repository.

``--out-json`` and ``--out-md`` hold counts, case ids and names only: no episode id and no timestamp.
``--out-episodes`` (one object per record) must lie outside the repository. The tool opens no input for writing
and never opens ``cases.json``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.ai_review_eval.run import ARMS, RECORD_KEYS, SPEND_NOTE
from tests.research.control_set.run import REPO_ROOT, refuse_inside_repository
from tests.research.kb_eval.score import Refused, read_verdicts, wilson

NOTE = (
    "AI review, not a human label and not ground truth. Provisional labels from an AI review (ADR-113 section 2); "
    "never written into the control-set cases."
)
LABELS_NOTE = (
    "The expected verdicts are proposals taken from the control-set cases. This report measures whether the AI "
    "review agrees with the proposals, not whether the proposals are right."
)
RUN1_NOTE = (
    "Run 1 (ADR-096) read one detector on one channel with rule labels; its figures stand beside these for "
    "orientation and are not a comparison. In run 1 no true episode was called plausible_fault."
)
PROVISIONAL_PHRASE = "AI review, not a human label and not ground truth"
TITLE = "# AI review on the episodes of the control-set cases (ADR-113)"

DEFAULT_RUN1_REPORT = REPO_ROOT / "tests" / "research" / "results" / "ai_review_run1_report.json"
RUN1_KEYS = ("false_recognised", "true_lost", "outcomes")

VERDICTS = ("plausible_fault", "likely_false_alarm", "cannot_tell")
PF, LFA, CT = VERDICTS
UNKNOWN = "unknown"
MISSING = "missing"
OUTCOMES = (*VERDICTS, UNKNOWN)
STATUSES = ("reviewed", UNKNOWN)
CONFIDENCES = ("low", "medium", "high")
PARTS = ("test", "dev")

EXPECTED = ("false", "true")
CONFLICT = "conflict"
LABEL_STATUSES = ("proposed", "confirmed_by_eugene")
CEILING_STOP = "stopped: ceiling"

AGREES, DISAGREES, PARTLY = "agrees", "disagrees", "partly"
NO_EPISODE = "no episode today"
INCOMPLETE = "incomplete"
NOT_RUN, COMPLETE, AT_CEILING = "not run", "complete", "stopped at the ceiling"

META_SOURCE_KEYS = (
    "model", "prompt_version", "commit", "episodes_sha256", "cards_sha256", "price_input", "price_output", "ceiling_usd",
)
EPISODE_SOURCE_KEYS = ("set_version", "cases_sha256", "control_set_commit")
EPISODE_OUT_KEYS = (
    "episode_id", "case_ids", "expected_verdict", "label_status", "arm", "status", "verdict", "confidence",
    "unknown_reason",
)
MAX_SHOWN = 20


# ---------------------------------------------------------------------------- small helpers


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _number(d: Any, key: str) -> float | None:
    v = d.get(key) if isinstance(d, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _int_at(d: Any, group: str, key: str) -> int | None:
    part = d.get(group) if isinstance(d, dict) else None
    v = part.get(key) if isinstance(part, dict) else None
    return v if _is_int(v) else None


def _stop(meta: Mapping[str, Any]) -> str | None:
    stop = meta.get("stop")
    return stop if isinstance(stop, str) else None


def _ceiling_stopped(meta: Mapping[str, Any]) -> bool:
    stop = _stop(meta)
    return stop is not None and stop.startswith(CEILING_STOP)


def _outcome(rec: Mapping[str, Any]) -> str:
    return str(rec["verdict"]) if rec["status"] == "reviewed" else UNKNOWN


def _raise(problems: list[str]) -> None:
    if problems:
        shown = problems[:MAX_SHOWN]
        more = f"\n... and {len(problems) - MAX_SHOWN} more" if len(problems) > MAX_SHOWN else ""
        raise Refused(f"{len(problems)} problem(s)\n" + "\n".join(shown) + more)


# ---------------------------------------------------------------------------- validation


def _record_problems(rec: Mapping[str, Any]) -> list[str]:
    """The record checks of ``ai_review_eval/score.py``, by the same rules."""
    where = f"line {rec.get('_line', '?')}"
    keys = {k for k in rec if k != "_line"}
    if keys != set(RECORD_KEYS):
        return [f"{where}: keys must be exactly {list(RECORD_KEYS)}"]
    out: list[str] = []
    if not isinstance(rec["episode_id"], str):
        out.append(f"{where}: episode_id must be a string")
    if rec["arm"] not in ARMS:
        out.append(f"{where}: arm must be one of {list(ARMS)}")
    if not _is_int(rec["run"]) or rec["run"] not in (1, 2):
        out.append(f"{where}: run must be 1 or 2")
    for k in ("input_tokens", "output_tokens"):
        if rec[k] is not None and not _is_int(rec[k]):
            out.append(f"{where}: {k} must be an integer or null")
    status = rec["status"]
    if status == "reviewed":
        if rec["verdict"] not in VERDICTS:
            out.append(f"{where}: a reviewed record needs a verdict of {VERDICTS}")
        if rec["confidence"] not in CONFIDENCES:
            out.append(f"{where}: a reviewed record needs a confidence of {CONFIDENCES}")
        refs = rec["evidence_refs"]
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
            out.append(f"{where}: a reviewed record needs a non-empty list of evidence_refs")
        if rec["unknown_reason"] is not None:
            out.append(f"{where}: a reviewed record has no unknown_reason")
    elif status == UNKNOWN:
        if any(rec[k] is not None for k in ("verdict", "confidence", "evidence_refs")):
            out.append(f"{where}: an unknown record has null verdict, confidence and evidence_refs")
        if not isinstance(rec["unknown_reason"], str) or not rec["unknown_reason"]:
            out.append(f"{where}: an unknown record needs an unknown_reason")
    else:
        out.append(f"{where}: status must be one of {STATUSES}")
    return out


def _episode_file_problems(doc: Any) -> list[str]:
    if not isinstance(doc, dict) or not isinstance(doc.get("episodes"), list) or not isinstance(doc.get("cases"), list):
        return ["--episodes is not an episode file (no lists 'episodes' and 'cases')"]
    out: list[str] = []
    case_ids: set[str] = set()
    for i, case in enumerate(doc["cases"]):
        if not isinstance(case, dict) or not isinstance(case.get("case_id"), str):
            out.append(f"cases[{i}]: needs a string case_id")
            continue
        cid = case["case_id"]
        if cid in case_ids:
            out.append(f"case {cid}: listed twice")
        case_ids.add(cid)
        if case.get("expected_verdict") not in EXPECTED:
            out.append(f"case {cid}: expected_verdict must be one of {EXPECTED}")
        if case.get("label_status") not in LABEL_STATUSES:
            out.append(f"case {cid}: label_status must be one of {LABEL_STATUSES}")
    seen: set[str] = set()
    for i, ep in enumerate(doc["episodes"]):
        if not isinstance(ep, dict) or not isinstance(ep.get("episode_id"), str):
            out.append(f"episodes[{i}]: needs a string episode_id")
            continue
        eid = ep["episode_id"]
        if eid in seen:
            out.append(f"episodes[{i}]: an episode id is listed twice")
        seen.add(eid)
        if ep.get("expected_verdict") not in (*EXPECTED, CONFLICT):
            out.append(f"episodes[{i}]: expected_verdict must be one of {(*EXPECTED, CONFLICT)}")
        if ep.get("label_status") not in LABEL_STATUSES:
            out.append(f"episodes[{i}]: label_status must be one of {LABEL_STATUSES}")
        cases = ep.get("cases")
        if not isinstance(cases, list) or not cases:
            out.append(f"episodes[{i}]: needs a non-empty list 'cases'")
            continue
        for c in cases:
            cid = c.get("case_id") if isinstance(c, dict) else None
            if cid not in case_ids:
                out.append(f"episodes[{i}]: names case {cid!r}, which is not in the file's 'cases'")
    return out


def validate(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    meta: Any,
    run1: Any,
) -> None:
    """Raise Refused when the inputs cannot be scored together."""
    _raise(_episode_file_problems(episode_doc))
    ids = {str(e["episode_id"]) for e in episode_doc["episodes"]}
    problems: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    for rec in records:
        bad = _record_problems(rec)
        if bad:
            problems.extend(bad)
            continue
        eid, arm, run = rec["episode_id"], rec["arm"], rec["run"]
        where = f"line {rec.get('_line', '?')}"
        if eid not in ids:
            problems.append(f"{where}: the episode id is not in the episode file")
            continue
        if run == 2:
            problems.append(f"{where}: a record with run 2; this check asks each episode once per arm")
        if (eid, arm, run) in seen:
            problems.append(f"{where}: a repeated record (episode_id, arm {arm}, run {run})")
        seen.add((eid, arm, run))
    if not isinstance(meta, dict):
        problems.append("--meta is not a JSON object")
        meta = {}
    if not _ceiling_stopped(meta):
        for arm in ARMS:
            have = sum(1 for eid in ids if (eid, arm, 1) in seen)
            if 0 < have < len(ids):
                problems.append(
                    f"arm {arm}: {len(ids) - have} of {len(ids)} episodes lack a run-1 record, and the meta's stop "
                    f"does not start with '{CEILING_STOP}'"
                )
    for key in ("price_input", "price_output", "spend_usd"):
        if _number(meta, key) is None:
            problems.append(f"the meta has no numeric {key}")
    if not isinstance(run1, dict) or any(k not in run1 for k in RUN1_KEYS):
        problems.append(f"--run1-report lacks one of the keys {list(RUN1_KEYS)}")
    else:
        for arm in ARMS:
            for part in PARTS:
                try:
                    fr = run1["false_recognised"][arm][part]
                    lost = run1["true_lost"][arm][part]
                    true_row = run1["outcomes"][arm][part]["true"]
                    ok = (
                        _is_int(fr["k"]) and _is_int(fr["n"]) and isinstance(lost, list)
                        and all(_is_int(true_row[o]) for o in (*OUTCOMES, MISSING))
                    )
                except (KeyError, TypeError):
                    ok = False
                if not ok:
                    problems.append(f"--run1-report has no complete figures for arm {arm}, part {part}")
    _raise(problems)


# ---------------------------------------------------------------------------- figures


def reading(expected: str, counts: Mapping[str, int], episodes: int) -> str:
    """The reading word of one case in one arm (ADR-113 D8)."""
    if episodes == 0:
        return NO_EPISODE
    if counts[MISSING] > 0:
        return INCOMPLETE
    if expected == "false":
        if counts[LFA] == episodes:
            return AGREES
        if counts[PF] > 0:
            return DISAGREES
        return PARTLY
    if counts[LFA] > 0:
        return DISAGREES
    if counts[PF] > 0:
        return AGREES
    return PARTLY


def _k_of_n(k: int, n: int, with_interval: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"k": k, "n": n}
    if with_interval:
        lo, hi = wilson(k, n) if n > 0 else (None, None)
        out["wilson_lower"], out["wilson_upper"] = lo, hi
    return out


def _totals(entries: Sequence[Mapping[str, Any]], outcome_of: Mapping[str, str | None]) -> dict[str, Any]:
    """One block of totals over distinct, non-conflict entries of one label status."""
    table = {exp: dict.fromkeys(OUTCOMES, 0) for exp in EXPECTED}
    missing = dict.fromkeys(EXPECTED, 0)
    for ep in entries:
        exp, o = str(ep["expected_verdict"]), outcome_of[str(ep["episode_id"])]
        if o is None:
            missing[exp] += 1
        else:
            table[exp][o] += 1
    n_false, n_true = sum(table["false"].values()), sum(table["true"].values())
    return {
        "false_called_false": _k_of_n(table["false"][LFA], n_false, with_interval=True),
        "true_called_true": _k_of_n(table["true"][PF], n_true),
        "true_called_false": _k_of_n(table["true"][LFA], n_true),
        "table": table,
        "missing": missing,
    }


def _arm_block(
    episode_doc: Mapping[str, Any], rec: Mapping[tuple[str, str], Mapping[str, Any]], arm: str
) -> dict[str, Any]:
    entries = episode_doc["episodes"]
    outcome_of: dict[str, str | None] = {}
    for ep in entries:
        r = rec.get((str(ep["episode_id"]), arm))
        outcome_of[str(ep["episode_id"])] = _outcome(r) if r is not None else None
    recorded = sum(1 for o in outcome_of.values() if o is not None)
    if recorded == 0:
        completeness = NOT_RUN
    elif recorded == len(entries):
        completeness = COMPLETE
    else:
        completeness = AT_CEILING  # validate() refused every other cut
    cases = []
    for case in sorted(episode_doc["cases"], key=lambda c: str(c["case_id"])):
        cid = str(case["case_id"])
        mine = [ep for ep in entries if any(c.get("case_id") == cid for c in ep["cases"])]
        counts = dict.fromkeys((*OUTCOMES, MISSING), 0)
        for ep in mine:
            o = outcome_of[str(ep["episode_id"])]
            counts[o if o is not None else MISSING] += 1
        cases.append({
            "case_id": cid,
            "expected_verdict": case["expected_verdict"],
            "label_status": case["label_status"],
            "episodes": len(mine),
            **counts,
            "reading": reading(str(case["expected_verdict"]), counts, len(mine)),
        })
    totals = {
        status: _totals(
            [ep for ep in entries if ep["label_status"] == status and ep["expected_verdict"] != CONFLICT], outcome_of
        )
        for status in LABEL_STATUSES
    }
    return {
        "completeness": completeness,
        "cases": cases,
        "totals": totals,
        "conflict": {"n": sum(1 for ep in entries if ep["expected_verdict"] == CONFLICT)},
    }


def run_1(report: Mapping[str, Any]) -> dict[str, Any]:
    """Run 1's figures per arm and part, read from its committed report (ADR-113 D8)."""
    out: dict[str, Any] = {}
    for arm in ARMS:
        out[arm] = {}
        for part in PARTS:
            fr = report["false_recognised"][arm][part]
            true_row = report["outcomes"][arm][part]["true"]
            n_true = sum(true_row[o] for o in OUTCOMES)
            out[arm][part] = {
                "false_called_false": {
                    "k": fr["k"], "n": fr["n"],
                    "wilson_lower": fr.get("wilson_lower"), "wilson_upper": fr.get("wilson_upper"),
                },
                "true_called_false": {"k": len(report["true_lost"][arm][part]), "n": n_true},
                "true_called_true": {"k": true_row[PF], "n": n_true},
            }
    return out


def _cost(records: Sequence[Mapping[str, Any]], meta: Mapping[str, Any]) -> dict[str, Any]:
    by_arm: dict[str, Any] = {}
    block = meta.get("by_arm") if isinstance(meta.get("by_arm"), dict) else {}
    for arm in ARMS:
        one = block.get(arm)
        if isinstance(one, dict) and _is_int(one.get("input")) and _is_int(one.get("output")) and _number(one, "spend_usd") is not None:
            by_arm[arm] = {"input": one["input"], "output": one["output"], "spend_usd": _number(one, "spend_usd")}
        else:
            by_arm[arm] = None
    return {
        "calls": len(records),
        "input_tokens": _int_at(meta, "tokens", "input"),
        "output_tokens": _int_at(meta, "tokens", "output"),
        "usd": _number(meta, "spend_usd"),
        "price_input": _number(meta, "price_input"),
        "price_output": _number(meta, "price_output"),
        "by_arm": by_arm,
        "failed_calls": _int_at(meta, "calls", "failed"),
        "note": SPEND_NOTE,
    }


def compute(
    episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]], meta: Mapping[str, Any], run1: Mapping[str, Any]
) -> dict[str, Any]:
    """The counts-only report. Call ``validate`` first."""
    rec = {(str(r["episode_id"]), str(r["arm"])): r for r in records if r["run"] == 1}
    src = episode_doc.get("source") if isinstance(episode_doc.get("source"), dict) else {}
    return {
        "note": NOTE,
        "labels_note": LABELS_NOTE,
        "run1_note": RUN1_NOTE,
        "source": {
            **{k: meta.get(k) for k in META_SOURCE_KEYS},
            **{k: src.get(k) for k in EPISODE_SOURCE_KEYS},
        },
        "arms": {arm: _arm_block(episode_doc, rec, arm) for arm in ARMS},
        "run_1": run_1(run1),
        "cost": _cost(records, meta),
    }


def per_episode(episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One object per record, for the file outside the repository."""
    by_id = {str(e["episode_id"]): e for e in episode_doc["episodes"]}
    rows = []
    for r in records:
        ep = by_id[str(r["episode_id"])]
        rows.append({
            "episode_id": r["episode_id"],
            "case_ids": [str(c["case_id"]) for c in ep["cases"]],
            "expected_verdict": ep["expected_verdict"],
            "label_status": ep["label_status"],
            "arm": r["arm"],
            "status": r["status"],
            "verdict": r["verdict"],
            "confidence": r["confidence"],
            "unknown_reason": r["unknown_reason"],
        })
    rows.sort(key=lambda x: (ARMS.index(x["arm"]), str(x["episode_id"])))
    return {"note": NOTE, "labels_note": LABELS_NOTE, "records": rows}


# ---------------------------------------------------------------------------- Markdown


def _ai(corner: str) -> str:
    """The first header cell of a table of AI outcomes: it carries the provisional phrase."""
    return f"{corner} ({PROVISIONAL_PHRASE})"


def _pct(lo: float | None, hi: float | None) -> str:
    return "n/a" if lo is None or hi is None else f"{lo * 100:.1f} % to {hi * 100:.1f} %"


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [report["note"], "", report["labels_note"], "", report["run1_note"], "", TITLE, ""]
    case_cols = ["expected", "label status", "episodes", *OUTCOMES, MISSING, "reading"]
    for arm, block in report["arms"].items():
        lines += [f"## Arm {arm}", "", f"- arm {arm}: {block['completeness']}", ""]
        lines.append(f"| {_ai('case')} | " + " | ".join(case_cols) + " |")
        lines.append("|---" * (len(case_cols) + 1) + "|")
        for c in block["cases"]:
            cells = [c["expected_verdict"], c["label_status"], c["episodes"], *(c[o] for o in (*OUTCOMES, MISSING)), c["reading"]]
            lines.append(f"| {c['case_id']} | " + " | ".join(str(x) for x in cells) + " |")
        lines.append("")
        for status, t in block["totals"].items():
            ff, tt, tf = t["false_called_false"], t["true_called_true"], t["true_called_false"]
            lines += [
                f"### Arm {arm}, totals over distinct episodes, label status {status}",
                "",
                f"- false called false: {ff['k']} of {ff['n']} (Wilson 95 %: {_pct(ff['wilson_lower'], ff['wilson_upper'])})",
                f"- true called true (plausible_fault): {tt['k']} of {tt['n']}",
                f"- true called false (likely_false_alarm): {tf['k']} of {tf['n']}",
                f"- without a record: false {t['missing']['false']}, true {t['missing']['true']}",
                "",
                f"| {_ai(f'expected x {arm} outcome, {status}')} | " + " | ".join(OUTCOMES) + " |",
                "|---" * (len(OUTCOMES) + 1) + "|",
                *(f"| {exp} | " + " | ".join(str(row[o]) for o in OUTCOMES) + " |" for exp, row in t["table"].items()),
                "",
            ]
        lines += [f"- arm {arm}: conflict entries, in no total: {block['conflict']['n']}", ""]
    lines += ["## Run 1 (ADR-096), read from its committed report", ""]
    for arm, parts in report["run_1"].items():
        for part, f in parts.items():
            ff, tf, tt = f["false_called_false"], f["true_called_false"], f["true_called_true"]
            lines.append(
                f"- run 1, arm {arm}, part {part}: false called false {ff['k']} of {ff['n']}; "
                f"true called false {tf['k']} of {tf['n']}; true called plausible_fault {tt['k']} of {tt['n']}"
            )
    cost = report["cost"]
    by_arm = "; ".join(
        f"arm {arm} " + ("n/a" if v is None else f"input {v['input']}, output {v['output']}, USD {v['spend_usd']:.2f}")
        for arm, v in cost["by_arm"].items()
    )
    lines += [
        "",
        "## Cost",
        "",
        f"- calls {cost['calls']}, input tokens {cost['input_tokens']}, output tokens {cost['output_tokens']}, "
        f"USD {cost['usd']:.2f} at {cost['price_input']:g} / {cost['price_output']:g} per million tokens; "
        f"failed calls {cost['failed_calls']}",
        f"- by arm: {by_arm}",
        f"- {cost['note']}",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------- CLI


def _load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"{what} {path} is not readable as JSON") from None


def score_all(episodes: Path, verdicts: Path, meta: Path, run1_report: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(report, per-episode file)``; reads the four inputs and writes nothing."""
    episode_doc = _load_json(episodes, "--episodes")
    try:
        records = read_verdicts(verdicts)
    except OSError:
        raise Refused(f"--verdicts {verdicts} is not readable") from None
    meta_doc = _load_json(meta, "--meta")
    run1_doc = _load_json(run1_report, "--run1-report")
    validate(episode_doc, records, meta_doc, run1_doc)
    return compute(episode_doc, records, meta_doc, run1_doc), per_episode(episode_doc, records)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path, help="the episode file of ADR-113 section 4.1")
    p.add_argument("--verdicts", required=True, type=Path, help="the verdict file of ai_review_eval/run.py")
    p.add_argument("--meta", required=True, type=Path, help="the run meta of ai_review_eval/run.py")
    p.add_argument("--run1-report", type=Path, default=DEFAULT_RUN1_REPORT,
                   help="run 1's report (default: tests/research/results/ai_review_run1_report.json)")
    p.add_argument("--out-json", required=True, type=Path, help="counts-only report")
    p.add_argument("--out-md", required=True, type=Path, help="counts-only report as Markdown")
    p.add_argument("--out-episodes", required=True, type=Path,
                   help="one object per record; must lie outside the repository")
    args = p.parse_args(argv)
    inputs = {path.resolve() for path in (args.episodes, args.verdicts, args.meta, args.run1_report)}
    outputs = (args.out_json, args.out_md, args.out_episodes)
    if any(path.resolve() in inputs for path in outputs):
        print("refused: an output path is one of the input files", file=sys.stderr)
        return 2
    if len({path.resolve() for path in outputs}) != len(outputs):
        print("refused: two output paths are the same file", file=sys.stderr)
        return 2
    try:
        refuse_inside_repository(args.out_episodes, "--out-episodes")
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    try:
        report, episodes_doc = score_all(args.episodes, args.verdicts, args.meta, args.run1_report)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (ValueError, KeyError, TypeError):
        print("refused: an input file is not in the expected form", file=sys.stderr)
        return 2
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    args.out_episodes.write_text(json.dumps(episodes_doc, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out_json}, {args.out_md} and {args.out_episodes}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
