# ADR-118: Drift chart load time — measure first, then a per-process series cache; the headline date; three small points

- Status: Proposed (plan only). §3 is the architect's; the points in §6 stay open until Eugene answers.
- Date: 2026-12-31
- Deciders: Eugene (goal, the rules in §1); architect (everything in §3)
- Tasks: DK-10, DK-11 (frontend-engineer); DP-1, DP-2 (backend-engineer). The cold-path task is **not written yet** (D3).
- Amends: ADR-117 D1 and §7.1 (a backend change is now planned), D5 (fill colour), D9/H1 (a second line under the gap caption).
  ADR-117 A1 (default window) is **not** changed; see §6 point 1.

## 1. Goal and rules

Eugene, production, 2026-12-31: `/drift-watch/chart` loads in 25-60 s. Rules: measure before choosing; the smallest
change; the numbers on the page stay identical; no migration; no production setting; backend and web tasks split by
owner. First task: why the headline reads "gap at end of data, 12/31/26" while the x axis seems to end near 27 Dec.
Small points: a decimal comma on the main chart's y ticks, a pale gap fill, a slow grey thumbnail in the side panel.

## 2. What was read, and what was not done

Read in this checkout on 2026-12-31 (it holds the DK-8 and DK-9 code: `requestHours` is in
`web/features/drift-watch/lib/driftChartSource.ts:59`):

- `src/api/routes/drift_watch.py:602-796` — the series route. Cold on every request: `load_hourly_frame` over
  `win_start - 10 weeks .. win_end + 1 h` (`:674-679`), `replay_series` over that whole frame (`:683`), one pydantic
  point per hour (`:685-697`). Episodes and labels are separate, small queries (`:705-739`).
- `src/api/services/drift_watch_service.py:185-250` — selects `timestamp` and the **whole** `data` JSON of every raw
  row in the range, loops over the rows in Python, then `resample("1h").mean()`.
- `src/models/drift_watch.py:1373-1486` — one Python iteration per hour; each builds a one-element `pd.Series` and
  calls `_score_hours` (`:1468`); a ridge refit about once per replayed week (`:776-817`).
- `src/db/models.py:453-490` — `raw_readings.data` is a JSON column; unique on tenant, greenhouse, timestamp.
  `src/db/upsert.py:146` has an `ON CONFLICT DO UPDATE`: a raw row may be rewritten in place (not traced further).
- Web: `hooks/useDriftChartSeries.ts`, `lib/driftChartSource.ts`, `lib/driftChartWindow.ts:63-69`,
  `lib/driftHeadline.ts:22-70`, `components/DriftHeadlineNumbers.tsx:32-37`, `DriftKChart.tsx`, `DriftMainChart.tsx`,
  `DriftScoreStrip.tsx`, `DriftChartThumbnail.tsx`, `hooks/useDriftWatch.ts:58-76`,
  `web/components/charts/UPlotChart.tsx:64-92`, `chartTheme.ts:13-14, 103-105`.

**Not done: nothing was run or timed.** The architect has no shell. The goal's "measure first" is therefore task DP-1,
not a section of this ADR, and no figure here is a measurement except Eugene's 25-60 s. Git state against
`origin/main` was not checked; each task has a step 0 that stops if its base does not hold the files named.

## 3. Decisions

### D1. Measure first (task DP-1): timings per phase, in the route's own log and in a local harness

The route logs one INFO line per series request with the milliseconds of each phase: reading the rows from the
database, building the hourly frame (the Python loop and the resample), the replay, building the points, and the
episode and label queries. A local harness seeds a year of raw rows, calls the route for the three requests the page
sends (13 weeks, 3 weeks, 52 weeks) and writes the measured table, with the time FastAPI spends encoding the response
(total minus the handler), to `docs/handoff/drift-watch-series-timing.md`.

| Option | For | Against |
|---|---|---|
| **Phase log in the route + local harness (chosen)** | The same line gives the real split on production after the merge, from the Railway log, with no setting; the harness makes the split repeatable and is the base for "identical numbers" checks | A log line per series request; the harness runs on SQLite, so its database share is not production's |
| Harness only | No shipped change | Production (Postgres, real row width and cadence) stays a guess; the next choice would rest on SQLite |
| Profile on production | Real numbers | Needs access or a setting; excluded by the rules |

The harness seeds at 1 row and at 12 rows per hour, because the production cadence and the number of JSON keys per
row are not known to the architect and both drive the database and loop phases.

### D2. A per-process cache of the replay result (task DP-2) — chosen now, before the numbers

It is the one candidate that is correct whatever DP-1 shows, because it skips every phase, and it cannot change a
number: a hit returns the points the same code built for the same inputs.

