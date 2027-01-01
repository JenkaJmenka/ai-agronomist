"""Compare the span blocks of two product pair reports: one verdict word (ADR-101 section 11.12.10, M16).

Run::

    scripts/agents/venv-python.sh -m tests.research.product.pair_span_compare \\
        --before <report.json> --after <report.json> --out <comparison.json>

``before`` and ``after`` are two reports of ``run_product_pairs`` (with the key
``span_match``) that ran the same harness on two product files. The verdict is
the first word that applies, over every family, variant, detector id (not
``total``) and the splits calibration and test:

``not_comparable``
    a report has no ``span_match`` or reports ``consistent`` false; tenant file,
    tenant rows, seed, detector ids, the set of variants or any event list
    (week, slot, split, cycle flag) differ; a check's calibrated window or ``k``
    differ; or both reports ran the same product file.
``covered_lost``
    a fault that ``point`` finds before is in no changed row after (D69).
``absorbed_other``
    a fault lost by ``point`` whose covering row after is not worded
    ``earlier_injected``.
``absorbed_injected_only``
    every fault lost by ``point`` lies in a row that began at another injected
    fault.
``no_loss``
    no fault is lost by ``point``.

A measure, not a gate: the command exits 0 whatever the word; it exits 3 and
prints a line starting ``blocked:`` when a report cannot be read or ``--out``
lies inside the repository. The output holds counts, words, weeks and slots
only (``stuck_probe.check_counts_only``). Nothing under ``src/`` is imported.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import stuck_probe

REPO_ROOT = Path(__file__).resolve().parents[3]
EXIT_BLOCKED = 3
SPLITS: tuple[str, ...] = ("calibration", "test")
PAIR_CHECKS_PATH = "src/models/site_detection/pair_checks.py"
EARLIER_INJECTED = "earlier_injected"
VERDICTS: tuple[str, ...] = (
    "not_comparable", "covered_lost", "absorbed_other", "absorbed_injected_only", "no_loss",
)


def _event_key(entry: Mapping[str, Any]) -> tuple:
    return (entry["week"], entry["slot"], entry["split"], entry["one_cycle_after_previous"])


def _variant_events(report: Mapping[str, Any]) -> dict[tuple[str, str], list[dict]]:
    out: dict[tuple[str, str], list[dict]] = {}
    for family, variants in report["span_match"]["variants"].items():
        for variant, block in variants.items():
            out[(family, variant)] = list(block["events"])
    return out


def not_comparable_reasons(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """The names of the fields that make the two reports not comparable (empty: comparable)."""
    if "span_match" not in before or "span_match" not in after:
        return ["span_match"]
    reasons: list[str] = []
    if before["span_match"].get("consistent") is not True or after["span_match"].get("consistent") is not True:
        reasons.append("consistent")
    meta_b, meta_a = before.get("meta") or {}, after.get("meta") or {}
    for key in ("tenant_sha256", "tenant_rows"):
        if meta_b.get(key) != meta_a.get(key):
            reasons.append(key)
    for key in ("seed", "detector_ids"):
        if before.get(key) != after.get(key):
            reasons.append(key)
    events_b, events_a = _variant_events(before), _variant_events(after)
    if set(events_b) != set(events_a):
        reasons.append("variants")
    if any([_event_key(e) for e in events_b[k]] != [_event_key(e) for e in events_a[k]]
           for k in set(events_b) & set(events_a)):
        reasons.append("events")
    checks_b, checks_a = before.get("checks") or {}, after.get("checks") or {}
    for key in ("window_minutes", "k"):
        if any((checks_b.get(did) or {}).get(key) != (checks_a.get(did) or {}).get(key)
               for did in sorted(set(checks_b) | set(checks_a))):
            reasons.append(key)
    if before["span_match"].get("product_sha256") == after["span_match"].get("product_sha256"):
        reasons.append("product_sha256")
    return reasons


def _empty_counts() -> dict[str, Any]:
    return {"events": 0, "point_before": 0, "point_after": 0, "span_before": 0, "span_after": 0,
            "lost": 0, "gained": 0, "covered_lost": 0, "lost_rows": {}, "lost_leads": {},
            "lost_one_cycle_after_previous": 0, "lost_events": []}


def _add_event(counts: dict[str, Any], entry_b: Mapping[str, Any], mb: Mapping[str, Any],
               ma: Mapping[str, Any]) -> None:
    counts["events"] += 1
    counts["point_before"] += int(bool(mb["point"]))
    counts["point_after"] += int(bool(ma["point"]))
    counts["span_before"] += int(bool(mb["span"]))
    counts["span_after"] += int(bool(ma["span"]))
    counts["gained"] += int(not mb["point"] and bool(ma["point"]))
    counts["covered_lost"] += int(bool(mb["point"]) and not ma["span"])
    if mb["point"] and not ma["point"]:
        counts["lost"] += 1
        counts["lost_rows"][ma["row"]] = counts["lost_rows"].get(ma["row"], 0) + 1
        if ma["lead"] is not None:
            counts["lost_leads"][ma["lead"]] = counts["lost_leads"].get(ma["lead"], 0) + 1
        counts["lost_one_cycle_after_previous"] += int(bool(entry_b["one_cycle_after_previous"]))
        counts["lost_events"].append({"week": entry_b["week"], "slot": entry_b["slot"]})


def _merge(into: dict[str, Any], counts: Mapping[str, Any]) -> None:
    for key, value in counts.items():
        if isinstance(value, dict):
            for word, n in value.items():
                into[key][word] = into[key].get(word, 0) + n
        elif isinstance(value, list):
            into[key].extend(value)
        else:
            into[key] += value


def compare(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """The comparison of two pair reports: one verdict word and the counts behind it."""
    reasons = not_comparable_reasons(before, after)
    ids = [did for did in (before.get("detector_ids") or []) if did != "total"]
    variants: dict[str, dict] = {}
    totals = {split: {did: _empty_counts() for did in ids} for split in SPLITS}
    if "span_match" in before and "span_match" in after:
        events_b, events_a = _variant_events(before), _variant_events(after)
        for (family, variant), list_b in events_b.items():
            list_a = events_a.get((family, variant))
            if list_a is None or [_event_key(e) for e in list_b] != [_event_key(e) for e in list_a]:
                continue
            block = {split: {did: _empty_counts() for did in ids} for split in SPLITS}
            for entry_b, entry_a in zip(list_b, list_a):
                if entry_b["split"] not in block:
                    continue
                for did in ids:
                    mb, ma = entry_b["by_detector"].get(did), entry_a["by_detector"].get(did)
                    if mb is None or ma is None:
                        continue
                    _add_event(block[entry_b["split"]][did], entry_b, mb, ma)
            for split in SPLITS:
                for did in ids:
                    _merge(totals[split][did], block[split][did])
            variants.setdefault(family, {})[variant] = block

    every = [c for fam in variants.values() for block in fam.values() for split in SPLITS
             for c in block[split].values()]
    lost_words = [w for c in every for w, n in c["lost_rows"].items() if n]
    if reasons:
        verdict = "not_comparable"
    elif any(c["covered_lost"] for c in every):
        verdict = "covered_lost"
    elif any(w != EARLIER_INJECTED for w in lost_words):
        verdict = "absorbed_other"
    elif lost_words:
        verdict = "absorbed_injected_only"
    else:
        verdict = "no_loss"

    def sha(report: Mapping[str, Any]) -> str | None:
        return ((report.get("span_match") or {}).get("product_sha256") or {}).get(PAIR_CHECKS_PATH)

    out = {
        "verdict": verdict,
        "reasons": reasons,
        "before_commit": (before.get("meta") or {}).get("commit"),
        "after_commit": (after.get("meta") or {}).get("commit"),
        "product_sha256_before": sha(before),
        "product_sha256_after": sha(after),
        "variants": variants,
        "totals": totals,
    }
    stuck_probe.check_counts_only(out)
    return out


def lost_lines(result: Mapping[str, Any]) -> list[str]:
    """One line per family, variant, split and detector id that has a lost event."""
    lines: list[str] = []
    for family, fam in result["variants"].items():
        for variant, block in fam.items():
            for split in SPLITS:
                for did, c in block[split].items():
                    if not c["lost"]:
                        continue
                    rows = ",".join(f"{w}:{n}" for w, n in sorted(c["lost_rows"].items()))
                    leads = ",".join(f"{w}:{n}" for w, n in sorted(c["lost_leads"].items()))
                    lines.append(f"{family} {variant} {split} {did}: lost={c['lost']} of {c['events']} "
                                 f"covered_lost={c['covered_lost']} rows={rows} leads={leads or '-'} "
                                 f"one_cycle_after_previous={c['lost_one_cycle_after_previous']}")
    return lines


def _read(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _inside_repository(path: Path) -> bool:
    resolved = path.resolve()
    return resolved == REPO_ROOT or REPO_ROOT in resolved.parents


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if _inside_repository(args.out):
        print(f"blocked: --out {args.out} lies inside the repository {REPO_ROOT}")
        return EXIT_BLOCKED
    reports = {}
    for name in ("before", "after"):
        path = getattr(args, name)
        reports[name] = _read(path)
        if reports[name] is None:
            print(f"blocked: --{name} {path} is missing or not a readable JSON report")
            return EXIT_BLOCKED
    result = compare(reports["before"], reports["after"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"pair span compare: verdict={result['verdict']}")
    for line in lost_lines(result):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
