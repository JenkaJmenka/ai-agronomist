"""Real upload -> unclassified channel -> F2 proposal -> confirm -> site detector re-run (ADR-041 §5, §6, §7).

Every test uploads a copy of the real fixture ``native_july_clearsky.csv`` (7 days at
5 minutes, the production Connext header) in which exactly one header is changed:
``Measured Screen 1 (%) [connext2:COMPARTMENT 1 SCREEN 1]`` -> ``Mystery Channel 7 (%)``.
Its cleaned key ``mystery_channel_7`` is unknown to the interim map, so the upload's
inventory declares it ``unclassified``; that is asserted on the stored row, the exact
input that reaches F2 (lessons.md: acceptance names the exact input).

The upload goes through the production runner ``run_cold_run_upload`` with
``persist_db`` and the mock detector, into one shared in-memory database per test
(the setup of ``test_connext_roles_f1_e2e.py`` / ``test_review_queue_upload_e2e.py``).
HTTP goes through ``TestClient`` on ``src.api.main.app`` with ``get_db`` overridden
and auth on. Only the broker publish is replaced (it captures the
``LlmMapMessage``); the test hands that message to the real ``handle_llm_map`` with
a real ``LlmGateway`` over a scripted fake provider that records the exact payload
the gateway sends. This file inserts no ``SiteChannel``, ``ChannelMappingRun`` or
``ChannelMappingProposal`` row.

The background re-run after a confirm (``rerun_site_detectors_after_declaration``)
binds ``session_factory`` and ``runner`` as keyword-only defaults at definition time,
so patching ``site_channel_declaration.run_site_detectors`` alone would never reach
it. The tests patch that module attribute (as the brief names it) and the function's
``__kwdefaults__`` with the same spy, which calls through to the real
``run_site_detectors`` on this test's database. The route itself is unpatched.
``_rerun_once`` swallows any runner exception and logs it at WARNING, so the
re-run test also asserts that no WARNING record came from that module: a real
runner that fails after the confirm turns the test red instead of passing silently.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import types
from collections.abc import AsyncIterator, Callable, Generator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import numpy as np
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import site_channel_declaration
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse, MappingEvidencePack
from src.api.services.llm.usage import calls_today, reserve_call
from src.api.services.orchestrator_registry import clear_orchestrator_cache
from src.api.services.site_detection_runner import (
    run_site_detectors as real_run_site_detectors,
)
from src.api.services.site_inventory import list_site_channels
from src.config import LATENT_DIM
from src.db.models import (
    Base,
    ChannelMappingProposal,
    ChannelMappingRun,
    RawReading,
    SiteChannel,
    SiteChannelEvent,
)
from src.db.session import get_db
from src.mq.schemas import LlmMapMessage
from src.mq.topology import LLM_MAP_QUEUE
from src.vendors.csv_adapter import CSVAdapter
from src.workers.llm_map_consumer import handle_llm_map

Script = Callable[[dict[str, Any]], dict[str, Any]]
SessionFactory = async_sessionmaker[AsyncSession]
Published = list[tuple[str, Any]]

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_july_clearsky.csv"
OLD_HEADER = "Measured Screen 1 (%) [connext2:COMPARTMENT 1 SCREEN 1]"
NEW_HEADER = "Mystery Channel 7 (%)"
KEY_7 = "mystery_channel_7"
# The fixture's own key for the renamed column; it must not appear after the rename.
SCREEN_KEY = "measured_screen_1"

# Ids of this file only; long and distinctive, so a substring check is meaningful.
TENANT = "tenant_f2e2e_63"
GH = "gh_f2e2e_east_8"
OPERATOR = "op_f2e2e_4"
API_KEY = "secret-f2e2e"
HEADERS = {"X-API-Key": API_KEY}
MAX_SERIES_LEN = 8  # pinned in env, so the pack does not depend on the host

RUNS_URL = f"/api/greenhouses/{GH}/channel-mapping/runs"
SERVICE = "src.api.services.channel_mapping_service"
DECLARATION_LOGGER = site_channel_declaration.logger.name

# What the scripted provider proposes for the target.
PROPOSED = {"role": "actuator_state", "quantity": "screen_position", "unit": "%", "location": None}
UNKNOWN_REASON = "The key is opaque and the statistics fit a screen and a vent equally."


def _prop_url(proposal_id: int) -> str:
    return f"/api/greenhouses/{GH}/channel-mapping/proposals/{proposal_id}"


def _utc(value: dt.datetime) -> dt.datetime:
    """SQLite returns naive datetimes for timezone-aware columns; read them as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _newest_csv_timestamp() -> dt.datetime:
    """The last data row's timestamp, read from the fixture text itself (not through the code under test)."""
    lines = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    stamps = [
        dt.datetime.strptime(ln.split(";", 1)[0] + " +0000", "%d.%m.%Y %H:%M %z") for ln in lines[1:]
    ]
    assert stamps
    return max(stamps)


