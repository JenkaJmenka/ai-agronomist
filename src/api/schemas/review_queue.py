"""Schemas for the Operator Feedback review queue and episode verdicts (ADR-040 section 2.5)."""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator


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


EpisodeVerdictValue = Literal["confirmed_anomaly", "false_positive", "unclear"]


class EpisodeVerdictRequest(BaseModel):
    """Operator verdict on one upload episode row.

    Exactly one of ``verdict`` and ``is_true_anomaly`` must be given (ADR-076 D3);
    both or neither is a validation error, so the route answers 422.
    """

    tenant_id: str = Field(..., min_length=1)
    episode_id: str = Field(..., min_length=1)
    verdict: Optional[EpisodeVerdictValue] = Field(
        None,
        description=(
            "The verdict to store, including 'unclear' (ADR-076 D3). Give this or "
            "is_true_anomaly, never both: only one may be given, so neither wins over the other."
        ),
    )
    is_true_anomaly: Optional[bool] = Field(
        None,
        description=(
            "Kept for existing clients: true stores 'confirmed_anomaly', false stores "
            "'false_positive'. Give this or verdict, never both."
        ),
    )
    operator_id: str = Field(..., min_length=1, max_length=255)
    operator_confidence: float = Field(0.8, ge=0.0, le=1.0)
    pattern_type_observed: Optional[str] = Field(None, max_length=255)
    actual_root_cause: Optional[str] = Field(None, max_length=1024)

    @model_validator(mode="after")
    def _exactly_one_verdict_field(self) -> "EpisodeVerdictRequest":
        if (self.verdict is None) == (self.is_true_anomaly is None):
            raise ValueError("give exactly one of 'verdict' and 'is_true_anomaly'")
        return self


class EpisodeVerdictResponse(BaseModel):
    """The stored verdict. ``learning_triggered`` is always False (ADR-040 section 2.6)."""

    status: str = "verdict_recorded"
    episode_id: str
    verdict: EpisodeVerdictValue
    operator_id: str
    updated_at: datetime.datetime
    learning_triggered: bool = False
