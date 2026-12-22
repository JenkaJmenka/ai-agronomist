# ADR-096: AG-3 Run 1, two arms (`with_repeats`, `no_repeats`) of the AI review on all 155 labelled KB-13 episodes (tasks `AG3-4`, `AG3-5`; supersedes the plan of `AG3-2`)

- Status: **Accepted as a plan, 2026-12-22.** Eugene approved the changed design on 2026-12-22 by tapping a card
  that held typed text (the goal brief calls it a "typed-card tap"). **That approval is of the plan. The paid step
  of `AG3-5` still needs Eugene's typed go words at run time** (ADR-094 §0 and `AG3-2`: a tap on a card is not a
  go for a paid call). The go is asked after the free steps, so it can quote the measured dry-run figures (§5.3).
- Date: 2026-12-22
- Deciders: Eugene (the changed design (a) to (f) of the goal brief; the go; the price; every merge); architect
  (everything below)
- Supersedes: ADR-094 §2 D4 and D5, §3 item 3, §4.2, §4.4, §4.5 and §6 row `AG3-2` (the one-arm run with 95 calls on
  the 78 test episodes). `AG3-2` is never run; its record stays with a note (§10).
- Keeps: ADR-094 D1 (the card tool, the arm-`full` document, the link), D2 (the product's request), D3 (the model
  of `.claude/agents/agronomist.md`), D7 (no production change); ADR-095 N1 to N6 (price in the resume identity and
  above 0, one token rule, `SPEND_NOTE`, imported helpers, error by class only, torn last line).
- Follows: ADR-072 §1 (the counts), §9.1 ("One read, still"), §10 row 2 (keys and ids typed with `read -s`);
  ADR-085 §3 and §5.1 (the `repeats` item and the prompt); ADR-047 D5 (what a committed result may hold).
- **Number.** Glob over `docs/architecture/ADR-*` and `**/docs/architecture/ADR-09[6-9]*` and
  `**/docs/architecture/ADR-1[0-9][0-9]*` (2026-12-22): the highest number is 095. There are no files at 096 to 199.
  Numbers with two files each: 018, 057, 061, 080, 081, 082 and **093** (ADR-093 `ag4-1-review-notes` and
  ADR-093 `episodes-overview-keeps-the-period`). 086 is unused here and stays unfilled. I could not list
  `origin/main` because I have no shell. Before the commit the orchestrator runs `git fetch origin && git ls-tree
  --name-only origin/main docs/architecture/ | grep 'ADR-096'`. It must print nothing. If it prints a path, this
  file takes the next free number and the tasks' references move with it.

## 0. What was read, what was not

Read on 2026-12-22 in the main checkout, with Read, Grep and Glob only: `CLAUDE.md`; `.agents/rules/common.md`,
`lessons.md`, `progress.md`, `README.md`; ADR-094 and ADR-095 (all of both), ADR-072 §1, §9, §9.1, §10,
ADR-074 (grep for the factor 1.62); `tests/research/ai_review_eval/run.py`, `cards.py`, `score.py` (all of
each), and the names of the tests in `test_run.py`, `test_cards.py`, `test_score.py`;
`tests/research/kb_eval/episodes.py` (all); `tests/research/kb_eval/run_ab.py:751-763`;
`src/api/services/llm/ai_review.py:1-110`; `src/api/services/llm/types.py:140-207`; the tasks `AG3-1`, `AG3-2` and
`AG3-3`; `scripts/agents/tasktool.py:36-115`.

I ran no command, test or call. I do not know: the size of a card in tokens (still not measured in this
checkout); whether the files of AG3-1 and AG3-3 on `origin/main` equal the ones read here (the goal brief says
they are merged); the console price.

## 1. The question, and why this is exploration

ADR-094 asked whether, with `repeats` on the card, the model calls the label-false episodes false alarms. ADR-094
§1 also warned that any agreement is **partly by construction**. REAL-1's rule S3 labels an episode false when
enough other episodes rest at its level, and `repeats.same_level.count` counts nearly the same thing. A model that
copies that count agrees with the labels without knowing greenhouses. **Run 1 separates the two with a control
arm.** It uses the same episodes, the same product prompt and the same answer form. The only difference is that
the card has no `repeats` item, so the model cannot copy rule S3.

**Exploration, never a gate reading.** No keep, hold or retire word is computed. No threshold is set, and no
decision on `LLM_AI_REVIEW_ENABLED` follows by rule. Eugene reads the figures.

