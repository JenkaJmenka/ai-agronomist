# ADR-023: Verification base for the T3/T4 fix round of PR #213

- Status: Accepted (Eugene, 2026-12-08)
- Context: ADR-022 (PR #213 CI failures, T3/T4 fix round)
- Scope: changes only `base_ref` and adds `notes` on T3 and T4 in `.agents/tasks.json`; spec, acceptance and
  files_scope are unchanged

## Context

ADR-022 §1 gave T3 and T4 `base_ref: claude/project-thread-x2tyku`, so the verifier would diff each fix against
the integrated branch. Before verification, the orchestrator merged `agent/T3` and `agent/T4` into
`claude/project-thread-x2tyku`. That branch now holds both fixes, so `git diff claude/project-thread-x2tyku`
on a task branch shows no fix diff, and the verifier cannot see what the worker changed.

CI on PR #213 head `65c1400`, which contains both fixes, is green: `pytest (unit + integration)` success and
`openapi-drift` success.

In this workspace, the a8 golden tests (`tests/api/test_a8_fault_type_column.py`) fail locally on one last-digit
float (`slope_per_hour`). They fail the same way on `origin/main`, where CI is green. So this local failure comes
from the workspace (float last digit) and is not caused by T4.

## Decisions

1. **T3 and T4 get `base_ref: b5ac86d`.** This is the PR #213 head before the T3/T4 fixes. A diff against it shows
   exactly the fix of each task. This replaces ADR-022 §1 for verification only. The fixes still merge through
   PR #213, and the merge gate stays the CI full suite on PR #213.
2. **The a8 acceptance of T4 is judged by the CI result on `65c1400`, not by a local run.** It is green there. The
   other T4 checks, and all T3 checks, are run locally as written.
3. **The facts go into a `notes` field on T3 and T4.** Spec and acceptance are not changed (Eugene: change nothing
   else).

## Trade-offs

- **Pin a commit (chosen) vs. revert the merge on the integrated branch.** Reverting would rewrite PR #213's
  history and need a new CI run. Pinning `b5ac86d` costs nothing and keeps the reviewed diff.
- **CI result for a8 (chosen) vs. a local run.** A local run fails on `origin/main` too, so it cannot tell a T4
  defect from the workspace difference. CI is the merge gate (CLAUDE.md "Tests") and is green on `65c1400`. Cost: the
  verifier's mutation check on the a8 strip (T4 acceptance) has no green local baseline in this workspace. The
  verifier reads it from the diff, and CI is the evidence.

## Consequences

- Some acceptance text still names `claude/project-thread-x2tyku`:
  - T3: the `git diff ... --stat` checks and the root-cause reproduction.
  - T4: the `git diff ... --stat` checks.

  Their wording is not changed. When the verifier runs them, it reads that ref as `b5ac86d`, the task's
  `base_ref`. The orchestrator must say this in the verifier brief.
- `tasktool.py render` does not render `notes` into briefs (`scripts/agents/tasktool.py:243-259`). The orchestrator
  must pass the notes to the verifier as well.
- The workspace float difference in `slope_per_hour` is not fixed or explained here. A later task, with an owner,
  can look at it.
