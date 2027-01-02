# ADR-120: Cut-off answers of the product AI review: force the `answer` tool for task `ai_review` only (tasks `CUT-1` to `CUT-3`)

- Status: **Proposed, 2027-01-01. Plan only.** Eugene's goal of 2027-01-01 16:11 UTC: fix the cut-off answers of the
  product AI review first, the knowledge-base work after it. **`LLM_AI_REVIEW_ENABLED` stays OFF in every task.**
  The one paid step (`CUT-3`) is never started without Eugene's typed go.
- **D1 and D4 superseded by ADR-124 (2027-01-02):** the production model `claude-sonnet-5-5` rejects the forced
  tool choice (measured 2027-01-02, reading `FORCED REJECTED`, HTTP 400 `invalid_request_error` "tool_choice: type
  "tool" and "any" are not supported for this model.", no `thinking` sent; `auto` accepted). `FORCED_TOOL_TASKS`
  goes back to empty (`CUT-11`); option (a1) below is not available on this model.
- Date: 2027-01-01
- Deciders: Eugene (the go for `CUT-3`, every merge, the flag). The architect decides the rest below.
- Amends: ADR-032 §2 item 1 (for task `ai_review` only), ADR-110 D3 (which rejected a forced tool choice for the
  retest). Keeps: ADR-096 D1/D2, ADR-103 D3, ADR-110 §7.3: `AiReviewVerdict`, `validate_ai_review`, cap 1024, one
  request per call, no schema retry, and the prompt `AI_REVIEW_SYSTEM_PROMPT` / `PROMPT_VERSION`.
- Number: 120 is the next free number (`docs/architecture/` holds up to ADR-119; no ADR-12x anywhere on 2027-01-01).

## 0. What was read, what was not

Read on 2027-01-01 with Read, Grep and Glob (the architect has no shell; nothing was run):

- `src/api/services/llm/providers/anthropic.py` (all), `gateway.py` (all), `types.py` (all), `settings.py` (all),
  `ai_review.py` (all), `src/api/services/ai_review_service.py:150-219`, `src/workers/llm_ai_review_consumer.py`
  (all); a Grep for every `LlmGateway(`, `.complete(`, `task=` and `max_output_tokens=` under `src/` and
  `tests/research/`.
- `tests/research/kb_retest/run.py:370-600` and its constants; `tests/api/llm/test_anthropic_provider.py` (all),
  `tests/api/llm/conftest.py` (all); a Grep of `tests/api/test_ai_review_service.py`.
- ADR-032 (all), ADR-110 (all), ADR-096 D1 to D3, ADR-103 D3, ADR-094 D3, ADR-085 on the model.
- Round 2 results, **counts only**, from the `KB2-4` worktree (`.claude/worktrees/KB2-4/tests/research/results/`):
  `kb_retest2_diagnosis.json` (all), the token and cap lines of `kb_retest2_report.md` and `kb_retest2_run_meta.json`.
  `KB2-4` is still `todo` in `.agents/tasks.json`, so these files are **not yet on `origin/main`** as far as this
  checkout shows. No raw answer and no reason was read.

## 1. Facts (measured, counts only)

From `kb_retest2_diagnosis.json` and `kb_retest2_report.md` (round 2, run 1, 155 answers per arm):

| | arm `neutral` | arm `neutral_kb` |
|---|---|---|
| run-1 `unknown`, all `ungrounded_output:schema` | 6 | 19 |
| of which class `at_cap` (`output_tokens` ≥ 1024) | 6 | 19 |
| classes `reason_too_long`, `refs_count`, `no_answer_object`, others | 0 | 0 |
| run-2 (17 repeats) `at_cap` | 0 | 2 |
| mean output tokens per call, all 172 calls (meta `by_arm`) | 679 (116731 / 172) | 832 (143184 / 172) |
| mean input tokens per call | 4311 (741509 / 172) | 6868 (1181313 / 172) |

A kept answer is one `AiReviewVerdict` object: `reason` ≤ 600 characters and ≤ 8 refs (`ai_review.py:66-68`), so at
most about 250 output tokens (arithmetic: 600 / 4 characters per token plus keys and refs). Both prompts of round 2
already said "at most 600 characters", "at most eight" and "Weigh the evidence silently. Your whole answer is the one
JSON object below, with no text before or after it" (ADR-110 §4.1 rules 2 and 5). The two length classes went to 0;
the at-cap class did not, and the mean output stayed near three times the largest possible answer.

## 2. The cause, checked in the code

1. `AnthropicProvider.complete` sends one tool `answer` with the output schema and `tool_choice={"type": "auto"}`
   (`anthropic.py:46-60`), with `max_tokens=req.max_output_tokens` (`:55`). The instruction "Do not write any text
   outside the tool call" is appended to the system text (`:18-23`, `:56`).
2. With `auto`, the model may write text blocks before the tool call. When a tool call exists, the text is dropped
   (`:69-73`); when none exists, the answer is `LlmSchemaError` with the text (`:75-87`). A tool input cut by
   `max_tokens` fails the schema parse in the gateway (`gateway.py:118-134`). Both end `unknown` /
   `ungrounded_output:schema` in the product (`ai_review_service.py:193-214`) and in the runner (`run.py:410-416`).
3. The product and the runner use the same cap: `LlmSettings.max_output_tokens` default 1024 (`settings.py:33`,
   passed at `ai_review_service.py:175`), and `run.py:138` `MAX_OUTPUT_TOKENS = 1024`.
4. **Extended thinking is not used:** `messages.create` gets no `thinking` argument (`anthropic.py:53-61`). So the
   API rule that a forced tool choice cannot be combined with extended thinking does not apply.

**Inference, not proven:** the text written before the tool call fills the 1024 tokens. The code allows exactly this,
and the token means fit it. What is not known is whether each of the 25 at-cap answers had no tool block (text ran to
the cap) or a cut tool input. The raw file of round 2 on Eugene's Mac can tell this for free: `CUT-2` counts it
(§6, "pre-check") before any paid call.

## 3. Who calls the provider

Every LLM call goes `LlmGateway.complete` → `AnthropicProvider.complete` (the only entry of `PROVIDER_REGISTRY`,
`gateway.py:43`). Callers and their `task`:

| Caller | `task` | Cap | In production today |
|---|---|---|---|
| `src/workers/llm_explain_consumer.py:153-166` (F1 explain) | `f1_explain` | `LLM_MAX_OUTPUT_TOKENS` (1024) | **yes, live** (with `LLM_ENABLED`) |
| `src/workers/llm_map_consumer.py:155-167` (F2 mapping) | `f2_map` | `LLM_MAX_OUTPUT_TOKENS` | behind `LLM_F2_ENABLED` |
| `src/api/services/llm/relations.py:480-488` (relation proposer) | `relation_hypotheses` | `LLM_RELATIONS_MAX_OUTPUT_TOKENS` (8192) | no caller in the product in stage 1 (`settings.py:43`) |
| `src/api/services/ai_review_service.py:170-188` via `llm_ai_review_consumer.py` | `ai_review` | `LLM_MAX_OUTPUT_TOKENS` | **no**, `LLM_AI_REVIEW_ENABLED` off |
| research: `tests/research/kb_retest/run.py:392-409`, `tests/research/ai_review_eval/run.py:490-504` | `ai_review` | 1024 | offline runners, paid only by a person |
| research: `tests/research/kb_eval/run_ab.py:801-949` | `f1_explain` | own | offline |
| research: `tests/research/f2_mapping/run_eval.py:95-103` | `f2_map` | settings | offline |
| research: `tests/research/relation_graph/run_hypotheses.py` (via `relations.py`) | `relation_hypotheses` | 8192 | offline |

The product AI review uses the gateway's `LLM_ANTHROPIC_MODEL` (ADR-085, default `claude-sonnet-5-5`,
`settings.py:30`). The research runners use the agronomist agent's model, `claude-opus-5-5` (ADR-094 D3).

