# ADR-102: Control set for anomaly detection — about 20 fixed situations, one score, measured from readings to episodes

- Status: Proposed (plan only; Eugene accepted step 2 of the plan, "measure first, refactor later", 2026-12-23).
  **Amended 2026-12-23** by Eugene's second goal of that day: renumbered from ADR-101, real case R14, "cause open",
  target type names. The amendment record is §9; the text below is the amended plan.
  **Amended again 2026-12-23** by Eugene's third goal of that day: generated case G09 (a humidity freeze at the one
  onset where the fault check of the humidity rest-level rule lost its faults), G08 moved to another week to make
  room for it, 23 cases, `set_version` 2, task `CS-9`. The record is §10; the text below is the amended plan.
  **Amended 2026-12-24**: Eugene confirmed signal or silence for the 14 real cases R01 to R14 (not their period
  limits); `set_version` 3 marks the label state; task `CS-12`. The record is §11. D2, L4, §5 and §8 are updated;
  the examples of §4 still show version 2.
  **Amended 2027-01-02**: Eugene confirmed the end of R01 (25 Dec 08:50); R01's end tolerance and R04's start
  tolerance become 0.1 h; `set_version` 4; task `T-R01-END`. The record is §12; D2, §5, §5.1 and §11.3 are updated.
- Date: 2026-12-23
- Deciders: Eugene (goal, labels); architect (design, tasks)
- Tasks: `CS-1` .. `CS-9` and `CS-12` in `.agents/tasks.json`, all qa-engineer, all under
  `tests/research/control_set/` (`CS-10` belongs to the relation-discovery thread and is not a task of this ADR)
- Touches no file under `src/`, `web/`, `alembic/`, no production flag, no paid call.
- Number: this ADR was written as ADR-101. The number 101 now belongs to
  `ADR-101-anomaly-taxonomy-and-detection-architecture` (another thread). Every "ADR-101" in this file means that
  taxonomy ADR.

## 0. What was read, and what was not

Read on 2026-12-23 in the main checkout (the architect has no shell: no git command, no test and no upload ran):

- Goal sources: `/mnt/project-files/analysis/browser-check-2026-12-23/findings.md` (Parts 1-3) and
  `/mnt/project-files/analysis/detector-types-generated-vs-real-2026-12-23.md`.
- Production path: `src/api/services/cold_run_upload.py:281-513` (`run_cold_run_upload`, `persist_db`),
  `src/db/models.py:686-865` (`anomaly_episodes`), `:1301-1369` (`drift_watch_episodes`), `:1822-1891`
  (`site_detector_episodes`), `src/api/services/site_detection_settings.py`, `src/api/services/site_detection_runner.py`
  (function list, mute and state lines), `src/config.py:2493`, `:2611-2878`, `:3036-3115`,
  `src/models/scoring/profiles.py`.
- Existing harnesses: `tests/research/baseline/rules_upload.py`, `tests/research/product/site_run_detector.py`,
  `tests/research/product/run_real_data_check.py`, `tests/research/product/real_data_check.py:1-200`, `:826-947`,
  `tests/research/injection/{faults,weeks,corpus}.py`, `tests/research/product/conftest.py`.
- Results: `tests/research/results/real_data_recheck_deficit_min_duration.json` (meta, the temperature
  `stuck_tolerant` episodes of arm `full`, lines 52805-53134), `tests/research/relation/tables/tenant_1_s_roles.json`.
- For the amendment: `/mnt/project-files/analysis/detection-refactor/ADR-101-anomaly-taxonomy-and-detection-architecture.md`
  §2, §3.1 to §3.3 (the file is not in `docs/architecture/` of the working tree on this date);
  `tenant_1_s_roles.json:11`, `:13`, `:18` (`measured_pipe_1_temp`, `calculated_heating_temp` with role `setpoint`,
  `outdoor_temp`).

Not verified, and said again where it matters:

1. Target type names (D8) come from §3.1 of the ADR-101 copy named above, which lists nine types. The tenth name of
   Eugene's goal, `stuck_at_physical_limit`, is not in that copy; it is taken from the goal as given (open
   question 7).
2. Whether `matplotlib` is installed in the project venv, in CI, or in `~/Projects/grovsen-sn-venv`. It is in no
   requirements file (`requirements.txt`, `requirements-dev.txt` read).
3. Any run time. The only measured figure is 46.7-52.0 s per upload arm of the tenant year on the Mac
   (`real_data_recheck_deficit_min_duration.json`, `meta.duration_seconds_per_arm`, commit `e250d16`, 2026-12-14).
4. Which labels the upload's own rules write into `anomaly_episodes.detector` besides `stuck_fault`, `statistical`
   and `noise` (the findings list these three; `anomaly_episode_writer.py:284-289` shows composite labels exist).
   D4 and D7 are written so that an unknown label is counted and named, never dropped.
5. "Today" figures of the goal (18, 55, 47 pieces) were read on the production page. The control set measures a
   scratch run of the current code on the file (D3), which can differ (limit L2).
6. R14 is Eugene's statement in the goal (the setpoint channel holds one value from 12 Nov to 24 Dec while the air
   is far below it). The architect saw no reading and no chart of it; the dates are days, not times.

For the amendment of §10, read in the main checkout (again no shell): `tests/research/control_set/cases.json`,
`generated.py`, `schema.py:225-300`, `test_schema.py`, `test_generated.py:56-135` (all on disk as CS-1 and CS-3
left them), `tests/research/injection/faults.py`, `weeks.py`, `conftest.py:22-49`,
`tests/research/results/baseline_rules.md:100-125`, `product_stuck.md:57-68`, the task `HI-10` in
`.agents/tasks.json` and ADR-090 D4. Not verified, for §10:

7. **The report of `agent/HI-10R` was not read.** `.git/refs/remotes/origin/agent/HI-10R` exists, but
   `git show` needs a shell. The family and variant of the 8 lost faults are therefore an inference (§10.2), and
   CS-9 checks it in its STEP 0 before it writes G09.
8. The periods of G09 and of the moved G08 are computed by hand from `weeks.py:16-22` and `faults.py:163-175`, by
   the same arithmetic that gave the eight rows CS-1 then confirmed against the schedule.
9. What the rule of `agent/HI-10R` is in code. The goal calls it "the new humidity rest-level rule"; ADR-090 is
   the plan the architect knows for it. Whether it acts at all inside one plain upload into an empty site is not
   known (open question 11).

## 1. Context

Detection will be refactored. Today there is no single number that says whether a change made detection better or
worse: generated faults measure "we catch it when it is there", the real file measures "we stay silent when all is
normal", and the real labels are our own rules' (types file, "Головне"). Eugene chose to measure first.

## 2. Decisions

### D1. One directory, three inputs, one score

Everything lives in `tests/research/control_set/` (qa-engineer). Nothing under `src/` imports it.

| File | What | Task |
|---|---|---|
| `cases.json`, `types.json`, `schema.py` | the cases, the type names, the validator | CS-1 |
| `episodes.py`, `score.py` | readings -> normalised episodes; episodes + cases -> pass/fail | CS-2 |
| `generated.py` | the fixed generated faults injected into the tenant year | CS-3 |
| `charts.py` | one PNG per real case | CS-4 |
| `run.py` | one arm: today's score | CS-5 |
| `switches.py`, `leave_one_out.py` | the score with each source left out once | CS-6 |
| `run_all.py` | the one command for the Mac | CS-7 |

**The contract between the modules is the JSON shape of §4**, plain dicts and lists. `schema.py` validates and
returns the same dicts. Trade-off: no typed objects across modules, but CS-1..CS-4 can be built in parallel against
this ADR with no shared class, and the refactoring of `src/` cannot break a type they import.

### D2. The cases file holds names, dates and expectations only

`cases.json` (shape in §4.1, content in §5). No reading value: `title` and `note` may not contain a digit;
where a case comes from is a key of the file's `sources` table, not free text. Timestamps are UTC, as the tenant
file is read (`corpus.py:6-8`); the file is 2025 data shifted into 2026.

