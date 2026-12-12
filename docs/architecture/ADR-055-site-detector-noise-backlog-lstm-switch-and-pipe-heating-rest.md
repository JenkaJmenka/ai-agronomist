# ADR-055: Site-detector noise goes to the backlog, an env switch turns the LSTM-VAE off, and stuck_tolerant leaves a heating pipe alone while heating is not demanded

- Status: Proposed. The three goals are Eugene's (2026-12-11 19:52). How each one is cut into tasks is the
  architect's choice and waits for the orchestrator and Eugene. Every merge waits for Eugene's yes on a decision card.
- Date: 2026-12-11
- Deciders: Eugene (the three goals, the env variable in Railway, every merge); architect (the design and the task cut)
- Related: ADR-014 B9 / OQ2 (the LSTM gives a score only), ADR-016 §1.1 (live rules run on measured channels with no
  model), ADR-030 §6 (stuck_tolerant), ADR-045 §5 (the off-only kill switch `SITE_DETECTOR_ALERTING_FORCE_OFF`),
  ADR-047 (the REAL-1 check and its rules S1-S7, P1-P5), ADR-048 (site context; D5 is the saturation rest, §9 the
  CTX-6/CTX-7 follow-up), `.agents/lessons.md` (a pin outside `files_scope` is found and fixed first)
- Tasks: `BK-1` (part A); `LV-1` .. `LV-5` (part B); `HR-0`, `HR-1`, `HR-2` (part C). All new; no existing task is changed.

**Number.** `docs/architecture/` of this checkout and of `.claude/worktrees/CTX-7` (the last task branch of the
ADR-048 stack) hold ADR-001 .. ADR-054 and no ADR-055 or higher. The architect has no shell and cannot run
`git fetch`: the local `origin/main` ref is `25e6bda` and is stale (its tree has no `src/models/site_detection/`).
If `origin/main` already holds an ADR-055 when this plan is committed, this file is renumbered the way
`ADR-NUMBERING-2026-12-11.md` did it, and the task specs that cite "ADR-055" are updated by the architect.

