# ADR-029: Relation-residual layer — offline spike

**Status:** Proposed (2026-12-09). Research only. Nothing in this ADR changes product behaviour.
**Scope:** an offline harness and three offline experiments under `tests/research/`. No change to `src/`,
`alembic/`, `requirements*.txt`, `web/`, the upload path or the live path.
**Related:** ADR-016 (inventory and roles §2, tier 2 §4.2, alert budget §4.4, validation §5.2, P0 baseline
Appendix A), ADR-026 (interim role map), ADR-014 (B9: the LSTM gives a score only; §8 budget), ADR-001
(LSTM-VAE, `input_dim=4`), ADR-013 (drift watch).
**Tasks:** RR-1 … RR-7 in `.agents/tasks.json`.

**Sources read.** The goal text; ADR-016 with Appendix A; ADR-026 §3; `src/vendors/channel_roles.py:35-59`;
`src/config.py:163-259`, `:1102-1121`, `:1601-1604`; `src/models/lstm_vae.py:51-53`;
`src/models/shadow_retrain.py:460-491`; `tests/models/test_detection_accuracy_tenant.py`;
`tests/models/test_pass1_tenant_corpus.py:59-108`; `tests/api/test_fixture_a_stuck_contract.py:69-77`;
the project notes `model-activation-2026-11-29.md` and `live-lstm-threshold-study-2026-11-28.md`.
**Not read:** the brainstorm document "Stronger anomaly detection: neural net, alternatives, gaps". It is a
Claude artifact URL and is not among the project files this agent can open. This ADR rests on the goal text
alone. If the document says something this ADR contradicts, the document's author decides.

---

## 0. The principle and the two examples

Detection must be vendor- and sensor-agnostic and use only the channels a site measures (ADR-016). A relation
between channels is **learned per site from that site's clean data**. No relation is written into code.

Two faults must be catchable. They are examples that the design is tested against, not the design itself:

1. Light falls while temperature rises, and each value stays inside its normal range.
2. A humidity sensor is stuck (also when the stuck value has jitter), or reads 10 %RH off.

Today's rules do not see either. ADR-016 A.3 (measured 2026-12-07 on `74db3cb`): the −10 %RH offset for 12 h is
found in 1 of 25 events on upload. The wall-clock stuck gate compares consecutive samples with an epsilon of
0.01 %RH (`src/config.py:1112-1117`), so any jitter above that defeats it. No rule compares light with
temperature.

ADR-016 §4.2 also records an honest limit: on the tenant_1 channel set, learned relationships did not beat the
rules in the relstudy. This spike therefore has a stop rule (§6), and it may well end at it.

---

## 1. Decision (summary)

1. **Model form.** For each target channel, predict its value from the *other* measured channels, the hour of
   day and optional covariates. The detector reads the residual. Two model families first: ridge regression
   and gradient-boosted trees.
2. **Persistent-residual rule.** One sample with a large residual is not an alert. An alert needs the
   standardised residual to stay beyond a level for most of a window.
3. **Response test.** A second statistic separates "stuck" from "offset": does the channel still respond when
   its predictors move?
4. **Rollout, if the spike passes:** shadow first, then alert, under the ADR-016 §4.4 budget (median ≤ 1 and
   p90 ≤ 3 episodes per clean week), on the site's own clean weeks. Not planned as tasks here (§8).
5. **Evidence first.** A shared injection harness with cross-sensor fault families reports recall **and**
   clean coincidence on the 25 tenant_1 clean weeks, for today's rules and for every candidate.
6. **Stop rule.** If the relation layer does not beat today's rules under the budget (§6), the work stops
   after the spike and this ADR is closed as "not adopted".
7. **Two side measurements on the same harness:** one time-boxed pretrained time-series model (forecast
   residual), and the LSTM-VAE (the activated tenant_1 model, an `elbo_sum` retrain, and an hour-of-day input).

---

## 2. The relation-residual layer

### 2.1 Channels: from the inventory, never from names

- **Targets:** channels with status `measured` and role `indoor_sensor` (ADR-016 §2.1, §2.2).
- **Predictors:** every other `measured` channel of the site, of any role, except a channel that is
  `duplicate` or `derived` with respect to the target. A derived channel carries the target inside it. At
  tenant_1 the humidity deficit may be computed from T and RH by the climate computer (ADR-016 §4.2); if so, a
  faulty RH probe moves it too, and an injection that edits only the RH column would look far easier to detect
  than the real fault is.
- **Covariates:** hour of day as sine and cosine; channels with role `exogenous_weather`, `setpoint`,
  `actuator_state`. They are inputs only and are never targets: weather is not a greenhouse fault.
- **A site with one measured channel has no relation detector.** Coverage says so (ADR-016 §3.3). Nothing is
  imputed to make one (ADR-016 decision 5).

