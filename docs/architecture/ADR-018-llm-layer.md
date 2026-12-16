# ADR-018: LLM layer (explain, map, talk; never detect)

**Status:** Proposed (2026-12-08), revised the same day with Eugene's answers to the §13 questions (§0.6). Product
decisions below are Eugene's; the technical decisions wait for his acceptance.
**Date:** 2026-12-08
**Amended by ADR-085 (2026-12-16, proposed):** §4.1 — the F1 pack gains the optional item `repeats` (repeat
facts of the episode), numbered last and left out of the hash that drives the F1 re-queue (ADR-085 §3.5).
**Deciders:** architect (for Eugene)
**Scope:** a new LLM gateway and explainer under `src/api/services/llm/`, persisted episodes for every path
(`src/api/services/anomaly_episode_writer.py`, `src/live/`), a new table `episode_explanations` (`src/db/`, `alembic/`),
a new queue `llm.explain` (`src/mq/`, `src/workers/`), and the anomaly UI (`web/features/anomalies/`).
**Related:** ADR-P01 decision 6 (product brief; it is not in this repository), ADR-014 (one scoring path, LSTM
score only, B9), ADR-016 (channel inventory `site_channels`, P1b), ADR-017 (pinned FastAPI/pydantic),
ADR-009 §0.3 and `CLAUDE.md` (API runs as a single replica).
**Tasks:** T1–T6, T8, T9, T10, T13 and F1-a–F1-d in `.agents/tasks.json` (§11). T11 (drift-watch rows get
`path='drift_watch'`, repair migration) is decided in ADR-019, T12 in ADR-020. T13 carries the review
follow-ups triaged in §14. T7 (OpenAI and Gemini providers) was removed by decision §0.6 (2). T14–T19 (follow-ups
of the PR #213 code review) are decided in ADR-024.

## 0. Product decisions (given, not reopened here)

1. **The LLM never detects.** Rules and the LSTM-VAE score detect (ADR-014). The LLM explains, maps and talks.
   Its output never sets or changes an alert, an episode, a severity, a fault label or a detector state.
2. Priority: **F1** root-cause explainer, **F2** sensor mapping assistant (needs ADR-016 P1), **F4** "ask your
   greenhouse" chat. **F3** alert triage and **F5** weekly report get one paragraph each (§9).
3. **One gateway, one provider.** Anthropic is the only provider (§0.6 (2)). The gateway interface stays
   provider-neutral, so another provider can be added later, but only through a new ADR.
4. **Only summaries leave the system** (§4). The LLM works only with the sensors the site has. If the evidence is
   not enough, it answers *unknown*. It never invents a cause or a sensor.
5. Eugene, 2026-12-08 (first round):
   - (1) Store **all** episodes, live and every upload detector, before F1. This is a separate small backend
     task. Mind the `src/live/scoring.py` area that ADR-016 P2b will change.
   - (2) Store explanations in a new table `episode_explanations`, keyed by episode id, not on `Incident`. The
     anomaly UI is responsive and minimal by default, with detail on demand (§8).
   - (3) Build F1 after ADR-016 P1b (`site_channels`) merges. The P1 estimate is about 1–2 weeks.
6. Eugene, 2026-12-08 (answers to the former §13 questions):
   - (1) **`src/mq/` is owned by backend-engineer** (`CLAUDE.md` ownership table updated). The F1 tasks are
     planned now (§11). F1-b, F1-c and F1-d need ADR-016 P1b merged first.
   - (2) **Anthropic is the only provider.** OpenAI and Gemini are not fallbacks. Why: §10.
   - (3) **F4 chat history** is stored per user, visible only while that user still has access to the
     greenhouse, hard-deleted after 90 days, and deletable by the user at any time. Reason: users can type
     private text (§9.3).
   - (4) **Suggested checks stay read-only in this ADR.** Approving actions is the product target, but it needs a
     separate ADR with its own constraints (§9.6).

## 1. Current state (`main`, read 2026-12-08)

- **No LLM call exists.** Nothing in `src/` imports an LLM SDK. `requirements.txt` lists none (`httpx>=0.25` at
  line 47 is the only HTTP client).
- **Two docstrings claim one does.** `src/live/enrichment.py:5` ("LLM reasoning + `Incident` persistence") and
  `src/live/scoring.py:529-530` ("Explain (`Incident`, LLM)"). The enrichment run calls
  `ComprehensiveInferencePipeline.run` (`enrichment.py:220-227`). That pipeline's text comes from the
  deterministic `RootCauseAnalyzer`. Task T1 fixes both docstrings.
- **The deterministic baseline.** `RootCauseAnalyzer.analyze` (`src/models/root_cause_analyzer.py:88`) maps
  `(pattern_type, sensors)` to a cause through `DIAGNOSIS_RULES` (`src/models/diagnosis_rules.py`). The pipeline
  calls it at `comprehensive_pipeline.py:1585` and writes `Incident.root_cause`, `root_cause_confidence` and
  `root_cause_details` (`src/db/models.py:252-258`). F1 keeps this baseline and shows it to the LLM as a
  rule-based hypothesis (§5.2). F1 does not replace it.
- **Rules-only episodes get no `Incident`.** `Incident` needs LSTM output: `anomaly_score`, `embedding` and
  `embedding_uncertainty` are `NOT NULL` (`src/db/models.py:239-247`). The explain run needs a model: the scorer
  passes `explain=reason is None` (`scoring.py:316-319`) and spawns enrichment only then (`scoring.py:558-566`).
  `_run_enrichment` returns when the resolver gives no detector (`enrichment.py:205-207`). So a site with no
  model, or with a missing channel, gets episodes and no explanation at all. This is why F1 keys on episodes,
  not on `Incident`.
- **Live episodes are not stored.** A live episode is in memory: `_in_episode`, `_episode_id = uuid4().hex`
  (`scoring.py:553-556`), closed after `RULE_EPISODE_QUIET_TICKS` quiet ticks (`scoring.py:572-577`). Only the
  `anomaly` hub event carries it (`scoring.py:594-610`, `seq=self._episode_id`).
- **Upload stores stuck-fault episodes only.** `persist_stuck_fault_episodes`
  (`src/api/services/anomaly_episode_writer.py:183-264`) is called at `cold_run_upload.py:340-346` and
  `upload_consumer.py:574-582`. `finalize_scores` already groups **every** detector's alerts into episodes
  (`upload_portions.py:718-725`, keyed by `(channel, detector)`, `src/models/episode_grouper.py:8-10`). They go
  into `response.episodes` and are then dropped. Drift watch also writes `anomaly_episodes`
  (`src/api/services/drift_watch_alerts.py:319-330`).
- **The table already exists and is general.** `anomaly_episodes` (migration 026, `AnomalyEpisodeRecord`,
  `src/db/models.py:684-830`) is detector-agnostic by design. Its upsert key is
  `(tenant_id, greenhouse_id, channel, detector, onset_ts)`.
- **The UI.** The anomalies page leads with episodes (`web/features/anomalies/AnomaliesView.tsx:205-246`). Each
  episode is a native `<details>` row (`EpisodeTable.tsx:200-245`) with `EpisodeSummary` as the `<summary>`
  (`EpisodeSummary.tsx:53-75`). The rows come from `GET /api/anomalies/episodes`
  (`src/api/routes/anomalies.py:119-196`). That endpoint groups flagged `sensor_readings` at query time, and it
  joins persisted stuck-fault rows by `(channel, onset_ts)` (`anomaly_episode_service.py:230-310`). The
  response is Redis-cached (`anomalies.py:120`).
- **Async attach point.** The worker binds queues in `build_bindings` (`src/workers/main.py:84-153`) with
  retry and DLQ per queue (`src/mq/topology.py:43-69`). Publishing uses `publish_json` (`src/mq/publisher.py:61`).
- **User identity lives in the BFF only.** Users are rows of `auth.users` in the web service's auth schema, and
  `auth.user_tenants` maps one email to exactly one tenant (`web/lib/auth/schema.sql:61-68`). The FastAPI app
  sees only a tenant (`X-Tenant-Id` from the BFF, `src/api/auth.py:1-24`). There is no per-greenhouse grant
  today. This matters for F4 retention (§9.3).

## 2. Decision summary

1. One **LLM gateway** in `src/api/services/llm/`: a thin adapter of our own over the official Anthropic SDK,
   behind a provider-neutral interface. LiteLLM is not used (§3). Anthropic is the only provider (§0.6 (2)).
2. Every request is built from a typed **evidence pack** of summaries. An **egress guard** checks the serialised
   payload before any provider call (§4).
3. Every answer is **validated against the evidence pack**. If any reference fails, the stored result is
   `unknown`, never a repaired guess (§5.3).
4. **All episodes are persisted** in `anomaly_episodes`, for upload (every rule detector) and for live, before
   F1 (§6).
5. Explanations go into **`episode_explanations`**, one current row per episode id (§7).
6. F1 runs **asynchronously** from a new queue `llm.explain`, consumed by the worker. A message is published
   only after the episode row is committed. No LLM call ever runs in the API process for F1 (§7.3).
7. The UI is **minimal by default**: one cause line per episode row. Detail opens on demand, as a full-screen
   sheet on mobile and a side panel on desktop (§8).
8. **Suggested checks are read-only.** Approvable actions need their own ADR (§9.6).

## 3. Gateway: LiteLLM or a thin adapter of our own

| Criterion | LiteLLM (SDK or proxy) | Thin adapter of our own (chosen) |
|---|---|---|
| Providers needed | 1 (Anthropic, §0.6 (2)) | 1 |
| Call shapes needed | One: a structured JSON answer from a system prompt and an evidence pack. F4 adds tool use | Same |
| Code we write | Less glue; retries and cost tracking are built in | One protocol, one provider class, retries |
| Dependency surface | Large and fast-moving. It pulls in many transitive packages. ADR-017 shows what an unpinned schema-relevant dependency costs us | One official SDK, pinned `==`, imported lazily |
| Provider features | Normalised to the OpenAI request format. Anthropic structured output (tool use / JSON schema) and prompt caching go through a translation layer | The provider class uses Anthropic's native structured output directly |
| Data policy | Must be ours either way. LiteLLM callbacks and logging integrations are extra egress paths to switch off and audit | The egress guard is the single choke point in front of the provider class |
| Failure analysis | Errors pass through a translation layer | Our code, our exceptions |
| Proxy mode | A separate service on Railway: more cost and another component to secure | None |

**Recommendation: the thin adapter.** We need one provider and one call shape. The data policy must sit at our
boundary in either case, and LiteLLM's main strengths (100+ providers, a proxy with budgets) solve problems we do
not have. Revisit this only if a later ADR adds providers or a central cross-service proxy.

### 3.1 Interface (backend-engineer, `src/api/services/llm/`)

```
class LlmProvider(Protocol):
    name: str                       # "anthropic" — the only registered provider (§0.6 (2))
    async def complete(self, req: LlmRequest) -> LlmResponse

LlmRequest:  task ("f1_explain" | "f2_map" | "f4_chat"), system: str, evidence: EvidencePack (typed, §4),
             output_schema: type[BaseModel], max_output_tokens: int, timeout_s: float, tools: list | None
LlmResponse: parsed: BaseModel | None, raw_text: str, provider, model, input_tokens, output_tokens,
             latency_ms, finish_reason
LlmGateway.complete(req) -> LlmResponse     # egress guard -> provider (with retries) -> schema parse
```

- **Provider-neutral, one provider.** The `LlmProvider` protocol, `LlmRequest` and `LlmResponse` carry nothing
  Anthropic-specific; the Anthropic SDK is used only inside `providers/anthropic.py`. The provider registry has
  exactly one entry. `LLM_PROVIDER` selects it, default `anthropic`, and any other value is a configuration error
  at gateway construction. There is no fallback chain. Adding a provider needs a new ADR (a new data processor,
  §4.3), then a provider class and a registry entry; the gateway, guard and validator do not change.
- **Retries.** On a timeout, a connection error, HTTP 429 or a 5xx, the gateway retries the same provider up to
  `LLM_MAX_RETRIES` times, then raises. It never retries on a schema or validation failure: asking again is not
  a fix for an ungrounded answer. `LlmSchemaError` carries the provider's raw text and the call metadata (model,
  tokens, latency), so the caller can store `unknown` with the raw output (§5.3) instead of propagating it into a
  worker retry (review F2, `docs/review/claude-project-thread-x2tyku.md`; task T10).
