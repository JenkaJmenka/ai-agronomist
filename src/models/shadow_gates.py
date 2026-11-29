"""Activation gates for a shadow cold-start model (B5 rollout, step 3).

Pure functions over the JSON report ``scripts/shadow_compare_cold_start.py``
writes. The gates were set by the coordinator on 2026-11-29 and compare the
shadow model with the active one in the ``legacy`` mode, i.e. the scoring
production would actually do right after activation (the
``LEGACY_IGNORE_CHECKPOINT_RANGES`` flags are not part of activation):

(a) clean-week false flags: shadow <= active, on EVERY clean week, for both
    the upload maths (LSTM rows above the file threshold) and the live maths
    (windows flagged at ``LIVE_ANOMALY_THRESHOLD``);
(b) injected-fault recall: shadow >= active for EVERY fault type, upload and
    live, summed over the clean weeks;
(c) accuracy-gate composite: shadow >= active.

No I/O, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

GATE_MODE: str = "legacy"
FAULT_KINDS: tuple[str, ...] = ("spike", "noise", "level_shift")
ACCURACY_KEY_ACTIVE: str = "active__api_legacy"
ACCURACY_KEY_SHADOW: str = "shadow__api_legacy"


@dataclass(frozen=True)
class GateRow:
    """One gate comparison.

    Attributes:
        gate: ``a``, ``b`` or ``c``.
        item: What is compared (week/path, fault/path, composite).
        active: The active model's value.
        shadow: The shadow model's value.
        rule: ``shadow <= active`` or ``shadow >= active``.
        passed: Whether the rule holds.
    """

    gate: str
    item: str
    active: Optional[float]
    shadow: Optional[float]
    rule: str
    passed: bool


def _le(a: Optional[float], s: Optional[float]) -> bool:
    return a is not None and s is not None and s <= a


def _ge(a: Optional[float], s: Optional[float]) -> bool:
    return a is not None and s is not None and s >= a


def evaluate_gates(
    report: Mapping[str, Any], accuracy: Optional[Mapping[str, Any]] = None
) -> List[GateRow]:
    """Evaluate gates (a)-(c).

    Args:
        report: The comparison report.
        accuracy: The ``accuracy`` section to use when the report has none
            (the accuracy composite needs ``tests/``, which the image lacks).

    Returns:
        One row per comparison. A missing value fails its row.
    """
    rows: List[GateRow] = []
    results = report.get("results", {})
    active = results.get("active", {}).get(GATE_MODE, {})
    shadow = results.get("shadow", {}).get(GATE_MODE, {})
    weeks = list(report.get("weeks", []))
    if not weeks:
        rows.append(GateRow("a", "no clean weeks in report", None, None, "shadow <= active", False))
    for week in weeks:
        a_w, s_w = active.get(week, {}), shadow.get(week, {})
        for path, field in (("upload", "lstm_rows_above_threshold"), ("live", "false_flags")):
            av = a_w.get(path, {}).get(field)
            sv = s_w.get(path, {}).get(field)
            rows.append(GateRow("a", f"{week} {path} false flags", av, sv, "shadow <= active", _le(av, sv)))
    for kind in FAULT_KINDS:
        for path in ("upload", "live"):
            totals: Dict[str, Optional[float]] = {}
            for name, block in (("active", active), ("shadow", shadow)):
                try:
                    flagged = sum(block[w]["faults"][kind][f"{path}_flagged"] for w in weeks)
                    total = sum(block[w]["faults"][kind]["n"] for w in weeks)
                    totals[name] = flagged / total if total else None
                except (KeyError, TypeError):
                    totals[name] = None
            rows.append(GateRow("b", f"{kind} {path} recall", totals["active"], totals["shadow"],
                                "shadow >= active", _ge(totals["active"], totals["shadow"])))
    acc = report.get("accuracy") or accuracy or {}
    av = acc.get(ACCURACY_KEY_ACTIVE, {}).get("composite")
    sv = acc.get(ACCURACY_KEY_SHADOW, {}).get("composite")
    rows.append(GateRow("c", "accuracy composite", av, sv, "shadow >= active", _ge(av, sv)))
    return rows


def gates_pass(rows: List[GateRow]) -> bool:
    """True when every row passed and there is at least one row per gate."""
    return bool(rows) and all(r.passed for r in rows) and {r.gate for r in rows} >= {"a", "b", "c"}


def format_gate_table(rows: List[GateRow]) -> str:
    """Plain-text table of the gate rows."""
    def fmt(v: Optional[float]) -> str:
        if v is None:
            return "MISSING"
        return f"{v:.4f}" if isinstance(v, float) and not float(v).is_integer() else f"{v:g}"

    lines = [f"{'gate':4s} {'item':34s} {'active':>9s} {'shadow':>9s} {'rule':18s} result"]
    for r in rows:
        lines.append(f"{r.gate:4s} {r.item:34s} {fmt(r.active):>9s} {fmt(r.shadow):>9s} "
                     f"{r.rule:18s} {'PASS' if r.passed else 'FAIL'}")
    lines.append(f"OVERALL: {'PASS' if gates_pass(rows) else 'FAIL'}")
    return "\n".join(lines)
