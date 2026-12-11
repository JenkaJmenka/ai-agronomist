"""llm.map consumer: fake provider through a real LlmGateway, no network (ADR-041 §5.1, §5.5)."""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import logging
import sys

import pytest
import pytest_asyncio
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.llm.f2 import PROMPT_VERSION
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmResponse
from src.api.services.llm.usage import calls_today
from src.db.models import Base, ChannelMappingProposal, ChannelMappingRun, LlmDailyUsage, SiteChannel
from src.mq.schemas import LlmMapMessage
from src.workers.llm_map_consumer import _terminal_llm_map, handle_llm_map

TENANT = "tenant_a"
GH = "gh_1"
RUN_ID = "a" * 32
MODEL_REASON = "MODEL_REASON_opaque_key_cannot_tell"

# Pack refs: targets sorted by key (ev1 hum_probe, ev2 mystery), then context (ev3 air_temp).
VALID = json.dumps({"proposals": [
    {"channel_ref": "ev1", "status": "proposed", "role": "indoor_sensor", "quantity": "relative_humidity",
     "unit": "%", "location": None, "confidence": "medium", "supports": ["ev1", "ev3"],
     "unknown_reason": None},
    {"channel_ref": "ev2", "status": "unknown", "role": None, "quantity": None, "unit": None,
     "location": None, "confidence": None, "supports": ["ev2"], "unknown_reason": MODEL_REASON},
]})
UNKNOWN_REF = VALID.replace('"channel_ref": "ev2"', '"channel_ref": "ev9"')
NOT_SCHEMA = '{"answer": "hum_probe is probably humidity"}'


class FakeProvider:
    name = "anthropic"

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.calls = 0
        self.requests: list = []

    async def complete(self, req):
        self.calls += 1
        self.requests.append(req)
        out = self.answers.pop(0) if self.answers else VALID
        return LlmResponse(
            parsed=None, raw_text=out, provider="anthropic", model="fake-model",
            input_tokens=21, output_tokens=13, latency_ms=8, finish_reason="end_turn",
        )


async def _nosleep(_):
    return None


@pytest.fixture(autouse=True)
def llm_env(monkeypatch):
    for name in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_MAX_OUTPUT_TOKENS", "LLM_MAX_SERIES_LEN",
                 "LLM_DAILY_CALLS_PER_TENANT", "LLM_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_ENABLED", "1")
    monkeypatch.setenv("LLM_F2_ENABLED", "1")
    monkeypatch.setenv("LLM_PSEUDONYM_KEY", "k")


def _gateway(provider: FakeProvider) -> LlmGateway:
    return LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _channel(key: str, *, role: str = "unclassified", status: str = "unclassified",
             quantity: str | None = None, unit: str | None = None, metrics: dict | None = None) -> SiteChannel:
    return SiteChannel(
        tenant_id=TENANT, greenhouse_id=GH, channel_key=key, role=role, quantity=quantity, unit=unit,
        declared_by="adapter", status=status,
        metrics=metrics if metrics is not None else {"span_hours": 96.0, "min": 40.0, "max": 92.0, "mean": 70.0},
    )


async def _seed(db: AsyncSession, *, keys=("hum_probe", "mystery"), extra=(), status="pending") -> None:
    db.add_all([
        _channel("hum_probe"),
        _channel("mystery"),
        _channel("air_temp", role="indoor_sensor", status="measured", quantity="air_temperature", unit="°C",
                 metrics={"span_hours": 96.0, "min": 12.0, "max": 31.0}),
        *extra,
    ])
    db.add(ChannelMappingRun(
        id=RUN_ID, tenant_id=TENANT, greenhouse_id=GH, status=status, requested_by="op-1",
        channel_keys=list(keys),
    ))
    await db.commit()


def _msg(tenant: str = TENANT) -> LlmMapMessage:
    return LlmMapMessage(run_id=RUN_ID, tenant_id=tenant, greenhouse_id=GH)


async def _run(db: AsyncSession) -> ChannelMappingRun:
    db.expire_all()
    return (await db.execute(select(ChannelMappingRun).where(ChannelMappingRun.id == RUN_ID))).scalar_one()


async def _proposals(db: AsyncSession) -> list[ChannelMappingProposal]:
    return list((await db.execute(
        select(ChannelMappingProposal).order_by(ChannelMappingProposal.channel_key)
    )).scalars().all())


