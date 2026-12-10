# ADR-039: A minimum baseline for the F1 pack; tiny humidity-deficit episodes

- Status: **Part A accepted (Eugene, 2026-12-10: "yes baseline"). Part B proposed, not chosen. The per-upload cap
  task `F1-UPLOAD-CAP` is cancelled: Eugene set the env var on Railway instead (§10.2 option 1).** Record: §8,
  §10.2, §11. `DET-HD-MIN` is not dispatched before his choice for Part B is recorded in §8.
- Date: 2026-12-10
- Deciders: Eugene (Part A and the cap decided on 2026-12-10; Part B open); architect (plan)
- Related: ADR-031 §5 (window caps, `span_minutes`), ADR-037 (an upload re-queues `unknown` rows whose evidence
  hash changed), ADR-038 (`light`, same file `evidence.py`), ADR-018 §4.1 (what a pack may hold); ADR-030 (detection
  product plan, §0 principles, §6 dwell values, §7 pair checks, §15 release branch), ADR-016 §4.4 (alert budget)
- Tasks: backend-engineer `F1-BASELINE-MIN`; qa-engineer `F1-BASELINE-MIN-QA`; ml-engineer `DET-HD-MIN`;
  backend-engineer `F1-UPLOAD-CAP` (optional, §10.2; cancelled 2026-12-10, §11.2)
- Amended 2026-12-10 (second brief of the day, plan only): §10 added. It holds the pointer written into ADR-031 §5,
  the optional per-upload cap task, and the ruling on `PR-23` against `F1-FIX-LIGHT`. §1–§9 are unchanged except
  one cross-reference in §2.5.
- Amended 2026-12-10 (third brief of the day, no code): §11 added; the status line, the two decision tables (§8,
  §10.2) and two pointers (§5, §10.1) updated. §11 records Eugene's decisions and changes the first acceptance
  criterion of `F1-BASELINE-MIN` and `F1-BASELINE-MIN-QA`.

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
  if new and `failed` rows leave the slots free. (They did not on the latest upload: §10.2.)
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
  (Since §11.3 the verifier of the two Part A tasks checks that line only; the §8 record is the orchestrator's
  check.)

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
| A (`F1-BASELINE-MIN`, `F1-BASELINE-MIN-QA`) | **go** | Eugene, 2026-12-10, 14:56 Lisbon: "yes baseline" | Quoted in the orchestrator's brief of 2026-12-10 (third brief). The decision names the baseline and no value: the minimum is the 6 h of §2.3, the only value this ADR proposes. §7 question 2 (`span_minutes` at the start of the data) was not answered: the recommendation "keep" stands, and the tasks already pin it. See §11.1 |
| B (`DET-HD-MIN`) | open (not chosen) | | rule (question 4) and selection rule (question 5) must be named. Still open after the brief of 2026-12-10 (§11.1); §7 questions 3 to 6 are unanswered |

## 9. Consequences (if chosen)

- Part A: a short or zero-length episode is shown with 6 h of history; one upload re-asks the stored `unknown`
  rows; three golden packs and two tests change; no schema, prompt, setting or migration.
- Part B: today's rolling-z rule gets its first measured minimum for one quantity, on the release branch; rows
  already stored are untouched; a qa task follows from the verifier's list.

## 10. Amendment (2026-12-10, second brief; plan only)

**What was read, what was not run.** Read on the working tree on 2026-12-10: `explain_enqueue.py`, `settings.py`,
`src/vendors/channel_roles.py`, `docs/runbooks/llm-gateway.md:36-40`, `:118-120`, ADR-030 §4.1 and §15, ADR-031 §5,
ADR-034 §2, ADR-038, the task records `PR-23`, `F1-FIX-LIGHT`, `F1-FIX-LIGHT-QA`, and parts of
`tests/api/llm/test_explain_enqueue.py`. Nothing was executed (no shell). This tree does not hold `F1-FIX-LIGHT`
yet (`channel_roles.py:54` still reads `unclassified`); its task record says `done`. `cut_upload_cap=3` is quoted
from the goal brief; the log line was not read.

### 10.1 ADR-031 §5 now points here