**What was read, what was not run.** Read on 2026-12-11 in `.claude/worktrees/CTX-7` (the tree of the stack that
the goal says is now on `main`; every task has a STEP 0 that checks this before any edit):
`src/models/site_detection/stuck_tolerant.py:1-788`, `selection.py:1-43`, `src/vendors/channel_roles.py:1-185`,
`src/config.py:144-156, 2186-2226, 3000-3059, 3105-3133`, `src/live/detector_resolver.py:1-226`,
`src/live/scoring.py:1-420`, `src/live/enrichment.py:110-229`, `src/api/services/detector_cache.py:1-127`,
`src/api/services/upload_checkpoint.py:1-142`, `src/api/routes/inference.py:60-313`,
`src/api/services/cold_run_upload.py:255-455`, `src/api/services/upload_portions.py:171-191, 479-744`,
`src/workers/upload_consumer.py:280-360`, `src/workers/upload_prepare_consumer.py:121-212`,
`src/workers/training_consumer.py:1-80`, `src/api/routes/feedback_integrated.py:30-200`,
`src/models/active_learner.py:150-209`, `src/api/schemas/live.py:50-75`, `src/api/routes/live.py` (lines 32, 118,
188-204 by Grep), `web/features/monitoring/api/live.ts:220-243`,
`web/features/monitoring/components/LiveBadge.tsx:140-169`, `web/features/operations/api/operations.ts:1-60`,
`tests/research/results/real_data_recheck_ctx7.md`, `tests/research/results/real_data_check.md` (pipe lines) and
`real_data_check.json:150-400` (the site's channel inventory), `tests/research/injection/conftest.py:16-49`,
`tests/research/product/conftest.py:1-31`, `tests/models/test_site_detection_stuck_tolerant.py:325-378`, the
AGENT_MEMORY.md backlog index (lines 6090-6145), ADR-047 D4. Searched with the Grep tool over `tests/` of the same
tree (§4.7). Not read or run: any test, any command, the tenant file, `origin/main` itself.

## 1. Context

On 2026-12-11 the CTX-7 recheck of the real tenant_1 file (`tests/research/results/real_data_recheck_ctx7.md`, code
default document, measured on agent/CTX-7) left both alerting site detectors noisy:

| detector | arm | true | false | unclear | total | binding state |
|---|---|---|---|---|---|---|
| stuck_tolerant | every arm | 33 | 357 | 21 | 411 | shadow: budget not yet met (all six bindings) |
| pair_air_canopy | full | 23 | 3 | 36 | 62 | shadow: over budget; 20 of REAL-1's 41 true episodes lost |

Per channel, arm full: humidity 8 / 150 / 10 of 168, measured_hd 0 / 108 / 11 of 119, measured_pipe_1_temp
8 / 32 / 0 of 40, measured_pipe_2_temp 8 / 67 / 0 of 75, temperature 9 / 0 / 0 of 9. Every false pipe episode is
false by REAL-1 rule S3 (`same_level_episodes >= 2`: the channel rests at this level again and again, a controlled
rest, not a frozen sensor). Eugene reads these pipe rests as a heating circuit at rest because heating is not
demanded (valve closed, heating off), and decided three things:

- (A) record the site-detector noise as a backlog item with the candidate fixes; site-detector alerting is forced off
  in Railway with `SITE_DETECTOR_ALERTING_FORCE_OFF` and stays off until the item is fixed;
- (B) an env switch that turns the LSTM-VAE off without failing uploads or live scoring; Eugene sets it himself;
- (C) fix the pipe false episodes of stuck_tolerant, greenhouse-agnostic, re-measure, merge through a decision card.

## 2. Part A: where the backlog item lives (task BK-1)

**Finding.** The BACKLOG-N list (index table and entries BACKLOG-1 .. BACKLOG-35) lives in `AGENT_MEMORY.md`, which
`CLAUDE.md` declares frozen (read-only archive, orchestrator's). Only BACKLOG-1 has its own file
(`docs/architecture/BACKLOG-1-concurrent-channel-storage.md`). No BACKLOG-36 or higher appears in any `*.md` of the
tree read. So a new item cannot be added where the others are.

**Decision A1.** A new top-level file `docs/BACKLOG.md` continues the list. It says in its first lines that
BACKLOG-1 .. BACKLOG-35 stay in the frozen `AGENT_MEMORY.md` (index at its "Backlog index" table) and that numbering
continues here. Owner: backend-engineer (`CLAUDE.md`: "top-level `docs/*.md`"). It holds one item now:
**BACKLOG-36, Detection V2 site-detector noise on the real tenant file**, with the evidence of §1, the candidate
fixes Eugene named, and the state "alerting forced off with `SITE_DETECTOR_ALERTING_FORCE_OFF` (on the api AND the
worker service, ADR-045 §5) until this item is fixed". Part C (HR-1) is the first fix under it; it does not close
the item (humidity and measured_hd remain).

Alternatives rejected: an entry in `AGENT_MEMORY.md` (frozen); `docs/architecture/BACKLOG-36-*.md` (the architect
could write it, but Eugene asked for the backend owner and a list that later items join); a root-level file (the
root already holds many docs; `docs/` is where readers look).

The candidate fixes, as Eugene listed them, are recorded as options, not decisions: (1) a per-pipe rest rule tied to
the heating setpoint or the outdoor temperature (part C takes it now); (2) a minimum duration per channel class;
(3) a per-quantity physical-limit table (ADR-048 D5 is the first, for saturation only); (4) learning labels from
Operator Feedback; (5) a longer clean calibration that includes a winter baseline; (6) a site-specific budget.

## 3. Part B: an env switch for the LSTM-VAE (tasks LV-1 .. LV-5)

### 3.1 What consumes the LSTM today, and what a missing LSTM does

| consumer | where | uses | today without a model | with the switch off (this plan) |
|---|---|---|---|---|
| sync upload: cold-start gate | `upload_checkpoint.py:43-126`, `routes/inference.py:243-279` | trains a model when the tenant has none; then loads it | upload fails (`NoModelAvailableError` → HTTP 400; load failure → 503) | no training, no load; upload proceeds (LV-2) |
| async upload: prepare + portion | `upload_prepare_consumer.py:121-176`, `upload_consumer.py:289-353` | same gate; each portion loads the checkpoint | job fails | no training; portions score without a model (LV-2) |
| upload scoring | `upload_portions.py:479-565` (`score_portion`), `:568-744` (`finalize_scores`) | LSTM forward per window: `anomaly_scores`, `threshold_used`, embeddings, **`sequence_timestamps`** | n/a | no forward pass; window timestamps still produced (D-B3) |
| upload rule alerts and episodes | `upload_portions.py:504-516, 614-725` | independent of the LSTM; ADR-014 B9: no LSTM alert row is built (`:644-667`) | n/a | unchanged |
| drift watch, inventory refresh, site detectors on upload | `cold_run_upload.py:392-442` | gated on `_dw_ts`, the window timestamps of the LSTM loop | n/a | must still run (D-B3) |
| live tick | `live/scoring.py:301-350` (`_score_measured`, the stream profile) | rules every tick; LSTM score when a model resolves | rules only, `lstm_skip_reason = "no_model"`, LLM explain off | rules only, `lstm_skip_reason = "lstm_disabled"`, LLM explain off, no DB lookup (LV-3) |
| live status | `live/detector_resolver.py`, `schemas/live.py:57-75`, `routes/live.py:188-204` | `detector_state` ready / missing / error | `missing` → UI "Live · not analysed" | new state `disabled` (LV-3), UI "Live · rules only" (LV-5) |
| online learner from feedback | `feedback_integrated.py:143-152` | feeds the confirmed sequence to the per-tenant learner (wrapped, non-critical) | logs and continues | not called (LV-3) |
| online learning API and worker | `routes/learning.py` (`/observe`, `/jobs/observe`, `/predict`), `workers/training_consumer.py:38-50` | trains the LSTM online | fails on the base-model load | HTTP 409 on the three routes, nothing enqueued; the worker acks a queued portion without loading a model (LV-3) |
| LSTM-only API routes | `/inference` (`routes/inference.py:63-207`), comprehensive inference (`inference_integrated.py`), backfill (`backfill.py:136-140`), bootstrap run (`bootstrap.py:60-123`) | need the model by nature | 503 / 404-style errors | HTTP 409 "LSTM-VAE is disabled (LSTM_VAE_ENABLED=false)" (LV-4) |
| episodes, anomaly list, thresholds, feedback active learner | episode writer, `active_learner.py:164-190` | rule and site-detector rows; the active learner retrains thresholds and weights from feedback, not the LSTM | n/a | unchanged |

Two findings decide the shape of the change:

- **Rules never needed the LSTM** (ADR-014 B9 on upload, ADR-016 §1.1 live): live already runs "rules only" with no
  model, and `enrichment.evaluate_rules` builds its pipeline with `detector=None` in measured mode
  (`enrichment.py:131-148`).
- **The upload's window timestamps come from the LSTM loop** (`score_portion` sets `sequence_timestamps` only after
  `predict_batch_enriched`, `upload_portions.py:553-561`), and `cold_run_upload.py:392-398` runs drift watch, the
  inventory refresh and the site detectors only `if _dw_ts`. Skipping the forward pass naively would silently stop
  all three on every upload. The plan keeps the timestamps.

