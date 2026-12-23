# Anomaly Catalog

Every anomaly AI Agronomist can raise: what it means, how it is detected, which
parameters control it, what you see in the UI, and what an operator should do.

**Related docs:** [User Guide](USER_GUIDE.md) · [Framework spec](anomaly_framework_spec.md) · [README](../README.md)

**Last verified:** 2026-12-05, against PRs #182, #183, #184, #187, #192, #193, #194, #195, #196 (earlier sections last checked 2026-11-16 against `fix/ensemble-non-voting`).

---

## How to read this catalog

Anomalies come from four different layers of the system. Knowing which layer
raised a finding tells you how much to trust it and how to act.

| Layer | What it is | Trust model |
|-------|-----------|-------------|
| **Rule detectors** | Deterministic maths on the raw signal (MAD, CUSUM, variance, correlation, psychrometrics). Each has a closed-form threshold. | Deterministic. If it fires, the maths held. Tune the threshold, not the model. |
| **Crop band breaches** | Comparison against the day/night setpoint bands you configured on the **Configuration** page. | As good as your setpoints. Wrong crop profile → noisy alarms. |
| **LSTM-VAE (learned)** | Reconstruction error from a per-tenant sequence autoencoder trained on *your* clean history. | Scores windows; score feeds confidence and incident memory. Does not raise alerts — rules raise all alerts. Needs a trained model. |
| **Ensemble / pattern** | Weighted score across LSTM-VAE, Isolation Forest, Mahalanobis distance and correlation checks, plus a pattern classifier. Computed on every window. | **Non-voting (2026-11-16).** Does not set `is_anomaly` or `fault_type`. `ensemble_score` and `agreement_count` stay on the response and still feed the confidence score. |

Every stored incident carries a **`fault_type`** (the machine label), a
**`root_cause`** (why it probably happened), a **`reasoning`** string naming the
algorithm that fired, and the **`affected_sensors`** list. The Anomaly Detection
page shows all four.

### Precedence

Rule detectors **vote**; they do not short-circuit. The LSTM path
still runs, and the first fired rule in `_RULE_PRECEDENCE`
(`src/api/services/comprehensive_pipeline.py`) supplies `fault_type`.
The ensemble score is computed on the same pass and returned; it does
not vote. Co-firing rules are appended as `"…; also flagged by: <root causes>"`.

Two checks return immediately:

- **Polling dropout** — the data itself is missing.
- **Out-of-bounds** — `fault_type` is `out_of_bounds`.

Then, first match wins:

1. **BOCPD** — `any_in_window` on temperature, humidity, or CO₂ (light
   skipped), and only when at least `BOCPD_MIN_SENSORS` of those channels
   confirm a change-point.
2. **Spike** — MAD on the second-to-last timestep (lag 1), counted only if
   the last timestep has come back (reversion-confirmed; 5 minutes late).
3. **Noise**.
4. **Dual-sensor bias**.
5. **Correlation**.
6. **Diurnal**.
7. **Mahalanobis**.
8. **Flatline** — a light-only finding is dropped.
9. **Setpoint rules** — under-heating, over-heating, dehumidification
   failure, humidity saturation, thermal divergence.
10. **Crop bands.** A band sets `is_anomaly` only when
    `OperationalConfigStore.get_raw_overrides` is non-empty. The finding
    can still appear on `scada_anomalies`. A band whose sensor a fault
    rule already flagged is dropped.

Physics confirmation keeps its own `fault_type` when it has already
confirmed. CUSUM and the ensemble sit outside this list.

---

## Severity and score semantics

The server assigns a `detected_severity` to every stored row. `web/lib/severity.ts`
exposes `resolveRowSeverity`, which returns the server value when present (six
possible levels: `unclassified`, `normal`, `warning`, `lstm`, `critical`, `urgent`)
and falls back to a client re-derivation for rows pre-dating migration 024. The
client fallback function `getSeverity` can only return `normal` (score below
threshold) or `warning` (score above threshold); the richer values only come from
the server.

| Level | Assigned by |
|-------|-------------|
| `unclassified` | Server sentinel meaning the row was never run through severity classification |
| `normal` | Below threshold |
| `warning` | Above threshold, insufficient agreement for a higher level |
| `lstm` | Above threshold, LSTM or drift detector flagged |
| `critical` | Above threshold, multiple detectors agree (`agreement_count ≥ 2`) |
| `urgent` | Rule detectors and SCADA rules that are always time-critical (e.g. stuck-fault, heating failure) |

The default UI threshold is **0.15** (`DEFAULT_SCORE_THRESHOLD`). This is *not*
the same number as the backend's `ANOMALY_THRESHOLD = 0.8`: the UI slider works
on the calibrated per-tenant score scale, where scores top out around 0.2, while
the backend constant is a raw reconstruction-error cutoff. Adjust the UI
threshold on the **Thresholds** page, where you can see exactly how many points
each cutoff would flag before committing.

Findings also carry an operational urgency used by the recommendation engine:

- **`urgent`** — act now; the crop or the equipment is at risk.
- **`scheduled`** — put it on the maintenance list.

---

# Part 1 — Physical sensor anomalies

These nine correspond to categories 1–9 of the reference framework
([`anomaly_framework_spec.md`](anomaly_framework_spec.md)). They act on the
climate channels: temperature, humidity, CO₂, light.

---

## 1. Spike / transient outlier

**`fault_type: spike_fault`** · root cause `transient_spike` · **urgent**

**What it means.** A single sample (or a very short burst) jumps far away from
its local neighbourhood and then comes back. Classic causes: electrical
interference on the sensor loop, a loose connector, a door opened next to the
probe, or a genuine transient event like a heating valve slamming open.

**How it is detected.** Rolling median absolute deviation. Over a window of
`k` samples the detector computes `Δ_t = |x_t − median(W)|` and flags when
`Δ_t > c · max(MAD_t, floor)`. MAD is used instead of standard deviation
precisely because the spike itself would inflate a standard deviation and hide
the event.

**Reversion confirmation.** That test alone fires on the first sample of a
step as well as of a spike: both leave the trailing median behind. A spike
comes back; a step does not. So a flagged sample counts as a spike only if one
of the following samples is back within `SPIKE_REVERT_FRACTION` (half) of its
deviation from the pre-event median. A deviation that stays is left to the
level-shift detectors. Without confirmation the temperature vote fired 122
times over a clean tenant year, 98 of them on evening cool-down steps; with
it, 0.

**Parameters** (`src/config.py`):

| Name | Default | Meaning |
|------|---------|---------|
| `SPIKE_MAD_WINDOW_K` | 10 | Rolling window length |
| `SPIKE_MAD_TUNING_C` | 3.0 | Live multiplier on MAD (spec minimum 2.5) |
| `SPIKE_MAD_FLOOR` | temp 0.1 °C, humidity 0.2 %, CO₂ 10 ppm, light 4.0 | Live minimum MAD |
| `SPIKE_REVERT_FRACTION` | 0.5 | Share of the deviation a sample may keep and still count as back |
| `UPLOAD_SPIKE_REVERT_HORIZON` | 3 | CSV upload: rows after the flagged one that may confirm (15 min). 0 = confirmation off |
| `UPLOAD_SPIKE_CONFIRMED_TUNING_C` / `_FLOOR` | 5 / temperature 0.5 °C | CSV-upload pair with confirmation on (2.5 °C minimum deviation). Upload scores only these keys |
| `ENRICHMENT_SPIKE_CONFIRM_LAG` | 1 | Enrichment: votes on the sample this many steps back, confirmed by the samples after it. 0 = old last-sample vote |
| `ENRICHMENT_SPIKE_CONFIRMED_PAIRS` | temperature (5, 0.5 °C), humidity (6, 1.5 %) | Enrichment `(c, floor)` with confirmation on. Not used by upload |
| `UPLOAD_SPIKE_MAD_TUNING_C` / `UPLOAD_SPIKE_MAD_FLOOR` | 8 / temperature 0.5 °C | Unconfirmed pair: enrichment CO₂, and everything when confirmation is switched off |
| `SPIKE_DELTA_MAX` | per sensor | Used only by training bootstrap; not by spike detection |
| `VELOCITY_LIMITS` | temp 2.0, humidity 5.0, CO₂ 50.0, light 200.0 | Used only by pattern scoring; not by spike detection |

