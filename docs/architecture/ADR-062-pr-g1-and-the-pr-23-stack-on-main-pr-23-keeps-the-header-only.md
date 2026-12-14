# ADR-062: Gate PR-G1 and the PR-23 stack on `main`; PR-23 keeps the Connext header only

- Status: Proposed (2026-12-14). §1 and §2 are findings. §4 changes what Eugene approved on 2026-12-14 and
  needs his read before `PR-23` is dispatched. No build was started.
- Date: 2026-12-14
- Deciders: Eugene (2026-12-09: "Go for humidity only, then re-decide"; 2026-12-14: yes to recording gate `PR-G1`
  and to building `PR-23`, as given in the architect's brief); architect (everything else here)
- Related: ADR-029 §10; ADR-030 §4.1, §12, §13; ADR-033; ADR-034; ADR-038; ADR-039 §10.3; ADR-049; ADR-045
- Tasks: `PR-23` re-scoped. Text added to `PR-G1`, `PR-1` … `PR-6`, `PR-19`, `PR-20`. No task added or removed.
  No `status`, `passes` or `attempts` changed. No record that is `done` was touched.

## 0. What was read, what was not run

The architect has no shell and no git command. Everything below was read in the working tree on 2026-12-14:
branch `claude/project-thread-xdhvp4` at `e1ccc45`, which is `origin/main` (`50822bc`, `.git/logs/HEAD`) plus one
commit of this thread ("ADR-061 …, tasks SN-1..SN-6"). That commit was not diffed; it is assumed to touch only
ADR-061 and `.agents/tasks.json`. "On `main`" below means "in this tree".

Not read: `origin/release/detection-v2`, `origin/claude/project-thread-jzpdws` and their `.agents/tasks.json`
(git objects cannot be opened); PR 273 itself (merge commit or squash is unknown); any verdict file of a `PR-*`
task (`tasks/done/` holds none on this machine). No test and no `tasktool.py check` was run.

## 1. Gate `PR-G1` is already recorded on `main`

| What `PR-G1` must write | State on `main` |
|---|---|
| ADR-029 `## 10. Outcome` | Present, `ADR-029…md:501-611`: "Recorded by gate PR-G1 on 2026-12-09", verdict pass, `boosted_trees:S-roles:12h:m0.95:d0`, k 2.25, the four family lines, the response result, RR-4 beside it. Status line `:3`: "Adopted for product planning: humidity channels only, shadow mode (2026-12-09)" |
| ADR-030 §12, row `PR-G1` | Present, `ADR-030…md:400`: `go`, `Eugene, 2026-12-09`, his words "Go for humidity only, then re-decide", boosted_trees, S-roles, humidity only, shadow, re-decide after two weeks of shadow data, the pass rests on `humidity_offset` alone |

Read against the `PR-G1` acceptance greps (not run): the row matches `^\| PR-G1 \| go \| Eugene, 20..-..-.. \|` and
holds `boosted_trees`, `S-roles`, `humidity only`, `shadow` and `two weeks`. The gate checks of `PR-19` and `PR-23`
read the same row.

**Eugene's yes of 2026-12-14** (brief: record gate PR-G1, his go of 2026-12-09: relation detector for humidity
only, shadow mode, re-decide after two weeks of shadow data) confirms the row as it stands. It adds no limit and
removes none, so **neither ADR-029 nor ADR-030 is edited**. This section is the record of the confirmation.

What is missing is the task record only: `PR-G1` is `todo`, `passes: false` in `.agents/tasks.json` on `main`.
The `PR-G1` record now says that both edits exist and that an empty diff is the expected result of a run (§3).

## 2. State of `src/` for each `PR-*` task

`.agents/tasks.json` on `main` shows `PR-1` … `PR-16`, `PR-22`, `PR-G1` and `PR-G3` as `todo`. The code says
otherwise. "Built" means the files the task names exist and hold what the task describes at the lines given; it
does not mean a verifier PASS was seen here.

