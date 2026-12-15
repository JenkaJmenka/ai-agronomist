# ADR-073: The KB-11 review notes N1 to N10 are applied in the same pull request (task `KB-11r`)

- Status: Accepted for build (2026-12-15). Eugene's standing rule: every code-review note is applied in the
  same pull request. One fix task, stacked on `agent/KB-11`.
- Date: 2026-12-15
- Deciders: Eugene (all notes in the same PR; one task on `agent/KB-11`; file set `tests/research/kb_eval/`;
  go for the paid run with a ceiling of USD 60, as the goal brief reports it); architect (how each note is
  applied, the tool-schema figure of N4, the amended figures of ADR-072 §6)
- Follows: ADR-072 (the keep-gate A/B run). **Amends ADR-072 §6** (the per-call overhead, the upper bound, the
  two price lines, what the token cap counts) and **adds to ADR-072 §4.3 and §4.5** (when a run stops itself;
  five more meta keys). No threshold of ADR-072 §5, no word of the prompt (§4.4) and no cap value changes.
  ADR-072 carries pointers to this file. The pattern is ADR-067, ADR-070 and ADR-071.
- Tasks: `KB-11r` (qa-engineer). `KB-13` now also depends on `KB-11r`, and three sentences of its steps 4, 6
  and 7 follow the runner's new output (§5). The decision card of `KB-G1` quotes the amended figures.
- **Number.** 072 is the highest ADR in this checkout and no `ADR-073*` exists in it or in a worktree under
  `.claude/worktrees/` (Glob). `origin/main` was not listed (the architect has no shell). Before the commit the
  orchestrator runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-073'`;
  it must print nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run

No shell: no test, no git command and no Python ran. Every statement about behaviour is from reading.

Read on 2026-12-15:

- `docs/review/agent-KB-11.md` (whole file, main checkout).
- In the worktree `.claude/worktrees/KB-11` (the commit was not read; whether it equals the pushed branch was
  not checked): `tests/research/kb_eval/run_ab.py`, `test_run_ab.py`, `retrieval.py`, `cards.py` (whole);
  `test_cards.py:60-150`, `:268-317`; `test_retrieval.py:36-75`, `:160-200`;
  `src/api/services/llm/gateway.py`, `errors.py`, `settings.py`, `providers/anthropic.py` (whole);
  `src/api/services/kb/citations.py:1-135`; `tests/research/product/run_real_data_check.py:58-76`.
  **All `file:line` references of this ADR and of `KB-11r` are of that tree.**
- In the main checkout: ADR-072, ADR-071 (whole), ADR-067 `:1-30`, the tasks `KB-7r` to `KB-13` in
  `.agents/tasks.json`, `.agents/README.md`, `scripts/agents/dispatch.sh` by Grep for `base_ref`.

Not known, and marked where used:

- The size of `AlertCheck.model_json_schema()` as JSON. It was not printed. By reading `citations.py:41-64`
  it is about 1 200 characters. The runner computes it; nothing depends on this guess.
- How many tokens the provider adds on its side when a request carries a tool. From memory it is a few
  hundred; **unverified**. §2 C4 types 600 for it and the pilot measures the real figure.
- Whether a request that the client gave up on (a timeout) is billed. It may be. C3 assumes it can be.
- No row of gate `KB-G1` is in ADR-072 §9 of this checkout. Eugene's go and the ceiling of USD 60 are from
  the goal brief; recording them is task `KB-G1`, not this ADR.

## 1. The notes

| Note | What it says | Disposition |
|---|---|---|
| N1 | `--resume` does not check that it continues the same experiment; the meta is overwritten | **C1** |
| N2 | A corrupt earlier meta is swallowed | **C2** (a refusal, part of C1) |
| N3 | `except Exception` goes on after failures that repeat for every call | **C3** |
| N4 (architect) | The estimate leaves out the tool schema the provider adds | **C4**, and ADR-072 §6 amended (§4) |
| N5 | The seed is read after the paid calls | **C5** |
| N6 | Two set-up errors escape as tracebacks | **C6** |
| N7 | Two tests wait on the gateway's real backoff | **C7** |
| N8 | The same git helper three times | **C8**: one helper inside `kb_eval`; the two copies outside the file set stay (§6 item 1) |
| N9 | Four type-hint remarks | **C9** |
| N10 | `cards.py:102` clamps; `retrieval.py:232` raises `KeyError`; two lines go to stdout | **C10** |
| Test quality, weak spot | The in-repository path test runs only as a dry run | No change asked; the review calls it acceptable. Nothing to apply |