- **Same bytes on every attempt.** The evidence pack is serialised once and guarded once. Each retry sends the
  same bytes.
- **Structured output (amendment 2026-12-09, ADR-032).** The Anthropic provider offers one `answer` tool with
  `tool_choice` `auto` and tells the model in the system text to answer only through it; the default model
  rejects a forced tool choice with HTTP 400. A response without that tool call is an `LlmSchemaError`.
- **Configuration** is read from the environment in `src/api/services/llm/settings.py`. It does not go in
  `src/config.py`, which holds detector constants owned by ml-engineer. Variables: `LLM_ENABLED` (kill switch,
  default off), `LLM_PROVIDER` (default and only allowed value `anthropic`), `ANTHROPIC_API_KEY`,
  `LLM_ANTHROPIC_MODEL` (default `claude-sonnet-5-5`), `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`,
  `LLM_MAX_OUTPUT_TOKENS`, `LLM_MAX_SERIES_LEN` (default 8, §4.3), `LLM_DAILY_CALLS_PER_TENANT`,
  `LLM_EXPLAIN_MAX_PER_UPLOAD`, `LLM_LIVE_SETTLE_SECONDS` (default 300, §7.3) and `LLM_PSEUDONYM_KEY` (§4.3).
  The source of truth for names and defaults is `src/api/services/llm/settings.py` (review P4).
  - `LLM_TIMEOUT_SECONDS` and `LLM_MAX_OUTPUT_TOKENS` are not read by the gateway: the caller builds each
    `LlmRequest` (`timeout_s`, `max_output_tokens`) from them, so one request shape stays explicit per feature
    (F1-c; review F3). Trade-off: every new caller must remember it; the F1-c acceptance pins it for F1.
  - A negative `LLM_MAX_RETRIES` is a configuration error at gateway construction (T13; review F4).
