# ADR-076: After the third pilot of the KB keep-gate run: the runner asks once more, with the identical request, when an answer is lost to `schema` below the answer cap; first-try and final form losses are counted per arm; a retry budget and a cap with retries keep the ceiling; a fourth pilot runs before the main run (task `KB-11u`, `KB-13` amended)

- Status: Accepted for build (2026-12-16). No paid call is made by this ADR or by `KB-11u`. The fourth pilot
  and the run are made by `KB-13`, on reviewed code on main. Amended 2026-12-16 (§11): two existing tests
  may change after the worker's block, `form_retry` has eight keys, and review notes F3 to F7 of
  `KB-11u` are applied in the same task; no decision D1 to D9, cap or threshold changed. Amended again
  2026-12-16 (§12): the second review's notes N1 and N2 go into the same PR through `KB-11v` (one test).
- Date: 2026-12-16
- Deciders: Eugene (decision card, 2026-12-16 07:43 UTC: "Retry once in the runner"; no product change, no
  strict tool mode now; one retry, identical request, the same rule in both arms; K6 and the pilot rule read
  on the final result, the first-try share reported next to it; the retry's tokens count in the caps; the
  ceiling of USD 60 and the thresholds of ADR-072 §5 do not change; a fourth pilot on the same 6
  development episodes with the same pass rule); architect (what exactly triggers a retry, what happens
  when the retry itself fails, where the counts are written, the retry budget, the new cap, the task)
- Follows: ADR-072 (the keep-gate A/B run), ADR-074 (first pilot), ADR-075 (second pilot).
  **Amends ADR-072 §4.3** (answer checks: one retry), **§4.6** (fourth pilot) and **§6** (cost and caps);
  **ADR-074 §2.1** and **ADR-075 §2.1 C3** (the option "ask again when an answer fails the schema",
  refused there, is now taken, for `schema` only). **ADR-072 §5 is not changed: no threshold, no
  condition, no order of the reading.** ADR-072, ADR-074 and ADR-075 carry pointers to this file.
- Tasks: `KB-11u` (qa-engineer, new, on `origin/main`). `KB-13` (still `todo`) is amended: it depends on
  `KB-11u`, runs the fourth pilot, uses the new caps and reports first-try and final form losses.
- **Number.** 075 is the highest ADR in this checkout and no `ADR-076*` exists in it or in a worktree
  (Glob over the repository). `origin/main` was not listed (the architect has no shell). Before the commit
  the orchestrator runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep
  'ADR-076'`; it must print nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run, what is not known

No shell: no test, no git command and no Python ran, and the architect made no commit (§9).

Read on 2026-12-16 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`,
`README.md`, `progress.md` (it holds 7 entries, all of 2026-12-08); ADR-074 and ADR-075 (whole), ADR-072
header, §4.3, §4.6 and §6; the tasks `KB-11s`, `KB-11t`, `KB-12`, `KB-G1` and `KB-13` in
`.agents/tasks.json`; `tests/research/kb_eval/run_ab.py` (`:1-230`, `:299-488`, `:598-1282`, and its
list of functions and constants by Grep); `test_run_ab.py` `:240-350`, `:1060-1246`, `:1466-1565`,
`:1660-1731`, `:2015-2214` and a Grep for call counts and raw-line assertions;
`src/api/services/llm/gateway.py`, `errors.py`, `providers/anthropic.py` (whole), `types.py:255-294`.
**All `file:line` references of this ADR and of `KB-11u` are of that tree** (the code of `KB-11t` is in
it: `_rejected_by_validation` at `run_ab.py:653-663`).

