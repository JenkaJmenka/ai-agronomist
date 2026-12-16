"""Read API for site channels and their status events (ADR-026 §6), and for
site detector states and episodes (ADR-030 §5, §9).

Deliberately not cached: a status change must be visible as soon as it lands.
"""

from __future__ import annotations

import datetime
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src import config
from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.site_channels import (
    ChannelDeclarationRequest,
    ChannelVocabularyResponse,
    SiteChannelEventsResponse,
    SiteChannelItem,
    SiteChannelsResponse,
)
from src.api.schemas.site_detectors import (
    SiteDetectorEpisodesResponse,
    SiteDetectorMuteRequest,
    SiteDetectorMuteResponse,
    SiteDetectorsResponse,
)
from src.api.services.site_channel_declaration import (
    ChannelNotFound,
    InvalidDescriptor,
    NotSuspect,
    declare_site_channel,
    rerun_site_detectors_after_declaration,
)
from src.api.services.site_detector_mutes import (
    effective_alerting,
    forced_off_detector_ids,
    list_mutes,
    set_detector_mute,
)
from src.api.services.site_detector_store import get_detector_states, list_episodes
from src.api.services.site_inventory import (
    list_site_channel_events,
    list_site_channels,
)
from src.db.session import get_db
from src.vendors.channel_vocabulary import vocabulary_payload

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
    # Mutes are read per request. ``forced`` re-reads the env var per request,
    # while SITE_DETECTOR_ALERTING_ENABLED and the runner fixed it at import:
    # the two agree only because an env change on Railway restarts the
    # service (an in-process env change would make them diverge).
    mutes = await list_mutes(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    forced = forced_off_detector_ids()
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
            "alerting_enabled": effective_alerting(
                row.detector_id, muted=mutes, forced_off=forced
            ),
            "muted": row.detector_id in mutes,
            "forced_off": row.detector_id in forced,
        }
        for row in rows
    ]
    return {"tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "detectors": detectors}


@router.put(
    "/{greenhouse_id}/detectors/{detector_id}/mute", response_model=SiteDetectorMuteResponse
)
async def put_site_detector_mute(
    # Bounded like site_detector_mutes.greenhouse_id (String(255)): a longer
    # id is a 422, not a database error.
    greenhouse_id: Annotated[str, Path(min_length=1, max_length=255)],
    detector_id: str,
    body: SiteDetectorMuteRequest,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Mute or unmute one detector kind's alerting at one greenhouse.

    A muted kind runs in shadow from its next run on, exactly as if its code
    switch were off; unmuting only removes the mute, so the kind alerts again
    only when its code switch is on, the env kill switch does not force it
    off and the site meets its budget. An unknown detector id gives 404.
    """
    enforce_tenant_access(auth_tenant, body.tenant_id)
    if detector_id not in config.SITE_DETECTOR_ALERTING_ENABLED:
        raise HTTPException(status_code=404, detail="Detector not found")
    row = await set_detector_mute(
        db,
        tenant_id=body.tenant_id,
        greenhouse_id=greenhouse_id,
        detector_id=detector_id,
        muted=body.muted,
        operator_id=body.operator_id,
    )
    await db.commit()
    forced = forced_off_detector_ids()
    muted = {detector_id} if row is not None else set()
    return {
        "tenant_id": body.tenant_id,
        "greenhouse_id": greenhouse_id,
        "detector_id": detector_id,
        "muted": row is not None,
        "muted_by": row.muted_by if row is not None else None,
        "muted_at": row.muted_at if row is not None else None,
        "forced_off": detector_id in forced,
        "alerting_enabled": effective_alerting(detector_id, muted=muted, forced_off=forced),
    }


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


@router.put("/{greenhouse_id}/channels/declaration", response_model=SiteChannelItem)
async def put_site_channel_declaration(
    greenhouse_id: str,
    body: ChannelDeclarationRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Declare a channel's descriptor, reset it to the adapter's, or confirm removal.

    ADR-041 §3.2. The route always writes source='manual' with no proposal id;
    the F2 confirm path calls the service directly. After a successful commit
    the site detectors re-run in the background (ADR-041 §6).
    """
    enforce_tenant_access(auth_tenant, body.tenant_id)
    try:
        row = await declare_site_channel(
            db,
            tenant_id=body.tenant_id,
            greenhouse_id=greenhouse_id,
            channel_key=body.channel_key,
            operator_id=body.operator_id,
            action=body.action,
            role=body.role,
            quantity=body.quantity,
            unit=body.unit,
            location=body.location,
            source="manual",
            proposal_id=None,
        )
    except ChannelNotFound:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Channel not found")
    except InvalidDescriptor as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=f"invalid_descriptor:{exc.rule}")
    except NotSuspect:
        await db.rollback()
        raise HTTPException(status_code=409, detail="channel_not_suspect")
    await db.commit()
    await db.refresh(row)
    background_tasks.add_task(
        rerun_site_detectors_after_declaration, body.tenant_id, greenhouse_id
    )
    return row


@router.get("/{greenhouse_id}/channels/vocabulary", response_model=ChannelVocabularyResponse)
async def get_site_channel_vocabulary(
    greenhouse_id: str,
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Roles, quantities with their roles and units, and the location pattern (ADR-041 §3.1)."""
    return vocabulary_payload()