**Both parts of the episode file are read, dev and test.** ADR-072 says the test part is read once. That rule
exists for the keep-gate: one gate reading on a part that nothing was tuned on. KB-13 already used up that
reading (ADR-072 §9.1). Any later run on the same 78 test episodes is exploration, and this run says so. It also
reads the 77 dev episodes the same way, through the same card tool and the same request, so that the counts rest
on 155 episodes and not 78. **The consequence is stated here: after Run 1, neither part of this episode set can
carry a gate reading of the AI review.** A later gate needs a new episode set, for example operator verdicts
(ADR-085 §8 row 1) or another site or period.

**The verdicts are provisional labels from an AI review.** They are stored under the key `agent_provisional`,
and in every place they appear they are marked "AI review, not a human label and not ground truth". They are
**never merged** with REAL-1's rule labels or with human labels (operator verdicts in `episode_verdicts`, or any
later hand label). §6 says how this is enforced.

## 2. Decisions

| # | Decision |
|---|---|
| D1 | **Two arms, same episodes, same request.** Arm `with_repeats` sends the card as ADR-094 builds it. Arm `no_repeats` sends the same card with the `repeats` item left out (`pack.model_copy(update={"repeats": None})`). Both use `AI_REVIEW_SYSTEM_PROMPT`, `AiReviewVerdict`, task `ai_review`, `validate_ai_review` and the answer cap of 1024. §3, §4.1 |
| D2 | **All 155 labelled episodes of the KB-13 episode file** (136 false, 8 true, 11 unclear), dev and test. The card tool builds and links cards for the dev episodes too. Run 2 (the repeat ask) is only for the 17 test-part episodes with `repeat: true`. §3, §4.2 |
| D3 | **Calls: 2 × (155 + 17) = 344.** `MAX_CALLS = 344`. §4.2 |
| D4 | **Cost: design bound about USD 18.5, expected about USD 11.5 to 15, at USD 4 / 20 per million tokens. `CEILING_USD = 20` for the whole run (both arms together), not per arm.** It is checked before every call against the spend of every record of both arms. §5 |
| D5 | **The run is split by arm.** The plan runs arm `with_repeats` in full, then arm `no_repeats`. A `--arm` flag limits a segment to one arm. The check before the first call uses each arm's own bound, not the whole run's. A stop at the ceiling keeps every finished record, and the report scores what was recorded. §4.3, §5.2 |
| D6 | **The verdicts are stored as `agent_provisional`** in their own committed file. It has no key that holds or names a label, and nothing writes to the episode file, the recheck file or any label store. §6 |
| D7 | **Report: per arm, per part (test, dev) and per rule label**, as goal item (e) lists. §7 |
| D8 | **A third arm (`repeats` plus fixed KB playbook text) is not in Run 1.** It is recorded as a later run that needs its own ADR, its own go and its own ceiling. §8 |
| D9 | **No production change.** No file under `src/`, `kb/` or `web/` changes, no flag changes and no Railway variable changes. Only `tests/research/ai_review_eval/` (AG3-4) and six result files (AG3-5) change. |

## 3. The cards (`cards.py`)

What changes from ADR-094 §3:

1. **Every labelled episode.** Both splits are read (today `load_test_episodes`, `cards.py:101-110`, keeps only
   `split == "test"`). An episode file with no episode, or an episode whose split is neither `dev` nor `test`,
   is blocked (exit 3).
2. **The link and the block rule cover all 155.** Any episode with no matching `stuck_tolerant` site row is
   blocked (exit 3) before any paid step, as before. The message gives the count per split.
3. **The facts file has one entry per episode** with a new key `split`, and its meta gets the counts per split.
   It still holds no level, width, reading or onset of another episode.
