"""Tests for the agent-orchestration tooling (scripts/agents/, .claude/hooks/).

These pin the deterministic gates the orchestration relies on: the task-state
field rules, the PreToolUse guard, and the run recorder's state transitions.
The tools are stdlib-only scripts, so they are exercised as subprocesses the
same way Claude Code and dispatch.sh call them.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TASKTOOL = REPO_ROOT / "scripts" / "agents" / "tasktool.py"
RECORD_RUN = REPO_ROOT / "scripts" / "agents" / "record-run.py"
PRE_TOOL_USE = REPO_ROOT / ".claude" / "hooks" / "pre_tool_use.py"
REPORT = REPO_ROOT / "scripts" / "agents" / "report.sh"


def load_tasktool():
    spec = importlib.util.spec_from_file_location("tasktool", TASKTOOL)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def make_task(task_id: str = "T1", **overrides) -> dict:
    task = {
        "id": task_id,
        "title": "Add the thing",
        "spec": "Change src/api/x.py:10 so that ...",
        "acceptance": ["pytest tests/api/test_x.py passes"],
        "files_scope": ["src/api/x.py", "tests/api/"],
        "depends_on": [],
        "assignee": "backend-engineer",
        "assignee_model": "claude-sonnet-5-5",
        "status": "todo",
        "passes": False,
        "attempts": 0,
    }
    task.update(overrides)
    return task


def document(*tasks: dict) -> dict:
    return {"version": 1, "goal": "a goal", "tasks": list(tasks)}


# --- tasktool: schema ------------------------------------------------------


def test_schema_accepts_a_valid_document():
    tasktool = load_tasktool()
    assert tasktool.schema_errors(document(make_task())) == []


@pytest.mark.parametrize(
    ("overrides", "expected_fragment"),
    [
        ({"status": "finished"}, "status"),
        ({"files_scope": []}, "files_scope must not be empty"),
        ({"acceptance": []}, "acceptance must not be empty"),
        ({"attempts": True}, "attempts must be int"),
        ({"depends_on": ["T9"]}, "unknown task 'T9'"),
        ({"passes": True, "status": "in_review"}, "passes=true requires status 'done'"),
    ],
)
def test_schema_rejects_invalid_fields(overrides, expected_fragment):
    tasktool = load_tasktool()
    errors = tasktool.schema_errors(document(make_task(**overrides)))
    assert any(expected_fragment in error for error in errors), errors


def test_schema_rejects_missing_field_and_duplicate_ids():
    tasktool = load_tasktool()
    incomplete = make_task()
    del incomplete["spec"]
    errors = tasktool.schema_errors(document(incomplete, make_task()))
    assert any("missing 'spec'" in error for error in errors)
    assert any("duplicate task id" in error for error in errors)


# --- tasktool: field rules -------------------------------------------------


def test_field_rules_allow_status_passes_attempts_changes():
    tasktool = load_tasktool()
    base = document(make_task())
    current = copy.deepcopy(base)
    current["tasks"][0].update(status="done", passes=True, attempts=2)
    assert tasktool.field_rule_errors(base, current) == []


def test_field_rules_reject_spec_edit_added_and_removed_tasks():
    tasktool = load_tasktool()
    base = document(make_task("T1"), make_task("T2"))
    current = document(make_task("T1", spec="rewritten"), make_task("T3"))
    errors = tasktool.field_rule_errors(base, current)
    assert "task T1: field 'spec' changed" in errors
    assert "task T3 was added" in errors
    assert "task T2 was removed" in errors


def run_tasktool(tasks_file: Path, *args: str, role: str = "") -> subprocess.CompletedProcess:
    env = {**os.environ, "AGENT_TASKS_FILE": str(tasks_file), "AGENT_ROLE": role}
    return subprocess.run(
        [sys.executable, str(TASKTOOL), *args], capture_output=True, text=True, env=env
    )


def test_update_cli_changes_only_mutable_fields(tmp_path):
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(document(make_task())))

    result = run_tasktool(tasks_file, "update", "T1", "status=failed", "attempts=+1")
    assert result.returncode == 0, result.stderr
    task = json.loads(tasks_file.read_text())["tasks"][0]
    assert (task["status"], task["attempts"]) == ("failed", 1)

    refused = run_tasktool(tasks_file, "update", "T1", "spec=hacked")
    assert refused.returncode == 1
    assert json.loads(tasks_file.read_text())["tasks"][0]["spec"] == make_task()["spec"]


def test_render_worker_brief_contains_scope_acceptance_and_evidence(tmp_path):
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(document(make_task())))
    evidence = tmp_path / "evidence.json"
    evidence.write_text('{"verdict":"FAIL","failure_type":"tests_red"}')

    result = run_tasktool(
        tasks_file, "render", "worker", "T1", "--worktree", "/wt/T1", "--branch", "agent/T1",
        "--done-file", "/done/worker-T1.json", "--attempt", "1", "--evidence", str(evidence),
    )
    assert result.returncode == 0, result.stderr
    brief = result.stdout
    assert "- `src/api/x.py`" in brief
    assert "1. pytest tests/api/test_x.py passes" in brief
    assert '"failure_type":"tests_red"' in brief
    assert "/done/worker-T1.json" in brief
    assert "{{" not in brief, "every template placeholder must be filled"


def test_tracked_tasks_file_passes_its_own_check():
    result = subprocess.run(
        [sys.executable, str(TASKTOOL), "check", "--base", "HEAD"],
        capture_output=True, text=True, cwd=REPO_ROOT,
        env={**os.environ, "AGENT_TASKS_FILE": "", "AGENT_ROLE": ""},
    )
    assert result.returncode == 0, result.stderr


# --- PreToolUse guard ------------------------------------------------------


def run_guard(event: dict, **env: str) -> int:
    full_env = {k: v for k, v in os.environ.items() if k not in ("AGENT_ROLE", "AGENT_FILES_SCOPE")}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, str(PRE_TOOL_USE)], input=json.dumps(event),
        capture_output=True, text=True, env=full_env, cwd=REPO_ROOT,
    ).returncode


@pytest.mark.parametrize(
    "command",
    [
        "railway up --service api",
        "railway variables --set X=1",
        "rm -rf src",
        "rm -rf /tmp/x && rm -rf src",
        "rm --recursive --force src",
        "git commit --no-verify -m wip",
        "cat .env",
        "source .env.production",
        "claude --dangerously-skip-permissions --print hi",
    ],
)
def test_guard_blocks_denied_commands(command):
    assert run_guard({"tool_name": "Bash", "tool_input": {"command": command}}) == 2


@pytest.mark.parametrize(
    "command",
    [
        "git status --short",
        "rm -rf /tmp/scratch",
        "cat .env.example",
        "cat .env.production.example",
        'rm -rf "$TMPDIR/build"',
        "git commit -m 'support the -n flag'",
        "grep -rn -- --no-verify docs",
        "railway status",
        "./venv/bin/python -m pytest tests/api -q",
    ],
)
def test_guard_allows_ordinary_commands(command):
    assert run_guard({"tool_name": "Bash", "tool_input": {"command": command}}) == 0


def test_guard_blocks_force_push_and_git_writes_by_role():
    push = {"tool_name": "Bash", "tool_input": {"command": "git push --force origin x"}}
    assert run_guard(push, AGENT_ROLE="worker") == 2
    plus_push = {"tool_name": "Bash", "tool_input": {"command": "git push origin +main"}}
    assert run_guard(plus_push, AGENT_ROLE="worker") == 2
    commit = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}
    assert run_guard(commit, AGENT_ROLE="verifier") == 2
    assert run_guard(commit, AGENT_ROLE="worker") == 0
    checkout = {"tool_name": "Bash", "tool_input": {"command": "git -C /wt checkout main"}}
    assert run_guard(checkout, AGENT_ROLE="verifier") == 2


def test_guard_blocks_agents_from_writing_task_state():
    update = {"tool_name": "Bash", "tool_input": {"command": "python3 /m/scripts/agents/tasktool.py update T1 passes=true"}}
    assert run_guard(update, AGENT_ROLE="worker") == 2
    assert run_guard(update) == 0, "dispatch.sh (no AGENT_ROLE) records state"
    show = {"tool_name": "Bash", "tool_input": {"command": "python3 scripts/agents/tasktool.py show T1"}}
    assert run_guard(show, AGENT_ROLE="worker") == 0
    read = {"tool_name": "Bash", "tool_input": {"command": "cat .agents/tasks.json"}}
    assert run_guard(read, AGENT_ROLE="worker") == 0


def edit_event(path: str) -> dict:
    return {"tool_name": "Edit", "tool_input": {"file_path": str(REPO_ROOT / path)}, "cwd": str(REPO_ROOT)}


def test_guard_enforces_files_scope():
    scope = "src/api/x.py:tests/api/"
    assert run_guard(edit_event("src/api/x.py"), AGENT_FILES_SCOPE=scope) == 0
    assert run_guard(edit_event("tests/api/test_new.py"), AGENT_FILES_SCOPE=scope) == 0
    assert run_guard(edit_event("src/api/y.py"), AGENT_FILES_SCOPE=scope) == 2
    assert run_guard(edit_event("src/api/x.py.bak"), AGENT_FILES_SCOPE=scope) == 2


def test_guard_protects_orchestrator_files_from_agents_only():
    assert run_guard(edit_event("AGENT_MEMORY.md"), AGENT_ROLE="worker") == 2
    assert run_guard(edit_event("CLAUDE.md"), AGENT_ROLE="architect") == 2
    assert run_guard(edit_event("CLAUDE.md")) == 0


def test_guard_blocks_reading_secret_env_files():
    read = {"tool_name": "Read", "tool_input": {"file_path": str(REPO_ROOT / ".env")}}
    assert run_guard(read) == 2
    example = {"tool_name": "Read", "tool_input": {"file_path": str(REPO_ROOT / ".env.example")}}
    assert run_guard(example) == 0


# --- run recorder ----------------------------------------------------------


def record(tmp_path: Path, role: str, done: dict, tasks_file: Path) -> dict:
    done_file = tmp_path / f"{role}.json"
    done_file.write_text(json.dumps(done))
    log_file = tmp_path / "log.json"
    log_file.write_text(json.dumps({"type": "result", "num_turns": 7, "usage": {"input_tokens": 10, "output_tokens": 5}}))
    runs = tmp_path / "runs.jsonl"
    result = subprocess.run(
        [sys.executable, str(RECORD_RUN), "--runs", str(runs), "--log", str(log_file),
         "--done", str(done_file), "--role", role, "--agent", "a", "--task", "T1",
         "--model", "m", "--apply-state"],
        capture_output=True, text=True,
        env={**os.environ, "AGENT_TASKS_FILE": str(tasks_file)},
    )
    assert result.returncode == 0, result.stderr
    return json.loads(runs.read_text().strip().splitlines()[-1])


def test_record_run_applies_verifier_verdicts(tmp_path):
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(document(make_task(status="in_review"))))

    line = record(tmp_path, "verifier", {"verdict": "FAIL", "failure_type": "scope"}, tasks_file)
    assert (line["result"], line["failure_type"], line["num_turns"]) == ("FAIL", "scope", 7)
    assert line["tokens"] == {"input_tokens": 10, "output_tokens": 5}
    task = json.loads(tasks_file.read_text())["tasks"][0]
    assert (task["status"], task["attempts"], task["passes"]) == ("failed", 1, False)

    record(tmp_path, "verifier", {"verdict": "PASS"}, tasks_file)
    task = json.loads(tasks_file.read_text())["tasks"][0]
    assert (task["status"], task["passes"], task["attempts"]) == ("done", True, 1)


@pytest.mark.parametrize(
    "done",
    [
        {"status": "failed", "reason": "no done signal"},
        {"verdict": "FAIL", "failure_type": "verifier_modified_tree"},
    ],
)
def test_verifier_side_failures_spend_no_worker_attempt(tmp_path, done):
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(document(make_task(status="in_review", attempts=1))))
    line = record(tmp_path, "verifier", done, tasks_file)
    assert line["result"] == "FAIL"
    assert line["failure_type"] in ("no_verdict", "verifier_modified_tree")
    task = json.loads(tasks_file.read_text())["tasks"][0]
    assert (task["status"], task["attempts"], task["passes"]) == ("in_review", 1, False)


def test_parallel_updates_are_not_lost(tmp_path):
    tasks_file = tmp_path / "tasks.json"
    tasks_file.write_text(json.dumps(document(make_task())))
    env = {**os.environ, "AGENT_TASKS_FILE": str(tasks_file)}
    jobs = [
        subprocess.Popen([sys.executable, str(TASKTOOL), "update", "T1", "attempts=+1"],
                         env=env, stdout=subprocess.DEVNULL)
        for _ in range(8)
    ]
    assert all(job.wait() == 0 for job in jobs)
    assert json.loads(tasks_file.read_text())["tasks"][0]["attempts"] == 8


def test_report_flags_repeated_failure_types(tmp_path):
    runs = tmp_path / "runs.jsonl"
    lines = [
        {"role": "worker", "model": "m1", "task": "T1", "result": "done", "duration_s": 10},
        {"role": "verifier", "model": "m2", "task": "T1", "result": "FAIL", "failure_type": "scope"},
        {"role": "verifier", "model": "m2", "task": "T2", "result": "FAIL", "failure_type": "scope"},
        {"role": "verifier", "model": "m2", "task": "T3", "result": "PASS"},
    ]
    runs.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
    result = subprocess.run(["bash", str(REPORT), str(runs)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "runs: 4" in result.stdout
    assert "scope: 2" in result.stdout
    assert "First-pass rate: 33%" in result.stdout


# --- ruff-new: only findings a change adds -----------------------------------

RUFF_NEW = REPO_ROOT / "scripts" / "agents" / "ruff-new.py"


@pytest.mark.skipif(not __import__("shutil").which("ruff"), reason="ruff not installed")
def test_ruff_new_reports_only_added_findings(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    module = tmp_path / "mod.py"
    module.write_text("def old():\n    return legacy_undefined\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "mod.py"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "base"], check=True)

    def run() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(RUFF_NEW), "--base", "HEAD", str(module)],
                              capture_output=True, text=True, cwd=tmp_path)

    assert run().returncode == 0, "a pre-existing finding is not this change's fault"
    module.write_text(module.read_text() + "\ndef new():\n    return fresh_undefined\n")
    result = run()
    assert result.returncode == 1
    assert "fresh_undefined" in result.stdout
    assert "legacy_undefined" not in result.stdout
