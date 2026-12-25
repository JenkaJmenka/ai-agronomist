"""Site-detector alert ids reach enqueue_explanations at every trigger site (ADR-056 D1, D2).

``run_site_detectors`` hands the ids of the ``anomaly_episodes`` rows that
``write_alert_rows`` inserted to an optional caller list; the two upload sites,
the timer and the declaration re-run offer them to ``enqueue_explanations``
after their commit. The enqueue spy records its kwargs and whether the session
was inside a transaction at call time (False: the caller committed first).

ADR-056 D8: an upload also offers the linked alert rows whose detector episodes
overlap its span (``linked_alert_episode_ids``), so a site alert that a cap
cut, that was written with ``LLM_ENABLED`` off or whose explanation failed is
offered again. ADR-056 D9: the declaration re-run logs an enqueue failure under
its own message. The doubles live in ``tests/api/_site_detection_helpers.py``.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import site_channel_declaration as decl
from src.api.services import site_detection_alerts as alerts_mod
from src.api.services import site_detection_runner as runner_mod
from src.api.services import site_detection_timer as timer_mod
from src.api.services.llm import explain_enqueue
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, RawReading
from tests._rolling_z_alert_list import every_scored_column_alerts
from tests.api._site_detection_helpers import (
    FIXTURE_A,
    GH2,
    GH_ID,
    NOW,
    RUN_GH,
    SITE_ALERT_ID,
    T_EP,
    TENANT,
    FakeDetector,
    _AlertRun,
    _alert_ids,
    _Db,
    _enabled,  # noqa: F401  (autouse fixture)
    _EnqueueSpy,
    _FailingRelease,
    _row,
    _run_async_upload,
    _runner_run,
    _seed,
    _seed_anomaly,
    _seed_detector_episode,
    _seed_rows,
    _sync_upload,
    _UploadSpies,
    at,
    enqueue_spy,  # noqa: F401  (fixture)
    factory,  # noqa: F401  (fixture)
)

UTC = dt.timezone.utc
LINKED_ID = "site-alert-linked"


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

    async def write_then_fail(db: AsyncSession, **kw: Any) -> list[str]:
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

    def begin_nested() -> Any:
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


# ----------------------------- upload sites ------------------------------- #


async def _assert_upload_offer(
    db: AsyncSession,
    spies: _UploadSpies,
    enqueue_spy: _EnqueueSpy,  # noqa: F811
    tail: tuple[str, ...] = (SITE_ALERT_ID,),
) -> None:
    assert len(spies.run_calls) == 1
    assert len(spies.upload_ids) == 1
    own = spies.upload_ids[0]
    assert own, "fixture A must produce upload episodes"
    assert len(enqueue_spy.calls) == 1
    call = enqueue_spy.calls[0]
    assert call["reason"] == "upload"
    assert call["tenant_id"] == TENANT and call["greenhouse_id"] == GH_ID
    assert call["episode_ids"] == own + list(tail)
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
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        await _assert_upload_offer(db, spies, enqueue_spy)


async def test_async_finalize_offers_alert_ids_after_upload_ids(monkeypatch, enqueue_spy) -> None:
    spies = _UploadSpies(monkeypatch)
    async with _Db() as db:
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            await _run_async_upload(db, FIXTURE_A, persist=True)
        await _assert_upload_offer(db, spies, enqueue_spy)


# ----------------------------- timer -------------------------------------- #


async def _one_due_scope(fac: async_sessionmaker[AsyncSession]) -> None:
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
    calls = await _declaration_rerun()

    assert len(calls) == 1
    assert len(enqueue_spy.calls) == 1
    call = enqueue_spy.calls[0]
    assert call["reason"] == "live"
    assert call["tenant_id"] == "t_decl" and call["greenhouse_id"] == "g_decl"
    assert call["episode_ids"] == [SITE_ALERT_ID]
    assert call["in_transaction"] is False


async def _declaration_rerun() -> list[dict[str, Any]]:
    """Run the declaration re-run once on a fresh database; return the runner calls."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    calls: list[dict[str, Any]] = []
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        fac = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        newest = dt.datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        async with fac() as db:
            db.add(RawReading(tenant_id="t_decl", greenhouse_id="g_decl", timestamp=newest,
                              source="csv", data={"a": 1}))
            await db.commit()

        async def fake_runner(db: AsyncSession, **kw: Any) -> int:
            calls.append(kw)
            kw["alert_episode_ids"].append(SITE_ALERT_ID)
            return 1

        await decl.rerun_site_detectors_after_declaration(
            "t_decl", "g_decl", session_factory=fac, runner=fake_runner
        )
    finally:
        await engine.dispose()
    return calls


