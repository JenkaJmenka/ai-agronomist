"""Recompute the keep-gate lines from the inputs and compare them with a written report.

    python -m tests.research.kb_eval.check_report --report FILE --episodes FILE --verdicts FILE

The report is the JSON of ``score.py`` (its lines are compared with their state, reason and figures,
and ``keep``) or its Markdown (each line's state and ``keep`` are compared).
Exit 0: the report matches. Exit 1: it differs (each difference is printed). Exit 2: the inputs are
refused by the scorer or the report cannot be read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.kb_eval.score import LINE_NAMES, Refused, score_files

_LINE_RE = re.compile(r"^- `(?P<name>[a-z_]+)`: (?P<state>not met|met)\b")
_KEEP_RE = re.compile(r"^keep: (?P<keep>true|false)\s*$")


def parse_markdown(text: str) -> dict[str, Any]:
    """The line states and ``keep`` of a Markdown report."""
    states: dict[str, str] = {}
    keep: bool | None = None
    for raw in text.splitlines():
        m = _LINE_RE.match(raw)
        if m and m["name"] in LINE_NAMES:
            if m["name"] in states:
                raise ValueError(f"line {m['name']} appears twice")
            states[m["name"]] = m["state"]
        k = _KEEP_RE.match(raw)
        if k:
            if keep is not None:
                raise ValueError("keep appears twice")
            keep = k["keep"] == "true"
    return {"states": states, "keep": keep}


def differences(report_text: str, recomputed: Mapping[str, Any]) -> list[str]:
    diffs: list[str] = []
    try:
        report = json.loads(report_text)
    except json.JSONDecodeError:
        report = None
    if isinstance(report, dict):
        lines = report.get("lines") or {}
        for name in LINE_NAMES:
            if lines.get(name) != recomputed["lines"][name]:
                diffs.append(f"{name}: report {json.dumps(lines.get(name))} != recomputed {json.dumps(recomputed['lines'][name])}")
        if report.get("keep") != recomputed["keep"]:
            diffs.append(f"keep: report {report.get('keep')} != recomputed {recomputed['keep']}")
        return diffs
    parsed = parse_markdown(report_text)
    for name in LINE_NAMES:
        got, want = parsed["states"].get(name), recomputed["lines"][name]["state"]
        if got != want:
            diffs.append(f"{name}: report {got!r} != recomputed {want!r}")
    if parsed["keep"] != recomputed["keep"]:
        diffs.append(f"keep: report {parsed['keep']} != recomputed {recomputed['keep']}")
    return diffs


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=Path)
    ap.add_argument("--episodes", required=True, type=Path)
    ap.add_argument("--verdicts", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        recomputed = score_files(args.episodes, args.verdicts)
        text = args.report.read_text(encoding="utf-8")
        diffs = differences(text, recomputed)
    except Refused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"cannot read the report: {exc}", file=sys.stderr)
        return 2
    if diffs:
        print("the report differs from the recomputed lines:", file=sys.stderr)
        for d in diffs:
            print(f"  {d}", file=sys.stderr)
        return 1
    print("the report matches the recomputed lines", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
