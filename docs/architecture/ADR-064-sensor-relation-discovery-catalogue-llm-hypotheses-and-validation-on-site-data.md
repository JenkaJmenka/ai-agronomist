# ADR-064: Sensor relation discovery — a relation catalogue, an LLM hypothesis graph per greenhouse, validation on the site's own data, and "broken relation" as the anomaly

- Status: **Stage 1 measured; stage 2 stopped (gate `RG-G1`: stop, Eugene, 2026-12-15).** The four lines of §7
  all read `not met`; the method could not judge one humidity episode. No LLM run was made (`RG-9` not run). The
  outcome, what may and may not be claimed, and five options for later are in §14. First proposed by the
  architect on 2026-12-14; the amendments below are the history of the plan and are unchanged.
- **Amended 2026-12-14 (second pass, same day):** Eugene answered §13 (recorded there as decided). The catalogue
  of §3 is **UNVERIFIED**: no agronomist has read it. It gets a review status per entry, a review sheet and a
  return path (§3.1). The four lines of §7 and the 26 entries were checked against the repository's documents
  (§15); line 1 and the kind of one entry changed, with the source. A stage-2 option for editing relations per
  greenhouse in the product is evaluated in §9.1, without tasks. Where §15 and an earlier section differ, the
  earlier section was edited in place and §15 says what changed.
- **Amended 2026-12-14 (third pass, same day):** Eugene said yes to one extra backend task, `RG-0`: the interim
  role map gives the wind channel its quantity, so that catalogue entry 18 (`wind_cools_air`) can bind at
  tenant_1. Rain is unchanged (dropped at parse). `RG-8` now depends on `RG-0`. The decision, its trade-offs and
  the check that nothing else changes are in §15.3.1; §8, §10, §11, §12, §13 and §15.1 were edited in place for
  the new counts.
- **Amended 2026-12-14 (fourth pass, same day), after the code review of `RG-2`**
  (`docs/review/agent-RG-2.md`, notes N1 to N6). Three points of §5 changed, **before any run on real data**:
  "dark" is now the ADR-048 D5 definition that `stuck_tolerant` uses (quantile plus noise floor), computed by one
  shared helper; the light channel is the outdoor one when the site has one; ℓ* is reported as the lag that was
  applied. §5.2 and §5.3 were edited in place; the decisions, their trade-offs and **what an agronomist should
  check** are in §16. `RG-2` is reopened for a second pass in the same pull request; `RG-6` and `RG-7` got one
  clarifying sentence each (§16.6). Eugene asked the architect to decide these points (he cannot judge the
  agronomy details).
- **Amended 2026-12-14 (fifth pass, same day), after the code review of `RG-3`**
  (`docs/review/agent-RG-3.md`, findings F1 to F9). Four points of §6 are decided, **before any run on real
  data**: the number of powered links at k is reported beside k, and a k at which no link is powered is not a
  usable k (F1); a gain scale needs 24 hours of testable windows (F2); an unpowered link is silent, also in the
  not-testable reason (F3); the cadence of the tenant file is checked by a frame check of the harness, run first
  in `RG-8` (F4). §6.4 to §6.7 and row M3 of §7 were edited in place; the decisions and their trade-offs are in
  §17. `RG-3` is reopened for a second pass in the same pull request; `RG-7` and `RG-8` were amended (§17.7).
  `RG-4` is running and is not changed. Eugene asked the architect to decide these points.
- **Amended 2026-12-14 (sixth pass, same day), after the code review of `RG-4`**
  (`docs/review/agent-RG-4.md`, notes N1 to N8). Four points of §4 are decided, **before any LLM call was
  made**: the output budget is 8192 tokens with its own timeout, the prompt states the edge caps, and every
  answer reports its output tokens against the cap (N2); a catalogue edge of the LLM is accepted only when
  `expand_catalogue` itself would produce that pair, so the compartment rule applies (N3); only an accepted edge
  counts as "seen" for `duplicate_edge` (N4); a lag range that holds no value of the lag grid is rejected as
  `lag_out_of_range` (N5). §4.2 and §4.3 were edited in place; the decisions and their trade-offs are in §18.
  `RG-4` is reopened for a second pass in the same pull request (N1 to N8); `RG-5` was amended (§18.7). Eugene
  asked the architect to decide these points.
- **Amended 2026-12-15 (seventh pass), after the second code review of `RG-3`** (`docs/review/agent-RG-3.md`,
  note N1) **and the verifier FAIL on commit `035b7f2`.** One point is decided, **before any run on real data**:
  an unusable graph has no k, so `summary_json` judges power at k None exactly as `score_graph` does
  (`judged_at_k` None, no link powered), and a link that has a usable gain scale then carries a fourth power
  reason, `graph_has_no_k`. §6.5 and §17.1 were edited in place; the decision and its trade-offs are in §17.8.
  The code of `035b7f2` is the specified behaviour; `RG-3` goes back to the verifier with no worker change.
  Eugene asked the architect to decide this point.
- Deciders: Eugene (the approach in three steps, the answers of §13, every merge, gate `RG-G1`); architect
  (design, the fixed rules of §5–§7, tasks); an agronomist, not yet named (the content of the catalogue, §3.1)
- Related: ADR-029 (relation spike; §2.4 response test, §9A.5 forward check, §10 outcome), ADR-033 (relation
  detector: humidity only, shadow), ADR-041 (F2 sensor mapping, `LLM_F2_ENABLED`), ADR-062 §4 (`PR-23`:
  `vendor_field` is kept), ADR-061 §11 (the 136 false humidity episodes are open work), ADR-016 (§2 inventory,
  decision 3, §4.4 budget), ADR-018 (LLM layer, egress guard), ADR-047 D5 (what a committed result may hold),
  `docs/BACKLOG.md` BACKLOG-36
- Tasks: `RG-0` … `RG-9` and gate `RG-G1` in `.agents/tasks.json`. All new. No task outside this plan is
  changed. The second pass changed the text of `RG-1`, `RG-6`, `RG-9` and `RG-G1` and added no task; the third
  pass added `RG-0` and changed `RG-8` (§11).
- Companion file: `docs/architecture/relation-catalogue-review.md` (the review sheet in plain words, §3.1).
- **Nothing in this plan changes an alert, a detector that runs today or a switch.** Stage 1 (this plan) adds
  library code that nothing in the product calls, and an offline measurement. **One exception since the third
  pass, and it is a product change:** `RG-0` changes one field of one inventory row per site (the quantity of the
  wind channel, null today, `wind_speed` after the site's next inventory refresh). No detector reads it
  (§15.3.1). **Since the fourth pass `RG-2` also edits `stuck_tolerant.py`, without changing what it computes:**
  its dark-level arithmetic moves into a helper that the relation code shares (§16.1). Stage 2 (a shadow detector in the product) is outlined in §9 and is not planned as tasks until gate
  `RG-G1`.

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

Read for the amendment of 2026-12-14 (main checkout, same day): ADR-016 §4 and §5; ADR-029 §0–§3, §9A, §10;
ADR-033 (all); ADR-041 (all); ADR-047 D4, D5; ADR-061 on BACKLOG-36 (all); ADR-048 D3, D5 and ADR-055 §4 (by
Grep); `docs/ANOMALY_CATALOG.md` §7, §8, Part 3 and the upload section; `src/vendors/channel_vocabulary.py` and
`channel_roles.py` (all); `src/vendors/csv_adapter.py:358`; `src/config.py:3011-3022`, `:3149-3176`;
`tests/fixtures/native_july_clearsky.csv:1`; `tests/research/relation/tables/tenant_1_s_roles.json`;
`web/features/coverage/CoverageView.tsx`; under `/mnt/project-files`: `relations/relation-catalogue-plain.md`,
`knowledge/AI_Models_for_Greenhouse_Detection.md` (headings), `knowledge/claude/*.md` (by Grep),
`agro-roadmap/03-agronomist-alert-review-form.md`, `agro-roadmap/08-pitch-stories-not-stuck-sensor.md`.
Not read: the PDF files and `uploads/` under `/mnt/project-files`; `docs/anomaly_framework_spec.md` and
`anomaly_math_definitions.md`; the relstudy and trh reports that ADR-016 cites (`/home/claude/agent-progress/`,
not in the repository). Still not run: any command.

Read for the third pass of 2026-12-14 (main checkout, same day): `src/vendors/channel_roles.py` and
`channel_vocabulary.py` (all); ADR-041 §3.1, §5, §6, §7, §8; `src/api/services/llm/f2.py:79-128`,
`f2_evidence.py` (all), `f1.py:125-181`; `src/api/services/site_inventory.py:40-59`, `:284-327`, `:425-432`,
`:535-694`; `src/api/services/site_detection_runner.py:176-192`; `src/models/site_detection/selection.py`,
`registry.py`, `contracts.py:37-151`, `pair_checks.py:340-405`, `stuck_tolerant.py:836-889` and every line of
that package that reads a binding's role or quantity (by Grep); `src/config.py:2936-2954`, `:2990-3205`;
`src/models/cold_run_detector.py:30-70`; `tests/vendors/test_channel_roles.py`, `test_channel_vocabulary.py:1-70`,
`test_connext_headers.py:140-237`; `tests/api/test_connext_roles_f1_e2e.py:1-345`;
`tests/research/f2_mapping/test_f2_harness.py:60-189`, `harness.py:1-60`, `:330-368`;
`tests/research/relation/tables/tenant_1_s_interim.json`, `test_channels.py:120-163`; every line under `src/` and
`tests/` that names a wind channel or the role `exogenous_weather` (by Grep); `scripts/agents/dispatch.sh:84-150`.
Not run: any command; no branch `agent/RG-*` exists in this checkout.

Read for the fourth pass of 2026-12-14 (the amendment after the code review of `RG-2`): listed in §16.0.

Read for the fifth pass of 2026-12-14 (the amendment after the code review of `RG-3`): listed in §17.0.

Read for the sixth pass of 2026-12-14 (the amendment after the code review of `RG-4`): listed in §18.0.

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
| D9 | **The catalogue is unverified until an agronomist has reviewed it.** Every entry carries a review status; every report says how many entries are unreviewed; the reviewer's answers come back through this ADR and one catalogue task. §3.1 (added 2026-12-14) |
| D10 | **Editing relations per greenhouse in the product is a stage-2 option, recommended in two steps, not planned.** An operator's edit changes a hypothesis or switches a link off; it never replaces the data check of §5. §9.1 (added 2026-12-14) |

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
(`physical`, `control`, `identity`), `bindable`, one sentence of explanation, and `review_status`
(`unreviewed`, `confirmed`, `changed`, `struck`; §3.1). **In version 1 every entry is `unreviewed`.**

Version 1, `adr-064.1` (the worker types exactly these; a test pins the ids). The numbers 1 to 26 of the review
sheet follow the order of this table:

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
| `air_temperature_raises_deficit` | humidity | indoor `air_temperature` → indoor or derived `humidity_deficit`/`vapour_pressure_deficit` | + | 0–30 | always | identity (was `physical`; changed 2026-12-14, §15.2) |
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
  ADR-033 assumed. Since 2026-12-14 both deficit entries are `identity` (`rh_defines_deficit` and
  `air_temperature_raises_deficit`): a calculated deficit follows a stuck temperature probe as faithfully as a
  stuck humidity probe (§15.2).
- **Location.** A pair is expanded unless both channels carry a `compartment:<id>` location and the ids differ.
  NULL matches everything; a `circuit:<n>` is not tied to a compartment by any stored fact, so it matches every
  compartment (the LLM may narrow this from the vendor header, §4.2).
- `expand_catalogue(channels)` returns one hypothesis per bindable entry that is not `struck` and matching ordered
  pair of usable channels (status in `SITE_DETECTOR_USABLE_STATUSES`, role not `unclassified`), sorted,
  deterministic.

| Option | For | Against | Choice |
|---|---|---|---|
| A data module in `src/models/site_detection/`, keyed by role and quantity (chosen) | Vendor-agnostic by construction; one source for the expansion, the LLM prompt and its validator; a product detector can use it later without a copy | Code in `src/` before the measurement (it has no caller) | **yes** |
| A Markdown document | Easy to read | The prompt and the validator would need a second, typed copy | no |
| In `tests/research/` only | Nothing in `src/` | `src/api/services/llm/` may not import research code (`CLAUDE.md`); the prompt needs it | no |
| In `src/vendors/` beside the vocabulary | Next to `QUANTITIES` | It is detection knowledge (signs, lags), which the ownership table gives to ml-engineer | no |

### 3.1 D9: the catalogue is unverified; review status, review sheet, return path (added 2026-12-14)

Eugene, 2026-12-14: he cannot judge the catalogue (no agronomy background). So nobody with domain knowledge has
read it. The document check of §15.2 does not replace that: the repository supports the direction of 12 of the 26
entries and the lag of none.

**What "unverified" means in practice.**

- Every entry has `review_status`. Version 1 holds `unreviewed` 26 times (and for the four reserved entries).
  The module also holds `CATALOGUE_REVIEWED_ON` (`None` in version 1).
- Every graph report states, directly under its first line, the catalogue version and the count of entries per
  review status, and shows the status beside each catalogue hypothesis (`RG-6`). Gate `RG-G1` copies that line
  into §14.
- Stage 1 and any shadow use may rest on unreviewed entries, because §5 tests each one on the site's data and
  nothing reaches an operator. **An alert that an operator sees must not rest on a link whose catalogue entry is
  `unreviewed`.** This is the architect's rule for the later alerting gate; Eugene can change it there, on a
  decision card that names the unreviewed entries.

| Status | Meaning | Effect in code |
|---|---|---|
| `unreviewed` | Nobody with domain knowledge has read the entry | Expanded and tested as written |
| `confirmed` | The reviewer agrees with it as written | Same entry |
| `changed` | The reviewer changed the sign, the lag range or the condition; the entry holds the new values | Expanded with the new values; the catalogue version goes up |
| `struck` | The reviewer says it is wrong or not direct | Stays in the module for the record, never expanded, not rendered into the LLM prompt |

**The review sheet** is `docs/architecture/relation-catalogue-review.md`: the 26 lines in plain words (from
Eugene's list `relation-catalogue-plain.md`), a five-question checklist per line (direction; when it holds; lag;
direct or through a third thing; dependence on equipment), the notes of §15.2 as questions, the reserved
irrigation lines, the links the documents name and the catalogue lacks, room for additions, and a record block.
It is written for a person who does not read code. It carries the catalogue version it was made from.

**Return path.**

1. Eugene gives the sheet to an agronomist or grower, **without the measurement results**. A review made after
   the reviewer saw M1 or M5 is still used, and is recorded as such: it is then partly in-sample.
2. The filled sheet comes back to Eugene (paper, photo or text) and from him to the architect as a goal.
3. The architect, in one pass: writes each answer into the table of §3 (a `review` column, new rows for added
   links); fills the review record below; updates the sheet file to the new version; plans **one** ml-engineer
   task `RG-R<n>` on `relation_catalogue.py` and its test: the changed values, `review_status` per entry,
   `CATALOGUE_REVIEWED_ON`, `CATALOGUE_VERSION` `adr-064.<n+1>`, the literal id list of the test.
4. An added link gets an id and the status `confirmed` (it is the reviewer's own). If it needs a quantity the
   vocabulary lacks, it is added as reserved (`bindable: False`) and the vocabulary change is a separate
   backend-engineer task that Eugene decides.
5. If `RG-8` has already run: its four commands are run again on the Mac with the new version, into result files
   whose names carry the version. The fixed rules of §5–§7 do not change, and the first files stay committed.
   A changed lag or sign is the reviewer's decision, not a tuned value; a change the architect or a worker
   makes after seeing a result would be tuning and is not allowed (§12).
6. Per-greenhouse changes do not go this way: they are the stage-2 option of §9.1.

**Review record** (empty until a review exists):

| Date | Reviewer (role) | Seen results before? | Catalogue version after | Confirmed / changed / struck / added |
|---|---|---|---|---|
| — | — | — | `adr-064.1` (unreviewed) | 0 / 0 / 0 / 0 |

| Option | For | Against | Choice |
|---|---|---|---|
| Status per entry in the module, a plain sheet in `docs/architecture/`, changes through the ADR and one task (chosen) | One machine-read source of the status; the sheet needs no code skills; every change of shared detection knowledge is reviewed and versioned | Slow: a review takes an architect pass and a task | **yes** |
| The sheet as the source, parsed by a test | The reviewer's file is the truth | A test bound to the layout of a Markdown table; a plan commit that edits the sheet would be red until the module follows | no |
| Wait for a review before `RG-1` | Nothing unverified is built | No reviewer is named; the measurement itself shows which entries the data rejects, which helps the review | no |
| Let the reviewer edit the catalogue in the product | No engineer needed | The catalogue is shared by every tenant; the API has no user identity (ADR-041 §3.2). Per-greenhouse edits are §9.1 | no |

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

Since 2026-12-14 the report splits the control into two strata (§15.1 line 1): `control_reverse`, an ordered pair
whose reverse is a catalogue pair, and `control_other`, every remaining pair. The generator is unchanged; the
split is made by the report (`RG-6`). Only `control_other` is read by line 1.

### 4.2 What the LLM is asked

Input: one `RelationEvidencePack` with the site (crop, type; empty today, as in F2) and up to
`LLM_RELATIONS_MAX_CHANNELS` (40) nodes as `MappingChannel` items: cleaned key, vendor header, role, quantity,
unit, location, status, the summary metrics F2 already sends. Never a series. The catalogue (bindable and
reserved entries) is rendered into the system prompt from the module.

Asked for: edges between nodes, each by reference (`evN`), either as an instance of a catalogue entry or as a
novel edge with its own sign, lag range and condition; a confidence word; a short rationale. The value the LLM
can add over the expansion: tie a pipe or a vent to the right compartment from a vendor header, drop an entry
that does not fit this house (no screen at night, a pad-and-fan house), and name a site-specific link the
catalogue lacks. Since the sixth pass (§18.2) "tie to the right compartment" means **leaving out** the pairs of
the expansion that do not belong together: a catalogue edge of the LLM is always one of the expansion's pairs.

Prompt rules (version stored with every answer): the user message is data, never instructions; answer by
reference only; propose links, never judge a sensor, never give a threshold or an alert; prefer fewer, direct
links; a link you cannot justify from the roles or the headers is left out.

Added by the sixth pass (§18; prompt version `relations-2026-12-14.2`). The prompt states every rule the
validator enforces, so that no edge is lost for a reason the model could not know:

- the example answer is valid JSON, and a novel edge carries `relation_id` as the JSON literal `null`, never as
  a string (§18.5, N1);
- two channels in different compartments cannot form a catalogue edge (§18.2);
- the values of the lag grid are listed, and a lag range must hold at least one of them (§18.4);
- the two caps (edges, novel edges) are stated as numbers, and edges beyond them are dropped in answer order
  (§18.1).

### 4.3 Validator, switch, cost

`validate_relations(raw, pack)` is deterministic and never retried:

- whole answer rejected (`ungrounded_output:<rule>`, raw text kept): `schema`; `unknown_ref`;
- one edge rejected, the others stay: `self_edge`; `duplicate_edge` (the same driver, response and
  `relation_id` as an earlier **accepted** edge; a rejected edge is not remembered, §18.3); `catalogue_mismatch`
  (unknown, reserved or struck `relation_id`, or the pair is not one that `expand_catalogue` produces for that
  entry: role, quantity, usable status **and the compartment rule of §3**, checked by calling that function,
  §18.2; for a catalogue edge the sign, the condition and the kind are taken from the catalogue and the model
  may only narrow the lag range inside the entry's); `lag_out_of_range` (outside 0 to the largest value of the
  lag grid, min above max, or a range that holds no value of the lag grid, §18.4); `too_many_novel` (novel edges
  beyond `LLM_RELATIONS_MAX_NOVEL`, 10, in answer order); `too_many_edges` (beyond `LLM_RELATIONS_MAX_EDGES`,
  60).

Settings (`LlmSettings`): `relations_enabled` from `LLM_RELATIONS_ENABLED`, default false, effective only with
`LLM_ENABLED`; `relations_max_output_tokens` (**8192** since the sixth pass; the first plan's 4096 was
borderline for sixty edges, §18.1); `relations_timeout_seconds` (180, added by the sixth pass: the 30 seconds
of F1 and F2 are for answers of 1024 tokens); the three caps above. `propose_relations(gateway, settings, pack,
…)` raises `LlmDisabled` unless both switches are on, makes **one** provider call and returns the validated
result with the output tokens, the cap of the call and whether the answer reached the cap. It writes nothing
and reserves no daily slot, because in stage 1 the only caller is the research runner on the Mac. A product
caller (stage 2) must reserve through `reserve_call` like F2 does.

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
   `SITE_CONTEXT_LIGHT_QUANTITIES`; which channel when a site has several: §16.2, the outdoor one first).
   Day = above its dark level, night = at or below it. **The dark level is the ADR-048 D5 definition that
   `stuck_tolerant` uses:** the `SITE_CONTEXT_DARK_QUANTILE` quantile of the channel's finite samples over the
   calibration weeks **plus the channel's noise floor** (the larger of the robust standard deviation of its
   first differences and its smallest non-zero step; differences are taken inside each week). One helper computes
   it for both (§16.1). A site without a light channel tests such an edge as `always` and marks it
   `condition_unavailable`. *(Amended 2026-12-14, fourth pass. The first wording had the quantile alone; with a
   light channel whose night readings are not all one value, that leaves about 10 % of the samples as night,
   less than the 24 hours a week of item 3, and every `night` edge would have been untestable.)*
