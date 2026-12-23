"""
Pydantic v2 schemas for the active learning / feedback API.

Shapes the response of the learning-progress endpoint. The request and
response models of the removed ``/mark``, ``/statistics/{tenant_id}`` and
``/record-outcome`` routes went with them (no caller).
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class LearningProgressResponse(BaseModel):
    """Response body for GET /api/feedback/learning-progress/{tenant_id}."""

    customer_id: str = Field(..., description="Customer identifier")
    progress_percent: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Percent progress toward next retrain",
    )
    samples_needed: int = Field(
        ...,
        ge=0,
        description="High-quality samples still needed",
    )
    high_quality_count: int = Field(
        ..., ge=0, description="Current high-quality count"
    )
    total_feedback: int = Field(
        ..., ge=0, description="Total feedback collected"
    )
    last_retrain: Optional[str] = Field(
        default=None,
        description="ISO timestamp of last retrain; null until the first retraining cycle completes",
    )
    next_retrain_eligible: Optional[datetime] = Field(
        default=None,
        description="Null until the first retraining cycle completes",
    )
