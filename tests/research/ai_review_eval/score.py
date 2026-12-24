"""The report of the two-arm AI review exploration run (ADR-094 section 4.4, ADR-096 sections 6 and 7; AG3-4).

    python -m tests.research.ai_review_eval.score --episodes FILE --verdicts FILE --facts FILE --meta FILE \\
        --out-json FILE --out-md FILE --out-provisional FILE

EXPLORATION, not a gate reading: the report gives figures only and computes no decision word.

Inputs: the episode file of ``kb_eval/episodes.py``, the verdict file of ``run.py`` (one JSON line per answered
call with exactly ``run.RECORD_KEYS``), the facts file of ``cards.py`` and the run meta of ``run.py`` (for
the price, the tokens, the spend, the failed calls and the stop). Refused (exit 2, ``refused:`` on stderr): a
malformed record, an unknown arm, an episode not in the episode file, a repeated (episode_id, arm, run), a run 2
of an episode without ``repeat`` true, an episode file the runner would not plan (a split other than dev or
test, a dev episode with ``repeat`` true), a facts file without every episode (or without an S3 limit of at
least 2), a meta without numeric prices, without integer ``tokens.input``, ``tokens.output``,
``tokens.records_without_counts`` and ``calls.failed``, without a numeric ``spend_usd`` or without ``by_arm``
for every arm. A planned call (from the episode file and ``run.ARMS``) without a record is refused UNLESS the
meta's ``stop`` starts with ``stopped: ceiling``: then it is counted as ``missing`` per arm, part and rule label,
and every figure covers the recorded calls. Records of dev episodes are scored.

The cost (ADR-095 N2, N3) is the runner's: tokens and USD come from the meta, where a null token count was
taken at its bound; ``records_without_counts`` is counted from the verdict file, ``failed_calls`` comes from
the meta, and ``note`` is ``run.SPEND_NOTE``.

All AI figures are of run 1 unless named. Parts ``test`` and ``dev`` are always apart, never summed into one
figure. ``fact_table`` puts the rule label and the run-1 outcome beside the bucket of ``same_level_count`` from
the facts file, so a reader sees how much of any agreement the fact alone explains (ADR-094 section 1).

``--out-provisional`` holds the AI outcomes under the key ``agent_provisional`` with PROVISIONAL_NOTE (ADR-096
section 6). No key of that file equals or contains ``label``; the rule label is never copied into it. No tool of
this package writes to ``--episodes``, ``--facts``, ``--verdicts`` or ``--meta``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.ai_review_eval import run as runner
from tests.research.ai_review_eval.run import ARMS, RECORD_KEYS, SPEND_NOTE
from tests.research.kb_eval.score import LABELS, LABELS_NOTE, Refused, load_episode_file, read_verdicts, wilson

EXPLORATION_NOTE = (
    "EXPLORATION, not a gate reading (ADR-096 section 1; ADR-072 section 9.1 'One read, still'); "
    "dev and test parts are both read."
)
PROVISIONAL_PHRASE = "AI review, not a human label and not ground truth"
PROVISIONAL_NOTE = (
    "AI review, not a human label and not ground truth. Provisional labels from an AI review (ADR-096 section 6); "
    "never merged with the rule labels of REAL-1 or with human labels."
)
KB13_LINE = (
    "KB-13 (from ADR-072 section 9.1, not recomputed): arm kb 0 of 68 likely_false_alarm, cannot_tell for all 78; "
    "arm no_kb 29 of 68 likely_false_alarm (first run)."
)
SUPERSEDED_LINE = "ADR-094's one-arm run (AG3-2) was not made; it is superseded by this run."
ARM_TEXT = {
    "with_repeats": "the card as cards.py built it, with its repeats item (ADR-094)",
    "no_repeats": "the same card with the repeats item left out (ADR-096 section 4.1)",
}
VERDICTS = ("plausible_fault", "likely_false_alarm", "cannot_tell")
UNKNOWN = "unknown"
MISSING = "missing"
OUTCOMES = (*VERDICTS, UNKNOWN)
STATUSES = ("reviewed", UNKNOWN)
CONFIDENCES = ("low", "medium", "high")
PF, LFA, CT = VERDICTS
TEST, DEV = "test", "dev"
PARTS = (TEST, DEV)
CEILING_STOP = "stopped: ceiling"
PROVISIONAL_KEYS = ("episode_id", "split", "arm", "run", "status", "verdict", "confidence", "unknown_reason")
SOURCE_KEYS = ("model", "prompt_version", "commit", "episodes_sha256", "cards_sha256", "price_input", "price_output")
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


def _limit(facts: Mapping[str, Any]) -> int | None:
    meta = facts.get("meta") if isinstance(facts, dict) else None
    limit = meta.get("s3_same_level_limit") if isinstance(meta, dict) else None
    return limit if _is_int(limit) and limit >= MIN_LIMIT else None


def _facts_by_id(facts: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    eps = facts.get("episodes") if isinstance(facts, dict) else None
    if not isinstance(eps, list):
        return {}
    return {str(f["episode_id"]): f for f in eps if isinstance(f, dict) and "episode_id" in f}


def _number(meta: Mapping[str, Any], key: str) -> float | None:
    v = meta.get(key) if isinstance(meta, dict) else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _price(meta: Mapping[str, Any], key: str) -> float | None:
    return _number(meta, key)


def _meta_int(meta: Mapping[str, Any], group: str, key: str) -> int | None:
    part = meta.get(group) if isinstance(meta, dict) else None
    v = part.get(key) if isinstance(part, dict) else None
    return v if _is_int(v) else None


def _spend(meta: Mapping[str, Any]) -> float | None:
    return _number(meta, "spend_usd")


def _by_arm(meta: Mapping[str, Any], arm: str) -> dict[str, Any] | None:
    """``{input, output, spend_usd}`` of the meta's ``by_arm[arm]``; None when a field is not a number."""
    block = meta.get("by_arm") if isinstance(meta, dict) else None
    one = block.get(arm) if isinstance(block, dict) else None
    if not isinstance(one, dict) or not _is_int(one.get("input")) or not _is_int(one.get("output")):
        return None
    usd = _number(one, "spend_usd")
    return None if usd is None else {"input": one["input"], "output": one["output"], "spend_usd": usd}


