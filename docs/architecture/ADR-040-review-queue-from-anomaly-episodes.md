# ADR-040: Feed the Operator Feedback review queue from anomaly episodes

- Status: Proposed (plan only). Eugene chose the direction on 2026-12-10: "feed the que from the episodes" (option 1).
- Date: 2026-12-10
- Author: architect
- Tasks: RQ-1, RQ-2, RQ-3, RQ-4 in `.agents/tasks.json`
- Touches: ADR-014 (table row 23, OQ5), ADR-018 §6, §7 (episode rows and explanations), ADR-013 §4 (drift labels)

## 1. Finding

The Operator Feedback page lists `Incident` rows only:
`web/features/feedback/hooks/useReviewQueue.ts:40-44` calls
`GET /api/incidents/open` (`src/api/routes/incidents.py:213-227`), which reads
`Incident.resolved IS FALSE` (`src/db/incident_memory.py:283-300`).

`Incident` rows are written only by the comprehensive pipeline (live enrichment,
`src/live/enrichment.py:192-251`, and `/api/inference/batch`). Upload writes none
(ADR-014 table row 23; OQ5 "No `Incident` rows for upload. Open"). So for an
upload-only site (tenant_1: gh_A, gh_B, gh_C) the queue is empty, while the
Anomalies page shows 69 episodes (figure from the goal brief, not measured here).

What upload does write: one `anomaly_episodes` row per rule-detector episode and
per stuck fault (`src/api/services/anomaly_episode_writer.py:197-279`, `:301-399`),
with a stable id that a re-upload keeps (upsert on the natural key, `:53-57`;
no code path in `src/` deletes these rows). The LLM explanation hangs on that id
(`episode_explanations.episode_id`, `src/db/models.py:919-973`).

Today's verdict path, `POST /api/feedback/mark-anomaly`
(`src/api/routes/feedback_integrated.py:91-199`), needs an `Incident`: it tags
it, resolves it, feeds the active learner (`orch.observe`, `:131-140`, which can
auto-retrain, `src/models/active_learner.py:177-188`) and the online learner
(needs `Incident.sequence` or `.embedding`, `:38-88`).

## 2. Decisions

### 2.1 Queue source: persisted `anomaly_episodes` rows, not the page's query-time episodes

The queue lists `AnomalyEpisodeRecord` rows (`src/db/models.py:685-916`).

Why not the episodes the Anomalies page shows: those are grouped on every
request from flagged `sensor_readings` by (channel, detector, direction) and
have no identity (`src/api/services/anomaly_episode_service.py:1-45`). A verdict
needs a key that survives a reload and a re-upload. The persisted row has one,
and the page already joins to it (`record_id`, `:174-283`).

Trade-off, stated so nobody expects 69: the queue count will differ from the
page's episode count. A persisted row has no direction split, merges touching
spans of one (channel, detector) (`anomaly_episode_writer.py:338-347`), and does
not exist for `lstm`-only episodes (`:282-284`). RQ-4 pins the relation on the
test fixture: every `record_id` the page shows is in the queue.

To see the real number before the work starts (read-only, for whoever has
database access; not run by the architect):

```sql
SELECT greenhouse_id, count(*) FROM anomaly_episodes
WHERE tenant_id = 'tenant_1' AND path = 'upload'
  AND (source IS NULL OR source NOT LIKE 'synthetic:%')
GROUP BY 1;
```

### 2.2 Which rows are in the queue

A row is a queue item when all hold:

| Rule | Why |
|---|---|
| `path = 'upload'` | See 2.4: live events already reach the queue as `Incident`; drift-watch rows have their own label flow (`POST /api/drift-watch/feedback`, `src/api/routes/drift_watch.py:356-419`), which drives the ADR-013 alert gate. A second label store for them would split that gate's input. |
| `source` is NULL or does not start with `synthetic:` | Inject-test rows are not operator work (ADR-010; same filter as `anomaly_episode_service.py:525-528`). |
| no row in `episode_verdicts` for it | "Open" means: no operator verdict yet. |

Ongoing episodes (`is_ongoing`) are included: the operator can judge a fault
that has not ended. Stuck-fault rows are included (their writer sets no `path`,
so the column default `'upload'` applies, `src/db/models.py:868-872`).

### 2.3 Verdict store: new table `episode_verdicts`, migration `038`

One row per episode, primary key `episode_id` with a foreign key to
`anomaly_episodes.id` (`ON DELETE CASCADE`), the same shape as
`episode_explanations` (migration 035). Columns: `tenant_id`, `greenhouse_id`,
`verdict` (`confirmed_anomaly` | `false_positive`, the two strings the Incident
tags already use, `feedback_integrated.py:34-35`), `operator_id`,
`operator_confidence`, `pattern_type_observed`, `actual_root_cause`,
`created_at`, `updated_at`. A second verdict on the same episode overwrites the
first.

