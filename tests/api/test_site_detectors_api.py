"""GET /api/greenhouses/{id}/detectors and /detectors/episodes (ADR-030 §5, §9)."""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator, Generator

import pandas as pd
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services.site_detector_store import (
    set_evaluated_to,
    upsert_detector_state,
    upsert_episodes,
)
from src.db.models import Base
from src.db.session import get_db
from src.models.site_detection.contracts import Episode

TENANT = "tenant_sd"
OTHER_TENANT = "other_tenant_sd"
GH = "gh_sd"
KEY = {"X-API-Key": "secret-sd"}
OTHER_KEY = {"X-API-Key": "secret-sd-other"}
T0 = pd.Timestamp("2026-11-01T00:00:00Z")
H = pd.Timedelta(hours=1)
def _utc(value: str) -> pd.Timestamp:
    """Parse an API timestamp; a naive one is UTC (SQLite drops tzinfo, Postgres keeps it)."""
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


BIG_PARAMS = {"secret_param": [1.5, 2.5, 3.5], "median": 21.7}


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
    register_test_api_key(TENANT, "secret-sd")
    register_test_api_key(OTHER_TENANT, "secret-sd-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _detectors_url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/detectors"


def _episodes_url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/detectors/episodes"


async def _state(
    session: AsyncSession, detector_id: str, binding_key: str, state: str = "shadow",
    *, greenhouse_id: str = GH, tenant_id: str = TENANT,
) -> None:
    await upsert_detector_state(
        session, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        detector_id=detector_id, binding_key=binding_key, state=state,
        reason=f"{state} reason", channels=[binding_key], params=BIG_PARAMS,
        budget={"per_week": 1}, calibrated_from=T0 - 28 * 24 * H, calibrated_to=T0,
        clean_weeks_used=4,
    )


async def _episodes(
    session: AsyncSession, detector_id: str, binding_key: str, onsets_h: list[int],
    mode: str, *, tenant_id: str = TENANT,
) -> None:
    eps = [
        Episode(
            channel=binding_key, channels=(binding_key,), onset=T0 + h * H,
            detected=T0 + h * H + H, end=T0 + h * H + 2 * H, ongoing=False,
            evidence={"onset_h": h},
        )
        for h in onsets_h
    ]
    await upsert_episodes(
        session, tenant_id=tenant_id, greenhouse_id=GH, detector_id=detector_id,
        binding_key=binding_key, episodes=eps, mode=mode, trigger="upload",
    )


@pytest.mark.asyncio
async def test_detectors_lists_states_without_params(session, client) -> None:
    await _state(session, "stuck_tolerant", "temp_b")
    await _state(session, "flatline", "temp_a", state="calibrating")
    await _state(session, "stuck_tolerant", "hum_a")
    await set_evaluated_to(
        session, tenant_id=TENANT, greenhouse_id=GH, detector_id="flatline",
        binding_key="temp_a", evaluated_to=T0 + 5 * H,
    )
    await session.commit()

    r = client.get(_detectors_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant_id"] == TENANT and body["greenhouse_id"] == GH
    assert [(d["detector_id"], d["binding_key"]) for d in body["detectors"]] == [
        ("flatline", "temp_a"), ("stuck_tolerant", "hum_a"), ("stuck_tolerant", "temp_b"),
    ]
    assert "secret_param" not in r.text
    expected_keys = {
        "detector_id", "binding_key", "channels", "state", "state_reason",
        "calibrated_from", "calibrated_to", "clean_weeks_used", "budget",
        "evaluated_to", "updated_at", "alerting_enabled", "muted", "forced_off",
    }
    for item in body["detectors"]:
        assert set(item) == expected_keys
        assert item["budget"] == {"per_week": 1} and item["clean_weeks_used"] == 4
        assert item["channels"] == [item["binding_key"]]
        assert item["calibrated_to"] and item["updated_at"]
    first = body["detectors"][0]
    assert first["state"] == "calibrating" and first["state_reason"] == "calibrating reason"
    assert _utc(first["evaluated_to"]) == T0 + 5 * H
    assert body["detectors"][1]["evaluated_to"] is None


def test_detectors_unknown_greenhouse_is_empty_list(client) -> None:
    r = client.get(_detectors_url("nope"), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    assert r.json() == {"tenant_id": TENANT, "greenhouse_id": "nope", "detectors": []}


@pytest.mark.asyncio
async def test_detectors_enforces_tenant(session, client) -> None:
    await _state(session, "stuck_tolerant", "temp_a")
    await _episodes(session, "stuck_tolerant", "temp_a", [1], "shadow")
    await session.commit()
    reference = client.get(
        f"/api/greenhouses/{GH}/channels", params={"tenant_id": TENANT}, headers=OTHER_KEY,
    )
    assert reference.status_code in (401, 403)
    for url in (_detectors_url(), _episodes_url()):
        r = client.get(url, params={"tenant_id": TENANT}, headers=OTHER_KEY)
        assert r.status_code == reference.status_code
        assert "temp_a" not in r.text
    # The owning key still sees the data, so the refusal is about the key.
    ok = client.get(_detectors_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert ok.status_code == 200 and len(ok.json()["detectors"]) == 1


@pytest.mark.asyncio
async def test_episodes_filter_by_mode_and_detector(session, client) -> None:
    await _episodes(session, "stuck_tolerant", "temp_a", [1, 2], "shadow")
    await _episodes(session, "stuck_tolerant", "temp_b", [3], "alert")
    await _episodes(session, "flatline", "temp_a", [4], "shadow")
    await _episodes(session, "flatline", "temp_a", [9], "shadow", tenant_id=OTHER_TENANT)
    await session.commit()

    def onsets(**params) -> list[tuple[str, str, int]]:
        r = client.get(_episodes_url(), params={"tenant_id": TENANT, **params}, headers=KEY)
        assert r.status_code == 200
        return [(e["detector_id"], e["mode"], e["evidence"]["onset_h"]) for e in r.json()["episodes"]]

    assert onsets() == [
        ("flatline", "shadow", 4), ("stuck_tolerant", "alert", 3),
        ("stuck_tolerant", "shadow", 2), ("stuck_tolerant", "shadow", 1),
    ]
    assert onsets(mode="alert") == [("stuck_tolerant", "alert", 3)]
    assert onsets(detector_id="flatline") == [("flatline", "shadow", 4)]
    assert onsets(detector_id="stuck_tolerant", mode="shadow") == [
        ("stuck_tolerant", "shadow", 2), ("stuck_tolerant", "shadow", 1),
    ]
    assert onsets(since=(T0 + 2 * H).isoformat()) == [
        ("flatline", "shadow", 4), ("stuck_tolerant", "alert", 3), ("stuck_tolerant", "shadow", 2),
    ]
    r = client.get(_episodes_url(), params={"tenant_id": TENANT, "mode": "bogus"}, headers=KEY)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_episodes_newest_first_and_limit(session, client) -> None:
    await _episodes(session, "stuck_tolerant", "temp_a", [5, 1, 3, 2, 4], "shadow")
    await session.commit()
    r = client.get(_episodes_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant_id"] == TENANT and body["greenhouse_id"] == GH
    eps = body["episodes"]
    assert [e["evidence"]["onset_h"] for e in eps] == [5, 4, 3, 2, 1]
    assert set(eps[0]) == {
        "id", "detector_id", "binding_key", "channel", "channels", "mode", "onset_ts",
        "detected_ts", "end_ts", "is_ongoing", "evidence", "trigger", "anomaly_episode_id",
    }
    assert eps[0]["channel"] == "temp_a" and eps[0]["channels"] == ["temp_a"]
    assert eps[0]["trigger"] == "upload" and eps[0]["is_ongoing"] is False
    assert eps[0]["anomaly_episode_id"] is None and eps[0]["id"]
    assert _utc(eps[0]["onset_ts"]) == T0 + 5 * H
    r = client.get(_episodes_url(), params={"tenant_id": TENANT, "limit": 2}, headers=KEY)
    assert [e["evidence"]["onset_h"] for e in r.json()["episodes"]] == [5, 4]


@pytest.mark.parametrize("limit", [0, 1001])
def test_episodes_limit_out_of_range_is_422(client, limit) -> None:
    r = client.get(_episodes_url(), params={"tenant_id": TENANT, "limit": limit}, headers=KEY)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_alerting_enabled_reflects_config(session, client, monkeypatch) -> None:
    await _state(session, "stuck_tolerant", "temp_a")
    await _state(session, "flatline", "temp_a")
    await _state(session, "unregistered_kind", "temp_a")
    await session.commit()

    def flags() -> dict[str, bool]:
        r = client.get(_detectors_url(), params={"tenant_id": TENANT}, headers=KEY)
        assert r.status_code == 200
        return {d["detector_id"]: d["alerting_enabled"] for d in r.json()["detectors"]}

    monkeypatch.setattr(
        "src.config.SITE_DETECTOR_ALERTING_ENABLED",
        {"stuck_tolerant": False, "flatline": True},
    )
    assert flags() == {"flatline": True, "stuck_tolerant": False, "unregistered_kind": False}
    monkeypatch.setattr(
        "src.config.SITE_DETECTOR_ALERTING_ENABLED",
        {"stuck_tolerant": True, "flatline": False},
    )
    assert flags() == {"flatline": False, "stuck_tolerant": True, "unregistered_kind": False}