## 4. Options

| Option | Removes the cause? | Cost and risk | Verdict |
|---|---|---|---|
| **(a1) Force the tool, `tool_choice={"type": "tool", "name": "answer"}`, for task `ai_review` only** | **Yes, by construction**: with a forced tool the API starts the answer with the tool call, so no text can come before it (Anthropic's documented behaviour; not tested here). Output is the answer object only, far below 1024. | ADR-032 records that `claude-sonnet-5-5` answered HTTP 400 ("type 'tool' and 'any' are not supported for this model") on 2026-12-09. The AI review is off, so no production effect now; before the flag goes on, the model it would use must accept it (`CUT-3` probe). F1, F2 and relations are untouched. | **Chosen** |
| (a2) Force the tool for every caller | Yes | F1 is live. If the production model still rejects a forced tool, every F1 call fails, exactly the outage of ADR-032. F2 and relations have no measured cut-off problem. | Rejected |
| (b) One more prompt line | **No, measured**: round 2 already had "no text before or after it" and "weigh the evidence silently"; at-cap stayed 6 and 19, mean output 679 and 832 tokens (§1). | A new `PROMPT_VERSION`, no reason to expect a different result. | Rejected |
| (c) Raise `max_tokens` | **No**: the text is still written and billed, only more often finished. An unbounded preamble can pass any cap. | `LLM_MAX_OUTPUT_TOKENS` is shared by F1, F2 and the AI review (§3), so a change hits all three; a separate AI review cap is a new setting. Product cap 1024 is fixed by ADR-096/103/110. Raising a number after seeing answers at the cap tunes to a result (`.agents/rules/common.md` 3). About three times the needed output per call. | Rejected |
| (d) On HTTP 400 for a forced tool, retry with `auto` | — | A silent behaviour switch per call; hides a rejecting model; two requests per call; against "one request per call". | Rejected |
| (e) `tool_choice` `any` | Same as (a1) with one tool | Rejected by the same model in the same ADR-032 message; no gain over (a1). | Rejected |
| (f) JSON-schema output format instead of a tool | Yes | New request shape and schema subset, not checked against the pinned SDK (ADR-032 §3). Too large. | Not now |

## 5. Decisions

| # | Decision | Trade-off |
|---|---|---|
| D1 | `anthropic.py` gets a public constant `FORCED_TOOL_TASKS: frozenset[str] = frozenset({"ai_review"})`. `complete` sends `tool_choice={"type": "tool", "name": _TOOL_NAME}` when `req.task in FORCED_TOOL_TASKS`, else `{"type": "auto"}` as today. Nothing else in the request changes: the tool, `system` with `_TOOL_INSTRUCTION`, `messages`, `max_tokens`, `timeout`; no `thinking`. The response reading is unchanged (first `tool_use` named `answer`; none is `LlmSchemaError`). | Keyed on the task in the provider, not a new `LlmRequest` field: the smallest diff (one module and its test file), and every caller with task `ai_review` (product and the two research runners) gets the same request without an edit, so a check measures the product request. The cost: policy by task name inside the provider; `FORCED_TOOL_TASKS` is public and pinned by a test so a widening is a visible change. |
| D2 | **No change** to the cap (1024), `LlmSettings`, `AiReviewVerdict`, `validate_ai_review`, `AI_REVIEW_SYSTEM_PROMPT`, `PROMPT_VERSION`, `ai_review_service.py`, the gateway or the consumers. | Rows before and after carry the same `prompt_version`. Accepted: the flag is off, so no product AI review row exists that could differ by this. |
| D3 | F1, F2 and relations keep `auto`. | Their answers may still carry a preamble; no cut-off is measured for them. A later ADR may widen D1 after a probe on the production model. |
| D4 | **Gate for the flag (Eugene's decision, not a task):** `LLM_AI_REVIEW_ENABLED` may go on only after the model named by `LLM_ANTHROPIC_MODEL` on Railway accepted a forced tool (`CUT-3` probe `accepted`). With a rejecting model every review call is HTTP 400: `LlmHttpError` is not retried by the gateway (`gateway.py:46-49`) but is not caught by the consumer either (`llm_ai_review_consumer.py:13-16`), so the worker retries the message and the row ends `failed` / `consumer_failed`, each attempt keeping its daily-cap unit. | Fail loud instead of a silent fallback (option d). |
| D5 | **Tests offline only**: a fake client and a respx transport assert the request body per task (`CUT-1`), and the check runner is tested with a fake client (`CUT-2`). No paid call in CI or in a worker. | Offline tests cannot prove that a model accepts a forced tool or writes no preamble; only `CUT-3` can. |
| D6 | **One small paid check, last** (`CUT-3`, §6), never without Eugene's typed go. Whatever it reads, **no prompt, cap, schema or constant changes because of a number**; the reading decides only what the orchestrator reports. | A small check cannot show a rate for the 155 episodes; it answers one question only. |

## 6. The paid check (`CUT-2` builds it, `CUT-3` runs it)

**Question:** with the forced tool, do the answers that were cut off come back whole?

**Design, the cheapest that answers it:** re-ask exactly the calls that were lost. The selection is read from the
committed round-2 verdict file: every run-1 record with `status` `unknown`, `unknown_reason`
`ungrounded_output:schema` and `output_tokens` ≥ 1024, as `(episode_id, arm)`. Per arm the selected count must equal
`unknown_classes[arm]["1"]["at_cap"]` of the committed `kb_retest2_diagnosis.json` (today 6 and 19, i.e. 25 calls; the
count is read from the file, not typed). Each pair is asked **once**, in **the arm it was lost in**, with the round-2
prompt of that arm, the same card, the same note text, the same model (`claude-opus-5-5`, the agronomist line), cap
1024, through `LlmGateway` with the provider of D1. Under the old request these 25 calls lost 25 of 25.

Why not arm `neutral` only, as the goal suggested as an example: only 6 of the 25 were lost in `neutral`; the other 19
were lost with the notes, and in `neutral` they were not lost at all. Re-asking them without notes would not test the
cut-off. The notes are not switched on in the product (round 2 read `STOP`); here they only make the request that lost
the answer. The extra cost over a `neutral`-only design is about USD 0.6.

**Probe of the production model:** after the main calls, **one** call on the first selected pair with the model
Eugene names as `LLM_ANTHROPIC_MODEL` on Railway (the model name only; if unset, the default `claude-sonnet-5-5`).
Result word: `accepted` (any answer or schema error), `http_400`, or `failed:<error name>`. The probe is not counted
in the reading; it feeds D4. `http_400` right after recorded main calls points to a rejection of the forced tool by
that model, but the account limit must be ruled out first (see `NO READING` below).

**Free pre-check, before the go** (round-2 raw file on the Mac): for each selected pair, its round-2 run-1 raw answer
is counted as `text` (not a JSON object: no tool call, the text ran to the cap) or `json_object` (a tool input that was
cut or invalid) or `missing`. Counts only. This tests the inference of §2; it does not change the check.

**Cost** (arithmetic from §1, USD 4 / 20 per million tokens, Eugene's statement, not checked): expected about
USD 0.8 (25 calls at the measured input per arm and an answer of about 300 tokens, plus the probe); bound with every
answer at the cap about USD 1.3; **hard ceiling USD 3 for the whole check including the probe, checked before every
call**.

**Pre-registered reading** (constants `LOST_MAX = 1`, `MECHANISM_MEAN_MAX = 400`, fixed now):

- `lost` = recorded main calls with `status` `unknown` and `unknown_reason` `ungrounded_output:schema`, at any token
  count.
- **`CUTOFF GONE`**: no stop, every planned main call recorded, `lost ≤ 1`.
- **`CUTOFF NOT GONE`**: no stop, every planned main call recorded, `lost ≥ 2`.
- **`NO READING`**: anything else (a ceiling stop, a failed call without a record, an HTTP 400 that stopped the main
  calls). An HTTP 400 is not by itself a rejection of the forced tool: `KB2-4` stopped on 2026-12-24 on HTTP 400 from
  the account's monthly limit, and `LlmHttpError` keeps only the status and the SDK error class (`errors.py:37-42`).
  The orchestrator checks the account limit on the console before it reports a 400 as a rejection.
- Reported beside the word, pre-registered and not changing it: **`mechanism: shown`** when the mean output tokens per
  recorded main call is ≤ 400 in each arm (the answer object is at most about 250 tokens, §1; round 2 had 679 and 832),
  else `mechanism: not shown`. Why: the loss rate in round 2 was about 8 % of run-1 calls (25 of 310) and 2 of 34
  repeats, so a re-ask under the old request might also lose few of the 25. **`CUTOFF GONE` with `mechanism: not
  shown` is reported as weak evidence** (it may be chance). There is no control arm under `auto`: it would double the
  cost and need a request the product no longer sends.
- Also reported: `at_cap` per arm, output token sum and maximum per arm, the pre-check counts, the probe word, spend.
  No verdict, confidence, reason or episode id is written; the verdicts are not scored and nothing is claimed about
  accuracy.

**What follows:** `CUTOFF GONE` → the orchestrator reports it; the flag stays off; D4 decides with the probe word.
`CUTOFF NOT GONE` → reported with the counts; architect pass; nobody changes the prompt, the cap or the schema
because of the number. `NO READING` → reported; a second run needs a new typed go. **No reading changes a prompt, a
constant or the flag.**

## 7. Tasks

| Task | Owner | Depends on | What | Paid |
|---|---|---|---|---|
| `CUT-1` | backend-engineer | — | D1 in `anthropic.py` and the request-body tests in `tests/api/llm/test_anthropic_provider.py` | none |
| `CUT-2` | qa-engineer | `CUT-1` | `tests/research/kb_retest/cutoff_check.py` and its offline tests: selection, pre-check, dry run, the check, the probe, the reading | none |
| `CUT-3` | qa-engineer's file; **run by the orchestrator on Eugene's Mac after his typed go** | `CUT-2`, `KB2-4` | Pre-check, dry run, go, 25 + 1 calls, commit `tests/research/results/cutoff_check.json` | **Anthropic, 26 calls, ceiling USD 3** |

`CUT-1` touches only `src/api/` (backend-engineer) and its own test file (a worker may carry the tests of its own
change, ADR-032 §5 is the precedent). `CUT-2` and `CUT-3` touch only `tests/` (qa-engineer). No task spans two owners.
`CUT-3` waits for `KB2-4` because its selection reads `kb_retest2_verdicts.jsonl`, `kb_retest2_diagnosis.json`,
`kb_retest2_run_meta.json` and `kb_retest2_kb_text.json` from `origin/main`.

## 8. Consequences

- The two research runners with task `ai_review` (`kb_retest/run.py`, `ai_review_eval/run.py`) send the forced tool
  from `CUT-1` on. A rerun of them is not comparable with ADR-096 Run 1 or the KB retest rounds; their meta files do
  not record the tool choice. ADR-110 §11 item 4 already advises against another round on those episodes.
- `tests/api/llm/test_anthropic_provider.py:140-154` (`test_request_never_forces_tool_choice`) pins `auto` for every
  request; `CUT-1` replaces it with a per-task test. `:46` keeps pinning `auto` for task `f1_explain`.
- ADR-032 §4's note "a text-only answer becomes `unknown`" no longer applies to `ai_review`.

## 9. Not verified

1. That any current model accepts `tool_choice` `tool`. ADR-032 records a rejection by `claude-sonnet-5-5` on
   2026-12-09; nothing here shows whether that still holds, or how `claude-opus-5-5` answers. `CUT-3` is the check.
2. That a forced tool leaves no text before the tool call: Anthropic's documented behaviour, not tested here.
3. Whether the 25 at-cap answers had no tool block or a cut tool input (the `CUT-3` pre-check counts it).
4. The value of `LLM_ANTHROPIC_MODEL` on Railway.
5. The price USD 4 / 20 per million tokens (Eugene's statement) and any price of the probe model.
6. That the round-2 result files are on `origin/main`: read from the `KB2-4` worktree; `KB2-4` is `todo`.
7. That the pinned `anthropic` SDK accepts the forced shape: the provider sent exactly this shape before ADR-032
   (`F1-FIX-TOOLCHOICE`), so the SDK did then.
