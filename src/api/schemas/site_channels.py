"""Response schemas for GET /api/greenhouses/{id}/channels and /channels/events (ADR-026 §6)."""

from __future__ import annotations

import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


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