def _stop(meta: Mapping[str, Any]) -> str | None:
    stop = meta.get("stop") if isinstance(meta, dict) else None
    return stop if isinstance(stop, str) else None


def _ceiling_stopped(meta: Mapping[str, Any]) -> bool:
    stop = _stop(meta)
    return stop is not None and stop.startswith(CEILING_STOP)


def _without_counts(rec: Mapping[str, Any]) -> bool:
    return rec["input_tokens"] is None or rec["output_tokens"] is None


def _plan(episode_doc: Mapping[str, Any]) -> list[runner.Call]:
    """The runner's plan of the episode file; its refusal becomes ours."""
    try:
        return runner.plan_calls(episode_doc)
    except runner.Refused as exc:
        raise Refused(str(exc)) from None


def validate(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Mapping[str, Any],
) -> None:
    """Raise Refused when the inputs cannot be scored together."""
    episodes = {str(e["episode_id"]): e for e in episode_doc["episodes"]}
    plan = _plan(episode_doc)
    problems: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    for rec in records:
        bad = _record_problems(rec)
        if bad:
            problems.extend(bad)
            continue
        eid, arm, run = rec["episode_id"], rec["arm"], rec["run"]
        where = f"line {rec.get('_line', '?')}"
        if eid not in episodes:
            problems.append(f"{where}: episode_id {eid!r} is not in the episode file")
            continue
        if run == 2 and episodes[eid].get("repeat") is not True:
            problems.append(f"{where}: run 2 of episode {eid!r}, which has no repeat true")
        if (eid, arm, run) in seen:
            problems.append(f"{where}: repeated record for episode {eid!r}, arm {arm}, run {run}")
        seen.add((eid, arm, run))
    if not _ceiling_stopped(meta):
        for call in plan:
            if call.key not in seen:
                problems.append(
                    f"episode {call.episode_id!r} lacks run {call.run} in arm {call.arm}, and the meta's stop is not "
                    f"'{CEILING_STOP}'"
                )
    by_id = _facts_by_id(facts)
    for eid, ep in episodes.items():
        if ep.get("label") not in LABELS:
            problems.append(f"episode {eid!r} has label {ep.get('label')!r}, not one of {LABELS}")
        if eid not in by_id:
            problems.append(f"the facts file lacks episode {eid!r}")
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
    for arm in ARMS:
        if _by_arm(meta, arm) is None:
            problems.append(f"the meta has no by_arm.{arm} with integer input and output and a numeric spend_usd")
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


def _same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return (a["status"], a["verdict"]) == (b["status"], b["verdict"])


def _order(episode_doc: Mapping[str, Any]) -> dict[str, int]:
    """Each episode's place by (onset, episode_id), as the runner orders its plan."""
    eps = sorted(episode_doc["episodes"], key=lambda e: (runner.onset_of(e), str(e["episode_id"])))
    return {str(e["episode_id"]): i for i, e in enumerate(eps)}


