# ADR-106: S2 — group A re-verified: which removal candidates are pure simplification, and the tasks for those that are

- Status: **Proposed, 2026-12-24.** Plan only: eleven tasks in `.agents/tasks.json` (§7). This ADR changes no code.
- Date: 2026-12-24
- Deciders: Eugene (the goal, the rule "simplify without loss of functionality", the gate `CS-BASELINE-G`, the
  floor rule); architect (D1 to D9 below)
- Related: ADR-101 §8.3 and §8.4 (simplification is kept apart from changes of behaviour), ADR-102 (control set,
  D9 the Mac command, D10 what CI checks), ADR-104 (S1-ORPHANS, the first item of group A), ADR-105 (the
  collection floor follows deliberate deletions by the measured amount). Source of the candidates: the backend
  view of `analysis/detection-refactor/independent-reviews-2026-12-23.md`, group A, items 2 to 9.
- Hard limits: no behaviour change; no snapshot under `tests/fixtures/` is edited; a candidate whose output
  reaches an alert, an API response field, a stored column or the web UI is not planned here.

## 1. What was read, and what was not

Read and Grep on the working checkout, 2026-12-24. Nothing was run: the architect has no shell.

**The checkout is not `origin/main`.** It is the branch `claude/project-thread-255m40`. Its `src/` and `tests/`
do not contain PR 384 (the eight modules of S1-ORPHANS are still on disk, `tests/parity/_golden_corpus.py:257`
still lists `src.models.anomaly_embedding`) and its `.github/workflows/backend-tests.yml:102` still says
`MIN_TESTS: "6000"`, not 5870. `origin/main` could not be fetched or read. So the goal's "verify on current
origin/main" was **not met as worded**: every fact below is of this checkout. PR 384 deletes eight modules and
their tests and changes one line of `_golden_corpus.py`; none of the files this ADR reasons about is among them,
but that is an inference, not a reading. Therefore every task starts with a STEP 0 in which the worker repeats
the caller search on its own base with `git grep` and stops with `blocked` on any difference, and the verifier
repeats it on `origin/main`. Line numbers are of the checkout; places are found by content.

Not read: the Railway environment (whether `BIAS_EMA_SPAN` or a `MAHALANOBIS_*` variable is set there); files
ignored by git; `web/` beyond a Grep for the response field names.

## 2. Verification table

"Reaches user?" means: an alert, an API response field, a stored column, the web UI.

