# ADR-026: Site channel inventory (ADR-016 phase P1b)

**Status:** Proposed (2026-12-09)
**Scope:** `site_channels`, `site_channel_events` (`alembic/`, `src/db/`), an interim channel declarer
(`src/vendors/`), the inventory service and its three triggers (`src/api/services/`, `src/workers/`,
`src/live/`, `src/api/main.py`), a read API (`src/api/routes/`), two measurement-check constants (`src/config.py`).
**Related:** ADR-016 §2 (inventory) and §6 (plan, rows P1a–P1d), ADR-018 §4.1 (`inventory` in the evidence pack)
and §11 (F1-b..F1-d wait for P1b), ADR-014 (`LEGACY_*` flags), ADR-009 §0.3 (single API replica).

ADR-016 decided *what* the inventory is. This ADR records the decisions that ADR-016 left open or that the
current code forces, so P1b can be built now. It changes no detector and no alert.

## 0. Facts on `main` (read 2026-12-09)

- **Migration 033 is taken.** ADR-016 §2.3 named migration 033 for `site_channels`. ADR-018 used 033
  (`anomaly_episodes.path`), 034 (drift-watch path repair) and 035 (`episode_explanations`). The latest revision is
  `alembic/versions/035_episode_explanations.py` (`revision = "035"`).
- **P1a is not merged.** No role taxonomy or vendor role map exists in `src/vendors/` or `src/live/sources/`
  (no `indoor_sensor`, `ChannelDescriptor` or role map anywhere in `src/`). The outdoor → temperature fallback is
  still in `csv_adapter.py:151-156`. P1a is not a task in `.agents/tasks.json`.
- **P1c is not merged.** `src/config.py` has no measurement-check threshold. It has `FLATLINE_IDENTICAL_STEPS`
  (`:1201`, a detector constant) and `OOB_LIMITS` (`:1601`).
- **`raw_readings.data` keys are honest.** `parse_raw_rows` keeps every numeric column under its cleaned key
  (`csv_adapter.py:425-539`); only exact Connext aliases become canonical names (`_RAW_COLUMN_ALIASES`,
  `:374-395`: `measured_greenhouse_temp` → `temperature`, `light_intensity` → `light`). The outdoor-temperature
  fallback acts on `sensor_readings` only (`_smart_column_map`, `:250-273`), so an outdoor column keeps its
  own key in `raw_readings`. Live writes the full `event.channels` dict, including the derived `vpd`
  (`src/live/persistence.py:173-199`, `src/live/derived.py:15-30`).
- **No scheduler exists.** Nothing in `src/` runs on a timer except the worker's MQ watchdog
  (`src/workers/main.py:274-288`) and the live tasks. Worker replicas are 2–4 competing consumers
  (`docs/deployment/railway.md:56`, `:94-97`). The API is one replica by constraint (`CLAUDE.md`, ADR-009 §0.3).
- **Precedent for a post-upload pass over stored rows:** drift watch runs after persistence on both upload paths,
  reading `raw_readings` over the upload span and swallowing its own errors
  (`src/api/services/cold_run_upload.py:378-386`, `src/workers/upload_consumer.py:611-622`,
  `src/api/services/drift_watch_service.py:212-225`, `:255-288`).

## 1. Migration 036

Decision: the two tables come in **migration 036** (`down_revision = "035"`), not 033. If another migration
merges first, the later PR renumbers; `alembic heads` must show one head.

`site_channels` — primary key `(tenant_id, greenhouse_id, channel_key)`:

| Column | Type | Note |
|---|---|---|
| `tenant_id`, `greenhouse_id` | String(255), NOT NULL | Every query filters both |
| `channel_key` | String(255), NOT NULL | The key in `raw_readings.data` (§0), or a canonical name for an imputed channel |
| `role` | String(32), NOT NULL, default `unclassified` | ADR-016 §2.1 vocabulary. No CHECK: P1a may add roles |
| `quantity`, `unit`, `location` | String(64), String(32), String(64), nullable | |
| `vendor_field` | Text, nullable | NULL until P1a's vendor maps carry it (§3) |
| `declared_by` | String(16), NOT NULL, default `adapter`, CHECK in (`adapter`, `operator`) | |
| `status` | String(16), NOT NULL, CHECK in the 11 values of §4.1 | |
| `status_reason` | Text, nullable | |
| `metrics` | JSON, nullable | §4.2, no NaN or inf (stored as null) |
| `first_seen`, `last_seen` | DateTime(tz), nullable | First and last finite sample seen by any refresh |
| `calibrated_from`, `calibrated_to` | DateTime(tz), nullable | Span of the refresh that last decided the status |
| `operator_override` | JSON, nullable | Written by ADR-016 P3, stored as is here |
| `created_at`, `updated_at` | DateTime(tz), NOT NULL, server default now | |

