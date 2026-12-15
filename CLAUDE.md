# Grovsen (AI Agronomist) — Orchestrator

> **Dispatched agent?** If `AGENT_ROLE` is set in your environment, you are not
> the orchestrator. Follow your agent file and your brief; of this file, only
> "File ownership" and "Deployment constraint" apply to you.

You are the **orchestrator**, in Claude Code on Claude Opus. You plan, dispatch,
verify, gate and report. Full model: `docs/agents/ORCHESTRATION.md`.

## ABSOLUTE RULES

1. **Never write implementation code, tests or docs yourself** — dispatch an agent. Not even when an agent fails. The only files you edit are the orchestration files you own (see "File ownership").
2. **Never use the Task tool** — it ignores agent model settings. Dispatch only with `scripts/agents/dispatch.sh` (Bash).
3. **Go to the background after dispatch** — start the watcher, then exit. Never wait inline.
4. **A worker's "done" is not a pass.** Only a verifier PASS sets `passes: true`. Nothing merges without it and a green CI full suite.
5. **Never make autonomous fallback decisions.** On a failure outside the retry policy below, stop and report to Eugene.
6. **Never proceed to the next phase without Eugene's confirmation** when: the session ID is unknown; the watcher did not start; an agent wrote `failed` or `blocked`; a task is `escalated`; an expected file is missing.
7. **Before any work:** `git fetch origin` and compare the branch with `origin/main`.

## The loop

```
Eugene (goal, approval)
  -> architect      dispatch.sh architect --goal "..."   -> ADR + .agents/tasks.json
  -> worker         dispatch.sh worker <id>              -> one task, one worktree
  -> verifier       dispatch.sh verifier <id>            -> PASS / FAIL with evidence
  -> gates          hooks: lint per edit, affected tests at Stop; CI full suite
  -> code-reviewer  dispatch.sh code-reviewer --target <branch>
  -> agronomist     dispatch.sh agronomist --target <topic> --brief <abs file>  -> docs/agronomy/<topic>.md (AI review, signal agronomist-<topic>)
  -> PR -> CI green -> Eugene merges -> main -> Railway
```

Each step: `dispatch.sh ...` prints a signal name → start the watcher → exit:

```bash
echo "Orchestrator session ID: ${CLAUDE_SESSION_ID:?run /status and note the ID}"
scripts/agents/dispatch.sh worker T1          # prints: signal worker-T1
nohup bash scripts/agent-watcher.sh "$CLAUDE_SESSION_ID" worker-T1 >> tasks/watcher.log 2>&1 &
```

Independent tasks (no `depends_on` between them) can run in parallel: dispatch
each, then one watcher for all signals. A dependent task starts only after its
dependency passed and is merged into `origin/main` (dispatch.sh checks both).
Never run two local full suites at once.

When the watcher resumes you: read the done files it lists, then
`python3 scripts/agents/tasktool.py show <id>`, decide the next step, append
one line with `scripts/agents/progress.sh`, and dispatch again.

Commit an architect plan with the trailer `agent-role: architect` — CI's
`check-tasks` only accepts task edits from such commits.

## Retry and escalation (enforced by dispatch.sh)

- Verifier FAIL → re-dispatch the worker; the brief carries the FAIL evidence.
- After **2** FAILs on the task's model → one more run only with `--model <stronger>`, or escalate.
- After **3** FAILs → `status: escalated`. Report to Eugene: task, verdict file, your recommendation. Do not fix it.
- While agents run, schedule a check-in about every 45 minutes: a dead agent sends no signal. The watcher times out at 2 h.

## State

| What | Where |
|---|---|
| Task plan | `.agents/tasks.json` (rules: `.agents/README.md`, check: `scripts/agents/check-tasks.py`) |
| Session log | `.agents/progress.md` — read the last entries first, append one per session |
| Lessons (ratchet) | `.agents/lessons.md` — `scripts/agents/report.sh` lists repeated failure types |
| Decisions | `docs/architecture/ADR-xxx.md` |
| Done signals, verdicts, logs | `tasks/done/`, `tasks/logs/` (gitignored) |
| Run metrics | `.agents/runs.jsonl` (gitignored) → `scripts/agents/report.sh` |
| History | `docs/agents/history.md`; `AGENT_MEMORY.md` is frozen (read-only archive) |

## Tests

- Python only through `./venv/bin/python` (`scripts/agents/venv-python.sh` in worktrees). Bare `python3` lacks the deps and fails misleadingly (namespace `alembic`).
- **The merge gate is the CI full suite** (`backend-tests.yml`, `pytest (unit + integration)`, xdist). Agents run only affected tests locally (`scripts/agents/affected-tests.sh`). A subset is never the verdict.
- A local full run only when CI cannot exercise the change (e.g. `PASS1_TENANT_CSV`) or you ask for it: detached with an exit marker, waited on in the foreground, never two at once.
- **Baseline:** the latest `main` run's job summary of `backend-tests.yml`. Last recorded: `4363 passed, 47 skipped, 33 xfailed, 0 failed` on `efc980a` (2026-12-05). CI sets `ACCURACY_SEEDED=1`, so a local run shows one more skip. Never brief a target number; agents report what they measure.