**Enrichment vote.** With the default lag of 1 the pipeline votes on the
**second-to-last timestep**, and only if the last one has come back. A spike
alert therefore appears **one reading (5 minutes) after the spike**, and a
spike on the newest reading is not reported until the next reading arrives.
Temperature uses `c` 5 with a 0.5 °C floor (2.5 °C minimum deviation),
humidity `c` 6 with 1.5 % (9 %RH). CO₂ keeps `c` 8 and the scaled floor
(`SPIKE_MAD_FLOOR` × `UPLOAD_SPIKE_MAD_FLOOR["temperature"]` /
`SPIKE_MAD_FLOOR["temperature"]` = 50 ppm) and must also revert. Light is
skipped. Floors are multiplied by the seasonal factor (0.5–2); **the seasonal
factor is off on all shipped paths** (scores always use factor 1). The figures
below are at factor 1. The live pair (`c` 3, temperature floor 0.1 °C) is
unchanged.

**CSV upload** (`_detect_upload_mad_spikes`) scores only keys of
`UPLOAD_SPIKE_CONFIRMED_FLOOR`: temperature, `c` 5, 0.5 °C. The whole file is
present, so a flagged row is confirmed by any of the next 3 rows; a 15-minute
hold still counts. A flagged row at the end of one portion is reported with
the next portion. A missing key is not passed as floor 0.

**Measured** (2026-11-15; July clear-sky fixture, and March and July of a
tenant year at 5-minute cadence; pairs chosen on the first half of each and
reported on the second; 60 injected single-sample spikes per size):

| | Clean votes, tenant year | Clean votes, reporting halves | Caught of 60 |
|---|---|---|---|
| Temperature, enrichment (lag 1) | 0 (was 122) | 0 | +2 °C 10 · +3 °C 46 · +4 °C 58 · +6 °C 59 · −3 °C 40 · −4 °C 52 |
| Temperature, upload (3 rows) | 7 (was 122) | 0 | +2 °C 11 · +3 °C 46 · +4 °C 58 · +6 °C 59 · −3 °C 40 · −4 °C 52 · 15-min hold of +3 °C 48 |
| Humidity, enrichment (lag 1) | 1 | 0 | +8 % 10 · +10 % 39 · +15 % 51 · −10 % 30 · −15 % 54 |

**Known limits.**

- The smallest temperature spike caught at least 90 % of the time is +4 °C
  (before: +6 °C). Negative spikes reach 87 % at −4 °C. Spikes of 2 °C and
  below are mostly missed; 3 °C is caught 77 % of the time. The misses are on
  daytime ramps, where `c · MAD` rather than `c · floor` sets the threshold.
- Humidity does not reach 90 % at 15 %RH (85 % up, 90 % down), and humidity
  spikes are not scored on CSV upload at all.
- A spike in the last 3 rows of an uploaded file cannot be confirmed and is
  not reported. On the live path the same spike is reported one reading late.
- A hold longer than the horizon (more than 1 reading live, more than 3 rows
  on upload) is confirmed only on its last samples, or not at all if it never
  returns.
- On pure sensor noise (σ = 1 °C on temperature) about 0.3 % of windows
  (6 of 2000) carry one sample that passes the confirmed test, and are
  labelled *Spike fault* instead of *Accuracy decline*. They are still flagged.

**In the UI.** Anomaly Detection → the row's *Fault* column reads "Spike fault";
reasoning reads *"Transient spike: temperature deviated beyond the rolling
median-absolute-deviation (MAD) threshold"*. On Monitoring the affected channel
gets an anomaly band at that timestamp.

**What to do.** One isolated spike on one channel is usually electrical — check
cabling and shielding before you touch the climate computer. Repeated spikes at
regular intervals point to an interfering device on the same circuit. Spikes on
*several* channels at once are almost never sensor faults; look for a real event
(vent opening, screen movement).

---

## 2. Out-of-bounds

**`fault_type: out_of_bounds`** · root cause `sensor_out_of_bounds` · **short-circuits**

**What it means.** The reading is outside what the sensor can physically report
— relative humidity above 100 %, negative light, and so on. This is a hard
validity failure, not a statistical judgement.

**How it is detected.** Static range validation against physical constraints:
`x_t < L_lower` or `x_t > L_upper`. No window, no history.

**Parameters.** `OOB_LIMITS` in `src/config.py`: temperature **−40..80 °C**,
humidity **0..100 %**, CO₂ **0..5000 ppm**, light **0..2000 W/m²**. Canonical
CSV validation (`validate_canonical_schema` in `src/vendors/base.py`) uses
those same limits, so a reading inside them is not rejected before this
detector can label it. `TEMP_RANGE (20–30 °C)`, `HUMIDITY_RANGE (50–80 %)`,
`CO2_RANGE`, and `LIGHT_RANGE (0–1200 W/m²)` are *normalisation* ranges, not
these limits.

**Why it short-circuits.** Once a value is physically impossible, every derived
statistic downstream (variance, correlation, VPD, reconstruction error) is
meaningless. The pipeline returns immediately with this fault rather than
producing a cascade of nonsense findings.

**In the UI.** The finding appears with the sensor name and the violating value.
Because it short-circuits, you will see *only* this fault for that window.

**What to do.** This is a sensor or transport fault, essentially always. Check
whether the raw value is a sentinel (−999, 65535) that failed to be filtered, a
unit mismatch (°F fed into a °C channel), or a genuinely dead probe.

---

## 3. Stuck-at / unresponsive sensor (flatline)

**`fault_type: stuck_fault`** · root cause `sensor_flatline_frozen_telemetry` · **urgent**

**What it means.** The sensor stopped changing. A real greenhouse channel always
has noise; a perfectly constant value over hours means the probe is frozen, the
polling loop is serving a cached value, or the transport is repeating the last
good frame.

**How it is detected.** The setpoint flatline gate
(`_is_flatline`) flags a channel when peak-to-peak is within
`FLATLINE_VARIANCE_EPS` (default **1e-4**) and rolling variance is
≤ `FLATLINE_VARIANCE_EPS`². A second check counts identical consecutive
values (two values count as the same when peak-to-peak is within
`FLATLINE_VARIANCE_EPS`). The channels covered are **temperature**,
**humidity**, and **plant canopy temperature** when the full plant-temp series
is available; CO₂ and light are not checked here. A light-only flatline does
not vote and is not attached to `scada_anomalies`. The ensemble stuck
pre-check still runs inside `ensemble.detect` and still skips light
(`ENSEMBLE_STUCK_SKIP_CHANNELS`), but it does not set `is_anomaly` or
`fault_type`. `stuck_fault` on this path is the flatline rule vote.

