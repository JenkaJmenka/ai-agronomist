# LSTM-VAE recall on the injection harness (ADR-029 §5, arms A and B, RR-6)

- **Arm A is a STAND-IN, not the production artifact.** The activated model `shadow/cold_start/tenant_1/gh_A/20261129T205306Z` could not be reached (no `RR_ACTIVE_CHECKPOINT`); arm A is a local retrain with the production function `train_shadow_model` (`src/models/shadow_retrain.py:460`) on the tenant year, default objective (`legacy`), seeds 0, 1, 2. Every arm-A figure below is: *stand-in, not the production artifact*.
- **Arm B:** the same training with `VAE_OBJECTIVE=elbo_sum`, seeds 0, 1, 2; each training in its own process.
- **Training data:** production cold-start training sees the whole year, **test weeks included**. The models have seen the clean test weeks; the injected faults they have not. The threshold is chosen on the clean calibration weeks only.
- **Channel:** the LSTM score belongs to a window, not a channel. **An LSTM hit is counted on any channel** (an alert anywhere in `[onset, end + 60 min]`, RR-1's any-channel hit). The rules are shown with their channel hits and, after the slash, their any-channel hits.
- Score: per-window reconstruction MSE (the upload and live score), stride-1 windows of 20 samples of temperature, humidity, co2, light from the `CSVAdapter` frame, normalised with each checkpoint's stored ranges; an alert at the window's last timestamp when the score is at or above the threshold.
- Threshold: the smallest level that keeps the budget (median ≤ 1, p90 ≤ 3 episodes per clean calibration week) at that level and at every level above it. (The lowest level alerts on every window, one unbroken episode per week, and would meet the budget trivially.)
- Run: commit `8af7340e918f3e2d5d0202f4c01c286b92d35c8c` (2026-12-09T15:16:24+00:00); tracked changes at run: False; started 2026-12-09T15:16:28+00:00; 647.9 s. Corpus: tenant year, 105121 rows, sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`, read in place. Injection seed 0 (as the rules baseline). Checkpoints stayed outside the repository.

A recall near its clean coincidence is not a detection (ADR-016 A.1). Decisions read the test weeks.

## Models: source, training settings (read from each checkpoint), latent

| arm | seed | source | objective | loss reduction | epochs | grad clip | train seq. | KL total (nats) | active units KL / var(mu) | shuffled-mu gap | KL per latent dim |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | seed0 | stand-in | legacy | mean | 10 | 0.0 | 5000 | 5.2e-05 | 0 / 0 | 0.00011 | 3.3e-06, 2.7e-06, 1.3e-05, 6.7e-06, 1.6e-06, 6.2e-07, 8.6e-06, 1.6e-05 |
| A | seed1 | stand-in | legacy | mean | 10 | 0.0 | 5000 | 5.35e-05 | 0 / 0 | 4.8e-05 | 1.6e-06, 1.5e-05, 7.2e-06, 5.7e-06, 6.4e-06, 7.9e-06, 2.9e-06, 6.7e-06 |
| A | seed2 | stand-in | legacy | mean | 10 | 0.0 | 5000 | 5.02e-05 | 0 / 0 | 1.9e-05 | 1e-05, 2.9e-06, 2.9e-06, 1.3e-05, 3.4e-06, 1.1e-06, 9.9e-06, 6.7e-06 |
| B | seed0 | retrain | elbo_sum | sum | 30 | 1.0 | 5000 | 2.04 | 1 / 1 | 7.2 | 0.00036, 0.00054, 0.0013, 0.00018, 0.0015, 0.00063, 2, 0.0021 |
| B | seed1 | retrain | elbo_sum | sum | 30 | 1.0 | 5000 | 1.73 | 3 / 3 | 4.8 | 0.0019, 0.0015, 0.00087, 0.0047, 0.011, 0.011, 1.7, 0.0042 |
| B | seed2 | retrain | elbo_sum | sum | 30 | 1.0 | 5000 | 1.94 | 2 / 2 | 6.9 | 0.071, 0.00062, 1.9, 0.00063, 0.0029, 0.0013, 0.0006, 0.0016 |

KL and active units on the exact training windows, as `tests/models/test_vae_collapse_fix.py` measures them (active: KL > 0.01 nats; var(mu) > 0.01). Shuffled-mu gap: relative rise of the reconstruction error when each window gets another window's mu (≈ 0: the decoder ignores the latent). The same figures on the clean calibration-week windows are in the JSON (`collapse_calibration_windows`).

## Threshold and alert budget

| arm | seed | calibrated threshold | budget, calibration weeks | budget, test weeks | checkpoint's own threshold (p-th pct. of training loss) |
|---|---|---|---|---|---|
| A | seed0 | 0.1694 | median 0, p90 2.8, max 4, sum 13: kept | median 0.5, p90 4.9, max 5, sum 22: **exceeded** | 0.1352 |
| A | seed1 | 0.1687 | median 0, p90 2.8, max 4, sum 13: kept | median 0.5, p90 4.9, max 5, sum 22: **exceeded** | 0.1352 |
| A | seed2 | 0.1638 | median 0, p90 2.8, max 5, sum 14: kept | median 0.5, p90 4.9, max 6, sum 23: **exceeded** | 0.1305 |
| B | seed0 | 0.02725 | median 1, p90 3, max 10, sum 24: kept | median 2, p90 3.9, max 5, sum 24: **exceeded** | 0.03251 |
| B | seed1 | 0.02742 | median 1, p90 3, max 10, sum 25: kept | median 1, p90 2.9, max 3, sum 13: kept | 0.04592 |
| B | seed2 | 0.03038 | median 0, p90 2.8, max 10, sum 18: kept | median 1.5, p90 3, max 5, sum 18: **exceeded** | 0.03551 |
| rules | – | – | median 0, p90 1, max 2, sum 7: kept | median 0.5, p90 1.9, max 3, sum 9: kept | – |

The threshold is fixed on the calibration weeks; the test-week budget is what it gives on weeks it was not chosen on (the models did train on them; episodes per clean week, all LSTM alerts as one detector).

Arm A at the shipped live flag level `LIVE_ANOMALY_THRESHOLD` = 0.05 (information only; stand-in, not the production artifact):

| seed | budget, calibration weeks | budget, test weeks |
|---|---|---|
| seed0 | median 5, p90 8.8, max 14, sum 64: **exceeded** | median 7, p90 8, max 9, sum 74: **exceeded** |
| seed1 | median 6, p90 8.8, max 14, sum 66: **exceeded** | median 7, p90 8, max 9, sum 74: **exceeded** |
| seed2 | median 5, p90 8.8, max 14, sum 62: **exceeded** | median 7, p90 7.9, max 9, sum 73: **exceeded** |

## Recall and clean coincidence per family

Cells: `hits/events (clean coincidence)`. LSTM: any-channel. Rules (`baseline_rules.json`): channel hits / any-channel hits, then clean coincidence (channel / any-channel). Range: recall min–max / clean coincidence rate min–max over the seeds. Arm A: stand-in, not the production artifact.

### spike

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| default | test | 24/24 of 24 (0/0) | 1/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–4 % / 4 %–4 % | 0/24 (0) | 1/24 (0) | 0/24 (0) | 0 %–4 % / 0 %–0 % |
| default | calibration | 26/26 of 26 (0/0) | 0/26 (0) | 0/26 (0) | 0/26 (0) | 0 %–0 % / 0 %–0 % | 1/26 (1) | 1/26 (1) | 0/26 (0) | 0 %–4 % / 0 %–4 % |

Arm A at the live level 0.05, test weeks: seed0: default 6/24 (6); seed1: default 6/24 (6); seed2: default 6/24 (6)

### temperature_stuck

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| default | test | 22/22 of 24 (0/0) | 3/24 (4) | 3/24 (4) | 3/24 (4) | 12 %–12 % / 17 %–17 % | 5/24 (1) | 7/24 (1) | 5/24 (1) | 21 %–29 % / 4 %–4 % |
| default | calibration | 22/22 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 7/26 (3) | 8/26 (2) | 5/26 (1) | 19 %–31 % / 4 %–12 % |

Arm A at the live level 0.05, test weeks: seed0: default 13/24 (13); seed1: default 13/24 (13); seed2: default 13/24 (13)

### noise

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| default | test | 24/24 of 24 (0/0) | 2/24 (2) | 2/24 (2) | 2/24 (2) | 8 %–8 % / 8 %–8 % | 1/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–4 % / 4 %–4 % |
| default | calibration | 26/26 of 26 (0/0) | 0/26 (0) | 0/26 (0) | 0/26 (0) | 0 %–0 % / 0 %–0 % | 2/26 (2) | 2/26 (2) | 1/26 (1) | 4 %–8 % / 4 %–8 % |

Arm A at the live level 0.05, test weeks: seed0: default 10/24 (10); seed1: default 10/24 (10); seed2: default 10/24 (10)

### level_shift

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| default | test | 24/24 of 24 (0/0) | 6/24 (5) | 6/24 (5) | 6/24 (5) | 25 %–25 % / 21 %–21 % | 5/24 (3) | 4/24 (2) | 5/24 (2) | 17 %–21 % / 8 %–12 % |
| default | calibration | 26/26 of 26 (0/0) | 2/26 (1) | 2/26 (1) | 2/26 (1) | 8 %–8 % / 4 %–4 % | 3/26 (3) | 2/26 (2) | 1/26 (1) | 4 %–12 % / 4 %–12 % |

Arm A at the live level 0.05, test weeks: seed0: default 16/24 (16); seed1: default 16/24 (16); seed2: default 16/24 (16)

### rh_offset

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| default | test | 1/1 of 24 (0/0) | 7/24 (5) | 7/24 (5) | 7/24 (5) | 29 %–29 % / 21 %–21 % | 9/24 (3) | 13/24 (2) | 7/24 (2) | 29 %–54 % / 8 %–12 % |
| default | calibration | 0/0 of 26 (0/0) | 3/26 (1) | 3/26 (1) | 3/26 (1) | 12 %–12 % / 4 %–4 % | 11/26 (3) | 14/26 (2) | 9/26 (1) | 35 %–54 % / 4 %–12 % |

Arm A at the live level 0.05, test weeks: seed0: default 16/24 (16); seed1: default 16/24 (16); seed2: default 16/24 (16)

### decouple_temp_up

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| delta_2 | test | 2/2 of 24 (0/0) | 6/24 (6) | 6/24 (6) | 6/24 (6) | 25 %–25 % / 25 %–25 % | 3/24 (2) | 1/24 (1) | 1/24 (1) | 4 %–12 % / 4 %–8 % |
| delta_2 | calibration | 5/5 of 26 (0/0) | 1/26 (1) | 0/26 (0) | 1/26 (1) | 0 %–4 % / 0 %–4 % | 1/26 (1) | 2/26 (1) | 0/26 (0) | 0 %–8 % / 0 %–4 % |
| delta_3 | test | 16/16 of 24 (0/0) | 6/24 (6) | 6/24 (6) | 6/24 (6) | 25 %–25 % / 25 %–25 % | 3/24 (2) | 1/24 (1) | 1/24 (1) | 4 %–12 % / 4 %–8 % |
| delta_3 | calibration | 24/24 of 26 (0/0) | 1/26 (1) | 0/26 (0) | 1/26 (1) | 0 %–4 % / 0 %–4 % | 2/26 (1) | 4/26 (1) | 0/26 (0) | 0 %–15 % / 0 %–4 % |
| delta_4 | test | 18/18 of 24 (0/0) | 6/24 (6) | 6/24 (6) | 6/24 (6) | 25 %–25 % / 25 %–25 % | 4/24 (2) | 2/24 (1) | 1/24 (1) | 4 %–17 % / 4 %–8 % |
| delta_4 | calibration | 24/24 of 26 (0/0) | 1/26 (1) | 0/26 (0) | 1/26 (1) | 0 %–4 % / 0 %–4 % | 3/26 (1) | 5/26 (1) | 0/26 (0) | 0 %–19 % / 0 %–4 % |

Arm A at the live level 0.05, test weeks: seed0: delta_2 19/24 (19), delta_3 19/24 (19), delta_4 19/24 (19); seed1: delta_2 19/24 (19), delta_3 19/24 (19), delta_4 19/24 (19); seed2: delta_2 18/24 (18), delta_3 18/24 (18), delta_4 18/24 (18)

### decouple_light_down

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| f_0.5 | test | 0/1 of 24 (0/0) | 0/24 (6) | 0/24 (6) | 0/24 (6) | 0 %–0 % / 25 %–25 % | 0/24 (2) | 0/24 (2) | 0/24 (1) | 0 %–0 % / 4 %–8 % |
| f_0.5 | calibration | 0/0 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (2) | 0 %–0 % / 4 %–8 % | 0/26 (1) | 1/26 (1) | 0/26 (0) | 0 %–4 % / 0 %–4 % |
| f_0.25 | test | 0/5 of 24 (0/0) | 0/24 (6) | 0/24 (6) | 0/24 (6) | 0 %–0 % / 25 %–25 % | 9/24 (2) | 9/24 (2) | 8/24 (1) | 33 %–38 % / 4 %–8 % |
| f_0.25 | calibration | 0/2 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (2) | 0 %–0 % / 4 %–8 % | 3/26 (1) | 3/26 (1) | 2/26 (0) | 8 %–12 % / 0 %–4 % |

Arm A at the live level 0.05, test weeks: seed0: f_0.5 15/24 (19), f_0.25 15/24 (19); seed1: f_0.5 15/24 (19), f_0.25 15/24 (19); seed2: f_0.5 15/24 (19), f_0.25 15/24 (19)

### humidity_stuck

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| 8h_sigma_0 | test | 17/17 of 24 (0/0) | 4/24 (4) | 4/24 (4) | 4/24 (4) | 17 %–17 % / 17 %–17 % | 2/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–8 % / 4 %–4 % |
| 8h_sigma_0 | calibration | 19/19 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 3/26 (3) | 4/26 (2) | 2/26 (1) | 8 %–15 % / 4 %–12 % |
| 8h_sigma_0.1 | test | 2/2 of 24 (0/0) | 4/24 (4) | 4/24 (4) | 4/24 (4) | 17 %–17 % / 17 %–17 % | 2/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–8 % / 4 %–4 % |
| 8h_sigma_0.1 | calibration | 3/3 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 3/26 (3) | 4/26 (2) | 2/26 (1) | 8 %–15 % / 4 %–12 % |
| 8h_sigma_0.3 | test | 2/2 of 24 (0/0) | 4/24 (4) | 4/24 (4) | 4/24 (4) | 17 %–17 % / 17 %–17 % | 2/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–8 % / 4 %–4 % |
| 8h_sigma_0.3 | calibration | 3/3 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 3/26 (3) | 4/26 (2) | 2/26 (1) | 8 %–15 % / 4 %–12 % |
| 8h_sigma_0.5 | test | 2/2 of 24 (0/0) | 4/24 (4) | 4/24 (4) | 4/24 (4) | 17 %–17 % / 17 %–17 % | 2/24 (1) | 1/24 (1) | 1/24 (1) | 4 %–8 % / 4 %–4 % |
| 8h_sigma_0.5 | calibration | 3/3 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 4/26 (3) | 4/26 (2) | 2/26 (1) | 8 %–15 % / 4 %–12 % |
| 24h_sigma_0 | test | 17/18 of 24 (0/2) | 5/24 (8) | 7/24 (8) | 7/24 (8) | 21 %–29 % / 33 %–33 % | 5/24 (5) | 3/24 (4) | 3/24 (4) | 12 %–21 % / 17 %–21 % |
| 24h_sigma_0 | calibration | 19/19 of 26 (0/1) | 0/26 (2) | 0/26 (2) | 0/26 (2) | 0 %–0 % / 8 %–8 % | 9/26 (7) | 7/26 (6) | 7/26 (5) | 27 %–35 % / 19 %–27 % |
| 24h_sigma_0.1 | test | 21/21 of 24 (0/2) | 5/24 (8) | 7/24 (8) | 7/24 (8) | 21 %–29 % / 33 %–33 % | 5/24 (5) | 3/24 (4) | 3/24 (4) | 12 %–21 % / 17 %–21 % |
| 24h_sigma_0.1 | calibration | 25/25 of 26 (0/1) | 0/26 (2) | 0/26 (2) | 0/26 (2) | 0 %–0 % / 8 %–8 % | 9/26 (7) | 7/26 (6) | 7/26 (5) | 27 %–35 % / 19 %–27 % |
| 24h_sigma_0.3 | test | 19/19 of 24 (0/2) | 5/24 (8) | 7/24 (8) | 7/24 (8) | 21 %–29 % / 33 %–33 % | 5/24 (5) | 3/24 (4) | 3/24 (4) | 12 %–21 % / 17 %–21 % |
| 24h_sigma_0.3 | calibration | 23/23 of 26 (0/1) | 0/26 (2) | 0/26 (2) | 0/26 (2) | 0 %–0 % / 8 %–8 % | 9/26 (7) | 7/26 (6) | 7/26 (5) | 27 %–35 % / 19 %–27 % |
| 24h_sigma_0.5 | test | 16/16 of 24 (0/2) | 5/24 (8) | 7/24 (8) | 7/24 (8) | 21 %–29 % / 33 %–33 % | 5/24 (5) | 4/24 (4) | 3/24 (4) | 12 %–21 % / 17 %–21 % |
| 24h_sigma_0.5 | calibration | 19/19 of 26 (0/1) | 0/26 (2) | 0/26 (2) | 0/26 (2) | 0 %–0 % / 8 %–8 % | 10/26 (7) | 7/26 (6) | 6/26 (5) | 23 %–38 % / 19 %–27 % |

Arm A at the live level 0.05, test weeks: seed0: 8h_sigma_0 13/24 (13), 8h_sigma_0.1 13/24 (13), 8h_sigma_0.3 13/24 (13), 8h_sigma_0.5 13/24 (13), 24h_sigma_0 20/24 (19), 24h_sigma_0.1 20/24 (19), 24h_sigma_0.3 20/24 (19), 24h_sigma_0.5 20/24 (19); seed1: 8h_sigma_0 13/24 (13), 8h_sigma_0.1 13/24 (13), 8h_sigma_0.3 13/24 (13), 8h_sigma_0.5 13/24 (13), 24h_sigma_0 20/24 (19), 24h_sigma_0.1 20/24 (19), 24h_sigma_0.3 20/24 (19), 24h_sigma_0.5 20/24 (19); seed2: 8h_sigma_0 13/24 (13), 8h_sigma_0.1 13/24 (13), 8h_sigma_0.3 13/24 (13), 8h_sigma_0.5 13/24 (13), 24h_sigma_0 20/24 (19), 24h_sigma_0.1 20/24 (19), 24h_sigma_0.3 20/24 (19), 24h_sigma_0.5 20/24 (19)

### humidity_offset

| variant | split | rules | A seed0 | A seed1 | A seed2 | A range | B seed0 | B seed1 | B seed2 | B range |
|---|---|---|---|---|---|---|---|---|---|---|
| +10_12h | test | 1/1 of 24 (0/0) | 3/24 (5) | 4/24 (5) | 4/24 (5) | 12 %–17 % / 21 %–21 % | 15/24 (3) | 19/24 (2) | 16/24 (2) | 62 %–79 % / 8 %–12 % |
| +10_12h | calibration | 1/1 of 26 (0/0) | 0/26 (1) | 0/26 (1) | 0/26 (1) | 0 %–0 % / 4 %–4 % | 9/26 (3) | 14/26 (2) | 12/26 (1) | 35 %–54 % / 4 %–12 % |
| +10_72h | test | 5/8 of 24 (1/6) | 8/24 (12) | 9/24 (12) | 9/24 (12) | 33 %–38 % / 50 %–50 % | 24/24 (11) | 24/24 (9) | 24/24 (9) | 100 %–100 % / 38 %–46 % |
| +10_72h | calibration | 0/5 of 26 (0/5) | 6/26 (8) | 6/26 (8) | 6/26 (8) | 23 %–23 % / 31 %–31 % | 15/26 (9) | 20/26 (9) | 20/26 (6) | 58 %–77 % / 23 %–35 % |
| -10_12h | test | 1/1 of 24 (0/0) | 7/24 (5) | 7/24 (5) | 7/24 (5) | 29 %–29 % / 21 %–21 % | 9/24 (3) | 13/24 (2) | 7/24 (2) | 29 %–54 % / 8 %–12 % |
| -10_12h | calibration | 0/0 of 26 (0/0) | 3/26 (1) | 3/26 (1) | 3/26 (1) | 12 %–12 % / 4 %–4 % | 11/26 (3) | 14/26 (2) | 9/26 (1) | 35 %–54 % / 4 %–12 % |
| -10_72h | test | 2/7 of 24 (1/6) | 13/24 (12) | 13/24 (12) | 13/24 (12) | 54 %–54 % / 50 %–50 % | 21/24 (11) | 20/24 (9) | 20/24 (9) | 83 %–88 % / 38 %–46 % |
| -10_72h | calibration | 0/5 of 26 (0/5) | 10/26 (8) | 10/26 (8) | 10/26 (8) | 38 %–38 % / 31 %–31 % | 21/26 (9) | 24/26 (9) | 20/26 (6) | 77 %–92 % / 23 %–35 % |

Arm A at the live level 0.05, test weeks: seed0: +10_12h 16/24 (16), +10_72h 20/24 (21), -10_12h 16/24 (16), -10_72h 22/24 (21); seed1: +10_12h 17/24 (16), +10_72h 20/24 (21), -10_12h 16/24 (16), -10_72h 22/24 (21); seed2: +10_12h 16/24 (16), +10_72h 20/24 (20), -10_12h 16/24 (16), -10_72h 22/24 (20)

## Summary (test weeks, computed)

- Arm A: variants whose any-channel hits exceed their clean coincidence on every seed: level_shift/default (25 %–25 % / 21 %–21 %), rh_offset/default (29 %–29 % / 21 %–21 %), humidity_offset/-10_12h (29 %–29 % / 21 %–21 %), humidity_offset/-10_72h (54 %–54 % / 50 %–50 %).
- Arm B: variants whose any-channel hits exceed their clean coincidence on every seed: temperature_stuck/default (21 %–29 % / 4 %–4 %), level_shift/default (17 %–21 % / 8 %–12 %), rh_offset/default (29 %–54 % / 8 %–12 %), decouple_light_down/f_0.25 (33 %–38 % / 4 %–8 %), humidity_offset/+10_12h (62 %–79 % / 8 %–12 %), humidity_offset/+10_72h (100 %–100 % / 38 %–46 %), humidity_offset/-10_12h (29 %–54 % / 8 %–12 %), humidity_offset/-10_72h (83 %–88 % / 38 %–46 %).
