# Progress log (append-only)

Every session reads the last entries first. One entry per session, newest at
the bottom. Decisions go to ADRs, not here. Use `scripts/agents/progress.sh`.

Format: `- YYYY-MM-DD | task | result | next step`

- 2026-12-08 | orchestration-v2 | orchestration model v2 landed (verifier, tasks.json, hooks, dispatch.sh, runs.jsonl, evals) | first real task through scripts/agents/dispatch.sh
