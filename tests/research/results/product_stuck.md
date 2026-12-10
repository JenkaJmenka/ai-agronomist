# stuck_tolerant on the RR-1 harness through the product path (PR-12)

ADR-030 §9.2 and §6. Commit `0c3455143e1a0803d10b6e23148f4ef4fb406d0e` (2026-12-10T15:01:50+00:00), run started 2026-12-10T15:01:58+00:00, 343 s. Injection seed 0. Tenant file sha256 `92261edb985315a6…`, 105121 rows (not copied).

Path: the clean year is uploaded with `run_cold_run_upload(persist_db=…)` into a scratch SQLite database outside the repository (inventory refresh and PR-6 upload trigger as in production), then `calibrate_site_detectors` on the 13 calibration weeks, frozen. Each fault frame reaches `raw_readings` by row replacement through the production persistence functions; the scope's episodes are deleted and `run_site_detectors(calibrate=False)` runs over the whole year. One alert per `site_detector_episodes` row of `stuck_tolerant` (any mode).

Figures are counts and rates only. Recall and clean coincidence carry 95 % Wilson intervals. "Rules" are the figures of the same variant in `baseline_rules.json` (RR-2); `channel_stuck` has no rules figures (RR-2 did not inject it).

## Bindings of stuck_tolerant (scratch inventory)

| binding | channels | state | min_hours | tolerance (× noise floor) | dwell values | clean weeks used |
|---|---|---|---|---|---|---|
| humidity | humidity | shadow (shadow: alerting not enabled) | 2 | 2 | 8 | 13 |
| measured_hd | measured_hd | shadow (shadow: alerting not enabled) | 2 | 8 | 8 | 13 |
| measured_pipe_1_temp | measured_pipe_1_temp | shadow (shadow: alerting not enabled) | 2 | 8 | 8 | 13 |
| measured_pipe_2_temp | measured_pipe_2_temp | shadow (shadow: alerting not enabled) | 2 | 8 | 8 | 13 |
| measured_plant_temp | measured_plant_temp | shadow (shadow: alerting not enabled) | 2 | 2 | 7 | 13 |
| temperature | temperature | shadow (shadow: alerting not enabled) | 2 | 8 | 1 | 13 |

Product selector `select_clean_weeks` (information only, not used for calibration):

| channel | clean weeks it finds | of the 25 listed weeks overlapped |
|---|---|---|
| humidity | 25 | 18 |
| measured_hd | 25 | 18 |
| measured_pipe_1_temp | 25 | 18 |
| measured_pipe_2_temp | 25 | 18 |
| measured_plant_temp | 25 | 18 |
| temperature | 25 | 18 |

## Budget of stuck_tolerant on the clean run (episodes per week)

| weeks | n | median | p90 | max | sum |
|---|---|---|---|---|---|
| test | 12 | 16 | 20.9 | 33 | 191 |
| calibration | 13 | 4 | 6.8 | 7 | 52 |

Test weeks: median 16, p90 20.9, max 33 episodes per week. The clean run gave the same alerts in every evaluate call: True.

Per channel (episodes per week, test | calibration):

| channel | test median | test p90 | test max | calibration median | calibration p90 | calibration max |
|---|---|---|---|---|---|---|
| humidity | 2.5 | 4.9 | 5 | 1 | 2 | 2 |
| measured_hd | 2 | 5 | 6 | 0 | 1 | 2 |
| measured_pipe_1_temp | 5.5 | 8 | 13 | 1 | 2.8 | 4 |
| measured_pipe_2_temp | 1.5 | 6.7 | 9 | 0 | 0.8 | 1 |
| measured_plant_temp | 1 | 3.8 | 4 | 0 | 1.8 | 2 |
| temperature | 1 | 2.9 | 3 | 0 | 0.8 | 1 |

## temperature_stuck