`site_channel_events` — append-only:

| Column | Type | Note |
|---|---|---|
| `id` | Integer PK autoincrement | |
| `tenant_id`, `greenhouse_id`, `channel_key` | as above, FK to `site_channels` ON DELETE CASCADE | |
| `old_status` | String(16), nullable | NULL on the first declaration |
| `new_status` | String(16), NOT NULL | |
| `reason` | Text, nullable | |
| `trigger` | String(16), NOT NULL, CHECK in (`upload`, `live_connect`, `daily`, `operator`) | `operator` is reserved for P3 |
| `occurred_at` | DateTime(tz), NOT NULL, server default now | |

Index `(tenant_id, greenhouse_id, occurred_at)` on the events. The status CHECK carries the whole vocabulary now,
so P1c adds statuses to the classifier without a migration.

## 2. Channel key: `raw_readings` keys, not `sensor_readings` columns

Decision: a channel is a key of `raw_readings.data`, plus the canonical name of a channel that the upload header
pass reports as imputed (`detect_optional_sensor_presence`, `csv_adapter.py:276-282`). Reason: the raw keys are
what the site really sends, they include every extra column, and they are untouched by the cross-role fallback
(§0). `sensor_readings` columns are always the four canonical names, with fabricated values (ADR-016 §1.1).

## 3. Declaration without P1a: one interim declarer behind the P1a contract

Decision: P1b adds `src/vendors/channel_roles.py` with the ADR-016 §2.1 vocabulary, a frozen
`ChannelDescriptor` (`channel_key`, `role`, `quantity`, `unit`, `location`, `vendor_field`, `declared_by`) and
`declare_interim(channel_keys)`. It maps by exact key from one data table, `INTERIM_ROLE_MAP`:

| Key | role / quantity / unit / location |
|---|---|
| `temperature` | `indoor_sensor` / `air_temperature` / `°C` / NULL |
| `humidity` | `indoor_sensor` / `relative_humidity` / `%` / NULL |
| `co2` | `indoor_sensor` / `co2` / `ppm` / NULL |
| `vpd` | `derived` / `vapour_pressure_deficit` / `kPa` / NULL |
| `light` | `unclassified` / NULL / `W/m²` / NULL |

Keys not in the table: `gas` (quantity = the key) when `is_gas_column` is true
(`src/dashboard/components/sensor_columns.py:61`, read only; the table wins, so `co2` is never `gas`); else `exogenous_weather` with location `meteo` when
`is_exogenous_weather_column` is true (`src/models/cold_run_detector.py:62-70`); else `unclassified`.
`vendor_field` is NULL for every key.

- **`light` is `unclassified`.** At tenant_1 the canonical `light` is the METEO sensor (ADR-016 §1.5), and nothing
  in the key says indoor PAR or outdoor radiation. Precision first (ADR-016 §2.1, user decision 3): an unknown
  role is not scored and is listed as not watched.
