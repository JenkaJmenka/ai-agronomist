"""dispatch.sh: one effective base ref (AGENT_BASE_REF) and the --decision line.

dispatch.sh derives REPO_ROOT from its own location, so every test builds a
throwaway git repository under tmp_path with copies of dispatch.sh, tasktool.py,
.agents/templates/ and .claude/agents/, and runs the copied script with
--dry-run only. No test starts a real dispatch, needs the claude CLI or the
network, or touches the real repository's task state.

Fixture history (all commits share one tree):

    base ── main_tip      refs/remotes/origin/main, agent/DEPMAIN
        └── release_tip   refs/remotes/origin/release/x, agent/DEPREL
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REAL_ROOT = Path(__file__).resolve().parents[2]
DECISION_PREFIX = "Orchestrator brief:"


def make_task(task_id: str, **overrides) -> dict:
    task = {
        "id": task_id,
        "title": f"Task {task_id}",
        "spec": f"Spec of {task_id}.",
        "acceptance": ["the thing works"],
        "files_scope": ["scripts/agents/"],
        "depends_on": [],
        "assignee": "devops-lead",
        "assignee_model": "claude-opus-5-5",
        "status": "todo",
        "passes": False,
        "attempts": 0,
    }
    task.update(overrides)
    return task


def git_env() -> dict:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_") and key not in ("AGENT_BASE_REF", "AGENT_TASKS_FILE")
    }
    env.update(
        GIT_AUTHOR_NAME="fixture",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_NAME="fixture",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    return env


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=git_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "scripts" / "agents").mkdir(parents=True)
    for name in ("dispatch.sh", "tasktool.py"):
        shutil.copy2(REAL_ROOT / "scripts" / "agents" / name, root / "scripts" / "agents" / name)
    shutil.copytree(REAL_ROOT / ".agents" / "templates", root / ".agents" / "templates")
    shutil.copytree(REAL_ROOT / ".claude" / "agents", root / ".claude" / "agents")

    tasks = [
        make_task("DEPMAIN", status="done", passes=True),
        make_task("DEPREL", status="done", passes=True),
        make_task("T1"),
        make_task("T2", depends_on=["DEPMAIN"]),
        make_task("T3", depends_on=["DEPREL"]),
        make_task("T4", base_ref="agent/OTHER"),
    ]
    (root / ".agents" / "tasks.json").write_text(
        json.dumps({"version": 1, "goal": "fixture", "tasks": tasks}, indent=2) + "\n",
        encoding="utf-8",
    )

    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    tree = git(root, "rev-parse", "HEAD^{tree}")
    main_tip = git(root, "commit-tree", tree, "-p", base, "-m", "main tip")
    release_tip = git(root, "commit-tree", tree, "-p", base, "-m", "release tip")
    git(root, "update-ref", "refs/remotes/origin/main", main_tip)
    git(root, "update-ref", "refs/remotes/origin/release/x", release_tip)
    git(root, "update-ref", "refs/heads/agent/DEPMAIN", main_tip)
    git(root, "update-ref", "refs/heads/agent/DEPREL", release_tip)
    git(root, "update-ref", "refs/heads/agent/OTHER", base)
    for task_id in ("T1", "T4"):
        (root / ".claude" / "worktrees" / task_id).mkdir(parents=True)
    return root


def dispatch(repo: Path, *args: str, base_ref: str | None = None) -> subprocess.CompletedProcess:
    env = git_env()
    if base_ref is not None:
        env["AGENT_BASE_REF"] = base_ref
    return subprocess.run(
        ["bash", str(repo / "scripts" / "agents" / "dispatch.sh"), *args, "--dry-run"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def ok(result: subprocess.CompletedProcess) -> list[str]:
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


# --- base ref ---------------------------------------------------------------


def test_default_base_ref_is_origin_main(repo):
    assert "== base ref=origin/main" in ok(dispatch(repo, "worker", "T1"))


def test_empty_env_base_ref_counts_as_unset(repo):
    assert "== base ref=origin/main" in ok(dispatch(repo, "worker", "T1", base_ref=""))


def test_env_base_ref_in_worker_dry_run(repo):
    lines = ok(dispatch(repo, "worker", "T1", base_ref="origin/release/x"))
    assert "== base ref=origin/release/x" in lines
    assert "== base ref=origin/main" not in lines


def test_task_base_ref_wins_over_env(repo):
    lines = ok(dispatch(repo, "worker", "T4", base_ref="origin/release/x"))
    assert "== base ref=agent/OTHER" in lines
    assert "== base ref=origin/release/x" not in lines


def test_dependency_must_be_merged_into_base_ref(repo):
    # agent/DEPMAIN is an ancestor of origin/main only.
    ok(dispatch(repo, "worker", "T2"))
    refused = dispatch(repo, "worker", "T2", base_ref="origin/release/x")
    assert refused.returncode != 0
    assert "origin/release/x" in refused.stderr

    # agent/DEPREL is an ancestor of origin/release/x only.
    refused = dispatch(repo, "worker", "T3")
    assert refused.returncode != 0
    assert "origin/main" in refused.stderr
    ok(dispatch(repo, "worker", "T3", base_ref="origin/release/x"))


def test_verifier_brief_diffs_against_base_ref(repo):
    result = dispatch(repo, "verifier", "T1", base_ref="origin/release/x")
    ok(result)
    assert "diff origin/release/x...HEAD" in result.stdout
    assert "origin/main...HEAD" not in result.stdout


def test_code_reviewer_brief_names_base_ref(repo):
    result = dispatch(repo, "code-reviewer", "--target", "agent/T1", base_ref="origin/release/x")
    lines = ok(result)
    assert "== base ref=origin/release/x" in lines
    assert "against origin/release/x" in result.stdout
    assert "origin/main" not in result.stdout


def test_architect_dry_run_prints_base_ref(repo):
    assert "== base ref=origin/main" in ok(dispatch(repo, "architect", "--goal", "g"))


# --- --decision ---------------------------------------------------------------


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_decision_line_in_worker_and_verifier_brief(repo, role):
    lines = ok(dispatch(repo, role, "T1", "--decision", "Plan approved"))
    expected = "Orchestrator brief: decision by Eugene: Plan approved"
    assert lines.count(expected) == 1
    assert lines[-1] == expected
    assert lines[-2] == "", "the decision line follows one blank line"
    assert [line for line in lines if line.startswith(DECISION_PREFIX)] == [expected]


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_decision_quote_is_verbatim(repo, role):
    quote = 'say "go" for $HOME and {{id}}' + "`"
    lines = ok(dispatch(repo, role, "T1", "--decision", quote))
    assert lines.count(f"Orchestrator brief: decision by Eugene: {quote}") == 1


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_no_decision_flag_no_decision_line(repo, role):
    lines = ok(dispatch(repo, role, "T1"))
    assert not [line for line in lines if line.startswith(DECISION_PREFIX)]


def test_decision_does_not_touch_tasks_json(repo):
    before = (repo / ".agents" / "tasks.json").read_bytes()
    ok(dispatch(repo, "worker", "T1", "--decision", "Plan approved"))
    assert (repo / ".agents" / "tasks.json").read_bytes() == before


@pytest.mark.parametrize(
    "args",
    [
        ("code-reviewer", "--target", "agent/T1", "--decision", "x"),
        ("architect", "--goal", "g", "--decision", "x"),
        ("worker", "T1", "--decision", ""),
        ("verifier", "T1", "--decision", ""),
    ],
)
def test_decision_refused_for_other_roles_and_empty_quote(repo, args):
    result = dispatch(repo, *args)
    assert result.returncode != 0
    assert "--decision" in result.stderr
