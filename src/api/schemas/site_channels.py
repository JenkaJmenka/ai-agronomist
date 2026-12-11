"""Response schemas for GET /api/greenhouses/{id}/channels and /channels/events (ADR-026 §6)."""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class SiteChannelItem(BaseModel):
    """One ``site_channels`` row, without tenant or greenhouse id."""

    model_config = ConfigDict(from_attributes=True)

    channel_key: str
    role: str
    quantity: Optional[str] = None
    unit: Optional[str] = None
    location: Optional[str] = None
    vendor_field: Optional[str] = None
    declared_by: str
    status: str
    status_reason: Optional[str] = None
    metrics: Optional[dict[str, Any]] = None
    first_seen: Optional[datetime.datetime] = None
    last_seen: Optional[datetime.datetime] = None
    calibrated_from: Optional[datetime.datetime] = None
    calibrated_to: Optional[datetime.datetime] = None
    operator_override: Optional[dict[str, Any]] = None
    updated_at: datetime.datetime


class SiteChannelsResponse(BaseModel):
    """All channels of one greenhouse, ordered by channel key."""

    model_config = ConfigDict(from_attributes=True)

    tenant_id: str
    greenhouse_id: str
    channels: list[SiteChannelItem]


class SiteChannelEventItem(BaseModel):
    """One status change of a site channel."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    channel_key: str
    old_status: Optional[str] = None
    new_status: str
    reason: Optional[str] = None
    trigger: str
    occurred_at: datetime.datetime


class SiteChannelEventsResponse(BaseModel):
    """Status changes of a greenhouse's channels, newest first."""

    model_config = ConfigDict(from_attributes=True)

    tenant_id: str
    greenhouse_id: str
    events: list[SiteChannelEventItem]


class ChannelDeclarationRequest(BaseModel):
    """Body of PUT /api/greenhouses/{id}/channels/declaration (ADR-041 §3.2).

    ``role``, ``quantity``, ``unit`` and ``location`` are read for
    ``declare`` only. ``proposal_id`` is accepted for the F2 confirm path's
    shape but the HTTP route never uses it (it passes source='manual').
    """

    tenant_id: str = Field(..., min_length=1)
    channel_key: str = Field(..., min_length=1, max_length=255)
    operator_id: str = Field(..., min_length=1, max_length=255)
    action: Literal["declare", "reset", "confirm_absent"]
    role: Optional[str] = None
    quantity: Optional[str] = None
    unit: Optional[str] = None
    location: Optional[str] = None
    proposal_id: Optional[int] = None


class ChannelVocabularyQuantity(BaseModel):
    """One quantity with the roles and units it allows."""

    quantity: str
    roles: list[str]
    units: list[str]


class ChannelVocabularyResponse(BaseModel):
    """The channel vocabulary of ADR-041 §3.1, without the plausible ranges."""

    roles: list[str]
    roles_without_quantity: list[str]
    quantities: list[ChannelVocabularyQuantity]
    location_pattern: str
