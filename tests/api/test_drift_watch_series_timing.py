"""ADR-118 D1 (task DP-1): local timing harness for the drift series route.

A measurement, not a gate: skipped unless ``DRIFT_SERIES_TIMING=1``. It asserts
no timing. For each cadence (1 and 12 raw rows per hour) it seeds 66 weeks of
paired-probe rows for one scope in in-memory SQLite (the channels and formula of
``tests/api/test_drift_watch_alert_writer.py``; the plant probe reads 3 C low for
the last 10 days), runs the upload path so the input has a calibration and a
state, then sends the three requests the chart page sends (13, 3 and 52 weeks),
each twice in a row, and prints one markdown table of the phases the route logs.

ADR-118 D2 (task DP-2): the first run of each request follows a clear() of the
series cache and is labelled ``miss``; the second is labelled ``hit``. The table
has the route's ``fingerprint_ms`` and ``cache``. Per cadence it also prints the
traced memory (tracemalloc) one 52-week cache entry holds.

Run:
    DRIFT_SERIES_TIMING=1 scripts/agents/venv-python.sh -m pytest \
        tests/api/test_drift_watch_series_timing.py -s -q
"""

from __future__ import annotations

import datetime as dt
import gc
import logging
import math
import os
import random
import re
import time
import tracemalloc
from collections.abc import AsyncGenerator, Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import drift_watch_series_cache
from src.api.services.drift_watch_service import run_drift_watch_shadow
from src.db.models import Base, RawReading
from src.db.session import get_db
from tests.api._drift_watch_series_helpers import timing_lines

pytestmark = pytest.mark.skipif(
    os.environ.get("DRIFT_SERIES_TIMING") != "1",
    reason="timing harness (a measurement, not a gate): set DRIFT_SERIES_TIMING=1 to run",
)

T = "t_series_timing"
G = "g_series_timing"
API_KEY = "secret-series-timing"
WEEKS = 66
N_HOURS = WEEKS * 168
T0 = dt.datetime(2025, 6, 2, tzinfo=dt.timezone.utc)
DATA_END = T0 + dt.timedelta(hours=N_HOURS - 1)  # the last hour holding rows
URL = f"/api/drift-watch/inputs/{T}/{G}/temp_paired/series"
CADENCES = (1, 12)
ROW_NOISE_SD = 0.05  # small seeded per-row noise at 12 rows per hour

COLUMNS = (
    "cadence", "request", "run", "raw_rows", "frame_h", "points", "db_read_ms",
    "frame_ms", "replay_ms", "points_ms", "episodes_ms", "encode_ms", "wall_ms",
    "body_bytes", "fingerprint_ms", "cache",
)
_LOGGED = (
    "window_h", "frame_h", "raw_rows", "points", "db_read_ms", "frame_ms",
    "replay_ms", "points_ms", "episodes_ms", "total_ms", "fingerprint_ms",
)
RUN_LABELS = {1: "miss", 2: "hit"}


def _iso(ts: dt.datetime) -> str:
    return ts.isoformat().replace("+00:00", "Z")


REQUESTS: tuple[tuple[str, dict[str, str]], ...] = (
    ("13 weeks (default)", {}),
    ("3 weeks", {"start": _iso(DATA_END - dt.timedelta(weeks=3)), "end": _iso(DATA_END)}),
    ("52 weeks", {"start": _iso(DATA_END - dt.timedelta(weeks=52)), "end": _iso(DATA_END)}),
)


def _hourly_values(i: int, rnd: random.Random) -> dict[str, float]:
    """The alert-writer formula for hour ``i`` (same channels, same draws order)."""
    ph = 2 * math.pi * (i % 24) / 24
    out = 10 + 5 * math.sin(2 * math.pi * i / (24 * 365)) + 4 * math.sin(ph) + rnd.gauss(0, 0.5)
    t = 22 + 1.5 * math.sin(ph) + 0.1 * out + rnd.gauss(0, 0.15)
    pt = t - 1 + rnd.gauss(0, 0.15)
    if i > N_HOURS - 24 * 10:
        pt -= 3.0
    return {
        "temperature": t,
        "humidity": 65 + 3 * math.sin(ph) + rnd.gauss(0, 1),
        "co2": 400 + 15 * math.sin(ph) + rnd.gauss(0, 5),
        "light": max(0, 60 * math.sin(math.pi * ((i % 24) - 6) / 12)),
        "measured_plant_temp": pt,
        "outdoor_temperature": out,
    }