### 3.2 Decisions

- **D-B1, the variable.** `LSTM_VAE_ENABLED`, read once at import in `src/config.py` (ml-engineer, LV-1), default
  True. Only `0`, `false`, `no`, `off` (case-insensitive, stripped) turn it off; unset, empty, `1/true/yes/on` keep
  it on; any other value keeps it on and logs one warning naming the value (a typo never changes behaviour). A pure
  parser `lstm_vae_enabled_from_env(raw)` holds this rule so it is testable. Every consumer reads the module
  attribute `src.config.LSTM_VAE_ENABLED` at call time (no `from src.config import LSTM_VAE_ENABLED` at import),
  so tests can monkeypatch it.
- **D-B2, uploads never fail because the LSTM is off.** `resolve_upload_checkpoint` returns
  `(None, False, None, "lstm_disabled")` without looking at the registry and without training, also when
  `train_model` is true (the operator's tick is ignored with that reason; failing the upload instead was rejected:
  "without failing uploads"). The sync route and the async portion consumer pass `detector=None` and load no
  checkpoint.
- **D-B3, upload scoring with no model.** `score_portion` with `detector=None` runs every rule stage as today, does
  no forward pass, and still sets `sequence_timestamps` for the windows the LSTM would have scored
  (`len(combined_df) - seq_len + 1` of them, through `_sequence_timestamps_for`); `scores`, `embeddings`,
  `uncertainties` stay empty. `finalize_scores` with no score calls no threshold calibration and returns
  `threshold_used = 0.0`, `threshold_method = "lstm_disabled"`. `cold_run_upload.py` keeps its `_dw_ts` gate: it is
  now fed. Rule alerts and episodes are equal to an enabled upload's (a test proves it against the constant-score
  stand-in of `tests/api/test_fixture_a_stuck_contract.py`).
