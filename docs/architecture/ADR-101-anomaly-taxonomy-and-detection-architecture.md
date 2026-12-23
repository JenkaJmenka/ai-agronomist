# ADR-101: Target anomaly taxonomy and detection architecture — one type, one owner, one chain

- Status: **Proposed, 2026-12-23 (reference document; plan only).** No task is added or changed in
  `.agents/tasks.json` (the goal forbids it). Nothing here changes `src/`, a switch, a flag or a Railway variable.
- Date: 2026-12-23
- Deciders: Eugene (every item of §9: removing or demoting a detector changes the product); architect (the rest)
- Purpose: the reference to **compare the code against and to prune it**. §3 is the taxonomy, §5 the chain, §6 the
  rules against duplicates and contradictions, §7 the paused work, §8 the list of code to compare, §9 the open
  decisions.
- Related: ADR-014 (one scoring path, §1 inventory, §8 outcome), ADR-016 (detection from available sensors, budget),
  ADR-029 / ADR-033 (relation residual), ADR-030 (site-detector layer, gates PR-G1 … PR-G4), ADR-047 / ADR-061
  (real-file check), ADR-055 (LSTM switch, heating rest), ADR-064 (relation graph: stop), ADR-065 / ADR-090 (humidity
  rest levels), ADR-072 / ADR-085 / ADR-096 (KB, AI review), ADR-092 (relation discovery), ADR-099 (evidence card,
  difference chart).
- Hard limits of this pass: no paid run, no production flag, no Mac run. Nothing was run.

## Коротко (українською)

1. **Один тип аномалії — один власник.** Сьогодні один і той самий випадок ловлять 2–4 детектори (застигання: три;
   рослина-повітря: два; зсув рівня: чотири). Таблиця §3 призначає кожному типу рівно один підхід: фізичне правило,
   статистичний метод, або нічого. LLM лише пояснює і сортує, не виявляє.
2. **Немає ознаки, яку можна перевірити на графіку або фізикою, — немає алерту.** Тому НЕ виявляємо: «втрачений
   зв'язок» між сенсорами (правила знаходять 0 з 24, граф має 0 працюючих зв'язків), зсув вологості без другого
   датчика, поломку обладнання без сигналу «запит», вихід за типові межі культури, загальний «статистичний» алерт.
3. **`pair_air_canopy` не перевіряє, чи ряди рухаються разом.** Він перевіряє, чи різниця «рослина − повітря»
   стоїть поза звичною смугою для цієї години. Це підтверджено кодом (§4). Назва в UI і в поясненнях має це казати.
4. **LSTM-VAE: лише тінь, поза продуктовим ланцюгом; не власник жодного типу; не видаляти остаточно.** Причина і
   найдешевший тест — §3.4.
5. **Один ланцюг для upload і live** (§5): прийом → очищення → детектор типу → епізод → докази → впевненість →
   пояснення LLM → відгук оператора → допуск до алерту. Сьогодні live вмикає чотири правила, які на upload
   вимкнені як занадто шумні (§8.2) — це суперечність між шляхами.
6. **Призупинені роботи:** PR 362 (картка доказів + графік різниці) — залишити; рівні спокою вологості (HI-*) —
   залишити як частину власника «застигання», але це не вмикає алерт; пошук зв'язків ADR-092 — зупинити (§7).
7. **Рішення за Євгеном — §9** (16 пунктів).

## 0. What was read, what was not

Read on 2026-12-23 (Read, Grep and Glob only; the architect has no shell):

- `/mnt/project-files/analysis/detector-types-generated-vs-real-2026-12-23.md` and
  `/mnt/project-files/analysis/lstm-rag-analysis-2026-12-22.md` (both in full; not repeated here, cited as **[A1]**
  and **[A2]**).
- `tests/research/results/`: `baseline_rules.md`, `lstm_recall.md`, `lstm_hour_input.md`, `product_stuck.md`,
  `product_pairs.md`, `real_data_check.md`, `real_data_recheck_deficit_min_duration.md` (first 120 lines),
  `relation_graph.md` (first 80 lines), `relation_graph_breaks.md`, `relation_spike_v2.md` (first 120 lines),
  `humidity_ideas_report.md` (first 120 lines), `heating_rest_check.md` (first 60 lines),
  `ai_review_run1_report.md` (first 90 lines).
- Code: `src/models/site_detection/pair_checks.py`, `residual_rule.py`, `registry.py` (all);
  `src/models/scoring/precedence.py`, `profiles.py` (all); `src/config.py:2576-2942`, `:3020-3055` and the Grep
  lines cited; class lists of the detector modules under `src/models/` (Grep);
  `src/models/setpoint_scada_detector.py` (Grep lines); `src/api/services/site_detection_alerts.py` (Grep lines).
- ADRs: 014 §1 to §2 and §8; 030 §0 to §3, §9 to §12; 055 §3; 065 §0 to §1; 085 header and §1; 090 §0 to §1, §6 to
  §9.2; 092 header to §2; 099 header to D4; 064 (status and §14 headings).
