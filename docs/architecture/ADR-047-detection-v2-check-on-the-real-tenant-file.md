# ADR-047: Detection V2 checked on the real tenant_1 file, episode by episode (task `REAL-1`)

- Status: proposed (2026-12-10)
- Goal owner: Eugene (real data, not synthetic; one small offline task for ml-engineer; no change to `src/`)
- Touches: ADR-030 §5 to §7, §9 (site detectors, the product path, alerting), ADR-029 §3.3 (today's rules through
  the upload path), ADR-045 §8 risk 2 (alert noise of `stuck_tolerant`)
- Task: `REAL-1` in `.agents/tasks.json`

## 0. What was read, and where

The architect has no shell. The main checkout is on `claude/project-thread-jzpdws`, which has no site-detector
code. `origin/main` is `dc17af5` (`.git/refs/remotes/origin/main`). The worktree `.claude/worktrees/UI-DET-1` is on
branch `agent/UI-DET-1`, whose ref is also `dc17af5`, so its `src/` and `tests/` are the tree of `origin/main`.
Every line number below was read there on 2026-12-10. Nothing was run. The tenant file was not opened.

## 1. Why the existing evidence does not answer the question

`tests/research/results/product_stuck.md` and `product_pairs.md` (tasks `PR-12`, `PR-13`) measure recall on
**injected** faults. Their path also differs from production in one step: after the upload,
`SiteRunDetector.prepare` calls `calibrate_site_detectors` with 13 fixed calibration weeks
(`tests/research/product/site_run_detector.py:359-366`) and every later run uses `calibrate=False` (`:536-545`).
Production never does that. Production calibrates inside the upload trigger on the weeks `select_clean_weeks`
finds (`src/api/services/cold_run_upload.py:424-435`, `site_detection_runner.py:320-328`), decides shadow or
alerting from the site's own out-of-fold budget (`:382-398`), and detects over the whole upload span.

Both reports were also made before gate `PR-G3`: `product_pairs.md:14` shows `pair_air_canopy` in
`shadow: alerting not enabled`. On `origin/main` the switch is on for `stuck_tolerant` and `pair_air_canopy`
(`src/config.py:3011-3016`).

So nobody has yet looked at what the two detectors say about the real file when it is uploaded as an operator
uploads it, and whether each thing they say is true.

## 2. Decisions

### D1. One persisted upload of the real file, nothing after it

The run is: an empty scratch SQLite database outside the repository, a byte copy of the tenant file in the same
scratch directory, one call of `run_cold_run_upload(..., persist_db=<scratch session>)` with
`SITE_INVENTORY_ENABLED=true` and `SITE_DETECTORS_ENABLED=true`, then **read the tables**. No call of
`SiteRunDetector.prepare`, `calibrate_site_detectors` or `run_site_detectors` by the task's own code, and no
`clean_weeks` argument anywhere. The upload trigger does the inventory refresh, the calibration and the detection,
as in production (`cold_run_upload.py:399-435`).

| Option | For | Against | Choice |
|---|---|---|---|
| One upload, read the tables (chosen) | The same calls production makes for this file on an empty site: the lesson "reproduce the production path before trusting a harness number" | The calibration weeks are whatever the selector picks, and the detectors then run over those same weeks too. That is what production does; each episode says whether its onset lies in a calibration week | **yes** |
| Reuse `SiteRunDetector.prepare` + `alerts` | Code exists | Calibrates on 13 fixed weeks, not as production (§1). It answers the harness question again | no |
| Call `detect` of the two classes directly on a pandas frame | Smallest code | Skips the inventory, the binding, the calibration, the budget decision and the mode: ADR-030 §13 rejected it for the same reason | no |
| Read the production database (gh_A) | The real rows | No access from an agent (ADR-045 F11), and not offline | no |

Limits of this path, stated in the report and not worked around:

1. The LSTM is the constant-score stand-in of `tests/api/test_fixture_a_stuck_contract.py:69-77`, as in `RR-2`,
   `PR-12` and `PR-13`. The LSTM gives a score only and cannot change a rule alert (ADR-014 B9;
   `tests/research/baseline/rules_upload.py:12-14`). LSTM-only rows are therefore not part of "old detectors".
2. The site is empty before the upload and gets exactly one upload. Production gh_A may hold other uploads, timer
   runs (`main.py`, ADR-045 §1) and a state that already moved between shadow and alerting. The result is "what
   the code of `origin/main` does with this file", not a read of production. Eugene can compare the episode times
   with the list he sees in production; that is why times are in the report (D5).
