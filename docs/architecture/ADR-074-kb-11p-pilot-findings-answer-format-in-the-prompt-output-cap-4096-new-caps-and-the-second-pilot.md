# ADR-074: After the first pilot of the KB keep-gate run: the answer format is stated in the prompt, the answer cap is 4096 tokens, the caps are counted at the measured token factor, and the pass rule of the second pilot is fixed before it runs (task `KB-11p`, `KB-13` amended)

- Status: Accepted for build (2026-12-16). No paid call is made by this ADR or by `KB-11p`. The second pilot
  and the run are made by `KB-13`, on reviewed code on main.
- Date: 2026-12-16
- Deciders: Eugene (the five points of the goal brief: the prompt states the shape of `checks`; the cap
  2048 -> 4096; the cost and the caps are recomputed and the ceiling stays USD 60; the pilot pass rule of
  ADR-072 §4.6 holds for a second pilot on the same 6 development episodes; the thresholds of ADR-072 §5 do
  not change); architect (the wording of the prompt, the new cap values and how they are counted, the
  timeout, the two pilot lines the runner prints, the task)
- Follows: ADR-072 (the keep-gate A/B run), ADR-073 (the KB-11 review notes).
  **Amends ADR-072 §4.3** (answer cap, timeout), **§4.4** (the prompt, new version), **§4.6** (the pass rule
  of the second pilot) and **§6** (cost and hard caps). **ADR-072 §5 is not changed: no threshold, no
  condition, no order of the reading.** ADR-072 carries pointers to this file.
- Tasks: `KB-11p` (qa-engineer, new, on `origin/main`). `KB-13` (still `todo`) is amended: it depends on
  `KB-11p`, runs the second pilot and uses the new caps. **Amended 2026-12-16, later the same day:**
  `KB-11q` (qa-engineer, new, stacked on `agent/KB-11p`) applies the five code-review notes of `KB-11p`
  in the same pull request; `KB-13` also depends on it. §7.1.
- **Amended by ADR-075 (2026-12-16, after the second pilot):** arm `kb` lost 0 of 6 answers, arm `no_kb`
  6 of 6 to `evidence_refs` under `checks` although the block of §2.1 forbids it. The option "drop unknown
  keys before the check", refused in the table of §2.1, is now taken for the items of `checks`, in the
  runner only; and the sentence of §4 that a third pilot needs a new prompt version no longer holds (the
  prompt is unchanged). Task `KB-11s`.
- **Amended by ADR-076 (2026-12-16, after the third pilot):** the option "retry a call whose answer fails
  the schema", refused in the table of §2.1, is now taken by Eugene's decision: once, with the identical
  request, in both arms, for the reason `schema` below the answer cap only. The caps of §3 gain a retry
  budget and a cap with retries (ADR-076 §6). Task `KB-11u`.
- **Number.** 073 is the highest ADR in this checkout and no `ADR-074*` exists in it or in a worktree
  (Glob). `origin/main` was not listed (the architect has no shell). Before the commit the orchestrator
  runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-074'`; it
  must print nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run, what is not known

No shell: no test, no git command and no Python ran. Every figure below is the goal brief's measurement
or the architect's arithmetic on it, and says which.

