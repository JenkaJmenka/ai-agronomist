# ADR-037: An upload re-queues an `unknown` row only when its evidence changed

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-036 §2 (re-queue; the `unknown` rule and the order are amended here), §3 (consumer restore: kept),
  §4 (summary line: fields added), §6 first limit and §7 question 1 (answered here); ADR-035 §2 (summary line);
  ADR-031 §1, §4, §8 (savepoints, daily cap, `db_guard`)
- Tasks: backend-engineer `F1-FIX-REQUEUE2`

**What was read, what was not run.** Code references were read on the working tree on 2026-12-10. The architect has
no shell: nothing was executed and the tree was not compared with `origin/main`. The production figures in §1 are
quoted from the goal brief; rows and logs were not read here.

## 1. Problem

Production, 2026-12-10, after PR 256 (ADR-036): three more uploads of the Connext CSV (76 episodes, per-upload cap
20) gave about 3 new explanations each. Page counts cause/unknown/stuck: 12/39/18 → 15/36/18 → 18/33/18.
`calls_today` rose 16 → 36 → 45. Most re-queued rows ended `status=unknown reason=evidence_unchanged`.

Why, in the code:

- Every `unknown` row of an offered id is a re-queue candidate on every upload
  (`src/api/services/llm/explain_enqueue.py:60`, `:314-316`).
- Candidates are cut to the per-upload cap in offered order, most severe first (`:318`, `:323-324`).
- The consumer then finds the stored hash equal to the current one and restores the stored answer without a
  provider call (`src/workers/llm_explain_consumer.py:130-139`).

So the same most-severe `unknown` rows take the 20 slots on every upload and the rows behind them never get a turn.
This is the first limit of ADR-036 §6.

## 2. Decision: the enqueue compares the evidence hash before it re-queues an `unknown` row

On `reason="upload"`, per offered id:

| Existing row | What the enqueue does |
|---|---|
| none | inserts a `pending` row (unchanged) |
| `failed` | re-queues, always (ADR-036 §2, unchanged; the hash is not looked at) |
| `unknown`, stored `evidence_hash` is NULL | re-queues, no pack build (nothing to compare with) |
| `unknown`, stored hash ≠ hash of a freshly built pack | re-queues |
| `unknown`, stored hash = hash of a freshly built pack | **nothing**: no write, no message, no cap slot, no daily slot |
| `explained`, `pending` | nothing (unchanged) |

`reason="live"`: unchanged, and no pack is built.

**Order.** Ids without a row, then `failed` rows, then changed `unknown` rows; offered order inside each group.
(ADR-036 had `failed` and `unknown` in one group.)

**How the hash is computed.** Exactly as the consumer does (`llm_explain_consumer.py:125-130`):
`evidence_hash(build_f1_evidence(...).to_json())` (`src/api/services/llm/evidence.py:166`,
`src/api/services/llm/types.py:150-154`, `:192-193`). The stored value is the row column
`episode_explanations.evidence_hash` (`src/db/models.py:943-945`), written only together with a provider answer
(`llm_explain_consumer.py:182-184`). The existing-row read (`explain_enqueue.py:303-312`) gains the column; no
new query for it. The builder takes no clock reading, so the API and the worker get the same hash for the same
stored data. The upload's own readings are committed before the enqueue (`src/api/services/cold_run_upload.py:421`,
`src/workers/upload_consumer.py:699`), so the pack sees them.

**Cost and its bound.** One pack build is five SELECTs (`evidence.py:171`, `:213`, `:247`, `:274`, `:297`); one of
them reads the raw rows of at most 48 h (`:40-41`, `:229-232`). Builds per call are bounded three ways:

1. *Lazy.* An `unknown` row is compared only while a slot is free: after the new ids and `failed` rows that pass
   the caps have taken theirs, and only until the per-upload cap and the daily filter are full. A call whose
   slots are filled by new and `failed` rows builds no pack.
