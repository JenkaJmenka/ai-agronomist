# ADR-048: The site detectors `stuck_tolerant` and `pair_air_canopy` use the greenhouse's own operational config and light channel

- Status: proposed (2026-12-11)
- Goal owner: Eugene (approved 2026-12-11: three changes, tasks for ml-engineer plus tests, one acceptance task on
  the real file; alerting stays his decision at the kill switch; the merge needs his approval)
- Touches: ADR-030 §4 (detector protocol), §5 (clean weeks, lifecycle), §6 (`stuck_tolerant`), §7 (pair checks),
  §9 (shadow to alerts); ADR-047 (the real-file check `REAL-1`, whose result is the baseline here); ADR-038 of
  `origin/main` (`light` is `exogenous_weather` / `global_radiation`); ADR-045 §5 (kill switch)
- Tasks: `SC-1` .. `SC-5` in `.agents/tasks.json`

## 0. What was read, and where

The architect has no shell. Nothing was run and the tenant file was not opened.

- The main checkout (`claude/project-thread-jzpdws`) has no site-detector code. All code was read on 2026-12-11 in
  `.claude/worktrees/REAL-1` (branch `agent/REAL-1` at `7d50cc9`, created from `origin/main` at `dc17af5`).
  `origin/main` is now `81b2b93` (`.git/refs/remotes/origin/main`); the commits between the two were **not read**.
  Every task has a STEP 0 that stops when the content it expects is not there.
- The baseline figures are from the committed `tests/research/results/real_data_check.json` of `agent/REAL-1`
  (run of commit `7925d76`, 2026-12-11). Counts marked "counted here" were counted by the architect from that file.
- **ADR numbers collide.** This checkout holds ADR-035..039 and 041..047 of the orchestration branch;
  `origin/main` holds different documents under 035..040. The goal's "ADR-036..038" are the ones of `origin/main`
  (re-queue of explanations on upload, and "`light` is a measured weather channel"); they were read in the REAL-1
  worktree. 048 is free in both trees.

## 1. What the baseline shows (REAL-1, tenant_1, one upload, empty site)

| Detector | Mode | true | false | unclear | total |
|---|---|---|---|---|---|
| `stuck_tolerant` | shadow | 41 | 364 | 13 | 418 |
| `pair_air_canopy` | alert | 41 | 19 | 58 | 118 |

All bindings were calibrated on the same 8 clean weeks, 2026-08-10 to 2026-11-09; the file covers 2026-01-01 to
2026-12-31. `REAL-1` is `in_review`: these numbers have no verifier PASS yet.

Counted here from the JSON:

1. **`pair_air_canopy` by onset month:** 65 episodes before the calibration span (Jan 5, Feb 21, Mar 12, Apr 12,
   May 7, Jun 6, Jul 2), 4 inside it, 49 after it (from 2026-11-12). With the code default season map
   (`src/config.py:2236-2252`: winter = Oct..Apr) **100 of 118 onsets lie in a winter month**, and the calibration
   span holds at most five winter weeks. The January to April episodes are short (1 to 3 h) and cluster at about
   17 UTC and 22 to 02 UTC; the November and December ones start at about 16 UTC and last the night.
2. **`stuck_tolerant` at the edge of the range:** REAL-1's measure `level_position` (median of the span within
   `dwell_width` of the channel's file minimum or maximum, `real_data_check.py:464-474`) is `at_max` for 16 and
   `at_min` for 16 episodes, `inside` for the other 386. All 32 edge episodes have the verdict `false` (rule S3);
   none is `true`.
3. 75 `stuck_tolerant` episodes have their onset inside a calibration week.

Two consequences for the plan, stated before any change is built:

- The goal says the `stuck_tolerant` noise is "mostly humidity and measured_hd at the 100%/0 limit". By REAL-1's
  own measure that is **32 of 364** false episodes (they are the long ones, so they carry most of the hours, not
  most of the count). The other false episodes are short rests at a level that repeats (rule S3, 307 episodes)
  inside the range. Change (3) can therefore remove at most the edge group. If the short rests fall, it will be
  through change (2) applied to `stuck_tolerant` (dwell values learned per season). The measure may undercount
  (a probe that rests just below the file maximum reads `inside`); `SC-5` reports a second word per episode
  against the physical limit itself, so the question is answered by measurement.
