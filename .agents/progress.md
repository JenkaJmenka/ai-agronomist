# Progress log (append-only)

Every session reads the last entries first. One entry per session, newest at
the bottom. Decisions go to ADRs, not here. Use `scripts/agents/progress.sh`.

Format: `- YYYY-MM-DD | task | result | next step`

- 2026-12-08 | orchestration-v2 | orchestration model v2 landed (verifier, tasks.json, hooks, dispatch.sh, runs.jsonl, evals) | first real task through scripts/agents/dispatch.sh
- 2026-12-08 | orchestration-v2 / first real loop | PR #207 green; dispatch.sh now refuses to start when the claude CLI is not signed in | after CLAUDE_CODE_OAUTH_TOKEN is set in the cloud environment: dispatch.sh architect --goal 'Pin FastAPI and pydantic in requirements.txt so a fresh install reproduces the committed web/openapi.json (today a cache-busting change to requirements*.txt makes openapi-drift fail with Format: binary on upload bodies)' -> worker -> verifier -> PR
- 2026-12-08 | pin-fastapi-pydantic / first real loop | architect->worker->verifier(PASS)->code-reviewer(PASS WITH NOTES) all via dispatch.sh; PR #208 opened | CI green on #208, then merge; follow-ups: ADR-017 line refs, pip-audit/Dependabot
- 2026-12-08 | leak-guard-LEAK-1 | architect->worker(2 runs)->verifier PASS->code-reviewer PASS WITH NOTES; PR opened from claude/project-thread-pnsa6e (tasks.json kept at origin/main) | CI green, Eugene merges; if IllegalStateChangeError returns on main, leak was not the cause
- 2026-12-08 | ADR-018 LLM layer | architect blocked (partial): ADR-018 + T1-T9 in draft PR #210; container idle-kill fixed by a tracked wait | Eugene: src/mq/ owner, ADR-018 section 13 questions, go for T1-T9
- 2026-12-08 | ADR-018 T1+T6 | T1, T6 verifier PASS; code-reviewer PASS WITH NOTES; in PR #210 (ready); T2 blocked on test scope (asked Eugene) | CI green -> Eugene merges #210; architect adds guard follow-up task (review F1, F2, S1); T2 after Eugene's choice
- 2026-12-08 | ADR-018 T2 | T2 verifier PASS, in PR #210; code-reviewer PASS WITH NOTES (N1: drift-watch writer path); CI green | Eugene merges #210; then architect adds N1 task; dispatch T10, T3, T4, T5, T9, F1-a
