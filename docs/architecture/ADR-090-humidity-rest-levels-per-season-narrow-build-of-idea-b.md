# ADR-090: Humidity rest levels per season: the narrow build of idea B of ADR-065

- Status: **Proposed. Plan only.** Waits for Eugene's approval of the plan before any build task is dispatched
  (goal of 2026-12-16). Tasks `HI-3` to `HI-7` and gate `HI-G2` in `.agents/tasks.json`.
- Deciders: Eugene (the plan; the merge after the read of §6).
- Related: ADR-065 (§3 idea B, §5 the read, §9.2 column B, §12 gate `HI-G1`); ADR-048 D1, D4, §9.2, §9.3;
  ADR-030 §4 (params and evidence are JSON values); ADR-061 D1, D2; ADR-047 D5.
- **Alerting stays off.** No task changes `SITE_DETECTOR_ALERTING_ENABLED`, `SITE_DETECTOR_ALERTING_FORCE_OFF` or a
  Railway variable.
- **Number.** The highest ADR on origin was 089 on 2026-12-16 (renumbered from 085). The architect has no shell and did not list `origin/main`
  or other branches. The orchestrator renumbers if 085 is taken.

## 0. The decision this plan rests on, and what was read

**Eugene, gate `HI-G1`, given in the architect's goal of 2026-12-16 (paraphrase, not his own words):** idea B,
narrow form. Only *add* rest levels from the clean weeks of each season. Keep the one pooled tolerance and window.

**Figures as the goal gives them (measured in `HI-2`, report `tests/research/results/humidity_ideas_report.md` on
`origin/agent/HI-2`):** column B clears 77 of 136 false and 0 of 8 true `stuck_tolerant` humidity episodes, read
**met**; with the rest-level list cut at 8 it clears 41 of 136. **The architect did not read that report.** It is
not in this checkout, and the architect has no shell for `git show`. The record with every figure is the job of
task `HI-G1` (ADR-065 §12), which reads the committed JSON.

Read on 2026-12-16 (Read and Grep only, this checkout):

- `src/models/site_detection/stuck_tolerant.py:1-140, 240-450, 840-1039`;
- `src/models/site_detection/contracts.py:140-187`; `src/models/site_detection/site_context.py:116-145`;
- `src/api/services/site_detection_runner.py:1-110, 220-620`;
- `src/config.py:3005-3047, 3194, 3204`;
- `tests/models/test_site_detection_stuck_context.py:20-170, 295-412`; Grep over `tests/` for `stuck_tolerant`,
  `season`, `stuck_season_ignored`, `SITE_DETECTOR_EVIDENCE_MAX_LIST`;
- `tests/research/product/stuck_noise_check.py:1-200`; `real_data_recheck.py` (Grep);
- ADR-065 in full, ADR-048 §9; tasks `SN-11`, `RG-8`, `HI-1`, `HI-2`, `HI-G1`.

Not read: `origin/main`, the `HI-1` tool (not in this checkout), the `HI-2` report, the tenant file.

## 1. What the 41-against-77 gap means

The cut is `_dwell_values` returning `found[:SITE_DETECTOR_EVIDENCE_MAX_LIST]` (`stuck_tolerant.py:443-444`), the
groups sorted by run count, most frequent first. `SITE_DETECTOR_EVIDENCE_MAX_LIST` is 8 (`src/config.py:3030`).

1. **At least one season has more than 8 rest levels.** 36 false episodes (77 - 41) rest at a level that ranks
   ninth or lower by frequency in its season. The cut drops a level by rank, not by meaning.
