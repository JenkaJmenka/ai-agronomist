"""llm.ai_review consumer (ADR-085 sections 5.2, 12): guard, run, retries, terminal hook, gateway reuse.

Every call goes through ``LlmGateway(provider=...)`` with a fake provider, or a
fake gateway; no network. The real path is used otherwise: a persisted
``anomaly_episodes`` row and its ``episode_ai_reviews`` row -> the handler ->
``run_ai_review`` -> ``build_f1_evidence`` -> gateway -> fake provider.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

import pytest
import pytest_asyncio
from sqlalchemy import select

from src.api.services.llm.errors import LlmTimeout
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.usage import calls_today
from src.db.models import EpisodeAiReview
from src.mq.schemas import LlmAiReviewMessage
from src.mq.topology import LLM_AI_REVIEW_QUEUE, LLM_EXPLAIN_QUEUE
from src.workers import llm_ai_review_consumer as consumer
from src.workers.llm_ai_review_consumer import _terminal_llm_ai_review, handle_llm_ai_review
from tests.fixtures.llm.f1_harness import (
    GH,
    MAX_SERIES_LEN,
    TENANT,
    RecordingProvider,
    chan,
    episode,
    llm_env,
    make_factory,
    readings,
    seed,
)

EID = "ep-airc-1"
EID2 = "ep-airc-2"
T0 = dt.datetime(2026, 12, 10, 9, 0, tzinfo=dt.timezone.utc)
ANSWER = {"verdict": "plausible_fault", "reason": "The reading stayed flat for an hour.",
          "confidence": "medium", "evidence_refs": ["ev1"]}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    llm_env(monkeypatch)
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", "true")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine, fac = await make_factory(tmp_path / "airc.db")
    yield fac
    await engine.dispose()


async def _nosleep(_):
    return None


def _gateway(provider) -> LlmGateway:
    s = LlmSettings(enabled=True, pseudonym_key="k", max_series_len=MAX_SERIES_LEN, max_retries=0)
    return LlmGateway(s, provider=provider, sleep=_nosleep)


class _RaisingGateway:
    """A gateway whose ``complete`` raises the given error; no provider is reached."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def complete(self, request, *, tenant_id, greenhouse_id):
        self.calls += 1
        raise self.exc


def _msg(eid: str = EID) -> LlmAiReviewMessage:
    return LlmAiReviewMessage(episode_id=eid, tenant_id=TENANT, greenhouse_id=GH)


def _review(eid: str = EID, status: str = "pending", **kw) -> EpisodeAiReview:
    return EpisodeAiReview(
        episode_id=eid, tenant_id=TENANT, greenhouse_id=GH, status=status,
        requested_at=T0, created_at=T0, updated_at=kw.pop("updated_at", T0), **kw,
    )


async def _seed(factory, *extra, **episode_kw) -> None:
    await seed(
        factory, episode(id=EID, **episode_kw), chan("air_temp", quantity="air_temperature", unit="C"),
        *readings(["air_temp"]), *extra,
    )


async def _row(factory, eid: str = EID) -> EpisodeAiReview | None:
    async with factory() as db:
        return (
            await db.execute(select(EpisodeAiReview).where(EpisodeAiReview.episode_id == eid))
        ).scalar_one_or_none()


def _snapshot(row: EpisodeAiReview) -> dict:
    return {c.name: getattr(row, c.key) for c in EpisodeAiReview.__table__.columns}


async def _calls(factory) -> int:
    async with factory() as db:
        return await calls_today(db, tenant_id=TENANT)


async def _handle(factory, msg: LlmAiReviewMessage, gateway=None) -> None:
    async with factory() as db:
        await handle_llm_ai_review(msg, db, gateway=gateway)


async def test_consumer_runs_review_with_fake_provider(factory):
    await _seed(factory, _review())
    provider = RecordingProvider(json.dumps(ANSWER))
    await _handle(factory, _msg(), _gateway(provider))
    assert provider.calls == 1
    row = await _row(factory)
    assert (row.status, row.error) == ("reviewed", None)
    assert (row.verdict, row.confidence, row.evidence_refs) == ("plausible_fault", "medium", ["ev1"])
    assert await _calls(factory) == 1


async def test_consumer_makes_no_call_when_flag_off(factory, monkeypatch):
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", "false")
    await _seed(factory, _review())
    provider = RecordingProvider(json.dumps(ANSWER))
    await _handle(factory, _msg(), _gateway(provider))
    assert provider.calls == 0
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "ai_review_disabled")
    assert await _calls(factory) == 0


@pytest.mark.parametrize("status", ["reviewed", "failed"])
async def test_consumer_skips_row_that_is_not_pending(factory, status):
    answer = dict(verdict="cannot_tell", reason="old", confidence="low", evidence_refs=["ev1"])
    error = "daily_cap" if status == "failed" else None
    await _seed(factory, _review(status=status, error=error, evidence_hash="h" * 64, **answer))
    before = _snapshot(await _row(factory))
    provider = RecordingProvider(json.dumps(ANSWER))
    await _handle(factory, _msg(), _gateway(provider))
    assert provider.calls == 0
    assert _snapshot(await _row(factory)) == before
    assert await _calls(factory) == 0


