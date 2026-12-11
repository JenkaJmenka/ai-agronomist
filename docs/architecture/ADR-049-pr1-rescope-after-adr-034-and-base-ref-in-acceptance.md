# ADR-049: PR-1 after the interim Connext map, and the base ref in the acceptance checks of the release tasks

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-035**
> (`ADR-035-pr1-rescope-after-adr-034-and-base-ref-in-acceptance.md`, branch `claude/project-thread-jzpdws`).
> `origin/main` has its own ADR-035 ("One summary log line per `enqueue_explanations` call"); that one keeps the
> number. Mapping and reasons: `ADR-NUMBERING-2026-12-11.md`. The text below is unchanged apart from this note
> and the title number.

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-030 §4, §7, §13, §15.4 item 1; ADR-034 §2; ADR-016 §2.1; ADR-026 §3
- Tasks: `PR-1` re-scoped; acceptance wording of `PR-3` … `PR-18`, `PR-22`; a warning note on `PR-23`

**What was read, what was not run.** The architect has no shell. Files were read on the working tree (branch
`claude/project-thread-jzpdws`) on 2026-12-10; the tree was not compared with `origin/main`, and
`tasktool.py check` was not run. `src/vendors/channel_roles.py` in the tree matches what the brief says PR 241 put
on `main` (the three exact keys and `INTERIM_ROLE_PATTERNS`).

## 1. Why

`PR-1` (ADR-030 §4) was written when the interim declarer knew five keys. PR 241 (ADR-034) then added the Connext
keys to the same module on `main`, and `main` was merged into `release/detection-v2`. The two overlap: `PR-1`'s
verifier FAIL (`tasks/done/verifier-PR-1.json`) was a test that pinned `measured_plant_temp` as `unclassified`,
which ADR-034's own qa task has since changed.

Separately, ADR-030 §15.4 item 1 left open that the release tasks' acceptance checks diff against `origin/main`.

## 2. Decision: PR-1 keeps only the alias names that `main` does not map

State on `main` against the five alias tuples (`src/config.py:1220-1249`, `:1262-1268`):

| Tuple | Already declared on `main` | Still `unclassified`, or without quantity |
|---|---|---|
| `PLANT_TEMP_COLUMN_ALIASES` | `measured_plant_temp` (`channel_roles.py:56`) | `t_plant`, `plant_temp`, `canopy_temp` |
| `MEASURED_HD_COLUMN_ALIASES` | `measured_hd` (`:55`) | `humidity_deficit`, `hd`, `humidity_deficit_g_m3`, `hd_g_m3` |
| `SETPOINT_COLUMN_ALIASES` | `calculated_heating_temp` (`:57`) | `t_setpoint`, `heating_setpoint`, `setpoint_temp`, `heating_temp` |
| `VENTILATION_SETPOINT_COLUMN_ALIASES` | none | all five |
| `OUTDOOR_TEMP_COLUMN_ALIASES` | role `exogenous_weather` and location `meteo` for all four, through the substring branch (`:123-124`, `src/config.py:2913-2918`) | quantity and unit are `None` for all four |

`PR-1` adds one branch to `declare_interim`, after the exact table and the patterns and before the gas branch: a
whole key (lower-cased) that equals an entry of one of the five tuples gets the row below. The tuples are imported
from `src.config`, not copied.

| Tuple | role | quantity | unit | location |
|---|---|---|---|---|
| plant temperature | `indoor_sensor` | `canopy_temperature` | `°C` | NULL |
| measured HD | `indoor_sensor` | `humidity_deficit` | `g/m³` | NULL |
| heating setpoint | `setpoint` | `heating_temperature_setpoint` | `°C` | NULL |
| ventilation setpoint | `setpoint` | `ventilation_temperature_setpoint` | `°C` | NULL |
| outdoor temperature | `exogenous_weather` | `air_temperature` | `°C` | `meteo` |

**Dropped from PR-1**, because `main` has it: the roles of the three Connext keys; the pin change in
`tests/api/test_site_inventory_service.py` (the file leaves `files_scope`); the test that pipes stay
`unclassified` (they have a role now). Pipe, screen and vent were never in `PR-1`.

**Is anything left?** Yes, but less than the title once suggested, and the plan should say which part serves what:

- For the **stuck check and the pair checks**, only the plant-temperature and humidity-deficit names matter
  (seven keys). They matter only at a site whose file uses one of those names; at tenant_1 (Connext) the checks
  already bind without `PR-1`.
- The two **setpoint** tuples and the **outdoor quantity** are read by no pair or stuck check. They give the F1
  pack and the relation model's inputs (`PR-19`) a declared channel. They stay in `PR-1` because the brief names
  them as remaining work and they were in the task from the start; they are not new work.

Choices:

