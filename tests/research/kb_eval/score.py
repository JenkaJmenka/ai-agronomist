"""Scorer of the KB keep-gate: M1-M4, M7 and the three lines of ADR-066 section 10.

Inputs: the episode file of ``episodes.py`` and a verdict file (JSON lines), one record per agent run::

    {"episode_id": str, "arm": "no_kb" | "kb", "run": 1 | 2,
     "verdict": "plausible_fault" | "likely_false_alarm" | "cannot_tell",
     "reason": str | null,
     "cited": [{"citation", "collection", "review_status", "licence_status"}],
     "input_tokens": int | null, "output_tokens": int | null}

The scorer refuses (exit 2, a message on stderr) a verdict file in which a test episode lacks run 1 of
either arm, an episode_id is not in the episode file, or a dev episode appears; also a malformed record
or a repeated (episode_id, arm, run).

    python -m tests.research.kb_eval.score --episodes FILE --verdicts FILE --out-json FILE --out-md FILE

M5 and M6 are a person's reading and are not computed here.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

ARMS = ("no_kb", "kb")
LABELS = ("true", "false", "unclear")
VERDICTS = ("plausible_fault", "likely_false_alarm", "cannot_tell")
LFA = "likely_false_alarm"
RUNS = (1, 2)
RECORD_KEYS = ("episode_id", "arm", "run", "verdict", "reason", "cited", "input_tokens", "output_tokens")
CITED_KEYS = ("citation", "collection", "review_status", "licence_status")
Z = 1.959964
NO_REASON = "(none)"

LINE_NAMES = ("no_true_alarm_lost", "more_false_alarms_recognised", "verdicts_are_stable")
MET, NOT_MET = "met", "not met"
LABELS_NOTE = "The labels are REAL-1's rules, not ground truth."
M5_M6_NOTE = "M5 and M6: not computed by this tool"
TITLE = "# KB keep-gate report (ADR-066 section 10)"


class Refused(Exception):
    """The inputs cannot be scored; the message says why."""


# ---------------------------------------------------------------------------- inputs


def load_episode_file(path: Path | str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict) or not isinstance(doc.get("episodes"), list):
        raise Refused(f"{path}: not an episode file (no list 'episodes')")
    return doc


def read_verdicts(path: Path | str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise Refused(f"{path}:{lineno}: not JSON ({exc.msg})") from exc
            if not isinstance(rec, dict):
                raise Refused(f"{path}:{lineno}: a record must be a JSON object")
            rec["_line"] = lineno
            records.append(rec)
    return records


def _is_int_or_none(v: Any) -> bool:
    return v is None or (isinstance(v, int) and not isinstance(v, bool))


def _record_problems(rec: Mapping[str, Any]) -> list[str]:
    where = f"line {rec.get('_line', '?')}"
    missing = [k for k in RECORD_KEYS if k not in rec]
    if missing:
        return [f"{where}: missing keys {missing}"]
    out = []
    if rec["arm"] not in ARMS:
        out.append(f"{where}: arm {rec['arm']!r} is not one of {ARMS}")
    if isinstance(rec["run"], bool) or rec["run"] not in RUNS:
        out.append(f"{where}: run {rec['run']!r} is not 1 or 2")
    if rec["verdict"] not in VERDICTS:
        out.append(f"{where}: verdict {rec['verdict']!r} is not one of {VERDICTS}")
    if rec["reason"] is not None and not isinstance(rec["reason"], str):
        out.append(f"{where}: reason must be a string or null")
    if not _is_int_or_none(rec["input_tokens"]) or not _is_int_or_none(rec["output_tokens"]):
        out.append(f"{where}: input_tokens and output_tokens must be integers or null")
    if not isinstance(rec["cited"], list):
        out.append(f"{where}: cited must be a list")
    else:
        for i, item in enumerate(rec["cited"]):
            if not isinstance(item, dict) or any(k not in item for k in CITED_KEYS):
                out.append(f"{where}: cited[{i}] must be an object with the keys {CITED_KEYS}")
    return out


def validate(episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]]) -> None:
    """Raise Refused when the verdict file cannot be scored against the episode file."""
    episodes = {e["episode_id"]: e for e in episode_doc["episodes"]}
    problems: list[str] = []
    seen: set[tuple[str, str, int]] = set()
    for rec in records:
        bad = _record_problems(rec)
        if bad:
            problems.extend(bad)
            continue
        eid = rec["episode_id"]
        where = f"line {rec.get('_line', '?')}"
        if eid not in episodes:
            problems.append(f"{where}: episode_id {eid!r} is not in the episode file")
            continue
        if episodes[eid]["split"] != "test":
            problems.append(f"{where}: episode {eid!r} is a {episodes[eid]['split']} episode; only test episodes are scored")
            continue
        key = (eid, rec["arm"], rec["run"])
        if key in seen:
            problems.append(f"{where}: repeated record for episode {eid!r}, arm {rec['arm']}, run {rec['run']}")
        seen.add(key)
    for eid, ep in episodes.items():
        if ep["split"] != "test":
            continue
        for arm in ARMS:
            if (eid, arm, 1) not in seen:
                problems.append(f"test episode {eid!r} lacks run 1 of arm {arm}")
    if problems:
        shown = problems[:20]
        more = f"\n... and {len(problems) - 20} more" if len(problems) > 20 else ""
        raise Refused("refused: " + f"{len(problems)} problem(s)\n" + "\n".join(shown) + more)


# ---------------------------------------------------------------------------- statistics


def wilson(k: int, n: int, z: float = Z) -> tuple[float, float]:
    """Wilson score interval of k successes out of n (n > 0)."""
    if n <= 0:
        raise ValueError("wilson needs n > 0")
    p = k / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def binomial_two_sided(b: int, c: int) -> float:
    """Exact two-sided sign test on b and c discordant pairs (p = 1/2)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(Fraction(math.comb(n, i), 2**n) for i in range(k + 1))
    return float(min(Fraction(1), 2 * tail))


