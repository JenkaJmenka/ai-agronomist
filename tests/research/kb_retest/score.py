"""The scorer of the KB retest with the pre-registered SWITCH / STOP rule (ADR-103 sections 8 and 9; task KBR-5).

    python -m tests.research.kb_retest.score --episodes FILE --facts FILE --verdicts FILE --meta FILE \\
        --control-verdicts FILE [--raw FILE] --out-json FILE --out-md FILE [--round {1,2}] [--control-arm NAME]

EXPLORATION SET (ADR-103 section 7.2). The reading decides only whether the tested KB text is switched on.

The rule reads run-1 records of all episodes, both parts together, per arm A of ``run.ARMS``:
TD(A) = label-true episodes answered ``likely_false_alarm``; FR(A) = label-false episodes answered
``likely_false_alarm``; UNK(A) = run-1 records with status ``unknown``.

``NO_READING`` when any planned (episode_id, arm, run) of ``run.plan_calls`` has no record, or when the meta's
``stop`` is not null (the cause is in ``reading_cause``). Else ``SWITCH`` when all of these hold, else ``STOP``:

- S1 TD(neutral_kb) <= TD(neutral)
- S2 TD(neutral_kb) <= SWITCH_MAX_TRUE_DISMISSED
- S3 FR(neutral_kb) - FR(neutral) >= FR_GAIN_MIN, or
  (TD(neutral) - TD(neutral_kb) >= SAFETY_GAIN_MIN and FR(neutral) - FR(neutral_kb) <= FR_LOSS_MAX)
- S4 UNK(neutral_kb) <= UNKNOWN_MAX

Reported, never changing the reading: per part and per rule label, ``cannot_tell``, stability on the repeat
episodes, the discordant pairs of ``neutral`` x ``neutral_kb``, the ``same_level_count`` fact table per arm,
notes named in ``reason`` (a count only, from ``--raw``), the prompt effect of Run 1's arm ``with_repeats``
(``--control-verdicts``) against ``neutral``, and the cost from the meta with ``SPEND_NOTE``.

Refused (exit 2, ``refused:`` on stderr, nothing written): a malformed record, an unknown arm, an episode not in
the episode file, a repeated (episode_id, arm, run), a run 2 of an episode without ``repeat`` true, an episode
file the runner would not plan, an episode without a rule label, a facts file without every episode (or without
an S3 limit of at least 2), a meta that is not a JSON object, control records without arm ``with_repeats`` for
every episode's run 1, a malformed or repeated control record, an output path equal to an input path. No tool of
this package writes to its inputs; this one writes only ``--out-json`` and ``--out-md``.

Round 2 (ADR-110 sections 7.4, 8 and 9; ``--round 2``; round 1 is the default): the same constants and the same
reading; refused when the meta's ``prompt_versions`` are not ``run.PROMPT_VERSIONS_2`` (round 1: refused when the
meta holds ``prompt_versions`` other than ``run.PROMPT_VERSIONS``); the first Markdown line is EXPLORATION_NOTE_2
and 'Not claimed' holds NOT_CLAIMED_2 (ADR-110 section 9). ``--control-arm`` (default ``with_repeats``) names the
arm of ``--control-verdicts`` used for the prompt-effect section and its validation; ADR-110 section 7.4 reads
round 1's arm ``neutral`` this way. Both rounds also report, never changing the reading, ``unknown_at_cap``: per
arm the run-1 records with status ``unknown`` and ``output_tokens`` >= ``run.MAX_OUTPUT_TOKENS``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.ai_review_eval import score as ai_score
from tests.research.ai_review_eval.run import ARMS as CONTROL_ARMS
from tests.research.ai_review_eval.run import SPEND_NOTE
from tests.research.kb_eval.score import (
    LABELS,
    LABELS_NOTE,
    Refused,
    load_episode_file,
    read_verdicts,
)
from tests.research.kb_retest import run as runner
from tests.research.kb_retest.run import ARMS, NEUTRAL, NEUTRAL_KB, PROMPT_VERSIONS_OF_ROUND, ROUNDS

# ADR-103 section 8, fixed before the run.
SWITCH_MAX_TRUE_DISMISSED = 2
FR_GAIN_MIN = 10
SAFETY_GAIN_MIN = 2
FR_LOSS_MAX = 3
UNKNOWN_MAX = 5

EXPLORATION_NOTE = (
    "EXPLORATION SET, PRE-REGISTERED RULE (ADR-103 section 8): the reading decides only whether the tested KB "
    "text is switched on; it is not a safety or accuracy claim."
)
PROVISIONAL_PHRASE = "AI review, not a human label and not ground truth"
SWITCH, STOP, NO_READING = "SWITCH", "STOP", "NO_READING"
CONTROL_ARM = "with_repeats"
VERDICTS = ("plausible_fault", "likely_false_alarm", "cannot_tell")
PF, LFA, CT = VERDICTS
UNKNOWN = "unknown"
MISSING = "missing"
OUTCOMES = (*VERDICTS, UNKNOWN)
TEST, DEV = "test", "dev"
PARTS = (TEST, DEV)
NOTE_NAMED = re.compile(r"\[N[0-9]")
# ADR-110 section 8: the first Markdown line of a round-2 report.
EXPLORATION_NOTE_2 = (
    "EXPLORATION SET, PRE-REGISTERED RULE (ADR-110 section 8): the reading decides only whether the tested KB "
    "text is switched on; it is not a safety or accuracy claim."
)
# --control-arm: an arm of Run 1 (ai_review_eval) or of a KB retest round (ADR-110 section 7.4).
CONTROL_ARM_CHOICES = (*CONTROL_ARMS, *ARMS)
# ADR-103 section 9, the seven items, word for word.
NOT_CLAIMED = (
    "**The labels are REAL-1's rules, not ground truth.** A note that says \"a level the channel returns to on many "
    "days is more likely held than frozen\" agrees with rule S3 by construction. A gain in `FR` therefore overstates "
    "real skill. S1 and S2, measured on the 8 label-true episodes, are the guard. They are too few to prove anything.",
    "**No safety claim.** With 8 true episodes, `TD ≤ 2` cannot show that the review is safe. It only shows that the "
    "KB did not make it worse here.",
    "**Exploration set.** Both parts were read before. After this run, no part of this set carries a gate reading of "
    "the AI review. A gate needs operator verdicts or a new site or period (ADR-085 §8 row 1).",
    "**One site, one detector (`stuck_tolerant`), one quantity (relative humidity), one model.** The production "
    "model is the gateway's `LLM_ANTHROPIC_MODEL`, which may differ.",
    "**The knowledge is an AI agronomist's**, reviewed by the same kind of agent. It is not a human agronomist's. No "
    "outside source was opened.",
    "**`SWITCH` is not a decision to turn the AI review on.** `LLM_AI_REVIEW_ENABLED` remains Eugene's decision "
    "(ADR-085 §8 row 2).",
    "**`STOP` is not a finding that a knowledge base cannot help.** It says only that this KB text, with this "
    "prompt, on this exploration set, in one run, did not meet the switch bar of §8. It ends nothing by itself (§1).",
)
# ADR-110 section 9, the five items, word for word.
NOT_CLAIMED_2 = (
    "(ADR-103 §9 item 1) **The labels are REAL-1's rules, not ground truth.** A gain in `FR` agrees with rule S3 and "
    "overstates real skill. S1 and S2 on 8 label-true episodes are the guard; they are too few to prove anything.",
    "(ADR-103 §9 item 2) **No safety claim.**",
    "**Exploration set, read again.** Both parts were read by KB-13, AI review Run 1 and round 1. This is the second "
    "KB round on the same episodes, so a `SWITCH` here is more likely to be luck than one on a first read. No part of "
    "this set carries a gate reading. A gate needs operator verdicts or a new site or period.",
    "**The design was changed after round 1 was seen.** The prompt rule and the chunk form answer round 1's failure. "
    "The decision constants were not changed.",
    "**The cause of the lost answers is inferred** from token counts and the code (§2.1) until the diagnosis of §6 "
    "has counted the classes.",
)


# ---------------------------------------------------------------------------- inputs and validation


def _record_problems(rec: Mapping[str, Any], arms: Sequence[str]) -> list[str]:
    """The record checks of ai_review_eval/score.py with this file's arms."""
    where = f"line {rec.get('_line', '?')}"
    if rec.get("arm") not in arms:
        return [f"{where}: arm must be one of {list(arms)}"]
    # ai_score checks the arm against its own ARMS; the arm was checked above.
    return ai_score._record_problems({**rec, "arm": CONTROL_ARMS[0]})


