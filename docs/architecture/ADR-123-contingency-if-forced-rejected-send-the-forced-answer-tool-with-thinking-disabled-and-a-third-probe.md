# ADR-123: Contingency for `FORCED REJECTED`: send the forced answer tool with thinking disabled, a third probe, and one paid re-run (tasks `CUT-7` to `CUT-9`)

- Status: **VOID (ADR-124 D2, 2027-01-02).** The `FORCED REJECTED` reading was measured with no `thinking`
  argument and the API's text names the model, not thinking, so `thinking: disabled` cannot help. `CUT-7`, `CUT-8`,
  `CUT-9` are closed as not needed. The text below is kept as the record.
- Former status: **Proposed, 2027-01-02. Contingency plan only.** No task starts unless the ADR-122 run (`CUT-6`) reads
  **`FORCED REJECTED`** and Eugene agrees in typed words. **`LLM_AI_REVIEW_ENABLED` stays OFF in every task.** This
  ADR decides no product change: it prepares one, so work can start at once if Eugene chooses ADR-122 §6 item 2.
- Date: 2027-01-02
- Deciders: Eugene (whether to start at all, the go for the paid `CUT-9`, every merge, the flag, and the choice after
  `NO-THINKING REJECTED`, §7). The architect decides the rest below.
- Keeps, unchanged: ADR-120 D1 (`FORCED_TOOL_TASKS = frozenset({"ai_review"})`, forced `tool_choice`), D2 (cap 1024,
  schema, prompts, `PROMPT_VERSION`), D3 (F1, F2, relations keep `auto`), ADR-120 §6 (the 25 calls, `CEILING_USD = 3`,
  `LOST_MAX = 1`, `MECHANISM_MEAN_MAX = 400`), ADR-122 D1, D2, D5, D6, D7.
- Amends: ADR-122 D3 and D4 (two probes become three; the decision table reads the new probe, §5 D4 here).
- Why now: Eugene's console on 2027-01-02 shows USD 7.01 of the USD 50 monthly limit used and USD 16.81 credit, so
  the account limit is probably not the cause of the 400s of 2027-01-02; a forced `tool_choice` rejection is now the
  main suspect (goal of 2027-01-02, not re-checked by the architect).
- Number: 123 is the next free number (`docs/architecture/` holds up to ADR-122 on 2027-01-02; no `ADR-12[3-9]`
  anywhere in the checkout outside `venv/`).

## 0. What was read, what was not

Read on 2027-01-02 with Read, Grep and Glob (the architect has no shell and no web access; nothing was run):

- ADR-120 and ADR-122 (all); tasks `CUT-1` to `CUT-6` in `.agents/tasks.json`; the `base_ref` precedent of task
  `T4`'s openapi follow-up (`.agents/tasks.json:140-153`) and `scripts/agents/dispatch.sh:91-146`.
- `src/api/services/llm/providers/anthropic.py` (all, as on this checkout: `FORCED_TOOL_TASKS` at :26,
  `API_ERROR_TEXT_MAX` at :28, the constructor at :46-55, `messages.create` at :74-82), `src/api/services/llm/types.py`
  (all; `LlmRequest` at :313-323, `LlmTask` at :23).
- `tests/research/kb_retest/cutoff_check.py` (all; as merged by `CUT-5`), `tests/research/kb_retest/test_cutoff_check.py:340-414`,
  `tests/api/llm/test_anthropic_provider.py:125-213`; a Grep for `thinking` under `tests/` (hits only at
  `test_anthropic_provider.py:193` and `test_cutoff_check.py:375`, `:400`, plus an unrelated raw-text fixture at `:134`).
- The pinned SDK, `requirements.txt:38` `anthropic==0.125.0`, in the main checkout's venv (`anthropic/_version.py:4`
  reads `0.125.0`): `types/thinking_config_disabled_param.py:10-11` (`ThinkingConfigDisabledParam(TypedDict,
  total=False)` with the one key `type: Required[Literal["disabled"]]`), `types/thinking_config_param.py:14-16` (the
  union of `enabled`, `disabled`, `adaptive`), `types/thinking_config_adaptive_param.py` (`type` `adaptive`, optional
  `display`), `types/message_create_params.py:190-207` (`thinking: ThinkingConfigParam`, `tool_choice:
  ToolChoiceParam`), `resources/messages/messages.py:1629` (`AsyncMessages.create(..., thinking: ThinkingConfigParam |
  Omit = omit, ...)`).

**Not read:** Anthropic's documentation (no web tool in this session). The `CUT-6` result (not run yet). See §8.

## 1. What the SDK says about the shape (checked)

`thinking={"type": "disabled"}` is a valid value of the `thinking` argument of `AsyncMessages.create` in the pinned
SDK: `ThinkingConfigDisabledParam` has exactly one key, `type`, required, literal `"disabled"`; no budget or other key
exists for it. The SDK docstring of `thinking` (`message_create_params.py:191-199`) describes only the enabled mode. The
SDK types say nothing about which `tool_choice` values combine with which thinking mode; that rule lives in the API.