def _mock_detector() -> MagicMock:
    """Constant sub-threshold LSTM score, so the upload's detection is model-independent.

    Local to this file (not imported from another test module) so the two files
    do not depend on each other's private helpers.
    """
    detector = MagicMock()
    detector.predict_batch_enriched.side_effect = lambda seqs: (
        np.full(len(seqs), 0.05, dtype=np.float32),
        np.zeros((len(seqs), LATENT_DIM), dtype=np.float32),
        np.zeros(len(seqs), dtype=np.float32),
    )
    return detector


def _frozen_dt_module(frozen: dt.datetime) -> types.SimpleNamespace:
    """A stand-in for the ``datetime`` module whose ``datetime.now`` returns ``frozen``.

    Everything else (``timedelta``, ``timezone``, ...) is the real module's.
    """

    class _FrozenDatetime(dt.datetime):
        @classmethod
        def now(cls, tz: dt.tzinfo | None = None) -> dt.datetime:  # type: ignore[override]
            return frozen if tz is None else frozen.astimezone(tz)

    attrs = {name: getattr(dt, name) for name in dir(dt) if not name.startswith("__")}
    attrs["datetime"] = _FrozenDatetime
    return types.SimpleNamespace(**attrs)


# --------------------------------------------------------------------------- #
# Fixtures


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    for name in (
        "LLM_ENABLED", "LLM_F2_ENABLED", "LLM_DAILY_CALLS_PER_TENANT", "LLM_PENDING_MAX_AGE_SECONDS",
        "LLM_PUBLISH_TIMEOUT_SECONDS", "LLM_MAX_RETRIES",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(MAX_SERIES_LEN))


@pytest.fixture
def csv_copy(tmp_path: Path) -> Path:
    """The fixture with exactly one header changed; asserted line by line."""
    original = FIXTURE.read_text(encoding="utf-8")
    assert original.count(OLD_HEADER) == 1
    modified = original.replace(OLD_HEADER, NEW_HEADER)
    path = tmp_path / "native_july_clearsky_mystery.csv"
    path.write_bytes(modified.encode("utf-8"))

    old_lines = FIXTURE.read_bytes().split(b"\n")
    new_lines = path.read_bytes().split(b"\n")
    assert len(old_lines) == len(new_lines)
    assert new_lines[1:] == old_lines[1:]
    assert new_lines[0] == old_lines[0].replace(OLD_HEADER.encode(), NEW_HEADER.encode())
    assert new_lines[0] != old_lines[0]
    return path


