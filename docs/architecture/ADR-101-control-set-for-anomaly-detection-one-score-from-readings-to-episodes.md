# ADR-101: Control set for anomaly detection — about 20 fixed situations, one score, measured from readings to episodes

- Status: Proposed (plan only; Eugene accepted step 2 of the plan, "measure first, refactor later", 2026-12-23)
- Date: 2026-12-23
- Deciders: Eugene (goal, labels); architect (design, tasks)
- Tasks: `CS-1` .. `CS-8` in `.agents/tasks.json`, all qa-engineer, all under `tests/research/control_set/`
- Touches no file under `src/`, `web/`, `alembic/`, no production flag, no paid call.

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

Not verified, and said again where it matters:

1. The thread "Redefine anomaly types and simplify detection" is not a file the architect can read. Type names
   below are the names in the code; D8 keeps one place to rename them.
2. Whether `matplotlib` is installed in the project venv, in CI, or in `~/Projects/grovsen-sn-venv`. It is in no
   requirements file (`requirements.txt`, `requirements-dev.txt` read).
3. Any run time. The only measured figure is 46.7-52.0 s per upload arm of the tenant year on the Mac
   (`real_data_recheck_deficit_min_duration.json`, `meta.duration_seconds_per_arm`, commit `e250d16`, 2026-12-14).
4. Which labels the upload's own rules write into `anomaly_episodes.detector` besides `stuck_fault`, `statistical`
   and `noise` (the findings list these three; `anomaly_episode_writer.py:284-289` shows composite labels exist).
   D4 and D7 are written so that an unknown label is counted and named, never dropped.
5. "Today" figures of the goal (18, 55, 47 pieces) were read on the production page. The control set measures a
   scratch run of the current code on the file (D3), which can differ (limit L2).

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
a `confirmed_at` date; `proposed` has both null. The validator rejects every other combination. **All 21 cases
start `proposed`, the generated ones too**: the fault is known by construction, but whether "one or more episodes
within one hour" is the right expectation is Eugene's call. No agent sets `confirmed_by_eugene` without a message
of Eugene that names the case ids; that edit is a later task, not planned here.

`set_version` is 1. A change of any `expected` block, or a case added or removed, raises it. Confirming a label
without changing `expected` does not. Every score prints `set_version` and the sha256 of `cases.json`: two scores
are comparable only when both match.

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
- **generated**: the tenant year with the eight fixed faults injected (D5), written by `corpus.write_raw_csv`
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
  and are **not** episodes here. This is why the cold weeks (R02) have "no episode" today.

Matching and pass rule (`score.py`, pure):

- Window of a case: `[expected.period.start - tolerance_start_hours, expected.period.end + tolerance_end_hours]`.
- An episode **matches** a case when it shares a channel with `expected.channels`, one of its types (D8) is in
  `expected.count_types` (`["*"]` = any, unmapped sources included), and `[start, end]` overlaps the window.
- `episodes: "0"` passes with no match. `"1+"` passes with at least one. `"1"` passes with exactly one match whose
  start lies within `tolerance_start_hours` of the period start and whose end lies within `tolerance_end_hours` of
  the period end.
- `"1"` is added to the goal's "0 or 1+" because "one episode, today 18 pieces" cannot be expressed otherwise.
- A case that cannot be judged (a channel of it is not in the file, its period is outside the file span, a
  generated fault was not injected or was weakened by clipping) is `error`. It counts as not passed and is named.

**The one score** is `passed / all cases`. Beside it: the same for `confirmed_by_eugene` cases only, and per type
name. The output (stdout and `control_set_score.json`) holds case ids, counts, type and source names, the
set version and hashes — never a reading value. The episode list with its timestamps goes to a file outside the
repository only (the charts use it).

### D5. Generated cases: eight events of the existing schedule, seed 0, one upload

`generated.py` builds each event from `(family, variant, week, day)` with `faults.schedule_events`
(`faults.py:163-175`) and injects all eight into one copy of the tenant frame with `faults.inject(..., seed=0)`
(`faults.py:280`; seed 0 as `tests/research/results/baseline_rules.json:3`). One event per week, eight different
test weeks of `weeks.CLEAN_WEEKS_TEST`, so no two interact. The cases file stores week and day **and** the
resulting period; a CS-1 test fails if the schedule no longer gives that period.

