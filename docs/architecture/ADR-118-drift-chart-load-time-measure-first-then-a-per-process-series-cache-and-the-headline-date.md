# ADR-118: Drift chart load time — measure first, then a per-process series cache; the headline date; three small points

- Status: Built and reviewed, not merged. DK-10, DK-11 and DP-1 to DP-4 are on `claude/project-thread-5xwm93`; the
  code review (`docs/review/claude-project-thread-5xwm93.md`, 2026-12-31) is PASS WITH NOTES; DP-5 (D10) applies its
  notes in the same PR. §3 is the architect's; the points in §6 stay open until Eugene answers.
- Date: 2026-12-31
- Deciders: Eugene (goal, the rules in §1; "all review comments are applied in the same PR"); architect (everything
  in §3)
- Tasks: DK-10, DK-11 (frontend-engineer); DP-1, DP-2 (backend-engineer). Cold path, added 2026-12-31 after DP-1's
  table (D9): DP-3 (ml-engineer), DP-4 (backend-engineer). Review notes (D10): DP-5 (backend-engineer).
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

### D9. The cold request, decided from DP-1's table (tasks DP-3, DP-4) — amendment of 2026-12-31

(The goal asked for this as "D5"; D5 to D8 were taken, so it is D9.)

*Measured* (`docs/handoff/drift-watch-series-timing.md`, DP-1, 2026-12-31, in-memory SQLite, one run): the replay
is the largest phase in all twelve rows, 68.9-97.1 % of the wall time; a 52-week request spends 2.8-4.0 s in it.
*Reported by Eugene, not measured here:* 25-30 s of replay for 52 weeks on production. The DP-2 cache makes a
repeat visit take 10-51 ms in the same harness, and leaves the first request as slow as before. By D3's rule
("the largest share first") the next task is the replay loop; the event-loop line of D3's table follows it.

**DP-3 (ml-engineer): `replay_series` cheaper per hour, output identical to the last bit.** The worker profiles
first and takes the smallest change the profile supports. Read, not run (`src/models/drift_watch.py:1444-1479`,
`:776-817`, `:837-1004`): each hour builds a one-row `pd.Series`, parses stored timestamp strings back into
`pd.Timestamp` several times, and reads three values through `.iloc`; and while a refit is due but refused (too
little baseline, `:699-720`), `_maybe_rolling_refit` returns a new object every hour, so `:1447-1456` recomputes the
residual of the whole remaining frame every hour. Which of these holds the time is the profile's answer, not this
ADR's.

How "identical" is pinned:

| Option | For | Against |
|---|---|---|
| **A frozen copy of today's code in `tests/`, compared bit for bit in the same process (chosen)** | Independent of machine, Python and BLAS build: both sides run on the same one. The copy is checked against the base mechanically (same syntax tree). It also times old against new in one run, so "cheaper" needs no second checkout | About 500 lines of old code live under `tests/models/` until someone removes them |
| A committed golden file of numbers | Small | The handoff shows the same request giving 415,326 bytes on Python 3.13 and 415,347 on 3.12: the last digits move with the build, so a file written on the worker's machine can fail on CI for no fault of the code — or would need a tolerance, which is not "identical" |
| Compare with hour-by-hour `DriftWatch.update` only (the existing test) | No copy | Pins the alarms, not `target`, `reference`, `dev`, `s_pos`, `s_neg` bit for bit; and `update` shares the helpers that may change |

The frozen copy holds the five functions that decide the order of work (`replay_series`, `_score_hours`,
`_maybe_rolling_refit`, `_rolling_refit`, `DriftWatch.update`). The functions that compute numbers (`_fit_ridge`,
`_predict_ridge`, `_residual_with_reference` and the rest named in the task) are not changed at all. Because
`_score_hours` and the refit helpers also serve the upload path, the same task pins `DriftWatch.update`: equal
events and equal state against the frozen copy, hourly and in weekly batches. Cases: the harness data (the frame of
the 52-week request), several refits, refused refits, NaN hours, a derived input, a physics input, bounds, an empty
frame. No speed target is set; the test prints old and new seconds on request and the verifier reads them.

*Rejected for now:* a vectorised CUSUM (the accumulator has resets and episode state; an equal result would have to
be proven hour by hour — a larger change than the rule allows before the cheap ones are measured); numba or any new
dependency; a replay shared between windows (changes the numbers, D2).

**DP-4 (backend-engineer): the replay runs in a worker thread, one at a time.** Today the handler is `async` and
calls `replay_series` inline (`src/api/routes/drift_watch.py:722`), so for the whole replay the single replica
answers nothing: no other page, no live reading, no health check.