What repeats today, each one a full cold replay: the list's sparkline and the chart page's first series are the same
request; the side-panel thumbnail; a reload; back and forward; and **every label click**, which invalidates the whole
`["drift-watch"]` prefix (`hooks/useDriftWatch.ts:58-76`) and so refetches the 52-week series too.

- *Cached:* `points`, the replayed onsets and `reason` — the part of the response that comes from raw rows and the
  calibration. *Never cached:* the input row, episodes, labels, `replay_mismatch` and the onset reasons; they are
  queried and computed on every request as today, so a label shows at once.
- *Key:* tenant, greenhouse, input, `spec_json`, `calibration_json`, `last_processed_ts`, the input row's
  `updated_at`, `win_start`, `win_end`, and a fingerprint of the raw rows in the frame range (count, latest
  timestamp, highest id; one aggregate query with the filters of `load_hourly_frame`). The window is in the key
  because a replay's values depend on where it starts (ADR-117 L3), so a 13-week entry never answers a 52-week
  request.
- *Bounds:* 16 entries, least recently used out first; an entry is dropped 10 minutes after it was built. Both are
  module constants in `src/api/`, not settings.

| Option | For | Against |
|---|---|---|
| **Per-process cache keyed by inputs, window and a raw-row fingerprint (chosen)** | Numbers identical by construction; no migration, no setting; one replica, so one cache (ADR-009 §0.3) | The first request after an upload or a deploy is as slow as today (D3); memory per entry not measured |
| SQL-side hourly aggregation | Removes the row transfer and the Python loop | Only helps if DP-1 shows the read dominates; `AVG` in SQL sums in another order than pandas, so the last bits of every mean can differ — "identical" would have to be proven per dialect; the JSON operators differ between SQLite (tests) and Postgres; `_to_float_or_nan` (`drift_watch_service.py:518-526`) has to be reproduced in SQL |
| One shared replay for window and year | One replay instead of two | **Changes the numbers**: the same hour reads differently when the replay starts elsewhere (ADR-117 L3). Rejected by the rule |
| Daily-mean `step` for the year strip | Smaller body | The replay is still hourly, so it only removes encoding time; the year series also draws the charts for an older window and fits the speed (ADR-117 L2), so the web would need a second year request. Only if DP-1 shows encoding dominates |
| Persist the replay (table or Redis) | Survives a deploy | A migration or a setting; excluded |

*Why the 10 minutes:* an in-place rewrite of a raw row (`src/db/upsert.py:146`) changes neither the fingerprint nor,
if the shadow run fails (its errors are swallowed, `drift_watch_service.py:278-286`), the input row. The age limit
bounds that case; DP-2 traces the write paths and reports whether it can happen.

*Cost, not measured:* the fingerprint query on every request, hit or miss; memory for up to 16 entries of up to
8,737 points. DP-2 reports both. If uvicorn runs more than one worker, each has its own cache: still correct, fewer
hits.

### D3. The cold request: decided after DP-1, by the measured split

The cache does not shorten the first open after an upload or a deploy. Which change does depends on the phase that
holds most of the time, and two of the three candidates have different owners, so the task is written by the
architect once `docs/handoff/drift-watch-series-timing.md` and one production log line exist.

| DP-1 shows most of the time in | Next task | Owner |
|---|---|---|
| Reading rows from the database | Select only the spec's columns out of the JSON in SQL, values untouched, the mean still in pandas (identical numbers); SQL-side aggregation only if that is not enough | backend-engineer |
| The replay loop | Make `replay_series` cheaper per hour with the same output, pinned by a golden test on the harness data | ml-engineer (`src/models/`) |
| The frame loop or the point building | Build the frame and the points column-wise | backend-engineer |
| Encoding the response | The daily `step` for the year strip, with its web change | backend-engineer, then frontend-engineer |
| The request waiting behind another one | Run the replay off the event loop (the handler is `async` and the replay is synchronous CPU work, so one series request holds every other request on the replica) | backend-engineer |

No threshold is set here: the rule is "the largest share first", and the numbers are DP-1's.

### D4. The headline date (task DK-10, the first task): the date is right; the chart window ends earlier

Read, not run. `dataEndMs` is the timestamp of the last point of the last-13-weeks series
(`lib/driftHeadline.ts:22-28`), never `window_end`, and the caption prints it with `formatDate` in the browser's
zone, the zone uPlot uses for the ticks. The x range of both charts is the shown **window**, not the data
(`DriftKChart.tsx:158`, `DriftMainChart.tsx:145`). The default window is 21 days starting 3 days before the
episode's start (ADR-117 A1; `lib/driftChartWindow.ts:63-69`), so it ends 18 days after that start. For the
production episode (first detected 12/10, start a day or so earlier) that is 27 Dec. Any episode that started more
than 18 days before the end of the data shows the same: an axis that ends before the date in the headline. ADR-117
A1 named this as its cost, and §7 of that ADR misread the same screenshot as "data ends 12/27".

