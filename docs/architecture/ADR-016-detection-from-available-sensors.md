# ADR-016: Detection from the sensors each greenhouse has

**Status:** Accepted (2026-12-07)
**Date:** 2026-12-05 (proposed); 2026-12-07 (accepted)
**Scope:** Channel discovery and roles (`src/vendors/`, `src/live/sources/`), a per-greenhouse channel
inventory (`src/db/`, `alembic/`), detector selection and calibration (`src/models/scoring/`,
`src/models/*_detector.py`, `src/config.py`), live warm-up (`src/live/scoring.py`), and a coverage view (`web/`).
**Related:** ADR-001 (LSTM-VAE, `input_dim=4`), ADR-013 (drift watch alert policy), ADR-014 (one scoring
path; §8 alert budget; B9 LSTM score only), ADR-015 (default band breach is a finding),
`docs/ANOMALY_CATALOG.md`, `docs/architecture/anomaly_math_definitions.md`.
**Evidence:** `/home/claude/agent-progress/{trh,relstudy-report,bands,upprec}.md` (2026-12-05, tenant_1/gh_A).

## User direction (2026-12-05)

> Not all greenhouses have the same set of sensors installed. The system must be vendor-agnostic and
> greenhouse-agnostic. Use only the sensors available in each greenhouse to build the anomaly detectors.

Precision comes first. This ADR does not add a mandatory channel.

## Decision (summary)

1. **Every greenhouse has a channel inventory.** The adapter declares each channel's *role*, *quantity*,
   *unit* and *location* from the vendor's field name. A measurement check over a calibration period then
   gives each channel a *status* (`measured`, `placeholder`, `flatlined`, `sparse`, `duplicate`, `derived`,
   `imputed`, `unclassified`, `absent`). Detectors never guess a role from a column-name substring.
2. **Every detector declares a capability contract.** It names the roles and quantities that it requires and
   the ones it can use if they exist. The pipeline runs only detectors whose requirements the inventory
   satisfies, and binds each one to concrete channels.
3. **Coverage is a product output.** For each greenhouse, the system reports which detectors are active,
   which are inactive and why, and which fault types are therefore not watched. "All green" then means
   "green on what is watched".
4. **Three tiers.** Per-channel detectors run on every measured indoor channel. Relation detectors switch on
   when their channels exist, start in shadow, and alert only after they meet the alert budget on that
   site's own clean weeks. The LSTM-VAE stays score-only (ADR-014 B9) and is trained on the channel set
   that the site really measures.
5. **No fabricated data enters detection.** An imputed or placeholder value is never a measurement. Live
   already follows this rule (`src/live/persistence.py:66-78`). Upload does not (§1.1).

---

## 1. Current behaviour audit (`main` at `90581de`)

### 1.1 A site that lacks a canonical channel

The four canonical channels are `SENSOR_NAMES = ["temperature", "humidity", "co2", "light"]`
(`src/config.py:332`). The LSTM-VAE input is `INPUT_DIM = 4` (`src/config.py:167`).

**Upload (CSV).**

- Temperature and humidity are required (`src/vendors/csv_adapter.py:32`). A file without them is
  rejected (`csv_adapter.py:603-609`).
- CO2 and light are optional. When the column is absent, `_fill_missing_columns` writes a constant: CO2 400 ppm,
  light 500 W/m² (`csv_adapter.py:36-39`, `:299-305`). When a present optional column has a gap longer than 3
  samples, the gap also takes the constant (`csv_adapter.py:318-332`).
- The upload path knows which channels it imputed: `detect_optional_sensor_presence` reads the headers
  (`csv_adapter.py:276-282`, called at `src/api/services/cold_run_upload.py:225-226`). It uses that list for
  **one** purpose only: the stuck detector skips those channels (`src/models/scoring/stream_stages.py:250-252`,
  `src/models/stuck_fault_detector.py:1000`).
- Every other stage sees the constants as data. `build_row_windows` builds a window for every name in
  `SENSOR_NAMES` (`src/models/scoring/window_stages.py:262-264`), so noise, change point, diurnal and band
  stages receive CO2 = 400 and light = 500. The LSTM-VAE input contains them too.
- `sensor_readings.co2` and `.light` are `NOT NULL` (`src/db/models.py:78-87`). The imputed 400 and 500 are
  stored as if they were measured, with no flag. Later readers must guess: `shadow_retrain.imputed_channels`
  infers imputation from "every value equals the fill default" (`src/models/shadow_retrain.py:400-413`).