| # | Candidate | Callers read | Reaches user? | Verdict |
|---|---|---|---|---|
| 1 | Multivariate Mahalanobis: `multivariate_mahalanobis_detector.py`, `mahalanobis_calibration.py`, pipeline block | Only product importer: `comprehensive_pipeline.py:60-62`. The block `:1197-1235` is inside `if _MAHALANOBIS_HISTORY_VOTE_ENABLED:`; the flag is the literal `False` (`:255`), not read from the environment, assigned nowhere else. With the flag True the block still writes no vote (`:1235`, "intentionally omitted"), only a log line. `_load_mahalanobis_history` (`:2010`) and `_rollback_quietly` (`:484`) are called only from that block | **No.** The review is right | **Pure simplification.** Tasks `S2-MAHAL-PIPE`, `S2-MAHAL-MOD` |
| 2 | `bias_detector.py` and rule 5b | Only product importer: `comprehensive_pipeline.py:59`. Block 0d (`:1147-1164`) runs only when the window has at least `BIAS_EMA_SPAN` rows; every entry point rejects a window that is not `(SEQ_LEN, INPUT_DIM)` (`:817`, `:871`, `:919`) and `SEQ_LEN` is the literal 20 (`config.py:206`). `BIAS_EMA_SPAN` defaults to 288 but **is read from the environment** (`config.py:1775`). Rule 5b (`:1476-1478`) also needs `is_anomaly and not physics_confirmed`; at that point `is_anomaly` is `physics_confirmed or lstm_alert(...)` (`:2219`), and `lstm_alert` is False unless the profile keeps `legacy_lstm_alerts` (`scoring/lstm.py:288`), which is False on every profile with no environment override (`config.py:2803-2807`). Both product constructions use `PIPELINE_PROFILE` (`inference_integrated.py:52-56`, `enrichment.py:171-173`) | **No.** With the default span the block never runs. With `BIAS_EMA_SPAN` set to 20 or less on the server, block 0d would run and write one INFO log line; rule 5b still cannot change `fault_type` | **Pure simplification.** Tasks `S2-BIAS-PIPE`, `S2-BIAS-MOD` |
| 3 | CUSUM and EMA parts of the pipeline, `cusum_drift_detector.py` | `comprehensive_pipeline.py:1359-1390` updates the EMA and the CUSUM on every full run; `_fill_state` (`:2557-2560`) **writes `cusum_state` and `ema_baseline_state` into `learning_state.state_json`** (per greenhouse under `by_greenhouse`), `_restore_cusum_ema` (`:2413`) reads them back with one query per run. The alarm itself only logs (`:1385-1390`, `:1471-1474`) | **Yes: a stored column.** `learning_state.state_json`, keys `cusum_state` and `ema_baseline_state` | **Behaviour change. Left out** (§5). Two parts with no caller are planned: the stub class of `drift_detector.py:106-214` (`S2-CUSUM-STUB`) and two uncalled store methods (`S2-BE-DEAD`) |
| 4 | Upload window stages change point, diurnal, band, setpoint (`scoring/window_stages.py`) | One product call: `score_portion` -> `score_upload_stream(..., _UPLOAD_CONTEXT, BATCH_PROFILE)` (`upload_portions.py:509-511`), profile hard-coded. Each stage returns at once when its flag is False (`window_stages.py:460`, `:609`, `:704`, `:818`); the four flags are False for batch with no environment override (`config.py:2831`, `:2846-2878`). `score_portion` reads only the noise hits (`upload_portions.py:516-521`) | **No**, for all four | **Pure, but only the diurnal stage is planned** (`S2-UPLOAD-DIURNAL`); change point, band and setpoint are **held** (D4) |
| 5 | Live LSTM-gate mode (`live/scoring.py:265-268`, `:476-532`, `:691-724`); unused import `upload_consumer.py:29` | The mode runs only when `profile.legacy_rules_behind_lstm` is True. The one product construction passes no profile (`runtime_builder.py:162-168`), the default is `STREAM_PROFILE` (`scoring.py:122`), and the flag is False on every profile with no environment override (`config.py:2605-2609`). `_handle_episode` and `_publish_anomaly` have no other caller. The import at `upload_consumer.py:29` is the name's only occurrence in that file | **No** | **Pure simplification.** Tasks `S2-LIVE-GATE` (with test porting, D5) and `S2-BE-DEAD` (the import) |
| 6 | `ensemble_detector.py`, `StuckFaultDetector` (`stuck_fault_detector.py:49-141`), `FaultClassifier.classify` | `_run_ensemble_classify` (`comprehensive_pipeline.py:2185-2231`) runs on every full run. `ensemble_result.agreement_count` is an input of `confidence_scorer.score` (`:1575-1580`); `detector_scores`, `ensemble_score`, `ensemble_agreement` go into the result (`:1712-1714`) and into `Incident.root_cause_details` (`:1652-1654`). `StuckFaultDetector` is the ensemble's pre-check (`ensemble_detector.py:346`). `classify` gives the first `fault_type` and reads `ensemble_result.bias_flag` (`:2226-2230`) | **Yes.** API response of `/api/inference/comprehensive` and `/batch`: `confidence`, `confidence_level`, `detector_scores`, `ensemble_score`, `ensemble_agreement` (`schemas/inference_integrated.py:95`, `:118-120`; `web/lib/api-types.gen.ts:2666-2715`). Stored: `incidents.root_cause_details` (`detector_scores`, `ensemble_score`, `ensemble_agreement`), read back by `feedback_integrated.py:132`. The confidence value also goes to the metrics | **Behaviour change. Left out** (§5), `classify` with it (D6) |

