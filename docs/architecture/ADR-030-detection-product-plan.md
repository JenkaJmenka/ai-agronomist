# ADR-030: "Better than average" detection — product plan

**Status:** Proposed (2026-12-09). Plan only. No product task starts before Eugene's review is recorded in §12 (gate `PR-G0`).
**Requested by:** Eugene, 2026-12-09.
**Scope:** a per-site detector layer that runs on stored readings (`src/models/site_detection/`, `src/api/services/`,
`src/db/`, `alembic/`), three detector kinds in it (jitter-tolerant stuck, physics / redundancy pair checks, relation
residual), their LLM explanations, and the LSTM-VAE decision. Evidence under `tests/research/`.
**Related:** ADR-016 (inventory §2, capability contract §3, tiers §4, budget §4.4), ADR-026 and ADR-028 (inventory
as built), ADR-029 (relation spike, stop rule §6, shape of the product §8), ADR-014 (B9 score only, §8 budget),
ADR-013 (drift watch), ADR-018 to ADR-025 (LLM layer), ADR-009 §0.3 (single API replica).
**Tasks:** `PR-G0` … `PR-G4`, `PR-1` … `PR-21` in `.agents/tasks.json`.

**Sources read (2026-12-09, working tree of `claude/project-thread-jzpdws`).** ADR-016 with Appendix A; ADR-026;
ADR-028; ADR-029; ADR-018 §4.1 and §11;
`tests/research/results/baseline_rules.md` (RR-2, measured 2026-12-09 on `432ee57`);
`tests/research/injection/detector_api.py`; `src/config.py:1088-1268`, `:2636-2653`, `:2736-2842`;
`src/models/stuck_fault_detector.py:916-1171`; `src/models/scoring/stream_stages.py:235-307`, `:455-516`, `:650-769`;
`src/models/scoring/window_stages.py:760-911`; `src/models/scoring/profile.py`; `src/models/physics_validator.py`;
`src/models/psychrometric_validator.py`; `src/live/scoring.py:232-350`, `:408-463`, `:549-658`;
`src/api/services/drift_watch_service.py` (`build_specs` `:94`, `load_hourly_frame` `:185`,
`run_drift_watch_shadow` `:253`); `src/vendors/channel_roles.py`; `list_site_channels`
(`src/api/services/site_inventory.py:483`); `src/api/main.py:166-200`; the call sites
`src/api/services/cold_run_upload.py:394`, `:407` and `src/workers/upload_consumer.py:669`, `:686`;
`src/api/services/llm/types.py:22-131`; the task specs of F1-b, F1-c, F1-d and RR-1 … RR-7.
The working tree changed during this session (`origin/main` was merged in: ADR-028 and the `P1bR-*` tasks
appeared). The line numbers in this ADR and in the task specs were checked again after that change.
**Not checked:** the trees of open remote branches. This agent has no git command; `ADR-030` is free in this checkout
and in every local worktree (highest found: ADR-029). The orchestrator confirms the number before the commit.

---

## 0. Principles (from the goal, not reopened)

1. Sensor- and vendor-agnostic. A detector is bound to channels by the **site inventory** (role, quantity, status;
   ADR-016 §2, `site_channels`), never by a column name.
2. Only channels the site measures. A missing channel makes a detector **inactive with a reason**. Nothing is imputed.
3. A relation between channels is **learned per site from that site's clean data**. Physics checks use physics
   (the Tetens equation, "two probes of one quantity agree"), not a site relation typed into code.
4. Alerts stay inside the ADR-016 §4.4 budget: median ≤ 1 and p90 ≤ 3 episodes per clean week, per detector kind and
   site. Every new detector starts in shadow.
5. The LSTM-VAE gives a score only (ADR-014 B9).

## 1. What is measured today (RR-2, 2026-12-09, `432ee57`, upload path, test weeks)

