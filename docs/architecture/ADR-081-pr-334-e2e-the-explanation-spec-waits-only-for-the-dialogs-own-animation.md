# ADR-081: PR 334 e2e failure — the explanation spec mocks the spans route and waits only for the dialog's own animation; the card is not changed

- Status: Proposed (2026-12-16; architect's plan on the orchestrator's goal brief; no decision of Eugene's is needed to start EV-12)
- Date: 2026-12-16
- Deciders: architect (cause, spec-only fix); Eugene may overrule §4 (card unchanged)
- Relates to: ADR-077 (episode overview card, D1 spans route), ADR-080 (EV-10, EV-11)
- Tasks: EV-12 (frontend-engineer) in `.agents/tasks.json`, stacked on agent/EV-11

## 1. Context

web-ci e2e on PR 334 fails 9 tests, all in `web/test/e2e/anomaly-explanation.spec.ts`, with
`page.evaluate: AbortError` at `:111`:

```ts
await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
```

The 9 tests are exactly the 9 that call `openDetail` (`:106-112`); the tenth test of the file (`:150-165`) does not
call it and passes. Line numbers are of the main checkout (EV-1..EV-11 merged), read on 2026-12-16.

## 2. Cause (from reading; not reproduced by the architect)

The goal brief's hypothesis is right about the missing mock and wrong about "endless". What the code says:

1. `EpisodeOverviewCard` (`web/features/anomalies/components/EpisodeOverviewCard.tsx:64`) requests
   `/api/bff/anomalies/episodes/spans` (`web/features/anomalies/api/episodeSpans.ts:56`). The spec's `beforeEach`
   (`:85-104`) mocks `**/api/bff/anomalies/episodes?**` (`:90`), which does not match `/episodes/spans?...`, so the
   request reaches the BFF proxy.
2. `web/playwright.config.ts:30` points `API_URL` at a dead port on purpose, so the request fails fast. The hook has
   `retry: 1` (`web/features/anomalies/hooks/useEpisodeSpans.ts:48`), so the query stays pending for about one retry
   delay and then ends in error. During that time the card shows two `Skeleton`s (`EpisodeOverviewCard.tsx:109-115`),
   each an infinite `animate-pulse` (`web/components/ui/Skeleton.tsx:10`).
3. `openDetail` opens the dialog inside that time. `document.getAnimations()` then holds the dialog's
   `explanation-slide-down` (`web/app/globals.css:248-262`) **and** the card's pulse animations.
4. When the retry fails, the card swaps the skeletons for the error text (`:103-108`). Removing an element cancels its
   animation, and a cancelled animation rejects its `finished` promise with `AbortError`. `Promise.all` rejects, and
   `page.evaluate` throws. This matches the error name and the line. A never-finishing animation would give a
   30 s test timeout instead, not `AbortError`.

So the failure has two parts: the missing mock (it makes the skeleton live about a second), and a wait that reads
every animation of the document, although its comment (`:110`) says it wants the popover's slide only.

**Not verified:** no command was run in the planning session; the CI log was not read (only the brief's summary).
Step 0 of EV-12 reproduces the failure on the base where a browser is available.

## 3. Decisions

**D1. Mock the spans route in the spec's `beforeEach`** with
`{ spans: [], span_count: 0, truncated: false, threshold: 0.5 }` (the shape of `episodeSpansResponseSchema`,
`episodeSpans.ts:35-43`). `web/AGENTS.md` requires every `/api/bff/**` call of an e2e test to be mocked.

**D2. `openDetail` waits only for animations of the dialog element itself**, not of the document:
`page.getByRole("dialog").evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)))`.
`Element.getAnimations()` without `subtree` returns the animations whose target is that element — the slide of
`.explanation-popover` (`ExplanationPanel.tsx:34`) — and none of a descendant or of the page behind it.

| Option | For | Against |
|---|---|---|
| D1 only (mock) | One route line; what the brief asked | The wait still reads every animation. Any skeleton that is removed between the snapshot and the end of the slide rejects it: the card's (spans answer a few ms late), `EpisodeTable.tsx:137`, or `ExplanationDetail.tsx:148` inside the dialog. Today that race is hidden by instant mocks and by `retries: 2` in CI |
| D2 only (scoped wait) | Removes the cause of the `AbortError` | Leaves an unmocked BFF call, against `web/AGENTS.md` |
| **D1 + D2 (chosen)** | Hermetic, and the wait means what its comment says; one file | Two edits instead of one |
| Filter the document's animations by `iterations !== Infinity` | Keeps the document-wide read | A finite animation elsewhere can still be cancelled; more code than D2 |

**D3. One new test pins D2:** `the detail opens while the episode overview is still loading` holds the spans route
open with a gate (the pattern of `:150-165`), calls `openDetail`, and asserts the card's skeleton and the dialog are
both on screen. With the old document-wide wait this test cannot pass: the pulse never finishes while the route is
held, so the wait runs into the test timeout.

**D4. No other spec changes.** Read on 2026-12-16 (ripgrep over `web/test/e2e` for `goto("/anomalies`,
`getAnimations`, `animat`, `toHaveScreenshot`, `networkidle`):

| Spec | What the spans request gets | Waits on animations? |
|---|---|---|
| `anomalies-setpoint.spec.ts` (`:104`), `anomaly-episodes.spec.ts` (`:126`, `:155`, `:291`) | The `**/api/bff/anomalies/episodes**` glob also matches `/episodes/spans`; the episodes body has no `spans`, so the zod parse fails and the card shows its error text | No |
| `perf.spec.ts` (`:58`) | The generic `**/api/bff/anomalies/**` body; same parse error | No |
| `anomalies-deferred.spec.ts`, `monitoring-anomaly-jump.spec.ts`, `smoke.spec.ts` (`:306`, `:325`) | Nothing: the call reaches the dead port, the card shows its error text | No (`anomalies-deferred.spec.ts:203` only names the class in a comment; its locators are scoped to the grouped cells) |

`getAnimations` appears only in `anomaly-explanation.spec.ts:111`. These six specs pass on PR 334 by the brief (all 9
failures are in one file), and the brief says to fix only where needed. **Known gap, not planned:** in all six the
overview card renders its error state, three of them through an unmocked call. That is against the letter of
`web/AGENTS.md` ("e2e mocks all `/api/bff/**` routes") and costs each test one failed proxy call and one retry. A
shared spans mock for them is a separate small frontend task if Eugene wants it; it is not needed for a green CI.

## 4. The card is not changed

Question of the brief: should the card avoid an infinite animation while the request retries or fails?

- The animation is **not endless**. `retry: 1` bounds the pending state; after it the card shows a static error line
  (`EpisodeOverviewCard.tsx:103-108`). The other branch that shows the skeleton, `!enabled && spans.length === 0 &&
  !state.isError` (`:100`), holds only while the readings refetch: the card is rendered only when `rows.length > 0`
  (`AnomaliesView.tsx:186-201`) and `enabled` is `rows.length > 0 && !isRefetching` (`:199`).
- A pulsing skeleton while loading is the app's convention (`Skeleton.tsx:5`, "skeletons, not spinners"), used the
  same way by `EpisodeTable`, `GroupedAnomalies`, `AnomalyTable` and `ExplanationDetail`. A card that stopped pulsing
  during a retry would be the one exception, built to suit a test.
- The fault was in the test's wait (§2 item 4), and D2 removes it for every skeleton, not for this card alone.

| Option | For | Against |
|---|---|---|
| **Spec-only (chosen)** | Product behaviour unchanged; fixes the real fault | — |
| Static placeholder in the card while retrying | The old wait would pass | Diverges from every other loading state; needs `failureCount` plumbed through the hook; treats a symptom |
| `motion-safe:animate-pulse` in `Skeleton` | Respects reduced motion app-wide | A different question (accessibility), touches every loading state; does not fix CI, which runs with motion on |

Noted, not planned: `Skeleton` and `RefetchingBlock` pulse regardless of `prefers-reduced-motion`, while the live
badges use `motion-safe:` (`LiveBadge.tsx:175`). That is a design decision for Eugene, outside this fix.

## 5. Consequences

- One file changes: `web/test/e2e/anomaly-explanation.spec.ts`. No product code, no vitest change.
- The explanation spec no longer depends on what the page behind the dialog is loading.
- Single replica: nothing here touches the API, a writer or scaling.

## 6. Not run

No command was run in the planning session. File contents and line numbers come from reading the main checkout on
2026-12-16. The worker and the verifier report what they measure; where no browser is installed, the web-ci e2e job on
the pull request is the check.