async def test_declaration_rerun_enqueue_failure_logs_own_message(
    monkeypatch, caplog
) -> None:
    spy = _EnqueueSpy(raises=True)
    monkeypatch.setattr(explain_enqueue, "enqueue_explanations", spy)
    caplog.set_level(logging.WARNING, logger=decl.__name__)

    calls = await _declaration_rerun()

    assert len(calls) == 1
    assert len(spy.calls) == 1  # the raising call really happened
    messages = [r.getMessage() for r in caplog.records]
    assert any(
        r.levelno == logging.WARNING
        and "Explanation enqueue after site detector re-run failed" in r.getMessage()
        for r in caplog.records
    ), messages
    assert not any("site detector re-run after declaration failed" in m for m in messages), messages


# ----------------------------- linked alert ids (ADR-056 D8) -------------- #

SPAN_START = dt.datetime(2026, 12, 10, tzinfo=UTC)
SPAN_END = dt.datetime(2026, 12, 20, tzinfo=UTC)


def _day(day: int, hour: int = 0) -> dt.datetime:
    return dt.datetime(2026, 12, day, hour, tzinfo=UTC)


async def test_linked_alert_ids_cover_the_upload_span(db_session) -> None:
    db = db_session
    seeded = {
        # returned
        "a-in": (_day(12), _day(13)),
        "a-before-start": (_day(8), _day(11)),
        "a-ongoing": (_day(15), None),
        "a-shared": (_day(11), _day(17)),
        # not returned
        "a-ended": (_day(1), _day(5)),
        "a-late": (_day(21), _day(22)),
        "a-shadow": (_day(12, 6), _day(13)),
        "a-other-gh": (_day(12, 7), _day(13)),
    }
    for eid, (onset, end) in seeded.items():
        _seed_anomaly(
            db, episode_id=eid, onset=onset, end=end, channel=f"ch-{eid}",
            greenhouse_id="gh-other" if eid == "a-other-gh" else GH_ID,
        )
    _seed_detector_episode(db, binding_key="b-in", onset=_day(12), end=_day(13), anomaly_episode_id="a-in")
    _seed_detector_episode(
        db, binding_key="b-before", onset=_day(8), end=_day(11), anomaly_episode_id="a-before-start"
    )
    _seed_detector_episode(
        db, binding_key="b-ongoing", onset=_day(15), end=None, is_ongoing=True,
        anomaly_episode_id="a-ongoing",
    )
    _seed_detector_episode(db, binding_key="b-shared-1", onset=_day(11), end=_day(12),
                           anomaly_episode_id="a-shared")
    _seed_detector_episode(db, binding_key="b-shared-2", onset=_day(16), end=_day(17),
                           anomaly_episode_id="a-shared")
    _seed_detector_episode(db, binding_key="b-ended", onset=_day(1), end=_day(5), anomaly_episode_id="a-ended")
    _seed_detector_episode(db, binding_key="b-late", onset=_day(21), end=_day(22), anomaly_episode_id="a-late")
    _seed_detector_episode(
        db, binding_key="b-shadow", onset=_day(12, 6), end=_day(13), mode="shadow",
        anomaly_episode_id="a-shadow",
    )
    _seed_detector_episode(db, binding_key="b-unlinked", onset=_day(12, 3), end=_day(13), anomaly_episode_id=None)
    _seed_detector_episode(
        db, binding_key="b-other-gh", onset=_day(12, 7), end=_day(13), anomaly_episode_id="a-other-gh",
        greenhouse_id="gh-other",
    )
    await db.commit()

    ids = await alerts_mod.linked_alert_episode_ids(
        db, tenant_id=TENANT, greenhouse_id=GH_ID, span_start=SPAN_START, span_end=SPAN_END
    )

    assert ids == ["a-before-start", "a-shared", "a-in", "a-ongoing"]