Pipeline windows are 20 samples (`SEQ_LEN`), so on the `/api/inference/`
path the check covers those 20 samples; `FLATLINE_IDENTICAL_STEPS` (24) is
the threshold and is never reached in a single 20-sample call — it matters
only on the upload path, where the full uploaded series is passed.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `STUCK_WINDOW_K` | 10 | Rolling window |
| `STUCK_VARIANCE_THRESHOLD` | 1e-4 | Variance floor |
| `STUCK_EPSILON` | 1e-4 | Spec-aligned ε |
| `FLATLINE_VARIANCE_WINDOW` | 12 | Window for the multi-hour flatline gate |
| `FLATLINE_IDENTICAL_STEPS` | 24 | Consecutive identical samples that trigger the gate |
| `FLATLINE_VARIANCE_EPS` | 1e-4 | Peak-to-peak ceiling; variance must be ≤ FLATLINE_VARIANCE_EPS² |

**In the UI.** Reasoning reports the channel constant over the configured
multi-hour window and rolling variance ≤ `FLATLINE_VARIANCE_EPS`². The
Monitoring chart makes this obvious — a dead-flat line while neighbouring
channels still move.

**What to do.** Compare against a redundant sensor in the same compartment. If
the redundant one is still moving, the probe is dead. If *both* froze, suspect
the gateway or the SCADA polling loop, not the sensors.

**Temporal markers.** The wall-clock stuck detector
(`WallclockStuckDetector`, `stuck_fault_detector.py:~565`) records three
timestamps per fault, not one:

| Marker | Meaning |
|--------|---------|
| `onset_ts` | First frozen sample — the start of the fault. |
| `last_frozen_ts` | Last sample still at the frozen value. `anomaly_episodes.end_ts` equals this, **not** the release. |
| `release_ts` | First non-frozen sample after the freeze ends. |

Baseline exclusion uses the closed span `[onset_ts, last_frozen_ts]`; alert
suppression uses the wider `[onset_ts, release_ts + N]` so a just-recovered
channel does not immediately re-alarm on its own recovery transient.
`detected_ts` (when the wall-clock gate actually fired) is distinct from
`timestamp` (= `onset_ts`); the gap between them is detection latency.

Stuck hits also carry `frozen_hours_at_detection` instead of `z_score`
(`src/api/schemas/sensor_data.py:~335`) — hours elapsed-so-far when the gate
fired, not the final freeze duration. Legacy rows persisted before this
field existed still carry the duration in `z_score`; a reader should only
fall back to `z_score` when `detector == "stuck_fault"` **and**
`frozen_hours_at_detection` is absent.

> **Caveat:** a genuinely well-controlled compartment on a stable night can look
> flat. `FLATLINE_IDENTICAL_STEPS` (24) still has to be met, but samples count
> as the same when peak-to-peak is within `FLATLINE_VARIANCE_EPS`, not only
> when they are bit-identical. Stored reasoning reports rolling variance
> ≤ `FLATLINE_VARIANCE_EPS`².

---

## 4. Slow baseline drift (calibration drift)

**`fault_type: calibration_drift`** · root cause `level_shift_change_point` · **scheduled**

**What it means.** The sensor is slowly walking away from truth. Nothing looks
wrong sample-to-sample, but over days the reading is progressively biased. This
is the single most economically damaging sensor fault, because the climate
computer faithfully controls to a wrong number.

**How it is detected.** Two complementary methods:

1. **CUSUM** on the residual `e_t = x_t − x̂_t` (where `x̂` comes from an EMA
   baseline estimator). Accumulate `S⁺_t = max(0, S⁺_{t−1} + e_t − K)` and the
   symmetric `S⁻`; flag when either exceeds `H`. CUSUM is the right tool here
   because it integrates a small persistent bias that no per-sample test would
   catch.
2. **BOCPD** (Bayesian online change-point detection) for abrupt *level shifts*
   rather than gradual ramps — a recalibration event, a probe swap, a sensor
   moved to a different height.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `CUSUM_K_SIGMA` | 0.25 | Slack, in standard deviations. Detects ~0.5σ shifts |
| `CUSUM_H_SIGMA` | 4.0 | Decision threshold. Measured in-control run length ~35–41 samples on stationary noise (measured 2026-11-14) |
| `CUSUM_EMA_ALPHA` | 0.01 | EMA baseline adaptation rate |
| `BOCPD_HAZARD_LAMBDA` | 250.0 | Expected run length between change points |
| `BOCPD_MIN_RUN` | 8 | Minimum samples before a change point can be declared |
| `BOCPD_MIN_SENSORS` | 2 | Sensors that must agree for a multivariate change point |

> The spec's textbook values are `K = 0.2`, `H = 1.0`. Production runs
> `K = 0.25`, `H = 4.0`. Measured 2026-11-14 (20 runs of 5,000 samples on
> stationary noise): in-control run length ~35–41 samples, i.e. a false
> alarm roughly every 3 hours per sensor at 5-minute sampling. CUSUM is
> therefore **computed and persisted but does not raise an anomaly or set
> a fault label** until the detector is rebuilt against an hour-of-day
> reference with thresholds chosen from a measured false-alarm target.
> Slow drift is currently not detected by CUSUM.

**Why BOCPD requires multiple sensors.** A single channel stepping to a new
level is usually a control action, so one channel alone never raises
`change_point`. The pipeline votes when `BOCPDDetector.any_in_window` is
true on at least `BOCPD_MIN_SENSORS` (default **2**) channels anywhere in
the window, not only on the last step. Light is skipped. The minimum still
applies to temperature, humidity, and CO₂.

**In the UI.** Reasoning: *"Change-point: Bayesian online change-point detection
(BOCPD) flagged a level shift on temperature"*. Drift is easiest to confirm on
the Monitoring chart over a **7-day or 1-month** period — it is invisible at 1 h.

**What to do.** Schedule a calibration against a reference instrument. Drift does
not resolve itself. If the drift started abruptly (BOCPD rather than CUSUM),
check the maintenance log for that date first — a probe swap explains it.

---

## 5. Precision degradation / noise

**`fault_type: accuracy_decline`** · root cause `sensor_noise_floor_exceeded` · **urgent**

**What it means.** The sensor still tracks the right *average* value, but the
sample-to-sample scatter has blown up. The mean is fine; the precision is gone.
Typically a failing analogue front end, moisture ingress, or a degrading
connector.

**How it is detected.** The statistic is the variance of second differences of
the high-passed signal, normalised by its white-noise gain. Flag when
`σ²_w / σ²_baseline > θ`.

Calibrated baselines run only when the caller passes `noise_clean_windows`.
`build_noise_detector` then calls `calibrate_noise_baseline` and
`resolve_noise_baseline`, and uses `NOISE_CALIBRATED_RATIO_TARGET`
(default **30**, `NOISE_CALIBRATED_RATIO_TARGET = 30`). `LiveScorer` keeps up
to **32** unflagged physical windows (`CLEAN_WINDOW_HISTORY` in
`src/live/scoring.py`); `EnrichmentRunner` passes that ring. An empty
history is passed as `None`, which keeps the fixed `NOISE_BASELINE_VARIANCE`
and the cold-start ratio **10**.

**Measured performance (2026-11-15):** with calibration active on a real
tenant baseline, clean noise flags drop from **6 to 0 of 167** windows.
1.0 °C injected noise detects **40/40**; 0.5 °C noise detects **16/40** per real
window. Cold start (no clean-window history): about half of clean windows are
still flagged on humidity because the fixed humidity baseline is too low.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `NOISE_HYBRID_WINDOW` | 5 | Rolling window |
| `NOISE_BASELINE_VARIANCE` | per sensor | Fixed cold-start variance |
| `NOISE_RATIO_THRESHOLD` | 10.0 | Cold-start amplification ratio |
| `NOISE_CALIBRATED_RATIO_TARGET` | 30.0 | Ratio used only with clean-window calibration |
| `NOISE_ALPHA` | 3.0 | Noise model shaping constant |
| `SENSOR_NOISE_TARGETS` | per sensor | Expected noise targets |