@pytest_asyncio.fixture
async def factory() -> AsyncIterator[SessionFactory]:
    """One shared in-memory DB for the upload(s), the HTTP requests, the consumer and the assertions."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> Published:
    """Captures every F2 publish; nothing reaches a broker."""
    calls: Published = []

    async def fake(routing_key: str, payload: Any, *, attempt: int = 0) -> None:
        calls.append((routing_key, payload))

    monkeypatch.setattr(f"{SERVICE}.publish_json", fake)
    return calls


@pytest.fixture(autouse=True)
def explain_published(monkeypatch: pytest.MonkeyPatch) -> Published:
    """F1 enqueue (upload, re-run) never reaches a broker either."""
    calls: Published = []

    async def fake(routing_key: str, payload: Any, *, attempt: int = 0) -> None:
        calls.append((routing_key, payload))

    monkeypatch.setattr("src.api.services.llm.explain_enqueue.publish_json", fake)
    return calls


@pytest.fixture(autouse=True)
def rerun_spy(monkeypatch: pytest.MonkeyPatch, factory: SessionFactory) -> list[dict[str, Any]]:
    """Spy on the site detector re-run; calls through to the real ``run_site_detectors``.

    Records the keyword arguments and the inventory the runner sees in its own session.
    """
    calls: list[dict[str, Any]] = []

    async def spy(db: AsyncSession, **kwargs: Any) -> Any:
        rows = await list_site_channels(db, tenant_id=kwargs["tenant_id"], greenhouse_id=kwargs["greenhouse_id"])
        calls.append({
            "kwargs": dict(kwargs),
            "channels": {
                r.channel_key: (r.role, r.quantity, r.unit, r.location, r.declared_by) for r in rows
            },
        })
        return await real_run_site_detectors(db, **kwargs)

    monkeypatch.setattr(site_channel_declaration, "run_site_detectors", spy)
    defaults = site_channel_declaration.rerun_site_detectors_after_declaration.__kwdefaults__
    assert defaults is not None and "runner" in defaults and "session_factory" in defaults
    monkeypatch.setitem(defaults, "runner", spy)
    monkeypatch.setitem(defaults, "session_factory", factory)
    return calls


@pytest.fixture
def client(factory: SessionFactory, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with factory() as s:
            yield s

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    clear_orchestrator_cache()
    register_test_api_key(TENANT, API_KEY)
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()
    clear_orchestrator_cache()


def _llm_on(monkeypatch: pytest.MonkeyPatch, *, f2: bool = True) -> None:
    """Set after the app started (no reaper task) and after the upload (no F1 enqueue)."""
    monkeypatch.setenv("LLM_ENABLED", "1")
    if f2:
        monkeypatch.setenv("LLM_F2_ENABLED", "1")
    else:
        monkeypatch.delenv("LLM_F2_ENABLED", raising=False)


class ScriptedProvider:
    """Fake LlmProvider: records each payload it receives, answers from a script.

    The script receives the decoded payload, so the answer names the target by the
    ref the pack really gave it, never by an assumed position.
    """

    name = "anthropic"

    def __init__(self, script: Script) -> None:
        self.script = script
        self.payloads: list[str] = []

    async def complete(self, req: LlmRequest) -> LlmResponse:
        assert req.payload_json is not None
        self.payloads.append(req.payload_json)
        answer = self.script(json.loads(req.payload_json))
        return LlmResponse(
            parsed=None, raw_text=json.dumps(answer), provider="anthropic", model="fake-f2-model",
            input_tokens=11, output_tokens=7, latency_ms=4, finish_reason="end_turn",
        )


def _target_ref(payload: dict[str, Any]) -> str:
    refs = [t["ref"] for t in payload["targets"] if t["channel_key"] == KEY_7]
    assert len(refs) == 1, payload["targets"]
    return refs[0]


def _proposing(payload: dict[str, Any]) -> dict[str, Any]:
    ref = _target_ref(payload)
    return {"proposals": [{
        "channel_ref": ref, "status": "proposed", **PROPOSED,
        "confidence": "medium", "supports": [ref], "unknown_reason": None,
    }]}


def _unknown(payload: dict[str, Any]) -> dict[str, Any]:
    return {"proposals": [{
        "channel_ref": _target_ref(payload), "status": "unknown",
        "role": None, "quantity": None, "unit": None, "location": None,
        "confidence": None, "supports": [], "unknown_reason": UNKNOWN_REASON,
    }]}


async def _upload(factory: SessionFactory, path: Path) -> None:
    """The production upload path."""
    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    async with factory() as db:
        response, _ = await run_cold_run_upload(
            tmp_path=str(path),
            adapter=adapter,
            detector=_mock_detector(),
            tenant_id=TENANT,
            greenhouse_id=GH,
            chunk_size=500,
            persist_db=db,
        )
        await db.commit()
    assert response.data_persisted is True


async def _channels(factory: SessionFactory) -> dict[str, SiteChannel]:
    async with factory() as db:
        rows = await list_site_channels(db, tenant_id=TENANT, greenhouse_id=GH)
    assert rows, "inventory is empty"
    return {c.channel_key: c for c in rows}


@pytest_asyncio.fixture
async def uploaded(factory: SessionFactory, csv_copy: Path) -> SessionFactory:
    await _upload(factory, csv_copy)
    ch = await _channels(factory)
    # Premise: the renamed column reached the inventory as unclassified, and the
    # fixture's own key for it is gone.
    assert KEY_7 in ch, sorted(ch)
    assert SCREEN_KEY not in ch, sorted(ch)
    row = ch[KEY_7]
    assert (row.status, row.role, row.declared_by) == ("unclassified", "unclassified", "adapter")
    assert (row.quantity, row.unit, row.location) == (None, None, None)
    return factory


def _post_run(client: TestClient) -> httpx.Response:
    return client.post(RUNS_URL, json={"tenant_id": TENANT, "operator_id": OPERATOR}, headers=HEADERS)


def _get_runs(client: TestClient) -> dict[str, Any]:
    r = client.get(RUNS_URL, params={"tenant_id": TENANT}, headers=HEADERS)
    assert r.status_code == 200, r.text
    return r.json()


async def _run_consumer(factory: SessionFactory, published: Published, provider: ScriptedProvider) -> None:
    """Hand the captured message to the real consumer with a real gateway."""
    assert len(published) == 1, published
    routing_key, msg = published[0]
    assert routing_key == LLM_MAP_QUEUE
    assert isinstance(msg, LlmMapMessage)
    assert (msg.tenant_id, msg.greenhouse_id) == (TENANT, GH)
    gateway = LlmGateway(LlmSettings.from_env(), provider=provider)
    async with factory() as db:
        await handle_llm_map(msg, db, gateway=gateway)
    assert len(provider.payloads) == 1


async def _proposal_flow(
    client: TestClient,
    factory: SessionFactory,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
    script: Script,
) -> tuple[dict[str, Any], ScriptedProvider]:
    """POST /runs -> consumer -> GET /runs; returns the newest run and the provider."""
    _llm_on(monkeypatch)
    r = _post_run(client)
    assert r.status_code == 202, r.text
    assert KEY_7 in r.json()["channel_keys"]
    assert r.json()["status"] == "pending"
    provider = ScriptedProvider(script)
    await _run_consumer(factory, published, provider)
    body = _get_runs(client)
    assert body["enabled"] is True
    assert len(body["runs"]) == 1
    run = body["runs"][0]
    assert run["id"] == published[0][1].run_id
    return run, provider


def _confirm(client: TestClient, proposal_id: int, **descriptor: Any) -> httpx.Response:
    return client.put(
        _prop_url(proposal_id),
        json={"tenant_id": TENANT, "operator_id": OPERATOR, "decision": "confirm", **descriptor},
        headers=HEADERS,
    )


async def _operator_events(factory: SessionFactory, key: str) -> list[SiteChannelEvent]:
    async with factory() as db:
        return list((await db.execute(
            select(SiteChannelEvent).where(
                SiteChannelEvent.tenant_id == TENANT,
                SiteChannelEvent.greenhouse_id == GH,
                SiteChannelEvent.channel_key == key,
                SiteChannelEvent.trigger == "operator",
            )
        )).scalars())


async def _confirmed(
    client: TestClient, factory: SessionFactory, published: Published, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    run, _ = await _proposal_flow(client, factory, published, monkeypatch, _proposing)
    [proposal] = run["proposals"]
    r = _confirm(client, proposal["id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed"
    return proposal


def _numeric_leaves(node: list[Any]) -> int:
    n = 0
    for x in node:
        if isinstance(x, list):
            n += _numeric_leaves(x)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            n += 1
    return n


def _walk(node: Any, keys: set[str], list_sizes: list[int]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            keys.add(k)
            _walk(v, keys, list_sizes)
    elif isinstance(node, list):
        list_sizes.append(_numeric_leaves(node))
        for v in node:
            _walk(v, keys, list_sizes)


# --------------------------------------------------------------------------- #
# Tests


@pytest.mark.asyncio
async def test_unclassified_channel_gets_proposal_and_confirm_declares_it(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _ = await _proposal_flow(client, uploaded, published, monkeypatch, _proposing)
    assert run["status"] == "done"
    assert (run["unknown_reason"], run["error"]) == (None, None)
    assert run["model"] == "fake-f2-model"
    assert len(run["proposals"]) == 1
    [proposal] = run["proposals"]
    assert proposal["channel_key"] == KEY_7
    assert proposal["status"] == "proposed"
    assert {k: proposal[k] for k in PROPOSED} == PROPOSED
    assert proposal["confidence"] == "medium"
    assert proposal["evidence_refs"]

    events_before = await _operator_events(uploaded, KEY_7)
    assert events_before == []

    r = _confirm(client, proposal["id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "confirmed"
    assert r.json()["decided_by"] == OPERATOR

    row = (await _channels(uploaded))[KEY_7]
    assert row.declared_by == "operator"
    assert (row.role, row.quantity, row.unit, row.location) == (
        PROPOSED["role"], PROPOSED["quantity"], PROPOSED["unit"], PROPOSED["location"],
    )
    override = row.operator_override
    assert isinstance(override, dict)
    assert override["source"] == "f2_proposal"
    assert override["proposal_id"] == proposal["id"]
    assert override["action"] == "declare"
    assert override["operator_id"] == OPERATOR
    assert override["previous"]["role"] == "unclassified"
    assert override["previous"]["declared_by"] == "adapter"

    events = await _operator_events(uploaded, KEY_7)
    assert len(events) == 1
    assert events[0].old_status == "unclassified"
    assert events[0].new_status == row.status
    assert row.status != "unclassified"  # the declaration re-classified it from the stored metrics
    assert events[0].reason == "operator:declare"  # ADR-041 §3.2

    after = _get_runs(client)["runs"][0]["proposals"]
    assert [(p["id"], p["status"]) for p in after] == [(proposal["id"], "confirmed")]


@pytest.mark.asyncio
async def test_get_runs_ref_keys_match_the_pack_sent(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-057 D2: GET /runs maps each ref of the pack the provider received to its channel."""
    run, provider = await _proposal_flow(client, uploaded, published, monkeypatch, _proposing)
    assert run["status"] == "done"
    payload = json.loads(provider.payloads[0])
    # Premise: the pack has targets and context, so the order below is tested.
    assert payload["targets"] and payload["context"]
    expected = {item["ref"]: item["channel_key"] for item in payload["targets"] + payload["context"]}

    keys = _get_runs(client)["runs"][0]["evidence_ref_keys"]
    assert keys == expected
    assert list(keys.items()) == list(expected.items())  # targets first, then context
    assert KEY_7 in keys.values()
    assert keys[_target_ref(payload)] == KEY_7


