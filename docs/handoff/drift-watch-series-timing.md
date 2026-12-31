# Drift series route — measured time per phase (ADR-118 D1, task DP-1)

What this is: one run of the local harness
`DRIFT_SERIES_TIMING=1 scripts/agents/venv-python.sh -m pytest tests/api/test_drift_watch_series_timing.py -s -q`
against `GET /api/drift-watch/inputs/{tenant}/{gh}/{input}/series`. It holds measured values only, with no adjustments.

- Commit measured: `d7312aabedcfe22bdcc936c976d639df21a4ea1c` (branch `agent/DP-1`)
- Date: 2026-12-31 (run 17:04:40Z – 17:05:20Z, harness test 36.61 s)
- Machine: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores (cloud VM)
- Versions: Python 3.13.18, pandas 2.2.3, SQLAlchemy 2.1.10 (FastAPI 0.165.0)
- **The database is in-memory SQLite, so `db_read_ms` is not production's** (production is PostgreSQL, over a network,
  with the real row width).

Data: 66 weeks of rows for one scope, built with the channels and formula of `tests/api/test_drift_watch_alert_writer.py`.
The plant probe reads 3 °C low for the last 10 days. At 12 rows per hour, each row holds the same hourly value plus
seeded noise (sd 0.05). The upload path (`run_drift_watch_shadow`) ran first, so the input has a calibration and a
state. Requests: the default (no start or end, 13 weeks); start = data end − 3 weeks; start = data end − 52 weeks
(end = data end for both). Each request was sent twice in a row through `TestClient`.

The phases come from the route's log line. `encode_ms` = wall time of the client call − `total_ms`, which is the
time FastAPI spends validating and encoding the response after the handler returns. `wall_ms` also includes parts
of the handler that are not phases (the input-row query, spec parsing).

## Table (exactly as printed)

| cadence | request | run | raw_rows | frame_h | points | db_read_ms | frame_ms | replay_ms | points_ms | episodes_ms | encode_ms | wall_ms | body_bytes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 13 weeks (default) | 1 | 3865 | 3865 | 2185 | 18 | 8 | 1250 | 9 | 3 | 79 | 1370 | 415326 |
| 1 | 13 weeks (default) | 2 | 3865 | 3865 | 2185 | 15 | 7 | 1378 | 10 | 3 | 8 | 1422 | 415326 |
| 1 | 3 weeks | 1 | 2185 | 2185 | 505 | 9 | 5 | 936 | 4 | 3 | 6 | 965 | 97899 |
| 1 | 3 weeks | 2 | 2185 | 2185 | 505 | 10 | 7 | 1086 | 5 | 3 | 6 | 1118 | 97899 |
| 1 | 52 weeks | 1 | 10417 | 10417 | 8737 | 73 | 248 | 3988 | 44 | 4 | 21 | 4382 | 1653090 |
| 1 | 52 weeks | 2 | 10417 | 10417 | 8737 | 42 | 19 | 3712 | 49 | 3 | 19 | 3848 | 1653090 |
| 12 | 13 weeks (default) | 1 | 46380 | 3865 | 2185 | 190 | 54 | 1273 | 9 | 3 | 8 | 1549 | 415627 |
| 12 | 13 weeks (default) | 2 | 46380 | 3865 | 2185 | 395 | 56 | 1952 | 16 | 3 | 7 | 2441 | 415627 |
| 12 | 3 weeks | 1 | 26220 | 2185 | 505 | 105 | 249 | 904 | 4 | 2 | 6 | 1277 | 97878 |
| 12 | 3 weeks | 2 | 26220 | 2185 | 505 | 107 | 34 | 990 | 4 | 2 | 5 | 1149 | 97878 |
| 12 | 52 weeks | 1 | 125004 | 10417 | 8737 | 785 | 411 | 2810 | 33 | 3 | 15 | 4081 | 1654316 |
| 12 | 52 weeks | 2 | 125004 | 10417 | 8737 | 813 | 166 | 3178 | 263 | 2 | 13 | 4469 | 1654316 |

## Largest share per request

Share = the phase's ms ÷ `wall_ms` of the same row. The phases compared are db_read, frame, replay, points, episodes
and encode.

**13 weeks (default):** `replay_ms` is the largest in every row.
- cadence 1, run 1: 1250 / 1370 = 91.2 %
- cadence 1, run 2: 1378 / 1422 = 96.9 %
- cadence 12, run 1: 1273 / 1549 = 82.2 %
- cadence 12, run 2: 1952 / 2441 = 80.0 %