- **D-B4, live.** `DetectorResolver.resolve()` returns None at once, with no DB lookup and no `torch.load`, and its
  state is a new `disabled`; `LiveScorer._score_measured` reports `lstm_skip_reason = "lstm_disabled"`. Readings
  persist, rules run on every tick as with no model. The legacy all-channels mode (`legacy_live_require_all_channels`
  True; no stream profile uses it, `config.py:2741-2744`) returns the event unscored as it does today with no
  model; that is stated, not changed.
- **D-B5, online learning.** Not fed from feedback; its three write/predict routes answer 409; the worker acks a
  queued portion and sets the job to `status="failed"` with `error=LSTM_DISABLED_DETAIL` ("LSTM-VAE is disabled
  (LSTM_VAE_ENABLED=false)") without loading the base model; a portion already recorded (a redelivery) is ignored
  first, so a finished job is never rewritten (ADR-059 D2). Read-only learner routes (`/statistics`, `/history`,
  `/drift`, `/models/.../active-version`) are left as they are. *(Corrected 2026-12-11, ADR-059: this line said
  "writes a job result 'skipped: lstm_disabled'"; the code and the LV-3 spec write `failed` with the detail.)*
- **D-B6, LSTM-only routes answer 409** with one shared detail text, before any registry lookup.
- **D-B7, the `disabled` state reaches the UI.** `schemas/live.py` adds `disabled` to `DetectorState` and
  `DETECTOR_STATES` (LV-3); the web enum and badge follow after `gen:api:refresh` (LV-5). Without LV-5 the web's
  zod enum would reject the value and the status fetch would fail, so LV-3 and LV-5 ship in one pull request and
  Eugene sets the variable only after both the api and the web service run that commit.
- **Smallest change, rejected alternatives.** A "null detector" returning zeros (a score of 0 would be displayed and
  persisted as if measured); emptying `anomaly_scores` without timestamps (stops drift watch, inventory and site
  detectors, see 3.1); reporting `missing` in live (the badge would say "not analysed" while the rules run); a
  per-tenant switch (Eugene asked for env configuration).

### 3.3 What the UI shows with `LSTM_VAE_ENABLED=false`

- Live badge: **"Live · rules only"** instead of "Live · SSE" / polling (LV-5); "Stalled" still wins. The live score
  line gets no new points (no `anomaly_score` on new readings). No LLM explanation is started from live ticks (as
  today with no model).
- Upload panel (sync): "sequences processed" **0**, "anomalies detected" = the rule alerts, "threshold" **0**
  (`threshold_used` 0.0; `threshold_method` and `training_skipped_reason` say `lstm_disabled`, but the panel does not
  show them today, `operations.ts:27-34`). The upload succeeds where today a tenant without a model gets HTTP 400.
- Anomaly list, episodes, thresholds page, site-detector panel, drift-watch page: unchanged; the "LSTM / drift"
  chips count no new LSTM rows, which upload never builds anyway (ADR-014 B9).
- Feedback page: verdicts are recorded as today; `learning_triggered` still comes from the active learner (thresholds
  and weights), not from the LSTM.
- With the variable unset nothing changes anywhere.

### 3.4 Deployment and limits

Set `LSTM_VAE_ENABLED=false` on **both** the api and the worker service (uploads run in both, as for
`SITE_DETECTOR_ALERTING_FORCE_OFF`) and restart; unset it to return. Stored models, registry rows and online-learner
artifacts are not touched, so turning it back on resumes with the deployed model.

**Let in-flight jobs finish before flipping the switch** (added 2026-12-11, ADR-059 D5, review note N4). The switch
is read at import, so it changes only at a restart. Before setting or unsetting `LSTM_VAE_ENABLED`, wait until no
async upload job is `pending` or `running` (Operations page). An upload job that spans the restart mixes portions
scored with the LSTM and portions scored without it, and `finalize_scores` then calibrates the threshold over a
partial score set; the job does not fail and rule alerts are unaffected. Online-learning and full-retrain jobs that
are still queued at a switch-off restart end `failed` with the shared detail.

Full retrain (`POST /api/models/{tenant_id}/train`, `src/workers/retrain_consumer.py`) obeys the switch since
ADR-059 D1: the route answers 409 and the worker fails a queued job with the shared detail. Shadow retrain
(`src/models/shadow_retrain.py`) is called only from operator scripts under `scripts/` and is not gated.

## 4. Part C: a heating pipe at rest while heating is not demanded (tasks HR-0, HR-1, HR-2)

### 4.1 Physics and the data a site has

A heating pipe's temperature rests when the circuit is not asked for heat: the valve is closed or the pump stops,
and the climate computer holds the pipe at its minimum or lets it settle. That is a controlled rest, and it repeats
at the same level (REAL-1 S3). It is not demanded when the greenhouse air is warmer than the heating setpoint, or
when the outside is warmer than the inside. The tenant inventory has exactly these channels
(`real_data_check.json`, `channels`): `measured_pipe_1_temp` and `_2_temp` (`heating_circuit` / `pipe_temperature`,
`circuit:1`, `circuit:2`), `temperature` (`indoor_sensor` / `air_temperature`), `calculated_heating_temp`
(`setpoint` / `heating_temperature_setpoint`, status measured) and `outdoor_temp` (`exogenous_weather` /
`air_temperature`). They are declared by role and quantity (`channel_roles.py:65-128`), so the rule names no channel.

### 4.2 Decision C1: the heating-rest explanation

For a stuck_tolerant binding whose inventory (role, quantity) is in `SITE_HEATING_REST_CHANNELS`
(`(("heating_circuit", "pipe_temperature"),)`), a flat window is cleared like a window at a dwell value, **at any
level**, when heating is not demanded over that same trailing window:

- **Per sample i** of the channel: when the bound context holds a heating-setpoint channel and both the air and the
  setpoint are finite at i: not demanded = `air - setpoint > margin`. Otherwise, when it holds an outdoor channel and
  both are finite: not demanded = `outdoor - air > margin`. Otherwise i has no demand data. `margin` is the air
  channel's noise floor over the clean weeks (the larger of the robust std of first differences and the smallest
  non-zero step, `stuck_tolerant._noise_floor`), so air hovering at the setpoint counts as demanded.