4. **`--compare-with`** (KB-13's cards) compares every episode. KB-13 built no main-run card for a dev episode, so
   dev episodes it lacks count as `missing`. The result is reported and stops nothing.
5. **One card file, with `repeats`.** The `no_repeats` card is derived in the runner (§4.1). It is not stored
   separately, so one SHA-256 covers both arms.

| Option for the `no_repeats` card | For | Against | Choice |
|---|---|---|---|
| **Drop `repeats` from the built pack in the runner (chosen)** | Same upload, same link, same every other item. `repeats` is numbered last (`evidence.py` module doc, ADR-085 §3.5), so no other ref moves. `to_json()` leaves a null `repeats` out (`types.py:183-194`), so the bytes are the pre-ADR-085 card. One card hash | The card the model sees is built by the test tool, not by `build_f1_evidence` alone | **yes** |
| A second card file built without the link | Built by the product's function end to end | A second upload. Without the link the pack still gets a `repeats` (source `anomaly_episodes`, ADR-094 §3), so it would not be "without repeats". Two hashes | no |
| KB-13's old cards | No build | Built without the arm-`full` document (ADR-094 §3), so the two arms would differ in more than `repeats`. No dev cards | no |

## 4. The runner (`run.py`)

### 4.1 Arms and packs

`ARMS = ("with_repeats", "no_repeats")`, in this order. For every episode, the `with_repeats` pack is
`EvidencePack.model_validate(card)`, as today. The `no_repeats` pack is that pack with `repeats` set to `None`.
The runner checks that the `no_repeats` refs equal the `with_repeats` refs minus the `repeats` ref, and refuses
otherwise. An answer in `no_repeats` that names the `repeats` ref is not in that pack, so `validate_ai_review`
makes it `unknown` / `ungrounded_output:unknown_evidence_ref`. That is the product rule, unchanged.

The egress guard runs before the first call on every pack of both arms: `run_ab.check_egress_all` is called once
per arm with an object whose `.packs` are that arm's packs. This is the duck typing ADR-095 N4 accepted. Each
call's input estimate is computed from the pack actually sent, so the estimates are per (episode, arm).

### 4.2 The plan

For each arm in `ARMS`: run 1 of every **test** episode by onset, then run 2 of every test episode with
`repeat: true`, then run 1 of every **dev** episode by onset. The test part comes first, so a stop leaves the
test part of an arm complete first. By the committed counts of ADR-072 §1 (measured 2026-12-14 on `e250d16`),
each arm has 78 + 17 + 77 = 172 calls, and the run has **344 calls**. This is arithmetic on committed counts, not
a target: the runner reads the plan from the episode file.

The runner refuses (exit 2, nothing called): a plan above `MAX_CALLS = 344`; a dev episode with `repeat: true`
(`episodes.py:139-140` never makes one); an episode without a card or with a card whose `repeats` is missing or
null; a split other than `dev` or `test`.

The verdict record gets one more key, `arm`. The keys are exactly `episode_id, arm, run, status, verdict,
confidence, unknown_reason, evidence_refs, input_tokens, output_tokens`. There is still no reason text. Note that
`run` in a record means the first or the second ask of one episode (1 or 2). "Run 1" in this ADR's title is the
name of the paid run.

### 4.3 Segments, resume, ceiling

- `--arm with_repeats|no_repeats` (optional) makes only the calls of that arm. Without it, both arms run in
  order. The meta, the verdict file and the raw file are **one set for the whole run**. A second segment is a
  `--resume` of the same experiment.
- The identity (ADR-094 §4.2, ADR-095 N1) gains `arms` (the list `ARMS`). A meta of the old one-arm runner
  therefore does not resume.
- **Before the first call of a segment, and in the dry run:** the bound of **every call of each arm on its own**
  (all 172 calls of that arm, from no spend) must be at or below `CEILING_USD`. Otherwise the run is refused (exit
  2, nothing called). This is a property of the plan and the cards, not of the spend: each arm could finish
  within the ceiling at worst-case output. The run's total bound and the recorded spend are printed, and neither
  is refused by itself (§5.2). Spend is held by the next rule.
- **Before every call:** the spend of every record of both arms plus this call's bound must be at or below
  `CEILING_USD`. Otherwise the run stops (exit 3, `stopped: ceiling`), and records and meta are kept. This is
  ADR-094 §4.3, unchanged, now over two arms.
- A ceiling stop is final for this run. A `--resume` after it stops again before any call, because the spend has
  not changed. Spending more needs a new ADR and a new go. The ceiling is not moved. Every other stop resumes as
  in `AG3-2` (exit 1, or exit 3 on a timeout, connection error, 429 or 5xx).
- The meta keeps its keys and adds `calls.planned_by_arm`, `calls.recorded_by_arm` and `by_arm` (per arm:
  `input`, `output` and `spend_usd`, using ADR-095's token rule). `spend_usd` stays the run total.

## 5. Cost

### 5.1 Estimate

The same basis as ADR-094 §4.3 (the card is assumed at 4 000 tokens and is not measured; factor 1.62 from
ADR-074 §3; price USD 4 / 20 per million tokens, read by the orchestrator on public secondary pages and not in the
Anthropic console):

| Per call | `with_repeats` | `no_repeats` |
|---|---|---|
| System prompt + tool schema and text | about 1 090 | about 1 090 |
| Card | 4 000 + about 130 for `repeats` | 4 000 |
| Billed estimate × 1.62 | about 8 460 | about 8 250 |

- Input: 172 × 8 460 + 172 × 8 250 = about 2.87 million tokens × USD 4 = **USD 11.5**.
- Output, design bound: 344 × 1 024 = 352 256 tokens × USD 20 = **USD 7.0**.
- **Design bound about USD 18.5** (per arm about USD 9.3 and USD 9.2).
- **Expected about USD 11.5 to 15:** answers are a verdict and at most three sentences. At a quarter of the cap
  the total is about USD 13.3, and at half the cap about USD 15.0. This is an expectation, not a bound.
- Wall time: not measured. 344 calls run one after another.

### 5.2 The thin margin, and why the check is per arm

The design bound is USD 18.5 against a ceiling of USD 20. It passes 20 when the average card is above about
**4 700 tokens (about 18 900 characters)**. One arm's own bound (172 calls, output USD 3.5) passes 20 only above
about 13 700 tokens a card. The card size has never been measured in this checkout. The step-2 line of `AG3-5`
prints it, and the dry run prints the real bounds.

| Option for the check before the first call | For | Against | Choice |
|---|---|---|---|
| Whole-run bound ≤ 20, else refuse (ADR-094 §4.3 as it was) | Never starts a run it could not finish at the worst-case output | Refuses the whole run when cards are a little larger than assumed, although expected spend is about USD 13 | no |
| **Each arm's own bound ≤ 20, else refuse; spend held only by the check before every call (chosen)** | Arm 1 can always finish within the ceiling at worst-case output. Arm 2 always starts and runs until it finishes or reaches the ceiling, and the check before every call holds the hard line. This matches goal item (d): a stop keeps finished records. A stop always leaves a `stopped: ceiling` line that the report can rely on (§7) | Arm 2 may stop part-way, so the two arms are compared on fewer episodes. The report counts the missing calls (§7) | **yes** |
| Recorded spend plus arm 2's bound ≤ 20 before arm 2 starts | Never starts an arm it might not finish | Refuses arm 2 outright although its expected spend fits. It leaves no ceiling stop, so the run's records cannot be scored as a stopped run | no |
| A ceiling per arm | Simple | Goal item (d) says the ceiling is per run, not per arm. It would double the possible spend | no |

### 5.3 The go

The orchestrator asks for the go after the free steps 1 to 3 of `AG3-5`. The message holds the measured counts,
the card size line, the dry-run bounds per arm and for the run, the expectation of §5.1, the ceiling of USD 20 per
run, and the sentence that this is exploration and that the verdicts are provisional AI labels. A console price
that Eugene gives is passed as `--price-input` / `--price-output` and becomes part of the identity (ADR-095 N1).

## 6. `agent_provisional`: stored apart, never merged

- **The file.** `score.py --out-provisional FILE` writes `ai_review_run1_agent_provisional.json`:
  `{"note": PROVISIONAL_NOTE, "exploration_note": ..., "source": {model, prompt_version, commit,
  episodes_sha256, cards_sha256, price_input, price_output}, "arms": {arm: one-line description},
  "agent_provisional": [{episode_id, split, arm, run, status, verdict, confidence, unknown_reason}, ...]}`.
  The list is sorted by (arm order, split, onset, run). `PROVISIONAL_NOTE` is exactly: `AI review, not a human
  label and not ground truth. Provisional labels from an AI review (ADR-096 section 6); never merged with the
  rule labels of REAL-1 or with human labels.`
- **No key in that file holds or names a label.** No key is `label`, and no key contains the substring `label`.
  The rule label of an episode is never copied into it. The report (§7) puts the two side by side only in
  count tables whose header carries the note.
- **No writer.** No tool of `ai_review_eval` writes to the episode file, the recheck file, the facts file it
  reads, a database label table (`episode_verdicts`) or anything under `src/`, `kb/` or `web/`. The tests check
  that the input files keep their bytes.
- **Reason text** stays in the raw file outside the repository, as before (ADR-094 §4.5).

| Option | For | Against | Choice |
|---|---|---|---|
| **A separate file with the key `agent_provisional` and no label key (chosen)** | A later reader cannot mistake it for labels. It is easy to check mechanically | One more file | **yes** |
| Add the AI verdict as a field of the episode file | One file | That is exactly a merge, which goal item (c) forbids | no |
| Keep only the verdict JSONL | No new file | It has no note and no source block, and the goal asks for the key `agent_provisional` | no |

## 7. The report (`score.py`)

The first line of JSON (`exploration_note`) and Markdown: `EXPLORATION, not a gate reading (ADR-096 section 1;
ADR-072 section 9.1 'One read, still'); dev and test parts are both read.` The second paragraph of the Markdown
is `PROVISIONAL_NOTE`, and every Markdown table of AI outcomes has a header line that contains `AI review, not a
human label and not ground truth`. All AI figures are of run 1 unless named. Parts are `test` and `dev`, always
apart, never summed into one figure.

| Key | What |
|---|---|
| `outcomes` | per arm, per part, per rule label: `plausible_fault`, `likely_false_alarm`, `cannot_tell`, `unknown`, `missing` (no record, only after a ceiling stop) |
| `false_recognised` | per arm, per part: label-false episodes called `likely_false_alarm`, k of n, with the Wilson 95 % interval (reused) |
| `true_lost` | per arm, per part: the ids of label-true episodes called `likely_false_alarm` |
| `unknown` | per arm, per part, per reason; and over all records |
| `agreement` | per part: over the episodes with a run-1 record in both arms, `equal` (same status and verdict) of `compared`, and the 4 × 4 table of `with_repeats` outcome × `no_repeats` outcome; per rule label the same `equal` of `compared`; `per_episode`: a list of `{episode_id, part, equal}` |
| `stability` | per arm: of the test-part repeat episodes, the same status and verdict in run 2 as in run 1, `equal` of `compared` |
| `repeats_cited` | arm `with_repeats` only, per part: the run-1 answers with a verdict whose `evidence_refs` name the episode's `repeats_ref` |
| `fact_table` | free (no AI): per part, rule label × `same_level_count` bucket (ADR-094 §4.4 buckets, S3 limit from the facts meta); and per arm, per part, run-1 outcome × bucket |
| `cost` | from the meta (ADR-095 N2, N3): total and per arm, `records_without_counts`, `failed_calls`, `note` = `SPEND_NOTE` |
| `completeness` | per arm: `planned`, `recorded`, and `stop` (the meta's stop line or null) |

Refusals (exit 2): a malformed record, an unknown arm, an episode not in the file, a repeated (episode_id, arm,
run), run 2 of an episode without `repeat: true`, a facts file without every episode, a meta without the cost
fields. **A planned call without a record is refused unless the meta's `stop` starts with `stopped: ceiling`.**
In that case it is counted as `missing` and the figures cover the recorded calls. The KB-13 line of ADR-094 §4.4
stays, quoted as text. One more line is added: `ADR-094's one-arm run (AG3-2) was not made; it is superseded by
this run.` No key or word keep, hold, retire, decision or gate appears anywhere in the output.

## 8. Not in Run 1: a third arm

Arm `with_repeats_playbook` would send the `with_repeats` card plus a fixed text of the KB playbook chunks of
`stuck_tolerant` (ADR-072's KB, retired as a product path by ADR-072 §9.1). It is **not** in this run. It would be
a later run with its own ADR (what text, fixed how, which prompt change, since the product prompt has no place for
chunks), its own cost estimate, its own ceiling and **its own typed go**. The tools built here do not anticipate
it: `ARMS` is a closed tuple and an unknown arm is refused.

## 9. Limits, stated before the run

1. The rule labels are REAL-1's rules, not ground truth. Arm `with_repeats` carries nearly the input of rule S3.
   Arm `no_repeats` is the control for that, not proof of anything.
2. The test part was read by KB-13. Both parts are read here. After Run 1, no part of this set carries a gate
   reading (§1).
3. One site, one detector, one quantity, one model (not the product default), 8 label-true episodes (4 per part):
   the run can show a dismissed true alarm, but it cannot show safety.
4. The `no_repeats` card can still hold other facts that correlate with S3 (for example the episode's own
   duration). The arm removes the count, not every hint.
5. The verdicts are provisional AI labels (§6). No operator verdicts are used.
6. A ceiling stop can leave arm `no_repeats` incomplete. Agreement is then computed on fewer episodes, and the
   report says how many.

## 10. Tasks

| Task | Owner | Depends on | What | Paid call |
|---|---|---|---|---|
| `AG3-4` | qa-engineer | `AG3-1`, `AG3-3` | `tests/research/ai_review_eval/`: cards for all 155, two arms in the runner, `--arm`, per-arm check before the first call, `agent_provisional` file, per-arm and per-part report; offline tests with a fake provider. Base `origin/main` | none |
| `AG3-5` | qa-engineer's files (`tests/research/results/`); **run by the orchestrator on Eugene's Mac after his typed go** | `AG3-4` | The free steps, the go, the two arm segments, the score, and the commit of six result files with `git add -f` | **Anthropic, 344 calls, ceiling USD 20 per run** |

`AG3-2` is superseded by `AG3-5`. Its record is kept, its status is unchanged, and its `notes` say so. It is never
dispatched. All paths are under `tests/` (qa-engineer's row of `CLAUDE.md`); `tests/research/ai_review_eval/` is
not an ml-engineer research row.
