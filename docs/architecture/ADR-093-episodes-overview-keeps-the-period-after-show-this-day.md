# ADR-093: The Episodes overview keeps the period after "Show this day"

- Status: Proposed (2026-12-16, plan only). Bug report by Eugene, 2026-12-16 18:48.
- Date: 2026-12-16
- Deciders: Eugene (expected behaviour: the overview keeps the whole period, the day stays selected, only the lists
  below narrow); architect (where the pinned window lives, the release rule, clearing)
- Amends: ADR-077 D4, last bullet ("Selection of a day"). ADR-077 D1–D3, D5–D7 are unchanged.
- Task: OV-1 (frontend-engineer) in `.agents/tasks.json`, base `origin/main`; OV-2 (frontend-engineer, code-review
  notes, base `claude/project-thread-gqnydf`), see section 5
- Amended 2026-12-16 after the code review `docs/review/claude-project-thread-gqnydf.md` (PASS WITH NOTES): D3, D4 and
  D5 text updated (N1, N2); section 5 records the review decisions.
- Amended 2026-12-16 (OV-2 worker blocked): D2 text and section 6, the card's local day selection is dropped on a
  key change so it cannot revive after "Show whole period".
- Number: 093 is the next number after the highest file in `docs/architecture/` of the main checkout (092) and no
  `ADR-093` exists in that checkout or in `.agents/tasks.json` (grep, 2026-12-16). The architect could not list the
  open branches (no shell); the orchestrator checks `git ls-tree` of open branches before the commit and renumbers if
  needed (precedent: ADR-079, ADR-084).

## 1. The bug (read 2026-12-16 in the main checkout; nothing was run)

`EpisodeOverviewCard` gets its window from the readings envelope: `windowStart = rows[0].timestamp`,
`windowEnd = rows.at(-1).timestamp` (`web/features/anomalies/AnomaliesView.tsx:66-67`), passed at `:192-198`
with `onShowDay={onChartRangeSelect}` (`:115`). "Show this day" (`EpisodeOverviewCard.tsx:177-187`) calls
`onShowDay(day 00:00 UTC, next day 00:00 UTC)`, which writes the page `from`/`to` in the URL after a 200 ms debounce
(`web/lib/useChartRangeSelect.ts:36-51`). The readings refetch for the day (`useReadings.ts:219-246`,
`/api/bff/readings/window?start&end`), the envelope shrinks to that day, and the card re-derives everything from the
new props: the days of the window (`EpisodeOverviewCard.tsx:74-78`), the spans query key
(`useEpisodeSpans.ts:35`), A/B/D (`:79-94`) and the selection key (`:69-71`, so the selection is also dropped).
Result: view A shows one day; B and D shrink to it; the day list disappears.

Flash: `useEpisodeSpans` already has `placeholderData: keepPreviousData` (`useEpisodeSpans.ts:47`), so a window
change normally keeps the old spans while the new ones load. Whether that also holds while the page sets
`enabled = false` during the readings refetch (`AnomaliesView.tsx:196`) was not verified. The fix below makes the
question moot for "Show this day": the card's window and query key do not change at all.

## 2. Decisions

### D1. The overview window is pinned in the URL: `overviewFrom`, `overviewTo`

"Show this day" writes, **in one URL update**, four query params: `from` / `to` = the chosen UTC day `[d, d+1)` (as
today, so the readings, counts and tables below narrow to the day) and `overviewFrom` / `overviewTo` = the window the
card shows at the moment of the click, **as the exact strings it received** (`windowStart`, `windowEnd`), or the
already pinned strings when a pin is active (so a second "Show this day" keeps the original period).

- Parsers: `from`/`to` with `parseAsIsoDateTime`, the same as `web/lib/useDateRange.ts:17-20`; `overviewFrom` /
  `overviewTo` with `parseAsString`, so the spans query key (`useEpisodeSpans.ts:35`) is byte-identical to the one
  before the click: **no spans request, no loading state, no flash** on "Show this day".
- One write, not the debounced `onChartRangeSelect`: the release rule (D3) reads all four params, and a state where
  `overviewFrom` exists but `from`/`to` are still the old period would release the pin it just set.
- Why the URL and not component state: `web/AGENTS.md` "URL is the state" (a reload reproduces the view); the card
  unmounts on the Graphical/Table switch (`AnomaliesView.tsx:190-335`) and when the day has no readings
  (`:183-189`), and a component-local pin would be lost on every one of those. Holding it in `AnomaliesView` state
  fixes the unmount but not reload, and `AnomaliesView.tsx` must not grow (ADR-077 D7).

