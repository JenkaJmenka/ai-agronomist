"""GET /api/anomalies/episodes/spans: the merged episodes as compact spans (ADR-076 D1).

The spans are the episodes of ``/episodes``, built by the same code, but each
source is cut at ``EPISODE_SPAN_MAX`` instead of ``ANOMALY_EPISODE_MAX``, they
carry seven fields only and are sorted by start.
"""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.api.services.anomaly_episode_service as svc
from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services.anomaly_episode_service import (
    fetch_anomaly_episodes,
    fetch_episode_spans,
)
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeVerdict, SensorReading
from src.db.session import get_db

T, G = "t_episode_spans", "g_episode_spans"
UTC = dt.timezone.utc
T0 = dt.datetime(2026, 6, 10, 12, 0, tzinfo=UTC)
WINDOW = (dt.datetime(2026, 6, 1, tzinfo=UTC), dt.datetime(2026, 7, 1, tzinfo=UTC))
PARAMS = {
    "tenant_id": T, "greenhouse_id": G, "threshold": 0.5,
    "start": WINDOW[0].isoformat(), "end": WINDOW[1].isoformat(),
}
KEY = {"X-API-Key": "secret-spans"}
SEVEN = {"episode_id", "record_id", "channel", "detector", "start_ts", "end_ts", "verdict"}
# Three reading episodes a day apart (far beyond the grouping gap), scores
# chosen so the peak_score ranking of /episodes is not the start order.
READING_STARTS_AND_SCORES = [
    (T0, 0.6),
    (T0 + dt.timedelta(days=1), 0.9),
    (T0 + dt.timedelta(days=2), 0.7),
]


def _flagged(ts: dt.datetime, score: float) -> SensorReading:
    return SensorReading(
        tenant_id=T, greenhouse_id=G, timestamp=ts, temperature=22.0,
        humidity=30.0, co2=400.0, light=300.0, anomaly_score=score,
        trigger_channel="humidity", trigger_detector="statistical",
        detected_severity="warning", trigger_value=30.0,
    )


def _site_row(rid: str, onset: dt.datetime) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=rid, tenant_id=T, greenhouse_id=G, channel="temperature",
        channels=["temperature", "measured_plant_temp"], detector="pair_redundant",
        fault_type="unknown", onset_ts=onset, end_ts=onset + dt.timedelta(hours=2),
        detected_ts=onset + dt.timedelta(hours=2), severity="warning",
        is_ongoing=False, path="upload",
    )


