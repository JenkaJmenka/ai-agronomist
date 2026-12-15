"""dispatch.sh role `agronomist` (AG-1), its scope guard and its Stop gate skip.

Uses the throwaway-repository fixture of test_dispatch_base_ref.py: copies of
dispatch.sh, tasktool.py, .agents/templates/ and .claude/agents/ under
tmp_path, the copied script run with --dry-run only. No test starts a real
dispatch, needs the claude CLI or the network, or writes into the real
repository. The hooks are the real ones, run against fixture repositories.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.agents.test_dispatch_base_ref import (  # noqa: F401 (repo is a fixture)
    REAL_ROOT,
    dispatch,
    git,
    git_env,
    ok,
    repo,
)

HOOKS = REAL_ROOT / ".claude" / "hooks"
SCOPE_PREFIX = "== AGENT_FILES_SCOPE="


def frontmatter(agent_file: Path) -> tuple[str, list[str]]:
    """(model, tools) from an agent file's frontmatter."""
    lines = agent_file.read_text(encoding="utf-8").splitlines()
    end = lines.index("---", 1)
    model = ""
    tools: list[str] = []
    in_tools = False
    for line in lines[1:end]:
        if line.startswith("model:"):
            model = line.split(":", 1)[1].strip()
        if line.startswith("tools:"):
            in_tools = True
            continue
        if in_tools and line.startswith("  - "):
            tools.append(line[4:].strip())
        else:
            in_tools = False
    return model, tools


@pytest.fixture
def brief_file(tmp_path: Path) -> Path:
    path = tmp_path / "brief.md"
    path.write_text("Review item 1.\nReview item 2.\n", encoding="utf-8")
    return path


def brief_after_marker(lines: list[str]) -> list[str]:
    return lines[lines.index("== brief:") + 1:]


def test_agronomist_dry_run_names_agent_model_tools_scope_and_done_file(repo, brief_file):
    model, tools = frontmatter(repo / ".claude" / "agents" / "agronomist.md")
    assert model and tools
    lines = ok(dispatch(repo, "agronomist", "--target", "topic-1", "--brief", str(brief_file)))
    done = f"{repo}/tasks/done/agronomist-topic-1.json"
    assert f"== dispatch dry run: role=agronomist agent=agronomist model={model} attempt=0" in lines
    assert f"== tools={','.join(tools)}" in lines
    assert f"{SCOPE_PREFIX}docs/agronomy/:{done}" in lines
    assert f"== done signal={done} (watcher name: agronomist-topic-1)" in lines
    assert f"== workdir={repo}" in lines


def test_agronomist_brief_carries_the_file_and_the_report_path(repo, brief_file):
    lines = ok(dispatch(repo, "agronomist", "--target", "topic-1", "--brief", str(brief_file)))
    done = f"{repo}/tasks/done/agronomist-topic-1.json"
    expected = brief_file.read_text(encoding="utf-8").splitlines() + [
        "",
        "Write your one report to docs/agronomy/topic-1.md.",
        'When done, write {"agent":"agronomist","status":"done","output":"docs/agronomy/topic-1.md"}'
        f" to {done}.",
    ]
    assert brief_after_marker(lines) == expected


def test_agronomist_target_is_sanitised(repo, brief_file):
    lines = ok(dispatch(repo, "agronomist", "--target", "a b/c", "--brief", str(brief_file)))
    assert f"== done signal={repo}/tasks/done/agronomist-a-b-c.json (watcher name: agronomist-a-b-c)" in lines
    assert "Write your one report to docs/agronomy/a-b-c.md." in brief_after_marker(lines)


def test_agronomist_needs_target_and_brief_file(repo, brief_file, tmp_path):
    runs = [
        dispatch(repo, "agronomist", "--brief", str(brief_file)),
        dispatch(repo, "agronomist", "--target", "topic-1"),
        dispatch(repo, "agronomist", "--target", "topic-1", "--brief", str(tmp_path / "missing.md")),
    ]
    for result in runs:
        assert result.returncode != 0, result.stdout
        assert "agronomist" in result.stderr
    assert "agronomist needs --target" in runs[0].stderr
    assert "agronomist needs --brief FILE" in runs[1].stderr
    assert "agronomist needs --brief FILE" in runs[2].stderr


def test_agronomist_refuses_decision(repo, brief_file):
    result = dispatch(
        repo, "agronomist", "--target", "topic-1", "--brief", str(brief_file), "--decision", "x"
    )
    assert result.returncode != 0
    assert "--decision" in result.stderr


def test_unknown_role_error_lists_agronomist(repo):
    result = dispatch(repo, "nobody")
    assert result.returncode != 0
    assert "tech-lead|agronomist" in result.stderr


def run_hook(name: str, event: dict, **env_overrides: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in git_env().items() if not k.startswith("AGENT_")}
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(HOOKS / name)],
        input=json.dumps(event),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_guard_limits_agronomist_to_docs_agronomy(repo, brief_file):
    lines = ok(dispatch(repo, "agronomist", "--target", "topic-1", "--brief", str(brief_file)))
    scope_lines = [line for line in lines if line.startswith(SCOPE_PREFIX)]
    assert len(scope_lines) == 1
    scope = scope_lines[0][len(SCOPE_PREFIX):]

    def write(path: str) -> int:
        event = {
            "tool_name": "Write",
            "tool_input": {"file_path": path, "content": "x"},
            "cwd": str(repo),
        }
        return run_hook(
            "pre_tool_use.py", event, AGENT_ROLE="agronomist", AGENT_FILES_SCOPE=scope
        ).returncode

    allowed = [
        str(repo / "docs/agronomy/topic-1.md"),
        str(repo / "docs/agronomy/sub/x.md"),
        f"{repo}/tasks/done/agronomist-topic-1.json",
    ]
    denied = [
        "docs/agronomy-other/x.md",
        "docs/architecture/relation-catalogue-review.md",
        "src/models/site_detection/relation_catalogue.py",
        ".agents/tasks.json",
        "docs/review/x.md",
        "CLAUDE.md",
    ]
    for path in allowed:
        assert write(path) == 0, path
    for path in denied:
        assert write(str(repo / path)) == 2, path


def test_stop_gate_skips_agronomist(tmp_path):
    root = tmp_path / "gate"
    (root / "scripts" / "agents").mkdir(parents=True)
    script = root / "scripts" / "agents" / "affected-tests.sh"
    script.write_text("#!/usr/bin/env bash\necho 'affected tests FAILED'\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    git(root, "init", "-q")
    event = {"cwd": str(root)}
    assert run_hook("stop_gate.py", event, AGENT_ROLE="worker").returncode == 2
    assert run_hook("stop_gate.py", event, AGENT_ROLE="agronomist").returncode == 0


def test_tech_lead_dry_run_is_unchanged(repo, brief_file):
    lines = ok(dispatch(repo, "tech-lead", "--target", "t", "--brief", str(brief_file)))
    done = f"{repo}/tasks/done/tech-lead-t.json"
    assert f"{SCOPE_PREFIX}docs/refactor/:{done}" in lines
    assert lines[-1] == (
        'When done, write {"agent":"tech-lead","status":"done","output":"docs/refactor/..."}'
        f" to {done}."
    )
    refused = dispatch(repo, "tech-lead", "--target", "t")
    assert refused.returncode != 0
    assert "tech-lead needs --brief FILE" in refused.stderr
