"""llm.explain consumer: fake provider, no network (ADR-018 §3.1, §5.3, §7.3)."""
from __future__ import annotations

import json
import logging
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
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, LlmDailyUsage, RawReading, SiteChannel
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


# --- ADR-034 §5: one INFO outcome line per written outcome, never the answer text ---

MODEL_UNKNOWN = json.dumps({
    "status": "unknown", "likely_cause": None, "hypotheses": [], "missing_data": [], "checks": [],
    "unknown_reason": "ZZMARKER evidence is thin",
})


def _outcomes(caplog) -> list:
    return [r for r in caplog.records
            if r.name == "worker.llm_explain" and r.getMessage().startswith("llm_explain outcome")]


@pytest.fixture
def outcome_log(caplog):
    caplog.set_level(logging.INFO, logger="worker.llm_explain")
    return caplog


async def test_outcome_line_explained(db, factory, outcome_log):
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(GROUNDED)))
    row = await _row(factory)
    records = _outcomes(outcome_log)
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    text = records[0].getMessage()
    assert row.evidence_hash and len(row.evidence_hash) > 12
    for part in ("episode=ep-1", "status=explained", "reason=-", f"evidence={row.evidence_hash[:12]} ",
                 "output_tokens=7", f"output_chars={len(GROUNDED)}", "model=fake-model"):
        assert part in text, (part, text)
    assert row.evidence_hash not in text


async def test_outcome_line_names_the_validator_rule(db, factory, outcome_log):
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(UNGROUNDED)))
    records = _outcomes(outcome_log)
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=unknown" in text and "reason=ungrounded_output:unknown_ref " in text


async def test_outcome_line_schema_error(db, factory, outcome_log):
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(NOT_SCHEMA)))
    records = _outcomes(outcome_log)
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=unknown" in text and "reason=ungrounded_output:schema " in text
    assert f"output_chars={len(NOT_SCHEMA)} " in text


async def test_outcome_line_model_unknown(db, factory, outcome_log):
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(MODEL_UNKNOWN)))
    assert (await _row(factory)).status == "unknown"
    records = _outcomes(outcome_log)
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=unknown" in text and "reason=model_unknown " in text
    assert "ZZMARKER" not in outcome_log.text


async def _setup_cap(db, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "1")
    await _seed(db)
    db.add(LlmDailyUsage(tenant_id=TENANT, day=datetime.now(timezone.utc).date(), calls=1))
    await db.commit()
    return _gateway(FakeProvider(GROUNDED))


async def _setup_disabled(db, monkeypatch):
    await _seed(db)
    return LlmGateway(LlmSettings(enabled=False), provider=FakeProvider(GROUNDED), sleep=_nosleep)


async def _setup_egress(db, monkeypatch):
    await _seed(db, channels=("owner@farm.example",))
    return _gateway(FakeProvider(GROUNDED))


@pytest.mark.parametrize("setup, reason", [
    (_setup_cap, "daily_cap"),
    (_setup_disabled, "llm_disabled"),
    (_setup_egress, "egress_violation"),
], ids=["daily_cap", "llm_disabled", "egress_violation"])
async def test_outcome_line_failed_paths(db, factory, monkeypatch, outcome_log, setup, reason):
    gw = await setup(db, monkeypatch)
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", reason)
    records = _outcomes(outcome_log)
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=failed" in text and f"reason={reason} " in text
    assert "output_tokens=- " in text and "output_chars=- " in text and text.endswith("model=-")


async def test_outcome_line_terminal(db, factory, outcome_log):
    await _seed(db)
    await _terminal_llm_explain(db, _msg(), "ZZMARKER boom", 3)
    records = _outcomes(outcome_log)
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=failed" in text and "reason=retries_exhausted " in text
    assert "ZZMARKER" not in outcome_log.text


_MARKED_GROUNDED = GROUNDED.replace('"label": "Sensor drift", "confidence": "low"}',
                                    '"label": "ZZMARKER drift", "confidence": "low"}')
_MARKED_UNGROUNDED = UNGROUNDED.replace("Compare with a handheld reading", "ZZMARKER compare by hand")
_MARKED_NOT_SCHEMA = '{"verdict": "ZZMARKER probably the heater"}'


@pytest.mark.parametrize("answer, status", [
    (_MARKED_UNGROUNDED, "unknown"),
    (_MARKED_NOT_SCHEMA, "unknown"),
    (MODEL_UNKNOWN, "unknown"),
    (_MARKED_GROUNDED, "explained"),
], ids=["ungrounded", "not_schema", "model_unknown", "grounded"])
async def test_outcome_line_never_carries_answer_text(db, factory, outcome_log, answer, status):
    assert "ZZMARKER" in answer
    await _seed(db)
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(answer)))
    row = await _row(factory)
    assert row.status == status
    records = _outcomes(outcome_log)
    assert len(records) == 1
    assert "ZZMARKER" not in outcome_log.text
    for record in outcome_log.records:
        assert "ZZMARKER" not in repr(record.args)
    for record in records:
        text = record.getMessage()
        assert TENANT not in text and GH not in text


