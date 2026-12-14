# ADR-060: F2 reaper leftovers — partial index for the stale-run reaper, start-up log text, test annotations, and the corrected race wording of ADR-057

- Status: Accepted (architect, 2026-12-14). Goal approved by Eugene on 2026-12-14 (four items, one small PR).
- Date: 2026-12-14
- Amends: `ADR-057-f2-stale-run-reaper-and-server-side-evidence-refs.md` D1 (the "Race" bullet; edited in place, §2 D4).
  "ADR-057" below always means that file, not `ADR-057-lv-2-step-0-config-check-anchors-on-the-switch.md`, which
  has the same number.
- Tasks: `F2-15` (backend-engineer), `F2-16` (qa-engineer, stacked on `agent/F2-15`). One PR: `agent/F2-16` into `main`.

## 0. What was read, and what was not found

**The review notes that the goal points to were not found.** `docs/review/` holds no file in this checkout (Glob).
`/mnt/project-files/reviews/` holds twelve files; none is about F2-13, F2-14 or ADR-057 (Grep for `ADR-057`,
`reaper`, `F2-13`, `F2-14`, `mapping run`: the only reaper hit is F1's N5 in `pr-f1-b-d-code-review.md:98`).
`tasks/done/` is empty. No file under `/home/user` other than ADR-057, the runbook, `web/openapi.json` and
`tasks.json` names F2-13.

So the four items below are **not copied from the review**. Each is the goal's one-line item, pinned to what the
code shows today. Before dispatch, the orchestrator compares §1 with the review file (wherever it is) and sends
this ADR back if an item differs. Item 3 is the one most likely to differ: the goal says "test annotations noted
in review" and the code cannot say which ones the reviewer named.

Read on 2026-12-14 in the main checkout (branch `claude/project-thread-xdhvp4`): `src/api/main.py:185-254`,
`src/api/services/llm/pending_reaper.py:1-159`, `src/workers/llm_map_consumer.py:60-124, 190-260`,
`src/api/services/channel_mapping_service.py:185-224`, `src/db/models.py:1462-1527`,
`alembic/versions/040_channel_mapping.py`, `alembic/versions/026_add_anomaly_episodes.py:100-114, 180-254`,
`tests/api/test_channel_mapping_reaper.py`, `tests/db/test_channel_mapping_migration.py`,
`tests/api/_alembic_chain.py`, `tests/db/test_anomaly_episodes_constraints.py:243-259`,
`docs/runbooks/llm-gateway.md:372-383`. Not run: any command, test or git command (the architect has no shell).
`origin/main` was not listed; the highest migration in this checkout is `040` and the highest ADR is 059.

`tasks.json` still shows F2-13 and F2-14 as `todo`, while their code is in this checkout
(`pending_reaper.py:83-136`, `tests/api/test_channel_mapping_reaper.py`). The architect does not edit `status`;
the orchestrator fixes it through `dispatch.sh` or tells the architect to.

## 1. The four items, as pinned to the code

| # | Goal's item | What the code shows | Owner | Task |
|---|---|---|---|---|
| 1 | `main.py` start-up log text for the F2 reaper | `src/api/main.py:196` (comment) and `:205` (error text) say "stale pending **explanation** reaper", but since ADR-057 D1 the same task also fails stale F2 mapping runs. With bad `LLM_*` values the log says only the explanation reaper did not start | backend-engineer (`src/api/`) | F2-15 |
| 2 | Partial index for the stale-pending-mapping-run reaper query | `reap_stale_mapping_runs` filters `status == 'pending'` and `created_at < cutoff`, then `tenant_id` too (`pending_reaper.py:99-104`, `:113-118`). The only index is `(tenant_id, greenhouse_id, created_at)` (`models.py:1515-1520`); it cannot serve the `status` filter | backend-engineer (`alembic/`, `src/db/`, `src/api/`) | F2-15 |
| 3 | Test annotations noted in review | `tests/api/test_channel_mapping_reaper.py` (created by F2-13): no test function has a return annotation; the fixture `sm` (`:62`), the helpers `_add_run` (`:81`), `_runs` (`:92`), `_nosleep` (`:57`), `CountingProvider` (`:46-49`) and every nested function have untyped parameters. The tests F2-13 added to `test_channel_mapping_api.py:574-633` and `test_channel_mapping_upload_e2e.py:524-529` are already annotated | qa-engineer (`tests/`) | F2-16 |
| 4 | ADR-057 race wording | ADR-057 D1 said a worker "may still write its outcome afterwards (the consumer checks `status == 'pending'` only at load)". False: every consumer write is conditional on `status == 'pending'` (`llm_map_consumer.py:67-79`, `:200-213`, `:251-260`) and a lost race is dropped and logged (`:91-92`) | architect (`docs/architecture/`) | done here (D4) |

## 2. Decisions

**D1. The start-up text names both things the reaper clears; no new log line.**
`main.py:196-197` comment becomes "Stale pending reaper (ADR-031 §9, ADR-057 D1): explanation rows and F2 mapping
runs. …" and the error at `:204-206` becomes
`"Invalid LLM settings — stale pending reaper (explanations and mapping runs) not started: %s"`.
The shutdown text (`:241`, `:250`) already says "pending reaper" and stays.

- Not chosen: an INFO line "reaper started". No other background task of the lifespan logs its start
  (`main.py:186-213`); adding one here alone is a new convention, not a text fix. If the review asked for it, it is
  one line in F2-15 — say so before dispatch.
- No test pins the text (Grep for `Invalid LLM settings` and `reaper not started` under `tests/`: no hit), so the
  check is a grep.

**D2. Migration `041` adds the partial index `ix_channel_mapping_runs_pending_tenant_created` on
`channel_mapping_runs (tenant_id, created_at) WHERE status = 'pending'`; downgrade drops it.**
The ORM model declares the same index, with both `postgresql_where` and `sqlite_where`. Both are needed: with only
the first, the SQLite index of the test suite is silently a full index (`026_add_anomaly_episodes.py:108-114`).

- Columns: the per-tenant UPDATE has equality on `tenant_id` and a range on `created_at`, so `(tenant_id,
  created_at)`. The first statement (`SELECT DISTINCT tenant_id … created_at < cutoff`) reads the whole index,
  which holds only pending runs — normally none or a few. `(created_at)` alone would serve the SELECT a little
  better and the UPDATE worse; with an index this small the order hardly matters, and tenant-first is this schema's
  convention.
- It also serves `create_run`'s pending lookup (`channel_mapping_service.py:189-196`, filter `tenant_id`,
  `greenhouse_id`, `status == 'pending'`) only if that query is changed as in D3. It is **not** changed here: it
  already has the `(tenant_id, greenhouse_id, created_at)` index and runs once per operator click.
