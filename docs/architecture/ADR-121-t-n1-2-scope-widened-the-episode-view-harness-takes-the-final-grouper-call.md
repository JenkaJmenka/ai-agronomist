# ADR-121: T-N1-2 scope widened: the episode-view harness takes the final grouper call, not the only one

- Status: proposed (2027-01-02)
- Goal owner: Eugene
- Deciders: architect, on the orchestrator's brief
  `analysis/detection-refactor/t-n1-2-scope-brief-2027-01-02.md`
- Amends: task `T-N1-2` only (`files_scope`, one added passage of `spec`, one amended and four added
  acceptance criteria, `notes`, `status`, `passes`). ADR-101 sections 11.17 and 11.18 (rule SR1, the product
  rule of 11.18.3, the gates D106 and D107, the Mac run M23 and its reading) are unchanged.
- Tasks: `T-N1-2` in `.agents/tasks.json`. No task added or removed. `T-N1-2c` is untouched.
- Precedent: ADR-108, ADR-115, ADR-116, ADR-119 (a scope-widening pass after a measured failure outside
  `files_scope`); ADR-101 section 11.18.2 D113 (which says this is the path).

## 0. What was read

Read on 2027-01-02: the brief; `tasks/done/worker-T-N1-2.json` (done, commit `05f6ea3c`) and
`tasks/done/verifier-T-N1-2.json` (PASS); ADR-101 section 11.18 (whole); the task record of `T-N1-2`;
in the main checkout `tests/api/_episode_view_fixtures.py` (whole), `tests/api/test_episode_view_parity.py:1-112`,
`tests/api/test_a8_fault_type_column.py:1-130`, `tests/api/test_recovery_tag_fixture_a.py:1-60`,
`src/api/services/upload_portions.py:670-856`, `src/api/schemas/sensor_data.py:371-401`; in the task worktree
`.claude/worktrees/T-N1-2`: `src/api/services/upload_portions.py:336-375`,
`tests/api/_episode_view_fixtures.py:94-161`, the lines of `src/api/services/cold_run_upload.py` that name
`episodes` or `finalize_scores`; the hits of the searches in section 2.

The architect has no shell: nothing was run. The CI log of PR 502 was not read; the failing assertion and the
list of failing files are the brief's. The worktree was read as found; that it stands at `05f6ea3c` was not
checked.

## 1. What happened

`T-N1-2` passed its verifier and then failed the merge gate. `tests/api/_episode_view_fixtures.py` wraps
`upload_portions.group_alerts_into_episodes` in a spy (`:96-113`), asserts exactly one recorded call (`:154`)
and builds the detection-time view from `captured[0]` (`:158`). The task's function
`_drop_single_noise_hits` calls the grouper through the same module name (worktree `upload_portions.py:353`),
so one upload now records two calls and the assertion fails at fixture setup.

The order of the two calls inside `_finalize_scores_shared` (worktree line numbers):

| Call | Where | Input | Where its episodes go |
|---|---|---|---|
| first, `captured[0]` | `:772` → `_drop_single_noise_hits` `:353` | the noise hits alone, after the fault-window suppression, **before** the drop | nowhere but the drop: they decide which hits leave |
| last, `captured[-1]` | `:862` | `high_anomalies` of every detector, with the completed faults and open freezes | `response.episodes` (`:867-869`), the list the upload stores and returns |

The first call is made on every upload, also with no noise hit (the function calls the grouper before it looks
at the result), so the count is two on every upload of the branch. `run_cold_run_upload` calls the final step
once (`cold_run_upload.py:365`) and, by the lines that name `episodes`, passes `response.episodes` on without
rebuilding it. `calibration_screen.py:33` imports the grouper under its own module name; the spy does not see
that call.

Why neither the worker nor the verifier saw it: the three test files are not in the acceptance command of the
task and `affected-tests.sh` did not select them. ADR-101 section 11.18.7 named the risk (nothing was run by
the plan; a test outside the scope stops the work). The plan's pin search of section 11.18.1 F97 looked for
stored outputs and missed a harness that counts calls. That is this pass's correction.

