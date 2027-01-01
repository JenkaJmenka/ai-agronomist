# ADR-117: Drift Watch chart "K" on its own full-width page, with a thumbnail in the panel

- Status: Proposed (plan only; Eugene chose layout K and the page-plus-thumbnail shape, "Да давай", 2026-12-29; the points in §5 are the architect's readings and stay open until he answers)
- Date: 2026-12-29
- Deciders: Eugene (layout K, own page, thumbnail and "Open full width" in the panel, rules in §1); architect (everything in §3)
- Tasks: DK-1 .. DK-5 (frontend-engineer, one stacked PR). No backend task (D1).
- Amends: ADR-088 D2 (the panel no longer holds the full charts), D4 (sparkline size), D8 (the charts are replaced; the band jump goes). ADR-088 D1, D3, D5-D7, ADR-089 and ADR-091 are unchanged.
- Mockup: `/mnt/project-files/drift-charts-options/chart-K-light.png` (light mode)

## 1. Goal and rules

Today the table sparkline is 120x28 px (`components/DriftSparkline.tsx:10-11`), the shared panel is 28rem
(`web/components/ui/SidePanel.tsx:49`) and holds three stacked charts of 200/160/200 px
(`components/DriftSeriesCharts.tsx:114-183`, `DriftChart.tsx:49`). They are too small to read.

Layout K, top to bottom:

1. Three numbers: gap now between target and reference, days since the drift started, drift speed per day.
2. A full-year strip with a draggable window. It replaces the 13/26/52 week buttons.
3. One large main chart: target and reference lines, the area between them filled, the episode as a thin
   ribbon on top, labels next to the lines, no legend box.
4. A thin drift-score strip (the CUSUM statistic) with the alert threshold and a dot where it was crossed.

All charts share one time axis; its labels are drawn once, under the score strip.

Rules (Eugene): one shared panel component across pages, and `SidePanel` does not change for other pages;
light mode first; any backend change minimal and its own task; no other page is planned.

## 2. What was read (main checkout, 2026-12-29)

- `src/api/schemas/drift_watch.py:199-287` — a series point has `target`, `reference`, `residual`, `dev`,
  `s_pos`, `s_neg`, `alarm_dir`; the response has `h`, `sigma`, `alert_floor`, `min_shift`, `unit`, `kind`,
  `window_start/end`, `episodes[]`, `replay_onsets[]`, `replay_mismatch`, `reason`.
- `src/api/routes/drift_watch.py:558-559, 649-661` — default 13 weeks ending at the input's last processed
  timestamp; an explicit `start/end` of up to 53 weeks is accepted.
- `src/models/drift_watch.py:576-586, 1416-1427` — `reference` exists for every kind and
  `target - reference == residual`: *paired_probes* = second probe plus the ridge correction (not the raw
  second probe); *virtual_sensor* = the ridge prediction; *physics* = the Tetens humidity deficit. For a
  `derived` input the CUSUM columns are empty.
- `web/features/drift-watch/api/driftWatch.ts:198-271` — `fetchDriftWatchSeries` asks the default window
  first, reads the anchor from `window_end`, then asks the explicit range; `seriesWindow` centres on a focus
  outside the range. 52 weeks is already a value the UI requests today.
- `hooks/useDriftWatch.ts:81-95` (query key), `hooks/useDriftPanel.ts`, `hooks/useDriftPanelTarget.ts:48-102`,
  `hooks/useDriftDeepLink.ts:81-132`, `lib/driftWatchLink.ts:12-44`, `lib/driftSeries.ts`, `lib/sparkline.ts`,
  `components/DriftWatchPanel.tsx:31-84`, `DriftReviewRow.tsx:68-75`, `DriftEpisodeBands.tsx`,
  `DriftWatchView.tsx`, `web/app/drift-watch/page.tsx`.
- `web/components/charts/UPlotChart.tsx`, `chartTheme.ts:35-57` (canvas colours come from `chartTokens()`;
  the only translucent warning fill is `episodeBand`, alpha 0.12).
- `web/features/shell/Sidebar.tsx:29` — a nav entry is active only when `pathname === entry.href`.
- No e2e spec opens `/drift-watch` (`web/test/e2e/`).
- **"AI advice" in the panel:** the Drift Watch panel in this checkout renders the summary line, the charts,
  `DriftEpisodeDetails`, `DriftInputSummary` and `DriftFeedbackButtons`; nothing under
  `web/features/drift-watch/` mentions AI review or advice (it exists only under `web/features/feedback/`).
  The plan therefore removes exactly one panel child, the charts, and leaves every other child as it is, so
  an advice block that lands from another branch stays.

Not run: any command (the architect has no shell). Git state against `origin/main` and the remote branches
were not checked: the orchestrator confirms that `ADR-117` is free on every remote branch before committing.

## 3. Decisions

**D1. No backend change.** Everything K draws is in the series response today: both lines, the deviation,
the statistic, `h`, the stored episodes. The year strip uses the existing 52-week request; the main chart
and the score strip are slices of that same response, so dragging the window sends no request. "Days since"
and "ongoing" come from the episode the page already resolves.
*Cost, not measured:* each open of the full page runs the 52-week cold replay (up to 8,736 hourly points
with 8 fields). The 52-week button does the same today. *If it proves slow on Railway:* one small backend
task adds a daily-mean `step` to the series route for the strip only. Not planned now.
*Alternative rejected:* a new overview endpoint now — a backend change before any measurement shows a need.

**D2. Route and URL.** The page is `/drift-watch/chart` (`web/app/drift-watch/chart/page.tsx`) with the same
query keys as the list's deep link: `tenant`, `gh`, `input_id`, `episode`, `direction`
(`lib/driftWatchLink.ts:12-16`), plus the window `chartFrom` / `chartTo` (ISO-8601 UTC, whole hours). One URL
names one episode (or one input, when `episode` is absent) and its window; a reload reproduces the view.

| Option | For | Against |
|---|---|---|
| **`/drift-watch/chart?input_id&episode&direction` (chosen)** | Same keys as the panel, so "Open full width" and "Back" only swap the path; `buildDriftWatchHref` and `useDriftPanelTarget` are reused; the backend link builder is untouched | The episode is in the query, not the path |
| `/drift-watch/[inputId]/[episode]` | Path reads as a resource | An episode key is an input, a direction (`+`/`-`) and a timestamp: three encoded segments; a second parser for the same identity |

The window keys are absent until the user moves the window (no URL write on read, as ADR-089 D3). A missing,
unparseable or out-of-year window falls back to the default. `driftWeeks` is no longer read.

**D3. The year and the default window.** The year is the 52 weeks ending at the input's last processed
timestamp (server anchor, never the browser clock), shifted to hold the episode when it is older
(`seriesWindow`, unchanged). Default window: the last 13 weeks of the year; when the episode's start
(`onset_estimate_ts ?? first_detected_ts`) is outside it, 13 weeks centred on that start, clamped to the
year. Smallest window 7 days; largest the whole year.

**D4. The year strip.** An SVG line of the daily mean of `dev` over the year (the drift is visible at year
scale; the raw readings would show the season instead), with stored episodes as thin marks and the window as
a shaded box with two handles. Drag the box to move, a handle to resize; the charts follow while dragging
and the URL is written once on release. Keyboard: each handle is a `role="slider"` (Arrow = 1 day,
Shift+Arrow = 7 days) and the box moves by 7 days per Arrow. It replaces the week buttons.

**D5. Main chart for paired probes.** Two uPlot lines: `target` (solid, `--chart-1`) and `reference`
(dashed, `--chart-2`), the area between them filled (`chartTokens().episodeBand`), in native units. Labels
sit at the right end of each line in the line's colour: `<target_channel> (target)` and `reference`.
No legend box. The x axis is hidden here and drawn on the score strip.
The reference is what the target is expected to read given the second probe, not the raw second probe, so
the label is "reference", not the mockup's "reference probe".
*Fill colour:* the existing token is paler than the mockup. A stronger fill needs one additive token in
`chartTheme.ts`; left out until Eugene sees the real page.

**D6. Main chart for every other kind (deviation).** `kind !== "paired_probes"`, or a paired input whose
points carry no finite reference: one line of `dev` (deviation from the input's normal, native units), a
zero line labelled "normal", the area between the two filled, and the `±alert_floor` as dashed lines
labelled "alert floor". The choice is by kind and data, never by a channel name.

| Option | For | Against |
|---|---|---|
| **Deviation with zero line and alert floor (chosen; Eugene's hint)** | The y scale is the drift itself, so a 0.5-unit drift fills the chart; the floor shows how far it is from alerting; same chart the operator knows from the old residual chart | Not the same picture as paired inputs |
| Measured vs model-expected as two lines | Same picture for all kinds; the data exists | The daily swing sets the y scale and a small drift is a hairline between two lines; "expected" is a model output, and the label would suggest a second sensor |

**D7. Episode ribbon.** Each stored episode in the window is a 6 px bar along the top of the main chart from
its start to `last_confirmed_ts`, coloured by label (not labelled / confirmed / false alarm, the colours of
`BAND_CLASSES`), dashed outline when suppressed. The page's episode carries the text `Episode · ongoing` or
`Episode · ended <date>`; every other ribbon is a link to that episode's chart URL (same window). This
replaces the full-height bands and their jump to the table row (ADR-088 D8).

**D8. Drift-score strip.** One line, about 110 px high: `s_pos` for a `+` episode, `s_neg` for a `-`
episode, the larger of the two per hour in input mode; `h` as a dashed line labelled "alert threshold"; a
dot on that line at each stored episode's `first_detected_ts`. The caption reads "Drift score (alert when
above the line)" and, for the page's episode, "detected <date>". With no `h`: no line and no dots. With no
finite score (a `derived` input): the text "No drift score for this input." and the main chart draws the
time axis itself.
*Wording:* "detected", not the mockup's "alert fired": a shadow input crosses the threshold without sending
an alert.
*Replay alarms:* only stored episodes are drawn. The "Show replay alarms" toggle goes; when
`replay_mismatch > 0` one muted line under the charts says that replay alarms without a recorded episode are
not shown.

**D9. The three numbers** (pure functions, unit tested; a dash when a value cannot be computed):

- *Gap now*: paired — the mean of `target - reference` over the last 24 h of data, signed, caption
  "gap now (target vs reference)". Deviation mode — the mean of `dev` over the same 24 h, caption
  "deviation now (from normal)". Red (`text-sev-critical`) when the 24 h mean of `|dev|` is at or above
  `alert_floor`. "Now" is the end of the data, not the browser clock.
- *Days*: from the episode's start to the end of the data when ongoing ("since drift started"), else to
  `last_confirmed_ts` ("drift lasted"). Whole days.
- *Speed*: the least-squares slope of `dev` against time over that span, per day, signed. Needs at least
  48 h and 24 finite points.

In input mode (no episode) days and speed show a dash.
*Sign:* the mockup shows -3.1 with the target above the reference. The plan uses `target - reference`
(positive when the target reads high), the sign the API and the Offset column already use.

**D10. The side panel.** `DriftWatchPanel` swaps `DriftSeriesCharts` for a thumbnail and a link styled as a
button, "Open full width", to the chart URL of the same episode or input. Every other child of the panel and
`SidePanel` itself are untouched. The thumbnail is an SVG of the main chart (two lines with the filled gap,
or the deviation with its zero line; the episode's ribbon) over the 13-week series, not interactive, no
uPlot. The full page has a "Back to Drift Watch" link that reopens the list with the panel on the same
episode.
*Unified-component rule:* no new panel, no `SidePanel` prop, no width change.

**D11. Table sparkline 240x56**, same content (ADR-088 D4), same single request per input.

**D12. Removed after the switch:** `DriftSeriesCharts`, `DriftChart`, `DriftChartLegend`,
`DriftEpisodeBands`, `DriftReplayOnsetTicks`, the chart functions of `lib/driftSeries.ts` that nothing
imports, `DRIFT_WINDOW_WEEKS`. The test that the window is anchored on the server's `window_end` moves to
the chart page's tests.

**D13. Constraints every task carries** (ADR-088 D10): no channel or sensor name literal in shipped code;
colours only through tokens (`web/test/tokenAdoption.test.ts`), which also gives dark mode; one component per
file, at most 300 lines; loading, error and empty state on every data component; no new dependency.

**D14. Five tasks, one owner, one stacked PR.** All paths are under `web/` (frontend-engineer).
DK-1 pure functions; DK-2 window hook and year strip; DK-3 the K charts; DK-4 the page, the link and an e2e
spec; DK-5 the panel thumbnail, the sparkline size and the removals. DK-1..DK-4 add things nothing links to
yet; DK-5 makes the switch. Each is stacked on the one before, and the stack lands as one PR.

## 4. Consequences

- The sidebar entry "Drift Watch" is not highlighted on `/drift-watch/chart` (`Sidebar.tsx:29` compares the
  whole path). The shell is shared by every page and is not changed here; the page has its own back link.
- The full page has no review buttons; labelling stays in the panel, one click back.
- No API, schema, migration or OpenAPI change. The single-replica constraint is untouched.

## 5. Open points for Eugene

1. D5: label "reference" instead of "reference probe"; the fill is paler than the mockup until a token is added.
2. D8: "detected" instead of "alert fired"; the replay-alarm toggle is removed.
3. D9: sign of the gap (`target - reference`); the speed is a fitted slope, not gap divided by days.
4. §4: sidebar highlight on the chart page; no review buttons on the chart page.
5. D1: measure the 52-week request on Railway after the merge; the daily-mean `step` task only if it is slow.
6. §2: there is no AI advice in the Drift Watch panel in this checkout.

## 6. Amendment 2026-12-29: what the built page showed (task DK-7)

Source: light-mode screenshots of the built stack DK-1..DK-6,
`/mnt/project-files/drift-charts-options/built/built-page-v1.png` and `built-panel-v1.png` (Eugene). Five
defects, one fix task (DK-7, stacked on `agent/DK-6`, same PR). The decisions below are Eugene's unless
marked "architect".

**A1. D3 changed: the default window is 3 weeks, anchored on the episode.** It starts 3 days before the
episode's start (`onset_estimate_ts ?? first_detected_ts`) and is 21 days long, clamped to the year. In
input mode (no episode) it is the last 21 days of the year. The 13-week default and the "centre on the
episode" rule are gone. Smallest window (7 days) and largest (the year) are unchanged.
*Why:* at 13 weeks the main chart drew about 90 daily swings as a solid band and the gap could not be seen.
*Cost:* for an episode older than 18 days the default window ends before the end of the data; the year
strip shows the rest and the three numbers are still computed on the whole series. "3 days" is the
architect's reading of "a few days".

**A2. D5 changed: raw lines up to 3 weeks, the 24 h mean above.** In paired mode a window of at most
21 days draws the raw series as before. A longer window draws, for target and for reference, the mean of
the finite readings of the trailing 24 h at each point (two smooth lines, the gap filled as before), with a
note under the chart that says so. The mean is computed once per series, not per window move, and the
uPlot options do not change when the resolution changes (DK-6 M1 holds).

| Option | For | Against |
|---|---|---|
| **Trailing 24 h mean at every point (chosen, architect)** | Removes a daily swing exactly; the line's end is the same 24 h the "gap now" number averages (D9), so chart and number agree; no partial-day artefact at the end of the data | The line lags the readings by about 12 h; no value for the first 18 h of the series or after a gap |
| Mean per UTC day (`dailyMeans`, already used by the year strip) | Fewer points; code exists | The last, partial day is biased by the swing, exactly where "now" is read |
| Min/max envelope per day | Shows the swing size | Two bands overlap and hide the gap again |

A point gets a mean only when the readings in its trailing 24 h reach back at least 18 h; otherwise it is
empty (architect). Deviation mode (D6) is unchanged at every width: `dev` is a residual without the daily
swing, and averaging would hide short excursions against the alert floor (architect).

**A3. D10 follows A2 (root cause of the "solid green block").** The thumbnail's fill was not wrong: it
drew 13 weeks of raw hourly lines into 400 units, so the target line itself painted a block. The thumbnail
now applies the A2 rule to its own series span (13 weeks, so the 24 h mean): two thin lines, the gap
shaded. It stays at 13 weeks, so it still shares the panel's request.

**A4. D5 changed: labels in a right gutter.** Both K charts and the year strip reserve the same gutter to
the right of the plot. Line labels and "alert threshold" sit in it at the height of their line's last
value, cut with an ellipsis (full text as tooltip) when a channel name is longer than the gutter.
*Alternative rejected:* a white halo over the lines — still covers the newest data, the part read first.

**A5. D5/D8 changed: y-axis titles.** uPlot draws no axis label. The unit (main chart) and `σ` (score
strip) are horizontal text above the top-left corner of each plot, in the axis column. The plot area now
starts at the axis width alone; the three rows keep one left edge and get one right edge.

**A6. D9 changed: precision of the speed.** The speed is printed with 2 to 3 significant digits
(`+0.05 u/day`, `+1.23`, `+12.3`, `+123`; below 0.001 it reads `0`). The gap keeps one decimal.
*Open point (architect):* a gap under 0.05 units has the same defect (`+0.0`); not changed here because the
goal names the speed only.

## 7. Amendment 2026-12-31: what production showed (task DK-8)

Source: Eugene's check on production with real data,
`/mnt/project-files/drift-charts-options/built/prod-check-2026-12-31.jpg` (episode temperature, direction
down, offset -2.158, first detected 12/10, data ends 12/27). One task, DK-8 (frontend-engineer, base
`origin/main`, no backend change). The required behaviour is Eugene's; the rules marked "architect" are
the architect's and stay open until he answers.

### 7.1 Slow load (D1 changed)

**Measured (Eugene, production):** `/drift-watch/chart` shows a skeleton for about 45-60 s.

**Cause (read in the code, not timed):** `fetchDriftWatchSeries` (`api/driftWatch.ts:248-268`) sends two
requests one after the other, the server default of 13 weeks (only to learn the anchor `window_end`) and
then the explicit 52 weeks, and the page draws nothing until the second one is back. The 13-week response
is thrown away. The route replays cold over the window plus 10 weeks of history before it
(`src/api/routes/drift_watch.py:674-683`, `DRIFT_WATCH_BASELINE_WEEKS = 8` plus 2), synchronously inside
the async handler, so two series requests on the single API replica run one after the other.

| Request | Hourly points returned (at most) | Weeks the server replays | Body, expected (not measured) |
|---|---|---|---|
| Server default, 13 weeks | 2,185 | 23 | about 0.3-0.45 MB |
| Selected window, 3 weeks | 505 | 13 | about 75-100 KB |
| Year, 52 weeks | 8,737 | 62 | about 1.3-1.8 MB |

Today nothing is drawn before 23 + 62 = 85 replayed weeks. The body sizes assume 150-200 bytes per point
(8 fields) and are estimates. If the time is proportional to the replayed weeks (an assumption), the
13-week request is about a quarter of today's wait. Nothing here was timed by the architect.

**L1. Three series, drawn as each arrives.**

1. *Last 13 weeks* (the server default, no `start`/`end`). It is the first request today too, because it
   is the only way to learn the anchor. It has the same query key as the table sparkline
   (`DriftSparkline.tsx:34`), so a visit that comes from the list has it in the cache and paints at once.
2. *The selected window alone* (explicit `start`/`end`, whole hours), only when the window (default or
   from the URL) is not inside the last 13 weeks.
3. *The year* (explicit 52 weeks, bounds from `seriesWindow` and the anchor), sent only after the series
   that gives the first paint has settled, so it never queues ahead of it on the one replica.

**Answer to "can the sparkline's 13-week series be the first paint": yes**, whenever the selected window
lies inside it. That is the default window of every episode that started in the last 13 weeks minus
3 days, the input mode, and the production case above. It also holds the end of the data, which the
numbers need and a 3-week window of an older episode does not.

| Option | For | Against |
|---|---|---|
| **13 weeks first, the window alone only when older (chosen, architect)** | No new request in the common case (today's first request is reused, often from the cache); the numbers have the end of the data; the anchor stays the server's | A cold direct open waits for 23 replayed weeks, not 13 |
| The 3-week window first, always | Smallest first request | The default window is clamped to the year, which needs the anchor, so the 13-week request is sent anyway; two replays before the first paint instead of one; the numbers would wait for a third |
| A cheaper year from the backend (daily `step`, or a cached replay) | Removes the cost at the source | A backend change; the goal excludes it. It is the next step if the year strip is still too slow |

**L2. Which series draws what** (one series per picture, never two mixed):

- Main chart and score strip: the last 13 weeks when they cover the shown window; else the year when it
  has arrived; else the window's own series. While none is there the two charts show a skeleton.
- Numbers: gap and days always from the last 13 weeks (they end at the end of the data). Speed from the
  last 13 weeks when the episode starts inside them, else from the year; until the year arrives it shows
  a placeholder.
- Year strip: the year only. Until it arrives the strip shows its own skeleton and cannot be dragged; if
  the year request fails the strip shows the error and the charts stay.
- Ribbons, strip marks and detection dots: the stored episodes of the year when it has arrived, else of
  the series that draws the chart.

**L3. A window outside what is loaded.** Before the year arrives the window can change only through the
URL (a ribbon link, back/forward, an edited link), because the strip is not there yet. Such a window gets
its own request at once (rule 2) and the charts show a skeleton until it or the year arrives, whichever
is first. After the year arrives every window is a slice of it and no request is sent, as before.

*Cost (architect, not measured):* a cold replay's deviation and score for one hour depend on where the
replay starts (rolling refits use the history before the window, `src/models/drift_watch.py:1383-1405`).
The same hour can therefore read slightly differently in the 13-week, the window and the year series.
L2 keeps the picture a function of the window alone in the common case; for a window older than 13 weeks
the charts are redrawn from the year when it arrives and may shift. The headline numbers now come from
the 13-week replay, not the 52-week one, so "+3.8" may differ in the last digit. To be looked at on
production.

**L4. Side-panel thumbnail.** It never asked for 52 weeks: it asks for 13 (`DriftChartThumbnail.tsx:27,
132-139`). What it does wrong is the query key: in episode mode the key carries the episode time, so it
does not share the sparkline's cached series and replays the same 13 weeks a second time, and a third
request follows for an episode older than 13 weeks. Changed: the thumbnail reads the sparkline's series
first and sends a request (13 weeks around the episode) only when the episode is outside it.

**To measure on production after the merge (Eugene):** time to the main chart on a cold direct open and
from the list; time to the year strip; body sizes of the three requests.

### 7.2 Headline gap against the episode arrow (D9 changed)

Both figures are right and belong to different times: the episode's offset is taken at detection (12/10),
"gap now" is the mean of the last 24 h of data (12/27), and the sign changed in between. The arithmetic
is not changed.

**H1. Caption with its date.** "gap at end of data, <date> (target vs reference)"; in deviation mode
"deviation at end of data, <date> (from normal)" (architect, by analogy). The date is the last timestamp
of the last-13-weeks series, printed like the date in "First detected".

**H2. Second line when the sign is opposite.** When there is an episode and the printed gap has the
opposite sign to its direction: a muted line "opposite to the episode (down): gap has reversed since
<first detected date>" ("up" for a + episode; "deviation has reversed" in deviation mode). No line when
the gap prints as 0.0 (architect).
*Open point (architect):* the direction is the sign of `dev` (residual minus the level in force), the
paired gap is target minus reference. With a level far from zero the two could differ in sign without a
reversal. The rule compares the printed number, as asked.

**H3. Red** only when the 24 h mean of `|dev|` is at or above `alert_floor`: the rule of D9, unchanged,
whether or not the second line is shown.

**H4. One number formatter.** The y axis printed "22,5" because uPlot formats ticks with
`Intl.NumberFormat(navigator.language)` (`node_modules/uplot/dist/uPlot.esm.js:442`), while the numbers
use `toFixed`. Every number of the Drift Watch feature, the tick values of both K charts included, now
goes through one function in `lib/driftFormat.ts`: a dot, no grouping.
*Not in this task:* the charts of other pages (`web/components/charts/`) keep uPlot's default; dates and
times stay in the browser's locale.

### 7.3 After the code review of DK-8 (task DK-9, 2026-12-31)

Source: `docs/review/agent-DK-8.md` (PASS WITH NOTES). Eugene's rule: every review comment is applied in
the same PR, so DK-9 runs on top of `agent/DK-8`. Findings N3, N4, T1 and T2 change no decision. Two do:

**L1a. The year's bounds are fixed for the visit (L1 point 3 narrowed; review N2).** The bounds are taken
from the anchor (`window_end`) of the *first* last-13-weeks response of a visit and kept while tenant,
greenhouse, input and episode stay the same. A later refetch of the last 13 weeks that returns a newer
`window_end` updates the numbers but does not move the year. The anchor is still the server's, never the
browser clock. Before, every moved `window_end` changed the year's query key: the loaded year was dropped,
the strip went back to its skeleton and a second 62-week replay (and possibly a window replay) hit the
one replica.

| Option | For | Against |
|---|---|---|
| **Bounds fixed per visit (chosen, architect)** | No second year replay; the strip and the window never jump under the user; the bounds object is stable, which also settles review N4 | Data that arrives during a visit shows in the numbers but not in the year strip until the page is reloaded or another input is opened |
| `placeholderData: keepPreviousData` on the year query | Smallest edit; the strip follows the data | The second 62-week replay is still sent for each new hour; the strip would be drawn against new bounds from a series with the old ones (L2 broken for a while); with the year "started" flag reset and the window request disabled by the placeholder, the new year may never start |

**L1b. The window's own request is rounded outward (L1 point 2 made exact; review N1).** "Whole hours"
means: start rounded down, end rounded up, so the response always holds the window it was asked for. The
server echoes `start`/`end` as `window_start`/`window_end` (`src/api/routes/drift_watch.py:649-654`) and
rounding to the nearest hour could return a series that did not cover a window with minutes in it (an
edited or old link), leaving the skeleton up until the year arrived. A window is at most 52 weeks, so the
rounded request is at most 52 weeks and 2 hours, under the route's 53-week limit (`:559`, `:657`). The
URL still writes the nearest hour (`toIsoHour`, unchanged).

*Not in DK-9 (reported by the review, no finding id):* one shared constant for the three `13`-week
values (`TAIL_WEEKS`, `THUMBNAIL_WEEKS`, `SPARKLINE_WEEKS`); P1 (branch base) is the orchestrator's.