| Option | For | Against |
|---|---|---|
| **`asyncio.to_thread`, at most one replay at a time per process, and a second look at the cache after waiting (chosen)** | The event loop stays free. The replays still finish one after another, as today, so the first sparkline of a list appears after one replay, not after all of them. A reload during a slow load finds the first request's result instead of computing it again | A dozen lines more than a bare `to_thread`; one more key in the log line (`queue_ms`) |
| Bare `asyncio.to_thread` | Three lines | The replay is Python under the GIL: N cold requests would run in N threads, each N times slower, all finishing together. And a duplicate request, which today waits and then hits the cache, would compute a second time beside the first |
| A process pool | Real parallelism | The frame and the calibration would be pickled across; the cache is per process (D2); more memory on one replica. Not the smallest change |
| Make the route a sync `def` (Starlette's thread pool) | No explicit call | The route's database calls are `await`ed on an async session; it would mean a second session type |

Only the `replay_series` call moves; the frame load and the point building stay where they are (they are 1-9 % in the
table). Numbers do not change: the same function gets the same arguments.

DP-3 follows DP-2 (merged). DP-4 follows DP-3: it re-runs the harness once with both changes and adds the result to
the handoff file, which is backend-engineer's.

| Task | Owner | What | After |
|---|---|---|---|
| DP-3 | ml-engineer | `replay_series` cheaper per hour; frozen-copy test; `update` pinned | DP-2 |
| DP-4 | backend-engineer | Replay off the event loop, one at a time; harness re-run | DP-3 |

No migration, no setting, no schema or OpenAPI change, no new dependency.

### D10. The code review's notes (task DP-5) — amendment of 2026-12-31

The review of the branch (`docs/review/claude-project-thread-5xwm93.md`) has ten notes and no blocking finding.
Eugene's rule: every review comment is applied in the same PR. Where each note goes:

| Note | What | Where it goes |
|---|---|---|
| N1 | A request that did wait can skip the second cache look and log `queue_ms=0` | DP-5, code |
| N3 | The cache module's docstring gives a reason that DP-4 made untrue | DP-5, docstring |
| N4 | The cancellation branch of the turn has no test | DP-5, test |
| N5 | Type hints | DP-5, annotations |
| N8 | Duplicated test helpers | DP-5, one helper module |
| N2, N7, N9 | Cache memory; the two bounds; the fingerprint's cost on Postgres | §6 points 8, 3 and 9. No code |
| N6 | Task records | The orchestrator's. This header's status line is updated here |
| N10 | The 10-minute staleness window | Already accepted in §4. No action |

**One task, one owner (Eugene).** DP-5 is backend-engineer's. Its source files are under `src/api/`. Its test files
are the tests that DP-1, DP-2 and DP-4 (all backend-engineer) wrote for this same change, so they are listed in its
`files_scope` as the tests of its own change. It starts from the PR branch (`base_ref`), not from `origin/main`,
because DP-4 is not merged yet.

**N1: look again always, and measure the wait always.** Read at `src/api/routes/drift_watch.py:621-624` and
`:773-777`: `waited = lock.locked()` is taken before `await lock.acquire()`. Between a holder's release and the
next waiter's wake-up the lock reads as free, but `acquire()` still queues a newcomer behind that waiter. The
newcomer waits a whole replay and is told it did not.

| Option | For | Against |
|---|---|---|
| **After `acquire()`, always call `series_cache.get` again; `queue_s` is the measured time of `acquire()`, with no condition (chosen; the review's fix)** | No state to get wrong: the flag goes. The extra look is one dict lookup on a path that is about to replay for seconds | `queue_ms` is now a measurement on every miss. A request that did not wait measures well under a millisecond, so the whole-number log value stays 0 |
| Derive "will wait" from the lock's waiter list | Keeps the flag | Reads a private attribute of `asyncio.Lock` |
| Leave it | No change | The log line that D3 and §6 point 7 decide from can be wrong, and an identical request can replay twice under the turn |

This is the only behaviour change of DP-5. The numbers on the page do not change: a hit returns what the same code
stored. The format of the log line does not change.

**N1's test names the exact state.** The race needs a request that reaches the turn after the holder released and
before the first waiter woke. DP-5's spec gives a construction that reaches it in one event loop without timing
luck (the holder's `series_cache.put` opens a gate the third request waits on, so that request is resumed first).
The architect did not run it. The verifier decides by mutation: with the old condition back, the test must fail.

**N4: a test that cancels the request while its replay is parked.** It checks that a second cold request does not
start its replay before the parked one ends, and that it then answers 200. The verifier mutates both ways the branch
can be wrong (release at once; never release). *Not covered:* an orphaned replay that raises
(`drift_watch.py:598-602`). The review did not ask for it; it is the same callback and the same `lock.release()`.

**N5: one correction to the review.** The review asks for `tuple[int, Optional[datetime], Optional[int]]` at
`drift_watch_service.py:190` and `:213`. Line 213 is `raw_fingerprint`, and that type is right for it. Line 190 is
`_raw_frame_conditions`, which returns SQL conditions, so it gets `tuple[ColumnElement[bool], ...]`. The timings
dict becomes a `TypedDict` with optional keys (`db_read_s`, `frame_s`, `raw_rows`), defined beside
`load_hourly_frame`, which fills it. No type checker runs in CI (no `mypy` or `pyright` in `.github/workflows/`), so
the hints are checked by reading.

**N8: one helper module, `tests/api/_drift_watch_series_helpers.py`** (the name follows the `_..._helpers.py` and
`_..._fixtures.py` files already in `tests/api/`). It holds the picker of the timing log line, the reader of one
`key=value`, and the "direct replay → expected points" builder. No test is added, removed or renamed for N8. The
timing harness is skipped in CI, so DP-5 runs it once to prove its parser still reads the line.

| Task | Owner | What | After |
|---|---|---|---|
| DP-5 | backend-engineer | Review notes N1, N3, N4, N5, N8 | DP-4 |

## 4. Consequences

- No API, schema, OpenAPI or migration change; no new environment variable. The single-replica constraint is used,
  not touched.
- A series can be up to 10 minutes behind an in-place rewrite of raw rows that no upload run recorded.
- The first open after an upload or a deploy stays as slow as today until the D3 task lands.
- D9: after DP-4 a cold series request no longer stops the replica, but it is not faster by that: one replay still
  uses one core. Only DP-3 shortens it, and by how much is not known before its profile.
- D9: a request that waits for its turn keeps its database connection (it has already run two queries). The pool is
  5 + 5 with a 15 s wait (`src/db/session.py:74-76`). More than ten cold series requests at once can therefore make
  another request fail. The same holds today, where the waiting handlers are suspended at their first query; DP-4
  reports it and does not change it.
- D9: a frozen copy of the replay code lives in `tests/models/` and has to be removed or refreshed by a task if the
  replay's numbers are ever changed on purpose.
- D10: `queue_ms` is the measured wait for the turn on every miss. A value above 0 now always means the request
  waited; before DP-5 a request that waited could log 0.
- D10: until §6 points 3, 8 and 9 are answered, the cache ships with 16 entries and 10 minutes, its memory per
  process is bounded only by arithmetic, and hit latency on production is not known.

## 5. Not verified by the architect

Every timing; the production cadence and row width; whether DK-8/DK-9 are on `origin/main` and deployed; whether the
comma is reproducible; the pixel strength of two overlapping bands at 0.24; memory per cache entry; the cost of the
fingerprint query on Postgres; the number of uvicorn workers.

For D9 (nothing run, the architect has no shell): which lines of the replay hold the time; whether any change
keeps the output identical (a row's residual may depend on where the vectorised pass starts — the test decides);
how long the frozen-copy test takes on CI (the limit is 300 s per test, `backend-tests.yml:92`); how many series
requests the list page sends at once; the production split of the 25-30 s.

For D10 (nothing run): that the construction in DP-5's spec reaches the N1 race state; that cancelling the client
task of `httpx.ASGITransport` cancels the handler through the app's middleware; whether
`claude/project-thread-5xwm93` holds `agent/DP-4` as `dispatch.sh` requires; the review's line numbers were checked
against this checkout by reading, and they match.

## 6. Open points for Eugene

1. D4: should the default window of an **ongoing** episode end at the end of the data (ADR-117 A1 changed)? The
   architect recommends yes, as its own small task after DK-10.
2. D4: should "gap at end of data" need a minimum of readings in its 24 h, as the mean line does?
3. D2: 10 minutes and 16 entries are the architect's values. **Still open, and shipped as they are** (review N7):
   `SERIES_CACHE_MAX_AGE_S = 600` and `SERIES_CACHE_MAX_ENTRIES = 16`
   (`src/api/services/drift_watch_series_cache.py:31-32`). Decide together with point 8.
4. D3: one production log line of a 52-week request (after DP-1 is deployed) is needed to write the cold-path task.
5. D5: if DK-11 cannot reproduce the comma, a hard reload of production decides whether it is still there.
6. D9: if DP-3's measured gain leaves the first 52-week load too slow, the next candidates each cost something the
   rules exclude today: a persisted replay (a migration), or fewer hours replayed for the year strip (other
   numbers). The architect recommends deciding after DP-3's figures, not before.
7. D9: should a waiting series request give its database connection back while it waits? Not planned; it needs its
   own task.
8. D2, review N2 — cache memory. Open, no code planned. *Measured* (DP-2's harness,
   `docs/handoff/drift-watch-series-timing.md`, "Memory of one 52-week entry"): about 11.1 MB per 52-week entry,
   about 1.27 kB per point. *Arithmetic, not measured:* 16 such entries are about 178 MB in the one process.
   *Not checked by anyone:* the memory limit of the Railway container. The cache cannot return a wrong number; the
   risk is an out-of-memory restart of the only replica. Eugene: (a) what is the container's limit; (b) keep 16, or
   lower the bound. If the bound has to stay and the memory does not fit, the next task stores the window's columns
   compactly and builds the points on a hit (backend-engineer); it is not written until (a) is known.
9. D2, review N9 — the fingerprint query on Postgres. Open, a measurement, no code planned. It runs on every
   calibrated request, hit or miss. In the SQLite harness it takes 2-34 ms and grows with the rows in range. Its
   cost on Postgres is not measured. After the deploy, read `fingerprint_ms` from one 52-week line of the Railway
   log (the same line point 4 asks for). Until then "a hit takes 10-51 ms" is a SQLite figure only.