**3 weeks:** `replay_ms` is the largest in every row.
- cadence 1, run 1: 936 / 965 = 97.0 %
- cadence 1, run 2: 1086 / 1118 = 97.1 %
- cadence 12, run 1: 904 / 1277 = 70.8 %
- cadence 12, run 2: 990 / 1149 = 86.2 %

**52 weeks:** `replay_ms` is the largest in every row.
- cadence 1, run 1: 3988 / 4382 = 91.0 %
- cadence 1, run 2: 3712 / 3848 = 96.5 %
- cadence 12, run 1: 2810 / 4081 = 68.9 %
- cadence 12, run 2: 3178 / 4469 = 71.1 %

## ADR-118 D3 line this points to

| DP-1 shows most of the time in | Next task | Owner |
|---|---|---|
| The replay loop | Make `replay_series` cheaper per hour with the same output, pinned by a golden test on the harness data | ml-engineer (`src/models/`) |

## Postgres

No local Postgres test database could be used without a new setting: the installed cluster (16/main) is down and
`POSTGRES_TEST_URL` is not set. This file therefore has no second table.

## With the cache (DP-2)

What changed (ADR-118 D2): the series route keeps `points`, the replayed onsets and `reason` in a per-process cache
(`src/api/services/drift_watch_series_cache.py`: `SERIES_CACHE_MAX_ENTRIES = 16`, least recently used out first;
`SERIES_CACHE_MAX_AGE_S = 600`, an entry is dropped 600 s after it was stored, a hit does not extend it). The key is
tenant, greenhouse, input, `spec_json`, `calibration_json`, the raw `last_processed_ts` of `state_json`, the input
row's `updated_at`, `win_start`, `win_end` and a fingerprint of the raw rows in the frame range:
`raw_fingerprint()` in `src/api/services/drift_watch_service.py`, one aggregate query (row count, latest timestamp,
highest id) with the WHERE of `load_hourly_frame` (both take it from `_raw_frame_conditions`). The input row, the
episodes, the labels, `replay_mismatch` and the onset reasons are computed on every request, hit or miss.

The log line ends with `fingerprint_ms=<n> cache=hit|miss|none` (`none`: the input has no calibration, no
fingerprint is taken). On a hit `db_read_ms`, `frame_ms`, `replay_ms` and `points_ms` are 0, and so are `raw_rows`
and `frame_h` (nothing was read).

One run of the same harness, changed for DP-2: the first run of each request follows `clear()` of the cache and is
labelled `miss`, the second is labelled `hit`; columns `fingerprint_ms` and `cache` added. Measured values only.

- Commit measured: `f20328298cd2b8ca1ae367c8e6b9faac5bc6549f` (branch `agent/DP-2`)
- Date: 2026-12-31 (run 17:45:39Z – 17:46:42Z, harness test 59.39 s, exit 0)
- Machine: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores (cloud VM)
- Versions: **Python 3.12.3** (the DP-1 run used 3.13.18; this checkout had no venv and numpy < 2.0 has no 3.13
  wheel, so the worktree venv was built on 3.12), pandas 2.2.3, SQLAlchemy 2.1.10, FastAPI 0.165.0, pydantic 2.14.4
- The database is in-memory SQLite: `db_read_ms` and `fingerprint_ms` are not production's.

### Table (exactly as printed)

