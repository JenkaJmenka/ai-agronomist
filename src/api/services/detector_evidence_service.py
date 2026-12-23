"""Site detector evidence of one persisted episode (ADR-099 D3).

``linked_site_episode`` reads the ``site_detector_episodes`` row linked to an
``anomaly_episodes`` row (one statement, tenant and greenhouse filtered).
``build_evidence`` turns it into the response dict without any further query.

The typed pair block is decided by the shape of the evidence, never by a
detector id; the registered detector (looked up by id) only supplies the
residual description and whether a difference view can be drawn.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.sample_enrichment import iso_or_none
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.models.site_detection.registry import registered_detectors

UNAVAILABLE_REASON = "no_site_detector_episode"
_COMMON_KEYS = ("duration_hours", "sample_count")
_SHAPE_NUMBER_KEYS = ("residual_mean", "share_beyond_k", "k", "window_minutes")
_SHAPE_TEXT_KEYS = ("regime", "season", "calibration")
_BAND_KEY = "clean_band"


async def linked_site_episode(
    db: AsyncSession, *, record_id: str, tenant_id: str, greenhouse_id: str
) -> Optional[SiteDetectorEpisode]:
    """The lowest-id site detector episode linked to ``record_id`` in this tenant and greenhouse."""
    return (
        await db.execute(
            select(SiteDetectorEpisode)
            .where(
                SiteDetectorEpisode.tenant_id == tenant_id,
                SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                SiteDetectorEpisode.anomaly_episode_id == record_id,
            )
            .order_by(SiteDetectorEpisode.id)
            .limit(1)
        )
    ).scalar_one_or_none()


def _finite(x: Any) -> Optional[float]:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _count(x: Any) -> Optional[int]:
    f = _finite(x)
    if f is None or not f.is_integer():
        return None
    return int(f)


def _iso_utc(ts: Any) -> Optional[str]:
    if isinstance(ts, dt.datetime):
        ts = ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)
    return iso_or_none(ts)


def _is_fact(value: Any) -> bool:
    if value is None or isinstance(value, (bool, int, str)):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _has_band_shape(evidence: dict[str, Any]) -> bool:
    return "residual_mean" in evidence and "k" in evidence and isinstance(evidence.get(_BAND_KEY), dict)


def _band_block(evidence: dict[str, Any]) -> dict[str, Any]:
    band = evidence[_BAND_KEY]
    block: dict[str, Any] = {key: _finite(evidence.get(key)) for key in _SHAPE_NUMBER_KEYS}
    block["clean_band_median"] = _finite(band.get("median"))
    block["clean_band_scale"] = _finite(band.get("scale"))
    for key in _SHAPE_TEXT_KEYS:
        value = evidence.get(key)
        block[key] = value if isinstance(value, str) else None
    return block


def _registered(detector_id: Optional[str]) -> Any:
    for det in registered_detectors():
        if getattr(det, "detector_id", None) == detector_id:
            return det
    return None


def _unavailable(record: AnomalyEpisodeRecord) -> dict[str, Any]:
    return {
        "episode_id": record.id,
        "available": False,
        "reason": UNAVAILABLE_REASON,
        "detector_id": None,
        "binding_key": None,
        "mode": None,
        "channels": [],
        "onset_ts": None,
        "detected_ts": None,
        "end_ts": None,
        "is_ongoing": None,
        "duration_hours": None,
        "sample_count": None,
        "pair": None,
        "facts": {},
        "residual_description": None,
        "has_difference_view": False,
    }


def build_evidence(record: AnomalyEpisodeRecord, linked: Optional[SiteDetectorEpisode]) -> dict[str, Any]:
    """The detector-evidence response dict of ``record`` and its linked site row (no DB access)."""
    if linked is None:
        return _unavailable(record)

    evidence = linked.evidence if isinstance(linked.evidence, dict) else {}
    block = _band_block(evidence) if _has_band_shape(evidence) else None

    used = set(_COMMON_KEYS)
    if block is not None:
        used.update(_SHAPE_NUMBER_KEYS)
        used.add(_BAND_KEY)
        used.update(k for k in _SHAPE_TEXT_KEYS if isinstance(evidence.get(k), str))
    facts = {
        str(key): value
        for key, value in evidence.items()
        if key not in used and _is_fact(value)
    }

    det = _registered(linked.detector_id)
    formula = getattr(det, "residual_formula", None) if det is not None else None
    view = getattr(det, "residual_view", None) if det is not None else None
    channels = linked.channels if isinstance(linked.channels, list) else []

    return {
        "episode_id": record.id,
        "available": True,
        "reason": None,
        "detector_id": linked.detector_id,
        "binding_key": linked.binding_key,
        "mode": linked.mode,
        "channels": [str(c) for c in channels],
        "onset_ts": _iso_utc(linked.onset_ts),
        "detected_ts": _iso_utc(linked.detected_ts),
        "end_ts": _iso_utc(linked.end_ts if linked.end_ts is not None else record.end_ts),
        "is_ongoing": bool(linked.is_ongoing),
        "duration_hours": _finite(evidence.get("duration_hours")),
        "sample_count": _count(evidence.get("sample_count")),
        "pair": block,
        "facts": facts,
        "residual_description": formula if isinstance(formula, str) and formula else None,
        "has_difference_view": block is not None and callable(view),
    }
