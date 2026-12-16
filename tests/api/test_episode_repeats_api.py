"""GET /api/anomalies/episodes/{episode_id}/repeats (ADR-085 §4)."""

from __future__ import annotations

import datetime as dt
import itertools
from typing import AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from fastapi_cache import FastAPICache
from fastapi_cache.backends.inmemory import InMemoryBackend
from fastapi_cache.coder import JsonCoder
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.cache_keys import request_scoped_key_builder
from src.api.main import app
from src.api.schemas.anomaly_episodes import AnomalyEpisodeSpansResponse
from src.api.schemas.episode_explanations import EpisodeExplanationResponse
from src.api.services import readings_service
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    EpisodeExplanation,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.db.session import get_db

TENANT = "tenant_rep_api"
GH = "gh_rep_api"
OTHER_GH = "gh_rep_api_other"
KEY = {"X-API-Key": "secret-rep"}
OTHER_KEY = {"X-API-Key": "secret-rep-other"}
T0 = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.timezone.utc)
DAY = dt.timedelta(days=1)
ST = "stuck_tolerant"
REC_ID = "rec-rep-1"
PARAMS = {"tenant_id": TENANT, "greenhouse_id": GH}
_ids = itertools.count(1)


def _rec(rec_id: str = REC_ID, *, detector: str = ST, onset: dt.datetime = T0,
         gh: str = GH) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=rec_id, tenant_id=TENANT, greenhouse_id=gh, channel="rh", detector=detector,
        fault_type="stuck_sensor", onset_ts=onset, end_ts=onset + dt.timedelta(hours=2),
        detected_ts=onset, severity="warning", is_ongoing=False, path="upload",
        channels=["rh"], detectors=[detector],
    )


def _site(*, onset: dt.datetime, level: float = 70.0, mode: str = "shadow",
          linked: str | None = None) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        id=f"sde-api-{next(_ids):05d}", tenant_id=TENANT, greenhouse_id=GH, detector_id=ST,
        binding_key="b1", channel="rh", channels=["rh"], mode=mode, onset_ts=onset,
        end_ts=onset + dt.timedelta(hours=2), is_ongoing=False,
        evidence={"frozen_level": level, "spread": 0.0}, trigger="upload",
        anomaly_episode_id=linked,
    )


def _binding() -> SiteDetector:
    return SiteDetector(
        tenant_id=TENANT, greenhouse_id=GH, detector_id=ST, binding_key="b1", state="shadow",
        params={"dwell_width": 0.5},
    )