> The spec quotes `θ_noise = 50.0` against `σ²_baseline = 0.02`. Cold start
> stays at ratio **10** on the fixed variance map. Ratio **30** applies only
> when physical clean windows were passed.

**In the UI.** Reasoning: *"Precision degradation: rolling variance on
temperature exceeded the calibrated noise-floor ratio"*. On the chart the line
becomes visibly furry while its centre stays put.

**What to do.** Check the sensor housing for condensation and the wiring for
water ingress or a corroded terminal. A noisy sensor degrades every downstream
detector, so fix it before trusting other findings on that channel.

---

## 6. Bias / constant offset

**`fault_type: bias_offset`** · root cause `redundant_sensor_bias_offset` · **urgent**

**What it means.** The sensor reads consistently high or low by a fixed amount.
Unlike drift, the offset appears at once and then stays. Only detectable when
you have a redundant co-located sensor to compare against.

**How it is detected.** Two variants:

1. **Dual-sensor cross-difference** (`bias_dual`): for co-located sensors A and
   B, compute the rolling mean absolute difference `D_w = mean(|y − z|)` and flag
   when `|D_w| > θ_bias`. Averaging over a window is deliberate — it lets a
   single large disagreement pass while catching a *persistent* offset.
2. **EMA bias** (`bias_detector`): a long-span EMA of the deviation from the
   expected level, for installations without redundancy. It does not vote
   when the series is shorter than `BIAS_EMA_SPAN` (default **288**). A
   pipeline window is `SEQ_LEN` (20), so this check does not fire there.
   A series that is long enough votes the last timestep only.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `BIAS_DUAL_WINDOW` | 10 | Rolling window for the cross-difference |
| `BIAS_DUAL_THRESHOLD` | 0.5 | Tolerance in sensor units |
| `BIAS_EMA_SPAN` | 288 | EMA span (288 × 5 min = 24 h) |
| `BIAS_EMA_THRESHOLD` | 2.0 | Default EMA bias limit |
| `BIAS_EMA_THRESHOLD_BY_SENSOR` | per sensor | Per-channel overrides |

**In the UI.** Reasoning: *"Dual-sensor bias: cross-difference between redundant
temperature sensors exceeded the calibration tolerance"*.

**What to do.** The finding tells you the *pair* disagrees, not which one is
wrong. Bring a reference instrument, or check which sensor's history shows the
step change. Recalibrate the offender.

---

## 7. Spatial correlation breakdown

**`fault_type: correlation_breakdown`** · root cause `spatial_correlation_breakdown` · **urgent**

**What it means.** Two channels that normally move together stopped doing so.
In a greenhouse, temperature sensors in the same compartment are strongly
correlated; so are temperature and humidity through the psychrometric
relationship. When that coupling breaks, either a sensor failed *or* the physical
space has genuinely split into two microclimates (a screen closed, a vent stuck).

**How it is detected.** Rolling Pearson correlation `ρ_{X,Y}` over a window;
flag when `ρ < θ_corr`.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `CORR_BREAKDOWN_WINDOW` | 12 | Rolling window |
| `CORR_BREAKDOWN_THRESHOLD` | 0.80 | Correlation floor (spec: 0.70) |
| `ENSEMBLE_CORRELATION_THRESHOLD` | 0.35 | Correlation member's vote threshold in the ensemble |

**In the UI.** Reasoning: *"Spatial correlation breakdown: rolling Pearson
correlation on temperature, humidity fell below the expected floor"*.

**What to do.** This one is genuinely ambiguous and worth investigating rather
than dismissing. Walk the compartment. If the microclimate really has split, the
sensors are fine and you have a climate control problem. If it has not, one of
the two sensors is lying.

---

## 8. Psychrometric inconsistency

**`fault_type: humidity_fault`** (inconsistency) · **`spike_fault`** (impossibility) · root cause `psychrometric_inconsistency`

**Note:** no code path emits `fault_type: thermodynamic_contradiction`. The
pipeline maps `psychrometric_inconsistency` → `humidity_fault` and
`psychrometric_impossibility` → `spike_fault`.

**What it means.** The reported temperature, relative humidity and measured
humidity deficit cannot all be true at once. Physics says they are linked; the
sensors say otherwise. Therefore at least one of the three is wrong — and this
is the only detector that can prove a sensor is faulty without a redundant unit.

**How it is detected.** Two distinct paths:

1. **Tetens HD check** (`src/models/psychrometric_validator.py`): Tetens
   equation for saturation vapour pressure:

   ```
   e_s(T) = 0.61078 · exp( 17.27·T / (T + 237.3) )      [kPa]
   e_a     = e_s · RH/100
   HD_calc = 2167.0 · (e_s − e_a) / (T + 273.15)         [g/m³]
   ```

   Flag when `|HD_meas − HD_calc| > θ_thermo` → `psychrometric_inconsistency`
   → `humidity_fault`.

2. **Trend heuristic** (`src/models/physics_validator.py`): temperature and
   humidity both rising across the window (mean per-step trends both positive
   above their thresholds). This is a heuristic, not a physical proof — it
   fires when both channels trend up simultaneously and reports
   `psychrometric_impossibility` → `spike_fault`.

> **Unit note.** The constant is `2167.0` = 216.7 × 10. The standard
> psychrometric coefficient 216.7 applies when vapour pressure is in **hPa**;
> since `e_s` above is in **kPa**, it is multiplied by 10. An earlier version of
> this code used 216.7 with kPa inputs and produced humidity deficits ten times
> too small. See the errata in [`anomaly_framework_spec.md`](anomaly_framework_spec.md).

**Parameters:** `PSYCHROMETRIC_HD_TOLERANCE` (default **0.5 g/m³**),
`BOOTSTRAP_PHYSICS_HD_MAX`.

**Requires:** a measured humidity-deficit column in your data. The CSV adapter
picks it up from columns matching *humidity deficit*, *HD (g…)*, or *HD* — see
`MEASURED_HD_COLUMN_ALIASES`. Without it the Tetens check is inert. The trend
heuristic runs regardless.

**In the UI.** Two outcomes: `psychrometric_inconsistency` (mapped to
`humidity_fault`) and `psychrometric_impossibility` (mapped to `spike_fault`).

**What to do.** The Tetens check is high-specificity when the HD column is
correctly mapped — verify first that it is in g/m³ and that temperature is in
°C. The trend heuristic can produce false positives when both T and RH
genuinely rise together (e.g. during active humidification). Investigate the
humidity sensor first; it is the usual culprit.

---

## 9. Diurnal profile deviation

**`fault_type: diurnal_deviation`** · root cause `diurnal_profile_violation` · **scheduled**

**What it means.** The reading is abnormal *for this hour of the day*. 18 °C at
04:00 is unremarkable; 18 °C at 13:00 in a heated glasshouse is not. Absolute
thresholds cannot express this; a per-hour baseline can.

**How it is detected.** Build per-hour statistics (`μ_h`, `σ_h`) from historical
telemetry, then score `Z = (x_t − μ_h) / σ_h` and flag when `|Z| > θ_diurnal`.

**Parameters:**

| Name | Default | Meaning |
|------|---------|---------|
| `DIURNAL_Z_THRESHOLD` | 2.5 | Z-score cutoff (spec: 3.0) |
| `DIURNAL_PROFILE_HISTORY_DAYS` | — | Days of history used to build the profile |
| `DIURNAL_PROFILE_MIN_ROWS` | — | Minimum rows before the profile is considered valid |