- **The two substring helpers are used for declaration only**, which ADR-016 §1.4 allows ("acceptable for
  declaration"). They give the same answer F1-b's spec already uses for its `weather` section, so the pack and
  the inventory agree.
- **P1a replaces `declare_interim`** with vendor role maps that return the same `ChannelDescriptor`. No other
  P1b code changes then. A row with `declared_by = 'operator'` is never overwritten by any declarer.

This is the dependency on P1a: P1b works without it, and P1a improves the roles of `light`, `measured_hd`,
pipe and plant temperatures, setpoints and actuators, which stay `unclassified` until then.

**Amended by ADR-034 (2026-12-09):** seven Connext keys (`measured_hd`, `measured_plant_temp`,
`calculated_heating_temp`, pipe temperatures, screens, vents) get a role in the interim declarer, and a status of
`unclassified` or `derived` is no longer held when the computed status is `calibrating` (§4.4). `light` stays
`unclassified`. P1a still replaces the interim tables.

## 4. Measurement check: minimal defaults, P1c calibrates

Decision: **minimal defaults, not a stub.** P1b computes every statistic of ADR-016 §2.2 that needs no threshold and
stores it in `metrics`; it decides a status only by exact rules plus one span constant. Everything that needs a
tuned threshold is P1c.

### 4.1 Statuses

The CHECK vocabulary: `measured`, `placeholder`, `flatlined`, `sparse`, `duplicate`, `derived`, `imputed`,
`unclassified`, `absent` (ADR-016 §2.2), plus `calibrating` and `suspect` (ADR-016 §2.4).

The P1b classifier (`classify`), first match wins:

1. role `unclassified` → `unclassified`
2. role `derived` → `derived`
3. upload, and the key is in the header pass's `imputed_channels` → `imputed`
4. no finite sample in the span → `sparse`
5. channel span < `SITE_INVENTORY_MIN_DECISION_SPAN_HOURS` → `calibrating`
6. exactly one distinct finite value → `placeholder`
7. otherwise → `measured`

Channel span = last finite timestamp − first finite timestamp + the channel's median positive sample interval
(so 288 samples at 5 min count as 24 h). P1b never computes `flatlined`, `duplicate`, or a threshold-based
`sparse`/`placeholder`/`derived`; it never writes `absent` (operator only, P3).

### 4.2 Metrics (always stored, never a status input in P1b except rules 4–6)

`span_start`, `span_end`, `row_count` (rows in the span), `finite_count`, `coverage_ratio`
(`finite_count / row_count`), `span_hours`, `distinct_values`, `mode_value`, `mode_share`,
`longest_constant_run`, `min_nonzero_step`, `diff_robust_std` (1.4826 × MAD of first differences), `min`, `max`,
`mean`, and `oob_share` (share outside `OOB_LIMITS[key]`; null when the key is not in `OOB_LIMITS`). P1c turns these
into thresholds; F2 (ADR-018 §9.2) reads them.

### 4.3 Constants (ml-engineer, `src/config.py`)

| Constant | Default | Why |
|---|---|---|
| `SITE_INVENTORY_MIN_DECISION_SPAN_HOURS` | 24.0 | ADR-016 §2.2: placeholder, imputed, duplicate and flatline are decidable in 1 day |
| `SITE_INVENTORY_DAILY_WINDOW_HOURS` | 26.0 | The daily refresh's trailing window: the 24 h span plus 2 h slack for edge samples and a late run, so a full day of samples always meets rule 5 |

They are defaults, not calibrated values. P1c owns them from then on.

### 4.4 Transitions (ADR-016 §2.4)

`apply_transition(current, computed)`:

| Current | Computed | Stored | Event |
|---|---|---|---|
| none (new row) | any | computed | yes, `old_status` NULL |
| `measured` or `suspect` | `placeholder`, `sparse`, `flatlined`, `duplicate` | `suspect`, reason `check:<computed>` | when the status changes |
| `suspect` | `measured` | `measured`, reason `recovered` | yes |
| `absent` | `measured` | `measured` | yes |
| `absent` | anything else | `absent` | no |
| any | `calibrating`, while current is not `calibrating` | current | no |
| `measured` or `suspect` | `imputed` | current (the file lacks the channel; that says nothing about the sensor) | no |
| any other | computed | computed | when the status changes |

A measured channel is never downgraded silently and never to `absent`. Raising the dropout or stuck finding on a
`suspect` channel (ADR-016 §2.4) is detection wiring and belongs to P2b; P1b records the event that P2b and the
coverage view read.

## 5. Triggers

One function does the work: `refresh_site_inventory(db, *, tenant_id, greenhouse_id, span_start, span_end,
trigger, imputed_channels=())` in `src/api/services/site_inventory.py`. It reads `raw_readings` over the span with
the drift-watch filter (non-synthetic sources), declares, computes metrics in `asyncio.to_thread`, applies §4, and
writes rows and events inside a SAVEPOINT (`db.begin_nested()`), so a failure rolls back only its own work and
never the caller's transaction. It logs and swallows every exception (ADR-028 §3 adds `raise_on_error`, which the
daily run sets so a failed scope is not counted). Channels it touches:

- **upload:** keys present in the span plus `imputed_channels`. Existing channels absent from the file are not
  touched (a partial export says nothing about them).
- **daily:** keys present in the window plus every existing channel of the greenhouse; an existing `measured`
  channel with no finite sample in the window becomes `suspect` (reason `check:sparse`). A greenhouse with zero
  rows in the window is skipped entirely: an upload-only site would otherwise turn every channel `suspect` every
  day. **Amended by ADR-028 §2 (2026-12-09):** of the existing channels with no key in the window, only those stored
  as `measured`, `suspect` or `calibrating` are touched; the others are left as they are.

### 5.1 Upload

