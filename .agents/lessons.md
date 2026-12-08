# Lessons (ratchet)

One line per repeated mistake: the rule that prevents it, and where the rule is
enforced. Add a line when the verifier reports the same `failure_type` twice
(`scripts/agents/report.sh` lists candidates). Prefer a hook or script over a
line here. Full history: `docs/agents/history.md`.

- Wrong interpreter: system `python3` hides missing deps (namespace `alembic`) → always `scripts/agents/venv-python.sh`. [rules/common.md]
- Subset called green: `tests/workers/` once hid a red assertion for four commits → CI full suite is the gate; a 0-test run is a FAIL. [backend-tests.yml, verifier]
- Self-reported blast radius was wrong (2026-10-07) → report raw `git status --short`; verifier checks scope. [rules/worker.md, verifier, pre-tool-use hook]
- Stale baseline in a brief (Task 4, 2026-10-14) → never brief a number from `AGENT_MEMORY.md`; baseline = latest CI summary on `main`. [rules/common.md]
- PRs landed without updating the hand-edited baseline (#86, #106) → CI writes the counts to the job summary. [backend-tests.yml]
- Vacuous tests passed review (#86 → #87, #88) → verifier FAILs tests that cannot fail. [verifier]
- Backgrounded test runs stalled agents (Task 3) → affected tests in the foreground; a required full run goes detached with an exit marker and is waited on in the foreground. [rules/common.md]
- Agents died silently (2026-11-28, one dead for 7 h) → WIP file + WIP commits; orchestrator checks running agents about every 45 min; watcher times out at 2 h. [rules/worker.md, agent-watcher.sh]
- Never run two full suites on one machine → parallel suites double time and flake latency tests. [rules/common.md]
- Edit point outside every ownership row stalled agents ~9 times → architect assigns `files_scope` from the table; unowned path = stop and ask Eugene. [architect, pre-tool-use hook]
- Six commits with `--no-verify` when husky failed in worktrees → never bypass; worktree hook borrows main-checkout binaries. [.husky/pre-commit, pre-tool-use hook]
- `core.hooksPath` points into the main checkout → a hook fix is inert in worktrees until the main checkout carries it. [docs/agents/history.md]
- An ignore rule hid a committed spec (`docs/*`) → verify negations with `git check-ignore <path>` (no `-v`: prints nothing, exit 1). [orchestrator]
- Orchestrator's own harness skipped pipeline setup (phantom co2 episode) → reproduce the production path before trusting a harness number. [orchestrator]
- A Tailwind class without its token in `globals.css` renders transparent with no error → add the token in the same task. [frontend-engineer]
- Acceptance tests built on the wrong trigger pass for the wrong reason (bare `live` CSV header) → acceptance names the exact input that reaches the code path. [architect]
- `--dangerously-skip-permissions` bypassed the deny list → dispatch with `--permission-mode acceptEdits` + PreToolUse guard. [dispatch.sh, pre-tool-use hook]
- Worker left its edit uncommitted, so the verifier saw an empty `origin/main...HEAD` diff (T1, ADR-018) → the worker brief now says: commit on the task branch before the report. [orchestrator]
- Orchestrator merged a fix into the task's base_ref branch before its verifier ran, so `base...HEAD` was empty and the verifier could not see the change (T3, PR #213) → never merge a task branch into its base_ref before verifier PASS. [orchestrator]