- **Accounting.** Every call logs provider, model, tokens, latency and outcome, with the evidence hash only.
  Prompts and answers are never logged in plain text. The stored row (§7) is the audit record.
  Amendment 2026-12-08 (review F6, R8, U2; task T13): every outcome of `complete()` except `LlmDisabled` writes
  exactly one accounting line: a guard rejection (`EgressViolation:<rule>`, rule name only, since the detail can
  carry a key name), a provider-raised `LlmSchemaError` (with the model and tokens the exception carries), and an
  unexpected exception (its class name, re-raised unchanged, not retried). Before, these three skipped the line,
  so the spend view under-counted and guard rejections were invisible in the call log.

## 4. Data policy

### 4.1 What may leave the system (allowlist)

An `EvidencePack` is a pydantic model with typed fields only. A builder may fill these fields and nothing else:

| Field | Content |
|---|---|
| `episode` | Path (upload or live), detector ids, fault label, channels, onset and end, duration, ongoing flag, severity, peak score |
| `rule_hits` | Per detector: rule id, channel, count of hits, first and last offset in minutes from onset, the rule's own reasoning string (built from our templates) |
| `lstm` | Peak and mean score over the episode, threshold, or `null` with the skip reason (`no_model`, `missing_channels:...`) |
| `channel_windows` | Per channel the site has: `min`, `max`, `mean`, `slope_per_hour` and `count`, for a pre-episode baseline window and for the episode window |
| `site` | Crop and greenhouse type where configured. No names, no address |
| `inventory` | ADR-016 descriptors: `channel_key`, role, quantity, unit, location, status. Coverage: inactive detectors with their reason, and faults not watched |
| `setpoints` | Effective setpoints and bands for the window |
| `weather` | Aggregates of `exogenous_weather` channels, same statistics as `channel_windows` |
| `baseline_hypothesis` | `RootCauseAnalyzer` result when an `Incident` exists: cause code, confidence, evidence strings |

Each item gets a stable local reference (`ev1`, `ev2`, …). The model must cite these references (§5).

### 4.2 What never leaves

Raw rows or any per-sample series; customer, grower or user names; emails; real tenant or greenhouse ids;
API keys; file names; free-text operator notes (`Incident.notes`). F2 sends a vendor field name (it is part of the
inventory) only after the guard has passed it (§9.2).

The one free-text exception is F4: the question a user types is sent to the provider, because answering it is
the feature. It passes the same guard (an email in the text is rejected and the user is told why). This is why
F4 history has a short, user-controlled retention (§9.3).

### 4.3 Enforcement

- **Typed build.** The builder writes only into `EvidencePack`. No DB row or `dict` is forwarded as is.
- **Opaque ids.** The pack has no tenant or greenhouse id. When a reference is needed (F4 conversation), it is
  `HMAC-SHA256(LLM_PSEUDONYM_KEY, tenant_id|greenhouse_id)`, truncated. It is stable, cannot be reversed
  without the key, and is mapped back on our side only.
- **Egress guard** (`guard.py`, inside `LlmGateway.complete`, before any provider call). It rejects the payload
  and raises `EgressViolation` (no call is made) when the serialised text contains:
  - the real tenant id or greenhouse id of the request;
  - an email pattern;
  - a key outside the `EvidencePack` schema;
  - a numeric array longer than `LLM_MAX_SERIES_LEN` (default 8). This catches a raw series even inside an
    allowed field.

  **Amendment 2026-12-08 (review F1, S1, S2; task T10).** The first guard matched ids as raw substrings of the
  serialised text, and counted only flat, all-number lists. Decided:
  - Ids are matched against the *decoded* JSON keys and string values, case-insensitively (this also covers
    escaped forms, S2). An id of at least 4 characters that is not in the guard's generic-placeholder set
    (`{"default"}`) is a violation when it occurs with no letter or digit directly before or after it. A shorter id
    is a violation only when a whole key or string value equals it. A generic placeholder is never matched: it is
    the same on every tenant and identifies nobody.
    Trade-off: raw substring matching rejected every pack of a `greenhouse_id="default"` site that contains the
    word "default", and every `t1_air` channel for tenant `t1`. Since F1-c makes `EgressViolation` terminal, that
    would silently block a whole greenhouse. The cost of the new rule: a short id embedded in a longer token
    (`t1_air`) passes. A short or generic id carries no identity, so this risk is accepted.
  - The series rule counts, per list, the numeric-like leaves: numbers, strings that parse as a number, and the
    leaves of nested lists. A string value that decodes as a JSON array is checked the same way. Mixed lists count
    too. Numbers inside free text (`RuleHit.reasoning`, `BaselineHypothesis.evidence`) are not parsed: ISO
    timestamps would make that rule fire on every pack. Instead, the F1 evidence builder writes those strings from
    templates, short, and never from raw values.
  - The unknown-key check stays a global allowlist (S3): the typed `EvidencePack` with `extra='forbid'` is the
    control; the guard is defence in depth.

  **Amendment 2, 2026-12-08 (review R3–R7 of `docs/review/review-pass2.md`; tasks T13 and F1-b).**
  - **Ids are matched against string values only, not keys** (R7). Keys are already checked against the
    allowlist, so a key that equals an id is a field name: the key check could catch no leak, and a greenhouse
    called `site`, `crop` or `unit` would have had every pack rejected. This replaces "keys and string values" in
    the first amendment.
  - **Ids are not compared with JSON numbers** (R5). Tenant and greenhouse ids are strings (String columns,
    `str` parameters), and the pack has no id field; its numbers are measurements and counts. Comparing an
    all-digit id with `hit_count` or `count` would give false positives, and a number equal to an id without its
    label identifies nobody. No code change.
  - **String-encoded structures** (R3). A string value whose text after leading whitespace starts with `[` or `{`
    is decoded. A decoded list is counted by the series rule as before; for a decoded object, every list inside it
    is counted. Decoded content gets no allowlist check: it is a value, and its keys are not schema keys.
  - **Email on decoded strings** (R6). The email pattern is Unicode-aware and also runs on every decoded string
    value, so an address that `ensure_ascii` escapes (`a@bü.example` is `a@b\u00fc.example` in the serialised
    text) is caught. The check on the serialised text stays.
  - **Lists of objects are not counted** (R4). A series could still travel as N `ChannelWindow`, `Setpoint`,
    `RuleHit` or weather items with one number each. Counting object leaves would reject legitimate packs with
    many channel windows, so the guard does not. The control is the F1 builder: it caps each of `rule_hits`,
    `channel_windows`, `setpoints` and `weather` at `LLM_MAX_SERIES_LEN` items, with the episode's own channels
    first (F1-b). Trade-off: a site with more measured channels than the cap sends windows only for the episode's
    channels and the first others in inventory order; the inventory still lists every channel.
  - **No exception chain on guard errors** (U1). `too_deep` and `not_json` are raised after their `except`
    blocks, so their `__cause__` and `__context__` are empty, the same rule ADR-020 §2.1 set for the gateway. A
    chained `RecursionError` or `JSONDecodeError` holds parts of the rejected payload.
  **Amendment 3, 2026-12-09 (review-f1 S2, S3, S7, N1; ADR-031 §5, §6; tasks F1R-EV1, F1R-EV2).**
  - `RuleHit.hit_count`, `first_offset_min` and `last_offset_min` are nullable in the type; the builder never
    uses `model_construct`. `rule_id` is the detector id.
  - `BaselineHypothesis.evidence` is written from fixed templates over identifier tokens only. No text of
    `root_cause_details` is copied. This is what the first amendment required; the F1-b brief had allowed copying.
  - Window statistics cover at most 24 h before the onset and the first 24 h of the episode; `WindowStats`
    carries `span_minutes`.
