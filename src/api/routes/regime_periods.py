"""Create, list, edit and delete greenhouse regime periods (ADR-102 D10).

A period marks whole UTC days of one greenhouse as 'empty' or 'no_crop'
(D1, D2). Periods of one greenhouse never overlap (409). Any date is
accepted, past or future. Nothing reads the periods yet (RP-3) and a change
is not applied to stored data yet (RP-4).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.regime_periods import (
    RegimePeriodBody,
    RegimePeriodItem,
    RegimePeriodsResponse,
)
from src.api.services.regime_periods import (
    RegimePeriodOverlap,
    create_period,
    delete_period,
    list_periods,
    update_period,
)
from src.db.session import get_db

router = APIRouter(prefix="/api/greenhouses", tags=["Regime periods"])

# Bounded like greenhouse_regime_periods.greenhouse_id (String(255)): a longer
# id is a 422, not a database error.
GreenhouseId = Annotated[str, Path(min_length=1, max_length=255)]

_NOT_FOUND = "Regime period not found"


def _overlap_error(exc: RegimePeriodOverlap) -> HTTPException:
    return HTTPException(status_code=409, detail=f"regime_period_overlap: {exc}")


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
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Mark a period; 409 when it overlaps another period of the greenhouse."""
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
    return row


@router.put(
    "/{greenhouse_id}/regime-periods/{period_id}", response_model=RegimePeriodItem
)
async def put_regime_period(
    greenhouse_id: GreenhouseId,
    period_id: str,
    body: RegimePeriodBody,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Replace kind and dates of one period; 404 for a period of another scope."""
    enforce_tenant_access(auth_tenant, body.tenant_id)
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
    if row is None:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    await db.commit()
    await db.refresh(row)
    return row


@router.delete("/{greenhouse_id}/regime-periods/{period_id}", status_code=204)
async def delete_regime_period(
    greenhouse_id: GreenhouseId,
    period_id: str,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Response:
    """Delete one period; 404 for a period of another scope."""
    enforce_tenant_access(auth_tenant, tenant_id)
    deleted = await delete_period(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, period_id=period_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    await db.commit()
    return Response(status_code=204)
