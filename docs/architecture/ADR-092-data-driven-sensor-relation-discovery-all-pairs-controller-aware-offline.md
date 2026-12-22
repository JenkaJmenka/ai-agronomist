# ADR-092: Data-driven sensor relation discovery on the tenant_1 year — every channel pair, direction tests, controller-aware methods, a second period, pre-registered (offline research)

- Status: **Proposed, 2026-12-16 (plan only).** Nothing runs before the orchestrator dispatches with Eugene's go.
  Amended 2026-12-16 (§12, §13) and 2026-12-22 (§14; §15: the rule for a found link, §5.1, §5.2, §5.4).
- Date: 2026-12-16
- Deciders: Eugene (the goal, the go, the owner of the new research directory §8, the questions of §11); architect
  (design, the fixed rules of §3–§6, tasks)
- Goal, as given (Eugene, 2026-12-16, paraphrased by the orchestrator): "detect as many relationships as possible".
  Offline research on the real tenant_1 file on the Mac (`~/Projects/ai-agronomist-data`; the 2025 data was shifted
  into 2026; treat "now" as January 2027). Clean and fix units; day/night and per-season splits; every channel pair
  with lagged cross-correlation (0 to 6 h), mutual information, Granger / transfer entropy for direction;
  controller-aware methods (relations on setpoint changes, residuals, partial correlation holding a third channel
  fixed); a stability check on a second period; each link scored for strength, lag, direction and confidence; each
  link marked physics-expected (it matches the ADR-064 catalogue) or new; a report table. No paid LLM. No product
  code, nothing merged into `src/`.
- Related: ADR-064 (catalogue-first relation graph, §5 validation, §14 outcome: stop), ADR-029 (relation spike, the
  clean-week split), ADR-016 A.1 (the tenant file, the clean weeks, the crop changeover), ADR-047 D5 (what a
  committed result may hold), ADR-048 D5 and ADR-064 §16 (day and night from the light channel).
- Tasks: `SRD-1` … `SRD-8` in `.agents/tasks.json`. All new. No existing task is changed.

**Nothing in this plan changes `src/`, an alert, a detector, a switch, a migration or `web/`.** All code is research
and test code in one new directory under `tests/research/`. It imports from `src/` read-only; nothing under `src/`
imports it. No LLM is called (§2 D9).

## 0. What was read, what was not run

