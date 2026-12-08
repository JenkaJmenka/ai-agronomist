# Rules for every agent

1. Run Python only through `scripts/agents/venv-python.sh` (the main checkout's
   `venv/`). Bare `python3` lacks the project's dependencies and fails in
   misleading ways. Before you call a failure "pre-existing", re-run it there.
2. The CI full suite (`backend-tests.yml`, `pytest (unit + integration)`) is the
   merge gate. Locally run only the affected tests, in the FOREGROUND. A local
   subset is a fast check, never a verdict.
3. Report measured values, never adjusted ones. If a number differs from your
   brief, report the difference. Never tune code or an expected value toward a
   number.
4. Never take a baseline or a figure from `AGENT_MEMORY.md`. The current test
   baseline is the latest CI job summary on `main`.
5. Write only inside your `files_scope`. If the real edit point is outside it,
   stop and report — do not pick the nearest path. The PreToolUse hook blocks
   out-of-scope writes.
6. Never commit with `--no-verify`. If a hook cannot run, stop and report.
7. If blocked or unsure, stop and report. Do not guess.
8. Do not write to `AGENT_MEMORY.md`, `CLAUDE.md` or `.gitignore`. They belong
   to the orchestrator.
