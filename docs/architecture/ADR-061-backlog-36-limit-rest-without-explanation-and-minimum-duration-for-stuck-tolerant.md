# ADR-061: BACKLOG-36 options 3 and 2 for `stuck_tolerant`: a rest at the physical limit needs no explanation, and a minimum duration per channel class

- Status: Proposed (architect, 2026-12-14). Eugene chose options 3 and 2 of BACKLOG-36 on 2026-12-14. How each is
  designed and cut into tasks is the architect's proposal. Every merge waits for Eugene's yes on a decision card.
- Deciders: Eugene (the two options, the open points of §9, every merge, the alerting switch); architect (design, tasks)
- Related: `docs/BACKLOG.md` BACKLOG-36; ADR-047 (REAL-1 rules S1-S7, D5 on what a committed file may hold);
  ADR-048 D5 (rest at saturation), §9 (pooled calibration); ADR-055 §4 (heating rest); ADR-058 (reasons against a
  named baseline); ADR-045 §5 (kill switch `SITE_DETECTOR_ALERTING_FORCE_OFF`)
- Tasks: `SN-1` .. `SN-6` in `.agents/tasks.json`. All new; no existing task is changed. `SN-7` and `SN-8` were
  added on 2026-12-14 for the code review notes (§10).
- **Alerting stays off.** No task changes `SITE_DETECTOR_ALERTING_ENABLED` or the kill switch (§7).
- **Amended 2026-12-14 (§11):** after `SN-6`, Eugene kept D1 and narrowed D2 to `humidity_deficit` alone. §11 wins
  over §4, §5 and §8 where they differ. Tasks `SN-9` and `SN-11`.

**Number.** `docs/architecture/` of this checkout holds ADR-001 to ADR-060 (two files carry 057) and no ADR-061.
The architect has no shell and did not list `origin/main`; the orchestrator checks before committing and renumbers
if 061 is taken.

## 0. What was read, what was not run

Read on 2026-12-14 in the main checkout (`/home/user/ai-agronomist`): `docs/BACKLOG.md`;
`tests/research/results/real_data_recheck_ctx7.md`, `real_data_recheck_heating_rest.md` and its follow-up (the
result of pull request 296); `real_data_recheck_heating_rest.json` (meta, and episode counts by Grep, §1);
`real_data_check.json` (channel inventory); `src/models/site_detection/stuck_tolerant.py:1-973`;
`src/config.py:3000-3190`; `src/api/services/site_detection_runner.py:256-316, 420-523, 657-740`;
`src/models/site_detection/site_context.py:45-59, 93-104, 226-232`; `tests/research/product/run_real_data_recheck.py`,
`real_data_recheck.py:40-546`, `run_recheck_followup.py`, `heating_rest_check.py`, `run_heating_rest_check.py`,
`real_data_check.py:395-512, 673-684`; `tests/models/test_site_detection_stuck_context.py`,
`test_site_detection_stuck_heating.py:305-344`; `tests/api/test_site_detection_agreement.py:84-143, 335-544`;
`tests/api/test_site_detection_runner_context.py:520-603`; ADR-048, ADR-055, ADR-058.

