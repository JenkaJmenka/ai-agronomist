# ADR-115: T-SP-2 scope widened: the pair-check registry pin follows the sixth kind

- Status: proposed (2026-12-27)
- Goal owner: Eugene
- Deciders: architect, on the orchestrator's brief
  `analysis/detection-refactor/t-sp-2-scope-brief-2026-12-27.md`
- Amends: task `T-SP-2` only (`files_scope`, one passage of `spec`, one acceptance criterion, `notes`).
  ADR-101 section 11.8.9 (rule D24a, the Mac run M6 and its reading) is unchanged.
- Tasks: `T-SP-2` in `.agents/tasks.json`. No task added or removed.
- Precedent: ADR-108 D2 (the same test, when the fifth kind was registered).

## 0. What was read

Read on 2026-12-27 in the main checkout: the brief; `tasks/done/worker-T-SP-2.json` (status `blocked`,
commit `df0ff430` on `agent/T-SP-2`); `tests/models/test_site_detection_pair_checks.py:153-169`;
`tests/models/test_site_detection_contracts.py:41-50`; `tests/models/test_site_detection_kill_switch.py:128-175`;
`tests/models/test_site_detection_switch.py` (whole file); the hits of the search in section 2.

The architect has no shell: nothing was run and the branch `agent/T-SP-2` was not read. Every measurement
quoted is the worker's, on `df0ff430`, 2026-12-27.

## 1. What the worker found

The kind `setpoint_not_reached` is built, registered last and committed with its fourteen tests; STEP 0 passed.
One test outside `files_scope` fails:
`tests/models/test_site_detection_pair_checks.py::test_registered_after_stuck_tolerant_and_alerting_on_for_pr_g3_ids`
compares the registry order with a list of five ids (`:158`). A sixth kind fails it for that reason alone.
The worker stopped by the task's STOP RULE and edited nothing outside its scope. Its run of the 58 test files
that name the registry, the switch or the fifth kind: 1 failed (this test), 709 passed.

## 2. Search for other pins

Grep over `tests/` and `src/` for the kind ids, `registered_detectors`, `_DETECTORS`,
`SITE_DETECTOR_ALERTING_ENABLED` and `SITE_DETECTOR_IDS`; every hit that compares with equality was read.

| Place | What it pins | In `files_scope` |
|---|---|---|
| `tests/models/test_site_detection_contracts.py:43-49` | the full registry order | yes, before this ADR |
| `tests/models/test_site_detection_kill_switch.py:156-162` | the full switch map | yes, before this ADR |
| `tests/models/test_site_detection_pair_checks.py:158` | the full registry order | **added by this ADR** |

No file under `src/` pins the list or the map. Read and found not to pin (a subset check, a lookup by id, or a
value derived from the registry itself):

- `tests/api/llm/test_f1_site_detectors.py:91-93` (`SITE_DETECTOR_IDS` equals the registry's ids, both computed)
- `tests/api/kb/test_seed_content.py:412-416` (two ids are a subset)
- `tests/vendors/test_channel_roles.py:244-260` (loops over every kind; asserts one id is present)
- `tests/models/test_site_detection_crop_assumption.py:57`, `:70`, `:127` (lookup by id)
- `tests/models/test_site_detection_switch.py:77-82` (the ids switched on equal the gate record; the new switch is
  False; registered ids are a subset of the switch keys). In scope already; the worker did not need to change it.
- `tests/models/test_site_detection_pair_checks.py:565-566` (the kinds with a `residual_view`; the new kind has none)
- `tests/api/test_site_detection_invariance.py:383-384` (a superset check on four ids)
- `tests/research/control_set/test_schema.py:464-465` (the sources of `types.json`; holds the new source since T-SP-1)
- `tests/research/product/` (its own id tuples, not the registry)

The search agrees with the worker's measurement: one failing test.

## 3. Decisions

### D1. `tests/models/test_site_detection_pair_checks.py` enters T-SP-2's `files_scope`

`tests/` is qa-engineer's row, but `CLAUDE.md` lets a worker edit the tests of its own change when
`files_scope` lists them. The test pins the registry that T-SP-2 changes, so the task stays with one owner
(ml-engineer).

| Option | For | Against |
|---|---|---|
| **A. Widen T-SP-2 by this one file (chosen; the brief's instruction; ADR-108 D2 did the same)** | One change in one worktree; the branch is green on its own | A `src/models/` worker edits one more line under `tests/` |
| B. A separate qa-engineer task | Keeps the owner row literal | `agent/T-SP-2` stays red until a second branch lands; neither branch passes alone, because the pin must change in the same commit as the registry |
| C. Loosen the pin (prefix or subset check) | No later edit for a seventh kind | Weakens the test: a reordered or dropped kind would pass. Rejected |

### D2. The edit is closed

`"setpoint_not_reached"` is added as the last entry of the list at `:158`. Nothing else of the file changes:
the lookback loop over the three pair checks (`:159-164`, selected by id since ADR-108 D2) and the four switch
assertions (`:166-169`) stay; the list is not turned into a set, a slice or a prefix check; no skip, no xfail.

### D3. The acceptance criterion on the existing test files names four files

It said "the three existing files under tests/models/ named in files_scope". With a fourth file in scope the
count would be wrong and the new edit would be checked by no criterion, so the sentence now names the four
files. It also says that a removed line is acceptable only when the same line is re-added with the new id:
the list at `:158` is on one line, so the diff shows it as one line removed and one added. No other
criterion changed. The brief said to change nothing else of the plan; this is the one consequence of the
widening and is listed here so that it is not read as a silent change.

### D4. The worker continues on `agent/T-SP-2` from `df0ff430`

The built work is kept and nothing of the kind changes. `status`, `passes` and `attempts` are not touched by
the architect; no verifier has run, so no attempt is spent.

## 4. Not changed

Rule D24a; every other acceptance criterion; `depends_on`, assignee, model; the STOP RULE (it stays in force
for any further test outside the scope); the Mac run M6 and its pre-registered reading; every other task.
The plan commit needs the trailer `agent-role: architect` (the orchestrator commits).

## 5. Open points

1. The CI full suite has not run on the branch. A test that reaches the registry without naming it could
   still fail there; the search of section 2 cannot rule that out. The STOP RULE covers it.
2. `web/` was searched only for the kind ids under `web/src` and `web/e2e` (no hit). It belongs to
   frontend-engineer and is not part of this task.
