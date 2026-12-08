# ADR-022: Fixing the six CI failures of PR #213 on the integrated branch

- Status: Accepted (Eugene, 2026-12-08)
- Context: ADR-018 §6 (live episode persistence, T3), §7.2 (episode summary fields, T4); ADR-014 A1 (parity snapshot)
- Scope: amends tasks T3 and T4 in `.agents/tasks.json`; no other task changes

## Context

PR #213 (branch `claude/project-thread-x2tyku`, which holds T3, T4, T5, T13 and F1-a) fails the CI job
`pytest (unit + integration)`: `6 failed, 4517 passed, 48 skipped, 35 xfailed` (log
`tasks/logs/ci-pr213-pytest.log:13746`). `main` is green. Every T3/T4 verifier passed, because none of the six
tests was in either task's acceptance and the affected-tests subset did not select them.

**(a) Parity, 4 tests**, all on xdist worker `gw3` (log `:386-895`, summary `:7620-7817`):
`tests/parity/test_scoring_parity.py::test_pairwise_parity[noise-verdict:live=comprehensive]`,
`[noise-verdict:upload=live]`, `[noise-clock:live_enrichment_gets_sequence_timestamp]` and
`test_snapshot_reproduced_exactly`. Only the `noise` case changes. On the `live` path the tick still publishes an
`anomaly` event (`is_anomaly: true`, `affected_sensors: ["temperature"]`), but the explain run does not happen:
`"enrichment": {"ran": false}`, `enrichment_got_timestamp: false`, `fault_type: null`, `detectors: []`. The
committed snapshot (`tests/fixtures/scoring_parity_snapshot.json`) expects `ran: true`, `fault_type:
"accuracy_decline"`, `detectors: ["noise"]` and sequence timestamp `2026-07-02T12:00:00+00:00`. The spike, oob and
stuck cases still enrich. The harness reads the live verdict from the hub's `anomaly-detail` event and the pipeline
spy (`tests/parity/_golden_corpus.py:432-486`), so no `anomaly-detail` event means
`EnrichmentRunner._run_enrichment` (`src/live/enrichment.py:192-256`) did not reach or did not finish
`pipeline.run`; its `except Exception` (`:252-256`) swallows the cause.

The only source change on the live path in the integrated branch is T3: `LiveScorer.__init__` builds a real
`LiveEpisodeSink` when no `episodes` argument is given (`src/live/scoring.py:149-151`, review note N5 in
`docs/review/claude-project-thread-x2tyku.md:48-50`), and `_handle_rule_episode` calls `self._episodes.opened(...)`
before it publishes and spawns enrichment (`scoring.py:563-577`). The sink starts a background drain task on the
first enqueue (`src/live/episode_store.py:169-177`) that writes through `src.db.session.AsyncSessionLocal`
(`:195-218`), which the harness patches to its scratch SQLite file (`_golden_corpus.py:605-613`). The enrichment
task and `evaluate_rules` open sessions on that same file (`enrichment.py:137-139`, `:212-218`).

**Correction to the goal's premise.** The goal says CI runs on real Postgres. The `pytest (unit + integration)`
job does not: it sets `DATABASE_URL: sqlite+aiosqlite:///./test_global.db` (`.github/workflows/backend-tests.yml:64-66`)
and runs `-p no:randomly -n auto --dist loadfile` with `ACCURACY_SEEDED=1` (`:67-86`); Postgres is only in the
separate `postgres-tests` job. The Redis connection errors in the log (`:3802-3819` and on) sit inside the captured
output of the a8 failures, and `main` passes without Redis too. So what differs between CI and a lone local run is
most likely the process the module shares with other modules on `gw3` and the timing, not the database engine.
This ADR does not decide the root cause; T3 must find and name it.

**(b) a8 golden, 2 tests** (log `:896-7329`): `tests/api/test_a8_fault_type_column.py::test_labels_match_pre_change_golden`
and `::test_pre_change_null_rows_keep_their_label`. The only difference is four added keys on every item of
`snapshot["episodes"]["episodes"]`: `record_id` (a fresh UUID per persisted `anomaly_episodes` row, e.g. `:1747`),
`explanation_status`, `explanation_confidence` and `likely_cause_label` (all `None`). These are T4's new optional
`AnomalyEpisodeSummary` fields (ADR-018 §7.2). `record_id` is set because T2 now persists every upload episode and
T4 joins those rows. The golden `tests/api/golden/a8_fault_labels.json` is by definition the output of the code
before migration 032 (`test_a8_fault_type_column.py:1-7`).

