# Runbook — LLM gateway

Operations for the LLM layer (ADR-018 §3.1, §4.3, §12). The code is in
`src/api/services/llm/`. Names and defaults below come from
`src/api/services/llm/settings.py`, which is the source of truth; if this file
and that one disagree, the code wins — fix this file.

The LLM layer explains, maps and answers. It never detects: detection runs
without it.

## 1. Provider and data processor

- **Anthropic is the only provider and the only data processor** that receives
  customer evidence.
- There is **no fallback**. If Anthropic is down, calls fail (see §7); nothing
  switches to another model.
- `LLM_PROVIDER` accepts only `anthropic`. Any other value makes the gateway
  raise `LlmConfigError` at construction.
- Adding a provider needs a **new ADR** first (a new data processor, ADR-018
  §0.6 (2) and §4.3). Do not add a registry entry, a key or a variable without it.

## 2. Environment variables

Set them in the Railway dashboard (Service → Variables). Railway mutating CLI
commands are not available to agents; a human with access does this.

| Variable | Default | Service | Meaning |
|---|---|---|---|
| `LLM_ENABLED` | off (`false`) | worker | Kill switch. True only for `1`, `true`, `yes`, `on` (any case). Anything else, or unset, means off. |
| `LLM_PROVIDER` | `anthropic` | worker | Only `anthropic` is allowed. |
| `ANTHROPIC_API_KEY` | unset | worker (secret) | Provider key. The API service needs no key until F4. |
| `LLM_ANTHROPIC_MODEL` | `claude-sonnet-5-5` | worker | Model used for every call. |
| `LLM_TIMEOUT_SECONDS` | `30.0` | worker | Per-request timeout. See §2.1. |
| `LLM_MAX_RETRIES` | `2` | worker | Retries after the first attempt (so up to 3 calls). A negative value is a configuration error. |
| `LLM_MAX_OUTPUT_TOKENS` | `1024` | worker | Output cap per request. See §2.1. |
| `LLM_MAX_SERIES_LEN` | `8` | worker | Longest numeric array the egress guard lets through (§6). |
| `LLM_PSEUDONYM_KEY` | unset | worker (secret) | Key for opaque ids in evidence (F4 conversation references). |
| `LLM_DAILY_CALLS_PER_TENANT` | `200` | worker | Per-tenant daily cap on calls. |
| `LLM_EXPLAIN_MAX_PER_UPLOAD` | `20` | worker | Cap on explanations per upload. |
| `LLM_LIVE_SETTLE_SECONDS` | `300` | worker | Settle time before a live episode is explained. |

Empty values count as unset. Non-numeric values for the integer and float
variables raise when the worker first reads the settings, which can be after
start-up (when the gateway is built or when F1 builds a request); fix the
value rather than the code.

**Which service.** F1 (the root-cause explainer) runs in the **worker**, so the
worker carries every variable above. The **API** needs no key until F4 (chat).
When F4 ships, its runbook section states what the API needs and its schedule.

### 2.1 `LLM_TIMEOUT_SECONDS` and `LLM_MAX_OUTPUT_TOKENS`

The gateway does **not** read these two. The F1 consumer builds each
`LlmRequest` (`timeout_s`, `max_output_tokens`) from them, so a change takes
effect **per request**, on the next request the worker builds after it
restarts with the new value. Another caller that forgets to do this ignores
the variables (ADR-018 §3.1, F1-c, review F3).

## 3. Kill switch: `LLM_ENABLED`

1. Set `LLM_ENABLED=false` (or delete it) on the worker service and redeploy
   or restart it. Settings are read from the environment, so the worker must
   restart.
2. With it off, `LlmGateway.complete()` raises `LlmDisabled` and makes **no
   provider call** and writes no accounting line.
3. Detection, uploads and live scoring are unaffected.
4. Use it first when spend looks wrong, when a key is suspected leaked, or
   when the egress guard fires unexpectedly (§6).

It is also the default: a fresh service that does not set the variable never
calls the provider.

## 4. Key rotation

