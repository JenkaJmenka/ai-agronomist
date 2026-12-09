"""GET /api/greenhouses/{id}/channels and /channels/events (ADR-026 §6)."""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.db.models import Base, SiteChannel, SiteChannelEvent
from src.db.session import get_db

TENANT = "tenant_x"
GH = "gh_x"
KEY = {"X-API-Key": "secret-x"}
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)


def _channel(key: str, status: str = "measured") -> SiteChannel:
    return SiteChannel(
        tenant_id=TENANT, greenhouse_id=GH, channel_key=key, role="indoor_sensor",
        quantity="temperature", unit="C", declared_by="adapter", status=status,
        metrics={"row_count": 3},
    )


def _event(key: str, minutes: int, new: str) -> SiteChannelEvent:
    return SiteChannelEvent(
        tenant_id=TENANT, greenhouse_id=GH, channel_key=key, old_status=None,
        new_status=new, reason=None, trigger="upload",
        occurred_at=T0 + dt.timedelta(minutes=minutes),
    )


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
    register_test_api_key(TENANT, "secret-x")
    register_test_api_key("other_tenant", "secret-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _channels_url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/channels"


def _events_url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/channels/events"


@pytest.mark.asyncio
async def test_channels_listed_in_key_order_without_ids(session, client) -> None:
    session.add_all([_channel("temp_b"), _channel("co2_a"), _channel("hum_c")])
    await session.commit()
    r = client.get(_channels_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant_id"] == TENANT and body["greenhouse_id"] == GH
    assert [c["channel_key"] for c in body["channels"]] == ["co2_a", "hum_c", "temp_b"]
    for item in body["channels"]:
        assert "tenant_id" not in item and "greenhouse_id" not in item
        assert item["status"] == "measured" and item["metrics"] == {"row_count": 3}
        assert item["updated_at"]


def test_unknown_greenhouse_gives_empty_list(client) -> None:
    r = client.get(_channels_url("nope"), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    assert r.json() == {"tenant_id": TENANT, "greenhouse_id": "nope", "channels": []}


@pytest.mark.asyncio
async def test_events_newest_first_and_filtered_by_channel(session, client) -> None:
    session.add_all([_channel("a"), _channel("b")])
    await session.flush()
    session.add_all([_event("a", 1, "calibrating"), _event("b", 2, "measured"),
                     _event("a", 3, "measured")])
    await session.commit()
    r = client.get(_events_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    events = r.json()["events"]
    assert [(e["channel_key"], e["new_status"]) for e in events] == [
        ("a", "measured"), ("b", "measured"), ("a", "calibrating")
    ]
    assert "tenant_id" not in events[0] and "greenhouse_id" not in events[0]
    r = client.get(_events_url(), params={"tenant_id": TENANT, "channel_key": "a"}, headers=KEY)
    assert [e["new_status"] for e in r.json()["events"]] == ["measured", "calibrating"]
    r = client.get(_events_url(), params={"tenant_id": TENANT, "limit": 1}, headers=KEY)
    assert len(r.json()["events"]) == 1


@pytest.mark.parametrize("limit", [0, 1001])
def test_events_limit_bounds(client, limit) -> None:
    r = client.get(_events_url(), params={"tenant_id": TENANT, "limit": limit}, headers=KEY)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_enforces_tenant(session, client) -> None:
    session.add(_channel("a"))
    await session.commit()
    other = {"X-API-Key": "secret-other"}
    reference = client.get(
        "/api/anomalies/episodes",
        params={"tenant_id": TENANT, "greenhouse_id": GH,
                "start": T0.isoformat(), "end": (T0 + dt.timedelta(hours=1)).isoformat()},
        headers=other,
    )
    assert reference.status_code in (401, 403)
    for url in (_channels_url(), _events_url()):
        r = client.get(url, params={"tenant_id": TENANT}, headers=other)
        assert r.status_code == reference.status_code
        assert '"a"' not in r.text


@pytest.mark.asyncio
async def test_not_cached(session, client) -> None:
    session.add(_channel("a"))
    await session.commit()
    first = client.get(_channels_url(), params={"tenant_id": TENANT}, headers=KEY).json()
    assert [c["channel_key"] for c in first["channels"]] == ["a"]
    session.add(_channel("b"))
    await session.commit()
    second = client.get(_channels_url(), params={"tenant_id": TENANT}, headers=KEY).json()
    assert [c["channel_key"] for c in second["channels"]] == ["a", "b"]
