# Pair checks on the RR-1 harness through the product path (PR-13)

ADR-030 §7 and §9.2. Commit `9d5a74b84f76b29a79c1ad0fd0372eafd58f4b86` (2026-12-10T17:15:49+00:00), run started 2026-12-10T17:15:52+00:00, 251 s. Injection seed 0. Tenant file sha256 `92261edb985315a6…`, 105121 rows (not copied).

Path: the clean year is uploaded with `run_cold_run_upload(persist_db=…)` into a scratch SQLite database outside the repository (inventory refresh and PR-6 upload trigger as in production), then `calibrate_site_detectors` on the 13 calibration weeks [0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24], frozen. Each fault frame reaches `raw_readings` by row replacement through the production persistence functions; the scope's episodes are deleted and `run_site_detectors(calibrate=False)` runs over the whole year.

Attribution: a pair episode counts on every channel its site_detector_episodes.channels lists (ADR-030 §7: a pair check cannot say which probe is wrong). Per-check figures replay the alerts of that check from the same product runs as the total. Budget: episode rows per clean week (one per row). Recall and clean coincidence carry 95 % Wilson intervals; test weeks are [25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42]. "Rules" are the figures of the same variant in `baseline_rules.json` (RR-2); `canopy_offset` and `deficit_offset` have none (RR-2 did not inject them).

## State of each check at tenant_1

| check | active | status | reason | binding | window (min) | k | clean weeks used |
|---|---|---|---|---|---|---|---|
| pair_psychrometric | no | unusable | derived: humidity deficit is computed from temperature and humidity | temperature\|humidity\|measured_hd | – | – | 13 |
| pair_air_canopy | yes | active | shadow: alerting not enabled | temperature\|measured_plant_temp | 60 | 2.5 | 13 |
| pair_redundant | no | inactive | missing: second indoor_sensor of one quantity | pair_redundant | – | – | – |

Why, per check:

- **pair_psychrometric**: not active (unusable): derived: humidity deficit is computed from temperature and humidity. Reported as measured; not worked around.
- **pair_air_canopy**: active: bound to temperature, measured_plant_temp, calibrated window 60 min and k = 2.5; runs in shadow (shadow: alerting not enabled).
- **pair_redundant**: not active (inactive): missing: second indoor_sensor of one quantity. Reported as measured; not worked around.

Fault channels, found by quantity in the scratch `site_channels` rows:

- `canopy_offset`: quantity `canopy_temperature` → `measured_plant_temp`
- `deficit_offset`: quantity `humidity_deficit` → `measured_hd`

## Budget per check on the clean run (episodes per week)

| check | test weeks | test median | test p90 | test max | test sum | calibration weeks | calibration median | calibration p90 | calibration max | calibration sum |
|---|---|---|---|---|---|---|---|---|---|---|
| pair_psychrometric | 12 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 0 |
| pair_air_canopy | 12 | 1 | 2 | 2 | 11 | 13 | 0 | 2 | 2 | 9 |
| pair_redundant | 12 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 0 | 0 |
| total | 12 | 1 | 2 | 2 | 11 | 13 | 0 | 2 | 2 | 9 |

Repeated frames gave the same episodes: True.

## canopy_offset

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| plus_2 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | pair_air_canopy | 23/24 = 96 % [80, 99] % | 1/24 = 4 % [1, 20] % | 25/26 = 96 % [81, 99] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| plus_2 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | total | 23/24 = 96 % [80, 99] % | 1/24 = 4 % [1, 20] % | 25/26 = 96 % [81, 99] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| plus_2 | rules (RR-2) | not measured | not measured | not measured | not measured | – | – |
| plus_3 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_3 | pair_air_canopy | 23/24 = 96 % [80, 99] % | 1/24 = 4 % [1, 20] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| plus_3 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_3 | total | 23/24 = 96 % [80, 99] % | 1/24 = 4 % [1, 20] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| plus_3 | rules (RR-2) | not measured | not measured | not measured | not measured | – | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `plus_2`: `measured_plant_temp`, +2 for 12 h, clip band, 879 clipped samples, weakened 2 | 0
- `plus_3`: `measured_plant_temp`, +3 for 12 h, clip band, 1564 clipped samples, weakened 5 | 2

## deficit_offset

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| plus_1 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_1 | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_1 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_1 | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_1 | rules (RR-2) | not measured | not measured | not measured | not measured | – | – |
| plus_2 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| plus_2 | rules (RR-2) | not measured | not measured | not measured | not measured | – | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `plus_1`: `measured_hd`, +1 for 12 h, clip band, 369 clipped samples, weakened 0 | 0
- `plus_2`: `measured_hd`, +2 for 12 h, clip band, 1170 clipped samples, weakened 0 | 3

## level_shift

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| default | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | pair_air_canopy | 24/24 = 100 % [86, 100] % | 1/24 = 4 % [1, 20] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| default | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | total | 24/24 = 100 % [86, 100] % | 1/24 = 4 % [1, 20] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 45 | yes |
| default | rules (RR-2) | 24/24 = 100 % [86, 100] % | 0/24 = 0 % [0, 14] % | 26/26 = 100 % [87, 100] % | 0/26 = 0 % [0, 13] % | 5 | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `default`: `temperature`, +3 for 12 h, clip none, 0 clipped samples, weakened 0 | 0