| Task | Record | State on `main` (read 2026-12-14) |
|---|---|---|
| PR-G0, PR-0 | done | Not re-read |
| PR-1 | todo | **Built, as re-scoped by ADR-049**, not as the record on `main` describes it: `INTERIM_ALIAS_ROLES`, `src/vendors/channel_roles.py:112-136`, read in `declare_interim` `:166`; tests `tests/vendors/test_channel_roles.py:113-178`. The record still holds the text of 2026-12-09 (it expects `light` and the pipes `unclassified`, which is false since ADR-034 and ADR-038) |
| PR-2 | todo | Built: `src/models/site_detection/contracts.py`, `selection.py`, `budget.py`, `registry.py`; `src/config.py:3002-3051` |
| PR-3 | todo | Built: `alembic/versions/039_site_detectors.py` (renumbered from 037, ADR-053), `src/api/services/site_detector_store.py` (files exist; not read inside) |
| PR-4 | todo | Built: `src/api/services/site_detection_data.py`, `tests/api/test_site_detection_data.py` (exist; not read inside) |
| PR-5 | todo | Built: `src/api/services/site_detection_runner.py` (`bindings_from_inventory` `:176`, `run_site_detectors` `:828`) |
| PR-6 | todo | Built: `site_detection_settings.py`, `site_detection_timer.py:121`; upload calls `cold_run_upload.py:427-452` and `upload_consumer.py:705-730`; lifespan `src/api/main.py:187-193`; `tests/api/test_site_detection_triggers.py:97-387` |
| PR-7 | todo | Built: `stuck_tolerant.py`, registry `:17`, `src/config.py:3139-3140` |
| PR-8 | todo | Built: `residual_rule.py`, `response.py`, `src/config.py:3103-3121` |
| PR-9 | todo | Built: `pair_checks.py`, registry `:18-20` |
| PR-10, PR-11 | todo | PR-10 built: `src/api/routes/site_channels.py:80`, `:115`. PR-11 (OpenAPI snapshot) not checked |
| PR-12, PR-13 | todo | Built: `tests/research/product/run_product_stuck.py`, `run_product_pairs.py`; `tests/research/results/product_stuck.*`, `product_pairs.*` |
| PR-14 | todo | Test files exist (`tests/api/test_site_detection_agreement.py`, `test_site_detection_invariance.py`); not read inside |
| PR-15 | todo | Built: `src/api/services/site_detection_alerts.py` |
| PR-G3 | todo | Recorded: ADR-030 `:402`, `go`, Eugene, 2026-12-10 |
| PR-16 | todo | Built: `src/config.py:3046-3051`, `stuck_tolerant` and `pair_air_canopy` are `True` |
| PR-17 | failed | Cancelled; replaced by `SDX-1`, `SDX-2` (ADR-056), both done |
| PR-18 | todo | **Not built**: neither test file it names exists. `tests/api/llm/test_f1_site_detectors.py` is `SDX-3`'s |
| PR-22 | todo | Built: `web/features/operations/components/UploadPanel.tsx` holds both test ids; `UploadPanel.test.tsx` exists |
| PR-19 | todo | **Not built**: no `relation_residual` anywhere under `src/`; the registry holds four kinds |
| PR-20 | todo | **Not built**: no `run_product_relation.py`, no `product_relation.*` |
| PR-G4, PR-21 | todo | Open; depend on `PR-20` and the two shadow weeks |
| PR-G2 | todo | Row open (ADR-030 `:401`). `lstm_recall.json` and `lstm_hour_input.json` exist, so it can be decided. Not part of this goal |
| PR-23 | todo | **Not built**: no `src/vendors/connext_*.py`, no `header_columns` under `src/`. But its purpose is on `main` under other ids: §4.1 |

