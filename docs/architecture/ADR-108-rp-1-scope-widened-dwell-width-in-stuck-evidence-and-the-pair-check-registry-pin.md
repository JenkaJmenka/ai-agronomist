# ADR-108: RP-1 scope widened: `dwell_width` joins the stuck_tolerant evidence, and the pair-check registry pin follows the fifth kind

- Status: proposed (2026-12-23)
- Goal owner: Eugene (standing rule of 2026-12-23: "choose the recommended option")
- Deciders: architect
- Amends: task `RP-1` only (`spec`, `files_scope`). ADR-107 D1 to D8 are unchanged; this ADR fills in how D6's
  "limit-rest zone" is read from an episode.
- Tasks: `RP-1` in `.agents/tasks.json`. `RP-2` to `RP-6` are unchanged.
- Number: 108. Written on 2026-12-23 under the number 103 and renumbered the same day together with ADR-107 (written under the number 102), because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7).

## 0. What was read

Read on 2026-12-23 in the main checkout: `tasks/done/worker-RP-1.json` (status `blocked`, commit `fe6ed151`
on `agent/RP-1`), `src/models/site_detection/stuck_tolerant.py:976-1030` and the `dwell_width` lines
(`:264-300`, `:939-962`, `:986`), `tests/models/test_site_detection_pair_checks.py:153-166`,
`tests/models/test_site_detection_stuck_tolerant.py:352-364`, `test_site_detection_stuck_limit_rest.py:37`,
`:252-260`, `test_site_detection_stuck_min_duration.py:42-50`, `test_site_detection_stuck_heating.py:42-50`,
ADR-107 D6 (`:93-106`), and a search for `frozen_level` / `dwell_width` under `src/api`, `tests/api`, `web/src`.

The architect has no shell: nothing was run, and the branch `agent/RP-1` was not read. Every measurement
quoted is the worker's, on `fe6ed151`, 2026-12-23.

## 1. What the worker found

1. **Item (4) cannot be built from the evidence as it is.** ADR-107 D6 silences a humidity `stuck_tolerant`
   episode only when its flat level is in the limit-rest zone. The zone is "within `dwell_width` of the limit
   level" (`stuck_tolerant.py:280`, `:300`), with `dwell_width = min(tolerance, noise_floor)` (`:940`).
   `assumes_crop(bound, context, episode)` gets no params. The evidence (`:1018-1026`) carries `frozen_level`
   and `tolerance` but not `dwell_width`. Four test files pin the exact evidence-key set and were outside
   `files_scope`. The worker stopped instead of using `tolerance` (by its report up to 8x wider).
2. **A registry pin outside the scope.** `test_site_detection_pair_checks.py:158` pins the four-id list and
   `:159-161` requires every kind after the first to have the pair-check lookback. The fifth kind
   (`activity_in_empty_house`, lookback = its air-rise window) breaks both. Worker's measurement of AC2:
   1 failed (this test), 246 passed.

Everything else of RP-1 is built and committed (21 of the 24 named tests).

## 2. Decisions

### D1. The evidence of a `stuck_tolerant` episode gains one scalar, `dwell_width`

The value is the width `detect` passed to `_core` (`:986`: params `dwell_width`, else `tolerance`).
`assumes_crop` reads `frozen_level` and `dwell_width` from the evidence and returns False when either is
missing or not finite.

| Option | For | Against |
|---|---|---|
| **A. Add `dwell_width` to the evidence (chosen; the worker's recommendation)** | The episode carries the exact width the rule used; no signature change; one scalar | Four key-set pins change; episodes stored before this change have no `dwell_width` |
| B. Use evidence `tolerance` as the width | No test edit | A different, wider zone than the rule's: a humidity sensor frozen near but not at the limit would be silenced. D6 says that case stays on |
| C. Pass params into `assumes_crop` | No evidence change | Changes the D6 contract and the RP-3 runner call; params may have been recalibrated since the episode (ADR-107 D5), so they need not be the ones that produced it |

Consequences:

- An episode stored before this change has no `dwell_width`, so `assumes_crop` is False and it is not silenced.
  This fails toward keeping the alert, which is D6's default for anything not declared. D6 acts at write time on
  new episodes, so this matters only if a later reader asks about old rows.
- API facts are not expected to change: the tests pin them by named keys
  (`tests/api/test_detector_evidence_e2e.py:88`, `test_detector_evidence_api.py:202`), and
  `episode_repeats.py:90` reads `dwell_width` from params, not evidence. Not verified by a run; the RP-1 spec
  already tells the worker to list any `tests/api` failure raw.
- The stored evidence grows by one float per episode. No list, no series.

### D2. The four evidence-key pins and the pair-check registry pin enter RP-1's `files_scope`

`tests/` is qa-engineer's row, but `CLAUDE.md` lets a worker edit the tests of its own change when
`files_scope` lists them. All five files test ml-engineer modules that RP-1 changes, so RP-1 stays with one
owner. The alternative, a separate qa-engineer task, would leave `agent/RP-1` red on AC2 until a second
branch lands and would split one change over two worktrees.

The edits are closed:

- Four `test_site_detection_stuck_*.py` files: `dwell_width` is added to the pinned key set. In
  `test_site_detection_stuck_tolerant.py` one assertion is added next to `:364`: the evidence `dwell_width`
  equals the params `dwell_width`. Without it the new key's value would be pinned by nothing.
- `test_site_detection_pair_checks.py:156-161`: the id list gains `activity_in_empty_house` as the last
  entry; the lookback loop runs over the three pair checks, selected by `detector_id`, not by position.
  A slice `[1:4]` would pass again unnoticed if the registry order changed; selection by id keeps the
  assertion about what it names. Both assertions of the loop stay.

### D3. The worker continues on `agent/RP-1` from `fe6ed151`

The built work is kept. Item (4) and its three tests are now required; the acceptance criteria are unchanged
(AC1 already counts the 24 cases, AC2 the `site_detection` run, AC6 mutation (4)).

## 3. Not changed

Acceptance, `depends_on`, assignee, model, `status`, `passes`, `attempts` and `notes` of RP-1; every other
task. The plan commit needs the trailer `agent-role: architect` (the orchestrator commits; the architect has
no shell).

## 4. Open points

1. The limit level itself: the worker reported only the width as missing, so the level is taken to be
   readable from the binding quantity as the existing rule does. If it is not, the worker stops and reports.
2. No run confirms that no test outside the five files pins the full `stuck_tolerant` evidence-key set. The
   search found the exact-set pins only in the four files; `tests/research/product/` builds evidence dicts by
   hand and does not compare key sets with the detector output.