Alternatives:

- **Columns on `anomaly_episodes`.** One table less, one join less. Rejected:
  three writers upsert that table with explicit column lists (upload, live sink,
  drift alerts); a verdict is operator data with its own author and time, and
  keeping it out of the detectors' table means no writer can ever overwrite it
  and no detector migration touches it.
- **Natural key instead of the id** (as `drift_watch_feedback` does,
  `src/db/models.py:1003-1050`). That table needs it because a backfill deletes
  and recreates drift episodes. Nothing deletes `anomaly_episodes` rows, and a
  re-upload keeps the id, so the id is enough and the cascade keeps the table
  clean if a delete is ever added.
- **Write an `Incident` per upload episode** (so the old path works unchanged).
  Rejected: `Incident` requires a sequence and a latent embedding
  (`src/db/models.py:234-248`, both NOT NULL) that upload rule episodes do not
  have; fabricating them would poison similar-incident search. This is the part
  of OQ5 that stays open.

Head on the tree read on 2026-12-10 is `037` (`alembic/versions/037_llm_daily_usage.py:16-17`).
The worker stops if `alembic heads` shows anything else.

Single-replica safety: the migration only creates a new table and one index. No
existing row or column changes, old code never reads the table, and the foreign
key takes only a short lock on `anomaly_episodes`. Nothing here needs or
suggests a second API replica.

### 2.4 Merging with `Incident` rows: two disjoint sources, no matching step

The queue is the union of (a) open `Incident` rows, exactly the filter of
`list_open_incidents`, and (b) open upload episode rows per 2.2. These cannot
describe the same event: upload writes no `Incident` (ADR-014 row 23), and the
pipelines that write `Incident` write no `path = 'upload'` episode row. So no
duplicate can arise and no matching rule is needed.

The alternative, also listing `path = 'live'` rows and dropping those that have
an `Incident`, was rejected for now. The live scorer writes both for one event
(`src/live/scoring.py:591-605`), but nothing persists the link: the episode id
and the incident id meet only in an SSE event (`src/live/enrichment.py:238-250`).
Matching by time is not safe either: `Incident.detected_at` is the wall clock at
store time (`src/db/incident_memory.py:116`), the episode's `onset_ts` is the
reading's timestamp, and readings can be replayed or future-dated.

Known gap, accepted: a live episode opened on a rules-only tick (no model, so no
explain run, `scoring.py:597-605`) has no `Incident` and stays out of the queue,
as today. Open decision 1.

### 2.5 One new read endpoint and one new verdict endpoint; the old ones stay

- `GET /api/feedback/review-queue?tenant_id=&greenhouse_id=&limit=` returns
  `{items, open_count}`. Each item has `kind` (`incident` | `episode`), `id`,
  `tenant_id`, `greenhouse_id`, `detected_at` (Incident `detected_at`; episode
  `onset_ts`), and per kind: for incidents `anomaly_score`, `fault_type`,
  `root_cause`, `root_cause_details`; for episodes `end_ts`, `anomaly_score`
  (= `peak_score`, may be null), `fault_type`, `channel`, `detector`,
  `severity`, `is_ongoing`, and the explanation summary below. Newest first,
  `limit` default 100, maximum 200. `open_count` is the uncapped number of open
  items, so the page can say "showing 100 of 131". Not cached: a labelled item
  must be gone on the next read.
