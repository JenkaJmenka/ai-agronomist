"""Tests of the one git helper of the KB keep-gate tools (task KB-11r, ADR-073 C8)."""

from __future__ import annotations

import re
import subprocess
from typing import Any, NoReturn

import pytest

from tests.research.kb_eval import gitinfo


def test_run_state_in_the_repository() -> None:
    commit, tracked_changes = gitinfo.run_state()
    assert commit is not None and re.fullmatch(r"[0-9a-f]{40}", commit), commit
    assert isinstance(tracked_changes, bool)
    assert gitinfo.git("rev-parse", "HEAD") == commit
    assert (gitinfo.REPO_ROOT / "tests" / "research" / "kb_eval" / "gitinfo.py").is_file()


@pytest.mark.parametrize(
    "error",
    [OSError("git is not installed"), subprocess.CalledProcessError(128, ["git", "rev-parse", "HEAD"])],
    ids=["oserror", "calledprocesserror"],
)
def test_git_failure_gives_none(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    seen: list[list[str]] = []

    def failing_run(cmd: list[str], *args: Any, **kwargs: Any) -> NoReturn:
        seen.append(list(cmd))
        raise error

    monkeypatch.setattr(gitinfo.subprocess, "run", failing_run)
    assert gitinfo.git("rev-parse", "HEAD") is None
    assert gitinfo.run_state() == (None, None)
    # Every value came through the failing subprocess.run: git was asked, and failed.
    assert seen[0] == ["git", "rev-parse", "HEAD"]
    assert ["git", "status", "--porcelain", "--untracked-files=no"] in seen
    assert len(seen) == 3