- `.agents/rules/common.md`, `lessons.md`, `progress.md` (all eight entries), `README.md`.

Not run: any command, test or git command. Not read: `origin/main` (the checkout was not compared with it);
`drift_watch.py`, `confidence_scorer.py`, `active_learner.py`, `stuck_tolerant.py`, the window and stream stages,
the live scorer, `web/`. Statements about those come from the ADRs named beside them and are marked so.
**ADR number:** Glob shows ADR-100 as the highest here; remote branches were not listed. The orchestrator checks
that no branch holds an `ADR-101*` before the commit.

**The agent file asks for tasks; the goal forbids them. The goal wins:** `tasks.json` is untouched.

## 1. The three tests every choice below passes

A type enters the taxonomy only when all three hold. A type that fails one is in §3.3 (not detected).

1. **A sign a person can check without an agronomist**: on a chart, by physics, or by standard documentation.
2. **Sensors the site is known to have.** Bound by inventory role and quantity (ADR-016 §2, ADR-030 §0.1), never
   by a column name. A missing sensor makes the type **inactive with a reason**; nothing is imputed.
3. **Measured evidence in `tests/research/results/`**: found on injected faults (hits above clean coincidence) and
   quiet on clean weeks (budget of ADR-016 §4.4: median ≤ 1, p90 ≤ 3 episodes per clean week). A type without the
   measurement is **shadow**, whatever its code does today.

The main limit stays the one [A1] and [A2] name: **there is no human-labelled real fault.** "True" and "false" on
the tenant file are our own rules S2 / S3 / S6 (ADR-047 D4). Every real-file figure below is a rule's verdict.

Sensors assumed, from the one real inventory we have (ADR-092 §1 item 3):

| Tier | Channels (quantity) | Assumed at |
|---|---|---|
| Core | air temperature, relative humidity | every site |
| Common | light / radiation, outdoor temperature, CO2, wind | most sites |
| Site-specific | canopy temperature, humidity deficit, pipe temperatures, vent and screen position, heating setpoint, a second probe of one quantity | only where the inventory lists them |

## 2. Approaches (exactly one owns each type)

- **P: physical rule.** A fixed limit from physics or documentation, or a setpoint the site itself provides. No
  learning from data except a per-site margin.
- **S: statistical method.** A statistic of the site's own clean data with a level `k` calibrated on clean weeks
  only (the pattern of `residual_rule.calibrate_k`, `residual_rule.py:197-228`).
- **L: LLM reasoning.** Explains and triages an episode from its evidence. **Never detects, never opens, closes,
  mutes or relabels an episode** (§5 stage 7, §6 R6). L owns no type.

## 3. Part 1: the taxonomy

### 3.1 Types we detect

Status words: **alert-eligible** = evidence of §1 test 3 exists; **shadow** = runs and stores episodes, never an
alert; **inactive** = sensors missing. "Today" names the code that sees the type now; several names = a duplicate.

