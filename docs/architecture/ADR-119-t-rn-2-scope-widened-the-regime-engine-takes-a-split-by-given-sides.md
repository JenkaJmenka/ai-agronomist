# ADR-119: T-RN-2 scope widened: the regime engine takes a split by given sides

- Status: proposed (2027-01-01)
- Goal owner: Eugene
- Deciders: architect, on the orchestrator's brief
  `analysis/detection-refactor/t-rn-2-scope-brief-2027-01-01.md`
- Amends: task `T-RN-2` only (`files_scope`, passages of `spec`, `acceptance`, `notes`) and ADR-101
  section 11.13 (new sub-section 11.13.10; two sentences of 11.13.8 marked as amended).
  Rule RN1 (11.13.4), its reading (11.13.5), rule RP1 and its reading (11.13.6) are unchanged.
- Tasks: `T-RN-2` in `.agents/tasks.json`. No task added or removed. `T-RN-1` (done, PR 481) is not edited.
- Precedent: ADR-115, ADR-116 (a blocked worker, one closed widening, a search for the same gap elsewhere).

## 0. What was read

Read on 2027-01-01: the brief; `tasks/done/worker-T-RN-2.json` (status `blocked`, nothing written) and
`tasks/done/verifier-T-RN-2.json` (a FAIL on an empty diff; the brief says it is no verdict on code);
ADR-101 section 11.13 (whole); the records `T-RN-1`, `T-RN-1c`, `T-RN-2`, `T-RN-2c`; and, **in the worktree
`.claude/worktrees/T-RN-2/`** (the verifier's evidence says its HEAD is `e575362b`, equal to `origin/main`,
the merge of PR 481): `tests/research/control_set/regime_probe.py` (whole, 1148 lines),
`test_regime_probe.py:1-215`, `:740-811` and the names of all its tests, `stuck_probe.py:284-313`, `:419-489`,
`setpoint_probe.py:566-568`, `score.py:54-76`, `cases.json` (R02, R05, R11 to R14),
`src/models/site_detection/stuck_tolerant.py:870-1015`, `:1089-1122`, `budget.py:59-83`, the function names
of `registry.py`, `selection.py`, `contracts.py`.

The main checkout does not hold `regime_probe.py` (it is behind `origin/main`); every line number of that
file below is of the worktree copy. The architect has no shell: nothing was run. The worker's measurements
are quoted as the worker's.

## 1. What the worker found

`fit_cells` splits a cell only at the **median** of a numeric column (`regime_probe.py:255-257`:
`cut = median`, `high = v > cut`, `low = v <= cut`). A regime has two words, not a level. Coded as two
numbers, the median equals the upper number whenever the higher-coded regime holds most of the parent's clean
samples; the `high` side is then empty and the split is not made. The worker measured it: 6 clean weeks, every
hour 3 of 5 samples demanded, both regimes in all 6 weeks: `splits_of` gives `(0, 24)` with demanded coded
1.0 and `(24, 24)` with demanded coded 0.0. So the split would depend on the coding and on the majority, not
on D58. `run_arm`, `out_of_fold` and `_rule_of` call `fit_cells` themselves (`:404`, `:450`, `:472`, `:486`),
so cells built elsewhere cannot reach the out-of-fold `k` or the fold counts without copying the engine.
The worker stopped by the spec's stop clause. That was right.

## 2. Decisions

### D1. The engine gets one optional keyword, `given_sides`; the default is today's median split

`given_sides` is a sequence of variable words (default `()`). For a word in it, the sides of every split by
that variable are **given by the sign of its column, not by the data**: the cut is the module constant
`GIVEN_CUT = 0.0`, so `high` = a finite reading above 0, `low` = a finite reading at or below 0, and a sample
without a finite reading stays in the parent cell. Everything else of a split is as before: D58's weeks
condition, the side's centre and floored scale, `tried`, recursion.

The closed edit in `tests/research/control_set/regime_probe.py`:

| Place | Change |
|---|---|
| module constants | `GIVEN_CUT = 0.0`, with a comment: a boundary between two side codes, not a level of a reading |
| `_grow` (`:246-269`) | new last parameter `given: frozenset[str] = frozenset()`; line `:255` becomes `cut = GIVEN_CUT if v in given else float(np.median(vals[fin]))`; both recursive calls pass `given` on |
| `fit_cells` (`:272-327`) | keyword `given_sides: Sequence[str] = ()`; passed to both `_grow` calls (`:302`, `:322`). Only when it is not empty: a word not in `variables`, or the rank variable of `by_hour=False`, raises `ValueError` |
| `out_of_fold` (`:398-405`) | keyword `given_sides: Sequence[str] = ()`, forwarded to `fit_cells` |
| `_rule_of` (`:444-450`) | parameter `given_sides: Sequence[str] = ()`, forwarded to `out_of_fold` |
| `run_arm` (`:458-489`) | keyword `given_sides: Sequence[str] = ()`, forwarded to `fit_cells` (`:472`, `:486`) and `_rule_of` (`:475`, `:484`) |
| docstrings | the module docstring and those of the five functions say what the keyword does and that rule RN1 never passes it |

