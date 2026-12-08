# ADR-019 — Drift-watch episodes carry `path='drift_watch'` (repair of ADR-018 §6)

- Status: accepted (fix approved by Eugene, 2026-12-08)
- Date: 2026-12-08
- Deciders: architect (for Eugene)
- Tasks: T11 in `.agents/tasks.json`
- Related: ADR-018 §6 (store all episodes, `path` column), ADR-013 (drift-watch alert policy),
  code review `docs/review/claude-project-thread-x2tyku.md` finding N1 and section
  "Required before T4 / F1-b read `path`"

## Context

ADR-018 §6 adds `anomaly_episodes.path` (`upload` | `live` | `drift_watch`). T2 implemented it:

- `alembic/versions/033_anomaly_episodes_path.py:33-41` adds `path` String(16) NOT NULL,
  `server_default='upload'`, and back-fills `path='drift_watch'` for rows that already exist with
  `detector='drift_watch'`.
- `src/db/models.py:867-870` maps the column with ORM `default="upload"` and documents
  `'drift_watch'` for ADR-013 alerts.

The drift-watch writer was outside T2's `files_scope`. `write_drift_alerts`
(`src/api/services/drift_watch_alerts.py:275-358`) builds `AnomalyEpisodeRecord(...)` at `:329-347`
without `path`, so the ORM default stores `path='upload'` on every drift-watch alert written after
migration 033. Its update branch (`:348-355`) does not touch `path` either. The detector constant
is `ALERT_DETECTOR = "drift_watch"` (`drift_watch_alerts.py:49`).

Nothing reads `path` yet. T3 (live), T4 (summary join, ADR-018 §7.2) and F1-b (evidence pack,
ADR-018 §4.1) will use it as the pipeline discriminator. The wrong rows can still be found by
`detector='drift_watch'`, so they can be repaired.

T2 has a verifier PASS and is on the PR #210 branch (`agent/T2`), but is not on `origin/main`.
The fix ships in the same PR, so no deployed database ever runs 033 without the repair.

## Decision

1. **Writer.** `write_drift_alerts` sets `path=ALERT_DETECTOR` when it inserts a row. When it
   updates an existing row, it also sets `existing.path = ALERT_DETECTOR`. The update branch only
   reaches rows it selected by `detector == ALERT_DETECTOR` (`:319-325`), so this cannot relabel
   another pipeline's row, and it heals a wrong row the next time the alert is refreshed.
   Use the existing constant; do not add a second literal.
2. **Repair migration 034** (`down_revision = "033"`). Upgrade runs
   `UPDATE anomaly_episodes SET path = 'drift_watch' WHERE detector = 'drift_watch' AND path <> 'drift_watch'`.
   - The literal is inlined, as in 033 (a migration must not import app code).
   - Idempotent: a second run, or a run on a database that 033 already fixed, changes no row.
     It touches no row whose detector is not `drift_watch`.
   - It runs across all tenants on purpose, like 033's back-fill: a migration applies to every
     tenant, and the filter is the detector, not a tenant.
   - **Downgrade is a no-op** (`pass`, with a docstring saying why). The repair cannot be undone
     faithfully: after it, the database cannot tell which rows were wrong. `'drift_watch'` is
     the correct value for these rows at revision 033 too, because 033 itself writes it.
     Downgrading further to 032 drops the column through 033's own downgrade. The schema is the
     same before and after 034, so `alembic downgrade 033` followed by `alembic upgrade head`
     must work.
3. **Numbering.** 034 is the next free revision on top of `agent/T2` (033 is its head). ADR-018
   §6 already says that ADR-016's `site_channels` migration and these take numbers when their PR
   merges; whichever merges second renumbers, and `alembic heads` must show one head. T4's
   migration (ADR-018 §7.1) becomes the next free revision after 034.
4. **Readers wait for the fix.** T4 and F1-b `depends_on` T11, so neither reads `path` before the
   repair is on `origin/main`. T3 writes `path='live'` and does not read drift rows, so it does not
   need T11.

## Alternatives considered

- **Remove the ORM `default="upload"`** so every writer must name its path (review N1, "safer
  long-term option"). Rejected for now. It changes `src/db/models.py` and every writer that relies
  on the default: the stuck-fault writer and T2's upload writer. A forgotten `path` would then fail
  on insert, not store a wrong value. That may be the better rule, but it is outside the fix Eugene
  approved. It can come back as its own task when T3 adds the third writer.
- **Fix only the writer and leave the rows.** Rejected. Any database that ran 033 before the writer
  fix (a dev database or a preview deploy of the PR branch) keeps wrong rows, and T4/F1-b would read
  them as upload episodes.
- **Edit migration 033 instead of adding 034.** Rejected. 033 may already have run on a dev or
  preview database. Alembic does not re-run a revision it has stamped, so an edit would not repair
  those rows.
- **Downgrade that resets the rows to `'upload'`.** Rejected. It would also relabel rows that 033
  set correctly, and leave the database worse than at revision 033.

## Consequences

- From the deploy of PR #210 on, every drift-watch row carries `path='drift_watch'`, whether it
  was written before 033, between 033 and the writer fix, or after it.
- One more no-op-downgrade migration in the chain. It is documented in its docstring.
- Not covered here (still open, non-blocking): review N2 (the positive control in
  `tests/api/test_anomaly_episode_persistence.py:667` cannot catch a mislabelled drift row) and
  N3–N7. They need their own tasks if Eugene wants them.
- Dispatch note for the orchestrator: T11 starts from `agent/T2` (`base_ref`), because T2 is not on
  `origin/main` yet. `scripts/agents/dispatch.sh:104-108` refuses a dependency that is not merged
  into `origin/main`. The orchestrator settles this before dispatching T11; it is not decided here.
