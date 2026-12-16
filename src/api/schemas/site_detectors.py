"""Response schemas for GET /api/greenhouses/{id}/detectors and /detectors/episodes (ADR-030 §5, §9)."""

from __future__ import annotations

import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class SiteDetectorItem(BaseModel):
    """One ``site_detectors`` row, without tenant or greenhouse id and without ``params``.

    ``params`` is internal and can be large, so it is never returned.
    ``alerting_enabled`` is the effective value: the kind's code switch in
    ``SITE_DETECTOR_ALERTING_ENABLED`` is on, the env kill switch does not
    force it off, and no operator muted it at this greenhouse. ``muted`` is
    the operator mute of the kind at this greenhouse; ``forced_off`` is true
    when the ``SITE_DETECTOR_ALERTING_FORCE_OFF`` env kill switch forces the
    kind off. A mute can only take alerting away, never turn it on.
    """

    model_config = ConfigDict(from_attributes=True)

    detector_id: str
    binding_key: str
    channels: Optional[list[str]] = None
    state: str
    state_reason: Optional[str] = None
    calibrated_from: Optional[datetime.datetime] = None
    calibrated_to: Optional[datetime.datetime] = None
    clean_weeks_used: Optional[int] = None
    budget: Optional[Any] = None
    evaluated_to: Optional[datetime.datetime] = None
    updated_at: datetime.datetime
    alerting_enabled: bool
    muted: bool
    forced_off: bool


class SiteDetectorMuteRequest(BaseModel):
    """Body of PUT /api/greenhouses/{id}/detectors/{detector_id}/mute."""

    tenant_id: str = Field(..., min_length=1)
    muted: bool
    operator_id: str = Field(..., min_length=1, max_length=255)


class SiteDetectorMuteResponse(BaseModel):
    """The mute of one detector kind at one greenhouse after the request.

    ``muted_by`` and ``muted_at`` are null when the kind is not muted.
    ``alerting_enabled`` is the effective value, as in ``SiteDetectorItem``.
    """

    tenant_id: str
    greenhouse_id: str
    detector_id: str
    muted: bool
    muted_by: Optional[str] = None
    muted_at: Optional[datetime.datetime] = None
    forced_off: bool
    alerting_enabled: bool


class SiteDetectorsResponse(BaseModel):
    """All detector bindings of one greenhouse, ordered by (detector_id, binding_key)."""

    model_config = ConfigDict(from_attributes=True)

    tenant_id: str
    greenhouse_id: str
    detectors: list[SiteDetectorItem]


class SiteDetectorEpisodeItem(BaseModel):
    """One episode a site detector found (shadow or alert mode)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    detector_id: str
    binding_key: str
    channel: Optional[str] = None
    channels: Optional[list[str]] = None
    mode: str
    onset_ts: datetime.datetime
    detected_ts: Optional[datetime.datetime] = None
    end_ts: Optional[datetime.datetime] = None
    is_ongoing: bool
    evidence: Optional[dict[str, Any]] = None
    trigger: str
    anomaly_episode_id: Optional[str] = None


class SiteDetectorEpisodesResponse(BaseModel):
    """Episodes of one greenhouse's detectors, newest onset first."""

    model_config = ConfigDict(from_attributes=True)

    tenant_id: str
    greenhouse_id: str
    episodes: list[SiteDetectorEpisodeItem]
