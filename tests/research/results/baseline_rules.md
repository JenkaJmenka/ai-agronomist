# Baseline: today's rules on the injection harness (ADR-029 §3.3, RR-2)

- Commit of the run: `432ee570577152d32b23354efd1f7b5181860b46` (2026-12-09T14:24:06+00:00); tracked changes at run: False
- Run started: 2026-12-09T14:24:08+00:00; duration 894.3 s; runs: 23 (one clean, one per variant, sequential)
- Detector: `rules_upload` = `run_cold_run_upload`, `CSVAdapter`, `BATCH_PROFILE`, constant-score LSTM stand-in (score only since ADR-014 B9); seed 0
- Corpus: tenant year, 105121 rows, sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`. Read in place, never copied.
- Weeks: test 25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42; calibration 0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24. Two events per week (day 3, day 5): 24 test and 26 calibration events per variant.
- Production-path check: upload of the tenant file in place gives 413 rule alerts, the harness's clean run 413; identical: **True**.

A recall near its clean coincidence is not a detection (ADR-016 A.1). Decisions read the test weeks; calibration weeks are shown beside them.

## Recall and clean coincidence per family

### spike

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| default | test | 24 | 24 (100 %, 86–100 %) | 0 (0 %, 0–14 %) | 24 / 0 | 0 | 0 |
| default | calibration | 26 | 26 (100 %, 87–100 %) | 0 (0 %, 0–13 %) | 26 / 0 | 0 | 0 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- default: noise 50, spike_mad 47; clipped 0; outside frame 0

### temperature_stuck

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| default | test | 24 | 22 (92 %, 74–98 %) | 0 (0 %, 0–14 %) | 22 / 0 | 0 | 0 |
| default | calibration | 26 | 22 (85 %, 66–94 %) | 0 (0 %, 0–13 %) | 22 / 0 | 0 | 0 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- default: stuck_fault 44; clipped 0; outside frame 0

### noise

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| default | test | 24 | 24 (100 %, 86–100 %) | 0 (0 %, 0–14 %) | 24 / 0 | 0 | 22.5 |
| default | calibration | 26 | 26 (100 %, 87–100 %) | 0 (0 %, 0–13 %) | 26 / 0 | 0 | 17.5 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- default: noise 50, spike_mad 23; clipped 0; outside frame 0

### level_shift

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| default | test | 24 | 24 (100 %, 86–100 %) | 0 (0 %, 0–14 %) | 24 / 0 | 0 | 5 |
| default | calibration | 26 | 26 (100 %, 87–100 %) | 0 (0 %, 0–13 %) | 26 / 0 | 0 | 5 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- default: noise 50, spike_mad 1; clipped 0; outside frame 0

### rh_offset

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| default | test | 24 | 1 (4 %, 1–20 %) | 0 (0 %, 0–14 %) | 1 / 0 | 0 | 70 |
| default | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 0 / 0 | 0 | — |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- default: noise 1; clipped 0; outside frame 0

### decouple_temp_up

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| delta_2 | test | 24 | 2 (8 %, 2–26 %) | 0 (0 %, 0–14 %) | 2 / 0 | 3 | 192.5 |
| delta_2 | calibration | 26 | 5 (19 %, 9–38 %) | 0 (0 %, 0–13 %) | 5 / 0 | 0 | 245 |
| delta_3 | test | 24 | 16 (67 %, 47–82 %) | 0 (0 %, 0–14 %) | 16 / 0 | 3 | 245 |
| delta_3 | calibration | 26 | 24 (92 %, 76–98 %) | 0 (0 %, 0–13 %) | 24 / 0 | 0 | 245 |
| delta_4 | test | 24 | 18 (75 %, 55–88 %) | 0 (0 %, 0–14 %) | 18 / 0 | 7 | 240 |
| delta_4 | calibration | 26 | 24 (92 %, 76–98 %) | 0 (0 %, 0–13 %) | 24 / 0 | 1 | 240 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- delta_2: noise 6, spike_mad 1; clipped 167; outside frame 0
- delta_3: noise 40, spike_mad 1; clipped 292; outside frame 0
- delta_4: noise 42; clipped 515; outside frame 0

### decouple_light_down

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| f_0.5 | test | 24 | 0 (0 %, 0–14 %) | 0 (0 %, 0–14 %) | 1 / 0 | 1 | — |
| f_0.5 | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 0 / 0 | 3 | — |
| f_0.25 | test | 24 | 0 (0 %, 0–14 %) | 0 (0 %, 0–14 %) | 5 / 0 | 4 | — |
| f_0.25 | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 2 / 0 | 8 | — |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- f_0.5: none; clipped 264; outside frame 0
- f_0.25: none; clipped 596; outside frame 0

### humidity_stuck

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| 8h_sigma_0 | test | 24 | 17 (71 %, 51–85 %) | 0 (0 %, 0–14 %) | 17 / 0 | 0 | 0 |
| 8h_sigma_0 | calibration | 26 | 19 (73 %, 54–86 %) | 0 (0 %, 0–13 %) | 19 / 0 | 0 | 0 |
| 8h_sigma_0.1 | test | 24 | 2 (8 %, 2–26 %) | 0 (0 %, 0–14 %) | 2 / 0 | 0 | 487.5 |
| 8h_sigma_0.1 | calibration | 26 | 3 (12 %, 4–29 %) | 0 (0 %, 0–13 %) | 3 / 0 | 0 | 485 |
| 8h_sigma_0.3 | test | 24 | 2 (8 %, 2–26 %) | 0 (0 %, 0–14 %) | 2 / 0 | 0 | 487.5 |
| 8h_sigma_0.3 | calibration | 26 | 3 (12 %, 4–29 %) | 0 (0 %, 0–13 %) | 3 / 0 | 0 | 485 |
| 8h_sigma_0.5 | test | 24 | 2 (8 %, 2–26 %) | 0 (0 %, 0–14 %) | 2 / 0 | 0 | 487.5 |
| 8h_sigma_0.5 | calibration | 26 | 3 (12 %, 4–29 %) | 0 (0 %, 0–13 %) | 3 / 0 | 0 | 485 |
| 24h_sigma_0 | test | 24 | 17 (71 %, 51–85 %) | 0 (0 %, 0–14 %) | 18 / 2 | 0 | 0 |
| 24h_sigma_0 | calibration | 26 | 19 (73 %, 54–86 %) | 0 (0 %, 0–13 %) | 19 / 1 | 0 | 0 |
| 24h_sigma_0.1 | test | 24 | 21 (88 %, 69–96 %) | 0 (0 %, 0–14 %) | 21 / 2 | 0 | 1450 |
| 24h_sigma_0.1 | calibration | 26 | 25 (96 %, 81–99 %) | 0 (0 %, 0–13 %) | 25 / 1 | 0 | 1450 |
| 24h_sigma_0.3 | test | 24 | 19 (79 %, 60–91 %) | 0 (0 %, 0–14 %) | 19 / 2 | 0 | 1450 |
| 24h_sigma_0.3 | calibration | 26 | 23 (88 %, 71–96 %) | 0 (0 %, 0–13 %) | 23 / 1 | 0 | 1450 |
| 24h_sigma_0.5 | test | 24 | 16 (67 %, 47–82 %) | 0 (0 %, 0–14 %) | 16 / 2 | 0 | 1450 |
| 24h_sigma_0.5 | calibration | 26 | 19 (73 %, 54–86 %) | 0 (0 %, 0–13 %) | 19 / 1 | 0 | 1450 |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- 8h_sigma_0: stuck_fault 36; clipped 0; outside frame 0
- 8h_sigma_0.1: noise 4, statistical 1; clipped 0; outside frame 0
- 8h_sigma_0.3: noise 4, statistical 1; clipped 0; outside frame 0
- 8h_sigma_0.5: noise 4, statistical 1; clipped 0; outside frame 0
- 24h_sigma_0: stuck_fault 36; clipped 0; outside frame 0
- 24h_sigma_0.1: noise 4, statistical 46; clipped 0; outside frame 0
- 24h_sigma_0.3: noise 4, statistical 42; clipped 0; outside frame 0
- 24h_sigma_0.5: noise 4, statistical 35; clipped 0; outside frame 0

### humidity_offset

| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) | any-channel hits / clean | weakened | median delay (min) |
|---|---|---|---|---|---|---|---|
| +10_12h | test | 24 | 1 (4 %, 1–20 %) | 0 (0 %, 0–14 %) | 1 / 0 | 0 | 75 |
| +10_12h | calibration | 26 | 1 (4 %, 1–19 %) | 0 (0 %, 0–13 %) | 1 / 0 | 0 | 10 |
| +10_72h | test | 24 | 5 (21 %, 9–40 %) | 1 (4 %, 1–20 %) | 8 / 6 | 0 | 2075 |
| +10_72h | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 5 / 5 | 0 | — |
| -10_12h | test | 24 | 1 (4 %, 1–20 %) | 0 (0 %, 0–14 %) | 1 / 0 | 0 | 70 |
| -10_12h | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 0 / 0 | 0 | — |
| -10_72h | test | 24 | 2 (8 %, 2–26 %) | 1 (4 %, 1–20 %) | 7 / 6 | 0 | 1157.5 |
| -10_72h | calibration | 26 | 0 (0 %, 0–13 %) | 0 (0 %, 0–13 %) | 5 / 5 | 0 | — |

Hits by rule detector (all 50 events; an event hit by two detectors counts for both), clipped samples, events outside the frame:

- +10_12h: noise 1, statistical 1; clipped 189; outside frame 0
- +10_72h: noise 2, stuck_fault 3; clipped 1221; outside frame 0
- -10_12h: noise 1; clipped 0; outside frame 0
- -10_72h: noise 2; clipped 0; outside frame 0

## Alert budget (clean run, episodes per clean week by episode start)

| split | detector | weeks | median | p90 | max | sum |
|---|---|---|---|---|---|---|
| test | **total** | 12 | 0.5 | 1.9 | 3 | 9 |
| test | noise | 12 | 0 | 0.9 | 1 | 2 |
| test | spike_mad | 12 | 0 | 0 | 0 | 0 |
| test | statistical | 12 | 0 | 1 | 3 | 7 |
| test | stuck_fault | 12 | 0 | 0 | 0 | 0 |
| calibration | **total** | 13 | 0 | 1 | 2 | 7 |
| calibration | noise | 13 | 0 | 0 | 0 | 0 |
| calibration | spike_mad | 13 | 0 | 1 | 1 | 4 |
| calibration | statistical | 13 | 0 | 1 | 1 | 3 |
| calibration | stuck_fault | 13 | 0 | 0 | 0 | 0 |
| all | **total** | 25 | 0 | 1.6 | 3 | 16 |
| all | noise | 25 | 0 | 0 | 1 | 2 |
| all | spike_mad | 25 | 0 | 1 | 1 | 4 |
| all | statistical | 25 | 0 | 1 | 3 | 10 |
| all | stuck_fault | 25 | 0 | 0 | 0 | 0 |

Episodes per clean week (total): wk 0: 0, wk 1: 1, wk 4: 0, wk 5: 1, wk 6: 0, wk 8: 0, wk 13: 1, wk 16: 0, wk 18: 1, wk 20: 1, wk 21: 2, wk 23: 0, wk 24: 0, wk 25: 1, wk 26: 0, wk 27: 1, wk 28: 2, wk 29: 0, wk 30: 0, wk 33: 0, wk 34: 0, wk 35: 0, wk 37: 1, wk 41: 1, wk 42: 3

Clean-run rule alerts: 413 — noise:humidity 22, noise:temperature 55, spike_mad:temperature 9, statistical:humidity 8, statistical:measured_hd 131, statistical:measured_pipe_1_temp 55, statistical:measured_pipe_2_temp 91, statistical:measured_plant_temp 16, statistical:temperature 8, stuck_fault:humidity 18

## Comparison with ADR-016 A.3 row C3 (`74db3cb`, 2026-12-07)

Same family definitions (A.1), day-3 events only (one per clean week, 25 events, onset hours 02/06/10/14/18/22 in turn), channel hits in [onset, end + 60 min]. C3 figures are copied from the ADR, not adjusted.

| family | C3 hits / 25 (clean) | measured hits / events (clean) | difference | missed day-3 onsets |
|---|---|---|---|---|
| spike | 25 (1) | 25 / 25 (0) | hits +0, clean -1 | none |
| temperature_stuck | 21 (1) | 21 / 25 (0) | hits +0, clean -1 | 2026-01-03T02:00, 2026-02-07T14:00, 2026-02-28T22:00, 2026-08-22T06:00 |
| noise | 25 (1) | 25 / 25 (0) | hits +0, clean -1 | none |
| level_shift | 25 (2) | 25 / 25 (0) | hits +0, clean -2 | none |
| rh_offset | 1 (0) | 1 / 25 (0) | hits +0, clean +0 | 24 of 25 (listed in the JSON) |

**Budget.** A.3 row C3: clean 25 weeks median / p90 / max (sum) 0 / 1.6 / 4 (18); test12 0.5 / 1.9 / 4. Measured now in A.3's unit (the response's `episodes` by `start_ts`): 0 / 1.6 / 4 (18); test12 0.5 / 1.9 / 4 (10). In the harness unit (alerts on one detector and channel less than 60 min apart): 0 / 1.6 / 3 (16); test12 0.5 / 1.9 / 3 (9).

**Diagnostic: the reading of "day 3".** RR-1 puts day *d* at week start + (*d* − 1) days, so day 3 is +2 days. The A.1 harness is gone; a 0-based reading would put day 3 at +3 days. Same day-3 events moved to each day offset; clean coincidence from the clean run, and one fault run per family at +3 days. Diagnostic only: the tables above keep RR-1's schedule.

| family | clean coincidence at day offset 0 · 1 · 2 · 3 · 4 · 5 · 6 | hits / events (clean) at +3 days | C3 |
|---|---|---|---|
| spike | 1 · 0 · 0 · 1 · 0 · 0 · 0 | 25 / 25 (1) | 25 (1) |
| temperature_stuck | 1 · 0 · 0 · 1 · 0 · 0 · 0 | 21 / 25 (1) | 21 (1) |
| noise | 1 · 0 · 0 · 1 · 0 · 0 · 0 | 25 / 25 (1) | 25 (1) |
| level_shift | 1 · 0 · 0 · 2 · 0 · 0 · 0 | 25 / 25 (2) | 25 (2) |
| rh_offset | 1 · 1 · 0 · 0 · 0 · 1 · 0 | 1 / 25 (0) | 1 (0) |

**spike.** 
Hits equal (25 of 25). Clean coincidence 0 against 1. Likely cause: the day the events fall on, not the rules. RR-1 puts day 3 at week start + 2 days; A.1 evidently used + 3 days (a 0-based day 3): with the same events moved to + 3 days, today's rules give exactly C3 in all five families (diagnostic table above). At + 2 days no clean alert on the channel lies within 6 h of any day-3 window. C3's clean hit is the clean `spike_mad:temperature` alert of week 20 at day offset 3, 14:40 UTC, inside that week's 14:00 window. No sign of a code change since `74db3cb` in this family.

**temperature_stuck.** 
Hits equal (21 of 25; the stuck gate misses 4 events at both day readings). Clean coincidence 0 against 1. Likely cause: the day the events fall on, not the rules. RR-1 puts day 3 at week start + 2 days; A.1 evidently used + 3 days (a 0-based day 3): with the same events moved to + 3 days, today's rules give exactly C3 in all five families (diagnostic table above). At + 2 days no clean alert on the channel lies within 6 h of any day-3 window. C3's clean hit is the same week-20 `spike_mad:temperature` alert, inside the 8 h window from 14:00.

**noise.** 
Hits equal (25 of 25). Clean coincidence 0 against 1. Likely cause: the day the events fall on, not the rules. RR-1 puts day 3 at week start + 2 days; A.1 evidently used + 3 days (a 0-based day 3): with the same events moved to + 3 days, today's rules give exactly C3 in all five families (diagnostic table above). At + 2 days no clean alert on the channel lies within 6 h of any day-3 window. C3's clean hit is the week-20 `spike_mad:temperature` alert, inside the 4 h window from 14:00.

**level_shift.** 
Hits equal (25 of 25, all through the noise rule). Clean coincidence 0 against 2. Likely cause: the day the events fall on, not the rules. RR-1 puts day 3 at week start + 2 days; A.1 evidently used + 3 days (a 0-based day 3): with the same events moved to + 3 days, today's rules give exactly C3 in all five families (diagnostic table above). At + 2 days no clean alert on the channel lies within 6 h of any day-3 window. C3's two clean hits are the week-20 `spike_mad:temperature` alert (14:40, window from 14:00) and the week-13 `spike_mad:temperature` alert at day offset 3, 11:10 UTC, inside that week's 12 h window from 02:00.

**rh_offset.** 
No difference: 1 of 25 hit and 0 clean, as in C3, and the same at + 3 days. The upload rules still do not detect a −10 %RH offset for 12 h. The single hit is a `noise:humidity` alert.

## Week quality (`_week_quality`, `_week_is_clean`)

| week | split | clean | rows | irregular_steps | nan_cells | humidity_saturated_rows | temperature_oob_rows | humidity_oob_rows | light_oob_rows | temperature_longest_flat_run | humidity_longest_flat_run |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | calibration | **no** | 2017 | 1 | 0 | 0 | 0 | 0 | 0 | 10 | 21 |
| 1 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 16 |
| 4 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 12 | 31 |
| 5 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 10 | 17 |
| 6 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 16 |
| 8 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 26 |
| 13 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 12 | 20 |
| 16 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 14 |
| 18 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 14 |
| 20 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 18 |
| 21 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 12 |
| 23 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 12 |
| 24 | calibration | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 15 |
| 25 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 9 | 21 |
| 26 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 5 | 14 |
| 27 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 11 | 13 |
| 28 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 7 | 19 |
| 29 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 9 | 24 |
| 30 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 13 | 16 |
| 33 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 9 | 12 |
| 34 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 14 |
| 35 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 10 | 19 |
| 37 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 11 | 17 |
| 41 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 19 | 26 |
| 42 | test | yes | 2016 | 0 | 0 | 0 | 0 | 0 | 0 | 17 | 25 |

Weeks failing `_week_is_clean`: 1 of 25. The list of 25 weeks is kept as ADR-016 A.1 defines it.
- week 0 (calibration): fails on rows = 2017 (expected 2016), irregular_steps = 1