| cadence | request | run | raw_rows | frame_h | points | db_read_ms | frame_ms | replay_ms | points_ms | episodes_ms | encode_ms | wall_ms | body_bytes | fingerprint_ms | cache |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 13 weeks (default) | miss | 3865 | 3865 | 2185 | 23 | 12 | 1474 | 20 | 4 | 85 | 1625 | 415347 | 4 | miss |
| 1 | 13 weeks (default) | hit | 0 | 0 | 2185 | 0 | 0 | 0 | 0 | 2 | 7 | 13 | 415347 | 3 | hit |
| 1 | 3 weeks | miss | 2185 | 2185 | 505 | 10 | 6 | 903 | 4 | 2 | 7 | 937 | 97900 | 2 | miss |
| 1 | 3 weeks | hit | 0 | 0 | 505 | 0 | 0 | 0 | 0 | 2 | 5 | 10 | 97900 | 2 | hit |
| 1 | 52 weeks | miss | 10417 | 10417 | 8737 | 213 | 18 | 3271 | 40 | 3 | 12 | 3565 | 1653261 | 4 | miss |
| 1 | 52 weeks | hit | 0 | 0 | 8737 | 0 | 0 | 0 | 0 | 2 | 12 | 20 | 1653261 | 4 | hit |
| 12 | 13 weeks (default) | miss | 46380 | 3865 | 2185 | 199 | 58 | 1518 | 17 | 5 | 8 | 1832 | 415581 | 15 | miss |
| 12 | 13 weeks (default) | hit | 0 | 0 | 2185 | 0 | 0 | 0 | 0 | 2 | 7 | 24 | 415581 | 14 | hit |
| 12 | 3 weeks | miss | 26220 | 2185 | 505 | 127 | 41 | 955 | 4 | 2 | 6 | 1150 | 97888 | 8 | miss |
| 12 | 3 weeks | hit | 0 | 0 | 505 | 0 | 0 | 0 | 0 | 2 | 5 | 17 | 97888 | 9 | hit |
| 12 | 52 weeks | miss | 125004 | 10417 | 8737 | 991 | 363 | 2900 | 38 | 3 | 13 | 4377 | 1654254 | 34 | miss |
| 12 | 52 weeks | hit | 0 | 0 | 8737 | 0 | 0 | 0 | 0 | 2 | 13 | 51 | 1654254 | 34 | hit |

`body_bytes` of a hit equals its miss in every row (the harness compares only sizes; the identity of the bodies is
pinned by `tests/api/test_drift_watch_series_cache.py`).

### Hit beside miss (wall_ms of the same table)

| cadence | request | miss wall_ms | hit wall_ms | hit fingerprint_ms |
|---|---|---|---|---|
| 1 | 13 weeks (default) | 1625 | 13 | 3 |
| 1 | 3 weeks | 937 | 10 | 2 |
| 1 | 52 weeks | 3565 | 20 | 4 |
| 12 | 13 weeks (default) | 1832 | 24 | 14 |
| 12 | 3 weeks | 1150 | 17 | 9 |
| 12 | 52 weeks | 4377 | 51 | 34 |

The fingerprint query runs on every calibrated request, hit or miss; in this run it took 2–34 ms on SQLite and grows
with the raw rows in the frame range (34 ms at 125,004 rows). Its cost on Postgres is not measured.

### Memory of one 52-week entry (tracemalloc)

Measured after the table, per cadence: the cache cleared, `tracemalloc` started, one 52-week request (a miss; the
response dropped), then `clear()`. *Growth* = traced memory after the request − before it; *released* = traced
memory freed by `clear()` right after, i.e. the entry alone (8,737 `DriftSeriesPoint` objects plus the onsets).

| cadence | 52-week entry: traced growth (bytes) | released by clear() (bytes) |
|---|---|---|
| 1 | 11356056 | 11116570 |
| 12 | 11380718 | 11116794 |

About 11.1 MB per 52-week entry (≈ 1.27 kB per point). At the bound of 16 entries the cache can hold up to about
178 MB if every entry were a 52-week series (16 × 11,116,794 bytes; arithmetic, not measured). A 13-week entry holds
2,185 points, a quarter of that.

### Raw-row write paths: does each change the fingerprint or the input row's `updated_at`?

Read on this checkout, no code changed. The fingerprint is (count, latest timestamp, highest id) of the non-synthetic
rows of the scope in `[win_start − (DRIFT_WATCH_BASELINE_WEEKS + 2) weeks, win_end + 1 h)`. An `ON CONFLICT DO
UPDATE` keeps the row's id and timestamp, so an in-place rewrite never changes it; an insert of a new row in the range
always raises the count and the highest id; a delete of a row in the range lowers the count.