| variant | channel | hold | jitter | test recall | test clean coincidence | calibration recall | calibration clean coincidence | rules test recall | rules test clean coincidence | rules calibration recall | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| default | temperature | 8 h | σ = 0 (RR-1 spec) | 24/24 = 100 % [86, 100] % | 2/24 = 8 % [2, 26] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 22/24 = 92 % [74, 98] % | 0/24 = 0 % [0, 14] % | 22/26 = 85 % [66, 94] % | 115 | yes |

## humidity_stuck

| variant | channel | hold | jitter | test recall | test clean coincidence | calibration recall | calibration clean coincidence | rules test recall | rules test clean coincidence | rules calibration recall | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 8h_sigma_0 | humidity | 8 h | σ = 0 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 2/24 = 8 % [2, 26] % | 17/26 = 65 % [46, 81] % | 1/26 = 4 % [1, 19] % | 17/24 = 71 % [51, 85] % | 0/24 = 0 % [0, 14] % | 19/26 = 73 % [54, 86] % | 115 | yes |
| 8h_sigma_0.1 | humidity | 8 h | σ = 0.1 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 2/24 = 8 % [2, 26] % | 17/26 = 65 % [46, 81] % | 1/26 = 4 % [1, 19] % | 2/24 = 8 % [2, 26] % | 0/24 = 0 % [0, 14] % | 3/26 = 12 % [4, 29] % | 112.5 | yes |
| 8h_sigma_0.3 | humidity | 8 h | σ = 0.3 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 2/24 = 8 % [2, 26] % | 17/26 = 65 % [46, 81] % | 1/26 = 4 % [1, 19] % | 2/24 = 8 % [2, 26] % | 0/24 = 0 % [0, 14] % | 3/26 = 12 % [4, 29] % | 102.5 | yes |
| 8h_sigma_0.5 | humidity | 8 h | σ = 0.5 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 2/24 = 8 % [2, 26] % | 17/26 = 65 % [46, 81] % | 1/26 = 4 % [1, 19] % | 2/24 = 8 % [2, 26] % | 0/24 = 0 % [0, 14] % | 3/26 = 12 % [4, 29] % | 110 | yes |
| 24h_sigma_0 | humidity | 24 h | σ = 0 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 5/24 = 21 % [9, 40] % | 17/26 = 65 % [46, 81] % | 4/26 = 15 % [6, 34] % | 17/24 = 71 % [51, 85] % | 0/24 = 0 % [0, 14] % | 19/26 = 73 % [54, 86] % | 115 | yes |
| 24h_sigma_0.1 | humidity | 24 h | σ = 0.1 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 5/24 = 21 % [9, 40] % | 17/26 = 65 % [46, 81] % | 4/26 = 15 % [6, 34] % | 21/24 = 88 % [69, 96] % | 0/24 = 0 % [0, 14] % | 25/26 = 96 % [81, 99] % | 112.5 | yes |
| 24h_sigma_0.3 | humidity | 24 h | σ = 0.3 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 5/24 = 21 % [9, 40] % | 17/26 = 65 % [46, 81] % | 4/26 = 15 % [6, 34] % | 19/24 = 79 % [60, 91] % | 0/24 = 0 % [0, 14] % | 23/26 = 88 % [71, 96] % | 102.5 | yes |
| 24h_sigma_0.5 | humidity | 24 h | σ = 0.5 (RR-1 spec) | 18/24 = 75 % [55, 88] % | 5/24 = 21 % [9, 40] % | 17/26 = 65 % [46, 81] % | 4/26 = 15 % [6, 34] % | 16/24 = 67 % [47, 82] % | 0/24 = 0 % [0, 14] % | 19/26 = 73 % [54, 86] % | 110 | yes |

## channel_stuck