Not changed: `_assign` (it reads `split['cut']`, `:352-353`, and 0.0 is a cut like any other), so
`standardise_cells` and `splits_of` need nothing; the `cells` mapping and the raw arm gain **no key**;
`analyse`, `arms_of`, `build_report`, `verdict_of`, `main`, every constant of RN1.

**Why RN1 is the same, byte for byte.** Every call of rule RN1 reaches the engine through `analyse`
(`:711`, `run_arm` without the keyword) and RN1's tests call the five functions without it. With the empty
default, `v in given` is false for every variable, so `:255` evaluates `float(np.median(vals[fin]))` as today;
no other statement changes. The validation runs only for a non-empty `given_sides`. RN1's existing tests are
not edited (acceptance: the diff of `test_regime_probe.py` deletes no line), so they stay green for the reason
they were green.

| Option | For | Against |
|---|---|---|
| **A. `given_sides` by sign (chosen)** | One changed expression on the rule's path; `_assign` untouched; no number can be passed in, so no typed level on a real reading becomes possible | The engine holds a constant 0.0; the caller must code its two words as a positive number and 0 |
| B. A fixed cut per variable (`cuts={'demand': 0.5}`; the worker's second suggestion) | Same size of edit | Opens exactly what D57 rejected for RN1: a typed level on sun or humidity becomes one argument away; the number would live in the caller |
| C. Sides by word (a text column, sides chosen by equality) | Reads like the rule | `_frame` coerces every column to a number (`:204-211`), `_assign` and `splits_of` walk `high` / `low`: three more functions of RN1's path change |
| D. Build the cells in `pipe_regime_probe.py` | `regime_probe.py` untouched | `run_arm`, `out_of_fold`, `_rule_of` would have to be copied: a second implementation of D59, which the task forbids |
| E. A two-valued coding with today's median | No edit | The worker's measurement: the split depends on the coding and the majority. Not RP1 |

### D2. `regime_probe.py` and `test_regime_probe.py` enter T-RN-2's `files_scope` for that edit only

Same owner as T-RN-1 (qa-engineer, `tests/`). In `test_regime_probe.py` lines are only **added**: four tests
of the new keyword. No existing test is changed, renamed, skipped or removed.

| Option | For | Against |
|---|---|---|
| **A. Widen T-RN-2 (chosen; the brief's instruction)** | One worktree; the engine edit and its only user are verified together | A task named for the pipe probe edits the merged pair module |
| B. A separate task `T-RN-1b`, T-RN-2 depends on it | The engine edit merges alone | A dependent task starts only after merge: one more PR and CI round for six changed lines |

### D3. How the pipe probe calls the engine

The engine frame of a pipe holds `r` and one column `demand`: 1.0 where the regime is `demanded`, 0.0 where
`not_demanded`, NaN where `unknown`. Arm `hour`: `run_arm(data, weeks, variables=())`. Arm `hour_demand`:
`run_arm(data, weeks, variables=('demand',), given_sides=('demand',))`. Side `high` is `demanded`, `low` is
`not_demanded`. Which word is coded above 0 changes no cell, no `z` and no count (the two sides swap names
only); the coding is fixed so that the module has one.

### D4. The regression that RN1 is unchanged is part of T-RN-2's acceptance

Three checks: (1) `test_regime_probe.py` loses no line and passes; (2) a script given in the acceptance runs
RN1's five arm shapes on a closed-formula frame, builds the counts-only report from them, and is run on
`origin/main` and on the branch: the two printed digests must be equal; (3) the same script uploads fixture A
through `make_probe` on both and compares the reports. The script prints digests, not expected values: no
figure is briefed.

### D5. Gaps of the same kind in T-RN-2's spec, closed in the same pass (brief, point 3)

Re-read: ADR-101 section 11.13.6 and the T-RN-2 spec, against `regime_probe.py` as merged.

| # | What the spec assumed | What the module has | Closed by |
|---|---|---|---|
| G1 | a split by regime word | median only (`:255-257`) | D1 |
| G2 | the given split reaches the out-of-fold `k` and the fold counts | `out_of_fold`, `_rule_of`, `run_arm` call `fit_cells` inside (`:404`, `:450`, `:472`, `:486`) | D1 (forwarding) |
| G3 | a regime column of words can be handed to the engine | `_frame` coerces each variable column with `pd.to_numeric(errors='coerce')` (`:204-211`): a word becomes NaN and every sample would stay in the hour cell, silently | D3: numeric coding, stated in the spec |
| G4 | `budget_met` per arm | computed only in the private `_arm_entry` with `src.models.site_detection.budget` (`:904`, `:933`); that module was not in T-RN-2's import rule | spec: `budget_stats`, `meets_budget` added to the allowed imports, used as `:933` |
| G5 | `window` band word, `k_against_hour` | private `_window_word`, `_k_word` (`:892-899`) | spec: the pipe module writes its own two helpers with the same words and imports the public `LOWER`, `EQUAL`, `HIGHER` |
| G6 | the sign of an episode from its mean `z` | `run_arm` returns cells and episodes, no `z` (`:468-489`) | spec: `z = standardise_cells(data, arm['cells'])` on the same frame (`:373-377`), mean of the finite `z` in the closed span |
| G7 | an episode is a span tuple | `run_arm` episodes are mappings `{start, detected, end, ongoing, verdict, rule}` (`:453-455`); only `detect_spans` gives tuples (`:438-441`) | spec: says which form `place_of` reads |
| G8 | the engine accepts the loaded frame | `analyse` drops duplicated timestamps before the engine (`:690`); `_frame` only sorts | spec: the pipe probe drops them the same way |
| G9 | the week number of a fold | a fold holds `start`, not a week (`:488`) | spec: `episodes.week_index` on `episodes.week_origin(file_start)`, as `:953-954` |
| G10 | the registered `stuck_tolerant` detector | not in the engine; `stuck_probe.stuck_detector()` gives it (`stuck_probe.py:421-428`) | spec: reuse it |
| G11 | `stuck_rows` "by inventory role and quantity" | `selection` was not in the import rule | spec: read `role` and `quantity` of the bindings `load_channel_bindings` returns (the attributes `stuck_tolerant.py:886-887` reads); no import |

Read and found to hold, no change: the silent real cases name the pipes under `expected.channels`
(`cases.json` R05, R11, R12, R13; their `silent_channels` are empty), so the spec's reading is right;
`expected.period` exists on R14; the stored `heating_rest` block holds `air`, `setpoint`, `outdoor`, `margin`
(`stuck_tolerant.py:906`, `:940`, `:1178-1180`); an arm on fewer than `SITE_DETECTOR_MIN_CLEAN_WEEKS` clean
weeks is unusable, not absent (`:444-450`); `check_counts_only` rejects a float and a timestamp text.

One wording is made exact and is the architect's literal reading, not a change of RP1: "the expected period"
of a case is `expected.period` start and end as written, **without** the tolerance hours (the tolerance belongs
to the score's matching, `score.py:68-72`; RP1 says "period").

### D6. The stop rule stays

For anything else the engine or a product function cannot do as the spec says, the worker stops and reports.
It does not widen the engine edit of D1.

## 3. Not changed

Rule RN1, its arms, its verdict words and the reading of M14; rule RP1 and the reading of M15; the Mac
commands; `T-RN-1`, `T-RN-1c`, `T-RN-2c`; assignee, model and `depends_on` of `T-RN-2`; no file under `src/`,
no switch, no flag, no Railway variable. `status`, `passes` and `attempts` of `T-RN-2` are not touched by the
architect (the brief says the orchestrator reset them; the file reads `todo`, 0).

M14 has not run. It may run before or after T-RN-2 merges: by D1 and D4 the report is the same. The `commit`
key of the report will differ, as it would for any later commit on `main`.

## 4. Open points

1. Nothing was run. The regression script of D4 was written from reading, not executed. If it stops on
   `origin/main` for a reason of its own, the verifier repairs the script, says so, and runs the repaired text
   on both sides; the criterion is the equality of the two outputs.
2. Whether `episodes.run_upload` runs outside pytest in the agents' environment is not known (the command
   `main` calls it so on the Mac). The script prints `upload could_not_run` in that case; the existing upload
   test, unchanged, then stands for that part.
3. Fixture A stores no clean week (`test_regime_probe.py:783-784`), so its report does not reach `fit_cells`.
   The closed-formula part of the script is the check that does.
4. T-RN-1's verifier criterion "no typed cut exists in the file" was read for RN1. `GIVEN_CUT` is typed and
   RN1 cannot reach it; a later reader of that criterion should read this ADR.
5. The CI full suite has not run on the change. `regime_probe` is named by no file under `tests/`, `src/`,
   `scripts/` or `.github/` other than itself and its test (Grep, 2027-01-01, worktree copy).
6. This ADR took the number 119 as the next free one in the main checkout; numbers on unmerged branches were
   not read.
7. The plan commit needs the trailer `agent-role: architect` (the orchestrator commits).