| # | Path | What it does to `raw_readings` | Fingerprint | Input `updated_at` |
|---|---|---|---|---|
| 1 | `src/db/upsert.py:146` `bulk_upsert_rows` via `src/api/services/csv_persist.py` `persist_readings_chunk` (`upsert_raw`, `update_cols=("source","data")`), called by `src/api/services/cold_run_upload.py:354` (sync upload) and `src/workers/upload_consumer.py:385` (worker upload) | New timestamps inserted; existing timestamps rewritten in place (`source`, `data`) | Changes when the upload inserts a row in the frame range; **unchanged for a rewrite only** | Changes when the drift shadow runs and succeeds afterwards (`cold_run_upload.py:437`, `upload_consumer.py:687` → `_run_shadow` → `_score_new_data` sets `updated_at` at `drift_watch_service.py`, `input_row.updated_at = datetime.now(...)`, whenever the 12-week context frame up to the upload end has rows, which it has after an upload). **Unchanged** when `DRIFT_WATCH_SHADOW_ENABLED` is off, when the shadow raises (swallowed, `run_drift_watch_shadow`), when the upload has no sequence timestamps (`_dw_ts` empty: the shadow is not called), or when the input's channels are no longer discovered |
| 2 | `src/db/upsert.py:146` `bulk_upsert_rows` via `src/api/routes/upload.py:180` (`POST /api/upload`, `update_cols=["source","data"]`) | Same insert-or-rewrite as #1 | Changes on an insert in the range; **unchanged for a rewrite only** | **Never**: this route does not call the drift shadow |
| 3 | `src/api/services/csv_persist.py` `apply_anomaly_scores` (ORM `row.data = merged`, after the upserts of #1) | Rewrites `data` in place, adding the keys `anomaly_columns` / `anomaly_detectors` | **Unchanged** | Unchanged by itself (the shadow of #1 runs after it) |
| 4 | `src/api/services/tenant_data_wipe.py:149` `wipe_tenant_data` (`DELETE /api/upload/data`) | Deletes every raw row of the scope | Changes (count → 0) unless the range was already empty | Unchanged (the drift-watch input rows are not deleted) |
| 5 | `src/api/services/tenant_data_wipe.py:296` `wipe_live_demo_data` (`DELETE /api/upload/live-data`) | Deletes the rows with `source` `live` / `live:%` | Changes when a deleted row lay in the frame range; unchanged otherwise (then the frame did not include it) | Unchanged |
| 6 | `src/api/services/synthetic_anomalies.py:237` (`DELETE /api/upload/inject-test-anomalies`) | Deletes `synthetic:%` rows | Unchanged, and correctly so: synthetic rows are outside the fingerprint and outside the frame | Unchanged |
| 7 | `src/api/services/synthetic_anomaly_persistence.py:109` (inject) | Inserts `synthetic:` rows, `ON CONFLICT DO NOTHING` (never overwrites a real row) | Unchanged, correctly (excluded rows) | Unchanged |
| 8 | `src/live/persistence.py:384-391` `PersistenceBatcher` flush | Inserts `live` rows, `ON CONFLICT DO NOTHING` (never rewrites) | Changes when a new row lies in the frame range | Unchanged |

Paths that change **neither** the fingerprint nor `updated_at`, so the 600 s age limit is the only bound (ADR-118 D2):

- **#2, `POST /api/upload` re-sending timestamps that already exist** — rows rewritten in place, no shadow. The one
  path where the series numbers can be stale.
- **#1 when it only rewrites existing timestamps and the shadow does not update the input** (shadow disabled, the
  shadow raised, no sequence timestamps, or the input's channels not discovered). Same staleness as #2.
- **#3 `apply_anomaly_scores`** — rewrites `data` in place, but only adds `anomaly_columns` / `anomaly_detectors`,
  which are not drift channels (`_spec_columns`), so no cached number depends on it: nothing stale is served.
- #6 and #7 change neither, and nothing the frame reads changes either.

No path can serve a stale series for longer than `SERIES_CACHE_MAX_AGE_S`: `get()` drops every entry whose age has
reached 600 s, a hit does not reset the age, and the age is checked on every read. A request that misses always
reads the database afresh.

## After DP-3 and DP-4

What changed: DP-3 (ml-engineer, ADR-118 D9) made `replay_series` cheaper per hour with output identical to the
last bit. DP-4 (ADR-118 D9) runs the replay in a worker thread (`asyncio.to_thread`) under a per-process turn: one
replay at a time in arrival order, and a request that waited looks in the cache again before it replays. DP-4 by
itself makes no request faster; it keeps the event loop free during a replay. The log line has one more key,
`queue_ms=<n>`, directly before `cache=` (the time the request waited for its turn; 0 here, the harness sends one
request at a time). The harness is unchanged and does not print `queue_ms`.

One run of the harness, unchanged since DP-2. Measured values only.

- Commit measured: `ff77bcd39f80b7c4eb3db14f34b7199bba1a7889` (branch `agent/DP-4`; DP-3 included; the commit that
  adds this section changes only this file)
- Date: 2026-12-31 (run started 19:06:06Z, harness test 32.30 s, exit 0)
- Machine: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores (cloud VM), Linux 6.18.44 x86_64
- Versions: Python 3.13.18, pandas 2.2.3, numpy 1.26.4, SQLAlchemy 2.1.10, aiosqlite 0.21.0, SQLite 3.55.0,
  FastAPI 0.165.0, pydantic 2.14.4
- **The database is in-memory SQLite, so `db_read_ms` and `fingerprint_ms` are not production's** (production is
  PostgreSQL, over a network, with the real row width).