- **Per sample t** (the window `[t - min_hours, t]` the flatness test already uses, `_rolling`): explained when the
  window's samples with demand data are at least `SITE_HEATING_REST_MIN_COVERAGE` (0.5) of its samples and at least
  `SITE_HEATING_REST_SHARE` (0.5) of them are "not demanded". Causal: only samples up to t.
- The trailing window, not "the rest so far" (ADR-048 D5 uses the rest so far for light): a pipe that stays flat
  after heating is demanded again is exactly the fault to catch, and the window lets the flag rise within
  `min_hours / 2` of demand returning, whatever happened earlier in the rest.

Plan: such a binding's `Bound.context_channels` become (the light channel when one exists, as today; then the first
usable indoor `air_temperature`, the first usable `setpoint` / `heating_temperature_setpoint`, the first usable
`exogenous_weather` / `air_temperature`), each only when present and never the bound channel. Every other binding's
Bound is unchanged. The light key for ADR-048 D5 is then found by its binding's quantity, not by position.

Calibration writes `params["heating_rest"] = {"air", "setpoint", "outdoor", "margin"}` (keys; None for a missing
source) only when the context is given, the binding qualifies, the air channel has finite clean samples with a
positive noise floor, and at least one of setpoint and outdoor is in the context channels. `context_signature` also
digests the block without `margin`; for every binding that gets no block the digest is the same value as today
(`site_context.context_signature` drops None parts), so only pipe bindings recalibrate once after deploy (the
CTX-4 signature gate). Evidence keys do not change (pinned by
`tests/models/test_site_detection_stuck_tolerant.py::test_evidence_is_json_and_has_no_series`).

