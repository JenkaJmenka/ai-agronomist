# Orchestration audit — Grovsen (ai-agronomist)

Status: APPROVED by Eugene 2026-12-08 — all rows, Claude agents only, default owners, evals included. Implemented in `chore/agent-orchestration-v2`; resulting model: `ORCHESTRATION.md`.
Measured on `origin/main` at `7b20f2e` (2026-12-07, merge of #206). Read-only: no repo file was changed.

## 0. Conflicts between the task prompt and CLAUDE.md

CLAUDE.md wins on each item. Eugene must decide.

| # | Prompt says | CLAUDE.md / repo says | Effect |
|---|---|---|---|
| C1 | Orchestrator writes `docs/agents/ORCHESTRATION_AUDIT.md` | Rule 1: orchestrator never writes docs. `docs/agents/` has no owner in the ownership table | This draft is outside the repo. An owner must be assigned before it is committed |
| C2 | Workers are Gemma via Ollama | All 8 agents are Claude (`claude-opus-4-6` / `claude-sonnet-4-6`). Gemma appears only in `docker/CLAUDE_CODE_USAGE.md` (stale) | Is Gemma still in the target model? |
| C3 | Workers may be "subagents" | Rule 2: never use the Task tool (it ignores agent model settings) | Verifier and workers must use Bash dispatch |
| C4 | Shared state in git (`.agents/`) | `tasks/` is gitignored (`.gitignore:96`); progress files live in `/home/claude/agent-progress/` | Needs a decision on what is tracked |
| C5 | Prompt edits `.claude/`, `.agents/`, `scripts/agents/`, `docs/agents/` | None of these paths has an owner. Orchestrator owns only `AGENT_MEMORY.md`, `CLAUDE.md`, `.gitignore` | Owners needed for Phase 2 |

## 1. Current flow

- **Plan:** orchestrator (Claude Code on Opus) reads `CLAUDE.md` (723 lines) and `AGENT_MEMORY.md` (8150 lines, 633 KB). The architect writes ADRs to `docs/architecture/`. No machine-readable task list.
- **Code:** domain agents (ml/backend/frontend/devops/qa/tech-lead) dispatched with `claude --print --dangerously-skip-permissions --system-prompt <agent body>` in the background.
- **Verify:** the agent self-reports `tests_passed:true` in `tasks/done/<agent>.json`. `code-reviewer` runs last. The orchestrator reproduces measurements by hand. CI full suite is the merge gate.
- **State between sessions:** `tasks/orchestrator_state.json` + `scripts/agent-watcher.sh` (polls done files, 2 h timeout, resumes the session). Long-term: `AGENT_MEMORY.md` and prose sections of `CLAUDE.md`.

## 2. Gap table

| Area | Current state | Gap | Proposed change | Risk | Effort |
|---|---|---|---|---|---|
| Roles | 8 agent files of 11–14 lines. All real rules are in CLAUDE.md, which opens with "You are the orchestrator". Dispatched agents in the repo also load CLAUDE.md (to confirm) | Workers can get orchestrator rules. No verifier role. `code-reviewer` has only Read/Glob, so it cannot write `docs/review/` or run tests | Add `verifier` (Read, Grep, Bash for tests; no Write). Move worker rules out of CLAUDE.md into the agent files. Fix code-reviewer tools | Low | S |
| Task state | Prose briefs; state file gitignored | No spec / acceptance / scope per task; state lost across machines | `.agents/tasks.json` + `scripts/agents/check-tasks.sh` (field-level guard) + `.agents/progress.md` | Med: one more file to keep current | M |
| Worker brief | Free-text brief inside the dispatch command | No `files_scope`, no stop condition, no output format in one place | `.agents/templates/worker-brief.md`; dispatch script fills it from `tasks.json` | Low | S |
| Verification | Self-reported `tests_passed:true` | Worker grades itself (see F1, F3) | Verifier gets spec + acceptance + `git diff` only; returns PASS/FAIL with command, output, file:line. Done signal becomes the verifier's | Low | M |
| Gates | `.claude/hooks/post-tool-use.sh` exists but is **not registered** in `.claude/settings.json` (no `hooks` key) and reads `$CLAUDE_FILE_PATH`, which hooks do not set. Husky gates `web/` only. Backend CI has no lint or type check | No deterministic gate on Python edits | Register PostToolUse (ruff format + ruff check on the edited file; biome for `web/`). SubagentStop/Stop: affected tests, < 60 s | Med: slow or flaky hooks block agents | M |
| Safety of dispatch | `--dangerously-skip-permissions` on every agent | Skips the `deny` list (Railway commands, `rm -rf`, `.env` reads) | Use `--permission-mode acceptEdits` + `--allowedTools`, or keep the flag and add a PreToolUse guard hook | Med | S |
| Retry / escalation | Rule 6: any failure stops and goes to Eugene | Compatible but coarse; no automatic retry with evidence | Max 2 retries with verifier FAIL evidence, then stronger model or escalate. Keeps rule 6 for everything else | Low | S |
| Lessons (ratchet) | Lessons are prose inside CLAUDE.md: ~250 lines of baseline history, ~200 lines of ownership history. Agents are told to read and update `AGENT_MEMORY.md`, which the ownership table reserves for the orchestrator | Rules are hard to find; CLAUDE.md grows; ownership rule broken by every agent body | `.agents/lessons.md` (one line per rule). Move history to `docs/agents/history.md`. Remove "Update AGENT_MEMORY.md" from agent bodies | Low | M |
| Baseline upkeep | Test baseline edited by hand (15 baseline commits since 2026-11-01) | Toil; #86 and #106 landed without updating it | CI writes the baseline as a job summary/artifact; CLAUDE.md links to it | Low | S |
| Observability | `tasks/watcher.log` only | No per-dispatch data; no success rate per model | `.agents/runs.jsonl` (gitignored) + `scripts/agents/report.sh` | Low | S |
| Evals | None | Orchestration changes cannot be measured | 10–15 closed tasks from #80–#206 into `.agents/evals/` + replay command | Med: replays cost tokens | L |
| Model IDs | `claude-opus-4-6`, `claude-sonnet-4-6` | Possibly behind current models | Eugene decides; one-line change per agent | Low | S |
| Skills | `.claude/skills/automated-testing.md` and `code-review.md` are flat files | Claude Code loads skills only as `<name>/SKILL.md` folders | Move into folders or delete | Low | S |

## 3. Failure patterns seen (evidence)

| # | Pattern | Evidence |
|---|---|---|
| F1 | "Green" reports with a red test | A failing assertion in `tests/workers/` hid for four commits while three reports called the branch green (CLAUDE.md, merge-gate section) |
| F2 | Agents misreport what they changed | 2026-10-07: two agents wrote `AGENT_MEMORY.md` and omitted it; one gave a wrong line count (CLAUDE.md, reporting rules) |
| F3 | Vacuous tests pass | #86 (`9b95bba`) deterministic LSTM tests, then follow-ups #87 (`55dc174`) and #88 (`c59f73d`) to make them non-empty |
| F4 | Stale numbers in briefs | Task 4 (2026-10-14) briefed `3432/18/5/0`, actual `3639/22/4/0`. #86 and #106 (`b44f271`) landed without updating the baseline |
| F5 | Wrong interpreter → false "pre-existing failure" | Migration tests excluded twice under system `python3` (CLAUDE.md, venv section) |
| F6 | Agents stall or die silently | Three agents stalled on backgrounded runs (Task 3); two lost to restarts and one dead for 7 h (2026-11-28) |
| F7 | Scope gaps stall agents | ~9 ownership rows added after an agent stopped: 2026-10-05, 10-06, 10-10 (×3), 10-16, 10-17 (×2), 10-30, 11-10 |
| F8 | Gate bypass | Six commits with `--no-verify` when the husky hook failed in worktrees (CLAUDE.md, `.husky/` row) |
| F9 | Orchestrator's own measurement wrong | Phantom co2 episode from a harness that skipped pipeline setup (CLAUDE.md, reporting rules) |

F1, F3 and F5 are the case for a fresh-context verifier. F7 is the case for `files_scope` per task. F8 is the case for hooks that cannot be skipped by a judgement call.

## 4. Open questions for Eugene

1. **Gemma (C2):** keep Gemma/Ollama workers in the target model, or Claude agents only? If Gemma stays, which tasks go to it?
2. **Owners (C1, C5):** who owns `.claude/`, `.agents/`, `scripts/agents/`, `docs/agents/`? Proposal: orchestrator owns `.agents/tasks.json` rules and `.claude/agents/`; devops-lead owns hooks and `scripts/agents/`.
3. **State in git (C4):** track `.agents/tasks.json`, `progress.md`, `lessons.md`; keep `runs.jsonl` and done signals gitignored. OK?
4. **AGENT_MEMORY.md:** freeze it as history and stop agent writes to it?
5. **Dispatch permissions:** replace `--dangerously-skip-permissions`?
6. **Model IDs:** update the agent models now, or a separate task?
7. **Evals (2.8):** include in this task or later?
