"""Knowledge-base review API (ADR-066 section 15.3).

GET  /api/kb/review/chunks                    list chunks under filters
GET  /api/kb/review/chunks/{row_id}           one chunk with its text and records
POST /api/kb/review/chunks/{row_id}/decision  approve or reject, bound to text_hash

Every route needs a credential with the scope ``kb_review`` and checks the
tenant with ``enforce_tenant_access`` before any query. A chunk of another
tenant answers 404, never 403, so that ids cannot be probed. The reviewer is
the ``X-Reviewer-Id`` header, set by the web app's dedicated review route from
the session (section 15.5). Never cached.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import (
    KB_REVIEW_SCOPE,
    CallerIdentity,
    enforce_tenant_access,
    require_api_key,
    require_scope,
)
from src.api.schemas.kb_review import (
    KbReviewChunk,
    KbReviewChunkResponse,
    KbReviewChunkSummary,
    KbReviewDecisionRequest,
    KbReviewDecisionResponse,
    KbReviewEvent,
    KbReviewListResponse,
)
from src.api.services.kb.review import (
    KbChunkNotFound,
    KbReviewConflict,
    decide,
    get_chunk,
    list_chunks,
)
from src.db.models import KbChunk
from src.db.session import get_db

router = APIRouter(prefix="/api/kb/review", tags=["kb-review"])

REVIEWER_HEADER = "X-Reviewer-Id"
REVIEWER_ID_MAX_CHARS = 255
AUTH_DISABLED_CREDENTIAL = "auth-disabled"
CHUNK_NOT_FOUND = "Chunk not found"

_SUMMARY_FIELDS = tuple(
    name for name in KbReviewChunkSummary.model_fields if name != "scope"
)


def _summary_values(row: KbChunk) -> dict:
    values = {name: getattr(row, name) for name in _SUMMARY_FIELDS}
    values["scope"] = "shared" if row.tenant_id is None else "site"
    return values


def _summary(row: KbChunk) -> KbReviewChunkSummary:
    return KbReviewChunkSummary(**_summary_values(row))


def _chunk(row: KbChunk) -> KbReviewChunk:
    return KbReviewChunk(**_summary_values(row), body=row.body)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=CHUNK_NOT_FOUND)


@router.get("/chunks", response_model=KbReviewListResponse)
async def list_review_chunks(
    tenant_id: str = Query(..., min_length=1),
    status_filter: Optional[Literal["unreviewed", "reviewed", "rejected"]] = Query(
        None, alias="status"
    ),
    collection: Optional[str] = Query(None),
    licence_status: Optional[Literal["unchecked", "checked"]] = Query(None),
    stale_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
    caller: Optional[CallerIdentity] = Depends(require_scope(KB_REVIEW_SCOPE)),
) -> KbReviewListResponse:
    """Shared chunks and the tenant's chunks, by collection and chunk id; retired left out."""
    enforce_tenant_access(auth_tenant, tenant_id)
    rows, total = await list_chunks(
        db,
        tenant_id=tenant_id,
        status=status_filter,
        collection=collection,
        licence_status=licence_status,
        stale_only=stale_only,
        limit=limit,
        offset=offset,
    )
    return KbReviewListResponse(items=[_summary(row) for row in rows], total=total)


@router.get("/chunks/{row_id}", response_model=KbReviewChunkResponse)
async def get_review_chunk(
    row_id: str,
    tenant_id: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
    caller: Optional[CallerIdentity] = Depends(require_scope(KB_REVIEW_SCOPE)),
) -> KbReviewChunkResponse:
    """One chunk with its text and its review records, newest first; 404 for another tenant."""
    enforce_tenant_access(auth_tenant, tenant_id)
    try:
        row, events = await get_chunk(db, tenant_id=tenant_id, row_id=row_id)
    except KbChunkNotFound:
        raise _not_found() from None
    return KbReviewChunkResponse(
        chunk=_chunk(row),
        history=[KbReviewEvent.model_validate(event) for event in events],
    )


@router.post("/chunks/{row_id}/decision", response_model=KbReviewDecisionResponse)
async def post_review_decision(
    row_id: str,
    request: KbReviewDecisionRequest,
    x_reviewer_id: Optional[str] = Header(default=None, alias=REVIEWER_HEADER),
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
    caller: Optional[CallerIdentity] = Depends(require_scope(KB_REVIEW_SCOPE)),
) -> KbReviewDecisionResponse:
    """Approve or reject one chunk; 409 when its text changed, it is retired or not reviewable."""
    enforce_tenant_access(auth_tenant, request.tenant_id)
    reviewer_id = (x_reviewer_id or "").strip()
    if not reviewer_id or len(reviewer_id) > REVIEWER_ID_MAX_CHARS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Header {REVIEWER_HEADER} is required, non-blank and at most "
                f"{REVIEWER_ID_MAX_CHARS} characters"
            ),
        )
    try:
        row, event = await decide(
            db,
            tenant_id=request.tenant_id,
            row_id=row_id,
            decision=request.decision,
            text_hash=request.text_hash,
            reviewer_id=reviewer_id,
            credential_key_id=caller.key_id if caller else AUTH_DISABLED_CREDENTIAL,
            credential_name=caller.name if caller else AUTH_DISABLED_CREDENTIAL,
            note=request.note,
        )
    except KbChunkNotFound:
        raise _not_found() from None
    except KbReviewConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"reason": exc.reason}
        ) from None
    return KbReviewDecisionResponse(chunk=_chunk(row), event=KbReviewEvent.model_validate(event))