Rejected: *keeping the overview on its own readings query of the period* (a second heavy readings fetch per day
click); *making "Show this day" only filter the lists client-side* (the counts and tables below read the page window
from the readings envelope and the URL; a second window concept through every table is a large change).

### D2. When the pin is active (pure rule)

`activeOverviewPin({ from, to, overviewFrom, overviewTo })` returns `{ windowStart, windowEnd, day }` or `null`.
Active iff all four are present, `overviewFrom` and `overviewTo` parse as dates with `overviewFrom < overviewTo`,
`from` is exactly 00:00:00.000 UTC, `to − from` is exactly 86 400 000 ms, and the day overlaps the pinned period
(`from ≤ overviewTo` and `to > overviewFrom`). Then `windowStart = overviewFrom`, `windowEnd = overviewTo` (the
strings), `day = from` as `YYYY-MM-DD` (UTC). Otherwise `null` and the card uses its props as today.

While active: the card fetches and buckets the pinned window (all days of the period stay in A, B and D); the
**selected day is the URL day** (`aria-pressed=true` on its column / square through the existing `selectedDay` prop,
and its day list is shown). A click on another day selects it locally (list and selection move to it); its
"Show this day" moves `from`/`to` and keeps the pin. A local selection is dropped for good as soon as its key
(window, threshold, URL day) changes, so it never comes back when the key later returns to an earlier value
(section 6).

Threshold changes do not release the pin: the spans refetch for the pinned window at the new threshold, with the
previous spans kept on screen (`keepPreviousData`).

### D3. Release: any other write of `from`/`to` that is not one UTC day inside the period

The pin is not tracked by events; D2 is evaluated on every render. So it is released by **any** control that
writes `from`/`to` — the period presets and the custom range of `DateRangeControls` (`web/components/ui/DateRangeControls.tsx:83-113`),
`ChartResetButton`, `LiveToggle`, `HomeView`'s default write — as soon as the new range is not a single UTC day
overlapping the pinned period. When D2 is false and either `overviewFrom` or `overviewTo` is present, both are
removed (one URL update, history replace) so a stale pin cannot revive later. The removal runs **while the Anomaly
Detection page is mounted, in every view**: a cleanup hook exported from `useOverviewPin.ts` is called by
`AnomaliesBody` (always mounted, `AnomaliesView.tsx:43`) and, as before, by `useOverviewPin` inside the card. The
card is not rendered in Table view or when the window has no readings (`AnomaliesView.tsx:183-190`, `:278`), so the
card alone was not enough (review N2: pin → Table view → two-day range → single day inside the old period →
Graphical revived the old pin). Both callers write the same idempotent values; a duplicate replace is harmless.
Outside the page (another route) nothing reads the params; a later visit to the page removes them on mount.

Deliberate consequences:

- A range written by another control that **is** one UTC day inside the pinned period keeps the pin: the overview
  stays on the period with that day selected. That is the behaviour Eugene asked for, reached from another control.
- Brush zoom: the Anomaly Detection page has no brush chart since ADR-077 D6 removed `ScoreTimeline`; the table row
  select (`onTableRowSelect`, `web/lib/useChartViewWindow.ts:29-31`) writes no URL and does not touch the pin. A
  future brush that writes `from`/`to` is covered by the same rule with no extra code.
- A tenant/greenhouse switch does not release the pin by itself (the pin is a time window, not a scope); the spans
  query is keyed by scope (`useEpisodeSpans.ts:35`), so the new scope's spans of that period are fetched.

### D4. Clearing the day

- **Pin active:** a button "Show whole period" (`data-testid="episode-show-period"`) in the day list header writes,
  in one URL update, `from = overviewFrom`, `to = overviewTo` (as dates) and removes `overviewFrom`/`overviewTo`.
  The lists widen back. Accepted: the period becomes an absolute range equal to the readings envelope of the period,
  not the preset the user had picked (e.g. "Last 30 days"); the period control shows it as a custom range, and the
  preset is one click away. Settled (review N1): `/readings/window` returns rows for an **inclusive** window
  (`src/api/routes/readings.py:72`, "Merged raw+canonical rows for an inclusive window"). The restored `to` equals the
  last envelope timestamp, so that row stays: "Show whole period" does **not** lose the last reading, `windowEnd` does
  not shift and the spans query key is the pinned one again.
- Consequence of the inclusive end for "Show this day": the page window `[d 00:00, d+1 00:00]` also returns the
  reading at `d+1 00:00` when it exists, so the day's counts include that one row. This is production behaviour
  today for any `from`/`to` and is not changed here.