ADR-031 §5 (S3) says "The baseline keeps the same length as the episode window". §2.3 of this ADR replaces that
with `clamp(episode length, 6 h, 24 h)`. ADR-031 keeps its text and gets an "Amended by" line in its header and
at the sentence.

The pointer says "from the merge of `F1-BASELINE-MIN`", not "now": the brief of this amendment names the task but
carries no quoted go from Eugene for Part A, so the §8 row stays `open` and the task stays `todo`. Until the task
merges, ADR-031 §5 describes the code. (The go came later the same day: §8, §11.1. The pointer's wording "from the
merge of `F1-BASELINE-MIN`" is still right.)

The rest of ADR-031 §5 holds: the 24 h episode window, the 48 h upper bound of the read, `span_minutes` as the
requested window length, the provenance filter (N3), the day/night functions (N2).

### 10.2 Optional: the per-upload cap (`F1-UPLOAD-CAP`, not chosen, not dispatched)

**Finding (goal brief).** The latest upload logged `cut_upload_cap=3`: three candidates got no slot, and a second
upload is needed to ask them.

**What the code does.**

- One enqueue call takes at most `explain_max_per_upload` candidates (`explain_enqueue.py:383`): ids without a
  row first, then `failed` rows (`:382-386`), then `unknown` rows whose evidence changed, each counted in
  `cut_upload_cap` when no slot is left (`:393-397`). Offered order is severity order, so the least severe are cut.
- Default 20 (`settings.py:37`, `:57`), read from the environment on every call (`explain_enqueue.py:202`) in the
  process that runs the enqueue: the API on the synchronous upload path (`cold_run_upload.py:422`), the worker on
  the asynchronous one (`upload_consumer.py:700`). The runbook names the worker only (`llm-gateway.md:39`).
- The daily cap (200, `settings.py:36`) is a second filter here and is enforced by the consumer (ADR-031 §4).
- Nothing drives a cut id later except the next upload that offers it (ADR-018 §7.3 step 2, ADR-036 §2).

Every change of the pack (ADR-038, §2.5 above) re-asks all `unknown` rows of a site at once, so the cap is met
more often now than when it was set.

| Option | For | Against |
|---|---|---|
| 0. Leave it; upload again | No change. The cut rows are the least severe | The operator has to know that a second upload is needed; every pack change repeats it |
| 1. Set `LLM_EXPLAIN_MAX_PER_UPLOAD` on Railway, in the API and the worker | No code, no task, reversible in a minute | Per environment. If only one service gets it, the two upload paths cut differently (no wrong answer, only a different count) |
| **A. Raise the default** (task, variant A) | Two lines; the same in every environment | The value is not measured. A first upload of a large file makes that many calls instead of 20 (the ADR-036 §1 case offered 76). More messages share the one 5 s publish budget (ADR-031 §3); what is not published ends `publish_failed` and waits for the next upload. `_MAX_EVIDENCE_CHECKS = 60` was set as three times the default (ADR-037 §2): it must stay at or above the cap, so A is limited to 60 unless that bound moves too |
| B. Page: follow-up passes until the offered list is exhausted, bound by the daily cap | No second upload, ever | It removes the per-upload bound of ADR-018 §7.3 ("the rest get no row"): one upload can spend the tenant's whole day, and live episodes of that day then end `daily_cap`. It is not specified to task level; see below |

**Why B is not a task yet.** Three choices are open, and each changes what is built:

1. *Where the next pass runs.* A loop inside the same call is the cap removed, and on the synchronous path the
   upload request waits for it. A pass started by the consumer after a batch needs the offered list, which is not
   stored: either a new message carries it (`src/mq/`), or the pass re-derives "episodes of this scope without a
   row", which also picks up what earlier uploads left out on purpose.
2. *The 60-comparison bound* (ADR-037 §2) is per call. Per pass, it no longer bounds one upload.
3. *The summary line* is one per call (ADR-035 §2). With passes, one upload logs several, and the counts of §3 of
   ADR-037 have to be read as a sum.

**Recommendation.** For today's three rows: option 0 or 1. Variant A only if `cut_upload_cap` stays above 0 after
the re-ask waves of ADR-038 and Part A are through; then with a value Eugene names (20 < value ≤ 60). B only if
Eugene wants every episode of an upload explained; that replaces ADR-018 §7.3 step 2 and gets its own plan.

**Task.** `F1-UPLOAD-CAP` (backend-engineer, from `origin/main`, `todo`). It starts only with a quoted decision
that names the variant, and for A the value. With variant B the worker stops as blocked and the architect plans
it. The task also corrects the runbook row (default, and "api and worker"): `docs/runbooks/` is devops-lead's
row, and the CLAUDE.md boundary note lets another agent add to its own area's runbook when its task says so. If
the hook refuses the path, the worker reports it and the row becomes a devops-lead task. Independent of every
other open task (it edits neither `evidence.py` nor `explain_enqueue.py`).

| Part | Decision | By, date | Note |
|---|---|---|---|
| Per-upload cap | **option 1: env var set to 60 on Railway, no code** | Eugene, 2026-12-10: tapped "Set env var to 60 on Railway" on the decision card | The variable is Eugene's and Railway's; it is not a task. See §11.2 |
| `F1-UPLOAD-CAP` (variant A or B) | **not chosen; task cancelled** | follows from the row above, 2026-12-10 | `cut_upload_cap` is 0 after two uploads (goal brief; the log was not read). The record stays in `tasks.json`, marked cancelled |

### 10.3 `PR-23` (ADR-030 §4.1) against `F1-FIX-LIGHT` (ADR-038 §2)

**Does `PR-23` cover the same change?** In part, and it does not replace it.

| | `F1-FIX-LIGHT` (ADR-038, `main`) | `PR-23` (ADR-030 §4.1, `release/detection-v2`, gated on `PR-G1`) |
|---|---|---|
| Keyed on | the cleaned key `light`, every vendor | the original header: field `Light Intensity`, tag contains `METEO` |
| Role / quantity / location | `exogenous_weather` / `global_radiation` / `meteo` | the same |
| Unit | `None` | `W/m²` as written on 2026-12-09 |
| `vendor_field` | NULL | the original header |
| Edits `INTERIM_ROLE_MAP` | yes | no (its acceptance requires an empty diff of `channel_roles.py`) |
| Pack: weather list by role, annotation fields dropped | yes (ADR-038 §3, §4) | no |
| Reaches production | with the next deploy of `main` | only with the release branch (ADR-030 §15.1) |

After both, a tagged Connext upload takes the `PR-23` descriptor (order: operator, this upload's Connext
declaration, stored vendor declaration, interim; ADR-030 §4.1), and every other source keeps the interim one.
`PR-23` still adds what the interim row cannot: the `METEO` condition and `vendor_field`. The trade-off row of
ADR-038 §2 ("a generic CSV whose light column is an indoor PAR sensor") is not removed by `PR-23`: the interim row
stays for untagged files.

**What must match.** For the key `light`, the `PR-23` rule must give role `exogenous_weather`, quantity
`global_radiation`, unit `None`, location `meteo`. Role, quantity and location already match. **The unit does not,
and `PR-23` changes: `None`.**

| Option for the unit in `PR-23` | For | Against |
|---|---|---|
| **`None` (ruling)** | The rule matches the field name and the tag, not the unit in the header, so `W/m²` would be a typed constant, as in ADR-038 §2. The pack item of `light` is then identical with and without the tag: no change of the evidence hash, no further re-ask wave from this channel. The tests of `F1-FIX-LIGHT-QA` on the tagged December fixture stay green (`unit None`, `'W/m'` not in the pack) | A tagged Connext pack does not show a unit that its header states |
| `W/m²` as written | The header of the two fixtures says it | Wrong for a Connext export with another unit; changes the hash of every episode of the site; turns the `F1-FIX-LIGHT-QA` pins red on the release branch |
| Read the unit from the header's parenthesis | Honest for every file | A unit parser per channel is the full ADR-016 P1a, which is not planned (ADR-030 §4.1, third option) |

**Edits made to the `PR-23` record** (the architect may edit task content; the task is `todo` and was never
dispatched, as in ADR-030 §13 note 4):

1. Spec part (1): the light row's unit is `None`.
2. Acceptance: `test_untagged_file_in_fresh_scope_keeps_interim_roles` no longer expects `unclassified` for
   `light` and `measured_pipe_1_temp`. That was true on 2026-12-09 and is false since ADR-034 (pipe) and ADR-038
   (light). It now compares with what `declare_interim` returns.
3. A note at the end of the spec: this section, the stale "leaves … unclassified" sentence, the unit, and the
   open point below.

ADR-030 §4.1 gets an "Amended by" line under its table. ADR-038 gets one in its header.

**Open, not planned here: the other four rows of `PR-23`.** Since ADR-034 the interim declarer already gives the
plant temperature, the pipes, the screen and the vents the same role, quantity and unit as `PR-23`. What `PR-23`
still changes for them on a tagged upload is `location` (`compartment:<n>` in place of NULL for the plant
temperature, screen and vent) and `vendor_field`. `location` is part of the pack's inventory item, so:

- the existing pins of `tests/api/test_connext_roles_f1_e2e.py` (`DESCRIPTORS`, `:65-76`) turn red on the release
  branch once it holds `main` and `PR-23`. They are qa-engineer's; `PR-23` has no such file in scope. A stacked
  qa task is needed, and it cannot be written before `PR-1` and `PR-6` have shaped the branch;
- the evidence hash of every episode of a Connext site changes once more, so one more re-ask wave follows the
  release.

Before `PR-23` is dispatched the architect re-reads its spec on the release branch and plans that qa task. The
note in the record says so. `PR-23` stays gated (`PR-G1`, `PR-1`, `PR-6`), so nothing is due now.

## 11. Amendment (2026-12-10, third brief; decisions recorded, one acceptance criterion changed; no code)

**What was read, what was not run.** Read on the working tree on 2026-12-10: this ADR, the four task records,
`tasks/done/verifier-F1-BASELINE-MIN.json`, `tasks/done/worker-F1-BASELINE-MIN-QA.json`,
`tasks/done/worker-F1-UPLOAD-CAP.json`, `scripts/agents/dispatch.sh:110-171`. Nothing was executed (no shell);
`check-tasks.py` was not run by the architect. Eugene's words, the card tap and `cut_upload_cap = 0` are quoted
from the orchestrator's brief; the card and the log were not read.

### 11.1 Eugene's decisions of 2026-12-10

| Subject | Decision | Source (orchestrator's brief) |
|---|---|---|
| Part A (`F1-BASELINE-MIN`, `F1-BASELINE-MIN-QA`) | go | "yes baseline", 14:56 Lisbon |
| Per-upload cap | env var set to 60 on Railway, no code (§10.2 option 1) | tapped "Set env var to 60 on Railway" on the card |
| `F1-UPLOAD-CAP` | not chosen; cancelled | follows from the row above |
| Part B (`DET-HD-MIN`) | open, not chosen | the brief says so |

The rows of §8 and §10.2 are filled accordingly. Nothing in §2 changes: the value is 6 h, a constant.

### 11.2 The cap: what option 1 means, and what the cancelled task leaves behind

- `LLM_EXPLAIN_MAX_PER_UPLOAD` is read by the process that finishes the upload: the API on the synchronous path,
  the worker on the asynchronous one (§10.2). **The value has to be set in both Railway services.** The brief
  does not say in which it was set. If only one has it, the two upload paths cut at different counts; no wrong
  answer follows (§10.2, option 1).
- 60 equals `_MAX_EVIDENCE_CHECKS` (ADR-037 §2), so "the bound is at or above the cap" still holds, with no
  margin. A value above 60 on Railway would break it without any code change.
- The costs listed for variant A in §10.2 apply to the env value as well: a first upload of a large file makes
  up to 60 calls, and they share the one 5 s publish budget (ADR-031 §3).
- `F1-UPLOAD-CAP` keeps its record in `tasks.json`, with title, spec and notes marked cancelled. The schema has
  no status for "cancelled" (`.agents/README.md`), so the status is left as `dispatch.sh` set it (`failed`,
  `attempts: 0`: its one worker run stopped as blocked for want of a decision and changed nothing). It is not a
  failure of work.

| Option for the cancelled record | For | Against |
|---|---|---|
| **Keep the record, mark it in title, spec and notes (done)** | §10.2 and the run history still resolve to a record; a mistaken dispatch stops at the first sentence of the spec | The status reads `failed`; a report that lists failed tasks shows it until the note is read |
| Remove the record | A clean list | §10.2 and `tasks/done/worker-F1-UPLOAD-CAP.json` then point at nothing |
| A new status value `cancelled` | Says what it is | `tasktool.py` is devops-lead's; a schema change for one record |

**Open, not planned.** The cancelled task also carried the correction of the runbook row
(`docs/runbooks/llm-gateway.md:39` names the worker only). With the variable now set by hand, that row matters
more, not less. It is a devops-lead path; no task is planned for it here because the brief asks for none.

### 11.3 Acceptance criterion 1 of the two Part A tasks

**Finding.** The verifier of `F1-BASELINE-MIN` returned FAIL on criterion 1 only and found criteria 2 to 8 met
(`tasks/done/verifier-F1-BASELINE-MIN.json`). Criterion 1 asked for two things: the decision line in the brief,
which was there ("yes baseline"), and a go for Part A in §8 **on the base ref**, `origin/main`, which read
`open`.

**Why it could not pass.** The architect's edit of §8 is committed on the thread branch. It reaches `origin/main`
only when the thread PR merges, and that PR also carries the code of the task, which may merge only after the
verifier's PASS (CLAUDE.md rule 4). The criterion waited for a merge that waited for the criterion. This was a
defect of the plan, not of the work.

**Decision.** Criterion 1 of `F1-BASELINE-MIN` and of `F1-BASELINE-MIN-QA` now reads: the brief carries the line
`Orchestrator brief: decision by Eugene: ...`, and that line names the baseline decision. The §8 record travels
in the same PR and is checked by the orchestrator, not by the verifier. Every other criterion of both tasks is
unchanged, and so are both specs (their opening guard "start only if your brief carries the line" already asks
for the line only).

| Option | For | Against |
|---|---|---|
| **The verifier checks the decision line in its brief; the orchestrator checks that the PR holds the §8 row (decided)** | Passable in the one-PR flow. The line is written verbatim by `dispatch.sh --decision` (`dispatch.sh:168-171`), so the verifier reads exactly what was typed. Eugene merges the PR himself and sees the §8 row in its diff | The verifier no longer has an independent source: it trusts a line the orchestrator typed. The check of the record moves to a step with no script behind it |
| Merge the ADR change to `origin/main` first, in a PR of its own | The old criterion passes as written; the record is on `main` before any code | One more PR and one more merge by Eugene for every decision; the plan and the code of one thread are split over two PRs |
| The verifier reads §8 on the thread branch | Independent of the brief | The verifier's worktree is the task branch, cut from `origin/main`; the thread branch has no fixed name the criterion could give, and the verifier's input is spec, acceptance and diff only |
| Drop criterion 1 | Simplest | A worker run without any decision line could then pass on the diff alone; the gate of §5 would be gone |

**What the orchestrator checks before the PR is opened** (by reading; no script enforces it): the §8 row for
Part A says go with date and quote, and the quote is the one passed to `--decision` for the worker and the
verifier of both tasks.

**State of the two tasks.** `status`, `passes` and `attempts` were not edited by the architect.
`F1-BASELINE-MIN` stands at `failed` with `attempts: 2`. The verifier dispatch has no attempts check
(`dispatch.sh:160-166`), so a verifier run on the same branch with the same `--decision` is possible, and the
code needs no change. Whether attempts spent on a defect of the plan should be counted is the orchestrator's and
Eugene's call: `.agents/README.md` counts only FAILs "caused by the work".

**Open, not changed here.** `DET-HD-MIN` criterion 1 has the same shape ("ADR-039 §8 records a go for Part B"),
and its base is `origin/release/detection-v2`, where a §8 edit arrives even later. The task is not chosen and
not dispatched; the architect rewrites that criterion when the Part B decision is recorded. The cancelled
`F1-UPLOAD-CAP` has the same wording and is left as it is.