| Choice | Chosen | Alternative and its cost |
|---|---|---|
| Heating setpoint quantity | `heating_temperature_setpoint`, the name on `main` (ADR-034 §2) and in the research table | `heating_setpoint` (old `PR-1` text): two names for one quantity |
| Ventilation setpoint quantity | `ventilation_temperature_setpoint`, parallel to the heating name; the aliases are temperatures (`calculated_ventilation_temp`) | `ventilation_setpoint`, the old `PR-1` text and the word in the brief: shorter, but the two setpoints would then follow two naming rules. Nothing reads the name yet, so it is one word to change back |
| Outdoor quantity | `air_temperature` with role `exogenous_weather` and location `meteo` (the brief; the F1 golden packs already describe an outside channel so, `tests/api/llm/test_f1_golden_packs.py:53`) | `outdoor_temperature` (research table, `tenant_1_s_roles.json:18`): keeps "air_temperature" for indoor probes only. Cost of the chosen name: a consumer that selects by quantity without the role would take a weather probe for a greenhouse probe. The planned selectors take the role too (`PR-2` `by_quantity(bindings, role, quantity)`, `PR-9`, `PR-19`). ADR-016 §2.1 "an outdoor temperature is never stored as `air_temperature`" is about the channel-key fallback of `csv_adapter.py`, which this does not touch |
| Keep the outdoor quantity in `PR-1` at all | Yes | Drop it: one test file less in scope (`tests/api/test_connext_roles_f1_e2e.py:76` pins quantity `None`). Kept because the brief names it |
| Where the rule lives | A data table in the interim declarer, exact keys only | Extending `INTERIM_ROLE_MAP` with copies of the alias values: two lists to keep equal |

**Amends ADR-034 §2**, "Index only": that bullet says a ventilation setpoint stays `unclassified`. After `PR-1` a
key that *equals* one of the ventilation aliases is `setpoint`. Every other statement of ADR-034 §2 stands:
`INTERIM_ROLE_MAP` and `INTERIM_ROLE_PATTERNS` are not changed and are read first.

**Known effect on F1** (same kind as ADR-034 §4): a measured outdoor channel with quantity `air_temperature`
counts as "temperature is measured on this site" for the vocabulary check (`f1.py:155-168`). The inventory-name
check still rejects the bare key of an unmeasured indoor channel (`f1.py:123-131`). The evidence hash of episodes
at a site with an outdoor temperature changes after the next refresh; stored explanations are not re-driven.

**Test outside the worker's usual area.** `tests/api/test_connext_roles_f1_e2e.py` is qa-engineer's file; it is in
`PR-1`'s `files_scope` for one entry of `DESCRIPTORS`, as the test of the worker's own change (CLAUDE.md, "File
ownership"). The first `PR-1` failed for exactly such a pin left out of scope.

## 3. Decision: release tasks name their base ref in diff checks

In the acceptance criteria of `PR-3`, `PR-4`, `PR-5`, `PR-6`, `PR-7`, `PR-8`, `PR-9`, `PR-10`, `PR-12`, `PR-13`,
`PR-14`, `PR-15`, `PR-16`, `PR-17`, `PR-18` and `PR-22`, every `git diff origin/main …` check now reads
`git diff the base ref (AGENT_BASE_REF; origin/release/detection-v2 for these tasks) …`. Nothing else in those
criteria changed. The new `PR-1` criteria use the same words.

Not changed, on purpose:

- `PR-11`: its base is `agent/PR-10` and its check already says so.
- `PR-19`, `PR-20`, `PR-21`, `PR-23`: already written with `<base>`, "the base ref named in your brief".
- `PR-G0` … `PR-G4`: gate rows land on `main` (ADR-030 §15.1), so `origin/main` is their base.
- Every `origin/main` that is not a diff base: the gate reads `git show origin/main:docs/architecture/…`
  (`PR-16`, `PR-19`, `PR-21`, `PR-23`), and "the file on `origin/main`" in `PR-17`, `PR-18`, `PR-G*`.
- `PR-2`: passed.

*Trade-off.* The words are not a runnable ref; the verifier substitutes the value from its brief. A per-task
`base_ref` field would be runnable, but ADR-030 §15.2 rejected it (22 edits now and again at the release merge,
and it would replace `PR-11`'s own base).

This closes ADR-030 §15.4 item 1.

## 4. Open points

1. **`PR-23` is stale since ADR-034 and was not re-planned here.** Its spec says the interim declarer leaves the
   pipe, screen and vent keys `unclassified`; its acceptance test `test_untagged_file_in_fresh_scope_keeps_interim_roles`
   expects `measured_pipe_1_temp` to be `unclassified`, which is false on `main`. More than wording is affected:
   ADR-034 already gives five of `PR-23`'s six channels a role, so `PR-23` now adds the meteo light, the
   compartment locations, `vendor_field` and the "a declared row is not downgraded" rule. Whether that is still
   the right task is a decision for a separate architect goal. A warning was added to the task's `notes`; nothing
   else in it changed.
2. **`PR-13` depends on `PR-1`** "so the scratch inventory gives the plant-temperature and humidity-deficit columns
   a role". At tenant_1 those roles now come from ADR-034. The dependency is harmless but no longer needed; it was
   left as it is.
3. **ADR-030 §4, "Honest limit"**, still says only three keys have a scorable role. A pointer to this ADR and to
   ADR-034 was added there; the paragraph was not rewritten.
4. **`heating_setpoint` in other tasks.** The brief asks to rename the quantity in `PR-9`, `PR-13` and any other
   task. Only `PR-1` named it; `PR-9` and `PR-13` do not, so they have no such change. (`heating_setpoint` also
   remains a *column alias* in `src/config.py:1222`; that is a key, not a quantity.)
