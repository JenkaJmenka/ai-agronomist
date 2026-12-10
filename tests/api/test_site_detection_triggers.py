"""Triggers of the site-detector run: after uploads and on a timer (ADR-030 §3.1, §3.2; PR-6)."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.main import app
from src.api.services import site_detection_runner as runner_mod
from src.api.services import site_detection_timer as timer_mod
from src.api.services import site_inventory as inventory_mod
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.site_detection_settings import SiteDetectionSettings
from src.api.services.site_detector_store import set_evaluated_to, upsert_detector_state
from src.db.models import AnomalyEpisodeRecord, Base, RawReading, SiteDetector
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
)
from tests.api.test_site_inventory_upload_hooks import FIXTURE, _Db


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


# ----------------------------- upload trigger ----------------------------- #


class _Spies:
    """Record refresh_site_inventory (real call kept) and run_site_detectors calls in order."""

    def __init__(self, monkeypatch, *, run_raises: bool = False) -> None:
        self.order: list[str] = []
        self.refresh_calls: list[dict[str, Any]] = []
        self.run_calls: list[dict[str, Any]] = []
        real_refresh = inventory_mod.refresh_site_inventory

        async def refresh_spy(db, **kw):
            self.order.append("refresh_site_inventory")
            self.refresh_calls.append(kw)
            return await real_refresh(db, **kw)

        async def run_spy(db, **kw):
            self.order.append("run_site_detectors")
            self.run_calls.append(kw)
            if run_raises:
                raise RuntimeError("run_site_detectors boom")
            return 0

        monkeypatch.setattr(inventory_mod, "refresh_site_inventory", refresh_spy)
        monkeypatch.setattr(runner_mod, "run_site_detectors", run_spy)


async def _sync_upload(db: AsyncSession, *, persist: bool = True, fixture=FIXTURE):
    adapter = CSVAdapter({"filepath": str(fixture)})
    adapter.connect()
    response, _ = await run_cold_run_upload(
        tmp_path=str(fixture),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        chunk_size=500,
        persist_db=db if persist else None,
    )
    return response


def _assert_same_span(spies: _Spies) -> None:
    assert len(spies.refresh_calls) == 1
    assert len(spies.run_calls) == 1
    ref, run = spies.refresh_calls[0], spies.run_calls[0]
    assert run["trigger"] == "upload"
    assert run["tenant_id"] == ref["tenant_id"] == TENANT
    assert run["greenhouse_id"] == ref["greenhouse_id"] == GH_ID
    assert run["span_start"] == ref["span_start"]
    assert run["span_end"] == ref["span_end"]
    assert run["span_start"] < run["span_end"]


async def test_sync_upload_calls_run_with_upload_trigger_after_inventory_refresh(monkeypatch) -> None:
    spies = _Spies(monkeypatch)
    async with _Db() as db:
        response = await _sync_upload(db)
    assert response.data_persisted is True
    assert spies.order == ["refresh_site_inventory", "run_site_detectors"]
    _assert_same_span(spies)


async def test_async_finalize_calls_run_with_upload_trigger(monkeypatch) -> None:
    spies = _Spies(monkeypatch)
    async with _Db() as db:
        await _run_async_upload(db, FIXTURE, persist=True)
    assert spies.order == ["refresh_site_inventory", "run_site_detectors"]
    _assert_same_span(spies)


async def test_preview_upload_does_not_call_run(monkeypatch) -> None:
    spies = _Spies(monkeypatch)
    async with _Db() as db:
        response = await _sync_upload(db, persist=False)
    assert response.data_persisted is False
    assert spies.run_calls == []
    assert spies.refresh_calls == []


async def test_run_failure_does_not_fail_upload(monkeypatch) -> None:
    spies = _Spies(monkeypatch, run_raises=True)
    async with _Db() as db:
        # native_july_clearsky raises no episode; use the stuck-fault file.
        response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        assert len(spies.run_calls) == 1  # the raising call really happened
        # Rows survive a rollback only if the upload committed them.
        await db.rollback()
        episodes = (await db.execute(select(func.count()).select_from(AnomalyEpisodeRecord))).scalar_one()
        raw_rows = (await db.execute(select(func.count()).select_from(RawReading))).scalar_one()
    assert episodes > 0
    assert raw_rows > 0


async def test_async_run_failure_does_not_fail_finalize(monkeypatch) -> None:
    spies = _Spies(monkeypatch, run_raises=True)
    async with _Db() as db:
        await _run_async_upload(db, FIXTURE_A, persist=True)
        assert len(spies.run_calls) == 1
        await db.rollback()
        episodes = (await db.execute(select(func.count()).select_from(AnomalyEpisodeRecord))).scalar_one()
    assert episodes > 0


# ----------------------------- timer -------------------------------------- #

NOW = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.timezone.utc)
MARK = NOW - dt.timedelta(hours=2)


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
    monkeypatch.setattr(timer_mod, "AsyncSessionLocal", fac)
    yield fac
    await engine.dispose()


async def _seed(fac, rows) -> None:
    async with fac() as db:
        db.add_all(rows)
        await db.commit()


async def _detector_row(fac, tenant: str, gh: str, evaluated_to: dt.datetime | None,
                        binding_key: str = "b1") -> None:
    async with fac() as db:
        await upsert_detector_state(
            db, tenant_id=tenant, greenhouse_id=gh, detector_id="fake",
            binding_key=binding_key, state="shadow", reason=None, channels=["t"],
        )
        if evaluated_to is not None:
            await set_evaluated_to(
                db, tenant_id=tenant, greenhouse_id=gh, detector_id="fake",
                binding_key=binding_key, evaluated_to=evaluated_to,
            )
        await db.commit()


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts


class _FakeRun:
    """Stand-in for run_site_detectors that advances evaluated_to like the real one."""

    def __init__(self, fail_for: set[tuple[str, str]] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_for = fail_for or set()

    async def __call__(self, db, **kw) -> int:
        self.calls.append(kw)
        scope = (kw["tenant_id"], kw["greenhouse_id"])
        if scope in self.fail_for:
            raise RuntimeError(f"boom for {scope}")
        await upsert_detector_state(
            db, tenant_id=scope[0], greenhouse_id=scope[1], detector_id="fake",
            binding_key="b1", state="shadow", reason=None, channels=["t"],
        )
        await set_evaluated_to(
            db, tenant_id=scope[0], greenhouse_id=scope[1], detector_id="fake",
            binding_key="b1", evaluated_to=kw["span_end"],
        )
        return 1

    def scopes(self) -> list[tuple[str, str]]:
        return sorted((c["tenant_id"], c["greenhouse_id"]) for c in self.calls)


async def test_timer_runs_only_scopes_with_new_rows(factory, monkeypatch) -> None:
    await _seed(factory, [
        _row("t1", "gUpToDate", MARK),                                     # nothing after mark
        _row("t1", "gNew", MARK),
        _row("t1", "gNew", MARK + dt.timedelta(minutes=5)),                 # new row after mark
        _row("t1", "gSynth", MARK + dt.timedelta(minutes=5), source="synthetic:x"),
        _row("t2", "gFresh", NOW - dt.timedelta(days=1)),                   # no detector row, recent
        _row("t2", "gStale", NOW - dt.timedelta(days=8)),                   # no detector row, old
    ])
    for gh in ("gUpToDate", "gNew", "gSynth"):
        await _detector_row(factory, "t1", gh, MARK)
    fake = _FakeRun()
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    assert await timer_mod.run_timer_once(NOW) == 2
    assert fake.scopes() == [("t1", "gNew"), ("t2", "gFresh")]
    assert all(c["trigger"] == "timer" for c in fake.calls)


async def test_timer_span_is_evaluated_to_until_newest_row(factory, monkeypatch) -> None:
    await _seed(factory, [
        _row("t1", "gA", MARK + dt.timedelta(minutes=5)),
        _row("t1", "gA", MARK + dt.timedelta(minutes=10)),
        _row("t1", "gA", MARK + dt.timedelta(minutes=15), source="synthetic:x"),
        _row("t2", "gB", NOW - dt.timedelta(days=10)),                      # outside 7 days
        _row("t2", "gB", NOW - dt.timedelta(days=3)),
        _row("t2", "gB", NOW - dt.timedelta(days=2)),
    ])
    # Two bindings: the span starts at the older evaluated_to; a binding
    # without evaluated_to (still calibrating) does not count.
    await _detector_row(factory, "t1", "gA", MARK, binding_key="b1")
    await _detector_row(factory, "t1", "gA", MARK + dt.timedelta(minutes=7), binding_key="b2")
    await _detector_row(factory, "t1", "gA", None, binding_key="b3")
    fake = _FakeRun()
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    assert await timer_mod.run_timer_once(NOW) == 2
    by_scope = {(c["tenant_id"], c["greenhouse_id"]): c for c in fake.calls}
    a, b = by_scope[("t1", "gA")], by_scope[("t2", "gB")]
    assert _utc(a["span_start"]) == MARK
    assert _utc(a["span_end"]) == MARK + dt.timedelta(minutes=10)
    assert _utc(b["span_start"]) == NOW - dt.timedelta(days=3)
    assert _utc(b["span_end"]) == NOW - dt.timedelta(days=2)


async def test_timer_continues_after_one_scope_fails(factory, monkeypatch, caplog) -> None:
    await _seed(factory, [
        _row("t1", "gA", NOW - dt.timedelta(hours=1)),
        _row("t1", "gB", NOW - dt.timedelta(hours=1)),
        _row("t1", "gC", NOW - dt.timedelta(hours=1)),
    ])
    fake = _FakeRun(fail_for={("t1", "gA")})
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    with caplog.at_level(logging.INFO, logger="api.site_detection_timer"):
        assert await timer_mod.run_timer_once(NOW) == 2
    assert fake.scopes() == [("t1", "gA"), ("t1", "gB"), ("t1", "gC")]
    summaries = [r for r in caplog.records if "Site detector timer:" in r.getMessage()]
    assert len(summaries) == 1
    assert summaries[0].levelno == logging.WARNING
    assert "3 scope(s) due, 2 ok, 1 failed" in summaries[0].getMessage()
    # The failed scope committed nothing; the others advanced evaluated_to.
    async with factory() as db:
        marked = {
            (t, g) for t, g in (await db.execute(
                select(SiteDetector.tenant_id, SiteDetector.greenhouse_id)
            )).all()
        }
    assert marked == {("t1", "gB"), ("t1", "gC")}


async def test_timer_twice_without_new_rows_runs_nothing(factory, monkeypatch) -> None:
    await _seed(factory, [
        _row("t1", "gA", NOW - dt.timedelta(hours=2)),
        _row("t1", "gA", NOW - dt.timedelta(hours=1)),
    ])
    fake = _FakeRun()
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    assert await timer_mod.run_timer_once(NOW) == 1
    assert len(fake.calls) == 1
    assert await timer_mod.run_timer_once(NOW) == 0
    assert len(fake.calls) == 1

    # A new row makes the scope due again, from the stored evaluated_to.
    await _seed(factory, [_row("t1", "gA", NOW - dt.timedelta(minutes=30))])
    assert await timer_mod.run_timer_once(NOW) == 1
    assert len(fake.calls) == 2
    assert _utc(fake.calls[1]["span_start"]) == NOW - dt.timedelta(hours=1)
    assert _utc(fake.calls[1]["span_end"]) == NOW - dt.timedelta(minutes=30)


async def test_timer_loop_sleeps_and_survives_a_failed_tick(monkeypatch) -> None:
    monkeypatch.setenv("SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS", "7")
    monkeypatch.setenv("SITE_DETECTOR_TIMER_SECONDS", "11")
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

    monkeypatch.setattr(timer_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(timer_mod, "run_timer_once", fake_run)
    with pytest.raises(asyncio.CancelledError):
        await timer_mod.site_detection_timer_loop()
    assert sleeps == [7.0, 11.0, 11.0]
    assert len(runs) == 2


def test_settings_defaults_and_env(monkeypatch) -> None:
    for name in ("SITE_DETECTORS_ENABLED", "SITE_DETECTOR_TIMER_SECONDS",
                 "SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    s = SiteDetectionSettings.from_env()
    assert (s.enabled, s.timer_seconds, s.timer_first_delay_seconds) == (True, 900.0, 300.0)
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "off")
    monkeypatch.setenv("SITE_DETECTOR_TIMER_SECONDS", "-5")
    monkeypatch.setenv("SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS", "12")
    s = SiteDetectionSettings.from_env()
    assert (s.enabled, s.timer_seconds, s.timer_first_delay_seconds) == (False, 900.0, 12.0)


# ----------------------------- disabled ----------------------------------- #


async def test_disabled_setting_skips_upload_trigger_and_timer(factory, monkeypatch) -> None:
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "false")
    spies = _Spies(monkeypatch)
    async with _Db() as db:
        response = await _sync_upload(db)
    assert response.data_persisted is True
    assert spies.order == ["refresh_site_inventory"]  # inventory still refreshed
    assert spies.run_calls == []

    async with _Db() as db:
        await _run_async_upload(db, FIXTURE, persist=True)
    assert spies.run_calls == []

    await _seed(factory, [_row("t1", "gA", NOW - dt.timedelta(hours=1))])
    fake = _FakeRun()
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)
    assert await timer_mod.run_timer_once(NOW) == 0
    assert fake.calls == []

    async def no_sleep(sec):  # the loop must return before its first sleep
        raise AssertionError("loop slept while disabled")

    monkeypatch.setattr(timer_mod.asyncio, "sleep", no_sleep)
    await asyncio.wait_for(timer_mod.site_detection_timer_loop(), timeout=1)


# ----------------------------- lifespan ----------------------------------- #


async def test_lifespan_starts_and_cancels_timer(monkeypatch) -> None:
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "true")
    monkeypatch.setenv("SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS", "3600")
    cm = app.router.lifespan_context(app)
    await cm.__aenter__()
    task = app.state.site_detection_task
    try:
        assert isinstance(task, asyncio.Task)
        assert task.get_name() == "site_detection_timer"
        assert not task.done()
    finally:
        # A shutdown that forgets to cancel the task blocks on it until the
        # timeout cancels it from outside; measure that.
        started = time.monotonic()
        await asyncio.wait_for(cm.__aexit__(None, None, None), timeout=5)
        assert time.monotonic() - started < 4
    assert task.done()
    assert task.cancelled()

    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "false")
    async with app.router.lifespan_context(app):
        assert app.state.site_detection_task is None