## 2. What is assumed about the API (not verified here)

From the goal and ADR-122 §2, and from the architect's own recollection of Anthropic's documentation, **not re-read
in this session**: with extended thinking (and, by the same reasoning, adaptive thinking) a request may use only
`tool_choice` `auto` or `none`; `tool` and `any` are rejected with an error. If a model applies a thinking mode when no
`thinking` argument is sent, a forced request without `thinking` would be rejected, and sending `disabled` explicitly
would be the documented way out. Whether `claude-sonnet-5-5` or `claude-opus-5-5` think by default, and whether either
accepts `disabled`, is **not known**. The third probe (D3) measures exactly this on the probe model; the first main call
measures it on `claude-opus-5-5`.

## 3. Options

| Option | Verdict |
|---|---|
| **(a) A module constant `THINKING_DISABLED_TASKS = frozenset({"ai_review"})` in the provider; those tasks send `thinking={"type": "disabled"}` beside the forced `tool_choice`; every other task sends no `thinking` key at all** | **Chosen** (D1): the ADR-120 D1 pattern (policy by task, one module, pinned by a test); F1 (live) and every other task keep a byte-identical request. |
| (b) A new `LlmRequest` field `thinking` set by callers | Rejected: touches `types.py`, the gateway and every ai_review caller; the product and both research runners would each need an edit to measure the same request. |
| (c) Send `disabled` for every task | Rejected: changes the live F1 request for no measured reason (ADR-120 D3). |
| (d) Runner-only third probe through the raw SDK, no provider change | Rejected: the main calls must measure the product request (ADR-120 D1 trade-off); a probe that bypasses the provider measures a request the product never sends. |
| (e) Keep only two probes, the forced one now carrying `disabled` | Rejected: without a control in the same run, an accepted `disabled` probe could not be told apart from a rejection that went away by itself. The old forced shape stays as a control probe (D3). |

## 4. The control probe needs the old shape

After D1 the provider sends `disabled` for every `ai_review` request, so the old forced shape (PR 489, no `thinking`)
can only be sent if the provider lets a caller turn D1 off. D2 adds a keyword-only constructor argument for that. The
product never passes it (acceptance greps `src/`); only the research runner does, for the one control probe.

## 5. Decisions

| # | Decision | Trade-off |
|---|---|---|
| D1 | `providers/anthropic.py`: public `THINKING_DISABLED_TASKS: frozenset[str] = frozenset({"ai_review"})`, always a subset of `FORCED_TOOL_TASKS` (pinned by a test). When `req.task` is in the instance's set, `messages.create` gets `thinking={"type": "disabled"}` (the exact `ThinkingConfigDisabledParam` shape, nothing else); otherwise the call has **no `thinking` keyword at all** (not `None`, not `omit`). Nothing else in the request or the reading changes. | Policy by task name in the provider, as ADR-120 D1. The two research runners with task `ai_review` (`kb_retest/run.py`, `ai_review_eval/run.py`) send it too; their meta files do not record it (as ADR-120 §8). No production effect while the flag is off. |
| D2 | `AnthropicProvider.__init__` gets keyword-only `thinking_disabled_tasks: frozenset[str] \| None = None`; `None` means `THINKING_DISABLED_TASKS`. No caller under `src/` passes it. | A research knob on a product class. Accepted: default is the product behaviour, it is keyword-only, and a grep pins that `src/` never passes it. |
| D3 | `cutoff_check.py`: **three** tiny probes before the main calls, in this order, each one `provider.complete`, no retry, ceiling checked before each: **`forced`** (control: task `ai_review` on a probe provider built with `thinking_disabled_tasks=frozenset()`, i.e. forced, no `thinking`; the ADR-122 request), **`auto`** (`PROBE_AUTO_TASK`, no `thinking`), **`forced_off`** (task `ai_review` on the default provider: forced + `disabled`, the product request after D1). Same texts, cap 64 and tool as ADR-122 D3. Guards, refused before any call: `"ai_review"` in `THINKING_DISABLED_TASKS`; `PROBE_AUTO_TASK` in neither set. | One more request of a few hundred tokens (ADR-122 D6 arithmetic: about USD 0.0005 to 0.005 each). |
| D4 | **Decision table**, read from `forced_off` and `auto` only; `forced` is reported, never gating: both `accepted` → the main calls run and the reading is ADR-120 §6 unchanged (`CUTOFF GONE` / `CUTOFF NOT GONE` / `NO READING`, `LOST_MAX = 1`); `forced_off` `http_400` and `auto` `accepted` → **`NO-THINKING REJECTED`**, no main call; both `http_400` → **`BOTH REJECTED`**, no main call; any other pair → `NO READING`, no main call. Exit 3 for the last three. `FORCED REJECTED` is no longer produced. | Pre-registered now. A `forced` `http_400` beside an accepted `forced_off` supports "a default thinking mode caused the 400"; it is reported, not a reading word. As in ADR-122 D4, a probe word is about the probe model only. |
| D5 | **The paid re-run `CUT-9`**: the same 25 calls (selection of ADR-120 §6), same model `claude-opus-5-5`, cap 1024, `CEILING_USD = 3` for probes and calls, same `LOST_MAX` rule, the probe model of `CUT-6`. Result in a **new** file `tests/research/results/cutoff_check_thinking_off.json`; `cutoff_check.json` of `CUT-6` is never overwritten. Orchestrator on Eugene's Mac, after his typed go. | A second file; the two runs stay comparable side by side. |
| D6 | **Merge shape**: `CUT-7` (backend) changes the request the runner's tests pin (`test_cutoff_check.py:375`, `:400`, `:409`), so `CUT-7` alone would leave the suite red. `CUT-8` (qa) runs on `base_ref: agent/CUT-7` and one PR from `agent/CUT-8` carries both (precedent: `T4`'s openapi task). `CUT-7` is never merged alone. | Two owners, two tasks, one PR; the verifier of `CUT-7` accepts exactly those named failures and no other. |
| D7 | No reading changes a prompt, the cap, the schema, a constant or the flag. `CUTOFF GONE` with `forced_off` accepted opens only Eugene's decision on ADR-120 D4's gate, now read on `forced_off`. | — |

