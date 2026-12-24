"""run_ai_review: flag, call, hash skip, daily cap, refusals (ADR-085 §5.1, §5.2).

Every call goes through ``LlmGateway(provider=...)`` with a fake provider; no
network. The real path is used otherwise: a persisted ``anomaly_episodes`` row
-> ``build_f1_evidence`` (with ``repeats``) -> gateway (egress guard) -> fake.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from src.api.services.ai_review_service import AiReviewNotFound, AiReviewNotReviewable, run_ai_review
from src.api.services.llm.ai_review import PROMPT_VERSION
from src.api.services.llm.errors import EgressViolation, LlmTimeout
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import evidence_hash
from src.api.services.llm.usage import calls_today
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.db.models import EpisodeAiReview
from tests.fixtures.llm.f1_harness import (
    GH,
    MAX_SERIES_LEN,
    ONSET,
    TENANT,
    RecordingProvider,
    chan,
    episode,
    llm_env,
    make_factory,
    readings,
    seed,
)

EID = "ep-air-1"
DAY = dt.timedelta(days=1)
ANSWER = {"verdict": "plausible_fault", "reason": "The reading stayed flat for an hour.",
          "confidence": "medium", "evidence_refs": ["ev1"]}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    llm_env(monkeypatch)
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", "true")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine, fac = await make_factory(tmp_path / "air.db")
    yield fac
    await engine.dispose()


async def _nosleep(_):
    return None


def _gateway(provider) -> LlmGateway:
    # enabled=True on the gateway itself: only the service's own flag check can stop the call.
    s = LlmSettings(enabled=True, pseudonym_key="k", max_series_len=MAX_SERIES_LEN, max_retries=0)
    return LlmGateway(s, provider=provider, sleep=_nosleep)


def _neighbour(eid: str, days: int):
    on = ONSET - days * DAY
    return episode(id=eid, onset_ts=on, end_ts=on + dt.timedelta(hours=1), detected_ts=on)


async def _seed_base(factory, **kw):
    await seed(
        factory, episode(id=EID, **kw), chan("air_temp", quantity="air_temperature", unit="C"),
        *readings(["air_temp"]), _neighbour("ep-air-2", 20),
    )


async def _run(factory, provider, eid: str = EID) -> EpisodeAiReview:
    async with factory() as db:
        return await run_ai_review(db, episode_id=eid, tenant_id=TENANT, greenhouse_id=GH,
                                   gateway=_gateway(provider))


async def _rows(factory) -> list[EpisodeAiReview]:
    async with factory() as db:
        return list((await db.execute(select(EpisodeAiReview))).scalars())


async def _calls(factory) -> int:
    async with factory() as db:
        return await calls_today(db, tenant_id=TENANT)


@pytest.mark.parametrize(
    "llm_enabled, review_enabled", [("true", "false"), ("false", "true"), ("false", "false")]
)
async def test_disabled_flag_makes_no_call(factory, monkeypatch, llm_enabled, review_enabled):
    monkeypatch.setenv("LLM_ENABLED", llm_enabled)
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", review_enabled)
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    row = await _run(factory, provider)
    assert provider.calls == 0
    assert (row.status, row.error) == ("failed", "ai_review_disabled")
    assert row.verdict is None and row.evidence_hash is None
    assert [r.episode_id for r in await _rows(factory)] == [EID]
    assert await _calls(factory) == 0


async def test_reviewed_answer_is_saved(factory):
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    row = await _run(factory, provider)
    assert provider.calls == 1
    req = provider.requests[0]
    assert req.task == "ai_review" and req.output_schema.__name__ == "AiReviewVerdict"
    assert row.status == "reviewed" and row.error is None and row.unknown_reason is None
    assert (row.verdict, row.reason, row.confidence, row.evidence_refs) == (
        "plausible_fault", ANSWER["reason"], "medium", ["ev1"])
    assert (row.provider, row.model, row.prompt_version) == ("anthropic", "fake-model", PROMPT_VERSION)
    assert (row.input_tokens, row.output_tokens, row.latency_ms) == (10, 5, 3)
    assert row.raw_output is None
    assert (row.tenant_id, row.greenhouse_id) == (TENANT, GH)
    assert row.requested_at is not None
    # The evidence sent is stored, with the repeats item, and the hash is of those exact bytes.
    assert row.evidence["repeats"] is not None
    assert row.evidence["repeats"]["same_detector"]["count"] == 1
    assert row.evidence_hash == evidence_hash(req.payload_json)
    assert json.loads(req.payload_json)["repeats"] == row.evidence["repeats"]
    assert await _calls(factory) == 1


async def test_unknown_ref_answer_is_saved_as_unknown(factory):
    await _seed_base(factory)
    raw = json.dumps({**ANSWER, "evidence_refs": ["ev1", "ev99"]})
    row = await _run(factory, RecordingProvider(raw))
    assert (row.status, row.unknown_reason) == ("unknown", "ungrounded_output:unknown_evidence_ref")
    assert row.verdict is None and row.reason is None and row.raw_output == raw


async def test_schema_error_is_unknown_with_raw_kept(factory):
    await _seed_base(factory)
    raw = '{"verdict": "probably the heater"}'
    provider = RecordingProvider(raw)
    row = await _run(factory, provider)
    assert provider.calls == 1
    assert (row.status, row.unknown_reason) == ("unknown", "ungrounded_output:schema")
    assert row.raw_output == raw
    assert row.verdict is None and row.reason is None and row.confidence is None
    assert row.evidence_hash and row.evidence["repeats"] is not None
    assert (row.model, row.prompt_version) == ("fake-model", PROMPT_VERSION)
    # The same evidence again restores the unknown answer without a second call.
    row2 = await _run(factory, provider)
    assert provider.calls == 1 and row2.status == "unknown"


async def test_same_evidence_twice_makes_one_call(factory):
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    first = await _run(factory, provider)
    second = await _run(factory, provider)
    assert provider.calls == 1
    assert second.status == "reviewed" and second.verdict == "plausible_fault"
    assert second.evidence_hash == first.evidence_hash
    assert await _calls(factory) == 1
    assert len(await _rows(factory)) == 1


async def test_new_repeat_changes_hash_and_calls_again(factory):
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    first = await _run(factory, provider)
    assert first.evidence["repeats"]["same_detector"]["count"] == 1
    # Another episode of the same detector on the same channel, inside the window.
    await seed(factory, _neighbour("ep-air-3", 40))
    second = await _run(factory, provider)
    assert provider.calls == 2
    assert second.evidence["repeats"]["same_detector"]["count"] == 2
    assert second.evidence_hash != first.evidence_hash
    # Only the repeats item changed: the F1 hash (without repeats) is the same for both packs.
    assert {k: v for k, v in first.evidence.items() if k != "repeats"} == {
        k: v for k, v in second.evidence.items() if k != "repeats"}
    assert len(await _rows(factory)) == 1


async def test_daily_cap_refuses_without_call(factory, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "0")
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    row = await _run(factory, provider)
    assert provider.calls == 0
    assert (row.status, row.error) == ("failed", "daily_cap")
    assert row.evidence_hash is None


async def test_llm_disabled_on_gateway_gives_the_unit_back(factory):
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    gateway = LlmGateway(LlmSettings(enabled=False, pseudonym_key="k"), provider=provider, sleep=_nosleep)
    async with factory() as db:
        row = await run_ai_review(db, episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, gateway=gateway)
    assert provider.calls == 0
    assert (row.status, row.error) == ("failed", "llm_disabled")
    assert await _calls(factory) == 0


async def test_not_found_and_not_reviewable(factory):
    await seed(
        factory,
        episode(id="ep-drift", path="drift_watch"),
        episode(id="ep-synth", source=f"{SYNTHETIC_SOURCE_PREFIX}stuck_fault",
                onset_ts=ONSET - DAY, end_ts=ONSET - DAY + dt.timedelta(hours=1), detected_ts=ONSET - DAY),
    )
    provider = RecordingProvider(json.dumps(ANSWER))
    with pytest.raises(AiReviewNotFound):
        await _run(factory, provider, "no-such-episode")
    # Another tenant's id is not found either.
    async with factory() as db:
        with pytest.raises(AiReviewNotFound):
            await run_ai_review(db, episode_id="ep-drift", tenant_id="other", greenhouse_id=GH,
                                gateway=_gateway(provider))
    with pytest.raises(AiReviewNotReviewable):
        await _run(factory, provider, "ep-drift")
    with pytest.raises(AiReviewNotReviewable):
        await _run(factory, provider, "ep-synth")
    assert provider.calls == 0
    assert await _rows(factory) == []


class _RaisingGateway:
    """A gateway whose ``complete`` raises the given error; no provider is reached."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def complete(self, request, *, tenant_id, greenhouse_id):
        self.calls += 1
        raise self.exc


