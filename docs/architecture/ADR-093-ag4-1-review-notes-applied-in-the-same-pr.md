# ADR-093: AG4-1 review notes applied in the same PR (AG4-R, PR 351)

- Status: **Accepted, 2026-12-16.** Planned as task `AG4-2`.
- Date: 2026-12-16
- Deciders: Eugene (the goal: every review note in the same PR; the merge); architect (everything below)
- Follows: ADR-085 §6 and D8 (the AI review in the Operator Feedback queue), §5.2 and §12 (the POST's
  503 `publish_failed`, the `failed` row it leaves). Review: `docs/review/claude-project-thread-75x6lh.md`
  (AG4-1, PASS WITH NOTES). The review's line numbers are lines of its diff. The file:line references
  below come from the working checkout's files, read on 2026-12-16.

## 1. Context

The review of AG4-1 gave five notes, one nit on query keys, one accessibility nit and one process note.
Eugene's rule is that every note is applied in the same PR. The goal names the notes and the files. One
task (`AG4-2`, frontend-engineer) is stacked on `agent/AG4-1` with no `depends_on`. This follows the
AG2-5 / AG1-4 pattern: the orchestrator merges the task branch into the PR 351 branch only after the
verifier passes it (lessons.md, T3).

## 2. Decisions, note by note

| # | Note | Decision | Trade-off |
|---|---|---|---|
| 1 | A 503 `publish_failed` shows the generic message (`AiReviewRequest.tsx:7-12`) | `requestErrorText` maps `AiReviewHttpError` with `status === 503` and `detail === "publish_failed"` to **"The AI review could not be started. Try again in a minute."** Every other error keeps the generic text. **The message must survive the refetch.** The backend marks the row `failed` with `error = "publish_failed"` (`src/api/routes/ai_review.py:221-230`). `onSettled` invalidates the review (`useRequestAiReview.ts:22-24`), and `AiReviewDetail` then switches from the empty branch (`AiReviewDetail.tsx:49-57`) to the failed branch (`:66-77`). In that branch `AiReviewRequest` sits after `provenance(...)` in a different child slot, so React remounts it and drops `mutation.error`. The fix keeps `AiReviewRequest` mounted across the two branches, for example with the same `key` on both elements or the same child position. The worker picks the method. The test reproduces the real sequence: 404, then a 503 POST, then a GET that answers `failed` / `publish_failed`. | `AiReviewDetail.tsx` joins the scope, which is outside the goal's file list but has the same owner. Without it the specific message would show for only one render and the note would be fixed in name only. |
| 2 | An open panel closes on an empty queue but stays open when its row leaves a non-empty queue (`ReviewQueue.tsx:42-49` vs `:124-126`) | One behaviour: the panel closes when `aiReviewId` is not the id of an episode item in `items`. The state is **cleared**, not just hidden, so a row that comes back does not reopen the panel. A render-time guard that resets the state (React's "adjust state during render" pattern) or an effect are both fine. The empty-queue early return then does the same thing as a non-empty queue. | Closing is less surprising than a panel about a row that is gone. The cost: an operator who labels the episode loses the panel along with the row, which matches the empty-queue case today. |
| 3 | `status` is a strict enum (`ai-review.ts:14`), so an unknown status puts the panel in the error state | `status` degrades like `verdict` and `confidence`: `.nullish().catch(null)`. `AiReviewDetail` checks `pending`, then `unknown`/`failed`, then `reviewed`, explicitly. Any other value (null, missing or new) shows a neutral muted line, **"AI review status is not known."** (data-testid `ai-review-status-unknown`, no `role="alert"`). It shows no verdict and no request action. `aiReviewRefetchInterval` (`useAiReview.ts:16-18`) already returns `false` for any status other than `pending`, so the state does not poll. | Making `reviewed` explicit keeps an unknown status from falling through to "No verdict". No action, because a status the client cannot read may be a review in flight, and a paid re-request should not be offered on a guess. Closing and reopening the panel refetches (staleTime 0). The goal's wording has no final full stop; I add one to match the other sentences in the panel ("No AI review yet."). |
| 4 | `RepeatFacts.test.tsx:88-94` compares the output with the component's own `NO_LEVEL_SENTENCES` | Every `no_level_reason` sentence is asserted as a literal string in the test, with the strings copied from `RepeatFacts.tsx:11-14`. No expected value is read from `NO_LEVEL_SENTENCES`. The literal table's keys are checked to equal `NO_LEVEL_REASONS`, so a new reason without a test fails. | Duplicates four strings in the test; that is the point. |
| 5 | The test "a 409 not_reviewable keeps the action and says why" (`AiReviewPanel.test.tsx:188-197`) does not assert the action | Add `expect(screen.getByTestId("ai-review-request-trigger")).toBeTruthy()` after the error appears. | none |
| nit | `useEpisodeRepeats.ts:15` builds its key inline | Export `episodeRepeatsQueryKey(tenant, gh, recordId)` returning `["episode-repeats", tenant, gh, recordId] as const`, matching `aiReviewQueryKey` (`useAiReview.ts:11-13`), and use it in the hook. The literal `"episode-repeats"` appears once under `web/features/`. | none |

## 3. Not planned here

- **Accessibility nit** (`EpisodeQueueRow.tsx:92-99`, every row's button is named "AI review"): not in the
  goal's list of notes or files. The review says the existing "Label episode" button has the same
  problem, so a fix should cover both buttons. **Open for Eugene:** add it to AG4-2 (scope +
  `EpisodeQueueRow.tsx`) or as its own task.
- **Process note** (the `tasks.json` status flip of AG4-1; CI `web-ci.yml` green before merge): this is
  the orchestrator's, not code.

## 4. Consequences

- PR 351 carries AG4-1 plus AG4-2. The merge gate is CI `web-ci.yml` green on the PR, as for AG4-1.
- No backend, OpenAPI or shared-UI (`web/components/ui/`) change. ADR-085 §6 behaviour is unchanged,
  apart from the three refinements above (notes 1-3).