The spike runs two channel sets at tenant_1, because the inventory's role map is still the interim one
(`src/vendors/channel_roles.py:45-59`; ADR-026 §3 leaves `light`, plant and pipe temperatures, the screen and
the vent `unclassified`):

| Set | Channels | Why |
|---|---|---|
| `S-interim` | What `declare_interim` gives a role today: T and RH as targets, outdoor temperature and wind as covariates | The honest state of the product inventory now |
| `S-roles` | A role table for the Connext header (`tests/fixtures/native_july_clearsky.csv:1`), kept as a data file in the spike: adds meteo light (`global_radiation`, covariate), plant temperature, pipe temperatures, screen, vent, heating setpoint, rain | What P1a would declare. Example 1 needs light, so only this set can show it |

The humidity deficit is left out of both sets as a predictor of T and RH. One extra run with it is reported
and labelled **optimistic** (see the bullet on derived channels above).

*Alternative rejected:* use `unclassified` channels as predictors in product. ADR-016 decision 3 says an
unclassified channel is not scored. The spike measures what the roles are worth; it does not change that rule.

### 2.2 Models

| Family | Form | Why first |
|---|---|---|
| Ridge | Linear in the predictors, their lags (5, 15, 30, 60 min) and the hour terms; standardised inputs; penalty chosen on the calibration weeks | Cheap, stable on few weeks, coefficients can be read by a person |
| Boosted trees | `sklearn.ensemble.HistGradientBoostingRegressor` on the same inputs | Captures the day/night and vent-open regimes a linear model cannot; already installable (`scikit-learn` is in `requirements.txt:39`), so the spike adds no dependency |

**No lag of the target itself is an input.** A model that sees the target's own past predicts a stuck or
offset sensor perfectly, and the residual vanishes within a few samples. This is the main design constraint. The
spike reports one ablation with target lags to show the effect.

*Alternatives not taken now:* a grey-box heat and vapour balance (the relstudy form: site physics must be
written per site, against the principle); a neural network per site (few clean weeks; the LSTM-VAE history
on this corpus, §7.2); Mahalanobis on raw channels (already exists, no time-of-day conditioning).

### 2.3 Persistent-residual rule

1. Residual `r = observed − predicted`, per target.
2. Standardise by a robust scale (MAD) per hour-of-day bucket, taken from **out-of-fold** clean residuals. A
   residual at noon with vents open is not comparable with one at night.
3. Alert when `|z|` is at or above `k` in at least a share `m` of the samples of a window of length `L`.
   Candidates: `L` 1 h, 3 h, 6 h; `m` 0.8.
4. `k` is the smallest level that meets the budget on the calibration weeks. It is chosen from clean data only.
   The model family and `L` may be chosen on injected events in the **calibration** weeks. Nothing is ever
   chosen on the test weeks.
5. An episode is a maximal run of alert samples on one target; runs less than 60 minutes apart are one episode.

Trade-off: persistence gives up fast faults (a one-sample spike) on purpose. Tier 1 covers those. Detection
delay is at least `m · L` and is reported.

### 2.4 Response test (stuck or offset)

Over the same window, regress the change of the observed target on the change of its prediction:

- **Gain near 0** while the prediction moved by more than the clean noise floor: the sensor does not respond.
  This is "stuck", and jitter does not hide it, because jitter is not correlated with the predictors.
- **Gain near 1 with a shifted residual mean** and unchanged residual spread: the sensor responds but reads
  off. This is "offset".
- **Residual on one target only** points at that sensor. Residuals on several targets that share a predictor
  point at the predictor (for example the light sensor) or at a real climate event. The spike reports which
  channels fire per event; it does not build attribution.

The gain needs the predictors to move. In a still night it is undefined, and the test must say "undefined"
rather than "stuck". The spike reports the share of windows where it is undefined.

### 2.5 Calibration and split

The 25 clean weeks of ADR-016 A.1 (week *k* starts 2026-01-01 + 7*k* days):
calibration 0 1 4 5 6 8 13 16 18 20 21 23 24; test 25 26 27 28 29 30 33 34 35 37 41 42.

- Models for the test weeks are fitted on the 13 calibration weeks.
- Scales and `k` come from leave-one-week-out residuals inside the calibration weeks.
- Decisions read the test weeks only. Calibration-week figures are reported beside them, not instead of them.
- The split is in time, so the test weeks are a later season. That is deliberate: a relation that only holds in
  the season it was learned in is not usable. If it fails for that reason, the report must say so.

---

## 3. Evidence: one harness for every candidate

There is no injection harness in the repository. The one behind ADR-016 Appendix A lived outside it and is
gone. RR-1 builds it in `tests/research/injection/`; RR-2 measures today's rules with it.

### 3.1 Fault families

