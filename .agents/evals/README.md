# Evals — replay closed tasks

Each file in `cases/` is a merged PR turned into a task: `spec` from the PR
body, `files_scope` from its diff, `base_ref` = the parent of the merge,
`reference_commit` = the merge, `hidden_tests` = the PR's test files.

`scripts/agents/eval-replay.sh <id|all>` replays a case with the current
agents, briefs and hooks, then runs the held-out reference tests against the
worker's code. Results: `tasks/evals/results.jsonl` (local).

What to read in the results:
- `reference_tests: PASS` rate — does the orchestration still solve real tasks?
- `false_pass: true` — the verifier passed work the reference tests reject.
  This is the most important number; it should be 0.
- `attempts` and `duration_s` — cost of the loop.

Run one case before `all`: a replay costs real tokens. Re-run the same cases
after any change to `.claude/agents/`, `.agents/templates/`, hooks or
`dispatch.sh`, and compare.

| Case | PR | Owner | Kind |
|---|---|---|---|
| E132 | #132 | ml-engineer | config constant + pin test |
| E143 | #143 | backend-engineer | CSV adapter gap fill |
| E147 | #147 | frontend-engineer | advisory card component |
| E165 | #165 | frontend-engineer | chart window bug fix |
| E172 | #172 | ml-engineer | legacy flag flip + test conversion |
| E177 | #177 | backend-engineer | live verdict channels |
| E181 | #181 | ml-engineer | performance cache, bit-identical output |
| E182 | #182 | ml-engineer | legacy flag flip |
| E187 | #187 | ml-engineer | setpoint rule mapping fix |
| E195 | #195 | frontend-engineer | direction arrows + a11y |
| E201 | #201 | backend + ml | band promotion rule (spans two owners) |