Where the backend review was wrong or incomplete:

- Item 3 is not "computed, never acts": it writes two keys into a stored column on every explain run.
- Item 2: the "window is 20" argument alone does not hold on a server that sets `BIAS_EMA_SPAN`; the second lock
  (`legacy_lstm_alerts`) is what makes rule 5b unreachable.
- Item 5: the mode is dead for the product, but twelve tests of `tests/live/test_scoring.py` and one of
  `tests/live/test_rules_every_tick_b4.py` run through it, and seven of them are the only tests of machinery the
  shipped mode also uses. It is not a 110-line deletion.
- Item 1: `_query_physical_history` (`comprehensive_pipeline.py:433`) looks like part of the block but is
  imported by the accuracy gate (`tests/models/test_detection_accuracy.py:52`, `:405`).

## 3. Decisions

### D1. One candidate, two owners, two tasks

The pipeline is backend-engineer's (`src/api/`), the detector modules and `src/config.py` are ml-engineer's. For
candidates 1 and 2 the pipeline task removes the last importer and the module task, which depends on it, deletes
the module, its constants and its tests. Trade-off: two pull requests per candidate and a window in which a
module has no importer. The alternative, one task with two owners, is not allowed by the ownership table.

The two pipeline tasks edit the same import block and the same function, so `S2-BIAS-PIPE` depends on
`S2-MAHAL-PIPE`.

### D2. `_query_physical_history` stays

After `S2-MAHAL-PIPE` it has no product caller. It stays, with `_finite_sensor_matrix` and `_finite_sensor_row`:
`tests/models/test_detection_accuracy.py` imports it and is on the list of tests that must stay untouched, and
`tests/unit/test_mahalanobis_history_query.py` tests it. Trade-off: about 80 lines with test callers only remain
in the pipeline. Removing them means editing the accuracy gate, which is not a pure deletion.

### D3. Unused constants go with their module; the precedence row stays

`S2-MAHAL-MOD` deletes the four `MAHALANOBIS_*` constants (`config.py:1846-1892`) and `S2-BIAS-MOD` the three
`BIAS_EMA_*` constants (`:1774-1786`): after the module is gone nothing reads them. The variables of the same
names in a server environment are then ignored, which changes nothing a user sees.

The `multivariate` row of the rule-vote table (`scoring/precedence.py:155-163`) stays: no code writes that vote,
but the table is pinned by `tests/fixtures/scoring_precedence_a4b_cp_tables.json:76`, and no snapshot is edited.

### D4. Of the four upload window stages only the diurnal one is deleted now

All four pass the test of the goal: off for batch, output read by nobody. Three of them are nevertheless held:

| Stage | Target type it would serve (ADR-101) | Why held |
|---|---|---|
| setpoint (`window_stages.py:812`) | 8, `setpoint_not_reached` | It is the only upload implementation that compares the air with its setpoint. The control set has a case for exactly this that reads "missed" today (ADR-102 R14, a target-behaviour case). Its rule that over-heating needs a ventilation setpoint is pinned by a test (`test_scoring_window_stages_b7.py:159-183`) |
| band (`:698`) | 8, with the grower's own saved limits (ADR-101 §3.3) | Same |
| change point (`:457`) | `level_shift` (ADR-101 §8.4 C10, §9 item 21) | No level-shift detector exists on upload; the decision is open |
| diurnal (`:596`, with `DiurnalState` `:484`) | none (ADR-101 R2: "no type, no alert"; §3.3 "nothing planned") | Deleted: `S2-UPLOAD-DIURNAL` |

Deleting the three before ADR-101 §9 is decided would remove measured, chunk-invariant code that the target
architecture is likely to switch on, and it would be written again. Trade-off: about 300 lines stay behind flags
that are off. If Eugene wants them gone now, it is one more ml-engineer task of the same shape; say so and the
architect adds it.

