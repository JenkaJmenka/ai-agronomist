# ADR-067: KB-3 review notes N1-N8 are applied in the same PR (task `KB-3r`)

- Status: Accepted for build (2026-12-15). Eugene's goal brief: every note of `docs/review/agent-KB-3.md` is
  applied in the pull request of `KB-1` to `KB-3` and `KB-5`, not deferred; one task, stacked on `agent/KB-5`.
- Date: 2026-12-15
- Deciders: Eugene (all notes in the same PR; one task `KB-3r`; base `agent/KB-5`; N7 "document or guard,
  minimal" left to the architect); architect (how each note is applied, below)
- Follows: ADR-066 (§6.4 isolation, §8 retrieval, §9.1 citations). D1 and D2 **add two rules to ADR-066 §8**
  that it did not settle; no decision of ADR-066 is reversed. ADR-066 §8 and §17 carry a pointer to this file.
- Tasks: `KB-3r` (backend-engineer). `KB-5a`, `KB-6a` and `KB-6` are unchanged.
- **Number.** 066 is the highest ADR in this checkout and in every worktree under `.claude/worktrees/`, so this
  is 067. `origin/main` was not listed (the architect has no shell). Before the PR the orchestrator runs
  `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-067'`; it must print
  nothing, otherwise this file takes the next free number.

## 0. What was read, what was not run

No shell: no test, no git command, no SQL ran. Everything below about behaviour on SQLite or PostgreSQL is
from reading.

Read on 2026-12-15 in the worktree `.claude/worktrees/KB-5` (its `HEAD` is `refs/heads/agent/KB-5`; the commit
was not read). **All `file:line` references in this ADR and in `KB-3r` are of that tree.** The review cites
lines of `agent/KB-3`; they differ only in `ingest.py`, which `KB-5` changed (`:279` there is `:336` here).

- `docs/review/agent-KB-3.md` (whole file).
- `src/db/kb_search.py`, `src/api/services/kb/retrieve.py`, `src/api/services/kb/search.py` (whole files);
  `src/api/services/kb/chunk_format.py:215-242`; `src/api/services/kb/ingest.py:218-382`.
- `tests/db/test_kb_search.py`, `tests/api/kb/test_retrieve.py`, `tests/api/kb/test_search_cli.py`,
  `tests/integration/test_pgvector_kb_search.py` (whole files); the test names of
  `tests/api/kb/test_ingest.py`; `tests/api/kb/test_review_api.py:515-526`.
- ADR-066 §6.3, §6.4, §7, §8, §9, §17; `.agents/tasks.json` `KB-G0` to `KB-6`;
  `scripts/agents/dispatch.sh:90-145` (grep: how `base_ref` and `depends_on` are checked).

Not read: `tests/api/kb/test_chunk_format.py` and `test_ingest.py` bodies, `review.py`, the `db_session`
fixture, the SQLite version of the venv and of CI.

## 1. The eight notes

| Note | Severity | What it says | Disposition |
|---|---|---|---|
| N1 | Medium | Four generic playbooks that sort first push the detector's own playbook out of the by-key set | **D1** |
| N2 | Medium | The same `chunk_id` in two scopes: the less specific row wins, and duplicates use up the limit | **D2** |
| N3 | Low | `k < 0` returns `[]` on the Python path and an error on PostgreSQL | **D3** |
| N4 | Low | Dict-splat hides `tenant_id` from a type checker; two loose hints | **D4** |
| N5 | Low | `include_unchecked_licence` is tested only at the database layer | **D5** |
| N6 | Low | An invisible U+FEFF literal in `chunk_format.py:231` | **D6** |
| N7 | Info | The search command trusts `--tenant-id` | **D7**: documented, not guarded |
| N8 | Info | `except BaseException` in `ingest.py:336` | **D8** |

## 2. Decisions

### D1. N1: by key, a chunk written for the alert's detector comes before a generic one

`fetch_kb_chunks_by_key` orders by `chunk_id` and cuts at the limit (`kb_search.py:132-137`). Its filter
admits `detector IS NULL OR detector = :detector` (`:104-107`), so with `max_playbook=4` four generic
playbooks whose ids sort first remove the detector's own playbook. ADR-066 §8 chose "playbook by key" so that
this chunk "cannot be lost to a similarity score"; it must not be lost to the alphabet either.

**Rule (added to ADR-066 §8 step 3).** When the order is not `newest_first`, rows are ordered by: detector
match first (`detector` not NULL before `detector` NULL; under the filter a non-NULL value is the query's),
then `chunk_id`. The rule lives in `fetch_kb_chunks_by_key`, so it holds for every by-key collection.

| Option | For | Against | Choice |
|---|---|---|---|
| Order detector-specific rows first inside `fetch_kb_chunks_by_key` (chosen) | One place; the playbook step needs no second query; the limit stays one number | The profile step gets the same order (harmless: a profile chunk written for a detector is the more relevant one) | **yes** |
| Two queries for playbooks: detector rows, then generic rows for what is left of the limit | Explicit | A fifth query per alert; the same result | no |
| Drop generic playbooks from the playbook step | Simplest | Changes ADR-066 §8 step 2 ("null or equals") for one collection | no |

- Only `detector` is ranked. `crop`, `stage` and `sensor_type` matches are not: the ADR's promise is about
  the detector's playbook, and a four-field rank would be a relevance model chosen without data.
- `newest_first` (operator verdicts) keeps `updated_at` descending: §8 asks for the most recent verdicts.
- **Not solved, by design:** more detector-specific playbooks than `max_playbook` are still cut by `chunk_id`.
  That is the limit doing its work.
- One existing assertion depends on the by-key order with a detector filter
  (`tests/db/test_kb_search.py:303-304`). Its expected list starts with the one detector row, so it reads the
  same under the new order (by reading; the worker measures).

### D2. N2: the most specific scope wins, and a limit counts distinct `chunk_id`s

With a greenhouse given, the scope condition admits up to three rows for one `chunk_id`: `shared`, `t:<T>` and
`t:<T>|g:<G>` (`kb_search.py:74-86`; the unique index is on `(scope_key, chunk_id)`). Both per-site ingest
levels produce `greenhouse_profile/<stem>#<slug>`, so one file name ingested for the tenant and for a
greenhouse collides. Today `(chunk_id, scope_key)` sorts `shared` < `t:A` < `t:A|g:G`, `retrieve()` keeps the
first (`retrieve.py:190-194`), and both rows count against `LIMIT`.

**Rule (added to ADR-066 §8 step 1).** Among the rows that pass every condition of a query (scope, state,
licence, collection, metadata and, in the vector step, embedding and model), at most one row per `chunk_id`
is returned: the one of the most specific scope, greenhouse over tenant over shared. `limit` and `k` count
rows after this choice. It is applied in `src/db/kb_search.py`, in SQL, before the limit, in
`fetch_kb_chunks_by_key` and on both paths of `find_kb_chunks`.

**A row that is filtered out hides nothing.** An unreviewed, rejected, retired or unchecked-licence greenhouse
row does not suppress the reviewed tenant-wide row of the same id; the general row is returned until the
specific one passes the gates.

- *Why:* a row the gates make invisible must have no effect on what an operator's answer is built from.
  Otherwise an unreviewed edit for one greenhouse silently removes reviewed knowledge.
- *Cost:* the tenant-wide text may be the very thing the greenhouse row corrects, and it stays in use until
  the correction is reviewed. Accepted: it is the text a reviewer signed.
- The same holds for the metadata filter: a greenhouse row for another detector does not hide the general row.

| Option | For | Against | Choice |
|---|---|---|---|
| Choose in SQL: number the rows per `chunk_id` by scope rank over the filtered set, keep number 1, then order and limit (chosen) | Exact; one helper for the three statements; the existing condition builders are reused unchanged; limits count distinct ids | A window function: needs SQLite 3.25 or newer on the test path (unverified, `KB-3r` STEP 0 checks) | **yes** |
| Fetch `3 × limit` rows and choose in Python | No new SQL | Not exact once D1's order is in place: a hidden general row with a detector can take a place while its winner lies beyond the cut | no |
| Forbid the collision at ingest | No search change | The collision is the natural way to say "this greenhouse differs"; a database constraint cannot express it across scopes | no |
| Least specific wins (today) | Nothing to build | A greenhouse's own profile is hidden behind the tenant's | no |

- Scope rank: 2 when `greenhouse_id` is not NULL, 1 when only `tenant_id` is not NULL, 0 otherwise. Within
  one query the ranks of one `chunk_id` are distinct (one tenant, one greenhouse, the unique index), so the
  choice is deterministic.
- In the vector step the collision cannot come from ingest: per-site rows carry no vector (ADR-066 §6.4) and
  per-site ingest accepts only `greenhouse_profile`. The rule is applied there all the same, so that the two
  steps cannot drift and a later writer of embedded per-site rows meets it. The chosen row is ordered by its
  own distance.
- The loop in `retrieve.py:184-194` stays as a guard across the four steps. File-ingested ids start with
  their collection, and the four steps read disjoint collections, so it has nothing to drop after this change.
- The worker may write an equivalent statement if the one sketched in the task does not run on a backend; the
  rule must stay in SQL before the limit, and the tests pin the behaviour, not the statement.

### D3. N3: `k < 1` and `limit < 1` raise `ValueError` before any query

`find_kb_chunks` raises for `k < 1` before it branches on the backend (`kb_search.py:174`), so both paths
agree. **Extended by the architect to `fetch_kb_chunks_by_key`'s `limit`:** it is the same defect and worse,
because SQLite reads `LIMIT -1` as "no limit" while PostgreSQL rejects it. `retrieve()` passes its four limits
through, so a bad `max_*` raises too; the search command already turns `ValueError` into exit 2
(`search.py:104-106`).

- Cost: `0` is refused although `LIMIT 0` behaves the same on both backends. No caller passes it (grep: the
  smallest value in the tree is 1), the command already refuses `-k 0` (`search.py:86`), and one rule for
  both arguments is simpler than two.
- *Rejected: clamp to 0.* It would hide a caller's bug in a function whose other arguments raise.

### D4. N4: explicit keyword arguments, and three hints

- `retrieve.py:159-182`: the dicts `scope` and `switches` go; each of the four calls names `tenant_id`,
  `greenhouse_id`, `include_unreviewed` and `include_unchecked_licence`. Longer calls, and a type checker
  sees every isolation argument.
- `search.py:27`: `SessionFactory` names what it returns, an async context manager that yields an
  `AsyncSession`, in place of `Any`.
- `tests/db/test_kb_search.py:107-108` and, the same slip, `tests/integration/test_pgvector_kb_search.py:63-64`:
  the fixtures are async generators and are annotated as such.
- No type checker is added to the gates; whether one runs on these paths was not read. The acceptance checks
  by grep and by reading.
- Explicit arguments make one new mistake possible: passing one switch into the other's place. D5's test
  catches it.

### D5. N5: one test per layer, for both switches

- `retrieve()`: one test with, in each of the four steps, a reviewed row whose licence is unchecked and an
  unreviewed row whose licence is checked. Default: neither. Each switch alone brings exactly its own rows in
  all four steps.
- The command: `--include-unchecked-licence` brings an unchecked chunk into the JSON; without it, and with
  `--include-unreviewed` alone, the chunk is absent.
- The review asks for the licence switch only. The review switch is added to the `retrieve()` test because D4
  removes the dict that kept the two apart.

### D6. N6: the BOM is written as an escape

`chunk_format.py:231` becomes `text.startswith("﻿")`. A test pins the behaviour (a file that starts with
U+FEFF parses like the same file without it), and the acceptance scans the task's Python files for a literal
U+FEFF.

### D7. N7: documented, not guarded

The command has no identity to check a tenant against: whoever runs it holds database credentials, and the
review finds no new exposure. A guard would need a notion of "the caller's tenant" that does not exist before
the agronomist agent's tools are decided (ADR-066 §12 Q7).

- `KB-3r` adds one paragraph to the module docstring of `search.py`: isolation is against the tenant the
  caller names; the caller must take `--tenant-id` from the alert, never from model output.
- ADR-066 §17 gains item 8, so that the tool decision carries the rule.
- *Rejected: an allow-list of tenants in an environment variable.* A second place to configure, and it checks
  the operator, not the model.

### D8. N8: ingest catches `Exception`, not `BaseException`

`ingest.py:336-338` rolls back and re-raises on everything, including `CancelledError`, `KeyboardInterrupt`
and `SystemExit`, where `await session.rollback()` runs inside a task that is being torn down. It becomes
`except Exception`.

- On a cancel or an interrupt, `ingest_directory` no longer awaits anything: the exception propagates. The
  commit is the last statement of the `try` (`:332-335`), so nothing is committed, and the session's owner
  discards the transaction when it closes the session (`_ingest` uses `async with`, `:374`).
- Cost: a caller that passes a long-lived session and cancels the run must roll back itself. The docstring
  says so.
- Until now no test covered the rollback at all. Two are added: an embedder that raises `RuntimeError`
  (rolled back, nothing written, the error re-raised) and one that raises `asyncio.CancelledError`
  (propagates; `ingest_directory` awaits neither `rollback` nor `commit`).
- *Rejected: keep `BaseException` with a comment.* The review calls it acceptable, but Eugene's rule is to
  apply the note, and the narrower clause is the usual form.

### D9. One task, one owner, stacked on `agent/KB-5`

Every edit point is backend-engineer's (`src/db/`, `src/api/`), and the test files are the tests of the same
change, named one by one in `files_scope` (`CLAUDE.md`, file ownership). No unowned path is touched. So one
task, `KB-3r`.

- `base_ref: agent/KB-5`, `depends_on: ["KB-5"]`: `dispatch.sh` starts it after `KB-5`'s verifier PASS and
  accepts the dependency because `agent/KB-5` is the base (`dispatch.sh:130-145`), as for `KB-5a`.
- `KB-3r` and `KB-5a` both start from `agent/KB-5` and share no file (`KB-5a`: two files under `web/`).
  `KB-3r` adds or changes no route or schema, so `web/openapi.json` is not affected and the two can run in
  parallel and join the pull request in either order.
- `KB-6` is built against the review API of ADR-066 §15.3, which this task does not touch.

## 3. Consequences

- The pull request of `KB-1` to `KB-3`, `KB-5` and `KB-5a` gains one branch that changes five source files
  and six test files. No migration, no route, no schema, no new dependency.
- By-key results change order when generic and detector rows mix, and a colliding id now returns the
  greenhouse's row. Nothing in the product calls the search yet (ADR-066 §8), so no operator sees a change.
- The orchestrator does not merge `agent/KB-3r` into `agent/KB-5` before the verifier PASS (lessons.md, T3).
- Whether the change needs a second review pass is the orchestrator's and Eugene's call. The review's other
  remarks (the dev-compose test password, `except Exception: pass` around `engine.dispose()` in two
  integration tests, the repeated test helpers) are marked accepted or "existing pattern" by the reviewer and
  are not notes; they are not changed.

## 4. Open points

1. Window functions on the SQLite of the venv and of CI (D2): `KB-3r` STEP 0 prints the version; below 3.25
   the worker stops and reports.
2. The SQL of D1 and D2 was written from reading and never executed; the PostgreSQL path is exercised only by
   the workflow `PostgreSQL Integration Tests` on the pull request.
3. `origin/main` and `agent/KB-5` were not listed; `KB-3r` STEP 0 checks its base by content.
4. N7's rule binds the agronomist agent's tool design, which another thread owns (ADR-066 §17 item 8).