@pytest.mark.asyncio
async def test_confirm_reruns_site_detectors_with_new_binding(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
    rerun_spy: list[dict[str, Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The upload's own detector run goes through cold_run_upload, not this spy.
    assert rerun_spy == []
    caplog.set_level(logging.WARNING, logger=DECLARATION_LOGGER)
    await _confirmed(client, uploaded, published, monkeypatch)

    assert len(rerun_spy) == 1, rerun_spy
    # _rerun_once swallows a runner exception and logs it at WARNING: the real
    # run_site_detectors behind the spy must have completed without one.
    failures = [
        r for r in caplog.records if r.name == DECLARATION_LOGGER and r.levelno >= logging.WARNING
    ]
    assert failures == [], [r.getMessage() for r in failures]
    call = rerun_spy[0]
    kw = call["kwargs"]
    assert kw["trigger"] == "timer"
    assert (kw["tenant_id"], kw["greenhouse_id"]) == (TENANT, GH)

    newest = _newest_csv_timestamp()
    async with uploaded() as db:
        stored_newest = await db.scalar(
            select(func.max(RawReading.timestamp)).where(
                RawReading.tenant_id == TENANT, RawReading.greenhouse_id == GH,
            )
        )
    assert stored_newest is not None
    assert _utc(stored_newest) == newest
    assert _utc(kw["span_end"]) == newest
    assert _utc(kw["span_end"]) - _utc(kw["span_start"]) == site_channel_declaration.RERUN_WINDOW

    # The runner's own session sees the confirmed binding.
    assert call["channels"][KEY_7] == (
        PROPOSED["role"], PROPOSED["quantity"], PROPOSED["unit"], PROPOSED["location"], "operator",
    )


@pytest.mark.asyncio
async def test_payload_carries_no_identity_and_no_series(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, provider = await _proposal_flow(client, uploaded, published, monkeypatch, _proposing)
    raw = provider.payloads[0]
    assert raw
    payload = json.loads(raw)

    folded = raw.casefold()
    assert TENANT.casefold() not in folded
    assert GH.casefold() not in folded

    keys: set[str] = set()
    list_sizes: list[int] = []
    _walk(payload, keys, list_sizes)
    assert list_sizes, "no list in the payload"
    assert max(list_sizes) <= MAX_SERIES_LEN, list_sizes
    assert LlmSettings.from_env().max_series_len == MAX_SERIES_LEN
    for forbidden in ("span_start", "span_end", "mode_value", "operator_override", "status_reason"):
        assert forbidden not in keys, forbidden

    targets = [t for t in payload["targets"] if t["channel_key"] == KEY_7]
    assert len(targets) == 1, payload["targets"]
    target = targets[0]
    assert (target["role"], target["quantity"], target["unit"], target["location"]) == (
        None, None, None, None,
    )
    # The target does carry its summary statistics (the pack is not empty).
    assert target["stats"]["max"] is not None
    assert payload["context"], "no context channel"

    check_egress(raw, tenant_id=TENANT, greenhouse_id=GH, pack_type=MappingEvidencePack)


@pytest.mark.asyncio
async def test_disabled_switch_and_daily_cap(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _llm_on(monkeypatch, f2=False)
    r = _post_run(client)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "f2_disabled"
    assert published == []

    _llm_on(monkeypatch)
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "1")
    now = dt.datetime.now(dt.timezone.utc)
    # The route's create_run reads its own clock; freeze it to the instant the slot
    # is reserved with, so the reservation and the cap check fall on the same UTC
    # day even when the test runs across midnight.
    monkeypatch.setattr(f"{SERVICE}.dt", _frozen_dt_module(now))
    async with uploaded() as db:
        assert await reserve_call(db, tenant_id=TENANT, cap=1, now=now) is True
        await db.commit()
    async with uploaded() as db:
        assert await calls_today(db, tenant_id=TENANT, now=now) == 1

    r = _post_run(client)
    assert r.status_code == 429, r.text
    assert r.json()["message"] == "daily_cap"
    assert published == []
    async with uploaded() as db:
        runs = (await db.execute(select(ChannelMappingRun))).scalars().all()
    assert runs == []


@pytest.mark.asyncio
async def test_weak_evidence_unknown_is_stored_and_not_confirmable(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
    rerun_spy: list[dict[str, Any]],
) -> None:
    before = (await _channels(uploaded))[KEY_7]
    snapshot = (
        before.role, before.quantity, before.unit, before.location, before.declared_by,
        before.status, before.operator_override,
    )

    run, _ = await _proposal_flow(client, uploaded, published, monkeypatch, _unknown)
    assert run["status"] == "done"
    [proposal] = run["proposals"]
    assert proposal["channel_key"] == KEY_7
    assert proposal["status"] == "unknown"
    assert proposal["unknown_reason"] == UNKNOWN_REASON
    assert (proposal["role"], proposal["quantity"], proposal["confidence"]) == (None, None, None)

    r = _confirm(client, proposal["id"])
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "needs_descriptor"

    after = (await _channels(uploaded))[KEY_7]
    assert (
        after.role, after.quantity, after.unit, after.location, after.declared_by,
        after.status, after.operator_override,
    ) == snapshot
    assert await _operator_events(uploaded, KEY_7) == []
    assert rerun_spy == []
    async with uploaded() as db:
        stored = (await db.execute(
            select(ChannelMappingProposal).where(ChannelMappingProposal.id == proposal["id"])
        )).scalar_one()
    assert stored.status == "unknown"


@pytest.mark.asyncio
async def test_reupload_keeps_operator_declaration(
    uploaded: SessionFactory,
    client: TestClient,
    published: Published,
    monkeypatch: pytest.MonkeyPatch,
    csv_copy: Path,
) -> None:
    await _confirmed(client, uploaded, published, monkeypatch)
    confirmed = (await _channels(uploaded))[KEY_7]
    assert confirmed.declared_by == "operator"
    descriptor = (confirmed.role, confirmed.quantity, confirmed.unit, confirmed.location)
    assert descriptor == (PROPOSED["role"], PROPOSED["quantity"], PROPOSED["unit"], PROPOSED["location"])
    confirmed_at = _utc(confirmed.updated_at)

    # The same modified file, through the same upload path as the first time.
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    await _upload(uploaded, csv_copy)

    row = (await _channels(uploaded))[KEY_7]
    # Premise: the re-upload's inventory refresh really rewrote this row.
    assert _utc(row.updated_at) > confirmed_at
    assert row.declared_by == "operator"
    assert (row.role, row.quantity, row.unit, row.location) == descriptor
    assert row.operator_override["source"] == "f2_proposal"
    # The refresh classifies by the operator's role, not by the interim map's
    # 'unclassified' for this key: the status the confirm gave it stays.
    assert confirmed.status != "unclassified"
    assert row.status == confirmed.status