2. *Hard bound.* At most `_MAX_EVIDENCE_CHECKS = 60` builds per call (a module constant, three times the default
   per-upload cap). Rows not reached are left alone and counted (`unknown_unchecked`, §3).
3. Never more than the number of offered `unknown` rows that have a stored hash.

So a call costs at most 60 builds = 300 SELECTs, on the caller's session, inside the upload request on the
synchronous path. The production tenant has 39 `unknown` rows, all within the bound.

**Isolation.** Each comparison runs in its own SAVEPOINT inside the insert phase. If a build raises, that
savepoint is rolled back, one WARNING is logged, the row is left alone and counted in `unknown_unchecked`; the
other candidates go on. A pack that cannot be built must not stop the enqueue of the whole upload.

**Caps and counts.** The pending count and `calls_today` are read once, before any comparison and any write, and
only when a candidate (new, `failed` or `unknown`) is left. An `unknown` row reached when no slot is free is not
compared and is counted in the cap that is full (`cut_upload_cap` first, else `cut_daily_cap`), so the outcome
codes and the WARNING level of ADR-035 keep working.

**Not changed.** The re-queue UPDATE (WHERE with tenant, ids, `status IN ('failed','unknown')`; SET `status`,
`error`, `created_at`; RETURNING), the publish loop, the `publish_failed` phase, the outer savepoint, commit and
`db_guard` logic. **The consumer is not changed**: its restore (ADR-036 §3) is still needed for a `failed` row
that holds an answer for the current evidence (reaped, or a failed publish), and for a row whose evidence
changes back between the enqueue and the worker.

### Trade-offs

| Option | Why (not) chosen |
|---|---|
| **Compare with a freshly built pack in the enqueue, lazy and bounded (chosen)** | Exact: the same function the consumer uses. No migration, no new setting. Cost: up to 60 pack builds in the upload path; a second place that must compute the hash the consumer's way (a test pins it). |
| Publish a "check" message for each `unknown` row and let the worker compare | No cost in the upload request, but the per-upload cap cannot be applied before the comparison, the row is not `pending` so the daily filter does not count it, and a lost message leaves no trace (ADR-036 §2 trade-offs). |
| Order re-queue candidates by `updated_at` ascending (ADR-036 §7 question 1) | Gives every row a turn but still spends slots on rows that cannot change: with 30 unchanged rows and cap 20, two uploads of every three are wasted. |
| Store an input fingerprint (readings span, inventory version) and compare that | Cheap per row, but needs a new column and a migration, and a second definition of "changed" that can drift from the pack. |
| Compare eagerly (all `unknown` rows, then the caps) | Simpler counts, but builds packs when no slot is left: 50 wasted builds in the production case. |
| No hard bound | Unbounded DB work in the upload request for a tenant with many `unknown` rows. |

## 3. Decision: the summary line gets four counts

ADR-035 §2 / ADR-036 §4 format, four fields appended after `requeued`:

`... requeued=%s requeued_failed=%s requeued_unknown_changed=%s skipped_unknown_unchanged=%s unknown_unchecked=%s`

| Field | Meaning |
|---|---|
| `requeued` | unchanged: rows set back to `pending`; = `requeued_failed + requeued_unknown_changed` |
| `requeued_failed` | re-queued rows that were `failed` |
| `requeued_unknown_changed` | re-queued rows that were `unknown` (hash differs or NULL) |
| `skipped_unknown_unchanged` | `unknown` rows compared and found equal: left alone |
| `unknown_unchecked` | `unknown` rows not compared because the bound of §2 was reached or the build raised |
| `cut_upload_cap`, `cut_daily_cap` | now also count `unknown` rows not compared because that cap left no slot |
| `had_row` | unchanged (ADR-036 §4): `explained`, `pending`, any row on `live` |

