# ADR-075: After the second pilot of the KB keep-gate run: the runner drops unknown keys of the items under `checks` before the answer is judged, counts them per arm, and a third pilot runs before the main run (task `KB-11s`, `KB-13` amended)

- Status: Accepted for build (2026-12-16). No paid call is made by this ADR or by `KB-11s`. The third pilot
  and the run are made by `KB-13`, on reviewed code on main.
- Date: 2026-12-16
- Deciders: Eugene (the goal brief: choose between A, B and another option, prefer the smallest product
  change that cannot favour an arm; a third pilot on the same 6 development episodes with the same pass
  rule; the thresholds of ADR-072 §5 and the ceiling of USD 60 stay); architect (the choice of B, the exact
  rule, where the counts are written, the task)
- Follows: ADR-072 (the keep-gate A/B run), ADR-074 (the first pilot).
  **Amends ADR-072 §4.3** (answer checks) and **§4.6** (the third pilot), and **ADR-074 §2.1** (the option
  "drop unknown keys", refused there, is now taken for the items of `checks`) and **§4** (a third pilot
  without a new prompt version). **ADR-072 §5 is not changed: no threshold, no condition, no order of the
  reading.** Both ADRs carry pointers to this file.
- Tasks: `KB-11s` (qa-engineer, new, on `origin/main`). `KB-13` (still `todo`) is amended: it depends on
  `KB-11s`, runs the third pilot and reports the dropped keys.
- **Number.** 074 is the highest ADR in this checkout and no `ADR-075*` exists in it or in a worktree
  (Glob). `origin/main` was not listed (the architect has no shell). Before the commit the orchestrator
  runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-075'`; it
  must print nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run, what is not known

No shell: no test, no git command and no Python ran, **and the architect made no commit** (§8).