def compute(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Mapping[str, Any],
) -> dict[str, Any]:
    """The report as a dict. Call ``validate`` first."""
    order = _order(episode_doc)
    label = {str(e["episode_id"]): str(e["label"]) for e in episode_doc["episodes"]}
    split = {str(e["episode_id"]): str(e["split"]) for e in episode_doc["episodes"]}
    in_part = {part: sorted((e for e in label if split[e] == part), key=order.__getitem__) for part in PARTS}
    rec = {(r["episode_id"], r["arm"], r["run"]): r for r in records}
    plan = _plan(episode_doc)
    by_id = _facts_by_id(facts)
    limit = _limit(facts)
    assert limit is not None

    def r1(arm: str, eid: str) -> Mapping[str, Any] | None:
        return rec.get((eid, arm, 1))

    outcomes: dict[str, Any] = {}
    false_recognised: dict[str, Any] = {}
    true_lost: dict[str, Any] = {}
    unknown_run1: dict[str, Any] = {}
    stability: dict[str, Any] = {}
    for arm in ARMS:
        outcomes[arm], false_recognised[arm], true_lost[arm], unknown_run1[arm] = {}, {}, {}, {}
        for part in PARTS:
            table = {lab: dict.fromkeys((*OUTCOMES, MISSING), 0) for lab in LABELS}
            for eid in in_part[part]:
                r = r1(arm, eid)
                table[label[eid]][_outcome(r) if r is not None else MISSING] += 1
            outcomes[arm][part] = table
            false_ids = [e for e in in_part[part] if label[e] == "false" and r1(arm, e) is not None]
            k = sum(1 for e in false_ids if _outcome(r1(arm, e)) == LFA)  # type: ignore[arg-type]
            lo, hi = wilson(k, len(false_ids)) if false_ids else (None, None)
            false_recognised[arm][part] = {
                "k": k, "n": len(false_ids), "wilson_lower": lo, "wilson_upper": hi,
                "missing": table["false"][MISSING],
            }
            true_lost[arm][part] = [
                e for e in in_part[part]
                if label[e] == "true" and r1(arm, e) is not None and _outcome(r1(arm, e)) == LFA  # type: ignore[arg-type]
            ]
            reasons = Counter(
                str(r["unknown_reason"]) for e in in_part[part]
                if (r := r1(arm, e)) is not None and r["status"] == UNKNOWN
            )
            unknown_run1[arm][part] = dict(sorted(reasons.items()))
        pairs = [
            (rec[(e, arm, 1)], rec[(e, arm, 2)]) for e in in_part[TEST]
            if (e, arm, 1) in rec and (e, arm, 2) in rec
        ]
        stability[arm] = {"equal": sum(1 for a, b in pairs if _same(a, b)), "compared": len(pairs)}
    unknown_all = Counter(str(r["unknown_reason"]) for r in records if r["status"] == UNKNOWN)

    agreement: dict[str, Any] = {}
    for part in PARTS:
        both = [e for e in in_part[part] if r1(ARMS[0], e) is not None and r1(ARMS[1], e) is not None]
        table = {o: dict.fromkeys(OUTCOMES, 0) for o in OUTCOMES}
        per_label = {lab: {"equal": 0, "compared": 0} for lab in LABELS}
        per_episode = []
        for e in both:
            a, b = r1(ARMS[0], e), r1(ARMS[1], e)
            assert a is not None and b is not None
            table[_outcome(a)][_outcome(b)] += 1
            same = _same(a, b)
            per_label[label[e]]["compared"] += 1
            per_label[label[e]]["equal"] += int(same)
            per_episode.append({"episode_id": e, "part": part, "equal": same})
        agreement[part] = {
            "equal": sum(1 for p in per_episode if p["equal"]),
            "compared": len(both),
            "table": table,
            "per_label": per_label,
            "per_episode": per_episode,
        }

    repeats_cited: dict[str, Any] = {ARMS[0]: {}}
    for part in PARTS:
        answered = [
            e for e in in_part[part]
            if (r := r1(ARMS[0], e)) is not None and r["status"] == "reviewed" and r["verdict"] is not None
        ]
        cited = sum(
            1 for e in answered
            if by_id[e].get("repeats_ref") is not None
            and by_id[e].get("repeats_ref") in (r1(ARMS[0], e)["evidence_refs"] or [])  # type: ignore[index]
        )
        repeats_cited[ARMS[0]][part] = {"k": cited, "n": len(answered)}

    names = buckets(limit)
    label_by_bucket: dict[str, Any] = {}
    outcome_by_bucket: dict[str, Any] = {arm: {} for arm in ARMS}
    for part in PARTS:
        lb = {lab: dict.fromkeys(names, 0) for lab in LABELS}
        for e in in_part[part]:
            lb[label[e]][bucket_of(by_id[e].get("same_level_count"), limit)] += 1
        label_by_bucket[part] = lb
        for arm in ARMS:
            ob = {o: dict.fromkeys(names, 0) for o in OUTCOMES}
            for e in in_part[part]:
                r = r1(arm, e)
                if r is not None:
                    ob[_outcome(r)][bucket_of(by_id[e].get("same_level_count"), limit)] += 1
            outcome_by_bucket[arm][part] = ob

    pin, pout = _price(meta, "price_input"), _price(meta, "price_output")
    tin, tout = _meta_int(meta, "tokens", "input"), _meta_int(meta, "tokens", "output")
    failed, usd = _meta_int(meta, "calls", "failed"), _spend(meta)
    assert pin is not None and pout is not None and tin is not None and tout is not None
    assert failed is not None and usd is not None

    completeness: dict[str, Any] = {}
    for arm in ARMS:
        planned = sum(1 for c in plan if c.arm == arm)
        recorded = sum(1 for c in plan if c.arm == arm and c.key in rec)
        # ADR-097 N3: the run's stop line only on an arm that was cut (recorded < planned); else None.
        completeness[arm] = {
            "planned": planned,
            "recorded": recorded,
            "stop": _stop(meta) if recorded < planned else None,
        }

    return {
        "exploration_note": EXPLORATION_NOTE,
        "provisional_note": PROVISIONAL_NOTE,
        "labels_note": LABELS_NOTE,
        "outcomes": outcomes,
        "false_recognised": false_recognised,
        "true_lost": true_lost,
        "unknown": {"run_1": unknown_run1, "all_records": dict(sorted(unknown_all.items()))},
        "agreement": agreement,
        "stability": stability,
        "repeats_cited": repeats_cited,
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
            "by_arm": {arm: _by_arm(meta, arm) for arm in ARMS},
            "records_without_counts": sum(1 for r in records if _without_counts(r)),
            "failed_calls": failed,
            "note": SPEND_NOTE,
        },
        "completeness": completeness,
    }


