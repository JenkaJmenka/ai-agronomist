"""enqueue_explanations: pending rows committed before publish, caps, ownership (ADR-018 §7.3)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.schemas.sensor_data import AnomalyEpisodeSchema
from src.api.services.anomaly_episode_writer import persist_upload_episodes
from src.api.services.llm import explain_enqueue
from src.api.services.llm.explain_enqueue import enqueue_explanations
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE

TENANT = "tenant_a"
OTHER = "tenant_b"
GH = "gh_1"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'enq.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(factory):
    async with factory() as session:
        yield session


@pytest.fixture
def llm_on(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")


class FakePublisher:
    def __init__(self, fail_for=()):
        self.calls: list[tuple[str, LlmExplainMessage]] = []
        self.fail_for = set(fail_for)

    async def __call__(self, routing_key, payload, *, attempt=0):
        if payload.episode_id in self.fail_for:
            raise ConnectionError("broker down")
        self.calls.append((routing_key, payload))


@pytest.fixture
def pub(monkeypatch):
    p = FakePublisher()
    monkeypatch.setattr(explain_enqueue, "publish_json", p)
    return p


def _episode(eid, *, tenant=TENANT, severity="warning", onset_min=0, path="upload", channel="air_temp"):
    onset = T0 + timedelta(minutes=onset_min)
    return AnomalyEpisodeRecord(
        id=eid, tenant_id=tenant, greenhouse_id=GH, channel=channel, detector="statistical",
        fault_type="band_breach", onset_ts=onset, end_ts=onset + timedelta(minutes=5), detected_ts=onset,
        severity=severity, is_ongoing=False, path=path,
    )


async def _explanations(factory) -> dict[str, EpisodeExplanation]:
    async with factory() as s:
        return {r.episode_id: r for r in (await s.execute(select(EpisodeExplanation))).scalars()}


async def _seed(db, *rows):
    db.add_all(rows)
    await db.commit()


async def _enqueue(db, ids, reason="upload", tenant=TENANT):
    await enqueue_explanations(db, tenant_id=tenant, greenhouse_id=GH, episode_ids=ids, reason=reason)


async def test_disabled_inserts_and_publishes_nothing(db, factory, pub, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "false")
    await _seed(db, _episode("e1"))
    await _enqueue(db, ["e1"])
    assert pub.calls == []
    assert await _explanations(factory) == {}


async def test_pending_row_committed_before_publish(db, factory, llm_on, monkeypatch):
    seen: list[str | None] = []

    async def fake(routing_key, payload, *, attempt=0):
        async with factory() as fresh:
            row = (await fresh.execute(
                select(EpisodeExplanation).where(EpisodeExplanation.episode_id == payload.episode_id)
            )).scalar_one_or_none()
        seen.append(row.status if row else None)
        assert routing_key == LLM_EXPLAIN_QUEUE

    monkeypatch.setattr(explain_enqueue, "publish_json", fake)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    await _enqueue(db, ["e1", "e2"], reason="live")
    assert seen == ["pending", "pending"]


async def test_upload_cap_keeps_most_severe(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "1")
    await _seed(db, _episode("warn", severity="warning"), _episode("urgent", severity="urgent", onset_min=10))
    await _enqueue(db, ["urgent", "warn"])  # caller passes priority order
    assert set(await _explanations(factory)) == {"urgent"}
    assert [m.episode_id for _, m in pub.calls] == ["urgent"]


async def test_daily_cap_per_tenant(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "2")
    await _seed(
        db, _episode("a1"), _episode("a2", onset_min=1), _episode("a3", onset_min=2),
        _episode("b1", tenant=OTHER), _episode("b2", tenant=OTHER, onset_min=1),
    )
    await _enqueue(db, ["a1", "a2", "a3"])
    await _enqueue(db, ["b1", "b2"], tenant=OTHER)
    assert set(await _explanations(factory)) == {"a1", "a2", "b1", "b2"}
    # The cap is spent: a later enqueue for the same tenant gets nothing.
    await _seed(db, _episode("a4", onset_min=3))
    await _enqueue(db, ["a4"], reason="live")
    assert "a4" not in await _explanations(factory)


async def test_publish_failure_marks_failed(db, factory, llm_on, monkeypatch):
    pub = FakePublisher(fail_for={"e1"})
    monkeypatch.setattr(explain_enqueue, "publish_json", pub)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    await _enqueue(db, ["e1", "e2"])  # must not raise
    rows = await _explanations(factory)
    assert (rows["e1"].status, rows["e1"].error) == ("failed", "publish_failed")
    assert rows["e2"].status == "pending"
    assert [m.episode_id for _, m in pub.calls] == ["e2"]


async def test_second_enqueue_is_noop(db, factory, pub, llm_on):
    await _seed(db, _episode("e1"))
    await _enqueue(db, ["e1"])
    await _enqueue(db, ["e1"])
    assert len(pub.calls) == 1
    assert len(await _explanations(factory)) == 1


async def test_other_tenants_episode_gets_no_row(db, factory, pub, llm_on):
    await _seed(db, _episode("x1", tenant=OTHER))
    await _enqueue(db, ["x1"])
    assert pub.calls == [] and await _explanations(factory) == {}


def _ep(start_min, *, severity="warning", channel="temperature"):
    s, e = T0 + timedelta(minutes=start_min), T0 + timedelta(minutes=start_min + 5)
    return AnomalyEpisodeSchema(
        channel=channel, detector="spike_mad", start_ts=s.isoformat(), end_ts=e.isoformat(),
        duration_seconds=300.0, peak_score=0.5, sample_count=3, severity=severity,
        detected_ts=None, is_ongoing=False,
    )


async def test_upload_skips_rows_owned_by_another_path(db, factory, pub, llm_on):
    first, second = _ep(0), _ep(60, severity="critical")
    live = AnomalyEpisodeRecord(
        id="live-id", tenant_id=TENANT, greenhouse_id=GH, channel="temperature", detector="spike_mad",
        fault_type="spike", onset_ts=T0, end_ts=T0 + timedelta(minutes=5), detected_ts=T0,
        severity="unclassified", is_ongoing=False, path="live",
    )
    await _seed(db, live)
    ids = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=[first, second])
    assert len(ids) == 1 and ids[0] != "live-id"
    row = (await db.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == ids[0]))).scalar_one()
    assert row.path == "upload"
    await db.commit()
    await _enqueue(db, ids)
    rows = await _explanations(factory)
    assert set(rows) == set(ids) and "live-id" not in rows


async def test_upload_ids_ordered_most_severe_first_and_stable_on_reupload(db):
    eps = [_ep(0, severity="warning"), _ep(60, severity="urgent"), _ep(120, severity="critical")]
    ids = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=eps)
    await db.commit()
    sev = {
        r.id: r.severity for r in (await db.execute(select(AnomalyEpisodeRecord))).scalars()
    }
    assert [sev[i] for i in ids] == ["urgent", "critical", "warning"]
    again = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=eps)
    assert again == ids  # the existing rows' ids