- Change (3) cannot lower the `true` count of the baseline: no `true` episode is at the edge.

## 2. What the code does today (the contract that is kept)

- A detector kind is pure: `plan(bindings)`, `calibrate(bound, clean_frames_by_week)`, `detect(bound, frame,
  params)` (`contracts.py:86-109`). It imports nothing from `src/api` or `src/db` and does not know the tenant.
  A test pins the `calibrate` signature (`tests/models/test_site_detection_stuck_tolerant.py:367-373`).
- Only the runner knows the greenhouse (`src/api/services/site_detection_runner.py`, backend-engineer). It gives a
  detector a frame cut to `bound.channels` (`:241-243`), calibrates on the newest clean weeks (`:321-328`),
  recalibrates only when four more clean weeks exist (`:331`), and writes every episode of a binding with one
  mode (`:574`).
- `pair_air_canopy` already keeps **24 normal gaps, one per UTC hour**, each with its own scale
  (`residual_rule.py:62-89`, stored at `pair_checks.py:230`).
- `stuck_tolerant` already excuses a rest at a level the clean weeks rest at in two or more weeks
  (`stuck_tolerant.py:326-356`); ADR-030 §6 names "RH at saturation" as the intended case. It did not help here
  because the clean weeks are August to early November.
- The operational config is one JSON document per greenhouse (`src/db/models.py:598-630`). `day_window` hours are
  compared with the **UTC** hour (`band_breach_detector.py:48-56`, `:123`). Setpoints are keyed by the names
  `temperature`, `humidity`, `vpd`, `co2` (`src/config.py:2201-2229`), not by site channel key.
  `OperationalConfigStore.get` fills every missing part from code defaults (`operational_config_store.py:81-92`),
  so "the merged config" exists for every site; only the stored row says a greenhouse has its own.

## 3. Decisions

### D1. The context reaches a detector through a bound copy, and is frozen into `params`

- New pure module `src/models/site_detection/site_context.py`: `SiteContext(day_window, season_map, setpoints)`
  built from the **stored** config document (`from_config`; `None` when there is no row; a malformed part is
  dropped), and the shared helpers (season of a month and of a week, day or night of an hour, the light channel by
  role and quantity, the dark level of a light channel).
- A detector kind that can use it has `with_context(context) -> detector`: a new instance of the same kind. The
  runner calls it once per run. `plan`, `calibrate` and `detect` keep their signatures. A kind without the hook
  (`pair_psychrometric`, `pair_redundant`, every test fake) is called exactly as today.