- **Prompt injection.** Channel keys and vendor fields come from customer files, so they are untrusted text. They
  travel only as JSON data fields, never inside instructions. The output schema only allows references and
  enumerated codes, and the UI renders the answer as plain text (no HTML, no links).
- **One data processor.** Anthropic is the only processor that receives evidence packs. Use the account's
  no-training and zero-data-retention options where the account offers them, under one DPA. No other provider's
  SDK, key or model variable exists in the code or in any environment. A second processor needs a new ADR and
  Eugene's approval before any code.

## 5. Grounding: only what the site has, otherwise "unknown"

### 5.1 Output contract (F1)

```
F1Explanation:
  status: "explained" | "unknown"
  likely_cause: { code, label, confidence: "low" | "medium" | "high" } | null   # null iff unknown
  hypotheses: [ { code, label, confidence, supports: [evN], contradicts: [evN] } ]   # ranked, max 3
  missing_data: [ { what: role/quantity, why: str } ]     # sensors that would separate the hypotheses
  checks: [ { step: str, kind: "inspect" | "verify_sensor" | "compare" | "ask_grower" } ]  # read-only (§9.6): never approved, never executed
  unknown_reason: str | null
```

Confidence is categorical. A model's number is not calibrated, and the UI must not show a fake percentage.

### 5.2 Prompt rules (versioned, `prompt_version` stored per row)

- Use only the evidence items. Cite every claim with `evN`.
- Name a sensor only if it is in `inventory` with status `measured`. A sensor that is absent goes into
  `missing_data`, never into the cause.
- Choose `code` from the allowed vocabulary: the root-cause codes of `DIAGNOSIS_RULES`
  (`src/models/diagnosis_rules.py`), plus `sensor_fault`, `actuator_or_control`, `external_weather` and
  `other_unlisted`. `other_unlisted` requires a hypothesis label and evidence references.
- When no hypothesis has at least one supporting item and no contradicting item that is stronger, answer
  `status: unknown`.
- Show `baseline_hypothesis` as one hypothesis among others, labelled rule-based. Do not copy it as the answer.

### 5.3 Validation (deterministic, ours, after every response)

The result is stored as `unknown` (with `unknown_reason="ungrounded_output:<rule>"`) when any of these holds:

- schema parse failure;
- a reference that is not in the pack;
- a channel or quantity named in a hypothesis or check that is not `measured` in the inventory;
- a `code` outside the vocabulary;
- `explained` with an empty `supports` on the likely cause.

The raw answer is kept in the row for review. A validator failure is never retried (§3.1).

*Amendment 2026-12-09 (review-f1 B2; ADR-031 §2; task F1R-B2):* the third rule also covers a sensor that is
absent from the inventory. The validator holds a closed vocabulary of quantities and their terms; a hypothesis or
check that names a term of a quantity the site does not measure is `ungrounded_output:unmeasured_channel`.

## 6. Store all episodes (Eugene decision 1)

- **Schema.** One migration on `anomaly_episodes`, with additive, nullable or defaulted columns:
  - `path` (`upload` | `live` | `drift_watch`, NOT NULL, server default `upload`);
  - `channels` (JSON, every affected channel);
  - `detectors` (JSON, every rule that voted);
  - `peak_score` (Float, nullable).

  The `channel` and `detector` columns keep the primary (precedence-winning) values, so the upsert key and every
  existing reader are unchanged. Drift-watch rows are back-filled with `path='drift_watch'` in the same
  migration.
- **Upload (T2).** A new writer function stores every rule-detector episode of `response.episodes`
  (`upload_portions.py:723-725`), skipping `stuck_fault` (the existing writer keeps it) and `lstm` (score only
  since ADR-014 B9). `fault_type` comes from `_fault_type_from_detector`
  (`src/api/services/fault_classification.py:189-209`), or `unknown`. It is called next to
  `persist_stuck_fault_episodes` at both call sites, with the same `persist_db` / `persist_data` gating.
  Eugene, 2026-12-08: this changes what `tests/api/test_anomaly_episode_persistence.py` sees for
  `native_dec_stuck_fault.csv` (more rows than the 4 stuck-fault ones). T2 updates that file: the stuck-fault
  assertions stay and run on the rows filtered to `path='upload'` and `detector`/`fault_type` `stuck_fault`.
