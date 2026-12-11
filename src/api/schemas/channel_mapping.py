"""Request and response schemas of the F2 channel-mapping API (ADR-041 §5.6).

A run never exposes ``evidence``, ``evidence_hash`` or ``raw_output``; no item
carries a tenant or greenhouse id.
"""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ChannelMappingRunRequest(BaseModel):
    """Body of POST /api/greenhouses/{id}/channel-mapping/runs."""

    tenant_id: str = Field(..., min_length=1)
    operator_id: str = Field(..., min_length=1, max_length=255)
    # None: every qualifying channel. A list names a subset (empty -> no_targets).
    channel_keys: Optional[list[str]] = Field(default=None, max_length=1000)


class ChannelMappingProposalItem(BaseModel):
    """One proposal of a run."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str
    channel_key: str
    status: str
    role: Optional[str] = None
    quantity: Optional[str] = None
    unit: Optional[str] = None
    location: Optional[str] = None
    confidence: Optional[str] = None
    evidence_refs: Optional[list[Any]] = None
    unknown_reason: Optional[str] = None
    decided_by: Optional[str] = None
    decided_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class ChannelMappingRunItem(BaseModel):
    """One run, with its proposals (empty while pending)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    requested_by: str
    channel_keys: list[str]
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
    proposals: list[ChannelMappingProposalItem] = Field(default_factory=list)


class ChannelMappingRunsResponse(BaseModel):
    """GET …/channel-mapping/runs: newest run first."""

    tenant_id: str
    greenhouse_id: str
    enabled: bool
    runs: list[ChannelMappingRunItem]


class ProposalDecisionRequest(BaseModel):
    """Body of PUT …/channel-mapping/proposals/{proposal_id}.

    On ``confirm``, any of ``role``/``quantity``/``unit``/``location`` given
    replaces the proposal's descriptor as a whole (edit and confirm).
    """

    tenant_id: str = Field(..., min_length=1)
    operator_id: str = Field(..., min_length=1, max_length=255)
    decision: Literal["confirm", "reject"]
    role: Optional[str] = None
    quantity: Optional[str] = None
    unit: Optional[str] = None
    location: Optional[str] = None
