"""Daily site channel inventory refresh (ADR-026 §5.3).

Runs as a background task of the API lifespan (single replica, ADR-009 §0.3).
Each active scope is refreshed in its own session so one failing scope never
rolls back or blocks the others.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_inventory import refresh_site_inventory
from src.api.services.site_inventory_settings import SiteInventorySettings
from src.config import SITE_INVENTORY_DAILY_WINDOW_HOURS
from src.db.models import RawReading
from src.db.provenance import non_synthetic_source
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
            non_synthetic_source(RawReading.source),
        )
        .distinct()
    )
    rows = (await db.execute(stmt)).all()
    return sorted((str(t), str(g)) for t, g in rows)


async def run_daily_refresh_once(now: dt.datetime | None = None) -> int:
    """Refresh every active scope once; return how many did not fail.

    Each scope runs with the ``raise_on_error`` flag set, so a refresh that failed and
    rolled back is counted as failed, not as completed (ADR-028 §3, review N5).
    A scope whose window has no rows returns no events and counts as not
    failed. Before returning, exactly one summary line is logged: the scopes
    listed, ok and failed, and the events written; at WARNING when at least
    one scope failed, at INFO otherwise.
    """
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    since = now - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS)

    async with AsyncSessionLocal() as db:
        scopes = await list_active_scopes(db, since=since)

    ok = 0
    failed = 0
    events_written = 0
    for tenant_id, greenhouse_id in scopes:
        try:
            async with AsyncSessionLocal() as db:
                events = await refresh_site_inventory(
                    db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    span_start=since,
                    span_end=now,
                    trigger="daily",
                    raise_on_error=True,
                )
                await db.commit()
            ok += 1
            events_written += len(events)
        except Exception:
            failed += 1
            logger.exception(
                "Daily site inventory refresh failed for tenant=%s greenhouse=%s",
                tenant_id,
                greenhouse_id,
            )
    logger.log(
        logging.WARNING if failed else logging.INFO,
        "Daily site inventory refresh: %d scope(s) listed, %d ok, %d failed, %d event(s) written",
        len(scopes),
        ok,
        failed,
        events_written,
    )
    return ok


async def daily_refresh_loop() -> None:
    """Sleep the first delay, then refresh and sleep the interval, forever."""
    settings = SiteInventorySettings.from_env()
    await asyncio.sleep(settings.daily_first_delay_seconds)
    while True:
        try:
            # run_daily_refresh_once logs the one summary line per run.
            await run_daily_refresh_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily site inventory refresh run failed.")
        await asyncio.sleep(settings.daily_interval_seconds)