- **Upload amendment 2026-12-08 (review N3, N6; task T13).**
  - *One excursion, one row.* `_merge_by_timestamp` (`cold_run_upload.py:438-452`) relabels a statistical hit
    as `lstm+statistical` when the LSTM flags the same tick, and the grouper keys episodes by
    `(channel, detector)`, so one rolling-z excursion could be stored as two overlapping rows and later get two
    F1 explanations. The writer now stores `lstm+statistical` as `statistical` and merges episodes of one
    `(channel, detector)` whose spans overlap or touch. The LSTM's part stays visible in `peak_score`.
    Rejected: normalising only the label (two rows with one detector and two onsets would remain), and fixing
    the grouper (ml-engineer's area, and ADR-016 P2b may change the labels anyway). Rows already stored as
    `lstm+statistical` are left in place: nothing reads them before F1, and a data migration for a label no
    reader uses is not worth its risk.
  - *A re-upload never rewrites `fault_type` or `path`.* The upload writer's update columns now follow the
    stuck writer's rule: `fault_type` is fixed for a detector, and `path` is set on insert, so an upload that
    hits the conflict key of another pipeline's row (a live row with the same channel, detector and onset)
    does not relabel it. This held for the label only: the other update columns (`end_ts`, `detected_ts`,
    `duration_seconds`, `severity`, `peak_score`, `is_ongoing`, `source`, `channels`, `detectors`) still
    overwrote the live row (review N3 of `docs/review/claude-project-thread-x2tyku.md`). The writer-ownership
    amendment below closes this.
- **Writer-ownership amendment 2026-12-08 (review N2, N3; ADR-024 §2; tasks T15, T16).** A writer updates only
  rows of its own `path`. When a row with another path holds the conflict key, the row stays unchanged. The live
  upsert uses `ON CONFLICT ... DO UPDATE ... WHERE path = 'live'` and no longer updates `fault_type`. It reports
  whether a row was written, and logs once per seq when none was. F1-c enqueues a live seq only when its row was
  written. Both upload writers update through `CASE WHEN path = 'upload'`. Trade-off: when two pipelines produce
  the same key, only the first writer's view is stored. Before, the second writer silently relabelled the row
  (live) or re-spanned it (upload), and the live `seq` was orphaned.
  *Enqueue follows ownership (2026-12-08, review pass 2 R2-C3; ADR-024 §8.1; F1-c).* Only the writer whose
  `path` the row has enqueues its explanation. The upload path enqueues only ids of rows whose `path` is
  `'upload'` after its write; a live row that holds the key gets its explanation from the live sink.
- **Live (T3).** A new `LiveEpisodeSink` in `src/live/episode_store.py` is a DI seam like `EnrichmentRunner`.
  `LiveScorer` calls it at three points of `_handle_rule_episode`: open (`scoring.py:553-557`), debounced re-emit
  (`:567-569`) and close (`:574-576`), plus on `close()`. The sink queues the change and returns at once. One
  background task per sink upserts the row with its own session, then logs and swallows errors, so a tick never
  waits for the DB. The row `id` is the live `seq` (`uuid4().hex`, 32 characters), so the hub event, the episode
  row and the explanation share one id. Severity is `unclassified`, the vocabulary
  `AnomalyEpisodeSummary.severity` already uses for "no detector severity" (`src/api/schemas/anomaly_episodes.py:51-59`).
  The live path has no severity and none is invented.
- **Live span amendment 2026-12-08 (review N4; ADR-024 §3; task T17).** As T3 built it, `end_ts` was the tick
  that closed the episode, which comes `RULE_EPISODE_QUIET_TICKS` clean ticks after the last anomalous tick (or
  the wall clock on `LiveScorer.close()`). `peak_score`, `channels` and `detectors` were sampled only at the
  debounced re-emits. Decided: `end_ts` is the last anomalous tick, and a new sink method `observed()` absorbs
  every anomalous tick between re-emits in memory. The write points stay open, re-emit and close. This matters
  for F1, whose evidence pack carries duration and peak (§4.1), so F1-b depends on T17. Until T17 merges, a
  stored live row overstates `duration_seconds` by the quiet tail and can understate `peak_score`.
- **Keep the `scoring.py` diff small.** ADR-016 P2b rewrites the measured-channels path in `src/live/scoring.py`.
  T3 adds only the sink parameter and the call lines there; all logic lives in `episode_store.py`. If P2b is in
  flight, the later of the two rebases.
- **Single replica.** Live rows are keyed on the tick timestamp. N replicas would write N episodes. This is the
  same constraint as `CLAUDE.md` "Deployment constraint" and changes nothing there.
- **Known gaps.**
  - Live: a process that dies mid-episode leaves `is_ongoing=True`. T3 closes open episodes on
    `LiveScorer.close()`. A boot-time sweep is deferred to BACKLOG-7 (replicas and resume).
  - Upload (review N4): an excursion that crosses the boundary between two uploaded files gives two rows with
    different `onset_ts`. The stuck-fault writer carries a fault across files through `StuckCarry`; the rule
    writer has no carry. Accepted for v1: the idempotency promise is "the same file twice", and each row is a
    correct description of what that file shows.
- **Migration numbers.** ADR-016 names migration 033 for `site_channels`. The numbers are taken when a PR
  merges: each migration task uses the next free revision on `origin/main`, and `alembic heads` must show a
  single head.

## 7. `episode_explanations` and the async pipeline (Eugene decision 2)

### 7.1 Table (T4)

| Column | Type | Note |
|---|---|---|
| `episode_id` | String(36), PK, FK `anomaly_episodes.id` ON DELETE CASCADE | One current explanation per episode |
| `tenant_id`, `greenhouse_id` | String(255), NOT NULL | Every query filters `tenant_id` |
| `status` | String(16), NOT NULL, CHECK in (`pending`, `explained`, `unknown`, `failed`) | |
| `likely_cause_code`, `likely_cause_label` | String, nullable | Set only when `explained` |
| `confidence` | String(8), nullable, CHECK in (`low`, `medium`, `high`) | |
| `result` | JSON, nullable | Validated `F1Explanation` |
| `raw_output` | Text, nullable | Kept for review when validation failed |
| `evidence` | JSON, nullable | The exact pack sent (summaries only) |
| `evidence_hash` | String(64), nullable | Skips a duplicate run. Stores `evidence_hash()` as is (16 hex characters today, `types.py:191-192`); the column leaves room for a full digest without a migration (review P5) |
| `unknown_reason`, `error` | String, nullable | |
| `provider`, `model`, `prompt_version` | String, nullable | |
| `input_tokens`, `output_tokens`, `latency_ms` | Integer, nullable | |
| `created_at`, `updated_at` | DateTime(tz) | |

Index `(tenant_id, greenhouse_id, updated_at)`. Explanation history is not kept in v1. A re-run overwrites the
row, and the evidence hash shows whether its input changed.

### 7.2 Read API (T4)

- `GET /api/anomalies/episodes/{episode_id}/explanation?tenant_id=…` returns the full row without `raw_output`
  (404 when there is none). It is not cached, so a pending explanation becomes visible as soon as it lands.
- `AnomalyEpisodeSummary` gains `record_id` (the persisted `anomaly_episodes.id`, or `null`),
  `explanation_status`, `likely_cause_label` and `explanation_confidence`. The list joins persisted rows to
  query-time episodes like this: same tenant and greenhouse, the record's `channel` equals the episode channel
  or is listed in its `channels`, and the spans overlap; the earliest `onset_ts` wins. This generalises the
  stuck-fault join (`anomaly_episode_service.py:230-310`). *Amendment 2026-12-08 (review N1; ADR-024 §1; task
  T14, which T8 depends on):* for a reading episode, `drift_watch` rows and synthetic-source rows are not
  eligible, and a row whose detector matches the episode is preferred over an earlier row of another detector.
  The list stays Redis-cached, so it can show
  `pending` for up to the cache TTL. The detail endpoint is the fresh source.
- The schema change needs `web/openapi.json` regenerated in the same PR (`openapi-drift.yml`). T5
  (frontend-engineer) does it on top of the T4 branch (`base_ref`), and the pair merges as one PR.

### 7.3 Flow (F1, after ADR-016 P1b, §11)

1. The episode writer commits the row: upload at the end of finalize, live in the sink's background task.
2. If `LLM_ENABLED` is set and the caps allow it, the writer inserts an `episode_explanations` row with
   `status=pending` and publishes `LlmExplainMessage{episode_id, tenant_id, greenhouse_id, reason}` to
   `llm.explain`.
   - Upload: at most `LLM_EXPLAIN_MAX_PER_UPLOAD` episodes, the most severe first. The rest get no row, and the UI
     shows nothing for them.
   - Live: one message at episode open. The worker waits until the episode is at least
     `LLM_LIVE_SETTLE_SECONDS` old (default 300) by re-publishing to the retry queue, so the evidence covers
     more than one tick. A settle re-publish keeps the message's attempt count: waiting is not a failure.
3. The worker consumer builds the evidence pack from the DB, calls the gateway, validates the answer and
   upserts the row (`explained`, `unknown` or `failed`). It is idempotent on `(episode_id, evidence_hash)`.
4. A failure after the retries ends in the DLQ, and the terminal hook sets `status=failed` with the error.
5. Nothing in this flow runs inside the API request path or the live tick loop. The live sink publishes from
   its own background task after its commit.

*Amendment 2026-12-09 (review-f1; ADR-031):*
- Step 2, settle: the settle re-publish carries attempt 0, not the message's attempt count. The handler does not
  receive the attempt, and the settle check runs before any provider call (ADR-031 §10, N4).
- Step 2, caps: `LLM_DAILY_CALLS_PER_TENANT` counts provider calls in `llm_daily_usage`, reserved atomically by
  the consumer; the enqueue only filters (ADR-031 §4). A row refused by the cap ends `failed`/`daily_cap`.
- Step 2, isolation: the enqueue works in a savepoint and never rolls back its caller's session; the upload call
  sites commit before it (ADR-031 §1). Publishing has one time budget per call (ADR-031 §3).
- Step 5: the live sink runs the enqueue in a task of its own, not inside its writer loop (ADR-031 §8).
- A `pending` row older than `LLM_PENDING_MAX_AGE_SECONDS` is set to `failed`/`stale_pending` by a task of the
  API lifespan; a late message still explains it (ADR-031 §9).

## 8. UI (Eugene decision 2)

Review of today's page: an episode row already carries span, duration, samples, score chip and zoom
(`EpisodeSummary.tsx:53-75`). Expanding it shows samples and the drift card (`EpisodeTable.tsx:217-244`). On a
phone this row already wraps to two lines. Adding the explanation inline would push the samples far down.

- **Row (default).** One extra line in `EpisodeSummary`, with one of four states:
  - `explained`: the likely cause label and a confidence chip (low, medium, high);
  - `unknown` or `failed`: "Cause unknown";
  - `pending`: "Explanation pending";
  - no row: nothing.

  Tapping the line opens the detail. It does not toggle the `<details>`.
- **Detail (on demand).** It loads from the detail endpoint and has four sections:
  - Hypotheses: ranked, each with its confidence chip and the evidence it cites, in plain words.
  - Evidence: the cited items.
  - Missing data: "A vent position sensor would tell these apart".
  - Suggested checks: shown under the heading **"Suggested checks — not approved"**. No button acts on them (§9.6).

  For `unknown`, the detail gives the reason and the missing data. Footer: provider/model and "AI-generated from
  summaries of your data".
- **Responsive.** Below the `md` breakpoint the detail is a full-screen sheet. From `md` up it is a side panel
  and the list stays visible. Focus is trapped while it is open, Esc closes it, and it has a close button. The
  open episode id is in the URL (nuqs), so a reload reopens it (`web/AGENTS.md` "URL is the state").
- **Rules from `web/AGENTS.md`.** Loading, error and empty states. Zod at the BFF boundary. One component per
  file, at most 300 lines. Any new colour token goes into `globals.css` in the same task (lesson 22).

## 9. Features

### 9.1 F1 root-cause explainer

§4–§8. Input: one persisted episode. Output: `F1Explanation`. It works without a model and without `Incident`:
`lstm` is `null` with its skip reason, and `baseline_hypothesis` is absent.

### 9.2 F2 sensor mapping assistant (after ADR-016 P1a/P1b/P3)

Input: channels with status `unclassified`. For each one: vendor field, unit hint, the §2.2 metrics of
`site_channels.metrics` (coverage, resolution, noise floor, and daily-cycle correlation with light and outdoor
temperature as aggregates), and the vendor map entries for similar fields. Output: a proposed `role`,
`quantity`, `unit` and `location`, with confidence, evidence references and "cannot tell" as a legal answer.
The proposal is **never applied automatically**. The operator confirms it through the ADR-016 P3 write endpoint,
which records `declared_by='operator'`. Runs on demand (a button in the coverage panel) through a worker queue.
It does not use F1's queue. Tasks are planned when P1b and P3 have merged.

### 9.3 F4 "ask your greenhouse" chat (after F1)

The model gets tools, not data. Each tool returns an `EvidencePack`-style summary for one scope:
`list_episodes(window)`, `get_explanation(episode)`, `channel_summary(channel, window)`, `coverage()`,
`setpoints()` and `weather_summary(window)`. No SQL, no raw rows. Each tool result passes the egress guard. Answers
must cite tool results. "I don't know from the data this greenhouse has" is the required answer when the tools
return nothing relevant. Transport: an API endpoint that streams over SSE through the BFF. The LLM call is
async I/O in the API process. It is the only feature allowed there, because it is interactive and has a
per-tenant rate limit and a timeout. Tasks are planned after F1 ships.

**Conversation history (Eugene, 2026-12-08).** Users can type private text into the chat, so history is kept
short and under the user's control:

- **Per user.** A conversation belongs to the user who wrote it, keyed by `(tenant_id, greenhouse_id,
  user_ref)`. Other users of the same tenant never see it. `user_ref` is an opaque id the BFF derives from the
  session user (`auth.users.id`); the API stores no email or name.
- **Visible only while the user has access.** Every read checks that the requesting user still has access to the
  greenhouse. Today access is tenant-level: the session's tenant (`auth.user_tenants`, one tenant per email,
  `web/lib/auth/schema.sql:61-68`) must own the greenhouse. A user removed from `user_tenants`, or a greenhouse
  that leaves the tenant, makes the history invisible at once; it is not shown again if access returns after
  the 90-day limit. If per-greenhouse grants are added later, the same check uses them.
