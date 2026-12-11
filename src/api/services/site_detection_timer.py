"""Timer trigger of the site detectors for live sites (ADR-030 §3.1, §3.2).

Runs as a background task of the API lifespan, next to the daily site
inventory task. Single replica (ADR-009 §0.3): the timer keeps no state in the
process. Its only mark is ``site_detectors.evaluated_to``, which
``run_site_detectors`` advances; a second runner would only repeat reads,
because the episode upsert is idempotent. No lock on purpose.

Each tick:

1. reads ``evaluated_to`` per scope from ``site_detectors`` (the minimum over
   the scope's bindings that have one);
2. lists the scopes with a non-synthetic ``raw_readings`` row later than it
   (``scopes_with_rows_after``). A scope with no evaluated detector row yet
   counts when it has any non-synthetic row in the trailing 7 days;
3. runs ``run_site_detectors(trigger='timer')`` for each listed scope in its
   own session over ``[evaluated_to (or the oldest row of the trailing 7
   days), newest row]`` and commits. One scope's failure is logged and the
   tick goes on; the tick logs one summary line.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_detection_data import (
    newest_raw_timestamp,
    scopes_with_rows_after,
)
from src.api.services.site_detection_runner import run_site_detectors
from src.api.services.site_detection_settings import SiteDetectionSettings
from src.api.services.site_inventory_daily import list_active_scopes
from src.db.models import RawReading, SiteDetector
from src.db.provenance import non_synthetic_source
from src.db.session import AsyncSessionLocal

logger = logging.getLogger("api.site_detection_timer")

# A scope with no evaluated detector row is considered when it has a row in
# this trailing window; its first span starts at the oldest row inside it.
NEW_SCOPE_WINDOW = dt.timedelta(days=7)


def _utc(ts: dt.datetime) -> dt.datetime:
    """A UTC-aware datetime. A naive value (SQLite returns those) is UTC."""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


async def evaluated_to_by_scope(db: AsyncSession) -> dict[tuple[str, str], dt.datetime | None]:
    """``(tenant_id, greenhouse_id)`` -> min ``evaluated_to`` over the scope's bindings.

    Bindings without ``evaluated_to`` (never run, e.g. still calibrating) are
    ignored by the minimum; a scope whose bindings all lack one maps to None.
    """
    stmt = select(
        SiteDetector.tenant_id,
        SiteDetector.greenhouse_id,
        func.min(SiteDetector.evaluated_to),
    ).group_by(SiteDetector.tenant_id, SiteDetector.greenhouse_id)
    out: dict[tuple[str, str], dt.datetime | None] = {}
    for tenant_id, greenhouse_id, mark in (await db.execute(stmt)).all():
        out[(str(tenant_id), str(greenhouse_id))] = _utc(mark) if mark is not None else None
    return out


async def _oldest_raw_since(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, since: dt.datetime
) -> dt.datetime | None:
    stmt = select(func.min(RawReading.timestamp)).where(
        RawReading.tenant_id == tenant_id,
        RawReading.greenhouse_id == greenhouse_id,
        RawReading.timestamp >= since,
        non_synthetic_source(RawReading.source),
    )
    value = (await db.execute(stmt)).scalar_one_or_none()
    return _utc(value) if value is not None else None


async def _list_due_scopes(
    now: dt.datetime,
) -> list[tuple[tuple[str, str], dt.datetime | None]]:
    """Scopes due for a run, each with its ``evaluated_to`` mark (None: new scope)."""
    since = now - NEW_SCOPE_WINDOW
    async with AsyncSessionLocal() as db:
        marks = {k: v for k, v in (await evaluated_to_by_scope(db)).items() if v is not None}
        after_by_scope: dict[tuple[str, str], dt.datetime | None] = dict(marks)
        # A scope without a mark counts only with a row in the trailing window:
        # list_active_scopes already applies that filter, so its mark is None.
        for scope in await list_active_scopes(db, since=since):
            after_by_scope.setdefault(scope, None)
        due = await scopes_with_rows_after(db, after_by_scope=after_by_scope)
    return [(scope, marks.get(scope)) for scope in due]


async def _run_scope(
    *,
    tenant_id: str,
    greenhouse_id: str,
    mark: dt.datetime | None,
    since: dt.datetime,
) -> tuple[bool, int]:
    """Run one scope in its own session. Returns (ran, episodes written)."""
    async with AsyncSessionLocal() as db:
        span_end = await newest_raw_timestamp(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
        if mark is not None:
            span_start: dt.datetime | None = mark
        else:
            span_start = await _oldest_raw_since(
                db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, since=since
            )
        if span_end is None or span_start is None:
            return False, 0
        alert_ids: list[str] = []
        written = await run_site_detectors(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            span_start=span_start,
            span_end=span_end,
            trigger="timer",
            alert_episode_ids=alert_ids,
        )
        await db.commit()
        # ADR-056 D2: offer the new site alerts to F1 after the commit. Never
        # fails the scope.
        if alert_ids:
            try:
                from src.api.services.llm.explain_enqueue import enqueue_explanations

                await enqueue_explanations(
                    db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    episode_ids=alert_ids,
                    reason="live",
                )
            except Exception:
                logger.warning(
                    "Explanation enqueue after site detector timer run failed for "
                    "tenant=%s greenhouse=%s",
                    tenant_id,
                    greenhouse_id,
                    exc_info=True,
                )
    return True, int(written or 0)


async def run_timer_once(now: dt.datetime | None = None) -> int:
    """Run every due scope once; return how many scopes ran without an error.

    Returns 0 at once when ``SITE_DETECTORS_ENABLED`` is false. Before
    returning, exactly one summary line is logged: scopes due, ok, failed and
    episodes written; at WARNING when at least one scope failed, else INFO.
    """
    if not SiteDetectionSettings.from_env().enabled:
        return 0
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    since = now - NEW_SCOPE_WINDOW

    due = await _list_due_scopes(now)
    ok = 0
    failed = 0
    episodes = 0
    for (tenant_id, greenhouse_id), mark in due:
        try:
            ran, written = await _run_scope(
                tenant_id=tenant_id, greenhouse_id=greenhouse_id, mark=mark, since=since
            )
        except Exception:
            failed += 1
            logger.exception(
                "Site detector timer run failed for tenant=%s greenhouse=%s",
                tenant_id,
                greenhouse_id,
            )
            continue
        if ran:
            ok += 1
            episodes += written
    logger.log(
        logging.WARNING if failed else logging.INFO,
        "Site detector timer: %d scope(s) due, %d ok, %d failed, %d episode(s) written",
        len(due),
        ok,
        failed,
        episodes,
    )
    return ok


async def site_detection_timer_loop() -> None:
    """Sleep the first delay, then run a tick and sleep the period, forever.

    Returns at once when ``SITE_DETECTORS_ENABLED`` is false.
    """
    settings = SiteDetectionSettings.from_env()
    if not settings.enabled:
        return
    await asyncio.sleep(settings.timer_first_delay_seconds)
    while True:
        try:
            # run_timer_once logs the one summary line per tick.
            await run_timer_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Site detector timer tick failed.")
        await asyncio.sleep(settings.timer_seconds)