- **No pin:** a button "Clear" (`data-testid="episode-clear-day"`) clears the local selection (no column selected,
  no day list). No URL write.

### D5. Where the code goes (frontend only)

- `web/features/anomalies/lib/overviewPin.ts`: the pure D2 rule and the D1 / D4 URL values; vitest.
- `web/features/anomalies/hooks/useOverviewPin.ts`: `useQueryStates` over the four params; returns the active pin,
  `showDay(day)`, `showPeriod()`, and removes stale params (D3) through an exported cleanup hook that
  `AnomaliesBody` also calls (D3, OV-2); vitest with `NuqsTestingAdapter` (as in
  `web/features/anomalies/hooks/useOpenExplanation.test.tsx`).
- `EpisodeOverviewCard.tsx`: uses the hook; the `onShowDay` prop is removed; the effective window is the pin's or the
  props'. `AnomaliesView.tsx`: drop `onShowDay={onChartRangeSelect}` and the then unused `onChartRangeSelect`
  (net line change negative; ADR-077 D7).
- The dim cue: "Show this day" no longer calls `beginWindowChange` (`useWindowBusyCue.ts:33-37`); the page still
  dims while the day's readings load through `isReadingsBusy` (`useWindowBusyCue.ts:75`). Accepted.
- The hard rule of ADR-077 §1 holds: no sensor names in the new files (the EV-7 grep, extended to them; note it
  also matches `highlight`).

### D6. Regression first

The worker's first commit adds only a Playwright spec that fails on current `origin/main` for the reported reason:
after "Show this day", view A no longer shows every day of the period. The readings mock answers
`/api/bff/readings/window` from the request's `start`/`end` (so the envelope really narrows to the day, as in
production) and the spans mock answers from its `start`/`end` too. The fix and its vitest tests follow in later
commits. Sandbox recipe for Playwright (Eugene, 2026-12-16): `PLAYWRIGHT_BROWSERS_PATH=/tmp/pwb` and an empty
`NODE_OPTIONS`.

## 3. Not changed

ADR-077 D4 bucketing, D5 rendering, the spans endpoint and every backend file; the Table view; the single-replica
constraint (nothing server-side).

## 4. Open point for Eugene

"Show whole period" restores an absolute range, not the preset that was active before the first "Show this day"
(D4). Restoring the preset would need a fifth param (the previous `from`/`to`, which may be absent for the default
period). Not planned unless he asks.

## 5. Code-review notes N1–N5 (2026-12-16, task OV-2)

Source: `docs/review/claude-project-thread-gqnydf.md` (PASS WITH NOTES). Eugene: apply all notes in the same PR.
OV-2 branches from `claude/project-thread-gqnydf`, where `agent/OV-1` is merged (`.git/logs/HEAD`, merge entry
`aa97428`), so `depends_on: [OV-1]` passes the `git merge-base --is-ancestor agent/OV-1 <base_ref>` check
(ADR-083 D1: a non-`origin/` base_ref is used as it is, no fetch).

- **N1 — the e2e readings mock follows the API contract.** `readingsOf` in
  `web/test/e2e/anomaly-overview-show-day.spec.ts:26-33` returns `[start, end)`; production is inclusive (D4). The
  mock returns hourly rows in `[start, end]` **clipped to the data the bounds mock declares**
  (`min_timestamp`/`max_timestamp`, `:58-65`: 2026-12-01 00:00 to 2026-12-05 23:00). The clip is the fidelity part
  that keeps the period test meaningful: production has no row after the last data row, so the default period
  `from=12-01T00:00`, `to=12-06T00:00` still yields 120 rows and the five days 12-01..12-05 (without the clip, an
  inclusive mock would invent a row at 12-06 00:00 and a sixth day). Expected values derived from this contract,
  not tuned: "Show whole period" → `120 points` (review); stale-pin reload `from=12-02`, `to=12-04T00:00` → 3 day
  columns, since `utcDaysOfWindow` includes the day that starts at `windowEnd` (`episodeOverview.ts:93-103`)
  (review); after "Show this day" on 12-03 → `[12-03 00:00, 12-04 00:00]` = 25 rows (D4 consequence), which
  replaces `24 points` at `:123` and `:145`. That replaces one assertion of the five-days regression test; it is a
  correction of the mock contract, not a weakening (the period assertions of that test stay). The spans mock is
  already inclusive (`:82-91`) and stays.
