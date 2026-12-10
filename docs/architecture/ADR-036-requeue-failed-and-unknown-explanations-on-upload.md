# ADR-036: An upload re-queues `failed` and `unknown` explanation rows

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-018 §7.1, §7.3 (one row per episode, enqueue); ADR-031 §4 (daily cap), §9 (stale pending rows);
  ADR-034 §5 (outcome line), §6 and §7.2 (a stored row is never re-driven: answered here); ADR-035 §2 (summary
  line: one field added, `had_row` narrowed)
- Tasks: backend-engineer `F1-FIX-REQUEUE`

**What was read, what was not run.** Code references were read on the working tree on 2026-12-10. The architect has
no shell: nothing was executed and the tree was not compared with `origin/main`. The production rows and logs were
not read here; the log line in §1 is quoted from the goal brief.

## 1. Problem

Production, 2026-12-10, after PR 237, 241 and 246: a wipe of `gh_A` and a re-upload of the Connext CSV logged

`llm explain enqueue summary ... outcome=nothing_new offered=76 had_row=76 inserted=0`

Why, in the code:

- A re-upload returns the existing episode row's id (`persist_upload_episodes`,
  `src/api/services/anomaly_episode_writer.py:314-315`, `:389-399`).
- `wipe_tenant_data` does not delete `anomaly_episodes` (`src/api/services/tenant_data_wipe.py:126-211`; the model
  is not imported there), and `episode_explanations` rows go only with their episode
  (`ON DELETE CASCADE`, `src/db/models.py:928-929`).
- `_insert_pending` drops every id that already has a row, in any status
  (`src/api/services/llm/explain_enqueue.py:281-296`).

So the 76 rows written while the explainer was broken (`failed` before PR 237, `failed` or `unknown` before
PR 241) are never explained again, and every upload logs `nothing_new`. ADR-034 §7.2 left this open.

## 2. Decision: on `reason="upload"`, a `failed` or `unknown` row goes back to `pending`

In `_insert_pending`, for `reason == "upload"` only:

| Existing row | What the enqueue does |
|---|---|
| none | inserts a `pending` row (as today) |
| `failed` (any `error`) or `unknown` | **re-queues**: `status='pending'`, `error=NULL`, `created_at=now()`; every other column is kept; one message is published, as for a new row |
| `explained` or `pending` | nothing (as today) |

For `reason == "live"` nothing changes: any existing row drops the id.

Details:

- **Kept columns.** `evidence`, `evidence_hash`, `result`, `raw_output`, `unknown_reason`, `likely_cause_*`,
  `confidence`, provider, model, tokens, `prompt_version`. The consumer needs `evidence_hash` and the stored answer
  (§3).
- **Order and caps.** Candidates = new ids in offered order (most severe first, as the caller passes them), then
  re-queue ids in offered order. The per-upload cap cuts that list first, then the daily filter
  (cap − `calls_today` − pending rows), exactly as today (`:298-321`). The pending count is read before the
  re-queue UPDATE, so a call does not count its own candidates; a later call counts re-queued rows because they
  are `pending`.
- **Race guard.** The UPDATE repeats the tenant and `status IN ('failed','unknown')` in its WHERE and returns the
  ids it changed; only those are published. Two concurrent uploads publish a row once; a row the consumer
  finished in between is left alone.
- **No new query on the old paths.** The existing-row read (`:282-291`) also selects `status`. `calls_today` and
  the pending count are still read only when a candidate is left.
- **Publish failure.** A re-queued row whose publish fails or is skipped by the time budget is marked
  `failed`/`publish_failed` by the existing phase (`:225-239`), like a new row. The next upload re-queues it.