**In the UI.** Reasoning: *"Diurnal profile deviation: temperature exceeded the
historical hourly Z-score for this hour of day"*.

**What to do.** Check whether something changed in the schedule — screens, lamp
timing, a new setpoint programme. A diurnal deviation with no equipment fault
usually means the *profile* is stale, not the reading. The profile rebuilds from
recent history, so it will follow a deliberate seasonal change on its own.

> The day/night boundary used by the crop bands comes from the **Configuration →
> Day / night window** setting (hours UTC). The diurnal profile is independent of
> it: it learns all 24 hours separately.

---

# Part 2 — Crop setpoint band breaches

These eight are **not** sensor faults. They say the greenhouse is outside the
agronomic band for the crop profile. They are the findings your grower
cares about. Stored overrides on the **Configuration** page decide whether
a breach sets `is_anomaly`.

Each has a day band and a night band, selected by the configured day/night
window. Detection is debounced: the **mean** of the last `BAND_BREACH_DEBOUNCE_K` samples
(default **3**) must breach the band before the finding is raised. A single
sample crossing the line is smoothed out by the mean; the detector does not
require all K samples to be breaching.

| Fault type | Meaning | Severity | Urgency |
|-----------|---------|----------|---------|
| `temp_band_high` | Temperature above the crop day/night max | high | urgent |
| `temp_band_low` | Temperature below the crop day/night min | high | urgent |
| `humidity_band_high` | Humidity above the crop max | high | urgent |
| `humidity_band_low` | Humidity below the crop min | medium | scheduled |
| `vpd_band_high` | VPD above the crop max — air too dry, stomata close, growth stops | high | urgent |
| `vpd_band_low` | VPD below the crop min — air too wet, transpiration stalls, disease risk | medium | scheduled |
| `co2_band_high` | CO₂ above the crop max — ventilation failure or respiration build-up | medium | scheduled |
| `co2_band_low` | CO₂ below the crop min — enrichment underperforming | medium | scheduled |

All eight share the root cause `crop_setpoint_band_breach`.

The day/night bands themselves come from the operator's own crop profile
(`OperationalConfig`, loaded per tenant/greenhouse via
`get_operational_config_store()`), not from anything the system infers. A
finding is always appended to `scada_anomalies`. It sets `is_anomaly` only
when `OperationalConfigStore.get_raw_overrides` is non-empty for that
greenhouse, and only when no higher-precedence rule already fired. An empty
override dict is the default tomato profile: those breaches stay on
`scada_anomalies` and do not by themselves mark the window anomalous.

**VPD** (vapour pressure deficit) is computed from temperature and RH rather than
measured, so a VPD band breach is only as good as those two channels. For
fusion purposes VPD is attributed to the **air temperature** sensor
(`_CHANNEL_SENSOR`, `band_breach_detector.py:~40-45`), since there is no
separate VPD sensor to blame. If a psychrometric contradiction is also
firing, fix that first.

### The CO₂ enrichment flag

`co2_band_low` is special. Ambient outdoor CO₂ is ~420 ppm while crop lower
bounds start around 600–800 ppm. A greenhouse **without** enrichment equipment is
therefore permanently below band, and reporting it would fire on every single
reading — pure alarm fatigue with zero diagnostic value.

So: when **Configuration → CO₂ enrichment equipment installed** is **off**,
`co2_band_low` is suppressed entirely. Turn it **on** and the finding becomes
meaningful — it now means "your enrichment is underperforming".

`co2_band_high` is **always** reported regardless of the flag, because high CO₂
indicates a ventilation failure or respiration build-up either way.

**What to do about band breaches.** These are climate-control findings, not
maintenance findings. Either the equipment failed to hold the setpoint, or your
configured band is wrong for the crop stage. Check the Configuration page before
you check the boiler.

---

# Part 3 — SCADA / climate-control anomalies

These read the climate computer's own setpoints alongside the measurements, so
they can tell "the greenhouse is cold" from "the greenhouse is cold *and the
heating was asked to prevent that*".

They require setpoint / plant-temperature / outdoor-temperature columns in your
data. The CSV adapter recognises them via `SETPOINT_COLUMN_ALIASES`,
`PLANT_TEMP_COLUMN_ALIASES`, `OUTDOOR_TEMP_COLUMN_ALIASES` and
`SOLAR_COLUMN_ALIASES`. Without those columns these detectors stay inert.

## Under-heating

**`fault_type: under_heating`** · root cause `heating_setpoint_deficit` · **urgent**

Air temperature is below the climate computer's heating setpoint by more than
`SETPOINT_TEMP_DELTA_C` (default **2.0 °C**). The system asked for heat and did
not get it.

*Reasoning:* "Under-heating: temperature below climate-computer heating setpoint
by more than the configured margin."

*What to do:* boiler, valve, pump, or pipe circuit. This is a real equipment
failure, and at night in winter it is time-critical.

## Over-heating

**`fault_type: over_heating`** · root cause `cooling_or_ventilation_shortfall` · **urgent**

Temperature is above the **ventilation** setpoint without solar or outdoor
conditions to explain it. The rule does not run at all when no ventilation
setpoint column is present in the data (for example, tenant exports that contain
only a heating setpoint). The excess is considered explained — and the rule does
not fire — when **either** solar radiation (including light in W/m²) exceeds
`OVERHEAT_SOLAR_WM2` **or** outdoor temperature exceeds
`OVERHEAT_OUTDOOR_TEMP_C` (default **25.0 °C**). When neither value is
available in the context, neither condition is true and the rule can still fire.
Live readings carry no setpoint or outdoor-temperature context, so this rule is
only active where that context is supplied (CSV upload with the relevant
columns, or a `/api/inference/comprehensive` call with `climate_context`).

*What to do:* vents stuck closed, screens stuck shut, or a heating valve that
failed open.

## Dehumidification failure

**`fault_type: dehumidification_failure`** · root cause `dehumidification_capacity_failure` · **urgent**

RH is at critical level **and** the humidity deficit is near zero — the air is
saturated and the dehumidification strategy is not moving it. Controlled by
`RH_CRIT_PERCENT` (default **95.0 %**) and `RH_ABSOLUTE_MAX_PERCENT` (default
**98.0 %**).

*What to do:* this is a disease-risk emergency (Botrytis, mildew). Check
minimum-pipe temperature, vent position, and whether the dehumidification
programme is actually enabled.

## Humidity saturation risk

**`fault_type: humidity_saturation_risk`** · root cause `moisture_saturation_near_dewpoint` · **scheduled**

RH at or above the critical threshold near dew point, without the full
dehumidification-failure signature. The early warning for the above.

## Thermal divergence

**`fault_type: thermal_divergence`** · root cause `crop_air_thermal_disconnect` · **urgent**

Canopy (plant) temperature and greenhouse air temperature have separated by more
than the microclimate critical delta. Thresholds: `THERMAL_DIVERGENCE_CRIT_C`,
`THERMAL_DIVERGENCE_SEVERE_C`.

*What it means agronomically:* the crop is not experiencing the climate you think
you are providing. Cold canopy with warm air means condensation on the leaf —
direct disease risk. Requires a plant-temperature column.

## Polling dropout

**`fault_type: polling_dropout`** · root cause `polling_dropout` · **short-circuits**

A step is flagged (ψ=1) when **any** sensor value at that step is null or NaN.
An alarm fires when `DROPOUT_CONSECUTIVE_P` (default **5**) such steps occur
consecutively. The `/api/inference/comprehensive` and batch schemas accept JSON
`null` as a missing sample, which is converted to NaN internally.

