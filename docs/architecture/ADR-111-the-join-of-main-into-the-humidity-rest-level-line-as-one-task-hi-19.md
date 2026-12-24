# ADR-111: The join of `origin/main` into the humidity rest-level line is one task, `HI-19`

- Status: accepted (plan of 2026-12-24)
- Thread: ADR-090 (humidity rest levels per season), §9.6.6 item 4 and §9.6.7 step 6
- Touches: ADR-107, ADR-108, ADR-109 (regime periods, on `main`), ADR-110 (`HI-18`)
- Written by the architect with Read and Grep only. **No command was run.** The number 111 is the next free one
  in this checkout; a branch of another thread may hold the same number (ADR-106 is the precedent for renumbering).

## 1. Context

ADR-090 §9.6.6 item 4 planned the join as an orchestrator step and said: if git reports a conflict, the
orchestrator stops, because resolving it is implementation in files of two owners, and Eugene names one owner or
the architect plans one task per owner.

The goal of 2026-12-24 reports that a trial merge of `origin/main` into `agent/HI-18` conflicts in three files:

| File | Owner (CLAUDE.md) | What `main` brought | What the line holds |
|---|---|---|---|
| `src/models/site_detection/stuck_tolerant.py` | ml-engineer | `declares_crop_assumption`, `assumes_crop`, the evidence key `dwell_width` (`RP-1`, ADR-108) | rest levels per season, fix A (`max_rest_hours`, the cap), `HI-18` |
| `src/models/site_detection/contracts.py` | ml-engineer | `REGIME_EMPTY`, `REGIME_NO_CROP`, `REGIME_KINDS`, `RegimePeriod`, `SiteContext.regime_periods` (`RP-1`, `RP-9`) | the contract of rest levels per season, `assert_params_value` (ADR-090 D3, D4) |
| `src/api/services/site_detection_runner.py` | backend-engineer | regime periods in the context, clean weeks without marked weeks, stale params, `_call_detect`, the silence step, the continuation step, four public names (`RP-3`, `RP-9`) | rest weeks per season, `_wants_rest_weeks`, the week-levels cache, the merged frame spans (ADR-090 D4, §9.5) |

Read for this plan: this checkout's `site_detection_runner.py:270-600` (it holds main's side), the worktree
`.claude/worktrees/HI-18` at `site_detection_runner.py:312-606`, `tests/research/product/run_season_rest_snapshot.py`
(whole), the test names of both sides, and the verdict `tasks/done/verifier-HI-18.json`. I did not see the conflict
hunks themselves.

## 2. Decisions

### D1. One task, one owner: ml-engineer

`HI-19` resolves all three files. Two of them are ml-engineer's; the runner is backend-engineer's.

| Option | For | Against |
|---|---|---|
| **One task, ml-engineer (chosen, by the goal)** | A merge commit cannot be split: git makes one commit from one index. The larger part of the line's code in the conflict is the detector's | One task writes a file of another owner. An exception, as `RP-7` and `RP-9` were (ADR-109 D1) |
| One task per owner | Keeps the table | The first task cannot commit a merge with the runner still in conflict, and the second cannot start from a half merge |
| The orchestrator resolves | No task | CLAUDE.md rule 1 |

This is the goal's choice of owner, recorded here. It is not a precedent. The architect's rule "one task never spans
two owners" is broken on purpose; §4 item 1 asks the orchestrator to confirm it is Eugene's.

### D2. Both sides are kept; the merge decides nothing new

All of main's behaviour stays, and all of fix A stays as reviewed (`HI-17`, `HI-18`). No new constant, no typed
number, no new helper, no rewording beyond joining two docstrings. Where both sides changed one line, the result
has both changes. The cases I could read:

| Place (runner) | Main | The line | Result |
|---|---|---|---|
| `_site_context` | reads the periods, `regime_periods=periods` | unchanged | main's |
| `_calibrate_binding_sync` signature | `ctx` | `ctx, rest_weeks` | the line's (it holds both) |
| check of the params | `assert_json_value(params)` | `assert_params_value(params)` (ADR-090 D3) | the line's |
| out-of-fold detect | `_call_detect(detector, bound, frames[week], fold_params, ctx)` | `detector.detect(bound, frames[week], fold_params)` | main's |
| `_detect_sync` | takes `ctx`, calls `_call_detect` | three arguments | main's |
| `explicit` | filtered with `week_in_regime` | unfiltered | main's |
| pooled `select_clean_weeks` calls | `excluded_spans=excluded_spans` | none | main's |
| keep-params branch | `and not stale` | unchanged | main's |
| rest weeks, frame spans, `rest_weeks` in the thread call | none | the line's | the line's |

