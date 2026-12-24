# ADR-113: Paid-check prep — the product's AI review on today's episodes inside the 14 real control-set cases (free part only)

- Status: Proposed (plan only), 2026-12-24. **No paid call is planned here.** The paid step is built as a script
  that only Eugene starts and that asks him for typed go words; no task of this plan runs it.
- Deciders: Eugene (the goal, the go, the ceiling, every merge); architect (everything below).
- Tasks: `PC-1` to `PC-7` in `.agents/tasks.json`, all qa-engineer.
- Touches no file under `src/`, `web/`, `kb/`, `alembic/`; no production flag; no Railway variable is changed.
- Builds on: ADR-085 (the AI review and its prompt), ADR-094 to ADR-097 (the card tool, the two-arm runner, run 1),
  ADR-102 (the control set). Reuses `tests/research/ai_review_eval/` (`cards.py`, `run.py`, `score.py`): **no new
  runner and no new prompt.**
- **Number.** This plan was first written the same day as ADR-110. Before it merged, `origin/main` gained another
  ADR-110 (`ADR-110-kb-retest-round-2-…md`) and other tasks, so the plan's pull request conflicted. It is
  renumbered here to **113** with its content unchanged (§9). Glob over `docs/architecture/ADR-1*` in this
  checkout (2026-12-24) shows 100 to 112 with no gap; Grep over the whole checkout finds no text `ADR-113` to
  `ADR-199`; none of the remote branch names under `.git/refs/remotes/origin/` carries an ADR number of 113 or
  above (the names with a number are `adr-014-013`, `adr-016`, `adr-042-054`, `adr029`). I have no shell and
  cannot list the files of other branches: before the commit the orchestrator runs `git fetch origin && git
  ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-113'`; it must print nothing.

## 0. What was read, what was not

Read on 2026-12-24 in the main checkout, with Read, Grep and Glob only: `CLAUDE.md`, `.agents/rules/common.md`,
`lessons.md`, `progress.md`, `README.md`; ADR-096, ADR-102 and ADR-106 in full;
`tests/research/ai_review_eval/cards.py`, `run.py`, `score.py` (all of each) and the test names of
`test_run.py` and `test_cards.py`; `tests/research/control_set/run.py`, `run_all.py`, `episodes.py`, `score.py`
(all of each), `schema.py:1-80`, `cases.json:1-70`; `tests/research/kb_eval/cards.py`, `episodes.py`,
`score.py:32-77`, `run_ab.py:145-219`, `:639-763`; `src/api/services/llm/evidence.py:1-64`, `:186-380`;
`src/api/services/llm/types.py:60-207`; `src/api/services/episode_repeats.py:100-184`;
`src/api/services/site_detection_alerts.py:56-95`, `:204-350`;
`tests/research/product/run_real_data_check.py:78-105`; the committed results
`tests/research/results/control_set_score.json`, `ai_review_run1_run_meta.json`, `ai_review_run1_report.md`;
the tasks `AG3-4`, `AG3-5`, `AG3-6`, `CS-8`; `scripts/agents/tasktool.py:30-124`; `.claude/settings.json:38-63`;
the summary text of `tasks/logs/agronomist-control-set-real-cases-20261224T092630Z.json`.

Read again for the renumbering (§9), in the checkout of branch `claude/project-thread-9aybvn`: the definition
lines of `tests/research/ai_review_eval/run.py` (`MAX_OUTPUT_TOKENS` `:110`, `CEILING_USD = 20` `:114`,
`MAX_CALLS = 344` `:119`, `ARMS` `:126`, `IDENTITY_KEYS` `:135`, `plan_calls` `:209`, `call_bound` `:249`,
`estimate_by_arm` `:275`, `check_arm_bounds` `:298`, `load_inputs` `:333`; no `--ceiling-usd` yet);
`control_set/score.py:90` (`matches`); `control_set/run.py:102` (`refuse_inside_repository`); the `matched`
values and the commit of `control_set_score.json`; the prices, spend, bound and call count of
`ai_review_run1_run_meta.json`. All equal what the first plan read. The other line references were not read a
second time; every task finds its places by content and has a STEP 0.

Not verified, and said again where it matters:

1. **`run_paid.sh` and `--key-from-railway` of run 1 are not in this checkout.** Grep for `run_paid`,
   `key-from-railway` and `key_from_railway` over the repository and Glob for `**/run_paid*` find nothing. The
   task `AG3-5` typed the key with `read -s`. So the paid script of D7 is designed from the goal's words, not
   copied. `PC-6` searches every branch first and follows run 1's script if it finds one.