- The web UI does not show the imputed list. `imputed_channels` is in the API response
  (`src/api/schemas/sensor_data.py:445`) and in `web/lib/api-types.gen.ts`, but no web component reads it.
  Only the Streamlit page shows it (`src/dashboard/components/inference_results.py:758-778`).

**Live.**

- The live scorer needs all four channels before it scores anything. `_extract_vector` returns `None` until
  every channel in `CHANNEL_ORDER` has been seen (`src/live/scoring.py:294-319`; `CHANNEL_ORDER` is
  `SENSOR_NAMES[:INPUT_DIM]`, `src/live/attribution.py:27`). `score` then returns before the rules run
  (`src/live/scoring.py:186-188`).
- The rules also wait for a deployed LSTM model: `score` returns when the resolver gives `None`
  (`src/live/scoring.py:196-198`).
- **Consequence:** a live site with no CO2 sensor (or no light sensor) is never warm. It gets no detection at
  all from any rule, although its temperature and humidity stream in. This is the largest gap against the
  user direction.
- Live persistence refuses to write a `sensor_readings` row unless all four channels are present, because a
  fabricated value "would poison training/analytics data" (`src/live/persistence.py:66-78`, `:102-104`). The
  upload path does the opposite (above). The two paths disagree on the same principle.

### 1.2 A channel that is present but not really measured

**Correction to the brief.** At tenant_1, CO2 = 400 all year is *not* a present channel. The Connext export has
no CO2 column (header of `/home/claude/data/tenant/2026_1d_english_clean_fixed.csv`; the same 13-column
header is in `tests/fixtures/native_july_clearsky.csv:1`). The CSV adapter imputes it (§1.1). Downstream it
looks present, which is the real defect.

A genuine placeholder (a vendor that sends a fixed default for a sensor it does not have) is still a design
case. Today there is no check for it anywhere:

- Nothing compares a channel's variance, resolution or mode share against a physical floor before it is
  scored.
- The live stuck check is the setpoint-flatline rule, and it reads temperature and humidity only
  (`window_stages.py:851-855`). A frozen CO2 or light channel is not checked live.
- A present CO2 column with one long gap reads as a reverting −400 ppm spike, because the gap is filled with
  400 (`src/config.py:1568-1570` documents this).
- If an operator sets `co2_enrichment` at a site whose CO2 is imputed, the band stage produces a `CO2_BAND_LOW`
  finding on every window (`window_stages.py:725-737`). ADR-015 and #201 keep it a finding unless a CO2 band is
  saved, so it does not alert today. It is latent.
