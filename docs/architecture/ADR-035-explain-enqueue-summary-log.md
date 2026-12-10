# ADR-035: One summary log line per `enqueue_explanations` call

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-018 §7.3 (enqueue), ADR-031 §1, §3, §4, §9 (savepoints, publish budget, daily cap, stale pending
  rows), ADR-034 §5 (outcome line of the consumer), §6 (a stored row is never re-driven), ADR-020 (what logs may
  carry)
- Tasks: backend-engineer `F1-FIX-ENQLOG`
- Amended by ADR-036 §4 (2026-12-10): the line gets `requeued=`; on an upload `had_row` no longer counts `failed`
  and `unknown` rows, which are re-queued.

**What was read, what was not run.** Code references were read on the working tree on 2026-12-10. The architect has
no shell: nothing was executed and the tree was not compared with `origin/main`. The production rows and logs were
not read here.

## 1. Problem

Production, 2026-12-10: after a re-upload no `llm.explain` ran, and the worker log shows nothing.

`enqueue_explanations` (`src/api/services/llm/explain_enqueue.py:50-146`) logs only failures. It returns without
a record when:

| Silent path | Where |
|---|---|
| LLM disabled, or `episode_ids` empty | `:84-85` |
| No offered id is an episode of this tenant and greenhouse | `:166-177`, then `:190-191` |
| Every offered id already has an `episode_explanations` row | `:179-191` |
| The per-upload cap is 0 | `:193-194`, then `:208-209` |
| The daily filter leaves nothing: cap − `calls_today` − pending rows ≤ 0 | `:198-209` |
| The insert returns no row (a concurrent enqueue won the conflict) | `:211-223` |
| Everything worked | `:107-126` (a successful publish logs nothing either) |

So an empty log cannot tell "the enqueue was never called" from any of these.

### 1.1 The cause is not known yet; two candidates

- **Daily cap** (the brief's guess): default 200 (`settings.py:36`), used = today's counted provider calls plus the
  tenant's `pending` rows (`:198-207`, ADR-031 §4).
- **Every id already has a row.** A re-upload of the same file returns the same episode ids
  (`tests/api/llm/test_explain_enqueue.py:189-198`), and an episode with a row in any status, including
  `unknown`, `failed`/`daily_cap` and `failed`/`publish_failed`, gets no new row (`:178-189`; ADR-034 §6 says
  this about re-uploads). For a re-upload of an unchanged file this path alone gives the observed result, whatever
  the cap.

This ADR does not choose between them. It makes the next re-upload say which one it is. Re-driving stored rows
stays the open question of ADR-034 §7.2.

## 2. Decision: exactly one summary record per call

Every call of `enqueue_explanations` that returns emits exactly one record on the module's logger
(`src.api.services.llm.explain_enqueue`, `:37`), as the last thing it does:

```
llm explain enqueue summary tenant=%s greenhouse=%s reason=%s outcome=%s enabled=%s offered=%s unknown_episode=%s had_row=%s cut_upload_cap=%s cut_daily_cap=%s calls_today=%s pending=%s daily_cap=%s inserted=%s published=%s publish_failed=%s
```

| Field | Meaning |
|---|---|
| `tenant`, `greenhouse`, `reason` | The call's arguments (already in this module's logs, `:79-82`, `:97`, `:128-131`) |
| `outcome` | One fixed code, table below |
| `enabled` | `true` / `false` |
| `offered` | Number of distinct ids in `episode_ids` |
| `unknown_episode` | Offered ids that are not an episode of this tenant and greenhouse (`:177`) |
| `had_row` | Remaining ids that already have an explanation row (`:189`) |
| `cut_upload_cap` | Ids removed by `explain_max_per_upload` (`:194`); 0 for `reason=live` |
| `cut_daily_cap` | Ids removed by the daily filter (`:207`) |
| `calls_today`, `pending` | The two values the filter read (`:198-206`) |
| `daily_cap` | `settings.daily_calls_per_tenant` |
| `inserted` | Rows inserted (`:222-223`) |
| `published` | Messages published |
| `publish_failed` | Rows marked or to be marked `publish_failed`, including those skipped by the time budget |

A value the call never computed is `-` (for example `calls_today` when every id had a row, every counter after
`offered` when the feature is disabled, `enabled` and `daily_cap` when the settings are invalid).
`inserted`, `published` and `publish_failed` are numbers on every path (0 when nothing was inserted).
`offered ≥ unknown_episode + had_row + cut_upload_cap + cut_daily_cap + inserted`; the difference is rows lost to a
concurrent insert.