- **N2 — stale-param cleanup while the page is mounted in any view** (D3 text above). Chosen over amending D3 to
  "only while the card is shown", because a revived pin after a Table-view detour is the surprise D3 was written to
  prevent. `AnomaliesView.tsx` grows by at most 2 lines for this (import and call). ADR-077 D7's "net ≤ 0" was the
  rule for the ADR-077 change; this note accepts +2 at most, offset where N5 allows.
- **N3 — one `DAY_MS`.** `episodeOverview.ts:12` (the older, generic UTC bucketing module) exports it;
  `overviewPin.ts:9` drops its own declaration and imports it. No other file declares the value (grep for
  `86_400_000`/`86400000` under `web/`, 2026-12-16: these two lines only).
- **N4 — no fixed sleep before a positive assertion.** In `EpisodeOverviewCard.test.tsx`, `flushUrl` (`:101-105`, a
  fixed 20 ms sleep) precedes positive checks at `:199-200`, `:252-253` and `:308-313`; those become `waitFor`. A
  fixed sleep stays only before a negative assertion: `not.toHaveBeenCalled` (card `:327-328`, hook `:41-42`) or
  "still called exactly N times" after a `waitFor` already saw N (hook `:62-64`). Every remaining fixed sleep in
  both files is of that kind; if the worker finds another one before a positive check, it converts it too.
- **N5 — the page uses `useWindowBusyCue` directly.** `AnomaliesView.tsx:115` calls `useChartRangeSelect` only for
  `isDimmed`; its debounced `setRange` and `onChartRangeSelect` are unused since OV-1.
  `useWindowBusyCue({ isReadingsBusy })` (`web/lib/useWindowBusyCue.ts:24-81`) returns the same `isDimmed`
  (`useChartRangeSelect.ts:34`, `:53`), so the swap is one import and one call, with no change in behaviour.
  `useChartRangeSelect` stays for `MonitoringView`. If the worker finds the swap is not this trivial, it leaves the
  line and says why in its report.

## 6. A local day selection must not come back (2026-12-16, OV-2 amendment)

Found by the OV-2 worker (`tasks/done/worker-OV-2.json`, branch `agent/OV-2` at `0dfcc7f`, N1–N5 done): with the
inclusive readings mock (N1), the e2e test "Show whole period restores the period and removes the pin"
(`web/test/e2e/anomaly-overview-show-day.spec.ts:148`) fails at `:165`: `episode-day-list` is still visible.

Cause (read in `EpisodeOverviewCard.tsx:68-74` on `agent/OV-2`): the local selection is stored with the key it was
made under (`${windowStart}|${windowEnd}|${threshold}|${pin?.day}`) and is only **ignored** while the key differs; it
is never discarded. Sequence: no pin, click 12-03 → `{key: K0, day: 12-03}`; "Show this day" → pin, key `K1`,
selection ignored, `selectedDay = pin.day`; "Show whole period" → no pin, and since the inclusive window end no longer
shifts, `windowStart`/`windowEnd` equal the pre-pin props, so the key is exactly `K0` again and the old click
revives. The old `[start, end)` mock hid it because `windowEnd` moved one hour, giving a different key. The code's own
comment ("a change drops it") states the intended behaviour; this is an implementation bug, not a design change.
Eugene: fix it in the same PR (standing rule).

**Decision: drop the selection when its key changes, during render.** In `EpisodeOverviewCard`, before
`selectedDay` is derived: `if (selection !== null && selection.key !== selectionKey) setSelection(null);` — React's
documented "adjust state when a prop changes" pattern (a state update during render, applied before commit, no
effect, no extra paint). `selectedDay` stays derived as today.

- Why not clear the selection only inside the "Show this day" / "Show whole period" handlers: the same revival
  happens through any path that returns the key to an earlier value — threshold A → B → A, browser Back/Forward over
  a pin, a period control writing the same range again. Resetting on key change covers all of them in one line, and
  the handlers stay plain calls to `showDay` / `showPeriod`.
- Why not a generation counter in the key: it would need to be bumped from every one of those paths; the same gap.
- Consequences (accepted): a threshold change and back no longer restores an earlier local click (it was already
  meant to drop it, `EpisodeOverviewCard.test.tsx` "clears the selected day when the threshold changes"); after
  "Show whole period" no day is selected and the day list is hidden — the e2e assertion at `:165` is the expected
  behaviour and is not changed. While pinned, after "Show this day" the selected day is the URL day (D2), as before.
- `useOverviewPin.ts`, `overviewPin.ts` and `AnomaliesView.tsx` do not change for this.
