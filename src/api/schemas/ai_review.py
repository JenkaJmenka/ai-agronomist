"""Response of the AI review routes (ADR-085 sections 5.2, 6, 12).

``AiReviewResponse`` never carries ``raw_output``, ``evidence`` or
``evidence_hash``. Every response carries the fixed ``label`` (ADR-085 D8).
"""

from __future__ import annotations

import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

AI_REVIEW_LABEL = "AI review, not a human agronomist"


class AiReviewResponse(BaseModel):
    """The AI review of one alert card, as shown to the operator.

    The answer fields (``verdict``, ``reason``, ``confidence``,
    ``evidence_refs``) are set only when ``status`` is ``reviewed``; a
    ``pending`` or ``failed`` review never shows an earlier answer.
    """

    model_config = ConfigDict(extra="forbid")

    label: Literal["AI review, not a human agronomist"] = AI_REVIEW_LABEL
    episode_id: str
    status: Literal["pending", "reviewed", "unknown", "failed"]
    verdict: Optional[Literal["plausible_fault", "likely_false_alarm", "cannot_tell"]] = None
    reason: Optional[str] = None
    confidence: Optional[Literal["low", "medium", "high"]] = None
    evidence_refs: Optional[list[str]] = None
    model: Optional[str] = None
    prompt_version: Optional[str] = None
    requested_at: Optional[datetime.datetime] = None
    updated_at: Optional[datetime.datetime] = None
    unknown_reason: Optional[str] = None
    error: Optional[str] = None