- **Hard delete after 90 days.** A daily worker job deletes messages older than 90 days (by message time), and
  conversations left with no messages. Rows are deleted, not flagged. Backups expire on their own schedule; the
  F4 runbook must state that schedule.
- **User delete at any time.** The user can delete one conversation or all of their conversations for a
  greenhouse. This is a hard delete, effective immediately, behind the UI's two-step confirm.
- **Not used for anything else.** Chat text is not used for training, evaluation sets or analytics, and it is
  never logged in plain text (same rule as §3.1 accounting). Messages sent to the provider follow §4.2.

### 9.4 F3 alert triage (one paragraph)

An optional ordering aid over open episodes. The LLM groups related episodes (one heater fault giving T and RH
episodes) and drafts an "attend first" order with reasons, from the same summaries. It never suppresses,
silences or downgrades an alert. The alert budget and severity stay rule-owned (ADR-014 §8, ADR-016 §4.4). This
is the feature closest to "detecting", so it ships last, if at all, and shows its output as a suggestion next to
the unchanged list.

### 9.5 F5 weekly report (one paragraph)

A scheduled worker job per greenhouse writes a short grower-facing summary of the week: episode counts by cause,
open items, coverage changes (sensors added or suspect, ADR-016 §2.4) and setpoint excursions. The input is
aggregate tables only, with the same guard and validator. The text cites counts we computed; the model never
computes numbers. Delivery (email or in-app) is a product decision for later.

### 9.6 Suggested checks stay read-only; approvable actions need their own ADR (Eugene, 2026-12-08)

In this ADR, `checks` (§5.1) are text only. Nothing approves, schedules or executes them, and the UI shows them
under "Suggested checks — not approved" with no control (§8, T8).

Approving actions is the product target. It is **out of scope here** and needs a separate ADR (the next free
ADR number when it is written). That ADR must start from these constraints:

- **A fixed action catalogue defined by rules.** Each action has an id, preconditions over the evidence and the
  inventory, and parameters with bounds, all defined in code by us. The LLM may only pick an action id from the
  catalogue entries whose preconditions hold, and fill parameters inside the bounds; it never writes a new
  action. A pick outside the catalogue is a validation failure (as in §5.3).
