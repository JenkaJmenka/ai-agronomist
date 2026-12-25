"""The two production upload call sites of enqueue_explanations (ADR-031 §1, review-f1 B1).

A failing or misconfigured explain enqueue must not break an upload: the
episodes and the site inventory the upload wrote stay committed, the async
job reaches the same terminal status as with the LLM feature off, and the
sync response still reports ``data_persisted``. When the enqueue works, every
published message names a persisted upload episode with a pending row.

Runners: the sync path is ``_sync_upload`` of the inventory hook tests, the
async path (produce, consume, finalize) is ``_run_async_upload``; both run
fixture A, which produces rule-detector episodes.
"""
from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm import explain_enqueue
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation, Job, SiteChannel
from tests._rolling_z_alert_list import every_scored_column_alerts
from tests.api.test_anomaly_episode_persistence import FIXTURE_A, _run_async_upload
from tests.api.test_site_inventory_upload_hooks import _Db, _sync_upload


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    for name in ("LLM_ENABLED", "LLM_MAX_SERIES_LEN", "LLM_EXPLAIN_MAX_PER_UPLOAD", "LLM_DAILY_CALLS_PER_TENANT"):
        monkeypatch.delenv(name, raising=False)


class _Publisher:
    def __init__(self) -> None:
        self.ids: list[str] = []

    async def __call__(self, routing_key: str, payload: Any, *, attempt: int = 0) -> None:
        self.ids.append(payload.episode_id)


@pytest.fixture
def pub(monkeypatch) -> _Publisher:
    p = _Publisher()
    monkeypatch.setattr(explain_enqueue, "publish_json", p)
    return p


@pytest.fixture
def insert_fails(monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []

    async def boom(db, _settings, *, episode_ids, **_kw):
        # Fail mid-insert, after the first read, as the real one would: the
        # read opens a transaction on the caller's session, so a rollback of
        # that session (instead of a savepoint) would expire its objects.
        calls.append(list(episode_ids))
        await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.id.in_(episode_ids)))
        raise RuntimeError("insert failed")

    monkeypatch.setattr(explain_enqueue, "_insert_pending", boom)
    return calls


async def _async_upload(db: AsyncSession) -> None:
    await _run_async_upload(db, FIXTURE_A, persist=True)


async def _job_statuses(db: AsyncSession) -> list[str]:
    return list((await db.execute(select(Job.status))).scalars())


async def _site_channel_keys(db: AsyncSession) -> set[str]:
    return set((await db.execute(select(SiteChannel.channel_key))).scalars())


async def _upload_episode_ids(db: AsyncSession) -> set[str]:
    return set(
        (await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.path == "upload"))).scalars()
    )


async def _explanations(db: AsyncSession) -> dict[str, EpisodeExplanation]:
    return {r.episode_id: r for r in (await db.execute(select(EpisodeExplanation))).scalars()}


async def _baseline_async_status(monkeypatch) -> str:
    """The terminal job status of the same async upload with LLM_ENABLED unset."""
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    async with _Db() as db:
        await _async_upload(db)
        statuses = await _job_statuses(db)
    assert len(statuses) == 1, statuses
    assert statuses[0] != "failed", "baseline upload already fails"
    return statuses[0]


async def _upload_capturing_error(db: AsyncSession) -> BaseException | None:
    """Run the async upload; return its exception instead of raising it.

    The state checks then run first, so a broken finalize reports the job
    status and the rows it lost, not only the traceback.
    """
    try:
        await _async_upload(db)
    except Exception as exc:  # noqa: BLE001 - asserted to be None by the caller
        await db.rollback()
        return exc
    return None


async def _assert_upload_survived(db: AsyncSession, baseline: str, error: BaseException | None) -> None:
    assert await _job_statuses(db) == [baseline], f"job status differs from the LLM-off upload ({error!r})"
    assert await _site_channel_keys(db), "no site_channels rows"
    assert await _upload_episode_ids(db), "no anomaly_episodes rows of path 'upload'"
    assert await _explanations(db) == {}
    assert error is None, f"the upload raised: {error!r}"


async def test_finalize_survives_enqueue_failure(monkeypatch, pub, insert_fails) -> None:
    with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
        baseline = await _baseline_async_status(monkeypatch)
    assert insert_fails == [], "enqueue ran with LLM_ENABLED unset"
    monkeypatch.setenv("LLM_ENABLED", "true")
    async with _Db() as db:
        with every_scored_column_alerts():
            error = await _upload_capturing_error(db)  # must not raise
        assert len(insert_fails) == 1 and insert_fails[0], "the failing insert was not reached"
        await _assert_upload_survived(db, baseline, error)
    assert pub.ids == []


async def test_finalize_survives_malformed_llm_setting(monkeypatch, pub, caplog) -> None:
    baseline = await _baseline_async_status(monkeypatch)
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "abc")
    async with _Db() as db:
        with caplog.at_level(logging.WARNING, logger=explain_enqueue.logger.name):
            error = await _upload_capturing_error(db)  # must not raise
        assert any(
            r.name == explain_enqueue.logger.name and "invalid LLM settings" in r.getMessage()
            for r in caplog.records
        ), "the malformed-settings path was not reached"
        await _assert_upload_survived(db, baseline, error)
    assert pub.ids == []


async def test_sync_upload_survives_enqueue_failure(monkeypatch, pub, insert_fails) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    async with _Db() as db:
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            response = await _sync_upload(db, fixture=FIXTURE_A)  # must not raise
        assert len(insert_fails) == 1 and insert_fails[0], "the failing insert was not reached"
        assert response.data_persisted is True
        assert await _site_channel_keys(db), "no site_channels rows"
        assert await _upload_episode_ids(db), "no anomaly_episodes rows of path 'upload'"
        assert await _explanations(db) == {}
    assert pub.ids == []


async def _sync(db: AsyncSession) -> None:
    await _sync_upload(db, fixture=FIXTURE_A)


@pytest.mark.parametrize("runner", [_sync, _async_upload], ids=["sync", "async"])
async def test_upload_enqueues_for_persisted_episodes(monkeypatch, pub, runner) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    async with _Db() as db:
        with every_scored_column_alerts():  # T-ST-3: fixture A's own episodes are rolling z off the air columns
            await runner(db)
        episode_ids = await _upload_episode_ids(db)
        rows = await _explanations(db)
    assert pub.ids, "no explain message was published"
    assert len(pub.ids) == len(set(pub.ids))
    for eid in pub.ids:
        assert eid in episode_ids, eid
        assert eid in rows, eid
        assert rows[eid].status == "pending", eid