- Plain `CREATE INDEX` inside the migration transaction, not `CONCURRENTLY`. The table gets one row per operator
  click under a daily cap, so the build and its write lock are short. `CONCURRENTLY` cannot run in alembic's
  transaction and would need an autocommit block for no gain at this size.
- Cost: one more index to maintain when a run is created and when it leaves `pending`. Benefit today: small — the
  table is small and the reaper runs every `LLM_PENDING_REAP_INTERVAL_SECONDS` (default 600). The index keeps the
  reaper's cost tied to the number of pending runs, not to the table's age. Honest reading: this is hygiene asked
  for in review, not a measured problem; no timing was taken.
- Revision id `041`, `down_revision = "040"`. `origin/main` was not listed (§0). F2-15 STEP 0 stops if another
  migration already follows `040`; the architect then renumbers.

**D3. The mapping reaper writes `status = 'pending'` as an SQL literal, not a bound parameter.**
In `reap_stale_mapping_runs` only (`pending_reaper.py:101`, `:116`), `ChannelMappingRun.status == "pending"`
becomes a comparison with `literal_column("'pending'")`.

- Why: a partial index is used only when the planner can prove the query's WHERE implies the index predicate.
  SQLAlchemy sends `"pending"` as a parameter. SQLite never proves it for a parameter. PostgreSQL proves it only in
  a custom plan, built with the parameter values; a cached generic plan cannot use the index. Whether production
  stays on custom plans depends on the driver's statement cache and `plan_cache_mode`, which this ADR did not
  measure. With the literal in the SQL text, the index is usable on both engines in every plan.