- If `LEGACY_NOISE_DAYLIGHT_FIXED_BASELINE` is turned off (#202), a site with imputed light (500 > 300 W/m²)
  has every window treated as daylight, and its noise threshold is tripled at all hours
  (`window_stages.py:303-327`, `NOISE_DAYLIGHT_LIGHT_WM2 = 300` at `src/config.py:2873`).

### 1.3 Extra columns

- `parse_raw_rows` keeps every numeric column in `raw_readings.data` (`csv_adapter.py:425-546`). Extras are
  therefore stored, which is good.
- Rolling z is the only per-channel detector for extras, and it runs on **upload only**
  (`LEGACY_ROLLING_Z_ENABLED`: batch True, stream/api False, `src/config.py:2639-2643`). Plant temperature
  and pipe temperatures get no per-channel detection on live.
- The setpoint rules read extras by alias tuples (`SETPOINT_COLUMN_ALIASES` … `MEASURED_HD_COLUMN_ALIASES`,
  `src/config.py:1220-1262`; read at `window_stages.py:760-796`). Each rule is inert when its extra is absent
  (`window_stages.py:830-837`: each test needs a finite context value). This is a working, informal capability rule.
- Drift watch is the best precedent in the code. `build_specs` builds each input only when its columns exist
  (`src/api/services/drift_watch_service.py:93-186`), and it classifies a humidity deficit as `DERIVED` when it
  is a function of T and RH (`src/models/drift_watch.py:6-8`, `:80-84`). This ADR generalises that pattern.

### 1.4 Where channel choice is hard-coded or guessed from substrings

| Place | What it does | Risk |
|---|---|---|
| `csv_adapter.py:140-178` (`_MATCH_RULES`) | Keyword scores map headers to canonical names | Acceptable for declaration, but the result is not recorded as a role |
| `csv_adapter.py:151-156` | **Fallback:** maps plant or **outdoor** temperature to `temperature` when no indoor sensor exists | A weather sensor becomes the greenhouse temperature. Every T detector then watches the weather |
| `csv_adapter.py:358` (`_NON_DATA_PATTERNS`) | Drops any column whose name contains `rain`, `number`, `source`, … | Also drops `drain`, `drainage` (fertigation) and any `… number …` sensor |
| `cold_run_detector.py:37-59` (`is_cold_run_stat_column`) | Rolling z scores a column if its name contains `temp`/`humid`/`wind`/`deficit` and not `light`/`rain`/`screen`/`vent`/`heating` (`src/config.py:480-486`) | Role decided by substring in the detector. `outdoor_temp` and `wind_speed` are scored as greenhouse faults |
| `cold_run_detector.py:62-70`, `src/config.py:2897-2902` | `is_exogenous_weather_column` by substring (`outdoor`, `outside`, `external`, `wind`) | Same. **Note:** #202 added the flag but its default is True on every path (`src/config.py:2886-2890`), so outdoor columns are still scored today. The brief's "#202: outdoor weather columns not scored" is the flag-off behaviour, not the shipped one |
| `votes.py:181-183` (`_sensors`) | Window columns are named by position: `SENSOR_NAMES[:window.shape[1]]` | A window with a different channel set is silently mislabelled |
| `window_stages.py:262`, `:298`, `:372`, `:470`, `:480`; `stream_stages.py:572`, `:624` | Every window stage iterates `SENSOR_NAMES` | Only the four canonical names can ever be scored by these stages |
| `src/config.py:1121` (`STUCK_WALLCLOCK_CHANNELS`) | Stuck on temperature, humidity, co2 | Extras never checked for stuck |
| `src/config.py:1279-1284`, `:1483-1485` | Noise targets and spike floors keyed by canonical name; the upload spike floor exists for temperature only | No tuning exists for any other quantity |
| `src/live/sources/priva.py:45-50`, `src/vendors/priva_client.py:135`, `:154` | Priva maps `radiation_lux` → `light` with no lux → W/m² conversion; the client requires all four raw fields | Unit role not carried. The CSV path divides lux by 120 (`csv_adapter.py:70-112`) |
| `src/live/sources/hoogendoorn.py:58-63` | Maps `Solar Radiation` → `light` | Outdoor radiation and indoor light share one name |

### 1.5 Detectors that silently assume a channel

- **Light is assumed to be an indoor, diurnal channel.** Noise, diurnal, change point and spike skip it by name
  (`votes.py:64-66`). At tenant_1 the canonical `light` is the METEO (outdoor) sensor
  (`Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]`), so it is weather, not a greenhouse quantity. The
  daylight noise gate (#202) uses it as a proxy for open vents.
- **Change point needs two sensors.** `BOCPD_MIN_SENSORS = 2` (`src/config.py:1865`; `window_stages.py:465-470`).
  With CO2 imputed and light excluded, "2 of N" becomes "both T and RH" at tenant_1, and "never" at a
  T-only site. The rule's meaning changes with the channel set, and nobody is told.
- **Band and VPD rules assume T and RH** (`window_stages.py:725-748`). This is correct but undeclared.
- **The LSTM-VAE assumes four measured channels.** At tenant_1 it is trained and scored with two constants
  (CO2 400, light is real but outdoor).
- **Mahalanobis** names its noise floors by position (`multivariate_mahalanobis_detector.py:78-83`).

---

## 2. Channel inventory per greenhouse

### 2.1 Declaration (from the adapter, never from a detector)

Each adapter maps a vendor field to a **channel descriptor**:

| Field | Meaning | Example (tenant_1 Connext header) |
|---|---|---|
| `channel_key` | Stable key in `raw_readings.data` | `measured_plant_temp` |
| `role` | `indoor_sensor`, `heating_circuit`, `actuator_state`, `setpoint`, `exogenous_weather`, `derived`, `gas`, `fertigation`, `unclassified` | `indoor_sensor` |
| `quantity` | `air_temperature`, `relative_humidity`, `co2`, `par`, `global_radiation`, `canopy_temperature`, `humidity_deficit`, `vent_position`, `screen_position`, `pipe_temperature`, `wind_speed`, `rain`, … | `canopy_temperature` |
| `unit` | Canonical unit after conversion | `°C` |
| `location` | `compartment:<id>`, `meteo`, `circuit:<id>` | `compartment:1` |
| `vendor_field` | Original header or API field | `Measured Plant Temp (°C) [connext2:Compartment 1]` |
| `declared_by` | `adapter` or `operator` | `adapter` |

Rules:

- **The role map is data, not code** (user principle). Each vendor has a mapping table (Connext CSV, Priva,
  Hoogendoorn, generic CSV keyword rules). A greenhouse can override an entry in the database.
- **No cross-role fallback.** An outdoor temperature is never stored as `air_temperature`. Remove
  `csv_adapter.py:151-156` (behind a flag). A site without an indoor temperature simply has no
  `air_temperature` channel.
- **Unknown columns are `unclassified`.** They are stored and shown, and they are not scored until the
  operator (or a mapping update) gives them a role. Precision first: a column whose role is unknown cannot
  be told apart from weather or an actuator.
- The four canonical names stay as the canonical keys for their quantities, so existing data keeps its
  meaning. The difference is that `light` gets a quantity (`par` indoor or `global_radiation` meteo) and a
  location.

### 2.2 Measurement check (is the channel genuinely measured?)

Over a calibration period, compute per channel. All thresholds are `src/config.py` constants owned by
ml-engineer and calibrated on tenant_1 and the native fixtures.

| Check | Statistic | Status if it fails |
|---|---|---|
| Coverage | Finite samples / expected samples | `sparse` |
| Imputed | Channel was filled by an adapter default (known from the header pass) | `imputed` |
| Placeholder | Share of samples equal to the mode ≥ limit, or values in a known-sentinel list (400, 500, 0, −999, 32767), with near-zero variance | `placeholder` |
| Flatline | Longest constant run and share of time in runs ≥ `FLATLINE_IDENTICAL_STEPS` | `flatlined` |
| Resolution | Smallest non-zero step; distinct values per day | Recorded; feeds detector floors |
| Noise floor | Robust std of first differences vs a per-quantity physical floor | Recorded; below floor → `placeholder` candidate |
| Plausibility | Share inside the quantity's `OOB_LIMITS` | `sparse` (implausible samples are not counted) |
| Duplicate | Exact or near-exact equality with another channel (relstudy: `tair == temperature`, `rh_csv == humidity`, `light == light_wm2`) | `duplicate` of X |
| Derived | Channel is a deterministic function of others (reuse drift watch's `DERIVED` test for HD from T and RH) | `derived` |

Only `measured` channels satisfy a detector requirement. A `duplicate` or `derived` channel never counts as
an independent second sensor. This matters: a relation detector built on two copies of one probe has no
power and only adds alerts.

**Calibration period:** placeholder, imputed, duplicate and flatline are decidable in 1 day. Detector
calibration (§4) needs clean weeks: at least 4, preferably 8 (relstudy training-weeks study: 2 weeks failed
the budget, 4 met it at the edge, 8 with margin).

### 2.3 Storage (backend-engineer)

- New table `site_channels` (migration 033): `(tenant_id, greenhouse_id, channel_key)` primary key, the
  descriptor fields of §2.1, `status`, `status_reason`, `metrics` (JSON of §2.2), `first_seen`, `last_seen`,
  `calibrated_from`, `calibrated_to`, `operator_override` (JSON), `updated_at`.
- New table `site_channel_events`: append-only status transitions (`old_status`, `new_status`, reason, time).
  The coverage view and incident review read it.
- `sensor_readings.co2` and `.light` become nullable. Upload writes `NULL` where the inventory says
  `imputed`. A backfill sets `NULL` where historical rows equal the fill default for a whole upload
  (the same test as `shadow_retrain.imputed_channels`). See open question 1.
- The inventory is the single answer to "what does this greenhouse measure". Upload, live and the inference
  API read it. No path keeps its own list.

### 2.4 Updates

| Event | Source | Effect |
|---|---|---|
| Upload | Header pass (already exists, `cold_run_upload.py:206-248`) + full pass | Declare new channels; recompute statuses over the uploaded span |
| Live connect | `SourceConfig.channels` and the vendor map | Declare channels; status `calibrating` until §2.2 can be decided |
| Daily job | Trailing window over `raw_readings` | Recompute statuses; refresh `last_seen` |
| **New sensor added** | First appearance | `calibrating` → `measured` after the measurement check. Detectors that need it start in shadow (§4.2). Coverage shows "calibrating, N of M weeks" |
| **Sensor goes silent or freezes** | `last_seen` ages, or status drops to `flatlined` / `placeholder` | This can be a fault. It raises the existing dropout or stuck finding on that channel. The inventory marks it `suspect`, not `absent`. Dependent detectors show "suspended: channel X suspect" |
| **Sensor removed** | Operator confirms the suspect channel is gone | Status `absent`. Dependent detectors become inactive with that reason |

Upgrades are automatic. **Downgrades of a measured channel are never silent**: they raise a finding first, and
they need operator confirmation before the inventory treats the channel as gone. Otherwise, auto-deactivation
would hide exactly the all-green fault that this product exists to find.

---

## 3. Detector capability contract

### 3.1 The declaration (ml-engineer, `src/models/scoring/`)

Every detector has a `DetectorSpec`:

- `detector_id`, `tier` (1 per-channel, 2 relation, 3 learned), `paths` (batch / stream / api).
- `requires`: role-and-quantity predicates, each bound to one channel, for example
  `{t: indoor_sensor/air_temperature, rh: indoor_sensor/relative_humidity, vent: actuator_state/vent_position}`.
- `optional`: predicates that improve the detector when present (for example `global_radiation` for the
  daylight noise gate).
- `instantiate`: `once` or `per_matching_channel` (tier 1 runs once per measured indoor channel).
- `calibration`: what it learns from the site's clean data, and the minimum clean weeks.
- `budget`: the alert budget class (§4.4).
- `faults_watched`: the catalogue fault types it covers (for the coverage report).

### 3.2 Resolution

On each scoring call, `resolve(inventory, specs, profile)` returns:

- **Active bindings:** detector + concrete `channel_key` per predicate. The window stages iterate bindings, not
  `SENSOR_NAMES`. Windows carry channel keys, not positions (removes `votes.py:181-183`).
- **Inactive entries,** each with one reason: `missing: <role/quantity>`, `channel <key> is <status>`,
  `calibrating: n of m clean weeks`, `shadow: budget not yet met`, `suspended: channel <key> suspect`,
  `disabled by flag <name>`.

`is_cold_run_stat_column`, `is_exogenous_weather_column`, `ROLLING_Z_EXOGENOUS_SUBSTRINGS`,
`COLD_RUN_STAT_EXCLUDE_SUBSTRINGS` and the alias tuples become role lookups. A weather column is not scored
because its role is `exogenous_weather`, not because its name contains `wind`.

### 3.3 Coverage (operator-visible)

Per greenhouse, an API resource (`GET /api/greenhouses/{id}/coverage`, backend-engineer) and a web panel
(frontend-engineer) show three lists:

1. **Channels:** each channel, its role, status and last-seen time.
2. **Detectors:** active, shadow, calibrating, inactive, with the reason.
3. **Faults not watched**, from `faults_watched` against the active set, in grower words. Example for
   tenant_1: "CO2 dosing failure: not watched (no CO2 sensor). Humidifier failure: not watched (no
   humidifier state)."

The same panel states that the status colour covers only the watched faults. The live status badge already
shows `detector_state` (`web/features/monitoring/components/LiveBadge.tsx:54`); coverage extends that idea from
"is a model deployed" to "what is watched".

---

## 4. Tiers

### 4.1 Tier 1: per-channel detectors (every site)

Spike, stuck/flatline, noise, drift (CUSUM / drift watch), level shift, out-of-bounds. They run on every
`measured` channel with role `indoor_sensor` or `heating_circuit`. Parameters are keyed by **quantity**, and
are calibrated per site from that site's clean weeks (floors from clean-week quantiles of the statistic,
under the budget). Today only temperature has an upload spike floor (`src/config.py:1483-1485`) and only
the stream noise baseline is site-calibrated (ring). Tier 1 gives every quantity the same treatment.

Two contract fixes in this tier:

- Change point (BOCPD) declares `requires: ≥ 2 measured indoor quantities`. It reports itself inactive at a
  site with one, instead of silently never firing.
- Stuck covers every measured indoor channel on every path, not only T/RH/CO2 on upload and T/RH live.

### 4.2 Tier 2: relation detectors (switch on when channels exist)

| Relation | Requires | Evidence today | Status |
|---|---|---|---|
| Air T vs canopy T (redundancy) | air_temperature + canopy_temperature | relstudy: the only relationship tight enough; T ramp 2 °C 0 → 10–29/120 (oracle). `THERMAL_DIVERGENCE` and drift watch `temp_paired` exist | Build first; tenant_1 has both |
| HD physics (RH vs measured HD) | air_temperature + relative_humidity + humidity_deficit (not `derived`) | Drift watch `hd_physics` exists. At tenant_1 HD may be computed by the climate computer: the derived test decides | Tenant_1 |
| Heating circuit (air T vs pipe T and heating setpoint) | air_temperature + pipe_temperature (+ setpoint) | `UNDER_HEATING` exists. relstudy: heating loss 2 °C 34/85 by rules | Tenant_1 |
| T/RH vs vent | air_temperature + relative_humidity + vent_position | trh: without vent, vent closings cannot be told from inversion (14 of 20 episodes). relstudy: + vent adds only a few picks | Measure on tenant_1 before building |
| Two RH sensors | 2 × relative_humidity, not `duplicate` | relstudy: needed redundancy; not at tenant_1 | Pilot |
| CO2 vs dosing state | co2 + dosing state | Cannot be simulated at tenant_1 (no CO2) | Pilot |
| RH/AH vs humidifier or fogging | relative_humidity + humidifier state | relstudy: missing cause of unexplained AH changes | Pilot |

**Honest limit.** relstudy found that learned relationships on the tenant_1 channel set do not beat the
rules: the clean-week unexplained change is about 3.2 °C and 3.4–4.1 g/m³ per 100 min, and the minimum
detectable fault is about twice the brief's strengths. Tier 2 earns its place by **redundancy** (one quantity
measured twice) and **cause–effect pairs** (dosing → CO2), not by learned virtual sensors. A relation that
does not beat the rules on that site's injected faults stays in shadow.

