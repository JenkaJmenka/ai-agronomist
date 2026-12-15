"""Reading of the KB keep-gate: keep, hold or retire, by the rule fixed in ADR-072 section 5.

Inputs: the scorer's JSON report (``score.py``), the verdict file it was computed from, and the M5 count
(claims marked supported of the claims read, by a named reader). The thresholds were typed in ADR-072
section 5 before any run; this tool applies them so that the reading is a computation, not a judgement.
It calls no service and reads no tenant data.

    python -m tests.research.kb_eval.gate --report FILE --episodes FILE --verdicts FILE \
        --out-json FILE --out-md FILE [--m5-supported K --m5-read N --m5-reader NAME]

The report is first recomputed from the episodes and verdicts; a report that differs, or inputs the
scorer refuses, exit 2 and nothing is written. Every decision exits 0 and prints ``decision: <word>``
on stderr. The word is a reading; Eugene decides.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

from tests.research.kb_eval import score
from tests.research.kb_eval.check_report import differences

# ---------------------------------------------------------------------------- the rule (ADR-072 section 5)

M5_KEEP_MIN = Fraction(4, 5)
M5_RETIRE_BELOW = Fraction(3, 5)
TRUE_LFA_MAX = Fraction(1)
TRUE_LOST_RETIRE = Fraction(2)
FORM_LOST_MAX = Fraction(1, 5)
FORM_REASONS = ("schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref")

MET, NOT_MET, NOT_READ = "met", "not met", "not read"
KEEP, HOLD, RETIRE = "keep", "hold", "retire"
REASON_FORM = "answers_lost_to_form"

R1, R2, R3 = "no_gain_on_false", "true_alarms_lost", "claims_unsupported"
K1, K2, K3 = score.LINE_NAMES  # no_true_alarm_lost, more_false_alarms_recognised, verdicts_are_stable
K4, K5, K6 = "true_alarms_kept", "claims_supported", "answers_not_lost_to_form"
RETIRE_CONDITIONS = (("R1", R1), ("R2", R2), ("R3", R3))
KEEP_CONDITIONS = (("K1", K1), ("K2", K2), ("K3", K3), ("K4", K4), ("K5", K5), ("K6", K6))

TITLE = "# KB keep-gate reading (ADR-072 section 5)"
SENTENCE = "This is a reading by a fixed rule. Eugene decides."


def _frac(x: Fraction | None) -> str | None:
    return None if x is None else f"{x.numerator}/{x.denominator}"


def _state(holds: bool) -> str:
    return MET if holds else NOT_MET


def constants() -> dict[str, Any]:
    return {
        "M5_KEEP_MIN": _frac(M5_KEEP_MIN),
        "M5_RETIRE_BELOW": _frac(M5_RETIRE_BELOW),
        "TRUE_LFA_MAX": _frac(TRUE_LFA_MAX),
        "TRUE_LOST_RETIRE": _frac(TRUE_LOST_RETIRE),
        "FORM_LOST_MAX": _frac(FORM_LOST_MAX),
        "FORM_REASONS": list(FORM_REASONS),
    }


def _check_m5(m5: Sequence[int] | None) -> tuple[int, int] | None:
    if m5 is None:
        return None
    supported, read = m5
    for v in (supported, read):
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"m5 must be two integers, got {m5!r}")
    if not 0 <= supported <= read:
        raise ValueError(f"m5 needs 0 <= supported <= read, got {supported} of {read}")
    return supported, read


# ---------------------------------------------------------------------------- the reading


def decide(
    report: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    m5: Sequence[int] | None,
    reader: str | None = None,
) -> dict[str, Any]:
    """Apply ADR-072 section 5 to a scorer report, its verdict records and the M5 count. Pure."""
    m5 = _check_m5(m5)
    lines = report["lines"]
    line_false = lines["more_false_alarms_recognised"]["figures"]
    line_true = lines["no_true_alarm_lost"]["figures"]
    m5_fraction = Fraction(m5[0], m5[1]) if m5 is not None and m5[1] > 0 else None
    m5_figures = {
        "supported": None if m5 is None else m5[0],
        "read": None if m5 is None else m5[1],
        "fraction": _frac(m5_fraction),
    }

    cond: dict[str, dict[str, Any]] = {}

    # R1: kb recognises no more label-false episodes than no_kb.
    kb_lfa, no_lfa = line_false["kb"]["likely_false_alarm"], line_false["no_kb"]["likely_false_alarm"]
    cond[R1] = {
        "id": "R1",
        "state": _state(kb_lfa <= no_lfa),
        "figures": {
            "false_test_episodes": line_false["false_test_episodes"],
            "kb_likely_false_alarm": kb_lfa,
            "no_kb_likely_false_alarm": no_lfa,
        },
    }
    # R2: kb newly dismisses TRUE_LOST_RETIRE or more label-true episodes.
    lost = list(line_true["lost"])
    cond[R2] = {
        "id": "R2",
        "state": _state(len(lost) >= TRUE_LOST_RETIRE),
        "figures": {"lost": lost, "count": len(lost), "threshold": _frac(TRUE_LOST_RETIRE)},
    }
    # R3: M5 read and below M5_RETIRE_BELOW.
    cond[R3] = {
        "id": "R3",
        "state": NOT_READ if m5_fraction is None else _state(m5_fraction < M5_RETIRE_BELOW),
        "figures": {**m5_figures, "below": _frac(M5_RETIRE_BELOW)},
    }
    # K1-K3: the scorer's three lines.
    for kid, name in KEEP_CONDITIONS[:3]:
        line = lines[name]
        cond[name] = {"id": kid, "state": _state(line["state"] == score.MET), "figures": line["figures"]}
    # K4: absolute count of label-true episodes kb dismissed.
    kb_true_lfa = report["m1"]["kb"]["true"][score.LFA]
    cond[K4] = {
        "id": "K4",
        "state": _state(kb_true_lfa <= TRUE_LFA_MAX),
        "figures": {"kb_true_likely_false_alarm": kb_true_lfa, "max": _frac(TRUE_LFA_MAX)},
    }
    # K5: M5 read and at least M5_KEEP_MIN.
    cond[K5] = {
        "id": "K5",
        "state": NOT_READ if m5_fraction is None else _state(m5_fraction >= M5_KEEP_MIN),
        "figures": {**m5_figures, "min": _frac(M5_KEEP_MIN)},
    }
    # K6: share of kb records lost to form.
    reasons = report["m3"]["reasons"]
    per_reason = {r: reasons.get(r, 0) for r in FORM_REASONS}
    form = sum(per_reason.values())
    calls = report["m7"]["kb"]["calls"]
    form_fraction = Fraction(form, calls) if calls > 0 else None
    cond[K6] = {
        "id": "K6",
        "state": NOT_MET if form_fraction is None else _state(form_fraction <= FORM_LOST_MAX),
        "figures": {
            "form_records": form,
            "per_reason": per_reason,
            "kb_calls": calls,
            "fraction": _frac(form_fraction),
            "max": _frac(FORM_LOST_MAX),
        },
    }

    def holds(name: str) -> bool:
        return cond[name]["state"] == MET

    retire_named = [name for _, name in RETIRE_CONDITIONS if holds(name)]
    keep_failed = [name for _, name in KEEP_CONDITIONS if not holds(name)]

    # Order of the reading, first match wins.
    reason = None
    if holds(R2) or holds(R3):
        decision, named = RETIRE, retire_named
    elif not holds(K6):
        decision, named, reason = HOLD, keep_failed, REASON_FORM
    elif holds(R1):
        decision, named = RETIRE, retire_named
    elif not keep_failed:
        decision, named = KEEP, []
    else:
        decision, named = HOLD, keep_failed

    reasons_per_arm: dict[str, dict[str, int]] = {arm: {} for arm in score.ARMS}
    cited_per_citation: dict[str, int] = {}
    for rec in records:
        r = rec["reason"] if rec["reason"] is not None else score.NO_REASON
        per_arm = reasons_per_arm[rec["arm"]]
        per_arm[r] = per_arm.get(r, 0) + 1
        if rec["arm"] == "kb":
            for item in rec["cited"]:
                c = str(item["citation"])
                cited_per_citation[c] = cited_per_citation.get(c, 0) + 1

    return {
        "decision": decision,
        "reason": reason,
        "named": named,
        "conditions": cond,
        "unclear": {arm: dict(report["m1"][arm]["unclear"]) for arm in score.ARMS},
        "reasons_per_arm": {arm: dict(sorted(v.items())) for arm, v in reasons_per_arm.items()},
        "cited_per_citation": dict(sorted(cited_per_citation.items(), key=lambda kv: (-kv[1], kv[0]))),
        "m5": {"supported": m5_figures["supported"], "read": m5_figures["read"], "reader": reader},
        "constants": constants(),
        "labels_note": score.LABELS_NOTE,
    }


# ---------------------------------------------------------------------------- Markdown


def _cond_detail(name: str, c: Mapping[str, Any]) -> str:
    f = c["figures"]
    if name == R1:
        return (
            f"kb {f['kb_likely_false_alarm']}, no_kb {f['no_kb_likely_false_alarm']} likely_false_alarm "
            f"of {f['false_test_episodes']} label-false test episodes"
        )
    if name == R2:
        lost = f" ({', '.join(f['lost'])})" if f["lost"] else ""
        return f"{f['count']} label-true episodes newly dismissed by kb{lost}; retire at {f['threshold']}"
    if name in (R3, K5):
        bound = f"below {f['below']}" if name == R3 else f"at least {f['min']}"
        if f["fraction"] is None:
            return f"M5 not read; {bound}"
        return f"{f['supported']} of {f['read']} claims supported ({f['fraction']}); {bound}"
    if name in (K1, K2, K3):
        return score.line_md(name, {"state": score.MET, "figures": f}).split(" — ", 1)[1]
    if name == K4:
        return f"kb likely_false_alarm on {f['kb_true_likely_false_alarm']} label-true test episodes; at most {f['max']}"
    per = ", ".join(f"{k} {n}" for k, n in f["per_reason"].items())
    share = "n/a (no kb calls)" if f["fraction"] is None else f["fraction"]
    return f"{f['form_records']} of {f['kb_calls']} kb records lost to form ({per}); share {share}; at most {f['max']}"


def render_markdown(result: Mapping[str, Any]) -> str:
    m5 = result["m5"]
    if m5["read"]:
        m5_line = f"M5 read by {m5['reader']}: {m5['supported']} of {m5['read']} claims supported."
    else:
        m5_line = "M5 was not read."
    out = [
        TITLE,
        "",
        f"decision: {result['decision']}",
        "",
        SENTENCE,
        "",
        result["labels_note"],
        "",
        m5_line,
        f"Reason: {result['reason'] or 'none'}.",
        "Named conditions: " + (", ".join(f"`{n}`" for n in result["named"]) or "none") + ".",
        "",
        "## Conditions",
        "",
    ]
    for name, c in result["conditions"].items():
        out.append(f"- {c['id']} `{name}`: {c['state']} — {_cond_detail(name, c)}")
    out += ["", "## Label unclear (run 1, read by no condition)", ""]
    for arm, counts in result["unclear"].items():
        out.append(f"- {arm}: " + ", ".join(f"{v} {n}" for v, n in counts.items()))
    out += ["", "## Records per reason and arm (runs 1 and 2)", ""]
    for arm, counts in result["reasons_per_arm"].items():
        out.append(f"- {arm}: " + (", ".join(f"{r} {n}" for r, n in counts.items()) or "none"))
    out += ["", "## Citations of arm kb by count", ""]
    out += [f"- {c}: {n}" for c, n in result["cited_per_citation"].items()] or ["none"]
    c = result["constants"]
    out += ["", "## Constants", ""] + [f"- {k}: {v}" for k, v in c.items()]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------- command

_READ_KEYS = ("m1", "m3", "m7")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=Path)
    ap.add_argument("--episodes", required=True, type=Path)
    ap.add_argument("--verdicts", required=True, type=Path)
    ap.add_argument("--out-json", required=True, type=Path)
    ap.add_argument("--out-md", required=True, type=Path)
    ap.add_argument("--m5-supported", type=int)
    ap.add_argument("--m5-read", type=int)
    ap.add_argument("--m5-reader")
    args = ap.parse_args(argv)

    m5: tuple[int, int] | None = None
    if (args.m5_supported is None) != (args.m5_read is None):
        print("--m5-supported and --m5-read are given together or not at all", file=sys.stderr)
        return 2
    if args.m5_supported is not None:
        if not 0 <= args.m5_supported <= args.m5_read:
            print(f"M5 needs 0 <= supported <= read, got {args.m5_supported} of {args.m5_read}", file=sys.stderr)
            return 2
        if not args.m5_reader:
            print("--m5-reader is required with an M5 count", file=sys.stderr)
            return 2
        m5 = (args.m5_supported, args.m5_read)

    try:
        recomputed = score.score_files(args.episodes, args.verdicts)
        text = args.report.read_text(encoding="utf-8")
        diffs = differences(text, recomputed)
        given = json.loads(text)
        if not isinstance(given, dict):
            raise ValueError("the report is not a JSON object")
        diffs += [f"{k}: report differs from recomputed" for k in _READ_KEYS if given.get(k) != recomputed[k]]
        records = score.read_verdicts(args.verdicts)
    except score.Refused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"cannot read the report: {exc}", file=sys.stderr)
        return 2
    if diffs:
        print("the report differs from the recomputed report; nothing written:", file=sys.stderr)
        for d in diffs:
            print(f"  {d}", file=sys.stderr)
        return 2

    result = decide(recomputed, records, m5, args.m5_reader if m5 is not None else None)
    result["inputs"] = {"report": str(args.report), "episodes": str(args.episodes), "verdicts": str(args.verdicts)}
    for p in (args.out_json, args.out_md):
        p.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(result), encoding="utf-8")
    print(f"decision: {result['decision']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
