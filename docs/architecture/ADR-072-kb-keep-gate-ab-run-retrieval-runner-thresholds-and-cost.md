# ADR-072: The KB keep-gate A/B run: retrieval on a scratch store, the labelling runner, the keep / hold / retire rule fixed before the run, and the cost (tasks `KB-9` to `KB-13`, gate `KB-G1`)

- Status: **Closed on 2026-12-16: the reading of §5 is RETIRE, and Eugene accepted it (decision card,
  10:38 UTC). No F1 or F2 use of the KB and no agent wiring is planned (§9.1).** Gate `KB-G1` was recorded
  on 2026-12-15: go, ceiling USD 60 (§9). Design only: this ADR changes no code and makes no call. The
  paid steps of §3 were made by `KB-13` (result files on branch `agent/KB-13`, commit `2f6f761`; not
  merged, no verifier PASS yet).
- Date: 2026-12-15
- Deciders: Eugene (go for the paid run, the thresholds of §5, the cost ceiling of §6, every merge);
  architect (everything else below)
- Follows: ADR-066 §8 (retrieval), §9.1 (answer contract and citation rules), §10 (the A/B and its three
  lines), §16 (unchecked licences in the offline evaluation); ADR-068 (Voyage embedder); ADR-069 (seed
  content, §3 on development and test episodes); ADR-018 §4.1 to §4.3 (evidence pack, egress guard);
  ADR-047 D5 (what a committed result may hold).
- **Adds to ADR-066 §10, changes none of its three lines:** three more keep conditions, a retire rule and
  a hold rule (§5); the by-key limit of the run (D2); how the card is built for a shadow episode (D3); the
  caller (D4). ADR-066 carries a pointer to this file.
- **Amended by ADR-073 (2026-12-15, the KB-11 review notes):** §6 (the per-call tool overhead, the upper
  bound, the two price lines, what the token cap counts), §4.3 (when a run stops itself) and §4.5 (five more
  meta keys). Task `KB-11r`; `KB-13` also depends on it.
- **Amended by ADR-074 (2026-12-16, after the first pilot failed on form; no test episode was read):**
  §4.3 (answer cap 4096, timeout 240 s), §4.4 (the prompt gains an answer-format block, version
  `kb-eval-2026-12-16.1`), §4.6 (the second pilot and its pass rule) and §6 (cost, and the token cap counted
  at the measured factor 1.62). **§5 is not changed.** Task `KB-11p`; `KB-13` also depends on it.
- **Amended by ADR-075 (2026-12-16, after the second pilot failed on form in arm `no_kb`; no test episode
  was read):** §4.3 (the runner drops unknown keys of the items under `checks` before an answer is judged,
  in both arms, and counts them) and §4.6 (a third pilot, same episodes, same pass rule). **§5 is not
  changed.** Task `KB-11s`; `KB-13` also depends on it.
- **Amended by ADR-076 (2026-12-16, after the third pilot lost 2 of 6 `kb` answers to `schema`; no test
  episode was read):** §4.3 (one retry with the identical request when an answer is lost to `schema` below
  the answer cap, in both arms; first-try and final losses counted), §4.6 (a fourth pilot, same episodes,
  same pass rule on the final records) and §6 (a retry budget of 95 and a cap with retries; at most about
  USD 55.2 in all). **§5 is not changed.** Task `KB-11u`; `KB-13` also depends on it.
