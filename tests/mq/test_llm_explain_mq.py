"""llm.explain queue topology and LlmExplainMessage contract (ADR-018 §7.3)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from src.config import MQ_RETRY_DELAY_MS
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import MAIN_QUEUES, declare_topology


def _msg(**over):
    data = dict(
        episode_id="ep-1", tenant_id="t1", greenhouse_id="g1", reason="upload"
    )
    data.update(over)
    return LlmExplainMessage(**data)


def test_llm_queues_are_last():
    assert MAIN_QUEUES[-3:] == ("llm.explain", "llm.map", "llm.ai_review")
    assert MAIN_QUEUES[:-3] == (
        "upload.prepare",
        "upload.portions",
        "upload.finalize",
        "training.online",
        "training.retrain",
    )


@pytest.mark.asyncio
async def test_declare_topology_declares_retry_and_dlq_for_llm_explain():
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

    by_name = {n: kw for n, kw in calls}
    assert "llm.explain" in by_name
    retry = by_name["llm.explain.retry"]
    assert retry["arguments"]["x-dead-letter-routing-key"] == "llm.explain"
    assert retry["arguments"]["x-message-ttl"] == MQ_RETRY_DELAY_MS
    assert "llm.explain.dlq" in by_name


def test_message_roundtrip():
    m = _msg(reason="live")
    assert LlmExplainMessage.model_validate_json(m.model_dump_json()) == m
    assert m.schema_version == 1


def test_message_rejects_bad_reason():
    with pytest.raises(ValidationError):
        _msg(reason="manual")


def test_message_rejects_episode_id_longer_than_36():
    with pytest.raises(ValidationError):
        _msg(episode_id="x" * 37)
    assert _msg(episode_id="x" * 36).episode_id == "x" * 36
