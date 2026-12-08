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
