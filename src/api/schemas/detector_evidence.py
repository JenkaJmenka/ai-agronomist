"""Pydantic v2 response model for GET /api/anomalies/episodes/{episode_id}/detector-evidence.

ADR-099 D3: the evidence a site detector stored for the episode linked to one
``anomaly_episodes`` row. The typed ``pair`` block is decided by the shape of
the evidence, never by a detector id; every other scalar entry is passed on in
``facts``.
"""

from __future__ import annotations

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

FactValue = Union[bool, int, float, str, None]


class PairEvidence(BaseModel):
    """Evidence of a residual check against a clean per-hour band."""

    residual_mean: Optional[float] = Field(
        default=None, description="Mean residual over the finite samples of the episode."
    )
    clean_band_median: Optional[float] = Field(
        default=None, description="Mean centre of the clean per-hour band over the episode."
    )
    clean_band_scale: Optional[float] = Field(
        default=None, description="Mean scale of the clean per-hour band over the episode."
    )
    share_beyond_k: Optional[float] = Field(
        default=None, description="Share (0..1) of the episode's samples at or beyond k scales."
    )
    k: Optional[float] = Field(
        default=None, description="Band multiple the residual had to exceed."
    )
    window_minutes: Optional[float] = Field(
        default=None, description="Length in minutes of the persistence window."
    )
    regime: Optional[str] = Field(
        default=None, description="Regime the band was drawn for, when the detector stored one."
    )
    season: Optional[str] = Field(
        default=None, description="Season the band was drawn for, when the detector stored one."
    )
    calibration: Optional[str] = Field(
        default=None, description="Calibration the band came from, when the detector stored one."
    )


class DetectorEvidenceResponse(BaseModel):
    """The site detector evidence of one persisted episode."""

    episode_id: str = Field(description="Id of the anomaly_episodes row asked for.")
    available: bool = Field(
        description="True when a site detector episode links to this row."
    )
    reason: Optional[Literal["no_site_detector_episode"]] = Field(
        default=None, description="Why no evidence is available; null when available."
    )
    detector_id: Optional[str] = Field(
        default=None, description="Id of the site detector that found the episode."
    )
    binding_key: Optional[str] = Field(
        default=None, description="Binding of the site detector the episode was found on."
    )
    mode: Optional[str] = Field(
        default=None, description="Mode of the site detector episode ('shadow' or 'alert')."
    )
    channels: list[str] = Field(
        default_factory=list, description="Channel keys the site detector episode covers."
    )
    onset_ts: Optional[str] = Field(
        default=None, description="Onset of the site detector episode, ISO-8601 UTC."
    )
    detected_ts: Optional[str] = Field(
        default=None, description="When the site detector declared the episode, ISO-8601 UTC."
    )
    end_ts: Optional[str] = Field(
        default=None,
        description="End of the site detector episode, else of the alert row, ISO-8601 UTC.",
    )
    is_ongoing: Optional[bool] = Field(
        default=None, description="True while the site detector episode has not ended."
    )
    duration_hours: Optional[float] = Field(
        default=None, description="Duration in hours the detector stored in its evidence."
    )
    sample_count: Optional[int] = Field(
        default=None, description="Number of finite samples the detector stored in its evidence."
    )
    pair: Optional[PairEvidence] = Field(
        default=None,
        description="Residual-against-band block, set when the evidence has that shape.",
    )
    facts: dict[str, FactValue] = Field(
        default_factory=dict,
        description="Every other top-level scalar entry of the evidence; nested values are left out.",
    )
    residual_description: Optional[str] = Field(
        default=None, description="Plain-text formula of the registered detector's residual."
    )
    has_difference_view: bool = Field(
        default=False,
        description="True when a pair block exists and the registered detector can draw its residual.",
    )