| Fault | Recall (hits / 24) | Clean coincidence | Note |
|---|---|---|---|
| Humidity stuck 8 h, exact | 17 | 0 | The 6 h gate misses 7 |
| Humidity stuck 8 h, jitter σ 0.1–0.5 %RH | 2 | 0 | The 0.01 %RH epsilon (`src/config.py:1112-1117`) is defeated |
| Humidity stuck 24 h, jitter | 16–21 | 0 | Found by rolling z after a median of 1450 min |
| Humidity offset ±10 %RH, 12 h | 1 | 0 | Not detected |
| Light down, temperature as measured | 0 | 0 | No rule compares the two |
| Temperature up +2 °C while light falls | 2 | 0 | +3 °C: 16, +4 °C: 18, through the noise rule, after about 4 h |

Live has no duration stuck at all (`LEGACY_DURATION_STUCK_ENABLED['stream']` is False, `src/config.py:2649-2653`); it
sees only the 20-sample flatline on temperature and humidity (`window_stages.py:851-855`), and the live tick reads
only the four canonical channels (`src/live/scoring.py:435-463`). Stuck on upload covers temperature, humidity and CO2
only (`src/config.py:1121`).

## 2. Decision (summary)

1. **One site-detector layer, run on stored readings.** The three new detector kinds do not go into the upload
   stream stages or the live tick. One function, `run_site_detectors`, reads `raw_readings` for a greenhouse and a
   span, and runs every registered detector kind. It is called after an upload has persisted (both upload paths)
   and by a timer in the API process for sites whose rows keep arriving (live). Upload and live agree because they
   are the same code on the same stored rows (§3).
2. **A detector registry in `src/models/site_detection/`** (ml-engineer) with one protocol: plan from the inventory,
   calibrate from clean data, detect on a frame. Adding a detector kind changes no backend file (§4).
3. **A per-site detector state** (`inactive`, `calibrating`, `shadow`, `alerting`, `suspended`) and the detector's own
   episode table, with a `mode` of `shadow` or `alert` (§5). A shadow episode is never in `anomaly_episodes`.
4. **Jitter-tolerant stuck** on every measured channel with a scorable role; tolerance and minimum duration are
   learned per channel from the site's clean data (§6).
5. **Three pair checks**, one residual form: psychrometric (measured humidity deficit against Tetens of T and RH),
   air against canopy temperature, and any two measured channels of one quantity (§7).
6. **Relation residual detector** as ADR-029 §2 and §8 describe it, in the same layer. Its tasks are gated on
   Eugene reading the RR-4 result (`PR-G1`) (§8).
7. **Alerting is a separate, gated step** per detector kind: a kind-level switch in `src/config.py` (default off)
   and the site's own budget in shadow. Eugene's go is recorded per kind (`PR-G3`, `PR-G4`) (§9).
8. **LLM explanations** reuse F1 (ADR-018): the detector stores aggregate evidence with each episode; the F1
   evidence builder turns it into `rule_hits`; only alert-mode episodes are explained (§10).
9. **LSTM-VAE stays score only.** Keep or retire is decided by Eugene after RR-6 (`PR-G2`). No LSTM product task is
   planned before that (§11).

---

## 3. Where the new detectors run

### 3.1 Decision: on stored `raw_readings`, after persistence

`run_site_detectors(db, *, tenant_id, greenhouse_id, span_start, span_end, trigger)`:

- **upload:** called next to `run_drift_watch_shadow` and `refresh_site_inventory` on both upload paths, under the
  same persistence gate (ADR-026 §5.1, ADR-028 §1), after the inventory refresh, so the run sees this upload's
  channels. It never fails an upload (SAVEPOINT, log and swallow, the drift-watch pattern,
  `drift_watch_service.py:253`).
- **timer:** one background task in the API lifespan, like the daily inventory task (`src/api/main.py:172-187`).
  Every `SITE_DETECTOR_TIMER_SECONDS` (default 900) it lists greenhouses whose newest non-synthetic `raw_readings` row
  is later than the detector state's `evaluated_to`, and runs each in its own session, statistics in a thread.