## 2. Decisions

### C1, C2. N1, N2: a run has an identity; `--resume` refuses another one

The identity of a run is nine meta values: `pilot`, `model`, `prompt_version`, `embedder_model_id`, `limits`,
`cards_sha256`, `retrieval_sha256`, `episodes_sha256`, `commit`. The two file hashes are new: the embedder id
and the limits do not change when `kb/` was edited and the retrieval was made again, and the hash does.

- The meta is written **before the first call** (identity, zero new calls) and again when the calls end,
  also when the run stops itself (C3) or is interrupted. So a stopped run always leaves a meta to resume
  against.
- `--resume` with an existing meta: it must be a JSON object that holds all nine keys, each equal to the
  current value. Otherwise exit 2, one line that names the keys that differ (or says that the meta is not
  readable), no call, and the verdict, raw and meta files are left byte for byte as they were.
- `--resume` without a meta: refused when the verdict file or the raw file is not empty (records whose
  experiment is unknown); allowed when both are empty (nothing to continue).
- `started_utc` stays that of the first segment. A new key `segments_started_utc` lists every segment's start.

| Option | For | Against | Choice |
|---|---|---|---|
| Refuse on any difference, the commit included (chosen) | A verdict file can never hold two experiments; the gate of ADR-072 §5 is read once on one experiment | A resume after a code fix is refused. That is intended: a changed runner in the middle of the test part is a question for a person, not a flag | **yes** |
| Warn and go on | Never blocks a person at the terminal | The silent provenance error the note describes becomes a line nobody reads | no |
| A flag that overrides the refusal | An exit for the unforeseen | One more way to mix experiments; a person can still start a new verdict file | no |

### C3. N3: what stops a run

A failed call still writes no record and is made again by `--resume`. New: the run **stops itself**, exit 3,
with one line on stderr that starts `stopped:`, when

1. a call raises something that is not an `LlmError` (a programming error, a missing package). The line names
   the class and the file and line of the innermost frame, never the exception's text;
2. a call raises `LlmConfigError` or `LlmDisabled`, or `LlmHttpError` with status 401 or 403. None of these
   heals between two calls;
3. `MAX_CONSECUTIVE_FAILED = 3` calls in a row failed, whatever the kind. A written record (reason `schema`
   included) sets the count back to zero.

`EgressViolation` during the run stays exit 2, as today. Exit 1 keeps its meaning (some calls failed, the run
reached its end). Exit 3 is new so that a person can tell "stopped early, records kept" from "refused".

