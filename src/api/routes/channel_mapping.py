"""F2 sensor mapping assistant API (ADR-041 §5.6, §6).

``POST /runs`` creates a pending run and publishes it to ``llm.map``; the worker
makes the provider call. ``GET /runs`` lists runs with their proposals.
``PUT /proposals/{id}`` confirms (through the P3 write path) or rejects one
proposal. Every route calls ``enforce_tenant_access`` before any query.
Deliberately not cached: an operator polls a pending run.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.channel_mapping import (
    ChannelMappingProposalItem,
    ChannelMappingRunItem,
    ChannelMappingRunRequest,
    ChannelMappingRunsResponse,
    ProposalDecisionRequest,
)
from src.api.services.channel_mapping_service import (
    DailyCapReached,
    F2Disabled,
    InvalidTarget,
    NeedsDescriptor,
    NoTargetsError,
    ProposalNotFound,
    ProposalNotOpen,
    PublishFailed,
    RunInProgress,
    create_run,
    decide_proposal,
    f2_enabled,
    list_runs,
    publish_run,
    run_view,
)
from src.api.services.llm.settings import LlmSettings
from src.api.services.site_channel_declaration import (
    ChannelNotFound,
    InvalidDescriptor,
    rerun_site_detectors_after_declaration,
)
from src.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/greenhouses/{greenhouse_id}/channel-mapping", tags=["Channel mapping"]
)


# GET is polled while a run is pending: a malformed LLM_* value is logged at
# most once per this many seconds there, without the traceback.
_POLL_WARNING_INTERVAL_S = 300.0
_last_poll_warning: float | None = None


def _settings(*, polled: bool = False) -> LlmSettings | None:
    """Current LLM settings; None (F2 off) when an LLM_* value is malformed.

    ``polled`` (GET) rate-limits the warning and drops the traceback; POST
    always logs it in full.
    """
    global _last_poll_warning
    try:
        return LlmSettings.from_env()
    except Exception as exc:
        if not polled:
            logger.warning("invalid LLM settings: F2 channel mapping treated as disabled", exc_info=True)
            return None
        now = time.monotonic()
        if _last_poll_warning is None or now - _last_poll_warning >= _POLL_WARNING_INTERVAL_S:
            _last_poll_warning = now
            logger.warning(
                "invalid LLM settings: F2 channel mapping treated as disabled (%s)", type(exc).__name__
            )
        return None


@router.post("/runs", status_code=202, response_model=ChannelMappingRunItem)
async def post_channel_mapping_run(
    greenhouse_id: str,
    body: ChannelMappingRunRequest,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Start one F2 run for the greenhouse's unclassified channels (ADR-041 §5.1)."""
    enforce_tenant_access(auth_tenant, body.tenant_id)
    settings = _settings()
    if settings is None:
        raise HTTPException(status_code=409, detail=F2Disabled.detail)
    try:
        run = await create_run(
            db,
            tenant_id=body.tenant_id,
            greenhouse_id=greenhouse_id,
            operator_id=body.operator_id,
            channel_keys=body.channel_keys,
            settings=settings,
        )
    except (F2Disabled, RunInProgress) as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except (NoTargetsError, InvalidTarget) as exc:
        raise HTTPException(status_code=422, detail=exc.detail)
    except DailyCapReached as exc:
        raise HTTPException(status_code=429, detail=exc.detail)
    try:
        await publish_run(db, run, settings=settings)
    except PublishFailed as exc:
        raise HTTPException(status_code=503, detail=exc.detail)
    return run_view(run)


@router.get("/runs", response_model=ChannelMappingRunsResponse)
async def get_channel_mapping_runs(
    greenhouse_id: str,
    tenant_id: str = Query(..., min_length=1),
    limit: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Runs of the greenhouse, newest first, with their proposals."""
    enforce_tenant_access(auth_tenant, tenant_id)
    settings = _settings(polled=True)
    runs = await list_runs(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, limit=limit)
    return {
        "enabled": settings is not None and f2_enabled(settings),
        # Clamped as create_run clamps it, so the cap shown is what a run covers.
        "pack_item_cap": max(settings.max_series_len, 0) if settings is not None else None,
        "runs": runs,
    }


@router.put("/proposals/{proposal_id}", response_model=ChannelMappingProposalItem)
async def put_channel_mapping_proposal(
    greenhouse_id: str,
    proposal_id: int,
    body: ProposalDecisionRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> Any:
    """Confirm or reject one proposal (ADR-041 §5.6).

    A confirm declares the channel through the P3 write path and then re-runs
    the site detectors in the background (ADR-041 §6).
    """
    enforce_tenant_access(auth_tenant, body.tenant_id)
    try:
        proposal = await decide_proposal(
            db,
            tenant_id=body.tenant_id,
            greenhouse_id=greenhouse_id,
            proposal_id=proposal_id,
            operator_id=body.operator_id,
            decision=body.decision,
            role=body.role,
            quantity=body.quantity,
            unit=body.unit,
            location=body.location,
        )
    except ProposalNotFound:
        raise HTTPException(status_code=404, detail="Proposal not found")
    except ChannelNotFound:
        raise HTTPException(status_code=404, detail="Channel not found")
    except (ProposalNotOpen, NeedsDescriptor) as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    except InvalidDescriptor as exc:
        raise HTTPException(status_code=422, detail=f"invalid_descriptor:{exc.rule}")
    if body.decision == "confirm":
        background_tasks.add_task(
            rerun_site_detectors_after_declaration, body.tenant_id, greenhouse_id
        )
    return proposal
