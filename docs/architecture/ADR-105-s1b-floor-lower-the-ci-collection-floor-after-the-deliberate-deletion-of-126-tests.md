# ADR-105: S1B-FLOOR — lower the CI collection floor after the deliberate deletion of 126 tests

- Status: **Proposed, 2026-12-23.** Plan only: one task, `S1B-FLOOR`, in `.agents/tasks.json`. This ADR changes
  no code.
- Date: 2026-12-23
- Deciders: Eugene (the goal: the new value 5870, the owner, the scope); architect (D1 to D5 below)
- Related: ADR-104 (S1-ORPHANS, the deletion that crossed the floor; its D2 said "the CI test count drops").
- Hard limits: one file, `.github/workflows/backend-tests.yml`; no test is skipped or disabled; the floor of
  `research-tests.yml` (800) is not touched; no other task is edited.

## 1. Context

`backend-tests.yml` has a step, "Fail if the suite collected far fewer tests than expected" (`:98-144`). It reads
the `tests` attribute of `junit.xml` and fails when it is below `MIN_TESTS` (`:102`, `"6000"`; compared at
`:140`). Its purpose is written in the step (`:104-108`): a silent import or collection failure must not pass
for a green suite.

Figures given by the goal (the architect has no shell and no network; none of them was re-read from the run):

| Figure | Value | Source |
|---|---|---|
| junitxml total on PR 384 (S1-ORPHANS) | 5923 | run 51418082971, 2026-12-23 |
| pytest line of the same run | 5832 passed, 55 skipped, 36 xfailed, 0 failed (sum 5923) | same run |
| Tests deleted by PR 384 | 126 | the goal; verifier PASS of S1-ORPHANS |
| Total before the deletion | 6049 (5923 + 126) | arithmetic |
| Margin of the old floor | 49 (6049 - 6000) | arithmetic |

PR 384 failed this step only. The deletion was deliberate and verified, so the guard gave a true alarm about a
count change and a false one about its cause.

## 2. Decisions

### D1. Lower `MIN_TESTS` to 5870

5923 (measured) minus the same margin of about 50 is 5873, rounded down to 5870. The margin after the change is
53 tests.

Trade-off: a margin this small means the next deliberate deletion of more than 53 tests fails the step again.
That is accepted and is the point of D3: the floor stays close enough to the real count that losing one mid-size
test file to a collection error is seen. A wide margin (for example 5000) would let a collection failure of
several hundred tests pass.

Alternatives rejected:
- Remove the step, or make it non-blocking: brings back the false green it exists to end (`.agents/lessons.md`,
  "a 0-test run is a FAIL").
- Compute the floor from the base branch's count automatically: the right long-term shape, but it needs a
  stored baseline and a second workflow path. Not a one-line task; not planned here.
- Keep the 126 tests, or skip them: they test deleted code (ADR-104 D2, D3).

### D2. A comment above the value records why and the rule

The comment says: lowered on 2026-12-23 by the deliberate deletion of 126 tests of unused modules (PR 384,
ADR-104); the floor is a guard against silent collection failure, not a target; every later PR that deletes
tests lowers it by the measured amount. The existing comment at `:101` and the step body stay as they are.

### D3. The floor moves in both directions, by measured amounts only

Growth: "Bump the floor as the suite grows" (`:108`, unchanged). Deletion: the PR that deletes tests lowers the
floor by the number it measured, and its verifier recomputes it. The floor is never lowered to make an
unexplained drop pass.

Consequence for the architect: a later task that deletes tests under `tests/` also needs a devops-lead task for
this line (two owners, two tasks), planned together.

### D4. Own task, own branch, merged before PR 384

Owner: devops-lead (`.github/`). The edit cannot go into the PR 384 branch: that branch belongs to an
ml-engineer task and one task never spans two owners. Order:

1. `S1B-FLOOR` merges first. On `main` the suite still has about 6049 tests, above 5870, so the step passes
   there too.
2. PR 384 takes `main` in (merge or rebase) and its CI runs again against the new floor.

`depends_on` is empty: S1-ORPHANS is not merged, and `dispatch.sh` starts a dependent task only after its
dependency is in `origin/main`. Between step 1 and step 2 the floor is 179 below the real count of `main`; this
window closes when PR 384 merges.

### D5. `research-tests.yml` is not touched

Its floor (800, `:104`) covers `tests/research`, which PR 384 does not change (ADR-104, acceptance: no diff
under `tests/research/`).

## 3. Found while planning, not planned

- `backend-tests.yml:101` says "Collected without tests/research on 2cb20a96: 6392". The goal's figure before
  the deletion is 6049, which is 343 fewer. This ADR does not explain the difference: it may be tests moved or
  removed since `2cb20a96` (the old margin of 392 absorbed it without an alarm), or a difference between the
  `--collect-only` count and the junitxml total. It is not caused by PR 384. Worth one look by Eugene or a
  devops-lead task; the comment at `:101` is left as written because the task changes one value.
- The first-attempt check for an unexplained drop (which test files disappeared from `junit.xml` against the
  last `main` run) does not exist. D1's rejected alternative would give it.

## 4. Risks

| Risk | Why it is small | What catches it |
|---|---|---|
| 5923 is not the real total of PR 384 | It equals the sum of the pytest line of the same run | The verifier reads the run log if it can and reports the number it sees; the re-run of PR 384 prints "Total tests from junitxml" |
| The edit breaks the workflow YAML | One scalar and comment lines at the indentation of `:101` | The `pytest (unit + integration)` job of the task's own PR runs the edited file |
| The floor is treated as a number to reach | The comment of D2 says it is not | D3; verifier of each later deletion PR |

## 5. Limits of this ADR

- Nothing was run and the CI run was not opened. Line numbers are of the checkout read on 2026-12-23;
  `origin/main` was not fetched.
- The CI figures are the goal's. No test count is an acceptance target; 5923 enters the acceptance only as the
  input of an arithmetic check, dated and attributed to its run.

## 6. Task

`S1B-FLOOR` (devops-lead, no dependency): spec, acceptance and exact `files_scope` are in `.agents/tasks.json`.
