# ADR-043: Two all-switches-off tests follow the PR-G3 switch (task `PR-16T`); PR-16's gate regex corrected

- Status: Accepted (Eugene's goal brief, 2026-12-10); §2 and §4 are the architect's
- Date: 2026-12-10
- Deciders: Eugene (go on G3; `9f8ef4d` is correct; one qa task on `agent/PR-16`; PR-16's `files_scope` stays);
  architect (what the two tests assert, how PR-16's verifier accepts the two files)
- Related: ADR-030 §9.1, §12 (gate table); ADR-054 (the `REL-M2` pattern); ADR-042 (gate read on the release
  ref); `.agents/lessons.md` (T3: never merge a task branch into its base before the verifier PASS; vacuous tests)
- Tasks: `PR-16T` (new). `PR-16`: acceptance 1 and 5, one added paragraph of `spec`, `notes`. `PR-21`:
  acceptance 1 (the same one-character defect). No `files_scope`, `depends_on`, `status`, `passes` or `attempts`
  of an existing task was changed.

**Number.** 043 is the next free number in this checkout. ADR-054 §6.1 proposed 042 and 043 for renumbering two
older files; 042 has been used since, so that proposal needs new numbers if Eugene takes it up. *(Taken up 2026-12-11: the two files are ADR-052 and
ADR-053, and the old ADR-041 is ADR-054; `ADR-NUMBERING-2026-12-11.md`.)*

**What was read, what was not run.** The architect has no shell. Read on 2026-12-10 in `.claude/worktrees/PR-16`
(the worker reports HEAD `9f8ef4d`; the architect cannot confirm a commit id):
`tests/api/test_site_detection_alerts.py:1-452`, `tests/models/test_site_detection_pair_checks.py:1-408`,
`tests/models/test_site_detection_switch.py`, `tests/api/test_site_detection_invariance.py:75-99`, `:370-389`,
`tests/api/test_site_detection_runner.py:200-279`, `src/config.py:2985-3012`,
`src/api/services/site_detection_runner.py:78-80`, `:340-409`, `src/models/site_detection/registry.py`, ADR-030
`:396-410`. In the main checkout: `tasks/done/worker-PR-16.json`, `scripts/agents/dispatch.sh`,
`scripts/agents/tasktool.py`, `scripts/agents/record-run.py`, `scripts/agents/affected-tests.sh`,
`.claude/agents/verifier.md`, `.agents/templates/verifier-brief.md`. No test, no git command and no
`tasktool.py check` was run; `dispatch.sh` validates the task file after this session.

## 1. Situation

Gate `PR-G3` is `go` for `stuck_tolerant` and `pair_air_canopy`. The `PR-16` worker set these two switches to
True (`src/config.py:3007-3012`), added the gate comment and the new switch test, and stopped as its brief
required, for two reasons outside its scope (`worker-PR-16.json`):

1. **Acceptance 1 could not print 1.** Its regex was `^\| PR-G3\| go …`: no space before the second pipe. The row
   is `| PR-G3 | go | Eugene, 2026-12-10 | …` (ADR-030 `:402` on the release branch). The worker measured 0 as
   written and 1 with the space.
2. **Two tests assume every switch is False** and are qa-engineer's:
   - `tests/api/test_site_detection_alerts.py::test_no_rows_written_while_every_switch_is_false` (`:398-452`):
     first line `assert not any(SITE_DETECTOR_ALERTING_ENABLED.values())`.
   - `tests/models/test_site_detection_pair_checks.py::test_registered_after_stuck_tolerant_and_alerting_off`
     (`:156-162`): `SITE_DETECTOR_ALERTING_ENABLED[det.detector_id] is False` for every pair kind.

   They make PR-16's acceptance 4 and 6 red. A third place with the same assertion,
   `test_site_detection_invariance.py:384`, stays green: an autouse fixture of that file sets every switch to
   False first (`:83-89`).

## 2. Decision: what the two tests assert

### 2.1 `test_registered_after_stuck_tolerant_and_alerting_off`

It states the gate record id by id, with literal expected values: `stuck_tolerant` True, `pair_psychrometric`
False, `pair_air_canopy` True, `pair_redundant` False. The assertions on the registered ids, on `isinstance` and
on `lookback_hours` stay. The test fails when any of the four values changes, which is the point: a switch change
without a gate comes back to a person.

### 2.2 `test_no_rows_written_while_every_switch_is_false`

The test's subject is: the real registry on a simulated site with a frozen channel writes no alert row while the
switches are off. Only `stuck_tolerant` binds on that site (one humidity channel), and its switch is now on. The
test therefore makes its own precondition:

1. assert that the real switch of `stuck_tolerant` is True (so the next line is what switches it off, and the test
   fails if the config goes back to False without anyone looking at it);
2. set every key to False with `monkeypatch.setitem`, the same way the invariance fixture does;
3. keep the run and every existing assertion (fault detected, all modes shadow, no link, zero rows);
4. **new:** assert that the stored state row of `stuck_tolerant` is `shadow` with the reason
   `shadow: alerting not enabled` (`REASON_NOT_ENABLED`, `site_detection_runner.py:80`).

Item 4 is what keeps the test able to fail. The runner puts a binding in shadow for three reasons
(`site_detection_runner.py:391-396`): over budget, switch off, budget not met. Whether the simulated site meets
its budget is not known to the architect. If it does not, the old assertions hold whatever the switch says, and
the test would pass for the wrong reason (lessons: wrong trigger). The reason string tells the three apart. If
the worker measures another reason, it stops and reports; it does not loosen the assertion.

| Alternative | Cost |
|---|---|
| **Switch off inside the test and pin the shadow reason (chosen)** | The test no longer reads the shipped config for its main claim; the guard in item 1 and `test_site_detection_switch.py` cover the shipped values |
| A second simulated site on which a still-False kind (`pair_redundant`, `pair_psychrometric`) detects | Follows the config without a patch, but needs a new multi-channel simulation in which the pair kind detects and `stuck_tolerant` (now on) must be kept out of the row count. More code, and several outcomes the architect cannot predict without running it |
| Assert in this test that the enabled set equals `{stuck_tolerant, pair_air_canopy}` and expect alert rows | Turns a "no rows" test into an "alerts" test; whether the site alerts depends on the budget, unknown here. A test of the alert path with the shipped config is worth having but is a new test, outside this goal (§5.3) |
| Replace the registry by a fake detector with a False id | The test would stop exercising the real registry, which is its reason to exist (`:362-364`) |
| Delete the first assertion only | The test then fails or passes depending on the budget of a simulated site |

Both tests keep their names. `alerting_off` no longer describes the first one, and a comment in the test says
what changed; the goal, the PR-16 report and PR-16's spec identify both by node id (same choice as ADR-054 §2).

## 3. Decision: one qa task on a branch that starts at `agent/PR-16`

`PR-16T`: qa-engineer, `files_scope` the two test files, `base_ref: "agent/PR-16"`. `dispatch.sh:232-243` creates
`.claude/worktrees/PR-16T` on a new branch from that local branch, so the verifier's diff `agent/PR-16...HEAD` is
two files. The alternatives and their costs are those of ADR-054 §3 (fold into the blocked task: wrong owner;
base on the release branch: the tests pass there unchanged).

### 3.1 Order, and why `depends_on` does not link the two tasks

`PR-16T` worker → `PR-16T` verifier PASS → fast-forward `agent/PR-16` → `PR-16` verifier → PR into
`release/detection-v2`. The order is in the `notes` of both tasks. `depends_on` cannot carry it
(`dispatch.sh:130-147`): `PR-16T` depending on `PR-16` needs `PR-16` to have passed, which it cannot before this
fix; `PR-16` depending on `PR-16T` would need `agent/PR-16T` inside `origin/release/detection-v2`, which happens
only through `PR-16`.

### 3.2 What the orchestrator does

1. Do not move `agent/PR-16` and do not dispatch the `PR-16` worker until `PR-16T` has a verifier PASS (lessons,
   T3).
2. `dispatch.sh worker PR-16T`, then `dispatch.sh verifier PR-16T`.
3. After the PASS: `git -C .claude/worktrees/PR-16 merge --ff-only agent/PR-16T`. A refused fast-forward means
   `agent/PR-16` moved: stop and report.
4. `AGENT_BASE_REF=origin/release/detection-v2 scripts/agents/dispatch.sh verifier PR-16`. `PR-16` has no
   `base_ref` field, so the variable is needed. The dispatch sets `status: in_review` itself (`dispatch.sh:248`);
   `tasktool.py update PR-16 status=in_review` beforehand is allowed and optional. `todo` would be wrong: nothing
   is left for the worker.
5. After the PASS: code review, PR of `agent/PR-16` into `release/detection-v2`, CI green, Eugene merges.

**PR-16's status.** The schema has no `blocked` (`tasktool.py:49-51`). The file showed `in_progress`; the
architect did not change `status`, `passes` or `attempts`. What keeps `PR-16` from passing meanwhile is its own
acceptance 4 and 6, red until the fast-forward.

## 4. Decision: PR-16's `files_scope` stays, its acceptance 5 says how the two files are accepted

After the fast-forward, PR-16's diff against the release branch holds four files; two are outside its
`files_scope`. Two texts would then fail it: its own acceptance 5 ("lists only" its two files) and
`verifier.md:19` ("any path outside `files_scope` is a FAIL"). `REL-M1` did not have this problem: its scope
already contained `tests/`.

Eugene's instruction is not to widen the scope. So:

- `files_scope` is unchanged. It is also the write guard of a `PR-16` worker run, which must not edit tests.
- Acceptance 5 now allows exactly those two extra paths, and only when the verifier has checked three facts:
  `PR-16T` has `passes: true`; `agent/PR-16T` is contained in HEAD; the two files on HEAD are byte for byte those
  of `agent/PR-16T`. Any other path, or a failed check, is a scope FAIL.
- One paragraph in PR-16's spec states the same, so the verifier reads it before its scope check.

| Alternative | Cost |
|---|---|
| **Scope unchanged, acceptance 5 names the two files and their proof (chosen)** | The verifier's standing rule (`verifier.md:19`) and the task text disagree on these two paths; the verifier may still return FAIL (scope). That would spend one PR-16 attempt |
| Widen `files_scope` by the two files | No disagreement, but a PR-16 worker could then edit qa-engineer's tests. Excluded by the goal |
| Verify PR-16 before the fast-forward | Acceptance 4 and 6 are red there |
| Change `verifier.md` | The orchestrator's file, and a general rule changed for one case |

**If the PR-16 verifier returns FAIL (scope) on these two paths only:** do not re-dispatch the worker. Report to
Eugene; the options are a `--decision` line with his words on the verifier dispatch, or widening the scope after
all.

## 5. Consequences and open points

1. **`PR-21` had the same regex defect** (`^\| PR-G4\| go`). It was corrected in the same way, because it would
   stop `PR-21` exactly as it stopped `PR-16`. Nothing else in `PR-21` changed. This goes one step beyond the goal
   brief; say so if it should be reverted.
2. **The switch is now pinned in three tests**: `test_enabled_ids_equal_the_gate_record` (against the gate table),
   the pair-check test (all four ids) and the guard in the no-rows test (`stuck_tolerant`). A later gate change
   (`PR-G4`, or a withdrawn go) touches up to three tests in two owners' areas. `PR-21` adds `relation_residual`
   to the registry, so the exact id list in the pair-check test changes with it anyway.
3. **No test runs the real registry with the shipped config through to an alert row.** The alert path is tested
   with a fake detector (`test_runner_writes_alert_row_for_alerting_binding`). Whether the simulated site of the
   no-rows test would alert depends on its budget. A qa task could add it; not created here (the goal asks for
   one task).
4. **Stale sentence in `src/api/services/site_detection_alerts.py:7-8`** ("with every switch False this module
   writes nothing"): still true, but it reads as a description of the shipped config. backend-engineer's file;
   no task created.
5. **The mutation checks of `PR-16T` run database tests in a scratch copy** made with `git archive`. The
   architect does not know whether `db_session` works outside a worktree. The acceptance item has a control run
   (the unmutated copy must pass) and says what the verifier writes if the copy itself is the problem.

## 6. Addendum, 2026-12-10 (ADR-044, task `PR-16R`)

The code review of PR-16 (`docs/review/agent-PR-16.md`, notes 5 and 6) changes two points of §2. The text above
is left as decided at the time.

- `test_registered_after_stuck_tolerant_and_alerting_off` (§1, §2.1) is renamed by `PR-16R` to
  `test_registered_after_stuck_tolerant_and_alerting_on_for_pr_g3_ids`. The sentence "Both tests keep their
  names" in §2 holds for `PR-16T` only.
- §2.2 item 1 (the no-rows test asserts that the real switch of `stuck_tolerant` is True) is withdrawn: `PR-16R`
  removes that assertion, so the test no longer depends on the gate. §5.2 therefore counts two tests that pin the
  switch, not three.