- **An audit record** for every proposal and decision: who approved or rejected it, when, the episode and
  evidence hash it came from, and the catalogue version.
- **First as an operator task record, not a write to the climate computer.** An approved action creates a task
  for a person to carry out. No vendor write path exists in the code today: `src/vendors/` and
  `src/live/sources/` only read (their one HTTP POST is the Priva OAuth token request,
  `src/live/sources/priva.py:140`), and creating one is a separate decision with its own safety review.

## 10. Alternatives considered

| Option | Why not |
|---|---|
| Explanation fields on `Incident` | Rules-only episodes have no `Incident` (`models.py:239-247`). Eugene chose a separate table |
| LLM call inside `EnrichmentRunner` (API process) | Puts provider latency and failures in the live process. Decision 6 says async |
| Replace `RootCauseAnalyzer` with the LLM | Loses a deterministic, testable baseline, and the LLM would become the only cause source |
| Send raw windows "for accuracy" | Breaks the data policy. Aggregates plus slope are enough for the causes in the vocabulary |
| LiteLLM | §3 |
| Free-text answers | Cannot be validated against the evidence. "Unknown" would not be enforceable |
| **Multi-provider fallback (OpenAI and Gemini behind Anthropic)** — the first draft of this ADR | Dropped by Eugene, 2026-12-08. Each provider is another **data processor** that receives customer evidence; with Anthropic only there is **one DPA** to sign and maintain. The **egress review is simpler**: one SDK, one endpoint, one retention setting to audit, and no second set of keys. The gain was availability for F1, which is asynchronous: an outage delays explanations (retries, then DLQ and `failed`) and breaks no detection. A fallback model also answers differently for the same pack, which makes stored explanations harder to compare. The provider-neutral interface (§3.1) keeps the door open through a new ADR |
| Approvable checks in this ADR | Eugene, 2026-12-08: the product target, but it needs a rule-defined action catalogue, an audit record and an operator task record first (§9.6). Out of scope for an explain-only layer |
| F4 history per greenhouse, or kept without a limit | Users type private text. Per-greenhouse history would show one user's text to colleagues; unlimited retention keeps private text longer than the feature needs (§9.3) |

## 11. Plan

**Tasks in `.agents/tasks.json`:**

| Task | Owner | Depends on | What |
|---|---|---|---|
| T1 | backend-engineer | — | Fix the LLM docstrings (`enrichment.py:5`, `scoring.py:529-530`) |
| T2 | backend-engineer | — | `anomaly_episodes` columns + upload writer for every rule detector (§6) |
| T3 | backend-engineer | T2 | Live episode persistence through `LiveEpisodeSink` (§6) |
| T4 | backend-engineer | T2 | `episode_explanations` table, detail endpoint, summary fields (§7.1–7.2) |
| T5 | frontend-engineer | (T4, through `base_ref`) | Regenerate `web/openapi.json` and `api-types.gen.ts` on the T4 branch |
| T6 | backend-engineer | — | Gateway core, Anthropic provider, egress guard, settings (§3–§4) |
| T8 | frontend-engineer | T4, T5 | Explanation row and detail sheet/panel (§8) |
| T9 | devops-lead | T6, T13 | Runbook `docs/runbooks/llm-gateway.md` (every guard rule name, incl. `too_deep`) |
| T10 | backend-engineer | T6 | Guard id matching and nested/string series (§4.3 amendment), raw text on `LlmSchemaError` (§3.1) |
| T11 | backend-engineer | T2 | Drift-watch rows get `path='drift_watch'`, repair migration 034 (ADR-019) |
| T12 | backend-engineer | T10 | No answer text in exception chains; guard `too_deep` (ADR-020) |
| T13 | backend-engineer | T2, T11, T12 | Review follow-ups on merged code (§14): accounting line per outcome, guard amendment 2, upload writer merge and update columns, type hints |
| F1-a | backend-engineer | — | `llm.explain` queue constant and `LlmExplainMessage` (`src/mq/`) |
| F1-b | backend-engineer | T2, T6, T10, T11 + **ADR-016 P1b merged** | Evidence builder (§4.1, item caps of §4.3 amendment 2), F1 prompt, output schema and validator (§5) |
| F1-c | backend-engineer | F1-a, F1-b, T3, T4, T10, T12, T13 + **ADR-016 P1b merged** | Consumer and binding, `pending` rows and publishing from the upload writers and the live sink (§7.3); an `LlmSchemaError` is stored `unknown` with the raw output, not retried |
| F1-d | qa-engineer | F1-c + **ADR-016 P1b merged** | End-to-end egress tests, "unknown" on thin evidence, golden evidence-pack fixtures |

T7 (OpenAI and Gemini providers) was removed (§0.6 (2)); the other ids keep their numbers.

T14–T19 carry the follow-ups of the PR #213 code review. Their plan and the dependency changes are in ADR-024
§6: T8 depends on T14, F1-b on T17, and F1-c on T15, T16 and T17. T20 (runbook wording) and the T19 additions
come from the pass-2 review of PR #214 (ADR-024 §8).

**The ADR-016 P1b prerequisite.** P1b (`site_channels`, `site_channel_events`, inventory service and read API,
ADR-016 §2.3 and §8) is not a task in this file, so `depends_on` cannot name it (`tasktool.py` rejects unknown
ids). F1-b, F1-c and F1-d carry it as an `external_prerequisites` field, and each task's spec and first
acceptance check stop the worker when `site_channels` is not on `origin/main`. The orchestrator must not
dispatch these three tasks before P1b has merged. When P1b becomes a task in this file, the architect replaces
the field with a `depends_on` entry.
*Amendment 2026-12-09 (ADR-026):* P1b is now tasks P1b-a..P1b-i. The `external_prerequisites` fields are gone:
F1-b depends on P1b-d (the inventory service; it reads through `list_site_channels`), F1-c on P1b-e (upload and
live connect fill the inventory), and F1-d reaches P1b through F1-c. The ADR-025 V8 pointer for F1-c's settle
check is still open and was not applied in this re-plan.

**Split of F1.** The first draft put the prompt, schema and validator into F1-c. They now sit in F1-b next to the
evidence builder, because both are pure functions of the evidence pack and are tested together. F1-c is only the
wiring (queue consumer, pending rows, publishing), so each task fits one worktree.

**Coverage in the pack.** The `inventory.coverage` part of §4.1 (inactive detectors and faults not watched)
comes from the ADR-016 detector capability contract (P2), not from P1b. Until P2 lands, F1-b sends an empty
coverage list; the validator does not depend on it.

## 12. Consequences

- Every episode has a durable id on both paths. Explanations, feedback and F4 can refer to it.
- `anomaly_episodes` grows with every upload and live episode. The upload year at tenant_1 produces tens of
  rule episodes (ADR-016 A.3), and live adds a few per clean week (ADR-016 A.4). Indexes from migration 026
  cover the reads.
- One new runtime dependency (the Anthropic SDK) and one secret on the worker service. The API service needs no
  key until F4.
- Cost is bounded by `LLM_ENABLED`, the per-upload cap and the per-tenant daily cap.
- An Anthropic outage delays F1 explanations (`failed` after retries) and never affects detection.
- F4 adds a retention job and a user-delete endpoint before it ships (§9.3).