Read on 2026-12-16 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`, `progress.md` (all
of it: eight entries), `README.md`; ADR-064 §0–§15.3 (lines 1–1217 of 1849; §16–§18 only through their summaries in
the status block and in the task records); ADR-NUMBERING-2026-12-11; ADR-016 A.1 (`:484-515`); ADR-091 §4 (the
numbering check); the task records `RG-5` … `RG-9`, `RG-G1`, `DW-5` in `.agents/tasks.json`;
`scripts/agents/tasktool.py:30-130`; `src/models/site_detection/relation_validation.py` (names, `:120-245`);
`src/models/site_detection/relation_catalogue.py` (names, `:40-139`, `:380-421`);
`src/vendors/channel_vocabulary.py:1-125`; `src/vendors/channel_roles.py:60-139`; `src/vendors/csv_adapter.py:60-134`,
`:358`, `:425-539`; `src/api/services/cold_run_upload.py:176-196`, `:290-331`; `src/config.py:1636-1646` (`OOB_LIMITS`),
`:2271-2287` (`DEFAULT_SEASON_MAP`); `src/models/operational_config_store.py:46-67`;
`src/models/site_detection/site_context.py:45-51`, `:129-132`; `tests/research/relation_graph/frame.py`,
`inventory.py` and the file list of that directory; `tests/research/injection/corpus.py`, `weeks.py`, the
signatures of `metrics.py`; `tests/research/f2_mapping/harness.py` (names); `tests/fixtures/native_july_clearsky.csv:1-2`;
`requirements.txt` (numpy, pandas, scipy, scikit-learn; no statsmodels); `.gitignore` (`results/`); the result files
present under `tests/research/results/` (names only).

Not run: any command, test or git command (the architect has no shell). Not read: the tenant file (it exists only on
Eugene's Mac); `origin/main` itself; the remote branches. **ADR number:** `docs/architecture/` of this checkout ends
at ADR-091, and no `ADR-092` string exists in it, but the remote branches were not listed. The orchestrator checks
before committing the plan: `for b in $(git branch -r --format='%(refname:short)'); do git ls-tree -r --name-only
"$b" -- docs/architecture/ | grep -q 'ADR-092' && echo "$b"; done` must print nothing; if it prints a branch,
renumber this file and the references in `SRD-1` … `SRD-8`. Every task starts with a STEP 0 that checks its edit
points by content.

## 1. Where we are

1. **ADR-064 tested a catalogue, not the data.** Of 21 catalogue hypotheses at tenant_1, 6 were confirmed (2 of them
   identity links) and all 6 held on the test weeks; arbitrary pairs were confirmed about as often (4 of 19
   non-identity against 15 of 92 `control_other`; the intervals overlap). The validation rule (§5 there) only looked
   for a link of a fixed sign inside a typed lag range, on calibration weeks, with a 14-value day-shift null and a
   fixed |r| ≥ 0.3. Many links the data may hold were never asked for (ADR-064 §14.5, §14.9).
2. **Control hides links.** `vent_cools_air` read `wrong_sign` (r +0.404: the vents open *because* it is warm), and
   `pipe_heats_air`, `pipe_dries_air` and both setpoint entries were rejected. A feedback loop makes the marginal
   correlation of an actuator and its controlled variable small or of the wrong sign (ADR-064 §12, "control loops
   can reverse a physical sign"). A method that looks only at marginal correlation cannot see these links.
3. **The tenant file.** One Connext greenhouse, one year at 5 minutes (105120 rows, 0 missing on the grid, ADR-064
   §14.2), 13 data columns: outdoor temperature, humidity deficit, relative humidity, plant temperature, air
   temperature, calculated heating temperature (role `setpoint`), pipe 1 and pipe 2, screen 1, leeward vent 2,
   light (W/m²), wind speed, rain (`tests/fixtures/native_july_clearsky.csv:1`, the same header). Rain is dropped at
   parse (`csv_adapter.py:358`); the other twelve become product channels. The crop changeover runs from 2026-11-12
   to 2026-12-25 (ADR-016 A.1). The dates are 2026 because the 2025 data was shifted; the whole year lies in the
   past ("now" is January 2027), so nothing in the method depends on today's date.
4. **What can be reused.** `relation_validation.anomalies` (trailing 7-day time-of-day profile, causal),
   `light_key_of` and `dark_level_of` (day and night as `stuck_tolerant` defines them), `expand_catalogue` (the
   physics labels), the production inventory through `tests/research/relation_graph/inventory.py`, the production
   parse `parse_raw_rows` (light unit conversion), `wilson_interval`. No new dependency is needed: numpy, pandas,
   scipy and scikit-learn are in `requirements.txt`.

## 2. Decision summary

| # | Decision |
|---|---|
| D1 | **Discovery, not validation.** Every pair of channels is tested by every method; the catalogue is used only afterwards, to label each found link `expected` or `new` (§5.5). The catalogue never chooses what is tested, a sign or a lag range |
| D2 | **Data preparation through the production parse**, a regular grid, fixed plausibility ranges, two fixed cleaning rules, a unit check that stops the run on a suspect unit (§3.1) |
| D3 | **Strata**: two periods (A: 2026-01-01 → 2026-07-02; B: 2026-07-02 → 2026-11-12) × season (all, winter, summer by the product's `DEFAULT_SEASON_MAP`) × light (all, day, night). 18 strata (§3.2) |
| D4 | **Seven methods in three families**: association (lagged rank cross-correlation, mutual information), direction (Granger, transfer entropy), controller-aware (partial correlation holding all other channels fixed, correlation with the residual after the controller channels, response to setpoint and actuator steps). Single-third-channel partial correlations are reported as mediator and suppressor diagnostics (§4) |
| D5 | **One null for every method**: the driver shifted by whole days inside its block, which keeps every daily rhythm and breaks the coupling of the same hours. p-values from 99 shifts; Benjamini–Hochberg at q 0.05 per method and period over all pairs and strata (§4.5) |
| D6 | **The second period is the stability check, both ways.** A cell significant in one period is `replicated` when the same method, stratum and sign give p < 0.05 in the other period with a lag within 60 min (§5.2). Amended 2026-12-22 (§15): a link is **found** only when a significant cell is confirmed on the other period at a level divided by the number of cells the pair brings to confirmation, and the pair passes Benjamini–Hochberg over all pairs (§5.1) |
| D7 | **Each link gets strength, lag, direction, confidence** by fixed rules; confidence is `high` or `medium` from the number of method families (amended 2026-12-22, §15; before: `high`, `medium`, `low` from families and replication); `suggestive` pairs, which now include every pair with a significant cell that was not confirmed, are listed apart and not counted as found (§5) |
| D8 | **A null site measures the false-link rate on the real data**: every channel shifted by its own number of days, then association and direction run on it; the count of links it "finds" is reported beside the real count (§5.6) |
| D9 | **No LLM, no paid call.** No module of the new directory imports `src.api.services.llm` or a provider SDK; a test and an acceptance check enforce it |
| D10 | **All fixed values live in one module written by the first task** (`params.py`); later tasks import it and may not edit it (their `files_scope` excludes it). A change after a number was seen needs Eugene's word and a new ADR (§9) |
| D11 | **Owner of the new directory**: qa-engineer, by the `tests/` row, as ADR-064 §10 decided for `tests/research/relation_graph/`; Eugene may move it to ml-engineer (research) before dispatch (§8) |
| D12 | **One run on the Mac by a person** (`SRD-8`), the SN-6 / RG-8 pattern: preflight, run, check, commit four result files (§7) |

Why not extend ADR-064's code: its rules are pre-registered for a different question (does a typed hypothesis hold
well enough to detect a broken link) and its gate recorded `stop`. Changing them after its numbers were seen would be
tuning (ADR-064 §12). This plan asks a new question with its own fixed rules and reuses only helpers whose behaviour
it does not change.

## 3. Data

### 3.1 D2: preparation ("clean and unit fix")

All of this is `prep.py` (`SRD-1`). It reports counts only, never a level.

1. **Parse as the product does.** The file is read in chunks as `cold_run_upload._read_chunks` reads it
   (`src/api/services/cold_run_upload.py:176-183`, the reader kwargs of `_detect_csv_properties`), and each chunk goes
   through `parse_raw_rows` (`src/vendors/csv_adapter.py:425`). So channel keys are the stored keys and the light
   column is in canonical W/m², converted by the product's own code from its header unit (`:515-529`). The detected
   light unit is recorded.
2. **Raw-only channels.** A numeric column that `parse_raw_rows` skips *only* because its lower-cased header holds
   `rain` (`_NON_DATA_PATTERNS`, `:358`) is added from the raw reader (`tests/research/injection/corpus.py`
   `read_raw_csv`, `channel_columns`) with origin `raw_only`. Serial, number, source and id columns stay out. At
   tenant_1 this adds rain, so all 13 measured columns are analysed.
3. **Roles and units from the production inventory** (`tests/research/relation_graph/inventory.py` `site_rows`, the
   F2 harness's upload on a scratch database). A channel without an inventory row (rain) has role
   `not_in_inventory`. Unclassified channels and every status are analysed too: discovery asks the data, not the
   inventory, which channels matter.
4. **Grid.** Duplicate timestamps keep the first row (as `ON CONFLICT DO NOTHING` does). The median interval must
   be `EXPECTED_INTERVAL_MINUTES` (5) and no timestamp may lie off its grid; otherwise the run stops (exit 3). The
   frame is reindexed to the full grid; missing samples are NaN and counted. Nothing is resampled or filled.
5. **Plausibility ranges** per quantity (`PLAUSIBLE_RANGES`, fixed here; the first four are `OOB_LIMITS`,
   `src/config.py:1637-1646`):

   | quantity | range | | quantity | range |
   |---|---|---|---|---|
   | air_temperature, canopy_temperature | −40 … 80 | | vent_position, screen_position | 0 … 100 |
   | relative_humidity | 0 … 100 | | humidity_deficit | 0 … 60 |
   | global_radiation | 0 … 2000 | | vapour_pressure_deficit | 0 … 10 |
   | co2 | 0 … 5000 | | wind_speed | 0 … 60 |
   | pipe_temperature, heating_temperature_setpoint | −10 … 130 | | par | 0 … 3000 |
   | ventilation_temperature_setpoint | −10 … 60 | | rain (raw_only) | ≥ 0 |

   A finite value outside its range becomes NaN and is counted. A channel whose quantity has no range is
   `no_range` and is not range-checked.
6. **Unit check.** A channel is `unit_suspect` when its inventory unit is not `None` and not in
   `QUANTITY_UNITS[quantity]` (`src/vendors/channel_vocabulary.py:100`), or when more than 1 % of its finite samples
   fell outside its range in item 5. **Any `unit_suspect` channel stops the run** (exit 3, one line per channel with
   the reason and the share): a wrong unit is fixed in the data or by a decision, never by the harness. The unit
   table (key, quantity, unit, light source unit, share outside range) is part of the preflight output and of the
   prep report.
7. **Spikes.** On channels of quantity air_temperature, canopy_temperature, relative_humidity, humidity_deficit and
   pipe_temperature only, a single sample whose jumps to both neighbours exceed `SPIKE_FACTOR` (8) × the channel's
   robust SD of first differences (MAD × 1.4826, over the whole year), with opposite signs, becomes NaN. Never on a
   setpoint, an actuator, light, wind or rain: their real steps look like spikes.
8. **Fill artefacts.** A run of at least `FILL_RUN_MIN_SAMPLES` (12, one hour) samples during which at least
   `FILL_SHARE` (half) of the channels of the item-7 quantities plus weather air_temperature have an exactly zero
   second difference at the same time is a gap that something filled by a straight line or a held value. All
   channels become NaN in that run. Counted as runs and samples.
9. **Outside both periods** (the changeover from 2026-11-12, and anything after it) is dropped before any method.

| Option | For | Against | Choice |
|---|---|---|---|
| Production parse plus fixed ranges, two fixed cleaning rules, stop on a suspect unit (chosen) | Units are converted by the product's own code; the cleaning cannot be tuned after the run; a wrong unit stops the run visibly | A real but rare excursion beyond a range is lost; the spike rule can drop a real single-sample event on five quantities | **yes** |
| The raw reader of ADR-064 (`frame.py`) | Already tested | Converts no unit; a lux light column would enter as lux | no |
| Aggressive cleaning (stuck runs, rolling-z outliers) | Removes more faults | A controller holds actuators and setpoints flat on purpose; removing flat runs removes control behaviour, which is what this plan looks for | no |
| Only the 25 clean weeks of ADR-016 A.1 | Weeks known to hold no fault | 25 of 45 usable weeks; period B would hold two winter weeks (41, 42), so winter could not be replicated | no |

### 3.2 D3: periods, seasons, day and night

- **Period A** = 2026-01-01T00:00Z → 2026-07-02T00:00Z (weeks 0–25). **Period B** = 2026-07-02T00:00Z →
  2026-11-12T00:00Z (weeks 26–44; the changeover starts at week 45, ADR-016 A.1).
- **Season** of a sample = `DEFAULT_SEASON_MAP[str(UTC month)]` (`src/config.py:2271-2287`: winter = October to
  April, summer = May to September), imported, never copied. Strata `all`, `winter`, `summer`. Period A holds winter
  January–April and summer May–June; period B summer July–September and winter October to 11 November. Every season
  occurs in both periods, so each can be replicated.
- **Day and night** from the light channel: `relation_validation.light_key_of(nodes)` and `dark_level_of` over the
  weeks of period A (one frame per week, ADR-064 §16.1), then `condition_mask`. Strata `all`, `day`, `night`. No
  light channel: the day and night strata are `untestable` and say so.
- **A stratum selects the target sample** (the response at time t). Lagged driver values may lie outside it. A
  (method, pair, stratum) with fewer than `MIN_STRATUM_SAMPLES` usable target samples (2016, seven days at 5 minutes;
  672 at the 15-minute grid of §4.2) is `untestable` with that reason.
- The **primary stratum** of a period is (season `all`, light `all`).

Timestamps are UTC as the upload path stores them (it localises naive stamps to UTC); a Connext file is in local
time, so "hour of day" and the seasons are shifted by the site's UTC offset. Months are not affected beyond the
boundary hours. Stated, not corrected (§9).

| Option | For | Against | Choice |
|---|---|---|---|
| Chronological halves, product season map (chosen) | A true out-of-time check; every season in both periods; the seasons are the ones the product uses | Winter B is only ~6 weeks; spring and autumn transitions fall inside winter | **yes** |
| Four meteorological seasons | Finer | Each season-period cell would hold 4–8 weeks; replication would test noise | no |
| Odd and even weeks | Balanced seasons | Adjacent weeks share the weather; the second "period" is not a second period | no |

## 4. D4, D5: methods

Every method works on the **anomalies** of the cleaned frame: `relation_validation.anomalies` (value minus the
median of the same time-of-day bin over the 7 days before, `relation_validation.py:123-166`). This removes the shared
daily cycle that made every pair correlate in ADR-064 (§1 item 1) and that ADR-041 §4 met. Before a statistic, each
series is turned into **normal scores** within the stratum (rank, then the standard normal quantile: the Gaussian
copula), so the methods are rank-based and insensitive to units and outliers.

Notation: for an ordered pair x → y, a lag ℓ > 0 means x at t − ℓ against y at t. For an unordered pair the
association scans ℓ from −360 to +360 min; a positive peak lag means the first key (sorted) leads.

### 4.1 Association (family `association`)

- **`xcorr`**: Pearson correlation of the normal scores of x(t − ℓ) and y(t) over target samples of the stratum where
  both are finite, for ℓ = −360 … +360 min in 5-min steps (145 lags), per unordered pair. Statistic T = max over ℓ of
  |r(ℓ)|; reported: T, the sign and lag ℓ* of the peak, n. The surrogates take the same maximum, so the lag search is
  paid for in the null. (Masked FFT sums make this cheap; the worker chooses the implementation, the definition is
  this one.)
- **`mi`**: mutual information in bits, by `MI_BINS` (8) quantile bins per variable, on the 15-minute series of
  §4.2, max over coarse lags −24 … +24 (±6 h). Also reported, not tested: `mi_excess` = MI at its lag minus the
  Gaussian MI implied by r at the same lag (−½ log₂(1 − r²)); a large excess marks a non-monotone link (a vent that
  matters only near closure).

### 4.2 Direction (family `direction`)

Both run on the **15-minute series**: the mean of each 15-minute block of anomalies when at least 2 of its 3 samples
are finite, else NaN (`COARSE_MINUTES`, `COARSE_MIN_FINITE`). Per ordered pair, in both directions.

- **`granger`**: restricted model y_t on y_{t−1…t−p}; full model adds x_{t−1…t−p} (lag 0 is never used: direction).
  p from `GRANGER_ORDERS` (1, 2, 4, 8, 12, 24 steps: 15 min to 6 h) by the smallest BIC of the full model on the
  stratum. Statistic T = ln(RSS_restricted / RSS_full). Ordinary least squares on the normal scores (numpy); the F
  test's p is reported beside the surrogate p and is not used (it assumes independent residuals).
- **`te`**: transfer entropy with `TE_BINS` (4) quantile bins: T = max over ℓ = 1 … 24 steps of
  I(y_t ; x_{t−ℓ} | y_{t−1}), in bits. Nonlinear where Granger is linear; the two are complements, not repeats.

### 4.3 Controller-aware (family `controller`)

Controller channels are those with role `setpoint`, `actuator_state` or `heating_circuit` (`CONTROLLER_ROLES`). At
tenant_1: the calculated heating temperature, both pipes, the screen and the vent.

- **`partial_all`** ("hold the others fixed"): partial correlation of x(t − ℓ) and y(t) given every other channel at
  lags `CONDITIONING_LAGS_MINUTES` (0, 30, 60, 120) before t, on the 15-minute series, for ℓ in
  `CONDITIONAL_LAGS_MINUTES` (0, 15, 30, 60, 90, 120, 180, 240, 300, 360); T = max over ℓ of |partial r|. A link that
  survives this is direct with respect to every measured channel. Why it can unmask a control link: the controller
  moves the actuator *with* the disturbance, so holding the disturbance and the setpoint fixed separates the
  actuator's own effect.
- **`controller_residual`**: y's normal scores regressed on the controller channels other than x at the
  conditioning lags; x(t − ℓ) correlated with that residual over the same ℓ grid; T = max |r|. This is the plant
  equation read the other way: what is left of y after the control moves, against a disturbance or another actuator.
- **`event_response`** ("relations on setpoint changes"; the null was amended on 2026-12-22, §14, and this text is
  the amended rule): only for x with a controller role. **Candidate changes** = 15-minute changes of x (on the
  5-minute grid) whose size is at or above the `EVENT_QUANTILE` (0.95) of |Δ15| of x in the period and above 0.
  **Events** = candidates at least `EVENT_MIN_GAP_MINUTES` (120) after the previous event; up and down events are
  pooled with the response sign-flipped for down events. Response of y at horizon h ∈ 15 … 360 min (15-min steps) =
  mean of y's anomaly over [t₀ + h − 15, t₀ + h) minus its mean over [t₀ − 60, t₀) (`EVENT_PRE_MINUTES`), divided by
  the robust SD (MAD × 1.4826) of y's 6-hour anomaly changes in the period (so it has no unit). The null is not a day
  shift but matched controls:
  - A **control time** of an event is a grid time in the stratum's mask, with the hour of day of the event within
    ±30 min (`EVENT_MATCH_MINUTES`), and at least 120 min (`EVENT_MIN_GAP_MINUTES`), before or after, from **every
    candidate change** of x in the period, whether that candidate became an event or not.
  - An event with at least one control time is **matched**. An event with none is **unmatched** and takes no part
    in the test: it enters neither T nor the null. Both counts are written.
  - T = max over h of |mean response over the **matched** events|; sign and h* reported.
  - Each of `N_SURROGATES` draws (fixed seed) takes one control time per matched event, uniformly from that event's
    control times, with the event's direction, and computes the same statistic with the same maximum over h. So T
    and every null value are means over the same number of times with the same directions.
  - `untestable` (`too_few_events`): fewer than `EVENT_MIN_COUNT` (10) events in the stratum, or fewer than
    `EVENT_MIN_COUNT` **matched** events, or a null without spread (every draw gives the same value).

**Diagnostics, not tests** (reported per found link at its peak lag, in the primary strata): for each third channel z
at its own best lag to y (0 … 360 min), the partial correlation r_xy·z. `mediator` = the z that lowers |r| most, with
the share it removes; `suppressor` = the z that raises |r| most, with the rise. These answer "is light → humidity
only light → temperature → humidity?" and "which channel hides this link?". They carry no p and do not grade.

### 4.4 What each method can and cannot see (stated before the run)

| Method | Sees | Misses or confuses |
|---|---|---|
| xcorr | Monotone links at any lag to 6 h, either sign | Links a controller cancels; a common driver reads as a link |
| mi | Non-monotone links | Weaker than xcorr for linear links; no sign |
| granger, te | Which side predicts the other | Feedback reads `both`; a hidden common driver with different lags reads as direction |
| partial_all | Direct links among the measured channels | Collinear channels (two pipes) share and lose their effect; unmeasured drivers |
| controller_residual | Disturbance links the control hides | Needs controller channels; with none it equals xcorr on y |
| event_response | The effect of a setpoint or actuator step made at a time of day when, on other days, the channel is quiet | A switch made at the same hour every day: it has no control time, so it is left out (§14). Steps at sunrise or sunset share timing with light (matched on hour of day, not on light) |

### 4.5 D5: the null and the error rate

- **Day-shift surrogates.** The driver (x; for an unordered pair the first key) is shifted circularly by d whole
  days inside its **block**: the contiguous span of the stratum's period and season (for season `all` the whole
  period). 1 ≤ |d| ≤ half the block's days. `N_SURROGATES` (99) distinct signed d are drawn with
  `SURROGATE_SEED` (20261216); when the block allows fewer, all are used and the count is reported. The same shifts
  are used for every pair of a block. A whole-day shift keeps the daily rhythm and the season of both series and
  removes the coupling of the same hours (ADR-064 §5.4 used 14 shifts).
- **p-values.** `p_emp` = (1 + #{null ≥ T}) / (1 + N). With N = 99 its floor is 0.01, too coarse for a correction
  over about 1400 tests, so the p used is the **Gaussian tail** `p_tail` = 1 − Φ((T − mean_null) / sd_null); both are
  written. A surrogate distribution far from normal makes `p_tail` wrong in either direction; the null site (§5.6)
  measures the net effect on this file.
- **FDR.** Benjamini–Hochberg at `FDR_Q` (0.05) per method and per period, over every tested (pair, stratum) of that
  method and period. q-values are written. Untestable cells are not tests.

| Option | For | Against | Choice |
|---|---|---|---|
| Day shifts, Gaussian tail of 99 surrogates, BH per method and period (chosen) | One null for all methods; keeps the daily cycle; the lag search is inside the null; FDR fits "as many links as possible" better than a family-wise bound | `p_tail` is an approximation; BH assumes positive dependence among tests, which holds roughly for correlations | **yes** |
| 999 surrogates and empirical p | Exact | Ten times the run time on the Mac, for every method | no |
| Analytic p (Fisher z, F test) | Free | Autocorrelated series at 5 minutes: n overstates the information several hundred times; nearly every pair would pass | no |
| Bonferroni | Strict | Opposite of the goal; with ~1400 tests per method a real but moderate link is lost | no |

## 5. D6, D7, D8: scoring each link

### 5.1 The unit of the report

A **link** is an unordered pair of channels. Its evidence is every (method, direction, period, stratum) cell.

**Amended 2026-12-22 (§15).** The first rule was: found when at least one cell is FDR-significant (q ≤ 0.05) in
period A or in period B. A pair has 60 to about 200 cells, so that rule found nearly every pair (§15.1). The rule
now is:

1. A cell that is FDR-significant (§4.5) is a **significant cell**, as before. It makes its pair a candidate, not a
   link.
2. The **candidates of period P** are the pair's significant cells in P whose **counterpart** is tested. The
   counterpart of a cell is the cell of the other period with the same method, direction, season and light. `k_P` is
   the number of candidates of period P.
3. The **confirmation value** of a candidate is its counterpart's `p_tail` when sign and lag agree as §5.2 says
   (the same sign for a signed statistic; a lag within `REPLICATION_LAG_TOL_MINUTES` when both give one). Otherwise
   it is 1.
4. `pair_p` = the smallest, over both periods and their candidates, of 2 × `k_P` × confirmation value, capped at 1.
   The 2 is the number of periods. A pair with no candidate has `pair_p` 1.
5. `pair_q` = Benjamini–Hochberg over the `pair_p` of **every pair that has at least one tested cell**. The link is
   **found** when `pair_q` ≤ `FDR_Q` (0.05).

So a link is found when the data of one period points at a cell and the other period, which took no part in that
choice, confirms the same cell. The error rate is controlled for pairs, the unit the report counts. No new fixed
value: `FDR_Q`, `REPLICATION_LAG_TOL_MINUTES` and the number of periods already exist.

### 5.2 Replication (the stability check)

A significant cell is **replicated** when the *other* period has, for the same method, the same stratum and
direction: p_tail < `REPLICATION_P` (0.05), the same sign (for the signed statistics: xcorr, partial_all,
controller_residual, event_response) and, where the method gives a lag, a lag within `REPLICATION_LAG_TOL_MINUTES`
(60) of the first. Symmetric: a cell significant only in B can replicate on A. A cell that is untestable in the other
period cannot replicate. The report gives, per link, which cells replicated.

Amended 2026-12-22 (§15): replication at 0.05 per cell describes cells; it no longer decides anything by itself.
The decision is §5.1, which uses the same counterpart, sign and lag conditions at a stricter level. Every found link
has at least one replicated cell, because its confirming cell has p_tail ≤ 0.025.

### 5.3 Strength, lag, direction

- **Strength**: |r| at ℓ* of `xcorr` in the primary stratum of each period (`r_A`, `r_B`), the MI of each period,
  and the largest |r| of any stratum with its stratum. A link found by another method only still shows its xcorr
  figures.
- **Lag**: ℓ* of `xcorr` in the primary stratum of the period where the link is strongest; beside it the lag of
  every significant lagged cell.
- **Direction**, in this order:
  1. `a→b` (or `b→a`) when at least one directional cell (`granger`, `te`, `event_response`) is FDR-significant in
     that direction and none in the other;
  2. `both` when directional cells are significant in both directions (a feedback loop; expected for control);
  3. `lead:a→b` when no directional cell is significant but the `xcorr` peak lag is at least `LEAD_MIN_MINUTES`
     (15) in the primary stratum, with that sign, in every period where it is significant;
  4. `undetermined` otherwise.

### 5.4 Confidence

Families: `association` (xcorr, mi), `direction` (granger, te), `controller` (partial_all, controller_residual,
event_response).

Amended 2026-12-22 (§15). Families are the families with at least one significant cell, as before.

| Grade | Rule |
|---|---|
| `high` | found (§5.1), significant cells in at least 2 families |
| `medium` | found (§5.1), significant cells in 1 family |
| `suggestive` | **not found**, and (basis `unconfirmed`) at least one significant cell, or (basis `weak_both_periods`) some cell has p_tail < `SUGGESTIVE_P` (0.01) in one period and p_tail < 0.05 with the same sign in the other; **listed apart, never counted as found** |

The table before the amendment had `medium` for "at least 2 families without replication" and `low` for "1 family,
not replicated". Both rows described pairs that no second period confirmed. Such pairs are now `suggestive` with
basis `unconfirmed`, and the grade `low` no longer exists. For a found link the old table and this one give the same
grade, because every found link is replicated (§5.2).

Nothing else (strength, the number of strata) changes a grade: one rule, read off the table.

### 5.5 Physics label (against the ADR-064 catalogue)

`expand_catalogue(nodes)` over the production inventory nodes gives the catalogue pairs with their entry
(`relation_catalogue.py:384-421`). For each found link:

- `identity` when a matching entry's kind is `identity` (the deficit and humidity, the deficit and temperature);
- `expected` when (a, b) or (b, a) is a catalogue pair, with `direction_agrees` (yes, no, or `undetermined` when the
  direction is not known), `sign_agrees` (the xcorr sign against the entry's; `either` reads n/a), `lag_in_range`
  (ℓ* inside the entry's lag range) and `condition_agrees` (an entry for `day` or `night` against the light strata
  where the link is significant);
- `new` otherwise;
- `no_role` when a channel is not in the inventory (rain). Catalogue entry 17 `rain_closes_vent` is named beside
  such a link as the nearest entry, but the label stays `no_role`: the catalogue binds by role and quantity.

Also reported: every catalogue hypothesis **not** found (with its best p and its grade if `suggestive`), and, when
`tests/research/results/relation_graph.json` exists, ADR-064's status of the same hypothesis beside it. The
catalogue is still UNVERIFIED (ADR-064 §3.1): "expected" means "the architect's list holds it", not "an agronomist
confirmed it". Every report says so in its second line.

### 5.6 D8: the null site

The same cleaned frame with every channel k (in sorted key order, index i) shifted circularly by `7·(i+1) + 3` whole
days inside each period (`NULL_SITE_SHIFT`): each channel keeps its own daily and seasonal behaviour and loses every
coupling with every other channel. `xcorr`, `mi`, `granger` and `te` run on it in the **primary strata only**, with
the same surrogates and FDR. The count of FDR-significant cells and of pairs with any is reported as
`null_site_links` beside the real site's count for the same methods and strata. It is the empirical false-link
figure of this pipeline on this file; it is a reading, not a pass mark.

Amended 2026-12-22 (§15): "pairs with any significant cell" is the rule §5.1 no longer uses, so that count is now a
reading of the cells only. The false-link figure of the amended rule is the number of pairs that §5.1 finds on the
null site's cells (both primary strata are run, so each cell has its counterpart), beside the same count on the real
site's cells of the same methods and strata. `SRD-7` does not compute it yet (§15.6).

### 5.7 What is committed (ADR-047 D5)

Counts, shares, correlations, partial correlations, MI and TE in bits, Granger log ratios, lags, p and q values,
standardised event responses, channel keys, roles, quantities, units, catalogue ids, settings, dates. **Never** a
level, a slope in channel units, a row, a series, a vendor header, the tenant ids. A `forbidden_keys` check (the
pattern of `tests/research/relation_graph/graph.py`) makes the runner raise.

## 6. The report (no target, no gate line)

`relation_discovery.md` (and its JSON), in this order:

1. The headline counts: links found per grade; per physics label × grade; `suggestive`; the null site's count beside
   the real site's for the same methods and strata; tests run and untestable per method.
2. Directly under it: `catalogue adr-064.1: UNVERIFIED, … entries unreviewed`, built from the module.
3. **The link table**, one row per found link, sorted by grade then strength: channel a, channel b, roles, physics
   label (and catalogue id), strength (r_A, r_B, MI), lag, direction, confidence, families and methods significant,
   replicated (yes / no, which cells), strata where significant (season × light), mediator and suppressor.
4. The catalogue hypotheses not found, with ADR-064's status beside each.
5. The `suggestive` pairs, each with its basis (`unconfirmed`, `weak_both_periods`), its `pair_p` and `pair_q`
   (amended 2026-12-22, §15).
6. Per stratum: the number of found links with a significant cell in it, so the day / night and winter / summer
   differences are visible.
7. Prep: the unit table, the counts of every cleaning rule, rows, missing samples, weeks per period and season.
8. The limits of §9 that apply.

There is **no met / not met line and no stop rule**: the goal is a map of the relations, not a go for a product.
What follows from it is Eugene's decision after he reads it (§11).

## 7. D12: the run on the Mac

`SRD-8`, run by a person (the RG-8 pattern), in a detached worktree at `origin/agent/SRD-7`:

1. `--preflight`: prints `frame:` (interval, rows, missing, off grid), the unit table, `plan:` (channels, pairs,
   tests per method) and an estimated wall time from timing one pair; writes nothing. Exit 3 on any block rule.
2. The run: `run_discovery --out-dir <results> --jobs <cores − 1>`; resumable from a work directory outside the
   repository; prints the wall time per stage.
3. `check_report` on the JSON (no tenant file needed).
4. Commit four files with `git add -f` (`.gitignore` has `results/`): `relation_discovery_prep.json`,
   `relation_discovery_tests.json`, `relation_discovery.json`, `relation_discovery.md`.

If the preflight estimate is above 12 hours, the person stops and reports it: the architect then cuts strata or
surrogates in a new pass, **before** any figure exists. The tenant file must have the sha256 recorded in
`tests/research/results/real_data_check.json` (the file every earlier run used).

## 8. Ownership (D11)

| Path | Owner (`CLAUDE.md` table) |
|---|---|
| `tests/research/relation_discovery/` (new) | qa-engineer (row `tests/`) |
| `tests/research/results/relation_discovery_*` (force-added) | qa-engineer (row `tests/`) |
| this ADR, `.agents/tasks.json` | architect |

**The ownership point the goal raised.** The goal says "ml-engineer research owns `tests/research/relation*/`". The
`CLAUDE.md` row is narrower: ml-engineer (research) writes `tests/research/relation/`, `foundation/` and `lstm/` for
the ADR-029 spikes RR-3 … RR-8 only, and a `files_scope` prefix `tests/research/relation/` does not cover
`tests/research/relation_discovery/`. So the new directory falls under the `tests/` row, exactly as ADR-064 §10
decided for `tests/research/relation_graph/` (the RG-5 … RG-7 harness that this plan reuses). No edit point is
without an owner.

| Option | For | Against | Choice |
|---|---|---|---|
| qa-engineer by the existing `tests/` row (chosen) | The table as it stands; the PreToolUse hook already allows it; the same owner as the harness it reuses; same model (Opus) | The work is statistics, which ml-engineer owns in `src/models/` | **yes** |
| ml-engineer (research): a new row `tests/research/relation_discovery/` and its result files | Matches the goal's wording; the statistician owns the statistics | Needs the orchestrator to edit `CLAUDE.md` and the hook table before dispatch; the result files then need a row too | Eugene's choice; if he takes it, the architect changes only `assignee` of `SRD-1` … `SRD-8` (`files_scope` stays) |
| Put it inside `tests/research/relation/` | Covered by the ml research prefix | That row is scoped to the ADR-029 spikes; mixing a new study into the spike package muddles both | no |

## 9. Risks and limits

- **Fixed values without data.** Every number in §3–§5 (ranges, 8 × spike, 1 h fill runs, 5 / 15-min grids, 6 h,
  bins, BIC orders, 0.95 event quantile, 99 surrogates, q 0.05, p 0.05 / 0.01, 60-min lag tolerance) is typed here
  before any run, not taken from a source. They are fixed so they cannot be tuned. A second run with other values
  is a new, in-sample decision and needs Eugene's word.
- **Multiplicity.** About 78 pairs (156 ordered) × 9 strata × 7 methods × 2 periods. BH of §4.5 controls the
  expected share of false **cells** among the significant cells of one method and period. It does not control pairs:
  a pair has up to about 200 cells. Amended 2026-12-22 (§15): the found rule of §5.1 controls the share of false
  pairs among the found pairs, by confirmation on the other period. Its limits are in §15.5.
- **The anomaly transform hides slow links.** A 7-day trailing profile removes the daily cycle and leaves weather
  swings of hours to days; a link that acts only through the daily cycle (light → temperature *as a daily shape*)
  is removed with it. ADR-064's `radiation_heats_air` still confirmed on the same anomalies, so not every such link is
  lost. Stated, not corrected.
- **Common drivers.** Two channels driven by the weather correlate without a link between them. `partial_all`
  separates them only when the driver is measured.
- **Two pipes and one setpoint** are close to collinear; `partial_all` may show neither pipe as direct. The
  diagnostics name the channel that takes the effect.
- **Events at fixed hours.** Screens and vents move at sunrise and sunset; matching on hour of day controls the
  clock, not the light that day. An event response that is really a light response can pass.
- **Scheduled switches are not tested by `event_response`** (§14, added 2026-12-22). A day/night heating switch at
  the same hour every day has no control time and is left out of the test. `event_response` then reads only the
  steps made at unusual times, which may be few, and which an operator or the climate computer may have made
  because of the weather. Many `event_response` cells may be `untestable`.
- **UTC, not local time** (§3.2): hours of day are shifted by the site's offset; it changes nothing for the methods
  (they compare like with like) but a reader must not read "day" as clock hours.
- **One site, one vendor, one year**, as every earlier study. Period B is not unseen by every earlier study, but it
  is unseen by this method's choices.
- **Run time is not known.** The preflight estimates it; above 12 h the run stops before a number exists (§7).
- **The catalogue is unverified** (ADR-064 §3.1); `expected` and `new` are relative to an unreviewed list.
- **"As many as possible" against "true".** The plan maximises the number of links *at a controlled error rate*.
  Lowering q, dropping the replication or counting `suggestive` pairs would find more and mean less; those choices
  are fixed now.

## 10. Tasks

One stack, each task on the branch of the one before it (the RG pattern), so nothing is merged into `main` before
the whole harness has passed; the person's run is last.

| Task | Owner | Base | What |
|---|---|---|---|
| `SRD-1` | qa-engineer | `origin/main` | `params.py` (every fixed value of this ADR), `prep.py` (§3), `synthetic.py` (a simulated site with planted links for every later test) |
| `SRD-2` | qa-engineer | `agent/SRD-1` | `nulls.py` (surrogates, p, BH, the null site) and `association.py` (xcorr, mi) |
| `SRD-3` | qa-engineer | `agent/SRD-2` | `direction.py` (granger, te) |
| `SRD-4` | qa-engineer | `agent/SRD-3` | `conditional.py` (partial_all, controller_residual, mediator and suppressor diagnostics) |
| `SRD-5` | qa-engineer | `agent/SRD-4` | `events.py` (event_response) |
| `SRD-6` | qa-engineer | `agent/SRD-5` | `links.py`: found, replicated, strength, lag, direction, confidence, physics label (§5) |
| `SRD-7` | qa-engineer | `agent/SRD-6` | `run_discovery.py` (preflight, stages, jobs, resume, null site), `report_markdown.py`, `check_report.py` |
| `SRD-8` | qa-engineer's files, **run by a person on the Mac** | `agent/SRD-7` | The run on the tenant file; four result files |

`SRD-3`, `SRD-4` and `SRD-5` share no file and depend in content only on `SRD-1` and `SRD-2`; they sit in one line
only so that `SRD-6` has one base. If speed matters more, the orchestrator may ask the architect for a second line.
One pull request for `SRD-1` … `SRD-8` after the code review, a green CI full suite and Eugene's yes; it adds files
under `tests/research/` only.

## 11. Questions for Eugene

1. **Go for dispatch?** Nothing is dispatched before it.
2. **Owner of the new directory** (§8): qa-engineer (as planned) or ml-engineer (research) with a new `CLAUDE.md`
   row. If the latter, before `SRD-1` is dispatched.
3. **"Unit fix"**: the plan converts units with the product's own parse and stops on a suspect unit (§3.1 items 1
   and 6). If you meant a specific known defect in the file (a column in the wrong unit, a known scale error), name it
   and the column before `SRD-1`; it then becomes one fixed rule in `params.py`, not a harness repair after the run.
4. **After the report**: an AI agronomist review of the `new` links (the agronomist agent, `docs/agronomy/`, no
   paid API) would say which of them make greenhouse sense. Not planned; a separate brief after `SRD-8` if you want
   it.

## 12. Amendment, 2026-12-16: the peak lag of an integrating link (SRD-2)

**What happened.** The `SRD-2` worker stopped (`blocked`, its report `tasks/done/worker-SRD-2.json`) on one
assertion of `test_xcorr_finds_the_planted_lag_and_sign`: the xcorr peak of light → temperature on the simulated site
had to lie within 10 min of the planted 30-min delay. The peak is at 50 min in both periods on seed 0 (45 and 55 on
seeds 1 and 2). Sign, lead direction and significance all held. The worker did not loosen the test, and it could not
edit the simulator (`synthetic.py` belongs to `SRD-1`).

**Decision (Eugene, 2026-12-16).** `synthetic.py` and `params.py` stay unchanged. For a link where the response
integrates the driver, the acceptance allows the xcorr peak lag to be **20 to 60 min after the planted delay**:
planted + 20 ≤ `lag_minutes` ≤ planted + 60. The planted delay is read from `synthetic.truth`, never typed. For
light → temperature (30 min) that is 50 … 90 min. No method, fixed value or simulator changes.

**Why the wider window is honest, not tuning.**
- The simulated temperature follows light through a delay d and then a first-order thermal response (time constant
  about 3 h). Its response to light is zero before d, then decays from d.
- If light anomalies were white noise, the cross-correlation peak would sit exactly at d. They are not. The cloud
  factor is AR(1) and the light curve is smooth. Smoothing a one-sided, decaying response with the driver's own
  autocorrelation moves the peak **later** than d, never earlier.
- So ℓ* of `xcorr` measures where the coupling peaks, not the transport delay. For an integrating link the delay is a
  lower bound on the peak, not its location.
- The test still requires the sign, that light leads, FDR significance and a bounded lag. It now tests what xcorr
  defines (§4.1), not a property xcorr does not have.
- This changes no pre-registered value of §9. The figure that prompted it came from the simulated site, not from the
  tenant file, and no tenant figure exists.

**What this means for the report (a limit added to §9).** The `lag` column of §5.3 and §6 is the peak lag of the
cross-correlation. On the real file, a slow response (air temperature to light or to the pipes, humidity to
ventilation) shows a lag later than its physical delay. A reader must not read it as the delay. The same applies to
`lag_in_range` against the catalogue's ranges (§5.5): a `no` there can mean slow dynamics rather than a wrong entry.
Replication (§5.2) compares a link's lag between the two periods, not with a planted value, so it is unaffected.

**Measured margin, stated.** On seed 0, which the test uses, the measured 50 min lies exactly on the lower edge
(planted + 20). Seed 1 measured 45 min and would fall below it. The result is deterministic for seed 0, so the test is
stable, but the lower bound has no slack. If Eugene prefers slack, the window can start at the planted delay instead
(30 … 90 min) without breaking the physics argument above, because the peak is never earlier than the delay. That
switch is one word in `SRD-2`'s acceptance.

**Other tasks checked.** `SRD-3` … `SRD-7` assert no lag against a planted delay:
- `SRD-3` (Granger, TE) tests direction only.
- `SRD-4` tests sign, T against the marginal r, and the mediator.
- `SRD-5` tests sign only and asserts no h*.
- `SRD-6`'s end-to-end test asserts only that each planted direct link is found; its lag rules use made-up cells.
- `SRD-7` has no synthetic lag check.

None is amended. Only `SRD-2`'s spec and acceptance change. Its `status`, `passes` and `attempts` stay untouched.

## 13. Amendment, 2026-12-16: the mediator of light → humidity on the simulated site (SRD-4)

**What happened.** The `SRD-4` worker stopped (`blocked`, its report `tasks/done/worker-SRD-4.json`, commit
`51ca3e0c` on `agent/SRD-4`) on `test_mediator_of_light_humidity_is_temperature`. It computed `diagnostics` as §4.3
defines it: the z that lowers |r| most. On the simulated site, seed 0, that channel is `vent`. Vent removes a share of
0.630 of |r| over the 70-day period and temperature 0.375. In the two 35-day halves vent removes 0.698 and 0.572,
temperature 0.428 and 0.364. Every other criterion held. The worker did not write the test, because passing it would
have meant changing the code or the expected value.

**Decision (Eugene, 2026-12-16).** The test accepts **temperature or vent** as the mediator. `synthetic.py`, `params.py`
and the definition of `diagnostics` in §4.3 stay unchanged.

**Why both are right.** The simulator plants two paths from light to humidity. Light heats the air, and temperature
lowers humidity (lag 0). Light heats the air, warm air opens the vent, and the vent lowers humidity (15 min later).
`truth`'s phrase "indirect, through temperature" names only the first path. The vent is the last channel before
humidity on the second path, and it is a clipped, held function of temperature. So holding the vent fixed removes
more of the light–humidity link than holding temperature fixed. The mediator §4.3 reports is the **single strongest**
third channel. It is not "the" mechanism, and on a chain it can be a channel downstream of the one a reader expects.
Accepting either channel on a planted path checks what `diagnostics` defines. The test still fails when the mediator
is a channel with no planted path, in particular an uncoupled one (`daily_only`, `noise_only`). A made-up single
chain (x → m → y plus an unrelated z, the worker's `test_mediator_is_reported_on_a_made_up_chain`) keeps an exact
check: there the mediator must be m.

**What this means for the report (a limit added to §9).** The `mediator` column of §6 names the one third channel
that removes the most of |r|. Where a link runs through several measured channels, such as a controller loop, that
can be the channel nearest the response rather than the first step. Read it as "a channel on the path", not as "the
path". This changes no pre-registered value. The figure came from the simulated site, and no tenant figure exists.

**Other tasks checked for the same assumption.**
- `SRD-5` asserts no mediator. Its synthetic checks are heating_sp → pipe and made-up series.
- `SRD-6` asserts only that each planted **direct** link is found and that the uncoupled pair is not. Light → humidity
  is indirect, and its report lists grade, direction and label, not the mediator.
- `SRD-7` fills `diagnostics` and checks that the Markdown matches the JSON. It asserts no mediator value.

None is amended. Only `SRD-4`'s spec and acceptance change. Its `status`, `passes` and `attempts` stay untouched.

## 14. Amendment, 2026-12-22: the matched-control null of `event_response` (SRD-5)

- Decider: architect, on the orchestrator's goal of 2026-12-22. Eugene confirms it by dispatching `SRD-5` again, or
  overrules it before that.
- Read for this amendment: `tasks/done/worker-SRD-5.json`; the worker's draft
  `.claude/worktrees/SRD-5/tests/research/relation_discovery/events.py` (commit `0fd296f1`, as the goal names it);
  `synthetic.py:100-111` (the setpoint), `params.py:86-97`, `nulls.py:32-42` (`REASONS`) and `:180-198`
  (`p_values`) in the main checkout. Not run: any command (the architect has no shell).

### 14.1 What happened

The `SRD-5` worker stopped (`blocked`). §4.3 said "at least 120 min from any event" and did not say what happens
when an event has no such time. On the simulated site the heating setpoint switches at 06:00 and 18:00 UTC every
day (`synthetic.py:101-102`) and also steps at random times every 2 to 5 days (`:106-110`). The worker measured
(seed 0, 19 surrogates):

| Reading of §4.3 | Periods | Events | Matched | heating_sp → pipe |
|---|---|---|---|---|
| As written: T over all events, null over the matched controls only | A (35 days) | 76 | 6 | T 0.603, p_tail 0.76 |
| The same | B (35 days) | 77 | 42 | T 0.394, p_tail 1.0 |
| T and null over matched events; gap from accepted events | one of 70 days | 153 | 82 | T 0.564, p_tail 1.0 |
| T and null over matched events; gap from every candidate change | one of 70 days | 153 | 14 | T 1.061, h* 105, p_tail 0.0023 |

The worker did not choose a reading, because the last one was found after the results were seen. The rules below are
decided from what a control is for, and §14.3 says how they are kept apart from that result.

### 14.2 Decisions

**(1) An event with no control time is left out of the test.** It is `unmatched`: it enters neither T nor the null.
The cell is `untestable` (`too_few_events`) when fewer than `EVENT_MIN_COUNT` events are matched.

- A control answers one question: what does y do at this hour of day when x does not step? For a switch made at the
  same hour every day, the data never shows that. No rule can estimate the null for such an event; it can only
  borrow times that differ in the hour or that hold a step.
- The same switch also carries almost no signal here. Every method works on anomalies: the value minus the median of
  the same time of day over the 7 days before (§4). A response that repeats at 06:00 every day is part of that
  median and is removed. This follows from the definition, and the worker's figures agree with it (T 0.60 over all
  76 events).
- `EVENT_MIN_COUNT` now applies to the events the statistic uses. Ten events of which two are matched would be a
  test on two.
- A null without spread (every draw gives the same value) also makes the cell `untestable`. Otherwise `p_values`
  returns `p_tail` 0.0 for it (`nulls.py:194-197`) and the cell would read as significant with no null behind it.

| Option | For | Against | Choice |
|---|---|---|---|
| Leave unmatched events out of T and the null (chosen) | Tests only what the data can answer; the usual rule of a matched design | Fewer events; the tested events are not typical of all events | **yes** |
| Keep them in T, null from the matched ones (§4.3 as written) | No event is lost | T and the null are means over different numbers of times, see (3) | no |
| Widen the hour match until a control exists | Every event gets a control | Changes a fixed value after a figure; a control at another hour no longer holds the daily rhythm | no |
| A day-shift null for unmatched events | Defined for every event | A daily switch shifted by whole days lands on the same switch: the null equals the statistic | no |

**(2) The 120-minute gap of a control is measured from every candidate change of x, not only from accepted events.**

- A control must be a time when x did not step. The gap rule between *events* drops a candidate that comes less than
  120 min after an event, so that one step is not counted twice. The dropped candidate is still a real step of x.
- Measured from accepted events only, such a step is a legal control. The worker saw exactly this in period B: on a
  day when a random step came less than 120 min before 18:00, the 18:00 switch was dropped as an event and became a
  control. 42 "controls" sat on real setpoint steps. A null built from treated times is not a null.
- The detection of events itself does not change.

| Option | For | Against | Choice |
|---|---|---|---|
| Gap from every candidate change (chosen) | A control holds no step of event size within 120 min | Fewer control times, so more unmatched events | **yes** |
| Gap from accepted events only | More control times | Controls can sit on a step of x | no |

**(3) T and the null use the same matched events.** One control per matched event in each draw, with that event's
direction; the same statistic and the same maximum over h.

- T is the largest |mean| over 24 horizons. The size of such a maximum depends on how many times are averaged: a
  mean of 6 varies far more than a mean of 76. With different counts the null is wider or narrower than T for a
  reason that has nothing to do with x. In period A the null of 6 controls was wider than T of 76 events, hence
  p_tail 0.76 for a planted link.
- The cell's `n` is the number of matched events. `extra` holds `n_events` (in the stratum), `n_matched`,
  `n_unmatched`, `n_up` and `n_down` (of the matched events), and `control_days_fewest` and `control_days_typical`:
  the smallest and the median number of distinct days that hold a control time, over the matched events. These are
  counts (§5.7).

**(4) Limits for the tenant's day/night heating switches.** Stated before the run on the tenant file; no tenant
figure exists.

- A heating switch at the same hour every day is unmatched and is not tested by `event_response`. This is not a
  finding that the switch has no effect.
- `event_response` at tenant_1 therefore reads the steps made at hours where the channel is quiet on other days:
  manual changes, changes of the schedule, switch times that move by more than about 90 min inside one stratum.
  How many there are is not known. Many cells may be `untestable`; that is a result, counted under `too_few_events`.
- Those steps are not random. Someone, or the climate computer, may have made them because of the weather. The
  control matches the hour and the stratum, not the weather. A significant cell means "y moves after unusual steps
  of x", not "a step of x always moves y by this much".
- The relation carried by the daily schedule itself is outside every method of this plan: the anomaly transform
  removes anything that repeats at the same hour (§9, "the anomaly transform hides slow links").
- A matched event with control times on few days has a thin null, and `p_tail` can be too small.
  `control_days_fewest` shows it per cell. No threshold is set on it: that would be a new fixed value, and
  `params.py` does not change. The null site (§5.6) does not cover `event_response`, so this risk is not measured.
- The tenant's setpoint is a *calculated* heating temperature. If it ramps instead of stepping, its candidates are
  the largest 5 % of its changes at many hours, and more events may be matched. Not known before the run.

### 14.3 Why this is not tuning

- No fixed value changes. `params.py` and `synthetic.py` stay as they are.
- Each rule is argued from what a control and a null must be, and each one makes the test stricter on real data:
  fewer events, fewer control times, more `untestable` cells.
- The rules coincide with the worker's last variant, whose figure was seen. So the acceptance does not rest on that
  figure. The synthetic check moves to a configuration nobody has run: `synthetic_site(days=140, seed=0)` as one
  period, with the full `N_SURROGATES`. A different length draws different random numbers from the start, so this
  is new data.
- Why 140 days: under rule (1) a 35-day period holds about 7 matched setpoint steps (fewer than 10: `untestable`,
  correctly), and the 70-day period held 14 on seed 0. Twice the default length gives the test room above the floor
  of 10. The number of matched events on 140 days is not known and is reported, not required.
- If heating_sp → pipe is not significant there, that is a finding about the method. The worker reports the
  figures and stops; nobody changes a rule, a seed or the length to pass.

### 14.4 What changes in `SRD-5`

Only `SRD-5`'s spec, acceptance, notes and status (back to `todo`; `attempts` stays 0).

- `events.py`: `candidate_changes` is public; control times keep the gap from every candidate; unmatched events are
  left out of T and the null; the three `untestable` cases of §4.3; the `extra` counts of (3). The draft of commit
  `0fd296f1` may be kept and amended. It already draws one control per matched event; it computes T over all events
  and measures the gap from accepted events, and both change.
- `test_events.py`: the 140-day check; the uncoupled channels of `synthetic.truth` not significant; a made-up
  fixed-hour daily switch is `untestable`; controls avoid dropped candidates; T and the null get the same events.

**Other tasks checked.**
- `SRD-6` reads cells only. Its end-to-end test asks that each planted direct link is found by any method; heating_sp
  → pipe is found by Granger (`SRD-3`, passed). With its own shorter periods the `event_response` cells of
  heating_sp may be `untestable`, which its rules already handle.
- `SRD-7` counts cells per method and `untestable` per reason. No new reason is added (`too_few_events` is in
  `nulls.REASONS`). The new `extra` names are none of its forbidden keys.
- `SRD-8` reports what the run gives.

None is amended.

## 15. Amendment, 2026-12-22: a link is found when the other period confirms it (SRD-6)

- Decider: architect, on the orchestrator's goal of 2026-12-22. The worker called a change of §5.1 "a design change
  for Eugene", and it is one: Eugene confirms it by dispatching `SRD-6` again, or overrules it before that. §15.3
  gives the alternative he is most likely to weigh.
- Read for this amendment: `tasks/done/worker-SRD-6.json`; the worker's files in `.claude/worktrees/SRD-6/`
  (the goal names commit `5612d633`): `links.py` (all), the test names and the end-to-end configuration of
  `test_links.py:573-596`, `nulls.py` (all), `synthetic.py` (all); the task records `SRD-6`, `SRD-7`, `SRD-8`.
  Not run: any command (the architect has no shell).

### 15.1 What happened

The `SRD-6` worker stopped (`blocked`). `links.py` implements §5 as written, 13 rule tests pass, and one assertion of
the end-to-end test fails: on the simulated site the pair `daily_only` / `noise_only`, two channels coupled to
nothing, is found with grade `medium`. The worker changed no seed, period or rule.

Measured by the worker (`synthetic_site(start=2026-04-01, days=140, seed=0)`, two periods of 70 days, season `all`
× light all / day / night, 19 surrogates, all seven methods):

| Reading | Value |
|---|---|
| Pairs found, of 36 | 33 |
| Pairs that hold an uncoupled channel and are found, of 15 | 12 (9 `medium`, 3 `low`, none `high`) |
| Of those 12, replicated in the sense of §5.2 | 1 (`noise_only` / `vent`, direction family only) |
| `daily_only` / `noise_only` | found, 8 significant cells, 5 methods, 3 families, 6 of the 8 cells in period B, not replicated |
| Tested cells of that pair | 60 |
| Share of cells of uncoupled pairs that are FDR-significant, per method | 0.0 to 0.089 |

Two causes, both visible without these figures:

1. **The error rate was controlled for the wrong unit.** BH of §4.5 bounds the share of false cells among the
   significant cells of one method and period. The report counts pairs. When most pairs are really coupled, BH
   rejects many cells and its threshold on p moves close to q itself, so a cell of an uncoupled pair passes with a
   chance of a few percent. A pair has 60 cells on the simulated site and up to about 200 on the tenant file. "Any
   of them" is then close to certain. This holds with perfect p-values.
2. **Agreement of methods is not independent evidence.** All seven methods read the same two series in the same
   period. When two uncoupled series happen to move together for some days, cross-correlation, mutual information,
   Granger and the partial correlations all see it. Six of the eight significant cells of the uncoupled pair lie in
   period B. So the old row "`medium`: at least 2 families without replication" graded one chance event as if it
   were several.

The only evidence in this design that is independent under "no coupling" is the other period: it is a different
stretch of time. D6 already made it the stability check. The old rule used it for the grade and not for the
decision.

### 15.2 Decision

**A link is found when a significant cell of one period is confirmed by its counterpart in the other period, at a
level divided by the number of cells the pair brings to confirmation, and the pair passes Benjamini–Hochberg at
`FDR_Q` over all pairs.** The exact rule is §5.1 (steps 1 to 5). The grades become `high` (2 or more families) and
`medium` (1 family); a pair with a significant cell that is not found is `suggestive` with basis `unconfirmed`
(§5.4).

Why each part is there:

- **Confirmation on the other period** answers cause 2. The candidates of period A are chosen from A's data alone
  (BH of §4.5 runs per method and period). Period B did not take part in that choice, so each candidate's
  counterpart in B is an ordinary single test.
- **The factor `k_P`** answers the multiplicity inside the pair. A pair that brings `k_A` candidates to period B
  gets `k_A` tries there. Multiplying by `k_A` (Bonferroni) holds under any dependence between the cells, and the
  cells of a pair are strongly dependent (nested strata, seven methods on one sample). A pair with one candidate
  pays nothing; a pair with many pays for each.
- **The factor 2** is for the two ways of confirming (A's candidates on B, B's on A). Half of the level goes to each.
- **BH over the pairs** makes the statement the report needs: among the found links, the expected share of
  uncoupled pairs is at most `FDR_Q`. It is the procedure and the q of §4.5, applied to the unit the report counts.
  Every pair with a tested cell is in the family; a pair with no candidate enters with `pair_p` 1.
- **Sign and lag** must agree as in §5.2. A counterpart of the other sign or at another lag confirms nothing.

Why `pair_p` is a p-value. Take a pair that is uncoupled in both periods. Fix period A's data: the candidates and
`k_A` are then fixed. For each candidate the chance that its counterpart in B has p_tail ≤ t / (2 `k_A`) is at most
t / (2 `k_A`), so the chance that any does is at most t / 2. The same holds for B's candidates on A. Together:
P(`pair_p` ≤ t) ≤ t. This needs two things: the two periods are independent for an uncoupled pair, and `p_tail` is
valid at the level t / (2 `k_P`). §15.5 says how far each holds.

What the rule does to a real link. A strong link is significant in many cells of both periods; its counterparts
have very small p, and a factor of 2 × `k_P` changes nothing. A weak link with two candidates needs one counterpart
at p ≤ 0.0125 where the old replication asked for 0.05. A link that is real in one period only is not found; it is
listed as `suggestive` (`unconfirmed`) with its cells, families and `pair_p`. Every season lies in both periods
(§3.2), so a winter-only or summer-only link can still be confirmed in its own stratum.

### 15.3 Alternatives

| Option | For | Against | Choice |
|---|---|---|---|
| Confirm on the other period, Bonferroni over the pair's candidates, BH over pairs (chosen) | Uses the one independent replicate the design has; valid under any dependence between a pair's cells; the level a null pair must reach stays moderate (0.05 / 2k with a small k), where `p_tail` is nearest to right; no new fixed value | A link real in one period only is `suggestive`, not found; fewer links than before | **yes** |
| One p per pair inside a period (Simes or Bonferroni over all the pair's cells), then BH over pairs | Keeps a link of one period as found; the grade table stays | A pair's 60 to 200 cells put the needed p near 0.05 / 200. That is far below 1 / (N + 1) = 0.01, the resolution of 99 surrogates, so the decision would rest on the Gaussian tail alone. For a right-skewed statistic (Granger's log ratio, MI, TE, a maximum over lags) that tail is too small: for a chi-square with 1 degree of freedom, the point it calls 2.5e-4 has a true tail of about 0.015. It also leaves the second period unused for the decision | no; the one Eugene may prefer if single-period links matter more than the error rate |
| At least 2 families, or at least n methods, in one period | Simple; reads well | Cause 2: the methods share the sample, so their agreement has no error bound. The seen uncoupled pair has 3 families | no |
| Found = replicated as §5.2 stands (0.05 per cell, no correction) | Simplest change | Each candidate gets its own 5 % try: a pair with k candidates has up to k × 5 %. No statement about the share of false links | no |
| One BH over the cells of all methods and periods together | One threshold | Still controls cells, not pairs (cause 1) | no |
| Keep the rule; report the uncoupled pair instead of asserting it (the worker's options a and b) | No design change | The headline count of the report would be mostly chance: 12 of 15 uncoupled pairs were found | no |
| Many more surrogates and the empirical p with a correction over the pair's cells | Exact p-values | A level of 2.5e-4 needs several thousand surrogates per cell; §4.5 already rejected 999 for run time; changes `params.py` | no |

### 15.4 Why this is not tuning

- The rule is argued from the unit of the report and from which evidence is independent. No fixed value changes.
  `params.py`, `synthetic.py` and `nulls.py` stay as they are.
- It is stricter: every link it finds was found by the old rule and replicated by §5.2; it can only remove links.
- The worker's figures were seen, and they bear on the rule. On the seen run `daily_only` / `noise_only` was not
  replicated at 0.05, so the new rule would not find it there. `noise_only` / `vent` was replicated at 0.05; whether
  it passes the divided level is not known. So the acceptance must not rest on that run.
- The end-to-end check moves to **seed 6** (the task's number; no report names a run on it). Everything else the
  worker fixed before its run stays: start 2026-04-01, 140 days, two periods of 70 days, season `all` × three light
  strata, 19 surrogates, all methods. Only a new seed gives new random numbers for every channel: with the same seed
  and another length, the first series drawn (the cloud factor, `synthetic.py:93`) would start with the same values.
- The assertion keeps its first wording: every planted direct link is found and `daily_only` / `noise_only` is not.
  If either fails on seed 6, that is a finding about the rule or about `p_tail`. The worker reports the cells and
  stops; nobody changes the seed, a period, the surrogate count or the rule to pass.
- The rule's own claim is tested apart from the simulator, on made-up cells with p-values that are valid by
  construction (uniform for uncoupled pairs): there the old rule finds most uncoupled pairs and the new one keeps
  their share among the found links at or below `FDR_Q`.

### 15.5 Limits (added to §9)

- **`p_tail` is an approximation, and the rule cannot repair it.** It treats the mean and SD of N surrogates as
  known, and it assumes a normal null. Both make it too small in the far tail, more so with 19 surrogates than with
  99, and more so for the right-skewed statistics. The rule is built so that an uncoupled pair is judged at a
  moderate level (it brings few candidates). A pair that is really coupled in one period and brings many candidates
  is judged deeper in the tail; a false confirmation there calls a one-period link a two-period link. It does not
  invent a link between uncoupled channels.
- **The single assertion on one uncoupled pair can fail by chance.** With valid p-values an uncoupled pair is found
  with a chance of at most about 5 %; with 19 surrogates it is somewhat more. A failure is reported, not repaired
  (§15.4).
- **The periods are nearly, not exactly, independent.** The anomaly profile of the first week of period B uses the
  last week of A (§4). The effect is one week in about nineteen.
- **BH over pairs assumes positive dependence between pairs**, as §4.5 does between cells.
- **The significant cells of a found link are still cell-level.** Families, strata, direction and the lag list of a
  found link are read from all its significant cells (§5.3, §5.4), not only from the confirmed one. A found link's
  second family can be a chance cell. `high` therefore means "confirmed, and seen by more than one kind of method",
  not "confirmed twice".
- **Fewer links.** The goal is as many links as possible at a controlled error rate. Pairs that one period shows
  and the other does not confirm are in the report, under `suggestive`, with everything a reader needs to weigh
  them. They are not in the headline count.
- **A better `p_tail` is a separate decision.** A Student-t tail for the finite surrogate count, or a transform of
  the skewed statistics before the tail, would change `nulls.p_values` (`SRD-2`, passed) and every q of the run. Not
  decided here. If Eugene wants it, it is a new amendment before `SRD-8`, while no tenant figure exists.

### 15.6 What changes in `SRD-6`, and the check of `SRD-7` and `SRD-8`

`SRD-6`: spec, acceptance, notes and status (back to `todo`; `attempts` stays 0). The draft of commit `5612d633`
may be kept and amended. Against that draft:

- `links.py:135-146` (`found_pairs`: any significant cell) becomes the rule of §5.1, exposed as
  `pair_decisions(cells)` so that it can also be applied to the null site's cells. BH is `nulls.bh_qvalues`
  (`nulls.py:206-217`), imported.
- `links.py:268-277` (`grade`) and `:47` (`GRADES`): `high` and `medium` only.
- `links.py:298-307` (`_suggestive`): adds the basis `unconfirmed`, with `pair_p`, `pair_q`, the candidate counts,
  families, methods and strata of the pair.
- `links.py:528-529` (`significant_per_stratum`): counts found links only.
- Each link gains `pair_p`, `pair_q`, `candidates` and `confirming_cell`; the counts gain `pairs_tested` and
  `unconfirmed`. Strength, lag, direction, the physics label and `missed` keep their rules and read the new found.
- `test_links.py`: the confirmation rules on made-up cells, the error-rate test on made-up cells, the end-to-end
  test on seed 6.

**`SRD-7` and `SRD-8` were checked against the old rule. Both name it. Neither is edited here: the goal says to
touch no other task. Both are `todo` and cannot start before `SRD-6` passes, so the architect amends them in a
separate pass before `SRD-7` is dispatched.**

| Task | Where it rests on the old rule | What it needs |
|---|---|---|
| `SRD-7` | Spec, `headline.null_site`: "significant cells and pairs with any significant cell on the null site". That is the old found rule. It can still be computed, but it is no longer the false-link figure (§5.6) | Add: the pairs `links.pair_decisions` finds on the null site's cells, beside the same on the real site's cells of the same methods and strata |
| `SRD-7` | Spec, the link table and the suggestive block of the Markdown | Add `pair_q` to the link table; show the basis, `pair_p` and families of each suggestive pair |
| `SRD-7` | Spec, `check_report`: "every link's grade is recomputed from its listed families and replicated flag by the table of §5.4" | Nothing breaks: for a found link the old and the amended table agree. It should also check that every listed link has `pair_q` ≤ `FDR_Q` |
| `SRD-7` | `REPORT_KEYS` | Nothing: `build_links` keeps its four top-level keys; unconfirmed pairs are inside `suggestive` |
| `SRD-8` | Spec, the numbers to report: "links per grade (high, medium, low)", "the number of low links"; notes: "many low links and few replicated ones", "the low grade carries little" | Wording only: grades `high` and `medium`; report the number of `suggestive` pairs per basis. Its acceptance holds no count and does not depend on the rule |
