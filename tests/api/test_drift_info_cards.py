"""Informational drift cards (ADR-013 drift_info) in GET /api/anomalies/episodes.

Three tests:
1. Items appear for gated/shadow inputs (not in anomaly_episodes, alert_state != enabled).
2. Items do NOT count toward anomaly_count or episode_count.
3. No duplicate when alerts are enabled (episode in anomaly_episodes, not in drift_info_items).
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.main import app
from src.api.schemas.anomaly_episodes import AnomalyEpisodesResponse
from src.api.services.anomaly_episode_service import fetch_drift_info_items
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    DriftWatchEpisode,
    DriftWatchFeedback,
    DriftWatchInput,
    SensorReading,
)
from src.db.session import get_db

T, G = "t_drift_info", "g_drift_info"
UTC = dt.timezone.utc

# Window that covers all test episodes
WINDOW_START = dt.datetime(2026, 1, 1, tzinfo=UTC)
WINDOW_END = dt.datetime(2026, 12, 31, tzinfo=UTC)

# Episode detected at 2026-06-01, out-of-sample (cal_end = 2026-01-01)
DETECTED = dt.datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
LAST = DETECTED + dt.timedelta(days=3)

_SPEC_ARMED = {
    "input_id": "temp_paired",
    "kind": "paired_probes",
    "target_channel": "temperature",
    "channels": ["measured_plant_temp"],
    "min_shift": 1.0,
}

_SPEC_SHADOW = {
    "input_id": "hd_physics",
    "kind": "physics",
    "target_channel": "humidity_deficit",
    "channels": ["temperature", "humidity"],
    "min_shift": 0.5,
}

# calibration_json with calibration_window_end before DETECTED so the episode is OOS
_CAL_JSON = json.dumps({"calibration_window_end": "2026-01-01T00:00:00+00:00"})


def _dw_ep(input_id: str, target_channel: str, status: str) -> DriftWatchEpisode:
    return DriftWatchEpisode(
        tenant_id=T, greenhouse_id=G, input_id=input_id,
        episode_id=f"{input_id}_1",
        target_channel=target_channel,
        direction="-",
        first_detected_ts=DETECTED,
        last_confirmed_ts=LAST,
        offset_robust=-1.5,
        input_status_at_detection=status,
    )


def _dw_input(input_id: str, spec: dict, status: str, alert_state: str) -> DriftWatchInput:
    return DriftWatchInput(
        tenant_id=T, greenhouse_id=G, input_id=input_id,
        spec_json=json.dumps(spec),
        status=status,
        alert_state=alert_state,
        alert_state_reason="6 OOS episodes in 13 weeks exceeds budget of 3"
        if alert_state != "enabled"
        else None,
        calibration_json=_CAL_JSON,
    )


def _alert_record(channel: str, detected_ts: dt.datetime) -> AnomalyEpisodeRecord:
    """An anomaly_episodes row (written only when alert_state == enabled)."""
    return AnomalyEpisodeRecord(
        id=f"ae_{channel}",
        tenant_id=T, greenhouse_id=G,
        channel=channel, detector="drift_watch",
        fault_type="calibration_drift",
        onset_ts=detected_ts - dt.timedelta(hours=2),
        end_ts=LAST,
        detected_ts=detected_ts,
        duration_seconds=3 * 86400,
        severity="warning",
        trigger_value=-1.5,
        is_ongoing=True,
        source=None,
    )


def _sensor_reading(ts: dt.datetime) -> SensorReading:
    return SensorReading(
        tenant_id=T, greenhouse_id=G, timestamp=ts,
        temperature=22.0, humidity=60.0, co2=400.0, light=300.0,
        anomaly_score=0.9,
    )


# ---------------------------------------------------------------------------
# Test 1 — drift_info items appear for gated (armed) and shadow inputs
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db_gated_and_shadow():
    """Two drift episodes: one armed-but-gated, one shadow. No anomaly_episodes rows."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
        s.add_all([
            _dw_ep("temp_paired", "temperature", "armed"),
            _dw_input("temp_paired", _SPEC_ARMED, "armed", "eligible"),
            _dw_ep("hd_physics", "humidity_deficit", "shadow"),
            _dw_input("hd_physics", _SPEC_SHADOW, "shadow", "off"),
        ])
        await s.commit()
        yield s
    await engine.dispose()