def provisional(
    episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]], meta: Mapping[str, Any]
) -> dict[str, Any]:
    """The ``agent_provisional`` file (ADR-096 section 6): AI outcomes only, never a rule label."""
    order = _order(episode_doc)
    split = {str(e["episode_id"]): str(e["split"]) for e in episode_doc["episodes"]}
    entries = [
        {k: (split[r["episode_id"]] if k == "split" else r[k]) for k in PROVISIONAL_KEYS}
        for r in records
    ]
    entries.sort(key=lambda x: (ARMS.index(x["arm"]), PARTS.index(x["split"]), order[x["episode_id"]], x["run"]))
    return {
        "note": PROVISIONAL_NOTE,
        "exploration_note": EXPLORATION_NOTE,
        "source": {k: meta.get(k) for k in SOURCE_KEYS},
        "arms": dict(ARM_TEXT),
        "agent_provisional": entries,
    }


# ---------------------------------------------------------------------------- Markdown


def _pct(lo: float | None, hi: float | None) -> str:
    return "n/a" if lo is None or hi is None else f"{lo * 100:.1f} % to {hi * 100:.1f} %"


def _table(rows: Mapping[str, Mapping[str, int]], columns: Sequence[str], corner: str) -> list[str]:
    out = [f"| {corner} | " + " | ".join(columns) + " |", "|---" * (len(columns) + 1) + "|"]
    for name, row in rows.items():
        out.append(f"| {name} | " + " | ".join(str(row[c]) for c in columns) + " |")
    return out


def _ai(corner: str) -> str:
    """The corner of a table of AI outcomes: its header line carries the provisional phrase."""
    return f"{corner} ({PROVISIONAL_PHRASE})"


