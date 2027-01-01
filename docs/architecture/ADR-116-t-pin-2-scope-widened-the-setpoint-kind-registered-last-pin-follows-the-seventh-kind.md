# ADR-116: T-PIN-2 scope widened: the setpoint kind's "registered last" pin follows the seventh kind

- Status: proposed (2026-12-28)
- Goal owner: Eugene
- Deciders: architect, on the orchestrator's brief
  `analysis/detection-refactor/t-pin-2-scope-brief-2026-12-28.md`
- Amends: task `T-PIN-2` only (`files_scope`, one added passage of `spec`, one amended and one added
  acceptance criterion, `notes`). ADR-101 sections 11.9.2 and 11.9.8 (rule D25a, the Mac run M8 and its
  reading) are unchanged.
- Tasks: `T-PIN-2` in `.agents/tasks.json`. No task added or removed.
- Precedent: ADR-115 (T-SP-2, the sixth kind), ADR-108 D2 (the fifth kind).

## 0. What was read

Read on 2026-12-28 in the main checkout: the brief; `tasks/done/worker-T-PIN-2.json` (status `blocked`,
commit `06978b18` on `agent/T-PIN-2`); `tests/models/test_site_detection_setpoint_check.py:1-34`, `:280-319`;
`tests/models/test_site_detection_contracts.py:36-55`; `tests/models/test_site_detection_kill_switch.py:126-177`;
`tests/models/test_site_detection_switch.py:70-106`; `tests/api/kb/test_seed_content.py:404-416`;
`tests/vendors/test_channel_roles.py:200-260`; `tests/api/test_regime_periods_control_cases.py:1-30`;
`src/models/site_detection/registry.py` (whole file); the hits of the searches in section 2.

The architect has no shell: nothing was run and the branch `agent/T-PIN-2` was not read. Every measurement
quoted is the worker's, on `06978b18`, 2026-12-28. The main checkout holds six kinds; the seventh exists only
on the branch.

## 1. What the worker found

The kind `pinned_at_limit` is built, registered last and committed with its eighteen tests; STEP 0 passed.
One test outside `files_scope` fails:
`tests/models/test_site_detection_setpoint_check.py::test_the_kind_is_registered_last_and_its_alerting_switch_is_off`
asserts that the last registered kind is `SetpointNotReachedCheck` (`:291-292`). T-SP-2 wrote that test
yesterday; ADR-115's search ran before the file existed, so it could not list it. The worker stopped by the
STOP RULE and edited nothing outside its scope. Its runs: the affected-tests list without `-x`: 1 failed,
716 passed, 28 xfailed (`tests/parity` included); `tests/models tests/api tests/research/control_set` with
`-k 'site_detect or pinned or setpoint or control_set'`: 1 failed, 1023 passed, 3 skipped. Both failures are
this test.

## 2. Search for other pins

Grep over `tests/` and `src/` (Python files, then every other file type under `tests/`) for: every kind id;
`registered_detectors`, `_DETECTORS`, `SITE_DETECTOR_ALERTING_ENABLED`, `SITE_DETECTOR_IDS`; "registered last"
and its variants; an index from the end (`[-1]`, `[-2]`) or a `len(...)` comparison on the registry, the ids
or the switch map; a count of kinds in words ("five kinds", "sixth kind", "registration order").
`tests/unit/`, `tests/parity/`, `tests/db/`, `tests/live/` and `tests/workers/` hold no hit for the registry,
the switch map or a site-kind id. Every hit that compares with equality, an index or a count was read.

| Place | What it pins | In `files_scope` |
|---|---|---|
| `tests/models/test_site_detection_contracts.py:43-50` | the full registry order | yes, before this ADR |
| `tests/models/test_site_detection_kill_switch.py:156-163` | the full switch map | yes, before this ADR |
| `tests/models/test_site_detection_pair_checks.py:158` | the full registry order | yes, before this ADR |
| `tests/models/test_site_detection_setpoint_check.py:291-292` | the last registered kind | **added by this ADR** |
| `tests/api/test_regime_periods_control_cases.py:9` | module docstring: "The real registry runs: all five kinds" (prose, no assertion; already wrong with six) | **added by this ADR** |

