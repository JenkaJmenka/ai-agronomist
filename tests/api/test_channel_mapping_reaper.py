"""Stale pending F2 mapping runs are reaped by the API reaper loop (ADR-057 D1)."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import Update, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm import pending_reaper
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.pending_reaper import (
    STALE_PENDING_ERROR,
    pending_reaper_loop,
    reap_stale_mapping_runs,
    reap_stale_pending,
)
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse
from src.db.models import AnomalyEpisodeRecord, Base, ChannelMappingRun, EpisodeExplanation, SiteChannel
from src.mq.schemas import LlmMapMessage
from src.workers.llm_map_consumer import handle_llm_map

SessionFactory = async_sessionmaker[AsyncSession]

TENANT = "tenant_a"
OTHER = "tenant_b"
GH = "gh_1"
MAX_AGE = 600
ONSET = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
OLD_UPDATED = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)

VALID = json.dumps({"proposals": [
    {"channel_ref": "ev1", "status": "proposed", "role": "indoor_sensor", "quantity": "relative_humidity",
     "unit": "%", "location": None, "confidence": "medium", "supports": ["ev1"], "unknown_reason": None},
]})


class CountingProvider:
    name = "anthropic"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, req: LlmRequest) -> LlmResponse:
        self.calls += 1
        return LlmResponse(
            parsed=None, raw_text=VALID, provider="anthropic", model="fake-model",
            input_tokens=1, output_tokens=1, latency_ms=1, finish_reason="end_turn",
        )


async def _nosleep(_: float) -> None:
    return None


@pytest_asyncio.fixture
async def sm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SessionFactory]:
    monkeypatch.setenv("LLM_PENDING_MAX_AGE_SECONDS", str(MAX_AGE))
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'reap_map.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    with patch("src.db.session.AsyncSessionLocal", factory):
        yield factory
    await engine.dispose()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive(ts: datetime) -> datetime:
    return ts.replace(tzinfo=None) if ts.tzinfo else ts


async def _add_run(sm: SessionFactory, run_id: str, *, status: str = "pending", age_s: float = MAX_AGE * 2,
                   tenant: str = TENANT, error: str | None = None, unknown_reason: str | None = None,
                   keys: tuple[str, ...] = ("hum_probe",)) -> None:
    async with sm() as s:
        s.add(ChannelMappingRun(
            id=run_id, tenant_id=tenant, greenhouse_id=GH, status=status, requested_by="op-1",
            channel_keys=list(keys), error=error, unknown_reason=unknown_reason,
            created_at=_now() - timedelta(seconds=age_s), updated_at=OLD_UPDATED,
        ))
        await s.commit()


async def _runs(sm: SessionFactory) -> dict[str, ChannelMappingRun]:
    async with sm() as s:
        return {r.id: r for r in (await s.execute(select(ChannelMappingRun))).scalars()}


async def test_stale_pending_mapping_run_is_failed(sm: SessionFactory) -> None:
    await _add_run(sm, "old")
    assert await reap_stale_mapping_runs() == 1
    run = (await _runs(sm))["old"]
    assert (run.status, run.error) == ("failed", "stale_pending")
    # A second call finds nothing left to reap.
    assert await reap_stale_mapping_runs() == 0


async def test_fresh_pending_and_terminal_mapping_runs_untouched(sm: SessionFactory) -> None:
    await _add_run(sm, "young", age_s=10)
    await _add_run(sm, "done", status="done")
    await _add_run(sm, "unknown", status="unknown", unknown_reason="no_targets")
    await _add_run(sm, "failed", status="failed", error="publish_failed")
    await _add_run(sm, "stale")  # the one run that must change, so the call is not vacuous
    before = await _runs(sm)

    assert await reap_stale_mapping_runs() == 1

    after = await _runs(sm)
    assert (after["stale"].status, after["stale"].error) == ("failed", STALE_PENDING_ERROR)
    expected = {
        "young": ("pending", None), "done": ("done", None),
        "unknown": ("unknown", None), "failed": ("failed", "publish_failed"),
    }
    for rid, (status, error) in expected.items():
        assert (after[rid].status, after[rid].error) == (status, error), rid
        assert after[rid].updated_at == before[rid].updated_at, rid
        assert _naive(after[rid].updated_at) == _naive(OLD_UPDATED), rid
    assert after["unknown"].unknown_reason == "no_targets"


async def test_mapping_runs_of_several_tenants_are_reaped(sm: SessionFactory) -> None:
    await _add_run(sm, "a1")
    await _add_run(sm, "a2")
    await _add_run(sm, "b1", tenant=OTHER)
    await _add_run(sm, "b_young", tenant=OTHER, age_s=10)
    assert await reap_stale_mapping_runs() == 3
    runs = await _runs(sm)
    for rid in ("a1", "a2", "b1"):
        assert (runs[rid].status, runs[rid].error) == ("failed", STALE_PENDING_ERROR), rid
    assert (runs["b_young"].status, runs["b_young"].error) == ("pending", None)


async def test_failing_tenant_does_not_stop_other_tenants(
    sm: SessionFactory, caplog: pytest.LogCaptureFixture,
) -> None:
    tenants = {"a1": TENANT, "b1": OTHER, "c1": "tenant_c"}
    for rid, tenant in tenants.items():
        await _add_run(sm, rid, tenant=tenant)
    failed: list[str] = []

    def failing_factory() -> AsyncSession:
        session = sm()
        real_execute = session.execute

        async def execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
            # The first tenant UPDATE fails, so two tenants always come after it.
            if isinstance(stmt, Update) and not failed:
                failed.extend(v for v in stmt.compile().params.values() if v in tenants.values())
                raise RuntimeError("tenant update failed")
            return await real_execute(stmt, *args, **kwargs)

        session.execute = execute
        return session

    with patch("src.db.session.AsyncSessionLocal", failing_factory), \
            caplog.at_level(logging.ERROR, logger=pending_reaper.logger.name):
        assert await reap_stale_mapping_runs() == 2

    assert len(failed) == 1
    runs = await _runs(sm)
    for rid, tenant in tenants.items():
        expected = ("pending", None) if tenant == failed[0] else ("failed", STALE_PENDING_ERROR)
        assert (runs[rid].status, runs[rid].error) == expected, rid
    errors = [r for r in caplog.records if "mapping run reap failed for tenant" in r.getMessage()]
    assert len(errors) == 1
    assert failed[0] in errors[0].getMessage()
    assert errors[0].exc_info and "tenant update failed" in str(errors[0].exc_info[1])


async def test_mapping_reap_leaves_explanations_alone(sm: SessionFactory) -> None:
    async with sm() as s:
        s.add(AnomalyEpisodeRecord(
            id="ep-1", tenant_id=TENANT, greenhouse_id=GH, channel="air_temp", detector="statistical",
            fault_type="band_breach", onset_ts=ONSET, end_ts=ONSET + timedelta(minutes=30), detected_ts=ONSET,
            severity="warning", is_ongoing=False, path="upload", channels=["air_temp"],
            detectors=["statistical"], peak_score=0.7,
        ))
        s.add(EpisodeExplanation(
            episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, status="pending",
            created_at=_now() - timedelta(seconds=MAX_AGE * 2), updated_at=OLD_UPDATED,
        ))
        await s.commit()
    await _add_run(sm, "stale_a")
    await _add_run(sm, "stale_b")

    # The mapping reaper fails a run and leaves the explanation row alone.
    assert await reap_stale_mapping_runs() == 2
    async with sm() as s:
        expl = (await s.execute(select(EpisodeExplanation))).scalar_one()
    assert (expl.status, expl.error) == ("pending", None)

    # The F1 reaper fails the explanation row and leaves a (new) stale run alone.
    await _add_run(sm, "stale_c")
    assert await reap_stale_pending() == 1
    async with sm() as s:
        expl = (await s.execute(select(EpisodeExplanation))).scalar_one()
    assert (expl.status, expl.error) == ("failed", STALE_PENDING_ERROR)
    run = (await _runs(sm))["stale_c"]
    assert (run.status, run.error) == ("pending", None)


async def test_loop_reaps_mapping_runs_when_f1_reap_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("LLM_PENDING_REAP_INTERVAL_SECONDS", "0")
    f1_calls = 0
    f1_calls_at_first_spy: list[int] = []
    spied = asyncio.Event()

    async def failing_f1(now: datetime | None = None) -> int:
        nonlocal f1_calls
        f1_calls += 1
        raise RuntimeError("f1 db down")

    async def spy(now: datetime | None = None) -> int:
        f1_calls_at_first_spy.append(f1_calls)
        spied.set()
        return 0

    monkeypatch.setattr(pending_reaper, "reap_stale_pending", failing_f1)
    monkeypatch.setattr(pending_reaper, "reap_stale_mapping_runs", spy)
    with caplog.at_level(logging.ERROR, logger=pending_reaper.logger.name):
        task = asyncio.create_task(pending_reaper_loop())
        try:
            await asyncio.wait_for(spied.wait(), timeout=5)
            assert not task.done(), "the loop exited after a failing F1 reap"
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    # The spy ran on the first tick, right after the first (failing) F1 reap.
    assert f1_calls_at_first_spy[0] == 1
    f1_errors = [r for r in caplog.records if "explanation reap run failed" in r.getMessage()]
    assert f1_errors, "the F1 failure was not logged"
    assert f1_errors[0].exc_info and "f1 db down" in str(f1_errors[0].exc_info[1])


async def test_loop_continues_after_mapping_reap_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("LLM_PENDING_REAP_INTERVAL_SECONDS", "0")
    f1_calls = 0
    mapping_calls = 0
    second_tick = asyncio.Event()

    async def f1(now: datetime | None = None) -> int:
        nonlocal f1_calls
        f1_calls += 1
        if f1_calls >= 2:
            second_tick.set()
        return 0

    async def failing_mapping(now: datetime | None = None) -> int:
        nonlocal mapping_calls
        mapping_calls += 1
        if mapping_calls == 1:
            raise RuntimeError("mapping db down")
        return 0

    monkeypatch.setattr(pending_reaper, "reap_stale_pending", f1)
    monkeypatch.setattr(pending_reaper, "reap_stale_mapping_runs", failing_mapping)
    with caplog.at_level(logging.ERROR, logger=pending_reaper.logger.name):
        task = asyncio.create_task(pending_reaper_loop())
        try:
            await asyncio.wait_for(second_tick.wait(), timeout=5)
            assert not task.done(), "the loop exited after a failing mapping reap"
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    # Tick 1 ran the failing mapping reap before tick 2's F1 reap.
    assert mapping_calls >= 1 and f1_calls >= 2
    errors = [r for r in caplog.records if r.getMessage() == "Stale pending mapping run reap failed."]
    assert errors, "the mapping reap failure was not logged"
    assert errors[0].exc_info and "mapping db down" in str(errors[0].exc_info[1])


async def test_late_message_for_reaped_run_makes_no_call(
    sm: SessionFactory, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_MAX_OUTPUT_TOKENS", "LLM_MAX_SERIES_LEN",
                 "LLM_DAILY_CALLS_PER_TENANT", "LLM_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_ENABLED", "1")
    monkeypatch.setenv("LLM_F2_ENABLED", "1")
    monkeypatch.setenv("LLM_PSEUDONYM_KEY", "k")
    run_id = "a" * 32
    async with sm() as s:
        # An unclassified target with metrics: a pending run would reach the provider.
        s.add(SiteChannel(
            tenant_id=TENANT, greenhouse_id=GH, channel_key="hum_probe", role="unclassified",
            declared_by="adapter", status="unclassified",
            metrics={"span_hours": 96.0, "min": 40.0, "max": 92.0, "mean": 70.0},
        ))
        await s.commit()
    await _add_run(sm, run_id)
    assert await reap_stale_mapping_runs() == 1

    provider = CountingProvider()
    gw = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    async with sm() as s:
        await handle_llm_map(LlmMapMessage(run_id=run_id, tenant_id=TENANT, greenhouse_id=GH), s, gateway=gw)

    assert provider.calls == 0
    run = (await _runs(sm))[run_id]
    assert (run.status, run.error) == ("failed", STALE_PENDING_ERROR)