2. **With the cut, idea B does not pass ADR-065's own read.** Wilson 95 % of 41/136 has a lower limit of about
   0.23. The upper limit of 0/8 is 0.324 (architect's arithmetic, not run). So the cut form reads *not met*. Only
   the form without the cut was measured as met. ADR-065 §9.2 fixed the read without the cut **before** the run
   and said that a build would have to lift or replace the cut. Lifting it is that decision, not a change after
   the number.
3. **The 8 is not a detector value. It is the contract limit for JSON values** (`contracts.py:153-176`, ADR-030
   §4: "aggregates only, never a series"). The runner checks the params with the same function
   (`site_detection_runner.py:303`). A list of 9 rest levels in the params fails calibration today. So lifting
   the cut needs a contract change, not only a detector change.
4. **The cost of the longer list.** Each rest level clears a band of plus or minus `dwell_width` around it. More
   levels clear more of the humidity range in that season. A probe that sticks inside one of those bands is not
   flagged. The 0 of 8 says nothing about faults that this file does not hold (ADR-065 §3 risk, §1 finding 4).

## 2. Decisions

### D1. Only `relative_humidity` gets rest levels per season

New table `SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES: Tuple[str, ...] = ("relative_humidity",)` in `src/config.py`,
read at call time (the pattern of `SITE_LIMIT_REST_WITHOUT_EXPLANATION`, `:3194`). An empty tuple gives today's
detector exactly.

| Option | For | Against | Choice |
|---|---|---|---|
| Listed quantity only | Only humidity was measured. The other channels keep their measured episodes. | One more table | **yes** |
| Every `stuck_tolerant` channel | No table | Unmeasured on 28 other true episodes; can clear true faults of other channels | no |

### D2. The pooled calibration is untouched; the rest levels per season are a second, additive step

`StuckTolerantDetector.calibrate` and `_calibrate_weeks` stay as they are. The pooled search still picks
`min_hours`, `tolerance`, `min_samples`, `dwell_width` and the pooled `dwell_values` (still cut at 8) from the
weeks the runner gives today. A new public method adds the per-season levels to those params:

`season_rest_levels(bound, params, rest_frames_by_week, context) -> dict`

- It returns a copy of `params` plus the key `dwell_values_by_season` when all hold: the bound channel's
  inventory quantity is in D1's table; `params["usable"]` is true; `context` has a season map; at least one rest
  frame is given. Otherwise it returns a copy equal to `params`.
- Per season of the map: the rest weeks whose `site_context.week_season` is that season. Per week, the rest
  levels are the medians of the runs of
  `_core(week_frame, key, min_hours, min_samples, tolerance, (), dwell_width)` with the **pooled** params. This is
  exactly what `stuck_tolerant.py:941-946` builds as `levels_by_week`, and what `HI-1` column B computes. The
  season's levels are `_dwell_values(levels_by_week, dwell_width)` **without the cut** (D3). A level still needs
  `_DWELL_MIN_WEEKS` = 2 distinct weeks of its season.
- Shape: `{"season_map": {"1": ..., "12": ...}, "seasons": {name: {"weeks": n, "count": k, "over_limit": bool,
  "levels": [...]}}}`.
- New class attribute `rest_levels_per_season = True`, tested with `is True` (the pattern of
  `calibrates_per_season`, `site_detection_runner.py:231-238`).

At detection: for each finite sample, the season is `site_context.season_of(index, stored season_map)` (UTC
month). A flat window at that sample is cleared when its median is within `dwell_width` of a level of that
season. This is OR-ed into `at_dwell` in `_decisions` (`:298-302`), like `heating_explained`. It can only clear
a window. It cannot flag one (ADR-065 §3: it can split an episode in two).

| Option | For | Against | Choice |
|---|---|---|---|
| A separate method after `calibrate` (chosen) | The pooled search is unchanged by construction. `calibrate`'s signature, pinned by `test_calibrate_signature_has_no_fault_input`, is unchanged. Research harnesses that call `calibrate` see no change. | The runner makes one more call per fold | **yes** |
| A fifth argument of `calibrate` | One call | Breaks the pinned signature and the D1 contract of ADR-048 | no |
| Hand all weeks to `calibrate` and let the detector pick | No runner change | Rejected in ADR-048 §9.3: the detector cannot know the runner's week rule | no |
| Per-season tolerance and window as well | The full form | Measured worse: false 357 to 509 (ADR-048 §9.1). Eugene chose the narrow form | no |

### D3. The cut at 8 is lifted for the per-season list only, under a separate params limit

- `_dwell_values` gets a cut switch. Its default still reads `SITE_DETECTOR_EVIDENCE_MAX_LIST` from the module
  **at call time**: the `HI-1` tool patches that module attribute (ADR-065 §9.2), and the pooled list stays cut.
- New `SITE_DETECTOR_PARAMS_MAX_LIST: int = 64` in `src/config.py`. **This is a safety limit, not a tuned value.**
  It was set here before any run of the build. Reason: it is far below the 288 samples of one day at the
  five-minute cadence, so a params list still cannot hold a series. Evidence keeps the limit of 8.
- `contracts.py` gets `assert_params_value(obj)`: the same rules as `assert_json_value`, with the limit
  `SITE_DETECTOR_PARAMS_MAX_LIST`. The runner checks params with it (`:303`). Evidence is still checked with
  `assert_json_value` (`:319`, `site_detector_store.py:251`).
- **A season whose list is longer than the params limit gets no added level** (`levels: []`, `over_limit: true`,
  `count` = the real number). The list is never truncated. A cut by rank is the arbitrary drop that §1 item 1
  describes. An empty list gives today's behaviour for that season.
- `HI-3` STEP 0 reads the number of rest levels per season in the committed `HI-2` report. If one is above 64,
  the task stops as blocked and Eugene decides. The limit is not raised to fit.

| Option | For | Against | Choice |
|---|---|---|---|
| Separate params limit, fail closed (chosen) | Evidence keeps "never a series". The build is the measured form. Over the limit, nothing changes silently. | New constant and function | **yes** |
| Raise `SITE_DETECTOR_EVIDENCE_MAX_LIST` | One line | Also the LLM series limit (ADR-018 §4.3); loosens every evidence check | no |
| Keep the cut at 8 | No contract change | Builds the form that reads *not met* (§1 item 2) | no |
| Store the levels under keys "0".."n" | No contract change | Evades the contract | no |

### D4. The runner gives rest weeks per season only to a kind that opts in

In `_calibrate_detector` (`site_detection_runner.py:402-498`), for a detector that accepts context and has
`rest_levels_per_season is True`, and only with a stored season map:

- **The pooled weeks are unchanged**: the newest `max(8, used + 4)` clean weeks overall (`:405`, `:429-436`).
  `calibrated_from`, `calibrated_to` and `clean_weeks_used` still describe those weeks.
- **Rest weeks**: the union over the season names of
  `select_clean_weeks(..., max_weeks=SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON, week_filter=<season>)`, the
  call shape of `:413-427`. With explicit `clean_weeks`, the rest weeks are those explicit weeks.
- New `SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON: int = 52` in `src/config.py` (ml-engineer's file). On a file
  of one year it selects every clean week of each season. That is what `HI-2` measured (`select_clean_weeks` with
  `max_weeks` = the weeks the file spans plus one, ADR-065 §9.2). It also bounds the cost on a long history.
- The frame is loaded over the union of both week sets. `_calibrate_binding_sync` calls
  `season_rest_levels` after each `calibrate`: once with all rest weeks, and per fold with the rest weeks
  **without the fold week**. No week is detected on with levels that it helped to learn (the out-of-fold rule of
  `:286-310`).
- Without a season map, or for any other kind: today's calls, byte for byte.

### D5. The season map joins `stuck_tolerant`'s context signature, for a listed quantity only

`context_signature` (`stuck_tolerant.py:859-875`) gets the part `"season_rest": {"season_map": ...}` when the
bound quantity is in D1's table and the context has a season map. A saved or edited season map then
recalibrates such a binding (ADR-048 D1).

**This partly reverses ADR-048 §9.2** ("a season map saved or edited no longer recalibrates `stuck_tolerant`").
It does so only for the rest levels of a listed quantity. The tolerance and window stay pooled. Consequence:
after the deploy, every humidity `stuck_tolerant` binding of a site with a stored season map recalibrates once
(new signature).

Known limit: the recalibration gate (`:449-464`) is unchanged. New clean weeks of a season refresh the levels only
when the pooled weeks recalibrate, or when the signature changes.

### D6. Tests that pin today's behaviour

`tests/models/test_site_detection_stuck_context.py` pins "the season map is not read" for a `relative_humidity`
binding (`:301-324`, `:337-357`, `:360-391`). Its autouse fixture (`:40-47`) already empties two tables. It also
empties D1's table, with one docstring line. The meaning of those tests stays: it is ADR-048 §9.2 for every
quantity outside the table. The new behaviour gets its own test file. The other
`tests/models/test_site_detection_stuck_*.py` files may get the same one-line fixture, and nothing else, only
when a test there fails because of D5.

## 3. Differences between the build and what `HI-2` measured, stated before the run

The re-measure (§6) can differ from 77 / 0 for these reasons. None of them is a reason to change a value:

1. **Own week.** `HI-2` left the episode's own weeks out of its season's rest levels. In production the levels come
   from every rest week. An episode in a clean week then helps to clear itself. The build can clear more, in
   sample.
2. **Season per sample, not per onset.** `HI-2` took the season of the onset month. The build takes it per sample
   (UTC month). This differs only for windows across a season boundary (April to May, September to October in
   the default map).
3. **Verdicts move.** The re-measure judges again with REAL-1's rules. When neighbouring episodes disappear,
   S2 and S3 can change the verdict of the rest (ADR-065 §5 limits; ADR-061 §5). The read of §6 therefore uses the
   **reference** verdicts and asks only which reference episodes are still overlapped.
4. **The follow-up line `stuck_season_ignored` will read false.** By design: arm `season_map_only` now differs from
   `no_config` for humidity. This is no regression.
5. **Budget.** Fewer out-of-fold episodes can bring a humidity binding to "budget met". The recheck runner runs with
   `SITE_DETECTOR_ALERTING_FORCE_OFF` unset, so a binding can read `alerting` in the result file. That turns
   nothing on in production. It is reported first (the `SN-11` rule).

## 4. Data caveat: episodes dated 25 to 31 December 2026

The tenant file holds episodes dated 25 to 31 December 2026, after the run of `SN-11` (2026-12-14) and after
today (2026-12-16) (goal of 2026-12-16; ADR-065 §1 counts 2 of the 8 true humidity episodes in December). A
reading cannot come from the future. Possible causes, **not checked**:

- (a) the file was built from another year and its dates moved to 2026 (the name ends in `_fixed`);
- (b) the last days were filled or generated, not measured;
- (c) a parse or time zone fault.

Under (b), episodes in those days, and possibly true ones, rest on data that is not a measurement.

Task `HI-7` checks the cause on the Mac: date range, lines per day in December, lines after the file's own
modification date, and Eugene's account of the file's origin. It changes no number. The read of §6 also shows,
**beside it and not read**, the same counts without the reference episodes whose onset is after the reference
run's start. The pass rule stays the one fixed in §6, whatever `HI-7` finds. A second read is a new decision of
Eugene.

## 5. Tasks

| Task | Owner | What | Depends on | Base |
|---|---|---|---|---|
| `HI-3` | ml-engineer | D1, D2, D3, D5, D6: `stuck_tolerant.py`, `contracts.py`, `__init__.py`, `src/config.py`, tests under `tests/models/` | `HI-G1` | default |
| `HI-4` | backend-engineer | D4: `site_detection_runner.py`, a new test file under `tests/api/` | `HI-3` | `agent/HI-3` |
| `HI-5` | qa-engineer | The read tool of §6, pure, over committed JSON, with tests | `HI-4` | `agent/HI-4` |
| `HI-6` | qa-engineer's files; **a person runs it on Eugene's Mac** | Recheck on the build (the `SN-11` procedure), the two summaries, the read; eight result files | `HI-5` | `agent/HI-5` |
| `HI-7` | qa-engineer's file; a person on the Mac | The date check of §4; one Markdown file | none | default |
| `HI-G2` | architect | Gate: record the read of §6 and Eugene's decision in §7 of this ADR | `HI-6` | `agent/HI-6` |

- Two owners for the build. One task per owner. The ML change lands first, so that the runner never calls a
  method that does not exist (the `CTX-6` then `CTX-6R` order of ADR-048 §9.7).
- `HI-5` sits in the line so that the read is code **before** the run. It needs no tenant file.
- **One pull request**, `agent/HI-G2` into `main`, after the verifier PASS of each task, the code review and a
  green CI full suite. **The merge needs Eugene's approval** on the card of `HI-G2`. `HI-7` is its own small pull
  request.
- If the CI full suite fails in `tests/research/` on `HI-4` (synthetic end-to-end runs with the default season
  map now get per-season levels), the orchestrator stops and the architect plans a qa-engineer task. Nothing is
  pre-planned for it: reading did not show such a test.
- **Not planned:** a new run of the injected-fault harness (`product_stuck.md`, ADR-065 §5 step 2). It is the only
  yardstick that does not use REAL-1's rules. It would show what the longer lists cost against injected humidity
  freezes. The architect did not read its runner, so the plan does not depend on it. It is open point 1 of §8.

## 6. The read of the re-measure, fixed before the run

Inputs: reference `R` = arm `full` of `tests/research/results/real_data_recheck_deficit_min_duration.json`
(`SN-11`). Current `C` = arm `full` of the `HI-6` recheck. The humidity binding is the one channel whose inventory
quantity is `relative_humidity` in `channels` of `tests/research/results/real_data_check.json`. None, or more than
one: exit 3. Overlap is `real_data_recheck.overlapping` (same detector, same binding, closed spans overlap).

- `f` = reference **false** humidity `stuck_tolerant` episodes that no current episode overlaps; `n_false` = the
  reference false count. `t` and `n_true` are the same for **true**. `u` is the same for unclear, shown and not
  read. Every total is read from `R`, never typed.
- **Line `cleared`**: `met` when the lower Wilson 95 % limit of `f/n_false` is above the upper limit of
  `t/n_true` (ADR-065 §5, `tests/research/injection/metrics.py:138`). Otherwise `not met`. An empty side gives
  `not met` with the reason.
- **Guard `no_new_span`**: every current humidity `stuck_tolerant` episode overlaps at least one reference
  humidity episode. The count of those that do not must be 0 (idea B only clears).
- **Guard `others_unchanged`**: for every `stuck_tolerant` binding other than humidity, the set of
  (binding_key, onset, end) in `C` equals `R`. The `pair_air_canopy` episodes of `C` equal `R` by
  (binding_key, onset, end). Verdict changes are listed, not judged.
- **The word of the read**: `met` when line `cleared` is met and both guards hold. Otherwise `not met`, with each
  failed part named.
- **Beside it, not read:** the counts of the current run by verdict (humidity and all `stuck_tolerant`); `f`, `t`
  and `u` without the reference episodes whose onset is after the reference run's start (§4); the 8 true
  episodes one by one with covered or not; the bindings in state `alerting` and the alert-mode episodes, stated
  first.

What the word means: **`met` is necessary for the merge.** With `not met`, the build is not merged without a new
decision of Eugene. `met` does not merge by itself. The merge is Eugene's (`HI-G2`). Task `HI-6` passes on a
complete and reproducible report, whatever the word.

Limits of the read: one site, one year, 8 true episodes, verdicts by rules (circular, ADR-065 §1 finding 4),
in sample (§3 item 1), and the dates of §4.

## 7. Outcome

Open: gate `HI-G2` writes the word of §6, its counts, and Eugene's decision here.

## 8. Open points for Eugene

1. **The injected-fault check is not planned** (§5). Do you want one before the merge? It needs the architect to
   read `run_product_stuck` and one more Mac run.
2. **D5 reverses ADR-048 §9.2 in part.** A season map edit now recalibrates humidity bindings.
3. **A new site has no winter clean weeks in its first winter.** There the build adds nothing (ADR-065 §3).
4. **`HI-2` is still `todo` in `.agents/tasks.json`** although its report is on `origin/agent/HI-2`. `HI-G1`, and
   so this line, waits for its verifier PASS and the merge of `HI-1` and `HI-2`.
5. The decision of `HI-G1` reached the architect as a paraphrase. `HI-G1` still needs `--decision` with Eugene's
   words.