**Short-circuits** — with no data there is nothing to analyse, and every other
detector would produce noise from the gap. This is an infrastructure fault: the
gateway, the network, or the SCADA polling loop.

---

# Part 4 — Multivariate and learned detection

## Multivariate implausibility (Mahalanobis)

**`fault_type: accuracy_decline`** · root cause `multivariate_implausibility` · **urgent**

**What it means.** Every individual channel is inside its range, but the
*combination* is inconsistent with anything ever observed. High temperature with
high humidity with low light at midday, for example — each plausible alone,
jointly impossible.

**How it is detected.** Mahalanobis distance of the joint reading vector from the
mean, using the covariance of recent tenant history. The detector requires at
least `MAHALANOBIS_DETECT_MIN_SAMPLES` rows and no longer self-fits on a bare
20-sample window. When the tenant has at least `2 × n_sensors` finite stored
readings within the trailing `DIURNAL_PROFILE_HISTORY_DAYS` window (synthetic
rows excluded, NULL-source rows kept), the last-step reading is scored against
that history. When the history is too short or missing, the fallback
`detect()` path runs but its result is currently **non-voting** (see below).
The history is recent operational readings, not vetted clean data. Distance is
compared against a χ²-derived cutoff.

**Status (2026-11-15): non-voting.** Measured on a database seeded with real
tenant history the history-based path fired on **9 of 167 clean windows** and
added zero detections the other rules did not already make (the
joint-implausibility fixture was caught 100 % without it). `mahal_last` is
still computed and a non-voting warning is logged when it fires. The vote is
suppressed until the reference distribution is conditioned on time of day and
the cutoff is taken from the history’s own distance distribution rather than a
fixed χ² table. Re-arm after recalibration.

*Reasoning:* "Multivariate implausibility: the joint temperature, humidity
reading exceeded the Mahalanobis distance cutoff — each channel is in range but
the combination is inconsistent."

*What to do:* this is a strong signal that is easy to dismiss because no single
number looks wrong. Trust it. Start by checking whether two channels have been
swapped in the mapping.

---

## LSTM-VAE reconstruction (the learned detector)

**`fault_type`: from the pattern classifier** (see below)

**What it means.** The sequence does not look like the data the model was trained
on. This is the general-purpose detector: it catches shapes no hand-written rule
anticipated.

**How it works.** A sequence autoencoder — LSTM encoder → 8-dimensional latent
distribution → LSTM decoder — is trained on **your** clean history. At inference
it reconstructs a 20-step window; the reconstruction error is the anomaly score.
Windows resembling training data reconstruct well (low score); unfamiliar shapes
do not (high score).

**Architecture** (`src/config.py`):

| Parameter | Value |
|-----------|-------|
| `INPUT_DIM` | 4 (temperature, humidity, CO₂, light) |
| `SEQ_LEN` | 20 timesteps |
| `HIDDEN_DIMS` | [64, 32] |
| `LATENT_DIM` | 8 |
| `DROPOUT_RATE` | 0.2 |
| `BETA` | 0.1 (KL weight; loss = MSE + β·KL) |

The encoder also emits a **latent embedding** (μ) and an **uncertainty**
(mean of `exp(0.5·logvar)`). The embedding is what powers incident memory:
similar incidents are near each other in the 8-dimensional latent space, which is
how "find past cases like this one" works.

**Important:** the LSTM-VAE requires a trained tenant model.

- **`/api/inference/*`** — when no active model exists, `resolve_tenant_detector`
  raises `NoActiveModelError` and the route returns **HTTP 503**. There is no
  silent fallback to a global baseline.
- **CSV upload** — when no active model exists, the upload endpoint cold-starts
  a new model from the uploaded CSV ("Option A") before scoring. The upload
  always produces a scored result even on a first upload with no prior history.