So the number and its date describe a moment that is not on the chart below, and nothing says so. That misleads as
much as a wrong date would.

**Change:** when the end of the data is after the end of the shown window, a muted line under the gap caption reads
"later than the chart below, which ends <date and time>". It follows the window while it is dragged and goes when
the window reaches the end of the data. The arithmetic of the gap, the caption and its date are unchanged.

DK-10 first proves the reading with tests on a fixture shaped like production (and one where `window_end` is days
after the last reading). If a test shows the date is in fact wrong, the worker stops and reports; the fix below is
then not the right one.

| Option | For | Against |
|---|---|---|
| **A line that says the gap is later than the chart (chosen)** | True for every window, default or dragged, ongoing or ended; ADR-117 A1 (Eugene's) is untouched | One more line under the number |
| End the default window at the end of the data for an ongoing episode | The number is on the chart at first sight | Changes A1; an old ongoing episode opens on many weeks (24 h mean); says nothing once the window is dragged or the episode has ended. Recommended as a second step, §6 point 1 |
| Compute the gap at the end of the window | Number and chart always agree | It is no longer "now"; the red rule (ADR-117 H3) would follow the window |

*Not changed, reported (§6 point 2):* `gapNow` averages whatever readings fall in the last 24 h, even one; the
24 h mean line needs 18 h of readings (ADR-117 A2).

### D5. The decimal comma on the y axis (task DK-11)

The code read here already gives both y axes the dot formatter (`DriftMainChart.tsx:155`,
`DriftScoreStrip.tsx:94`, `lib/driftFormat.ts:37-49`) and `UPlotChart` passes a y axis's `values` through
(`UPlotChart.tsx:70-90`). By reading, a comma cannot be drawn there. Either production ran a build without this
code, or a text reaches the canvas by a path the architect did not find.

DK-11 therefore tests the canvas itself: a browser context with a comma locale records every string drawn on a
canvas, and none may hold a digit, a comma and a digit. If the test passes on the unchanged base, the task changes no
code for this point, keeps the test and reports "not reproducible"; Eugene then checks production after a hard
reload. If it fails, the worker fixes the path it found.

### D6. A stronger gap fill (task DK-11; ADR-117 D5 changed)

A new token `gapFill` in `chartTheme.ts`: the warning colour at alpha 0.24, used only by the main chart's two bands.
`episodeBand` (0.12) and every other page keep their look. 0.24 is the strength the side-panel thumbnail already
uses for the same gap (`DriftChartThumbnail.tsx:43`), so the two pictures of one chart agree. Dark mode follows from
the same token.
*Alternative rejected:* raising `ANOMALY_BAND_ALPHA` — it would repaint the episode bands of Monitoring.

### D7. The slow grey thumbnail: no web change

Since DK-8 the thumbnail reads the table sparkline's series and sends its own request only for an episode older
than 13 weeks (`DriftChartThumbnail.tsx:159-162`). The grey block is its loading state while that series is
replayed on the server. D2 makes it immediate whenever the series was computed in the last 10 minutes; a cold one
is D3. Nothing in `web/` is planned for it.

### D8. Four tasks, two owners

| Task | Owner | What | After |
|---|---|---|---|
| DK-10 | frontend-engineer | Prove the cause of the headline date; the "later than the chart" line | — |
| DK-11 | frontend-engineer | Canvas test for the comma; `gapFill` | — |
| DP-1 | backend-engineer | Phase log, harness, measured table | — |
| DP-2 | backend-engineer | The cache | DP-1 |

DK-10 and DK-11 edit different files and can run in parallel. DP-2 waits for DP-1: both edit the series route, and
DP-2 measures its hit path with DP-1's harness.

## 4. Consequences

- No API, schema, OpenAPI or migration change; no new environment variable. The single-replica constraint is used,
  not touched.
- A series can be up to 10 minutes behind an in-place rewrite of raw rows that no upload run recorded.
- The first open after an upload or a deploy stays as slow as today until the D3 task lands.

## 5. Not verified by the architect

Every timing; the production cadence and row width; whether DK-8/DK-9 are on `origin/main` and deployed; whether the
comma is reproducible; the pixel strength of two overlapping bands at 0.24; memory per cache entry; the cost of the
fingerprint query on Postgres; the number of uvicorn workers.

## 6. Open points for Eugene

1. D4: should the default window of an **ongoing** episode end at the end of the data (ADR-117 A1 changed)? The
   architect recommends yes, as its own small task after DK-10.
2. D4: should "gap at end of data" need a minimum of readings in its 24 h, as the mean line does?
3. D2: 10 minutes and 16 entries are the architect's values.
4. D3: one production log line of a 52-week request (after DP-1 is deployed) is needed to write the cold-path task.
5. D5: if DK-11 cannot reproduce the comma, a hard reload of production decides whether it is still there.