def _row_dicts(cadence: int) -> list[dict[str, Any]]:
    rnd = random.Random(1)
    noise = random.Random(2)
    step = dt.timedelta(minutes=60 // cadence)
    rows: list[dict[str, Any]] = []
    for i in range(N_HOURS):
        base = _hourly_values(i, rnd)
        hour_ts = T0 + dt.timedelta(hours=i)
        for k in range(cadence):
            data = (
                dict(base) if cadence == 1
                else {c: v + noise.gauss(0, ROW_NOISE_SD) for c, v in base.items()}
            )
            rows.append({
                "tenant_id": T, "greenhouse_id": G, "timestamp": hour_ts + k * step,
                "source": "csv", "data": data,
            })
    return rows


async def _seed(session: AsyncSession, cadence: int) -> None:
    rows = _row_dicts(cadence)
    for i in range(0, len(rows), 5000):
        await session.execute(insert(RawReading), rows[i:i + 5000])
    await session.commit()
    # The upload path, as ``_upload`` of test_drift_watch_alert_writer.py runs it.
    await run_drift_watch_shadow(
        session, T, G, DATA_END - dt.timedelta(days=7), DATA_END + dt.timedelta(hours=1)
    )


def _override_for(session: AsyncSession) -> Callable[[], AsyncGenerator[AsyncSession, None]]:
    async def override() -> AsyncGenerator[AsyncSession, None]:
        yield session

    return override


def _parse_line(caplog: pytest.LogCaptureFixture) -> dict[str, Any]:
    lines = timing_lines(caplog)
    assert len(lines) == 1, lines
    out: dict[str, Any] = {}
    for key in _LOGGED:
        m = re.search(rf"(?:^|\s){key}=(\d+)(?:\s|$)", lines[0])
        assert m is not None, f"{key} missing from {lines[0]!r}"
        out[key] = int(m.group(1))
    m = re.search(r"\scache=(hit|miss|none)$", lines[0])
    assert m is not None, f"cache missing from {lines[0]!r}"
    out["cache"] = m.group(1)
    return out


def _entry_memory(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    """Traced memory one 52-week cache entry holds (bytes).

    ``growth``: traced memory after a 52-week miss (response dropped) minus
    before it, the cache empty before. ``released``: traced memory dropped by
    clear() right after. The second is the entry alone; the first also holds
    whatever else the request left allocated.
    """
    params = dict(REQUESTS[2][1])
    drift_watch_series_cache.clear()
    gc.collect()
    tracemalloc.start()
    try:
        gc.collect()
        before = tracemalloc.get_traced_memory()[0]
        r = client.get(URL, params=params, headers=headers)
        assert r.status_code == 200, r.text
        assert drift_watch_series_cache.size() == 1
        del r
        gc.collect()
        with_entry = tracemalloc.get_traced_memory()[0]
        drift_watch_series_cache.clear()
        gc.collect()
        after_clear = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
    return {"growth": with_entry - before, "released": with_entry - after_clear}


@pytest.mark.asyncio
async def test_timing_harness(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(T, API_KEY)
    headers = {"X-API-Key": API_KEY}
    table: list[dict[str, Any]] = []
    memory: dict[int, dict[str, int]] = {}
    try:
        for cadence in CADENCES:
            engine = create_async_engine("sqlite+aiosqlite:///:memory:")
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with factory() as session:
                t_seed = time.perf_counter()
                await _seed(session, cadence)
                print(
                    f"\n[harness] cadence={cadence}: seeded and uploaded in "
                    f"{time.perf_counter() - t_seed:.1f} s", flush=True,
                )

                app.dependency_overrides[get_db] = _override_for(session)
                try:
                    with TestClient(app) as client:
                        for name, params in REQUESTS:
                            for run in (1, 2):
                                if run == 1:
                                    drift_watch_series_cache.clear()
                                caplog.clear()
                                with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
                                    t0 = time.perf_counter()
                                    r = client.get(URL, params=params, headers=headers)
                                    wall_ms = round((time.perf_counter() - t0) * 1000)
                                assert r.status_code == 200, r.text
                                body = r.json()
                                assert body["points"], f"no points for {name}"
                                logged = _parse_line(caplog)
                                assert logged["points"] == len(body["points"])
                                assert logged["cache"] == RUN_LABELS[run], logged
                                table.append({
                                    "cadence": cadence,
                                    "request": name,
                                    "run": RUN_LABELS[run],
                                    "raw_rows": logged["raw_rows"],
                                    "frame_h": logged["frame_h"],
                                    "points": logged["points"],
                                    "db_read_ms": logged["db_read_ms"],
                                    "frame_ms": logged["frame_ms"],
                                    "replay_ms": logged["replay_ms"],
                                    "points_ms": logged["points_ms"],
                                    "episodes_ms": logged["episodes_ms"],
                                    "encode_ms": wall_ms - logged["total_ms"],
                                    "wall_ms": wall_ms,
                                    "body_bytes": len(r.content),
                                    "fingerprint_ms": logged["fingerprint_ms"],
                                    "cache": logged["cache"],
                                })
                                print(f"[harness] {table[-1]}", flush=True)
                        memory[cadence] = _entry_memory(client, headers)
                        print(
                            f"[harness] cadence={cadence}: one 52-week entry, traced memory "
                            f"{memory[cadence]}", flush=True,
                        )
                finally:
                    app.dependency_overrides.clear()
            await engine.dispose()
    finally:
        clear_test_api_keys()

    lines = [
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "|".join("---" for _ in COLUMNS) + "|",
    ]
    for row in table:
        lines.append("| " + " | ".join(str(row[c]) for c in COLUMNS) + " |")
    print("\n" + "\n".join(lines) + "\n", flush=True)
    mem_lines = [
        "| cadence | 52-week entry: traced growth (bytes) | released by clear() (bytes) |",
        "|---|---|---|",
    ]
    for cadence in CADENCES:
        m = memory[cadence]
        mem_lines.append(f"| {cadence} | {m['growth']} | {m['released']} |")
    print("\n".join(mem_lines) + "\n", flush=True)

    assert len(table) == len(CADENCES) * len(REQUESTS) * 2
    for row in table:
        for c in COLUMNS:
            assert row[c] is not None and str(row[c]) != "", (c, row)
    assert set(memory) == set(CADENCES)