async def test_linked_alert_ids_error_returns_empty_and_keeps_session(
    db_session, monkeypatch, caplog
) -> None:
    db = db_session
    _seed_anomaly(db, episode_id="a-in", onset=_day(12), end=_day(13))
    _seed_detector_episode(db, binding_key="b-in", onset=_day(12), end=_day(13), anomaly_episode_id="a-in")
    await db.commit()
    real_execute = db.execute
    failed: list[bool] = []

    async def execute_fails_once(*a: Any, **kw: Any) -> Any:
        if not failed:
            failed.append(True)
            raise RuntimeError("linked lookup boom")
        return await real_execute(*a, **kw)

    monkeypatch.setattr(db, "execute", execute_fails_once)
    caplog.set_level(logging.WARNING, logger=alerts_mod.__name__)

    ids = await alerts_mod.linked_alert_episode_ids(
        db, tenant_id=TENANT, greenhouse_id=GH_ID, span_start=SPAN_START, span_end=SPAN_END
    )

    assert ids == []
    assert failed == [True]
    assert any(r.levelno == logging.WARNING and r.name == alerts_mod.__name__ for r in caplog.records)
    # The same session still works: a query, a write and a commit.
    assert (await db.execute(select(AnomalyEpisodeRecord.id))).scalars().all() == ["a-in"]
    _seed_anomaly(db, episode_id="a-after", onset=_day(14), end=_day(15), channel="after")
    await db.commit()
    assert set((await db.execute(select(AnomalyEpisodeRecord.id))).scalars()) == {"a-in", "a-after"}
    assert await alerts_mod.linked_alert_episode_ids(
        db, tenant_id=TENANT, greenhouse_id=GH_ID, span_start=SPAN_START, span_end=SPAN_END
    ) == ["a-in"]


async def test_linked_alert_ids_db_error_keeps_uncommitted_rows(db_session, monkeypatch, caplog) -> None:
    """A real database error inside the lookup leaves the caller's uncommitted rows (ADR-056 D10).

    Both upload sites call the lookup before their commit. The failing SQL runs
    through the original ``db.execute`` and must run inside the SAVEPOINT
    (``nested == [True]``); the flushed, uncommitted row survives the commit.
    """
    db = db_session
    _seed_anomaly(db, episode_id="a-in", onset=_day(12), end=_day(13))
    _seed_detector_episode(db, binding_key="b-in", onset=_day(12), end=_day(13), anomaly_episode_id="a-in")
    await db.commit()
    _seed_anomaly(db, episode_id="a-pending", onset=_day(14), end=_day(15), channel="pending")
    await db.flush()
    real_execute = db.execute
    nested: list[bool] = []
    errors: list[str] = []

    async def execute_db_error_once(*a: Any, **kw: Any) -> Any:
        if not nested:
            nested.append(db.in_nested_transaction())
            try:
                await real_execute(text("SELECT * FROM no_such_table"))
            except Exception as exc:
                errors.append(type(exc).__name__)
                raise
        return await real_execute(*a, **kw)

    monkeypatch.setattr(db, "execute", execute_db_error_once)
    caplog.set_level(logging.WARNING, logger=alerts_mod.__name__)

    ids = await alerts_mod.linked_alert_episode_ids(
        db, tenant_id=TENANT, greenhouse_id=GH_ID, span_start=SPAN_START, span_end=SPAN_END
    )

    assert ids == []
    assert nested == [True]
    assert errors == ["OperationalError"]
    assert any(r.levelno == logging.WARNING and r.name == alerts_mod.__name__ for r in caplog.records)
    await db.commit()
    assert set((await db.execute(select(AnomalyEpisodeRecord.id))).scalars()) == {"a-in", "a-pending"}


# FIXTURE_A's raw rows run from 2026-12-14 00:00 to 2026-12-26 00:00.
_LINKED_ONSET = _day(20)
_OLD_ID = "site-alert-ended-before"