**Built under other ids.** The roles `PR-23` was planned to declare are given by the interim declarer since
`F1-FIX-ROLES` (ADR-034: plant temperature, humidity deficit, heating setpoint, pipes, screen, vents),
`F1-FIX-LIGHT` (ADR-038: `light`) and `PR-1` (ADR-049: alias names). All three are on `main`.

## 3. Why `PR-23` cannot be dispatched today, and what fixes it

`dispatch.sh worker PR-23` checks each dependency twice (`scripts/agents/dispatch.sh:130-147`): `passes` is `true`
in `.agents/tasks.json`, and the local branch `agent/<dep>` is an ancestor of the base ref. For `PR-G1`, `PR-1`
and `PR-6` both checks fail here:

1. The records are `todo` / `passes: false` (§2). The release thread kept its own `.agents/tasks.json`; its task
   states did not reach `main` with PR 273.
2. This checkout has no local `agent/PR-*` branch (`.git/refs/heads/agent/` holds `F2-15` … `F2-17` only). The
   remote ones exist (`origin/agent/PR-1`, `PR-5`, `PR-6`, `PR-G1`). If PR 273 was a squash, they are not
   ancestors of `origin/main` at all (ADR-030 §15.3).

| Option | For | Against |
|---|---|---|
| **A. Bring the records of the release thread to `main` (recommended)**: the orchestrator writes the two old task files where the architect can read them (`git show origin/claude/project-thread-jzpdws:.agents/tasks.json` and `git show origin/release/detection-v2:.agents/tasks.json`, into `tasks/logs/`); one architect pass copies the text of the built `PR-*` records and the missing records (`PR-8M`, `PR-16T`, `PR-16R`, `REL-*`, `RD-*`, `CTX-*`, `RR-9`, `QA-A8`); the orchestrator sets `status`, `passes`, `attempts` from the same files with `tasktool.py update`; then `git branch agent/<dep> origin/agent/<dep>` for the three dependencies | The plan on `main` becomes true again. No task is verified twice. `PR-1`'s record stops describing a task that was never built that way | Needs Eugene's yes: `passes: true` is then set from a verdict recorded on another branch, not from a verdict file on this machine (CLAUDE.md rule 4). The ancestor check still fails after a squash merge; that is a `dispatch.sh` matter (devops-lead) |
| B. Run worker and verifier again for `PR-G1`, `PR-1`, `PR-5`, `PR-6` on `main` | Uses the loop as it is | The workers have nothing to build; `PR-1`'s acceptance on `main` is false against the code (§2), so its verifier fails; the dependency check of each of these tasks fails the same way one level down |
| C. Empty `PR-23`'s `depends_on` and rely on its own gate checks | `PR-23` dispatches at once | Hides the stale records; the next task (`PR-19` needs `PR-8`, `PR-9`) meets the same wall |

Not decided here: the architect does not set `passes` (agent file) and CLAUDE.md rule 5 forbids a fallback. The
`depends_on` of `PR-23` stays `PR-G1`, `PR-1`, `PR-6`, as the brief states it. Until option A or another choice by
Eugene, `PR-23` is planned and not dispatchable.

`PR-G1` alone: its record now says that both edits are on `main`, that the worker compares and changes nothing,
and that an empty diff passes the last criterion. Under option A it is not dispatched again.

## 4. `PR-23` re-scoped

### 4.1 Two findings

**F1. The inputs of the humidity relation model are already declared.** `PR-23` was written on 2026-12-09, when
the interim declarer knew `temperature`, `humidity`, `co2`. On `main` today it gives every channel of the Connext
header a role (`src/vendors/channel_roles.py:65-128`):