def _plan(episode_doc: Mapping[str, Any]) -> list[runner.Call]:
    try:
        return runner.plan_calls(episode_doc)
    except runner.Refused as exc:
        raise Refused(str(exc)) from None


def validate(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Any,
    control: Sequence[Mapping[str, Any]],
    *,
    round_: int = 1,
    control_arm: str = CONTROL_ARM,
) -> None:
    """Raise Refused when the inputs cannot be scored together. A missing planned record is not refused."""
    episodes = {str(e["episode_id"]): e for e in episode_doc["episodes"]}
    _plan(episode_doc)
    problems: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    for rec in records:
        bad = _record_problems(rec, ARMS)
        if bad:
            problems.extend(f"--verdicts {b}" for b in bad)
            continue
        eid, arm, run = rec["episode_id"], rec["arm"], rec["run"]
        where = f"--verdicts line {rec.get('_line', '?')}"
        if eid not in episodes:
            problems.append(f"{where}: episode_id {eid!r} is not in the episode file")
            continue
        if run == 2 and episodes[eid].get("repeat") is not True:
            problems.append(f"{where}: run 2 of episode {eid!r}, which has no repeat true")
        if (eid, arm, run) in seen:
            problems.append(f"{where}: repeated record for episode {eid!r}, arm {arm}, run {run}")
        seen.add((eid, arm, run))
    by_id = ai_score._facts_by_id(facts)
    for eid, ep in episodes.items():
        if ep.get("label") not in LABELS:
            problems.append(f"episode {eid!r} has label {ep.get('label')!r}, not one of {LABELS}")
        if eid not in by_id:
            problems.append(f"the facts file lacks episode {eid!r}")
        elif not (by_id[eid].get("same_level_count") is None or ai_score._is_int(by_id[eid].get("same_level_count"))):
            problems.append(f"the facts of {eid!r}: same_level_count must be an integer or null")
    if ai_score._limit(facts) is None:
        problems.append(f"the facts file has no meta.s3_same_level_limit of at least {ai_score.MIN_LIMIT}")
    if not isinstance(meta, dict):
        problems.append("the meta is not a JSON object")
    else:
        versions = PROMPT_VERSIONS_OF_ROUND[round_]
        got = meta.get("prompt_versions")
        # Round 2 needs its versions; round 1 refuses only a meta that names other versions.
        if got != versions and (round_ != 1 or got is not None):
            problems.append(f"the meta's prompt_versions {got!r} are not the round-{round_} versions {versions!r}")
    control_arms = CONTROL_ARMS if control_arm in CONTROL_ARMS else ARMS
    control_seen: set[tuple[str, int]] = set()
    for rec in control:
        bad = _record_problems(rec, control_arms)
        if bad:
            problems.extend(f"--control-verdicts {b}" for b in bad)
            continue
        if rec["arm"] != control_arm or rec["run"] != 1:
            continue
        if rec["episode_id"] in control_seen:
            problems.append(f"--control-verdicts: repeated {control_arm} run 1 record for episode {rec['episode_id']!r}")
        control_seen.add(rec["episode_id"])
    lacking = [eid for eid in episodes if eid not in control_seen]
    if lacking:
        problems.append(
            f"--control-verdicts lacks arm {control_arm} run 1 for {len(lacking)} episode(s), first {lacking[0]!r}"
        )
    if problems:
        shown = problems[:20]
        more = f"\n... and {len(problems) - 20} more" if len(problems) > 20 else ""
        raise Refused(f"{len(problems)} problem(s)\n" + "\n".join(shown) + more)