- The detection frame is `[span_start − lookback, span_end]` at the stored cadence, where `lookback` is the longest
  window any registered detector needs. Episodes are upserted on `(tenant, greenhouse, detector_id, binding_key,
  onset_ts)`, so a second run over the same rows writes nothing new.

### 3.2 Trade-offs

| Option | For | Against |
|---|---|---|
| **Stored-rows run (chosen)** | One code path for upload and live; every channel key is there (`raw_readings.data` keeps extras, ADR-026 §0); calibration state lives in the DB next to it; no per-process detector state, so the single-replica rule is not strained | A preview upload (no persistence) gets none of the new detectors; live latency is the timer period plus the detector's own window; one more background task in the API process |
| Upload stream stage + live tick | Alerts appear in the upload response and on the tick | Two implementations of window state (portion carry JSON, live ring) that must be kept equal (ADR-014 exists because such paths drifted); the live tick carries four canonical channels only (`scoring.py:435-463`); per-site calibration must be loaded into both; a live restart loses hours of window |
| Extend drift watch | It already runs after upload on `raw_readings` with per-site calibration | Hourly means and a weeks-scale alert policy (ADR-013); a 6 h stuck or a 12 h offset is below its design scale; its inputs are chosen by alias tuples (`build_specs`, `drift_watch_service.py:94`), not by the inventory |
| Wait for ADR-016 P2a (full `DetectorSpec` registry over the window stages) | One registry for old and new detectors | P2a is size L and rewrites the stages; the new kinds need none of that. The protocol of §4 uses the same vocabulary, so P2a can absorb it later |

Consequences of the choice, stated plainly:

- Today's exact stuck rule (`WallclockStuckDetector`) stays as it is. It still serves preview uploads and its
  contract tests. Where both fire on one freeze, the new alert row is not written (§9.3).
- **Single replica.** The timer runs in the one API process. A second runner would only repeat reads: the upsert
  key makes the writes idempotent. Nothing here proposes or needs a second replica (ADR-009 §0.3, BACKLOG-7).
  Upload workers (2–4 replicas) run the function once per upload; they read the calibration from the DB.
- Live sites need their rows in `raw_readings`. Live persistence writes the full `event.channels` dict there
  (ADR-026 §0), so this holds also where `sensor_readings` refuses an incomplete row.

## 4. Detector protocol and binding (ml-engineer, `src/models/site_detection/`)

- `ChannelBinding(channel_key, role, quantity, unit, location, status)`: plain strings, built by the backend from
  `list_site_channels` (`src/api/services/site_inventory.py:483`). `src/models/` does not import `src/vendors/`.
- A detector kind implements: `detector_id`; `plan(bindings) -> [Bound(binding_key, channels) | Inactive(reason)]`;
  `lookback_hours`; `calibrate(binding, clean_frames_by_week) -> params` (clean data only: no parameter through
  which fault data can enter); `detect(binding, frame, params) -> [Episode(channel, channels, onset, detected, end,
  ongoing, evidence)]`. `params` and `evidence` are JSON values; `evidence` holds aggregates only (counts, means,
  quantiles, durations, verdict words), never a series.
- `registered_detectors()` returns the kinds. A new kind is one file plus one registry line.
- Only a channel with status `measured` or `suspect` satisfies a requirement (ADR-016 §2.2). Scorable roles for
  per-channel detectors: `indoor_sensor`, `heating_circuit` (ADR-016 §4.1). Inactive reasons use the ADR-016 §3.2
  wording (`missing: <role/quantity>`, `channel <key> is <status>`, `calibrating: n of m clean weeks`).

**Honest limit on "every measured channel".** With the interim role map (`channel_roles.py:45-51`) only
`temperature`, `humidity` and `co2` have a scorable role; every other column is `unclassified` and, by Eugene's
decision 3 of ADR-016, not scored. `PR-1` adds the roles that the code already encodes in its alias tuples
(`src/config.py:1220-1268`: plant temperature, measured humidity deficit, the two setpoints, outdoor temperature).
Pipe temperatures, screen, vent and the meteo light stay `unclassified` until ADR-016 P1a (vendor role maps), which
is not planned here (§13, question 2).

