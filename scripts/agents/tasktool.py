#!/usr/bin/env python3
"""Task-state tool for the agent orchestration (stdlib only).

Subcommands:
  check  [--base REF]           validate .agents/tasks.json and its field rules
  show   TASK_ID [FIELD]        print a task (JSON) or one field
  update TASK_ID KEY=VALUE...   change status / passes / attempts only
  render worker|verifier TASK_ID --worktree P --branch B --done-file F
         [--attempt N] [--model M] [--evidence FILE] [--base REF]
                                print a brief rendered from .agents/templates/

Field rule: only AGENT_ROLE=architect may add or remove tasks or change any
field other than status, passes, attempts. `check` compares the working copy
against --base (default: origin/main, falling back to HEAD).
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import tempfile
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# AGENT_TASKS_FILE points the tool at another task file (eval replays use it).
TASKS_PATH = Path(os.environ.get("AGENT_TASKS_FILE") or REPO_ROOT / ".agents" / "tasks.json")
TEMPLATES_DIR = REPO_ROOT / ".agents" / "templates"
TASKS_REL = ".agents/tasks.json"

MUTABLE_FIELDS = frozenset({"status", "passes", "attempts"})
REQUIRED_FIELDS = {
    "id": str,
    "title": str,
    "spec": str,
    "acceptance": list,
    "files_scope": list,
    "depends_on": list,
    "assignee": str,
    "assignee_model": str,
    "status": str,
    "passes": bool,
    "attempts": int,
}
STATUSES = frozenset(
    {"todo", "in_progress", "in_review", "done", "failed", "escalated"}
)
ARCHITECT_ROLE = "architect"


def fail(message: str) -> None:
    print(f"tasktool: {message}", file=sys.stderr)
    sys.exit(1)


def load_tasks(path: Path = TASKS_PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        fail(f"cannot read {path}: {error}")
    raise AssertionError("unreachable")


def save_tasks(document: dict) -> None:
    """Write atomically, so a concurrent reader never sees half a file."""
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    handle, temporary = tempfile.mkstemp(dir=TASKS_PATH.parent, prefix=".tasks.", suffix=".tmp")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temporary, TASKS_PATH)


@contextlib.contextmanager
def tasks_lock():
    """Serialize read-modify-write between parallel dispatch jobs."""
    lock_path = TASKS_PATH.parent / ".tasks.lock"
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def find_task(document: dict, task_id: str) -> dict:
    for task in document.get("tasks", []):
        if task.get("id") == task_id:
            return task
    fail(f"no task with id {task_id!r} in {TASKS_REL}")
    raise AssertionError("unreachable")


def schema_errors(document: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(document.get("tasks"), list):
        return ["top-level 'tasks' must be a list"]
    seen_ids: set[str] = set()
    all_ids = {t.get("id") for t in document["tasks"] if isinstance(t, dict)}
    for index, task in enumerate(document["tasks"]):
        label = f"tasks[{index}]"
        if not isinstance(task, dict):
            errors.append(f"{label} is not an object")
            continue
        for field, expected_type in REQUIRED_FIELDS.items():
            if field not in task:
                errors.append(f"{label} is missing '{field}'")
            elif not isinstance(task[field], expected_type) or (
                expected_type is int and isinstance(task[field], bool)
            ):
                errors.append(f"{label}.{field} must be {expected_type.__name__}")
        task_id = task.get("id")
        if task_id in seen_ids:
            errors.append(f"duplicate task id {task_id!r}")
        seen_ids.add(task_id)
        if task.get("status") not in STATUSES:
            errors.append(f"{label}.status {task.get('status')!r} not in {sorted(STATUSES)}")
        if isinstance(task.get("files_scope"), list) and not task["files_scope"]:
            errors.append(f"{label}.files_scope must not be empty")
        if isinstance(task.get("acceptance"), list) and not task["acceptance"]:
            errors.append(f"{label}.acceptance must not be empty")
        for dependency in task.get("depends_on", []) or []:
            if dependency not in all_ids:
                errors.append(f"{label}.depends_on names unknown task {dependency!r}")
        if task.get("passes") is True and task.get("status") != "done":
            errors.append(f"{label}: passes=true requires status 'done'")
    return errors


def base_document(base_ref: str | None) -> dict | None:
    refs = [base_ref] if base_ref else ["origin/main", "HEAD"]
    for ref in refs:
        result = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "show", f"{ref}:{TASKS_REL}"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                return None  # a broken base never blocks a fix
    return None  # file is new: every task counts as added


def field_rule_errors(base: dict | None, current: dict) -> list[str]:
    base_tasks = {t["id"]: t for t in (base or {}).get("tasks", []) if "id" in t}
    current_tasks = {t["id"]: t for t in current.get("tasks", []) if "id" in t}
    errors: list[str] = []
    for task_id in sorted(set(current_tasks) - set(base_tasks)):
        errors.append(f"task {task_id} was added")
    for task_id in sorted(set(base_tasks) - set(current_tasks)):
        errors.append(f"task {task_id} was removed")
    for task_id in sorted(set(base_tasks) & set(current_tasks)):
        before, after = base_tasks[task_id], current_tasks[task_id]
        for field in sorted(set(before) | set(after)):
            if field in MUTABLE_FIELDS:
                continue
            if before.get(field) != after.get(field):
                errors.append(f"task {task_id}: field '{field}' changed")
    if (base or {}).get("goal", "") != current.get("goal", "") and base is not None:
        errors.append("top-level 'goal' changed")
    return errors


def command_check(args: argparse.Namespace) -> None:
    document = load_tasks()
    errors = schema_errors(document)
    role = os.environ.get("AGENT_ROLE", "")
    if role != ARCHITECT_ROLE:
        errors += [
            f"{message} (only the architect may do this; AGENT_ROLE={role or 'unset'})"
            for message in field_rule_errors(base_document(args.base), document)
        ]
    if errors:
        for message in errors:
            print(f"check-tasks: FAIL {message}", file=sys.stderr)
        sys.exit(1)
    print(f"check-tasks: OK ({len(document['tasks'])} tasks)")


def command_show(args: argparse.Namespace) -> None:
    task = find_task(load_tasks(), args.task_id)
    if args.field:
        value = task.get(args.field)
        print(value if isinstance(value, str) else json.dumps(value))
    else:
        print(json.dumps(task, indent=2, ensure_ascii=False))


def parse_value(key: str, raw: str):
    if key == "passes":
        if raw not in ("true", "false"):
            fail("passes must be true or false")
        return raw == "true"
    if key == "attempts":
        if raw == "+1":
            return "+1"
        if not raw.isdigit():
            fail("attempts must be a non-negative integer or +1")
        return int(raw)
    if key == "status" and raw not in STATUSES:
        fail(f"status must be one of {sorted(STATUSES)}")
    return raw


def command_update(args: argparse.Namespace) -> None:
    with tasks_lock():
        document = load_tasks()
        task = find_task(document, args.task_id)
        for assignment in args.assignments:
            key, separator, raw = assignment.partition("=")
            if not separator or key not in MUTABLE_FIELDS:
                fail(f"only {sorted(MUTABLE_FIELDS)} can be updated, got {assignment!r}")
            value = parse_value(key, raw)
            task[key] = task.get("attempts", 0) + 1 if value == "+1" else value
        errors = schema_errors(document)
        if errors:
            fail("; ".join(errors))
        save_tasks(document)
    print(f"{args.task_id}: " + ", ".join(f"{k}={task[k]}" for k in sorted(MUTABLE_FIELDS)))


def bullet_list(items: list[str]) -> str:
    return "\n".join(f"- `{item}`" if " " not in item else f"- {item}" for item in items) or "- (none)"


def command_render(args: argparse.Namespace) -> None:
    task = find_task(load_tasks(), args.task_id)
    template = (TEMPLATES_DIR / f"{args.kind}-brief.md").read_text(encoding="utf-8")
    evidence = ""
    if args.evidence:
        evidence_text = Path(args.evidence).read_text(encoding="utf-8")
        evidence = (
            "\n## Previous verifier FAIL — fix exactly this\n```json\n"
            + evidence_text.strip()
            + "\n```\n"
        )
    context_files = task.get("context_files") or []
    values = {
        "id": task["id"],
        "title": task["title"],
        "assignee": task["assignee"],
        "model": args.model or task["assignee_model"],
        "attempt": str(args.attempt),
        "worktree": args.worktree,
        "branch": args.branch,
        "spec": task["spec"],
        "context_files": "\n".join(f"- `{path}`" for path in context_files),
        "files_scope": bullet_list(task["files_scope"]),
        "acceptance": "\n".join(f"{n}. {item}" for n, item in enumerate(task["acceptance"], 1)),
        "retry_evidence": evidence,
        "done_file": args.done_file,
        "main": str(REPO_ROOT),
        "base": args.base or task.get("base_ref") or "origin/main",
    }
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    print(template)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check")
    check.add_argument("--base", default=None)
    check.set_defaults(func=command_check)

    show = sub.add_parser("show")
    show.add_argument("task_id")
    show.add_argument("field", nargs="?")
    show.set_defaults(func=command_show)

    update = sub.add_parser("update")
    update.add_argument("task_id")
    update.add_argument("assignments", nargs="+")
    update.set_defaults(func=command_update)

    render = sub.add_parser("render")
    render.add_argument("kind", choices=["worker", "verifier"])
    render.add_argument("task_id")
    render.add_argument("--worktree", required=True)
    render.add_argument("--branch", required=True)
    render.add_argument("--done-file", required=True)
    render.add_argument("--attempt", type=int, default=0)
    render.add_argument("--model", default=None)
    render.add_argument("--evidence", default=None)
    render.add_argument("--base", default=None, help="diff base for {{base}} (dispatch.sh passes its effective base ref)")
    render.set_defaults(func=command_render)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