async def _seed_linked_alerts(db: AsyncSession, *, explanation: dict[str, Any] | None = None) -> None:
    """A linked alert inside FIXTURE_A's span and one ending before its first timestamp."""
    _seed_anomaly(db, episode_id=LINKED_ID, onset=_LINKED_ONSET, end=_day(20, 6), channel="linked")
    _seed_detector_episode(
        db, binding_key="b-linked", onset=_LINKED_ONSET, end=_day(20, 6), anomaly_episode_id=LINKED_ID
    )
    _seed_anomaly(db, episode_id=_OLD_ID, onset=_day(1), end=_day(5), channel="old")
    _seed_detector_episode(db, binding_key="b-old", onset=_day(1), end=_day(5), anomaly_episode_id=_OLD_ID)
    if explanation is not None:
        db.add(EpisodeExplanation(episode_id=LINKED_ID, tenant_id=TENANT, greenhouse_id=GH_ID, **explanation))
    await db.commit()


async def test_sync_upload_offers_linked_alert_rows_in_span(monkeypatch, enqueue_spy) -> None:  # noqa: F811
    spies = _UploadSpies(monkeypatch)
    async with _Db() as db:
        await _seed_linked_alerts(db)
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        await _assert_upload_offer(db, spies, enqueue_spy, (SITE_ALERT_ID, LINKED_ID))


async def test_async_finalize_offers_linked_alert_rows_in_span(monkeypatch, enqueue_spy) -> None:  # noqa: F811
    spies = _UploadSpies(monkeypatch)
    async with _Db() as db:
        await _seed_linked_alerts(db)
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            await _run_async_upload(db, FIXTURE_A, persist=True)
        await _assert_upload_offer(db, spies, enqueue_spy, (SITE_ALERT_ID, LINKED_ID))


async def test_upload_offers_inserted_alert_once_when_also_linked(monkeypatch, enqueue_spy) -> None:  # noqa: F811
    spies = _UploadSpies(monkeypatch, link_inserted=True)
    async with _Db() as db:
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        await _assert_upload_offer(db, spies, enqueue_spy, (SITE_ALERT_ID,))


def _real_enqueue(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """LLM on, caps above the upload's episode count, publish recorded, site run writes nothing."""
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "1000")
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "100000")
    monkeypatch.delenv("LLM_MAX_SERIES_LEN", raising=False)
    published: list[str] = []

    async def publish(routing_key: str, payload: Any, *, attempt: int = 0) -> None:
        published.append(payload.episode_id)

    async def run_nothing(db: AsyncSession, **kw: Any) -> int:
        return 0

    monkeypatch.setattr(explain_enqueue, "publish_json", publish)
    monkeypatch.setattr(runner_mod, "run_site_detectors", run_nothing)
    return published


async def _explanation_state(db: AsyncSession, episode_id: str) -> tuple[str, str | None] | None:
    row = (
        await db.execute(
            select(EpisodeExplanation.status, EpisodeExplanation.error).where(
                EpisodeExplanation.episode_id == episode_id
            )
        )
    ).one_or_none()
    return None if row is None else (row[0], row[1])


async def test_upload_requeues_failed_linked_alert_row(monkeypatch) -> None:
    published = _real_enqueue(monkeypatch)
    async with _Db() as db:
        await _seed_linked_alerts(db, explanation={"status": "failed", "error": "publish_failed"})
        assert await _explanation_state(db, LINKED_ID) == ("failed", "publish_failed")
        response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        assert await _explanation_state(db, LINKED_ID) == ("pending", None)
        assert await _explanation_state(db, _OLD_ID) is None
    assert published.count(LINKED_ID) == 1
    assert _OLD_ID not in published


async def test_upload_offers_linked_alert_without_row(monkeypatch) -> None:
    published = _real_enqueue(monkeypatch)
    async with _Db() as db:
        await _seed_linked_alerts(db)
        assert await _explanation_state(db, LINKED_ID) is None
        response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        assert await _explanation_state(db, LINKED_ID) == ("pending", None)
        assert await _explanation_state(db, _OLD_ID) is None
    assert published.count(LINKED_ID) == 1
    assert _OLD_ID not in published
