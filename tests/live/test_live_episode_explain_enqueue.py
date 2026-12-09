"""LiveEpisodeSink enqueues an explanation after an `opened` write persists (ADR-018 §7.3, ADR-024 §2)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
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


# ---------------------------------------------------------------------------
# ADR-031 §8: review-f1 S4, S5 (live part), N7
# ---------------------------------------------------------------------------


def _upload_row_on_live_key(**overrides) -> AnomalyEpisodeRecord:
    """A path='upload' row holding the conflict key a live episode opened at T0 would use."""
    fields = dict(
        id="upload-id", tenant_id=TENANT, greenhouse_id=GH, channel="temperature", detector="statistical",
        fault_type="temp_band_high", onset_ts=T0, end_ts=T0 + timedelta(minutes=5), detected_ts=T0,
        severity="warning", is_ongoing=False, path="upload",
    )
    fields.update(overrides)
    return AnomalyEpisodeRecord(**fields)


def _fail_first_writes(sink: LiveEpisodeSink, failures: int) -> list[str]:
    """Make the sink's first ``failures`` writes raise; later writes run the real upsert."""
    real_write = sink._write
    calls: list[str] = []

    async def write(values):
        calls.append(values["id"])
        if len(calls) <= failures:
            raise RuntimeError("opened write exploded")
        return await real_write(values)

    sink._write = write
    return calls


async def _wait_until(predicate, *, timeout: float = 2.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if await predicate():
            return True
        await asyncio.sleep(0.02)
    return await predicate()


async def test_opened_write_error_then_extended_enqueues_once(factory, published):
    sink = _sink()
    writes = _fail_first_writes(sink, failures=1)
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    # The opened write raised: no row, no message, and the seq still awaits a persisted write.
    assert writes == ["seq-1"]
    assert published == []
    assert "seq-1" in sink._awaiting_open_write
    sink.extended("seq-1", T0 + timedelta(seconds=10), _decision(), None)
    await sink.aclose()
    sink.closed("seq-1", T0 + timedelta(seconds=20))
    await sink.aclose()
    assert writes == ["seq-1", "seq-1", "seq-1"]
    assert [(q, m.episode_id, m.reason) for q, m in published] == [(LLM_EXPLAIN_QUEUE, "seq-1", "live")]
    assert [(r.episode_id, r.status) for r in await _explanations(factory)] == [("seq-1", "pending")]
    async with factory() as s:
        rows = list((await s.execute(select(AnomalyEpisodeRecord))).scalars())
    assert [(r.id, r.is_ongoing) for r in rows] == [("seq-1", False)]


@pytest.mark.parametrize("closed_write_raises", [False, True], ids=["closed-write-ok", "closed-write-raises"])
async def test_closed_clears_the_opened_flag(factory, published, closed_write_raises):
    sink = _sink()
    writes = _fail_first_writes(sink, failures=2 if closed_write_raises else 1)
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    assert sink._awaiting_open_write == {"seq-1"}  # the raised opened write kept the flag
    sink.closed("seq-1", T0 + timedelta(seconds=20))
    await sink.aclose()
    assert writes == ["seq-1", "seq-1"]
    assert sink._awaiting_open_write == set()


async def test_write_owned_by_another_path_never_calls_enqueue(factory, published, monkeypatch):
    async with factory() as s:
        s.add(_upload_row_on_live_key())
        await s.commit()
    spy_calls: list[list[str]] = []

    async def spy(db, *, episode_ids, **_kw):
        spy_calls.append(list(episode_ids))

    monkeypatch.setattr("src.api.services.llm.explain_enqueue.enqueue_explanations", spy)
    sink = _sink()
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    assert "seq-1" in sink._unpersisted  # the write returned False: the key belongs to the upload row
    assert spy_calls == []
    # Control: an episode on a free conflict key does reach the spy, so the spy is wired.
    sink.opened("seq-2", T0 + timedelta(hours=1), _decision(), None)
    await sink.aclose()
    assert spy_calls == [["seq-2"]]


async def test_slow_publish_does_not_block_episode_writes(factory, published, monkeypatch):
    monkeypatch.setenv("LLM_PUBLISH_TIMEOUT_SECONDS", "60")
    started, release = asyncio.Event(), asyncio.Event()

    async def slow(routing_key, payload, *, attempt=0):
        started.set()
        await release.wait()
        published.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", slow)
    sink = _sink()
    extended_ts = T0 + timedelta(seconds=10)

    async def end_ts_extended() -> bool:
        async with factory() as s:
            row = (await s.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == "seq-1"))).scalar_one_or_none()
        return row is not None and row.end_ts.replace(tzinfo=timezone.utc) == extended_ts

    try:
        sink.opened("seq-1", T0, _decision(), None)
        await asyncio.wait_for(started.wait(), 5)
        sink.extended("seq-1", extended_ts, _decision(), None)
        seen = await _wait_until(end_ts_extended)
        assert not release.is_set() and published == []  # the publish is still blocked
        assert seen, "the extended write did not land while the explain publish was blocked"
    finally:
        release.set()
        await sink.aclose()
    assert [(q, m.episode_id) for q, m in published] == [(LLM_EXPLAIN_QUEUE, "seq-1")]


async def test_aclose_cancels_an_explain_task_that_outlives_the_bound(factory, published, monkeypatch, caplog):
    monkeypatch.setenv("LLM_PUBLISH_TIMEOUT_SECONDS", "60")
    monkeypatch.setattr("src.live.episode_store._DRAIN_TIMEOUT_SECONDS", 0.2)
    started = asyncio.Event()
    cancelled: list[bool] = []

    async def never(routing_key, payload, *, attempt=0):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    monkeypatch.setattr(explain_enqueue, "publish_json", never)
    sink = _sink()
    sink.opened("seq-1", T0, _decision(), None)
    await asyncio.wait_for(started.wait(), 5)
    assert len(sink._explain_tasks) == 1
    task = next(iter(sink._explain_tasks))
    with caplog.at_level(logging.WARNING, logger="src.live.episode_store"):
        await asyncio.wait_for(sink.aclose(), 5)
    assert task.done() and task.cancelled()
    assert cancelled == [True]
    assert sink._explain_tasks == set()
    assert any(
        r.levelno == logging.WARNING and "explain enqueue(s) cancelled" in r.getMessage()
        for r in caplog.records
    ), caplog.text


async def test_sqlite_guard_not_held_while_publishing(factory, published, monkeypatch):
    events: list[str] = []
    depth = 0

    @asynccontextmanager
    async def guard():
        nonlocal depth
        depth += 1
        events.append("guard-enter")
        try:
            yield
        finally:
            depth -= 1
            events.append("guard-exit")

    async def publish(routing_key, payload, *, attempt=0):
        events.append(f"publish held={depth > 0}")
        published.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", publish)
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH, write_guard=guard)
    real_write = sink._write

    async def write(values):
        events.append("write-start")
        try:
            return await real_write(values)
        finally:
            events.append("write-end")

    sink._write = write
    sink.opened("seq-1", T0, _decision(), None)
    await sink.aclose()
    assert events == [
        "write-start", "guard-enter", "guard-exit", "write-end",  # the episode upsert
        "guard-enter", "guard-exit",  # enqueue_explanations' pending-row phase
        "publish held=False",
    ]
    assert [(q, m.episode_id) for q, m in published] == [(LLM_EXPLAIN_QUEUE, "seq-1")]
    assert [(r.episode_id, r.status) for r in await _explanations(factory)] == [("seq-1", "pending")]
