"""Stale pending reaper (ADR-031 section 9, review-f1 N5)."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm import pending_reaper
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.pending_reaper import STALE_PENDING_ERROR, pending_reaper_loop, reap_stale_pending
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmResponse
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, SiteChannel
from src.mq.schemas import LlmExplainMessage
from src.workers.llm_explain_consumer import handle_llm_explain

TENANT = "tenant_a"
OTHER = "tenant_b"
GH = "gh_1"
MAX_AGE = 600
ONSET = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
OLD_UPDATED = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)

GROUNDED = json.dumps({
    "status": "explained",
    "likely_cause": {"code": "sensor_fault", "label": "Sensor drift", "confidence": "low"},
    "hypotheses": [{"code": "sensor_fault", "label": "Sensor drift", "confidence": "low",
                    "supports": ["ev1"], "contradicts": []}],
    "missing_data": [], "checks": [{"step": "Compare with a handheld reading", "kind": "compare"}],
    "unknown_reason": None,
})


class FakeProvider:
    name = "anthropic"

    def __init__(self):
        self.calls = 0

    async def complete(self, req):
        self.calls += 1
        return LlmResponse(
            parsed=None, raw_text=GROUNDED, provider="anthropic", model="fake-model",
            input_tokens=1, output_tokens=1, latency_ms=1, finish_reason="end_turn",
        )


async def _nosleep(_):
    return None


@pytest_asyncio.fixture
async def sm(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PENDING_MAX_AGE_SECONDS", str(MAX_AGE))
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'reap.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    with patch("src.db.session.AsyncSessionLocal", factory):
        yield factory
    await engine.dispose()


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _add(sm, eid, *, status="pending", age_s=MAX_AGE * 2, tenant=TENANT, error=None):
    created = _now() - timedelta(seconds=age_s)
    async with sm() as s:
        n = len((await s.execute(select(AnomalyEpisodeRecord.id))).all())
        onset = ONSET + timedelta(hours=n)  # unique per episode (natural-key constraint)
        s.add(AnomalyEpisodeRecord(
            id=eid, tenant_id=tenant, greenhouse_id=GH, channel="air_temp", detector="statistical",
            fault_type="band_breach", onset_ts=onset, end_ts=onset + timedelta(minutes=30), detected_ts=onset,
            severity="warning", is_ongoing=False, path="upload", channels=["air_temp"],
            detectors=["statistical"], peak_score=0.7,
        ))
        s.add(EpisodeExplanation(
            episode_id=eid, tenant_id=tenant, greenhouse_id=GH, status=status, error=error,
            created_at=created, updated_at=OLD_UPDATED,
        ))
        await s.commit()


async def _rows(sm) -> dict[str, EpisodeExplanation]:
    async with sm() as s:
        return {r.episode_id: r for r in (await s.execute(select(EpisodeExplanation))).scalars()}


def _naive(ts: datetime) -> datetime:
    return ts.replace(tzinfo=None) if ts.tzinfo else ts


async def test_stale_pending_is_marked_failed(sm):
    await _add(sm, "old")
    assert await reap_stale_pending() == 1
    row = (await _rows(sm))["old"]
    assert (row.status, row.error) == ("failed", STALE_PENDING_ERROR)
    assert STALE_PENDING_ERROR == "stale_pending"
    # A second run finds nothing left to reap.
    assert await reap_stale_pending() == 0


async def test_fresh_pending_and_other_statuses_untouched(sm):
    await _add(sm, "young", age_s=10)
    await _add(sm, "explained", status="explained")
    await _add(sm, "unknown", status="unknown")
    await _add(sm, "failed", status="failed", error="publish_failed")
    await _add(sm, "stale")  # the one row that must change, so the run is not vacuous
    before = await _rows(sm)

    assert await reap_stale_pending() == 1

    after = await _rows(sm)
    assert (after["stale"].status, after["stale"].error) == ("failed", STALE_PENDING_ERROR)
    expected = {
        "young": ("pending", None), "explained": ("explained", None),
        "unknown": ("unknown", None), "failed": ("failed", "publish_failed"),
    }
    for eid, (status, error) in expected.items():
        assert (after[eid].status, after[eid].error) == (status, error), eid
        assert after[eid].updated_at == before[eid].updated_at, eid
        assert _naive(after[eid].updated_at) == _naive(OLD_UPDATED), eid


async def test_rows_of_several_tenants_are_reaped(sm):
    await _add(sm, "a1")
    await _add(sm, "a2")
    await _add(sm, "b1", tenant=OTHER)
    await _add(sm, "b_young", tenant=OTHER, age_s=10)
    assert await reap_stale_pending() == 3
    rows = await _rows(sm)
    for eid in ("a1", "a2", "b1"):
        assert (rows[eid].status, rows[eid].error) == ("failed", STALE_PENDING_ERROR), eid
    assert rows["b_young"].status == "pending"


async def test_late_message_still_explains_a_reaped_row(sm):
    await _add(sm, "ep-1")
    async with sm() as s:
        s.add(SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key="air_temp", status="measured",
                          role="unclassified"))
        await s.commit()
    assert await reap_stale_pending() == 1
    assert (await _rows(sm))["ep-1"].error == STALE_PENDING_ERROR

    provider = FakeProvider()
    gw = LlmGateway(LlmSettings(enabled=True, pseudonym_key="k"), provider=provider, sleep=_nosleep)
    msg = LlmExplainMessage(episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, reason="upload")
    async with sm() as s:
        await handle_llm_explain(msg, s, gateway=gw)
    row = (await _rows(sm))["ep-1"]
    assert provider.calls == 1
    assert (row.status, row.error) == ("explained", None)


async def test_loop_survives_a_failing_run(monkeypatch, caplog):
    monkeypatch.setenv("LLM_PENDING_REAP_INTERVAL_SECONDS", "0")
    calls = 0
    second = asyncio.Event()

    async def flaky(now=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("db down")
        second.set()
        return 0

    async def no_mapping_reap(now=None):
        return 0

    monkeypatch.setattr(pending_reaper, "reap_stale_pending", flaky)
    # ADR-057: the loop also reaps mapping runs; keep it off the real database.
    monkeypatch.setattr(pending_reaper, "reap_stale_mapping_runs", no_mapping_reap)
    with caplog.at_level(logging.ERROR, logger=pending_reaper.logger.name):
        task = asyncio.create_task(pending_reaper_loop())
        try:
            await asyncio.wait_for(second.wait(), timeout=5)
            assert not task.done(), "the loop exited after a failing run"
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert calls >= 2
    failures = [r for r in caplog.records if "reap run failed" in r.getMessage()]
    assert len(failures) == 1
    assert failures[0].exc_info and "db down" in str(failures[0].exc_info[1])


async def test_failing_tenant_does_not_stop_the_others(sm, caplog):
    await _add(sm, "a1")
    await _add(sm, "b1", tenant=OTHER)
    opened = 0

    def flaky_factory():
        # Session 1 lists the tenants; session 2 is the first tenant's UPDATE: its commit fails.
        nonlocal opened
        opened += 1
        session = sm()
        if opened == 2:
            async def boom():
                raise RuntimeError("commit failed")
            session.commit = boom
        return session

    with patch("src.db.session.AsyncSessionLocal", flaky_factory), \
            caplog.at_level(logging.ERROR, logger=pending_reaper.logger.name):
        assert await reap_stale_pending() == 1
    assert opened == 3
    rows = await _rows(sm)
    assert sorted((rows[e].status, rows[e].error) for e in ("a1", "b1")) == [
        ("failed", STALE_PENDING_ERROR), ("pending", None),
    ]
    assert any("Stale pending reap failed for tenant" in r.getMessage() for r in caplog.records)