- `POST /api/feedback/episode-verdict` with `tenant_id`, `episode_id`,
  `is_true_anomaly`, `operator_id`, `operator_confidence`,
  `pattern_type_observed`, `actual_root_cause`. 404 when the tenant has no such
  episode (another tenant's id answers the same 404); 409 when the row is not
  one the queue can list (2.2); otherwise upsert and 200.

`GET /api/incidents/open` and `POST /api/feedback/mark-anomaly` do not change.
The old Streamlit page still calls the first
(`src/dashboard/services/api_client.py`), and incident verdicts keep their
learner behaviour.

Alternative rejected: extend `GET /api/incidents/open` to return both kinds. It
would change the response type of a route with a second consumer, and
`IncidentResponse` carries the full `sequence` (`src/api/schemas/incidents.py:115-117`),
which the queue never shows. The new route leaves `sequence` and `embedding`
unloaded.

Sort note: `detected_at` mixes wall-clock time (incidents) with data time
(episodes). A site has in practice one kind or the other; on a mixed site the
order is approximate. Accepted.

### 2.6 What an episode verdict does downstream: it stores the label, nothing else

The verdict endpoint writes the `episode_verdicts` row. It does **not**:

- call the active learner (`orch.observe`), so it never counts toward
  `ACTIVE_LEARNING_MIN_QUALITY_LABELS` and **can never trigger an auto-retrain**;
- call the online learner;
- touch `Incident`, `LearningState` or the in-process anomaly metrics.

Reasons:

1. No rule allows it. ADR-014 gives the learner and `LearningState` to the
   `/comprehensive` path only (table row 23, "explain" stage §113-114); no ADR
   lets upload episodes drive learning.
2. The inputs are missing. The online learner needs a sequence or an embedding;
   an episode row has neither. The active learner's Phase 1 retrain tunes the
   comprehensive pipeline's configuration from `sequence` and `detector_scores`
   (`feedback_integrated.py:127-140`); an upload episode comes from the upload
   rule detectors, which that configuration does not govern. Labels without
   those inputs would move the retrain counter toward a retrain that cannot use
   them.
3. A stored label loses nothing: if Eugene later decides to learn from episode
   verdicts (open decision 2), the rows are there.

Visible consequence: the "Learning progress" card on the page does not move
when an episode is labelled. The UI says so next to the confirmation (RQ-3).

### 2.7 The LLM cause line is in the queue item

It is cheap: the episode query left-joins `episode_explanations` on the primary
key, the same join the Anomalies page does (`anomaly_episode_service.py:210-233`).
Items carry `explanation_status`, `likely_cause_label`,
`explanation_confidence`; the UI reuses `ExplanationLine`
(`web/features/anomalies/components/ExplanationLine.tsx`) as static text. No LLM
call is made by the queue.

### 2.8 Query budget

The queue endpoint runs at most four statements whatever the number of items:
two lists (incidents; episodes with explanation and verdict joins) and two
counts. RQ-1 pins this with a statement-count test (ADR-021 is the precedent
for the episode list).

## 3. Task plan and delivery order

| Task | Owner | Base | What |
|---|---|---|---|
| RQ-1 | backend-engineer | origin/main | Migration 038, model, the two endpoints, their tests |
| RQ-2 | frontend-engineer | agent/RQ-1 | Regenerate `web/openapi.json` and `api-types.gen.ts` (the openapi-drift check fails RQ-1 alone) |
| RQ-4 | qa-engineer | agent/RQ-1 | End-to-end test through the real upload path |
| RQ-3 | frontend-engineer | origin/main | Queue UI for both kinds, verdict routing, e2e and unit tests |

RQ-1 and RQ-3 are independent and can run in parallel: RQ-3 builds against the
contract of §2.5 with a mocked BFF and zod, not against generated types. RQ-2
and RQ-4 are stacked on `agent/RQ-1`, start after its verifier PASS, and ship in
the same PR as RQ-1.

**Merge order: the PR with RQ-1, RQ-2 and RQ-4 first, then RQ-3.** If the UI
reaches production first, the Feedback page calls a route that does not exist
yet and shows its error state.

## 4. Open decisions for Eugene

1. **Live episodes without an `Incident` in the queue?** Recommendation: not
   now. It needs a persisted link between the live episode row and its
   `Incident` (a backend and live change), and the finding is about upload-only
   sites. Plan it only if live rules-only episodes turn out to matter.
2. **Should episode verdicts feed learning?** Recommendation: no, store the
   label only (§2.6). Revisit when there is a defined use: for example a
   false-positive rate per upload rule detector computed from
   `episode_verdicts`, which needs no learner at all.
3. **Order and size of the queue.** Planned: newest first, 100 items, with the
   total shown. Alternative: most severe first. Recommendation: newest first;
   it matches the incident queue and needs no severity ranking for incidents.
4. **Seeing or undoing a verdict.** Planned: a labelled episode leaves the
   queue; a second POST overwrites; no screen shows past verdicts and there is
   no delete. Recommendation: accept for now, and as a follow-up show the
   verdict as a chip on the Anomalies page episode (one more field on the
   existing `record_id` join). Not planned to task level.
5. **Old incident-only endpoint.** `GET /api/incidents/open` stays for the
   Streamlit page (`src/dashboard/`, no owner). Recommendation: leave it.
6. **`operator_id` is free text** (the form's default is `operator_1`,
   `web/features/feedback/components/VerdictForm.tsx:19`), as for incident
   verdicts. Recommendation: keep; an authenticated operator identity is a
   separate topic.

## 5. Not read, not measured

- The architect has no shell: nothing was run. The figure 69 and the tenant and
  greenhouse names come from the goal brief. The number of `anomaly_episodes`
  rows per site is unknown (query in §2.1).
- `alembic heads` was not run; head `037` is from reading the files on the
  working tree. `origin/main` was not compared with the working tree.
- Not read: `src/api/services/orchestrator_registry.py`, the comprehensive
  pipeline's incident write (its location was not found under `src/models/`;
  the statement that only it writes `Incident` is from the goal brief and
  ADR-014), `scripts/dump_openapi.py`, how the deployment runs `alembic upgrade`.
- That `tests/fixtures/native_dec_stuck_fault.csv` yields at most 200 persisted
  episode rows (RQ-4 reports the number and stops if it is larger).