### Table (exactly as printed)

| cadence | request | run | raw_rows | frame_h | points | db_read_ms | frame_ms | replay_ms | points_ms | episodes_ms | encode_ms | wall_ms | body_bytes | fingerprint_ms | cache |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 13 weeks (default) | miss | 3865 | 3865 | 2185 | 18 | 7 | 343 | 10 | 3 | 77 | 463 | 415326 | 4 | miss |
| 1 | 13 weeks (default) | hit | 0 | 0 | 2185 | 0 | 0 | 0 | 0 | 1 | 7 | 12 | 415326 | 2 | hit |
| 1 | 3 weeks | miss | 2185 | 2185 | 505 | 10 | 5 | 235 | 4 | 2 | 6 | 266 | 97899 | 2 | miss |
| 1 | 3 weeks | hit | 0 | 0 | 505 | 0 | 0 | 0 | 0 | 2 | 7 | 12 | 97899 | 2 | hit |
| 1 | 52 weeks | miss | 10417 | 10417 | 8737 | 41 | 15 | 944 | 242 | 2 | 14 | 1265 | 1653090 | 4 | miss |
| 1 | 52 weeks | hit | 0 | 0 | 8737 | 0 | 0 | 0 | 0 | 2 | 12 | 19 | 1653090 | 4 | hit |
| 12 | 13 weeks (default) | miss | 46380 | 3865 | 2185 | 192 | 61 | 528 | 14 | 3 | 8 | 830 | 415627 | 12 | miss |
| 12 | 13 weeks (default) | hit | 0 | 0 | 2185 | 0 | 0 | 0 | 0 | 2 | 9 | 31 | 415627 | 18 | hit |
| 12 | 3 weeks | miss | 26220 | 2185 | 505 | 106 | 33 | 211 | 4 | 2 | 6 | 375 | 97878 | 8 | miss |
| 12 | 3 weeks | hit | 0 | 0 | 505 | 0 | 0 | 0 | 0 | 1 | 5 | 15 | 97878 | 7 | hit |
| 12 | 52 weeks | miss | 125004 | 10417 | 8737 | 739 | 404 | 918 | 33 | 3 | 12 | 2159 | 1654316 | 28 | miss |
| 12 | 52 weeks | hit | 0 | 0 | 8737 | 0 | 0 | 0 | 0 | 2 | 12 | 43 | 1654316 | 27 | hit |

| cadence | 52-week entry: traced growth (bytes) | released by clear() (bytes) |
|---|---|---|
| 1 | 11205623 | 11116508 |
| 12 | 11223994 | 11116792 |

### Miss rows beside the DP-2 run

`replay_ms` and `wall_ms` of the `miss` rows, copied from the table of "With the cache (DP-2)" and from the table
above, not adjusted. Both are **single runs on possibly different machines and Python versions**: DP-2 ran at
`f20328298cd2` on an Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores, **Python 3.12.3**; this run at `ff77bcd39f80`
on an Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cores, **Python 3.13.18**. No ratio is claimed from them.

| cadence | request | DP-2 replay_ms | DP-2 wall_ms | DP-3+DP-4 replay_ms | DP-3+DP-4 wall_ms |
|---|---|---|---|---|---|
| 1 | 13 weeks (default) | 1474 | 1625 | 343 | 463 |
| 1 | 3 weeks | 903 | 937 | 235 | 266 |
| 1 | 52 weeks | 3271 | 3565 | 944 | 1265 |
| 12 | 13 weeks (default) | 1518 | 1832 | 528 | 830 |
| 12 | 3 weeks | 955 | 1150 | 211 | 375 |
| 12 | 52 weeks | 2900 | 4377 | 918 | 2159 |