## 2. Search for other wrappers and counters

Grep over `tests/` of the main checkout and of the task worktree for: `group_alerts_into_episodes`;
`_episode_view_fixtures`; `_capture_detection_episodes`; a `patch`, `setattr`, `spy` or `wraps` on a line
that names `upload_portions`, `episode_grouper` or `calibration_screen`; `call_count`; `captured[`; the
fixture names of the helper.

| Place | What it does | In `files_scope` |
|---|---|---|
| `tests/api/_episode_view_fixtures.py:96-113`, `:154`, `:158` | spies on the grouper inside the upload path, pins one call, takes the first | **added by this ADR** |

Files that import the helper and so fail at setup; **none is edited**:

- `tests/api/test_episode_view_parity.py:52-58` (`both_views`, `query_episodes`,
  `query_episodes_without_records`, `views_without_episode_records`)
- `tests/api/test_a8_fault_type_column.py:28-36` (`both_views`)
- `tests/api/test_recovery_tag_fixture_a.py:27-32` (`both_views`, `all_query_episodes`, `query_episodes`)

Read and found not to wrap or count:

- `tests/api/test_episode_grouping.py`, `tests/models/test_episode_duration_fallback.py`,
  `tests/models/test_episode_span_contract.py`, `tests/models/test_stuck_episode_duration_sources.py`, the
  worktree's `tests/api/test_upload_single_noise.py`: they call the grouper directly.
- `tests/api/test_lstm_switch_followup.py:206`, `tests/api/test_lstm_switch_upload.py:205`: they patch the
  threshold calibration of `upload_portions`, not the grouper.
- `tests/api/_recovery_tag_fixtures.py:175` and its users: another `query_episodes`, a plain function on the
  query side; no spy.
- every `call_count` hit under `tests/` counts something else (connectors, supervision, model fits, the
  detector mock).

No other test wraps or counts grouper calls. A test that reaches the same assertion through an import the
search cannot see is not ruled out; the three files above are the only importers of the module by name.

## 3. Decisions

### D1. `tests/api/_episode_view_fixtures.py` enters T-N1-2's `files_scope`; the task stays one task

`tests/` is qa-engineer's row; `CLAUDE.md` lets a worker edit the tests of its own change when `files_scope`
lists them. The helper pins the number of grouper calls that T-N1-2 changes.