## rh_offset

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| default | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| default | rules (RR-2) | 1/24 = 4 % [1, 20] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | 70 | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `default`: `humidity`, -10 for 12 h, clip oob, 0 clipped samples, weakened 0 | 0

## humidity_offset

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| +10_12h | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_12h | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_12h | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_12h | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_12h | rules (RR-2) | 1/24 = 4 % [1, 20] % | 0/24 = 0 % [0, 14] % | 1/26 = 4 % [1, 19] % | 0/26 = 0 % [0, 13] % | 75 | – |
| +10_72h | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_72h | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_72h | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_72h | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| +10_72h | rules (RR-2) | 5/24 = 21 % [9, 40] % | 1/24 = 4 % [1, 20] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | 2075 | – |
| -10_12h | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_12h | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_12h | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_12h | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_12h | rules (RR-2) | 1/24 = 4 % [1, 20] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | 70 | – |
| -10_72h | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_72h | pair_air_canopy | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_72h | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_72h | total | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| -10_72h | rules (RR-2) | 2/24 = 8 % [2, 26] % | 1/24 = 4 % [1, 20] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | 1157.5 | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `+10_12h`: `humidity`, +10 for 12 h, clip oob, 189 clipped samples, weakened 0 | 0
- `+10_72h`: `humidity`, +10 for 72 h, clip oob, 1221 clipped samples, weakened 0 | 0
- `-10_12h`: `humidity`, -10 for 12 h, clip oob, 0 clipped samples, weakened 0 | 0
- `-10_72h`: `humidity`, -10 for 72 h, clip oob, 0 clipped samples, weakened 0 | 0

## decouple_temp_up

| variant | check | test recall | test clean coincidence | calibration recall | calibration clean coincidence | median delay (min, test) | found |
|---|---|---|---|---|---|---|---|
| delta_2 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_2 | pair_air_canopy | 4/24 = 17 % [7, 36] % | 0/24 = 0 % [0, 14] % | 12/26 = 46 % [29, 65] % | 0/26 = 0 % [0, 13] % | 137.5 | yes |
| delta_2 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_2 | total | 4/24 = 17 % [7, 36] % | 0/24 = 0 % [0, 14] % | 12/26 = 46 % [29, 65] % | 0/26 = 0 % [0, 13] % | 137.5 | yes |
| delta_2 | rules (RR-2) | 2/24 = 8 % [2, 26] % | 0/24 = 0 % [0, 14] % | 5/26 = 19 % [9, 38] % | 0/26 = 0 % [0, 13] % | 192.5 | – |
| delta_3 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_3 | pair_air_canopy | 13/24 = 54 % [35, 72] % | 0/24 = 0 % [0, 14] % | 20/26 = 77 % [58, 89] % | 0/26 = 0 % [0, 13] % | 155 | yes |
| delta_3 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_3 | total | 13/24 = 54 % [35, 72] % | 0/24 = 0 % [0, 14] % | 20/26 = 77 % [58, 89] % | 0/26 = 0 % [0, 13] % | 155 | yes |
| delta_3 | rules (RR-2) | 16/24 = 67 % [47, 82] % | 0/24 = 0 % [0, 14] % | 24/26 = 92 % [76, 98] % | 0/26 = 0 % [0, 13] % | 245 | – |
| delta_4 | pair_psychrometric | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_4 | pair_air_canopy | 20/24 = 83 % [64, 93] % | 0/24 = 0 % [0, 14] % | 25/26 = 96 % [81, 99] % | 0/26 = 0 % [0, 13] % | 150 | yes |
| delta_4 | pair_redundant | 0/24 = 0 % [0, 14] % | 0/24 = 0 % [0, 14] % | 0/26 = 0 % [0, 13] % | 0/26 = 0 % [0, 13] % | – | no |
| delta_4 | total | 20/24 = 83 % [64, 93] % | 0/24 = 0 % [0, 14] % | 25/26 = 96 % [81, 99] % | 0/26 = 0 % [0, 13] % | 150 | yes |
| delta_4 | rules (RR-2) | 18/24 = 75 % [55, 88] % | 0/24 = 0 % [0, 14] % | 24/26 = 92 % [76, 98] % | 0/26 = 0 % [0, 13] % | 240 | – |

Fault per variant: channel, edit, clipped samples (into the clean hour band where the spec clips), weakened events (test | calibration):

- `delta_2`: `temperature`, ramp to +2 over 3 h, hold to 4 h, clip band, 167 clipped samples, weakened 3 | 0
- `delta_3`: `temperature`, ramp to +3 over 3 h, hold to 4 h, clip band, 292 clipped samples, weakened 3 | 0
- `delta_4`: `temperature`, ramp to +4 over 3 h, hold to 4 h, clip band, 515 clipped samples, weakened 7 | 1

Found = more hits than clean coincidences on the test weeks and the lower Wilson bound of the test recall above the test clean coincidence rate (PR-12's rule, fixed before the run).

Nothing was tuned toward these figures: the calibration, the check settings and the fault specs are the ones fixed before the run.
