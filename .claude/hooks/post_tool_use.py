#!/usr/bin/env python3
"""PostToolUse gate on Edit/Write: lint the changed file, fast.

Python: bug-only ruff rules, new findings only (scripts/agents/ruff-new.py). No
auto-format: the repo is not ruff-formatted, and reformatting a whole old file
would bury the real change in the diff.
web/ TS/JS/JSON: `biome check --write`, the same command lint-staged runs.
On a finding, exit 2 so the agent sees the message and fixes it now.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from _hooklib import ALLOW, block, main_checkout, read_event, repo_root, tool_path

WEB_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".json"}
GENERATED_WEB_FILES = {"openapi.json", "api-types.gen.ts"}
TIMEOUT_SECONDS = 25


def find_tool(name: str, candidates: list[Path]) -> str | None:
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def lint_python(path: Path, root: Path, main: Path) -> None:
    """Fail only on bug-rule findings this change adds (scripts/agents/ruff-new.py)."""
    ruff = find_tool("ruff", [root / "venv/bin/ruff", main / "venv/bin/ruff"])
    script = main / "scripts/agents/ruff-new.py"
    if not ruff or not script.is_file():
        return
    base_ref = os.environ.get("AGENT_BASE_REF", "origin/main")
    merge_base = subprocess.run(
        ["git", "merge-base", base_ref, "HEAD"], capture_output=True, text=True, cwd=root
    ).stdout.strip() or "HEAD"
    env = {**os.environ, "PATH": f"{Path(ruff).parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    result = subprocess.run(
        [sys.executable, str(script), "--base", merge_base, str(path)],
        capture_output=True, text=True, timeout=TIMEOUT_SECONDS, cwd=root, env=env,
    )
    if result.returncode == 1:
        block(f"ruff found new bugs in {path} — fix them now:\n{result.stdout.strip()}")


def lint_web(path: Path, root: Path, main: Path) -> None:
    relative = path.relative_to(root)
    if not relative.parts or relative.parts[0] != "web" or path.name in GENERATED_WEB_FILES:
        return
    biome = find_tool(
        "biome", [root / "web/node_modules/.bin/biome", main / "web/node_modules/.bin/biome"]
    )
    if not biome:
        return
    result = subprocess.run(
        [biome, "check", "--write", "--files-ignore-unknown=true",
         "--no-errors-on-unmatched", str(path)],
        capture_output=True, text=True, timeout=TIMEOUT_SECONDS, cwd=root / "web",
    )
    if result.returncode != 0:
        output = (result.stdout + result.stderr).strip().splitlines()[-40:]
        block(f"biome found problems in {relative} — fix them now:\n" + "\n".join(output))


def main() -> None:
    event = read_event()
    raw_path = tool_path(event)
    if not raw_path:
        raise SystemExit(ALLOW)
    root = repo_root(event.get("cwd")).resolve()
    path = Path(raw_path).resolve()
    if not path.is_file() or root not in path.parents:
        raise SystemExit(ALLOW)
    main_root = main_checkout(event.get("cwd"))
    try:
        if path.suffix == ".py":
            lint_python(path, root, main_root)
        elif path.suffix in WEB_EXTENSIONS:
            lint_web(path, root, main_root)
    except subprocess.TimeoutExpired:
        pass  # a slow linter never blocks an edit; the Stop gate and CI still run
    raise SystemExit(ALLOW)


if __name__ == "__main__":
    main()