| Key | `declare_interim` on `main` | `PR-23` as written | S-roles table of the spike |
|---|---|---|---|
| `light` | `exogenous_weather` / `global_radiation` / unit None / `meteo` | the same | same role, quantity |
| `measured_plant_temp` | `indoor_sensor` / `canopy_temperature` / `°C` / None | the same, location `compartment:1` | same role, quantity |
| `measured_pipe_<n>_temp` | `heating_circuit` / `pipe_temperature` / `°C` / `circuit:<n>` | the same | same |
| `measured_screen_<n>` | `actuator_state` / `screen_position` / `%` / None | the same, location `compartment:<n>` | same |
| `measured_leeward_vent_<n>` | `actuator_state` / `vent_position` / `%` / None | the same, location `compartment:<n>` | same |

(S-roles: `tests/research/relation/tables/tenant_1_s_roles.json:7-16`.) `PR-19` binds inputs by role and status,
not by location. So for the relation detector `PR-23` now adds nothing. Its `METEO` condition has no effect
either: a tagged light column without `METEO` is not returned by the Connext rule and then gets the same interim
row. What `PR-23` would still change is `location` on three families and `vendor_field`.

**F2. The location change would switch off an approved alert.** `pair_air_canopy` binds a canopy temperature and
an air temperature **of one location** (`src/models/site_detection/pair_checks.py:149-180`, `:485`; the runner
passes the stored location, `site_detection_runner.py:188`). Today both are NULL at a Connext site, the pair is
bound, and its alerting is on (gate `PR-G3`, `src/config.py:3049`). `PR-23` as written sets the plant temperature
to `compartment:1` and leaves the greenhouse temperature at NULL (ADR-030 §4.1, "keep their interim descriptor").
After the first tagged upload the pair would be `inactive` (`missing: indoor_sensor/…`), silently. That is not
"shadow only". ADR-039 §10.3 saw the location change (test pins, one more re-ask wave) but not this.

### 4.2 Decision

| Option | For | Against |
|---|---|---|
| 1. Build `PR-23` as written | It is what was approved | F2: unbinds `pair_air_canopy` at every Connext site. Rejected |
| 2. As written, and also give greenhouse temperature, humidity and humidity deficit their compartment | Locations become true; pairs stay bound when all columns arrive in one tagged file | A file that carries only part of the columns splits the locations again; changes the location of channels bound by two alerting kinds, so it needs its own go; changes the F1 pack of every channel (one more re-ask wave; pins of `tests/api/test_connext_roles_f1_e2e.py:67-83`); no detector needs it today |
| 3. The role table without any location change | Close to the approved text | A second table that must equal the interim one row by row and decides nothing (F1); ADR-049 §2 rejected such copies |
| **4. Keep the original header as `vendor_field`; change no role, quantity, unit or location (chosen)** | No detector binding, no F1 pack and no evidence hash changes, so no stacked qa task and no re-ask wave. `vendor_field` gets its first writer (ADR-026 §1 left it NULL "until P1a"); the F2 mapping pack already reads it (`src/api/services/llm/f2_evidence.py:101`, `:109`). The S-roles agreement becomes a test on `main` | Smaller than what Eugene said yes to: no role is declared from the header. A tagged light column that is not the meteo sensor is still declared outdoor radiation (the trade-off ADR-038 §2 accepted) |
| 5. Drop `PR-23` | Nothing to build | `PR-19` and `PR-20` depend on it; the agreement with the spike's table stays unpinned |

`PR-23` after the re-scope (the record holds the full text):

- `src/vendors/connext_headers.py`: `connext_vendor_fields(header_columns)` maps the channel key to the original
  header, for headers that end with `[connext2:<tag>]`; the key comes from the same two functions
  `parse_raw_rows` uses (`csv_adapter.py:361`, `:398`, called at `:505`).
- The upload hands its header columns to `refresh_site_inventory` (sync: a small header reader beside
  `_calibrate_ranges_from_head`; async: job payload key `header_columns`). The refresh writes `vendor_field` for
  those keys and no longer replaces a stored `vendor_field` by NULL (`_apply_descriptor`, `site_inventory.py:423-430`,
  does that on every refresh today). Role, quantity, unit and location still come from `declare_interim` alone.
  Operator rows are not written, as today.