@pytest.mark.asyncio
async def test_drift_info_items_appear_for_gated_and_shadow(db_gated_and_shadow):
    """fetch_drift_info_items returns one item per armed-gated and shadow episode."""
    items = await fetch_drift_info_items(
        db_gated_and_shadow,
        tenant_id=T, greenhouse_id=G,
        start=WINDOW_START, end=WINDOW_END,
    )

    assert len(items) == 2, f"Expected 2 drift_info items, got {len(items)}: {items}"

    by_input = {it["input_id"]: it for it in items}

    # Armed-but-gated (alert_state == "eligible", status == "armed")
    armed = by_input["temp_paired"]
    assert armed["kind"] == "drift_info"
    assert armed["input_status"] == "armed"
    assert armed["alert_state"] == "eligible"
    assert armed["alert_state_reason"] is not None
    assert armed["target_channel"] == "temperature"
    assert armed["direction"] == "-"
    assert armed["offset_robust"] == pytest.approx(-1.5)
    assert armed["input_name"] == "temperature (paired probes)"
    assert "drift_watch_link" in armed and "temp_paired" in armed["drift_watch_link"]

    # Shadow
    shadow = by_input["hd_physics"]
    assert shadow["kind"] == "drift_info"
    assert shadow["input_status"] == "shadow"
    assert shadow["alert_state"] == "off"
    assert shadow["target_channel"] == "humidity_deficit"
    assert shadow["input_name"] == "humidity deficit (physics)"


# ---------------------------------------------------------------------------
# Test 2 — drift_info items do NOT count toward anomaly_count or episode_count
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db_counts(db_gated_and_shadow):
    """Add one flagged reading to test anomaly_count stays sensor-only."""
    db = db_gated_and_shadow
    db.add(_sensor_reading(dt.datetime(2026, 6, 15, tzinfo=UTC)))
    await db.commit()
    return db


@pytest.fixture
def client_counts(db_counts):
    async def override_get_db():
        yield db_counts

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_drift_info_items_not_counted_as_alerts(client_counts):
    """drift_info_items do not count toward anomaly_count or episode_count."""
    r = client_counts.get("/api/anomalies/episodes", params={
        "tenant_id": T, "greenhouse_id": G, "threshold": 0.5,
        "start": WINDOW_START.isoformat(), "end": WINDOW_END.isoformat(),
    })
    assert r.status_code == 200
    body = AnomalyEpisodesResponse.model_validate(r.json())

    # 2 drift_info items are present
    assert len(body.drift_info_items) == 2
    assert all(item.kind == "drift_info" for item in body.drift_info_items)

    # episode_count counts only alert episodes (from anomaly_episodes table).
    # No anomaly_episodes rows were written, so episode_count comes from
    # flagged sensor_readings (the statistical episode from the reading).
    # anomaly_count is flagged-reading-only: 1 reading with score 0.9 >= 0.5.
    assert body.anomaly_count == 1

    # drift_info items have no anomaly_episodes row so they don't add to
    # episode_count either.  The reading creates one episode; no alert
    # episodes exist.
    assert body.episode_count == 1  # the reading episode only


# ---------------------------------------------------------------------------
# Test 3 — no duplicate when alerts are enabled
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db_enabled():
    """One input with alert_state=enabled: episode shows as alert card only."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
        s.add_all([
            # DriftWatchEpisode row for the input
            _dw_ep("temp_paired", "temperature", "armed"),
            # Input with alerts ENABLED → no drift_info card expected
            _dw_input("temp_paired", _SPEC_ARMED, "armed", "enabled"),
            # AnomalyEpisodeRecord written by drift_watch_alerts writer
            _alert_record("temperature", DETECTED),
        ])
        await s.commit()
        yield s
    await engine.dispose()


@pytest.fixture
def client_enabled(db_enabled):
    async def override_get_db():
        yield db_enabled

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_no_drift_info_duplicate_when_alerts_enabled(client_enabled):
    """An input with alert_state=enabled shows only as alert card, not drift_info."""
    r = client_enabled.get("/api/anomalies/episodes", params={
        "tenant_id": T, "greenhouse_id": G, "threshold": 0.5,
        "start": WINDOW_START.isoformat(), "end": WINDOW_END.isoformat(),
    })
    assert r.status_code == 200
    body = AnomalyEpisodesResponse.model_validate(r.json())

    # The drift alert row appears as an alert episode
    drift_eps = [e for e in body.episodes if e.detector == "drift_watch"]
    assert len(drift_eps) == 1, f"Expected 1 alert episode, got {drift_eps}"

    # No drift_info card for the same input (alert_state == enabled)
    assert body.drift_info_items == [], (
        f"Expected no drift_info items for enabled input, got {body.drift_info_items}"
    )
