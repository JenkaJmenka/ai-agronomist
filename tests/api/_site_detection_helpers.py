"""Shared doubles and fixtures of the ADR-056 enqueue tests (ADR-056 D9, review N6).

Not collected by pytest (the ``tests/api/_*`` pattern). This is the only module
that imports private names from other test modules; ``test_site_detection_enqueue``
and ``tests/api/llm/test_f1_site_detector_alerts_e2e.py`` import these names
from here only.

Taken from the source test modules (re-exported unchanged):

- ``tests/api/test_anomaly_episode_persistence.py``: ``FIXTURE_A``, ``GH_ID``,
  ``TENANT``, ``_mock_detector``, ``_run_async_upload``.
- ``tests/api/test_site_detection_runner.py``: ``GH2``, ``T_EP``,
  ``FakeDetector``, ``_seed``, ``at``, ``GH`` (as ``RUN_GH``), ``TENANT`` (as
  ``RUN_TENANT``), ``_run`` (as ``_runner_run``).
- ``tests/api/test_site_detection_triggers.py``: ``NOW``, ``_FakeRun``,
  ``_row``, ``_seed`` (as ``_seed_rows``), ``_sync_upload``, the ``factory``
  fixture and the autouse ``_enabled`` fixture (it clears
  ``SITE_DETECTORS_ENABLED`` and ``SITE_INVENTORY_ENABLED``; a module that
  imports it gets it as its own autouse fixture).
- ``tests/api/test_site_inventory_upload_hooks.py``: ``_Db``.

Defined here: ``SITE_ALERT_ID``, ``_EnqueueSpy``, the ``enqueue_spy`` fixture,
``_FailingRelease``, ``_UploadSpies``, ``_AlertRun``, ``_alert_ids`` and the
seeding helpers ``_seed_anomaly`` and ``_seed_detector_episode`` (ADR-056 D8).
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services import cold_run_upload as cold_mod
from src.api.services import site_detection_runner as runner_mod
from src.api.services.llm import explain_enqueue
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.workers import upload_consumer as consumer_mod
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
)
from tests.api.test_site_detection_runner import GH2, T_EP, FakeDetector, _seed, at
from tests.api.test_site_detection_runner import GH as RUN_GH
from tests.api.test_site_detection_runner import TENANT as RUN_TENANT
from tests.api.test_site_detection_runner import _run as _runner_run
from tests.api.test_site_detection_triggers import (
    NOW,
    _enabled,
    _FakeRun,
    _row,
    _sync_upload,
    factory,
)
from tests.api.test_site_detection_triggers import _seed as _seed_rows
from tests.api.test_site_inventory_upload_hooks import _Db

SITE_ALERT_ID = "site-alert-sdx1"


class _EnqueueSpy:
    """Records the kwargs of each call and whether the session was in a transaction."""

    def __init__(self, *, raises: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.raises = raises

    async def __call__(self, db: AsyncSession, **kw: Any) -> None:
        self.calls.append({**kw, "in_transaction": db.in_transaction()})
        if self.raises:
            raise RuntimeError("enqueue boom")


@pytest.fixture
def enqueue_spy(monkeypatch: pytest.MonkeyPatch) -> _EnqueueSpy:
    spy = _EnqueueSpy()
    monkeypatch.setattr(explain_enqueue, "enqueue_explanations", spy)
    return spy


async def _alert_ids(db: AsyncSession, gh: str) -> list[str]:
    stmt = (
        select(AnomalyEpisodeRecord.id)
        .where(AnomalyEpisodeRecord.tenant_id == RUN_TENANT, AnomalyEpisodeRecord.greenhouse_id == gh)
        .order_by(AnomalyEpisodeRecord.onset_ts)
    )
    return list((await db.execute(stmt)).scalars())


class _FailingRelease:
    """A SAVEPOINT whose release fails after its body completed: rolled back, then raises."""

    def __init__(self, tx: Any) -> None:
        self.tx = tx
        self.body_ok = False

    async def __aenter__(self) -> Any:
        return await self.tx.__aenter__()

    async def __aexit__(self, et: Any, exc: Any, tb: Any) -> Any:
        if et is not None:
            return await self.tx.__aexit__(et, exc, tb)
        self.body_ok = True
        err = RuntimeError("savepoint release boom")
        await self.tx.__aexit__(RuntimeError, err, None)
        raise err


def _seed_anomaly(
    db: AsyncSession,
    *,
    episode_id: str,
    onset: dt.datetime,
    end: Optional[dt.datetime],
    tenant_id: str = TENANT,
    greenhouse_id: str = GH_ID,
    channel: str = "temperature",
    detector: str = "stuck_tolerant",
) -> None:
    """Add one ``anomaly_episodes`` row of a site alert (not flushed)."""
    db.add(
        AnomalyEpisodeRecord(
            id=episode_id,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            channel=channel,
            detector=detector,
            fault_type="stuck_fault",
            onset_ts=onset,
            end_ts=end or onset,
            detected_ts=onset,
            duration_seconds=int(((end or onset) - onset).total_seconds()),
            severity="unclassified",
            is_ongoing=end is None,
            path="upload",
        )
    )


def _seed_detector_episode(
    db: AsyncSession,
    *,
    binding_key: str,
    onset: dt.datetime,
    end: Optional[dt.datetime],
    anomaly_episode_id: Optional[str],
    mode: str = "alert",
    is_ongoing: bool = False,
    tenant_id: str = TENANT,
    greenhouse_id: str = GH_ID,
    detector_id: str = "stuck_tolerant",
) -> None:
    """Add one ``site_detector_episodes`` row (not flushed)."""
    db.add(
        SiteDetectorEpisode(
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=binding_key,
            channel="temperature",
            channels=["temperature"],
            mode=mode,
            onset_ts=onset,
            detected_ts=onset,
            end_ts=end,
            is_ongoing=is_ongoing,
            trigger="upload",
            anomaly_episode_id=anomaly_episode_id,
        )
    )


class _UploadSpies:
    """run_site_detectors persists one anomaly_episodes row and hands its id out.

    With ``link_inserted`` the spy also writes a linked alert-mode
    ``site_detector_episodes`` row for that id inside the upload span.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, link_inserted: bool = False) -> None:
        self.run_calls: list[dict[str, Any]] = []
        self.upload_ids: list[list[str]] = []

        async def run_spy(db: AsyncSession, **kw: Any) -> int:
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
            if link_inserted:
                _seed_detector_episode(
                    db,
                    binding_key="b-inserted",
                    onset=kw["span_start"],
                    end=kw["span_end"],
                    anomaly_episode_id=SITE_ALERT_ID,
                    tenant_id=kw["tenant_id"],
                    greenhouse_id=kw["greenhouse_id"],
                )
            await db.flush()
            kw["alert_episode_ids"].append(SITE_ALERT_ID)
            return 1

        monkeypatch.setattr(runner_mod, "run_site_detectors", run_spy)

        for mod in (cold_mod, consumer_mod):
            real = mod.persist_upload_episodes

            async def capture(*a: Any, _real: Any = real, **kw: Any) -> list[str]:
                out = await _real(*a, **kw)
                self.upload_ids.append(list(out))
                return out

            monkeypatch.setattr(mod, "persist_upload_episodes", capture)


class _AlertRun(_FakeRun):
    """The timer fake run that also hands an alert id out, when given one."""

    def __init__(self, alert_id: str | None) -> None:
        super().__init__()
        self.alert_id = alert_id

    async def __call__(self, db: AsyncSession, **kw: Any) -> int:
        written = await super().__call__(db, **kw)
        if self.alert_id is not None:
            kw["alert_episode_ids"].append(self.alert_id)
        return written


__all__ = [
    "FIXTURE_A",
    "GH2",
    "GH_ID",
    "NOW",
    "RUN_GH",
    "RUN_TENANT",
    "SITE_ALERT_ID",
    "TENANT",
    "T_EP",
    "FakeDetector",
    "_AlertRun",
    "_Db",
    "_EnqueueSpy",
    "_FailingRelease",
    "_FakeRun",
    "_UploadSpies",
    "_alert_ids",
    "_enabled",
    "_mock_detector",
    "_row",
    "_run_async_upload",
    "_runner_run",
    "_seed",
    "_seed_anomaly",
    "_seed_detector_episode",
    "_seed_rows",
    "_sync_upload",
    "at",
    "enqueue_spy",
    "factory",
]