## 5. State, storage and clean weeks (backend-engineer)

Migration 037 (next free after `036_site_channels.py`; one head):

- `site_detectors`: PK `(tenant_id, greenhouse_id, detector_id, binding_key)`; `channels` JSON; `state` (CHECK in the
  five values); `state_reason`; `params` JSON; `calibrated_from`, `calibrated_to`, `clean_weeks_used`; `budget` JSON
  (median, p90, max, weeks, per mode); `evaluated_to`; timestamps.
- `site_detector_events`: append-only state transitions (old, new, reason, time), as `site_channel_events`.
- `site_detector_episodes`: `id`, the four key columns, `channel`, `channels`, `mode` (`shadow` | `alert`), `onset_ts`,
  `detected_ts`, `end_ts`, `is_ongoing`, `evidence` JSON, `trigger` (`upload` | `timer`), `anomaly_episode_id` (set when
  an alert row exists, §9.3); unique on the upsert key of §3.1.

`params` is JSON only. No pickled model is stored or loaded (a ridge model is its coefficients). If RR-4 selects
boosted trees, `PR-G1` records that and the architect amends the storage decision before `PR-19` starts.

**Clean weeks in product.** ADR-029 used a fixed list for tenant_1. In product a clean week is a UTC week (Monday
00:00) of stored non-synthetic rows in which the bound channels have coverage at or above a floor, no alert-mode
episode of any detector overlaps (`anomaly_episodes`), and no inventory downgrade event falls
(`site_channel_events`). Calibration needs at least 4 clean weeks, target 8 (ADR-016 §4.2). The constants are
ml-engineer's.

| Option | Why not chosen |
|---|---|
| **Week filter on stored data (chosen)** | Needs no operator. Risk: a fault nobody detected is learned as normal; robust statistics, out-of-fold scales and the budget limit that, and the risk is stated in coverage |
| Operator marks clean periods | Most reliable, but no operator flow exists (ADR-016 P3 is not built) |
| Reuse the LSTM Pass-1 clean rows | Row-level and tied to the four canonical channels |

**Lifecycle** (ADR-016 §4.2): `inactive` (plan gave a reason) → `calibrating` (fewer than 4 clean weeks) → `shadow`
(calibrated; episodes written with `mode='shadow'`) → `alerting` when (a) the kind's switch is on (§9) and (b) the
kind's out-of-fold episodes over the site's clean weeks meet the budget in total over its bindings. `alerting` →
`shadow` with an event when the alert episodes exceed the budget's p90 in two clean weeks. `suspended` while a bound
channel is `suspect`. Calibration is repeated when 4 more clean weeks exist.

## 6. Jitter-tolerant stuck (detector `stuck_tolerant`, ml-engineer)

- **Bound to** every channel with a scorable role and status `measured` or `suspect`. One binding per channel.
- **Test:** over a trailing wall-clock window of `min_hours`, with at least `min_samples` finite samples, the channel's
  robust spread is at or below `tolerance`. Gaps neither extend nor break a run (as `stuck_fault_detector.py:1004-1005`).
- **Learned per channel from clean data only:** `tolerance` as a multiple of the channel's own noise floor (robust
  std of first differences and smallest step, the inventory metrics of ADR-026 §4.2), and `min_hours`, taken from a
  small grid as the most sensitive pair whose out-of-fold clean weeks meet the budget; and the channel's **dwell
  values**, values at which the clean data itself rests for that long (a light sensor at night, RH at saturation).
  A run at a dwell value is not a fault. No number is typed per quantity or per vendor.
- **Before calibration** the binding is `calibrating` and writes nothing.
- **Evidence per episode:** frozen level, spread in the window, the clean spread for the same hours (quantiles),
  duration, sample count.

