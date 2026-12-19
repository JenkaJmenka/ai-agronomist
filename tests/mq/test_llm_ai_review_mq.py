"""llm.ai_review queue topology and LlmAiReviewMessage contract (ADR-085 section 5.2)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from src.config import MQ_RETRY_DELAY_MS
from src.mq.schemas import LlmAiReviewMessage
from src.mq.topology import LLM_AI_REVIEW_QUEUE, LLM_MAP_QUEUE, MAIN_QUEUES, declare_topology


def _msg(**over):
    data = dict(episode_id="ep-1", tenant_id="t1", greenhouse_id="g1")
    data.update(over)
    return LlmAiReviewMessage(**data)


@pytest.mark.asyncio
async def test_queue_is_declared_with_retry_and_dlq():
    calls = []

    async def declare_queue(name, **kwargs):
        calls.append((name, kwargs))
        q = MagicMock()
        q.bind = AsyncMock()
        return q

    channel = MagicMock()
    channel.declare_exchange = AsyncMock(return_value=MagicMock())
    channel.declare_queue = declare_queue

    await declare_topology(channel)

    assert LLM_AI_REVIEW_QUEUE == "llm.ai_review"
    # Declared after llm.map.
    assert MAIN_QUEUES.index(LLM_AI_REVIEW_QUEUE) == MAIN_QUEUES.index(LLM_MAP_QUEUE) + 1
    by_name = {n: kw for n, kw in calls}
    assert "llm.ai_review" in by_name
    retry = by_name["llm.ai_review.retry"]
    assert retry["arguments"]["x-dead-letter-routing-key"] == "llm.ai_review"
    assert retry["arguments"]["x-message-ttl"] == MQ_RETRY_DELAY_MS
    assert "llm.ai_review.dlq" in by_name


def test_message_roundtrip_carries_ids_only():
    m = _msg()
    assert LlmAiReviewMessage.model_validate_json(m.model_dump_json()) == m
    assert m.schema_version == 1
    assert set(m.model_dump()) == {"episode_id", "tenant_id", "greenhouse_id", "schema_version"}


def test_message_rejects_bad_episode_id():
    with pytest.raises(ValidationError):
        _msg(episode_id="")
    with pytest.raises(ValidationError):
        _msg(episode_id="x" * 37)
    assert _msg(episode_id="x" * 36).episode_id == "x" * 36
