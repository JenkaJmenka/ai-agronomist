# ADR-031: F1 review fixes (addendum to ADR-018)

- Status: Accepted (2026-12-09, Eugene's goal brief: every note of the F1 review is fixed in the same PR, none
  deferred by choice; where the review offers two fixes, the code fix is taken)
- Date: 2026-12-09
- Deciders: architect (for Eugene)
- Source: `docs/review/review-f1.md` (NEEDS FIXES): B1, B2, S1 to S7, N1 to N9, the "Type hints" and "Test quality"
  remarks, the guardrail warnings. Verifier follow-ups in `tasks/done/verifier-F1-b.json` (RuleHit nulls through
  `model_construct`, NULL `end_ts`, untested caps) and `tasks/done/verifier-F1-c.json` (`high_anomalies` kept,
  `written is True` guard not pinned, rollback on the caller's session).
- Related: ADR-018 §4.1, §4.3, §5.3, §7.3 (amended here, pointers added there); ADR-024 §2, §8.1; ADR-027 §2
  (wording of the affected-tests criterion); ADR-028 §5 (stacked tasks, one PR).
- Tasks: backend-engineer `F1R-B1`, `F1R-S5`, `F1R-S6a`, `F1R-S6b`, `F1R-N5`, `F1R-S4`, `F1R-LIVE`, `F1R-EV1`,
  `F1R-EV2`, `F1R-B2`, `F1R-S1`, `F1R-WR`; qa-engineer `F1R-QA-writer`, `F1R-QA-enqueue`, `F1R-QA-cap`,
  `F1R-QA-live`, `F1R-QA-pack`, `F1R-QA-windows`, `F1R-QA-validator`, `F1R-QA-worker`.
- Amended by ADR-039 §2.3, §10.1 (2026-12-10; task `F1-BASELINE-MIN`): §5 S3, the baseline length. In force from
  the merge of that task. The original text of §5 is kept.

All code references were read on the working tree (it holds F1-b, F1-c, F1-d) on 2026-12-09.

## 0. Triage

| Note | Decision | Section | Tasks |
|---|---|---|---|
| B1, F1-c follow-up 3, N8 | Savepoint inside the enqueue, explicit commit at the call sites, no `rollback()` | §1 | F1R-B1, F1R-QA-enqueue |
| B2 | Code fix (a): closed sensor vocabulary in the validator; the strict xfail marker goes | §2 | F1R-B2, F1R-QA-validator |
| S1, N6 | A bad `LLM_*` value skips only the `llm.explain` binding; one backoff constant | §7 | F1R-S1, F1R-QA-worker |
| S2, N1, S7, F1-b follow-ups 1 and 2 | Typed `RuleHit` with nullable fields, honest `rule_id`, templated baseline strings | §6 | F1R-EV1, F1R-QA-pack |
| S3, N2, N3 | 24 h episode window, the detector's own day/night functions, provenance filter | §5 | F1R-EV2, F1R-QA-windows |
| S4, S5 (live), N7, F1-c follow-up 2 | Flag kept until the write persisted; enqueue in its own task; guard not held while publishing | §8 | F1R-S4, F1R-LIVE, F1R-QA-live |
| S5 (publish) | One time budget per enqueue call | §3 | F1R-S5, F1R-QA-enqueue |
| S6 | Code fix: a per-tenant daily call counter, reserved atomically by the consumer | §4 | F1R-S6a, F1R-S6b, F1R-QA-cap |
| N5 | Reaper for stale `pending` rows in the API lifespan | §9 | F1R-N5, F1R-QA-cap |
| N4 | ADR-018 §7.3 wording corrected (no code) | §10 | none |
| N9 | No change | §10 | none |
| F1-c follow-up 1 | `high_anomalies` dropped from `persist_upload_episodes` | §10 | F1R-QA-writer, F1R-WR |
| F1-b follow-up 3, test-quality remarks | Tests | §11 | qa tasks |
| Type hints | Fixed in the task that owns the file | §10 | F1R-B1, F1R-EV1, F1R-B2, F1R-WR |

## 1. B1: the enqueue never rolls back the caller's session

**Problem.** `enqueue_explanations` runs on the caller's session and calls `db.rollback()` on any error
(`explain_enqueue.py:43-49`). At both upload call sites the session still holds the uncommitted inventory refresh
(`site_inventory.py:247-248`), and the rollback expires `job`, so `job.failed_portions`
(`upload_consumer.py:714`) raises `MissingGreenlet` and the upload job fails because of an optional feature.

**Decision.**

1. Each DB phase of the enqueue runs in `async with db.begin_nested():` followed by `await db.commit()`: the
   pending-row phase (`_insert_pending`, which no longer commits itself) and the phase that marks rows
   `failed`/`publish_failed`. An error rolls back the savepoint only. The module contains no `rollback()` call.
   This is the pattern `refresh_site_inventory` uses (`site_inventory.py:261`).
2. Both call sites commit their own work first, with an explicit `await db.commit()` directly before the call
   (`cold_run_upload.py:419`, `upload_consumer.py:698`). The comment "after the episode rows and the site
   inventory are committed" becomes true. A failure of that commit is an upload failure and propagates like any
   other persistence error. This also states N8 in the code: on the sync path the request's writes are committed
   at this point, and a later exception in the route does not undo them. `get_db` commits at the end of the
   request anyway (`src/db/session.py:105-108`), so the outcome of a successful request does not change.
3. `LlmSettings.from_env()` is read before any DB work, so a malformed `LLM_*` value touches no session.
4. The second failure log (marking `publish_failed` failed) is a WARNING, not `except Exception: pass`
   (`explain_enqueue.py:79-80`, guardrail "silent failures").

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Savepoint + explicit caller commit (chosen)** | The review's first fix. No new session factory in the call path; the tests and the harness keep passing their own session. Cost: when the connection itself is broken, the savepoint release or the commit fails and the session is unusable afterwards. The upload cannot finish in that state anyway (`set_job_result` needs the same connection), and the caller's work is already committed. |
| Enqueue in its own session (`AsyncSessionLocal`) | Fully isolated, but every upload test with the LLM on must patch the global factory, and the SQLite write guard of the live path would need a second session to coordinate. |
| Keep `rollback()` and re-load `job` after the call | Still drops the inventory refresh, and every future caller must know the rule. |

## 2. B2: the validator flags a sensor the site does not have (code fix)

**Problem.** `_unmeasured_names` (`f1.py:123-131`) only knows names that are in the inventory with a status other
than `measured`. A sensor that is absent from the inventory passes, and the row is stored `explained`. ADR-018 §5.3
bullet 3 forbids this.

**Decision.** `f1.py` gets a closed vocabulary, `F1_SENSOR_VOCABULARY`: quantity id → the terms an answer may
use for it. Keys are the ADR-016 quantity names where one exists.

| Quantity id | Terms |
|---|---|
| `air_temperature` | air temperature, temperature, temp |
| `relative_humidity` | relative humidity, humidity, rh |
| `co2` | co2, carbon dioxide |
| `vapour_pressure_deficit` | vpd, vapour pressure deficit, vapor pressure deficit |
| `global_radiation` | radiation, light intensity, light level, light sensor, par sensor, lux |
| `canopy_temperature` | canopy temperature, leaf temperature, plant temperature |
| `pipe_temperature` | pipe temperature, heating pipe |
| `vent_position` | vent position, vent opening, window position |
| `screen_position` | screen position |
| `wind_speed` | wind speed |
| `soil_moisture` | soil moisture, substrate moisture |
| `ec` | ec, electrical conductivity |
| `ph` | ph |

Rule, applied to the same texts as today (hypothesis labels, the likely-cause label, check steps; `missing_data`
is not checked, that is where an absent sensor belongs):

- A quantity is **measured on the site** when some inventory item with status `measured` names one of its terms
  in its `channel_key` or `quantity` (same normalisation and word-boundary match as `_names_any`), or its
  normalised `quantity` equals the quantity id.
- A text that names a term of a quantity that is not measured on the site makes the answer
  `ungrounded_output:unmeasured_channel`. The existing inventory-name check stays; both use this one rule name.
- The prompt does not change (rule 2 already says it), so `PROMPT_VERSION` stays.

The test `test_answer_citing_absent_sensor_is_stored_unknown` then passes. Its `xfail(strict=True)` marker is
removed and the test stays as a normal test: deleting the test would leave the fix without its pin.

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Closed vocabulary in the validator (chosen)** | Deterministic, no model call, errs toward `unknown`. Limits: a sensor outside the list still passes; the "measured" test is loose (a site that measures only pipe temperature satisfies "temperature"); a site whose channels have opaque keys and no quantity gets `unknown` for any answer that names a quantity. That last case is the intended reading of "only what the site has". |
| Amend ADR-018 §5.3 to accept the gap | Eugene's brief: the code fix wins. |
| Flag every noun phrase followed by "sensor"/"reading" | Unbounded false positives ("handheld reading"). |
| Read the terms from vendor role maps | They do not exist yet (ADR-016 P1a is not planned, ADR-030 §13). When a role map lands, its quantities are added here by a new task. |

The list is data in `src/api/services/llm/f1.py` (backend-engineer). It names quantities, not detectors or
thresholds. Adding a term needs no ADR; removing the check does.

## 3. S5: one time budget for publishing per enqueue call

**Decision.** New setting `LLM_PUBLISH_TIMEOUT_SECONDS` (`LlmSettings.publish_timeout_seconds`, default 5.0). It
is a budget for the whole publish loop of one `enqueue_explanations` call. Each publish runs in
`asyncio.wait_for` with the remaining budget. A publish that fails fast (`ConnectionError`) spends almost
nothing and the next id is still tried, as today. When the budget is used up, the remaining ids are not
attempted. Every id that was not published ends `failed`/`publish_failed`.

**Trade-offs.** A per-message timeout (the review's wording) lets the sync upload request wait
`LLM_EXPLAIN_MAX_PER_UPLOAD` × timeout when the broker hangs (100 s at the defaults). Stopping at the first
failure is simpler but changes `test_publish_failure_marks_failed`, where the second message must still go out.
A timeout inside `src/mq/connection.py` would change every publisher of the upload pipeline, which this review
does not cover.

The live path additionally moves the enqueue out of the writer loop (§8).

## 4. S6: the daily cap counts provider calls, atomically (code fix)

**Problem.** The cap counts `episode_explanations` rows created today, at enqueue time
(`explain_enqueue.py:125-134`). Re-runs by the consumer are not counted, and two concurrent enqueues read the
same count.

**Decision.**

- **Table `llm_daily_usage`** (next free migration on `origin/main`, 037 today): `tenant_id` String(255), `day`
  Date (UTC), `calls` Integer NOT NULL default 0, primary key `(tenant_id, day)`. Model `LlmDailyUsage` in
  `src/db/models.py`.
- **`src/api/services/llm/usage.py`**: `reserve_call(db, *, tenant_id, cap, now=None) -> bool` is one statement,
  `INSERT … ON CONFLICT (tenant_id, day) DO UPDATE SET calls = calls + 1 WHERE calls < :cap RETURNING calls`; no
  returned row means the cap is reached. `cap <= 0` returns `False` without SQL. `release_call` decrements
  (never below 0). `calls_today` reads. None of them commits.
- **Consumer** (the enforcement point): after the settle check and the evidence-hash skip, directly before
  `gateway.complete`, it reserves one call and commits. No unit → the row ends `failed` with error `daily_cap`,
  no provider call, no retry. When the gateway raises `LlmDisabled` or `EgressViolation` (no provider call was
  made), the unit is released. One unit is one `gateway.complete`; its transport retries (at most
  `LLM_MAX_RETRIES`) are not counted separately.
- **Enqueue** (a filter, so that over-cap episodes get no row as before): remaining = cap − `calls_today` − the
  tenant's rows with status `pending`. A pending row is a call that has not happened yet. This read is not
  atomic and does not need to be: when two enqueues overshoot, the consumer refuses the extra calls.

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Counter table, reserved by the consumer (chosen)** | One atomic statement on both PostgreSQL and SQLite, no lock. Cost: one migration, and a row that loses the race ends `failed`/`daily_cap` instead of having no row. |
| Document the gap (the review's first option) | Eugene's brief. |
| `call_count` column on `episode_explanations` + `SELECT … FOR UPDATE` | Needs a per-tenant lock row that does not exist, and SQLite has no `FOR UPDATE`. |
| Count every transport retry | The gateway would need a DB session; the retry count per call is already bounded by a setting. |

A row that ended `daily_cap` is not re-driven the next day. That is v1 behaviour, the same as an episode over
the upload cap.

## 5. S3, N2, N3: the reading windows

- **S3.** The episode statistics cover `[onset, onset + min(end − onset, 24 h)]` (`EPISODE_WINDOW_CAP`, the same
  24 h as `BASELINE_CAP`). The baseline keeps the same length as the episode window, before the onset. The query
  is bounded by these two limits, so it reads at most 48 h of rows. `WindowStats` gets `span_minutes`: the
  length of the window the statistics were computed over. With `episode.duration_minutes` next to it the model
  can see that a three-day episode is described by its first day.
  > **Amended by ADR-039 §2.3 (2026-12-10, task `F1-BASELINE-MIN`).** "The baseline keeps the same length as the
  > episode window" is replaced by: baseline length = clamp(episode window length, 6 h minimum, 24 h cap), that
  > is `min(max(ep_len, BASELINE_MIN), BASELINE_CAP)`. A 0-minute or 5-minute episode gets 6 h of history instead
  > of none or 5 minutes; from 6 h upward nothing changes. In force from the merge of `F1-BASELINE-MIN`; until
  > then the sentence above describes the code. Unchanged: the 24 h episode window, the 48 h upper bound of the
  > read, and `span_minutes` as the requested window length (ADR-039 §2.4 limit 1). Reasons and trade-offs:
  > ADR-039 §2.

  *Trade-off.* Aggregating in SQL needs JSON extraction per key, which differs between PostgreSQL and SQLite and
  fails on non-numeric values; the slope needs four more sums per channel. Selecting only the needed JSON keys
  has the same dialect risk. A bounded window removes the unbounded read with no dialect code. The first 24 h
  are kept, not the last, because the cause is at the onset.
- **N3.** For an episode whose `source` is NULL, the readings query adds `non_synthetic_source(RawReading.source)`
  (`src/db/provenance.py:44`). For an episode that is itself synthetic (`source` starts with the synthetic
  prefix), all rows are read: the injected values are what the detector saw.
- **N2.** Checked against the detectors: they also use the UTC hour (`band_breach_detector.py:123`,
  `window_stages.py:702-711`) and fall back to the day band when `night` is null (`band_breach_detector.py:68-70`).
  Two differences remain: without a `day_window` the detector uses 6–22 (`band_breach_detector.py:49-50`) and the
  builder said "always day" (`evidence.py:127`); and the detector rejects a band that is not finite or has
  `lo >= hi` (`:77`). The builder now calls the detector's own `_is_day` and `_pick_band`
  (`src/models/band_breach_detector.py:48-79`) instead of its copies. A band the detector rejects produces no
  `Setpoint` item.
  *Trade-off.* These are private names of an ml-engineer module. Importing them means a rename breaks the import
  at once, which is the coupling wanted here; a copy drifts silently, as it did. Making them public is an
  ml-engineer change with no behaviour and is not needed for the fix.

## 6. S2, N1, S7 and the NULL `end_ts`: the shape of the pack

- **S2.** `RuleHit.hit_count`, `first_offset_min` and `last_offset_min` become `int | None` / `float | None` with
  default `None` (`types.py:52-54`). The builder uses the normal constructor. A built pack validates again from
  its own dump. ADR-018 §4.1 row `rule_hits`: these three are null when no per-tick source is persisted.
- **N1.** `rule_id` is the detector id (no per-rule id is persisted). `channel` is the episode's channel when it
  has exactly one, else null; the episode item lists all channels.
- **NULL `end_ts`.** `anomaly_episodes.end_ts` is NOT NULL (`src/db/models.py:818-819`), so the branch
  `rec.end_ts is not None … else onset` (`evidence.py:164`) is dead code that would report a wrong zero duration.
  It is removed. A zero duration now only appears when `end_ts` equals `onset_ts` (a live episode at its first
  tick).
- **S7.** `BaselineHypothesis.evidence` is written from templates only. Nothing from
  `root_cause_details["reasoning"]`, `["pattern_explanation"]` or `["evidence"]` is copied. The templates use
  tokens from our own code that match `^[A-Za-z][A-Za-z0-9_]{0,63}$` (anything else is dropped):
  - `Rule-based pattern: {pattern_type}`
  - `Rule-based fault type: {fault_type}`
  - `Rule {rule} fired on: {sensors}` per `rule_votes` entry (`Rule {rule} fired` without sensors)
  - `Affected sensors: {sensors}` from `affected_sensors`

  Lists are capped at `LLM_MAX_SERIES_LEN`. `MAX_EVIDENCE_STRING` goes away. This restores the ADR-018 §4.3
  amendment ("from templates, short, and never from raw values"); the F1-b brief had allowed copying.
  *Trade-off.* The model loses the analyzer's prose. That prose quotes sensor values at peak
  (`comprehensive_pipeline.py:1589-1604`), which is exactly what the guard cannot check. The cause code, the
  confidence, the rule names and the sensors remain.

## 7. S1, N6: a bad LLM setting stops only the LLM queue

`build_bindings` wraps the whole LLM binding in `except Exception` (`src/workers/main.py:170-183`): an invalid
setting logs one ERROR and `llm.explain` is not consumed; every other queue starts. `LlmSettings.from_env`
stays strict, as the runbook describes (T20).

*Trade-off.* Falling back to default timeouts would start a consumer whose handler raises the same `ValueError`
on every message, so each message would burn its retries and end in the DLQ. Without a consumer the messages
wait in the queue and are processed after the setting is fixed; the reaper (§9) shows the rows as failed in the
meantime.

N6: `gateway.py` exposes `DEFAULT_BACKOFF_BASE_S = 0.5` and uses it as the default of `backoff_base_s`;
`_llm_explain_handler_timeout` imports it. The margin becomes the named constant
`LLM_EXPLAIN_HANDLER_MARGIN_SECONDS = 60.0` in `src/workers/main.py`.

## 8. S4, S5 (live), N7: the live sink

- **S4.** A seq leaves `_awaiting_open_write` only when a write of it returned (True: enqueue; False: the key
  belongs to another path, nothing to enqueue), or when the drained item is the closed one. A write that raised
  keeps the flag, so the next `extended` write that persists the row enqueues the explanation.
- **S5.** `_drain` no longer awaits the enqueue. It starts `_enqueue_explanation(seq)` as a task held in a set
  (the rule of ADR-028 §4 N4). `aclose()` waits for these tasks with the existing bound
  (`_DRAIN_TIMEOUT_SECONDS`) and cancels what is left, so a caller that awaits `aclose()` still sees the publish
  done. This meets ADR-018 §7.3 step 5.
- **N7.** `enqueue_explanations` takes `db_guard`, an optional factory of an async context manager. It is entered
  around each DB phase and never around the publish loop. The sink passes its write guard on SQLite and no
  longer wraps the whole call (`episode_store.py:255-257`).
- **F1-c follow-up 2.** The `written is True` guard gets its own test with a spy on `enqueue_explanations`
  (today the test passes without the guard, because the enqueue drops ids with no row).

## 9. N5: stale `pending` rows

`src/api/services/llm/pending_reaper.py`, started from the API lifespan when `LLM_ENABLED` is set (the pattern
of the daily inventory task, `src/api/main.py:170-180`; single replica). Every
`LLM_PENDING_REAP_INTERVAL_SECONDS` (default 600) it sets rows that are `pending` and older than
`LLM_PENDING_MAX_AGE_SECONDS` (default 3600, by `created_at`) to `failed` with error `stale_pending`. It lists
the tenants that have such rows and updates per tenant, so every UPDATE filters `tenant_id`.

A late message is not lost: the consumer skips only rows that are `explained`/`unknown` with the same evidence
hash (`llm_explain_consumer.py:94`), so a row marked `stale_pending` is explained when its message finally
arrives. Because of that, reaping too early costs nothing but a temporary "failed" in the UI.

*Trade-offs.* Reaping inside `enqueue_explanations` never runs for a tenant that produces no new episode.
Mapping old pending rows to "failed" at read time leaves the rows pending for the cap filter of §4. A task in
the worker process would also work; the API already has the lifespan pattern and its test style.

## 10. Smaller decisions

- **N4.** ADR-018 §7.3 said a settle re-publish "keeps the message's attempt count"; the code sends
  `attempt=0` (`llm_explain_consumer.py:84`). The handler does not receive the attempt
  (`src/workers/main.py:223`), and the settle check runs before any provider call. ADR-018 §7.3 now says: the
  settle re-publish carries attempt 0. No code change.
- **N9.** No change to the single-replica constraint.
- **`high_anomalies`.** Removed from `persist_upload_episodes` (`anomaly_episode_writer.py:307`, `:322-323`).
  The test file that still passes it is fixed first (`tests/api/test_upload_episode_persistence.py:140`, `:247`),
  so no branch is red in between.
- **Type hints.** `_insert_pending(reason: Literal["upload", "live"])`; `found: list[tuple[str, str, datetime]]`
  (`anomaly_episode_writer.py:439`); `out: list[ChannelWindow]` (`evidence.py:222`); the bare `assert` in
  `validate_f1` (`f1.py:179`) becomes an explicit branch that returns `ungrounded_output:schema_parse`, so `-O`
  cannot remove the narrowing.

## 11. Task structure

### 11.1 Owners and stacking

Source changes are backend-engineer tasks with no test file in scope; every new or changed test is a
qa-engineer task (Eugene's brief, as ADR-028 §5). All tasks start from `origin/main`, which holds F1-b, F1-c
and F1-d, or from another task's branch through `base_ref`. `depends_on` stays empty, because `dispatch.sh`
accepts a dependency only when it is merged and these tasks merge as one PR. The orchestrator dispatches a
stacked task only after its base has a verifier PASS, and never merges a branch into its base before that
(`.agents/lessons.md`, T3).

```
origin/main
├─ F1R-B1 ─ F1R-S5 ─┬─ F1R-S6a ─ F1R-S6b ─ F1R-N5 ─ F1R-QA-enqueue ─ F1R-QA-cap
│                   └─ F1R-S4 ─ F1R-LIVE ─ F1R-QA-live
├─ F1R-EV1 ─ F1R-EV2 ─ F1R-QA-pack ─ F1R-QA-windows
├─ F1R-B2 ─ F1R-QA-validator
├─ F1R-S1 ─ F1R-QA-worker
└─ F1R-QA-writer ─ F1R-WR
```

The five chains touch disjoint files, so their tips merge without conflict. The two branches after `F1R-S5`
also touch disjoint files (`episode_store.py` on one side). `F1R-S4` is based on `F1R-S5` only because
`F1R-LIVE`, stacked on it, needs the `db_guard` parameter of `F1R-B1`.

### 11.2 Not in these chains

`PR-6`, `PR-17` and `PR-23` (ADR-030, `todo`) also edit `cold_run_upload.py` and `upload_consumer.py`. They are
gated and must not run in parallel with `F1R-B1`.

### 11.3 Tests that are red between a backend task and its qa task

Three backend tasks change behaviour that existing tests pin, and the tests belong to another owner:

| Task | Known-red tests until | Symptom |
|---|---|---|
| F1R-B2 | F1R-QA-validator | `test_answer_citing_absent_sensor_is_stored_unknown`: `XPASS(strict)` |
| F1R-EV1, F1R-EV2 | F1R-QA-pack | `test_golden_packs_are_reproducible` (all parameters): byte mismatch; `test_baseline_hypothesis_from_incident_in_span` and `test_raw_series_never_reaches_provider`: `AssertionError` on the baseline evidence strings |

**Decision.** Each of these tasks names its known-red tests in its acceptance. The verifier deselects exactly
those, requires everything else to pass, and checks that each known-red test fails with the named symptom (a
known-red test that passes means the change is missing). The Stop gate blocks the worker once on these failures
and lets it stop the second time (`.claude/hooks/stop_gate.py:28`); the spec tells the worker not to touch the
tests. CI never sees such a branch alone: the PR contains the qa task that turns the tests green.

**Trade-offs.**

| Option | Why not chosen |
|---|---|
| **Named known-red tests (chosen)** | Keeps one owner per path, as briefed. Cost: three branches are red on purpose, and the verifier must compare a failure list. |
| Put the affected test files into the backend task's `files_scope` | `CLAUDE.md` allows a worker to carry the tests of its own change, and it would keep every branch green. It is the simpler alternative if the known-red branches cause friction; it contradicts the owner split of the brief, so it is not chosen here. |
| qa task first | Works only where the test change is valid on `main` too. That is the case for `high_anomalies` (§10) and is used there. |

### 11.4 What a backend task is verified by

Existing tests, static checks and its diff scope. The behaviour is pinned by the qa task stacked on it, with
mutation checks, as in ADR-028 §5.

## 12. Consequences

- A failing or misconfigured LLM feature can no longer fail an upload, drop the inventory refresh or stop the
  worker's other queues.
- An answer that names a sensor of the vocabulary that the site does not measure is stored `unknown`. Some
  correct answers on sites with opaque channel keys will also be stored `unknown`.
- The evidence pack changes shape (`rule_id`, `channel`, `span_minutes`, templated baseline strings), so the
  golden fixtures are regenerated and the evidence hash of every stored explanation differs from a rebuilt
  pack. A re-delivered message therefore re-runs once. No prompt change, `PROMPT_VERSION` stays.
- One new table (`llm_daily_usage`, migration 037) and three new settings: `LLM_PUBLISH_TIMEOUT_SECONDS`,
  `LLM_PENDING_MAX_AGE_SECONDS`, `LLM_PENDING_REAP_INTERVAL_SECONDS`; the meaning of
  `LLM_DAILY_CALLS_PER_TENANT` changes from rows to calls. The LLM runbook (`docs/runbooks/`, devops-lead) does
  not describe these yet. That is documentation outside this review's notes and outside the two owners of this
  brief; it needs a devops-lead task before `LLM_ENABLED=true` in production.
- New row errors the UI can meet: `daily_cap`, `stale_pending`. Both are `status=failed`, which the UI already
  renders.
