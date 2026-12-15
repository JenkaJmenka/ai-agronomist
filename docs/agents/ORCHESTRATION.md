# Agent orchestration model (v2)

Approved by Eugene 2026-12-08. Audit and gap table: `ORCHESTRATION_AUDIT.md`.
Short rules for the orchestrator: `CLAUDE.md`. Rules every agent reads:
`.agents/rules/`.

```
Eugene (goal, approval)
  -> Orchestrator (Claude Code, Opus): plans, dispatches, never codes
       -> Architect (Opus): ADR + .agents/tasks.json
       -> Worker (domain agent, Claude): one task, one worktree, one files_scope
       -> Verifier (Opus, fresh context): spec + acceptance + diff -> PASS/FAIL
  -> Deterministic gates: PreToolUse guard, PostToolUse lint, Stop affected tests
  -> Code reviewer -> PR -> CI full suite -> Eugene merges -> main -> Railway
Shared state in git: .agents/tasks.json, progress.md, lessons.md, ADRs
```

## Roles

| Role | Agent file | Reads | Writes | Decides |
|---|---|---|---|---|
| Orchestrator | `CLAUDE.md` | everything | `CLAUDE.md`, `.agents/` (not task content), `docs/agents/`, `.claude/agents/`, `.claude/settings.json` | what to dispatch next |
| Architect | `.claude/agents/architect.md` | goal, code, ADRs | `docs/architecture/`, `.agents/tasks.json` | design, task split, acceptance |
| Worker | domain agent files | its brief | its `files_scope` only | how to implement |
| Verifier | `.claude/agents/verifier.md` | spec, acceptance, diff | its verdict file only | PASS / FAIL |
| Code reviewer | `.claude/agents/code-reviewer.md` | branch diff, guardrails | `docs/review/` | PASS / NOTES / NEEDS FIXES |
| Tech lead | `.claude/agents/tech-lead.md` | working code | `docs/refactor/` | refactor proposals |
| Agronomist | `.claude/agents/agronomist.md` | brief, episodes, catalogue, ADRs | `docs/agronomy/` | fault / normal / unclear per item (AI review, never a human agronomist) |

The verifier never sees the worker's report or reasoning. This is the fix for
three past failure modes: "green" reports with red tests, vacuous tests, and
the wrong interpreter (see `ORCHESTRATION_AUDIT.md` §3).

## Dispatch

`scripts/agents/dispatch.sh` is the only dispatch path. It:

1. renders the brief from `.agents/templates/` and the task in `tasks.json`
   (goal, read-first files, `files_scope`, acceptance, commands, output format,
   stop condition, "if blocked, stop and report");
2. creates the worktree `.claude/worktrees/<id>` on branch `agent/<id>` from
   `origin/main` (or the task's `base_ref`);
3. runs `claude --print` in the background with the agent's model and tool
   list, `--permission-mode acceptEdits` (never a permission bypass), the
   agent file as appended system prompt, hooks from the main checkout, and
   `AGENT_ROLE` / `AGENT_FILES_SCOPE` in the environment;
4. always leaves a done file `tasks/done/<role>-<id>.json`, even on a crash;
5. voids a verifier verdict if the verifier changed the worktree;
6. updates `status` / `passes` / `attempts` and appends to `.agents/runs.jsonl`.

`--dry-run` prints everything without running an agent.

## Task state

`.agents/tasks.json` — schema and status flow in `.agents/README.md`.
Only the architect adds, removes or edits tasks; dispatch scripts change
`status`, `passes`, `attempts` on behalf of workers and verifiers.
`scripts/agents/check-tasks.py` enforces this locally and in CI
(`agent-orchestration.yml`); a plan commit carries the trailer
`agent-role: architect`.

## Gates

| Gate | Where | What | Blocks |
|---|---|---|---|
| PreToolUse | `.claude/hooks/pre_tool_use.py` | Railway mutations, `rm -rf` outside /tmp, `--no-verify`, `.env` access, permission bypass, force-push (agents), git writes (verifier), task-state writes and orchestrator files (agents), `files_scope` | the tool call |
| PostToolUse | `.claude/hooks/post_tool_use.py` | ruff bug rules (E9, F63, F7, F82) on edited Python, new findings only (`ruff-new.py`); `biome check --write` on edited `web/` files | feedback to the agent |
| Stop / SubagentStop | `.claude/hooks/stop_gate.py` | `affected-tests.sh --budget 60`: mapped pytest files; biome + `tsc` for `web/` | finishing while red (warns on budget overrun) |
| Verifier | agent | acceptance criteria, `affected-tests.sh --full` (+ `tests/parity` when scoring changed), scope, vacuous tests | `passes: true` |
| CI | `backend-tests.yml`, `postgres-tests.yml`, `web-ci.yml`, `openapi-drift.yml`, `agent-orchestration.yml` | full suite, tasks.json rules, new ruff findings on changed files | merge |

The Stop gate runs for dispatched workers and for interactive sessions with
uncommitted changes. Python is not auto-formatted: the repo is not
ruff-formatted, and reformatting whole files would hide the real change.

## Retry and escalation

| Verifier FAILs | Next step (enforced by `dispatch.sh`) |
|---|---|
| 0 | first run (a dependency must have passed and be merged into `origin/main`) |
| 1 | retry on the same model, brief carries the FAIL evidence |
| — | verifier crash or voided verdict: no attempt spent; re-dispatch the verifier |
| 2 | one more run only with `--model <stronger>`; otherwise escalate |
| 3 | `status: escalated`; the orchestrator reports to Eugene and does not fix |

## Ratchet

`scripts/agents/report.sh` lists any verifier `failure_type` seen twice. For
each, the orchestrator adds one line to `.agents/lessons.md` (rule + where it is
enforced), or better, a hook or a sharper agent description. `CLAUDE.md` stays
short; history goes to `docs/agents/history.md`.

## Observability

One JSON line per dispatch in `.agents/runs.jsonl` (gitignored): timestamp,
task, role, agent, model, attempt, duration, turns, tokens, cost, result,
failure type. `scripts/agents/report.sh` prints success rate per model and per
role, average retries, first-pass rate, ratchet candidates and token totals.

## Evals

`.agents/evals/cases/` holds 11 merged PRs as tasks with held-out reference
tests. `scripts/agents/eval-replay.sh <id|all>` replays them with the current
orchestration. Watch `false_pass` (verifier PASS, reference tests red) — it
should be 0. Re-run after changing agents, templates, hooks or dispatch.

## Running in a Claude Code cloud session

The host session's own login is not available to child `claude` processes.
Give the environment a credential once, in its settings (never in chat):

1. On your machine: `claude setup-token` (uses your subscription), or create an
   API key in the Console (API billing).
2. In the cloud environment's settings, add the environment variable
   `CLAUDE_CODE_OAUTH_TOKEN=<token>` (or `ANTHROPIC_API_KEY=<key>`).
3. Start a new session in that environment. `claude auth status` should show
   `"loggedIn": true`; `dispatch.sh` refuses to start an agent until it does.

## Known limits

- The Stop gate needs the main checkout's `venv/`; without it a Python change
  fails closed with a message saying how to create it.
- An eval worktree on an old base still loads that commit's `CLAUDE.md`; the
  hooks, briefs and rules come from the main checkout.
- Bash writes (e.g. `sed -i`) are not stopped by the `files_scope` hook; the
  verifier's scope check catches them.
- `check-tasks` in CI recognises architect commits by trailer; a squash merge
  must keep the trailer in its message.
