# ADR-064: Sensor relation discovery — a relation catalogue, an LLM hypothesis graph per greenhouse, validation on the site's own data, and "broken relation" as the anomaly

- Status: Proposed (architect, 2026-12-14). **Plan only.** Eugene reviews this plan before any task is dispatched.
- Deciders: Eugene (the approach in three steps, the open questions of §13, every merge, gate `RG-G1`); architect
  (design, the fixed rules of §5–§7, tasks)
- Related: ADR-029 (relation spike; §2.4 response test, §9A.5 forward check, §10 outcome), ADR-033 (relation
  detector: humidity only, shadow), ADR-041 (F2 sensor mapping, `LLM_F2_ENABLED`), ADR-062 §4 (`PR-23`:
  `vendor_field` is kept), ADR-061 §11 (the 136 false humidity episodes are open work), ADR-016 (§2 inventory,
  decision 3, §4.4 budget), ADR-018 (LLM layer, egress guard), ADR-047 D5 (what a committed result may hold),
  `docs/BACKLOG.md` BACKLOG-36
- Tasks: `RG-1` … `RG-9` and gate `RG-G1` in `.agents/tasks.json`. All new. No existing task is changed.
- **Nothing in this plan changes an alert, a detector that runs today, a switch or a stored row.** Stage 1 (this
  plan) adds library code that nothing in the product calls, and an offline measurement. Stage 2 (a shadow
  detector in the product) is outlined in §9 and is not planned as tasks until gate `RG-G1`.

## 0. What was read, what was not run

Read on 2026-12-14 in the main checkout (branch `claude/project-thread-jrcwy2`, `.git/HEAD`): `CLAUDE.md`;
`.agents/rules/common.md`, `lessons.md`, `progress.md`, `README.md`; ADR-029, ADR-033, ADR-041, ADR-061, ADR-062,
ADR-063, ADR-NUMBERING; ADR-047 D5; `docs/BACKLOG.md` BACKLOG-36; `src/vendors/channel_roles.py`;
`src/vendors/channel_vocabulary.py:1-106`; `src/api/services/llm/settings.py`, `types.py`, `guard.py`, `gateway.py`,
`f2.py`, `f2_evidence.py`; `src/models/site_detection/registry.py`, `contracts.py:37-151`; `src/config.py:3096-3124`
and the names of the site-detector constants (`:2996-3205`, by Grep); `tests/research/injection/corpus.py`,
`weeks.py`, `detector_api.py`, `faults.py:1-110`, `metrics.py:31-80`; `tests/research/relation/channels.py`,
`tables/tenant_1_s_roles.json`; `tests/research/f2_mapping/harness.py`, `run_eval.py`;
`tests/research/product/run_real_data_recheck.py`; the structure and the humidity lines of
`tests/research/results/real_data_recheck_deficit_min_duration.json` and
`stuck_noise_check_deficit_min_duration.md`; `scripts/agents/tasktool.py:1-200`; the task records `PR-19`,
`PR-20`, `SN-9`, `SN-11`.

