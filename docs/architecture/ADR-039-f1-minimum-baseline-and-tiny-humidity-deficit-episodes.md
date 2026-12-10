# ADR-039: A minimum baseline for the F1 pack; tiny humidity-deficit episodes

- Status: **Proposed (2026-12-10). Plan only. Eugene has not chosen.** No task of this ADR is dispatched before his
  choice is recorded in §8.
- Date: 2026-12-10
- Deciders: Eugene (choice open); architect (plan)
- Related: ADR-031 §5 (window caps, `span_minutes`), ADR-037 (an upload re-queues `unknown` rows whose evidence
  hash changed), ADR-038 (`light`, same file `evidence.py`), ADR-018 §4.1 (what a pack may hold); ADR-030 (detection
  product plan, §0 principles, §6 dwell values, §7 pair checks, §15 release branch), ADR-016 §4.4 (alert budget)
- Tasks: backend-engineer `F1-BASELINE-MIN`; qa-engineer `F1-BASELINE-MIN-QA`; ml-engineer `DET-HD-MIN`

**What was read, what was not run.** Code and tests were read on the working tree of
`claude/project-thread-o2ntji` on 2026-12-10. The architect has no shell: nothing was executed, and the tree was
not compared with `origin/main`. The production figures of §1 are quoted from the goal brief; rows, answers and
logs were not read. The tree of `release/detection-v2` was not read (the ref exists:
`.git/refs/remotes/origin/release/detection-v2`); `src/models/site_detection/` is not in this checkout. Every
number in §2–§5 that is not a quoted constant is derived by reading and is marked so.

## 1. Finding (goal brief, 2026-12-10)

Of the 18 episodes that currently show "Cause unknown":

| | Count |
|---|---|
| Episode 1 h or shorter | 18 of 18 |
| Episode 15 min or shorter | 12 of 18 |
| The model's answer complains about the short baseline | 9 of 18 |
| Humidity-deficit episodes with a very small change near saturation, often one detector only | 12 of 18 |

Two causes, in two layers with two owners. They are planned as two independent choices.

## 2. Part A: the baseline window of the F1 pack

### 2.1 What the code does

- `base_len = min(ep_len, BASELINE_CAP)` (`src/api/services/llm/evidence.py:231`, cap 24 h at `:40`): the baseline
  is as long as the episode. A 5-minute episode at a 5-minute cadence gets one sample of history.
- **A zero-length episode gets no baseline at all** (`:263`). That is not rare: an upload episode built from one
  alert row has `end_ts == start_ts` (`src/models/episode_grouper.py:575-576`), and the rolling-z rule reports
  only from the third consecutive sample (`src/config.py:451`), so a 15-minute deviation is stored as a 0-minute
  episode. This is worse than the brief's "about 1 sample".
- Each window is six numbers (min, max, mean, slope, count, span; `evidence.py:63-80`), computed over every row in
  the window.

### 2.2 The two checks the brief asked for

1. **`LLM_MAX_SERIES_LEN` does not downsample.** It caps the number of list items (channel windows, weather
   windows, rule hits, setpoints; `evidence.py:169`, `:205`, `:256`, `:290`) and the guard's numeric-list length
   (`src/api/services/llm/guard.py:123-126`). No sample series is in the pack. A longer baseline changes the six
   numbers of each window and nothing else: the pack does not grow, and the cap needs no change.
2. **Start of the series.** The query filters `timestamp >= base_lo` (`evidence.py:240`). If the data starts later
   than `base_lo`, fewer rows come back; `count` says how many; with none, the statistics are null
   (`evidence.py:65-66`). No error path. `span_minutes` is the requested length, not the covered one (§2.4, limit 1).

### 2.3 Proposed decision

`BASELINE_MIN = 6 h`, a module constant next to `BASELINE_CAP`:

`base_len = min(max(ep_len, BASELINE_MIN), BASELINE_CAP)`

| Episode (after the 24 h window cap) | Baseline today | Baseline proposed |
|---|---|---|
| 0 min | none | 6 h |
| 5 min | 5 min | 6 h |
| 1 h | 1 h | 6 h |
| 6 h to 24 h | same as the episode | unchanged |
| over 24 h | 24 h | unchanged |