Every tier-2 detector:

1. starts in **shadow** when its channels become `measured`;
2. calibrates its threshold on the site's own clean weeks (≥ 4, target 8; out-of-fold, as relstudy);
3. alerts only after its shadow episodes meet the budget over those weeks;
4. goes back to shadow (with a coverage notice) if its live rate exceeds the budget's p90 for two clean weeks.

### 4.3 Tier 3: LSTM-VAE (score only)

ADR-014 B9 stands: the LSTM-VAE never raises an alert by itself. Today it needs four channels, which forces
imputation on upload and blocks live warm-up. Options:

| Option | What | Cost | Precision effect |
|---|---|---|---|
| A. Scope to sites with all four measured | Inactive elsewhere, with a coverage reason | Small | tenant_1 loses its score (CO2 imputed) |
| B. **Per-site channel set** | The checkpoint records its input channel list; `input_dim = len(list)`; trained per site on measured indoor channels only | Medium; per-site checkpoints already exist (`cold_start/<tenant>`), and new checkpoints already store ranges (ADR-014 B5) | No constants in the input; score means the same thing at every site |
| C. Masked VAE (one model, any subset, channel dropout + mask input) | One architecture for all sites | Large; new training regime | Unproven; adds a failure mode to a score-only detector |

**Recommendation: B.** It needs a change to the ADR-001 `input_dim=4` contract (open question 2). Until B lands,
keep today's model running, and show in coverage that it scores imputed channels.

