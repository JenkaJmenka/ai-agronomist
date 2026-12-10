"""Schemas for the Operator Feedback review queue and episode verdicts (ADR-040 section 2.5)."""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class ReviewQueueItem(BaseModel):
    """One open item: an unresolved Incident or an unlabelled upload episode row."""

    kind: Literal["incident", "episode"]
    id: str
    tenant_id: str
    greenhouse_id: str
    detected_at: datetime.datetime = Field(
        ..., description="Incident detected_at; episode onset_ts")
    end_ts: Optional[datetime.datetime] = None
    anomaly_score: Optional[float] = Field(
        None, description="Incident anomaly_score; episode peak_score (may be null)")
    fault_type: Optional[str] = None
    root_cause: Optional[str] = None
    root_cause_details: Optional[dict[str, Any]] = None
    channel: Optional[str] = None
    detector: Optional[str] = None
    severity: Optional[str] = None
    is_ongoing: Optional[bool] = None
    explanation_status: Optional[Literal["pending", "explained", "unknown", "failed"]] = None
    likely_cause_label: Optional[str] = None
    explanation_confidence: Optional[Literal["low", "medium", "high"]] = None


class ReviewQueueResponse(BaseModel):
    """Newest-first open items, capped by ``limit``; ``open_count`` is uncapped."""

    items: list[ReviewQueueItem]
    open_count: int = Field(..., ge=0)


class EpisodeVerdictRequest(BaseModel):
    """Operator verdict on one upload episode row."""

    tenant_id: str = Field(..., min_length=1)
    episode_id: str = Field(..., min_length=1)
    is_true_anomaly: bool
    operator_id: str = Field(..., min_length=1, max_length=255)
    operator_confidence: float = Field(0.8, ge=0.0, le=1.0)
    pattern_type_observed: Optional[str] = Field(None, max_length=255)
    actual_root_cause: Optional[str] = Field(None, max_length=1024)


class EpisodeVerdictResponse(BaseModel):
    """The stored verdict. ``learning_triggered`` is always False (ADR-040 section 2.6)."""

    status: str = "verdict_recorded"
    episode_id: str
    verdict: Literal["confirmed_anomaly", "false_positive"]
    operator_id: str
    updated_at: datetime.datetime
    learning_triggered: bool = False
