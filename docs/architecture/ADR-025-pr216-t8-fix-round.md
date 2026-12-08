# ADR-025: T8 fix round from the PR #216 code review (explanation scope, empty state, polling)

- Status: Accepted (2026-12-08, Eugene's goal brief: V1, V2 required; V3, V4, V5, V7 folded in; V6 and V8–V12
  recorded as follow-ups). Amended 2026-12-08 (Eugene: apply the remaining PR #216 notes in this PR): V6, V9,
  V10 and V12 are in scope as T21 and T22 (§5.1); V8 stays a pointer.
- Date: 2026-12-08
- Deciders: architect (for Eugene)
- Source: `docs/review/claude-project-thread-x2tyku.md` (code-reviewer, PR #216 = T8 + T17 + T19 on
  `claude/project-thread-x2tyku`, verdict NEEDS FIXES for T8 only; copy at
  `/mnt/project-files/reviews/pr-216-code-review.md`). Findings use the review's prefix **V**.
- Related: ADR-018 §7.2 (detail endpoint), §8 (explanation UI); ADR-020 (no answer or provider text where it does
  not belong); ADR-024 (PR #213 follow-ups; F1-c pointers).
- Tasks: T8 gets a FIX ROUND in `.agents/tasks.json` (status back to `todo`, `passes: false`). Amendment (§5.1):
  T21 (frontend-engineer, V6 + V12) and T22 (qa-engineer, V9 + V10).

Line references were read on the working tree that holds T8's first round (branch `agent/T8`).

## 1. V1: the explanation request carries the scope

**Problem.** `fetchEpisodeExplanation` (`web/features/anomalies/api/explanation.ts:65-77`) calls
`/api/bff/anomalies/episodes/{id}/explanation` with no query string. The backend route requires `tenant_id` and
defaults `greenhouse_id` to `default` (`src/api/routes/anomalies.py:205-206`). The BFF only overwrites a
`tenant_id` that is already present (`web/app/api/bff/[...path]/route.ts:33-36`), so every real call returns 422,
and a non-default greenhouse would 404. The hook's `queryKey` is `["episode-explanation", recordId]`
(`web/features/anomalies/hooks/useEpisodeExplanation.ts:13`), so a scope switch could serve a cached row of another
greenhouse. No test could see this: the e2e route glob ignores the query
(`web/test/e2e/anomaly-explanation.spec.ts:91`) and `ExplanationDetail.test.tsx` mocks the hook.

**Decision.** `fetchEpisodeExplanation(recordId, scope, signal)` takes `{ tenant, gh }` and sends
`?tenant_id=<tenant>&greenhouse_id=<gh>`, the same two params every other anomalies fetch sends
(`web/features/anomalies/api/enriched.ts:38-46`). `useEpisodeExplanation` reads the scope from `useScope()`
(`web/lib/useScope.ts:19-25`) and the key becomes `["episode-explanation", tenant, gh, recordId]`. A vitest asserts
the request URL, and the e2e route asserts both params in `request.url()` (lesson 23: acceptance names the exact
request that reaches the code path; review V11).

**Trade-offs.**
- *Send the params from the client (chosen)* or have the BFF add `tenant_id` to every route. Changing the BFF would
  alter every route's upstream query (its comment at `route.ts:29-32` gives the reason it does not) and is outside
  the anomalies feature. The BFF still overwrites the client's `tenant_id` with the session tenant, so the client
  choosing it grants nothing.
- *Scope in the key (chosen)*: one extra fetch after a scope switch, in exchange for never showing another
  greenhouse's row.

## 2. V2: a 404 is the empty state

**Decision.** `fetchEpisodeExplanation` returns `Promise<EpisodeExplanation | null>`: `null` on 404, throw on every
other `!res.ok` (convention in `web/AGENTS.md`), parse otherwise. `ExplanationDetail` (`:150-157`) then reaches its
"No explanation is stored" branch for a stale `?explanation=` or a deleted row.

**Trade-off.** A 404 also comes back for a record of another greenhouse (the route filters by scope). Showing "no
explanation" there is correct: in the current scope there is none.

## 3. V3: poll while pending

**Decision.** `useEpisodeExplanation` adds `refetchInterval: (q) => q.state.data?.status === "pending" ? 10_000 : false`
and its comment says so. `staleTime: 0` stays.

**Trade-offs.** *Poll (chosen)* or correct the comment only. Polling makes an open "Explanation pending" dialog turn
into the answer without user action; the cost is one GET every 10 s per open dialog, and only while the row is
pending. The list's `explanation_status` keeps its normal staleness (review accepts it).

## 4. V4, V5, V7: small correctness fixes in the same files

- **V4.** Keys of the hypotheses, missing-data and checks lists (`ExplanationDetail.tsx:41`, `:111`, `:123`) are
  prefixed with the list index (`${index}:…`). The lists are static and ordered, so an index key is safe, and LLM
  output is not deduplicated.
- **V5.** For `failed`, the detail shows the fixed text "The explanation could not be generated." and never renders
  `explanation.error` (`:73`, `:87`). `error` is pipeline-internal (provider error, exception class, `publish_failed`,
  `llm_disabled`, F1-c (4)); ADR-020 keeps such text away from where it does not belong. For `unknown`, the reason
  is `unknown_reason` (row, then `result.unknown_reason`), else "No reason was recorded." *Trade-off:* the operator
  cannot tell an outage from a disabled LLM in the UI; operators of the platform read that from the logs and the
  runbook (`docs/runbooks/llm-gateway.md`). We chose this over asking the F1 consumer owner to guarantee a safe
  `error` vocabulary, which no task enforces today.
- **V7.** `useOpenExplanation` (`web/features/anomalies/hooks/useOpenExplanation.ts:6-8`) treats `.`, `..` and the
  empty string as "no open record" (returns `null` for them), so no panel opens and no request is made.
  *Trade-off:* reject only the dot segments (chosen) or enforce a record-id pattern. Upload ids are UUIDs and live ids
  are `uuid4().hex` (`src/live/scoring.py`), so a pattern would work today, but it would couple the UI to two id
  formats and silently hide a third. The dot segments are the only values that change the path.

## 5. The remaining review notes

The first version of this section kept V6 and V8–V12 out of the T8 fix round. Amendment 2026-12-08: Eugene asked
for the remaining notes to be applied in PR #216 too, so V6, V9, V10 and V12 are now in scope (§5.1). V8 stays a
pointer because F1-c is blocked. The notes are recorded here (not in ADR-024, which covers PR #213/#214) because
they come from the PR #216 review.

| Note | Decision |
|---|---|
| V6: the panel opens only once the episode list has loaded | **In scope: T21.** Render one `ExplanationPanel` outside the loading, error and empty branches of `EpisodeTable` (today `:130-150` return early without it, and it is rendered twice, `:159-161` and `:266-268`), so `?explanation=` opens the panel at once. The detail fetch does not depend on the list |
| V8: live `end_ts` now ends `RULE_EPISODE_QUIET_TICKS` before the close | **Pointer for F1-c (unchanged).** When F1-c is next re-planned, its live settle check (spec (4), today `now - onset_ts < LLM_LIVE_SETTLE_SECONDS`) must measure from the row's closing write (`is_ongoing` false / `updated_at`), not from `end_ts`. F1-c is blocked on ADR-016 P1b, so its spec is not edited now |
| V9: bare `dict` in `tests/live/test_live_episode_store.py:432`, `:434` | **In scope: T22.** `dict[str, Any]` (`Any` is already imported; the file uses it at `:302`, `:353`) |
| V10: `test_observed_keeps_peak_without_write` sleeps 50 ms | **In scope: T22.** Assert `sink._queue.qsize() == 1` right after `observed()`, replacing the poll-and-sleep loop (`:441-446`) |
| V11: no test of the T8 fetch URL | **Closed by the T8 fix round** (§1) |
| V12: `page.url()` read once in `anomaly-explanation.spec.ts` | **In scope: T21.** Correction: deferring V12 was the orchestrator's brief, not Eugene's decision; the first version of this row said otherwise. After the T8 fix round the Esc test already uses `await expect(page).not.toHaveURL(/explanation=/)` (`:137`); the one remaining read is `expect(page.url()).toContain(...)` in the reload test (`:142`), which becomes `await expect(page).toHaveURL(...)` |

### 5.1 Decisions for the amendment

- **Two tasks, split by owner.** V6 and V12 touch `web/` (frontend-engineer); V9 and V10 touch one test file under
  `tests/` (qa-engineer). One task never spans two owners.
- **No `depends_on`, `base_ref` = `claude/project-thread-x2tyku`.** The code they change (T8's panel and spec, T17's
  `observed()` test) is on the PR #216 branch, not on `origin/main`, so a `depends_on` on T8 or T17 would block
  dispatch until PR #216 merges, which defeats "in this PR". Both tasks verify against that branch.
- **V6: one panel after the branch, not a copy in each branch.** *Chosen:* compute the list body (skeleton, fallback,
  error, empty or table) and return it together with a single `ExplanationPanel` when `openRecordId` is set.
  *Rejected:* adding the panel to the loading and error branches too, which would make four copies (review
  "Code duplication" already counts two). The `md:pr-[29rem]` padding of the table stays on the table container:
  the skeleton and error text are short, so the panel overlapping their right edge on md+ is acceptable.
  *Trade-off:* the panel can now be open over a skeleton or an error message; that is the point of V6 (the detail
  fetch is independent of the list).
- **V10: deterministic queue check.** `opened()` and `observed()` are synchronous and the drain task cannot run
  before the test's next `await`, so `qsize() == 1` right after `observed()` is exact: a mutant `observed()` that
  enqueues gives 2. Reading the private `_queue` is accepted in this test (the file already wraps `sink._write`).
  After `aclose()` the test counts exactly 2 writes (open + close), which replaces the old "exactly 1 after drain"
  check without a sleep.

## 6. Consequences

- The detail dialog works against the real backend and cannot show another greenhouse's row.
- A missing row shows the explicit empty state; a pending row updates itself; operator-facing text no longer
  includes pipeline errors.
- T8 returns to `todo` / `passes: false` until a new verifier PASS, so the merged task state matches the code
  (review, "Plan and orchestration files").