| Option | Why not chosen |
|---|---|
| **Spread within a learned tolerance over a learned duration (chosen)** | Catches exact and jittered freezes with one statistic; needs clean weeks |
| Raise `STUCK_WALLCLOCK_EPSILON` per channel | A typed number per quantity; wrong for the next vendor's resolution; upload only |
| Wait for the relation layer's response test (gain near 0) | Strongest against jitter, but needs predictors that move, is undefined in still nights (ADR-029 §2.4), and is gated on the spike |
| A whiteness test (autocorrelation of the residue) | Assumes the jitter is white. Kept as a possible second statistic inside `PR-7` only if the spread alone fails the calibration weeks; the report says which was used |

**Risk, stated before measuring:** jitter of 0.5 %RH may be inside the spread of a still clean night. Then the
calibrated tolerance is too tight to catch it, the report says so (`PR-12`), and the fault stays with the relation
layer. Nothing is tuned toward the harness.

## 7. Pair checks (detector ids `pair_psychrometric`, `pair_air_canopy`, `pair_redundant`, ml-engineer)

One form: a residual between two readings of the same physical thing, standardised per hour of day by a robust scale
from out-of-fold clean residuals, and alerted by the persistent rule of ADR-029 §2.3 (`|z| ≥ k` in a share `m` of a
window `L`; `k` the smallest level that meets the budget on clean data). The rule is one shared module,
`residual_rule.py`, which the relation detector also uses.

| Check | Requires (role `indoor_sensor`, status measured) | Residual | Inactive when |
|---|---|---|---|
| Psychrometric | `air_temperature` + `relative_humidity` + `humidity_deficit` | measured HD − `calculate_humidity_deficit(T, RH)` (`psychrometric_validator.py:57-87`) | A channel is missing; or the clean residual spread is at or below `DRIFT_WATCH_PHYSICS_DERIVED_SIGMA_CEIL` (`src/config.py:2409`): the HD is computed from the same probes, so the check has no power (reason `derived`) |
| Air vs canopy | `air_temperature` + `canopy_temperature` | canopy − air | A channel is missing |
| Redundant pair | two channels of one quantity and one location class, not `duplicate` | a − b | Fewer than two such channels |

A site with only T and RH has no pair check: two different quantities carry no redundancy. Coverage says so.
A pair check cannot say which probe is wrong; the episode lists both channels and the evidence says "pair".

The existing rules are not changed: `THERMAL_DIVERGENCE` at a fixed 5 °C (`window_stages.py:836`), the fixed
`PSYCHROMETRIC_HD_TOLERANCE` row check, `PhysicsValidator`. `PhysicsValidator`'s "temperature and humidity rise
together" rule (`physics_validator.py:101-112`) is a relation typed into code and is not extended.

| Option | Why not chosen |
|---|---|
| **Residual with a per-site, per-hour scale (chosen)** | Same budget machinery as every tier-2 detector; no typed threshold |
| Lower the fixed thresholds of the existing rules | Typed numbers; ADR-016 A.4 shows the live rules already fail the budget |
| Let drift watch cover it (`temp_paired`, `hd_physics` exist) | Weeks-scale drift on hourly means; an offset that appears within a day is not its target. Both stay |

## 8. Relation residual detector (detector `relation_residual`, gated)

Shape as ADR-029 §2 and §8: targets = measured `indoor_sensor` channels; predictors = every other measured channel
except one that is `duplicate` or `derived` with respect to the target; covariates = hour of day, `exogenous_weather`,
`setpoint`, `actuator_state`; **no lag of the target**; persistent residual rule; response test with the verdicts
`stuck`, `offset`, `undefined`, `other`. Model family, window and share come from the configuration RR-4 selected
on the calibration weeks; nothing is re-selected in product.

