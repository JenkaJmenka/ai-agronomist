"""The one git helper of the KB keep-gate tools (ADR-073 C8).

``run_ab.py``, ``retrieval.py`` and ``cards.py`` record the commit and whether tracked files had changes
when they ran. A failed git (not installed, not a repository, a timeout) gives None, never an empty
string or False, so "unknown" stays distinct from "clean". Nothing under ``src/`` imports this module.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def git(*args: str) -> str | None:
    """The stripped stdout of ``git <args>`` in REPO_ROOT, or None when git failed."""
    try:
        done = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def run_state() -> tuple[str | None, bool | None]:
    """``(commit of HEAD, whether tracked files have changes)``; each None when git failed."""
    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain", "--untracked-files=no")
    return commit, (None if status is None else bool(status))
