# ADR-042: PR-16 and PR-21 read their gate record on the release base ref

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-030 §12, §15.1, §15.4 item 1; ADR-049 §3
- Tasks: wording of `PR-16` and `PR-21`; `PR-16` status `failed` → `todo`

**What was read, what was not run.** The architect has no shell. Read on the working tree on 2026-12-10:
`.agents/tasks.json` (`PR-16`, `PR-21`), `tasks/done/worker-PR-16.json`, ADR-030 §12 and §15, ADR-049,
`scripts/agents/tasktool.py:35-51`. No git command was run: that PR #266 (`effef79`) is on
`origin/release/detection-v2` and not on `origin/main` (`264305e`) is taken from the goal brief and from the
worker's measured report (grep prints 0 on `origin/main`, 1 on `origin/release/detection-v2`). `tasktool.py check`
was not run; `dispatch.sh` validates the file after this session.

## 1. Why

`PR-16`'s first step and acceptance criterion 1 read the `PR-G3` row of ADR-030's gate table on `origin/main`.
ADR-049 §3 left that on purpose, on the assumption of ADR-030 §15.1 and §15.4 item 1 that gate rows land on
`main`. That held for `PR-G0` and `PR-G1`. It did not hold for `PR-G3`: its record (`go`, Eugene, 2026-12-10, for
`stuck_tolerant` and `pair_air_canopy`) was merged into `origin/release/detection-v2` by PR #266. The worker of
`PR-16` followed its brief, found the row `open` on `main`, edited nothing and stopped with status blocked.
`PR-21` has the same wording for `PR-G4`.

## 2. Decision

`PR-16` and `PR-21` read the gate record on their base ref, `origin/release/detection-v2` (`AGENT_BASE_REF`), the
same ref ADR-049 §3 gave their diff checks.

| Task | Place | Before | After |
|---|---|---|---|
| `PR-16` | spec, first step | "… on origin/main" | "… on origin/release/detection-v2 (this task's base ref, AGENT_BASE_REF; ADR-042)" |
| `PR-16` | acceptance 1 | `git show origin/main:docs/…` | `git show origin/release/detection-v2:docs/…` |
| `PR-21` | spec, first step | "… on origin/main" | as for `PR-16` |
| `PR-21` | acceptance 1 | `git show origin/main:docs/…` | `git show origin/release/detection-v2:docs/…` |
| `PR-21` | acceptance 2 (the 'PR-G4 evidence' paragraph) | "… on origin/main" | "… on origin/release/detection-v2" |

Nothing else in the two tasks changed. Their `git diff` checks needed no edit: `PR-16`'s already name the base
ref (ADR-049 §3), `PR-21`'s already say `<base>`.

`PR-21` acceptance 2 is not the row check the brief names, but it is the second half of the same gate read: the
spec's first step reads row and paragraph together, and `PR-G4` writes both in one change. Left on `origin/main`
it would block `PR-21` the way criterion 1 blocked `PR-16`.

**Amends ADR-049 §3**, the bullet "Every `origin/main` that is not a diff base": for `PR-16` and `PR-21` the gate
read is now on the base ref. **Amends ADR-030 §15.4 item 1** in the same way ("gate rows land on `main`" is not
true for `PR-G3`).

| Choice | Chosen | Alternative and its cost |
|---|---|---|
| Where the two tasks read the gate | The release branch, where the record is | Merge PR #266's row into `main` too: no task edit, but the gate table then differs between the two branches until the release merge, and a later `main` → release merge may conflict in that table |
| How the ref is written in the command | The literal `origin/release/detection-v2`, so criterion 1 is runnable as written | "the base ref (AGENT_BASE_REF; …)" as in the diff checks: survives a change of the release branch name, but is not a runnable command. Cost of the chosen form: one more edit of these two tasks if they are ever re-based |
| A wrong `go` on the release branch | Accepted: the row is still written only by a gate task from Eugene's quoted decision and merged by Eugene | Require the row on both refs: blocks on every gate that lands on one of them |

## 3. PR-16 status

`PR-16` was `failed` in `.agents/tasks.json` with `attempts: 0` (the worker's done file says `blocked`; the task
schema has no such status, `tasktool.py:49-51`). The architect set `status: "todo"` directly in the file, which
the architect role may do; `tasktool.py update` was not used because the architect has no shell. `attempts`
stays 0 and `passes` stays false: no verifier ran, and the stop was caused by the plan's wording, not by the work.

After the re-dispatch the expected change, by the row the worker read, is `stuck_tolerant` and `pair_air_canopy`
→ True, with `pair_psychrometric`, `pair_redundant` and `relation_residual` staying False. The worker still reads
the row itself.

## 4. Open points

1. **Working tree behind the release branch.** In the checkout this plan was written in, ADR-030 §12 still shows
   `PR-G3 | open`. The worker's worktree starts from `AGENT_BASE_REF`, so it sees the `go` row; a dispatch without
   `AGENT_BASE_REF` set would start from `main` and block again (ADR-030 §15.2).
2. **`PR-G4` (and `PR-G2`) still say `origin/main`** in their own diff checks. If `PR-G4` is dispatched on the
   release branch like `PR-G3` was, its checks need the same change before dispatch; if it lands on `main`,
   `PR-21`'s new wording is wrong until `main` is merged into the release branch. Decide where `PR-G4` lands
   when it is dispatched. Not changed here (the brief: change nothing else).
3. **`PR-19` and `PR-23`** read the `PR-G1` row with `git show origin/main:…`. `PR-G1` did land on `main`
   (ADR-030 §15.3), so those reads are right and were not changed.
4. **`PR-16`'s test** `test_enabled_ids_equal_the_gate_record` parses the ADR file of the checkout it runs in. On
   `main` before the release merge the row is `open` and the dict is all False, so the test holds there too; it
   was not changed.
