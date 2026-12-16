# ADR-093: The Episodes overview keeps the period after "Show this day"

- Status: Proposed (2026-12-16, plan only). Bug report by Eugene, 2026-12-16 18:48.
- Date: 2026-12-16
- Deciders: Eugene (expected behaviour: the overview keeps the whole period, the day stays selected, only the lists
  below narrow); architect (where the pinned window lives, the release rule, clearing)
- Amends: ADR-077 D4, last bullet ("Selection of a day"). ADR-077 D1–D3, D5–D7 are unchanged.
- Task: OV-1 (frontend-engineer) in `.agents/tasks.json`, base `origin/main`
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
"Show this day" moves `from`/`to` and keeps the pin. A local selection resets when the URL day changes.

Threshold changes do not release the pin: the spans refetch for the pinned window at the new threshold, with the
previous spans kept on screen (`keepPreviousData`).

### D3. Release: any other write of `from`/`to` that is not one UTC day inside the period

The pin is not tracked by events; D2 is evaluated on every render. So it is released by **any** control that
writes `from`/`to` — the period presets and the custom range of `DateRangeControls` (`web/components/ui/DateRangeControls.tsx:83-113`),
`ChartResetButton`, `LiveToggle`, `HomeView`'s default write — as soon as the new range is not a single UTC day
overlapping the pinned period. When D2 is false and either `overviewFrom` or `overviewTo` is present, the hook
removes both (one URL update, history replace) so a stale pin cannot revive later.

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
  preset is one click away. Not read: whether `/readings/window` treats `end` as inclusive; if it is exclusive, the
  last reading of the envelope drops out on restore, which shifts `windowEnd` by one step and refetches the spans
  once (with `keepPreviousData`).
- **No pin:** a button "Clear" (`data-testid="episode-clear-day"`) clears the local selection (no column selected,
  no day list). No URL write.

### D5. Where the code goes (frontend only)

- `web/features/anomalies/lib/overviewPin.ts`: the pure D2 rule and the D1 / D4 URL values; vitest.
- `web/features/anomalies/hooks/useOverviewPin.ts`: `useQueryStates` over the four params; returns the active pin,
  `showDay(day)`, `showPeriod()`, and removes stale params (D3); vitest with `NuqsTestingAdapter` (as in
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
