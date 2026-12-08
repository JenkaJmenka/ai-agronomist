"""Reading episodes link only to eligible persisted rows, preferring the same detector (ADR-024 §1)."""

from __future__ import annotations

import datetime as dt
from typing import Any, AsyncIterator, Generator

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
WINDOW = {
    "tenant_id": TENANT,
    "greenhouse_id": GH,
    "start": (T0 - dt.timedelta(hours=1)).isoformat(),
    "end": (T0 + dt.timedelta(hours=3)).isoformat(),
    "threshold": 0.5,
}
KEY = {"X-API-Key": "secret-x"}


def _record(
    rec_id: str, *, detector: str = "statistical", onset: dt.datetime = T0,
    minutes: int = 15, path: str = "upload", source: str | None = None,
) -> AnomalyEpisodeRecord:
    end = onset + dt.timedelta(minutes=minutes)
    return AnomalyEpisodeRecord(
        id=rec_id, tenant_id=TENANT, greenhouse_id=GH, channel="humidity",
        detector=detector, fault_type="unknown", onset_ts=onset, end_ts=end,
        detected_ts=end, severity="warning", is_ongoing=False, path=path,
        source=source, channels=["humidity"],
    )


def _readings(detector: str = "statistical", count: int = 4) -> list[SensorReading]:
    return [
        SensorReading(
            tenant_id=TENANT, greenhouse_id=GH,
            timestamp=T0 + dt.timedelta(minutes=5 * i),
            temperature=22.0, humidity=30.0, co2=400.0, light=500.0,
            anomaly_score=0.9, trigger_channel="humidity",
            trigger_detector=detector, detected_severity="warning",
            trigger_value=30.0,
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


@pytest.fixture
def client(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-x")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


async def _episode(
    session: AsyncSession, client: TestClient, readings: list[SensorReading],
    records: list[AnomalyEpisodeRecord],
) -> dict[str, Any]:
    session.add_all(readings)
    session.add_all(records)
    await session.commit()
    r = client.get("/api/anomalies/episodes", params=WINDOW, headers=KEY)
    assert r.status_code == 200
    episodes = [e for e in r.json()["episodes"] if e["channel"] == "humidity" and e["detector"] != "drift_watch"]
    assert len(episodes) == 1
    return episodes[0]


@pytest.mark.asyncio
async def test_drift_row_not_linked_to_reading_episode(session, client) -> None:
    drift = _record(
        "drift-1", detector="drift_watch", path="drift_watch",
        onset=T0 - dt.timedelta(minutes=10), minutes=40,
    )
    ep = await _episode(session, client, _readings(), [drift])
    assert ep["record_id"] is None
    assert ep["explanation_status"] is None


@pytest.mark.asyncio
async def test_synthetic_row_not_linked_to_reading_episode(session, client) -> None:
    syn = _record("syn-1", path="upload", source="synthetic:spike")
    ep = await _episode(session, client, _readings(), [syn])
    assert ep["record_id"] is None


@pytest.mark.asyncio
async def test_matching_detector_preferred_over_earlier_other_detector(session, client) -> None:
    rows = [
        _record("a-spike", detector="spike_mad", onset=T0 - dt.timedelta(minutes=5)),
        _record("z-stat", detector="statistical", onset=T0),
    ]
    ep = await _episode(session, client, _readings(), rows)
    assert ep["record_id"] == "z-stat"


@pytest.mark.asyncio
async def test_earliest_onset_wins_among_matching_detector(session, client) -> None:
    rows = [
        _record("a-late", onset=T0 + dt.timedelta(minutes=5)),
        _record("z-early", onset=T0),
    ]
    ep = await _episode(session, client, _readings(), rows)
    assert ep["record_id"] == "z-early"


@pytest.mark.asyncio
async def test_falls_back_to_other_detector_when_no_match(session, client) -> None:
    ep = await _episode(session, client, _readings(), [_record("only-spike", detector="spike_mad")])
    assert ep["record_id"] == "only-spike"


@pytest.mark.asyncio
async def test_lstm_statistical_episode_matches_statistical_row(session, client) -> None:
    rows = [
        _record("a-spike", detector="spike_mad", onset=T0 - dt.timedelta(minutes=5)),
        _record("z-stat", detector="statistical", onset=T0),
    ]
    ep = await _episode(session, client, _readings("lstm+statistical"), rows)
    assert ep["detector"] == "lstm+statistical"
    assert ep["record_id"] == "z-stat"


OTHER_TENANT = "tenant_other"
OTHER_GH = "gh_other"


def _explanation(
    episode_id: str, *, tenant_id: str = TENANT, greenhouse_id: str = GH,
) -> EpisodeExplanation:
    return EpisodeExplanation(
        episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        status="explained", likely_cause_label="Vent stuck open", confidence="medium",
    )


@pytest.mark.asyncio
async def test_drift_episode_carries_record_id_and_explanation(session, client) -> None:
    drift = _record("drift-1", detector="drift_watch", path="drift_watch", minutes=30)
    session.add_all([drift, _explanation("drift-1")])
    await session.commit()
    r = client.get("/api/anomalies/episodes", params=WINDOW, headers=KEY)
    assert r.status_code == 200
    drifts = [e for e in r.json()["episodes"] if e["detector"] == "drift_watch"]
    assert [e["episode_id"] for e in drifts] == ["drift_watch:drift-1"]
    ep = drifts[0]
    assert ep["record_id"] == "drift-1"
    assert ep["explanation_status"] == "explained"
    assert ep["likely_cause_label"] == "Vent stuck open"
    assert ep["explanation_confidence"] == "medium"


@pytest.mark.asyncio
async def test_other_tenant_record_not_attached(session, client) -> None:
    foreign = _record("other-tenant-1")
    foreign.tenant_id = OTHER_TENANT  # same greenhouse id, channel and span
    session.add(_explanation("other-tenant-1", tenant_id=OTHER_TENANT))
    ep = await _episode(session, client, _readings(), [foreign])
    assert ep["record_id"] is None
    assert ep["explanation_status"] is None
    assert ep["likely_cause_label"] is None and ep["explanation_confidence"] is None


@pytest.mark.asyncio
async def test_other_greenhouse_record_not_attached(session, client) -> None:
    foreign = _record("other-gh-1")
    foreign.greenhouse_id = OTHER_GH  # same tenant, channel and span
    session.add(_explanation("other-gh-1", greenhouse_id=OTHER_GH))
    ep = await _episode(session, client, _readings(), [foreign])
    assert ep["record_id"] is None
    assert ep["explanation_status"] is None
    assert ep["likely_cause_label"] is None and ep["explanation_confidence"] is None


@pytest.mark.asyncio
async def test_foreign_explanation_not_attached(session, client) -> None:
    session.add(_explanation("own-1", tenant_id=OTHER_TENANT))
    ep = await _episode(session, client, _readings(), [_record("own-1")])
    assert ep["record_id"] == "own-1"
    assert ep["explanation_status"] is None
    assert ep["likely_cause_label"] is None and ep["explanation_confidence"] is None
