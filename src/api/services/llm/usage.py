"""Atomic per-tenant daily counter of LLM provider calls (ADR-031 section 4).

The daily cap counts provider calls, not enqueued rows. ``reserve_call`` takes
one slot before a provider call with a single ``INSERT ... ON CONFLICT DO
UPDATE ... WHERE calls < cap RETURNING calls`` statement, so two concurrent
callers can never both pass the last slot (no SELECT-then-UPDATE).
``release_call`` gives a slot back when no provider call was made.

The day is the UTC date of ``now``. Every statement filters ``tenant_id`` and
``day``. Nothing here ends the transaction: the caller owns it.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import LlmDailyUsage
from src.db.upsert import dialect_insert


def _utc_day(now: dt.datetime | None) -> dt.date:
    """UTC date of *now* (default: the current time); naive values count as UTC."""
    if now is None:
        return dt.datetime.now(dt.timezone.utc).date()
    if now.tzinfo is None:
        return now.date()
    return now.astimezone(dt.timezone.utc).date()


async def reserve_call(
    db: AsyncSession,
    *,
    tenant_id: str,
    cap: int,
    now: dt.datetime | None = None,
) -> bool:
    """Take one provider-call slot for *tenant_id* today.

    Returns True when the slot was taken, False when the cap is reached.
    A cap <= 0 disables calls and returns False without touching the database.
    """
    if cap <= 0:
        return False
    day = _utc_day(now)
    table = LlmDailyUsage.__table__
    stmt = dialect_insert(db)(LlmDailyUsage).values(tenant_id=tenant_id, day=day, calls=1)
    stmt = stmt.on_conflict_do_update(
        index_elements=["tenant_id", "day"],
        set_={"calls": table.c.calls + 1},
        where=(table.c.tenant_id == tenant_id)
        & (table.c.day == day)
        & (table.c.calls < cap),
    ).returning(table.c.calls)
    result = await db.execute(stmt)
    return result.first() is not None


async def release_call(
    db: AsyncSession,
    *,
    tenant_id: str,
    now: dt.datetime | None = None,
) -> None:
    """Give back one slot taken by ``reserve_call`` (never below zero)."""
    day = _utc_day(now)
    await db.execute(
        update(LlmDailyUsage)
        .where(
            LlmDailyUsage.tenant_id == tenant_id,
            LlmDailyUsage.day == day,
            LlmDailyUsage.calls > 0,
        )
        .values(calls=LlmDailyUsage.calls - 1)
    )


async def calls_today(
    db: AsyncSession,
    *,
    tenant_id: str,
    now: dt.datetime | None = None,
) -> int:
    """Stored call count for *tenant_id* today; 0 when there is no row."""
    day = _utc_day(now)
    result = await db.execute(
        select(LlmDailyUsage.calls).where(
            LlmDailyUsage.tenant_id == tenant_id,
            LlmDailyUsage.day == day,
        )
    )
    value = result.scalar_one_or_none()
    return int(value) if value is not None else 0
