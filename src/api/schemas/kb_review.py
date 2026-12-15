"""Schemas of the knowledge-base review API (ADR-066 section 15.3).

No schema carries the vector of a chunk, the row's tenant_id, content_hash or
the credential fields of a review record.
"""

from __future__ import annotations

import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReviewStatus = Literal["unreviewed", "reviewed", "rejected"]
LicenceStatus = Literal["unchecked", "checked"]
ReviewAction = Literal["approve", "reject", "ingest_reset"]
Decision = Literal["approve", "reject"]

TEXT_HASH_PATTERN = r"^[0-9a-f]{64}$"
NOTE_MAX_CHARS = 1000


class KbReviewChunkSummary(BaseModel):
    """One chunk in the review list; ``scope`` is 'shared' or 'site' (per-tenant)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    chunk_id: str
    scope: Literal["shared", "site"]
    greenhouse_id: Optional[str] = None
    collection: str
    title: str
    source: str
    licence: str
    licence_status: LicenceStatus
    text_origin: str
    language: str
    crop: Optional[str] = None
    stage: Optional[str] = None
    detector: Optional[str] = None
    sensor_type: Optional[str] = None
    version: int
    review_status: ReviewStatus
    reviewed_by: Optional[str] = None
    review_date: Optional[datetime.date] = None
    stale_review: bool
    text_hash: str
    updated_at: datetime.datetime


class KbReviewChunk(KbReviewChunkSummary):
    """The summary plus the chunk's text."""

    body: str


class KbReviewEvent(BaseModel):
    """One record of kb_chunk_reviews, without the credential fields."""

    model_config = ConfigDict(from_attributes=True)

    action: ReviewAction
    previous_status: ReviewStatus
    new_status: ReviewStatus
    reviewer_id: str
    text_hash: str
    note: Optional[str] = None
    created_at: datetime.datetime


class KbReviewListResponse(BaseModel):
    """Chunks under the filters, capped by ``limit``; ``total`` is uncapped."""

    items: list[KbReviewChunkSummary]
    total: int = Field(..., ge=0)


class KbReviewChunkResponse(BaseModel):
    """One chunk and its review records, newest first."""

    chunk: KbReviewChunk
    history: list[KbReviewEvent]


class KbReviewDecisionRequest(BaseModel):
    """Approve or reject one chunk, bound to the text_hash the reviewer read."""

    tenant_id: str = Field(..., min_length=1)
    decision: Decision
    text_hash: str = Field(..., pattern=TEXT_HASH_PATTERN)
    note: Optional[str] = Field(None, max_length=NOTE_MAX_CHARS)

    @model_validator(mode="after")
    def _reject_needs_note(self) -> "KbReviewDecisionRequest":
        if self.decision == "reject" and (self.note is None or not self.note.strip()):
            raise ValueError("a reject needs a non-blank note")
        return self


class KbReviewDecisionResponse(BaseModel):
    """The chunk after the decision and the record written for it."""

    chunk: KbReviewChunk
    event: KbReviewEvent