Read on 2026-12-16 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`,
`progress.md`, `README.md`; ADR-072 and ADR-073 (whole); the tasks `KB-10` to `KB-13` in
`.agents/tasks.json`; `tests/research/kb_eval/run_ab.py` (whole); `test_run_ab.py:1-450`, `:500-660`,
`:1140-1220` and its list of test names (Grep); `retrieval.py:140-260`; `gate.py` (Grep for
`FORM_LOST_MAX`); `src/api/services/kb/citations.py` (whole); `src/api/services/llm/gateway.py` (whole),
`providers/anthropic.py` (whole), `errors.py` (class list); `src/api/services/kb/voyage.py:1-46`,
`:150-280`; `src/api/services/kb/settings.py` (Grep for the batch size and the retries).
**All `file:line` references of this ADR and of `KB-11p` are of that tree.**

**From the goal brief, not seen by the architect** (no pilot file, no raw answer, no episode and no
verdict was read; the pilot files are on Eugene's Mac, outside the repository):

| Measured in the first pilot (6 development episodes, 12 calls) | Value |
|---|---|
| Test episodes read | none |
| Arm `no_kb`, answers with reason `schema` | 6 of 6: the model added `evidence_refs` to items of `checks` |
| Arm `kb`, answers with reason `schema` | 2 of 6: the answer was cut at 2048 output tokens and `checks` was missing |
| Arm `kb`, answers that reached 2048 output tokens | 4 of 6 |
| Tokens, both arms | 87 897 input, 20 770 output |
| Cost at USD 4 / 20 per million tokens | USD 0.77 (0.352 + 0.415; the architect's product gives the same) |
| Measured input tokens over the runner's billed estimate | 1.62 (`no_kb`), 1.51 (`kb`) |
| Voyage retrieval | worked: `voyage-3.5`, 12 playbook chunks and 6 nearest chunks per query |
| Voyage free tier | needed batches of 8 texts and pauses of 25 s |

Not known, and marked where used:

- **The dry-run estimate of the 190-call plan** (step 4 of `KB-13` on the test episodes). The brief does
  not give it. So §3 gives a design bound and an expectation from the pilot's mean, not the plan's figure.
- **How long a call takes.** No latency is in a record. §2 D3 types the timeout.
- **Whether 4096 tokens are enough for an arm-`kb` answer.** 4 of 6 answers reached 2048; how long they
  would have been is not known. The second pilot measures it.
- **How the 25 s pauses were made on the Mac.** The embedder has no pause between batches
  (`voyage.py:195-198`); it pauses only after an HTTP 429 or 5xx (`voyage.py:260-271`).
- The price is still the orchestrator's reading of secondary pages (ADR-072 §9); Eugene reads the console
  before step 7.

## 1. Why the first pilot failed, by reading

The answer goes through a tool whose input schema is `AlertCheck` (`providers/anthropic.py:46-50`). The
gateway validates the tool input and raises `LlmSchemaError` on any difference
(`gateway.py:118-134`); the runner stores that as `cannot_tell` with reason `schema` (`run_ab.py:569-572`).

- `Check` allows exactly `text` and `chunk_ids` and forbids every other key (`citations.py:49-53`,
  `extra="forbid"`). `Claim` allows `text`, `chunk_ids` and `evidence_refs` (`citations.py:41-46`). The
  prompt of ADR-072 §4.4 says "Name in `evidence_refs` the card items the claim uses" and "`checks` are
  things a person should look at", and never says that a check has no `evidence_refs`. The model treated
  the two alike. That is a gap in the test setup, not in `kb/`.
- An answer cut at `max_tokens` is a tool input that stops early. What it lacks (`checks` comes after
  `claims` in the schema, `citations.py:61-64`) is a missing required key.

Both are form failures of the kind ADR-072 §4.6 and K6 exist for: "a run in which the answers fail on
form measures the prompt, not the KB". The pilot stopped the run before step 7, as designed.

## 2. Decisions

| # | Decision |
|---|---|
| D1 | **The prompt gains an answer-format block that names every key of the answer and says that an item of `checks` has only `text` and `chunk_ids`.** New `PROMPT_VERSION = 'kb-eval-2026-12-16.1'`. The same block in both arms. §2.1 |
| D2 | **`MAX_OUTPUT_TOKENS` 2048 -> 4096.** No instruction to write shorter. §2.2 |
| D3 | **`TIMEOUT_SECONDS` 120 -> 240** (the architect's addition: twice the cap, twice the wait). §2.2 |
| D4 | **The token cap is compared with the estimate at the measured factor 1.62; its value is 3 300 000. `MAX_CALLS` stays 210.** The ceiling stays USD 60. §3 |
| D5 | **The second pilot passes when every one of its 12 calls has a record and at most one fifth of the records of each arm are lost to form: at most 1 of 6 per arm.** Same 6 development episodes; a form check only; never a gate reading. The runner prints the word. §4 |
| D6 | **ADR-072 §5 is unchanged.** §5 |

### 2.1 D1: the prompt, version `kb-eval-2026-12-16.1`

The base of ADR-072 §4.4 stays word for word; one block is added after rule 4, separated by an empty
line. The two tails do not change. The runner holds this text word for word.

Base, both arms:

```
You are an AI greenhouse agronomist. You are an AI, not a human agronomist.
You check one alert that a detector of a greenhouse monitoring system raised.

