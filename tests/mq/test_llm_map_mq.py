"""llm.map queue topology and LlmMapMessage contract (ADR-041 section 5.1)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from src.config import MQ_RETRY_DELAY_MS
from src.mq.schemas import LlmMapMessage
from src.mq.topology import LLM_MAP_QUEUE, declare_topology


def _msg(**over):
    data = dict(run_id="0123456789abcdef0123456789abcdef", tenant_id="t1", greenhouse_id="g1")
    data.update(over)
    return LlmMapMessage(**data)


@pytest.mark.asyncio
async def test_declare_topology_declares_retry_and_dlq_for_llm_map():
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

    assert LLM_MAP_QUEUE == "llm.map"
    by_name = {n: kw for n, kw in calls}
    assert "llm.map" in by_name
    retry = by_name["llm.map.retry"]
    assert retry["arguments"]["x-dead-letter-routing-key"] == "llm.map"
    assert retry["arguments"]["x-message-ttl"] == MQ_RETRY_DELAY_MS
    assert "llm.map.dlq" in by_name


def test_message_roundtrip():
    m = _msg()
    assert LlmMapMessage.model_validate_json(m.model_dump_json()) == m
    assert m.schema_version == 1
    assert set(m.model_dump()) == {"run_id", "tenant_id", "greenhouse_id", "schema_version"}


def test_message_rejects_run_id_longer_than_36():
    with pytest.raises(ValidationError):
        _msg(run_id="x" * 37)
    assert _msg(run_id="x" * 36).run_id == "x" * 36


def test_message_rejects_empty_run_id():
    with pytest.raises(ValidationError):
        _msg(run_id="")