Existing families, with the ADR-016 A.1 definitions so the numbers stay comparable: spike +6 °C for 1 sample;
temperature stuck (hold the onset value 8 h); noise N(0, 1 °C) for 4 h; level shift +3 °C for 12 h; RH offset
−10 %RH for 12 h.

New cross-sensor families:

| Family | Edit | Variants |
|---|---|---|
| `decouple_temp_up` | Temperature gets a linear ramp that reaches +Δ after 3 h and holds 1 h, starting at 14:00 when light falls. Light is untouched | Δ = 2, 3, 4 °C |
| `decouple_light_down` | Light is multiplied by *f* for 4 h from 10:00. Temperature is untouched and rises as measured | *f* = 0.5, 0.25 |
| `humidity_stuck` | Humidity holds its onset value | 8 h and 24 h; jitter σ = 0 (exact), 0.1, 0.3, 0.5 %RH, rounded to the channel's own resolution |
| `humidity_offset` | Humidity plus a constant, clipped to 0–100 | +10 and −10 %RH; 12 h and 72 h |

"Each in range" is enforced, not assumed: an edited value is clipped to the channel's clean 1st–99th percentile
band for that hour of day, taken over the 25 clean weeks. The harness reports how many samples it clipped.
An event in which more than half the samples were clipped is reported as weakened.

