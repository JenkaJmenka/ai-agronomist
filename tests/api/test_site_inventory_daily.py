"""Daily site inventory refresh: scope listing, run, loop and lifespan (P1b-f)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.main import app
from src.api.services import site_inventory as svc
from src.api.services import site_inventory_daily as mod
from src.config import SITE_INVENTORY_DAILY_WINDOW_HOURS
from src.db.models import Base, RawReading

NOW = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.timezone.utc)
RECENT = NOW - dt.timedelta(hours=1)
OLD = NOW - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS + 5)


def _row(tenant: str, gh: str, ts: dt.datetime, source: str | None = None) -> RawReading:
    return RawReading(
        tenant_id=tenant, greenhouse_id=gh, timestamp=ts, source=source, data={"t": 1.0}
    )


@pytest_asyncio.fixture
async def factory(monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    fac = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(mod, "AsyncSessionLocal", fac)
    yield fac
    await engine.dispose()


async def _seed(fac, rows):
    async with fac() as db:
        db.add_all(rows)
        await db.commit()


async def test_lists_only_scopes_with_recent_real_rows(factory):
    await _seed(factory, [
        _row("t2", "gB", RECENT),
        _row("t1", "gA", RECENT, source=None),
        _row("t1", "gA", RECENT - dt.timedelta(minutes=5), source="csv"),  # duplicate scope listed once
        _row("t1", "gSynth", RECENT, source="synthetic:x"),
        _row("t1", "gOld", OLD),
    ])
    async with factory() as db:
        scopes = await mod.list_active_scopes(
            db, since=NOW - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS)
        )
    assert scopes == [("t1", "gA"), ("t2", "gB")]


async def test_refreshes_each_active_scope_once(factory, monkeypatch):
    await _seed(factory, [_row("t1", "gA", RECENT), _row("t2", "gB", RECENT)])
    calls = []

    async def spy(db, **kw):
        calls.append(kw)
        return []

    monkeypatch.setattr(mod, "refresh_site_inventory", spy)
    assert await mod.run_daily_refresh_once(NOW) == 2
    assert sorted((c["tenant_id"], c["greenhouse_id"]) for c in calls) == [
        ("t1", "gA"), ("t2", "gB"),
    ]
    for c in calls:
        assert c["trigger"] == "daily"
        assert c["span_end"] == NOW
        assert c["span_start"] == NOW - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS)


async def test_one_scope_failure_does_not_stop_others(factory, monkeypatch):
    await _seed(factory, [
        _row("t1", "gA", RECENT), _row("t2", "gB", RECENT), _row("t3", "gC", RECENT),
    ])
    seen = []

    async def spy(db, **kw):
        seen.append(kw["tenant_id"])
        if kw["tenant_id"] == "t2":
            raise RuntimeError("boom")
        return []

    monkeypatch.setattr(mod, "refresh_site_inventory", spy)
    assert await mod.run_daily_refresh_once(NOW) == 2
    assert seen == ["t1", "t2", "t3"]


def _summary_records(caplog, level: int) -> list[logging.LogRecord]:
    return [
        r for r in caplog.records
        if r.name == "api.site_inventory_daily" and r.levelno == level
    ]


async def test_failed_refresh_is_not_counted(factory, monkeypatch, caplog):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    # real rows in the window: the real refresh reaches the metrics step
    await _seed(factory, [
        RawReading(
            tenant_id="t1", greenhouse_id="gA", source="csv",
            timestamp=RECENT - dt.timedelta(minutes=5 * i), data={"temperature": 20.0 + i},
        )
        for i in range(10)
    ])
    metrics_calls = []

    def boom(*a, **kw):
        metrics_calls.append(1)
        raise RuntimeError("metrics boom")

    monkeypatch.setattr(svc, "compute_channel_metrics", boom)
    caplog.set_level(logging.INFO, logger="api.site_inventory_daily")
    assert await mod.run_daily_refresh_once(NOW) == 0
    assert metrics_calls  # the real refresh ran and failed, it did not return early
    warnings = _summary_records(caplog, logging.WARNING)
    assert len(warnings) == 1
    assert "1 scope(s) listed, 0 ok, 1 failed, 0 event(s) written" in warnings[0].getMessage()
    assert _summary_records(caplog, logging.INFO) == []


async def test_summary_log_counts_events(factory, monkeypatch, caplog):
    await _seed(factory, [_row("t1", "gA", RECENT), _row("t2", "gB", RECENT)])
    calls = []

    async def spy(db, **kw):
        calls.append(kw)
        if kw["tenant_id"] == "t1":
            return [("temperature", None, "measured"), ("humidity", "measured", "suspect")]
        return []

    monkeypatch.setattr(mod, "refresh_site_inventory", spy)
    caplog.set_level(logging.INFO, logger="api.site_inventory_daily")
    assert await mod.run_daily_refresh_once(NOW) == 2
    assert len(calls) == 2
    assert all(c.get("raise_on_error") is True for c in calls)
    infos = _summary_records(caplog, logging.INFO)
    assert len(infos) == 1
    assert "2 scope(s) listed, 2 ok, 0 failed, 2 event(s) written" in infos[0].getMessage()
    assert _summary_records(caplog, logging.WARNING) == []


async def test_loop_waits_first_delay_then_interval(monkeypatch):
    monkeypatch.setenv("SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS", "7")
    monkeypatch.setenv("SITE_INVENTORY_DAILY_INTERVAL_SECONDS", "11")
    sleeps: list[float] = []
    runs: list[int] = []

    async def fake_sleep(sec):
        sleeps.append(sec)
        if len(sleeps) >= 3:
            raise asyncio.CancelledError

    async def fake_run(now=None):
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("logged, loop continues")
        return 0

    monkeypatch.setattr(mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(mod, "run_daily_refresh_once", fake_run)
    with pytest.raises(asyncio.CancelledError):
        await mod.daily_refresh_loop()
    assert sleeps == [7.0, 11.0, 11.0]
    assert len(runs) == 2


async def test_lifespan_starts_and_cancels_task(monkeypatch):
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "true")
    monkeypatch.setenv("SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS", "3600")
    cm = app.router.lifespan_context(app)
    await cm.__aenter__()
    task = app.state.site_inventory_task
    try:
        assert isinstance(task, asyncio.Task)
        assert task.get_name() == "site_inventory_daily"
        assert not task.done()
    finally:
        # A shutdown that forgets to cancel the task blocks on it until the
        # timeout cancels it from outside; measure that instead of trusting
        # the (swallowed) CancelledError.
        started = time.monotonic()
        await asyncio.wait_for(cm.__aexit__(None, None, None), timeout=5)
        assert time.monotonic() - started < 4
    assert task.done()
    assert task.cancelled()


async def test_lifespan_no_task_when_disabled(monkeypatch):
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "false")
    async with app.router.lifespan_context(app):
        assert app.state.site_inventory_task is None
