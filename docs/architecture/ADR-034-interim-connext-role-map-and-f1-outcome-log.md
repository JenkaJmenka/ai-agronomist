# ADR-034: Interim Connext role map for the inventory, and one outcome log line per F1 explanation

- Status: Accepted (2026-12-09, Eugene's goal brief)
- Date: 2026-12-09
- Deciders: architect (for Eugene)
- Related: ADR-016 §2.1 (roles, quantities), ADR-026 §3 (interim declarer), §4.1 and §4.4 (classifier,
  transitions), §8; ADR-031 §2 (sensor vocabulary of the F1 validator), §11.3 (known-red tests); ADR-018 §4.1, §5.3,
  §7.3; ADR-020 (no answer text in logs)
- Tasks: backend-engineer `F1-FIX-ROLES`, `F1-FIX-LOGRULE`; qa-engineer `F1-FIX-ROLES-QA`
- Amended by ADR-036 (2026-12-10): §6 second bullet and §7 question 2 are answered (an upload re-queues `failed`
  and `unknown` rows); §5 gets one more reason code, `evidence_unchanged`.
- Amended by ADR-038 (2026-12-10): `light` is no longer `unclassified` (§1.1 table, §2 last bullet, §4 example); it
  is `exogenous_weather` / `global_radiation` with no unit.

**Number.** The goal brief calls this "ADR-033". `ADR-033-relation-detector-humidity-only-shadow.md` already
exists, so this is ADR-034 (next free number).

**What was read, what was not run.** Code references were read on the working tree on 2026-12-09. The architect has
no shell: nothing was executed, and the tree was not compared with `origin/main`. Every key and status below was
derived by reading `csv_adapter.py` and the fixture, not by a run; the first acceptance check of `F1-FIX-ROLES`
runs the adapter and settles it.

## 1. Problem

Production (Railway), 2026-12-09, real Connext CSV: the F1 explainer reaches the model (HTTP ok, 1228–2020 output
tokens) and every episode ends "Cause unknown". The production rows were not read here.

Cause in the code:

- `declare_interim` (`src/vendors/channel_roles.py:45-77`) knows five exact keys, the gas keys and the
  outside-weather substrings. Every other key gets role `unclassified`.
- `classify` returns `unclassified` for that role before it looks at the data (`site_inventory.py:148-149`).
- The evidence pack gives reading windows only to channels with status `measured` (`evidence.py:222`, `:269-271`).
- The validator rejects an answer that names a vocabulary quantity which no measured inventory item names
  (`f1.py:154-167`, `:210-212`, ADR-031 §2). Pipe temperature, plant temperature, vent and screen position are in
  that vocabulary (`f1.py:143-146`), and at this site their channels are `unclassified`.

So an episode on `measured_pipe_2_temp` has no window for its own channel, and any answer that says "pipe
temperature" is stored `ungrounded_output:unmeasured_channel`.

### 1.1 One correction to the brief

The brief lists `measured_greenhouse_temp` and `measured_relative_humidity` among the unclassified keys. By the
code they never become channel keys: the raw upload path renames them (`_RAW_COLUMN_ALIASES`,
`csv_adapter.py:390-394`: → `temperature`, `humidity`; all three upload paths store raw rows through
`parse_raw_rows`, `cold_run_upload.py:301`, `csv_persist.py:470`, `upload_producer.py:148`), and those two keys are
already `indoor_sensor` (`channel_roles.py:46-47`). The adapter also drops the `Rain` column
(`_NON_DATA_PATTERNS`, `csv_adapter.py:358`), so it is never a channel.

Keys the fixture header `tests/fixtures/native_dec_stuck_fault.csv:1` produces, by reading
`_clean_col_name` and `_canonicalize_raw_column` (`csv_adapter.py:361-406`):

| Header column | Channel key | Declared today |
|---|---|---|
| Outdoor Temp | `outdoor_temp` | `exogenous_weather` |
| Measured Humidity Deficit | `measured_hd` | `unclassified` |
| Measured Relative Humidity | `humidity` | `indoor_sensor` / `relative_humidity` |
| Measured Plant Temp | `measured_plant_temp` | `unclassified` |
| Measured Greenhouse Temp | `temperature` | `indoor_sensor` / `air_temperature` |
| Calculated Heating Temp | `calculated_heating_temp` | `unclassified` |
| Measured Pipe 1 / 2 Temp | `measured_pipe_1_temp`, `measured_pipe_2_temp` | `unclassified` |
| Measured Screen 1 | `measured_screen_1` | `unclassified` |
| Light Intensity | `light` | `unclassified` (ADR-026 §3, kept) |
| Rain | none (dropped) | — |
| Measured Leeward Vent 2 | `measured_leeward_vent_2` | `unclassified` |
| Wind Speed | `wind_speed` | `exogenous_weather` |

Consequence: if production really shows `temperature` and `humidity` as not measured, this ADR does not explain it
and does not fix it. `GET /api/greenhouses/{id}/channels` on Railway answers that in one call (§7, question 1).
The seven `unclassified` keys above are enough to explain "unknown" for every episode on a pipe, plant-temperature
or humidity-deficit channel, which is where the fixture's statistical hits are
(`tests/workers/test_stat_chunk_invariance.py:69-72`).

## 2. Decision: seven Connext keys get a role in the interim declarer

`declare_interim` stays the one declarer. It gets three more exact keys in `INTERIM_ROLE_MAP` and a second data
table, `INTERIM_ROLE_PATTERNS`, matched with `re.fullmatch` on the whole key. Order: exact table, patterns, gas,
outside weather, `unclassified`. The five existing exact entries, the gas branch and the weather branch do not
change.

| Key (exact) or pattern | role | quantity | unit | location |
|---|---|---|---|---|
| `measured_hd` | `indoor_sensor` | `humidity_deficit` | `g/m³` | NULL |
| `measured_plant_temp` | `indoor_sensor` | `canopy_temperature` | `°C` | NULL |
| `calculated_heating_temp` | `setpoint` | `heating_temperature_setpoint` | `°C` | NULL |
| `measured_pipe_<N>_temp` | `heating_circuit` | `pipe_temperature` | `°C` | `circuit:<N>` |
| `measured_screen_<N>` | `actuator_state` | `screen_position` | `%` | NULL |
| `measured_leeward_vent_<N>`, `measured_windward_vent_<N>` | `actuator_state` | `vent_position` | `%` | NULL |

`<N>` is one or more digits. Roles and quantities are the ADR-016 §2.1 names; `heating_temperature_setpoint` is the
name the research role table already uses (`tests/research/relation/tables/tenant_1_s_roles.json:13`). Units are
the ones in the header. `vendor_field` stays NULL (P1a).

Choices inside the table:

- **`calculated_heating_temp` is `setpoint`, not `derived`.** It is the climate computer's heating setpoint
  (`src/config.py:485`, `SETPOINT_COLUMN_ALIASES` `:1220-1226`). `derived` in ADR-016 §2.2 means a deterministic
  function of other channels of the site, and a `derived` role can never be `measured`.
- **`measured_hd` is `indoor_sensor`** (the brief). ADR-016 §4 says the climate computer may compute HD from T and
  RH, and the research table marks it `derived` by assumption (`tenant_1_s_roles.json:10`). Whether it is derived
  is a data test that belongs to P1c. Until then a computed HD reads `measured` and can be cited as an independent
  sensor. Cost accepted: an explanation may lean on HD as a second witness for humidity when it is not one.
- **Windward vents are in the pattern though no header with one was seen.** This is the only entry not taken from
  the fixture. Without it `measured_windward_vent_<N>` is declared `exogenous_weather` today, because the key
  contains `wind` (`cold_run_detector.py:62-70`, `src/config.py:2913-2918`): a wrong role, not an unknown one. The
  pattern can only match a vent.
- **Index only.** The patterns generalise over the number and nothing else. `measured_pipe_temp`,
  `measured_vent_2`, a ventilation setpoint or a second compartment's differently named column stay
  `unclassified` (precision first, ADR-016 §2.1).
- **No entry for `measured_greenhouse_temp` or `measured_relative_humidity`** (§1.1): the keys do not occur.
- **`light` stays `unclassified`** (ADR-026 §3; the brief says keep the generic keys).

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Closed table in the interim declarer (chosen)** | Smallest change that makes the pack honest for this vendor's known keys. Cost: Connext knowledge sits in a module meant to be vendor-neutral, keyed on cleaned names that have lost the `[connext2:…]` suffix, so a different vendor with the same cleaned name gets the same role. |
| Bring P1a forward (vendor role maps keyed on the original header) | The right design (ADR-016 §2.1) and a much larger task: adapters, live sources, `vendor_field`, the outdoor fallback. Production is broken today. |
| Loosen the validator for `unclassified` channels | Lets the model cite a channel whose role nobody knows; ADR-031 §2 forbids removing the check. |
| Keyword substrings (`pipe`, `vent`, `screen`) | ADR-016 §1.4 is the list of what substring roles did wrong; `windward` → weather is one more. |

**This map is interim. P1a replaces it** (ADR-026 §3): the vendor role maps return the same `ChannelDescriptor`,
with `vendor_field` and a compartment location, and `INTERIM_ROLE_MAP` / `INTERIM_ROLE_PATTERNS` are deleted then.
Nothing else may import the two tables.

## 3. Decision: a status that came from the role is not held

Checked as the brief asks:

- **Role and quantity are rewritten on every refresh** for a row with `declared_by = 'adapter'`
  (`_apply_descriptor`, `site_inventory.py:224-231`, called at `:373`). Operator rows are skipped there and their
  stored role also decides the status (`:344-348`). No change needed.
- **Upload** visits every key present in the file's span, **daily** every key present in the window
  (`site_inventory.py:321-333`), so an existing `unclassified` row is re-classified when its key has rows.
- **`apply_transition('unclassified', computed)`** falls through to `computed` (`:180`) for `measured`,
  `placeholder`, `sparse`, `imputed`. **It holds the old status when `computed` is `calibrating`** (`:171-172`): a
  row first declared `unclassified` and then refreshed over less than 24 h would keep status `unclassified` with
  role `heating_circuit`.

Fix: the hold of `:171` does not apply when the current status is `unclassified` or `derived`. Those two come from
the role (classifier rules 1–2, ADR-026 §4.1), not from a measurement, so there is nothing to protect; `computed`
can differ from them only because the role changed. ADR-026 §4.4, row "any / `calibrating`": read "any status
except `unclassified` and `derived`". The existing pins stay true (`test_site_inventory_service.py:181-184`).

Not changed: a daily run touches an existing channel with no key in the window only when it is `measured`,
`suspect` or `calibrating` (ADR-028 §2), and skips a greenhouse with no rows in the window. An upload-only site is
therefore re-evaluated by its next upload, not by the daily job (§6).

## 4. Decision: `humidity_deficit` joins the F1 sensor vocabulary

The new quantities `pipe_temperature`, `vent_position`, `screen_position` and `canopy_temperature` equal
vocabulary ids (`f1.py:143-146`), and the "measured on the site" test accepts a measured item whose normalised
quantity equals the id (`f1.py:160-163`). No change is needed for them.

`F1_SENSOR_VOCABULARY` gets `"humidity_deficit": ("humidity deficit",)`. ADR-031 §2 says the quantities of a role
map are added when it lands. Without the entry, an answer that names the humidity deficit on a site that has no
such channel passes whenever relative humidity is measured, because the phrase contains the term `humidity`. `hd`
is not added as a term: two letters, and no answer needs it. The prompt does not change; `PROMPT_VERSION` stays.

Known looseness, not changed (ADR-031 §2 trade-off row): a measured item whose key or quantity contains a term of
another quantity satisfies that quantity too (`pipe_temperature` satisfies `temperature`; `humidity_deficit`
satisfies `humidity`). The reverse also exists and can still produce `unknown` after this fix: the inventory-name
check (`f1.py:123-131`, `:206-208`) flags the bare word of a non-measured channel key, so while `light` is
`unclassified` any cause or check containing the word "light" is rejected, and on a site whose `temperature`
channel is not measured the phrase "pipe temperature" is rejected. `F1-FIX-LOGRULE` makes these visible.

## 5. Decision: one INFO line per explanation outcome

`handle_llm_explain` stores the outcome and logs nothing, so "why unknown" needs a database read. It now logs one
line on the existing logger `worker.llm_explain`, level INFO (the worker runs at INFO, `src/workers/main.py:296`),
for every outcome it writes:

`llm_explain outcome episode=<id> status=<status> reason=<reason> evidence=<hash12> output_tokens=<n> output_chars=<n> model=<model>`

| Outcome | status | reason |
|---|---|---|
| Grounded answer, explained | `explained` | `-` |
| The model itself answered unknown, grounded | `unknown` | `model_unknown` |
| Validator rejected | `unknown` | `ungrounded_output:<rule>` (`f1.py` rule name) |
| `LlmSchemaError` | `unknown` | `ungrounded_output:schema` |
| Cap reached, LLM disabled, egress violation | `failed` | `daily_cap`, `llm_disabled`, `egress_violation` |
| Retries exhausted (`_terminal_llm_explain`) | `failed` | `retries_exhausted` |

`evidence` is the first 12 characters of the evidence hash, `-` when none was computed. `output_chars` is the
length of the raw answer; `output_tokens`, `output_chars` and `model` are `-` when no answer exists. A missing
row, a settle re-publish and an evidence-hash skip are not outcomes and log nothing.

Never in the line: the raw answer, any label or step, the model's own `unknown_reason` text, the `error` string
passed to the terminal hook, the tenant id, the greenhouse id. Every value is an identifier, a number or one of
the fixed codes above (ADR-018 §3.1 "never logged", ADR-020).

*Trade-off.* A counter per rule in metrics would be better for a dashboard; there is no metrics pipeline in the
worker, and Railway logs are what Eugene reads today. `episode` is an internal id and is needed to find the row.

## 6. Rollout: what the deploy does not do by itself

- **Existing inventory rows change only on a refresh.** For the production site that is the next upload covering
  those keys (re-uploading the same file works: the refresh reads stored rows over the file's span). The daily job
  helps only if raw rows exist in its trailing window.
- **Existing `unknown` explanations are not re-driven.** The enqueue gives no new row to an episode that already
  has one (`explain_enqueue.py:178-189`), and nothing re-publishes a stored row. After the inventory is corrected,
  old episodes keep "Cause unknown" until their rows are removed or re-driven. No task in this plan does that
  (§7, question 2).
- **A constant actuator or setpoint reads `placeholder`** (classifier rule 6, written for sensors). Over a year of
  data screens, vents and the heating setpoint move, so production is not affected; a short file with a parked
  screen is. A role-aware rule belongs to P1c and is not part of this fix.

## 7. Open questions for Eugene

1. Does the production inventory show `temperature` and `humidity` as `measured`? If not, there is a second cause
   that this plan does not cover (§1.1).
2. Re-driving stored `unknown` rows after the fix: delete the tenant's `episode_explanations` rows by hand, or a
   small backend task ("re-enqueue rows whose evidence hash changed")? Recommendation: the task, after
   `F1-FIX-LOGRULE` shows which rules remain.

## 8. Task structure

- `F1-FIX-ROLES` (backend-engineer), from `origin/main`: `channel_roles.py`, the transition fix in
  `site_inventory.py`, the vocabulary entry in `f1.py`. No test file in scope (the brief: tests are a qa task).
- `F1-FIX-ROLES-QA` (qa-engineer), stacked on `agent/F1-FIX-ROLES` through `base_ref`, same PR: updates the pins
  of the old declaration and adds the upload → inventory → pack → validator → consumer tests on the fixture.
  It cannot start from `origin/main`: its tests are red there.
- `F1-FIX-LOGRULE` (backend-engineer), from `origin/main`, independent: the consumer and its test file (CLAUDE.md:
  a worker may carry the tests of its own change; the brief asks for it).

`depends_on` stays empty for the stacked task, as in ADR-031 §11.1: `dispatch.sh` accepts a dependency only when
it is merged, and the two tasks merge as one PR. The orchestrator dispatches the qa task after the backend task
has a verifier PASS and does not merge the branch into its base before that.

**Known-red tests on `agent/F1-FIX-ROLES`** (ADR-031 §11.3 rule; found by reading, not by a run):

| Test | Why it turns red |
|---|---|
| `tests/vendors/test_channel_roles.py::test_unknown_keys_unclassified` | pins four of the seven keys as `unclassified` |
| `tests/api/test_site_inventory_service.py::test_refresh_declares_and_classifies` | pins `measured_plant_temp: unclassified` |
| `tests/api/test_site_inventory_e2e.py::test_clearsky_upload_inventory_via_api` | pins `measured_plant_temp` status `unclassified` |
| `tests/api/llm/test_f1_validator.py::test_vocabulary_has_the_adr_quantities` | pins the 13 vocabulary ids |

Because the list was not produced by a run, the task also accepts any other test whose failing assertion compares
the role, quantity, unit, location or status of one of the seven keys with the old `unclassified` declaration; the
verifier checks the assertion and lists the test, and the qa task fixes it.

## 9. Consequences

- At a Connext site the inventory shows pipes, plant temperature, humidity deficit, screen, vents and the heating
  setpoint with a role, and they are classified by their data. The F1 pack carries their windows; answers may name
  them.
- More channels are `measured`, so the pack is larger: up to `LLM_MAX_SERIES_LEN` channel windows, as before.
- No detector reads the inventory yet (ADR-026 §7), so no score, alert or episode changes.
- The evidence hash of every episode at such a site changes after the next refresh.
- ADR-026 §3 and §8 said these keys stay `unclassified` until P1a; a pointer to this ADR is added there.
