# ADR-032: The Anthropic provider does not force the tool choice (addendum to ADR-018 §3.1)

- Status: Accepted (2026-12-09, Eugene's goal brief). §2 item 1 amended by ADR-120 (2027-01-01, proposed): task
  `ai_review` only gets a forced `answer` tool; every other task keeps `auto`. **That amendment is withdrawn by
  ADR-124 (2027-01-02):** re-measured on 2027-01-02, `claude-sonnet-5-5` still rejects `tool_choice` `tool` with
  HTTP 400 `invalid_request_error` "tool_choice: type "tool" and "any" are not supported for this model." with no
  `thinking` argument sent, while `auto` is accepted. §2 item 1 holds again for **every** task, `ai_review` included.
- Date: 2026-12-09
- Deciders: architect (for Eugene)
- Related: ADR-018 §3.1 (provider, retries, `LlmSchemaError`), §5.3 (validator), §7.3 (consumer);
  ADR-020 (error hygiene); ADR-031 §11.1 (owner split of that review, not applied here, see §5)
- Task: backend-engineer `F1-FIX-TOOLCHOICE`

Code references were read on the working tree on 2026-12-09. The architect has no shell, so the tree was not
compared with `origin/main`; the task tells the worker to find the places by content if a line moved.

## 1. Problem

Production (Railway), found 2026-12-09: every `llm.explain` call fails. Anthropic answers HTTP 400,
`tool_choice: type 'tool' and 'any' are not supported for this model`, for the default model
`claude-sonnet-5-5`. The provider sends `tool_choice={"type": "tool", "name": "answer"}`
(`src/api/services/llm/providers/anthropic.py:51`). A 400 is `LlmHttpError` and is not retried by the gateway
(`gateway.py:46-49`); the consumer does not catch it (`src/workers/llm_explain_consumer.py:132-137`), so the
message burns the worker retries and the row ends `failed`. No explanation reaches the UI.

The tests did not catch it because they mock the HTTP endpoint (respx), and one of them pins the forced value
(`tests/api/llm/test_anthropic_provider.py:44`).

The error text is taken from the production report. It was not reproduced here (no provider access from the
planning session).

## 2. Decision

All changes are inside `AnthropicProvider.complete`.

1. **`tool_choice={"type": "auto"}`**, sent explicitly. The single `answer` tool with the output schema as its
   `input_schema` stays (`anthropic.py:38-42`).
2. **The provider tells the model to use the tool.** It sends `system = req.system + "\n\n" +
   _TOOL_INSTRUCTION`, where `_TOOL_INSTRUCTION` is a module constant:

   > Give your answer only by calling the `answer` tool, exactly once. The tool input is the answer object
   > described above. Do not write any text outside the tool call.

   The tool name in the text comes from `_TOOL_NAME`. The tool `description` says the same in one sentence.
   The user message stays exactly `req.payload_json`: the bytes the egress guard checked, the same on every
   attempt (ADR-018 §3.1).
3. **No tool call is still a schema error.** A response without a `tool_use` block named `answer` raises
   `LlmSchemaError` with the text, model, tokens and latency, as today (`anthropic.py:61-79`). The consumer
   stores it as `unknown` / `ungrounded_output:schema` with the raw output and does not retry
   (`llm_explain_consumer.py:136`, `:148-157`). A text block before the tool call is ignored: the first
   `tool_use` block named `answer` is the answer.
4. **Validation does not change.** The gateway parses the tool input against the output schema
   (`gateway.py:115-131`), then `validate_f1` runs (`llm_explain_consumer.py:160`).
5. **Not changed:** the model default, `LlmSettings`, the evidence pack, the egress guard, `F1_SYSTEM_PROMPT`,
   `PROMPT_VERSION`, the gateway, the consumer.

## 3. Trade-offs

| Option | Why (not) chosen |
|---|---|
| **`auto` + instruction in the system text (chosen)** | Accepted by the model. Cost: the tool call is no longer guaranteed. A text-only answer becomes an `unknown` row instead of an explanation; the row keeps the raw text, so the rate is visible. |
| Omit `tool_choice` | Same behaviour (the API default with tools is `auto`). The explicit value states the intent in the code and gives the test one exact value to pin. |
| Instruction in the user message | The user message must be the guarded payload and nothing else (ADR-018 §3.1 "same bytes", §4.2). |
| Instruction in `F1_SYSTEM_PROMPT` (`f1.py:74-96`) | The tool is a detail of this provider; ADR-018 §3.1 keeps the request provider-neutral. It would also need a new `PROMPT_VERSION` and is outside the brief's scope. |
| Parse a JSON object out of a text-only answer | Brief: the no-tool path stays `LlmSchemaError`. It would add a second, looser input path in front of the validator. |
| Switch the default model to one that accepts a forced tool | Brief: the model default does not change. |
| Anthropic's JSON-schema output format instead of a tool | A different request shape and schema subset for `F1Explanation`; not checked against the pinned SDK. Too large for a production fix. A later ADR may take it and remove the tool. |

## 4. Consequences and open risks

- **`F1_SYSTEM_PROMPT` ends with "Answer with one JSON object and nothing else"** (`f1.py:92`). With `auto`
  that sentence invites a text answer. The appended instruction comes last and says that the object is the tool
  input. If production shows many `ungrounded_output:schema` rows with JSON in `raw_output`, the next step is a
  prompt change in `f1.py` with a new `PROMPT_VERSION` (a new task, not this one).
- **The effective system text is no longer covered by `PROMPT_VERSION` alone.** Rows written before and after
  this fix carry the same `prompt_version`. Accepted: every row before the fix is `failed`, so no two
  explanations with the same version differ by this suffix.
- **Output budget.** A model that writes text before the tool call spends part of `LLM_MAX_OUTPUT_TOKENS`
  (default 1024). A truncated tool input fails the schema parse and ends `unknown`, as before.
- **The tests cannot prove the 400 is gone**: they do not call Anthropic. After deploy, one `llm.explain` row
  must reach `explained` or `unknown` with `model` set. Rows that already ended `failed` are not re-driven by
  this fix.
- ADR-018 §3.1 gets a pointer to this ADR.

## 5. Task structure

One task, `F1-FIX-TOOLCHOICE`, backend-engineer, on `origin/main`, no dependencies. Its `files_scope` is the
provider module and its own test file `tests/api/llm/test_anthropic_provider.py` (`CLAUDE.md`: a worker may
carry the tests of its own change; the goal brief asks for it). No qa task: the only test that must change pins
the defect itself (`test_anthropic_provider.py:44`), and splitting it off would leave the backend branch red, as
in ADR-031 §11.3, for a one-line production fix. The verifier runs mutation checks on the new tests.