async def test_no_outcome_line_for_skips(db, factory, outcome_log, published):
    # Missing row and episode: nothing written, no outcome line.
    await handle_llm_explain(_msg(), db, gateway=_gateway(FakeProvider(GROUNDED)))
    assert _outcomes(outcome_log) == []
    # Settle re-publish: no outcome line.
    await _seed(db, onset=datetime.now(timezone.utc) - timedelta(seconds=10))
    provider = FakeProvider(GROUNDED, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg("live"), db, gateway=gw)
    assert len(published) == 1 and _outcomes(outcome_log) == []
    # One explained outcome, then the evidence-hash skip adds nothing.
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert len(_outcomes(outcome_log)) == 1
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert provider.calls == 1
    assert len(_outcomes(outcome_log)) == 1


# --- ADR-036 §3: a re-queued row with unchanged evidence gets its stored answer back ---


async def _set_row(factory, **values) -> None:
    async with factory() as s:
        await s.execute(update(EpisodeExplanation).where(EpisodeExplanation.episode_id == "ep-1").values(**values))
        await s.commit()


async def _requeue(factory) -> None:
    """What an upload enqueue does to a failed or unknown row (ADR-036 §2)."""
    await _set_row(factory, status="pending", error=None)


@pytest.mark.parametrize("answer", [MODEL_UNKNOWN, UNGROUNDED], ids=["model_unknown", "ungrounded"])
async def test_requeued_unknown_same_evidence_restored_without_provider_call(db, factory, outcome_log, answer):
    await _seed(db)
    provider = FakeProvider(answer, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    first = await _row(factory)
    assert first.status == "unknown" and first.evidence_hash
    await _requeue(factory)
    assert (await _row(factory)).status == "pending"
    before = len(_outcomes(outcome_log))

    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert provider.calls == 1
    assert await _calls(factory) == 1
    assert (row.status, row.error) == ("unknown", None)
    assert (row.unknown_reason, row.raw_output, row.evidence_hash, row.output_tokens) == (
        first.unknown_reason, first.raw_output, first.evidence_hash, first.output_tokens)
    records = _outcomes(outcome_log)[before:]
    assert len(records) == 1
    text = records[0].getMessage()
    assert "status=unknown" in text and "reason=evidence_unchanged " in text
    assert first.evidence_hash[:12] in text
    assert "output_tokens=- " in text and text.endswith("model=-")


async def test_requeued_unknown_changed_evidence_is_explained(db, factory):
    await _seed(db)
    provider = FakeProvider(MODEL_UNKNOWN, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    first_hash = (await _row(factory)).evidence_hash
    await _requeue(factory)
    await _set_episode(factory, end_ts=ONSET + timedelta(hours=3))
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert provider.calls == 2
    assert await _calls(factory) == 2
    assert row.status == "explained" and row.unknown_reason is None
    assert row.evidence_hash and row.evidence_hash != first_hash


async def test_reaped_requeued_row_same_evidence_restored(db, factory):
    await _seed(db)
    provider = FakeProvider(MODEL_UNKNOWN, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert (await _row(factory)).status == "unknown"
    await _set_row(factory, status="failed", error="stale_pending")
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error) == ("unknown", None)
    assert provider.calls == 1


async def test_restore_gives_explained_back(db, factory):
    await _seed(db)
    provider = FakeProvider(GROUNDED, MODEL_UNKNOWN)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    assert (await _row(factory)).status == "explained"
    await _set_row(factory, status="failed", error="boom")
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error, row.likely_cause_code) == ("explained", None, "sensor_fault")
    assert provider.calls == 1
    assert await _calls(factory) == 1


_UNKNOWN_NULL_REASON = json.dumps({
    "status": "unknown", "likely_cause": None, "hypotheses": [], "missing_data": [], "checks": [],
    "unknown_reason": None,
})


async def test_restore_unknown_answer_with_null_reason(db, factory):
    """The stored status is told by likely_cause_code, not unknown_reason (the model may give no reason)."""
    await _seed(db)
    provider = FakeProvider(_UNKNOWN_NULL_REASON, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    first = await _row(factory)
    assert (first.status, first.unknown_reason, first.likely_cause_code) == ("unknown", None, None)
    await _requeue(factory)
    await handle_llm_explain(_msg(), db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error) == ("unknown", None)
    assert provider.calls == 1


async def test_failed_row_without_hash_is_explained(db, factory):
    await _seed(db, pending=False)
    db.add(EpisodeExplanation(episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, status="failed", error="boom"))
    await db.commit()
    provider = FakeProvider(GROUNDED)
    await handle_llm_explain(_msg(), db, gateway=_gateway(provider))
    row = await _row(factory)
    assert provider.calls == 1
    assert (row.status, row.error) == ("explained", None)


async def test_upload_requeue_end_to_end(db, factory, monkeypatch):
    from src.api.services.llm import explain_enqueue
    from src.api.services.llm.explain_enqueue import enqueue_explanations

    monkeypatch.setenv("LLM_ENABLED", "true")
    recorded: list[LlmExplainMessage] = []

    async def record(routing_key, payload, *, attempt=0):
        recorded.append(payload)

    monkeypatch.setattr(explain_enqueue, "publish_json", record)

    async def enqueue() -> None:
        await enqueue_explanations(db, tenant_id=TENANT, greenhouse_id=GH, episode_ids=["ep-1"], reason="upload")

    await _seed(db)
    provider = FakeProvider(MODEL_UNKNOWN, GROUNDED, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    stored = await _row(factory)
    assert stored.status == "unknown" and stored.evidence_hash

    # ADR-037 §2: the hash the consumer stored equals the hash the enqueue
    # computes, so an upload with unchanged evidence re-queues nothing.
    await enqueue()
    assert recorded == []
    row = await _row(factory)
    assert (row.status, row.evidence_hash) == ("unknown", stored.evidence_hash)
    await enqueue()
    assert recorded == []
    assert provider.calls == 1
    assert await _calls(factory) == 1

    # A failed row is re-queued without a comparison; the consumer restores it.
    await _set_row(factory, status="failed", error="stale_pending")
    await enqueue()
    assert [m.episode_id for m in recorded] == ["ep-1"]
    assert (await _row(factory)).status == "pending"
    await handle_llm_explain(recorded[-1], db, gateway=gw)
    row = await _row(factory)
    assert (row.status, row.error) == ("unknown", None)
    assert provider.calls == 1

    # Changed evidence: the unknown row is re-queued and explained by a second call.
    await _set_episode(factory, end_ts=ONSET + timedelta(hours=3))
    await enqueue()
    assert len(recorded) == 2
    assert (await _row(factory)).status == "pending"
    provider.answers = [GROUNDED]
    await handle_llm_explain(recorded[-1], db, gateway=gw)
    assert (await _row(factory)).status == "explained"
    assert provider.calls == 2

    await enqueue()
    assert len(recorded) == 2


# --- ADR-039 §2: the F1 baseline is at least 6 h, so history inside it re-asks an unknown row ---


async def _unknown_then_history(db, factory, monkeypatch, history_ts):
    """Store an `unknown` answer for the 1 h episode, check an upload re-queues nothing,
    then add one real `air_temp` reading at ``history_ts`` and enqueue again."""
    from src.api.services.llm import explain_enqueue
    from src.api.services.llm.explain_enqueue import enqueue_explanations

    monkeypatch.setenv("LLM_ENABLED", "true")
    recorded: list[LlmExplainMessage] = []

    async def record(routing_key, payload, *, attempt=0):
        recorded.append(payload)

    monkeypatch.setattr(explain_enqueue, "publish_json", record)

    async def enqueue() -> None:
        await enqueue_explanations(db, tenant_id=TENANT, greenhouse_id=GH, episode_ids=["ep-1"], reason="upload")

    await _seed(db)  # 1 h episode; air_temp is declared measured
    provider = FakeProvider(MODEL_UNKNOWN, GROUNDED)
    gw = _gateway(provider)
    await handle_llm_explain(_msg(), db, gateway=gw)
    stored = await _row(factory)
    assert stored.status == "unknown" and stored.evidence_hash
    assert stored.evidence["channel_windows"][0]["baseline"]["count"] == 0
    assert stored.evidence["channel_windows"][0]["baseline"]["span_minutes"] == 360.0
    await enqueue()
    assert recorded == []
    assert (await _row(factory)).status == "unknown"

    db.add(RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=history_ts, data={"air_temp": 18.5},
                      source="csv"))
    await db.commit()
    await enqueue()
    return recorded, provider, gw, stored


async def test_history_inside_min_baseline_reasks_unknown_row(db, factory, monkeypatch):
    # ONSET - 3 h: inside the 6 h minimum, outside the old baseline (= the 1 h episode length).
    recorded, provider, gw, stored = await _unknown_then_history(
        db, factory, monkeypatch, ONSET - timedelta(hours=3))
    assert [m.episode_id for m in recorded] == ["ep-1"]
    assert (await _row(factory)).status == "pending"

    await handle_llm_explain(recorded[-1], db, gateway=gw)
    row = await _row(factory)
    assert row.status == "explained" and row.likely_cause_code == "sensor_fault"
    assert provider.calls == 2
    assert row.evidence_hash != stored.evidence_hash
    assert row.evidence["channel_windows"][0]["baseline"]["count"] == 1


async def test_history_before_min_baseline_reasks_nothing(db, factory, monkeypatch):
    # ONSET - 7 h: before the 6 h minimum baseline, so the pack and its hash do not change.
    recorded, provider, _gw, stored = await _unknown_then_history(
        db, factory, monkeypatch, ONSET - timedelta(hours=7))
    assert recorded == []
    row = await _row(factory)
    assert (row.status, row.evidence_hash) == ("unknown", stored.evidence_hash)
    assert provider.calls == 1