async def _seed_site_record(session: AsyncSession) -> None:
    """A stuck_tolerant record linked from a site row, plus two others at its level."""
    session.add_all([
        _rec(),
        _site(onset=T0, mode="alert", linked=REC_ID),
        _binding(),
        _site(onset=T0 - 10 * DAY),
        _site(onset=T0 + 3 * DAY, level=70.2),
    ])
    await session.commit()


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
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-rep")
    register_test_api_key("other_tenant", "secret-rep-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _url(episode_id: str) -> str:
    return f"/api/anomalies/episodes/{episode_id}/repeats"


def _parse(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


@pytest.mark.asyncio
async def test_repeats_returns_the_facts_of_a_site_record(session, client) -> None:
    await _seed_site_record(session)
    r = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["episode_id"] == REC_ID
    assert (body["detector_id"], body["channel"]) == (ST, "rh")
    assert body["source"] == "site_detector_episodes"
    assert body["includes_shadow"] is True
    assert body["window_days"] == 180
    assert _parse(body["window_start"]) == T0 - 180 * DAY
    assert _parse(body["window_end"]) == T0 + 180 * DAY
    sd = body["same_detector"]
    assert (sd["count"], sd["earlier_count"]) == (2, 1)
    assert _parse(sd["first_onset"]) == T0 - 10 * DAY
    assert _parse(sd["last_onset"]) == T0 + 3 * DAY
    assert body["same_level"]["count"] == 2
    assert body["same_level"]["earlier_count"] == 1
    assert body["level_rule"] == "frozen_level_within_dwell_width"
    assert body["no_level_reason"] is None
    assert body["others_without_level"] == 0


@pytest.mark.asyncio
async def test_repeats_for_a_detector_without_level(session, client) -> None:
    session.add_all([
        _rec(detector="statistical"),
        _rec("rec-stat-2", detector="statistical", onset=T0 - 20 * DAY),
    ])
    await session.commit()
    r = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "anomaly_episodes"
    assert body["includes_shadow"] is False
    assert body["same_detector"]["count"] == 1
    assert body["no_level_reason"] == "detector_gives_no_level"
    assert body["same_level"] is None
    assert body["level_rule"] is None
    assert body["others_without_level"] is None


@pytest.mark.asyncio
async def test_repeats_404_for_unknown_id_and_for_another_greenhouse(session, client) -> None:
    session.add(_rec("rec-other-gh", gh=OTHER_GH))
    await session.commit()
    r = client.get(_url("no-such-episode"), params=PARAMS, headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Episode not found"
    # The row exists, but in another greenhouse of the same tenant.
    r = client.get(_url("rec-other-gh"), params=PARAMS, headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Episode not found"
    # Its own greenhouse finds it.
    r = client.get(
        _url("rec-other-gh"), params={"tenant_id": TENANT, "greenhouse_id": OTHER_GH}, headers=KEY
    )
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_repeats_requires_api_key_and_tenant_access(session, client) -> None:
    await _seed_site_record(session)
    no_key_ref = client.get("/api/anomalies/episodes/rec-x/explanation", params=PARAMS)
    no_key = client.get(_url(REC_ID), params=PARAMS)
    assert no_key_ref.status_code in (401, 403)
    assert no_key.status_code == no_key_ref.status_code

    other_ref = client.get(
        "/api/anomalies/episodes/rec-x/explanation", params=PARAMS, headers=OTHER_KEY
    )
    other = client.get(_url(REC_ID), params=PARAMS, headers=OTHER_KEY)
    assert other_ref.status_code in (401, 403)
    assert other.status_code == other_ref.status_code
    assert "same_detector" not in other.text


@pytest.mark.asyncio
async def test_repeats_route_does_not_shadow_spans_or_explanation(session, client) -> None:
    await _seed_site_record(session)
    session.add(
        EpisodeExplanation(
            episode_id=REC_ID, tenant_id=TENANT, greenhouse_id=GH, status="explained",
            likely_cause_label="Probe stuck", confidence="high", result={"summary": "x"},
        )
    )
    await session.commit()

    spans = client.get(
        "/api/anomalies/episodes/spans",
        params={**PARAMS, "start": (T0 - DAY).isoformat(), "end": (T0 + DAY).isoformat()},
        headers=KEY,
    )
    assert spans.status_code == 200, spans.text
    AnomalyEpisodeSpansResponse.model_validate(spans.json())
    assert "same_detector" not in spans.json()

    expl = client.get(f"/api/anomalies/episodes/{REC_ID}/explanation", params=PARAMS, headers=KEY)
    assert expl.status_code == 200, expl.text
    EpisodeExplanationResponse.model_validate(expl.json())
    assert expl.json()["status"] == "explained"
    assert "same_detector" not in expl.json()

    rep = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert rep.status_code == 200, rep.text
    assert rep.json()["same_detector"]["count"] == 2

    # "spans" as an id is still the repeats route of an (unknown) episode.
    spans_as_id = client.get(_url("spans"), params=PARAMS, headers=KEY)
    assert spans_as_id.status_code == 404
    # The repeats handler answered, not a route miss.
    assert spans_as_id.json()["message"] == "Episode not found"


@pytest.mark.asyncio
async def test_repeats_response_is_not_cached(session, client, monkeypatch) -> None:
    # Redis is absent in tests, so a cached route would not cache here; a
    # working in-memory backend makes a stray @cache on this route visible.
    # FastAPICache.init is a no-op once the app lifespan ran, so set the class
    # state directly (monkeypatch restores it).
    for name, value in {
        "_init": True, "_backend": InMemoryBackend(), "_prefix": "test-repeats",
        "_expire": None, "_coder": JsonCoder, "_key_builder": request_scoped_key_builder,
        "_enable": True,
    }.items():
        monkeypatch.setattr(FastAPICache, name, value)

    # Sanity (review Q2): the backend above is active. GET /api/anomalies/episodes
    # carries @cache, so its second identical request must return the first,
    # stale anomaly_count without awaiting count_flagged_rows again. If a
    # fastapi-cache2 upgrade renamed the attributes set above, caching would be
    # off and this fails instead of the not-cached check passing vacuously.
    counts = itertools.count(1)
    awaited: list[int] = []

    async def fake_count_flagged_rows(*args, **kwargs) -> int:
        n = next(counts)
        awaited.append(n)
        return n

    monkeypatch.setattr(readings_service, "count_flagged_rows", fake_count_flagged_rows)
    cached_params = {
        **PARAMS, "start": (T0 - DAY).isoformat(), "end": (T0 + DAY).isoformat(),
    }
    cached_first = client.get("/api/anomalies/episodes", params=cached_params, headers=KEY)
    cached_second = client.get("/api/anomalies/episodes", params=cached_params, headers=KEY)
    assert cached_first.status_code == 200, cached_first.text
    assert cached_second.status_code == 200, cached_second.text
    assert cached_first.json()["anomaly_count"] == 1
    assert cached_second.json()["anomaly_count"] == cached_first.json()["anomaly_count"]
    assert awaited == [1]

    await _seed_site_record(session)
    first = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert first.status_code == 200, first.text
    assert first.json()["same_detector"]["count"] == 2

    session.add(_site(onset=T0 - 30 * DAY))
    await session.commit()
    second = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert second.status_code == 200, second.text
    assert second.json()["same_detector"]["count"] == 3
    assert second.json()["same_level"]["count"] == 3