Independent of the option, **live rules must not wait for the LSTM.** The rule window is built from the
site's measured channels, and rules run when that window is full, whether or not a model is deployed and
whether or not CO2 or light exist (`src/live/scoring.py:186-198`, `:294-319`).

### 4.4 Alert budget

Per detector and per site: median ≤ 1 and p90 ≤ 3 episodes per clean week. This is the upload budget of
ADR-014 §8. **The live path has no budget today** (ADR-014 OQ7 open), so this ADR applies the same budget to
live and requires a live measurement for each detector (the `bands.md` live replay harness is the model).

---

## 5. Validation: proving it is greenhouse-agnostic

### 5.1 Configuration matrix

| ID | Channels | Data | Purpose |
|---|---|---|---|
| C1 | T + RH | tenant_1, other columns removed | Minimum viable site |
| C2 | T + RH + light (outdoor) | tenant_1 as the upload path sees it today | Today's baseline |
| C3 | tenant_1 full set (13 columns, roles from the Connext map) | tenant_1 | Real rich-ish site |
| C4 | T + RH + CO2 + indoor PAR (four canonical, all measured) | Synthetic | The configuration ADR-001 assumed; no real file has it |
| C5 | C3 + CO2 + dosing state + humidifier + second RH + outdoor RH + windward vent | Synthetic | Richer site; tier-2 relations that tenant_1 cannot test |
| C6 | Degenerate: placeholder CO2 at 400 present in the file; duplicated RH column; a channel removed mid-year; a channel added mid-year | tenant_1 + edits | Inventory transitions (§2.4) |
| C7 | Outdoor temperature but no indoor temperature | tenant_1 with the indoor column removed | No-fallback rule: no T detector may run on the weather |

