"""Review of knowledge-base chunks: list, read, approve or reject (ADR-066 section 15.3).

Every query of this module carries the tenant condition
``kb_chunks.tenant_id IS NULL OR kb_chunks.tenant_id = :tenant_id``: a caller
acting for a tenant sees shared chunks and that tenant's chunks, and a chunk of
another tenant does not exist for it. ``tenant_id`` is a required keyword
argument everywhere; an empty or None value raises ``ValueError``.

A decision is bound to the ``text_hash`` the reviewer read: one conditional
UPDATE on ``id`` and ``text_hash`` sets the review columns, and in the same
transaction one ``kb_chunk_reviews`` row is inserted. Records are only ever
inserted, never updated or deleted. A decision never writes ``content_hash``,
``text_hash``, the text, the source, the licence fields or the vector, and
approving does not look at ``licence_status`` (section 15.2: two separate gates).
"""

from __future__ import annotations

import datetime
from typing import Optional, Sequence

from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from src.api.services.kb.chunk_format import OPERATOR_VERDICTS_COLLECTION
from src.db.models import KbChunk, KbChunkReview

APPROVE = "approve"
REJECT = "reject"
INGEST_RESET = "ingest_reset"
DECISION_TO_STATUS: dict[str, str] = {APPROVE: "reviewed", REJECT: "rejected"}

REASON_TEXT_CHANGED = "text_changed"
REASON_RETIRED = "retired"
REASON_NOT_REVIEWABLE = "not_reviewable"


class KbChunkNotFound(LookupError):
    """No chunk with this id exists for the caller's tenant."""


class KbReviewConflict(Exception):
    """A decision that cannot be recorded; ``reason`` is the 409 detail."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def tenant_condition(tenant_id: str) -> ColumnElement[bool]:
    """Shared chunks and the chunks of ``tenant_id``; raises on an empty tenant."""
    if not tenant_id or not isinstance(tenant_id, str):
        raise ValueError("tenant_id is required for a knowledge-base review query")
    return or_(KbChunk.tenant_id.is_(None), KbChunk.tenant_id == tenant_id)


def _chunk_select(tenant_id: str):
    return (
        select(KbChunk)
        .where(tenant_condition(tenant_id))
        .options(defer(KbChunk.embedding))
        .execution_options(populate_existing=True)
    )


async def list_chunks(
    session: AsyncSession,
    *,
    tenant_id: str,
    status: Optional[str] = None,
    collection: Optional[str] = None,
    licence_status: Optional[str] = None,
    stale_only: bool = False,
    limit: int,
    offset: int,
) -> tuple[list[KbChunk], int]:
    """Live, reviewable chunks under the filters, by collection and chunk id; and their count."""
    conditions: list[ColumnElement[bool]] = [
        tenant_condition(tenant_id),
        KbChunk.retired_at.is_(None),
        KbChunk.collection != OPERATOR_VERDICTS_COLLECTION,
    ]
    if status is not None:
        conditions.append(KbChunk.review_status == status)
    if collection is not None:
        conditions.append(KbChunk.collection == collection)
    if licence_status is not None:
        conditions.append(KbChunk.licence_status == licence_status)
    if stale_only:
        conditions.append(KbChunk.stale_review.is_(True))

    total = await session.scalar(
        select(func.count()).select_from(KbChunk).where(*conditions)
    )
    statement = (
        select(KbChunk)
        .where(*conditions)
        .options(defer(KbChunk.embedding))
        .order_by(KbChunk.collection, KbChunk.chunk_id, KbChunk.id)
        .limit(limit)
        .offset(offset)
    )
    rows = list((await session.scalars(statement)).all())
    return rows, int(total or 0)


async def _load(session: AsyncSession, *, tenant_id: str, row_id: str) -> KbChunk:
    row = (
        await session.scalars(_chunk_select(tenant_id).where(KbChunk.id == row_id))
    ).first()
    if row is None:
        raise KbChunkNotFound(row_id)
    return row


async def _events(session: AsyncSession, row_id: str) -> list[KbChunkReview]:
    statement = (
        select(KbChunkReview)
        .where(KbChunkReview.chunk_row_id == row_id)
        .order_by(KbChunkReview.created_at.desc(), KbChunkReview.id.desc())
    )
    return list((await session.scalars(statement)).all())


async def get_chunk(
    session: AsyncSession, *, tenant_id: str, row_id: str
) -> tuple[KbChunk, Sequence[KbChunkReview]]:
    """One chunk of the caller's tenant (or shared) and its records, newest first."""
    row = await _load(session, tenant_id=tenant_id, row_id=row_id)
    return row, await _events(session, row.id)


async def decide(
    session: AsyncSession,
    *,
    tenant_id: str,
    row_id: str,
    decision: str,
    text_hash: str,
    reviewer_id: str,
    credential_key_id: Optional[str],
    credential_name: Optional[str],
    note: Optional[str],
) -> tuple[KbChunk, KbChunkReview]:
    """Record an approve or reject of the text with ``text_hash``; one transaction."""
    if decision not in DECISION_TO_STATUS:
        raise ValueError(f"unknown decision {decision!r}")
    row = await _load(session, tenant_id=tenant_id, row_id=row_id)
    if row.retired_at is not None:
        raise KbReviewConflict(REASON_RETIRED)
    if row.collection == OPERATOR_VERDICTS_COLLECTION:
        raise KbReviewConflict(REASON_NOT_REVIEWABLE)

    previous_status = row.review_status
    new_status = DECISION_TO_STATUS[decision]
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        result = await session.execute(
            update(KbChunk)
            .where(
                KbChunk.id == row_id,
                KbChunk.text_hash == text_hash,
                KbChunk.retired_at.is_(None),
                tenant_condition(tenant_id),
            )
            .values(
                review_status=new_status,
                reviewed_by=reviewer_id,
                review_date=now.date(),
                reviewed_text_hash=text_hash,
                stale_review=False,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            await session.rollback()
            raise KbReviewConflict(REASON_TEXT_CHANGED)
        event = KbChunkReview(
            chunk_row_id=row.id,
            scope_key=row.scope_key,
            chunk_id=row.chunk_id,
            chunk_version=row.version,
            text_hash=text_hash,
            action=decision,
            previous_status=previous_status,
            new_status=new_status,
            reviewer_id=reviewer_id,
            credential_key_id=credential_key_id,
            credential_name=credential_name,
            note=note,
            created_at=now,
        )
        session.add(event)
        await session.commit()
    except KbReviewConflict:
        raise
    except BaseException:
        await session.rollback()
        raise
    row = await _load(session, tenant_id=tenant_id, row_id=row_id)
    return row, event
