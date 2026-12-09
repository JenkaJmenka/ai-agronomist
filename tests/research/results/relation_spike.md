# Relation-residual spike on tenant_1 (ADR-029 §2.5, §3, §6; RR-4)

## Verdict (ADR-029 §6)

**Stop rule: FAIL** — configuration `boosted_trees:S-roles:1h`, read on the test weeks; k, family and L fixed on the calibration weeks.

- **budget: fail.** budget: episodes per clean test week in total median 1.0 (<= 1), p90 6.700000000000001 (<= 3), max 8 over 12 weeks -> not met
- **beats_rules: pass.** beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound and above its own clean coincidence's upper bound): decouple_temp_up 46/72 [0.524, 0.740] vs rules 36/72 [0.387, 0.613], own coincidence 0/72 [0.000, 0.051]; decouple_light_down 0/48 [0.000, 0.074] vs rules 0/48 [0.000, 0.074], own coincidence 0/48 [0.000, 0.074]; humidity_stuck 43/144 [0.230, 0.378] vs rules 62/144 [0.353, 0.512], own coincidence 24/144 [0.115, 0.236]; humidity_offset 60/96 [0.525, 0.715] vs rules 9/96 [0.050, 0.169], own coincidence 24/96 [0.174, 0.345] -> met by humidity_offset
- **no_ablation: pass.** does not rest on an ablation: selected boosted_trees:S-roles:1h (channel set S-roles, humidity deficit as predictor False, target lags False, ablation None); the optimistic and target-lag runs are not read -> met

ADR-029 §6: if the relation layer fails, the spike ends; no shadow wiring is planned.

## Run

