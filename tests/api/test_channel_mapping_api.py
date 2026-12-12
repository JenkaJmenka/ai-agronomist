"""F2 channel-mapping API: runs, run list and proposal decisions (ADR-041 §5.1, §5.6, §6)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any, AsyncIterator, Generator
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.db.models import (
    Base,
    ChannelMappingProposal,
    ChannelMappingRun,
    LlmDailyUsage,
    SiteChannel,
    SiteChannelEvent,
)
from src.api.services import channel_mapping_service as service
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import ChannelStats, MappingChannel, MappingEvidencePack
from src.db.session import get_db
from src.mq.schemas import LlmMapMessage
from src.mq.topology import LLM_MAP_QUEUE

TENANT = "tenant_x"
OTHER = "other_tenant"
GH = "gh_x"
GH2 = "gh_y"
KEY = {"X-API-Key": "secret-x"}
OTHER_KEY = {"X-API-Key": "secret-other"}
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
SERVICE = "src.api.services.channel_mapping_service"
ROUTES = "src.api.routes.channel_mapping"
GOOD_METRICS = {
    "finite_count": 200, "span_hours": 48.0, "distinct_values": 37, "row_count": 200,
    "min": 41.0, "max": 88.0, "mean": 66.0,
}


def _channel(
    key: str,
    *,
    tenant: str = TENANT,
    greenhouse: str = GH,
    role: str = "unclassified",
    quantity: str | None = None,
    unit: str | None = None,
    status: str = "unclassified",
) -> SiteChannel:
    return SiteChannel(
        tenant_id=tenant, greenhouse_id=greenhouse, channel_key=key, role=role, quantity=quantity,
        unit=unit, declared_by="adapter", status=status, metrics=dict(GOOD_METRICS), updated_at=T0,
    )


def _run(
    run_id: str,
    *,
    tenant: str = TENANT,
    greenhouse: str = GH,
    status: str = "done",
    created_at: dt.datetime = T0,
    **kw: Any,
) -> ChannelMappingRun:
    return ChannelMappingRun(
        id=run_id, tenant_id=tenant, greenhouse_id=greenhouse, status=status, requested_by="op-1",
        channel_keys=kw.pop("channel_keys", []), created_at=created_at, updated_at=created_at, **kw,
    )


def _proposal(
    run_id: str,
    key: str,
    *,
    tenant: str = TENANT,
    greenhouse: str = GH,
    status: str = "proposed",
    role: str | None = "indoor_sensor",
    quantity: str | None = "relative_humidity",
    unit: str | None = "%",
    created_at: dt.datetime = T0,
) -> ChannelMappingProposal:
    if status == "unknown":
        role = quantity = unit = None
    return ChannelMappingProposal(
        run_id=run_id, tenant_id=tenant, greenhouse_id=greenhouse, channel_key=key, status=status,
        role=role, quantity=quantity, unit=unit, location=None,
        confidence=None if status == "unknown" else "medium",
        evidence_refs=["ev1"], unknown_reason="cannot tell" if status == "unknown" else None,
        created_at=created_at, updated_at=created_at,
    )


@pytest_asyncio.fixture
async def factory(tmp_path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # A file database: a second session sees only committed rows (publish-after-commit check).
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cm.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def session(factory) -> AsyncIterator[AsyncSession]:
    async with factory() as s:
        yield s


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


def _set_llm(monkeypatch, *, enabled: bool = True, f2: bool = True) -> None:
    for name in ("LLM_DAILY_CALLS_PER_TENANT", "LLM_MAX_SERIES_LEN", "LLM_PENDING_MAX_AGE_SECONDS",
                 "LLM_PUBLISH_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_ENABLED", "1" if enabled else "0")
    monkeypatch.setenv("LLM_F2_ENABLED", "1" if f2 else "0")


@pytest.fixture
def llm_on(client, monkeypatch) -> None:
    """Both switches on, set after the app started (no reaper task in the test)."""
    _set_llm(monkeypatch)


@pytest.fixture
def published(monkeypatch, factory) -> list[dict[str, Any]]:
    """Fake publish_json; records what was published and whether the run was committed then."""
    calls: list[dict[str, Any]] = []

    async def fake(routing_key, payload, *, attempt=0):
        async with factory() as other:
            row = (
                await other.execute(select(ChannelMappingRun).where(ChannelMappingRun.id == payload.run_id))
            ).scalar_one_or_none()
        calls.append({
            "routing_key": routing_key, "payload": payload,
            "committed_status": None if row is None else row.status,
        })

    monkeypatch.setattr(f"{SERVICE}.publish_json", fake)
    return calls


@pytest.fixture(autouse=True)
def rerun_mock(monkeypatch) -> MagicMock:
    mock = MagicMock(name="rerun_site_detectors_after_declaration")
    monkeypatch.setattr(f"{ROUTES}.rerun_site_detectors_after_declaration", mock)
    return mock


def _runs_url(gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/channel-mapping/runs"


def _prop_url(proposal_id: int, gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/channel-mapping/proposals/{proposal_id}"


def _post(client: TestClient, gh: str = GH, headers: dict = KEY, **body: Any):
    return client.post(_runs_url(gh), json={"tenant_id": TENANT, "operator_id": "op-7", **body}, headers=headers)


async def _all_runs(session: AsyncSession) -> list[ChannelMappingRun]:
    session.expire_all()
    return list((await session.execute(select(ChannelMappingRun).order_by(ChannelMappingRun.created_at))).scalars())


async def _get_run(session: AsyncSession, run_id: str) -> ChannelMappingRun:
    session.expire_all()
    return (await session.execute(select(ChannelMappingRun).where(ChannelMappingRun.id == run_id))).scalar_one()


async def _get_proposal(session: AsyncSession, pid: int) -> ChannelMappingProposal:
    session.expire_all()
    return (
        await session.execute(select(ChannelMappingProposal).where(ChannelMappingProposal.id == pid))
    ).scalar_one()


async def _get_channel(session: AsyncSession, key: str) -> SiteChannel:
    session.expire_all()
    return (
        await session.execute(
            select(SiteChannel).where(
                SiteChannel.tenant_id == TENANT, SiteChannel.greenhouse_id == GH, SiteChannel.channel_key == key
            )
        )
    ).scalar_one()


async def _events(session: AsyncSession) -> list[SiteChannelEvent]:
    return list((await session.execute(select(SiteChannelEvent).order_by(SiteChannelEvent.id))).scalars())


def _snapshot(row: SiteChannel) -> tuple:
    return (row.role, row.quantity, row.unit, row.location, row.declared_by, row.status,
            row.status_reason, row.operator_override)


# --------------------------------------------------------------------------- #
# POST /runs
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
@pytest.mark.parametrize(("enabled", "f2"), [(False, True), (True, False), (False, False)])
async def test_post_run_disabled_409(session, client, published, monkeypatch, enabled, f2) -> None:
    session.add(_channel("hum_probe"))
    await session.commit()
    _set_llm(monkeypatch, enabled=enabled, f2=f2)

    r = _post(client)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "f2_disabled"
    assert await _all_runs(session) == []
    assert published == []

    body = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY).json()
    assert body["enabled"] is False

    # Precondition: with both switches on, the same request succeeds.
    _set_llm(monkeypatch)
    assert _post(client).status_code == 202


@pytest.mark.asyncio
async def test_post_run_creates_pending_and_publishes_once(session, client, llm_on, published) -> None:
    session.add_all([
        _channel("zeta_probe"),
        _channel("hum_probe"),
        _channel("waiting_probe"),  # its newest proposal is undecided: skipped
        _channel("air_temp", role="indoor_sensor", quantity="air_temperature", unit="°C", status="measured"),
        _channel("foreign_probe", tenant=OTHER),
    ])
    session.add(_run("old-run"))
    await session.flush()
    session.add(_proposal("old-run", "waiting_probe"))
    await session.commit()

    r = _post(client)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "pending"
    assert body["channel_keys"] == ["hum_probe", "zeta_probe"]
    assert body["requested_by"] == "op-7"
    assert body["proposals"] == []
    assert "evidence" not in body and "raw_output" not in body

    assert len(published) == 1
    call = published[0]
    assert call["routing_key"] == LLM_MAP_QUEUE
    assert isinstance(call["payload"], LlmMapMessage)
    assert (call["payload"].run_id, call["payload"].tenant_id, call["payload"].greenhouse_id) == (
        body["id"], TENANT, GH)
    assert call["committed_status"] == "pending"  # committed before the publish

    run = await _get_run(session, body["id"])
    assert (run.tenant_id, run.greenhouse_id, run.status, run.requested_by) == (TENANT, GH, "pending", "op-7")
    assert run.channel_keys == ["hum_probe", "zeta_probe"]
    assert len(run.id) == 32 and int(run.id, 16) >= 0


@pytest.mark.asyncio
async def test_post_run_in_progress_409_and_stale_pending_recovered(session, client, llm_on, published) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    session.add(_channel("hum_probe"))
    session.add(_run("young", status="pending", created_at=now - dt.timedelta(minutes=5)))
    await session.commit()

    r = _post(client)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "run_in_progress"
    assert (await _get_run(session, "young")).status == "pending"
    assert published == []

    young = await _get_run(session, "young")
    young.created_at = now - dt.timedelta(hours=2)  # older than LLM_PENDING_MAX_AGE_SECONDS (3600)
    await session.commit()

    r = _post(client)
    assert r.status_code == 202, r.text
    stale = await _get_run(session, "young")
    assert (stale.status, stale.error) == ("failed", "stale_pending")
    assert (await _get_run(session, r.json()["id"])).status == "pending"
    assert len(published) == 1


@pytest.mark.asyncio
async def test_post_run_no_targets_and_invalid_target_422(session, client, llm_on, published) -> None:
    session.add(_channel("air_temp", role="indoor_sensor", quantity="air_temperature", unit="°C",
                         status="measured"))
    await session.commit()

    r = _post(client)
    assert r.status_code == 422, r.text
    assert r.json()["message"] == "no_targets"

    session.add(_channel("hum_probe"))
    await session.commit()
    r = _post(client, channel_keys=["hum_probe", "air_temp"])
    assert r.status_code == 422, r.text
    assert r.json()["message"] == "invalid_target:air_temp"
    r = _post(client, channel_keys=["no_such_key"])
    assert r.status_code == 422 and r.json()["message"] == "invalid_target:no_such_key"
    r = _post(client, channel_keys=[])
    assert r.status_code == 422 and r.json()["message"] == "no_targets"

    assert await _all_runs(session) == []
    assert published == []

    r = _post(client, channel_keys=["hum_probe"])
    assert r.status_code == 202, r.text
    assert r.json()["channel_keys"] == ["hum_probe"]


@pytest.mark.asyncio
async def test_post_run_daily_cap_429(session, client, llm_on, published, monkeypatch) -> None:
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "2")
    session.add(_channel("hum_probe"))
    session.add(LlmDailyUsage(tenant_id=TENANT, day=dt.datetime.now(dt.timezone.utc).date(), calls=2))
    await session.commit()

    r = _post(client)
    assert r.status_code == 429, r.text
    assert r.json()["message"] == "daily_cap"
    assert await _all_runs(session) == []
    assert published == []

    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "3")
    assert _post(client).status_code == 202


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["error", "timeout"])
async def test_publish_failure_503_and_run_failed(session, client, llm_on, monkeypatch, mode) -> None:
    monkeypatch.setenv("LLM_PUBLISH_TIMEOUT_SECONDS", "0.05")
    session.add(_channel("hum_probe"))
    await session.commit()

    async def broken(routing_key, payload, *, attempt=0):
        if mode == "error":
            raise ConnectionError("broker down")
        await asyncio.sleep(5)

    monkeypatch.setattr(f"{SERVICE}.publish_json", broken)
    r = _post(client)
    assert r.status_code == 503, r.text
    assert r.json()["message"] == "publish_failed"
    runs = await _all_runs(session)
    assert [(x.status, x.error) for x in runs] == [("failed", "publish_failed")]


@pytest.mark.asyncio
async def test_concurrent_post_runs_create_one_run(factory, llm_on, monkeypatch) -> None:
    # A double-click: two interleaved create_run calls for one greenhouse.
    async with factory() as s:
        s.add(_channel("hum_probe"))
        await s.commit()

    real_list = service.list_site_channels

    async def slow_list(db, **kw):
        await asyncio.sleep(0.05)  # yields between the pending check and the insert
        return await real_list(db, **kw)

    monkeypatch.setattr(f"{SERVICE}.list_site_channels", slow_list)
    settings = LlmSettings.from_env()

    async def attempt(operator: str):
        async with factory() as s:
            try:
                return await service.create_run(
                    s, tenant_id=TENANT, greenhouse_id=GH, operator_id=operator, channel_keys=None,
                    settings=settings,
                )
            except service.RunInProgress as exc:
                return exc

    results = await asyncio.gather(attempt("op-1"), attempt("op-2"))
    assert sorted(type(r).__name__ for r in results) == ["ChannelMappingRun", "RunInProgress"]
    async with factory() as s:
        runs = list((await s.execute(select(ChannelMappingRun))).scalars())
    assert [r.status for r in runs] == ["pending"]

    # Another greenhouse is not held up by that lock.
    async with factory() as s:
        s.add(_channel("hum_probe", greenhouse=GH2))
        await s.commit()
        other = await service.create_run(
            s, tenant_id=TENANT, greenhouse_id=GH2, operator_id="op-3", channel_keys=None, settings=settings,
        )
    assert other.status == "pending"


@pytest.mark.asyncio
async def test_open_proposal_keys_uses_the_newest_row_per_channel(session) -> None:
    session.add_all([_run("r1", created_at=T0), _run("r2", created_at=T0 + dt.timedelta(hours=1))])
    await session.flush()
    session.add_all([
        _proposal("r1", "old_proposed_new_rejected", created_at=T0),
        _proposal("r2", "old_proposed_new_rejected", status="rejected", created_at=T0 + dt.timedelta(hours=1)),
        _proposal("r1", "old_confirmed_new_proposed", status="confirmed", created_at=T0),
        _proposal("r2", "old_confirmed_new_proposed", created_at=T0 + dt.timedelta(hours=1)),
        _proposal("r1", "only_unknown", status="unknown", created_at=T0),
        _proposal("r1", "only_proposed", created_at=T0),
        _proposal("r1", "foreign_gh", greenhouse=GH2, created_at=T0),
        _proposal("r1", "foreign_tenant", tenant=OTHER, created_at=T0),
    ])
    # Same created_at: the higher id is the newer row.
    session.add(_proposal("r1", "tie", created_at=T0))
    await session.flush()
    session.add(_proposal("r2", "tie", status="superseded", created_at=T0))
    await session.commit()

    keys = await service._open_proposal_keys(session, tenant_id=TENANT, greenhouse_id=GH)
    assert keys == {"old_confirmed_new_proposed", "only_proposed"}


@pytest.mark.asyncio
async def test_overlong_fields_rejected_before_echo(session, client, llm_on, published) -> None:
    session.add(_channel("hum_probe"))
    await session.commit()
    long_key = "K" * 256

    r = _post(client, channel_keys=[long_key])
    assert r.status_code == 422, r.text
    assert "invalid_target" not in r.text
    assert await _all_runs(session) == []
    assert _post(client, channel_keys=[""]).status_code == 422
    assert published == []


@pytest.mark.asyncio
async def test_get_runs_malformed_setting_warns_once_without_traceback(
    session, client, monkeypatch, caplog
) -> None:
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "not-a-number")
    monkeypatch.setattr(f"{ROUTES}._last_poll_warning", None)
    with caplog.at_level(logging.WARNING, logger=ROUTES):
        for _ in range(3):
            r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
            assert r.status_code == 200, r.text
            assert r.json()["enabled"] is False
    warnings = [x for x in caplog.records if x.name == ROUTES and x.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].exc_info is None

    # POST still logs the full traceback each time.
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=ROUTES):
        assert _post(client).status_code == 409
    posted = [x for x in caplog.records if x.name == ROUTES and x.levelno == logging.WARNING]
    assert len(posted) == 1 and posted[0].exc_info is not None


# --------------------------------------------------------------------------- #
# GET /runs
# --------------------------------------------------------------------------- #


async def _seed_runs(session: AsyncSession, n: int, prefix: str) -> None:
    for i in range(n):
        session.add(_run(f"{prefix}{i}", created_at=T0 + dt.timedelta(minutes=i)))
    await session.flush()
    for i in range(n):
        for k in range(8):
            session.add(_proposal(f"{prefix}{i}", f"ch_{k}"))
    await session.commit()


def _count_get_statements(session: AsyncSession, client: TestClient) -> tuple[int, dict[str, Any]]:
    statements: list[str] = []

    def _on_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    sync_engine = session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _on_execute)
    try:
        r = client.get(_runs_url(), params={"tenant_id": TENANT, "limit": 50}, headers=KEY)
    finally:
        event.remove(sync_engine, "before_cursor_execute", _on_execute)
    assert r.status_code == 200, r.text
    return len(statements), r.json()


@pytest.mark.asyncio
async def test_get_runs_statement_count_constant(session, client, llm_on) -> None:
    await _seed_runs(session, 1, "a")
    small, small_body = _count_get_statements(session, client)
    assert len(small_body["runs"]) == 1
    assert sum(len(x["proposals"]) for x in small_body["runs"]) == 8

    await _seed_runs(session, 4, "b")
    large, large_body = _count_get_statements(session, client)
    assert len(large_body["runs"]) == 5
    assert sum(len(x["proposals"]) for x in large_body["runs"]) == 40
    assert all(len(x["proposals"]) == 8 for x in large_body["runs"])

    # Every statement of the request is counted, auth and dependencies included.
    assert small == large
    assert large <= 3


@pytest.mark.asyncio
async def test_get_runs_hides_evidence_and_raw_output(session, client, llm_on) -> None:
    session.add_all([
        _run("r1", status="unknown", created_at=T0, evidence={"targets": ["EVIDENCE_MARK"]},
             evidence_hash="HASH_MARK_0001", raw_output="RAW_MARK", unknown_reason="ungrounded_output:schema"),
        _run("r2", created_at=T0 + dt.timedelta(minutes=1), evidence={"targets": ["EVIDENCE_MARK"]}),
        _run("r3", created_at=T0 + dt.timedelta(minutes=2)),
        _run("foreign", tenant=OTHER, created_at=T0 + dt.timedelta(minutes=3)),
        _run("other_gh", greenhouse=GH2, created_at=T0 + dt.timedelta(minutes=4)),
    ])
    await session.flush()
    session.add(_proposal("r2", "hum_probe"))
    await session.commit()

    r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"enabled", "pack_item_cap", "runs"}  # ADR-041 §5.6 as amended by ADR-057
    assert body["enabled"] is True
    assert [x["id"] for x in body["runs"]] == ["r3", "r2", "r1"]  # newest first, scoped
    assert [p["channel_key"] for p in body["runs"][1]["proposals"]] == ["hum_probe"]
    for run in body["runs"]:
        assert not {"evidence", "raw_output", "evidence_hash", "tenant_id", "greenhouse_id"} & set(run)
    for mark in ("EVIDENCE_MARK", "RAW_MARK", "HASH_MARK"):
        assert mark not in r.text
    assert body["runs"][2]["unknown_reason"] == "ungrounded_output:schema"
    # ADR-057 D2: malformed evidence (no item dicts) yields an empty map, no evidence a null one.
    assert body["runs"][2]["evidence_ref_keys"] == {}
    assert body["runs"][0]["evidence_ref_keys"] is None

    limited = client.get(_runs_url(), params={"tenant_id": TENANT, "limit": 2}, headers=KEY).json()
    assert [x["id"] for x in limited["runs"]] == ["r3", "r2"]
    assert client.get(_runs_url(), params={"tenant_id": TENANT, "limit": 51}, headers=KEY).status_code == 422


def _pack_channel(ref: str, key: str, *, vendor_field: str | None = None, mean: float = 50.0) -> MappingChannel:
    return MappingChannel(
        ref=ref, channel_key=key, vendor_field=vendor_field, status="unclassified", declared_by="adapter",
        stats=ChannelStats(span_hours=48.0, min=1.0, max=99.0, mean=mean),
    )


@pytest.mark.asyncio
async def test_get_runs_returns_evidence_ref_keys(session, client, llm_on) -> None:
    pack = MappingEvidencePack(
        targets=[
            _pack_channel("ev1", "t1_probe", vendor_field="VENDOR_MARK", mean=98765.4321),
            _pack_channel("ev2", "t2_probe"),
        ],
        context=[_pack_channel("ev3", "c1_temp"), _pack_channel("ev4", "c2_light")],
    ).model_dump(mode="json")
    # Precondition: the marks are in the stored pack, so their absence below means something.
    assert pack["targets"][0]["vendor_field"] == "VENDOR_MARK"
    assert pack["targets"][0]["stats"]["mean"] == 98765.4321
    session.add(_run("r1", evidence=pack, channel_keys=["t1_probe", "t2_probe"]))
    await session.commit()

    r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200, r.text
    keys = r.json()["runs"][0]["evidence_ref_keys"]
    expected = {"ev1": "t1_probe", "ev2": "t2_probe", "ev3": "c1_temp", "ev4": "c2_light"}
    assert keys == expected
    # Targets first, then context, as the pack was built.
    assert list(keys.items()) == list(expected.items())
    for mark in ("VENDOR_MARK", "98765.4321", "stats"):
        assert mark not in r.text, mark


@pytest.mark.asyncio
async def test_get_runs_returns_pack_item_cap(session, client, llm_on, monkeypatch) -> None:
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "5")
    r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["pack_item_cap"] == 5
    assert r.json()["enabled"] is True

    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "not_an_int")
    monkeypatch.setattr(f"{ROUTES}._last_poll_warning", None)
    r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "pack_item_cap" in body and body["pack_item_cap"] is None
    assert body["enabled"] is False


@pytest.mark.asyncio
async def test_get_runs_pack_item_cap_is_clamped_at_zero(session, client, llm_on, monkeypatch) -> None:
    # create_run slices targets with max(max_series_len, 0); the cap shown matches it.
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "-1")
    r = client.get(_runs_url(), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["pack_item_cap"] == 0


@pytest.mark.asyncio
async def test_post_run_returns_null_evidence_ref_keys(session, client, llm_on, published) -> None:
    session.add(_channel("hum_probe"))
    await session.commit()
    r = _post(client)
    assert r.status_code == 202, r.text
    body = r.json()
    assert "evidence_ref_keys" in body
    assert body["evidence_ref_keys"] is None


# --------------------------------------------------------------------------- #
# PUT /proposals/{id}
# --------------------------------------------------------------------------- #


async def _seed_decidable(session: AsyncSession) -> dict[str, int]:
    session.add_all([_channel("hum_probe"), _channel("mystery")])
    session.add_all([_run("run-a", created_at=T0), _run("run-b", created_at=T0 + dt.timedelta(hours=1))])
    await session.flush()
    rows = {
        "a_hum": _proposal("run-a", "hum_probe", created_at=T0),
        "b_hum": _proposal("run-b", "hum_probe", created_at=T0 + dt.timedelta(hours=1)),
        "b_mystery": _proposal("run-b", "mystery", created_at=T0 + dt.timedelta(hours=1)),
    }
    session.add_all(rows.values())
    await session.commit()
    return {name: row.id for name, row in rows.items()}


def _decide(client: TestClient, pid: int, decision: str = "confirm", gh: str = GH, headers: dict = KEY, **kw: Any):
    body = {"tenant_id": TENANT, "operator_id": "op-9", "decision": decision, **kw}
    return client.put(_prop_url(pid, gh), json=body, headers=headers)


@pytest.mark.asyncio
async def test_confirm_applies_descriptor_and_supersedes(session, client, rerun_mock) -> None:
    ids = await _seed_decidable(session)

    r = _decide(client, ids["b_hum"])
    assert r.status_code == 200, r.text
    item = r.json()
    assert (item["id"], item["status"], item["decided_by"]) == (ids["b_hum"], "confirmed", "op-9")
    assert item["decided_at"] is not None

    row = await _get_channel(session, "hum_probe")
    assert (row.role, row.quantity, row.unit, row.declared_by) == (
        "indoor_sensor", "relative_humidity", "%", "operator")
    assert row.operator_override["source"] == "f2_proposal"
    assert row.operator_override["proposal_id"] == ids["b_hum"]
    assert row.operator_override["operator_id"] == "op-9"
    assert row.operator_override["action"] == "declare"

    events = await _events(session)
    assert [(e.channel_key, e.trigger, e.reason) for e in events] == [
        ("hum_probe", "operator", "operator:declare")]

    assert (await _get_proposal(session, ids["b_hum"])).status == "confirmed"
    assert (await _get_proposal(session, ids["a_hum"])).status == "superseded"
    assert (await _get_proposal(session, ids["b_mystery"])).status == "proposed"  # other channel
    rerun_mock.assert_called_once_with(TENANT, GH)

    # A decided proposal cannot be decided again.
    again = _decide(client, ids["b_hum"])
    assert again.status_code == 409 and again.json()["message"] == "proposal_not_open"
    superseded = _decide(client, ids["a_hum"])
    assert superseded.status_code == 409


@pytest.mark.asyncio
async def test_confirm_with_edit_uses_operator_descriptor(session, client, rerun_mock) -> None:
    ids = await _seed_decidable(session)

    r = _decide(client, ids["b_hum"], role="indoor_sensor", quantity="air_temperature", unit="°C")
    assert r.status_code == 200, r.text
    row = await _get_channel(session, "hum_probe")
    assert (row.role, row.quantity, row.unit, row.declared_by) == (
        "indoor_sensor", "air_temperature", "°C", "operator")
    assert row.operator_override["source"] == "f2_proposal"
    assert row.operator_override["proposal_id"] == ids["b_hum"]
    assert (await _get_proposal(session, ids["b_hum"])).status == "confirmed"
    rerun_mock.assert_called_once_with(TENANT, GH)


@pytest.mark.asyncio
async def test_confirm_invalid_descriptor_422_changes_nothing(session, client, rerun_mock) -> None:
    ids = await _seed_decidable(session)
    before = _snapshot(await _get_channel(session, "hum_probe"))

    r = _decide(client, ids["b_hum"], role="indoor_sensor", quantity="air_temperature", unit="ppm")
    assert r.status_code == 422, r.text
    assert r.json()["message"].startswith("invalid_descriptor:")
    assert _snapshot(await _get_channel(session, "hum_probe")) == before
    assert (await _get_proposal(session, ids["b_hum"])).status == "proposed"
    assert (await _get_proposal(session, ids["a_hum"])).status == "proposed"
    assert await _events(session) == []
    rerun_mock.assert_not_called()


@pytest.mark.asyncio
async def test_confirm_unknown_needs_descriptor_409(session, client, rerun_mock) -> None:
    session.add(_channel("mystery"))
    session.add(_run("run-u"))
    await session.flush()
    unknown = _proposal("run-u", "mystery", status="unknown")
    session.add(unknown)
    await session.commit()
    uid = unknown.id
    before = _snapshot(await _get_channel(session, "mystery"))

    r = _decide(client, uid)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "needs_descriptor"
    assert _snapshot(await _get_channel(session, "mystery")) == before
    assert (await _get_proposal(session, uid)).status == "unknown"
    rerun_mock.assert_not_called()

    r = _decide(client, uid, role="indoor_sensor", quantity="co2", unit="ppm")
    assert r.status_code == 200, r.text
    row = await _get_channel(session, "mystery")
    assert (row.role, row.quantity, row.unit, row.declared_by) == ("indoor_sensor", "co2", "ppm", "operator")
    assert row.operator_override["source"] == "f2_proposal"
    assert (await _get_proposal(session, uid)).status == "confirmed"


@pytest.mark.asyncio
async def test_confirm_when_proposal_closed_meanwhile_409(session, client, rerun_mock, monkeypatch) -> None:
    # Another request confirmed a sibling (superseding this row) after this
    # one loaded it: the conditional status change matches nothing, and the
    # declaration is rolled back with it.
    ids = await _seed_decidable(session)
    before = _snapshot(await _get_channel(session, "hum_probe"))
    real_declare = service.declare_site_channel

    async def declare_after_concurrent_supersede(db, **kw):
        async with session.bind.connect() as conn:  # a separate connection, committed
            await conn.execute(
                ChannelMappingProposal.__table__.update()
                .where(ChannelMappingProposal.id == ids["a_hum"])
                .values(status="superseded")
            )
            await conn.commit()
        return await real_declare(db, **kw)

    monkeypatch.setattr(f"{SERVICE}.declare_site_channel", declare_after_concurrent_supersede)
    r = _decide(client, ids["a_hum"])
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "proposal_not_open"
    assert (await _get_proposal(session, ids["a_hum"])).status == "superseded"
    assert (await _get_proposal(session, ids["b_hum"])).status == "proposed"
    assert _snapshot(await _get_channel(session, "hum_probe")) == before
    assert await _events(session) == []
    rerun_mock.assert_not_called()


@pytest.mark.asyncio
async def test_reject_when_proposal_closed_meanwhile_409(session, factory) -> None:
    ids = await _seed_decidable(session)
    # Loaded as open by this session, then confirmed by another one.
    stale = await _get_proposal(session, ids["b_hum"])
    assert stale.status == "proposed"
    async with factory() as other:
        await other.execute(
            ChannelMappingProposal.__table__.update()
            .where(ChannelMappingProposal.id == ids["b_hum"])
            .values(status="confirmed", decided_by="op-1")
        )
        await other.commit()

    with pytest.raises(service.ProposalNotOpen):
        await service._close_proposal(session, stale, status="rejected", operator_id="op-9",
                                      now=dt.datetime.now(dt.timezone.utc))
    await session.rollback()
    row = await _get_proposal(session, ids["b_hum"])
    assert (row.status, row.decided_by) == ("confirmed", "op-1")


@pytest.mark.asyncio
async def test_overlong_descriptor_rejected(session, client, rerun_mock) -> None:
    ids = await _seed_decidable(session)
    r = _decide(client, ids["b_hum"], role="r" * 33, quantity="co2", unit="ppm")
    assert r.status_code == 422, r.text
    assert (await _get_proposal(session, ids["b_hum"])).status == "proposed"
    rerun_mock.assert_not_called()


@pytest.mark.asyncio
async def test_reject_changes_nothing_else(session, client, rerun_mock) -> None:
    ids = await _seed_decidable(session)
    before = _snapshot(await _get_channel(session, "hum_probe"))

    r = _decide(client, ids["b_hum"], decision="reject")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["decided_by"]) == ("rejected", "op-9")

    assert (await _get_proposal(session, ids["b_hum"])).status == "rejected"
    assert (await _get_proposal(session, ids["a_hum"])).status == "proposed"
    assert (await _get_proposal(session, ids["b_mystery"])).status == "proposed"
    assert _snapshot(await _get_channel(session, "hum_probe")) == before
    assert await _events(session) == []
    rerun_mock.assert_not_called()


@pytest.mark.asyncio
async def test_foreign_tenant_proposal_404(session, client, rerun_mock) -> None:
    session.add(_channel("hum_probe", tenant=OTHER))
    session.add(_channel("hum_probe", greenhouse=GH2))
    session.add_all([_run("run-o", tenant=OTHER), _run("run-g2", greenhouse=GH2)])
    await session.flush()
    foreign = _proposal("run-o", "hum_probe", tenant=OTHER)
    other_gh = _proposal("run-g2", "hum_probe", greenhouse=GH2)
    session.add_all([foreign, other_gh])
    await session.commit()
    foreign_id, other_gh_id = foreign.id, other_gh.id

    r = _decide(client, foreign_id)
    assert r.status_code == 404, r.text
    r = _decide(client, other_gh_id, gh=GH)  # right tenant, wrong greenhouse
    assert r.status_code == 404, r.text
    r = _decide(client, 999_999)
    assert r.status_code == 404
    assert (await _get_proposal(session, foreign_id)).status == "proposed"
    assert (await _get_proposal(session, other_gh_id)).status == "proposed"
    rerun_mock.assert_not_called()

    # Precondition: the same proposal is decidable in its own greenhouse.
    assert _decide(client, other_gh_id, gh=GH2, decision="reject").status_code == 200


@pytest.mark.asyncio
async def test_tenant_enforced(session, client, llm_on, published) -> None:
    ids = await _seed_decidable(session)

    # The caller's key is for TENANT; every route refuses a body/query naming OTHER.
    r = client.post(_runs_url(), json={"tenant_id": OTHER, "operator_id": "op"}, headers=KEY)
    assert r.status_code == 403, r.text
    r = client.get(_runs_url(), params={"tenant_id": OTHER}, headers=KEY)
    assert r.status_code == 403, r.text
    r = client.put(_prop_url(ids["b_hum"]), json={"tenant_id": OTHER, "operator_id": "op", "decision": "reject"},
                   headers=KEY)
    assert r.status_code == 403, r.text
    # No key at all.
    assert client.get(_runs_url(), params={"tenant_id": TENANT}).status_code == 401
    # A foreign key on our data.
    assert _decide(client, ids["b_hum"], decision="reject", headers=OTHER_KEY).status_code == 403

    assert published == []
    assert await _all_runs(session) != []  # the seeded runs only
    assert {r.id for r in await _all_runs(session)} == {"run-a", "run-b"}
    assert (await _get_proposal(session, ids["b_hum"])).status == "proposed"