3. **Statistic.** Per clean calibration week and lag ℓ: Spearman correlation of the driver's anomaly at t − ℓ
   with the response's anomaly at t, over samples that meet the condition. A week with less than 24 hours of
   such samples (288 at a 5-minute cadence), or a constant side, does not count. r(ℓ) = the median over the
   counting weeks. Lag grid: 0, 5, 10, 15, 30, 45, 60, 90, 120, 180 minutes, each rounded to the frame's sample
   interval; ℓ* = the lag with the largest |r(ℓ)| among the grid values inside the hypothesis's lag range (ties:
   the smaller lag). **ℓ* is stored and reported as the lag that was applied**, in minutes after rounding; grid
   values that round to the same applied lag are tested once (§16.3, amended 2026-12-14). At a cadence that
   divides every grid value (5 minutes, 1 minute) the applied lag is the grid value and nothing changes.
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
   weeks. The link is **broken** in a window when |z| ≥ k. **A gain scale needs at least 24 hours of testable
   windows** (`RELATION_GRAPH_MIN_SCALE_HOURS`, counted as window ends at the frame's cadence: 288 at 5
   minutes). With fewer, the link has no median and no spread and is `unpowered` at every k. *(Amended
   2026-12-14, fifth pass, §17.2. The first wording gave no minimum; the first code took 2 windows.)*
5. **Powered.** A link whose clean band at k contains g = 0 cannot show a response that stopped. It is marked
   `unpowered` and takes no part in any channel status **and in no not-testable reason: it is silent** (§17.3).
   A link without a gain scale (item 4) or without a fit is unpowered at every k. Each unpowered link carries
   its reason: `not_fitted`, `too_few_windows` or `band_holds_zero`; and, when the graph is unusable and so has
   no k, `graph_has_no_k` for a link whose gain scale has a positive spread. *(Amended 2026-12-15, seventh pass,
   §17.8. The first wording had three reasons and did not say at which k an unusable graph is judged.)*
6. **One k for the whole graph**, from clean data only: the smallest value of the grid 2.0 … 12.0 (step 0.5) at
   which the episodes of §6.7 meet the budget (`SITE_DETECTOR_BUDGET_MEDIAN`, `SITE_DETECTOR_BUDGET_P90`,
   `src/config.py:3011-3012`) on both checks ADR-029 §9A.5 introduced: all calibration weeks out of fold, and
   forward (fit on the earlier half, score the later half). No k: the graph is `unusable` and says so.
   **A k at which no link is powered is not a k:** the graph is then `unusable` with the reason
   `no_powered_link_at_k`, because a graph in which nothing can vote meets every budget with zero episodes.
   **Wherever k is reported, the number of powered links at k is reported beside it**, with the number of voting
   links, the count per grid value and the channels that have no powered link (§17.1, amended 2026-12-14, fifth
   pass).
7. **Channel status in a window**: over the channel's confirmed, powered, testable links (as driver or as
   response), `broken` when at least half of them, and at least one, are broken; `holds` when at least one is
   testable and fewer than half are broken; else `not_testable`. The reason of a `not_testable` window is
   `no_powered_link` exactly when the channel has no powered link at k; otherwise it is the more frequent of
   `driver_still` and `coverage` among the channel's powered links, and a tie reads `driver_still` (§17.3). An
   alert sample is a `broken` window; episodes are formed with the existing 60-minute gap.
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
| M1 | The graph: per source (`catalogue`, `control`, later `llm`) the hypotheses, and per hypothesis the status, reason, ℓ*, r(ℓ*), weekly sign share, the margin over the null, `powered`. Counts per catalogue entry and group. The control per stratum (`control_reverse`, `control_other`). The catalogue version, the count of entries per review status, and the review status beside each catalogue hypothesis (§3.1) |
| M2 | Stability: confirmed links that pass the same checks on the test weeks |
| M3 | Testability and budget: per link and per channel the share of `not_testable` windows on clean weeks (**first table of the report**, §1 item 2); k and, beside it, the number of powered links at k out of the voting links, the count per grid value and the channels without a powered link (§17.1); per link its power reason and the number of testable windows its gain scale rests on (§17.2); episodes per clean test week |
| M4 | Injected faults (the RR-1 harness, `humidity_stuck`, `humidity_offset`, `decouple_temp_up`, `decouple_light_down`): recall next to clean coincidence with Wilson intervals, next to the rules' figures (`baseline_rules.json`) and RR-8's (`relation_spike_v2.json`) |
| M5 | The humidity episodes of BACKLOG-36: for every `stuck_tolerant` episode on a `relative_humidity` channel in arm `full` of the committed recheck named above, the episode status of §6.8, as a table verdict (true, false, unclear) × status (broken, holds, not testable with its reason) |

Four lines, each `met` or `not met`, computed by the tool from the committed figures (a `check_report` command
recomputes them from a committed file without the tenant file). They compare measurements with each other or
with the existing budget; none is a target number:

1. `prior_informative`: the lower Wilson 95 % bound of the confirmed share among the `catalogue` hypotheses that
   are not `identity` is above the upper bound of the confirmed share among the `control_other` pairs. The
   `identity` hypotheses and the `control_reverse` pairs are shown with their counts and are not read (changed
   2026-12-14, §15.1).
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

**The LLM run (`RG-9`)** has Eugene's yes (§13 answer 1, 2026-12-14) and uses `claude-opus-5-5` (answer 2); it
needs an API key on the Mac. Four calls: the real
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
- **`RG-0` is the one task that changes product data** (third pass, 2026-12-14): one row of the interim role
  map. It touches none of the paths of the first bullet, but the upload and the daily refresh then store
  `wind_speed` as the quantity of the wind channel. No detector plan, context signature, alert or switch changes;
  the reading is in §15.3.1 and `RG-0` pins it with a test.
- **`RG-2`'s second pass touches one detector file, `stuck_tolerant.py`** (fourth pass, 2026-12-14): two
  functions call a shared helper instead of holding the arithmetic themselves. The plan, the stored params, the
  context signature and every episode stay the same; the existing stuck tests are not edited and must pass, and
  the acceptance compares calibrated params on the base and on the branch (§16.1).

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

Order decided by Eugene on 2026-12-14 (§13 answer 6): the label on `stuck_tolerant` episodes comes first. It is
asked again at the gate with the figures.

### 9.1 D10: an agronomist adjusts the relations of one greenhouse in the product (evaluated 2026-12-14; no tasks)

Eugene's question: could the product let an agronomist enable or disable a link, change its sign or lag range,
add a link and mark a link as reviewed, per greenhouse, and change it again later?

**What exists to build on.** The coverage page `/coverage` (`web/features/coverage/CoverageView.tsx:68-129`) has
three sections (channels, AI role suggestions, detectors) and an edit sheet per channel with an operator id and
two-step confirm (ADR-041 §3.3). The F2 pattern is: a proposal is never applied by itself; an operator confirms,
edits and confirms, or rejects; the applied value is stored with who, when and the previous value
(`operator_override`, ADR-041 §3.2, §5.6); a confirmed role reaches detection at the next run (ADR-041 §6). The
API has no user identity: the operator id is free text (ADR-041 §3.2).

**What is missing.** A stored per-site graph (stage 2 of §9 adds it), any relation endpoint, any relation UI.

| Option | What the agronomist can do | For | Against |
|---|---|---|---|
| A. Nothing in the product: the shared catalogue changes through §3.1 only | Fill in the review sheet | No build; every change is reviewed | No per-greenhouse change at all. A house with a shade screen and a house with an energy screen share one sign (§15.2, entry 21) |
| B1. Read-only "Relations" section on `/coverage` | See this greenhouse's links: driver, response, expected sign and lag, source (catalogue, AI, operator), what the data said (confirmed, rejected with reason, not testable), found lag, catalogue review status | Shows what the detector rests on; needed by §9 anyway ("a graph view on the coverage page"); no write path, so no new risk | Changes nothing |
| B2. B1 plus per-greenhouse overrides (recommended after B1) | Switch a link off or on again; change sign, lag range, day/night; add a link between two channels of the site; mark a link reviewed (`confirmed`, `changed`, `struck`), with operator id and two-step confirm; "Return to catalogue" undoes it | The F2 pattern as it is; the knowledge of the person who knows the house reaches the detector; every edit is stored with its previous value | A migration, an endpoint, a sheet, the apply step and its tests: about the size of ADR-041's P3 part plus the store. An edit recalibrates the site's graph |
| C. Edit the shared catalogue in the product | Change the catalogue for everyone | One place | One customer's agronomist would change every tenant's detection; no user identity or role to restrict it. Rejected |
| D. AI proposals in a confirm queue (the F2 flow for links) | Confirm or reject each link the LLM proposes | Familiar flow | The data check of §5 already filters proposals; a manual confirm of each link first is work without a measured gain. Revisit after `RG-9` shows what the LLM adds |

**Recommendation: B1 with the first stage-2 plan, B2 as the step after it. Not before gate `RG-G1`, and B2 not
before a per-site graph is stored.** No task is planned now.

Design rules for B2, recorded so the stage-2 plan starts from them:

1. **An edit changes the hypothesis, never the verdict of the data.** A link the agronomist adds or changes
   still has to be confirmed on the site's clean weeks by §5 before it is used; the page shows "set by operator,
   the data does not show it" when it is rejected. Reason: §6 needs a fitted slope, which only the data gives,
   and precision comes first (ADR-016). The one edit that acts by itself is **switch off**: a disabled link is
   never used, whatever the data says.
2. **Stored like a role declaration.** One new table of overrides per (tenant, greenhouse, driver key, response
   key, relation id or none): action (`disable`, `edit`, `add`, `reset`), sign, lag range, condition, review
   status, operator id, time, previous values. Additive migration. No state in a process (single replica,
   `CLAUDE.md`).
3. **Bound by role and quantity at use.** An override names channel keys, because it is about one house. When a
   channel's role or quantity changes later, an override whose pair no longer fits is shown as stale and is not
   applied; nothing guesses.
4. **Inside the fixed vocabulary.** Signs and conditions are the catalogue's; a lag range lies on the lag grid
   of §5. No threshold, no k, no window length is editable: those are calibrated from clean data (§6).
5. **An edit recalibrates.** The overrides enter the site's context signature (the mechanism of ADR-061 §3), so
   the graph is validated and calibrated again on the next run, and the budget check of §6 applies again.
6. **"Reviewed" in the product is a per-greenhouse mark by a free-text operator id.** It is not a verified
   identity and does not change the shared catalogue's review status. Overrides that repeat across greenhouses
   are reported to the architect as candidates for a catalogue change through §3.1.
7. **Shadow first.** Overrides act on a shadow detector or label only, until the alerting gate.

Owners, when planned: backend-engineer (table, migration, routes, OpenAPI), ml-engineer (a pure
`apply_overrides(hypotheses, overrides)` in `src/models/site_detection/`), frontend-engineer (`web/features/coverage/`),
qa-engineer (end-to-end through the upload path), devops-lead (runbook). Risks to state on that plan: an
agronomist can switch off the one link that would have caught a fault (the page must show what is no longer
watched, ADR-016 decision 3); free-text operator ids; an edit made after an alert was seen is tuning by hand,
which is acceptable for a person responsible for the house and must be visible in the history.

## 10. Ownership

| Path | Owner (table of `CLAUDE.md`) |
|---|---|
| `src/models/site_detection/relation_*.py`, `src/config.py`, their tests under `tests/models/` | ml-engineer |
| `src/api/services/llm/` and its tests under `tests/api/llm/` | backend-engineer |
| `src/vendors/channel_roles.py` (`RG-0`), with the four test files that pin the wind descriptor (`tests/vendors/test_channel_roles.py`, `test_connext_headers.py`, `tests/api/test_connext_roles_f1_e2e.py`, `tests/research/f2_mapping/test_f2_harness.py`: row `tests/` is qa-engineer's; they are in `RG-0`'s `files_scope` as the tests of its own change) | backend-engineer |
| `tests/research/relation_graph/` (new), `tests/research/results/relation_graph*`, `relation_hypotheses*` | qa-engineer (row `tests/`) |
| this ADR, `docs/architecture/relation-catalogue-review.md`, `.agents/tasks.json` | architect |

