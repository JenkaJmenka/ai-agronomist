# ADR-122: The cut-off check stopped on HTTP 400: keep the API's error text, and probe forced against auto before the 25 calls (tasks `CUT-4` to `CUT-6`)

- Status: **Proposed, 2027-01-02. Plan only.** Follow-up to ADR-120. **`LLM_AI_REVIEW_ENABLED` stays OFF in every
  task.** The one paid step (`CUT-6`) never starts without Eugene's typed go.
- Outcome (2027-01-02 17:37 UTC, Eugene's Mac, commit `17d60242`): reading **`FORCED REJECTED`**. D8's "new ADR"
  is ADR-124; D1 and D2 stay.
- Date: 2027-01-02
- Deciders: Eugene (the go for `CUT-6`, every merge, the flag, and any product change after `FORCED REJECTED`).
  The architect decides the rest below.
- Keeps, unchanged: ADR-120 D1 (`FORCED_TOOL_TASKS = frozenset({"ai_review"})`, the forced `tool_choice` of
  PR 489), D2 (cap 1024, `AiReviewVerdict`, `validate_ai_review`, prompts, `PROMPT_VERSION`), D3, D4, D6; ADR-120 §6's
  `CEILING_USD = 3`, `LOST_MAX = 1`, `MECHANISM_MEAN_MAX = 400` and the selection of the 25 calls.
- Amends: ADR-120 §6 "Probe of the production model" (the one probe after the main calls is replaced by two tiny
  probes before them, §5 D3 here) and the reading words (two added, D4).
- Supersedes for dispatch: `CUT-3` (its run of 2027-01-02 stopped; `CUT-6` is the re-run).
- Number: 122 is the next free number (`docs/architecture/` holds up to ADR-121 on 2027-01-02; no `ADR-12[2-9]`
  anywhere in the checkout).

## 0. What was read, what was not

Read on 2027-01-02 with Read, Grep and Glob (the architect has no shell; nothing was run):

- `src/api/services/llm/errors.py` (all), `providers/anthropic.py` (all), `gateway.py` (all), `types.py` (all).
- Every reader of `LlmHttpError` by Grep under `src/` and `tests/` (list in §2).
- `src/workers/main.py:235-278` (the handler's `str(exc)` and the terminal hooks), the terminal hooks of
  `llm_explain_consumer.py:233-236`, `llm_map_consumer.py:235-260`, `llm_ai_review_consumer.py:91-104`.
- The pinned SDK (`requirements.txt:38`, `anthropic==0.125.0`) in the main checkout's venv:
  `anthropic/_exceptions.py:34-91` (`APIError.body`, `APIStatusError`), `anthropic/_base_client.py:430-445` (how
  `body` and the exception message are built), `anthropic/types/thinking_config_*_param.py` (names only).
- `tests/research/kb_retest/cutoff_check.py` (all), `tests/research/kb_retest/test_cutoff_check.py:150-270` and the
  names of all its tests, `tests/research/kb_retest/run.py:120-230` and `:388-430`,
  `tests/research/kb_eval/run_ab.py:965-976`, `tests/api/llm/test_anthropic_provider.py` (all).
- ADR-120 (all), ADR-032 lines 16-19 and 77; the tasks `CUT-1`, `CUT-2`, `CUT-3`, `KB2-4` in `.agents/tasks.json`.

Not read: the run's stderr or any file of the 2027-01-02 run (they are on Eugene's Mac); Eugene's script
`~/Projects/ai-agronomist-data/cutoff_check/run_paid_cut3.sh`; the Anthropic console; Anthropic's documentation.

## 1. Facts

From the goal of 2027-01-02 (not re-checked by the architect, the files are on the Mac):

1. `CUT-3` ran once, 2027-01-02 01:37 UTC. The **first** main call (model `claude-opus-5-5`) got HTTP 400 and
   stopped the main calls (`cutoff_check.py:350-355`). The probe (model `claude-sonnet-5-5`, the production
   default) also got HTTP 400. 0 calls recorded, USD 0. Nothing was committed.
2. The error body was kept nowhere. `anthropic.py:73-74` raises `LlmHttpError(exc.status_code, type(exc).__name__)`;
   `errors.py:37-42` keeps only the status and that text. The runner prints `run_ab._failure_kind(exc)`
   (`run_ab.py:965-969`: class name and status, "never the exception's text") and the stop line
   `stopped: http 400 on <where>`.

From the code, checked:

3. The SDK keeps the decoded JSON body on the exception: `_base_client.py:436-441` sets `body = json.loads(text)`
   (the whole body, not only its `error` member) and `err_msg = f"Error code: {status} - {body}"`;
   `_exceptions.py:49-53` stores `body` and `message`; `_exceptions.py:88-91` reads `body["error"]["type"]` into
   `exc.type`. So `exc.body["error"]["type"]` and `exc.body["error"]["message"]` are available in the provider's
   `except sdk.APIStatusError` branch without any new request.
4. The product's worker logs already carry the body: `workers/main.py:251` logs with `logger.exception`, and
   `anthropic.py:74` raises `from exc`, so the chained SDK exception (whose text is `err_msg` above) is in the
   traceback. That is how ADR-032 could quote the 400 text from production (ADR-032:16-17). **Only the research
   runner loses it.**

## 2. The two causes, and why the files cannot tell them apart

| | (a) account limit | (b) forced tool choice rejected |
|---|---|---|
| Precedent | `KB2-4` stopped on 2026-12-24 on HTTP 400 from the account's monthly limit (`KB2-4` notes); its resume of 2027-01-01 recorded calls, so the limit was open then | ADR-032:16-17: `claude-sonnet-5-5` answered HTTP 400 `tool_choice: type 'tool' and 'any' are not supported for this model` on 2026-12-09 |
| Fits "first main call and probe both 400" | yes, every call of the account fails | yes, if both models reject a forced choice (for example because a default thinking mode conflicts with it) |
| What the body would say | a credit or usage-limit text (exact wording not known to the architect) | a `tool_choice` text as in ADR-032 |

ADR-120 §2 item 4 checked only that the provider sends no `thinking` argument (`anthropic.py:60-68`); it did not
check what a model does when none is sent. The goal states Anthropic's documentation says a forced `tool_choice`
(`tool` or `any`) cannot be combined with extended or adaptive thinking; the architect could not read that
documentation. Both causes end in the same `LlmHttpError(400, "BadRequestError")`. Only the body separates them.

## 3. Who reads `LlmHttpError` (Grep, 2027-01-02) and what each reads

| Reader | Reads | Affected by D1? |
|---|---|---|
| `gateway.py:46-49` `_retryable` | `status_code` via `retryable` | no |
| `gateway.py:99-114` log line | `type(exc).__name__` only (`outcome=LlmHttpError`) | no |
| `workers/main.py:252` → terminal hooks | `str(exc)`; `llm_explain_consumer.py:235` **stores it in the F1 row** (F1 is live); `llm_map_consumer.py:250` logs it; `llm_ai_review_consumer.py:96-102` stores a fixed code | no, **because D1 leaves `str(exc)` unchanged** |
| `llm_ai_review_consumer.py:13-16` | does not catch it | no |
| `tests/research/kb_eval/run_ab.py:965-976` | class name, `status_code` | no |
| `tests/research/relation_graph/run_hypotheses.py:166` | `status_code` | no |
| `tests/research/kb_retest/run.py`, `ai_review_eval/run.py` (via run_ab) | `status_code`, class name | no |
| `tests/research/kb_retest/cutoff_check.py:350-392` | `status_code`, class name | yes, by D3 (`CUT-5`) |
| Tests constructing `LlmHttpError(400)` / `LlmHttpError(400, "x")` positionally (`tests/api/llm/test_gateway.py`, `test_relations.py`, `tests/research/**/test_*.py`) | the constructor | no: the new fields are keyword-only with default `None` |

## 4. Options for making the cause readable (free part)

| Option | Verdict |
|---|---|
| **(1) Keyword-only fields `error_type`, `error_message` on `LlmHttpError`, filled by the provider from `exc.body["error"]` only, each at most 300 characters; `str(exc)` unchanged** | **Chosen**: one small diff in `src/api/services/llm/`; no reader changes behaviour (§3); the runner can print and store the two fields. |
| (2) Put the message into `str(exc)` | Rejected: `str(exc)` goes into the live F1 row (`llm_explain_consumer.py:235`) and the map log; a behaviour change for live code, for a research need. |
| (3) Keep the SDK exception on `LlmHttpError` (or read `exc.__cause__` in the runner) | Rejected: the SDK exception carries `request` and `response` (headers included); the runner would depend on an SDK object. The goal forbids keeping the request or headers. |
| (4) Store `exc.message` (the SDK's text) | Rejected: it is `Error code: 400 - {whole body}` (`_base_client.py:441`), not only `error.type` / `error.message`; for a non-JSON body it is the raw response text (`:443`). |
| (5) Also add the fields to the gateway log line | Not now: the log format is documented (`docs/runbooks/llm-gateway.md:106`); the product's worker traceback already shows the body (§1 item 4). A later ADR may add it. |

## 5. Decisions

| # | Decision | Trade-off |
|---|---|---|
| D1 | `errors.py`: `LlmHttpError.__init__(self, status_code, message="", *, error_type: str \| None = None, error_message: str \| None = None)` stores both as attributes. `str(exc)`, `status_code` and `retryable` are **exactly as today**. | A reader that wants the text must read the attributes; nothing reads them by accident. |
| D2 | `providers/anthropic.py`: a public constant `API_ERROR_TEXT_MAX = 300`. In the `except sdk.APIStatusError` branch, `error_type` / `error_message` are `exc.body["error"]["type"]` / `["message"]` when `exc.body` is a dict whose `"error"` is a dict and the value is a `str`, each cut to its first `API_ERROR_TEXT_MAX` characters; otherwise `None`. **Never** the request, the headers, `request_id`, `exc.message`, or a non-JSON body. Nothing else in the request or the reading changes (ADR-120 D1 stays as merged). | The message is Anthropic's text; it may in principle quote part of a request (for example a parameter name). 300 characters bound it. The cut can end mid-word. |
| D3 | `cutoff_check.py`: **two tiny probes on `--probe-model`, before the main calls**, replacing ADR-120's one probe after them. Both are sent with the product provider (`AnthropicProvider`, the same tool `answer` with the `AiReviewVerdict` schema and `_TOOL_INSTRUCTION`), `max_output_tokens = PROBE_MAX_TOKENS = 64`, a one-line system text and a one-line user text (fixed constants, no tenant data, no card, no note). Probe **forced** uses task `ai_review` (so `tool_choice` `{"type": "tool", "name": "answer"}`, exactly as the product sends it); probe **auto** uses a task not in `FORCED_TOOL_TASKS` (constant `PROBE_AUTO_TASK = "f1_explain"`, refused if it ever is in the set), so `tool_choice` `{"type": "auto"}`. The two requests differ only in `tool_choice`. They go **straight to the provider**, not through `LlmGateway`: the gateway always sends the evidence pack as the user text (`gateway.py:80`, `:92`) and retries 429/5xx; a probe is one request each. | Bypassing the gateway skips its egress guard; acceptable because the probe text is two fixed lines the test pins. The probe shows what the probe model does with a forced choice, not with the 7k-token product prompt; acceptance of `tool_choice` does not depend on the prompt. The main model (`claude-opus-5-5`) is not probed: its answer shows in the first main call, whose 400 text is now kept (D5). |
| D4 | **Probe words and the new reading words.** Each probe: `accepted` (any answer, including `LlmSchemaError`, i.e. HTTP 200), `http_400`, `failed:<class name>`, `not_run`. Then: both `accepted` → the main calls run and the reading is ADR-120 §6 unchanged (`CUTOFF GONE` / `CUTOFF NOT GONE` / `NO READING`, `LOST_MAX = 1`). Forced `http_400` and auto `accepted` → **`FORCED REJECTED`**, no main call. Both `http_400` → **`BOTH REJECTED`**, no main call (an account-side refusal; the two texts say which). Any other pair → `NO READING`, no main call. Exit code 3 (stopped) for the last three. | Pre-registered now, before any paid call. A forced-accepted / auto-rejected pair is not expected and is not read. A `FORCED REJECTED` on the probe model says nothing about the main model; the report must say so. |
| D5 | **The text is written where the person reads it.** For each probe and for the `LlmHttpError` that stops the main calls: `status`, `error_type`, `error_message` (as the provider gave them, ≤ 300 characters, line breaks replaced by spaces) in `cutoff_check.json` (`probes.forced`, `probes.auto`, `stop_error`) and on stderr; the stop line becomes `stopped: http 400 on <where>: <error_type>: <error_message>` when the fields are set. The counts-only rule of `--out-json` stays, with these fields as its only exception besides the rule sentence, the stop line and hex digests. | The API's text enters a committed file. It is Anthropic's message, not model output or tenant data; bounded at 300 characters. |
| D6 | **Cost and ceiling.** `CEILING_USD = 3` covers the probes and the 25 calls; it is checked before every call, probes included. A probe's bound uses `run.call_input_tokens`'s rule (`run.py:217-220`) applied to the two probe lines instead of system and card, and `PROBE_MAX_TOKENS` instead of 1024. A probe's spend is its measured tokens; a probe without usage (an HTTP error) adds nothing, as a failed main call adds nothing today. | Arithmetic at USD 4 / 20 per million (Eugene's statement, for `claude-opus-5-5`; the probe model's price is not known): a probe sends the tool schema, the instruction and two lines, a few hundred tokens, and at most 64 output tokens, so both probes together are about USD 0.001 to 0.01; the runner's conservative bound is printed by the dry run. Negligible against the ceiling. |
| D7 | **No CLI change.** The arguments of `cutoff_check.py` stay exactly as on `origin/main` (`--probe-model` is still the one probe argument), so Eugene's `run_paid_cut3.sh` needs **no change**. | The probe count is a constant in the runner, not a flag. |
| D8 | **After the paid re-run (`CUT-6`)**: `BOTH REJECTED` → reported with the two texts; Eugene settles the account; a further run needs a new typed go. `FORCED REJECTED` → **ADR-120 D1 must be reconsidered** in a new ADR (§6); **no product change happens without Eugene**. `CUTOFF GONE` / `NOT GONE` / `NO READING` → as ADR-120 §6. No reading changes a prompt, the cap, the schema, a constant or the flag. | — |

## 6. If the reading is `FORCED REJECTED`: the alternatives (decided later, with Eugene)

1. **Prompt only (`auto`, as before PR 489).** `FORCED_TOOL_TASKS` back to empty for `ai_review`. Round 2 measured
   that the prompt lines already present did not stop the cut-offs (ADR-120 §1: at-cap 6 and 19 of 155 run-1 calls);
   this accepts that loss, or needs a new prompt experiment. No request-shape risk.
2. **Forced call with thinking disabled.** Keep `tool_choice` `tool` and send `thinking={"type": "disabled"}` for
   task `ai_review`. The pinned SDK has `thinking_config_disabled_param.py` (and `_adaptive_`, `_enabled_`), so the
   shape exists; whether the probe model accepts it is unknown. It needs a provider change (backend-engineer) and a
   third tiny probe (forced + disabled) before any product decision.
3. (Context, ADR-120 §4 (f)) a JSON-schema output format instead of a tool; larger, not checked against the SDK.

None of these is planned as a task here.

## 7. Tasks

| Task | Owner | Depends on | What | Paid |
|---|---|---|---|---|
| `CUT-4` | backend-engineer | — | D1, D2 in `errors.py` and `providers/anthropic.py`; offline tests in `tests/api/llm/test_anthropic_provider.py` | none |
| `CUT-5` | qa-engineer | `CUT-4` | D3 to D7 in `tests/research/kb_retest/cutoff_check.py` and its test file | none |
| `CUT-6` | qa-engineer's file; **run by the orchestrator on Eugene's Mac after his typed go** | `CUT-5`, `KB2-4` | 2 probes + up to 25 calls, commit `tests/research/results/cutoff_check.json` | **Anthropic, at most 27 calls, ceiling USD 3** |

`CUT-4` touches only `src/api/` (backend-engineer) and the provider's own test file (a worker may carry the tests of
its change; ADR-032 §5, `CUT-1`). `CUT-5` and `CUT-6` touch only `tests/` (qa-engineer). No task spans two owners.
`CUT-5` waits for `CUT-4` because its tests read the new fields of `LlmHttpError`.

## 8. Consequences

- Every `LlmHttpError` from the Anthropic provider carries the API's error type and message (≤ 300 characters) as
  attributes. No product behaviour changes: logs, rows and retries read what they read today (§3).
- `cutoff_check.json` changes shape: `probe` becomes `probes` (`model`, `forced`, `auto`), `stop_error` is added, and
  `reading` may be `FORCED REJECTED` or `BOTH REJECTED`. Nothing else reads this file.
- The check no longer asks the probe model the product prompt with a card; the ADR-120 D4 flag gate reads the
  forced probe's word instead.

## 9. Not verified

1. Which cause produced the 400s of 2027-01-02; the purpose of this plan.
2. Anthropic's documentation on forced `tool_choice` and thinking, and whether `claude-sonnet-5-5` or
   `claude-opus-5-5` apply a thinking mode by default when no `thinking` argument is sent.
3. That Anthropic's 400 body for either cause has the `{"type": "error", "error": {"type", "message"}}` form; the SDK
   code expects it (`_exceptions.py:88-91`) and the existing tests use it (`test_anthropic_provider.py:57`, `:73`).
4. That a rejected (400) request is not billed.
5. The price of the probe model, and USD 4 / 20 per million for `claude-opus-5-5` (Eugene's statement).
6. What `run_paid_cut3.sh` does beyond passing the probe model (not readable here); D7 keeps the CLI so it should run
   unchanged, and `CUT-6` has the orchestrator read it before running it.
7. That the outputs of the 2027-01-02 run are still in `~/Projects/ai-agronomist-data/cutoff_check/`.
8. Any command: the architect has no shell.