**From the goal brief, not seen by the architect** (no pilot file, no raw answer, no episode and no
verdict was read; the pilot files are on Eugene's Mac):

| Measured in the third pilot (the same 6 development episodes, 12 calls) | Value |
|---|---|
| Test episodes read | none |
| Arm `no_kb`, answers lost to form | 0 of 6; the ADR-075 drop rule removed 18 extra keys in 5 answers |
| Arm `kb`, answers lost to form | 2 of 6, reason `schema`: `claims` written as one text string with broken JSON inside, so `checks` is missing; **not** a cut-off at the cap |
| The same request in the second pilot, arm `kb` | 0 of 6 lost. The fault comes and goes |
| Cost of the third pilot | **not in the brief**; §6 uses the bound of 1.8 |

Not known:

- **How often the fault comes in 190 calls.** Two pilots of the same request give 0 of 6 and 2 of 6 in arm
  `kb`. Pooled: 2 of 12. §6 uses both rates for the expectation, and the bound does not depend on them.
- Whether a second draw of such an answer is well-formed. The fourth pilot shows it on at most 12 calls.
- Whether `KB-11t` is merged into `origin/main` (the main checkout holds its code; `dispatch.sh` checks).

**How the brief was read, where it leaves a choice:**

- "Rejected by the form check (schema ...)" is read as: the reading of the first answer ends with the
  reason `schema`. The three citation reasons that K6 also counts are not retried (D2).
- "Not ... cap errors, which keep their existing rules" is read as: an answer whose output reached
  `MAX_OUTPUT_TOKENS` is not retried; it stays `schema` and is counted at the cap as today (D2). The hard
  caps checked before the first call are not errors of a call and are covered by §6.
- "The verdict file and meta record per arm": the verdict file holds one record per call with the eight
  keys of `score.RECORD_KEYS`, which `score.py` and `gate.py` read; it cannot hold a per-arm figure. So the
  per-arm counts go to the run meta (committed by `KB-13`) and to stderr, and the raw file says per call
  which attempt the record is (D5). The verdict file holds the final answer of every call.

## 1. Why the third pilot failed, by reading

The provider asks for one tool call with `tool_choice` `auto` (`providers/anthropic.py:46-60`); nothing on
the provider's side enforces the schema. An answer whose `claims` is a string is not an `AlertCheck`; the
gateway raises `LlmSchemaError` with the validation message (`gateway.py:119-134`); the drop rule of
ADR-075 finds no unknown key under `checks` (there is no `checks`), so the record is `cannot_tell` with
reason `schema` (`run_ab.py:724-734`). Its output was below the cap (the brief), so it is a malformed
answer, not a cut-off one.

The same request gave six well-formed `kb` answers in the second pilot. The fault is a draw of the model,
not a property of the request: a third prompt wording would aim at a cause nobody has seen twice.

## 2. Decision

| # | Decision |
|---|---|
| D1 | **One retry per call, inside the runner, with the identical request object.** Nothing under `src/` changes; no strict tool mode; no prompt change. §3 |
| D2 | **Trigger: the reading of the first answer ends with reason `schema`, and its output is below `MAX_OUTPUT_TOKENS`.** Both origins of `schema` (tool input that fails validation after the drop rule, and text outside the tool). Not: `uncited_claim`, `unknown_citation`, `unknown_evidence_ref`, `no_claim`; not a failed call; not an answer at the cap. One arm-blind function decides. §3.1 |
| D3 | **The retry's answer is read by the same rules and is final, whatever it is.** There is never a third request for that call. When the retry raises an error other than `schema`, the first answer is stored and the retry counts as used. §3.2 |
| D4 | **The retry never sees the first answer.** The second request is the same `LlmRequest` object: same system prompt, same card bytes, same tool schema, cap and timeout. No temperature or seed is sent today (`providers/anthropic.py:53-61`), and none is added. §3.3 |
| D5 | **Counted per arm, from the files, in the meta and on stderr:** first-try form losses, retries used, retries that failed, answers not retried for the budget, final form losses, and the tokens of the replaced first answers. The raw file keeps both answers. §4 |
| D6 | **K6, the gate and the pilot pass rule read the final records** (no code change in `pilot_form_check`, `gate.py`, `score.py`); the first-try figures are reported next to them by `KB-13`. §5 |
| D7 | **A retry budget `MAX_FORM_RETRIES = 95` per run and a new cap `MAX_EST_INPUT_TOKENS_WITH_RETRIES = 5 800 000`**, so that the worst case stays under the ceiling of USD 60. §6 |
| D8 | **A fourth pilot**, the same 6 development episodes, the same pass rule on the final records, then the main run. §7 |
| D9 | **ADR-072 §5, the prompt, `PROMPT_VERSION`, the tool schema, `MAX_OUTPUT_TOKENS`, the timeout, `MAX_CALLS`, `MAX_EST_INPUT_TOKENS` and the ADR-075 reading do not change.** |

### 2.1 The options for the trigger

| Option | For | Against | Choice |
|---|---|---|---|
| **Reason `schema`, output below the cap (chosen)** | Exactly the fault the pilot showed; a pure shape failure that says nothing about the KB; both origins of `schema` alike | A text-only answer (no tool call) is retried too; that is also a shape failure, so it is included on purpose | **yes** |
| Every reason of `FORM_REASONS` | Matches K6's definition | `uncited_claim`, `unknown_citation` and `unknown_evidence_ref` judge what the model cited. They are the citation discipline the run measures (M3, ADR-066 §10); a second draw on them gives the arm that fails them more (arm `kb` for `uncited_claim`) a second chance at the very thing under test. None was seen in three pilots (by the briefs) | no |
| `schema` also at the cap | One rule | The brief keeps cap errors under their rule. An identical request that was cut at 4096 tokens will most likely be cut again: up to 8192 output tokens for nothing. The count at the cap stays a clean signal for "the cap is too small" | no |
| Retry also a failed call (timeout, HTTP) | — | The gateway already retries those twice (`gateway.py:95-106`) and `--resume` makes them again (ADR-073 C3); the brief keeps their rules | no |

### 2.2 The options for a retry that fails

| Option | For | Against | Choice |
|---|---|---|---|
| **Store the first answer (`schema`), count the retry as used, report it (chosen)** | "Once" stays once: the call never gets a third draw. The first answer exists and was paid. The run goes on | The call loses its second chance through the network, not the model | **yes** |
| The call fails as a whole (no record, `--resume` makes it again) | The literal rule of a failed call | `--resume` then makes a fresh first try with its own retry: up to four draws for one call, and the first answer is thrown away unrecorded | no |

For a fatal cause on the retry (HTTP 401 or 403, `LlmConfigError`, `LlmDisabled`) the first answer's
record is written first, then the run stops itself as today (ADR-073 C3). An `EgressViolation` or an
error that is not an `LlmError` on the retry: the record first, then today's handling. The identical
request passed the guard a moment before, so an egress violation on the retry is not expected.

## 3. The rule (D1 to D4)

### 3.1 When

One pure function `wants_form_retry(reason, output_tokens) -> bool` in `run_ab.py`: True exactly when
`reason == 'schema'` and `output_tokens` is not an integer at or above `MAX_OUTPUT_TOKENS` (an unknown
count, `None`, is below; the test of "at the cap" is that of `_print_pilot_check`, `run_ab.py:1012-1018`).
It has no other parameter: it knows no arm, no episode, no answer text.

The first answer is read completely before the function is asked: the ADR-075 drop rule, the origin rule
of ADR-075 §10.1 and `judge` (`run_ab.py:724-763`). An answer that the drop rule rescues is not retried.

### 3.2 How

- Directly after the first answer of a call, before the next planned call, the runner sends the same
  `req` once more through the same gateway. The gateway's own retries for timeouts, connection errors,
  429 and 5xx apply to the second request as to the first; they are not form retries.
- The second answer is read by the same rules (drop rule, origin rule, `judge`). Its verdict, reason,
  cited list and tokens make the record. A second `schema` is final.
- A second `schema` answer that is text outside the tool prints today's line `not a validated tool
  answer: ...; stored as schema`. **That line is printed once per call, for the answer that is stored.**
  A first text-only answer that is replaced by a retry prints nothing; it is counted in `first_try_lost`.
- **The budget.** The runner counts the retries of the run: those recorded in the files at the start of
  the segment (§4) plus those made in the segment. When the count has reached `MAX_FORM_RETRIES`, a call
  that `wants_form_retry` is stored without a retry, its raw line says so, and stderr prints once per
  segment `form retries: the budget of <R> is used up; a later answer lost to schema is stored without a
  retry`. The run goes on.
  **Why not stop the run instead:** step 7 reads the test part once; a stop would spend it. And the budget
  is reached only when at least half of the 190 calls failed the schema at the first try, which the
  first-try counts show beside the reading (§5).

### 3.3 No leak, no change of the draw

- The second request is the object of the first (`LlmRequest` is a frozen dataclass,
  `types.py:261-271`); the gateway fills `payload_json` from the same card on every call
  (`gateway.py:80-92`). Nothing of the first answer is put into any request.
- The gateway and the provider keep no conversation; each call is one user message (`anthropic.py:57`).
- No temperature, no seed and no other sampling setting is sent (`anthropic.py:53-61`), before or after.
  The seed of the M5 draw does not change.
- `KB-11u` tests this with a fake provider that records each request: the two requests of a retried call
  are equal, and a marker written only in the first answer is in no request.

## 4. What is written (D5)

### 4.1 The verdict record

Unchanged: the eight keys of `score.RECORD_KEYS`, for the **final** answer, with **its** tokens. So
`_print_measured` (the measured factor of ADR-074 §3), the count at the cap, `score.py`, `gate.py` and the
M5 draw read one answer per call as before.

### 4.2 The raw file (`--raw-out`, outside the repository)

All lines of one call are written together, before its verdict line, in this order:

| Case | Lines (keys in this order) |
|---|---|
| No retry wanted | one line `episode_id, arm, run, raw_text` (today's shape, unchanged) |
| Retry wanted, budget used up | one line `episode_id, arm, run, raw_text, retry_skipped` with `retry_skipped = 'budget'` |
| Retried, the retry answered | `episode_id, arm, run, raw_text, attempt` with `attempt = 1` and the first text; then `episode_id, arm, run, raw_text, attempt, first_try_input_tokens, first_try_output_tokens` with `attempt = 2`, the second text and the first answer's tokens |
| Retried, the retry failed | one line `episode_id, arm, run, raw_text, attempt, retry_failed` with `attempt = 1`, the first text and the failure kind of `_failure_kind` (class name, HTTP status; never the exception's text) |

The last line of a key is always the stored answer, so `_dropped_summary` (`run_ab.py:853-889`) and
`m5_claims` (`:910-930`), which take the last line per key, read the final answer with no change. A
strict reading without the retry can be rebuilt from the files: every key whose last line has `attempt`
was `cannot_tell` / `schema` at the first try.

### 4.3 The meta and stderr

Two new meta keys, after `dropped_check_keys`, in the first and in every later write:

- `form_retry_rule`: `'retry-once-on-schema.1'` (the constant `FORM_RETRY_RULE`; not an identity key: the
  commit is one, as for `answer_reading`, ADR-075 §4).
- `form_retry`: per arm of `ARMS`, over the planned records of that arm (`_planned_records`) and the
  last raw line of each record's key with a string `raw_text`:

| Key | Meaning |
|---|---|
| `records` | planned records of the arm |
| `retries` | records whose last raw line has `attempt` 2, or `attempt` 1 with `retry_failed` |
| `retry_failed` | records whose last raw line has `retry_failed` |
| `budget_skipped` | records whose last raw line has `retry_skipped` |
| `final_lost` | records with a reason of `FORM_REASONS` (the figure of `_form_counts` and of K6) |
| `first_try_lost` | `retries` plus the records that were not retried and have a reason of `FORM_REASONS` |
| `first_try_input_tokens`, `first_try_output_tokens` | sums over the lines with `attempt` 2 of the first answer's tokens (a value that is not an integer counts 0): the tokens billed beyond the records |

Exactly these **eight** integer keys per arm (amended in §11: an earlier text of task `KB-11u` said
"nine"). The two new meta keys are the last two keys of the meta, so its last five keys are `stopped`,
`answer_reading`, `dropped_check_keys`, `form_retry_rule`, `form_retry` (§11).

Computed from the files at each write, as ADR-075 §3.3 does, so that a `--resume` covers every segment.
The billed tokens of an arm are `tokens[arm]` plus these two figures. A retry that failed, and a request
cut off by a kill, have no tokens on file: not counted, like a repeated request after a timeout (ADR-073
C3).

**Stderr**, every live run, pilot and stopped runs included, directly after the two `dropped keys` lines,
one line per arm: `form retry arm <arm>: first try lost <f> of <n>, retries <r> (failed <x>, not made for
the budget <b>), final lost <l> of <n>; first-try tokens input <i>, output <o>`. For a retry that failed:
`form retry failed: <episode_id> arm <arm> run <n>: <kind>; the first answer is stored`.
**Stdout does not change in any mode except the dry run** (§6.3): its lines are results that existing
tests compare line by line, and the pilot's five lines already read the final records.

| Option for the first-try figure | For | Against | Choice |
|---|---|---|---|
| Meta and stderr, from the files (chosen) | Committed with the run; survives a resume; the precedent of ADR-075 | The pilot's stdout shows only the final share; the person copies the stderr lines too (`KB-13` says so) | **yes** |
| Two more `pilot` lines on stdout | Beside the PASS word | Changes the five pilot lines that four tests count; stdout of a pilot is otherwise unchanged since ADR-074 | no |
| A ninth key in the verdict record | Per call | `score.py` reads eight keys; a scorer change after three pilots | no |

## 5. How the reading stays fair (D6)

- **One rule for both arms**, decided by a function without an arm parameter; the request is identical;
  the second answer is read by the unchanged rules.
- **K6, R1 to R3, K1 to K5 and the pilot rule read the final records**, as Eugene decided. Nothing in
  `gate.py`, `score.py`, `pilot_form_check` or `_form_counts` changes.
- **This rule can lean toward keep.** Unlike the ADR-075 tolerance, which gave arm `no_kb` its answers
  back, the retry gives answers back to the arm that fails the schema more. In the third pilot that was arm
  `kb` (2 of 6, arm `no_kb` 0). Fewer lost `kb` answers lower K6's share and can add recognised false
  alarms to arm `kb` (R1, K2). Therefore:
  1. the first-try share of arm `kb` (`first_try_lost / records`) is reported beside K6 on the final
     records, every time K6 is reported, and is never left out (`KB-13`);
  2. the strict reading can be rebuilt from the raw file (§4.2);
  3. it is a limit of the reading (§8 item 1).
- The retry was decided from the count of a pilot on 6 development episodes; no answer and no test episode
  was read to decide it.

## 6. Cost and caps (D7; ADR-072 §6 as amended by ADR-074 §3)

Prices: USD 4 / 20 per million tokens, the row of ADR-072 §9, still not read in the console.

### 6.1 Why a budget is needed

Every call retried (2× calls) at the caps of ADR-074 gives 2 × 30.4 = **USD 60.8 for the main run alone**,
above the ceiling before any pilot is counted. So the number of retries in a run is capped:
`MAX_FORM_RETRIES = 95`, half of the 190 planned calls. A pilot (12 calls) can retry every call: its worst
case is 2× its calls, as the brief asks.

| Option | For | Against | Choice |
|---|---|---|---|
| **Budget 95, then no more retries; the run goes on (chosen)** | The worst case fits under USD 60 with margin; the run is never stopped by it, so the one read of the test part is not spent | After the budget, later calls get no retry. Reached only when at least 95 of 190 first answers fail the schema; `budget_skipped` per arm shows it | **yes** |
| Budget of one fifth (38), K6's fraction | Tighter bound | Ties a cost cap to a threshold of §5; more likely to be reached, so more likely to treat calls unequally by their place in the plan | no |
| No budget, double every cap | The brief's literal "2x" | USD 60.8 for step 7 alone: the ceiling is broken | no |
| Budget reached: the run stops itself | No unequal tail | Spends the one read of the test part | no |

### 6.2 The hard caps, checked before the first call

| Cap | Before (ADR-074) | Now | What it allows at USD 4 / 20 |
|---|---|---|---|
| `MAX_CALLS` (planned calls) | 210 | **210**, unchanged | |
| `MAX_EST_INPUT_TOKENS` on `est_scaled_input_tokens` (one answer per call) | 3 300 000 | **3 300 000**, unchanged | |
| `MAX_FORM_RETRIES` (new; retries per run, all segments) | — | **95** | |
| `MAX_EST_INPUT_TOKENS_WITH_RETRIES` (new) on the scaled estimate of the plan **plus** the scaled estimates of its `min(95, calls)` largest calls | — | **5 800 000** | at most USD 23.20 of input |
| Output, from the constants | 210 × 4 096 = 860 160 | **(210 + 95) × 4 096 = 1 249 280** | at most USD 24.99 of output |
| `MAX_OUTPUT_TOKENS` per answer | 4 096 | **4 096**, unchanged | |

**The design bound of step 7 with retries** (ADR-074 §3: 3.26 million scaled input tokens; every retry a
`kb` call of 15 700 estimate units, 25 434 at the factor 1.62; every answer at the cap):

| Part | Tokens | USD at 4 / 20 |
|---|---|---|
| Input, 190 calls | 3 262 680 | 13.05 |
| Input, 95 retries | 95 × 25 434 = 2 416 230 | 9.66 |
| Output, 285 answers | 285 × 4 096 = 1 167 360 | 23.35 |
| **Step 7, design bound** | | **about USD 46.1** |
| **Step 7, the most the caps allow** | 5.8 million in, 1.25 million out | **23.20 + 24.99 = about USD 48.2** |

5 800 000 is 2.1 % above the design bound of 5.68 million, as the cap of ADR-074 was 1.1 % above its own.
A plan above it is refused in the free step 4, before any paid call.

### 6.3 What the dry run prints

One more stdout line after the `caps:` line: `form retries: at most <r> of at most <R>; with them,
estimated input tokens at the measured factor <s> of at most <C>, output at most <o> tokens`, with
`r = min(MAX_FORM_RETRIES, calls)`, `s` = the plan's `est_scaled_input_tokens` plus the sum of the `r`
largest `est_scaled_input_tokens` of single planned calls (each call through `estimate` alone), `C =
MAX_EST_INPUT_TOKENS_WITH_RETRIES`, `o = (calls + r) × MAX_OUTPUT_TOKENS`. `KB-13` step 4 multiplies `s`
and `o` by the two prices. The meta's `estimate` is not changed (one existing test compares it whole).

### 6.4 The sum

| Part | USD | Basis |
|---|---|---|
| Spent: first and second pilot | 0.77 + 0.80 = 1.57 | the briefs' figures |
| Spent: third pilot | **at most 1.8**; not in the brief | the bound of ADR-074 §3; `KB-13` reports its meta tokens times the price |
| Fourth pilot | expected about 0.8 to 1.1; **at most 3.6** | 12 calls and at most 12 retries: 2 × the bound of 1.8 |
| Main run, expected | **about 24 to 26** | the brief's 21.5 without retries, plus about 16 retries (`kb` rate 2 of 12, pooled over pilots 2 and 3) to 32 (rate 2 of 6, pilot 3) at about USD 0.15 each (a `kb` call's input plus an answer at the cap). Matches the brief's "at most about USD 25" as an expectation, not as a bound |
| Main run, the most the caps allow | 48.2 | §6.2 |
| **Sum, at most** | **1.57 + 1.8 + 3.6 + 48.2 = about USD 55.2** | arithmetic |

**The ceiling stays USD 60.** The caps reach it at about 1.09 times the row's price. The console price is
still read by Eugene before step 7, and `KB-13` stops when the product at that price is above the ceiling.

## 7. D8: the fourth pilot

- `--pilot` on the commit that holds `KB-11u`: the same 6 development episodes; `KB-13` compares the ids
  with the three earlier pilot files. 12 planned calls, at most 12 retries, new files `pilot4*`.
- **The pass rule of ADR-074 §4, unchanged, read on the final records:** every one of the 12 planned
  calls has a record, and at most 1 of the 6 records of each arm is lost to form. The runner prints
  `pilot form check: PASS` or `FAIL` as today.
- The person writes down the two `form retry arm` lines beside the PASS/FAIL line and the `dropped keys`
  lines.
- **After a pass:** Eugene is told, before step 7, per arm the first-try losses, the retries, the final
  losses and the dropped keys, then the console price, then step 7.
- **After a fail:** stop before step 7 and report the same figures. A fifth pilot is a new architect pass.
- A form check only: its verdicts are not scored and change nothing. No test episode is read.

## 8. Limits added

1. **The retry can favour the arm that fails the schema more** (§5). By the third pilot that is arm `kb`.
   The first-try share is therefore reported beside every K6 figure, and the strict reading can be
   rebuilt from the raw file.
2. A retried answer is a second draw for that card. Where malformed answers come with hard cards, the
   stored answer of a hard card is the model's second try. Both arms are treated alike.
3. The product does not retry. Like the ADR-075 tolerance, the run measures the answer contract with one
   retry. Before F1 or F2 use of the KB the product needs its own answer (a retry in the product, or a
   strict tool mode, which Eugene set aside for now); the main run's `form_retry` counts are the figure to
   decide it on (§10 item 1).
4. A retry that failed through the network, and a retry cut off by a kill, are not in the token sums.
5. This is the fourth run on the same 6 development episodes, used for form only.
6. **The budget can under-count after a kill** (review note F5 of `KB-11u`, §11). `_form_retry_summary`
   counts only keys with a verdict record. A process killed after a retried call's raw lines and before
   its verdict line paid a retry that the next `--resume` does not count toward `MAX_FORM_RETRIES`: at
   most one uncounted retry per kill, so the spend can pass the bound of §6.2 by about one retry (about
   USD 0.15 at 4 / 20, §6.4) per kill. Accepted, like the tokens of a cut-off request (§4.3): a kill is
   not part of the procedure of `KB-13`, and the margin to the ceiling (§6.4) covers several.

## 9. The tasks

`KB-11u`: qa-engineer, on `origin/main`, depends on `KB-11t`, `files_scope`
`tests/research/kb_eval/run_ab.py` and `tests/research/kb_eval/test_run_ab.py` (qa-engineer's row
`tests/`). No paid call: every `LlmGateway` in a test gets a fake provider, or the real
`AnthropicProvider` with a fake client.

**Existing tests that change, by reading** (a schema answer below the cap now makes a second request, or
the dry run prints one more line): `test_dry_run_prints_the_billed_estimate` (`test_run_ab.py:1187-1211`,
the new line), `test_normal_run_prints_no_pilot_line` (`:1551`, 24 requests), `test_a_record_resets_the_failure_count`
with `not json` (`:1139-1157`, its responder counts requests), `test_text_only_answer_is_schema_with_or_without_an_unknown_check_key`
(`:2107`, 18 requests) and `test_only_the_gateways_validation_failure_gets_the_drop_rule` (`:2201`, the
raw lines of a retried call). The task names exactly what may change in each; any other existing test
that fails stops the worker. **Amended in §11:** two more existing tests may change, each in one
assertion: `test_strict_answers_report_zero_dropped_keys` (the meta's last keys) and
`test_unparsable_answer_is_schema_with_its_tokens` (the raw lines of T2).

`KB-13` (still `todo`, `attempts` 0), amended: it depends on `KB-11u`; step 0 checks the retry is on main;
step 4 uses the new dry-run line and the new sum; step 6 is the fourth pilot (`pilot4*`); the report and
one acceptance line carry `form_retry_rule` and `form_retry`, and K6 is reported with the first-try share
beside it.

**Not done by the architect:** the commit with the trailer `agent-role: architect` (no shell in this
session). The orchestrator commits `docs/architecture/ADR-072*`, `ADR-074*`, `ADR-075*`, `ADR-076*` and
`.agents/tasks.json` with that trailer.

## 10. Open, for people (none is a task)

1. **The product finding.** The agronomist's model, asked through a tool with `tool_choice` `auto`,
   sometimes writes `claims` as a string (2 of 6, then 0 of 6, on the same request). A product answer
   would be lost each time. A retry in the product or a strict tool mode is for the architect and
   backend-engineer after the gate reading, with the main run's `form_retry` counts in hand.
2. The go of gate `KB-G1` was given on about USD 16 to 17; the sum is now at most about USD 55.2 under
   the same ceiling (ADR-075 §9 item 2 said 33.8). The architect wrote no gate row.
3. The cost of the third pilot is not in the brief; `KB-13` reports it.

## 11. Amendment, 2026-12-16: the worker's block and the review notes of `KB-11u`

**Why.** The first run of `KB-11u` (qa-engineer) built part 1 of the task (WIP commits `dbe4e8d`,
`e365cae` on `agent/KB-11u`) and stopped, as the task told it to, on two existing tests outside the five
it was allowed to change; it wrote none of the seven new tests. The verifier wrote FAIL
(`failure_type` acceptance), and the code-reviewer wrote NEEDS FIXES
(`docs/review/agent-KB-11u.md`: F1 and F2 blocking, the missing tests; F3 to F7 notes). The two failing
tests are the task's own conflicts, not faults of the work: the task asked for something that
contradicts them. Eugene's rule: every review note is applied in the same PR, so F3 to F7 go into the
same task.

Read for this amendment: the worker's and the verifier's done files, the review, `test_run_ab.py`
`:334-341`, `:640-670`, `:1136-1165`, `:2005-2044` and `run_ab.py` `:255-460`, `:770-960` in the
`KB-11u` worktree. No test and no git command was run.

| # | Decision | Trade-off |
|---|---|---|
| A1 | `test_strict_answers_report_zero_dropped_keys` may change in one assertion (`:2029`): the meta's last **five** keys are `stopped`, `answer_reading`, `dropped_check_keys`, `form_retry_rule`, `form_retry`. Its other lines stay. | §4.3 puts the two new keys after `dropped_check_keys`, and a test that pins the meta's tail cannot hold both. The other choice, putting the new keys before `stopped`, breaks the precedent of ADR-075 (new keys at the end) and would change the key order of a committed meta for no reader. The edit extends the assertion; it removes no key from it. |
| A2 | `test_unparsable_answer_is_schema_with_its_tokens` may change in one assertion (`:669`): T2's raw lines are the four lines of §4.2, in plan order (`no_kb` then `kb`, `EXPECTED_PLAN` `:336`), each pair attempt 1 then attempt 2, all with the text `Sorry, no JSON here.`. The record assertions stay: the stored answer is the second one, also `schema` with 50 output tokens. | The answer is `schema` below the cap in both arms, so D2 retries it: two raw lines become four. Checking `arm` and `attempt` as well as the text makes the edited assertion stronger, not weaker. |
| A3 | `form_retry` has **eight** integer keys per arm (§4.3); the task text that said "nine" was wrong. | The list always held eight; the implementation and test (A) hold eight. |
| A4 (F3) | The failed-retry branch computes the raw line's `retry_failed` with `_failure_kind` only for an `LlmError`, and with `type(exc).__name__` for any other exception. `_failure_kind` itself is not changed. | Widening `_failure_kind`'s parameter also works, but touches an existing function the task otherwise leaves alone. Test (D) gains a world where the retry raises a non-`LlmError`. |
| A5 (F4) | **Accepted behaviour change:** since the first answer is read inside `_ask` (one reader for both attempts, §3.2), an exception raised by `judge` or `drop_unknown_check_keys` on the first answer is caught by the call's `except Exception` and the run stops itself with exit 3 and a `stopped: unexpected <Class> at <file:line>` line, with the meta written. On the base it went up uncaught. No code change. The module docstring says so; test (D) pins it; the worker's report names it for the PR description. | Moving the reading out of the `try` again would split the single reader that keeps both attempts alike. A clean stop that writes the meta is better than a traceback, and the exception's text is still never printed. |
| A6 (F5) | The budget can under-count by one retry per kill: limit 6 of §8; the module docstring's retry paragraph says it in one sentence. No code change. | Counting raw lines without a record would count a paid retry, but would also count a call that `--resume` makes again with its own retry, which makes the count depend on where a kill fell. |
| A7 (F6) | `retry_bound` computes the single-call figure once per distinct (`episode_id`, `arm`) of the plan, each through `estimate` on inputs that hold only that call's pack (`dataclasses.replace`), so a pack is serialised a bounded number of times and not once per call times every pack. Its result does not change; `estimate` does not change. | A hand-written copy of `estimate`'s formula would be faster but could drift from the cap's own figure. Run 1 and run 2 of an (episode, arm) send the identical request, so one figure serves both. |
| A8 (F7) | `test_a_record_resets_the_failure_count`'s responder gets a comment that its "equal to the previous request means a retry" rule needs no two consecutive planned calls of the same (episode, arm), and the test asserts that of `EXPECTED_PLAN`. | A comment alone would not fail when the fixture changes; the assertion does. |

Nothing else changes: no threshold, cap, budget, price or cost figure of §6, no decision D1 to D9, and
`KB-13` is not touched. The worker continues on `agent/KB-11u` from its two WIP commits.

## 12. Amendment, 2026-12-16: the second review of `KB-11u` (PASS WITH NOTES, N1 and N2)

**Why.** `KB-11u` passed its verifier; the second review (`docs/review/agent-KB-11u.md`) is PASS WITH
NOTES. Eugene's rule: every review note, optional ones too, is applied in the same PR.

Read: the review, `run_ab.py` `:1165-1212` (`m5_claims`, `build_m5_sheet`) and `:1524-1530`, and
`test_run_ab.py` `:207`, `:251-254`, `:2336-2462` and `:1943-1965`, in the `KB-11u` worktree. Nothing was run.

| # | Decision | Trade-off |
|---|---|---|
| B1 (N1) | One new test in `test_run_ab.py`, task `KB-11v` stacked on `agent/KB-11u` (same branch line, same PR): a `kb` run-1 call whose first answer is the pilot-3 shape and whose retry is a valid answer with its own claim text, run with `--m5-sheet`. The sheet and `m5_claims` hold the retry's claim and no text of the first answer. So §4.2's "the last line of a key is the stored answer, and `m5_claims` takes the last line" is pinned: reading the first line per key makes the test fail. `run_ab.py` does not change. | A new test rather than an edit of test (A): test (A) stays as the verifier passed it, and the verifier of `KB-11v` checks that no existing line was removed. Changing `m5_claims` to pick the line with the highest `attempt` would not depend on order, but changes code the review found correct; the test is enough to stop a regression. |
| B2 (N2) | No code change. The PR description says: (1) the stderr line `not a validated tool answer: ...` is now printed after the call's raw and verdict lines, not inside the `except LlmSchemaError` branch before them (§3.2: it names the stored answer, known only after the retry); same text, other position; no test depends on the order. (2) A5: an exception raised by `judge` or `drop_unknown_check_keys` on the first answer now stops the run cleanly (exit 3, `stopped: unexpected ...`, meta written) instead of going up uncaught. The text is in the notes of `KB-11v`, so the orchestrator carries it into the PR. | Pinning the line order by a test would freeze an order that no reader depends on. |

`KB-13` also depends on `KB-11v`. No threshold, cap, budget, price, cost figure or decision D1 to D9
changes.