All four are numbers on every path (0 when not computed). The brief asked for three; `unknown_unchecked` is added
so that a row left out by the bound or by an error is visible instead of silent.

`offered ≥ unknown_episode + had_row + cut_upload_cap + cut_daily_cap + inserted + requeued +
skipped_unknown_unchanged + unknown_unchecked` (equal unless a concurrent writer took a row).

Outcome codes and the level rule do not change. An upload that only meets unchanged rows logs
`outcome=nothing_new` with `skipped_unknown_unchanged=N`.

The production case (76 ids: 26 without a row, 30 `unknown` unchanged, 20 `unknown` changed; cap 20; by the code,
not measured): upload 1 inserts 20, builds no pack; upload 2 inserts 6 and re-queues 14 changed rows; upload 3
re-queues the last 6; from then on `nothing_new`, `skipped_unknown_unchanged=30`.

## 4. Known limits

- **`failed` rows that fail the same way each time still take slots**, now ahead of every changed `unknown` row.
  A row that ends `failed` again without a new answer (`egress_violation`, `llm_disabled`, `daily_cap`, retries
  exhausted) is re-queued on every upload, as the brief keeps ADR-036 for `failed` rows. With N such rows, only
  `cap − N` slots per upload reach the changed `unknown` rows. See question 1.
- **The bound can hide a changed row.** With more than 60 unchanged `unknown` rows ahead of it in severity order,
  a changed row is never compared. Visible as `unknown_unchecked>0` on every upload.
- **A full daily cap is logged at WARNING** also when the only rows cut are `unknown` rows that would have been
  found unchanged; they are not compared once no slot is free.
- **`LLM_MAX_SERIES_LEN` must be equal in the API and the worker** (`evidence.py:169`). If it differs, the enqueue
  sees every `unknown` row as changed and the consumer restores it: the behaviour before this ADR, no wrong
  answer.
- **A changed `PROMPT_VERSION` or model does not re-run an `unknown` row** whose evidence is unchanged (as in
  ADR-036 §3); now such a row is not even re-queued.
- **Upload latency.** Up to 60 pack builds run in the upload request on the synchronous path.

## 5. Open questions for Eugene

1. The page count "stuck" stayed 18 over the three uploads. If those are `failed` rows that fail again on every
   upload, they will take 18 of the 20 slots under the order of §2. The worker log shows their `reason=`.
   Recommendation: read it before or right after the deploy; if they repeat, a follow-up puts `failed` rows whose
   last error needs no new provider answer behind the changed `unknown` rows, or fixes their cause.
2. Is 60 comparisons per upload the right bound? Recommendation: keep it until a log shows `unknown_unchecked>0`.

## 6. Task structure

One task, `F1-FIX-REQUEUE2` (backend-engineer), from `origin/main`, independent: `explain_enqueue.py` and the two
existing test files. `llm_explain_consumer.py` is not in the scope because it does not change (§2). No qa task:
both test files exist, CLAUDE.md lets a worker carry the tests of its own change, the brief asks for it, and the
mutation checks need code and tests together (as ADR-036 §8).

Two existing tests state the ADR-036 behaviour this ADR replaces and are edited by the task, nothing else:
`test_upload_requeue_end_to_end` (`tests/workers/test_llm_explain_consumer.py:600-642`: it expects an unchanged
`unknown` row to be re-queued) and one clause of `test_summary_line_requeued_counts`
(`tests/api/llm/test_explain_enqueue.py:735`: the line no longer ends with `requeued=1`).

## 7. Consequences

- An upload spends its cap and the daily filter only on ids whose explanation can change, plus `failed` rows.
- An unchanged `unknown` row no longer flips to `pending` and back (ADR-036 §6, second limit, is gone for these
  rows) and the worker no longer builds its pack on every upload; the API builds it instead, bounded.
- The summary line has four more fields; a parser that reads key=value pairs is unaffected.
- No migration, no new setting, no API change, no consumer change.
