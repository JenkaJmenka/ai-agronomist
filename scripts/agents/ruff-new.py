#!/usr/bin/env python3
"""Report only the ruff bug-rule findings a change ADDS.

Some files already break the bug rules (e.g. old F821s in tests/), so a plain
`ruff check` would block every agent that touches them for findings it did not
cause. This compares each file with its version at --base and fails only when a
(code, message) pair appears more often than before. Used by the PostToolUse
hook and by CI (agent-orchestration.yml).

Usage: ruff-new.py [--base REF] FILE...
Exit: 0 no new findings · 1 new findings (printed) · 0 if ruff is missing
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

RULES = "E9,F63,F7,F82"


def findings(ruff: str, path: Path) -> list[dict]:
    result = subprocess.run(
        [ruff, "check", "--isolated", "--select", RULES, "--output-format", "json", str(path)],
        capture_output=True, text=True,
    )
    try:
        return json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        return []


def base_version(base: str, relative: str, directory: Path) -> Path | None:
    shown = subprocess.run(["git", "show", f"{base}:{relative}"], capture_output=True, text=True)
    if shown.returncode != 0:
        return None  # new file: every finding is new
    target = directory / Path(relative).name
    target.write_text(shown.stdout, encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    ruff = shutil.which("ruff")
    if not ruff:
        print("ruff-new: ruff not installed; skipped", file=sys.stderr)
        return 0
    top = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip())
    new_findings: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        for name in args.files:
            path = Path(name).resolve()
            if not path.is_file() or path.suffix != ".py":
                continue
            try:
                relative = str(path.relative_to(top))
            except ValueError:
                relative = name
            current = findings(ruff, path)
            old_path = base_version(args.base, relative, Path(scratch))
            before = Counter((f["code"], f["message"]) for f in findings(ruff, old_path)) if old_path else Counter()
            for item in current:
                key = (item["code"], item["message"])
                if before[key] > 0:
                    before[key] -= 1
                    continue
                row = item.get("location", {}).get("row", "?")
                new_findings.append(f"{relative}:{row}: {item['code']} {item['message']}")
    if new_findings:
        print("\n".join(new_findings))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