The diurnal stage is also the only one with its own carried state (`UploadStreamState.diurnal`), so it is the
one that simplifies the upload state. The flag `legacy_diurnal_rule_enabled` and its `config.py` dict stay, as a
record with no reader, until the other three flags are decided together; the task says so in a comment.

### D5. The live LSTM-gate mode goes; its tests of shared machinery are ported, not deleted

`tests/live/test_scoring.py:50-56` says why those tests use the gated profile: on the shipped profile the real
rules flag their constant window on every tick. Seven of the twelve test things the shipped mode also does
(re-emit, the publish that must not crash scoring, the enrichment task life cycle, `close()`, the episode id on
the event and on the explain run). Deleting them with the mode would lose coverage of running code, which is a
loss of function in the sense of Eugene's rule. The task ports each to the rules mode with a stubbed rule
verdict and the verifier checks, by mutation, that each ported test can fail. The disposition per test is in the
task.

After the removal a profile with `legacy_rules_behind_lstm=True` would silently run the rules mode. `LiveScorer`
therefore rejects such a profile with `ValueError`, as the pipeline rejects profiles it cannot honour
(`comprehensive_pipeline.py:156-173`). No product code passes one.

Trade-off: this is the largest task of the group (effort M) and it rewrites tests in a file that must stay
green. It is last in the order.

### D6. `FaultClassifier.classify` is left with the ensemble

On the shipped profile its label cannot reach the response: with rule votes `apply_rule_votes` replaces it
(`precedence.py:399-405`), without them `is_anomaly` is False and the label is cleared (`:1562-1563`), a band
promotion sets its own. But it reads the ensemble's `bias_flag`, it is the value rule 5b would overwrite, and it
is live under a profile with `legacy_lstm_alerts`. It is removed with the ensemble decision, not before.

### D7. The gate `CS-BASELINE-G` is an architect task, not "no agent"

The goal asks for a gate with no agent, recorded by the orchestrator. The schema needs `assignee`,
`assignee_model` and a non-empty `files_scope` (`scripts/agents/tasktool.py:36-48`, `:121`), and `dispatch.sh`
starts a dependent task only when the branch `agent/<dependency>` is merged into the base (`:143-147`). A gate
with no branch would block its dependents for ever. So the gate has the shape of `PV-G0`: assignee architect, it
writes one record into §9 of this ADR and builds nothing. The orchestrator dispatches it when the control-set
score of the real file is on `origin/main` and Eugene has said that it is the baseline; the task checks both in
its STEP 0 and writes `blocked` otherwise.

What the gate is and is not: it is Eugene's ordering rule. The control set measures the **upload** path only
(ADR-102 D3). For `S2-UPLOAD-DIURNAL` it is a real before-and-after measure. For the pipeline tasks and the live
task it measures nothing they touch; their proof is §4.

### D8. Which tasks wait for the gate

Gated (they edit a function that runs on a detector path, even where the removed lines never run):
`S2-MAHAL-PIPE`, `S2-BIAS-PIPE`, `S2-UPLOAD-DIURNAL`, `S2-LIVE-GATE`, and through them `S2-MAHAL-MOD`,
`S2-BIAS-MOD`, `S2-DOCS`.

May start now (code with no caller on any path): `S2-BE-DEAD` (one unused import, two methods nothing calls) and
`S2-CUSUM-STUB` (a class imported only by its own test).

### D9. The collection floor: one devops task, dispatched when the measured count needs it

Each task that deletes tests reports the measured number. `S2-FLOOR` (devops-lead) lowers `MIN_TESTS` in
`backend-tests.yml` by the measured amount and is dispatched by the orchestrator before the first S2 pull request
whose merge would leave the suite below floor + 20. It merges first (ADR-105 D4). It takes its two input numbers
from the orchestrator's brief; no number is planned here. If a second crossing happens later, the architect adds
a second floor task: one task is one pull request.

