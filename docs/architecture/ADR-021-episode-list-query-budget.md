# ADR-021: Episode list query budget with the record/explanation join

- Status: Accepted (Eugene, 2026-12-08)
- Context: ADR-018 §7.2, task T4
- Scope: `tests/api/test_anomaly_episode_drift_fields.py` only; no production behaviour changes here

## Context

ADR-018 §7.2 makes `fetch_anomaly_episodes` join persisted `anomaly_episodes` rows (and their
`episode_explanations`) to the query-time episodes so that `AnomalyEpisodeSummary` can carry `record_id`,
`explanation_status`, `likely_cause_label` and `explanation_confidence`. T4 implements this on `agent/T4`.

`tests/api/test_anomaly_episode_drift_fields.py:148-164` (`test_exactly_one_drift_query_per_page`) pins the
total number of SQL statements that one list page runs: `assert len(seen) == 3` at `:164`, with the comment at
`:163` naming them (flagged-row query, recovery-release query, drift join). The new join adds one statement per
page, so the test fails on `agent/T4`. The file was not in T4's `files_scope`, so the worker could not touch it.

## Decision

1. The page budget becomes **4 statements**: flagged-row query, recovery-release query, drift join, and the
   record/explanation join. The comment at `:163` names all four.
2. The test keeps its purpose: it must still fail if any of these queries runs once per row. The existing
   setup already seeds a second drift alert (`:149`) for this; the drift-specific assertion
   (`== 1` statement containing `drift_watch_episodes`, `:162`) stays.
3. The file is added to T4's `files_scope`; T4's acceptance names the change. Nothing else in T4 changes.

## Trade-offs

- **Bump the exact count (chosen)** vs. **assert `<= N` or drop the total**: an exact count catches both a
  per-row regression and an accidental extra query; a bound would hide a silent extra query. Cost: every
  future join on this page needs the same deliberate bump.
- **One combined query for records and explanations** (the fourth statement) vs. **two statements**: the
  single join keeps the page at a fixed small count. If the worker's implementation on `agent/T4` actually
  needs two statements, the worker reports it instead of setting 5; that would be a new decision.
- **Edit the test in T4** vs. **a separate qa-engineer task**: CLAUDE.md lets a worker include tests for its
  own change under `tests/` when `files_scope` lists them; a separate task would split one behaviour change
  across two branches that must merge together.

## Consequences

- T4's branch can pass `tests/api/test_anomaly_episode_drift_fields.py` again without weakening the N+1 guard.
- The verifier checks the guard with a mutation: making the record/explanation lookup run per episode must
  make the test fail.