See [Training](USER_GUIDE.md#17-training-models) in the User Guide for how to
trigger a manual retrain.

---

## Cold-run CSV upload detection

**Every** CSV upload — not only a tenant's first one — runs through
`run_cold_run_upload` (`src/api/services/cold_run_upload.py`), shared by
both the synchronous upload endpoint and the RabbitMQ upload worker via
`src/api/services/upload_portions.py`. The name is historical: this is not
gated on "no model exists" the way the name suggests. It scores the file
with three checks and merges their hits:

1. **LSTM scoring** — the tenant's active model, or a freshly cold-started
   one if none exists yet ("Option A" in the upload endpoint). The file
   threshold uses `calibrate_threshold`, and the robust gate is off by
   default, opt-in per deployment via `COLD_RUN_ROBUST_GATE_ENABLED`. A raised cutoff is
   reported with method suffix `+robust_gate`.
2. **Per-column rolling z-score** (`ColdRunStatisticalDetector`,
   `src/models/cold_run_detector.py`) — independent of whether a model
   exists, over every continuous climate column.
3. **Per-column MAD** (`_detect_upload_mad_spikes` in
   `upload_portions.py`) — only keys of `UPLOAD_SPIKE_MAD_FLOOR`
   (temperature, floor **0.5 °C**, `c` **8**). Those hits use
   `detector="spike_mad"` and are appended beside the LSTM/statistical
   merge. A channel with no floor key is not scored.
4. **Out-of-bounds check** (`_detect_oob_hits` in `upload_portions.py`) —
   a finite reading outside `OOB_LIMITS` produces an `out_of_bounds` alert
   carrying the raw value. The chunk is **not** rejected; processing continues
   with a copy of the data clamped to the limits so LSTM sequences, rolling-z,
   MAD, and stuck detection are not distorted. `validate_canonical_schema` is
   called with `allow_oob=True` on the upload path, so out-of-range readings
   are not discarded before this check runs.
5. **Noise rule** (`window_stages.py`) — the variance-ratio noise check runs on
   upload and produces one `accuracy_decline` alert per affected sensor
   (method `variance_ratio`, trigger `noise`). In strong daylight (window mean
   light above `NOISE_DAYLIGHT_LIGHT_WM2`, **300 W/m²**) open vents add
   variance, so the noise increase must be **3×** larger
   (`NOISE_DAYLIGHT_BASELINE_FACTOR`) to flag; outdoor weather columns
   (outdoor temperature, wind) are not scored by rolling z, because weather is
   not a greenhouse fault. Measured 2026-12-05 on 25 clean tenant weeks: median
   **0**, p90 **1.6**, max **4** upload episodes per week over all detectors
   (was 1 / 8 / 11). The other four upload window rules — change point,
   diurnal, band, and setpoint — are off on the upload path; only noise is
   enabled.

**Upload fault labels.** The fault label for a merged upload row follows the
detector that fired. `spike_mad` → `spike_fault`; `out_of_bounds` →
`out_of_bounds`; `stuck_fault` → `stuck_fault`. Rolling-z-only hits resolve
to `unknown`. The LSTM score feeds the confidence calculation but does not
create an alert by itself — LSTM-only rows are not stored. The
value-range fallback in `_infer_fault_type_from_values` runs only when no
detector is recorded (`src/api/services/fault_classification.py`,
`_fault_type_from_detector`).

**Which columns.** `is_cold_run_stat_column` excludes `light`, `rain`,
`screen` and `vent` columns — actuator positions and diurnal channels that
would produce false positives under a rolling z-score. Humidity deficit
(`measured_hd`/`deficit`) is deliberately **not** excluded: it is a derived
thermodynamic quantity computed from air temperature and RH via the Tetens
equation, not an actuator output, and excluding it previously blocked
psychrometric validation on the upload path entirely.

**Stuck detection on this path** uses `WallclockStuckDetector`, not the
sample-indexed `StuckFaultDetector` the live pipeline uses — an elapsed-time
gate handles the irregular cadence and NaN gaps a batch CSV can have in a
way a fixed-length rolling window cannot. See "3. Stuck-at / unresponsive
sensor (flatline)" above for its temporal markers.

**Psychrometric pair suppression.** When air temperature drops and RH rises
together in a way the Tetens equation predicts, that is expected physics,
not two coincident faults — `_suppress_psychrometric_pairs`
(`upload_portions.py:~303`) suppresses both sides of such a pair. If the
measured humidity deficit disagrees with the HD derived from T and RH, the
pairing is kept and marked `psychrometric_inconsistency` instead.

**The `detector` label an operator sees** on a merged LSTM/statistical row is
one of three values (`cold_run_upload.py:~423`): `lstm`, `statistical`, or
the compound `lstm+statistical` when both flag the same timestamp. MAD rows
are a separate `spike_mad` label and are not part of that compound.
**Filtering on `detector == "statistical"` alone undercounts** — every
compound hit is a statistical hit too, so an exact-match filter misses it.
Filter on `detector.endswith("statistical")` or check membership instead.

---

## Pattern classification (what *kind* of anomaly)

Once something is flagged, the pattern detector classifies the *shape*. Seven
types, scored independently; the highest score wins (ties break in this order):

| Pattern | Explanation shown | Reading |
|---------|-------------------|---------|
| `drift` | "Sensor(s) {sensors} stuck at constant value" | Signal lost its dynamics |
| `spike` | "Sudden deviation in {sensors}" | Sharp transient |
| `dependency` | "Expected correlation broken ({sensors})" | Coupled channels decoupled |
| `lag` | "Delayed response in {sensors}" | A channel responds late to its driver |
| `saturation` | "Sensor(s) {sensors} at boundary" | Pinned at range limit |
| `cyclic` | "Daily pattern disrupted in {sensors}" | Diurnal rhythm lost |
| `cascade` | "Multi-sensor cascade detected ({sensors})" | Failure propagating across channels |

Governed by the `PATTERN_*` constants in `src/config.py`. **Cascade** is the one
to prioritise: it means the failure is spreading, and the earliest channel in the
cascade is usually the root.

The pattern label is what feeds the **Pattern distribution** chart on the System
Metrics page.

---

## Ensemble score

Four detectors vote, weighted (`ENSEMBLE_DETECTOR_WEIGHTS`):

| Member | Threshold constant | Default |
|--------|-------------------|---------|
| `lstm_vae` | `ENSEMBLE_LSTM_VAE_THRESHOLD` | = `ANOMALY_THRESHOLD` (0.8) (fixed 2026-11-14; previously listed at half) |
| `isolation_forest` | `ENSEMBLE_ISOLATION_FOREST_THRESHOLD` | 0.5 |
| `statistical` (Mahalanobis) | `ENSEMBLE_STATISTICAL_THRESHOLD` | 3.0 (fixed 2026-11-14; previously listed at half) |
| `correlation` | `ENSEMBLE_CORRELATION_THRESHOLD` | 0.35 |

`EnsembleAnomalyDetector.detect` still scores every window. Internally it
sets `EnsembleResult.is_anomaly` when the weighted score exceeds
`ENSEMBLE_ANOMALY_THRESHOLD` (0.5) **and** at least `ENSEMBLE_MIN_AGREEMENT`
(2) members agree. That flag is not copied onto the pipeline result.
`agreement_count` is still returned and still feeds the confidence score.
It does not by itself set `is_anomaly` or promote a fault label.

**Status (2026-11-16): non-voting.** Measured with a real tenant baseline,
the ensemble flagged **19 of 167 clean July windows** and added zero
detections the other rules did not already make. `ensemble.detect` still
runs so `ensemble_score` and `agreement_count` stay on the response. They
do not set `is_anomaly` or `fault_type`. There is no stuck exception:
`stuck_fault` on this path comes from the setpoint flatline rule vote
(temperature, humidity, plant canopy). The stuck pre-check still runs
inside `detect` (light skipped via `ENSEMBLE_STUCK_SKIP_CHANNELS`) and can
set `EnsembleResult.fault_type`; the pipeline ignores it. The midpoint
bias pre-check is not run. `bias_flag` stays false; a persistent offset
is the pipeline EMA and dual-sensor checks.

---

## Adaptive thresholds

Two mechanisms adapt the cutoff to your data instead of relying on a fixed
number:

- **EWMA** (`EWMA_ALPHA` 0.1, `EWMA_K` 3.0) — an exponentially weighted moving
  threshold at `μ + K·σ`, which follows slow legitimate changes in the process.
- **POT / GPD** (`POT_Q` 0.90, `POT_FPR` 0.001, `POT_BUFFER_SIZE` 500) — peaks
  over threshold with a generalised Pareto tail fit, targeting an explicit
  false-positive rate of 0.1 %. This is the principled way to pick a tail cutoff
  when you care about a specific FP budget rather than a specific score.

Dynamic thresholds activate only after **50 stored incidents** for the
tenant/greenhouse (`_MIN_INCIDENTS_FOR_DYNAMIC_THRESHOLD`). Below that there
is not enough distribution to fit.

---

---

## Drift watch

`src/models/drift_watch.py` — residuals on hourly means with a rolling baseline
feed a per-direction CUSUM. Per-tenant calibration arms an input only if it
meets a false-alarm budget and detects injected faults; needs about 16 weeks of
history. Measured on one tenant year: paired temperature probes armed at about
1.15 false episodes per month (+1 °C caught in about 13 h). The humidity
input stays in **test mode (shadow)** and does not raise alerts. The physics
(humidity-deficit) input is auto-disabled when the deficit is derived from
temperature and RH.

A drift result carries no fault label.

**What operators see (2026-11-30).** When drift alerts are off for an input
(ADR-013 gate / shadow), the **Anomaly Detection** page shows **drift info
cards** — neutral information cards, not counted as anomalies. Each card
includes: the input, direction (↑ / ↓), first-seen time, whether the episode is
ongoing, offset, alert-state status with a reason (e.g. “6 out-of-sample
episodes in 13 weeks; alerts need ≤ 3”, “test mode (shadow): input not
armed”), and an **Open in Drift Watch** deep link that opens the exact episode.
Inputs with alerts enabled appear as normal alert cards instead.

**Clear label.** The Drift Watch page has a **Clear label** button on each
labelled episode; clearing a confirmed-drift label that pushes the
out-of-sample count under the suspend budget suspends the input immediately.

**Direction arrows.** The episodes table shows ↑ for upward drift and ↓ for
downward drift (not + / −).

**Spec versioning.** When an input's detection spec changes (e.g. a code
update alters the residual formula), `DRIFT_WATCH_SPEC_VERSIONS` bumps and the
input is recalibrated in place; labels and old episode rows are kept.

# Part 5 — Gas anomalies

Separate detector and separate page (**Gas Monitoring**), because gas channels
live in the raw-reading JSON rather than the four canonical climate columns.

**Channels** (`GAS_SENSOR_COLUMNS`): `c2h4` (ethylene), `gas_co2`, `no`, `no2`,
`nox`, `co`.

> Note `gas_co2` is deliberately distinct from the climate `co2` channel. The Gas
> page matches channel names **exactly** so it never picks up climate CO₂.

**How it is detected.** Per-column baselines are fitted from history, then each
value is scored by whichever method the baseline supports:

- **`z_score`** — when the baseline has usable mean and standard deviation.
- **`iqr`** — interquartile-range fallback for skewed or heavy-tailed
  distributions where a Gaussian z-score would mislead.