| # | Type id | Meaning in plain words | Checkable sign | Sensors; when missing | Owner | Evidence | Target status | Today (duplicates) |
|---|---|---|---|---|---|---|---|---|
| 1 | `gap` | Readings stopped arriving | Chart: no points for longer than a few sample intervals | Any channel. Never inactive | **P** | None on the harness ([A1]: live input never tested). Deterministic | alert-eligible as a data-quality episode; masks stages 3+ for its span | `DropoutDetector` (API only); upload drops NaN rows; live forward-fills (ADR-014 §1 row 3) |
| 2 | `out_of_range` | A value physics forbids | Documentation: RH outside 0–100 %, negative light, light above the dark level at night on an outdoor light sensor, temperature outside the sensor's range | Any channel with a limit in `OOB_LIMITS`. No limit for a quantity: inactive for it | **P** | None on the harness. Deterministic. B1: 222 → 0 false `nocturnal_light` votes once the clock was the row's own (ADR-014 §8) | alert-eligible; masks stages 3+ for the sample | `OutOfBoundsDetector`; `PhysicsValidator`; OOB handled three ways by path (ADR-014 §1 row 2) |
| 3 | `spike` | One to three samples jump away and come back | Chart: isolated point(s) far from both neighbours | One channel. Core | **S** (rolling MAD) | 24/24, 0 clean coincidence (`baseline_rules.md`). Budget kept. Temperature only on upload | alert-eligible (temperature); humidity shadow until measured on upload | `spike_mad` **and** `noise` both fire: on 50 events noise 50, spike_mad 47 (`baseline_rules.md:23`) |
| 4 | `level_shift` | The level jumps and stays | Chart: a step; mean after differs from mean before, and holds | One channel. Core | **S** (same short-window detector as 3 and 5, labelled by shape, §6 R4) | 24/24, 0 clean, but **through the noise rule** ("noise 50, spike_mad 1", `baseline_rules.md:56`); `pair_air_canopy` also 24/24 (`product_pairs.md:84`) | alert-eligible (temperature) | `noise` (mislabels it `accuracy_decline`), `change_point` (BOCPD; live and API only; 18 / 37.6 episodes per clean week on upload, ADR-014 §8 B7), `pair_air_canopy`, rolling z |
| 5 | `noise` | The reading jitters much more than usual around the same level | Chart: fast up-down for 20+ samples; variance ratio against the clean noise floor | One channel. Core | **S** (variance ratio) | 24/24, 0 clean; median delay 22.5 min. Clean p90 5.8 per week on the tenant year (ADR-014 §8 B7, accepted by Eugene 2026-11-30) | alert-eligible | `noise`, `spike_mad` (23 of 50) |
| 6 | `stuck` | The reading stops moving although the quantity normally moves | Chart: flat line longer than the site's learned minimum, **and not a known rest state** (saturation, heating at rest, controlled level) | One channel whose flat line is not normal (§3.2). Core for air temperature | **S** (`stuck_tolerant`: per-site tolerance and duration; rest explanations are part of this owner) | Temperature: 24/24, 2 clean; real file 9 true, 0 false. Humidity: 18/24; real file 8 true, 136 false, 11 unclear. Pipes: 14/24 and 11/24; real file 7 true / 4 false and 11 / 21 after heating rest (`product_stuck.md`, `real_data_check.md`, `heating_rest_check.md`, ADR-065 §1) | air and canopy temperature: alert-eligible. Humidity, pipes: **shadow**. Derived, actuator and setpoint channels: not scored (§3.2) | Three: `StuckFaultDetector` / `WallclockStuckDetector` (upload only), `sensor_flatline` (live and API, 20 samples), `stuck_tolerant` |
| 7 | `pair_divergence` | Two readings that should agree differ by more than usual for that hour, and stay so | Chart of the **difference** against its clean band (ADR-099 D5) | Two channels by quantity at one location: (a) two probes of one quantity; (b) canopy and air temperature; (c) measured humidity deficit against the one computed from T and RH. A missing partner, or a derived one: inactive with the reason | **S** (shared persistent-residual rule) on a pair chosen by **P** | (b): canopy +2 °C 23/24, 1 clean; clean budget median 1, p90 2. Real file 41 true / 19 false / 58 unclear; with day window and season map 23 / 3 / 36, losing 20 of the 41. (a), (c): 0 episodes, inactive at tenant_1 (`product_pairs.md`, `real_data_recheck_deficit_min_duration.md`) | (b): alert-eligible by kind (PR-G3), shadow at tenant_1 ("over budget"). (a), (c): shadow until a site has the sensors and its own go | (b) `pair_air_canopy` **and** `thermal_divergence` (fixed 5 °C). (a) `pair_redundant`, `BiasDualSensorDetector`, `BiasOffsetDetector` (dead). (c) `pair_psychrometric`, `validate_row` (fixed 0.5 g/m³), upload stat-pair suppression |
| 8 | `setpoint_not_reached` | The climate stays on the wrong side of a setpoint the site itself sends | Chart: measured line against the setpoint line, gap above a margin for longer than a set time | The measured quantity **and its own setpoint channel**. No setpoint channel: inactive. tenant_1 has one (heating) | **P** (margin and duration; one-sided where the setpoint is a threshold) | No injected family. As built: 25 / 34.4 episodes per clean week on upload (ADR-014 §8 B7). `heating_setpoint_lifts_air` rejected as unstable, r 0.374 (`relation_graph.md:21`) | **shadow** | `under_heating`, `over_heating` (on for live, off for upload) |
| 9 | `drift` | A slow change over days or weeks | Chart of daily means of a **difference** (type 7 pair) or of a physics residual trending away | A witness: a pair of type 7. No witness: not detected (§3.3) | **S** (`drift_watch`, hourly means, weeks scale) | None on the harness ([A1]: CUSUM never tested). Not read in this pass | **shadow / review-first** (ADR-088), as today | `drift_watch`; two classes named `CUSUMDriftDetector` (`cusum_drift_detector.py:43`, `drift_detector.py:106`); `DriftDetector`; EMA (non-voting) |

Where the goal's list lands: spike 3; noise 5; dropout/gap 1; stuck/flat 6; level shift 4, drift 9;
out-of-physical-range 2; sensor bias against a redundant sensor 7(a); lost relation → §3.3 and §4; setpoint not
reached 8; equipment fault through pipes and valves → 8 when a pipe setpoint exists, else §3.3; humidity offset →
7(a) or 7(c) when a witness exists, else §3.3.

### 3.2 Which channels `stuck` may score

A flat line is a sign only where the quantity normally moves.

