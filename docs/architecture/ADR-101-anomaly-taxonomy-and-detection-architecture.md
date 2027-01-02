# ADR-101: Target anomaly taxonomy and detection architecture — one type, one owner, one chain

- Status: **Proposed, 2026-12-23, amended the same day (amendment 1, see the update note below).** Reference
  document; plan only. No task is added or changed in `.agents/tasks.json` (both goals forbid it). Nothing here
  changes `src/`, a switch, a flag or a Railway variable.
  **Decision 1 recorded 2026-12-23 (third pass, §9.1 and §11):** Eugene decided item 18 of §9 (replace the five
  `PhysicsValidator` rules by the relations of §3.5). That pass adds the gated tasks `PV-G0` and `T-PV-*` to
  `.agents/tasks.json`; nothing else of §9 is decided, and this ADR still changes no code, switch or variable.
  **Decision recorded 2026-12-28 (§11.9):** Eugene confirmed that a month of 100 % RH is a probable sensor
  fault and must show as one episode that says so (type 11, `pinned_at_limit`). That pass adds `T-PIN-1`,
  `T-PIN-1c` and `T-PIN-2`; it amends the wording of §3.1 row 11 and covers R01 only.
  **Amended 2026-12-28 (§11.9.8):** the Mac run M7 read `pieces`; rule D25a (a dip shorter than the cap does
  not end a stay). That pass adds `T-PIN-1b` and re-plans `T-PIN-1c` and `T-PIN-2`.
  **Amended 2026-12-31 (§11.11):** a slope-and-size condition on `pair_air_canopy` is measured offline first
  (rule SL1, probe only, no `src/` change). That pass adds `T-SL-1` and `T-SL-1c`.
  **Amended 2026-12-31 (§11.12):** Eugene, 31 Dec 19:24: the system learns to join the pieces of one event.
  Rule MG1 (pair-check episodes of one binding not more than one day cycle apart are one episode), measured
  by a probe first. That pass adds `T-MG-1`, `T-MG-1c` and the gated product task `T-MG-2`.
  **Amended 2027-01-01 (§11.13):** step 2 of the order Eugene agreed on 31 Dec: a norm by regime for the
  air-canopy pair (sun and humidity beside the hour of day) and for the pipes, measured offline first (rules
  RN1 and RP1, probes only, no `src/` change). That pass adds `T-RN-1`, `T-RN-1c`, `T-RN-2` and `T-RN-2c`.
  **Amended 2027-01-01 (§11.13.10, ADR-119):** the engine of `T-RN-1` could split only at a median, so the
  pipe probe could not split by regime. The engine gets one optional keyword (`given_sides`, default = the
  median split); `T-RN-2` is widened by that closed edit. RN1, RP1 and both readings are unchanged.
  **Amended 2027-01-02 (§11.15):** which excuse hides control-set case G09, and what a time cap on it (R7)
  would add or break, is measured offline first (rule EC1, probe only, no `src/` change). That pass adds
  `T-EX-1` and `T-EX-1c`; no product task is planned.
  **Amended 2027-01-02 (§11.16):** what leaving out the `stuck_tolerant` rows of the relative-humidity
  channel would change (cases, true episodes, the kind's budget) is measured offline first (rule HL1, probe
  only, no `src/` change). That pass adds `T-HL-1` and `T-HL-1c`; no product task is planned.
- Date: 2026-12-23
- Deciders: Eugene (every item of §9: removing or demoting a detector changes the product); architect (the rest)
- Purpose: the reference to **compare the code against and to prune it**. §3 is the taxonomy (§3.5 the physical
  model layer), §5 the chain, §6 the rules against duplicates and contradictions, §7 the paused work, §8 the list
  of code to compare (§8.4 the changes of behaviour, kept apart from simplification), §9 the open decisions.
- Related: ADR-014 (one scoring path, §1 inventory, §8 outcome), ADR-016 (detection from available sensors, budget),
  ADR-029 / ADR-033 (relation residual), ADR-030 (site-detector layer, gates PR-G1 … PR-G4), ADR-047 / ADR-061
  (real-file check), ADR-055 (LSTM switch, heating rest), ADR-064 (relation graph: stop), ADR-065 / ADR-090 (humidity
  rest levels), ADR-072 / ADR-085 / ADR-096 (KB, AI review), ADR-092 (relation discovery), ADR-099 (evidence card,
  difference chart).
- Hard limits of both passes: no paid run, no production flag, no Mac run, no code change. Nothing was run.

## Update 2026-12-23 (amendment 1)

Eugene corrected the taxonomy, and two model reviews (ML and backend views,
`/mnt/project-files/analysis/detection-refactor/independent-reviews-2026-12-23.md`, cited as **[R]**; model
output, not a human review) found errors in the first draft. This pass changes the ADR in place.

**The correction.** `OutOfBoundsDetector` and `PhysicsValidator` are two different things. The first draft put
both in one row (`out_of_range`). Now:

- `out_of_range` (type 2): a hard limit on **one value**. One table, one detector, a site may override a limit.
- `physics_inconsistency` (new type 10): a check of **behaviour** against a physical identity or a simple model
  of how the sensors relate. Its relations are the register of §3.5. This is what a "physics validator" should be.
- Today's `PhysicsValidator` is neither: two of its five rules are limits with other numbers, three are trend or
  clock heuristics that contradict physics or the site (§3.5.4). All five are removed; §8.4 lists what changes.

**One fact of the goal was not confirmed.** The goal says `PhysicsValidator` runs only in the API pipeline, not
on upload and not on live. Read in the code: it has one call (`comprehensive_pipeline.py:2132`), but that method
is reached from the **live tick on every reading** (`src/live/enrichment.py:140` → `run_rules` →
`_rules_only_result`, `comprehensive_pipeline.py:1785`) and from the live explain run (`enrichment.py:221`). So
it runs on **API and live**, not on upload. ADR-014 §1 row 16 says the same. Removing its rules therefore changes
live alerts (§8.4).

**Errors of the first draft, fixed here** (source: [R], each checked against the code where a line is given):

| # | Was | Now | Where |
|---|---|---|---|
| 1 | §8.3 said many modules have no product caller | They have callers; the list is split by who imports them | §8.3 |
| 2 | `stuck_fault_detector.py:49` called "upload only" | `:49` is `StuckFaultDetector`, the sample-indexed rule of the API pipeline and the ensemble (`ensemble_detector.py:346`); upload uses `WallclockStuckDetector` (`:916`, `stream_stages.py:295`) | §3.1 row 6, §8.1 |
| 3 | "setpoint rules on for live" | The switch is on, but live passes no climate context, so `under_heating`, `over_heating` and `thermal_divergence` cannot fire live; the humidity risk rules need only T and RH and do fire | §8.2, §9 item 10 |
| 4 | `pair_air_canopy` "shadow at tenant_1" | Its kind switch is **on** (`config.py:3046-3050`, gate PR-G3). [R] reports it alerting in production | §3.5, §4, §9 item 17 |
| 5 | `noise` "alert-eligible" on evidence | Clean p90 5.8 is above the budget of 3; it alerts by Eugene's recorded exception, not by evidence | §3.1 row 5 |
| 6 | No type for a value held at a physical limit | New type 11 `pinned_at_limit` | §3.1, §6 R7 |
| 7 | R7: an excuse with no time limit | Every excuse has a duration cap | §6 R7 |
| 8 | `level_shift` listed as if a detector existed | No detector exists; the noise rule sees only the edge of a step | §3.1 row 4 |
| 9 | R4: one detector with three labels | Withdrawn; `spike_mad` and `noise` stay, one relabel step is added | §6 R4 |
| 10 | §5.2 confidence table; §9 item 11 (one runner for all types) | Both cut from the architecture; §9 item 15 goes with §5.2 | §5, §9 |

## Коротко (українською)

**Оновлення 23.12.2026.** Виправлено таксономію за зауваженням Євгена і помилки, які знайшли два рев'ю.

1. **Один тип аномалії — один власник.** Сьогодні один і той самий випадок ловлять 2–4 детектори. Таблиця §3.1
   призначає кожному типу рівно один підхід. LLM лише пояснює і сортує, не виявляє.
2. **«Вихід за межі» і «фізика» — тепер два різні типи.**
   - `out_of_range`: жорстка межа для **одного значення** (вологість 0–100 %, температура в межах датчика). Одна
     таблиця меж, один детектор, сайт може змінити межу.
   - `physics_inconsistency` (новий): перевірка **поведінки** за фізичною тотожністю або простою моделлю (§3.5).
3. **Сьогоднішній `PhysicsValidator` не є фізичною моделлю — усі п'ять правил прибрати.** Правила 3 і 4 — це межі
   з іншими числами (CO2 200–2000, температура 5–45 °C проти −40…80 у таблиці меж). Правило 1 називає поломкою
   одночасне зростання температури і вологості. Правило 2 вважає ніч за годинами UTC (22–04) і поріг у люксах для
   каналу у Вт/м²: досвітлювання або інший часовий пояс стає «поломкою». Правило 5 **перевернуте**: воно гасить
   аномалію, коли температура і вологість повільно йдуть в один бік, хоча у звичайний день вони йдуть у різні.
   Воно нічого не виявляє, тільки ховає. Валідатор працює **і в live** (на кожному зчитуванні), не лише в API.
4. **Фізична модель — кілька простих зв'язків (§3.5).** Чесно обіцяти: дефіцит вологості, порахований з
   температури і вологості, проти виміряного (тотожність); точка роси не вища за температуру повітря (тотожність);
   температура рослини йде за повітрям (r 0,77; смуга з чистих тижнів); сонце гріє повітря і рослину (слабка
   ознака, r 0,44 / 0,41 — лише контекст); відкрита фрамуга знижує вологість, коли надворі сухіше (r −0,34,
   лише тінь). **Не обіцяти:** труба → повітря, зовнішня температура → повітря, уставка → труба, вітер, екрани,
   зсув вологості з одним датчиком: на наших даних відхилено або сплутано з керуванням.
5. **Дефіцит вологості сьогодні перевіряють у чотирьох місцях — залишити одне** (`pair_psychrometric`), три
   прибрати (§3.5.3). На tenant_1 дефіцит порахований з того самого датчика, тому перевірка там неактивна.
6. **Немає ознаки, яку можна перевірити на графіку або фізикою, — немає алерту.** НЕ виявляємо: «втрачений
   зв'язок», зсув вологості без другого датчика, поломку обладнання без сигналу «запит», типові межі культури,
   загальний «статистичний» алерт.
7. **`pair_air_canopy` перевіряє різницю «рослина − повітря» проти звичної смуги для години**, а не чи ряди
   рухаються разом (§4). Його перемикач алерту **увімкнено** в коді; рішення за Євгеном — вимкнути до тіні (§9
   п. 17).
8. **Новий тип `pinned_at_limit`:** значення стоїть на фізичній межі (0 або 100 %) надто довго. Сьогодні місяць
   зі 100 % вологості невидимий, бо «спокій на межі» не має обмеження часу. Кожне виправдання отримує межу
   тривалості (R7).
9. **LSTM-VAE: лише тінь; не власник жодного типу; не видаляти остаточно** (§3.4).
10. **Ланцюг (§5)** — порядок етапів, спільний для upload і live. Таблицю «впевненості» і перенесення всього на
    один запускач прибрано з архітектури.
11. **Зміни поведінки — окремий список §8.4**, щоб не плутати їх зі спрощенням коду.
12. **Рішення за Євгеном — §9** (пункти 11 і 15 зняті; додано 17–23). Найважливіші нові: 17 (перевести
    `pair_air_canopy` у тінь), 18 (прибрати п'ять правил `PhysicsValidator`), 19 (один власник перевірки
    дефіциту вологості).
13. **Рішення 23.12.2026, 16:44 (картка, відповідь «Замінити»): пункт 18 вирішено.** П'ять правил
    `PhysicsValidator` замінюємо простими фізичними зв'язками §3.5: старі правила прибрати. Це змінює алерти на
    live-даних. Робити **лише після** того, як контрольний набір (ADR-102, `tests/research/control_set/`) існує
    і дав базову лінію. Відповідь стосується тільки цієї заміни, не інших видалень. Запис: §9.1; план і задачі:
    §11. Нового детектора заміна не додає: PH-1 і PH-3 уже є в коді (`pair_psychrometric`, `pair_air_canopy`),
    решта зв'язків §3.5.1 лишаються неактивними або контекстом. Після заміни повітря 45–80 °C чи −40…5 °C на
    live вже не буде алертом (§8.4 C1), доки немає межі сайту (п. 23, не вирішено).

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

**Read for amendment 1** (Read, Grep and Glob only; nothing run):

- In full: `src/models/out_of_bounds_detector.py`, `physics_validator.py`, `psychrometric_validator.py`,
  `site_detection/pair_checks.py`, `site_detection/registry.py`;
  `/mnt/project-files/relations/relation-sources-vs-measured.md` (cited as **[S]**; its own header says the
  sources were read as abstracts and excerpts only, and that no agronomist reviewed it); [R];
  `tests/research/results/relation_graph.md`, `product_pairs.md`.
- By line: `comprehensive_pipeline.py:205-230`, `:236-249`, `:392-396`, `:839-888`, `:1375-1424`, `:1515-1549`,
  `:1767-1837`, `:2114-2166`; `src/live/enrichment.py:140-256`; `upload_portions.py:235-317`;
  `config.py:350-368`, `:1378-1380`, `:1636-1646`, `:2840-2878`, `:3030-3055`, `:3180-3204`;
  `stuck_fault_detector.py:1-70`; `stuck_tolerant.py:25-49`, `:485-519`; `setpoint_scada_detector.py:84-116`,
  `:150-362`; `scoring/precedence.py:404-440`; `scoring/profiles.py:108-161`; `bootstrap.py:486-499`;
  `drift_watch.py:477-487`.
- Grep over `src/` for every importer of the modules of §8.3 and for every call of `PhysicsValidator`,
  `validate_row`, `calculate_humidity_deficit` and `OOB_LIMITS`.
- Not read: `_rule_stage` in full, `stream_stages.py`, `window_stages.py`, `relation_graph_breaks.md` again, the
  production state of any site, `origin/main`.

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

- **P: physical rule.** No learning from data except a per-site margin. Three forms, never mixed in one detector:
  - **limit**: a fixed bound on one value, from physics or the sensor's documentation (type 2);
  - **relation**: a physical identity or a simple model between two or three readings (type 10, §3.5). An
    identity needs only a tolerance. A relation that holds only on average needs a band from the site's clean
    weeks; the relation is chosen by physics, its width by statistics;
  - **setpoint**: a reference the site itself sends (type 8).
- **S: statistical method.** A statistic of the site's own clean data with a level `k` calibrated on clean weeks
  only (the pattern of `residual_rule.calibrate_k`, `residual_rule.py:197-228`).
- **L: LLM reasoning.** Explains and triages an episode from its evidence. **Never detects, never opens, closes,
  mutes or relabels an episode** (§5 stage 6, §6 R6). L owns no type.

## 3. Part 1: the taxonomy

### 3.1 Types we detect

Status words: **alert-eligible** = evidence of §1 test 3 exists; **shadow** = runs and stores episodes, never an
alert; **inactive** = sensors missing. "Today" names the code that sees the type now; several names = a duplicate.

| # | Type id | Meaning in plain words | Checkable sign | Sensors; when missing | Owner | Evidence | Target status | Today (duplicates) |
|---|---|---|---|---|---|---|---|---|
| 1 | `gap` | Readings stopped arriving | Chart: no points for longer than a few sample intervals | Any channel. Never inactive | **P** | None on the harness ([A1]: live input never tested). Deterministic | alert-eligible as a data-quality episode; masks stages 3+ for its span | `DropoutDetector` (API only); upload drops NaN rows; live forward-fills (ADR-014 §1 row 3) |
| 2 | `out_of_range` | **One value** is outside the hard limit of its quantity | Documentation: RH outside 0–100 %, negative light or CO2, temperature outside the sensor's range | Any channel whose quantity has a limit in the one table. No limit for a quantity: inactive for it | **P** (limit). The **only** limit detector: one table keyed by quantity (today `OOB_LIMITS`, keyed by four column names, `config.py:1637-1646`); a site may override a limit | None on the harness. Deterministic | alert-eligible; masks stages 3+ for the sample | `OutOfBoundsDetector` (`out_of_bounds_detector.py:17`, called at `scoring/votes.py:404`); `PhysicsValidator` rules 3 and 4, the same idea with **other numbers** (CO2 200–2000 ppm on the window mean, temperature 5–45 °C: `physics_validator.py:58-63`, `:125-142`; against CO2 0–5000 and temperature −40…80 in `OOB_LIMITS`); OOB handled three ways by path (ADR-014 §1 row 2) |
| 3 | `spike` | One to three samples jump away and come back | Chart: isolated point(s) far from both neighbours | One channel. Core | **S** (rolling MAD) | 24/24, 0 clean coincidence (`baseline_rules.md`). Budget kept. Temperature only on upload | alert-eligible (temperature); humidity shadow until measured on upload | `spike_mad` **and** `noise` both fire: on 50 events noise 50, spike_mad 47 (`baseline_rules.md:23`) |
| 4 | `level_shift` | The level jumps and stays | Chart: a step; mean after differs from mean before, and holds | One channel. Core | **S**. **No detector of its own exists or is built.** A detection of the `noise` owner is relabelled `level_shift` when the mean after differs from the mean before and holds (§6 R4) | A +3 °C temperature step: 24/24, 0 clean, but **through the noise rule** ("noise 50, spike_mad 1", `baseline_rules.md:56`), which sees only the edge of the step inside its 20-row window ([R]). `pair_air_canopy` also 24/24 (`product_pairs.md:84`). Humidity: not measured | Temperature: alert-eligible as a label of type 5. Humidity: **shadow** ([R] names a 100 → 30 % step on 25 Dec as the case to measure; not checked here) | `noise` (mislabels it `accuracy_decline`), `change_point` (BOCPD; live and API only; 18 / 37.6 episodes per clean week on upload, ADR-014 §8 B7), `pair_air_canopy`, rolling z |
| 5 | `noise` | The reading jitters much more than usual around the same level | Chart: fast up-down for 20+ samples; variance ratio against the clean noise floor | One channel. Core | **S** (variance ratio) | 24/24, 0 clean; median delay 22.5 min. Clean p90 5.8 per week on the tenant year (ADR-014 §8 B7): **above the budget of 3** (§1 test 3) | **Alerts by exception, not by evidence**: Eugene accepted the 5.8 on 2026-11-30. The exception is for tenant_1; another site needs its own budget read | `noise`, `spike_mad` (23 of 50) |
| 6 | `stuck` | The reading stops moving although the quantity normally moves | Chart: flat line longer than the site's learned minimum, **and not a known rest state** (saturation, heating at rest, controlled level); every rest state is bounded in time (§6 R7) | One channel whose flat line is not normal (§3.2). Core for air temperature | **S** (`stuck_tolerant`: per-site tolerance and duration; rest explanations are part of this owner) | Temperature: 24/24, 2 clean; real file 9 true, 0 false. Humidity: 18/24; real file 8 true, 136 false, 11 unclear. Pipes: 14/24 and 11/24; real file 7 true / 4 false and 11 / 21 after heating rest (`product_stuck.md`, `real_data_check.md`, `heating_rest_check.md`, ADR-065 §1) | air and canopy temperature: alert-eligible. Humidity, pipes: **shadow**. Derived, actuator and setpoint channels: not scored (§3.2) | Four classes, three ideas: `WallclockStuckDetector` (upload: `stuck_fault_detector.py:916`, `stream_stages.py:295`); `StuckFaultDetector` (`stuck_fault_detector.py:49`: sample-indexed, the API pipeline and the ensemble pre-check, `ensemble_detector.py:346`; **not** upload); `sensor_flatline` (live and API, 20 samples); `stuck_tolerant` |
| 7 | `pair_divergence` | Two probes of the **same quantity** at one location differ by more than usual, and stay so | Chart of the **difference** against its clean band (ADR-099 D5) | Two channels of one quantity at one location. No second probe: inactive with the reason | **S** (shared persistent-residual rule). No physics is needed: the two should read the same | 0 episodes; inactive at tenant_1 (`product_pairs.md:15`). Never measured on a fault | shadow until a site has the sensors and its own go | `pair_redundant` (`pair_checks.py:591`), `BiasDualSensorDetector`, `BiasOffsetDetector` (dead). Amendment 1: canopy against air, and the humidity deficit, moved to type 10 |
| 8 | `setpoint_not_reached` | The climate stays on the wrong side of a setpoint the site itself sends | Chart: measured line against the setpoint line, gap above a margin for longer than a set time | The measured quantity **and its own setpoint channel**. No setpoint channel: inactive. tenant_1 has one (heating) | **P** (margin and duration; one-sided where the setpoint is a threshold) | No injected family. As built: 25 / 34.4 episodes per clean week on upload (ADR-014 §8 B7). `heating_setpoint_lifts_air` rejected as unstable, r 0.374 (`relation_graph.md:21`) | **shadow** | `under_heating`, `over_heating`: off for upload; the switch is on for live, but live passes no setpoint, so they **cannot fire there** (§8.2); in practice API only, when the caller sends `climate_context` |
| 9 | `drift` | A slow change over days or weeks | Chart of daily means of a **difference** (type 7 pair) or of a relation residual (type 10) trending away | A witness: a pair of type 7 or a relation of type 10. No witness: not detected (§3.3) | **S** (`drift_watch`, hourly means, weeks scale) | None on the harness ([A1]: CUSUM never tested). Not read in this pass | **shadow / review-first** (ADR-088), as today | `drift_watch`; two classes named `CUSUMDriftDetector` (`cusum_drift_detector.py:43`, `drift_detector.py:106`); `DriftDetector`; EMA (non-voting) |
| 10 | `physics_inconsistency` (new) | Readings that physics ties together stop agreeing: a check of **behaviour**, never of one value | Per relation (§3.5.1): the two lines, or their difference, against the identity or the band | Per relation, by role and quantity. A missing partner, or one computed from the other: that relation is inactive with the reason | **P** (relation). One implementation per relation of §3.5.1 and no other. An identity needs a tolerance only; a band relation is calibrated on clean weeks | Per relation, §3.5.1. PH-3 (canopy − air): canopy +2 °C 23/24, 1 clean; clean budget median 1, p90 2; real file 41 true / 19 false / 58 unclear, and with day window and season map 23 / 3 / 36, losing 20 of the 41 (`product_pairs.md`, `real_data_check.md`, `real_data_recheck_deficit_min_duration.md`). PH-1: 0 episodes, inactive at tenant_1 | PH-1, PH-2: alert-eligible by physics where the sensors exist (at no site today). PH-3: alert-eligible by kind; its switch is on today (§9 item 17). PH-4, PH-5: context only. PH-6: shadow | PH-3: `pair_air_canopy` **and** `thermal_divergence` (fixed 5 °C). PH-1: four places (§3.5.3). `PhysicsValidator` rules 1, 2 and 5 carry the name "physics" but are not relations (§3.5.4) |
| 11 | `pinned_at_limit` (new) | A value sits at a physical limit (0 or 100 %) for longer than this site ever does when healthy | Chart: a flat line exactly at the limit, for days. The episode says "at the limit for N days"; it does not say whether the air or the probe is the cause | A channel whose limit can be a rest level: relative humidity, humidity deficit (`config.py:3194`). Core for RH | **P** (limit plus a duration cap; the cap is the per-site margin: the longest rest at the limit in the site's clean weeks) | None. [R]: a month at 100 % RH is invisible today, because the limit rest clears every sample with no time limit (`stuck_tolerant.py:37-40`, `:501-508`) | **shadow**, a data-quality episode, until the cap is measured on clean weeks and an injected family exists | None: it is the gap the unlimited `stuck` excuse leaves |

Where the goal's list lands: spike 3; noise 5; dropout/gap 1; stuck/flat 6; level shift 4, drift 9;
out-of-physical-range 2; held at a physical limit 11; sensor bias against a redundant sensor 7; canopy against
air and the humidity deficit identity 10; lost relation → §3.3 and §4; setpoint not reached 8; equipment fault
through pipes and valves → 8 when a pipe setpoint exists, else §3.3; humidity offset → 7, or 10 (PH-1) when an
independent deficit sensor exists, else §3.3.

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
| **Lost relation** (two series stop moving together: canopy and air, light → temperature, vent → humidity) | Not enough signal. The relation graph has **0 powered links of 4** at its k; it read all 155 humidity episodes `not_testable` and found 0/24 in every injected family (`relation_graph_breaks.md`). The driver is still in 59–67 % of windows for `canopy_follows_air`; control loops hide or reverse the others (ADR-092 §1 item 2). Rules find `decouple_light_down` 0/24. A stopped response is `stuck` (6); a shifted one is `physics_inconsistency` PH-3 (10). The weak links stay as context (§3.5.1 PH-4, PH-5) | A site where the driver moves and no controller answers it; then the test of §3.4 |
| **Humidity offset with one humidity probe** | The sign is not checkable: nothing independent says what the humidity should be. At tenant_1 the humidity deficit is computed from the same probe. A model that predicts humidity from other channels cannot tell a sensor offset from a real climate change. Rules 1/24; `pair_air_canopy` 0/24 | A second RH probe → type 7; an independently measured deficit → type 10 (PH-1). Or the test of §3.4 passing, as a **review item**, not an alert |
| **Equipment fault through pipes or valves, without a demand signal** | No measured link: `heating_setpoint_drives_pipe` rejected (r 0.163, 0.128), `pipe_heats_air` rejected, `pipe_dries_air` rejected (`relation_graph.md`). Without "heat was asked for", a cold pipe is not a sign | A pipe setpoint or valve position channel → type 8 on the pipe |
| **Slow drift of a single channel** | Not separable from the season without a witness | A pair or a relation → type 9 |
| **"Temperature and humidity moved the wrong way together"** (`PhysicsValidator` rules 1 and 5) | Not a physical law in a greenhouse. At fixed water content warmer air has lower RH, but venting, misting and transpiration change the water content: measured `air_temperature_lowers_rh` r −0.204, rejected as weak (`relation_graph.md:35`; [S] line 8). Neither "both rise" nor "they oppose" is a sign of a fault or of health | An independent deficit or dew point sensor → PH-1 or PH-2, which test the same physics as an identity |
| **Breach of default crop bands** | 113 / 136.8 episodes per clean week (ADR-014 §8 B7); the limits are not the grower's (ADR-015) | The grower's own saved limits → type 8 |
| **"Unusual for this hour / for the last day"** (`diurnal`, rolling z `statistical`) | No type and no sign. Diurnal: 10 / 24 per clean week. Rolling z: 309 of the 413 clean-year alerts, 293 of them on humidity deficit, pipes and canopy temperature, never checked against a fault ([A1]; `baseline_rules.md:174`). Its one measured use (jittered humidity freeze, found after 1450 min) is covered by `stuck_tolerant` at 115 min | Nothing planned |
| **Joint implausibility** (Mahalanobis, ensemble, isolation forest), **LSTM score as an alert** | Non-voting today; no sign a person can check; no channel named | §3.4 for the LSTM |
| **Climate risk states** (`dehumidification_failure`, `humidity_saturation_risk`) | An agronomic judgement, not a data fault; no agronomist is available. Today they **do fire on live**: they need only T and RH (`setpoint_scada_detector.py:290-335`), §8.2 | A separate advisory product, outside this chain |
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

Amendment 1, from [R] (ML view; accepted, the rule above is unchanged):

- 24 events per family give an interval of about ±20 points, so the test as written can **retire** the LSTM but
  can hardly promote it. Either inject about 72 events per family, or read the result as a retire test only.
- Arm (3), the trivial baseline, is built on **dew point** (computed from T and RH) minus its per-hour clean
  median, not on RH: RH moves with every change of temperature, dew point does not.
- `LSTM_VAE_ENABLED` defaults to True, and switching it off also stops the live explain run: no `Incident`, so
  no root cause or reasoning on "Top anomalies" ([R], backend view). §9 item 6 names this loss.

### 3.5 The physical model layer (what "physics validator" means from now on)

Type 10 is a **register of a few simple relations**. A relation enters the register only with all five: the
equation or rule; the sensors by role and quantity; the sign a person can check on a chart; a published source;
our own measurement. Each relation has one implementation. Two kinds:

- **identity**: true by definition or by thermodynamics at every sample. No learning. Alert-eligible by physics
  as soon as the sensors exist; the only number is a tolerance for sensor accuracy.
- **band**: true on average, with a spread that depends on the site. Needs calibration on the site's clean weeks.
  **Shadow until measured** on injected faults and clean weeks (§1 test 3).

Sources are those of [S]. **No source was read in full**: [S] was built from abstracts and excerpts, and no
agronomist reviewed it. Our measurement is one greenhouse, one year (RG-8, `relation_graph.md`): `r` is the
correlation at the listed lag, "confirmed" means right sign, above the day-shift null and stable on test weeks.

#### 3.5.1 Honest to promise

| Id | Relation: equation or rule | Sensors (role, quantity); when missing | Sign on a chart | Published source | Our measurement | Kind → status | Implementation |
|---|---|---|---|---|---|---|---|
| PH-1 | **Humidity deficit identity.** `HD = 2167 · e_s(T) · (1 − RH/100) / (T + 273.15)` g/m³, `e_s(T) = 0.61078 · exp(17.27·T / (T + 237.3))` kPa (`psychrometric_validator.py:54`, `:82-87`). Rule: measured HD − computed HD stays within a tolerance | Indoor air temperature, relative humidity and an **independently measured** humidity deficit, one location, deficit in g/m³. No deficit channel: inactive "missing". Deficit computed from the same probes: inactive "derived" (`pair_checks.py:427-433`). Deficit in another unit (kPa): inactive until converted | The measured and the computed deficit lie on one line; their difference is flat near zero | WUR-GH, psychrometrics; strength S. Paper not read in full | As a relation: **confirmed** as an identity, RH → HD r −0.910, T → HD r 0.478 (`relation_graph.md:22`, `:36`). As a fault check: **not tested where it can work**. At tenant_1 the deficit is computed from the same probes, so the check is inactive and a +1 / +2 g/m³ deficit offset was found 0/24 (`product_pairs.md:13`, `:63-71`) | **Identity** → alert-eligible by physics at a site with an independent deficit sensor; tolerance from that site's clean residual. Inactive at tenant_1 | `pair_psychrometric` (§3.5.3) |
| PH-2 | **Dew point is never above air temperature.** `T_dew ≤ T_air` | A **measured** dew point channel and air temperature, one location. No dew point channel: inactive (tenant_1 has none; `src/` has no dew point quantity). A dew point computed from T and RH adds nothing: the check is then "RH ≤ 100 %", which type 2 owns | The dew point line never crosses above the air temperature line | WUR-GH, psychrometrics; strength S. Paper not read in full | **Not tested**: no channel in the file | **Identity** → alert-eligible by physics where the channel exists; tolerance = the two sensors' stated accuracy. Inactive at every site today | None. Not built until a site has the channel |
| PH-3 | **Canopy temperature tracks air temperature.** Rule: `T_canopy − T_air` stays inside its clean band for the hour (`pair_checks.py:583-588`) | Canopy temperature and air temperature, one location. No canopy sensor: inactive "missing" | The **difference** chart stays in its band (ADR-099 D5). Published guide: unstressed leaves within about 2 °C of air | LEAF, CAN; strength S. Papers not read in full; the 2 °C is the source's figure, **not ours** | **Confirmed**, r 0.769 at lag 0, stable on test weeks (`relation_graph.md:38`): the strongest link in the file. As a check: canopy +2 °C found 23/24 with 1 clean; clean budget median 1, p90 2 (`product_pairs.md:33`, `:44`). Real file 41 true / 19 false / 58 unclear by our rules (`real_data_check.md`). The width of the tenant_1 band in °C was not read here | **Band** → measured; alert-eligible by kind. Finds a shifted difference, not a lost co-movement (§4) | `pair_air_canopy` |
| PH-4 | **Radiation raises air temperature** (weak sign) | A light or radiation channel and air temperature. No light channel: inactive | On a bright day air temperature rises after the radiation rises | VAN, GL, WUR-GH; strength S. Not read in full | **Confirmed** as a sign, r 0.436 at lag 0 (`relation_graph.md:25`). r² 0.19: radiation explains about a fifth of the variation. As a break check 0/24 in every injected family, 0 of 4 links powered (`relation_graph_breaks.md`, first pass) | **Band, weak** → **context only**: shown as a fact beside another episode. Not a detector, not an alert | None as a detector |
| PH-5 | **Radiation raises canopy temperature** (weak sign) | A light or radiation channel and canopy temperature. Either missing: inactive | On a bright day canopy temperature rises with the radiation | VAN, WUR-LT, LEAF; strength S. Not read in full | **Confirmed** as a sign, r 0.410 at lag 0 (`relation_graph.md:23`). r² 0.17. Break check as PH-4 | **Band, weak** → **context only** | None as a detector |
| PH-6 | **Opening the vent lowers RH when the outside air is drier** | Vent position, indoor RH, and for the condition outdoor temperature **and** outdoor humidity. No vent channel: inactive. No outdoor humidity: the condition cannot be checked (tenant_1: [S] line 12) | RH falls within about 10 minutes of the vent opening | HUM1, HUM2, HUM3; strength P ("holds when outside is drier"). Fact sheets and one dissertation, not read in full | **Confirmed** without the condition, r −0.337 at lag 10 min, stable on test weeks (`relation_graph.md:26`). The reverse link is as strong (humidity → vent r −0.325 at lag 0, `:80`): the controller opens the vent **because** of humidity, so cause and control are not separated | **Band, control-confounded** → **shadow**; no alert until a site with outdoor humidity gives a measurement | None |

Not a relation, listed so nobody builds it twice: **RH within 0–100 %** is a limit on one value. Type 2 owns it.

What can be promised to a customer today, in one sentence: *we check the difference between canopy and air
temperature against this site's own band; where a site has an independent humidity deficit or dew point sensor
we check it against the physics; everything else in this table is a fact shown as context.*

#### 3.5.2 Not honest to promise

Rejected or control-confounded on our data. **A rejected link is not a wrong law**: the climate controller hides
it ([S] summary). It is still not honest to sell a check built on it.

| Relation | Published | Our measurement | Why not |
|---|---|---|---|
| Pipe temperature → air temperature | VAN, GL; S | **Rejected** on both pipes: r −0.047 wrong sign, r 0.113 below null (`relation_graph.md:29`, `:31`) | The pipe is a control output: it is hot when the house is cold |
| Pipe temperature → RH | HUM1, HUM2; P | **Rejected**, r −0.130 and −0.193, weak (`:28`, `:30`) | Same |
| Outdoor temperature → air temperature | VAN, GL; S | **Rejected**, r 0.171, below null (`:34`) | Heating and venting hide it |
| Heating setpoint → pipe temperature | VAN (control); P | **Rejected**, r 0.163 and 0.128 (`:19-20`) | A control rule of the site's controller, not physics |
| Heating setpoint → air temperature | VAN (control); P | **Rejected**, r 0.374, unstable (`:21`) | Same. `setpoint_not_reached` (type 8) compares the two lines directly and does not need this link |
| Wind → air temperature | WIND1 … WIND3; P | **Rejected**, r −0.107, below null, wrong sign on test (`:39`) | The sources also say the effect is weak |
| Vent → air temperature | WIND1, WIND2, VAN; S | **Rejected, wrong sign**, r +0.404 (`:27`) | Vents open when it is hot: control wins |
| Screen → air temperature at night; screen → canopy temperature by day | SCR1, SCR2, SHADE; S and P | **Rejected**: r 0.185 below null; r 0.097 wrong sign (`:33`, `:32`) | One screen channel, small night subset; the sources disagree on the sign by screen type |
| Air temperature → RH (opposite directions) | WUR-GH; S | **Rejected**, r −0.204, weak (`:35`) | True only at fixed water content. This is the "physics" behind `PhysicsValidator` rules 1 and 5 |
| Humidity offset with one humidity probe | none | Rules 1/24; pair checks 0/24 in all five variants (`product_pairs.md:101`, `:111-130`) | Nothing independent says what the humidity should be (§3.3) |
| Outdoor RH → indoor RH; vent → CO2; radiation → CO2; screen → indoor light; outdoor light → indoor light | VAN, WUR-GH, SHADE | **Not tested**: the file has no such channel ([S] lines 12, 19, 23–25) | No data. Not promised, not rejected |

#### 3.5.3 The humidity deficit is checked in four places today: keep one

| # | Place | What it does | Decision | Reason |
|---|---|---|---|---|
| 1 | `pair_psychrometric` (`pair_checks.py:408-433`, registered at `registry.py:18`) | Residual measured − computed deficit, per location, bound by quantity; declares itself unusable when the deficit is derived; inactive with a reason when a sensor is missing | **Keep. The one implementation of PH-1.** It moves from type 7 to type 10; nothing else changes | The only one that asks whether the deficit is an independent measurement, is bound by inventory and not by column name, and runs on stored rows for upload and live alike |
| 2 | `validate_row` (`psychrometric_validator.py:90-119`) with the fixed `PSYCHROMETRIC_HD_TOLERANCE` 0.5 g/m³ (`config.py:1379`), called in the API pipeline when the caller sends `measured_hd` (`comprehensive_pipeline.py:2134-2164`) | A failure is a confirmed fault `humidity_fault`; a pass marks the window `psychrometric_consistent`, which then **suppresses** a humidity-implicated model anomaly (`:1537-1549`) | **Remove** the check and both of its effects | One fixed tolerance for every site; no derived test, so at a site like tenant_1 a "pass" proves nothing and still suppresses. Live never sends `measured_hd` (`enrichment.py:140-148`, `:221-228`), so the paths already differ |
| 3 | Upload statistical-pair suppression (`upload_portions.py:246-317`) | When rolling-z alerts on temperature and RH share a timestamp and `validate_row` passes, **both are dropped**; when it fails a `psychrometric_inconsistency` row is added | **Remove** | Same fixed tolerance and no derived test: with a derived deficit it drops every paired temperature-and-RH alert, whatever the cause. It hangs on rolling z, which §9 item 1 stops |
| 4 | `PhysicsValidator` rule 1 `psychrometric_impossibility` (`physics_validator.py:101-112`) | Not a deficit check at all: a trend heuristic on T and RH | **Remove** (§3.5.4) | No physical law says it (§3.5.2, air temperature → RH) |

The equation stays in one place: `calculate_saturation_vapor_pressure` and `calculate_humidity_deficit`
(`psychrometric_validator.py:37-87`). Its other callers compute a value and check nothing, and are not touched
by this decision (`pair_checks.py:118`, `setpoint_scada_detector.py:296`, `scoring/window_stages.py:843`,
`live/derived.py`, `band_breach_detector.py`, `bootstrap.py:494`). Found by reading and left for the prune pass:
`drift_watch.py:479-487` holds a **second copy** of the equation.

#### 3.5.4 Today's `PhysicsValidator`, rule by rule

Verified in `physics_validator.py` (all 183 lines). Shared defects: constants are module literals (`:21-24`,
`:46-63`), not site values; the columns are fixed as `[temperature, humidity, co2, light]` (`:70`, `:96`); there
is no inventory, no site model and no "inactive" state; the first matching rule wins. A confirmed result is an
anomaly by itself (`comprehensive_pipeline.py:1792-1801`). Where it runs: API and live, not upload (see the
update note).

| Rule | What the code does | Finding | Decision |
|---|---|---|---|
| 1 `psychrometric_impossibility` (`:101-112`) | Confirms a fault when the mean per-step change of T is above 0.5 °C **and** of RH above 1.0 % (`:46`, `:49`). The mean of the steps equals (last − first) / (n − 1): only the two end rows count. For the 20-row window (`config.py:206`) it needs +9.5 °C and +19 RH points across the window | Not an impossibility. Temperature and RH rise together when water is added (misting, transpiration after sunrise) or humid air comes in. The name claims a law that §3.5.2 shows we could not even confirm as a tendency. Labelled `spike_fault` (`comprehensive_pipeline.py:212`) | **Remove.** No replacement by a trend rule. The correct form of this physics is PH-1 / PH-2 |
| 2 `nocturnal_light` (`:114-123`) | Confirms a fault when the window's maximum light is above 50 and the hour is in {22 … 04} (`:52`, `:55`). `utc_offset_hours` defaults to 0 (`:77`) and the only caller passes none (`comprehensive_pipeline.py:2132`): the hours are always **UTC** | Three errors. (a) Lamps: assimilation lighting at night is normal and is called a fault. (b) Clock: any site whose night is not 22–04 UTC, and any summer dawn before 05:00 UTC, is called a fault. (c) Unit: the constant is documented as **lux** (`:51`), the light channel is **W/m²** (`config.py:354-357`; denormalised with `LIGHT_RANGE`, `comprehensive_pipeline.py:246-249`). By `LIGHT_LUX_TO_W_PER_M2 = 1/120` (`config.py:364`) 50 lux is 0.42 W/m²; the rule in fact tests 50 W/m², about 6000 lux. It has already produced false votes: 222 → 0 once the clock was the row's own (ADR-014 §8 B1) | **Remove.** A correct relation exists only for an **outdoor** radiation sensor: "dark while the sun is below the horizon", which needs the site's coordinates. `src/` holds no site coordinates. It is a candidate PH-7, **not built and not tested**; for an indoor light sensor there is no such relation |
| 3 `co2_out_of_range` (`:125-132`) | Window mean of CO2 outside 200–2000 ppm → fault, labelled `calibration_drift` | A plain limit with other numbers than `OOB_LIMITS` (0–5000) and a misleading label | **Remove** as a duplicate of type 2. A site that wants a tighter CO2 limit overrides the one table |
| 4 `temperature_out_of_range` (`:134-142`) | Any row below 5 °C or above 45 °C → fault, labelled `spike_fault` | A plain limit against −40…80 in `OOB_LIMITS`. The two detectors disagree on every reading between −40 and 5 °C and between 45 and 80 °C. 5–45 °C is a guess about a heated crop, not a sensor limit | **Remove** as a duplicate of type 2. "Too cold for this crop" is type 8 or the grower's own band, never a sensor fault |
| 5 `normal_diurnal_variation` (`:144-178`) | **Suppresses** when T and RH change in the **same** direction, both means non-zero, both below the rule 1 thresholds, T within 10–40 °C and RH within 20–98 % | **Inverted against its own name.** In a normal day air temperature up means RH down. The rule never fires on that; it fires on the slow form of what rule 1 calls impossible. So "same direction" is a fault when fast and normal when slow. "Slow" still allows 9.5 °C and 19 RH points per window, and a float mean is almost never exactly zero, so about every in-envelope window whose end points moved the same way qualifies (by reasoning; the rate was not measured) | **Remove. Nothing is lost in detection: the rule only suppresses.** What it hides today, §8.4 |

What rule 5 can hide (read in the code): with no rule vote it returns a quiet result before anything else
(`comprehensive_pipeline.py:1397-1413`, `:1788-1791`), and it blocks the promotion of a breach of the operator's
own saved band (`precedence.py:429-436`). A rule vote survives it (`:1398-1404`). So it hides (a) on the live
tick, a breach of the operator's saved band; (b) in the API and the live explain run, the model-path result of
the window with its attribution and root cause. The pattern it calls normal, RH creeping up while temperature
rises, is also what a drifting humidity probe looks like on a warming morning.

#### 3.5.5 Rules of the layer

- No relation is typed into code without a row in §3.5.1. A new row needs the five items and Eugene's go.
- The register stays short. A relation of §3.5.2 returns only with a new measurement at a site where the
  controller does not hide it.
- An identity never becomes a band to make it quieter, and a band never alerts "by physics".
- The file `physics_validator.py` has no rule left after §3.5.4. Whether the name is reused for the register is a
  naming choice for the prune pass, not an architecture decision.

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

**Decision (amended):** the check is relation PH-3 of type `physics_inconsistency` (§3.5.1): a **band on the
difference**, not a test of co-movement and not "lost relation". UI text, evidence and LLM prompts say
"difference outside its usual band for this hour". On the real file 58 of 118 episodes are unclear because the
band was learned before a crop changeover (`real_data_check.md`): the band, not the plant, may have moved. Its
evidence must therefore always carry the calibration span.

**Production state (amended).** The first draft said "shadow at tenant_1". That was not verified and is
withdrawn. The kind switch is **on**: `SITE_DETECTOR_ALERTING_ENABLED["pair_air_canopy"] = True`
(`config.py:3046-3050`, gate PR-G3, 2026-12-10), and a site alerts while it meets its own out-of-fold budget.
[R] reports it alerting in production now. `product_pairs.md:14` shows "shadow" only because it was measured
before the gate. With 19 false and 58 unclear against 41 true on the one real file, an alert is ahead of the
evidence: §9 item 17.

## 5. Part 2: one chain from data to alert

The same eight stages, in this order, for upload and live. "Same" means: one owner per type, the same parameters
and the same switch value on both paths (§6 R8).

**Amendment 1: two things are cut from the architecture** ([R], ML view; accepted). (a) The confidence grade
(former stage 6 and §5.2): there are no labels to check a grade against, so it would be a second opinion nobody
can verify. (b) The migration of every type to one runner on stored rows (former §9 item 11): the site-detector
kinds already run that way (ADR-030 §3.1); the window and stream rules keep their runners until they are pruned.
Moving them is refactoring with a product cost (alert delay) and no measured gain.

| # | Stage | What it does | Rule |
|---|---|---|---|
| 1 | **Ingest** | The vendor adapter parses, converts units, stamps each row with its own time and stores it in `raw_readings`. The inventory gives each channel a role, quantity and status | Detection reads stored rows only (ADR-030 §3.1). No wall clock (ADR-014 B1) |
| 2 | **Cleaning** | Finds `gap` and `out_of_range`; marks derived channels; drops duplicate timestamps. Output: the rows plus a **mask** | Later stages never score a masked sample or a derived channel. A cleaning episode is a data-quality episode and wins any overlap (§6 R3) |
| 3 | **Per-type detector** | One registered kind per type, with the protocol of ADR-030 §4: `plan` from the inventory (bound or inactive with a reason), `calibrate` on clean weeks only, `detect` on a frame | One type, one owner (§6 R1). Levels come from clean data only |
| 4 | **Episode** | Runs of detections of one type on one subject, merged at 60 minutes (`SITE_DETECTOR_EPISODE_GAP_MINUTES`), keyed by (site, type, subject, onset) | A second run over the same rows writes nothing new. Every episode has a `mode`: shadow or alert |
| 5 | **Evidence** | One format for every type (§5.1), aggregates only, stored with the episode | The only thing stages 6 and 7 and the UI read. No stage re-derives a number |
| 6 | **LLM explanation** | Explains the episode from the evidence pack and gives a triage word (`plausible_fault`, `likely_false_alarm`, `cannot_tell`) | Advice only. It changes no state (§6 R6). Off by default (ADR-085) |
| 7 | **Operator feedback** | The operator marks the episode true, false or unclear | The only source of real labels. It may mute a binding (ADR-081) and it feeds the next gate read. It does not retune a level by itself (§9 item 12) |
| 8 | **Alert gating** | Decides shadow or alert when the episode is written | All must hold: the type's kind switch is on with a recorded gate; the binding meets the site's own clean-week budget; no cleaning episode covers it; it is the winner of its overlap (§6 R3); not muted |

Stage 2 holds types 1, 2 and 11 (limits on one value). Stage 3 holds the rest; type 10 runs there after the
single-channel types, because a relation is read only on samples that passed cleaning.

Trigger: unchanged from today. Site-detector kinds (types 6, 7, 10) run after an upload has persisted and on the
900 s timer (ADR-030 §3.1); the window and stream rules run where they run now.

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

A type 10 episode also names its relation id (PH-1 … PH-6) and, for a band relation, the calibration span.

Lists hold at most 8 items and never a series (`config.py:3030`; ADR-090 D3 lifts it for one named list only).

### 5.2 Confidence: cut (amendment 1)

The grade table of the first draft is withdrawn (reason: §5 above). The facts it was built from stay where they
already are: a witness in `also_seen`, an excuse in `context`, the distance in `deviation`. The operator reads
them; nothing computes a grade from them.

## 6. Rules against duplicates and contradictions

- **R1. One type, one owner.** The table of §3.1 is the register. A new detector names the type it owns; if the
  type has an owner, the new one replaces it or is not built.
- **R2. No type, no alert.** A detector that cannot name a type of §3.1 and its sign writes no alert: LSTM score,
  rolling z, Mahalanobis, ensemble, diurnal.
- **R3. One subject, one period, one episode.** When two types detect overlapping periods on the same channel, one
  episode is written with the winner's type; the others go to `also_seen`. Fixed order, most specific first:
  `gap` > `out_of_range` > `pinned_at_limit` > `stuck` > `spike` > `level_shift` > `noise` >
  `setpoint_not_reached` > `pair_divergence` > `physics_inconsistency` > `drift`. A pair or relation episode is
  written by itself only when no single-channel type fired on any of its channels; otherwise it is listed in
  that episode's `also_seen` as its witness. Today only one such rule exists: `stuck_tolerant` yields to an
  overlapping `stuck_fault` row (`site_detection_alerts.py:23-24`).
- **R4 (amended: simplified). `spike_mad` and `noise` stay as they are; one relabel step is added.** The first
  draft merged spike, level shift and noise into one detector with three labels; that is withdrawn as
  over-engineered ([R]). Instead: a `noise` detection whose mean after differs from its mean before, and holds,
  is relabelled `level_shift`. When `spike_mad` and `noise` fire on the same samples, the order of R3 picks
  `spike`. This ends the mislabel of a step as `accuracy_decline` (`precedence.py:131-136`) and "noise 50,
  spike_mad 47" on the same 50 events, with no new detector.
- **R5. A derived channel is never a subject.** It may appear in `context`.
- **R6. The detector decides, the LLM explains.** If the explanation contradicts the detector, the episode stands
  and the triage word is shown beside it. Measured reason: with repeat facts on the card the AI review called 53 of
  68 false episodes false alarms, and also 3 of the 4 true ones; it called none of the true ones a plausible fault
  in any arm (`ai_review_run1_report.md`). With the knowledge base it answered `cannot_tell` 95 times of 95 ([A2]).
- **R7 (amended). An excuse lives inside the owner, and every excuse has a duration cap.** Heating rest, limit
  rest and rest levels are parts of `stuck`, not detectors that argue with it. The episode is not written, or is
  written with the excuse in `context`. No excuse clears a flat line for an unlimited time: beyond the cap the
  excuse stops applying. Today the limit rest has no cap (`"always": True`, `stuck_tolerant.py:37-40`,
  `:501-508`; `config.py:3194`), which is how a month at 100 % RH stays invisible ([R]). The cap is taken from
  the site's clean weeks (the longest rest of that kind seen there), never typed in; past it the episode is
  type 11 at a limit, type 6 elsewhere. The same holds for a suppression rule anywhere: one that only hides and
  has no bound is removed (`PhysicsValidator` rule 5, §3.5.4).
- **R8. One switch value for both paths.** A type is on for upload and live, or off for both. No per-path
  `LEGACY_*` value survives for a type's on/off.
- **R9. One vocabulary.** The type ids of §3.1 replace the fault-type labels of the two label tables (ADR-030
  §9.3). `unknown` is not a type.
- **R10. Promotion needs a dated measurement.** Shadow to alert: the type's injected-fault report and clean budget,
  then the site's own budget, then Eugene's recorded go (ADR-030 §9).
- **R11 (new). A limit and a relation are never one detector.** A check of one value against a bound is type 2
  and reads the one limit table. A check of two or more readings against each other is type 10 and has a row in
  §3.5.1. A module that does both is split or removed.

### 6.1 Left out on purpose

No voting or weighting between detectors; no ensemble; no confidence grade, learned or tabled; no migration of
the window and stream rules to one runner; no trend heuristics under the name "physics"; no relation outside
§3.5.1; no relation graph in the product; no
second explainer; no new episode table (the `mode` column of `site_detector_episodes` already separates shadow from
alert); no per-tenant model; no automatic threshold retuning from feedback; no knowledge-base retrieval in the
chain until a 2 × 2 test of [A2] shows it helps.

## 7. Paused and unmerged work

| Work | Decision | Reason and what changes |
|---|---|---|
| **PR 362: evidence card and difference chart** (ADR-099) | **Keep.** | It is stage 5 of the chain, and the difference chart is the checkable sign of types 7 and 10. Its endpoint already reads evidence by shape, not by detector id. Follow-ups, not blockers: the card names the check in the words of §4 ("difference outside its usual band") and shows the calibration span; the `pair` / `facts` shape becomes the contract of §5.1 |
| **Humidity rest levels** (`agent/HI-*`, ADR-065, ADR-090) | **Keep, with a changed meaning.** | It is an excuse inside the `stuck` owner (R7), the right place and form; like every excuse it needs a duration cap (R7 as amended), which the branch does not have by this ADR's reading of ADR-090. But it does not make humidity `stuck` alert-eligible: after clearing 77 of 136, 59 false episodes remain against 8 true, by rules that are partly circular. The merge rule of ADR-090 §6 and §9 stands; the merge changes shadow episodes only. Its fault check needs a Mac run, so it waits |
| **Relation discovery** (ADR-092, `SRD-*`) | **Drop from the architecture; park the branch.** | Lost relation is not a detected type (§3.3). ADR-064 showed the obstacle is power, not the number of known links: 6 links confirmed, 0 powered. More links do not move that. The run needs the Mac. Nothing in `src/` depends on it. Revive only if §9 item 9 is answered "yes, as research" |
| **Relation residual, humidity only, shadow** (ADR-033, gate PR-G1; PR-G4 open) | **Hold; decide by the test of §3.4.** | It is the only budget-keeping detector of a humidity offset (+10 %RH 72 h: 23/24, 3 clean; −10 %RH 12 h: 0/24). It competes with the LSTM for a type §3.3 does not alert on. `relation_residual` is not in the registry today (`registry.py:16-21`) |
| **Knowledge base, AI review** (ADR-072, ADR-085, ADR-096) | **Keep the flag off.** | Stage 7 is advice. No further paid run is planned here |

## 8. Compare the code against this (prune list)

Found by reading; each line is a place where today's code differs from §3 to §6. Nothing is changed by this ADR.

### 8.1 Duplicates: several detectors for one type

| Type | Detectors today | Where |
|---|---|---|
| `out_of_range` | two, with different limits | `OutOfBoundsDetector` on `OOB_LIMITS` (`out_of_bounds_detector.py:17`, `config.py:1637-1646`); `PhysicsValidator` rules 3 and 4 (`physics_validator.py:125-142`): CO2 200–2000 against 0–5000, temperature 5–45 against −40…80. One says fault where the other says fine |
| `stuck` | four classes | `WallclockStuckDetector` (`stuck_fault_detector.py:916`: upload, `stream_stages.py:295`, `config.py:2685-2689`); `StuckFaultDetector` (`stuck_fault_detector.py:49`: sample-indexed, API pipeline and the ensemble pre-check, `ensemble_detector.py:346`; the first draft wrongly called it upload); `sensor_flatline` (`precedence.py:165-171`); `stuck_tolerant` (`registry.py:17`) |
| `physics_inconsistency` PH-3 | two, with different limits | `pair_air_canopy` (`pair_checks.py:451`); `thermal_divergence`, fixed 5 °C (`setpoint_scada_detector.py:337-359`, `config.py:1227`). One can alert while the other is silent. `thermal_divergence` needs `t_plant` in the climate context, which live does not send (§8.2): API only |
| `physics_inconsistency` PH-1 | four places, three of them without a derived test | §3.5.3: `pair_psychrometric` (`pair_checks.py:408-433`); `validate_row` at a fixed 0.5 g/m³ (`psychrometric_validator.py:90`, `config.py:1379`) in the API pipeline (`comprehensive_pipeline.py:2147`); upload stat-pair suppression (`upload_portions.py:285`); `PhysicsValidator` rule 1, which only carries the name |
| "physics" that is not a relation | three rules | `PhysicsValidator` rules 1, 2 and 5 (`physics_validator.py:101-123`, `:144-178`), §3.5.4. Rule 1 and rule 5 judge the same pattern in opposite ways by its speed |
| `pair_divergence` | three | `pair_redundant` (`pair_checks.py:591`); `BiasDualSensorDetector` (`bias_dual_sensor_detector.py:19`); `BiasOffsetDetector` (`bias_detector.py:27`, dead: ADR-014 §1 row 10) |
| `level_shift`, `drift` | six, none of them a level-shift detector | `noise` rule (in practice, the step's edge only); `BOCPDDetector` (`bocpd_detector.py:35`); two `CUSUMDriftDetector` classes; `DriftDetector` (`drift_detector.py:29`); `drift_watch` |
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

**Amendment 1, what "on for live" really gives** (read in the code; [R], backend view, says the same):

- The setpoint switch covers four rule groups in one detector (`setpoint_scada_detector.py:217-220`). The live
  tick and the live explain run call the pipeline **without a climate context** (`enrichment.py:140-148`,
  `:221-228`). `under_heating` and `over_heating` need a setpoint from that context (`:234-255`) and
  `thermal_divergence` needs `t_plant` (`:340-341`): on live they **cannot fire**. So type 8 has no live
  detector today, whatever the switch says. (`_rule_stage` was not read in full; if it fills the context from
  another source this line is wrong, and the prune pass checks it first.)
- The humidity risk rules need only T and RH (`:290-335`): `humidity_saturation_risk` fires on live at every
  window at or above the critical RH, and `dehumidification_failure` with it. These are the climate risk states
  §3.3 says are not data faults.
- `PhysicsValidator` runs on the live tick and on the API, not on upload (update note). Upload has no temperature
  5–45 rule and no night-light rule (`tests/parity/test_scoring_parity.py:66-72` records both as known
  differences).

### 8.3 Code outside the chain (amended: it is not dead code)

The first draft said "no product caller found". **That was wrong** for most of the list ([R]). Importers found by
Grep over `src/` in this pass:

| Module | Imported by | So removing it |
|---|---|---|
| `ensemble_detector.py`, `pattern_detector.py`, `fault_classifier.py`, `root_cause_analyzer.py` (+ `root_cause_reasoning.py`), `recommendation_engine.py`, `multivariate_mahalanobis_detector.py` | `comprehensive_pipeline.py:60-131`: the API route and the live explain run | changes the API response and the "Top anomalies" explain fields. `FaultType` is also read by the incident schema and the episode services (`schemas/incidents.py:14`, `anomaly_episode_service.py:120`, `anomaly_episode_writer.py:50`) and `FaultClassifier` by `src/dashboard/services/diagnosis_enricher.py:13` (no standing owner) |
| `correlation_breakdown_detector.py` | `scoring/window_rules.py:22` | changes an API rule that runs when the caller sends `sensor_pairs` |
| `gas_anomaly_detector.py` | `api/routes/gas_anomalies.py:26`, `cold_run_detector.py:24` | removes a route; touches the upload detector's imports |
| `src/models/network/` | `api/routes/network_anomalies.py:38-43`, `api/services/network_detector_registry.py:18-22` | removes routes |
| `online_learner.py`, `catastrophic_forgetting.py` | `api/routes/learning.py:40`, `workers/training_consumer.py:27`, the feedback route (`feedback_integrated.py:39`), the pipeline (`comprehensive_pipeline.py:514`) | changes feedback-driven learning (§9 item 12) |
| `transfer_learner.py` | `training_pipeline.py:21`, `workers/retrain_consumer.py:34` | changes training; **not** a prune candidate of this ADR |
| `site_detection/relation_catalogue.py` | `api/services/llm/relations.py:35-37` | changes the LLM relation feature |
| `site_detection/relation_breaks.py`, `relation_validation.py` | each other only; constants in `config.py:3230-3251` | no importer outside the pair found in `src/` |
| `site_detection/response.py` | none found by the Grep of this pass | to confirm in the prune pass |

"Outside the chain" therefore means: **owns no type of §3.1**. It does not mean unused. [R] sorts the removal
into three groups, which this ADR adopts as the reading order for the prune pass: A, no product effect; A', API
only with no web caller, needs Eugene's yes; B, changes what the user sees. Nothing in group A' or B is removed
as "simplification".

### 8.4 Changes of behaviour (kept apart from simplification)

Simplification removes code and the operator sees nothing. **Every line below changes what someone sees.** None
is taken by this ADR; each is a decision of §9. "Loses" is what stops; "gains" is what starts.

| # | Change | Path | Loses | Gains | §9 |
|---|---|---|---|---|---|
| C1 | Remove `PhysicsValidator` rule 4 (temperature 5–45 °C) | live, API | A `spike_fault` anomaly for air below 5 °C or above 45 °C. Readings between −40 and 5 °C and between 45 and 80 °C stop being a fault unless the site overrides the limit table | One answer to "is this value possible" | 18 |
| C2 | Remove rule 3 (CO2 window mean 200–2000 ppm) | live, API | A `calibration_drift` anomaly for CO2 means of 0–200 and 2000–5000 ppm | Same | 18 |
| C3 | Remove rule 1 (`psychrometric_impossibility`) | live, API | A `spike_fault` anomaly when T rises more than 9.5 °C and RH more than 19 points across one 20-row window. Likely rare; not counted | No fault claimed on a pattern physics allows | 18 |
| C4 | Remove rule 2 (`nocturnal_light`) | live, API | A `spike_fault` anomaly for light above 50 W/m² at 22–04 UTC. A real fault of an outdoor radiation sensor at night is then seen only by type 2 (negative or above 2000 W/m²) | No false fault for lamps, for a site outside UTC, or at summer dawn | 18 |
| C5 | Remove rule 5 (`normal_diurnal_variation`) | live, API | Nothing detected is lost: it only suppresses | Windows it used to quiet are judged like any other: a breach of the operator's own saved band can be promoted in them (live tick), and the API and explain run return their model-path result instead of "suppressed". **More** results, not fewer; the count was not measured | 18 |
| C6 | Remove `validate_row` in the API pipeline | API | The `humidity_fault` anomaly on a deficit mismatch above 0.5 g/m³, and the suppression of humidity-implicated anomalies when the deficit agrees | PH-1 through `pair_psychrometric` only, inactive where the deficit is derived | 19 |
| C7 | Remove the upload stat-pair suppression | upload | The `psychrometric_inconsistency` row; the silencing of paired T-and-RH rolling-z alerts. If rolling z is still on (item 1 not taken), **more** rolling-z alerts appear | One owner of the deficit check | 19, 1 |
| C8 | `pair_air_canopy` to shadow | upload, live | Its alerts (on today) | Episodes still stored and shown as shadow | 17 |
| C9 | Cap the limit rest; add `pinned_at_limit` | upload, live | The silence over a long stay at 0 or 100 % | A shadow data-quality episode after the cap | 20 |
| C10 | Relabel a step from `accuracy_decline` to `level_shift`; humidity level shift shadow | all | The label `accuracy_decline` on a step | A label that matches the chart | 21 |
| C11 | Live: switch off the humidity risk rules together with change point, diurnal and band | live | `humidity_saturation_risk` and `dehumidification_failure` on live | Live and upload agree | 10 |
| C12 | The earlier items that change behaviour, unchanged: stop rolling z (1), stuck scope (2, 3, 4), fixed `thermal_divergence` (5), LSTM switch (6) | as listed | as listed in §9 | | 1–6 |

Simplification proper, with no line above: [R] group A (orphan modules, Mahalanobis, the dead bias detector, the
CUSUM and EMA parts that are computed and never act, the upload window stages that are off for batch). That list
is [R]'s and was not re-verified here.

## 9. Open decisions for Eugene

Each changes what the operator sees. The recommendation is the architect's; none is taken, except an item
marked **DECIDED** in its row and recorded in §9.1.

| # | Decision | Recommendation | What the product loses |
|---|---|---|---|
| 1 | Stop rolling-z `statistical` alerts | Yes | 309 of 413 clean-year upload alerts; the late catch of a jittered 24 h humidity freeze, which `stuck_tolerant` covers |
| 2 | `stuck`: do not score derived, actuator and setpoint channels; pipes to shadow | Yes | Pipe and humidity-deficit stuck alerts (by our rules 7 + 11 true against 4 + 21 false on pipes after heating rest) |
| 3 | Humidity `stuck` stays shadow, also after the rest-level build | Yes, until an operator has labelled episodes | Humidity stuck alerts (8 true of 155 by our rules) |
| 4 | Retire the exact `stuck_fault` rule and `sensor_flatline` in favour of `stuck_tolerant` | Yes, after `stuck_tolerant` is shown to find every exact freeze the old rule finds | Stuck on preview uploads; live stuck within 20 samples becomes stuck after the learned duration plus the timer |
| 5 | Remove fixed `thermal_divergence` (5 °C). (The `validate_row` half of this item moved to item 19) | Yes | A fixed limit that needs no calibration at a new site. On live it cannot fire today (§8.2), so the loss is on the API only |
| 6 | LSTM-VAE: accept "shadow only" (closes PR-G2); set `LSTM_VAE_ENABLED=false` in production and remove the score from operator views | Yes to both; the variable is yours to set | The live score line; "sequences processed" on the upload panel reads 0 (ADR-055 §3.3). **Also** ([R]): the live explain run stops, so "Top anomalies" loses root cause and reasoning. Decide with that in view |
| 7 | Run the test of §3.4 (CPU, on the Mac) | Yes, once; it decides the LSTM and the relation residual together | Nothing |
| 8 | Accept that a humidity offset is not detected at a site with one humidity probe | Yes | A fault class the rules never found (1/24) |
| 9 | Accept that a lost relation is not detected; rename `pair_air_canopy` in every text; park ADR-092 | Yes | The claim "we detect broken sensor relations" |
| 10 | Live: switch off change point, diurnal, band and the setpoint group, as on upload (§8.2). Amended: of the setpoint group only the **humidity risk rules** and the 20-sample flatline fire on live today; the setpoint rules proper cannot | Yes, or measure the live rates first if you prefer | Change point, diurnal and band alerts; `humidity_saturation_risk` and `dehumidification_failure`; `sensor_flatline` (item 4); default-band alerts at sites with no saved limits |
| 11 | ~~All types run on stored rows through one runner~~ | **Withdrawn (amendment 1)**: cut from the architecture, §5 | — |
| 12 | Feedback does not retune thresholds or weights by itself | Yes: freeze it until labelled episodes exist in number (ADR-055 §3.1 says the active learner does this today; not read here) | Automatic adaptation, unmeasured |
| 13 | `setpoint_not_reached`: build the measurement or leave it shadow with no work. Amended: [R] names weeks of air at 7–11 °C on the real file as this type, and asks to measure on that file now. Such readings pass every limit (type 2) and every relation, so type 8 is the only type that can see them, and on live it has no detector (§8.2) | Measure on the real file first (it needs the Mac, so not under this goal's limits); stay shadow until then | Nothing now |
| 14 | `spike` on humidity for upload: measure, or keep temperature only | Keep temperature only | Nothing now |
| 15 | ~~May a `low` confidence episode alert?~~ | **Withdrawn (amendment 1)**: there is no confidence grade, §5.2 | — |
| 16 | Who labels: operator feedback as the only real labels; a target count before any promotion of a shadow type | Yes; name the count | Nothing; it is the main risk [A2] names |
| 17 | `pair_air_canopy` (PH-3) alerts today (switch on, `config.py:3046-3050`). Force it to shadow now, with `SITE_DETECTOR_ALERTING_FORCE_OFF` on the api **and** the worker service, until an operator has labelled its episodes | Yes. The variable is yours to set; this ADR sets nothing | Its alerts (41 true / 19 false / 58 unclear by our rules on the one real file). Episodes stay visible as shadow |
| 18 | **DECIDED 2026-12-23: replace (§9.1, D1). Gated on the control-set baseline (§11.1).** Remove all five `PhysicsValidator` rules (§3.5.4). Limits live in the one table of type 2; relations live in §3.5.1 | Yes, as one decision: rules 3 and 4 are duplicates, 1 and 2 claim faults physics does not support, 5 only hides | §8.4 C1 … C5. If "air below 5 °C" matters to you as an alert, say so: it becomes a site limit or a setpoint check, not a physics rule |
| 19 | One owner of the humidity deficit check: keep `pair_psychrometric`, remove `validate_row` as a check and the upload stat-pair suppression (§3.5.3). **Still open as its own item**; planned as `T-PV-4b` and `T-PV-4c` because the goal of the third pass asks for it, and held for Eugene's word (§9.1 scope note) | Yes | §8.4 C6, C7. At tenant_1 the kept check is inactive (derived deficit), so after this **nothing** checks the deficit there. That is the honest state: today's checks compare a number with itself |
| 20 | New type `pinned_at_limit` and a duration cap on every excuse (R7) | Yes, shadow first; the cap is measured on clean weeks, not typed in | The silence over long stays at 0 or 100 % |
| 21 | `level_shift` is a relabel of a `noise` detection, not a detector (R4); humidity level shift is shadow | Yes | The label `accuracy_decline` on a step |
| 22 | `noise` alerts above the budget by your exception of 2026-11-30 (p90 5.8 against 3). Keep the exception, or put `noise` in shadow until it meets the budget | Keep for tenant_1, recorded as an exception; no other site inherits it | Nothing now |
| 23 | Limits of type 2: re-key the one table from four column names to quantities and allow a per-site override | Yes | Nothing; it is what lets items 18 C1 and C2 be answered per site |

### 9.1 Decisions taken

| # | Item of §9 | Decision | Who, when | Words | Scope | Gate |
|---|---|---|---|---|---|---|
| D1 | 18 | **Replace**: the five `PhysicsValidator` rules are replaced by the few simple physical relations of §3.5. The old rules are removed; the relations of §3.5.1 are what "physics" means from then on | Eugene, 2026-12-23 16:44 | Card option: «Замінити» | Only the `PhysicsValidator` replacement. It changes alerts on live data (§8.4 C1 … C5) and Eugene decided it knowing that. It is **not** a go for any other removal of §8 or §9 | Nothing is built before the control set (ADR-102, `tests/research/control_set/`, built in another thread) exists on `origin/main` and has given a baseline (§11.1) |

**Scope note on item 19 (the architect's reading, not Eugene's words).** The goal of this pass lists, as part of
the replacement, "PH-1 stays `pair_psychrometric`: remove the three other deficit checks (`validate_row` use,
upload stat-pair suppression)". One of the three is `PhysicsValidator` rule 1 and is inside D1. The other two
are item 19 (§8.4 C6 and C7): they are not rules of `PhysicsValidator`, C7 changes **upload** alerts, not live
ones, and the card answer as relayed names only the five rules. They are planned (`T-PV-4b`, `T-PV-4c`) because
§3.5.3 is part of §3.5 and the goal asks for them, but item 19 is **not** marked decided here. The orchestrator
asks Eugene one question before either task is dispatched: "Does «Замінити» also remove the fixed-tolerance
deficit check of the API pipeline and the upload pair suppression (item 19)?" and passes his words with
`--decision`. `T-PV-1` … `T-PV-4` do not depend on the answer.

## 10. Limits of this ADR

- One site, one vendor, one year; the figures are from 2026-12-09 to 2026-12-16 runs and predate some later fixes.
- "True" and "false" on the real file are rule verdicts, partly circular (ADR-065 §1 finding 4).
- Types 1, 2 and 9 have no harness measurement; their status rests on determinism (1, 2) or on ADRs not re-read (9).
- Type 10: PH-1 and PH-2 are "alert-eligible by physics" with **no site that can exercise them**; that status is
  a statement about the law, not a measurement of the detector. PH-4 … PH-6 rest on correlations of 0.34 to 0.44
  from one site.
- Every published source in §3.5 comes through [S], which read abstracts and excerpts only and was reviewed by no
  agronomist. No paper was opened in this pass.
- How often each `PhysicsValidator` rule fires in production was not measured; §8.4 says "likely rare" and "not
  measured" where that is so. The dawn and time-zone cases of rule 2 are reasoning, not counts.
- [R] is model output. Its claims were taken where a line of code confirmed them (update note, items 1–8); its
  group A / A' / B sizes and its statement about production alerting were not re-verified.
- Type 11 and the duration cap of R7 are designs without a measurement.
- §8 lists what was found by reading the named files; it is not a complete audit of `src/models/`.
- No number here is a target. A later task that cites one re-measures it on `origin/main` first.

## 11. Plan for decision D1: the `PhysicsValidator` replacement (third pass, 2026-12-23)

Plan only. Read for this pass (Read, Grep, Glob; the architect has no shell, nothing was run):
`physics_validator.py` (all), `comprehensive_pipeline.py:204-231`, `:1318-1557`, `:1764-1865`, `:2110-2229`,
`upload_portions.py:120-317`, `:636-649`, `scoring/precedence.py:378-440`, `live/enrichment.py:128-232`,
`psychrometric_validator.py:86-119`, `pair_checks.py:1-40`, `:400-489`, `scripts/agents/dispatch.sh:1-170`,
`scripts/agents/tasktool.py:28-167`, `tests/parity/test_scoring_parity.py:1-305`, `tests/parity/test_clock_b1.py:55-88`,
`tests/unit/test_scada_detectors.py:222-370`, `tests/api/test_comprehensive_pipeline_sprint_a.py:120-159`,
`:550-617`, `tests/fixtures/scoring_parity_snapshot.json:100-169`, and Grep over `src/` and `tests/` for every
name the tasks cite. **Not read:** `origin/main` (the checkout was not compared with it), ADR-102 and
`tests/research/control_set/` (neither is in this checkout), `tests/parity/_golden_corpus.py` beyond its names,
`_rule_stage`, `tests/api/test_psychrometric_suppression.py` beyond its test names.

### 11.1 The gate, and how it is enforced

- **Fact.** This checkout holds no `ADR-102*`, no `tests/research/control_set/` and no task whose text names
  the control set (Glob and Grep, 2026-12-23). So no control-set task id exists to depend on.
- **Fact.** `dispatch.sh` starts a worker whatever the task's `status` is. It refuses on two things only: the
  retry count, and a `depends_on` entry that has not passed or whose branch is not merged into the base
  (`dispatch.sh:124-148`). The schema has no "blocked" status (`tasktool.py:49-51`). A status that
  `dispatch.sh` will not start therefore does not exist.
- **Decision.** One gate task, `PV-G0` (the `HI-G1` / `KB-G1` pattern, assignee architect): it records in §11.5
  that the control set and its baseline are on `origin/main`, with the path, the command and the commit, and
  writes `blocked` when they are not. Every `T-PV-*` task depends on it, directly or through its chain, and
  says "blocked until the ADR-102 control set baseline is merged" in its notes.
- **Trade-off.** One more task and one more small PR (the record). Against it: a note in a description stops
  nobody, and a `depends_on` on a gate is the only block the script enforces. Rejected: `status: failed` or
  `escalated` as a parking state (they mean something else to `report.sh` and to the orchestrator's rule 6, and
  `dispatch.sh` does not refuse them either).
- **If a control-set task id is on `origin/main`** (the orchestrator checks with
  `git show origin/main:.agents/tasks.json`): a short architect pass adds that id to `PV-G0.depends_on`.
  Nothing else changes.
- **If the baseline can be reproduced only on Eugene's Mac:** `PV-G0` records that and writes `blocked`; the
  control-set lines of the acceptance criteria below then need a new architect pass.

### 11.2 What "replace" builds, honestly

D1 adds **no new detector**. Of the relations of §3.5.1: PH-1 is `pair_psychrometric` and PH-3 is
`pair_air_canopy`, both in the code; PH-2 has no channel at any site and is not built; PH-4 and PH-5 are
context, and no mechanism that shows a relation as context is decided or planned here; PH-6 is shadow with no
implementation. So the replacement is: remove the five rules, name the two existing checks as PH-1 and PH-3 in
their own text, and nothing else. The alerting switches of the two kinds (`config.py:3046-3050`) are not
touched: `pair_psychrometric` stays off, `pair_air_canopy` stays on (item 17, open).

Consequences Eugene should hear with the plan, each already in §8.4:

- After `T-PV-2`, a window of air temperature between 45 and 80 °C, or between −40 and 5 °C, is **no alert on
  live or on the API**. The golden case `heat_excursion` (about 55 °C for a whole window) is an anomaly today
  only through rule 4 (`scoring_parity_snapshot.json:109-163`: no detector voted). Item 23 (a site limit) is
  not decided and not built, so nothing takes the rule's place.
- After `T-PV-3`, light at night is no alert on live or on the API (`night_light` golden case).
- After `T-PV-2`, windows that rule 5 quieted are judged like any other (C5): more results, not fewer.

### 11.3 The tasks

One owner per task (CLAUDE.md table). The goal's suggested split is kept, with three changes that the
ownership table and the code force:

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `PV-G0` | architect | Gate record (§11.1, §11.5) | none |
| `T-PV-1` | qa-engineer | Before-snapshot of today's `PhysicsValidator` on named fixture windows, three layers: the validator, the live tick (`run_rules`), the API run | none (tests only) |
| `T-PV-1b` | qa-engineer | Control-set cases: night lamp light, T and RH rising together (misting), normal diurnal cycle; their baseline on today's code | none (tests only) |
| `T-PV-2` | ml-engineer | Remove rules 3, 4 and 5 from `physics_validator.py` | **C1, C2, C5** (live, API) |
| `T-PV-3` | backend-engineer | The pipeline stops calling `PhysicsValidator`: rules 1 and 2 stop acting; the confirm and suppress paths fed by it and the four fault-map entries go | **C3, C4** (live, API) |
| `T-PV-3b` | ml-engineer | Delete `src/models/physics_validator.py` (no importer left) | none: snapshots byte-identical |
| `T-PV-4` | ml-engineer | Text only: `pair_checks.py` names its two checks PH-1 and PH-3 of §3.5.1 | none |
| `T-PV-4b` | backend-engineer | Remove the `validate_row` overlay of the API pipeline and its suppression | **C6** (API). Held: §9.1 scope note |
| `T-PV-4c` | backend-engineer | Remove the upload stat-pair suppression | **C7** (upload). Held: §9.1 scope note |

1. **`T-PV-1` is two tasks.** The snapshot can be specified to the file today. The control-set cases cannot:
   the set's format is in a thread this pass could not read. Two tasks keep the unknown out of the known one.
2. **`T-PV-3` (ml + backend in the goal) is two tasks, backend first.** A task never spans two owners. Order
   chosen: the backend removes the call (this is where rules 1 and 2 stop acting), then the ml-engineer deletes
   a module nobody imports, which must leave every snapshot byte-identical. The other order (ml empties the
   rules, backend removes dead code) leaves an empty class alive for one PR and needs a fifth ml task.
3. **`T-PV-4` (ml in the goal) is three tasks, two of them the backend's.** The two deficit checks to remove
   are in `src/api/` (`comprehensive_pipeline.py:2134-2164`, `:1533-1551`; `upload_portions.py:246-317`,
   `:647-649`), which the table gives to the backend-engineer. The ml part is text in `pair_checks.py`.

**Before and after, in every task that changes behaviour.** `T-PV-1` commits
`tests/fixtures/physics_validator_snapshot.json`. `T-PV-2` and `T-PV-3` regenerate it and
`tests/fixtures/scoring_parity_snapshot.json`; the diff of the two files **is** the before/after comparison,
and each task's acceptance names the cases that may change and says every other case is byte-identical.
`T-PV-4b` and `T-PV-4c` each land a named test that fails on the base and passes at the head.

**Order and deployment.** Every task is based on `origin/main` and starts after its dependency is merged
(`dispatch.sh` checks). A merge to `main` deploys (Railway), so the live behaviour changes in two steps
(`T-PV-2`, then `T-PV-3`), each small enough to revert by itself. Trade-off: two production changes instead of
one; chosen because each then has its own snapshot diff and its own revert.

**"Rename in text" is read narrowly.** `detector_id` values are stored with episodes and read by the web
client and the LLM layer (`web/features/anomalies/components/DetectorEpisodeCard.tsx:12-13`,
`src/api/services/llm/site_detectors.py:19`); `residual_formula` is shown to the operator. None of them is
renamed. UI text and LLM prompts are item 9 of §9, which is open, and are not planned here.

### 11.4 Left for the prune pass (found while planning, not planned)

- `apply_rule_votes(physics_confirmed=…)` and `band_promotion(physics_suppressed=…)` (`precedence.py:381-439`,
  ml-engineer) keep their parameters; after `T-PV-4b` the pipeline passes `False` to both. Removing a parameter
  needs the caller's owner in the same change.
- The `psychro_context` carry of the upload path (`upload_portions.py:135-140`, `scoring/stream_stages.py:377-532`,
  `workers/upload_consumer.py:105-223`, `:495-617`, `mq/schemas.py:21-26`) is collected and no longer read
  after `T-PV-4c`. It is part of a versioned queue payload, so it is not removed in passing.
- `validate_row` and `PSYCHROMETRIC_HD_TOLERANCE` (`psychrometric_validator.py:90-119`, `config.py:1378-1380`)
  have no caller in `src/` after `T-PV-4b` and `T-PV-4c`; their own tests keep them green.
- The response key `physics_validation` stays in the pipeline result (the API schema and stored payloads carry
  it); after `T-PV-4b` its value is the empty string on the normal path.
- `humidity_fault` stays an allowed fault type (`schemas/incidents.py:43`, migration 029): old rows carry it.
- `tests/parity/test_clock_b1.py` uses rule 2 as its probe that the live explain run got the data's own time
  (`:82`). `T-PV-3` gives it another probe (the recorded sequence timestamp); the clock guarantee itself
  (ADR-014 B1) must stay tested.

### 11.5 Gate record (PV-G0)

**No `T-PV-*` task is dispatched before a row stands in §11.5.2.**

#### 11.5.1 Amendment of 2026-12-24: the gate is run by qa-engineer and points at ADR-111 §9

Goal: the orchestrator's brief `analysis/detection-refactor/pv-g0-brief-2026-12-24.md`. This subsection replaces,
without editing them: "assignee architect" and the two "If ..." bullets of §11.1, the owner cell of the `PV-G0`
row of §11.3, and the row form this section had (it asked for a comparison command run by the task).

**Why.** As planned on 2026-12-23 the gate could not be met by anyone:

- An architect session has Read, Grep, Glob, Edit and Write only. The task's STEP 0 and its acceptance are git
  commands on `origin/main`. `CS-BASELINE-G` had the same fault and ended `blocked` with nothing run (ADR-111
  §9.5).
- The task had to reproduce the baseline or write `blocked`. The control set is scored on the tenant file only:
  `run.py:269-272` exits 3 when `PASS1_TENANT_CSV` names no file, and ADR-102 D10 says CI has no tenant file.
- The task had to name a control-set case that reaches `run_rules` or the API run, or write `blocked`. There is
  none: the runner makes one `run_cold_run_upload` call per file (ADR-102 D3), and Grep finds neither `run_rules`
  nor `comprehensive` under `tests/research/control_set/`. `PhysicsValidator` does not run on upload (the update
  note at the top of this ADR).

**Decision 1: `PV-G0` is assigned to qa-engineer** (`claude-opus-5-5`, `.claude/agents/qa-engineer.md:11`; Bash
in its tool list, `:4-10`). Same options and same choice as ADR-111 §9.5 (A: qa-engineer runs it; B: the
architect is given a shell; C: no task, the orchestrator runs the commands). Same ownership exception: the one
file is in the architect's row, it is in the task's `files_scope` by the brief, for this record only; the
PreToolUse hook enforces `files_scope`, not the role (`.claude/hooks/pre_tool_use.py:116-121`). Whether
`CLAUDE.md` needs a boundary line for gate records is still the orchestrator's open point (ADR-111 §9.5); this
is the second such record.

**Decision 2: the gate's evidence is the record of ADR-111 §9 (`CS-BASELINE-G`).** `PV-G0` is met when, on one
named commit C of `origin/main`:

- (a) `tests/research/results/control_set_score.json`, `tests/research/results/control_set_leave_one_out.json`
  and `tests/research/control_set/cases.json` exist;
- (b) ADR-111 holds exactly one row `| CS-BASELINE-G | met | ...`, exactly one line `Checked on origin/main
  <commit> on <date>: ...` and exactly one line `Run by: qa-engineer ...` (its §9.2 and §9.6 as the task
  `CS-BASELINE-G` leaves them);
- (c) the commit cell of that row is `meta.commit` of the score file at C (the record is of this file).

It runs nothing of the control set, needs no tenant file and no Mac, and names no case.

| Option | For | Against |
|---|---|---|
| **A. Point at ADR-111 §9 (chosen; the brief)** | One baseline, one record of it, checked once with raw output; the gate can be run in any checkout with git | The gate no longer shows that the control set can see a `PhysicsValidator` change (it cannot, below) |
| B. Keep the reproduction and the "reaches `run_rules`" check | The gate as Eugene's decision D1 was first read | Cannot be met: tenant file on the Mac only, runner on the upload path only. Every `T-PV-*` task stays blocked with no date |
| C. Remove the gate | One task fewer | `depends_on` is the only block `dispatch.sh` enforces (§11.1); the ordering rule "baseline on main first" would be a sentence nobody checks |

**What the gate is after this, and what it is not.**

- It is an **ordering rule**: no `T-PV-*` task starts before the working baseline is on `origin/main`. ADR-111
  §9.2 says the same of its pipeline and live tasks.
- It is **not the proof** of a `T-PV-*` change. The control set measures the upload path; the five rules act on
  the live tick and the API run. A removal of all five rules is expected to leave the score at the same cases
  (reasoning from ADR-102 D3, not measured). The before-and-after proof is the snapshot of `T-PV-1`
  (`tests/fixtures/physics_validator_snapshot.json`, three layers, synthetic windows) and
  `tests/fixtures/scoring_parity_snapshot.json`, both run by CI (§11.3).
- The baseline is the **working** baseline: every label is a proposal. Decision source: Eugene's standing rule
  of 2026-12-23, relayed by the coordinator on 2026-12-24; **not a confirmation of the labels by Eugene**
  (ADR-111 §9.1, with the rule for a label corrected later).

**Reported, not a condition** (the brief limits the gate to "the files and the record exist"): whether
`cases.json` at C still has the sha256 the score carries, and what changed under `src/` since the run. Both go
into the `Checked` line of §11.5.2. A case set that differs means the score is of an older set: the orchestrator
then asks for a new Mac run before a task compares against it.

**Facts, and who read them.**

| Fact | Source | Read by the architect? |
|---|---|---|
| The baseline files are on `origin/main` (PR 394) | the brief | No (no shell). This checkout (not compared with `origin/main`) holds both: `set_version` 2, `cases_sha256` beginning `7aa5f6fe7718`, 9 of 23, confirmed 0 of 0, `meta.commit` `f58d1fbb239e18775fae20edf736aceaf877513f`, `tracked_changes_at_run` false (`control_set_score.json:2-10`, `:380-385`) |
| `CS-BASELINE-G` is recorded in ADR-111 §9 with raw output (PR 404, done) | the brief; `.agents/tasks.json` has the task `done`, `passes: true` | Partly. In this checkout ADR-111 §9.6 still reads `No output recorded yet` and §9.2 `Check on origin/main: not done yet`. So the checkout is behind `origin/main`, or the record is not there; check (b) of the task decides, and writes `blocked` when it is not |
| Mac runs before and after the merged PRs 390, 391, 392, 398, 406 and 409: 9 of 23 each | the brief | No. No file of these runs was named or read |
| The control set needs the tenant file and reaches the upload path only | `run.py:193-205`, `:269-272`; ADR-102 D3, D10; Grep | Yes |

**The other `T-PV-*` tasks, as the brief asked (only the notes of `T-PV-1` and `T-PV-1b` were edited).**

- `T-PV-1` needs no tenant file and no Mac: its windows come from `build_corpus()`
  (`tests/parity/_golden_corpus.py:57-59`, `:154`: `tests/fixtures/native_july_clearsky.csv` and the checkpoint
  `tests/fixtures/epoch_0072_trained_baseline.pt`, both in this checkout). It can be dispatched after `PV-G0`.
- **`T-PV-1b` cannot be done as written, in CI or anywhere.** Its STEP 0 (c) needs a runner that reaches
  `run_rules` (none). Its cases must be "in the control set's own case format", which has two kinds, `real` and
  `generated` (`schema.py:40`), both scored on the tenant file. Its acceptance lines 2 and 5 run the comparison
  command, which is the Mac command of ADR-102 D9. And a case added to `cases.json` raises `set_version` (ADR-102
  D2), so the working baseline of ADR-111 §9 stops being comparable until a new Mac run. Its notes now say so and
  say: do not dispatch.
- Its four situations are already in `T-PV-1` on synthetic windows through `run_rules` and the API run:
  `night_lamp`, `co_rise_slow_day`, `co_rise_fast_day`, `diurnal_opposed_day`. **Recommendation:** an architect
  pass withdraws `T-PV-1b`, takes it out of `T-PV-2.depends_on` and removes the "control-set comparison command
  of section 11.5" steps from `T-PV-2`, `T-PV-3`, `T-PV-4b` and `T-PV-4c` (each is a Mac run that the worker
  cannot make; where Eugene wants the score beside a change, the orchestrator asks for a Mac run as for the S2
  PRs). Not done here: the brief allows edits of `PV-G0` and of two notes only. Until that pass `T-PV-2` cannot
  start (`dispatch.sh:131-148`), and with it `T-PV-3`, `T-PV-3b` and `T-PV-4b`.
- What a PASS of `PV-G0` makes dispatchable: `T-PV-1` (tests only), `T-PV-4` (text only) and `T-PV-4c`.
  `T-PV-4c` changes upload alerts and is still held for Eugene's word on item 19 by its own first spec sentence
  and first acceptance line (§9.1); `dispatch.sh` does not enforce that hold. It is also the one `T-PV-*` task
  whose change the control set can see, and its control-set step is a Mac run.

**Not verified (no shell):** every command of the task and of its acceptance list; `origin/main`; that
`sha256sum` exists where the worker runs (the task allows `shasum -a 256`); whether a worktree or a branch
`agent/PV-G0` exists (Glob found no `.claude/worktrees/PV-G0`; `dispatch.sh:241-252` reuses an old one, whose base
would lack this amendment, and the worker then stops at its STEP 1).

#### 11.5.2 Record

| Gate | Word | Date | Control set | Baseline file | Commit of origin/main | Evidence | Where the score runs |
|---|---|---|---|---|---|---|---|
| PV-G0 | met | 2026-12-24 | tests/research/control_set/ | tests/research/results/control_set_score.json | 28c0cd607ddcb6f05ab479ca526db3eab61a26c1 | ADR-111 section 9 (CS-BASELINE-G) | Eugene's Mac: the tenant file is outside the repository; not run by this task |

Row form: `| PV-G0 | met | <YYYY-MM-DD> | tests/research/control_set/ | tests/research/results/control_set_score.json | <the 40 characters of C> | ADR-111 section 9 (CS-BASELINE-G) | Eugene's Mac: the tenant file is outside the repository; not run by this task |`
under the header `| Gate | Word | Date | Control set | Baseline file | Commit of origin/main | Evidence | Where the score runs |`.
A gate that is not met has no row: the worker writes `blocked` and changes nothing.

Checked on origin/main 28c0cd607ddcb6f05ab479ca526db3eab61a26c1 on 2026-12-24: the three files and the record of ADR-111 section 9 are there. cases.json since the run: same sha256. src/ since the run: src/api/services/comprehensive_pipeline.py, src/config.py, src/db/learning_state_store.py, src/live/enrichment.py, src/live/scope_pipelines.py, src/live/scoring.py, src/models/bias_detector.py, src/models/drift_detector.py, src/models/mahalanobis_calibration.py, src/models/multivariate_mahalanobis_detector.py, src/models/scoring/__init__.py, src/models/scoring/precedence.py, src/models/scoring/stream_stages.py, src/models/scoring/window_stages.py, src/workers/upload_consumer.py.

Line form: `Checked on origin/main <the 40 characters of C> on <YYYY-MM-DD>: the three files and the record of ADR-111 section 9 are there. cases.json since the run: <same sha256 | differs>. src/ since the run: <no change | file names, separated by commas>.`

#### 11.5.3 Raw output of the check on origin/main (written by the worker of `PV-G0`)

Run by: qa-engineer (claude-opus-5-5), task PV-G0, 2026-12-24, on 28c0cd607ddcb6f05ab479ca526db3eab61a26c1.

```
$ git rev-parse origin/main
28c0cd607ddcb6f05ab479ca526db3eab61a26c1
exit=0
$ git cat-file -e 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:tests/research/results/control_set_score.json
exit=0
$ git cat-file -e 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:tests/research/results/control_set_leave_one_out.json
exit=0
$ git cat-file -e 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:tests/research/control_set/cases.json
exit=0
$ git show 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:docs/architecture/ADR-111-s2-group-a-reverified-pure-simplification-tasks-and-what-is-left-out.md | grep -E '^[|] CS-BASELINE-G [|] met [|]'
| CS-BASELINE-G | met | 2026-12-24 | tests/research/results/control_set_score.json | f58d1fbb239e18775fae20edf736aceaf877513f | 2 | 7aa5f6fe7718 | Orchestrator, by Eugene's standing rule of 2026-12-23 ("on the decisions select the recommended one, focus on the outcome quality"), relayed by the coordinator on 2026-12-24; not a confirmation of the labels by Eugene |
exit=0
$ git show 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:docs/architecture/ADR-111-s2-group-a-reverified-pure-simplification-tasks-and-what-is-left-out.md | grep -E '^Checked on origin/main [0-9a-f]{40} on 20[0-9]{2}-[0-9]{2}-[0-9]{2}: '
Checked on origin/main 5f0c9331853818ab733154b3d09f3227732d6e98 on 2026-12-24: (a), (b) and (c) hold. src/ between the run and this commit: src/api/services/comprehensive_pipeline.py, src/config.py, src/db/learning_state_store.py, src/live/enrichment.py, src/live/scope_pipelines.py, src/live/scoring.py, src/models/drift_detector.py, src/models/mahalanobis_calibration.py, src/models/multivariate_mahalanobis_detector.py, src/models/scoring/__init__.py, src/models/scoring/precedence.py, src/models/scoring/stream_stages.py, src/models/scoring/window_stages.py, src/workers/upload_consumer.py.
exit=0
$ git show 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:docs/architecture/ADR-111-s2-group-a-reverified-pure-simplification-tasks-and-what-is-left-out.md | grep -E '^Run by: qa-engineer '
Run by: qa-engineer (claude-opus-5-5), task CS-BASELINE-G, 2026-12-24, on 5f0c9331853818ab733154b3d09f3227732d6e98.
exit=0
$ git show 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:tests/research/results/control_set_score.json | grep -E '^ +.(commit|cases_sha256|set_version).: '
 "set_version": 2,
 "cases_sha256": "7aa5f6fe7718d658c9814a2083f1089dd01b844ac6848ac4e3ff39e29226e7bd",
  "set_version": 2,
  "cases_sha256": "7aa5f6fe7718d658c9814a2083f1089dd01b844ac6848ac4e3ff39e29226e7bd",
  "commit": "f58d1fbb239e18775fae20edf736aceaf877513f",
exit=0
$ git show 28c0cd607ddcb6f05ab479ca526db3eab61a26c1:tests/research/control_set/cases.json | sha256sum
7aa5f6fe7718d658c9814a2083f1089dd01b844ac6848ac4e3ff39e29226e7bd  -
exit=0
$ git diff f58d1fbb239e18775fae20edf736aceaf877513f 28c0cd607ddcb6f05ab479ca526db3eab61a26c1 --stat -- src/
 src/api/services/comprehensive_pipeline.py      | 159 +--------------
 src/config.py                                   |  75 +------
 src/db/learning_state_store.py                  |  30 ---
 src/live/enrichment.py                          |   2 +-
 src/live/scope_pipelines.py                     |   2 +-
 src/live/scoring.py                             | 173 ++++------------
 src/models/bias_detector.py                     | 127 ------------
 src/models/drift_detector.py                    | 123 +-----------
 src/models/mahalanobis_calibration.py           | 199 -------------------
 src/models/multivariate_mahalanobis_detector.py | 228 ---------------------
 src/models/scoring/__init__.py                  |   4 +-
 src/models/scoring/precedence.py                |   4 +-
 src/models/scoring/stream_stages.py             |  38 ++--
 src/models/scoring/window_stages.py             | 250 ++----------------------
 src/workers/upload_consumer.py                  |   1 -
 15 files changed, 78 insertions(+), 1337 deletions(-)
exit=0
```

#### 11.5.4 Amendment of 2026-12-24: before/after on synthetic fixture windows, not on the control set

Goal: the orchestrator's brief `analysis/detection-refactor/pv-before-after-brief-2026-12-24.md`. Decision source:
the orchestrator, on Eugene's standing rule of 2026-12-23 as relayed by the coordinator on 2026-12-24 ("show
before/after per case; if a real situation or true alarm is lost, leave the PR open for Eugene"). This subsection
replaces, without editing them: the `T-PV-1b` row and point 1 of §11.3, the paragraph "Before and after, in every
task that changes behaviour" of §11.3, and every "control-set comparison command of section 11.5" step. It settles
the recommendation of §11.5.1 (open point 1 of the last architect report).

**Why.** §11.5.1 found that the control set scores the upload path only and needs the tenant file on the Mac.
`PhysicsValidator` runs on the live tick and in the API run. So no control-set case can show a before/after of
its removal, and `T-PV-1b` could not be built.

**Decision 1: `T-PV-1b` is removed from `.agents/tasks.json`** (it was `todo`, never dispatched) and from
`T-PV-2.depends_on`. Its situations become named windows of `T-PV-1`.

**Decision 2: one fixture set, one snapshot file, one table tool.** `T-PV-1` (qa-engineer) builds named 20-row
windows from committed fixtures (no tenant data; CI runs them) and records each at three levels: the validator,
the live tick (`run_rules`), the API run (`run`). The committed file
`tests/fixtures/physics_validator_snapshot.json` on today's code is the **BEFORE** snapshot. `T-PV-1` also lands
`tests/parity/_physics_before_after.py`: it reads two versions of that file and prints the per-case table (what
fired before, what fires after) with one verdict word per row.

| Case | Situation | Fires today (read in `physics_validator.py`, not measured) | Label `expect` |
|---|---|---|---|
| `diurnal_opposed_day` | Normal day: temperature up, humidity down | no rule | quiet |
| `co_rise_slow_day` | Misting, slow: T and RH rise together | rule 5 (suppresses) | quiet |
| `co_rise_fast_day` | Misting, fast | rule 1 | quiet |
| `night_lamp` | Lamp light at 02:00 UTC | rule 2 | quiet |
| `co2_low` | CO2 window mean 150 ppm | rule 3, low side | alarm |
| `co2_high` | CO2 window mean 2500 ppm | rule 3, high side | alarm |
| `cold_house` | Air down to 3 °C | rule 4, low side | alarm |
| `hot_house` (new) | Air about 55 °C for the whole window (the golden `heat_excursion` window) | rule 4, high side | alarm |
| `co_rise_slow_band_breach` | Slow joint rise that breaches the operator's saved band | rule 5 hides the breach | alarm |
| `hd_mismatch_api` (new) | API caller sends a measured humidity deficit that disagrees with the computed one | no validator rule; the `validate_row` overlay (item 19) | alarm |
| `hd_agree_api` (new) | The same with a deficit that agrees | no validator rule; the overlay reports `psychrometric_consistent` | quiet |

- `hot_house` is added because the brief asks for every case where a rule fires today, and rule 4 has two sides.
- The two `hd_*` cases are added because `T-PV-4b` must show its before/after "from the same fixtures", and no
  other case sends `measured_hd`. They are not `PhysicsValidator` rules.
- **The labels are the architect's proposal**, read from §3.5.4 and §8.4: "alarm" means a grower should hear
  about this situation, whatever detector says it. They are **not Eugene's confirmation**. Only an architect pass
  on Eugene's word changes a label; a worker that edits a label, a window or the tool fails its task.

**Decision 3: the loss rule, the same in `T-PV-2`, `T-PV-3`, `T-PV-3b`, `T-PV-4b` and `T-PV-4c`.** Each task
regenerates the snapshot and reports the table of the tool between `origin/main` (before) and its HEAD (after).
A row is `LOST` when its case has `expect: alarm`, the layer (`rules_only` or `api`) was an anomaly before and is
not one after. A change of fault type or of the physics reason alone is `changed`, not lost. An alert that stops
on an `expect: quiet` case is `quieted`. **Any `LOST` row = verdict FAIL for the removal, and the PR is left open
for Eugene.** The worker repairs nothing (no replacement rule, no tuned window): the loss is a product decision.

| Option | For | Against |
|---|---|---|
| **A. Labels in the fixture, a tool that prints the table and exits 3 on a loss (chosen)** | The verifier runs one command and needs none of this reasoning; the same table in every PR | The labels are a proposal; a wrong label gives a wrong FAIL or a wrong PASS until Eugene corrects it |
| B. The verifier judges "real situation" from the diff | No labels to maintain | Not a runnable check; two verifiers can disagree |
| C. Keep the control-set step as a Mac run by the orchestrator | Real data | Cannot see the change at all (upload path only) |

**What a FAIL on the loss rule means for the loop (the addition of this pass; the brief does not say it).**
`T-PV-3` can start only after `T-PV-2` has `passes: true`. So each loss line reads: FAIL, **unless** the brief
carries `Orchestrator brief: decision by Eugene:` with words that accept the loss of each `LOST` case by its id.
The orchestrator does not re-dispatch the worker on such a FAIL (there is nothing to fix). It shows Eugene the
table, leaves the PR open, and with his words re-dispatches the **verifier** with `--decision`. The first FAIL
spends one attempt. Rejected: a silent PASS with a note (a lost alarm would merge unread); a permanent FAIL (the
chain would stop for good even after Eugene accepts).

**Expected, by reasoning from §8.4 and the golden snapshot; nothing was run.**

- `T-PV-2`: `cold_house`, `hot_house`, `co2_low` and `co2_high` are anomalies today only through rules 3 and 4,
  so they are expected `LOST` unless another detector votes (C1, C2). **Expect the first verdict of `T-PV-2` to
  be FAIL and the PR to wait for Eugene.** §11.2 and item 18 of §9 already told him of this loss; the table now
  shows it per case. `co_rise_slow_band_breach` is expected `gained`.
- `T-PV-3`: `co_rise_fast_day` and `night_lamp` are expected `quieted` (C3, C4). No loss expected.
- `T-PV-3b`: every row `same`; any other word is a FAIL.
- `T-PV-4b`: `hd_mismatch_api` is expected `LOST` (C6). The task is still held for Eugene's word on item 19.
- `T-PV-4c`: the three levels do not reach upload, so its fixture table must be all `same` (it shows that live
  and API did not move). Its upload before/after is the table of its two named upload tests, with the same
  verdict words: a disagreeing deficit that had a `psychrometric_inconsistency` row before and has **no alert of
  any method** at that timestamp after is `LOST` (C7). Still held for item 19.

**Dependencies.** `T-PV-1` ← `PV-G0`. `T-PV-2` ← `T-PV-1`. `T-PV-3` ← `T-PV-2`. `T-PV-3b` ← `T-PV-3`.
`T-PV-4b` ← `T-PV-3`, `T-PV-3b` (new: both edit the snapshot file and its test module, so they run in order).
`T-PV-4c` ← `PV-G0`, `T-PV-1` (new: it needs the snapshot and the tool). `T-PV-4` is unchanged.

**Ownership.** Unchanged: qa-engineer owns `tests/` and builds the fixtures and the tool; each removal task
lists the test files of its own change in `files_scope` (CLAUDE.md, File ownership).

**The control set after this.** `PV-G0` stays what §11.5.1 made it: an ordering rule. No `T-PV-*` task runs the
control set. Only `T-PV-4c` changes the upload path; where Eugene wants the score beside that PR, the
orchestrator asks for a Mac run, as for the S2 PRs.

**Not verified (no shell, nothing run):** every expected verdict above; that `run` accepts
`climate_context={"measured_hd": …}` on a scratch database as `comprehensive_pipeline.py:752-800` and `:1963-2015`
read; that a mismatch gives `humidity_fault` (`:210`); `origin/main` (this checkout was not compared with it).
The line numbers in the `T-PV-*` specs are of the checkout of 2026-12-23 and have moved since (the S2 removals);
workers find places by content.

#### 11.5.5 Amendment of 2026-12-24: the `co_rise_slow_day` window gets a +15 point humidity ramp

Goal: the orchestrator's brief `analysis/detection-refactor/pv-t1-window-fix-brief-2026-12-24.md`. Only the
spec, acceptance and notes of `T-PV-1` changed. The case table of §11.5.4 is **not** edited: it names no ramp
size, and the case ids, the `situation` sentences and the labels stand (`co_rise_slow_day` stays `quiet`).

**Finding (measured by the first worker of `T-PV-1` on `origin/main` `2a6583ca`, 2026-12-24).** The window as
first specified (`clean_day` + 2 °C, + 5 RH points) gives validator reason `''`, not
`normal_diurnal_variation`. The humidity of `clean_day` itself falls 11.48 points over the window (69.35 →
57.87, mean step −0.6042). With +5 it still falls (mean step −0.3411) while temperature rises (+0.2458), so
rule 5's same-direction condition is false. `co_rise_slow_band_breach` is the same window, so rule 5 hid
nothing there either. The worker stopped by the stop rule and wrote no file. The other nine cases gave the
expected validator reason.

**Decision: keep `clean_day` and the +2 °C ramp; raise the humidity ramp to +15 points.**

| Option | For | Against |
|---|---|---|
| **A. `clean_day`, +2 °C, +15 RH points (chosen)** | Every condition of rule 5 follows from numbers already measured (below); the same base window and hour (12:00 UTC) as `diurnal_opposed_day`, so the two cases differ only in the sign of the humidity ramp; `co_rise_slow_band_breach` keeps a day window, like the saved-band test it copies | A larger ramp: humidity may reach about 90 % early in the window (bound, not measured) |
| B. `clean_night` as the base, +2 °C | Humidity already rises there (+4.06) | Its temperature and humidity ranges and its net temperature step were not measured; the window ends at 02:00 UTC, inside rule 2's night hours, so the case would also depend on the fixture's light staying at or below 50; the band-breach case would run on a night band, which no existing test seeds |

**Numbers relied on.** Measured (the worker's run above): `clean_day` humidity ends 69.35 and 57.87; with
+2 °C the temperature mean step is +0.2458 and temperature is 21.82 to 27.01 °C; humidity is 52.87 to 72.68 on
the −5 window and 62.87 to 75.32 on the +5 window; rules 1 to 4 are silent on `clean_day` + 2 °C. Derived by
the architect, **not measured**: humidity mean step with +15 = (15 − 11.48) / 19 = **+0.1853** (the mean of the
steps is last minus first over 19); humidity stays within **52.87 to 90.32 %** (the base lies between the −5
and the +5 window, the ramp adds at most 15), so below rule 5's 98 % ceiling; both steps are positive and
below rule 1's 0.5 and 1.0. So rule 5 is expected to fire. **Not measured at all:** the validator on the +15
window, its exact humidity range, every pipeline layer, and which saved band the window breaches.

**Also corrected in the spec.** A saved band is seeded with `OperationalConfigStore.set_overrides(tenant, gh,
{'setpoints': {...}})` as `tests/api/test_band_promotion_saved_setpoints.py:56` does;
`tests/api/test_band_breach_default_profile.py`, which the spec named, seeds none. The worker chooses the band
from the measured window; the neutral comparison of `test_band_breach_is_hidden_by_rule_5_today` proves the
breach.

**Guard against a repeat.** `test_each_case_hits_the_rule_it_is_named_for` now also asserts the four window
facts (both mean steps positive and below 0.5 and 1.0, humidity maximum below 98, temperature maximum below
40), and the verifier rebuilds the window and checks them. The stop rule is unchanged: another reason on
`origin/main` is reported, never tuned.

**Attempts.** The verifier FAIL of 2026-12-24 judged an empty branch of a blocked worker; the cause was this
plan's window, not the work. `.agents/README.md` counts only FAILs caused by the work, so the orchestrator
resets `T-PV-1` to `status: todo`, `attempts: 0` before the re-dispatch.

#### 11.5.6 Amendment of 2026-12-24: the limits check goes in first, then rules 3 and 4 are removed

Goal: the orchestrator's brief `analysis/detection-refactor/pv-limits-first-brief-2026-12-24.md`. Decision source:
the coordinator's go-ahead of 2026-12-24 on Eugene's standing rule ("keep the alarms"); **not Eugene's own words on
this case**. This subsection replaces, without editing them: the first bullet of §11.2 ("no alert on live or on the
API" between 45 and 80 °C and between −40 and 5 °C), C1 and C2 of §8.4 as consequences of `T-PV-2`, the `T-PV-2`
and `T-PV-3` rows of §11.3 where they name four fault-map entries, the `T-PV-2` bullet of "Expected" in §11.5.4,
and the `--decision` exception of the loss rule (§11.5.4 Decision 3) **for `T-PV-2`**.

**Finding (from the brief; the architect did not read PR 416 or its table).** The draft of `T-PV-2` (PR 416)
printed `LOST` for `co2_low`, `co2_high` (rule 3), `cold_house` and `hot_house` (rule 4), and the golden case
`heat_excursion` went quiet on live and `/comprehensive`. No detector votes on these windows: on the live tick and
the API run rules 3 and 4 are the only guard. `co_rise_slow_band_breach` was `gained` when rule 5 went, as
expected. §11.5.4 predicted exactly this loss and planned to put it to Eugene; the decision now is not to lose it.

**Why the out-of-bounds limits do not already cover it (read in the code).** There are three tables with three
meanings, and the numbers of rules 3 and 4 are in none of them:

| Table | Where | Temperature | CO2 | What it is |
|---|---|---|---|---|
| `SENSOR_RANGES` | `data_utils.py:21-26` from `config.py:344-354` | 20 to 30 °C | 300 to 500 ppm | Normalisation of the model input. Not a limit: an alarm at 31 °C would be wrong |
| `OOB_LIMITS` | `config.py:1637-1646` | −40 to 80 °C | 0 to 5000 ppm | Hardware limits. Any reading outside gates the window as `out_of_bounds` (`votes.py:391-410`, `comprehensive_pipeline.py:1074-1084`); on upload it marks and clamps |
| rules 3 and 4 | `physics_validator.py:57-63`, private | 5 to 45 °C, any reading | 200 to 2000 ppm, window mean | Greenhouse limits of the live tick and the API run |

So 55 °C or a CO2 mean of 150 ppm passes the out-of-bounds gate and was caught by the validator only.

**Decision 1: one limits check, its numbers in one table of `src/config.py`.** A new table
`PLAUSIBILITY_LIMITS` (`temperature` 5 to 45, `co2` 200 to 2000) stands directly below `OOB_LIMITS`, with a
comment that tells the three tables apart. A new pure function `check_physical_limits(window)` in
`src/models/physical_limits.py` reads it and returns `co2_out_of_range`, `temperature_out_of_range` or nothing,
with the exact tests of rules 3 and 4: CO2 first, on the plain window mean; temperature on any reading; strict
comparisons; the same shape guard; the same answer on NaN. While the validator still exists it reads the same
table (its four private numbers become names unpacked from it), so the two cannot drift apart for the two PRs in
which both are alive. A test asserts that the table lies inside `OOB_LIMITS` and contains the normalisation
ranges.

**Decision 2: the pipeline calls it in `_run_physics_check` and feeds the existing confirm path.** One call,
after the validator's and before the `measured_hd` overlay, taken when the validator did not confirm
(`comprehensive_pipeline.py:1963-2015`). The reason strings are the ones rules 3 and 4 return, so everything
downstream is the code that runs today: the fault map (`:204-214`), the channels (`:218-224`), `apply_rule_votes`
with `physics_confirmed` (`:1371-1376`, `:1685-1690`; `precedence.py:381-405`), the reasoning text (`:1732-1737`)
and the key `physics_validation`. Live needs no edit: the tick and the explain run call `run_rules` and `run` of
this pipeline (`enrichment.py:140`, `:221`).

| Option | For | Against |
|---|---|---|
| **A. Own function, same reason strings, existing confirm path (chosen)** | The five cases come out record for record as today: the table says `same`, not only "not lost". Two small PRs with no behaviour change, then the removal | The odd names stay (below). A second limit table beside `OOB_LIMITS` |
| B. Narrow `OOB_LIMITS` to 5 to 45 and 200 to 2000 | One table | Changes upload (marks and clamps there, `stream_stages.py:158-203`), ingestion validation (`vendors/base.py:222-250`) and the inventory's share (`site_inventory.py:158-161`); the fault type becomes `out_of_bounds` with severity critical; CO2 would be judged per reading, not on the mean. Not "the same outcome" |
| C. A new rule vote (`limits`) in `votes.py` | The clean end state: one evidence format, a detector id | The `detectors` list, the fault type, the precedence and the band trust gate (`:1756-1795`) of the five cases all change; needs a profile in `RULE_VOTE_PROFILES` and Eugene's word on the names |
| D. Keep rules 3 and 4 in the validator, remove only rule 5 | No new code | `T-PV-3b` could never delete the module; the limits stay hidden behind rules 1 and 2 in a file named for something else |

**Said plainly: what is identical, and what is not.**

- **Identical on the five cases** (by construction; not measured): `is_anomaly`, fault type, affected sensors,
  detectors, `physics_validation`, root cause and reasoning, on `run_rules` and on `run`. `T-PV-2b` proves it
  before any rule is removed (validator patched to neutral, records equal to the committed snapshot), and
  `T-PV-2` proves it after (rows `same`, `lost: 0`, `heat_excursion` equal in the golden snapshot).
- **Names that stay wrong on purpose**, because changing one is a `changed` row and the brief asks for the same
  outcome: a CO2 limit breach is labelled `calibration_drift` and a temperature breach `spike_fault`; the reasoning
  reads `Physics validator: co2_out_of_range` after the module is gone; the result key is `physics_validation`.
  Renaming them is a later, separate change with Eugene's word (option C is its natural home).
- **One real difference, after `T-PV-3`, outside the five cases:** a window on which rule 1 or rule 2 fired *and*
  a limit is breached was labelled by rule 1 or 2 (`spike_fault`). With those rules gone the limit labels it: the
  same for temperature, `calibration_drift` for CO2. It stays an alert.
- **No new alarm:** while rules 3 and 4 exist the check fires only where they fire; after `T-PV-2` it fires
  where they fired. The numbers are not changed and no site limit (item 23) is built.

**The tasks.**

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-PV-2a` (new) | ml-engineer | `PLAUSIBILITY_LIMITS` in `src/config.py`, `src/models/physical_limits.py`, the validator reads the table; unit tests with mutation checks | none: nothing calls the function |
| `T-PV-2b` (new) | backend-engineer | The call in `_run_physics_check`; a test that the four limit cases alert with the validator patched neutral | none: snapshots byte-identical, table all `same` |
| `T-PV-2` (reworked) | ml-engineer | Remove rules 3, 4 and 5 | **C5 only** (rule 5). The limit cases `same`; `lost: 0` with no exception |
| `T-PV-3` (edited) | backend-engineer | As before, but the limits call and its two map entries stay; only the entries of rules 1 and 2 go | C3, C4 |
| `T-PV-3b` (edited) | ml-engineer | As before; STEP 0 checks that the limits module does not import the validator | none |
| `T-PV-4b` (edited) | backend-engineer | Removes the `measured_hd` overlay and its suppression **only**; the first plan removed `_run_physics_check` and both maps whole, which would now remove the limits | C6. Still held for item 19 |

Two tasks, not one, because the function is under `src/models/` and `src/config.py` (ml-engineer) and the call
under `src/api/` (backend-engineer). `src/live/` is not edited. **No ownership row is missing:** every edit point
is in a row of the table.

**Dependencies.** `T-PV-2a` ← `T-PV-1`. `T-PV-2b` ← `T-PV-1`, `T-PV-2a`. `T-PV-2` ← `T-PV-1`, `T-PV-2a`,
`T-PV-2b`. `T-PV-3` ← `T-PV-2`, `T-PV-2b`. `T-PV-3b` ← `T-PV-3`, `T-PV-2a`. `T-PV-4b` ← `T-PV-3`, `T-PV-3b`,
`T-PV-2b`. `T-PV-4` and `T-PV-4c` are unchanged. Three merges to `main` before a rule 5 window changes; each of
the first two deploys with no alert change.

**PR 416 and the branch `agent/T-PV-2`: re-dispatch, do not reuse.** The branch was cut before the limits check
existed. Its two snapshots record the limit cases and `heat_excursion` as quiet, and its parity tables expect
`heat_excursion` quiet: the opposite of the reworked spec. `dispatch.sh` reuses a worktree or local branch of
that name (`dispatch.sh:241-252`), so the orchestrator removes both, closes PR 416 unmerged and sets `T-PV-2`
back to `todo` (the draft got no verdict; no attempt is spent). The new worker may copy the unit-test edits of
`tests/unit/test_scada_detectors.py` and the three rule deletions from the old commit if it is kept under
another name; every snapshot is regenerated. Deleting the remote branch is the orchestrator's step with Eugene's
word.

**The loss rule after this.** For `T-PV-2a`, `T-PV-2b` and `T-PV-2` a `LOST` row is a FAIL that no decision line
lifts: it would mean the check does not cover a case, and an architect pass re-plans. The exception by Eugene's
words stays as written for `T-PV-4b` and `T-PV-4c` (item 19) and for `T-PV-3` (no loss expected there).

**Not verified (no shell, nothing run).** The architect's checkout held `.agents/tasks.json` with `T-PV-1` done
but **not** the files of `T-PV-1` (`tests/parity/` had five files; no snapshot, no table tool), so it was behind
`origin/main` or on another branch: the snapshot, its test module, the tool, PR 416 and its table were not read.
Not measured: that the check reproduces the five records (the argument is that it returns the same strings into
the same code); that the golden snapshot does not move in `T-PV-2`; whether a test of the three API test files
feeds a window outside the limits under its neutral validator patch (`T-PV-2b` may then extend that patch, and
names each test); that `physics_validator.py` can import `src.config` without a cycle. Line numbers in this
subsection and in `T-PV-2a` and `T-PV-2b` are of the checkout of 2026-12-24; those in the older `T-PV-*` specs
are of 2026-12-23.

#### 11.5.7 Amendment of 2026-12-24: `T-PV-3` may edit one live test, and `T-PV-4b` / `T-PV-4c` are held

Goal: the orchestrator's brief `analysis/detection-refactor/pv3-scope-brief-2026-12-24.md`. Decision source: the
orchestrator for part 1; the coordinator's decision of 2026-12-24 for part 2; **neither is Eugene's own words**.
This subsection adds to §11.3 and §11.5.6 and replaces nothing in them.

**Part 1. Finding (from the worker's report `tasks/done/worker-T-PV-3.json`, read by the architect).** The worker
of `T-PV-3` made the removal, committed it (`052a8192` on `agent/T-PV-3`) and stopped as blocked. Its before/after
table ends `lost: 0`: `co_rise_fast_day` and `night_lamp` are `quieted` on the live tick and the API run, every
other row is `same`. One test outside its `files_scope` fails:
`tests/live/test_rules_offload_b4f.py::test_physics_only_verdict_carries_the_channels_physics_found` (`:117-134`).
The test runs `run_rules` on two golden cases and expects a physics-only `spike_fault` that names the channel:
`night_light` with `['light']` and `heat_excursion` with `['temperature']` (`:123`). `night_light` alerted only
through rule 2, so it is quiet now. The same window is the fixture `night_lamp`, labelled `expect quiet`
(`tests/parity/test_physics_validator_snapshot.py:85`, `:181`). So the failure is the intended change C4 of §8.4,
not a loss. `heat_excursion` still passes the same assertions through the limits check of §11.5.6.

**Decision 1: `T-PV-3` gets `tests/live/test_rules_offload_b4f.py` in its `files_scope`, for one line.**

| Option | For | Against |
|---|---|---|
| **A. Add the file to `T-PV-3` and name the one edit in the spec (chosen)** | The test changes in the same PR as the behaviour it pins, so CI is green on that PR and never red on `main` | A backend-engineer task edits a file under `tests/`, which qa-engineer owns |
| B. A separate qa-engineer task for the test | The owner edits its own file | It cannot merge before `T-PV-3` (the test would fail on `main`) nor after it (CI on the `T-PV-3` PR is red). Two tasks for one changed line |
| C. Keep `night_light` in the test and mark it `xfail` | No scope change | The test would then say that a lamp at night should be a fault. That is the opposite of the decision |

**Why the ownership table allows it.** `tests/` is qa-engineer's, and the table also says that a worker may
include the tests for its own change when the task's `files_scope` lists them. This test asserts what
`_run_physics_check` returns on the live tick, which is exactly the code `T-PV-3` changes. The seven other test
files of the task are in its scope on the same ground. No ownership row is missing.

**What the worker edits there, and nothing more.** It removes the entry `night_light` from the expected dict.
The entry `heat_excursion`, the three assertions of the loop, the docstring, the test's name and the two other
tests of the file stay as on `origin/main`. No skip, no `xfail`, no replacement case.

**The test must still be able to fail.** After the edit `heat_excursion` is its only case, and that case alerts
only through `check_physical_limits`. A mutation that removes that call makes `is_anomaly` false and the test
fails. The spec says so, and the eighth acceptance line of `T-PV-3` already has the verifier run that mutation.
Said plainly: with one case left, a corpus that no longer held `heat_excursion` would let the loop pass without
asserting anything. The corpus is fixed and not in this task's scope, and the brief asked for no further change,
so no guard was added.

**Fields changed in `T-PV-3`:** `spec` (one added passage, marked `ADDED 2026-12-24`, and the run list now names
the file) and `files_scope` (one path). Title, acceptance, `depends_on`, notes, assignee, status, passes and
attempts were not changed. The last acceptance line (`only paths inside files_scope`) now admits the new file
without an edit.

**Re-dispatch (for the orchestrator).** The worker stopped by itself; no verifier ran, so no attempt is spent.
Set `status: todo` and leave `attempts: 0` and `passes: false`. `dispatch.sh` does not read the status of a
worker task; it sets `in_progress` itself (`dispatch.sh:256`). It reuses the worktree and the branch
`agent/T-PV-3` when they exist (`dispatch.sh:241-252`), which is wanted here: commit `052a8192` stays and the
worker adds the one-line edit on top. Do not remove the branch or the worktree. Because `attempts` is 0 the brief
carries no evidence file (`dispatch.sh:153-157`); the spec passage is what tells the worker what to do.

**Reported by the worker, not planned here.**
`tests/api/test_band_breach_default_profile.py::test_result_depends_on_sequence_timestamp_not_wall_clock` still
passes, but its docstring names rule 2 as what reads the hour; with no physics rule reading the hour it may no
longer be able to fail. It is outside every `T-PV` scope. A qa-engineer task can check it; the brief asked for
no other change, so none was added.

**Part 2. Decision 2: `T-PV-4b` and `T-PV-4c` are held until `pair_psychrometric` alerting is on in production.**
The coordinator decided this on 2026-12-24. Both tasks remove a fixed-tolerance check of the humidity deficit
(the API overlay, C6; the upload pair suppression, C7) on the ground that `pair_psychrometric` (relation PH-1) is
the one owner of that check (§3.5.3). That owner does not alert today. So removing the two older checks now
would leave no deficit check that can alert.

| Option | For | Against |
|---|---|---|
| **A. Hold both tasks until the owner alerts (chosen)** | No alarm is lost in between. The duplicate goes only when its replacement works | Two extra deficit checks stay in the code for an unknown time; R1 of §6 (one owner per type) stays broken for this type |
| B. Remove now, as item 19 proposed | The code matches the taxonomy sooner | `hd_mismatch_api` is expected `LOST` (§11.5.4), and nothing alerts on the deficit at any site |
| C. Drop both tasks from the plan | A shorter plan | The duplicate would stay with no record of when to remove it |

**What "switched on in production" needs (read in the code; production itself was not seen).** Two switches,
and both are off for this detector:

1. The code switch `SITE_DETECTOR_ALERTING_ENABLED['pair_psychrometric']` is `False` (`src/config.py:2979-2987`,
   in the checkout the architect read). A `True` needs a recorded gate (ADR-030 §9, §12); gate PR-G3 covered
   `stuck_tolerant` and `pair_air_canopy` only.
2. The environment variable `SITE_DETECTOR_ALERTING_FORCE_OFF` (`src/config.py:2989-2991`, ADR-045 §5) forces
   ids off and can never switch one on. The brief says it forces this detector off in production today.

The brief names the second switch only. The condition is met when the detector really alerts, so both must
change. Even then it alerts at a site only while that site meets its alert budget, and it is unusable at a site
whose deficit is computed from the same probes (`tenant_1`, item 19).

**Until then:** the API deficit check and the upload pair suppression stay as they are. `T-PV-4b` and `T-PV-4c`
stay `todo` and are not dispatched. `T-PV-1` to `T-PV-4` are complete without them.

**When it comes back.** When the question of `pair_psychrometric` alerting is put to Eugene, the orchestrator puts
these two tasks to him in the same question. The dispatch rule is not changed: each task still needs `--decision`
with Eugene's words on item 19, for the worker and for the verifier (spec, first sentence; first acceptance
line). The hold is one more condition; it does not replace those words, and those words do not lift the hold
unless they say so.

**Fields changed in `T-PV-4b` and `T-PV-4c`:** `notes` only (one note in front of the older ones).

**Not verified (no shell, nothing run).** The architect's checkout is behind `origin/main`: its
`comprehensive_pipeline.py` still calls `PhysicsValidator` and has no `check_physical_limits`. The test file,
the fixture labels, `src/config.py` and `dispatch.sh` were read there; the commit `052a8192` and the worker's
numbers were read in its report, not reproduced. That `heat_excursion` fails the test without the limits call is
reasoning from §11.5.6 (no detector votes on that window); the verifier's mutation measures it. The value of
`SITE_DETECTOR_ALERTING_FORCE_OFF` in production is taken from the brief.

### 11.6 Limits of this plan

- Nothing was run. Which strict `xfail` rows of `tests/parity/test_scoring_parity.py` flip, and what the two
  golden cases return after each removal, is reasoning from the snapshot and the code; the workers measure it
  and report the difference.
- The reasons the before-snapshot cases are expected to give (`T-PV-1`) are read from
  `physics_validator.py:101-178`, not measured. A case that gives another reason on `origin/main` is a finding
  to report, not a value to tune.
- How often any of the five rules fires on a real site is still unmeasured (§10). The control set is what
  bounds the change; this plan does not know its size or its cases.
- The line numbers are of this checkout on 2026-12-23. Workers find places by content.

### 11.7 Behaviour change 1: the rolling-z "statistical" rule of the upload path (2026-12-25)

Goal: the orchestrator's brief `analysis/detection-refactor/statistical-removal-brief-2026-12-25.md`. The brief
asks for "section 11.6"; that number is taken by "Limits of this plan" above, so this is §11.7. Decision source:
the orchestrator, on Eugene's standing rule of 2026-12-23 / 24 ("recommended option; a change that loses a real
situation or a true alarm leaves its PR open for Eugene"). **Item 1 of §9 is not marked decided by this section**:
it plans the work and says what Eugene is asked.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: `src/models/scoring/stream_stages.py:1-130`, `:230-760`; `src/models/cold_run_detector.py`
(all); `src/api/services/upload_portions.py:120-765`; `src/api/services/cold_run_upload.py:281-590`;
`src/api/services/site_detection_data.py:140-440`; `src/api/services/site_detection_runner.py:510-770` and the
Grep lines cited; `src/models/site_detection/stuck_tolerant.py:1186-1245`; `src/config.py:466-522`, `:2600-2720`,
`:2884-2902`, `:2963-2988`; `tests/research/control_set/{switches,episodes,leave_one_out,run}.py` (all);
`tests/parity/_physics_before_after.py:1-40`; the baseline note
`analysis/control-set/baseline-and-leave-one-out-2026-12-24.md`; the decisions log of 2026-12-24.
**Not read:** `src/models/episode_grouper.py` beyond two docstring lines, `src/api/services/site_detection_alerts.py`
beyond its header and Grep lines, `src/workers/upload_consumer.py`, any test file named in the tasks beyond its
name, `tests/research/control_set/score.py`.

#### 11.7.1 Finding: where `statistical` and `stuck_tolerant` are coupled

Measured on 2026-12-24 (Mac, tenant file): with the rolling-z switch off the score is 10 of 23; R05, R06, R07
pass, **R08 and R09 are lost**. The filter (rows dropped after the run) gives 12 and loses nothing.

**The coupling stage is the choice of clean weeks for the calibration of the site detectors. Read in the code:**

1. The upload writes its rule episodes into `anomaly_episodes` (`persist_upload_episodes`,
   `cold_run_upload.py:390-395`) **before** it runs the site detectors (`run_site_detectors`, `:470-478`).
   Rolling-z hits of severity `critical` or `warning` become such rows with detector `statistical`
   (`upload_portions.py:698-714`, `:738-742`).
2. The site detectors calibrate on "clean weeks". A week is not clean when **any `anomaly_episodes` row of the
   scope overlaps it**, whatever its detector or channel (`site_detection_data.py:232-249`, `:296-298`;
   condition (b) of `select_clean_weeks`, `:306-327`).
3. The runner takes the newest clean weeks, at most 8 on a first run (`site_detection_runner.py:592`, `:617-625`;
   `config.py:2963-2964`). `stuck_tolerant` learns `min_hours`, `tolerance` and its dwell (rest) values from
   exactly these weeks, and picks the first grid pair that meets the alert budget **on them**
   (`stuck_tolerant.py:1206-1239`).
4. So without `statistical` rows other weeks are clean, other weeks are learned from, and the learned
   parameters differ. An episode that was found with the old parameters can be missing with the new ones.

**Hypothesis H1 (reasoning, not measured):** the weeks that hold R08 (2 Oct) and R09 (10 Oct) are blocked today
by a `statistical` episode. With rolling z off they become clean, are among the newest 8, and the calibration
learns their flat nights as normal (a higher `min_hours` or tolerance pair, or their level as a dwell value).
R10 (6 Nov) is not lost, which fits a week that stays blocked by another row. `T-ST-1` measures this.

**Other stages read, and why they are not the coupling:**

| Stage | Where | Direction | Verdict |
|---|---|---|---|
| Timestamp merge | `cold_run_upload.py:532-589` | `lstm` + `statistical` only | no site detector involved; the LSTM writes no alert (B9) |
| Fault-window suppression | `upload_portions.py:336-423` | exact stuck → drops rolling-z hits | wrong direction |
| Baseline exclusion | `stream_stages.py:321-356` | exact stuck → rolling-z baseline | wrong direction |
| Site alert rows yield | `site_detection_alerts.py:23-24`, `:57`, `:96-109` | `stuck_tolerant` yields to `stuck_fault` rows only | not `statistical` |
| Alert budget, state shadow or alerting | `site_detection_runner.py:745-759` | budget from the calibration weeks | changes the **mode** only; a shadow episode is still written and still counts in the control set (ADR-102 D4), so it cannot lose a case |
| Episode grouping | `episode_grouper.py` | keys on (column, detector) by its docstring | not read in full; it groups upload alerts and never reads site episodes |

**What follows, whatever is done with rolling z.** The clean-week rule ties every site detector to every row any
upload rule writes. Each later removal (exact stuck, noise, spike) can move the calibration in the same way.
The first run already calibrates on the file that holds the faults (ADR-102 D5); `statistical` rows were an
accidental guard that kept some fault weeks out. This is a property of the calibration, not of rolling z. It is
**not** repaired here: which parameter moved is not known, and a repair designed blind would be a guess.

#### 11.7.2 What rolling z does today, and what each removed path could still catch

Rolling z scores every raw column whose name holds `temp`, `humid`, `wind`, `deficit` or `measured_hd`, minus
the exclusions (`cold_run_detector.py:37-59`; `config.py:516-522`, `:2897-2902`). On the tenant file that is:
`temperature`, `humidity`, `measured_plant_temp`, `measured_hd`, `measured_pipe_1_temp`,
`measured_pipe_2_temp` (derived from the channel list of ADR-102 §5 and the exclusion tokens; the
`baseline_columns` of a run were not read). Spike (MAD) and noise run on the four canonical sensors only
(`stream_stages.py:624`, `SENSOR_NAMES`).

| # | Path | What it catches today | Who else would catch it | For Eugene |
|---|---|---|---|---|
| P1 | rolling z on **pipe temperatures** | An abrupt change of a pipe temperature against the last 24 h | Nobody per sample. `stuck_tolerant` sees a flat pipe (shadow, §3.2) | R05 (pipes switching, confirmed silence) fails because of it. §3.3: a pipe change without a demand signal is not a checkable sign. Loss: a sudden pipe failure is no longer reported at the moment it happens |
| P2 | rolling z on **humidity deficit** | An abrupt change of the deficit | Nobody. At tenant_1 the deficit repeats the humidity probe (§3.2) | R06, R07 (confirmed silence) fail because of it. Loss: none that is not also a humidity event at a site with a derived deficit |
| P3 | rolling z on **canopy temperature** | An abrupt change of the plant temperature | `pair_air_canopy` when the difference to the air leaves its band and stays (not a one-sample jump) | 16 hits in the tenant year by `config.py:510-511`. Loss: a short jump of the canopy probe alone |
| P4 | rolling z on **air temperature** | A fast change that spike (1 to 3 samples) and noise (20-row variance) do not own; one of the 49 pieces of R02 | spike, noise, `stuck_tolerant` for their own shapes | Kept by the narrow step |
| P5 | rolling z on **relative humidity** | The one-sample humidity step 100 → 30 % of R04 (a confirmed signal; today `statistical` 1 and `stuck_fault` 1); the late catch of a jittered humidity freeze at its release (`baseline_rules.md:114`) | A step: nobody (humidity `level_shift` is not measured, §3.1 row 4; spike on upload is temperature only). A freeze: `stuck_tolerant` (humidity shadow) | Kept by the narrow step |
| P6 | the **upload deficit pair check** (`upload_portions.py:246-317`) | A `psychrometric_inconsistency` row when rolling z fires on air temperature and RH at one timestamp and the measured deficit disagrees; silence for the pair when it agrees | `pair_psychrometric`, not alerting today (§11.5.7) | It lives on rolling-z hits of the two air channels. Kept by the narrow step; **ended by a full removal**, which is the loss C7 that §11.5.7 holds |

#### 11.7.3 Decision: narrow first (air temperature and relative humidity only); full removal is planned and held

| Option | For | Against |
|---|---|---|
| A. Switch rolling z off on upload (`LEGACY_ROLLING_Z_ENABLED["batch"] = False`, `config.py:2629-2633`) | One line; §9 item 1 as recommended; the measured arm | Measured: R08, R09 lost (two signals Eugene confirmed on 2026-12-24, ADR-102 §11). Also ends P4, P5 (the R04 step has no other owner) and P6 (against the hold of §11.5.7). By the standing rule its PR stays open |
| **B. Narrow: rolling z scores only the canonical `temperature` and `humidity` columns (chosen as step 1)** | Removes P1, P2, P3: the paths behind R05, R06, R07 and, by `baseline_rules.md:174`, 293 of the 309 clean-year `statistical` alerts. Keeps P4, P5, P6: no confirmed signal has rolling z on a pipe, deficit or canopy channel as its only catch (by the case list of ADR-102 §5; R04's `statistical` piece may sit on `measured_hd`, which `T-ST-1` reads) | An untyped rule stays on two channels (R2 of §6 not yet met). **The coupling of §11.7.1 applies to B as well**: fewer rows, other clean weeks. Whether B loses R08 / R09 is not known; `T-ST-1` measures it before anything is built |
| C. Keep writing `statistical` rows but hide them (calibration-only rows) | The filter result (12, nothing lost) as a product state | `anomaly_episodes` has no mode; needs a column, a migration, filters in every reader, and a change of the control set's own reader. More code for a rule that has no type. Rejected |
| D. Repair the clean-week rule first | Ends the coupling for every later removal | Not designable today: which weeks and which parameter moved is unknown. Planned as evidence (`T-ST-1`), not as a build |

**Order (one behaviour change per PR):**

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-ST-1` | qa-engineer | Control set: arm `statistical_narrow`, a counts-only calibration view per arm, one report of three arms (`today`, `statistical_off`, `statistical_narrow`) | none (tests only) |
| Mac run M1 | a person on Eugene's Mac; dispatched by the orchestrator, not a task | The one command of `T-ST-1`; the counts-only report is committed as `tests/research/results/control_set_statistical_arms.json` (the CS-8 pattern) | none |
| `T-ST-2` | qa-engineer | Upload-path BEFORE snapshot on synthetic uploads, with labels, and the before/after table tool. Base and stop rule amended in §11.7.6 | none (tests only) |
| `T-ST-3` | ml-engineer | The narrow step: rolling z scores `temperature` and `humidity` only | **P1, P2, P3 end** (upload) |
| `T-ST-4` | ml-engineer | The full removal by the switch. **Held** | **P4, P5, P6 end** (upload) |

Amended on 2026-12-25 by §11.7.7: M1 took the second branch of the fork below, and `T-ST-3a` (the clean-week
rule) now comes before `T-ST-3`.

**The fork after M1, fixed here so that nobody decides it under way.** `T-ST-3` reads the committed report in
its STEP 0:

- arm `statistical_narrow` has status `ok`, `lost` empty, and its `statistical` episodes lie on `temperature`
  and `humidity` only → `T-ST-3` is built.
- the arm loses any case → `T-ST-3` stops as blocked and changes nothing. The orchestrator shows Eugene the
  report (which case, whether its week entered the calibration, which parameter names changed) and asks for an
  architect pass: either a calibration repair designed on that evidence, or Eugene's words accepting the loss.
- the arm's status is not `ok` → blocked; the arm did not measure the narrow rule.

**Before and after, in each behaviour task.** (a) CI: the snapshot of `T-ST-2` regenerated, and the table tool
between `origin/main` and HEAD; a `LOST` row is a FAIL that only Eugene's words lift (the rule of §11.5.4
Decision 3). (b) Mac: the control set on `origin/main` and on the task branch, run by a person, both with the
same `set_version` and `cases_sha256`; the orchestrator does not merge before it, and a case that passed before
and fails after leaves the PR open for Eugene. (b) is a merge condition for the orchestrator, not a verifier
check: the verifier has no tenant file.

**`T-ST-4` is held on three things, each needs Eugene's words:** the humidity step of R04 has no other owner
(P5); the upload deficit pair check ends with it (P6, the hold of §11.5.7 on `T-PV-4c` is the coordinator's and
covers the same loss); and R08 / R09 by the measured arm, unless M1 or a later repair shows otherwise. It
removes no code: the stage, `ColdRunStatisticalDetector`, the rolling-z carry and the `psychro_context` of the
queue payload (§11.4) are left for a prune pass after the behaviour is settled.

#### 11.7.4 Not touched

The live tick path, the pair checks, `PhysicsValidator` (gone), every alerting switch and production variable,
`LEGACY_ROLLING_Z_ENABLED` for `stream` and `api` (already off), `is_cold_run_stat_column` (also read by
`src/api/services/llm/evidence.py` and `src/vendors/channel_roles.py`, the backend's files), the response field
`statistical_summary`, the label `statistical` in schemas, rank keys and stored rows.

#### 11.7.5 Limits

- H1 is reasoning from the code. The stage is read; the weeks and the parameter are not measured.
- "293 of 309" is a figure of 2026-12-09 (`baseline_rules.md`), on clean weeks, not a target.
- The tenant columns of §11.7.2 are derived, not read from a run.
- The labels of `T-ST-2` are the architect's proposal, not Eugene's (as in §11.5.4).
- No test count and no score is briefed. 9, 10 and 12 of 23 are the measurements of 2026-12-24 on `f58d1fbb`,
  `set_version` 2; `main` has moved since, and M1 measures again.
- The test files that pin rolling-z hits on pipe, deficit or canopy columns were found by Grep on names, not by
  a run. `T-ST-3` and `T-ST-4` stop and report when a test outside their scope fails.

#### 11.7.6 Amendment of 2026-12-25: `T-ST-2` builds its own generated base; nine cases stay

Goal: the orchestrator's brief `analysis/detection-refactor/t-st-2-fix-brief-2026-12-25.md`. `T-ST-2` was
blocked by its worker at the stop rule; nothing was committed. This amendment changes the tasks `T-ST-2` and
`T-ST-3` and this section only. `T-ST-1` (done, PR open) and `T-ST-4` are not edited. No `src` constant changes.

Plan only. The architect has no shell: nothing was run. Read for this pass: `tasks/done/worker-T-ST-2.json`;
`src/models/cold_run_detector.py` (all); `src/api/services/upload_portions.py:225-425`, `:630-765`;
`src/models/scoring/stream_stages.py:359-525`; `src/models/psychrometric_validator.py:57-119`;
`src/config.py:485-487`, `:1378-1380`; `tests/api/test_psychrometric_suppression.py:1-200`, `:400-445`;
`tests/research/control_set/cases.json` (ids and titles, and a Grep for `psychrometric`: no match);
`tests/research/control_set/episodes.py:315-332`; `tests/fixtures/native_july_clearsky.csv:1-4`.
**Not read:** the code of `T-ST-1` (not in this checkout), the noise and spike stages, `episode_grouper.py`.

**What the worker measured (2026-12-25, its scratch script, not committed; figures are its, not targets).**
Rolling z compares a value with the mean and spread of the last 288 rows (`cold_run_detector.py:259-273`), so
the size that fires depends on the daily spread of the base.

| Base | Clean? | Smallest step that fires | Cases reachable |
|---|---|---|---|
| July (`native_july_clearsky.csv`, rows 1440-2015; 24 h std of air temperature 4.2-5.2 °C) | yes: no alert on six 576-row slices | air temperature 17-31 °C, canopy 17.5-32 °C, humidity 21-56.5 points | `clean_day`, `humidity_step`, `deficit_midday`, `pipe_cycle`, `pipe_step` |
| December (`native_dec_stuck_fault.csv`, rows 864-1303) | **no**: humidity is 100.00 on 437 of 440 rows and the slice already fires `stuck_fault` on humidity | air temperature 4.5-11 °C | `air_temp_step`, `canopy_step`, the pipe cases |
| any committed base | | | **not** `hd_mismatch_pair`, `hd_agree_pair`: July needs a fall of 18 °C or more, December humidity is saturated |

**Decision: one generated base for all nine cases, built inside the test.**

| Option | For | Against |
|---|---|---|
| **A. A generated base (chosen)**: closed-formula series written by the test module, no fixture row, no tenant data | One base, so the nine records are comparable. The worker sets the daily spread, so every case is reachable with values inside physical limits (arithmetic below). `clean_day` can be required to be quiet for every detector. Humidity is below 100 and the deficit is computed, so the pair check sees a consistent base | The base is quieter than a real July day. The snapshot then shows **which channels and rules report**, not **how large an event must be**. Sizes are read on the real file (the Mac control set), not here |
| B. One committed base per case (July for five, December for two) and drop the two pair cases | No generated data | Two bases; the December base is not clean (`stuck_fault` on humidity, and its fault-window suppression acts on humidity hits). The dropped cases are the only before/after of path P6. **The control set does not cover them: none of R01-R14 and G01-G09 is a pair case** (read in `cases.json`), so the Mac read of `T-ST-1` would not stand in |
| C. The worker's option (a): December temperature, pipe and canopy rows with humidity and deficit derived | Real temperature shape | A hybrid nobody measured; the rows come from a fixture that holds a fault. A fully generated base is simpler to state and to check |
| D. Widen the pair situations until a committed base reaches them | No new base | Not possible: 18 °C on July; saturated humidity on December |

**Rules of the generated base (the spec of `T-ST-2` carries them):** 5-minute rows; the five columns of
§11.7.2 in every case; each series a closed formula of the row index (daily cycle plus small jitter), **no
random generator**, no column constant over consecutive rows; humidity strictly between 0 and 100;
`measured_hd` = `calculate_humidity_deficit(temperature, humidity)` of the row's written values in every case
except `hd_mismatch_pair`; `clean_day` gives no alert row and no episode of any detector. The spreads are the
worker's choice and are written in the builder with the measured 24 h standard deviation.

**Reachability (arithmetic, not measured, not a target).** A daily cycle of amplitude A has a standard deviation
of about 0.7 A. With an air cycle of 1.5 °C the rule needs about 6 °C from the 24 h mean, so a fall of about
8 °C fires and stays above 10 °C; with a humidity cycle of 4 points a rise of about 20 points fires and stays
below 100. The event rows themselves widen the spread only a little while few of them are in the window.

**The nine cases, labels and situations stay. Three clarifications, none changes a label:**

1. **`measured_hd` follows the air.** In every case except `hd_mismatch_pair` the deficit is computed from the
   case's temperature and humidity, as at tenant_1, where the deficit repeats the humidity probe (§3.2). So
   `humidity_step`, `air_temp_step` and `hd_agree_pair` may also show a `statistical` row on `measured_hd`
   today. That row ends with the narrow step (P2). `T-ST-3` therefore accepts `same` **or** `changed` for these
   three, and `changed` only when every removed entry is on `measured_hd` and nothing is added.
2. **The pair cases share one event.** `hd_agree_pair` has the same temperature and humidity series as
   `hd_mismatch_pair`, value for value; only `measured_hd` differs (computed against left on the base course).
   So the quiet of one and the marker row of the other are the pair check and nothing else. The event may be a
   short pulse instead of a step: the pair check works per timestamp (`upload_portions.py:273-292`), and after a
   step the two columns can stop firing at different rows, which leaves unpaired hits.
3. **`hd_agree_pair` is pinned on the rule, not on silence.** Its record must hold no `statistical` row on
   temperature or humidity. Whether spike or noise reports the same event is recorded as measured, not required.

**Stop rule, revised.** The worker may change the spreads of the base and the size, row and length of an
event, inside the described situation. It does not drop a case, change a label, a situation or a `src`
constant. If a case still cannot be reached, or `clean_day` is not quiet, it stops, commits nothing and reports
the sweep. No partial set is pre-approved, because of option B's finding: a dropped pair case has no other
before/after.

**Scope.** `T-ST-2` may add one more test file, `tests/parity/_upload_synthetic_base.py` (qa-engineer's
`tests/`), if it wants the builder apart from the test module.

**One point found while reading, decided for `T-ST-3` STEP 0.** The marker row of the pair check is a
`statistical` row with column `psychrometric` (`upload_portions.py:295-303`, `:698-712`). `T-ST-1`'s spec
reports the narrow arm as `not_narrow` when a `statistical` episode lies on a channel other than temperature
or humidity. If the tenant file holds a pair mismatch, the arm would say `not_narrow` although the rule was
narrowed. `T-ST-3` now reads `not_narrow` as `ok` when the arm's `statistical_episodes_by_channel` names only
`temperature`, `humidity` and `psychrometric`, and says so in its report. Not verified: `T-ST-1`'s code was not
read, and the episode channel of that row was not traced through `episode_grouper.py`.

**Limits.** Nothing here is measured by the architect. Whether noise, spike or `stuck_fault` stay quiet on a
smooth generated series is not known; rule "no column constant" and the `clean_day` requirement are there to
find it out. The labels are still the architect's proposal, not Eugene's.

#### 11.7.7 Amendment of 2026-12-25: M1 confirms H1; the clean-week rule gets a frozen-run test (`T-ST-3a`)

Goal: the orchestrator's brief `analysis/detection-refactor/m1-result-and-coupling-brief-2026-12-25.md`. This
amendment adds the task `T-ST-3a`, edits `T-ST-3` (dependency, STEP 0, one acceptance line, notes) and this
section. `T-ST-1`, `T-ST-2` and `T-ST-4` are not edited. `T-ST-4` stays held. No alerting switch, no live tick
code and no pair check is touched.

Plan only. The architect has no shell: nothing was run. Read for this pass:
`src/api/services/site_detection_data.py` (all); `src/api/services/site_detection_runner.py:225-770`;
`src/models/site_detection/stuck_tolerant.py:1-170`, `:380-660`, `:1100-1260`; `src/config.py:1120-1160`,
`:2953-3012`, `:3135-3145`; `tests/api/test_site_detection_data.py:20-90` and its test names;
`tests/api/test_site_detection_runner_season_rest.py:166-174`, `:330-339`; `tests/research/control_set/cases.json`
(R08, R09, R10); the charts `analysis/control-set/charts/R08.png`, `R09.png`, `R10.png`; the baseline note of
2026-12-24. **Not read:** the M1 report itself (it is on the Mac, not in the repository: only the brief's
summary is used), the code of `T-ST-1` (not in this checkout), the other `tests/api/test_site_detection_*.py`
files, `tests/research/product/`.

**M1 (Mac, 2026-12-25, `origin/main` `329ad1c9`, set v3, 23 cases; the brief's figures, not targets).**

| Arm | Passed | Against `today` |
|---|---|---|
| `today` | 9 | |
| `statistical_off` | 10 | gained R05, R06, R07; lost R08, R09 |
| `statistical_narrow` | 10 | gained R05, R06, R07; lost R08, R09 |

`statistical` episodes today (real / generated): `measured_hd` 26 / 26, pipe 1 11 / 11, pipe 2 10 / 10, canopy
5 / 5, humidity 3 / 6, temperature 1 / 1. The narrow arm keeps humidity and temperature only.

Coupling of the `stuck_tolerant` temperature binding: R08's week (39, 28 Sep to 4 Oct) is **not** a calibration
week today and **is** one in both arms; R09's week (40) and R10's week (44) are calibration weeks in all three;
`tolerance_factor_x100` and `dwell_values_count` differ in the arms; `min_hours` is not named as changed.
**H1 of §11.7.1 is confirmed.** One correction of H1's wording: R09 is not lost because its own week enters
the calibration (it is in it today too) but because the week set changed around it.

**What the result says about the week rule (read in the code and the charts).**

1. Week 39 is blocked today only by `statistical` rows on a pipe, deficit or canopy column: the narrow arm,
   which keeps temperature and humidity, unblocks it too. Nothing about the air temperature keeps it out.
2. No `stuck_fault` row covers R08, R09 or R10: the exact gate needs 6 h (`config.py:1138-1140`) and the three
   stretches are 3 h 15, 2 h 55 and 2 h 10 (`cases.json`).
3. At the first run of a scope no site-detector episode exists yet: calibration comes before detection
   (`site_detection_runner.py:509-770`). So "any episode of another detector" is condition (b) as it is, and
   after the narrow step nothing writes a row into week 39. That example of the brief cannot work.
4. Weeks 40 and 44 hold confirmed flat stretches and are calibration weeks today. **Today's result therefore
   cannot be reproduced by a rule with a meaning**: such a rule blocks all three weeks or none. R08 and R09
   pass today because an untyped rule happened to mark one of three like weeks.
5. `stuck_tolerant` is built to learn normal rests from clean weeks (`_dwell_values`, `stuck_tolerant.py:591-625`;
   rest levels per season, ADR-090). A test that removes flat weeks removes that material. This is the main
   cost of the chosen rule and the reason for its fallback and its narrow reach.

**Decision: condition (e), a frozen-run test on the binding's own channels, for the pooled weeks of
`stuck_tolerant` only.**

| Option | For | Against |
|---|---|---|
| **A. Frozen-run test in `select_clean_weeks` (chosen)** | Reads only the raw rows: no rolling z, no upload rule row. Keeps week 39 out for a stated reason (it holds a frozen stretch of the bound channel). Older weeks fill the place, as today. No new number: the duration is the shortest window of the detector's own grid | Also takes weeks 40 and 44 out, so the `today` arm changes too. Removes rest weeks from the pooled calibration (point 5). `stuck_tolerant` alerts in production (`config.py:3000-3001`): other weeks give other parameters there at the next recalibration. Whether R08 to R10 still pass is not known before the Mac run |
| B. The same test inside `StuckTolerant.calibrate` (ml-engineer) | One file | No refill: 8 weeks minus the frozen ones, and below 4 the binding stops (`stuck_tolerant.py:1191-1192`). The stored `week_counts` would still name the dropped weeks, so the control-set view could not show the rule |
| C. Any episode of another detector | The brief's first example | Point 3: there is none at a first run |
| D. Drop the weeks in which the detector, calibrated on the other weeks, finds an episode | Uses the detector's own judgement | The alert budget allows episodes in clean weeks (median 1, p90 3, `config.py:2959-2960`); the rule would empty the calibration of every noisy binding and make the budget always met |
| E. Keep rolling z as a hidden week marker, passed from the upload to the runner | Today's weeks exactly | Depends on rolling z (the brief excludes it); the timer's later recalibrations would not have it |
| F. Accept the loss of R08 and R09 | No code. Point 4: the two passes rest on an accident | Two signals Eugene confirmed on 2026-12-24. Only his words can choose it (§11.7.3, the fork). It stays his option if the Mac check of A fails |

**The rule.** `select_clean_weeks(..., exclude_frozen=True)`: a candidate week is not clean when one of the
requested channels holds a frozen run in it. A frozen run is a row of consecutive samples of that channel,
all finite and all equal to the first, whose first and last timestamps are at least
`min(STUCK_TOLERANT_MIN_HOURS_GRID)` hours apart (2 h today, `config.py:3144`: a shorter flat stretch can never
be an episode, so it cannot matter). A missing or non-finite value ends a run. Equality is exact: no tolerance
is introduced.

- **Refill.** The search goes on to older weeks until `max_weeks` are found, as for the other conditions.
- **Fallback.** When fewer than `SITE_DETECTOR_MIN_CLEAN_WEEKS` weeks pass the test, the call returns what it
  returns today. So no binding goes to `calibrating` because of the rule; a channel that rests flat every week
  (humidity at saturation, a pipe at rest) keeps today's weeks.
- **Reach.** The runner asks for it only for the kind `stuck_tolerant` and only for the pooled weeks
  (`site_detection_runner.py:617-625`). The rest weeks per season (`:671-692`) are chosen as today: they exist
  to learn rests. Explicit weeks (`:593-594`), the per-season branch and every other kind are unchanged. The
  default of the new argument is off, so every other caller is unchanged.

**Owner: backend-engineer, one task.** Both edit points are in `src/api/services/`. The rule adds no constant:
it reads `STUCK_TOLERANT_MIN_HOURS_GRID` and `SITE_DETECTOR_MIN_CLEAN_WEEKS`. The kind is named in a tuple of
the runner, not by a class attribute on the detector (the usual pattern, `:250-275`), because that attribute
would be an edit in `src/models/` and a second owner. If the worker finds it needs a new threshold, it stops:
a threshold is ml-engineer's.

**Weeks that may differ from today (the brief's list; reasoning from the brief, the case list and the charts,
not measured: the per-arm week lists are in the Mac file only).**

| Weeks | Today | With the rule |
|---|---|---|
| 39 (28 Sep to 4 Oct, R08: flat 02:05 to 05:20 on 2 Oct) | out, by a `statistical` row on another channel | out in all three arms, if the stretch is equal sample for sample (it looks so on the chart) |
| 40 (5 to 11 Oct, R09: flat 01:00 to 03:55 on 10 Oct; the chart shows a second flat night on 10 to 11 Oct) | in | out |
| 44 (2 to 8 Nov, R10: flat 21:10 to 23:20 on 6 Nov; the chart shows about 3 h flat in the night before) | in | out |
| Other autumn and winter weeks of the newest 8 | in | out where the air temperature holds one value for 2 h (at a resolution of 0.1 °C the charts show this on nights without a label) |
| Older weeks | not reached | in, to fill the 8 places; which ones is not known |
| Weeks blocked today only by `statistical` rows on pipes, deficit or canopy (52 real episodes, weeks not known) | out | in the arms: in, unless frozen or blocked by another row. Unchanged in `today` |
| The other `stuck_tolerant` bindings (humidity, deficit, pipes, canopy) | newest 8 | weeks without an exact rest of 2 h when at least 4 exist, else today's weeks (fallback) |

**Expected, as reasoning and not as a target.** With no frozen week in the pool, the strictest grid pair finds
no run there, so the shortest window always meets the budget and no confirmed stretch can be learned as a rest
from its own week: R08, R09 and R10 should stay. The price is likely more `stuck_tolerant` episodes on quiet
nights, because fewer rests are learned. R11 to R13 (normal weeks, already failing) would show it.

**The Mac check, pre-registered. It is the orchestrator's merge condition, not a verifier check.** A person
runs, on the branch of `T-ST-3a` before the merge, the command of `T-ST-1` (`statistical_arms`) and `run_all`
(ADR-102 D9), and `run_all` on `origin/main`, all with the same `set_version` and `cases_sha256`.

1. R08 and R09 pass in all three arms, and so does R10. Neither arm lists a lost case.
2. No case that passes in M1's `today` fails in the new `today`.
3. The coupling block shows the weeks of R08, R09 and R10 outside the calibration of the temperature binding
   in every arm. If 1 holds and 3 does not, the cases were kept for another reason: Eugene sees it before any
   merge.
4. For Eugene, not a gate: the `found` counts of R11, R12 and R13 and the number of `stuck_tolerant` episodes,
   before and after. A rise is shown to him with the PR.

If 1 or 2 fails, the PR stays open and nothing is tuned: no other duration, no tolerance, no second rule. The
next step is then Eugene's choice between option F and keeping rolling z as it is. After the merge the same
`statistical_arms` command is run once on `origin/main`, and that report is the one committed as
`tests/research/results/control_set_statistical_arms.json`. `T-ST-3` reads it and now also checks that it was
made on a commit that has the rule.

**Order, replacing the last three rows of the table in §11.7.3.**

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-ST-3a` | backend-engineer | The frozen-run test in the clean-week choice of `stuck_tolerant` | **calibration weeks of `stuck_tolerant` change** (upload and timer) |
| Mac run M2 | a person on Eugene's Mac | The check above, on the branch; then once on `origin/main`, committed | none |
| `T-ST-3` | ml-engineer | The narrow step. Depends on `T-ST-3a`; its loss rule is unchanged: blocked unless the narrow arm loses no case | **P1, P2, P3 end** (upload) |
| `T-ST-4` | ml-engineer | The full removal. **Held** for Eugene, as before | **P4, P5, P6 end** (upload) |

**Limits.**

- The rule is designed without the week lists and parameter values of M1. The direction of the tolerance
  change is the brief's word ("loosens"), not read by the architect.
- That the three stretches are equal sample for sample is read from charts. A single differing sample inside
  R08's stretch splits the run; check 3 shows it.
- Three cases cannot prove a calibration rule. The check says whether the rule keeps them, not whether the
  calibration is better. Point 4 stands: today's passes of R08 and R09 are partly an accident.
- How many weeks of the tenant year have no frozen run of the air temperature is not known. If fewer than 4,
  the fallback gives today's weeks and the arms lose R08 and R09 again.
- The effect on production parameters appears only at the next recalibration of a binding
  (`site_detection_runner.py:640-656`), not at deploy.
- With the test on, the search reads more weeks before it stops; the cost was not measured.
- Tests that run the real `stuck_tolerant` through the runner on fixtures with flat stretches (in
  `tests/api/`, `tests/research/control_set/`, `tests/research/product/`) may move. They were not read;
  `T-ST-3a` stops and reports when one outside its scope fails.

**Result of the Mac check M2 (2026-12-25), and the verdict on the branch.** Reading 1 failed: both arms still
lose R08 and R09. By the rule above PR 434 (`agent/T-ST-3a`) **stays open and nothing is tuned**. Readings 2
and 3 hold (no pass/fail difference against `main`; the three case weeks are outside the calibration in every
arm). Is the branch useful on its own? **No: it is not merged on its own, it is not narrowed, and it is not
dropped yet.** It changes no case result and moves `stuck_tolerant` noise from a normal winter week to the cold
weeks, with a net of one match less over the five cases that moved. It did end the first coupling (the
tolerance pair no longer moves), so it may be one half of the repair. Whether it is kept, replaced or dropped
is decided on the run M3 of §11.7.8, which holds the figures, the reasons and the options.

#### 11.7.8 Amendment of 2026-12-25: M2, the second coupling is the dwell values, and the probe `T-ST-5`

Goal: the orchestrator's brief `analysis/detection-refactor/m2-result-and-brief-2026-12-25.md`. This amendment
adds the task `T-ST-5`, adds one note sentence to `T-ST-3a`, the paragraph above and this section. `T-ST-3`
stays blocked (its STEP 0 (b) and (c)); `T-ST-4` stays held for Eugene. Neither is edited. No file under `src/`
is planned to change.

Plan only. The architect has no shell: nothing was run. Read for this pass:
`src/api/services/site_detection_data.py` (all) and the branch's copy in `.claude/worktrees/T-ST-3a/`
(`:195-244`, `:360-482`); `src/api/services/site_detection_runner.py:225-770`, `:830-1299`;
`src/api/services/site_detection_alerts.py` (all); `src/api/services/cold_run_upload.py:370-500`;
`src/models/site_detection/stuck_tolerant.py:1-170`, `:226-450`, `:526-660`, `:1149-1410`;
`src/models/site_detection/contracts.py:60-130`; `src/config.py:2963-3001`, `:3144-3198`;
`tests/research/control_set/statistical_arms.py` and `episodes.py` (all), `run.py:160-350`, `score.py:1-180`;
`cases.json` (R01, R02, R08 to R11); a Grep of `src/api/services/site_inventory.py` for episode and status
reads. **Not read:** the M2 files (on the Mac; only the brief's summary is used), `upsert_episodes`,
`episode_grouper.py`, `upload_portions.py` (read in the earlier passes), the tests of the control set.

**M2 (Mac, 2026-12-25; branch `2a4fcd04` against `main` `89ce61cb`; set v3, the same `cases_sha256`; the
brief's figures, not targets).**

| | `main` | branch |
|---|---|---|
| `run_all` | 9 of 23 | 9 of 23, no case changes its result |
| arm `today` | | 9 |
| arms `statistical_off`, `statistical_narrow` | | 10 each: gained R05, R06, R07; **lost R08, R09** |

Matches that moved between `main` and the branch (the `stuck_tolerant` part; total in brackets): R01 2 → 0
(20 → 18), R02 5 → 16 (49 → 60), R11 11 → 1 (19 → 9), R13 0 → 1 (2 → 3), G05 2 → 1 (3 → 2).

Coupling of the temperature binding on the branch, for R08, R09 and R10: the case week is outside the
calibration today and in both arms; the weeks differ between `today` and each arm; of the five viewed
parameters only `dwell_values_count` differs. `tolerance_factor_x100` no longer moves.

**Every place where a `statistical` row changes a `stuck_tolerant` result (the brief's point 1, read in the
code).** There is one entry point, condition (b), and it is reached from three calls.

| # | Where | What a `statistical` row changes | Reaches R08 / R09? |
|---|---|---|---|
| S1 | `_blocked_weeks` condition (b), `site_detection_data.py:232-249`, `:296-298`, in the pooled call of the runner (`site_detection_runner.py:617-625`) | Which weeks are the newest clean ones, **for every week of the file, not only the case's week**. From them: the noise floor and the smallest step (`stuck_tolerant.py:1193-1194`), the first grid pair that meets the budget (`:1206-1227`), the tolerance and the dwell width (`:1214-1215`), the dwell values (`:1217-1221`), and the per-week counts that decide `shadow` or `alerting` (`site_detection_runner.py:740-759`) | **Yes. This is the only route to an air temperature binding** |
| S2 | The same condition in the rest-week calls (`site_detection_runner.py:677-691`) | The rest levels per season and their caps (`dwell_values_by_season`). The frozen-run test of `T-ST-3a` is not asked for here | No: only `relative_humidity` has them (`config.py:3194`). It can move humidity cases (R01) |
| S3 | The same condition and the gate `n < used + 4` (`site_detection_runner.py:640-656`) | **When** a binding is recalibrated on the timer, and the weeks of every other kind (the pair checks) | Not at a first run |

Read and ruled out as a route from `statistical` to a `stuck_tolerant` episode:

| Stage | Where | Why not |
|---|---|---|
| Site alert rows | `site_detection_alerts.py:255-281` | A `stuck_tolerant` episode yields only to a row whose detector is exactly `stuck_fault`, and it only gets no alert row: the `site_detector_episodes` row stays |
| The control set's reader | `tests/research/control_set/episodes.py:198-224` | Every `site_detector_episodes` row is read, in either mode. Only the linked copy in `anomaly_episodes` is dropped. **No step removes or merges a site episode because of another source** |
| Scoring | `score.py:90-98`, `:154-156` | R08 and R09 expect `1+` of the types `stuck_fault` and `stuck_tolerant`; a `statistical` episode cannot make or break the match |
| Detection in the runner | `site_detection_runner.py:1014-1062` | Filters by the span start and by a marked period; no read of `anomaly_episodes`, no cooldown |
| Conditions (c) and (d) | `site_detection_data.py:251-289` | Alert-mode site episodes do not exist before the first detection; the channel status comes from the inventory, which reads no episode (Grep) |
| Limit rest, heating rest, minimum duration | `config.py:3154-3203` | None applies to an indoor air temperature |

**So "the second coupling" is S1 again, through other weeks.** The frozen-run test keeps the case weeks out.
It cannot keep the *other* weeks equal: weeks that `statistical` rows on pipes, deficit or canopy block today
are free in the arms, are newer than the refill weeks, and take their place among the 8 (the row "Weeks blocked
today only by `statistical` rows" of the table in §11.7.7 said so).

**What can lose R08 and R09 inside S1 (derived from the code; not measured).** A sample is flagged when its
window is flat, is inside the frame, has `min_samples` samples and is **not at a dwell value**
(`stuck_tolerant.py:335-361`).

1. The screen found a frozen run of 2 h or more in weeks 39, 40 and 44 (they are out in every arm), and no
   other test of condition (e) exists. If those runs are the labelled stretches, their windows have a spread
   of exactly 0: they are flat at **any** tolerance (`:268`, `:335`), so a moved noise floor or tolerance
   cannot lose them.
2. `min_hours` and `min_samples` are measured as unchanged.
3. What is left is the dwell clear (`:336`, `:360`): in the arms a dwell value lies within the dwell width of
   the level at which R08 and R09 are frozen. Either the value is new, or the width grew with the noise floor
   (`:1215`) and an old value now reaches. `dwell_values_count` moved, which fits. R10 would then be frozen at
   another level.

**Hypothesis H2: R08 and R09 are cleared as a rest. At least two of the arms' calibration weeks rest at their
level.** A dwell value needs rests in two weeks (`:144-146`, `:618-620`). The screen does not stop this,
because the two tests differ: the screen wants every sample equal for 2 h; the detector calls a window flat
when the range between its 5th and 95th percentile is within the tolerance (`:10-16`). A night that holds one
value with a single other sample in it passes the screen and still teaches a rest level.

What H2 does not say, and what decides the repair:

| If the teaching weeks hold | Then | Next step |
|---|---|---|
| Nights like R08 and R09 (long, almost exact, the same level) | The arms teach the fault as normal. The screen is too narrow, or the rule belongs into the dwell learning | An architect pass designs one rule on the measured weeks. The dwell learning is `src/models/` (ml-engineer) |
| An ordinary rest of the house at that level in many weeks | By the detector's own definition R08 and R09 are rests. Today's pass is the accident of point 4 of §11.7.7 | Eugene: are the two labels signals, given those weeks? (option F of §11.7.7) |
| Nothing: H2 is refuted | The loss has a route this reading did not find | An architect pass on the probe's verdict word |

**Decision: measure before any rule. One probe task, `T-ST-5` (qa-engineer), then the free Mac run M3.**

| Option | For | Against |
|---|---|---|
| **A. Probe first (chosen)** | The code names the mechanism but not the weeks or the kind of rest, and the table above needs exactly that. No behaviour changes. Uses the detector's public `detect` and the stored params, so it reads what the product computed | One more round before `T-ST-3` |
| B. Widen the screen now (a tolerance in condition (e), or screen with the detector's own flatness test) | Might keep the teaching weeks out | A guess: the weeks are not known. A tolerance is a new threshold and ml-engineer's. This is the tuning that §11.7.7 forbids after a failed check |
| C. Make condition (b) ignore `statistical` rows | Ends the coupling for good: `today` and the arms get the same weeks | `today` then loses R08 and R09 as the arms do. Two confirmed signals: only Eugene's words. It stays his option after M3 |
| D. Require more weeks for a dwell value | Fewer rests learned from fault weeks | A new number without evidence; ml-engineer's; removes true rests |

**What the probe prints (counts, names, week numbers and booleans only; levels stay in a work file outside
the repository).** Per arm, per case (default R02, R08, R09, R10, R11) and per `stuck_tolerant` binding on a
channel of the case:

- the calibration weeks, and against `today` the weeks only in `today` and only in the arm;
- the names of the parameters that differ from `today`, now including `tolerance`, `dwell_width`,
  `noise_floor`, `smallest_step` and the dwell values themselves (a changed list with an equal count shows);
- the longest run of equal samples inside the case period, in minutes;
- three counts for the case window: episodes of `detect` with the stored params (before any runner step),
  episodes with the same params and **no dwell values**, and the stored rows by mode; plus the matches the
  score counts. This is the "before and after" the brief asks for; by the reading above nothing between them
  removes an episode, and the probe checks it;
- whether the case level is at a dwell value of the arm, and whether it is at one in `today`;
- the teaching weeks: each calibration week with a rest at the case level, with the number of such rests, the
  longest in minutes, the longest run of equal samples of the week, and whether the week is in `today`;
- for the `detect` episodes in the window: how many have a spread of exactly 0, how many distinct levels, and
  their durations in three bands. This is for R02 and R11 (the question of the branch, below);
- one verdict word: `found`, `cleared_by_dwell`, `not_flat`, `lost_after_detect`, `no_binding`.

**The run M3 (a person on Eugene's Mac; free; the real upload only, so three uploads per run).** Twice: on
`main` with the probe, and on the branch `agent/T-ST-3a` with the probe merged in locally (never pushed).
Pre-registered reading, for R08 and R09 in the two losing arms on the branch:

1. `cleared_by_dwell`, with the level at a dwell value in the arm and not in `today` → H2 holds. The teaching
   weeks go to the next architect pass and, with their charts, to Eugene (the table above).
2. `not_flat` → point 1 of the derivation is wrong (the labelled stretch is not exact). The changed parameter
   names say which of the tolerance or the noise floor moved.
3. `lost_after_detect` → the detector finds the episode and a later step loses it. The three counts say where.
4. `found` → the probe does not reproduce the loss; it is then a fault of the probe or of the arm, and nothing
   is concluded.

Nothing is built on any of the four without a new architect pass.

**The branch of `T-ST-3a` on its own (the brief's point 3).**

| Case | Expects | `stuck_tolerant` matches, `main` → branch | Reading |
|---|---|---|---|
| R11, normal winter week (5 to 12 Feb) | silence | 11 → 1 | better, still fails (9 in total) |
| R01, humidity saturated for a month | one episode | 2 → 0 | better, still fails (18 in total) |
| G05 (generated) | | 2 → 1 | |
| R13, normal week | silence | 0 → 1 | worse |
| R02, cold weeks, air far below the heating setpoint | one episode | 5 → 16 | worse, still fails (60 in total) |

Net over the five: one match less. No case changes its result.

| Option | For | Against |
|---|---|---|
| **Keep the PR open, unmerged; decide after M3 (chosen)** | It failed the reading it was built for, and the rule fixed before the run says: open, nothing tuned. It did remove the first coupling, so the repair may build on it. It costs nothing while open | A stale branch if M3 takes long |
| Merge it for the noise it removes | R11 and R01 get quieter | The noise moves, it does not fall: R02 gains what R11 loses. `stuck_tolerant` alerts in production (`config.py:3000-3001`), so a merge changes a grower's alerts at the next recalibration for no gain in any case result. Why R11 fell is not known (which parameter moved between `main` and the branch was not measured) |
| Narrow it (some channels, some seasons) | Could keep R11 and avoid R02 | No evidence says where to cut: R01 is humidity, R02 and R11 are both air temperature. Choosing the cut by these five figures is tuning on the control set |
| Drop it | Less code in flight | Throws away the half that worked before M3 says whether it is needed |

**What R02's extra episodes may be (reasoning; nothing here is measured).** They are stretches where the air
temperature stays within the tolerance for 2 h or more, between 12 November and 25 December, that the detector
on `main` clears as a learned rest and the branch does not, because the weeks that taught the rest are now
screened out. Three real situations fit:

1. **The same event as R08 to R10**: the reading holds one value for hours at night. Then they are more of a
   signal Eugene confirmed, inside a period that is already one signal of another type. The score counts them
   against R02 (it expects one episode); a grower would get repeated "sensor flat" alerts during a heating
   problem.
2. **A real plateau**: heating at its limit and a steady outdoor night keep the air within one sensor step
   (0.1 °C) for hours. Not a fault. This is a rest the branch stopped learning.
3. **A guard level**: a minimum-temperature control that holds the air at one low value.

The probe's spread-zero count and level count for R02 separate 1 from 2 and 3 (an exact run of hours against
a jittered plateau; one level against many). Eugene decides what they are; the probe only sorts them.

**Order from here.**

| Step | Owner | What | Behaviour |
|---|---|---|---|
| `T-ST-5` | qa-engineer | The probe | none (tests only) |
| Mac run M3 | a person on Eugene's Mac | The probe on `main` and on the branch; the printed lines go into the next brief | none |
| Architect pass | architect | One rule on the measured weeks, or Eugene's question (option C or F), and keep / replace / drop for PR 434 | |
| `T-ST-3`, `T-ST-4` | ml-engineer | Unchanged: blocked, held | |

**Limits.**

- Point 1 of the derivation rests on "the screen found the labelled stretch". The screen says only that the
  week holds some exact run of 2 h. The probe's run length and verdict word test it.
- H2 is reasoning. The dwell values, the noise floor and the week lists of M2 were not seen.
- Three cases cannot prove a calibration rule; the probe explains two losses, it does not rate the calibration.
- The probe replays `detect` on the stored params over the whole file. It equals the product's detection for
  `stuck_tolerant` as read (`site_detection_runner.py:1147-1154`, `:1020`); a difference between its count and
  the stored rows is itself a finding, not an error to tune away.
- The work file of a probe child holds levels of the tenant file. It is written outside the repository only,
  as the episode files of `T-ST-1` are.
- The situations for R02 are candidates, not findings.

#### 11.7.9 Amendment of 2026-12-25: M3 confirms H2; the rolling-z weeks stay as a calibration screen, only the alerts are narrowed (`T-ST-3b`)

Goal: the orchestrator's brief `analysis/detection-refactor/m3-result-and-brief-2026-12-25.md`. This amendment
adds the tasks `T-ST-6`, `T-ST-3b` and `T-ST-7`, rewrites `T-ST-3`, marks `T-ST-3a` as dropped, adds one note
to `T-ST-4` and this section. `T-ST-4` **stays held for Eugene**. No alerting switch, no live tick code and no
pair check is touched.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: `src/api/services/site_detection_data.py` (all); `src/api/services/cold_run_upload.py:270-590`;
`src/api/services/upload_portions.py:225-765`; `src/api/services/anomaly_episode_writer.py:1-420`;
`src/models/episode_grouper.py` (all); `src/models/scoring/stream_stages.py:400-535`;
`src/models/cold_run_detector.py:1-110`; `src/api/services/site_detection_runner.py:500-770`;
`src/workers/upload_consumer.py:560-750`; `src/config.py:500-522`, `:2618-2633`, `:2880-2902`;
`alembic/versions/048_greenhouse_regime_periods.py`; `tests/db/test_greenhouse_regime_periods_migration.py:1-70`;
`tests/api/test_site_detection_data.py:1-130`; `tests/research/control_set/statistical_arms.py` (all) and a Grep
of `switches.py`. **Not read:** the M3 output (on the Mac; only the brief's summary is used),
`tests/research/control_set/stuck_probe.py` (not in this checkout), `tests/parity/_upload_synthetic_base.py`,
`src/db/upsert.py`, `src/db/models.py` beyond the class lines, `site_detection_timer.py`,
`site_channel_declaration.py`, the test files named in the tasks beyond the lines cited.

**M3 (Mac, 2026-12-25, free; run A on `main` `6cead446`, run B on `T-ST-3a` + `main` `2b487a41`; the brief's
figures, not targets).** By the pre-registered rule of §11.7.8:

| Reading | Result |
|---|---|
| R08, R09 in `statistical_off` and `statistical_narrow`, run A and run B | `cleared_by_dwell`; `level_at_dwell` true, `level_at_dwell_today` false; `detect_stored` 0, `detect_no_dwell` 1. **H2 holds**: the stretch is detected and a learned dwell value clears it |
| Teaching weeks that are not calibration weeks today | run A: R08: 39 (the case week itself, a rest of 240 min) and 41; R09: 41 and 43. Run B: 41 (R08, R09), 43 (R09). The frozen-run screen removed week 39 only |
| Weeks only in the arm | run A: 39, 41, 42, 43, 45; run B: 41, 42, 43, or 37, 41, 42, 43, 45. They are the weeks the rolling-z rule flags today on pipe, deficit and canopy columns |
| `T-ST-3a` alone (run B, arm `today`) | calibration weeks 29, 30, 32 to 36, 38 instead of 32 to 36, 38, 40, 44. R08, R09, R10 still found. R11 `stuck_tolerant` 11 → 1, R01 2 → 0, R02 5 → 16 (13 of the 16 are short, 11 distinct levels: jittered plateaus), R13 0 → 1, G05 2 → 1. `run_all` 9 of 23, no case changes its result |

**What it says.** The rolling-z rule has two jobs. (a) It alerts. (b) By condition (b) of the clean-week
choice, every week it flags, on any column, is kept out of the calibration of every site detector. R05 to R07
need (a) silenced on pipe, deficit and canopy columns. R08 and R09 need (b) kept: without it weeks 41 and 43
(and 39) teach rest levels at the level at which R08 and R09 are frozen. The two jobs are joined only because
the flagged rows are stored as `anomaly_episodes` rows (`upload_portions.py:698-714`,
`cold_run_upload.py:390-395`, `site_detection_data.py:232-249`).

**Decision 1: separate the two jobs. The rolling-z weeks are stored as a screen of their own; the alerts get
an allow-list.** This is the orchestrator's proposal; the architect agrees and chooses the form.

| Option | For | Against |
|---|---|---|
| **A. A table of screen spans, written by the upload from the full rolling-z rows, read by `_blocked_weeks` (chosen)** | The blocked weeks stay today's, by construction and not by a new rule: same scoring, same suppressions, same severities. Stored, so the timer, a declaration re-run and a later recalibration see the same weeks as the upload. No reader of `anomaly_episodes` changes. Rows written before this change keep blocking through condition (b) as they do today: no backfill | One additive table and migration. The untyped rule stays in the code as calibration input (R2 of §6 is met for alerts only), so the prune pass cannot delete the rolling-z stage while the screen reads it. Point 4 of §11.7.7 stands: the guard was an accident; this makes it deliberate, it does not make it justified |
| B. Pass the spans in memory from the upload to `run_site_detectors` | No table | The timer and the declaration re-run have no spans: the weeks move at the next recalibration (option E of §11.7.7 was rejected for this) |
| C. Keep the rows in `anomaly_episodes` under a hidden mode or path | No new table | 19 files under `src/` read that model (Grep); each needs a filter, and so does the control set's reader. Option C of §11.7.3, rejected there |
| D. The runner recomputes rolling z from the raw rows | No storage | Cannot equal the upload's result: that is scored in chunks with a carry, a fault-window suppression and a pair suppression. Cost at every calibration |
| E. Narrow the scoring and keep the frozen-run screen (PR 434) | Already built | Measured twice: loses R08 and R09 (M2, M3) |
| F. Accept the loss of R08 and R09 | No code | Two confirmed signals; only Eugene's words |

**The screen (what `T-ST-3b` builds).**

- **Rows.** The rows that today become `statistical` high anomalies: the rolling-z details after the
  fault-window suppression and the pair suppression, of severity `critical` or `warning`
  (`upload_portions.py:634-649`, `:698-712`), on **every** column, the pair marker row `psychrometric` included.
  They are grouped per column with the episode gap rule (`group_alerts_into_episodes`) and merged where they
  overlap or touch (as `persist_upload_episodes`, `anomaly_episode_writer.py:338-347`). Without LSTM alerts
  (B9) these spans are, row for row, the `(channel, onset_ts, end_ts)` of today's `statistical` rows.
- **Store.** Table `calibration_screen_spans` (model `CalibrationScreenSpan`): scope, `source` (`rolling_z`),
  `channel`, `onset_ts`, `end_ts`. One row per (scope, source, channel, onset); a re-upload rewrites `end_ts`.
  Written by both upload paths right after `persist_upload_episodes`, under the same condition.
- **Read.** `_blocked_weeks` gets condition (e): a screen row of the scope that overlaps the week blocks it,
  with the overlap test of condition (b) and the same rule for marked regime periods (ADR-107 D5).
- **Reach: every kind, as condition (b) today.** The brief says "the screen of `stuck_tolerant`". Condition (b)
  blocks the week for every site detector, so a screen for one kind would move the weeks of the pair checks
  when the alerts are narrowed. "Exactly today's weeks" is kept for all bindings; the byte-equal test checks
  all of them.
- **Why the weeks are equal.** A week is blocked when a stored span overlaps it. The spans are chains of hits
  no more than `EPISODE_GAP_SECONDS` (600 s, `config.py:2255`) apart, so a span overlaps a week only when a hit
  lies in it. The screen holds every hit the alerts held; narrowing the alerts removes rows from
  `anomaly_episodes` only.

**The alert allow-list.** `ROLLING_Z_ALERT_COLUMNS` in `src/config.py`: `None` (every scored column may alert,
today's behaviour), or a tuple of exact column names. `finalize_scores` builds the screen from the full list,
then keeps for the response, the summary, the episodes and the stored rows only the details whose column is
allowed; the pair marker row is kept when both air columns are allowed. With `None` the response is today's,
value for value. Rolling z **scores** as today in every state of the list: `_scored_columns` is not changed
(the old `T-ST-3` narrowed it; that is withdrawn).

**Owners and order.** The allow-list is a detector property (ml-engineer, `src/config.py`); the filter, the
store and the reader are in `src/api/`, `src/db/`, `src/workers/` and `alembic/` (backend-engineer). One task
never spans two owners, so the constant comes first, inert.

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-ST-6` | ml-engineer | `ROLLING_Z_ALERT_COLUMNS = None` and the predicate `is_rolling_z_alert_column`; nothing calls it | none |
| `T-ST-3b` | backend-engineer | The screen table, its writer in both upload paths, condition (e), and the alert filter in `finalize_scores` (a no-op while the list is `None`) | none: the screen rows repeat rows that already block |
| `T-ST-7` | qa-engineer | The arms of `statistical_arms` set the allow-list (narrow: the two air columns; off: empty) instead of cutting the scoring; the report says per arm whether the calibration equals `today` | none (tests only) |
| Mac run M4a | a person on Eugene's Mac | `statistical_arms` on `origin/main` after `T-ST-3b` and `T-ST-7`; the report is committed | none |
| `T-ST-3` | ml-engineer | The list becomes `("temperature", "humidity")` | **P1, P2, P3 end** (upload alerts); calibration weeks unchanged |
| Mac run M4b | a person on Eugene's Mac | `run_all` on `origin/main` and on the branch of `T-ST-3` | none |
| `T-ST-4` | ml-engineer | **Held** for Eugene, as before | |

**The byte-equal test.** In CI (`T-ST-3b`): one generated file of several weeks, with rolling-z events on a
pipe or deficit column in some weeks, is uploaded with persistence once with the list `None` and once with the
two air columns. The screen rows, the clean weeks of `select_clean_weeks` and the stored calibration weeks of
every site-detector binding are equal; in the second upload no `statistical` row lies on another column. On the
Mac (M4a): the field `calibration_equal_today` of each arm.

**Decision 2: PR 434 (`agent/T-ST-3a`) is dropped.** It is superseded: it changes the calibration weeks in
another way than today's (weeks 29 and 30 instead of 40 and 44), it does not keep R08 and R09 in the arms, and
alone it moves `stuck_tolerant` noise from R11 to R02 with no case gained. Its helper (the exact frozen-run
test) is not kept: the screen needs no reading of raw rows. The task `T-ST-3a` stays in the task list marked
DROPPED, so the record is kept and nobody dispatches it. Closing the PR and deleting the branch is the
orchestrator's.

**Decision 3: `T-ST-3` narrows the alerts and depends on `T-ST-3b` and `T-ST-7`.** Its change is one value in
`src/config.py`. Its CI before/after (the snapshot of `T-ST-2` and the table tool) and its loss rule are as in
§11.7.3 and §11.7.6. Its evidence gate reads the report of M4a.

**M4, pre-registered. It is the orchestrator's merge condition, not a verifier check.** All runs with the same
`set_version` and `cases_sha256`.

M4a, `statistical_arms` on `origin/main` after `T-ST-3b` and `T-ST-7`:

1. `calibration_equal_today` is true for the real and the generated upload in `statistical_narrow` and in
   `statistical_off`.
2. R08, R09 and R10 pass in all three arms.
3. `statistical_narrow` has status `ok`, gains R05, R06 and R07 and loses nothing.
4. For Eugene and `T-ST-4`, not a gate for `T-ST-3`: what `statistical_off` gains and loses.

If 1 fails, the screen does not reproduce today's weeks: `T-ST-3` stays blocked and the differing bindings go
to an architect pass. If 1 holds and 2 or 3 fails, the loss has a route outside the calibration: an architect
pass, nothing is tuned. The report is committed as `tests/research/results/control_set_statistical_arms.json`.

M4b, `run_all` on `origin/main` and on the branch of `T-ST-3`: R05, R06 and R07 pass on the branch; no case
that passes on `main` fails on the branch. Otherwise the PR stays open for Eugene.

**Expected, as reasoning and not as a target.** With equal weeks every site detector learns equal parameters,
so the arms can differ from `today` only by `statistical` episodes. The narrow arm should then give what the
filter of 2026-12-24 gave (12 of 23 on `f58d1fbb`, set v2; `main` and the set have moved since).

**`T-ST-4`.** Not edited beyond one note. Its mechanism (`LEGACY_ROLLING_Z_ENABLED['batch'] = False`) would
stop the scoring and so the screen, and lose R08 and R09 again; with the allow-list the same end is the empty
tuple, which keeps the screen. It needs an architect pass before any dispatch, with Eugene's words as before.

**Limits.**

- Nothing is measured by the architect. That the screen rows equal today's `statistical` rows is read in the
  code; `T-ST-3b` tests it and M4a measures the weeks.
- Rows written before `T-ST-3b` block through condition (b), rows after it through (b) and (e). A scope whose
  old `statistical` rows are deleted by hand loses their weeks' block; no code path that deletes them was
  found (Grep of `delete(AnomalyEpisodeRecord` in `src/`: `regime_apply.py:154` only, by detector and id).
- A re-upload chunked differently can give other onsets and so extra screen rows, as it gives extra
  `anomaly_episodes` rows today.
- With LSTM alerts on (not the product state since B9) a merged row carries another detector label and today's
  spans can be cut differently; the blocked weeks are still the same, by the argument above.
- The migration is additive and must be applied before the new code reads the table; the deploy order is the
  one every earlier migration relied on and was not checked here.
- After `T-ST-3` a pipe, deficit or canopy hit is in no response, no episode and no stored score; it still
  costs its scoring time and still blocks its week. The reader of a calibration view cannot see why a week is
  out: the screen rows are not shown anywhere.
- Three cases cannot prove a calibration rule (§11.7.7). The screen keeps today's result; it does not rate it.

**Scope amendment of 2026-12-25 (`T-ST-3b` only; no design change).** Goal: the orchestrator's brief
`analysis/detection-refactor/t-st-3b-scope-brief-2026-12-25.md`. The worker stopped, correctly: both upload
paths now call `finalize_scores_with_screen`, so the name `finalize_scores` leaves
`src.api.services.cold_run_upload`, and two tests outside the task's scope patch exactly that name to capture
the stuck carry after the flush (`tests/api/test_episode_grouping.py:116`,
`tests/api/test_stuck_fault_upload.py:163`).

| Option | For | Against |
|---|---|---|
| **A. The two test files join `files_scope`; their helpers patch the new name and assert that the capture fired (chosen)** | The tests keep observing the real call. A patch that never fires now fails instead of falling back to an empty `StuckCarry()`, which the helpers allowed until now. One task, one PR: `main` is never red between two merges | The backend worker edits two files under `tests/`. `CLAUDE.md` allows the tests of a task's own change when `files_scope` lists them |
| B. Keep `finalize_scores` imported in `cold_run_upload` | No test edit | The patch applies and is never called: the capture is dead and the carry assertions run on an empty carry. A silent weakening |
| C. A separate qa-engineer task for the two files | Owner by the table | It cannot pass before `T-ST-3b` and `T-ST-3b` cannot pass before it |

The edit is limited to the two `_run_fixture_through_upload` helpers and their import blocks: wrap
`finalize_scores_with_screen`, return its result unchanged, read the carry from the third value as before,
count the calls and assert the count. No test function and no expected value changes.

Every test patch of a name in the modules `T-ST-3b` edits was listed by Grep and is in the task's spec; none
but the two above breaks. One harness is sensitive to how the screen is built:
`tests/api/_episode_view_fixtures.py:151` requires exactly one call of
`upload_portions.group_alerts_into_episodes` per upload, so the screen's grouping call stays in
`calibration_screen.py`, as the task already says. That file is not in scope; a failure there is a build
error, not a reason to move the test.

Not verified (no shell): that the stream state of both fixtures carries a stuck state after the flush; the
worker measures it and the helper asserts a non-empty carry only where that holds.

**Test amendment of 2026-12-25 (`T-ST-3` only; no design change).** Goal: the orchestrator's brief
`analysis/detection-refactor/t-st-3-tests-brief-2026-12-25.md`. The first run of `T-ST-3` was blocked,
correctly. The change itself held (before/after table: gained R05 to R07, lost 0), but 27 tests failed in six
files (the worker's measurement), one of them outside the task's scope. Cause: fixture A
(`tests/fixtures/native_dec_stuck_fault.csv`) has rolling-z rows only on `measured_pipe_1_temp`,
`measured_pipe_2_temp`, `measured_hd` and `measured_plant_temp`, none on `temperature` or `humidity`. Many
tests use it as "an upload with rolling-z rows and rule episodes besides `stuck_fault`"; with the allow-list
at the two air columns it has neither. The task's earlier rule (re-point the event to an air column) cannot
be built on that fixture.

| Option | For | Against |
|---|---|---|
| **A. The mechanism tests set `ROLLING_Z_ALERT_COLUMNS = None` through one test helper, in the same task; new tests at the product default where a generated base gives air-column rows (chosen)** | The tests test what they tested before, on the same fixture, with the same numbers: the allow-list is a product switch and `None` is the behaviour before `T-ST-3`. One helper, so one grep lists every test on the `None` path. One task, one PR: `main` is never red between two merges | These tests no longer run at the product value. A defect that shows only with a narrowed list is theirs to miss; the new tests and the snapshot cover that path, on fewer situations |
| B. Change fixture A, or point the tests at a new fixture with air-column events | Tests at the product value | Fixture A is the pinned reference of the stuck work (golden labels, pinned counts 75/0/75, the pipe-1 episode of 2026-12-16). Every moved number would be a new expectation written to fit the change |
| C. Move the expectations to "no statistical row" | Small diff | The tests become vacuous: chunk invariance of an empty set, a recovery tag on no episode. A silent weakening |
| D. A qa-engineer task for the tests, before or after | Owner by the table | Before: nothing fails yet, and a pin of `None` on a value that is `None` proves nothing. After: `T-ST-3` cannot pass its gate. `CLAUDE.md` allows the tests of a task's own change in its `files_scope` |
| E. One pin for the whole test session (`conftest.py`) | No per-file edit | Every upload test would leave the product value without saying so, the new default would be tested nowhere by accident, and the next reader could not tell which path a test is on |

**What pins what after `T-ST-3`.**

- The mechanism tests (chunk invariance, baseline exclusion, recovery tag, grouping, routing of stuck rows,
  episode persistence, the explanation offer) pin the **`None` path**. Each enters
  `tests/_rolling_z_alert_list.every_scored_column_alerts()` around the upload it reads.
- The **production value** is pinned by `tests/parity/test_upload_statistical_snapshot.py` (nine generated
  situations through the upload path), by `test_default_allows_the_two_air_columns_only`
  (`tests/models/test_rolling_z_alert_columns.py`) and by the acceptance of `T-ST-3` (the value printed from
  `src.config`, the before/after table, two mutation checks on the value).
- Three new tests run a mechanism at the production value on air-column rows: chunk and async invariance of
  the hit set and episode grouping on the generated case `humidity_step`, and the routing of stuck rows
  beside a non-empty statistical temperature list. The recovery tag and exact-column attribution get no new
  test: `tests/api/test_recovery_tag_window.py` and `tests/api/test_collision_coverage.py` already run them on
  `temperature` with hand-written rows and do not depend on the list.
- One existing expectation moves because it states the product default itself:
  `tests/research/control_set/test_statistical_arms.py::test_today_arm_sets_nothing` (a child process; the arm
  `today` now equals the arm `statistical_narrow`).

The pin has to be active when the upload runs, not when the assertion runs: several classes upload in an
autouse fixture and several modules cache responses. The task gives the rule per file and proves it by a
mutation: with the helper made to set nothing, the six files fail again and the new tests still pass.

**Files.** Measured in the first run: `tests/workers/test_stat_chunk_invariance.py`,
`tests/workers/test_baseline_exclusion.py`, `tests/api/test_recovery_tag_fixture_a.py`,
`tests/api/test_fixture_a_chunk_invariance.py`, `tests/api/test_episode_grouping.py`,
`tests/api/test_stuck_fault_upload.py`. Found by reading, not run: `tests/models/test_episode_span_contract.py`,
`tests/api/test_a8_fault_type_column.py` (through the harness `tests/api/_episode_view_fixtures.py`),
`tests/api/test_anomaly_episode_persistence.py`, `tests/api/test_upload_episode_persistence.py`,
`tests/api/test_site_detection_enqueue.py`, `tests/api/llm/test_f1_site_detector_alerts_e2e.py`,
`tests/api/llm/test_explain_enqueue_upload_sites.py`, `tests/research/control_set/ai_check/test_cards.py`,
`tests/research/control_set/test_statistical_arms.py`, `tests/research/control_set/test_leave_one_out.py`.
The second group fails for one reason: `persist_upload_episodes` does not store `stuck_fault`, so after the
narrowing fixture A stores no rule episode of its own. The worker measures the whole set first with one
command and pins only what fails or is vacuous.

**A product fact this makes visible (not new; it follows from §11.7.2).** An upload like fixture A (a frozen
humidity sensor, rolling-z rows on pipes, deficit and canopy only) stores no rule episode of its own after
`T-ST-3` and so offers none for an AI explanation, apart from linked site alerts. For the PR text.

Not verified (no shell): every failure outside the six measured files; pytest's order of a module-level and a
class-level autouse fixture (the mutation settles it); that the two generated situations give enough
air-column rows for the new tests; whether `test_leave_one_out.py` fails at all (a child process that cannot
be pinned: the task gives it an input with an air-column episode instead, assertions unchanged).

### 11.8 Behaviour change 2: ranking after the rolling-z narrowing; the choice is `setpoint_not_reached`, shadow, probe first (2026-12-25)

Goal: the orchestrator's brief `analysis/detection-refactor/next-change-brief-2026-12-25.md`. Decision source: the
orchestrator, on Eugene's standing rules (no real situation or true alarm lost; one behaviour change per PR;
before/after on the control set; production flags and alerting untouched; a held item stays held). **No item of §9
is marked decided by this section.** It ranks, chooses one change, and plans a probe and one build task that
cannot start before the probe's reading.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: the brief; `tests/research/control_set/cases.json`, `score.py`, `types.json` (all),
`episodes.py:1-330`, `stuck_probe.py:421-490` and its function list; `src/models/stuck_fault_detector.py:916-1171`;
`src/models/site_detection/stuck_tolerant.py:1-175`, `:566-590`, `:886-1015` and its function list;
`src/models/site_detection/registry.py`, `contracts.py` (all); `src/api/services/site_detection_runner.py:586-630`
and Grep lines; `src/config.py:1127-1168`, `:2832-2836`, `:2972-3031`, `:3155-3228`;
`src/vendors/channel_roles.py:78` (Grep); `web/features/anomalies/components/DetectorEpisodeCard.tsx:8-57`.
**Not read:** the score file of the run in the brief (its figures are the brief's), the noise and spike stages,
`pair_checks.py` and `residual_rule.py` beyond their function lists, `selection.py`, `site_detection_data.py`
(read in earlier passes), any of the 25 test files that name the registry or the alerting switch.

#### 11.8.1 What the eleven failing cases are made of

State from the brief (Mac, `main` `aa7f0d92`, set v3): 12 of 23 pass. Each row below is the brief's count joined
with what the code and the scoring rule say.

| Case | Expects | Found (brief) | What decides it (read) | Ours to change now? |
|---|---|---|---|---|
| R01 humidity 100 % for a month | exactly 1, any type, on `humidity`; start within 6 h, end within 1 h (`cases.json:26-40`) | 20: `stuck_fault` 17, `stuck_tolerant` 2, `noise` 1 | **Finding F1** below | Yes, but three sources must go to one |
| R02 cold weeks | exactly 1, any type, on `temperature` | 49: `pair_air_canopy` 43, `stuck_tolerant` 5, `statistical` 1 | 43 of 49 pieces are the pair check | **No**: the pair check is Eugene's |
| R03 steady plant-air offset | 0 of `pair_air_canopy` | 4 | the pair check alone | No: Eugene's |
| R04 humidity step 100 to 30 | exactly 1, start within 0.5 h | 1 `stuck_fault`, start out of tolerance | Its one match is a piece of the saturation freeze (F1), not a detection of the step. No detector of a humidity step exists (§3.1 row 4). The `statistical` piece it had before PR 444 is gone, so that piece was on `measured_hd` (inference from the two counts, not read) | Not in one change: a new humidity `level_shift` and F1 |
| R11 normal winter week | 0, any type, six channels | 19: `stuck_tolerant` 11, `pair_air_canopy` 7, `spike_mad` 1 | Three sources | No single change: 7 are the pair check |
| R12 normal spring week | 0 | 5: `stuck_tolerant` 4, `pair_air_canopy` 1 | Two sources | No single change: 1 is the pair check |
| R13 normal summer week | 0 | 1 `noise` | The channel and the cause are not readable in code | Probe needed; any fix on one episode is tuning |
| R14 setpoint flat, air far below | exactly 1 of type `setpoint_not_reached` on `temperature`; start and end within 48 h; none on the setpoint channel alone (`cases.json:674-691`) | 0 | **Finding F4** below | **Yes, additive** |
| G06 humidity offset, G08 light drops | 1+ | 0 | Types §3.3 says are not detected (one humidity probe; lost relation) | No: a label question for Eugene, not a detector |
| G09 humidity freeze with jitter, week 35 | 1+ of the stuck types | 0 | The rest-level rule clears it (ADR-102 section 10) | Held with the humidity rest work |

**F1. The 17 `stuck_fault` pieces of R01 are the exact rule doing what it is written to do.**
`WallclockStuckDetector` opens a freeze at a value, extends it while the next reading is within the channel's
epsilon (0.01 for humidity, `config.py:1151-1156`), reports it once after 6 h and 12 samples (`:1141-1146`;
`stuck_fault_detector.py:1150-1171`), and **any one reading outside the epsilon closes it and opens a new one**
(`:1034-1085`). It has no rest state: 100.00 % is a frozen sensor to it. So a month at saturation with a few
other readings in it is one alert per stretch of 6 h or more. `stuck_tolerant` leaves the same month alone
(`"always": True`, `stuck_tolerant.py:57-60`; `config.py:3193`). The two rules give opposite answers on the
limit, and neither gives the one a grower needs (§3.1 row 11, R7). The 2 `stuck_tolerant` and the 1 `noise`
piece of R01 are not explained by this reading.

**F2. The control set counts shadow episodes.** Every `site_detector_episodes` row is read, in either mode
(`episodes.py:224-230`). So item 3 of Eugene's list ("hide `pair_air_canopy` alerts") changes what the grower
is told and **does not change R02, R03, R11 or R12 in the score**. Whoever puts item 3 to Eugene should say so:
either the score keeps counting what the product stores, or the set learns to ignore shadow rows, and that is a
change of the measure (ADR-102), not of a detector.

**F3. The orchestrator's guess, checked.** (a) R02 as "one situation in 49 pieces": true, but 43 are the pair
check; merging or typing the rest leaves 44. (b) `stuck_tolerant` noise in normal weeks (R11 11, R12 4): real,
but removing all 15 flips neither case while the pair check's 7 and 1 and one `spike_mad` stand. Gain today: 0
cases. (c) R01: confirmed as the largest count with a cause read in code (F1), and it needs a chain, §11.8.6.

**F4. R14 has no detector on the upload path, and everything a detector needs is already there.**

- The setpoint rules are off for upload (`LEGACY_SETPOINT_RULE_ENABLED["batch"] = False`, `config.py:2832-2836`),
  and where they are on they need a climate context no path sends (§8.2).
- The channel has an inventory role: `calculated_heating_temp` is (`setpoint`, `heating_temperature_setpoint`)
  (`channel_roles.py:78`). `stuck_tolerant` already finds the air and the setpoint by role for its heating rest
  and calls the air "below the setpoint" by more than the air channel's clean noise floor
  (`stuck_tolerant.py:894-940`, `:994-1003`; `config.py:3221-3224`).
- A new kind is one file and one registry line (`registry.py:1-23`); the runner reads kinds by attribute, not
  by id (`site_detection_runner.py:255-308`, `:337-343`); a kind whose switch is `False` writes shadow episodes
  only (`config.py:3005-3023`). The web card names an unknown id by its words (`DetectorEpisodeCard.tsx:35-39`).
- The score counts for R14 only a source that `types.json` maps to `setpoint_not_reached`; no source is mapped
  to it today (`types.json:76-85`). One mapping line is needed.
- **An added episode on `temperature` cannot fail a case that passes today.** The 12 passing cases are `1+`
  cases (R08 to R10, G01 to G05, G07) or count `statistical` only (R05 to R07) (`cases.json`). It does add one
  to R02's count (49 to 50; R02 is the same cold weeks, seen by its type at last) and would add to R11 to R13
  if the rule fired in a normal week, which the probe reads before anything is built.

#### 11.8.2 Ranking: (control set gain) x (low risk of losing a real case)

Gain is in cases that change to pass. "Cause known" means read in code, not guessed.

| Rank | Change | Item of Eugene's eight | Gain | What it could lose or hide | Cause known? | Size |
|---|---|---|---|---|---|---|
| **1** | **A shadow kind `setpoint_not_reached` on the air channel** | 8 (half) | **R14, +1**, if the probe's reading holds | **Nothing: it removes and changes no episode.** It adds shadow episodes | Yes (F4). The rule's behaviour on the real year is not: probe first | probe + 1 build PR |
| 2 | Humidity at its limit: `pinned_at_limit` (additive, shadow), then the exact rule leaves the limit alone, then the two other sources yield | 4, part of 2 | R01, +1, only after the **third** PR; 0 after the first two | Step 2 removes the only thing that reports a probe truly stuck at 100.00 % today; R04 loses its one (wrong) match. Must come after step 1 | F1 yes; the 2 + 1 other pieces, the gaps inside the month and the longest clean rest at the limit: no | probe + 3 PRs |
| 3 | The `noise` episode of R13 | 22 | R13, +1 | `noise` carries generated cases (G03; the step of G04 by §3.1 row 4). A change fitted to one episode is tuning on the set | No | probe, then unknown |
| 4 | `stuck_tolerant` noise in normal weeks | 2, 3 of §9 | **0** today (F3) | R08 to R10 rest on the same detector (§11.7.7 to §11.7.9) | No (which channels, which rests) | probe, then unknown |
| 5 | A humidity `level_shift` for R04 | 8 (other half) | 0 until rank 2 is done | Nothing (additive) | Yes: no detector | new detector |
| 6 | Live risk rules off; LSTM shadow only | 6, 7 | 0: the set scores the upload path (§11.5.1) | As §8.4 C11, §9 item 6 | Yes | small, but invisible to the set |
| – | Hide `pair_air_canopy` | 3 | Eugene's. 0 in the score as it counts today (F2) | 41 true episodes by our rules | | |
| – | Deficit checks | 5 | held (§11.5.7) | | | |

#### 11.8.3 Decision: rank 1

| Option | For | Against |
|---|---|---|
| **A. `setpoint_not_reached`, shadow, probe first (chosen)** | The only change that can gain a case in one PR. Additive: the standing rule "nothing lost" holds by construction, so the PR need not wait for Eugene on a loss. It is the type that sees what no limit and no relation can (§9 item 13: weeks of air at 7 to 11 °C). §9 item 13 already recommends "measure on the real file first" | A new kind, not a simplification. One more shadow episode in the list for R02's weeks. Its rule is designed without having seen the year: the probe may say no |
| B. The R01 chain (rank 2) | The largest count; ends a contradiction between two stuck rules | No case gained before the third PR; its second step is a real hide risk; three unknowns need a probe of their own |
| C. Probe both A and B in one Mac run | Saves a round later | Two questions in one task and one reading; the brief asks for one. The next pass plans B's probe (§11.8.7) |
| D. `stuck_tolerant` noise first (the brief's guess) | Many pieces | 0 cases (F3), and the detector that carries R08 to R10 |

Eugene is not asked to decide item 8 or item 13 of §9 by this: the kind is shadow, its switch is `False`, and a
`True` needs a recorded gate (ADR-030 §9). He is **told** that a new kind of episode appears in the stored list.

#### 11.8.4 The rule, fixed before any run (rule D24)

Type 8 is owned by **P**: a margin and a duration (§3.1 row 8). The site's own clean weeks give the margin; one
day gives the duration. No number is typed except the day.

- **Channels.** Air = a usable channel of (`indoor_sensor`, `air_temperature`); setpoint = a usable channel of
  (`setpoint`, `heating_temperature_setpoint`) (`config.py:3221-3224`). The binding is on the **air** channel;
  the setpoint is a context channel (`Bound.context_channels`). So the episode's subject is the air (R5: a
  setpoint is never a subject; R14 expects none on the setpoint channel), and a clean week is judged on the air.
  No setpoint channel: inactive with the reason.
- **Statistic.** `deficit(t) = setpoint(t) - air(t)` where both are finite. `deficit24(t)` = its mean over the
  trailing 24 h `(t - 24 h, t]`, defined when the window holds at least half of the samples the clean cadence
  expects (the "at least half" rule of `stuck_tolerant.py:140-142`). One day, because the setpoint and the sun
  both have a daily cycle: a morning in which the air lags a raised setpoint, or a cold hour, averages out.
- **Calibration, clean weeks only.** `noise` = the air channel's clean noise floor, `max(robust std of first
  differences, smallest step)` (`light_level.noise_floor`; the margin of the heating rest,
  `stuck_tolerant.py:936-937`). `peak` = the largest `deficit24` in the clean weeks, each week by itself.
  `threshold = max(peak, noise)`. Not usable when no clean window is defined.
- **Detection.** A sample is flagged when `deficit24(t) > threshold`. Flagged samples no more than
  `SITE_DETECTOR_EPISODE_GAP_MINUTES` apart are one episode (`budget.merge_runs`). Onset = the first flagged
  sample (up to a day after the shortfall began; causal, nothing is back-dated).
- **Why the budget holds.** By construction no calibration week holds an episode, as with the cap of R7.
- **What it says.** "The air stayed below its heating setpoint, on the average of a day, by more than in any
  clean week." It does not say why (heating failed, undersized, switched off, or a wrong setpoint).

Rejected forms: a fixed margin in °C (a typed number; the built rule gave 25 / 34.4 episodes per clean week,
ADR-014 §8 B7); `residual_rule` on air minus setpoint (two-sided, per hour: a sunny day far above the setpoint
would be a finding); a per-sample margin with the longest clean run as the duration (a house that hovers at its
setpoint is "below by more than noise" once an hour all winter).

#### 11.8.5 Tasks, the Mac run M5 and its reading

| Step | Owner | What | Behaviour |
|---|---|---|---|
| `T-SP-1` | qa-engineer | The probe: rule D24 in test code on the real upload's stored rows, scored against R14, R02, R11, R12, R13; the source mapping in `types.json` | none (tests only) |
| Mac run M5 | a person on Eugene's Mac; free; one real upload | The probe's one command. The counts-only report is committed as `tests/research/results/control_set_setpoint_probe.json` | none |
| `T-SP-2` | ml-engineer | The kind `setpoint_not_reached` with rule D24, registered, switch `False`. **Its STEP 0 reads the committed report and stops unless reading 1 holds** | **new shadow episodes** (upload and timer) |
| Mac run M6 | a person on Eugene's Mac | `run_all` on `origin/main` and on the branch of `T-SP-2`, same `set_version` and `cases_sha256` | none |

**M5, pre-registered.** The report has one verdict word; the first that applies:

| Word | When | Then |
|---|---|---|
| `no_binding` | no air or no setpoint channel by role, or the air binding has no stored calibration weeks | blocked; an architect pass |
| `not_usable` | the threshold cannot be computed on the calibration weeks | architect pass |
| `missed` | no rule episode overlaps R14's window | The per-week peaks say whether a calibration week holds a cold spell. Architect pass; nothing is tuned |
| `pieces` | more than one rule episode in R14's window | The gap counts say how the shortfall is interrupted. Architect pass (a merge rule on that evidence, or Eugene's word on "exactly one") |
| `limits` | exactly one, and its start or end is outside R14's 48 h | The case note says the period limits are not confirmed: Eugene is asked about the label. The rule is not moved toward the label |
| `normal_week` | R14 would pass, and a rule episode overlaps the window of R11, R12 or R13 | The threshold of the calibration weeks does not hold in another season. Architect pass; nothing is built |
| **`go`** | R14 would pass and no rule episode overlaps R11, R12 or R13 | `T-SP-2` is built exactly as §11.8.4. Every rule episode outside R14's window is listed (week, duration band) and shown to Eugene with the PR: each is "air below setpoint as never in a clean week", a candidate real situation, not a gate |

Nothing is built on any word but `go`, and no number of §11.8.4 is changed after the run.

**M6, pre-registered, the orchestrator's merge condition (not a verifier check).** R14 passes on the branch; no
case that passes on `main` fails on the branch; R02's count rises by the episodes on `temperature` in its
window (expected one). Otherwise the PR stays open and nothing is tuned.

#### 11.8.6 What the change could hide, and what it costs

- **It hides nothing**: no existing rule, episode, alert, switch or production variable is touched. Live tick
  code is untouched; the kind runs where every site kind runs (after an upload, on the timer).
- **What it cannot see** (so nobody reads silence as health): a shortfall that also sits in the calibration
  weeks (the first run calibrates on the file that holds the fault, ADR-102 D5; R14's weeks are outside today's
  calibration weeks only because other rows block them, §11.7.9); a shortfall shorter than about a day; a site
  without a setpoint channel; a setpoint that is itself wrong reads as "air below setpoint".
- **It is shadow.** R14's situation is stored and shown as a shadow episode; no grower is alerted. An alert is
  a later gate with Eugene (R10).
- **More episodes in the list.** R02's weeks get one more; R3 (one subject, one period, one episode) is not
  built, so the pair check's pieces stand beside it.
- **A period marked empty or without crop** (ADR-107) may be a house with the heating off on purpose. How the
  runner treats a new kind inside a marked period was not read; `T-SP-2` reports it.
- **Tests that pin the list of kinds.** 25 test files name the registry or the switch (Grep); none was read.
  `T-SP-2` has the three under `tests/models/` in scope and stops and reports on any other.

#### 11.8.7 Next in line: the R01 chain (not planned here)

*Amended 2027-01-02: the grouping of the rows inside one stay is measured offline by §11.19 (rule RG1).*

*Update 2026-12-28: Eugene answered for R01. The probe and step 1 are planned in §11.9; steps 2 and 3 stay
unplanned.*

Order fixed now so that no step loses R01's signal: (1) `pinned_at_limit`, shadow, additive; (2) the exact rule
leaves a rest at the limit alone on upload; (3) the remaining `stuck_tolerant` and `noise` pieces. Its probe
must read, before any of it: the runs at the limit inside R01's month and the gaps between them; the longest
rest at the limit in the clean weeks (the cap of R7); the level and the kind of the 2 `stuck_tolerant` pieces
and the channel of the `noise` piece; and which freeze R04's `stuck_fault` match is.

#### 11.8.8 Limits

- Every count of §11.8.1 is the brief's; the score file was not read. F1 explains why pieces form, not why 17.
- Rule D24 is designed blind. "The air is 7 to 11 °C against 18" is [R]'s and the case title's, not read.
- `threshold` is a maximum over at most 8 weeks: one cold clean day raises it. The per-week peaks of the probe
  show how close other weeks come.
- One case cannot prove a rule. `go` says the rule keeps R14 and is silent in three normal weeks, no more.
- That the pooled clean weeks of a kind bound to the air channel are those of `stuck_tolerant` on the same
  channel is read at `site_detection_runner.py:617-625` (same channels, same call); `stuck_tolerant` has no
  per-season pooled weeks by the earlier reading (§11.7.7). The probe uses that binding's stored weeks.
- The probe's rule and the kind are two implementations until `T-SP-2` lands a test that they agree.
- No score and no test count is briefed.

#### 11.8.9 Amendment of 2026-12-27: M5 reads `pieces`; one episode per run of overlapping day windows (rule D24a); `T-SP-2` re-planned

Goal: the orchestrator's brief `analysis/detection-refactor/r14-pieces-brief-2026-12-27.md`. Decision source:
Eugene, "proceed with R14" (2026-12-27 19:42), and his standing rule (the recommended option, quality first).
This is the architect pass that the word `pieces` calls for (§11.8.5). **Eugene has not agreed to relabel R14;
nothing here changes a case, a label or a count expectation.**

Plan only. The architect has no shell: nothing was run. Read for this pass: the brief; §11.8.1 to §11.8.8;
`tests/research/control_set/setpoint_probe.py` (all), `score.py:60-170`, `cases.json` (R02, R11 to R14),
`test_setpoint_probe.py:205-255`, `episodes.py:217-228` (Grep), `run_all.py:1-45`;
`src/models/site_detection/budget.py`, `contracts.py`, `registry.py`, `selection.py` (all),
`regime_activity.py:292-470`, `pair_checks.py:300-362`, `site_context.py:332-367`;
`src/api/services/site_detection_runner.py:1-40`, `:296-343`, `:905-1225`, `site_detection_timer.py:96-131`,
`site_detector_store.py:220-286`, `cold_run_upload.py:452-471`; `src/config.py:2980-3027` and the four lookback
constants (`:3036`, `:3051`, `:3123`, `:3159`); `tests/models/test_site_detection_contracts.py:41-50`,
`test_site_detection_switch.py:72-83`, `test_site_detection_kill_switch.py:128-162`.
**Not read:** the M5 report file. **It is not in this checkout**
(`tests/research/results/control_set_setpoint_probe.json` does not exist), so every M5 figure below is the
brief's. The architect cannot write under `tests/`, and the brief's text cannot rebuild the file (two of its
figures are rounded, the hash is cut): task `T-SP-1c` commits the file as it was written on the Mac.

**M5 as briefed** (`main` `4736e917`, set v3): verdict `pieces`; R14 fail, reason `count`, 6 rule episodes
matched; R02 window 6; R11 = R12 = R13 = 0; air `temperature`, setpoint `calculated_heating_temp`, usable,
coverage 100; 7 rule episodes in all, one outside R14 (week 0, under 1 day); gaps between flagged samples inside
R14's period: 4 of 60 to 360 min, none shorter, none longer; calibration weeks 32 to 36, 38, 40, 44, each with
peak 0; flagged samples in weeks 45 to 51 (about 900 to 2016 a week), none in week 52.

**What the counts say (deduced from the report's own definitions, not measured again).**

- *F5. The threshold is the air sensor's noise floor.* `peak_percent` is `floor(100 * week peak / threshold)`,
  not below 0 (`setpoint_probe.py:444-447`), and `threshold = max(peak, noise)` (`:198`). If the largest clean
  peak were the threshold, one calibration week would read 100. All eight read 0, so in every calibration week
  the day-mean of the air stayed at or above the setpoint, and the rule as calibrated says "the air's day mean
  is below the setpoint's by more than sensor noise". The margin was learned in weeks where heating demand is
  never missed, not in a winter. It still held in the winter week R11 (0 episodes).
- *F6. Four of the five splits are gaps of one to six hours; the fifth is not in the report.* Six pieces have
  five splits. `gaps_in_period` counts a gap only when both ends lie inside `expected.period`
  (`setpoint_probe.py:430-441`), and a run splits at 60 min or more (`budget.py:25-44`). Four counted gaps of 60
  to 360 min are four splits. The fifth split has an end outside the period (R14's window is the period plus
  48 h on each side, `score.py:68-72`); its length is unknown.
- *F7. What the gaps are is not known.* A gap between consecutive flagged samples is either samples that were
  not flagged or samples that are missing: the report cannot tell them apart. With a threshold at the noise
  floor and the air "7 to 11 °C against 18" ([R]'s words, not read), an unflagged hour inside the shortfall is
  less likely than a missing one. Not measured; the rule below does not depend on which it is.
- *F8. The week-0 episode starts in the file's first week*, where the trailing window is shorter than a day by
  construction (a week or file frame starts with no history; `deficit24` is defined from half a day,
  `setpoint_probe.py:159-167`). Whether that is its cause is not measured. `T-SP-1b` adds one boolean that says
  it. The half-day rule is **not** changed: it is a number of §11.8.4, fixed before the run.

**Decision 1: rule D24a. Flagged samples less than one window apart are one episode.** Everything of §11.8.4
stays. One sentence changes: the merge gap is the rule's own 24 h window instead of
`SITE_DETECTOR_EPISODE_GAP_MINUTES` (`budget.merge_runs(flagged, 24 h in minutes)`; "less than" is
`merge_runs`'s own comparison).

Why this and no other gap: `deficit24(t2)` is the mean over `(t2 - 24 h, t2]`. A flagged sample `t1` lies in
that window exactly when `t2 - t1 < 24 h`. Two flagged samples less than a day apart are therefore judged on
partly the same readings: they are not two findings. An episode ends only when a whole window passes with no
flagged sample. The 60 min gap belongs to detectors that judge a sample or an hour; this one judges a day, at
its start (onset up to a day late, §11.8.4) and now at its end and inside.

| Option | For | Against |
|---|---|---|
| **A. Merge gap = the rule's window (chosen)** | No new number: the day is the one number D24 already types. Does not read R14's label, period or count. Follows from the statistic, so it holds for any site and cadence. Merging joins flagged samples and never makes one | Chosen after M5 showed gaps under six hours, so it is not blind: M6 is its only test, on one case. A shortfall that truly stops for less than a day and resumes is one episode |
| B. Gap from the clean weeks' own sampling gaps (the longest gap between air samples in a clean week) | A site number, not typed | Clean weeks are chosen for coverage (`SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE`), so their longest gap may be one cadence step, and the rule would then merge nothing. It also assumes the gaps are missing data (F7) |
| C. One episode per run of calendar days whose day mean is below | Easy to say | Needs a day boundary and a time zone (two conventions); the same result as A at a coarser grain |
| D. A typed gap of six hours | Fits the four counted gaps | A number read off R14's own gaps: tuning on the label |
| E. Raise `SITE_DETECTOR_EPISODE_GAP_MINUTES` | One constant | Changes every site kind; a typed number |
| F. Keep the pieces and expect "1+" for R14 | No rule change | A relabel. Eugene has not agreed |

**How D24a acts elsewhere (by construction, from M5's counts).**

- *R11, R12, R13.* Merging creates no flagged sample. An episode covers time without flagged samples only
  between two flagged samples less than 24 h apart. Each normal week has no flagged sample and is seven days
  long, so no episode can start in it, end in it or bridge it. They stay 0.
- *Calibration weeks.* The same argument: M5 shows no flagged sample in any of them, and no gap under 24 h can
  span a week. "No calibration week holds an episode" (§11.8.4) still holds. A flagged sample in the first day
  of a calibration week (the whole-file frame carries history that the week's own frame lacks) was possible
  under D24 and stays possible; M5 shows none.
- *R14.* The four counted gaps (60 to 360 min) close. The fifth split closes only if it is under 24 h (F6). So
  one or two episodes; M6 says which.
- *R02* (same weeks, any type): its count rises by the kind's episodes in its window, as §11.8.5 said.
- *Week 0.* Unchanged: one short episode; no other flagged sample is within a day of it (7 = 6 + 1).

**Decision 2: `T-SP-2` is built before a `go`, and merged only on M6.** §11.8.5 said nothing is built on any
word but `go`. Eugene's "proceed" and this pass replace that sentence for the build; the merge keeps its gate.
Rejected: a second probe run on the Mac before the build (the amended probe on `main`, then the build, then
M6). It costs one more round with a person at Eugene's Mac and protects only against building a shadow,
additive kind that M6 then holds back, which the merge condition already does. M6 runs the amended probe and
the score in one session.

**Decision 3: on the timer path the kind continues its stored episode (finding F9).** The store keys an episode
by its onset (`site_detector_store.py:233`). A timer run covers `[mark - lookback, newest]`
(`site_detection_timer.py:111-127`), so a shortfall that lasts weeks gets a new onset, and a new row, on every
run. The control set scores uploads only and cannot see this. The runner already has the remedy (ADR-107 D7,
ADR-109 D7/D8; `site_detection_runner.py:919-984`, `:1032-1042`): a kind with `continues_episodes = True` and
`episode_gap_hours` takes the stored onset when it starts within that gap of the stored row. The kind sets
`episode_gap_hours` to the same window and offers `continued_from` so the duration counts from the stored onset
(the pattern of `regime_activity.py:445-468`). This replaces "do not set `continues_episodes`" in the first
plan of `T-SP-2`. Limit taken over with the mechanism: for a row left ongoing the reference is `updated_at`
(wall clock), so a later upload of old data can be joined to it across a long data gap.

**Decision 4: the kind's lookback must not widen the frame of the other kinds (finding F10, task `T-SP-2a`).**
The runner loads one frame for all kinds from `span_start - max(lookback_hours)` (`:1135-1153`). Today that
maximum is 12 h (`stuck_tolerant`, `config.py:3159`; the pair checks 6 h, `:3123`; the empty-house kind 2 h,
`:3051`). A kind that needs a day of history would hand every other kind a longer frame on each timer run and
on each upload with stored rows before it; their onsets can move and write new rows. The first plan of `T-SP-2`
(`lookback_hours = 24.0`) called itself additive and was not, off the control set's fresh database.

| Option | For | Against |
|---|---|---|
| **A. A class attribute `private_lookback = True`: such a kind's lookback loads more rows but the other kinds get the frame cut at their own shared maximum (chosen)** | With no such kind the runner does exactly what it does today, so `T-SP-2a` changes no behaviour and can be verified alone. `T-SP-2` is then additive on every path | A second owner (backend-engineer) and one more task before `T-SP-2` |
| B. Accept the wider frame and tell Eugene | No runner change | A second, unmeasured behaviour change in the same PR, on kinds that alert (`stuck_tolerant`, `pair_air_canopy`) |
| C. Give the kind a lookback of 12 h | No runner change | The statistic is a day mean; a half-day window at every run's head judges nights alone |
| D. Cut every kind's frame at its own lookback | Simplest rule | Changes today's frames of the pair checks and the empty-house kind |

The kind's lookback is two windows (48 h): one so that the statistic is complete at `span_start`, one so that a
flagged sample one merge gap before `span_start` is seen with a complete statistic. Derived, not typed.

**Tasks.**

| Step | Owner | What | Behaviour |
|---|---|---|---|
| `T-SP-1b` | qa-engineer | The probe follows D24a; its report says which rule it ran, re-measures the count at the 60 min gap, counts the gaps over R14's whole window, and lists every rule episode (week, length band, three booleans) | none (tests only) |
| `T-SP-1c` | qa-engineer | The M5 report file, as written on the Mac, committed unchanged; the orchestrator supplies it | none |
| `T-SP-2a` | backend-engineer | `private_lookback` in the runner (Decision 4) | none: no kind declares it |
| `T-SP-2` | ml-engineer | The kind `setpoint_not_reached`, rule D24a, shadow, switch `False`, with Decisions 3 and 4. **STEP 0 reads the committed M5 report** and stops unless it shows what this section rests on: verdict `pieces`, the case hash of `origin/main`, usable, no rule episode in R11 to R13, no counted gap of 360 min or more, no flagged sample in a calibration week | **new shadow episodes** (upload and timer) |
| Mac run M6 | a person on Eugene's Mac; free | Below | none |

`T-SP-1b`, `T-SP-1c` and `T-SP-2a` do not depend on each other. `T-SP-2` needs all three merged.

**M6, pre-registered: the orchestrator's merge condition for the PR of `T-SP-2` (not a verifier check).** One
session, same tenant file, three commands: (1) on the branch of `T-SP-2`, the probe
(`python -m tests.research.control_set.setpoint_probe --out-dir <dir>`); (2) `run_all` on `origin/main`;
(3) `run_all` on the branch (`--no-switch-arms` is enough: the reading uses the score only). Read in this
order; the first line that applies decides:

| What M6 shows | Then |
|---|---|
| `set_version` or `cases_sha256` differ between the runs, or the probe's count at the 60 min gap differs from M5's | The runs are not comparable. The difference is reported; nothing is read further and nothing is tuned |
| Probe `pieces` | A whole day without a flagged sample lies inside R14's window: by the rule's own grain the shortfall stopped and came back. The PR stays open. Eugene's word on "exactly one" (the pieces and the gap bands are put to him). No gap is widened |
| Probe `limits` | The one episode starts or ends outside R14's 48 h. The case note says the period limits are not confirmed: Eugene is asked about the label. The rule is not moved |
| Probe `missed`, `normal_week`, `not_usable` or `no_binding` | Merging cannot produce these from M5's data: the data or the code differs. Stop; an architect pass |
| Probe `go`, and on the branch R14 fails, or its `setpoint_not_reached` count differs from the probe's | The kind and the probe disagree on the real file. Not a merge; back to the architect with both counts |
| Probe `go`, R14 passes on the branch, and a case that passes on `main` fails on the branch, or R11, R12 or R13 gains an episode | Not additive on the real file. The PR stays open; an architect pass |
| Probe `go`, R14 passes on the branch, no case lost, R11 to R13 unchanged, R02's count up by the probe's `windows.R02` | The PR goes to Eugene for the merge, with the episode list below as M6 measured it |

**No number or definition of D24a changes after M6, on any line.**

**Every rule episode Eugene is shown.** Each is "the air stayed below its heating setpoint, on a day's average,
by more than in any clean week": a candidate real situation, shadow, no alert.

| # | Where (week of the file) | Length | Under D24 (M5, measured) | Under D24a (expected from M5's counts; M6 measures) |
|---|---|---|---|---|
| 1 to 6 | weeks 45 to 51, all overlap R14's window | not in the report per piece | six pieces | one episode if the fifth split is under a day, else two |
| 7 | week 0 | under 1 day | one episode, outside R14 | the same one. It starts in the file's first week (F8) |

With the list Eugene is told: F5 (the margin is the sensor's noise, learned in weeks without heating demand);
the kind is shadow and its switch is `False`; the limits of §11.8.6; and Decision 3's limit.

**Limits of this amendment.**

- Every M5 figure is the brief's; the report file was not read. `T-SP-2`'s STEP 0 reads the committed file and
  reports any difference from the figures above; a difference outside the six gate conditions is reported, not
  a stop.
- F5 to F8 are deductions from counts. F7 is a likelihood, not a finding.
- D24a was chosen after M5. It types no number and reads no label, but it is not a blind rule any more.
- One case cannot prove a rule (§11.8.8). `go` on M6 says R14 is one episode within its limits and three normal
  weeks are silent.
- Not verified (no shell): that an upload is one run over the whole file (`cold_run_upload.py:469-471` read
  only); which of the 44 test files that name the registry or the switch fail with a sixth kind (Grep count,
  three read); whether `switches.py` of the control set needs an arm for the new kind; that `_continue_stored`
  behaves as read for a kind without site context; the present maximum lookback beyond the four constants read.
- No score and no test count is briefed.

### 11.9 Behaviour change 3: humidity pinned at 100 % is ONE episode that says "sensor probably faulty" (R01 chain, step 1; 2026-12-28)

Goal: the orchestrator's brief `analysis/detection-refactor/r01-pinned-brief-2026-12-28.md`. **Decision source:
Eugene, 2026-12-28 11:19, typed «так»** to: a month of 100 % RH is a probable SENSOR FAULT; it must show as ONE
episode that says the humidity sensor is probably faulty; it must not be treated as normal saturation. This
lifts "not planned here" of §11.8.7 for R01. **It covers R01 only.** Hiding `pair_air_canopy`, `T-ST-4`,
`T-PV-4b` and `T-PV-4c` stay unanswered and are not touched. It decides item 20 of §9 as far as the meaning and
the wording of type 11 go; it is not a recorded go for an alert switch (§11.9.6 asks).

This section amends two sentences written before his answer:

- §3.1 row 11 said the episode "does not say whether the air or the probe is the cause". From now on it says
  **the humidity sensor is probably faulty**. "Probably" stays: the rule sees a duration, not a cause.
- §6 R7 said that past the cap an excuse "stops applying" and the episode is type 11. That stays; this section
  fixes how the cap is measured (rule D25).

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: the brief; §3.1, §3.2, §6, §9, §11.8 (all); `src/config.py:1127-1168`, `:2630-2646`,
`:2783-2799`, `:2970-3025`, `:3150-3237`; `src/models/site_detection/stuck_tolerant.py` (`:1-670`, `:660-880`,
`:1020-1413`), `setpoint_check.py`, `registry.py`, `contracts.py`, `budget.py`, `selection.py`, `light_level.py`
(all), `regime_activity.py:300-340`; `src/models/stuck_fault_detector.py:900-1171`;
`src/models/scoring/stream_stages.py:236-345`, `:590-759`; `src/models/setpoint_scada_detector.py:286-400`;
`src/api/services/site_detection_runner.py:250-360`, `:470-510`, `:560-640`, `:905-1075`, `:1128-1202`,
`site_detection_alerts.py:1-130`, `:150-350`, `site_detection_data.py:300-378`;
`src/api/routes/site_channels.py:135-200`; `src/db/models.py:1940-2000`;
`web/features/anomalies/components/DetectorEpisodeCard.tsx:1-80`; `tests/research/control_set/cases.json`
(R01, R02, R04), `types.json`, `score.py:50-170`, `schema.py:14-43`, `episodes.py:1-260`, `:440-562`,
`setpoint_probe.py` (all), `stuck_probe.py:280-315`, `:421-490`, `test_schema.py:455-490`;
`tests/research/results/control_set_score.json:1-120` (set version 2: R01 there is 20 pieces, the same split
as the brief of §11.8.1). Grep over `src/` for the limit rest, saturation, the two stuck rules and the flatline.
**Not read:** the noise stage beyond `noise_detector.py:1-130`; the spike stage; `window_stages.py`;
`episode_grouper.py`; the live tick; the LLM evidence pack, the prompts and the knowledge base (they may still
describe 100 % as saturation); any test file other than the lines named above.

#### 11.9.1 Answer 1: is a long constant 100 % visible as a probable fault today?

**On upload it is visible, in pieces, and from one source only: the exact rule `stuck_fault`**
(`WallclockStuckDetector`). On the timer and on live nothing reports it as a long stay. In detail:

| # | Place | What it does with humidity at its limit | Hides the month? |
|---|---|---|---|
| 1 | `src/config.py:3195` `SITE_LIMIT_REST_WITHOUT_EXPLANATION = ("relative_humidity", "humidity_deficit")` | Names the two quantities whose limit is "a rest level by itself" | The switch of rows 2 and 3 |
| 2 | `stuck_tolerant.py:835`, `:850-852` (`_limit_rest_spec` adds `"always": True`), `:876` | The stored params carry the excuse | **Yes** |
| 3 | `stuck_tolerant.py:715-716` (`_explained_rest`: every sample explained) and `:337-338` (`_decisions`: a flat window whose median is within `dwell_width` of the limit is cleared like a dwell value) | Clears every flat window at 100 %, by day and by night, **with no bound in time** | **Yes. This is the exemption of R7** |
| 4 | `stuck_tolerant.py:720-751` (ADR-048 D5: the rest is explained when most of its light samples are dark, or the stored humidity band reaches 100) | The older excuse under row 3. No bound in time either | **Yes, also with the tuple of row 1 empty**: a winter month is mostly dark. Emptying the tuple alone would not show R01 |
| 5 | `stuck_tolerant.py:336` (`_near_any(median, dwell_values, dwell_width)`), fed by `:1217-1221` | If the clean weeks rest at 100 % in two or more weeks, 100 is a pooled dwell value and clears without a bound | **Yes, if 100 is a dwell value at this site** (not read from data; the probe says) |
| 6 | `stuck_tolerant.py:341-355` (rest levels per season) | Clears at a season level; **capped** by `max_rest_hours` (`:352-354`), uncapped for params stored before the cap (`:349-351`) | Only through old params. Its cap does not help while rows 3 to 5 clear first |
| 7 | `site_detection_runner.py:1034-1043` with `stuck_tolerant.py:1061-1087` (`assumes_crop`); the same test in `regime_apply.py:136` | A `stuck_tolerant` episode frozen in the limit zone whose onset lies in a period marked empty or no-crop is not written | Only inside a marked period |
| 8 | `site_detection_alerts.py:268-281` | A `stuck_tolerant` episode overlapped by a `stuck_fault` row gets no alert row | No: it drops the duplicate, the exact row stays |
| 9 | `stream_stages.py:321-345`, `:749` | Readings inside a fired freeze are blanked for rolling z | No (and rolling z no longer alerts on humidity, §11.7) |
| 10 | `stuck_fault_detector.py:1021-1085`, `:1150-1171`; `config.py:1141-1160`, `:2642-2646` | **No exemption.** 100.00 is a frozen value like any other: one alert per freeze of 6 h and 12 samples, closed by any reading more than 0.01 away. Upload only | **No. This is what reports it today** |
| 11 | `setpoint_scada_detector.py:364-400` (20-sample flatline), `:290-335` (`humidity_saturation_risk`); `config.py:2638-2641` | Live and API: a 20-sample flatline with no limit exemption in the lines read, and a risk rule that reads RH near 100 % as **real** saturation near the dew point | Live has no long-stay rule at all ("a long freeze is invisible there", the config's own words). The risk rule says the opposite of Eugene's reading; it is item 10 of §9, held |
| 12 | `noise_detector.py`, the spike stage | Not read for a limit exemption beyond the Grep (no hit) | Not known |

So:

- **The truly stuck probe at 100.00 % is reported today by `stuck_fault` alone** (row 10), on upload, as
  `severity: urgent`, one piece per freeze. R01 reads 17 such pieces (§11.8.1 F1). It is visible to the grower:
  `stuck_fault` writes `anomaly_episodes` rows.
- **`stuck_tolerant` never reports it** (rows 2 to 5), whatever its length. Three independent excuses clear it;
  removing any one leaves the other two.
- **What Eugene asked for does not exist**: nothing writes one episode for the month, and nothing says "at the
  limit" or "sensor".
- **Finding F11. The upload clamps before the exact rule.** `oob_clamp_stage` clips the scoring frame to
  `OOB_LIMITS` before `duration_stuck_stage` (`stream_stages.py:744-748`). A probe that reads above 100 % is
  100.00 to the exact rule. The site kinds read stored rows; whether those are clamped was not read. Rule D25
  counts a reading at or beyond the limit as at the limit, so both views agree.
- **Finding F12. The calibration weeks are censored by the exact rule.** A week is clean only when no
  `anomaly_episodes` row of the scope overlaps it (`site_detection_data.py:323-333`, `:354`). Every exact freeze
  of 6 h writes such a row. So today no clean week can hold an unbroken exact stay at 100.00 % of 6 h or more,
  and "the longest healthy rest at the limit in clean weeks" is biased low: nights the site spends at 100 % for
  longer than that are in weeks the calibration never sees. Not measured; the probe reads it per week. It makes
  the cap strict (more episodes, none hidden), which is the safe side for Eugene's requirement and the risky
  side for normal weeks. It also binds step 2 (§11.9.4).
- **Finding F13. A shadow episode is not in the grower's episode list.** The anomalies list reads
  `anomaly_episodes`; a site kind's episode gets a row there only in alert mode
  (`site_detection_alerts.py:224-241`), and alert mode needs the kind's switch `True` and the binding in state
  `alerting` (`config.py:3005-3014`). A shadow row is stored and served by
  `GET /sites/{greenhouse_id}/detectors/episodes` (`site_channels.py:176-198`) only. So "the grower sees it in
  the episode list" and "shadow, switch `False`" are two different states. This plan builds the second (the
  brief's step 1). The first needs a recorded gate (ADR-030 §9, R10): §11.9.6.
- **Finding F14. R01's month lies inside R14's cold weeks.** R01 is 24 Nov to 25 Dec; R14 (air far below the
  heating setpoint) is 12 Nov to 25 Dec (`cases.json`). Cold, unheated air does saturate. Eugene has decided
  the reading (probable sensor fault) and this section does not reopen it; the wording keeps "probably", and
  the kind `setpoint_not_reached` writes its own shadow episode over the same weeks. Nothing joins the two (R3
  is not built).

#### 11.9.2 Rule D25, fixed before any run

**Amended by §11.9.8 (rule D25a, 2026-12-28), in the sentence of "A stay" only:** a dip shorter than the cap
does not end a stay, and a site whose clean weeks join that way is not usable. The text below is D25 as it was
fixed before the Mac run M7.

Type 11 is owned by **P**: a limit plus a duration cap (§3.1 row 11). The limit is a physical fact already in
the config; the cap is the site's own. No number is typed.

- **Channels.** Every scorable binding (`selection.scorable`) whose (role, quantity) is in the new definition
  `SITE_PINNED_AT_LIMIT_CHANNELS = (("indoor_sensor", "relative_humidity"),)` and whose quantity and unit have
  a level in `SITE_SATURATION_REST_LEVELS` (`config.py:3171-3174`: 100, upper, `%`). One binding per channel;
  the episode's subject is that channel. None: inactive with the reason. **Relative humidity only.** The
  humidity deficit is left out: at tenant_1 it is computed from the same probe (§3.2, R5), so it would write a
  second episode for one sensor.
- **At the limit.** `step` = the channel's smallest non-zero step in its clean weeks
  (`light_level.noise_floor`, second value). A finite sample is at the limit when it is no more than one step
  short of the level, or beyond it (`x >= level - step` for an upper limit). Not usable when the step is not
  above 0.
- **A stay.** The at-limit samples merged by `budget.merge_runs` at `SITE_DETECTOR_EPISODE_GAP_MINUTES`: the
  site layer's one existing definition of "one run" (`config.py:2987-2989`). A stay runs from its first to its
  last at-limit sample. At-limit samples 60 min or more apart, by readings off the limit or by missing data,
  are two stays. The same function measures the cap and detects.
- **The cap.** The longest stay in the clean weeks, each week frame by itself.
- **The cap when no clean week rests at the limit.** `STUCK_WALLCLOCK_MIN_HOURS` (`config.py:1141-1143`), the
  duration the product already asks of a flat line. Params say `cap_source: "exact_gate"`.
- **Not usable** when a clean-week stay runs from the week's first to its last sample of the channel: the cap
  is cut by the week and cannot be measured.
- **Detection.** A stay longer than the cap (strict) is one episode. Onset = the stay's first at-limit sample.
  Detected = the first at-limit sample at which the stay has lasted longer than the cap (causal: nothing is
  known before). End = its last at-limit sample; ongoing when that is the channel's last finite sample.
- **Why the budget holds.** By construction no calibration week frame holds an episode.
- **What it says.** "The humidity reading stayed at its physical limit for longer than in any clean week of
  this site. The humidity sensor is probably faulty." A data-quality episode: evidence carries
  `data_quality: true` and `probable_cause: "sensor_fault"`.

| Choice | Chosen | Rejected, and why |
|---|---|---|
| Width of "at the limit" | One clean step of the channel | The exact rule's 0.01 (`STUCK_WALLCLOCK_EPSILON`: typed, keyed by a column name). `dwell_width` or the noise floor (on a noisy probe 99.7 would be "at 100"; row 11 says "exactly at the limit"). Half a step (99.99 would be off the limit while the exact rule accepts it, so the kind could miss what the exact rule reports) |
| What joins two stretches at the limit | The site gap that every site kind uses | Any reading off the limit breaks it (the exact rule: F1's 17 pieces). A gap equal to the cap, or twice it (no reason that follows from the statistic; D24a's argument of overlapping windows does not apply to a stay). A share of a trailing window at the limit (a typed share and a typed window). A gap read off R01's own interruptions (tuning; they are not measured yet) |
| Cap | Longest clean stay, per week frame | A typed number of hours or days. The longest stay over the whole year (it would be R01 itself). `max_rest_hours` of the season levels (`stuck_tolerant`'s own grid and tolerance; another statistic) |
| No clean week rests at the limit | The exact rule's gate | **Cap 0** (a ten-minute touch of 100 % on a foggy morning would read "sensor probably faulty"). **Not usable** (the sites that never saturate when healthy are the ones where a month at 100 % is most surely a fault; they would keep the exact rule's pieces for ever and step 2 could never apply to them). The gate is an imported typed number and env-overridable; it is the one the grower already lives with, so for such a site the kind reports the stays the exact rule reports, merged, and nothing shorter |
| Onset | The stay's start | The moment the cap is passed (the grower is told "at the limit for N days": N counts from the start) |

**On the timer** (the control set does not see this path; §11.8.9 F9 and F10 apply as they did there):

- `lookback_hours` = one week (168 h), `private_lookback = True`. A cap is measured inside a week frame, so it
  is shorter than a week; with a week of history a stay still at the limit at `span_start` is seen for longer
  than any usable cap. Derived from the calibration unit, not typed.
- `continues_episodes = True`, `episode_gap_hours` = the site gap in hours, and `continued_from` grows
  `duration_hours` from the stored onset (the pattern of `setpoint_check.py:288-308`). Without it each timer
  run of a month at 100 % writes a new row, because a run sees the stay from its own frame start.

#### 11.9.3 Answer 3: the Mac probe M7 first (free, counts only), and its reading fixed now

Task `T-PIN-1` builds the probe; a person runs it once on Eugene's Mac (one real upload, no paid call):
`python -m tests.research.control_set.pinned_probe --out-dir <dir>`. The report
`control_set_pinned_probe.json` holds ids, names, counts, week numbers, whole minutes, booleans and band words.
No reading of the sensor and no timestamp. It answers the five questions of §11.8.7:

| Question | Report key |
|---|---|
| The runs at the limit in R01's month | `stays_in_r01`, `stays_over_cap_in_r01`, `r01` (the score of the rule episodes alone) |
| The gaps between them | `gaps_in_r01`, `gaps_in_r01_window`: per band, how many gaps hold a reading off the limit and how many are missing data |
| The longest rest at the limit in clean weeks | `cap_minutes`, `cap_source`, `clean_weeks_with_a_stay`, `cap_below_exact_gate`; per week `longest_stay_minutes`, `stays_over_cap`, `exact_at_limit_rows` (F12, measured) |
| Level and kind of the 2 `stuck_tolerant` pieces; channel of the `noise` piece | `r01_other_pieces`: per piece its week, length band, mode, a level word (`at_limit`, `near_limit`, `below_limit`, `unknown`), its channels, and whether it lies inside a rule episode or at the edge of a stay |
| Which freeze is R04's `stuck_fault` match | `r04`: per matched exact row whether it is at the limit, overlaps R01's window, starts after R04's start; and R04's match count without the at-limit freezes |
| (added) Does the kind report what the exact rule reports at the limit? | `exact_rule`: the exact rows on the channel, how many are at the limit, how many of those a rule episode covers, and each one it does not cover (week, length band) |
| (added) Is the change additive on the set? | `cases_lost`, `cases_gained`: cases whose result changes when the rule episodes are added to the stored ones; `windows` per case |

**M7, pre-registered.** One verdict word, the first that applies:

| Word | When | Then |
|---|---|---|
| `no_binding` | no relative-humidity channel by role, or no stored calibration weeks for it | blocked; an architect pass |
| `not_usable` | no step, or a clean week is at the limit from end to end | architect pass; `not_usable_reason` says which |
| `missed` | no rule episode overlaps R01's window | The cap is as long as the month, or the month is not at the limit by D25's width. Architect pass on `cap_minutes` and the week lines; nothing is tuned |
| `pieces` | more than one rule episode in R01's window | The gap bands say how long the readings leave the limit and whether data is missing. Architect pass. If the stays are hours apart, Eugene is asked whether a sensor that leaves 100 % for hours and returns is one situation. No gap is widened on R01's numbers |
| `limits` | exactly one, and its start or end is outside R01's tolerance | The case note says the period limits are not confirmed: Eugene is asked about the label. The rule is not moved |
| `normal_week` | R01 would pass, and a rule episode overlaps the window of a case that expects 0 episodes on this channel | The cap of the calibration weeks does not hold in a normal week (F12 is the first suspect). Architect pass; nothing is built |
| `lost_case` | R01 would pass, and a case that passes on the stored episodes fails when the rule episodes are added | Not additive. Architect pass |
| **`go`** | R01 would pass on the rule episodes alone, no normal week is touched, no case is lost | `T-PIN-2` is built exactly as §11.9.2. Every rule episode outside R01's window is listed (week, length band) and shown to Eugene with the PR: each is "at 100 % for longer than in any clean week", told to the grower as a probable sensor fault |

**The second reading, for step 2 only** (it does not change the verdict): `exact_rule.at_limit_not_covered`.

- Empty: every at-limit freeze the exact rule reports lies inside a rule episode. That is the proof step 2
  waits for, on this file.
- Not empty: by construction each such freeze is no longer than the cap (an at-limit freeze longer than the
  cap is inside a stay longer than the cap). These are the stays the site also shows in clean weeks; step 2
  would stop reporting them. The list goes to Eugene before step 2 is planned.

Nothing is built on any word but `go`, and **no number or definition of §11.9.2 is changed after the run.**

#### 11.9.4 Answer 2: the order, and what keeps the signal

| Step | What | Loses a signal? | Planned |
|---|---|---|---|
| 0 | Probe M7 (`T-PIN-1`, report committed by `T-PIN-1c`) | No: tests only | here |
| 1 | The kind `pinned_at_limit`, rule D25, shadow, switch `False` (`T-PIN-2`) | **No: additive.** The exact rule, `stuck_tolerant` and `noise` are untouched; the 17 pieces stay visible | here |
| 2 | The exact rule leaves a stay at the limit alone on upload | **Yes if done early: it removes the only source of row 10.** | one sentence |
| 3 | The `stuck_tolerant` and `noise` pieces of R01 | Not known before M7 | one sentence |

**Step 2, one sentence:** the exact rule stops reporting a freeze at the limit only after (a) a Mac probe on the
merged kind shows `at_limit_not_covered` empty or Eugene has accepted its list, (b) the grower can see the
`pinned_at_limit` episode (§11.9.6), and (c) the calibration weeks cannot learn the cap from the fault: with
the exact row gone, a week of the pinned month would count as clean (F12; shadow rows do not block a week,
`site_detection_data.py:355`), so a stay longer than the cap must block its week whatever its mode.
**Step 3, one sentence:** the remaining pieces yield to the `pinned_at_limit` episode by R3 once M7 has said
what they are.

R01 does not pass after step 1: it counts every source (`count_types: ["*"]`), so the kind adds one to its 20
pieces. The case can pass only after step 3. This is the cost of an order that hides nothing, as §11.8.2 said.

#### 11.9.5 Tasks

| Step | Owner | What | Behaviour |
|---|---|---|---|
| `T-PIN-1` | qa-engineer | The probe: rule D25 in test code on the real upload's stored rows; the five questions; the source mapping in `types.json` | none (tests only) |
| Mac run M7 | a person on Eugene's Mac; free | The probe's one command | none |
| `T-PIN-1c` | qa-engineer | The M7 report committed byte for byte as `tests/research/results/control_set_pinned_probe.json`; the orchestrator supplies the file | none |
| `T-PIN-2` | ml-engineer | The kind, registered last, switch `False`. **STEP 0 reads the committed report and stops unless its word is `go`** | **new shadow episodes** (upload and timer) |
| Mac run M8 | a person on Eugene's Mac; free | `run_all` on `origin/main` and on the branch of `T-PIN-2`, and the probe on the branch | none |

`T-PIN-1c` needs `T-PIN-1`; `T-PIN-2` needs `T-PIN-1c` and the merged `T-SP-2` (the registry order and
`private_lookback`).

**M8, pre-registered: the orchestrator's merge condition for the PR of `T-PIN-2` (not a verifier check).** The
first line that applies:

| What M8 shows | Then |
|---|---|
| `set_version` or `cases_sha256` differ between the runs, or the probe's word is not M7's | Not comparable. Report the difference; read nothing further |
| On the branch the `pinned_at_limit` count in R01 differs from the probe's `r01.matched` | The kind and the probe disagree on the real file. Back to the architect with both counts |
| A case that passes on `main` fails on the branch | Not additive on the real file. The PR stays open; an architect pass |
| No case lost; R01's count up by the probe's `r01.matched`; every other case's count up by the probe's `windows` entry and by nothing else | The PR goes to Eugene for the merge, with the episode list |

#### 11.9.6 What Eugene is told, and the one question

Told with the PR of `T-PIN-2`:

- A new kind of shadow episode is stored. **It is not in the grower's episode list yet** (F13). Until it is,
  the month stays visible as it is today: the exact rule's pieces.
- Every rule episode of the year as the probe lists it, each worded as a probable sensor fault.
- F12: the cap was learned in weeks the exact rule had already filtered; and F14: the month lies in the cold
  weeks of R14.
- What the rule cannot see: a stay that also sits in the calibration weeks (the first run calibrates on the
  file that holds the fault, ADR-102 D5); a sensor stuck just below 100 % (that is `stuck`, still excused by
  rows 4 to 6 of §11.9.1 when it is within `dwell_width` of the limit); a site without a relative-humidity
  channel in `%`; the live tick.
- In a period marked empty or no-crop the kind still runs and still says "sensor": it claims nothing about a
  crop. An empty, unheated house can truly sit at 100 %.

**Asked (one question, after M8):** "Shall the `pinned_at_limit` episode be shown in the episode list?" That
is the kind's switch set to `True` in its own PR (R10; ADR-030 §9), plus a readable name and reason line on the
web card (frontend-engineer; today the card would print the id's words and the neutral reason,
`DetectorEpisodeCard.tsx:35-39`) and a fault label other than `unknown` on its row
(`site_detection_alerts.py:72-74`; backend-engineer). Recommendation: yes, as a data-quality episode, once M8
has shown the list. His «так» of 28 Dec is recorded here as the requirement, not as that gate, because he had
not seen the year's episodes when he typed it. None of this is planned as a task now.

#### 11.9.7 Limits

- Every count of R01 is the brief's of §11.8.1 or the committed score file of set version 2; neither is a
  target. No score and no test count is briefed.
- Rule D25 is designed blind. Whether R01's month is one stay, whether 100 is a pooled dwell value at this site,
  the size of the step and the length of the cap are not known.
- The site gap of 60 min is an existing typed definition, taken over. If the probe at a "stuck" sensor leaves
  100 % for an hour or more, D25 gives pieces, and the word `pieces` sends that back here.
- A healthy stay that crosses the boundary between two clean weeks is measured in two halves. Over the whole
  file it can then be longer than the cap and become an episode that starts in a calibration week. The probe
  marks such an episode (`starts_in_calibration_week`).
- The out-of-fold budget of the runner (`site_detection_runner.py:470-478`) will count one episode in the week
  that holds the longest clean stay, by construction. That is inside the budget; it is said so nobody reads it
  as a finding.
- A week of private lookback makes the runner load a week of rows for every bound channel on each timer run
  (`site_detection_runner.py:1165-1173` loads one frame for the union of channels). The cost was not measured;
  `T-PIN-2` reports it.
- The probe's rule and the kind are two implementations until `T-PIN-2` lands the test that they agree.
- One case cannot prove a rule. `go` says the rule keeps R01 as one episode and is silent in the normal weeks
  of one site and one year.
- Not verified (no shell): that the stored `stuck_tolerant` row of the humidity channel has channels exactly
  `[humidity]` and calibration weeks; that the clean weeks the runner will pick for the new kind are those
  weeks (same channels, same call, §11.8.8); whether stored rows are clamped (F11); which test files beyond the
  three pins of ADR-115 fail with a seventh kind; whether `switches.py` of the control set needs an arm.

#### 11.9.8 Amendment of 2026-12-28: M7 reads `pieces`; a dip shorter than the cap does not end a stay (rule D25a); `T-PIN-1b` added, `T-PIN-1c` and `T-PIN-2` re-planned

Goal: the brief `analysis/detection-refactor/r01-pieces-brief-2026-12-28.md`. **Decision source: the
coordinator, 2026-12-28 12:32** (the recommended option under Eugene's standing rule of 23 Dec), resting on
Eugene's own «так» of 28 Dec 11:19: the month at 100 % is ONE episode "humidity sensor probably faulty". The
decision: go on; a dip shorter than the cap does not end a stay; "probably" stays. This is the architect pass
that the word `pieces` calls for (§11.9.3). **Eugene has not been asked whether a sensor that leaves 100 % for
hours and returns is one situation** (the question §11.9.3 named for `pieces`); the coordinator answered it
from his «так». It is recorded here as the coordinator's decision, not as Eugene's word. No case, label or
count expectation changes.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: the brief; §11.8.9, §11.9.1 to §11.9.7; **the M7 report itself**, at
`tasks/m5/control_set_pinned_probe.json` of the main checkout (not yet under `tests/research/results/`);
`tests/research/control_set/pinned_probe.py` (all), `test_pinned_probe.py:1-345`, `score.py:50-170`,
`setpoint_probe.py:109`, `:250-258`, `:454-476`, `episodes.py:330-341`, `cases.json` (R01 `:15-60`, R04
`:157-185`, the periods of R11 to R13); `src/models/site_detection/budget.py` (all), `setpoint_check.py` (all);
`src/api/services/site_detection_runner.py:296-320`, `:925-1074`; `src/config.py:1139-1142`, `:2984-3029`,
`:3114-3115`, `:3171`, `:3195` (Grep for the last four). **Not read:** the branch of any task; the timer;
`stuck_tolerant.py`; the store; Railway variables (the value of `SITE_DETECTOR_ALERTING_FORCE_OFF` in
production is the brief's).

**M7 as read from the file** (`rule` D25, `commit` `1c644cda`, set v3, channel `humidity`, one candidate):

| What | Value |
|---|---|
| Verdict | `pieces`; R01 fail, reason `count`, 14 rule episodes matched; 14 rule episodes in all, every one overlaps R01 |
| Cap | 360 min, `cap_source` `exact_gate`, `clean_weeks_with_a_stay` 0, width `equal` to the exact rule's |
| Stays in R01's period | 15, of them 14 longer than the cap |
| Gaps between at-limit samples, period and window alike | under 60 min: 10 off the limit; 60 to 360 min: 10 off the limit and 4 missing data; 360 min or more: none |
| Weeks | at-limit samples in weeks 47 to 51 only (1243 to 1967 a week); **none in any other week of the year**, none in the calibration weeks 32 to 36, 38, 40, 44 |
| Other windows | R04 1; R11 = R12 = R13 = 0; `cases_lost` and `cases_gained` empty |
| Exact rule | 18 rows on the channel, 17 at the limit, all 17 in R01's window and all covered; `at_limit_not_covered` empty |
| Other R01 pieces | 2 `stuck_tolerant` (shadow, under 6 h: one `below_limit` at a stay edge, one `near_limit` inside a rule episode); 1 `noise` (under 6 h, humidity) |
| R04 | fails today (`start_out_of_tolerance`, 1 match: an at-limit exact freeze of week 50 that starts before R04); 0 matches without the at-limit freezes |

The brief's figures agree with the file on every line.

**What the counts say (deduced from the report's own definitions, not measured again).**

- *F15. The fourteen pieces are one chain.* Fifteen stays overlap R01's period. Fourteen gaps lie between
  fifteen stays, and each of them has both ends inside the period (its ends are the last sample of one such
  stay and the first of the next). The report counts exactly fourteen gaps of 60 min or more there (10 + 4),
  all in the band 60 to 360 min, whose upper edge is excluded (`setpoint_probe.py:250-258`). So every split of
  R01 is a gap **shorter than the cap**, and no gap of the cap or longer lies between the first and the last of
  the fifteen stays.
- *F16. Nothing else in the year touches the limit.* No week outside 47 to 51 holds an at-limit sample. A stay
  runs from its first to its last at-limit sample, so no stay, under any merge gap, can reach R11 (February),
  R12 (May), R13 (July) or a calibration week (the last one, week 44, ends two weeks before week 47 starts).
- *F17. The joined episode will end after R01's labelled end plus its tolerance.* `windows.R04` is 1: a rule
  episode overlaps R04's window, which opens on 25 Dec at 08:35 (09:05 less 0.5 h, `cases.json:166`, `:183`;
  `score.py:68-76`). The matched exact freeze of R04 says the same (`at_limit` true, it reaches R04's window).
  R01's period ends at 07:15 with a tolerance of 1 h (`cases.json:24`, `:40`); an only match fails when its end
  is more than the tolerance away (`score.py:164`). An episode that ends at 08:35 or later is at least 80 min
  after 07:15. **So the expected word of the amended probe is `limits`, not `go`** (reason
  `end_out_of_tolerance`, unless the start fails first; the start is not in the report). The case's own note
  says "period limits not confirmed" (`cases.json:46`). The rule is not moved and no tolerance is touched; M8
  measures, and its table below says what `limits` means.
- *F18. The proof step 2 waits for holds on this file and survives the amendment.* `at_limit_not_covered` is
  empty under D25. Joining only joins: every D25 episode lies inside a D25a episode when the cap is the same,
  and here it is (F16: no clean at-limit sample either way).
- *F19. The placed file is not the byte stream the command wrote.* `pinned_probe.main` writes the report with
  `indent=1` and a final newline (`pinned_probe.py:810`). The file at `tasks/m5/` is one line without spaces.
  It was re-serialised on its way from the Mac. Its content reads as a complete report; its bytes are the
  orchestrator's copy. `T-PIN-1c` commits that copy byte for byte and says so; it cannot vouch for the Mac's
  bytes. (The size, 10404 bytes in the brief, was not measured here.)

**Decision 1: rule D25a. A dip shorter than the cap does not end a stay.** Everything of §11.9.2 stays: the
channels, the width, the cap and how it is measured, the fallback, the strict comparison, the wording, the
timer numbers. One sentence changes, and one consequence of it is added:

- **An unbroken run** is what §11.9.2 called a stay: the at-limit samples merged at
  `SITE_DETECTOR_EPISODE_GAP_MINUTES`. **The cap is measured on unbroken runs, exactly as before** (the longest
  one in the clean weeks, each week frame by itself; the exact gate when no clean week holds an at-limit
  sample).
- **A stay (D25a)**: unbroken runs less than the cap apart are one stay. In code,
  `budget.merge_runs(at-limit timestamps, max(site gap, cap) in minutes)`; "less than" is `merge_runs`'s own
  comparison (`budget.py:39`), so at-limit samples exactly the cap apart are two stays. With a cap shorter than
  the site gap nothing changes against D25. A stay still runs from its first to its last at-limit sample, and
  a stay longer than the cap (strict) is one episode.
- **Not usable, a third reason (`clean_stays_join`)**: when a clean week frame, read with this definition,
  holds a stay longer than the cap. Then the site's own clean weeks show the reading leaving the limit for less
  than the cap and coming back, and the rule cannot tell a pinned sensor from that site's normal nights. This
  keeps "by construction no calibration week frame holds an episode" (§11.9.2) true, which the merge sentence
  alone would break. It adds no number.

Why the cap and no other gap. The cap is the rule's own measure of "how long this site rests at the limit when
healthy"; it is the one duration D25 already owns. The rule now uses it twice, with one meaning: an absence
from the limit that is shorter than the longest healthy presence is not treated as the end of the presence. It
types nothing, it reads nothing of R01 (the cap here is the exact rule's gate, fixed in the config long before
M7), and at a site whose clean weeks hold stays it follows that site.

| Option | For | Against |
|---|---|---|
| **A. Merge gap = the cap, the cap measured as in D25, plus `clean_stays_join` (chosen)** | No new number. The cap's measure is untouched. The budget argument holds by construction. One sentence to explain | Chosen after M7 showed gaps under six hours: it is not blind, and M8 is its only test, on one case. A site whose clean nights hold dips shorter than its clean runs becomes not usable (it keeps the exact rule's pieces; nothing is hidden). See the limit on short touches below |
| B. Merge gap = the cap, and nothing else | Shortest | In a clean week with two runs closer than the cap, the kind writes an episode inside its own calibration weeks: "sensor probably faulty" on the site's normal |
| C. The cap measured on the joined stays, repeated until it no longer grows | More sites stay usable | It changes how the cap is measured (a number of §11.9.2 for every site with clean stays), the cap can grow to nearly a week, and "a stay ignores dips shorter than the longest stay" defines itself |
| D. A typed gap of six hours | Fits the fourteen gaps | The same value today, but typed and read off R01's gaps. It would not follow a site whose cap is not the gate |
| E. Count the share of a trailing window at the limit | Robust to any dip | A typed share and a typed window (rejected in §11.9.2 already) |
| F. Keep the pieces, expect "1+" for R01 | No rule change | A relabel, and the opposite of Eugene's «так» |

**Decision 2: a stretch of missing data counts as a dip. Yes.** A gap between two at-limit samples is measured
in time, whatever lies inside it: readings off the limit, or no reading. A missing stretch shorter than the cap
does not end the stay; one of the cap or longer does. Why:

- D25 already treated the two alike ("by readings off the limit or by missing data", §11.9.2), and the rule
  reads timestamps of at-limit samples only.
- No reading is no evidence that the sensor left the limit. If silence ended a stay where a measured dip of the
  same length does not, the rule would ask less proof of an ending from silence than from data.
- It is bounded: every joined silence is shorter than the cap. Across a silence of the cap or longer the rule
  claims nothing; the stay ends.
- The cost: the episode's duration then includes time nobody observed. The evidence says so with counts
  (`interruptions`, `at_limit_samples`), and the probe's episode list splits the joined gaps into off the limit
  and missing.

On M7's data this decides the 4 missing-data gaps of 60 to 360 min: all four are joined.

**How D25a acts (by construction, from M7's counts; M8 measures).**

- *R01.* One stay from the first to the last of the fifteen (F15): 14 gaps of 60 to 360 min close, ten off the
  limit and four missing. One rule episode, longer than seven days. Its word is `limits` by F17, or `go` if the
  deduction fails. `pieces` would need a gap of the cap or longer that M7's bands did not count.
- *R11, R12, R13: 0.* Joining creates no at-limit sample, and those weeks hold none (F16).
- *Calibration weeks: none.* No at-limit sample in any of them (F16). The cap stays the exact gate, there is
  nothing to join, `clean_stays_join` cannot apply, and no episode can start, end or lie in one.
- *R04.* Its window keeps one rule episode (the joined one). R04 fails today and stays failing: not a lost
  case.
- *The exact rule.* Untouched. All 17 at-limit freezes lie inside the one episode (F18).
- *The other three pieces of R01.* Untouched; they are step 3. Under D25a the `stuck_tolerant` piece "at a stay
  edge" may lie inside the joined episode. Nothing depends on it.
- *When the cap is the exact gate and no clean week holds a stay* (this site, and every site that never
  saturates when healthy): the merge gap is `STUCK_WALLCLOCK_MIN_HOURS` (6 h; the site gap is the floor if the
  variable is ever set below one hour). The kind then reads: at the limit for a span longer than the gate,
  with no absence of the gate or longer. **Limit: an episode can be made of touches.** Two short visits to
  100 % less than six hours apart whose outer ends are more than six hours apart are one stay longer than the
  cap, with far less than six hours at the limit. Consecutive nights do not chain unless the reading is at the
  limit for more than three quarters of the day. On tenant_1's year this cannot have happened outside R01
  (F16). On another site it can, in shadow, with the wording "probably faulty". The evidence carries the counts
  that show it. Rejected for now: counting only the time at the limit against the cap. It is a second change of
  the rule (the length of a stay) and the brief freezes everything but the merge sentence; it is the first
  candidate if M8 or a second site shows a touch-made episode.

**Decision 3: `T-PIN-2` is built before a `go`, and merged only on M8.** §11.9.3 said nothing is built on any
word but `go`. The coordinator's decision replaces that sentence for the build, as §11.8.9 Decision 2 did for
R14. STEP 0 of `T-PIN-2` now reads the committed M7 report and stops unless it shows what this section rests
on: `rule` D25, verdict `pieces`, the case hash of `origin/main`, usable, no gap of 360 min or more in R01's
window (off the limit or missing), R11 to R13 at 0, no at-limit sample in a calibration week, `cases_lost`
empty.

**Decision 4: the timer numbers stay.** `lookback_hours` one week, `private_lookback`, `continues_episodes`,
`episode_gap_hours` = the site gap (§11.9.2). Read against the runner: a stored row continues when
`stored onset < onset <= reference + gap` (`site_detection_runner.py:946`, `:986`). With a week of history the
in-frame merge joins every dip shorter than the cap by itself, and an in-frame onset that falls inside the
stored row's span meets the condition at any gap, so the site gap is enough. **Limit, not fixed here:** a stay
older than the frame begins, in the frame, up to one cap after the frame's first sample, so it is seen for at
least a week less one cap. That is longer than the cap only while the cap is under half a week (84 h). At a
site with a longer cap a timer run can fail to see an old stay as an episode. A lookback of two weeks would
remove it (one cap for the join, one for the length, the argument of §11.8.9 for two windows). It is a number
of §11.9.2, the brief freezes those, and tenant_1's cap is 6 h: named for the coordinator, not changed.

**Tasks.**

| Step | Owner | What | Behaviour |
|---|---|---|---|
| `T-PIN-1b` (new) | qa-engineer | The probe follows D25a: its report names the rule, re-measures M7's count on the unbroken runs (`r01_matched_at_site_gap`), gives the merge gap, and lists every rule episode with its joined gaps (off the limit, missing) and its share of at-limit samples | none (tests only) |
| `T-PIN-1c` (re-planned) | qa-engineer | The M7 report committed byte for byte from `tasks/m5/control_set_pinned_probe.json` (the path the orchestrator used). It is kept as **the reading before D25a**: its own keys say `rule` D25 and `pieces`, the commit subject says so, and no later report overwrites it | none |
| `T-PIN-2` (re-planned) | ml-engineer | The kind `pinned_at_limit`, rule D25a, shadow, switch `False`. STEP 0 as Decision 3 | **new shadow episodes** (upload and timer) |
| Mac run M8 | a person on Eugene's Mac; free | Below | none |

"Adapt `T-PIN-1`" of the brief is the new task `T-PIN-1b`: `T-PIN-1` is done and verified, and its record stays
as it passed (the pattern of `T-SP-1b`). `T-PIN-1b` and `T-PIN-1c` do not depend on each other. `T-PIN-2`
needs both, and the merged `T-SP-2`.

**M8, pre-registered: the orchestrator's merge condition for the PR of `T-PIN-2` (not a verifier check).** It
replaces the table of §11.9.5. One session, same tenant file, three commands: (1) on the branch of `T-PIN-2`
the amended probe; (2) `run_all` on `origin/main`; (3) `run_all` on the branch. The first line that applies:

| What M8 shows | Then |
|---|---|
| `set_version` or `cases_sha256` differ between the outputs; or the probe's `r01_matched_at_site_gap`, `cap_minutes` or `cap_source` differ from the committed M7 report (14, 360, `exact_gate` there) | Not comparable. Report the difference; read nothing further; tune nothing |
| Probe `no_binding`, `not_usable`, `missed`, `normal_week` or `lost_case` | Joining cannot produce these from M7's data: the data or the code differs. Stop; an architect pass |
| Probe `pieces` | A gap of the cap or longer lies inside R01's window: by the rule's own grain the sensor left the limit and came back. The PR stays open. Eugene is asked, with the episode list and the gap bands, whether that is one situation. No gap is widened |
| Probe `limits` or `go`, and on the branch the `pinned_at_limit` count in R01 differs from the probe's `r01.matched` | The kind and the probe disagree on the real file. Back to the architect with both counts |
| Probe `limits` or `go`, and a case that passes on `main` fails on the branch | Not additive on the real file. The PR stays open; an architect pass |
| Probe `limits` or `go`, no case lost, every case's count up by the probe's `windows` entry and by nothing else | The PR goes to Eugene for the merge, with the episode list. **On `limits` it goes with the label question:** the report's `r01.reason` says which end; by F17 the reading is still at its limit more than an hour after R01's labelled end. Is the period's limit to be corrected, or is the label right? The rule is not moved, and a label edit is its own task, not planned |

`limits` does not hold the kind back: it is a statement about the label's ends, the kind is shadow and
additive, and R01 cannot pass after step 1 on any word (it counts every source, §11.9.4).
**No number or definition of D25a changes after M8, on any line.**

**What Eugene is told with the PR, and the one question after M8.** §11.9.6 stands, with these changes:

- The one episode is a stay that left the limit and came back: as M8's probe lists it, about ten times for one
  to six hours with readings off the limit and four times with no data (M7's counts). It says "probably".
- F17, the limit on touch-made episodes, and that D25a was chosen after M7.
- **Asked, one question for both shadow kinds** (`setpoint_not_reached` and `pinned_at_limit`): shall their
  episodes be shown to the grower? Stated with it: there is no list-only mode, one switch per kind
  (`SITE_DETECTOR_ALERTING_ENABLED`, `config.py:3015-3025`) gives the list row and the alert mode together
  (F13); and production runs with `SITE_DETECTOR_ALERTING_FORCE_OFF=all` (the brief's statement), which
  overrides any `True` (`config.py:3027-3029`, `:3114-3115`), so showing either kind also means lifting that
  variable for it. **Neither the switch nor the variable is planned**, here or in any task.

**Limits of this amendment.**

- D25a was chosen after M7. It types no number and reads no label, but it is not a blind rule. M8 is its only
  test: one case, one site, one year.
- F15 to F18 are deductions from counts. F17 predicts `limits`; if M8 reads `go`, the deduction was wrong and
  nothing else changes.
- Short stays outside R01's period are not in the report (it counts stays that overlap the period and gaps with
  both ends inside it). One within the cap of the chain would move the episode's start or end by up to two
  caps. M8 measures.
- A healthy pair of runs that the week boundary separates is still measured in two frames (§11.9.7); under D25a
  the whole file can join them through a gap shorter than the cap. The probe marks such an episode
  (`starts_in_calibration_week`).
- `STUCK_WALLCLOCK_MIN_HOURS` can be overridden by the environment; at an exact-gate site that now moves the
  merge gap with the cap.
- The M7 report was read at `tasks/m5/`, in the orchestrator's copy (F19). Its `commit` was not checked against
  `origin/main` and its hash was not compared with `cases.json`: `T-PIN-1c` does both.
- Not verified (no shell): which existing probe tests pin the report's keys or printed lines beyond those read
  (`test_pinned_probe.py:304-330`); the fixture of the upload test; everything §11.9.7 lists.
- No score and no test count is briefed.

### 11.10 Amendment of 2026-12-28: `setpoint_not_reached` and `pinned_at_limit` are shown in the episode list (gate record; `T-SHOW-1` to `T-SHOW-4`; the production variable; Mac run M10)

Goal: the brief `analysis/detection-refactor/show-two-kinds-brief-2026-12-28.md`.

**Gate record (ADR-030 §9, R10). Eugene, 2026-12-28 16:36, typed «Так епізоди показувати»**, answering the
coordinator's question about showing these two kinds in the episode list. The question said that the list row
also turns on alert mode in production and that nothing is sent outside. **The gate covers
`setpoint_not_reached` and `pinned_at_limit` only.** `stuck_tolerant`, `pair_psychrometric`, `pair_air_canopy`,
`pair_redundant` and `activity_in_empty_house` stay exactly as today: their switches and the production
force-off. This lifts the last sentence of §11.9.8 ("Neither the switch nor the variable is planned") for these
two kinds, and answers the question of §11.9.6. No number, rule or definition of §11.8 or §11.9 changes.

The words of both kinds stay "probably" and "cause unknown":

- `pinned_at_limit`: the humidity reading stayed at its physical limit for longer than in any clean week of
  this site; the humidity sensor is probably faulty (rule D25a).
- `setpoint_not_reached`: on a day's average the air stayed below its heating setpoint by more than in any
  clean week; the cause is not known (rule D24a).

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: the brief; §3.1, §11.8.4, §11.9 (all), the head of §11.9.8; `src/config.py:2965-3118`;
`src/api/services/site_detection_alerts.py` (all), `site_detection_runner.py:440-500`, `:730-782`, `:889-1111`,
`site_detection_data.py:303-374`, `site_detector_store.py:226-240`, `anomaly_episode_service.py:729-809`,
`llm/site_detectors.py` (all), `llm/f1.py:81-109`; `src/models/site_detection/budget.py:59-83`;
`src/db/models.py:759-765`; `web/features/anomalies/components/DetectorEpisodeCard.tsx` (all), its test
`:100-147`, `web/lib/severity.ts` (all), `severity.test.ts:198-239`; `tests/research/control_set/episodes.py:1-256`;
`tests/models/test_site_detection_switch.py` (all), `test_site_detection_kill_switch.py:28-167`,
`test_site_detection_pinned_at_limit.py:371-386`, `test_site_detection_setpoint_check.py:289-298`;
`tests/api/test_site_detection_pinned_kind.py:1-30`, `:105-327`, `test_site_detection_setpoint_kind.py:108-224`,
`test_site_detection_invariance.py:370-389`. Grep over `src/`, `tests/` and `web/` for the switch, the two ids,
`fault_type_for`, the headline, the card texts and the reasoning line. **Not read:** `setpoint_check.py` and
`pinned_at_limit.py` beyond the Grep; the timer; the F1 enqueue and its caps; the review queue; the knowledge
base; `tests/api/golden/`; Railway variables (the production value `all` is the brief's).

#### 11.10.1 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D26 | Where the gate is recorded | Here, and in the comment of the two switch lines. The gate test learns the two ids through `RECORDED_OUTSIDE_GATES` (`test_site_detection_switch.py:28`), with this section as the record | A new row in the ADR-030 gate table: the test parses rows `PR-G3` and `PR-G4` only and pins the `PR-G3` row by a sentinel (`:69`); a new row would need a parser change for no gain |
| D27 | Order of the merges | Labels first, the switch last: `T-SHOW-4` depends on `T-SHOW-1`, `-2`, `-3`. At no commit of `main` does a list row of these kinds read `unknown`, the id's words or the neutral reason | The switch first (the brief's order): a dev or scratch site without the force-off would show the unreadable row between the merges. Production is safe either way (`all`) |
| D28 | Fault type of the alert row | The taxonomy id itself (§3.1 rows 8 and 11): `setpoint_not_reached`, `pinned_at_limit`. Labels in `FAULT_LABELS`: "Heating setpoint not reached", "Reading held at its limit". `anomaly_episodes.fault_type` has no CHECK and no application list on this writer (`models.py:759-765`) | `humidity_fault`: it is the label of the psychrometric inconsistency, type 10. `temp_band_low` or `under_heating`: labels of other rules of type 8 that are held off; one label for two sources hides which rule spoke. `stuck_fault`: type 6, and it would say "stuck" without "probably" |
| D29 | Severity | Stays `unclassified`, as for every site kind (`site_detection_alerts.py:58`). No severity rule exists for a site kind; the row sorts below `normal` | `warning` or `urgent`: a typed judgement with no evidence, against "probably" and "cause unknown". If Eugene wants these rows above `normal`, that is one more question, not part of this gate |
| D30 | Headline of the row (backend) | Fixed words per kind, no number, the channel after the colon as today: "Sensor probably faulty, reading held at its physical limit: <channel>" and "Air below its heating setpoint, cause unknown: <channel>". Every other kind keeps "Sensor check (<id words>): <channel>" byte for byte | Today's text for the two: "Sensor check (pinned at limit): humidity" says neither "probably" nor "sensor" |
| D31 | The LLM explainer (ADR-056) | Two fixed reasoning lines in `reasoning_for`, no number. The system prompt and `PROMPT_VERSION` are not touched | Leaving it: see §11.10.3 |
| D32 | Card name and reason (web) | One entry per id in the two maps of the one card component: "Humidity held at its physical limit" / "The humidity reading stayed at its physical limit for longer than in any clean week of this site. The humidity sensor is probably faulty." and "Air below its heating setpoint" / "On a day's average, the air stayed below its heating setpoint by more than in any clean week of this site. The cause is not known." No digit (the card test forbids one), no new class: light and dark follow the tokens the card already uses | A second component or a per-page text: against the one-component rule (Eugene, 16 Dec) |
| D33 | Alert rows and later calibrations | Accepted as it is for every alerting kind: see F22 | Exempting the two kinds from rule (b)/(c) of the clean weeks: it would let a later calibration learn the cap from the fault (§11.9.4 step 2 (c)) |

#### 11.10.2 Answer 1: what the budget does for these two kinds

A binding alerts only when the kind's switch is `True`, the kind is not muted at the greenhouse, and the kind
meets the budget at this site (`site_detection_runner.py:752-771`): the out-of-fold counts per clean week,
summed over the kind's bindings, with median <= 1 and p90 <= 3 (`budget.py:75-83`, linear p90).

- **Both rules are built so that no calibration week holds an episode** (§11.8.4, §11.9.2). Out of fold, a week
  is detected with parameters learned without it, so only the week that holds the site's clean maximum can
  count episodes: the longest clean stay for `pinned_at_limit`, the largest clean `deficit24` for
  `setpoint_not_reached`.
- `pinned_at_limit` at tenant_1: M7 read no at-limit sample in any calibration week (§11.9.8), so every fold
  counts 0 and the budget is met. Not measured on the merged kind.
- `setpoint_not_reached`: the peak week counts the runs above the second-largest peak. One such week among
  eight passes when it holds at most 10 episodes, among four when at most 4 (linear p90). **Not measured**: the
  stored `budget.week_counts` of the binding says it, and M10 reads it.
- **Demotion later** (`:1086-1110`): more than 3 alert episodes of one binding, by onset, in each of the two
  newest complete weeks sets the binding to `shadow` with the reason over budget, and that state is kept by
  later calibrations (`:665`, `:762`).
- **What the grower sees when the budget is not met or the binding is demoted: nothing new.** New episodes are
  stored as shadow rows and are not in the list; no message in the list says so. The state and its reason are on
  the coverage page (`GET /sites/{greenhouse_id}/detectors`). Rows already in the list stay. An episode row
  keeps the mode it was first written with (`site_detector_store.py:233-236`).
- **The same rule means stored shadow rows do not turn into list rows.** After the variable is changed in
  production, the shadow rows of both kinds that already exist stay shadow, also when a later run sees the same
  episode again (same key, mode kept). A list row appears only for an episode with a new onset, or after the
  site's data is cleared and uploaded again. **Eugene must be told this before step 4 of §11.10.5.**
- **The first run calibrates on the file that holds the fault** (ADR-102 D5). A shortfall or a stay that lies
  in the calibration weeks is learned as normal and never reported. At tenant_1 the month at the limit is kept
  out of the calibration by the exact rule's rows (F12); nothing keeps the cold weeks out for
  `setpoint_not_reached` except rows of other rules in the same weeks.

#### 11.10.3 Answer 2: the alert row, and the explainer

- `fault_type_for` (`site_detection_alerts.py:72-74`) gives `unknown` for both ids today. D28 changes it for
  these two ids only. The episode list does not print the fault type (no reader under
  `web/features/anomalies/components/Episode*`); the label is for the API, the grouped anomaly views and any
  later reader.
- **The explainer already knows the ids.** `SITE_DETECTOR_IDS` is read from the registry
  (`llm/site_detectors.py:12`), so rule 8 of the F1 prompt already names both kinds (`f1.py:98-103`): every
  confidence is "low", and the cause must cite readings of the episode window, else the answer is `unknown`.
- **What it does not know is what they mean.** Its rule-hit line would be "Detector pinned_at_limit
  contributed to this episode" (`:29`). Nothing then tells the model that the check reads a duration at a
  limit, so it may explain a month at 100 % as real saturation, and the card would show "Likely cause: ..."
  against its own reason line. D31 adds the two sentences. The knowledge base and the evidence pack were not
  read; they may still describe 100 % as saturation.
- **Finding F20. "Nothing is sent outside" holds for notifications only.** An upload offers every linked site
  alert row to F1 (`cold_run_upload.py:495-497`, `upload_consumer.py:740-742`). Where `LLM_ENABLED` is on, the
  evidence of each new alert row of these two kinds goes to the LLM provider, as it does for every other alert
  row, and costs a call. The production value of `LLM_ENABLED` was not read. It is in the sentence Eugene types
  (§11.10.5).

#### 11.10.4 What can hide or double-count in the list

| # | What | Read at | Effect |
|---|---|---|---|
| F21 | The duplicate suppression concerns `stuck_tolerant` only | `site_detection_alerts.py:255-281` | **Confirmed.** A `pinned_at_limit` row is written whatever `stuck_fault` rows cover it, and the exact rule's rows stay. At tenant_1 the month shows as ONE row "sensor probably faulty" **plus** the exact rule's pieces (17 in M7) on the same channel. Removing the pieces is step 2 of §11.9.4, not planned here |
| F22 | An alert row blocks its weeks for later calibrations of **every** kind of the scope | `site_detection_data.py:323-333`, rules (b) and (c) | Shadow rows did not. After the first alert row, a re-upload or a timer run calibrates every kind without those weeks, and may reach for older clean weeks. At tenant_1 the weeks of both kinds already hold exact-rule rows (§11.9.8: weeks 47 to 51), so no change is expected; not measured. M10 step 3 measures. For `pinned_at_limit` this is condition (c) of §11.9.4 step 2 |
| F23 | Two rows for one cold month | §11.9.1 F14 | `setpoint_not_reached` (air) and `pinned_at_limit` (humidity) overlap in R14 and R01. Two channels, two rows; nothing joins them (R3 is not built) |
| F24 | Other rows of type 8 | §3.1 row 8 | `under_heating` and the temperature band rows can cover the same days where they fire. Not suppressed |
| F25 | Hidden: stored shadow rows | §11.10.2 | Episodes found before the change never enter the list |
| F26 | Hidden: budget, mute, marked period | `runner:761-771`, `alerts:249-251` | Budget not met or demoted: shadow, silently. Muted at the greenhouse: no row. Neither kind declares a crop assumption (`test_site_detection_pinned_at_limit.py:382-386`; for `setpoint_check.py` by Grep only), so a marked empty period does not hide them |
| F27 | Hidden: one row for two bindings with the same channel and onset | `alerts:282-288` | Does not arise: each binding has its own air or humidity channel |
| F28 | Hidden: the page limit and synthetic rows | `anomaly_episode_service.py:753-768` | As for every site kind |

#### 11.10.5 Production: the variable (not an agent's task)

Read in `src/config.py:3061-3118`: the value is split on commas, each token stripped and lower-cased, empty
ones dropped; `all`, **or any token that is not a key of the switch map**, forces every kind off; otherwise
exactly the listed kinds are forced off and the rest keep the merged value. The mute API reads the variable
through the same function (`site_detector_mutes.py:124-125`). All five ids below are keys of the map
(`:3016-3022`). So the list keeps every other kind off, as `all` does today, and lets the two kinds follow the
merged switch. Read once at import: the service must restart (a Railway variable change redeploys it).

The exact string, no quotes, no spaces:

```
stuck_tolerant,pair_psychrometric,pair_air_canopy,pair_redundant,activity_in_empty_house
```

Order of the steps. **The code first, the variable after, never before.**

1. `T-SHOW-1`, `-2`, `-3` merged, then `T-SHOW-4`. CI green on each.
2. `main` deployed on api and worker with the variable still `all`. Nothing changes for the grower. The start
   log line of both services names all seven ids as forced off.
3. Mac run M10 (§11.10.6) read by the orchestrator and shown to Eugene with: the list rows it produced, F20,
   F21, F22, and the sentence of §11.10.2 on stored shadow rows.
4. Eugene types the sentence below in the thread. Without it nobody changes the variable.
5. The variable is set to the string above on the **worker** and on the **api** (both: site detectors run in
   both; `config.py:3008-3010`). The api stays one replica.
6. Check: the start log line of both services names exactly the five ids; the coverage page shows the two kinds
   without "forced off". To go back: set `all` again on both.

The sentence Eugene types:

> Так, на проді змінити SITE_DETECTOR_ALERTING_FORCE_OFF з all на
> stuck_tolerant,pair_psychrometric,pair_air_canopy,pair_redundant,activity_in_empty_house на api і на worker.
> Нові рядки setpoint_not_reached і pinned_at_limit ідуть в LLM-пояснення там, де LLM_ENABLED увімкнено.

Two limits of the list form. A typo in one id forces every kind off (the safe side; the log says which token).
**A kind added later with a merged `True` will alert in production without a change of the variable**: `all`
caught it, the list does not. Whoever records the next gate must read this line.

#### 11.10.6 Mac run M10 (free; a person on Eugene's Mac; after the merge of `T-SHOW-4`)

**Is it true that the score reads shadow and alert rows alike? Yes, on one upload.**
`read_episodes_counted` builds one episode per `site_detector_episodes` row whatever its mode
(`episodes.py:224-230`) and drops the `anomaly_episodes` row a site row links to (`:204`, `:210-212`), so an
alert episode is counted once, as its shadow form was. `score.py` does not read `mode` (Grep). The run makes
one upload into an empty scratch site (`episodes.py:13-17`): the calibration runs before the first alert row
exists, so F22 cannot act inside it. "13 of 23" is the brief's figure and no target.

| Step | Command | Pre-registered reading |
|---|---|---|
| 1 | `run_all` on the commit of `main` just before the merge of `T-SHOW-4`, and on `main` after it, `SITE_DETECTOR_ALERTING_FORCE_OFF` unset | `set_version` and `cases_sha256` equal, else not comparable. **Every case has the same result and the same matched count in both runs.** `meta.rows_by_table.anomaly_episodes` and `meta.dropped_linked_rows` are both higher after, by the same number: the alert rows of the two kinds. Any case that differs: back to the architect, the variable is not changed |
| 2 | One real upload on a scratch database with the merged `main` (the same run's scratch site, or the product upload path), then the rows | The two kinds have `site_detector_episodes` rows with mode `alert`, each linked to an `anomaly_episodes` row whose detector is the kind's id and whose fault type is D28's. Reported: the count per kind, the state and `budget.week_counts` of each binding. A binding in `shadow` with the budget reason: reported to Eugene as it is; nothing is tuned |
| 3 | The same file uploaded a second time into the same scratch site | Reported, not a condition: whether the calibration weeks, the state or the episode count of any kind differ from the first upload (F22) |

Whether `run_all` can keep its scratch site for steps 2 and 3 was not read (`episodes.py:33` removes it); if it
cannot, the person uses a local scratch database and the product upload, and the report says which.

#### 11.10.7 Tasks

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-SHOW-1` | backend-engineer | D28 and D30: the fault type and the headline of the two kinds | none while the switch is off (no alert row exists) |
| `T-SHOW-2` | backend-engineer | D31: the two reasoning lines for F1 | none while the switch is off |
| `T-SHOW-3` | frontend-engineer | D32: name and reason on the card; D28's two labels | none while the switch is off |
| `T-SHOW-4` | ml-engineer | The two switches `True` with the gate record; every test that pins the map follows, in one pass | **alert rows of the two kinds wherever the force-off does not hold** |

`T-SHOW-1`, `-2`, `-3` are independent. `T-SHOW-4` needs all three merged (D27). Tests that pin the switch map
or the shadow mode of the two kinds, found by Grep and put in the scope of `T-SHOW-4`:
`tests/models/test_site_detection_switch.py:28`, `:75-78`; `test_site_detection_kill_switch.py:154-164`;
`test_site_detection_pinned_at_limit.py:371-377`; `test_site_detection_setpoint_check.py:289-295`;
`tests/api/test_site_detection_pinned_kind.py:253-270`, `:273-290`, `:293-308`, `:312-327`;
`test_site_detection_setpoint_kind.py:171-181`, `:184-192`, `:195-208`, `:211-224`. Tests that set the map
themselves and do not pin it: `test_site_detection_invariance.py:88-89`, `test_site_detection_alerts.py:494-495`,
`test_site_detector_mute_api.py:29`, `test_site_detectors_api.py:237-242`, `test_site_detection_runner.py:235`.
The registered kinds do not change, so their pins (`test_site_detection_contracts.py:44-51`,
`test_site_detection_pair_checks.py:158`) stay.

#### 11.10.8 Limits

- Nothing was run. Whether either kind reaches the state `alerting` on the two generated sites of the kind
  tests is not known; `T-SHOW-4` measures it in its STEP 0 and stops if the budget holds a kind in shadow.
- Tests that run a full upload with the merged switches and count `anomaly_episodes` rows may see new rows.
  Those found by Grep are in the scope of `T-SHOW-4` as candidates (`tests/api/test_regime_periods_control_cases.py`,
  `tests/research/control_set/`). `tests/api/golden/` is **not** in scope: a changed golden is a finding, and
  the worker stops.
- F22 is read from the code, not measured (amended by §11.10.9: pinned by a unit test, still measured by M10).
- The severity question of D29 and the production value of `LLM_ENABLED` (F20) are open with Eugene.
- The gate was given on the coordinator's wording "nothing is sent outside"; F20 narrows it. The sentence of
  §11.10.5 carries the correction, so the variable is not changed on the first wording alone.
- No score and no test count is briefed.

#### 11.10.9 Amendment (2026-12-28): the F22 test of `T-SHOW-4` moves to unit level

On the orchestrator's brief `analysis/detection-refactor/t-show-4-f22-brief-2026-12-28.md`. Amends `T-SHOW-4`
only (one passage of `spec`, two acceptance criteria replaced by three, one path added to `files_scope`,
`notes`); no other task, no decision D26 to D33, no step of M10.

**F22 is covered at unit level and stays measured by Mac run M10 step 3.** The `T-SHOW-4` worker passed
STEP 0 (a) to (e) and stopped on the F22 test (`tasks/done/worker-T-SHOW-4.json`; nothing committed, branch at
`574fec34`): on the setpoint fixture the week of the kind's episode is never returned by `select_clean_weeks`
in the shadow arm, first because `until` = the last row puts the fault week after the last candidate week,
then because an alert row of `pair_air_canopy` on the same channel blocks that week under rules (b)/(c) in
both arms. The upload-level test is not decidable there, so the test is built where the rule is: a direct test
of `select_clean_weeks` (`src/api/services/site_detection_data.py:323-333`; the two queries at `:244-282`) in
`tests/api/test_site_detection_data.py`, with the file's own helpers (`_seed_weeks`, `_clean`, `_anomaly`,
`_det_episode`, `:70-133`) and hand-made rows of the two kinds over one week W: a shadow-mode row leaves W
clean; an alert-mode `site_detector_episodes` row, an `anomaly_episodes` row, and both together each take W
out and leave the other weeks. What the unit test does **not** show is the effect on a real site (which older
weeks a later calibration reaches for, and whether a state or an episode count moves); that remains M10
step 3, reported and not a condition, as written in §11.10.6.

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D34 | Where F22 is tested | One test in `tests/api/test_site_detection_data.py`, same name as planned, rows carrying the two kinds' ids; the file enters `files_scope` of `T-SHOW-4` (qa-engineer's row; allowed as the test of the worker's own change, as in ADR-115 and ADR-116) | **A second fixture for the setpoint kind test** with `pair_air_canopy` off and a later `until`: an end-to-end proof, but a fixture built so that the arm passes, and a second blocker is likely (any other alerting kind or screen span in the week). **No new test, cite the existing ones** (`:264-278` pin rule (c) both ways, `:245-251` rule (b)): smallest change, but they use two different weeks and the id `stuck_jitter`, and F22 would have no named test; the brief asks for one. The new test overlaps them on purpose |
| D35 | The helpers | `_anomaly` and `_det_episode` gain one optional keyword for the detector id, defaults unchanged, so no existing test changes | A second pair of helpers: duplication. `select_clean_weeks` does not read the id (`:245-282`); the id is in the rows so that the test reads as the F22 case, and says so in a comment |

Not run by the architect (no shell). The helpers and the two existing tests were read in the main checkout and
found by Grep at the same lines in the `T-SHOW-4` worktree; `origin/main` was not compared. The worker's STEP 0
results stand as its report; STEP 0 stays in the spec and is cheap to repeat.

### 11.11 Amendment of 2026-12-31: a slope-and-size condition on `pair_air_canopy`, measured offline first (rule SL1; `T-SL-1`, `T-SL-1c`; Mac run M11)

Goal: the brief `analysis/detection-refactor/peer-slope-brief-2026-12-31.md`. Source of the idea:
`research/anomaly-literature-full-study-2026-12-31.md` §3.1 (Rahman et al., Agronomy 2026, fault F6 "peer
drift"). Eugene, 31 Dec: narrow the focus to "can the operator trust the sensors and the control"; start with
a neighbour-sensor check on the control set, **no production change**.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable.** Read for this pass: the brief; the
study §3.1; §4, §11.9 head, §11.10 of this ADR; `src/models/site_detection/pair_checks.py` (all),
`residual_rule.py` (all), `site_context.py:180-253`, `budget.py` (names); `src/api/services/site_detection_runner.py:404-500`,
`:517-782`, `:1310-1339`; `src/config.py:2978-3018`, `:3127-3145`; `tests/research/control_set/pinned_probe.py`
(all), `episodes.py:1-256`, `:326-562`, `score.py:50-170`, `stuck_probe.py:284-312`, `:419-489`, `cases.json`
(all), `types.json` (the pair entries); `tests/research/product/real_data_check.py:1-160`, `:340-400`,
`:520-720`, `:778-884`, `:970-1073`, `:1090-1137`, `run_real_data_check.py:108-173`;
`tests/research/results/real_data_check.md`, `product_pairs.md:11-64`; `scripts/agents/tasktool.py:30-166`.
**Not read:** the paper itself (only the study's summary of it); `setpoint_probe.py` beyond its names;
`tests/research/control_set/run.py` beyond its names; the fixture the probe tests upload; the Mac's files.

#### 11.11.1 Facts taken from the brief (not re-derived) and what they mean here

- `pair_redundant` is inactive at tenant_1 (no second indoor sensor of one quantity). The paper's residual is
  "sensor minus the median of its peers"; that cannot be measured on the control-set file. The only pair
  residual the file has is `pair_air_canopy`'s: canopy temperature minus air temperature.
- That kind is the noisy one: R02 matched 50, of which `pair_air_canopy` 43 (the brief's figures, no target).
- 41 of its episodes are "true" by the rules of ADR-047 D4 (rule P4, `real_data_check.py:688-695`). Eugene's
  decision on hiding the kind is held (§9 item 17). **A change that loses one of them is not merged; its PR
  stays open for Eugene.**
- The paper's rule: OLS slope of the residual over a 60 min window; alarm only when the absolute slope **and**
  the absolute end residual are both above their thresholds, two windows in a row; thresholds from clean
  reference data, median + 3 × 1.4826 × MAD.

#### 11.11.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D36 | Where the condition sits | **An offline probe only**: `tests/research/control_set/slope_probe.py`, in the pattern of `setpoint_probe.py` and `pinned_probe.py`. It reads the stored `pair_air_canopy` episodes of one real upload and the residual, applies the condition as a filter on whole episodes and reports counts. No file under `src/` changes | **A switch on the existing kind, off by default**: something new that stays switched off (against Eugene's rule of 23 Dec), and the kind alerts wherever the force-off does not hold. **A second shadow kind**: a second implementation of PH-3 (§6 R1, `pair_checks.py:22-27`). **A product change now**: no evidence yet that it loses nothing |
| D37 | Residual and windows | The kind's own residual (`AirCanopyPairCheck.residual`, `pair_checks.py:608-613`) over the whole file. Windows are the **UTC clock hours** `[H, H + 60 min)`: one slope (OLS, residual per minute) and one end residual (the last finite sample) per hour. "Two windows in a row" = two adjacent clock hours | **A window sliding by one sample**: "two in a row" would then mean five minutes and add nothing; the study gives the paper's median delay as about 110 min, which fits two windows that do not overlap. 60 min is the paper's number and also the smallest window of the kind (`config.py:3127`); it is not swept |
| D38 | Thresholds | **No typed number.** Per UTC hour of day, from the binding's own clean weeks, by the product's own function `residual_rule.hour_scale` (median and 1.4826 × MAD, with its floor): one table for the hourly slopes, one for the hourly end residuals. An hour **meets** the condition when both are further than λ = 3 scales from their clean median for that hour (`residual_rule.standardise`). λ = 3 is the paper's multiplier | **The paper's form, one threshold on the absolute value pooled over all hours**: canopy minus air has a daily shape (sun on the leaf) that a peer residual does not have; a pooled threshold would call every sunrise a slope and every warm noon a size. The per-hour form is the rule the kind already uses for its band (`residual_rule.py:63-90`). **The site context (day window, season map)**: not used for the thresholds; one more moving part, and the scratch site of the control set has no stored config |
| D39 | Clean weeks, and how "false alarms per clean week" is counted | The clean weeks are the keys of `budget.week_counts` of the binding's stored row. Per clean week **out of fold**, as the runner does (`site_detection_runner.py:468-478`): the kind is calibrated on the other weeks and detects on the week; the condition's thresholds come from the other weeks too (`residual_rule.out_of_fold_z`). Before = the fold's episodes; after = those the condition keeps. The probe also compares its "before" with the stored counts and says so | **Stored episodes that start in a clean week**: in sample for the kind and for the thresholds, so the count flatters both |
| D40 | Which episodes are "true" | The label of ADR-047 D4, computed on **this run's** stored episodes with the unchanged functions `real_data_check.measure_episodes` and `classify` (rules P1 to P5, limits fixed before any run). The probe reports the count it finds; **41 is not a target** | **Reading the 41 from the committed `real_data_check.json`**: that file is another run of another commit; its episode set need not be today's (calibration weeks moved since, §11.7). **A new label rule**: it would be written by the pass that wants a result |
| D41 | The reading, fixed before the run | One verdict word, the first that applies (§11.11.4). A product change may be **planned** only on `go` | Reading the printed lines first and choosing the rule after |
| D42 | Owner | **qa-engineer** for both tasks. `tests/` is its row; the row "ml-engineer (research)" names `tests/research/relation/`, `foundation/`, `lstm/` and named result files only, not `control_set/`. Same owner as `T-SP-1`, `T-PIN-1` and their `-1c` tasks | ml-engineer: no row gives it `tests/research/control_set/` |

#### 11.11.3 Rule SL1, exactly (nothing of it is a parameter)

- **Binding** = the `Bound` of the registered `pair_air_canopy` detector (`registry.registered_detectors`,
  `plan_detector`) that has a stored `site_detectors` row with the same binding key. With several, the one
  whose channels hold both expected channels of R03; the count is reported.
- **Residual** `r` = `detector.residual(bound, frame)` on the whole file. **Cadence** = the median positive
  interval of its index.
- **Hour block** = the finite samples of `r` in `[H, H + 60 min)`, H a UTC clock hour. **Valid** when it holds
  at least `RESIDUAL_RULE_MIN_WINDOW_FILL` × (60 min / cadence) finite samples and at least two.
  `slope(H)` = the least-squares slope of `r` against time in minutes; `end(H)` = its last finite sample.
- **Clean weeks** = the keys of `budget['week_counts']` of the stored row, each the frame
  `[start, start + 7 days)` (`stuck_probe.week_frame`).
- **Clean tables** = `hour_scale({week: slope series})` and `hour_scale({week: end series})`, each series
  indexed by H, valid blocks only.
- `z_slope(H)`, `z_end(H)` = `standardise` of the two series by their tables. **MET(H)** = valid and
  `|z_slope(H)| > 3` and `|z_end(H)| > 3`.
- An episode with span `[start, end]` (the normalised form of `episodes.read_episodes`) **touches** H when
  `H <= end` and `H + 60 min > start`. It is **KEPT** when two adjacent hours H and H + 60 min both touch it and
  both are MET. Else it is **DROPPED**, with the first reason that applies: `no_valid_block`, `size_never`
  (no touched hour with `|z_end| > 3`), `slope_never`, `never_together`, `not_in_a_row`.
- **Whole file**: the tables of all clean weeks. **Clean weeks**: out of fold (D39).
- **Label** of an episode: D40.

The probe filters whole episodes. A product rule would act per sample and could also move an episode's start
and end; the probe does not show that.

#### 11.11.4 The pre-registered reading (D41)

The report is counts only (ids, names, counts, week numbers, booleans, band and reason words), checked by
`setpoint_probe.check_counts_only` before it is written. Per real case that names a channel of the binding:
the kind's episodes before, kept, dropped; true, false and unclear kept and dropped; the case result before
and after. Over the file: the same totals, the drop reasons per label, one line per dropped true episode
(week, length band, reason). Per clean week: stored count, before, after.

| Word (first that applies) | Means | What follows |
|---|---|---|
| `no_binding` | no bound pair, no stored row, no clean week, or no file span | architect pass; nothing built |
| `not_usable` | stored params not usable, or fewer than `SITE_DETECTOR_MIN_CLEAN_WEEKS` clean weeks with a valid block | architect pass; nothing built |
| `not_comparable` | the probe's out-of-fold "before" differs from the stored `week_counts` in some week, or a stored episode has no label | architect pass on the printed lines; the figures are not used |
| `no_labels` | no episode is labelled true: nothing to protect can be read | architect pass; nothing built |
| `true_lost` | at least one true episode is dropped | **The condition is not adopted as a gate. No product task.** Eugene gets the `true_dropped` lines |
| `lost_case` | a case that passes today fails without the dropped episodes | architect pass; nothing built |
| `no_gain` | the clean weeks hold no fewer episodes after than before (sum, out of fold) | nothing built: the condition removes no false alarm where false alarms are counted |
| `go` | no true episode lost, no case lost, fewer clean-week episodes | **A product change may be planned** (§11.11.6). It is not built by this pass |

Second readings, reported on every word and no condition of it: false and unclear episodes dropped;
`cases_gained`; R03, R11 and R12 before and after. **Nothing of SL1 is changed after the run, on any word.**
The probe's own PR is a measure, not a change of detection: it merges on its verifier PASS and green CI
whatever M11 later reads.

#### 11.11.5 What is lost if the condition is adopted

**It must be nothing real, and that is not shown yet.** From the rule's form alone (reasoning, not measured):

- **F29. A steady offset has no slope.** The kind is a band on the difference (§4): it finds a difference that
  moved and stays. SL1 asks for two adjacent hours in which the difference is still *moving* unusually fast.
  An episode of many hours at a shifted level meets the size part all the way and the slope part only where
  it begins or ends.
- **F30. A step has one steep hour, not two.** A sudden jump puts its whole slope into the hour that holds
  it; the next hour is flat at the new level. Two in a row needs a ramp of about two hours.
- **F31. So the condition is the paper's test for a drift in progress, not for a shifted pair.** What the kind
  was measured to find is the other shape: a canopy offset 23 of 24, an air step 24 of 24, a slow ramp only
  when large (`product_pairs.md`, §4). Adopted as a gate, SL1 would keep the ramps and may drop offsets and
  steps: the kind's strength. Whether the true episodes of the real file are of that shape is what M11
  measures; the architect expects `true_lost` and has no figure for it.
- **F32. The real file cannot clear the generated faults.** The offsets and steps of `product_pairs.md` are
  injected into other frames. A `go` on M11 says nothing about them.
- **F33. The paper's own limit**: 10 days, empty beds, almost every fault simulated (study §3.1). Its 99 %
  precision is no evidence for a commercial house.

If M11 reads `true_lost`, the answer to the brief is: adopting the condition loses real episodes, so it is not
adopted. The slope may still be useful as a **word in the evidence** ("still moving" / "steady"), which hides
nothing; that is not planned here.

#### 11.11.6 What a `go` would allow, and what it would still need

Not planned, listed so that nobody starts from `go` alone: (1) Eugene's gate, because the kind's switch is
merged `True` (`config.py:3018`) and a change alters alerts wherever the force-off does not hold;
(2) `run_product_pairs` re-measured with the condition: the recall on generated offsets and steps must not
fall (F32); (3) an architect pass that Greps `tests/` and `src/` for every pin of the kind's episodes,
evidence keys and params (79 files name the kind today) and puts them in one scope; the edit point is
`src/models/site_detection/` (ml-engineer), the alert path backend-engineer.

#### 11.11.7 Tasks, scope and pins

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-SL-1` | qa-engineer | The probe `slope_probe.py` and its tests: rule SL1 in test code on the real upload's stored rows, labels by ADR-047 D4, the counts-only report and the verdict word | none (tests only) |
| `T-SL-1c` | qa-engineer | Commit the counts-only report of Mac run M11, byte for byte as the orchestrator placed it | none (a record) |

Pins, by Grep over `tests/`, `src/`, `scripts/` and `.github/` before the plan:

- **No new kind and no new source**: the registry pins (`tests/models/test_site_detection_contracts.py:44-51`,
  `test_site_detection_pair_checks.py:158`), `types.json` and the pinned source set of `test_schema.py` do
  not move. `cases.json` and `set_version` stay.
- The probe names (`pinned_probe`, `setpoint_probe`, `stuck_probe`) occur only in their own files, their
  tests, and two kind tests under `tests/models/` that call the probes they belong to. No test lists the
  modules of `tests/research/control_set/`, and none reads `tests/research/results/control_set_*_probe.json`.
- CI's collection floor is a minimum (`backend-tests.yml:104-112`); new tests do not touch it.
- So `files_scope` of `T-SL-1` is exactly the two new files, and of `T-SL-1c` the one result file
  (force-added: `.gitignore` has `results/`).

#### 11.11.8 Mac run M11 (free, read-only; a person on Eugene's Mac; needs Eugene's typed words; the orchestrator asks)

After `T-SL-1` is merged (or on its branch):

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.slope_probe --out-dir "$HOME/grovsen-control-set-m11"
```

One upload into a scratch site that is removed at the end; no paid call; nothing written inside the
repository. Bring back the printed lines and `control_set_slope_probe.json`; the orchestrator places the file
at `tasks/m11/control_set_slope_probe.json` of the main checkout and `T-SL-1c` commits it. The reading is the
first line's `verdict=` word against the table of §11.11.4. The paths are those of the notes of `T-PIN-1`;
they were not checked.

#### 11.11.9 Limits

- Nothing was run. No count of this section is measured; 41, 43 and 50 are the brief's and
  `real_data_check.md`'s and are no target.
- Whether today's upload still gives the episode set of `real_data_check.md` is not known; the probe labels
  its own run (D40).
- Whether the probe's out-of-fold "before" reproduces the stored `week_counts` is not known (week keys, frame
  cuts and the site context are the runner's, read but not run); `not_comparable` catches a difference.
- The labels are rules, not an agronomist's or an operator's judgement (ADR-047). "True" means "the gap is
  far from the same hours on other days".
- One site, one file, one binding. With 4 to 8 clean weeks an hour of day has 28 to 56 clean values per table.
- The run time is not known: the fold loop calibrates the kind once per clean week.
- No score and no test count is briefed.

### 11.12 Amendment of 2026-12-31: the pieces of one event are joined into one episode (rule MG1; probe `T-MG-1`, record `T-MG-1c`, product task `T-MG-2`; Mac runs M12 and M13)

*Amended 2027-01-01: §11.12.9 (one regime test in the scope of `T-MG-2`) and §11.12.10 (M13 step 4 found pair
faults less often on the branch; the analysis, the span measurement `T-MG-3`, `T-MG-3c` and Mac run M16).*

Goal: the brief `analysis/detection-refactor/merge-pieces-brief-2026-12-31.md`. Decision source: Eugene,
31 Dec 19:24, typed «Так вчимо систему обʼєднувати шматки однієї події», answering the coordinator's
question (R02 shows 49 episodes instead of one: do we teach the system to merge the pieces of one event?).
**The gate covers joining pieces. It does not cover hiding `pair_air_canopy` (§9 item 17, held), a production
variable, or the removal of stored rows.**

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
Read for this pass: the brief; `decisions-log-2026-12-24.md` entries 33 to 39; `root-cause-trace-2026-12-23.md`
§A.1 to §A.4; §11.8.9, §11.10, §11.11 of this ADR; `src/models/site_detection/residual_rule.py`, `budget.py`
(all), `pair_checks.py` (all), `setpoint_check.py:150-309`, `stuck_tolerant.py:1-135`, `:330-450`,
`site_context.py:212-253`, `:299-351`; `src/api/services/site_detection_runner.py:296-782`, `:889-1215`,
`site_detection_data.py:216-374`, `site_detector_store.py:220-286`; `src/models/episode_grouper.py:1-125`;
`src/config.py:2975-3024`; `tests/research/control_set/episodes.py` (all), `score.py:40-170`, `cases.json`
(R02, R03, R11, R12), `tests/research/results/control_set_score.json` (the case entries); the task records
`T-SL-1`, `T-SL-1c`, `T-PIN-2`; Grep over `src/` and `tests/` for `merge_runs`, every `*EPISODE_GAP*` name,
`episodes_from_alerts`, `continues_episodes`, `episode_gap_hours`, `detects_with_context` and the pair kinds.
**Not read:** `tests/research/control_set/slope_probe.py`. **It is not in this checkout** (the log says PR 472
merged it at `735871da`); what is said of it below is the text of `T-SL-1`. Also not read: the M11 report
(not committed, log entry 39); `run_product_pairs`'s `evaluate()`; the F1 evidence pack; the web card; the
detector-series endpoint; the timer.

#### 11.12.1 Answer 1: which kinds have pieces of one event, and which a merge cannot help

Per-case matched counts by source, from the committed score (`control_set_score.json`; the brief gives 50 for
R02 today with one `setpoint_not_reached` more; no figure here is a target):

| Case | Expects | `pair_air_canopy` | `stuck_tolerant` | `statistical` | other |
|---|---|---|---|---|---|
| R02 (cold weeks, 12 Nov to 25 Dec) | 1, any type | 43 | 5 | 1 | `setpoint_not_reached` 1 (brief) |
| R03 (26 to 30 Dec) | 0 of the pair | 4 | | | |
| R11 (normal winter week) | 0, any type | 7 | 11 | | `spike_mad` 1 |
| R12 (normal spring week) | 0, any type | 1 | 4 | 1 | |

- **F34. `pair_air_canopy` is the kind with pieces of one event, and they are nightly.** The trace proved it
  (A-F3, A8): the band is per hour of day, the difference leaves it at night and returns by day, and alert
  samples merge at 60 min (`residual_rule.py:189-194`, `budget.py:38-39`). At tenant_1 the calibrated window
  is 60 min (trace A1), so a merge at the rule's window would change nothing there.
- **F35. `setpoint_not_reached` and `pinned_at_limit` already join** (D24a, D25a). Not touched.
- **F36. `stuck_tolerant`: not known.** Its runs merge at 60 min and across missing or undecided samples
  (`stuck_tolerant.py:365-396`); a cleared sample ends a run. Whether its 5 rows in R02 are pieces of one
  freeze or rows on different channels is not in the score. The probe reports the gaps between its rows
  (second reading). **No rule and no task for it here.**
- **F37. `statistical` is another path** (`anomaly_episodes`, `EPISODE_GAP_SECONDS` = 600 s,
  `episode_grouper.py:181`), narrowed by §11.7. One row in R02. Not touched.
- **F38. A merge cannot make R02 pass.** R02 counts every type. With the pair's 43 joined into one, R02 still
  holds that one, the setpoint episode, the rolling-z row and the stuck rows. Rows of different kinds on one
  subject and period are a **grouping** (§6 R3, not built; `episode_grouper.py` groups alerts of one channel
  and one detector only, `:9-10`). Likewise R03, R11 and R12 expect 0: a join lowers their count and cannot
  reach 0. **The join removes repeated rows; it does not turn a failing case into a passing one.**

#### 11.12.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D43 | The gap | **One day cycle: the period of the rule's own hour-of-day table** (`residual_rule.py:40`, `:63-90`; `pair_checks.py:88`). Not typed: it is the number of hour buckets the rule already has. Why: a sample is judged only against the same hour of other days. When a run of alert samples ends, the rule has said nothing yet about the hours it has not come back to. Only when every hour of day has been judged once more without an alert has the condition stopped by the rule's own measure. The form of D24a ("an episode ends only when a whole window passes with no flagged sample"), with the cycle in place of the window | **The rule's window** (60, 180 or 360 min; the exact form of D24a): no number either, but 60 min at tenant_1 is today's gap (F34): no effect. **From the clean weeks** (D25a's form, the longest clean silence between two episodes): clean weeks hold at most a few episodes by the budget, so that gap is noise, not a property of an event. **A typed gap** (12 h, 18 h): read off the nights of one site. **Raising `SITE_DETECTOR_EPISODE_GAP_MINUTES`**: changes every kind (E of §11.8.9). **"Same sign of the residual" as a further condition** (trace A-B2): the continuation across runs (D46) cannot check it without reading stored evidence, so the two paths would differ; the probe counts joins of opposite sign instead |
| D44 | What is joined | **Episodes, after detection; never alert samples, never the calibration.** `calibrate_k`, the window choice, `k`, the hour table and `clean_budget` keep the 60 min gap and are byte for byte today's (`residual_rule.py:197-228`, `pair_checks.py:251-292`). The join takes the list `detect` returns today and joins neighbours. So no alert sample is added or removed, every piece lies inside exactly one joined episode, and an episode with no neighbour within a day is exactly today's episode, evidence included | **`merge_runs` at the cycle inside `_detect_one`** (the one-line form of D24a): with a season map the episodes are filtered by the month of their onset after `_detect_one` (`site_context.py:212-221`); a joined episode that starts in another season's month would be dropped with the pieces it holds. **The join inside `calibrate_k` too**: the budget would be met at a lower `k`, which makes new alert samples. That is a second change, and not a join |
| D45 | Which pieces may be joined | Two neighbours (by onset) of one binding when the later one starts not later than the earlier one's end plus one day cycle (`<=`, the runner's own comparison, `site_detection_runner.py:986`), **and** both were found under the same band (evidence `k`, `window_minutes`, `season`, `calibration` equal, absent equals absent; `shadow_only` equal), **and**, for `pair_air_canopy` with a site context, both onsets are outside every marked period or inside the same one | **No band condition**: the joined evidence would carry one `k` for pieces of two. **No period condition**: the runner drops a crop-assuming episode by its onset (`:1036-1043`); a chain that starts inside a marked period would take the pieces after the period's end with it. That would lose real rows |
| D46 | Across runs (timer, later uploads) | The three pair kinds declare `continues_episodes = True` and `episode_gap_hours` = the cycle, and offer `continued_from` (the mechanism of ADR-107 D7, used by §11.8.9 Decision 3). The lookback stays (the longest window): the join across runs reads stored rows, not older readings | **Upload only**: a live site would keep nightly rows while an upload of the same data shows one: a contradiction between the paths (§8.2). **A lookback of one cycle**: a wider frame for every kind (F10) and no gain |
| D47 | Which kinds | All three pair kinds: the join is a property of the shared rule (`_PairCheck`). Measured on `pair_air_canopy` only: tenant_1 has no redundant pair, and `pair_psychrometric` is shadow | **`pair_air_canopy` only**: one rule with two episode definitions |
| D48 | The budget count | The out-of-fold week counts of the runner (`:468-478`) count what `detect` returns, so they count **joined rows**. That is the honest count of what a grower would get per clean week. It can only fall or stay. The probe reports both counts per clean week and whether the budget verdict flips (F40) | **Counting pieces in the runner**: a second count beside the rows, a runner change, and the budget would describe rows nobody is shown |
| D49 | Evidence of a joined episode | The first piece's evidence, with: `duration_hours` from the first onset to the last end; `sample_count` the sum; `residual_mean`, `share_beyond_k` and the two `clean_band` values the means weighted by each piece's `sample_count`; two new keys, `pieces` (count) and `active_hours` (sum of the pieces' durations). Only joined episodes carry the new keys | **Recomputing over the whole span**: by day the difference is inside its band; the mean would be diluted and `share_beyond_k` would fall below the rule's own share. **Showing `pieces` on the card**: three more tasks (schema, snapshot, web); not asked. The evidence service passes known keys only (`detector_evidence_service.py:36-37`) |
| D50 | Order | Probe first (`T-MG-1`, Mac run M12), reading fixed in §11.12.4; the product task `T-MG-2` only on `go`, with the committed report as its STEP 0; its PR merges only on M13 (§11.12.7) | Building first: the brief asks for the probe first |
| D51 | Owners | `T-MG-1`, `T-MG-1c`: qa-engineer (`tests/`). `T-MG-2`: ml-engineer (`src/models/`), with the tests of its own change. **No backend task**: the runner, the store, the alert writer and the explainer are not edited | A runner-side join (backend): two owners for one rule, and research callers of `detect` would still get pieces |

#### 11.12.3 Rule MG1, exactly

- **Cycle** = one hour per bucket of the hour-of-day table, as a time: 24 h. In code it is derived from the
  table's length, not written as a number.
- **Pieces** = the episodes the kind returns today for one binding, in order of onset. Span of a piece =
  `[onset, end]` (an ongoing piece ends at the frame's last sample). The onset already lies one window before
  the first alert sample (`pair_checks.py:332`).
- **Band of a piece** = (`k`, `window_minutes`, `season`, `calibration`) of its evidence and its `shadow_only`.
- Two neighbouring pieces A, B are **joined** when `B.onset <= end of the chain so far + cycle`, their bands
  are equal, and (crop-assuming kind with a context) their onsets have the same marked period or none.
- A **joined episode**: onset and `detected` of its first piece; end and `ongoing` of its last; evidence by D49.
- **Across runs**: `_continue_stored` with `episode_gap_hours` = the cycle (same comparison, `:986`).
- On stored rows (the probe): the same rule on `site_detector_episodes` rows, the band read from the stored
  evidence. The probe cannot see `shadow_only`; `calibration` stands for it (`site_context.py:216-217`).

#### 11.12.4 The pre-registered reading of the probe (Mac run M12)

Counts only, checked by `setpoint_probe.check_counts_only` before the file is written. One verdict word, the
first that applies:

| Word | Means | What follows |
|---|---|---|
| `no_binding` | no stored `pair_air_canopy` row with usable params, no file span, or no episode of the kind | architect pass; nothing built |
| `not_comparable` | a stored episode has no label, or the out-of-fold "before" differs from the stored `week_counts` in some clean week | architect pass on the printed lines; the figures are not used |
| `no_labels` | no piece is labelled true | architect pass; nothing built |
| `piece_lost` | a piece does not lie inside exactly one joined episode | cannot happen by the rule: the probe is wrong. Stop |
| `lost_case` | a real case that passes on the pieces fails on the joined episodes | **no product task**; architect pass with the case lines |
| `wider` | a real case matches more episodes after the join than before (a joined episode reaches a window no piece reached) | **no product task**; architect pass |
| `no_gain` | R02's matched count of the kind is not lower after the join | nothing built: the rule does not join what the brief asked about |
| `go` | every piece covered, no case worse, R02's count of the kind lower | `T-MG-2` may be dispatched. With `budget_flip` true (F40), its PR also waits for Eugene on that sentence |

Reported on every word, and no condition of it: R02, R03, R11, R12 before and after (kind and total, result);
pieces by label (true, false, unclear; the rules of ADR-047 D4 on this run's rows, as D40) and how many of
each lie in a joined episode of two or more; joined episodes by what they hold (`true_only`, `with_true`,
`false_only`, `unclear_only`, `false_and_unclear`); the length band of each joined episode of two or more
pieces; the silences between neighbouring pieces in bands; joins of opposite residual sign; neighbours within
a cycle that are **not** joined because the band differs; per clean week, out of fold: stored, pieces, joined;
`budget_met_before`, `budget_met_after`, `budget_flip`; for every other site kind the silences between
neighbouring rows of one binding in the same bands (F36). **41 true, 118 pieces, 43 in R02 are M11's and the
score's figures and no target. Nothing of MG1 changes after the run, on any word.**

Expected by the architect (reasoning, not measured): `go`; R02 stays `fail` (F38).

#### 11.12.5 Answer 2: calibration, F22 and the budget

- **F39. The weeks an alert row blocks do not change (F22).** A week is blocked when an alert-mode row
  **overlaps** it (`site_detection_data.py:323-333`), not by onset. A joined row covers its pieces and silences
  of at most a day. A week is seven days: every week the joined row overlaps holds part of a piece, which
  blocked it before. Deduced, not measured; M13 step 3 measures.
- **F40. The budget gets easier to meet; this is a behaviour change.** Out of fold, each clean week is one
  frame, so pieces join inside a week only; the count falls or stays (D48). A binding held in `shadow` for
  "budget not met" can become `alerting` where the kind's switch is `True` and no force-off holds. The
  demotion (more than 3 alert rows by onset in each of the two newest weeks, `:1086-1110`) also counts joined
  rows: at tenant_1 the binding ends "shadow: over budget" today because of the nightly rows (trace A-F4);
  joined, it may stay `alerting`. **In production nothing shows while the force-off lists the pair kinds
  (log entry 36). The day that variable changes, the joined counts decide the state.**
- **F41. `k` and the window do not move** (D44). A task test pins it.
- **F42. Shadow rows still block nothing.** In production the joined rows are shadow rows.

#### 11.12.6 Answer 6: what is lost, and what changes for the grower

**Lost: nothing real, by the rule's form.** Every alert sample of today lies inside an episode after the join;
no episode is dropped; the probe counts it (`piece_lost`). M11's rule dropped 38 of 41 true episodes because it
was a filter. MG1 is not a filter.

What changes, listed apart; none of it is a simplification:

| # | Change | Where it shows |
|---|---|---|
| B1 | Fewer rows: nights of one condition are one row | episode list, review queue, alert rows (one `anomaly_episodes` row per joined episode) |
| B2 | The row is longer: start = the first piece's start, end = the last piece's end. **It includes the hours between the pieces, when the difference was inside its band.** The row does not say which nights | list, Monitoring band, difference chart (the chart still shows each night) |
| B3 | Numbers on the card are averages over the pieces; the duration is the whole span | evidence card |
| B4 | One LLM explanation per joined row instead of one per night. A row whose evidence changed is explained again on the next upload (ADR-037) | explainer; fewer calls. How the pack cuts a series of weeks was not read |
| B5 | An unrelated break of the same pair that starts within a day of the last one is the same row | list |
| B6 | Budget and demotion count joined rows (F40) | binding state, wherever the force-off does not hold |
| B7 | On the timer a long piece no longer gets a new row per run (D46) | live sites |
| B8 | **Stored piece rows are not removed.** The store keys a row by onset (`site_detector_store.py:233`). After the change a new run extends the first piece's row; the rows of the later pieces stay as they are, inside it. They leave only when the site's data is cleared and uploaded again | list of a site that has old rows |

**Production today:** `SITE_DETECTOR_ALERTING_FORCE_OFF` lists the three pair kinds, so new joined rows are
shadow and not in the list. Rows written in alert mode before 29 Dec keep their mode (B8 applies to them).

Open with Eugene, not planned: whether old piece rows are removed (a deletion of rows that may carry
explanations and operator verdicts); whether the card shows the number of pieces.

#### 11.12.7 Tasks, Mac runs and pins

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-MG-1` | qa-engineer | The probe `merge_probe.py` and its tests: MG1 on the stored rows of the real upload, labels by ADR-047 D4, counts-only report, verdict word | none (tests only) |
| `T-MG-1c` | qa-engineer | Commit the M12 report as the orchestrator placed it | none (a record) |
| `T-MG-2` | ml-engineer | MG1 in `pair_checks.py` (D44 to D49), tests. STEP 0 reads the committed M12 report and stops unless it reads `go` | **B1 to B7** |

`T-MG-1c` needs `T-MG-1`; `T-MG-2` needs both merged.

**M12** (free, read-only, one upload into a scratch site; a person on Eugene's Mac; needs Eugene's typed
words; the orchestrator asks), after `T-MG-1` is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.merge_probe --out-dir "$HOME/grovsen-control-set-m12"
```

Bring back the printed lines and `control_set_merge_probe.json`; the orchestrator places it at
`tasks/m12/control_set_merge_probe.json`. The reading is the first line's `verdict=` word against §11.12.4.
M11's file could not be committed because its relay was not byte-exact (log entry 39); `T-MG-1c` therefore
accepts a file with the same parsed content and reports whether the bytes are equal.

**M13, the orchestrator's merge condition for the PR of `T-MG-2`** (free; same Mac, one session; not a
verifier check). Commands: (1) `run_all --no-switch-arms` on `origin/main` and on the branch; (2) the probe on
the branch; (3) on the branch, the same file uploaded a second time into one scratch site; (4)
`run_product_pairs` on `origin/main` and on the branch. First line that applies:

| What M13 shows | Then |
|---|---|
| `set_version` or `cases_sha256` differ between the runs, or the count of the kind's episodes on `main` (`meta.episodes_by_source`) differs from M12's piece count | not comparable; reported; nothing tuned |
| A case that passes on `main` fails on the branch, or any case matches more episodes on the branch | the PR stays open; architect pass |
| The branch's count of the kind in R02, or its total of the kind, differs from M12's joined counts; or the probe on the branch still finds pieces to join | the kind and the probe disagree; back to the architect with both counts |
| `run_product_pairs`: a fault family of a pair kind is found less often on the branch | the PR stays open for Eugene with the two reports (the gate evidence of PR-G3 moved) |
| None of the above | the PR goes to Eugene with: the R02, R03, R11, R12 lines; the joined episodes with their length bands and what they hold; B1 to B8; F40 with the binding's state on both runs; step 3's result (reported, not a condition: calibration weeks, state and row count on the second upload) |

Pins, by Grep over `src/` and `tests/` before the plan:

- **Not moved:** `merge_runs` and `SITE_DETECTOR_EPISODE_GAP_MINUTES` (pinned at
  `tests/models/test_site_detection_contracts.py:140-149`; read by `stuck_tolerant.py:382`,
  `pinned_at_limit.py:84`, `relation_breaks.py:362`, and tests of those kinds); `episodes_from_alerts`
  (`tests/models/test_site_detection_residual_rule.py`); `EPISODE_GAP_SECONDS` and
  `ANOMALY_EPISODE_GAP_SECONDS` (another path, F37); `SITE_REGIME_EPISODE_GAP_HOURS`. No constant of
  `src/config.py` is added or changed.
- **No new kind, no switch change:** the registry and switch pins (`test_site_detection_contracts.py:44-51`,
  `test_site_detection_pair_checks.py:156-158`, `test_site_detection_switch.py`, `_kill_switch.py`),
  `types.json`, `test_schema.py` and `cases.json` do not move.
- **No test pins that a pair kind lacks** `continues_episodes`, `episode_gap_hours` or `detects_with_context`
  (the two lists at `test_site_detection_pinned_at_limit.py:384` and `_setpoint_check.py:304` are about their
  own kinds).
- **May move, in the scope of `T-MG-2`:** `tests/models/test_site_detection_pair_checks.py`,
  `test_site_detection_pair_context.py`, `test_site_detection_crop_assumption.py`, only where a test fails for
  the one reason that two of its episodes less than a day apart are now one. 48 files under `tests/` name a
  pair kind; which of the others count pair episodes less than a day apart is not known without a run. The
  task has a stop rule for them (the lesson of ADR-115 and ADR-116). **Amended 2027-01-01 (§11.12.9):** the
  stop rule fired once; `tests/api/test_regime_periods_control_cases.py` is in scope for one closed edit.
- Research code with its own 60 min (`tests/research/injection/test_metrics.py:69`, `lstm/score_detector.py:62`,
  `relation/rule_v2.py:71`) merges its own alerts and is not the product's gap. `run_product_pairs` counts the
  product's rows: M13 step 4.

#### 11.12.8 Limits

- Nothing was run. No count here is measured by this pass.
- MG1 was chosen after the trace showed nightly pieces: not a blind rule. It types no number and reads no
  label; M12 is its only test, on one site, one file, one binding.
- "One day cycle" joins any two episodes of one pair within a day, related or not (B5). At a site with a
  noisy pair the joined episode can run for weeks and holds false pieces with true ones; the probe counts what
  each joined episode holds, and the labels are rules, not a person's judgement (ADR-047).
- Across runs the join is by time only: the band and the marked period are not checked there, and a row left
  ongoing is continued from its `updated_at` (the limit of §11.8.9 Decision 3).
- `pair_psychrometric` and `pair_redundant` get the rule unmeasured (D47).
- The generated cases are not scored by the probe; M13 step 1 scores them.
- How `run_product_pairs` matches an episode to a fault was not read. A joined episode keeps its first piece's
  `detected`; a fault that begins within a day after an earlier piece is then "detected" before it began.
  M13 step 4 measures; the reading is fixed above. **Read on 2027-01-01 after M13: §11.12.10.**
- Not verified (no shell): that `slope_probe.py` on `origin/main` offers reusable functions for the binding,
  the labels and the fold loop (`T-MG-1` reads it in STEP 0); that the stored evidence of every pair row holds
  `k` and `window_minutes`; which existing tests fail under MG1; the Mac paths (those of `T-SL-1`).
- No score and no test count is briefed.

#### 11.12.9 Amendment (2027-01-01): the regime control test of the deleted period reads how far the pair rows reach into the block, not their onsets

On the orchestrator's brief `analysis/detection-refactor/t-mg-2-scope-brief-2026-01-01.md`. Amends `T-MG-2`
only (one path added to `files_scope`, one passage added to `spec`, one acceptance criterion amended and one
added, `notes`). Rule MG1 (§11.12.3), D43 to D51, M13 and its reading, and every other task are unchanged. No
production flag is touched.

**What the worker found** (`tasks/done/worker-T-MG-2.json`, status `blocked`, commit `f53fedef` on
`agent/T-MG-2`; every figure in this paragraph is the worker's, 2027-01-01). STEP 0 passed (a) to (h); MG1 is
built with its eighteen tests; no existing test in scope needed an edit. The run of the spec: 1 failed,
1217 passed, 3 skipped. The one failure is outside `files_scope`:
`tests/api/test_regime_periods_control_cases.py::test_deleting_the_period_brings_the_crop_check_episodes_back_and_removes_the_activity_episodes`.
After the period is deleted, the block's pieces are one ongoing row (29 pieces) with its onset 15 minutes
before `BLOCK_START`; `crop_check_in_block` (`:368-369`) counts `pair_air_canopy` rows by onset inside the
block and finds none (`:582`). No piece is lost. The worker stopped by the STOP RULE.

**Why only this test** (read, not run: the architect has no shell). The three states of the row that starts
before the block:

| State | Rows of `pair_air_canopy` that touch the block | How it comes about |
|---|---|---|
| Stored week by week (`_store`, `:120-137`), no period | one row with its onset before the block, and rows with onsets inside it | Each block week is its own timer run. A stored row left ongoing has no `end_ts`, so its reference is `updated_at` (`site_detection_runner.py:960`), the wall clock of the test run; the case's data is dated 2032, so `onset <= reference + gap` (`:986`) is false and the next week's chain is a new row. This is the limit of §11.12.8 ("a row left ongoing is continued from its `updated_at`"), and it is why the four preconditions `assert crop_check_in_block(...)` (`:455`, `:465`, `:529`, `:597`) still hold |
| Period marked | one row, onset before the block, holding the first night only | `reconcile_regime_episodes` deletes the rows with an onset inside the period (`regime_apply.py:130-141`). The run that follows joins no piece outside the period with one inside (D45), drops the chain inside (runner `:1036-1043`) and writes the first night's piece on its stored onset; the upsert replaces `end_ts`, `is_ongoing` and `evidence` (`site_detector_store.py:274-283`). The test file's docstring already says this row stays (`:21-24`, ADR-107 D6) |
| Period deleted | one row, same onset, ongoing, all pieces | one run over the whole block (`regime_apply.py:203-211`): one chain |

**The brief's proposed assertion is corrected here.** The brief asks to count rows that overlap the block and
says "when the period exists, none". That is not so: the first night's row overlaps the block while the
period is marked (second line of the table, and `:21-24` of the test file). A plain overlap count is not
empty in the marked state, so `assert overlapping(rows)` after the deletion could not fail: a vacuous test
(lessons: "Vacuous tests passed review"). The assertion must compare the two states.

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D52 | The assertion after the deletion | A new helper `crop_check_reach(rows)`: the latest end, cut at `BLOCK_END`, of a `pair_air_canopy` row whose onset is before `BLOCK_END` (a row without an end reaches `BLOCK_END`); `BLOCK_START` when there is none. `marked_reach = crop_check_reach(marked)` is read while the period exists; after the deletion `assert crop_check_reach(rows) > marked_reach` replaces `:582`, with the same message. **Why it keeps the meaning:** "the episodes come back" means the crop check reports block nights again that it did not report while the period stood. With pieces (`origin/main`) the later nights are rows of their own and the reach grows; with MG1 the one row grows from the first night to the whole block. It holds under both, and it fails when nothing comes back (equal reach) | **Rows that overlap the block, not empty** (the brief): true in the marked state too; cannot fail. **`evidence['pieces'] > 1` on the row**: pins MG1's evidence key in a regime test and says nothing on `origin/main`'s form. **A probe time** (for example 03:00 of the block's last night is covered): a typed time; which nights the rule reports on this fixture is not measured. **Covered hours of the block (union of the rows)**: the same verdict with more code. **Changing the fixture so that the first piece starts inside the block**: a test input changed to avoid the join; forbidden by the task |
| D53 | The marked-state assertions stay by onset | `crop_check_in_block(...) == []` (`:479`, `:538`, `:551`, `:574`, `:603`) and the helper are not changed: ADR-107 D6 is a rule by onset, and the tests pin it | Replacing the helper in every test: five more edits to assertions that pass, and the `== []` form by overlap would fail on the first night's row, which is there by design |
| D54 | Owner of the edit | `tests/api/test_regime_periods_control_cases.py` enters `T-MG-2`'s `files_scope`; the ml-engineer edits it. `tests/` is qa-engineer's row, and `CLAUDE.md` lets a worker include the tests of its own change when `files_scope` lists them: the assertion moves because of this change and must move in the same commit (the pattern of ADR-115 D1, ADR-116 D1) | A qa-engineer task: neither branch is green alone |
| D55 | The edit is closed | Four things, nothing else in the file: the helper after `crop_check_in_block`; the line `marked_reach = ...` after `:574`; the replaced assertion at `:582` with a comment naming this section; one sentence added to the module docstring after `:24` saying that since MG1 the nights of an unmarked block read in one pass are one row with that early onset, so the test of the deleted period compares reach. No other test, helper, fixture or input changes; no skip, no xfail | Leaving the docstring: it explains the onset of the first row and would not say why one test reads spans |

**What the changed test now also measures.** If, under MG1, the row that starts before the block were not cut
back to its first night when the period is marked, `marked_reach` would be `BLOCK_END` and the assertion would
fail. The onset assertions of D53 cannot see that case. If it fails for that reason the worker stops and
reports; nobody tunes the test or the rule.

**Other places that read pair episodes by onset, count or equality** (Grep over `tests/` and `src/`,
2027-01-01, for the three kind ids, the class names, `detector_series`, `duration_hours`, `sample_count`,
`onset` comparisons and episode counts; 48 files under `tests/` name a pair kind). "Green" is the worker's run
on `f53fedef`, not the architect's.

| Place | What it reads | Under MG1 |
|---|---|---|
| `test_regime_periods_control_cases.py:582` | pair rows by onset in the block, after the deletion | **fails; D52** |
| same file `:455`, `:465`, `:529`, `:597` | the same helper, as a precondition, on the week-by-week store | green. Holds through the `updated_at` limit above: if that limit is ever removed, or the fixture is stored in one pass, these four fail the same way and take D52's form |
| same file `:479`, `:538`, `:551`, `:574`, `:603` | no pair row with an onset in the marked block | green; D53 |
| `tests/api/test_site_detection_agreement.py:363`, `:377-380` | a pair row with its onset in the fault window; rows of one binding do not overlap | green. One offset of six hours (`:84`): one piece. The no-overlap check would see old piece rows inside a joined row (B8); its fixture has none |
| `tests/api/test_site_detection_alerts.py`, `_invariance.py`, `_runner_context.py`, `test_detector_evidence_e2e.py`, `test_detector_series_api.py`, `test_site_detector_mute_api.py`, `test_site_detector_store.py`, `tests/api/llm/test_f1_site_detector*.py` | pair rows by id, mode, order by onset, evidence keys | green (all selected by the run's `-k`) |
| `tests/models/test_site_detection_pair_checks.py`, `_pair_context.py`, `_crop_assumption.py` | episodes of `detect`, counts and spans | green with no edit (42 passed); already in scope |
| `tests/research/control_set/`, `tests/research/product/test_run_product_pairs.py`, `test_real_data_check.py` | stored rows and hand-made rows | green |
| `tests/api/test_anomaly_episode_spans.py`, `test_anomaly_episode_verdict_field.py`, `tests/api/kb/test_seed_content.py`, `tests/vendors/test_channel_roles.py`, `tests/research/kb_eval/`, `kb_retest/`, `relation_graph/test_breaks.py`, `tests/research/product/test_humidity_ideas.py`, `test_product_faults.py`, `test_real_data_recheck.py`, `test_recheck_followup.py`, `test_season_rest_read.py`, `test_season_rest_fault.py:661-683` | hand-made rows with a pair id, ids in a set, the plan, calibration rows | safe by reading the hits: no `detect` of a pair kind feeds an episode comparison. Not all of them were in the worker's run |
| `tests/research/product/test_season_rest_snapshot.py` | the snapshot built twice and compared with itself | safe by its head (`:1-60`); the rest of the file was not read |
| `tests/research/product/season_rest_read.py:203-221`, `real_data_recheck.py:469`, `recheck_followup.py:200` | pair episodes of a new run equal to a stored earlier run by (binding, onset, end) | **will differ by design on the next Mac run against a report made before MG1.** Not in CI (their tests use hand-made rows). A reading for the orchestrator, no edit |
| `src/`: runner `:1036-1043`, `regime_apply.py:131`, `site_detection_data.py:145-166` (by onset); `:323-333` (by overlap, F39); the budget and demotion counts (F40); `episode_repeats.py:148-158` (distinct onsets) | stored rows | read in §11.12.2 to §11.12.6, except `episode_repeats.py`: a repeat count over distinct onsets falls with the rows (B1); not read further |

Limits of this amendment:

- Nothing was run. The table's second column is read from the code; "green" is one worker run that selected
  tests by keyword, and the CI full suite has not run on the branch. The STOP RULE stays in force.
- `crop_check_reach` treats a row without an end as reaching `BLOCK_END`. A pair row left ongoing by the
  upload of the clean weeks would give both states the same reach and the test would fail, not pass. None is
  expected on this fixture; not measured.
- **Found while reading, not planned, for Eugene with the PR text (it belongs beside B2 and B8):** the regime
  pass removes a crop-assuming row by its **onset** (ADR-107 D6). With pieces, at most one night's row
  straddles the start of a newly marked period. With MG1 a joined row may have begun days before the period
  and cover all of it. It is shortened only if the run over the touched span finds a piece of the same chain
  before the period's start inside its frame (as in the control case, where the period starts with the
  condition); otherwise the stored row keeps an end inside or after the marked period. Not measured, no task:
  the fix, if wanted, is in `regime_apply.py` (backend) and needs a decision on what "contradicted" means for
  a row that spans a period.

#### 11.12.10 Amendment (2027-01-01): the recall drop of M13 step 4 is a fault absorbed into an earlier row, not a lost detection; it is measured by span before anything changes (`T-MG-3`, `T-MG-3c`; Mac run M16)

On the orchestrator's brief `analysis/detection-refactor/mg1-recall-brief-2027-01-01.md`. Plan only. **Rule MG1
(§11.12.3), D43 to D55, the readings of M12 and M13 and the task `T-MG-2` are not changed.** PR 479 stays where
M13's reading put it: open, for Eugene, with both reports. This amendment adds one measurement (tests only) with
its own reading. No production flag is touched.

The architect has no shell: nothing was run. Read for this pass: the brief;
`tests/research/product/run_product_pairs.py` (all), `site_run_detector.py` (all), `product_faults.py:60-200`,
`run_product_stuck.py:120-140`, `:395-415`; `tests/research/injection/detector_api.py`, `metrics.py`, `weeks.py`
(all), `faults.py:1-175`; `tests/research/product/test_run_product_pairs.py:1-135`, `:180-213`; on the branch
(worktree `.claude/worktrees/T-MG-2`, `agent/T-MG-2`) `src/models/site_detection/pair_checks.py` (all),
`residual_rule.py:160-228`, `src/api/services/site_detection_runner.py:1005-1074`,
`site_detector_store.py:234-286`; on this checkout `src/api/services/site_detection_alerts.py:10-90`,
`src/config.py:3129-3132`, `tests/research/control_set/score.py:71-76`. **Not read:** the M13 reports (on the
Mac, not in the repo; every M13 figure below is the brief's, 2027-01-01, `1217c6f2` against `830c1a94`);
`real_data_check.py` (it does not match episodes to injected faults: `run_product_pairs` does, through
`detector_api.evaluate`); whether the worktree's head is `1217c6f2`.

**Answer 1: (c), in a form the brief did not list.** No alert sample is lost and no episode is dropped; but a
fault whose pieces join a row that began earlier gets **no row of its own**, and the harness counts rows by the
one moment each was first detected. Part of the measured drop is the harness's own schedule meeting the rule's
cycle exactly.

- **F54. The harness matches a point, not a span.** One stored row gives one alert, at its `detected_ts`
  (`site_run_detector.py:590-597`; per listed channel, `:596`). A fault is a hit when such a point lies in
  `[fault onset, fault end + 60 min]` (`metrics.py:79-92`, `faults.py:58`). The row's onset and end are never
  read by the harness (the query selects neither, `:575-580`).
- **F55. A joined row has one point, its first piece's.** `_joined` returns `replace(first, end=..., ongoing=...,
  evidence=...)` (`pair_checks.py:283-288`): `onset` and `detected` are the first piece's (§11.12.3), and the
  store writes that `detected` (`site_detector_store.py:264`). In the harness every run deletes the scope's
  rows first (`site_run_detector.py:555-560`), so the continuation across runs plays no part. A fault whose
  first piece is not the first of its chain therefore has no point in its window. That is the limit §11.12.8
  named; M13 step 4 has now measured it.
- **F56. Nothing is dropped by the join.** `join_day_cycle` puts every episode into exactly one chain
  (`pair_checks.py:301-317`); a band or period that differs only **prevents** a join (`:307-311`). The runner
  filters that follow are the ones of `origin/main` (`site_detection_runner.py:1033-1043`), and the harness
  site has no marked period. M13 agrees: no case lost or wider, the probe on the branch finds 0 pieces to join,
  clean coincidence unchanged. So "episodes dropped by the join's band check" (the brief's b) is excluded by the
  code. **Not excluded, and it is real:** the fault is inside a longer row and no new row appears (B5 of
  §11.12.6). For a grower in alert mode that is no new entry in the list for the second fault.
- **F57. The schedule puts two injected faults exactly one cycle apart in half of the weeks.** Two events per
  clean week, on day 3 and day 5, at hours twelve hours of day apart (`faults.py:28-33`, `:167-171`;
  `product_faults.py:194-199`). For the weeks `i` (position in `CLEAN_WEEKS`) with `i % 6` in 3, 4, 5 the day-3
  hour is the later one (14, 18, 22 against 2, 6, 10). A 12 h fault (`canopy_offset`, `product_faults.py:75`;
  `level_shift`, `faults.py:93`) then ends on day 4 at the hour at which the second fault begins on day 5:
  **24 h, the cycle of D43.** By the two week lists (`weeks.py:12-14`) that is 6 of the 13 calibration weeks and
  6 of the 12 test weeks. `decouple_temp_up` is 4 h at 14:00 on both days (`faults.py:97-103`): 44 h apart,
  never within a cycle.
- **F58. At tenant_1's band the second fault's piece falls inside the cycle by 20 minutes** (arithmetic, not
  measured; it assumes the fault is beyond `k` at every sample, a 5 minute cadence, the 60 min window of trace
  A1 and the share 0.8 of `src/config.py:3132`). The first alert needs 10 of 12 samples beyond `k`
  (`residual_rule.py:181-186`): 45 min after the fault's onset; the piece's onset is one window earlier
  (`pair_checks.py:462`): 15 min before the fault's onset (the same 15 minutes the worker saw in §11.12.9). The
  first fault's last alert is 5 min after its end. So the second piece starts 23 h 40 min after the chain's end
  and joins (`<=`, `:308`).
- **F59. What this predicts against what M13 shows (the brief's figures).** By F57 and F58 the schedule alone
  loses the second fault of 6 test weeks and of 6 calibration weeks for the 12 h families, and none for
  `decouple_temp_up`. M13: test 23 to 15, 23 to 15, 24 to 16 (8 lost each); calibration 25 to 19, 26 to 17, 26
  to 18 (6, 9, 8 lost); `decouple_temp_up` test 0, 1 and 4 lost. So **most of the drop of the 12 h families has
  the size of the schedule effect, and a smaller part is not explained by it** (2 of 8 on test; all of
  `decouple_temp_up`'s): those faults joined a row that began at a piece of the data itself, or were bridged by
  one. Which events are which cannot be read from the M13 reports: they hold counts per variant, no event.
- **F60. The budget figures of M13 (test sum 11 to 9, calibration 9 to 6) are D48**: the harness counts rows of
  the clean run by their `detected` per week (`run_product_pairs.py:191-208`), and joined rows are fewer.
- **F61. The brief's side note (alert rows with `fault_type` equal to the kind: 0 of 44).** By the code this is
  the same on `origin/main` and is not an effect of MG1: `fault_type_for` returns the kind's own name for
  `setpoint_not_reached` and `pinned_at_limit` only and `unknown` for every other kind
  (`site_detection_alerts.py:75-89`, §11.10). The row's `detector` column was not read. No task.

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D67 | Next step | **Measure first, in the harness, with no product change** (`T-MG-3`; Mac run M16 on the same product code as M13). F59 is arithmetic from the code against counts; per event nothing is known. A rule variant chosen now would be fitted to a drop whose larger part may be the harness's own schedule | **A variant of MG1 now**: see the candidates below; each costs rows in R02 or shows nothing new, and none is needed if Eugene accepts B5 at its measured size. **Changing the schedule** (day 3 and day 6): the existing figures of `origin/main` would move, and a fault one cycle after another is a fair case to keep |
| D68 | The match for a row with a span | Per injected fault, two answers side by side. **`point`**: today's hit, unchanged (F54). **`span`**: a row of the check that lists the fault's channel, whose `[onset_ts, end_ts]` overlaps the fault's hit window (the overlap of the control set, `score.py:76`; a row left ongoing ends at the frame's last timestamp), **and that is not a row of the clean run** (same detector, channels, onset, detected, end). Recall keeps its name and its definition; the span answer is a second column | **Replacing the point by the span**: a joined row of weeks overlaps every window inside it, alerting or not (B2), so span alone overstates the branch; and every committed figure of PR-13 would change its meaning. **Matching pieces**: the store holds no pieces after the join, and the harness must not call `_detect_one` (a private function of `src/`). **One product run per fault**: fifty whole-year runs per variant |
| D69 | What makes the span answer safe to read | It is read **only for faults that `point` finds on the "before" arm.** Such a fault has an alert piece on `origin/main`; by D44 and F56 that piece lies inside a row of the branch, and that row differs from the clean run. So `before.point` and not `after.span` contradicts the rule's form and is a stop word. Where `before.point` is false, `span` is reported and not read | Reading `span` for every fault: the leniency of D68 |
| D70 | Attribution of a lost fault | For the covering row with the latest onset, one word for where its `detected_ts` lies: `in_window`, `earlier_injected` (in the hit window of another injected fault of the same frame), `earlier_other` (before the window, in no injected fault's window), `after_window`, `none`. Plus a report band for how much earlier the row's onset is than the fault's onset, and a flag `one_cycle_after_previous` computed from the schedule (second fault of the week, its onset not later than the first one's end plus the cycle) | Splitting by "real" and "artifact" in the harness: that is a judgement; the words are facts about rows |
| D71 | Existing figures | **Every key the report has today and the whole Markdown report are computed by unchanged lines.** The new data is one new top-level key, `span_match`, in the JSON. `SiteRunDetector.last_episodes` keeps its four-field rows (the recorder compares them, `run_product_pairs.py:169`; a test builds them by hand, `test_run_product_pairs.py:197`); the spans go to a new attribute. No file under `tests/research/injection/` is edited (`test_runner_leaves_rr1_evaluate_untouched`). The product path is not run once more (`product_path_calls` is pinned, `test_run_product_pairs.py:124`) | A flag `--match span` that changes `hits`: two meanings under one key |
| D72 | Events in a counts-only report | An event is named by its week number and its slot (1 or 2) in the week: integers the report already allows. No timestamp, no reading | Event timestamps: `detector_api.py:5-7` forbids them |
| D73 | The two arms of M16 | **One harness, two product files.** The harness is the one of `origin/main` after `T-MG-3` merged. `T-MG-2` changes one file under `src/` (its criterion 4). Arm `before`: `origin/main`. Arm `after`: the same checkout with `src/models/site_detection/pair_checks.py` taken from `origin/agent/T-MG-2`, in a scratch worktree on the Mac. The report carries the sha256 of that file, so the arm is named by content | **Merging `origin/main` into the PR branch first**: it moves the PR's head before Eugene has read M13. **Running the old harness**: it has no span |
| D74 | Owner | qa-engineer (`tests/`): `T-MG-3` (harness and comparison, with tests), `T-MG-3c` (the record of M16) | ml-engineer: no product file is edited |

**The pre-registered reading of M16.** The comparison (`pair_span_compare`) prints one word, the first that
applies, over every family, variant, check and both splits:

| Word | Means | What follows |
|---|---|---|
| `not_comparable` | the two reports differ in tenant file, seed, checks, variants, event list or calibrated `k` and window; a report lacks `span_match`; the sum of `point` differs from the report's own `hits` somewhere; or both arms ran the same product file | reported; nothing tuned; architect pass |
| `covered_lost` | a fault that `point` finds on `before` is in no changed row on `after` | contradicts D44. PR 479 stays open; architect pass with the counts. Nobody adjusts MG1 or the harness |
| `absorbed_other` | every such fault is covered, and at least one fault lost by `point` lies in a row whose `detected_ts` is not at another injected fault | B5 on the data's own pieces, now with a size. PR 479 stays open for Eugene with the counts by word and by lead band, and the question below |
| `absorbed_injected_only` | every fault lost by `point` lies in a row that began at another injected fault | the drop of M13 is two injected faults joined (F57). PR 479 goes to Eugene with that sentence and the counts; it is still B5 |
| `no_loss` | no fault is lost by `point` | disagrees with M13; reported; architect pass |

Before the word is read, the orchestrator compares the unchanged figures of the two new reports (`hits` and
`events` per variant, check and split) with M13's two reports on the Mac: if an arm differs from its M13 report,
M16 is not comparable with M13 (main moved, or the product file is not the one M13 ran) and only that is
reported. **No word merges the PR and no word changes MG1.** Expected by the architect (reasoning, not
measured): `absorbed_other`, with most lost faults of the 12 h families flagged `one_cycle_after_previous` and
worded `earlier_injected`, and the lost faults of `decouple_temp_up` worded `earlier_other`. The figures of F59
are the brief's and no target.

**Answer 2: what the measurement does to the figures of `origin/main`.** Nothing that exists moves (D71). In
the new column `origin/main` can read higher than its recall: a piece that began before a fault and was
lengthened by it is a span match and not a point match. That is reported for both arms and read for neither
alone (D69).

**Answer 3: variants of MG1, none planned.** Each is held until M16 is read and Eugene has answered.

| Candidate | What it would do | What it costs in R02 | Typed number |
|---|---|---|---|
| Join only when the next piece starts within one cycle of the previous piece's **start** | separates the two scheduled faults (36 h start to start) | a night that begins a few minutes later than the night before is no longer joined: R02 goes back toward its nightly rows. Not measured; `merge_probe` can measure it on stored rows before any build | none |
| Join only pieces that share hours of day | separates a fault at other hours | pieces of one night at different hours split. It does not separate the scheduled faults (their pieces meet in one hour, F58) nor any fault at the same hours | none |
| A cap on the chain's length or piece count | bounds how early a row can start | none until the cap | **yes: rejected** |
| No join across a "fault-like jump" | separates a new fault | unknown | **yes (a size for the jump): rejected** |
| The joined row starts at the later piece | | the earlier pieces lose their row or keep their own: no join | rejected |
| **Keep MG1; the joined row says when its last piece began** (an evidence key beside `pieces`, shown on the card) | the grower sees that an old row flared up again, and when; the harness could count it | nothing | none. Needs ml-engineer (the key) and frontend (the card); it is the open item of §11.12.6 |

The architect's recommendation: no grouping variant. If Eugene does not accept B5 as it is, the last line
first; the first line only if he wants separate rows, and then through a probe on stored rows.

**Answer 4: what the grower sees.** Two different early starts:

- **One window early, on every pair row, today.** The onset is one rule window before the first alert
  (`pair_checks.py:462`): 15 minutes before a step fault at tenant_1 (F58). Not new, not MG1.
- **A chain early, new with MG1.** A fault that begins within a day of the end of an earlier row of the same
  pair is shown as that row growing: its start is the earlier row's start, hours or weeks before, and the row
  includes the in-band hours between (B2, B5). For one condition that returns every night (R02) that start is
  the right one. For an unrelated fault it is a wrong start, and the rule cannot tell the two apart without a
  label or a typed number. The difference chart still shows each night; the row itself says `pieces` only in
  its evidence, not on the card.

The architect's answer: acceptable in shadow, which is production today (the force-off lists the pair kinds);
**not acceptable to leave unsaid where the kind alerts**, because the second fault raises no new row. The
question for Eugene, to be asked with M16's counts: *"A new fault of a pair that starts within a day after an
older episode of the same pair does not get its own row; the old row gets longer. Keep it so, show on the card
when the row last flared up, or split such rows?"*

**Tasks.**

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-MG-3` | qa-engineer | `SiteRunDetector` records each row's span; `run_product_pairs` adds `span_match` (D68 to D72); new `pair_span_compare` with the five words; tests | none (tests only) |
| `T-MG-3c` | qa-engineer | Commit the two M16 reports and the comparison as the orchestrator placed them; re-derive the comparison from the two | none (a record) |

`T-MG-3c` needs `T-MG-3`. **M16** (free, read-only, a person on Eugene's Mac, needs Eugene's typed words; the
orchestrator asks), after `T-MG-3` is merged; the commands are in the notes of `T-MG-3`.

Limits of this amendment:

- Nothing was run. F58 and F59 are arithmetic from the code and the brief's counts; the tenant file's cadence,
  and that the calibrated window in M13 was 60 min, are taken from `faults.py:55` and trace A1, not measured.
- The span answer cannot prove that a fault made an alert piece on the branch; D69 leans on D44 and on the
  tests of `T-MG-2` that pin it. A fault that `point` misses on `origin/main` is outside the reading.
- One site, one file, one binding; `pair_psychrometric` and `pair_redundant` are inactive there (the brief).
- On the timer a joined row is continued from stored rows (D46); the harness uploads once and does not measure
  that path. What a grower is told when a stored row grows (B4, the explainer) was not read.
- D73 holds only while `pair_checks.py` on `origin/main` is the file of `830c1a94`; the orchestrator checks it
  before M16 (notes of `T-MG-3`).
- No score and no test count is briefed.

### 11.13 Amendment of 2027-01-01: a norm by regime for the air-canopy pair and for the pipes, measured offline first (rules RN1 and RP1; probes `T-RN-1`, `T-RN-2`; records `T-RN-1c`, `T-RN-2c`; Mac runs M14 and M15)

Goal: the brief `analysis/detection-refactor/regime-norm-brief-2027-01-01.md`. Decision source: Eugene, 31 Dec
(«Так погоджую»), step 2 of the agreed order: «Норма за режимом для труб і пари „повітря і листок“. Для пари
враховуємо сонце й вологість, а не лише годину доби. Прогнозу для неї ще немає, спершу міряємо.» One change
at a time; production untouched without his typed word.

Plan only. The architect has no shell: nothing was run, `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable. Rule MG1 (§11.12, PR 479) and the
result of M11 (§11.11) are not touched.** Read for this pass: the brief;
`research/anomaly-literature-full-study-2026-12-31.md` §3, §5, §6 and
`anomaly-literature-supplement-2026-12-31.md` (all); `decisions-log-2026-12-24.md` entries 30 to 39; §4, §9,
§11.11, §11.12 of this ADR; ADR-048 §1 to D3 and §9.1; ADR-055 §4; ADR-016 §1.5, §2.1; ADR-064 §14.4 (the
lines on tenant_1's nodes); `src/models/site_detection/pair_checks.py`, `residual_rule.py`, `site_context.py`,
`relation_catalogue.py`, `registry.py` (all), `stuck_tolerant.py:40-139`, `:870-1200`, `regime_activity.py`
(the pipe lines), `src/vendors/channel_roles.py:1-140`, `src/config.py` (the constants named below);
`tests/research/control_set/slope_probe.py:1-100`, `:300-610`, `merge_probe.py:220-280` and the names of both,
`cases.json` (all), `tests/research/product/real_data_check.py:560-720`, `:770-885`, `:960-1073`,
`tests/research/results/real_data_check.md`, `product_pairs.md`, `control_set_merge_probe.json` (all),
`tests/research/relation/tables/tenant_1_s_roles.json`; the task records `T-SL-1`, `T-SL-1c`, `T-MG-1`,
`T-MG-1c`, `T-MG-2`.
**Not read:** the KPI report with changes C1 to C9 (artifact `EogxAf1dh6zEmy2A3SDU5e`): the architect cannot
open it; what the brief says of it is taken as the brief's. The papers themselves (only the two study files).
`setpoint_check.py`, `pinned_probe.py`, `episodes.py` and `score.py` beyond their names; the M11 report (not
committed, log entry 39); the Mac's files. The checkout read has no MG1 in `pair_checks.py`, which agrees with
"PR 479 open"; both probes below are written to read the same whether or not it is merged (D60).

**How Eugene's sentence is read (the architect's reading, said so that it can be corrected).** «а не лише
годину доби» = "not only the hour of day": the hour **stays** in the norm and sun and humidity are added to
it. «Прогнозу для неї ще немає» = nobody has a figure for what the change would give; so no figure is promised
here and the first task is a measurement.

#### 11.13.1 Answer 1: what the regime can add, and which variables the file holds

- **F43. What the hour-of-day band cannot see.** The band compares a sample with the same UTC hour of the
  clean weeks (§4). The hour stands in for the sun. It stops standing in for it in three ways: the day gets
  shorter after the clean weeks end (the calibration weeks of the real file are 32 to 44, that is August to
  early November; 49 of the 118 episodes sit in four joined chains of weeks 45 to 48, almost all `unclear`,
  `control_set_merge_probe.json`); a dull day and a bright day share one hour bucket; and at night the hour
  says nothing about what moves the leaf against the air. This is the cause the study calls number 1 (a norm
  from the wrong regime; supplement lines 11, 23, 39 to 40).
- **F44. Sun and humidity are physically the right first pair by day.** Radiation warms the leaf above the
  air; transpiration cools it, and transpiration falls as the air gets humid. **By night the sun is zero**, so
  of Eugene's two variables only humidity can describe a night, and the episodes of this kind are mostly
  nightly (F34). What else moves a leaf against the air at night is in the file too: the outside temperature
  (a cold roof), the screen, the pipes. They are measured as single-variable arms (D57), not put into the
  rule.

Candidate variables, by inventory role and quantity (`channel_roles.py:69-133`; the 13 keys of tenant_1's
Connext header, `tenant_1_s_roles.json`, ADR-041 line 52; the real file's nodes as ADR-064 §14.4 lists them):

| Variable | Channel at tenant_1 | Role / quantity | In the file | Used by RN1 |
|---|---|---|---|---|
| Sun | `light` (the **meteo** sensor, outdoor: ADR-016 §1.5, ADR-038) | `exogenous_weather` / `global_radiation` | yes | **primary arm**, and alone |
| Humidity | `humidity` | `indoor_sensor` / `relative_humidity` | yes | **primary arm**, and alone |
| Outside temperature | `outdoor_temp` | `exogenous_weather` / `air_temperature` | yes | alone (second reading) |
| Screen | `measured_screen_1` | `actuator_state` / `screen_position` | yes | alone (second reading) |
| Ventilation | `measured_leeward_vent_2` | `actuator_state` / `vent_position` | yes; still in 0.967 of the test-week windows (ADR-064 §14.4) | alone (second reading) |
| Heating state | `measured_pipe_1_temp`, `_2_temp` | `heating_circuit` / `pipe_temperature` | yes, as pipe temperature only | alone, first pipe (second reading) |
| Wind | `wind_speed` | `exogenous_weather` / `wind_speed` | yes | alone (second reading) |
| Rain | `rain` | weather, **no quantity** in the role map | yes | **out**: cannot be found by quantity |
| Humidity deficit | `measured_hd` | derived from air temperature and humidity at this site (`product_pairs.md:13`) | yes | **out**: it restates the air temperature |
| Heating setpoint | `calculated_heating_temp` | `setpoint` / `heating_temperature_setpoint` | yes | in RP1 (pipes), not in RN1 |
| Light **inside** the house (PAR) | — | — | **missing** | out |
| A valve, pump or boiler state; a **pipe setpoint** | — | — | **missing** | out |
| Outside humidity; CO2; a second indoor air, leaf or humidity sensor | — | — | **missing** | out |

The inventory of the Mac's file is not read by the architect. The probe finds every variable by role and
quantity in the scratch site's own inventory and reports which it found; a variable the file does not hold
gives no arm.

#### 11.13.2 Answer 3: what exists for pipe temperature today, and what "norm for pipes" means here

| What | Where | What it is | State |
|---|---|---|---|
| `stuck_tolerant` on each pipe, with the heating-rest excuse | `stuck_tolerant.py:882-1015`, ADR-055 §4 | A **stuck** check. A flat pipe is excused while heating is not demanded (air above the heating setpoint by more than the air's noise floor, else outside warmer than inside). This already is a regime, but for flatness only | shadow; forced off in production (log entry 36). By our rules 7 + 11 true against 4 + 21 false after the excuse (§9 item 2) |
| `activity_in_empty_house`, activity `pipe` | `regime_activity.py:204-209`, `config.py:3048` | Pipe at least 5 °C above the air inside a period marked empty. A typed value; acts only in marked periods | forced off |
| `setpoint_not_reached` | `setpoint_check.py` | Air against the **air** heating setpoint. Reads no pipe | shown (§11.10); R14 passes |
| Catalogue lines `pipe_heats_air`, `heating_setpoint_drives_pipe`, `pipe_dries_air` | `relation_catalogue.py:165-206` | Data. No detector is registered for them (`:11`), and on the real file the pipes had no confirmed link (ADR-064 §14.4) | not a detector |
| Rolling z on pipe columns | §11.7 | Narrowed to air temperature and humidity; pipes no longer alert there | R05 |

- **F45. No detector holds a norm for a pipe today.** There is no band, no residual and no expected level for a
  pipe temperature anywhere on the site-detector path. The file holds **no pipe setpoint** and no valve state,
  so "the pipe follows what the controller asked of it" cannot be checked: that variable is out.
- **F46. So "norm by regime for pipes" is read here as the smallest thing the file can carry:** the level a
  pipe holds **above the air** (`pipe − air`, the quantity `regime_activity.py:207` already uses), normal for
  the hour of day and for the heating regime *demanded* / *not demanded*. The regime is the product's own
  definition (ADR-055 §4.2) with the margin the product already calibrated; nothing is typed.
  **This is the architect's reading of one word of Eugene's.** If he meant the stuck excuse of row 1, or a
  pipe against a pipe setpoint, `T-RN-2` is not dispatched; nothing else of this section depends on it.
- **F47. What the pipe measurement is for.** Not a new alert. It answers two questions nobody has measured:
  can this site's clean weeks teach a pipe level per heating regime at all; and, in the one confirmed heating
  event (R14, 12 Nov to 25 Dec, air far below its setpoint, "cause open"), were the pipes below their usual
  level for a demanded regime (heat was not delivered) or above it (heat was delivered and not held)? Either
  answer is evidence about "can the operator trust the control"; neither is built into the product here.

#### 11.13.3 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D56 | Where the norm by regime sits | **Two offline probes**, `tests/research/control_set/regime_probe.py` (pair) and `pipe_regime_probe.py` (pipes), in the pattern of `slope_probe.py` and `merge_probe.py`. No file under `src/` changes | **A switch on the kind, off by default**: something new that stays switched off (Eugene, 23 Dec). **A product change now**: no measurement says it loses nothing real. **A shadow kind for pipes**: a new type of §3.1 is Eugene's decision (§9), and nothing has been measured |
| D57 | The form of the norm (pair) | **The hour table stays; each hour's clean samples are split in two at their own median**, first by sun, then by humidity (rule RN1, §11.13.4). The verdict is read on that arm, `hour_sun_humidity`, because it is Eugene's sentence. Second readings, no condition of the verdict: the hour with **one** variable, for each variable of §11.13.1 the inventory holds; and one arm **without** the hour (`sun_humidity`: the sun ranked into as many cells as the hour table has buckets, ties merged, then the humidity split) | **A regression of the gap on sun and humidity**: a forecast model, a second implementation of a relation (§6 R1) and more moving parts than a table; Eugene asked for a norm. **Bins at typed radiation or humidity levels** (for example 200 W/m², 85 %): typed numbers where the site's clean data give the cut. **More than two sides per split**: a count nobody can derive; two is the smallest split there is. **Replacing the hour by the sun** as the rule: against "not only the hour"; measured as a second reading because it is the form that follows a shorter day (F43) |
| D58 | When a split is made | Only when **each side holds finite clean residuals from at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` distinct clean weeks** (the product's own number for "enough weeks to calibrate", `config.py:2978`). Otherwise the cell keeps its parent's centre and scale. A night hour, where every sun reading is the same, is therefore not split by sun and is still split by humidity | **A minimum sample count**: a typed number. **No condition**: a side with a handful of samples gives a scale of a few values, and the floor would then decide the alert |
| D59 | The rule after the norm | **The product's own, unchanged**: out-of-fold `z` per clean week, the window and `k` chosen by `calibrate_k` against the same budget, `persistent_alerts`, `episodes_from_alerts`, the onset one window before the first alert sample (`pair_checks.py:269-286`, `:316-332`). Cuts, centres and scales of a fold come from the other weeks only. So an arm differs from today in the table and in nothing else, and **`k` is re-chosen per arm**: a tighter norm can give a lower `k` and find more, not fewer | **Keeping today's `k` and window for every arm**: the budget would no longer hold on the clean weeks of an arm; the comparison would favour whichever table is wider |
| D60 | What the arms are compared with | The probe's own **`hour` arm**, built with `residual_rule.hour_scale` and the same code path as the other arms. It must reproduce the product first: its window and `k` equal the stored params', every one of its episodes lies inside exactly one stored row of the binding and every stored row holds one (so joined rows of MG1 pass, pieces pass). If not, the word is `not_comparable` and no figure is used (lesson: "reproduce the production path before trusting a harness number") | **The stored rows as "before"**: after PR 479 they are joined rows; kept / dropped would then be read on chains, and the 41 are pieces |
| D61 | Kept, dropped, new | By overlap in time. A piece of the `hour` arm is **kept** when an episode of the arm overlaps it, else **dropped**. An episode of the arm is **new** when it overlaps no piece of the `hour` arm | **By onset equality**: the window and `k` differ per arm, so onsets move |
| D62 | Labels, also of new episodes | The unchanged rules of ADR-047 D4 (`real_data_check.measure_episodes`, `classify`, P1 to P5), applied **to each arm's own episodes**, the `hour` arm included. A new episode is labelled by the same rules as any other. 41, 19 and 58 are M12's figures for the stored pieces and no target | **A label only for stored rows**: a new episode would have none, and the brief asks how they are labelled. **A new rule for "explained by the regime"**: written by the pass that wants a result |
| D63 | Pipes: the rule | RP1 (§11.13.6): residual `pipe − air`; regime per sample = the demand definition of ADR-055 §4.2 with the stored margin; table = hour, split by regime under D58; then D59. Two arms: `hour`, `hour_demand`. **No label**: no rule of ADR-047 exists for a pipe band. An episode is placed by time: in the confirmed event (R14's expected period), in a real case that expects silence on that pipe (R05, R11, R12, R13), or elsewhere | **Applying P1 to P5 to a pipe**: they are written for the canopy pair. **A new label rule**: as D62 |
| D64 | The readings, fixed before any run | One word per probe, the first that applies (§11.13.5, §11.13.6). A product change may be **planned** only on `go`, by an architect pass, with Eugene's gate | Reading the printed lines first and choosing the rule after |
| D65 | Owner | **qa-engineer** for the four tasks: `tests/` is its row; the row "ml-engineer (research)" does not name `tests/research/control_set/`. Same owner as `T-SL-1`, `T-MG-1` and their `-1c` tasks | ml-engineer: no row gives it that path |

#### 11.13.4 Rule RN1, exactly (pair)

- **Binding**, **residual** `r`, **clean weeks**: as SL1 (§11.11.3): the `Bound` of the registered
  `pair_air_canopy` detector with a stored row; `r = detector.residual(bound, frame)`; the clean weeks are the
  keys of `budget['week_counts']` of that row, each `[start, start + 7 days)`.
- **Regime channels**, from the scratch site's inventory, never by key: sun = the first usable binding whose
  quantity is in `SITE_CONTEXT_LIGHT_QUANTITIES` (the choice `stuck_tolerant.plan` makes, `:1099`); humidity =
  the first of `by_quantity(indoor_sensor, relative_humidity)`; and for the single-variable arms the first of
  `by_quantity` for (`exogenous_weather`, `air_temperature`), (`actuator_state`, `screen_position`),
  (`actuator_state`, `vent_position`), (`heating_circuit`, `pipe_temperature`), (`exogenous_weather`,
  `wind_speed`). A channel of the binding itself is never a regime channel.
- **Hour level** = `residual_rule.hour_scale` of the clean residuals: the product's table, 24 centres and
  scales with its floor.
- **A split** of a parent cell by a variable `v`: cut = the median of the finite readings of `v` over the
  parent's clean samples with a finite `r`; side `high` = `v > cut`, side `low` = `v <= cut`. **Made** only
  under D58. A made side has centre = the median of its finite clean residuals and scale =
  `RESIDUAL_RULE_MAD_TO_SIGMA` × their MAD, not below the floor of `hour_scale`
  (`RESIDUAL_RULE_SCALE_FLOOR_FRACTION` × the pooled scale, strictly positive).
- **Arm `hour_sun_humidity`** (the verdict's): per UTC hour, the sun split; inside each made sun side, or
  inside the hour when the sun split is not made, the humidity split.
  **Arms `hour_<v>`**: per hour, the one split by `v`. **Arm `hour`**: no split.
  **Arm `sun_humidity`**: no hour. The finite clean sun readings are cut at their j/N quantiles, N = the number
  of rows of the `hour_scale` table, equal cuts merged; a rank cell is made under D58, else it takes the pooled
  centre and scale; inside each made rank cell the humidity split.
- **Cell of a sample** at detection: its hour (or rank cell); then the side of each made split whose variable
  is finite at that sample. A sample without a finite reading of the variable stays in the parent cell.
  `z = (r − centre[cell]) / scale[cell]`. Same-time readings only; no lag, nothing from the future.
- **Window, `k`, episodes**: D59. An arm with no window and `k` that meet the budget is **unusable**.
- **Clean weeks, out of fold** (second reading): per clean week W the arm is fitted on the other weeks
  (cuts, table, window, `k`) and detects on W; the count is the episodes with their onset in W.

#### 11.13.5 The pre-registered reading of the pair probe (Mac run M14)

Counts only, checked by `setpoint_probe.check_counts_only` before the file is written. The verdict is read on
the arm `hour_sun_humidity` against the arm `hour`; the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `no_binding` | no bound pair, no stored row, no clean week, or no file span | architect pass; nothing built |
| `no_regime_channel` | the inventory holds no usable sun channel or no usable humidity channel, or one has no finite reading in the clean weeks | nothing to measure at this site; nothing built |
| `not_comparable` | the stored params hold `seasonal` or `regime`; or the `hour` arm does not reproduce the stored rows (D60); or an episode of either arm has no label | architect pass on the printed lines; the figures are not used |
| `no_split` | no split is made at any hour: the arm is the `hour` arm | nothing built: the clean weeks cannot carry the norm |
| `not_usable` | the arm finds no window and `k` that meet the budget | nothing built: the norm by regime is noisier on clean weeks than the hour alone |
| `no_labels` | no piece of the `hour` arm is labelled true | architect pass; nothing built |
| `true_lost` | at least one true piece is dropped | **Not adopted. No product task. It waits for Eugene** with the `true_dropped` lines (week, length band, sun side, humidity side, the real cases it lies in, whether the humidity channel had an episode of its own over it) |
| `lost_case` | a real case that passes on the `hour` arm fails on the arm | no product task; architect pass |
| `silent_case_worse` | a real case that expects 0 matches more episodes of the kind on the arm | no product task; architect pass |
| `no_gain` | the arm holds no fewer episodes labelled false or unclear than the `hour` arm (each arm by its own labels, whole file) | nothing built |
| `go` | none of the above | **A product change may be planned** (§11.13.7). It is not built by this pass |

Reported on every word, and no condition of it: per arm (every arm of D57) usable, the window as a band word,
whether `k` is lower, equal or higher than the `hour` arm's, splits made and possible, episodes, episodes by
label, kept / dropped per label, new per label, the count after a join by MG1's rule
(`merge_probe.join_pieces`), the out-of-fold count per clean week and whether the budget is met; per real case
that names a channel of the binding (R02, R03, R11, R12 among them): the kind before and after, kept and
dropped per label, new per label, result before and after; the samples of the file without a sun reading and
without a humidity reading; dropped pieces that lie under an episode of another kind on the humidity channel.
**Nothing of RN1 changes after the run, on any word. A second-reading arm is never adopted from this run: a
pass that wants another variable registers its own reading before its own run.**

Expected by the architect (reasoning, not measured): `true_lost`. "True" by rule P4 means "the gap is far from
the same hours on neighbouring days" (`real_data_check.py:693`); a bright day among dull ones is exactly that,
and it is also exactly what a norm by sun explains. The `true_dropped` lines are made to show that case apart
from the others (F48).

#### 11.13.6 Rule RP1 and the pre-registered reading of the pipe probe (Mac run M15)

- **Pipes** = every `Bound` of the registered `stuck_tolerant` detector whose stored row's params hold
  `heating_rest` with an `air` channel, a `margin` and a `setpoint` or `outdoor` channel (the product chose
  them by role and quantity, `stuck_tolerant.py:894-940`). Each pipe is measured alone.
- **Residual** `r = pipe − air` on the air channel's index.
- **Regime of a sample** (ADR-055 §4.2, `stuck_tolerant.py:994-1004`): with finite air and setpoint,
  `not_demanded` when `air − setpoint > margin`, else `demanded`; else with finite air and outdoor,
  `not_demanded` when `outdoor − air > margin`, else `demanded`; else `unknown`.
- **Clean weeks** = the keys of `budget['week_counts']` of the pipe's stored `stuck_tolerant` row.
- **Arm `hour_demand`**: the hour level; per hour one split into `demanded` and `not_demanded`, made under
  D58; an `unknown` sample stays in the hour's cell. **Arm `hour`**: no split. Then D59, by the same functions
  as RN1.
- **Place** of an episode: `in_event` when it overlaps the expected period of case R14; else `in_silent_case`
  when it overlaps the expected period of a real case that expects 0 and names the pipe; else `elsewhere`.
  **Sign**: `below` or `above` by the sign of its mean `z`.

Counts only. The verdict is read on `hour_demand` over all pipes; the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `no_binding` | no pipe with such a stored row, no clean week, or no file span | nothing to measure; nothing built |
| `no_split` | at no pipe and no hour is the split made: the clean weeks do not hold both regimes | nothing built: this file cannot teach a pipe level per regime |
| `not_usable` | at no pipe does the arm find a window and `k` that meet the budget | nothing built |
| `silent_case_hit` | the arm has an episode `in_silent_case` at some pipe | nothing built: it would alert in a week Eugene confirmed as normal |
| `no_signal` | no pipe has an episode `in_event` | nothing built: the band says nothing on the one confirmed heating event |
| `go` | none of the above | **Eugene is asked one question with the counts**: is a check "pipe outside its usual level for the heating regime" wanted as a kind? It would be a new type of §3.1 and his decision (§9). Nothing is built from `go` |

Reported on every word: per pipe and arm usable, the window band, splits made and possible, episodes by place
and by sign, the out-of-fold count per clean week, the budget; per pipe the hours of R14's period by regime
(`demanded`, `not_demanded`, `unknown`) and, of the `in_event` episodes, how many are `below` and `above`
(F47). **Nothing of RP1 changes after the run, on any word.**

#### 11.13.7 What is lost if the norm by regime is adopted

**It must be nothing real, and that is not shown.** By the rule's form (reasoning, not measured):

- **F48. A norm by regime removes episodes on purpose.** A gap that is usual for that much sun and humidity is
  no longer reported. That is the gain when the cause is the weather, and the loss when the cause is real and
  moves the regime variable too. M14 counts both and cannot tell them apart; the labels are rules, not an
  operator's judgement (ADR-047, §9 item 16).
- **F49. The humidity channel is itself under suspicion in the weeks that matter.** R01: humidity at 100 %
  from 24 Nov to 25 Dec, "sensor probably faulty" (§11.9). That period lies inside R02's, where the pair has
  43 pieces. With the humidity split, those weeks are judged against the clean samples of the humid side. **A
  fault of one sensor would then set the norm of another check.** The probe counts dropped pieces that lie
  under an episode of another kind on the humidity channel. A product rule would need an answer to this
  before anything else (for example: no split while the regime channel has an open episode); not planned.
- **F50. The sun channel is outdoors.** It does not see the screen or a lamp. A closed screen on a bright day
  is a `high` sun sample with a shaded leaf.
- **F51. A two-way split follows a shorter day only halfway.** An hour that was light in the clean weeks and
  is dark in December lands on the `low` side of that hour, among dull autumn samples, not among night
  samples. The arm `sun_humidity` has no such limit and loses the hour's night structure instead. Which matters
  more is what the two arms show.
- **F52. What the probes cannot show:** the generated faults of `product_pairs.md` (a canopy offset 23 of 24,
  an air step 24 of 24). A sensor offset does not move the sun or the humidity reading, so by reasoning it
  stays outside any cell's band; that is not measured (F32 stands).
- **F53. Pipes: nothing is lost because nothing is changed.** RP1 adds a measurement. No pipe alert exists
  today that it could remove.

What a `go` on M14 would allow, and still need (not planned, listed so that nobody starts from `go` alone):
(1) Eugene's gate: the kind's switch is merged `True` (`config.py:3018`), and a new norm changes its episodes
wherever the force-off does not hold; it would replace the table for sites that hold the channels, with **no
switch** (nothing new that stays off); (2) an answer to F49; (3) `run_product_pairs` on `origin/main` and on
the branch, on the Mac: the recall on generated offsets and steps must not fall (as M13 step 4); (4) an
architect pass that Greps `tests/` and `src/` for every pin of the kind's params, evidence keys and episodes
(46 files under `tests/` name the kind today; the stored `hour_scale` shape of 24 and 24 is read by
`_scale_from_params`, `residual_view` and the difference chart of ADR-099) and puts them in one scope, with
the stop rule of ADR-115 and ADR-116; the edit point is `src/models/site_detection/` (ml-engineer), the runner
loads regime channels through `Bound.context_channels` (already there, ADR-048 D1), so a backend task is
needed only if `detect` must read them (today everything detection needs is frozen in params: a regime norm
needs readings at detection, which is a contract change of ADR-048 D1).

#### 11.13.8 Tasks, Mac runs and pins

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-RN-1` | qa-engineer | `regime_probe.py` and its tests: rule RN1 and its arms on the real upload, labels by ADR-047 D4, the counts-only report, the verdict word | none (tests only) |
| `T-RN-1c` | qa-engineer | Commit the M14 report as the orchestrator placed it | none (a record) |
| `T-RN-2` | qa-engineer | `pipe_regime_probe.py` and its tests: rule RP1 with the engine of `T-RN-1`; and (§11.13.10) the keyword `given_sides` in that engine | none (tests only) |
| `T-RN-2c` | qa-engineer | Commit the M15 report as the orchestrator placed it | none (a record) |

`T-RN-2` needs `T-RN-1` (it imports the engine); each `-c` task needs its probe. **`T-RN-2` is dispatched only
after Eugene has confirmed the reading of F46** (one question, the orchestrator asks).

**M14 and M15** (free, read-only, one upload each into a scratch site that is removed at the end, no paid
call, nothing written inside the repository; a person on Eugene's Mac; each needs Eugene's typed words; the
orchestrator asks), on `origin/main` after the probe's task is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.regime_probe --out-dir "$HOME/grovsen-control-set-m14"
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.pipe_regime_probe --out-dir "$HOME/grovsen-control-set-m15"
```

Bring back the printed lines and `control_set_regime_probe.json`, respectively
`control_set_pipe_regime_probe.json`; the orchestrator places them at `tasks/m14/` and `tasks/m15/` of the main
checkout. The reading is the first line's `verdict=` word against §11.13.5, respectively §11.13.6. The paths
are those of the notes of `T-SL-1`; they were not checked.

Pins, by Grep over `tests/`, `src/`, `scripts/` and `.github/` on 2027-01-01:

- **No new kind, no new source, no constant:** the registry and switch pins
  (`tests/models/test_site_detection_contracts.py`, `test_site_detection_pair_checks.py`,
  `test_site_detection_switch.py`, `_kill_switch.py`), `types.json`, `test_schema.py`, `cases.json` and
  `set_version` do not move. `src/config.py` is not edited.
- The probe modules of `tests/research/control_set/` are named only by their own files and tests and by the
  two kind tests that call the probe they belong to (`tests/models/test_site_detection_pinned_at_limit.py:306`,
  `_setpoint_check.py:227`). No test lists the modules of that directory and none reads
  `tests/research/results/control_set_*_probe.json`.
- CI's collection floor is a minimum; new tests do not touch it.
- So `files_scope` of each probe task is exactly its two new files, and of each record task its one result
  file (force-added: `.gitignore` has `results/`). **Amended by §11.13.10:** `T-RN-2` also holds
  `regime_probe.py` and `test_regime_probe.py`, for one closed edit.

#### 11.13.9 Limits

- Nothing was run. No count of this section is measured by this pass; 41, 19, 58, 118, 43 and 50 are M12's,
  the score's and the brief's figures and are no target.
- RN1 was written after M11, M12 and the trace were known: not a blind rule. It types no number and reads no
  label; M14 is its only test, on one site, one file, one binding, with 8 clean weeks from one season.
- A made side of an hour holds about a quarter of that hour's clean samples. Its median and MAD are noisier
  than the hour's; the floor and the re-chosen `k` absorb part of that and the probe cannot say how much.
- The regime is read at the same sample. Radiation warms a leaf over minutes to an hour
  (`relation_catalogue.py:148-151`); no lag is modelled.
- UTC hours, as the product (`residual_rule.py:20`).
- The labels of an arm depend on that arm's own episode set (the reference windows of P2 to P4 leave out the
  binding's other episodes), so the counts of two arms by label are not counts of the same thing twice.
- Up to ten arms are reported (the hour, seven single variables, Eugene's pair, the pair without the hour) and
  one decides. The others invite choosing after the fact; the reading forbids it.
- Whether the scratch site's inventory holds every variable of §11.13.1 under the role and quantity named, and
  whether the stored pipe rows hold `heating_rest` without a stored config (ADR-055 §4.3 says so), is not
  verified; `no_regime_channel` and `no_binding` catch a difference.
- Not verified (no shell): that `measure_episodes` labels hand-built episode rows of an arm as it labels
  stored rows (read at `real_data_check.py:976-1073`, not run); the run time (each arm re-chooses the window
  and `k` once per fold); the Mac paths.
- No score and no test count is briefed.

#### 11.13.10 Amendment of 2027-01-01: the engine takes a split by given sides (ADR-119; `T-RN-2` widened)

Source: the brief `analysis/detection-refactor/t-rn-2-scope-brief-2027-01-01.md`. The worker of `T-RN-2`
stopped, rightly: the engine as merged by `T-RN-1` (PR 481) splits a cell only at the median of a numeric
column (`regime_probe.py:255-257`), and a two-valued coding of the regime loses the split whenever the
higher-coded regime holds most of an hour's clean samples (the worker measured `(0, 24)` against `(24, 24)`
splits for the two codings of one frame). Decisions, options and the full list of gaps: ADR-119. Plan only;
nothing was run.

- **D66. One optional keyword, `given_sides` (default `()`), on `fit_cells`, `out_of_fold`, `_rule_of` and
  `run_arm`, reaching `_grow`.** For a variable word named in it, the cut of a split is the constant
  `GIVEN_CUT = 0.0` instead of the clean median: side `high` = a finite reading above 0, side `low` = a finite
  reading at or below 0, no finite reading = the parent cell. The weeks condition of D58, the centre and the
  floored scale of a made side, D59 and every other line of the engine are as they were. `_assign`,
  `standardise_cells` and `splits_of` do not change; the cells and the raw arm gain no key.
- **RN1 is the same, byte for byte.** No call of rule RN1 passes the keyword (`analyse` calls `run_arm`
  without it, `regime_probe.py:711`). With the empty default the cut is the same `float(np.median(...))` and
  no other statement changes. §11.13.4, §11.13.5, the arms and the reading of M14 stand as written; M14 may
  run before or after `T-RN-2` merges.
- **RP1 is the same rule (§11.13.6), now with a way to run it.** The pipe probe hands the engine a column
  `demand`: 1.0 where the regime is `demanded`, 0.0 where `not_demanded`, NaN where `unknown`; the arm
  `hour_demand` is `run_arm(..., variables=('demand',), given_sides=('demand',))`. Which word is coded above 0
  changes no cell and no count. "The expected period" of a case in §11.13.6 is `expected.period` as written,
  without the tolerance hours (the architect's literal reading).
- **Scope.** `T-RN-2` (qa-engineer) holds `regime_probe.py` and `test_regime_probe.py` for this edit only:
  the five functions, the constant and their docstrings; in the test file lines are added, none removed. Its
  acceptance holds the regression that RN1 is unchanged: the existing tests, and one script run on
  `origin/main` and on the branch whose printed digests (RN1's five arm shapes on a closed-formula frame, the
  report built from them, the report of fixture A) must be equal.
- **Other gaps of the same kind, closed in the task's spec** (ADR-119 D5): the engine coerces every variable
  column to a number (`regime_probe.py:204-211`), so the regime goes in as a code, not as words; `budget_met`,
  the window word and `k_against_hour` are computed by private helpers of the pair probe (`:892-899`, `:904`,
  `:933`), so the pipe module may import `budget_stats` and `meets_budget` and writes its own two word
  helpers; `run_arm` returns no `z` (`:468-489`), so the sign of an episode is read from
  `standardise_cells` on the arm's cells; its episodes are mappings, not tuples (`:453-455`); duplicated
  timestamps are dropped before the engine, as `:690`.
- **Limits.** The line numbers are of the worktree copy at `e575362b`; the main checkout read by the
  architect does not hold the file. The regression script was written from reading and not run. `GIVEN_CUT`
  is a typed number in a module whose verifier criterion said "no typed cut": it is a boundary between two
  side codes, unreachable from RN1, and is recorded here so that nobody reads it as a level of a reading.

### 11.14 Amendment of 2027-01-01: the noise type calibrated on the site's clean weeks, measured offline first (rule NC1; probe `T-NC-1`, record `T-NC-1c`, product task `T-NC-2`; Mac runs M18 and M19)

Goal: the brief `analysis/detection-refactor/noise-clean-weeks-brief-2027-01-01.md` (coordinator, 1 Jan 18:28):
the first change of the new round is to calibrate the noise stage on the site's clean weeks, for case R13.
Decision source: Eugene, 1 Jan 15:31, typed «Давай розбирати чому система пропускає конкретні ситуації, потім
запустимо повторно раунд покращень»; the ranking is `docs/refactor/why-10-cases-fail-2027-01-01.md` (C3, rank 2).
The brief's figures, not measured by this pass: control set v3 on main `ce7f9c68` 13/23, confirmed 7/14; Mac run
M17 (leave-one-out, filter and switch): without `noise` 14/23, R13 gained, nothing lost; R13 holds exactly one
`noise` row.

Plan only. The architect has no shell: nothing was run and `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable.** Read for this pass: the brief; the
analysis above (all); `row-check-A-2026-12-23.md` (all); `decisions-log-2026-12-24.md` entries 1 to 39; §2, §3.1,
§5, §6, §8.2, §9 and §11.13 of this ADR; ADR-116 (all);
`src/models/noise_detector.py` (all), `src/models/scoring/votes.py:60-180`, `:335-386`,
`window_stages.py:130-357`, `:655-691`, `profiles.py` (all), `context.py` (all), `src/config.py:1694-1785`,
`:2775-2883`, `:2965-3060`; `src/api/services/site_detection_data.py:150-428`,
`site_detection_runner.py:590-649` and its lookback lines; `src/models/site_detection/registry.py`,
`contracts.py`, `pinned_at_limit.py` (all); `tests/research/control_set/statistical_arms.py`, `switches.py`
(all), `episodes.py:1-280`, `:380-562`, `run.py:225-366`, `leave_one_out.py:196-290`, `pinned_probe.py:472-540`,
`cases.json` (R13, G03), `types.json` (the `noise` lines); `tests/research/product/real_data_check.py:1-130`
and its function list; the pin tests named in §11.14.5.
**Not read:** the M17 report (not in the repository); `src/live/scoring.py` beyond the two lines that pass the
clean windows; `cold_run_upload.py` and `upload_portions.py` beyond `:150-165` (how a noise hit becomes an
`anomaly_episodes` row, its onset and its grouping are **not known to this pass**); `slope_probe.py` and
`merge_probe.py` beyond their names; `site_detection_runner.py` as a whole; the agent files (models are those
of the table in `CLAUDE.md`).

#### 11.14.1 What the code does today (answer to "read the noise stage; does a change reach live?")

- **F62. One statistic, three settings, none from the site's clean weeks.** The statistic is the normalised
  second-difference variance of a 2nd-order high-passed window of `SEQ_LEN` rows (`noise_detector.py:119-137`;
  `config.py:206`), light excluded (`votes.py:64-66`).
  - **Upload:** `window_stages.noise_stage` (`:316-357`) takes its detector from `votes.noise_detector_for`
    (`votes.py:338-363`), which returns the fixed detector for every profile that is not `RING_CALIBRATED`.
    `BATCH_PROFILE` says `NoiseBaseline.NONE` (`profiles.py:124`), and the stage does not read that field (it
    reads `legacy_noise_rule_enabled` only, `:324`; row check A, "Other"). So upload uses the typed
    `NOISE_BASELINE_VARIANCE` (`config.py:1700-1716`), the typed ratio 10 (`:1734`), and 3 times that ratio
    where the window's mean light is above a typed 300 W/m² (`:2876-2883`; `window_stages.py:289-313`).
  - **Live:** `STREAM_PROFILE` is `RING_CALIBRATED` (`profiles.py:141`): the baseline is the median statistic
    of the live ring's recent clean windows (`calibrate_noise_baseline`, `noise_detector.py:306-390`), not
    below a typed floor (`config.py:1722-1727`), with typed ratios 20 and 30 (`:1749`, `:1782-1785`).
  - **API:** fixed baseline, ratio 10 (`profiles.py:158`).
- **F63. R8, as asked.** A change inside `noise_stage`, or of a `"batch"` value, reaches **upload only**. A
  change inside `NoiseDetector` or `noise_detector_for` reaches all three paths. Neither gives live the site's
  clean weeks: the ring is a rolling set of windows, not the weeks of `select_clean_weeks`. A registered
  site-detector kind runs after an upload has persisted **and on the 900 s timer on stored rows** (§5), so it
  reaches a live site through the runner, as every kind of §5 stage 3 does.
- **F64. The stage cannot read clean weeks where it runs.** It runs while the file is scored in portions
  (`window_rule_stages`, `window_stages.py:658-691`), before the rows are stored. The clean weeks are a query
  on stored rows and stored episodes (`select_clean_weeks`, `site_detection_data.py:336-428`). On the first
  upload of a site no clean week exists yet, and every control-set run is a first upload into a scratch site
  (`episodes.py:478-525`): **a level handed to the stage in place would change nothing the control set sees.**
- **F65. The circle.** A noise row is an `anomaly_episodes` row, and any such row blocks its week (condition
  (b), `site_detection_data.py:244-261`, `:325`). Today's clean weeks are therefore weeks in which the typed
  stage is silent, and any level learned from them is **at or below** the typed threshold of the same light
  regime. Two consequences, by reasoning:
  - a level per light regime, or per hour of day, can only **add** rows; it cannot remove R13's;
  - one level per channel can remove a row only when the row's windows are at or below the typed light
    value and their statistic lies under the largest clean daylight statistic.

  Once the typed stage no longer writes rows, the weeks only it blocked can become clean weeks, and the level
  is then learned from weeks the typed stage flags. M17's switch arm measured the score in that state, not the
  levels.
- **F66. ADR-047 D4 has no rule for a noise row.** `real_data_check.classify` knows `stuck_tolerant` and
  `pair_air_canopy` only (`real_data_check.py:78-80`, `:705-721`). "Noise rows by label" cannot be counted as
  the brief words it. The labelled set is the stuck and pair site episodes; a noise change can move them only
  through the calibration weeks (the coupling of M1 and M3).
- **F67. "Not robust" stays.** One outlier dominates a window's statistic (row check A item 3), and the
  largest clean statistic is itself set by one window. NC1 does not change the statistic.
- **F68. One season.** R13 is the week of 16 to 23 July. The runner takes the newest clean weeks
  (`site_detection_runner.py:603-637`); in every v3 probe those are weeks 32 to 44. A level learned in late
  summer and autumn is applied to July (reason 4 of the analysis).

#### 11.14.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D75 | Where "calibrated on the site's clean weeks" lives | **A registered site-detector kind `noise`** (type 5 of §3.1; the protocol of ADR-030 §4: `plan` by role and quantity, `calibrate` on clean week frames, `detect` on stored rows). The typed stream stage is not edited. Amendment 1 cut the migration of the window rules to one runner as refactoring without gain; this is not a migration for its own sake: the clean weeks exist only on the runner's side (F64) | **Hand the levels to `noise_stage`**: two owners (backend must store and pass them), nothing on a first upload, invisible to the control set (F64). **Only switch the typed stage off for upload** (what M17 measured): gains R13 and leaves type 5 with no owner on upload; the generated noise case would be found by `spike_mad` alone. **Give upload the live ring mode**: typed ratios and a typed floor, and a ring is not the clean weeks (F62). **A robust statistic**: another rule than the one asked; a later pass if NC1 reads `no_gain` |
| D76 | The level | Per channel, **one baseline and one ratio, both from the clean weeks**: baseline = the median clean statistic (what `calibrate_noise_baseline` already means); ratio = the largest clean statistic over that baseline. An alert needs statistic / baseline strictly above the ratio. No light value, no multiplier, no grid | **Per hour of day or per light side**: can only add rows (F65), with fewer samples per cell. **A ratio chosen against the budget on a grid** (`calibrate_k`): a typed grid, and the level it finds is not above the clean maximum. **A typed margin above the maximum**: a typed number. **Keeping 300 W/m² and the factor 3**: typed, tenant-fitted (`config.py:2871-2883`) |
| D77 | Window and statistic | **The stage's own**: `SEQ_LEN` consecutive finite samples of the channel, high-pass and second-difference variance as `noise_detector.py:119-137`. A window is read only when no step inside it is as long as `SITE_DETECTOR_EPISODE_GAP_MINUTES` (the product's existing "same run" gap), so a window never spans a hole in the data | **A window in minutes**: a new number. **No gap condition**: a hole inside a window reads as variance |
| D78 | Channels | Scorable `indoor_sensor` channels of quantity `air_temperature` or `relative_humidity` (the Core tier of §3.1 row 5), by role and quantity | **The stage's column names** (`temperature`, `humidity`, `co2`): names, not roles; CO2 was never measured on a fault. **Canopy temperature**: the stage does not score it today; adding a channel is a second change |
| D79 | What the probe measures | **The state the product would reach**, in two fresh child processes on the same file: arm `today` (as merged), and arm `clean_weeks` = the typed stage off through the existing `noise` switch of the control set (`switches.py:78-79`) **plus** rule NC1 applied to the stored rows with the clean weeks the runner itself chose in that upload. Both uploads (real and generated) in both arms | **NC1 on today's upload only**: its clean weeks would be today's, not the ones the product would have once the typed rows are gone (F65), and the coupling with the other kinds' calibration would not be measured. **Typed constants replaced in a child**: measures an in-place stage that F64 rules out |
| D80 | The reading, fixed before the run | Eight words in a fixed order (§11.14.4). The brief's three conditions are `no_gain`, `lost_case`, `true_lost`. **One condition is added by this pass:** `noise_missed`, when a generated case whose type is `noise` is matched by a `noise` episode today and by none in the arm. Without it, a rule that finds nothing at all would read `go`. The labelled set is the stuck and pair site episodes (F66); a true one is kept when an episode of the same kind and binding overlaps it in the arm | **`go` on the brief's three conditions alone**: "calibrated" could then mean "switched off". **A new label rule for noise rows**: written by the pass that wants a result (§11.13.3 D62) |
| D81 | The product, in two steps | **Step 1 (`T-NC-2`, planned, behind `go`):** the kind `noise`, registered last, alerting switch `False`: it stores shadow rows and changes no alert. **Step 2 (not planned here):** the typed stage stops alerting on upload. Step 2 is what removes R13's row. It reverses Eugene's decision of 2026-11-30 (`config.py:2790-2799`; §9 item 22), so it needs his typed word, and its pins could not be closed by reading (§11.14.5) | **Both steps in one task**: the brief asks for every pin up front, and for step 2 this pass can list only the ones it found. **Step 2 first**: type 5 would have no owner on upload in between; the new owner should exist before the old one leaves |
| D82 | Owners | `T-NC-1`, `T-NC-1c`: **qa-engineer** (`tests/`; the row "ml-engineer (research)" does not name `tests/research/control_set/`). `T-NC-2`: **ml-engineer** (`src/models/`, `src/config.py`), with the tests of its own change listed in `files_scope` (the pattern of T-SP-2 and T-PIN-2, ADR-115, ADR-116) | backend-engineer for the kind: the runner, the store and the alert writer are not edited |

#### 11.14.3 Rule NC1, exactly

- **Channels:** every binding of `selection.scorable(bindings)` whose (role, quantity) is
  (`indoor_sensor`, `air_temperature`) or (`indoor_sensor`, `relative_humidity`). Each channel alone.
- **Series:** the channel's finite samples in time order, the first of a duplicated timestamp kept.
- **Window** ending at sample `i`: the `N = SEQ_LEN` samples `i − N + 1 … i`. It is **valid** when every step
  between neighbouring samples inside it is shorter than `SITE_DETECTOR_EPISODE_GAP_MINUTES`.
- **Statistic** of a valid window: the variance of the second differences of the window after the zero-phase
  2nd-order Butterworth high-pass at `NoiseDetector.HP_CUTOFF`, divided by the sum of squares of (1, −2, 1).
  It equals `calibrate_noise_baseline` of that one window.
- **Clean weeks:** the weeks the runner chose for a one-channel kind on that channel in the same upload: the
  keys of `budget['week_counts']` of the stored `stuck_tolerant` row whose channels are exactly that channel
  (the source every probe of §11.9 to §11.13 uses). Each week frame is read by itself: no window crosses a
  week edge.
- **Calibration:** `baseline` = the median of the finite statistics of all clean weeks pooled; `ratio` = their
  maximum divided by `baseline`. **Usable** when at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` clean weeks hold a
  finite statistic and `baseline` is above 0; otherwise the channel has no level and the rule is silent on it
  (reason words `no_weeks`, `few_weeks`, `flat_baseline`).
- **Alert sample:** the last sample of a valid window whose statistic / `baseline` is strictly above `ratio`.
- **Episode:** the alert samples merged by `budget.merge_runs` at `SITE_DETECTOR_EPISODE_GAP_MINUTES`. Start =
  the first sample of the first alerting window; end = the last alert sample; ongoing when that is the
  channel's last sample.
- **Clean weeks, out of fold** (a second reading): per clean week, the level from the other clean weeks and
  the episodes on that week's own frame. In sample the count is 0 by the rule's form.

#### 11.14.4 The probe and its pre-registered reading (Mac run M18)

`tests/research/control_set/noise_probe.py`, two arms in fresh child processes (D79), counts only, one command.
The verdict is the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an arm gave no result, the `noise` switch is unavailable or left a typed noise episode, or the two arms differ in set version, cases hash, commit or tenant file | architect pass on the printed lines; no figure is used |
| `no_binding` | the real upload of the arm has no channel with a level | nothing built |
| `not_comparable` | a stuck or pair episode of either arm has no label | architect pass; no figure is used |
| `true_lost` | a stuck or pair episode labelled true today has no episode of the same kind and binding over it in the arm | **no product task**; it waits for Eugene with the counts per kind |
| `lost_case` | a case that passes today fails in the arm | no product task; architect pass |
| `noise_missed` | a generated case of type `noise` that a `noise` episode matches today is matched by none in the arm | no product task: the rule no longer finds the fault it owns |
| `no_gain` | R13 does not go from fail to pass | nothing built. The next candidate is a robust statistic (F67), by its own pass and its own run |
| `go` | none of the above | `T-NC-2` may be dispatched |

Reported on every word, and no condition of it:

- per arm the score; whether each upload's calibration view of the site detectors equals today's, and which
  bindings moved;
- per channel and upload: usable or the reason word, the calibration weeks, the number of clean windows,
  NC1's episodes and their length bands, today's `noise` episodes kept (an NC1 episode of the channel overlaps
  them) and dropped, NC1 episodes that are new, the out-of-fold count per clean week with today's `noise`
  episodes in that week, whether the budget is met;
- for today's `noise` episodes and for NC1's: how many lie under a labelled true, false or unclear stuck or
  pair episode on a shared channel, and how many alone. This is the reading by label that the file can carry
  (F66);
- per case with a `noise` episode in either arm, and R13: the result and the `noise` count before and after.

**Nothing of NC1 changes after the run, on any word.**

Expected by the architect: not predicted. For `go`: M17's switch arm already gained R13, so `go` needs only
that NC1 puts no episode into R13's week and still finds the generated noise case. Against: the level is
learned in another season (F68), and with the typed stage off it may be learned from weeks the typed stage
flags (F65), which could lift it above the generated fault (`noise_missed`).

#### 11.14.5 The product task, the step that is not planned, and the pins

**`T-NC-2` (ml-engineer; behind `go`).** One new file `src/models/site_detection/noise_level.py` holding rule
NC1 as the kind `noise`; one line in `registry.py` (registered last); in `src/config.py` the channel pairs
`SITE_NOISE_CHANNELS` and `"noise": False` in `SITE_DETECTOR_ALERTING_ENABLED`. No other constant; the typed
noise constants and `LEGACY_NOISE_RULE_ENABLED` are not touched. Behaviour: on every upload and on the timer,
on the api and the worker service, shadow rows of kind `noise` are stored for the two channel kinds. No alert,
no production variable, no clean week moves (shadow rows block no week, `site_detection_data.py:263-282`).

Pins of step 1, by Grep over `tests/` and `src/` for `registered_detectors`, `_DETECTORS`,
`SITE_DETECTOR_ALERTING_ENABLED`, an index from the end of the registry, and the id of the last kind:

| Place | What it pins | In `files_scope` of `T-NC-2` |
|---|---|---|
| `tests/models/test_site_detection_contracts.py:43-51` | the full registry order | yes |
| `tests/models/test_site_detection_pair_checks.py:158` | the full registry order | yes |
| `tests/models/test_site_detection_kill_switch.py:157-165`, `:170-179` | the full switch map, twice | yes |
| `tests/models/test_site_detection_pinned_at_limit.py:371-376` | the last registered kind | yes |
| `tests/models/test_site_detection_setpoint_check.py:289-293` | the last two registered kinds | yes |

Not pins (read in ADR-116 §2, not re-read): the files that compute ids from the registry or compare key sets.
`types.json` already maps the source `noise` (`:87`), and `episodes.py:224-230` gives a site row its kind id as
its source, so the set's files do not move. No `web/` file is in the task: a shadow kind reaches no card
(ADR-116 open point 3). The stop rule of ADR-115 and ADR-116 stays for any other test.

**Step 2, not planned: the typed stage stops alerting on upload** (`LEGACY_NOISE_RULE_ENABLED["batch"]`,
`config.py:2795-2799`, ml-engineer's file). It waits for M18, for `T-NC-2`, for Eugene's typed word (D81), and
for an architect pass that starts from a **measured** list of failing tests, because reading did not close it.
Found so far, for that pass:

- `tests/models/test_scoring_window_stages_b7.py:141-155` (asserts the batch profile runs the noise stage);
- `tests/parity/test_scoring_parity.py:111-125` with the comment at `:90-104` (the `noise` case agrees between
  upload and live only while upload runs the stage);
- `tests/workers/test_stat_chunk_invariance.py:566-634` (upload noise alerts across chunk sizes; it asserts
  the fixture gives noise alerts);
- `tests/research/control_set/test_leave_one_out.py:352-358` (the control child reads every switch as on), and
  the `noise` arm of `switches.py:78-79`, which would then switch nothing;
- tests that build their profile from `BATCH_PROFILE` and compare with stored output:
  `tests/models/test_scoring_stream_stages_a7.py:68-74` with `tests/fixtures/upload_stream_a7_golden.json`,
  `tests/parity/test_upload_statistical_snapshot.py:384` with `tests/fixtures/upload_statistical_snapshot.json`,
  `tests/fixtures/scoring_parity_snapshot.json`. Whether each moves was **not** established.

Twenty-two files under `tests/` (outside `tests/research/`) name `BATCH_PROFILE` or the `noise` vote; the five
bullets are the ones read.

#### 11.14.6 What a grower sees, and what the probe cannot show

| After | Upload episode list | Live |
|---|---|---|
| `T-NC-1`, `T-NC-1c` | nothing changes | nothing changes |
| `T-NC-2` | **nothing changes**: the typed noise rows are as today; the new rows are shadow | nothing changes in the alerts; shadow rows of the kind are stored by the timer |
| Step 2 (not planned) | **every typed noise row disappears**, not "fewer": R13's, the one in R01, and the ones the generated cases rest on. The kind's rows are shadow, so the grower sees **no** noise alert from an upload | the typed live vote is as today (F62): upload and live then differ for type 5, which R8 forbids as an end state |
| A later gate on the kind (not planned) | **fewer and other rows**: only windows above the site's own clean maximum, on air temperature and humidity; none on CO2. It needs Eugene's gate, the site's budget, the alert label and the card name (the work of §11.10, backend and frontend) | the same rows through the timer; the typed live vote is then a second owner, and its removal is one more decision |

What the probe cannot show:

- One file, one site, one year: the level of one greenhouse, from about eight clean weeks of one season
  (F68). Nothing about another site's budget.
- **Night sensitivity.** One level per channel is the largest clean statistic of any hour. Noise that is
  smaller than the site's clean daytime maximum is no longer found at night; the set holds one generated
  noise case, in one week.
- Whether R13's row is a real one-sample glitch (the label question L1 of the analysis). The probe counts
  rows; it does not say which side is right.
- Whether a noise row is true or false: no rule labels one (F66).
- Live: the probe runs uploads only. The kind on the timer reads short spans; its windows at the start of a
  span depend on the lookback, which is not measured.
- How the stored typed rows are grouped, and so whether "kept" by overlap is one-to-one (not read).

#### 11.14.7 Tasks, Mac runs, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-NC-1` | qa-engineer | `noise_probe.py` and its tests: the two arms, rule NC1, the labels, the counts-only report, the verdict word | none (tests only) |
| `T-NC-1c` | qa-engineer | Commit the M18 report as the orchestrator placed it | none (a record) |
| `T-NC-2` | ml-engineer | The kind `noise` (rule NC1), shadow, with its pins; STEP 0 reads the committed M18 report | shadow rows only |

| Step | Needs |
|---|---|
| Dispatch `T-NC-1` | nothing beyond this plan |
| **Mac run M18** (free, read-only, no paid call, four uploads into scratch sites that are removed) | **Eugene's typed words** (the orchestrator asks) |
| Dispatch `T-NC-1c` | the M18 file at `tasks/m18/` |
| Dispatch `T-NC-2` | the committed report reads `go` (the task's STEP 0 stops on any other word) |
| **Mac run M19** before `T-NC-2` merges (free; `run_all` on `origin/main` and on the branch) | **Eugene's typed words** |
| Step 2; any `True` for the kind; any change of `SITE_DETECTOR_ALERTING_FORCE_OFF` | **Eugene's typed word each**; none is planned or implied by `go` |

M18, on `origin/main` after `T-NC-1` is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.noise_probe --out-dir "$HOME/grovsen-control-set-m18"
```

Bring back the printed lines and `control_set_noise_probe.json`; the orchestrator places it at
`tasks/m18/control_set_noise_probe.json` of the main checkout. The paths are those of §11.13.8, not checked.

M19 (the merge condition of `T-NC-2`, in its notes): `run_all --no-switch-arms` on `origin/main` and on the
branch. Pre-registered, the first line that applies: the set version or the cases hash differ = not
comparable, report; a case that passes on main fails on the branch = the PR stays open, architect pass;
neither = the PR goes to Eugene with the count of `noise` rows per case on both sides. The branch still runs
the typed stage, so its clean weeks are today's and not the arm's: the kind's counts on the branch are
reported and are **not** expected to equal M18's, and R13 is expected to stay failing until step 2.

#### 11.14.8 Limits

- Nothing was run. 13/23, 14/23 and "one noise row" are the brief's; no count here is measured by this pass.
- NC1 was written knowing M17 and the analysis: not a blind rule. It types no number and reads no label.
- **The probe's arm and step 1 are not the same state.** The arm has the typed stage off (step 2's state);
  `T-NC-2` leaves it on. `go` therefore says what steps 1 and 2 give together. Step 1 alone does not gain R13.
- The clean weeks are read from the stored `stuck_tolerant` row of the channel. That they equal what the
  runner would hand a new one-channel kind rests on `site_detection_runner.py:601-637` as read (no season map
  in a scratch site); it is not run.
- The level is a maximum: one clean window sets it (F67). A site whose clean weeks hold one rough hour gets a
  rule that finds little.
- The added condition `noise_missed` rests on the generated cases whose `type` is `noise` (one in the set as
  read, G03).
- `lookback_hours` of the kind is the pair kinds' shared value; on a site slower than that value divided by
  `SEQ_LEN`, a timer run has no full window at the start of its span. Not measured.
- The pins of step 2 are a reading list, not a closed list (§11.14.5).
- No score and no test count is briefed.

### 11.15 Amendment of 2027-01-02: which excuse hides the jittered humidity hold (G09), and what a time cap on it would add or break, measured offline first (rule EC1; probe `T-EX-1`, record `T-EX-1c`; Mac run M20)

Goal: the brief `analysis/detection-refactor/g09-excuse-brief-2027-01-01.md` (coordinator, 1 Jan 18:28): the
first change of the new round is the time limit on the excuse that hides control-set case G09, starting with
the measurement of which excuse it is. Source of the ranking: `docs/refactor/why-10-cases-fail-2027-01-01.md`
(G09, C1, rank 1). The rule it applies is R7 of §6: "no excuse clears a flat line for an unlimited time", the
cap taken from the site's clean weeks. The brief's figures, not measured by this pass: set v3 on main
`ce7f9c68` 13/23 (M17); G09 gets 0 rows of the stuck types; `stuck_tolerant` found this variant 18/24 before
the rest-level excuses (`tests/research/results/product_stuck.md:66`).

Plan only. The architect has no shell: nothing was run and `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable, and no product task is planned**: the
brief puts it after a go word and Eugene's yes. Read for this pass: the brief; the analysis above (all); §6,
§11.9.1 and §11.14 of this ADR; ADR-102 §10; `src/models/site_detection/stuck_tolerant.py:1-130`, `:271-567`,
`:591-652`, `:669-878`, `:965-968`, `:1023-1413`; `site_context.py:76-85`, `:149-181`;
`tests/research/control_set/stuck_probe.py`, `score.py` (all), `run.py:95-366`, `episodes.py:60-184`,
`:200-561`, `generated.py:57-111`, `pinned_probe.py:455-554`, `leave_one_out.py:117-126`, `cases.json` (G05,
G09, the heads of R08 to R13, G01, G02); `tests/research/injection/faults.py:255-277`;
`product_stuck.md:40-89`; the test names of `test_stuck_probe.py`; the tasks `T-NC-1`, `T-NC-1c`, `T-NC-2`.
**Not read:** the M17 report (not in the repository); `site_detection_runner.py` (how the runner frames,
filters and stores a `stuck_tolerant` episode is **not known to this pass**); `budget.py` beyond the two
calls at `stuck_tolerant.py:1226-1227`; `schema.py`, `corpus.py`; ADR-061, ADR-090; the tests of
`stuck_tolerant`. **`tests/research/control_set/noise_probe.py` is not in this checkout although `T-NC-1` is
recorded done**: the checkout may be behind `origin/main`, so every line number below is of this checkout
and the worker finds places by content.

#### 11.15.1 What the code does today

- **F69. Four excuses clear a flat window inside `detect`; one has a bound in time.** All four only turn a
  flagged sample into a cleared one (`_decisions`, `stuck_tolerant.py:335-361`):

  | Excuse | Stored under | Clears at | Bound in time |
  |---|---|---|---|
  | pooled dwell value | `params["dwell_values"]` | `:336` | **none** |
  | season rest level | `params["dwell_values_by_season"]` | `:341-355` | `max_rest_hours` per level (`:352-354`); none for a season stored without the list (`:349-351`) |
  | limit rest (`always`, else dark or a stored band) | `params["limit_rest"]` | `:337-338` with `_explained_rest` (`:694-753`) | **none** |
  | heating rest | `params["heating_rest"]` | `:339-340` | **none**; at any level; heating pipes only |

  Three things hide a hold without being an excuse: the window is not flat (spread or persistence, `:335`),
  it holds too few samples (`:359-361`), or the run is shorter than `min_duration_hours` (`:1375-1389`).
- **F70. As the set is scored, the season block should not exist.** `run.run_arm` stores an operational
  config only when `stored_config` is given (`run.py:279-285`; the default is None), and without a season
  map `_season_rest_spec` is None (`stuck_tolerant.py:1033`). By reading, "a season rest level" cannot be
  G09's excuse in a plain run. With which options M17 ran is not known here; the probe reports the block, it
  does not assume.
- **F71. G09's hold level is a night value.** The hold repeats the channel's first finite value at the onset
  (02:00), with jitter in steps of the sensor's resolution (`faults.py:269-276`). A pooled dwell value and
  the physical limit are both plausible homes for it. Not measured.
- **F72. The product already has a level with a cap, and public `detect` takes one from the params.** The
  season term clears a level only while the unbroken stretch has rested no longer than the level's cap
  (`_beyond_cap`, `:461-476`). `detect` reads the block from `params` (`:1360`, `:496-525`) and needs only a
  month map with text keys and levels with a parallel cap list (`site_context.season_of`, `:159-164`). So a
  cap on the pooled values can be measured through the public `detect`, with no file under `src/` changed:
  the pooled values are moved into a block of one season with their caps.
- **F73. A cap can only add flagged samples.** Every other term of `_decisions` is unchanged, so the
  flagged samples with a cap are a superset of today's. Episodes can be new, longer or joined; none
  disappears, but a count can fall when two are joined. By reading, not run.
- **F74. The limit already has its capped owner.** R7 says: past the cap the episode is type 11 at a limit.
  Type 11 exists since §11.9 (`pinned_at_limit`, rules D25 and D25a). A second capped rest at the limit
  inside `stuck_tolerant` would give one event two owners (R1).
- **F75. `stuck_probe.py` cannot answer the question.** It refuses generated ids (`:508-516`), makes the
  real upload only (`:565`), its arms are the rolling-z arms, and its one ablation drops the pooled values
  and the season block together (`no_dwell_params`, `:152-157`) and never the limit rest.
- **F76. Whole-file `detect` and the stored rows may differ.** The stuck probe has a word for it
  (`lost_after_detect`, `stuck_probe.py:279-280`), and the runner was not read. Any score built from
  `detect` episodes therefore needs a control that reproduces today first.

#### 11.15.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D83 | Where the probe lives | **A new module `excuse_probe.py`** with its test file. It imports the pure helpers of `stuck_probe.py` and edits no existing file | **Extend `stuck_probe.py`** (the analysis' wording): its children are rolling-z arms on the real upload, its tests pin the refusal of a generated id (`test_an_unknown_or_generated_case_id_is_refused`), and six other probes import it. A second purpose there moves pins for no gain |
| D84 | How "which excuse" is measured | **By the public `detect` on the stored rows with the stored params, one excuse removed at a time and one kept at a time.** An excuse *clears alone* when, kept as the only one, it leaves no episode in G09's window while the params without any excuse leave one | **Reading the level against the dwell list only** (`at_dwell`): says where the level lies, not what `detect` does with a 24 h window; kept as a cross-check. **Calling `_decisions`**: a private function; the probes call public names only. **Removal alone**: §11.9.1 found three independent excuses over one stay; removing one then shows nothing |
| D85 | Which excuse gets a cap arm | **The pooled dwell values only.** The season level is capped already (F69). The limit has its capped owner (F74). The heating rest has no level and does not bind humidity. The dark rest is the limit rest | **A cap arm per excuse**: three arms the product would not build. If the probe names another excuse, the reading says so (`other_excuse`) and nothing is built |
| D86 | The cap of a pooled value | **The longest clean rest within `dwell_width` of the value**, over the binding's calibration weeks, each week frame read by itself; a rest is an episode of `detect` with the bare params (no excuse, no minimum duration), its length the episode's `duration_hours`. The neighbourhood is the one detection clears in (`_near_any`, `:271-275`) | **The longest run of the value's group** (ADR-090's cap for a season level, `_dwell_values_with_rest`): needs the private grouping, and is never longer than the chosen cap, so it adds more rows. **A typed number of hours**: R7 forbids it. **The minimum-duration table**: a tuned value of one tenant file |
| D87 | How the cap is applied in the probe | **Through the product's own capped-level term (F72)**: `dwell_values` emptied, the values and caps put into the season block. A control is part of the rule: the same block with caps that never bind must give exactly the stored params' episodes, else the binding is not built | **A copy of `_decisions` in the probe**: a second implementation that can drift from the product's |
| D88 | How an arm is scored | **By replacement, with a control arm.** The stored `stuck_tolerant` site rows of each usable binding are replaced by that binding's `detect` episodes. Arm `detect_stored` uses the stored params; if any case's result differs from the stored rows' score, the probe reads `not_comparable` (F76) | **Adding only the new episodes to the stored ones**: a joined or longer episode would be counted twice. **Trusting `detect` without the control** |
| D89 | Scope of the cap | **Two scopes, both measured: every usable binding (`cap_all`), and only the bindings of G09's quantity (`cap_quantity`).** R7 is written for every excuse, so the wide scope is preferred; the narrow one is the fall-back and would be a quantity tuple in `config.py`, as `SITE_LIMIT_REST_WITHOUT_EXPLANATION` is | **Humidity only**: a rule scoped by the case that asked for it. **All only**: one lost air-temperature case would end a change that may be sound for humidity |
| D90 | The reading, fixed before the run | Thirteen words in a fixed order (§11.15.4). **One condition is added by this pass:** `silent_gain`, when a silent case with no `stuck_tolerant` row today has one in the arm. R13 fails today on one `noise` row only (§11.14); a stuck row gained there would cancel the case §11.14 is about to gain, and no pass-or-fail count would show it | **The brief's conditions alone** (a passing case breaks; R08 to R10, G02, G05 keep their rows; the score does not fall): all three are blind to a new row in a case that already fails |
| D91 | Run form and owner | **One process, two uploads (real, generated), no switch, no child.** qa-engineer (`tests/`; the row "ml-engineer (research)" does not name `tests/research/control_set/`) | Fresh children: they exist to set a switch before `src` is imported; this probe sets none |

#### 11.15.3 Rule EC1, exactly

- **Bindings:** every `stuck_tolerant` binding of the upload whose stored row is in state `shadow` or
  `alerting` with `params["usable"]` true. Each binding alone.
- **Width:** `params["dwell_width"]`, else `params["tolerance"]` (as `detect` reads it, `:1357`).
- **Clean rests:** per calibration week of the binding (the keys of the stored `budget["week_counts"]`), the
  episodes of public `detect` on that week's frame alone with the bare params (`usable`, `min_hours`,
  `tolerance`, `min_samples`, `dwell_width`, no dwell value). A rest is (`frozen_level`, `duration_hours`).
- **Cap** of a pooled value `d`: the largest `duration_hours` of the clean rests with
  `abs(frozen_level - d) <= width`. A value without such a rest means the weeks or frames are not the
  calibration's: the binding is **not built** (`dwell_not_reproduced`).
- **Capped params:** a deep copy of the stored params with `dwell_values` empty and
  `dwell_values_by_season` rebuilt. Without a stored block: one season `all` for the twelve months, its
  levels the pooled values, its `max_rest_hours` their caps. With a stored block: every season name of its
  map keeps its levels and caps and gains the pooled values and caps after them; a stored season that has
  levels but no valid cap list makes the binding not built (`season_uncapped`).
- **Control (part of the rule):** the same block with every pooled cap infinite must give, on the whole
  file, exactly the episodes of the stored params (onset, end, ongoing). Otherwise not built
  (`transport_differs`). A binding without a pooled value is not built (`no_pooled_values`).
- **Episodes:** public `detect` on the whole file with the capped params. Against the stored params'
  episodes of the binding: *new* overlaps none, *grown* overlaps one and has another span, *joined* overlaps
  two or more.
- **Clean weeks, out of fold:** per calibration week, the caps from the other weeks (a value without a rest
  there gets 0) and the episodes on that week's own frame, beside the stored params' count on it.
- **Scopes:** `cap_all` applies the capped params to every built binding; `cap_quantity` only to built
  bindings whose inventory quantity is the quantity of a binding on one of G09's expected channels.

Nothing of EC1 is a parameter, and nothing of it changes after the run.

#### 11.15.4 The probe and its pre-registered reading (Mac run M20)

`tests/research/control_set/excuse_probe.py`, counts only, one command, two uploads into scratch sites.

**Part A, which excuse.** For G09 and each binding on its expected channels, on the generated upload: the
number of `detect` episodes that overlap G09's window with the stored params, with no excuse, with no excuse
and no minimum duration, without each excuse, and with each excuse alone. One word per binding, the first
that applies:

| Word | Means |
|---|---|
| `no_binding` | no stored row, not runnable, or not usable |
| `found` | a stored row overlaps the window |
| `lost_after_detect` | `detect` with the stored params finds it; no stored row does |
| `not_flat` | nothing is found even with no excuse and no minimum duration: the rule does not see the hold as flat |
| `too_short` | found only once the minimum duration is dropped |
| `pooled_dwell`, `season_rest`, `limit_rest`, `heating_rest` | exactly this excuse clears the window alone |
| `several` | more than one does (the list is reported) |
| `joint` | none does alone; together they do |

Beside the word: the excuses present, the ones that clear alone, the ones whose removal shows the hold,
whether the hold level lies at a pooled value, a season level or the limit, which parts the limit rest holds
(`always`, light, setpoint), and how many seasons with levels carry caps.

**Part B, the cap.** Four scores on the same two uploads: `stored` (the rows as stored), `detect_stored`
(the control of D88), `cap_quantity`, `cap_all`. The verdict is the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an upload gave no probe result, or G09 scores `error` | architect pass on the printed lines; no figure is used |
| `no_binding` | no usable `stuck_tolerant` binding on G09's channel | nothing built; architect pass |
| `not_comparable` | a case's result differs between `stored` and `detect_stored` | architect pass (the runner must be read); no figure is used |
| `found_today` | G09 passes on the stored rows | the premise is gone; nothing built |
| `no_excuse` | no G09 binding reads an excuse word (`not_flat`, `too_short`, `lost_after_detect`) | **no cap**: R7 is not what hides G09. Architect pass on the word |
| `other_excuse` | the pooled values do not clear G09 alone on any binding, and no binding reads `joint` | **no cap in `stuck_tolerant`**. `limit_rest`: the hold is type 11's (F74), its own pass. `season_rest`: capped already; the cap is longer than the hold, or the params are old |
| `not_built` | EC1 is built on no G09 binding | architect pass on the reason word |
| `no_gain` | G09 does not go from fail to pass with the cap | nothing built: clean weeks rest at that level as long as the fault holds, or a second excuse still clears it |
| `lost_case` | a case that passes in `detect_stored` fails in `cap_quantity` | no product task; architect pass |
| `row_lost` | a passing signal case with a `stuck_tolerant` row in `detect_stored` has none in `cap_quantity` | no product task; architect pass (F73 says it cannot happen) |
| `silent_gain` | a silent case with no `stuck_tolerant` row in `detect_stored` has one in `cap_quantity` | no product task; it waits for Eugene with the case ids and counts |
| `go_quantity` | none of the above, and `cap_all` has a lost case, a lost row or a silent gain | an architect pass may plan the cap **for the quantity tuple only**, after Eugene's yes; what the wide scope broke is reported |
| `go` | none of the above | an architect pass may plan the cap for every `stuck_tolerant` binding, after Eugene's yes |

Reported on every word, and no condition of it:

- per binding and upload: the quantity, the excuses present, whether EC1 is built or the reason word, the
  number of pooled values, the caps by length band, the episodes with the stored and the capped params, how
  many are new, grown and joined, the new ones by length band, the stored rows, per calibration week the
  stored and the out-of-fold count, and whether the out-of-fold counts meet the budget;
- per case, all of them: the result under the four scores, and the `stuck_tolerant` rows per channel with
  the stored and the capped params. This also answers an open point of the analysis (§6): on which channels
  the `stuck_tolerant` rows of R11, R12 and R02 sit;
- the lists behind `lost_case`, `row_lost` and `silent_gain` for both scopes.

Expected by the architect: not predicted. For a cap: a night level is the typical pooled value (F71), and a
24 h hold is longer than a night. Against: the hold may sit at the limit (`other_excuse`); late-summer clean
weeks may rest at that level for a day or more (`no_gain`); and a cap learned in weeks 32 to 44 is applied
to a winter week whose rests are longer (`silent_gain`, or more rows in R11 and R12).

#### 11.15.5 What a go word allows, and what the cap would change

A go word allows an **architect pass**, not a dispatch. The product change is not planned here. What is
known of it now:

- **Place:** `stuck_tolerant.py` (ml-engineer): the pooled values get a parallel cap list at calibration,
  and `_decisions` applies it as the season term does. Stored params without the list keep clearing without
  a bound until the binding recalibrates, so the pass must decide how a recalibration is forced (ADR-090
  used a mark in the context signature, `:1038-1041`).
- **Behaviour:** new or longer `stuck_tolerant` episodes on upload and on the timer. On a shadow binding
  (humidity, §3.2) a grower sees nothing. **On an alerting binding every new episode is an alert row, and an
  alert row blocks its week for calibration**: the coupling that moved R08 to R10 twice (M1, M3).
- **Pins, a reading list by Grep for `dwell_values` and `max_rest_hours`, not closed and not read:**
  `tests/models/test_site_detection_stuck_tolerant.py`, `tests/models/test_site_detection_stuck_season_rest.py`,
  `tests/api/test_site_detection_runner_season_rest.py`, `tests/research/control_set/test_episodes.py`
  (`params_view`), `test_run.py`, `test_stuck_probe.py`, `test_statistical_arms.py`, and sixteen files under
  `tests/research/product/`. That pass starts from this list and a measured list of failing tests.
- **The two tasks of this plan move no pin.** No kind, source, constant or params key is added; no test
  lists the modules of `tests/research/control_set/` or the files of `tests/research/results/` (Grep for
  `iterdir`, `glob`, `pkgutil` and the report file names); `stuck_probe.py` is imported, not edited.

#### 11.15.6 What the probe cannot show

- **The second-order effect on calibration.** Both cap arms use today's calibration weeks. New alert rows
  on an alerting binding would block weeks and move the params of every kind. A shadow binding moves none.
- **The timer.** The probe runs `detect` on the whole file. A cap counts the rest from the start of the
  stretch; on a timer span that start can lie before the frame, so live may clear for longer than the cap.
  The season cap has the same limit today. Not measured.
- **Whether an added row is true.** No label is read. A count in a normal week says a rest was longer than
  any clean one, not that a sensor failed.
- **Another season.** The caps come from the calibration weeks, weeks 32 to 44 in every v3 probe. The
  out-of-fold counts say how stable a cap is inside those weeks, nothing about winter.
- **Another site, another variant.** One file; one generated event with the label `proposed`. The fault
  check that named this onset lost eight variants there (ADR-102 §10.1); the probe reads one.
- **R7 as a whole.** After a go the limit rest, the heating rest and a season stored without caps still
  clear without a bound.
- **That the product's cap would equal the probe's.** EC1 rides on the season term; a product task needs
  its own test that the kind and the probe agree.

#### 11.15.7 Tasks, the Mac run, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-EX-1` | qa-engineer | `excuse_probe.py` and its tests: part A, rule EC1, the four scores, the counts-only report, the verdict word | none (tests only) |
| `T-EX-1c` | qa-engineer | Commit the M20 report as the orchestrator placed it | none (a record) |

| Step | Needs |
|---|---|
| Dispatch `T-EX-1` | nothing beyond this plan |
| **Mac run M20** (free, read-only, no paid call, two uploads into scratch sites that are removed) | **Eugene's typed words** (the orchestrator asks) |
| Dispatch `T-EX-1c` | the M20 file at `tasks/m20/` |
| An architect pass for the product task | the committed report reads `go` or `go_quantity`, **and Eugene's yes** |

M20, on `origin/main` after `T-EX-1` is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.excuse_probe --out-dir "$HOME/grovsen-control-set-m20"
```

Bring back the printed lines and `control_set_excuse_probe.json`; the orchestrator places it at
`tasks/m20/control_set_excuse_probe.json` of the main checkout. The paths are those of §11.14.7, not checked.

#### 11.15.8 Limits

- Nothing was run. 13/23, "0 stuck rows" and 18/24 are the brief's; no count here is measured by this pass.
- EC1 was written knowing the analysis and §11.9.1: not a blind rule. It types no number and reads no label.
- The cap of D86 is not ADR-090's cap for a season level; it is never shorter. If a product task took
  ADR-090's, it would add more rows than M20 reports.
- F70 and F73 are readings. The probe reports the season block and the count of stored episodes a capped
  episode does not cover; neither is assumed.
- The control `detect_stored` compares case results, not rows. A row-level difference that changes no
  result is reported and does not stop the reading.
- `silent_gain` and `row_lost` are the architect's additions to the brief's conditions (D90).
- The run time of M20 is not known: per binding several whole-file `detect` calls on two uploads.
- This checkout may be behind `origin/main` (see the note on `noise_probe.py` above).
- No score and no test count is briefed.

### 11.16 Amendment of 2027-01-02: what leaving out the `stuck_tolerant` rows of the humidity channel would change, measured offline first (rule HL1; probe `T-HL-1`, record `T-HL-1c`; Mac run M21)

Goal: the brief `analysis/detection-refactor/humidity-stuck-channel-brief-2027-01-02.md` (coordinator order of
1 Jan). M20 (§11.15, main `99bbe86e`) printed the channel of every `stuck_tolerant` row per case, the open
point of `docs/refactor/why-10-cases-fail-2027-01-01.md` §6. The brief's figures, **not measured by this
pass**: R11 has 11 `stuck_tolerant` rows and R12 has 4, all on humidity; R02 has 5 on temperature; R08, R09,
R10 and G02 have 1 each on temperature; R01 and G05 have 2 each on humidity, and G05 also 1 `stuck_fault`;
R11 = 19 rows (pair 7, `spike_mad` 1, `stuck_tolerant` 11), R12 = 5 (pair 1, `stuck_tolerant` 4); 36
`stuck_tolerant` rows are labelled true today; the humidity binding is over its budget. The brief also rules
that the cap of §11.15 (R7) is **not** the next change: M20 read go, but only +G09, on a shadow channel.

The question: if the `stuck_tolerant` rows of the relative-humidity channel were not stored (by channel, not
the whole kind), which cases change and which true episodes are lost?

Plan only. The architect has no shell: nothing was run and `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable, and no product task is planned.** Read
for this pass: the brief; the analysis (all); §3.1, §3.2, §11.8.1, §11.10.1 to §11.10.4, §11.12.5 and §11.15
of this ADR; `tests/research/control_set/score.py`, `episodes.py`, `leave_one_out.py`, `noise_probe.py` (all
four whole), `run.py:60-366`, `stuck_probe.py:421-489`, `cases.json` (R01, R04, R08 to R13, G02, G05, G09);
`tests/research/product/real_data_check.py:700-716`, `:828-884`; `src/models/site_detection/selection.py`,
`budget.py` (both whole), `stuck_tolerant.py:1049-1122`; `src/config.py:3005-3029`, `:3168-3224`;
`src/api/services/site_detection_runner.py:596-782`, `:1005-1104`, `site_detection_data.py:255-333`,
`site_detection_alerts.py:236-285`. **Not read:** the M20 report and `excuse_probe.py` (**neither is in this
checkout**, although `T-EX-1` is recorded done: the checkout is behind `origin/main`, so every line number
below is of this checkout and the worker finds places by content); what the runner does with a stored
`site_detectors` row whose binding is no longer planned; the coverage page; `site_detector_store.py`;
`merge_probe.py`, `pinned_probe.py`; ADR-047, ADR-061, ADR-090; anything under `web/`.

#### 11.16.1 What the code does today

- **F77. The humidity rows are shadow by the binding's state, not by a rule.** The kind's switch is `True`
  (`config.py:3016`). A binding is `alerting` or `shadow` by the budget (`site_detection_runner.py:752-771`),
  and its regular episodes take that mode (`:1058-1060`). "Relative humidity: score, shadow" of §3.2 has no
  line of code of its own. At a site whose budget is met, a humidity binding alerts.
- **F78. A shadow row reaches nothing but the store and the score.** It blocks no calibration week
  (`site_detection_data.py:263-282`), gets no `anomaly_episodes` row (`site_detection_alerts.py:239-247` reads
  alert mode only) and is not in the episode list (§11.10.2). The control set counts it (F2,
  `episodes.py:224-230`). So, by reading: leaving shadow rows out moves no clean week and nothing a grower
  sees. **A case gained this way is a gain of the measure.** The other way to the same score is F2's: the
  set stops counting shadow rows, a change of ADR-102.
- **F79. The budget is decided per kind, summed over its bindings** (`site_detection_runner.py:752-757`). A
  binding that is no longer planned leaves the sum. If the sum then meets the budget, the other
  `stuck_tolerant` bindings (air temperature, pipes) that are shadow for "budget not met" become `alerting`
  on the next calibration; their alert rows block weeks for every kind (F22). That is the coupling that moved
  R08 to R10 twice (M1, M3). A binding held by the sticky "over budget" state stays shadow (`:665`,
  `:762-763`). **A filter on stored rows cannot show this**; the stored `budget.week_counts` can say whether
  the decision would differ.
- **F80. On the brief's own figures no named case can be gained.** R11 keeps 8 rows (pair 7, `spike_mad` 1)
  and R12 keeps 1 pair row; both expect 0. R01 goes from 21 to 19 and expects exactly 1. G05 expects `1+` of
  any type and keeps its `stuck_fault` row. R04 has no `stuck_tolerant` row in the analysis. R08 to R10 and
  G02 count rows on `temperature` (`cases.json:344-476`, `:751-783`), which the arm does not touch.
  Arithmetic on reported counts, not a measurement.
- **F81. Leaving humidity out and the cap of §11.15 exclude each other.** G09 counts the stuck types on
  `humidity` only (`cases.json:1049-1064`), and the jitter keeps the exact rule out (analysis, G09). Without
  the binding, G09 cannot be gained by any rule that exists. The injected family "humidity held flat" was
  found 18/24 by this kind (§3.1 row 6); what the exact rule alone finds of it is not measured here.
- **F82. Every true row on the channel is lost by construction.** The ADR-047 D4 label is a function of the
  stored row and the readings (`real_data_check.py:705-716`, rows of either mode, `:828-855`). The label path
  for a probe exists (`noise_probe.py:385-413`, `:476-494`). In this arm no row of the kind is left on the
  channel, so "true episodes lost" equals "true rows on the channel".
- **F83. "By channel" means by inventory quantity in the product.** `plan` makes one binding per scorable
  channel (`stuck_tolerant.py:1089-1122`), and no selection function may compare a channel key
  (`selection.py:1-6`). The humidity deficit is another quantity and is not in the question.
- **F84. Two probes take their clean weeks from the stored `stuck_tolerant` row of the channel**
  (`noise_probe.py:127`, `:455-464`; `pinned_probe.py` as `T-NC-1` describes it, not read). Without the
  binding they would read no weeks for humidity. The product kinds get their weeks from the runner.

#### 11.16.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D92 | Form of the arm | **A filter on the stored rows of each upload, by channel, in one process.** Beside it the probe computes the kind's budget decision with and without the channel's binding from the stored week counts (F79) | **A switch arm**: no switch exists for one binding (`leave_one_out.py:66-69`). **A child that patches `plan`**: it would show the budget effect, but it is a product change written in test code, through a private seam. The budget figure says whether that arm is needed at all |
| D93 | What "the humidity channel" is | **Every channel whose inventory quantity is `relative_humidity`**, read from `load_channel_bindings` of the upload. The module types the quantity, never a channel key | **The key `humidity`**: a vendor name. **Humidity deficit too**: not asked; M20 found no row there in the named cases; the report shows every channel's rows, so it is visible |
| D94 | Where the probe lives | **A new module `humidity_stuck_probe.py`** with its test file. It calls the label path of `noise_probe.py` and the helpers of `run.py`, `score.py`, `leave_one_out.py`; it edits none | **A new arm in `leave_one_out.py`**: its filter is by source and its report shape is committed (`control_set_leave_one_out.json`) |
| D95 | How "a true episode is lost" is counted | **Strictly: every row of the channel labelled true is lost** (F82). Beside it, and no condition: how many of them another stored row on the same channel overlaps, by that row's source | **A true row counts as kept when another kind covers it**: another kind says another thing to the grower (`pinned_at_limit` says "probably faulty", the exact rule says "stuck"). Whether that is enough is Eugene's reading, not the probe's |
| D96 | The reading, fixed before the run | Nine words in a fixed order (§11.16.4). **Two conditions are added by this pass:** `not_shadow` (a left-out row is an alert row: F78 does not hold, the filter is not the change) and `budget_moves` (F79). A silent case that fails before and after with fewer rows is listed as `silent_case_reduced` and is never a gain | **The brief's three conditions alone** (no case lost, no true row lost, a case gained): blind to both ways in which a filter differs from the product |
| D97 | Run form and owner | **One process, two uploads (real, generated), no switch, no child.** qa-engineer (`tests/`; the row "ml-engineer (research)" does not name `tests/research/control_set/`) | Fresh children: they exist to set a switch before `src` is imported; this probe sets none |

#### 11.16.3 Rule HL1, exactly

- **Scope of an upload:** the channel keys of the bindings of `load_channel_bindings` whose `quantity` is
  `relative_humidity`.
- **Left-out episode:** a normalised episode (`episodes.py:171-174`) whose `table` is
  `site_detector_episodes`, whose `sources` are exactly `['stuck_tolerant']` and whose `channels` are exactly
  one key of the scope. Every other episode stays as it is.
- **Arms:** `today` (the stored episodes) and `without_humidity` (the same without the left-out ones), each
  scored as `run.run_arm` scores (`run.py:314-331`): real cases on the real upload, generated cases on the
  generated one.
- **Labels (real upload only):** each stored `stuck_tolerant` and `pair_air_canopy` row gets the ADR-047 D4
  word through `noise_probe.make_probe(rule=False, labels=True)`. A labelled row is *in scope* when its
  detector is `stuck_tolerant` and its channels are exactly one key of the scope. **True lost** = the
  in-scope rows labelled true. The number of in-scope labelled rows must equal the number of left-out
  episodes of the real upload; otherwise the labels are not the rows (`not_comparable`).
- **Cover of a lost true row (reported only):** the sources of the episodes of arm `without_humidity` that
  share its channel and overlap it (closed spans); none = uncovered.
- **Budget both ways, per upload:** over the stored `stuck_tolerant` rows of `site_detectors` with week
  counts, the counts summed per week key and `meets_budget(budget_stats(...))` of the sums, as the runner
  does (`site_detection_runner.py:752-757`); once over all rows, once without the rows whose channels are
  exactly one key of the scope. *Moves* = the two answers differ.

Nothing of HL1 is a parameter, and nothing of it changes after the run.

#### 11.16.4 The probe and its pre-registered reading (Mac run M21)

`tests/research/control_set/humidity_stuck_probe.py`, counts only, one command, two uploads into scratch
sites. The verdict is the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an upload gave no probe result | architect pass on the printed lines; no figure is used |
| `no_binding` | no channel of the quantity has a stored `stuck_tolerant` binding on the real upload | nothing to leave out; architect pass |
| `not_comparable` | a labelled row has no label, or the in-scope labelled rows are not the left-out rows | architect pass; no figure is used |
| `not_shadow` | a left-out row of either upload is not a shadow row | the filter is not the change (alert rows block weeks and have list rows); architect pass with the counts |
| `lost_case` | a case that passes today fails in the arm | no product task |
| `true_lost` | at least one row labelled true is on the channel | no product task. The count, and how many are covered by which other source, go to Eugene |
| `no_gain` | no case goes from fail to pass | nothing built. `silent_case_reduced` says what each silent case still holds |
| `budget_moves` | none of the above, and the kind's budget decision differs without the binding on either upload | a go for the filter only: leaving the binding out of `plan` would also change which bindings alert (F79). Architect pass; that form needs its own measured arm |
| `go` | none of the above | an architect pass may plan the product change, after Eugene's yes (§11.16.5) |

Reported on every word, and no condition of it:

- per case, all of them, in the order of `cases.json`: the result and its reason today and in the arm, the
  matched rows on both sides by source, the `stuck_tolerant` rows per channel on both sides (this shows that
  R08 to R10, G02 and R02 keep their temperature rows), how many matched rows are left out and, for a real
  case, how many of those are labelled true (for R11 and R12: whether the rule calls rows of a confirmed
  normal week true, reason 3 of the analysis);
- `silent_case_reduced`: each case that expects 0, fails on both sides and matches fewer rows in the arm,
  with both counts and the rows that remain by source (R12: the pair piece);
- the labelled set: true, false and unclear for `stuck_tolerant` and for `pair_air_canopy`; for
  `stuck_tolerant` the same three per channel with its quantity; true lost; its cover by source;
- the interplay of R01, R04 and G05: their lines above, and for each two of them on one upload the number of
  episodes that both match, today and in the arm (the R01 and R04 interlock of the analysis);
- per stored `stuck_tolerant` binding of each upload: channel, quantity, in scope or not, state, the reason
  with digits masked, the calibration weeks as integers, its stored rows by mode; the budget both ways.

Expected by the architect: **`go` is not expected.** F80: no named case can be gained, so the word is
`no_gain` unless an earlier one applies; §3.1 row 6 reports true humidity rows on the real file (8 at that
time), which would read `true_lost`. Both are readings of reported figures. What the run adds is the part
nobody has: how many of the 36 true rows are on humidity, what covers them, what R11 and R12 still hold, and
whether the budget would move.

#### 11.16.5 If the word is `go`: how a product change would look (not planned)

- **Owner: ml-engineer** (`src/models/`, `src/config.py`). A tuple of inventory quantities in `config.py`,
  beside `SITE_LIMIT_REST_WITHOUT_EXPLANATION` (`:3199`), that `StuckTolerantDetector.plan` leaves out
  (`stuck_tolerant.py:1106`). No backend task by reading: the runner, the store and the alert writer take
  what `plan` gives. That pass must first read what the runner does with the stored row of a binding that
  is no longer planned.
- **Rejected form: keep the binding, calibrate it, and not write its rows.** It computes and stores nothing:
  the thing the rule "do not build what stays switched off" is about.
- **It reaches live.** The site detectors run on every upload and on the timer, on the api and the worker
  service (`config.py:3008-3010`).
- **What the grower sees: nothing changes at tenant_1 while the binding is shadow** (F78). Rows already
  stored stay (§11.12.6 B8). The coverage page lists bindings; whether the humidity line disappears or reads
  a reason was not read. At a site where the humidity binding meets its budget, alerts "stuck" on humidity
  would stop; `pinned_at_limit` and the exact rule still watch the channel.
- **What it removes besides the rows:** for relative humidity the rest levels per season (ADR-090;
  `SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` lists this quantity only, `config.py:3220`), the limit rest and
  the crop assumption (`stuck_tolerant.py:1061-1087`) no longer run. Whether they are then deleted is the
  prune pass's question, not that task's. G09 and the cap of §11.15 are given up (F81). §3.2's row
  "Relative humidity: score, shadow" becomes "not scored": an amendment of the taxonomy.
- **Pins to put in `files_scope` up front** (a reading list; none of the files was read). By Grep of
  2027-01-02 over `tests/` for the three humidity quantity tuples of `config.py:3199-3220`:
  `tests/models/test_site_detection_stuck_limit_rest.py`, `test_site_detection_stuck_season_rest.py`,
  `test_site_detection_stuck_context.py`, `test_site_detection_stuck_heating.py`,
  `test_site_detection_crop_assumption.py`. From §11.15.5 and the fixture the probes upload:
  `tests/models/test_site_detection_stuck_tolerant.py`, `tests/api/test_site_detection_runner_season_rest.py`,
  `tests/api/test_fixture_a_stuck_contract.py`. On the research side (qa-engineer, a second task):
  `tests/research/product/test_season_rest_fault.py`, `test_season_rest_snapshot.py`,
  `run_season_rest_fault.py`, the other files of §11.15.5's list, and the probes of F84. No registry pin moves:
  no kind is added or removed, and the switch map keeps its keys. That pass starts from a measured list of
  failing tests, not from this one.
- **Eugene's typed word:** for the change itself (it reverses a row of §3.2 and gives up G09); for each Mac
  run; for removing rows already stored, if he wants that. **No production variable is needed**:
  `SITE_DETECTOR_ALERTING_FORCE_OFF` can only force a whole kind off. Its production value was not read
  (§11.10.1 says `all`, §11.12.5 names the three pair kinds).
- On `budget_moves` the same change is not a go: it needs an arm that runs the upload without the binding.

#### 11.16.6 What the probe cannot show

- **Anything the product would do differently from a filter:** the budget of the other bindings (reported
  as a yes or no, F79; not its consequences), the calibration after alert rows appear, the timer.
- **Whether a label is right.** ADR-047 D4 is a rule's word. Inside a week Eugene confirmed normal it may
  say true (analysis §4 reason 3); the probe counts such rows per case and judges none.
- **Recall on injected faults.** One generated hold without jitter (G05) and one with (G09). The fault
  check of the family (`product_stuck.md`) is the measure, and it is not re-run here.
- **Another site or season.** One file, whose humidity binding is over budget; a site where it alerts is a
  different change (§11.16.5).
- **R11 and R12 passing.** They need the pair rows gone too; the pair is out of scope this round.

#### 11.16.7 Tasks, the Mac run, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-HL-1` | qa-engineer | `humidity_stuck_probe.py` and its tests: rule HL1, the two scores, the labels, the budget both ways, the counts-only report, the verdict word | none (tests only) |
| `T-HL-1c` | qa-engineer | Commit the M21 report as the orchestrator placed it | none (a record) |

| Step | Needs |
|---|---|
| Dispatch `T-HL-1` | nothing beyond this plan |
| **Mac run M21** (free, read-only, no paid call, two uploads into scratch sites that are removed) | **Eugene's typed words** (the orchestrator asks) |
| Dispatch `T-HL-1c` | the M21 file at `tasks/m21/` |
| An architect pass for a product task | the committed report reads `go`, **and Eugene's yes** |

M21, on `origin/main` after `T-HL-1` is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.humidity_stuck_probe --out-dir "$HOME/grovsen-control-set-m21"
```

Bring back the printed lines and `control_set_humidity_stuck_probe.json`; the orchestrator places it at
`tasks/m21/control_set_humidity_stuck_probe.json` of the main checkout. The paths are those of §11.15.7, not
checked.

#### 11.16.8 Limits

- Nothing was run. Every count in this section is the brief's, the analysis' or §3.1's; none is measured by
  this pass, and none is a target.
- F78 and F79 are readings of the code. `not_shadow` and `budget_moves` are the architect's additions to the
  brief's conditions (D96).
- The budget both ways is computed from stored week counts of a scratch site after one upload. A production
  site holds older rows and sticky states; the figure says what a first calibration would decide.
- HL1 was written knowing M20's channel counts: not a blind rule. It types one quantity name and no number.
- The label step measures every stored `stuck_tolerant` and pair row of the real upload; its run time is
  that of M18's label step, not known here.
- This checkout is behind `origin/main` (`excuse_probe.py` is absent). The probe needs nothing of it.
- No score and no test count is briefed.

### 11.17 Amendment of 2027-01-02: what leaving out a `noise` episode made of one reading would change, measured offline first (rule SR1; probe `T-N1-1`, record `T-N1-1c`; Mac run M22)

Goal: the brief `analysis/detection-refactor/noise-single-reading-brief-2027-01-02.md` (coordinator order of
2 Jan 03:20 UTC). The brief's figures, **not measured by this pass**: R13 (normal summer week, expected
silence) holds ONE `noise` row, on temperature, 2026-07-19 14:45 to 14:45, present in every Mac run since
24 Dec; R12 holds 3 `noise` rows; M18 (§11.14) went from 12 to 24 `noise` rows when the level came from clean
weeks, and was not adopted; the set stands at 13/23 and the brief expects 14/23 with R13 gained.

The question: if a `noise` episode whose start equals its end were neither stored nor shown, (a) how many
`noise` episodes go, per upload and per case; (b) is a true episode lost; (c) is a generated case lost that
passes today only on such a row; (d) which cases change. Beside it: the length of every `noise` episode in
readings (1, 2, 3 or more), as counts.

Plan only. The architect has no shell: nothing was run and `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, a switch, a flag or a Railway variable, and no product task is planned.** Read
for this pass: the brief; §11.14 and §11.16 of this ADR (whole); `tests/research/control_set/noise_probe.py`,
`episodes.py`, `score.py` (all three whole), `run.py:60-366`, `stuck_probe.py:113-125`, `:660-662`,
`cases.json` (R12, R13, G02, G03, G04, G07), `types.json` (the `noise` lines);
`tests/research/product/real_data_check.py:78-79`, `:672-711`; `src/models/episode_grouper.py:170-248`,
`:535-604`; `src/api/services/anomaly_episode_writer.py` (whole), `upload_portions.py:712-740`, `:800-856`,
`cold_run_upload.py:370-409`, `anomaly_episode_service.py:140-257`, `:383-461`,
`site_detection_data.py:107-129`, `:141-149`, `:216-428`; `src/live/episode_store.py` (whole),
`src/live/scoring.py:496-560`; `src/db/models.py:686-917`, `:1881-1919`; `src/config.py:2258`, `:2667-2674`.
**Not read:** which timestamp of its window a noise hit is stamped on (`window_stages.noise_stage` was read
by §11.14, not again); `build_upload_score_dicts` and `apply_anomaly_scores` (how a hit marks its
`sensor_readings` row); `build_episodes` of the query-time grouping; `upload_consumer.py` beyond the fact that
it calls the same writer (`:645`); the M18 to M21 reports; anything under `web/`.
`tests/research/control_set/humidity_stuck_probe.py` is **not in this checkout** although `T-HL-1` is
recorded done: the checkout is behind `origin/main`, so every line number below is of this checkout and the
worker finds places by content. The probe needs nothing of that module.

#### 11.17.1 What the code does today

- **F85. A stored `noise` row whose start equals its end is one alert row.** The upload collects the noise
  hits of all portions (`upload_portions.py:725`), drops those inside a stuck fault window (`:738-740`) and
  adds the rest to `high_anomalies` (`:816-817`). `group_alerts_into_episodes` groups per channel and detector
  at `EPISODE_GAP_SECONDS` (`episode_grouper.py:176-248`; `config.py:2258`); a group's start and end are its
  first and last alert row (`:551`, `:575`), and `sample_count` is the number of alert rows (`:594`).
  `persist_upload_episodes` merges spans of one channel and detector that touch and writes `onset_ts` and
  `end_ts` (`anomaly_episode_writer.py:339-347`, `:375-376`); it does **not** store `sample_count`. So "one
  reading" can be read from a stored row only as `onset_ts == end_ts`.
- **F86. One alert row is one window, not one sample.** The statistic is computed over `SEQ_LEN` rows
  (§11.14.1 F62). A single-reading `noise` row means exactly one window crossed the ratio and no other did
  within the gap. Whether that is a one-sample glitch inside the window is not said by the row (§11.14.6).
- **F87. The stored row does more than appear in a count.** Any `anomaly_episodes` row blocks its week for the
  calibration of every site detector (`site_detection_data.py:244-261`, `:325`; §11.14.1 F65). A row that is
  no longer stored can free its week, unless an alert-mode site row (`:263-282`), a rolling-z screen span
  (`:303-316`), a suspect event (`:284-301`) or the coverage test (`:171-192`) still holds it. The runner takes
  the newest clean weeks first (`:387`, `:404-428`). **A filter on stored rows cannot show what the site
  detectors would do with another set of weeks**; it can say whether a week would be freed at all.
- **F88. "Not stored" and "not shown" are two places.** The episode list the grower sees builds its reading
  episodes at query time from flagged `sensor_readings` rows (`anomaly_episode_service.py:224-229`,
  `:404-427`) and only then joins the stored record (`:254-256`). A row left out at the writer or at the
  grouper would, by reading, still be listed from its flagged reading. Both go only when the alert row itself
  is dropped before `high_anomalies` feeds the grouper (`upload_portions.py:830`) and the response
  (`:845`; the scores are applied from it, `cold_run_upload.py:405-409`, not read further).
- **F89. Live cannot know a one-reading episode when it opens it.** The live scorer opens a row on the first
  anomalous tick with `end_ts = onset_ts` and publishes the event at once (`scoring.py:528-535`;
  `episode_store.py:93-100`). The episode is one verdict per tick over all rules, not per detector
  (`scoring.py:497-505`), and closes after `RULE_EPISODE_QUIET_TICKS` clean ticks (`:553-558`). That it had one
  tick is known only at the close, after the grower saw it. The live noise vote also has its own baseline and
  ratios (F62).
- **F90. No rule labels a noise row** (F66 holds: `real_data_check.py:78-79`, `:672-711` know `stuck_tolerant`
  and `pair_air_canopy`). "How many true noise episodes are single-reading" cannot be counted as the brief
  words it.
- **F91. What the set counts.** A non-linked `anomaly_episodes` row becomes an episode whose sources are the
  parts of its detector label (`episodes.py:209-222`); `types.json:87` maps `noise`. R12 and R13 count any type
  on six channels and expect 0 (`cases.json:556-575`, `:617-636`). G02, G03, G04 and G07 expect `1+` of any
  type on `temperature` (`:762-777`, `:803-818`, `:844-859`, `:967-982`): each passes on any one row, a `noise`
  row included.

#### 11.17.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D98 | Form of the arm | **A filter on the stored episodes of each upload, in one process** (real, generated), as D92. Beside it the probe says which weeks the left-out rows would free (F87) | **A child that patches the writer or the grouper**: a product change written in test code through a private seam (D92). **The `noise` switch**: it removes every noise row; M17 measured that |
| D99 | What "made of one reading" is | **A closed stored `anomaly_episodes` row whose sources are exactly `noise` and whose start instant equals its end instant** (F85): the only form a product rule could use without a typed number. The number of readings of the channel inside each `noise` episode is counted from the stored raw rows and **reported beside it**, as the 1 / 2 / 3+ distribution | **"Readings inside the span equal 1" as the rule**: it depends on the cadence and on dropped rows, and the product groups alert rows, not readings. **A minimum duration in minutes**: a typed number. **Rows that carry `noise` with a second source**: leaving the noise part out would not remove the row; they are counted and stay |
| D100 | How "a true episode is lost" is read | F90: no noise row has a label. **A left-out row counts as a lost true episode when a `stuck_tolerant` or `pair_air_canopy` row labelled true shares its channel and overlaps it** (`noise_probe.row_word`, the reading §11.14.4 already reports). Beside it, and no condition: how many labelled rows of each kind and word are themselves single-reading (the arm does not touch them) | **A label rule for noise rows**: written by the pass that wants a result (D62, D80). **Dropping the condition**: then nothing of (b) could stop a `go` |
| D101 | "No generated noise case lost" | Two readings, both kept: a generated case that passes today and fails in the arm is `lost_case` like any other; and **`noise_missed`** (D80): a generated case of type `noise` that a `noise` row matches today and none matches in the arm, even when another source still passes it | `lost_case` alone: G03 expects any type, so the noise type could stop finding its own fault and the score would not show it |
| D102 | **Added by this pass:** `weeks_move` | When a left-out row is the only thing the probe can see that blocks its week, the word is `weeks_move` and not `go` (F87). The probe reads the three row kinds it can (`anomaly_episodes`, alert-mode site rows, screen spans); suspect events and coverage are not read, so the figure is "freed at most" | **Not reading it**: the coupling through calibration weeks moved R08 to R10 twice (M1, M3), and the brief's own R13 week holds one row. **Re-implementing `select_clean_weeks`**: product logic copied into test code |
| D103 | The reading, fixed before the run | Nine words in a fixed order (§11.17.4). `no_gain` is "no case goes from fail to pass", not "R13 is not gained"; R13 is reported by name | **R13 as the only gain that counts**: the rule is not about R13 |
| D104 | Run form, place and owner | One process, two uploads, no switch, no child. **A new module `single_noise_probe.py`** with its test file; it calls the label path and `row_word` of `noise_probe.py` and the helpers of `run.py`, `score.py`, `leave_one_out.py`, and edits none. qa-engineer (`tests/`; the row "ml-engineer (research)" does not name `tests/research/control_set/`) | A new arm inside `noise_probe.py`: its two arms run in children for a switch and its report shape is committed |

#### 11.17.3 Rule SR1, exactly

- **Noise episode of an upload:** a normalised episode (`episodes.py:171-174`) whose `table` is
  `anomaly_episodes` and whose `sources` hold `noise`.
- **Single:** a noise episode that is not ongoing and whose start and end are the same instant (compared as
  instants, not as text).
- **Left-out episode:** a single noise episode whose `sources` are exactly `['noise']`. A single noise episode
  with a second source is *mixed*: counted, never left out. Every other episode stays as it is.
- **Arms:** `today` (the stored episodes) and `without_single` (the same without the left-out ones), each
  scored as `run.run_arm` scores (`run.py:314-331`): real cases on the real upload, generated cases on the
  generated one.
- **Readings of a noise episode:** the number of finite samples of its first channel in the stored raw rows
  (`load_channel_frame` over the whole file) with `start <= t <= end`. Bands: `readings_0`, `readings_1`,
  `readings_2`, `readings_3_plus`, and `unknown` when the channel has no stored column.
- **Labels (real upload only):** the ADR-047 D4 word of every stored `stuck_tolerant` and `pair_air_canopy`
  row through `noise_probe.make_probe(rule=False, labels=True)`. The word of a noise episode is
  `noise_probe.row_word` over those rows: `under_true`, `under_false`, `under_unclear`, `alone`.
  **True lost** = the left-out episodes of the real upload whose word is `under_true`.
- **Weeks (per upload):** weeks are `[Monday 00:00 UTC, + 7 days)`, numbered from the Monday of the file's
  first row (`episodes.week_origin`, `week_index`). A stored row *meets* a week as
  `site_detection_data._overlaps` says (`:141-149`): its onset is before the week's end, and it is ongoing, has
  no end, or ends at or after the week's start. For each week a left-out row meets: the other
  `anomaly_episodes` rows of the scope that meet it (every row that is not itself left out, linked rows
  included), the alert-mode `site_detector_episodes` rows, and the `calibration_screen_spans` rows. **Freed at
  most** = the weeks where all three counts are 0.
- **The stored rows and the episodes must be the same set:** the number of raw `anomaly_episodes` rows that
  meet the left-out rule must equal the number of left-out episodes of that upload; otherwise
  `not_comparable`.

Nothing of SR1 is a parameter, and nothing of it changes after the run.

#### 11.17.4 The probe and its pre-registered reading (Mac run M22)

`tests/research/control_set/single_noise_probe.py`, counts only, one command, two uploads into scratch sites.
The verdict is the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an upload gave no probe result | architect pass on the printed lines; no figure is used |
| `no_single` | no episode is left out on either upload | nothing to decide: R13's row is then not of this form. Architect pass on the `noise` lines |
| `not_comparable` | a labelled row has no label, or on an upload the left-out stored rows are not the left-out episodes | architect pass; no figure is used |
| `true_lost` | a left-out row of the real upload lies under a row labelled true | **no product task**; the count goes to Eugene |
| `lost_case` | a case that passes today fails in the arm | no product task |
| `noise_missed` | a generated case of type `noise` that a `noise` row matches today is matched by none in the arm | no product task: the type no longer finds the fault it owns |
| `no_gain` | no case goes from fail to pass | nothing built |
| `weeks_move` | none of the above, and on either upload a week is freed at most (F87) | a go for the filter only: the product would hand the site detectors another set of candidate weeks. Architect pass; that form needs its own measured arm (an upload that really stores no such row) |
| `go` | none of the above | an architect pass may plan the product change, after Eugene's yes (§11.17.5) |

Reported on every word, and no condition of it:

- per upload: the noise episodes, how many are single, left out, mixed and ongoing; the length distribution of
  all noise episodes in readings (the five bands); how many left-out episodes are not in the band
  `readings_1` (a check of D99 against the raw rows);
- both scores, the cases gained and lost, whether R13 is gained;
- per case that has a `noise` row in either arm, per case whose result differs, and R13: result and reason
  today and in the arm, the matched rows on both sides, the `noise` rows on both sides, how many matched rows
  are left out, the matched rows by source in the arm, and whether the case passes today **only** on left-out
  rows (the brief's (c); G02, G03, G04 and G07 are in this list when they hold a `noise` row);
- the labelled set: true, false and unclear per kind; of those, how many are single-reading; the words of all
  noise episodes and of the left-out ones;
- per upload the weeks a left-out row meets, each with its four counts, how many are freed at most, and how
  many of the freed ones are newer than the oldest calibration week any binding of that upload used (those
  would enter a newest-first selection).

Expected by the architect: **not predicted.** On the brief's figures R13 holds one row and it is of this form,
so R13 should be gained; that is arithmetic on reported counts. Against `go`: the same figure says R13's week
may hold no other `anomaly_episodes` row, which reads `weeks_move` unless a screen span or an alert row holds
the week. Nobody has the share of single rows among all `noise` rows, or what G03 rests on.

#### 11.17.5 If the word is `go`: how a product change would look (not planned)

- **Where, and the owner: backend-engineer**, `finalize_scores` in `src/api/services/upload_portions.py`,
  after the fault-window suppression of the noise hits (`:738-740`) and before they join `high_anomalies`
  (`:816-817`): a noise hit with no other noise hit of its channel within `EPISODE_GAP_SECONDS` is dropped.
  It uses the grouper's own gap, so no new constant and no `src/config.py` edit (ml-engineer's file) is needed
  by reading. One place removes the stored row, the flagged reading and the list entry together (F88).
- **Rejected places.** The noise stage (`src/models/scoring/window_stages.py`, ml-engineer): it runs per
  portion, so "alone" would depend on the chunk size (`tests/workers/test_stat_chunk_invariance.py:566-634`
  pins the opposite). The grouper or the writer alone: the row would go from the table and stay in the list
  (F88). The query-time list alone: the row would still block its week and still be explained.
- **It does not reach live** (F89). Upload and live would then differ for type 5, which R8 forbids as an end
  state: the live form (no event for an episode that closes with one tick, or an event only at the second
  tick) is a second decision with its own cost, a later alert. That pass must say it, not leave it open.
- **What the grower sees:** on an upload, a noise alert that consists of one flagged reading no longer
  appears in the episode list, gets no explanation and no longer marks its reading. Noise alerts of two or
  more readings within the gap are as today. Rows already stored stay: a re-upload updates rows by key and
  deletes none (`anomaly_episode_writer.py:389-396`). Live is as today.
- **What it can hide:** a real one-window burst (F86). The generated noise case is four hours long; the set
  holds no one-window fault, so the set cannot say what is lost there.
- **Pins to put in `files_scope` up front** (a reading list, by Grep of 2027-01-02 over `tests/` for
  `noise_details`, `detector == "noise"` and the noise source; none of these files was read):
  `tests/api/test_upload_noise_alerts.py`, `tests/workers/test_stat_chunk_invariance.py`, and from §11.14.5
  `tests/parity/test_scoring_parity.py:111-125` (upload and live agree on the `noise` case),
  `tests/models/test_scoring_window_stages_b7.py`, the stored outputs
  `tests/fixtures/upload_stream_a7_golden.json`, `upload_statistical_snapshot.json`,
  `scoring_parity_snapshot.json`. Those under `tests/` outside the worker's own new tests are qa-engineer's:
  a second task or an explicit `files_scope`. **No registry pin moves**: no kind, source or switch key is
  added or removed. That pass starts from a measured list of failing tests, not from this one.
- **Eugene's typed word:** for the change itself (a behaviour change for the grower, and upload then differs
  from live); for each Mac run. **No production switch or Railway variable exists for it or is needed:**
  `LEGACY_NOISE_RULE_ENABLED` switches the whole stage (§11.14.5), `SITE_DETECTOR_ALERTING_FORCE_OFF` is about
  site kinds. If Eugene wants a switch to turn the rule off in production, that is a constant in
  `src/config.py` (ml-engineer) and a second owner in the plan.
- On `weeks_move` the same change is not a go: it needs an arm that really stores no such row.

#### 11.17.6 What the probe cannot show

- **What the site detectors do with freed weeks** (F87): reported as a count of weeks, not its consequences.
  Suspect events and coverage are not read, so a week counted as freed may still be held.
- **Whether a left-out row is a real glitch.** No rule labels a noise row (F90); `under_true` says a labelled
  fault lies over it, `alone` says nothing.
- **Recall on short noise.** One generated noise case, four hours long (`cases.json:799-801`).
- **Live**, and a site with another cadence: at a slower cadence more real noise is one window long.
- **The list.** The probe reads stored rows; F88 is a reading of the code, not measured.

#### 11.17.7 Tasks, the Mac run, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-N1-1` | qa-engineer | `single_noise_probe.py` and its tests: rule SR1, the two scores, the readings, the labels, the weeks, the counts-only report, the verdict word | none (tests only) |
| `T-N1-1c` | qa-engineer | Commit the M22 report as the orchestrator placed it | none (a record) |

| Step | Needs |
|---|---|
| Dispatch `T-N1-1` | nothing beyond this plan |
| **Mac run M22** (free, read-only, no paid call, two uploads into scratch sites that are removed) | **Eugene's typed words** (the orchestrator asks; the brief says his free-check window until 10:00 Lisbon applies, which this pass did not verify) |
| Dispatch `T-N1-1c` | the M22 file at `tasks/m22/` |
| An architect pass for a product task | the committed report reads `go`, **and Eugene's yes** |

M22, on `origin/main` after `T-N1-1` is merged:

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.single_noise_probe --out-dir "$HOME/grovsen-control-set-m22"
```

Bring back the printed lines and `control_set_single_noise_probe.json`; the orchestrator places it at
`tasks/m22/control_set_single_noise_probe.json` of the main checkout. The paths are those of §11.16.7, not
checked.

#### 11.17.8 Limits

- Nothing was run. Every count in this section is the brief's; none is measured by this pass, and none is a
  target.
- F85 to F89 are readings of the code. `weeks_move` (D102) and the reading of "true lost" (D100) are the
  architect's, not the brief's; `noise_missed` is D80's.
- SR1 was written knowing R13's row: not a blind rule. It types one source name and no number.
- That a channel key of an `anomaly_episodes` row is a column of the stored raw rows is not verified; the
  band `unknown` shows it.
- The weeks are read in a scratch site after one upload; a production site holds older rows.
- §11.17.5 is a sketch for a later pass, not a plan: its place rests on F88, whose last step
  (`apply_anomaly_scores`) was not read.
- This checkout is behind `origin/main` (`humidity_stuck_probe.py` is absent). The probe needs nothing of it.
- No score and no test count is briefed.

### 11.18 Amendment of 2027-01-02: the product change of rule SR1: an upload neither stores nor shows a `noise` alert whose group is one instant (task `T-N1-2`, record `T-N1-2c`; Mac run M23)

Goal: the brief `analysis/detection-refactor/noise-single-product-brief-2027-01-02.md` (coordinator choice of
2 Jan 04:04 UTC): plan the product change of §11.17.5, exactly SR1, on upload, easy to revert, no production
flag, no alerting or label change. The brief's figures, **not measured by this pass**: M22 on `main`
`ba641c81` (PR 499) reads `go`; left out 3 of 12 `noise` episodes on the real file and 3 of 17 on the generated
one; no case lost; R13 from fail to pass (14/23); `true_lost` 0; `noise_missed` none; freed at most 0.

**Two gates of §11.17.7 stand before a product task, and this pass could check neither.**

1. *The committed report reads `go`.* This checkout is behind `origin/main`: it holds neither
   `tests/research/control_set/single_noise_probe.py` nor the M22 report, and `T-N1-1c` is `todo` in its
   `tasks.json`. The verdict is the brief's word here. The gate is therefore made mechanical (D106):
   `T-N1-2` depends on `T-N1-1c`, and its step 0 reads the verdict from the committed file.
2. *Eugene's yes for the change itself* (§11.17.4, §11.17.5: a behaviour change for the grower, and upload then
   differs from live). The brief says this is the coordinator's choice under the standing merge permission and
   is not Eugene's approval of production flags. No flag is involved, but **this pass has seen no yes of
   Eugene for the behaviour change**, and it does not read the standing merge permission as one. The plan is
   written because it is reversible; the gate is moved, not dropped (D107).

Plan only. The architect has no shell: nothing was run, no test was measured. Read for this pass: the brief;
§11.17 (whole); `src/api/services/upload_portions.py:100-174`, `:296-482`, `:485-549`, `:575-856`;
`src/models/episode_grouper.py:60-72`, `:150-260`, `:500-604`; `src/api/services/anomaly_episode_writer.py:255-404`;
`src/api/services/cold_run_upload.py:340-428`; `src/api/services/csv_persist.py:278-338`;
`src/live/scoring.py:494-560`; `src/config.py:2111`, `:2258`, `:2286-2300`, `:2795-2799`;
`tests/api/test_upload_noise_alerts.py` (whole); `tests/workers/test_stat_chunk_invariance.py:560-635`;
`tests/parity/test_scoring_parity.py` (whole), `_golden_corpus.py:340-410`,
`test_upload_statistical_snapshot.py:1-150`, `:376-409`; the `noise` and `hit_count_whole_frame` lines of
`tests/fixtures/scoring_parity_snapshot.json` and the `noise` lines of `upload_statistical_snapshot.json`;
`tests/research/control_set/run.py` (names of its functions and arguments only). **Not read:**
`single_noise_probe.py` and the M22 report (absent here); `upload_consumer.py` beyond `:611-623`;
`build_episodes` of the query-time list; `tests/models/test_upload_precision_flags.py`; anything under `web/`.

#### 11.18.1 What the code does today (added to F85 to F91)

- **F92. Both upload paths end in one function.** The synchronous upload (`cold_run_upload.py:365`) and the
  worker (`upload_consumer.py:623`) call `finalize_scores_with_screen`, which is `_finalize_scores_shared`
  (`upload_portions.py:630`, `:677`). One edit there covers both. The noise hits of all portions are joined at
  `:725`, so a rule placed after it does not depend on the chunk size.
- **F93. On upload, "a stored `noise` row whose start equals its end" is exactly "a grouper group of noise hits
  whose first and last instant are equal".** The grouper keys on channel and detector and splits when the gap
  is **above** `EPISODE_GAP_SECONDS` (`episode_grouper.py:226-245`, `:251-260`); for every detector but
  `stuck_fault` the span is the first and the last alert row and `is_ongoing` is false (`:562-576`). The writer
  joins only spans of one channel and detector that overlap or touch (`anomaly_episode_writer.py:339-347`);
  two groups of one key are more than the gap apart, so it joins none of them. It writes `detectors` as the
  one detector (`:373`). So an upload `noise` row is never mixed and never ongoing, and SR1's three conditions
  (§11.17.3) reduce to the one above.
- **F94. §11.17.5's wording is not SR1 in one case.** "A noise hit with no other noise hit of its channel
  within the gap" keeps two hits of one channel at the same instant; their group has two alert rows and a start
  equal to its end, so the stored row is one SR1 leaves out. The rule below is written on the group's instants,
  not on the number of hits (D108).
- **F95. F88's unread step is read.** `apply_anomaly_scores` is a sparse post-pass over the timestamps of
  `response.high_anomalies` (`csv_persist.py:303-305`; `cold_run_upload.py:409-425`). A hit dropped before
  `high_anomalies` marks no reading. A reading marked by an earlier upload stays marked on a re-upload, as the
  stored row stays (§11.17.5).
- **F96. The response changes with it:** `high_anomalies`, `episodes` and `anomalies_detected`
  (`upload_portions.py:830-846`) no longer hold the dropped hits. No schema field is added or removed.
- **F97. Pins, by reading, not measured.** `tests/fixtures/scoring_parity_snapshot.json` is compared byte for
  byte (`test_scoring_parity.py:274-285`) and holds, per case, the upload's `detectors` and
  `hit_count_whole_frame` (`_golden_corpus.py:387-409`): the `oob` and `spike` cases list `noise` among 4 and 3
  hits of three and two detectors, so each may hold a one-instant noise group; the `noise` case holds 11 hits.
  `tests/fixtures/upload_statistical_snapshot.json` holds `noise|<channel>: 1` episodes in three cases.
  `tests/workers/test_stat_chunk_invariance.py:612-634` requires a non-empty noise hit set and a persisted
  noise trigger on its July fixture. Whether any of them moves is not known.
- **F98. Live is as §11.17.1 F89 says** and is not touched: it opens and publishes on the first anomalous tick.

#### 11.18.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D105 | Where the section goes | **This section of ADR-101**, as the brief orders and as §11.15 to §11.17 did | A new ADR number: the rule, its probe and its words are defined here |
| D106 | The report gate | **`T-N1-2` depends on `T-N1-1c`** (dispatch checks that it passed and is merged) **and its step 0 reads `verdict`, `cases_lost`, `true_lost`, `noise_missed` from the committed file**; any other word than `go` blocks the worker | Trusting the brief's summary: the lesson of `T-SP-1c`. Waiting for a newer checkout: the plan does not need the figures, only the worker's start does |
| D107 | Eugene's yes | **Not assumed.** The worker may build on its branch (reversible). **The merge of `T-N1-2` into `main` is the grower-visible step (main deploys) and needs Eugene's typed yes for the behaviour change**, or the orchestrator's record that his standing permission names a grower-visible behaviour change. Each Mac run needs his typed words, as before | Blocking the plan: the plan changes nothing. Reading the coordinator's choice as the yes: §11.17.5 names Eugene, and the brief itself says whose choice it is |
| D108 | The rule in product terms | **After the fault-window suppression of the noise hits, drop every noise hit that belongs to a grouper group whose first and last instant are equal** (F93, F94). The groups are taken from `group_alerts_into_episodes` itself, so the gap and the parsing are the grouper's and cannot drift from it | Counting hits (`sample_count == 1`, or "no neighbour within the gap"): not SR1 for two hits at one instant (F94). A copy of the gap loop in `upload_portions.py`: two places to keep equal. A minimum duration or a reading count: a typed number, refused by D99 |
| D109 | The place | **`_finalize_scores_shared`, one call right after `upload_portions.py:738-740`**, one private function in the same file (§11.17.5; F92). Owner backend-engineer. No `src/config.py` edit, no second owner | The noise stage, the grouper, the writer, the query-time list: §11.17.5 (chunk dependence; the row would stay in the list; the row would still block its week) |
| D110 | Revert | **No constant, no environment variable, no flag.** The change is one function and one call in one file; the PR is squash-merged, so `git revert` of one commit restores today's behaviour together with its pins | A `src/config.py` switch: ml-engineer's file, a second owner, and a production switch the brief excludes |
| D111 | Live | **Untouched, stated:** after the merge an upload and the live path differ for a one-instant noise alert. R8 forbids that as an end state; the live form (an event only at the second tick, or none for an episode that closes with one tick) costs a later alert and is **a second decision, not planned here and not open-ended: it is owed to Eugene as a question with this plan** | Changing live in this task: F89, it needs a delay the grower pays for, which nobody measured |
| D112 | Tests and pins | **One task, one owner of the source, with its own new test file and the two stored outputs in `files_scope` up front** (the ownership table allows a worker its own change's tests; the form of `T-ST-3` and `T-PV-3`). The stored outputs are regenerated only when measured to differ, only with their own update switch | A second qa-engineer task for the stored outputs: the source PR would be red until it lands, and the revert would be two commits. Editing `test_scoring_parity.py` or `test_stat_chunk_invariance.py`: see D113 |
| D113 | When the change is wider than "one reading" | **The worker stops and reports, with the measured lines, when:** a parity case changes its upload verdict (`is_anomaly` or `fault_type`); the before/after table of the upload snapshot says `lost` above 0; the July fixture keeps no noise hit or no persisted noise trigger; any test outside `files_scope` fails | Widening the scope in advance to every file that names `noise` (75 files): most never reach the upload's final step. Letting the worker adapt a guard that says "not vacuous": the guard is the finding |
| D114 | The control-set run on the product code | **Mac run M23: the M22 command on `origin/main` after the merge**, committed by `T-N1-2c` as a second file. Read by the orchestrator with the reading of §11.18.5, fixed now. If it does not read `confirmed`, the one commit is reverted and an architect pass reads the lines | A run on the PR head before the merge: the report's commit would not be on `main` after a squash, so the record could not be checked. It gates the merge better; Eugene may ask for it, and the record task then needs another check |

#### 11.18.3 The product rule, exactly

In `_finalize_scores_shared`, on the list of noise hits left by `_suppress_fault_window_hits`:

- **Groups:** those `group_alerts_into_episodes` forms of these hits alone (they share one detector, so the
  groups are per channel; the groups of other detectors do not depend on them).
- **Dropped:** every hit whose channel and instant are those of a group whose start and end are the same
  instant. Instants are compared as instants (`_parse_iso_utc`), never as text.
- **Kept, unchanged and in their order:** every other noise hit; a hit whose timestamp does not parse (the
  grouper forms no episode of it today either); every hit of every other detector.
- The rule reads `EPISODE_GAP_SECONDS` only through the grouper. Nothing of it is a parameter.

Consequence by F93: the upload stores no `anomaly_episodes` row that SR1 would leave out, and stores every
other row as today.

#### 11.18.4 What changes for the grower, and what does not

- On an upload (both paths), a noise alert that is one instant on its channel no longer appears in the episode
  list, gets no stored row and no explanation, does not mark its reading, and no longer counts in
  `anomalies_detected`. If another detector fired on the same reading, that alert stays and the reading stays
  marked by it.
- Noise alerts of two or more instants within the gap, every other detector, every label, severity and
  threshold: as today. Rows and marks written by earlier uploads stay (F95).
- Live, the inference API and `/comprehensive`: as today (D111).
- **What it can hide:** a real burst that crosses the ratio in one window only (F86). The set holds no such
  case (§11.17.6), so neither M22 nor M23 can say what is lost there. At a slower cadence more real noise is
  one window long.

#### 11.18.5 Mac run M23 and its reading, fixed before the run

On `origin/main` after `T-N1-2` is merged (free, read-only, no paid call, two uploads into scratch sites that
are removed; **Eugene's typed words**):

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.single_noise_probe --out-dir "$HOME/grovsen-control-set-m23"
```

The orchestrator places the file at `tasks/m23/control_set_single_noise_probe.json` of the main checkout;
`T-N1-2c` commits it as `tests/research/results/control_set_single_noise_probe_product.json`. If M23 is taken
on `origin/main`, the orchestrator uses the next free number for the run and the directory; the committed file
name stays.

The probe now measures the product: its arm `today` is the changed upload. With M22 = the committed
`control_set_single_noise_probe.json`, the reading is **`confirmed`** when all of these hold, and
**`not confirmed`** otherwise:

| Check | Why |
|---|---|
| `verdict` is `no_single` | the product stores no row SR1 would leave out |
| `noise.real.left_out` and `noise.generated.left_out` are 0, and `raw_left_out` too | the same, per upload |
| `noise.<upload>.episodes` equals M22's `episodes` minus M22's `left_out`, on both uploads | nothing else went, and nothing new came (a freed week would show here) |
| `scores.today` equals M22's `scores.without_single` | the product gives the score the filter promised (the brief expects 14 of 23; that figure is the brief's, not a criterion of any task) |
| the entry of `R13` has `result_today` pass | the gain named by the brief |
| for every case listed in both files, M23's `result_today` equals M22's `result_arm` | no listed case moved |

`not confirmed` → the orchestrator reports to Eugene with both files; the pre-registered action is the revert
of the one commit (D110), then an architect pass. Nothing of SR1 changes after the run.

#### 11.18.6 Tasks and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-N1-2` | backend-engineer | The rule of §11.18.3 in `upload_portions.py`, its tests, the two stored outputs if they move | **yes**: upload only (§11.18.4) |
| `T-N1-2c` | qa-engineer | Commit the M23 report as the orchestrator placed it | none (a record) |

| Step | Needs |
|---|---|
| Dispatch `T-N1-2` | `T-N1-1c` passed and merged (D106). The worker's step 0 reads `go` from the file |
| **Merge `T-N1-2`** | verifier PASS, the CI full suite green on its PR, code review, **and Eugene's yes for the behaviour change** (D107). Squash merge (D110) |
| **Mac run M23** | Eugene's typed words |
| Dispatch `T-N1-2c` | the M23 file at `tasks/m23/` |
| Keep the change | the orchestrator reads `confirmed` (§11.18.5) |
| The live form | Eugene's answer to D111; an architect pass of its own |

#### 11.18.7 Limits

- Nothing was run. F97 is a reading list; which tests fail is measured by the worker first (its step 1), and a
  failing test outside its scope stops it (D113).
- The M22 figures are the brief's. Gate 2 (Eugene's yes) is open as this section is written.
- F93 holds for rows the upload writes. A site already holding older one-instant rows keeps them.
- M23 reads the stored rows, as M22 did: the episode list and the reading marks are covered by the worker's
  tests on the response, not by the Mac run.
- §11.18.5's last two checks see only the cases the probe lists (those with a `noise` row in either arm, those
  that differ, and R13); the score check covers the rest as a count, not case by case.
- After the merge upload and live differ for this alert form until D111 is answered.
- No score and no test count is briefed as a target.

### 11.19 Amendment of 2027-01-02: the rows inside one stay at the limit counted as ONE episode, for both ends of the R01 label, measured offline first (rule RG1; probe `T-RG-1`, record `T-RG-1c`; Mac run M24)

Goal: the brief `analysis/detection-refactor/r01-group-probe-brief-2027-01-02.md` (coordinator order of 2 Jan
07:33 UTC): the part of R01 that does not wait for the label. The brief's figures, **not measured by this
pass** (it names the M17, M22 and M23 files as their source): R01 matches 21 rows on humidity today:
`pinned_at_limit` 1 (24 Nov 22:00 to 25 Dec 08:50), `stuck_fault` 17 (first start 24 Nov 22:00, last end
25 Dec 08:50), `stuck_tolerant` 2 (shadow), `noise` 1 (24 Nov 14:15 to 15:40). R01 expects exactly 1. The
reading is 100 until 25 Dec 08:50. R04 shares 2 matched rows with R01.

The question: if the rows that lie inside one stay at the limit were counted as one episode, does R01 pass,
with the label end as stored (25 Dec 07:15) and with the end where the data leaves the limit (25 Dec 08:50);
and is any other case, any silent week or any labelled true episode lost?

Plan only. The architect has no shell: nothing was run and `origin/main` was not compared with this checkout.
**Nothing here changes `src/`, `cases.json`, a switch, a flag or a Railway variable, and no product task is
planned.** Read for this pass: the brief; §11.9 (`:2548-2819`), §11.10.1 to §11.10.4, §11.12 (to §11.12.8),
§11.16 to §11.18 of this ADR; `tests/research/control_set/score.py`, `single_noise_probe.py`,
`humidity_stuck_probe.py` (all three whole), `episodes.py:150-260`, `:440-562`, `run.py:185-227`,
`leave_one_out.py:112-126`, `schema.py:14-78`, `noise_probe.py:380-495`, `types.json`, `cases.json` (R01, R04,
R11 to R13, G05, G09); `src/api/services/site_detection_alerts.py:225-304`; the task records `T-HL-1` to
`T-N1-2c`. **Not read:** ADR-102 and ADR-047 themselves (their rules are read as `score.py` and
`noise_probe.label_rows` apply them); the M17 to M23 reports; `docs/refactor/why-10-cases-fail-2027-01-01.md`
(the "1 Jan analysis" of the brief); `pinned_at_limit.py`; PR 479 (rule MG1 is not merged and nothing here
depends on it); anything under `web/`.

#### 11.19.1 What the score does with R01 today, and what grouping can and cannot change

- **F99. "Exactly 1" is three tests in a fixed order** (`score.py:157-165`): the number of matched episodes
  is 1; the one episode starts within `tolerance_start_hours` of the period start; it ends within
  `tolerance_end_hours` of the period end. A match is any episode that shares a channel, has a counted type
  and overlaps the period widened by both tolerances (`:68-98`). R01 counts every type on `humidity` with 6 h
  before and 1 h after (`cases.json:26-41`).
- **F100. The row before the stay still counts.** The brief's `noise` row (14:15 to 15:40) lies inside R01's
  widened window (it opens 6 h before 17:45) and before the stay (22:00). The brief rules that it is not
  grouped. **On the brief's own figures R01 then matches 2 episodes and fails on `count` with either label
  end.** Arithmetic on reported figures, not a measurement.
- **F101. The later end widens R01's window into R04.** With the end at 08:50 and 1 h after it, R01's window
  runs to 09:50. R04's period is 09:05 to 09:35 on `humidity` and `measured_hd` (`cases.json:165-185`). Every
  humidity row of R04's event then matches R01 too. And with either end, the group (it ends 08:50) overlaps
  R04's window (it opens 08:35), so R04 still matches it beside its own row. This is the interlock of the
  1 Jan analysis; grouping does not remove it. Arithmetic, not measured.
- **F102. Without the row of F100, the end decides.** A group that ends 08:50 is 1 h 35 min after 07:15: it
  would read `end_out_of_tolerance` with the stored end and be inside the tolerance with 08:50. The start
  (22:00 against 17:45) is inside 6 h.
- **F103. What a group can do to other cases, by the rule's form.** When every grouped row lies inside the
  stay, the group has the stay's channel, a span that covers each row and every source of its rows. So a
  case that matched one of the rows matches the group: **a `1+` case cannot lose its match and a `0` case
  cannot be gained.** Two things can still move: a case that counts exactly 1 (R01, R04), and a case that
  counts **named types**: the group carries the stuck sources over the whole stay, so it can match a window
  where only the `pinned_at_limit` row lay (G09 counts the two stuck types only, `cases.json:1049-1064`). The
  second is a false gain; the probe has a word for it (`wider`, the word of §11.12.4).
- **F104. Nothing is dropped.** RG1 is a way of counting, not a filter: every stored row is either unchanged
  or inside exactly one group. A labelled true `stuck_tolerant` row inside a stay is *absorbed*, not lost;
  a `pair_air_canopy` row can never be grouped (its source is not one of the three).
- **F105. The product already has one rule of this family, the other way round.** An alert-mode
  `stuck_tolerant` episode that a `stuck_fault` row covers gets no alert row
  (`site_detection_alerts.py:270-296`). Nothing joins rows to a `pinned_at_limit` row (§11.10.4 F21); that is
  steps 2 and 3 of §11.9.4 and R3 of §6, not built.

#### 11.19.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D115 | Form of the arm | **A second view of the stored episodes of each upload, in one process** (as D92, D98): the view `grouped` replaces each stay and its rows by one episode | A child that patches the alert writer or the list: a product change in test code through a private seam |
| D116 | What a stay is | **A stored `pinned_at_limit` row** (site table, that source alone, one channel). Its span is the window; no number is typed and no channel key or quantity is named: the kind exists for relative humidity only (rule D25) | The key `humidity` (a vendor name). A window derived from the readings: that is the kind's own job, already done |
| D117 | Which rows join | Rows on exactly the stay's channel whose sources are all among `pinned_at_limit`, `stuck_fault`, `stuck_tolerant` and whose span overlaps the stay's (closed spans), as the brief words it. **A row of any other source, or with one more source, or on another or a second channel, stays its own episode** | "Every row on the channel inside the stay": the brief excludes the noise row, and a noise or pair row says another thing than "held at the limit" |
| D118 | The group's span | **The stay's span** (the brief: "the span of the pinned_at_limit row is the window"). A joined row that starts before the stay or ends after it is counted (`beyond`), and any such row stops the reading (`member_beyond_span`): the group would then say less than its rows | The union of the spans: a stuck row that reaches outside the stay would move the start or the end of the one episode R01 is judged on, and widen the group into other windows |
| D119 | The two label ends | **Two typed constants** (the question's fixed input): `2026-12-25T07:15:00+00:00` and `2026-12-25T08:50:00+00:00`. The first must equal R01's stored end, else `not_comparable`. The second is set on **a deep copy of the loaded cases**, in `period.end` and `expected.period.end` of R01 only; the tolerances stay. `cases.json` is not written. **Which end is right is Eugene's open point** (`cases.json:46`: "period limits not confirmed"); the probe reports both and chooses none | Reading "the data end" from the readings: a second rule. Editing `cases.json`: a change of the set (ADR-102), and Eugene has not answered |
| D120 | **Added by this pass: a fourth score** | The brief names three arms (today; grouped; grouped with 08:50). The probe also scores **today with 08:50**, so that each grouped score is compared with today under the same label. Otherwise the effect of the label (F101) and of the grouping cannot be told apart | Three scores only: a case "gained" in the third arm could be the label's doing |
| D121 | Labelled true episodes | **Lost = dropped, which cannot happen** (F104; checked as `row_lost`). **Absorbed** true, false and unclear `stuck_tolerant` rows are counted and go to Eugene with any word; they are not a condition | Absorbed true rows as a stop word (D95's strictness): HL1 removed rows, RG1 keeps them inside an episode that says "sensor probably faulty" |
| D122 | The reading, fixed before the run | Eleven words in a fixed order (§11.19.4), among them the brief's two (`r01_only_0850`, `r01_both`) and, for completeness, `r01_only_0715` and `r01_fails_both` | The brief's two words alone: F100 says neither is the expected one |
| D123 | Run form, place, owner | One process, two uploads, no switch, no child, **one Mac command**. A new module `limit_group_probe.py` with its test file; it calls `noise_probe.make_probe(rule=False, labels=True)` as its probe callable and the helpers of `run.py`, `score.py`, `leave_one_out.py`, `humidity_stuck_probe.same_row`, and edits none. qa-engineer (`tests/`; the row "ml-engineer (research)" does not name `tests/research/control_set/`) | An arm in an existing probe: their report shapes are committed |

#### 11.19.3 Rule RG1, exactly

- **Anchor (a stay):** a normalised episode (`episodes.py:171-174`) whose `table` is `site_detector_episodes`,
  whose `sources` are exactly `['pinned_at_limit']` and whose `channels` are a list of exactly one key. Any
  mode. Anchors are taken in the order of their start instant, then input order.
- **Member:** an episode that is not an anchor, whose `channels` are exactly the anchor's one key, whose
  `sources` are not empty and all among `pinned_at_limit`, `stuck_fault`, `stuck_tolerant`, and whose span
  overlaps the anchor's: `row.start <= anchor.end and row.end >= anchor.start`, compared as instants. Any
  table, any mode. A row that overlaps two anchors joins the first.
- **Beyond:** a member that starts before its anchor's start or ends after its anchor's end.
- **Not grouped, and unchanged:** every other episode. Two kinds of them are counted per upload because they
  overlap an anchor on its channel: *mixed* (a source of the three together with another source) and
  *other source* (no source of the three; the `noise` row of R01 if it overlapped; by source).
- **Group episode:** channels = the anchor's; start and end = the anchor's; sources = the sorted set of the
  sources of the anchor and its members; table, mode and `ongoing` = the anchor's. An anchor without members
  gives a group equal to itself.
- **Views:** `today` = the stored episodes untouched. `grouped` = the same list with each anchor replaced by
  its group episode and the members removed; nothing else changes, and the input is not changed.
- **Label ends:** `end_0715` = the cases as loaded; `end_0850` = a deep copy in which R01's two period ends
  are the second constant (D119).
- **Four scores:** each view under each label end, scored as `run.run_arm` scores (`run.py:314-331`): real
  cases on the real upload, generated cases on the generated one.
- **Wider (per case and label end):** a group episode matches the case (`score.matches`) and neither its
  anchor nor any of its members matched it in the view `today`.
- **Labels (real upload only):** the ADR-047 D4 word of every stored `stuck_tolerant` and `pair_air_canopy`
  row, through `noise_probe.make_probe(rule=False, labels=True)`. A labelled row is *absorbed* when its
  detector is `stuck_tolerant` and it is the same row (`humidity_stuck_probe.same_row`: same single channel,
  same start instant) as a member of a group of the real upload.
- **The noise row of R01:** outside the stay by the brief's figures, so it is not grouped. It stays one
  episode and is counted by R01 exactly as today. The report lists R01's matched episodes that are not a
  group, by source, per label end.

Nothing of RG1 is a parameter, and nothing of it changes after the run.

#### 11.19.4 The probe and its pre-registered reading (Mac run M24)

`tests/research/control_set/limit_group_probe.py`, counts only, one command, two uploads into scratch sites.
"Lost" and "gained" compare `today` with `grouped` **under the same label end**. "R01 passes" is R01's result
in the view `grouped`. The verdict is the first word that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an upload gave no result, or the real upload no label value | architect pass on the printed lines; no figure is used |
| `not_comparable` | R01 is not in the set, its stored end is not the first constant, or a labelled row has no label | architect pass; no figure is used. (If Eugene has changed the label meanwhile, this is the word) |
| `no_anchor` | no anchor of the real upload matches R01 as stored | nothing to group for R01; architect pass on the R01 lines |
| `row_lost` | a stored row is neither unchanged nor inside exactly one group, or a row off the anchors' channels differs between the views | cannot happen by the rule: the probe is wrong. Stop |
| `member_beyond_span` | on either upload a member reaches outside its stay | the group's span is not its rows' span (D118); architect pass with the counts |
| `wider` | with either label end, a group matches a case that none of its rows matched today | **no product task**; architect pass with the case lines (F103) |
| `lost_case` | with either label end, a case that passes today fails grouped (R04, G05 and the silent weeks are cases like any other) | **no product task** |
| `r01_fails_both` | R01 fails grouped with both ends | nothing built. The R01 lines say what still stands beside the group, and whether the group alone would pass with each end |
| `r01_only_0850` | R01 passes grouped with the end 08:50 only | **the label end is Eugene's question first**; no product plan before his answer. If he confirms 08:50, the change of `cases.json` is a set change of its own (qa-engineer, ADR-102), then an architect pass |
| `r01_only_0715` | R01 passes grouped with the stored end only | an architect pass may plan the product change after Eugene's yes (§11.19.5); he is told that the end 08:50 would fail it, and why |
| `r01_both` | R01 passes grouped with both ends | an architect pass may plan the product change after Eugene's yes (§11.19.5); the label end no longer decides R01 |

Reported on every word, and no condition of it:

- the four scores; per label end the cases gained and lost; the effect of the label alone (today with 07:15
  against today with 08:50);
- per upload: anchors (by mode), members (by source and by mode), beyond, mixed, the overlapping rows of
  other sources by source;
- R01 per label end: result and reason in both views, matched counts and sources in both views, how many
  groups it matches, **its matched episodes that are not a group, by source**, and **the result and reason R01
  would have on its one matched group alone** (`score.score_case` on that one episode; None unless exactly
  one group matches);
- every case, in the order of `cases.json`, per label end: result, reason, matched count and sources in both
  views, and its `wider` count; R04, G05, R11, R12 and R13 are in this list like all others;
- the interplay of R01, R04 and G05: for each two of them on one upload, the episodes both match, per view
  and label end;
- the labelled set: true, false and unclear per kind; the absorbed `stuck_tolerant` rows by word, and how
  many of them are in a group that R01 matches.

Expected by the architect: **`r01_fails_both`, reason `count`** (F100, F101), unless an earlier word applies.
This is arithmetic on the brief's figures. What the run adds is what nobody has: whether the 17 and the 2
rows all lie inside the stay, what exactly stands beside the group with each end (the noise row; R04's rows
with 08:50), whether the group alone would pass (F102), and that no other case moves.

#### 11.19.5 If the word is `r01_both` or `r01_only_0715`: how a product change would look (not planned)

This is steps 2 and 3 of §11.9.4 and the grouping R3 of §6. Two forms; the later pass chooses after reading
the code named here, none of which was read beyond the lines cited.

- **Form A, at the write (the form of F105).** In `site_detection_alerts.py` an alert-mode `stuck_tolerant`
  episode inside an alert-mode `pinned_at_limit` stay of its channel gets no alert row; and the `stuck_fault`
  rows of the upload inside such a stay are not shown as rows of their own. Owner **backend-engineer**
  (`src/api/`). The `stuck_fault` rows are written by the upload before the site detectors run, so "not
  shown" is either a mark on the stored row (a column: `alembic/`, same owner) or a rule at the list. **Only
  under an alert-mode stay**: a shadow stay is not in the list (§11.9.1 F13), and the exact rule's rows are
  then the only thing the grower sees; condition (c) of §11.9.4 step 2 (the stay must block its calibration
  week) holds for alert rows only (§11.10.4 F22).
- **Form B, at the read.** The episode list (`anomaly_episode_service.py`, backend-engineer) shows the stay as
  one row and its rows under it; stored rows do not change, so nothing is lost and the revert is one commit.
  A count or an opened list of the rows under the stay is **frontend-engineer** (`web/`), a second task. The
  control set reads stored rows (`episodes.py:177-248`), so under form B it sees no change unless it adopts
  RG1 as its way of counting: an amendment of ADR-102 and a qa-engineer task. **Recommended to be weighed
  first**: it matches "one episode" (Eugene, 28 Dec) and the rule of this plan that nothing is hidden.
- **No ml-engineer edit by reading**: no kind is added, `pinned_at_limit.py` and `src/config.py` are not
  touched. A switch constant, if Eugene wants one, would be `src/config.py` and a second owner.
- **Upload and live.** `stuck_fault` is an upload rule (§11.9.1 row 10); `pinned_at_limit` runs on the upload
  and on the timer; the live tick has neither (row 11). Form A must run for both triggers of
  `write_alert_rows` (`:231`); form B is path-independent because the list is built at query time.
- **What the grower sees:** for a month at the limit, one row "Sensor probably faulty, reading held at its
  physical limit: humidity" (§11.10.1 D30) instead of that row and one "stuck" row per freeze. Rows already
  stored stay (form A) or are unchanged (form B). What stands outside the stay (the noise row before it, the
  step down after it) stays a row of its own.
- **Pins to put in `files_scope` up front** (a reading list by Grep of 2027-01-02 over `tests/` for
  `pinned_at_limit`; none of the files was read): `tests/api/test_site_detection_alerts.py`,
  `test_site_detection_pinned_kind.py`, `test_site_detection_data.py`, `tests/api/llm/test_f1_site_detectors.py`;
  for the list: `tests/api/test_episode_grouping.py`, the harness `tests/api/_episode_view_fixtures.py` with
  its three users (the lesson of ADR-121: a harness that counts calls is a pin), and the stored outputs of
  §11.18.1 F97. **Registry and switch pins** (`tests/models/test_site_detection_contracts.py`,
  `test_site_detection_switch.py`, `test_site_detection_kill_switch.py`, `test_site_detection_pinned_at_limit.py`,
  `tests/research/control_set/test_schema.py`, `types.json`): none moves by reading, because no kind, source
  or switch key is added. That pass starts from a measured list of failing tests, not from this one.
- **Eugene's typed word:** for the change itself (rows leave the list or move under another row), for the
  label end, for each Mac run. **No production switch or Railway variable is involved**;
  `SITE_DETECTOR_ALERTING_FORCE_OFF` decides only whether the stay is an alert row at all, and its production
  value was not read.

#### 11.19.6 What the probe cannot show

- **Which label end is right.** It reports both.
- **The product.** A view of stored rows is neither form of §11.19.5: it says nothing about the list, the
  alert rows, the explainer, calibration weeks or the timer.
- **Whether an absorbed row was a fault of its own.** A `stuck_tolerant` row labelled true inside a stay is
  counted, not judged.
- **R04.** It keeps matching the group with either end (F101); making R01 and R04 both pass needs a decision
  on the labels or on the tolerance, which is Eugene's.
- **Another site.** One file, one stay of a month; a site that saturates healthily for long has no such row.

#### 11.19.7 Tasks, the Mac run, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-RG-1` | qa-engineer | `limit_group_probe.py` and its tests: rule RG1, the four scores, the labels, the counts-only report, the verdict word | none (tests only) |
| `T-RG-1c` | qa-engineer | Commit the M24 report as the orchestrator placed it | none (a record) |

| Step | Needs |
|---|---|
| Dispatch `T-RG-1` | nothing beyond this plan |
| **Mac run M24** (free, read-only, no paid call, two uploads into scratch sites that are removed) | **Eugene's typed words.** The brief says free Mac runs are covered without a new yes until 10:00 Lisbon of 2 Jan; this pass did not verify that. **A run that starts after that time needs his new yes** (the orchestrator checks the clock; the plan does not wait for it) |
| Dispatch `T-RG-1c` | the M24 file at `tasks/m24/` |
| An architect pass for a product task | the committed report reads `r01_both` or `r01_only_0715`, **and Eugene's yes** |
| A change of R01's label end | Eugene's answer; never an agent's choice |

M24, on `origin/main` after `T-RG-1` is merged (if the number M24 is taken there, the orchestrator uses the
next free one for the run and the directory; the committed file name stays):

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.limit_group_probe --out-dir "$HOME/grovsen-control-set-m24"
```

Bring back the printed lines and `control_set_limit_group_probe.json`; the orchestrator places it at
`tasks/m24/control_set_limit_group_probe.json` of the main checkout. The paths are those of §11.18.5, not
checked.

#### 11.19.8 Limits

- Nothing was run. Every count and every time of day in this section is the brief's; none is measured by this
  pass, and none is a target. F100 to F102 are arithmetic on them.
- The two label ends are typed as UTC, the zone of `cases.json`. That 08:50 in the brief is UTC was not
  verified; the probe compares its first constant with the stored end and reads `not_comparable` if they
  differ.
- RG1 was written knowing R01's rows: not a blind rule. It types three source names and no number.
- Whether the stay of R01 is stored in alert or in shadow mode in a scratch upload is not known; the report
  says it, and form A of §11.19.5 depends on it.
- Two anchors of one channel that overlap each other are not expected (one binding per channel, D25) and are
  not handled beyond "a row joins the first".
- The fourth score (D120), the words `member_beyond_span`, `wider`, `r01_fails_both` and `r01_only_0715`, and
  the reading of "lost" as "dropped" (D121) are the architect's, not the brief's.
- The label step measures every stored `stuck_tolerant` and pair row of the real upload, as in M21 and M22;
  its run time is not known here.
- No score and no test count is briefed.

### 11.20 Note of 2027-01-02: R01's label end 08:50 cannot be stored as briefed; it needs one more answer from Eugene (no task planned)

Goal: the brief `analysis/detection-refactor/r01-label-end-brief-2027-01-02.md`. Eugene typed on 2 Jan 10:35 UTC
"Місяць вологості - згоден": the month at 100 % ends 2026-12-25 08:50 (last sample at the limit), not the
stored 07:15. The brief asks for one qa-engineer task that sets R01's `period.end` and `expected.period.end` to
`2026-12-25T08:50:00+00:00`, tolerance unchanged, `set_version` 3, and a note that names the date and 08:50.

**Result: no task is added to `.agents/tasks.json`.** Read in this checkout, the edit as briefed makes the
committed set invalid, and every valid form of it changes a tolerance, a type list or the meaning of the
answer. Those are labels: Eugene's, not an agent's (§11.19.7). Plan only; the architect has no shell, nothing
was run.

Read for this pass: the brief; §11.19; `tests/research/control_set/cases.json:1-60`, `:156-203`;
`schema.py:204-404`; `test_schema.py:100-224`, `:378-390`; `ai_check/test_episodes.py:203-218`; ADR-102 D2
(`:100-131`), §5 (`:462-524`), §11.2 and §11.3 (`:786-840`); Grep over `tests/`, `docs/`, `scripts/`, `.github/`
for `07:15`, `R01`, `cases_sha256`, `set_version`, `cases.json`. **Not read:** `limit_group_probe.py` and its
test (task `T-RG-1` is `done`, but neither file is in this checkout, so the checkout is behind `origin/main`
or on another line; the orchestrator compares them); the M24 report; `charts.py` beyond its paths; `types.json`.

#### 11.20.1 Findings

- **F106. With the end 08:50 and the tolerance unchanged, R01 and R04 conflict and `load_cases` raises.**
  R01's window would end 09:50 (08:50 plus `tolerance_end_hours` 1, `cases.json:40`). R04's window opens 08:35
  (09:05 minus 0.5 h, `cases.json:166`, `:183`). Both are real, share `humidity`, count `*` and expect exactly
  `1`. `schema._pair_conflicts` (`schema.py:375-388`) then asks whether one episode could pass both: the start
  ranges are a month apart, so it returns a conflict, and `validate_cases` fails with "conflicting cases
  (ADR-102 L6)" (`:329-331`). `schema.load_cases()` validates on every load, so every runner, probe and chart
  command stops, and `test_committed_cases_and_types_files_are_valid` fails (`test_schema.py:126`). Today the
  windows do not touch (08:15 against 08:35); ADR-102 §5 chose them so on purpose (`:517-518`).
- **F107. The rule is right, not an accident.** With R01's window open to 09:50, R04's own step episode
  matches R01 as a second episode. R01 and R04 could never both pass. This is F101 of §11.19.1, which the
  validator also enforces; §11.19 did not say so.
- **F108. No tolerance of R01 alone repairs it.** 08:50 is already after 08:35. The windows stay apart only
  when R01's end tolerance plus R04's start tolerance is **under 0.25 h** (08:50 to 09:05).
- **F109. The note may hold no digit** (`schema.py:224-225`; `test_schema.py:378-381`; ADR-102 D2). "Confirmed
  on 2027-01-02, data end 08:50" cannot be written there. The date and the time live in this section, in the
  commit and in `expected.period.end`; `confirmed_at` stays `2026-12-24` as the brief says.
- **F110. `set_version` must rise to 4**, against the brief's "stays 3": ADR-102 D2 (`:114-117`) says a change
  of any `expected` block raises it, and §11.3 needs a row that says what version 4 compares with. No test
  pins the committed version (Grep: the tests type their own versions in hand-built files).

The orchestrator can confirm F106 in the main checkout with one command (expected output `[('R01', 'R04')]`):

```
./venv/bin/python -c "import copy; from tests.research.control_set import schema as s; c=copy.deepcopy(s.load_cases()['cases']); r=next(x for x in c if x['id']=='R01'); r['period']['end']=r['expected']['period']['end']='2026-12-25T08:50:00+00:00'; print(s.conflicts(c))"
```

#### 11.20.2 The choice for Eugene

| # | Option | What it costs | |
|---|---|---|---|
| A | Both ends 08:50, **and** R01 `tolerance_end_hours` and R04 `tolerance_start_hours` lowered so that they sum to under 0.25 h. Architect's proposal for the numbers: 0.1 and 0.1 (six minutes each; one sample is five). R01's window then ends 08:56 and R04's opens 08:59 | Two tolerances change, one of them R04's. The one episode of R01 must end within six minutes of 08:50, and R04's must start within six minutes of 09:05. **The score can move**: the stay (it ends 08:50 by the brief's figures) no longer lies in R04's window, so R04's count changes; what R01 and R04 then read is a Mac run's to say | **recommended** |
| B | Both ends 08:50, tolerances unchanged, and the two cases stop counting `*`: each names its own types, with no type in common | Changes what R01 means ("one episode whatever its type", ADR-102 §5) and drops rows from both counts. A larger label change than the one Eugene answered | no |
| C | Only `period.end` (the situation on the chart) becomes 08:50; `expected.period.end` stays 07:15, as R02 keeps two periods (ADR-102 `:490-492`) | Valid and no score change, but the expectation stays 1 h 35 min early: a single episode that ends 08:50 would still read `end_out_of_tolerance` (F102). It records the answer and does not use it | only if Eugene wants no tolerance touched |
| D | Change rule L6 or the way a window matches | An amendment of ADR-102 D4, `schema.py`, `score.py` and a new meaning for every score. Not an XS task | no |

The question to Eugene, in one line: *"08:50 with the 1 h end tolerance reaches into R04 (the step at 09:05),
and the set refuses that. May R01's end tolerance and R04's start tolerance both become 0.1 h?"* His typed
word for A (with his numbers), or for C, opens one architect pass that writes the task.

#### 11.20.3 What that task will hold (fixed now, so the next pass is short)

- **Owner and scope:** qa-engineer; `files_scope` is `tests/research/control_set/cases.json` alone.
- **Pins, by Grep of 2027-01-02 in this checkout:** none to edit. No test types R01's end, its note or the
  committed `set_version`. The tests that read the committed set (`test_schema.py:106-206`,
  `ai_check/test_episodes.py:203-217`, `:381-387`, `ai_check/test_score.py:603-608`, the `schema.load_cases()`
  calls in `test_pinned_probe.py`, `test_merge_probe.py`, `test_slope_probe.py`, `test_regime_probe.py`,
  `test_pipe_regime_probe.py`, `test_setpoint_probe.py`) check validity, ids, counts of cases, label status or
  a hash computed from the file at test time. They pass on any valid set. `charts.py` reads the file at run
  time and has no stored period. No doc outside `docs/architecture/` names the end 07:15.
- **The hash:** `cases_sha256` changes. The nine committed `control_set_*.json` files under
  `tests/research/results/` keep the old hash and version 3 and are **not edited**; no test compares them
  with the file. Tools refuse a stored score of another hash: `leave_one_out.py:336-338` and
  `ai_check/episodes.py:120-122`. A run after the change needs a fresh `control_set_score.json` of the same
  run (the one command `run_all` makes it).
- **`limit_group_probe` (M24):** it types the stored end 07:15 and reads `not_comparable` once the label
  differs (§11.19.4, by design). Its spec says no test of it reads the committed set; not verified here. It is
  not edited; its committed report stays the record of version 3.
- **Note text (no digit):** `cause open. Confirmed signal or silence; period end confirmed by Eugene as the
  last sample at the limit; period start not confirmed.` It keeps `cause open`, so `schema.py:256-257` holds.
- **ADR-102:** the same architect pass amends §5 (`:472`, `:498`, `:517`, `:568`), D2 and §11.3 (version 4).
- **Expected effect:** under C, no score change. Under A, R01 still fails on `count` by the brief's figure of
  21 matched rows (not measured by this pass), and R04 may move (row A above). No number is briefed.
- **Nothing else is built.** No `src/` file, no probe, no switch, no Railway variable.

#### 11.20.4 Limits

- F106 to F108 are read from `schema.py` and `cases.json` of this checkout and are arithmetic; the command
  above measures F106. If `schema.py` on `origin/main` differs, this note is void and the brief's task stands.
- The pin list is a Grep of a checkout that lacks at least the two `T-RG-1` files.
- The numbers 0.1 and 0.1 are a proposal for a question, not a label and not a target.

### 11.21 Amendment of 2027-01-02: option A of §11.20.2 is taken; R01 ends 08:50, two tolerances become 0.1 h, `set_version` 4 (task `T-R01-END`)

Goal: the update of 2 Jan 10:41 UTC at the end of `analysis/detection-refactor/r01-label-end-brief-2027-01-02.md`.
The coordinator chose option A under Eugene's standing rule "take the recommended one". **Eugene typed the end
08:50 himself (10:35 UTC); the two tolerances are the coordinator's choice under that rule, not his typed
numbers.** The note of R01 says so, and ADR-102 §12 records it.

Plan only; one task; nothing under `src/`, no probe, no switch, no Railway variable. The ADR-102 text is amended
by this pass (its §12, with D2, §5 and the row of §11.3).

#### 11.21.1 What this pass read, and the state of `origin/main`

**The architect has no shell: `git fetch` was not run by this pass.** What was read instead:

- `.git/logs/refs/remotes/origin/main`: the last stored fetch moved `origin/main` to `c2027ea4` at 10:36 UTC of
  2 Jan, five minutes before this dispatch. Whether the remote has moved since is not known.
- The main checkout is on `claude/project-thread-255m40` (`d5e1a149`) and is **not** `origin/main`: it holds
  neither `limit_group_probe.py` nor `control_set_single_noise_probe_product.json`.
- **The pins were therefore read in the worktree `.claude/worktrees/T-RG-1`**: branch `agent/T-RG-1`, created
  from `origin/main` `f41880ef` at 08:04 UTC of 2 Jan, plus the two probe files of `T-RG-1`. It is the nearest
  tree to `origin/main` a Read can reach. What `origin/main` gained between `f41880ef` and `c2027ea4` was not
  read. **Step 0 of the task re-measures every pin on `origin/main` itself**, so a difference stops the worker
  instead of passing unseen.

Read in that worktree: `cases.json` (R01, R04 whole; the ids, periods, channels and tolerances of all 23 cases);
`schema.py` whole; `test_schema.py:1-235`; `ai_check/test_episodes.py:16-20`, `:94-107`, `:203-218`, `:368-387`;
`ai_check/test_score.py:599-610`; the `schema.load_cases()` calls of `test_merge_probe.py:521-532`,
`test_pinned_probe.py:480-486`, `:514-530`, `test_setpoint_probe.py:616-652`; Grep over `tests/` for
`CASES_PATH`, `load_cases(`, `cases.json`; over `tests/research/control_set/test_*.py` for `results/`; over
`docs/` (outside `docs/architecture/`) and `scripts/` for `07:15`, `cases_sha256`, `control_set`; over
`.github/workflows/` for `tests/research`; `charts.py` (its period and tolerance lines); `run_all.py` (its
arguments). **Not read:** the M24 report (not committed, `T-RG-1c` is `todo`, no file under `tasks/m24/`);
`score.py` (F99 of §11.19.1 is taken as read there); the nine result files; `limit_group_probe.py` beyond its
`--cases` default and its report keys.

#### 11.21.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D124 | The label | **R01 `period.end` and `expected.period.end` = `2026-12-25T08:50:00+00:00`** (Eugene, 2 Jan 10:35 UTC). Start unchanged (17:45, not confirmed) | Option C (only `period.end`): records the answer and does not use it (§11.20.2) |
| D125 | The tolerances | **R01 `tolerance_end_hours` 1 -> 0.1; R04 `tolerance_start_hours` 0.5 -> 0.1.** Sum 0.2 h, under the 0.25 h of F108. R01's window then ends 08:56 and R04's opens 08:59; one sample is five minutes. R01's start tolerance (6) and R04's end tolerance (1) stay | Unequal numbers (0.2 and 0, or 0 and 0.2): a tolerance of 0 fails an episode one sample off. Larger numbers: the set refuses them (F106) |
| D126 | `set_version` | **4** (ADR-102 D2: an `expected` block changes). The row of ADR-102 §11.3 says what version 4 compares with | 3, as the first brief said: two score files of one version with different expectations |
| D127 | The note of R01 | `cause open. Confirmed signal or silence; period end confirmed by Eugene as the last sample at the limit; period start and tolerances not confirmed.` No digit (F109); keeps `cause open` (`schema.py:256-257`). **"and tolerances" is added to the text of §11.20.3**: the tolerances are the coordinator's | The date and the time in the note: the validator rejects a digit |
| D128 | What stays | `label_status`, `confirmed_by`, `confirmed_at` (`2026-12-24`) of both cases; R04's note (`period limits not confirmed` is still true of R04); every other case; `types.json` | A new `confirmed_at`: the field dates the signal-or-silence answer; the end's date lives here and in the commit |
| D129 | The edit | **By hand, six lines of `cases.json`** (`:2`, `:24`, `:37`, `:40`, `:46`, `:183` in the tree read). No re-serialising: a rewritten file would hide the change in a diff of a thousand lines | `json.dump` of the loaded document |
| D130 | Scope | **`tests/research/control_set/cases.json` alone**, qa-engineer. No pin moves by reading (§11.21.3). A test that fails is reported, not edited | Listing test files "in case": a scope wider than the finding invites an edit of a test toward the new file |
| D131 | The score | **Not part of the task.** A free Mac run by the orchestrator reads it (§11.21.5). No figure is briefed | A score in the acceptance: the architect has none |

#### 11.21.3 Pins, listed up front (tree of §11.21.1; line numbers of that tree)

| What | Where | Moves? |
|---|---|---|
| Validity, 23 cases, 19 types, no conflict | `test_schema.py:120-127` | no: the new set is valid by reading (below); the counts do not change |
| Ids, kinds, channels of real cases | `test_schema.py:130-147` | no |
| Generated cases and G09, G05 | `test_schema.py:150-206` | no: no generated case is touched |
| A hash computed from the file at test time | `ai_check/test_episodes.py:217`; `test_merge_probe.py:530`, `test_pinned_probe.py:522`, `test_setpoint_probe.py:625`, and the same line in `test_slope_probe.py`, `test_regime_probe.py`, `test_pipe_regime_probe.py` | no: both sides are computed in the test |
| The committed file is read and not written | `ai_check/test_episodes.py:372-387`, `ai_check/test_score.py:603-608` | no |
| The committed cases through an upload of fixture A | `test_merge_probe.py:521-532`, `test_pinned_probe.py:514-530`, `test_setpoint_probe.py:616-652`, and the like tests of the slope, regime and pipe probes | **by reading no**: each asserts a verdict word of the module and shapes, no count. **Not proven**: fixture A holds the days around 25 Dec, so R01 and R04 are scored on it with the new windows; step 0 and the package run of the task measure it |
| The committed `set_version` | none (Grep: tests type versions only in files they build) | no |
| R01's end, its note, either tolerance as a literal of the committed set | none in `tests/`; `limit_group_probe.END_STORED` is the probe's own constant | no test reads the committed set against it (verifier of `T-RG-1`, its evidence line on `cases.json`) |
| `charts.py` | reads the file at run time (`:67-85`, `:148-149`, `:340-371`); no stored period | no; the next chart of R01 shows the shaded period to 08:50 |
| Docs | none outside `docs/architecture/` names the end 07:15 (Grep of `docs/`, `scripts/`) | no |
| CI | `tests/research` runs in `research-tests.yml` (`pytest (research)`), not in `backend-tests.yml` | the task's PR needs **that** job green as well |
| Result files | the `control_set_*.json` files under `tests/research/results/` carry older hashes and versions 2 or 3; no test compares them with the file | **not edited** |

Validity by reading (`schema.py:348-394`): R01's window becomes 24 Nov 11:45 to 25 Dec 08:56; R04's 25 Dec
08:59 to 10:35. They no longer intersect, so `_pair_conflicts` returns False for the pair. R01's window grows
by 41 minutes at its end (08:15 to 08:56); the only other real case that expects `humidity` there is R04 (R11
to R13 are weeks of February, May and July; R02, R06, R07 and R14 do not expect `humidity`, and no case has it
as a silent channel). R04's window only shrinks.

#### 11.21.4 How a run after the change differs

- **A new `cases_sha256` and `set_version` 4** in every report.
- `leave_one_out.py:337-338` and `ai_check/episodes.py:120-122` refuse a stored score of another hash: a tool
  that pairs a score with the cases needs a `control_set_score.json` of the same run (`run_all` makes it).
- **`limit_group_probe` reads `not_comparable`** from then on (its first end constant no longer equals the stored
  end; §11.19.4, by design). **Mac run M24 has not been brought back** (no file under `tasks/m24/`). If M24 is
  still wanted as a measurement, it runs on `origin/main` **before** `T-R01-END` is merged; after the merge its
  word is `not_comparable` and `T-RG-1c` would record only that. The orchestrator decides the order; the plan
  does not wait for it.
- Every earlier probe report stays the record of version 3 and is not edited.

#### 11.21.5 Expected effect, and the Mac run (the orchestrator's, free; not a task)

- **R01: still fails on `count`** by the brief's figure of 21 matched rows (not measured by this pass; no
  target). The noise row before the stay still lies in the start window (F100).
- **R04 may move, either way.** The rows that end 08:50 (the stay and the last `stuck_fault` row, by the
  brief's figures) no longer reach R04's window, so its matched count can fall. And its one episode must now
  start within six minutes of 09:05: a step episode that starts earlier than 08:59 or later than 09:11 reads
  `start_out_of_tolerance`. What R04 reads is the run's to say.
- **No other case can move by the rule's form**: a per-case line depends on the case's own `expected` block and
  the stored episodes (F99), and only R01 and R04 change.

The run, by a person on Eugene's Mac, with Eugene's words for a free Mac run (command of ADR-102 D9):

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.run_all --out-dir "$HOME/grovsen-control-set-v4"
```

Reading, fixed now:

1. The reference is a version 3 score **of the same product code**. `T-R01-END` changes no product file, so a
   `run_all` on `origin/main` just before the merge (another out-dir) is that reference. If the orchestrator
   uses an older version 3 score instead, detector changes merged since are mixed in, and step 3 cannot be read.
2. A change of R01's or R04's line between the two is **the effect of the label** and is reported as such,
   apart from every detector gain. It is not a gain of detection.
3. **If any other case differs, stop**: by the rule's form it cannot, so either the two runs are not of the same code
   or the reading above is wrong. Architect pass with both files.

Committing the version 4 score is **not planned here**. It needs one decision first: a new file name (the
committed `control_set_score.json` is the version 2 record of ADR-111 §9 and is not overwritten). A record task
of the `-c` pattern follows when the orchestrator has the file and names the run.

#### 11.21.6 Task

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-R01-END` | qa-engineer (`tests/`) | Six lines of `cases.json`: D124 to D127 | none in the product; the control set's expectations for R01 and R04 |

#### 11.21.7 Limits

- No fetch and nothing run by this pass (§11.21.1). The pins are a reading of a tree behind `c2027ea4`
  (by how many commits is not known); step 0 of the task is the measurement.
- The tolerances 0.1 and 0.1 are not Eugene's typed numbers. If he names others, that is a set change of its
  own (version 5).
- Six minutes is one sample and a minute. An episode that a later product change moves by two samples at the
  end of the stay or at the step fails R01 or R04 on tolerance although the detection is right; such a line is
  read against the proposal, not against Eugene's label (ADR-102 §11.4).
- That 08:50 is UTC is the brief's statement, as in §11.19.8.
- No score and no test count is briefed.

### 11.22 Amendment of 2027-01-02: the rows shortly before a stay at the limit, and the noise rows inside it, counted with the stay as ONE episode, measured offline first; and whether R04's start tolerance lets a correct detector pass (rule RG2; probe `T-RG-2`, record `T-RG-2c`; Mac run M26)

Goal: the brief `analysis/detection-refactor/r01-noise-group-brief-2027-01-02.md` (coordinator order of 2 Jan
12:51 UTC). The brief's figures, **not measured by this pass**: M24 (rule RG1, PR 506) groups 17 `stuck_fault`
and 2 `stuck_tolerant` rows under R01's `pinned_at_limit` stay and leaves R01 with 2 matched episodes: the group
and one `noise` row on humidity, 24 Nov 14:15 to 15:40, before the stay's start (22:00). The group alone passes
with the end 08:50. Set version 4 (`T-R01-END`, main `9acd31c2`) stores that end. M25 (set version 4): 14 of 23;
R04 matches 0 rows.

Two questions: (1) does a general rule that also takes the rows shortly before the stay make R01 pass, and what
does it hide elsewhere; (2) does R04's start tolerance of 0.1 h still let a correct detector pass.

Plan only. **Nothing here changes `src/`, `cases.json`, `types.json`, a switch, a flag or a Railway variable, and
no product task is planned.** R11 and R12 are not a target of this rule (the brief: M21 loses real episodes
there); they are scored like every other case.

#### 11.22.1 What this pass read, and the state of `origin/main`

**The architect has no shell: no fetch, nothing run.** `.git/refs/remotes/origin/main` holds `9acd31c2`, the
commit the brief names. The main checkout is on `claude/project-thread-255m40` (`30569935`) and is **not**
`origin/main`: its `cases.json` is still version 3. The version 4 lines of R01 and R04 were read in the worktree
`.claude/worktrees/T-R01-END`. Step 0 of `T-RG-2` measures every name and value below on `origin/main` itself.

Read: the brief; §11.19 to §11.21 and §11.12.10 of this ADR; §3.1; in the checkout
`tests/research/control_set/limit_group_probe.py` and `score.py` (both whole), `episodes.py:140-265`, `:425-562`,
`noise_probe.py:380-495`, `merge_probe.py:88-130`, `:216-257`, `humidity_stuck_probe.py:192-199`, `types.json`,
`cases.json:1-210`; `src/models/site_detection/pinned_at_limit.py` (whole), `setpoint_check.py:62-73`,
`src/config.py:1141-1143`, `:2989`; `tests/research/product/real_data_check.py:47-83`, `:828-855`;
`tests/research/injection/faults.py:1-62`; the `cap` keys of `tests/research/results/control_set_pinned_probe.json`;
the task records `T-RG-1`, `T-RG-1c`, `T-R01-END`. **Not read:** the M24 and M25 reports (not in the repository;
`T-RG-1c` is `todo`); ADR-047 (its D4 words are read as `noise_probe.label_rows` applies them); ADR-102;
`test_limit_group_probe.py` beyond its test names; the noise stage of the upload; anything under `web/`.

#### 11.22.2 Findings

- **F111. Rule D25a already carries a window for "the same stay".** Two runs at the limit are one stay when the
  silence between them is not longer than `merge_gap(cap)`: the larger of the site gap and the cap
  (`pinned_at_limit.py:136-146`). Every stored stay row holds that value as `evidence['merge_gap_hours']`
  (`:327`). It is per site and per channel; nothing is typed.
- **F112. Rule D24a carries a second one: a day.** `setpoint_check.WINDOW_HOURS` (`setpoint_check.py:62`) is the
  window of the daily mean and the merge gap of its episodes (`:258`). It belongs to another kind and another
  quantity; it is the same for every site. Rule MG1's cycle is the same length (§11.12.3).
- **F113. On the figures at hand the two windows disagree about R01's noise row, by 20 minutes.** The silence
  between the row's end (15:40) and the stay's start (22:00) is 6 h 20 min (the brief's times). The committed
  report of the pinned probe holds `cap_source` `exact_gate` and `cap_minutes` 360 for the site's binding
  (`control_set_pinned_probe.json`, an older run): a merge gap of 6 h. **So by the stay's own window the row is
  not taken, and by the day it is.** Arithmetic on reported figures; the gap stored on today's `origin/main` is
  not measured by this pass.
- **F114. The normalised episodes do not carry the evidence** (`episodes.py:171-174`, `:224-230`). The probe
  must read the stay rows' `merge_gap_hours` in the upload's reading session, as `pinned_probe.py:498-520`
  reads site rows, and pair them with the anchors by channel and start instant
  (`humidity_stuck_probe.same_row`).
- **F115. A row taken from before the stay leaves its own place.** The group keeps the stay's span (D118), so a
  row before it no longer stands at its own time. A case that matched only that row loses the match; **a silent
  week ("0") that matched only that row would then pass, which is a hidden row, not a gain.** RG1 could not do
  this (F103); RG2 can. The probe has a stop word for it (`match_removed`).
- **F116. Labels exist for two kinds only.** `noise_probe.label_rows` labels `stuck_tolerant` and
  `pair_air_canopy` rows of the real upload (`noise_probe.py:385-413`, `real_data_check.py:80`). A `noise` or
  `stuck_fault` row has no ADR-047 word; the report says `unlabelled` for it. What RG2 adds to RG1 is mostly
  such rows, so **"a true row hidden" is measured two ways**: by label where one exists, and by case (a row
  that a case with an expected episode matched today).
- **F117. R04 and the 0.1 h tolerance, by reading `score.py`.** R04 expects exactly 1 episode on `humidity` or
  `measured_hd`, any type, period 09:05 to 09:35, start tolerance 0.1 h, end tolerance 1 h (version 4). Its
  window is 08:59 to 10:35 (`score.py:68-72`). The one matched episode passes when its start is within 6 minutes
  of 09:05 and its end within 1 h of 09:35 (`:157-165`; `timedelta(hours=0.1)` is 360 s exactly). With
  five-minute samples (`faults.py:55`; the brief): **an episode that starts at the step sample, one sample
  later or one sample earlier passes; two samples off (10 minutes) fails with `start_out_of_tolerance`.** This
  holds for an episode that ends at the label's end and for an episode of one sample. Arithmetic; the unit test
  of `T-RG-2` measures it on the committed case.

#### 11.22.3 Answer to the second question

**Yes: a detector that dates the step at its own sample, or one sample late, passes R04 with 0.1 h.** The
tolerance leaves exactly one sample each way (F117). Two cautions go with the yes:

- **A detector that is right about the event but dates its start by a rule window fails.** The pair kinds put
  the onset one rule window (15 minutes at tenant_1) before the first alert (§11.12.10 F58); a rule that needs
  several samples before it fires and dates the row at its first alert is late by those samples. Either form is
  three samples or more off and reads `start_out_of_tolerance`. Such a line is read against the coordinator's
  tolerance, not against Eugene's label (§11.21.7).
- **Today the question does not decide R04.** M25 reads 0 matched rows: R04 fails on `count`, before any
  tolerance is looked at. No kind owns a step on humidity (§3.1 row 4).

The tolerance was the coordinator's choice (D125) and stays. If the unit test disagrees with F117, the worker
stops and reports; nobody adjusts the tolerance or the test toward the other.

#### 11.22.4 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D132 | Form | **A new module beside `limit_group_probe.py`, which it imports and does not edit**; views of the stored episodes in one process, as D115 | Editing `limit_group_probe.py`: its report shape is what `T-RG-1c` records, and on version 4 it reads `not_comparable` by design (§11.21.4) |
| D133 | Which sources may join (the brief's a) | **The sources whose type in `types.json` has the target `stuck`, `stuck_at_physical_limit` or `noise`**: the faults of one sensor on one channel. Today: `pinned_at_limit`, `stuck_fault`, `stuck_tolerant`, `noise`. Every source of the row must be one of them. **A source with no target (`statistical`) or not in the file is never taken.** Three target names are typed, no source name and no number | The brief's negative form ("not of another family"): it would take `statistical`, the type of R04's step and of any unusual value, which says something about the climate, not about the probe. The rows left out for this reason are counted (`not_family`) so the difference is visible |
| D134 | **The window of RG2 (the brief's b)** | **The stay's own stored merge gap of rule D25a** (F111): a row joins when the silence between its end and the stay's start is not longer than the gap the kind itself bridges between two runs at the limit. Per site, per channel, read from the stored row | A typed number of hours. The cap alone: the stored gap is the cap or the site gap, whichever is larger, and is what the kind uses |
| D135 | **A second arm, scored in the same run and adopted by nobody: the day of rule D24a** (F112) | The brief names both windows. **The architect knew F113 when choosing**: the stay's own gap is expected to miss R01's noise row by 20 minutes, and a day to take it. Choosing the day for that reason would fit the rule to one row; choosing the own gap alone would spend the run on a known answer. So the rule is D134, its word is the verdict, and the day arm has its own word and its own full account of what it hides. Which window a product would use is Eugene's, with both accounts | One arm with the day: fitted (the brief forbids it). One arm with the own gap: a second Mac run would follow for the day. A sweep over more windows: only these two exist in the rules |
| D136 | What is taken, where | On exactly the stay's channel, a family row (D133) that is not an anchor and not an RG1 member, and that either **overlaps the stay** (`inside`: the noise rows RG1 left standing) or **ends before the stay's start with a silence not longer than the window** (`lead`). The silence is measured from the stay's start only, never from a taken row: no chain | Chaining from row to row: the reach before the stay would have no bound |
| D137 | How the taken rows count | **As no episode of their own.** The group is one episode with the stay's span, table, mode and `ongoing` (D118 kept) and the sorted union of the sources. A taken row that ends after the stay's end stops the reading (`member_beyond_span`, as RG1); a taken row that starts before the window opens is counted (`starts_before_window`) | The union of the spans: the start R01 is judged on would move to the noise row, and the group would reach into other windows |
| D138 | Lost and hidden | **Dropped cannot happen** (checked as `row_lost`). **`match_removed`** (F115): a case matched a row today, the row is taken, and its group does not match the case. **`hidden_in_older_group`** (the brief's measure, the span idea of §11.12.10): a taken row that starts more than a day (the D24a window, F112) after its group's start and that is either labelled true or matched today by a case that expects an episode and that the group's anchor does not match. The same count for RG1's own members is **reported and is no condition**: those rows lie inside a reading held at the limit and are Eugene's to judge (D121) | Counting RG1's members into the stop word: every row of a month-long stay starts more than a day after it, so the word would say nothing about RG2 |
| D139 | The label end | **As stored.** The stored end of R01 must equal `limit_group_probe.END_ALT` (08:50), else `not_comparable`. One label end, four views: `today`, `rg1`, `rg2_own_gap`, `rg2_day` | The two ends of RG1: Eugene has answered (§11.21) |
| D140 | The reading | Twelve words in a fixed order (§11.22.6), one per arm; among them the brief's four | |
| D141 | The R04 question | **In the same module and the same run**: a pure function, unit tests, one printed line, one report key. It needs no upload | A Mac run of its own: the brief forbids it |
| D142 | Owner, run | qa-engineer (`tests/`); one process, two uploads, **one Mac command**, free, read-only | |

#### 11.22.5 Rule RG2, exactly

- **Step 1:** `limit_group_probe.group_episodes(episodes)`: the anchors, their RG1 members and the view `rg1`.
- **Family sources:** the keys `s` of `types['sources']` for which `types['types'][types['sources'][s]]['target']`
  is one of `stuck`, `stuck_at_physical_limit`, `noise`.
- **Family row:** an episode whose `sources` are not empty and all family sources.
- **Window of an anchor, per arm:** `own_gap`: the `merge_gap_hours` of the stored stay row that is the same row
  as the anchor (same single channel, same start instant), when it is a finite number above 0; else the anchor
  has no window in this arm. `day`: `setpoint_check.WINDOW_HOURS` for every anchor.
- **Taken row of an anchor:** an episode that is not an anchor and not an RG1 member, whose `channels` are
  exactly the anchor's one key, that is a family row, and that is
  - `inside`: its span overlaps the anchor's (closed spans, as instants); or
  - `lead`: `row.end < anchor.start` and `anchor.start - row.end <= window`. Without a window no row is `lead`.
  Anchors in the order of RG1; a row that fits two anchors joins the first.
- **Group episode:** channels, start, end, table, mode, `ongoing` = the anchor's; sources = the sorted set of the
  sources of the anchor, its RG1 members and its taken rows.
- **Views:** `today` = the stored episodes; `rg1` = RG1's view; `rg2_own_gap` and `rg2_day` = the stored list in
  the same order with each anchor replaced by its group episode of that arm and the RG1 members and taken rows
  removed. The input is not changed. The `inside` rows are the same in both arms.
- **Counted with every taken row:** `beyond_end` (it ends after the anchor's end), `starts_before_window` (it
  starts before `anchor.start - window`; for an anchor without a window, before `anchor.start`).
- **Not family:** an episode on exactly an anchor's channel, `inside` or `lead` by position, that is not a family
  row; counted under each of its sources, per arm. Unchanged in every view.
- **Hidden:** a row whose start is later than its group's start by more than the day window.
- **Labels:** the rows of `noise_probe.make_probe(rule=False, labels=True)` of the real upload; a taken row or
  an RG1 member has the word of the labelled row that is the same row, else `unlabelled`.

Nothing of RG2 is a parameter, and nothing of it changes after the run.

#### 11.22.6 The probe and its pre-registered reading (Mac run M26)

`tests/research/control_set/limit_group_rg2_probe.py`, counts only, one command, two uploads into scratch sites.
The word is read **per arm**: `verdict` for `own_gap` (the rule), `verdict_day` for the day arm. The first word
that applies:

| Word | Means | What follows |
|---|---|---|
| `not_run` | an upload or its probe value is missing | architect pass on the printed lines |
| `not_comparable` | R01 is not in the set; its stored end is not 08:50; a labelled row has no label; the day window is not a positive number; in the arm `own_gap` only, a stay that R01 matches has no stored gap | architect pass; no figure is used |
| `no_anchor` | no stay of the real upload matches R01 | architect pass |
| `row_lost` | a stored row is neither unchanged nor inside exactly one group | the probe is wrong. Stop |
| `member_beyond_span` | an RG1 member reaches outside its stay, or a taken row ends after it | architect pass with the counts |
| `wider` | a group matches a case that none of its rows matched today | **no product task** |
| `match_removed` | a case loses a matched row to a group that does not match it (F115); a silent week that "passes" this way is here | **no product task**; the case lines go to Eugene |
| `lost_case` | a case that passes today or under RG1 fails in the arm | **no product task** |
| `hidden_in_older_group` | a taken row that is true by label or by case starts more than a day after its group (D138) | **no product task**; the counts go to Eugene |
| `no_gain` | no case passes in the arm that fails under RG1 | nothing built for this arm |
| `r01_fails` | a case is gained, R01 is not | architect pass with the case lines |
| `r01_passes` | R01 passes in the arm, and no earlier word applies | see below |

What the two words together allow:

| `verdict` (own gap) | `verdict_day` | Reading |
|---|---|---|
| `r01_passes` | any | An architect pass may plan the product change of §11.22.7 **after Eugene's yes**, with the stay's own gap as the window |
| `no_gain` | `r01_passes` | **The architect's expectation (F113).** One question to Eugene, with the day arm's taken rows and hidden counts: *"The noise before the month lies outside the window the limit rule itself uses and inside one day. Take one day as the window for rows before a stay?"* No plan before his word |
| `no_gain` | `no_gain` | Grouping by either existing window does not make R01 pass; the R01 lines say what still stands beside the group |
| any stop word in an arm | | That arm is not built. The other arm is read on its own word |

Reported on every word, and no condition of it: the four scores; cases gained and lost (RG1 against today, each
arm against today and against RG1); per anchor its mode, its gap in whole minutes, the gap's source word and
whether R01 matches it; per upload and arm the taken rows **by source, channel, mode, position and label**, the
`not_family` rows by source, `beyond_end`, `starts_before_window`; R01 in each view (result, reason, matched,
sources, what stands beside the group, the group alone); every case in each view, and per arm its `wider`, its
taken matches, removed matches and hidden matches; the hidden counts of RG1's members and of the taken rows,
each by label and by case; the labelled set and the absorbed rows by word; the R04 line of §11.22.3.

#### 11.22.7 If a word allows it: how a product change would look (not planned)

The forms, owners and pins of §11.19.5 hold; RG2 adds to them:

- **Form B (at the read) stays the one to weigh first.** The list shows the stay as one row; the rows inside it
  and the rows shortly before it are listed under it, the second group marked "before it". Stored rows do not
  change. Owner **backend-engineer** (`src/api/`, the episode list); the opened list under the row is
  **frontend-engineer** (`web/`), a second task.
- **The window needs no new constant with the own gap**: it is read from the stay row's evidence. With the day
  it needs a name in `src/config.py` (**ml-engineer**, a second owner) or the reuse of D24a's constant across
  kinds, which that pass must justify.
- **Upload and live.** A grouping at the read does not depend on the path. The stay is written by the upload
  and the timer (§11.19.5). Which paths write the `noise` rows was not read in this pass.
- **What the grower sees:** one row "Sensor probably faulty, reading held at its physical limit" with, under
  it, "noise on this channel shortly before". Nothing is deleted and nothing is renamed.
- **The control set** sees stored rows; it passes R01 only if it adopts the rule as its way of counting: an
  amendment of ADR-102 and a qa-engineer task.
- **No production switch or Railway variable.** Eugene's typed word for the change and for the window.

#### 11.22.8 What the probe cannot show

- **Whether the noise before the stay was the same fault.** It is counted, not judged; it has no label (F116).
- **Another site.** One file. A site whose clean weeks saturate for long has a longer gap and takes more.
- **The product**: a view of stored rows is not the list.
- **R04**: it matches nothing today in any view.
- **The sample interval of the tenant file**: the R04 line uses the harness constant (`faults.py:55`).

#### 11.22.9 Tasks, the Mac run, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-RG-2` | qa-engineer | `limit_group_rg2_probe.py` and its tests: rule RG2, two arms, four views, the hidden and removed counts, the R04 check, the counts-only report | none (tests only) |
| `T-RG-2c` | qa-engineer | Commit the M26 report as the orchestrator placed it | none (a record) |

`T-RG-2c` needs `T-RG-2`. **M26** (free, read-only, no paid call, a person on Eugene's Mac), on `origin/main`
after `T-RG-2` is merged. The brief says it is covered by Eugene's standing yes for free read-only Mac checks
(2 Jan 12:48); this pass did not verify that.

```
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.limit_group_rg2_probe --out-dir "$HOME/grovsen-control-set-m26"
```

Bring back the printed lines and `control_set_limit_group_rg2_probe.json`; the orchestrator places it at
`tasks/m26/control_set_limit_group_rg2_probe.json` of the main checkout (the next free number if M26 is taken).
An architect pass for a product task needs a word of §11.22.6 that allows it **and Eugene's yes**.

#### 11.22.10 Limits

- Nothing was run and `origin/main` was not fetched (§11.22.1). Every count and time of day is the brief's or a
  committed report's; none is a target. F113 and F117 are arithmetic.
- **RG2 was written knowing R01's rows and knowing F113**: not a blind rule. That is why the day arm is scored
  and not adopted (D135).
- The family of D133 is the architect's reading of "another anomaly family"; it types three target names.
- The hidden measure by case sees only rows a case matched; a real event outside every case is seen only when
  it has a label.
- `match_removed`, `r01_fails`, the day arm, `not_family` and `starts_before_window` are the architect's, not
  the brief's.
- Whether a stored stay row of a scratch upload holds `merge_gap_hours` as read at `pinned_at_limit.py:327` is
  not measured; without it the arm `own_gap` reads `not_comparable`.
- No score and no test count is briefed.

### 11.23 Amendment of 2027-01-02: the product change of rule RG2 with the day window: the episode list shows a stay at the limit as ONE row; two measures before the merge (tasks `T-RGP-1`, `T-RGP-2`, `T-RGP-2c`, `T-RGP-3`, `T-RGP-3c`; Mac runs M27 and M28)

Goal: the brief `analysis/detection-refactor/r01-group-product-brief-2027-01-02.md` (coordinator choice of 2 Jan
13:50 UTC). The brief's figures, **not measured by this pass** and no target of any task: M26 (PR 510) with the
day window reads R01 pass, 15 of 23, nothing lost, 0 true rows absorbed, 0 hidden; the 6 h window does nothing;
the day window takes 2 humidity rows before the stay (`noise` 1 unlabelled, `stuck_tolerant` 1 labelled false).

**Three things the reader must know first.**

1. **The change is planned at the read (the episode list), not on the upload path the brief names.** By the
   code, a change at the write cannot give the grower one row (F119 to F121). The brief asked for the upload
   path; this is the architect's deviation, with its reasons in §11.23.1 and D143.
2. **§11.22.6 fixed "one question to Eugene, no plan before his word" for exactly this result** (`no_gain` with
   the own gap, `r01_passes` with the day). The brief says the choice is the coordinator's, on Eugene's words of
   28 and 31 Dec, and is not a new answer. This pass plans because every step before the merge is reversible;
   **the gate is moved to the merge, not dropped** (D150).
3. **Nothing was run and `origin/main` was not fetched** (no shell). `.git/FETCH_HEAD` names `0427301e` for
   `main`; the main checkout is on `claude/project-thread-255m40` (`4e8311f0`) and does not hold
   `limit_group_rg2_probe.py`, which was read in `.claude/worktrees/T-RG-2`. The M26 report is not in the
   repository (`T-RG-2c` is `todo` here). If a section 11.23 exists on `origin/main`, the orchestrator renumbers
   this one.

Read for this pass: the brief; §11.12.10, §11.18, §11.19, §11.22 of this ADR; ADR-121;
`.claude/worktrees/T-RG-2/tests/research/control_set/limit_group_rg2_probe.py` (whole); in the checkout
`src/api/services/anomaly_episode_service.py:1-590`, `:729-823`; `site_detection_alerts.py` (whole);
`cold_run_upload.py:355-529`; `site_detection_runner.py:1225-1301`; `src/config.py:3015-3029`;
`tests/research/control_set/episodes.py:130-265`, `:418-562`, `run.py:187-334`, `types.json`;
`tests/research/injection/faults.py` and `detector_api.py` (whole), `metrics.py:79-92`;
`tests/api/test_site_detection_alerts.py:60-143`, `test_anomaly_episode_verdict_field.py:125-148`;
`scripts/agents/dispatch.sh` (the lines that name `base_ref` and `depends_on`). **Not read:**
`pair_span_compare.py` (its rule is taken from §11.12.10 and the record of `T-MG-3`); `anomaly_episode_grouping.py`
beyond its key; the review queue, the explainer and the alert feed; ADR-102; anything under `web/`.

#### 11.23.1 Findings

- **F118. The stay is not known where the upload groups its alerts.** `_finalize_scores_shared` builds
  `response.episodes` before anything is stored; `pinned_at_limit` is a site detector that runs on the stored
  rows afterwards (`cold_run_upload.py:365`, `:384-396`, `:479-487`; the worker path has the same order,
  `upload_consumer.py:623-724`). A rule of the form of `T-N1-2` (one function before the grouper) cannot see
  the anchor.
- **F119. The grower's list is not the stored rows.** `GET /api/anomalies/episodes` builds its rows on every
  request: the `noise` and `stuck_fault` rows from the flagged readings (`anomaly_episode_service.py:383-461`;
  a stuck row takes its span from its stored record, `:515-589`), and one row per `anomaly_episodes` row of a
  site detector, which only an alert-mode site episode has (`:734-769`; `site_detection_alerts.py:239-247`).
  The control set reads the three tables instead (`episodes.py:177-248`).
- **F120. So removing stored rows after the site detectors ran would move the control set and leave the list
  as it is.** The `noise` and `stuck_fault` rows of the list come from readings, not from `anomaly_episodes`.
  The score would say "one episode" while the grower still sees every row. That is a change of the
  instrument's input, not of the product.
- **F121. Removing stored rows also costs things nobody asked for.** Explanations and verdicts hang on
  `anomaly_episodes` rows (`anomaly_episode_service.py:300-329`); the ids of the upload's rows are offered to
  the explainer right after (`cold_run_upload.py:514-522`); the timer writes `stuck_tolerant` rows again on its
  next run; and a row before the stay that lies in another week would stop blocking that week for calibration
  (§11.10.4 F22 holds for the stay's own alert row only). None of this was measured by M26.
- **F122. The list already holds everything a grouping at the read needs, in one place.** `_collect_episodes`
  (`:204-257`) has the reading rows and the site rows of the page side by side before the record join, and
  serves the list and the chart spans alike (`:162`, `:191`). The stay is in the page only when it is an alert
  row: a shadow stay is not shown, so nothing can be grouped under it.
- **F123. `pinned_at_limit` alerts as merged** (`src/config.py:3028`), unless
  `SITE_DETECTOR_ALERTING_FORCE_OFF` names it. The control-set runs refuse to start with that variable set. Its
  production value was not read. Whether R01's stay was stored in alert mode in M26 is in the M26 report
  (`windows.anchors[].mode`), not read here.
- **F124. A page of the list issues a pinned number of statements**
  (`tests/api/test_anomaly_episode_verdict_field.py:132-147`, `test_anomaly_episode_drift_fields.py:164`). A
  grouping that reads only what the page already holds adds none.
- **F125. An injected fault of the corpus can meet a stay in three ways only.** The faults lie in the clean
  weeks (`faults.py:28-33`, `:163-175`). A row is taken only on exactly the stay's channel (§11.22.5), and the
  kind exists for relative humidity (rule D25). So (a) a humidity fault that itself holds the reading at the
  limit makes its own stay and its pieces join it (`humidity_offset` plus 10 for 72 h, clipped to 100,
  `faults.py:119-126`; `humidity_stuck` when the held value is the limit); (b) a humidity fault that ends
  within a day before a stay of the file is a lead row; (c) a fault inside a stay of the file. A fault on
  another channel has no row that can be taken. By reading; the measure of `T-RGP-3` counts it.

#### 11.23.2 Decisions

| # | Decision | Chosen | Rejected, and why |
|---|---|---|---|
| D143 | **Where the product groups** | **At the read: `_collect_episodes`, one call to one new pure function** (form B of §11.19.5 and §11.22.7). Stored rows, alert rows, explanations, verdicts, calibration and every switch stay as they are | **At the write, as briefed**: F118 (the anchor is not known at the grouper), F120 (the list would not change), F121 (side effects). **A column that marks members**: a migration, so not "one function, one commit", and the list and the control set would both still need a reader change |
| D144 | The rule in product terms | **§11.22.5 with the day arm, as one rule:** an *anchor* is a row whose only detector is `pinned_at_limit` and that has exactly one channel; a *member* is a row that is not an anchor, on exactly that channel, whose detectors are all among `pinned_at_limit`, `stuck_fault`, `stuck_tolerant`, `noise`, and that overlaps the anchor (closed spans) or ends before its start with a silence not longer than the window. The silence is measured from the anchor's start only. Anchors in the order of their start; a row joins the first it fits. RG1's members and RG2's taken rows are together exactly this set | Two steps as in the probe (RG1, then RG2): the probe kept them apart to report them apart; the product needs the union |
| D145 | The four names | **Typed in the product module** (a frozenset). The probe read them from `types.json` by target (D133); the product cannot import a test file. The harness of `T-RGP-2` compares the product's rows with the probe's on both uploads, so a drift between the two lists reads `rows_differ` | Reading the registry: `stuck_fault` and `noise` are not site detectors |
| D146 | **The window** | **`setpoint_check.WINDOW_HOURS`, imported, not copied** (`src/models/site_detection/setpoint_check.py:62`): the value M26 measured, read from the same name. No new constant, no `src/config.py` edit, no second owner. A test pins that the product reads that name | A constant of its own in `src/config.py`: ml-engineer's file, a second task, and a number that can drift from what was measured. **The cost of the chosen form, stated:** a later change of the setpoint kind's window moves this rule too. If Eugene keeps the rule, its own name is a follow-up (ml-engineer) |
| D147 | Which anchors the list uses | **The stays that are in the page.** A member is left out only when its stay is shown in the same answer; so in every page either the row or its stay is visible. No statement is added (F124) | Reading stays up to a day after the page: one more statement per page, and a row would vanish from a page that does not show why |
| D148 | What the list shows for a group | The stay's row as it is today (its span, its headline "Sensor probably faulty, reading held at its physical limit"). Members are not rows of their own. **No response field is added** (no schema, no `web/` edit) | "N rows under it" and an opened list: a schema field and a frontend task. Owed as a follow-up, not planned (§11.23.7) |
| D149 | Live | **No file of the live path is edited.** The list is the same for rows written by the upload, the timer and the live tick, so a live `noise` row on the stay's channel is grouped the same way once an alert stay exists. Live alerts, the feed, the explainer and the review queue are not touched ("no alerting change") | |
| D150 | **Eugene's word** | **Not assumed.** The coordinator's choice covers the plan and the build on a branch. **The merge is Eugene's own act** (`CLAUDE.md`, the loop), and the PR text carries the question §11.22.6 fixed: *"A noise row up to one day before the stay is now shown as part of it. Keep one day as the window?"* with the M26, M27 and M28 counts | Reading the standing support as the answer: §11.22.6 named Eugene, and the brief itself says it is not a new answer |
| D151 | **Measure 1, injected faults** (`T-RGP-3`, Mac run M27) | **Tests only, on `origin/main`, independent of the product task.** One upload of the file as it is and one per family variant of the corpus; on each, the stored episodes (`before`) against the day-arm view of the probe (`after`, `limit_group_rg2_probe.group_arm`, not re-implemented). Per injected fault one word (§11.23.4). It measures the rule as the probe applies it; D152 ties the product to the probe | Two product arms as in M16: the product changes no stored row (D143), so two uploads would read the same |
| D152 | **Measure 2, the control set on the product code** (`T-RGP-2`, Mac run M28) | **A harness on the product PR's branch** (`base_ref agent/T-RGP-1`): two uploads, the stored episodes, **the product's own function** applied to them, the score of that view, and a row-for-row comparison with the probe's day arm. The standard control-set reader is not changed | **Changing `episodes.read_episodes_counted` so the standard score groups**: every committed probe reads that function; it is an amendment of ADR-102 and is owed as a question (§11.23.7). Re-running the M26 probe on the PR head: the stored rows do not change, so it would read what M26 read and say nothing about the product |
| D153 | Shadow stays in measure 2 | **The harness gives the product function only the stays stored in alert mode**, as the list does (F122). If the probe groups under a stay that is stored in shadow, the word is `shadow_anchor` and the PR stays open | Any mode, as the probe: the score would then promise a list the grower does not get |
| D154 | Revert | No constant, no flag, no migration. `T-RGP-2` and `T-RGP-2c` are merged into the product PR's branch; the PR is squash-merged: one commit | |
| D155 | Owners | `T-RGP-1` backend-engineer (`src/api/` and its own two test files). `T-RGP-2`, `T-RGP-2c`, `T-RGP-3`, `T-RGP-3c` qa-engineer (`tests/`). No ml-engineer edit: nothing under `src/models/` or `src/config.py` changes | |

#### 11.23.3 What changes for the grower, and what does not

- In the episode list and on the chart's episode spans, when a `pinned_at_limit` alert row is in the answer:
  the `stuck_fault`, `stuck_tolerant` and `noise` rows of the same channel that lie inside the stay, or end
  within one day before its start, are no longer rows of their own.
- Unchanged: every stored row; alerts, the feed, explanations, verdicts, the review queue; calibration; the
  upload response; every row of another detector or another channel; every page that does not hold a stay.
- **Where the stay is in shadow (or forced off in production) nothing changes at all.**
- **What it can hide:** a real noise or stuck event of the same sensor within a day before the stay is shown as
  part of "sensor probably faulty". M26 found no true row among them on one file (the brief); the `noise` row
  has no label (§11.22.2 F116).
- Known edges, accepted: the reading rows are cut at the page's cap before the grouping (`:439-441`), so a
  page at the cap can show fewer rows than the cap; a stay beyond the site source's cap is not an anchor (its
  rows are then shown, the safe side); the list's `noise` rows are grouped from readings with a direction
  split, so a list row need not be exactly a stored row.

#### 11.23.4 The two measures and their readings, fixed before any run

**M27, injected faults** (`T-RGP-3`; on `origin/main` after its merge; free, read-only). Per injected fault,
with its rows = the stored episodes that list its channel, overlap its hit window (`metrics.hit_window`) and
are not a row of the upload without faults (same channels, start, end, table):

| Word | Means |
|---|---|
| `not_found_before` | it has no such row; outside the reading |
| `kept` | at least one of its rows is in the view as itself, or is a stay |
| `absorbed_recent` | every row is taken, a stay that took one overlaps the hit window, and not every row is hidden |
| `hidden_in_older_group` | every row is taken, a stay that took one overlaps the hit window, and every row starts more than a day after its stay's start (the probe's `is_hidden`) |
| `lost` | every row is taken and no stay that took one overlaps the hit window |

The verdict, the first that applies: `not_run`, `not_comparable`, `row_lost`, `fault_lost` (any `lost`),
`fault_hidden` (any `hidden_in_older_group`), `none_lost_or_hidden`. Counts per family, variant, channel and
split, before (`found_before`) and after (`found_before` minus `lost`). By default the variants whose channel
holds a stay in the upload without faults are run (F125); the others are listed as not run, with the reason.

**M28, the control set on the product code** (`T-RGP-2`; on the head of the product PR). The first word that
applies: `not_run`; `not_comparable`; `shadow_anchor` (D153); `rows_differ` (on either upload the product
leaves out another set of rows than the probe's day arm); `case_differs` (a case reads differently in the
product view than in the probe's day view; the product's stay keeps its own source, the probe's group carries
all, so a case that counts named types can differ); `lost_case` (a case that passes today fails in the product
view); `r01_fails`; `confirmed`.

**The merge gate (the coordinator's, applied by the orchestrator):** M27 reads `none_lost_or_hidden` on a run
that was not narrowed with `--only`; M28 reads `confirmed`; the orchestrator compares M28's `scores.product`
with the figure the coordinator named and says so. **Any other word: the PR stays open and is reported with
the printed lines; nobody adjusts the rule, a harness or a case.** Then the PR goes to Eugene (D150).

Expected by the architect (reasoning, not measured): M27 `none_lost_or_hidden`, with `absorbed_recent` above 0
for the variants that pin humidity at 100 (F125 a); M28 `confirmed` if R01's stay is stored in alert mode,
else `shadow_anchor`.

#### 11.23.5 Tasks, order, and whose word each step needs

| Task | Owner | What | Behaviour |
|---|---|---|---|
| `T-RGP-1` | backend-engineer | `limit_stay_grouping.py` (the rule of D144), one call in `_collect_episodes`, two test files | **yes**: the list and the spans (§11.23.3) |
| `T-RGP-3` | qa-engineer | `limit_group_faults.py` and its tests: measure 1 | none (tests only) |
| `T-RGP-3c` | qa-engineer | Commit the M27 report | none (a record) |
| `T-RGP-2` | qa-engineer | `limit_group_product.py` and its tests: measure 2, on the product branch | none (tests only) |
| `T-RGP-2c` | qa-engineer | Commit the M28 report into the product branch | none (a record) |

**Independent, run in parallel: `T-RGP-1` and `T-RGP-3`** (two owners, no shared file). The order:

1. Dispatch `T-RGP-1` and `T-RGP-3` together.
2. `T-RGP-3`: verifier PASS, CI green, merged (a measure; it merges whatever it later reads). Mac run M27 on
   `origin/main`. Then `T-RGP-3c`.
3. `T-RGP-1`: verifier PASS, PR opened, **not merged**. Dispatch `T-RGP-2` on `agent/T-RGP-1`. After its
   verifier PASS the orchestrator merges `agent/T-RGP-2` into `agent/T-RGP-1` (never before the PASS). CI full
   suite on the PR. Mac run M28 on that head. Then `T-RGP-2c` into the same branch.
4. The gate of §11.23.4. Then Eugene (D150); squash merge.

Both Mac runs are free and read-only; the brief's standing yes for such runs (2 Jan 12:48) was not verified by
this pass. The commands are in the notes of `T-RGP-3` and `T-RGP-2`.

#### 11.23.6 Pins (the brief asks for them up front)

By Grep over `tests/` and reading, 2027-01-02, nothing run:

- **The harness that counts grouper calls** (`tests/api/_episode_view_fixtures.py`, ADR-121) and the stored
  outputs `tests/fixtures/*.json`: they pin the upload path, which this plan does not touch (D143). The three
  users of the harness call the list on a fixture; whether that fixture holds an alert stay was not measured.
- **Statement counts of a page**: `test_anomaly_episode_verdict_field.py:147`,
  `test_anomaly_episode_drift_fields.py:164`. No statement is added (D147); a criterion of `T-RGP-1` runs them.
- **Lists with site rows**: `tests/api/test_site_detection_alerts.py` (its `_list`, `:133-143`) builds
  `stuck_fault` and `stuck_tolerant` rows; no test there stores a `pinned_at_limit` alert row beside them (the
  kind appears only through `_site_detector_episode_dict`, `:269-285`). `test_site_detection_pinned_kind.py`
  reads stored rows, not the list.
- **Registry and switch pins**: none moves; no kind, source, switch or constant is added.

So `files_scope` of `T-RGP-1` holds its two source files and its two new test files. **This is a reading, and
earlier readings of this kind missed a pin (ADR-115, ADR-116, ADR-121).** The worker's step 1 runs the listed files before any edit and after;
a failing test outside the scope stops the work and comes back for a scope pass (the stop rule of D113).

#### 11.23.7 Limits, and what is owed

- Nothing was run. Every figure of M26 is the brief's.
- **The deviation of D143 is the architect's.** If the coordinator wants the stored rows changed all the same,
  that is another plan, and F120 and F121 are its cost.
- Measure 1 reads the rule as the probe applies it to stored rows, in any mode. Measure 2 ties the product's
  function to the probe on two uploads, not on the injected ones. The list itself is covered by the tests of
  `T-RGP-1`, not by a Mac run.
- The control set's standard score does not move with this change (D152). **Owed as a question to the
  coordinator and Eugene:** should the control set count as the list groups? That is an amendment of ADR-102.
- Owed: the count and the opened list under the stay (D148); the window's own name (D146); the answer to
  D150.
- One site, one file. A site that saturates healthily for long has no such stay in alert mode.
- The run time of M27 (one upload per variant) is not known.
- No score and no test count is briefed as a target.
