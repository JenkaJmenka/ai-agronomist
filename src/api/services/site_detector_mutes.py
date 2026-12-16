"""Operator mutes of site detector kinds, per greenhouse.

A mute is one ``site_detector_mutes`` row per (tenant, greenhouse,
detector_id). A muted kind runs in shadow exactly as if its
``SITE_DETECTOR_ALERTING_ENABLED`` switch were off; a mute can only take
alerting away, never turn it on. ``effective_alerting`` is the one place the
three inputs (code switch, env kill switch, mute) are combined for a reader.

Every function filters by tenant and greenhouse; none commits.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from typing import Mapping

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src import config
from src.db.models import SiteDetectorMute
from src.db.upsert import dialect_insert

logger = logging.getLogger(__name__)


async def list_mutes(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> dict[str, SiteDetectorMute]:
    """The mute rows of one greenhouse, keyed by detector id."""
    rows = (
        await db.execute(
            select(SiteDetectorMute).where(
                SiteDetectorMute.tenant_id == tenant_id,
                SiteDetectorMute.greenhouse_id == greenhouse_id,
            )
        )
    ).scalars().all()
    return {r.detector_id: r for r in rows}


async def muted_detector_ids(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> frozenset[str]:
    """Detector ids muted at one greenhouse."""
    rows = (
        await db.execute(
            select(SiteDetectorMute.detector_id).where(
                SiteDetectorMute.tenant_id == tenant_id,
                SiteDetectorMute.greenhouse_id == greenhouse_id,
            )
        )
    ).scalars().all()
    return frozenset(rows)


async def set_detector_mute(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str,
    muted: bool,
    operator_id: str,
) -> SiteDetectorMute | None:
    """Mute or unmute one kind; return the mute row, or None when unmuted.

    Muting an already muted kind keeps the first ``muted_by`` / ``muted_at``:
    the insert is ``ON CONFLICT DO NOTHING`` on the primary key, so two
    concurrent mutes both succeed and the first one wins. ``operator_id`` (an
    email) is stored only while muted and never logged (ADR-081 §2).
    Flushes, never commits.
    """
    where = (
        SiteDetectorMute.tenant_id == tenant_id,
        SiteDetectorMute.greenhouse_id == greenhouse_id,
        SiteDetectorMute.detector_id == detector_id,
    )
    if not muted:
        result = await db.execute(delete(SiteDetectorMute).where(*where))
        await db.flush()
        if result.rowcount:
            logger.info(
                "site detector %s mute set for tenant=%s greenhouse=%s muted=%s",
                detector_id, tenant_id, greenhouse_id, False,
            )
        return None
    result = await db.execute(
        dialect_insert(db)(SiteDetectorMute)
        .values(
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            muted_by=operator_id,
            muted_at=dt.datetime.now(dt.timezone.utc),
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "greenhouse_id", "detector_id"]
        )
    )
    await db.flush()
    if result.rowcount:
        logger.info(
            "site detector %s mute set for tenant=%s greenhouse=%s muted=%s",
            detector_id, tenant_id, greenhouse_id, True,
        )
    return (
        await db.execute(
            select(SiteDetectorMute)
            .where(*where)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def forced_off_detector_ids() -> frozenset[str]:
    """Ids the env kill switch forces off, read from the raw env var now.

    Same parsing as the import-time application in ``src.config``.
    """
    return config.site_detector_alerting_forced_off_ids(
        config.SITE_DETECTOR_ALERTING_ENABLED,
        os.environ.get(config.SITE_DETECTOR_ALERTING_FORCE_OFF_ENV),
    )


def effective_alerting(
    detector_id: str,
    *,
    muted: frozenset[str] | set[str] | Mapping[str, object],
    forced_off: frozenset[str],
) -> bool:
    """Code switch on, not forced off by the env kill switch, and not muted."""
    switch_on = config.SITE_DETECTOR_ALERTING_ENABLED.get(detector_id) is True
    return switch_on and detector_id not in forced_off and detector_id not in muted


__all__ = [
    "effective_alerting",
    "forced_off_detector_ids",
    "list_mutes",
    "muted_detector_ids",
    "set_detector_mute",
]
