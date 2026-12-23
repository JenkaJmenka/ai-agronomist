"""Site detector evidence of one persisted episode (ADR-099 D3).

``linked_site_episode`` reads the ``site_detector_episodes`` row linked to an
``anomaly_episodes`` row (one statement, tenant and greenhouse filtered).
``build_evidence`` turns it into the response dict without any further query.

The typed pair block is decided by the shape of the evidence, never by a
detector id; the registered detector (looked up by id) only supplies the
residual description and whether a difference view can be drawn.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.sample_enrichment import iso_or_none
from src.api.services.site_detection_data import load_channel_frame
from src.db.models import AnomalyEpisodeRecord, SiteDetector, SiteDetectorEpisode
from src.models.site_detection.contracts import Bound
from src.models.site_detection.registry import registered_detectors

UNAVAILABLE_REASON = "no_site_detector_episode"

# API request limits of GET .../detector-series (ADR-099 D5), not detector settings.
SERIES_MAX_SPAN_DAYS = 31
SERIES_MAX_POINTS = 1500
_SERIES_MIN_PAD = dt.timedelta(hours=1)
_INCLUSIVE_END = dt.timedelta(microseconds=1)
_BAND_SOURCE = "current_calibration"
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
        used |= set(_SHAPE_NUMBER_KEYS) | {_BAND_KEY}
        used |= {k for k in _SHAPE_TEXT_KEYS if isinstance(evidence.get(k), str)}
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


# ---------------------------------------------------------------------------
# detector series (ADR-099 D5)
# ---------------------------------------------------------------------------


def _utc(ts: dt.datetime) -> dt.datetime:
    """A UTC-aware datetime; a naive value (SQLite, a query without offset) is UTC."""
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def _series_window(
    onset: dt.datetime,
    episode_end: dt.datetime,
    start: Optional[dt.datetime],
    end: Optional[dt.datetime],
) -> tuple[dt.datetime, dt.datetime, bool]:
    """``(window_start, window_end, clamped)``: the asked or padded window, cut to the span limit."""
    if start is not None and end is not None:
        lo, hi = _utc(start), _utc(end)
    else:
        pad = max((episode_end - onset) / 2, _SERIES_MIN_PAD)
        lo, hi = onset - pad, episode_end + pad
    span = dt.timedelta(days=SERIES_MAX_SPAN_DAYS)
    if hi - lo <= span:
        return lo, hi, False
    middle = onset + (episode_end - onset) / 2
    # Centred on the episode's middle, kept inside the window it was cut from.
    cut_lo = min(max(middle - span / 2, lo), hi - span)
    return cut_lo, cut_lo + span, True


def _series_points(view_frame: Any) -> tuple[list[dict[str, Any]], bool]:
    """Points in time order, thinned to ``SERIES_MAX_POINTS`` (+ the last row) when longer."""
    frame = view_frame.sort_index(kind="mergesort")
    n_rows = len(frame)
    positions = list(range(n_rows))
    downsampled = n_rows > SERIES_MAX_POINTS
    if downsampled:
        step = math.ceil(n_rows / SERIES_MAX_POINTS)
        positions = positions[::step]
        if positions[-1] != n_rows - 1:
            positions.append(n_rows - 1)
    columns = {name: frame[name].to_numpy() for name in ("residual", "centre", "lower", "upper")}
    index = frame.index
    points = [
        {
            "ts": _iso_utc(index[i].to_pydatetime()),
            **{name: _finite(float(values[i])) for name, values in columns.items()},
        }
        for i in positions
    ]
    return points, downsampled


async def build_series(
    db: AsyncSession,
    *,
    record: AnomalyEpisodeRecord,
    tenant_id: str,
    greenhouse_id: str,
    start: Optional[dt.datetime],
    end: Optional[dt.datetime],
) -> dict[str, Any]:
    """The residual of the linked episode's bound channels with its clean band (read only).

    The series is recomputed from stored readings by the registered
    detector's ``residual_view`` with the params stored now; evidence never
    holds a series (ADR-030 section 4).
    """
    out: dict[str, Any] = {
        "episode_id": record.id,
        "available": False,
        "reason": None,
        "detector_id": None,
        "channels": [],
        "residual_description": None,
        "k": None,
        "onset_ts": None,
        "detected_ts": None,
        "end_ts": None,
        "is_ongoing": None,
        "window_start": None,
        "window_end": None,
        "window_clamped": False,
        "downsampled": False,
        "band_source": _BAND_SOURCE,
        "calibrated_to": None,
        "points": [],
    }

    linked = await linked_site_episode(
        db, record_id=record.id, tenant_id=tenant_id, greenhouse_id=greenhouse_id
    )
    if linked is None:
        out["reason"] = UNAVAILABLE_REASON
        return out

    channels = [str(c) for c in linked.channels] if isinstance(linked.channels, list) else []
    onset = _utc(linked.onset_ts)
    end_source = linked.end_ts if linked.end_ts is not None else record.end_ts
    if end_source is None:
        end_source = linked.detected_ts if linked.detected_ts is not None else linked.onset_ts
    episode_end = max(_utc(end_source), onset)
    lo, hi, clamped = _series_window(onset, episode_end, start, end)
    out |= {
        "detector_id": linked.detector_id,
        "channels": channels,
        "onset_ts": _iso_utc(onset),
        "detected_ts": _iso_utc(linked.detected_ts),
        "end_ts": _iso_utc(linked.end_ts if linked.end_ts is not None else record.end_ts),
        "is_ongoing": bool(linked.is_ongoing),
        "window_start": _iso_utc(lo),
        "window_end": _iso_utc(hi),
        "window_clamped": clamped,
    }

    det = _registered(linked.detector_id)
    formula = getattr(det, "residual_formula", None) if det is not None else None
    out["residual_description"] = formula if isinstance(formula, str) and formula else None
    if det is None or not callable(getattr(det, "residual_view", None)):
        out["reason"] = "no_difference_view"
        return out

    row = (
        await db.execute(
            select(SiteDetector.params, SiteDetector.calibrated_to).where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id == linked.detector_id,
                SiteDetector.binding_key == linked.binding_key,
            )
        )
    ).one_or_none()
    if row is not None:
        out["calibrated_to"] = _iso_utc(row.calibrated_to)
    if row is None or not isinstance(row.params, dict):
        out["reason"] = "no_params"
        return out

    frame = await load_channel_frame(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        since=lo,
        until=hi + _INCLUSIVE_END,
        channel_keys=channels,
    )
    if frame.empty:
        out["reason"] = "no_readings"
        return out

    bound = Bound(linked.binding_key, tuple(channels))
    view = await asyncio.to_thread(det.residual_view, bound, frame, row.params, at=onset)
    if view is None:
        out["reason"] = "no_params"
        return out

    points, downsampled = _series_points(view.frame)
    out |= {"available": True, "k": _finite(view.k), "downsampled": downsampled, "points": points}
    return out
