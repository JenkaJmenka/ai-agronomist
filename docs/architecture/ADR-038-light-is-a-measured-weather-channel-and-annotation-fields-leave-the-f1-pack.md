# ADR-038: `light` is a measured weather channel; row annotation fields leave the F1 pack

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-034 §2 (interim Connext map: "`light` stays `unclassified`", replaced here), §3 (role-derived status
  is not held), §4 (known looseness of the name check); ADR-031 §2 (sensor vocabulary); ADR-026 §3, §4.1;
  ADR-037 (an upload re-queues `unknown` rows whose evidence changed); ADR-018 §4.1 (what a pack may hold)
- Tasks: backend-engineer `F1-FIX-LIGHT`; qa-engineer `F1-FIX-LIGHT-QA`
- See ADR-039 §10.3 (2026-12-10): `PR-23` (ADR-030 §4.1, Connext map from the tagged header) declares the same
  channel. It does not replace §2 here. Its light rule must give the same role, quantity and location, and unit
  `None`; the `PR-23` record was changed to say so.

**What was read, what was not run.** Code and tests were read on the working tree on 2026-12-10. The architect has
no shell: nothing was executed and the tree was not compared with `origin/main`. Every status below that is not
pinned by an existing test is derived by reading; the tasks make the worker and verifier measure it.

## 1. Problem

Production, 2026-12-10, after PR 241 and PR 257: 9 of the 26 "Cause unknown" episodes carry only
`ungrounded_output:unmeasured_channel`: humidity deficit (24 Nov 09:25; 12, 16, 18, 25 Dec about 09:10–12:40),
pipe 1 temperature (21 Dec 13:00, 13:15; 24 Dec 13:40), plant temperature (18 Dec 12:55). All in daytime. The
production rows and answers were not read here.

Cause in the code:

- The Connext column `Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]`
  (`tests/fixtures/native_dec_stuck_fault.csv:1`) becomes the key `light`. `INTERIM_ROLE_MAP` declares it
  `('unclassified', None, 'W/m²', None)` (`src/vendors/channel_roles.py:54`), so `classify` returns `unclassified`
  before it looks at the data (`src/api/services/site_inventory.py:148-149`).
- `_unmeasured_names` puts the key of every non-measured item into the rejected names
  (`src/api/services/llm/f1.py:123-131`): the bare word "light" in a hypothesis, check or likely cause is rejected
  (`f1.py:207-209`).
- `_unmeasured_vocabulary_terms` rejects every term of a vocabulary quantity that no measured item names
  (`f1.py:155-168`). For `global_radiation` these are "radiation", "light intensity", "light level",
  "light sensor", "par sensor", "lux" (`f1.py:142`).

Sun and light are the natural daytime explanation for a humidity-deficit, pipe or plant-temperature episode. The
site has a light sensor, and every answer that says so is discarded. ADR-034 §4 named this case and left it.

## 2. Decision: `light` is `exogenous_weather` / `global_radiation`, with no unit

`INTERIM_ROLE_MAP['light']` becomes `('exogenous_weather', 'global_radiation', None, 'meteo')`. Nothing else in
`channel_roles.py` changes.

- **Role and quantity.** The header names the meteo light sensor. `global_radiation` is the vocabulary id
  (`f1.py:142`) and the quantity an operator row already uses in a test
  (`tests/api/test_site_inventory_service.py:354-358`).
- **Unit `None`.** The key `light` is also what the generic and Priva CSV paths produce, and those may carry lux.
  The cleaned key has lost the header's unit, so the interim map cannot know it. `None` is honest; `W/m²` would be
  printed into the pack as a fact for a lux site. `_apply_descriptor` overwrites the stored `W/m²` with NULL on the
  next refresh of an adapter row (`site_inventory.py:233-240`).
