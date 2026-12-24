# ADR-088: Drift Watch page, "Option B: review first" layout

- Status: Proposed (plan only; Eugene approves the plan before DW-1 is dispatched)
- Date: 2026-12-16
- Deciders: Eugene (goal, mockup `option-B-light.png`, rules below); architect (structure, task split)
- Tasks: DW-1, DW-2, DW-3 (frontend-engineer, one stacked PR)
- Amended by: ADR-089 (review notes: D2 input mode only for a listed input, D3 link note hidden on a list match, D6 unknown input filter value, D7 column "False alarms/mo (calibration)"; task DW-4); ADR-091 (D6 default filter `ongoing`, Eugene 2026-12-16, answers §4 point 1; task DW-5)
- Touches: ADR-013 (alert policy fields shown), ADR-019 (drift-watch episodes and series, read-only here), ADR-077 (the shared `SidePanel`)

## 1. Goal and rules

Eugene's goal (2026-12-16): redesign `web/app/drift-watch` / `web/features/drift-watch` as "review first":

1. Four summary tiles: ongoing episodes, episodes needing review (no label), inputs by status
   (armed / shadow / uncalibrated), alerts enabled.
2. Main card "Episodes to review": one table, filters (ongoing / all, by input), columns first detected,
   channel, direction, offset, small 13-week chart, input status, review buttons (the existing
   `DriftFeedbackButtons`); ongoing first.
3. Below: an "Input health" card (channel, kind, status, alert state, false alarms/mo, detection,
   out-of-sample count vs budget), shown collapsed, with a "Show all inputs" expander.
4. A click on an episode row opens the shared `SidePanel` with the full chart of that input (window
   buttons), the episode details, the input's calibration summary and the review buttons.
5. The deep link (`?input_id=&episode=&direction=`, `useDriftDeepLink`, `DriftLinkNote`) keeps working and
   opens the panel on the linked episode.

Rules (Eugene): one unified panel component across pages (`web/components/ui/SidePanel.tsx`, no new
panel); nothing depends on specific sensor or channel names; light and dark mode through tokens only; the
existing charts (`DriftChart`, `DriftSeriesCharts`, episode bands, replay onset ticks, 13/26/52 week
buttons) are unchanged; no backend change.

## 2. What was read (main checkout, 2026-12-16)

- `web/features/drift-watch/DriftWatchView.tsx:23-150` — today: an "Inputs" card of `DriftInputRow`
  (each with a collapsible `DriftInputChartPanel`), then an "Episodes" card table of `DriftEpisodeRow`.
- `components/DriftInputRow.tsx:9-39` — `KIND_LABELS`, `STATUS_SEVERITY`, `ALERT_STATE_SEVERITY` maps;
  `:49-58` the false-alarm, detection and out-of-sample texts.
- `components/DriftEpisodeRow.tsx:8-33` — `formatTs`, `signed`, `offsetText`; `:35-112` the row, the
  shadow dimming (`opacity-60` from `episode.armed`), the `alert_message` second row.
- `components/DriftInputChartPanel.tsx:13-48` — lazy chart toggle that opens on a deep link.
- `components/DriftSeriesCharts.tsx:193-244` — fetches the series (`useDriftWatchSeries`), owns the
  `driftWeeks` URL key and the 13/26/52 buttons, centres the window on `focus.episodeTs`, highlights
  `focus.episodeKey`.
- `components/DriftEpisodeBands.tsx:64-70` — a band's jump button calls `focusEpisodeRow` (scrolls to the
  table row with `data-episode-key`).
- `hooks/useDriftDeepLink.ts:53-97` — reads `input_id`/`episode`/`direction` (`DRIFT_LINK_KEYS`,
  `lib/driftWatchLink.ts:12-16`), resolves the episode with its own narrow `since/until` query; states
  `none | loading | found | missing | error`; returns a `DriftFocus` only.
- `hooks/useDriftWatch.ts:20-95` — inputs, episodes (`fetchDriftWatchEpisodes`, limit 50 at
  `api/driftWatch.ts:79`), feedback/clear mutations invalidating the `["drift-watch"]` prefix, series.
- `api/driftWatch.ts:220-269` — `fetchDriftWatchSeries` with no `start/end` for the 13-week default:
  one request per input.
- `web/components/ui/SidePanel.tsx:28-69` — props `title, titleId, testId, closeTestId, onClose,
  children`; full-screen below `md`, 20rem / 28rem pinned right above; used by
  `features/anomalies/components/ExplanationPanel.tsx` and `features/coverage/components/ChannelEditSheet.tsx`.
