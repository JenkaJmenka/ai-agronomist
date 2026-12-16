# ADR-090: Humidity rest levels per season: the narrow build of idea B of ADR-065

- Status: **Accepted as a plan, amended 2026-12-16. No build dispatched.** Eugene approved the plan on 2026-12-16
  with the words "Approve plan plus fault check". Tasks `HI-3` to `HI-6`, `HI-8` to `HI-10` and gate `HI-G2` in
  `.agents/tasks.json`. The build (`HI-3`) starts only after gate `HI-G1` and the architect read `HI-8` have passed.
- Amended 2026-12-16 (second architect pass, Eugene's approval): (1) the injected-fault check of §8 point 1 is now
  planned (§5, §9: `HI-8` fixes the method and the pass rule before any run, `HI-9` builds it, `HI-10` runs it on the
  Mac); the merge gate `HI-G2` needs both reads (§6 and §9). (2) `HI-7` is dropped and §4 is rewritten: the tenant
  file's dates are shifted on purpose. The beside count "without the episodes after the reference run start" of §6
  is removed with it. (3) §8 is updated. D1 to D6 and the rule of §6 are unchanged.
- Deciders: Eugene (the plan; the merge after the reads of §6 and §9).
- Related: ADR-065 (§3 idea B, §5 the read, §9.2 column B, §12 gate `HI-G1`); ADR-048 D1, D4, §9.2, §9.3;
  ADR-030 §4 (params and evidence are JSON values); ADR-061 D1, D2; ADR-047 D5.
- **Alerting stays off.** No task changes `SITE_DETECTOR_ALERTING_ENABLED`, `SITE_DETECTOR_ALERTING_FORCE_OFF` or a
  Railway variable.
- **Number.** 090, kept in the amendment of 2026-12-16 (goal of that pass). The task ids `HI-*` are kept too.

## 0. The decision this plan rests on, and what was read

**Eugene, gate `HI-G1`, given in the architect's goal of 2026-12-16 (paraphrase, not his own words):** idea B,
narrow form. Only *add* rest levels from the clean weeks of each season. Keep the one pooled tolerance and window.
The second goal of 2026-12-16 says that this was Eugene's choice of B on the decision card. `HI-G1` records it with
`--decision`.

**Eugene, on this plan, 2026-12-16 (his words as the goal quotes them):** "Approve plan plus fault check".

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

## 4. The dates of the tenant file: expected, not an error

The tenant file holds episodes dated up to 31 December 2026, after the run of `SN-11` (2026-12-14) and after the
date of this plan. **This is expected.** Eugene, 2026-12-16 (as the goal gives it): the tenant file is 2025 data
shifted into 2026 on purpose, and "now" for the data is treated as January 2027. The late-December days are
measurements of December 2025 with the year moved. They are not filled, generated or misparsed.

Consequences for this plan:

- The task that was to check the cause (`HI-7`) is dropped.
- The read of §6 has no count "without the episodes after the reference run start". That count compared the data's
  dates with the wall clock, and the two do not share a year.
- Season by UTC month (D2, §3 item 2) is unaffected: the shift moves the year, not the month. **Not checked by the
  architect:** whether the shift was by whole years only. A shift by a number of days would move the month
  boundaries of the season map by that many days. Eugene's words name a year shift.

## 5. Tasks

| Task | Owner | What | Depends on | Base |
|---|---|---|---|---|
| `HI-8` | architect | Read the injected-fault harness and write §9.3 of this ADR (method and pass rule of the fault check); sharpen `HI-9` and `HI-10` in `.agents/tasks.json`. **Before any build and any run** | none | default |
| `HI-3` | ml-engineer | D1, D2, D3, D5, D6: `stuck_tolerant.py`, `contracts.py`, `__init__.py`, `src/config.py`, tests under `tests/models/` | `HI-G1`, `HI-8` | default |
| `HI-4` | backend-engineer | D4: `site_detection_runner.py`, a new test file under `tests/api/` | `HI-3` | `agent/HI-3` |
| `HI-5` | qa-engineer | The read tool of §6, pure, over committed JSON, with tests | `HI-4` | `agent/HI-4` |
| `HI-9` | qa-engineer | The fault check of §9 as code: any harness change §9.3 names, and the read of §9.3 as a pure tool, with tests | `HI-5`, `HI-8` | `agent/HI-5` |
| `HI-6` | qa-engineer's files; **a person runs it on Eugene's Mac** | Recheck on the build (the `SN-11` procedure), the two summaries, the read of §6; eight result files | `HI-9` | `agent/HI-9` |
| `HI-10` | qa-engineer's files; **a person runs it on Eugene's Mac** | The fault check: both arms of §9.3 on the harness, the read of §9.3; the result files §9.3 names | `HI-6` | `agent/HI-6` |
| `HI-G2` | architect | Gate: record both reads (§6 and §9) and Eugene's decision in §7 of this ADR | `HI-10` | `agent/HI-10` |

- Two owners for the build. One task per owner. The ML change lands first, so that the runner never calls a
  method that does not exist (the `CTX-6` then `CTX-6R` order of ADR-048 §9.7).
- `HI-5` and `HI-9` sit in the line so that both reads are code **before** either Mac run. Neither needs the
  tenant file.
- `HI-9` comes before `HI-6`, so both Mac runs use the code of one commit (`agent/HI-9`). The person can make them
  in one session: `HI-6` first, then `HI-10`.
- `HI-3` waits for `HI-8`, so the method and the pass rule of the fault check are fixed before the build exists.
- **One pull request**, `agent/HI-G2` into `main`, after the verifier PASS of each task, the code review and a
  green CI full suite. **The merge needs Eugene's approval** on the card of `HI-G2`. `HI-8` lands on `main` on its
  own (architect commit), before `HI-3` is dispatched.
- If the CI full suite fails in `tests/research/` on `HI-4` (synthetic end-to-end runs with the default season
  map now get per-season levels), the orchestrator stops and the architect plans a qa-engineer task. Nothing is
  pre-planned for it: reading did not show such a test.
- `HI-7` (the date check) was dropped on 2026-12-16 (§4).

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
- **Beside it, not read:** the counts of the current run by verdict (humidity and all `stuck_tolerant`); the 8 true
  episodes one by one with covered or not; the bindings in state `alerting` and the alert-mode episodes, stated
  first. (The count without the episodes after the reference run start was removed on 2026-12-16, §4.)

What the word means: **`met` is necessary for the merge, and so is `met` of the fault check (§9).** With `not met`
in either read, the build is not merged without a new decision of Eugene. Two `met` words do not merge by
themselves. The merge is Eugene's (`HI-G2`). Task `HI-6` passes on a complete and reproducible report, whatever
the word.

Limits of the read: one site, one year (2025 data shifted into 2026, §4), 8 true episodes, verdicts by rules
(circular, ADR-065 §1 finding 4), in sample (§3 item 1).

## 7. Outcome

Open: gate `HI-G2` writes the word of §6 and the word of §9, their counts, and Eugene's decision here.

## 8. Open points for Eugene

1. ~~The injected-fault check is not planned.~~ **Answered 2026-12-16** ("Approve plan plus fault check"): planned
   as `HI-8` to `HI-10`, §9.
2. **D5 reverses ADR-048 §9.2 in part.** A season map edit now recalibrates humidity bindings.
3. **A new site has no winter clean weeks in its first winter.** There the build adds nothing (ADR-065 §3).
4. **`HI-2` is still `todo` in `.agents/tasks.json`** although its report is on `origin/agent/HI-2`. `HI-G1`, and
   so this line, waits for its verifier PASS and the merge of `HI-1` and `HI-2`.
5. `HI-G1` is dispatched with `--decision` holding Eugene's choice of B on the decision card, in his words and with
   the date. The architect still has only the paraphrase of §0.
6. **The fault check can be inert on the harness as it stands** (§9.2 fact 3). If `HI-8` finds that the build
   cannot act inside the harness without a harness change, `HI-9` makes that change. If no faithful change
   exists, `HI-8` says so and the read of §9 gives `not readable`. Then the merge needs a new decision of Eugene.

## 9. The injected-fault check (planned 2026-12-16)

### 9.1 Why, and what is fixed here

The re-measure of §6 judges with REAL-1's rules, which are partly circular (ADR-065 §1 finding 4). The
injected-fault harness (`tests/research/product/run_product_stuck.py`, on RR-1's
`tests/research/injection/`) is the one yardstick that does not use those rules. It asks the question that §1 item
4 leaves open: do the longer per-season lists of rest levels hide injected humidity freezes that today's detector
finds? ADR-065 §1 records 18 of 24 injected humidity freezes found on test weeks (75 %, Wilson 55 to 88 %,
`product_stuck.md`, 2026-12-10). That figure is **from before ADR-061** changed the detector. It is not the
"before" arm of this check.

Fixed in this pass, before `HI-8` reads anything more:

1. **Two arms, same harness, same injected events.** "Before" is the detector without this build. "After" is the
   build. Both run on the tenant file on the Mac in `HI-10`, on one seed. The 2026-12-10 figure is shown beside the
   read and is not part of it.
2. **What is counted:** injected humidity freezes on the test weeks, found or not, per arm. The read compares the
   two arms with Wilson 95 % intervals (`tests/research/injection/metrics.py:138`).
3. **An inert build is no pass.** If the build does not act in the after arm (no `dwell_values_by_season` in the
   stored params of the humidity binding, or every season's list empty), the word is `not readable`, not `met`.
4. **The rule is fixed by `HI-8` before the build exists** (`HI-3` waits for `HI-8`) and becomes code in `HI-9`
   before `HI-10` runs. Nobody changes it, a fault spec, a seed or a week list after a number exists
   (`.agents/rules/common.md` 3).
5. **Its word is necessary for the merge** (§6, `HI-G2`), as the word of §6 is.

### 9.2 Facts read in this pass (2026-12-16, Read and Grep only)

1. `run_product_stuck.run` (`run_product_stuck.py:194-243`) prepares one `SiteRunDetector(["stuck_tolerant"])`,
   then calls RR-1's `evaluate()` per family. The families are `temperature_stuck`, `humidity_stuck` (`:62`) and
   `channel_stuck`. The per-variant rule `detected` (`:160-170`) says "found" when test hits exceed clean
   coincidences and the lower Wilson bound of the test recall is above the clean coincidence rate. `--only`
   selects a family or variant (`:82-98`). The Markdown is written only for a full run (`:445-448`).
2. `SiteRunDetector.prepare` (`site_run_detector.py:348-376`) uploads the clean year through the production path
   and calls `calibrate_site_detectors` with **explicit** `clean_weeks` = the 13 calibration weeks (`:359-366`;
   `weeks.py:12-13`: calibration weeks 0 to 24, test weeks 25 to 42 of the file). `_check_frozen_calibration`
   (`:378-389`) requires `calibrated_from`, `calibrated_to` and `clean_weeks_used` to equal those weeks. D4 keeps
   these fields on the pooled weeks, so the check should still hold. With explicit weeks, D4 makes the rest weeks
   those same 13 weeks.
3. **The season map comes from the stored operational config document** (`site_context.py:87`). A Grep for
   `season` in `site_run_detector.py` finds nothing. **Not verified:** whether the upload path of `prepare` stores
   an operational config row. If it does not, `ctx.season_map` is `None`, D4 hands no rest weeks, and the after
   arm equals the before arm by construction (§9.1 item 3).
4. RR-1's `humidity_stuck` holds the onset value for 8 h or 24 h with jitter levels (`faults.py:19`,
   `:111-113`). The architect did not read how the 24 events of ADR-065 §1 are made up, by variant and week.

### 9.3 Method and pass rule

**Open: written by `HI-8` before `HI-3` is dispatched.** `HI-8` reads `run_product_stuck.py`,
`site_run_detector.py`, `product_faults.py`, `tests/research/injection/` (`detector_api.py`, `faults.py`,
`metrics.py`, `weeks.py`) and the committed `tests/research/results/product_stuck.json` and `.md`. It writes here:

- (a) how the before arm runs without the build: for example the same commit with
  `SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` set to `()` in-process (D1 says this gives today's detector, and `HI-3`
  tests it), or the code at the build's base. It gives the reason;
- (b) how the harness gets a season map, and which weeks are the rest weeks (§9.2 facts 2 and 3). Which seasons
  then get levels. Whether this matches production's D4 well enough to be a fair yardstick, and what differs;
- (c) the events counted: families, variants, channels, test weeks; the expected number per arm, derived from the
  fault specs and not taken from a result;
- (d) **the pass rule**, with Wilson 95 % intervals: the word `met`, `not met` or `not readable`. It covers the
  paired events (found before, missed after), the clean coincidence and budget of the after arm, and an inert
  build. It states the smallest loss that the rule can detect with the expected number of events;
- (e) the commands of `HI-10`, the result file names and the exit codes;
- (f) what `HI-9` builds (exact paths, under qa-engineer's `tests/research/product/` or `tests/research/injection/`),
  with named tests.

`HI-8` then rewrites `spec`, `acceptance`, `files_scope` and `notes` of `HI-9` and `HI-10` to match. If no faithful
method exists (§8 point 6), `HI-8` writes that here, sets nothing to pass, and the orchestrator reports to Eugene.