- **`created_at=now()`.** The reaper marks rows that are `pending` with `created_at` older than
  `LLM_PENDING_MAX_AGE_SECONDS` (`src/api/services/llm/pending_reaper.py:42-46`, `:56-62`; default 3600 s, run
  every 600 s, `settings.py:40-41`). Without the reset a re-queued row is "stale" the moment it is re-queued and
  is reaped while it waits in the queue. With it the reaper works as ADR-031 §9 describes. Cost: for a re-queued
  row `created_at` (returned by the API, `src/api/schemas/episode_explanations.py:34`) means "entered `pending`",
  not "first created".

### Trade-offs

| Option | Why not chosen |
|---|---|
| **Re-queue in the enqueue, on upload (chosen)** | Smallest change on the path that already knows the ids, the caps and the publish. Cost: a status goes backwards for the first time, so the consumer needs §3. |
| Delete the old row and insert a new one | Loses the stored `evidence_hash`; an unchanged `unknown` would cost a provider call on every upload. |
| Leave `unknown` rows `unknown` and only publish a message | No consumer change needed, but the brief asks for `pending`; a re-published row would not count as pending in the daily filter, and a lost message would leave no trace. |
| Re-queue on `live` too | The live sink enqueues once per persisted episode (`src/live/episode_store.py:285-300`); nothing there offers an old id again. Not asked. |
| Reaper by `updated_at` instead of resetting `created_at` | Cleaner meaning of `created_at`, but a second module and its tests outside the brief's scope. Possible follow-up. |
| A one-off script or manual delete of the 76 rows | Fixes this tenant once; the next provider outage leaves the same dead rows. |

## 3. Decision: the consumer restores a stored answer when the evidence did not change

Checked as the brief asks. Today the skip is
`row.evidence_hash == ev_hash and row.status in ("explained", "unknown")` (`src/workers/llm_explain_consumer.py:126-128`).
A re-queued `unknown` row is `pending`, so with unchanged evidence the skip does **not** fire and the provider
is called again on every upload. Skipping on the hash alone would leave the row `pending` until the reaper. Both
are wrong, so the consumer changes:

When `row.evidence_hash == ev_hash`:

- status `explained` or `unknown`: return, as today (no write, no log line);
- any other status (`pending`, `failed`): the row holds a provider answer for exactly this evidence. Write
  `status` = `explained` if `likely_cause_code` is not NULL, else `unknown`; `error=NULL`; nothing else. No
  `reserve_call`, no provider call. Emit one outcome line (ADR-034 §5) with the restored status and the new fixed
  reason `evidence_unchanged`; `output_tokens`, `output_chars`, `model` are `-`.

Why this is sound:

- `evidence_hash` is written only together with a provider answer (`:171-173`, used by both answer branches); a
  `failed` write never touches it (`:135`, `:167`, `:223`; `explain_enqueue.py:235`; the reaper). So an equal hash
  means the stored answer belongs to this evidence, whatever happened to `status` since.
- `likely_cause_code` is set exactly for a grounded `explained` answer (`:194-198`; the schema allows a cause if
  and only if the status is `explained`, `src/api/services/llm/f1.py:67-71`). `unknown_reason` cannot be used:
  the model may answer `unknown` with a null reason (`f1.py:228`).
- It also covers a re-queued row that the reaper or a failed publish turned `failed` before its message arrived.

Unchanged: a row with a different hash or no hash (every `failed` row that never got an answer) goes on to
`reserve_call` and the provider, so a pack changed by the Connext role map (ADR-034 §9) is explained. A changed
`PROMPT_VERSION` or model with equal evidence still does not re-run, as today.

*Trade-off.* Inferring the stored status from a column is one more rule to keep true; the alternative, a new
column for the previous status, needs a migration. The restore line is a log record for something that cost
nothing, but it is the only way to see in Railway that a re-queued row was looked at.

## 4. Decision: the summary line gets `requeued`

ADR-035 §2 format, one field appended:

`... inserted=%s published=%s publish_failed=%s requeued=%s`