Six new plain constants in `src/config.py`, each a definition (a role/quantity pair, or 0.5 meaning "most"), not
tuned on data: `SITE_HEATING_REST_CHANNELS`, `SITE_HEATING_DEMAND_AIR = ("indoor_sensor", "air_temperature")`,
`SITE_HEATING_DEMAND_SETPOINT = ("setpoint", "heating_temperature_setpoint")`,
`SITE_HEATING_DEMAND_OUTDOOR = ("exogenous_weather", "air_temperature")`, `SITE_HEATING_REST_MIN_COVERAGE = 0.5`,
`SITE_HEATING_REST_SHARE = 0.5`.

### 4.3 "No config means unchanged behaviour"

Read as: a detector called without a site context, a site whose pipes are not declared `heating_circuit` /
`pipe_temperature`, or a site with no indoor air channel or with neither a setpoint nor an outdoor channel, gets
exactly today's params and episodes. The rule does **not** need a stored operational config: the explanation comes
from the inventory, which every site has after its first upload. This is why it acts in CTX-7's `no_config` arm
too. If Eugene meant "only with a stored config", the rule needs an opt-in key in `operational_config`; say so and
the architect re-plans (§6 Q3).

### 4.4 Alternatives considered

- **The pipe's other circuit** (rest explained when the other circuit rests too): rejected. A logger freeze freezes
  both circuits at once, so the rule would explain exactly the shared fault REAL-1 S6 calls "whole site flat".
- **The stored temperature band's lower end** (`operational_config.setpoints.temperature`): rejected for now. It is a
  crop target, not the controller's heating setpoint; in the code default document (tomato, day 18-26) it would
  explain almost every daytime rest.
- **An outdoor-temperature threshold learned from clean weeks**: a tuned, site-specific number; `outdoor > air` is a
  physical definition and needs none.