| `outcome` | When (first match wins) |
|---|---|
| `settings_invalid` | `LlmSettings.from_env()` raised (`:76-83`) |
| `disabled` | settings loaded, `enabled` false |
| `no_episodes` | enabled, `episode_ids` empty |
| `insert_failed` | the insert phase raised (`:96-98`) |
| `enqueued` | `inserted` > 0 |
| `daily_cap` | `inserted` = 0 and `cut_daily_cap` > 0 |
| `upload_cap` | `inserted` = 0 and `cut_upload_cap` > 0 |
| `nothing_new` | otherwise: every id was unknown, had a row, or lost the insert conflict |

**Level.** INFO, and WARNING when `cut_daily_cap` > 0 (the cap cut or emptied the list). It is the same record at
a higher level, not a second one: the line carries `calls_today`, `pending` and `daily_cap`. Both processes that
call the function run at INFO (`src/api/main.py:36`, `src/workers/main.py:296`).

**The existing WARNING records stay as they are** (`:79-82`, `:97`, `:125`, `:128-131`, `:146`); tests match
their text. On `settings_invalid` and `insert_failed` the summary line follows the existing WARNING at INFO, so
the rule "one summary per call" has no exception and a missing line means the function was not called.

**Not in the line:** episode ids, any setting other than the cap, any key or secret, exception text. Every value is
one of the call's three arguments, a number, a fixed code or `-`.

**Nothing else changes.** Return type `None`; the same statements in the same order; no new query (that is why
`calls_today` and `pending` are `-` when the code returns before it reads them); never raises, and building or
emitting the line must not raise either. A call that is cancelled emits nothing.

**How the counts reach the caller.** `_insert_pending` keeps its return value (`list[str]`) and fills a small
private counter object passed as a keyword argument. Counts collected before a failure survive it, and the two
test doubles that replace `_insert_pending` accept extra keywords
(`tests/api/llm/test_explain_enqueue.py:217`, `tests/api/llm/test_explain_enqueue_upload_sites.py:54`), so no test
outside the task's scope has to change.

## 3. Trade-offs

| Option | Why not chosen |
|---|---|
| **One summary record per call, raised to WARNING on a daily-cap cut (chosen)** | One line answers "was it called, and what stopped it". Cost: one INFO line per live episode too, also while the feature is disabled (the live sink calls once per persisted episode, `src/live/episode_store.py:285-300`). Episodes are rare next to readings; accepted. |
| A line only when nothing was enqueued | A missing line would again mean two things: not called, or all fine. |
| A separate WARNING next to the INFO line for the cap | Two records to correlate; the brief asks for the cap figures in the warning, and the one line has them. |
| Always read `calls_today` and `pending` so the line is complete | Two more queries on paths that run none today, on the upload request and the live path. The brief says behaviour unchanged. |
| Log at the three call sites | Three copies, and the call sites do not know why nothing was enqueued. |
| A metric | No metrics pipeline; Railway logs are what Eugene reads (ADR-034 §5). |

## 4. Reading the line in production

- No summary line after an upload: the enqueue was not reached (the upload failed earlier, or took a path without
  the call).
- `outcome=nothing_new` with `had_row` = `offered`: the episodes keep their stored explanations (§1.1, ADR-034 §6).
- `outcome=daily_cap`: `calls_today + pending ≥ daily_cap`. A high `pending` with low `calls_today` points at rows
  the consumer has not processed; stale ones are reaped after `LLM_PENDING_MAX_AGE_SECONDS` (ADR-031 §9).
- `offered=0`: the upload produced no episode ids.

## 5. Task structure

One task, `F1-FIX-ENQLOG` (backend-engineer), from `origin/main`, independent: `explain_enqueue.py` and its tests
in `tests/api/llm/test_explain_enqueue.py` (CLAUDE.md: a worker may carry the tests of its own change; the brief
asks for it).

## 6. Consequences

- Every upload and every live episode leaves one enqueue line in the log of the process that ran it (the worker
  for queued uploads, the API for the direct upload path and the live sink).
- Tenant and greenhouse ids appear in one more INFO line of a module that already logs them at WARNING.
- No row, message, cap or return value changes.