## Decisions

1. **Both fixes are made on the integrated code.** T3 and T4 get `base_ref: claude/project-thread-x2tyku`. Their
   branches merge back into that branch, and PR #213 merges only with the CI full suite green.

2. **a8: exclude the four new fields, do not regenerate the golden.** In T4, `_snapshot`
   (`test_a8_fault_type_column.py:37-65`) removes exactly `record_id`, `explanation_status`,
   `explanation_confidence` and `likely_cause_label` from each item of `snap["episodes"]["episodes"]`, through one
   named module constant, before both the comparison and the `A8_WRITE_GOLDEN` write. Nothing else is excluded and
   `tests/api/golden/` is not changed. The file goes into T4's `files_scope` (a worker may edit tests for its own
   change when its scope lists them, CLAUDE.md; precedent ADR-021).

3. **Parity: restore the behaviour, never the expectation.** The live explain run after a rule episode is
   production behaviour (ADR-014 B1/B4) and the snapshot records it. T3 must make the four parity tests pass with
   `tests/parity/` and `tests/fixtures/scoring_parity_snapshot.json` unchanged: no snapshot regeneration, no new
   xfail, no harness change. `tests/parity/` is therefore not in T3's `files_scope`.

4. **Live persistence stays on by default in production.** `src/live/runtime_builder.py:159-163` builds
   `LiveScorer` without an `episodes` argument and relies on the default sink (ADR-018 §6, review N5). A fix that
   makes the default scorer stop persisting is not allowed without a new decision.

5. **The root cause is named with a reproduction.** The T3 worker reproduces the failure (the CI options above, or
   the parity module run after the other modules that share its worker), names the file:line and the mechanism,
   and gives a command that fails on `claude/project-thread-x2tyku` and passes on the task branch. If the cause is
   in T3's own files (`src/live/episode_store.py`, `src/live/scoring.py`, `tests/live/test_live_episode_store.py`,
   e.g. a state leak from T3's test module), T3 fixes it there. If it is outside them (the parity harness, the
   comprehensive pipeline, another task's test module) or it does not reproduce without a local full run, the
   worker stops and reports: that needs a new decision, and a local full run needs the orchestrator's approval
   (CLAUDE.md "Tests").

## Trade-offs

- **Exclude fields (chosen) vs. regenerate the a8 golden.** Regenerating would rebase a "pre-change" golden onto
  post-T4 code, so it would no longer prove that migration 032 changed no byte of the old output; and `record_id`
  is a random UUID per run, so a regenerated golden would fail on the next run anyway. Excluding only the four new
  keys keeps every pre-existing byte compared. Cost: the a8 test does not check the new fields; T4's own
  `tests/api/test_episode_explanations_api.py` does.
- **Exclude all four vs. only `record_id`.** The other three are deterministic (`None`) today, but they are not in
  the pre-032 golden, and F1-c will fill them. Excluding them keeps the golden's meaning fixed.
- **Fix in `src/live` vs. inject a no-op sink into the parity harness.** A harness sink would make the test green
  but would hide whatever stops enrichment, which in production would mean no `anomaly-detail` and no `Incident`
  for a live episode. The harness calls each path "as production does" (`_golden_corpus.py:7`). If the root cause
  really is harness-only, that is a new decision for Eugene, not a worker's choice.
- **Name the root cause first vs. patch until green.** The failure does not show in a lone local run, so a patch
  that turns a local run green proves nothing; a named cause with a before/after reproduction does.

## Consequences

- T3 and T4 are re-run on the integrated branch with added acceptance; their earlier acceptance stays.
- `scripts/agents/dispatch.sh:195-196` reuses an existing local `agent/T3` / `agent/T4` branch and worktree and then
  ignores `base_ref`. The orchestrator must make sure each branch starts from `claude/project-thread-x2tyku`
  before dispatch.
- The merge gate stays the CI full suite on PR #213; the verifier's local runs are not the verdict.