| variant | channel | hold | jitter | test recall | test clean coincidence | calibration recall | calibration clean coincidence | rules test recall | rules test clean coincidence | rules calibration recall | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| measured_hd_8h_jitter_0 | measured_hd | 8 h | 0 × noise floor | 18/24 = 75 % [55, 88] % | 3/24 = 12 % [4, 31] % | 15/26 = 58 % [39, 74] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 110 | yes |
| measured_hd_8h_jitter_0.5 | measured_hd | 8 h | 0.5 × noise floor | 18/24 = 75 % [55, 88] % | 3/24 = 12 % [4, 31] % | 16/26 = 62 % [43, 78] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 100 | yes |
| measured_hd_8h_jitter_1 | measured_hd | 8 h | 1 × noise floor | 19/24 = 79 % [60, 91] % | 3/24 = 12 % [4, 31] % | 19/26 = 73 % [54, 86] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 90 | yes |
| measured_hd_24h_jitter_0 | measured_hd | 24 h | 0 × noise floor | 18/24 = 75 % [55, 88] % | 9/24 = 38 % [21, 57] % | 15/26 = 58 % [39, 74] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 110 | yes |
| measured_hd_24h_jitter_0.5 | measured_hd | 24 h | 0.5 × noise floor | 18/24 = 75 % [55, 88] % | 9/24 = 38 % [21, 57] % | 17/26 = 65 % [46, 81] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 100 | yes |
| measured_hd_24h_jitter_1 | measured_hd | 24 h | 1 × noise floor | 22/24 = 92 % [74, 98] % | 9/24 = 38 % [21, 57] % | 21/26 = 81 % [62, 91] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 92.5 | yes |
| measured_pipe_1_temp_8h_jitter_0 | measured_pipe_1_temp | 8 h | 0 × noise floor | 14/24 = 58 % [39, 76] % | 5/24 = 21 % [9, 40] % | 18/26 = 69 % [50, 83] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 100 | yes |
| measured_pipe_1_temp_8h_jitter_0.5 | measured_pipe_1_temp | 8 h | 0.5 × noise floor | 14/24 = 58 % [39, 76] % | 5/24 = 21 % [9, 40] % | 18/26 = 69 % [50, 83] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 100 | yes |
| measured_pipe_1_temp_8h_jitter_1 | measured_pipe_1_temp | 8 h | 1 × noise floor | 14/24 = 58 % [39, 76] % | 5/24 = 21 % [9, 40] % | 18/26 = 69 % [50, 83] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 100 | yes |
| measured_pipe_1_temp_24h_jitter_0 | measured_pipe_1_temp | 24 h | 0 × noise floor | 14/24 = 58 % [39, 76] % | 13/24 = 54 % [35, 72] % | 18/26 = 69 % [50, 83] % | 3/26 = 12 % [4, 29] % | not measured | not measured | not measured | 100 | no |
| measured_pipe_1_temp_24h_jitter_0.5 | measured_pipe_1_temp | 24 h | 0.5 × noise floor | 14/24 = 58 % [39, 76] % | 13/24 = 54 % [35, 72] % | 18/26 = 69 % [50, 83] % | 3/26 = 12 % [4, 29] % | not measured | not measured | not measured | 100 | no |
| measured_pipe_1_temp_24h_jitter_1 | measured_pipe_1_temp | 24 h | 1 × noise floor | 14/24 = 58 % [39, 76] % | 13/24 = 54 % [35, 72] % | 18/26 = 69 % [50, 83] % | 3/26 = 12 % [4, 29] % | not measured | not measured | not measured | 100 | no |
| measured_pipe_2_temp_8h_jitter_0 | measured_pipe_2_temp | 8 h | 0 × noise floor | 11/24 = 46 % [28, 65] % | 3/24 = 12 % [4, 31] % | 16/26 = 62 % [43, 78] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 115 | yes |
| measured_pipe_2_temp_8h_jitter_0.5 | measured_pipe_2_temp | 8 h | 0.5 × noise floor | 11/24 = 46 % [28, 65] % | 3/24 = 12 % [4, 31] % | 16/26 = 62 % [43, 78] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 115 | yes |
| measured_pipe_2_temp_8h_jitter_1 | measured_pipe_2_temp | 8 h | 1 × noise floor | 11/24 = 46 % [28, 65] % | 3/24 = 12 % [4, 31] % | 16/26 = 62 % [43, 78] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 115 | yes |
| measured_pipe_2_temp_24h_jitter_0 | measured_pipe_2_temp | 24 h | 0 × noise floor | 11/24 = 46 % [28, 65] % | 6/24 = 25 % [12, 45] % | 16/26 = 62 % [43, 78] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 115 | yes |
| measured_pipe_2_temp_24h_jitter_0.5 | measured_pipe_2_temp | 24 h | 0.5 × noise floor | 11/24 = 46 % [28, 65] % | 6/24 = 25 % [12, 45] % | 16/26 = 62 % [43, 78] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 115 | yes |
| measured_pipe_2_temp_24h_jitter_1 | measured_pipe_2_temp | 24 h | 1 × noise floor | 11/24 = 46 % [28, 65] % | 6/24 = 25 % [12, 45] % | 16/26 = 62 % [43, 78] % | 1/26 = 4 % [1, 19] % | not measured | not measured | not measured | 115 | yes |
| measured_plant_temp_8h_jitter_0 | measured_plant_temp | 8 h | 0 × noise floor | 19/24 = 79 % [60, 91] % | 2/24 = 8 % [2, 26] % | 20/26 = 77 % [58, 89] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 115 | yes |
| measured_plant_temp_8h_jitter_0.5 | measured_plant_temp | 8 h | 0.5 × noise floor | 19/24 = 79 % [60, 91] % | 2/24 = 8 % [2, 26] % | 21/26 = 81 % [62, 91] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 115 | yes |
| measured_plant_temp_8h_jitter_1 | measured_plant_temp | 8 h | 1 × noise floor | 4/24 = 17 % [7, 36] % | 2/24 = 8 % [2, 26] % | 3/26 = 12 % [4, 29] % | 0/26 = 0 % [0, 13] % | not measured | not measured | not measured | 197.5 | no |
| measured_plant_temp_24h_jitter_0 | measured_plant_temp | 24 h | 0 × noise floor | 19/24 = 79 % [60, 91] % | 4/24 = 17 % [7, 36] % | 20/26 = 77 % [58, 89] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 115 | yes |
| measured_plant_temp_24h_jitter_0.5 | measured_plant_temp | 24 h | 0.5 × noise floor | 20/24 = 83 % [64, 93] % | 4/24 = 17 % [7, 36] % | 21/26 = 81 % [62, 91] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 115 | yes |
| measured_plant_temp_24h_jitter_1 | measured_plant_temp | 24 h | 1 × noise floor | 17/24 = 71 % [51, 85] % | 4/24 = 17 % [7, 36] % | 6/26 = 23 % [11, 42] % | 2/26 = 8 % [2, 24] % | not measured | not measured | not measured | 845 | yes |

