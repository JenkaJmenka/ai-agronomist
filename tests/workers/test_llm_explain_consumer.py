"""llm.explain consumer: fake provider, no network (ADR-018 §3.1, §5.3, §7.3)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm.errors import LlmConnectionError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmResponse
from src.api.services.llm.usage import calls_today
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, LlmDailyUsage, SiteChannel
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE, retry_queue
from src.workers import llm_explain_consumer
from src.workers.llm_explain_consumer import _terminal_llm_explain, handle_llm_explain

TENANT = "tenant_a"
GH = "gh_1"
ONSET = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)

GROUNDED = json.dumps({
    "status": "explained",
    "likely_cause": {"code": "sensor_fault", "label": "Sensor drift", "confidence": "low"},
    "hypotheses": [{"code": "sensor_fault", "label": "Sensor drift", "confidence": "low",
                    "supports": ["ev1"], "contradicts": []}],
    "missing_data": [], "checks": [{"step": "Compare with a handheld reading", "kind": "compare"}],
    "unknown_reason": None,
})
UNGROUNDED = GROUNDED.replace('"supports": ["ev1"]', '"supports": ["ev99"]')
NOT_SCHEMA = '{"verdict": "probably the heater"}'


class FakeProvider:
    name = "anthropic"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0
        self.requests = []

    async def complete(self, req):
        self.calls += 1
        self.requests.append(req)
        out = self.answers.pop(0) if self.answers else GROUNDED
        if isinstance(out, Exception):
            raise out
        return LlmResponse(
            parsed=None, raw_text=out, provider="anthropic", model="fake-model",
            input_tokens=11, output_tokens=7, latency_ms=5, finish_reason="end_turn",
        )


async def _nosleep(_):
    return None


def _gateway(provider, **kw) -> LlmGateway:
    return LlmGateway(LlmSettings(enabled=True, pseudonym_key="k", **kw), provider=provider, sleep=_nosleep)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'c.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(factory):
    async with factory() as session:
        yield session


@pytest.fixture
def published(monkeypatch):
    calls = []

    async def fake(routing_key, payload, *, attempt=0):
        calls.append((routing_key, payload, attempt))

    monkeypatch.setattr(llm_explain_consumer, "publish_json", fake)
    return calls


async def _seed(db, *, onset=ONSET, channels=("air_temp",), pending=True):
    db.add(AnomalyEpisodeRecord(
        id="ep-1", tenant_id=TENANT, greenhouse_id=GH, channel=channels[0], detector="statistical",
        fault_type="band_breach", onset_ts=onset, end_ts=onset + timedelta(hours=1), detected_ts=onset,
        severity="warning", is_ongoing=False, path="upload", channels=list(channels),
        detectors=["statistical"], peak_score=0.7,
    ))
    db.add(SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key="air_temp", status="measured",
                       role="unclassified"))
    if pending:
        db.add(EpisodeExplanation(episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, status="pending"))
    await db.commit()


def _msg(reason="upload") -> LlmExplainMessage:
    return LlmExplainMessage(episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, reason=reason)


async def _row(factory) -> EpisodeExplanation:
    async with factory() as s:
        return (await s.execute(select(EpisodeExplanation))).scalar_one()


async def test_explained_row_written(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    row = await _row(factory)
    assert row.status == "explained"
    assert (row.likely_cause_code, row.confidence) == ("sensor_fault", "low")
    assert row.result["likely_cause"]["label"] == "Sensor drift"
    assert row.raw_output is None and row.unknown_reason is None
    assert row.evidence["episode"]["ref"] == "ev1" and row.evidence_hash
    assert (row.provider, row.model, row.input_tokens, row.output_tokens, row.latency_ms) == (
        "anthropic", "fake-model", 11, 7, 5)
    assert row.prompt_version
    assert provider.calls == 1


async def test_ungrounded_answer_stored_as_unknown_with_raw_output(db, factory):
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(UNGROUNDED)))
    row = await _row(factory)
    assert row.status == "unknown"
    assert row.unknown_reason == "ungrounded_output:unknown_ref"
    assert row.raw_output == UNGROUNDED
    assert row.likely_cause_code is None and row.result is None


async def test_schema_error_stored_unknown_with_raw_output_without_retry(db, factory):
    await _seed(db)
    provider = FakeProvider(NOT_SCHEMA)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))  # must not raise
    row = await _row(factory)
    assert row.status == "unknown"
    assert row.unknown_reason == "ungrounded_output:schema"
    assert row.raw_output == NOT_SCHEMA
    assert (row.provider, row.model, row.input_tokens, row.output_tokens, row.latency_ms) == (
        "anthropic", "fake-model", 11, 7, 5)
    assert row.evidence_hash and row.evidence and row.prompt_version
    assert provider.calls == 1


async def test_egress_violation_marks_failed_without_provider_call(db, factory):
    await _seed(db, channels=("owner@farm.example",))
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "egress_violation")
    assert provider.calls == 0


async def test_llm_disabled_marks_failed(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED)
    gw = LlmGateway(LlmSettings(enabled=False), provider=provider, sleep=_nosleep)
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "llm_disabled")
    assert provider.calls == 0


async def test_live_episode_younger_than_settle_is_republished_without_provider_call(db, factory, published):
    await _seed(db, onset=datetime.now(timezone.utc) - timedelta(seconds=10))
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg("live"), db, gateway=_gateway(provider))
    assert provider.calls == 0
    assert [(q, m.episode_id, a) for q, m, a in published] == [(retry_queue(LLM_EXPLAIN_QUEUE), "ep-1", 0)]
    assert (await _row(factory)).status == "pending"


async def test_settled_live_episode_is_explained(db, factory, published):
    await _seed(db, onset=datetime.now(timezone.utc) - timedelta(hours=2))
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg("live"), db, gateway=_gateway(provider))
    assert provider.calls == 1 and published == []
    assert (await _row(factory)).status == "explained"


async def test_same_evidence_hash_skips_second_call(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert provider.calls == 1


async def test_missing_row_or_episode_returns(db, factory):
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))  # nothing seeded
    assert provider.calls == 0


async def test_transport_error_propagates_for_retry(db, factory):
    await _seed(db)
    provider = FakeProvider(*[LlmConnectionError("down")] * 3)
    with pytest.raises(LlmConnectionError):
        await handle_llm_explain(_msg(), db, gateway=_gateway(provider, max_retries=2))
    assert provider.calls == 3
    assert (await _row(factory)).status == "pending"


async def test_terminal_hook_sets_failed(db, factory):
    await _seed(db)
    await _terminal_llm_explain(db, _msg(), "boom", 3)
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "boom")


async def test_request_uses_settings_limits(db, factory, monkeypatch):
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "321")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "12.5")
    await _seed(db)
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    req = provider.requests[0]
    assert req.max_output_tokens == 321 and req.timeout_s == 12.5


# --- ADR-031 §4: the consumer counts provider calls against the tenant's daily cap ---


async def _calls(factory) -> int:
    async with factory() as s:
        return await calls_today(s, tenant_id=TENANT)


async def _set_episode(factory, **values) -> None:
    async with factory() as s:
        await s.execute(update(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == "ep-1").values(**values))
        await s.commit()


async def test_cap_reached_marks_failed_without_provider_call(db, factory, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "1")
    await _seed(db)
    db.add(LlmDailyUsage(tenant_id=TENANT, day=datetime.now(timezone.utc).date(), calls=1))
    await db.commit()
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))  # must not raise
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "daily_cap")
    assert provider.calls == 0
    assert await _calls(factory) == 1


async def test_provider_call_is_counted(db, factory):
    await _seed(db)
    assert await _calls(factory) == 0
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    assert (await _row(factory)).status == "explained"
    assert provider.calls == 1
    assert await _calls(factory) == 1


async def test_changed_evidence_rerun_is_counted_again(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    first_hash = (await _row(factory)).evidence_hash
    assert await _calls(factory) == 1
    await _set_episode(factory, end_ts=ONSET + timedelta(hours=3))
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert row.status == "explained" and row.evidence_hash != first_hash
    assert provider.calls == 2
    assert await _calls(factory) == 2


async def test_hash_skip_and_settle_wait_count_nothing(db, factory, published):
    await _seed(db, onset=datetime.now(timezone.utc) - timedelta(seconds=10))
    provider = FakeProvider(GROUNDED, GROUNDED)
    gw = _gateway(provider)
    # A live episode younger than the settle time is re-published: no slot.
    await handle_llm_explain(_msg("live"), db, gateway=gw)
    assert len(published) == 1 and provider.calls == 0
    assert await _calls(factory) == 0
    # One counted call, then the same evidence is skipped: still one slot.
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert provider.calls == 1 and await _calls(factory) == 1
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert provider.calls == 1
    assert await _calls(factory) == 1


async def test_disabled_and_egress_violation_release_the_unit(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED)
    disabled = LlmGateway(LlmSettings(enabled=False), provider=provider, sleep=_nosleep)
    await handle_llm_explain(_msg(), db, gateway=disabled)
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "llm_disabled")
    assert await _calls(factory) == 0

    await _set_episode(factory, channel="owner@farm.example", channels=["owner@farm.example"])
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "egress_violation")
    assert provider.calls == 0
    assert await _calls(factory) == 0


async def test_transport_error_keeps_the_unit(db, factory):
    await _seed(db)
    provider = FakeProvider(*[LlmConnectionError("down")] * 3)
    with pytest.raises(LlmConnectionError):
        await handle_llm_explain(_msg(), db, gateway=_gateway(provider, max_retries=2))
    assert provider.calls == 3
    assert await _calls(factory) == 1