def _counts(d: Mapping[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in d.items()) or "none"


def render_markdown(report: Mapping[str, Any]) -> str:
    ft, cost = report["fact_table"], report["cost"]
    lines = [
        report["exploration_note"],
        "",
        report["provisional_note"],
        "",
        "# AI review, two arms, on all labelled KB-13 episodes (ADR-096)",
        "",
        report["labels_note"],
        "",
        KB13_LINE,
        "",
        SUPERSEDED_LINE,
        "",
        "## Completeness",
        "",
    ]
    for arm, c in report["completeness"].items():
        lines.append(f"- arm {arm}: {c['recorded']} of {c['planned']} planned calls recorded; stop: {c['stop'] or 'none'}")
    lines.append("")
    for arm in ARMS:
        for part in PARTS:
            fr = report["false_recognised"][arm][part]
            lost = report["true_lost"][arm][part]
            lines += [
                f"## Arm {arm}, part {part}, run 1",
                "",
                f"- arm {arm}, part {part}: label false called likely_false_alarm: {fr['k']} of {fr['n']} "
                f"(Wilson 95 %: {_pct(fr['wilson_lower'], fr['wilson_upper'])}); missing {fr['missing']}",
                f"- arm {arm}, part {part}: label true called likely_false_alarm: {', '.join(lost) or 'none'}",
                f"- arm {arm}, part {part}: unknown: {_counts(report['unknown']['run_1'][arm][part])}",
            ]
            if arm == ARMS[0]:
                rc = report["repeats_cited"][arm][part]
                lines.append(f"- arm {arm}, part {part}: answers with a verdict naming the repeats item: {rc['k']} of {rc['n']}")
            lines += [
                "",
                *_table(report["outcomes"][arm][part], [*OUTCOMES, MISSING], _ai(f"label x {arm} {part} outcome")),
                "",
            ]
        st = report["stability"][arm]
        lines += [f"- arm {arm}, test part: same status and verdict in runs 1 and 2: {st['equal']} of {st['compared']}", ""]
    lines += [f"- unknown, all records (summed over arms and parts, not a per-part figure): {_counts(report['unknown']['all_records'])}", ""]
    for part in PARTS:
        ag = report["agreement"][part]
        per_label = ", ".join(f"{k} {v['equal']} of {v['compared']}" for k, v in ag["per_label"].items())
        lines += [
            f"## Agreement between the arms, part {part}",
            "",
            f"- part {part}: same status and verdict in both arms: {ag['equal']} of {ag['compared']} ({per_label})",
            "",
            *_table(ag["table"], list(OUTCOMES), _ai(f"with_repeats x no_repeats, {part}")),
            "",
        ]
    lines += [f"## Fact table: same_level_count buckets (S3 limit {ft['s3_same_level_limit']})", ""]
    for part in PARTS:
        lines += [*_table(ft["label_by_bucket"][part], ft["buckets"], f"rule label, {part}"), ""]
        for arm in ARMS:
            lines += [
                *_table(ft["outcome_by_bucket"][arm][part], ft["buckets"], _ai(f"{arm} {part} run-1 outcome")),
                "",
            ]
    by_arm = "; ".join(
        f"arm {arm} input {v['input']}, output {v['output']}, USD {v['spend_usd']:.2f}" for arm, v in cost["by_arm"].items()
    )
    lines += [
        "## Cost",
        "",
        f"- calls {cost['calls']}, input tokens {cost['input_tokens']}, output tokens {cost['output_tokens']}, "
        f"USD {cost['usd']:.2f} at {cost['price_input']:g} / {cost['price_output']:g} per million tokens; "
        f"{cost['records_without_counts']} records without a token count counted at their bound; "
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


def score_all(episodes: Path, verdicts: Path, facts: Path, meta: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(report, provisional file)``; reads the four inputs and writes nothing."""
    episode_doc = load_episode_file(episodes)
    records = read_verdicts(verdicts)
    facts_doc = _load_json(facts, "--facts")
    meta_doc = _load_json(meta, "--meta")
    validate(episode_doc, records, facts_doc, meta_doc)
    return compute(episode_doc, records, facts_doc, meta_doc), provisional(episode_doc, records, meta_doc)


def score(episodes: Path, verdicts: Path, facts: Path, meta: Path) -> dict[str, Any]:
    return score_all(episodes, verdicts, facts, meta)[0]


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--facts", required=True, type=Path)
    p.add_argument("--meta", required=True, type=Path)
    p.add_argument("--out-json", required=True, type=Path)
    p.add_argument("--out-md", required=True, type=Path)
    p.add_argument("--out-provisional", required=True, type=Path,
                   help="the agent_provisional file (ADR-096 section 6); no key of it names a label")
    args = p.parse_args(argv)
    inputs = {args.episodes.resolve(), args.verdicts.resolve(), args.facts.resolve(), args.meta.resolve()}
    outputs = (args.out_json, args.out_md, args.out_provisional)
    if any(path.resolve() in inputs for path in outputs):
        print("refused: an output path is one of the input files", file=sys.stderr)
        return 2
    try:
        report, prov = score_all(args.episodes, args.verdicts, args.facts, args.meta)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError):
        print("refused: an input file is not readable or not in the expected form", file=sys.stderr)
        return 2
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    args.out_provisional.write_text(json.dumps(prov, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out_json}, {args.out_md} and {args.out_provisional}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
