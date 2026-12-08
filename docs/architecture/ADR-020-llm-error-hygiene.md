# ADR-020: No LLM answer text in exception chains, and a depth bound in the egress guard

- Status: Accepted (Eugene, 2026-12-08: "proceed with the review outcome")
- Date: 2026-12-08
- Context: code review `docs/review/claude-project-thread-x2tyku.md` (third pass, T10 + T11), findings **R1**
  (medium, "Required before F1-c dispatch") and **R2** (low). Builds on ADR-018 §3.1 (accounting: answers are never
  logged) and §4.3 (egress guard, amendment 2026-12-08). Task: **T12**.

## 1. Problem

### 1.1 R1 — the answer reaches tracebacks through the exception chain

`LlmGateway.complete` parses the provider answer with `req.output_schema.model_validate_json(resp.raw_text)`
(`src/api/services/llm/gateway.py:96`). On failure it raises `LlmSchemaError(...) from exc`
(`gateway.py:97-107`), where `exc` is pydantic's `ValidationError`. T10 made `str(LlmSchemaError)` free of the
answer, but pydantic renders `input_value=…` for each error, and for `extra_forbidden` errors the `loc` is the
answer's own key. Any `logger.exception(...)`, `exc_info=True`, unhandled traceback or error-tracker integration
prints the cause chain ("The above exception was the direct cause …"), so the answer text leaves through logs.
F1-c's consumer and the worker's `_handle_message` / DLQ path are the first code that will log these errors.

The existing test `test_schema_error_text_not_in_message_or_logs` (`tests/api/llm/test_gateway.py:144-150`) only
checks `str(exc)` and the gateway's own `caplog` output, which never renders the chain, so it cannot see this.

The provider's own raise (`src/api/services/llm/providers/anthropic.py:70-78`) is not inside an `except` block and
has no cause or context: not affected.

### 1.2 R2 — deep nesting raises `RecursionError` instead of `EgressViolation`

`check_egress` (`src/api/services/llm/guard.py:107-131`) decodes the payload (`:117-120`) and, inside `_walk`, any
string value that starts with `[` (`:88-94`), catching only `ValueError`. CPython's JSON decoder raises
`RecursionError` on very deep nesting, and `_numeric_leaves` (`:52-66`) / `_walk` (`:75-94`) recurse without a
bound. Channel keys come from customer files (ADR-018 §4.3), so a header like `"[[[[…]]]]"` is untrusted input
that reaches this code. The guard still fails closed (no provider call), but the exception is not an `LlmError`,
so F1-c would treat it as an unexpected, retryable error instead of a terminal `EgressViolation`.

*Correction 2026-12-08 (review U2, `docs/review/review-pass3.md`).* An earlier version of this paragraph also said
the `RecursionError` "skips the accounting log", as if an `EgressViolation` reached it. Neither did:
`check_egress` ran before the attempt loop and outside every `try` (`gateway.py:75`), so no guard failure went
through `_log`. That gap (review F6) is closed by T13, which logs one accounting line per guard rejection
(ADR-018 §3.1 accounting amendment).

## 2. Decision

### 2.1 R1: the gateway raises `LlmSchemaError` with no cause and no context

- The gateway's schema-failure raise must leave **both** `__cause__` and `__context__` empty. `raise … from None`
  alone sets `__suppress_context__` but still keeps the `ValidationError` object in `__context__`; a tool that
  walks `__context__` regardless of the flag would still see it. So the raise happens **outside** the
  `except ValidationError` block (record the failure inside the block, raise after it).
- `LlmSchemaError` gets **no** copy of `exc.errors()`, not even locations: for `extra_forbidden` the `loc` is a
  key the model wrote, which is answer text. The caller already has `raw_text` (for the stored row, ADR-018 §5.3)
  and the schema name in the message; that is enough to debug.
- Rejected: `ConfigDict(hide_input_in_errors=True)` on the output schemas. Every future output schema (F1, F2,
  F4, …) would have to remember it, it lives in the callers' modules rather than at the one choke point, and it
  does not hide `loc` keys. The gateway is the single place that turns a provider answer into an exception, so the
  fix belongs there.
- Trade-off: a developer debugging a schema failure no longer sees pydantic's per-field detail in the traceback.
  They read `exc.raw_text` (or the stored `raw_output`, ADR-018 §7.1) and validate it locally. Answer text in
  logs is the worse failure (ADR-018 §3.1 "never logged").

### 2.2 R2: any `RecursionError` inside `check_egress` becomes `EgressViolation("too_deep")`

- `check_egress` catches `RecursionError` from the payload decode, from the decode of a `[`-string, and from the
  walk/series counting, and raises `EgressViolation("too_deep")` `from None` (the recursion traceback carries no
  information and is thousands of frames long).
- A new rule name, not `numeric_array` as the review suggested: the payload is rejected because its structure
  cannot be inspected, not because a series was counted. A distinct rule keeps the log line honest and lets the
  runbook (T9) explain it. It is still an `EgressViolation`, so F1-c treats it as terminal with no change.
- *Amended 2026-12-08 (review U1; task T13).* `from None` still keeps the `RecursionError` in `__context__`,
  and its frames hold sub-trees of the rejected payload, which is what §2.1 rejected for the gateway. T13 raises
  `too_deep`, and `not_json` (which chained the `JSONDecodeError` and its `.doc`, the full payload), after their
  `except` blocks, so §2.1 and §2.2 follow one rule: guard and gateway errors carry no exception chain.
- Rejected: an explicit depth counter with a configured limit. It needs a new setting and a chosen number for a
  case no legitimate pack reaches (the typed `EvidencePack` nests a few levels); catching the interpreter's own
  limit is enough and fails closed.

### 2.3 Not changed here

R3–R8 and the type-hint/test nits of the review stay open for later triage (R4/R5/R7 are candidate one-line
amendments to ADR-018 §4.3 or F1-b's builder spec; R6 and R8 are later tasks). They are not prerequisites for
F1-c. *Update 2026-12-08:* they are triaged in ADR-018 §14, together with U1–U4 of the fourth review pass.

## 3. Consequences

- F1-c now depends on T12 as well as T10: its consumer is the first caller to log `LlmSchemaError`, and it relies on
  every guard failure being an `EgressViolation`.
- New tests pin both properties by formatting the full exception chain and by feeding the guard nesting deeper than
  the interpreter's recursion limit.