| Channel kind | Decision | Why |
|---|---|---|
| Air temperature, canopy temperature | score, alert-eligible | 24/24 and 19/24 found; 9 true, 0 false on the real file for air temperature |
| Relative humidity | score, **shadow** | Humidity rests at controlled levels: 136 of 144 judged episodes are false by our rules. Rest levels (ADR-090) clear 77 of the 136 and leave 59 false against 8 true |
| Pipe temperature | score, **shadow** | Recall 46–58 %, clean coincidence 12–54 % (`product_stuck.md`); a pipe rests whenever heating is not demanded |
| A channel computed from others (derived test: `pair_checks.py:427-433`) | **not scored** | It repeats its source: every long `measured_hd` episode starts within 15 minutes of a humidity episode (`real_data_check.md`) |
| Actuator positions, setpoints | **not scored** | Flat is their normal state |

### 3.3 Types we do NOT detect

| Type | Why not | What would change it |
|---|---|---|
| **Lost relation** (two series stop moving together: canopy and air, light → temperature, vent → humidity) | Not enough signal. The relation graph has **0 powered links of 4** at its k; it read all 155 humidity episodes `not_testable` and found 0/24 in every injected family (`relation_graph_breaks.md`). The driver is still in 59–67 % of windows for `canopy_follows_air`; control loops hide or reverse the others (ADR-092 §1 item 2). Rules find `decouple_light_down` 0/24. A stopped response is `stuck` (6); a shifted one is `pair_divergence` (7) | A site where the driver moves and no controller answers it; then the test of §3.4 |
| **Humidity offset with one humidity probe** | The sign is not checkable: nothing independent says what the humidity should be. At tenant_1 the humidity deficit is computed from the same probe. A model that predicts humidity from other channels cannot tell a sensor offset from a real climate change. Rules 1/24; `pair_air_canopy` 0/24 | A second RH probe or an independently measured deficit → type 7. Or the test of §3.4 passing, as a **review item**, not an alert |
| **Equipment fault through pipes or valves, without a demand signal** | No measured link: `heating_setpoint_drives_pipe` rejected (r 0.163, 0.128), `pipe_heats_air` rejected, `pipe_dries_air` rejected (`relation_graph.md`). Without "heat was asked for", a cold pipe is not a sign | A pipe setpoint or valve position channel → type 8 on the pipe |
| **Slow drift of a single channel** | Not separable from the season without a witness | A pair → type 9 |
| **Breach of default crop bands** | 113 / 136.8 episodes per clean week (ADR-014 §8 B7); the limits are not the grower's (ADR-015) | The grower's own saved limits → type 8 |
| **"Unusual for this hour / for the last day"** (`diurnal`, rolling z `statistical`) | No type and no sign. Diurnal: 10 / 24 per clean week. Rolling z: 309 of the 413 clean-year alerts, 293 of them on humidity deficit, pipes and canopy temperature, never checked against a fault ([A1]; `baseline_rules.md:174`). Its one measured use (jittered humidity freeze, found after 1450 min) is covered by `stuck_tolerant` at 115 min | Nothing planned |
| **Joint implausibility** (Mahalanobis, ensemble, isolation forest), **LSTM score as an alert** | Non-voting today; no sign a person can check; no channel named | §3.4 for the LSTM |
| **Climate risk states** (`dehumidification_failure`, `humidity_saturation_risk`) | An agronomic judgement, not a data fault; no agronomist is available | A separate advisory product, outside this chain |
| **CO2 and wind faults beyond `gap`, `out_of_range`** | Never measured ([A1]) | An injected family |

### 3.4 Decision on the LSTM-VAE

**Decision: shadow only, outside the product chain. Owner of no type. Not retired for good.**

Evidence (figures in `lstm_recall.md`, `lstm_hour_input.md`; reading in [A2], not repeated):

1. **As configured in production it carries no signal.** Arm A (production objective; a stand-in, not the
   production artifact): KL about 5e-5, 0 active latent units. At the shipped live level 0.05 its hits equal its
   clean coincidence in every family (for example spike 6/24 with 6 clean). ADR-014 B2 measured the live LSTM
   flagging 77 % and 99 % of ticks.
2. **It owns nothing the rules own.** Arm B (fixed objective): spike 0–1/24, noise 1/24, temperature stuck 5–7/24,
   against 24, 24 and 22–24 for the rules.
3. **It has one measured advantage, on a type §3.3 does not alert on.** Arm B, the one seed that kept the budget on
   test weeks (seed 1): humidity −10 %RH for 12 h, 13/24 (Wilson 35–72 %) with 2 clean, against 0/24 for the
   relation residual (upper bound 14 %) and 1/24 for the rules. On +10 %RH for 12 h it is **not** separated: 19/24
   (60–91 %) against the relation residual's 12/24 (31–69 %). `decouple_light_down` f 0.25: 8–9/24; f 0.5: 0.
4. **The measurement is not honest enough to promote it:** the budget is exceeded on test weeks in 2 of 3 seeds;
   the models trained on the test weeks; a hit counts on any channel, so the model cannot say which sensor; four
   channels only; the hour-of-day input made every family worse (`lstm_hour_input.md`).