Known difference from the committed harness numbers: `product_stuck.json` and `product_pairs.json` were measured
with a calibration frozen on 13 clean weeks; here the upload calibrates itself on the file that holds the faults,
as production would. Eight events of at most 72 h in a year. The figures are therefore not comparable with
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
the episode file is given, white background, plain labels (case id, title, channel keys, UTC).

Split in two so the logic is tested without a plotting library: `chart_plan` (pure: window, panels, spans, labels,
file name) and `render_png` (matplotlib, imported inside the function, `Agg` backend). matplotlib is in no
requirements file (not verified item 2). Adding it means `requirements*.txt` (backend-engineer) and the CI install
step (devops-lead) for a tool one person uses on one machine; not done. Cost: the render test is skipped where
matplotlib is missing, so the first proof of a real PNG is the Mac run (CS-8). `run_all` checks the import before
any upload and prints the one `pip install` line if it fails.

### D8. Type names in one place

`types.json` (§4.2): `sources` maps an episode source (a detector label of today's code) to a type key; `types`
gives each type key a `name`. Cases and `count_types` use type keys; scores are grouped and printed by `name`.
Renaming a type to the thread's word is one edit of `name`; giving two keys the same `name` merges them in the
per-type score. A source that is not in `sources` has the type `unmapped`: counted under `*`, listed by name in
the output.

Type keys are today's code names: detector ids (`stuck_fault`, `stuck_tolerant`, `pair_air_canopy`,
`pair_psychrometric`, `pair_redundant`, `statistical`, `noise`), `drift` (source `drift_watch`),
`setpoint_excursion` (the web section's name; no source writes it today), the fault families of `faults.py:9-23`
for generated cases (`spike`, `temperature_stuck`, `humidity_stuck`, `level_shift`, `humidity_offset`,
`decouple_temp_up`, `decouple_light_down`; `noise` is shared with the detector), and `normal`.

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
The 21 real expectations are judged only on the Mac. No acceptance criterion holds a score.

## 3. Limits of the measure

- L1. LSTM stand-in: a constant score; since ADR-014 B9 the LSTM cannot raise an alert.
- L2. Empty site, one upload, SQLite, the sync path. Production holds earlier uploads, timer runs and binding
  states that already moved, so production counts can differ from the scratch run.
- L3. Twenty-one cases are a ratchet, not an accuracy estimate. One case is 4.8 points.
- L4. Proposed labels are the architect's reading of the two source files, which are themselves an AI reading
  ("NOT a human label"). Until Eugene confirms, the score says "agrees with the proposal".
- L5. Leave-one-out by filter is not causal (D6).
- L6. Cases overlap in time on purpose in one place: R01 and R07 (and R05) lie inside R02's weeks. They count
  different channels or types, so no pair of cases contradicts each other. Rule, tested by CS-1: two cases of the
  same kind that share an expected channel and can count a common type must not have overlapping windows when one
  expects `0` or `1` and the other `1` or `1+`. Real and generated cases are scored on different uploads (D3).

## 4. Shapes (the contract)

### 4.1 `cases.json`

```json
{
  "set_version": 1,
  "timezone": "UTC",
  "generated_seed": 0,
  "sources": {"F": "analysis/browser-check-2026-12-23/findings.md", "T": "analysis/detector-types-generated-vs-real-2026-12-23.md",
              "RR": "tests/research/results/real_data_recheck_deficit_min_duration.json",
              "W": "tests/research/injection/weeks.py", "INJ": "tests/research/injection/faults.py"},
  "cases": [
    {
      "id": "R01", "kind": "real", "type": "stuck_fault", "title": "Humidity saturated for a month",
      "channels": ["humidity"],
      "period": {"start": "2026-11-24T17:45:00+00:00", "end": "2026-12-25T07:15:00+00:00"},
      "expected": {"episodes": "1", "channels": ["humidity"], "count_types": ["*"],
                   "period": {"start": "2026-11-24T17:45:00+00:00", "end": "2026-12-25T07:15:00+00:00"},
                   "tolerance_start_hours": 6, "tolerance_end_hours": 1},
      "label_status": "proposed", "confirmed_by": null, "confirmed_at": null,
      "source_ref": "F", "note": "",
      "chart_panels": [["humidity"], ["measured_hd"], ["temperature", "outdoor_temp"]],
      "generated": null
    }
  ]
}
```

A generated case has `"generated": {"family": "...", "variant": "...", "week": 25, "day": 3}` and
`"chart_panels": null`. No other key is allowed anywhere.

### 4.2 `types.json`

```json
{"types": {"stuck_fault": {"name": "stuck_fault"}, "normal": {"name": "normal"}},
 "sources": {"stuck_fault": "stuck_fault", "drift_watch": "drift"}}
```

### 4.3 Normalised episode

```json
{"channels": ["humidity"], "start": "2026-11-24T21:55:00+00:00", "end": "2026-11-25T09:10:00+00:00",
 "sources": ["stuck_fault"], "table": "anomaly_episodes", "mode": null, "ongoing": false}
```

`mode` is `alert` or `shadow` for a site row, null otherwise.

### 4.4 Score

```json
{"set_version": 1, "cases_sha256": "...", "total": {"passed": 0, "cases": 21},
 "confirmed": {"passed": 0, "cases": 0},
 "by_type": [{"name": "statistical", "passed": 0, "cases": 4}],
 "cases": [{"id": "R01", "result": "fail", "reason": "count", "expected": "1", "matched": 18,
            "matched_by_source": {"stuck_fault": 18}}],
 "unmapped_sources": [], "meta": {}}
```

`result` is `pass`, `fail` or `error`; `reason` is `count`, `start_out_of_tolerance`, `end_out_of_tolerance`,
`channel_missing`, `period_outside_file`, `not_injected` or null. The numbers above are an example of the form,
not a measurement.

## 5. The cases (all `proposed`)

Real, 13. Times UTC. "ct" = `count_types`; tolerance in hours start/end.

| id | type | title | expected channels | expected period | episodes | ct | tol | ref |
|---|---|---|---|---|---|---|---|---|
| R01 | stuck_fault | Humidity saturated for a month | humidity | 2026-11-24 17:45 -> 2026-12-25 07:15 | 1 | * | 6/1 | F |
| R02 | setpoint_excursion | Cold weeks, air far below the heating setpoint | temperature | 2026-11-12 18:10 -> 2026-12-17 00:00 | 1 | * | 24/24 | F |
| R03 | pair_air_canopy | Steady plant to air offset at night | temperature, measured_plant_temp | 2026-12-26 16:00 -> 2026-12-30 09:00 | 0 | pair_air_canopy | 0/0 | F |
| R04 | statistical | Humidity step down in one sample | humidity, measured_hd | 2026-12-25 09:05 -> 2026-12-25 09:35 | 1 | * | 0.5/1 | F |
| R05 | statistical | Heating pipes switching on and off | measured_pipe_1_temp, measured_pipe_2_temp | 2026-12-03 00:00 -> 2026-12-10 00:00 | 0 | statistical | 0/0 | F |
| R06 | statistical | Deficit rises with the midday sun | measured_hd | 2026-10-19 00:00 -> 2026-10-26 00:00 | 0 | statistical | 0/0 | F |
| R07 | statistical | Small deficit changes near saturation | measured_hd | 2026-12-04 00:00 -> 2026-12-12 00:00 | 0 | statistical | 0/0 | F |
| R08 | stuck_tolerant | Air temperature flat at night, first | temperature | 2026-10-02 02:05 -> 2026-10-02 05:20 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR |
| R09 | stuck_tolerant | Air temperature flat at night, second | temperature | 2026-10-10 01:00 -> 2026-10-10 03:55 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR |
| R10 | stuck_tolerant | Air temperature flat in the evening | temperature | 2026-11-06 21:10 -> 2026-11-06 23:20 | 1+ | stuck_fault, stuck_tolerant | 2/2 | RR |
| R11 | normal | Normal winter week | the six measured channels | 2026-02-05 00:00 -> 2026-02-12 00:00 | 0 | * | 0/0 | W |
| R12 | normal | Normal spring week | the six measured channels | 2026-05-07 00:00 -> 2026-05-14 00:00 | 0 | * | 0/0 | W |
| R13 | normal | Normal summer week | the six measured channels | 2026-07-16 00:00 -> 2026-07-23 00:00 | 0 | * | 0/0 | W |

"The six measured channels": `temperature`, `humidity`, `measured_plant_temp`, `measured_hd`,
`measured_pipe_1_temp`, `measured_pipe_2_temp` (`tenant_1_s_roles.json:7-12`).

Why these, and what to look at on the charts:

- R01: findings Part 1 item 2 and Part 2 "Missed". The start has a `noise` episode about 3.5 h earlier (Part 3):
  inside the 6 h start tolerance, so it counts as a second piece. Deliberate; Eugene may narrow it.
- R02: start from the one right `statistical` episode (12 Nov 18:10, Part 3); the end is a date only (16 Dec),
  hence midnight and 24 h. Nightly pair episodes list `temperature` and count here: one cold episode, not nightly
  pieces, is the proposal.
- R03: the four nights checked on the chart (Part 1 item 1). Only `pair_air_canopy` is counted. The 68 h episode
  of 23-26 Dec may reach into the window; the chart will show whether 16:00 is the right start.
- R04: Part 1 item 3. R01's window ends at 08:15 (end tolerance 1 h) and R04's starts at 08:35 (start tolerance
  0.5 h), so the end of the plateau and the step are never counted for each other.
- R05, R06, R07: Part 3. Weeks that hold the named examples (3 Dec and 9 Dec pipe steps; 21 Oct; 6 and 9 Dec).
  Only `statistical` is counted, so a resting-pipe `stuck_tolerant` episode does not decide these cases.
- R08-R10: three of the nine temperature `stuck_tolerant` episodes the REAL-1 rules call true
  (`real_data_recheck_deficit_min_duration.json:52805-52940`, arm `full`). **Weak proposals**: the engineer's note
  in that file reads the October ones as "unclear rather than true" (a controller holding its setpoint). Not
  taken: 11 Oct (one day after R09) and the five of 21 Nov to 8 Dec, which lie inside R02's weeks and would
  contradict its "exactly one episode on temperature".
- R11-R13: clean weeks 5, 18 and 28 of ADR-016 A.1 (`weeks.py:12-13`). "Clean" is that list's claim, not a human
  label. Week 28 holds one `noise` reading the findings call unnecessary (19 Jul).

Generated, 8. `episodes: "1+"`, `count_types: ["*"]`, tolerance 1/1 (`faults.HIT_WINDOW_AFTER_END` is 60 min),
`source_ref: "INJ"`, expected channel = the fault's channel, period = the event.

| id | type = family | variant | channel | week | day | period (computed by hand from `weeks.py` and `faults.py:163-175`) |
|---|---|---|---|---|---|---|
| G01 | spike | default | temperature | 25 | 3 | 2026-06-27 06:00 -> 06:05 |
| G02 | temperature_stuck | default | temperature | 26 | 3 | 2026-07-04 10:00 -> 18:00 |
| G03 | noise | default | temperature | 27 | 3 | 2026-07-11 14:00 -> 18:00 |
| G04 | level_shift | default | temperature | 29 | 3 | 2026-07-25 22:00 -> 2026-07-26 10:00 |
| G05 | humidity_stuck | 24h_sigma_0 | humidity | 30 | 3 | 2026-08-01 02:00 -> 2026-08-02 02:00 |
| G06 | humidity_offset | -10_72h | humidity | 33 | 3 | 2026-08-22 06:00 -> 2026-08-25 06:00 |
| G07 | decouple_temp_up | delta_4 | temperature | 34 | 3 | 2026-08-29 14:00 -> 18:00 |
| G08 | decouple_light_down | f_0.25 | light | 35 | 3 | 2026-09-05 10:00 -> 14:00 |

The periods were computed by the architect without running code. **The schedule is the authority**: CS-1 writes
the period `schedule_events` gives for (family, variant, week, day) and reports any difference from this table.
G06 and G08 are families today's rules almost never catch (types file: 4 % and 0 of 24). They are in the set
because a set of only-caught faults cannot show progress.

## 6. Alternatives rejected

- **Score per episode (precision/recall over all episodes of the year).** Needs a label for every episode; 124 on
  the page today, none human. Twenty cases Eugene can look at on a chart are labelled in one sitting.
- **Test internal functions (`detect`, `group_alerts_into_episodes`).** The refactoring changes them; the measure
  must outlive it.
- **Read production through the API.** Read-only is allowed, but production state is not reproducible per commit
  and a change cannot be measured before it ships.
- **A weighted score.** One case, one point: nothing to tune toward a number (`rules/common.md` 3).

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
| CS-8 | the run on Eugene's Mac; commit two counts-only files | CS-7 | origin/main |

CS-1..CS-4 run in parallel; each creates the same zero-byte `tests/research/control_set/__init__.py`, so the four
branches merge without a conflict. CS-5 lists CS-4 only so that the stack CS-5 -> CS-6 -> CS-7 (one PR) starts
from a main that holds `charts.py`. All owner rows: `tests/` is qa-engineer's (`CLAUDE.md`, File ownership); no
edit point outside it.