`BASELINE_CAP` stays in the formula although it cannot bind today: `ep_len` is already capped at 24 h by
`EPISODE_WINDOW_CAP` (`evidence.py:229`), and the minimum is below it. It keeps the upper bound stated if one of
the two caps changes.

Nothing else changes: the episode window, the query shape (one query, now from `onset − base_len`), the
provenance filter, the prompt, `PROMPT_VERSION`, the pack schema.

| Option | For | Against |
|---|---|---|
| **Constant 6 h minimum (proposed, the brief's plan)** | One line. 72 samples at a 5-minute cadence instead of 0 to 12. No schema, prompt or guard change. The same value in the API and the worker by construction, which ADR-037 needs (both compute the hash) | 6 h is not measured (§7 question 1). One aggregate over 6 h mixes night and morning for a 09:00 onset: the mean and slope describe "the last 6 hours", not "normal at this hour" |
| Always 24 h | Equals the rolling-z rule's own baseline (288 samples, `src/config.py:449`): the pack would show what the detector compared with. Covers one full day | Changes the baseline of every episode shorter than 24 h, not only the short ones; one mean over a full day says little about the hours before the onset |
| A second window "same hours, previous day" | The right comparison for a diurnal channel | A new `ChannelWindow` field: the pack is an allowlist with `extra='forbid'` (`types.py:22-23`), so schema, guard, golden packs and prompt all change. A follow-up if 6 h does not help |
| An env setting `LLM_BASELINE_MIN_HOURS` | Tunable without deploy | If the API and the worker differ, every `unknown` row looks changed on every upload (the `LLM_MAX_SERIES_LEN` limit of ADR-037 §4, a second time) |
| Leave as is, fix only detection (Part B) | No LLM cost | 6 of the 18 are not humidity-deficit episodes; a short real episode still gets no history |

### 2.4 Limits, stated before measuring

1. **`span_minutes` of a baseline at the start of the data says 360 while the rows cover less.** `count` shows it.
   Kept: ADR-031 §5 defines `span_minutes` as the window length and three tests pin it. §7 question 2.
2. **The baseline can contain earlier episodes.** The 6 h before a short episode may hold other short episodes of
   the same morning. The pack does not mark them.
3. **More rows are read per build** for a short episode: 6 h plus the episode instead of twice the episode. The
   upper bound is unchanged (48 h, ADR-037 §2 "Cost and its bound").
4. **Whether a longer baseline turns `unknown` into `explained` is not known.** 9 answers complained about the
   baseline; nobody has run them with a longer one.

### 2.5 Rollout

- The pack of every episode shorter than 6 h changes, so its evidence hash changes. The next upload that offers
  those ids re-queues their `unknown` rows (ADR-037 §2), after new and `failed` rows, at most
  `LLM_EXPLAIN_MAX_PER_UPLOAD` (20) per upload and at most 60 comparisons. With 18 `unknown` rows: one upload,
  if new and `failed` rows leave the slots free.
- `explained` rows are not asked again; their stored answer was made with the old baseline.
- **Order with `F1-FIX-LIGHT`.** Both tasks edit `evidence.py` and both change the hash. `F1-BASELINE-MIN` depends
  on `F1-FIX-LIGHT` (merged first). If both are deployed before the next upload, the `unknown` rows are asked
  once; if an upload runs in between, twice.
- During a deploy in which the API and the worker run different versions, the enqueue sees a changed hash and the
  worker restores the stored answer without a provider call (`evidence_unchanged`). One wasted slot per row, no
  wrong answer.

## 3. Part B: tiny humidity-deficit episodes

### 3.1 What the code does (read, not measured)

- The humidity-deficit column is scored by the upload rolling-z rule: include tokens `deficit` and `measured_hd`
  (`src/models/cold_run_detector.py:37-39`); window 288, z ≥ 5.5, 3 consecutive samples
  (`src/config.py:449-451`).
- **The rule has no minimum size.** A sample is a candidate when the rolling standard deviation is at least
  `1e-9` and z ≥ 5.5 (`cold_run_detector.py:267-273`). Near saturation the deficit is flat and close to 0, the
  rolling deviation is very small, and a small absolute change gives a large z. This is the likely mechanism of
  the 12 episodes. It was not reproduced.
- The upload MAD spike rule has a noise floor for temperature only; a missing key means floor 0
  (`src/config.py:1472-1485`). Which columns that rule scores on upload was not read.
- **Every upload episode has exactly one detector, by construction.** Alerts are grouped per (channel, detector)
  with a 600 s gap (`episode_grouper.py:176-260`, `src/config.py:2265`); the writer merges only spans of the same
  (channel, detector) and stores `detectors = [detector]` (`src/api/services/anomaly_episode_writer.py:326-347`,
  `:373`). "One detector only" therefore means: no episode of another detector overlaps it. No code computes that
  overlap today.
- The live tick reads the four canonical channels only (ADR-030 §1), so these episodes come from uploads.
- A re-upload upserts episode rows and deletes none (`anomaly_episode_writer.py:387-399`). **A detection change
  does not remove the rows already stored**; they stay on the page with their `unknown` explanation (§7 question 6).

### 3.2 Where it belongs

Detection work: owner ml-engineer (`src/models/`, `src/config.py`). It joins the detection-v2 plan: ADR-030,
branch `release/detection-v2` (§15), next to the relation thread (ADR-033 is humidity only; the humidity deficit
is excluded there as an input, ADR-033 §1). `DET-HD-MIN` carries `base_ref: origin/release/detection-v2`.

ADR-030's own answer to this class is per-site learning: dwell values for a channel that rests at one level
(§6, "RH at saturation"), and the psychrometric pair check for the deficit (§7). Those run in shadow and replace
nothing yet. `DET-HD-MIN` changes today's rule, which is what produces the rows.

### 3.3 Options (no decision; §7 questions 3–5)

| Option | What | For | Against |
|---|---|---|---|
| A. Minimum size in the rolling-z rule | A hit also needs an absolute deviation (or a rolling-deviation floor) of at least a per-quantity value, as `SPIKE_MAD_FLOOR` does for MAD | Acts on the mechanism; one owner; the pattern exists | A number per quantity typed into `src/config.py`: ADR-030 §0.3 wants such levels learned per site. Acceptable for the old rule only if measured and dated |
| B. Minimum episode size at grouping | Drop an episode with fewer than n alert rows or shorter than d | Simple; one owner (`episode_grouper.py`) | Cuts by duration, not by size of change: a short real excursion on the deficit goes too; a long run of tiny changes stays |
| C. Two-detector rule | A deficit episode counts only when an episode of another detector overlaps | No threshold | Needs an overlap step that does not exist; if it sits in the writer it is backend-engineer's (`src/api/`), a second owner. Which second detector fires on the deficit at all is not known |
| D. Merge | A wider grouping gap for this channel, so one morning is one episode | Fewer rows and fewer LLM calls; nothing is hidden | The episode is still there and still unexplained; a per-channel gap is new |
| E. Leave the rule, wait for v2 | Nothing | No change to a rule that v2 is meant to replace | The rows keep coming until v2 alerts (after `PR-G3`), and v2 does not switch the old rule off |

Architect's recommendation: **A, with the value measured, and only after Part A has been deployed and the
unknown rows counted again** (§7 question 3). A is the only option that acts on what the reading shows. It is a
recommendation from reading, not from data.

**Threshold values come from measured data.** No value is proposed here. The task measures first, on the
production upload path, and takes the value by a selection rule fixed before the measurement (§7 question 5).

## 4. Why Part A first

Part A is small, is in the layer that produced the complaint, and may by itself change some of the 12
humidity-deficit rows. Part B changes what the product detects, lands on the release branch, and cannot merge to
`main` before Eugene's yes for that branch (ADR-030 §15.1). The two do not depend on each other.

## 5. Task structure

| Task | Owner | Base | Depends on | What |
|---|---|---|---|---|
| `F1-BASELINE-MIN` | backend-engineer | `origin/main` | `F1-FIX-LIGHT` | `evidence.py`: the minimum; new tests only |
| `F1-BASELINE-MIN-QA` | qa-engineer | `agent/F1-BASELINE-MIN` | (stacked, same PR) | Existing pins of "baseline = episode length", the three golden packs, the re-ask path end to end |
| `DET-HD-MIN` | ml-engineer | `origin/release/detection-v2` | none | Measure, then the rule Eugene chose |

- The brief asked for two tasks and, for Part A, "backend-engineer + qa task". Part A is therefore two task
  records (one task never spans two owners), as `F1-FIX-LIGHT` / `F1-FIX-LIGHT-QA` (ADR-038 §8). Three records.
- `F1-BASELINE-MIN` edits no existing test. It leaves named tests red; the qa task turns them green; both merge
  as one PR, so CI never sees the first branch alone (ADR-031 §11.3). `F1-BASELINE-MIN-QA` has an empty
  `depends_on` for the reason of ADR-034 §8: `dispatch.sh` accepts a dependency only when merged.
- `depends_on: F1-FIX-LIGHT` needs `agent/F1-FIX-LIGHT` to be an ancestor of `origin/main`: a merge commit, not a
  squash (ADR-030 §15.3).
- Every task starts with a guard: the worker stops as blocked unless its brief carries Eugene's decision
  (`dispatch.sh --decision`, ADR-030 §15.2). The status is `todo`, the schema's value for not started.

**Known-red tests on `agent/F1-BASELINE-MIN`** (found by reading, not by a run):

| Test | Why |
|---|---|
| `tests/api/llm/test_f1_evidence_windows.py::test_short_episode_window_is_whole_episode` | pins baseline span 120 and count 12 for a 2 h episode (`:114`, `:116`) |
| `tests/api/llm/test_f1_evidence_windows.py::test_zero_length_episode` | pins baseline count 0 and span 0 (`:126-127`) |
| `tests/api/llm/test_f1_golden_packs.py::test_golden_packs_are_reproducible` (three cases) | the fixtures' episodes are 2 h, 90 min and 45 min, so each baseline's `span_minutes` changes |

`DET-HD-MIN` may turn existing tests red that count statistical hits on the December fixture
(`src/config.py:469` quotes 102). Which ones depends on the rule and the value, so no qa task is planned yet:
the verifier lists them, and the architect plans the qa task from that list.

## 6. Not planned here

- Deleting or hiding the stored tiny episodes (§3.1, last point; §7 question 6).
- A "same hours, previous day" window (§2.3).
- A per-site learned level for the deficit: that is ADR-030 §6 and §7 (`PR-7`, `PR-9`).

## 7. Open questions for Eugene

1. **Part A: go?** And is 6 h the minimum? Recommendation: go with 6 h; after the re-ask, count the `unknown`
   rows and the answers that still name the baseline. If they remain, the next step is the previous-day window,
   not a longer minimum.
2. **`span_minutes` at the start of the data** (§2.4 limit 1): keep the requested length, or report the covered
   span? Recommendation: keep; `count` is in the pack.
3. **Part B: go now, or after Part A's recount?** Recommendation: after. If the 12 rows become `explained`
   ("small morning rise of the deficit after a saturated night"), the question changes from "explain" to "should
   this be an alert at all", which is still Part B, but with numbers.
4. **Which rule: A (minimum size), B (minimum episode), C (two detectors), D (merge)?** Recommendation: A.
5. **The selection rule for the value.** Recommendation: the smallest value of a grid fixed before the run at
   which the rolling-z episodes on the humidity-deficit channel meet the ADR-016 §4.4 budget on the clean weeks,
   chosen on the calibration weeks and reported on the test weeks (the ADR-029 split), with the lost hits inside
   the December fault window reported next to it. If no grid value meets it, the task stops and reports.
6. **The rows already stored.** After Part B the old tiny episodes stay. Hide them, delete them, or leave them?
   That is a backend task with its own plan. Recommendation: decide after the measurement shows how many there are.

## 8. Decision record

The architect fills a row only from a decision by Eugene quoted in the orchestrator's brief.

| Part | Decision | By, date | Note |
|---|---|---|---|
| A (`F1-BASELINE-MIN`, `F1-BASELINE-MIN-QA`) | open | | |
| B (`DET-HD-MIN`) | open | | rule (question 4) and selection rule (question 5) must be named |

## 9. Consequences (if chosen)

- Part A: a short or zero-length episode is shown with 6 h of history; one upload re-asks the stored `unknown`
  rows; three golden packs and two tests change; no schema, prompt, setting or migration.
- Part B: today's rolling-z rule gets its first measured minimum for one quantity, on the release branch; rows
  already stored are untouched; a qa task follows from the verifier's list.