- `Bound` gets `context_channels` (channels the detector reads but does not score: the light) and `meta` (plain
  pairs, e.g. the scored channel's quantity and unit). `Episode` gets `alert_eligible` (default `True`). All
  three default to today's value, so every existing construction compares equal.
- `calibrate` writes what it used under `params["site_context"]` (`inputs`: the config parts, the light channel
  key, the feature switches; plus what it learned). **`detect` reads only `params` and the frame.** Stored params
  without the key behave as today, so no migration is needed and production rows keep working.
- The detector reports `context_snapshot(bound)`; the runner recalibrates when it differs from the stored
  `inputs` (and at least four clean weeks exist). A config edit therefore takes effect at the next run, and a
  scale learned under one season map is never read under another.

| Option | For | Against | Choice |
|---|---|---|---|
| Bound copy + snapshot in params (chosen) | Signatures and the pinned test stay; `detect` stays a function of `(frame, params)`; old params keep working | A recalibration rule more in the runner | **yes** |
| A `context` argument on `calibrate` and `detect` | Explicit | Breaks the protocol, the pinned signature test and every fake; `detect` could read a config newer than its params | no |
| The detector reads the config store itself | No runner change | `src/models/site_detection` would import the database and need the tenant: against ADR-030 §4 | no |
| Read the merged config (defaults filled in) | Every site gets seasons at once | "No config" must mean today's behaviour (goal); a default season map is not the greenhouse's own | no |

**Owner.** The goal names ml-engineer. The runner is backend-engineer's (`src/api/`). The edit point has an owner,
so this is not a stop: one backend task (`SC-4`) is added. Without it no config can reach a detector.

### D2. Seasons (change 2), for both detectors

With a stored `season_map` and the switch `seasons` on:

- A clean week belongs to the season of its Thursday 12:00 UTC (the month holding most of its days). A sample or
  an episode onset belongs to the season of its UTC month.
- The runner asks for the clean weeks of the last `SITE_DETECTOR_SEASONAL_LOOKBACK_WEEKS` (52: one cycle of any
  season map) and the detector keeps the newest `SITE_DETECTOR_TARGET_CLEAN_WEEKS` (8) **per season**.
- A season with at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` (4) of them is calibrated on its own weeks with the
  detector's existing procedure, unchanged. The top-level params stay the calibration on all kept weeks, as today.
- `detect` runs once per calibrated season with that season's params and keeps the episodes whose onset lies in
  that season. In a season that is not calibrated it runs with the top-level params and marks every episode
  `alert_eligible=False`. The runner writes such an episode with `mode='shadow'` whatever the binding's state, and
  does not count it against the alert budget.

"A season with no clean week" in the goal is read as **fewer than four clean weeks**: four is the floor the code
already has for any calibration (ADR-016 §4.2), and one or two weeks cannot give an out-of-fold scale.

| Option | For | Against | Choice |
|---|---|---|---|
| Own params per season, onset decides (chosen) | Reuses each detector's calibration unchanged; a season is a second, smaller site | An episode that crosses a season boundary may be reported twice, on two days a year | **yes** |
| One model with season as an input | Smooth boundary | A new estimator for both detectors; nothing to compare it with | no |
| Recalibrate on the newest weeks more often | No config needed | Learns the season only after weeks of alerts, and those alert weeks are then not clean | no |
| Write nothing in an uncalibrated season | Quietest | Loses the shadow record Eugene needs to judge the season later | no |

### D3. Day and night for `pair_air_canopy` (change 1)

**The goal's wording and the code differ, and this is the place where the architect did not follow the wording
literally.** The detector already keeps a normal gap per UTC hour. A `day_window` is two fixed hours, so "day" and
"night" taken from it are a function of the hour: a day gap and a night gap from `day_window` contain nothing the
24 hourly gaps do not. Replacing the 24 by 2 would drop the daily shape of the gap and widen the day band.

What the baseline points to instead (§1): the gap at one clock hour differs between a lit and a dark sky (the
17 UTC cluster from January to April, calibrated on weeks when 17 UTC was daylight), and the night gap differs
between seasons. The second is D2. For the first:

- With the switch `pair_day_night` on, each sample has a **period**: `lit` or `dark` from the site's light channel
  when it has one (role `exogenous_weather`, quantity `global_radiation`, usable status; dark = at or below the
  channel's clean floor plus its noise floor, learned from the clean weeks, no number in W/m² or lux because the
  unit is unknown, ADR-038 §2); else `day` or `night` from the stored `day_window`; else none.
- The normal gap and its scale are learned per `(period, hour)`. A bucket with fewer than
  `RESIDUAL_RULE_MIN_WINDOW_FILL` of the mean hourly bucket's samples uses the hour's bucket of today. A sample
  with no light reading falls back to `day_window`, then to the hour.
- Episode evidence carries the period source and the share of the span that was night or dark.

Honest consequence: at a site with a `day_window` and **no light channel**, the buckets are the hourly ones and
the episodes are the same as without it; only the evidence gains the night share. A test pins this. Eugene may
prefer the literal two-bucket version; the trade-off is below and the switch makes the measured effect visible.

| Option | For | Against | Choice |
|---|---|---|---|
| Period from light, else `day_window`, inside the hourly buckets (chosen) | Separates what the hour cannot: sunrise and sunset move; never coarser than today | With `day_window` alone it changes no episode | **yes** |
| Two buckets, day and night, from `day_window` (literal) | Simple to explain | Coarser than today; loses the daily shape; likely fewer true detections by day | no |
| A scale per period, a centre per hour | More stable night scale | Makes the transition hours tighter, where the false alarms already are | no |

### D4. A rest at the physical limit (change 3), `stuck_tolerant`

With the switch `limit_rest` on:

- `SITE_DETECTOR_PHYSICAL_LIMITS` in `src/config.py`, by inventory quantity: `relative_humidity` has a maximum of
  100 when the unit is `%`; `humidity_deficit` has a minimum of 0. These are bounds of the quantity's definition,
  not tuned thresholds. It is still a number typed per quantity, which ADR-030 §6 avoided: a stated exception.
- A flat window is **at the limit** when its median is within the calibrated `tolerance` of the limit.
- It is **explained** when either
  (a) light: the light channel had a dark sample in the last `STUCK_TOLERANT_LIMIT_REST_GRACE_HOURS` (the smallest
  `min_hours` of the grid): it is night, or was until a short time ago; or
  (b) setpoints: the stored band for the mapped setpoint key (`humidity` for both quantities) reaches saturation
  (`hi >= 100`) for the sample's period under `day_window` (the night band falls back to the day band, as
  `band_breach_detector.py:59-79`).
- An explained sample is **undecided**: it neither starts, extends nor breaks a run, like a missing sample
  (`stuck_tolerant.py:209-217`). A night at 100 % gives no episode. A rest that continues through daylight past
  the grace is flagged as today and stays **one** episode across the nights in between.
- The same decision is used in calibration, so the budget counts what `detect` would flag.

| Option | For | Against | Choice |
|---|---|---|---|
| Undecided while explained (chosen) | Removes the nightly saturation; keeps the multi-day rest as the one episode it is today (REAL-1's engineer read those as possibly real) | A probe that fails at night at exactly the limit is seen only after sunrise plus the grace | **yes** |
| Cleared while explained | Simplest | A seven-day rest becomes seven daytime episodes: more rows than today | no |
| Excuse every rest that began in the dark | Quietest | A probe stuck at 100 % since one night is never flagged | no |
| Learn the limit from the data | No typed number | Clean weeks that never saturate teach nothing; a learned maximum may be a stuck value | no |

With the code's crop profiles (`hi` 75 to 90) condition (b) never holds; it holds only where the operator's own
band reaches saturation. Reach of this change at tenant_1: §1.

### D5. Fallback (vendor and greenhouse agnostic)

| Site has | Behaviour |
|---|---|
| no stored config row and no light channel | **today's**: same params, same episodes, same evidence, no recalibration |
| a detector called without `with_context` (tests, harness) | today's |
| a light channel, no config | D3 from light, D4 (a); no seasons |
| a config, no light | D2; D4 (b); D3 changes evidence only |
| all three switches `False` | today's (`SC-5` must reproduce REAL-1's 536 episodes this way) |

No channel is chosen by its key: the light by role and quantity, the limit by quantity and unit.
`SITE_CONTEXT_FEATURES` (`pair_day_night`, `seasons`, `limit_rest`) lives in `src/config.py` with no env
override, like the alerting switch. It exists so that each change can be measured alone (`SC-5`) and turned off
in code without a revert.

### D6. The acceptance run (`SC-5`, qa-engineer)

The owner of `tests/` measures; the engineer who changed the detectors does not. REAL-1's modules are imported,
not edited; its two result files stay as the baseline.

- Same production path as ADR-047 D1 (one upload into an empty scratch database), plus one step: the config row
  is stored **before** the upload. The config comes from a JSON file Eugene provides
  (`SITE_CONTEXT_CHECK_CONFIG`, outside the repository). Without it the code default document is stored and the
  report says so in its first line: the result is then not "with the greenhouse's own config".
- Six runs: all switches off (must equal the committed REAL-1 episodes one by one, else the task stops); each
  switch alone; all on; all on with no config row (light only).
- Episodes are matched to the baseline by detector, binding and overlapping span. The report gives, per detector
  and run: true / false / unclear by mode (REAL-1's rules, unchanged); of the baseline's true, false and unclear
  episodes how many are kept and how many are gone; new episodes by verdict; mode changes.
- **Every baseline `true` episode that is gone in the all-on run is listed**, with the switches that remove it
  and the recorded facts (season, weeks the season was calibrated on, period, limit word). A list that is not
  complete is a FAIL. Whether a reason is good enough is Eugene's reading.
- A verdict can change although the episode did not: REAL-1's reference windows skip other episodes of the
  binding, and there will be fewer. The report therefore shows both the new tally and the baseline verdicts of
  kept and gone episodes.
- No target count is in any criterion.

### D7. Order, base and merge

- **First: `REAL-1` gets its verifier PASS.** Its counts are the "before". `SC-1` has `depends_on: ["REAL-1"]`.
- `REAL-1` need not be merged into `main` first: the tasks are a stack, `SC-1` on `agent/REAL-1`, each next task
  on the branch before it (`base_ref`), with real `depends_on` (dispatch accepts a dependency that is an ancestor
  of the base ref). No task branch is merged into its base before its verifier PASS (lessons, PR #213).
- One PR from `agent/SC-5` into `main` (it carries REAL-1's six files if they are not merged yet): code review, CI
  full suite green, **then Eugene's approval**. Nothing in between is merged into `main`, so production never
  runs half of the change.
- No task touches `SITE_DETECTOR_ALERTING_ENABLED` or the kill switch.

## 4. Risks

| # | Risk | Answer |
|---|---|---|
| 1 | **The deploy re-decides alerting.** At a site with a config row or a light channel the snapshot differs from the stored params, so both kinds recalibrate at the next upload or timer run and the state is decided again from the new budget. A binding that is `shadow: over budget` today can come back as `alerting` | By design of ADR-030 §5 (new params, new decision). Eugene decides at the kill switch (`SITE_DETECTOR_ALERTING_FORCE_OFF`) whether the two kinds may alert before he has read `SC-5` |
| 2 | Change (3) removes few episodes (§1) | Measured alone in `SC-5`; the report says how many false episodes sit at the physical limit |
| 3 | A season has under four clean weeks at tenant_1 (alert episodes block weeks, `site_detection_data.py:226-245`) | Then it stays shadow: the stated outcome. `SC-5` reports the weeks per season |
| 4 | Calibration time grows (up to 8 weeks per season instead of 8, and one calibration per season) | `SC-5` reports the run time of every run next to REAL-1's 111 s. If the upload path becomes too slow, the lookback or the per-season target is the knob. The timer path would otherwise scan a year of weeks on every run: `SC-4` skips the scan while the stored snapshot is unchanged and the run's end is less than four weeks after `calibrated_to` (no four new weeks can exist) |
| 5 | tenant_1's stored config is not known to any agent (no production access, ADR-045 F11) | Eugene exports it for `SC-5`; otherwise the run uses the code default and says so |
| 6 | `day_window` is read as UTC hours, as everywhere in the code; an operator who typed local hours is off by the offset | Existing convention, not changed here; the light channel takes precedence where it exists |
| 7 | The base of the stack (`dc17af5`) is older than `origin/main` (`81b2b93`) | STEP 0 in each task; the PR into `main` shows any conflict; CI on the PR is the gate |
| 8 | New keys in `params` and `evidence` reach the detectors API and the F1 evidence pack; a changed pack re-queues `unknown` explanations on the next upload (ADR-037 of `origin/main`) | Only for sites where the context applies. Values are JSON, lists stay within `SITE_DETECTOR_EVIDENCE_MAX_LIST` |

## 5. Open points for Eugene

1. **D3**: the hourly gaps already separate day from night; the chosen design adds lit / dark from the light
   channel and leaves a `day_window`-only site unchanged. Say so if the literal two-bucket version is wanted.
2. **D4 reach**: 32 of 364 false `stuck_tolerant` episodes are at the edge by REAL-1's measure.
3. **Config for the acceptance run** (risk 5): a JSON export of gh_A's operational config.
4. **Kill switch at deploy** (risk 1).
5. **"No clean week" is read as "fewer than four"** (D2).
6. Found while reading, not changed: with exactly four clean weeks every out-of-fold calibration has three weeks
   and returns `usable: False` (`stuck_tolerant.py:390-391`, `pair_checks.py:206-207`), so the out-of-fold counts
   are all zero and the budget is met without a test (`site_detection_runner.py:233-237`). The same holds per
   season. A separate decision.
7. The ADR numbers 035..040 mean different documents in this checkout and on `origin/main` (§0).
8. The architect ran nothing, did not open the tenant file, and did not read `origin/main` past `dc17af5`.