Counted by the architect in this checkout, test functions only, not a target: `S2-MAHAL-PIPE` 2,
`S2-MAHAL-MOD` 12, `S2-BIAS-MOD` 11, `S2-CUSUM-STUB` at most 20, `S2-UPLOAD-DIURNAL` one parameter case less and
one test more, `S2-LIVE-GATE` about 2 less. The goal's margin is about 53 (5923 measured on PR 384, floor 5870),
so the group as a whole probably crosses floor + 20 and no single early task does.

## 4. How "no function is lost" is shown, per task

| Task | Static proof | Machine check |
|---|---|---|
| `S2-BE-DEAD` | the name occurs once in the file (the import); the two methods have no call in the repository | caller grep before and after; modules import; no test changes |
| `S2-CUSUM-STUB` | the stub's only importer is its own test file | importer grep before and after; `DriftDetector` tests pass |
| `S2-MAHAL-PIPE` | the flag is a literal `False` | **never-ran mutation**: in a scratch copy of the base, a `raise` as the first statement of the block; the named pipeline, live and parity tests still pass. Parity snapshot unchanged (`tests/parity/test_scoring_parity.py::test_snapshot_reproduced_exactly` on `tests/fixtures/scoring_parity_snapshot.json`, which records `/api/inference/comprehensive` and the live explain run) |
| `S2-BIAS-PIPE` | two locks (table, row 2) | the same mutation in block 0d and in rule 5b; parity snapshot unchanged |
| `S2-MAHAL-MOD`, `S2-BIAS-MOD` | no importer after the pipeline task | importer grep on the base; the suite collects |
| `S2-UPLOAD-DIURNAL` | flag False for batch, profile hard-coded, early return | the same mutation after the stage's guard; parity snapshot unchanged; the test that pins the serialised state keys stays; control-set tests pass; **on the real file**: the ADR-102 D9 command on the branch gives the baseline's counts (a person on the Mac, asked for by the orchestrator before merge; not a verifier criterion) |
| `S2-LIVE-GATE` | no shipped profile has the flag | the same mutation at the top of the two removed methods; parity snapshot unchanged (it records the live path); each ported test fails under a named mutation |

Every task also has: `git diff --name-status` equal to its list, `tests/parity/` and `tests/fixtures/` unchanged,
the control-set tests that need no tenant file passing, and the CI full suite as the merge gate.

## 5. Left out as behaviour change

| What | Field that would change | Where it goes |
|---|---|---|
| CUSUM and EMA in the pipeline, `cusum_drift_detector.py`, the constants `CUSUM_*` | Stored: `learning_state.state_json`, keys `cusum_state` and `ema_baseline_state` (top level under the legacy flag, else under `by_greenhouse.<id>`); one query less per explain run | A decision for Eugene: stop writing the two keys, and what happens to the stored ones (leave, or remove by migration). `tests/unit/test_detector_contracts.py`, `tests/api/test_review_findings.py` F2, `tests/api/test_pipeline_eviction.py`, `tests/models/test_cusum_*.py` follow that decision |
| `ensemble_detector.py`, `StuckFaultDetector`, `FaultClassifier.classify` | API: `confidence`, `confidence_level`, `detector_scores`, `ensemble_score`, `ensemble_agreement`. Stored: `incidents.root_cause_details` | ADR-101 §8.3 group B; with the decision on the confidence score |

## 6. Found while reading, not planned

- `comprehensive_pipeline.py:1471-1474`: an `if` whose body is `pass` (the demoted CUSUM vote). Dead, four
  lines; it goes with the CUSUM decision.
- `build_anomaly_scores_by_timestamp` (`cold_run_upload.py:52`) has no product caller once the import is gone;
  `tests/unit/test_csv_persist.py` tests it. `DriftDetector` (`drift_detector.py:29`) has no importer in `src/`
  by Grep; it belongs to group A' (learning routes). `compute_channel_attribution` (`live/attribution.py:50`)
  has test callers only after `S2-LIVE-GATE`. Each is a candidate for a later pass with its own caller search.
