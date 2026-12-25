"""Before/after table of two upload statistical snapshots (ADR-101 section 11.7, task T-ST-2).

Reads two versions of ``tests/fixtures/upload_statistical_snapshot.json``
(``{case id: {situation, expect, channels, record}}``) and prints one markdown
row per case with a verdict word:

* ``same``     -- the two records are equal;
* ``changed``  -- ``is_alert`` is equal, another field of the record differs;
* ``gained``   -- quiet before, alert after;
* ``quieted``  -- alert before, quiet after, the case expects ``quiet``;
* ``LOST``     -- alert before, quiet after, the case expects ``alarm``;
* ``open``     -- alert before, quiet after, the case expects ``undecided``.

The last two lines are ``open: <n>`` and ``lost: <n>``. Exit status: 3 when
lost > 0; 2 when the two files cannot be compared (they differ in their case
ids, or in a ``situation``, ``expect`` or ``channels`` value, an ``expect`` is
not one of quiet / alarm / undecided, or a case has no ``record``); otherwise 0.
Labels and cases never move between before and after.

Standard library only and no import from ``src`` or ``tests``, so it runs by
path::

    scripts/agents/venv-python.sh tests/parity/_upload_before_after.py BEFORE.json AFTER.json
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LABEL_FIELDS: tuple[str, ...] = ("situation", "expect", "channels")
EXPECT_WORDS: tuple[str, ...] = ("quiet", "alarm", "undecided")
LOSS_WORD: dict[str, str] = {"quiet": "quieted", "alarm": "LOST", "undecided": "open"}

STATUS_OK = 0
STATUS_REFUSED = 2
STATUS_LOST = 3


@dataclass(frozen=True)
class Row:
    """One table row: a case before and after."""

    case: str
    expect: str
    before: str
    after: str
    verdict: str


def _cases(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        return {}
    return {k: v for k, v in document.items() if isinstance(v, dict)}


def label_problems(before: Any, after: Any) -> list[str]:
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
            if cases[case].get("expect") not in EXPECT_WORDS:
                problems.append(f"case {case}: {side} expect {cases[case].get('expect')!r} is not one of {EXPECT_WORDS}")
            if not isinstance(cases[case].get("record"), dict):
                problems.append(f"case {case}: {side} lacks a record")
    return problems


def _cell(record: dict[str, Any]) -> str:
    word = "alert" if record.get("is_alert") else "quiet"
    alerts = record.get("alerts") or []
    named = sorted({f"{a[0]}:{a[1] if a[1] is not None else '-'}" for a in alerts if len(a) >= 2})
    return f"{word} [{', '.join(named)}]"


def verdict(before: dict[str, Any], after: dict[str, Any], expect: str) -> str:
    """The verdict word of one case's records."""
    if before == after:
        return "same"
    was, now = bool(before.get("is_alert")), bool(after.get("is_alert"))
    if was == now:
        return "changed"
    if not was:
        return "gained"
    return LOSS_WORD[expect]


def compare(before: Any, after: Any) -> tuple[list[Row], int]:
    """Rows of the table and the exit status (0, 2 or 3).

    Status 2 returns no rows: ``label_problems`` says why.
    """
    if label_problems(before, after):
        return [], STATUS_REFUSED
    b_cases, a_cases = _cases(before), _cases(after)
    rows: list[Row] = []
    for case in sorted(b_cases):
        expect = str(b_cases[case]["expect"])
        b, a = b_cases[case]["record"], a_cases[case]["record"]
        rows.append(Row(case, expect, _cell(b), _cell(a), verdict(b, a, expect)))
    lost = sum(1 for r in rows if r.verdict == "LOST")
    return rows, STATUS_LOST if lost else STATUS_OK


def render(rows: list[Row]) -> str:
    """The markdown table followed by the ``open: <n>`` and ``lost: <n>`` lines."""
    lines = [
        "| case | expect | before | after | verdict |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {r.case} | {r.expect} | {r.before} | {r.after} | {r.verdict} |" for r in rows]
    lines.append(f"open: {sum(1 for r in rows if r.verdict == 'open')}")
    lines.append(f"lost: {sum(1 for r in rows if r.verdict == 'LOST')}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: _upload_before_after.py <before.json> <after.json>", file=sys.stderr)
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