- Commit of the run: `5d84ef12ceb5c9ba3fc1e3a6f51ab961c9ba252e`; tracked changes at run: False; started 2026-12-09T15:49:21+00:00; duration 1478.6 s; single-threaded.
- Corpus: tenant year, 105121 rows, sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`. Read in place, never copied.
- Weeks: calibration [0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24]; test [25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42].
- Scoring: each calibration week is scored by the model fitted on the other 12 calibration weeks (out of sample); test and other weeks by the model fitted on all 13; one scale and one k per configuration. Scale (MAD per hour of day) and k (smallest of the grid that meets median ≤ 1 and p90 ≤ 3 episodes per week) come from the leave-one-week-out clean residuals of the calibration weeks.
- A recall near its clean coincidence is not a detection. Decisions read the test weeks; calibration weeks are shown beside them.
- `decouple_light_down` edits light, which is a covariate and never a target: the relation layer cannot alert on the light channel, so its recall on that family (alert on a fault channel) is 0 by construction; its any-channel hits are shown beside it.

Rules: `tests/research/results/baseline_rules.json` (detector `rules_upload`, commit `432ee570577152d32b23354efd1f7b5181860b46`).

## Selection (calibration weeks only)

Rule: highest sum over the four new families of (recall - clean coincidence rate), pooled over each family's variants, on the calibration-week events of S-roles; ties to the first in family order ridge, boosted_trees, then shorter L.

| configuration | k | decouple_temp_up: recall − coincidence | decouple_light_down: recall − coincidence | humidity_stuck: recall − coincidence | humidity_offset: recall − coincidence | score |
|---|---|---|---|---|---|---|
| `ridge:S-roles:1h` | 3.5 | 58/78 − 0/78 = 0.744 | 0/52 − 0/52 = 0.000 | 35/208 − 16/208 = 0.091 | 64/104 − 8/104 = 0.538 | 1.373 |
| `ridge:S-roles:3h` | 2.75 | 44/78 − 3/78 = 0.526 | 0/52 − 0/52 = 0.000 | 44/208 − 8/208 = 0.173 | 73/104 − 6/104 = 0.644 | 1.343 |
| `ridge:S-roles:6h` | 1.75 | 3/78 − 3/78 = 0.000 | 0/52 − 0/52 = 0.000 | 84/208 − 16/208 = 0.327 | 87/104 − 16/104 = 0.683 | 1.010 |
| `boosted_trees:S-roles:1h` **selected** | 4.5 | 65/78 − 0/78 = 0.833 | 0/52 − 0/52 = 0.000 | 48/208 − 4/208 = 0.212 | 47/104 − 4/104 = 0.413 | 1.458 |
| `boosted_trees:S-roles:3h` | 3.25 | 39/78 − 0/78 = 0.500 | 0/52 − 0/52 = 0.000 | 62/208 − 0/208 = 0.298 | 72/104 − 6/104 = 0.635 | 1.433 |
| `boosted_trees:S-roles:6h` | 1.5 | 4/78 − 3/78 = 0.013 | 0/52 − 0/52 = 0.000 | 100/208 − 48/208 = 0.250 | 98/104 − 28/104 = 0.673 | 0.936 |

## Selected configuration `boosted_trees:S-roles:1h`: rules and relation layer side by side

### The four new families, pooled as the stop rule pools them

| family | variants | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence |
|---|---|---|---|---|---|---|
| decouple_temp_up | delta_2, delta_3, delta_4 | test | 36/72 (50 %, 39–61 %) | 0/72 (0 %, 0–5 %) | 46/72 (64 %, 52–74 %) | 0/72 (0 %, 0–5 %) |
| decouple_light_down | f_0.5, f_0.25 | test | 0/48 (0 %, 0–7 %) | 0/48 (0 %, 0–7 %) | 0/48 (0 %, 0–7 %) | 0/48 (0 %, 0–7 %) |
| humidity_stuck | 8h_sigma_0.1, 8h_sigma_0.3, 8h_sigma_0.5, 24h_sigma_0.1, 24h_sigma_0.3, 24h_sigma_0.5 | test | 62/144 (43 %, 35–51 %) | 0/144 (0 %, 0–3 %) | 43/144 (30 %, 23–38 %) | 24/144 (17 %, 11–24 %) |
| humidity_offset | +10_12h, +10_72h, -10_12h, -10_72h | test | 9/96 (9 %, 5–17 %) | 2/96 (2 %, 1–7 %) | 60/96 (62 %, 53–72 %) | 24/96 (25 %, 17–35 %) |
| decouple_temp_up | delta_2, delta_3, delta_4 | calibration | 53/78 (68 %, 57–77 %) | 0/78 (0 %, 0–5 %) | 65/78 (83 %, 74–90 %) | 0/78 (0 %, 0–5 %) |
| decouple_light_down | f_0.5, f_0.25 | calibration | 0/52 (0 %, 0–7 %) | 0/52 (0 %, 0–7 %) | 0/52 (0 %, 0–7 %) | 0/52 (0 %, 0–7 %) |
| humidity_stuck | 8h_sigma_0.1, 8h_sigma_0.3, 8h_sigma_0.5, 24h_sigma_0.1, 24h_sigma_0.3, 24h_sigma_0.5 | calibration | 76/156 (49 %, 41–56 %) | 0/156 (0 %, 0–2 %) | 36/156 (23 %, 17–30 %) | 3/156 (2 %, 1–6 %) |
| humidity_offset | +10_12h, +10_72h, -10_12h, -10_72h | calibration | 1/104 (1 %, 0–5 %) | 0/104 (0 %, 0–4 %) | 47/104 (45 %, 36–55 %) | 4/104 (4 %, 2–9 %) |

### Per family and variant (test weeks, then calibration weeks)

#### decouple_temp_up

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| delta_2 | test | 2/24 (8 %, 2–26 %) | 0/24 (0 %, 0–14 %) | 5/24 (21 %, 9–40 %) | 0/24 (0 %, 0–14 %) | 6 / 1 | 192.5 / 175 |
| delta_3 | test | 16/24 (67 %, 47–82 %) | 0/24 (0 %, 0–14 %) | 20/24 (83 %, 64–93 %) | 0/24 (0 %, 0–14 %) | 21 / 1 | 245 / 165 |
| delta_4 | test | 18/24 (75 %, 55–88 %) | 0/24 (0 %, 0–14 %) | 21/24 (88 %, 69–96 %) | 0/24 (0 %, 0–14 %) | 22 / 1 | 240 / 150 |
| delta_2 | calibration | 5/26 (19 %, 9–38 %) | 0/26 (0 %, 0–13 %) | 13/26 (50 %, 32–68 %) | 0/26 (0 %, 0–13 %) | 13 / 1 | 245 / 185 |
| delta_3 | calibration | 24/26 (92 %, 76–98 %) | 0/26 (0 %, 0–13 %) | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 26 / 1 | 245 / 165 |
| delta_4 | calibration | 24/26 (92 %, 76–98 %) | 0/26 (0 %, 0–13 %) | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 26 / 1 | 240 / 145 |

#### decouple_light_down

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| f_0.5 | test | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 2 / 0 | — / — |
| f_0.25 | test | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 3 / 0 | — / — |
| f_0.5 | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 2 / 1 | — / — |
| f_0.25 | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 3 / 1 | — / — |

#### humidity_stuck

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| 8h_sigma_0 | test | 17/24 (71 %, 51–85 %) | 0/24 (0 %, 0–14 %) | 7/24 (29 %, 15–49 %) | 2/24 (8 %, 2–26 %) | 7 / 2 | 0 / 360 |
| 8h_sigma_0.1 | test | 2/24 (8 %, 2–26 %) | 0/24 (0 %, 0–14 %) | 6/24 (25 %, 12–45 %) | 2/24 (8 %, 2–26 %) | 6 / 2 | 487.5 / 365 |
| 8h_sigma_0.3 | test | 2/24 (8 %, 2–26 %) | 0/24 (0 %, 0–14 %) | 6/24 (25 %, 12–45 %) | 2/24 (8 %, 2–26 %) | 6 / 2 | 487.5 / 365 |
| 8h_sigma_0.5 | test | 2/24 (8 %, 2–26 %) | 0/24 (0 %, 0–14 %) | 6/24 (25 %, 12–45 %) | 2/24 (8 %, 2–26 %) | 6 / 2 | 487.5 / 365 |
| 24h_sigma_0 | test | 17/24 (71 %, 51–85 %) | 0/24 (0 %, 0–14 %) | 10/24 (42 %, 24–61 %) | 6/24 (25 %, 12–45 %) | 10 / 6 | 0 / 387.5 |
| 24h_sigma_0.1 | test | 21/24 (88 %, 69–96 %) | 0/24 (0 %, 0–14 %) | 8/24 (33 %, 18–53 %) | 6/24 (25 %, 12–45 %) | 8 / 6 | 1450 / 387.5 |
| 24h_sigma_0.3 | test | 19/24 (79 %, 60–91 %) | 0/24 (0 %, 0–14 %) | 8/24 (33 %, 18–53 %) | 6/24 (25 %, 12–45 %) | 8 / 6 | 1450 / 387.5 |
| 24h_sigma_0.5 | test | 16/24 (67 %, 47–82 %) | 0/24 (0 %, 0–14 %) | 9/24 (38 %, 21–57 %) | 6/24 (25 %, 12–45 %) | 9 / 6 | 1450 / 405 |
| 8h_sigma_0 | calibration | 19/26 (73 %, 54–86 %) | 0/26 (0 %, 0–13 %) | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 4 / 1 | 0 / 165 |
| 8h_sigma_0.1 | calibration | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 4 / 1 | 485 / 170 |
| 8h_sigma_0.3 | calibration | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 4 / 1 | 485 / 170 |
| 8h_sigma_0.5 | calibration | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 3/26 (12 %, 4–29 %) | 0/26 (0 %, 0–13 %) | 4 / 1 | 485 / 170 |
| 24h_sigma_0 | calibration | 19/26 (73 %, 54–86 %) | 0/26 (0 %, 0–13 %) | 9/26 (35 %, 19–54 %) | 1/26 (4 %, 1–19 %) | 10 / 2 | 0 / 540 |
| 24h_sigma_0.1 | calibration | 25/26 (96 %, 81–99 %) | 0/26 (0 %, 0–13 %) | 9/26 (35 %, 19–54 %) | 1/26 (4 %, 1–19 %) | 10 / 2 | 1450 / 540 |
| 24h_sigma_0.3 | calibration | 23/26 (88 %, 71–96 %) | 0/26 (0 %, 0–13 %) | 9/26 (35 %, 19–54 %) | 1/26 (4 %, 1–19 %) | 10 / 2 | 1450 / 540 |
| 24h_sigma_0.5 | calibration | 19/26 (73 %, 54–86 %) | 0/26 (0 %, 0–13 %) | 9/26 (35 %, 19–54 %) | 1/26 (4 %, 1–19 %) | 10 / 2 | 1450 / 550 |

#### humidity_offset

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| +10_12h | test | 1/24 (4 %, 1–20 %) | 0/24 (0 %, 0–14 %) | 18/24 (75 %, 55–88 %) | 3/24 (12 %, 4–31 %) | 18 / 3 | 75 / 255 |
| +10_72h | test | 5/24 (21 %, 9–40 %) | 1/24 (4 %, 1–20 %) | 24/24 (100 %, 86–100 %) | 9/24 (38 %, 21–57 %) | 24 / 9 | 2075 / 335 |
| -10_12h | test | 1/24 (4 %, 1–20 %) | 0/24 (0 %, 0–14 %) | 3/24 (12 %, 4–31 %) | 3/24 (12 %, 4–31 %) | 3 / 3 | 70 / 245 |
| -10_72h | test | 2/24 (8 %, 2–26 %) | 1/24 (4 %, 1–20 %) | 15/24 (62 %, 43–79 %) | 9/24 (38 %, 21–57 %) | 16 / 9 | 1157.5 / 1665 |
| +10_12h | calibration | 1/26 (4 %, 1–19 %) | 0/26 (0 %, 0–13 %) | 6/26 (23 %, 11–42 %) | 0/26 (0 %, 0–13 %) | 8 / 2 | 10 / 247.5 |
| +10_72h | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 17/26 (65 %, 46–81 %) | 2/26 (8 %, 2–24 %) | 17 / 4 | — / 1230 |
| -10_12h | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 7/26 (27 %, 14–46 %) | 0/26 (0 %, 0–13 %) | 9 / 2 | — / 185 |
| -10_72h | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 17/26 (65 %, 46–81 %) | 2/26 (8 %, 2–24 %) | 19 / 4 | — / 830 |

#### spike

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| default | test | 24/24 (100 %, 86–100 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0 / 0 | 0 / — |
| default | calibration | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0 / 0 | 0 / — |

#### temperature_stuck

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| default | test | 22/24 (92 %, 74–98 %) | 0/24 (0 %, 0–14 %) | 23/24 (96 %, 80–99 %) | 0/24 (0 %, 0–14 %) | 23 / 2 | 0 / 245 |
| default | calibration | 22/26 (85 %, 66–94 %) | 0/26 (0 %, 0–13 %) | 23/26 (88 %, 71–96 %) | 0/26 (0 %, 0–13 %) | 23 / 1 | 0 / 185 |

#### noise

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| default | test | 24/24 (100 %, 86–100 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0/24 (0 %, 0–14 %) | 0 / 0 | 22.5 / — |
| default | calibration | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 0 / 0 | 17.5 / — |

#### level_shift

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| default | test | 24/24 (100 %, 86–100 %) | 0/24 (0 %, 0–14 %) | 24/24 (100 %, 86–100 %) | 0/24 (0 %, 0–14 %) | 24 / 3 | 5 / 45 |
| default | calibration | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 26/26 (100 %, 87–100 %) | 0/26 (0 %, 0–13 %) | 26 / 2 | 5 / 45 |

#### rh_offset

| variant | split | rules: hits (recall, Wilson 95 %) | rules: clean coincidence | relation: hits (recall, Wilson 95 %) | relation: clean coincidence | relation any-channel hits / clean | median delay min (rules / relation) |
|---|---|---|---|---|---|---|---|
| default | test | 1/24 (4 %, 1–20 %) | 0/24 (0 %, 0–14 %) | 3/24 (12 %, 4–31 %) | 3/24 (12 %, 4–31 %) | 3 / 3 | 70 / 245 |
| default | calibration | 0/26 (0 %, 0–13 %) | 0/26 (0 %, 0–13 %) | 7/26 (27 %, 14–46 %) | 0/26 (0 %, 0–13 %) | 9 / 2 | — / 185 |

### Budget (clean run, episodes per clean week by episode start)

| split | scope | weeks | median | p90 | max | sum |
|---|---|---|---|---|---|---|
| test | **total** | 12 | 1 | 6.7 | 8 | 24 |
| test | humidity | 12 | 1 | 5.8 | 7 | 22 |
| test | measured_plant_temp | 12 | 0 | 0 | 0 | 0 |
| test | temperature | 12 | 0 | 0 | 2 | 2 |
| calibration | **total** | 13 | 0 | 3 | 3 | 11 |
| calibration | humidity | 13 | 0 | 1 | 2 | 4 |
| calibration | measured_plant_temp | 13 | 0 | 1 | 2 | 4 |
| calibration | temperature | 13 | 0 | 0.8 | 2 | 3 |

Test weeks, episodes per week: w25 2, w26 1, w27 1, w28 7, w29 8, w30 4, w33 0, w34 1, w35 0, w37 0, w41 0, w42 0

Calibration weeks as `calibrate_k` counts them (out-of-fold residuals, each week alone): w0 0, w1 0, w4 0, w5 0, w6 0, w8 0, w13 3, w16 0, w18 2, w20 3, w21 3, w23 0, w24 0

### Response test (stuck / offset / undefined / other)

Verdict of the response test over the window ending at the event's first alert on a fault channel (hit events only), and over every alert sample inside the hit windows of all events (any target). A window whose prediction did not move above the clean noise floor reads `undefined`.

| family | split | hits | hit verdicts stuck/offset/undefined/other | alert windows | alert-window verdicts stuck/offset/undefined/other | undefined share |
|---|---|---|---|---|---|---|
| spike | test | 0/24 | 0/0/0/0 | 0 | 0/0/0/0 | — |
| spike | calibration | 0/26 | 0/0/0/0 | 0 | 0/0/0/0 | — |
| temperature_stuck | test | 23/24 | 0/0/23/0 | 1788 | 0/0/1788/0 | 100 % |
| temperature_stuck | calibration | 23/26 | 0/0/23/0 | 2055 | 1/0/2054/0 | 100 % |
| noise | test | 0/24 | 0/0/0/0 | 0 | 0/0/0/0 | — |
| noise | calibration | 0/26 | 0/0/0/0 | 0 | 0/0/0/0 | — |
| level_shift | test | 24/24 | 0/0/24/0 | 3639 | 0/2/3637/0 | 100 % |
| level_shift | calibration | 26/26 | 0/0/26/0 | 4704 | 0/92/4602/10 | 98 % |
| rh_offset | test | 3/24 | 0/0/3/0 | 13 | 0/0/13/0 | 100 % |
| rh_offset | calibration | 7/26 | 0/0/7/0 | 219 | 0/0/219/0 | 100 % |
| decouple_temp_up | test | 46/72 | 0/0/46/0 | 767 | 0/0/767/0 | 100 % |
| decouple_temp_up | calibration | 65/78 | 0/1/64/0 | 1158 | 0/139/984/35 | 85 % |
| decouple_light_down | test | 0/48 | 0/0/0/0 | 21 | 0/0/21/0 | 100 % |
| decouple_light_down | calibration | 0/52 | 0/0/0/0 | 106 | 0/0/106/0 | 100 % |
| humidity_stuck | test | 60/192 | 0/0/60/0 | 2196 | 0/0/2196/0 | 100 % |
| humidity_stuck | calibration | 48/208 | 0/0/48/0 | 2449 | 0/0/2449/0 | 100 % |
| humidity_offset | test | 60/96 | 0/0/60/0 | 6558 | 0/0/6558/0 | 100 % |
| humidity_offset | calibration | 47/104 | 0/0/47/0 | 2299 | 0/0/2299/0 | 100 % |

Clean run, all alert samples of the split's weeks:

- test: 510 alert windows (stuck 0, offset 0, undefined 510, other 0); undefined share 100 %
- calibration: 429 alert windows (stuck 0, offset 0, undefined 429, other 0); undefined share 100 %

### Which targets alert per event

Targets with at least one alert in the event's hit window, counted per event (`none`: no target alerts).

| family | split | target sets (events) |
|---|---|---|
| spike | test | none 24 |
| spike | calibration | none 26 |
| temperature_stuck | test | measured_plant_temp+temperature 17, temperature 3, humidity+temperature 2, humidity+measured_plant_temp+temperature 1, none 1 |
| temperature_stuck | calibration | measured_plant_temp+temperature 20, none 3, temperature 3 |
| noise | test | none 24 |
| noise | calibration | none 26 |
| level_shift | test | measured_plant_temp+temperature 17, temperature 5, humidity+temperature 2 |
| level_shift | calibration | measured_plant_temp+temperature 24, temperature 2 |
| rh_offset | test | none 21, humidity 3 |
| rh_offset | calibration | none 17, humidity 6, measured_plant_temp 2, humidity+measured_plant_temp 1 |
| decouple_temp_up | test | temperature 39, none 23, measured_plant_temp+temperature 7, humidity 3 |
| decouple_temp_up | calibration | temperature 55, none 13, measured_plant_temp+temperature 10 |
| decouple_light_down | test | none 43, measured_plant_temp 5 |
| decouple_light_down | calibration | none 47, humidity 2, measured_plant_temp 2, humidity+measured_plant_temp 1 |
| humidity_stuck | test | none 132, humidity 60 |
| humidity_stuck | calibration | none 152, humidity 44, measured_plant_temp 8, humidity+measured_plant_temp 4 |
| humidity_offset | test | humidity 55, none 35, humidity+temperature 5, temperature 1 |
| humidity_offset | calibration | none 51, humidity 39, humidity+measured_plant_temp 6, measured_plant_temp 6, humidity+temperature 2 |

### Model settings

- target `temperature`: predictors humidity, measured_pipe_1_temp, measured_pipe_2_temp, measured_plant_temp; covariates calculated_heating_temp, light, measured_leeward_vent_2, measured_screen_1, outdoor_temp, rain, wind_speed
- target `humidity`: predictors measured_pipe_1_temp, measured_pipe_2_temp, measured_plant_temp, temperature; covariates calculated_heating_temp, light, measured_leeward_vent_2, measured_screen_1, outdoor_temp, rain, wind_speed
- target `measured_plant_temp`: predictors humidity, measured_hd, measured_pipe_1_temp, measured_pipe_2_temp, temperature; covariates calculated_heating_temp, light, measured_leeward_vent_2, measured_screen_1, outdoor_temp, rain, wind_speed
- lags (min): [5, 15, 30, 60]; window share m = 0.8; k = 4.5
- boosted trees: {'max_iter': 200, 'learning_rate': 0.1, 'early_stopping': False, 'random_state': 0}

## All S-roles configurations

Pooled over each family's variants (all variants). Test figures are shown for information only; selection read the calibration columns.

| configuration | k | budget test (median / p90 / max) | budget calibration | decouple_temp_up test: hits / clean | decouple_temp_up calib.: hits / clean | decouple_light_down test: hits / clean | decouple_light_down calib.: hits / clean | humidity_stuck test: hits / clean | humidity_stuck calib.: hits / clean | humidity_offset test: hits / clean | humidity_offset calib.: hits / clean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `ridge:S-roles:1h` | 3.5 | 4 / 6.8 / 11 | 0 / 3 / 11 | 49 / 9 of 72 | 58 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 52 / 16 of 192 | 35 / 16 of 208 | 70 / 18 of 96 | 64 / 8 of 104 |
| `ridge:S-roles:3h` | 2.75 | 2.5 / 7.7 / 9 | 0 / 2.8 / 11 | 33 / 3 of 72 | 44 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 40 / 16 of 192 | 44 / 8 of 208 | 68 / 16 of 96 | 73 / 6 of 104 |
| `ridge:S-roles:6h` | 1.75 | 4 / 7.8 / 10 | 0 / 3.8 / 9 | 6 / 6 of 72 | 3 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 73 / 40 of 192 | 84 / 16 of 208 | 79 / 36 of 96 | 87 / 16 of 104 |
| `boosted_trees:S-roles:1h` | 4.5 | 1 / 6.7 / 8 | 0 / 3 / 3 | 46 / 0 of 72 | 65 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 60 / 32 of 192 | 48 / 4 of 208 | 60 / 24 of 96 | 47 / 4 of 104 |
| `boosted_trees:S-roles:3h` | 3.25 | 1 / 5 / 8 | 0 / 2 / 3 | 26 / 0 of 72 | 39 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 80 / 40 of 192 | 62 / 0 of 208 | 69 / 34 of 96 | 72 / 6 of 104 |
| `boosted_trees:S-roles:6h` | 1.5 | 4.5 / 10 / 11 | 1 / 3 / 10 | 10 / 9 of 72 | 4 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 127 / 108 of 192 | 100 / 48 of 208 | 85 / 66 of 96 | 98 / 28 of 104 |

## Ablations (S-roles, selected family and L)

`optimistic`: the humidity deficit (derived from T and RH) allowed as a predictor of T and RH. `target_lags`: the target's own past (5–60 min) as an input. Neither is read by the stop rule.

| configuration | k | budget test (median / p90 / max) | budget calibration | decouple_temp_up test: hits / clean | decouple_temp_up calib.: hits / clean | decouple_light_down test: hits / clean | decouple_light_down calib.: hits / clean | humidity_stuck test: hits / clean | humidity_stuck calib.: hits / clean | humidity_offset test: hits / clean | humidity_offset calib.: hits / clean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `boosted_trees:S-roles:1h` | 4.5 | 1 / 6.7 / 8 | 0 / 3 / 3 | 46 / 0 of 72 | 65 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 60 / 32 of 192 | 48 / 4 of 208 | 60 / 24 of 96 | 47 / 4 of 104 |
| `boosted_trees:S-roles:1h:optimistic` | 7.5 | 0 / 0 / 3 | 0 / 2.6 / 4 | 22 / 0 of 72 | 38 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 184 / 0 of 192 | 196 / 0 of 208 | 96 / 4 of 96 | 104 / 6 of 104 |
| `boosted_trees:S-roles:1h:target_lags` | 3.5 | 0 / 1 / 6 | 0 / 3 / 8 | 41 / 9 of 72 | 45 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 0 / 0 of 192 | 0 / 20 of 208 | 50 / 8 of 96 | 32 / 12 of 104 |

Response test, `boosted_trees:S-roles:1h:optimistic` (test weeks): 

- decouple_temp_up: hit verdicts stuck 0, offset 0, undefined 22, other 0; undefined share of alert windows 84 %
- decouple_light_down: hit verdicts stuck 0, offset 0, undefined 0, other 0; undefined share of alert windows 0 %
- humidity_stuck: hit verdicts stuck 16, offset 0, undefined 168, other 0; undefined share of alert windows 94 %
- humidity_offset: hit verdicts stuck 0, offset 4, undefined 82, other 10; undefined share of alert windows 75 %

Response test, `boosted_trees:S-roles:1h:target_lags` (test weeks): 

- decouple_temp_up: hit verdicts stuck 0, offset 10, undefined 30, other 1; undefined share of alert windows 90 %
- decouple_light_down: hit verdicts stuck 0, offset 0, undefined 0, other 0; undefined share of alert windows 98 %
- humidity_stuck: hit verdicts stuck 0, offset 0, undefined 0, other 0; undefined share of alert windows 90 %
- humidity_offset: hit verdicts stuck 0, offset 3, undefined 47, other 0; undefined share of alert windows 100 %

## S-interim (the product's interim role map)

Targets T and RH; outdoor temperature and wind as covariates; no light, so `decouple_temp_up` relations through light are not available here.

| configuration | k | budget test (median / p90 / max) | budget calibration | decouple_temp_up test: hits / clean | decouple_temp_up calib.: hits / clean | decouple_light_down test: hits / clean | decouple_light_down calib.: hits / clean | humidity_stuck test: hits / clean | humidity_stuck calib.: hits / clean | humidity_offset test: hits / clean | humidity_offset calib.: hits / clean |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `ridge:S-interim:1h` | 3.5 | 2 / 6.9 / 7 | 0 / 2.8 / 9 | 7 / 12 of 72 | 3 / 6 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 20 / 16 of 192 | 24 / 4 of 208 | 63 / 20 of 96 | 64 / 4 of 104 |
| `ridge:S-interim:3h` | 3 | 1 / 5.8 / 8 | 0 / 1.8 / 6 | 11 / 12 of 72 | 3 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 13 / 4 of 192 | 24 / 4 of 208 | 60 / 14 of 96 | 60 / 4 of 104 |
| `ridge:S-interim:6h` | 2.25 | 2.5 / 5.8 / 8 | 0 / 2 / 7 | 10 / 12 of 72 | 3 / 6 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 20 / 20 of 192 | 36 / 4 of 208 | 66 / 20 of 96 | 64 / 6 of 104 |
| `boosted_trees:S-interim:1h` | 4.25 | 2 / 3.9 / 8 | 0 / 3 / 8 | 6 / 6 of 72 | 3 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 64 / 28 of 192 | 36 / 0 of 208 | 58 / 28 of 96 | 48 / 4 of 104 |
| `boosted_trees:S-interim:3h` | 3.5 | 1 / 3 / 7 | 0 / 2 / 5 | 0 / 3 of 72 | 1 / 0 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 60 / 24 of 192 | 32 / 0 of 208 | 58 / 24 of 96 | 58 / 6 of 104 |
| `boosted_trees:S-interim:6h` | 2.25 | 2 / 4.9 / 6 | 0 / 3 / 4 | 2 / 6 of 72 | 3 / 3 of 78 | 0 / 0 of 48 | 0 / 0 of 52 | 68 / 44 of 192 | 40 / 4 of 208 | 64 / 36 of 96 | 77 / 8 of 104 |

## Families of ADR-016 A.1 for every configuration (test weeks)

| configuration | spike: hits / clean | temperature_stuck: hits / clean | noise: hits / clean | level_shift: hits / clean | rh_offset: hits / clean |
|---|---|---|---|---|---|
| `ridge:S-roles:1h` | 2 / 2 of 24 | 22 / 5 of 24 | 2 / 3 of 24 | 24 / 7 of 24 | 7 / 2 of 24 |
| `ridge:S-roles:3h` | 1 / 1 of 24 | 21 / 4 of 24 | 3 / 3 of 24 | 24 / 5 of 24 | 7 / 1 of 24 |
| `ridge:S-roles:6h` | 2 / 2 of 24 | 18 / 6 of 24 | 5 / 5 of 24 | 24 / 7 of 24 | 13 / 5 of 24 |
| `boosted_trees:S-roles:1h` | 0 / 0 of 24 | 23 / 0 of 24 | 0 / 0 of 24 | 24 / 0 of 24 | 3 / 3 of 24 |
| `boosted_trees:S-roles:3h` | 0 / 0 of 24 | 22 / 0 of 24 | 0 / 0 of 24 | 24 / 0 of 24 | 4 / 3 of 24 |
| `boosted_trees:S-roles:6h` | 0 / 0 of 24 | 22 / 2 of 24 | 0 / 1 of 24 | 24 / 2 of 24 | 13 / 12 of 24 |
| `ridge:S-interim:1h` | 3 / 3 of 24 | 17 / 6 of 24 | 4 / 4 of 24 | 12 / 8 of 24 | 5 / 2 of 24 |
| `ridge:S-interim:3h` | 1 / 1 of 24 | 13 / 4 of 24 | 3 / 4 of 24 | 11 / 5 of 24 | 5 / 0 of 24 |
| `ridge:S-interim:6h` | 1 / 1 of 24 | 12 / 5 of 24 | 3 / 3 of 24 | 9 / 6 of 24 | 7 / 2 of 24 |
| `boosted_trees:S-interim:1h` | 0 / 0 of 24 | 13 / 1 of 24 | 1 / 1 of 24 | 9 / 2 of 24 | 2 / 3 of 24 |
| `boosted_trees:S-interim:3h` | 0 / 0 of 24 | 12 / 2 of 24 | 0 / 0 of 24 | 9 / 2 of 24 | 3 / 2 of 24 |
| `boosted_trees:S-interim:6h` | 0 / 0 of 24 | 12 / 3 of 24 | 1 / 1 of 24 | 10 / 3 of 24 | 5 / 4 of 24 |
| `boosted_trees:S-roles:1h:optimistic` | 0 / 0 of 24 | 20 / 0 of 24 | 0 / 0 of 24 | 23 / 0 of 24 | 24 / 0 of 24 |
| `boosted_trees:S-roles:1h:target_lags` | 0 / 0 of 24 | 13 / 2 of 24 | 21 / 0 of 24 | 22 / 2 of 24 | 1 / 0 of 24 |