2. The Railway CLI's exact arguments and output form, the name of the service that holds `ANTHROPIC_API_KEY`.
3. The number of distinct episodes inside the 14 cases. The committed score gives matched (case, episode) pairs
   only (§6). The size of a card of a rule episode or a pair episode: run 1 measured cards of one detector on one
   channel.
4. Whether `docs/agronomy/control-set-real-cases.md` exists on another branch (it is not in this checkout); the
   agronomist agent's result is quoted from its log summary.
5. Any command. No test, no upload and no call ran.
6. That this checkout equals `origin/main` (no shell; §9).

## 1. The question

Today's system gives many episodes inside the 14 real control-set cases (ADR-102 §5). Each case holds a
**proposed** expectation: no episode (R03, R05 to R07, R11 to R13) or one episode (R01, R02, R04, R08 to R10,
R14). Eugene asked for a paid check: what does the product's AI review (ADR-085, prompt
`ai-review-2026-12-16.1`, model of `.claude/agents/agronomist.md`) say about each of those episodes, and does
that agree with the proposal of its case?

Exploration, never a gate reading. No keep, hold or retire word is computed, no threshold is set, and no change
of `LLM_AI_REVIEW_ENABLED` or of a case label follows by rule.

## 2. What this check can show, and what it cannot

1. **It measures agreement with proposals, not truth.** All 14 real cases are `label_status: proposed`
   (`control_set_score.json`: `confirmed` 0 of 0). A high agreement says the AI review and the proposal say the
   same thing. It does not say the proposal is right. A low agreement does not say the proposal is wrong.
2. **The AI review without operator notes rejected true alarms in run 1.** From the committed report of run 1
   (`ai_review_run1_report.md`, 2026-12-23, 155 episodes of one detector on humidity, 8 with rule label true):
   no true episode was called `plausible_fault` in either arm (0 of 8 each). Called `likely_false_alarm`: 4 of 8
   in arm `with_repeats` (test part 3 of 4), 4 of 8 in arm `no_repeats` (test part 2 of 4); **6 of the 8 distinct
   true episodes were called false in at least one arm.** So "true called true: 0" in this check would repeat
   run 1. It would show that this review, with only the card, does not confirm faults. It cannot show that R01,
   R02, R04 or R08 to R10 are not faults.
3. **A piece is judged alone.** R01 and R02 expect one long episode; today's system gives 20 and 49 pieces. Each
   piece gets its own card, with a window of at most 24 h and a baseline of 6 to 24 h
   (`evidence.py:55-59`, `:263-268`). The review cannot see "a month at the limit". A piece called false is not
   evidence against the month.
4. **Three cases dominate the totals.** Matched pairs per case (§6): R02 49, R01 20, R11 19, all others 6 or
   fewer, R14 none. The per-case lines come first; the totals are sums over unequal cases.
5. **Run 1's figures beside the new ones are orientation, not a comparison.** Run 1 read one detector
   (`stuck_tolerant`) on one channel with rule labels. This check reads six sources on several channels with
   proposed case labels.
6. **Many cards are ones the product never sends.** A shadow site episode has no `anomaly_episodes` row, so the
   product builds no card for it (D3 row 3). The check builds the row the product would build in alert mode.
7. **No repeat ask.** Each episode is asked once per arm, so there is no stability figure (run 1: the same
   answer on a second ask for 14 of 17 and 13 of 17).
8. **Not included:** the episodes outside the 14 windows (unlabelled), the 9 generated cases (their upload is
   not the real file), silent-channel hits (none today).
9. One site, one year, one model, the scratch run of ADR-102 L2 (one upload into an empty site), not production.
10. **The verdicts are provisional AI labels**: "AI review, not a human label and not ground truth". They are
    never written into `cases.json`, and no tool of this plan writes a label anywhere.

The earlier look by the agronomist agent (an AI too, 2026-12-24) judged the cases, not the episodes, and wrote
that for R11 to R13 "the evidence has no readings for those weeks". This check gives every episode of those
weeks a card built from the real readings (D4).

## 3. Decisions

### D1. Where the code lives