def _drift_row(rid: str, detected: dt.datetime) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=rid, tenant_id=T, greenhouse_id=G, channel="temperature",
        detector="drift_watch", fault_type="calibration_drift",
        onset_ts=detected - dt.timedelta(hours=5), end_ts=detected + dt.timedelta(days=1),
        detected_ts=detected, duration_seconds=1, severity="warning",
        trigger_value=-2.0, is_ongoing=True, path="drift_watch",
    )


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    """Three reading episodes, one site-detector row (verdict unclear), one drift row."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        s.add_all([_flagged(ts, score) for ts, score in READING_STARTS_AND_SCORES])
        # The site row starts before every reading episode and the drift row
        # after them, so the merged list order (readings by score, then drift,
        # then site) is not the start order.
        s.add(_site_row("site-1", T0 - dt.timedelta(days=2)))
        s.add(_drift_row("drift-1", T0 + dt.timedelta(days=4)))
        await s.flush()
        s.add(EpisodeVerdict(
            episode_id="site-1", tenant_id=T, greenhouse_id=G, verdict="unclear",
            operator_id="op", operator_confidence=0.5,
        ))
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


def _key(item: dict) -> tuple:
    return (item["episode_id"], item["detector"], item["start_ts"], item["end_ts"],
            item["verdict"])


def _spans(client: TestClient, **overrides) -> dict:
    r = client.get("/api/anomalies/episodes/spans", params={**PARAMS, **overrides})
    assert r.status_code == 200, r.text
    return r.json()


def test_spans_equal_the_list_below_the_cap(client):
    episodes = client.get("/api/anomalies/episodes", params=PARAMS)
    assert episodes.status_code == 200
    listed = {_key(e) for e in episodes.json()["episodes"]}
    body = _spans(client)
    spans = {_key(s) for s in body["spans"]}

    detectors = sorted(d for _, d, *_ in spans)
    assert detectors == ["drift_watch", "pair_redundant"] + ["statistical"] * 3
    assert spans == listed
    assert ("site-1", "pair_redundant") in {(k[0], k[1]) for k in spans}
    assert body["truncated"] is False
    assert body["span_count"] == len(body["spans"]) == 5
    assert body["threshold"] == 0.5


@pytest.mark.asyncio
async def test_spans_are_not_cut_at_the_list_cap(db, monkeypatch):
    kw = dict(tenant_id=T, greenhouse_id=G, start=WINDOW[0], end=WINDOW[1], threshold=0.5)
    listed = await fetch_anomaly_episodes(
        db, **kw, sample_limit=5, incidents=[], episode_max=1)
    assert sum(e["detector"] == "statistical" for e in listed) == 1

    # Shrink the list cap the module reads at call time: a spans path that
    # cut at ANOMALY_EPISODE_MAX instead of span_max would return 1 here.
    monkeypatch.setattr(svc, "ANOMALY_EPISODE_MAX", 1)
    spans, truncated = await fetch_episode_spans(db, **kw)
    assert sum(s["detector"] == "statistical" for s in spans) == 3
    assert truncated is False

    spans, truncated = await fetch_episode_spans(db, **kw, span_max=2)
    assert sum(s["detector"] == "statistical" for s in spans) == 2
    assert truncated is True


def test_spans_carry_only_the_seven_fields(client):
    spans = _spans(client)["spans"]
    assert len(spans) == 5
    for span in spans:
        assert set(span) == SEVEN
        assert "samples" not in span


def test_spans_are_sorted_by_start(client):
    listed = client.get("/api/anomalies/episodes", params=PARAMS).json()["episodes"]
    listed_starts = [dt.datetime.fromisoformat(e["start_ts"]) for e in listed]
    assert listed_starts != sorted(listed_starts)  # the fixture is not pre-sorted

    spans = _spans(client)["spans"]
    starts = [dt.datetime.fromisoformat(s["start_ts"]) for s in spans]
    assert len(starts) == 5
    assert starts == sorted(starts)
    assert spans[0]["episode_id"] == "site-1"
    assert spans[-1]["detector"] == "drift_watch"


def test_spans_threshold_selects_reading_episodes(client):
    def reading_starts(items: list[dict]) -> set[str]:
        return {i["start_ts"] for i in items if i["detector"] == "statistical"}

    low = _spans(client)
    high = _spans(client, threshold=0.65)
    listed_high = client.get(
        "/api/anomalies/episodes", params={**PARAMS, "threshold": 0.65},
    ).json()["episodes"]

    dropped = T0.isoformat()  # the 0.6 episode
    assert dropped in reading_starts(low["spans"])
    assert dropped not in reading_starts(high["spans"])
    assert len(reading_starts(high["spans"])) == 2
    assert reading_starts(high["spans"]) == reading_starts(listed_high)
    assert high["threshold"] == 0.65


def test_spans_refuse_another_tenant(db, monkeypatch):
    async def override_get_db():
        yield db

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(T, "secret-spans")
    register_test_api_key("other_tenant_spans", "secret-other-spans")
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as c:
            other = {"X-API-Key": "secret-other-spans"}
            reference = c.get("/api/anomalies/episodes", params=PARAMS, headers=other)
            assert reference.status_code in (401, 403)
            r = c.get("/api/anomalies/episodes/spans", params=PARAMS, headers=other)
            assert r.status_code == reference.status_code
            assert "site-1" not in r.text and "spans" not in r.json()
            own = c.get("/api/anomalies/episodes/spans", params=PARAMS, headers=KEY)
            assert own.status_code == 200
            assert own.json()["span_count"] == 5
    finally:
        app.dependency_overrides.clear()
        clear_test_api_keys()