| Field | Meaning now |
|---|---|
| `requeued` | Rows set back to `pending` by this call; a number on every path (0 when none) |
| `had_row` | Ids dropped **because of** their row: `explained`, `pending`, or any row when `reason=live`. A re-queue candidate is no longer counted here |
| `cut_upload_cap`, `cut_daily_cap` | Candidates cut, new and re-queue together |
| `published` | `inserted + requeued − publish_failed` |
| `publish_failed` | Over new and re-queued rows |

`outcome=enqueued` when `inserted + requeued > 0`; the other codes and the level rule do not change.
`offered ≥ unknown_episode + had_row + cut_upload_cap + cut_daily_cap + inserted + requeued`.

The production case of §1 then reads `had_row=0 cut_upload_cap=56 inserted=0 requeued=20 outcome=enqueued` on the
first upload after the deploy (default per-upload cap 20, `settings.py:37`; by the code, not measured).

## 5. `wipe_tenant_data` and `anomaly_episodes`: not changed here

Recommendation: **no, out of scope.** Reasons:

- It is a product decision about what "clear data" means, not part of this defect. Stable ids across a re-upload
  are what make the stored explanation and its hash reusable; deleting episodes on a wipe would spend provider
  calls again for every wipe and re-upload of the same file.
- The wipe is greenhouse-scoped for readings but already tenant-wide for two tables (`:171-186`); adding a table
  needs its own look at scope, at live-path episodes and at the response contract.

What stays true and is worth a separate question: after a wipe the episode list still shows episodes whose
readings are gone, with their explanations.

## 6. Known limits

- **Rows that stay `unknown` keep their place in the queue.** Re-queue order is severity, as the brief sets it. A
  row that is `unknown` again (the model's own answer, or a validator rule) is a candidate on every later upload
  and, being among the most severe, takes one of the per-upload slots each time, at no provider cost. When the
  number of such rows reaches `LLM_EXPLAIN_MAX_PER_UPLOAD`, less severe `failed` rows are never reached. Rows
  that fail the same way every time (`egress_violation`) do the same. Visible in the log as uploads with
  `requeued>0` followed only by `reason=evidence_unchanged` lines. Remedies, none in this task: raise the cap
  for a catch-up, or order re-queue candidates by least recently updated (question 1).
- **A re-queued row shows `pending`, then its old state again** when the evidence did not change. Between the two
  the UI shows "pending" for an episode that had "unknown".
- **Repeated uploads build the pack again** for each re-queued row (DB reads in the worker), also when nothing
  changed. No provider call, no cap unit.
- **Only uploads re-queue.** A live episode whose explanation failed stays failed.

## 7. Open questions for Eugene

1. If production shows the first limit of §6: order re-queue candidates by `updated_at` ascending instead of
   severity? It gives every row a turn; new rows would still go first. Recommendation: yes, as a follow-up once
   the log shows it.
2. Should a full wipe remove the greenhouse's episodes (§5)? Recommendation: decide separately; not needed for
   this fix.

## 8. Task structure

One task, `F1-FIX-REQUEUE` (backend-engineer), from `origin/main`, independent: `explain_enqueue.py`,
`llm_explain_consumer.py` and their two test files (CLAUDE.md: a worker may carry the tests of its own change; the
brief asks for it). No qa task: both test files already exist, both are named in the scope, and the change and
its tests cannot be verified apart (the mutation checks need both).

## 9. Consequences

- The first uploads after the deploy re-drive the dead rows, at most `LLM_EXPLAIN_MAX_PER_UPLOAD` per upload and
  within the daily cap. Each re-driven row with changed or missing evidence hash costs one provider call.
- `had_row` in the summary line no longer includes `failed` and `unknown` rows on an upload (ADR-035 §4, second
  bullet, reads accordingly).
- A new outcome reason, `evidence_unchanged`, appears on `worker.llm_explain`.
- No migration, no new setting, no API change. `created_at` of a re-queued row moves (§2).