A new package `tests/research/control_set/ai_check/` (qa-engineer). One small addition to
`tests/research/ai_review_eval/run.py` (D6). `cards.py` and `score.py` of `ai_review_eval` are imported, not
edited.

| File | What | Task |
|---|---|---|
| `ai_check/episodes.py` | the control-set run's episode list to the episode file of §4.1 | PC-1 |
| `ai_review_eval/run.py` | flag `--ceiling-usd` | PC-2 |
| `ai_check/cards.py` | one F1 pack per episode, from the real file | PC-3 |
| `ai_check/score.py` | per case and totals, beside run 1 | PC-4 |
| `ai_check/prepare.py` | the free step: episodes, cards, dry run | PC-5 |
| `ai_check/run_paid.sh` | the paid step, started by Eugene only | PC-6 |

The contract between the modules is the JSON of §4, as in ADR-102 D1, so PC-1 to PC-4 are built in parallel.

### D2. The episode file: one entry per episode, with its cases and a proposed expectation

Input: `<control-set-dir>/episodes_today.json` (`{"real": [...], "generated": [...]}`,
`control_set/run.py:247-253`), `control_set_score.json` of the same run, `cases.json` and `types.json`.

- Only the list `real` and only cases of kind `real`.
- An episode belongs to a case when `control_set.score.matches(case, episode, types)` is true
  (`score.py:90-98`): the function the score uses. The tool then checks that its count per case equals `matched`
  of the score file and that the score's `cases_sha256` is the hash of the cases file it read. Otherwise it
  refuses: the episode list is not the one that score was made from.
- **Expected verdict, from the case:** `expected.episodes` `"0"` gives `false`; `"1"` and `"1+"` give `true`.
  For R01 and R02 every piece is `true`: the pieces are parts of the one expected episode.
- **`label_status` is copied from the case** (`proposed` today for all 14). The tool can never produce
  `confirmed_by_eugene` by itself; the score keeps the two statuses in separate blocks (D8).
- One entry per distinct episode. An episode in two cases lists both. If the two cases expect different verdicts
  the entry's own `expected_verdict` is `conflict`: it is counted under each case with that case's expectation
  and left out of the totals.

| Option | For | Against | Choice |
|---|---|---|---|
| **One entry per episode, a list of its cases (chosen)** | one call per arm per episode; totals count an episode once | the per-case counts can sum to more than the entries | **yes** |
| One entry per (case, episode) pair | simplest file | pays twice for the same card | no |
| Key `label` with `true`/`false`, as KB-13's file | `ai_review_eval/score.py` would read it | a proposal would sit under the key that holds rule labels; ADR-096 §6 keeps AI verdicts and labels apart by key | no |

The entry also carries what the reused tools read: `episode_id`, `channel`, `onset`, `end`
(`kb_eval/cards.py:81-95`), `split` and `repeat` (`ai_review_eval/run.py:209-228`). `split` is `test` and
`repeat` is `false` for every entry: the runner's form, with no meaning here.

The file holds timestamps, so it lies outside the repository (ADR-102 D4); the tool refuses a path inside it.

### D3. The cards: the product's `build_f1_evidence` on the same upload the control set made

`ai_review_eval/cards.py` cannot be used as it is. It stores the operational document of arm `full` before the
upload (`cards.py:205-216`), which the control set does not; it writes every row as `stuck_tolerant`
(`kb_eval/cards.py:63-67`, `:98-126`) and blocks without a `stuck_tolerant` site row (`cards.py:170-199`,
`:230-238`).

`ai_check/cards.py` repeats the control set's upload (`control_set/episodes.py:289-317`: scratch directory,
empty SQLite, one `run_cold_run_upload`, the same forced variables, the same scratch ids, **no operational
config row**) and keeps the database until the packs are built. First it reads the three tables as the control
set does (`read_episodes_counted`, `episodes.py:146-217`) and blocks unless every entry of the episode file is
among them: the code that builds the cards gives the episodes that were scored.

| # | The episode is | The row the pack is built from |
|---|---|---|
| 1 | a row of `anomaly_episodes` (a rule episode) | that row, as the upload wrote it. The card is what the product sends |
| 2 | a row of `site_detector_episodes` with `anomaly_episode_id` set | the linked row, as the upload wrote it |
| 3 | a row of `site_detector_episodes` without a linked row (shadow) | a new row with the column values `write_alert_rows` sets (`site_detection_alerts.py:292-312`, `_span` `:84-90`, `_channel_of` `:77-81`), then linked, as ADR-094 §3 did for one detector |
| 4 | a row of `drift_watch_episodes` | no F1 pack exists for it: counted as skipped and named, no call (none today: `rows_by_table.drift_watch_episodes` is 0) |