async def test_valid_answer_writes_proposals_and_done(db):
    await _seed(db)
    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert run.status == "done"
    assert run.unknown_reason is None and run.raw_output is None and run.error is None
    assert (run.provider, run.model, run.input_tokens, run.output_tokens, run.latency_ms) == (
        "anthropic", "fake-model", 21, 13, 8)
    assert run.prompt_version == PROMPT_VERSION
    assert [t["channel_key"] for t in run.evidence["targets"]] == ["hum_probe", "mystery"]
    assert all(t["role"] is None for t in run.evidence["targets"])
    assert [c["channel_key"] for c in run.evidence["context"]] == ["air_temp"]
    assert run.evidence_hash and len(run.evidence_hash) == 16

    props = await _proposals(db)
    assert [(p.channel_key, p.status) for p in props] == [("hum_probe", "proposed"), ("mystery", "unknown")]
    hum = props[0]
    assert (hum.role, hum.quantity, hum.unit, hum.location, hum.confidence) == (
        "indoor_sensor", "relative_humidity", "%", None, "medium")
    assert hum.evidence_refs == ["ev1", "ev3"]
    assert {p.run_id for p in props} == {RUN_ID}
    assert {(p.tenant_id, p.greenhouse_id) for p in props} == {(TENANT, GH)}
    assert props[1].unknown_reason == MODEL_REASON and props[1].role is None

    assert provider.calls == 1
    req = provider.requests[0]
    assert req.task == "f2_map"
    assert req.payload_json is not None  # set by the gateway, after the guard
    assert TENANT not in req.payload_json and GH not in req.payload_json
    assert await calls_today(db, tenant_id=TENANT) == 1


async def test_schema_error_unknown_keeps_raw_and_no_retry(db):
    await _seed(db)
    provider = FakeProvider(NOT_SCHEMA, VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert run.status == "unknown"
    assert run.unknown_reason == "ungrounded_output:schema"
    assert run.raw_output == NOT_SCHEMA
    assert (run.model, run.input_tokens, run.output_tokens, run.latency_ms) == ("fake-model", 21, 13, 8)
    assert run.evidence is not None and run.evidence_hash
    assert await _proposals(db) == []
    assert provider.calls == 1  # never retried
    assert await calls_today(db, tenant_id=TENANT) == 1  # the call happened: the slot is kept


async def test_egress_violation_releases_slot(db):
    # An email inside a customer header is refused by the egress guard before any provider call.
    await _seed(db, keys=("hum_probe", "ops@farm-example.org"),
                extra=(_channel("ops@farm-example.org"),))
    db.add(LlmDailyUsage(tenant_id=TENANT, day=dt.datetime.now(dt.timezone.utc).date(), calls=3))
    await db.commit()
    assert await calls_today(db, tenant_id=TENANT) == 3

    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert (run.status, run.error) == ("failed", "egress_violation")
    assert provider.calls == 0
    assert await calls_today(db, tenant_id=TENANT) == 3
    assert await _proposals(db) == []


async def test_daily_cap_no_provider_call(db, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "2")
    await _seed(db)
    db.add(LlmDailyUsage(tenant_id=TENANT, day=dt.datetime.now(dt.timezone.utc).date(), calls=2))
    await db.commit()

    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert (run.status, run.error) == ("failed", "daily_cap")
    assert provider.calls == 0
    assert await calls_today(db, tenant_id=TENANT) == 2
    assert await _proposals(db) == []


async def test_no_targets_unknown_without_reservation(db):
    await _seed(db, keys=("air_temp",))  # known role: not a target
    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert (run.status, run.unknown_reason) == ("unknown", "no_targets")
    assert provider.calls == 0
    assert (await db.execute(select(LlmDailyUsage))).scalars().all() == []
    assert await _proposals(db) == []


async def test_ungrounded_run_rule_unknown(db):
    await _seed(db)
    provider = FakeProvider(UNKNOWN_REF)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    run = await _run(db)
    assert run.status == "unknown"
    assert run.unknown_reason == "ungrounded_output:unknown_ref"
    assert run.raw_output == UNKNOWN_REF
    assert (run.model, run.output_tokens) == ("fake-model", 13)
    assert await _proposals(db) == []
    assert provider.calls == 1


@pytest.mark.parametrize("status", ["done", "unknown", "failed"])
async def test_non_pending_run_ignored(db, status):
    await _seed(db, status=status)
    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(), db, gateway=_gateway(provider))
    # A message whose tenant does not own the run is ignored too.
    await handle_llm_map(_msg(tenant="tenant_b"), db, gateway=_gateway(provider))

    run = await _run(db)
    assert run.status == status
    assert run.evidence is None and run.model is None
    assert provider.calls == 0
    assert await _proposals(db) == []
    assert (await db.execute(select(LlmDailyUsage))).scalars().all() == []


async def test_foreign_tenant_message_does_not_run_a_pending_run(db):
    await _seed(db)
    provider = FakeProvider(VALID)
    await handle_llm_map(_msg(tenant="tenant_b"), db, gateway=_gateway(provider))
    assert (await _run(db)).status == "pending"
    assert provider.calls == 0