The user message is one alert card as JSON. Every item of the card has a reference `ref`
(ev1, ev2, ...). The card holds summaries only.

Give one verdict:
- plausible_fault: the evidence supports a real sensor or equipment fault.
- likely_false_alarm: the evidence supports normal greenhouse behaviour.
- cannot_tell: the evidence does not decide. Choose it whenever you are not sure.

Rules:
1. Use only facts that are in the card or in the knowledge chunks, if any are given below.
   Never invent a reading, a setpoint or a number.
2. Give each reason as one claim. Name in `evidence_refs` the card items the claim uses.
3. `checks` are things a person should look at.
4. `kb_gap` is one sentence on knowledge you needed and did not have, or null.

Answer format. The answer is one object with exactly these four keys:
- `verdict`: one of the three words above.
- `claims`: a list, which may be empty. Each item has exactly these keys: `text`, `chunk_ids`, `evidence_refs`.
- `checks`: a list, which may be empty. Each item has exactly these keys: `text`, `chunk_ids`.
- `kb_gap`: one sentence, or null.
An item of `checks` has no `evidence_refs`: only an item of `claims` names card items.
`text` is a string. `chunk_ids` and `evidence_refs` are lists of strings.
Give every key named here and no other key, at any level. An answer with another key is rejected.
```

The block says what `citations.py:41-64` fixes and nothing more: the four keys of `AlertCheck`, the three
of `Claim`, the two of `Check`, the types, and that no other key is allowed. It says nothing on which
verdict to give, how many claims to make or what to cite. `kb_gap` has a default in the schema, so "give
every key" asks for a little more than the schema does; an answer that follows it is valid.

It was written from the schema and from the two counts of §0. No pilot answer, no episode and no verdict
was read to write it.

| Option | For | Against | Choice |
|---|---|---|---|
| One format block in the base, both arms (chosen) | The arms still differ only by the tail and the chunks (ADR-072 D5); the provider's own instruction says "the tool input is the answer object described above" (`providers/anthropic.py:19-23`), and now there is such a description | About 610 more characters per call | **yes** |
| One sentence in rule 3 only ("a check has only `text` and `chunk_ids`") | Smallest change | Fixes the one key the pilot showed and leaves the next one (a key on the top level, a key in a claim) to the paid run | no |
| Let `Check` accept `evidence_refs`, or drop unknown keys before the check | No prompt change | `citations.py` is the product's answer contract (ADR-066 §9.1) and is backend-engineer's; the run would then test another contract than the product's. "Nothing is repaired" (`citations.py:4-5`) | no |
| Retry a call whose answer fails the schema | More answers pass | A second draw for one arm's failures only is not the same experiment; cost doubles for those calls | no |

A test of `KB-11p` reads the key names out of the block and compares them with the fields of the three
models, so that the prompt and the schema cannot drift apart unseen.

### 2.2 D2, D3: the answer cap and the timeout

| Option | For | Against | Choice |
|---|---|---|---|
| Cap 4096, no instruction on length (chosen; the brief) | The answers stay as the model writes them; one number changes | Output is the larger half of the bill: at the cap, 190 calls are 0.78 million output tokens. Whether 4096 is enough is not known | **yes** |
| Cap 2048 and a rule "at most N claims, one sentence each" | Cheaper; faster | Changes what both arms may say, after a pilot; a new thing to pre-register and to check | no |
| Cap 8192 | Room to spare | The bound of §3 would be about USD 44 for step 7; nothing says it is needed | no. If answers still reach 4096 in the second pilot, that is reported and is a new architect pass |

`TIMEOUT_SECONDS = 240`. 120 was typed in ADR-072 §4.3 for a cap of 2048 with nothing measured, and it is
both the client's wait per request (`providers/anthropic.py:60`) and the settings value. An answer twice
as long can take twice as long. A timeout is retried twice by the gateway (`gateway.py:95-106`) and may be
billed each time (ADR-073 §0), so a timeout that is too short costs money and ends in a failed call.

| Option | For | Against | Choice |
|---|---|---|---|
| 240 s (chosen) | Keeps the proportion to the cap | Typed, not measured. A dead connection is noticed later: three failed calls in a row now take up to 3 x 3 x 240 s = 36 minutes before the run stops itself (ADR-073 C3 said 18) | **yes** |
| Keep 120 s | The brief did not ask for a change | If long answers take more than 120 s the second pilot fails on timeouts, for one more round | no |

**This goes beyond the letter of the brief** (which names the prompt, the cap and the caps). If Eugene
wants 120 s kept, it is one constant of `KB-11p`.

## 3. D4: cost and hard caps (ADR-072 §6 as amended)

Prices: USD 4 / 20 per million tokens, input / output, the row of ADR-072 §9 (unverified; Eugene reads
the console before step 7). Calls: 190 in step 7, 12 in a pilot, unchanged.

**The factor.** The runner's billed estimate (4 characters per token, plus the tool overhead of ADR-073
C4) was 1.62 times too low for arm `no_kb` and 1.51 times for arm `kb`. So `TOOL_OVERHEAD_TOKENS = 600`
and 4 characters per token together undercount. The runner now carries one factor, the larger one:
`INPUT_TOKEN_FACTOR_PERCENT = 162`, and a new estimate key `est_scaled_input_tokens =
ceil(est_billed_input_tokens x 162 / 100)`. It is measured on 12 calls of 6 development episodes and is
checked again by the second pilot.

| Option for the cap | For | Against | Choice |
|---|---|---|---|
| Scale the estimate by 1.62 in the runner and compare the cap with the scaled figure (chosen) | The cap means billed tokens again, which is what ADR-073 C4 wanted; the dry run prints a figure a person can multiply by the price | One measured constant, from 12 calls | **yes** |
| Leave the runner; keep 2 000 000 on the unscaled estimate and write the factor into the runbook | No code | The hard cap would allow 3.24 million billed tokens while saying 2.0; the person multiplies by hand before every paid step | no |
| One factor per arm (1.62 and 1.51) | Closer for arm `kb` | Two constants from 6 calls each; the larger one is the safe side and differs by 7 % | no |
| `CHARS_PER_TOKEN = 2.5` | One number | Mixes the tokenizer with the tool overhead, which is typed in tokens | no |

**The design bound of step 7** (every card 4 000 tokens as assumed in ADR-072 §6, every `kb` call with
18 chunks of the largest allowed size, every answer at the cap):

| Part | Before (ADR-073 §4) | Now | Basis |
|---|---|---|---|
| System prompt, per call | about 400 | about 600 | the base is now about 1 600 characters, with the `kb` tail about 1 900 (by reading, not counted by a program); 600 leaves a margin |
| Per call, estimate units | 5 300 (`no_kb`), 15 500 (`kb`) | 5 500, 15 700 | + 200 |
| Input, estimate units | 1.98 million | 95 x 5 500 + 95 x 15 700 = **2.014 million** | arithmetic |
| Input, at the factor 1.62 | not counted | 2 014 000 x 1.62 = **3.26 million** | arithmetic on the measured factor |
| Output | 190 x 2 048 = 0.39 million | 190 x 4 096 = **0.78 million** | the cap |
| Step 7 at USD 4 / 20 | 7.90 + 7.78 = about USD 15.7 | 13.05 + 15.56 = **about USD 28.6** | arithmetic |

**The expectation the brief names ("at most about USD 21")** is another figure: the pilot's mean input
per call on 190 calls, with every answer at the cap. 87 897 / 12 x 190 = 1.39 million input tokens =
USD 5.57; plus the format block (about 250 billed tokens per call, USD 0.19); plus USD 15.56 of output:
**about USD 21.3**. It is an expectation, not a bound: 6 development episodes say little about the card
sizes of 78 test episodes, and the dry run of step 4 on the test plan is the figure that counts. The
bound of the table above is what the cap is set by.

**The hard caps in the runner, checked before the first call:**

| Cap | Before | Now | What it allows at USD 4 / 20 |
|---|---|---|---|
| `MAX_CALLS` | 210 | **210** (unchanged: the plan is still 190 calls) | |
| `MAX_EST_INPUT_TOKENS` | 2 000 000, compared with `est_billed_input_tokens` | **3 300 000, compared with `est_scaled_input_tokens`** | at most USD 13.20 of input |
| Output, follows from two constants | 210 x 2 048 = 430 080 | **210 x 4 096 = 860 160 tokens** | at most USD 17.20 of output |
| `MAX_OUTPUT_TOKENS` per call | 2 048 | **4 096** | |

- 3 300 000 is 1.1 % above the design bound of 3.26 million (the cap of ADR-073 was 1.2 % above its
  bound). In estimate units it is 2.04 million: the cap admits the same plans as before plus the format
  block. A plan above it is refused in the free step 4.
- **The most the caps allow for step 7 is 13.20 + 17.20 = USD 30.4.**
- The second pilot: at most 12 x 4 096 output tokens (USD 0.98) and, by the first pilot's measure, about
  91 000 input tokens (USD 0.36): at most about USD 1.35; by the design bound USD 1.8.
- Spent so far: USD 0.77 (the first pilot, the brief's figure).
- **Sum: 0.77 + 1.8 + 30.4 = at most about USD 33 at the row's price. The ceiling stays USD 60.** The
  caps reach it at about 1.8 times the row's price (about USD 7.4 / 37 per million tokens).
- Not counted, as before (ADR-073 C3): a request the gateway repeats after a timeout may be billed again.
- The dry run also prints the output bound of the plan (`calls x MAX_OUTPUT_TOKENS`), so that step 4 of
  `KB-13` multiplies two printed figures by two prices.

Wall time of step 7: still not measured. The first pilot's duration is not in the brief.

## 4. D5: the second pilot and its pass rule, fixed here before it runs

- **What it is.** `--pilot` on the new commit with prompt `kb-eval-2026-12-16.1`: the first 2 development
  episodes of each label by onset (`run_ab.py:225-236`). The plan is a fixed function of the episode
  file, so these are the same 6 episodes as in the first pilot; `KB-13` compares the ids of the two pilot
  files and stops on a difference. 12 calls. Its records go to new files outside the repository; the
  first pilot's files are kept.
- **The rule.** The second pilot **passes** when both hold:
  1. every one of the 12 planned calls has a record (exit 0; one `--resume` is allowed for calls that
     failed on a timeout, a connection error, HTTP 429 or 5xx);
  2. in each arm, at most one fifth of the records have a reason of `FORM_REASONS` (`schema`,
     `uncited_claim`, `unknown_citation`, `unknown_evidence_ref`). With 6 records per arm that is **0 or 1
     lost: pass; 2 or more lost in either arm: fail** (1/6 = 16.7 %, 2/6 = 33.3 %).

  This is the fifth of ADR-072 §4.6 and of K6, unchanged; it is only written out for 6 records. It is
  compared as an exact fraction (`Fraction(1, 5)`, the constant of `gate.py:35`).
- **The runner prints the word**, so that the reading is a computation: after the two share lines, one
  line `pilot form check: PASS` or `pilot form check: FAIL (...)` with the arms that failed and the
  number of calls without a record. It also prints, per arm, how many records reached the output cap.
  That count is **reported and is not part of the rule**: in the first pilot two answers reached the cap
  and were still valid.
- **After a fail:** stop before step 7, report the reasons per arm, the count at the cap and the measured
  against estimated input tokens. A third pilot needs a new architect pass and a new prompt version.
- **After a pass:** `KB-13` goes on to the console price and step 7. If one answer of an arm was lost, or
  answers reached the cap, the report says so before step 7: at 1 of 6 the run's own share could be near
  the fifth of K6, and Eugene sees that before the larger bill.
- **What the second pilot is not.** It is a form check. Its verdicts are not scored (`score.py` refuses
  a development episode), not reported as a result, and change no prompt, limit, threshold or chunk. It
  reads no test episode. It is never a gate reading; the one read of the test part (ADR-072 §5) is still
  ahead.

| Option | For | Against | Choice |
|---|---|---|---|
| The same 6 development episodes (chosen; the brief) | The comparison with the first pilot is like for like; no further development episode is spent | The prompt was changed after these 6 failed on form, so a pass on them is the least one can ask | **yes** |
| 6 other development episodes | A fresh check | Needs a new selection rule in the runner; the block was written from the schema, not from the answers, so there is nothing fitted to these episodes | no |
| Skip the second pilot | Saves about USD 1 | The new prompt, the new cap and the new timeout would meet the model for the first time in the one read of the test part | no |

## 5. D6: what does not change

- **ADR-072 §5**: R1 to R3, K1 to K6, the order of the reading, `gate.py`, `score.py`. The second pilot
  gives no reason to touch a threshold, and none was looked at.
- The plan (190 calls), the limits of the retrieval (`max_playbook = 16`, `k = 6`), the two tails, the
  answer checks of both arms, the record shape, the M5 draw, the stop rules and the resume rule of
  ADR-073, `TOOL_OVERHEAD_TOKENS`, `CHARS_PER_TOKEN`.
- Nothing under `src/` or `kb/`. The Voyage finding changes no code.

## 6. Voyage on the free tier (runbook of the run, no product code change)

`KB-13` step 5 now says:

- The retrieval file of the first pass is used again when it was made on a commit from which `kb/`,
  `src/api/services/kb/` and `tests/research/kb_eval/retrieval.py` have not changed. Then no Voyage call
  is made in this pass.
- When step 5 has to be made again on the free tier: `KB_VOYAGE_BATCH_SIZE=8` (an existing setting,
  `src/api/services/kb/settings.py:119-120`) and about 25 s between requests. The embedder itself only
  pauses after an HTTP 429 or 5xx (`voyage.py:260-271`); **how the pauses were made in the first pass is
  not known to the architect.** The person uses the same way again, changes no tracked file for it (the
  run needs `tracked_changes_at_run` false) and names the way in the report.

Open, not planned: whether the embedder should have a pause between batches for a free-tier key is a
product question for backend-engineer (`src/api/services/kb/`), outside this run.

## 7. The tasks

`KB-11p`: qa-engineer, on `origin/main` (no `base_ref`; `KB-11r` is merged, by reading
`run_ab.py:140-167` of the main checkout), `files_scope` `tests/research/kb_eval/run_ab.py` and
`tests/research/kb_eval/test_run_ab.py` (qa-engineer's row `tests/`). No paid call: every `LlmGateway` in
a test gets the fake provider.

`KB-13` (still `todo`, `attempts` 0), changed by the architect in this pass: it depends on `KB-11p`; step
0 checks that the fix is on main and moves the two worktrees; steps 1 to 4 run again on the new commit
(free); step 4 uses the scaled estimate and the printed output bound; step 5 by §6; step 6 is the second
pilot with new file names and the rule of §4; the acceptance names the new prompt version.

### 7.1 Amendment of 2026-12-16: the review notes of `KB-11p` (task `KB-11q`)

The code review `docs/review/agent-KB-11p.md` is PASS WITH NOTES, with five notes and no defect. Eugene's
rule is that every review note is applied in the same pull request (as ADR-070, ADR-071 and ADR-073 did).
The notes are small and change no decision D1 to D6, so they are recorded here and not in a new ADR.

Read for this amendment (no shell; nothing was run): the review (whole); `run_ab.py` of the worktree
`.claude/worktrees/KB-11p` at `:1-170`, `:322-362`, `:556-701`, `:773-822` and `:865-1048`;
`test_run_ab.py` of that worktree at `:250-335`, `:1066-1151`, `:1206-1279`, `:1404-1534` and its list of
tests and of stderr assertions (Grep). **The line numbers of `KB-11q` are of that worktree.** Whether the
worktree equals the pushed branch `agent/KB-11p` was not checked.

`KB-11q`: qa-engineer, `base_ref` `agent/KB-11p` (stacked, so that it joins the pull request of `KB-11p`;
never merged into its base before the verifier PASS, `lessons.md` T3), `files_scope`
`tests/research/kb_eval/run_ab.py` and `tests/research/kb_eval/test_run_ab.py` (qa-engineer's row
`tests/`). No paid call. **No prompt text, constant, cap, threshold, exit code or stdout line changes.**

| Note | Decision | Trade-off |
|---|---|---|
| 1, 2 | One helper `_planned_records(plan, records)` holds the pair that stood four times, and one helper counts, per arm, the records and those lost to form. The share line (`_form_share`) and `pilot_form_check` both read the second one. **The shared rule is the one four of the five places already had: one record per planned call; when a file holds a key twice, the last record counts.** | The other rule (count every line) was only in `_form_share`. Taking it everywhere would make the meta, the measured-tokens line and the pass word count a call twice. On a file without duplicates, which is every file the runner writes (`--resume` skips the keys that have a record), nothing printed changes. The share line changes only for a file edited by hand or left by a broken resume; there it now agrees with the PASS/FAIL line below it |
| 3 | The docstring of `pilot_form_check` says "no record at all" | Words only |
| 4 | The two over-long lines are wrapped: the paragraph of the module docstring keeps its words, the `print` of `_print_estimate` keeps its output | The repository has no line-length setting, so the task fixes a limit of 110 characters for these two places only; the answer-format lines of `BASE_PROMPT` are longer and are **not** wrapped (D1: line for line) |
| 5 | `TIMEOUT_SECONDS` stays 240. Each live segment prints one line on stderr just before its first call: `warning: a dead connection looks like a long silent wait: up to 240 s per request, 3 requests per call, and the run stops itself only after 3 failed calls in a row, about 36 minutes`. The numbers are computed from `TIMEOUT_SECONDS`, `MAX_RETRIES` and `MAX_CONSECUTIVE_FAILED`. The spec of `KB-13` carries the same warning for steps 6 and 7 | On stderr, because stdout holds results only (ADR-073 N10) and tests compare it line for line. After every check and the first meta write, not at the very start, so that a refusal stays one stderr line (several tests assert that) and a dry run prints nothing new. "About": the gateway's pauses between retries are not counted, as in §2.2 |

What the reading for note 5 also showed, and `KB-13` now says: **the runner prints nothing for a call
that gets an answer** (`run_ab.py:599-657`), so a healthy run is silent too. The first sign of a dead
connection is a `call failed:` line after up to about 12 minutes (3 requests of 240 s), and the run stops
itself after about 36. Progress can be seen without touching the run: the verdict file gains one line per
answered call (`run_ab.py:656-657`, flushed each time). A progress line per call would be a new stdout or
stderr behaviour and is not part of the notes; it is not planned.

There is no runbook file for this run: the spec of `KB-13` is the runbook (`docs/runbooks/` is
devops-lead's and holds nothing on the KB run, by Glob). So the "spec/runbook text" of note 5 is the spec
of `KB-13` alone.

`KB-13` (still `todo`, `attempts` 0), changed again: it depends on `KB-11q`; step 0 checks that the
helper is on main; a paragraph before step 6 gives the warning above. No step, cap, price rule or
acceptance line changes.

## 8. Consequences and open points

- The runner gains: a longer base prompt and a new version, three changed constants, one new constant
  and one new estimate key, four more dry-run lines, three more pilot lines. Four existing tests change
  their expected values (named in the task); no other assertion is weakened.
- A resume against the first pilot's meta is refused (another prompt version, another commit: ADR-073
  C1). That is intended; the second pilot writes new files.

Open, for people (none is a task):

1. **The go of gate `KB-G1` was given on about USD 16 to 17 at the row's price** (ADR-072 §9). The bound
   is now about USD 28.6 for step 7 and at most about USD 33 with both pilots, under the same ceiling of
   USD 60. The brief says the ceiling stays and asks for the second pilot. The architect wrote no gate
   row; whether a new row is wanted is Eugene's and the orchestrator's call.
2. **"About USD 21" is an expectation, not the bound** (§3). The bound is USD 28.6 and the caps allow
   USD 30.4 for step 7.
3. `TIMEOUT_SECONDS = 240` is the architect's addition (§2.2).
4. If answers of arm `kb` still reach 4096 tokens, the second pilot shows it; then the choice between a
   higher cap and a length rule in the prompt is a new pass.
5. The factor 1.62 is from 12 calls. `KB-13` compares it with the second pilot and scales the cost when
   the new ratio is higher.
6. A pause between batches in the Voyage embedder (§6).
