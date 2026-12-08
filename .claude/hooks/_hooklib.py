"""Shared helpers for the Claude Code hooks in this directory (stdlib only).

Hooks receive the event as JSON on stdin. Exit code 2 blocks the action (or,
for PostToolUse, sends stderr back to the agent as feedback); 0 allows it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BLOCK = 2
ALLOW = 0



def read_event() -> dict:
    try:
        return json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return {}


def block(message: str) -> None:
    print(message, file=sys.stderr)
    sys.exit(BLOCK)


def _git(args: list[str], cwd: str | None) -> str | None:
    result = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd or None)
    return result.stdout.strip() if result.returncode == 0 else None


def repo_root(cwd: str | None = None) -> Path:
    top = _git(["rev-parse", "--show-toplevel"], cwd)
    return Path(top) if top else Path(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd()))


def main_checkout(cwd: str | None = None) -> Path:
    common = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd)
    return Path(common).parent if common else repo_root(cwd)


def tool_path(event: dict) -> str:
    tool_input = event.get("tool_input") or {}
    return tool_input.get("file_path") or tool_input.get("notebook_path") or ""


def agent_role() -> str:
    return os.environ.get("AGENT_ROLE", "")