- **`None` is handled everywhere it is read.** `InventoryItem.unit` and `Setpoint.unit` are optional
  (`src/api/services/llm/types.py:89`, `:114`); the pack prints `null`. `evidence.py` reads a unit only at `:217`
  and `:223`/`:292` and never formats it. `outdoor_temp` and `wind_speed` already have a NULL unit
  (`channel_roles.py:124`).

What follows without further change (confirmed by reading):

- `classify` gives `measured` when the channel has finite values over at least the decision span and more than one
  distinct value (`site_inventory.py:152-160`). A light sensor is 0 at night and positive by day.
- `_unmeasured_names`: a measured `light` puts `light` and `global_radiation` into the accepted names (`f1.py:125-127`).
- `_unmeasured_vocabulary_terms`: the measured item's quantity equals the id `global_radiation` (`f1.py:163`), so
  none of its six terms is rejected. **`f1.py` does not change**; `PROMPT_VERSION` stays.

*Trade-offs.*

| Option | Why not chosen |
|---|---|
| **Role in the interim map (chosen)** | One table row. Cost: every site whose adapter yields the key `light` is declared an outside radiation sensor at `meteo`, also a generic CSV whose light column is an indoor PAR sensor. The quantity is then loose (PAR is not global radiation) and the location wrong. P1a's vendor maps, keyed on the original header, remove this (ADR-026 §3). |
| `indoor_sensor` / `global_radiation` | Would keep it in the indoor window list, but the one header we have says METEO. |
| Keep `W/m²` | Wrong for lux sources (above). |
| Accept "light" in the validator for unclassified channels | ADR-034 §2 trade-off row: lets the model cite a channel whose role nobody knows. |

Still rejected, by design: an answer naming light or radiation while `light` is `calibrating` (less than 24 h of
data), `placeholder` (constant) or `sparse`. Prompt rule 2 (`f1.py:81-82`) asks for exactly that.

## 3. Decision: the pack's weather list is chosen by role as well as by name

`evidence.py:269-271` splits the measured channels by `is_exogenous_weather_column`, which matches the substrings
`outdoor`, `outside`, `external`, `wind` (`src/config.py:2913-2918`). `light` matches none, so it would land in
`channel_windows` among the indoor channels. That list is capped at `LLM_MAX_SERIES_LEN` (8,
`src/api/services/llm/settings.py:34`) and at the Connext site the cap already cuts
(`tests/api/test_connext_roles_f1_e2e.py:245`): sorted by key, `light` would take the third slot and push
`measured_screen_1` out.

Change: a measured channel goes to `weather` when its stored role is `exogenous_weather` **or**
`is_exogenous_weather_column(key)` is true; all others go to `channel_windows`. Order inside each list is
unchanged.

- `light` gets its own baseline and episode window in `weather`, displaces no indoor channel, and is shown to the
  model as outside context, which it is.
- The name test stays as the second condition, so a channel with a weather name and another stored role (every
  seeded channel of the existing evidence tests has role `unclassified`, `tests/api/llm/test_f1_evidence.py:38-42`,
  `:65-69`, `:291-305`) is treated as today. No existing pack changes except through `light`.
- `weather` has its own cap of 8; the Connext site has three such channels.

*Not chosen:* leave `light` in `channel_windows` (no code change; costs an indoor window and depends on key order);
role only (changes packs of sites whose rows predate a role).

## 4. Decision: `anomaly_columns` and `anomaly_detectors` are not inventory items of the pack

Re-evaluation of the 15 inventory keys after an upload of the fixture (12 header keys, ADR-034 §1.1, plus the three
of `tests/api/test_connext_roles_f1_e2e.py:57-61`; statuses as pinned there, `:84-100`, except `light`):