async def test_terminal_hook_sets_failed(db):
    await _seed(db)
    await _terminal_llm_map(db, _msg(), "handler timeout after 300s", 3)
    run = await _run(db)
    assert (run.status, run.error) == ("failed", "retries_exhausted:handler_timeout")


async def test_terminal_hook_stores_a_code_not_the_exception_text(db, caplog):
    # run.error reaches GET /runs: SQL or provider text stays in the log only.
    await _seed(db)
    raw = "(sqlite3.OperationalError) SELECT secret_column FROM t WHERE x = 'BOUND_PARAM'"
    with caplog.at_level(logging.WARNING, logger="worker.llm_map"):
        await _terminal_llm_map(db, _msg(), raw, 3)
    run = await _run(db)
    assert (run.status, run.error) == ("failed", "retries_exhausted")
    assert any("BOUND_PARAM" in r.getMessage() for r in caplog.records if r.name == "worker.llm_map")


async def test_terminal_hook_leaves_a_finished_run(db):
    await _seed(db, status="done")
    await _terminal_llm_map(db, _msg(), "handler timeout after 300s", 3)
    run = await _run(db)
    assert (run.status, run.error) == ("done", None)


async def test_run_no_longer_pending_outcome_dropped(db, caplog):
    # While the call is in flight, a later POST marks the run stale: its
    # terminal status stays and no proposal is written for it.
    await _seed(db)

    class StalingProvider(FakeProvider):
        async def complete(self, req):
            await db.execute(
                update(ChannelMappingRun).where(ChannelMappingRun.id == RUN_ID)
                .values(status="failed", error="stale_pending")
            )
            await db.commit()
            return await super().complete(req)

    provider = StalingProvider(VALID)
    with caplog.at_level(logging.INFO, logger="worker.llm_map"):
        await handle_llm_map(_msg(), db, gateway=_gateway(provider))

    assert provider.calls == 1
    run = await _run(db)
    assert (run.status, run.error, run.model) == ("failed", "stale_pending", None)
    assert await _proposals(db) == []
    lines = [r.getMessage() for r in caplog.records if r.name == "worker.llm_map"]
    assert lines == [f"llm_map outcome dropped run={RUN_ID}: run no longer pending"]


async def test_kill_switch_fails_queued_run_without_call(db, monkeypatch):
    await _seed(db)
    monkeypatch.setenv("LLM_F2_ENABLED", "0")
    provider = FakeProvider(VALID)
    gw = LlmGateway(dataclasses.replace(LlmSettings.from_env(), f2_enabled=True), provider=provider,
                    sleep=_nosleep)
    await handle_llm_map(_msg(), db, gateway=gw)

    run = await _run(db)
    assert (run.status, run.error) == ("failed", "llm_disabled")
    assert provider.calls == 0
    assert (await db.execute(select(LlmDailyUsage))).scalars().all() == []


async def test_gateway_llm_disabled_releases_slot(db):
    await _seed(db)
    db.add(LlmDailyUsage(tenant_id=TENANT, day=dt.datetime.now(dt.timezone.utc).date(), calls=1))
    await db.commit()
    provider = FakeProvider(VALID)
    gw = LlmGateway(dataclasses.replace(LlmSettings.from_env(), enabled=False), provider=provider,
                    sleep=_nosleep)
    await handle_llm_map(_msg(), db, gateway=gw)

    run = await _run(db)
    assert (run.status, run.error) == ("failed", "llm_disabled")
    assert provider.calls == 0
    assert await calls_today(db, tenant_id=TENANT) == 1


def test_map_consumer_import_error_keeps_llm_explain(monkeypatch, caplog):
    from src.mq.topology import LLM_EXPLAIN_QUEUE, LLM_MAP_QUEUE
    from src.workers.main import build_bindings

    # None in sys.modules makes the import raise ImportError.
    monkeypatch.setitem(sys.modules, "src.workers.llm_map_consumer", None)
    with caplog.at_level(logging.WARNING, logger="worker.main"):
        names = [b.queue_name for b in build_bindings()]
    assert LLM_EXPLAIN_QUEUE in names
    assert LLM_MAP_QUEUE not in names
    assert any(LLM_MAP_QUEUE in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


async def test_outcome_log_has_no_answer_text(db, caplog):
    await _seed(db)
    with caplog.at_level(logging.INFO, logger="worker.llm_map"):
        await handle_llm_map(_msg(), db, gateway=_gateway(FakeProvider(VALID)))

    lines = [r.getMessage() for r in caplog.records if r.name == "worker.llm_map"]
    assert len(lines) == 1
    assert lines[0] == f"llm_map outcome run={RUN_ID} status=done reason=- proposals=2 model=fake-model"
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert MODEL_REASON not in everything
    assert "relative_humidity" not in everything