## 13. Open questions (for Eugene)

The four questions of the first draft are answered (§0.6) and closed. New:

1. **ADR number collision.** `docs/architecture/` holds two ADR-018 files: this one and
   `ADR-018-no-pending-enrichment-task-after-a-test.md`. References to "ADR-018" in tasks mean this file. Should
   one be renumbered? The action-approval ADR (§9.6) will take the next free number either way.
2. **F4 "access to that greenhouse".** §9.3 reads this as tenant-level access, because that is the only grant
   that exists today. Confirm, or say if per-greenhouse grants should come before F4.
3. **Status of this ADR** (review P2). It is still *Proposed*, while T2, T6, T10, T11 and T12, which implement
   its technical decisions, are merged. Should it be marked *Accepted*?

## 14. Review notes triage (2026-12-08, Eugene approved)

Sources: `docs/review/review-pass1.md` (F, S, N, P), `review-pass2.md` (R), `review-pass3.md` (U). Each open
non-blocking note goes to one open task, to this ADR's wording, or is dropped with a reason. Done tasks are not
changed. Blocking notes (F1, F2, S1, S2, N1, R1, R2) are closed by T10, T11 and T12; S3 was accepted in §4.3.

| Note | What | Goes to |
|---|---|---|
| F3 | `LLM_TIMEOUT_SECONDS` / `LLM_MAX_OUTPUT_TOKENS` read but unused | F1-c (caller builds `LlmRequest` from them, test); T9 says so; §3.1 |
| F4 | `LLM_MAX_RETRIES=-1` reaches `AssertionError` | T13 (config error at construction) |
| F5 | F1-c handler timeout leaves out the backoff | F1-c (timeout rule includes backoff and margin, test) |
| F6 | Non-`LlmError` exceptions skip the accounting line | T13; §3.1 accounting amendment |
| S4 | Provider trusts `payload_json` as guarded | F1-c (reach the provider only through `LlmGateway.complete`) |
| N2 | Positive control `{path} == {"upload"}` cannot catch N1 | **Dropped**: since T11 a drift row carries `drift_watch`, so this assertion now fails on one instead of passing on a wrong label, and T11's writer tests pin the drift side |
| N3 | One statistical excursion becomes two rows | T13 (store `statistical`, merge overlapping); §6 upload amendment |
| N4 | Excursion across an upload boundary gives two rows | §6 known gaps (accepted for v1, no task) |
| N5 | Timestamp parse error fails the whole upload | T13 (docstring sentence, no silent `except`) |
| N6 | Upload update columns include `fault_type` and `path` | T13 (both removed); §6 upload amendment |
| N7 | One synthetic-source query per episode | **Dropped**: bounded, indexed query; no finalize latency problem is measured. Revisit with a measurement (tech-lead) |
| P1 | `attempts` history lost on T2/T6 | **Dropped from this plan**: orchestration tooling (`scripts/agents/`, devops-lead), not an architect task; for the orchestrator. The third pass found T10–T12 counters consistent |
| P2 | ADR-018 still *Proposed* | §13 question 3 (Eugene) |
| P3 | Two `ADR-018-*` files | §13 question 1 (Eugene), already open |
| P4 | §3.1 omits `LLM_MAX_SERIES_LEN`, `LLM_LIVE_SETTLE_SECONDS` | §3.1 (fixed here) |
| P5 | `evidence_hash` String(64) vs 16 characters | T4 (String(64), value stored as is, check); §7.1 |
| P6 | `path` doc omits `'live'` | T13 (`src/db/models.py` doc; T13 already edits those lines, so T3 does not) |
| P7 | Migration 033 docstring cites 031, not 026 | **Dropped**: both conventions run on SQLite and PostgreSQL; editing a merged migration's docstring changes nothing; renumbering is covered in §6 |
| R3 | String-encoded arrays only when the first character is `[` | T13; §4.3 amendment 2 |
| R4 | Lists of objects not counted | F1-b (item caps, test); §4.3 amendment 2 |
| R5 | Ids never compared with JSON numbers | §4.3 amendment 2 (ids are never numeric; no code change) |
| R6 | Email rule runs on escaped text | T13 (Unicode-aware, on decoded strings); §4.3 amendment 2 |
| R7 | Id equal to a field name rejects every pack | T13 (no id check on keys); §4.3 amendment 2 |
| R8 | Provider-raised schema error logs no tokens | T13; §3.1 accounting amendment |
| R1 caller caveat (pass 3) | Do not re-chain `LlmSchemaError` in the caller | F1-c |
| U1 | `too_deep` raised `from None` keeps a context | T13 (and `not_json`, same class); §4.3 amendment 2; ADR-020 §2.2 |
| U2 | ADR-020 §1.2 implies guard errors reach the accounting log | ADR-020 §1.2 (fixed here); code via F6 in T13 |
| U3 | `schema_failed` flag, possibly unbound `parsed` | T13 |
| U4 | `too_deep` not documented outside ADR-020 | T9 (every guard rule name, check) |
| Type hints: `models.py:871,875` bare `list` | | T13 |
| Type hints: `test_upload_episode_persistence.py:26,46,50` | | T13 |
| Type hints: unused `high_anomalies` parameter | | F1-c (dropped when the return type changes) |
| Type hints: `anthropic.py:20`, `settings.py:14,19,40`, `types.py:167`, `tenant_id: Any`, `guard.py:52,69` | | T13 |
| Type hints: `test_guard.py` `_chk` / `_rule` | | T13 |
| Type hints: `_seed_at_033` in `test_anomaly_episodes_path_repair_migration.py` | | **Dropped**: test-only annotation in a file no open task touches; not worth a dispatch |
| Tests: no pin of `fault_type`, `source`, `detected_ts` on new upload rows; no re-upload that rewrites a row | | T13 |
| Tests: private helpers imported across test modules | | **Dropped**: import-only coupling; moving them churns the pinned stuck-fault test file. Do it when a qa task restructures these files |
| Tests: engine not disposed in `try/finally` (`test_anomaly_episodes_path_migration.py`) | | T4 (its new migration test uses `try/finally`); the existing file is left: it leaks only after an assertion has already failed |
| Tests: setup inside `pytest.raises` (`test_gateway.py:117-119`); `__all__` in `conftest.py:76` | | T13 |
| Tests: subprocess import test inherits the CI environment | | **Dropped**: that is the environment the app is imported under in CI; no case found where it hides an SDK import |
| Tests: `test_missing_tool_block_schema_error_keeps_text` lacks `provider` / `latency_ms`, no empty-text case | | T13 |
| Tests: `test_repair_is_idempotent` claims more than it shows | | **Dropped**: the reviewer accepts it; it proves a re-run does not raise, and idempotency comes from the `WHERE` clause (ADR-019 §2). Renaming a merged test is churn |
| Tests: no guard test for leading whitespace or `"Default"` case | | T13 |
| Tests: `too_deep` not reached through `_walk` recursion | | **Dropped**: the reviewer accepts it; the C decoder hits the limit first, and the shared `except` covers both |

Notes for the orchestrator: T13 and T4 both edit `src/db/models.py` (different classes); whichever merges second
rebases. F1-c and T9 now depend on T13.
