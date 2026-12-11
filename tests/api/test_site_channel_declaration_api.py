"""PUT /api/greenhouses/{id}/channels/declaration, GET /channels/vocabulary and the
site-detector re-run after an edit (ADR-041 §3.1, §3.2, §6)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
from typing import Any, AsyncIterator, Generator
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.background import BackgroundTasks

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import site_channel_declaration as decl
from src.api.services.site_inventory import refresh_site_inventory
from src.db.models import Base, RawReading, SiteChannel, SiteChannelEvent
from src.db.session import get_db
from src.vendors.channel_roles import ROLES
from src.vendors.channel_vocabulary import QUANTITIES

TENANT = "tenant_x"
OTHER = "other_tenant"
GH = "gh_x"
KEY = {"X-API-Key": "secret-x"}
OTHER_KEY = {"X-API-Key": "secret-other"}
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
ROUTES = "src.api.routes.site_channels"

GOOD_METRICS = {"finite_count": 200, "span_hours": 48.0, "distinct_values": 37, "row_count": 200}


def _channel(
    key: str,
    *,
    tenant: str = TENANT,
    role: str = "indoor_sensor",
    quantity: str | None = "relative_humidity",
    unit: str | None = "%",
    location: str | None = None,
    status: str = "measured",
    metrics: dict[str, Any] | None = None,
) -> SiteChannel:
    return SiteChannel(
        tenant_id=tenant, greenhouse_id=GH, channel_key=key, role=role,
        quantity=quantity, unit=unit, location=location, declared_by="adapter",
        status=status, metrics=dict(GOOD_METRICS if metrics is None else metrics),
        updated_at=T0,
    )


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session(engine) -> AsyncIterator[AsyncSession]:
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s


@pytest.fixture(autouse=True)
def _inventory_enabled(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


@pytest.fixture(autouse=True)
def rerun_mock(monkeypatch) -> MagicMock:
    """No real detector re-run from the routes; tests can inspect the calls."""
    mock = MagicMock(name="rerun_site_detectors_after_declaration")
    monkeypatch.setattr(f"{ROUTES}.rerun_site_detectors_after_declaration", mock)
    return mock


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-x")
    register_test_api_key(OTHER, "secret-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/channels/declaration"


def _body(key: str, action: str = "declare", **kw: Any) -> dict[str, Any]:
    return {"tenant_id": TENANT, "channel_key": key, "operator_id": "op-7", "action": action, **kw}


async def _row(session: AsyncSession, key: str, tenant: str = TENANT) -> SiteChannel:
    session.expire_all()
    return (
        await session.execute(
            select(SiteChannel).where(
                SiteChannel.tenant_id == tenant,
                SiteChannel.greenhouse_id == GH,
                SiteChannel.channel_key == key,
            )
        )
    ).scalar_one()


async def _events(session: AsyncSession, key: str | None = None) -> list[SiteChannelEvent]:
    stmt = select(SiteChannelEvent).order_by(SiteChannelEvent.id)
    if key is not None:
        stmt = stmt.where(SiteChannelEvent.channel_key == key)
    return list((await session.execute(stmt)).scalars().all())


def _snapshot(row: SiteChannel) -> tuple:
    return (row.role, row.quantity, row.unit, row.location, row.declared_by,
            row.status, row.status_reason, row.operator_override)


# --------------------------------------------------------------------------- #
# declare
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_declare_sets_operator_descriptor_and_override(session, client) -> None:
    session.add(_channel("humidity"))
    await session.commit()
    body = _body(
        "humidity", role="exogenous_weather", quantity="relative_humidity", unit="%",
        location="meteo", proposal_id=55,  # the HTTP route must ignore it
    )
    r = client.put(_url(), json=body, headers=KEY)
    assert r.status_code == 200, r.text
    item = r.json()
    assert (item["role"], item["quantity"], item["unit"], item["location"]) == (
        "exogenous_weather", "relative_humidity", "%", "meteo"
    )
    assert item["declared_by"] == "operator"
    assert "tenant_id" not in item

    row = await _row(session, "humidity")
    assert (row.role, row.quantity, row.unit, row.location, row.declared_by) == (
        "exogenous_weather", "relative_humidity", "%", "meteo", "operator"
    )
    override = row.operator_override
    assert override["action"] == "declare"
    assert override["source"] == "manual"
    assert override["proposal_id"] is None
    assert override["operator_id"] == "op-7"
    at = dt.datetime.fromisoformat(override["at"])
    assert at.tzinfo is not None and abs(dt.datetime.now(dt.timezone.utc) - at) < dt.timedelta(minutes=5)
    assert override["previous"] == {
        "role": "indoor_sensor", "quantity": "relative_humidity", "unit": "%",
        "location": None, "declared_by": "adapter",
    }
    assert item["operator_override"] == override
    assert row.updated_at.replace(tzinfo=dt.timezone.utc) > T0


@pytest.mark.asyncio
async def test_declare_reclassifies_from_stored_metrics(session, client) -> None:
    session.add_all([
        _channel("mystery", role="unclassified", quantity=None, unit=None,
                 status="unclassified", metrics=GOOD_METRICS),
        _channel("flat", role="unclassified", quantity=None, unit=None,
                 status="unclassified", metrics={**GOOD_METRICS, "distinct_values": 1}),
    ])
    await session.commit()

    r = client.put(_url(), json=_body("mystery", role="indoor_sensor",
                                      quantity="air_temperature", unit="°C"), headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "measured"
    row = await _row(session, "mystery")
    assert row.status == "measured"
    events = await _events(session, "mystery")
    assert [(e.old_status, e.new_status, e.trigger, e.reason) for e in events] == [
        ("unclassified", "measured", "operator", "operator:declare")
    ]

    r = client.put(_url(), json=_body("flat", role="indoor_sensor",
                                      quantity="air_temperature", unit="°C"), headers=KEY)
    assert r.status_code == 200, r.text
    assert (await _row(session, "flat")).status == "placeholder"
    flat_events = await _events(session, "flat")
    assert [(e.new_status, e.trigger) for e in flat_events] == [("placeholder", "operator")]


@pytest.mark.parametrize(
    ("fields", "rule"),
    [
        ({"role": "not_a_role", "quantity": "air_temperature"}, "role"),
        ({"role": "indoor_sensor", "quantity": None}, "quantity_required"),
        ({"role": "indoor_sensor", "quantity": "air_temperature", "unit": "°C",
          "location": "room 1"}, "location"),
    ],
)
@pytest.mark.asyncio
async def test_declare_invalid_descriptor_422(session, client, fields, rule) -> None:
    session.add(_channel("humidity"))
    await session.commit()
    before = _snapshot(await _row(session, "humidity"))
    r = client.put(_url(), json=_body("humidity", **fields), headers=KEY)
    assert r.status_code == 422
    assert r.json()["message"] == f"invalid_descriptor:{rule}"
    assert _snapshot(await _row(session, "humidity")) == before
    assert await _events(session) == []


@pytest.mark.asyncio
async def test_unknown_and_foreign_channel_404(session, client) -> None:
    session.add_all([_channel("humidity"), _channel("foreign", tenant=OTHER)])
    await session.commit()
    before = _snapshot(await _row(session, "foreign", tenant=OTHER))
    declare = {"role": "indoor_sensor", "quantity": "air_temperature", "unit": "°C"}

    r = client.put(_url(), json=_body("no_such_key", **declare), headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Channel not found"

    r = client.put(_url(), json=_body("foreign", **declare), headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Channel not found"
    assert _snapshot(await _row(session, "foreign", tenant=OTHER)) == before
    assert await _events(session) == []


@pytest.mark.asyncio
async def test_reset_returns_to_interim_descriptor(session, client) -> None:
    session.add(_channel("humidity"))
    await session.commit()
    r = client.put(_url(), json=_body("humidity", role="exogenous_weather",
                                      quantity="relative_humidity", location="meteo"), headers=KEY)
    assert r.status_code == 200, r.text
    assert (await _row(session, "humidity")).declared_by == "operator"

    declared = dict((await _row(session, "humidity")).operator_override)

    # Another operator resets: ADR-041 §3.2, the override keeps its last
    # value (the declarer's source, proposal_id, operator_id, at) with only
    # action='reset' and the new previous.
    r = client.put(_url(), json={**_body("humidity", "reset"), "operator_id": "op-9"},
                   headers=KEY)
    assert r.status_code == 200, r.text
    row = await _row(session, "humidity")
    assert (row.role, row.quantity, row.unit, row.location, row.declared_by) == (
        "indoor_sensor", "relative_humidity", "%", None, "adapter"
    )
    assert row.operator_override == {
        **declared,
        "action": "reset",
        "previous": {
            "role": "exogenous_weather", "quantity": "relative_humidity", "unit": None,
            "location": "meteo", "declared_by": "operator",
        },
    }
    assert row.operator_override["operator_id"] == "op-7"
    assert row.operator_override["at"] == declared["at"]


@pytest.mark.asyncio
async def test_reset_reclassifies_from_stored_metrics(session, client) -> None:
    # Stored as unclassified; the interim descriptor of 'humidity' is a
    # measured quantity, so the reset re-classifies it from the stored metrics.
    session.add(_channel("humidity", role="unclassified", quantity=None, unit=None,
                         status="unclassified", metrics=GOOD_METRICS))
    await session.commit()
    r = client.put(_url(), json=_body("humidity", "reset"), headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "measured"
    events = await _events(session, "humidity")
    assert [(e.old_status, e.new_status, e.trigger, e.reason) for e in events] == [
        ("unclassified", "measured", "operator", "operator:reset")
    ]


@pytest.mark.asyncio
async def test_direct_call_records_f2_proposal(session) -> None:
    # The F2 confirm path (F2-7) calls the service directly with its proposal.
    session.add(_channel("humidity"))
    await session.commit()
    row = await decl.declare_site_channel(
        session, tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity",
        operator_id="op-3", action="declare", role="indoor_sensor",
        quantity="relative_humidity", unit="%", location="compartment:1",
        source="f2_proposal", proposal_id=12,
    )
    await session.commit()
    assert row.location == "compartment:1"
    override = (await _row(session, "humidity")).operator_override
    assert (override["source"], override["proposal_id"], override["operator_id"]) == (
        "f2_proposal", 12, "op-3"
    )

    # A reset as the HTTP route calls it keeps the F2 proposal's provenance.
    await decl.declare_site_channel(
        session, tenant_id=TENANT, greenhouse_id=GH, channel_key="humidity",
        operator_id="op-9", action="reset", source="manual", proposal_id=None,
    )
    await session.commit()
    override = (await _row(session, "humidity")).operator_override
    assert (override["action"], override["source"], override["proposal_id"],
            override["operator_id"]) == ("reset", "f2_proposal", 12, "op-3")
    assert override["previous"]["location"] == "compartment:1"


@pytest.mark.parametrize(
    ("status", "metrics"),
    [
        ("imputed", GOOD_METRICS),
        ("absent", {**GOOD_METRICS, "distinct_values": 1}),
    ],
)
@pytest.mark.asyncio
async def test_declare_keeps_imputed_and_absent(session, client, status, metrics) -> None:
    session.add(_channel("humidity", status=status, metrics=metrics))
    await session.commit()
    r = client.put(_url(), json=_body("humidity", role="indoor_sensor",
                                      quantity="air_temperature", unit="°C"), headers=KEY)
    assert r.status_code == 200, r.text
    row = await _row(session, "humidity")
    assert (row.quantity, row.declared_by) == ("air_temperature", "operator")
    assert row.status == status
    assert await _events(session) == []


@pytest.mark.asyncio
async def test_confirm_absent_only_for_suspect(session, client) -> None:
    session.add_all([_channel("humidity", status="measured"),
                     _channel("temperature", status="suspect")])
    await session.commit()
    before = _snapshot(await _row(session, "humidity"))
    suspect_override = (await _row(session, "temperature")).operator_override

    r = client.put(_url(), json=_body("humidity", "confirm_absent"), headers=KEY)
    assert r.status_code == 409
    assert r.json()["message"] == "channel_not_suspect"
    assert _snapshot(await _row(session, "humidity")) == before
    assert await _events(session) == []

    r = client.put(_url(), json=_body("temperature", "confirm_absent"), headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "absent"
    assert (await _row(session, "temperature")).status == "absent"
    events = await _events(session)
    assert [(e.channel_key, e.old_status, e.new_status, e.trigger, e.reason) for e in events] == [
        ("temperature", "suspect", "absent", "operator", "operator:confirm_absent")
    ]
    # confirm_absent writes the event only; the descriptor's override is untouched.
    assert (await _row(session, "temperature")).operator_override == suspect_override


@pytest.mark.asyncio
async def test_refresh_keeps_operator_descriptor(session, client) -> None:
    session.add(_channel("humidity", metrics={}))
    session.add_all([
        RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=T0 + i * dt.timedelta(minutes=5),
                   source="csv", data={"humidity": 60 + 5 * math.sin(i / 7)})
        for i in range(400)
    ])
    await session.commit()
    declared = ("exogenous_weather", "relative_humidity", "%", "compartment:2", "operator")
    r = client.put(_url(), json=_body("humidity", role=declared[0], quantity=declared[1],
                                      unit=declared[2], location=declared[3]), headers=KEY)
    assert r.status_code == 200, r.text

    await refresh_site_inventory(
        session, tenant_id=TENANT, greenhouse_id=GH, span_start=T0,
        span_end=T0 + 400 * dt.timedelta(minutes=5), trigger="upload",
    )
    await session.commit()
    row = await _row(session, "humidity")
    # The refresh ran over the rows (fresh metrics), and kept the descriptor.
    assert row.metrics["finite_count"] == 400
    assert (row.role, row.quantity, row.unit, row.location, row.declared_by) == declared


@pytest.mark.asyncio
async def test_tenant_enforced(session, client) -> None:
    session.add(_channel("humidity"))
    await session.commit()
    before = _snapshot(await _row(session, "humidity"))
    reference = client.get(f"/api/greenhouses/{GH}/channels",
                           params={"tenant_id": TENANT}, headers=OTHER_KEY)
    assert reference.status_code in (401, 403)
    r = client.put(_url(), json=_body("humidity", role="indoor_sensor",
                                      quantity="air_temperature"), headers=OTHER_KEY)
    assert r.status_code == reference.status_code
    assert _snapshot(await _row(session, "humidity")) == before
    assert await _events(session) == []


# --------------------------------------------------------------------------- #
# vocabulary
# --------------------------------------------------------------------------- #


def _all_keys(obj: Any) -> set[str]:
    if isinstance(obj, dict):
        return set(obj).union(*(_all_keys(v) for v in obj.values())) if obj else set()
    if isinstance(obj, list):
        return set().union(*(_all_keys(v) for v in obj)) if obj else set()
    return set()


def test_vocabulary_endpoint(client) -> None:
    r = client.get(f"/api/greenhouses/{GH}/channels/vocabulary", headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["roles"] == list(ROLES)
    names = {q["quantity"] for q in body["quantities"]}
    assert set(QUANTITIES) <= names
    for q in body["quantities"]:
        assert q["roles"], q
        assert set(q["roles"]) <= set(ROLES)
    assert body["location_pattern"]
    assert not [k for k in _all_keys(body) if "range" in k.lower()]
    assert client.get(f"/api/greenhouses/{GH}/channels/vocabulary").status_code == 401


# --------------------------------------------------------------------------- #
# background re-run
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_write_schedules_rerun_once(session, client, rerun_mock, monkeypatch) -> None:
    # Record every scheduling of the re-run, including one a 4xx response drops.
    scheduled: list[tuple] = []
    original_add_task = BackgroundTasks.add_task

    def spy(self, func, *args, **kwargs):
        if func is rerun_mock:
            scheduled.append(args)
        return original_add_task(self, func, *args, **kwargs)

    monkeypatch.setattr(BackgroundTasks, "add_task", spy)
    session.add_all([_channel("humidity", status="measured")])
    await session.commit()
    declare = {"role": "indoor_sensor", "quantity": "relative_humidity", "unit": "%"}

    for body, status in (
        (_body("no_such_key", **declare), 404),
        (_body("humidity", "confirm_absent"), 409),
        (_body("humidity", role="indoor_sensor", quantity=None), 422),
    ):
        r = client.put(_url(), json=body, headers=KEY)
        assert r.status_code == status
    assert scheduled == []
    rerun_mock.assert_not_called()

    r = client.put(_url(), json=_body("humidity", **declare), headers=KEY)
    assert r.status_code == 200, r.text
    rerun_mock.assert_called_once_with(TENANT, GH)
    assert scheduled == [(TENANT, GH)]


@pytest.mark.asyncio
async def test_rerun_uses_newest_week(engine, session, caplog) -> None:
    newest_real = T0 + dt.timedelta(hours=3)
    session.add_all([
        RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=T0, source="csv", data={"a": 1}),
        RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=newest_real, source=None,
                   data={"a": 2}),
        RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=T0 + dt.timedelta(hours=9),
                   source="synthetic:spike", data={"a": 3}),
        RawReading(tenant_id=OTHER, greenhouse_id=GH, timestamp=T0 + dt.timedelta(hours=20),
                   source="csv", data={"a": 4}),
    ])
    await session.commit()
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    calls: list[dict[str, Any]] = []

    async def fake_runner(db, **kwargs):
        assert isinstance(db, AsyncSession)
        calls.append(kwargs)
        return 0

    await decl.rerun_site_detectors_after_declaration(
        TENANT, GH, session_factory=factory, runner=fake_runner
    )
    assert len(calls) == 1
    call = calls[0]
    assert call["tenant_id"] == TENANT and call["greenhouse_id"] == GH
    assert call["span_end"] == newest_real
    assert call["span_end"].tzinfo is not None
    assert call["span_start"] == newest_real - dt.timedelta(days=7)
    assert call["trigger"] == "timer"
    assert call["calibrate"] is True

    calls.clear()
    await decl.rerun_site_detectors_after_declaration(
        TENANT, "gh_without_rows", session_factory=factory, runner=fake_runner
    )
    assert calls == []

    async def failing_runner(db, **kwargs):
        raise RuntimeError("detector exploded")

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=decl.__name__):
        await decl.rerun_site_detectors_after_declaration(
            TENANT, GH, session_factory=factory, runner=failing_runner
        )
    warnings = [r for r in caplog.records
                if r.name == decl.__name__ and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].exc_info is not None


@pytest.mark.asyncio
async def test_rerun_merges_edits_during_a_run(engine, session) -> None:
    session.add(RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=T0, source="csv",
                           data={"a": 1}))
    await session.commit()
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    release = asyncio.Event()
    started = asyncio.Event()
    calls: list[str] = []

    async def slow_runner(db, **kwargs):
        calls.append(kwargs["greenhouse_id"])
        started.set()
        await release.wait()
        return 0

    first = asyncio.create_task(decl.rerun_site_detectors_after_declaration(
        TENANT, GH, session_factory=factory, runner=slow_runner))
    await started.wait()
    # Three more edits while the first run is in progress: they return at once.
    for _ in range(3):
        await asyncio.wait_for(decl.rerun_site_detectors_after_declaration(
            TENANT, GH, session_factory=factory, runner=slow_runner), timeout=1)
    assert calls == [GH]
    release.set()
    await asyncio.wait_for(first, timeout=5)
    # One follow-up run for the three edits, then the scope is free again.
    assert calls == [GH, GH]
    assert decl._rerun_pending == {}
    await decl.rerun_site_detectors_after_declaration(
        TENANT, GH, session_factory=factory, runner=slow_runner)
    assert calls == [GH, GH, GH]
