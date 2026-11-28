# Anomaly detection refactor — summary

**Status as of 2026-11-28, merges through #166.** Authoritative detail lives in [`handover-2026-11-15.md`](./handover-2026-11-15.md) (§0 progress board, §§9–12 measurements, §14–§16 work on 23–28 November). This file is the short scoreboard only.

**Where the code is:** `main` at `df90c4b` (merged **#108–#119** and **#122–#166**, ADRs 013 and 014, docs **#120**). Next: grower labels for drift-watch alerts (C3), the 12 chart-replay onsets drift watch did not record, then ADR-014 B1b and Phase B. The old branch `feat/anomaly-detection-module-refactoring` is historical.

**Bar / gate:** composite ≥ 0.90 = `0.5 × clean specificity + 0.5 × mean recall` (spike, noise, level-shift) on the empty-DB harness in `tests/models/test_detection_accuracy.py`.

| Metric | Early gate (bar accepted) | Now |
|---|---|---|
| Composite | 0.904 | **0.997** |
| Clean flags / 167 | 32 | **1** |
| Seeded-DB composite | n/a | **0.997**, gated at 0.90 (#125, #126; was 0.823 in §12 of handover) |

Plan canvas: [`anomaly-detection-improvements.canvas.tsx`](./anomaly-detection-improvements.canvas.tsx). Audit canvas: [`anomaly-audit-main.canvas.tsx`](./anomaly-audit-main.canvas.tsx).

## Completion vs initial scope

| Scope | Complete |
|---|---:|
| Original Phase 1 (P1.1–P1.10) | **100%** |
| Never-detected gaps (8) | **80%** |
| Original Phase 2 (P2.1–P2.6) | **55%** |
| Design list (D1–D8) | **51%** |
| Expanded detector program (#108–#166) | **92%** |
| **Whole initiative (equal weight)** | **~76%** (was 75%; 100, 80, 55, 51, 92 average to 75.6) |
| **Detector / operator path alone** | **~92%** (was 90%) |

Percentages are effort against the plan, not a claim that field accuracy is finished. “Measured, no ship” counts as finished investigation. The change since 2026-11-24 comes from two rows: the design list 48% → 51% (ADR-014 Phase A, A1–A8, is implemented and B1 is done: 8.5 of 18 steps, A4 counted as half, A0 not counted because the ADR still reads Proposed; credited at about 47% of D1) and the expanded program 90% → 92% (C4 charts and the anomaly-feed drift card closed). C3 is not counted as done: the flag is on, the gate keeps every input off, and no grower labels exist. The other rows did not move.

## Done (product)

- Phase 1 musts shipped; P1.2 robust LSTM gate **on** by default (#130, reverses the earlier “off” decision: LSTM gives scores, not upload alerts).
- Upload MAD spikes → reversion + lower threshold; live lag-1 reversion (#108, #113, #114).
- Noise: cold-start RH baseline, per-sensor calibrated ratios (#111, #112).
- Precedence, BOCPD any-in-window, OOB / humidity_fault labels, flatline eps, light excluded from stuck/flatline/MAD.
- Level-shift → `calibration_drift`; catalog + audit mismatches.
- CUSUM and ensemble **non-voting** after measured false-alarm rates; Mahalanobis history helpers in, vote **off** (re-arm blocked).
- Drift watch: persist, shadow upload, API, Beta UI, backfill (#124, #128), display fix (#129); ring seed at live start, first-episode race fixed (#122).
- Seeded false alarms fixed (#125: composite 0.823 → 0.997, clean flags 59 → 1) and the seeded run gated in CI (#126). Review findings (#127), physics check on reading time (#123).
- Upload false alarms cut (#130): tenant year 478 → 346 alerts, July clean 2 → 0.
- Production: drift-watch backfill ran for tenant_1/gh_A (53 chunks, 26 episodes; run twice, second after migration 031); `AUTH_RESEND_FROM` set.
- Second accuracy fixture from tenant clean weeks, gated and local only (#133). Humidity/CO₂ upload spikes measured, no ship (#132); CSV optional-column gap fix (#143).
- C3 drift-watch alert policy built, flag off: ADR-013 (#134), gate and config (#136), writer, migration 031 and feedback (#137), page (#138), admin route (#139), dry-run script (#140), tests (#141), in-sample fix (#142). Dry run on production: `temp_paired` stays off (6 episodes in the trailing 13 weeks, gate allows 3); 1 alert would be written if enabled.
- ADR-014 one scoring path (#144), design only. `CLAUDE.md` baseline 4203 passed, 48 skipped, 3 xfailed, 0 failed (#145).
- 25 vs 26 episodes explained: 104,921 production rows vs 105,120 CSV timestamps; the 199 missing rows have empty values and the upload drops them.
- ADR-014 Phase A merged (A1 parity harness #148, A2 types #151, A3 votes #152/#153, A4 pipeline on the core #154–#156, A5 history provider #157, A6 live #158, A7 upload stages #160/#163, A8 labels and migration 032 #164); parity snapshot unchanged, accuracy 0.997006. B1 event-time clock (#166): July fixture at machine clock 02:00 went from 223 anomalies (222 `nocturnal_light` votes) to 9; at 12:00 9 both. `/api/inference/batch` still has no timestamps (B1b in progress).
- Anomaly-feed drift card (#147, #149, #150). C4 graphical view of drift: `replay_series` (#159), series endpoint (#161), charts (#162), server-anchored window fix (#165). Verified in production 2026-11-28 (axis Oct 2 – Dec 31, bands correct).
- Drift alerts: `DRIFT_WATCH_ALERTS_ENABLED=true` on Railway `api` and `worker` since 2026-11-24, verified in the container. The gate keeps every tenant_1 input off (`temp_paired` 6 out-of-sample episodes in 13 weeks, gate allows 3; `rh_virtual` shadow; `hd_physics` derived). No drift alert has been written. One mistaken `confirmed_drift` label was deleted on 2026-11-28 (1 row); tenant_1 has no drift labels.
- Migration 032 applied in production 2026-11-28; `fault_type` has 0 filled rows until new uploads arrive.
- QA harness: seeded mode, amplitude sweep, band-breach pin (#119). Humidity 2 %RH alternatives and ≤2 °C / window-bias spikes: measured, not shipped.

## Left

1. Grower labels for drift-watch alerts (C3). Flag is on, gate keeps every input off. No admin-scoped API key exists for per-scope enable. The UI cannot clear a label.
2. Chart replay reports 12 onsets that drift watch did not record; larger than expected (#161 documented one). To investigate.
3. C2: drift-watch RH residual model (`rh_virtual` shadow, 1.66/month, budget not met).
4. Upload gap: +3 °C hold and +4 °C slow drift not detected; 319 statistical hits remain (pipe temperatures, `measured_hd`); upload also misses a +30 °C whole-window excursion (A1 harness).
5. ADR-014: B1b (`/api/inference/batch` timestamps, in progress), then B2–B9. Phase A leftovers: pipeline forward pass still uses `predict_batch_enriched`; physics check not moved; async rolling-z carry not clamped (sync is).
6. A1 harness findings, not fixed: live publishes a false anomaly on a clean July night window and never retracts it (#166 fixes the clock cause; retraction not re-measured); `/comprehensive` drops `fault_type`; out-of-bounds score sentinel 1.0 on the API path against a real live score.
7. ADR-014 open questions OQ2–OQ4 (LSTM as alert source; checkpoint normalisation ranges; live score is raw/2 against 0.05 while the config comment says raw; unmeasured, not changed).
8. Design list D2 (live side) and D3 (denormalise everywhere, BACKLOG-23).
9. Blocked: Mahalanobis re-arm (no reference that clears ~34 out-of-band clean points); live climate rules (no setpoint/outdoor on live events); VAE latent gallery.
10. Process: band-breach ADR (needs a new number; ADR-013 and ADR-014 are taken and still read "Proposed"). `CLAUDE.md` baseline 4203 passed, 48 skipped, 3 xfailed, 0 failed (`main` `5aecf54`) was not re-measured; the #166 branch measured 4291 passed, 48 skipped, 40 xfailed, 0 failed.

## How to measure

```bash
./venv/bin/python -m pytest tests/models/test_detection_accuracy.py -q --tb=line
# Full suite only when preparing merge / owner remeasure:
./venv/bin/python -m pytest tests/ -q
```

Do not lower `_COMPOSITE_BAR`. Do not invent live climate fields. Do not scale the API past one replica.