3. SQLite, not PostgreSQL; the API sync path, not the worker (`upload_consumer.py`). Both call the same
   `run_site_detectors`.
4. `SITE_DETECTOR_ALERTING_FORCE_OFF` must be unset: the run stops if it is set, and writes the effective
   `SITE_DETECTOR_ALERTING_ENABLED` values into the report.

### D2. Which episodes, and from where

Every row of the scratch `site_detector_episodes` with `detector_id` in (`stuck_tolerant`, `pair_air_canopy`),
whatever its `mode` (`src/db/models.py:1567-1601`). The mode (`alert` or `shadow`) is a column of the report: an
`alert` row is what an operator sees in the anomaly list, a `shadow` row is what the detector would say. The
`site_detectors` row of every binding of the two kinds is reported too (state, reason, clean weeks used, the
calibrated span, and the settings `SiteRunDetector._REPORTABLE_PARAMS` allows).

A detector with no episode, or a binding that is `inactive`, `calibrating`, `suspended` or `usable: False`, is a
result. It is reported with its reason and not worked around.

### D3. "Old detectors" for the same spans

All from the same upload, no second run:

| Source | Read from | Detectors |
|---|---|---|
| Rule alerts | `response.high_anomalies`, label through `rules_upload.rule_label` (`tests/research/baseline/rules_upload.py:51-65`) | exact `stuck_fault`, `out_of_bounds` (band breach), `spike_mad`, `statistical`, `noise`, and whatever other rule label the response carries |
| Persisted episodes | scratch `anomaly_episodes` rows whose `detector` is not a site-detector id | stuck-fault episodes, upload episodes |
| Drift watch | scratch `drift_watch_episodes` (`src/db/models.py:1234-1274`) | drift, with `suppressed_by` |

For one new episode with span `S = [onset_ts, end_ts]` (an ongoing episode ends at the channel's last finite
sample) and channels `C`:

- **in span**: old alerts on a channel of `C` with a time inside `S` (for a row with a span: overlapping `S`);
- **near**: the same within 6 h before the onset or after the end and not in span. 6 h is the delay of the exact
  stuck gate (`rules_upload.py:17-18`);
- **any channel in span**: the count of old alerts in `S` on channels outside `C`;
- **missed** = nothing in span on a channel of `C`.

The channel names of the two worlds may differ (`high_anomalies[].column` against `site_channels.channel_key`).
The task builds the mapping from what it finds, reports it, and reports every old-alert column it could not map.
It does not guess a mapping.

### D4. The check of each episode against the readings, with rules fixed before the run

The readings are taken from the scratch `raw_readings` through `load_channel_frame`
(`src/api/services/site_detection_data.py:100`), the function the detectors themselves read with, so the check
sees what the detector saw.

Common definitions. `S` is the span, `D` its length. A **reference window** is `S` moved by `±j·m` days, `j = 1..7`,
`m = max(1, ceil(D / 24 h))`: the same clock hours on other days, never overlapping `S`. It is valid when it lies
inside the file, has at least half of the samples the calibrated cadence expects, and overlaps no episode of the
same detector on the same binding. `coverage` = finite samples in `S` / expected samples.

**`stuck_tolerant`** (one channel; spread = the detector's own statistic, the 5th to 95th percentile range,
`stuck_tolerant.py:121-125`):

| Measure | Definition |
|---|---|
| `spread`, `range`, `std`, `distinct_values`, `coverage` | over the finite samples in `S` |
| `ref_spread`, `ref_windows` | median spread of the valid reference windows, and how many (null below 3) |
| `flat_ratio` | `spread / ref_spread` |
| `before_spread`, `after_spread` | the windows of length `D` directly before and after `S` |
| `exit_jump_ratio` | distance of the first finite sample after `S` from the median of `S`, over the calibrated `noise_floor`; null when ongoing |
| `level_position` | `at_min`, `at_max`, `zero` or `inside`: the median of `S` against the channel's smallest and largest value in the file and against 0, within the calibrated `dwell_width` |
| `same_level_episodes` | other `stuck_tolerant` episodes of this channel whose median lies within `dwell_width` of this one |
| `other_channels_flat` / `other_channels` | of the other channels `stuck_tolerant` runs on at this site: how many have a spread in `S` at or below their own calibrated tolerance |
| `onset_in_calibration_week` | whether the onset lies inside `[calibrated_from, calibrated_to)` of the binding |

Verdict, first rule that applies:

| # | Condition | Verdict | Reason text |
|---|---|---|---|
| S1 | `coverage < 0.5` | unclear | too few samples in the span |
| S2 | `flat_ratio >= 0.5` | false | the same hours on other days are as flat: a normal quiet period |
| S3 | `same_level_episodes >= 2` | false | the channel rests at this level repeatedly: a setpoint or a controlled rest, not a frozen sensor |
| S4 | `level_position` is not `inside` | unclear | at the edge of the channel's range: a floor, a saturation or an off state cannot be told from a fault by the readings alone |
| S5 | `flat_ratio` is null | unclear | no comparable days |
| S6 | `flat_ratio <= 0.25` | true | flat against the same hours on other days; add "whole site flat (data fault upstream of the sensor)" when `other_channels >= 2` and all of them are flat |
| S7 | otherwise | unclear | flatter than usual, but not clearly |

**`pair_air_canopy`** (air `a`, canopy `p`; gap `r = p - a`, the detector's residual, `pair_checks.py:343-348`):

| Measure | Definition |
|---|---|
| `gap_median`, `gap_abs_max`, `duration_hours`, `coverage` | over the samples of `S` where both channels are finite; coverage of each channel alone as well |
| `ref_gap_median`, `ref_gap_sd`, `ref_windows` | median, and 1.4826 × MAD, of the median gap of each valid reference window (null below 5 windows) |
| `excess` | `gap_median - ref_gap_median`, in the channel unit |
| `excess_in_ref_sd` | `excess / ref_gap_sd` (null when `ref_gap_sd` is 0 or null) |
| `air_shift`, `canopy_shift` | median of each channel in `S` minus the median of its reference-window medians: which probe left its usual value |
| `air_flat`, `canopy_flat`, `air_at_edge`, `canopy_at_edge` | `distinct_values <= 2` in `S`; median of `S` at the channel's file minimum or maximum (within its `noise_floor` when `stuck_tolerant` calibrated it, else exact) |
| `overlaps_stuck_tolerant` | a `stuck_tolerant` episode of either channel overlaps `S` |
| from the episode's `evidence` | `share_beyond_k`, `k`, `window_minutes` (`pair_checks.py:275-287`) |

Verdict, first rule that applies:

| # | Condition | Verdict | Reason text |
|---|---|---|---|
| P1 | paired `coverage < 0.5` | unclear | too few paired samples (which channel is missing is named) |
| P2 | `excess_in_ref_sd` is null | unclear | no comparable days |
| P3 | `abs(excess_in_ref_sd) <= 2` | false | the gap is within its day-to-day variation at these hours |
| P4 | `abs(excess_in_ref_sd) >= 3` | true | the gap is real; the reason names the size, which probe moved, and "probe flat" / "probe at the edge of its range" / "overlaps a stuck episode" when set |
| P5 | otherwise | unclear | larger than usual, but not clearly |

About these numbers (0.5, 0.25, 2, 3, the 7 reference days, the 6 h): they are **definitions written here before
any run**, not values measured or tuned on the file. They are deliberately plain. `unclear` is the default when a
rule does not decide. The worker does not change a rule or a threshold after seeing a result
(`.agents/rules/common.md` 3). If, reading an episode, the worker thinks the rule's verdict is wrong, it says so in
a free-text `note` on that episode; the verdict and the counts stay the rule's. Every measure is in the report, so
Eugene can judge again with other limits without a new run.

| Option | For | Against | Choice |
|---|---|---|---|
| Fixed rules + all measures + a free note (chosen) | A verifier can re-run and get the same table; nothing can be tuned toward a wished result; the note keeps the engineer's reading | Plain limits will put some episodes in the wrong bucket; the measures show it | **yes** |
| The worker judges each episode by eye | Closest to what a person would do | Not reproducible, not verifiable, and the count of "true" would depend on the reader | no |
| Thresholds calibrated on the clean weeks | Less arbitrary | A second detector, tuned on the same file it judges: circular, and no longer small | no |

What `true` means, so the table is not over-read: **the readings support what the detector says** (the channel is
flat against comparable hours; the gap is outside its usual variation). It does not say why. A real freeze, a
logger outage and a probe in direct sun can all be `true`. `false` means the readings show the normal state.

### D5. What the committed files may hold

`tests/research/results/real_data_check.json` and `.md`, force-added (`.gitignore:16` has `results/`).

Allowed: episode times and durations (precedent: "event times" in `RR-4`), channel keys, states, settings, counts,
shares, ratios, spreads and differences in the channel unit (`spread`, `range`, `std`, `gap_median`, `excess`,
shifts). **Not allowed**: a level of a channel (so `evidence.frozen_level`, a median, a minimum or a maximum of a
channel are never written; `level_position` is a word), a row of the file, a series or a list of readings.

Earlier reports of this folder held "counts, rates, week numbers, settings" only. This one is wider on purpose:
Eugene asked for the numbers per episode. The line is drawn at levels and rows; a gap between two probes is a
difference, not a level. If Eugene wants the levels in the report too, or wants less, that is one sentence to
change (§5, point 2).

The tenant file is never copied into the repository or a worktree. The copy for the upload lives in the scratch
directory in the system temp directory and is deleted with it.

### D6. The table for Eugene

`real_data_check.md`, in this order: (1) one table of counts: detector × mode × true / false / unclear / total;
(2) one line per binding: state, reason, clean weeks used; (3) one line per episode: detector, channel(s), onset,
duration, mode, verdict, the two or three deciding numbers, what the old detectors flagged in span or "missed",
and the note if any; (4) the limits of D1 in four lines. No prose beyond that.

If the two detectors together write more than 100 episodes, the Markdown shows the 100 longest and a count table
per channel × verdict, and says so; the JSON always holds all of them. (The harness saw a median of 16
`stuck_tolerant` episodes per clean week without the site budget guard, ADR-045 F9, so a long list is possible.)

### D7. Owner and scope

Eugene's goal names ml-engineer and `tests/research/product/`. The `CLAUDE.md` table gives `tests/` to
qa-engineer, and the "ml-engineer (research)" row lists `relation/`, `foundation/` and `lstm/` only; the existing
files of `tests/research/product/` were written by qa-engineer (`PR-12`, `PR-13`). This is an edit point **with**
an owner, assigned differently by the goal for one task. The architect follows the goal and keeps the overlap as
small as it can be: `files_scope` is six exact paths, all new files, and no prefix. The worker may import the
existing harness modules and may not edit them. The PreToolUse hook enforces the task's `files_scope`
(`.claude/hooks/pre_tool_use.py:116-121`), so the dispatch works as planned.

What is left for the orchestrator before dispatch: add `tests/research/product/` (these files) to the
"ml-engineer (research)" row of `CLAUDE.md`, or tell Eugene the row and the goal disagree. The architect does not
write `CLAUDE.md`.

## 3. The task

One task, `REAL-1`, ml-engineer, `claude-opus-5-5`, base `origin/main`, no dependency. New files only:

- `tests/research/product/real_data_check.py` — reading the tables, the measures, the two rule functions (pure);
- `tests/research/product/run_real_data_check.py` — the upload, the report, the Markdown, the CLI;
- `tests/research/product/test_real_data_check.py` — tests on synthetic data, no tenant file;
- `tests/research/product/test_real_data_check_report.py` — tests on the committed JSON;
- `tests/research/results/real_data_check.json`, `tests/research/results/real_data_check.md`.

The tests run in the CI full suite like the rest of `tests/research/`; they need no tenant file. The run itself
needs `PASS1_TENANT_CSV=/home/user/tenant/tenant_1.csv` on the machine, which CI does not have: the verifier
re-runs it locally and compares.

## 4. Risks

| # | Risk | Answer |
|---|---|---|
| 1 | A detector has no usable binding on the real file under production calibration (too few clean weeks, budget not met), so there is nothing to classify | Reported as the result, with the state and reason. It would itself answer "what does V2 do on this site" |
| 2 | Hundreds of `stuck_tolerant` episodes | D6: JSON complete, Markdown capped and summarised |
| 3 | The plain limits of D4 misjudge a class of episodes | All measures are in the JSON; the worker's note marks it; a second pass with other limits needs no new run |
| 4 | Channel names of the old alerts do not map to site channel keys | D3: mapping reported, unmapped columns listed, nothing guessed |
| 5 | The run differs from production gh_A (D1 limits 2 and 3) | Stated in the report; times are there for Eugene's comparison |
| 6 | The tenant file ends up in a commit | Scope is six exact paths; acceptance checks the diff for any `.csv` and for level values |

## 5. Open points

1. **Ownership row** (D7): the orchestrator adds the row or raises it with Eugene before dispatch.
2. **How much of the data the report may show** (D5): spreads and gaps yes, levels no. Eugene's call if he wants it
   otherwise.
3. **After the result**: this task changes no detector and no switch. If the table shows mostly `false` for a
   kind, the next step is Eugene's (the kill switch of ADR-045 §5, or a detector task for ml-engineer); the
   architect plans it then.
4. The architect ran nothing and did not open the tenant file (§0).