- `src/models/fault_classifier.py:52` names `BiasOffsetDetector` in a docstring; `scoring/lstm.py:253` names
  `LiveScorer._handle_episode`. Both become stale; both files belong to candidates that are left out or to
  another owner than the task that makes them stale.
- The profile fields `legacy_rules_behind_lstm` and `legacy_diurnal_rule_enabled` and their `config.py` dicts
  stay as records with no reader after this group.
- The checkout's `backend-tests.yml:101` comment and the difference of 343 tests noted in ADR-105 §3 are still
  open.

## 7. Tasks

Order: smallest first. Spec, acceptance and exact `files_scope` are in `.agents/tasks.json`.

| # | Task | Owner | Depends on | Starts |
|---|---|---|---|---|
| 1 | `S2-BE-DEAD`: unused import, two uncalled store methods | backend-engineer | — | now |
| 2 | `S2-CUSUM-STUB`: stub class in `drift_detector.py` and its test | ml-engineer | — | now |
| 3 | `CS-BASELINE-G`: gate record in §9 | architect | — | when the baseline is on main and Eugene says so |
| 4 | `S2-MAHAL-PIPE`: Mahalanobis out of the pipeline | backend-engineer | `CS-BASELINE-G` | after the gate |
| 5 | `S2-MAHAL-MOD`: the two modules, constants, tests | ml-engineer | `S2-MAHAL-PIPE` | |
| 6 | `S2-BIAS-PIPE`: block 0d and rule 5b out of the pipeline | backend-engineer | `CS-BASELINE-G`, `S2-MAHAL-PIPE` | |
| 7 | `S2-BIAS-MOD`: `bias_detector.py`, constants, tests | ml-engineer | `S2-BIAS-PIPE` | |
| 8 | `S2-UPLOAD-DIURNAL`: the upload diurnal stage and its carry | ml-engineer | `CS-BASELINE-G` | |
| 9 | `S2-LIVE-GATE`: the live LSTM-gate mode, tests ported | backend-engineer | `CS-BASELINE-G` | |
| 10 | `S2-FLOOR`: lower `MIN_TESTS` by the measured amount | devops-lead | — | when the orchestrator has the two numbers |
| 11 | `S2-DOCS`: `README.md` and `docs/ANOMALY_CATALOG.md` follow | backend-engineer | `S2-MAHAL-MOD`, `S2-BIAS-MOD` | |

## 8. Risks and limits

| Risk | What catches it |
|---|---|
| `origin/main` differs from the checkout read (§1) | STEP 0 of every task on the worker's base; the verifier's own search on `origin/main` |
| `BIAS_EMA_SPAN` is set to 20 or less on the server | Changes one INFO log line only (table, row 2). Eugene or the orchestrator can read the variable on Railway; the task does not depend on it |
| A ported live test passes for the wrong reason | The named mutation per ported test (D5) |
| An in-flight upload state carries a `diurnal` key | It cannot on `BATCH_PROFILE`; `from_dict` reads keys by name and a new test pins that a stray key is ignored |
| The floor is crossed by a pull request before `S2-FLOOR` merged | CI fails that step on the pull request; nothing merges; the orchestrator dispatches `S2-FLOOR` |

Limits: nothing was run; no test count and no test result is claimed; the counts in D9 are a reading of `def`
lines. Whether the tests named in the acceptance criteria are green on `origin/main` today was not checked: a
worker that finds one red on its base reports it and stops.

## 9. Gate record (CS-BASELINE-G)

Written by the architect on 2026-12-24 from the orchestrator's brief
`analysis/detection-refactor/cs-baseline-g-brief-2026-12-24.md`. This section replaces the gate wording of D7,
of D8 and of §7 row 3 where they say "Eugene has said" or "Eugene says so"; those sections are not edited.

### 9.1 What changed in the gate