| Key | Role / quantity after this ADR | Status | Can answer wording hit it? |
|---|---|---|---|
| `temperature`, `humidity`, `measured_hd`, `measured_plant_temp` | `indoor_sensor`, each with a quantity | `measured` | no |
| `measured_pipe_1_temp`, `measured_pipe_2_temp` | `heating_circuit` / `pipe_temperature` | `measured` | no |
| `measured_screen_1`, `measured_leeward_vent_2` | `actuator_state` | `measured` | no |
| `calculated_heating_temp` | `setpoint` | `measured` | no |
| `outdoor_temp`, `wind_speed` | `exogenous_weather`, no quantity | `measured` | no ("wind speed" is satisfied by the key, `f1.py:162`) |
| `light` | `exogenous_weather` / `global_radiation` | `measured` expected (not run) | no longer |
| `co2` | `indoor_sensor` / `co2` | `imputed` | **yes, and correctly**: the site has no CO2 sensor; "CO2" belongs in `missing_data`. No change. |
| `anomaly_columns`, `anomaly_detectors` | `unclassified` | `unclassified` | **yes, wrongly** |

The last two are not channels. `csv_persist` writes the per-row anomaly annotation (lists of names) into
`RawReading.data` (`src/api/services/csv_persist.py:154-156`, `:396-398`), and the inventory declares every key of
`data` (`site_inventory.py:213-215`). In the name check they normalise to "anomaly columns" and "anomaly
detectors" (`f1.py:112-113`, `:131`). The pack lists detector ids, so a label such as "two anomaly detectors
flagged the same window" is plausible, and it is rejected as `unmeasured_channel`.

Change: `build_f1_evidence` drops the rows with these two keys right after it reads the inventory
(`evidence.py:213`), from a private constant in `evidence.py`. They are then in no inventory item, so the validator
cannot see them, and the model is no longer told they are channels.

*Trade-offs.*

| Option | Why not chosen |
|---|---|
| **Filter in the pack builder (chosen)** | Two lines; fixes the rows already stored in production without a data change; the pack gets smaller. Cost: a second place that knows the two field names. |
| Stop declaring them in `site_inventory` | The right clean-up, but the stored `site_channels` rows stay and keep rejecting answers until they are deleted; needs a migration or a delete, and changes `GET /channels` and the 15-key pin. Follow-up (§7, question 1). |
| Skip `unclassified` items in `_unmeasured_names` | Opens the validator for every unknown channel (ADR-034 §2). |
| Stop writing the annotation into `RawReading.data` | Other readers use it; far outside this fix. |

Keys that remain `unclassified` at this site after the change: only these two, and they no longer reach the
validator. At another site any key outside the two tables stays `unclassified` and its normalised name stays
rejected, as ADR-034 §4 describes.

Vocabulary quantities this site does not measure, so their terms stay rejected (by design, listed so the next
"unknown" analysis starts here): `co2` ("co2", "carbon dioxide"), `vapour_pressure_deficit` ("vpd", …; the site
measures humidity deficit, not VPD), `soil_moisture`, `ec`, `ph`.

## 5. Confirmed: a stored `unclassified` row for `light` is re-evaluated by the next upload

- Upload visits every key in the file's span; role, quantity, unit and location of an adapter row are rewritten
  (`site_inventory.py:349-382`).
- `apply_transition('unclassified', computed)` returns `computed` for `measured` and, since ADR-034 §3, also for
  `calibrating` (`site_inventory.py:176-189`). An event `unclassified → measured` is written.
- The daily job re-classifies `light` only when the key has rows in its window; an absent `unclassified` row is
  not touched (`site_inventory.py:35`, `:331-338`). An upload-only site needs an upload.
- A live scope that connects with a new `light` key now starts `calibrating`, not `unclassified`
  (`site_inventory.py:443-446`); an existing row is not changed by a connect.
- An operator-declared row keeps its own descriptor (`site_inventory.py:233-235`, `:353-357`).

No code change. `F1-FIX-LIGHT-QA` pins it for `light`.

## 6. Rollout

- After the deploy the pack changes at once for the annotation fields. `light` changes with the next upload that
  covers it (re-uploading the same file works).
