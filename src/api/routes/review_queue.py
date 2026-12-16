"""Operator Feedback review queue: open incidents and upload episodes (ADR-040 section 2.5).

GET  /api/feedback/review-queue    open items of both kinds, newest first, not cached
POST /api/feedback/episode-verdict store an operator verdict on one upload episode

An episode verdict stores the label (confirmed_anomaly, false_positive or unclear,
ADR-077 D3) and does nothing else (ADR-040 section 2.6).
Incident verdicts keep using POST /api/feedback/mark-anomaly.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.review_queue import (
    EpisodeVerdictRequest,
    EpisodeVerdictResponse,
    ReviewQueueResponse,
)
from src.api.services.review_queue_service import (
    EpisodeNotFoundError,
    EpisodeNotReviewableError,
    fetch_review_queue,
    record_episode_verdict,
)
from src.db.session import get_db

router = APIRouter(prefix="/api/feedback", tags=["review-queue"])


@router.get("/review-queue", response_model=ReviewQueueResponse)
async def get_review_queue(
    tenant_id: str = Query(..., min_length=1),
    greenhouse_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> ReviewQueueResponse:
    """Open incidents and unlabelled upload episodes, newest first."""
    enforce_tenant_access(auth_tenant, tenant_id)
    items, open_count = await fetch_review_queue(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, limit=limit
    )
    return ReviewQueueResponse(items=items, open_count=open_count)


@router.post(
    "/episode-verdict",
    response_model=EpisodeVerdictResponse,
    status_code=status.HTTP_200_OK,
)
async def post_episode_verdict(
    request: EpisodeVerdictRequest,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> EpisodeVerdictResponse:
    """Insert or overwrite the operator verdict on one open upload episode."""
    enforce_tenant_access(auth_tenant, request.tenant_id)
    try:
        row = await record_episode_verdict(db, request)
    except EpisodeNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")
    except EpisodeNotReviewableError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.reason)
    return EpisodeVerdictResponse(
        status="verdict_recorded",
        episode_id=row.episode_id,
        verdict=row.verdict,
        operator_id=row.operator_id,
        updated_at=row.updated_at,
        learning_triggered=False,
    )