Not run: any command, test or git command. Not read: the tenant file (it exists only on Eugene's Mac), `origin/main`
itself. Every task starts with a STEP 0 that checks its edit points by content.

## 1. Evidence: what the committed result of pull request 296 holds

Source: `tests/research/results/real_data_recheck_heating_rest.json` (code `c0290d9`, run 2026-12-11, code default
document). Counted on 2026-12-14 with the Grep tool over the whole file. The four arms hold equal `stuck_tolerant`
totals and every count was a multiple of four; the figures below are per arm. The verdicts are REAL-1's rules.

| channel | total | true | false | unclear | at the edge of its range | inside its range |
|---|---|---|---|---|---|---|
| `humidity` | 168 | 8 | 150 | 10 | 14 (`at_max`), all false | 154 |
| `measured_hd` | 119 | 0 | 108 | 11 | 11 (`at_min` or `zero`), all false | 108 |
| `measured_pipe_1_temp` | 11 | 7 | 4 | 0 | | |
| `measured_pipe_2_temp` | 32 | 11 | 21 | 0 | | |
| `temperature` | 9 | 9 | 0 | 0 | | |
| all | 339 | 35 | 283 | 21 | | |

"At the edge" is REAL-1's `level_position`: the episode's median lies within the binding's dwell width of the
channel's highest or lowest value in the file (`real_data_check.py:466-476`). The 258 false episodes of the two
moisture channels are false by S2 (78: as flat as the same hours on neighbouring days) or S3 (180: the channel rests
at this level in at least two other episodes).

Episodes by duration (onset to end), per arm:

| channel, verdict | under 4 h | 4 h to under 6 h | 6 h to under 12 h | 12 h and more |
|---|---|---|---|---|
| `humidity` true (8) | 8 | 0 | 0 | 0 |
| `humidity` false (150) | 127 | 12 | 10 | 1 |
| `humidity` unclear (10) | 10 | 0 | 0 | 0 |
| `measured_hd` false (108) | 97 | 4 | 6 | 1 |
| `measured_hd` unclear (11) | 10 | 0 | 1 | 0 |
| `measured_pipe_1_temp` true (7) / false (4) | 0 / 0 | 6 / 3 | 1 / 1 (6 h and more) | |
| `measured_pipe_2_temp` true (11) / false (21) | 7 / 14 | 3 / 3 | 1 / 4 (6 h and more) | |
| `temperature` true (9) | 9 | 0 | 0 | 0 |

The 8 true humidity episodes last 2.0, 2.1, 2.2, 2.25, 2.25, 2.5, 2.7 and 3.9 hours, all `inside`. Humidity is
detected 2.0 h after onset in this file (its calibrated window). Of the false humidity episodes, 109 are under 3 h.
Of the 14 humidity episodes at the edge, 4 are under 4 h; of the 11 of `measured_hd`, 3.

## 2. Three findings that change the goal as worded

1. **Both channels are already in the physical-limit table.** `SITE_SATURATION_REST_LEVELS` (`src/config.py:3149-3152`)
   holds `relative_humidity` (100, in %) and `humidity_deficit` (0). The inventory declares `humidity` and
   `measured_hd` with exactly these quantities, and both bindings carry `params_has_limit_rest: true` in every arm.
   There is no row to add for them. What ADR-048 D5 still demands is an explanation (dark, or a stored humidity band
   that reaches 100).
2. **Most of the noise is not at the edge.** 14 of 168 humidity episodes and 11 of 119 `measured_hd` episodes rest
   at the edge of the range; 154 and 108 rest inside it. A rule about the physical limit can remove at most these
   25 episodes per arm, whatever its form. "150 false of 168" and "108 false of 119" are not at the limit by the
   committed measures. How far from the limit the others rest is not in any committed file (ADR-047 D5 forbids
   levels) and cannot be read without the tenant file.
3. **Duration does not separate true from false in any channel class.** All 8 true humidity episodes are shorter
   than 4 h, and so are 127 of the 150 false ones. All 9 true temperature episodes are shorter than 4 h. On pipe 2,
   7 of 11 true and 14 of 21 false are shorter than 4 h. A minimum duration removes the short episodes, true and
   false alike.

Consequence: option 3 can keep the 8 true humidity episodes but is small; option 2 is large on the moisture channels
but cannot keep them. §5 puts numbers on both.

## 3. D1 (option 3): a rest at the physical limit needs no explanation

For a binding whose inventory quantity is listed in the new constant
`SITE_LIMIT_REST_WITHOUT_EXPLANATION = ("relative_humidity", "humidity_deficit")` and has a level in
`SITE_SATURATION_REST_LEVELS` (unit rule unchanged), a flat window whose median lies within `dwell_width` of that
level is cleared like a dwell value, by day and by night, with or without a light channel or a stored config.

- `params["limit_rest"]` keeps its shape and gains `"always": true`. The `light` and `setpoint` parts are still
  written when they exist (the runner test `tests/api/test_site_detection_runner_context.py:593-594` reads them).
  The block is now also written when neither exists.
- The context signature digests the block, so these bindings recalibrate once on their next qualifying run after
  the deploy (`site_detection_runner.py:433-445`), on the clean weeks selected at that time.
- An empty tuple gives ADR-048 D5 exactly, key for key. That is the rollback, and a test pins it.
- No new row is added to the level table. The site's other scorable channels (air and plant temperature, pipes)
  have no physical stop inside a greenhouse's working range, and no committed episode of theirs is at an edge.

Why this form: the 25 edge episodes that pull request 296 still shows are what the light rule left. CTX-7's
follow-up says the multi-day saturation rests of November and December were "cut to daytime parts". Saturated air
by day in a wet winter house is the air, not the sensor.

| Option | For | Against | Choice |
|---|---|---|---|
| Listed quantities rest at their limit without explanation (chosen) | Reaches every episode a limit rule can reach; a physical constant, no tuned number; reversible by one tuple | A probe stuck at exactly the limit is never flagged by `stuck_tolerant` (§5) | **yes** |
| Keep the explanation, lower the dark share or the light coverage | Keeps some day-time coverage | Two definitions become tuned numbers; the effect is unknown without the tenant file | no |
| A band near the limit (for example the top few percent of the range) | Could reach part of the 262 `inside` episodes | The width is a tuned number that needs levels nobody in this session can read; a band cleared by darkness could also clear true night episodes | no, see §9 Q3 |
| The channel's own highest clean value as the limit (a sensor ceiling below 100) | Fits a probe that never reads 100 | Not a physical limit; a learned level is what dwell values already are | no |

## 4. D2 (option 2): a minimum duration per channel class

> Narrowed on 2026-12-14: the table holds `humidity_deficit` only (§11). The text below is the first decision.

New constant `SITE_STUCK_MIN_DURATION_HOURS = {"relative_humidity": 4.0, "humidity_deficit": 4.0}`, keyed by
inventory quantity. The class is "air moisture". No other class gets a row (§5 says what a row would cost there).

- Calibration is unchanged: the same window, tolerance and dwell values as today. With a site context, a binding
  whose quantity is in the table gets `params["min_duration_hours"]`, and the context signature digests it.
- Detection: a flagged run becomes an episode only once it has lasted at least that long, measured from its onset.
  The onset, the end and the evidence are the run's own, unchanged. `detected` is the first flagged sample at
  which the run has lasted the minimum. A run that ends earlier is never reported; an ongoing run is reported by
  the first run of the detector after it reaches the minimum.
- Every value must be at most the detector's lookback (12 h, the largest window of the grid), so a timer run sees
  enough of an ongoing rest. A test pins this.
- Without a context, or for a quantity outside the table, params and episodes are today's, key for key.
- D2 is keyed by the quantity alone and does not apply D1's unit rule, because a duration does not depend on the
  unit: a `relative_humidity` binding with unit `''` gets the 4 h minimum and no limit rule (the level 100 holds
  only in `%`). `SN-7` pins this with a test (code review note F4, §10).

**This is the first tuned number in this detector.** 4.0 was chosen on 2026-12-14 from the duration table of §1,
which comes from the one tenant file the result is then measured on. It is the next grid value above the 2 h
window humidity calibrates to. The re-measure of §6 is therefore in-sample for this number, and the report says so.

| Option | For | Against | Choice |
|---|---|---|---|
| A filter on the run's duration after an unchanged calibration (chosen) | Monotone: every episode after the change is an episode before it, so the effect can be read off a committed file; tolerance and dwell values do not move | The calibration's budget count on clean weeks was made without the filter (it can only be lower with it) | **yes** |
| A floor on the calibration grid (search only windows of 4 h and more) | One line | The search then picks the largest tolerance that meets the budget at the longer window, which can be wider than today's and add episodes. CTX-5 showed such a side effect (194 more episodes, 145 of them false: ADR-048 §9.1; figure corrected on 2026-12-15, ADR-071 §5) | no |
| 6.0 h for air moisture | Removes 139 of 150 and 101 of 108 false | Loses the same 8 true as 4.0 h and adds two hours of delay for 16 more false episodes | no |
| A row for every class | "Per channel class" read literally | Pipes: 4 h loses 7 of 18 true for 14 of 25 false. Air temperature: 4 h loses 9 of 9 true and removes no false episode | no |
| No row for air moisture | Keeps the 8 true humidity episodes | Option 2 then removes nothing: about 258 false moisture episodes stay | no, see §9 Q1 |

## 5. What each option loses

Figures are per arm, from §1 (pull request 296's result). The "can remove" columns are upper bounds read from the
committed file, **not targets**; `SN-6` measures.

| | Option 3 (D1) | Option 2 (D2), air moisture at 4 h |
|---|---|---|
| False episodes it can remove | at most 25 (14 humidity, 11 `measured_hd`) of 283 | 224 (127 humidity, 97 `measured_hd`) of 283 |
| True episodes it removes on this file | 0: none of the 35 true episodes is at an edge | **8: every true humidity episode** (35 true become 27) |
| Unclear episodes it removes | 0 | 20 of 21 |
| What the product loses | `stuck_tolerant` no longer sees a moisture probe stuck at exactly 100 % or at a deficit of 0, at any hour and for any length. A wet probe that reads 100 % for days is such a fault. The exact-freeze rule `stuck_fault` is the only cover left (it did flag such spans in REAL-1, ADR-048 D5) | On the two moisture channels, a frozen or jittering probe is reported 4 h after onset instead of 2 h, and a freeze shorter than 4 h is never reported by `stuck_tolerant`. Seven of the 8 true humidity episodes last under 3 h |
| What it cannot do | Touch the 262 moisture episodes that rest inside the range | Tell a true short freeze from a short controlled rest |
| Still at risk after it | A greenhouse without a light channel or a stored config changes behaviour too (ADR-048 D5 rejected this for that reason; it is now intended) | The number is tuned on one file (§4) |

After both, read from the committed file: about 27 true, at least 41 false (25 on pipes, about 13 on humidity,
about 3 on `measured_hd`), about 1 unclear. Two things can move these: REAL-1's rules compare an episode with
neighbouring days that hold no other episode, so a verdict can change when neighbours disappear; and the option 3
bound holds only if the edge episodes rest within the dwell width of exactly 100 and 0.

**The goal says "keeping true stuck-sensor episodes (8 true humidity)". Option 3 keeps them. Option 2 with an
air-moisture row does not, at any value of 3 h or more (7 of 8 are under 3 h).** The plan still ships the row,
because it is the only part of either option that reaches the bulk of the noise, and it measures the two steps
apart (§6) so Eugene can merge option 3 alone.

## 6. D3: tests that pin the old behaviour, and D4: the measurement

**Pins found by reading** (Grep over `tests/` for `limit_rest`, `saturation`, `stuck_tolerant`, the two quantities,
`ongoing`):

| Test | Pins | Answer |
|---|---|---|
| `tests/models/test_site_detection_stuck_context.py` (`:189`, `:202`, `:249`, `:261`, `:289`, `:325`, `:348`) | a rest at 100 without explanation is flagged; params without a config equal the no-context ones | ml-engineer's own file (CTX-3, CTX-6). `SN-2` adds one autouse fixture that empties the new tuple, so the file keeps testing the explained path; `SN-4` adds the duration table to the same fixture |
| `tests/models/test_site_detection_stuck_heating.py:313-318` | the signature of a humidity binding | ml-engineer's own file (HR-1). `SN-2` and `SN-4` each update the expected block |
| `tests/api/test_site_detection_runner_context.py:593-595` | `limit_rest.light` and a signature exist | not a pin: D1 keeps the light part |
| `tests/api/test_site_detection_agreement.py:396`, `:476` | an ongoing humidity episode at a timer cut 3 h into an 8 h freeze | a pin of D2. `SN-1` (qa-engineer) moves the cut to 5 h into the freeze, green before and after |
| product harness (`tests/research/product/`), invariance test | holds of 8 h and 24 h | not a pin by reading; `SN-1` repeats the search with commands and records it in `docs/coverage/adr-061-stuck-tolerant-pins.md` |

**The measurement** uses the CTX-5 runner. Two things are added first, by qa-engineer:

- `SN-3`: the recheck records two more facts per binding (`params_has_limit_always`, `params_has_min_duration`)
  and names the new rules in the reason of a lost REAL-1 true episode. Without this the runner would write
  "UNEXPECTED: ... on a binding without heating_rest" on every humidity loss (the mistake of review note N1,
  ADR-058). The committed heating-rest recheck keeps its 13 binding keys and is never regenerated.
- `SN-5`: a pure tool over committed JSON files, `stuck_noise_check`, that reports per channel the true, false and
  unclear counts of REAL-1, CTX-7, pull request 296 and now; how many true episodes of each of those three a
  current episode still overlaps, per channel; each one not covered, with its duration and whether it is shorter
  than its class minimum; and each binding's state with its alert-mode episode count.

**`SN-6` is run by a person on the Mac**, because the tenant file exists only there. Two runs of the unchanged
runner, each about 6.5 minutes on the machine of 2026-12-11 (for orientation):

- run A at `agent/SN-3` (option 3 alone);
- run B at `agent/SN-5` (options 3 and 2).

Both with the code default document and `--baseline` = pull request 296's recheck. The exact commands are in the
task. The figures it must report, for arm `full` and for any arm that differs:

1. `stuck_tolerant` true / false / unclear / total, next to REAL-1 (41 / 364 / 13 / 418), CTX-7 (33 / 357 / 21 / 411)
   and pull request 296 (35 / 283 / 21 / 339), all measured 2026-12-11;
2. false episodes per channel, next to CTX-7 (humidity 150, `measured_hd` 108, pipe 1 32, pipe 2 67, temperature 0)
   and pull request 296 (150, 108, 4, 21, 0);
3. true kept: of REAL-1's 41 true episodes, of CTX-7's 33 and of pull request 296's 35, how many a current episode
   overlaps (CTX-7 covered 41 of REAL-1's, pull request 296 covered 32), in total and per channel, with the 8 true
   humidity episodes of pull request 296 named one by one when not covered;
4. each stuck binding's state and reason, and the number of alert-mode `stuck_tolerant` episodes;
5. that `pair_air_canopy` is unchanged against pull request 296.

No acceptance criterion holds a count. The result is whatever the runs give.

## 7. D5: alerting stays off

- No task edits `SITE_DETECTOR_ALERTING_ENABLED` (`src/config.py:3046-3051`) or the kill switch.
- With fewer episodes on clean weeks, the kind's out-of-fold budget (`site_detection_runner.py:496-512`) may be met.
  In the recheck the kill switch must be unset (the runner stops otherwise), so bindings may then read `alerting`
  and episodes `alert`. That is the lifecycle working, and `SN-6` reports it (figure 4).
- In production nothing alerts while `SITE_DETECTOR_ALERTING_FORCE_OFF` is set on the api and the worker service.
  **Before this is deployed, check that the variable is still set on both.** Turning alerting on is Eugene's
  decision on a gate card and is not part of this plan.

## 8. Tasks, order, pull request

| Task | Owner | Base | What |
|---|---|---|---|
| `SN-1` | qa-engineer | `origin/main` | move one timer cut of the agreement test; the pin search report |
| `SN-2` | ml-engineer | `agent/SN-1` | D1: the tuple, `limit_rest.always`, tests |
| `SN-3` | qa-engineer | `agent/SN-2` | recheck facts and reasons for the two new rules |
| `SN-4` | ml-engineer | `agent/SN-3` | D2: the table, `min_duration_hours`, tests |
| `SN-5` | qa-engineer | `agent/SN-4` | the `stuck_noise_check` tool |
| `SN-6` | qa-engineer's files, **run by a person on the Mac** | `agent/SN-5` | runs A and B, the summaries, ten result files |

One stack, one pull request (`agent/SN-6` into `main`) after the code review, a green CI full suite and Eugene's
yes. If Eugene takes option 3 alone, the pull request is cut at `agent/SN-3` plus run A's files; the architect
re-plans that in one step.

No `src/api/` edit point was found: the runner already passes the context, stores params and recalibrates on a
changed signature. No backend task is planned. Single replica (`CLAUDE.md`): nothing here caches between calls.
`docs/BACKLOG.md` (backend-engineer's) is updated after Eugene has read the result; that task is not planned here.

## 9. Questions for Eugene

1. **The air-moisture row of option 2 loses all 8 true humidity episodes** (§5). Keep it, or ship option 3 alone
   and leave the moisture noise to another BACKLOG-36 option? Run A and run B give both pictures.
2. **Option 3 removes `stuck_tolerant`'s cover of a moisture probe stuck at exactly 100 % or 0**, also by day (§5).
   Accept, relying on `stuck_fault`?
3. **Where do the 262 `inside` moisture episodes rest?** If they sit just below saturation, a band rule could be a
   later step. That needs a report on the tenant file that prints distances from the limit in units of the dwell
   width, never a level. Say so and the architect plans it as its own Mac-run task.
4. **4.0 h is tuned on this file** (§4). Accept as a first value?
5. Both measurements use the code default document, as CTX-7 and pull request 296 did, not gh_A's saved config.

## 10. Follow-ups from the code review of 2026-12-14 (`SN-7`, `SN-8`)

Source: `docs/review/claude-project-thread-xdhvp4.md` (PASS WITH NOTES). Eugene wants every note applied in the
same pull request. Read for this section on 2026-12-14 in the main checkout: the review;
`src/models/site_detection/stuck_tolerant.py:261-392, 560-660, 746-806, 905-1090`; `src/config.py:3145-3181`;
`src/models/site_detection/site_context.py:226-232`; `tests/models/test_site_detection_stuck_min_duration.py`
(whole file); `tests/models/test_site_detection_stuck_heating.py:1-60, 290-340`;
`tests/research/product/test_stuck_noise_check.py:1-70, 155-190, 255-300`. Not run: any command or test.

| Note | Answer | Where |
|---|---|---|
| F1 stray tool markup | The two lines `</content>` and `</invoke>` at the end of this file are removed. The same two lines at the end of `ADR-055-…md` (`:320-321`) were still present and are removed too. No other file under `docs/architecture/` holds such a line (Grep, 2026-12-14) | architect, this commit |
| F4 D2 and the unit | One sentence in §4 records the decision; a test pins it; the docstring of `_min_duration_spec` says it | architect; `SN-7` |
| F5 two copies of the decision block | D6 below | `SN-7` |
| F6 tuned value typed in the heating test | The expected signature is built from the two config constants | `SN-7` |
| F7 no positive control | One assertion on the same `early` frame with the empty-table params | `SN-7` |
| F8 in-place write to a config dict | `monkeypatch.setitem` | `SN-8` |
| F2, F3, F9 | Merge gates and scope, not edits: `SN-6`'s two runs and Eugene's answers to §9 Q1, Q2, Q4 (F2); the kill switch check of §7 on the deploy card (F3); whether ADR-062 lands apart (F9). They stay with the orchestrator and Eugene; no task is planned for them | none |

**D6: `_core` returns its decision vector; `_flagged` is deleted.** `_core` builds `dec` (`:377-389`) and returns
`(s, rolled, out)`; `_flagged` (`:772-806`) rebuilds the same vector for the D2 filter. `SN-7` makes `_core` return
`dec` as a fourth element, `_detect_one` reads `dec == _FLAG`, and `_flagged` goes. The return type is written
out (the review's type-hint remark).

| Option | For | Against | Choice |
|---|---|---|---|
| `_core` returns `dec` as a fourth element (chosen) | One copy of the decision block, so a rule added later cannot reach the runs and miss the filter; one decision pass per detect call | The two calibration callers unpack one more value they ignore | **yes** |
| Keep `_flagged`, add a test that compares it with `_core` | No change to `_core` | The copy stays; the test must be kept in step with every new rule | no |
| A shared helper that both call | No signature change | Still two decision passes per call | no |

`_core` has three callers, all in `stuck_tolerant.py` (`:990`, `:996`, `:1035`), and no test or research module
names `_core` or `_flagged` (Grep over `*.py`, 2026-12-14). The filter itself, the onset, the end and the evidence
are not touched. The cover for "no behaviour change" is the existing tests of the detector, which `SN-7` may not
edit beyond the three named changes.

**Order.** `SN-7` (ml-engineer) starts at `agent/SN-5`, `SN-8` (qa-engineer) at `agent/SN-7`. They are two
tasks because the edit points have two owners (`src/models/` with its own tests; `tests/research/`). `SN-6` also
starts at `agent/SN-5` and writes only result files, so the two lines do not touch the same file; the
orchestrator joins them for the one pull request of §8.

**A limit to state on the decision card.** `SN-6`'s run B is made on the code of `agent/SN-5`, before D6. The
merged detector then differs from the measured one by that refactor. Nothing measures the equality on the tenant
file; it rests on the detector's tests. If Eugene wants run B on the merged code instead, `SN-6` must be re-based
on `agent/SN-8` first, and the architect re-plans its commit check in one step.

**Not planned.** The review suggests a check that fails on a line `</content>` or `</invoke>` under `docs/`
(second occurrence, the ratchet bar of `.agents/lessons.md`). That is a hook or CI script of devops-lead and a
lessons line of the orchestrator; the goal did not ask for it. Say so and it becomes one small task.

## 11. Amendment 2026-12-14: SN-6 result and D2 narrowed to humidity_deficit

Eugene decided on 2026-12-14, after `SN-6` was measured: **D1 stays as it is. D2 keeps its 4 h minimum for
`humidity_deficit` and loses its row for `relative_humidity`.** This answers §9 Q1 (the air-moisture row is not
kept for humidity), Q2 (D1 accepted) and Q4 (4.0 h accepted as a first value, for the deficit only).

### 11.1 What SN-6 measured

Source: `tests/research/results/real_data_recheck_limit_rest.json` (run A, D1 alone) and
`real_data_recheck_min_duration.json` (run B, D1 and the two-row D2) on `origin/agent/SN-6`. **The architect did not
read these files**: they are not in the checkout this section was written in (branch `claude/project-thread-xdhvp4`),
and the architect has no shell. Every figure below is as given in the goal of 2026-12-14. `SN-11`'s verifier reads
the committed files.

| `stuck_tolerant` | true | false | unclear |
|---|---|---|---|
| pull request 296 (§1) | 35 | 283 | 21 |
| run A: D1 alone | 35 | 258 | 22 |
| run B: D1 and D2 with both rows | 30 | 34 | 5 |

- Run B keeps **0 of the 8** true humidity episodes. They last 2.0 to 3.92 h.
- No lower minimum fits humidity: 2.5 h would lose 5 of the 8 true episodes, 3 h would lose 7 of 8.
- In run A `humidity` has 136 false episodes.
- In run A `measured_hd` has 0 true and 97 false episodes. A 4 h minimum there leaves 3 false and loses no true
  one.

Run A's fall from 283 to 258 false is the 25 edge episodes §5 gave as D1's upper bound, with no true episode lost.

### 11.2 The decision

`SITE_STUCK_MIN_DURATION_HOURS = {"humidity_deficit": 4.0}`. The mechanism of §4 is unchanged: a filter on the
run's duration after an unchanged calibration, keyed by the inventory quantity alone, written to
`params["min_duration_hours"]` and digested by the context signature. Only the table changes, so no line of
`src/models/site_detection/stuck_tolerant.py` changes.

| Option | For | Against | Choice |
|---|---|---|---|
| Row for `humidity_deficit` only (chosen) | Removes 94 of the 97 false `measured_hd` episodes of run A; keeps all 8 true humidity episodes; one table row removed | The 136 false humidity episodes stay | **yes** |
| Both rows (§4 as first written) | 34 false left in total | Loses every true humidity episode; 30 true left of 35 | no |
| A shorter humidity minimum (2.5 h or 3 h) | Removes part of the humidity noise | Loses 5 or 7 of the 8 true episodes; a second number tuned on the same file | no |
| No row at all (D1 alone) | Nothing tuned | 97 false `measured_hd` episodes stay for no true one kept | no |

What the narrowed rule still loses: on a `humidity_deficit` channel a freeze shorter than 4 h is never reported by
`stuck_tolerant`, and a longer one is reported 4 h after onset. "Loses no true one" rests on a file in which this
channel has no true episode of any length, so it says nothing about how long a real deficit fault lasts.

What changes for a deployed site: a `relative_humidity` binding's context signature loses its `min_duration` part,
so the binding recalibrates once on its next qualifying run (`site_detection_runner.py:433-445`), as in §3.

### 11.3 Open work and limits

- **The 136 false humidity episodes remain open work.** Neither D1 nor a minimum duration reaches them (§2 finding
  2, §11.1). They belong to another BACKLOG-36 option; §9 Q3 (where the `inside` episodes rest) is still
  unanswered. No task is planned here.
- **The estimate is in-sample.** 4.0 h and the choice of which quantity gets a row were both made on the one
  tenant file that `SN-11` then measures. `SN-11` cannot confirm the choice; it can only show whether the code does
  what the arithmetic says.
- Read from run A as arithmetic, **not a target**: 35 true, about 164 false (136 humidity, 3 `measured_hd`, 25 on
  the pipes). Verdicts can move when neighbouring episodes disappear (§5).
- **Alerting stays off** (§7). Nothing here changes it.

### 11.4 Tasks

| Task | Owner | Base | What |
|---|---|---|---|
| `SN-9` | ml-engineer | `claude/project-thread-xdhvp4` | remove the `relative_humidity` row; move the D2 tests to the deficit channel; pin that humidity has no minimum |
| `SN-11` | qa-engineer's files, **run by a person on the Mac** | `agent/SN-9` | one run of the unchanged runner on `agent/SN-9`'s code; six result files named `*_deficit_min_duration` |

**`SN-10` is not used.** The goal allowed one task when the qa-engineer part is empty. The only pin of the humidity
row under `tests/research/product/` is in one test of `test_stuck_noise_check.py` (`:172`, `:177`): it asserts that
the real table holds `relative_humidity`, so it fails in the commit that removes the row. A separate task after
`SN-9` would leave `agent/SN-9` red; one before it would reverse the order Eugene gave. `SN-9` therefore lists
that file in its `files_scope` as the test of its own change (`CLAUDE.md`, "File ownership"), and nothing is left
for a second task.

Pins found by reading on 2026-12-14 (Grep for the table's name and the two quantities over `tests/`):

| File | Finding | Answer |
|---|---|---|
| `tests/models/test_site_detection_stuck_min_duration.py` | eight of eleven tests exercise the minimum on the humidity channel; `:194` pins both rows | `SN-9` moves them to the deficit channel and adds the humidity pin |
| `tests/research/product/test_stuck_noise_check.py:172-178` | asserts the real table holds `relative_humidity` | `SN-9` |
| `tests/models/test_site_detection_stuck_heating.py:318-319` | builds the expected signature from the table | not a pin: it follows the table (`SN-7`, F6) |
| `tests/models/test_site_detection_stuck_context.py:47`, `test_site_detection_stuck_limit_rest.py:213`, `:231` | empty the table | not a pin |
| `test_stuck_noise_check.py:30`, `:181`, `:283` | the test's own tables | not a pin |

Left as they are, stale in wording only: the comment at `tests/api/test_site_detection_agreement.py:396` ("an
air-moisture episode is reported after 4 h"; the 5 h cut is green with or without a humidity minimum, which is
what `SN-1` built it for) and change (B) in `docs/coverage/adr-061-stuck-tolerant-pins.md`. Both are
qa-engineer's; the goal said "nothing else". Run B's five files stay committed as the record of the rejected
variant.

**Order and pull request.** `SN-9`, then `SN-11` on `agent/SN-9`. `SN-11` measures the merged detector code (it
includes `SN-7`'s refactor), which closes the limit stated at the end of §10. One pull request for the whole line
after `SN-11`'s verifier PASS, the code review, a green CI full suite and Eugene's yes; this replaces the cut of
§8.