Packs of rows 1 and 2 are built **before** any row of kind 3 is inserted, so an inserted row cannot change the
repeat count of a rule episode (`episode_repeats.py:136-149` counts `anomaly_episodes` rows for an unlinked
record).

Every pack carries a `repeats` item: `compute_repeat_facts` returns one for any detector; only `stuck_tolerant`
with a linked site row gets `same_level`, every other gets `no_level_reason: detector_gives_no_level`
(`episode_repeats.py:182-183`). The runner needs `repeats` on every card (`run.py:361-362`), so both arms work
for all sources. A pack with `repeats` null (a failed query) blocks.

Rejected: generalise `ai_review_eval/cards.py`. It would change a tool whose run-1 results are committed, for a
second upload path and three row kinds it does not have.

### D4. Real readings on every card, R11 to R13 included

The pack's `channel_windows` hold the summary of the raw readings of the scratch upload for the episode window
and the baseline (`evidence.py:269-304`), so a card built this way holds real readings by construction. The
card tool makes it a rule: a card "has readings" when a window of one of the episode's own channels has
`episode.count >= 1` or `baseline.count >= 1`. **A card without readings blocks the free step** (exit 3, the
count per case). The summary prints, per case, episodes, cards and cards with readings.

### D5. Both arms as in run 1, or one arm with a flag

`ARMS = ("with_repeats", "no_repeats")` of `run.py:126`, unchanged. `prepare` and `run_paid.sh` take
`--arm with_repeats|no_repeats`; without it both arms run in order. With one arm, the runner's meta still plans
both (`run.py:691`, `:727-733`); the new score shows the other arm as `not run`.

### D6. The ceiling on the command line: `--ceiling-usd`, never above the constant

`run.py` has `CEILING_USD = 20` as a constant (`:114`), "not a flag" (ADR-096 D4). Added: an optional
`--ceiling-usd X`, a finite number above 0 and **at or below `CEILING_USD`**. It replaces the constant in the
check before the first call (`:298-304`), the check before every call (`:551-555`), the printed lines and the
meta's `ceiling_usd` (`:721`). `ceiling_usd` joins `IDENTITY_KEYS` (`:135-138`), so a `--resume` with another
ceiling is refused: the ceiling of a started run does not move (ADR-096 §4.3). Run 1's meta holds
`ceiling_usd: 20`, the default, so its identity is unchanged.

| Option | For | Against | Choice |
|---|---|---|---|
| **A flag that can only lower the ceiling (chosen)** | the goal asks for a ceiling on the command line; USD 20 stays the most any command can spend | one more identity key | **yes** |
| Change the constant to 12 | no flag | breaks the committed rule of run 1 and its tests; the next check needs another edit | no |
| A ceiling only in the new wrapper | no edit of `run.py` | the check before every call is in the runner; a wrapper cannot stop call 150 | no |

**The dry run is stricter than run 1's.** Run 1 checked each arm's bound alone, because its run bound was close
to the ceiling (ADR-096 §5.2). Here `prepare` refuses (exit 2) when the bound of **all selected calls together**
is above `--ceiling-usd`. With the ceiling of §6 there is room, and the sentence for Eugene is simple: the run
cannot cost more than its bound, and its bound is below the ceiling.

### D7. One command per step; the paid step is Eugene's

**Free step** (cards and dry run; prints counts only):

```bash
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" \
  "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.ai_check.prepare \
  --control-set-dir "$HOME/grovsen-control-set" --out-dir "$HOME/grovsen-control-set/ai_check" --ceiling-usd 12
```

