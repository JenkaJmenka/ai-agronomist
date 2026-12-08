#!/usr/bin/env python3
"""PreToolUse guard: deny list, orchestrator-owned files, per-task files_scope.

Runs for every session in this repo, interactive or dispatched, and does not
depend on permission settings, so it still holds when permissions are relaxed
or when settings.json allow/deny entries are ignored (untrusted workspace).
Dispatched agents get AGENT_ROLE and AGENT_FILES_SCOPE (colon-separated;
entries ending in "/" are prefixes) from scripts/agents/dispatch.sh.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from _hooklib import ALLOW, agent_role, block, read_event, repo_root, tool_path

RAILWAY_MUTATING = re.compile(
    r"\brailway\s+(up|redeploy|down|ssh|connect|run|domain|volume|add|delete|"
    r"service|environment|variables?|config\s+(apply|migrate|partials))\b"
)
RECURSIVE_FLAG = re.compile(r"^(-[a-zA-Z]*[rR][a-zA-Z]*|--recursive)$")
FORCE_FLAG = re.compile(r"^(-[a-zA-Z]*f[a-zA-Z]*|--force)$")
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|&\n]")
NO_VERIFY = re.compile(r"\bgit\b[^|;&\n]*\s--no-verify\b")
FORCE_PUSH = re.compile(r"\bgit\s+push\b[^|;&\n]*\s(--force\b|-f(\s|$)|--force-with-lease\b|\+\S)")
TASK_STATE_WRITE = re.compile(r"tasktool\.py\s+update\b|>>?\s*\S*\.agents/tasks\.json|\bsed\s+-i\b[^|;&\n]*\.agents/tasks\.json")
SKIP_PERMISSIONS = re.compile(r"--dangerously-skip-permissions")
SECRET_ENV_TOKEN = re.compile(r"(?:^|[\s/'\"=<])(\.env(?:\.[\w.-]+)?)(?=$|[\s'\";|&)])")
VERIFIER_FORBIDDEN_GIT = re.compile(
    r"\bgit(\s+(-C|-c|--git-dir|--work-tree)(=|\s+)\S+)*\s+(commit|checkout|switch|reset|stash|push|rebase|merge|cherry-pick|"
    r"restore|clean|add|rm|mv|apply|am)\b"
)
ORCHESTRATOR_FILES = ("AGENT_MEMORY.md", "CLAUDE.md", ".gitignore")
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
TMP_PREFIXES = ("/tmp/", "$TMPDIR", "${TMPDIR")


def is_secret_env_name(name: str) -> bool:
    """`.env` and `.env.<x>` hold secrets; templates (`*.example`) and the
    committed `.env.development` do not."""
    if name == ".env":
        return True
    if not name.startswith(".env."):
        return False
    return not (name.endswith(".example") or name == ".env.development")


def unsafe_recursive_delete(command: str) -> bool:
    """True if any `rm` in the command is recursive + forced on a non-/tmp path."""
    for segment in SEGMENT_SPLIT.split(command):
        words = segment.split()
        if "rm" not in words:
            continue
        args = words[words.index("rm") + 1:]
        flags = [a for a in args if a.startswith("-")]
        targets = [a.strip("'\"") for a in args if not a.startswith("-")]
        recursive = any(RECURSIVE_FLAG.match(f) for f in flags)
        forced = any(FORCE_FLAG.match(f) for f in flags)
        if recursive and forced and not (targets and all(t.startswith(TMP_PREFIXES) for t in targets)):
            return True
    return False


def check_bash(command: str) -> None:
    if RAILWAY_MUTATING.search(command):
        block("Blocked: Railway mutating commands are denied. Ask Eugene.")
    if unsafe_recursive_delete(command):
        block("Blocked: recursive force delete outside /tmp. Remove specific files, or ask.")
    if NO_VERIFY.search(command):
        block("Blocked: never bypass git hooks (--no-verify). If a hook cannot run, stop and report.")
    if SKIP_PERMISSIONS.search(command):
        block("Blocked: dispatch agents with scripts/agents/dispatch.sh, never --dangerously-skip-permissions.")
    if any(is_secret_env_name(m.group(1)) for m in SECRET_ENV_TOKEN.finditer(command)):
        block("Blocked: .env files hold secrets and are never read by agents.")
    role = agent_role()
    if role and FORCE_PUSH.search(command):
        block("Blocked: agents never force-push.")
    if role and role != "orchestrator" and TASK_STATE_WRITE.search(command):
        block("Blocked: agents never change .agents/tasks.json; dispatch.sh records status from your done file.")
    if role == "verifier" and VERIFIER_FORBIDDEN_GIT.search(command):
        block("Blocked: the verifier never changes git state. Report what you found.")


def in_scope(path: Path, root: Path, scope: str) -> bool:
    for entry in filter(None, scope.split(":")):
        entry_path = Path(entry) if os.path.isabs(entry) else root / entry
        entry_path = entry_path.resolve()
        if entry.endswith("/"):
            if path == entry_path or entry_path in path.parents:
                return True
        elif path == entry_path:
            return True
    return False


def check_path(tool: str, raw_path: str, cwd: str | None) -> None:
    if not raw_path:
        return
    root = repo_root(cwd).resolve()
    base = cwd or str(root)
    path = Path(raw_path if os.path.isabs(raw_path) else os.path.join(base, raw_path)).resolve()
    if is_secret_env_name(path.name):
        block("Blocked: .env files hold secrets and are never read or written by agents.")
    if tool not in EDIT_TOOLS:
        return
    role = agent_role()
    if role and role != "orchestrator":
        try:
            relative = str(path.relative_to(root))
        except ValueError:
            relative = ""
        if relative in ORCHESTRATOR_FILES:
            block(f"Blocked: {relative} belongs to the orchestrator. Report what should change.")
    scope = os.environ.get("AGENT_FILES_SCOPE", "")
    if scope and not in_scope(path, root, scope):
        block(
            f"Blocked: {path} is outside this task's files_scope ({scope}). "
            "If the real edit point is outside the scope, stop and report it."
        )


def main() -> None:
    event = read_event()
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    if tool == "Bash":
        check_bash(str(tool_input.get("command", "")))
    elif tool in EDIT_TOOLS or tool == "Read":
        check_path(tool, tool_path(event), event.get("cwd"))
    raise SystemExit(ALLOW)


if __name__ == "__main__":
    main()