- **Exit by one quantisation step** (Eugene's description of the false rests): known only when the rest ends, so it
  cannot decide a live, ongoing episode causally. Kept as a reading aid, not a rule.
- **Minimum duration per channel class**: changes every pipe, also the true freezes; recorded in BACKLOG-36.

### 4.5 What it can and cannot do, stated before any run

At most the 99 false pipe episodes of arm full can go (32 + 67). The 16 true pipe episodes (8 + 8) can go too when
heating was not demanded during them: a pipe probe that freezes while heating is off cannot be told from a resting
pipe by these readings. Humidity and measured_hd noise is untouched. A real freeze while heating is demanded is
still flagged. If the whole logger freezes, the air channel freezes too and its own stuck_tolerant binding (9 of 9
true in arm full) flags it.

### 4.6 Measurement and the success test (HR-2)

HR-2 re-runs CTX-5's recheck runner unchanged with the code default document (like for like with CTX-7), the CTX-7
follow-up tool with `--previous` = CTX-7's result, and a small new table: per arm and per pipe channel the true /
false / unclear counts of REAL-1, CTX-7 and now, and per arm how many of REAL-1's true stuck_tolerant episodes are
still overlapped by a current stuck_tolerant episode. Eugene's success test ("pipe false episodes drop clearly and the
true stuck episodes stay covered", REAL-1 measured 41 true, CTX-7 measured all 41 still covered, both 2026-12-11) is
computed and reported, never enforced by an acceptance criterion. "Clearly" is Eugene's judgement on the decision
card.

### 4.7 Pins searched before the worker runs (lessons)

The architect searched `tests/` of `.claude/worktrees/CTX-7` with the Grep tool:

- calibrate / detect signatures do not change, so the calibrate spy of
  `tests/research/product/test_site_run_detector.py:67-80` and the signature pin
  `test_site_detection_stuck_tolerant.py:367-378` stay valid;
- `test_site_detection_stuck_tolerant.py::test_plan_binds_only_scorable_channels` (:330-349) plans a
  `heating_circuit` binding of quantity `water_temperature`, which the rule does not match: its Bound stays equal;
- the product harness freezes `measured_pipe_1_temp` in a synthetic frame (`tests/research/product/conftest.py`,
  `tests/research/injection/conftest.py:37-40`) with indoor 18-24 °C, outdoor 12-16 °C and no setpoint column: by
  reading, outdoor is never above indoor, so no injected freeze is explained and `test_run_product_stuck.py:45`,
  `test_site_run_detector.py`, `test_real_data_check.py:433` and `test_product_faults.py` keep finding it;
- no test compares a planned Bound or stuck_tolerant params of a `pipe_temperature` binding.

No pin was found, so no fix task is planned. HR-0 (qa-engineer) repeats the search with commands, computes the
synthetic frame's largest outdoor-minus-indoor value, runs the named suites on the base and records all of it in
`docs/coverage/adr-055-stuck-tolerant-pins.md`; a hit it finds goes back to the architect before HR-1 is dispatched.

## 5. Tasks and pull requests

| task | owner | base | what |
|---|---|---|---|
| BK-1 | backend-engineer | origin/main | `docs/BACKLOG.md` with BACKLOG-36; own pull request |
| LV-1 | ml-engineer | origin/main | `LSTM_VAE_ENABLED` and its parser in `src/config.py` |
| LV-2 | backend-engineer | agent/LV-1 | uploads (sync and async) with the switch off |
| LV-3 | backend-engineer | agent/LV-2 | live resolver and status `disabled`, online learning |
| LV-4 | backend-engineer | agent/LV-3 | 409 on the LSTM-only routes |
| LV-5 | frontend-engineer | agent/LV-4 | web enum, badge, regenerated OpenAPI; pull request agent/LV-5 → main |
| HR-0 | qa-engineer | origin/main | pin search report |
| HR-1 | ml-engineer | agent/HR-0 | constants, plan, calibration, detection, tests |
| HR-2 | qa-engineer | agent/HR-1 | re-measure on the tenant file; pull request agent/HR-2 → main |

Parts B and C both add constants to `src/config.py` in different places; the second pull request to merge may need a
trivial rebase. No task changes `SITE_DETECTOR_ALERTING_ENABLED`; the kill switch is Eugene's (ADR-045 §5).
Single replica (`CLAUDE.md`): nothing here caches between calls or adds per-replica state.

## 6. Questions for Eugene

1. Part B, forced training: with the switch off, an upload with "train model" ticked proceeds without training and
   says `lstm_disabled`. Prefer an HTTP 400 instead?
2. Part B, the upload panel shows "0 sequences" and threshold 0 while the switch is off. A frontend line that says
   "LSTM-VAE off" there is one more small task, if wanted.
3. Part C, §4.3: the heating-rest rule acts from the inventory, without a stored config. Keep that, or require an
   opt-in in the stored config?
4. Part B, §3.4: also stop the retrain / shadow-retrain workers while the switch is off? *(Answered for the
   retrain route and worker by ADR-059 D1 after the LV-5 review: yes. Shadow retrain is operator-script only and
   stays ungated unless Eugene asks.)*
</content>
</invoke>
