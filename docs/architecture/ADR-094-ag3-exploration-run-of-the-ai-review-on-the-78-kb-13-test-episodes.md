# ADR-094: AG-3, an exploration run of the AI review (ADR-085) on the 78 test episodes of KB-13 (tasks `AG3-1`, `AG3-2`)

- Status: **Proposed, 2026-12-16. Plan only.** No call is made before Eugene's typed go in `AG3-2` step 0.
- Date: 2026-12-16
- Amended by: ADR-095 (2026-12-22; review notes N1 to N6: the price joins the resume identity and must be above
  0, one token rule, the report's cost comes from the meta with the failed-call caveat).
- Deciders: Eugene (the goal; the go and the price; every merge); architect (everything below)
- Follows: ADR-072 §4 to §9 (the KB-13 harness, its cards, its one read and its result), ADR-085 (the repeat
  facts `repeats` on the F1 card, §3; the AI review verdict, §5.1), ADR-047 D5 (what a committed result may
  hold), ADR-065 §1 (what separates the labels).
- **Number.** Highest in this checkout and in every worktree: 093 (Glob over `docs/architecture/ADR-*` and
  `.claude/worktrees/*/docs/architecture/ADR-09*`, 2026-12-16); no `ADR-094*` anywhere; two files each at 018,
  057, 061, 080, 081 and 082, none at or above 094; 086 is not used here and is not filled (it may exist on
  another branch). `origin/main` was not listed (no shell). Before the
  commit the orchestrator runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ |
  grep 'ADR-094'`; it must print nothing, otherwise this file takes the next free number.
- **Changes in ADR-085:** none in substance; §8 row 1 asked for operator verdicts as labels and named AG-3 as
  Eugene's yes. This ADR is that yes with REAL-1 labels, as exploration only (§1, §5).

## 0. What was read, what was not

Read on 2026-12-16 in the main checkout, Read/Grep/Glob only: `CLAUDE.md`; `.agents/rules/common.md`,
`lessons.md`, `progress.md`, `README.md`; ADR-072 (all), ADR-085 (all), ADR-074 §3, ADR-NUMBERING-2026-12-11;
`tests/research/kb_eval/episodes.py`, `cards.py`, `score.py` (all), `run_ab.py:1-247`, `:1384-1423`;
`tests/research/product/run_real_data_check.py:20-129`, `run_real_data_recheck.py:1-70`, `:110-141`,
`real_data_check.py:828-853`; the meta block of `tests/research/results/real_data_recheck_deficit_min_duration.json`
(`:1-80`); `src/api/services/llm/ai_review.py`, `src/api/services/ai_review_service.py`,
`src/api/services/episode_repeats.py`, `src/api/services/llm/settings.py` (all), `evidence.py:128-157`, `:300-380`;
the tasks `KB-13` and `SRD-8` of `.agents/tasks.json`.

Not run: any command, test or call. Not known: the size of a card in tokens (KB-13 step 3 printed it on the
Mac; the figure is not in this checkout), whether KB-13's result files are on `origin/main`, the price of the
model in the Anthropic console.

## 1. The question, and why the answer is exploration only

ADR-072 §9.1: with the KB, the agent answered `cannot_tell` for all 78 test episodes; the orchestrator inferred
that the card lacked the one fact the labels turn on (a humidity level that repeats in other episodes). ADR-085
put that fact on the card (`repeats`). The question here: **with `repeats` on the card and the AI review prompt
(ADR-085 §5.1, no KB), does the model call the label-false episodes false alarms and keep the label-true ones?**

**It is EXPLORATION, never a gate reading.** ADR-072 §9.1, "One read, still": a second run on the same 78 test
episodes after any change (here: the card, the prompt, the answer form) is exploration and never a gate
reading. No keep, hold or retire word is computed; no threshold is set; no decision on the flag
`LLM_AI_REVIEW_ENABLED` follows from it by rule. Eugene reads the figures.

**Agreement is partly by construction.** REAL-1's rule S3 labels an episode false when two or more other
episodes rest at its level (`meta.rule_limits.S3_same_level_episodes` = 2 in the recheck file); `repeats.same_level`
counts nearly that (ADR-085 §3.4 states the differences; §7 last point warns of this). A model that copies the
count would agree with the labels without knowing anything about greenhouses. So the report puts beside the
verdicts a free table of label × `same_level.count` read from the cards (§4.4): the reader sees how much of any
agreement the fact alone explains. ADR-085 §8 row 1 wanted operator verdicts as labels for exactly this reason;
none exist in numbers yet.

## 2. Decisions

| # | Decision |
|---|---|
| D1 | **Cards: the product's F1 pack again, now with `repeats` filled from the site episodes.** A new card tool in `tests/research/ai_review_eval/` reuses `kb_eval/cards.py` and adds two steps: the upload stores the operational config document of the recheck's arm `full`, and every inserted alert row is linked to its `site_detector_episodes` rows. §3 |
| D2 | **One arm, `ai_review`: the product's request exactly** (`AI_REVIEW_SYSTEM_PROMPT`, `AiReviewVerdict`, task `ai_review`, `validate_ai_review`, answer cap 1024, a schema loss never retried), through `LlmGateway`; no KB, no `kb_eval` prompt. §4.1 |
| D3 | **Model: the `model:` line of `.claude/agents/agronomist.md`** (`claude-opus-5-5` today), as KB-13, so the price of ADR-072 §9 applies and the run is comparable with KB-13. Not the product default (`claude-sonnet-5-5`, `settings.py:30`). §4.1 |
| D4 | **Calls: 78 test episodes once + the 17 repeat episodes a second time = 95 paid calls.** No pilot: the prompt and its answer form are the product's, tested offline by AG2; a schema loss is a result. §4.2 |
| D5 | **Cost: about USD 5.2 by the design bound at USD 4 / 20; hard ceiling USD 20, enforced by the runner before the first call and before every call.** §4.3 |
| D6 | **Committed: five result files under `tests/research/results/`, force-added** (verdicts without reason text, run meta, per-episode repeat counts, report JSON and Markdown). Cards and raw answers stay outside the repository. §4.5 |
| D7 | **No production change:** no flag, no env var on Railway, no file under `src/`, `kb/`, `web/`. The runner never reads `LLM_AI_REVIEW_ENABLED`. |

## 3. D1: the cards

KB-13's card tool (`kb_eval/cards.py:98-126`) inserts one **unlinked** `anomaly_episodes` row per episode, and
it stores no operational config (ADR-072 §4.2). Run on today's code, `compute_repeat_facts` would then find no
linked site row (`episode_repeats.py:114-127`), count only the other inserted alert rows and give
`no_level_reason = detector_gives_no_level` (`:182-183`): **no `same_level` at all**, which is the fact this run is
about. So:

1. **The document of arm `full`.** The labels come from arm `full` of the recheck (`episodes.py:28`), whose
   upload stored the document in `meta.document` of the recheck file (`config_source: "code default"`; keys
   `day_window`, `season_map`, `humidity_bands`). The tool adds one `OperationalConfig` row with that document
   before the upload, and resets the config store before and after, as `run_real_data_recheck.py:117-124`,
   `:132`, `:140` do. Without it the upload's `stuck_tolerant` episodes are those of arm `no_config`, which
   differ (the recheck attributes `stuck_tolerant` losses without a stored config, `run_real_data_recheck.py:14-20`,
   ADR-058 §2.1), and the labelled onsets would not be found. The document has no
   `setpoints` key, so `evidence.py:306-326` adds no setpoint and the rest of the card is built as in KB-13;
   the tool refuses a document that has one.
2. **The link.** After the upload, for every test episode: the `site_detector_episodes` rows of the scratch
   site with `detector_id = 'stuck_tolerant'`, the episode's channel and an onset equal to the episode's onset
   (compared as UTC datetimes) get `anomaly_episode_id` = the inserted row's id. An episode with no such row
   stops the tool (`blocked:`, exit 3), before any paid step. A link the upload itself wrote is overwritten and
   counted.
3. **Test episodes only** (78): the dev episodes are not read in this run.
4. **Free check against KB-13's cards**, when that file is still on the Mac: per test episode, does the new
   card without `repeats` equal KB-13's card? Counts only, printed and written to the facts file; a difference
   does not stop the run (code on main has changed since, e.g. `evidence.py` by #328, ADR-082 D1), it is
   reported.

| Option | For | Against | Choice |
|---|---|---|---|
| **Link + arm-`full` document in a new tool (chosen)** | `same_level` is computed by the product's own `compute_repeat_facts` over the same episode set the labels were made on | A second card tool; the upload differs from KB-13's by the stored document | **yes** |
| KB-13's cards with a hand-made `repeats` from the recheck's `same_level_episodes` | No upload | Not the product's fact; copies the label rule's own input into the card (ADR-072 §4.2 refused exactly this) | no |
| Change `kb_eval/cards.py` | One tool | Changes a closed experiment's code that KB-13's acceptance names | no |

Known risk: if `stuck_tolerant` changes on `origin/main` before the run (ADR-090, task `HI-3`, is planned), the
labelled onsets may no longer appear and step 2 stops. That is the intended stop.

## 4. Design (`tests/research/ai_review_eval/`, task `AG3-1`)

### 4.1 D2, D3: the call

`LlmRequest(task="ai_review", system=AI_REVIEW_SYSTEM_PROMPT, evidence=pack, output_schema=AiReviewVerdict,
max_output_tokens=1024, timeout_s=120)`, the pack being `EvidencePack.model_validate(card)`. 1024 is the
product's default answer cap (`settings.py:33`); 120 s is typed (Opus, not measured). Settings:
`LlmSettings.from_env()` replaced with `enabled=True`, the agent file's model, `max_output_tokens=1024`,
`timeout_seconds=120`, `max_retries=2` (the pattern of `run_ab.py:1384-1393`). The answer is read by
`validate_ai_review` (`ai_review.py:88-105`); `LlmSchemaError` is `unknown` / `ungrounded_output:schema` and is
**not** retried (product rule, `ai_review_service.py:193-194`). `run_ai_review` itself is not called: its hash
skip, daily cap and table do not change the verdict, and it needs a database the cards no longer live in.
The egress guard runs on every card of the plan before the first call, with the site's real ids
(`KB_EVAL_TENANT_ID`, `KB_EVAL_GREENHOUSE_ID`, ADR-072 §4.3 and §10 row 2).

### 4.2 D4: the plan

Run 1 for each of the 78 test episodes in onset order, then run 2 for the 17 with `repeat: true` in the
episode file (`episodes.py:102-117`). 78 + 17 = **95 calls**. Counts by the committed split of ADR-072 §1
(4 true, 68 false, 6 unclear; measured 2026-12-14 on `e250d16`), arithmetic, not a target.

A failed call (timeout, HTTP error) writes no record and is made again with `--resume`; the gateway itself
retries a transient error up to 2 times inside one call. The run stops itself (exit 3) on 401 or 403, on a
configuration error, on an error that is not an `LlmError`, after 3 failed calls in a row, and at the ceiling
(§4.3). `--resume` continues only the same experiment (model, prompt version, SHA-256 of the cards and episode
files, commit).

### 4.3 D5: cost

| Part, per call | Tokens | Basis |
|---|---|---|
| System prompt | about 340 | about 1 350 characters by reading, 4 a token |
| Tool schema and tool text | about 750 | the schema of `AiReviewVerdict` (about 150) + 600 typed (`run_ab.py:205`) |
| Card | **4 000 assumed** + about 130 for `repeats` | ADR-072 §6; not measured here; the dry run prints the real figure |
| Billed estimate | about 5 220 | sum |
| At the measured factor 1.62 (ADR-074 §3) | about 8 460 | arithmetic |
| Answer | at most 1 024 | the cap |

Design bound: input 95 × 8 460 = 0.80 million tokens × USD 4 = **USD 3.2**; output 95 × 1 024 = 97 280 tokens
× USD 20 = **USD 1.9**; **about USD 5.2.** Expectation, not a bound: answers are a verdict and at most three
sentences, so output is likely a quarter of the cap; about USD 3 to 4. Price: USD 4 / 20 per million tokens,
the gate row of ADR-072 §9, read by the orchestrator on public secondary pages, **not** in the Anthropic console.

**Hard ceiling USD 20**, in the runner (`CEILING_USD = 20`, not a flag):

- before the first call (and in the dry run): the design bound of the remaining plan at the price must be at or
  below the ceiling, else refused, exit 2;
- before every call: the cost of every recorded answer so far (their measured input and output tokens, all
  segments) plus this call's bound must be at or below the ceiling, else the run stops, exit 3, records kept.

The price is `--price-input` / `--price-output` (USD per million tokens, defaults 4 and 20), so a console price
Eugene gives with his go is used and written to the meta; the ceiling does not move. The provider's bill is the
authority. Wall time: not measured; 95 calls one after another.

### 4.4 The report (no gate)

`score.py` of this directory reads the episode file, the verdict file and the facts file and writes JSON and
Markdown. The first line of both: `EXPLORATION, not a gate reading (ADR-094 §1; ADR-072 §9.1 "One read,
still").` Figures, all on run 1 of the 78 test episodes unless named:

| Key | What |
|---|---|
| `false_recognised` | of the label-false episodes, how many `likely_false_alarm`; Wilson 95 % (reusing `kb_eval/score.py:146-155`) |
| `true_kept` | of the label-true episodes, how many `plausible_fault`, and the ids of any `likely_false_alarm` (`lost`) |
| `cannot_tell` | count over the 78 and per label |
| `unknown` | records with status `unknown`, per reason (`ungrounded_output:schema` = schema loss; `ungrounded_output:unknown_evidence_ref`), over the 78 and over all 95 |
| `m1` | per label: `plausible_fault`, `likely_false_alarm`, `cannot_tell`, `unknown` |
| `stability` | of the 17 repeat episodes, how many have the same status and verdict in run 2 as in run 1 |
| `repeats_cited` | of the run-1 answers with a verdict, how many name the `repeats` item in `evidence_refs` |
| `fact_table` | label × `same_level.count` bucket (`null`, `0`, `1`, `>= S3 limit`), and verdict × the same buckets; the S3 limit read from the facts file |
| `cost` | calls, input and output tokens, USD at the meta's price |

The KB-13 figures (arm `kb` 0 of 68 `likely_false_alarm`, arm `no_kb` 29 of 68) are quoted in the Markdown
from ADR-072 §9.1 as text, labelled "from ADR-072 §9.1, not recomputed".

### 4.5 D6: files

| File | Where | Holds |
|---|---|---|
| `ai_review_eval_facts.json` | `tests/research/results/` | meta (commit, tenant SHA-256, SHA-256 of the document, S3 limit, links made and overwritten, the KB-13 card comparison counts); per test episode: `source`, `same_detector.count` and `.earlier_count`, `same_level.count` and `.earlier_count` or null, `no_level_reason`, `others_without_level`, the `repeats` ref. **No level, no width, no reading** |
| `ai_review_eval_verdicts.jsonl` | same | per call: `episode_id`, `run`, `status`, `verdict`, `confidence`, `unknown_reason`, `evidence_refs`, `input_tokens`, `output_tokens`. **No reason text** |
| `ai_review_eval_run_meta.json` | same | commit, model, prompt version, price, ceiling, Eugene's go words and time, SHA-256 of cards and episode file, calls planned / recorded / failed, token sums, spend, segments, stop line |
| `ai_review_eval_report.json`, `.md` | same | §4.4 |
| episode file, cards, raw answers | **outside the repository** (`$S`) | the episode file is regenerated by `kb_eval/episodes.py` (deterministic); cards hold channel levels; raw answers hold model text |

## 5. Limits, stated before the run

1. The labels are REAL-1's rules, not ground truth, and the card now carries nearly the input of rule S3 (§1).
2. The 78 test episodes were read once by KB-13; this is a second look, exploration only.
3. One site, one detector, one quantity, one model (not the product default model), 4 label-true episodes:
   the run can show a dismissed true alarm, it cannot show safety.
4. The card is built on today's code with the arm-`full` document; KB-13's cards had no document (§3).
5. No operator verdicts are used; ADR-085 §8 row 1 remains the way to a label that is not Grovsen's own.

## 6. Tasks

| Task | Owner | Depends on | What | Paid call |
|---|---|---|---|---|
| `AG3-1` | qa-engineer | `AG1-1`, `AG1-4`, `AG2-1`, `AG2-4` | `tests/research/ai_review_eval/`: `cards.py`, `run.py`, `score.py` and their tests with a fake provider | none |
| `AG3-2` | qa-engineer's files; **run by the orchestrator on Eugene's Mac after his typed go** | `AG3-1` | Steps of the task; commits the five result files | **Anthropic, 95 calls, ceiling USD 20** |

All paths are under `tests/` (qa-engineer's row; `tests/research/ai_review_eval/` is not one of the
ml-engineer research rows). `AG3-2` follows `KB-13`'s form: the files are qa-engineer's, the person who runs it
is on the Mac because the tenant file and the key are only there.
