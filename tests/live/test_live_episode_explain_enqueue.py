"""LiveEpisodeSink enqueues an explanation after an `opened` write persists (ADR-018 §7.3, ADR-024 §2)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm import explain_enqueue
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation
from src.live.enrichment import RuleDecision
from src.live.episode_store import LiveEpisodeSink
from src.mq.topology import LLM_EXPLAIN_QUEUE

T0 = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
TENANT, GH = "t-live", "gh-live"


def _decision() -> RuleDecision:
    return RuleDecision(
        is_anomaly=True, fault_type="temp_band_high", affected_sensors=("temperature",),
        detectors=("statistical",), reasoning="r",
    )


@pytest_asyncio.fixture
async def factory(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'live.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sm = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    with patch("src.db.session.AsyncSessionLocal", sm):
        yield sm
    await engine.dispose()


@pytest.fixture
def published(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    calls = []

    async def fake(routing_key, payload, *, attempt=0):
        calls.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", fake)
    return calls


async def _explanations(sm):
    async with sm() as s:
        return list((await s.execute(select(EpisodeExplanation))).scalars())


def _sink() -> LiveEpisodeSink:
    return LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)


async def test_open_enqueues_once_after_commit(factory, published, monkeypatch):
    visible: list[bool] = []
    inner = published

    async def check(routing_key, payload, *, attempt=0):
        async with factory() as s:  # the episode and its pending row are committed already
            ep = (await s.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == payload.episode_id))).scalar_one_or_none()
            ex = (await s.execute(select(EpisodeExplanation).where(EpisodeExplanation.episode_id == payload.episode_id))).scalar_one_or_none()
        visible.append(ep is not None and ex is not None and ex.status == "pending")
        inner.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", check)
    sink = _sink()
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    sink.extended("seq-1", T0 + timedelta(seconds=10), _decision(), None)
    sink.closed("seq-1", T0 + timedelta(seconds=20))
    await sink.aclose()
    assert visible == [True]
    assert [(q, m.episode_id, m.reason) for q, m in inner] == [(LLM_EXPLAIN_QUEUE, "seq-1", "live")]
    assert [r.episode_id for r in await _explanations(factory)] == ["seq-1"]


async def test_enqueue_failure_does_not_break_scoring(factory, published, caplog, monkeypatch):
    async def boom(*_a, **_k):
        raise RuntimeError("enqueue exploded")

    monkeypatch.setattr("src.api.services.llm.explain_enqueue.enqueue_explanations", boom)
    sink = _sink()
    with caplog.at_level(logging.WARNING):
        sink.opened("seq-1", T0, _decision(), None)
        await sink.aclose()
        sink.extended("seq-1", T0 + timedelta(seconds=10), _decision(), None)
        await sink.aclose()
    assert "explain enqueue failed" in caplog.text
    async with factory() as s:  # the episode write itself still happened
        assert [r.id for r in (await s.execute(select(AnomalyEpisodeRecord))).scalars()] == ["seq-1"]


async def test_no_enqueue_when_opened_write_not_persisted(factory, published):
    async with factory() as s:
        s.add(AnomalyEpisodeRecord(
            id="upload-id", tenant_id=TENANT, greenhouse_id=GH, channel="temperature", detector="statistical",
            fault_type="temp_band_high", onset_ts=T0, end_ts=T0 + timedelta(minutes=5), detected_ts=T0,
            severity="warning", is_ongoing=False, path="upload",
        ))
        await s.commit()
    sink = _sink()
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    assert published == []
    assert await _explanations(factory) == []
