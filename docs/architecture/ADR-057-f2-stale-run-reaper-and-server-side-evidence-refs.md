# ADR-057: F2 follow-up — stale mapping runs are reaped, and the API returns the evidence ref map

- Status: Proposed (architect, 2026-12-11). Amends ADR-041 §5.6 (the `GET /runs` response gains two fields).
  Amended by ADR-060 (2026-12-14): the race bullet of D1 is corrected, and the reaper gets a partial index.
- Date: 2026-12-11
- Source: code review of F2-9 (`docs/review/agent-F2-9.md`, notes N1 and N2), worker report
  `tasks/done/worker-F2-9.json` (both notes left for the architect: they need backend changes).
- Tasks: F2-13 (backend-engineer), F2-14 (frontend-engineer, stacked on `agent/F2-13`). They ship as **one PR**:
  F2-13 changes the OpenAPI schema, and the openapi drift check (`.github/workflows/openapi-drift.yml`) needs the
  regenerated `web/openapi.json` and `web/lib/api-types.gen.ts` in the same PR.
- Gate: both must be on `main` before `LLM_F2_ENABLED` is turned on in production (review verdict).

## 1. Facts this decision rests on (read 2026-12-11 in the main checkout)

- A pending mapping run is cleared **only** inside `POST /runs`: `_create_run_locked`
  (`src/api/services/channel_mapping_service.py:189-216`) sets pending runs older than
  `LLM_PENDING_MAX_AGE_SECONDS` to `failed` / `stale_pending`. `GET /runs` (`src/api/routes/channel_mapping.py:121-136`)
  does not. The F1 reaper (`src/api/services/llm/pending_reaper.py:27-79`) touches only `episode_explanations`.
- The web UI disables "Suggest roles (AI)" while the newest run is pending and polls every 5 s (F2-9 spec). A run
  whose message is lost, or whose worker dies before the terminal hook, therefore blocks the greenhouse forever: the
  one call that would clear it is the one the UI forbids (N1). The runbook states the gap
  (`docs/runbooks/llm-gateway.md:374-380`).
- The F1 reaper loop is started from the API lifespan when `LLM_ENABLED` is on
  (`src/api/main.py:196-213`), cancelled at shutdown (`:241-250`), and sleeps
  `LLM_PENDING_REAP_INTERVAL_SECONDS` (default 600) between runs (`settings.py:41`, `:62`).
- The worker stores the exact pack sent: `channel_mapping_runs.evidence` = `MappingEvidencePack.model_dump(mode='json')`
  (F2-7 spec; model `src/db/models.py:1488`). Each target and context item carries `ref` and `channel_key`
  (`src/api/services/llm/types.py:186-201`); refs are `ev1..evN`, targets first, then context
  (`src/api/services/llm/f2_evidence.py:92-115`).
- `list_runs` defers `evidence` and `raw_output` (`channel_mapping_service.py:315`) and `_run_dict` returns explicit
  fields only (`:281-299`). The web client instead rebuilds the pack order from the run and the *current* channel
  list, with `PACK_ITEM_CAP = 8` hard-coding the env-configurable `LLM_MAX_SERIES_LEN`
  (`web/features/coverage/lib/mapping-refs.ts:26`, `:46-75`). Any change after the run to a context-eligible
  channel, or to the setting, silently shifts refs to a **wrong** channel (N2).

## 2. Decisions

**D1. Stale mapping runs are reaped by the existing F1 reaper loop, not by `GET /runs`.**
A new `reap_stale_mapping_runs(now=None) -> int` in `src/api/services/llm/pending_reaper.py` mirrors
`reap_stale_pending`: cutoff `now - LLM_PENDING_MAX_AGE_SECONDS`; list distinct `tenant_id` of pending runs older than
the cutoff; one UPDATE + commit per tenant, filtered by `tenant_id`, `status == 'pending'` and `created_at < cutoff`;
sets only `status='failed'`, `error='stale_pending'` (the same reason `create_run` writes, so the runbook and the UI
error map need no new code); a failing tenant is logged and does not stop the others. `pending_reaper_loop` calls
both reapers on every tick, each in its own `try`, so a failure of one never skips the other.
`src/api/main.py` does not change: the task is already started where F1's is, under the same switch.