- `_calibrate_ranges_from_head` keeps its signature: three callers are outside the task
  (`scripts/shadow_compare_cold_start.py:210`, which has no owner row; `tests/api/test_lstm_switch_upload.py:87`;
  `tests/workers/test_stuck_async_parity.py:613-619`).
- A test compares the inventory's roles for the July fixture header with the spike's S-roles table and lists the
  known differences (`rain`, `measured_hd`, `outdoor_temp`, `wind_speed`).

Superseded: the role table and the precedence rule "this upload's Connext declaration > stored vendor declaration
> interim" of ADR-030 §4.1; the stacked qa task ADR-039 §10.3 asked for (no pin changes). The unit ruling of
ADR-039 §10.3 stands and is met: `light` keeps unit None. ADR-030 and ADR-039 were not edited.

### 4.3 Consequences

- The relation detector gets its inputs from the interim map. `PR-23` is no longer on its functional path; it
  stays in `depends_on` of `PR-19` and `PR-20` until Eugene says otherwise (§6, question 2).
- At a Connext site the F2 mapping pack carries the original header for context and target channels once F2 is
  switched on (`LLM_F2_ENABLED`, default off). The header passes the egress guard like every pack field; a tag
  that holds a site's own id makes that pack fail closed. The F2 hold-out figures (`F2-11`) were measured without
  stored headers.
- Compartment locations stay unknown. They belong to the full ADR-016 P1a, together with the rule that all indoor
  channels of a compartment are declared in one step (option 2).
- `PR-20`'s report compares the product's channel set with S-roles; the difference is `rain` and the humidity
  deficit, as before.

## 5. Order

Nothing remains to **build** before `PR-23`.

| # | Step | Owner | Needs from Eugene |
|---|---|---|---|
| 1 | `PR-G1`: recorded on `main` (§1) | architect | Nothing more: his yes of 2026-12-14 is recorded in §1 |
| 2 | `PR-1`, `PR-5`, `PR-6`: built on `main` (§2) | backend-engineer | Nothing to build |
| 3 | Task records and local `agent/*` branches (§3) | orchestrator, then one architect pass | Yes or no to option A: take `passes` for the built tasks from the release thread's task file |
| 4 | `PR-23`, re-scoped (§4.2). Size S. Base `origin/main` | backend-engineer | Yes to the re-scope, or his choice of option 2 or 5 |
| 5 | `PR-19` (ml-engineer, L), then `PR-20` (qa-engineer, M; needs `PASS1_TENANT_CSV`) | as named | His go for `PR-19` when step 4 is in `main`; not asked today |

The two shadow weeks start when `PR-19` is in production and a site with a humidity channel has 4 clean weeks and
new rows (ADR-033 §9 item 4). At tenant_1 new rows come from uploads only.

## 6. Open points

1. **Records (§3).** Option A, B or C.
2. **Is `PR-23` still wanted before `PR-19`?** Functionally `PR-19` no longer needs it (F1). Keeping the
   dependency costs one S task before the relation detector starts. Architect's advice: keep `PR-23` (the
   agreement test protects the inputs `PR-19` rests on), but allow `PR-19` to start in parallel by removing
   `PR-23` from its `depends_on`; `PR-20` keeps it. Not changed without Eugene's word.
3. **Compartment locations** (option 2): not planned. Needs a decision that it may touch channels bound by
   alerting detectors.
4. **Stale ADR numbers in code.** `src/vendors/channel_roles.py:1`, `:11`, `:112`, `:153` still say "ADR-035" for
   what is ADR-049 (`ADR-NUMBERING-2026-12-11.md` §5). `PR-23` does not edit that file.
5. **Two files carry the number 057** in `docs/architecture/`. Not touched here.
6. **`PR-18` and `PR-G2`** are open and independent of this stack (§2).