Consequences: the score is not an alert (already so, `config.py:2803-2807`), is not shown to the operator as if it
meant something, and the product does not depend on it (ADR-055 gives the switch `LSTM_VAE_ENABLED`; setting it is
Eugene's, §9 item 6). Checkpoints and training code stay. This closes gate PR-G2 of ADR-030 §12 as "shadow, not
score in the product" if Eugene agrees.

**The cheapest test that would change the decision** (CPU only, no paid call, the existing RR-1 / RR-6 harness;
it needs the tenant file, which exists only on Eugene's Mac, so it is **not run under this goal's limits**):

- Families: `humidity_offset` (four variants), `rh_offset`, `decouple_light_down` only.
- Three arms on the same events: (1) LSTM-VAE, `elbo_sum`, three seeds, **trained on the calibration weeks only**;
  (2) the relation residual `boosted_trees:S-roles:12h` as it is; (3) a trivial baseline: humidity minus its
  per-hour clean median through `residual_rule`, no model.
- A hit is counted only when the alert names the faulty channel (for the LSTM: the largest per-channel
  reconstruction error in the window).
- Threshold from calibration weeks; the budget must hold on the test weeks for all three seeds.
- **Rule, fixed here:** the LSTM becomes a candidate owner of a shadow type "humidity deviation" only if, on the
  test weeks and for every seed, the lower Wilson bound of its recall in at least one family is above the upper
  bound of both other arms and above the upper bound of its own clean coincidence. Otherwise: retire, with the
  plan ADR-030 §11 asks for. If arm (3) matches arm (2), the relation residual is retired with it.

Not answerable here: whether the production checkpoint (activated 2026-11-29) is collapsed like its stand-in. That
is one read of its KL per latent unit, and it needs production access.

## 4. Finding to verify against the code: `pair_air_canopy`

**Claim:** it tests a steady canopy-minus-air residual against a per-hour band, not whether the two series move
together; and rule-based detection finds almost no lost relation.

**Verified by reading:**

- The residual is the plain difference: `canopy.to_numpy() - air.to_numpy()` (`pair_checks.py:583-588`).
- It is standardised by a centre and scale per UTC hour of day from clean weeks:
  `z = (residual - centre[hour]) / scale[hour]` (`residual_rule.py:126-136`; scale built at `:63-90`, or one spread
  per day and night regime at `:93-123`).
- An alert needs `|z| >= k` in a share of the trailing window (`residual_rule.py:160-186`). No correlation, gain or
  lag is computed anywhere on this path. The detector's own text says "canopy temperature − air temperature"
  (`pair_checks.py:464`).
- So two series that move perfectly together but one degree further apart alert; two series that stop moving
  together while their difference stays inside the hourly band do not.
- What it finds agrees with that reading: a canopy offset (23/24), an air temperature step (24/24), a slow air
  temperature ramp only when large (+2 °C 4/24, +4 °C 20/24) (`product_pairs.md`).
- "Finds almost no lost relation": §3.3 row 1. The one module that does compute co-movement,
  `CorrelationBreakdownDetector` (rolling Pearson, `correlation_breakdown_detector.py:68`), runs only on the API
  path when the caller sends `sensor_pairs` (ADR-014 §1 row 11) and has no measurement.

**Decision:** the type is `pair_divergence`, not "relation". UI text, evidence and LLM prompts say "difference
outside its usual band for this hour". On the real file 58 of 118 episodes are unclear because the band was
learned before a crop changeover (`real_data_check.md`): the band, not the plant, may have moved. Its evidence must
therefore always carry the calibration span.

## 5. Part 2: one chain from data to alert

The same nine stages for upload and live. "Same" means: the same detector code, the same stored parameters, on the
same stored rows; a path may differ only in when the stage is triggered.

| # | Stage | What it does | Rule |
|---|---|---|---|
| 1 | **Ingest** | The vendor adapter parses, converts units, stamps each row with its own time and stores it in `raw_readings`. The inventory gives each channel a role, quantity and status | Detection reads stored rows only (ADR-030 §3.1). No wall clock (ADR-014 B1) |
| 2 | **Cleaning** | Finds `gap` and `out_of_range`; marks derived channels; drops duplicate timestamps. Output: the rows plus a **mask** | Later stages never score a masked sample or a derived channel. A cleaning episode is a data-quality episode and wins any overlap (§6 R3) |
| 3 | **Per-type detector** | One registered kind per type, with the protocol of ADR-030 §4: `plan` from the inventory (bound or inactive with a reason), `calibrate` on clean weeks only, `detect` on a frame | One type, one owner (§6 R1). Levels come from clean data only |
| 4 | **Episode** | Runs of detections of one type on one subject, merged at 60 minutes (`SITE_DETECTOR_EPISODE_GAP_MINUTES`), keyed by (site, type, subject, onset) | A second run over the same rows writes nothing new. Every episode has a `mode`: shadow or alert |
| 5 | **Evidence** | One format for every type (§5.1), aggregates only, stored with the episode | The only thing stages 6 to 8 and the UI read. No stage re-derives a number |
| 6 | **Confidence** | A grade `high` / `medium` / `low` from a fixed table (§5.2), stored in the evidence | Not a learned probability: there are no labels to learn it from |
| 7 | **LLM explanation** | Explains the episode from the evidence pack and gives a triage word (`plausible_fault`, `likely_false_alarm`, `cannot_tell`) | Advice only. It changes no state (§6 R6). Off by default (ADR-085) |
| 8 | **Operator feedback** | The operator marks the episode true, false or unclear | The only source of real labels. It may mute a binding (ADR-081) and it feeds the next gate read. It does not retune a level by itself (§9 item 12) |
| 9 | **Alert gating** | Decides shadow or alert when the episode is written | All must hold: the type's kind switch is on with a recorded gate; the binding meets the site's own clean-week budget; no cleaning episode covers it; it is the winner of its overlap (§6 R3); not muted |

Trigger: after an upload has persisted, and on the 900 s timer for sites whose rows keep arriving (ADR-030 §3.1).
The consequence is stated plainly: a live alert can be up to 15 minutes plus the detector's window late, and a
preview upload (nothing persisted) gets no detection. For a greenhouse this is acceptable; it removes the whole
class of upload-against-live differences ADR-014 was written for.

### 5.1 The shared evidence format

Every detector writes the same top-level fields; a type adds its own scalars under `facts`. This is the shape
ADR-099 D3 already reads (`pair`, `facts`), made the contract.

| Field | Content |
|---|---|
| `type`, `owner` | The taxonomy id of §3.1 and the detector id |
| `subject` | The channel(s) by key, with role and quantity. A pair lists both and says it cannot name the faulty one |
| `onset`, `detected`, `end`, `ongoing`, `duration_hours`, `coverage` | Times and the share of finite samples |
| `observed`, `expected`, `deviation` | What was measured; the band, limit or setpoint it was judged against; the distance in units and in clean spreads |
| `calibration` | Clean weeks used, their span, `k`, window, season and regime if any |
| `sign` | One sentence from a template: what to look at on which chart |
| `context` | Facts that excuse or support: rest state, repeats of the level (ADR-085), a witness |
| `also_seen` | Other types that detected the same subject and period and lost (§6 R3) |
| `confidence` | The grade of §5.2 and the rows that gave it |

Lists hold at most 8 items and never a series (`config.py:3030`; ADR-090 D3 lifts it for one named list only).

### 5.2 Confidence

| Grade | Rule |
|---|---|
| `high` | A physical rule fired (types 1, 2), **or** a statistical type with a witness: a second, independent detection in `also_seen` or `context` (for example a temperature `level_shift` with a `pair_divergence` over the same span) |
| `medium` | A statistical type, alert-eligible, deviation at least twice its level, no excusing context |
| `low` | Anything with an excusing context (the level repeats in two or more other episodes; a rest state; the calibration span ended before a known change), or a deviation just above its level |

A `low` episode is still written. Whether `low` may alert is §9 item 15.

## 6. Rules against duplicates and contradictions

- **R1. One type, one owner.** The table of §3.1 is the register. A new detector names the type it owns; if the
  type has an owner, the new one replaces it or is not built.
- **R2. No type, no alert.** A detector that cannot name a type of §3.1 and its sign writes no alert: LSTM score,
  rolling z, Mahalanobis, ensemble, diurnal.
- **R3. One subject, one period, one episode.** When two types detect overlapping periods on the same channel, one
  episode is written with the winner's type; the others go to `also_seen`. Fixed order, most specific first:
  `gap` > `out_of_range` > `stuck` > `spike` > `level_shift` > `noise` > `setpoint_not_reached` >
  `pair_divergence` > `drift`. A pair episode is written by itself only when no single-channel type fired on either
  of its channels; otherwise it is the witness of that episode (§5.2). Today only one such rule exists:
  `stuck_tolerant` yields to an overlapping `stuck_fault` row (`site_detection_alerts.py:23-24`).
- **R4. Spike, level shift and noise are one detector's three labels.** They are told apart by shape on the same
  window, by a fixed rule: back within three samples → `spike`; the mean after differs from the mean before and
  holds → `level_shift`; otherwise → `noise`. This ends "noise 50, spike_mad 47" on the same 50 events and the
  mislabel of a step as `accuracy_decline` (`precedence.py:131-136`).
- **R5. A derived channel is never a subject.** It may appear in `context`.
- **R6. The detector decides, the LLM explains.** If the explanation contradicts the detector, the episode stands
  and the triage word is shown beside it. Measured reason: with repeat facts on the card the AI review called 53 of
  68 false episodes false alarms, and also 3 of the 4 true ones; it called none of the true ones a plausible fault
  in any arm (`ai_review_run1_report.md`). With the knowledge base it answered `cannot_tell` 95 times of 95 ([A2]).
- **R7. An excuse lives inside the owner.** Heating rest, limit rest and rest levels are parts of `stuck`, not
  detectors that argue with it. The episode is not written, or is written `low` with the excuse in `context`.
- **R8. One switch value for both paths.** A type is on for upload and live, or off for both. No per-path
  `LEGACY_*` value survives for a type's on/off.
- **R9. One vocabulary.** The type ids of §3.1 replace the fault-type labels of the two label tables (ADR-030
  §9.3). `unknown` is not a type.
- **R10. Promotion needs a dated measurement.** Shadow to alert: the type's injected-fault report and clean budget,
  then the site's own budget, then Eugene's recorded go (ADR-030 §9).

### 6.1 Left out on purpose

No voting or weighting between detectors; no ensemble; no learned confidence; no relation graph in the product; no
second explainer; no new episode table (the `mode` column of `site_detector_episodes` already separates shadow from
alert); no per-tenant model; no automatic threshold retuning from feedback; no knowledge-base retrieval in the
chain until a 2 × 2 test of [A2] shows it helps.

## 7. Paused and unmerged work

| Work | Decision | Reason and what changes |
|---|---|---|
| **PR 362: evidence card and difference chart** (ADR-099) | **Keep.** | It is stage 5 of the chain, and the difference chart is the checkable sign of type 7. Its endpoint already reads evidence by shape, not by detector id. Follow-ups, not blockers: the card names the type `pair_divergence` in the words of §4 and shows the calibration span; the `pair` / `facts` shape becomes the contract of §5.1 |
| **Humidity rest levels** (`agent/HI-*`, ADR-065, ADR-090) | **Keep, with a changed meaning.** | It is an excuse inside the `stuck` owner (R7), the right place and form. But it does not make humidity `stuck` alert-eligible: after clearing 77 of 136, 59 false episodes remain against 8 true, by rules that are partly circular. The merge rule of ADR-090 §6 and §9 stands; the merge changes shadow episodes only. Its fault check needs a Mac run, so it waits |
| **Relation discovery** (ADR-092, `SRD-*`) | **Drop from the architecture; park the branch.** | Lost relation is not a detected type (§3.3). ADR-064 showed the obstacle is power, not the number of known links: 6 links confirmed, 0 powered. More links do not move that. The run needs the Mac. Nothing in `src/` depends on it. Revive only if §9 item 9 is answered "yes, as research" |
| **Relation residual, humidity only, shadow** (ADR-033, gate PR-G1; PR-G4 open) | **Hold; decide by the test of §3.4.** | It is the only budget-keeping detector of a humidity offset (+10 %RH 72 h: 23/24, 3 clean; −10 %RH 12 h: 0/24). It competes with the LSTM for a type §3.3 does not alert on. `relation_residual` is not in the registry today (`registry.py:16-21`) |
| **Knowledge base, AI review** (ADR-072, ADR-085, ADR-096) | **Keep the flag off.** | Stage 7 is advice. No further paid run is planned here |

## 8. Compare the code against this (prune list)

Found by reading; each line is a place where today's code differs from §3 to §6. Nothing is changed by this ADR.

### 8.1 Duplicates: several detectors for one type

| Type | Detectors today | Where |
|---|---|---|
| `stuck` | three | `stuck_fault_detector.py:49`, `:916` (upload only, `config.py:2685-2689`); `sensor_flatline` (`precedence.py:165-171`); `stuck_tolerant` (`registry.py:17`) |
| `pair_divergence` (b) | two, with different limits | `pair_air_canopy` (`pair_checks.py:451`); `thermal_divergence`, fixed 5 °C (`setpoint_scada_detector.py:337-359`, `config.py:1227`). One can alert while the other is silent |
| `pair_divergence` (a) | three | `pair_redundant` (`pair_checks.py:591`); `BiasDualSensorDetector` (`bias_dual_sensor_detector.py:19`); `BiasOffsetDetector` (`bias_detector.py:27`, dead: ADR-014 §1 row 10) |
| `pair_divergence` (c) | three, one of which calls the input unusable | `pair_psychrometric` reads the deficit as derived at tenant_1 (`pair_checks.py:427-433`); `validate_row` checks the same deficit against a fixed 0.5 g/m³ (`psychrometric_validator.py:90`, `config.py:1379`); upload stat-pair suppression (ADR-014 §1 row 16) |
| `level_shift`, `drift` | six | `noise` rule (in practice); `BOCPDDetector` (`bocpd_detector.py:35`); two `CUSUMDriftDetector` classes; `DriftDetector` (`drift_detector.py:29`); `drift_watch` |
| `spike` / `noise` | two fire together | `baseline_rules.md:23`, `:45` |
| "per hour of day" statistics | four | `DiurnalProfileDetector`, `HourOfDayResidualDetector`, rolling z (`ColdRunStatisticalDetector`), `residual_rule.hour_scale` |
| LSTM decision | three policies for a score that may not alert | `profiles.py:115-121`, `:136-138`, `:153-155`; `config.py:2803-2807` |

### 8.2 Contradictions between upload and live

Per `config.py`: change point (`:2846-2850`), diurnal (`:2855-2859`), band (`:2865-2869`) and setpoint rules
(`:2874-2878`) are **on for live and the API, off for upload**. On upload they were measured at 18 / 37.6,
10 / 24, 113 / 136.8 and 25 / 34.4 episodes per clean week (median / p90, ADR-014 §8 B7) and left off for that
reason. Rolling z and duration stuck are the reverse: upload only (`:2675-2689`). Spike covers humidity on live
and not on upload (ADR-014 §2.3). The same greenhouse therefore gets different alerts by path. The live rates were
not measured in the files read.

### 8.3 Code with no place in the chain (compare, then prune; wiring not verified in this pass)

`ensemble_detector.py`, `multivariate_mahalanobis_detector.py`, `pattern_detector.py`, `fault_classifier.py`,
`root_cause_analyzer.py`, `root_cause_reasoning.py`, `recommendation_engine.py`, `gas_anomaly_detector.py`,
`src/models/network/` (six detectors of network traffic), `online_learner.py`, `transfer_learner.py`,
`catastrophic_forgetting.py`, `correlation_breakdown_detector.py`, and
`site_detection/relation_breaks.py`, `relation_validation.py`, `relation_catalogue.py`, `response.py` (in `src/`,
not registered, no product caller found by Grep).

## 9. Open decisions for Eugene

Each changes what the operator sees. The recommendation is the architect's; none is taken.

| # | Decision | Recommendation | What the product loses |
|---|---|---|---|
| 1 | Stop rolling-z `statistical` alerts | Yes | 309 of 413 clean-year upload alerts; the late catch of a jittered 24 h humidity freeze, which `stuck_tolerant` covers |
| 2 | `stuck`: do not score derived, actuator and setpoint channels; pipes to shadow | Yes | Pipe and humidity-deficit stuck alerts (by our rules 7 + 11 true against 4 + 21 false on pipes after heating rest) |
| 3 | Humidity `stuck` stays shadow, also after the rest-level build | Yes, until an operator has labelled episodes | Humidity stuck alerts (8 true of 155 by our rules) |
| 4 | Retire the exact `stuck_fault` rule and `sensor_flatline` in favour of `stuck_tolerant` | Yes, after `stuck_tolerant` is shown to find every exact freeze the old rule finds | Stuck on preview uploads; live stuck within 20 samples becomes stuck after the learned duration plus the timer |
| 5 | Remove fixed `thermal_divergence` (5 °C) and fixed `validate_row` tolerance where a pair check is bound | Yes | Two fixed limits that need no calibration at a new site; keep them only while a site is `calibrating` |
| 6 | LSTM-VAE: accept "shadow only" (closes PR-G2); set `LSTM_VAE_ENABLED=false` in production and remove the score from operator views | Yes to both; the variable is yours to set | The live score line; "sequences processed" on the upload panel reads 0 (ADR-055 §3.3) |
| 7 | Run the test of §3.4 (CPU, on the Mac) | Yes, once; it decides the LSTM and the relation residual together | Nothing |
| 8 | Accept that a humidity offset is not detected at a site with one humidity probe | Yes | A fault class the rules never found (1/24) |
| 9 | Accept that a lost relation is not detected; rename `pair_air_canopy` in every text; park ADR-092 | Yes | The claim "we detect broken sensor relations" |
| 10 | Live: switch off change point, diurnal, band and setpoint rules, as on upload (§8.2) | Yes, or measure the live rates first if you prefer | Four live alert kinds; default-band alerts at sites with no saved limits |
| 11 | All types run on stored rows through one runner (§5); the live tick does ingest and cleaning only | Yes, as the target; moved type by type when touched | Live alerts within one tick; up to 15 minutes plus the window instead |
| 12 | Feedback does not retune thresholds or weights by itself | Yes: freeze it until labelled episodes exist in number (ADR-055 §3.1 says the active learner does this today; not read here) | Automatic adaptation, unmeasured |
| 13 | `setpoint_not_reached`: build the measurement (an injected "air below heating setpoint" family and the clean budget) or leave it shadow with no work | Leave shadow; measure when a second site has setpoints | Nothing now |
| 14 | `spike` on humidity for upload: measure, or keep temperature only | Keep temperature only | Nothing now |
| 15 | May a `low` confidence episode alert? | No: `low` is shown in the list, not notified | Alerts with an excuse attached |
| 16 | Who labels: operator feedback as the only real labels; a target count before any promotion of a shadow type | Yes; name the count | Nothing; it is the main risk [A2] names |

## 10. Limits of this ADR

- One site, one vendor, one year; the figures are from 2026-12-09 to 2026-12-16 runs and predate some later fixes.
- "True" and "false" on the real file are rule verdicts, partly circular (ADR-065 §1 finding 4).
- Types 1, 2 and 9 have no harness measurement; their status rests on determinism (1, 2) or on ADRs not re-read (9).
- §8 lists what was found by reading the named files; it is not a complete audit of `src/models/`.
- No number here is a target. A later task that cites one re-measures it on `origin/main` first.
