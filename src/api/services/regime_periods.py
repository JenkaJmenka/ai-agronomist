"""Store of greenhouse regime periods ('empty', 'no_crop'), ADR-102 D1, D2.

Every function filters by tenant and greenhouse. None commits: the route owns
the transaction. Periods of one greenhouse must not overlap, whatever their
kinds (D2), so that a day has one regime; create and update raise
``RegimePeriodOverlap`` when another period of the greenhouse meets the given
day range. Day ranges are inclusive at both ends; a NULL end is endless.
"""

from __future__ import annotations

import datetime
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import GreenhouseRegimePeriod


class RegimePeriodOverlap(Exception):
    """Another period of the same greenhouse meets the given day range."""

    def __init__(self, other: GreenhouseRegimePeriod) -> None:
        self.other = other
        end = other.end_date.isoformat() if other.end_date is not None else "open end"
        super().__init__(
            f"overlaps the {other.kind} period from {other.start_date.isoformat()} to {end}"
        )


async def list_periods(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> list[GreenhouseRegimePeriod]:
    """The periods of one greenhouse, newest start first."""
    result = await db.execute(
        select(GreenhouseRegimePeriod)
        .where(
            GreenhouseRegimePeriod.tenant_id == tenant_id,
            GreenhouseRegimePeriod.greenhouse_id == greenhouse_id,
        )
        .order_by(GreenhouseRegimePeriod.start_date.desc(), GreenhouseRegimePeriod.id)
    )
    return list(result.scalars().all())


async def get_period(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, period_id: str
) -> Optional[GreenhouseRegimePeriod]:
    """One period of this tenant and greenhouse, or None."""
    result = await db.execute(
        select(GreenhouseRegimePeriod).where(
            GreenhouseRegimePeriod.id == period_id,
            GreenhouseRegimePeriod.tenant_id == tenant_id,
            GreenhouseRegimePeriod.greenhouse_id == greenhouse_id,
        )
    )
    return result.scalar_one_or_none()


async def overlapping_period(
    db: AsyncSession,
    tenant_id: str,
    greenhouse_id: str,
    start_date: datetime.date,
    end_date: Optional[datetime.date],
    exclude_id: Optional[str] = None,
) -> Optional[GreenhouseRegimePeriod]:
    """Another period of the greenhouse whose day range meets [start_date, end_date].

    Both ends are inclusive; a NULL end (given or stored) is endless. Two
    ranges meet when each starts no later than the other ends.
    ``exclude_id`` skips the period being edited.
    """
    conditions = [
        GreenhouseRegimePeriod.tenant_id == tenant_id,
        GreenhouseRegimePeriod.greenhouse_id == greenhouse_id,
        or_(
            GreenhouseRegimePeriod.end_date.is_(None),
            GreenhouseRegimePeriod.end_date >= start_date,
        ),
    ]
    if end_date is not None:
        conditions.append(GreenhouseRegimePeriod.start_date <= end_date)
    if exclude_id is not None:
        conditions.append(GreenhouseRegimePeriod.id != exclude_id)
    result = await db.execute(
        select(GreenhouseRegimePeriod)
        .where(*conditions)
        .order_by(GreenhouseRegimePeriod.start_date, GreenhouseRegimePeriod.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def create_period(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    kind: str,
    start_date: datetime.date,
    end_date: Optional[datetime.date],
) -> GreenhouseRegimePeriod:
    """Add a period; raises ``RegimePeriodOverlap`` when one meets it."""
    other = await overlapping_period(db, tenant_id, greenhouse_id, start_date, end_date)
    if other is not None:
        raise RegimePeriodOverlap(other)
    row = GreenhouseRegimePeriod(
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        kind=kind,
        start_date=start_date,
        end_date=end_date,
    )
    db.add(row)
    await db.flush()
    return row


async def update_period(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    period_id: str,
    kind: str,
    start_date: datetime.date,
    end_date: Optional[datetime.date],
) -> Optional[GreenhouseRegimePeriod]:
    """Replace kind and dates of one period; None when it is not of this scope.

    Raises ``RegimePeriodOverlap`` when another period meets the new range.
    """
    row = await get_period(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    if row is None:
        return None
    other = await overlapping_period(
        db, tenant_id, greenhouse_id, start_date, end_date, exclude_id=row.id
    )
    if other is not None:
        raise RegimePeriodOverlap(other)
    row.kind = kind
    row.start_date = start_date
    row.end_date = end_date
    row.updated_at = datetime.datetime.now(datetime.timezone.utc)
    await db.flush()
    return row


async def delete_period(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, period_id: str
) -> bool:
    """Delete one period; False when it is not of this scope."""
    row = await get_period(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    return True