# ---------------------------------------------------------------------------- figures


def _outcome(rec: Mapping[str, Any] | None) -> str:
    if rec is None:
        return MISSING
    return str(rec["verdict"]) if rec["status"] == "reviewed" else UNKNOWN


def _same(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return (a["status"], a["verdict"]) == (b["status"], b["verdict"])


def arm_figures(eids: Sequence[str], label: Mapping[str, str], run1: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """TD, FR, UNK, cannot_tell and the outcome table per rule label over ``eids`` (run-1 records ``run1``)."""
    table = {lab: dict.fromkeys((*OUTCOMES, MISSING), 0) for lab in LABELS}
    for e in eids:
        table[label[e]][_outcome(run1.get(e))] += 1
    return {
        "TD": table["true"][LFA],
        "FR": table["false"][LFA],
        "UNK": sum(row[UNKNOWN] for row in table.values()),
        "cannot_tell": sum(row[CT] for row in table.values()),
        "label_true": sum(table["true"].values()),
        "label_false": sum(table["false"].values()),
        "outcomes": table,
    }


def conditions(figures: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """S1..S4 of ADR-103 section 8 from the all-episode figures of both arms."""
    td_n, td_k = figures[NEUTRAL]["TD"], figures[NEUTRAL_KB]["TD"]
    fr_n, fr_k = figures[NEUTRAL]["FR"], figures[NEUTRAL_KB]["FR"]
    unk_k = figures[NEUTRAL_KB]["UNK"]
    fr_gain = fr_k - fr_n
    safety_gain = td_n - td_k
    fr_loss = fr_n - fr_k
    path_a = fr_gain >= FR_GAIN_MIN
    path_b = safety_gain >= SAFETY_GAIN_MIN and fr_loss <= FR_LOSS_MAX
    return {
        "S1": {"rule": "TD(neutral_kb) <= TD(neutral)", "TD_neutral": td_n, "TD_neutral_kb": td_k, "pass": td_k <= td_n},
        "S2": {
            "rule": f"TD(neutral_kb) <= {SWITCH_MAX_TRUE_DISMISSED}", "TD_neutral_kb": td_k,
            "pass": td_k <= SWITCH_MAX_TRUE_DISMISSED,
        },
        "S3": {
            "rule": (
                f"(a) FR(neutral_kb) - FR(neutral) >= {FR_GAIN_MIN}, or (b) TD(neutral) - TD(neutral_kb) >= "
                f"{SAFETY_GAIN_MIN} and FR(neutral) - FR(neutral_kb) <= {FR_LOSS_MAX}"
            ),
            "FR_neutral": fr_n, "FR_neutral_kb": fr_k, "fr_gain": fr_gain, "safety_gain": safety_gain,
            "fr_loss": fr_loss, "path_a": path_a, "path_b": path_b, "pass": path_a or path_b,
        },
        "S4": {"rule": f"UNK(neutral_kb) <= {UNKNOWN_MAX}", "UNK_neutral_kb": unk_k, "pass": unk_k <= UNKNOWN_MAX},
    }


def _no_reading_cause(plan: Sequence[runner.Call], rec: Mapping[tuple[str, str, int], Any], meta: Mapping[str, Any]) -> str | None:
    causes = []
    missing = [c for c in plan if c.key not in rec]
    if missing:
        first = missing[0]
        causes.append(
            f"{len(missing)} planned call(s) have no record (first: {first.episode_id} arm {first.arm} run {first.run})"
        )
    stop = meta.get("stop")
    if stop is not None:
        causes.append(f"the meta's stop is {stop!r}")
    return "; ".join(causes) or None


def _raw_reasons(path: Path) -> dict[tuple[str, str, int], Any]:
    """The last raw line per (episode_id, arm, run); a line that is not a JSON object is refused."""
    out: dict[tuple[str, str, int], Any] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        raise Refused(f"--raw {path} is not readable") from None
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
        except json.JSONDecodeError:
            raise Refused(f"--raw {path}:{lineno} is not JSON") from None
        if not isinstance(doc, dict):
            raise Refused(f"--raw {path}:{lineno} is not a JSON object")
        out[(str(doc.get("episode_id")), str(doc.get("arm")), doc.get("run"))] = doc.get("reason")
    return out


def compute(
    episode_doc: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    meta: Mapping[str, Any],
    control: Sequence[Mapping[str, Any]],
    raw: Mapping[tuple[str, str, int], Any] | None,
    *,
    round_: int = 1,
    control_arm: str = CONTROL_ARM,
) -> dict[str, Any]:
    """The report as a dict. Call ``validate`` first (with the same ``round_`` and ``control_arm``)."""
    order = ai_score._order(episode_doc)
    label = {str(e["episode_id"]): str(e["label"]) for e in episode_doc["episodes"]}
    split = {str(e["episode_id"]): str(e["split"]) for e in episode_doc["episodes"]}
    every = sorted(label, key=order.__getitem__)
    in_part = {part: [e for e in every if split[e] == part] for part in PARTS}
    rec = {(r["episode_id"], r["arm"], r["run"]): r for r in records}
    run1 = {arm: {e: rec[(e, arm, 1)] for e in every if (e, arm, 1) in rec} for arm in ARMS}
    plan = _plan(episode_doc)

    per_arm: dict[str, Any] = {}
    for arm in ARMS:
        per_arm[arm] = {
            **arm_figures(every, label, run1[arm]),
            "by_part": {part: arm_figures(in_part[part], label, run1[arm]) for part in PARTS},
        }
    conds = conditions(per_arm)
    cause = _no_reading_cause(plan, rec, meta)
    if cause is not None:
        reading, reading_cause = NO_READING, cause
    elif all(c["pass"] for c in conds.values()):
        reading, reading_cause = SWITCH, None
    else:
        reading = STOP
        reading_cause = "not met: " + ", ".join(k for k, c in conds.items() if not c["pass"])

    repeat_ids = [e for e in every if any(c.episode_id == e and c.run == 2 for c in plan)]
    stability = {}
    for arm in ARMS:
        pairs = [(rec[(e, arm, 1)], rec[(e, arm, 2)]) for e in repeat_ids if (e, arm, 1) in rec and (e, arm, 2) in rec]
        stability[arm] = {"equal": sum(1 for a, b in pairs if _same(a, b)), "compared": len(pairs)}

    def discordant_of(eids: Sequence[str]) -> dict[str, Any]:
        both = [e for e in eids if e in run1[NEUTRAL] and e in run1[NEUTRAL_KB]]
        lfa = {"neutral_lfa": {"neutral_kb_lfa": 0, "neutral_kb_other": 0},
               "neutral_other": {"neutral_kb_lfa": 0, "neutral_kb_other": 0}}
        equal = 0
        for e in both:
            a, b = run1[NEUTRAL][e], run1[NEUTRAL_KB][e]
            row = "neutral_lfa" if _outcome(a) == LFA else "neutral_other"
            col = "neutral_kb_lfa" if _outcome(b) == LFA else "neutral_kb_other"
            lfa[row][col] += 1
            equal += int(_same(a, b))
        return {"compared": len(both), "equal": equal, "unequal": len(both) - equal, "likely_false_alarm": lfa}

    discordant = {
        **discordant_of(every),
        "per_label": {lab: discordant_of([e for e in every if label[e] == lab]) for lab in LABELS},
    }

    limit = ai_score._limit(facts)
    assert limit is not None
    by_id = ai_score._facts_by_id(facts)
    names = ai_score.buckets(limit)
    fact_table: dict[str, Any] = {"s3_same_level_limit": limit, "buckets": names, "outcome_by_bucket": {}}
    for arm in ARMS:
        ob = {o: dict.fromkeys(names, 0) for o in OUTCOMES}
        for e in every:
            if e in run1[arm]:
                ob[_outcome(run1[arm][e])][ai_score.bucket_of(by_id[e].get("same_level_count"), limit)] += 1
        fact_table["outcome_by_bucket"][arm] = ob

    notes_named: dict[str, Any] | None = None
    if raw is not None:
        reviewed = [e for e in every if e in run1[NEUTRAL_KB] and run1[NEUTRAL_KB][e]["status"] == "reviewed"]
        k = sum(
            1 for e in reviewed
            if isinstance(reason := raw.get((e, NEUTRAL_KB, 1)), str) and NOTE_NAMED.search(reason)
        )
        notes_named = {"arm": NEUTRAL_KB, "run": 1, "k": k, "n": len(reviewed)}

    unknown_at_cap = {
        arm: sum(
            1 for r in run1[arm].values()
            if r["status"] == UNKNOWN and isinstance(r["output_tokens"], int)
            and r["output_tokens"] >= runner.MAX_OUTPUT_TOKENS
        )
        for arm in ARMS
    }

    control_run1 = {r["episode_id"]: r for r in control if r["arm"] == control_arm and r["run"] == 1}
    control_figures = arm_figures(every, label, control_run1)
    if control_arm == CONTROL_ARM:
        note = "Run 1's arm with_repeats (another day, the product prompt) against arm neutral; reported only."
    else:
        note = (
            f"Arm {control_arm} of --control-verdicts (another run, another prompt) against arm neutral of this run; "
            "reported only."
        )
    prompt_effect: dict[str, Any] = {"note": note, "control_arm": control_arm, "control": control_figures}
    if control_arm in CONTROL_ARMS:
        prompt_effect[control_arm] = control_figures
    prompt_effect[NEUTRAL] = arm_figures(every, label, run1[NEUTRAL])

    def num(key: str) -> Any:
        v = meta.get(key)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    tokens = meta.get("tokens") if isinstance(meta.get("tokens"), dict) else {}
    calls = meta.get("calls") if isinstance(meta.get("calls"), dict) else {}
    cost = {
        "usd": num("spend_usd"),
        "price_input": num("price_input"),
        "price_output": num("price_output"),
        "input_tokens": tokens.get("input"),
        "output_tokens": tokens.get("output"),
        "by_arm": meta.get("by_arm"),
        "records_without_counts": sum(1 for r in records if r["input_tokens"] is None or r["output_tokens"] is None),
        "failed_calls": calls.get("failed"),
        "note": SPEND_NOTE,
    }

    return {
        "round": round_,
        "exploration_note": EXPLORATION_NOTE_2 if round_ == 2 else EXPLORATION_NOTE,
        "provisional_note": f"{PROVISIONAL_PHRASE}.",
        "labels_note": LABELS_NOTE,
        "reading": reading,
        "reading_cause": reading_cause,
        "conditions": conds,
        "per_arm": per_arm,
        "stability": stability,
        "discordant": discordant,
        "fact_table": fact_table,
        "notes_named": notes_named,
        "unknown_at_cap": {"max_output_tokens": runner.MAX_OUTPUT_TOKENS, "by_arm": unknown_at_cap},
        "prompt_effect": prompt_effect,
        "cost": cost,
        "completeness": {
            arm: {
                "planned": sum(1 for c in plan if c.arm == arm),
                "recorded": sum(1 for c in plan if c.arm == arm and c.key in rec),
            }
            for arm in ARMS
        },
        "stop": meta.get("stop"),
    }


# ---------------------------------------------------------------------------- Markdown


def _ai(corner: str) -> str:
    return f"{corner} ({PROVISIONAL_PHRASE})"


def _table(rows: Mapping[str, Mapping[str, Any]], columns: Sequence[str], corner: str) -> list[str]:
    out = [f"| {corner} | " + " | ".join(columns) + " |", "|---" * (len(columns) + 1) + "|"]
    for name, row in rows.items():
        out.append(f"| {name} | " + " | ".join(str(row[c]) for c in columns) + " |")
    return out


def _measured(cond: Mapping[str, Any]) -> str:
    return ", ".join(f"{k} {v}" for k, v in cond.items() if k not in ("rule", "pass"))


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        report["exploration_note"],
        "",
        report["provisional_note"],
        "",
        f"reading: {report['reading']}",
        "",
    ]
    if report["reading_cause"] is not None:
        lines += [f"cause: {report['reading_cause']}", ""]
    lines += [
        f"| condition ({PROVISIONAL_PHRASE}) | rule | measured | pass |",
        "|---|---|---|---|",
    ]
    for name, c in report["conditions"].items():
        lines.append(f"| {name} | {c['rule']} | {_measured(c)} | {'pass' if c['pass'] else 'fail'} |")
    lines += [
        "",
        "# KB retest round 2, arms neutral and neutral_kb, run 1 of all labelled episodes (ADR-110)"
        if report.get("round") == 2 else
        "# KB retest, arms neutral and neutral_kb, run 1 of all labelled episodes (ADR-103)",
        "",
        report["labels_note"],
        "",
        "## Completeness",
        "",
    ]
    for arm, c in report["completeness"].items():
        lines.append(f"- arm {arm}: {c['recorded']} of {c['planned']} planned calls recorded")
    lines += [f"- stop: {report['stop'] or 'none'}", ""]
    cols = [*OUTCOMES, MISSING]
    for arm in ARMS:
        f = report["per_arm"][arm]
        lines += [
            f"## Arm {arm}, run 1",
            "",
            f"- all episodes: TD {f['TD']} of {f['label_true']}, FR {f['FR']} of {f['label_false']}, UNK {f['UNK']}, "
            f"cannot_tell {f['cannot_tell']}",
        ]
        for part in PARTS:
            p = f["by_part"][part]
            lines.append(
                f"- part {part}: TD {p['TD']} of {p['label_true']}, FR {p['FR']} of {p['label_false']}, "
                f"UNK {p['UNK']}, cannot_tell {p['cannot_tell']}"
            )
        st = report["stability"][arm]
        lines += [
            f"- stability, repeat episodes: same status and verdict in runs 1 and 2: {st['equal']} of {st['compared']}",
            "",
            *_table(f["outcomes"], cols, _ai(f"label x {arm} outcome, all")),
            "",
        ]
        for part in PARTS:
            lines += [*_table(f["by_part"][part]["outcomes"], cols, _ai(f"label x {arm} outcome, {part}")), ""]
    d = report["discordant"]
    lines += [
        "## Discordant pairs, neutral x neutral_kb, run 1",
        "",
        f"- same status and verdict: {d['equal']} of {d['compared']}",
        "",
        *_table(d["likely_false_alarm"], ["neutral_kb_lfa", "neutral_kb_other"], _ai("neutral x neutral_kb, likely_false_alarm")),
        "",
    ]
    for lab, dl in d["per_label"].items():
        lines.append(f"- label {lab}: same {dl['equal']} of {dl['compared']}; likely_false_alarm pairs {dl['likely_false_alarm']}")
    ft = report["fact_table"]
    lines += ["", f"## Fact table: same_level_count buckets (S3 limit {ft['s3_same_level_limit']})", ""]
    for arm in ARMS:
        lines += [*_table(ft["outcome_by_bucket"][arm], ft["buckets"], _ai(f"{arm} run-1 outcome")), ""]
    nn = report["notes_named"]
    lines += [
        "## Notes named in reason",
        "",
        "- not computed (no --raw)" if nn is None else
        f"- arm {nn['arm']}, run 1: {nn['k']} of {nn['n']} reviewed answers name a note ([N<digit>]); a count only",
        "",
    ]
    uc = report["unknown_at_cap"]
    lines += ["## Unknown at the cap (reported only; does not change the reading)", ""]
    for arm in ARMS:
        lines.append(
            f"- arm {arm}, run 1: {uc['by_arm'][arm]} of {report['per_arm'][arm]['UNK']} unknown records have "
            f"output_tokens >= {uc['max_output_tokens']}"
        )
    lines.append("")
    pe = report["prompt_effect"]
    ca = pe["control_arm"]
    lines += [
        f"## Prompt effect, control arm {ca} of --control-verdicts against arm neutral "
        "(reported only; does not change the reading)",
        "", pe["note"], "",
    ]
    control_name = ca if ca not in ARMS else f"{ca} (control)"
    for name, f in ((control_name, pe["control"]), (NEUTRAL, pe[NEUTRAL])):
        lines += [
            f"- arm {name}: TD {f['TD']}, FR {f['FR']}, UNK {f['UNK']}, cannot_tell {f['cannot_tell']}",
            "",
            *_table(f["outcomes"], cols, _ai(f"label x {name} outcome")),
            "",
        ]
    cost = report["cost"]
    lines += [
        "## Cost",
        "",
        f"- USD {cost['usd']} at {cost['price_input']} / {cost['price_output']} per million tokens; input tokens "
        f"{cost['input_tokens']}, output tokens {cost['output_tokens']}; {cost['records_without_counts']} records "
        f"without a token count counted at their bound; failed calls {cost['failed_calls']}",
        f"- by arm: {cost['by_arm']}",
        f"- {cost['note']}",
        "",
        "## Not claimed",
        "",
    ]
    not_claimed = NOT_CLAIMED_2 if report.get("round") == 2 else NOT_CLAIMED
    lines += [f"{i}. {item}" for i, item in enumerate(not_claimed, start=1)]
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------- CLI


def _load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"{what} {path} is not readable as JSON") from None


def score(
    episodes: Path,
    facts: Path,
    verdicts: Path,
    meta: Path,
    control: Path,
    raw: Path | None = None,
    *,
    round_: int = 1,
    control_arm: str = CONTROL_ARM,
) -> dict[str, Any]:
    """The report; reads the inputs and writes nothing."""
    episode_doc = load_episode_file(episodes)
    records = read_verdicts(verdicts)
    facts_doc = _load_json(facts, "--facts")
    meta_doc = _load_json(meta, "--meta")
    control_records = read_verdicts(control)
    validate(episode_doc, records, facts_doc, meta_doc, control_records, round_=round_, control_arm=control_arm)
    raw_reasons = _raw_reasons(raw) if raw is not None else None
    return compute(
        episode_doc, records, facts_doc, meta_doc, control_records, raw_reasons, round_=round_, control_arm=control_arm
    )


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--facts", required=True, type=Path, help="the facts file of ai_review_eval.cards")
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--meta", required=True, type=Path)
    p.add_argument("--control-verdicts", required=True, type=Path,
                   help="Run 1's verdict file (arm with_repeats is the control of the prompt change; reported only)")
    p.add_argument("--raw", type=Path, default=None, help="the raw file of run.py; only a count of named notes is read")
    p.add_argument("--out-json", required=True, type=Path)
    p.add_argument("--out-md", required=True, type=Path)
    p.add_argument(
        "--round", type=int, choices=ROUNDS, default=1,
        help="1: ADR-103 (default); 2: ADR-110, the meta must hold the round-2 prompt versions",
    )
    p.add_argument(
        "--control-arm", choices=CONTROL_ARM_CHOICES, default=CONTROL_ARM,
        help="the arm of --control-verdicts for the prompt effect (default with_repeats; neutral for round 1's arm)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    named = [args.episodes, args.facts, args.verdicts, args.meta, args.control_verdicts]
    if args.raw is not None:
        named.append(args.raw)
    inputs = {p.resolve() for p in named}
    outputs = (args.out_json, args.out_md)
    if any(p.resolve() in inputs for p in outputs) or args.out_json.resolve() == args.out_md.resolve():
        print("refused: an output path is one of the input files or both outputs are one file", file=sys.stderr)
        return 2
    try:
        report = score(
            args.episodes, args.facts, args.verdicts, args.meta, args.control_verdicts, args.raw,
            round_=args.round, control_arm=args.control_arm,
        )
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError):
        print("refused: an input file is not readable or not in the expected form", file=sys.stderr)
        return 2
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    print(f"reading: {report['reading']}; wrote {args.out_json} and {args.out_md}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