**Gate.** `PR-19` and everything after it depend on `PR-G1`, which passes only when ADR-029 carries the RR-4 outcome
and §12 here carries Eugene's "go" with a date. If the spike fails its stop rule (ADR-029 §6), `PR-G1` is never
passed, the relation tasks never start, and coverage keeps saying these faults are not watched.

The spike's research code under `tests/research/` is never imported by `src/` (CLAUDE.md ownership row). `PR-19`
writes the product library in `src/models/site_detection/` and `PR-20` shows that it reproduces the spike's figures
or explains each difference.

## 9. From shadow to alerts

1. **Kind switch:** `SITE_DETECTOR_ALERTING_ENABLED: Dict[str, bool]` in `src/config.py`, keyed by detector id, every
   value False, no env override (the `LEGACY_*` convention, `src/config.py:2779-2795`).
2. **Evidence before the switch:** the RR-1 harness and the RR-2 baseline are reused. A qa adapter runs each fault
   family through the real `run_site_detectors` on a scratch database whose `raw_readings` were written by the
   production upload persistence, with calibration frozen on the 13 calibration weeks; it reports recall next to
   clean coincidence and the budget on the 12 test weeks, next to the rules' figures from `baseline_rules.json`
   (`PR-12`, `PR-13`, `PR-20`). Reports hold counts and rates only.
3. **Alert rows:** when a binding is `alerting`, a new episode is written with `mode='alert'` and gets one
   `anomaly_episodes` row (detector = the detector id; `path` = `upload` for an upload trigger, `live` for the
   timer, so every reader and the `EvidencePack` path Literal keep their vocabulary). No alert row is written when
   an existing `stuck_fault` episode on the same channel overlaps it. The episode list gets them through one
   additional query per page, as it gets drift-watch alerts today. `fault_type` is `stuck_fault` for
   `stuck_tolerant` and `unknown` for the pair and relation detectors: the two label tables
   (`fault_classification.py:153`, `src/models/scoring/labels.py:51`) mirror each other and belong to two owners, so
   a better label is a follow-up, not part of this plan.
4. **Gates:** `PR-G3` (stuck and pair checks) and `PR-G4` (relation) record Eugene's go after he has read the
   reports. `PR-16` and `PR-21` flip the switch and depend on the gate.

| Option | Why not chosen |
|---|---|
| **Kind switch + site budget + recorded go (chosen)** | Three independent conditions; a site that fails its own budget stays in shadow even after the switch |
| Site budget only (ADR-016 decision 4 allows self-promotion) | Correct for a second site later. For the first activation of a new kind Eugene asked to read the result first |
| A flag in the shared episode table instead of `mode` in the detector's own table | Every reader of `anomaly_episodes` would need a filter; one missed filter shows a shadow episode as an alert |

## 10. LLM explanations (ADR-018 F1 reused)

- F1-b, F1-c and F1-d are not merged yet. `PR-17` depends on F1-c and `PR-18` on F1-d.
- The alert writer of §9.3 enqueues its own rows through F1-c's `enqueue_explanations` (the rule of ADR-024 §8.1:
  the writer that owns the row enqueues it). Shadow episodes are never enqueued.
- The F1 evidence builder adds one `RuleHit` (`types.py:48-55`) per site-detector episode joined by
  `anomaly_episode_id`. Its `reasoning` string is built from our template and the stored aggregate evidence, for
  example the stuck spread against the clean spread, the pair residual against its clean band, or the relation
  response verdict. No new `EvidencePack` field, no series, no id; the egress guard and the item caps stay as they
  are. The validator's rule that a cited channel must be measured in the inventory already fits.
- No new prompt and no new cause vocabulary: `sensor_fault` exists (F1-b).

| Option | Why not chosen |
|---|---|
| **Template reasoning inside `rule_hits` (chosen)** | No schema, guard or prompt change; the pack stays an allowlist |
| A new `detector_evidence` field in `EvidencePack` | Richer, but changes the allowlist, the guard's key list and the golden packs for little gain now |
| A second explainer for these alerts | Two prompts to keep grounded; F1 already explains an episode from its evidence |

