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