`label_status` is `proposed` or `confirmed_by_eugene`. A case is confirmed only with `confirmed_by: "eugene"` and
a `confirmed_at` date; `proposed` has both null. The validator rejects every other combination. **All 23 cases
start `proposed`, the generated ones too**: the fault is known by construction, but whether "one or more episodes
within one hour" is the right expectation is Eugene's call. No agent sets `confirmed_by_eugene` without a message
of Eugene that names the case ids; that edit is a later task, not planned here. **(Amendment of §11, 2026-12-24:
that message exists for R01 to R14, and CS-12 is the task. `confirmed_by_eugene` on these 14 means "signal or
silence confirmed", nothing more; the note of each case says so. G01 to G09 stay `proposed`.)**

`set_version` is 2 (it was 1 until CS-9) **and becomes 3 with CS-12 (§11) and 4 with `T-R01-END` (§12)**. A change of any `expected` block, a
case added or removed, **or a change of the label state** raises it. (Until §11 the rule was "confirming a label
without changing `expected` does not raise it". It is reversed: a score file must tell which label state it was
taken on, and the version is the field a person reads; the hash alone says "different", not "what".) Every score
prints `set_version` and the sha256 of `cases.json`: two scores are comparable only when both match, **with the
exceptions the table of §11.3 lists by version** (2 and 3 are comparable in everything but the `confirmed`
block). (The amendment of §9 kept version 1: no file and no score existed yet. The amendment of §10 raises it: a
file with version 1 is on `origin/main` since CS-1, and CS-9 adds a case and moves another. No score of version 1
exists, so nothing is lost.)

**`note` and "cause open" (amendment).** `note` is free text without a digit. Eugene does not know what the
greenhouse did from 12 Nov to 25 Dec (empty, cold, or controls frozen). The cases of that time, R01, R02 and R14,
therefore carry the words `cause open` in `note` and expect **one long episode per condition, not many pieces**,
whatever the cause turns out to be. The validator enforces the link: a case whose note contains `cause open` must
have `expected.episodes` `"1"`. No expectation of these cases names a cause, and none may be narrowed to one.

JSON, not CSV: `expected` and `chart_panels` are nested, and the validator gives the "columns" (who, when) the
same strictness a table would. Rejected: CSV with packed cells — hand edits break silently.

### D3. The runner measures behaviour: one plain upload into an empty scratch site, then the three tables

`episodes.py` does what `run_real_data_check.py:176-203` does and nothing more: a scratch directory in the system
temp directory (refused when inside the repository), an empty SQLite database with the ORM schema, ONE call of
`run_cold_run_upload` with `persist_db`, the constant-score LSTM stand-in `_mock_detector()`
(`tests/api/test_fixture_a_stuck_contract.py:69`), `SITE_INVENTORY_ENABLED=true` and `SITE_DETECTORS_ENABLED=true`
for that call. The upload itself then persists the rule episodes, runs drift watch, refreshes the inventory and
runs the site detectors (`cold_run_upload.py:383-494`). The scratch directory is removed in a `finally` block.

It calls **no** detector, calibration or grouping function by hand. The only product modules it may import are
`src.api.services.cold_run_upload` (for `run_cold_run_upload`), `src.vendors.csv_adapter` (for `CSVAdapter`) and
`src.db.models` (`Base` and the table classes: the three episode tables, `RawReading` for the file span,
`SiteDetector` for a count of bindings that shows the site layer ran). That list is an acceptance criterion of
CS-2: it is the surface the refactoring must keep or consciously change.

Rejected: reuse `SiteRunDetector` (`site_run_detector.py:187`). It calibrates by hand on 13 listed weeks and
replaces rows (`:348-375`, `:312-344`): faster per variant, but it depends on `calibrate_site_detectors`,
`_read_chunks`, `persist_readings_chunk` — internals the refactoring will move — and it is not what an operator's
upload does. Cost of the choice: one full upload per measured file (2 files per arm, D6).

Two uploads per arm:

- **real**: the tenant file, read from `PASS1_TENANT_CSV`. The upload works on a byte copy inside the scratch
  directory (the REAL-1 precedent, `run_real_data_check.py:182-183`), deleted with it. "Never copied" means: never
  into the repository and never left behind. If Eugene wants no temporary copy at all, the worker must first show
  that `run_cold_run_upload` leaves its input untouched; not assumed here.
- **generated**: the tenant year with the nine fixed faults injected (D5), written by `corpus.write_raw_csv`
  into the scratch directory.

### D4. Normalised episode, and what counts

Every row of the three tables becomes one dict (§4.3): `channels`, `start`, `end`, `sources`, `table`, `mode`.

| Table | channels | start | end | sources |
|---|---|---|---|---|
| `anomaly_episodes` | `channels` if set, else `[channel]` | `onset_ts` | `end_ts`; file end when `is_ongoing` | `detector` split on `+`, without `lstm` |
| `site_detector_episodes` | `channels` if set, else `[channel]` | `onset_ts` | `end_ts`; file end when null or `is_ongoing` | `[detector_id]` |
| `drift_watch_episodes` | `[target_channel]` | `onset_estimate_ts`, else `first_detected_ts` | `last_confirmed_ts` | `["drift_watch"]` |

- An alert-mode site episode also has an `anomaly_episodes` row (`site_detector_episodes.anomaly_episode_id`,
  `models.py:1857`). The pair is **one** episode: the `anomaly_episodes` row whose id is referenced is dropped.
- Channel names are compared as channel keys (`corpus.channel_columns`, `corpus.py:91-105`); a row whose channel
  maps to no key keeps its text and is counted in `meta.unmapped_channels`.
- **Every mode counts**, shadow too. This follows the goal ("all episodes ... anomaly_episodes,
  site_detector_episodes, drift_watch_episodes"). Consequence: the humidity `stuck_tolerant` binding, in shadow
  today, adds pieces an operator does not get as alerts. `mode` is kept on every episode and the per-case line
  shows the matched count per source, so it is visible. Open question 1.
- The "setpoint excursion" rows of the Anomalies page are computed in the browser from readings
  (`web/features/anomalies/AnomaliesView.tsx:106-108`, `SetpointExcursionsSection.tsx:19`). They are in no table
  and are **not** episodes here. No detector on the upload path compares the air with its setpoint today
  (`under_heating` and `over_heating` are on for live and off for upload, ADR-101 §3.1 row 8). This is why R14
  reads "missed" today.

Matching and pass rule (`score.py`, pure):

- Window of a case: `[expected.period.start - tolerance_start_hours, expected.period.end + tolerance_end_hours]`.
- An episode **matches** a case when it shares a channel with `expected.channels`, one of its types (D8) is in
  `expected.count_types` (`["*"]` = any, unmapped sources included), and `[start, end]` overlaps the window.
- `episodes: "0"` passes with no match. `"1+"` passes with at least one. `"1"` passes with exactly one match whose
  start lies within `tolerance_start_hours` of the period start and whose end lies within `tolerance_end_hours` of
  the period end.
- `"1"` is added to the goal's "0 or 1+" because "one episode, today 18 pieces" cannot be expressed otherwise.
- **Silent channels (amendment).** `expected.silent_channels` lists channels that must carry no episode of their
  own in the window. A **silent hit** is an episode of ANY type that overlaps the window, shares a channel with
  `silent_channels` and shares **no** channel with `expected.channels`. One silent hit fails the case (reason
  `silent_channel_episode`). An episode that lists an expected channel and a silent channel together is not a
  silent hit: it is the episode on the expected channel and is judged by the rules above (a future
  `setpoint_not_reached` episode may list the air and its setpoint). Reasons are checked in the order `count`,
  `start_out_of_tolerance`, `end_out_of_tolerance`, `silent_channel_episode`; the first that applies is reported.
  Why a new field and not a second case: R14 is one statement ("one episode on the air, none on the setpoint") and
  one point of the score; two cases would let half of it pass.
- **"Missed"** is a case that expects `1` or `1+` and has `matched: 0` (result `fail`, reason `count`). No new
  result word: the per-case line shows the count.
- A case that cannot be judged (an expected or silent channel of it is not in the file, its period is outside the
  file span, a generated fault was not injected or was weakened by clipping) is `error`. It counts as not passed
  and is named.

**The one score** is `passed / all cases`. Beside it: the same for `confirmed_by_eugene` cases only, and per type
name. The output (stdout and `control_set_score.json`) holds case ids, counts, type and source names, the
set version and hashes — never a reading value. The episode list with its timestamps goes to a file outside the
repository only (the charts use it).

### D5. Generated cases: nine events of the existing schedule, seed 0, one upload

`generated.py` builds each event from `(family, variant, week, day)` with `faults.schedule_events`
(`faults.py:163-175`) and injects all of them into one copy of the tenant frame with `faults.inject(..., seed=0)`
(`faults.py:280`; seed 0 as `tests/research/results/baseline_rules.json:3`). One event per week, nine different
test weeks of `weeks.CLEAN_WEEKS_TEST`, so no two interact. The cases file stores week and day **and** the
resulting period; a CS-1 test fails if the schedule no longer gives that period.

`generated.py` (CS-3, merged) holds no count and no case id: `build_generated` takes every case of kind
`generated` from the list it is given (`generated.py:82-98`). A ninth case needs no change there. It does refuse
two cases in one week (`generated.py:91-94`, tested by `test_two_cases_in_one_week_are_refused`), which is why
the amendment of §10 moves G08 out of week 35 before G09 takes it. Free test weeks after CS-9: 28, 41, 42.

Known difference from the committed harness numbers: `product_stuck.json` and `product_pairs.json` were measured
with a calibration frozen on 13 clean weeks; here the upload calibrates itself on the file that holds the faults,
as production would. Nine events of at most 72 h in a year. The figures are therefore not comparable with
PR-12/PR-13, and need not be: the control set is compared only with itself.

### D6. Leave-one-out: a real switch where one exists today, a filter for every source

Two methods, both reported, never mixed in one column:

**Filter (every source).** Drop the episodes whose `sources` are all left out, score again. Free, no upload.
**Limit:** it shows what the list would look like without the source's rows, not what the system would do without
the detector. It cannot show: another rule taking the freed timestamp (the upload keeps one trigger per timestamp,
`config.py:2691-2698`), drift watch no longer withheld by a stuck fault (`suppressed_by`, `models.py:1339-1342`),
the clean weeks the site detectors calibrate on changing when the old rules flag less, or the alert budget of a
site binding moving.

**Switch (five arms).** A fresh child process per arm applies the switch **before** any upload module is imported,
runs both uploads and scores:

| Arm | Switch | Where it is read |
|---|---|---|
| `site_detectors` (all site kinds together) | env `SITE_DETECTORS_ENABLED=false` | `site_detection_settings.py:47`, at call time |
| `drift_watch` | env `DRIFT_WATCH_SHADOW_ENABLED=0` | `config.py:2493`, at import |
| `statistical` | `src.config.LEGACY_ROLLING_Z_ENABLED["batch"] = False` | `profiles.py:68`, at import of the profiles |
| `stuck_fault` | `src.config.LEGACY_DURATION_STUCK_ENABLED["batch"] = False` | `profiles.py:69` |
| `noise` | `src.config.LEGACY_NOISE_RULE_ENABLED["batch"] = False` | `profiles.py:76` |

These are the switches the code already has; each is set only inside the child process of the harness, so
production behaviour and production flags are untouched. After a switch arm the runner counts the episodes that
still carry the left-out source. If the count is not 0 the arm is reported as `switch_incomplete` with that count
and its score is shown as such (not verified item 4: `statistical` may have more than one writer).

**No real switch exists for one site kind alone** (`stuck_tolerant` without `pair_air_canopy`, or the reverse):
the upload calls `run_site_detectors` without its `detectors` argument (`cold_run_upload.py:470-478`), and an
operator mute only moves a kind to shadow, it still writes episodes (`site_detection_runner.py:84-86`,
`:688-709`). These sources get the filter only. A per-kind switch would be a change under `src/` (two owners);
not planned. Open question 3.

The three dict switches are internals that ADR-014 plans to delete (`config.py:2827-2831`). When one disappears
its arm reports `switch_unavailable` and the filter figure remains; that is a line to update in `switches.py`,
not a broken score.

Cost: (1 + 5) arms x 2 uploads. At the one measured figure (not verified item 3) about a minute per upload;
`run_all` prints the wall time per arm and has `--no-switch-arms`.

### D7. Charts: for Eugene to confirm or correct the proposals

`charts.py` reads the tenant file in place and writes one PNG per real case into a directory outside the
repository (refused inside it). Each chart: the case's `chart_panels` (one panel per inner list, channels of a
panel share ONE y axis — findings Part 1 item 1: two y axes hid the plant-air offset), a window of the period plus
a margin at both ends, the proposed expected period shaded, today's episodes as thin bars under the panels when
the episode file is given, white background, plain labels (case id, title, channel keys, UTC). The subtitle also
names the silent channels of the case ("no episode expected on ...").

Split in two so the logic is tested without a plotting library: `chart_plan` (pure: window, panels, spans, labels,
file name) and `render_png` (matplotlib, imported inside the function, `Agg` backend). matplotlib is in no
requirements file (not verified item 2). Adding it means `requirements*.txt` (backend-engineer) and the CI install
step (devops-lead) for a tool one person uses on one machine; not done. Cost: the render test is skipped where
matplotlib is missing, so the first proof of a real PNG is the Mac run (CS-8). `run_all` checks the import before
any upload and prints the one `pip install` line if it fails.

### D8. Type names in one place, with the target name beside today's name

`types.json` (§4.2): `sources` maps an episode source (a detector label of today's code) to a type key; `types`
gives each type key a `name` and a `target`. Cases and `count_types` use type keys; scores are grouped and printed
by `name`. Renaming a type is one edit of `name`; giving two keys the same `name` merges them in the per-type
score. A source that is not in `sources` has the type `unmapped`: counted under `*`, listed by name in the output.

Type keys are today's code names and stay the keys: detector ids (`stuck_fault`, `stuck_tolerant`,
`pair_air_canopy`, `pair_psychrometric`, `pair_redundant`, `statistical`, `noise`), `drift` (source
`drift_watch`), `setpoint_excursion` (the web section's name; no source writes it today), the fault families of
`faults.py:9-23` for generated cases (`spike`, `temperature_stuck`, `humidity_stuck`, `level_shift`,
`humidity_offset`, `decouple_temp_up`, `decouple_light_down`; `noise` is shared with the detector), and `normal`.
One key is added by the amendment: `setpoint_not_reached` (the type of R14; no source writes it today).

**`target` (amendment)** is the type id of the target taxonomy (ADR-101 §3.1) that will own this key's
situations after the refactoring, or `null` when the taxonomy has none. Allowed values, as Eugene's goal lists
them: `gap`, `out_of_range`, `spike`, `level_shift`, `noise`, `stuck`, `pair_divergence`, `setpoint_not_reached`,
`drift`, `stuck_at_physical_limit`. The validator rejects any other text.

| Type key (today's name) | `target` | Why |
|---|---|---|
| `stuck_fault`, `stuck_tolerant`, `temperature_stuck`, `humidity_stuck` | `stuck` | ADR-101 §3.1 row 6: three detectors today, one type |
| `pair_air_canopy`, `pair_psychrometric`, `pair_redundant` | `pair_divergence` | row 7 (b), (c), (a) |
| `noise` | `noise` | row 5 |
| `spike` | `spike` | row 3 |
| `level_shift` | `level_shift` | row 4 |
| `drift` | `drift` | row 9 |
| `setpoint_excursion`, `setpoint_not_reached` | `setpoint_not_reached` | row 8 |
| `statistical` | `null` | ADR-101 §3.3: "unusual for this hour" has no type and no sign |
| `humidity_offset` | `null` | §3.3: not detected with one humidity probe |
| `decouple_temp_up`, `decouple_light_down` | `null` | §3.3: lost relation is not detected |
| `normal` | `null` | not an anomaly |

`gap`, `out_of_range` and `stuck_at_physical_limit` are allowed values that no key uses today (open question 7).
`target` is a label only: the score still groups by `name`, so today's numbers stay readable in today's words.
Grouping by `target` later is one line in `score.py` and no new `set_version`. Trade-off of a second field instead
of renaming: two names per type to keep in step, but the keys the code writes today stay matchable and the target
word is fixed in one reviewed place before any detector is renamed. Rejected: rename the keys to the target names
now — today's sources (`stuck_fault`, `stuck_tolerant`) would collapse into one key and leave-one-out per source
would lose its per-type line.

### D9. One command on the Mac

From the repository root:

```bash
PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" \
  "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.run_all --out-dir "$HOME/grovsen-control-set"
```

(The file path is the one SRD-8 names.) One process, one approval. It: checks the preconditions (file present and
its sha256 equal to `meta.tenant.sha256` of `tests/research/results/real_data_check.json`; SQLAlchemy and
aiosqlite inside the ADR-098 bounds; matplotlib importable; out-dir outside the repository;
`SITE_DETECTOR_ALERTING_FORCE_OFF` unset) and stops with `blocked: ...` and exit 3 before any upload if one
fails; runs today's arm; draws the charts (also when the arm failed, then without episode bars); runs
leave-one-out; prints the score, the table and the paths. Child processes get an environment without
`ANTHROPIC_API_KEY` and `VOYAGE_API_KEY`: no paid call is possible. Exit 0 whatever the score: the score is a
measure, not a gate. Nothing is written into the repository.

Committing the first counts-only result (`tests/research/results/control_set_score.json`,
`control_set_leave_one_out.json`) is CS-8, run by a person on the Mac, after Eugene's go.

### D10. What CI checks

CI has no tenant file. The tests of CS-1..CS-7 run on committed fixtures and synthetic frames through the same
upload path (`tests/fixtures/native_dec_stuck_fault.csv`, `tests/research/product/conftest.py` `product_frame`).
The 23 expectations are judged only on the Mac. No acceptance criterion holds a score.

## 3. Limits of the measure

- L1. LSTM stand-in: a constant score; since ADR-014 B9 the LSTM cannot raise an alert.
- L2. Empty site, one upload, SQLite, the sync path. Production holds earlier uploads, timer runs and binding
  states that already moved, so production counts can differ from the scratch run.
- L3. Twenty-three cases are a ratchet, not an accuracy estimate. One case is 4.3 points.
- L4. Proposed labels are the architect's reading of the two source files, which are themselves an AI reading
  ("NOT a human label"), and for R14 of Eugene's words in the goal. Until Eugene confirms, the score says "agrees
  with the proposal". (Amendment of §11: since 2026-12-24 signal or silence of R01 to R14 is Eugene's. Periods,
  tolerances, "exactly one" against "one or more", count types and channels are still the proposal, so a
  confirmed case can fail on a part Eugene did not confirm; §11.4 says how to read such a line.)
- L5. Leave-one-out by filter is not causal (D6).
- L6. Cases overlap in time on purpose: R01, R05 and R07 lie inside the weeks of R02 and R14 and count other
  channels or types; R02 and R14 are the same condition on the same channel. The rule, tested by CS-1
  (`conflicts()`): take two cases of the same kind whose windows overlap. Real and generated cases are scored on
  different uploads (D3) and are never compared.
  - (a) They share an expected channel and can count a common type (`*` is common with every type). They conflict
    when one expects `0` and the other `1` or `1+`; when one expects `1` and the other `1+`; and when both expect
    `1`, **unless one episode can pass both**: the start ranges `[period.start - tolerance_start, period.start +
    tolerance_start]` of the two cases intersect and the end ranges intersect.
  - (b) A silent channel of one is an expected channel of the other, and the other expects `1` or `1+`: conflict.
  - R02 and R14 pass (a) by construction: the same expected period, start ranges equal, R02's end range inside
    R14's. One `setpoint_not_reached` episode on `temperature` over the period passes both.
- L7. A target-behaviour case (R14) cannot pass until a detector of its type exists on the upload path. It lowers
  today's score by one case on purpose; it is the ratchet for that detector, not a fault of the measure.
- L8. (Amendment of §10.) The set can show what a detector change does to its 23 situations. It is not the fault
  check of that change: one generated freeze at one onset does not stand for the 124 generated faults of that
  check, and the upload here calibrates on the file that holds the faults (D5) while the fault check freezes its
  calibration on 13 clean weeks. A fault lost there can be found here, and the reverse.

## 4. Shapes (the contract)

### 4.1 `cases.json`

```json
{
  "set_version": 2,
  "timezone": "UTC",
  "generated_seed": 0,
  "sources": {"F": "analysis/browser-check-2026-12-23/findings.md", "T": "analysis/detector-types-generated-vs-real-2026-12-23.md",
              "RR": "tests/research/results/real_data_recheck_deficit_min_duration.json",
              "W": "tests/research/injection/weeks.py", "INJ": "tests/research/injection/faults.py",
              "E": "Eugene, goal of the amendment (ADR-102 section 9)"},
  "cases": [
    {
      "id": "R14", "kind": "real", "type": "setpoint_not_reached",
      "title": "Heating setpoint flat while the air stays far below it",
      "channels": ["temperature", "calculated_heating_temp"],
      "period": {"start": "2026-11-12T00:00:00+00:00", "end": "2026-12-25T00:00:00+00:00"},
      "expected": {"episodes": "1", "channels": ["temperature"], "silent_channels": ["calculated_heating_temp"],
                   "count_types": ["setpoint_not_reached"],
                   "period": {"start": "2026-11-12T00:00:00+00:00", "end": "2026-12-25T00:00:00+00:00"},
                   "tolerance_start_hours": 48, "tolerance_end_hours": 48},
      "label_status": "proposed", "confirmed_by": null, "confirmed_at": null,
      "source_ref": "E",
      "note": "cause open; target behaviour: no detector on the upload path compares the air with its setpoint today, so the first score reads this case as missed",
      "chart_panels": [["temperature", "calculated_heating_temp", "outdoor_temp"], ["measured_pipe_1_temp"]],
      "generated": null
    }
  ]
}
```

`expected.silent_channels` is present in every case and is `[]` where nothing is said. A generated case has
`"generated": {"family": "...", "variant": "...", "week": 25, "day": 3}` and `"chart_panels": null`. No other key
is allowed anywhere. (The digits inside a source text of `sources` are allowed; the no-digit rule is for `title`
and `note`.)

### 4.2 `types.json`

```json
{"types": {"stuck_fault": {"name": "stuck_fault", "target": "stuck"},
           "statistical": {"name": "statistical", "target": null},
           "setpoint_not_reached": {"name": "setpoint_not_reached", "target": "setpoint_not_reached"},
           "normal": {"name": "normal", "target": null}},
 "sources": {"stuck_fault": "stuck_fault", "drift_watch": "drift"}}
```

Every entry of `types` has exactly the keys `name` and `target` (the table of D8).

### 4.3 Normalised episode

```json
{"channels": ["humidity"], "start": "2026-11-24T21:55:00+00:00", "end": "2026-11-25T09:10:00+00:00",
 "sources": ["stuck_fault"], "table": "anomaly_episodes", "mode": null, "ongoing": false}
```

`mode` is `alert` or `shadow` for a site row, null otherwise.

### 4.4 Score

```json
{"set_version": 2, "cases_sha256": "...", "total": {"passed": 0, "cases": 23},
 "confirmed": {"passed": 0, "cases": 0},
 "by_type": [{"name": "statistical", "passed": 0, "cases": 4}],
 "cases": [{"id": "R01", "result": "fail", "reason": "count", "expected": "1", "matched": 18,
            "matched_by_source": {"stuck_fault": 18}, "silent_matched": 0, "silent_by_source": {}}],
 "unmapped_sources": [], "meta": {}}
```

`result` is `pass`, `fail` or `error`; `reason` is `count`, `start_out_of_tolerance`, `end_out_of_tolerance`,
`silent_channel_episode`, `channel_missing`, `period_outside_file`, `not_injected` or null. `silent_matched` and
`silent_by_source` count the silent hits of D4 (0 and `{}` for a case without silent channels). The numbers above
are an example of the form, not a measurement.

## 5. The cases (R01 to R14: signal or silence confirmed by Eugene on 2026-12-24, §11; G01 to G09 `proposed`)

The `note` column below shows the notes as CS-1 wrote them. CS-12 appends to each of the 14 the sentence
`Confirmed signal or silence only; period limits not confirmed.` (§11.2). No other cell changes.

Real, 14. Times UTC. "ct" = `count_types`; tolerance in hours start/end; "silent" = `expected.silent_channels`
(empty where not shown).

| id | type | title | expected channels | expected period | episodes | ct | tol | ref | note |
|---|---|---|---|---|---|---|---|---|---|
| R01 | stuck_fault | Humidity saturated for a month | humidity | 2026-11-24 17:45 -> **2026-12-25 08:50** (until `T-R01-END`: 07:15; §12) | 1 | * | **6/0.1** (until `T-R01-END`: 6/1) | F | `cause open` |
| R02 | setpoint_excursion | Cold weeks, air far below the heating setpoint | temperature | 2026-11-12 00:00 -> 2026-12-25 00:00 | 1 | * | 48/24 | F | `cause open` |
| R03 | pair_air_canopy | Steady plant to air offset at night | temperature, measured_plant_temp | 2026-12-26 16:00 -> 2026-12-30 09:00 | 0 | pair_air_canopy | 0/0 | F | |
| R04 | statistical | Humidity step down in one sample | humidity, measured_hd | 2026-12-25 09:05 -> 2026-12-25 09:35 | 1 | * | **0.1/1** (until `T-R01-END`: 0.5/1; §12) | F | |
| R05 | statistical | Heating pipes switching on and off | measured_pipe_1_temp, measured_pipe_2_temp | 2026-12-03 00:00 -> 2026-12-10 00:00 | 0 | statistical | 0/0 | F | |
| R06 | statistical | Deficit rises with the midday sun | measured_hd | 2026-10-19 00:00 -> 2026-10-26 00:00 | 0 | statistical | 0/0 | F | |
| R07 | statistical | Small deficit changes near saturation | measured_hd | 2026-12-04 00:00 -> 2026-12-12 00:00 | 0 | statistical | 0/0 | F | |
| R08 | stuck_tolerant | Air temperature flat at night, first | temperature | 2026-10-02 02:05 -> 2026-10-02 05:20 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR | |
| R09 | stuck_tolerant | Air temperature flat at night, second | temperature | 2026-10-10 01:00 -> 2026-10-10 03:55 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR | |
| R10 | stuck_tolerant | Air temperature flat in the evening | temperature | 2026-11-06 21:10 -> 2026-11-06 23:20 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR | |
| R11 | normal | Normal winter week | the six measured channels | 2026-02-05 00:00 -> 2026-02-12 00:00 | 0 | * | 0/0 | W | |
| R12 | normal | Normal spring week | the six measured channels | 2026-05-07 00:00 -> 2026-05-14 00:00 | 0 | * | 0/0 | W | |
| R13 | normal | Normal summer week | the six measured channels | 2026-07-16 00:00 -> 2026-07-23 00:00 | 0 | * | 0/0 | W | |
| R14 | setpoint_not_reached | Heating setpoint flat while the air stays far below it | temperature; silent: calculated_heating_temp | 2026-11-12 00:00 -> 2026-12-25 00:00 | 1 | setpoint_not_reached | 48/48 | E | `cause open; target behaviour: no detector on the upload path compares the air with its setpoint today, so the first score reads this case as missed` |

"The six measured channels": `temperature`, `humidity`, `measured_plant_temp`, `measured_hd`,
`measured_pipe_1_temp`, `measured_pipe_2_temp` (`tenant_1_s_roles.json:7-12`).

The case's own `channels` and `period` (the situation, as distinct from `expected`) equal the expected channels and
period of the table, with two exceptions: **R02** keeps the situation as the findings give it, `period`
2026-11-12 18:10 -> 2026-12-17 00:00; **R14** has `channels` `temperature` and `calculated_heating_temp`.

Why these, and what to look at on the charts:

- R01: findings Part 1 item 2 and Part 2 "Missed". The start has a `noise` episode about 3.5 h earlier (Part 3):
  inside the 6 h start tolerance, so it counts as a second piece. Deliberate; Eugene may narrow it. Unchanged by
  the amendment: one episode for the humidity at saturation from 24 Nov 17:45 to 25 Dec 07:15, whatever its cause.
  **(§12, 2027-01-02: the end is 25 Dec 08:50, the last sample at the limit, confirmed by Eugene.)**
- R02 and R14 are **the same condition** (the air far below the heating setpoint), stated twice on purpose:
  - **R02 says "one piece"**: exactly one episode of any type on `temperature` for the cold period. Nightly pair
    episodes and flat-line pieces list `temperature` and count here, so today it fails on the count.
  - **R14 says "of the right type, and only on the air"**: exactly one `setpoint_not_reached` episode on
    `temperature`, and no separate episode on `calculated_heating_temp`. The owning target type is
    `setpoint_not_reached` on the **air** channel (ADR-101 §3.1 row 8). A flat setpoint is its normal state
    (ADR-101 §3.2: setpoints are not scored by `stuck`), so any episode on the setpoint channel alone fails the
    case. **Target-behaviour case**: no detector on the upload path does this today (D4), so the first score reads
    it as missed (`matched: 0`); that is expected and is said in the case note.
  - **Reconciled so that they cannot contradict.** R02 was written as 12 Nov 18:10 to 16 Dec, tolerance 24/24. R14
    runs to 24 Dec by Eugene's words. One episode cannot end on both dates, so R02's **expected** period is now
    R14's (12 Nov 00:00 to 25 Dec 00:00, day precision, hence 48 h at the start); R02's own `period` keeps the
    findings' dates and both are on its chart. R02's end tolerance is 24 h, not 48: its window must end before
    R03's begins (26 Dec 16:00), because R02 counts every type and R03 expects no `pair_air_canopy` episode on
    `temperature`. R14 counts one type only and can take 48 h. Open question 6: the true end (16 or 24 Dec).
  - Neither names a cause (D2 "cause open").
- R03: the four nights checked on the chart (Part 1 item 1). Only `pair_air_canopy` is counted. The 68 h episode
  of 23-26 Dec may reach into the window; the chart will show whether 16:00 is the right start.
- R04: Part 1 item 3. R01's window ends at 08:15 (end tolerance 1 h) and R04's starts at 08:35 (start tolerance
  0.5 h), so the end of the plateau and the step are never counted for each other. **(§12, 2027-01-02: with
  R01's end at 08:50 the two tolerances are 0.1 h each: R01's window ends at 08:56 and R04's starts at 08:59. The
  rule of this line is kept, the room for it is three minutes.)**
- R05, R06, R07: Part 3. Weeks that hold the named examples (3 Dec and 9 Dec pipe steps; 21 Oct; 6 and 9 Dec).
  Only `statistical` is counted, so a resting-pipe `stuck_tolerant` episode does not decide these cases.
- R08-R10: three of the nine temperature `stuck_tolerant` episodes the REAL-1 rules call true
  (`real_data_recheck_deficit_min_duration.json:52805-52940`, arm `full`). **Weak proposals**: the engineer's note
  in that file reads the October ones as "unclear rather than true" (a controller holding its setpoint). Not
  taken: 11 Oct (one day after R09) and the five of 21 Nov to 8 Dec, which lie inside R02's weeks and would
  contradict its "exactly one episode on temperature". R10's window ends on 7 Nov 01:20, before the window of R02
  and R14 begins (10 Nov 00:00).
- R11-R13: clean weeks 5, 18 and 28 of ADR-016 A.1 (`weeks.py:12-13`). "Clean" is that list's claim, not a human
  label. Week 28 holds one `noise` reading the findings call unnecessary (19 Jul).

Chart panels of R14: `[[temperature, calculated_heating_temp, outdoor_temp], [measured_pipe_1_temp]]` (Eugene's
goal). The panels of the other cases are in the CS-1 spec.

Generated, 9. `episodes: "1+"`, `silent_channels: []`, tolerance 1/1 (`faults.HIT_WINDOW_AFTER_END` is 60 min),
`source_ref: "INJ"`, expected channel = the fault's channel, period = the event. `count_types` is `["*"]` and
`note` is `""` for G01 to G08; G09 differs in both (below).

| id | type = family | variant | channel | week | day | period (computed by hand from `weeks.py` and `faults.py:163-175`) | ct |
|---|---|---|---|---|---|---|---|
| G01 | spike | default | temperature | 25 | 3 | 2026-06-27 06:00 -> 06:05 | * |
| G02 | temperature_stuck | default | temperature | 26 | 3 | 2026-07-04 10:00 -> 18:00 | * |
| G03 | noise | default | temperature | 27 | 3 | 2026-07-11 14:00 -> 18:00 | * |
| G04 | level_shift | default | temperature | 29 | 3 | 2026-07-25 22:00 -> 2026-07-26 10:00 | * |
| G05 | humidity_stuck | 24h_sigma_0 | humidity | 30 | 3 | 2026-08-01 02:00 -> 2026-08-02 02:00 | * |
| G06 | humidity_offset | -10_72h | humidity | 33 | 3 | 2026-08-22 06:00 -> 2026-08-25 06:00 | * |
| G07 | decouple_temp_up | delta_4 | temperature | 34 | 3 | 2026-08-29 14:00 -> 18:00 | * |
| G08 | decouple_light_down | f_0.25 | light | **37** | 3 | **2026-09-19 10:00 -> 14:00** (until CS-9: week 35, 2026-09-05 10:00 -> 14:00) | * |
| G09 | humidity_stuck | 24h_sigma_0.1 | humidity | 35 | 5 | 2026-09-07 02:00 -> 2026-09-08 02:00 | stuck_fault, stuck_tolerant |

G09: title `Humidity held flat with jitter at the late summer onset`; note `the onset at which the fault check of
the humidity rest level rule lost its faults; only the stuck types count`. Why this variant, why these count
types and why G08 moved: §10.

The periods were computed by the architect without running code. **The schedule is the authority**: CS-1 wrote
the period `schedule_events` gives for (family, variant, week, day) and found the rows G01 to G08 of the first
table equal to it (`cases.json` on main; `test_generated_case_periods_equal_the_harness_schedule`). CS-9 does the
same for G09 and the moved G08.
G06 and G08 are families today's rules almost never catch (types file: 4 % and 0 of 24). They are in the set
because a set of only-caught faults cannot show progress. Their `target` is `null` (D8): the target taxonomy does
not detect them either, so they are expected to stay missed unless ADR-101 §3.3 changes.

### 5.1 The cases a humidity rule is read on (amendment of §10)

Eugene checks the humidity rest-level rule of `agent/HI-10R` on the control set once the set exists. These are
the cases to read for it, as the committed `cases.json` holds them:

| Case | What it is | What it says about a humidity rule |
|---|---|---|
| R01 | **Real saturation**: humidity at its upper limit from 24 Nov 17:45 to 25 Dec 07:15 (25 Dec 08:50 from `T-R01-END` on, §12) (`cases.json:15-60`); exactly one episode of any type; `cause open` | whether a month at the limit is one episode, many pieces or silence. See open question 9: a rule that calls the limit a rest gives silence, and R01 reads silence as missed |
| R11, R12, R13 | Normal winter, spring and summer weeks; `humidity` is one of the six channels; no episode of any type | the false-alarm side: a flat night at a usual level must stay silent. R13 (week 28) is the summer one |
| G05 | **A really stuck sensor, by construction**: humidity held at its onset value for a day, no jitter, week 30 day 3, 1 Aug 02:00 | a frozen sensor is still found. Counts every type, so read its `matched_by_source` line: today's exact flat-line rule `stuck_fault` can pass it without the per-site stuck check (`baseline_rules.md:112`, `:127`) |
| G09 | The same kind of freeze with jitter at 7 Sep 02:00, the onset where the fault check lost its faults; only the stuck types count | the deciding case: it passes only when a stuck check reports the freeze at that onset |
| R04 | Real one-sample humidity step at the end of the saturation | not a flat-line case; it shows that the end of the plateau is not swallowed |
| G06 | Humidity offset for three days | not a flat-line case; expected to stay missed |

Covered: real saturation at the limit (R01) and a frozen humidity sensor (G05, G09). **Not in the set:** a real
frozen humidity sensor away from the limit. The architect knows none in the tenant year; "really stuck" is
generated. "At 100 %" is the findings' reading of R01 (title `Humidity saturated for a month`); the cases file
holds no value and the architect saw no reading.

How the rule is read on the set (a later run, not planned here): the one command of D9 on `origin/main` (CS-8)
and once more on a checkout that holds both the set and the rule; then the per-case lines of the cases above,
with `matched_by_source`, are compared. Both scores must carry the same `set_version` and `cases_sha256`.

## 6. Alternatives rejected

- **Score per episode (precision/recall over all episodes of the year).** Needs a label for every episode; 124 on
  the page today, none human. Twenty cases Eugene can look at on a chart are labelled in one sitting.
- **Test internal functions (`detect`, `group_alerts_into_episodes`).** The refactoring changes them; the measure
  must outlive it.
- **Read production through the API.** Read-only is allowed, but production state is not reproducible per commit
  and a change cannot be measured before it ships.
- **A weighted score.** One case, one point: nothing to tune toward a number (`rules/common.md` 3).
- **(Amendment) Merge R02 and R14 into one case.** Eugene asked to keep both. They also fail for different
  reasons: R02 on pieces, R14 on the missing type, so the two lines show which half a change fixed.
- **(Amendment) Express "none on the setpoint" as a fifteenth case expecting `0`.** One statement would become two
  points, and an episode that lists the air and the setpoint together would fail it although it is the right
  episode (D4).

## 7. Open questions for Eugene

1. Shadow episodes count in the score (D4, the goal's wording). If only what the operator is alerted on should
   count, it is one constant in `score.py` and a new `set_version`. Recommendation: keep all, read
   `matched_by_source`.
2. matplotlib in `~/Projects/grovsen-sn-venv`: if missing, the one command stops at once with the `pip install`
   line (D7, D9). Say if it should go into `requirements-dev.txt` and CI instead (two more owners).
3. A real switch for one site kind alone needs a small change under `src/` (D6). Recommendation: decide after the
   first run shows how far filter and switch disagree on the `site_detectors` arm.
4. R08-R10 rest on a rule's "true" that the engineer doubted (§5). Drop, keep or replace after the charts.
5. The scratch copy of the tenant file in the system temp directory (D3) follows REAL-1. Say if it is not wanted.
6. (Amendment) The end of the cold condition: the findings say 16 Dec, the goal says 24 Dec. R02 and R14 both
   expect the end at 25 Dec 00:00 (R02 within 24 h, R14 within 48 h); an episode that ends on 16 Dec fails both.
   Recommendation: fix the end on the charts of R02 and R14, which show both dates. The start times are days, not
   times, for the same reason.
7. (Amendment) `stuck_at_physical_limit` is in the goal's list of target names but not in §3.1 of the ADR-101
   copy the architect could read, and no type key uses it. R01 (humidity at saturation for a month) has the key
   `stuck_fault`, so its target reads `stuck`. If R01 belongs to `stuck_at_physical_limit`, it needs its own type
   key (an architect edit of the CS-1 spec, or of `types.json` and R01 after CS-1). Recommendation: decide with
   the R01 chart; nothing in the score depends on `target` yet.
8. (Amendment) `humidity_offset` and the two `decouple_*` families have `target` `null` because ADR-101 §3.3 says
   they are not detected. Say if G06 to G08 should leave the set for that reason. Recommendation: keep them, they
   cost nothing and show it if that changes.
9. (Amendment of §10) R01 expects exactly one episode for the month of saturation. A rest-level rule exists to
   keep the per-site stuck check silent while humidity rests at a usual level, the limit included. With such a
   rule R01 can only pass through another source, and reads missed when all are silent. Both readings of
   saturation are defensible; they cannot both be the expectation. Recommendation: decide on the R01 chart
   together with open question 7 (`stuck_at_physical_limit`); until then read R01's line as a count of pieces,
   not as a verdict on the rule. R01 is not changed here.
10. (Amendment of §10) G09's variant is an inference, not read from the report of `agent/HI-10R` (§10.2). CS-9
    reads the report first and stops if it names something else.
11. (Amendment of §10) Whether the rest-level rule acts in the control set's upload at all. By ADR-090 D4 the
    levels per season are built "only with a stored season map"; the set uploads one file into an empty scratch
    site (D3). If no season map exists there, the two runs of §5.1 are equal and say nothing about the rule. The
    run on the rule's branch must first show that the rule was active (the fault check has `build_active` for
    this); that run is not planned here.
12. (Amendment of §10) G05 keeps `count_types: ["*"]`, so it can pass without the per-site stuck check (§5.1).
    Say if G05 should count the stuck types only, like G09: one edit of `cases.json` and a new `set_version`.
    Recommendation: leave it; G05 then says "a frozen sensor is reported by something", G09 says "by a stuck
    check".

## 8. Tasks

| Task | What | Depends on | Base |
|---|---|---|---|
| CS-1 | `cases.json`, `types.json`, `schema.py` + tests | — | origin/main |
| CS-2 | `episodes.py`, `score.py` + tests | — | origin/main |
| CS-3 | `generated.py` + tests | — | origin/main |
| CS-4 | `charts.py` + tests | — | origin/main |
| CS-5 | `run.py` (today's score) + tests | CS-1, CS-2, CS-3, CS-4 | origin/main |
| CS-6 | `switches.py`, `leave_one_out.py` + tests | CS-5 | agent/CS-5 |
| CS-7 | `run_all.py` + tests | CS-6 | agent/CS-6 |
| CS-8 | the run on Eugene's Mac; commit two counts-only files | CS-7, CS-9 | origin/main |
| CS-9 | G09 added and G08 moved in `cases.json`; `test_schema.py` follows | CS-1 | origin/main |
| CS-12 | Labels of R01 to R14 set to `confirmed_by_eugene`, the note sentence, `set_version` 3 (§11) | CS-9 (merged only after the gate `CS-BASELINE-G` has passed, §11.2 (d)) | origin/main |

CS-9 (amendment of §10) touches `cases.json` and `test_schema.py` only, files no task of the stack CS-5 -> CS-6 ->
CS-7 edits, so it runs beside that stack. CS-8 waits for it: the first score must be of the set with 23 cases.

CS-1..CS-4 run in parallel; each creates the same zero-byte `tests/research/control_set/__init__.py`, so the four
branches merge without a conflict. CS-5 lists CS-4 only so that the stack CS-5 -> CS-6 -> CS-7 (one PR) starts
from a main that holds `charts.py`. All owner rows: `tests/` is qa-engineer's (`CLAUDE.md`, File ownership); no
edit point outside it.

## 9. Amendment of 2026-12-23 (Eugene's second goal; all tasks were still `todo`, attempts 0)

No task was added or removed; no `files_scope`, `depends_on`, assignee or model changed.

| # | Change | Where in this ADR | Tasks edited |
|---|---|---|---|
| 1 | Renumbered ADR-101 -> ADR-102 (file renamed, slug kept); every control-set reference follows | header | goal, CS-1..CS-8 (text only) |
| 2 | Real case R14 (14 real, 22 cases); type key `setpoint_not_reached`; `expected.silent_channels` and the fail reason `silent_channel_episode`; R02 reconciled with R14; the conflict rule lets two "exactly one" cases share one episode | D2, D4, D8, L3, L6, L7, §4.1, §4.4, §5 | CS-1, CS-2, CS-4, CS-5, CS-8 |
| 3 | "Cause open": R01, R02, R14 carry the note and expect one episode; the validator links the two | D2, §5 | CS-1 |
| 4 | `target` beside `name` in `types.json` | D8, §4.2 | CS-1 |

What the amendment costs: one more field in every `expected` block and two more keys in every score entry (CS-2);
R02 now claims an end eight days later than the findings did (open question 6); today's score has one case that
cannot pass yet (L7).

## 10. Amendment of 2026-12-23, the third goal: G09, and G08 moved (CS-9)

State when written: CS-1 to CS-4 are `done` with a verifier PASS; `cases.json` with 22 cases and `set_version` 1
is in the main checkout. CS-5 to CS-8 are `todo`. No score exists.

### 10.1 Why

The fault check of the humidity rest-level rule (`agent/HI-10R`) lost 8 of 124 generated faults; 6 were allowed.
All 8 are at one onset: week 35, day 5 (Eugene's goal). Eugene chose to read the rule on the control set, once
the set exists. The set had no case at that onset, so it could not show the loss.

### 10.2 Which fault G09 is

**The onset.** Week 35 is the 22nd of the 25 clean weeks (index 21 of `weeks.CLEAN_WEEKS`, `weeks.py:12-14`).
Its day-5 event starts at `ONSET_HOURS[(21 + 3) % 6]` = 02:00 (`faults.py:56`, `:168-171`), on
`week_start(35)` + 4 days = 7 Sep. Every family without a fixed hour has its week-35 day-5 event at
**2026-09-07 02:00 UTC**.

**The family.** Humidity families of the schedule: `rh_offset`, `humidity_stuck` (8 variants), `humidity_offset`
(4 variants) (`faults.py:94-126`). The fault check runs "all eight humidity_stuck variants" and nothing else
(task `HI-10`, STEP 2). Eight lost faults at one onset is what one lost onset gives in that check: the eight
variants share it. **Inference, not read** (§0 item 7).

**The variant: `24h_sigma_0.1`.** Only one of the eight can be in the frame: all hold the same channel from the
same minute, and of two overlapping events the later one overwrites the earlier (`faults.py:35-38`). Chosen for
what the case must decide:

| Variant | For | Against |
|---|---|---|
| `24h_sigma_0` | differs from G05 in the onset only | today's exact flat-line rule `stuck_fault` reports it whatever the per-site check does (`baseline_rules.md:112`, `:127`): the case would pass with the rule's loss in it |
| **`24h_sigma_0.1`** | jitter keeps the exact flat-line rule out, so only a jitter-tolerant stuck check can report it; same hold length as G05; the per-site check found all eight variants equally often before the rule (`product_stuck.md:61-68`), so no variant is the easy one | differs from G05 in two things, onset and jitter |
| an `8h_*` variant | a shorter fault | no reason to prefer it: the hold level, which is what a rest-level rule looks at, is the same value (`faults.py:269-276`) |

**Count types: `stuck_fault`, `stuck_tolerant`, not `*`.** Today's rules report 21 of 24 `24h_sigma_0.1` test
events, with a median delay of 1450 min for a 1440 min fault (`baseline_rules.md:114`, run of 2026-12-09): they
fire on the step back when the hold ends, as `statistical` and `noise`, never as `stuck_fault` (`:128`). With `*` and the one-hour end tolerance that would pass G09 without any
stuck check. Both stuck keys are listed, as R08 to R10 do, so that the case survives the merge of the stuck
detectors into one type (D8); with jitter in the fault, `stuck_fault` cannot be what passes it today.
Trade-off: G09 is the only generated case that does not count every type, so "generated" is no longer one rule
(§5 says so), and a correct report under an unmapped source name would not count; such a source is listed in
`unmapped_sources`, so it is seen.

G09 says nothing about the two other humidity families: the fault check did not run them.

### 10.3 G08 moves from week 35 to week 37

G08 (`decouple_light_down`, light) held week 35 day 3. `build_generated` refuses two cases in one week
(`generated.py:91-94`) and `test_generated_cases_use_distinct_test_weeks` demands distinct weeks. So the answer to
"does CS-3 need a code change when a case is added" is: **no for a case in a free week; G09's week was taken.**

| Option | Cost | Taken |
|---|---|---|
| **Move G08 to week 37, day 3** (the next free test week; fixed hour 10, so 19 Sep 10:00 -> 14:00) | One expectation of an unscored set changes its date. G08 is expected to stay missed (§5), and its light is two weeks later in the season | **yes** |
| Let `generated.py` allow two events in one week when channels and periods are apart | Edits merged code and its test (CS-3's files), drops the simple rule "one event per week" of D5, and the goal limits CS-9 to `cases.json` and `test_schema.py` | no |
| Put the humidity case at another onset | Not the onset Eugene named | no |

`test_generated.py:60-65` uses the old G08 row (week 35 day 3) as a fact about the schedule. It stays true: the
schedule did not change, only the set's choice. That file is not edited.

### 10.4 What changes, and where

| # | Change | Where in this ADR | Tasks |
|---|---|---|---|
| 1 | G09 (9 generated, 23 cases) | header, D2, D3, D5, D10, L3, L8, §4.4, §5, §5.1 | new CS-9; text of CS-3 and CS-5; CS-8 now also depends on CS-9 |
| 2 | G08: week 35 -> 37, period follows | §5 | CS-9 |
| 3 | `set_version` 1 -> 2 | D2, §4.1, §4.4 | CS-9 |
| 4 | The cases a humidity rule is read on | §5.1, open questions 9 to 12 | none |

Tasks not changed in content: CS-1, CS-2, CS-4 (done), CS-6, CS-7 (their text names no count of cases). CS-1's
spec and acceptance keep "22" and "14 8": they are the record of what was verified then; its notes point here.
**CS-3 is merged already** and needs no code change (D5); its text now says nine.

What the amendment costs: one more point in the score (4.3 instead of 4.5 per case); a generated case with its
own count types; G08 on another date than every earlier text; and a case whose variant rests on an inference
until CS-9's STEP 0 has read the report.

## 11. Amendment of 2026-12-24: Eugene confirmed signal or silence for R01 to R14 (CS-12)

State when written (read in the main checkout; the architect has no shell, so nothing was run and `origin/main`
was not read): `cases.json` holds 23 cases, `set_version` 2, all `proposed`. The two score files of the first run
are committed (`tests/research/results/control_set_score.json` and `control_set_leave_one_out.json`:
`set_version` 2, `cases_sha256` beginning `7aa5f6fe7718`, total 9 of 23, confirmed 0 of 0, run of
2026-12-24T03:07Z on commit `f58d1fbb239e`).

### 11.1 What Eugene confirmed, and what he did not

As the orchestrator's goal of 2026-12-24 reports it (the architect did not see the message itself): Eugene was
shown a list that proposed, for each of the 14 real cases, "signal expected (an episode is shown)" or "silence
expected", with a short description of each case and four charts (R01, R02, R03, R10). He answered "Згоден"
("I agree") on 2026-12-24.

| Confirmed as | Cases | `expected.episodes` in `cases.json` today |
|---|---|---|
| signal | R01, R02, R04, R14 | `1` |
| signal | R08, R09, R10 | `1+` |
| silence | R03, R05, R06, R07, R11, R12, R13 | `0` |

The list equals the file: no expectation changes. R10: the AI agronomist's reading was "unclear"; Eugene
confirmed it as a signal all the same, and his word is the label (D2).

**Not confirmed.** He did not see the exact periods or the tolerances. So the confirmation covers signal or
silence per case and nothing else. Still the architect's proposal for every one of the 14: `expected.period`,
both tolerances, whether a signal is "exactly one" (`1`) or "one or more" (`1+`), `count_types`, the channels,
the type key. The generated cases G01 to G09 were not in the list and stay `proposed`.

D2's condition ("a message of Eugene that names the case ids") is met by a list of the 14 ids and one word of
agreement to the whole list. He did not answer case by case; that is said here so that nobody reads more into it.

### 11.2 Decisions

**(a) One label field, with the limit of the confirmation in the note.** `label_status` becomes
`confirmed_by_eugene`, `confirmed_by` `eugene`, `confirmed_at` `2026-12-24` for R01 to R14. Each of the 14 notes
gains the sentence `Confirmed signal or silence only; period limits not confirmed.` (no digit, as the validator
demands). Rule for the text: an empty note becomes the sentence; a note with text keeps its text and gets
`. ` and the sentence after it. So R01, R02 and R14 still begin with `cause open`, and the validator's link
(`schema.py:256-257`: a `cause open` note expects exactly `1`) still holds and is still tested.

| Option | Cost | Taken |
|---|---|---|
| **`confirmed_by_eugene` + the sentence in `note`** | The label word is stronger than what was confirmed; a reader of the score's `confirmed` line must know §11.4. The limit lives in free text, which no code reads | **yes** (Eugene's goal) |
| A third status (`confirmed_signal_or_silence`) or a new key (`confirmed_scope`) | Exact, but it changes `schema.py`, `score.py`, `charts.py` and the three `ai_check` modules that know two statuses (`ai_check/score.py:71`), and their tests: six files and a second owner-sized task for one sentence | no |
| Wait until the periods are confirmed too | The 14 answers Eugene gave would stay unrecorded, and the score's `confirmed` line would stay 0 of 0 | no |

**(b) `set_version` 3, although no expectation changed.** D2 said a confirmation does not raise the version.
Reversed for this and every later label change (D2 now says so): the committed baseline files carry version 2
and the hash of the version-2 file; any edit of `cases.json` changes the hash anyway, and a hash says only
"different". The version is what tells a reader that a score was taken on the confirmed labels. Cost: "a new
version" no longer means "the expectations moved"; §11.3 is the table that says which versions compare.

**(c) Tests: adapt, do not pin.** `test_schema.py` says in its docstring that no test demands a committed case
is `proposed` (`test_schema.py:4`). Read on 2026-12-24: none of its tests counts labels, so the expected outcome
is that the file is **not edited at all**. CS-12 may change an assertion only when it fails on the confirmed
file because of a label count, and adds no test that demands a `label_status`, a confirmer, a date or a
`set_version`: Eugene's next answer would break it. Cost: nothing in CI stops a later task from setting the 14
back to `proposed`; the guard for that is `check-tasks` and review, not a test.

**(d) CS-12 is merged only after the gate `CS-BASELINE-G` has passed; the orchestrator holds that order.** The
gate checks on `origin/main` that the committed score has the `set_version` and the `cases_sha256` of the
`cases.json` beside it (ADR-111 §9.5). After CS-12 they differ (3 against 2, and another hash), so a gate whose
verifier had not passed yet could not pass without a new run on the Mac. ADR-111 §9.6 in this checkout already
holds the gate's raw output (run on `5f0c9331`, 2026-12-24); whether its verifier has passed was not read.

| Option | Cost | Taken |
|---|---|---|
| `depends_on: CS-BASELINE-G` | Mechanical, but the task list of this checkout shows the gate `todo` with `passes` false and there is no local branch `agent/CS-BASELINE-G`; `dispatch.sh:137-147` would refuse CS-12 on a state that looks stale, and Eugene's 14 answers would wait on bookkeeping | no |
| **A line for the orchestrator in the task's notes: gate PASS before CS-12 is merged** | A rule a person keeps, not a script | **yes** |

### 11.3 Which scores compare

| `set_version` | What it is | Compared with the version before |
|---|---|---|
| 1 | 22 cases (CS-1) | no score exists |
| 2 | G09 added, G08 moved (CS-9). **The run-1 baseline is of this version** | not comparable: a case more, an expectation moved |
| 3 | The labels of R01 to R14 and their notes (CS-12). **The labels changed, not the expectations** | **comparable** in `total`, `by_type` and every per-case line: every `expected` block, period, tolerance, channel, type, id and the order of the cases are equal, and CS-12's acceptance proves it by comparing the two files key by key. **Not comparable:** the `confirmed` block (0 of 0 on version 2; of 14 cases on version 3) |
| 4 | R01's end 25 Dec 08:50, R01's end tolerance and R04's start tolerance 0.1 h (`T-R01-END`, §12). **Two `expected` blocks changed** | **comparable per case for the 21 cases other than R01 and R04**: their `expected` blocks, ids and order are equal, and a case's line depends on its own block and the stored episodes only. **Not comparable:** the lines of R01 and R04, and therefore `total`, `confirmed` and the `by_type` lines that hold them, unless the two cases are taken out of both sides. A change of R01 or R04 between a version 3 and a version 4 score of the same product code is the effect of the label, not a detector gain |

So the run-1 baseline counts (9 of 23, and each case's line) stay the figures a later run is compared with. The
rule of ADR-111 §9.1 ("if Eugene corrects a label, the baseline and every change merged since are scored again")
does not apply: nothing was corrected. The two committed score files are **not edited** and stay the record of
version 2; ADR-111 §9.2 and §9.6 stay true for the commit they name.

What the `confirmed` line of the first version-3 run will read is not known and is not briefed. Reading the
version-2 per-case lines against the new labels by hand is possible (the lines are the same), but the number is
a run's to give.

### 11.4 How to read a confirmed case that fails

`score.py:210` counts a case in the `confirmed` block by its `label_status` and judges it by its whole
`expected` block. Eugene confirmed one part of that block. For a `confirmed_by_eugene` case of R01 to R14:

| Line of the case | Against what |
|---|---|
| signal case, `matched: 0` (reason `count`) | **Eugene's label**: he expects an episode and there is none |
| silence case, `matched` above 0 | **Eugene's label**: he expects none |
| signal case with `matched` 1 or more that fails (`count` on a `1` case with several pieces, `start_out_of_tolerance`, `end_out_of_tolerance`, `silent_channel_episode`) | the **proposal** (pieces, period limits, the silent channel), not yet Eugene's |
| `error` | neither; the case could not be judged |

`matched` counts only episodes of the case's `count_types` on its channels inside its window, so the first two
rows also rest on the unconfirmed window and types: R14 reads "missed" while no `setpoint_not_reached` detector
exists, whatever else fires on the air. No code makes this split; it is a reading rule. If the split should be
a number (a "signal or silence only" score beside the full one), that is a change of `score.py` and a new task.

### 11.5 What changes, and where

| # | Change | Where in this ADR | Tasks |
|---|---|---|---|
| 1 | R01 to R14: `confirmed_by_eugene`, `eugene`, `2026-12-24`; the note sentence | header, D2, L4, §5 heading, §11 | new CS-12 |
| 2 | `set_version` 2 -> 3; the version now also marks the label state | D2, §11.2 (b), §11.3 | CS-12 |
| 3 | `test_schema.py` only if a count fails; no test of a label | §11.2 (c) | CS-12 |

Not changed: any `expected` value, period, tolerance, channel, type or id; `types.json`; `schema.py`; the two
score files; every other task. CS-12 edits `cases.json` and at most `test_schema.py`, both `tests/`
(qa-engineer's row).

What the amendment costs:

- The word `confirmed_by_eugene` now stands on cases whose periods he has not seen (§11.2 (a), §11.4).
- After CS-12 the committed score files no longer match the committed `cases.json`. Tools that pair a score with
  the cases file refuse on a hash mismatch (`leave_one_out.py:337-338`; `ai_check/episodes.py:120-122`, the
  preparation of the paid check of ADR-113). Until a version-3 run exists they work only on a score and a cases
  file of the same version. **A new run on the Mac is not planned here**; say if it should be a task.
- The examples of §4.1 and §4.4 still show `"set_version": 2` and `proposed`: they are examples of the form.

### 11.6 Open questions after the confirmation

- Question 4 (R08 to R10, a rule's "true" the engineer doubted) is answered: all three are kept, as signals.
- Question 9 (R01: one episode, or silence at a rest level) is answered in half: R01 is a signal, so silence
  reads as missed by Eugene's label. Whether it must be exactly one episode is open.
- Questions 6 (the end of the cold condition, 16 or 24 Dec), 7 (`stuck_at_physical_limit` for R01) and 12 stay
  open: they are about periods, types and count types.
- 13. (New) The period limits and tolerances of the 14, and "exactly one" for R01, R02, R04 and R14, need
  Eugene's eye on charts that show the shaded period (D7). He saw four charts. When he confirms them, the
  sentence leaves the notes and the version rises again; that is a later task.
- 14. (New) G01 to G09: the fault is known by construction, the expectation "one or more within one hour" is
  still the architect's (D2). Not asked on 2026-12-24.

## 12. Amendment of 2027-01-02: the end of R01 is 25 Dec 08:50; two tolerances; `set_version` 4 (`T-R01-END`)

The reasoning, the pins and the reading of the next run are in ADR-101 §11.20 and §11.21. This section is the
record for the set.

**What Eugene confirmed.** On 2 Jan 2027, 10:35 UTC, he typed "Місяць вологості - згоден" to: the month at the
limit ends 2026-12-25 08:50 (last sample at the limit; the first below it is 08:55), not 07:15. This answers
the end of R01's period in question 13 of §11.6. **Not confirmed by him:** R01's start (17:45), "exactly one"
for R01, every tolerance, and anything of R04.

**What follows from it, and who chose it.** With the end 08:50 and the tolerances as they were, R01's window
reaches R04's and the validator refuses the set (rule L6; ADR-101 §11.20.1 F106). The coordinator chose option A
of ADR-101 §11.20.2 under Eugene's standing rule "take the recommended one":

| Field | Version 3 | Version 4 |
|---|---|---|
| R01 `period.end`, `expected.period.end` | `2026-12-25T07:15:00+00:00` | `2026-12-25T08:50:00+00:00` |
| R01 `expected.tolerance_end_hours` | 1 | 0.1 |
| R04 `expected.tolerance_start_hours` | 0.5 | 0.1 |
| R01 `note` | `cause open. Confirmed signal or silence only; period limits not confirmed.` | `cause open. Confirmed signal or silence; period end confirmed by Eugene as the last sample at the limit; period start and tolerances not confirmed.` |
| `set_version` | 3 | 4 |

Nothing else changes: not R04's note, no label field, no `confirmed_at`, no other case, not `types.json`, not
`schema.py`.

| Option | Cost | Taken |
|---|---|---|
| **A: end 08:50 and both tolerances 0.1 h** | Two tolerances change, one of a case Eugene did not speak about. The one episode of R01 must end, and R04's must start, within six minutes of the label; one sample is five. R04's score can move | **yes** |
| C: only `period.end` | No score change; the expectation stays 1 h 35 min early | no |
| B, D | ADR-101 §11.20.2 | no |

**Which scores compare:** the row of version 4 in §11.3. The committed score files are not edited.

**Open after this amendment:** R01's start and "exactly one" (question 13); whether 0.1 h is the tolerance
Eugene wants (his numbers would be version 5); the period limits of the other thirteen real cases.