Events: two per clean week and family variant, on day 3 (the A.1 onset hours 02/06/10/14/18/22 in turn, or the
family's fixed hour) and on day 5. Seeds are fixed.

### 3.2 What is reported for every detector and family

- **Recall:** events with an alert on a channel of the fault in [onset, end + 60 min], over events. Also the
  hits on any channel.
- **Clean coincidence:** the same windows scored in the clean run of the same detector. **A recall near its
  coincidence is not a detection** (ADR-016 A.1). Both are always shown together, with a Wilson 95 % interval.
- **Budget:** episodes per clean week, median, p90 and maximum, per detector and in total, for calibration and
  test weeks.
- **Delay:** median time from onset to the first alert.

### 3.3 Baseline: today's rules

The baseline is the real upload path: `run_cold_run_upload` with the shipped batch profile on the whole year,
once clean and once per family variant (ADR-016 A.1 method; lesson: reproduce the production path before
trusting a harness number). The A.1-parity families are compared with ADR-016 A.3 row C3. The code has moved
since `74db3cb`, so a difference is reported and explained, not tuned away.

The live path is **not** a baseline in this spike. It fails the budget in every configuration that runs
(ADR-016 A.4), so its recall equals its coincidence. This is a known limit of the comparison.

---

## 4. Foundation-model comparison (one, time-boxed)

Question: does the forecast residual of a pretrained time-series model, used zero-shot, do better than a
per-site ridge under the same rule and harness?

- **Check first, then run.** RR-5 starts with a preflight: (a) from each model's own documentation, whether
  it accepts covariates (past and known-future) and several target series; (b) whether this environment can
  install the package and download the weights. Candidates in order: Chronos-2, TimesFM. This ADR asserts
  nothing about their covariate support; the preflight records it with the source.
- **A model without covariate support is still run, as a univariate forecaster,** and the report says that it
  then tests "is the channel unusual given its own past", not a relation.
- **The target's own past is in the context,** so §2.2's problem returns: once the context holds stuck or offset
  values, the forecast follows them. The forecast is therefore made from a rolling origin every *H* hours for
  the next *H* hours, and a fault stays visible for at most *H*. *H* = 6 h and 24 h are both reported. The
  origin never uses knowledge of the event's onset.
- **Time box, as scope:** the first candidate that passes the preflight; zero-shot only; CPU; the 12 test weeks;
  one context length (the documentation's recommended one) and the two horizons; no fine-tuning; no second
  model.
- **If the network or the package index refuses,** the task ends with the preflight report. The proxy and TLS
  settings are not worked around.
- **Dependencies** go into a scratch virtual environment outside the repository. `requirements*.txt` is not
  changed (it belongs to backend-engineer, and a research package must not reach the image).
- **Privacy:** inference is local. No reading is sent to any hosted API.

Trade-off: a pretrained model needs no clean weeks, which would help a new site. It costs a large dependency,
CPU time per tick, and a download the deployment may not allow. The spike measures only the first part.

---

## 5. LSTM-VAE re-measurement

The LSTM-VAE gives a score only (ADR-014 B9). The live threshold study (2026-11-28) found that no threshold
separated injected faults from clean ticks. Since then the tenant_1 model was replaced (2026-11-29) and the
`elbo_sum` objective exists (`src/config.py:187-240`) but has not been measured on faults. RR-6 and RR-7 measure,
on the same harness, whether a threshold on the score at the budget finds any family:

| Arm | Model | Note |
|---|---|---|
| A | The activated tenant_1 model (`shadow/cold_start/tenant_1/gh_A/20261129T205306Z`) | Workers cannot reach production. If the artifact file is not supplied, a local retrain with the production function (`train_shadow_model`, `src/models/shadow_retrain.py:460`) stands in and is labelled as a stand-in |
| B | The same training with `VAE_OBJECTIVE=elbo_sum` | The variable is read at import (`src/config.py:235`), so each arm trains in its own process |
| C | Hour of day (sine, cosine) as two extra inputs, `input_dim=6` | `LSTMVAE` takes `input_dim` (`src/models/lstm_vae.py:51-53`). Trained and scored inside the spike only. ADR-001 and ADR-016 decision 2 are not changed by this test |

Arm C is compared with a model trained in the same spike loop without the hour inputs: same rows, same seeds,
same objective. Otherwise the difference could come from the training loop and not from the input.

These arms keep the score-only rule. A good result here is an input to a later decision, not a change.

---

## 6. Stop rule

Read on the **test weeks**, with `k`, the model family and `L` fixed from the calibration weeks (§2.3), channel
set `S-roles` unless stated. One configuration is read, not the best of several.

The relation layer **passes** only if all of these hold:

1. **Budget:** its episodes per clean test week have median ≤ 1 and p90 ≤ 3, in total over its targets.
2. **Beats the rules:** for at least one of `decouple_temp_up`, `decouple_light_down`, `humidity_stuck` with
   jitter and `humidity_offset`, the lower Wilson bound of its recall is above the upper Wilson bound of the
   rules' recall on the same events, and also above its own clean coincidence's upper bound.
3. **Does no harm:** the result does not depend on the optimistic run (§2.1) or on target lags (§2.2).

If it fails, the spike ends. No shadow wiring is planned, the coverage report keeps saying these faults are
not watched, and this ADR gets the status "not adopted" with the measured figures. A failed spike is a valid
result: it replaces a belief with a number.

No target number is set for recall. The bars above compare measurements with each other.

---

## 7. File ownership

- The harness and the baseline are test code: `tests/research/injection/`, `tests/research/baseline/`,
  owner **qa-engineer** (row `tests/`).
- The spike code of RR-3 … RR-7 is assigned to **ml-engineer** by the goal, and the goal places it in a
  research area under `scripts/` or `tests/`. `scripts/` (outside `scripts/agents/`) has no row in the
  ownership table, so it is not used. `tests/` belongs to qa-engineer, and the table lets another worker write
  there only "the tests for its own change". A research spike is not that.
- **Open point for Eugene / the orchestrator, before RR-3 … RR-7 are dispatched:** confirm a row such as
  "ml-engineer: `tests/research/` subdirectories named in a task's `files_scope` (research spikes)" in
  `CLAUDE.md`. This ADR plans on it because the goal names both the agent and the area; the architect cannot
  edit `CLAUDE.md`. RR-1 and RR-2 do not depend on this.
- *Alternative:* `src/models/research/` is ml-engineer's by the table, but the goal says the spike does not
  live in `src/`, and code there ships in the image.
- Results are committed as aggregate figures only (`tests/research/results/`). The tenant corpus is customer
  data, stays outside the repository, and is read in place through `PASS1_TENANT_CSV`
  (`tests/models/test_pass1_tenant_corpus.py:59`, `:97-108`). CI never sets it, so CI runs only the synthetic
  unit tests of the research code.

---

## 8. If the spike passes (not planned here)

A new ADR amendment and new tasks are needed. The shape is fixed now so the spike measures the right thing:

- The layer becomes a tier-2 detector of ADR-016 §4.2: it switches on when a site has at least two `measured`
  channels, starts in **shadow**, calibrates on ≥ 4 (target 8) of the site's clean weeks, alerts only after its
  shadow episodes meet the budget, and returns to shadow if it exceeds the budget's p90 for two clean weeks.
- Owners must be assigned first: a detector module in `src/models/` (ml-engineer), constants in
  `src/config.py` (ml-engineer), wiring and per-site model storage in `src/api/` and `src/db/`
  (backend-engineer).
- **Single replica.** Nothing here may assume or propose more than one API replica. A per-site model is stored
  as an artifact and loaded by the one API process or the upload worker; no state is kept per process that a
  second replica would duplicate.

---

## 9. Consequences

- The repository gets a reusable injection harness with clean coincidence built in, and a dated baseline of
  today's rules on cross-sensor faults.
- One decision point (§6) with measured inputs, instead of a debate about neural networks.
- Cost: seven tasks; opt-in tenant runs that only a machine with the corpus can verify; research code under
  `tests/research/` that CI exercises only on synthetic data.
- Risk: 25 clean weeks of one site and one vendor. A pass at tenant_1 proves nothing about a second site
  (ADR-016 §5.4). With about 24 test events per family variant the intervals are wide, which is why the stop
  rule compares interval bounds and not point values.