**Note:** the native fixtures and the tenant year come from one Connext export at one site, with the same
13-column header (`tests/fixtures/native_july_clearsky.csv:1`). There is no real file with CO2. C1, C2 and C7
are made by removing columns; C4 and C5 are synthetic only.

### 5.2 Measurements required per configuration

1. **Inventory correctness:** every channel's status equals the known truth (zero misclassifications on the
   matrix; C6 transitions raise the finding of §2.4 before any detector is deactivated).
2. **Active set:** the resolved detector set and the coverage report equal the expected set.
3. **Budget:** per detector and in total, episodes per clean week, median and p90, on held-out clean weeks
   (tenant_1: 25 clean weeks, calibrate on the first 13, report on the last 12, as relstudy). Batch and stream.
4. **Recall:** injected faults at the stated strengths per family (spike, stuck, noise, drift ramp, level
   shift, RH offset, heating loss, humidifier, and on synthetic only, CO2 dosing failure), reusing the
   relstudy and upprec harnesses.
5. **Invariance:** a tier-1 detector's output on channel X is identical whether or not other channels exist
   (C1 vs C2 vs C3 on the same T and RH).
6. **Monotonicity:** removing a channel never increases false episodes on the remaining channels.

Report measured numbers. Never tune a threshold toward a number in a brief.