## 11. LSTM-VAE

Score only, as today (`LEGACY_LSTM_ALERTS` False on every path, `src/config.py:2767-2771`). The new layer does not
read the score. The F1 pack already carries it as information.

Keep or retire is Eugene's decision after RR-6 (arms A and B on the same harness), recorded by `PR-G2`. RR-7's
hour-input result is added if it exists by then. Until `PR-G2` passes, no LSTM product work is planned, and ADR-016
P7 (per-site channel set, size L) should not be started. A "retire" decision needs its own plan (training, the live
skip reasons, the UI score).

## 12. Gate record

The architect fills a row only from a decision by Eugene quoted in the orchestrator's brief. A gate task passes only
with `go`. A `no-go` is written here too, the gate task does not pass, and the architect re-plans the dependents.
`PR-G2` is a decision, not a permission: its row is `go` once Eugene has decided, and the Note says "keep as score"
or "retire".

| Gate | Decision | By, date | Note |
|---|---|---|---|
| PR-G0 | open | | Review of this plan |
| PR-G1 | open | | RR-4 stop-rule result read; channel set and model family that passed |
| PR-G2 | open | | LSTM-VAE: keep as score, or retire |
| PR-G3 | open | | Alerting for `stuck_tolerant` and the pair checks |
| PR-G4 | open | | Alerting for `relation_residual` |

## 13. Tasks, effort, and what was rejected per task

Sizes: S ≤ 2 days, M ≤ 1 week, L > 1 week (ADR-016 §6). Owners from the CLAUDE.md table. Worker model
`claude-opus-5-5`, gate tasks `claude-fable-5-2` (agent files, read 2026-12-09).

| Task | Owner | Size | Depends on | What | Rejected alternative |
|---|---|---|---|---|---|
| PR-G0 | architect | S | — | Record Eugene's review of this plan | A note in the progress log: decisions do not go there, and `depends_on` cannot point at it |
| PR-1 | backend-engineer | S | G0 | Roles for the channels the alias tuples already name | Full P1a vendor maps now: right, but M and not needed to start |
| PR-2 | ml-engineer | M | G0 | Protocol, binding, registry, budget helpers, constants | Put the protocol in `src/api/`: detectors are ml-engineer's |
| PR-3 | backend-engineer | M | PR-2 | Migration 037, ORM, state and episode store, wipe | Reuse `drift_watch_*` tables: different key and policy |
| PR-4 | backend-engineer | M | PR-2, PR-3 | Frame loader from `raw_readings`, clean-week selector | Hourly loader of drift watch: too coarse for a 6 h stuck |
| PR-5 | backend-engineer | M | PR-3, PR-4 | `run_site_detectors`, calibration, lifecycle | Lifecycle inside each detector: every kind would repeat it |
| PR-6 | backend-engineer | M | PR-5 | Upload hooks, live timer, kill switch | A worker timer or a cron service: ADR-026 §5.3 already weighed them |
| PR-7 | ml-engineer | M | PR-2 | `stuck_tolerant` | §6 table |
| PR-8 | ml-engineer | M | PR-2 | Shared residual rule and response test | Import RR-3's research code: forbidden by the ownership row |
| PR-9 | ml-engineer | M | PR-8, PR-7 | Three pair checks (after PR-7 only because both edit the registry and `src/config.py`) | §7 table |
| PR-10 | backend-engineer | S | PR-3 | Read API for detector state and shadow episodes | Reading the DB by hand: Eugene must be able to read shadow results |
| PR-11 | frontend-engineer | S | (PR-10 by `base_ref`) | Regenerate the OpenAPI snapshot | Hand edit: forbidden by `web/AGENTS.md` (T5 pattern) |
| PR-12 | qa-engineer | M | PR-6, PR-7, RR-1, RR-2 | Product-path harness adapter, stuck families on any channel, stuck report | Calling `detect` directly: lesson 21, reproduce the production path |
| PR-13 | qa-engineer | M | PR-12, PR-9, PR-1 | Pair-fault families and pair report | Adding the families to `FAMILIES`: would change the RR runs in progress |
| PR-14 | qa-engineer | M | PR-6, PR-7, PR-9 | Upload = live agreement, invariance, missing-channel tests (CI) | Tenant-only checks: CI could not run them |
| PR-15 | backend-engineer | M | PR-6, PR-9 | Alert rows, de-duplication against `stuck_fault`, episode list | A `mode` column on `anomaly_episodes`: §9 table |
| PR-G3 | architect | S | PR-12, PR-13, PR-14 | Eugene's go for stuck and pair alerting | Self-promotion by budget only: §9 table |
| PR-16 | ml-engineer | S | G3, PR-15 | Switch on `stuck_tolerant` and the pair checks | An env variable: not a tuning knob |
| PR-17 | backend-engineer | M | PR-15, F1-c | Evidence templates in the F1 pack, enqueue | §10 table |
| PR-18 | qa-engineer | M | PR-17, F1-d | End-to-end tests, golden packs for the new detectors | Unit tests only: the egress path is the risk |
| PR-G1 | architect | S | RR-4, G0 | ADR-029 outcome and Eugene's go for the relation product work | A note on RR-4 only: nothing would block `PR-19` |
| PR-19 | ml-engineer | L | G1, PR-8, PR-9 | `relation_residual` product library, shadow only (after PR-9 for the registry) | Ship the research package: it lives under `tests/` |
| PR-20 | qa-engineer | M | PR-19, PR-12 | Relation report on the product path, compared with RR-4 | Trust the spike figures for the product code |
| PR-G4 | architect | S | PR-20 | Eugene's go for relation alerting | — |
| PR-21 | ml-engineer | S | G4, PR-15 | Switch on `relation_residual` | — |
| PR-G2 | architect | S | RR-6 | LSTM-VAE keep-or-retire decision | Decide now: RR-6 has not run |