| Option | For | Against |
|---|---|---|
| **A. Widen T-N1-2 by this one file (chosen; the brief's instruction; ADR-116 D1)** | The PR is green on its own; the revert stays one squash-merged commit (ADR-101 D110) | A `src/api/` worker edits a shared test harness |
| B. A separate qa-engineer task for the helper | Keeps the owner row literal | With "at least one, take the last" it could land first, but then it is a second PR and a second commit before a change the brief wants as one task. Rejected by the brief |
| C. Keep the helper; make the new call invisible to the spy (another import name, or the grouper's module called directly) | No test edit | Changes the `src` edit the verifier passed, to suit a test. The brief says no change to the `src` edit. Rejected |
| D. Skip or xfail the three files | Smallest | Switches off the stuck-fault view pins. Rejected |

### D2. The call the tests mean is the final one; the helper takes `captured[-1]` and pins no count

The helper's purpose (its docstring, `:14-19`) is the detection-time dataclasses of the episodes the upload
returns. That is the last call of the table in section 1. The assertion becomes "at least one call was
recorded", and the view is built from `captured[-1]`.

| Option | For | Against |
|---|---|---|
| **A. At least one call, take the last (chosen; the brief's wording)** | True before and after SR1, and after a revert of it; no later pre-grouping breaks the harness | Position alone does not prove the last call is the final grouping: see D3 |
| B. Pin exactly two calls, take the second | Fails when any call is added | Fails on the revert of T-N1-2 as well, so the revert would no longer be one commit that restores its pins; the count is an implementation detail of another function |
| C. Pick the call by its arguments (the one given `completed_faults`) | Says which call is meant | Ties the harness to the keyword names of the call site; D3 gives the same certainty from the result |

### D3. One added assertion ties the captured list to the response

"The last call" is the final grouping only while nothing calls the grouper after it. The helper therefore
asserts, before it builds `BothViews`, that the list of `(channel, detector, start instant)` of
`captured[-1]` equals the same list of `response.episodes`, in order. The instants are compared through the
helper's own `instant()`, so a text form cannot read as a difference. This is what makes `BothViews.detection`
provably the episodes `BothViews.response` carries, which is what the brief asks to make sure of.

For: a later grouper call after the final one fails at setup with a clear message instead of feeding the pins
another list; the verifier gets a mutation that fails (taking `captured[0]` on the branch: the noise-only list
holds no stuck episode, the response holds the fixture's stuck episodes). Against: three more lines in a
harness, and it overlaps
`test_episode_view_parity.py::TestViewIdentity::test_response_and_dataclass_agree_on_the_episode_set`, which
compares the stuck start texts only. The overlap is accepted: that test fails inside one file, the harness
assertion protects all three.

### D4. Docstrings of the helper follow; the three test files do not change

The module docstring (`:14-19`) and the docstring of `_capture_detection_episodes` (`:97-103`) speak of "the
call". Both are reworded: every grouper call of the upload path is recorded in order, the last is the final
grouping, an earlier one is the grouping of the noise hits for rule SR1. Nothing else of the file changes:
the spy, `BothViews`, the fixtures and the constants stay. `test_episode_view_parity.py:7-9` says the grouper
"groups the alerts `finalize_scores` produced"; that is still true of the final call and is left alone.

### D5. Acceptance: one criterion amended, four added

- Amended: the name-only criterion now lists the helper as a third required file.
- Added: the three test files pass with the same per-test outcomes as on `origin/main`; grep checks on the
  helper and an empty diff of the three test files; a reading check of the helper's diff against D2 to D4;
  two mutation checks (taking the first call fails; with the SR1 call removed the three files still pass, so
  no count of two is pinned).

No other criterion changed. No number of tests is a target.

### D6. `status` to `todo`, `passes` to `false`, `attempts` unchanged; the worker continues on the branch

The brief orders `status: todo` and `attempts` unchanged (0: no verifier FAIL happened; the red CI is the
merge gate, not a verdict). **`passes` is also set to `false`, which the brief does not name.** The recorded
PASS was for the diff of `05f6ea3c`; the diff will change, and the amended criteria were never verified.
Leaving `passes: true` beside `status: todo` would let `T-N1-2c` (which depends on this task) read a pass that
no verifier gave for the final diff. If `dispatch.sh` treats the pair differently, the orchestrator says so;
the field is the architect's to write under `.agents/README.md`.

The worker continues on `agent/T-N1-2` from `05f6ea3c`; the `src` edit and `test_upload_single_noise.py` are
not reopened.

## 4. Not changed

Rule SR1 and ADR-101 section 11.18.3; `_drop_single_noise_hits` and its one call; the ten named tests; every
other acceptance criterion; `depends_on`, assignee, model; the stop rules of the spec (any failing test
outside the scope still stops the worker); Eugene's yes for the behaviour change before the merge (D107, still
open in this plan); the Mac run M23 and its reading; `T-N1-2c`. The plan commit needs the trailer
`agent-role: architect` (the orchestrator commits).

## 5. Open points

1. Nothing was run and the CI log was not read. If the run on PR 502 holds a failure outside the three files,
   the worker's step 0 of this round stops on it and another pass is needed.
2. The helper's three users were not in any local check of the first round. The amended acceptance names
   them; the CI full suite remains the gate.
3. The verifier's note of the first round stands: comparing a group's start and end as text only is an
   equivalent mutant of the rule (the grouper writes both in one form). Not part of this pass.
4. This ADR took the number 121 as the next free one in the main checkout; numbers on unmerged branches were
   not read.
