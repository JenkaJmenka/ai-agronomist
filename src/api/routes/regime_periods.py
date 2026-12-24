"""Create, list, edit and delete greenhouse regime periods (ADR-107 D10).

A period marks whole UTC days of one greenhouse as 'empty' or 'no_crop'
(D1, D2). Periods of one greenhouse never overlap (409). Any date is
accepted, past or future. After a create, edit or delete has been committed,
one background pass applies the change to the greenhouse's stored data
(``run_regime_change_in_background``, D9) over the day range the change
touched; the response does not wait for it.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.regime_periods import (
    RegimePeriodBody,
    RegimePeriodItem,
    RegimePeriodsResponse,
)
from src.api.services.regime_apply import run_regime_change_in_background
from src.api.services.regime_periods import (
    RegimePeriodOverlap,
    create_period,
    delete_period,
    get_period,
    list_periods,
    update_period,
)
from src.db.session import get_db

router = APIRouter(prefix="/api/greenhouses", tags=["Regime periods"])

# Bounded like greenhouse_regime_periods.greenhouse_id (String(255)): a longer
# id is a 422, not a database error.
GreenhouseId = Annotated[str, Path(min_length=1, max_length=255)]
# Bounded like greenhouse_regime_periods.id (String(36)): a longer id is a
# 422, not a lookup.
PeriodId = Annotated[str, Path(min_length=1, max_length=36)]

_NOT_FOUND = "Regime period not found"


_Span = tuple[datetime.datetime, Optional[datetime.datetime]]


def _overlap_error(exc: RegimePeriodOverlap) -> HTTPException:
    return HTTPException(status_code=409, detail=f"regime_period_overlap: {exc}")


def _day_span(start_date: datetime.date, end_date: Optional[datetime.date]) -> _Span:
    """The UTC span of a day range (D2): start 00:00, the day after the end 00:00, None when open."""
    start = datetime.datetime.combine(start_date, datetime.time(), tzinfo=datetime.timezone.utc)
    if end_date is None:
        return start, None
    end = datetime.datetime.combine(
        end_date + datetime.timedelta(days=1), datetime.time(), tzinfo=datetime.timezone.utc
    )
    return start, end


def _union(a: _Span, b: _Span) -> _Span:
    """One span covering both: the earlier start, the later end (None when either is open)."""
    end = None if a[1] is None or b[1] is None else max(a[1], b[1])
    return min(a[0], b[0]), end


def _schedule_pass(
    background_tasks: BackgroundTasks, tenant_id: str, greenhouse_id: str, span: _Span
) -> None:
    background_tasks.add_task(
        run_regime_change_in_background, tenant_id, greenhouse_id, span[0], span[1]
    )


@router.get("/{greenhouse_id}/regime-periods", response_model=RegimePeriodsResponse)
async def get_regime_periods(
    greenhouse_id: GreenhouseId,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """The regime periods of one greenhouse, newest start first."""
    enforce_tenant_access(auth_tenant, tenant_id)
    rows = await list_periods(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "periods": rows}


@router.post(
    "/{greenhouse_id}/regime-periods", response_model=RegimePeriodItem, status_code=201
)
async def post_regime_period(
    greenhouse_id: GreenhouseId,
    body: RegimePeriodBody,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Mark a period; 409 when it overlaps another period of the greenhouse.

    After the response, a background pass applies the new period's day range
    to the greenhouse's stored data (ADR-107 D9).
    """
    enforce_tenant_access(auth_tenant, body.tenant_id)
    try:
        row = await create_period(
            db,
            tenant_id=body.tenant_id,
            greenhouse_id=greenhouse_id,
            kind=body.kind,
            start_date=body.start_date,
            end_date=body.end_date,
        )
    except RegimePeriodOverlap as exc:
        await db.rollback()
        raise _overlap_error(exc)
    await db.commit()
    await db.refresh(row)
    _schedule_pass(
        background_tasks, body.tenant_id, greenhouse_id, _day_span(body.start_date, body.end_date)
    )
    return row


@router.put(
    "/{greenhouse_id}/regime-periods/{period_id}", response_model=RegimePeriodItem
)
async def put_regime_period(
    greenhouse_id: GreenhouseId,
    period_id: PeriodId,
    body: RegimePeriodBody,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Replace kind and dates of one period; 404 for a period of another scope.

    After the response, a background pass applies the change to the
    greenhouse's stored data over the union of the old and the new day range
    (ADR-107 D9).
    """
    enforce_tenant_access(auth_tenant, body.tenant_id)
    old = await get_period(
        db, tenant_id=body.tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    old_span = None if old is None else _day_span(old.start_date, old.end_date)
    try:
        row = await update_period(
            db,
            tenant_id=body.tenant_id,
            greenhouse_id=greenhouse_id,
            period_id=period_id,
            kind=body.kind,
            start_date=body.start_date,
            end_date=body.end_date,
        )
    except RegimePeriodOverlap as exc:
        await db.rollback()
        raise _overlap_error(exc)
    if row is None or old_span is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    await db.commit()
    await db.refresh(row)
    _schedule_pass(
        background_tasks,
        body.tenant_id,
        greenhouse_id,
        _union(old_span, _day_span(body.start_date, body.end_date)),
    )
    return row


@router.delete("/{greenhouse_id}/regime-periods/{period_id}", status_code=204)
async def delete_regime_period(
    greenhouse_id: GreenhouseId,
    period_id: PeriodId,
    background_tasks: BackgroundTasks,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Response:
    """Delete one period; 404 for a period of another scope.

    After the response, a background pass applies the removal to the
    greenhouse's stored data over the old day range, which brings silenced
    episodes back (ADR-107 D9).
    """
    enforce_tenant_access(auth_tenant, tenant_id)
    old = await get_period(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    old_span = None if old is None else _day_span(old.start_date, old.end_date)
    deleted = await delete_period(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    if not deleted or old_span is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    await db.commit()
    _schedule_pass(background_tasks, tenant_id, greenhouse_id, old_span)
    return Response(status_code=204)
