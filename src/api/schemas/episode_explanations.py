"""Response schema for GET /api/anomalies/episodes/{episode_id}/explanation (ADR-018 §7.2)."""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict


class EpisodeExplanationResponse(BaseModel):
    """The ``episode_explanations`` row without ``raw_output``."""

    model_config = ConfigDict(from_attributes=True)

    episode_id: str
    tenant_id: str
    greenhouse_id: str
    status: Literal["pending", "explained", "unknown", "failed"]
    likely_cause_code: Optional[str] = None
    likely_cause_label: Optional[str] = None
    confidence: Optional[Literal["low", "medium", "high"]] = None
    result: Optional[dict[str, Any]] = None
    evidence: Optional[dict[str, Any]] = None
    evidence_hash: Optional[str] = None
    unknown_reason: Optional[str] = None
    error: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    created_at: datetime.datetime
    updated_at: datetime.datetime