### 5.3 Synthetic generator (ml-engineer)

The existing `SyntheticDataGenerator` is a four-channel sine generator (`src/models/data_generator.py:16`). It is
not suitable. The new generator is physics-based: heat and vapour balance (the grey-box form relstudy used),
driven by real tenant_1 weather columns, with optional CO2 dosing, humidifier, second probes and actuators.
It must be calibrated so that its clean-week unexplained change matches tenant_1 (about 3.2 °C and
3.4–4.1 g/m³ per 100 min). A generator that is cleaner than reality makes every detector look precise.

### 5.4 What synthetic results do not prove

Synthetic results prove that the plumbing is correct (inventory, binding, coverage) and they rank detectors
by recall. They do **not** prove field precision. A pilot must confirm:

- the budget on the pilot site's own clean weeks (≥ 8 clean weeks per site);
- the measurement-check thresholds on a second vendor and a second site (all real data today is one export);
- the tier-2 relations that tenant_1 cannot test (CO2 vs dosing, humidifier, two RH);
- operator-labelled episodes, to measure precision directly rather than as a clean-week rate.

---

## 6. Phased plan

Sizes: S ≤ 2 days, M ≤ 1 week, L > 1 week. Every behaviour change goes behind a `LEGACY_*` flag per path with a
parity snapshot, following ADR-014.

