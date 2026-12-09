"""Daily site channel inventory refresh (ADR-026 §5.3).

Runs as a background task of the API lifespan (single replica, ADR-009 §0.3).
Each active scope is refreshed in its own session so one failing scope never
rolls back or blocks the others.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_inventory import refresh_site_inventory
from src.api.services.site_inventory_settings import SiteInventorySettings
from src.config import SITE_INVENTORY_DAILY_WINDOW_HOURS
from src.db.models import RawReading
from src.db.session import AsyncSessionLocal

logger = logging.getLogger("api.site_inventory_daily")


async def list_active_scopes(
    db: AsyncSession, *, since: dt.datetime
) -> list[tuple[str, str]]:
    """Distinct (tenant_id, greenhouse_id) with real readings since ``since``."""
    stmt = (
        select(RawReading.tenant_id, RawReading.greenhouse_id)
        .where(
            RawReading.timestamp >= since,
            or_(
                RawReading.source.is_(None),
                ~RawReading.source.startswith("synthetic:"),
            ),
        )
        .distinct()
    )
    rows = (await db.execute(stmt)).all()
    return sorted((str(t), str(g)) for t, g in rows)


async def run_daily_refresh_once(now: dt.datetime | None = None) -> int:
    """Refresh every active scope once; return how many completed."""
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS)

    async with AsyncSessionLocal() as db:
        scopes = await list_active_scopes(db, since=since)

    completed = 0
    for tenant_id, greenhouse_id in scopes:
        try:
            async with AsyncSessionLocal() as db:
                await refresh_site_inventory(
                    db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    span_start=since,
                    span_end=now,
                    trigger="daily",
                )
                await db.commit()
            completed += 1
        except Exception:
            logger.exception(
                "Daily site inventory refresh failed for tenant=%s greenhouse=%s",
                tenant_id,
                greenhouse_id,
            )
    return completed


async def daily_refresh_loop() -> None:
    """Sleep the first delay, then refresh and sleep the interval, forever."""
    settings = SiteInventorySettings.from_env()
    await asyncio.sleep(settings.daily_first_delay_seconds)
    while True:
        try:
            count = await run_daily_refresh_once()
            logger.info("Daily site inventory refresh done: %d scope(s).", count)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily site inventory refresh run failed.")
        await asyncio.sleep(settings.daily_interval_seconds)
