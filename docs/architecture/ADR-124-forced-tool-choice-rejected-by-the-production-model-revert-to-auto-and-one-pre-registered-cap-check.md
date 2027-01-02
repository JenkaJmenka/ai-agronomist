# ADR-124: The production model rejects a forced tool choice: revert `ai_review` to `auto`, close the ADR-123 contingency, and one pre-registered cap check (tasks `CUT-10` to `CUT-13`)

- Status: **Proposed, 2027-01-02. Plan only.** Follow-up to ADR-120, ADR-122, ADR-123. **`LLM_AI_REVIEW_ENABLED` stays
  OFF in every task.** The one paid step (`CUT-13`) never starts without Eugene's typed go.
- Date: 2027-01-02
- Deciders: Eugene (the go for `CUT-13`, every merge, the flag, and any product change after `CUT-13`'s reading).
  The architect decides the rest below.
- Supersedes: ADR-120 D1 (the forced `tool_choice` for task `ai_review`); ADR-123 in full (void, its tasks closed, D2).
- Amends: ADR-032 §2 item 1 (status note: the rejection is re-measured; `auto` holds for every task); ADR-120 D4
  (the flag gate no longer reads a probe; §6 below).
- Keeps: ADR-122 D1, D2 (`LlmHttpError.error_type` / `error_message`, PR 515) unchanged; ADR-120 D2 (cap 1024 in the
  product, `AiReviewVerdict`, `validate_ai_review`, prompts, `PROMPT_VERSION`); ADR-120 §6's selection of the 25 calls,
  `CEILING_USD = 3`, `LOST_MAX = 1`.
- Number: 124 is the next free number (`docs/architecture/` holds up to ADR-123 on 2027-01-02; no `ADR-12[4-9]*`).

## 0. What was read, what was not

Read on 2027-01-02 with Read, Grep and Glob (the architect has no shell and no web access; nothing was run):

- `src/api/services/llm/providers/anthropic.py` (all: `FORCED_TOOL_TASKS` at :26, the choice at :68-71,
  `_api_error_fields` at :31-40, the `APIStatusError` branch at :87-91); `tests/api/llm/test_anthropic_provider.py`
  (all; the ADR-120 tests at :142-202).
- `tests/research/kb_retest/cutoff_check.py` (the names and lines that read `FORCED_TOOL_TASKS`: :243-250, :349, :701;
  `run_check` at :484-554; the gateway settings at :658; the output at :695-730) and the test names of
  `tests/research/kb_retest/test_cutoff_check.py` (the monkeypatches of `FORCED_TOOL_TASKS` at :426, :435, :441; the
  output assertion at :880). `tests/research/kb_retest/run.py:138-146`, `:217-224`, `:392-429`.
- A Grep for `FORCED_TOOL_TASKS` and `tool_choice` outside `venv/`: the provider, its test file, `cutoff_check.py`,
  `test_cutoff_check.py` and ADRs only.
- The pinned SDK `anthropic==0.125.0` (`requirements.txt:38`) in the main checkout's venv:
  `types/output_config_param.py:13-22`, `types/json_output_format_param.py:11-15`, `types/message_create_params.py:146`,
  `types/tool_param.py:81-82` (`strict`), the file list `types/tool_choice_*_param.py` (incl. `tool_choice_none_param.py`).
- ADR-032 (all), ADR-110 lines 60-100 and D3, ADR-120 (all), ADR-122 (all), ADR-123 (all); tasks `CUT-1` to `CUT-9`.
- `scripts/agents/tasktool.py:35-51`, `:97-130` (statuses), and the cancelled-task precedents `F1-UPLOAD-CAP`
  (ADR-039 §11.2) and `PR-17` (ADR-056 §7) in `.agents/tasks.json`.

Not read: the CUT-6 run's files (`cutoff_check.json`, stderr, the pre-check counts) on Eugene's Mac; Anthropic's
documentation; the Anthropic console.

## 1. The measured fact

From the goal of 2027-01-02 (Eugene ran it on his Mac at commit `17d60242`, 17:37 UTC, cost USD 0.004; not
re-checked by the architect, the file is not on this checkout):

- Reading **`FORCED REJECTED`** (ADR-122 D4). Probe model `claude-sonnet-5-5` (the production default,
  `settings.py:30`). Forced probe: HTTP 400, `error_type` `invalid_request_error`, `error_message`
  `tool_choice: type "tool" and "any" are not supported for this model.` Auto probe: accepted.
- Both probes were sent **without any `thinking` argument** (ADR-122 D3; the provider sends none, `anthropic.py:74-82`).

So the model refuses `tool_choice` `tool` and `any` as such, not because of a default thinking mode. This matches
ADR-032's production text of 2026-12-09. ADR-123's premise (a thinking conflict that `thinking: disabled` would lift)
is contradicted: the message names the model, not thinking, and no thinking was requested. Sending `disabled` cannot
make an unsupported `tool_choice` value supported.

What this fact does **not** say: how `claude-opus-5-5` (the research runners' model, ADR-094 D3) answers a forced
choice; no main call was made. The product uses `claude-sonnet-5-5` unless `LLM_ANTHROPIC_MODEL` says otherwise.

## 2. Consequence for the code on `origin/main`

PR 489 (`CUT-1`) sends `{"type": "tool", "name": "answer"}` for every request with task `ai_review`
(`anthropic.py:26`, `:68-69`). With the flag on and the default model, **every** AI review call would be HTTP 400:
the gateway does not retry a 400 (`gateway.py:46-49`) and the consumer does not catch `LlmHttpError`
(`llm_ai_review_consumer.py:13-16`), so each message burns the worker retries and ends `failed` / `consumer_failed`
(ADR-120 D4). The flag is off, so nothing is broken today; the code is wrong and must be reverted before anyone
switches the flag on.

## 3. Decisions

| # | Decision | Trade-off |
|---|---|---|
| D1 | **Revert, keep the mechanism empty.** `FORCED_TOOL_TASKS: frozenset[str] = frozenset()` in `anthropic.py`, comment citing this ADR and the measured rejection. The `if req.task in FORCED_TOOL_TASKS` branch stays. Every task sends `{"type": "auto"}`, byte-identical to the F1 request. Tests pin the empty set, pin `auto` for every `LlmTask`, and keep one test that the branch still forces when the set is monkeypatched (so the mechanism stays tested and unused). | **Smaller than removal**: removal touches the provider in three more places *and* breaks `cutoff_check.py`, which reads `anthropic_provider.FORCED_TOOL_TASKS` at run time (:243, :249, :349, :701), so it would need a runner change in the same PR. Keeping costs one dead branch, pinned empty by a test, so a re-widening is a visible diff. |
| D2 | **ADR-123 is void; `CUT-7`, `CUT-8`, `CUT-9` are closed as not needed.** Recorded with the project's cancel form (ADR-039 §11.2, ADR-056 §7): title prefixed `CANCELLED 2027-01-02, not needed (ADR-124 D2), do not dispatch. Was: ...`, **`status: "failed"`, `passes: false`, `attempts: 0`**. `failed` is the only terminal non-pass value `tasktool.py:49-51` allows; `attempts` stays 0 because no verifier ran, so the cancellation spends nothing in `report.sh`. | Not removed: the specs stay as the record that the thinking hypothesis was planned and dropped, and the two precedents use the same form. |
| D3 | **`LlmHttpError` keeps the API text** (ADR-122 D1, D2, PR 515): no change. It is what made today's reading unambiguous. | — |
| D4 | **Order: runner tests first, then the revert.** `cutoff_check.py`'s tests depend on the provider's real `FORCED_TOOL_TASKS` (the guard at :243 refuses with an empty set, and :880 asserts `["ai_review"]`). `CUT-10` (qa) makes those tests set the value themselves (an autouse fixture), green on today's `main`; `CUT-11` (backend) then reverts with every suite green. Each task merges on its own. | One more small PR than a stacked pair (the ADR-123 D6 form), but the revert never depends on the paid-check work and never leaves a red branch. |
| D5 | **The cut-off option to measure is a higher cap for `ai_review` only, at one pre-registered value, `CAP_UNDER_TEST = 2048`** (§4, §5). It is measured in the research runner only (`CUT-12`, `CUT-13`); **no product cap, setting or prompt changes in this plan**. | Moves off ADR-110 §2 / ADR-120 §4 (c), which rejected raising the cap as tuning. Why it is now acceptable: the one option that removed the cause by construction is measured as unavailable on the production model; the value is fixed here, before any answer at it is seen; it is not searched; and D6 forbids a second raise. |
| D6 | **No ratchet.** Whatever `CUT-13` reads, no further cap value is tried under this ADR. `CUTOFF NOT GONE` at 2048 drops the cap option; the next candidate is (d) structured output (§4) in a new ADR with its own tiny probe and go. | A cap that fails at 2048 might pass at 4096; testing that after seeing the result would be the tuning `.agents/rules/common.md` 3 forbids. |
| D7 | The probes of ADR-122 are removed from the runner for this check (`CUT-12`): the forced probe would read `FORCED REJECTED` again and stop the main calls, and the auto probe is already measured as accepted. A 400 on a main call still stops the run with the API text (ADR-122 D5). | One argument (`--probe-model`) goes; Eugene's `run_paid_cut3.sh` is not used for `CUT-13` (the explicit command is in the task). |

## 4. Options that do not need `tool_choice` `tool` / `any`

The evidence so far (ADR-110 §2, ADR-120 §1, counts only, round 2 run 1, model `claude-opus-5-5`, 155 answers per arm):
6 (`neutral`) and 19 (`neutral_kb`) answers lost, **all** `ungrounded_output:schema` at `output_tokens` ≥ 1024;
0 in the length, refs and no-object classes; mean output 679 and 832 tokens per call against at most about 250 for a
whole answer; the round-2 prompts already said "no text before or after it" and "weigh the evidence silently", and
the provider appends "Do not write any text outside the tool call" (`anthropic.py:20-24`). The goal states that the
lost answers came from text before the tool call under `auto`; that is ADR-120 §2's inference, and CUT-6's pre-check
(`text` / `json_object` counts) would confirm it, but the architect has not read those counts.

| Option | What the evidence says | Cost and risk | What must be measured |
|---|---|---|---|
| (a) Prompt change so the model calls the tool first | **Against.** Round 2 already carried the strongest plain instruction, and the provider adds a third; 25 of 310 were still lost at the cap. | A new `PROMPT_VERSION`; a paid run of the same size as `CUT-13`; no reason from the data to expect a different count. | The 25 calls with the new prompt, same rule. Not planned. |
| **(b) Higher `max_tokens` for `ai_review` only** | **Supported as the only lever on the measured loss site**: every loss is at the cap and none elsewhere; the run-2 repeats of the same episodes lost 0 and 2 of 17 each, so the text before the call varies in length and is often shorter than what ran out. It does not remove the preamble; it lets it finish. | Code: later a per-task cap setting (product; amends ADR-103 D3), **not in this plan**. Money: only calls that would pass 1024 pay more, at most 1024 × USD 20 / 10⁶ = USD 0.02 each at the research price (Eugene's statement; the product model's price is not known). Risk: an unbounded preamble can pass any cap; a cap chosen after seeing results is tuning (handled by D5, D6). | **`CUT-13`**: the 25 calls at 2048, rule `LOST_MAX = 1`. |
| (c) One system line plus a new tool description | **Against**, same as (a): the system text already says it twice and the tool description says "Give the answer by calling this tool" (`anthropic.py:65`). A changed description is shared by every task unless scoped, and F1 is live. | Small code, a per-task text (the D1 pattern), a paid run. | The 25 calls with the new texts. Not planned. |
| (d1) `tool_choice` `none` | **No fit.** The model may not call the tool, so every answer is text and today's reading makes each one `LlmSchemaError`; it needs a text parser without any constraint, worse than (d2). The SDK has the type (`tool_choice_none_param.py`). | A new, looser reading path (ADR-032 §3 rejected parsing text). | — Not planned. |
| (d2) Structured output, `output_config={"format": {"type": "json_schema", "schema": ...}}`, no tool | **Untested; the only remaining option that removes the preamble by construction** (the answer is the JSON object). The pinned SDK accepts the parameter (`message_create_params.py:146`, `output_config_param.py:17`, `json_output_format_param.py:11-15`). Whether `claude-sonnet-5-5` supports it, and whether the `AiReviewVerdict` schema (length and count limits) is within the accepted schema subset, is **not known**. | Larger: a new request shape and a new reading path (a JSON text block instead of `tool_use`) in the provider, per task; a tiny probe first (about USD 0.001). | A tiny probe on the production model, then the 25 calls. **Next candidate if (b) reads `CUTOFF NOT GONE`**, in its own ADR. Not planned here. |
| (e) `strict: true` on the tool (`tool_param.py:81-82`) | **No fit**: it constrains the tool input, not text before the call. | — | — |

**Why 2048.** It is twice the current cap, fixed now, before any answer at it exists. At the measured mean inputs
(4311 and 6868 tokens per call) and USD 4 / 20 per million, the bound with every answer at 2048 is
6 × (4311 × 4 + 2048 × 20) / 10⁶ + 19 × (6868 × 4 + 2048 × 20) / 10⁶ = 0.35 + 1.30 ≈ **USD 1.65**, well inside the
USD 3 ceiling even if the runner's scaled input estimate (`run.py:217-220`) is higher. 4096 would bound at about
USD 2.7 by the same arithmetic, too close to the ceiling once the estimate scales. The lost inputs may be above the
arm means; the runner's dry run prints the real bound and refuses above USD 3.

## 5. The check (`CUT-12` builds it, `CUT-13` runs it)

**Question:** with `auto` (the product request after `CUT-11`) and `max_tokens` 2048, do the 25 cut-off answers come
back whole?

- Same 25 calls as ADR-120 §6 (selection at `run.MAX_OUTPUT_TOKENS` = 1024 of round 2, cross-checked with the
  committed diagnosis), same arms, prompts, note text, cards, model `claude-opus-5-5`, through `LlmGateway`; only
  `max_output_tokens` becomes `CAP_UNDER_TEST`. No probe. No schema retry.
- Guards, refused before any call: `"ai_review"` **not** in `FORCED_TOOL_TASKS` (the request must be the product's
  `auto`); `CAP_UNDER_TEST > run.MAX_OUTPUT_TOKENS`.
- **Pre-registered reading** (unchanged rule, `LOST_MAX = 1`): `lost` = recorded calls `unknown` /
  `ungrounded_output:schema` at any token count. `CUTOFF GONE`: no stop, all 25 recorded, `lost ≤ 1`.
  `CUTOFF NOT GONE`: no stop, all recorded, `lost ≥ 2`. `NO READING`: anything else (a ceiling stop, a 400, a missing
  record).
- Reported beside the word, never changing it: per arm `at_cap` (≥ 2048), `over_round2_cap` (recorded answers with
  `output_tokens` ≥ 1024, i.e. answers the old cap would have cut), output token sum, max and mean; the mechanism line
  stays as computed (with `auto` the preamble remains, so `not shown` is expected and means nothing by itself).
- **Cost:** bound about USD 1.65 (§4), expected about USD 1.3 if the lost answers end near 1300 tokens (arithmetic, not
  a target); **hard ceiling USD 3**, checked before every call.
- **What follows:** `CUTOFF GONE` → reported; Eugene decides whether a per-task product cap is planned (a new ADR and
  backend task; amends ADR-103 D3) and, separately, whether the loss rate on the product model must be measured first
  (§7 item 3). `CUTOFF NOT GONE` → reported; the cap option is closed (D6); (d2) is the next ADR if Eugene wants one.
  `NO READING` → reported; a second run needs a new typed go. **No reading changes a prompt, a constant or the flag.**

## 6. The flag gate

ADR-120 D4 read the forced probe. With D1 the product sends `auto`, which the production model accepts (measured),
so that gate is void. What stays: `LLM_AI_REVIEW_ENABLED` goes on only by Eugene's decision, after `CUT-11` is merged
(else every call is HTTP 400), knowing that the cut-off loss under `auto` is measured at 6 / 155 and 19 / 155 on
`claude-opus-5-5` and **not measured** on the product model.

## 7. Tasks

| Task | Owner | Depends on | What | Paid |
|---|---|---|---|---|
| `CUT-10` | qa-engineer | — | `test_cutoff_check.py` sets `FORCED_TOOL_TASKS` itself (autouse fixture); green on today's `main` and after the revert | none |
| `CUT-11` | backend-engineer | `CUT-10` | D1 in `anthropic.py`, tests in `test_anthropic_provider.py` | none |
| `CUT-12` | qa-engineer | `CUT-11` | the runner for §5: no probes, `CAP_UNDER_TEST = 2048`, the auto guard, the new fields; offline tests | none |
| `CUT-13` | qa-engineer's file; **run by the orchestrator on Eugene's Mac after his typed go** | `CUT-12`, `KB2-4` | dry run, go, up to 25 calls, commit `tests/research/results/cutoff_check_cap2048.json` | **Anthropic, at most 25 calls, ceiling USD 3** |

`CUT-10`, `CUT-12`, `CUT-13` touch only `tests/` (qa-engineer). `CUT-11` touches `src/api/` and the provider's own
test file (the `CUT-1` / `CUT-4` / ADR-032 §5 precedent). No task spans two owners. The architect has amended
ADR-032 and ADR-120 (status notes) and marked ADR-122 and ADR-123 in this commit.

`CUT-6` is not changed by this plan: its committed result file (if the orchestrator commits it as specified) is the
record of the `FORCED REJECTED` reading; `CUT-13` writes a different file and does not depend on it.

## 8. Not verified

1. The CUT-6 result itself (the file is on Eugene's Mac): the words and texts in §1 are from the goal.
2. How `claude-opus-5-5` answers a forced `tool_choice`; irrelevant after D1, stated for completeness.
3. **The cut-off loss rate on `claude-sonnet-5-5`** (the product model): every loss count is from `claude-opus-5-5`.
   `CUT-13` also runs on `claude-opus-5-5`, because that is the model the 25 were lost on.
4. That the 25 losses had text before the tool call rather than a cut tool input (CUT-6's pre-check counts them; not
   read).
5. Whether `claude-sonnet-5-5` accepts `output_config.format` and the `AiReviewVerdict` schema (option d2).
6. That `run.ask` works with a thin gateway wrapper that replaces `max_output_tokens` (read at `run.py:404-409`: it
   only calls `gateway.complete(build_request(...), ...)`); `CUT-12` stops and reports if not.
7. Prices: USD 4 / 20 per million for `claude-opus-5-5` (Eugene's statement); the product model's price.
8. That no test outside the Grep hits depends on the forced value for `ai_review` (`CUT-11`'s stop rule covers it).
9. Any command: the architect has no shell.
