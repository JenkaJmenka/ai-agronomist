"""Read API for site channels and their status events (ADR-026 §6).

Deliberately not cached: a status change must be visible as soon as it lands.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.site_channels import (
    SiteChannelEventsResponse,
    SiteChannelsResponse,
)
from src.api.services.site_inventory import (
    list_site_channel_events,
    list_site_channels,
)
from src.db.session import get_db

router = APIRouter(prefix="/api/greenhouses", tags=["Site channels"])


@router.get("/{greenhouse_id}/channels", response_model=SiteChannelsResponse)
async def get_site_channels(
    greenhouse_id: str,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """The channels of one greenhouse; an unknown greenhouse gives an empty list."""
    enforce_tenant_access(auth_tenant, tenant_id)
    rows = await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "channels": rows}


@router.get("/{greenhouse_id}/channels/events", response_model=SiteChannelEventsResponse)
async def get_site_channel_events(
    greenhouse_id: str,
    tenant_id: str = Query(..., min_length=1),
    channel_key: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Status changes of a greenhouse's channels, newest first."""
    enforce_tenant_access(auth_tenant, tenant_id)
    rows = await list_site_channel_events(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        channel_key=channel_key,
        limit=limit,
    )
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "events": rows}
