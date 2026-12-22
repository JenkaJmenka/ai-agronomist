"""The report of the AI review exploration run (ADR-094 section 4.4; task AG3-1).

    python -m tests.research.ai_review_eval.score --episodes FILE --verdicts FILE --facts FILE --meta FILE \\
        --out-json FILE --out-md FILE

EXPLORATION, not a gate reading: the report gives figures only and computes no decision word.

Inputs: the episode file of ``kb_eval/episodes.py``, the verdict file of ``run.py`` (one JSON line per answered
call with exactly ``run.RECORD_KEYS``), the facts file of ``cards.py`` and the run meta of ``run.py`` (for
the price, the tokens, the spend and the failed calls). Refused (exit 2, ``refused:`` on stderr): a malformed record, an episode not in the episode file,
a dev episode, a repeated (episode_id, run), a test episode without run 1, a run 2 of an episode without
``repeat`` true, a facts file without every test episode (or without an S3 limit of at least 2), a meta
without numeric prices, without integer ``tokens.input``, ``tokens.output``, ``tokens.records_without_counts``
and ``calls.failed``, or without a numeric ``spend_usd``.

The cost (ADR-095 N2, N3) is the runner's: tokens and USD come from the meta, where a null token count was
taken at its bound; ``records_without_counts`` is counted from the verdict file, ``failed_calls`` comes from
the meta, and ``note`` is ``run.SPEND_NOTE``.

All figures are of run 1 of the test episodes unless named. ``fact_table`` puts the label and the run-1
outcome beside the bucket of ``same_level_count`` from the facts file, so a reader sees how much of any
agreement the fact alone explains (ADR-094 section 1).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.ai_review_eval.run import RECORD_KEYS, SPEND_NOTE
from tests.research.kb_eval.score import LABELS, LABELS_NOTE, Refused, load_episode_file, read_verdicts, wilson

EXPLORATION_NOTE = "EXPLORATION, not a gate reading (ADR-094 section 1; ADR-072 section 9.1 'One read, still')."
KB13_LINE = (
    "KB-13 (from ADR-072 section 9.1, not recomputed): arm kb 0 of 68 likely_false_alarm, cannot_tell for all 78; "
    "arm no_kb 29 of 68 likely_false_alarm (first run)."
)
VERDICTS = ("plausible_fault", "likely_false_alarm", "cannot_tell")
UNKNOWN = "unknown"
OUTCOMES = (*VERDICTS, UNKNOWN)
STATUSES = ("reviewed", UNKNOWN)
CONFIDENCES = ("low", "medium", "high")
PF, LFA, CT = VERDICTS
SPLIT = "test"
MILLION = 1_000_000
MIN_LIMIT = 2


# ---------------------------------------------------------------------------- validation


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _record_problems(rec: Mapping[str, Any]) -> list[str]:
    where = f"line {rec.get('_line', '?')}"
    keys = {k for k in rec if k != "_line"}
    if keys != set(RECORD_KEYS):
        return [f"{where}: keys must be exactly {list(RECORD_KEYS)}"]
    out: list[str] = []
    if not isinstance(rec["episode_id"], str):
        out.append(f"{where}: episode_id must be a string")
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


def _limit(facts: Mapping[str, Any]) -> int | None:
    meta = facts.get("meta") if isinstance(facts, dict) else None
    limit = meta.get("s3_same_level_limit") if isinstance(meta, dict) else None
    return limit if _is_int(limit) and limit >= MIN_LIMIT else None


def _facts_by_id(facts: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    eps = facts.get("episodes") if isinstance(facts, dict) else None
    if not isinstance(eps, list):
        return {}
    return {str(f["episode_id"]): f for f in eps if isinstance(f, dict) and "episode_id" in f}


def _price(meta: Mapping[str, Any], key: str) -> float | None:
    v = meta.get(key) if isinstance(meta, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _meta_int(meta: Mapping[str, Any], group: str, key: str) -> int | None:
    part = meta.get(group) if isinstance(meta, dict) else None
    v = part.get(key) if isinstance(part, dict) else None
    return v if _is_int(v) else None


def _spend(meta: Mapping[str, Any]) -> float | None:
    return _price(meta, "spend_usd")


def _without_counts(rec: Mapping[str, Any]) -> bool:
    return rec["input_tokens"] is None or rec["output_tokens"] is None


def validate(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Mapping[str, Any],
) -> None:
    """Raise Refused when the inputs cannot be scored together."""
    episodes = {str(e["episode_id"]): e for e in episode_doc["episodes"]}
    problems: list[str] = []
    seen: set[tuple[str, int]] = set()
    for rec in records:
        bad = _record_problems(rec)
        if bad:
            problems.extend(bad)
            continue
        eid, run = rec["episode_id"], rec["run"]
        where = f"line {rec.get('_line', '?')}"
        if eid not in episodes:
            problems.append(f"{where}: episode_id {eid!r} is not in the episode file")
            continue
        if episodes[eid].get("split") != SPLIT:
            problems.append(f"{where}: episode {eid!r} is a {episodes[eid].get('split')} episode; only test episodes are scored")
            continue
        if run == 2 and episodes[eid].get("repeat") is not True:
            problems.append(f"{where}: run 2 of episode {eid!r}, which has no repeat true")
        if (eid, run) in seen:
            problems.append(f"{where}: repeated record for episode {eid!r}, run {run}")
        seen.add((eid, run))
    by_id = _facts_by_id(facts)
    for eid, ep in episodes.items():
        if ep.get("split") != SPLIT:
            continue
        if ep.get("label") not in LABELS:
            problems.append(f"test episode {eid!r} has label {ep.get('label')!r}, not one of {LABELS}")
        if (eid, 1) not in seen:
            problems.append(f"test episode {eid!r} lacks run 1")
        if eid not in by_id:
            problems.append(f"the facts file lacks test episode {eid!r}")
        elif not (by_id[eid].get("same_level_count") is None or _is_int(by_id[eid].get("same_level_count"))):
            problems.append(f"the facts of {eid!r}: same_level_count must be an integer or null")
    if _limit(facts) is None:
        problems.append(f"the facts file has no meta.s3_same_level_limit of at least {MIN_LIMIT}")
    if _price(meta, "price_input") is None or _price(meta, "price_output") is None:
        problems.append("the meta has no numeric price_input and price_output")
    for group, key in (("tokens", "input"), ("tokens", "output"), ("tokens", "records_without_counts"), ("calls", "failed")):
        if _meta_int(meta, group, key) is None:
            problems.append(f"the meta has no integer {group}.{key}")
    if _spend(meta) is None:
        problems.append("the meta has no numeric spend_usd")
    if problems:
        shown = problems[:20]
        more = f"\n... and {len(problems) - 20} more" if len(problems) > 20 else ""
        raise Refused(f"{len(problems)} problem(s)\n" + "\n".join(shown) + more)


# ---------------------------------------------------------------------------- figures


def buckets(limit: int) -> list[str]:
    middle = [f"2..{limit - 1}"] if limit > MIN_LIMIT else []
    return ["null", "0", "1", *middle, f">={limit}"]


def bucket_of(count: int | None, limit: int) -> str:
    if count is None:
        return "null"
    if count >= limit:
        return f">={limit}"
    if count <= 1:
        return str(count)
    return f"2..{limit - 1}"


def _outcome(rec: Mapping[str, Any]) -> str:
    return str(rec["verdict"]) if rec["status"] == "reviewed" else UNKNOWN


def compute(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Mapping[str, Any],
) -> dict[str, Any]:
    """The report as a dict. Call ``validate`` first."""
    test = {str(e["episode_id"]): str(e["label"]) for e in episode_doc["episodes"] if e.get("split") == SPLIT}
    r1 = {r["episode_id"]: r for r in records if r["run"] == 1}
    r2 = {r["episode_id"]: r for r in records if r["run"] == 2}
    by_id = _facts_by_id(facts)
    limit = _limit(facts)
    assert limit is not None

    def ids(label: str) -> list[str]:
        return sorted(e for e, lab in test.items() if lab == label)

    false_ids, true_ids = ids("false"), ids("true")
    k = sum(1 for e in false_ids if _outcome(r1[e]) == LFA)
    lo, hi = wilson(k, len(false_ids)) if false_ids else (None, None)

    m1 = {label: dict.fromkeys(OUTCOMES, 0) for label in LABELS}
    for eid, label in test.items():
        m1[label][_outcome(r1[eid])] += 1

    unknown_run1 = Counter(str(r1[e]["unknown_reason"]) for e in test if r1[e]["status"] == UNKNOWN)
    unknown_all = Counter(str(r["unknown_reason"]) for r in records if r["status"] == UNKNOWN)

    compared = sorted(e for e in r2 if e in r1)
    equal = sum(1 for e in compared if (r1[e]["status"], r1[e]["verdict"]) == (r2[e]["status"], r2[e]["verdict"]))

    answered = [e for e in sorted(test) if r1[e]["status"] == "reviewed" and r1[e]["verdict"] is not None]
    cited = sum(
        1 for e in answered
        if by_id[e].get("repeats_ref") is not None and by_id[e].get("repeats_ref") in (r1[e]["evidence_refs"] or [])
    )

    names = buckets(limit)
    label_by_bucket = {label: dict.fromkeys(names, 0) for label in LABELS}
    outcome_by_bucket = {o: dict.fromkeys(names, 0) for o in OUTCOMES}
    for eid, label in test.items():
        b = bucket_of(by_id[eid].get("same_level_count"), limit)
        label_by_bucket[label][b] += 1
        outcome_by_bucket[_outcome(r1[eid])][b] += 1

    pin, pout = _price(meta, "price_input"), _price(meta, "price_output")
    assert pin is not None and pout is not None
    tin, tout = _meta_int(meta, "tokens", "input"), _meta_int(meta, "tokens", "output")
    failed, usd = _meta_int(meta, "calls", "failed"), _spend(meta)
    assert tin is not None and tout is not None and failed is not None and usd is not None

    return {
        "exploration_note": EXPLORATION_NOTE,
        "labels_note": LABELS_NOTE,
        "false_recognised": {"k": k, "n": len(false_ids), "wilson_lower": lo, "wilson_upper": hi},
        "true_kept": {
            "plausible_fault": sum(1 for e in true_ids if _outcome(r1[e]) == PF),
            "n": len(true_ids),
            "lost": [e for e in true_ids if _outcome(r1[e]) == LFA],
        },
        "cannot_tell": {
            "total": sum(1 for e in test if _outcome(r1[e]) == CT),
            "per_label": {label: m1[label][CT] for label in LABELS},
        },
        "unknown": {"run_1": dict(sorted(unknown_run1.items())), "all_records": dict(sorted(unknown_all.items()))},
        "m1": m1,
        "stability": {"equal": equal, "compared": len(compared)},
        "repeats_cited": {"k": cited, "n": len(answered)},
        "fact_table": {
            "s3_same_level_limit": limit,
            "buckets": names,
            "label_by_bucket": label_by_bucket,
            "outcome_by_bucket": outcome_by_bucket,
        },
        "cost": {
            "calls": len(records),
            "input_tokens": tin,
            "output_tokens": tout,
            "usd": usd,
            "price_input": pin,
            "price_output": pout,
            "records_without_counts": sum(1 for r in records if _without_counts(r)),
            "failed_calls": failed,
            "note": SPEND_NOTE,
        },
    }


# ---------------------------------------------------------------------------- Markdown


def _pct(lo: float | None, hi: float | None) -> str:
    return "n/a" if lo is None or hi is None else f"{lo * 100:.1f} % to {hi * 100:.1f} %"


def _table(rows: Mapping[str, Mapping[str, int]], columns: Sequence[str], corner: str) -> list[str]:
    out = [f"| {corner} | " + " | ".join(columns) + " |", "|---" * (len(columns) + 1) + "|"]
    for name, row in rows.items():
        out.append(f"| {name} | " + " | ".join(str(row[c]) for c in columns) + " |")
    return out


def render_markdown(report: Mapping[str, Any]) -> str:
    fr, tk, ct = report["false_recognised"], report["true_kept"], report["cannot_tell"]
    st, rc, ft, cost = report["stability"], report["repeats_cited"], report["fact_table"], report["cost"]
    lines = [
        report["exploration_note"],
        "",
        "# AI review on the KB-13 test episodes (ADR-094)",
        "",
        report["labels_note"],
        "",
        KB13_LINE,
        "",
        "## Run 1 of the test episodes",
        "",
        f"- label false called likely_false_alarm: {fr['k']} of {fr['n']} (Wilson 95 %: {_pct(fr['wilson_lower'], fr['wilson_upper'])})",
        f"- label true called plausible_fault: {tk['plausible_fault']} of {tk['n']}; "
        f"label true called likely_false_alarm: {', '.join(tk['lost']) or 'none'}",
        f"- cannot_tell: {ct['total']} (" + ", ".join(f"{k} {v}" for k, v in ct["per_label"].items()) + ")",
        "- unknown, run 1: " + (", ".join(f"{k} {v}" for k, v in report["unknown"]["run_1"].items()) or "none"),
        "- unknown, all records: " + (", ".join(f"{k} {v}" for k, v in report["unknown"]["all_records"].items()) or "none"),
        f"- answers with a verdict naming the repeats item: {rc['k']} of {rc['n']}",
        f"- same status and verdict in runs 1 and 2: {st['equal']} of {st['compared']}",
        "",
        "## M1: label by run-1 outcome",
        "",
        *_table(report["m1"], list(OUTCOMES), "label"),
        "",
        f"## Fact table: same_level_count buckets (S3 limit {ft['s3_same_level_limit']})",
        "",
        *_table(ft["label_by_bucket"], ft["buckets"], "label"),
        "",
        *_table(ft["outcome_by_bucket"], ft["buckets"], "run-1 outcome"),
        "",
        "## Cost",
        "",
        f"- calls {cost['calls']}, input tokens {cost['input_tokens']}, output tokens {cost['output_tokens']}, "
        f"USD {cost['usd']:.2f} at {cost['price_input']:g} / {cost['price_output']:g} per million tokens; "
        f"{cost['records_without_counts']} records without a token count counted at their bound; "
        f"failed calls {cost['failed_calls']}",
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


def score(
    episodes: Path, verdicts: Path, facts: Path, meta: Path
) -> dict[str, Any]:
    episode_doc = load_episode_file(episodes)
    records = read_verdicts(verdicts)
    facts_doc = _load_json(facts, "--facts")
    meta_doc = _load_json(meta, "--meta")
    validate(episode_doc, records, facts_doc, meta_doc)
    return compute(episode_doc, records, facts_doc, meta_doc)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--facts", required=True, type=Path)
    p.add_argument("--meta", required=True, type=Path)
    p.add_argument("--out-json", required=True, type=Path)
    p.add_argument("--out-md", required=True, type=Path)
    args = p.parse_args(argv)
    try:
        report = score(args.episodes, args.verdicts, args.facts, args.meta)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError):
        print("refused: an input file is not readable or not in the expected form", file=sys.stderr)
        return 2
    for path in (args.out_json, args.out_md):
        path.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out_json} and {args.out_md}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