- `web/features/coverage/hooks/useOpenChannel.ts:13-16` — precedent: which panel is open lives in the URL.
- `web/app/globals.css:51-62, 111-121` — `--chart-1..8`, `--chart-grid`, `--sev-*` exist in light and dark.
- `web/test/tokenAdoption.test.ts:86-116` — fails on raw colours anywhere under `features/`.
- `web/features/drift-watch/DriftWatchView.test.tsx` (524 lines) and
  `components/DriftInputChartPanel.test.tsx` (265 lines). No e2e spec opens `/drift-watch`
  (grep of `web/test/`).

Not run: any command (the architect has no shell). Git state against `origin/main` not checked.

## 3. Decisions

**D1. The panel's open state is the existing deep-link URL keys.** A row click writes
`input_id`, `episode` (= `first_detected_ts`) and `direction`; Close (and Esc, which `SidePanel` already
routes to `onClose`) clears the three. The deep link therefore opens the panel by construction, a reload
reopens it, and a copied URL is a link to the open episode.
*Alternative rejected:* a separate key (`open_episode`, the `useOpenChannel` pattern) — two states for one
thing, and an incoming deep link would need translating into it. *Cost:* each row click also runs the
hook's narrow lookup request (one small `GET /episodes?since&until`), see D3.

**D2. One `SidePanel`, two modes.** *Episode mode* (an episode is named): title
`Episode · <target_channel> <↑|↓>`, a one-line summary (first detected, offset, ongoing), the unchanged
`DriftSeriesCharts` with `focus = { episodeKey, episodeTs }` (window buttons, centred window, highlighted
band), the episode details, the input calibration summary, `DriftFeedbackButtons`. *Input mode* (only
`input_id` is named — today's input-only link, and a click on an Input health row): title
`Input · <target_channel>`, `DriftSeriesCharts` with no focus, the calibration summary. Input mode keeps
two things the old page had and the goal would otherwise drop: the input-only deep link, and a chart for an
input that has no episode. The panel content is one new component (`DriftWatchPanel`) wrapping
`SidePanel`; no styling of its own beyond the body content.

**D3. Where the panel's episode comes from.** First the page's episode list (match with the existing
`matchesLinkedEpisode`), so a row click shows the panel at once; else the deep-link hook's narrow lookup,
which now also returns the matched `DriftWatchEpisode` (`found` carries `episode`; `null` for an input-only
link). Status `loading` with no list match: the panel is open with a skeleton. Status `missing` or `error`:
no panel; `DriftLinkNote` shows as today (its text "All inputs and episodes are shown below" stays true).

**D4. The small chart is an SVG sparkline over the existing series endpoint.** Per distinct `input_id` in
the visible rows, `useDriftWatchSeries(tenant, gh, inputId, 13, true, null)` — the same query key the
panel's 13-week input mode uses, so rows of one input share one request and the panel reuses the cache.
It draws `points[].dev` as one line (`stroke: var(--chart-1)`), a zero line (`var(--chart-grid)`) and this
episode's span (`onset_estimate_ts ?? first_detected_ts` to `last_confirmed_ts`, fill
`color-mix(in srgb, var(--sev-warning) 24%, transparent)`, the band colour of `lib/driftSeries.ts:81`) when
it falls inside the window. `role="img"` with an `aria-label` naming the channel; a small skeleton while
loading; an em dash with the reason as `title` on error, `reason` or no points. A pure function builds the
path, so it is unit-tested without a DOM.
*Alternatives rejected:* uPlot per row (up to 50 canvases and a ResizeObserver each); a new backend
"sparkline" endpoint (goal: no backend change). *Cost:* one series request per input on page load (the
inputs list is small per greenhouse; not measured). A label change invalidates `["drift-watch"]` and so
refetches the sparklines too.

**D5. Tiles are computed in the browser from the two loaded lists.** Definitions (pure function, unit
tested): *ongoing* = episodes with `ongoing === true`; *need review* = episodes whose `label` is null,
undefined or empty; *inputs* = count of inputs, with a caption of the counts per `status`
(`armed`, `shadow`, `uncalibrated` in that order, then one `other N` for any other value, each omitted when
0); *alerts enabled* = inputs with `alert_state === "enabled"`, caption `of N inputs`. The episode list is
the newest 50 (`api/driftWatch.ts:79`); the limit becomes an exported constant
`DRIFT_EPISODE_LIST_LIMIT = 50`, and when the list length reaches it the two episode tiles say
`in the newest 50 episodes`, so a capped count is never shown as a total. The ongoing figure uses
`text-sev-critical` when above 0. *Alternative rejected:* a count endpoint (backend change).

