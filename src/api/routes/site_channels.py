"""Read API for site channels and their status events (ADR-026 §6), and for
site detector states and episodes (ADR-030 §5, §9).

Deliberately not cached: a status change must be visible as soon as it lands.
"""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src import config
from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.site_channels import (
    SiteChannelEventsResponse,
    SiteChannelsResponse,
)
from src.api.schemas.site_detectors import (
    SiteDetectorEpisodesResponse,
    SiteDetectorsResponse,
)
from src.api.services.site_detector_store import get_detector_states, list_episodes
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


@router.get("/{greenhouse_id}/detectors", response_model=SiteDetectorsResponse)
async def get_site_detectors(
    greenhouse_id: str,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Detector states of one greenhouse, ordered by (detector_id, binding_key).

    ``params`` is not returned. An unknown greenhouse gives an empty list.
    """
    enforce_tenant_access(auth_tenant, tenant_id)
    rows = await get_detector_states(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    # Read at request time so the value always matches the loaded config.
    alerting = config.SITE_DETECTOR_ALERTING_ENABLED
    detectors = [
        {
            "detector_id": row.detector_id,
            "binding_key": row.binding_key,
            "channels": row.channels,
            "state": row.state,
            "state_reason": row.state_reason,
            "calibrated_from": row.calibrated_from,
            "calibrated_to": row.calibrated_to,
            "clean_weeks_used": row.clean_weeks_used,
            "budget": row.budget,
            "evaluated_to": row.evaluated_to,
            "updated_at": row.updated_at,
            "alerting_enabled": bool(alerting.get(row.detector_id, False)),
        }
        for row in rows
    ]
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "detectors": detectors}


@router.get("/{greenhouse_id}/detectors/episodes", response_model=SiteDetectorEpisodesResponse)
async def get_site_detector_episodes(
    greenhouse_id: str,
    tenant_id: str = Query(..., min_length=1),
    detector_id: Optional[str] = Query(default=None),
    mode: Optional[Literal["shadow", "alert"]] = Query(default=None),
    since: Optional[datetime.datetime] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Site detector episodes of one greenhouse, newest onset first."""
    enforce_tenant_access(auth_tenant, tenant_id)
    rows = await list_episodes(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        detector_id=detector_id,
        mode=mode,
        since=since,
        limit=limit,
    )
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "episodes": rows}