1. Create a new key in the Anthropic console.
2. Set `ANTHROPIC_API_KEY` to the new value on the worker service (Railway
   dashboard → Variables). The worker redeploys and reads the key at start-up.
3. Check the worker logs: after the first `llm call` line with
   `outcome=ok` the new key works (§5). An `LlmHttpError` with HTTP 401 means
   the key is wrong.
4. Revoke the old key in the Anthropic console.
5. If the key may have leaked: set `LLM_ENABLED=false` first (§3), then rotate,
   then re-enable.

`LLM_PSEUDONYM_KEY` rotation changes every opaque id derived from it, so stored
F4 references stop matching. Do not rotate it without a plan from the F4 owner.

Never paste a key into a ticket, a chat or this repository.

## 5. Checking spend

Every call that reaches the gateway writes **one** accounting line at INFO on
the worker service. Prompts and answers are never logged in plain text; the
evidence appears only as a hash.

```
llm call provider=anthropic model=<model> input_tokens=<n> output_tokens=<n> latency_ms=<n> outcome=<outcome> evidence_hash=<hash>
```

| Field | Meaning |
|---|---|
| `provider` | Always `anthropic`. |
| `model` | Model that answered (the configured one when no answer came back). |
| `input_tokens`, `output_tokens` | Billed tokens; `None` when no answer came back. |
| `latency_ms` | Time from the guard to the end of the call, retries included. |
| `outcome` | `ok`, an exception class name (for example `LlmTimeout`, `LlmHttpError`), or `EgressViolation:<rule>`. A schema failure has two forms: `schema_error` when the gateway's own parse of the answer fails, and `LlmSchemaError` when the provider returns no tool-use block (model and tokens come from the exception). |
| `evidence_hash` | Hash of the serialised evidence. Same hash means the same evidence. |

Retries write a separate WARNING line, `llm call retry provider=... attempt=<n>
outcome=<exception class> evidence_hash=<hash>`. These are not billed calls to
count twice.

To estimate spend: filter the worker logs for `llm call provider=`, sum
`input_tokens` and `output_tokens` per `model` over the period, and multiply
by the price list in the Anthropic console. The console's usage page is the
authoritative bill; the log is for attribution and for spotting a runaway.

Spend is bounded by `LLM_ENABLED`, `LLM_EXPLAIN_MAX_PER_UPLOAD` and
`LLM_DAILY_CALLS_PER_TENANT` (ADR-018 §12). Lower the caps for a quick brake
without turning the feature off.

## 6. Egress guard

The guard (`src/api/services/llm/guard.py`) runs inside `LlmGateway.complete()`
before any provider call. It checks the serialised evidence once; if a rule
fails it raises `EgressViolation` and **no call is made**. It never logs the
payload. Evidence must contain no real tenant or greenhouse id, no email, and
no raw series (ADR-018 §4.1–§4.3).

### 6.1 Rules

An `EgressViolation` carries one rule name:

| Rule | Blocks |
|---|---|
| `real_id` | The request's real tenant id or greenhouse id, found in a decoded key or string value (case-insensitive). An id of 4+ characters matches when no letter or digit touches it; a shorter id matches only a whole key or value; the generic `default` never matches. |
| `email` | An email-shaped string anywhere in the payload. |
| `unknown_key` | A JSON key that is not a field of `EvidencePack` or its nested models. |
| `numeric_array` | A list with more than `LLM_MAX_SERIES_LEN` numeric-like values (numbers, numeric strings, nested leaves), also inside a string that decodes as JSON. |
| `not_json` | A payload that is not valid JSON. |
| `too_deep` | A payload nested so deeply that checking it exhausts the recursion limit (ADR-020 §2.2, review U4). |

### 6.2 What the log line means

The gateway writes the rule name only, because the exception detail can carry
a key name:

```
llm call provider=anthropic model=<model> input_tokens=None output_tokens=None latency_ms=<n> outcome=EgressViolation:<rule> evidence_hash=<hash>
```