async def test_egress_violation_gives_the_unit_back(factory):
    await _seed_base(factory)
    gateway = _RaisingGateway(EgressViolation("x"))
    async with factory() as db:
        row = await run_ai_review(db, episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, gateway=gateway)
    assert gateway.calls == 1
    assert (row.status, row.error) == ("failed", "egress_violation")
    assert row.verdict is None
    # No provider call was made: the reserved unit is given back.
    assert await _calls(factory) == 0


async def test_transient_error_leaves_row_pending_and_unit_spent(factory):
    # Pins today's behaviour (ADR-085 section 12, C1): a transient error propagates so the queue
    # retries; the row stays pending and the unit is kept, as F1 keeps it.
    await _seed_base(factory)
    gateway = _RaisingGateway(LlmTimeout("x"))
    async with factory() as db:
        with pytest.raises(LlmTimeout):
            await run_ai_review(db, episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, gateway=gateway)
    assert gateway.calls == 1
    rows = await _rows(factory)
    assert len(rows) == 1
    row = rows[0]
    assert (row.episode_id, row.status, row.error) == (EID, "pending", None)
    assert row.verdict is None and row.evidence_hash is None
    assert await _calls(factory) == 1


async def test_hash_without_answer_calls_again(factory):
    # ADR-085 section 12, Q2: a stored hash without an answer is not restored; the provider is called again.
    await _seed_base(factory)
    provider = RecordingProvider(json.dumps(ANSWER))
    first = await _run(factory, provider)
    assert first.status == "reviewed" and first.verdict == "plausible_fault"
    assert provider.calls == 1
    async with factory() as db:
        await db.execute(
            update(EpisodeAiReview)
            .where(EpisodeAiReview.episode_id == EID)
            .values(verdict=None, reason=None, confidence=None, evidence_refs=None, unknown_reason=None)
        )
        await db.commit()
    cleared = (await _rows(factory))[0]
    assert cleared.evidence_hash == first.evidence_hash
    assert cleared.verdict is None and cleared.unknown_reason is None
    second = await _run(factory, provider)
    assert provider.calls == 2
    assert second.status == "reviewed" and second.verdict == "plausible_fault"
    assert second.evidence_hash == first.evidence_hash
    assert len(await _rows(factory)) == 1