- This is the one change beyond the goal's four items. It is two lines and has no behaviour change: the constant is
  fixed in code, never user input, so inlining it adds no injection surface. Without it D2 ships an index the
  reaper may not use. If Eugene wants the PR without it, drop the D3 step and its test from F2-15; D2 still stands.
- Not changed: the F1 reaper (`reap_stale_pending`, no partial index exists for it), the consumer and
  `create_run`.
- Not claimed: that the planner picks the index. On a table this small PostgreSQL may prefer a sequential scan, and
  that is correct. No `EXPLAIN` test is written: a SQLite plan says nothing about production, and CI has no
  PostgreSQL for it. The tests pin what can be pinned: the index definition on SQLite, the PostgreSQL DDL of the ORM
  index, and the literal in the statements the reaper sends.

**D4. ADR-057 D1's race bullet is corrected in place (done in this session).**
New text: the consumer writes an outcome only while the run is still `pending`; an outcome that arrives after the
reap is dropped and logged, with no proposals, and the run stays `failed` / `stale_pending`. What the race costs is
one provider call whose answer is discarded, and the operator starts a new run. The edit is marked
"Corrected 2026-12-14 (ADR-060 D4)" so the old sentence's history is visible.

- Why in place, not only here: ADR-057 is what a reader opens for the reaper; a wrong sentence there would stay
  wrong. The decision D1 itself is unchanged — only its description of the consumer.
- The runbook (`docs/runbooks/llm-gateway.md:381-383`) and `pending_reaper.py:87-88` describe only the late
  *message* case and are right. No doc task.

**D5. The annotation task covers exactly one file, `tests/api/test_channel_mapping_reaper.py`.**
Every function in it gets parameter and return annotations; no assert, test name or behaviour changes.

- Not included: `tests/api/llm/test_pending_reaper.py` (F1's file; F2-13 added one untyped helper at `:179`, among
  older untyped code of the same style) and `tests/workers/test_llm_map_consumer.py`. Annotating them is a wider
  clean-up than "F2 leftovers". If the review named them, add the path to F2-16's `files_scope` before dispatch.
- Why a qa task and not part of F2-15: the edit is to an existing test file with no code change behind it, so it is
  not "the tests for the worker's own change" (CLAUDE.md, File ownership). One task never spans two owners.

## 3. Tasks and order

1. `F2-15` (backend-engineer) from `origin/main`: D1, D2, D3 and the new test file
   `tests/db/test_channel_mapping_pending_index.py` (the tests of its own change).
2. `F2-16` (qa-engineer) on `agent/F2-15`: D5. It touches no file F2-15 touches.
3. The architect's files (this ADR, the ADR-057 edit, `tasks.json`) go into the same PR through the orchestrator's
   `agent-role: architect` commit.

Deploy: the migration runs at the API's start-up as every migration does; single replica (CLAUDE.md), so there is
no second process racing the `CREATE INDEX`. Rollback: `alembic downgrade 040` drops the index; the D3 literal
works with or without the index.

## 4. Open points

1. The review file was not read (§0). Items 1 and 3 carry the most guesswork.
2. `origin/main`'s migration head and whether F2-13's code is on it were not checked; F2-15 STEP 0 checks both.
3. F2-13 and F2-14 are still `todo` in `tasks.json` (§0).
4. D3 is an addition to the approved scope; Eugene may drop it.