**D6. The episodes table.** Filters live in the URL, like `driftWeeks`: `driftShow` = `all` | `ongoing`
(default `all`) and `driftInput` = an `input_id` (default none = all inputs). Default `all`, not the
mockup's `ongoing`: an episode that has ended but carries no label still needs review, and an `ongoing`
default would hide it. Input filter options come from the inputs list (label `target_channel`, plus the kind
label when two inputs share a channel) and any `input_id` seen only in episodes — never a fixed name. Order:
ongoing first, then `first_detected_ts` newest first, stable. Columns: First detected, Channel, Direction
(arrow with `aria-label`, as today), Offset (`offsetText`, as today), Last 13 weeks (D4), Input status, Review
(`DriftFeedbackButtons`, unchanged). *Input status* is the input's current status from the inputs list
(same chip colours as Input health), falling back to `input_status_at_detection` when the input is not in
the list; the row keeps `data-armed` and `opacity-60` from `episode.armed` (shadow episodes stay quieter)
and the "suppressed (stuck sensor)" note. The `alert_message` second row moves into the panel's details.
The channel cell holds a button (`episode-open`) for keyboard users; a click anywhere on the row opens the
panel except on a `button`, `a`, `input` or `select` inside it, so a review button never opens the panel.
The deep-linked / open row keeps `data-linked="true"` and its highlight. Empty list: the existing
`episodes-empty-state` text; filters that match nothing: `No episodes match the filter.` with a button that
resets both filters.

**D7. Input health card.** Shown below the episodes card, collapsed to the first 3 inputs in API order, with
`Show all N inputs` / `Show fewer` when there are more than 3 (local state: it does not change what data the
page shows). Columns: Channel (a button opening the panel in input mode), Kind (`kindLabel`), Status chip,
Alert state chip, False alarms/mo (`0.55/mo`), Detection (`91%`), Out of sample (`2 of 3 in 13 weeks`);
an em dash for a missing value. The reasons (`status_reason`, `alert_state_reason`) move to the panel's
calibration summary. An input-only deep link to an input outside the first 3 expands the card. Loading,
error and empty states as today's Inputs card.
*Interpretation flagged for Eugene:* "collapsed" is read as the mockup shows it (a 3-row preview plus the
expander), not as a header-only card.

**D8. The charts are unchanged** (`DriftChart`, `DriftSeriesCharts`, `DriftEpisodeBands`,
`DriftReplayOnsetTicks`, `DriftChartLegend`, `lib/driftSeries.ts` chart functions). Consequence: a band's
jump button in the panel still scrolls the main table to that episode's row (`focusEpisodeRow`), which on
`md+` sits beside the non-modal panel and on small screens is under the full-screen panel. Accepted; if
Eugene wants the band to switch the panel to that episode instead, that is a later, small task.

**D9. Shared helpers move into `lib/`, old components go.** `KIND_LABELS`/`kindLabel`, `statusSeverity`,
`alertStateSeverity` move from `DriftInputRow.tsx:9-39` to `lib/driftInputStatus.ts`; `formatTs`,
`signed`, `offsetText` from `DriftEpisodeRow.tsx:8-33` to `lib/driftFormat.ts` (same output). After the
switch, `DriftInputRow.tsx`, `DriftInputChartPanel.tsx` and `DriftEpisodeRow.tsx` are deleted. The chart
assertions of `DriftInputChartPanel.test.tsx` move to `components/DriftSeriesCharts.test.tsx`, mounting
`DriftSeriesCharts` directly; only the "fetches only after the panel is opened" test is dropped (that lazy
boundary no longer exists; the panel mount is the boundary and DW-3 tests it).

**D10. Constraints every task carries.** No string literal of a channel or sensor name in shipped code
under `web/features/drift-watch/` (kinds and statuses are API vocabulary, not sensors); colours only from
tokens (`tokenAdoption.test.ts` must pass); one component per file, at most 300 lines per shipped file;
loading, error and explicit empty state on every data component (`web/AGENTS.md`).

**D11. Three tasks, one owner, one stacked PR.** All paths are under `web/` (frontend-engineer).
DW-1 (helpers, tiles, Input health card) and DW-2 (format helpers, sparkline, episodes card) add building
blocks that nothing mounts yet; DW-3 wires the page, the panel and the deep link, deletes the old
components and updates the view tests. DW-2 is stacked on `agent/DW-1`, DW-3 on `agent/DW-2`, and the
stack lands as one PR, so `main` never carries unmounted components or a half-changed page.
*Alternative rejected:* one task — too large for one agent run (about ten new files plus the test rewrite).

## 4. Open points for Eugene

1. D6: default filter `all` (mockup shows `ongoing`).
2. D7: "collapsed" read as a 3-row preview.
3. D8: band jump scrolls the table, not the panel.
4. D2: Input health rows open the panel in input mode (not in the goal; keeps the input-only link and charts
   for inputs without episodes).
