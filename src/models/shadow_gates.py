"""Activation gates for a shadow cold-start model (B5 rollout, step 3).

Pure functions over the JSON report ``scripts/shadow_compare_cold_start.py``
writes. The gates were set by the coordinator on 2026-11-29 and compare the
shadow model with the active one in the ``legacy`` normalisation mode:

(a) clean-week false flags: shadow <= active, on EVERY clean week, for both
    the upload maths (LSTM rows above the file threshold) and the live maths
    (windows flagged at ``LIVE_ANOMALY_THRESHOLD``);
(b) alert recall of the shipped detection system on the injected faults:
    the rule path's recall (``rules_flagged``: ``run_rules`` on each injected
    window) must not decrease, shadow >= active, for EVERY fault type,
    summed over the clean weeks; together with (c);
(c) accuracy-gate composite: shadow >= active.

Why (b) changed (user decision 2026-11-29). It used to compare LSTM flags on
the injected-fault windows. On production (tenant_1, three clean weeks) that
flag rate equalled each model's clean-window flag rate, i.e. no real
detection by either model, so the gate measured noise; and since B9 the LSTM
raises no alert on any path, so its flags cannot measure alert recall at
all. The LSTM flag-on-fault rates stay in the table as ``info`` rows
(``gating=False``): reported, never counted by :func:`gates_pass`.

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
        gating: False for an informational row that :func:`gates_pass`
            ignores (the LSTM flag-on-fault rates).
    """

    gate: str
    item: str
    active: Optional[float]
    shadow: Optional[float]
    rule: str
    passed: bool
    gating: bool = True


def _le(a: Optional[float], s: Optional[float]) -> bool:
    return a is not None and s is not None and s <= a


def _ge(a: Optional[float], s: Optional[float]) -> bool:
    return a is not None and s is not None and s >= a


def _recall(block: Mapping[str, Any], weeks: List[str], kind: str, field: str) -> Optional[float]:
    """``field`` hits over windows for fault *kind*, summed over *weeks*; None if missing."""
    try:
        flagged = sum(block[w]["faults"][kind][field] for w in weeks)
        total = sum(block[w]["faults"][kind]["n"] for w in weeks)
    except (KeyError, TypeError):
        return None
    return flagged / total if total else None


def evaluate_gates(
    report: Mapping[str, Any], accuracy: Optional[Mapping[str, Any]] = None
) -> List[GateRow]:
    """Evaluate gates (a)-(c).

    Args:
        report: The comparison report.
        accuracy: The ``accuracy`` section to use when the report has none
            (the accuracy composite needs ``tests/``, which the image lacks).

    Returns:
        One row per comparison. A missing value fails its row (a report
        written before the rule-path scoring has no ``rules_flagged`` and so
        fails gate (b)).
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
        for field, gating in (("rules_flagged", True), ("upload_flagged", False),
                              ("live_flagged", False)):
            rates = {name: _recall(block, weeks, kind, field)
                     for name, block in (("active", active), ("shadow", shadow))}
            label = (f"{kind} rules alert recall" if gating
                     else f"info: {kind} lstm {field.split('_')[0]} flag rate")
            rows.append(GateRow("b", label, rates["active"], rates["shadow"], "shadow >= active",
                                _ge(rates["active"], rates["shadow"]), gating))
    for field in ("rules_flagged", "upload_flagged", "live_flagged"):
        # Clean-window base rates, for reading the fault rows against.
        rates = {name: _recall(block, weeks, "clean", field)
                 for name, block in (("active", active), ("shadow", shadow))}
        source = "rules" if field == "rules_flagged" else f"lstm {field.split('_')[0]}"
        rows.append(GateRow("b", f"info: clean {source} flag rate", rates["active"], rates["shadow"],
                            "base rate", True, False))
    acc = report.get("accuracy") or accuracy or {}
    av = acc.get(ACCURACY_KEY_ACTIVE, {}).get("composite")
    sv = acc.get(ACCURACY_KEY_SHADOW, {}).get("composite")
    rows.append(GateRow("c", "accuracy composite", av, sv, "shadow >= active", _ge(av, sv)))
    return rows


def gates_pass(rows: List[GateRow]) -> bool:
    """True when every gating row passed and each gate has a gating row.

    Informational rows (``gating=False``) are ignored.
    """
    gating = [r for r in rows if r.gating]
    return bool(gating) and all(r.passed for r in gating) and {r.gate for r in gating} >= {"a", "b", "c"}


def format_gate_table(rows: List[GateRow]) -> str:
    """Plain-text table of the gate rows."""
    def fmt(v: Optional[float]) -> str:
        if v is None:
            return "MISSING"
        return f"{v:.4f}" if isinstance(v, float) and not float(v).is_integer() else f"{v:g}"

    lines = [f"{'gate':4s} {'item':38s} {'active':>9s} {'shadow':>9s} {'rule':18s} result"]
    for r in rows:
        verdict = ("PASS" if r.passed else "FAIL") if r.gating else "INFO (not gating)"
        lines.append(f"{r.gate:4s} {r.item:38s} {fmt(r.active):>9s} {fmt(r.shadow):>9s} "
                     f"{r.rule:18s} {verdict}")
    lines.append(f"OVERALL: {'PASS' if gates_pass(rows) else 'FAIL'}")
    return "\n".join(lines)
