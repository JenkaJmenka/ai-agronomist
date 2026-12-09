"""GET /api/anomalies/episodes/{id}/explanation and the episode summary fields (ADR-018 §7.2)."""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, SensorReading
from src.db.session import get_db

TENANT = "tenant_x"
GH = "gh_x"
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
HUMIDITY_DROP = 30.0
WINDOW = {
    "tenant_id": TENANT,
    "greenhouse_id": GH,
    "start": (T0 - dt.timedelta(hours=1)).isoformat(),
    "end": (T0 + dt.timedelta(hours=3)).isoformat(),
    "threshold": 0.5,
}
KEY = {"X-API-Key": "secret-x"}


def _record(rec_id: str, *, channel: str, onset: dt.datetime, minutes: int, path: str = "upload"):
    end = onset + dt.timedelta(minutes=minutes)
    return AnomalyEpisodeRecord(
        id=rec_id, tenant_id=TENANT, greenhouse_id=GH, channel=channel,
        detector="statistical", fault_type="unknown", onset_ts=onset, end_ts=end,
        detected_ts=end, severity="warning", is_ongoing=False, path=path,
        channels=[channel],
    )


def _readings(start: dt.datetime, count: int = 4):
    return [
        SensorReading(
            tenant_id=TENANT, greenhouse_id=GH,
            timestamp=start + dt.timedelta(minutes=5 * i),
            temperature=22.0, humidity=HUMIDITY_DROP, co2=400.0, light=500.0,
            anomaly_score=0.9, trigger_channel="humidity",
            trigger_detector="statistical", detected_severity="warning",
            trigger_value=HUMIDITY_DROP,
        )
        for i in range(count)
    ]


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


def _make_client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-x")
    register_test_api_key("other_tenant", "secret-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    yield from _make_client(session, monkeypatch)


def _url(episode_id: str) -> str:
    return f"/api/anomalies/episodes/{episode_id}/explanation"


async def _seed_explained(session: AsyncSession) -> None:
    session.add(_record("rec-1", channel="humidity", onset=T0, minutes=15))
    await session.flush()
    session.add(
        EpisodeExplanation(
            episode_id="rec-1", tenant_id=TENANT, greenhouse_id=GH, status="explained",
            likely_cause_code="vent_stuck", likely_cause_label="Vent stuck open",
            confidence="high", result={"summary": "x"}, raw_output="SECRET RAW",
            evidence={"pack": 1}, evidence_hash="0123456789abcdef", provider="p",
        )
    )
    await session.commit()


@pytest.mark.asyncio
async def test_detail_returns_row_without_raw_output(session, client) -> None:
    await _seed_explained(session)
    r = client.get(_url("rec-1"), params={"tenant_id": TENANT, "greenhouse_id": GH}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert "raw_output" not in body and "SECRET RAW" not in r.text
    assert body["episode_id"] == "rec-1"
    assert body["status"] == "explained"
    assert body["confidence"] == "high"
    assert body["result"] == {"summary": "x"}
    assert body["evidence_hash"] == "0123456789abcdef"
    assert body["created_at"] and body["updated_at"]


def test_detail_404_when_absent(client) -> None:
    r = client.get(_url("nope"), params={"tenant_id": TENANT, "greenhouse_id": GH}, headers=KEY)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_detail_enforces_tenant(session, client) -> None:
    await _seed_explained(session)
    reference = client.get(
        "/api/anomalies/episodes", params=WINDOW, headers={"X-API-Key": "secret-other"}
    )
    assert reference.status_code in (401, 403)
    r = client.get(
        _url("rec-1"), params={"tenant_id": TENANT, "greenhouse_id": GH},
        headers={"X-API-Key": "secret-other"},
    )
    assert r.status_code == reference.status_code
    assert "SECRET" not in r.text and "vent_stuck" not in r.text


@pytest.mark.asyncio
async def test_summary_carries_record_id_and_status(session, client) -> None:
    live_start = T0 + dt.timedelta(hours=2)
    session.add_all(_readings(T0) + _readings(live_start))
    session.add(_record("up-1", channel="humidity", onset=T0, minutes=15))
    live = _record("live-1", channel="humidity", onset=live_start, minutes=15, path="live")
    live.channels = ["temperature", "humidity"]
    live.channel = "temperature"  # matched through `channels`
    session.add(live)
    await session.flush()
    session.add_all(
        [
            EpisodeExplanation(
                episode_id="up-1", tenant_id=TENANT, greenhouse_id=GH, status="explained",
                likely_cause_label="Vent stuck open", confidence="medium",
            ),
            EpisodeExplanation(
                episode_id="live-1", tenant_id=TENANT, greenhouse_id=GH, status="pending",
                likely_cause_label="Probe drift",
            ),
        ]
    )
    await session.commit()

    r = client.get("/api/anomalies/episodes", params=WINDOW, headers=KEY)
    assert r.status_code == 200
    by_start = {e["start_ts"][:16]: e for e in r.json()["episodes"]}
    up = by_start[T0.strftime("%Y-%m-%dT%H:%M")]
    lv = by_start[live_start.strftime("%Y-%m-%dT%H:%M")]
    assert (up["record_id"], up["explanation_status"], up["likely_cause_label"]) == (
        "up-1", "explained", "Vent stuck open",
    )
    assert up["explanation_confidence"] == "medium"
    assert (lv["record_id"], lv["explanation_status"], lv["likely_cause_label"]) == (
        "live-1", "pending", "Probe drift",
    )


@pytest.mark.asyncio
async def test_summary_fields_null_without_record(session, client) -> None:
    session.add_all(_readings(T0))
    await session.commit()
    r = client.get("/api/anomalies/episodes", params=WINDOW, headers=KEY)
    assert r.status_code == 200
    episodes = r.json()["episodes"]
    assert episodes
    for e in episodes:
        assert e["record_id"] is None
        assert e["explanation_status"] is None
        assert e["likely_cause_label"] is None
        assert e["explanation_confidence"] is None


@pytest.mark.asyncio
async def test_summary_record_without_explanation(session, client) -> None:
    session.add_all(_readings(T0))
    session.add(_record("up-2", channel="humidity", onset=T0, minutes=15))
    await session.commit()
    e = client.get("/api/anomalies/episodes", params=WINDOW, headers=KEY).json()["episodes"][0]
    assert e["record_id"] == "up-2"
    assert e["explanation_status"] is None
