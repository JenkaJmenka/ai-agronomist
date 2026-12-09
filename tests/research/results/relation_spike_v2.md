# Relation spike, second iteration (ADR-029 §9A, task RR-8)

Offline research on the tenant_1 year. Counts, rates, intervals, week numbers and model settings only. Rendered from `relation_spike_v2.json`.

## Verdict

**Stop rule: PASS** — configuration `boosted_trees:S-roles:12h:m0.95:d0`, read once on the test weeks with the unchanged `verdict.stop_rule` (ADR-029 §6, §9A.8).

- **budget** (met): budget: episodes per clean test week in total median 0.0 (<= 1), p90 1.0 (<= 3), max 2 over 12 weeks -> met
- **beats_rules** (met): beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 0/72 [0.000, 0.051] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 4/144 [0.011, 0.069] vs rules 62/144 [0.353, 0.512], own coincidence 0/144 [0.000, 0.026]; humidity_offset 43/96 [0.352, 0.547] vs rules 9/96 [0.050, 0.169], own coincidence 6/96 [0.029, 0.130] -> met by humidity_offset
- **no_ablation** (met): does not rest on an ablation: selected boosted_trees:S-roles:12h:m0.95:d0 (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

The result goes to gate PR-G1 for Eugene's read (ADR-029 §9A.8); §8 still applies.

## Run

- Commit `9db5573e1186710a020214e9983fd2e20dacc2f3` (2026-12-09T18:52:08+00:00), tracked changes at run: False
- Started 2026-12-09T18:52:14+00:00, duration 2015.0 s, single-threaded
- Corpus: tenant_1, 105121 rows, sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`
- Calibration weeks 0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24; test weeks 25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42
- k checks: all 13 calibration weeks (leave-one-week-out); forward: fitted on weeks 0, 1, 4, 5, 6, 8, 13, scoring weeks 16, 18, 20, 21, 23, 24
- Grid: L 1h, 3h, 6h, 12h; m 0.6, 0.8, 0.95; D 0, 60, 180, 360 min; k 1.0 to 30.0 step 0.25 (96 configurations)
- Seed 0; sklearn 1.9.1, numpy 1.26.4, pandas 2.2.3
- Baseline: `tests/research/results/baseline_rules.json` (commit 432ee570577152d32b23354efd1f7b5181860b46)

## Response test: diagnosis and fix (ADR-029 §9A.4)

### Diagnosis (before the fix)

**Measured cause.** `boosted_trees:S-roles:1h` (k 4.5): temperature: prediction_did_not_move in 302 of 364 undefined alert windows; humidity: prediction_did_not_move in 13424 of 13600 undefined alert windows; measured_plant_temp: gain_too_uncertain in 320 of 477 undefined alert windows. Over all its alert windows: 14441 of 14441 undefined; too_few_samples 0, prediction_did_not_move 13883, gain_z_infinite 0, gain_too_uncertain 558 (of the uncertain ones, n_eff at its floor: 558). `ridge:S-interim:1h` (k 3.5): temperature: prediction_did_not_move in 5414 of 5414 undefined alert windows; humidity: prediction_did_not_move in 11571 of 11571 undefined alert windows. Over all its alert windows: 16985 of 16985 undefined; too_few_samples 0, prediction_did_not_move 16985, gain_z_infinite 0, gain_too_uncertain 0 (of the uncertain ones, n_eff at its floor: 0).

**ADR-029 §9A.2 item 2.** Its claim that `gain_z` is finite in the S-roles configuration and infinite only in ridge:S-interim is right: `gain_z` of boosted_trees:S-roles:1h = temperature 2.75, humidity 2.63, measured_plant_temp 3.69; of ridge:S-interim:1h = temperature inf, humidity inf. Of its hypotheses, the counts support the first gate as the main cause: in boosted_trees:S-roles:1h 13883 of 14441 undefined alert windows stop at `prediction_did_not_move` (dominant cause: `prediction_did_not_move`). The second gate with n_eff at its floor is a minor cause: 558 windows stop at `gain_too_uncertain`, 558 of them with n_eff at its floor of 2. A noise floor per hour of day instead of one global floor lowers the clean undefined share at no response window for boosted_trees:S-roles:1h: the floor being global is not what stops the windows; the window being short is. For ridge:S-interim:1h, `gain_z` is infinite, but 0 of its 16985 undefined alert windows stop at the infinite level and 16985 already stop at the first gate: the infinite level and the undefined windows have one cause, a prediction that does not move by more than the noise floor in a 1 h window (no clean window passed that gate either, so the level could not be estimated).

Cause counts, `boosted_trees:S-roles:1h`, before the fix:

| source | split | target | windows | undefined | too_few_samples | prediction_did_not_move | gain_z_infinite | gain_too_uncertain | uncertain, n_eff at floor |
|---|---|---|---|---|---|---|---|---|---|
| clean alert windows | test | temperature | 31 | 31 | 0 | 28 | 0 | 3 | 3 |
| clean alert windows | test | humidity | 479 | 479 | 0 | 473 | 0 | 6 | 6 |
| clean alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| clean alert windows | calibration | temperature | 173 | 173 | 0 | 159 | 0 | 14 | 14 |
| clean alert windows | calibration | humidity | 38 | 38 | 0 | 38 | 0 | 0 | 0 |
| clean alert windows | calibration | measured_plant_temp | 218 | 218 | 0 | 77 | 0 | 141 | 141 |
| humidity_offset alert windows | test | temperature | 142 | 142 | 0 | 108 | 0 | 34 | 34 |
| humidity_offset alert windows | test | humidity | 6416 | 6416 | 0 | 6313 | 0 | 103 | 103 |
| humidity_offset alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | temperature | 18 | 18 | 0 | 7 | 0 | 11 | 11 |
| humidity_offset alert windows | calibration | humidity | 2126 | 2126 | 0 | 2093 | 0 | 33 | 33 |
| humidity_offset alert windows | calibration | measured_plant_temp | 155 | 155 | 0 | 48 | 0 | 107 | 107 |
| humidity_stuck alert windows | test | temperature | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | test | humidity | 2196 | 2196 | 0 | 2178 | 0 | 18 | 18 |
| humidity_stuck alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | temperature | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | humidity | 2345 | 2345 | 0 | 2329 | 0 | 16 | 16 |
| humidity_stuck alert windows | calibration | measured_plant_temp | 104 | 104 | 0 | 32 | 0 | 72 | 72 |
| clean calibration windows (out of fold) | calibration | temperature | 4355 | 4219 | 13 | 2802 | 0 | 1404 | 1404 |
| clean calibration windows (out of fold) | calibration | humidity | 4355 | 4355 | 13 | 4164 | 0 | 178 | 178 |
| clean calibration windows (out of fold) | calibration | measured_plant_temp | 4355 | 4298 | 13 | 3123 | 0 | 1162 | 1162 |

- levels before: temperature gain_z 2.75, rho 0.896, window 60 min; humidity gain_z 2.63, rho 0.951, window 60 min; measured_plant_temp gain_z 3.69, rho 0.856, window 60 min
- levels after: temperature gain_z 6.36, rho 0.896, window 1440 min; humidity gain_z 3.85, rho 0.951, window 1440 min; measured_plant_temp gain_z 14.36, rho 0.856, window 1440 min

Cause counts, `ridge:S-interim:1h`, before the fix:

| source | split | target | windows | undefined | too_few_samples | prediction_did_not_move | gain_z_infinite | gain_too_uncertain | uncertain, n_eff at floor |
|---|---|---|---|---|---|---|---|---|---|
| clean alert windows | test | temperature | 709 | 709 | 0 | 709 | 0 | 0 | 0 |
| clean alert windows | test | humidity | 168 | 168 | 0 | 168 | 0 | 0 | 0 |
| clean alert windows | calibration | temperature | 92 | 92 | 0 | 92 | 0 | 0 | 0 |
| clean alert windows | calibration | humidity | 136 | 136 | 0 | 136 | 0 | 0 | 0 |
| humidity_offset alert windows | test | temperature | 2092 | 2092 | 0 | 2092 | 0 | 0 | 0 |
| humidity_offset alert windows | test | humidity | 5491 | 5491 | 0 | 5491 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | temperature | 228 | 228 | 0 | 228 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | humidity | 3967 | 3967 | 0 | 3967 | 0 | 0 | 0 |
| humidity_stuck alert windows | test | temperature | 1933 | 1933 | 0 | 1933 | 0 | 0 | 0 |
| humidity_stuck alert windows | test | humidity | 337 | 337 | 0 | 337 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | temperature | 360 | 360 | 0 | 360 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | humidity | 1472 | 1472 | 0 | 1472 | 0 | 0 | 0 |
| clean calibration windows (out of fold) | calibration | temperature | 4355 | 4355 | 13 | 4342 | 0 | 0 | 0 |
| clean calibration windows (out of fold) | calibration | humidity | 4355 | 4355 | 13 | 4342 | 0 | 0 | 0 |

- levels before: temperature gain_z inf, rho 0.995, window 60 min; humidity gain_z inf, rho 0.981, window 60 min
- levels after: temperature gain_z 0.8, rho 0.995, window 1440 min; humidity gain_z inf, rho 0.981, window 1440 min

### Fix

The fix uses the means ADR-029 §9A.4 allows: the gain is read over a response window `R` ending at the alert (3, 6, 12 or 24 h, longer than `L`), optionally against a noise floor per hour of day. `R` and the floor are chosen per model set by one rule on clean out-of-fold calibration windows only: lowest undefined share on clean out-of-fold calibration windows, pooled over targets, among R in 3/6/12/24 h longer than L and global or per-hour floor; ties to shorter R, then the global floor. All levels are refitted for `R` from the same clean out-of-fold residuals, with the same quantile; nothing is typed in and no test week or injected event is read. A still window still reads `undefined`. The verdict stays a label and never gates an alert. Changing the n_eff estimate by a constant does not change the second gate once n_eff is above its floor, because `gain_z` is the clean quantile of |gain - 1| / se and scales inversely with se; it is therefore not used.

| model set | R (min) | floor per hour | clean undefined share | chosen |
|---|---|---|---|---|
| selected | 1440 | False | 36.1 % | yes |
| selected | 1440 | True | 36.1 % |  |
| boosted_trees:S-roles:1h | 180 | False | 89.3 % |  |
| boosted_trees:S-roles:1h | 180 | True | 89.3 % |  |
| boosted_trees:S-roles:1h | 360 | False | 78.6 % |  |
| boosted_trees:S-roles:1h | 360 | True | 78.9 % |  |
| boosted_trees:S-roles:1h | 720 | False | 74.3 % |  |
| boosted_trees:S-roles:1h | 720 | True | 76.6 % |  |
| boosted_trees:S-roles:1h | 1440 | False | 36.1 % | yes |
| boosted_trees:S-roles:1h | 1440 | True | 36.1 % |  |
| ridge:S-interim:1h | 180 | False | 100.0 % |  |
| ridge:S-interim:1h | 180 | True | 100.0 % |  |
| ridge:S-interim:1h | 360 | False | 100.0 % |  |
| ridge:S-interim:1h | 360 | True | 100.0 % |  |
| ridge:S-interim:1h | 720 | False | 100.0 % |  |
| ridge:S-interim:1h | 720 | True | 100.0 % |  |
| ridge:S-interim:1h | 1440 | False | 84.6 % |  |
| ridge:S-interim:1h | 1440 | True | 71.3 % | yes |

Cause counts, `boosted_trees:S-roles:1h`, after the fix:

| source | split | target | windows | undefined | too_few_samples | prediction_did_not_move | gain_z_infinite | gain_too_uncertain | uncertain, n_eff at floor |
|---|---|---|---|---|---|---|---|---|---|
| clean alert windows | test | temperature | 31 | 0 | 0 | 0 | 0 | 0 | 0 |
| clean alert windows | test | humidity | 479 | 479 | 0 | 0 | 0 | 479 | 0 |
| clean alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| clean alert windows | calibration | temperature | 173 | 29 | 0 | 0 | 0 | 29 | 0 |
| clean alert windows | calibration | humidity | 38 | 38 | 0 | 0 | 0 | 38 | 0 |
| clean alert windows | calibration | measured_plant_temp | 218 | 95 | 0 | 0 | 0 | 95 | 0 |
| humidity_offset alert windows | test | temperature | 142 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_offset alert windows | test | humidity | 6416 | 6416 | 0 | 309 | 0 | 6107 | 0 |
| humidity_offset alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | temperature | 18 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | humidity | 2126 | 2126 | 0 | 191 | 0 | 1935 | 0 |
| humidity_offset alert windows | calibration | measured_plant_temp | 155 | 19 | 0 | 0 | 0 | 19 | 0 |
| humidity_stuck alert windows | test | temperature | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | test | humidity | 2196 | 2196 | 0 | 230 | 0 | 1966 | 0 |
| humidity_stuck alert windows | test | measured_plant_temp | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | temperature | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | humidity | 2345 | 2345 | 0 | 1240 | 0 | 1105 | 0 |
| humidity_stuck alert windows | calibration | measured_plant_temp | 104 | 0 | 0 | 0 | 0 | 0 | 0 |
| clean calibration windows (out of fold) | calibration | temperature | 169 | 1 | 0 | 0 | 0 | 1 | 0 |
| clean calibration windows (out of fold) | calibration | humidity | 169 | 169 | 0 | 34 | 0 | 135 | 0 |
| clean calibration windows (out of fold) | calibration | measured_plant_temp | 169 | 13 | 0 | 0 | 0 | 13 | 0 |

- levels before: temperature gain_z 2.75, rho 0.896, window 60 min; humidity gain_z 2.63, rho 0.951, window 60 min; measured_plant_temp gain_z 3.69, rho 0.856, window 60 min
- levels after: temperature gain_z 6.36, rho 0.896, window 1440 min; humidity gain_z 3.85, rho 0.951, window 1440 min; measured_plant_temp gain_z 14.36, rho 0.856, window 1440 min

Cause counts, `ridge:S-interim:1h`, after the fix:

| source | split | target | windows | undefined | too_few_samples | prediction_did_not_move | gain_z_infinite | gain_too_uncertain | uncertain, n_eff at floor |
|---|---|---|---|---|---|---|---|---|---|
| clean alert windows | test | temperature | 709 | 195 | 0 | 0 | 0 | 195 | 195 |
| clean alert windows | test | humidity | 168 | 168 | 0 | 168 | 0 | 0 | 0 |
| clean alert windows | calibration | temperature | 92 | 43 | 0 | 4 | 0 | 39 | 39 |
| clean alert windows | calibration | humidity | 136 | 136 | 0 | 136 | 0 | 0 | 0 |
| humidity_offset alert windows | test | temperature | 2092 | 654 | 0 | 0 | 0 | 654 | 654 |
| humidity_offset alert windows | test | humidity | 5491 | 5491 | 0 | 5491 | 0 | 0 | 0 |
| humidity_offset alert windows | calibration | temperature | 228 | 156 | 0 | 16 | 0 | 140 | 140 |
| humidity_offset alert windows | calibration | humidity | 3967 | 3967 | 0 | 3967 | 0 | 0 | 0 |
| humidity_stuck alert windows | test | temperature | 1933 | 274 | 0 | 0 | 0 | 274 | 274 |
| humidity_stuck alert windows | test | humidity | 337 | 337 | 0 | 337 | 0 | 0 | 0 |
| humidity_stuck alert windows | calibration | temperature | 360 | 272 | 0 | 32 | 0 | 240 | 240 |
| humidity_stuck alert windows | calibration | humidity | 1472 | 1472 | 0 | 1472 | 0 | 0 | 0 |
| clean calibration windows (out of fold) | calibration | temperature | 169 | 72 | 0 | 0 | 0 | 72 | 72 |
| clean calibration windows (out of fold) | calibration | humidity | 169 | 169 | 0 | 169 | 0 | 0 | 0 |

- levels before: temperature gain_z inf, rho 0.995, window 60 min; humidity gain_z inf, rho 0.981, window 60 min
- levels after: temperature gain_z 0.8, rho 0.995, window 1440 min; humidity gain_z inf, rho 0.981, window 1440 min

### `undefined` share before and after, per fault family

`selected` (k 2.25, L 720 min):

| source | split | alert windows before | undefined before | alert windows after | undefined after |
|---|---|---|---|---|---|
| clean | test | 50 | 100.0 % | 50 | 100.0 % |
| clean | calibration | 200 | 100.0 % | 200 | 61.0 % |
| spike | test | 0 | – | 0 | – |
| spike | calibration | 0 | – | 0 | – |
| temperature_stuck | test | 0 | – | 0 | – |
| temperature_stuck | calibration | 0 | – | 0 | – |
| noise | test | 0 | – | 0 | – |
| noise | calibration | 0 | – | 0 | – |
| level_shift | test | 431 | 63.1 % | 431 | 14.6 % |
| level_shift | calibration | 606 | 56.9 % | 606 | 7.8 % |
| rh_offset | test | 0 | – | 0 | – |
| rh_offset | calibration | 78 | 100.0 % | 78 | 100.0 % |
| decouple_temp_up | test | 0 | – | 0 | – |
| decouple_temp_up | calibration | 0 | – | 0 | – |
| decouple_light_down | test | 0 | – | 0 | – |
| decouple_light_down | calibration | 0 | – | 0 | – |
| humidity_stuck | test | 556 | 100.0 % | 556 | 100.0 % |
| humidity_stuck | calibration | 1226 | 100.0 % | 1226 | 100.0 % |
| humidity_offset | test | 8175 | 100.0 % | 8175 | 100.0 % |
| humidity_offset | calibration | 7724 | 100.0 % | 7724 | 100.0 % |

Verdict counts, `selected`:

| family | split | phase | alert-window verdicts (stuck / offset / undefined / other) | hit verdicts |
|---|---|---|---|---|
| humidity_stuck | test | before | 0 / 0 / 556 / 0 | 0 / 0 / 6 / 0 |
| humidity_stuck | test | after | 0 / 0 / 556 / 0 | 0 / 0 / 6 / 0 |
| humidity_stuck | calibration | before | 0 / 0 / 1226 / 0 | 0 / 0 / 8 / 0 |
| humidity_stuck | calibration | after | 0 / 0 / 1226 / 0 | 0 / 0 / 8 / 0 |
| humidity_offset | test | before | 0 / 0 / 8175 / 0 | 0 / 0 / 43 / 0 |
| humidity_offset | test | after | 0 / 0 / 8175 / 0 | 0 / 0 / 43 / 0 |
| humidity_offset | calibration | before | 0 / 0 / 7724 / 0 | 0 / 0 / 55 / 0 |
| humidity_offset | calibration | after | 0 / 0 / 7724 / 0 | 0 / 0 / 55 / 0 |

`boosted_trees:S-roles:1h` (k 4.5, L 60 min):

| source | split | alert windows before | undefined before | alert windows after | undefined after |
|---|---|---|---|---|---|
| clean | test | 510 | 100.0 % | 510 | 93.9 % |
| clean | calibration | 429 | 100.0 % | 429 | 37.8 % |
| spike | test | 0 | – | 0 | – |
| spike | calibration | 0 | – | 0 | – |
| temperature_stuck | test | 1788 | 100.0 % | 1788 | 13.8 % |
| temperature_stuck | calibration | 2055 | 100.0 % | 2055 | 9.5 % |
| noise | test | 0 | – | 0 | – |
| noise | calibration | 0 | – | 0 | – |
| level_shift | test | 3639 | 99.9 % | 3639 | 4.1 % |
| level_shift | calibration | 4704 | 97.8 % | 4704 | 4.4 % |
| rh_offset | test | 13 | 100.0 % | 13 | 100.0 % |
| rh_offset | calibration | 219 | 100.0 % | 219 | 86.3 % |
| decouple_temp_up | test | 767 | 100.0 % | 767 | 4.7 % |
| decouple_temp_up | calibration | 1158 | 85.0 % | 1158 | 0.5 % |
| decouple_light_down | test | 21 | 100.0 % | 21 | 0.0 % |
| decouple_light_down | calibration | 106 | 100.0 % | 106 | 41.5 % |
| humidity_stuck | test | 2196 | 100.0 % | 2196 | 100.0 % |
| humidity_stuck | calibration | 2449 | 100.0 % | 2449 | 95.8 % |
| humidity_offset | test | 6558 | 100.0 % | 6558 | 97.8 % |
| humidity_offset | calibration | 2299 | 100.0 % | 2299 | 93.3 % |

Verdict counts, `boosted_trees:S-roles:1h`:

| family | split | phase | alert-window verdicts (stuck / offset / undefined / other) | hit verdicts |
|---|---|---|---|---|
| humidity_stuck | test | before | 0 / 0 / 2196 / 0 | 0 / 0 / 60 / 0 |
| humidity_stuck | test | after | 0 / 0 / 2196 / 0 | 0 / 0 / 60 / 0 |
| humidity_stuck | calibration | before | 0 / 0 / 2449 / 0 | 0 / 0 / 48 / 0 |
| humidity_stuck | calibration | after | 0 / 0 / 2345 / 104 | 0 / 0 / 48 / 0 |
| humidity_offset | test | before | 0 / 0 / 6558 / 0 | 0 / 0 / 60 / 0 |
| humidity_offset | test | after | 0 / 0 / 6416 / 142 | 0 / 0 / 60 / 0 |
| humidity_offset | calibration | before | 0 / 0 / 2299 / 0 | 0 / 0 / 47 / 0 |
| humidity_offset | calibration | after | 0 / 0 / 2145 / 154 | 0 / 0 / 47 / 0 |

`ridge:S-interim:1h` (k 3.5, L 60 min):

| source | split | alert windows before | undefined before | alert windows after | undefined after |
|---|---|---|---|---|---|
| clean | test | 877 | 100.0 % | 877 | 41.4 % |
| clean | calibration | 228 | 100.0 % | 228 | 78.5 % |
| spike | test | 24 | 100.0 % | 24 | 0.0 % |
| spike | calibration | 6 | 100.0 % | 6 | 0.0 % |
| temperature_stuck | test | 561 | 100.0 % | 561 | 35.3 % |
| temperature_stuck | calibration | 290 | 100.0 % | 290 | 74.8 % |
| noise | test | 125 | 100.0 % | 125 | 0.0 % |
| noise | calibration | 44 | 100.0 % | 44 | 72.7 % |
| level_shift | test | 349 | 100.0 % | 349 | 32.7 % |
| level_shift | calibration | 8 | 100.0 % | 8 | 100.0 % |
| rh_offset | test | 325 | 100.0 % | 325 | 42.2 % |
| rh_offset | calibration | 307 | 100.0 % | 307 | 96.7 % |
| decouple_temp_up | test | 150 | 100.0 % | 150 | 6.0 % |
| decouple_temp_up | calibration | 17 | 100.0 % | 17 | 100.0 % |
| decouple_light_down | test | 248 | 100.0 % | 248 | 16.1 % |
| decouple_light_down | calibration | 114 | 100.0 % | 114 | 61.4 % |
| humidity_stuck | test | 2270 | 100.0 % | 2270 | 26.9 % |
| humidity_stuck | calibration | 1832 | 100.0 % | 1832 | 95.2 % |
| humidity_offset | test | 7583 | 100.0 % | 7583 | 81.0 % |
| humidity_offset | calibration | 4195 | 100.0 % | 4195 | 98.3 % |

Verdict counts, `ridge:S-interim:1h`:

| family | split | phase | alert-window verdicts (stuck / offset / undefined / other) | hit verdicts |
|---|---|---|---|---|
| humidity_stuck | test | before | 0 / 0 / 2270 / 0 | 0 / 0 / 20 / 0 |
| humidity_stuck | test | after | 254 / 489 / 611 / 916 | 0 / 0 / 20 / 0 |
| humidity_stuck | calibration | before | 0 / 0 / 1832 / 0 | 0 / 0 / 24 / 0 |
| humidity_stuck | calibration | after | 0 / 16 / 1744 / 72 | 0 / 0 / 24 / 0 |
| humidity_offset | test | before | 0 / 0 / 7583 / 0 | 0 / 0 / 63 / 0 |
| humidity_offset | test | after | 176 / 429 / 6145 / 833 | 0 / 0 / 63 / 0 |
| humidity_offset | calibration | before | 0 / 0 / 4195 / 0 | 0 / 0 / 64 / 0 |
| humidity_offset | calibration | after | 0 / 8 / 4123 / 64 | 0 / 0 / 64 / 0 |

### Is the response test usable on this site?

- `selected`: after the fix 18041 of 19046 alert windows (94.7 %) read `undefined` -> **not usable on this site**.
- `boosted_trees:S-roles:1h`: after the fix 14829 of 28911 alert windows (51.3 %) read `undefined` -> usable as a label.
- `ridge:S-interim:1h`: after the fix 14304 of 19553 alert windows (73.2 %) read `undefined` -> usable as a label.

The share on the alert windows is still at or above 0.9 after the fix, so the response test is not usable on this site. Why: humidity carries 17809 of the 19046 alert windows, and 17809 of them stay undefined over the chosen 1440 min response window (mostly `gain_too_uncertain`, 14162 of 17809). On clean calibration data 100.0 % of its windows are undefined too (gain_z 3.85): even over a day, the spread of the clean gain is wider than the gap between 0 and 1, so stuck and offset cannot be told apart on humidity at this site. The other targets: temperature: 0.6 % of its clean calibration windows undefined; measured_plant_temp: 7.7 % of its clean calibration windows undefined.

## Selection (ADR-029 §9A.6, calibration weeks only)

Rule: highest sum over the four new families of (recall - clean coincidence rate), pooled over each family's variants, on the calibration-week events; eligible = S-roles, no ablation, k met both clean checks (all calibration weeks and forward); ties to the first in the order ridge, boosted_trees, then shorter L, smaller m, smaller D; no test-week figure is read (ADR-029 §9A.6).

Eligible: 96 of 96; not eligible: 0. Selected: `boosted_trees:S-roles:12h:m0.95:d0`.

| configuration | k | all weeks median / p90 | forward median / p90 | score (calibration) |
|---|---|---|---|---|
| `ridge:S-roles:1h:m0.6:d0` | 12.75 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:1h:m0.6:d60` | 9.25 | 0 / 0 | 0.5 / 3 | 0 |
| `ridge:S-roles:1h:m0.6:d180` | 8.25 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:1h:m0.6:d360` | 4.75 | 0 / 0 | 0.5 / 3 | 0.0577 |
| `ridge:S-roles:1h:m0.8:d0` | 12.5 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:1h:m0.8:d60` | 9.0 | 0 / 0 | 0.5 / 2.5 | 0 |
| `ridge:S-roles:1h:m0.8:d180` | 6.75 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:1h:m0.8:d360` | 4.75 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:1h:m0.95:d0` | 12.25 | 0 / 0 | 0 / 2.5 | 0 |
| `ridge:S-roles:1h:m0.95:d60` | 8.5 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:1h:m0.95:d180` | 6.25 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:1h:m0.95:d360` | 4.0 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:3h:m0.6:d0` | 9.5 | 0 / 0 | 0 / 2.5 | 0 |
| `ridge:S-roles:3h:m0.6:d60` | 9.0 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:3h:m0.6:d180` | 7.5 | 0 / 0 | 0.5 / 3 | 0 |
| `ridge:S-roles:3h:m0.6:d360` | 5.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:3h:m0.8:d0` | 9.0 | 0 / 0 | 0 / 2.5 | 0 |
| `ridge:S-roles:3h:m0.8:d60` | 8.75 | 0 / 0 | 0 / 2.5 | 0 |
| `ridge:S-roles:3h:m0.8:d180` | 6.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:3h:m0.8:d360` | 4.25 | 0 / 0 | 1 / 3 | 0.0577 |
| `ridge:S-roles:3h:m0.95:d0` | 8.25 | 0 / 0 | 0 / 3 | 0 |
| `ridge:S-roles:3h:m0.95:d60` | 6.75 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:3h:m0.95:d180` | 5.25 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:3h:m0.95:d360` | 3.75 | 0 / 0 | 0.5 / 3 | 0.0577 |
| `ridge:S-roles:6h:m0.6:d0` | 7.5 | 0 / 0 | 0.5 / 3 | 0 |
| `ridge:S-roles:6h:m0.6:d60` | 7.5 | 0 / 0 | 0.5 / 3 | 0 |
| `ridge:S-roles:6h:m0.6:d180` | 6.25 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.6:d360` | 4.75 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.8:d0` | 6.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.8:d60` | 6.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.8:d180` | 5.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.8:d360` | 3.75 | 0 / 0 | 1 / 3 | 0.0673 |
| `ridge:S-roles:6h:m0.95:d0` | 5.25 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.95:d60` | 4.75 | 0 / 0 | 0.5 / 3 | 0.0385 |
| `ridge:S-roles:6h:m0.95:d180` | 3.75 | 0 / 0 | 1 / 3 | 0.0673 |
| `ridge:S-roles:6h:m0.95:d360` | 3.25 | 0 / 0 | 1 / 3 | 0.0673 |
| `ridge:S-roles:12h:m0.6:d0` | 6.0 | 0 / 0 | 0.5 / 3 | 0 |
| `ridge:S-roles:12h:m0.6:d60` | 6.0 | 0 / 0 | 0.5 / 2.5 | 0 |
| `ridge:S-roles:12h:m0.6:d180` | 5.25 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:12h:m0.6:d360` | 4.75 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:12h:m0.8:d0` | 4.75 | 0 / 0 | 1 / 3 | 0 |
| `ridge:S-roles:12h:m0.8:d60` | 4.5 | 0 / 0 | 1 / 3 | 0.0192 |
| `ridge:S-roles:12h:m0.8:d180` | 4.0 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:12h:m0.8:d360` | 3.75 | 0 / 0 | 1 / 3 | 0.0385 |
| `ridge:S-roles:12h:m0.95:d0` | 3.5 | 0 / 0 | 1 / 3 | 0.0481 |
| `ridge:S-roles:12h:m0.95:d60` | 3.5 | 0 / 0 | 1 / 3 | 0.0481 |
| `ridge:S-roles:12h:m0.95:d180` | 3.25 | 0 / 0 | 0.5 / 2.5 | 0.0481 |
| `ridge:S-roles:12h:m0.95:d360` | 2.5 | 0 / 0 | 1 / 3 | 0.1154 |
| `boosted_trees:S-roles:1h:m0.6:d0` | 9.5 | 0 / 0.8 | 0 / 3 | 0 |
| `boosted_trees:S-roles:1h:m0.6:d60` | 8.0 | 0 / 0.8 | 0 / 3 | 0.1635 |
| `boosted_trees:S-roles:1h:m0.6:d180` | 5.5 | 0 / 0 | 1 / 2.5 | 0.0577 |
| `boosted_trees:S-roles:1h:m0.6:d360` | 4.5 | 0 / 0 | 0.5 / 2.5 | 0.0673 |
| `boosted_trees:S-roles:1h:m0.8:d0` | 9.25 | 0 / 0.8 | 0 / 3 | 0 |
| `boosted_trees:S-roles:1h:m0.8:d60` | 7.0 | 0 / 0.8 | 1 / 3 | 0.2147 |
| `boosted_trees:S-roles:1h:m0.8:d180` | 5.0 | 0 / 0 | 1 / 3 | 0.0769 |
| `boosted_trees:S-roles:1h:m0.8:d360` | 4.0 | 0 / 0 | 1 / 3 | 0.0962 |
| `boosted_trees:S-roles:1h:m0.95:d0` | 8.25 | 0 / 0.8 | 0.5 / 3 | 0.0849 |
| `boosted_trees:S-roles:1h:m0.95:d60` | 6.5 | 0 / 0.8 | 0.5 / 2.5 | 0.1506 |
| `boosted_trees:S-roles:1h:m0.95:d180` | 4.75 | 0 / 0 | 0.5 / 2.5 | 0.0625 |
| `boosted_trees:S-roles:1h:m0.95:d360` | 3.75 | 0 / 0 | 0.5 / 1.5 | 0.0865 |
| `boosted_trees:S-roles:3h:m0.6:d0` | 7.25 | 0 / 0.8 | 0 / 2.5 | 0.141 |
| `boosted_trees:S-roles:3h:m0.6:d60` | 7.0 | 0 / 0.8 | 0.5 / 3 | 0.1763 |
| `boosted_trees:S-roles:3h:m0.6:d180` | 6.0 | 0 / 0 | 0.5 / 2 | 0.0385 |
| `boosted_trees:S-roles:3h:m0.6:d360` | 4.75 | 0 / 0 | 0.5 / 2.5 | 0.0577 |
| `boosted_trees:S-roles:3h:m0.8:d0` | 6.5 | 0 / 0.8 | 0.5 / 2.5 | 0.0385 |
| `boosted_trees:S-roles:3h:m0.8:d60` | 6.0 | 0 / 0.8 | 1 / 3 | 0.0385 |
| `boosted_trees:S-roles:3h:m0.8:d180` | 4.75 | 0 / 0 | 1 / 3 | 0.0769 |
| `boosted_trees:S-roles:3h:m0.8:d360` | 4.0 | 0 / 0 | 0.5 / 2.5 | 0.0962 |
| `boosted_trees:S-roles:3h:m0.95:d0` | 5.75 | 0 / 0.8 | 1 / 2.5 | 0.0385 |
| `boosted_trees:S-roles:3h:m0.95:d60` | 4.75 | 0 / 0 | 1 / 3 | 0.0769 |
| `boosted_trees:S-roles:3h:m0.95:d180` | 4.0 | 0 / 0 | 1 / 2 | 0.0962 |
| `boosted_trees:S-roles:3h:m0.95:d360` | 3.0 | 0 / 0 | 0.5 / 2.5 | 0.2692 |
| `boosted_trees:S-roles:6h:m0.6:d0` | 6.0 | 0 / 0 | 0.5 / 2.5 | 0.0385 |
| `boosted_trees:S-roles:6h:m0.6:d60` | 6.0 | 0 / 0 | 0.5 / 2.5 | 0.0385 |
| `boosted_trees:S-roles:6h:m0.6:d180` | 5.0 | 0 / 0 | 1 / 3 | 0.0769 |
| `boosted_trees:S-roles:6h:m0.6:d360` | 4.0 | 0 / 0 | 0.5 / 3 | 0.2019 |
| `boosted_trees:S-roles:6h:m0.8:d0` | 5.25 | 0 / 0 | 0.5 / 2 | 0.0385 |
| `boosted_trees:S-roles:6h:m0.8:d60` | 4.75 | 0 / 0 | 1 / 3 | 0.0577 |
| `boosted_trees:S-roles:6h:m0.8:d180` | 4.5 | 0 / 0 | 0.5 / 2.5 | 0.0673 |
| `boosted_trees:S-roles:6h:m0.8:d360` | 3.0 | 0 / 0 | 1 / 2.5 | 0.3942 |
| `boosted_trees:S-roles:6h:m0.95:d0` | 4.25 | 0 / 0 | 1 / 2.5 | 0.0769 |
| `boosted_trees:S-roles:6h:m0.95:d60` | 4.0 | 0 / 0 | 1 / 3 | 0.0769 |
| `boosted_trees:S-roles:6h:m0.95:d180` | 3.5 | 0 / 0 | 0.5 / 2 | 0.1442 |
| `boosted_trees:S-roles:6h:m0.95:d360` | 2.25 | 0 / 0 | 0.5 / 2 | 0.5096 |
| `boosted_trees:S-roles:12h:m0.6:d0` | 4.25 | 0 / 0 | 0.5 / 3 | 0.1731 |
| `boosted_trees:S-roles:12h:m0.6:d60` | 4.25 | 0 / 0 | 0.5 / 3 | 0.1731 |
| `boosted_trees:S-roles:12h:m0.6:d180` | 4.25 | 0 / 0 | 0.5 / 2.5 | 0.1635 |
| `boosted_trees:S-roles:12h:m0.6:d360` | 3.75 | 0 / 0 | 1 / 2 | 0.1827 |
| `boosted_trees:S-roles:12h:m0.8:d0` | 3.0 | 0 / 0 | 1 / 3 | 0.4712 |
| `boosted_trees:S-roles:12h:m0.8:d60` | 3.0 | 0 / 0 | 1 / 3 | 0.4615 |
| `boosted_trees:S-roles:12h:m0.8:d180` | 2.75 | 0 / 0 | 1 / 3 | 0.4135 |
| `boosted_trees:S-roles:12h:m0.8:d360` | 2.25 | 0 / 0 | 1 / 2 | 0.5096 |
| `boosted_trees:S-roles:12h:m0.95:d0` **(selected)** | 2.25 | 0 / 0 | 1 / 2.5 | 0.5673 |
| `boosted_trees:S-roles:12h:m0.95:d60` | 2.25 | 0 / 0 | 1 / 2.5 | 0.5 |
| `boosted_trees:S-roles:12h:m0.95:d180` | 2.0 | 0 / 0 | 1 / 2.5 | 0.4615 |
| `boosted_trees:S-roles:12h:m0.95:d360` | 1.25 | 0 / 0 | 1 / 3 | 0.5385 |

## Selected configuration

`boosted_trees:S-roles:12h:m0.95:d0`: family boosted_trees, L 720 min, m 0.95, D 0 min, k 2.25. Nominal detection delay m·L + D = 684 min (shorter when the residual already exceeded k before the onset; the measured delays are in the tables below).

### Budget: episodes per clean week, total and per target

| split | target | median | p90 | max | sum | episodes per week |
|---|---|---|---|---|---|---|
| test | **total** | 0 | 1 | 2 | 5 | w25:0 w26:0 w27:0 w28:1 w29:1 w30:2 w33:0 w34:1 w35:0 w37:0 w41:0 w42:0 |
| test | humidity | 0 | 1 | 2 | 5 | w25:0 w26:0 w27:0 w28:1 w29:1 w30:2 w33:0 w34:1 w35:0 w37:0 w41:0 w42:0 |
| test | measured_plant_temp | 0 | 0 | 0 | 0 | w25:0 w26:0 w27:0 w28:0 w29:0 w30:0 w33:0 w34:0 w35:0 w37:0 w41:0 w42:0 |
| test | temperature | 0 | 0 | 0 | 0 | w25:0 w26:0 w27:0 w28:0 w29:0 w30:0 w33:0 w34:0 w35:0 w37:0 w41:0 w42:0 |
| calibration | **total** | 0 | 0 | 2 | 2 | w0:0 w1:0 w4:0 w5:0 w6:0 w8:0 w13:0 w16:0 w18:0 w20:0 w21:2 w23:0 w24:0 |
| calibration | humidity | 0 | 0 | 0 | 0 | w0:0 w1:0 w4:0 w5:0 w6:0 w8:0 w13:0 w16:0 w18:0 w20:0 w21:0 w23:0 w24:0 |
| calibration | measured_plant_temp | 0 | 0 | 1 | 1 | w0:0 w1:0 w4:0 w5:0 w6:0 w8:0 w13:0 w16:0 w18:0 w20:0 w21:1 w23:0 w24:0 |
| calibration | temperature | 0 | 0 | 1 | 1 | w0:0 w1:0 w4:0 w5:0 w6:0 w8:0 w13:0 w16:0 w18:0 w20:0 w21:1 w23:0 w24:0 |

### Condition 2, one line per new family (test weeks)

- **decouple_temp_up** (delta_2, delta_3, delta_4): relation 0/72 [0.000, 0.051] vs rules 36/72 [0.387, 0.613]; own clean coincidence 0/72 [0.000, 0.051]; above rules False, above own coincidence False -> not met. budget of temperature: test: median 0, p90 0, max 0; calibration: median 0, p90 0, max 1
- **decouple_light_down** (light is a covariate: 0 by construction) (f_0.5, f_0.25): relation 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074]; own clean coincidence 0/48 [0.000, 0.074]; above rules False, above own coincidence False -> not met. budget of light: test: light is not a target (no episodes); calibration: light is not a target (no episodes)
- **humidity_stuck** (8h_sigma_0.1, 8h_sigma_0.3, 8h_sigma_0.5, 24h_sigma_0.1, 24h_sigma_0.3, 24h_sigma_0.5): relation 4/144 [0.011, 0.069] vs rules 62/144 [0.353, 0.512]; own clean coincidence 0/144 [0.000, 0.026]; above rules False, above own coincidence False -> not met. budget of humidity: test: median 0, p90 1, max 2; calibration: median 0, p90 0, max 0
- **humidity_offset** (+10_12h, +10_72h, -10_12h, -10_72h): relation 43/96 [0.352, 0.547] vs rules 9/96 [0.050, 0.169]; own clean coincidence 6/96 [0.029, 0.130]; above rules True, above own coincidence True -> met. budget of humidity: test: median 0, p90 1, max 2; calibration: median 0, p90 0, max 0

### The four new families (pooled over all variants)

| family | split | rules: hits (recall, Wilson 95 %) | relation: hits (recall, Wilson 95 %) | relation clean coincidence | median delay (min) |
|---|---|---|---|---|---|
| decouple_temp_up | test | 36/72 (0.5, [0.387, 0.613]) | 0/72 (0, [0.000, 0.051]) | 0/72 | – |
| decouple_temp_up | calibration | 53/78 (0.679, [0.570, 0.773]) | 0/78 (0, [0.000, 0.047]) | 0/78 | – |
| decouple_light_down | test | 0/48 (0, [0.000, 0.074]) | 0/48 (0, [0.000, 0.074]) | 0/48 | – |
| decouple_light_down | calibration | 0/52 (0, [0.000, 0.069]) | 0/52 (0, [0.000, 0.069]) | 0/52 | – |
| humidity_stuck | test | 96/192 (0.5, [0.430, 0.570]) | 6/192 (0.031, [0.014, 0.066]) | 0/192 | 885–1088 |
| humidity_stuck | calibration | 114/208 (0.548, [0.480, 0.614]) | 8/208 (0.038, [0.020, 0.074]) | 0/208 | 700–702 |
| humidity_offset | test | 9/96 (0.094, [0.050, 0.169]) | 43/96 (0.448, [0.352, 0.547]) | 6/96 | 682–1845 |
| humidity_offset | calibration | 1/104 (0.01, [0.002, 0.052]) | 55/104 (0.529, [0.434, 0.622]) | 0/104 | 678–1235 |

### The five ADR-016 A.1 families

| family | split | rules: hits (recall, Wilson 95 %) | relation: hits (recall, Wilson 95 %) | relation clean coincidence | median delay (min) |
|---|---|---|---|---|---|
| spike | test | 24/24 (1, [0.862, 1.000]) | 0/24 (0, [0.000, 0.138]) | 0/24 | – |
| spike | calibration | 26/26 (1, [0.871, 1.000]) | 0/26 (0, [0.000, 0.129]) | 0/26 | – |
| temperature_stuck | test | 22/24 (0.917, [0.742, 0.977]) | 0/24 (0, [0.000, 0.138]) | 0/24 | – |
| temperature_stuck | calibration | 22/26 (0.846, [0.665, 0.938]) | 0/26 (0, [0.000, 0.129]) | 0/26 | – |
| noise | test | 24/24 (1, [0.862, 1.000]) | 0/24 (0, [0.000, 0.138]) | 0/24 | – |
| noise | calibration | 26/26 (1, [0.871, 1.000]) | 0/26 (0, [0.000, 0.129]) | 0/26 | – |
| level_shift | test | 24/24 (1, [0.862, 1.000]) | 24/24 (1, [0.862, 1.000]) | 0/24 | 680–680 |
| level_shift | calibration | 26/26 (1, [0.871, 1.000]) | 26/26 (1, [0.871, 1.000]) | 0/26 | 680–680 |
| rh_offset | test | 1/24 (0.042, [0.007, 0.202]) | 0/24 (0, [0.000, 0.138]) | 0/24 | – |
| rh_offset | calibration | 0/26 (0, [0.000, 0.129]) | 7/26 (0.269, [0.137, 0.461]) | 0/26 | 690–690 |

The delay column is the range of the per-variant median delay, onset to first alert on the fault channel, in minutes.

## Per-family reading — informational, not the verdict (ADR-029 §9A.7)

For each new family alone, the eligible configuration with the highest (recall − clean coincidence) of that family on the calibration-week events (same tie order), and its three §6 lines on the test weeks. These are four extra looks at the test weeks without multiplicity correction; they do not replace or reopen the verdict above. `decouple_light_down` edits the light covariate, which is not a target, so its recall on the fault channel is 0 by construction.

### decouple_temp_up (informational): `boosted_trees:S-roles:1h:m0.8:d60`

Calibration: 13/78 hits, clean coincidence 0/78, recall − coincidence 0.1667.

Test weeks, informational stop-rule reading: FAIL
- budget (met): budget: episodes per clean test week in total median 0.0 (<= 1), p90 0.0 (<= 3), max 1 over 12 weeks -> met
- beats_rules (not met): beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 8/72 [0.057, 0.204] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 0/144 [0.000, 0.026] vs rules 62/144 [0.353, 0.512], own coincidence 0/144 [0.000, 0.026]; humidity_offset 12/96 [0.073, 0.206] vs rules 9/96 [0.050, 0.169], own coincidence 2/96 [0.006, 0.073] -> met by no family
- no_ablation (met): does not rest on an ablation: selected boosted_trees:S-roles:1h:m0.8:d60 (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

### decouple_light_down (informational): `ridge:S-roles:1h:m0.6:d0`

_the fault edits the light covariate, which is not a target: recall on the fault channel is 0 by construction._

Calibration: 0/52 hits, clean coincidence 0/52, recall − coincidence 0.

Test weeks, informational stop-rule reading: FAIL
- budget (met): budget: episodes per clean test week in total median 0.0 (<= 1), p90 0.0 (<= 3), max 0 over 12 weeks -> met
- beats_rules (not met): beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 0/72 [0.000, 0.051] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 0/144 [0.000, 0.026] vs rules 62/144 [0.353, 0.512], own coincidence 0/144 [0.000, 0.026]; humidity_offset 0/96 [0.000, 0.038] vs rules 9/96 [0.050, 0.169], own coincidence 0/96 [0.000, 0.038] -> met by no family
- no_ablation (met): does not rest on an ablation: selected ridge:S-roles:1h:m0.6:d0 (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

### humidity_stuck (informational): `boosted_trees:S-roles:12h:m0.95:d360`

Calibration: 16/208 hits, clean coincidence 0/208, recall − coincidence 0.0769.

Test weeks, informational stop-rule reading: PASS
- budget (met): budget: episodes per clean test week in total median 0.0 (<= 1), p90 1.0 (<= 3), max 3 over 12 weeks -> met
- beats_rules (met): beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 0/72 [0.000, 0.051] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 18/144 [0.081, 0.189] vs rules 62/144 [0.353, 0.512], own coincidence 6/144 [0.019, 0.088]; humidity_offset 37/96 [0.294, 0.485] vs rules 9/96 [0.050, 0.169], own coincidence 14/96 [0.089, 0.230] -> met by humidity_offset
- no_ablation (met): does not rest on an ablation: selected boosted_trees:S-roles:12h:m0.95:d360 (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

### humidity_offset (informational): `boosted_trees:S-roles:12h:m0.95:d0`

Calibration: 55/104 hits, clean coincidence 0/104, recall − coincidence 0.5288.

Test weeks, informational stop-rule reading: PASS
- budget (met): budget: episodes per clean test week in total median 0.0 (<= 1), p90 1.0 (<= 3), max 2 over 12 weeks -> met
- beats_rules (met): beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 0/72 [0.000, 0.051] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 4/144 [0.011, 0.069] vs rules 62/144 [0.353, 0.512], own coincidence 0/144 [0.000, 0.026]; humidity_offset 43/96 [0.352, 0.547] vs rules 9/96 [0.050, 0.169], own coincidence 6/96 [0.029, 0.130] -> met by humidity_offset
- no_ablation (met): does not rest on an ablation: selected boosted_trees:S-roles:12h:m0.95:d0 (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

## Ablations and S-interim (not read by the stop rule)

| configuration | k | eligible | test budget median / p90 / max | decouple_temp_up test hits | decouple_light_down test hits | humidity_stuck test hits | humidity_offset test hits |
|---|---|---|---|---|---|---|---|
| `boosted_trees:S-roles:12h:m0.95:d0:optimistic` | 1.75 | yes | 0 / 0 / 0 | 0/72 (coinc. 0) | 0/48 (coinc. 0) | 55/144 (coinc. 0) | 96/96 (coinc. 0) |
| `boosted_trees:S-roles:12h:m0.95:d0:target_lags` | 2.25 | yes | 0 / 0 / 0 | 0/72 (coinc. 0) | 0/48 (coinc. 0) | 0/144 (coinc. 0) | 11/96 (coinc. 0) |
| `boosted_trees:S-interim:12h:m0.95:d0` | 1.75 | yes | 1 / 1 / 2 | 0/72 (coinc. 3) | 0/48 (coinc. 0) | 18/144 (coinc. 3) | 42/96 (coinc. 14) |

## RR-4 beside RR-8

RR-4: `boosted_trees:S-roles:1h`, k 4.5, commit `5d84ef12ceb5c9ba3fc1e3a6f51ab961c9ba252e`, verdict fail (`tests/research/results/relation_spike.json`). RR-8: `boosted_trees:S-roles:12h:m0.95:d0`, k 2.25.

| figure | split | RR-4 | RR-8 |
|---|---|---|---|
| budget median / p90 / max | test | 1 / 6.7 / 8 | 0 / 1 / 2 |
| budget median / p90 / max | calibration | 0 / 3 / 3 | 0 / 0 / 2 |
| decouple_temp_up hits / clean coincidence | test | 46/72 / 0 | 0/72 / 0 |
| decouple_temp_up hits / clean coincidence | calibration | 65/78 / 0 | 0/78 / 0 |
| decouple_light_down hits / clean coincidence | test | 0/48 / 0 | 0/48 / 0 |
| decouple_light_down hits / clean coincidence | calibration | 0/52 / 0 | 0/52 / 0 |
| humidity_stuck hits / clean coincidence | test | 43/144 / 24 | 4/144 / 0 |
| humidity_stuck hits / clean coincidence | calibration | 36/156 / 3 | 6/156 / 0 |
| humidity_offset hits / clean coincidence | test | 60/96 / 24 | 43/96 / 6 |
| humidity_offset hits / clean coincidence | calibration | 47/104 / 4 | 55/104 / 0 |

`humidity_stuck` counts are the jitter variants (the stop rule's pool).