| Phase | Work | Owner | Size | Data |
|---|---|---|---|---|
| P0 | Baseline measurement of C1, C2, C3, C7 on today's code (budget + recall), no code change | ml-engineer | S | tenant_1, now |
| P1a | Role taxonomy and vendor role maps (Connext CSV, generic CSV, Priva, Hoogendoorn) in `src/vendors/` and `src/live/sources/`; remove the outdoor → temperature fallback; fix `_NON_DATA_PATTERNS`; carry unit per channel (Priva lux) | backend-engineer (unit constants: ml-engineer) | M | now |
| P1b | `site_channels` + `site_channel_events` (migration 033); inventory service on upload, live connect and a daily job; read API | backend-engineer | M | now |
| P1c | Measurement-check thresholds in `src/config.py`, calibrated on tenant_1 and fixtures | ml-engineer | S | now |
| P1d | Nullable `co2`/`light`, upload writes `NULL` for imputed, backfill (after open question 1) | backend-engineer | M | now |
| P2a | `DetectorSpec` registry; resolve and bind; window stages and votes iterate bindings; role lookups replace substring heuristics | ml-engineer | L | now |
| P2b | Pipeline and worker wiring of bindings (`src/api/services/`, `src/workers/`); live scorer: rules run on measured channels without waiting for four channels or a model (`src/live/scoring.py`); coverage API | backend-engineer | M | now |
| P2c | Invariance, monotonicity and parity tests; inventory transition tests (C6) | qa-engineer | M | now |
| P3 | Coverage panel and channel list in `web/`; operator classifies `unclassified` channels and confirms removals | frontend-engineer (+ backend write endpoint) | M | now |
| P4 | Tier 1 per-quantity, per-site calibration; budget per detector on batch and stream | ml-engineer | M | tenant_1, now |
| P5 | Physics generator; validation matrix harness and report (`docs/architecture/` or `docs/coverage/`) | ml-engineer, qa-engineer | L | now (C4, C5 synthetic) |
| P6a | Tier 2 on tenant_1: air T vs canopy T, HD physics, heating circuit; measure T/RH vs vent | ml-engineer | M | tenant_1, now |
| P6b | Tier 2 pilot relations: CO2 vs dosing, humidifier, two RH | ml-engineer | M each | **pilot** |
| P7 | LSTM-VAE per-site channel set (option B) | ml-engineer | L | now; needs open question 2 |
| P8 | Pilot confirmation of §5.4 | ml-engineer, qa-engineer | — | **pilot** |

Order: P0 → P1 (a–c in parallel) → P2 → P3 and P4 in parallel → P5 → P6a → P7. P1d waits for open question 1.
P6b and P8 need a pilot site. The live warm-up fix in P2b removes the largest gap (§1.1) and can be split out
first if the user wants it sooner.

File ownership notes: `src/live/` and `src/vendors/` are backend-engineer's, but detector constants in
`src/config.py` and anything in `src/models/` (including `src/models/inference.py`, which the live path
calls) are ml-engineer's. `src/dashboard/` (Streamlit) is unowned and is not changed by this plan.

---

## 7. Decisions (were: open questions for the user)

The user answered all five questions **yes** on 2026-12-07. Each answer below is the user's decision, and it
replaces the recommendation that stood here.

1. **Stop storing fabricated CO2/light values.** *Decision (user, 2026-12-07): yes.* `sensor_readings.co2` and
   `.light` become nullable. Upload writes `NULL` for an imputed channel, and a backfill sets `NULL` in history
   where an upload's values equal the fill default (§2.3, P1d). This matches live
   (`src/live/persistence.py:66-78`).
2. **LSTM-VAE channel set.** *Decision (user, 2026-12-07): yes, option B.* The ADR-001 `input_dim=4` contract
   changes: each site's checkpoint records its input channel list and is trained on the indoor channels that
   the site measures (§4.3, P7). Until P7 lands, the current model keeps running and coverage shows that it
   scores imputed channels.
3. **Unclassified columns.** *Decision (user, 2026-12-07): yes, not scored until they have a role.* They are
   stored and listed in coverage as "not watched" (§2.1, §3.3).
4. **Switch-on policy.** *Decision (user, 2026-12-07): yes.* A relation detector may start alerting by itself
   after it meets the alert budget in shadow (§4.2, §4.4), with a coverage notice to the grower. Removing a
   channel (§2.4) still needs operator confirmation.
5. **Required channels at upload.** *Decision (user, 2026-12-07): yes.* Upload needs at least one measured
   indoor climate channel instead of temperature and humidity (today `csv_adapter.py:32`). Sequencing stays as
   proposed: after P2; until then the T and RH rule stays, without the outdoor-temperature fallback.

## 8. Consequences

- One answer to "what does this greenhouse measure", shared by every path.
- No detector reads a channel whose role it guessed. Outdoor weather stops being scored as a greenhouse
  fault by role, not by substring.
- A live site without CO2 or light gets detection on what it has.
- The grower sees what is not watched. That is the honest answer to the all-green paradox at a site that
  lacks the sensor a fault would show on.
- Cost: a new table pair, a migration, a registry refactor of the window stages, and a nullable-column
  change that touches every reader of `sensor_readings.co2`/`.light`.