## 6. Tasks

| Task | Owner | Depends on | What | Paid |
|---|---|---|---|---|
| `CUT-7` | backend-engineer | `CUT-6` (reading `FORCED REJECTED`) and Eugene's agreement | D1, D2 in `providers/anthropic.py`; tests in `tests/api/llm/test_anthropic_provider.py` | none |
| `CUT-8` | qa-engineer, `base_ref: agent/CUT-7` | `CUT-7` | D3, D4 in `cutoff_check.py` and its test file; the one PR for both | none |
| `CUT-9` | qa-engineer's file; **run by the orchestrator on Eugene's Mac after his typed go** | `CUT-6`, `CUT-8` | 3 probes + up to 25 calls; commit `cutoff_check_thinking_off.json` | **Anthropic, at most 28 calls, ceiling USD 3** |

Every task's title says: start only if `CUT-6` reads `FORCED REJECTED` and Eugene agrees. If `CUT-6` reads anything
else, the three tasks stay `todo` and the orchestrator reports that they are not needed; the architect removes them in
the next plan.

## 7. If `CUT-9` reads `NO-THINKING REJECTED` (or the first main call gets a `tool_choice` 400): fallback

Prompt only (ADR-122 §6 item 1). Nothing is planned as a task; Eugene decides, in this order:

1. **Whether to accept the measured loss.** With `auto` and the round-2 prompts, run 1 lost 6 of 155 (`neutral`) and
   19 of 155 (`neutral_kb`) answers at the cap (ADR-120 §1). The product would run with that loss, or the flag stays off.
2. **Whether to go back to `auto` for `ai_review` in code.** That is a product change (backend-engineer):
   `FORCED_TOOL_TASKS` and `THINKING_DISABLED_TASKS` back to empty, their tests updated. While the flag is off nothing
   breaks if the code stays as is, but with the flag on and a rejecting model every review is HTTP 400 (ADR-120 D4), so
   the revert must land before the flag goes on.
3. **Whether to pay for a new prompt experiment.** Round 2 showed the existing "no text before or after" lines did not
   stop the cut-offs (ADR-120 §4 (b)); a new experiment needs its own ADR, a pre-registered reading and a paid go.
4. (Context only) ADR-120 §4 (f), a JSON-schema output format, stays "not now": larger, and its fit with the pinned SDK
   was not checked (the SDK has an `output_config` parameter, `message_create_params.py:16`, not read further).

`BOTH REJECTED` in `CUT-9` is handled as in ADR-122 D8 (account side; Eugene settles it; a new go).

## 8. Not verified

1. Anthropic's documentation on forced `tool_choice` with thinking, and on `thinking={"type": "disabled"}`: **not
   read** (no web access in this session). §2 rests on the goal's statement and the architect's recollection.
2. Whether `claude-sonnet-5-5` or `claude-opus-5-5` applies a thinking mode by default, and whether either accepts
   `disabled` with a forced tool. `CUT-9`'s probes and first main call measure it.
3. That `CUT-6` reads `FORCED REJECTED`; this plan is void otherwise.
4. That a `disabled` request is billed and answered like one without `thinking` (same output length); the mechanism line
   of ADR-120 §6 reports the output tokens.
5. That no test outside the two named files pins the absence of `thinking` beyond the Grep hits of §0 (`CUT-7`'s stop
   rule covers it).
6. That `dispatch.sh` accepts `depends_on: ["CUT-7"]` together with `base_ref: agent/CUT-7` (read at `dispatch.sh:91-146`:
   it checks `agent/<dep>` is an ancestor of the base ref, which holds for the branch itself); and that the combined PR
   is merged so that `agent/CUT-8` is an ancestor of `origin/main` (a squash merge would fail `CUT-9`'s dispatch check).
7. The probe model's price; USD 4 / 20 per million for `claude-opus-5-5` (Eugene's statement).
8. Any command: the architect has no shell.