Stuck and physics tasks do not depend on the spike. They reuse RR-1 and RR-2 through `PR-12` and `PR-13`.

**Notes for the orchestrator**

1. The new tasks are appended after `RR-7` and one sentence is appended to the `goal` line. No existing task was
   edited.
2. Gate tasks have assignee `architect`. If `dispatch.sh worker` does not accept that assignee, dispatch them as
   `dispatch.sh architect --goal "PR-G<n>: record Eugene's decision: <quoted text>"` and run the verifier on the result.
3. `PR-10` alone fails `openapi-drift` by design; `PR-10` and `PR-11` merge as one PR (T4/T5 pattern).
4. Evidence tasks `PR-12`, `PR-13` and `PR-20` need `PASS1_TENANT_CSV` on the machine; without it they stop as blocked.

**Open questions for Eugene**

1. Preview uploads (no persistence) do not get the new detectors (§3.2). Accepted?
2. ADR-016 P1a (vendor role maps) is not planned. Without it, pipe temperatures, screen, vent and the meteo light
   are not scored, and the relation detector cannot see the light example (ADR-029 §2.1, set `S-roles`). Plan P1a now,
   or after `PR-G1`?
3. The live timer period (default 900 s) sets the extra live latency. Is 15 minutes acceptable for faults that
   need hours of evidence anyway?

## 14. Consequences

- One place where per-site detectors live, calibrate and report their state; a new detector kind is one file.
- Stuck is checked on every channel that has a scorable role and is measured, on upload and live, with the site's
  own tolerance. Pair checks switch on where the channels exist and say why where they do not.
- Shadow results are readable through an API before anything alerts.
- Cost: three tables and a migration; a second background task in the API process; a second stuck detector beside
  the exact one until a later decision retires one of them; evidence runs that only a machine with the tenant corpus
  can reproduce.
- Risk: all evidence is one site and one vendor (ADR-016 §5.4). A pass at tenant_1 says nothing about a second site;
  the per-site budget in shadow is the control there.
