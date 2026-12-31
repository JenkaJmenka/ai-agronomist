"""GET /api/drift-watch/inputs/{tenant}/{gh}/{input}/series (read-only replay).

Reuses the alert-writer scope: 36 weeks of paired-probe data whose plant probe
reads 3 C low for the last 10 days (a +3 C step in ``dev``).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
from typing import Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import drift_watch_series_cache
from src.api.services.drift_watch_service import _spec_columns, load_hourly_frame
from src.config import DRIFT_WATCH_BASELINE_WEEKS
from src.models.drift_watch import CalibrationResult, replay_series, spec_from_dict
from src.db.models import Base, DriftWatchEpisode, DriftWatchFeedback, DriftWatchInput
from src.db.session import get_db
from tests.api.test_drift_watch_alert_writer import DATA_END, G, N, T, _rows, _upload

KEY = {"X-API-Key": "secret-series"}
URL = f"/api/drift-watch/inputs/{T}/{G}/temp_paired/series"
STEP_START = DATA_END - dt.timedelta(hours=24 * 10 - 2)


@pytest.fixture(autouse=True)
def _clear_series_cache() -> Generator[None, None, None]:
    """ADR-118 D2: no test reads a series cached by another test."""
    drift_watch_series_cache.clear()
    yield
    drift_watch_series_cache.clear()


@pytest_asyncio.fixture
async def seeded() -> Generator[AsyncSession, None, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        s.add_all(_rows())
        await s.commit()
        await _upload(s)
        ep = (await s.execute(select(DriftWatchEpisode))).scalars().first()
        assert ep is not None
        s.add(DriftWatchFeedback(
            tenant_id=T, greenhouse_id=G, input_id="temp_paired", direction=ep.direction,
            first_detected_ts=ep.first_detected_ts, label="confirmed_drift",
            created_at=dt.datetime.now(dt.timezone.utc),
        ))
        await s.commit()
        yield s
    await engine.dispose()


@pytest.fixture
def client(seeded: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    async def override():
        yield seeded

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(T, "secret-series")
    register_test_api_key("other_tenant", "secret-other")
    app.dependency_overrides[get_db] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def test_series_shows_step_label_and_matches_stored_episode(client: TestClient) -> None:
    # The first upload scored only its 10-week context, so a cold replay finds a
    # genuine extra alarm on 2026-06-30 that the stored state never saw; the
    # window starts after it.
    body = client.get(URL, params={"start": "2026-07-15T00:00:00Z"}, headers=KEY).json()
    assert body["unit"] == "°C" and body["kind"] == "paired_probes"
    assert body["alert_floor"] == 2.0 * body["min_shift"]
    assert body["calibration_window_end"] is not None and body["h"] > 0
    pts = body["points"]
    after = [p["dev"] for p in pts if p["ts"] >= STEP_START.isoformat().replace("+00:00", "")][-100:]
    assert abs(sum(after) / len(after) - 3.0) < 0.5 or abs(sum(after) / len(after) + 3.0) < 0.5
    assert body["episodes"] and body["episodes"][0]["label"] == "confirmed_drift"
    assert body["replay_mismatch"] == 0


def test_series_tenant_and_span_guards(client: TestClient) -> None:
    other = {"X-API-Key": "secret-other"}
    assert client.get(URL, headers=other).status_code == 403
    r = client.get(URL, params={"start": "2025-01-01T00:00:00Z", "end": "2026-03-01T00:00:00Z"}, headers=KEY)
    assert r.status_code == 422
    assert client.get(URL.replace("temp_paired", "nope"), headers=KEY).status_code == 404


@pytest.mark.asyncio
async def test_default_window_is_13_weeks_ending_at_last_processed(
    client: TestClient, seeded: AsyncSession
) -> None:
    before = (await seeded.execute(select(func.count()).select_from(DriftWatchInput))).scalar_one()
    body = client.get(URL, headers=KEY).json()
    end = dt.datetime.fromisoformat(body["window_end"].replace("Z", "+00:00"))
    start = dt.datetime.fromisoformat(body["window_start"].replace("Z", "+00:00"))
    assert end - start == dt.timedelta(weeks=13)
    assert end.replace(tzinfo=dt.timezone.utc) == DATA_END
    assert 0 < len(body["points"]) <= 13 * 168 + 1
    assert (await seeded.execute(select(func.count()).select_from(DriftWatchInput))).scalar_one() == before


def test_replay_onsets_structure(client: TestClient) -> None:
    """replay_onsets is present in the response with valid structure.

    Uses the default 13-week window (which includes the cold-replay period
    before the incremental writer started).  Every item must have ts,
    direction, and reason; every reason must be one of the three valid values.
    """
    body = client.get(URL, headers=KEY).json()
    onsets = body["replay_onsets"]
    assert isinstance(onsets, list)
    valid_reasons = {"episode", "in_sample", "unmatched"}
    for o in onsets:
        assert "ts" in o and "direction" in o and "reason" in o, f"missing fields: {o}"
        assert o["direction"] in ("+", "-"), f"bad direction: {o['direction']}"
        assert o["reason"] in valid_reasons, f"bad reason: {o['reason']}"


def test_replay_onsets_episode_matches_stored_episode(client: TestClient) -> None:
    """When replay_mismatch == 0, every out-of-sample onset has reason 'episode'.

    The window starting 2026-07-15 is known to produce mismatch=0 (existing
    test).  Out-of-sample onsets in that window must therefore all match stored
    episodes, and replay_onsets must reflect this with reason 'episode'.
    There must also be at least one such onset (the +3 C step episode).
    """
    body = client.get(URL, params={"start": "2026-07-15T00:00:00Z"}, headers=KEY).json()
    assert body["replay_mismatch"] == 0
    onsets = body["replay_onsets"]
    assert isinstance(onsets, list) and len(onsets) >= 1, "expected at least one replay onset"
    oos = [o for o in onsets if o["reason"] != "in_sample"]
    assert oos, "expected at least one out-of-sample onset"
    assert all(o["reason"] == "episode" for o in oos), (
        f"some OOS onsets not matched to an episode: {[o for o in oos if o['reason'] != 'episode']}"
    )


_TIMING_KEYS = (
    "window_h", "frame_h", "raw_rows", "points", "db_read_ms", "frame_ms",
    "replay_ms", "points_ms", "episodes_ms", "total_ms",
)


def test_series_logs_one_timing_line_with_every_phase(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """ADR-118 D1: one INFO line per 200 response with every phase in whole ms."""
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        r = client.get(URL, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    lines = [
        rec.getMessage() for rec in caplog.records
        if rec.name == "src.api.routes.drift_watch"
        and rec.getMessage().startswith("drift-watch series timing:")
    ]
    assert len(lines) == 1, lines
    vals = {}
    for key in _TIMING_KEYS:
        m = re.search(rf"(?:^|\s){key}=(\S+)(?:\s|$)", lines[0])
        assert m is not None, f"{key} missing from {lines[0]!r}"
        assert re.fullmatch(r"\d+", m.group(1)), f"{key}={m.group(1)} is not a whole number"
        vals[key] = int(m.group(1))
    assert vals["points"] == len(body["points"]) > 0
    assert vals["raw_rows"] > 0
    assert vals["window_h"] == 13 * 168
    assert vals["total_ms"] >= vals["replay_ms"]

    # ADR-118 D2: the line ends with fingerprint_ms and cache; a repeat is a hit
    # that skipped the read, the frame, the replay and the points.
    # ADR-118 D9: queue_ms (a whole number) sits directly before cache.
    def cache_fields(line: str) -> tuple[int, str]:
        m = re.search(r"\sfingerprint_ms=(\d+) queue_ms=(\d+) cache=(hit|miss|none)$", line)
        assert m is not None, f"fingerprint_ms/queue_ms/cache missing from the end of {line!r}"
        assert int(m.group(2)) >= 0
        return int(m.group(1)), m.group(3)

    assert cache_fields(lines[0])[1] == "miss"
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        r2 = client.get(URL, headers=KEY)
    assert r2.status_code == 200
    assert r2.json() == body
    lines2 = [
        rec.getMessage() for rec in caplog.records
        if rec.name == "src.api.routes.drift_watch"
        and rec.getMessage().startswith("drift-watch series timing:")
    ]
    assert len(lines2) == 1, lines2
    assert cache_fields(lines2[0])[1] == "hit"
    for key in ("db_read_ms", "frame_ms", "replay_ms", "points_ms"):
        m = re.search(rf"\s{key}=(\d+)\s", lines2[0])
        assert m is not None and m.group(1) == "0", f"{key} on a hit: {lines2[0]!r}"
    m = re.search(r"\spoints=(\d+)\s", lines2[0])
    assert m is not None and int(m.group(1)) == len(body["points"])


@pytest.mark.asyncio
async def test_series_points_equal_a_direct_replay(
    client: TestClient, seeded: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The timing statements change no number: the body equals a direct replay.

    On this fixture the CUSUM state converges long before the window, so the
    window's points alone do not depend on the frame start; the route's logged
    ``frame_h`` is compared with the test's own frame to pin the bounds too.
    """
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        body = client.get(URL, headers=KEY).json()
    timing = [
        rec.getMessage() for rec in caplog.records
        if rec.getMessage().startswith("drift-watch series timing:")
    ]
    assert len(timing) == 1
    m = re.search(r"\sframe_h=(\d+)\s", timing[0])
    assert m is not None
    row = (
        await seeded.execute(
            select(DriftWatchInput).where(
                DriftWatchInput.tenant_id == T,
                DriftWatchInput.greenhouse_id == G,
                DriftWatchInput.input_id == "temp_paired",
            )
        )
    ).scalar_one()
    spec = spec_from_dict(json.loads(row.spec_json))
    cal = CalibrationResult.from_dict(json.loads(row.calibration_json))
    win_end = dt.datetime.fromisoformat(
        json.loads(row.state_json)["last_processed_ts"]
    )
    if win_end.tzinfo is None:
        win_end = win_end.replace(tzinfo=dt.timezone.utc)
    win_end = win_end.astimezone(dt.timezone.utc)
    win_start = win_end - dt.timedelta(weeks=13)
    frame = await load_hourly_frame(
        seeded, T, G,
        win_start - dt.timedelta(weeks=DRIFT_WATCH_BASELINE_WEEKS + 2),
        win_end + dt.timedelta(hours=1),
        _spec_columns(spec),
    )
    assert int(m.group(1)) == len(frame) > 0
    full = replay_series(frame, spec, cal)
    win = full[(full["ts"] >= win_start) & (full["ts"] <= win_end)]

    def fin(v: object) -> object:
        f = float(v)  # type: ignore[arg-type]
        return f if math.isfinite(f) else None

    expected = [
        {
            "ts": r.ts.to_pydatetime(),
            "target": fin(r.target),
            "reference": fin(r.reference),
            "residual": fin(r.residual),
            "dev": fin(r.dev),
            "s_pos": fin(r.s_pos),
            "s_neg": fin(r.s_neg),
            "alarm_dir": r.alarm_dir if r.alarm_dir in ("+", "-") else None,
        }
        for r in win.itertuples(index=False)
    ]
    got = []
    for p in body["points"]:
        ts = dt.datetime.fromisoformat(p["ts"].replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=dt.timezone.utc)
        got.append({**p, "ts": ts})
    assert len(got) == len(expected) > 0
    for g_pt, e_pt in zip(got, expected):
        assert g_pt == e_pt