- **`none`** — insufficient baseline data; no scoring.

A baseline needs at least `_MIN_BASELINE_SAMPLES` (**5**) finite readings
before it is used at all. Z-score severity tiers come from `GAS_Z_WARNING`
(**2.0**) and `GAS_Z_CRITICAL` (**3.0**) in `src/config.py`; the IQR
fallback uses the same `1.5×IQR` fence as every other Tukey check in this
catalog. Severity comes back as `critical` / `warning` / `normal` directly
from the detector.

**Where it runs:** the upload cold-run path scores gas columns with the same
baseline shapes (`ColdRunDetector`, `src/models/cold_run_detector.py`). The
`GET /api/gas/summary` and `GET /api/gas/readings` routes that called
`GasAnomalyDetector` directly were removed in 2026-12: nothing called them.

**What to do.** Ethylene is the one to watch — it causes flower abortion and
premature ripening at low ppb, and it usually indicates incomplete combustion in
a CO₂-enrichment burner. NOₓ from the same source is the corroborating signal.

---

# Part 6 — OT network anomalies

Categories 10–15 of the framework. These monitor the operational-technology
network the SCADA system runs on — the transport, not the crop.

**Not reachable from the product.** The six `/api/network/*` routes that
exposed them were removed in 2026-12: no web page, worker or live source called
them, and no OT telemetry is ingested. The detector code stays in
`src/models/network/`; the route names below are kept only as a record of the
removed interface.

## 10. RTT and jitter

Removed route: `POST /api/network/rtt-jitter`

Gateway latency and jitter: `J_t = |R_t − R_{t−1}|`. Flags when
`R_t > RTT_MULTIPLIER · RTT_BASELINE_MS` or `J_t > JITTER_THRESHOLD_MS`.

Defaults: `RTT_BASELINE_MS` 2.0, `RTT_MULTIPLIER` 3.0 (→ 6 ms limit),
`JITTER_THRESHOLD_MS` 20.0.

*Meaning:* a control loop that cannot get its readings on time is not a control
loop. Rising jitter usually precedes a dropout.

## 11. Inter-packet interval variation (IAT CV)

Removed route: `POST /api/network/iat`

Coefficient of variation of packet spacing over a window:
`CV = σ_IAT / μ_IAT`. Flags when `CV > IAT_CV_THRESHOLD`, plus an absolute
spacing rule at `IAT_BASELINE_MEAN × IAT_SPACING_MULTIPLIER`.

Defaults: `IAT_CV_WINDOW` 20, `IAT_CV_THRESHOLD` 1.0, `IAT_BASELINE_MEAN` 1.0 s,
`IAT_SPACING_MULTIPLIER` 2.5.

*Meaning:* SCADA polling is supposed to be metronomic. Irregular spacing means
congestion, a struggling device, or something injecting traffic.

## 12. TCP handshake timing

Removed route: `POST /api/network/tcp-handshake`

`T_handshake = T_SYNACK − T_SYN`; flags when it exceeds
`TCP_BASELINE_MS × TCP_DELAY_FACTOR`.

Defaults: `TCP_BASELINE_MS` 5.0, `TCP_DELAY_FACTOR` 2.0 (→ 10 ms limit).

*Meaning:* isolates *connection setup* slowness from data-transfer slowness —
they have different causes.

## 13. DHCP fingerprint violation

Removed route: `POST /api/network/dhcp-fingerprint`

SHA-256 hash over concatenated configuration parameters (MAC, BSSID, gateway,
DNS…). Flags when `H_t ≠ H_baseline`.

*Meaning:* this is a **security** control, not a performance one. A changed
fingerprint means a device's network identity changed — a rogue DHCP server, a
spoofed gateway, or an unauthorised device swap. Treat a hash change as an
incident until proven to be planned maintenance.

## 14. Service response duration

Removed route: `POST /api/network/service-response`

Dynamic quantile filtering of microservice latencies: flags when `D_t` exceeds
the rolling percentile threshold.

Defaults: `SERVICE_RESPONSE_WINDOW` 1000, `SERVICE_RESPONSE_PERCENTILE` 99.5,
`SERVICE_RESPONSE_BASELINE_MS` 120.0.

## 15. Multi-dimensional behaviour (Isolation Forest)

Removed route: `POST /api/network/threat/fit` then `POST /api/network/threat/score`

Isolation Forest over **19 network features** (RTT, jitter, IAT CV, RSSI, BSSID
counts, DNS latency, …). Produces a threat score scaled 0–100; flags when
`TS > THREAT_SCORE_THRESHOLD`.

Defaults: `THREAT_SCORE_THRESHOLD` 65.0, `IF_THREAT_N_ESTIMATORS` 200,
`IF_THREAT_CONTAMINATION` 0.01.

You must **fit** before you can **score** — the model needs a baseline of normal
network behaviour. `NETWORK_REGISTRY_MAX_TENANTS` bounds how many per-tenant
models are held in memory.

---

# Quick reference: fault type → meaning

Complete list of values permitted in `incidents.fault_type`
(constraint `ck_incidents_fault_type`: migration 019's list, plus
`humidity_fault` from migration 029):

| Fault type | Layer | Meaning |
|-----------|-------|---------|
| `spike_fault` | Rule | Transient outlier |
| `out_of_bounds` | Rule | Physically impossible value |
| `stuck_fault` | Rule | Frozen / unresponsive sensor |
| `calibration_drift` | Rule | Slow baseline drift or level shift |
| `accuracy_decline` | Rule | Noise amplification or multivariate implausibility |
| `bias_offset` | Rule | Constant offset vs redundant sensor |
| `correlation_breakdown` | Rule | Coupled channels decoupled |
| `thermodynamic_contradiction` | — | In the DB constraint (migration 016) but no code path emits it; see section 8 |
| `humidity_fault` | Rule | `psychrometric_inconsistency` |
| `diurnal_deviation` | Rule | Abnormal for this hour of day |
| `polling_dropout` | Rule | Missing telemetry |
| `under_heating` | SCADA | Below heating setpoint |
| `over_heating` | SCADA | Above ventilation setpoint without solar explanation; requires a ventilation setpoint column |
| `dehumidification_failure` | SCADA | Saturated air, dehumidification not working |
| `humidity_saturation_risk` | SCADA | Near dew point |
| `thermal_divergence` | SCADA | Canopy vs air disconnect |
| `temp_band_high` / `temp_band_low` | Band | Outside crop temperature band |
| `humidity_band_high` / `humidity_band_low` | Band | Outside crop humidity band |
| `vpd_band_high` / `vpd_band_low` | Band | Outside crop VPD band |
| `co2_band_high` / `co2_band_low` | Band | Outside crop CO₂ band |
| `unknown` | — | Flagged but not classified |

---

# Synthetic anomaly types (testing)

The **Upload & Operations → Inject test anomalies** panel generates tagged
synthetic readings. These are *not* detector outputs — they are inputs used to
exercise the pipeline and demo the UI.

| Type | What it generates |
|------|-------------------|
| `random` | Mixed set across all types |
| `temperature_spike` | Sharp upward temperature excursion |
| `temperature_drop` | Sharp downward temperature excursion |
| `humidity_spike` | Sharp humidity rise |
| `humidity_drop` | Sharp humidity fall |
| `co2_surge` | CO₂ concentration surge |
| `light_failure` | Light channel drops to zero |
| `multi_sensor` | Simultaneous failure across channels |
| `gradual_drift` | Slow baseline walk |

Injected rows are **tagged**, so removing them by type (or all at once) never
touches real sensor data. Always clean up before handing an environment to a
customer — injected rows are indistinguishable from real ones in the charts.