### D3. The rest-week selection passes `excluded_spans` too

The line adds a `select_clean_weeks` call that main never saw (`HI-18` worktree, runner `:555-565`). ADR-107 D5
says a week that overlaps a marked period is never a clean week, and `RP-3` built it as "every
`select_clean_weeks` call passes `excluded_spans`".

| Option | Result | Cost |
|---|---|---|
| **The call gets `excluded_spans=excluded_spans` (chosen)** | Main's rule holds for every call of the merged file. Rest levels are never learned in a week marked empty or without a crop | One keyword argument that neither side wrote. No test pins it (§4 item 2) |
| The call stays as on the line | The merge is text only | The merged code breaks ADR-107 D5 for rest weeks: a level of an empty house can excuse a frozen probe later |

Why this is "what the conflict needs" and not new logic: it is the same name, the same value and the same rule as
the two calls above it. With no stored period the value is an empty list and `select_clean_weeks` behaves exactly as
before (`RP-3`), so no existing test and no snapshot scenario can move. The explicit rest weeks need nothing:
`rest_weeks = list(explicit)` reads the list main already filtered.

### D4. How "both sides kept" is checked without the architect's reasoning

- The merge is repeated in a scratch worktree. Every file git merged by itself must equal the task's commit, so the
  worker's hand reaches only the files git reported as in conflict.
- Per conflict file, the lines the result changes against each parent are compared with the lines the other side
  changed since the merge base. They are expected to be the same sets; every difference is listed and read.
- Main's side: the tests of `RP-1`, `RP-3` and `RP-9` for silence and trigger in empty and no-crop periods run on
  the result and on a scratch worktree of main, and the outcomes per test are compared. Their five files must be
  byte for byte main's.
- Fix A's side: the tests of `HI-17` and `HI-18` pass with their two files byte for byte as on `agent/HI-18`.
- The snapshot of `run_season_rest_snapshot` before and after the merge: see D5.

### D5. The snapshot is compared on the detector kinds the base has

The goal asks that the rule-off scenarios equal the base. The tool does not exist on `main`, so the base is
`agent/HI-18`. Main registered a fifth kind, `activity_in_empty_house` (`RP-1`), and the `selected` scenarios run a
plain upload, so I expect rows of that kind in the head file that the base cannot have. **Not measured.**

So: all six scenarios (rule off and rule on) must be equal after the rows and episodes of detector ids absent from
the base file are set aside; those ids are listed and must be kinds that only `main` registers. The evidence of an
episode is not in the snapshot (`run_season_rest_snapshot.py:144-167`), so main's new evidence key does not show.
Any other difference is a FAIL and is reported, not repaired: it would mean the join changed a calibrated value or
an episode, and the architect reads it before anything else happens.

Comparing the rule-on scenarios as well is stricter than the goal and is the direct check that fix A detects as
reviewed.

## 3. Consequences

- `agent/HI-19` is the joined branch. `CS-11`, `HI-6R2` and `HI-10R2` have `agent/HI-17` as base or ancestor. After
  the verifier PASS (never before: lessons.md, T3) the orchestrator brings `agent/HI-19` into `agent/HI-17`, pushes,
  and waits for a green CI full suite (ADR-090 §9.6.6 item 5). `CS-11` STEP 0 already checks that the join is there.
  This plan changes no other task, by the goal.
- The verdict of the task is not the merge gate. CI on the pushed branch is.
- ADR-110 §6 (merge `agent/HI-18` into `agent/HI-17`, then the join) is met in one move: `agent/HI-19` holds both.

## 4. Open points

1. **Owner.** ADR-090 §9.6.6 item 4 says Eugene names the owner of the join. The goal names ml-engineer. If that
   was not Eugene's word, ask him before dispatch.
2. **No test pins D3.** The goal allows edits in the two season-rest test files only where git reports a conflict.
   A test "a marked week is not a rest week" in `tests/api/test_site_detection_runner_season_rest.py` is a follow-up
   for backend-engineer. Until then the argument is checked by reading only.
3. **Stale rest levels.** Main's stale check (`_learned_on_marked_week`, runner `:281-296`) reads the stored budget
   `week_counts`, which holds the pooled weeks only. Season levels learned on a rest week that is marked later stay
   until the next recalibration. This needs new logic and a decision; it is not part of a merge. Humidity `stuck` is
   in shadow, so no alert depends on it today. It belongs on the card of `HI-G2`.
4. **Not known:** whether `git merge` and a merge commit pass the hooks in a worker's worktree (lint-staged on every
   file main brought); how long `affected-tests.sh` runs on a merge; whether a test of the line outside the scope
   fails because of the fifth kind. In each case the worker stops and reports.