# ---------------------------------------------------------------------------- scoring


def compute(episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The report as a dict. Call ``validate`` first; ``score`` does both."""
    test = {e["episode_id"]: e["label"] for e in episode_doc["episodes"] if e["split"] == "test"}
    v: dict[tuple[str, str, int], str] = {(r["episode_id"], r["arm"], r["run"]): r["verdict"] for r in records}

    def r1(eid: str, arm: str) -> str:
        return v[(eid, arm, 1)]

    # M1
    m1 = {arm: {label: dict.fromkeys(VERDICTS, 0) for label in LABELS} for arm in ARMS}
    for eid, label in test.items():
        for arm in ARMS:
            m1[arm][label][r1(eid, arm)] += 1

    # M2
    m2: dict[str, Any] = {}
    for label in LABELS:
        table = {a: dict.fromkeys(VERDICTS, 0) for a in VERDICTS}
        discordant = []
        for eid in sorted(e for e, lab in test.items() if lab == label):
            a, b = r1(eid, "no_kb"), r1(eid, "kb")
            table[a][b] += 1
            if a != b:
                discordant.append({"episode_id": eid, "no_kb": a, "kb": b})
        m2[label] = {"table_no_kb_rows_kb_columns": table, "discordant": discordant}

    # M3: every record of arm kb (runs 1 and 2)
    reasons: dict[str, int] = {}
    per_collection: dict[str, int] = {}
    cited_total = not_reviewed = licence_not_checked = 0
    for rec in records:
        if rec["arm"] != "kb":
            continue
        reason = rec["reason"] if rec["reason"] is not None else NO_REASON
        reasons[reason] = reasons.get(reason, 0) + 1
        for item in rec["cited"]:
            cited_total += 1
            coll = str(item["collection"])
            per_collection[coll] = per_collection.get(coll, 0) + 1
            if item["review_status"] != "reviewed":
                not_reviewed += 1
            if item["licence_status"] != "checked":
                licence_not_checked += 1
    m3 = {
        "scope": "arm kb, every record of the verdict file (runs 1 and 2)",
        "reasons": dict(sorted(reasons.items())),
        "cited_per_collection": dict(sorted(per_collection.items())),
        "cited_total": cited_total,
        "cited_not_reviewed": not_reviewed,
        "cited_licence_not_checked": licence_not_checked,
    }

    # M4
    m4 = {}
    for arm in ARMS:
        compared = equal = 0
        for eid in test:
            if (eid, arm, 2) in v:
                compared += 1
                equal += v[(eid, arm, 1)] == v[(eid, arm, 2)]
        m4[arm] = {"equal": equal, "compared": compared}

    # M7
    m7 = {}
    for arm in ARMS:
        recs = [r for r in records if r["arm"] == arm]
        m7[arm] = {
            "calls": len(recs),
            "input_tokens": sum(r["input_tokens"] for r in recs if r["input_tokens"] is not None),
            "output_tokens": sum(r["output_tokens"] for r in recs if r["output_tokens"] is not None),
            "input_tokens_missing": sum(1 for r in recs if r["input_tokens"] is None),
            "output_tokens_missing": sum(1 for r in recs if r["output_tokens"] is None),
        }

    lines = {
        "no_true_alarm_lost": _line1(test, r1),
        "more_false_alarms_recognised": _line2(test, r1),
        "verdicts_are_stable": _line3(m4),
    }
    keep = all(line["state"] == MET for line in lines.values())
    return {
        "title": TITLE.lstrip("# "),
        "labels_note": LABELS_NOTE,
        "source": episode_doc.get("source"),
        "seed": episode_doc.get("seed"),
        "test_episodes": {label: sum(1 for lab in test.values() if lab == label) for label in LABELS},
        "keep": keep,
        "lines": lines,
        "m1": m1,
        "m2": m2,
        "m3": m3,
        "m4": m4,
        "m5_m6": M5_M6_NOTE,
        "m7": m7,
    }


def _line1(test: Mapping[str, str], r1) -> dict[str, Any]:
    true_ids = sorted(e for e, lab in test.items() if lab == "true")
    lost = [e for e in true_ids if r1(e, "kb") == LFA and r1(e, "no_kb") != LFA]
    return {
        "state": MET if not lost else NOT_MET,
        "reason": None if not lost else "kb_dismissed_a_true_episode_no_kb_did_not",
        "figures": {"true_test_episodes": len(true_ids), "lost": lost},
    }


def _line2(test: Mapping[str, str], r1) -> dict[str, Any]:
    false_ids = sorted(e for e, lab in test.items() if lab == "false")
    n = len(false_ids)
    k_kb = sum(1 for e in false_ids if r1(e, "kb") == LFA)
    k_no = sum(1 for e in false_ids if r1(e, "no_kb") == LFA)
    b = sum(1 for e in false_ids if r1(e, "kb") == LFA and r1(e, "no_kb") != LFA)
    c = sum(1 for e in false_ids if r1(e, "no_kb") == LFA and r1(e, "kb") != LFA)
    figures: dict[str, Any] = {
        "false_test_episodes": n,
        "z": Z,
        "kb": {"likely_false_alarm": k_kb, "n": n, "wilson_lower": None, "wilson_upper": None},
        "no_kb": {"likely_false_alarm": k_no, "n": n, "wilson_lower": None, "wilson_upper": None},
        "paired_test_not_read_by_the_line": {
            "kb_only": b,
            "no_kb_only": c,
            "exact_binomial_two_sided_p": binomial_two_sided(b, c),
        },
    }
    if n == 0:
        return {"state": NOT_MET, "reason": "no_episodes", "figures": figures}
    for arm, k in (("kb", k_kb), ("no_kb", k_no)):
        lo, hi = wilson(k, n)
        figures[arm]["wilson_lower"], figures[arm]["wilson_upper"] = lo, hi
    met = figures["kb"]["wilson_lower"] > figures["no_kb"]["wilson_upper"]
    return {
        "state": MET if met else NOT_MET,
        "reason": None if met else "kb_lower_bound_not_above_no_kb_upper_bound",
        "figures": figures,
    }


def _line3(m4: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    figures = {arm: dict(m4[arm]) for arm in ARMS}
    if any(m4[arm]["compared"] == 0 for arm in ARMS):
        return {"state": NOT_MET, "reason": "no_repeat_runs", "figures": figures}
    kb = Fraction(m4["kb"]["equal"], m4["kb"]["compared"])
    no = Fraction(m4["no_kb"]["equal"], m4["no_kb"]["compared"])
    met = kb >= no
    return {
        "state": MET if met else NOT_MET,
        "reason": None if met else "kb_agrees_with_itself_less_often",
        "figures": figures,
    }


def score(episode_doc: Mapping[str, Any], records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    validate(episode_doc, records)
    return compute(episode_doc, records)


def score_files(episodes: Path | str, verdicts: Path | str) -> dict[str, Any]:
    report = score(load_episode_file(episodes), read_verdicts(verdicts))
    report["inputs"] = {"episodes": str(episodes), "verdicts": str(verdicts)}
    return report


# ---------------------------------------------------------------------------- Markdown


def _f(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def line_md(name: str, line: Mapping[str, Any]) -> str:
    """One line of the report: ``- `name`: met|not met — figures``. ``check_report`` parses it."""
    fig = line["figures"]
    if name == "no_true_alarm_lost":
        detail = f"{len(fig['lost'])} of {fig['true_test_episodes']} label-true test episodes newly dismissed by kb"
        if fig["lost"]:
            detail += f" ({', '.join(fig['lost'])})"
    elif name == "more_false_alarms_recognised":
        kb, no, pt = fig["kb"], fig["no_kb"], fig["paired_test_not_read_by_the_line"]
        detail = (
            f"kb {kb['likely_false_alarm']}/{kb['n']} likely_false_alarm, Wilson 95 % "
            f"[{_f(kb['wilson_lower'])}, {_f(kb['wilson_upper'])}]; "
            f"no_kb {no['likely_false_alarm']}/{no['n']}, "
            f"[{_f(no['wilson_lower'])}, {_f(no['wilson_upper'])}]; z = {fig['z']}. "
            f"Beside it, not read: exact binomial two-sided on discordant pairs "
            f"(kb only {pt['kb_only']}, no_kb only {pt['no_kb_only']}) p = {pt['exact_binomial_two_sided_p']:.6g}"
        )
    else:
        detail = (
            f"kb {fig['kb']['equal']}/{fig['kb']['compared']} repeat runs equal, "
            f"no_kb {fig['no_kb']['equal']}/{fig['no_kb']['compared']}"
        )
    reason = f" (reason: {line['reason']})" if line["state"] == NOT_MET and line.get("reason") else ""
    return f"- `{name}`: {line['state']}{reason} — {detail}"


def render_markdown(report: Mapping[str, Any]) -> str:
    m3 = report["m3"]
    out = [
        TITLE,
        LABELS_NOTE,
        f"Cited chunks not reviewed: {m3['cited_not_reviewed']}.",
        f"Cited chunks with licence_status not checked: {m3['cited_licence_not_checked']}.",
        "",
    ]
    src = report.get("source") or {}
    out += [
        f"Source: `{src.get('path')}`, commit `{src.get('commit')}`, tenant sha256 `{src.get('tenant_sha256')}`; "
        f"seed {report.get('seed')}.",
        "Test episodes: " + ", ".join(f"{k} {n}" for k, n in report["test_episodes"].items()) + ".",
        "",
        "## Keep-gate",
        "",
        f"keep: {'true' if report['keep'] else 'false'}",
        "",
    ]
    out += [line_md(name, report["lines"][name]) for name in LINE_NAMES]

    out += ["", "## M1: run-1 verdicts per arm and label (test part)", ""]
    out += ["| arm | label | " + " | ".join(VERDICTS) + " |", "|---|---|" + "---|" * len(VERDICTS)]
    for arm in ARMS:
        for label in LABELS:
            row = report["m1"][arm][label]
            out.append(f"| {arm} | {label} | " + " | ".join(str(row[x]) for x in VERDICTS) + " |")

    out += ["", "## M2: paired run-1 verdicts (rows no_kb, columns kb)", ""]
    for label in LABELS:
        m2 = report["m2"][label]
        table = m2["table_no_kb_rows_kb_columns"]
        out += [f"### label {label}", "", "| no_kb \\ kb | " + " | ".join(VERDICTS) + " |", "|---|" + "---|" * len(VERDICTS)]
        for a in VERDICTS:
            out.append(f"| {a} | " + " | ".join(str(table[a][b]) for b in VERDICTS) + " |")
        out += ["", f"Discordant pairs: {len(m2['discordant'])}"]
        out += [f"- {d['episode_id']}: no_kb {d['no_kb']}, kb {d['kb']}" for d in m2["discordant"]]
        out.append("")

    out += [f"## M3: arm kb ({m3['scope']})", ""]
    out.append("Records per reason: " + (", ".join(f"{k} {n}" for k, n in m3["reasons"].items()) or "none"))
    out.append(
        "Cited chunks per collection: "
        + (", ".join(f"{k} {n}" for k, n in m3["cited_per_collection"].items()) or "none")
        + f" (total {m3['cited_total']})"
    )
    out.append(f"Cited chunks not reviewed: {m3['cited_not_reviewed']}")
    out.append(f"Cited chunks with licence_status not checked: {m3['cited_licence_not_checked']}")

    out += ["", "## M4: agreement between run 1 and run 2", ""]
    for arm in ARMS:
        out.append(f"- {arm}: {report['m4'][arm]['equal']} equal of {report['m4'][arm]['compared']} compared")

    out += ["", "## M5, M6", "", M5_M6_NOTE, "", "## M7: calls and tokens per arm", ""]
    for arm in ARMS:
        t = report["m7"][arm]
        out.append(
            f"- {arm}: {t['calls']} calls, input tokens {t['input_tokens']}, output tokens {t['output_tokens']} "
            f"(missing: input {t['input_tokens_missing']}, output {t['output_tokens_missing']})"
        )
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------- command


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes", required=True, type=Path)
    ap.add_argument("--verdicts", required=True, type=Path)
    ap.add_argument("--out-json", required=True, type=Path)
    ap.add_argument("--out-md", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        report = score_files(args.episodes, args.verdicts)
    except Refused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for p in (args.out_json, args.out_md):
        p.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(report), encoding="utf-8")
    states = ", ".join(f"{n}: {report['lines'][n]['state']}" for n in LINE_NAMES)
    print(f"keep: {str(report['keep']).lower()} ({states})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