No file under `src/` pins the list, the map, the count or the last position (`registry.py:29` says "in
registration order" and names no kind). Read and found not to pin:

- `tests/api/llm/test_f1_site_detectors.py:91-93`, `tests/api/test_site_detection_alerts.py:43` (ids computed
  from the registry)
- `tests/api/kb/test_seed_content.py:412-416` (two ids are a subset; chunk detectors are members)
- `tests/vendors/test_channel_roles.py:244-260` (loops over every kind; asserts one id is present)
- `tests/models/test_site_detection_crop_assumption.py:57`, `:70`, `:127` (lookup by id)
- `tests/models/test_site_detection_switch.py:77-82` (the ids switched on equal the gate record; registered ids
  are a subset of the switch keys). In scope already; the worker did not need to change it.
- `tests/models/test_site_detection_pair_checks.py:565-566` (the kinds with a `residual_view`)
- `tests/models/test_site_detection_kill_switch.py:166-177` (key sets compared with each other, both computed)
- `tests/api/test_site_detection_invariance.py:383-384` (a superset check; every switch off after a patch)
- `tests/api/test_site_detection_setpoint_kind.py:72`, `:196`, `:214` (the registry with and without the
  setpoint kind; the new kind is on both sides)
- `tests/api/test_site_detector_mute_api.py:24`, `tests/api/test_site_detectors_api.py:237-242` (their own
  patched switch maps)
- `tests/models/test_site_detection_pair_checks.py:164`, `test_site_detection_stuck_min_duration.py:196` (a
  kind's own lookback; no maximum over the registry)
- `tests/research/control_set/test_schema.py:464-465`, `:481` (the sources and the number of types of
  `types.json`; hold `pinned_at_limit` since T-PIN-1) and `test_schema.py:133` (the number of cases)
- `tests/research/product/` (its own id tuples; `>=` checks)
- `tests/research/results/*.json` (recorded outputs of past runs, compared with nothing)

The search agrees with the worker's two measurements: one failing test.

## 3. Decisions

### D1. `tests/models/test_site_detection_setpoint_check.py` enters T-PIN-2's `files_scope`

`tests/` is qa-engineer's row, but `CLAUDE.md` lets a worker edit the tests of its own change when
`files_scope` lists them. The test pins the registry position that T-PIN-2 changes, so the task stays with
one owner (ml-engineer).

| Option | For | Against |
|---|---|---|
| **A. Widen T-PIN-2 by this file (chosen; the brief's instruction; ADR-115 D1, ADR-108 D2)** | One change in one worktree; the branch is green on its own | A `src/models/` worker edits three more lines under `tests/` |
| B. A separate qa-engineer task | Keeps the owner row literal | Neither branch passes alone: the pin must change in the same commit as the registry |
| C. Register `pinned_at_limit` before `setpoint_not_reached` | No test edit | Changes the spec's order and three pins already edited on the branch; the runner's order of rows would differ from the plan for no product reason. Rejected |
| D. Drop the position from the setpoint test | No later edit for an eighth kind | Weakens the test: a reordered registry would pass. Rejected; the brief says weaken nothing |

### D2. The edit in the setpoint test is closed

In `test_the_kind_is_registered_last_and_its_alerting_switch_is_off` the two assertions on `kinds[-1]`
(`:291-292`) become the same two on `kinds[-2]`, and one assertion is added after them: the last kind's id is
`pinned_at_limit`. The test then pins both positions, which is more than before. Nothing else of the file
changes: the count assertion (`:293`), the switch assertion (`:294`), the class attributes (`:295-300`) and
the loop (`:301-309`) stay; no skip, no xfail.

The test keeps its name, though "registered last" is no longer true of the setpoint kind. For: T-SP-2's
closed record and its mutation check name the test, and the brief asks for the assertion only. Against: the
name misleads a reader until it is renamed. A rename is a qa-engineer follow-up, not planned here.

### D3. The docstring count in `tests/api/test_regime_periods_control_cases.py:9` is corrected in the same pass

The brief asks for every doc-string that pins the count of kinds. This one says "all five kinds"; it was
wrong since T-SP-2 and cannot fail a run. The file enters `files_scope` for one phrase: `all five kinds`
becomes `every registered kind`, so that no later kind needs the edit again. No code line changes; the
sentence may be re-wrapped.

| Option | For | Against |
|---|---|---|
| **A. Include it, one phrase (chosen; the brief's wording)** | The brief's one pass is complete; the prose stops going stale | An ml-engineer task touches a docstring under `tests/api/` |
| B. Leave it and report it | Smallest diff | The brief said to include doc-strings; a second pass for a phrase |

### D4. Acceptance: one criterion amended, one added

The criterion on the existing test files under `tests/models/` said every changed line "only adds the id to a
pinned list or map". The setpoint test's edit is not of that form, so the criterion now excepts that file,
and a new criterion checks the two new edits: the exact form of D2, the docstring-only change of D3, the
setpoint test file passing, and one mutation (the new kind moved before the setpoint kind makes the test
fail). No other criterion changed. The brief said to change nothing else of the plan; these are the
consequences of the widening and are listed here so that they are not read as a silent change.

### D5. The worker continues on `agent/T-PIN-2` from `06978b18`

The built work is kept and nothing of the kind changes. `status`, `passes` and `attempts` are not touched by
the architect; no verifier has run, so no attempt is spent.

## 4. Not changed

Rule D25a; every other acceptance criterion; `depends_on`, assignee, model; the STOP RULE (it stays in force
for any further test outside the scope); the Mac run M8 and its pre-registered reading; every other task.
The plan commit needs the trailer `agent-role: architect` (the orchestrator commits).

## 5. Open points

1. The CI full suite has not run on the branch. A test that reaches the registry without naming it could
   still fail there; the search of section 2 cannot rule that out, and the worker's two runs did not cover
   all of `tests/api/`. The STOP RULE covers it.
2. The setpoint test's name (D2) now says "registered last" of a kind that is second to last.
3. `web/features/anomalies/components/DetectorEpisodeCard.tsx:16`, `:31` hold a name and a text per kind id
   and have no entry for `setpoint_not_reached` or `pinned_at_limit`. Both kinds are shadow and reach no
   card. It belongs to frontend-engineer and is not part of this task (ADR-101 section 11.9.6 already says
   the card name is not planned).
4. This ADR took the number 116 as the next free one in the main checkout; numbers on unmerged branches were
   not read.