- The gate no longer needs a line of Eugene's words. It is met when the score files are on `origin/main`, are
  of the current case set, and this section holds the row below.
- The committed score file is the **working baseline** for before-and-after comparison. It is not a confirmed
  baseline: every label of the control set is still a proposal.
- **If Eugene corrects a label later:** the baseline is scored again against the new labels, and so is every
  change merged since the baseline, each as a before-and-after pair (the ADR-102 D9 command). A change whose
  pair then differs is reported to Eugene; it is not assumed harmless because it passed against the old labels.
- Trade-off: the refactoring is not held up by a confirmation that has no date, and its before-and-after
  comparisons still mean "no case changed". What is lost: "9 of 23" says nothing about whether the detectors
  are right, only that they did not move; and a corrected label costs one more run per merged change.
  The alternative, to wait for Eugene's confirmation of 23 labels, was the gate as first written.

### 9.2 Record

| Gate | Word | Date | Score file | Commit of the run | set_version | cases_sha256 | Decision |
|---|---|---|---|---|---|---|---|
| CS-BASELINE-G | met | 2026-12-24 | tests/research/results/control_set_score.json | f58d1fbb239e18775fae20edf736aceaf877513f | 2 | 7aa5f6fe7718 | Orchestrator, by Eugene's standing rule of 2026-12-23 ("on the decisions select the recommended one, focus on the outcome quality"), relayed by the coordinator on 2026-12-24; not a confirmation of the labels by Eugene |

Score at the run: 9 of 23 cases pass; confirmed labels: 0 of 0.

Check on origin/main: not done yet (the architect has no shell; the task `CS-BASELINE-G` does it).

The control set measures the upload path only (D7): for the pipeline tasks and the live task this record is an
ordering rule, and their proof is §4.

### 9.3 Where each fact comes from

| Fact | Source | Read by the architect? |
|---|---|---|
| `control_set_score.json` and `control_set_leave_one_out.json` are on `origin/main` (PR 394) | the brief | No. The checkout the architect works in does not hold them. Both were read in the worktree `.claude/worktrees/S2-MAHAL-MOD/tests/research/results/`; whether that copy equals `origin/main` is checked by the task |
| Commit of the run, `tracked_changes_at_run` false, run started 2026-12-24T03:07:01Z, `set_version` 2, `cases_sha256`, 9 of 23, confirmed 0 of 0 | the score file, worktree copy (`meta`, `total`, `confirmed`) | Yes |
| The leave-one-out file has the same `set_version` and `cases_sha256`, and "today" 9 of 23 | worktree copy | Yes |
| `cases.json` has `set_version` 2 | worktree copy of `tests/research/control_set/cases.json` | Yes; its sha256 was not computed |
| On the Mac, before and after each of the merged PRs 390, 391 and 392: 9 of 23, no case changed | the brief | No. No file of these runs was named or read |
| The decision and its source (the standing rule, the relay) | the brief | No. Recorded as the brief gives it |

### 9.4 What this record does not do

- It does not set `passes`. `passes: true` is set only by `dispatch.sh` after a verifier PASS
  (`.agents/README.md`), and `dispatch.sh` starts a dependent task only when the dependency has `passes: true`
  and the branch `agent/CS-BASELINE-G` is merged into the base (`scripts/agents/dispatch.sh:131-148`). So the
  orchestrator still dispatches the worker and the verifier of `CS-BASELINE-G` once; `--decision` is no longer
  needed. The task checks this record against `origin/main` and replaces the line "Check on origin/main".
- It does not change `depends_on` of any task. Read in `.agents/tasks.json` on 2026-12-24: only `S2-BIAS-PIPE`
  lists `CS-BASELINE-G`; the tasks named in D8 as gated, other than that one, do not (ADR-107 §4, open point).

Row form: `| CS-BASELINE-G | met or not met | date | score file | commit of the run | set_version | first 12
characters of cases_sha256 | who decided and under which rule |`.
