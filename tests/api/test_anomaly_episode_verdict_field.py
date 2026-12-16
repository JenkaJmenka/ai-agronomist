"""The verdict of the linked anomaly_episodes row on /episodes and /episodes/spans (ADR-076 D2).

The verdict rides on the existing record/explanation statement, so a page
still issues 5 statements.
"""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.main import app
from src.api.schemas.anomaly_episodes import AnomalyEpisodesResponse
from src.api.services.anomaly_episode_service import fetch_anomaly_episodes
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeVerdict, SensorReading
from src.db.session import get_db

T, G = "t_episode_verdict", "g_episode_verdict"
UTC = dt.timezone.utc
T0 = dt.datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
WINDOW = (dt.datetime(2026, 6, 1, tzinfo=UTC), dt.datetime(2026, 7, 1, tzinfo=UTC))
PARAMS = {
    "tenant_id": T, "greenhouse_id": G, "threshold": 0.5,
    "start": WINDOW[0].isoformat(), "end": WINDOW[1].isoformat(),
}


def _readings() -> list[SensorReading]:
    """One humidity reading episode of 4 rows from T0."""
    return [
        SensorReading(
            tenant_id=T, greenhouse_id=G, timestamp=T0 + dt.timedelta(minutes=5 * i),
            temperature=22.0, humidity=30.0, co2=400.0, light=300.0, anomaly_score=0.9,
            trigger_channel="humidity", trigger_detector="statistical",
            detected_severity="warning", trigger_value=30.0,
        )
        for i in range(4)
    ]


def _upload_row() -> AnomalyEpisodeRecord:
    """The upload row the reading episode links to (same channel and detector, overlapping)."""
    return AnomalyEpisodeRecord(
        id="up-1", tenant_id=T, greenhouse_id=G, channel="humidity", channels=["humidity"],
        detector="statistical", fault_type="unknown", onset_ts=T0,
        end_ts=T0 + dt.timedelta(minutes=15), detected_ts=T0 + dt.timedelta(minutes=15),
        severity="warning", is_ongoing=False, path="upload",
    )


def _site_row(rid: str, onset: dt.datetime) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=rid, tenant_id=T, greenhouse_id=G, channel="temperature",
        channels=["temperature", "measured_plant_temp"], detector="pair_redundant",
        fault_type="unknown", onset_ts=onset, end_ts=onset + dt.timedelta(hours=2),
        detected_ts=onset + dt.timedelta(hours=2), severity="warning",
        is_ongoing=False, path="upload",
    )


def _verdict(episode_id: str, verdict: str) -> EpisodeVerdict:
    return EpisodeVerdict(
        episode_id=episode_id, tenant_id=T, greenhouse_id=G, verdict=verdict,
        operator_id="op", operator_confidence=0.8,
    )


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        s.add_all(_readings())
        s.add_all([
            _upload_row(),
            _site_row("site-unclear", T0 + dt.timedelta(days=1)),
            _site_row("site-none", T0 + dt.timedelta(days=2)),
        ])
        await s.flush()
        s.add_all([
            _verdict("up-1", "confirmed_anomaly"),
            _verdict("site-unclear", "unclear"),
        ])
        await s.commit()
        yield s
    await engine.dispose()


@pytest.fixture
def client(db: AsyncSession) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


EXPECTED = {
    ("statistical", "up-1"): "confirmed_anomaly",
    ("pair_redundant", "site-unclear"): "unclear",
    ("pair_redundant", "site-none"): None,
}


def test_verdict_comes_from_the_linked_row(client):
    r = client.get("/api/anomalies/episodes", params=PARAMS)
    assert r.status_code == 200
    body = AnomalyEpisodesResponse.model_validate(r.json())
    listed = {(e.detector, e.record_id): e.verdict for e in body.episodes}
    assert listed == EXPECTED

    raw_listed = {(e["detector"], e["record_id"]): e["verdict"] for e in r.json()["episodes"]}
    assert raw_listed == EXPECTED  # serialised, not only defaulted by the schema

    s = client.get("/api/anomalies/episodes/spans", params=PARAMS)
    assert s.status_code == 200
    spans = {(sp["detector"], sp["record_id"]): sp["verdict"] for sp in s.json()["spans"]}
    assert spans == EXPECTED


@pytest.mark.asyncio
async def test_verdict_join_adds_no_statement(db):
    seen: list[str] = []
    eng = db.bind.sync_engine
    listener = lambda conn, cur, stmt, *a: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        eps = await fetch_anomaly_episodes(
            db, tenant_id=T, greenhouse_id=G, start=WINDOW[0], end=WINDOW[1],
            threshold=0.5, sample_limit=5, incidents=[])
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    # The verdict rows are present and reach the episodes ...
    assert {(e["detector"], e["record_id"]): e["verdict"] for e in eps} == EXPECTED
    # ... through the record/explanation join: flagged rows, recovery
    # releases, drift join, site-detector rows, record/explanation/verdict join.
    assert len(seen) == 5
    assert len([q for q in seen if "episode_verdicts" in q]) == 1