Read on 2026-12-16 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`,
`progress.md`, `README.md`; ADR-072 and ADR-074 (whole); the tasks `KB-11` to `KB-13` in
`.agents/tasks.json`; `tests/research/kb_eval/run_ab.py` (whole, with the `KB-11p` and `KB-11q` changes in
it); `test_run_ab.py:180-340`, `:650-900`, `:1205-1240`, `:1348-1376`, `:1460-1535` and its list of test
names (Grep); `gate.py` and `score.py` (Grep for the form reasons and the record keys);
`src/api/services/kb/citations.py`, `src/api/services/llm/gateway.py`, `providers/anthropic.py`,
`errors.py` (whole); a Grep for `AlertCheck` under `src/` (it is used in `citations.py` only).
**All `file:line` references of this ADR and of `KB-11s` are of that tree.**

**From the goal brief, not seen by the architect** (no pilot file, no raw answer, no episode and no
verdict was read; the pilot files are on Eugene's Mac):

| Measured in the second pilot (the same 6 development episodes, 12 calls, prompt `kb-eval-2026-12-16.1`) | Value |
|---|---|
| Test episodes read | none |
| Arm `kb`, answers lost to form | 0 of 6 |
| Longest answer | 2996 output tokens (cap 4096) |
| Arm `no_kb`, answers with reason `schema` | 6 of 6, one cause: `evidence_refs` on items of `checks` (21 such items) |
| Cost | USD 0.80 (first pilot 0.77; spent so far about USD 1.57) |
| Main run | "at most about USD 21.5" (the brief's figure; §6) |

Not known:

- **Whether the 6 `no_kb` answers are valid once that key is gone.** Nobody applied the rule of this ADR
  to them. The third pilot shows it.
- **Why arm `no_kb` writes the key and arm `kb` does not.** Not asked here; the rule below does not
  depend on it.
- Whether `KB-11q` is merged into `origin/main` (the main checkout holds its code).

## 1. Why the second pilot failed, by reading

The provider sends `AlertCheck.model_json_schema()` as the tool's input schema with `tool_choice` `auto`
(`providers/anthropic.py:46-59`); nothing on the provider's side enforces the schema. `Check` forbids
every key but `text` and `chunk_ids` (`citations.py:49-53`). The gateway validates the tool input and
raises `LlmSchemaError`, which keeps the raw text (`gateway.py:118-134`); the runner stores `cannot_tell`
with reason `schema` (`run_ab.py:617-620`).

The prompt of ADR-074 §2.1 says three times that an item of `checks` has no `evidence_refs`. The model
wrote it anyway in every `no_kb` answer. **Wording failed twice; a third wording is not tried.**

What a run without a fix would measure: arm `no_kb` would be `cannot_tell` for nearly every episode. K6
reads arm `kb` only (`gate.py:148-151`), so it would be met; R1 would not hold and K2 would be met
because arm `no_kb` recognises nothing. **The reading would lean to keep for a reason that is not the
KB.** The pilot rule (per arm) is what caught it.

## 2. Decision

| # | Decision |
|---|---|
| D1 | **Option B: the runner drops every unknown key of an item under `checks` before the answer is judged, in both arms, by one function that does not know the arm.** Nothing under `src/` changes. §3 |
| D2 | **A dropped key's value is thrown away: it is never a citation, never support for a claim, never checked, never written to a committed file.** §3 |
| D3 | **The dropped keys are counted per arm, written to the run meta and printed on stderr.** The name `evidence_refs` is counted by name, every other name as `other`. §3.3 |
| D4 | **The prompt, the tool schema, the caps and `PROMPT_VERSION` do not change.** The reading rule gets its own name in the meta: `answer_reading = 'drop-unknown-check-keys.1'`. §4 |
| D5 | **The M5 sheet reads the same tolerant form**, so that the claims of such an answer are in the draw. §5 |
| D6 | **A third pilot, the same 6 development episodes, the same pass rule (at most 1 of 6 lost per arm), then the main run.** §7 |
| D7 | **ADR-072 §5 is unchanged.** |

### 2.1 The options

| Option | For | Against | Choice |
|---|---|---|---|
| **A.** `evidence_refs` becomes an optional field of `Check` in `citations.py`; prompt and tests follow | The answers the model wants to give become valid by contract; the run tests the product's contract | Changes the product's answer contract (ADR-066 §9.1) because of an offline run. A new field needs a rule (is an unknown ref under a check `unknown_evidence_ref`?), and that rule is a new way to lose answers that may differ per arm. The tool schema and the prompt both change, so the model sees a new request and the second pilot's findings (cap, length, arm `kb` clean) no longer carry over. Two owners (backend-engineer and qa-engineer): two tasks, two reviews. Fixes one key name only | no |
| **B.** The runner drops unknown keys of `checks` items before validation, counts and prints them (chosen) | No product change. **The request is byte for byte the one of the second pilot**: same prompt, same tool schema, so what that pilot showed still holds. One arm-blind function. The value of a check is read by no line of the gate (§5) | The run reads answers the product would store as `schema` today; ADR-074 §2.1 refused this for that reason, and `citations.py:4-5` says "nothing is repaired". The prompt still says "an answer with another key is rejected", which is no longer true for this one place | **yes** |
| C1. Drop only the key `evidence_refs` | Tied to exactly what was measured | A rule fitted to one key name seen on 6 development episodes; the next name (`refs`, `evidence`) would cost a fourth pilot. No reading uses any key of a check but `chunk_ids` | no |
| C2. Ask the provider to enforce the schema (strict tool input, or a forced tool choice) | The cause would be gone at the source | Product code (`providers/anthropic.py`, backend-engineer); ADR-032 records that the default model rejected a forced tool choice; the architect does not know that a strict mode accepts this schema. A new request shape for both arms | no. Named in §9 as a product question |
| C3. Ask again when an answer fails the schema | More answers pass | Refused in ADR-074 §2.1: a second draw for the failing answers only is another experiment | no |
| C4. A third prompt wording | No code | Failed twice | no |

**Why B although ADR-074 refused it.** ADR-074 tried the prompt first, and that was the right order: it
changes nothing in what is accepted. It is now measured twice that the model does not follow the
wording. Of the two ways left, B changes no product code, and B alone keeps the request unchanged.
The cost named in ADR-074 is real and is stated as a limit (§5.4): **the run no longer tests the
product's contract to the letter; it tests the contract with one tolerance, and says how often the
tolerance was used.**

## 3. The rule (D1, D2, D3)

### 3.1 What is dropped

One pure function in `run_ab.py`, `drop_unknown_check_keys(raw_text) -> (text, counts)`:

- The text is parsed as JSON. When it is not JSON, not an object, or `checks` is missing or not a list:
  the text comes back unchanged with zero counts.
- For every item of the top-level list `checks` that is an object: every key that is not a field of
  `Check` (read from `Check.model_fields`, not typed) is removed with its value.
- Nothing else is touched: no top-level key, no item of `claims`, no value of a kept key, no item that
  is not an object.
- With zero dropped keys the text that comes back is the text that went in.

### 3.2 Where it runs

Only where the gateway has already said "schema" (`run_ab.py:617-620`): the runner applies the function
to the raw text the exception keeps. **When at least one key was dropped**, the cleaned text goes
through `judge` (`run_ab.py:406-425`), which is unchanged: `validate_alert_check` in arm `kb`, the three
rules of ADR-072 §4.3 in arm `no_kb`. So the answer can still be `schema` (another fault), `uncited_claim`,
`unknown_citation`, `unknown_evidence_ref` or `no_claim`. When nothing was dropped the record is `schema`,
as today. An answer the gateway accepts is judged as today.

- The raw answer goes to `--raw-out` **as the model wrote it**, never the cleaned text.
- The record keeps the eight keys of `score.RECORD_KEYS`; `score.py` and `gate.py` are not touched.

### 3.3 What is counted and where

The verdict record cannot carry a count (eight fixed keys). So:

- **The run meta** gains `answer_reading` (`'drop-unknown-check-keys.1'`) and `dropped_check_keys`: per
  arm `{records, evidence_refs, other, not_schema}`: the planned records whose raw answer lost at least
  one key; the dropped keys named `evidence_refs`; the dropped keys of any other name; and how many of
  those records ended with a reason other than `schema`. `not_schema` is the number of answers per arm
  that a strict reading would have stored as `schema` and this reading did not. **So the strict reading
  can be rebuilt from the committed meta.**
- The counts are computed from the raw file and the verdict file each time the meta is written, not
  kept in memory, so a `--resume` covers every segment.
- **Stderr**, per arm, beside the measured input tokens: `dropped keys arm <arm>: evidence_refs <e>,
  other <o>, in <r> of <n> records; not schema <k>`. Not stdout: stdout lines are compared line for line
  by existing tests (`test_run_ab.py:1528`, `:1533`) and hold results the person copies; this line sits
  with the other measurement line.
- **A key name is model text.** Only the name `evidence_refs` is written; every other name is counted as
  `other` and appears in no committed file and on no stream (ADR-072 D8).

| Option for the count | For | Against | Choice |
|---|---|---|---|
| Meta and stderr, recomputed from the files (chosen) | Committed with the run; survives a resume; no change to the scorer's record | The raw file must exist when the meta is written (it does: it is written before the verdict line) | **yes** |
| A ninth key in the verdict record | Per record | `score.py` refuses or ignores it; a change to the scorer after two pilots | no |
| A new stdout line | Where results go | Changes the stdout of every run; existing tests compare it exactly | no |

## 4. D4: what does not change, and the version

- `BASE_PROMPT`, both tails, the tool schema, `MAX_OUTPUT_TOKENS`, the timeout, the caps, the plan, the
  record shape, the stop and resume rules, `pilot_form_check` and its fifth.
- `PROMPT_VERSION` stays `kb-eval-2026-12-16.1`: it names the prompt text, and the text is the same.
  ADR-074 §4 said a third pilot needs a new prompt version; that sentence assumed a prompt change and is
  amended here. The commit is part of the run's identity (`run_ab.py:173-183`), so a resume across this
  change is refused as before; `answer_reading` is a meta key, not an identity key.

| Option | For | Against | Choice |
|---|---|---|---|
| Keep the prompt, sentence "an answer with another key is rejected" included (chosen) | The model sees exactly what it saw in the second pilot; nothing new meets it in the main run | The sentence overstates for one place | **yes** |
| Remove or soften that sentence | True to the letter | A new prompt; could invite more keys elsewhere, where they are still rejected | no |

## 5. How the keep-gate reading stays fair

### 5.1 It cannot favour an arm

- The function takes the raw text and nothing else: no arm, no episode, no label. A test of `KB-11s`
  checks its signature and that the same answer gives the same counts in both arms.
- It removes; it never adds or rewrites. The verdict word, every claim, every `chunk_ids` list and
  every `evidence_refs` list of a claim reach `judge` as the model wrote them.
- It was fixed on a count from 6 development episodes, before any test episode was read, from the
  schema and two numbers of the brief. No answer was read to write it.
- **By the second pilot's figures the rule works against keep, not for it:** it gives arm `no_kb` its
  answers back (6 of 6 there, 0 of 6 in arm `kb`), which raises the count that arm `kb` must beat in R1
  and K2. Without it the comparison would be won by default (§1).

### 5.2 The M5 claim reading (K5, R3)

M5 reads claims of arm `kb`, run 1, with a null reason, against the chunks named in the claim's own
`chunk_ids` (`run_ab.py:733-776`). The rule touches no claim. A dropped key belongs to a check, and a
check is not on the sheet. **So a dropped key can never count as support for a claim.**

One thing had to follow: `m5_claims` parses the raw text strictly (`run_ab.py:744`) and would silently
skip an answer that the runner accepted after a drop. Its claims would be missing from the draw. D5:
`m5_claims` reads through the same function. The draw, the seed and the sheet are otherwise unchanged.

### 5.3 The form-loss rule (K6) and citations (M3)

- K6 keeps its definition: the share of arm-`kb` records with one of the four form reasons, at most one
  fifth. What changes is one cause of `schema`, in both arms alike. In the second pilot arm `kb` had no
  such answer, so K6 is not expected to move; the meta says how many `kb` records it touched.
- `cited` is built from `chunk_ids` of claims and checks only (`run_ab.py:382-403`). **A dropped key is
  never a citation**: a citation written under another key name is thrown away, and a check whose
  `chunk_ids` is empty is still `uncited_claim` in arm `kb`.
- An `evidence_refs` list under a check is not compared with the card. It never was part of the
  contract, so there is no rule for it; it is discarded, not accepted.

### 5.4 Limits added by this decision

1. **The run reads answers the product would reject today.** A keep reading then holds for the contract
   with this tolerance. Before any F1 or F2 use of the KB, the product needs the same answer: a looser
   `Check` (option A), an enforced schema (C2) or the same drop in `citations.py`. That is a product
   decision after the gate reading, with the count from the main run in hand (§9).
2. `not_schema` per arm is reported with the gate reading, so that Eugene sees how much of each arm
   rests on the tolerance. It is reported and read by no condition (no new threshold).
3. This is the third run on the same 6 development episodes. They were used for form only.

## 6. Cost

Prices: USD 4 / 20 per million tokens, the row of ADR-072 §9, still not read in the console.

| Part | USD | Basis |
|---|---|---|
| Spent: first and second pilot | 0.77 + 0.80 = about 1.57 | the brief's figures |
| Third pilot | about 0.8 expected; at most 1.8 | the two pilots; the bound of ADR-074 §3 |
| Main run, expected | about 21.5 | the brief's figure |
| Main run, the most the caps allow | 30.4 | ADR-074 §3, unchanged |
| **Sum, at most** | **1.57 + 1.8 + 30.4 = about 33.8** | arithmetic |

**The ceiling stays USD 60.** No cap, factor or constant of ADR-074 §3 changes: the request is the same.

## 7. D6: the third pilot

- `--pilot` on the commit that holds `KB-11s`: the same 6 development episodes (the plan is a fixed
  function of the episode file; `KB-13` compares the ids with both earlier pilot files). 12 calls, new
  files outside the repository; the earlier pilots' files are kept.
- **The pass rule is the one of ADR-074 §4, unchanged:** every one of the 12 calls has a record, and at
  most 1 of the 6 records of each arm is lost to form. The runner prints `pilot form check: PASS` or
  `FAIL`.
- The person also writes down the two `dropped keys arm` lines.
- **After a pass:** Eugene is told the dropped-key counts, any answer lost and any answer at the cap
  before step 7; then the console price, then step 7.
- **After a fail:** stop before step 7 and report the reasons per arm and the dropped-key lines. A
  fourth pilot is a new architect pass.
- It is a form check. Its verdicts are not scored, not reported as a result and change nothing. No test
  episode is read.

## 8. The tasks

`KB-11s`: qa-engineer, on `origin/main`, depends on `KB-11q`, `files_scope`
`tests/research/kb_eval/run_ab.py` and `tests/research/kb_eval/test_run_ab.py` (qa-engineer's row
`tests/`). No paid call: every `LlmGateway` in a test gets the fake provider. One existing test changes:
`test_answer_with_evidence_refs_under_checks_is_schema_in_both_arms` asserted the behaviour this ADR
ends; it is replaced by a test of the new one.

`KB-13` (still `todo`, `attempts` 0), amended: it depends on `KB-11s`; step 0 checks that the function
is on main; the cost sum names both pilots; step 6 is the third pilot with new file names; the report
and one acceptance line carry `answer_reading` and `dropped_check_keys`.

**Not done by the architect:** the commit with the trailer `agent-role: architect`. The architect has
no shell in this session. The orchestrator commits `docs/architecture/ADR-072*`, `ADR-074*`, `ADR-075*`
and `.agents/tasks.json` with that trailer.

## 9. Consequences and open points

- The runner gains one pure function, two constants for the names, one changed branch, one changed line
  in `m5_claims`, two meta keys and one stderr line per arm.
- Open, for people (none is a task):
  1. **The product finding.** The agronomist's model, asked through a tool with `tool_choice` `auto`,
     adds a key the schema forbids in every answer of one arm. F1 use of `AlertCheck` would lose those
     answers. Whether `Check` should allow `evidence_refs`, or the provider should enforce the schema,
     is for the architect and backend-engineer after the gate reading.
  2. The go of gate `KB-G1` was given on about USD 16 to 17; the sum is now at most about USD 33.8 under
     the same ceiling (ADR-074 §8 item 1 said 33). The architect wrote no gate row.
  3. The console price is still read by Eugene before step 7.
