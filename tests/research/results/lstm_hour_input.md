# Hour of day as an LSTM-VAE input (ADR-029 §5, arm C, RR-7)

- **Question:** does telling the LSTM-VAE the hour of day (sine and cosine, two extra inputs, `input_dim` 6) remove the day/night swing of its score and let a threshold at the budget find faults?
- **Control:** a 4-input model trained by **the same loop**, on the same rows, normalisation, epochs and seeds. **The comparison holds within this training loop only**; RR-6's arms (`lstm_recall.md`) were trained by another loop and are not compared with these figures.
- **Score, both models:** per-window mean squared reconstruction error of the **four sensor channels only** (temperature, humidity, co2, light). The 6-input model's hour channels are not scored, so both models are scored on the same quantity.
- **Hour:** `2π · seconds_of_day / 86400` of each sample's timestamp (00:00 → (0, 1), 06:00 → (1, 0)), on the UTC wall clock, which is the tenant file's own clock (the upload path localises its naive stamps to UTC).
- **Training rows:** Pass-1 clean rows of production cold-start training (ColdStartBootstrap) on the whole tenant year, test weeks included (as RR-6 arm B). 100075 clean rows → 100056 windows → 5000 after the production even-stride cap. Pass 1 discard status: ok.
- **Training settings (both models):** objective `elbo_sum`: loss reduction `sum`, 30 epochs (fixed, no early stopping, as production Pass 2), gradient clip 1.0, learning rate 0.001, batch 256; hidden [64, 32], latent 8, seq_len 20, beta 0.1, dropout 0.2 (all from `src/config.py` and the Pass-2 loop). Only `input_dim` differs.
- **Detector:** RR-6's `ScoreThresholdDetector` (scorer given the window timestamps); threshold = the smallest level that keeps the budget (median ≤ 1, p90 ≤ 3 episodes per clean calibration week) at that level and every level above it; then RR-1's `evaluate()`, injection seed 0. **An LSTM hit is counted on any channel** (the score has no channel).
- **Three training seeds give a range, not a significance claim.** No figure below is tested for significance.
- The models have seen the clean test weeks (production cold-start trains on the whole year), not the injected faults. Decisions read the test weeks. A recall near its clean coincidence is not a detection (ADR-016 A.1).
- Run: commit `ddd24822be278cdbbabe54d4de5b00545de88694` (2026-12-09T16:55:35+00:00); tracked changes at run: False; started 2026-12-09T16:55:45+00:00; 578.2 s. Corpus: tenant year, 105121 rows, sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`, read in place. No checkpoint was written.

## Models, threshold and budget

| seed | model | input_dim | train seq. | final epoch loss | KL total (nats) | active units KL / var(mu) | calibrated threshold | budget, calibration weeks | budget, test weeks |
|---|---|---|---|---|---|---|---|---|---|
| seed0 | input4 | 4 | 5000 | 0.8496 | 2.04 | 1 / 1 | 0.02725 | median 1, p90 3, max 10: kept | median 2, p90 3.9, max 5: **exceeded** |
| seed0 | input6 | 6 | 5000 | 2.969 | 5.98 | 4 / 4 | 0.07216 | median 0, p90 2.8, max 4: kept | median 1, p90 3.9, max 6: **exceeded** |
| seed1 | input4 | 4 | 5000 | 1.01 | 1.73 | 3 / 3 | 0.02742 | median 1, p90 3, max 10: kept | median 1, p90 2.9, max 3: kept |
| seed1 | input6 | 6 | 5000 | 3.055 | 5.95 | 6 / 6 | 0.07526 | median 0, p90 2.8, max 4: kept | median 1, p90 3.9, max 5: **exceeded** |
| seed2 | input4 | 4 | 5000 | 0.8468 | 1.94 | 2 / 2 | 0.03038 | median 0, p90 2.8, max 10: kept | median 1.5, p90 3, max 5: **exceeded** |
| seed2 | input6 | 6 | 5000 | 3.176 | 6.8 | 7 / 8 | 0.07574 | median 0, p90 2.8, max 4: kept | median 1, p90 4.8, max 6: **exceeded** |

Final epoch loss is the training objective (`sum` reduction), which for the 6-input model includes the hour channels; it is not comparable across the two models. KL on the training windows (active: KL > 0.01 nats; var(mu) > 0.01), as `tests/models/test_vae_collapse_fix.py` measures it.

## Day/night clean-score difference (test weeks)

Clean-run scores of windows whose last sample lies in 10:00–16:00 (day) or 22:00–04:00 (night); difference = day minus night. The threshold is shown for scale.

| seed | model | day mean | night mean | mean difference | median difference | difference / threshold | day / night windows |
|---|---|---|---|---|---|---|---|
| seed0 | input4 | 0.008827 | 0.004227 | +0.0046 | +0.00644 | +0.17 | 6048 / 6048 |
| seed0 | input6 | 0.03083 | 0.007416 | +0.0234 | +0.0219 | +0.32 | 6048 / 6048 |
| seed1 | input4 | 0.009839 | 0.005109 | +0.00473 | +0.00687 | +0.17 | 6048 / 6048 |
| seed1 | input6 | 0.03232 | 0.00738 | +0.0249 | +0.0236 | +0.33 | 6048 / 6048 |
| seed2 | input4 | 0.00928 | 0.004165 | +0.00511 | +0.00683 | +0.17 | 6048 / 6048 |
| seed2 | input6 | 0.03185 | 0.007455 | +0.0244 | +0.0232 | +0.32 | 6048 / 6048 |

## Recall and clean coincidence per family

Cells: `hits/events = recall · clean coincidence = rate` (any-channel). Δ = 6-input minus 4-input, same seed and events: recall difference / clean-coincidence difference, in percentage points.

### spike

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| default | test | seed0 | 0/24 = 0 % · 0 = 0 % | 1/24 = 4 % · 1 = 4 % | +4 pp / +4 pp |
| default | test | seed1 | 1/24 = 4 % · 0 = 0 % | 1/24 = 4 % · 1 = 4 % | +0 pp / +4 pp |
| default | test | seed2 | 0/24 = 0 % · 0 = 0 % | 1/24 = 4 % · 1 = 4 % | +4 pp / +4 pp |
| default | calibration | seed0 | 1/26 = 4 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -4 pp / -4 pp |
| default | calibration | seed1 | 1/26 = 4 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -4 pp / -4 pp |
| default | calibration | seed2 | 0/26 = 0 % · 0 = 0 % | 0/26 = 0 % · 0 = 0 % | +0 pp / +0 pp |

### temperature_stuck

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| default | test | seed0 | 5/24 = 21 % · 1 = 4 % | 4/24 = 17 % · 4 = 17 % | -4 pp / +12 pp |
| default | test | seed1 | 7/24 = 29 % · 1 = 4 % | 4/24 = 17 % · 4 = 17 % | -13 pp / +12 pp |
| default | test | seed2 | 5/24 = 21 % · 1 = 4 % | 4/24 = 17 % · 4 = 17 % | -4 pp / +12 pp |
| default | calibration | seed0 | 7/26 = 27 % · 3 = 12 % | 2/26 = 8 % · 1 = 4 % | -19 pp / -8 pp |
| default | calibration | seed1 | 8/26 = 31 % · 2 = 8 % | 2/26 = 8 % · 0 = 0 % | -23 pp / -8 pp |
| default | calibration | seed2 | 5/26 = 19 % · 1 = 4 % | 2/26 = 8 % · 1 = 4 % | -12 pp / +0 pp |

### noise

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| default | test | seed0 | 1/24 = 4 % · 1 = 4 % | 2/24 = 8 % · 2 = 8 % | +4 pp / +4 pp |
| default | test | seed1 | 1/24 = 4 % · 1 = 4 % | 2/24 = 8 % · 2 = 8 % | +4 pp / +4 pp |
| default | test | seed2 | 1/24 = 4 % · 1 = 4 % | 2/24 = 8 % · 2 = 8 % | +4 pp / +4 pp |
| default | calibration | seed0 | 2/26 = 8 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -8 pp / -8 pp |
| default | calibration | seed1 | 2/26 = 8 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -8 pp / -8 pp |
| default | calibration | seed2 | 1/26 = 4 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -4 pp / -4 pp |

### level_shift

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| default | test | seed0 | 5/24 = 21 % · 3 = 12 % | 6/24 = 25 % · 5 = 21 % | +4 pp / +8 pp |
| default | test | seed1 | 4/24 = 17 % · 2 = 8 % | 6/24 = 25 % · 5 = 21 % | +8 pp / +12 pp |
| default | test | seed2 | 5/24 = 21 % · 2 = 8 % | 6/24 = 25 % · 5 = 21 % | +4 pp / +12 pp |
| default | calibration | seed0 | 3/26 = 12 % · 3 = 12 % | 1/26 = 4 % · 1 = 4 % | -8 pp / -8 pp |
| default | calibration | seed1 | 2/26 = 8 % · 2 = 8 % | 1/26 = 4 % · 0 = 0 % | -4 pp / -8 pp |
| default | calibration | seed2 | 1/26 = 4 % · 1 = 4 % | 2/26 = 8 % · 1 = 4 % | +4 pp / +0 pp |

### rh_offset

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| default | test | seed0 | 9/24 = 38 % · 3 = 12 % | 8/24 = 33 % · 5 = 21 % | -4 pp / +8 pp |
| default | test | seed1 | 13/24 = 54 % · 2 = 8 % | 8/24 = 33 % · 5 = 21 % | -21 pp / +12 pp |
| default | test | seed2 | 7/24 = 29 % · 2 = 8 % | 8/24 = 33 % · 5 = 21 % | +4 pp / +12 pp |
| default | calibration | seed0 | 11/26 = 42 % · 3 = 12 % | 5/26 = 19 % · 1 = 4 % | -23 pp / -8 pp |
| default | calibration | seed1 | 14/26 = 54 % · 2 = 8 % | 4/26 = 15 % · 0 = 0 % | -38 pp / -8 pp |
| default | calibration | seed2 | 9/26 = 35 % · 1 = 4 % | 6/26 = 23 % · 1 = 4 % | -12 pp / +0 pp |

### decouple_temp_up

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| delta_2 | test | seed0 | 3/24 = 12 % · 2 = 8 % | 7/24 = 29 % · 7 = 29 % | +17 pp / +21 pp |
| delta_2 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +25 pp / +25 pp |
| delta_2 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +25 pp / +25 pp |
| delta_2 | calibration | seed0 | 1/26 = 4 % · 1 = 4 % | 1/26 = 4 % · 1 = 4 % | +0 pp / +0 pp |
| delta_2 | calibration | seed1 | 2/26 = 8 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -8 pp / -4 pp |
| delta_2 | calibration | seed2 | 0/26 = 0 % · 0 = 0 % | 1/26 = 4 % · 1 = 4 % | +4 pp / +4 pp |
| delta_3 | test | seed0 | 3/24 = 12 % · 2 = 8 % | 7/24 = 29 % · 7 = 29 % | +17 pp / +21 pp |
| delta_3 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +25 pp / +25 pp |
| delta_3 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +25 pp / +25 pp |
| delta_3 | calibration | seed0 | 2/26 = 8 % · 1 = 4 % | 1/26 = 4 % · 1 = 4 % | -4 pp / +0 pp |
| delta_3 | calibration | seed1 | 4/26 = 15 % · 1 = 4 % | 1/26 = 4 % · 0 = 0 % | -12 pp / -4 pp |
| delta_3 | calibration | seed2 | 0/26 = 0 % · 0 = 0 % | 1/26 = 4 % · 1 = 4 % | +4 pp / +4 pp |
| delta_4 | test | seed0 | 4/24 = 17 % · 2 = 8 % | 7/24 = 29 % · 7 = 29 % | +13 pp / +21 pp |
| delta_4 | test | seed1 | 2/24 = 8 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +21 pp / +25 pp |
| delta_4 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 7/24 = 29 % · 7 = 29 % | +25 pp / +25 pp |
| delta_4 | calibration | seed0 | 3/26 = 12 % · 1 = 4 % | 1/26 = 4 % · 1 = 4 % | -8 pp / +0 pp |
| delta_4 | calibration | seed1 | 5/26 = 19 % · 1 = 4 % | 1/26 = 4 % · 0 = 0 % | -15 pp / -4 pp |
| delta_4 | calibration | seed2 | 0/26 = 0 % · 0 = 0 % | 1/26 = 4 % · 1 = 4 % | +4 pp / +4 pp |

### decouple_light_down

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| f_0.5 | test | seed0 | 0/24 = 0 % · 2 = 8 % | 0/24 = 0 % · 6 = 25 % | +0 pp / +17 pp |
| f_0.5 | test | seed1 | 0/24 = 0 % · 2 = 8 % | 0/24 = 0 % · 6 = 25 % | +0 pp / +17 pp |
| f_0.5 | test | seed2 | 0/24 = 0 % · 1 = 4 % | 0/24 = 0 % · 6 = 25 % | +0 pp / +21 pp |
| f_0.5 | calibration | seed0 | 0/26 = 0 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | +0 pp / +0 pp |
| f_0.5 | calibration | seed1 | 1/26 = 4 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -4 pp / -4 pp |
| f_0.5 | calibration | seed2 | 0/26 = 0 % · 0 = 0 % | 0/26 = 0 % · 1 = 4 % | +0 pp / +4 pp |
| f_0.25 | test | seed0 | 9/24 = 38 % · 2 = 8 % | 0/24 = 0 % · 6 = 25 % | -38 pp / +17 pp |
| f_0.25 | test | seed1 | 9/24 = 38 % · 2 = 8 % | 0/24 = 0 % · 6 = 25 % | -38 pp / +17 pp |
| f_0.25 | test | seed2 | 8/24 = 33 % · 1 = 4 % | 0/24 = 0 % · 6 = 25 % | -33 pp / +21 pp |
| f_0.25 | calibration | seed0 | 3/26 = 12 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -12 pp / +0 pp |
| f_0.25 | calibration | seed1 | 3/26 = 12 % · 1 = 4 % | 0/26 = 0 % · 0 = 0 % | -12 pp / -4 pp |
| f_0.25 | calibration | seed2 | 2/26 = 8 % · 0 = 0 % | 0/26 = 0 % · 1 = 4 % | -8 pp / +4 pp |

### humidity_stuck

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| 8h_sigma_0 | test | seed0 | 2/24 = 8 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +4 pp / +12 pp |
| 8h_sigma_0 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0 | calibration | seed0 | 3/26 = 12 % · 3 = 12 % | 0/26 = 0 % · 1 = 4 % | -12 pp / -8 pp |
| 8h_sigma_0 | calibration | seed1 | 4/26 = 15 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -15 pp / -8 pp |
| 8h_sigma_0 | calibration | seed2 | 2/26 = 8 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -8 pp / +0 pp |
| 8h_sigma_0.1 | test | seed0 | 2/24 = 8 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +4 pp / +12 pp |
| 8h_sigma_0.1 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.1 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.1 | calibration | seed0 | 3/26 = 12 % · 3 = 12 % | 0/26 = 0 % · 1 = 4 % | -12 pp / -8 pp |
| 8h_sigma_0.1 | calibration | seed1 | 4/26 = 15 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -15 pp / -8 pp |
| 8h_sigma_0.1 | calibration | seed2 | 2/26 = 8 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -8 pp / +0 pp |
| 8h_sigma_0.3 | test | seed0 | 2/24 = 8 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +4 pp / +12 pp |
| 8h_sigma_0.3 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.3 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.3 | calibration | seed0 | 3/26 = 12 % · 3 = 12 % | 0/26 = 0 % · 1 = 4 % | -12 pp / -8 pp |
| 8h_sigma_0.3 | calibration | seed1 | 4/26 = 15 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -15 pp / -8 pp |
| 8h_sigma_0.3 | calibration | seed2 | 2/26 = 8 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -8 pp / +0 pp |
| 8h_sigma_0.5 | test | seed0 | 2/24 = 8 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +4 pp / +12 pp |
| 8h_sigma_0.5 | test | seed1 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.5 | test | seed2 | 1/24 = 4 % · 1 = 4 % | 3/24 = 12 % · 4 = 17 % | +8 pp / +12 pp |
| 8h_sigma_0.5 | calibration | seed0 | 4/26 = 15 % · 3 = 12 % | 0/26 = 0 % · 1 = 4 % | -15 pp / -8 pp |
| 8h_sigma_0.5 | calibration | seed1 | 4/26 = 15 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -15 pp / -8 pp |
| 8h_sigma_0.5 | calibration | seed2 | 2/26 = 8 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -8 pp / +0 pp |
| 24h_sigma_0 | test | seed0 | 5/24 = 21 % · 5 = 21 % | 3/24 = 12 % · 7 = 29 % | -8 pp / +8 pp |
| 24h_sigma_0 | test | seed1 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 8 = 33 % | +0 pp / +17 pp |
| 24h_sigma_0 | test | seed2 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 7 = 29 % | +0 pp / +13 pp |
| 24h_sigma_0 | calibration | seed0 | 9/26 = 35 % · 7 = 27 % | 0/26 = 0 % · 2 = 8 % | -35 pp / -19 pp |
| 24h_sigma_0 | calibration | seed1 | 7/26 = 27 % · 6 = 23 % | 0/26 = 0 % · 1 = 4 % | -27 pp / -19 pp |
| 24h_sigma_0 | calibration | seed2 | 7/26 = 27 % · 5 = 19 % | 0/26 = 0 % · 2 = 8 % | -27 pp / -12 pp |
| 24h_sigma_0.1 | test | seed0 | 5/24 = 21 % · 5 = 21 % | 3/24 = 12 % · 7 = 29 % | -8 pp / +8 pp |
| 24h_sigma_0.1 | test | seed1 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 8 = 33 % | +0 pp / +17 pp |
| 24h_sigma_0.1 | test | seed2 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 7 = 29 % | +0 pp / +13 pp |
| 24h_sigma_0.1 | calibration | seed0 | 9/26 = 35 % · 7 = 27 % | 0/26 = 0 % · 2 = 8 % | -35 pp / -19 pp |
| 24h_sigma_0.1 | calibration | seed1 | 7/26 = 27 % · 6 = 23 % | 0/26 = 0 % · 1 = 4 % | -27 pp / -19 pp |
| 24h_sigma_0.1 | calibration | seed2 | 7/26 = 27 % · 5 = 19 % | 0/26 = 0 % · 2 = 8 % | -27 pp / -12 pp |
| 24h_sigma_0.3 | test | seed0 | 5/24 = 21 % · 5 = 21 % | 3/24 = 12 % · 7 = 29 % | -8 pp / +8 pp |
| 24h_sigma_0.3 | test | seed1 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 8 = 33 % | +0 pp / +17 pp |
| 24h_sigma_0.3 | test | seed2 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 7 = 29 % | +0 pp / +13 pp |
| 24h_sigma_0.3 | calibration | seed0 | 9/26 = 35 % · 7 = 27 % | 0/26 = 0 % · 2 = 8 % | -35 pp / -19 pp |
| 24h_sigma_0.3 | calibration | seed1 | 7/26 = 27 % · 6 = 23 % | 0/26 = 0 % · 1 = 4 % | -27 pp / -19 pp |
| 24h_sigma_0.3 | calibration | seed2 | 7/26 = 27 % · 5 = 19 % | 0/26 = 0 % · 2 = 8 % | -27 pp / -12 pp |
| 24h_sigma_0.5 | test | seed0 | 5/24 = 21 % · 5 = 21 % | 3/24 = 12 % · 7 = 29 % | -8 pp / +8 pp |
| 24h_sigma_0.5 | test | seed1 | 4/24 = 17 % · 4 = 17 % | 3/24 = 12 % · 8 = 33 % | -4 pp / +17 pp |
| 24h_sigma_0.5 | test | seed2 | 3/24 = 12 % · 4 = 17 % | 3/24 = 12 % · 7 = 29 % | +0 pp / +13 pp |
| 24h_sigma_0.5 | calibration | seed0 | 10/26 = 38 % · 7 = 27 % | 0/26 = 0 % · 2 = 8 % | -38 pp / -19 pp |
| 24h_sigma_0.5 | calibration | seed1 | 7/26 = 27 % · 6 = 23 % | 0/26 = 0 % · 1 = 4 % | -27 pp / -19 pp |
| 24h_sigma_0.5 | calibration | seed2 | 6/26 = 23 % · 5 = 19 % | 0/26 = 0 % · 2 = 8 % | -23 pp / -12 pp |

### humidity_offset

| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |
|---|---|---|---|---|---|
| +10_12h | test | seed0 | 15/24 = 62 % · 3 = 12 % | 3/24 = 12 % · 5 = 21 % | -50 pp / +8 pp |
| +10_12h | test | seed1 | 19/24 = 79 % · 2 = 8 % | 3/24 = 12 % · 5 = 21 % | -67 pp / +12 pp |
| +10_12h | test | seed2 | 16/24 = 67 % · 2 = 8 % | 2/24 = 8 % · 5 = 21 % | -58 pp / +12 pp |
| +10_12h | calibration | seed0 | 9/26 = 35 % · 3 = 12 % | 0/26 = 0 % · 1 = 4 % | -35 pp / -8 pp |
| +10_12h | calibration | seed1 | 14/26 = 54 % · 2 = 8 % | 0/26 = 0 % · 0 = 0 % | -54 pp / -8 pp |
| +10_12h | calibration | seed2 | 12/26 = 46 % · 1 = 4 % | 0/26 = 0 % · 1 = 4 % | -46 pp / +0 pp |
| +10_72h | test | seed0 | 24/24 = 100 % · 11 = 46 % | 7/24 = 29 % · 12 = 50 % | -71 pp / +4 pp |
| +10_72h | test | seed1 | 24/24 = 100 % · 9 = 38 % | 7/24 = 29 % · 12 = 50 % | -71 pp / +12 pp |
| +10_72h | test | seed2 | 24/24 = 100 % · 9 = 38 % | 6/24 = 25 % · 12 = 50 % | -75 pp / +12 pp |
| +10_72h | calibration | seed0 | 15/26 = 58 % · 9 = 35 % | 2/26 = 8 % · 7 = 27 % | -50 pp / -8 pp |
| +10_72h | calibration | seed1 | 20/26 = 77 % · 9 = 35 % | 2/26 = 8 % · 7 = 27 % | -69 pp / -8 pp |
| +10_72h | calibration | seed2 | 20/26 = 77 % · 6 = 23 % | 1/26 = 4 % · 7 = 27 % | -73 pp / +4 pp |
| -10_12h | test | seed0 | 9/24 = 38 % · 3 = 12 % | 8/24 = 33 % · 5 = 21 % | -4 pp / +8 pp |
| -10_12h | test | seed1 | 13/24 = 54 % · 2 = 8 % | 8/24 = 33 % · 5 = 21 % | -21 pp / +12 pp |
| -10_12h | test | seed2 | 7/24 = 29 % · 2 = 8 % | 8/24 = 33 % · 5 = 21 % | +4 pp / +12 pp |
| -10_12h | calibration | seed0 | 11/26 = 42 % · 3 = 12 % | 5/26 = 19 % · 1 = 4 % | -23 pp / -8 pp |
| -10_12h | calibration | seed1 | 14/26 = 54 % · 2 = 8 % | 4/26 = 15 % · 0 = 0 % | -38 pp / -8 pp |
| -10_12h | calibration | seed2 | 9/26 = 35 % · 1 = 4 % | 6/26 = 23 % · 1 = 4 % | -12 pp / +0 pp |
| -10_72h | test | seed0 | 21/24 = 88 % · 11 = 46 % | 15/24 = 62 % · 12 = 50 % | -25 pp / +4 pp |
| -10_72h | test | seed1 | 20/24 = 83 % · 9 = 38 % | 15/24 = 62 % · 12 = 50 % | -21 pp / +12 pp |
| -10_72h | test | seed2 | 20/24 = 83 % · 9 = 38 % | 15/24 = 62 % · 12 = 50 % | -21 pp / +12 pp |
| -10_72h | calibration | seed0 | 21/26 = 81 % · 9 = 35 % | 15/26 = 58 % · 7 = 27 % | -23 pp / -8 pp |
| -10_72h | calibration | seed1 | 24/26 = 92 % · 9 = 35 % | 14/26 = 54 % · 7 = 27 % | -38 pp / -8 pp |
| -10_72h | calibration | seed2 | 20/26 = 77 % · 6 = 23 % | 14/26 = 54 % · 7 = 27 % | -23 pp / +4 pp |

## Summary (test weeks, computed)

- input4: variants whose hits exceed their clean coincidence on every seed: temperature_stuck/default, level_shift/default, rh_offset/default, decouple_light_down/f_0.25, humidity_offset/+10_12h, humidity_offset/+10_72h, humidity_offset/-10_12h, humidity_offset/-10_72h.
- input6: variants whose hits exceed their clean coincidence on every seed: level_shift/default, rh_offset/default, humidity_offset/-10_12h, humidity_offset/-10_72h.
- Variants where the 6-input model's excess (hits − clean coincidence) is above the control's on every seed: none.
- … below the control's on every seed: temperature_stuck/default (-4, -6, -4), level_shift/default (-1, -1, -2), rh_offset/default (-3, -8, -2), decouple_light_down/f_0.5 (-4, -4, -5), decouple_light_down/f_0.25 (-13, -13, -13), humidity_stuck/8h_sigma_0 (-2, -1, -1), humidity_stuck/8h_sigma_0.1 (-2, -1, -1), humidity_stuck/8h_sigma_0.3 (-2, -1, -1), humidity_stuck/8h_sigma_0.5 (-2, -1, -1), humidity_stuck/24h_sigma_0 (-4, -4, -3), humidity_stuck/24h_sigma_0.1 (-4, -4, -3), humidity_stuck/24h_sigma_0.3 (-4, -4, -3), humidity_stuck/24h_sigma_0.5 (-4, -5, -3), humidity_offset/+10_12h (-14, -19, -17), humidity_offset/+10_72h (-18, -20, -21), humidity_offset/-10_12h (-3, -8, -2), humidity_offset/-10_72h (-7, -8, -8).
- Day/night mean difference on the test weeks, per seed: input4 +0.0046, +0.00473, +0.00511; input6 +0.0234, +0.0249, +0.0244.
- Three seeds give a range; the comparison is within this training loop only.