| Option | For | Against | Choice |
|---|---|---|---|
| Stop at once on what cannot heal; stop after 3 failures in a row for the rest (chosen) | A bad key ends after one request, not 190. A provider outage ends after at most 9 requests (3 calls x 3 attempts) and, with timeouts of 120 s, after about 18 minutes instead of many hours of requests that may be billed | A short outage stops a run that would have recovered; the person resumes. 3 is typed, nothing was measured | **yes** |
| Catch `LlmError` only and let the rest be a traceback | Smallest | A traceback exits 1, the same code as "run again with --resume", and prints the exception text | no |
| Stop on the first failed call | Simplest rule | One timeout in 190 calls is ordinary and would stop every run | no |
| Count only non-retryable failures (the review's wording) | Closest to the note | Repeated timeouts are the one failure that can cost money, and they are retryable | no |

Limit, stated: the gateway retries a transient failure twice, so a call can send its input three times. The
token cap of ADR-072 §6 counts each planned call once. With rule 3 the uncounted part is at most 9 requests
per stop.

### C4. N4: the estimate counts the tool schema, and the cap reads that figure

Read in `providers/anthropic.py:46-58`: every call sends, beyond the system prompt and the card, the tool
instruction (162 characters by count), a tool with a description (77 characters) and
`AlertCheck.model_json_schema()` as its input schema. The provider adds its own text for tool use on top;
its size is not known here.

Per call the runner adds `ceil(len(json.dumps(AlertCheck.model_json_schema())) / CHARS_PER_TOKEN) +
TOOL_OVERHEAD_TOKENS`, with `TOOL_OVERHEAD_TOKENS = 600`: about 60 for the instruction, the tool name and
the description, and the rest for the provider's own tool text. **600 is typed, not measured.**

- The estimate keeps `est_input_tokens` (prompt and card, as KB-11 defined it) and gains `tool_overhead_tokens`
  and `est_billed_input_tokens`, their sum. **`MAX_EST_INPUT_TOKENS` is compared with the billed figure.**
  The cap's value stays 2 000 000, so the bill the cap allows does not grow.
- The dry run prints the overhead and the billed figure per arm and in total.
- The real figure is measured at no extra cost: the run meta gains `estimate`, and every live run
  prints per arm the measured input tokens beside the billed estimate of the same recorded calls. `KB-13`
  reads this after the pilot and scales the cost of step 4 by the ratio before step 7 (§5). This also
  catches a tokenizer that needs fewer than 4 characters per token, which no typed constant can.

| Option | For | Against | Choice |
|---|---|---|---|
| Computed schema size plus a typed constant, in the capped figure, and measured against the pilot (chosen) | The cap means the bill again; a change of `AlertCheck` moves the estimate by itself; the unknown part is measured before the large run | One typed number (600) | **yes** |
| State the gap in the dry-run output only | No constant | The hard cap would still pass a plan that bills about 5 % more | no |
| Import the provider's `_TOOL_INSTRUCTION` and build the exact request text | No typed share for the instruction | A research tool bound to a private name of `src/`; the provider's own tool text stays unknown anyway | no |

### C5. N5: the seed is checked with the inputs

When `--m5-sheet` is given, `load_inputs` refuses (exit 2) an episode file whose `seed` is missing or is not
an integer (a boolean is not an integer). The sheet is built with that checked value.

### C6. N6: set-up errors are one-line refusals

A `ValueError` from `LlmSettings.from_env()` and an `LlmConfigError` from building `LlmGateway` become
`Refused` (exit 2, one line, no traceback). The lines name the kind of variable (`LLM_*` number,
`LLM_PROVIDER`), never a value.

### C7. N7: `main` takes a `sleep`

`main(argv, *, provider=None, sleep=None)`. A given `sleep` is handed to `LlmGateway`; without one the
gateway keeps its own. The tests pass a function that records the pause and does not wait.

### C8. N8: one git helper inside `kb_eval`

New module `tests/research/kb_eval/gitinfo.py` with `git(*args) -> str | None` and
`run_state() -> tuple[str | None, bool | None]` (commit, tracked changes). `run_ab.py`, `retrieval.py` and
`cards.py` use it; their own copies and the `subprocess` imports of the first two go.

- `cards.py:205-206` used `real1._git`, which returns an empty string when git fails, so the card meta said
  `tracked_changes_at_run: false` for "unknown". It now says `null`, like the other two files.
- **Not applied:** `tests/research/product/run_real_data_check.py:66` and
  `tests/research/f2_mapping/run_eval.py:66` keep their copies. Both are outside the file set of this pull
  request (goal brief), and the review itself calls that move a later task (§6 item 1).

### C9. N9: type hints

`judge` returns `tuple[str, str | None, list[dict[str, Any]]]`; `m5_claims` returns
`list[tuple[str, int, Claim]]`; `async_sessionmaker[AsyncSession]` in `cards.py`; every helper and fixture
(every function whose name does not start with `test_`) of the three test files has annotated parameters and
a return annotation.

### C10. N10: the three smaller points

- `cards.py`: an episode whose end is before its onset is `Blocked` (exit 3) in `load_episodes`, named by its
  id, before any upload. `alert_row` no longer clamps. An end equal to the onset stays allowed.
- `retrieval.py`: an episode file without `source.path` and no `--recheck` gives
  `error: ... pass --recheck FILE`, exit 2, nothing written.
- `run_ab.py`: the two stdout lines (`calls failed`, the pilot share) stay on stdout, as the review asks; the
  tests pin them. The module docstring now says which lines are results (stdout) and which are messages
  (stderr).

## 3. What changes for the person who runs `KB-13`

| Exit | Meaning | What to do |
|---|---|---|
| 0 | Every planned call has a record | Go on |
| 1 | The run reached its end; some calls failed | `--resume`, as before |
| 2 | Refused: nothing was called, or the egress guard stopped the run | Stop and report the line |
| 3 (new) | The run stopped itself; the records so far are kept | Read the `stopped:` line. Timeouts, HTTP 429 or 5xx: wait, then `--resume` (it counts as one of the three resumes). Anything else: stop and report |

## 4. ADR-072 §6 as amended (done with this ADR, not a task)

| Figure | Before | Now | Basis |
|---|---|---|---|
| System prompt, per call | about 1 000 together with the schema | about 400 | the text of §4.4 with a tail is at most about 1 500 characters (by reading, not counted by a program) |
| Tool schema and tool text, per call | not counted separately | about 900 | about 300 for the schema (by reading) plus the 600 of C4 |
| Upper bound, input, step 7 | 1.92 million | 95 x 5 300 + 95 x 15 500 = **1.98 million** | arithmetic |
| Step 7 at USD 5 / 25 | about USD 19 | 9.9 + 9.7 = about USD 20 | arithmetic, price unverified |
| Step 7 at USD 15 / 75 | about USD 58 | 29.6 + 29.2 = about USD 59 | arithmetic, price unverified |
| With the pilot | about USD 21 and 62 | about USD 21 and 63 (62.5) | 12 more calls on 190 |
| The token cap | 2.0 million, compared with prompt and card | 2.0 million, compared with the billed estimate | C4 |

The upper bound is now 1 % below the cap. That is by design of the bound (18 chunks of the largest allowed
size per `kb` call; real chunks are shorter), and a plan above the cap is refused in the free step 4. The
ceiling of USD 60 is not changed by this ADR. At the higher of the two unverified prices the run with its
pilot was already above it before this amendment (62) and is now 63; the price Eugene read decides, and
`KB-13` step 4 compares its own product with the ceiling.

## 5. The task

`KB-11r`: qa-engineer, `base_ref: agent/KB-11`, `depends_on: ["KB-11"]`. Eight paths, all under
`tests/research/kb_eval/` (qa-engineer's row `tests/`): `run_ab.py`, `test_run_ab.py`, `retrieval.py`,
`test_retrieval.py`, `cards.py`, `test_cards.py` and the new `gitinfo.py`, `test_gitinfo.py`. Nothing under
`src/`. One task, not two: the notes on the KB-9 and KB-10 files are a few lines each and share the new
helper with the runner. The orchestrator does not merge `agent/KB-11r` into `agent/KB-11` before the verifier
PASS (lessons.md, T3).

`KB-13` (still `todo`) is changed by the architect in the same pass: it depends on `KB-11r`; step 4 uses the
billed estimate; step 6 scales the cost by the pilot's measured figure; step 7 names exit 3.

## 6. Consequences and open points

- The pull request of `KB-9` to `KB-11` gains: one small module, a stricter `--resume`, a run that stops on
  repeated failures, a cap that counts the tool schema, five meta keys (`retrieval_sha256`, `episodes_sha256`,
  `segments_started_utc`, `estimate`, `stopped`), one new exit code, new tests. No change to the prompt, the
  plan, the answer checks, the record shape or the M5 draw.
- The paid run is still one read of the test part (ADR-072 §5).

Open, for people (none is a task):

1. **N8 is applied in part.** Two copies of the git helper stay outside `tests/research/kb_eval/`. Moving
   them is one small qa task if Eugene wants it.
2. `MAX_CONSECUTIVE_FAILED = 3` and `TOOL_OVERHEAD_TOKENS = 600` are typed. The pilot shows whether 600 is
   near; if the pilot's measured input is far above the estimate, `KB-13` stops before step 7 by its own
   cost rule.
3. Eugene's go was given on the figures of ADR-072 §6 before this amendment (1.92 million, USD 19 and 58).
   The amended figures are about 3 % higher. The orchestrator tells him when it records gate `KB-G1`.
4. Whether the fix branch needs a second review pass is the orchestrator's and Eugene's call.