Both upload paths call it right after `run_drift_watch_shadow`, under the same persistence gate and with the same
span (`_dw_start`, `_dw_end`): `cold_run_upload.py:378-386` and `upload_consumer.py:611-622`. A file shorter than
one LSTM sequence has no span there and gets no refresh; the next upload or daily run covers it.

**Amended by ADR-028 §1 (2026-12-09):** the refresh no longer uses the drift-watch span. Its span is the first and
last raw timestamp of the upload, because the sequence span starts `seq_len - 1` rows late and kept a one-day file
at `calibrating`. The call stays in the same place and under the same gate.

### 5.2 Live connect

`LiveRuntime._start_scope_locked` (`src/live/runtime.py:208-246`, used by Go Live and boot resume) starts one
fire-and-forget task, like the ring seed at `:234-244`, that calls `declare_live_channels(tenant_id,
greenhouse_id, channel_keys)` with its own session. `channel_keys` is the union of the scope's
`SourceConfig.channels` (`src/live/sources/base.py:35-36`, `:49`), plus `vpd` when both `temperature` and
`humidity` are in it (`derived.py:25-29`). New rows get `calibrating` (or `unclassified` / `derived` by role) with
a `live_connect` event. Existing rows keep their status. The tick loop never waits for it.

### 5.3 Daily: an in-process task in the API

Decision: the API lifespan (`src/api/main.py:72-206`) starts one background task that waits
`SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS` (default 600), then every `SITE_INVENTORY_DAILY_INTERVAL_SECONDS`
(default 86400) lists the `(tenant_id, greenhouse_id)` pairs with non-synthetic `raw_readings` in the trailing
`SITE_INVENTORY_DAILY_WINDOW_HOURS`, and refreshes each one in its own session with `trigger='daily'`. One
greenhouse's failure is logged and the loop goes on. Shutdown cancels the task before the engine is disposed.

| Option | Why not chosen |
|---|---|
| A timer in the worker | 2–4 replicas would each run it; it needs a leader lock that SQLite CI cannot exercise |
| A new MQ queue fed by a timer | Still needs one timer process; adds a queue to `MAIN_QUEUES`, whose last entry F1-a's test and F1-c's binding test pin to `llm.explain` |
| A Railway cron service | A new service and deploy config (devops) for a job that reads one day of rows per greenhouse |
| **API lifespan task (chosen)** | One process by constraint; the work is small (one day of rows per active greenhouse); statistics run in a thread, so live ticks are not blocked |

The work is idempotent: a second runner (a restart, or a future second replica) recomputes the same statuses and
writes an event only on a change. Two refreshes of one greenhouse at the same moment could write one transition
twice; that is accepted, and noted for BACKLOG-7.

**The timer restarts on deploy.** The task lives in the API process, so every deploy or restart starts the
clock again: the job runs `SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS` after each boot, then every interval from that
boot. It does not run at a fixed time of day. A day with several deploys runs it several times, and a crash loop
runs it on every boot that lives past the first delay. Because of the idempotence above, a double run only repeats
work (reads and recomputes one window per greenhouse); it changes no status a single run would not.

#### Future options (not built)

Eugene's decision (2026-12-09): keep the lifespan task. The options below are recorded so a later switch starts
from a known design. None is planned; none has a task. Owners follow the `CLAUDE.md` ownership table as of
2026-12-09.

