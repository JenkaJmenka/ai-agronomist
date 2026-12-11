"""Site-detector alert ids reach enqueue_explanations at every trigger site (ADR-056 D1, D2).

``run_site_detectors`` hands the ids of the ``anomaly_episodes`` rows that
``write_alert_rows`` inserted to an optional caller list; the two upload sites,
the timer and the declaration re-run offer them to ``enqueue_explanations``
after their commit. The enqueue spy records its kwargs and whether the session
was inside a transaction at call time (False: the caller committed first).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import cold_run_upload as cold_mod
from src.api.services import site_channel_declaration as decl
from src.api.services import site_detection_runner as runner_mod
from src.api.services import site_detection_timer as timer_mod
from src.api.services.llm import explain_enqueue
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import AnomalyEpisodeRecord, Base, RawReading
from src.workers import upload_consumer as consumer_mod
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _run_async_upload,
)
from tests.api.test_site_detection_runner import GH2, T_EP, FakeDetector, _seed, at
from tests.api.test_site_detection_runner import GH as RUN_GH
from tests.api.test_site_detection_runner import TENANT as RUN_TENANT
from tests.api.test_site_detection_runner import _run as _runner_run
from tests.api.test_site_detection_triggers import (
    NOW,
    _FakeRun,
    _row,
)
from tests.api.test_site_detection_triggers import _seed as _seed_rows
from tests.api.test_site_detection_triggers import _sync_upload
from tests.api.test_site_detection_triggers import factory  # noqa: F401  (fixture)
from tests.api.test_site_inventory_upload_hooks import _Db

UTC = dt.timezone.utc
SITE_ALERT_ID = "site-alert-sdx1"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


class _EnqueueSpy:
    def __init__(self, *, raises: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.raises = raises

    async def __call__(self, db, **kw) -> None:
        self.calls.append({**kw, "in_transaction": db.in_transaction()})
        if self.raises:
            raise RuntimeError("enqueue boom")


@pytest.fixture
def enqueue_spy(monkeypatch) -> _EnqueueSpy:
    spy = _EnqueueSpy()
    monkeypatch.setattr(explain_enqueue, "enqueue_explanations", spy)
    return spy


async def _alert_ids(db, gh: str) -> list[str]:
    stmt = (
        select(AnomalyEpisodeRecord.id)
        .where(AnomalyEpisodeRecord.tenant_id == RUN_TENANT, AnomalyEpisodeRecord.greenhouse_id == gh)
        .order_by(AnomalyEpisodeRecord.onset_ts)
    )
    return list((await db.execute(stmt)).scalars())


# ----------------------------- runner ------------------------------------- #


async def test_runner_appends_inserted_alert_ids(db_session, monkeypatch) -> None:
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "stuck_tolerant", True)
    await _seed(db_session, gh=RUN_GH)
    await _seed(db_session, gh=GH2)

    without = await _runner_run(
        db_session, [FakeDetector("stuck_tolerant", episodes=at(T_EP))], gh=GH2, trigger="timer"
    )
    ids: list[str] = []
    with_list = await _runner_run(
        db_session,
        [FakeDetector("stuck_tolerant", episodes=at(T_EP))],
        gh=RUN_GH,
        trigger="timer",
        alert_episode_ids=ids,
    )
    await db_session.commit()

    written = await _alert_ids(db_session, RUN_GH)
    assert len(written) == 1
    assert ids == written
    assert isinstance(with_list, int) and with_list == without
    assert with_list > 0


async def test_runner_appends_nothing_for_shadow_episode(db_session, monkeypatch) -> None:
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "stuck_tolerant", False)
    await _seed(db_session, gh=RUN_GH)
    ids: list[str] = []
    written = await _runner_run(
        db_session,
        [FakeDetector("stuck_tolerant", episodes=at(T_EP))],
        gh=RUN_GH,
        trigger="timer",
        alert_episode_ids=ids,
    )
    await db_session.commit()
    assert written > 0  # the shadow episode was written
    assert await _alert_ids(db_session, RUN_GH) == []
    assert ids == []


async def test_runner_appends_nothing_on_error(db_session, monkeypatch) -> None:
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "stuck_tolerant", True)
    await _seed(db_session, gh=RUN_GH)
    real_write = runner_mod.write_alert_rows
    real_ids: list[list[str]] = []

    async def write_then_fail(db, **kw):
        # Rows really inserted, then a failure: none of their ids may leak.
        real_ids.append(await real_write(db, **kw))
        raise RuntimeError("write_alert_rows boom")

    monkeypatch.setattr(runner_mod, "write_alert_rows", write_then_fail)
    ids: list[str] = []
    result = await _runner_run(
        db_session,
        [FakeDetector("stuck_tolerant", episodes=at(T_EP))],
        gh=RUN_GH,
        trigger="timer",
        raise_on_error=False,
        alert_episode_ids=ids,
    )
    assert result == 0
    assert real_ids and real_ids[0]  # the failure came after rows were inserted
    assert ids == []

    # write_alert_rows succeeds but releasing the runner's SAVEPOINT fails:
    # ids gathered inside the block must not be handed out either.
    monkeypatch.setattr(runner_mod, "write_alert_rows", real_write)
    await _seed(db_session, gh=GH2)
    real_begin_nested = db_session.begin_nested
    outer: list[_FailingRelease] = []

    def begin_nested():
        if not outer:  # the first SAVEPOINT is run_site_detectors' outer one
            outer.append(_FailingRelease(real_begin_nested()))
            return outer[0]
        return real_begin_nested()

    monkeypatch.setattr(db_session, "begin_nested", begin_nested)
    ids2: list[str] = []
    result2 = await _runner_run(
        db_session,
        [FakeDetector("stuck_tolerant", episodes=at(T_EP))],
        gh=GH2,
        trigger="timer",
        raise_on_error=False,
        alert_episode_ids=ids2,
    )
    assert result2 == 0
    assert outer and outer[0].body_ok  # the block itself ran to its end
    assert ids2 == []


class _FailingRelease:
    """A SAVEPOINT whose release fails after its body completed: rolled back, then raises."""

    def __init__(self, tx) -> None:
        self.tx = tx
        self.body_ok = False

    async def __aenter__(self):
        return await self.tx.__aenter__()

    async def __aexit__(self, et, exc, tb):
        if et is not None:
            return await self.tx.__aexit__(et, exc, tb)
        self.body_ok = True
        err = RuntimeError("savepoint release boom")
        await self.tx.__aexit__(RuntimeError, err, None)
        raise err


# ----------------------------- upload sites ------------------------------- #


class _UploadSpies:
    """run_site_detectors persists one anomaly_episodes row and hands its id out."""

    def __init__(self, monkeypatch) -> None:
        self.run_calls: list[dict[str, Any]] = []
        self.upload_ids: list[list[str]] = []

        async def run_spy(db, **kw):
            self.run_calls.append(kw)
            db.add(
                AnomalyEpisodeRecord(
                    id=SITE_ALERT_ID,
                    tenant_id=kw["tenant_id"],
                    greenhouse_id=kw["greenhouse_id"],
                    channel="temperature",
                    detector="stuck_tolerant",
                    fault_type="stuck_fault",
                    onset_ts=kw["span_start"],
                    end_ts=kw["span_end"],
                    detected_ts=kw["span_start"],
                    duration_seconds=3600,
                    severity="warning",
                    is_ongoing=False,
                    path="upload",
                )
            )
            await db.flush()
            kw["alert_episode_ids"].append(SITE_ALERT_ID)
            return 1

        monkeypatch.setattr(runner_mod, "run_site_detectors", run_spy)

        for mod in (cold_mod, consumer_mod):
            real = mod.persist_upload_episodes

            async def capture(*a, _real=real, **kw):
                out = await _real(*a, **kw)
                self.upload_ids.append(list(out))
                return out

            monkeypatch.setattr(mod, "persist_upload_episodes", capture)


async def _assert_upload_offer(db: AsyncSession, spies: _UploadSpies, enqueue_spy: _EnqueueSpy) -> None:
    assert len(spies.run_calls) == 1
    assert len(spies.upload_ids) == 1
    own = spies.upload_ids[0]
    assert own, "fixture A must produce upload episodes"
    assert len(enqueue_spy.calls) == 1
    call = enqueue_spy.calls[0]
    assert call["reason"] == "upload"
    assert call["tenant_id"] == TENANT and call["greenhouse_id"] == GH_ID
    assert call["episode_ids"] == own + [SITE_ALERT_ID]
    assert call["in_transaction"] is False
    # The offered site alert id is persisted (committed before the enqueue).
    await db.rollback()
    stored = (
        await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.id == SITE_ALERT_ID))
    ).scalar_one_or_none()
    assert stored == SITE_ALERT_ID


async def test_sync_upload_offers_alert_ids_after_upload_ids(monkeypatch, enqueue_spy) -> None:
    spies = _UploadSpies(monkeypatch)
    async with _Db() as db:
        response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        await _assert_upload_offer(db, spies, enqueue_spy)


async def test_async_finalize_offers_alert_ids_after_upload_ids(monkeypatch, enqueue_spy) -> None:
    spies = _UploadSpies(monkeypatch)
    async with _Db() as db:
        await _run_async_upload(db, FIXTURE_A, persist=True)
        await _assert_upload_offer(db, spies, enqueue_spy)


# ----------------------------- timer -------------------------------------- #


class _AlertRun(_FakeRun):
    """The timer fake run that also hands an alert id out, when given one."""

    def __init__(self, alert_id: str | None) -> None:
        super().__init__()
        self.alert_id = alert_id

    async def __call__(self, db, **kw) -> int:
        written = await super().__call__(db, **kw)
        if self.alert_id is not None:
            kw["alert_episode_ids"].append(self.alert_id)
        return written


async def _one_due_scope(fac) -> None:
    await _seed_rows(fac, [_row("t1", "gA", NOW - dt.timedelta(hours=1))])


async def test_timer_enqueues_alert_ids_live_after_commit(factory, monkeypatch, enqueue_spy) -> None:  # noqa: F811
    await _one_due_scope(factory)
    fake = _AlertRun(SITE_ALERT_ID)
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    assert await timer_mod.run_timer_once(NOW) == 1
    assert len(fake.calls) == 1
    assert len(enqueue_spy.calls) == 1
    call = enqueue_spy.calls[0]
    assert call["reason"] == "live"
    assert call["tenant_id"] == "t1" and call["greenhouse_id"] == "gA"
    assert call["episode_ids"] == [SITE_ALERT_ID]
    assert call["in_transaction"] is False


async def test_timer_skips_enqueue_without_alert_ids(factory, monkeypatch, enqueue_spy) -> None:  # noqa: F811
    await _one_due_scope(factory)
    fake = _AlertRun(None)
    monkeypatch.setattr(timer_mod, "run_site_detectors", fake)

    assert await timer_mod.run_timer_once(NOW) == 1
    assert len(fake.calls) == 1
    assert enqueue_spy.calls == []


async def test_timer_enqueue_failure_does_not_fail_scope(factory, monkeypatch) -> None:  # noqa: F811
    spy = _EnqueueSpy(raises=True)
    monkeypatch.setattr(explain_enqueue, "enqueue_explanations", spy)
    await _one_due_scope(factory)
    monkeypatch.setattr(timer_mod, "run_site_detectors", _AlertRun(SITE_ALERT_ID))

    assert await timer_mod.run_timer_once(NOW) == 1
    assert len(spy.calls) == 1  # the raising call really happened


# ----------------------------- declaration re-run ------------------------- #


async def test_declaration_rerun_enqueues_alert_ids_live(enqueue_spy) -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        fac = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        newest = dt.datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        async with fac() as db:
            db.add(RawReading(tenant_id="t_decl", greenhouse_id="g_decl", timestamp=newest,
                              source="csv", data={"a": 1}))
            await db.commit()
        calls: list[dict[str, Any]] = []

        async def fake_runner(db, **kw):
            calls.append(kw)
            kw["alert_episode_ids"].append(SITE_ALERT_ID)
            return 1

        await decl.rerun_site_detectors_after_declaration(
            "t_decl", "g_decl", session_factory=fac, runner=fake_runner
        )
    finally:
        await engine.dispose()

    assert len(calls) == 1
    assert len(enqueue_spy.calls) == 1
    call = enqueue_spy.calls[0]
    assert call["reason"] == "live"
    assert call["tenant_id"] == "t_decl" and call["greenhouse_id"] == "g_decl"
    assert call["episode_ids"] == [SITE_ALERT_ID]
    assert call["in_transaction"] is False