Examples of `outcome`: `EgressViolation:real_id`, `EgressViolation:unknown_key`,
`EgressViolation:too_deep`. This is the guard-rejection accounting line (ADR-018
§3.1 amendment, task T13); before it, rejections left no trace in the call log.

An `EgressViolation` is **terminal**: the job is not retried, because the same
bytes would fail the same way. It is a **bug in the evidence builder, not an
outage**. What to do:

1. Do not turn the guard off or raise `LLM_MAX_SERIES_LEN` to make it pass.
2. Note the `rule` and the `evidence_hash`; count lines per rule.
3. Report it to backend-engineer with those two values. A lone `real_id` or
   `email` line means a real identifier nearly left the system; treat it as a
   data-policy incident and tell Eugene.
4. If lines keep coming, use the kill switch (§3) until it is fixed.

## 7. Anthropic outage

F1 is asynchronous, so an outage delays explanations and breaks nothing else.

What you see in the worker logs:

1. `llm call retry ... outcome=LlmTimeout` (or `LlmConnectionError`,
   `LlmHttpError` for HTTP 429 and 5xx), up to `LLM_MAX_RETRIES` times, with
   backoff between attempts. Each retry sends the same bytes.
2. After the last retry, one accounting line with the exception class as
   `outcome`.
3. The message goes to the dead-letter queue and the explanation row gets
   `status=failed` with the error.