- The evidence hash of every episode at the site then differs, so that upload re-queues the stored `unknown` rows
  (ADR-037), new and failed rows first, at most `LLM_EXPLAIN_MAX_PER_UPLOAD` per upload. With 26 unknown rows and
  the cap of 20, two uploads.
- No detector reads the inventory (ADR-026 §7): no score, alert or episode changes.
- Once `light` is `measured`, a daily run whose window lacks the key marks it `suspect` (`check:sparse`), like any
  measured channel (ADR-028 §2).

## 7. Open questions for Eugene

1. Remove the two annotation fields from the inventory itself (no declaration, delete the stored rows)? They also
   show in `GET /api/greenhouses/{id}/channels`. Recommendation: yes, as a small backend task after this fix.
2. On a site with **no** light key at all, the bare words "light", "sun", "solar" and "sunlight" pass the validator
   (only the six vocabulary terms are rejected). Recommendation: leave it; adding "light" as a term would reject
   "a light breeze".
3. If answers at this site say "VPD", they are rejected (§4). `vpd` is `derived` and can never be `measured`
   (ADR-016 §2.2). Decide only if the logs show it.

## 8. Task structure

- `F1-FIX-LIGHT` (backend-engineer), from `origin/main`: `channel_roles.py`, `evidence.py`, and new tests only in
  `tests/api/llm/test_f1_evidence.py` and `tests/api/llm/test_f1_validator.py` (CLAUDE.md: a worker may carry the
  tests of its own change). It edits no existing test.
- `F1-FIX-LIGHT-QA` (qa-engineer), stacked on `agent/F1-FIX-LIGHT` through `base_ref`, same PR: updates the
  existing pins of `light: unclassified` and adds the fixture upload → inventory → pack → validator → consumer
  tests. `depends_on` stays empty, as in ADR-034 §8: `dispatch.sh` accepts a dependency only when merged, and the
  two merge as one PR. Dispatch it after `F1-FIX-LIGHT` has a verifier PASS; do not merge the branch into its base
  before.

Both are independent of every other open task.

**Known-red tests on `agent/F1-FIX-LIGHT`** (ADR-031 §11.3 rule; found by reading, not by a run):

| Test | Why it turns red |
|---|---|
| `tests/vendors/test_channel_roles.py::test_interim_map_canonical_keys` | pins the old descriptor (`:26`) |
| `tests/api/test_site_inventory_service.py::test_refresh_declares_and_classifies` | pins `light: unclassified` (`:215`) |
| `tests/api/test_site_inventory_service.py::test_daily_zero_rows_changes_nothing` | status set contains `unclassified` (`:322-324`) |
| `tests/api/test_site_inventory_service.py::test_daily_leaves_unmeasured_statuses_untouched` | uses `light` as its unclassified channel (`:500`, `:511`, `:515`) |
| `tests/api/test_site_inventory_e2e.py::test_clearsky_upload_inventory_via_api` | `:250` |
| `tests/api/test_site_inventory_e2e.py::test_daily_refresh_keeps_imputed_channel` | `:494`, `:505`, and no daily event for `light` (`:488`) |
| `tests/api/test_site_inventory_upload_hooks.py::test_sync_upload_populates_inventory` | `:84` |
| `tests/api/test_connext_roles_f1_e2e.py::test_fixture_upload_declares_connext_roles` | `:75`, `:87`, `:223` |

Any other test counts as known-red only when its failing assertion compares the role, quantity, unit, location or
status of `light` with the old declaration; the verifier lists it and the qa task fixes it.

## 9. Consequences

- At a site with a working light sensor, answers may name light and solar radiation, and the pack shows the light
  window as weather evidence.
- The pack no longer lists `anomaly_columns` and `anomaly_detectors`.
- ADR-034 §2 "`light` stays `unclassified`" and the `light` example of ADR-034 §4 no longer hold; a pointer is
  added there.
