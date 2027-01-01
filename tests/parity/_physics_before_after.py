"""Before/after table of two PhysicsValidator snapshots (ADR-101 sections 11.5.4, 11.5.5).

Reads two versions of ``tests/fixtures/physics_validator_snapshot.json`` and
prints one markdown row per case and layer with a verdict word:

* ``same``     -- the two records are equal;
* ``changed``  -- ``is_anomaly`` is equal, another field differs;
* ``gained``   -- quiet before, alert after;
* ``quieted``  -- alert before, quiet after, the case expects ``quiet``;
* ``LOST``     -- alert before, quiet after, the case expects ``alarm``.

The validator layer is only ``same`` or ``changed``. The last line is
``lost: <n>``. Exit status: 3 when n > 0; 2 when the two files differ in their
case ids, in a ``situation`` or ``expect`` value, or when a case lacks the
``rules_only`` or ``api`` layer (labels and cases never move between before
and after); otherwise 0.

Standard library only and no import from ``src`` or ``tests``, so it runs by
path::

    scripts/agents/venv-python.sh tests/parity/_physics_before_after.py BEFORE.json AFTER.json
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DECISION_LAYERS: tuple[str, ...] = ("rules_only", "api")
VALIDATOR_LAYER = "validator"
LABEL_FIELDS: tuple[str, ...] = ("situation", "expect")

STATUS_OK = 0
STATUS_REFUSED = 2
STATUS_LOST = 3


@dataclass(frozen=True)
class Row:
    """One table row: a case seen through one layer, before and after."""

    case: str
    expect: str
    layer: str
    before: str
    after: str
    verdict: str


def _cases(document: dict[str, Any]) -> dict[str, Any]:
    cases = document.get("cases")
    return cases if isinstance(cases, dict) else {}


def label_problems(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Reasons the two documents cannot be compared; empty when they can."""
    problems: list[str] = []
    b_cases, a_cases = _cases(before), _cases(after)
    if not b_cases:
        problems.append("before: no cases")
    if not a_cases:
        problems.append("after: no cases")
    for case in sorted(set(b_cases) - set(a_cases)):
        problems.append(f"case {case}: in before, missing in after")
    for case in sorted(set(a_cases) - set(b_cases)):
        problems.append(f"case {case}: in after, missing in before")
    for case in sorted(set(b_cases) & set(a_cases)):
        for field in LABEL_FIELDS:
            if b_cases[case].get(field) != a_cases[case].get(field):
                problems.append(
                    f"case {case}: {field} changed "
                    f"({b_cases[case].get(field)!r} -> {a_cases[case].get(field)!r})"
                )
    for side, cases in (("before", b_cases), ("after", a_cases)):
        for case in sorted(cases):
            for layer in DECISION_LAYERS:
                if not isinstance(cases[case].get(layer), dict):
                    problems.append(f"case {case}: {side} lacks layer {layer}")
    return problems


def _validator_cell(record: dict[str, Any]) -> str:
    if record.get("confirmed"):
        word = "confirmed"
    elif record.get("suppressed"):
        word = "suppressed"
    else:
        word = "neutral"
    return f"{word} {record.get('reason') or '-'}"


def _decision_cell(record: dict[str, Any], layer: str) -> str:
    word = "alert" if record.get("is_anomaly") else "quiet"
    parts = [word, str(record.get("fault_type") or "-"), str(record.get("physics_validation") or "-")]
    if layer == "rules_only":
        detectors = record.get("detectors") or []
        parts.append("[" + ",".join(str(d) for d in detectors) + "]")
    return " ".join(parts)


def _decision_verdict(before: dict[str, Any], after: dict[str, Any], expect: str) -> str:
    if before == after:
        return "same"
    was, now = bool(before.get("is_anomaly")), bool(after.get("is_anomaly"))
    if was == now:
        return "changed"
    if not was:
        return "gained"
    return "LOST" if expect == "alarm" else "quieted"


def compare(before: dict[str, Any], after: dict[str, Any]) -> tuple[list[Row], int]:
    """Rows of the table and the exit status (0, 2 or 3).

    Status 2 returns no rows: ``label_problems`` says why.
    """
    if label_problems(before, after):
        return [], STATUS_REFUSED
    b_cases, a_cases = _cases(before), _cases(after)
    rows: list[Row] = []
    for case in sorted(b_cases):
        b, a = b_cases[case], a_cases[case]
        expect = str(b.get("expect"))
        if isinstance(b.get(VALIDATOR_LAYER), dict) and isinstance(a.get(VALIDATOR_LAYER), dict):
            bv, av = b[VALIDATOR_LAYER], a[VALIDATOR_LAYER]
            rows.append(Row(
                case, expect, VALIDATOR_LAYER, _validator_cell(bv), _validator_cell(av),
                "same" if bv == av else "changed",
            ))
        for layer in DECISION_LAYERS:
            bl, al = b[layer], a[layer]
            rows.append(Row(
                case, expect, layer, _decision_cell(bl, layer), _decision_cell(al, layer),
                _decision_verdict(bl, al, expect),
            ))
    lost = sum(1 for r in rows if r.verdict == "LOST")
    return rows, STATUS_LOST if lost else STATUS_OK


def render(rows: list[Row]) -> str:
    """The markdown table followed by the ``lost: <n>`` line."""
    lines = [
        "| case | expect | layer | before | after | verdict |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.case} | {r.expect} | {r.layer} | {r.before} | {r.after} | {r.verdict} |"
        for r in rows
    ]
    lines.append(f"lost: {sum(1 for r in rows if r.verdict == 'LOST')}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: _physics_before_after.py <before.json> <after.json>", file=sys.stderr)
        return STATUS_REFUSED
    before = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    after = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    rows, status = compare(before, after)
    if status == STATUS_REFUSED:
        for problem in label_problems(before, after):
            print(f"refused: {problem}")
        return status
    print(render(rows))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