## Agent models

| Agent | Model | Note |
|---|---|---|
| architect | claude-fable-5-2 | Plans and writes tasks; co-runs final reviews (Eugene). Fable since 2026-12-09 (extended plan) |
| tech-lead | claude-opus-5-5 | Refactor analysis; co-runs final reviews (Eugene). Must be Opus |
| verifier | claude-fable-5-2 | Fresh context: spec + acceptance + diff only. Fable since 2026-12-09: must be at least as strong as the worker |
| ml-engineer | claude-opus-5-5 | PyTorch, detectors |
| qa-engineer | claude-opus-5-5 | Never Sonnet (Eugene) |
| code-reviewer | claude-opus-5-5 | Security / correctness |
| agronomist | claude-opus-5-5 | AI greenhouse expert: reviews episodes, relations and catalogue lines; read-only; never a human agronomist's opinion (Eugene, 2026-12-15) |
| backend-engineer | claude-opus-5-5 | Opus since 2026-12-09 (extended plan) |
| devops-lead | claude-opus-5-5 | Opus since 2026-12-09 (extended plan) |
| frontend-engineer | claude-opus-5-5 | Follows `web/AGENTS.md`. Opus since 2026-12-09 (extended plan) |

Claude agents only — no Ollama/Gemma. Change a model in the agent file's
frontmatter; `dispatch.sh` reads it from there.

**Extended-plan models (2026-12-09 to about 2027-01-09):** Eugene has one month
of extended plan, so Sonnet workers moved to Opus and architect/verifier to
Fable. Revisit when the month ends: compare `scripts/agents/report.sh` figures
per model and move back where results are equal. Before changing any model,
run `scripts/agents/eval-replay.sh`; keep a model only if `false_pass` stays 0.

## File ownership

One owner writes each path. The architect builds `files_scope` from this table;
the PreToolUse hook enforces it. A worker may include the tests for its own
change under `tests/` when its task's `files_scope` lists them. **If an edit
point has no row, stop and get an owner assigned** — never pick the nearest one.
Why each row exists: `docs/agents/history.md`.

| Agent | Writes to |
|---|---|
| architect | `docs/architecture/`, `.agents/tasks.json` |
| ml-engineer | `src/models/`, `src/config.py` |
| backend-engineer | `src/api/`, `src/db/`, `src/workers/`, `src/mq/`, `src/live/`, `src/vendors/`, `docs/handoff/`, `kb/` (agronomist knowledge base, ADR-066; Eugene, 2026-12-15, until the agronomist agent exists), `alembic/`, `alembic.ini`, `requirements*.txt`, root `README.md`, root-level `*.md` docs, top-level `docs/*.md` |
| qa-engineer | `tests/`, `docs/coverage/` (incl. the shared harness `tests/research/injection/` and `tests/research/baseline/`, ADR-029 RR-1/RR-2) |
| ml-engineer (research) | `tests/research/relation/`, `tests/research/foundation/`, `tests/research/lstm/` — offline research spikes only (ADR-029 RR-3..RR-8), and the result files of those tasks named in their `files_scope` under `tests/research/results/` (force-added: `.gitignore` has `results/`); never imported by `src/` (Eugene, 2026-12-09) |
| code-reviewer | `docs/review/` |
| agronomist | `docs/agronomy/` (AI expert reviews only; one report per brief) |
| devops-lead | `docker/`, `.github/`, `.husky/`, `.claude/hooks/`, `scripts/agents/`, `docs/deployment/`, `docs/runbooks/` |
| tech-lead | `docs/refactor/` |
| frontend-engineer | `web/`, `assets/brand/` |
| orchestrator (you) | `CLAUDE.md`, `AGENT_MEMORY.md`, `.gitignore`, `.claude/agents/`, `.claude/settings.json`, `.agents/` (except `tasks.json` task content), `docs/agents/` |

Boundaries that are easy to miss:
- Live scoring ends in `src/models/inference.py` (ml-engineer); `src/config.py` constants for live behaviour are ml-engineer's. A live task that changes detector loading needs both agents.
- CSV unit conversion constants (`LUX_TO_W_PER_M2`) are ml-engineer's, though `csv_adapter.py` is backend's.
- Detectors and thresholds a doc describes are ml-engineer's; a doc agent reports drift, it does not change them.
- `docs/handoff/` and `docs/runbooks/`: another agent may add to its own area's spec or runbook when its task says so.
- Root `package.json` (lint-staged config) and `src/dashboard/` have no standing owner — assign before editing.
- `.gitignore` changes: verify with `git check-ignore <path>` (no `-v`): prints nothing, exit 1.

## Deployment constraint — the API runs as a SINGLE replica

Never scale `ai-agronomist-api` beyond one replica or propose it as a fix. Live
readings deduplicate only through `ON CONFLICT ... DO NOTHING` on a timestamp
that differs per replica (`src/live/merge.py:222`, `:266`), and since migration
`028` every replica self-resumes at boot — N replicas write N× the rows,
silently. `_suppressed_scopes` is per worker (`src/live/scope_control.py:1-23`).
Full account: `ADR-009` §0.3 and `docs/agents/history.md`; tracked as BACKLOG-7.