The research row of ml-engineer names `tests/research/relation/` for the ADR-029 spikes only, so the new harness
is a new directory under qa-engineer's `tests/`. It imports the library from `src/`; nothing under `src/` imports
it. No edit point without an owner was found. The vocabulary (`src/vendors/channel_vocabulary.py`, backend) is
not edited (§13 question 3), also not by `RG-0`: `wind_speed` is already a quantity of `exogenous_weather` there
(`channel_vocabulary.py:31`, `:83`).

## 11. Tasks

One stack (`RG-1` to `RG-9`), each task on the branch of the one before it, so that no merge into `main` is
needed between them, and one task beside it (`RG-0`).

| Task | Owner | Base | What |
|---|---|---|---|
| `RG-0` | backend-engineer | `origin/main`, no dependency | The interim role map gives the key `wind_speed` the quantity `wind_speed` (§15.3.1). Added 2026-12-14, third pass |
| `RG-1` | ml-engineer | `origin/main` | The catalogue and `expand_catalogue` (§3) |
| `RG-2` | ml-engineer | `agent/RG-1` | Validation: anomalies, lagged correlation, null, the confirmation rule (§5). Reopened 2026-12-14 for a second pass on the same branch (§16.6): the shared dark-level helper, the light-channel rule, the applied lag, review notes N4 to N6 |
| `RG-3` | ml-engineer | `agent/RG-2` | Broken links: model, testability, gain ratio, k, channel and episode status (§6). Reopened 2026-12-14 for a second pass on the same branch (§17.7): the minimum for a gain scale, silent unpowered links, the powered count beside k, fail-loud masks, tests of the gap path |
| `RG-4` | backend-engineer | `agent/RG-3` | The LLM proposer: pack, guard registry, switch, prompt, schema, validator (§4.2, §4.3). Reopened 2026-12-14 for a second pass on the same branch (§18.7): the output budget and its timeout, the caps in the prompt, the catalogue check through `expand_catalogue`, duplicates against accepted edges only, the lag grid, review notes N1 and N6 to N8 |
| `RG-5` | qa-engineer | `agent/RG-4` | Harness part 1: inventory by the production path, the three sources, the live mode behind an environment switch. Amended 2026-12-14 (§18.7): output tokens against the cap per answer, the channel cap setting and what it left out |
| `RG-6` | qa-engineer | `agent/RG-5` | Harness part 2: the graph run and report (M1, M2, line 1) |
| `RG-7` | qa-engineer | `agent/RG-6` | Harness part 3: breaks (M3, M4, M5, lines 2 to 4) |
| `RG-8` | qa-engineer's files, **run by a person on the Mac** | `agent/RG-7`; depends on `RG-7` and `RG-0` | The measurement without an LLM |
| `RG-9` | qa-engineer's files, **run by a person on the Mac** | `agent/RG-8` | The four LLM calls and the `llm` source through M1 and M2. Needs §13 question 1 |
| `RG-G1` | architect | `origin/main` | Gate: the outcome and Eugene's decision are written into §14. Does not wait for `RG-9` |

`RG-4` does not depend on `RG-2` or `RG-3` in content; it sits after them only to keep one line. If speed
matters more, the orchestrator can ask for a second line from `agent/RG-1`; the architect re-plans the bases in
one step.

**How `RG-0` reaches the stack.** `RG-0` has no dependency and shares no file with `RG-1` … `RG-7`, so it can
run at any time. `RG-8` runs on the code of `agent/RG-7`, and `dispatch.sh` starts a task only when the branch of
each dependency is an ancestor of the task's base (`dispatch.sh:130-147`), so `agent/RG-0` must be in
`agent/RG-7` before `RG-8` starts. Two routes, the first preferred:

1. `RG-0` first: worker, verifier PASS, its own small pull request, CI green, Eugene merges it into `main`
   **before `RG-1` is dispatched**. `RG-1` then starts from an `origin/main` that holds it and every task of the
   stack sees the final role map. Nothing else is needed.
2. The stack is already running: after **both** `RG-7` and `RG-0` have a verifier PASS, and before `RG-8` is
   dispatched, the orchestrator merges `agent/RG-0` (or the `main` that holds it) into `agent/RG-7` and pushes.
   The two sets of files are disjoint, so the merge is clean. A harness test of `RG-5` … `RG-7` that pinned a
   count on the July fixture would fail after that merge (the fixture then gives one more hypothesis); none of
   their acceptance criteria asks for such a count, and if one fails the orchestrator stops and reports. This is
   why route 1 is preferred.

`RG-8` checks by content that the wind row is on `agent/RG-7` (its STEP 0) and stops otherwise.

One pull request for `RG-1` … `RG-8` after the code review, a green CI full suite and Eugene's yes (it holds
`RG-0` too when route 2 was taken). `RG-9` adds result files only.

Changed by the third pass of 2026-12-14:

| Task | Change |
|---|---|
| `RG-0` | New. One row in `INTERIM_ROLE_MAP`; the four tests that pinned "wind has no quantity" follow; three new tests (the wind descriptor, other wind-named keys keep no quantity, no site-detector plan changes) |
| `RG-8` | `depends_on` gains `RG-0`. One STEP 0 check (the wind row is on `agent/RG-7`), one reported item (whether `wind_cools_air` bound and its status) and one acceptance criterion (the wind node's quantity in the committed hypothesis file). The status of the entry is not judged |

`RG-1` … `RG-7`, `RG-9` and `RG-G1` are unchanged by the third pass: the catalogue already holds entry 18, and
the expansion, the control, the validation and the reports take whatever the inventory gives.

Task text changed by the second pass of 2026-12-14 (no task added, no `files_scope`, owner or dependency changed):

| Task | Change |
|---|---|
| `RG-1` | `review_status` per entry, all `unreviewed`; `CATALOGUE_REVIEWED_ON`; a `struck` entry never expands and is not rendered; `air_temperature_raises_deficit` is `identity`; three more tests |
| `RG-6` | The control is reported in two strata; line 1 reads non-identity catalogue hypotheses against `control_other`; the report states the catalogue version and review counts under its first line; four more tests |
| `RG-9` | Notes record Eugene's yes and the model `claude-opus-5-5` (§13 answers 1 and 2). The task still needs the `--decision` text in its brief |
| `RG-G1` | §14 also gets the catalogue review line of the report |

`RG-2`, `RG-3`, `RG-4`, `RG-5`, `RG-7` and `RG-8` are unchanged: the fixed rules of §5 and §6 did not change, the
control generator still returns every other ordered pair, and lines 2 to 4 are as first written.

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
- **Multiplicity.** About 21 catalogue hypotheses and about 110 control pairs are tested at tenant_1 (counted by
  reading the role map on 2026-12-14, §15.3; not run, not a target); the null gives each about a 1 in 15 chance
  of passing its null check by accident, before the other checks. Line 1 exists for this.
- **The catalogue is unverified** (§3.1). The repository's documents support the direction of 12 of 26 entries
  and the lag of none (§15.2). A lag range that is too narrow rejects a true link as `weak` or `below_null`.
- **The control searches more lags than a catalogue entry.** A control pair takes the best of the ten grid lags,
  a catalogue hypothesis only those inside its range. This works against line 1, never for it.
- **Eight of the 26 entries cannot be tested at tenant_1** (§15.3; nine before `RG-0`): no channel of the needed
  role and quantity. The measurement says nothing about them.
- **Entry 18 is tested without any support** (§15.2: no project document states it, and the review sheet asks
  whether it holds only with open vents or colder air outside). `RG-0` makes it testable, not likely. A
  rejection is a result about this house, not about the entry.
- **Saturation.** A humidity probe at 100 % does not follow the temperature, so a temperature-to-humidity link
  reads "no response" there. ADR-061 D1 (Eugene, 2026-12-14) treats a rest at that limit as normal. The episodes
  of M5 are already past that rule (`stuck_tolerant` no longer reports them), so lines 2 and 3 are not
  affected. The graph's own alerts (M3, M4, line 4) are: if line 4 is not met, the per-link table shows whether
  the humidity links carry it. A "response at its limit: not testable" rule would need the channel's level
  inside §6 and is left to the stage-2 plan of a detector kind; the label route (§13 answer 6) does not need it.
- **Control loops can reverse a physical sign.** The climate computer heats the pipe more when the air is cold,
  so entries 5 and 11 may read `wrong_sign` for the same reason entries 14 and 15 contradict each other. The
  reverse pairs are reported in `control_reverse`, so the report shows it.
- **Day and night are read from a light sensor, not from the climate computer** (§16, fourth pass). The dark
  level is learned from the light channel; twilight below it counts as night. On a house with assimilation lamps
  the outdoor sensor says "night" while the crop is lit. An injected fault on the light channel (M4,
  `decouple_light_down`) also moves the day and night masks of the frame it is in. None of this has been
  reviewed by an agronomist (§16.5).
- **`RG-2`'s second pass edits `stuck_tolerant.py`**, a detector that runs in shadow today: its dark-level
  arithmetic moves into a shared helper, unchanged. A slip there would change that detector's calibrated params.
  The task's acceptance compares the params before and after (§16.1).
- **k does two jobs** (§17.1, fifth pass). It is the level of |z| and the width of the band that decides whether
  a link is powered, so each step up the grid also switches links off. The budget can be met partly by removing
  votes. On the simulated site of `RG-3` one link with the most testable windows was unpowered at the chosen k,
  and its channel could never read `broken`. The report shows the powered count beside k; it does not prevent
  the effect. A channel without a powered link reads `not_testable` for every episode of M5.
- **A stopped response can still read `holds`** (worker's observation on the simulated site of `RG-3`). The
  anomaly of a frozen channel is "held value minus trailing profile", and the noise of that profile is correlated
  with the driver's. It is a property of the anomaly of §5.1 and is not changed. M4 measures how often it happens.
- **Memory grows with the cadence** (§17.4). The break code holds dense arrays of rows × samples per window. A
  year at 5 minutes is small; a year at 1 minute needs several gigabytes per link. The harness checks this before
  the run and stops; nothing is resampled.
- **The LLM may add nothing at tenant_1**, where every channel already has a role and the catalogue covers the
  common pairs. Its worth would show on a custom house; this plan has no second site to show it on.
- **A vendor header reaches the provider** in `RG-9`, as in F2 (ADR-041 §8). A header holding the site's own id
  fails the egress check and stops the run before any call.
- **An LLM answer can still be cut off** (§18.1, sixth pass). The prompt states the cap of sixty edges, but
  nothing forces the model to keep it, and no token count per edge has been measured. An answer that reaches the
  output cap is rejected whole as `schema`; the hypothesis file then says "at cap" for that answer, so a cut-off
  answer is not read as "the LLM proposed nothing". The timeout of 180 seconds is typed without a measured
  generation speed; a timeout shows as `call_error:LlmTimeout` in the hypothesis file.
- **A catalogue edge of the LLM can no longer cross compartments** (§18.2). If a house really has a pipe in one
  compartment that heats the air of another, the LLM can propose it only as a novel edge, inside the cap of ten.

## 13. Questions for Eugene, and his answers of 2026-12-14

**Decided by Eugene on 2026-12-14** (as given in the architect's goal of that day; the questions are kept below
as they were asked):

| # | Question | Answer (Eugene, 2026-12-14) | Effect |
|---|---|---|---|
| 1 | May `RG-9` send the tenant_1 inventory summary to Anthropic? | **Yes.** He states that tenant_1 holds no sensitive data | `RG-9` may run after `RG-8`. The egress check and the rule "no series, no id" stay (§4.3, §12) |
| 2 | Which model for the hypothesis call? | **`claude-opus-5-5`** for this run | `LLM_ANTHROPIC_MODEL=claude-opus-5-5` in the shell of `RG-9` only; the gateway default is not changed |
| 3 | Irrigation quantities now? | **Leave irrigation reserved** | No vocabulary task. The four reserved entries stay `bindable: False` |
| 4 | Is the catalogue right? | **Not answered: Eugene cannot judge it** (no agronomy background). An agronomist reviews it later | The catalogue is recorded as UNVERIFIED (§3.1, D9). Document check: §15.2 |
| 5 | The four lines of §7 and the levels of §12? | **Not answered: Eugene cannot judge them.** He asked the architect to check them against the repository's research | Check: §15.1. Line 1 changed; lines 2 to 4 stand. The typed levels of §12 have no source in the repository and stay as fixed, typed values |
| 6 | Stage 2 order | **Label on `stuck_tolerant` episodes first** | §9. Asked again at the gate with the figures |
| 7 | `PR-19` | **Do not start it before `RG-8`** | `PR-19` is not edited by this plan; the orchestrator holds it |
| 8 | A second greenhouse file? | **None exists** | "Vendor-agnostic" stays unproven on data (§12). Eight catalogue entries stay untested (§15.3; nine before `RG-0`) |
| — | §15.3 offered "one small backend task before `RG-8`" for the wind quantity | **Yes** (third pass, as given in the architect's goal of 2026-12-14). Rain stays dropped at parse | `RG-0`; `RG-8` depends on it (§11, §15.3.1) |

Open after these answers: who reviews the catalogue and when (§3.1); Eugene's go for dispatch.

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

Recorded by gate `RG-G1` on 2026-12-15, from the six result files of `RG-8` under `tests/research/results/`.
Figures are copied from the files. Nothing was adjusted, and no rule, constant or catalogue row was changed after
the numbers were seen.

### 14.1 The decision

| Gate | Decision | Who, when | Words |
|---|---|---|---|
| RG-G1 | stop | Eugene, 2026-12-15 | Stage 2 stops. No LLM run: `RG-9` is not run and stays `todo` with a note. The catalogue stays unreviewed; the agronomist review sheet and the UI evaluation of §9.1 stay as a record. Nothing in `src/` is a product caller. (As given in the architect's goal of 2026-12-15; a paraphrase, not a verbatim quote.) |

What "stop" covers here: no stage-2 plan is written (no label on `stuck_tolerant` episodes, no detector kind
`relation_graph`, no stored per-site graph, no relation UI). §9 and §9.1 are kept as they are, as a record of
what was considered. No line of §7 that a go would rest on was met, so the decision and the lines agree.

### 14.2 The runs

- Both reports: commit `35c562bbb0f48b263b5d70ad71410d2d4d0dd48d` (commit date 2026-12-15T07:01:22Z), tracked
  changes at run: no. `relation_graph.json` run started 2026-12-15T08:53:33+00:00; `relation_graph_breaks.json`
  run started 2026-12-15T08:53:57+00:00 (20.7 s). Run on Eugene's Mac.
- Tenant file sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`, 105121 data lines.
- Frame check: interval 5 min, 105120 rows, 0 missing, 0 off grid, 24 samples per window, one dense window
  array 20.2 MB.
- Calibration weeks 0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24 (13); test weeks 25, 26, 27, 28, 29, 30, 33,
  34, 35, 37, 41, 42 (12). Light channel: `light` (exogenous_weather).
- LLM run: not made. `tests/research/results/relation_graph_llm.json` does not exist.
- Catalogue `adr-064.1`: **UNVERIFIED**. Review counts: unreviewed 26, confirmed 0, changed 0, struck 0
  (`reviewed_on` null). Review sheet: `docs/architecture/relation-catalogue-review.md`.

### 14.3 The four lines (all `not met`)

Text as the two Markdown reports print it; the figures equal the `lines` objects of the two JSON files.

1. `prior_informative`: **not met** — catalogue (kind not identity) 4 of 19 confirmed, Wilson 95 %
   [0.085, 0.433]; control_other 15 of 92 confirmed, Wilson 95 % [0.101, 0.252]. Shown, not read by the line:
   catalogue identity 2 of 2 confirmed; control_reverse 5 of 19 confirmed.
2. `humidity_link_stable`: **not met** — 0 of 2 confirmed links touching a relative_humidity node are
   non-identity, powered and stable on the test weeks (non-identity 1, powered 0) (no non-identity humidity link
   is powered at k).
3. `separates_humidity_episodes`: **not met** — true 0 of 8 broken, Wilson 95 % [0.000, 0.324]; false 0 of 136
   broken, Wilson 95 % [0.000, 0.027]; unclear 0 of 11 broken (shown, not read).
4. `budget`: **not met** — episodes per clean test week median 0.000 (<= 1.000), p90 0.000 (<= 3.000), max 0
   over 12 weeks; k —, links powered at k 0 of 4, channels with a powered link 0 of 6 (the graph is unusable
   (no_powered_link_at_k)).

Reading note for line 4: the median and p90 are inside the budget only because the graph raised nothing at all.
The tool reads the line as not met because the graph is unusable, and that is the reading recorded here.

### 14.4 Not testable (M3), k and power

- The one `relative_humidity` channel is `humidity`. Share of not-testable windows on the clean test weeks:
  **1.000** of 24192 windows, reason `no_powered_link` 1.000 (driver_still 0.000, coverage 0.000, broken 0.000).
  Calibration weeks: 1.000 of 26208, the same reason.
- The same holds for all six scored channels (`humidity`, `light`, `measured_hd`, `measured_leeward_vent_2`,
  `measured_plant_temp`, `temperature`): 1.000 not testable, `no_powered_link`, on both splits.
- k: none (null). Usable: **no**, reason `no_powered_link_at_k`. First k on both checks 3.0 (all weeks 3.0,
  forward 2.5). Links powered at k: 0 of 4 voting links. Channels with a powered link: 0 of 6.
- Powered links per grid value: k 2.0: 3; k 2.5: 2; k 3.0 to 12.0: 0 each.
- Per link (gain windows against the minimum of 288):

| driver | response | relation id | state | power reason | gain windows | test weeks: driver_still | test weeks: coverage |
|---|---|---|---|---|---|---|---|
| humidity | measured_hd | rh_defines_deficit | identity_excluded | — | 0 | 0.000 | 0.000 |
| temperature | measured_hd | air_temperature_raises_deficit | identity_excluded | — | 0 | 0.000 | 0.000 |
| light | measured_plant_temp | radiation_heats_canopy | unpowered | graph_has_no_k | 1033 | 0.547 | 0.425 |
| light | temperature | radiation_heats_air | unpowered | graph_has_no_k | 918 | 0.546 | 0.425 |
| measured_leeward_vent_2 | humidity | vent_lowers_rh | unpowered | graph_has_no_k | 957 | 0.967 | 0.000 |
| temperature | measured_plant_temp | canopy_follows_air | unpowered | graph_has_no_k | 9855 | 0.674 | 0.000 |

  The only non-identity link into `humidity` has the vent as its driver, and the vent was still in 0.967 of the
  test-week windows (0.931 on calibration weeks).
- Nodes without a confirmed link (not scored): `calculated_heating_temp`, `measured_pipe_1_temp`,
  `measured_pipe_2_temp`, `measured_screen_1`, `outdoor_temp`, `wind_speed`.
- Graph episodes on the clean frame: 0 over 12 test weeks, 0 over 13 calibration weeks.

### 14.5 The graph (M1, M2)

| source | hypotheses | confirmed | rejected | untestable | wrong_sign | below_null | weak | unstable | confirmed and stable on test weeks |
|---|---|---|---|---|---|---|---|---|---|
| catalogue | 21 | 6 | 15 | 0 | 3 | 5 | 6 | 1 | 6 of 6 |
| control (all) | 111 | 20 | 91 | 0 | 0 | 34 | 55 | 2 | 8 of 20 |
| control_reverse | 19 | 5 | 14 | 0 | 0 | 8 | 6 | 0 | — |
| control_other | 92 | 15 | 77 | 0 | 0 | 26 | 49 | 2 | — |

The six confirmed catalogue links (18 of the 26 entries gave at least one hypothesis at this site):

| driver | response | relation id | kind | lag (min) | r | sign share | margin over null |
|---|---|---|---|---|---|---|---|
| humidity | measured_hd | rh_defines_deficit | identity | 0 | -0.910 | 1.000 | 0.569 |
| temperature | measured_hd | air_temperature_raises_deficit | identity | 5 | 0.478 | 1.000 | 0.271 |
| temperature | measured_plant_temp | canopy_follows_air | physical | 0 | 0.769 | 1.000 | 0.522 |
| light | temperature | radiation_heats_air | physical | 0 | 0.436 | 0.846 | 0.210 |
| light | measured_plant_temp | radiation_heats_canopy | physical | 0 | 0.410 | 0.846 | 0.207 |
| measured_leeward_vent_2 | humidity | vent_lowers_rh | physical | 10 | -0.337 | 0.846 | 0.148 |

Rejected, as asked for in the `RG-8` report list:

- `wind_cools_air` (`wind_speed` → `temperature`): the wind channel is a node with quantity `wind_speed`
  (`RG-0`), the entry gave one hypothesis, and it was **rejected, `below_null`** (lag 60 min, r -0.107, sign
  share 0.692, margin -0.015).
- The contradicting pair: `vent_cools_air` was rejected `wrong_sign` (r 0.404 at lag 0, sign share 1.000);
  `air_temperature_opens_vent` was rejected `weak` (r 0.278). Neither was confirmed.
- `rh_defines_deficit` reads r -0.910 at lag 0 and is confirmed as `identity`; identity links do not vote.
- `pipe_heats_air`, `pipe_dries_air`, `heating_setpoint_drives_pipe`, `heating_setpoint_lifts_air`,
  `outdoor_drives_indoor_temperature`, `air_temperature_lowers_rh`, `radiation_moves_screen`,
  `screen_shades_canopy` and `screen_keeps_heat_at_night` were all rejected; the reasons per hypothesis are in
  `relation_graph.md`.

### 14.6 The humidity episodes (M5)

`stuck_tolerant` episodes on `humidity`, arm `full`, from
`tests/research/results/real_data_recheck_deficit_min_duration.json` (commit
`e250d1672b0eaf0d7967bc0ceaf3760605edec20`):

| verdict | broken | holds | not_testable: driver_still | not_testable: coverage | not_testable: no_powered_link | total |
|---|---|---|---|---|---|---|
| true | 0 | 0 | 0 | 0 | 8 | 8 |
| false | 0 | 0 | 0 | 0 | 136 | 136 |
| unclear | 0 | 0 | 0 | 0 | 11 | 11 |

All 155 episodes read `not_testable`, reason `no_powered_link`, with 0 testable windows each.

### 14.7 Injected faults (M4)

The graph found **0 of 24** events in every one of the 22 family variants on the test weeks, and 0 of 26 in
every one on the calibration weeks (Wilson 95 % [0.000, 0.138] and [0.000, 0.129]). Its clean coincidence is
0 of 24 and 0 of 26 as well: it raised nothing anywhere. The rules' and RR-8's figures on the same events are in
`relation_graph_breaks.md`; for example, on the test weeks the rules found 16 to 21 of 24 of the 24-hour
`humidity_stuck` variants.

### 14.8 Markdown against JSON

Compared by the architect: the four lines, the k and power block, the catalogue block, the run meta. No
difference was found beyond the rounding to three decimals in the Markdown. The per-hypothesis rows, the episode
rows and the M4 table were read from the Markdown reports and were not compared cell by cell with the JSON;
`check_report` (run in `RG-8`) recomputes the lines from the JSON. The architect could not run it in this
session.

### 14.9 What may be claimed, and what may not

May be claimed:

- With the rules fixed in §5 and §6 before any run, on this one site, one vendor and one year, the relation
  graph could not judge any of the 155 `stuck_tolerant` humidity episodes: not one window was testable.
- The graph was unusable: no link was powered at any k that passed both calibration checks.
- The catalogue's non-identity entries were not confirmed more often than arbitrary channel pairs (4 of 19
  against 15 of 92; the intervals overlap). Six catalogue links were confirmed, and all six held on the test
  weeks.
- The graph detected none of the injected faults.

May not be claimed:

- That the 136 false episodes are false, or that the 8 true ones are true, by this method. It said nothing
  about either group. The verdicts stay what they were: the rules of REAL-1, not ground truth.
- That relations between sensors are useless for this problem. A more sensitive method, other fixed levels or
  more data (a second site, more weeks with moving drivers) were not measured. This result is about this
  method with these typed levels.
- That the catalogue is wrong, or right. It is still unreviewed; a lag range that is too narrow rejects a true
  link as `weak` or `below_null` (§12). 4 of 19 is also a small sample.
- That the "budget" was kept. Zero episodes from a graph that cannot raise one is not a kept budget.
- Anything about the LLM as a source of hypotheses. It was never called.

### 14.10 What stays, what does not happen

- `RG-9` is not run. It stays `todo` in `.agents/tasks.json` with a note that says do not dispatch. Eugene's yes
  of 2026-12-14 to the data leaving (§13 answer 1) is not used; a later run needs a new go.
- The catalogue stays `adr-064.1`, UNVERIFIED. No agronomist review is asked for now. The review sheet and
  §3.1 stay as a record, as do §9 and §9.1.
- The relation modules under `src/models/site_detection/` (`relation_catalogue`, `relation_validation`,
  `relation_breaks`) and `src/api/services/llm/relations.py` have no caller in `src/` outside themselves
  (checked by search on the branch on 2026-12-15). `LLM_RELATIONS_ENABLED` stays false. Whether this code is
  merged, kept on its branch or removed is not decided here.
- `RG-0` (the wind channel's quantity) is a product data change that is independent of this outcome. This
  record does not undo it.
- Alerting is unchanged. `SITE_DETECTOR_ALERTING_FORCE_OFF` stays as it is (BACKLOG-36).
- `PR-19` (ADR-033) was held until `RG-8` (§13 answer 7). `RG-8` has run; whether `PR-19` starts is Eugene's
  separate decision and is not taken here.

### 14.11 What to try next for the 136 false humidity episodes (for Eugene to choose later; no tasks)

Each line is an option, not a plan. None is measured.

1. **Read the same graph with the power band separated from k.** k does two jobs (§17.1); at k 2.0 three links
   were powered, at 3.0 none. Cheap, but it is a rule changed after the numbers, so it is an in-sample result.
   And the vent was still in 0.967 of the test windows, so most episodes may stay not testable anyway.
2. **Ask whether `measured_hd` is measured or calculated from the humidity sensor.** It follows humidity with
   r -0.910. If it is an independent measurement, "humidity flat while the deficit moves" is a check that needs
   no moving driver. If it is calculated, it adds nothing. One question to the vendor or an agronomist.
3. **Get a person's verdict on a sample of the 136.** The true and false labels are rule-made. The review queue
   and `episode_verdicts` exist (ADR-040). This also answers ADR-061 §9 Q3 (where the `inside` episodes rest).
4. **Compare a flat run with what is usual for this house at that hour.** By their UTC onset times many of the
   episodes start at night or early morning (not counted here), when the climate control may hold humidity flat. A per-site profile of flat-run length by
   hour, from clean weeks, could mark those as normal. A new detector rule, so it needs its own plan and gate.
5. **Leave it: keep `stuck_tolerant` silent on relative humidity.** Alerting is off today. Long humidity stuck
   faults are found by the rules (§14.7). The cost is the 8 true episodes of 2.0 to 3.92 hours (ADR-061 §11),
   which would stay unseen. A minimum duration cannot separate them (ADR-061 §11).

## 15. Check against the repository's research and documents (2026-12-14)

What was read is listed in §0. Two things limit this check and are stated first:

- **The repository holds no agronomy source.** `knowledge/AI_Models_for_Greenhouse_Detection.md` is about image
  models for pests and diseases and says nothing on sensor relations. The relstudy and trh reports that ADR-016
  rests on are not in the repository. What the documents do hold: which relations earlier work found usable at
  tenant_1 (ADR-016 §4.2), the physics the existing rules encode (`docs/ANOMALY_CATALOG.md`), and the measured
  outcome of the first relation layer (ADR-029 §10, ADR-033).
- **"Supported" below means: a project document states or encodes the same direction.** It does not mean an
  agronomist agreed. §3.1 stands whatever this section says.

### 15.1 The four lines of §7

| Line | Verdict | Why it is a sensible read, with the source |
|---|---|---|
| 1 `prior_informative` | **Changed** | The form is the project's own: "a recall near its coincidence is not a detection", both shown with a Wilson 95 % interval (ADR-029 §3.2, from ADR-016 A.1), and the stop rule compares a lower bound with an upper bound (ADR-029 §10.1 line 2). The shared daily cycle as the thing to rule out is ADR-041 §4's finding. Two faults in the first wording: (a) the control held the reverse of every catalogue pair, and a rank correlation at lag 0 is the same in both directions, so true links would have been counted on the control's side; (b) `identity` hypotheses confirm by calculation and say nothing about the prior (§3; ADR-033 §1). Now: non-identity catalogue hypotheses against `control_other`; the rest is shown, not read |
| 2 `humidity_link_stable` | Stands | Humidity is the one target where the relation layer passed (ADR-029 §10.3, ADR-033 §0). The test weeks are a later season on purpose: "a relation that only holds in the season it was learned in is not usable" (ADR-029 §2.5), and the alert rate did rise with the season (ADR-029 §9A.2). Excluding identity links follows ADR-029 §2.1 and ADR-033 §1: a calculated deficit carries the humidity probe inside it |
| 3 `separates_humidity_episodes` | Stands | It reads the open problem itself: 8 true, 136 false, 11 unclear `stuck_tolerant` humidity episodes that neither rule of ADR-061 reaches (ADR-061 §11.1, §11.3). REAL-1's "true" means "flat against the same hours on other days" (ADR-047 D4, S6), which is what "the driver moved and the response did not" should agree with. A lower bound against an upper bound is the ADR-029 form. Two things to keep in mind when reading it: a "true" episode can be a whole-site outage (ADR-047 D4, S6 note), in which the drivers are flat too and the status is `not_testable`; and 180 of 258 false moisture episodes were "a controlled rest" (ADR-061 §1, rule S3), which reads `broken` when the temperature moved (§12) |
| 4 `budget` | Stands | Word for word ADR-016 §4.4: "per detector and per site: median ≤ 1 and p90 ≤ 3 episodes per clean week", the same constants the site detectors use (`src/config.py:3011-3012`). Counting in total over all channels is how ADR-029 §9A.5 counted, and reading the later test weeks is ADR-016 §5.2 item 3. It is stricter here than for ADR-029, because weather and actuator channels are nodes too (ADR-029 §2.1 never targeted them) |

The arithmetic under the lines in §7 was recomputed by hand and is right (8 of 8: 0.68; 6 of 8: 0.41). For line 1
with about 18 non-identity hypotheses, as reading arithmetic and **not a target**: 18 of 18 confirmed gives a
lower bound of about 0.82, 11 of 18 about 0.39. With `RG-0` the reading of §15.3 gives 19 such hypotheses: 19 of
19 about 0.83, 11 of 19 about 0.36 (same formula, by hand; still not a target).

Not changed, and why: the typed levels of §5 and §6 (0.3, 80 %, factor 2, 120 minutes, 7 days). No document in
the repository gives a value for any of them; the only related numbers are ADR-029's input lags (5 to 60 min,
§2.2) and its windows (1 h to 12 h, §9A.5), which were chosen for another method. They stay typed and fixed (§12).

### 15.2 The 26 catalogue entries

Numbers are the review sheet's. "Sign" names the document that states or encodes the direction. **No document
gives a lag for any entry**, and none gives the day or night condition except where noted; these columns are
therefore not repeated per row.

| # | Entry | Sign supported by | Finding |
|---|---|---|---|
| 1 | `radiation_heats_air` | `ANOMALY_CATALOG.md` over-heating: solar radiation explains an excess temperature; ADR-029 §0 example 1 | Supported |
| 2 | `radiation_heats_canopy` | none | **No support** |
| 3 | `outdoor_drives_indoor_temperature` | `ANOMALY_CATALOG.md` over-heating: outdoor temperature explains an excess; ADR-055 §4 | Supported |
| 4 | `canopy_follows_air` | ADR-016 §4.2: "the only relationship tight enough"; the `pair_air_canopy` detector (ADR-048 D3) | Supported. ADR-048 D3: the gap has a sun-driven shape by day |
| 5 | `pipe_heats_air` | ADR-016 §4.2 heating circuit; `ANOMALY_CATALOG.md` under-heating | Supported. ADR-055 §4 says a pipe rests "when heating is not demanded", which is not the same as "by day": the condition `night` is a stand-in. Control can reverse the observed sign (§12) |
| 6 | `heating_setpoint_drives_pipe` | ADR-016 §4.2 ("+ setpoint") | Supported in existence; the setpoint is an air-temperature setpoint, so the pipe follows its distance from the air, not the setpoint alone |
| 7 | `heating_setpoint_lifts_air` | `ANOMALY_CATALOG.md` under-heating (air below the setpoint is the fault) | Supported. Acts through the pipe (entries 6 and 5): against the catalogue's own "direct links only" rule; kept as a control link, flagged for the reviewer. `night`: no source |
| 8 | `air_temperature_lowers_rh` | `ANOMALY_CATALOG.md` upload section: "air temperature drops and RH rises together in a way the Tetens equation predicts"; §7 | Supported. Does not hold at saturation (ADR-048 D5, ADR-061 D1; §12) |
| 9 | `air_temperature_raises_deficit` | `ANOMALY_CATALOG.md` §8 (Tetens formula) | Supported, **and its kind is changed to `identity`**. The deficit is "a function of T and RH" (ADR-033 §1); at tenant_1 it "is derived from temperature and RH" (`knowledge/claude/anomaly-refactor-handover-2026-11-15.md:53`). As `physical` this link would have vouched for a stuck temperature probe, the mistake ADR-029 §2.1 describes for humidity |
| 10 | `rh_defines_deficit` | same | Supported, identity |
| 11 | `pipe_dries_air` | `ANOMALY_CATALOG.md` dehumidification failure: "check minimum-pipe temperature" | Supported weakly. Acts mostly through air temperature (entries 5 and 8): against "direct links only"; flagged. `night`: no source |
| 12 | `outdoor_rh_drives_indoor_rh` | none | **No support.** ADR-016 measures unexplained moisture change in g/m³ (§4.2), not in relative humidity |
| 13 | `vent_lowers_rh` | ADR-016 §4.2 "T/RH vs vent"; `ANOMALY_CATALOG.md` ("vent position") | Supported in existence. ADR-016 §4.2: the vent "adds only a few picks": expect a weak link |
| 14 | `vent_cools_air` | `ANOMALY_CATALOG.md` over-heating: "vents stuck closed" | Supported |
| 15 | `air_temperature_opens_vent` | only loosely (`ANOMALY_CATALOG.md` noise rule: vents are open in strong daylight) | **No direct support** |
| 16 | `ventilation_setpoint_closes_vent` | none for the direction | **No support** |
| 17 | `rain_closes_vent` | none | **No support** |
| 18 | `wind_cools_air` | none | **No support** |
| 19 | `vent_lowers_co2` | `ANOMALY_CATALOG.md` band rules: high CO2 means "ventilation failure" | **Tension.** The same document (`:633-643`): outdoor CO2 is about 420 ppm and a house without enrichment stays at or below it. The architect's inference, not the document's: where the crop has drawn CO2 below the outdoor level, venting raises it. The sign depends on enrichment; `either` is the candidate change for the reviewer |
| 20 | `screen_keeps_heat_at_night` | none | **No support** |
| 21 | `screen_shades_canopy` | none | **Tension.** `ANOMALY_CATALOG.md` over-heating names "screens stuck shut" as a cause of too-warm air: a closed screen by day can warm as well as shade, depending on the screen |
| 22 | `radiation_moves_screen` | none; sign `either` | No support needed for a sign; existence unsupported |
| 23 | `outdoor_light_drives_indoor_light` | none | **No support** (plain optics) |
| 24 | `screen_dims_indoor_light` | none | **No support** (plain optics) |
| 25 | `radiation_lowers_co2` | none | **No support.** With dosing by day the sign can turn |
| 26 | `co2_setpoint_lifts_co2` | ADR-016 §4.2 names "CO2 vs dosing state", not the setpoint | Partial |

Summary: direction supported for 12 entries (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14); tension with a document
for 2 (19, 21); no support for 12 (2, 12, 15, 16, 17, 18, 20, 22, 23, 24, 25, 26). **No entry is contradicted
outright.** One entry was changed (9, its kind). The others are built as written and carry their finding as a
question on the review sheet: changing a sign or a lag is the reviewer's decision (§3.1), not the architect's.

Links the documents name and the catalogue does not have (candidates on the review sheet, **not added**):

- redundancy, which ADR-016 §4.2 calls the thing tier 2 earns its place by: two probes of one quantity in one
  compartment (two air temperatures, two humidities);
- CO2 against dosing state, and humidity against a humidifier or fogging (ADR-016 §4.2). The vocabulary has no
  such quantity, so they would be reserved like irrigation;
- `relative_humidity_setpoint` is in the vocabulary (`channel_vocabulary.py:37`) and in no entry;
- the control direction "colder air, hotter pipe" (the counterpart of entry 5, as 15 is of 14).

### 15.3 What tenant_1 can test (by reading, not run)

From the interim role map (`channel_roles.py:65-128`) and the Connext header
(`tests/fixtures/native_july_clearsky.csv:1`), twelve channels become nodes. `RG-1`'s report measures the real
counts; the figures here are the architect's reading of 2026-12-14 and **not a target**.

The figures below are **with `RG-0`** (third pass, 2026-12-14); the figure without it is given beside each one
that changed.

- **18 entries bind, giving 21 hypotheses** (the two pipes double entries 5, 6 and 11): 1, 2, 3, 4, 5, 6, 7, 8,
  9, 10, 11, 13, 14, 15, 18, 20, 21, 22. Two of the 21 are identity, so line 1 reads 19. (Without `RG-0`: 17
  entries, 20 hypotheses, line 1 reads 18.) Entry 18 binds only if the wind channel's inventory status on the
  real file is usable; `RG-8` reports it.
- **8 entries cannot bind:** 12 (no outdoor humidity), 16 (no ventilation setpoint), 19, 25, 26 (no CO2:
  ADR-016 §5.1, "there is no real file with CO2"), 23, 24 (no indoor light), and 17 (rain). (Without `RG-0`:
  nine, with 18.)
- **Entries 17 and 18 failed to bind because of the inventory, not the greenhouse.** The file has a rain and a
  wind column. Rain is dropped at parse (`src/vendors/csv_adapter.py:358`, `_NON_DATA_PATTERNS` holds `rain`).
  Wind gets the role `exogenous_weather` and **no quantity** (`channel_roles.py:170-171`; ADR-041 §7: "the
  truth quantity of `wind_speed` is null"), and an entry binds by role and quantity. The spike's own role table
  did hold both (`tenant_1_s_roles.json:17`, `:19`).
  **Decided 2026-12-14 (Eugene, third pass): wind gets its quantity, task `RG-0`, §15.3.1. Rain stays dropped at
  parse:** keeping it is a parse change that puts a new channel into every Connext site's stored rows and
  inventory, for an entry (17) without support; it is not planned and entry 17 stays untestable.
- Of 132 ordered pairs of twelve nodes, 21 are catalogue pairs, 19 are their reverses (`control_reverse`; the
  vent and air temperature pair is a catalogue pair in both directions) and 92 are `control_other`. (Without
  `RG-0`: 20, 18 and 94. The node count does not change: the wind channel was a node already, by its role.)
- Of the 12 unsupported entries, 7 are among those that cannot be tested here. The measurement can speak on the
  unsupported entries 2, 15, 18, 20 and 22 only. (Without `RG-0`: 8, and not on 18.)

#### 15.3.1 `RG-0`: the wind channel gets its quantity (third pass, 2026-12-14)

**Decision.** One row is added to `INTERIM_ROLE_MAP` (`src/vendors/channel_roles.py:65-74`, backend-engineer):
the exact key `wind_speed` → role `exogenous_weather`, quantity `wind_speed`, unit none, location `meteo`. The
role and the location are what the weather branch gives this key today (`channel_roles.py:170-171`); the unit
stays none. Only the quantity changes, from null to `wind_speed`.

| Option | For | Against | Choice |
|---|---|---|---|
| An exact key in `INTERIM_ROLE_MAP`, quantity only (chosen) | One data row. The exact table is read first (`channel_roles.py:162-163`), so no other key can reach it. The same form ADR-038 §2 chose for `light`. The descriptor is valid in the vocabulary as it stands (`channel_vocabulary.py:83`) | A wind column whose cleaned key is spelled otherwise (`wind`, `windspeed`) still has no quantity. Acceptable: the interim map is the Connext map, and P1a replaces it | **yes** |
| The same row with unit `m/s` | The Connext header says `Wind Speed (m/s)` | The cleaned key does not carry the header's unit; a file in km/h (the vocabulary allows both, `channel_vocabulary.py:112`) would be declared wrong. ADR-038 §2 left `light` without a unit for this reason. The catalogue binds by role and quantity and needs no unit. It would be a second changed field | no |
| A rule in the weather branch: every key that holds `wind` gets the quantity | Covers other spellings | A substring rule: `wind_direction` or a gust channel would be declared a speed. `measured_windward_vent_<N>` is safe only because its pattern is read first (`channel_roles.py:153-157`) | no |
| An alias tuple in `src/config.py`, like the outdoor temperature (ADR-035 §2) | The pattern for names with several spellings | A second owner (ml-engineer) and a second task for one key; no second spelling is known | no |
| Let the catalogue bind an entry by role alone when the quantity is null | No change in `src/vendors/` | Every weather channel without a quantity would become a wind driver. Against D1: "keyed by role and quantity" | no |
| Do nothing (the state before the third pass) | No product change at all | Entry 18 stays untestable though the site measures wind | no (Eugene, 2026-12-14) |

**What was checked, by reading (no command was run).**

1. **No role, unit or location of another channel changes, and no other quantity.** The row is an exact key;
   `declare_interim` looks a key up in the exact table before any other branch, and no existing row, pattern or
   alias tuple is edited. The key `wind_speed` itself keeps its role and location (the row repeats what the
   weather branch returned) and its unit (none). Other wind-named keys keep the weather branch and no quantity.
   `RG-0` shows it on its diff (no existing line of the module removed; the tests that pin the other channels
   unchanged) and with a test for other wind-named keys.
2. **`pair_air_canopy` is unchanged.** It plans from the indoor channels of quantity `air_temperature` and
   `canopy_temperature` only (`pair_checks.py:396`, `_plan_by_location` → `by_quantity(bindings, ROLE_INDOOR, q)`
   at `:160`); its context signature reads the day window and the season map (`pair_checks.py:398-403`). The
   wind channel has role `exogenous_weather` and enters neither.
3. **The other detector bindings are unchanged.** `pair_psychrometric` and `pair_redundant` read indoor channels
   only (`pair_checks.py:160`, `:503-505`). `stuck_tolerant` scores roles `indoor_sensor` and `heating_circuit`
   (`selection.py:21-23`, `src/config.py:3019`); its context channels are the first light channel (quantity in
   `SITE_CONTEXT_LIGHT_QUANTITIES`) and, for a pipe, the channels of three fixed role and quantity pairs
   (`stuck_tolerant.py:846-868`; `src/config.py:3154`, `:3188-3198`), none of which is `wind_speed`; its limit,
   heating and duration rules are keyed by quantities that are not `wind_speed` (`src/config.py:3149-3183`), and
   its context signature is built from the bound and the context channels only (`stuck_tolerant.py:873-889`).
   So no plan, no stored parameter and no signature changes, and nothing is recalibrated because of `RG-0`. In
   the binding list the wind channel's quantity changes from an empty string to `wind_speed`
   (`site_detection_runner.py:186`); no code compares it. `RG-0` adds a test that runs every registered
   detector's `plan` with and without the quantity. The legacy upload stages and the live tick pick channels by
   name (ADR-041 §6 item 4) through helpers `RG-0` does not edit.
4. **The inventory.** `classify` reads the role and the metrics, never the quantity (`site_inventory.py:307-327`),
   so no status changes. The daily-cycle references are `global_radiation` and weather `air_temperature`
   (`site_inventory.py:56-59`). A stored adapter-declared row is rewritten at the site's next refresh
   (`site_inventory.py:425-432`, `:604`); an operator-declared row keeps the operator's descriptor. **No
   migration, no backfill.** Until a site's next upload or daily run, its wind row keeps a null quantity.
5. **The F2 vocabulary prompt is not affected.** `F2_SYSTEM_PROMPT` is rendered at import from `ROLES`,
   `QUANTITIES`, `ROLE_QUANTITIES`, `QUANTITY_UNITS` and `LOCATION_PATTERN` (`f2.py:79-128`). `RG-0` edits none
   of them (`ROLES` is in `channel_roles.py` and is not touched), so the prompt text and `PROMPT_VERSION` stay
   byte for byte; `RG-0`'s acceptance compares a hash before and after. What does change is **data in the user
   message**: when the wind channel is a context item of an F2 run, it carries quantity `wind_speed` instead of
   null (`f2_evidence.py:108-111`). The F1 inventory item of the wind channel changes in the same way
   (`evidence.py:235`); the F1 validator already counts wind speed as measured through the key
   (`f1.py:168-181`), so no F1 verdict changes. The coverage page shows the quantity.
6. **ADR-041 §7: no conflict with a decision; one sentence is superseded.** §7 fixes the ground truth of the F2
   accuracy eval as "`declare_interim` for each key" and then notes: "The truth `quantity` of `wind_speed` is
   null, so it counts for role only." The first half is the decision and stands. The second half describes what
   the map returned on that day; after `RG-0` the same rule gives the truth quantity `wind_speed`, so a later
   eval run scores the wind channel for quantity as well as role, and its quantity counts are not comparable
   with a run made before `RG-0` (one more scored target per variant). No eval run is planned by this ADR and no
   committed eval result is edited. `tests/research/f2_mapping/test_f2_harness.py:146` and `:174` pin the old
   reading and are in `RG-0`'s scope. ADR-041 §3.1 already lists `wind_speed` as a quantity of
   `exogenous_weather` and its test asks that every interim descriptor be valid in the vocabulary, which the new
   row is. ADR-041 §8 forbids **F2 tasks** to edit `channel_roles.py` (the noise-fix thread and `PR-23` were
   editing it then); `RG-0` is not an F2 task. ADR-041 §7 carries a dated note that points here.
7. **Tests that pin the old value** (all in `RG-0`'s `files_scope`): `tests/vendors/test_channel_roles.py:178-180`;
   `tests/api/test_connext_roles_f1_e2e.py:79` (through the production upload); `tests/vendors/test_connext_headers.py:205-206`,
   `:234-235` (wind moves from the known differences with the spike's S-roles table to the agreeing keys; rain,
   the deficit and the outdoor temperature stay differences); `tests/research/f2_mapping/test_f2_harness.py:146`,
   `:156`, `:174`. Not edited: `tests/research/relation/tables/tenant_1_s_interim.json`, which holds a null wind
   quantity as the frozen input of the ADR-029 spike (it also holds a null outdoor-temperature quantity, older
   than ADR-035) and is compared with nothing in the product. If another test fails because of the quantity, the
   worker stops and reports it; the architect found none by Grep.

**Consequences.** One more hypothesis and one fewer `control_other` pair at tenant_1 (above); the multiplicity
note of §12 moves by one. Entry 18 has no support in the project's documents (§15.2) and the review sheet asks
whether it holds only with open vents or colder air outside: being testable does not make it likely, and
whatever status `RG-8` reads is a result. The wind row's quantity is visible to operators on the coverage page
once the site's inventory is refreshed.

## 16. Amendment after the code review of `RG-2` (fourth pass, 2026-12-14)

The code review of `RG-2` (`docs/review/agent-RG-2.md`, PASS WITH NOTES) found no defect against the task's
spec and one fault in this ADR's own wording (N1), plus two smaller spec points (N2, N3) and three code notes
(N4 to N6). Eugene asked the architect to decide them and to mark what an agronomist should check, because he
cannot judge the agronomy details.

**These changes are not tuning.** No run on real data has been made: `RG-8` is `todo`, and the review's findings
come from reading the code and from a simulated site. §5 is therefore still fixed before the measurement. After
`RG-8` has run, a change of the same kind would be an in-sample decision (§12).

### 16.0 What was read, what was not run

Read on 2026-12-14 in the main checkout (branch `claude/rg-0-rg-1`, `.git/HEAD`): `docs/review/agent-RG-2.md`;
`tasks/done/worker-RG-2.json`, `verifier-RG-2.json`; in the worktree `.claude/worktrees/RG-2` (branch
`agent/RG-2`): `src/models/site_detection/relation_validation.py` (all), the constants of `src/config.py:2996-3227`
(by Grep), `tests/models/test_site_detection_relation_validation.py:60-184`, `:336-399` and its test names;
`src/models/site_detection/stuck_tolerant.py:100-187`, `:398-426`, `:625-684`, `:830-889` (the same lines in the
main checkout and in the worktree, checked by Grep); `selection.py`, `site_context.py:1-40`; ADR-048 D5 (`:178-216`);
`src/api/services/site_inventory.py:723-734`, `site_detection_runner.py:176-192`;
`tests/models/test_site_detection_stuck_limit_rest.py:30-164`; every use of `SITE_CONTEXT_DARK_QUANTILE` under
`src/` and of `_noise_floor` and `dark_level` under `tests/` (by Grep); `scripts/agents/dispatch.sh:80-300`,
`tasktool.py`, `record-run.py` (state changes, by Grep).

Not run: any command (the architect has no shell). The arithmetic below is done by hand.

### 16.1 N1: "dark" is the ADR-048 D5 definition, computed by one shared helper

**The fault.** §5.2 said "the `SITE_CONTEXT_DARK_QUANTILE` quantile" and stopped there. By construction about
10 % of the samples lie at or below a 10 % quantile, unless many are tied at one value. 10 % of a week is 16.8
hours, below the 24 hours a week that §5.3 needs. On a light channel whose night readings are not all one value
(a pyranometer with small positive and negative offsets, a PAR sensor with jitter) every week would have dropped
out, every `night` hypothesis would have read `untestable / too_few_weeks` (four catalogue entries: 5, 7, 11,
20), and most of the night would have been counted as day (the ten `day` entries of the table in §3; the
review counted nine). The simulated site of `RG-2` could not
show it: its night light is exactly 0, so half of the samples tie at the quantile.

**Decision.** "Dark" is what the constant's own comment says (`src/config.py:3155-3156`) and what
`stuck_tolerant` computes (`stuck_tolerant.py:676-680`, ADR-048 D5):

    dark level = quantile(finite samples of the clean weeks, SITE_CONTEXT_DARK_QUANTILE)
                 + max(robust std of the first differences, smallest non-zero step)

with the first differences taken inside each week and pooled (`stuck_tolerant.py:398-413`). For the relation
graph the clean weeks are the calibration weeks. Day = above the level; night = at or below it.

**One helper, not two copies.** The ownership table gives `src/models/` to ml-engineer, so `stuck_tolerant.py`
and the relation modules have the same owner and one task may edit both. The helper is a new small module,
`src/models/site_detection/light_level.py`, with two pure functions on arrays (one array per week, finite
samples in time order): `noise_floor(samples)` and `dark_level(samples)`. `stuck_tolerant._noise_floor` keeps
its name and signature and calls the first; `stuck_tolerant._limit_rest` calls the second;
`relation_validation.dark_level_of` calls the second. After the change `SITE_CONTEXT_DARK_QUANTILE` is read in
exactly one place.

| Option | For | Against | Choice |
|---|---|---|---|
| A new module that both `stuck_tolerant` and `relation_validation` import (chosen) | One definition of "dark" per site by construction; neither module imports the other, so stage 2 (a relation label inside `stuck_tolerant`, §9) cannot create an import cycle | Edits a detector file that runs in shadow today (two call sites). Guarded by: the stuck tests unedited and green, a params comparison base against branch, a test that calibrates `stuck_tolerant` and compares its stored dark level with the relation code's | **yes** |
| `relation_validation` imports the function from `stuck_tolerant.py` | Smaller diff in the detector | The validation library would depend on a detector module; a cycle as soon as `stuck_tolerant` reads a relation status | no |
| A copy in `relation_validation.py`, pinned by a test against `stuck_tolerant` | No edit of the detector file | Two definitions that a test must keep equal; the review counts this as the duplication it warns about. It was the fallback if the owners had differed; they do not | no |
| Keep the quantile alone and record the limit (the review's option b) | No code change | The measurement could report four entries as untestable and dilute nine for a reason that has nothing to do with the greenhouse; two meanings of "dark" for one site | no |
| Lower the 24 hours of §5.3 | Night weeks would count | Changes a pre-registered level to hide a definition fault; ten per cent of a week is still the wrong night | no |

**Why the noise floor is enough**, as arithmetic by hand and **not a target**: if the night readings are white
noise with standard deviation σ around zero and the night is half of the samples, the 10 % quantile sits near
−0.84 σ; the robust standard deviation of the first differences is at least about 1.4 σ (more when the daytime
differences enter the median); the dark level is then at least about +0.57 σ, and at least about 70 % of the
night samples lie at or below it. That is about 59 hours of a week against the 24 that are needed. `RG-2` must
show it with a test on a light whose night is noisy, with a positive control (the quantile alone leaves less
than 24 hours of night in a week).

**What does not change in `stuck_tolerant`.** The plan (`:836-869`), the context signature (`:873-889`, built
without the dark level), the stored params and every episode: the same numbers by the same arithmetic. The
existing stuck tests are not edited. No recalibration follows, because no signature changes.

**Limits of the definition** (they hold for `stuck_tolerant` too):

- The level is learned from the weeks it is given. The relation graph uses the calibration weeks of the study;
  the product detector uses the site's clean weeks. Same definition, not necessarily the same number.
- Where the daytime first differences dominate (long summer days, fast clouds), the noise floor is a daylight
  quantity, and dusk and dawn up to that level count as night.
- A set of weeks with less than about 10 % dark samples (far north in summer) gives a dark level inside
  daylight. No such site exists in the project.

### 16.2 N3: which light channel

**Rule** (stated once, used by `relation_validation.light_key_of`):

1. Candidates: the usable bindings (`SITE_DETECTOR_USABLE_STATUSES`) whose quantity is in
   `SITE_CONTEXT_LIGHT_QUANTITIES`. A channel key is never read to decide.
2. A candidate with role `exogenous_weather` (the outdoor sensor) goes before every other candidate.
3. Inside each group: ascending `channel_key`. This is the order `stuck_tolerant` reads, because it takes the
   first light binding of the inventory (`stuck_tolerant.py:846`, `:854`) and the inventory is listed by
   `channel_key` (`site_inventory.py:732`). The relation code sorts by itself, so the result does not depend on
   the order a caller passes.
4. No candidate: no light channel; `day` and `night` hypotheses are tested as `always` and flagged
   `condition_unavailable` (unchanged).

So on a site with one light channel, or whose first light channel by key is the outdoor one, the relation graph
and `stuck_tolerant` use the same channel. tenant_1 has one (`light`, outdoor `global_radiation`; no indoor
light, §15.3). They differ only where an indoor light channel sorts before an outdoor one: the relation graph
then takes the outdoor one, `stuck_tolerant` the indoor one.

| Option | For | Against | Choice |
|---|---|---|---|
| Outdoor first, then key order; `stuck_tolerant` unchanged (chosen) | Outdoor light is the sun: assimilation lamps cannot turn the night into day, and a screen cannot turn the day into night. Same channel as `stuck_tolerant` on every site the project has | The two can differ on a site with an indoor light whose key sorts first | **yes** |
| The same, and change `stuck_tolerant.plan` to prefer the outdoor channel too | One rule everywhere | Changes a running detector's context channels on such a site, so its signature changes and it recalibrates (ADR-048 §9.2). That is a detector change with its own measurement, not part of a validation library. Candidate for a later ADR-048 follow-up; not planned | no |
| First by key, whatever the role (the first wording) | Identical to `stuck_tolerant` always | An indoor PAR channel with lamps on reads "day" at night | no |
| Outdoor only; an indoor-only site has no light channel | Never fooled by lamps | A house with only an indoor PAR sensor and no lamps would lose every `day` and `night` condition | no |

The fallback to an indoor light channel when there is no outdoor one is kept and is marked for the agronomist
(§16.5). The graph report names the channel and its role in its meta (`RG-6`).

### 16.3 N2: ℓ* is the lag that was applied

The search is unchanged: the candidates are the grid values inside the hypothesis's lag range, each rounded to
the frame's sample interval. What changes:

- Grid values that round to the same applied lag are tested once.
- `lag_star_minutes` holds the **applied** lag in minutes (ties in |r|: the smaller applied lag). The first
  code kept the grid value: at a 15-minute cadence the grid values 10 and 15 both apply 15 minutes, and the
  result said 10.
- At a coarse cadence the applied lag can lie outside the hypothesis's range by less than one sample interval
  (a range of 5 to 5 minutes is tested at 0 on 15-minute data). It is the nearest lag the data has, and it is
  reported as it was applied. A range that holds no grid value is still `untestable`.
- `RG-3` fits its slope "at ℓ*" from this field; rounding an applied lag again gives the same lag.

At a 5-minute cadence (every test so far, and the cadence §5.3 counts with) nothing changes.

| Option | For | Against | Choice |
|---|---|---|---|
| Report the applied lag, test duplicates once (chosen) | The number in the report is the shift that produced r; fewer correlations at a coarse cadence | The reported lag need not be a grid value | **yes** |
| Report both the grid value and the applied lag | Nothing lost | Two lag fields that later code must choose between | no |
| Drop candidates whose applied lag falls outside the range | The range is never left | A narrow range becomes untestable only because of the cadence | no |

### 16.4 N4, N5, N6: code notes, applied in the same pull request

- **N4.** `EdgeResult.stability` is stored read-only (`types.MappingProxyType`) and is left out of the hash, so
  a result can be hashed and cannot be changed after the fact. It still takes part in equality.
- **N5.** Each fail-loud branch gets a test (a tz-naive, unsorted, duplicated or one-sample index; a light
  column without a finite sample; an unknown condition; a `day` or `night` mask without a dark level; a light
  key without the frame of levels; a null that cannot be computed reads `below_null`). The variable `day_plus`
  is renamed.
- **N6.** `validate_graph` raises when the frame of levels and the anomaly frame do not have the same index. A
  silent `too_few_weeks` would otherwise hide a caller's mistake; `RG-6` is the first caller.
- The keyword `frame` of `validate_graph` (the worker's disclosed deviation, accepted by the verifier and the
  reviewer) is now part of the spec: the day and night masks read the light channel's level, never its anomaly.

### 16.5 What an agronomist should check

None of these blocks the measurement: §5 tests each hypothesis on the house's own data. They decide whether the
`day` and `night` conditions mean what a grower means. They are on the review sheet
(`docs/architecture/relation-catalogue-review.md`, "Day and night").

| # | Question | Why it matters here | What the architect chose meanwhile |
|---|---|---|---|
| A1 | Is "the outdoor light sensor reads dark" the right meaning of **night** for entries 5, 7, 11 (pipe heats and dries the air, heating setpoint lifts the air) and 20 (screen keeps heat)? Or is the real condition "heating is on", "the screen is closed"? | §15.2 already notes that `night` is a stand-in for these entries. A wrong condition tests the link in hours where it does not act and rejects a true link as `weak` | Dark by the outdoor sensor |
| A2 | Should **dusk and dawn** count as night? Up to what light level is a greenhouse "dark" for these links? | The dark level is learned from the sensor (quantile plus noise floor); no radiation value is typed. With fast clouds the level can reach low daylight | The learned level, as in `stuck_tolerant` (ADR-048 D5) |
| A3 | In a house with **assimilation lamps**, is "day" for the crop links (entries 2, 19, 21, 25, 26) the sun or the lamps? | With the outdoor sensor, lamp hours count as night; with an indoor PAR sensor they would count as day | The sun (outdoor sensor first) |
| A4 | A house with **only an indoor light sensor**: may that sensor define day and night? Screens and lamps both change what it reads | The fallback of §16.2 uses it | Yes, as a fallback; the report names the channel and its role |
| A5 | Are the **lag ranges** still meaningful on data recorded every 15 minutes or slower? | A range of 0 to 15 minutes then has two possible lags | Nothing changed; noted for the lag question the sheet already asks |

### 16.6 Tasks changed by the fourth pass, and the check of `RG-3` to `RG-7`

| Task | Change |
|---|---|
| `RG-2` | **Reopened**: `status` `todo`, `passes` false (it had passed the verifier once on commit `a06be14`; `attempts` stays 0, because no verdict failed). The spec describes the final state and lists the second pass as its own step on top of `a06be14`; the acceptance gains the new tests, mutation checks and the checks on `stuck_tolerant.py`. `files_scope` gains `src/models/site_detection/light_level.py` (new) and `src/models/site_detection/stuck_tolerant.py`, both ml-engineer's. Same branch, same pull request |
| `RG-6` | One clarifying sentence: how `validate_graph` is called since the second pass (the frame of levels with the same index, the light channel from `light_key_of(nodes)`, the dark level computed by the library from the calibration weeks); the meta names the light channel's role beside its key. No level is written: a dark level is a channel level (ADR-047 D5) |
| `RG-7` | One clarifying sentence: the dark level belongs to the frozen model (calibration weeks of the clean frame); the day and night masks of a scored frame are built from that frame's light channel with the frozen level |
| `RG-3` | Not changed; one line in its notes. It takes the condition masks and ℓ* from `RG-2` as given. Its STEP 0 count of `RELATION_GRAPH_` constants (7) holds: the second pass adds no constant. Its diff check on `stuck_tolerant.py` is against `agent/RG-2`, which then already holds the edit |
| `RG-4`, `RG-5` | Not changed. `RG-4` reads the lag grid constant only. `RG-5` returns the nodes sorted by key and chooses no light channel |
| `RG-8`, `RG-9`, `RG-G1` | Not changed. No acceptance criterion names a lag value, a light channel or a night count |

**How `RG-2` runs again.** `tasktool.py` refuses `passes: true` with a status other than `done`
(`tasktool.py:128-129`), and `dispatch.sh worker` sets `in_progress` (`dispatch.sh:247`), so the record had to
go back to `passes: false` before a worker can start. The worktree `.claude/worktrees/RG-2` and the branch
`agent/RG-2` exist and are reused (`dispatch.sh:232-243`); the base stays `agent/RG-1`. With `attempts` 0 the
brief carries no verifier evidence, so the spec itself names the review file. Until the verifier passes the
second pass, `dispatch.sh` will not start `RG-3` (`dispatch.sh:136-140`), which is intended: `RG-3` must start
from the amended library. The verifier reads the whole diff against `agent/RG-1`, so it judges both passes.

Alternative rejected: a new task `RG-2b` on a branch of its own. It would be cleaner for the task state, but
the review's notes belong to the same three files and Eugene asked for the same pull request; a second branch
between `RG-2` and `RG-3` would also move the base of `RG-3`.

## 17. Amendment after the code review of `RG-3` (fifth pass, 2026-12-14)

The code review of `RG-3` (`docs/review/agent-RG-3.md`, PASS WITH NOTES) found no defect against the task's
spec. It asked the architect to decide three points that §6 left open (F1, F2, F3) and to say where the cadence
of the tenant file is checked (F4). It also listed two small robustness points (F5, F6) and optional notes (F7
to F9). Eugene asked the architect to decide, because he cannot judge these details.

**These changes are not tuning on real data.** `RG-8` is `todo`; no run on the tenant file has been made. The
figures the decisions rest on come from the simulated site of `RG-3`'s test file (worker's report and verifier's
verdict). §6 is therefore still fixed before the measurement. After `RG-8` has run, a change of the same kind
would be an in-sample decision (§12).

### 17.0 What was read, what was not run

Read on 2026-12-14 in the main checkout: `docs/review/agent-RG-3.md`; `tasks/done/worker-RG-3.json`,
`verifier-RG-3.json`; in the worktree `.claude/worktrees/RG-3` (branch `agent/RG-3`, worker commit `c190310`):
`src/models/site_detection/relation_breaks.py` (all, 1032 lines),
`tests/models/test_site_detection_relation_breaks.py` (all), `src/config.py:3195-3240`,
`relation_validation.py` (its `ValueError` branches and `sample_interval`, by Grep);
`tests/research/results/real_data_check.json:1-30`; `scripts/agents/dispatch.sh:80-300`;
`scripts/agents/tasktool.py` (state rules, by Grep); the task records `RG-0` to `RG-G1`.

Not run: any command (the architect has no shell). Not read: the tenant file. The arithmetic below is by hand.

### 17.1 F1: k does two jobs. The powered count is reported beside k, and a k without a powered link is not a k

**What the review found.** k is the level of |z| (`relation_breaks.py:665`) and the width of the band that
decides power (`:661`, `power_ratio > k`). So every step up the grid raises the bar and also switches links off.
On the simulated site k was 6.0 and the link with the most testable windows (ratio 5.65) was unpowered; its
channel had no voting link and could never read `broken`. The only test of this asked that at least one link
stays powered (`test:292`).

**Why the two jobs stay together.** The coupling is logic, not a choice. A stopped response has g = 0, so its
|z| is |median| / spread. It reaches k exactly when the band at k does not hold 0. A link that is unpowered at k
can therefore never report a stopped response at k. If it voted anyway it would vote `holds` while the response
is stopped, and it could outvote a powered link that reads `broken`.

**Decision.**

1. §6.5 and "one k" of §6.6 stay as written.
2. **The powered count is a first-class figure.** Wherever k is reported, these are reported beside it: the
   number of voting links (confirmed, not identity), the number of them that are powered at k, the number of
   channels of the graph, the number with at least one powered link, and the keys of the channels without one
   ("can never read broken"). `summary_json` carries them in a block `power`. *(Amended 2026-12-15, §17.8: for
   an unusable graph "at k" means at k None. The block then reads `judged_at_k` None, no powered link and every
   channel without one.)*
3. **The count per grid value is reported** (`powered_links_by_k`: for every k of the grid, the number of links
   powered at it when fitted on all calibration weeks). It shows whether the budget was met by a higher level or
   by fewer voters.
4. **A k at which no link is powered is not a usable k.** `calibrate_k` returns `usable: False`, `k: None` and
   the reason `no_powered_link_at_k`, and it keeps the k that the budget alone would have given
   (`first_k_both_checks`). The number of powered links cannot rise with k, so no larger k helps. This covers a
   graph with no voting link at all. The rule has no level: "at least one" is the same wording as §6.7.
5. Line 4 (`budget`) is unchanged. It already reads `not met` for an unusable graph, so a graph that cannot
   alert no longer meets the alert budget by saying nothing. `RG-7` writes the powered counts beside the line.

| Option | For | Against | Choice |
|---|---|---|---|
| Keep one k; report the powered count, the count per grid value and the channels without a powered link; no powered link at k means unusable (chosen) | No new level. The reader sees how the budget was met. The empty case stops being "usable" | It shows the effect and does not prevent it: a graph with one powered link out of ten is still usable | **yes** |
| Judge power at a fixed level (for example the smallest k of the grid) | Links stay "powered" while k rises | Such a link cannot see a stopped response at k and votes `holds` during one; it would dilute the vote of the links that can | no |
| Require a minimum share of powered links at k | Prevents meeting the budget by switching most links off | A new typed level, chosen after seeing the simulated site; no source for a value | no |
| One k per link | Each link keeps its own power | Each further k is one more way to fit 13 weeks (ADR-029 §9A.5); rejected in the first plan for that reason | no |
| Only report, keep "usable" for a graph without a powered link | Smallest change | Line 4 would read `met` for a graph that can never alert | no |

### 17.2 F2: a gain scale needs 24 hours of testable windows

**What the review found.** The only gate was a module-level 2 (`relation_breaks.py:100`, `:472`), a level that
§6 did not hold. On the simulated site the `day` link had about four testable windows out of about 28800, a
spread of 0.029 from them, and read `confirmed_powered` (verifier's measurement). A spread from a handful of
windows can by chance be small, and then the link decides breaks.

**Decision.** A gain scale exists only when its leave-one-week-out testable windows number at least
`RELATION_GRAPH_MIN_SCALE_HOURS` (24.0) hours, counted as window ends at the frame's cadence (288 at 5 minutes,
96 at 15 minutes). With fewer, the scale keeps its window count and has no median and no spread; the link is
`unpowered` at every k with the reason `too_few_windows`. The same rule holds in every fold of §6.6, because the
folds use the same function. The constant is a twelfth `RELATION_GRAPH_` constant in `src/config.py`. The 2 is
removed.

The value is the length §5.3 already asks of a counting week, on purpose: one length for "enough data to
estimate from" in both sections. It is a typed level like the others of §12, with no source in the repository.

Reading arithmetic, **not a target**: consecutive windows share all but one sample, so 288 window ends at 5
minutes are about 12 windows that do not overlap. That is a floor against chance, not a guarantee of a good
spread. A link below it is testable in less than about 1.5 % of thirteen weeks and would rarely vote anyway.

**Also shown** (the review's second option, kept as well because it is free): `summary_json` already holds
`gain_windows` per link; `RG-7` prints it for every link beside the minimum and the power reason.

| Option | For | Against | Choice |
|---|---|---|---|
| A minimum in hours of testable windows, as a config constant with the value of §5.3 (chosen) | Independent of the cadence; no second meaning of "enough"; the guardrail on hard-coded levels is met | One more typed level; overlapping windows make 24 hours a weak floor | **yes** |
| Reuse `RELATION_GRAPH_MIN_WEEK_HOURS` itself | No new constant | One constant with two meanings; changing one would silently change the other | no |
| A share of the calibration windows | Scales with the amount of data | A site with more weeks would need more windows for the same estimate | no |
| Testable windows in at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` different weeks | Guards against a scale from one week | A second condition to explain and test; the per-link table of `RG-7` shows the count | no |
| Keep 2 and only show `gain_windows` | No change to §6 | The reader has to notice the case; the link still votes | no |

### 17.3 F3: an unpowered link is silent, also in the reason

**What the review found.** §6.5 says an unpowered link "takes no part in any channel status". The first code
kept it out of the status and let it add one `no_powered_link` vote to the reason at both of its ends
(`relation_breaks.py:669-677`). A channel with one powered link that is `driver_still` and two unpowered links
then read `no_powered_link`. The share "no_powered_link 0.500" of the worker's report depends on that choice,
and no test compared the reason.

**Decision.** An unpowered link takes part in nothing. The reason of a `not_testable` window is:

- `no_powered_link` exactly when the channel has no powered link at k (also every channel of an unusable graph);
- otherwise the more frequent of `driver_still` and `coverage` among the channel's powered links; a tie reads
  `driver_still` (the order the first code already had).

So `no_powered_link` is a property of a channel at k and does not change from window to window. The channels
that carry it are exactly the "channels without a powered link" of §17.1. For every other channel the reason
answers the question §1 item 2 asks: why could this channel not be tested now.

| Option | For | Against | Choice |
|---|---|---|---|
| Unpowered links are silent; `no_powered_link` only for a channel without a powered link (chosen) | One meaning per reason; the shares of M3 add up per channel; agrees with the powered count of §17.1 | The share `no_powered_link` no longer says how many links are unpowered; the per-link table says it | **yes** |
| Unpowered links vote in the reason (the first code) | Counts every link | A channel that was only waiting for its driver to move reads "no powered link" | no |
| A two-part reason (the powered links' reason and the unpowered count) | Loses nothing | A second field in every table for information the per-link table already holds | no |

### 17.4 F4: where the cadence of the tenant file is checked

**What the review found.** The break code builds dense arrays of rows × samples per window
(`relation_breaks.py:364-380`: two sorted copies, two centred copies and two products; the two window views are
not copies). A year at 5 minutes is small. A year at 1 minute is about 0.5 GB per array and several GB per link.
A timestamp off the regular grid raises `ValueError` (`:293-295`).

**What is known without the file.** `tests/research/results/real_data_check.json:9` records 105121 data lines
for the tenant file (run of 2026-12-11). 365 days at 5 minutes are 105120 samples. So the file is consistent
with one year at 5 minutes: about 20 MB per dense array and about 120 MB at once per link, by hand. This is the
architect's reading, **not a measurement and not a criterion**.

**Decision: checked in two places, by code and not by eye.**

1. **In the harness, `RG-7`.** `tests/research/relation_graph/breaks.py` gets `frame_check(frame)`: the sample
   interval, the rows, the missing samples, the timestamps off the regular grid, the samples per window and the
   size of one dense window array. `run_breaks` runs it before any model is built, writes it into `meta.frame`
   and exits 3 with `blocked:` when a timestamp is off the grid (the library would raise later) or when one
   dense array is above `MAX_DENSE_WINDOW_ARRAY_MB` (256, a constant of the harness). `run_breaks --preflight`
   runs only this check and needs only the tenant file.
2. **In `RG-8`, as the first command on the Mac**, before the hypothesis runs. A `blocked:` line stops the task.
   Nobody resamples, trims or edits the file to get past it.

256 MB is an operational limit, not a detection level: about six such arrays exist at once per link, so one link
stays under about 1.5 GB. A year at 5 minutes is about 20 MB; a year at 1 minute is about 505 MB and is blocked.

**If it blocks:** the architect plans one ml-engineer task on `relation_breaks.py` (windows in row chunks; same
numbers, pinned by a test against the dense path) before `RG-8` is tried again. It is not planned now, because
the committed line count says it is not needed. `RG-3`'s second pass may, as an option, let `build_graph` reuse
the per-link data that `calibrate_k` built (one build instead of two); that changes no number.

| Option | For | Against | Choice |
|---|---|---|---|
| A frame check in the harness, run first in `RG-8`, that blocks (chosen) | Measured on the file itself; fails before a long run; the figures land in the committed meta | A new limit in the harness | **yes** |
| Trust the line count of `real_data_check.json` | No code | An inference: it gives a count, not the interval or the off-grid stamps | no |
| Chunk the windows in the library now | Any cadence works | Rewrites vectorised code that passed review, for a case the line count says does not exist | no |
| Resample to 5 minutes in the harness | Always fits | Changes the data the measurement is about; §5.3 rounds lags to the file's own cadence | no |
| A manual check by the person in `RG-8` | No code | A person cannot see off-grid timestamps in a file of 100000 lines | no |

### 17.5 F5 and F6: applied in `RG-3`'s second pass

- **F5.** Behaviour unchanged, now tested: a frame with missing samples scores like the same frame with NaN
  rows; a timestamp off the grid raises. `RG-7` meets both on tenant frames.
- **F6.** A day or night link is never scored or calibrated on all samples silently. Every function of
  `relation_breaks` that takes masks raises `ValueError` when a confirmed, non-identity link has the condition
  `day` or `night`, its condition is available, and the masks are missing or lack that condition. A graph of
  `always` links still needs no masks. Alternative rejected: making `masks` a required argument (it would break
  the callers and tests of always-only graphs for no gain).

### 17.6 F7 to F9, and the module-level shares

Optional in the second pass; the worker's report says which were applied: the test notes of F7, the annotations
of F8, the small points of F9. Two limits:

- The third copy of `_utc` stays. The other two are in `budget.py` and `site_context.py`, outside the task's
  `files_scope`; a shared helper is a refactor for the tech-lead's list, not for this task.
- The four module-level shares (0.9 and 0.1 of the excitation, 0.5 of the vote, 0.99 of the shift) stay in the
  module. They are typed in §6.3, §6.7 and the shift paragraph as part of the definitions, and the guardrail
  warning is recorded in the review. Only the level that §6 did not hold (the 2 of F2) moves to `src/config.py`.

### 17.7 Tasks changed by the fifth pass

| Task | Change |
|---|---|
| `RG-3` | **Reopened**: `status` `todo`, `passes` false (it passed the verifier once on commit `c190310`; `attempts` stays 0, because no verdict failed). The spec describes the final state and lists the second pass as its own step on top of `c190310`: F2, F3, F1, F5, F6 required; F4's reuse and F7 to F9 optional. The acceptance gains the new tests and mutation checks; the count of `RELATION_GRAPH_` constants is 12; the criterion on the worker's report, which the verifier cannot read, becomes a measurement the verifier makes itself. Same `files_scope`, same branch, same pull request |
| `RG-7` | M3 reports the powered counts beside k, the count per grid value, the channels without a powered link, and per link the power reason and `gain_windows` beside the minimum. `frame_check` and `--preflight` (§17.4). Every call of the library passes masks. One STEP 0 check that `RG-3`'s second pass is on the base. Five more tests, two more mutation checks. No `files_scope`, owner or dependency changed |
| `RG-8` | One STEP 0 check (the second pass is on `agent/RG-7`); the frame check is the first command; the powered counts and the frame line are reported; one acceptance criterion (the committed meta holds the frame check, the report states the powered counts as the file holds them). No value is judged |
| `RG-4` | **Not changed** (it is running). It reads one constant of `RG-2` and no file of `RG-3` |
| `RG-5`, `RG-6`, `RG-9`, `RG-G1` | Not changed. `RG-G1` copies "k and whether the graph is usable" from the committed JSON; the powered counts stand beside k in that file and on the decision card through `RG-8`'s report |

**How `RG-3` runs again, and what the orchestrator must watch.** The mechanics are those of §16.6: the record
went back to `passes: false` so that `dispatch.sh worker` can start (`tasktool.py:128-129`); the worktree and the
branch are reused; with `attempts` 0 the brief carries no evidence, so the spec names the review file. Three
consequences for the line, because `agent/RG-3` now moves while later tasks sit on it:

1. **`RG-4` (running, base `agent/RG-3`).** Its acceptance compares with a two-dot `git diff agent/RG-3`. Once
   `agent/RG-3` holds second-pass commits that `agent/RG-4` does not hold, that diff also lists `RG-3`'s files.
   So: either `RG-4`'s verifier runs before the `RG-3` worker commits, or `agent/RG-3` is merged into
   `agent/RG-4` after `RG-3`'s verifier PASS and before `RG-4`'s verifier runs. The two tasks share no file, so
   the merge is clean. Merging a base into a task branch is not the case of the lesson of 2026-12 (a task branch
   merged into its base before its verifier ran).
2. **A re-dispatch of the `RG-4` worker** (after a verifier FAIL) is refused while `RG-3` has `passes: false`
   (`dispatch.sh:136-140`). `RG-3`'s second pass must pass first; then point 1 applies.
3. **`RG-7` depends on `RG-3`**, and `dispatch.sh` asks that `agent/RG-3` is an ancestor of `RG-7`'s base
   (`dispatch.sh:142-146`). The second pass must therefore be merged into the line (simplest: into `agent/RG-4`
   before `RG-5` is dispatched). `RG-7` and `RG-8` each check by content that it is there and stop otherwise.

Alternative rejected: a new task `RG-3b` after `RG-4`. It would not move a base under a running task, but the
review's notes belong to the same three files, Eugene asked for the same pull request, and `RG-7` would need a
new dependency.

### 17.8 Review N1 (seventh pass, 2026-12-15): an unusable graph is judged at k None, in the summary as in the score

**Read on 2026-12-15:** `docs/review/agent-RG-3.md` (second round, N1); `tasks/done/verifier-RG-3.json` (FAIL
on `035b7f2`); in the worktree `.claude/worktrees/RG-3`: `relation_breaks.py:89-93`, `:180-266`, `:1247-1293`
and `tests/models/test_site_detection_relation_breaks.py:364-379`, `:783-822`; the `RG-3` record. **Not run:**
any command (the architect has no shell). The figures quoted below are the verifier's.

**What was open.** §17.1 says "the number of powered links at k". For an unusable graph k is None, and §17.1
did not say what the number then is. The `RG-3` spec filled the gap with "the first grid value" (items (d) and
(j)). The second pass built that, and the reviewer found the consequence (N1): on a graph with the reason
`no_k_meets_budget_on_both_checks`, `summary_json` could report powered links and `confirmed_powered` states
while `score_graph`, which uses k None, lets no link vote and reads `no_powered_link` on every channel (§17.3).
The worker's third pass (`035b7f2`) made the summary agree with the score. The verifier found all eight
acceptance criteria met and failed the task only because that behaviour was not the written one.

**Decision. The code of `035b7f2` is right, and the spec's "first grid value" was the architect's error.**

1. **An unusable graph has no k, and at k None no link is powered.** `summary_json` judges power at the same k
   as `score_graph`. For an unusable graph of either reason (`no_k_meets_budget_on_both_checks`,
   `no_powered_link_at_k`): `power.judged_at_k` is None, `links_powered` and `channels_with_powered_link` are 0,
   `channels_without_powered_link` holds every channel, and every voting link has the state `unpowered`.
2. **A fourth power reason, `graph_has_no_k`.** `power_reason(link, None)` returns, in this order: `not_fitted`;
   `too_few_windows`; `band_holds_zero` for a scale whose spread is absent or zero (true at every k);
   `graph_has_no_k` for a link whose scale has a positive spread. The link-level reasons come first because they
   say more: they hold at every k. `graph_has_no_k` occurs only at k None. The set of four is closed
   (`POWER_REASONS`).
3. **Nothing is lost.** `powered_links_by_k` is unchanged and still gives the number of powered links at every
   grid value, the first one included, with `first_k_all_weeks`, `first_k_forward` and `first_k_both_checks`
   beside it. A reader who wants "what would be powered at 2.0" reads it there, labelled with its k.
4. **Pinned by tests:** `test_summary_power_agrees_with_score_on_an_unusable_graph` and the added assertion in
   `test_no_k_gives_unusable_graph_with_reason`; one mutation check (judging at the first grid value again must
   fail the first of these).

One reading to know: on a graph with the reason `no_powered_link_at_k`, a link with a positive spread reads
`graph_has_no_k`, although it is also true that its band holds zero at `first_k_both_checks`. The graph's own
reason and `powered_links_by_k` say that; the link reason says only why the link is unpowered at the graph's k.

| Option | For | Against | Choice |
|---|---|---|---|
| Judge at k None; `judged_at_k` None; fourth reason `graph_has_no_k` (chosen; the code of `035b7f2`) | One k in the summary and in the score. The report cannot read "k None, 2 of 4 powered" beside channels that all read `no_powered_link`. It is the logic by which §17.1 already rejected "power at a fixed level" | One more reason value; a reader of the per-link table must know that it is a statement about the graph | **yes** |
| Keep the first grid value and have `RG-7` print `judged_at_k` beside the counts (the spec as it was) | No code change after the second pass; link states stay informative | Two k in one report. `confirmed_powered` for a link that votes nowhere. 2.0 is an arbitrary stand-in, and `powered_links_by_k` already holds its count | no |
| Judge at k None and report `band_holds_zero` for every link | Three reasons stay | False: there is no band at k None, and the link's band may exclude zero at every grid value | no |
| Judge at k None with state `unpowered` and reason None | No new value | Breaks §6.5, "each unpowered link carries its reason" | no |
| Judge at `first_k_both_checks` when it exists | A real k of the graph | It does not exist for `no_k_meets_budget_on_both_checks`, so two rules; and by §17.1 it is exactly the k that was rejected | no |

**Tasks.** Only `RG-3` changes, and only in text: spec items (d) and (j), the second acceptance criterion (the
two tests) and the mutation criterion (one check). No `files_scope`, owner, dependency or base changed. The
worker changes nothing: `status` is `in_review` and `passes` false, so that the verifier runs again on
`035b7f2`. `attempts` stays 1: the architect was asked to set status and passes only. The FAIL came from a gap
in the spec, not from the work, so the orchestrator may treat that verdict as void under `.agents/README.md`.

**Seen and not changed (outside this pass):** the `RG-7` spec lists the per-link `power_reason` values in a
parenthesis that starts `not_fitted, too_few_windows`. `RG-7` copies the reasons from `summary_json`, so it
needs no code rule for the fourth value, but a closed list in its harness or its tests would have to hold
`graph_has_no_k`. To be checked when `RG-7` is next amended or dispatched.

## 18. Amendment after the code review of `RG-4` (sixth pass, 2026-12-14)

The code review of `RG-4` (`docs/review/agent-RG-4.md`, PASS WITH NOTES) found no defect against the task's
spec. It asked the architect to decide four points that §4 left open or got wrong (N2, N3, N4, N5) and listed
four worker items (N1, N6, N7, N8). Eugene asked the architect to decide.

**These changes are made before any LLM call.** `RG-9` is `todo`; no answer of a model has been read. Nothing
here is tuned on an answer. After `RG-9` has run, a change of the prompt or of a validator rule is a new prompt
version and a new run, and the earlier answers are not compared with the later ones.

### 18.0 What was read, what was not run

Read on 2026-12-14 in the main checkout: `docs/review/agent-RG-4.md`; `tasks/done/worker-RG-4.json`,
`verifier-RG-4.json`; `.agents/rules/common.md`, `lessons.md`, `progress.md`, `README.md`; the task records
`RG-2` to `RG-5`; `scripts/agents/dispatch.sh` and `tasktool.py` (state rules, by Grep);
`tests/research/f2_mapping/run_eval.py:120-185`. In the worktree `.claude/worktrees/RG-4` (branch `agent/RG-4`,
worker commit `8d66cad`): `src/api/services/llm/relations.py`, `settings.py`, `types.py`, `gateway.py`,
`errors.py`, `providers/anthropic.py` (all of each); `tests/api/llm/test_relations.py` (all),
`conftest.py:35-64`; `src/models/site_detection/relation_catalogue.py` (all), `contracts.py:40-55`,
`relation_validation.py:480-531`.

Not run: any command (the architect has no shell). No token count, no generation speed and no model answer was
measured. The arithmetic below is by hand.

### 18.1 N2: the output budget is 8192 tokens, the prompt states the caps, and every answer reports its tokens against the cap

**What the review found.** `relations_max_output_tokens` was 4096 with a cap of 60 edges. One edge is about 200
characters of JSON structure plus a rationale of up to 255 characters, by the review's estimate 60 to 120 tokens.
Sixty edges are then about 3600 to 7200 tokens, so §4.3's "4096 is enough" did not hold. An answer cut off at
the cap does not parse, the gateway raises `LlmSchemaError` (`gateway.py:124-134`), and the whole answer reads
`rejected/schema`. `RG-6` would report "the LLM adds nothing" for a budget reason.

**What the architect found beside it** (not in the review):

1. **The edge cap does not bound the output.** `relations_max_edges` is applied by the validator after the
   answer has arrived (`relations.py:307`). The first prompt never tells the model the number. A model that
   writes ninety edges is cut off at any budget chosen for sixty.
2. **The timeout is the one of F1.** `propose_relations` passes `settings.timeout_seconds` (30 seconds,
   `settings.py:31`, `relations.py:358`) to a call that is not streamed (`providers/anthropic.py:53-61`). F1 and
   F2 ask for at most 1024 tokens. An answer of several thousand tokens may not arrive in 30 seconds; the
   gateway would retry twice and then raise `LlmTimeout`. No speed was measured: this is a reading of the code,
   and the reason the timeout becomes its own setting instead of a guess inside the 30 seconds.

**Decision.**

1. `relations_max_output_tokens` is **8192** (`LLM_RELATIONS_MAX_OUTPUT_TOKENS`). The cap of 60 edges and the
   255 characters of a rationale stay. 8192 holds the upper figure of the estimate (7200) with about 1000 tokens
   to spare. It is an operational limit, not a detection level, and it has an environment override.
2. **The prompt states both caps as numbers** (edges and novel edges, from the settings of the call) and says
   that edges beyond them are dropped in answer order, so the surest come first. The prompt is rendered by a
   function of the two caps; the module constant is that function at the default settings.
3. **A setting `relations_timeout_seconds`, default 180** (`LLM_RELATIONS_TIMEOUT_SECONDS`), used by
   `propose_relations` instead of `timeout_seconds`. F1 and F2 keep their 30 seconds. With two retries the worst
   case is nine minutes for one answer, which is acceptable for a research runner and is a point the stage-2
   plan must revisit for a product caller.
4. **A cut-off answer is visible.** `RelationResult` carries the cap of the call (`max_output_tokens`) beside
   `output_tokens`, and a property `output_at_cap` (both known and `output_tokens >= max_output_tokens`). The
   rule name of such an answer stays `schema`: the set of whole-answer rules does not grow. `RG-5` writes
   `output_tokens`, `max_output_tokens` and `output_at_cap` for every answer, counts the answers at the cap in
   the file's meta and prints one line per answer. Nothing is retried and nothing is salvaged from a cut-off
   answer: §4.3 says the validator is never retried, and a partial edge list would be a graph the model did not
   finish.

| Option | For | Against | Choice |
|---|---|---|---|
| Raise the budget to 8192, state the caps in the prompt, report tokens against the cap (chosen) | The cap of §4.3 stays; the model knows the limit it is held to; a cut-off answer cannot be mistaken for an empty one | A typed budget from an estimate, not a measurement; a model can still ignore the cap | **yes** |
| Lower `relations_max_edges` to about 30 and keep 4096 | No larger call | The cap is not what cuts the answer (point 1 above); and it would cut the graph of a house with several compartments, where the expansion alone can exceed 30 pairs | no |
| Shorten the rationale (for example 120 characters) | Fewer tokens per edge | A longer rationale then fails the schema and rejects the **whole** answer, a worse failure than the one it avoids | no |
| Carry `finish_reason` through to the result | States the cause, not an inference | On the cut-off path the gateway raises `LlmSchemaError`, which holds no finish reason (`errors.py:49-72`); it would need edits of `gateway.py` and `errors.py`, shared with F1 and F2, for what `output_tokens` at the cap already shows | no |
| A new whole-answer rule `truncated` | One word for the cause | "At the cap" is an inference from two numbers; kept as a flag beside the rule, so the rule sets of §4.3 and of `RG-5`'s file stay closed | no |
| Salvage the complete edges of a cut-off answer | Loses less | A lenient parser for broken JSON in a validator that is otherwise strict; and the edges after the cut are unknown, so agreement between answers would compare unequal things | no |
| Keep the 30-second timeout | No new setting | By the reading above the live run of `RG-9` may end in `LlmTimeout` on every attempt; the first live call would be the test | no |

**Not decided here, noted for `RG-9`.** `RG-9` is not edited in this pass. Its report copies "tokens" from the
hypothesis file; since this pass that file also holds the at-cap figures, and the person who runs `RG-9` should
state them. If the first answer of `RG-9` is at the cap, the `llm` source of M1 is empty for a budget reason
and must be reported as such, not as a result about the LLM. The architect adds one sentence to `RG-9` in the
next pass that touches it.

### 18.2 N3: a catalogue edge of the LLM is one that `expand_catalogue` would produce

**What the review found.** The validator checked role and quantity only (`relations.py:247-248`, `:298`).
`expand_catalogue` also drops a pair whose channels both carry a `compartment:<id>` location with different ids
(`relation_catalogue.py:360-366`, `:406`; §3 "Location"). So the LLM could bind `pipe_heats_air` from a pipe in
compartment A to the air of compartment B, and `RG-6` would count that edge as "the LLM adds something the
catalogue lacks".

**Decision.** Yes: `catalogue_mismatch` includes the location rule, and the validator does not repeat the rule,
it **calls the catalogue**. For a catalogue edge the validator builds the two `ChannelBinding`s from the pack's
channels and asks `expand_catalogue([driver, response], catalogue=(entry,))`; the edge is accepted only when
that call returns a hypothesis for this driver, this response and this entry. The helper `_fits` is removed.

What follows from it:

- **The catalogue edges of the `llm` source are a subset of the `catalogue` source** on the same nodes, apart
  from a narrowed lag range. Role, quantity, usable status, `struck`, `bindable` and the compartment rule are
  the catalogue's own code. A rule added to `expand_catalogue` later applies to the LLM without an edit. A test
  pins the equality: every pair and entry the validator accepts on a site with compartments equals the
  expansion of the same site.
- **In `RG-6`, "edges that no catalogue hypothesis has" are the novel edges** (and nothing else, as long as the
  pack holds every node; the pack is capped at 40 channels and `RG-5` reports what the cap left out).
- **The LLM's worth on compartments is what it leaves out.** A `circuit:<n>` or an empty location matches every
  compartment in the expansion (§3). The LLM can read the vendor header and propose the pipe only for the
  compartment it belongs to. `RG-6` already reports "catalogue hypotheses the llm left out" with their
  confirmed counts.
- **A novel edge is not bound by the location rule.** It is the model's own proposal, limited by the cap of ten
  and tested by §5 like every other edge. The prompt says that a catalogue edge cannot cross compartments, so
  the model does not spend edges on it.

| Option | For | Against | Choice |
|---|---|---|---|
| Call the public `expand_catalogue` on the two channels and the one entry (chosen) | One implementation of every binding rule; no private import; `RG-4` stays inside backend-engineer's files | Two small objects and one call per catalogue edge; at most sixty edges per answer | **yes** |
| Import `_locations_match` from `relation_catalogue` | The literal "share the function" | A private name of another owner's module (the review's N7 already objects to one such import); only the location rule is shared, the selectors stay a second copy | no |
| Make `locations_match` public in `relation_catalogue.py` | A clean name | An edit of ml-engineer's file: a second owner for `RG-4`, or `RG-1` reopened under the whole stack, for a function the public call already reaches | no |
| Keep role and quantity only, as §4.3 said | No change | The validator accepts what the catalogue source would never produce, and the measurement credits the LLM for it | no |
| Apply the location rule to novel edges too | One rule for all edges | The rule belongs to the catalogue's entries; a house with a shared heating circuit is exactly the site-specific link a novel edge is for | no |

### 18.3 N4: only an accepted edge counts as seen

**What the review found.** The key (driver, response, `relation_id`) was recorded before the catalogue, lag and
cap checks (`relations.py:293`). An edge rejected for its lag range then made a later, valid edge with the same
key a `duplicate_edge`. The first spec allowed both readings and no test pinned either.

**Decision.** `duplicate_edge` means: the same driver, response and `relation_id` as an earlier **accepted**
edge. A rejected edge is not remembered. So a model that corrects itself inside one answer keeps the corrected
edge, and each rejected copy is counted under the rule that rejected it. A test pins it: a catalogue edge with a
lag range that is too wide, then the same edge with a valid range, then the same once more read
`lag_out_of_range`, accepted, `duplicate_edge`.

| Option | For | Against | Choice |
|---|---|---|---|
| Record accepted edges only (chosen) | The valid edge is kept; `rejections_by_rule` names the real cause of each rejection | Two identical bad edges count twice under their rule | **yes** |
| Keep "first seen wins" and pin it with a test | No code change | A valid edge is lost for the order the model wrote in; the count lands under `duplicate_edge`, which hides the lag problem | no |

### 18.4 N5: a lag range that holds no grid value is `lag_out_of_range`

**What the review found.** The validator accepted any whole-minute range inside 0 to 180, for example 20 to 25.
`RG-2` tests only the grid values inside a range (`relation_validation.py:480-494`), so such an edge is
`untestable / too_few_weeks`: the wrong cause, and one slot of the edge cap (and of the novel cap) used up.

**Decision.** Reject it. A range, of a catalogue edge or a novel one, that holds no value of
`RELATION_GRAPH_LAG_GRID_MINUTES` is `lag_out_of_range`. The check uses the constant, not a cadence: a range
with a grid value has an applied lag at every cadence (§16.3), and a range without one has none.

The review offered this or "list the grid in rule 8". The rule is the decision. The prompt must then say what
is enforced (the reason N1 is a defect), so its lag rule lists the grid values, rendered from the constant, and
says that a range must hold one of them. Listing the grid alone would have left the untestable edge possible.

No catalogue entry is affected: every range of §3 holds a grid value. No new rule name: the edge is "outside
the lags that can be tested", which is what `lag_out_of_range` already means to a reader of the counts.

| Option | For | Against | Choice |
|---|---|---|---|
| Reject as `lag_out_of_range`, and the prompt states the rule with the grid (chosen) | No edge reaches `RG-2` that it cannot test; the cap is not spent on such edges; the count names a lag cause | The model must pick ranges around ten values | **yes** |
| Only list the grid in the prompt | No validator change | Nothing enforces it; `too_few_weeks` would still name the wrong cause | no |
| A new rule `lag_off_grid` | A more exact name | One more key in `rejections_by_rule` and in `RG-5`'s file for a rare case | no |
| Widen such a range to the nearest grid value | Keeps the edge | The validator would write a lag the model did not propose | no |

### 18.5 N1, N6, N7, N8: worker items, applied in the same pull request

- **N1.** The example answer in the prompt is valid JSON that the answer schema parses: one catalogue edge with
  a real id and one novel edge with `relation_id` as the literal `null`. The allowed words for sign, condition
  and confidence move from the example into the rules. The placeholder `"<id or null>"` is gone. The validator
  is **not** made lenient: a `relation_id` of `"null"` or `""` stays a `catalogue_mismatch`, and a test pins
  that, so the cause shows in the counts if a model still writes it.
- **N6.** Tests for: a gateway error that is not a schema error propagates (an egress violation through the
  proposer, and an HTTP error from the provider); the validator's happy path for a dict and for a parsed answer;
  a `struck` entry (with a patched catalogue); the proposer's own log line.
- **N7.** The gateway and the inventory rows are typed by two small `Protocol`s in `relations.py`. The module
  no longer imports the private `_Strict` of `types.py`; it declares its own strict base.
- **N8.** `rejections_by_rule` holds every per-edge rule, zeros included, on a rejected result too.
  `raw_text` holds the model's rationales: `RG-5` never writes it. `RG-5` passes
  `settings.relations_max_channels` to the pack builder and reports what the cap left out. Making the result
  hashable is optional.
- **The guard criterion of `RG-4`** counted the removed sides of the two edited lines of `guard.py` and printed
  2 where it asked for 0 (worker's and verifier's reports). The command was the architect's mistake. The
  criterion now counts added lines and names the two removed lines; its intent is unchanged.
- **Not done, and why:** the third copy of `refs` / `_refs_unique` / `to_json` in `types.py` and the second
  copy of `_num` / `_stats` stay. The first spec asked for them; a shared mixin touches the F1 and F2 packs and
  is an item for the tech-lead's refactor list.

### 18.6 What does not change

The switch (`LLM_RELATIONS_ENABLED`, default off, effective only with `LLM_ENABLED`), one call per answer, no
caller in `src/`, no route, queue, table or daily slot, the guard's rules, the pack's fields, the caps of 40
channels, 60 edges and 10 novel edges, and §5 to §7. No `RELATION_GRAPH_` constant changes. The files `RG-4` may
edit are the same six.

### 18.7 Tasks changed by the sixth pass

| Task | Change |
|---|---|
| `RG-4` | **Reopened**: `status` `todo`, `passes` false (it passed the verifier once on commit `8d66cad`, with a caveat on the guard criterion's command; `attempts` stays 0, because no verdict failed). The spec describes the final state and lists the second pass as its own step on top of `8d66cad`: N1 to N8 required, the hashable result optional. The acceptance gains the new tests and mutation checks, the new setting values and the corrected guard command. Same `files_scope`, same branch, same pull request |
| `RG-5` | One STEP 0 check (the second pass of `RG-4` is on the base). The pack is built with `settings.relations_max_channels` and the file's meta says how many channels the cap left out. Each LLM answer holds its whole-answer rule, its token counts, the cap and `output_at_cap`; the meta counts the answers at the cap; the runner prints one line per answer. `raw_text` is named among the things never written. Two more tests, one more mutation check. No `files_scope`, owner or dependency changed |
| `RG-6`, `RG-7`, `RG-8`, `RG-G1` | Not changed. `RG-6` reads the edges of the first answer through `RG-5`'s loader; the new keys of an answer are `RG-5`'s to load |
| `RG-9` | Not changed in this pass (the goal limited the edit to `RG-4` and `RG-5`). One sentence is owed: state the at-cap figures of the four answers (§18.1) |

**How `RG-4` runs again, and what the orchestrator must watch.** The mechanics are those of §16.6 and §17.7.

1. **`RG-3` first.** `RG-3`'s second pass is `in_progress`. `dispatch.sh` refuses the `RG-4` worker while
   `RG-3` has `passes: false` (`dispatch.sh:136-140`). After `RG-3`'s verifier PASS the orchestrator merges
   `agent/RG-3` into `agent/RG-4` (§17.7 point 1; the two tasks share no file) and then dispatches the `RG-4`
   worker. `RG-4`'s STEP 0B checks by content that the merge was made (12 `RELATION_GRAPH_` constants) and
   stops otherwise. The code review's process note says the same.
2. **`RG-5` waits.** It depends on `RG-4` and is `todo`; it starts after `RG-4`'s second verifier PASS and
   checks the prompt version by content.
3. With `attempts` 0 the brief carries no verifier evidence, so the spec names the review file itself.

Alternative rejected: a new task `RG-4b`. The notes belong to the same six files, Eugene's rule is the same
pull request, and `RG-5` would need a new dependency and base.