## Jitter levels found and not found

Rule (fixed before the run): found = more hits than clean coincidences on the test weeks, and the lower Wilson 95 % bound of the test recall above the test clean coincidence rate; otherwise not found

Found:
- temperature_stuck `default` (temperature, 8 h, σ = 0 (RR-1 spec)): 24/24 test events
- humidity_stuck `8h_sigma_0` (humidity, 8 h, σ = 0 (RR-1 spec)): 18/24 test events
- humidity_stuck `8h_sigma_0.1` (humidity, 8 h, σ = 0.1 (RR-1 spec)): 18/24 test events
- humidity_stuck `8h_sigma_0.3` (humidity, 8 h, σ = 0.3 (RR-1 spec)): 18/24 test events
- humidity_stuck `8h_sigma_0.5` (humidity, 8 h, σ = 0.5 (RR-1 spec)): 18/24 test events
- humidity_stuck `24h_sigma_0` (humidity, 24 h, σ = 0 (RR-1 spec)): 18/24 test events
- humidity_stuck `24h_sigma_0.1` (humidity, 24 h, σ = 0.1 (RR-1 spec)): 18/24 test events
- humidity_stuck `24h_sigma_0.3` (humidity, 24 h, σ = 0.3 (RR-1 spec)): 18/24 test events
- humidity_stuck `24h_sigma_0.5` (humidity, 24 h, σ = 0.5 (RR-1 spec)): 18/24 test events
- channel_stuck `measured_hd_8h_jitter_0` (measured_hd, 8 h, 0 × noise floor): 18/24 test events
- channel_stuck `measured_hd_8h_jitter_0.5` (measured_hd, 8 h, 0.5 × noise floor): 18/24 test events
- channel_stuck `measured_hd_8h_jitter_1` (measured_hd, 8 h, 1 × noise floor): 19/24 test events
- channel_stuck `measured_hd_24h_jitter_0` (measured_hd, 24 h, 0 × noise floor): 18/24 test events
- channel_stuck `measured_hd_24h_jitter_0.5` (measured_hd, 24 h, 0.5 × noise floor): 18/24 test events
- channel_stuck `measured_hd_24h_jitter_1` (measured_hd, 24 h, 1 × noise floor): 22/24 test events
- channel_stuck `measured_pipe_1_temp_8h_jitter_0` (measured_pipe_1_temp, 8 h, 0 × noise floor): 14/24 test events
- channel_stuck `measured_pipe_1_temp_8h_jitter_0.5` (measured_pipe_1_temp, 8 h, 0.5 × noise floor): 14/24 test events
- channel_stuck `measured_pipe_1_temp_8h_jitter_1` (measured_pipe_1_temp, 8 h, 1 × noise floor): 14/24 test events
- channel_stuck `measured_pipe_2_temp_8h_jitter_0` (measured_pipe_2_temp, 8 h, 0 × noise floor): 11/24 test events
- channel_stuck `measured_pipe_2_temp_8h_jitter_0.5` (measured_pipe_2_temp, 8 h, 0.5 × noise floor): 11/24 test events
- channel_stuck `measured_pipe_2_temp_8h_jitter_1` (measured_pipe_2_temp, 8 h, 1 × noise floor): 11/24 test events
- channel_stuck `measured_pipe_2_temp_24h_jitter_0` (measured_pipe_2_temp, 24 h, 0 × noise floor): 11/24 test events
- channel_stuck `measured_pipe_2_temp_24h_jitter_0.5` (measured_pipe_2_temp, 24 h, 0.5 × noise floor): 11/24 test events
- channel_stuck `measured_pipe_2_temp_24h_jitter_1` (measured_pipe_2_temp, 24 h, 1 × noise floor): 11/24 test events
- channel_stuck `measured_plant_temp_8h_jitter_0` (measured_plant_temp, 8 h, 0 × noise floor): 19/24 test events
- channel_stuck `measured_plant_temp_8h_jitter_0.5` (measured_plant_temp, 8 h, 0.5 × noise floor): 19/24 test events
- channel_stuck `measured_plant_temp_24h_jitter_0` (measured_plant_temp, 24 h, 0 × noise floor): 19/24 test events
- channel_stuck `measured_plant_temp_24h_jitter_0.5` (measured_plant_temp, 24 h, 0.5 × noise floor): 20/24 test events
- channel_stuck `measured_plant_temp_24h_jitter_1` (measured_plant_temp, 24 h, 1 × noise floor): 17/24 test events

Not found:
- channel_stuck `measured_pipe_1_temp_24h_jitter_0` (measured_pipe_1_temp, 24 h, 0 × noise floor): 14/24 test events
- channel_stuck `measured_pipe_1_temp_24h_jitter_0.5` (measured_pipe_1_temp, 24 h, 0.5 × noise floor): 14/24 test events
- channel_stuck `measured_pipe_1_temp_24h_jitter_1` (measured_pipe_1_temp, 24 h, 1 × noise floor): 14/24 test events
- channel_stuck `measured_plant_temp_8h_jitter_1` (measured_plant_temp, 8 h, 1 × noise floor): 4/24 test events

Nothing was tuned toward these figures: the calibration, the detector settings and the fault specs are the ones fixed before the run.