async def test_consumer_without_row_does_nothing(factory):
    await _seed(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    await _handle(factory, _msg(), _gateway(provider))
    assert provider.calls == 0
    assert await _row(factory) is None


@pytest.mark.parametrize("case", ["not_reviewable", "not_found"])
async def test_consumer_marks_dropped_message_failed_not_reviewable(factory, caplog, case):
    # A pending row whose episode is not an alert card, or whose episode is gone for this greenhouse.
    if case == "not_reviewable":
        await _seed(factory, _review(), path="drift_watch")
    else:
        await seed(factory, episode(id=EID, greenhouse_id="gh_other"), _review())
    assert (await _row(factory)).status == "pending"
    provider = RecordingProvider(json.dumps(ANSWER))
    with caplog.at_level(logging.WARNING, logger="worker.llm_ai_review"):
        await _handle(factory, _msg(), _gateway(provider))  # does not raise: no retry
    assert provider.calls == 0
    assert await _calls(factory) == 0
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "not_reviewable")
    lines = [r.getMessage() for r in caplog.records if r.name == "worker.llm_ai_review"]
    assert len(lines) == 1 and EID in lines[0]
    assert ("AiReviewNotReviewable" if case == "not_reviewable" else "AiReviewNotFound") in lines[0]


async def test_consumer_transient_error_propagates_and_keeps_the_unit(factory):
    await _seed(factory, _review())
    gateway = _RaisingGateway(LlmTimeout("x"))
    with pytest.raises(LlmTimeout):
        await _handle(factory, _msg(), gateway)
    assert gateway.calls == 1
    row = await _row(factory)
    assert (row.status, row.error) == ("pending", None)
    assert await _calls(factory) == 1


async def test_terminal_failure_marks_row_failed(factory, caplog):
    await _seed(factory, _review())
    with caplog.at_level(logging.WARNING, logger="worker.llm_ai_review"):
        async with factory() as db:
            await _terminal_llm_ai_review(db, _msg(), "LlmTimeout: secret provider text", 4)
    row = await _row(factory)
    assert (row.status, row.error) == ("failed", "consumer_failed")
    lines = [r.getMessage() for r in caplog.records if r.name == "worker.llm_ai_review"]
    assert len(lines) == 1 and EID in lines[0]
    assert "secret provider text" not in lines[0]


@pytest.mark.parametrize("status", ["reviewed", "unknown", "failed"])
async def test_terminal_failure_does_not_overwrite_finished_row(factory, status):
    kw = dict(verdict="cannot_tell", reason="r", confidence="low", evidence_refs=["ev1"]) \
        if status == "reviewed" else {}
    if status == "unknown":
        kw = dict(unknown_reason="ungrounded_output:schema")
    if status == "failed":
        kw = dict(error="daily_cap")
    await _seed(factory, _review(status=status, **kw))
    before = _snapshot(await _row(factory))
    async with factory() as db:
        await _terminal_llm_ai_review(db, _msg(), "LlmTimeout", 4)
    after = await _row(factory)
    assert after.status == status
    assert _snapshot(after) == before


async def test_consumer_reuses_one_gateway(factory, monkeypatch):
    provider = RecordingProvider(json.dumps(ANSWER))
    built: list[LlmSettings] = []

    def counting_gateway(settings: LlmSettings) -> LlmGateway:
        built.append(settings)
        return _gateway(provider)

    monkeypatch.setattr(consumer, "LlmGateway", counting_gateway)
    monkeypatch.setattr(consumer, "_gateway", None)
    second = episode(id=EID2, onset_ts=T0, end_ts=T0 + dt.timedelta(hours=1), detected_ts=T0)
    await _seed(factory, _review(), second, _review(EID2))
    await _handle(factory, _msg())
    await _handle(factory, _msg(EID2))
    assert len(built) == 1
    assert provider.calls == 2
    assert (await _row(factory)).status == "reviewed"
    assert (await _row(factory, EID2)).status == "reviewed"


def test_worker_binds_llm_ai_review_with_the_llm_deadline(monkeypatch):
    from src.workers.main import build_bindings

    for name in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES"):
        monkeypatch.delenv(name, raising=False)
    by_name = {b.queue_name: b for b in build_bindings()}
    binding = by_name[LLM_AI_REVIEW_QUEUE]
    assert binding.schema is LlmAiReviewMessage
    assert binding.handler is handle_llm_ai_review
    assert binding.on_terminal_failure is _terminal_llm_ai_review
    assert binding.handler_timeout == by_name[LLM_EXPLAIN_QUEUE].handler_timeout


def test_invalid_llm_setting_error_names_llm_ai_review(monkeypatch, caplog):
    from src.workers.main import build_bindings

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "abc")
    with caplog.at_level(logging.WARNING, logger="worker.main"):
        names = [b.queue_name for b in build_bindings()]
    assert LLM_AI_REVIEW_QUEUE not in names
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and r.name == "worker.main"]
    assert len(errors) == 1 and LLM_AI_REVIEW_QUEUE in errors[0].getMessage()
