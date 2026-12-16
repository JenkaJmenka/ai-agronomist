"""AI review verdict of one alert card (ADR-085 sections 5.2, 6, 12).

POST /api/feedback/episodes/{episode_id}/ai-review  request a review (202)
GET  /api/feedback/episodes/{episode_id}/ai-review  read the current review

No provider call happens in a request: the POST moves the ``episode_ai_reviews``
row to ``pending``, commits, and publishes one ``LlmAiReviewMessage`` to
``llm.ai_review``; the consumer is the only caller of the review run.

- The POST checks the flag (``LLM_ENABLED`` and ``LLM_AI_REVIEW_ENABLED``)
  itself before any write: off, it writes no row and publishes nothing (C2).
- The move to ``pending`` is one conditional statement (``request_pending``):
  a new row by ``INSERT ... ON CONFLICT DO NOTHING ... RETURNING``, an existing
  one by ``UPDATE ... WHERE NOT (fresh pending) ... RETURNING``. A message is
  published exactly when one of them changed a row (C5). ``requested_at`` is
  set only by the INSERT: the time of the first request (C3).
- A ``pending`` row older than ``pending_max_age_seconds`` (on ``updated_at``)
  reads as ``failed`` / ``stale_pending``; nothing is written (C1).
- Answer fields are returned only for a ``reviewed`` row (C4).

Not cached: the panel polls a pending review. Every query filters tenant and
greenhouse.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, not_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.ai_review import AiReviewResponse
from src.api.services.llm.ai_review import reviewable
from src.api.services.llm.settings import LlmSettings
from src.db.models import AnomalyEpisodeRecord, EpisodeAiReview
from src.db.session import get_db
from src.db.upsert import dialect_insert
from src.mq.publisher import publish_json
from src.mq.schemas import LlmAiReviewMessage
from src.mq.topology import LLM_AI_REVIEW_QUEUE

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/feedback", tags=["ai-review"])

STALE_PENDING = "stale_pending"
PUBLISH_FAILED = "publish_failed"


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def to_response(row: EpisodeAiReview, *, now: dt.datetime, pending_max_age_seconds: int) -> AiReviewResponse:
    """The one mapping from a row to the response, for POST and GET (ADR-085 section 12, C1, C4).

    - ``reviewed``: every field from the row.
    - ``unknown``: ``unknown_reason``, ``model``, ``prompt_version``; no answer fields.
    - ``failed`` / ``pending``: no answer fields, model, prompt version or unknown
      reason, even when the row still holds an earlier answer.
    - A ``pending`` row whose ``updated_at`` is older than
      ``pending_max_age_seconds`` reads ``failed`` / ``stale_pending`` (read only).
    """
    status_ = row.status
    error = row.error
    if status_ == "pending" and row.updated_at is not None:
        if _utc(row.updated_at) < now - dt.timedelta(seconds=pending_max_age_seconds):
            status_, error = "failed", STALE_PENDING

    base = dict(
        episode_id=row.episode_id,
        status=status_,
        requested_at=row.requested_at,
        updated_at=row.updated_at,
        error=error,
    )
    if status_ == "reviewed":
        return AiReviewResponse(
            **base,
            verdict=row.verdict,
            reason=row.reason,
            confidence=row.confidence,
            evidence_refs=list(row.evidence_refs) if row.evidence_refs is not None else None,
            model=row.model,
            prompt_version=row.prompt_version,
            unknown_reason=row.unknown_reason,
        )
    if status_ == "unknown":
        return AiReviewResponse(
            **base, unknown_reason=row.unknown_reason, model=row.model, prompt_version=row.prompt_version
        )
    return AiReviewResponse(**base)


async def request_pending(
    db: AsyncSession,
    *,
    episode_id: str,
    tenant_id: str,
    greenhouse_id: str,
    now: dt.datetime,
    pending_max_age_seconds: int,
) -> bool:
    """Move the review to ``pending``, atomically; True when a message must be published.

    A missing row is inserted (``requested_at = now``, the first request). An
    existing row goes back to ``pending`` unless it is a pending row younger
    than ``pending_max_age_seconds``; ``requested_at`` is never touched there.
    The decision is the RETURNING of these two statements, never a SELECT.
    Commits.
    """
    inserted = (
        await db.execute(
            dialect_insert(db)(EpisodeAiReview)
            .values(
                episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                status="pending", requested_at=now, updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["episode_id"])
            .returning(EpisodeAiReview.episode_id)
        )
    ).scalar_one_or_none()
    changed = inserted is not None
    if not changed:
        cutoff = now - dt.timedelta(seconds=pending_max_age_seconds)
        updated = (
            await db.execute(
                update(EpisodeAiReview)
                .where(
                    EpisodeAiReview.episode_id == episode_id,
                    EpisodeAiReview.tenant_id == tenant_id,
                    EpisodeAiReview.greenhouse_id == greenhouse_id,
                    not_(and_(EpisodeAiReview.status == "pending", EpisodeAiReview.updated_at >= cutoff)),
                )
                .values(status="pending", error=None, updated_at=now)
                .returning(EpisodeAiReview.episode_id)
                # Rows are re-read with populate_existing; no in-Python match against the session.
                .execution_options(synchronize_session=False)
            )
        ).scalar_one_or_none()
        changed = updated is not None
    await db.commit()
    return changed


def _settings() -> Optional[LlmSettings]:
    try:
        return LlmSettings.from_env()
    except Exception as exc:
        logger.warning("invalid LLM settings: AI review treated as disabled (%s)", type(exc).__name__)
        return None


async def _load(db: AsyncSession, *, episode_id: str, tenant_id: str, greenhouse_id: str) -> Optional[EpisodeAiReview]:
    return (
        await db.execute(
            select(EpisodeAiReview)
            .where(
                EpisodeAiReview.episode_id == episode_id,
                EpisodeAiReview.tenant_id == tenant_id,
                EpisodeAiReview.greenhouse_id == greenhouse_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


@router.post(
    "/episodes/{episode_id}/ai-review",
    response_model=AiReviewResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def post_ai_review(
    episode_id: str,
    tenant_id: str = Query(..., min_length=1),
    greenhouse_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> AiReviewResponse:
    """Request the AI review of one alert card; the worker runs it."""
    enforce_tenant_access(auth_tenant, tenant_id)
    # C2: the flag is checked here, before any DB access: off writes and publishes nothing.
    settings = _settings()
    if settings is None or not (settings.enabled and settings.ai_review_enabled):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="ai_review_disabled")

    record = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.id == episode_id,
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Episode not found")
    if not reviewable(record):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="not_reviewable")

    now = dt.datetime.now(dt.timezone.utc)
    ids = dict(episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    if await request_pending(db, **ids, now=now, pending_max_age_seconds=settings.pending_max_age_seconds):
        message = LlmAiReviewMessage(**ids)
        try:
            # publish_json has no timeout of its own (ADR-031 section 3).
            await asyncio.wait_for(
                publish_json(LLM_AI_REVIEW_QUEUE, message), timeout=settings.publish_timeout_seconds
            )
        except Exception:
            logger.warning("ai review publish failed for episode %s", episode_id, exc_info=True)
            try:
                async with db.begin_nested():
                    # Only a row still pending: the broker may have accepted the message
                    # before the timeout, and a consumer that finished it is not overwritten.
                    await db.execute(
                        update(EpisodeAiReview)
                        .where(
                            EpisodeAiReview.episode_id == episode_id,
                            EpisodeAiReview.tenant_id == tenant_id,
                            EpisodeAiReview.greenhouse_id == greenhouse_id,
                            EpisodeAiReview.status == "pending",
                        )
                        .values(status="failed", error=PUBLISH_FAILED)
                    )
                await db.commit()
            except Exception:
                logger.warning(
                    "could not mark ai review publish_failed for episode %s", episode_id, exc_info=True
                )
                await db.rollback()
            # Always 503, also when the mark failed: never a 500 for a failed publish.
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=PUBLISH_FAILED)

    row = await _load(db, **ids)
    if row is None:  # deleted with its episode in the meantime
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI review not found")
    return to_response(row, now=now, pending_max_age_seconds=settings.pending_max_age_seconds)


@router.get("/episodes/{episode_id}/ai-review", response_model=AiReviewResponse)
async def get_ai_review(
    episode_id: str,
    tenant_id: str = Query(..., min_length=1),
    greenhouse_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> AiReviewResponse:
    """The current AI review of one alert card. Read only; not cached."""
    enforce_tenant_access(auth_tenant, tenant_id)
    row = await _load(db, episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI review not found")
    # A malformed LLM_* value must not break a polled read: the stale rule uses the default age then.
    settings = _settings() or LlmSettings()
    return to_response(
        row, now=dt.datetime.now(dt.timezone.utc), pending_max_age_seconds=settings.pending_max_age_seconds
    )