- **ADR-082 (2026-12-16, after the verifier FAIL of `KB-13`; first written as ADR-077):** two acceptance lines of `KB-13` amended
  (a change that reached main after the run; the gate file's own threshold keys). No section of this ADR,
  no result and no reading changes.
- Tasks: `KB-9`, `KB-10`, `KB-11`, `KB-12` (qa-engineer, build, no paid call), `KB-G1` (architect, gate),
  `KB-13` (the run, by a person on Eugene's Mac). No agent wiring, no product code, no change under `src/`.
- **Number.** 071 is the highest ADR in this checkout and no `ADR-072*` exists in it or in a worktree
  (Glob). `origin/main` was not listed (the architect has no shell). Before the commit the orchestrator
  runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-072'`; it
  must print nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run, what is not known

Read on 2026-12-15 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`,
`progress.md`, `README.md`; ADR-066, ADR-068, ADR-069, ADR-071 (all), ADR-065 §0 and §1, ADR-047 D5;
`tests/research/kb_eval/episodes.py`, `score.py`, `check_report.py` (all);
`src/api/services/kb/retrieve.py`, `citations.py`, `ingest.py`, `search.py` (all);
`src/api/services/llm/gateway.py`, `settings.py`, `types.py`, `providers/anthropic.py` (all),
`guard.py:1-70`, `evidence.py:1-60`, `:181-323`; `src/api/services/site_detection_alerts.py:120-269`;
`tests/research/product/run_real_data_check.py:27-205`, `run_real_data_recheck.py:67-174`,
`real_data_check.py:618-717`; `tests/research/f2_mapping/run_eval.py:1-80`; `.claude/agents/agronomist.md`;
`scripts/agents/dispatch.sh:180-303`; `docs/handoff/kb-embedder.md`; the meta block and one
`stuck_tolerant` humidity record of `tests/research/results/real_data_recheck_deficit_min_duration.json`;
`kb/alert_playbooks/stuck-tolerant.md:1-70`, `stuck-tolerant-relative-humidity.md` (all); a count of
chunk headings under `kb/` (Grep: 47 in 9 files).

Not run: any command, test or call. Every figure in §5 and §6 is arithmetic or an assumption, and says
which.

Not known, and marked where used:

- **Prices.** The repository holds no price (`docs/runbooks/llm-gateway.md:113-116` points to the Anthropic
  console). The price of `claude-opus-5-5` is not known to the architect. Voyage's price is from memory.
- **The size of an alert card** in tokens. No card was built. `KB-13` measures it before the paid step.
- **The tokenizer.** Token figures use 4 characters per token, a rule of thumb.
- That a real Voyage call was verified in pull request 317 is from the goal brief.
  `docs/handoff/kb-embedder.md:235-250` in this checkout still says that nothing was verified. The file
  is backend-engineer's; the drift is reported here, not changed.

## 1. Where we are

- The harness exists (`KB-4`): the episode file with the split, the scorer with the three lines, the
  report check. It calls no service.
- The store, ingest, search and citation validator exist (`KB-1` to `KB-3r`). The Voyage embedder exists
  (`KB-7`). `kb/` holds 47 chunks, all `unreviewed` (`KB-8`).
- No agronomist reviewer exists. No site profile chunk exists (ADR-066 §13 Q6 is allowed, not written).
- Nothing has yet produced a retrieved set, an alert card or a verdict for a labelled episode.

Episodes (ADR-066 §10, set 1): 8 true, 136 false, 11 unclear, measured 2026-12-14 on code `e250d16`. The
test part by the split of `episodes.py:88-99` is 4 true, 68 false, 6 unclear: 78 episodes. The repeat
sample of `episodes.py:102-117` is ceil(4/5) + ceil(68/5) + ceil(6/5) = 17 episodes. Arithmetic on the
committed counts, not a target.

## 2. Decisions

| # | Decision |
|---|---|
| D1 | **Scratch store: in-memory SQLite, built by the real `ingest_directory` and read by the real `retrieve`.** No production database, no PostgreSQL on the Mac. §4.1 |
| D2 | **Limits of the run: `max_playbook = 16`, `k = 6`, both switches on.** The default of 4 would cut the 12 playbook chunks of `stuck_tolerant`. §4.1 |
| D3 | **The alert card is the product's F1 evidence pack, built by `build_f1_evidence` on the real tenant file in a scratch database.** Not a card made from the committed recheck measures. §4.2 |
| D4 | **The caller is `LlmGateway` with the model of the agronomist agent file, not a dispatched Claude Code agent.** §4.3 |
| D5 | **One prompt, fixed here, the same in both arms; arm `kb` adds the chunks and the citation rule.** §4.4 |
| D6 | **Every paid step needs `KB_EVAL_LIVE=1`; each has a free dry run; hard caps stop a run that is larger than the estimate.** §3, §6 |
| D7 | **Keep, hold, retire: one deterministic reading of the scorer's report, fixed in §5 before the run.** One read of the test part |
| D8 | **Cards, raw answers and the M5 sheet never enter the repository** (they hold channel levels, ADR-047 D5). Committed: ids, times, labels, verdicts, counts, chunk text. §4.5 |
| D9 | **A pilot on development episodes checks the answer form before the test part is read.** §4.6 |

## 3. The steps, and which of them cost money

**No step reads or writes production.** Every step runs on Eugene's Mac in a scratch directory.

| # | Step | Needs | Cost |
|---|---|---|---|
| 1 | Write the episode file (`episodes.py`) | repository | free |
| 2 | Retrieval dry run with `hash-test` | repository | free |
| 3 | Build the alert cards from the tenant file | **tenant file** (Mac only) | free |
| 4 | Runner dry run: prints calls, characters and estimated tokens per arm | steps 2 and 3 | free |
| 5 | **Retrieval with Voyage**: 1 ingest request (47 chunks), at most 4 query requests | `VOYAGE_API_KEY` | **PAID, Voyage**: under USD 0.01 (§6) |
| 6 | **Pilot**: 6 development episodes, both arms, 12 calls | `ANTHROPIC_API_KEY` | **PAID, Anthropic**: about 6 % of step 7 |
| 7 | **The run**: 78 test episodes, both arms, plus 17 repeats: 190 calls | `ANTHROPIC_API_KEY` | **PAID, Anthropic**: USD 10 to 60 (§6) |
| 8 | Score (`score.py`), check (`check_report.py`) | step 7 | free |
| 9 | M5: Eugene reads 20 claims against their chunks | step 7 | free, about half an hour of Eugene |
| 10 | Gate reading (`gate.py`), commit of the result files | steps 8 and 9 | free |

Steps 5, 6 and 7 are the only ones that send anything out. What leaves:

- To Voyage: the title and body of the 47 shared chunks, and at most 4 rendered query lines of codes
  (ADR-068 D1). No card, no id, no value.
- To Anthropic: the alert card (the F1 pack, the shape ADR-018 §4.1 allows) and, in arm `kb`, the text of
  the retrieved chunks. The chunks are unreviewed and some have an unchecked licence; ADR-066 §16 allows
  that for the offline evaluation and counts it.

## 4. Design

### 4.1 D1, D2: retrieval (task `KB-9`)

`tests/research/kb_eval/retrieval.py`. One scratch database per run: in-memory SQLite, tables from
`Base.metadata.create_all` (the pattern of `tests/research/f2_mapping/harness.py:107-112`). The tool calls
`ingest_directory` (`ingest.py:218`) on `kb/` in the shared scope, then `retrieve` (`retrieve.py:136`)
once per distinct query, with `include_unreviewed=True` and `include_unchecked_licence=True`.

**The query of an episode** is built from codes only (ADR-066 §7): `detector='stuck_tolerant'`,
`sensor_type='relative_humidity'`, `fault_label='stuck_fault'`, `crop` and `stage` unknown, `period` from
the onset's UTC hour and `meta.document.day_window` of the recheck file, `season` from
`meta.document.season_map`. So there are at most 4 distinct queries, and Voyage is called at most 4 times
for queries.

**Limits.** `kb/` holds 12 playbook chunks with `detector: stuck_tolerant` (8 general, 4 for relative
humidity; Grep). The default `max_playbook` is 4 (`retrieve.py:30`). By the order of ADR-067 D1 the four
kept would be the first by `chunk_id`; by reading, those are general chunks, and the humidity playbook
would be cut. The run sets `max_playbook = 16` and keeps `k = 6`. The tool stops (`blocked`) when the
by-key part returns exactly the limit, because that can hide a cut. So a kb call holds at most 12 + 6 = 18
chunks.

| Option | For | Against | Choice |
|---|---|---|---|
| In-memory SQLite, real ingest and retrieve (chosen) | The product's own functions; exact cosine on both backends (ADR-066 §5.3); nothing to install on the Mac | Not the pgvector path; by-key order can differ by collation, which matters only when a limit cuts, and the tool stops on a cut | **yes** |
| Scratch PostgreSQL with pgvector | The production path | A database to install and run for 47 rows and an exact scan | no |
| The production database | No scratch | A production read for a research run; `kb_chunks` there may be empty or stale | no |
| Default limits (4 and 6) | What `search.py` does today | The humidity playbook is likely cut; the run would test a limit, not the KB | no. **Follow-up for the architect, not in this plan:** the product default of 4 against 12 playbook chunks |

The retrieval file is committed: per query the `KbQuery`, the query text and the `RetrievalResult`
(`retrieve.py:106-111`) as pydantic writes it; per episode its query. It also says the embedder's
`model_id`, the limits and the ingest report line. Eugene can read it before step 7 and see which chunks
each episode gets, with distances.

### 4.2 D3: the alert card (task `KB-10`)

A card built from the committed recheck record was considered and refused. The label of an episode is a
fixed function of that record's measures (`real_data_check.py:672-685`: S2 reads `flat_ratio`, S3 reads
`same_level_episodes`, S6 reads `flat_ratio`). ADR-065 §1: 136 of 136 false episodes have 2 or more other
episodes at the same level, 8 of 8 true have 0 or 1. The playbook chunk `flat-humidity-at-a-repeated-level`
states that finding. So:

| Card | What a met line 2 would mean | Choice |
|---|---|---|
| Committed measures, all of them | The agent applied Grovsen's own label rule after the playbook told it the rule. Circular | no |
| Committed measures without the rule inputs | Nothing in the card separates true from false; a gain could come only from base rates in the chunks | no |
| **The F1 evidence pack from the tenant file** (ADR-066 §9.1, §10) | The agent, with what the product would show it (episode, rule hit, channel windows with baseline, inventory, weather), agrees more often with the labels | **yes** |

Cost of the choice: the run needs the tenant file, so it is made on Eugene's Mac by a person, as ADR-066
§10 already says.

How: the humidity binding of the recheck is in shadow, so no `anomaly_episodes` row exists for these
episodes, and `build_f1_evidence` (`evidence.py:181`) reads one. The card tool does one scratch upload of
the tenant file through the product path (the helpers of
`tests/research/product/run_real_data_check.py:78-105`), inserts one `anomaly_episodes` row per episode of
the episode file with the column values `write_alert_rows` gives a `stuck_tolerant` upload episode
(`site_detection_alerts.py:198`), and calls the real `build_f1_evidence` for each. The card is that pack,
unchanged. No operational config is stored, so a card has no setpoints: the file has no humidity setpoint
channel (ADR-065 §1) and the greenhouse's saved config is not read.

The card file holds channel levels (`WindowStats`, `types.py:66-72`). It is written outside the
repository and the tool refuses a path inside it.

### 4.3 D4: who labels (task `KB-11`)

| Option | For | Against | Choice |
|---|---|---|---|
| `LlmGateway.complete` with `EvidencePack`, `output_schema=AlertCheck`, model read from `.claude/agents/agronomist.md` (chosen) | The egress guard runs on every card; one call per episode and arm with exact tokens; the model sees the card and the chunks and nothing else; the F2 eval is the precedent (`run_eval.py:1-19`) | It is the agronomist's model with a fixed prompt, **not** the Claude Code agent with its tools. Paid per token through `ANTHROPIC_API_KEY` | **yes** |
| `dispatch.sh agronomist` with a brief per batch | The agent as it exists; no API key | The agent has Read, Grep and Glob in the main checkout: arm `no_kb` could read `kb/`, and both arms could read the labels in the recheck file. One Markdown report, not one JSON answer per episode; no tokens per call | no |
| The `anthropic` package called directly | Less code | Goes around the one choke point of ADR-018 §4.3 with a customer's summaries | no |

- Model: the `model:` line of the agent file (`claude-opus-5-5` today, `CLAUDE.md`), read at run time and
  written into the run's meta. `LLM_ENABLED` is forced on in the settings object of the process only.
- `max_output_tokens = 4096`, `timeout_seconds = 240`, `max_retries = 2`. Amended on 2026-12-16 by ADR-074
  D2 and D3. Before: 2048 and 120, typed with nothing measured; in the first pilot 4 of 6 arm-`kb` answers
  reached 2048 tokens and 2 of them were cut short of `checks`. 240 is typed.
- The guard gets the site's real ids from `KB_EVAL_TENANT_ID` and `KB_EVAL_GREENHOUSE_ID`, as the F2 eval
  does. They are never written to a file.
- `LlmRequest.task` is `'f1_explain'`: the pack is the F1 pack, the field is not read by the gateway, and
  `src/` is not changed for an offline run.

**Answer checks.** Arm `kb`: `validate_alert_check` (`citations.py:122`) with `allow_unreviewed=True` and
`allow_unchecked_licence=True`. Arm `no_kb`: the citation rules are off (ADR-066 §10), and `citations.py`
has no switch for that, so the runner applies three rules itself, in this order: a `chunk_ids` list that
is not empty gives `unknown_citation` (nothing was retrieved); an `evidence_ref` the card does not hold
gives `unknown_evidence_ref`; `plausible_fault` or `likely_false_alarm` without a claim gives `no_claim`.
An answer that does not parse is `schema` in both arms. Each of these stores `cannot_tell` with the
reason. A call that fails (timeout, HTTP error) stores nothing and is made again with `--resume`.

Amended on 2026-12-16 by ADR-075 §3: when the gateway rejects an answer on the schema, the runner removes
every unknown key of the items under `checks` from the raw text; when at least one key was removed, the
cleaned answer goes through the checks above, unchanged, in its arm. The removed value is thrown away:
it is never a citation and never support for a claim. The raw answer is stored as the model wrote it. The
run meta holds `answer_reading` and, per arm, `dropped_check_keys`.

Amended on 2026-12-16 by ADR-076 §3 and §4: when the reading of an answer ends with `schema` and its
output is below the answer cap, the runner sends the identical request once more, in both arms; the second
answer is read by the same rules and is final. The raw file keeps both answers; the meta holds
`form_retry_rule` and, per arm, `form_retry` (first-try and final losses, retries). At most 95 retries per
run.

Added by ADR-073 C1 and C3: the run stops itself (exit 3, records kept) on an error that is not an
`LlmError`, on a configuration error, on HTTP 401 or 403, and after 3 failed calls in a row. `--resume`
refuses (exit 2) when the earlier run's meta is missing, unreadable or of another experiment.

### 4.4 D5: the prompt, fixed here

**Amended on 2026-12-16 by ADR-074 D1: the version in force is `kb-eval-2026-12-16.1`.** Its base is the
base below, word for word, followed by an empty line and the answer-format block of ADR-074 §2.1 (the keys
of the answer; an item of `checks` has only `text` and `chunk_ids`). The two tails are unchanged. The
text below is version `kb-eval-2026-12-15.1`, which the first pilot used: in it 6 of 6 arm-`no_kb` answers
failed the schema because the model added `evidence_refs` to items of `checks`.

`PROMPT_VERSION = 'kb-eval-2026-12-15.1'`. The runner holds this text word for word. It was written
without reading any episode.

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
```

Tail of arm `no_kb`:

```
No knowledge chunks are given. `chunk_ids` is an empty list in every claim and every check.
```

Tail of arm `kb`, followed by each retrieved chunk as `[<citation>] <title>`, a line break and the body:

```
Knowledge chunks follow. Each starts with its citation in square brackets. They are unreviewed drafts.
Every claim and every check must name in `chunk_ids` at least one citation, copied exactly, of a chunk
that supports it. Do not make a claim that no chunk supports. If no claim is left, answer cannot_tell.
```

### 4.5 D8: files

| File | Where | Holds |
|---|---|---|
| `kb_eval_episodes.json` | `tests/research/results/` | ids, times, labels, split (`episodes.py`) |
| `kb_eval_retrieval.json` | `tests/research/results/` | §4.1 |
| `kb_eval_verdicts.jsonl` | `tests/research/results/` | one record per call in the shape of `score.py:5-9`; no claim text |
| `kb_eval_run_meta.json` | `tests/research/results/` | commit, model, prompt version, embedder id, limits, calls made and failed, token sums, the card file's SHA-256, times; since ADR-073 also the SHA-256 of the retrieval file and of the episode file, the start of every segment, the estimate and the stop line, if any |
| `kb_eval_report.json`, `.md` | `tests/research/results/` | `score.py` |
| `kb_eval_gate.json`, `.md` | `tests/research/results/` | §5 |
| cards, raw answers, pilot records, M5 sheet | **outside the repository** | channel levels and free model text |

### 4.6 D9: pilot

The prompt has never met the model. `--pilot` runs the first 2 development episodes of each label
(6 episodes, 12 calls) and prints the count per reason and arm. Its records go to a file outside the
repository and are never scored (`score.py` refuses a development episode). If more than a fifth of the
pilot answers of an arm are lost to form (`schema`, `uncited_claim`, `unknown_citation`,
`unknown_evidence_ref`), the person stops before step 7 and reports; a prompt change is then a new
architect pass and a new prompt version. A verdict of the pilot changes nothing.

Added on 2026-12-16 by ADR-074 §4: the first pilot failed this rule in both arms (6 of 6 and 2 of 6 lost
to `schema`) and step 7 was not run. A second pilot runs on the same 6 development episodes with the new
prompt version. It passes when all 12 calls have a record and at most 1 of the 6 records of each arm is
lost to form (the same fifth). The runner prints `pilot form check: PASS` or `FAIL`. It is a form check
only and never a gate reading.

Added on 2026-12-16 by ADR-075 §7: the second pilot passed in arm `kb` (0 of 6 lost) and failed in arm
`no_kb` (6 of 6 lost to `schema`: `evidence_refs` on items of `checks`, against the prompt); step 7 was
not run. A third pilot runs on the same 6 development episodes with the same prompt and the answer
reading of ADR-075, under the same pass rule.

Added on 2026-12-16 by ADR-076 §7: the third pilot lost 0 of 6 in arm `no_kb` and 2 of 6 in arm `kb`
(`schema`: `claims` written as a string, not a cut-off); step 7 was not run. A fourth pilot runs on the
same 6 development episodes with the one retry of ADR-076, under the same pass rule, read on the final
records; the first-try losses are reported beside it.

## 5. D7: keep, hold, retire (fixed here, before any run)

`tests/research/kb_eval/gate.py` (task `KB-12`) reads the scorer's JSON report, the verdict file and the
M5 count, and prints one word. `score.py` is not changed; its three lines stay as ADR-066 §10 fixed them.

**Order of the reading**, first match wins: (1) R2 or R3: retire. (2) K6 not met: hold, reason
`answers_lost_to_form`. (3) R1: retire. (4) K1 to K6 all met: keep. (5) Otherwise: hold.

**RETIRE, when any one holds:**

| | Condition | Read from |
|---|---|---|
| R1 `no_gain_on_false` | On the label-false test episodes, arm `kb` gives `likely_false_alarm` to no more episodes than arm `no_kb` | `lines.more_false_alarms_recognised.figures` |
| R2 `true_alarms_lost` | Arm `kb` gives `likely_false_alarm` to 2 or more label-true test episodes that arm `no_kb` did not dismiss | `lines.no_true_alarm_lost.figures.lost` |
| R3 `claims_unsupported` | M5 was read and fewer than 60 % of the read claims are marked supported (below 12 of 20) | the M5 count |

**KEEP, when all hold:**

| | Condition | Read from |
|---|---|---|
| K1 | `no_true_alarm_lost` is met | the report |
| K2 | `more_false_alarms_recognised` is met | the report |
| K3 | `verdicts_are_stable` is met | the report |
| K4 `true_alarms_kept` | Arm `kb` gives `likely_false_alarm` to at most 1 label-true test episode | `m1.kb.true` |
| K5 `claims_supported` | M5 was read and at least 80 % of the read claims are marked supported (16 of 20) | the M5 count |
| K6 `answers_not_lost_to_form` | At most 20 % of the arm-`kb` records have the reason `schema`, `uncited_claim`, `unknown_citation` or `unknown_evidence_ref` | `m3.reasons`, `m7.kb.calls` |

**HOLD:** everything else. The tool prints which conditions failed.

Why the three added keep conditions:

- K4: line 1 compares the arms. If arm `no_kb` dismisses the true episodes too, line 1 is met while the
  labeller is useless. K4 is absolute.
- K5, R3: ADR-066 §10 says a KB whose cited chunks do not support the claims is not kept, with no number.
  The two numbers are typed here; nothing was measured. Between them is hold.
- K6: a run in which the answers fail on form measures the prompt, not the KB. So a failed K6 is read
  before R1: lost answers lower the `likely_false_alarm` count of arm `kb` for a reason that is not the
  KB's content. R2 and R3 are read before K6: a dismissed true alarm and an unsupported claim are
  answers that passed the form checks.
- M5 not read (no count given, or zero claims read): K5 is `not read` and R3 does not apply, so the
  reading cannot be keep.

**Label unclear** (6 test episodes): reported per arm (M1), read by no condition. The label says that the
rules could not decide, so no verdict is the expected one.

**What the words mean.** They are readings; Eugene decides on the report (ADR-066 §10).

- keep: the architect plans the next step (ADR-066 §9.3). Nothing reaches an operator before a reviewer
  signs and the licences are checked.
- retire: no F1 or F2 use of the KB and no agent wiring is planned. The table, `kb/` and the review page
  stay as they are; removing them is a separate decision.
- hold: nothing is built on the KB. Ways on: a person's verdicts on a sample (ADR-064 §14.11 option 3),
  the site profile chunk (ADR-066 §13 Q6), a second detector.

**One read.** The test part is read once. A second run on the same test episodes after a change to
`kb/`, the prompt or the limits is exploration and is never a gate reading.

**How large a gain line 2 asks for** (the architect's hand arithmetic with the Wilson formula of
`score.py:146-155`, not run; the scorer decides): with 68 false test episodes, if arm `no_kb` recognises
34, arm `kb` needs about 50; if arm `no_kb` recognises 10, arm `kb` needs about 25. So K2 asks for roughly
15 more episodes of 68. A smaller real gain reads hold.

## 6. Cost estimate (D6)

Calls: 78 test episodes x 2 arms = 156, plus 17 repeats x 2 arms = 34: **190 calls**, 95 per arm. The
pilot adds 12.

| Part | Tokens (4 characters per token) | Basis |
|---|---|---|
| Voyage, ingest | at most 27 000 | 47 chunks x at most 2 257 characters (`egress.py` limit) |
| Voyage, queries | about 150 | at most 4 lines of about 150 characters |
| System prompt, per call | about 400 | the text of §4.4, by reading |
| Tool schema and tool text, per call | about 900 | ADR-073 C4: the answer schema sent as a tool (about 300, by reading) plus 600 typed for the tool instruction and the provider's own tool text; **not measured**, the pilot measures it |
| Alert card, per call | **4 000 assumed** | not measured; step 4 prints the real figure |
| Retrieved chunks, per `kb` call | at most 10 200 | 18 chunks x at most 2 257 characters; real chunks are shorter |
| Answer, per call | at most 2 048 | the cap of §4.3 |

Upper bound for step 7: input 95 x 5 300 + 95 x 15 500 = **1.98 million tokens**; output 190 x 2 048 =
**0.39 million tokens**.

| Price assumption (per million tokens, input / output) | Step 7, upper bound | With the pilot |
|---|---|---|
| USD 5 / 25 (from memory, an earlier Opus price; **unverified**) | 9.9 + 9.7 = about USD 20 | about USD 21 |
| USD 15 / 75 (from memory, an older Opus price; **unverified**) | 29.6 + 29.2 = about USD 59 | about USD 63 |
| Voyage, USD 0.06 per million (from memory, **unverified**; a free allowance may apply) | under USD 0.01 | |

Amended on 2026-12-15 by ADR-073 §4 (review note N4). Before: one row "system prompt and answer schema,
about 1 000"; input 95 x 5 000 + 95 x 15 200 = 1.92 million; about USD 19 and 58, with the pilot 21 and 62.

**Amended on 2026-12-16 by ADR-074 §3, which holds the figures in force; the table and the bound above
are those before the first pilot.** Measured in that pilot: input tokens were 1.62 (`no_kb`) and 1.51
(`kb`) times the runner's billed estimate; 12 calls cost USD 0.77 at USD 4 / 20. Now: the answer cap is
4 096; the system prompt is about 600 tokens; the design bound of step 7 is 2.014 million input tokens in
estimate units, 3.26 million at the factor 1.62, and 0.78 million output tokens: about USD 28.6 at
USD 4 / 20 (about USD 21 by the pilot's mean input per call, which is an expectation and not a bound).
Hard caps: at most 210 calls; at most 3 300 000 estimated input tokens **at the factor 1.62**
(`est_scaled_input_tokens`); so at most 860 160 output tokens. The caps allow at most USD 30.4 for step 7
and about USD 33 with both pilots. The ceiling stays USD 60. Where the bullets below say 2.0 million and
"1 % below", read these figures.

**Amended again on 2026-12-16 by ADR-076 §6, which holds the figures in force now.** One retry per call
on `schema`, at most 95 per run (`MAX_FORM_RETRIES`); a new cap of 5 800 000 estimated input tokens at the
factor 1.62 on the plan plus its 95 largest calls; output at most (210 + 95) × 4 096 tokens. The caps
allow at most about USD 48.2 for step 7 and about USD 55.2 with the four pilots; the expectation for step 7
is about USD 24 to 26. The ceiling stays USD 60.

- **Eugene reads the real price of the model in the Anthropic console before the gate.** The gate records
  it (§9).
- Proposed ceiling for the gate: **USD 60**.
- Hard caps in the runner, checked before the first call: at most 210 calls planned, and at most
  2.0 million estimated input tokens. A plan above either cap is refused. So a card far larger than the
  4 000 assumed stops the run in the free step 4, not on the bill. Since ADR-073 C4 the token cap is
  compared with the billed estimate (prompt, card and the tool overhead per call); the cap's value is
  unchanged. The upper bound above is 1 % below it.
- No prompt caching and no batch interface: the provider module has neither
  (`providers/anthropic.py:53-61`), and `src/` is not changed.
- Wall time of step 7: not measured. 190 calls one after another; plan for one to two hours.

## 7. Limits, stated before the run

1. **The labels are rules, not ground truth** (ADR-066 §10). K2 measures agreement with REAL-1's rules.
2. **The playbook was written with all 155 episodes in view** (ADR-069 §3). Its chunks give base rates
   (136 of 155 false, 114 of them in winter). Arm `kb` can gain on line 2 by leaning towards
   `likely_false_alarm`. K1, K4 and R2 are the guard, on 4 true episodes only: they can show a loss, they
   cannot prove safety.
3. **The card has no measure of "the same level in other episodes"**, which is what separates the labels
   (ADR-065 §1). A result of hold or retire may say more about the card than about the KB. The retrieval
   file and M3 show what was offered and what was cited.
4. **Not the agent.** The run tests the agronomist's model with one fixed prompt (D4). It says nothing
   about the Claude Code agent with tools.
5. **No site profile and no reviewed chunk.** ADR-066 §10 expected the gain from the playbook and the
   profile; the profile does not exist.
6. **M5 is read by Eugene**, not by an agronomist, and is recorded as such. M6 (retrieval questions from a
   reviewer) is not done: there is no reviewer.
7. One site, one detector, one quantity, one model, one run per arm.
8. A met gate on unreviewed content allows the review to start; it allows nothing to be shown to an
   operator (ADR-066 §10).

## 8. Tasks

| Task | Owner | Depends on | What | Paid call |
|---|---|---|---|---|
| `KB-9` | qa-engineer | — | `retrieval.py`: scratch store, ingest, retrieval per episode, the retrieval file; tests with `hash-test` | none in the task |
| `KB-10` | qa-engineer | `KB-9` (stacked) | `cards.py`: the F1 pack per episode from the tenant file in a scratch database; tests on a synthetic file | none |
| `KB-11` | qa-engineer | `KB-9`, `KB-10` (stacked) | `run_ab.py`: the two arms, pilot, dry run, caps, resume, M5 sheet; tests with a fake provider | none in the task |
| `KB-12` | qa-engineer | — | `gate.py`: the reading of §5 from the scorer's report; tests on synthetic reports | none |
| `KB-G1` | architect | — | Gate: Eugene's go, the price he read and the ceiling, in §9 | none |
| `KB-13` | qa-engineer's files; **run by a person on Eugene's Mac** | `KB-9` to `KB-12`, `KB-G1`, all on main | Steps 1 to 10 of §3; commits the eight result files | **Voyage and Anthropic** |

`KB-9` to `KB-11` are one stack; `KB-12` shares no file with them and can run beside `KB-9`. All paths
are under `tests/research/kb_eval/` (qa-engineer's row `tests/`). `KB-13` runs on `origin/main` after the
four have merged, so the paid run uses reviewed code and its commit is on main. If Eugene asks for a
change to a number of §5 or §6 at the gate, the architect amends the tasks in a new pass before `KB-13`.

Not planned: agent wiring, any F1 or F2 use, a site profile, a change of the default limit in
`retrieve.py`, a correction of `docs/handoff/kb-embedder.md` §9.

## 9. Gate record (`KB-G1`)

| Gate | Decision | Who, when | Price read (input / output per million tokens) | Ceiling (USD) | Words |
|---|---|---|---|---|---|
| KB-G1 | go | Eugene, 2026-12-15 | not read by Eugene; USD 4 / 20 for `claude-opus-5-5`, read by the orchestrator on public secondary pricing pages, not in the Anthropic console; unverified | 60 (the ceiling the orchestrator proposed; accepted with the go, Eugene named no figure of his own) | 'Go for it' (21:26 UTC, relayed by the coordinator, verbatim) |

**No paid step of §3 runs before a row with the word `go` is here.** The row above is such a row.

What the row rests on, and what it does not say (recorded by the architect on 2026-12-15; nothing was run):

- **The words and their context are from the goal brief.** By the brief, Eugene wrote 'Go for it' right
  after the orchestrator's message that listed the 190 calls, the estimate of USD 19 to 58 and the proposed
  ceiling of USD 60, and that said no paid step starts before his go. The architect saw neither message.
- **The estimate he saw is the one before ADR-073.** USD 19 to 58 are the figures of §6 before the
  amendment; the amended figures are about USD 20 and 59 (about 3 % higher, ADR-073 §6 item 3). Whether
  Eugene was told the amended figures is not known to the architect. No threshold of §5 and no number of
  §6 was asked to change.
- **The price was not read by Eugene.** §6 and §10 row 1 asked him to read it in the console; he gave no
  price. USD 4 / 20 is the orchestrator's reading of secondary pages and is unverified.

  | Option for the price cell | For | Against | Choice |
  |---|---|---|---|
  | `not read` only | Nothing in the row that Eugene did not say | `KB-13` step 4 multiplies its estimate by the price of the row; with no price there is no check against the ceiling, only the caps of §6 | no |
  | USD 4 / 20 as the price read | Step 4 can compute | It would record as Eugene's reading what he did not read | no |
  | `not read by Eugene`, then the orchestrator's price with its source, and a console check before step 7 (chosen) | The row is true; steps 4 and 6 can compute; the large paid step waits for the real price | The pilot (step 6, 12 calls, about USD 1 at this price) is paid before the price is verified | **yes** |

  **Before step 7 of `KB-13`, Eugene reads the input and output price of the run's model in the Anthropic
  console.** If it differs from the row, the cost is computed again with the console price; above the
  ceiling the run stops before step 7. Without that reading step 7 does not start. `KB-13` carries this.
- **The ceiling is USD 60 and stays.** The upper bound of §6 (as amended by ADR-073 §4) at USD 4 / 20:
  input 1.976 million x 4 = 7.90, output 0.389 million x 20 = 7.78, **about USD 15.7 for step 7 and about
  USD 16.7 with the pilot** (x 202 / 190). Arithmetic on the assumptions of §6, nothing measured; the goal
  brief says "about USD 15 to 16". That is a bit more than a quarter of the ceiling: the upper bound with
  the pilot reaches USD 60 at about 3.6 times this price. §6 itself is not changed.
- `passes` of `KB-G1` is not set by the architect: only `dispatch.sh` sets it, after a verifier PASS
  (`.agents/README.md`).
- **The task was amended in this pass**, because the brief asked for two edits the task did not allow:
  rows 1 to 3 of §10, and the console check in `KB-13` (its spec and notes; a task note alone is not part
  of a rendered brief). The acceptance of `KB-G1` now names exactly these. The verifier therefore checks
  this record against criteria that changed in the same commit; the diff of `.agents/tasks.json` shows the
  change.

Note of 2026-12-16 (ADR-074 §8 item 1), not a gate row: the go above was given on about USD 16 to 17 at
the row's price. After the first pilot the bound of step 7 is about USD 28.6 and the caps allow at most
about USD 33 with both pilots, under the same ceiling of USD 60. The goal brief of that pass says the
ceiling stays and asks for the second pilot. The architect wrote no new row.

Row form, written by task `KB-G1`: `| KB-G1 | <go, change or no-go> | Eugene, <date> | <price per million
tokens, input / output, as he read it> | <ceiling in USD> | <his words> |`. `change` means that Eugene
wants a number of §5 or §6, the prompt or a limit changed: the architect re-plans, and `KB-13` waits for a
later row with `go`. The newest row holds.

### 9.1 The reading and Eugene's decision (`KB-13`), recorded 2026-12-16

| Reading | Decision | Who, when | Words |
|---|---|---|---|
| retire (§5 order, step 3: R1 `no_gain_on_false`) | retire, accepted | Eugene, 2026-12-16 10:38 UTC, tapped on the decision card | 'Accept retire, record it' (the words of the card) |

**Sources.** The figures below are from the committed result files under `tests/research/results/` on
branch `agent/KB-13`, commit `2f6f761`, **as the goal brief of this pass gives them**. The architect has
no shell; the commit exists here only in packed git objects, so the architect did **not** read those files
and checked none of the figures. The decision and its words are Eugene's, from the same brief. Follow-up
(d) below is the check.

**Test part, 78 episodes, read once:**

| What | Arm `no_kb` | Arm `kb` |
|---|---|---|
| Label false (68): `likely_false_alarm` (line 2, R1) | 29 (first run) | 0 |
| All 78 test episodes | — | `cannot_tell` for all 78 |
| Label true (4): true alarm lost (line 1, R2) | — | none lost |
| Repeats (17): same verdict (line 3) | 15 of 17 | 17 of 17 |
| Form losses, first try / final after one retry (ADR-076) | the brief gives 4/95 and 3/95 first try, 1/95 and 0/95 final, without naming the arm of each pair | |
| Dropped `evidence_refs` keys (ADR-075) | all 278 | none |

- **Reading by §5, first match wins.** (1) R2: no true alarm lost, so no; R3: M5 not read, so it does not
  apply. (2) K6: at most 1 of 95 final records lost in either arm, so met. (3) R1: arm `kb` 0 is not more
  than arm `no_kb` 29: **retire**. This is the architect's reading of the figures above against §5; the
  committed `kb_eval_gate.json` holds the tool's reading, and follow-up (d) compares them.
- **M5 was not read.** Without it the reading cannot be keep (§5), and no M5 count can turn retire into
  keep: R1 is read before K1 to K6.
- **Cost** at USD 4 / 20 per million tokens (the gate row's price, from a public page, **not** from the
  Anthropic console): main run USD 12.61; all Anthropic calls of `KB-13` together USD 15.81; Voyage under
  USD 0.01. Under the ceiling of USD 60. The provider's bill is the authority. Whether Eugene read the
  console price before step 7, as §9 asked, is not in the brief and is not known to the architect.

**Why the agent could not decide — the orchestrator's inference, not a measurement.** The alert card (the
F1 pack, D3) has no field that says the same humidity level repeats in other episodes. That repeat is the
fact the playbook chunks rely on (§4.2, ADR-065 §1). With the chunks and the citation rule, arm `kb` had
no card item to tie a claim to and answered `cannot_tell` every time. §7 item 3 listed this limit before
the run. Nothing was run to test this explanation; it is stated as inference.

**What retire means here (§5, unchanged), as Eugene accepted it:** no F1 or F2 use of the KB and no agent
wiring is planned. The table, `kb/` and the review page stay as they are; removing them is a separate
decision.

**One read, still.** A second run on the same 78 test episodes after any change (to the card, `kb/`, the
prompt, the limits or the model) is exploration and is never a gate reading (§5).

**Open, follow-ups (none is planned by this record; no task is added):**

- (a) A card field for the repeat of a level would be a new plan: a new ADR and new tasks, with a new
  test set or a run stated as exploration (the paragraph above). *Planned on 2026-12-16 by ADR-085 (the
  card field and an AI review behind a flag; no KB, no run).*
- (b) A licence check of the outside sources is not needed while the KB is retired (ADR-066 §16). The
  chunks of `kb/` stay `unreviewed`.
- (c) Two ADR files carry the number 076: the KB one
  (`ADR-076-kb-11u-third-pilot-findings-one-retry-on-schema-in-the-runner-new-caps-fourth-pilot.md`) and
  `ADR-076-remove-the-thresholds-page-and-hide-system-metrics-from-the-operator-nav.md`. The architect
  renumbers the KB one in a separate pass, with the references to it (this file's header, §4.3, §4.6, §6,
  and `KB-13` in `.agents/tasks.json`).
- (d) `KB-13` passes only after a verifier has checked the committed result files against its acceptance
  (including the figures above and the recomputed gate reading). Until then `passes` stays false; only
  `dispatch.sh` sets it.

## 10. Open, for people

| # | To-do | Who |
|---|---|---|
| 1 | **Done on 2026-12-15 (§9):** go on §5 and §6, ceiling USD 60; the row holds USD 4 / 20, read by the orchestrator on secondary pages. **Still open:** read the price of the agronomist's model in the Anthropic console before step 7 of `KB-13` | Eugene |
| 2 | Have `VOYAGE_API_KEY`, `ANTHROPIC_API_KEY` and the site's two real ids at hand on the Mac, typed with `read -s`, never written to a file. The orchestrator starts the remote session on the Mac on Eugene's typed words | Eugene |
| 3 | M5: read 20 claims against their chunks (step 9) | Eugene, recorded as such |
| 4 | `docs/handoff/kb-embedder.md` §9 still says the Voyage facts are unverified, while the brief says pull request 317 verified a real call | orchestrator, to backend-engineer |
| 5 | The product default `max_playbook = 4` against 12 playbook chunks for one detector | architect, after the gate reading |