| # | Option | Switch to it when | What it needs | Owner |
|---|---|---|---|---|
| 1 | **Railway cron service** that calls a CLI (or an internal endpoint) at a fixed time | The run must happen at a fixed time of day (e.g. after the nightly export), or deploy churn makes the restart-relative timer run too often or too irregularly | A CLI entry that runs the same loop once and exits (`src/api/scripts/`, next to `generate_api_key.py`), or an internal endpoint behind `require_api_key`; a cron service with `cronSchedule` and a start command; the lifespan task disabled by setting when cron is on, so both never run | backend-engineer (CLI or endpoint, setting); devops-lead (`docker/` start script, `docs/deployment/`). **`.railway/railway.ts` has no row in the ownership table**: an owner must be assigned before this is built |
| 2 | **Dedicated single-replica scheduler service** | More timed jobs appear (inventory plus others), or a timed job grows heavy enough to compete with API requests for CPU | A long-running process with the timer loop moved out of `src/api/main.py`, its own Dockerfile/start script, and a one-replica rule like the API's, written down in `CLAUDE.md` "Deployment constraint" | backend-engineer (process code, e.g. under `src/workers/`); devops-lead (`docker/`, `docs/deployment/`); orchestrator (`CLAUDE.md` rule). Same unowned `.railway/railway.ts` gap as option 1 |
| 3 | **Leader lock** (Postgres advisory lock, `pg_try_advisory_lock` on a fixed key per job) so N API replicas run the job once | **Required before BACKLOG-7 lifts the single-replica rule**, if the job is still in the API lifespan then | Each tick tries the lock in its own session and skips when another replica holds it; the lock is released at the end of the run (session-level lock, so a dead replica frees it). SQLite has no advisory lock: the code needs a no-op path for SQLite, and the "only one runner" behaviour needs a test that runs on Postgres, which the SQLite CI suite cannot exercise today | backend-engineer (`src/api/services/site_inventory.py`, `src/api/main.py`); qa-engineer (Postgres test under `tests/`). The BACKLOG-7 decision itself is Eugene's |
| 4 | **Timer that enqueues a job on an MQ queue**, consumed by one worker | The job grows heavy enough to belong with the worker's CPU work, or retries/dead-lettering per greenhouse are wanted | A new queue in `MAIN_QUEUES` (`src/mq/topology.py:25-32`) with its retry queue; a consumer in `src/workers/`; still exactly one timer process (the API lifespan or option 1/2) to publish. Worker replicas are competing consumers (`docs/deployment/railway.md:94-97`), so one message runs once without a lock. Adding a queue moves the last entry of `MAIN_QUEUES`, which F1-a's test and F1-c's binding test pin to `llm.explain`: those tests change in the same plan | backend-engineer (`src/mq/`, `src/workers/`); qa-engineer (the pinned tests under `tests/`) |

Options 1, 2 and 4 remove the restart-on-deploy behaviour only for the part that moves out of the API; option 3
keeps it. Options 1 and 4 combine well (cron publishes, a worker consumes). Whichever is chosen, the refresh
function of §5 stays the one entry point, so only the trigger moves.

### 5.4 Settings and kill switch

Env settings in `src/api/services/site_inventory_settings.py` (backend, not `src/config.py`, as T6 did for the LLM
settings): `SITE_INVENTORY_ENABLED` (default true; false makes every trigger return at once),
`SITE_INVENTORY_DAILY_INTERVAL_SECONDS`, `SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS`. No `LEGACY_*` flag: no
detector reads the inventory before P2, so no scoring output changes.

## 6. Read API

New router `src/api/routes/site_channels.py`, prefix `/api/greenhouses` (the prefix ADR-016 §3.3 uses for
coverage):

- `GET /api/greenhouses/{greenhouse_id}/channels?tenant_id=…` → `{tenant_id, greenhouse_id, channels: [...]}`,
  one item per row ordered by `channel_key`, every column except the two ids. An unknown greenhouse gives an empty
  list, not 404.
- `GET /api/greenhouses/{greenhouse_id}/channels/events?tenant_id=…&channel_key=…&limit=…` → newest first,
  `limit` default 100, 1–1000.

Both use `require_api_key` + `enforce_tenant_access` as `anomalies.py:203-215` does, and neither is cached. The
service functions `list_site_channels` and `list_site_channel_events` are the only readers; F1-b uses
`list_site_channels`. The schema change needs `web/openapi.json` regenerated on the API branch (T5 pattern,
ADR-018 §7.2).

## 7. What P1b does not do

- No detector, stage or live scorer reads the inventory (P2a/P2b). No finding on a downgrade (P2b).
- `sensor_readings.co2`/`.light` stay NOT NULL (P1d).
- No operator write endpoint, no coverage endpoint (P3, P2b).
- `wipe_tenant_data` (`src/api/services/tenant_data_wipe.py:126-211`) does not delete inventory rows yet. After a
  wipe the inventory lists channels with no data until the next upload or live day. Follow-up task when P3 plans
  the operator flow.
- `vendor_field` stays NULL (P1a).

## 8. Consequences

- ADR-018 F1-b..F1-d can be planned against a real table and service: their `external_prerequisites` become
  `depends_on` entries (F1-b on the service task, F1-c on the trigger task).
- Until P1a lands, many columns at tenant_1 are `unclassified`, so the F1 evidence pack carries windows only for
  `temperature` and `humidity` (and CO2 where measured). That is the honest state of the declaration.
- Until P1c lands, a stuck-but-noisy or duplicated channel reads `measured`. Only an exactly constant channel is
  caught (`placeholder`).
- The API process runs one more small background task (§5.3).