It removes `ANTHROPIC_API_KEY` and `VOYAGE_API_KEY` from its own environment first, refuses when
`AI_REVIEW_EVAL_LIVE` or any `LLM_*` variable is set, builds no provider and no gateway, and ends with
`dry run: PASS` or a `refused:` / `blocked:` line. It prints: episodes and cards per case, calls per arm, input
tokens (the runner's estimate at the factor 1.62), the output cap, the cost bound per arm and of the selection,
the price and where it came from, the ceiling, and an expectation at run 1's measured output per call. The
price is read from `tests/research/results/ai_review_run1_run_meta.json` (`price_input`, `price_output`), not
typed.

**Paid step**, in Eugene's own terminal:

```bash
tests/research/control_set/ai_check/run_paid.sh --out-dir "$HOME/grovsen-control-set/ai_check" \
  --ceiling-usd 12 --key-from-railway
```

In this order: (1) it checks that the summary of the free step exists and that the hashes in it equal the
episode file and the card file, and prints the dry-run lines again; (2) it gets the key; (3) it reads the two
site ids with `read -s` when they are not set; (4) it asks for the go words with `read -r` and stops, with no
call, when the line is empty; (5) it runs `ai_review_eval.run` live with `--go`, `--ceiling-usd`, the two price
flags, `--arm` when given and `--resume` when a meta exists; (6) it runs the score. The key reaches only the
environment of that one Python process: never an argument, never a file, never printed; no `set -x`.

Step (1) is `prepare --check-summary` with the same `--ceiling-usd` and `--arm`: one selection per out-dir.
Another arm or another ceiling needs the free step again, so the bound that was checked is the bound of what
runs.

No agent can run it: the go is typed on a terminal, and `railway variables` and `railway run` are on the deny
list (`.claude/settings.json:46-54`). **The orchestrator does not start this script and does not type a go.**

`--key-from-railway`: the script asks the Railway CLI for the variables of one service and keeps **only** the
value of `ANTHROPIC_API_KEY`.

| Option | For | Against | Choice |
|---|---|---|---|
| **Take one variable out of `railway variables` (chosen)** | nobody types or pastes the key; nothing else of production reaches the run | depends on the CLI's output form (not verified item 2) | **yes** |
| `railway run -- python …` | one line | puts every production variable into the research process, `LLM_*` and the database address among them; `LlmSettings.from_env()` reads `LLM_*` (`run.py:655`) | no |
| `read -s` only (as `AG3-5`) | no CLI | the goal asks for the Railway form; kept as the fallback when the flag is absent and the key is not exported | fallback |

When the CLI answer has no such line the script prints `key: not found` and stops before the go is asked.

### D8. The score

`ai_check/score.py` reads the episode file, the verdict file, the run meta and run 1's committed report. Per arm:

- **Per case:** episodes, and how many were called `plausible_fault`, `likely_false_alarm`, `cannot_tell`,
  `unknown`; and one word, fixed here before any run:

  | Case expects | `agrees` | `disagrees` | `partly` |
  |---|---|---|---|
  | no episode (`false`) | every episode called `likely_false_alarm` | at least one called `plausible_fault` | anything else |
  | one episode (`true`) | none called `likely_false_alarm` and at least one called `plausible_fault` | at least one called `likely_false_alarm` | anything else |

  A case without an episode today (R14) reads `no episode today`.
- **Totals over distinct episodes**, one block per `label_status` (`proposed`, `confirmed_by_eugene`; the second
  is 0 of 0 today): false called false (k of n, Wilson 95 % interval, reused from `kb_eval/score.py:146`), true
  called true (k of n), true called false (k of n). `conflict` entries are counted apart.
- **Beside them, run 1**, read from `ai_review_run1_report.json` at score time (`false_recognised`, `true_lost`,
  `outcomes`), per arm and per part. The test part reads: false called false 53 of 68 with repeats and 45 of 68
  without; true called false 3 of 4 and 2 of 4.
- Completeness per arm (`not run`, complete, or stopped at the ceiling), the cost from the meta, the notes of §2
  items 1, 2 and 10 as fixed text.

Two outputs: a counts-only JSON and Markdown (case ids, counts, names; no episode id, no timestamp, no reading)
and a per-episode file that must lie outside the repository. No word keep, hold, retire, decision or gate.

`ai_review_eval/score.py` is not used for this report: it needs rule labels, a facts file with an S3 limit and
two parts (`score.py:188-244`).

## 4. Shapes (the contract)

### 4.1 Episode file (`<out-dir>/episodes.json`, outside the repository)

```json
{"source": {"tenant_sha256": "…", "control_set_commit": "…", "set_version": 2, "cases_sha256": "…",
            "episodes_today_sha256": "…"},
 "note": "Expected verdicts are proposals taken from the control-set cases, not labels and not ground truth.",
 "episodes": [
  {"episode_id": "site_detector_episodes|stuck_tolerant|temperature|2026-10-02T02:05:00+00:00",
   "channel": "temperature", "channels": ["temperature"], "onset": "2026-10-02T02:05:00+00:00",
   "end": "2026-10-02T05:20:00+00:00", "table": "site_detector_episodes", "sources": ["stuck_tolerant"],
   "mode": "shadow", "ongoing": false,
   "cases": [{"case_id": "R08", "expected_episodes": "1+", "expected_verdict": "true", "label_status": "proposed"}],
   "expected_verdict": "true", "label_status": "proposed", "split": "test", "repeat": false}],
 "cases": [{"case_id": "R14", "expected_episodes": "1", "expected_verdict": "true", "label_status": "proposed",
            "episodes": 0}],
 "meta": {"episodes": 0, "pairs": 0, "in_several_cases": 0, "conflict": 0, "merged_duplicates": 0}}
```

`episode_id` is `<table>|<sources joined by +>|<channels joined by +>|<start>`. Two list entries with the same
id are merged into one (the later end is kept) and counted in `merged_duplicates`. `channel` is the first
channel. An entry's `label_status` is `confirmed_by_eugene` only when every one of its cases is. `cases` lists
all 14 real cases. The timestamps above are an example of the form.

### 4.2 Card file and facts file (outside the repository)

The card file is the form `ai_review_eval/cards.py:399` writes: `{"meta": {...}, "cards": {episode_id: pack}}`.
The facts file: `{"meta": {...}, "episodes": [{"episode_id", "case_ids", "row": "upload"|"linked"|"inserted",
"repeats_source", "same_detector_count", "same_level_count", "no_level_reason", "has_readings"}]}`.

### 4.3 Summary of the free step (`<out-dir>/prepare_summary.json`, counts only)

```json
{"episodes_sha256": "…", "cards_sha256": "…", "commit": "…", "tracked_changes_at_run": false,
 "control_set": {"commit": "…", "set_version": 2, "cases_sha256": "…"},
 "price": {"input": 4.0, "output": 20.0, "source": "tests/research/results/ai_review_run1_run_meta.json"},
 "ceiling_usd": 12, "arms": ["with_repeats", "no_repeats"],
 "cases": [{"case_id": "R11", "expected_verdict": "false", "label_status": "proposed", "episodes": 0,
            "cards": 0, "cards_with_readings": 0}],
 "episodes": {"distinct": 0, "pairs": 0, "in_several_cases": 0, "conflict": 0, "skipped_no_card": 0,
              "by_source": {}, "by_row": {"upload": 0, "linked": 0, "inserted": 0}},
 "plan": {"calls": 0, "by_arm": {"with_repeats": {"calls": 0, "input_tokens": 0, "output_tokens": 0, "bound_usd": 0.0}}},
 "bound_usd": 0.0, "expected_usd": 0.0, "dry_run": "PASS"}
```

The numbers above are the form, not a measurement.

## 5. What the reused runner needs, and has

| Need of `run.py` | Here |
|---|---|
| `split` in `dev`/`test`, `repeat` (`:209-228`) | every entry `test`, `false` |
| a card with `repeats` (`:361-362`) | D3 |
| `MAX_CALLS = 344` (`:119`) | 2 calls per episode; passes up to 172 episodes. More is refused, and is a finding to report, not to tune |
| the model of `.claude/agents/agronomist.md` (`:653`, `run_ab.py:145`) | `claude-opus-5-5` on 2026-12-24, as run 1 |
| the egress guard with the real ids (`:682-686`) | read by `run_paid.sh` |

## 6. Calls, cost and the ceiling to propose

**Calls.** `control_set_score.json` (commit `f58d1fb`, run of 2026-12-24 03:07 UTC) gives `matched` per real
case: R01 20, R02 49, R03 4, R04 2, R05 4, R06 4, R07 4, R08 1, R09 1, R10 1, R11 19, R12 6, R13 2, R14 0: **117
(case, episode) pairs**, 43 in cases that expect no episode and 74 in cases that expect one. Distinct episodes
are at most 117; an episode in two cases counts once (the goal's "about 115"). So **at most 234 calls for both
arms, at most 117 for one**. The free step measures the number.

**Cost per call, from run 1's meta** (344 calls, USD 4 / 20 per million tokens): spent USD 10.477 = USD 0.0305
per call (4 078 input and 707 output tokens per call); bound USD 12.687 = USD 0.0369 per call.

| 234 calls, both arms | If cards are run 1's size | If cards are half again as large |
|---|---|---|
| Expected | about USD 7.1 | about USD 9.0 |
| Bound (output at the cap of 1 024) | about USD 8.6 | about USD 10.6 |

One arm: half of each (expected about USD 3.6 to 4.5, bound about USD 4.3 to 5.3).

**Range to tell Eugene: about USD 7 to 9 for both arms, about USD 3.5 to 4.5 for one.** These are the
architect's arithmetic on run 1's measured figures, not targets. The card size is not measured (not verified
item 3): this site's inventory and windows are the same as run 1's, the rule-hit and repeat items differ.

**Ceiling to propose: USD 12 for both arms (USD 6 for one arm).** It is above the larger bound of the table and
below run 1's USD 20. If the free step's bound is above the ceiling it refuses and prints the bound; a higher
ceiling (at most 20) is then Eugene's word, not a default.

Wall time: run 1 took about 41 minutes for 344 calls (`started_utc` to `ended_utc` of its meta, two segments),
so about half an hour here. Not a promise.

## 7. Tasks

| Task | What | Depends on | Paid call |
|---|---|---|---|
| PC-1 | `ai_check/episodes.py` + tests | — | none |
| PC-2 | `--ceiling-usd` in `ai_review_eval/run.py` + tests | — | none |
| PC-3 | `ai_check/cards.py` + tests | — | none |
| PC-4 | `ai_check/score.py` + tests | — | none |
| PC-5 | `ai_check/prepare.py` + tests | PC-1, PC-2, PC-3 | none |
| PC-6 | `ai_check/run_paid.sh` + tests with stand-ins | PC-2, PC-4, PC-5 | none (the script can make one; no task starts it) |
| PC-7 | the free step on Eugene's Mac; one counts-only file committed | PC-5 | none |

PC-1 to PC-4 run in parallel on `origin/main`; each task that creates files in `ai_check/` also creates the
same zero-byte `__init__.py`. All paths are under `tests/` (qa-engineer's row of `CLAUDE.md`).

**Not planned here:** the paid run, and the commit of a counts-only report after it. After PC-7 the orchestrator
shows Eugene the measured counts and bound; he starts `run_paid.sh` himself if he wants the check. A task for
the result files is written after that, with the figures that exist then.

## 8. Open points for Eugene

1. **The ceiling:** USD 12 for both arms is a proposal (§6). Say another number, or one arm only.
2. **Run 1's `run_paid.sh`** is not in the repository (not verified item 1). If it is on the Mac and should be
   the model for the new script, say where; PC-6 otherwise builds D7.
3. **The Railway service** that holds the key: D7 takes `ai-agronomist-api` as the default of
   `--railway-service`.
4. `CS-8` still reads `todo` in `.agents/tasks.json` although its two result files are in the checkout. PC-7
   reads those files; I did not change the record of `CS-8`.
5. A second ask per episode (stability) would add calls for a fifth of the episodes. Not planned; say if wanted.

## 9. Renumbered from 110 to 113 (2026-12-24)

The plan was first written as ADR-110 with the tasks PC-1 to PC-7. `origin/main` then took ADR-110 for the KB
retest round 2 and changed `.agents/tasks.json`, so the plan's pull request conflicted and was not merged.

What changed in the re-plan, and nothing else:

- The number: 110 becomes 113 in this file's name and title, in the first bullet list ("Number") and in every
  mention of the ADR in the specs, notes, fixed texts and the commit message of PC-1 to PC-7. The slug is the
  same.
- §0 gains the paragraph of what was read again and not-verified item 6.
- The tasks PC-1 to PC-7 are added to the current `.agents/tasks.json` after its last task, with no other field
  changed; no other task is touched; the top-level goal gains one sentence.

No decision, check, count, price, ceiling or limit of §2 to §8 changed. `ADR-110` in the repository now names
only the KB retest round 2; a mention of ADR-110 in a KB2 task is not about this plan.

Not verified (no shell): that this checkout (branch `claude/project-thread-9aybvn`) is at `origin/main`. Its
`docs/architecture/` holds ADR-110 (KB retest round 2), ADR-111 and ADR-112, and its `tasks.json` holds the KB2
and S2 tasks, which is what the goal describes. The orchestrator checks the number with the command of the
"Number" bullet and runs `scripts/agents/check-tasks.py` before the commit with the trailer
`agent-role: architect`.