- Why not reap in `GET /runs`: GET is polled every 5 s by every open page; a write on a read path adds a commit to
  every poll and makes the endpoint's statement count (pinned by `test_get_runs_statement_count_constant`) depend on
  data. The loop already exists, runs once per process (single replica, ADR-009 §0.3), and needs no new setting.
- Why not "let the UI start a run when the pending one is older than an exposed threshold": it leaves the run
  `pending` in the database, puts a backend time rule into the client, and still depends on a POST to clean up.
- Cost: a stuck run is cleared at most `LLM_PENDING_MAX_AGE_SECONDS + LLM_PENDING_REAP_INTERVAL_SECONDS` after it was
  created (70 min with defaults), during which the UI keeps polling. Accepted; the POST-time sweep stays as is.
- Cost: the reaper runs only while `LLM_ENABLED` is on at the API. With it off, F2 is off too
  (`f2_enabled`, `channel_mapping_service.py:109-111`), the section is hidden (`enabled: false`), and the next
  start-up with it on reaps the backlog. Accepted.
- Race, the same as with today's POST sweep (*corrected 2026-12-14, ADR-060 D4; the first version said the worker
  "may still write its outcome afterwards", which the code does not allow*): a worker that loaded the run before
  the reap may still be waiting for the provider when the run is reaped. Its outcome is then **not** written: every
  consumer write is conditional on `status == 'pending'` (`src/workers/llm_map_consumer.py:67-79`, `:200-213`,
  `:251-260`), so the late outcome is dropped with the log line `llm_map outcome dropped run=… : run no longer
  pending`, no proposals are stored, and the run stays `failed` / `stale_pending`. The cost of the race is one
  provider call whose answer is discarded; the operator starts a new run. A message that arrives after the reap is
  ignored at load (non-pending run), so a reaped run never calls the provider.

**D2. `GET /runs` returns, per run, `evidence_ref_keys: {ref: channel_key} | null`, built from the stored pack.**
`list_runs` stops deferring `evidence` (same single statement, so the statement count is unchanged) and builds the
map in Python from `evidence["targets"]` then `evidence["context"]`, keeping only items that are dicts with a string
`ref` and a string `channel_key`. `null` when `evidence` is null or not a dict (pending, `no_targets` before a pack,
publish/daily-cap failures). Nothing else of the pack leaves: no `stats`, `vendor_field`, `role`, `status` or hash.
The channel keys are the operator's own column names, already returned in `channel_keys` and in the channels list.
`POST /runs` returns the new run with `evidence_ref_keys: null`.

- Why a map, not the whole context list: the UI needs only ref → key, and the map is what the validator already
  checks the answer against. Smaller payload, no new fields to keep out of the egress review.
- Why not a new column filled by the worker: needs a migration and a worker change for data the row already holds.
- Cost: loading `evidence` for up to `limit` (≤ 50) runs. A pack holds at most 2 × `LLM_MAX_SERIES_LEN` items with a
  handful of numbers each; accepted for a list capped at 50 and polled only while a run is pending.

**D3. `GET /runs` also returns `pack_item_cap: int | null` = the current `LLM_MAX_SERIES_LEN` (null when the
LLM settings are malformed, the same case that answers `enabled: false`).** It is informational: the UI may say how
many unclassified channels one run covers (`create_run` truncates targets to it, `channel_mapping_service.py:232`).
The client never uses it to resolve refs; a ref missing from `evidence_ref_keys`, or a run whose map is null, shows as
"other channel". No client-side rebuild remains.

## 3. Contract (amends ADR-041 §5.6)

```
GET /api/greenhouses/{gh}/channel-mapping/runs?tenant_id&limit
200 {
  "enabled": bool,
  "pack_item_cap": int | null,
  "runs": [ { ...existing run fields..., "evidence_ref_keys": {"ev1": "<channel_key>", ...} | null,
              "proposals": [...] } ]
}
```

`evidence`, `evidence_hash` and `raw_output` are still never returned.

## 4. Consequences

- Runbook `docs/runbooks/llm-gateway.md:370` and `:374-380` change in F2-13 (the reaper now clears stuck runs).
  CLAUDE.md lets a task add to its own area's runbook when the task says so; F2-13 does.
- `web/features/coverage/lib/mapping-refs.ts` loses `PACK_ITEM_CAP`, the role order and the rebuild (F2-14).
  Review F2-9 F2 (context shift) can no longer happen.
- Old runs keep working: every run the worker wrote has `evidence`, so their maps appear without a backfill.
