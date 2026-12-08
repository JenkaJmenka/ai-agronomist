# .agents/ — shared agent state (tracked in git)

| File | Who writes | What |
|---|---|---|
| `tasks.json` | architect (all fields); `dispatch.sh` on behalf of worker/verifier (`status`, `passes`, `attempts` only) — agents never edit it themselves (the PreToolUse hook blocks it) | The task plan |
| `progress.md` | orchestrator, append-only | One entry per session |
| `lessons.md` | orchestrator | One line per repeated mistake + the rule that prevents it |
| `rules/` | orchestrator | Rules every agent reads |
| `templates/` | orchestrator | Briefs rendered by `scripts/agents/tasktool.py render` |
| `evals/` | orchestrator | Closed tasks for replay |
| `runs.jsonl` | `scripts/agents/dispatch.sh` | One line per dispatch — **gitignored** |

Decisions go to `docs/architecture/ADR-xxx.md`, never to `progress.md`.
Done signals and verdicts stay in `tasks/done/` (gitignored, per machine).

## tasks.json schema

```json
{
  "version": 1,
  "goal": "one sentence",
  "tasks": [
    {
      "id": "T1",
      "title": "short imperative",
      "spec": "what and why, with file:line references",
      "acceptance": ["runnable check with expected outcome"],
      "files_scope": ["src/api/routes/x.py", "tests/api/"],
      "depends_on": [],
      "assignee": "backend-engineer",
      "assignee_model": "claude-sonnet-5-5",
      "status": "todo",
      "passes": false,
      "attempts": 0
    }
  ]
}
```

- `status`: `todo` → `in_progress` → `in_review` → `done` | `failed` | `escalated`.
- `passes` is set to `true` only by `dispatch.sh` after a verifier PASS.
- `attempts` counts verifier FAILs caused by the work. A verifier crash or a voided verdict sets `status: in_review` and spends no attempt: re-dispatch the verifier.
- A `files_scope` entry ending in `/` is a prefix; otherwise it is an exact path.

`scripts/agents/check-tasks.py` validates the schema and fails if any field other
than `status`, `passes`, `attempts` changed, or a task was added or removed,
unless `AGENT_ROLE=architect`. CI runs it on every PR.