Not run: any command, test or git command (the architect has no shell). Not read: the tenant file (it exists
only on Eugene's Mac); `origin/main` itself; the inside of `stuck_tolerant.py`, `site_context.py`,
`site_detection_runner.py` and `real_data_check.py` beyond function names. Every task starts with a STEP 0 that
checks its edit points by content. ADR number: `docs/architecture/` of this checkout ends at ADR-063; the
orchestrator checks `origin/main` before the commit and renumbers if 064 is taken.

## 1. Where we are

1. **The learned relation layer exists for one fault only.** ADR-029's spike passed its stop rule on
   `humidity_offset` alone (43/96 against the rules' 9/96). It scored 4/144 on a stuck humidity probe with jitter
   and 0 on both light/temperature decoupling families (ADR-029 §10.3). Its product form (`PR-19`, ADR-033) is
   not built. It is one black-box model per humidity channel: it cannot say *which* relation broke.
2. **"Does the channel still respond when its drivers move?" was not answerable in that design.** The response
   test read `undefined` in 18041 of 19046 alert windows (ADR-029 §10.5). That test regressed the target on the
   model's own prediction. This ADR asks the same question per named pair of channels (§6), and it must report
   its own "not testable" share first, because the same failure can repeat.
3. **BACKLOG-36: 136 false humidity episodes remain.** In the committed recheck of 2026-12-14
   (`tests/research/results/real_data_recheck_deficit_min_duration.json`, code `e250d16`), `stuck_tolerant` has on
   `humidity` 8 true, 136 false and 11 unclear episodes in each arm. Neither the limit rule nor a minimum
   duration reaches them: they rest inside the range, and the 8 true ones are as short as the false ones
   (ADR-061 §2, §11.3). The verdicts are REAL-1's rules, not ground truth.
4. **The inputs for an LLM exist.** The inventory gives each channel a role, quantity, unit, location, status and
   summary metrics (ADR-026, ADR-041 §4); since `PR-23` the original vendor header is kept as `vendor_field`
   (ADR-062 §4); the gateway, the egress guard and a second pack type exist (ADR-041 §5.2).
5. **The vocabulary has no irrigation quantity.** `QUANTITIES` (`src/vendors/channel_vocabulary.py:19-46`) holds
   `ec` and `ph` under role `fertigation` and nothing for an irrigation event, a substrate water content or a
   drain. The tenant file has no such channel either.

## 2. Decision summary

| # | Decision |
|---|---|
| D1 | **A relation catalogue as data** (`src/models/site_detection/relation_catalogue.py`, ml-engineer): typical greenhouse relations keyed by role and quantity, never by a channel name. §3 |
| D2 | **A hypothesis graph per greenhouse from three generators**: the catalogue expanded over the site's inventory (no LLM), an LLM that reads the inventory and the catalogue, and a control of all remaining pairs. §4 |
| D3 | **The LLM only proposes.** One call, off by default behind `LLM_RELATIONS_ENABLED` (and `LLM_ENABLED`), through the existing gateway and guard, with a deterministic validator. No product code calls it in stage 1. §4.3 |
| D4 | **A hypothesis becomes a link only when the site's clean data confirms it**, by a lagged correlation of de-seasonalised series against a day-shift null, with a fixed rule written here before any run. §5 |
| D5 | **An anomaly is a broken confirmed link**: while the driver moved, the response did not follow as learned. A window in which the driver did not move is "not testable", never an anomaly. §6 |
| D6 | **One measurement on the real file, on Eugene's Mac**, with four fixed lines. No target number. §7 |
| D7 | **Shadow only.** Stage 1 is offline. Nothing is registered as a detector, no switch is flipped. §8 |
| D8 | **Stage 2 is not planned until gate `RG-G1`.** §9 |

Why not go straight to a product detector: three earlier attempts on this site were decided by a measurement that
contradicted the expectation (RR-4, the response test, the duration rule of ADR-061). The storage, the queue and
the page a product version needs cost about as much as F2 did (twelve tasks). They are worth building only for
the links the data confirms.

## 3. D1: the relation catalogue

One Python module, data plus two pure functions, no database, API or `src.vendors` import (a test compares it
with the vocabulary instead; `channel_roles.py:39` already imports `src.models`, so the other direction would
make a cycle).

An entry: `id`, `group`, `driver` and `response` (each a role set and a quantity set), `sign` (`positive`,
`negative`, `either`), `lag_min_minutes`, `lag_max_minutes`, `condition` (`always`, `day`, `night`), `kind`
(`physical`, `control`, `identity`), `bindable`, one sentence of explanation.

Version 1 (the worker types exactly these; a test pins the ids):

| id | group | driver → response | sign | lag (min) | when | kind |
|---|---|---|---|---|---|---|
| `radiation_heats_air` | temperature | weather `global_radiation`/`par` → indoor `air_temperature` | + | 0–120 | day | physical |
| `radiation_heats_canopy` | temperature | weather `global_radiation`/`par` → indoor `canopy_temperature` | + | 0–60 | day | physical |
| `outdoor_drives_indoor_temperature` | temperature | weather `air_temperature` → indoor `air_temperature` | + | 0–180 | always | physical |
| `canopy_follows_air` | temperature | indoor `air_temperature` → indoor `canopy_temperature` | + | 0–30 | always | physical |
| `pipe_heats_air` | temperature | heating `pipe_temperature` → indoor `air_temperature` | + | 15–180 | night | physical |
| `heating_setpoint_drives_pipe` | temperature | setpoint `heating_temperature_setpoint` → heating `pipe_temperature` | + | 0–120 | always | control |
| `heating_setpoint_lifts_air` | temperature | setpoint `heating_temperature_setpoint` → indoor `air_temperature` | + | 0–180 | night | control |
| `air_temperature_lowers_rh` | humidity | indoor `air_temperature` → indoor `relative_humidity` | − | 0–30 | always | physical |
| `air_temperature_raises_deficit` | humidity | indoor `air_temperature` → indoor or derived `humidity_deficit`/`vapour_pressure_deficit` | + | 0–30 | always | physical |
| `rh_defines_deficit` | humidity | indoor `relative_humidity` → indoor or derived `humidity_deficit`/`vapour_pressure_deficit` | − | 0–15 | always | identity |
| `pipe_dries_air` | humidity | heating `pipe_temperature` → indoor `relative_humidity` | − | 15–180 | night | physical |
| `outdoor_rh_drives_indoor_rh` | humidity | weather `relative_humidity` → indoor `relative_humidity` | + | 0–180 | always | physical |
| `vent_lowers_rh` | ventilation | actuator `vent_position` → indoor `relative_humidity` | − | 0–60 | always | physical |
| `vent_cools_air` | ventilation | actuator `vent_position` → indoor `air_temperature` | − | 0–60 | day | physical |
| `air_temperature_opens_vent` | ventilation | indoor `air_temperature` → actuator `vent_position` | + | 0–30 | always | control |
| `ventilation_setpoint_closes_vent` | ventilation | setpoint `ventilation_temperature_setpoint` → actuator `vent_position` | − | 0–60 | always | control |
| `rain_closes_vent` | ventilation | weather `rain` → actuator `vent_position` | − | 0–30 | always | control |
| `wind_cools_air` | ventilation | weather `wind_speed` → indoor `air_temperature` | − | 0–60 | always | physical |
| `vent_lowers_co2` | ventilation | actuator `vent_position` → indoor `co2` | − | 0–60 | day | physical |
| `screen_keeps_heat_at_night` | light | actuator `screen_position` → indoor `air_temperature` | + | 0–120 | night | physical |
| `screen_shades_canopy` | light | actuator `screen_position` → indoor `canopy_temperature` | − | 0–60 | day | physical |
| `radiation_moves_screen` | light | weather `global_radiation`/`par` → actuator `screen_position` | either | 0–60 | day | control |
| `outdoor_light_drives_indoor_light` | light | weather `global_radiation`/`par` → indoor `par`/`global_radiation` | + | 0–15 | day | physical |
| `screen_dims_indoor_light` | light | actuator `screen_position` → indoor `par`/`global_radiation` | − | 0–15 | day | physical |
| `radiation_lowers_co2` | light | weather `global_radiation`/`par` → indoor `co2` | − | 0–120 | day | physical |
| `co2_setpoint_lifts_co2` | light | setpoint `co2_setpoint` → indoor `co2` | + | 0–60 | day | control |

Reserved entries, `bindable: False`, group `irrigation`: `irrigation_wets_substrate`,
`irrigation_produces_drain`, `radiation_drives_irrigation`, `irrigation_dilutes_substrate_ec`. Each names at
least one quantity that the vocabulary does not have. They are in the catalogue so that the gap is visible and
the LLM prompt can name them; they never produce a hypothesis (§13 question 3).

Rules:

- **Direct links only.** "Radiation lowers humidity" acts through temperature and is not an entry. The control
  of §4.1 measures how many indirect pairs the data would confirm anyway.
- **Two entries may contradict each other on purpose.** `vent_cools_air` and `air_temperature_opens_vent` name the
  same pair with opposite signs: physics says vents cool, the climate computer opens vents because it is warm.
  Which one the site's data shows is exactly what §5 decides. This is the reason hypotheses are validated and not
  trusted.
- **`identity` links are never used as evidence of a fault** (§6): a deficit that the climate computer calculates
  from the same humidity probe follows it also when the probe is stuck (ADR-029 §2.1, ADR-033 §1). Their
  validation result is still reported, because it measures whether the deficit is a calculated channel, which
  ADR-033 assumed.
- **Location.** A pair is expanded unless both channels carry a `compartment:<id>` location and the ids differ.
  NULL matches everything; a `circuit:<n>` is not tied to a compartment by any stored fact, so it matches every
  compartment (the LLM may narrow this from the vendor header, §4.2).
- `expand_catalogue(channels)` returns one hypothesis per bindable entry and matching ordered pair of usable
  channels (status in `SITE_DETECTOR_USABLE_STATUSES`, role not `unclassified`), sorted, deterministic.

| Option | For | Against | Choice |
|---|---|---|---|
| A data module in `src/models/site_detection/`, keyed by role and quantity (chosen) | Vendor-agnostic by construction; one source for the expansion, the LLM prompt and its validator; a product detector can use it later without a copy | Code in `src/` before the measurement (it has no caller) | **yes** |
| A Markdown document | Easy to read | The prompt and the validator would need a second, typed copy | no |
| In `tests/research/` only | Nothing in `src/` | `src/api/services/llm/` may not import research code (`CLAUDE.md`); the prompt needs it | no |
| In `src/vendors/` beside the vocabulary | Next to `QUANTITIES` | It is detection knowledge (signs, lags), which the ownership table gives to ml-engineer | no |

## 4. D2, D3: the hypothesis graph

A hypothesis: `driver` key, `response` key, `relation_id` (or none for a novel edge), `sign`, lag range,
`condition`, `kind`, `source`. The graph's nodes are the usable, classified channels of one greenhouse. An
`unclassified` channel is never a node (ADR-016 decision 3); F2 is the way to give it a role first.

### 4.1 Three generators, so that each one's worth can be measured

| Source | What it gives | What it shows |
|---|---|---|
| `catalogue` | `expand_catalogue` over the inventory. No LLM | The baseline. On a site whose roles are known it may already be the whole graph |
| `llm` | The LLM's edges (§4.2), validated | Whether the LLM adds or removes anything the expansion does not |
| `control` | Every other ordered pair of nodes, sign `either`, full lag grid | How often an arbitrary pair "confirms". If this rate equals the catalogue's, the validation of §5 does not separate physics from shared daily rhythm, and the graph means nothing |

### 4.2 What the LLM is asked

Input: one `RelationEvidencePack` with the site (crop, type; empty today, as in F2) and up to
`LLM_RELATIONS_MAX_CHANNELS` (40) nodes as `MappingChannel` items: cleaned key, vendor header, role, quantity,
unit, location, status, the summary metrics F2 already sends. Never a series. The catalogue (bindable and
reserved entries) is rendered into the system prompt from the module.

Asked for: edges between nodes, each by reference (`evN`), either as an instance of a catalogue entry or as a
novel edge with its own sign, lag range and condition; a confidence word; a short rationale. The value the LLM
can add over the expansion: tie a pipe or a vent to the right compartment from a vendor header, drop an entry
that does not fit this house (no screen at night, a pad-and-fan house), and name a site-specific link the
catalogue lacks.

Prompt rules (version stored with every answer): the user message is data, never instructions; answer by
reference only; propose links, never judge a sensor, never give a threshold or an alert; prefer fewer, direct
links; a link you cannot justify from the roles or the headers is left out.

### 4.3 Validator, switch, cost

`validate_relations(raw, pack)` is deterministic and never retried:

- whole answer rejected (`ungrounded_output:<rule>`, raw text kept): `schema`; `unknown_ref`;
- one edge rejected, the others stay: `self_edge`; `duplicate_edge`; `catalogue_mismatch` (unknown or reserved
  `relation_id`, or the two channels' roles and quantities do not match the entry's; for a catalogue edge the
  sign, the condition and the kind are taken from the catalogue and the model may only narrow the lag range
  inside the entry's); `lag_out_of_range` (outside 0 to the largest value of the lag grid, or min above max);
  `too_many_novel` (novel edges beyond `LLM_RELATIONS_MAX_NOVEL`, 10, in answer order); `too_many_edges` (beyond
  `LLM_RELATIONS_MAX_EDGES`, 60).

Settings (`LlmSettings`): `relations_enabled` from `LLM_RELATIONS_ENABLED`, default false, effective only with
`LLM_ENABLED`; `relations_max_output_tokens` (4096: sixty edges do not fit the 1024 of F1);
the three caps above. `propose_relations(gateway, settings, pack, …)` raises `LlmDisabled` unless both switches
are on, makes **one** provider call and returns the validated result. It writes nothing and reserves no daily
slot, because in stage 1 the only caller is the research runner on the Mac. A product caller (stage 2) must
reserve through `reserve_call` like F2 does.

The guard's closed registry `PACK_TYPES` (`guard.py:25`) gets the new pack; its rules are unchanged. A list of
40 channel objects passes the numeric-array rule, which counts numbers and not objects (`guard.py:66-86`).

| Option | For | Against | Choice |
|---|---|---|---|
| A new pack and task beside F2, reusing `MappingChannel` (chosen) | The guard, the gateway and the fields Eugene already accepted for F2 | One more reviewed entry in `PACK_TYPES` | **yes** |
| Extend the F2 answer with relations | One call | F2 answers per unclassified channel and is confirmed by an operator; relations are between classified channels and are confirmed by data. Two different contracts | no |
| Let the LLM read the series or the correlations | It could reason about the data | Series may not leave (ADR-018 §4.3); and a model that sees the result proposes what is already found: the hypothesis must come before the test | no |
| Build queue, tables and page now | Product-ready | §2: not before the measurement | no |

## 5. D4: validation by lagged correlation (fixed here, before any run)

All constants below go into one block of `src/config.py` (`RELATION_GRAPH_*`, ml-engineer) with a comment that
they are the pre-registered values of this section, not tuned values.

1. **De-seasonalise.** For each channel, anomaly = value − the median of the same time-of-day bin over the
   trailing 7 days, the current day excluded (at least 3 days must hold a finite value, else no anomaly). The
   definition is causal, so detection later uses the same one.
2. **Condition.** `day` and `night` come from the site's light channel (the quantities of
   `SITE_CONTEXT_LIGHT_QUANTITIES`): day = above its dark level, the `SITE_CONTEXT_DARK_QUANTILE` quantile over the
   calibration weeks. A site without a light channel tests such an edge as `always` and marks it
   `condition_unavailable`.
3. **Statistic.** Per clean calibration week and lag ℓ: Spearman correlation of the driver's anomaly at t − ℓ
   with the response's anomaly at t, over samples that meet the condition. A week with less than 24 hours of
   such samples (288 at a 5-minute cadence), or a constant side, does not count. r(ℓ) = the median over the
   counting weeks. Lag grid: 0, 5, 10, 15, 30, 45, 60, 90, 120, 180 minutes, each rounded to the frame's sample
   interval; ℓ* = the grid value inside the hypothesis's lag range with the largest |r(ℓ)|.
4. **Null.** The same statistic at ℓ* with the driver shifted by ±1 … ±7 whole days (14 values). A day shift
   keeps every daily and weekly rhythm and removes the coupling of the same hours.
5. **Confirmed** when all hold: at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` counting weeks; the sign of r(ℓ*)
   matches the hypothesis (any sign for `either`); |r(ℓ*)| is above every one of the 14 null values; |r(ℓ*)| ≥
   0.3; the weekly correlation has the sign of r(ℓ*) in at least 80 % of the counting weeks.
   Otherwise `rejected` with the first failing reason (`wrong_sign`, `below_null`, `weak`, `unstable`), or
   `untestable` (`too_few_weeks`, for example a vent that never opens in the calibration weeks).
6. **Stability** is reported, not used to choose: the same five checks on the test weeks, with ℓ* kept.

The clean weeks and the split are ADR-029 §2.5's (`tests/research/injection/weeks.py`): calibration weeks decide,
test weeks are read once.

| Option | For | Against | Choice |
|---|---|---|---|
| Correlation of trailing-profile anomalies against a day-shift null (chosen) | Removes the shared daily cycle, which otherwise "confirms" every pair; the null needs no distribution assumption; cheap | 0.3 and 80 % are typed levels (§12); a link that only exists in one season is rejected | **yes** |
| Raw lagged correlation, as the goal words it | Simplest | Light correlates with every channel that has a day; ADR-041 §4 met the same problem and chose profiles for it | no |
| Granger causality or transfer entropy | Directional | Many more choices to tune on 13 weeks; hard to explain to an operator | no |
| The fitted multi-input model of ADR-029 and its feature importances | Exists | Not a graph of named links; importances of correlated inputs are unstable | no |

## 6. D5: when a link is broken (fixed here, before any run)

For a confirmed link that is not `identity`:

1. **Model.** Slope `b` of the response anomaly on the driver anomaly at ℓ* (median of the weekly slopes over the
   calibration weeks, condition applied); `s` = robust spread (MAD × 1.4826) of the residual.
2. **Window.** 120 minutes, ending at the sample. Reason, fixed before the run: the 8 true humidity episodes
   last 2.0 to 3.9 h (ADR-061 §1). At least half of the expected samples must be valid.
3. **Testable** only when the driver moved enough that the response should have moved visibly:
   |b| × (90th − 10th percentile of the driver anomaly in the window) ≥ 2 × `s`. Otherwise the window is
   `not_testable` (`driver_still` or `coverage`). **A window that is not testable is never an anomaly.**
4. **Gain ratio** g = (slope of the response on the driver inside the window) / b. 1 means "as learned", 0 means
   "no response". z = (g − median) / spread, both from leave-one-week-out testable windows of the calibration
   weeks. The link is **broken** in a window when |z| ≥ k.
5. **Powered.** A link whose clean band at k contains g = 0 cannot show a response that stopped. It is marked
   `unpowered` and takes no part in any channel status.
6. **One k for the whole graph**, from clean data only: the smallest value of the grid 2.0 … 12.0 (step 0.5) at
   which the episodes of §6.7 meet the budget (`SITE_DETECTOR_BUDGET_MEDIAN`, `SITE_DETECTOR_BUDGET_P90`,
   `src/config.py:3011-3012`) on both checks ADR-029 §9A.5 introduced: all calibration weeks out of fold, and
   forward (fit on the earlier half, score the later half). No k: the graph is `unusable` and says so.
7. **Channel status in a window**: over the channel's confirmed, powered, testable links (as driver or as
   response), `broken` when at least half of them, and at least one, are broken; `holds` when at least one is
   testable and fewer than half are broken; else `not_testable`. An alert sample is a `broken` window; episodes
   are formed with the existing 60-minute gap.
8. **Episode status** (for an episode of another detector on channel c): over the 120-minute windows that lie
   inside the episode (for a shorter episode: the one window that ends at its end), `broken` if any window of
   c is `broken`; else `holds` if any is `holds`; else `not_testable`.

A second statistic, the shift of the window's median residual, is computed and reported as `shifted` for
information (an offset moves it, a stuck probe does not). It takes no part in any status or line, so that the
read has one degree of freedom.

What this can and cannot see, stated before the run: a response that stops following a moving driver (stuck,
with or without jitter), on any node including a weather or actuator channel, which ADR-029's layer could not
target. It cannot see a fault while the drivers rest. It attributes a broken link to both ends when a channel has
only one powered link.

## 7. D6: the measurement on Eugene's Mac

Run by a person, because the tenant file exists only there (`RG-8`; the LLM part is `RG-9`). The inventory comes
from the production upload path on a scratch database (the F2 harness's `abuild_inventory`), never from a
hand-made table (lesson: reproduce the production path).

Reported, as measured:

| | Content |
|---|---|
| M1 | The graph: per source (`catalogue`, `control`, later `llm`) the hypotheses, and per hypothesis the status, reason, ℓ*, r(ℓ*), weekly sign share, the margin over the null, `powered`. Counts per catalogue entry and group |
| M2 | Stability: confirmed links that pass the same checks on the test weeks |
| M3 | Testability and budget: per link and per channel the share of `not_testable` windows on clean weeks (**first table of the report**, §1 item 2); k; episodes per clean test week |
| M4 | Injected faults (the RR-1 harness, `humidity_stuck`, `humidity_offset`, `decouple_temp_up`, `decouple_light_down`): recall next to clean coincidence with Wilson intervals, next to the rules' figures (`baseline_rules.json`) and RR-8's (`relation_spike_v2.json`) |
| M5 | The humidity episodes of BACKLOG-36: for every `stuck_tolerant` episode on a `relative_humidity` channel in arm `full` of the committed recheck named above, the episode status of §6.8, as a table verdict (true, false, unclear) × status (broken, holds, not testable with its reason) |

Four lines, each `met` or `not met`, computed by the tool from the committed figures (a `check_report` command
recomputes them from a committed file without the tenant file). They compare measurements with each other or
with the existing budget; none is a target number:

1. `prior_informative`: the lower Wilson 95 % bound of the confirmed share among `catalogue` hypotheses is above
   the upper bound of the confirmed share among `control` pairs.
2. `humidity_link_stable`: at least one confirmed, powered, non-identity link touches a `relative_humidity`
   channel and passes M2.
3. `separates_humidity_episodes`: in M5, the lower Wilson bound of the share `broken` among the true episodes is
   above the upper bound of the share `broken` among the false ones.
4. `budget`: M3's episodes per clean test week have median ≤ 1 and p90 ≤ 3 (ADR-016 §4.4).

Arithmetic for reading line 3, not a target: with 8 true episodes, 8 of 8 `broken` gives a lower bound of about
0.68 and 6 of 8 one of about 0.41. So the line can only be met when clearly fewer than two thirds of the false
episodes read `broken`, and every true episode that reads `not_testable` or `holds` lowers that ceiling fast.

The committed files hold counts, shares, correlations, lags, channel keys, roles, catalogue ids, settings and
episode times (ADR-047 D5). No level of a channel, no slope in channel units (it is stored as the ratio g only),
no row of the file, no vendor header, no LLM rationale text.

**The LLM run (`RG-9`)** needs Eugene's yes to §13 question 1 and an API key on the Mac. Four calls: the real
keys and headers three times (the three answers are compared edge by edge, because a graph that changes from call
to call is not a graph), and once with opaque keys and no headers (what the model can do from roles and
statistics alone). The first answer with real keys is "the" LLM graph; the other two are read for agreement
only. It then repeats M1 and M2 for the source `llm` and reports: edges only the LLM proposed and
their confirmed share; catalogue hypotheses the LLM left out and their confirmed share; the agreement of the
three answers; rejections by rule; tokens; the model the provider reports.

## 8. D7: shadow only

- No task registers a detector, edits `registry.py`, adds a key to `SITE_DETECTOR_ALERTING_ENABLED`, touches the
  kill switch, the runner, the upload path, the live path, a migration or `web/`. Each task's acceptance checks
  this on its diff.
- The new modules under `src/models/site_detection/` and `src/api/services/llm/` have no caller in `src/`.
- `LLM_RELATIONS_ENABLED` defaults to false. With it off, `propose_relations` raises before any provider object
  is built. The research runner refuses to call a provider unless `RELATION_EVAL_LIVE=1` is set in its shell.
- Production keeps `SITE_DETECTOR_ALERTING_FORCE_OFF` (BACKLOG-36). Nothing here asks to change it.

## 9. Stage 2, if gate `RG-G1` says go (outline only, no tasks)

Written so that stage 1 measures the right thing; the architect plans it after the gate.

- **Label first.** The smallest product step is a label on `stuck_tolerant` episodes (`relation: broken | holds |
  not_testable`), stored in the episode's evidence in shadow. It needs line 2 and line 3. Whether an unsupported
  episode is later hidden is a separate decision with its own gate.
- **A detector kind `relation_graph`** in shadow needs line 4 as well and a family in M4 where it beats the
  rules. It would implement `SiteDetector` (`contracts.py:121-150`), with `calibrate` running §5 and §6 on the
  site's clean weeks, and `'relation_graph': False` in the alerting table.
- **Hypotheses in the product**: a table for the per-site hypothesis graph and its source, the LLM run on demand
  through its own queue as F2 does (ADR-041 §5.1), a daily-cap slot per run, a graph view on the coverage page,
  the runbook line for `LLM_RELATIONS_ENABLED` (devops-lead).
- **Relation to `PR-19`.** The boosted-tree detector of ADR-033 stays planned and unchanged. The graph could later
  choose its inputs; that is not assumed here.
- **Single replica** (`CLAUDE.md`): a per-site graph is rows or params in the database, read by the one API
  process or the worker. Nothing is kept per process.

## 10. Ownership

| Path | Owner (table of `CLAUDE.md`) |
|---|---|
| `src/models/site_detection/relation_*.py`, `src/config.py`, their tests under `tests/models/` | ml-engineer |
| `src/api/services/llm/` and its tests under `tests/api/llm/` | backend-engineer |
| `tests/research/relation_graph/` (new), `tests/research/results/relation_graph*`, `relation_hypotheses*` | qa-engineer (row `tests/`) |
| this ADR, `.agents/tasks.json` | architect |

The research row of ml-engineer names `tests/research/relation/` for the ADR-029 spikes only, so the new harness
is a new directory under qa-engineer's `tests/`. It imports the library from `src/`; nothing under `src/` imports
it. No edit point without an owner was found. The vocabulary (`src/vendors/channel_vocabulary.py`, backend) is
not edited (§13 question 3).

## 11. Tasks

One stack, each task on the branch of the one before it, so that no merge into `main` is needed between them.

| Task | Owner | Base | What |
|---|---|---|---|
| `RG-1` | ml-engineer | `origin/main` | The catalogue and `expand_catalogue` (§3) |
| `RG-2` | ml-engineer | `agent/RG-1` | Validation: anomalies, lagged correlation, null, the confirmation rule (§5) |
| `RG-3` | ml-engineer | `agent/RG-2` | Broken links: model, testability, gain ratio, k, channel and episode status (§6) |
| `RG-4` | backend-engineer | `agent/RG-3` | The LLM proposer: pack, guard registry, switch, prompt, schema, validator (§4.2, §4.3) |
| `RG-5` | qa-engineer | `agent/RG-4` | Harness part 1: inventory by the production path, the three sources, the live mode behind an environment switch |
| `RG-6` | qa-engineer | `agent/RG-5` | Harness part 2: the graph run and report (M1, M2, line 1) |
| `RG-7` | qa-engineer | `agent/RG-6` | Harness part 3: breaks (M3, M4, M5, lines 2 to 4) |
| `RG-8` | qa-engineer's files, **run by a person on the Mac** | `agent/RG-7` | The measurement without an LLM |
| `RG-9` | qa-engineer's files, **run by a person on the Mac** | `agent/RG-8` | The four LLM calls and the `llm` source through M1 and M2. Needs §13 question 1 |
| `RG-G1` | architect | `origin/main` | Gate: the outcome and Eugene's decision are written into §14. Does not wait for `RG-9` |

`RG-4` does not depend on `RG-2` or `RG-3` in content; it sits after them only to keep one line. If speed
matters more, the orchestrator can ask for a second line from `agent/RG-1`; the architect re-plans the bases in
one step.

One pull request for `RG-1` … `RG-8` after the code review, a green CI full suite and Eugene's yes. `RG-9` adds
result files only.

## 12. Risks and limits

- **"Not testable" may be most of the time**, as in ADR-029 §10.5. Then lines 2 to 4 fail and the report says
  why. That is a result.
- **The humidity noise may not be reachable this way.** A false `stuck_tolerant` episode in which the temperature
  moved and the humidity control held the humidity flat reads `broken`, exactly like a stuck probe. Only M5 can
  tell how many are of that kind.
- **Typed levels**: 0.3, 80 %, the factor 2 of testability, the 120-minute window and the 7-day profile are
  chosen here without the data. They are fixed so that they cannot be tuned afterwards; a second run with other
  values would be a new, in-sample decision and needs Eugene's word.
- **One site, one vendor, one year.** The calibration and test weeks are the ones every earlier study used; the
  test weeks are no longer unseen in general (ADR-029 §9A.9), though this method has not read them.
- **REAL-1's verdicts are rules, not truth**, and 8 true episodes is a small number (§7).
- **Multiplicity.** About 25 catalogue hypotheses and over 100 control pairs are tested; the null gives each
  about a 1 in 15 chance of passing its null check by accident, before the other checks. Line 1 exists for this.
- **The LLM may add nothing at tenant_1**, where every channel already has a role and the catalogue covers the
  common pairs. Its worth would show on a custom house; this plan has no second site to show it on.
- **A vendor header reaches the provider** in `RG-9`, as in F2 (ADR-041 §8). A header holding the site's own id
  fails the egress check and stops the run before any call.

## 13. Questions for Eugene

1. **May the LLM run (`RG-9`) send the tenant_1 inventory summary to Anthropic?** The same fields as the F2 eval
   you approved once (ADR-041 §10 item 3): keys, vendor headers, roles, units, summary statistics; four calls.
   Without a yes, `RG-9` is not run and the plan still gives the `catalogue` graph.
2. **Which model for the hypothesis call?** The gateway default is `claude-sonnet-5-5` (`settings.py:30`).
   Recommendation: set `LLM_ANTHROPIC_MODEL=claude-opus-5-5` for this run only; it is four calls, and the
   reasoning is the point. The report records the model.
3. **Irrigation.** The catalogue can only reserve its irrigation entries, because the vocabulary has no such
   quantity (§1 item 5). Add quantities now (a backend task on `channel_vocabulary.py`, which also changes the F2
   prompt), or leave it until a site has such channels? Recommendation: leave it.
4. **Is the catalogue of §3 right?** It is the architect's list from general greenhouse physics, not from a
   grower. Lines you strike or add before `RG-1` cost nothing; after `RG-8` they would be a second run.
5. **The four lines of §7 and the levels of §12**: accept them as the fixed read, or change them now.
6. **Stage 2 order** (§9): label on `stuck_tolerant` episodes first (recommended), or a standalone detector kind.
   Asked again at the gate with the figures.
7. **`PR-19`** (the boosted-tree humidity detector, ADR-033) is still unbuilt. Recommendation: do not start it
   before `RG-8`; M4 puts both approaches on the same events.
8. **A second greenhouse.** "Vendor-agnostic" and "custom greenhouses" cannot be shown on one Connext site. Is
   there a second data file, even a short one?

## 14. Outcome

Empty until gate `RG-G1`.
