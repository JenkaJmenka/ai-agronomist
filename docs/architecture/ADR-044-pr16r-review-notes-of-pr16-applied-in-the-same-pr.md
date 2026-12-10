# ADR-044: The seven review notes of PR-16 are applied in the same PR (task `PR-16R`)

- Status: Accepted (Eugene's goal brief and standing rule, 2026-12-10); §2 and §4 are the architect's
- Date: 2026-12-10
- Deciders: Eugene (all review notes go into the same PR; one qa task on `agent/PR-16`; the three files; the
  seven notes; no second `PR-16` verifier run); architect (what each note becomes, the new test name, the
  mutation list)
- Related: `docs/review/agent-PR-16.md` (PASS WITH NOTES, "Test quality" 1-6 and the "Type hints" nit); ADR-043
  (`PR-16T`), ADR-041 (the `REL-M2` pattern); ADR-030 §9.1, §12; `.agents/lessons.md` (T3; vacuous tests)
- Tasks: `PR-16R` (new). `notes` only of `PR-16`, `PR-16T`, `PR-G4`, `PR-21`. No `spec`, `acceptance`,
  `files_scope`, `depends_on`, `status`, `passes` or `attempts` of an existing task was changed.

**What was read, what was not run.** The architect has no shell. Read on 2026-12-10 in `.claude/worktrees/PR-16`
(the review and both verifier files report HEAD `5cab4f1`; the architect cannot confirm a commit id):
`tests/models/test_site_detection_switch.py:1-71`, `tests/models/test_site_detection_pair_checks.py:1-180`,
`tests/api/test_site_detection_alerts.py:1-50`, `:355-479`, ADR-030 `:394-405`. In the main checkout:
`docs/review/agent-PR-16.md`, `tasks/done/verifier-PR-16.json`, `tasks/done/verifier-PR-16T.json`, the tasks
`PR-16`, `PR-16T`, `PR-G4`, `PR-21`. No test and no git command was run. Line numbers below are of that worktree;
the worker finds the places by content.

## 1. Situation

PR 267 (`agent/PR-16` into `release/detection-v2`) carries the PR-G3 switch (`9f8ef4d`) and the `PR-16T` test
changes (`5cab4f1`). Both verifiers passed; the code review is PASS WITH NOTES. Nothing blocks the merge. Eugene's
standing rule is that review notes are applied in the PR they are about, not in a follow-up.

All seven notes are in three test files. `tests/` is qa-engineer's, including
`tests/models/test_site_detection_switch.py`, which the ml-engineer created under `PR-16`'s `files_scope` and
which now gets its second owner-side edit.

## 2. Decision: what each note becomes

| # | Note | Decision | Why, and what was not chosen |
|---|---|---|---|
| 1 | `switch.py:54` hard-codes the expected set | **Keep it, with a comment** that it is a sentinel: it pins the parser's result for the PR-G3 row as recorded on 2026-12-10, and a later amendment of that row needs this line edited in the same change | Deleting it makes the test follow whatever the parser returns: a regex that silently matches fewer ids, together with the matching config, would pass. Mutation 7 of the task proves the line is still there |
| 2 | `switch.py:39-42`: a `go` PR-G4 row without the ids clause approves `relation_residual` silently | **Remove the PR-G4 branch.** `_approved_ids` treats every gate the same: clause found, return its ids; no clause, raise. Two small tests of the helper are added (§2.1) | Keeping the default and adding a comment leaves the hole the reviewer describes (a narrower PR-G4 go, like PR-G1's, would pass). Consequence for `PR-G4` and `PR-21`: §5.1 |
| 3 | `switch.py:30` accepts four decision spellings | **Leave the parser.** One comment says that a row with another spelling is dropped on purpose and makes the `"PR-G3" in rows` assertion fail with the list of rows | "Only if cheap": the cheap version (drop the spelling filter) is not safe. ADR-030 has later tables whose rows also start with `PR-Gn` and have four cells (`:461-489`, second cell `architect`); today the filter is what keeps them out. A wider list of spellings would be guessed. The failure is loud |
| 4 | `switch.py:59-60` is redundant | **Remove the `else` branch.** `enabled == expected` covers it | Mutation 6 of the task (a True `relation_residual` key while PR-G4 is `open`) proves the cover |
| 5 | `alerts.py:406` asserts the shipped switch of `stuck_tolerant` | **Remove the assertion; reword the comment above it.** The test forces every switch off and no longer reads the shipped values | This reverses ADR-043 §2.2 item 1, which added the line as a guard against a silent return to False. The guard is not lost: the shipped values are pinned by `test_enabled_ids_equal_the_gate_record` (against the gate table) and by the pair-check test (id by id). See §3 for what this changes in the mutation results |
| 6 | `pair_checks.py:156` name says `alerting_off`, the test asserts two switches on | **Rename** to `test_registered_after_stuck_tolerant_and_alerting_on_for_pr_g3_ids` | ADR-043 §2 kept the name because the goal and the reports identified the test by node id; those are closed now. The new name says the gate, so it stays true while PR-G3 stands; `PR-21` adds an id to the list this test asserts and may rename again. References: §5.2 |
| 7 | `switch.py:12` imports `Dict, List, Set` | **Built-in generics** (`dict`, `list`, `set`); the `typing` import goes | The file already has `from __future__ import annotations` (`:8`) |

### 2.1 Two tests of the helper (note 2)

The real ADR cannot show the new behaviour: its PR-G4 row is `open`. So the task adds two tests in
`test_site_detection_switch.py` that call `_approved_ids` with literal notes:

- `test_go_row_without_ids_clause_is_rejected_for_every_gate`: for `PR-G3` and for `PR-G4`, a note without the
  clause (the PR-G4 note of today, ``Alerting for `relation_residual` ``) raises `AssertionError`.
- `test_ids_clause_is_parsed_the_same_for_every_gate`: for both gates, a note with the clause returns exactly the
  backticked ids of the clause, and ids backticked elsewhere in the note are not returned.

## 3. Decision: the PR-16T mutations, and the one result that changes on purpose

The goal asks that every test still fails under the `PR-16T` mutations. Three of the four keep their result. The
fourth cannot, because note 5 asks for the opposite:

| `PR-16T` mutation | Result at `5cab4f1` (`verifier-PR-16T.json`) | Required after `PR-16R` |
|---|---|---|
| 1. runner `switch_on = True` | no-rows test fails | the same |
| 2. config `stuck_tolerant` False | no-rows test **and** pair-check test fail | pair-check test (new name) and `test_enabled_ids_equal_the_gate_record` fail; the **no-rows test passes** |
| 3. config `pair_air_canopy` False | pair-check test fails | the same (new name), and the gate-record test |
| 4. config `pair_redundant` True | pair-check test fails | the same (new name), and the gate-record test |

Under mutation 2 the no-rows test failed only on the line note 5 removes. "No longer depends on the gate" and
"fails when the gate value changes" cannot both hold for that test; the architect followed note 5 and the task
states the new expectation, so the verifier does not read the pass as a lost check. The no-rows test stays able to
fail through mutation 1 and through its state-reason assertion (ADR-043 §2.2 item 4), which is untouched.

Three mutations are added for the notes that change behaviour or could be dropped unnoticed: 5 (PR-G4 `go`
without the clause, plus a True `relation_residual` key: passes on `5cab4f1`, must fail now), 6 (note 4) and 7
(note 1).

## 4. Decision: one qa task on `agent/PR-16`, and no second `PR-16` verifier run

`PR-16R`: qa-engineer, `base_ref: "agent/PR-16"`, `files_scope` the three test files, `depends_on` empty for the
reason of ADR-043 §3.1 (a dependency on `PR-16` would need `agent/PR-16` merged into its base first).

Orchestrator sequence:

1. Do not move `agent/PR-16` (no commit, no merge, no rebase of PR 267) between the `PR-16R` worker dispatch and
   its verifier PASS (lessons, T3).
2. `dispatch.sh worker PR-16R`, then `dispatch.sh verifier PR-16R`.
3. After the PASS: `git -C .claude/worktrees/PR-16 merge --ff-only agent/PR-16R`. A refused fast-forward means
   `agent/PR-16` moved: stop and report.
4. `git -C .claude/worktrees/PR-16 push origin agent/PR-16` (a plain push, never forced). PR 267 picks it up; the
   merge gate stays the green CI full suite on that PR, then Eugene merges.

**Why the `PR-16` verifier is not run again.**

- The `PR-16` verdict was given on `5cab4f1` (`verifier-PR-16.json`, evidence 6). That commit is `PR-16R`'s base.
  After the fast-forward the branch is that verified commit plus the diff the `PR-16R` verifier passed; nothing
  else can be in it, which is what `--ff-only` guarantees.
- `PR-16`'s own subject, `src/config.py`, is not in `PR-16R`'s diff (an acceptance item requires an empty diff
  under `src/`).
- The `PR-16` checks that the new diff could change are repeated inside `PR-16R`'s acceptance: the pytest runs of
  the switch, pair-check and alerts files, and the affected-tests run against `origin/release/detection-v2`.
- A second run would fail on wording, not on substance. `PR-16`'s acceptance 5 (c) requires the two `PR-16T` files
  to be byte for byte those of `agent/PR-16T`; after this task they differ by design. The item was written for the
  state at `5cab4f1` and is not rewritten for a task that has passed. If a `PR-16` verifier run is ever wanted,
  the architect amends item 5 first (`PR-16` notes say so).

| Alternative | Cost |
|---|---|
| **Own task on `agent/PR-16`, fast-forward, push (chosen)** | One more branch; `PR-16`'s item 5 (c) is stale afterwards (recorded) |
| A follow-up PR after 267 merges | Against Eugene's rule; the stale name and the silent PR-G4 default would reach the release branch |
| Re-dispatch `PR-16T` | It has passed; its `files_scope` lacks the switch test, and its spec forbids the rename |
| Re-run the `PR-16` verifier after the fast-forward | Needs item 5 rewritten, spends a run, and checks nothing the `PR-16R` verifier and CI do not |

The code-reviewer is not in the goal's sequence. The diff is the reviewer's own notes, in tests only; a second
review is Eugene's call.

## 5. Consequences and open points

1. **`PR-G4`'s row must carry the clause.** After note 2, a `go` PR-G4 row needs the words
   ``Alerting go for detector ids `relation_residual` only`` in its Note cell, or
   `test_enabled_ids_equal_the_gate_record` fails for `PR-21`. That is the wanted behaviour (the go is stated, not
   assumed). The `notes` of `PR-G4` and `PR-21` say so; `PR-G4`'s acceptance was not changed, because the test
   itself enforces it.
2. **References to the old test name.** In the three test files: only the `def` line (read 2026-12-10); the task
   has a grep for it. `ADR-043` has an addendum with the new name. The `spec` and `acceptance` of `PR-16` and
   `PR-16T` keep the old name: they describe the tree those tasks were verified on, and both have passed; their
   `notes` carry the new name. `docs/review/agent-PR-16.md` is the code-reviewer's record and is left as written.
3. **The no-rows test no longer notices a revert of the gate** (§3). Two other tests do.
4. **The sentinel (note 1) and the pair-check test both hold today's ids as literals.** A later PR-G3 amendment
   edits two tests. Accepted: that is what a sentinel is.
5. **Left as it is:** the section comment `real registry, real config` in the alerts test (`:369`) no longer fits
   a test that forces the switches off. It is not among the seven notes; the task allows the worker to correct
   that one comment line and nothing else outside the named places.
