# ADR-084: PR 334 — the `unclear`-verdict migration is renumbered to `045` and follows `main`'s `044_site_detector_mutes` (task EV-15)

- Status: Accepted (Eugene, decision card, 2026-12-16: "renumber my migration"); the plan details are the architect's
- Date: 2026-12-16
- Deciders: Eugene (D1); architect (D2-D5)
- Relates to: ADR-077 D3 (the `unclear` verdict and its migration), ADR-083 (EV-14, the merge of `origin/main`),
  ADR-053 (an earlier migration renumber after a merge), ADR-081 of `main` (`ADR-081-per-detector-alerting-mute.md`,
  the mutes table)
- Tasks: EV-15 (backend-engineer) added; EV-14 notes updated. No EV-16. No other task is edited

## 1. Context

The merge of `origin/main` (`6da73e2`) into the episode-views stack is on `agent/EV-14` (worktree
`.claude/worktrees/EV-14`, tip `19aecdf` by the worker's report `tasks/done/worker-EV-14.json`). It left two alembic
migrations with the same revision id and the same parent (both read in that worktree on 2026-12-16):

| File | From | `revision` | `down_revision` |
|---|---|---|---|
| `alembic/versions/044_episode_verdicts_unclear.py` (`:24-25`) | the stack, EV-1 | `"044"` | `"043"` |
| `alembic/versions/044_site_detector_mutes.py` (`:20-21`) | `origin/main`, PR 328 | `"044"` | `"043"` |

Git merges them without a conflict (different file names). Alembic then reports two heads and warns
`Revision 044 is present more than once`; `command.upgrade(config, "head")` fails with
`Multiple head revisions are present`. The EV-14 worker measured this in
`tests/db/test_site_detector_mutes_migration.py::test_primary_key_and_server_default` (its `engine` fixture upgrades to
`head`, `:32-40`). `tests/api/test_alembic_chain.py:41-54` (`test_the_chain_has_exactly_one_head`) exists to catch the
same thing. The fix is in `alembic/`, which backend-engineer owns; EV-14 (frontend-engineer) could not make it.

**What was read, what was not.** The architect has no shell; no command was run. Read on 2026-12-16 in
`.claude/worktrees/EV-14`: both migration files, `tests/db/test_episode_verdicts_unclear_migration.py`,
`tests/db/test_site_detector_mutes_migration.py`, `tests/api/_alembic_chain.py`, `tests/api/test_alembic_chain.py`,
`src/db/models.py:980-989`, and ripgrep for `044` over `src/`, `tests/`, `alembic/`, `scripts/`, `docker/`,
`.github/`, `kb/`, `web/` and `docs/`. In the main checkout: `scripts/agents/dispatch.sh:90-160`, `:241-257`, and the
ADRs named below. The tip `19aecdf` is taken from the worker's report, not checked.

## 2. D1 — the stack's migration moves to `045`; `main`'s `044` is not touched (Eugene)

| Option | For | Against |
|---|---|---|
| **Renumber the stack's file to `045`, `down_revision = "044"` (chosen)** | `main`'s `044` is merged and deployed from `main` (Railway): a database stamped `044` there means "mutes table exists". With this order `upgrade head` on such a database runs exactly the one missing step. One linear chain; the pattern of ADR-053 | A database that ran the *stack's* old `044` is mis-stamped (§6 point 1) |
| Renumber `main`'s file to `045` | — | Rewrites a migration that is on `main`; a production database stamped `044` would then be read as "unclear applied, mutes missing" and the next upgrade would try to create an existing table |
| An alembic merge revision over the two heads | No rename | Not possible: the two files carry the *same* revision id, so one of them must be renamed first anyway; and a merge point keeps a branched chain for two unrelated one-table changes |

The parent id is read, not guessed: `alembic/versions/044_site_detector_mutes.py:20` is `revision = "044"`. The worker
re-reads it in its STEP 0 and stops if it differs.

## 3. D2 — what changes, and who changes it

Worker (EV-15, backend-engineer; `alembic/`, `src/db/`, and the test of its own change):

1. `git mv alembic/versions/044_episode_verdicts_unclear.py alembic/versions/045_episode_verdicts_unclear.py`; in it
   `Revision ID: 045`, `Revises: 044`, `revision = "045"`, `down_revision = "044"`, and one docstring sentence that
   says why it is 045. `upgrade()` and `downgrade()` are not changed.
2. `src/db/models.py:987`: the docstring names the new file.
3. `tests/db/test_episode_verdicts_unclear_migration.py`: every step `043 → 044` becomes `044 → 045`. The rows that
   the upgrade test seeds "at the previous revision" are therefore seeded at `main`'s `044` (mutes table present),
   which is the state a production database is in before this migration. Two additions (D3).

Architect (this plan; `docs/architecture/` is not the worker's):

- ADR-077 `:129` and `:264`, ADR-080 `:23`: "migration 044" → "migration 045", each with a pointer to this ADR.
- ADR-078, ADR-079, ADR-081 (this stack's), ADR-082, ADR-083 do not name the migration number (ripgrep, 2026-12-16):
  no edit. `main`'s `ADR-081-per-detector-alerting-mute.md:54` says "migration `044`" for the mutes table: correct,
  not edited.

**The test file is not renamed.** The goal brief says "rename and update" it. Its name,
`test_episode_verdicts_unclear_migration.py`, holds no number, so there is nothing to rename; a rename would only hide
the history of the file. The numbers inside it (docstring `:1`, the database file names `:55`, `:106`) are updated.

**No other file needs a change** (ripgrep for `044` in the merged tree):

- `tests/api/_alembic_chain.py` and `tests/api/test_alembic_chain.py` hold no literal revision id; they resolve the
  head from the script directory (`_alembic_chain.py:50-62`). They are the check, not an edit point.
- `tests/db/test_site_detector_mutes_migration.py:47` asserts `down_revision == "043"` for the *mutes* migration: still
  true. Not edited.
- `src/db/models.py:1736` names `044_site_detector_mutes.py`: correct.
- `web/`: no text names migration 044 (ripgrep over `web/` in the merged tree: no match). **No EV-16.**
- `.agents/tasks.json`, the specs of EV-1 and later closed tasks, say "044" for this migration. They are records of
  what was briefed then and are not edited (the goal: no other task is touched).

## 4. D3 — the test proves the new position, not only the new number

Replacing the literals alone would pass even if the file were chained wrongly in some other way that still has one
head. Two additions make the position a tested fact:

1. `test_unclear_follows_site_detector_mutes`: from `ScriptDirectory`, the revision whose path ends in
   `_episode_verdicts_unclear.py` is `"045"`, and its `down_revision` equals the revision of the file ending in
   `_site_detector_mutes.py`. The parent is resolved from the file, as `_alembic_chain.py:1-16` asks; the own id may
   be a literal (the convention of `tests/db/test_channel_mapping_pending_index.py:5`).
2. "And back" (the goal's acceptance): after the downgrade `045 → 044` and its existing assertions, the test upgrades
   to `045` again and inserts an `unclear` row. It also asserts that the `site_detector_mutes` table is still present
   at `044` after the downgrade — the downgrade of this migration must not step over `main`'s.

## 5. D4, D5 — base ref and dependency of EV-15; EV-14

**D4.** `base_ref: agent/EV-14` (the brief), so the worker starts on the merged tree at `19aecdf`. `depends_on` is
`["EV-13"]`, **not** `["EV-14"]`: `dispatch.sh:136-141` refuses a worker whose dependency has `passes != true`, and
EV-14 has no verdict yet (it waits for this fix). EV-13 has passed and `agent/EV-13` is an ancestor of `agent/EV-14`
(`dispatch.sh:143`; the merge was made on top of the stack tip `9e8a6f3`). The real ordering — EV-15 is built on
EV-14's tree — is carried by `base_ref`.

| Option | For | Against |
|---|---|---|
| **`depends_on: ["EV-13"]`, `base_ref: agent/EV-14` (chosen)** | Dispatchable now; the base holds both `044` files | `depends_on` does not name the task it is stacked on; the notes say so |
| `depends_on: ["EV-14"]` | Reads naturally | Deadlock: EV-15 could not start before EV-14 passes, and EV-14's CI criterion cannot be green before EV-15 |
| Widen EV-14 to `alembic/` | One task | Two owners in one task (`CLAUDE.md`, ownership table) |

**D5 — EV-14.** Its work is complete at `19aecdf` (no commit 2: the regeneration changed nothing; commit 3 = the D4
line). Its acceptance criteria 1-10 are about `web/` and the merge and do not depend on the migration; criterion 11
(CI on PR 334, `pytest (unit + integration)`) can only be green with EV-15 in the branch. So:

- The EV-14 verifier checks `agent/EV-14` as it stands. `agent/EV-15` is **never merged into `agent/EV-14`**: EV-14's
  criterion 2(b) (`git diff --name-only M HEAD` only inside its `files_scope`) and criterion 7 (at most three commits
  after the merge) would then fail, and EV-15's own diff `agent/EV-14...HEAD` would be empty (lessons, T3).
- EV-14 is treated as passed and merge-ready only after EV-15 has its verifier PASS.
- The final merge into the PR branch is the orchestrator's: `agent/EV-15` (it contains `agent/EV-14`) into
  `claude/project-thread-gqnydf`, after both PASSes; then push, then the CI jobs of PR 334 are the gate.

Only the `notes` of EV-14 are edited. Its `spec` still tells a worker to run B3; no worker run is needed for it again.

## 6. Open points

1. **Databases that ran the stack's old `044`.** A database upgraded on the PR branch before this renumber is stamped
   `044` with the `unclear` constraint and **without** `site_detector_mutes`. After the merge alembic treats `044` as
   applied, skips the mutes table and runs `045` (a constraint swap that changes nothing). The mutes routes then fail
   on a missing table. Production is not in that state by what the architect can read (PR 334 is not merged; Railway
   deploys `main`). Any local or preview database that ran the PR branch must be recreated, or downgraded to `043` on
   the old branch before the new one is applied. Not checked by the architect: whether such a database exists. Eugene
   or the orchestrator confirms before the PR is merged.
2. **Postgres.** The tests of EV-15 run on SQLite. `045` on PostgreSQL is the same plain `ALTER` as before
   (`batch_alter_table`); the Postgres CI job covers the chain.
3. **Two files numbered ADR-081** in the merged tree (ADR-083 §7.5 point 1) remain open; not part of this plan.
   `ADR-084` is free in both the PR branch and the merged tree (glob of `docs/architecture/ADR-08*` in both,
   2026-12-16).
4. **If `main` gains an `045` before PR 334 merges**, the same collision returns one number higher; that needs a new
   plan. EV-15's test names the parent by file, so only the stack's own literal would move.

## 7. Consequences

- One alembic head, `045`; the chain is `… 043 → 044 (site_detector_mutes) → 045 (episode_verdicts unclear)`.
- No schema difference from what ADR-077 D3 decided; only the position in the chain.
- Single replica: nothing here touches the API's writers or scaling.
