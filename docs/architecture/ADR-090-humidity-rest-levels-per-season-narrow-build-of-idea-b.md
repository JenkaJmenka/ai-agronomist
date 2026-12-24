# ADR-090: Humidity rest levels per season: the narrow build of idea B of ADR-065

- Status: **Built and measured twice; gate `HI-G2` recorded the decision `merge` on 2026-12-24 (§7.2).** The
  re-measure of §6 (`HI-6R2`) reads `met` and the injected-fault check of §9 (`HI-10R2`) reads `met`, both on commit
  `3a4061ce` (`agent/HI-17` after its join with `origin/main`, with fix A of §9.6.5). The decision is Eugene's by his
  standing words of 23 December 2026, not a typed answer to the card; he can overrule it. Alerting stays off, and
  humidity `stuck` stays in shadow. The plan itself: Eugene approved it on 2026-12-16 with the words "Approve plan
  plus fault check"; it was amended on 2026-12-16, 2026-12-22 and 2026-12-24 (the items below).
- Amended 2026-12-16 (second architect pass, Eugene's approval): (1) the injected-fault check of §8 point 1 is now
  planned (§5, §9: `HI-8` fixes the method and the pass rule before any run, `HI-9` builds it, `HI-10` runs it on the
  Mac); the merge gate `HI-G2` needs both reads (§6 and §9). (2) `HI-7` is dropped and §4 is rewritten: the tenant
  file's dates are shifted on purpose. The beside count "without the episodes after the reference run start" of §6
  is removed with it. (3) §8 is updated. D1 to D6 and the rule of §6 are unchanged.
- §9.3 written by `HI-8` on 2026-12-16 (method and pass rule of the fault check, before the build and before any
  run); `HI-9` and `HI-10` rewritten to match.
- Amended 2026-12-22 (§9.4): the first Mac run of `HI-10` stopped in the harness guard in both arms, before any
  number. Eugene chose "fix the harness, then rerun HI-10" (decision card, 2026-12-22; the goal's paraphrase). New
  task `HI-11` (the harness fix); `HI-10` now depends on it and runs its arms on `agent/HI-11`. The fault specs, the
  seed, the week lists, τ, the pass rule (d) and every detector and config constant are unchanged.
- Amended 2026-12-22, second pass (§9.5): the code review of the line (`docs/review/agent-HI-9.md`, NEEDS FIXES) is
  applied in the same pull request: blocking F1, the two points F1 left to the architect, and notes N1 to N6. New
  tasks `HI-12` (qa-engineer), `HI-13` (ml-engineer), `HI-14` (backend-engineer), stacked on `agent/HI-11`. D2 and D4
  get two additions to the contract (§9.5.2); no result may change. Because the code under `src/` then differs from
  the code `HI-6` measured, both Mac runs are made again on the final commit: `HI-6R` and `HI-10R` replace `HI-6` and
  `HI-10`. The read of §6, the rule of §9.3 (d), τ, the seed, the week lists and every detector and config constant
  are unchanged. §9.4.5 ("`HI-6` is not run again", the join) is superseded by §9.5.5.
- Amended 2026-12-24 (§9.6): the fault check `HI-10R` reads **not met**, reason `loss` (8 of 124 found freezes lost,
  6 allowed). Eugene, 23-24 December (the goal's paraphrase): find why, then change. §9.6 gives the cause as far as
  the committed files and the code show it, what the rule cannot tell, two narrow fixes with their costs, and the
  checks. New tasks `HI-15`, `HI-16`, gate `HI-G3`, `HI-17`, `CS-10`, `CS-11`, `HI-6R2`, `HI-10R2`; `HI-G2` now
  waits for `HI-10R2`. The rule of §9.3 (d), the read, τ, `m_min`, the seed, the week lists and the fault specs are
  unchanged.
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
- **Added 2026-12-22 (§9.5.2):** an optional fifth argument `week_levels_cache` of `season_rest_levels`, and an
  optional method `wants_season_rest_levels(bound, context) -> bool`. Neither changes a returned value.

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
- **Added 2026-12-22 (§9.5.2):** the rest weeks are chosen only for a binding that is really recalibrated (after
  both gates) and that the detector wants them for; the frame is loaded over the pooled span and the rest weeks, not
  over everything between them. For such a binding the rest weeks, the params and the episodes are unchanged.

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
| `HI-11` | qa-engineer | Added 2026-12-22 (§9.4): the harness fix. `SiteRunDetector.prepare` stores the season-map row after the upload and before the frozen calibration; tests that reproduce the crash without the tenant file | none (`HI-9` is its base) | `agent/HI-9` |
| `HI-10` | qa-engineer's files; **a person runs it on Eugene's Mac** | The fault check: both arms of §9.3 on the harness, the read of §9.3; the result files §9.3 names. Since 2026-12-22 the arms run on `agent/HI-11` (§9.4) | `HI-6`, `HI-11` | `agent/HI-6`, after the join of §9.4.5 |
| `HI-12` | qa-engineer | Added 2026-12-22 (§9.5): review notes N3, N5 and the type hint of `_identity`; the snapshot tool that shows the fixes change no result | none (`HI-11` is its base) | `agent/HI-11` |
| `HI-13` | ml-engineer | Added 2026-12-22 (§9.5): `wants_season_rest_levels`, the cache argument of `season_rest_levels` (N1), public `week_season_of` (N4), the contract docstring (N6) | `HI-12` | `agent/HI-12` |
| `HI-14` | backend-engineer | Added 2026-12-22 (§9.5): F1 (rest weeks chosen below both gates), the per-binding question, the frame over the needed spans, one cache per calibration (N1), the runner tests (F1, N2) | `HI-13` | `agent/HI-13` |
| `HI-6R` | qa-engineer's files; **a person runs it on Eugene's Mac** | Added 2026-12-22 (§9.5.5): `HI-6` again on `agent/HI-14`; replaces `HI-6` | `HI-14` | `agent/HI-14` |
| `HI-10R` | qa-engineer's files; **a person runs it on Eugene's Mac** | Added 2026-12-22 (§9.5.5): `HI-10` on `agent/HI-14`; replaces `HI-10` | `HI-6R` | `agent/HI-6R` |
| `HI-G2` | architect | Gate: record both reads (§6 and §9) and Eugene's decision in §7 of this ADR | `HI-10R` (until 2026-12-22: `HI-10`) | `agent/HI-10R` |

- Two owners for the build. One task per owner. The ML change lands first, so that the runner never calls a
  method that does not exist (the `CTX-6` then `CTX-6R` order of ADR-048 §9.7).
- `HI-5` and `HI-9` sit in the line so that both reads are code **before** either Mac run. Neither needs the
  tenant file.
- `HI-9` comes before `HI-6`, so both Mac runs use the code of one commit (`agent/HI-9`). The person can make them
  in one session: `HI-6` first, then `HI-10`. **Changed 2026-12-22 (§9.4.5):** `HI-6` ran on `agent/HI-9`; the arms
  of `HI-10` run on `agent/HI-11`. The two commits differ only in the harness file and its test, not under `src/`.
- `HI-3` waits for `HI-8`, so the method and the pass rule of the fault check are fixed before the build exists.
- **One pull request**, `agent/HI-G2` into `main`, after the verifier PASS of each task, the code review and a
  green CI full suite. **The merge needs Eugene's approval** on the card of `HI-G2`. `HI-8` lands on `main` on its
  own (architect commit), before `HI-3` is dispatched.
- If the CI full suite fails in `tests/research/` on `HI-4` (synthetic end-to-end runs with the default season
  map now get per-season levels), the orchestrator stops and the architect plans a qa-engineer task. Nothing is
  pre-planned for it: reading did not show such a test.
- `HI-7` (the date check) was dropped on 2026-12-16 (§4).
- **Changed 2026-12-22 (§9.5.5):** the line is `HI-3`, `HI-4`, `HI-5`, `HI-9`, `HI-11`, `HI-12`, `HI-13`, `HI-14`,
  `HI-6R`, `HI-10R`, `HI-G2`, and the one pull request is `agent/HI-G2` built on it. `HI-6` and `HI-10` are not
  dispatched any more. `origin/agent/HI-6` keeps the first run's eight files as a record and is not part of the
  pull request.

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

### 7.1 Gate HI-G3: the lost onset of the fault check (2026-12-24 plan, ADR-090 section 9.6 on main)

Recorded by gate `HI-G3` on 2026-12-24. Section 9.6 is on `origin/main` and not yet in this copy of the file; the
join of its §9.6.6 brings it. Every figure and word under "The onset check" is copied from
`tests/research/results/season_rest_onset.json` (task `HI-16`). Nothing is adjusted. This gate builds nothing.

**Eugene's decision**

| Gate | Decision | Who, date | His words |
|---|---|---|---|
| HI-G3 | fix A | Eugene, 2026-12-24 | Not a typed answer to this card: chosen on 24 Dec 2026 by the standing rule of two of his messages. 23 Dec 2026 11:33 UTC, project chat: "on the decisions select the recommended one, focus on the outcome quality" (translated into English as he wrote it). 24 Dec 2026 03:07 UTC: "до завтра до 10 ранку роби все самостійно" (until tomorrow 10 in the morning do everything on your own). Fix A is the option the card recommends (section 9.6.5 on main): a rest at a season level is excused only for as long as the clean weeks ever rested there. |

Nobody typed "fix A" on the card. The orchestrator applied the two messages above to it, and Eugene can overrule
the choice.

**The onset check** (`tests/research/results/season_rest_onset.json`, `meta.commit`
`91ca264cef9cd9dd6579e5f1b8ad7826fee7517c`, `meta.rule` "ADR-090 section 9.6.3", family `humidity_stuck`, channel
`humidity`)

Word: **`confirmed`**.

Over the onsets the before arm finds in at least one variant; near = `held_near_season_level`, lost = lost in at
least one variant (`tables`):

| Table | near_lost | near_kept | far_lost | far_kept | no_sample |
|---|---|---|---|---|---|
| test | 1 | 0 | 0 | 16 | 0 |
| calibration | 3 | 0 | 0 | 13 | 0 |

The row of week 35 day 5 (`onsets`, onset `2026-09-07T02:00:00+00:00`):

| week | day | split | season | no_sample | held_near_season_level | held_near_pooled_level | held_at_limit | clean_flat_before_onset | clean_flat_at_season_level_before_onset | variants | clean_before_variants | found_before_variants | lost_variants |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 35 | 5 | test | summer | no | yes | no | no | no | no | 8 | 0 | 8 | 8 |

Clean samples of the test weeks near a level of their season (`band`, `meta.band_weeks` "test"):

| season | samples | samples_near_season_level |
|---|---|---|
| summer | 20160 | 2493 |
| winter | 4032 | 1656 |

**What the word means.** By section 9.6.3 `confirmed` says: among the test onsets the old detector finds, the value
the fault holds at the lost onset (week 35 day 5) lies at a summer rest level, and at no other found onset does the
held value lie at a level of its season; so the deduction of section 9.6.3 stands, and the fault is hidden because
it looks like a rest.

**What follows.** The word is `confirmed` and the decision is `fix A`, so task `HI-17` (fix A in
`stuck_tolerant.py`) is dispatched; with `fix B` or with any `no fix` answer `HI-17` would not be dispatched and the
architect would plan the next pass, and with the word `refuted` or `mixed` `HI-17` would not be dispatched whatever
the answer.

The word of the fault check stays `not met` until `HI-10R2` reads otherwise (section 9.6.8 on main).

### 7.2 Gate HI-G2: both reads and the decision on the merge (2026-12-24)

Recorded by gate `HI-G2` on 2026-12-24. This gate builds nothing. Every figure and word below is copied from a
committed file, named where it is used, and nothing is adjusted. The architect has no shell: the two reproduction
commands of STEP 0 were run by the orchestrator in this worktree (both exit 0, both `cmp` print nothing, as the
brief reports), and the figures of `origin/agent/HI-6` are taken from the verifier's report of `HI-6R` (see (b)).

**Eugene's decision**

| Gate | Decision | Who, date | His words |
|---|---|---|---|
| HI-G2 | merge | Eugene, 2026-12-24 | decision by Eugene: merge. Not a typed answer to this card: chosen by Eugene's standing words of 23 Dec 2026 'merge pr without my approvals' and 'on the decisions select the recommended one, focus on the outcome quality'; both reads are met (HI-6R2 and HI-10R2), the recommended option is merge. Item 4 (timer path): option (a), accept for this merge, by the same standing rule, ADR-090 section 9.7; humidity stuck stays in shadow and is not moved to alerting before a larger change is decided. Eugene can overrule. |

Nobody typed "merge" on the card. The orchestrator applied the standing words above to it, and Eugene can overrule
the choice. Both words are `met`, so no sentence about a `not met` read is needed (§6).

**The card, as it was filled.** "The build of idea B is measured twice. Re-measure (section 6): met (87 of 136
false and 0 of 8 true humidity episodes cleared; guards no_new_span holds, others_unchanged holds). Injected-fault
check (section 9): met (injected humidity freezes found before 124 of 164 and after 124 of 164, with intervals
[0.6850048764595837, 0.8154674179914412] and [0.6850048764595837, 0.8154674179914412]; found before and missed
after: 0; build active in the harness: yes). Alerting facts: none. Merge the build? Answer: merge, hold or drop."

Beside the card: the onset check reads `confirmed` and Eugene's choice at gate `HI-G3` is fix A (§7.1). **The fix
that was built is fix A** of §9.6.5 (task `HI-17`, `src/models/site_detection/stuck_tolerant.py`: a rest at a season
level is excused only up to the longest clean rest there, `max_rest_hours`). Fix B was not built. Both reads below
are those of `HI-6R2` and `HI-10R2`, run on `agent/HI-17` after its join with `origin/main`.

**One commit.** `meta.commit` of the recheck (`tests/research/results/real_data_recheck_season_rest.json`), of the
before arm (`season_rest_fault_before.json`) and of the after arm (`season_rest_fault_after.json`) is
`3a4061ce572e802fd97338a41b281bbc7c5fa63e` in each of the three files. The three are one commit. Both control-set
arms of (e) name the same commit.

#### (a) The decision

The table above. The merge is Eugene's (§6); two `met` words do not merge by themselves.

#### (b) The read of §6 (`HI-6R2`, `tests/research/results/season_rest_read.json`)

`meta.current_commit` `3a4061ce572e802fd97338a41b281bbc7c5fa63e` (equal to `meta.commit` of the recheck file);
`meta.reference_commit` `e250d1672b0eaf0d7967bc0ceaf3760605edec20`; arm `full`; humidity binding `humidity`;
config source "code default".

Word: **`met`** (failed parts: none).

Line `cleared`: **`met`** ("the lower Wilson 95 % limit of f/n_false is above the upper limit of t/n_true").

| | cleared | of | Wilson 95 % interval |
|---|---|---|---|
| false | `f` 87 | `n_false` 136 | [0.5562057410632959, 0.7155305545993795] |
| true | `t` 0 | `n_true` 8 | [0.0, 0.32440756488388023] |
| unclear (shown, not read) | `u` 0 | `n_unclear` 11 | |

Guards:

- `no_new_span`: **holds**; count 0, no new span listed.
- `others_unchanged`: **holds**; `stuck_tolerant` differences none, `pair_air_canopy` differences none, verdict
  changes (listed, not judged) none.

Beside, not read (`beside`): current humidity episodes true 8, false 45, unclear 11, total 64; all current
`stuck_tolerant` episodes true 36, false 71, unclear 13, total 120; the 8 reference true humidity episodes are each
"covered: yes".

**The earlier runs, beside.**

| Run | Code | `meta` commit | Word | false cleared | true cleared | unclear | `no_new_span` | `others_unchanged` |
|---|---|---|---|---|---|---|---|---|
| `HI-6` (first run) | `agent/HI-9` | `e4f451bc9546d2d6862f3bad725734f55fa87a81` | met | 111 of 136 | 0 of 8 | 0 of 11 | holds | holds |
| `HI-6R` | `agent/HI-14` | `5f35f0a18b652145afcf0d94fef0f64bdac805d0` | met | 111 of 136, [0.7427080316999173, 0.8722741111156114] | 0 of 8, [0.0, 0.32440756488388023] | 0 of 11 | holds | holds |
| `HI-6R2` (this read) | `agent/HI-17`, joined | `3a4061ce572e802fd97338a41b281bbc7c5fa63e` | met | 87 of 136 | 0 of 8 | 0 of 11 | holds | holds |

The first run of `HI-6` on `agent/HI-9` cleared 111 of 136 false and 0 of 8 true humidity episodes with the word
`met` (`meta.commit` `e4f451bc9546d2d6862f3bad725734f55fa87a81`); `HI-6R` on `agent/HI-14` equals it, and the read
of `HI-6R2` recorded here does **not** equal it: the word is the same and 87 false episodes are cleared where the
two earlier runs cleared 111.

- The row of `HI-6R` was read in the worktree of `agent/HI-10R` (`season_rest_read.json`; the local branch and
  `origin/agent/HI-10R` both name `6ac310366a425d1fafab1b6bf6fb4052e0ed0613`). In that file `HI-6R` also shows
  current humidity episodes true 12, false 18, unclear 13, total 43, and all `stuck_tolerant` true 40, false 44,
  unclear 15, total 99; no binding in state `alerting`, 0 alert-mode episodes.
- The row of `HI-6` was **not** read by the architect with `git show` (no shell). Its figures are those the verifier
  of `HI-6R` read with `git show origin/agent/HI-6:tests/research/results/season_rest_read.json` and wrote in
  `tasks/done/verifier-HI-6R.json` (`report_figures_from_committed_files.0_comparison.first_run`). The verifier of
  this gate reads the file itself (acceptance 7).
- The difference of 24 cleared false episodes is on the side §9.6.5 named before the run as a cost of fix A ("some
  of the false episodes the build cleared return"), and the joined commit also holds main's changes (§9.6.6 item 6).
  The files do not say how the 24 divide between the two.

#### (c) The read of §9 (`HI-10R2`, `tests/research/results/season_rest_fault_read.json`)

Arms: `meta.arms.before.commit` and `meta.arms.after.commit` are both
`3a4061ce572e802fd97338a41b281bbc7c5fa63e` (commit date `2026-12-24T14:52:15Z`; before started
`2026-12-24T15:06:03+00:00`, after `2026-12-24T15:07:38+00:00`); tenant rows 105121 and tenant sha256
`92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267` in both; `tracked_changes_at_run` false in
both. Rule "ADR-090 section 9.3 (d)", `tau` 0.1, `m_min` 35, family `humidity_stuck`, channel `humidity`, seed 0
before and 0 after, `season_map_equal` true, `product_stuck_given` true.

Word: **`met`** (`reasons`: none).

Build (`build`): `active` **true**. After arm: table `["relative_humidity"]`, `season_levels_present` true, seasons
with levels summer and winter. Before arm: table `[]`, `season_levels_present` false.

Readable (`readable`), all eight true: `build_active`, `before_without_build`, `same_run_inputs`, `same_events`,
`pooled_params_equal`, `other_channels_equal`, `one_humidity_binding`, `enough_found_before`.

Counts (`counts`):

| `n_test_expected` | `n_test_kept` | `n_paired` | `F_before` | `F_after` | `L` | `G` | `C_before` | `C_after` | `B_before` | `B_after` |
|---|---|---|---|---|---|---|---|---|---|---|
| 192 | 192 | 164 | 124 | 124 | 0 | 0 | 28 | 28 | 27 | 26 |

Intervals (`intervals`, Wilson 95 %):

| | figure | interval |
|---|---|---|
| `recall_before` | 124 of 164 | [0.6850048764595837, 0.8154674179914412] |
| `recall_after` | 124 of 164 | [0.6850048764595837, 0.8154674179914412] |
| `loss` | 0 of 124 | [0.0, 0.030048615340677695] |

Conditions (`conditions`), all five hold:

| Condition | Holds | Figures |
|---|---|---|
| `loss` | true | `upper` 0.030048615340677695, `tau` 0.1 |
| `recall_intervals` | true | `after_upper` 0.8154674179914412, `before_lower` 0.6850048764595837 |
| `clean_coincidence` | true | `C_after` 28, `C_before` 28 |
| `budget` | true | `B_after` 26, `B_before` 27 |
| `variants_found` | true | `found_before`: all 8 variants (`24h_sigma_0`, `24h_sigma_0.1`, `24h_sigma_0.3`, `24h_sigma_0.5`, `8h_sigma_0`, `8h_sigma_0.1`, `8h_sigma_0.3`, `8h_sigma_0.5`); `not_found_after`: none |

Beside, not read (`beside`):

- `G` 0; `L_star_at_F_before` 6.
- Per onset (paired events), `per_onset`:

| week | day | paired | found_before | lost_variants |
|---|---|---|---|---|
| 25 | 3 | 8 | 0 | 0 |
| 25 | 5 | 8 | 8 | 0 |
| 26 | 3 | 8 | 0 | 0 |
| 26 | 5 | 8 | 8 | 0 |
| 27 | 3 | 8 | 8 | 0 |
| 27 | 5 | 8 | 8 | 0 |
| 28 | 3 | 4 | 4 | 0 |
| 28 | 5 | 4 | 4 | 0 |
| 29 | 3 | 8 | 8 | 0 |
| 29 | 5 | 8 | 8 | 0 |
| 30 | 3 | 8 | 0 | 0 |
| 30 | 5 | 8 | 8 | 0 |
| 33 | 3 | 8 | 8 | 0 |
| 33 | 5 | 8 | 8 | 0 |
| 34 | 3 | 8 | 0 | 0 |
| 34 | 5 | 8 | 8 | 0 |
| 35 | 3 | 8 | 8 | 0 |
| 35 | 5 | 8 | 8 | 0 |
| 37 | 3 | 4 | 4 | 0 |
| 37 | 5 | 8 | 8 | 0 |
| 41 | 5 | 8 | 0 | 0 |
| 42 | 5 | 8 | 8 | 0 |

- Per season (paired events), `per_season`:

| season | paired | F_before | L |
|---|---|---|---|
| summer | 148 | 116 | 0 |
| winter | 16 | 8 | 0 |

- Per variant, `per_variant`. Every variant has `detected` true in both arms and both splits. In every row the test
  `recall_wilson95` is [0.55100555994846, 0.8800063377140499] and the calibration `recall_wilson95` is
  [0.46220571188810816, 0.8058776967705947].

| arm | variants | test events | test hits | test clean_coincidence (rate) | calibration events | calibration hits | calibration clean_coincidence (rate) |
|---|---|---|---|---|---|---|---|
| before | the four `24h_sigma_*` | 24 | 18 | 5 (0.20833333333333334) | 26 | 17 | 4 (0.15384615384615385) |
| before | the four `8h_sigma_*` | 24 | 18 | 2 (0.08333333333333333) | 26 | 17 | 1 (0.038461538461538464) |
| after | the four `24h_sigma_*` | 24 | 18 | 5 (0.20833333333333334) | 26 | 17 | 3 (0.11538461538461539) |
| after | the four `8h_sigma_*` | 24 | 18 | 2 (0.08333333333333333) | 26 | 17 | 1 (0.038461538461538464) |

- Clean-run humidity episodes per week, `budget_humidity`:

| arm | split | weeks | sum | median | p90 | max |
|---|---|---|---|---|---|---|
| before | test | 12 | 27 | 2.5 | 4.9 | 5 |
| after | test | 12 | 26 | 2.0 | 4.9 | 5 |
| before | calibration | 13 | 14 | 1.0 | 2.0 | 2 |
| after | calibration | 13 | 10 | 1.0 | 2.0 | 2 |

- `events_scheduled`: 50 for each of the 8 variants in each arm. `events_outside_frame`: 0 for each of the 8
  variants in each arm.
- After arm per season, counts only (`after_season_view`, `season_levels_present` true): summer weeks 5, count 2,
  over_limit false, levels_count 2; winter weeks 8, count 8, over_limit false, levels_count 8.
- Humidity binding per arm (`humidity_binding`): binding `humidity`, quantity `relative_humidity`, state `shadow`,
  reason "shadow: budget not yet met", the same in both arms.
- **The 2026-12-10 figure, from before ADR-061 and not read** (`product_stuck_before_adr061`, commit
  `0c3455143e1a0803d10b6e23148f4ef4fb406d0e`): 18 test hits of 24 test events for each of the 8 variants of
  `tests/research/results/product_stuck.json`. It is shown beside and is not part of the read.

Limits of the rule, as the file holds them: the 8 variants share their 24 onsets and hold the same onset value, so
the 192 events are not 192 independent trials; one site, one seed, out-of-sample levels from 13 weeks, a lower
bound for production; τ is a judgement, not a measured value. And §9.6.5: the fix was designed after a number, on
the same 24 onsets, so this `met` is weaker evidence than a `met` before the fix would have been.

**The earlier run, beside** (`HI-10R` on `agent/HI-14`, `season_rest_fault_read.json` read in the worktree of
`agent/HI-10R`, `6ac310366a425d1fafab1b6bf6fb4052e0ed0613`; both arms name commit
`5f35f0a18b652145afcf0d94fef0f64bdac805d0`):

| | `HI-10R` (`agent/HI-14`) | `HI-10R2` (this read) |
|---|---|---|
| Word | not met, reason `loss` | met, no reason |
| `n_test_kept` of `n_test_expected` | 192 of 192 | 192 of 192 |
| `n_paired` | 164 | 164 |
| `F_before` | 124 | 124 |
| `F_after` | 116 | 124 |
| `L` | 8 | 0 |
| `G` | 0 | 0 |
| `C_before`, `C_after` | 28, 28 | 28, 28 |
| `B_before`, `B_after` | 27, 26 | 27, 26 |
| `recall_before` | [0.6850048764595837, 0.8154674179914412] | [0.6850048764595837, 0.8154674179914412] |
| `recall_after` | [0.63357457650857, 0.7715696618565454] | [0.6850048764595837, 0.8154674179914412] |
| `loss` interval | [0.033050909778555196, 0.12215272293751893] | [0.0, 0.030048615340677695] |
| condition `loss` | fails (upper 0.12215272293751893 above τ 0.1) | holds |
| the other four conditions, the eight readable checks | hold | hold |
| week 35 day 5: paired, found_before, lost_variants | 8, 8, 8 | 8, 8, 0 |
| summer: paired, `F_before`, `L` | 148, 116, 8 | 148, 116, 0 |
| winter: paired, `F_before`, `L` | 16, 8, 0 | 16, 8, 0 |
| `L_star_at_F_before` | 6 | 6 |
| after arm levels: summer weeks, levels; winter weeks, levels | 5, 2; 8, 8 | 5, 2; 8, 8 |

The before arm (the detector without the build) finds 124 of 164 in both runs. The one onset `HI-10R` lost in all
8 variants, week 35 day 5, is found in all 8 by `HI-10R2`.

#### (d) Alerting facts

- **None.** The read of §6 (`beside`): `alerting_bindings` is empty and `alert_mode_episodes` is 0. The read of §9:
  the humidity binding is in state `shadow` ("shadow: budget not yet met") in both arms.
- No task of this line changes `SITE_DETECTOR_ALERTING_ENABLED`, `SITE_DETECTOR_ALERTING_FORCE_OFF` or a Railway
  variable (the header of this ADR).
- **Item 4 of §9.6.8 (the timer path), recorded with the decision:** option (a) of section 9.7, accept for this
  merge. Section 9.7 is on `origin/main` and not in this copy of the file; the two sentences it asks this gate to
  write are: real freezes at a season rest level with a long cap are missed on the live (timer) path, in the shadow
  record only, and no alert is lost, because none exists; the words of `HI-6R2` and `HI-10R2` describe uploads and
  say nothing about the timer path. The condition on record: humidity `stuck` is not moved to alerting on any path
  before the larger change (section 9.7.1, option (b) or (c)) is decided by Eugene.

#### (e) The control-set run `CS-11`, as measured, with no recommendation

Two arms on commit `3a4061ce572e802fd97338a41b281bbc7c5fa63e`, both with `stored_config` "season_map_only":
`tests/research/results/control_set_rest_rule_off.json` (`rest_level_table` "empty") and
`control_set_rest_rule_on.json` (`rest_level_table` "default"). Total passed: 9 of 23 cases in each arm.

| Case | expected | off: result | off: matched | off: matched_by_source | on: result | on: matched | on: matched_by_source |
|---|---|---|---|---|---|---|---|
| R01 | 1 | fail | 20 | noise 1, stuck_fault 17, stuck_tolerant 2 | fail | 20 | noise 1, stuck_fault 17, stuck_tolerant 2 |
| R11 | 0 | fail | 12 | spike_mad 1, stuck_tolerant 11 | fail | 6 | spike_mad 1, stuck_tolerant 5 |
| R12 | 0 | fail | 7 | pair_air_canopy 2, statistical 1, stuck_tolerant 4 | fail | 5 | pair_air_canopy 2, statistical 1, stuck_tolerant 2 |
| R13 | 0 | fail | 2 | noise 1, statistical 1 | fail | 2 | noise 1, statistical 1 |
| G05 | 1+ | pass | 3 | stuck_fault 1, stuck_tolerant 2 | pass | 3 | stuck_fault 1, stuck_tolerant 2 |
| G09 | 1+ | fail | 0 | none | fail | 0 | none |

**Does `meta.rest_rule` of the second arm show levels: yes.** The file holds it once per upload, under
`meta.uploads.real.rest_rule` and `meta.uploads.generated.rest_rule`:

| Arm | upload | humidity_bindings | season_levels_present | summer: weeks, count, over_limit, levels_count | winter: weeks, count, over_limit, levels_count |
|---|---|---|---|---|---|
| on | real | 1 | true | 12, 6, false, 6 | 13, 15, false, 15 |
| on | generated | 1 | true | 6, 2, false, 2 | 13, 15, false, 15 |
| off | real | 1 | false | no season | no season |
| off | generated | 1 | false | no season | no season |

So the rule acted in the second arm and was off in the first; neither arm is inert in the sense of §9.6.7. The
score of the control set is a measure and gates nothing (ADR-102 D9).

**What follows.** The decision is `merge`: the one pull request of §5 (`agent/HI-G2` into `main`) goes on after the
verifier PASS of this gate and a green CI full suite (CLAUDE.md rule 4). No task is added here.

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
   **Settled by `HI-8`, 2026-12-16 (§9.3):** it is inert as it stands. The upload stores no `operational_config`
   row. `HI-9` stores the code default season map in the scratch database, inside qa-engineer's paths; nothing
   under `src/` changes. The remaining gap: the harness learns rest levels from 13 out-of-sample weeks, fewer than
   production, so it is a lower bound for production's loss (§9.3 (b)).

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

Written by `HI-8` on 2026-12-16, before `HI-3` was dispatched and before any run. Read with Read and Grep only (no
shell, nothing run): `run_product_stuck.py`, `site_run_detector.py`, `product_faults.py`, `test_run_product_stuck.py`,
`conftest.py` and `run_real_data_recheck.py:93-141` under `tests/research/product/`; `detector_api.py`, `faults.py`,
`metrics.py`, `weeks.py` and `corpus.py` (names) under `tests/research/injection/`; `product_stuck.json` and `.md`
(counts and settings only, used for nothing below); `site_context.py`; `site_detection_runner.py:223-310, 341-498`;
`cold_run_upload.py` (Grep); `operational_config_service.py`; `operational_config_store.py:46-60, 140-192`;
`src/config.py:2266-2287`; the task text of `HI-3` and `HI-4`. All arithmetic below is the architect's and was
**not run**. `HI-9` runs it in a test and reports it.

**Finding first: the build would be inert in the harness as it stands, and a change inside qa-engineer's paths
fixes that.** `run_cold_run_upload` writes no `operational_config` row (Grep for `operational_config` and `season`
in `cold_run_upload.py`: nothing). Only the PUT route writes one (`upsert_operational_config`,
`operational_config_service.py:173-189`). So in today's scratch database `_site_context` finds no row
(`site_detection_runner.py:260-276`), `ctx.season_map` is `None`, D4 hands no rest weeks, and the after arm equals
the before arm by construction. The research runners already store a document in a scratch database before the
upload (`run_real_data_recheck.run_arm`, `:117-124`, with `db.add(OperationalConfig(...))`). `HI-9` gives
`SiteRunDetector` the same option (f). Nothing under `src/` is needed. §8 point 6 is answered with this.

#### (a) The before arm

**Choice: the same commit and the same process code, with `stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`
set to `()` for the whole arm** (prepare and every `alerts` call), restored afterwards. The after arm leaves the
table at its default `("relative_humidity",)`.

Why this is the detector without the build:

- D1 says an empty table gives today's detector exactly, and `HI-3` pins that with
  `test_empty_table_gives_todays_detector` (params, signature and episodes equal today's). `HI-3` PART 3 (d)
  reads the table **at call time** from the module, so the patch acts.
- With the empty table, `season_rest_levels` returns a copy equal to its input, so no `dwell_values_by_season` is
  stored. The context signature has no season part (D5), and detection follows today's path (`HI-3` PART 3 (e)).
  The runner's D4 path still runs (the union frame, the extra calls), but it only feeds `season_rest_levels`.
- The run checks this rather than trusting it. The before arm records whether its humidity params hold
  `dwell_values_by_season`; if they do, the read gives `not readable` (d). Both arms record a digest of the
  pooled params; if the digests differ, the read gives `not readable` (D2 says the pooled part is untouched).

| Option | For | Against | Choice |
|---|---|---|---|
| Same commit, table emptied in-process (chosen) | Same harness code, including the stored season map of (b). Identical injected events, so the events can be paired. D1 and `HI-3`'s test pin the equality, and the run checks it | Relies on the switch of D1 | **yes** |
| The code at the build's base | Does not rely on the switch | The base lacks `HI-9`'s harness change (b), which would have to be carried across. Two commits differ in more than the build | no |
| The 2026-12-10 figure of `product_stuck.md` | No run | From before ADR-061, no stored season map, aggregates only (no pairing). §9.1 item 1 rules it out | no; shown beside only |

#### (b) The season map, the rest weeks, and what differs from production

- **Document.** Each arm stores **one** `operational_config` row in its scratch database **before the upload**, as
  `run_real_data_recheck.run_arm` does. (**Superseded 2026-12-22, §9.4.3:** the row is stored after the upload and
  before the frozen calibration. The document is unchanged.) The document is
  `real_data_recheck.config_arms(default_operational_config())["season_map_only"]`, that is
  `{"season_map": <the code default map>}`. The code default map is `DEFAULT_SEASON_MAP`
  (`src/config.py:2271-2287`): months 1-4 and 10-12 winter, 5-9 summer. Both arms store the same document.
  `build_site_context` keeps each valid part on its own (`site_context.py:74-90`), so the context has a season map
  and no day window and no setpoints. `get_operational_config_store().reset()` runs before and after each arm, as
  in `run_real_data_recheck`.
- **Rest weeks.** `prepare` calibrates with explicit `clean_weeks` = the 13 calibration weeks
  (`site_run_detector.py:359-366`; `weeks.py:12`). With explicit weeks, D4 makes the rest weeks those same weeks.
  The pooled weeks and `_check_frozen_calibration` (`:378-389`) are unchanged.
- **Seasons of the rest weeks** (`week_season` = the month of week start + 3 days; week `k` starts
  2026-01-01 + 7k days, `weeks.py:16-22`):
  - **winter**: 8 weeks: 0, 1, 4, 5, 6, 8, 13, 16. Their Thursdays fall from 4 January to 26 April.
  - **summer**: 5 weeks: 18, 20, 21, 23, 24. Their Thursdays fall from 10 May to 21 June.

  So both seasons **can** get levels. A level needs 2 distinct weeks of its season (`_DWELL_MIN_WEEKS`). A season
  with more than `SITE_DETECTOR_PARAMS_MAX_LIST` levels gets none (D3). How many each season gets is known only
  after the run, and the after arm records it (counts only).
- **Seasons of the test events** (onset month; the latest test event ends on 22 September or 27 October):
  - weeks 25, 26, 27, 28, 29, 30, 33, 34, 35 and 37 fall from 27 June to 22 September, so **summer**;
  - weeks 41 and 42 fall in October, so **winter**.

  So the summer test events meet levels learned in May and June. The October events meet levels learned from
  January to April.
- **What differs from production's D4, and what that does to the yardstick:**
  1. **Fewer rest weeks, all out of sample.** Production takes up to `SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON`
     (52) of the newest selector clean weeks per season. On a year of history these include July to October and
     the episode's own week (§3 item 1). The harness has 13 fixed weeks before the test period. Fewer weeks give
     fewer levels, and fewer levels clear fewer bands. **The harness therefore understates the loss that
     production's longer lists can cause.** A `met` here bounds the loss for levels learned out of sample from 13
     weeks. It does not bound the loss on a site with a full year of history.
  2. **The document holds only the season map.** `HI-6` reads arm `full` (day window and setpoints too). Both arms
     here store the same document, so the comparison is fair. The harness is just not production's full context.
  3. **The calibration is frozen on explicit weeks**, as in every product-harness run since PR-12.

  It is a fair yardstick for the question of §9.1: do per-season rest levels, learned out of sample, hide
  injected humidity freezes that the detector otherwise finds? It is a lower bound for production's loss.

#### (c) The events counted, and the expected number per arm

- **Family** `humidity_stuck` only (`faults.py:111-118`), every variant: hold the onset value for **8 h or 24 h**,
  jitter **σ = 0, 0.1, 0.3, 0.5 %RH**, kind `hold`, `clip="oob"`. That is **8 variants**.
- **Channel** `humidity`, the one channel of those specs. The counted alerts are those of the one
  `stuck_tolerant` binding whose `channels` is `["humidity"]`.
- **Not counted:** `temperature_stuck` and `channel_stuck`. D1 limits the build to `relative_humidity`. Their
  channels are covered by the guard `other_channels_equal` of (d).
- **Schedule** (`faults.py:163-175`): 2 events per clean week, on day 3 and day 5. Onsets rotate over
  `ONSET_HOURS`. Seed `run_product_stuck.INJECTION_SEED` = 0.
- **Read: the test weeks** `CLEAN_WEEKS_TEST` (`weeks.py:13`), 12 weeks. That gives 12 × 2 = **24 events per
  variant** and 8 × 24 = **192 events per arm**: 160 in summer and 32 in winter (8 × 10 × 2 and 8 × 2 × 2).
  These are 24 distinct onsets, shared by the 8 variants.
- **Shown beside, not read: the calibration weeks**, 13 weeks. That gives 26 events per variant and 208 per arm.
  They are in sample: the rest levels were learned from the clean data of those very weeks.
- **Events outside the frame.** An event whose window holds no finite sample is left out
  (`detector_api.py:97`). The frame and the seed are the same in both arms, so the kept events are the same.
  The read uses the kept number and states it next to 192.
- **Per event, per arm X** (`metrics.recall_and_coincidence` on the one event; the definitions of
  `metrics.py:1-12`):
  - `hit_X(e)`: an alert of the arm's fault run on the humidity channel in [onset, end + 60 min];
  - `clean_X(e)`: the same window scored on the arm's clean run;
  - `found_X(e) = hit_X(e) and not clean_X(e)`: found by the fault, not by an episode that is there anyway.
  - Event identity is (variant, week, day), equal in both arms.
- **Paired set** `P` = the test events with `clean_before(e)` false. An event the clean run already flags before
  the build cannot show a loss. Clearing it is the build doing its job.
- **Counts:**
  - `F_X` = Σ over P of `found_X`;
  - `L` = #{e in P: `found_before` and not `found_after`}: found before, missed after;
  - `G` = #{e in P: not `found_before` and `found_after`}, shown beside. A split episode can start inside a window.
  - `C_X` = Σ over all kept test events of `clean_X`.
  - `B_X` = the sum over the test weeks of the arm's clean-run humidity episodes per week
    (`run_product_stuck.channel_budget`, channel `humidity`, split `test`).

#### (d) The pass rule

Every interval is `tests.research.injection.metrics.wilson_interval` (95 %, `metrics.py:138`). The tolerance is
**τ = 0.10**: the largest share of found freezes the plan accepts to lose for the cleared false episodes. It was
set here, before the build exists. `m_min` is the smallest m with `wilson_interval(0, m)[1] ≤ τ`.

**`not readable`** when **any** of the following holds. The read names each one that holds.
1. `build_active` fails: the after arm's humidity params have no `dwell_values_by_season`, **or** every season in
   it has an empty level list. This is the inert build of §9.1 item 3. **It is never `met`.**
2. `before_without_build` fails: the before arm's humidity params hold `dwell_values_by_season`, or its recorded
   table is not `()`. Or the after arm's recorded table does not hold `relative_humidity`.
3. `same_run_inputs` fails: the arms differ in `meta.commit`, `meta.tenant_sha256`, `seed` or `season_map`. Or
   either arm has `meta.tracked_changes_at_run` true.
4. `same_events` fails: the event identities of the two arms differ, or no test event is kept.
5. `pooled_params_equal` fails: the digests of the humidity params without `dwell_values_by_season` and without
   `site_context_signature` differ.
6. `other_channels_equal` fails: the digests of the clean-run alerts on every channel other than humidity differ.
7. `one_humidity_binding` fails: either arm has no `stuck_tolerant` binding whose channels are `["humidity"]`, or
   more than one.
8. `enough_found_before` fails: `F_before < m_min`. Then even `L = 0` cannot meet condition `loss`.
   - `m_min` = 35 at τ = 0.10. The upper Wilson limit of 0/35 is 3.8415 / 38.8415 = 0.0989. The limit of 0/34 is
     0.1015.

**`met`** when the read is readable and **all five** hold:
- `loss`: the upper limit of `wilson_interval(L, F_before)` is at most τ;
- `recall_intervals` (§9.1 item 2): the upper limit of `wilson_interval(F_after, |P|)` is **not** below the lower
  limit of `wilson_interval(F_before, |P|)`;
- `clean_coincidence`: `C_after ≤ C_before` (the build only clears);
- `budget`: `B_after ≤ B_before`;
- `variants_found`: every variant that `run_product_stuck.detected` calls found on the test weeks in the before
  arm is found in the after arm. The rule is applied to the per-variant test block built from the arm's event
  outcomes (all kept test events of the variant, `hits` = Σ `hit`, `clean_coincidence` = Σ `clean`).

**`not met`** when the read is readable and **at least one** of the five fails. The read names each part that
fails.

**The smallest loss the rule detects** (architect's arithmetic, not run; `L*` is the smallest `L` whose upper
Wilson limit over `F_before` exceeds τ; `not met` for every `L ≥ L*`):

| `F_before` | `L*` | as a share | upper limit at `L* - 1` / at `L*` |
|---|---|---|---|
| 192 (every test event paired and found) | 12 | 6.3 % | 0.0997 / 0.1061 |
| 144 | 8 | 5.6 % | 0.0969 / 0.1058 |
| 96 | 4 | 4.2 % | 0.0879 / 0.1023 |
| 35 (= `m_min`) | 1 | 2.9 % | 0.0989 / 0.1453 |
| below 35 | not readable | | |

At the expected 192 events, losing **12** found events gives `not met`. One onset lost in all 8 variants costs 8
events. Two such onsets (16 events) give `not met`.

**Limits of the rule:**
- The 8 variants share their 24 onsets and hold the same onset value, so the 192 events are **not** 192
  independent trials. The Wilson interval is narrower than the truth, which `variants_found` and the per-onset
  table beside partly offset.
- One site, one seed, out-of-sample levels from 13 weeks: a lower bound for production (b).
- τ is a judgement, not a measured value.

**Beside, not read:**
- per variant and per arm: test and calibration events, hits, clean coincidences and `detected`;
- per onset (week, day): lost in how many variants;
- per season: paired events, `F_before`, `L`;
- `G`;
- the humidity binding's state and reason per arm;
- per season of the after arm: weeks, `count`, `over_limit` and the number of levels (never a level);
- `L*` at the measured `F_before`;
- the 2026-12-10 figures of `product_stuck.json` (`humidity_stuck` test hits and events per variant), marked as
  from before ADR-061.

**What the word means** is §6's last paragraph and §9.1 item 5: `met` is necessary for the merge and not
sufficient. `not met` or `not readable` means no merge without a new decision of Eugene.

#### (e) The commands of `HI-10` (a person on Eugene's Mac, after `HI-6`, same session)

**STEP 0**, in the main checkout:
- `git fetch origin`; `git rev-parse origin/agent/HI-9` and `git rev-parse origin/agent/HI-6` each print a
  commit id;
- `TENANT="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv"`;
- `shasum -a 256 "$TENANT"` prints the `meta.tenant.sha256` of `tests/research/results/real_data_check.json`;
- `printenv SITE_DETECTOR_ALERTING_FORCE_OFF REAL_CHECK_OPERATIONAL_CONFIG DEFAULT_SEASON_MAP` prints nothing;
- no full test suite and no other run is going on the machine.

**STEP 1**, two worktrees (**since 2026-12-22 the run worktree is at `origin/agent/HI-11`, §9.4.5; the line below
is the text of 2026-12-16**):
- `git worktree add --detach ../grovsen-hi10-run origin/agent/HI-9`. The arms run here, so their `meta.commit`
  is `agent/HI-9`, the code `HI-6` measured.
- `git worktree add -b agent/HI-10 ../grovsen-hi-10 origin/agent/HI-6`. If `dispatch.sh` made one, use that.
- `WR="$(cd ../grovsen-hi10-run && pwd)"`; `W10="$(cd ../grovsen-hi-10 && pwd)"`;
  `R="$W10/tests/research/results"`; both `git -C ... status --short` print nothing.
- In `"$WR"`: `scripts/agents/venv-python.sh -c "from src.models.site_detection import stuck_tolerant as s;
  print(s.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES, s.StuckTolerantDetector.rest_levels_per_season)"` prints
  `('relative_humidity',) True`. Anything else: stop.

**STEP 2**, the two arms, in the foreground, **before first, then after**. One run each and no `--only`: the
module has no selection option and always runs all 8 `humidity_stuck` variants.
- `(cd "$WR" && env -u SITE_DETECTOR_ALERTING_FORCE_OFF -u REAL_CHECK_OPERATIONAL_CONFIG -u DEFAULT_SEASON_MAP
  PASS1_TENANT_CSV="$TENANT" scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_fault
  --arm before --out "$R/season_rest_fault_before.json")`
- the same with `--arm after --out "$R/season_rest_fault_after.json"`.

Exit codes of each arm:
- **0**: prints `wrote <path>` once;
- **3**: a line `blocked: ...` (tenant file unset or missing). Stop and report the line;
- **4**: a line `not the build: ...` (the table or `rest_levels_per_season` is missing). Stop and report;
- **any other code**: an error, for example `_check_frozen_calibration`. Stop and report the last 20 lines.

Nobody edits a fault spec, the seed, a week list, τ, the read or any code to get past an exit.

**STEP 3**, the read, in `"$W10"`, with no tenant file:
- `scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_fault_read
  --before tests/research/results/season_rest_fault_before.json
  --after tests/research/results/season_rest_fault_after.json
  --out tests/research/results/season_rest_fault_read.json`
- Exit codes:
  - **0**: whatever the word is; prints `wrote ...` twice (the JSON and `season_rest_fault_read.md`);
  - **2**: an input is malformed;
  - **3**: an input file is missing.

**STEP 4**, in `"$W10"`:
- `git add -f` the four files:
  - `tests/research/results/season_rest_fault_before.json`
  - `tests/research/results/season_rest_fault_after.json`
  - `tests/research/results/season_rest_fault_read.json`
  - `tests/research/results/season_rest_fault_read.md`
- `git status --short` lists exactly these four as added;
- commit `research: injected-fault check of the season rest levels, ADR-090 section 9 (HI-10)`;
- `git push -u origin agent/HI-10`; `git worktree remove ../grovsen-hi10-run`.

#### (f) What `HI-9` builds (qa-engineer's paths only; nothing under `src/`)

1. **`tests/research/product/site_run_detector.py`** (changed). `SiteRunDetector.__init__` gets a keyword
   `stored_config: Mapping[str, Any] | None = None`. When it is not `None`, `prepare` adds one
   `OperationalConfig(tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, config_json=<a deep copy>)` row and
   commits it **before** `_upload` in the same `go()` (**superseded 2026-12-22, §9.4.3: after `_upload`, before
   `calibrate_site_detectors`**). With `None`, `prepare` is today's, call for call. Every
   existing caller passes nothing, including `real_data_check`, `run_product_stuck` and `run_product_pairs`.
   Module docstring: one sentence citing ADR-090 §9.3.
2. **`tests/research/product/season_rest_fault.py`** (new, pure: no database, no clock, no file read).
   Constants:
   - `FAMILY = "humidity_stuck"`, `TAU = 0.10`;
   - `REPORT_KEYS` (the read) and `ARM_KEYS` (an arm file);
   - `FORBIDDEN_KEYS = real_data_recheck.FORBIDDEN_KEYS | {"dwell_values_by_season", "levels"}`.

   Functions:
   - `min_found_before(tau) -> int`: `m_min` of (d);
   - `smallest_detectable_loss(found_before, tau) -> int | None`: `L*` of (d);
   - `event_outcomes(events, fault_alerts, clean_alerts, season_map) -> list[dict]`: one dict per event with
     `key`, `variant`, `week`, `day`, `split`, `season`, `hit`, `clean`, through
     `metrics.recall_and_coincidence([event], ...)`;
   - `variant_blocks(outcomes, split) -> dict`: per variant, `events`, `hits`, `clean_coincidence`,
     `clean_coincidence_rate`, `recall_wilson95` and `detected` (`run_product_stuck.detected`);
   - `params_digest(params) -> str`: sha256 of the sorted-key JSON without `dwell_values_by_season` and
     `site_context_signature`;
   - `alerts_digest(alerts, exclude_channel) -> str`;
   - `season_levels_view(params) -> dict`: `season_levels_present`, and per season `weeks`, `count`,
     `over_limit`, `levels_count`. Never a level;
   - `forbidden_keys(obj) -> list[str]`;
   - `read(before, after, *, product_stuck=None) -> dict`: the rule of (d), exactly. Keys `REPORT_KEYS` =
     `meta`, `word`, `reasons`, `readable` (the 8 checks), `counts` (`n_test_expected` derived as
     len(variants) × len(`CLEAN_WEEKS_TEST`) × len(`EVENT_DAYS`), `n_test_kept`, `n_paired`, `F_before`,
     `F_after`, `L`, `G`, `C_before`, `C_after`, `B_before`, `B_after`), `intervals` (`recall_before`,
     `recall_after`, `loss`), `conditions` (the 5 of (d), each with `holds`), `build`, `beside`, `limits`.
     It raises `RuntimeError` when its output holds a forbidden key;
   - `render_markdown(report) -> str`: first the word and the reasons, then whether the build was active, the
     counts and intervals, the conditions, the beside tables and the limits. No recommendation.
3. **`tests/research/product/run_season_rest_fault.py`** (new, the arm CLI; `--arm {before,after}`,
   `--out`; no `--only`, no seed option).
   - `SEASON_DOCUMENT` = `real_data_recheck.config_arms(default_operational_config())["season_map_only"]`.
   - `arm_table(arm)`: a context manager. For `before` it sets
     `src.models.site_detection.stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` to `()` and restores it
     in `finally`. It raises `NotTheBuild` when that attribute or `StuckTolerantDetector.rest_levels_per_season
     is True` is missing.
   - `run_arm(raw, arm, *, seed=INJECTION_SEED) -> dict`, inside `arm_table(arm)` with
     `get_operational_config_store().reset()` before and after:
     - `SiteRunDetector(["stuck_tolerant"], stored_config=SEASON_DOCUMENT)`, `prepare(raw)`;
     - the clean run, then per `humidity_stuck` variant `schedule_events`, `inject(raw, ..., seed=seed)` and
       `alerts`;
     - `event_outcomes` for the kept events of the test and calibration weeks.

     Output keys `ARM_KEYS`: `arm`, `seed`, `family`, `channel`, `season_map`, `rest_level_quantities`,
     `humidity_bindings` (the number of stuck_tolerant bindings on `["humidity"]`), `humidity_binding`
     (`binding_key`, `quantity` from `channel_rows`, `state`, `state_reason`, `season_levels_view`),
     `pooled_params_digest`, `other_channels_clean_digest`, `events_scheduled`, `events_outside_frame`,
     `events`, `budget_humidity` (`channel_budget` of the clean run, channel humidity), `meta`
     (`run_product_stuck._meta`). It raises `RuntimeError` on a forbidden key.
   - `main(argv=None, *, frame=None) -> int`, with exit codes 0, 3 and 4 as in (e).
4. **`tests/research/product/run_season_rest_fault_read.py`** (new, the read CLI): `--before`, `--after`,
   `--out`. It reads the two files and, when present, `tests/research/results/product_stuck.json` for the beside
   figures. It calls `read`, then writes the JSON (`indent=1`, sorted keys) and the Markdown beside it. Exit codes
   0, 2 and 3 as in (e). A second run gives byte-identical files.
5. **`tests/research/product/test_season_rest_fault.py`** (new). The read is tested on small arm documents built
   in the test; the harness on `conftest.product_frame()`. At least these tests:
   - `test_inert_build_is_not_readable`: no `dwell_values_by_season`, and also every season empty; `L = 0` still
     does not give `met`;
   - `test_before_arm_with_season_levels_is_not_readable`;
   - `test_arms_of_different_runs_are_not_readable`: commit, tenant hash, seed, season map, tracked changes;
   - `test_different_event_sets_are_not_readable`;
   - `test_changed_pooled_params_are_not_readable`;
   - `test_changed_other_channels_are_not_readable`;
   - `test_humidity_binding_must_be_unique`;
   - `test_too_few_found_before_is_not_readable`: `m_min - 1` gives not readable; `m_min` with `L = 0` gives met;
   - `test_min_found_before_follows_from_tau`;
   - `test_no_loss_is_met`;
   - `test_loss_rule_flips_at_smallest_detectable_loss`: `L* - 1` gives met, `L*` gives not met, at
     `F_before` = the derived `n_test_expected`;
   - `test_events_with_clean_coincidence_before_are_not_paired`;
   - `test_found_after_only_through_a_clean_alert_counts_as_lost`;
   - `test_more_clean_coincidence_after_is_not_met`;
   - `test_higher_budget_after_is_not_met`;
   - `test_variant_found_before_and_not_after_is_not_met`;
   - `test_recall_intervals_apart_is_not_met`;
   - `test_read_is_byte_identical_on_a_second_run`;
   - `test_forbidden_key_raises`;
   - `test_no_count_is_typed`: the module sources hold no literal 192, 24, 35 or 12 used as a count
     (`inspect.getsource`);
   - `test_event_outcomes_sum_to_evaluate_counts`: on a stub detector, the sums equal `detector_api.evaluate`'s
     `hits` and `clean_coincidence` per split;
   - `test_before_arm_patches_the_rest_level_table_and_restores_it`: also `NotTheBuild` when the attribute is
     missing;
   - `test_prepare_stores_the_season_map_only_when_given`: with `stored_config`, exactly one row, and
     `build_site_context` of it has the season map and no day window; without it, no row;
   - `test_season_document_is_the_default_documents_map`;
   - `test_arm_on_synthetic_frame`: `main(..., frame=product_frame())` for both arms exits 0; keys equal
     `ARM_KEYS`; the test events per variant = 2 × the test weeks of `conftest.PRODUCT_WEEKS`; no forbidden key;
     the before arm has `season_levels_present` false;
   - `test_without_tenant_file_arm_reports_blocked`.

### 9.4 The first run of `HI-10` stopped in the harness guard: cause and fix (2026-12-22)

Written by the architect on 2026-12-22 with Read and Grep only. **Nothing was run**: no test, no git command, no
tenant file. Read: `tests/research/product/site_run_detector.py`, `run_season_rest_fault.py`, `conftest.py` and
`test_season_rest_fault.py:500-644` in the worktree of `agent/HI-9` (`e4f451b`, equal to `origin/agent/HI-9`);
`src/api/services/site_detection_runner.py:225-690, 821-850` and `cold_run_upload.py:425-494` there;
`src/models/site_detection/pair_checks.py:380-424`; `src/config.py:3015-3016`; `tests/research/injection/weeks.py`;
`tests/research/results/product_stuck.json` (binding settings and `meta` only); `scripts/agents/dispatch.sh:85-150`.

#### 9.4.1 What happened

As the goal of 2026-12-22 reports it: on the Mac, both arms of `HI-10` (before and after) exited 1 inside
`SiteRunDetector.prepare`, in `_check_frozen_calibration` (`site_run_detector.py:399-410`), with
`pair_air_canopy/temperature|measured_plant_temp is not calibrated on the 13 calibration weeks: from/to/used =
(2026-03-16T00:00Z, 2026-11-09T00:00Z, 16)`.

**No number exists.** `prepare` is the first step of `run_arm` (`run_season_rest_fault.py:123-124`). It raised before
the clean run (`:126`), before any injection (`:130-138`), and before the arm file is written (`:192-193`). So there
is no hit, no clean coincidence, no budget and no result file from either arm. The run followed §9.3 (e): "any other
code: stop and report". The rule of §9.1 item 4 and of `.agents/rules/common.md` 3 (nobody changes code after seeing
a number) **is not broken** by the fix below. What the message shows (16 weeks and two dates) is calibration
bookkeeping of a kind that the read does not count. It is not an outcome of the check.

#### 9.4.2 The cause

The explicit weeks were handed over correctly. The runner **kept older params** for one binding, and the guard
reported that. The chain, each step read in the code of `agent/HI-9`:

1. `HI-9` stores the season-map row **before** the upload (`site_run_detector.py:369-376`, as §9.3 (b) and (f) 1
   said).
2. The upload runs the production trigger: `run_site_detectors` with calibration and **no** explicit weeks
   (`cold_run_upload.py:466-478`; `site_detection_runner.py:844`, `clean_weeks=None`). With the row stored, that
   first calibration now has a season map.
3. `pair_air_canopy` declares `calibrates_per_season = True` (`pair_checks.py:392-395`). With a season map and no
   explicit weeks it gets the newest `max_weeks` clean weeks **of each season** (`site_detection_runner.py:436,
   439-458`). On a fresh database `max_weeks` is `max(SITE_DETECTOR_TARGET_CLEAN_WEEKS, 0 +
   SITE_DETECTOR_MIN_CLEAN_WEEKS)` = 8 (`src/config.py:3015-3016`). Two seasons give up to 16 weeks. The tenant file
   has that many: `clean_weeks_used` = 16, from 2026-03-16 to 2026-11-09. This is the triple in the error.
4. Then `prepare` calls `calibrate_site_detectors` with the 13 explicit weeks (`site_run_detector.py:380-387`). The
   runner does take them (`:437-438`, `weeks = explicit`, n = 13). But the binding already has params with
   `used` = 16, and the gate "not enough new clean weeks" (`:505-520`) keeps the stored params when
   `n < used + SITE_DETECTOR_MIN_CLEAN_WEEKS` and the context signature is unchanged. 13 < 16 + 4, and the signature
   is the same (same row in both calibrations). So the params of step 3 stay, with their from/to/used.
5. `_check_frozen_calibration` looks at every row with params, not only `stuck_tolerant`, and raises. **The guard is
   right**: the frozen calibration of §9.3 (b) did not happen for that binding.

Why the earlier runs worked on the same file. `run_product_stuck` on 2026-12-10 (`product_stuck.json`, commit
`0c34551`) stored no row. Without a season map every kind gets at most 8 weeks at the upload trigger, and 13 ≥ 8 + 4,
so the explicit calibration replaced the params. That file shows `clean_weeks_used` 13 on its six bindings.

Why the tests of `HI-9` did not see it. `conftest.product_frame()` has the weeks 0, 1, 2, 4, 5 and 25
(`conftest.py:15`): a few weeks and, for the calibration, one season. The upload trigger cannot reach 10 used weeks
there, so the gate never keeps params. And `test_prepare_stores_the_season_map_only_when_given` pinned the wrong
order ("the row is committed before the upload", `test_season_rest_fault.py:565`). The lesson "acceptance names the
exact input that reaches the code path" applies: the synthetic frame did not reach this path.

Why §9.3 missed it. §9.3 (b) copied the order "row first, then upload" from `run_real_data_recheck.run_arm`. That
runner has no explicit weeks and no frozen calibration, so the order is harmless there. In `SiteRunDetector` the two
statements of (b), "the row is stored before the upload" and "the calibration is frozen on the 13 explicit weeks",
cannot both hold on a site with more than 9 clean weeks over two seasons. The architect's error, not the worker's:
`HI-9` built what (f) 1 said.

**Not verified by a run.** The chain is read from code and fits the reported triple (16 = 2 × 8). `HI-11`
reproduces it on synthetic data before it changes anything (§9.4.4). If it cannot, the diagnosis is open and the
task stops.

#### 9.4.3 The fix: the row is stored after the upload and before the frozen calibration

In `prepare`'s `go()` the conditional `OperationalConfig` block moves from before `_upload` to between `_upload` and
`calibrate_site_detectors`. Nothing else changes. The order is then:

1. upload, with the production trigger, **without** a row: exactly the upload of every product-harness run since
   PR-12, including the 2026-12-10 run on this file. Every kind gets at most 8 weeks;
2. the row is added and committed;
3. `calibrate_site_detectors` with the 13 explicit weeks. 13 ≥ 8 + 4, so every binding with params is calibrated
   again on the explicit weeks, now with the season map (for the two kinds that read it, the changed context
   signature asks for the same). `stuck_tolerant` gets the rest weeks = the explicit weeks (D4), as (b) says;
4. the guard, **unchanged**; then the clean run and the injected runs, all with the season map.

What stays as §9.3 fixed it: the document (`season_map_only`, the code default map), both arms storing the same
document, the 13 explicit weeks, the rest weeks, the before arm of (a), the events of (c), the rule of (d), τ, the
seed, the week lists, the read and its tests. Nothing under `src/` and nothing under `tests/research/injection/`
changes. The guard is not loosened and not limited to `stuck_tolerant`.

What changes against §9.3: one sentence of (b) and one of (f) 1 (the moment the row is stored), and the commit the
arms run on (§9.4.5). What the upload trigger wrote without the season map does not reach a counted number:
its `site_detectors` rows are written again in step 3 (params, budget, from/to/used and state,
`site_detection_runner.py:581-591`), and its episodes are deleted at the start of every `alerts` call
(`site_run_detector.py:550-556`). Both arms use the same order, so the events stay paired.

| Option | For | Against | Choice |
|---|---|---|---|
| Row after the upload, before the frozen calibration (chosen) | The upload is the one that ran on this file on 2026-12-10. The frozen calibration of (b) holds for every kind. The guard stays as it is and still checks every row | One sentence of (b) and (f) 1 changes. Rests on 13 ≥ 8 + 4, as every product-harness run since PR-12 does | **yes** |
| Row before the upload, upload trigger switched off for the arm (`SITE_DETECTORS_ENABLED=false`) | Keeps the sentence of (b). No gate to pass: the explicit calibration is the first | The upload is then not the production path (lesson: reproduce the production path), and no earlier run on this file used it. The architect did not read what else the missing trigger leaves undone | no |
| Limit the guard to the rows of `detector_ids` | One line | Hides a real difference: `pair_air_canopy` would stay on 16 other weeks. The goal rules it out: the guard and the calibration must agree | no |
| Delete or empty the `site_detectors` rows before the explicit calibration | Independent of the gate | Writes product tables by hand inside a harness whose point is the production path | no |
| A change of the gate in the runner | Explicit weeks would always win | Under `src/` (backend-engineer), production behaviour, outside the goal | no |

Known limit, unchanged and not new: the frozen calibration rests on 13 explicit weeks against at most 8 weeks from
the upload trigger. With a longer first selection it would be kept again; the guard reports that, as it did here.

#### 9.4.4 Task `HI-11` (qa-engineer, base `agent/HI-9`)

Files: `tests/research/product/site_run_detector.py` and `tests/research/product/test_season_rest_fault.py`. Nothing
else.

- **First the reproduction, then the change.** On a synthetic frame with clean weeks in both seasons of the default
  map, a control puts the row in the scratch database before the upload (the order of `agent/HI-9`) and `prepare`
  raises the `RuntimeError` of §9.4.1 for a `pair_air_canopy` binding. If no synthetic frame gives that, the task
  stops as blocked and reports what it measured.
- `prepare`: the block moves (§9.4.3). The module docstring says the new order and cites §9.4.
- Tests, in `test_season_rest_fault.py`:
  - `test_row_before_the_upload_keeps_the_upload_calibration_and_the_guard_raises` (the control above);
  - `test_prepare_with_stored_config_freezes_every_kind_on_the_calibration_weeks` (same frame, the fixed order:
    `prepare` returns, and a `pair_air_canopy` row with params carries the 13 weeks);
  - `test_prepare_stores_the_season_map_only_when_given`: same name; it now pins "no row at the upload, one row at
    the frozen calibration".
- No run on the tenant file. That is `HI-10`'s.

#### 9.4.5 `HI-10` after the fix

- `HI-10` depends on `HI-6` and `HI-11`.
- **The arms run on `agent/HI-11`**: the run worktree of §9.3 (e) STEP 1 is
  `git worktree add --detach ../grovsen-hi10-run origin/agent/HI-11`, and `meta.commit` of both arms equals
  `agent/HI-11`. Every other command, exit code and file name of §9.3 (e) is unchanged.
- `HI-6` ran on `agent/HI-9`. `agent/HI-11` differs from it only in the two files of §9.4.4 (`HI-11`'s acceptance
  checks that nothing under `src/` differs), and the recheck runner of `HI-6` never passes `stored_config`. So
  `HI-6` is not run again. `HI-G2` names each run's `meta.commit`, as its task already says.
- **Base of `HI-10`: `agent/HI-6`, unchanged.** The goal of 2026-12-22 names `agent/HI-9` as its base; in
  `.agents/tasks.json` it has been `agent/HI-6` since 2026-12-16, so that the one pull request carries `HI-6`'s
  eight files. `agent/HI-11` is not its base, because `agent/HI-11` starts from `agent/HI-9` and lacks those files.
- **The join.** `dispatch.sh` (`:131-148`) starts a task only when each dependency's branch is an ancestor of the
  task's base. So after the verifier PASS of **both** `HI-6` and `HI-11`, and not before, the orchestrator merges
  `agent/HI-11` into `agent/HI-6` (disjoint paths: result files against the harness file and its test) and pushes
  `agent/HI-6`. `agent/HI-10` is then created from that `agent/HI-6`. `agent/HI-11` itself is not moved, so the
  commit the arms name stays fixed.
- Before the rerun the person checks that no `season_rest_fault_*` file is left in the results directory and
  removes the run worktree of the first attempt.
- If an arm stops in the guard again: stop and report, as before. Nobody edits code on the Mac.

#### 9.4.6 For Eugene to see (no answer needed to proceed)

1. The fix changes **when** the season map is stored in the scratch database, not what is stored or measured. The
   architect reads this as a harness order, inside "fix the harness". If Eugene reads it as a change of the method,
   `HI-11` must not be dispatched.
2. The join of §9.4.5 is a branch merge by the orchestrator after two verifier PASSes. `HI-6` is still `todo` in
   `.agents/tasks.json` although `origin/agent/HI-6` exists; its verifier has to pass first.
   (**Superseded 2026-12-22, §9.5.5:** no join is made; `HI-6R` and `HI-10R` sit on one line.)

### 9.5 The code review of the line: every comment applied in the same pull request (2026-12-22)

Written by the architect on 2026-12-22 with Read and Grep only. **Nothing was run**: no test, no git command, no
tenant file. Read: `docs/review/agent-HI-9.md` in full; in the worktree of `agent/HI-11` (`d97e9833`, equal to
`origin/agent/HI-11` by the two ref files): `src/api/services/site_detection_runner.py:215-640`,
`src/api/services/site_detection_data.py:95-350`, `src/models/site_detection/stuck_tolerant.py:370-510, 890-1170`,
`site_context.py:105-172`, `contracts.py:1-60`, `tests/api/test_site_detection_runner_season_rest.py` in full,
`tests/research/product/season_rest_fault.py:255-317`, `site_run_detector.py:50-110, 300-600`,
`run_season_rest_fault.py:60-200`, `test_season_rest_fault.py:598-735`, `run_real_data_recheck.py:104-142`;
`scripts/agents/dispatch.sh:90-150`. Every line number below is of that commit.

The review's verdict is NEEDS FIXES with one blocking finding (F1) and six notes. **Eugene's standing rule: every
review comment is applied in the same pull request; none is deferred by choice.** This section says what is done for
each, who does it, and how "no result changes" is checked.

#### 9.5.1 Every comment and what happens to it

| Comment | What is done | Task |
|---|---|---|
| **F1**, items 1 and 2: the rest weeks are chosen before the keep-params gate (`:505`) and the calibrating gate (`:522`), so every timer tick scans up to a year of rows per season for every `stuck_tolerant` binding | The block `:470-493` moves below both gates, just before `since = min(...)` (`:531`). It then runs only for a binding that is really recalibrated. Named test `test_kept_params_and_calibrating_bindings_select_no_rest_weeks` | `HI-14` |
| **F1**, item 3 ("for the architect"): a binding whose quantity is not in D1's table still gets rest weeks and the wide frame on a real recalibration | **Fixed now** (§9.5.2, A1): the runner asks the detector per binding | `HI-13` then `HI-14` |
| **F1**, last sentence ("for the architect"): the frame is loaded over the contiguous span of pooled and rest weeks | **Fixed now** (§9.5.2, A3): the frame is loaded over the pooled span and the rest weeks only | `HI-14` |
| **N1**: the rest levels of a week are computed again in every fold | **Fixed now** (§9.5.2, A2): one cache per calibration of one binding, owned by the runner | `HI-13` then `HI-14` |
| **N2**: the real-detector runner test compares key names only | The test compares every pooled value except `site_context_signature`, as the reviewer wrote it | `HI-14` |
| **N3**: `isinstance(x, int)` accepts `bool` for `budget_humidity.test.sum` and `humidity_bindings` (`season_rest_fault.py:291-292`, `:296`) | `type(x) is int` in both places; a test with `True` in each place | `HI-12` |
| **N4**: `stuck_tolerant.py:1130` calls the private `site_context._week_season_of` | Renamed to the public `week_season_of` (`site_context.py:135`, `:162`; `stuck_tolerant.py:1130`). No alias is kept: these are the only uses in the repository (Grep) | `HI-13` |
| **N5**: two `from collections.abc import` lines and two `from src.db.models import` lines in `site_run_detector.py` (`:87-88`, `:101-102` on `agent/HI-11`; the review gives the numbers of `agent/HI-9`) | Each pair merged into one line. No other line of the file changes | `HI-12` |
| **N6**: the `SiteDetector` contract docstring does not name the hook | `contracts.py:15-24` names `calibrates_per_season`, `rest_levels_per_season`, `season_rest_levels` with its cache argument, and `wants_season_rest_levels` | `HI-13` |
| "Type hints": `_identity(e) -> tuple` is unparameterised (`season_rest_fault.py:317`) | The return type gets its element types | `HI-12` |
| "Type hints": the test fakes `RestFake.calibrate` and `RestFake.season_rest_levels` are untyped ("acceptable in tests") | Annotated: `HI-14` edits both methods anyway | `HI-14` |
| Guardrail "code duplication": `repo_relative` exists twice, in the two read CLIs | **No change.** The reviewer states this as "not triggered" (the rule starts at three copies). It is a check that passed, not a comment | none |

One fact of F1 is **not** changed, and Eugene may overrule this: the per-season choice of the rest weeks stays one
`select_clean_weeks` call per season name (twice with the default map), and each call loads the rows of the span it
scans, the other season's rows included (`site_detection_data.py:329-342`). The review lists this as a cost, and its
fix for it is the move below the gates. After `HI-14` the two calls run only when a humidity binding is really
recalibrated: when at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` new clean weeks exist, or when the context signature
changes. Making it one scan needs a new selector in `site_detection_data.py` that caps per season, and a rewrite of
`test_rest_weeks_are_selected_per_season_and_capped`, whose mutation checks the verifier already ran. The architect's
recommendation: not in this pull request. If Eugene reads the fact as a comment under his rule, it is one more
backend-engineer task before `HI-6R`.

#### 9.5.2 Additions to D2 and D4

**A1. The runner asks the detector, per binding, whether it wants rest weeks.** A kind with
`rest_levels_per_season = True` **may** offer `wants_season_rest_levels(bound, context) -> bool`.
`StuckTolerantDetector` offers it as `_season_rest_spec(bound, context) is not None` (`stuck_tolerant.py:896-909`):
true only for a bound quantity of D1's table with a season map. This is the function that `season_rest_levels`
(`:1118-1120`) and the signature (D5, `:983`) already use, so the three cannot disagree. The runner chooses rest
weeks for a binding only when all hold: `_rest_levels_per_season(detector)`; `ctx.season_map is not None`; and the
method is absent, or returns exactly `True`.

- A kind without the method gets rest weeks as before. The fakes of the `HI-4` tests have none, so those tests
  stay as they are.
- For a binding that does not want them, the runner's calls are those of before ADR-090: no extra selection, the
  frame over the pooled span, no `season_rest_levels` call. The result is the same as today, because today
  `season_rest_levels` returns a copy equal to its input for such a binding.
- **A consequence for §9.3 (a).** In the before arm the table is `()`, so no binding wants rest weeks. The sentence
  "the runner's D4 path still runs (the union frame, the extra calls)" no longer holds: the before arm now makes the
  calls of before ADR-090. Its results do not change. The before arm is closer to "the detector without the build",
  not further from it. The checks of §9.3 (d) are untouched.

| Option | For | Against | Choice |
|---|---|---|---|
| An optional public method on the detector, built on `_season_rest_spec` (chosen) | One source of truth for "this binding gets levels". The runner never reads D1's table or a quantity. Old fakes keep working | One more optional name in the contract | **yes** |
| The runner reads `SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` and the binding's quantity | No detector change | The runner then knows a detector's rule (CLAUDE.md: thresholds and tables are the detector's). Two places to keep equal | no |
| Leave item 3 as it is | No change | Every non-humidity binding loads up to two years of rows on each recalibration for nothing. Eugene's rule | no |

**A2. One cache of the per-week rest levels per calibration of one binding (N1).** `season_rest_levels` gets an
optional last argument `week_levels_cache` (a mutable mapping, default `None`). With a mapping, the detector looks up
and stores the per-week level list under the key (channel key, week key, `min_hours`, `min_samples`, `tolerance`,
`dwell_width`): the four values that `_week_rest_levels` (`:451-467`) depends on, plus the week. `None` gives today's
code path. `_calibrate_binding_sync` (`:291-334`) creates one empty dict per call and passes it to the full call and
to every fold call.

- The detector keeps nothing between calls. The caller owns the mapping and drops it when the calibration of the
  binding ends (ADR-030 §3.2 holds).
- The caller guarantees that, within one mapping, a week key always names the same frame. This holds in
  `_calibrate_binding_sync`: the rest frames of a fold are a subset of `rest_frames` (`:330`).
- A fold whose pooled params differ from the full params misses the cache and computes, as today. So the cache can
  only skip a computation whose inputs are identical. No value changes.
- The cache holds lists of levels in memory only. It is never stored, logged or put into evidence.

| Option | For | Against | Choice |
|---|---|---|---|
| A cache argument owned by the runner (chosen) | No state in the detector. Explicit lifetime. About (folds + 1) × rest weeks runs of `_core` become about rest weeks runs when the fold params equal the full params | One more optional argument; the test fake must accept it | **yes** |
| A cache inside the detector object | No signature change | State between calls, against ADR-030 §3.2. The registry's detector objects are shared by every site of the one API process | no |
| The runner computes the per-week levels itself | No detector change | The runner would hold detector logic | no |
| Leave N1 | No change | About twice the calibration time for a humidity binding (the review's estimate). Eugene's rule | no |

**A3. The calibration frame holds the pooled span and the rest weeks, nothing between them.** Without rest weeks:
one `load_channel_frame` call over `[since, upto)` of the pooled weeks, exactly the call of before ADR-090. With rest
weeks: the spans are the pooled span and each rest week; overlapping or touching spans are merged; one
`load_channel_frame` call per merged span, oldest first; the frames are joined in time order (one span: no join).
`_week_frames` (`:215-222`) cuts each week out by its timestamps, so every week's frame holds the same rows as
before.

What it saves is smaller than the review's sentence suggests. After A1 only a binding that wants rest levels gets
rest weeks, and such a binding needs the rows of **both** seasons. What is no longer loaded are the weeks between the
rest weeks that are not clean. It is done because the comment is in the review and the change is small. The cost is
more queries for one recalibration: one per run of adjacent weeks.

#### 9.5.3 Nothing measured may change, and how that is checked

The fixes are made **after** a number exists: `HI-6` ran on `agent/HI-9` (`e4f451bc`), and the goal of 2026-12-22
gives its line as 111 of 136 false and 0 of 8 true humidity episodes cleared. (The architect did not read the result
files: `origin/agent/HI-6` is not in a worktree here.) `.agents/rules/common.md` 3 forbids tuning code toward a
number. These fixes are review comments about cost, tests and names. None of them is meant to change a param, an
episode or a count, and each task must show that it did not. Four checks, in this order:

1. **The existing tests, unchanged.** `HI-13`: every test of `tests/models/test_site_detection_stuck_season_rest.py`
   passes with its body unchanged. `HI-14`: every `HI-4` test of
   `tests/api/test_site_detection_runner_season_rest.py` passes; only the last one (N2, made stricter) and the fake
   `RestFake` change. The runner tests of before ADR-090 pass unchanged.
2. **A byte-equal snapshot before and after, on synthetic data.** `HI-12` adds
   `tests/research/product/run_season_rest_snapshot.py`, **before** any fix under `src/`. It writes one JSON file with
   sorted keys, no clock and no commit id. The file holds the full stored params of every `site_detectors` row
   (levels included; the data is synthetic and the file is never committed), `calibrated_from`, `calibrated_to`,
   `clean_weeks_used`, the state, and the clean-run alerts, for these scenarios:
   - **frozen**: the product harness with the stored season map (`SiteRunDetector(stored_config=SEASON_DOCUMENT)`,
     `prepare`, `alerts`), on `conftest.product_frame()` and on the two-season frame of `HI-11`
     (`test_season_rest_fault.py:624-631`), each with the table at its default and with the table emptied (the two
     arms of §9.3 (a)). This is the path `HI-10R` measures: explicit weeks, so the rest weeks are those weeks.
   - **selected**: the season-map row stored **before** the upload and no explicit weeks, on the two-season frame,
     so the upload's own trigger calibrates and the rest weeks come from `select_clean_weeks` per season. This is the
     path `HI-6R` measures (`run_real_data_recheck.run_arm`, `:117-124`), and the one F1 moves.

   The tool exits with an error when the humidity binding of scenario *selected* has no `dwell_values_by_season`, or
   when no *frozen* scenario with the default table has a level: an inert snapshot proves nothing (lesson:
   "acceptance names the exact input that reaches the code path").

   `HI-13` and `HI-14` each run the tool at `agent/HI-12` and at their own HEAD, on one machine, and `cmp` the two
   files. They must be byte-equal. `agent/HI-12` has the `src/` of `agent/HI-11`, the code both Mac runs were to
   measure. A difference is a FAIL of the task. Nobody edits the tool or an expected value to make it pass.
3. **The CI full suite** on the line, as for every task.
4. **The Mac runs again** (§9.5.5). They are the only check on the real file.

| Option for check 2 | For | Against | Choice |
|---|---|---|---|
| A tool run at two commits on one machine, outputs compared (chosen) | No committed expected file. Full params compared, not digests. Reaches both runner paths | The verifier makes a second worktree | **yes** |
| A committed expected file that a test compares | Runs in CI | Float results can differ in the last bit between the Mac, the cloud and CI; it would be a typed target | no |
| Compare the arm files of `run_season_rest_fault` | Tool exists | They hold digests and counts only, and `pooled_params_digest` leaves the season levels out; the selection path is never reached (explicit weeks) | no |

#### 9.5.4 Tasks and order

`HI-12` (qa-engineer) → `HI-13` (ml-engineer) → `HI-14` (backend-engineer), each on the branch of the one before,
starting from `agent/HI-11`. One task per owner (CLAUDE.md, File ownership).

- `HI-12` is first because the snapshot tool must exist on a commit whose `src/` is still the measured one. Its
  other edits (N3, N5, the hint) need nothing from the fixes.
- `HI-13` before `HI-14`: the detector offers the method and the argument before the runner uses them (the order of
  `HI-3` then `HI-4`). After `HI-13` alone the runner still calls the old way, which the defaults allow.
- **Recommended to the orchestrator:** after the verifier PASS of `HI-14`, dispatch the code-reviewer on
  `agent/HI-14` **before** the Mac runs. If the second review asks for another change under `src/`, the Mac runs
  would have to be made a third time.

#### 9.5.5 Both Mac runs again, on the final commit

**Why `HI-6` is run again.** §9.4.5 said that it need not be: `agent/HI-11` differed from the measured `agent/HI-9`
only in a harness file and its test. That no longer holds. `HI-13` and `HI-14` change four files under `src/` that
the recheck runs through (`site_detection_runner.py`, `stuck_tolerant.py`, `site_context.py`, `contracts.py`). §6
makes `met` of the re-measure necessary for the merge, and `HI-G2` records each run's `meta.commit`. The record must
name the code that is merged, not code that was changed afterwards. §9.5.3 argues and checks on synthetic data that
nothing changes. Only a run on the tenant file shows it for the real data.

**What is expected, and what happens otherwise.** The numbers of `HI-6R` are expected to **equal** the first run:
111 of 136 false and 0 of 8 true humidity `stuck_tolerant` episodes cleared, and the same word. This is an
expectation for reading the result. It is not a target and not an acceptance criterion. `HI-6R` reports what it
measures, beside the first run's figures read from `origin/agent/HI-6`. **A different number is reported as it is.**
Then the orchestrator stops before `HI-10R` and reports to Eugene, because a difference means that a fix changed
behaviour, against §9.5.3. Nobody changes code, the read or a constant to bring the number back.

- **`HI-6R`** (new task; replaces `HI-6`): the procedure of `HI-6`, with the run in a detached worktree at
  `origin/agent/HI-14` and the eight files committed on `agent/HI-6R`, branched from `agent/HI-14`. The file names,
  the commands, the read of §6 and its pass rule are unchanged.
- **`HI-10R`** (new task; replaces `HI-10`): the commands of §9.3 (e), with the arms in a detached worktree at
  `origin/agent/HI-14` and the four files committed on `agent/HI-10R`, branched from `agent/HI-6R`. The rule of
  §9.3 (d) is unchanged. Both Mac runs name one commit again, as §5 first planned.
- **New ids, not re-opened tasks.** `origin/agent/HI-6` exists and holds the first run. Re-opening `HI-6` with a new
  base would mean deleting or rewriting that branch. With new ids it stays as the record that `HI-6R` compares with.
  `HI-6` and `HI-10` get the title mark `SUPERSEDED` and the status `failed`, the repository's mark for a task that
  is not dispatched (the `CANCELLED` tasks use it). The first run of `HI-6` did not fail.
- **No join.** The line is straight (§5), so the merge of `agent/HI-11` into `agent/HI-6` of §9.4.5 is not made.
- Not known to the architect: whether `HI-10` was run again on `agent/HI-11` after the harness fix. If it was, its
  files stay on their branch as a record, and `HI-10R` shows its counts beside its own.
- `HI-G2` now depends on `HI-10R`, starts from `agent/HI-10R`, and also records the first run's line of §6 beside
  that of `HI-6R`.

#### 9.5.6 For Eugene to see (no answer needed to proceed)

1. The one F1 fact that is not changed: two selector scans per real recalibration of a humidity binding (§9.5.1,
   below the table). Say so if it should be fixed in this pull request.
2. The fixes are made after the first number of `HI-6`. §9.5.3 is the reason this does not break "no change after a
   number": no rule, constant or expected value moves, equality is checked before the rerun, and a different number
   is reported, not repaired.
3. Two contract additions (A1, A2) are part of this amendment. If either should not be made, `HI-13` and `HI-14`
   must not be dispatched.

### 9.6 The fault check reads `not met`: why one onset is lost, what the rule cannot tell, and what follows (2026-12-24)

Written by the architect on 2026-12-24 with Read and Grep only. **Nothing was run**: no test, no git command, no
tenant file. Eugene, 23-24 December (the goal's paraphrase, not his words): find why, then change; the pass rule of
§9.3 (d) stays fixed.

Read:

- the four result files of `HI-10R` in the worktree of `agent/HI-10R`: `tests/research/results/season_rest_fault_read.md`
  and `.json` in full, `season_rest_fault_after.json` and `_before.json` for the events of week 35 and the misses of
  one variant. The branch file, the worktree's branch and `origin/agent/HI-10R` all name `6ac31036` (three ref
  files); whether the worktree holds uncommitted edits was not checked;
- the code of `agent/HI-14` (`5f35f0a1`, same three-way check) in its worktree:
  `src/models/site_detection/stuck_tolerant.py` in full, `src/api/services/site_detection_runner.py:225-364`,
  `src/config.py:3026-3036, 3166-3220`;
- `tests/research/product/season_rest_fault.py` and `run_season_rest_fault.py` in full, `site_run_detector.py:540-601`,
  `tests/research/injection/faults.py` in full and `weeks.py` (worktree of `agent/HI-10R`);
- `docs/review/agent-HI-9.md` in full; ADR-102 in full; `tests/research/control_set/run.py` and `episodes.py` in
  full (this checkout);
- the other thread's plan, `/mnt/project-files/analysis/detection-refactor/ADR-101-anomaly-taxonomy-and-detection-architecture.md`
  (header, §3.1 rows 6 and 11, §3.2, §6, §7, §8.4, §9) and `decisions-log-2026-12-24.md`. That ADR is not in
  `docs/architecture/` of this checkout.

Not read: the tenant file, any reading, any rest level, the result files of `HI-6R`, `origin/main` as such (this
checkout is on a thread branch and was not compared with it).

#### 9.6.1 Measured facts (the committed files of `HI-10R`)

| # | Fact | Where |
|---|---|---|
| M1 | Word `not met`, one reason: `loss`. `F_before` 124, `F_after` 116, `L` 8, `G` 0, paired 164, kept 192 of 192. Upper limit of 8/124 is 0.122, above τ = 0.10. `L*` at 124 is 6 | `season_rest_fault_read.json`, `counts`, `conditions.loss`, `beside.L_star_at_F_before` |
| M2 | The 8 lost events are one onset, week 35 day 5, once per variant (8 of 8). Every other paired onset loses 0 | `beside.per_onset` |
| M3 | All eight readable checks hold: both arms name commit `5f35f0a1`, the same tenant hash, seed 0, the same events; the pooled params digest is equal; the clean alerts of the other channels are equal | `readable`, `meta.arms` |
| M4 | The after arm holds levels for both seasons: summer 5 weeks and 2 levels, winter 8 weeks and 8 levels, none over the limit. The week counts are the ones §9.3 (b) derived for the 13 calibration weeks | `beside.after_season_view` |
| M5 | At week 35 day 5, `clean` is false in both arms for every variant; `hit` is true before and false after | the two arm files, keys `<variant>\|35\|5` |
| M6 | Clean side, test weeks: coincidences 28 and 28; humidity clean episodes 27 before, 26 after. Calibration weeks: 14 before, 10 after | `counts`, `beside.budget_humidity` |
| M7 | Calibration weeks (in sample, not read by the rule): hits per variant 17 before, 14 after | `beside.per_variant` |
| M8 | Before the build, 5 paired test onsets are found in no variant (weeks 25, 26, 30, 34 day 3; week 41 day 5): 40 of the 164 paired events | `beside.per_onset` |
| M9 | The season of the lost onset is summer in both arm files. By the schedule it starts on 7 September at 02:00 UTC (ADR-102 §10.2, hand arithmetic from `weeks.py:16-22` and `faults.py:163-175`), so neither the 8 h nor the 24 h hold crosses a season boundary of the default map | arm files; `faults.py`, `weeks.py` |

#### 9.6.2 Facts read in the code (`agent/HI-14`; read, not run)

- **C1.** `alerts` runs the detectors with `calibrate=False` (`site_run_detector.py:562-571`). Every run of an arm
  detects with the params that `prepare` stored.
- **C2.** Detection reads the season block in one place: `_decisions` ORs "the window's median is within
  `dwell_width` of a level of the sample's season" into `at_dwell` (`stuck_tolerant.py:326-330`). A flat window that
  is `at_dwell` is cleared (`:335`). Nothing else uses the block. Relative humidity has no minimum duration
  (`config.py:3202-3210`), so no second step can drop a run.
- **C3.** A `hold` writes the first finite value of the event's rows over the whole event; jitter is symmetric around
  that value and rounded to the channel's step (`faults.py:269-276`). The eight variants of one onset hold the same
  value.
- **C4.** The stored params come from the first `season_rest_levels` call of the calibration, made with an empty
  cache (`site_detection_runner.py:343-354`). So every stored level was computed, not looked up. The cache is used
  only by the fold calls that follow (`:357-364`), and those feed the budget counts and the state.
- **C5.** With explicit weeks the rest weeks are the 13 calibration weeks (D4). The summer ones are weeks 18, 20, 21,
  23 and 24 (§9.3 (b)); M4 agrees with the counts.

#### 9.6.3 Why the onset is lost

**What follows from M3, C1, C2 and C3 (a deduction from measured facts and code, not a measurement).** The two arms
ran the same code on the same injected data with equal pooled params. They differ only in the season block. That
block can only turn a flagged sample into a cleared one, and only for a flat window whose median lies within
`dwell_width` of a level of its season. At week 35 day 5 an episode was reported inside the event window before and
none after, in all eight variants. So the flagged samples of that hold were cleared by the season term: **the value
the fault holds at that onset lies within `dwell_width` of one of the two summer rest levels.** This is the first
candidate cause of the goal. The fault is hidden because it looks like a rest.

The loss in all eight variants fits C3: one value, eight times. It also fits M2: 8 or 0 per onset, never between.

**The other candidates.**

| Candidate | Finding | Basis |
|---|---|---|
| An edge of the per-week level cache (§9.5.2 A2) | **Not the cause** of a stored level. The stored levels are computed with an empty cache (C4). A cache error could change a fold's count, never the params the arms detect with | Code reading. Also `HI-13`'s test `test_week_levels_cache_gives_the_same_params` and the byte-equal snapshots of `HI-13` and `HI-14` (synthetic data) |
| The rest weeks chosen near week 35 | **Not the case in the harness.** The rest weeks are the 13 fixed calibration weeks, the summer ones from 7 May to 24 June, ten weeks or more before week 35. Week 35 is a test week and gives no level (M4, C5) | Measured counts and code |
| A season boundary inside the hold | **No.** 7 and 8 September are summer in the default map (M9) | Dates |
| A minimum duration dropping the run | **No.** None exists for relative humidity (C2) | Code |

**What is a guess, and stays one until `HI-16` has run:**

1. Whether the clean signal was itself resting at that level when the hold began. The onset is at 02:00 UTC, at
   night; a hold copies the value of that moment; a rest level is by definition a value the signal sits at for hours.
   So "the probe froze while the air was at a usual night level" is the likely picture. Not measured.
2. The value, the level, the width of the band, and which May or June weeks gave the level. They are tenant data and
   are in no committed file, by design.
3. Why the 5 onsets of M8 are missed before the build. A pooled dwell value or the limit rest hiding them in the
   same way is likely; not measured.
4. How often a real probe sticks at a rest level. The harness cannot say: its faults are placed by a schedule.

**Not a harness artefact, with one limit that is real.** The arms, the events and the read did what §9.3 fixed. The
hole is in the rule (D2: "it can only clear"; §1 item 4 named this cost before the build). The limit: the 8 lost
events are **one** event seen eight times, as §9.3 (d) "Limits of the rule" says. Per onset the loss is 1 of the 17
test onsets that the old detector finds (5.9 %; Wilson 95 % about 1 to 27 %, the architect's arithmetic, not run).
This is beside. **It changes nothing in the rule and the word stays `not met`.**

**The read-only check that confirms or refutes the deduction** (`HI-15` builds it, `HI-16` runs it on the Mac). One
`prepare` of the after arm on the tenant file, no injected run. Per onset of the schedule, from the stored params and
the clean series the detector sees, **booleans and counts only**:

- `held_near_season_level`: the value a hold would copy at that onset lies within `dwell_width` of a level of the
  onset's season;
- `held_near_pooled_level` and `held_at_limit`: the same against the pooled dwell values and the limit rest (they
  explain M8, beside);
- `clean_flat_before_onset` and `clean_flat_at_season_level_before_onset`: the clean samples of the `min_hours`
  before the onset are flat within the tolerance, and their median is at a level of the season (guess 1);
- per season, how many clean samples of the test weeks lie within `dwell_width` of a season level, of how many (the
  share of time the rule excuses).

The word of that check is fixed here, before it runs. Over the test onsets that the before arm finds in at least one
variant (taken from the committed arm files):

- `confirmed`: at least one onset is lost, every lost onset has `held_near_season_level` true, and no onset that
  is not lost has it true;
- `refuted`: at least one lost onset has it false;
- `mixed`: anything else (a hold near a level that is still found). The code reading does not expect this; it would
  mean the deduction misses something.

The file holds no value, no level, no width and no distance.

#### 9.6.4 What the rule can tell, and what it cannot

- **It can tell** a flat window at a level the season's clean weeks never rested at in two weeks: flagged, as before
  the build.
- **It cannot tell a frozen probe from a rest when the frozen value is a rest level of that season.** It looks at
  the level only. It does not look at how long the flat lasts, at the hour, or at any other channel. Such a freeze is
  hidden for its whole length, 8 hours or 8 weeks: the season term has no bound in time.
- The same holds, since before this build, for the pooled dwell values and for the limit rest (`"always": True`,
  ADR-061 D1). The build widens an existing hole by the bands of its levels: 2 bands in summer and 8 in winter in the
  harness, more in production, where the lists come from up to 52 weeks per season (§9.3 (b) item 1).
- How much of the humidity range the bands cover is not known; `HI-16` gives the share of clean samples inside them.
- The other thread reached the same point from the taxonomy side: ADR-101 §6 R7 ("every excuse has a duration cap";
  §7 says this branch has none).

#### 9.6.5 Two narrow fixes, and their cost

Both keep D1 to D4, the pooled params, the tolerance and the window. Both act only inside the season term of C2 and
only for a quantity of D1's table. Both are defined here, before any run of them, and hold **no typed number**.

**Fix A: a rest at a season level is excused only for as long as the clean weeks ever rested there.**

- Calibration (`season_rest_levels`): each run that gives a level also has a length, from its onset to its last
  flagged sample. A season level keeps the longest length among the runs of its group: `max_rest_hours`, a list
  beside `levels`, same order and length (`[]` when `over_limit`).
- Detection (`_decisions`): for a sample whose window is flat with its median at level `L` of its season (inside
  the frame and with enough samples: the samples calibration takes its runs from), the rest so far is the time from
  the window start of the first sample of the unbroken stretch of such samples to this sample. The window is cleared by the season term only while that time is at most `max_rest_hours` of `L`. Beyond
  it the sample is judged as if the level were not there.
- Stored params without the list behave as today. The season part of the context signature (D5) gains a constant
  mark, so each humidity binding with a season map recalibrates once and gets the list.

| Cost of A | |
|---|---|
| A freeze at a rest level shorter than the longest clean rest there stays hidden | The 8 h variants at week 35 day 5 come back only if summer rests at that level are shorter than the hold. Not known. **A may leave the word `not met`** |
| A real rest longer than any in the rest weeks is flagged again | Some of the false episodes the build cleared return. `HI-6R2` measures how many; the read of §6 can move. In production the rest weeks include the episode's own week (§3 item 1), so few return in sample and more on new data |
| The episode starts late | It is reported once the cap is passed; its onset is the window start of the first flagged sample, not the start of the rest |
| A rest cut by a week edge is measured short | Rest weeks are separate frames; a rest across Sunday midnight counts as two. The cap is then too low and flags more |
| The timer path may not reach the cap | On this checkout the detection frame is `[span_start - lookback, span_end]` (`site_detection_runner.py:1023-1039`) and `lookback_hours` is 12 (`stuck_tolerant.py:921`). A stretch is measured inside the frame only, so a cap longer than the frame is never passed on a timer run. On an upload, and in all three checks, the frame is the whole span. Not solved here |
| Params grow by one list per season; one recalibration per humidity binding after the deploy | Under `SITE_DETECTOR_PARAMS_MAX_LIST`; no contract change |

**Fix B: a rest at a season level is excused only at the hours of day the clean weeks rested there.**

- Calibration: per season level, the UTC hours of day (0 to 23) of the flagged samples of its runs.
- Detection: the season term clears a window only when the sample's UTC hour is in that list.

| Cost of B | |
|---|---|
| A freeze that starts in the level's usual hours is hidden until it runs into unusual ones | An 8 h hold from 02:00 can lie wholly inside the night hours and stay hidden; a 24 h hold is found with a delay |
| Day length moves the hours | Levels learned in May and June are used in September, when the night is longer. Real rests then reach hours the list does not hold and are flagged: false episodes return for a reason that is no fault |
| The episode is cut at the hour edge | One freeze can become several pieces |

**Recommendation: A.** Its bound is something the site's own clean weeks show, it is the form ADR-101 R7 asks of
every excuse, and B has a known confound (day length). Neither is a promise that the word becomes `met`.

**The fix is designed after a number.** The lost onset is known, and the rerun uses the same 24 onsets, so a `met`
after the fix is weaker evidence than a `met` before it would have been. What keeps this honest: the definition
above is fixed before any run and has no free number; τ, `m_min`, the read, the seed, the week lists and the fault
specs do not move; whatever `HI-10R2` reads is the result.

**No fix is also a possible answer of Eugene** at gate `HI-G3`: merge as measured with the word `not met` on the
record (§6 allows a merge only by his explicit decision), hold, or drop. Then `HI-17` is not dispatched and the
architect plans what follows.

#### 9.6.6 The files shared with the thread "Redefine anomaly types and simplify detection" (ADR-101)

Facts:

- ADR-101 §7 keeps the humidity rest levels "with a changed meaning": an excuse inside the `stuck` owner, which
  "needs a duration cap". §9 item 20 (a cap on **every** excuse, and the new type `pinned_at_limit`) is an open
  decision of Eugene. §9 item 3 keeps humidity `stuck` in shadow whatever this build does.
- No task of that thread is in `.agents/tasks.json` of this checkout (Grep: "ADR-101" occurs only in the texts of
  `CS-1` and `RP-1`). Whether that thread has a task on `stuck_tolerant.py` elsewhere is not known to the architect.
- Main has moved in the same files through another plan (ADR-107 to ADR-109): this checkout's
  `site_detection_runner.py` holds the regime-period code (`:16-21`, `:322`, `:485-490`) and its `stuck_tolerant.py`
  puts `dwell_width` into evidence (`:847`, `:992`, `:1053`); neither holds a line of this build.

What is agreed here, for both threads:

1. **Fix A is R7's cap for the season rest levels only.** It does not cap the limit rest, the pooled dwell values or
   the heating rest, adds no type and no `pinned_at_limit`. Those are item 20 and belong to the other thread.
2. **One place, one name.** The cap lives in the season block of the params as `max_rest_hours`, learned from clean
   weeks, never typed (R7's own words). When the other thread builds the general cap it reuses or replaces this; it
   does not add a second one beside it.
3. **In this plan only `HI-17` edits a file under `src/`**, and only `stuck_tolerant.py`. Before dispatching it the
   orchestrator checks that no task of another thread is `in_progress` on that file.
4. **The join with main comes before the last runs.** The merged code must be the measured code (§9.5.5). After the
   verifier PASS of `HI-17` (and the code review the architect recommends, §9.5.4), and after `CS-10` is on
   `origin/main`, the orchestrator merges `origin/main` into `agent/HI-17` and pushes it (the join of §9.4.5: after
   the PASS, never before). **If git reports a conflict, the orchestrator stops.** Resolving it is implementation in
   files of two owners (ml-engineer: `stuck_tolerant.py`, `site_context.py`, `contracts.py`, `src/config.py`;
   backend-engineer: `site_detection_runner.py`), and no task for it is planned: the architect cannot see whether a
   conflict exists. Eugene then names one owner for the join (as for `RP-7` and `RP-9`), or the architect plans one
   task per owner.
5. After the join, a green CI full suite on `agent/HI-17` is needed before any Mac run (CLAUDE.md rule 4).
6. The last runs then measure the fix **and** main's changes together. To keep them apart when reading, `HI-6R2`
   and `HI-10R2` show the figures of `HI-6R` and `HI-10R` beside their own, and `HI-10R2` says whether its before
   arm (the detector without the build) still has `F_before` 124 and the pooled params digest of `HI-10R`. These
   are for reading. They are not targets.

#### 9.6.7 The checks, in order

| Step | Task | Owner | What | Depends on | Base |
|---|---|---|---|---|---|
| 1 | `HI-15` | qa-engineer | The read-only onset check of §9.6.3 as a tool, with tests on synthetic data | none (`HI-10R` is its base) | `agent/HI-10R` |
| 2 | `HI-16` | qa-engineer's files; **a person on the Mac** | The onset check on the tenant file; two counts-only files | `HI-15` | `agent/HI-15` |
| 3 | `HI-G3` | architect | Gate: the word of the onset check and Eugene's choice (fix A, fix B, or no fix) recorded in §7 | `HI-16` | `agent/HI-16` |
| 4 | `HI-17` | ml-engineer | Fix A in `stuck_tolerant.py`, with tests. Only when the gate says fix A | `HI-G3` | `agent/HI-G3` |
| 5 | `CS-10` | qa-engineer | The control set can store the season map and switch the rule off for one arm, and says whether the rule acted (ADR-102 §11). Can start at once | `CS-7`, `CS-9` | default |
| 6 | the join | orchestrator | §9.6.6 item 4, then CI | `HI-17` PASS, `CS-10` on main | |
| 7 | `CS-11` | qa-engineer's files; **a person on the Mac** | The control set for the rule: two arms on one commit, the rule off and on | `HI-17`, `CS-10` | `agent/HI-17` |
| 8 | `HI-6R2` | qa-engineer's files; **a person on the Mac** | The re-measure of §6 again, on the joined commit | `CS-11` | `agent/CS-11` |
| 9 | `HI-10R2` | qa-engineer's files; **a person on the Mac** | The fault check of §9 again, on the same commit | `HI-6R2` | `agent/HI-6R2` |
| 10 | `HI-G2` | architect | The merge gate, now on `HI-10R2` | `HI-10R2` | `agent/HI-10R2` |

- **On the Mac, one run at a time**, in this order: `HI-16`; later `CS-11`, `HI-6R2`, `HI-10R2`. No full test suite
  beside a run.
- The control set comes before the two reruns because it is the cheap, broad look (23 situations, one upload per
  arm and file). It gates nothing: its score is a measure (ADR-102 D9). The two reruns are the words the merge
  needs.
- **What the control set can say about the rule, and what it cannot** (ADR-102 L8, §5.1, open question 11). Its
  upload calibrates itself on the file that holds the faults, and takes the rest weeks itself. That is nearer to
  production than the harness and is another question than the fault check: G09 can be found there and lost here, or
  the reverse. As the set stands the rule is **inert** in it: no file under `tests/research/control_set/` stores an
  `operational_config` row (Grep for `season_map` and `OperationalConfig` in `run.py`, `run_all.py` and
  `episodes.py`: nothing), and D4 hands rest weeks only with a stored season map. `CS-10` adds the row and a line
  that says whether the rule acted. An inert arm is reported as inert and read as nothing.
- **Nobody changes the rule of §9.3 (d), the read, τ, `m_min`, a fault spec, the seed, a week list, a case of the
  control set or any expected value after a number.** `HI-6R2` and `HI-10R2` pass on a complete report, whatever the
  word.
- `HI-6R` and `HI-10R` stay `done`: they are the measurement of `agent/HI-14`, and `origin/agent/HI-10R` keeps
  their files as the record the reruns compare with.
- If the onset check reads `refuted` or `mixed`, the cause is open again: `HI-G3` records that, `HI-17` is not
  dispatched, and the architect reads the result before anything is changed.

#### 9.6.8 For Eugene to see

1. **The word is `not met` and stays so until `HI-10R2` reads otherwise.** Fix A can leave it `not met` (the 8 h
   variants, §9.6.5).
2. Fix A also changes the read of §6: false episodes that the build cleared can come back. Both words are needed
   for the merge, as before.
3. The fix is made after the number. §9.6.5 says why this is still honest, and what it costs in evidence.
4. Fix A does not act on timer runs when a level's cap is longer than the detection frame (§9.6.5). Humidity `stuck`
   is in shadow, so no alert depends on it today. Say so if this must be solved before the merge: it is a runner
   question (backend-engineer) and is not planned.
5. The join with main can need an owner's decision (§9.6.6 item 4).
6. ADR-101 item 20 (a cap on every excuse) is still yours to decide. Fix A does not decide it.
7. The onset check writes booleans about the tenant's readings at 50 scheduled moments (for example "the value at
   this moment is near a rest level"). No value and no level is written. If that is already too much for the
   repository, `HI-16` must not be run.