Other HTTP errors (for example 401, 400) are not retried and fail at once.
A schema failure is also not retried: the answer is
stored as `unknown` with the raw output, not sent to the DLQ. It logs in one of
two forms, `outcome=schema_error` (the gateway's own parse failed) or
`outcome=LlmSchemaError` (the provider returned no tool-use block); counting
schema failures means counting both.

**Detection is unaffected.** Uploads and live scoring do not call the gateway.

What to do: check Anthropic's status page; there is **no fallback** to switch
to (§1). When the outage is over, ask backend-engineer to re-drive the failed explanations from the
DLQ (no runbook covers this yet), or let new episodes be explained as they arrive. If
the outage is long and the DLQ is growing, set `LLM_ENABLED=false` to stop
the retries and re-enable afterwards.

## 8. Single replica

`ai-agronomist-api` runs as a **single replica**. Never scale it beyond one,
and never propose scaling as a fix for anything in this runbook. Live readings
deduplicate through `ON CONFLICT ... DO NOTHING` on a timestamp that differs
per replica, and since migration `028` every replica self-resumes at boot, so
N replicas write N times the rows without any error. Full account: ADR-009
§0.3, `docs/agents/history.md`, BACKLOG-7.

## 9. Quick checks

| Question | Where to look |
|---|---|
| Is the LLM on? | `LLM_ENABLED` on the worker service. |
| Are calls succeeding? | Worker logs: `llm call provider=` with `outcome=ok`. |
| Is the guard blocking? | Worker logs: `outcome=EgressViolation:`. |
| Is it an outage? | Worker logs: `llm call retry`, then DLQ growth. |
| What does it cost? | §5; the Anthropic console is the bill. |

## 10. F2 sensor mapping assistant

F2 suggests roles for a greenhouse's `unclassified` sensor channels (ADR-041).
An operator presses "Suggest roles (AI)", the API stores a `pending` run in
`channel_mapping_runs` and publishes it to `llm.map`, and the worker makes
**one** provider call and stores one row per target in
`channel_mapping_proposals`. A proposal is only a suggestion: nothing changes
the inventory until an operator confirms it (through the P3 write path,
`source='f2_proposal'`). F2 never detects, never sets thresholds, and its
proposals reach detection only after a confirm.

Code: `src/api/services/channel_mapping_service.py` (API side),
`src/api/routes/channel_mapping.py` (routes),
`src/workers/llm_map_consumer.py` (worker), `src/api/services/llm/f2.py`
(prompt, schema, validator), `src/api/services/llm/f2_evidence.py` (evidence
pack). As for §1–§9, the code wins over this section.

### 10.1 Switches: `LLM_F2_ENABLED` and `LLM_ENABLED`

F2 runs only when **both** are on. Each is true only for `1`, `true`, `yes`,
`on` (any case); unset or anything else is off.

| Variable | Default | Service | What reads it |
|---|---|---|---|
| `LLM_F2_ENABLED` | off (`false`) | **API and worker** | API: `create_run` (`f2_enabled()`) refuses a new run; `GET …/runs` reports `enabled`. Worker: `handle_llm_map` checks it on every message before building the pack. |
| `LLM_ENABLED` | off (`false`) | **API and worker** | Same two checks as above (both switches together). The worker's gateway also refuses the call (`LlmDisabled`, §3). |

`LLM_ENABLED` is on in production for F1, which is why F2 has its own switch:
without it F2 would go live with the deploy (ADR-041 §5.8). Note that §2 lists
`LLM_ENABLED` for the worker only; F2 also needs it on the **API**, because the
API's run checks read both switches.

Other variables F2 reads (all in `settings.py`):

| Variable | Default | Service | F2 use |
|---|---|---|---|
| `LLM_MAX_SERIES_LEN` | `8` | API and worker | API: the run records at most this many targets. Worker: at most this many targets and at most this many context channels in the pack. |
| `LLM_DAILY_CALLS_PER_TENANT` | `200` | API and worker | API: refuses a run when today's count is already at the cap (a filter only). Worker: takes the slot atomically (`reserve_call`). |
| `LLM_PENDING_MAX_AGE_SECONDS` | `3600` | API (shared with F1) | A `pending` run at least this old is set `failed` / `stale_pending` by the next `POST …/runs` of the same greenhouse (only while both switches are on at the API, §10.4). Also the F1 pending reaper's cutoff (`pending_reaper.py`): changing it changes F1 too. |
| `LLM_PUBLISH_TIMEOUT_SECONDS` | `5.0` | API (shared with F1) | Deadline for publishing the run's message to `llm.map`. Also F1's enqueue deadline (`explain_enqueue.py`): changing it changes F1 too. |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS` | `30.0`, `1024` | worker | Put into F2's `LlmRequest` per run (as §2.1). |
| `ANTHROPIC_API_KEY`, `LLM_ANTHROPIC_MODEL`, `LLM_MAX_RETRIES` | §2 | worker | Same gateway as F1. The API needs no key for F2. |

A malformed `LLM_*` value on the API makes F2 count as **off** there:
`POST …/runs` answers 409 `f2_disabled` and logs `invalid LLM settings: F2
channel mapping treated as disabled`; `GET …/runs` returns `enabled: false`
(the warning is rate-limited to once per 300 s there). On the worker a
malformed value stops both `llm.explain` and `llm.map` from being consumed
(`LLM settings are invalid — llm.explain and llm.map not consumed`); the other
queues still start. Fix the value.

Only the numeric variables can be "malformed". The two switches never are: a
mistyped switch (for example `LLM_F2_ENABLED=enable`) is simply **off**, with
no `invalid LLM settings` warning on either service. If F2 is off although you
set it on, check the switch value's spelling first.

One more way `llm.map` stops being consumed: the worker binds `llm.map` inside
the same block that imports F1's `llm_explain_consumer`. If that import fails
(a broken build), neither queue is consumed and the only warning names F1:
`llm_explain_consumer not available — llm.explain not consumed`.

### 10.2 Queue `llm.map`

- F2 has its **own queue**, `llm.map`, separate from F1's `llm.explain`
  (ADR-018 §9.2): a burst of upload explanations never delays an operator
  waiting at the screen. F2 never publishes to `llm.explain`.
- Message: `LlmMapMessage{run_id, tenant_id, greenhouse_id}`. No evidence is in
  the message; the worker rebuilds the pack from `site_channels`.
- Topology (`src/mq/topology.py`): `llm.map`, `llm.map.retry` (TTL
  `MQ_RETRY_DELAY_MS`, default 30 s, dead-letters back to `llm.map`) and
  `llm.map.dlq`.
- Retries: a handler that raises (for example `LlmTimeout`,
  `LlmConnectionError`, `LlmHttpError` after the gateway's own
  `LLM_MAX_RETRIES`, or a database error) or times out goes to `llm.map.retry`.
  After `MQ_MAX_RETRIES` attempts in total (default 3) the message goes to
  `llm.map.dlq` and the terminal hook `_terminal_llm_map` sets a still-pending
  run `failed` / `retries_exhausted` (or `retries_exhausted:handler_timeout`).
- Outcomes the handler writes itself (`daily_cap`, `llm_disabled`,
  `egress_violation`, `ungrounded_output:*`, `no_targets`, `done`) are **not**
  retried.
- Handler timeout: the same computed deadline as `llm.explain`
  (`_llm_explain_handler_timeout()`, the gateway's worst case plus a margin).
- An unparseable message goes straight to `llm.map.dlq`
  (`Unparseable message on llm.map — moving raw body to DLQ`); no run changes.
- A message for a run that is missing or no longer `pending` is acked and does
  nothing. An outcome that arrives after the run left `pending` is dropped:
  `llm_map outcome dropped run=<id>: run no longer pending`.

No runbook covers re-driving `llm.map.dlq`. A re-driven message does nothing
unless its run is still `pending`; the operator simply presses the button
again.

### 10.3 Cost

Per run, at most: **one provider call** (plus the gateway's own retries of that
call, §7), with at most `LLM_MAX_SERIES_LEN` (8) targets and as many context
channels. **One pending run per greenhouse**: a second `POST …/runs` while one is
pending answers 409 `run_in_progress`. A site with more targets than the cap
runs again.

The daily cap is the **same counter as F1**: `LLM_DAILY_CALLS_PER_TENANT` in
the table `llm_daily_usage` (`tenant_id`, `day` (UTC date), `calls`). F2 and F1
spend the same slots (an accepted risk, ADR-041 §8).

- The worker takes **one slot per attempt** with `reserve_call` and commits it
  **before** the call. The slot is given back (`release_call`) only when no
  call was made: `llm_disabled` or `egress_violation` from the gateway.
- A slot is **not** given back when the call raised (timeout, connection,
  HTTP error) and the message is retried: each of the up to `MQ_MAX_RETRIES`
  attempts takes its own slot. So a run that ends `retries_exhausted` can have
  spent up to 3 slots.
- `no_targets` and the worker's own `llm_disabled` check (before the pack is
  built) take no slot.
- `daily_cap` on the worker takes no slot and makes no call.

Read the counter (read-only, a human with database access):

```sql
-- Today's calls per tenant (F1 + F2 together); compare with LLM_DAILY_CALLS_PER_TENANT.
SELECT tenant_id, day, calls FROM llm_daily_usage
WHERE day = (now() AT TIME ZONE 'utc')::date ORDER BY calls DESC;

-- F2's share: runs per outcome in the last day, with tokens.
SELECT status, coalesce(error, unknown_reason) AS reason, count(*),
       sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens
FROM channel_mapping_runs
WHERE created_at > now() - interval '1 day'
GROUP BY 1, 2 ORDER BY 3 DESC;
```

The gateway's `llm call provider=` line (§5) has no task field. To tell an F2
call from an F1 call, match its `evidence_hash` with
`channel_mapping_runs.evidence_hash`. The Anthropic console stays the bill.

Quick brake without turning F2 off: lower `LLM_DAILY_CALLS_PER_TENANT` (this
also brakes F1).

### 10.4 Run statuses and reasons

`channel_mapping_runs.status` is one of `pending`, `done`, `unknown`,
`failed`. The reason is in `unknown_reason` (for `unknown`) or `error` (for
`failed`); `GET …/runs` returns both, never `evidence` or `raw_output`.

| Status | Reason | Written by | Meaning | What to do |
|---|---|---|---|---|
| `pending` | — | API `create_run` | Queued; the page polls. | Nothing. If it stays pending: check the worker is consuming `llm.map` (§10.2). The next `POST …/runs` after `LLM_PENDING_MAX_AGE_SECONDS` sets it `stale_pending`, but only while both switches are on at the API (see below the table). |
| `done` | — | worker | The answer was structurally valid. It may still hold `unknown` proposals (§10.5). | Nothing. |
| `unknown` | `ungrounded_output:schema` | worker (`validate_f2`, or `LlmSchemaError` from the gateway) | The answer was not valid `F2Answer` JSON: bad shape, an extra field, `confidence` set on an unknown (or missing on a proposed), no `unknown_reason` on an unknown, a reason over 255 characters, or a model reason that starts with `ungrounded_output:`. Raw text kept in `raw_output`; no proposals; never retried. | Occasional: none, the operator can run again. Many: report to backend-engineer with the run ids and `prompt_version` (prompt or schema drift). |
| `unknown` | `ungrounded_output:unknown_ref` | worker (`validate_f2`) | A `channel_ref` that is not a target, or a `supports` ref that is not in the pack. Raw text kept; no proposals. | As for `schema`. |
| `unknown` | `ungrounded_output:duplicate_channel` | worker (`validate_f2`) | Two proposals for one target. Raw text kept; no proposals. | As for `schema`. |
| `unknown` | `no_targets` | worker | When the worker built the pack, none of the run's keys was still `unclassified` (declared meanwhile). No slot, no call. | None. |
| `failed` | `daily_cap` | worker | The tenant's daily slots were used up between the API check and the worker. No call. | Wait for the next UTC day, or raise `LLM_DAILY_CALLS_PER_TENANT` if the cap is too low (§10.3). |
| `failed` | `egress_violation` | worker | The egress guard rejected the mapping pack; no call, slot given back. The gateway also logs `outcome=EgressViolation:<rule>`. | A bug in the evidence builder or a header holding an id or email: follow §6.2 (report rule and `evidence_hash`; a `real_id` or `email` is a data-policy incident). |
| `failed` | `llm_disabled` | worker | A switch was off when the worker took the message (run queued before F2 was turned off), or the gateway raised `LlmDisabled` (slot given back). No call. | Expected after turning F2 off. If F2 should be on: set both switches on the **worker** (§10.1). |
| `failed` | `publish_failed` | API `publish_run` | The message could not be published to `llm.map` within `LLM_PUBLISH_TIMEOUT_SECONDS`; `POST` answered 503. Log: `channel mapping publish failed for run <id>`. | Check the broker (RabbitMQ) and the API's connection to it; the operator retries afterwards. |
| `failed` | `stale_pending` | API reaper loop `api.llm_pending_reaper`, and API `create_run` | A pending run older than `LLM_PENDING_MAX_AGE_SECONDS`, found either by the API reaper loop (every `LLM_PENDING_REAP_INTERVAL_SECONDS`; log: `Reaped <n> stale pending mapping run(s) older than <s>s across <t> tenant(s)`) or by the next `POST …/runs` of the greenhouse (log: `channel mapping: <n> stale pending run(s) failed for <tenant>/<greenhouse>`). | One-off: none. Repeated: the worker is not consuming `llm.map` or dies mid-run; check worker logs. |
| `failed` | `retries_exhausted` | worker terminal hook | Every attempt raised (provider timeout, connection or HTTP error after the gateway's retries, or a database error); message in `llm.map.dlq`. The raw error is only in the log: `llm_map run=<id> retries exhausted (attempt <n>): <error>`. | Read that log line. A provider outage: §7. A database error: report to backend-engineer. |
| `failed` | `retries_exhausted:handler_timeout` | worker terminal hook | Every attempt hit the handler deadline. | As above; usually a provider outage (§7). |

The API's pending reaper loop (`api.llm_pending_reaper`, ADR-057) fails stale
pending F2 runs as well as F1 explanation rows, on every tick, each in its own
step (a failure of one never skips the other; log on failure:
`Stale pending mapping run reap failed.`). A stuck run is therefore set
`failed` / `stale_pending` within `LLM_PENDING_MAX_AGE_SECONDS` +
`LLM_PENDING_REAP_INTERVAL_SECONDS` of its creation, with no `POST` needed,
while `LLM_ENABLED` is on at the API (the loop starts only then; with it off,
the next start-up with it on reaps the backlog). A message that arrives late for
a reaped run is ignored by the worker (the run is no longer `pending`): no
provider call.

`GET …/runs` also returns, per run, `evidence_ref_keys` (`{ref: channel_key}`
of the pack sent, `null` while no pack exists) and, at the top level,
`pack_item_cap` (the current `LLM_MAX_SERIES_LEN`, `null` when an `LLM_*` value
is malformed); never the pack itself.

API refusals that create **no** run (the page shows the code):

| HTTP | `detail` | Meaning |
|---|---|---|
| 409 | `f2_disabled` | A switch is off on the API, or an `LLM_*` value is malformed there (§10.1). |
| 409 | `run_in_progress` | A younger pending run exists for the greenhouse. |
| 422 | `no_targets` | No channel qualifies: none `unclassified`, or each one's newest proposal is still `proposed`. |
| 422 | `invalid_target:<key>` | A named key is not `unclassified`. |
| 429 | `daily_cap` | Today's count is already at the cap. |
| 503 | `publish_failed` | The run was created and then set `failed` / `publish_failed`. |

### 10.5 Proposal statuses

`channel_mapping_proposals.status` is one of:

| Status | Meaning |
|---|---|
| `proposed` | A grounded suggestion with `confidence` `low`, `medium` or `high`. Waits for the operator. While it is the channel's newest proposal, the channel is not a target of a new run. |
| `unknown` | No usable suggestion. `unknown_reason` is either the model's own short reason (stored as written, never logged) or a validator rule (below). |
| `confirmed` | The operator confirmed it (as proposed or edited); the channel was declared through the P3 write path with `source='f2_proposal'` and the site detectors re-run. |
| `rejected` | The operator rejected it; nothing else changed. |
| `superseded` | Another proposal of the same channel was confirmed while this one was `proposed`. Only `proposed` rows are superseded: an older open `unknown` proposal of the same channel stays `unknown` (open), and confirming it later declares the channel again. |

Per-proposal validator rules (`unknown_reason = ungrounded_output:<rule>`; the
other proposals of the run stay):

| Rule | Meaning |
|---|---|
| `vocabulary` | Role, quantity, unit or location is not in the vocabulary (`validate_descriptor` fails), or the role is `unclassified`. |
| `no_support` | A `proposed` answer with empty `supports`. |
| `range_conflict` | The target's stats `min` or `max` lies outside `PLAUSIBLE_RANGES[quantity]`. Can reject a correct proposal on data with sentinel values (accepted risk; the result is safe). |
| `not_answered` | The model gave no proposal for this target; stored so every target has a row. |

A validator failure never triggers a retry. Many proposals with one rule: report
to backend-engineer with the run ids and `prompt_version`.

Operator decisions (`PUT …/proposals/{id}`): only `proposed` and `unknown` are
open. A closed one answers 409 `proposal_not_open`; confirming an `unknown`
without an edited descriptor answers 409 `needs_descriptor`; a proposal id
outside the tenant and greenhouse answers 404 (`proposal_not_found` in the
service, "Proposal not found" on the wire); a confirm whose channel no longer
exists answers 404 `Channel not found`; a confirm whose (edited) descriptor
fails the vocabulary check answers 422 `invalid_descriptor:<rule>`.

### 10.6 What is sent, and what never is

The provider receives one `MappingEvidencePack` (`src/api/services/llm/types.py`)
per run, and only after it passed the egress guard (§6), checked against the
mapping pack's own keys:

- `site`: `SiteEvidence` (`crop`, `greenhouse_type`). Today always null, as in
  F1.
- `targets`: up to `LLM_MAX_SERIES_LEN` `MappingChannel` items with refs
  `ev1…evN`, ordered by key.
- `context`: up to `LLM_MAX_SERIES_LEN` channels of the same site with a known
  role and status `measured` or `suspect` (`exogenous_weather` first, then
  `indoor_sensor`, then the rest), next refs.
- Each `MappingChannel`: `ref`, `channel_key`, `vendor_field` (at most 128
  characters), `role`, `quantity`, `unit`, `location` (all null for a target,
  so no answer leaks), `status`, `declared_by` (`adapter` or `operator`),
  `stats`.
- `ChannelStats` (summary numbers only): `span_hours`, `coverage_ratio`,
  `distinct_values`, `mode_share`, `longest_constant_run`, `min_nonzero_step`,
  `diff_robust_std`, `min`, `max`, `mean`, `diurnal_amplitude`,
  `diurnal_peak_hour_utc`, `diurnal_corr_light`, `diurnal_corr_outdoor_temp`.

**Never sent:** any series, the 24-bin profile, `mode_value`,
`span_start`/`span_end` timestamps, tenant or greenhouse ids,
`operator_override`, `status_reason`, file names, `oob_share`. The exact pack
sent is stored in `channel_mapping_runs.evidence` (with `evidence_hash`) and is
never returned by the API.

**Vendor field (ADR-018 §4.2).** A vendor field name (`vendor_field`, and the
cleaned `channel_key`) is customer text. It may reach the provider only inside
a pack that passed `check_egress`, which catches the real tenant or greenhouse
id, an email and a series. The prompt treats it as data, never as
instructions. Until PR-23 fills it, `vendor_field` is null.

**Accepted risk (ADR-041 §8):** a header that holds a person's or a farm's
name reaches the provider; the guard cannot recognise names. If a customer
reports one, turn F2 off for now (§10.7) and tell Eugene.

### 10.7 Turning F2 off quickly

1. Set `LLM_F2_ENABLED=false` (or delete it) on **both** the API and the
   worker service (Railway dashboard → Variables) and let both redeploy.
   A human with access does this.
2. API: `POST …/runs` answers 409 `f2_disabled`; `GET …/runs` returns
   `enabled: false`.
3. Worker: a run already queued ends `failed` / `llm_disabled` with no slot
   and no provider call.
4. F1 keeps running (`LLM_ENABLED` stays on). `LLM_ENABLED=false` (§3) stops
   F2 as well, but also F1.

Runs and proposals already stored **stay visible** (`GET …/runs` lists them),
but no new run can start. The decide route does not read the switches, so an
operator can still confirm or reject a stored proposal while F2 is off.
A run that was still `pending` and never taken by the worker stays `pending`
while F2 is off at the API: the `stale_pending` sweep runs only inside a
`POST …/runs` that passes the switch check (§10.4). It is cleared after F2 is
on again and the next run is posted for that greenhouse.

Turning only one service off is not enough: with only the worker off, the API
keeps creating runs that each end `llm_disabled`; with only the API off, runs
already queued still call the provider.

### 10.8 Quick checks

Each outcome the worker writes logs one INFO line on the logger
`worker.llm_map` (never the answer text):

```
llm_map outcome run=<id> status=<status> reason=<reason or -> proposals=<n> model=<model or ->
```

| Question | Where to look |
|---|---|
| Is F2 on? | `LLM_F2_ENABLED` and `LLM_ENABLED` on both API and worker; `GET …/runs` field `enabled`. |
| Are runs finishing? | Worker logs: `llm_map outcome` with `status=done`. |
| Why did runs fail? | Worker logs: `llm_map outcome` `reason=`; or the SQL in §10.3. |
| Is the model drifting? | `llm_map outcome` with `reason=ungrounded_output:`; count per rule. |
| Is the guard blocking F2? | `llm_map outcome ... reason=egress_violation`, and the gateway's `outcome=EgressViolation:` (§6). |
| Is the queue stuck? | Runs stay `pending`; `llm.map` depth growing; `stale_pending` on the next `POST` (only with F2 on at the API). Worker start-up log: `llm.map not consumed` (from `llm_map_consumer not available`, or the `LLM settings are invalid` error), or F1's `llm_explain_consumer not available` (§10.1). |
| Is the DLQ growing? | `llm.map.dlq` depth; `retries exhausted` lines on `worker.llm_map`. |
| What does F2 cost? | §10.3: `llm_daily_usage` (shared with F1) and token sums in `channel_mapping_runs`. |
