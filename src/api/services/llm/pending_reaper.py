"""Reap stale 'pending' explanation rows (ADR-031 §9, review-f1 N5).

A pending row stays 'pending' forever when the process dies between its commit
and its publish, or when marking it publish_failed fails. A background task of
the single-replica API (ADR-009 §0.3) marks such rows 'failed' with error
'stale_pending'. The consumer still explains a reaped row when its message
arrives late: it skips only explained/unknown rows with the same evidence hash.
The same loop also fails stale pending F2 channel-mapping runs (ADR-057 D1).

Imports no provider SDK.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import literal_column, select, update

from src.api.services.llm.settings import LlmSettings
from src.db.models import ChannelMappingRun, EpisodeExplanation

logger = logging.getLogger("api.llm_pending_reaper")

STALE_PENDING_ERROR = "stale_pending"

# Inlined, not bound: SQL reads status = 'pending', so the partial index applies (ADR-060 D3).
_PENDING_LITERAL = literal_column("'pending'")


async def reap_stale_pending(now: datetime | None = None) -> int:
    """Mark pending rows older than the max age 'failed'; return the rows changed.

    One UPDATE and one commit per tenant; a failing tenant is logged and does
    not stop the others.
    """
    # Looked up on the module at call time so a test can patch it.
    from src.db import session as db_session

    settings = LlmSettings.from_env()
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.pending_max_age_seconds)

    async with db_session.AsyncSessionLocal() as session:
        result = await session.execute(
            select(EpisodeExplanation.tenant_id)
            .where(
                EpisodeExplanation.status == "pending",
                EpisodeExplanation.created_at < cutoff,
            )
            .distinct()
        )
        tenant_ids = [row[0] for row in result.all()]

    total = 0
    for tenant_id in tenant_ids:
        try:
            async with db_session.AsyncSessionLocal() as session:
                res = await session.execute(
                    update(EpisodeExplanation)
                    .where(
                        EpisodeExplanation.tenant_id == tenant_id,
                        EpisodeExplanation.status == "pending",
                        EpisodeExplanation.created_at < cutoff,
                    )
                    .values(status="failed", error=STALE_PENDING_ERROR)
                    .execution_options(synchronize_session=False)
                )
                await session.commit()
                total += res.rowcount or 0
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Stale pending reap failed for tenant %s", tenant_id)

    if total > 0:
        logger.info(
            "Reaped %d stale pending explanation row(s) older than %ds across %d tenant(s)",
            total,
            settings.pending_max_age_seconds,
            len(tenant_ids),
        )
    return total


async def reap_stale_mapping_runs(now: datetime | None = None) -> int:
    """Mark pending mapping runs older than the max age 'failed'; return the rows changed.

    ADR-057 D1. One UPDATE and one commit per tenant; a failing tenant is
    logged and does not stop the others. A late message for a reaped run is
    ignored by the consumer (the run is no longer pending).
    """
    # Looked up on the module at call time so a test can patch it.
    from src.db import session as db_session

    settings = LlmSettings.from_env()
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=settings.pending_max_age_seconds)

    async with db_session.AsyncSessionLocal() as session:
        result = await session.execute(
            select(ChannelMappingRun.tenant_id)
            .where(
                ChannelMappingRun.status == _PENDING_LITERAL,
                ChannelMappingRun.created_at < cutoff,
            )
            .distinct()
        )
        tenant_ids = [row[0] for row in result.all()]

    total = 0
    for tenant_id in tenant_ids:
        try:
            async with db_session.AsyncSessionLocal() as session:
                res = await session.execute(
                    update(ChannelMappingRun)
                    .where(
                        ChannelMappingRun.tenant_id == tenant_id,
                        ChannelMappingRun.status == _PENDING_LITERAL,
                        ChannelMappingRun.created_at < cutoff,
                    )
                    .values(status="failed", error=STALE_PENDING_ERROR)
                    .execution_options(synchronize_session=False)
                )
                await session.commit()
                total += res.rowcount or 0
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Stale pending mapping run reap failed for tenant %s", tenant_id)

    if total > 0:
        logger.info(
            "Reaped %d stale pending mapping run(s) older than %ds across %d tenant(s)",
            total,
            settings.pending_max_age_seconds,
            len(tenant_ids),
        )
    return total


async def pending_reaper_loop() -> None:
    """Sleep the interval, then reap explanations and mapping runs, forever.

    Each reaper runs in its own try, so a failure of one never skips the other
    (ADR-057 D1); errors are logged, cancel propagates.
    """
    settings = LlmSettings.from_env()
    while True:
        await asyncio.sleep(settings.pending_reap_interval_seconds)
        try:
            await reap_stale_pending()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Stale pending explanation reap run failed.")
        try:
            await reap_stale_mapping_runs()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Stale pending mapping run reap failed.")
