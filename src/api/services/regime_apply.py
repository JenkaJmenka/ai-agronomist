"""Apply a regime-period change to stored data at once (ADR-107 D9).

After a period is created, edited or deleted, the API starts one background
pass for the greenhouse:

1. ``reconcile_regime_episodes`` deletes the stored site-detector episodes the
   new marks contradict: (a) an episode of a planned binding that assumes a
   crop (``site_context.assumes_crop``) and whose onset lies in a marked
   period (D6), and (b) an episode of a kind whose class attribute
   ``detects_with_context`` is exactly True (the activity kind, D7) whose onset
   is not inside an ``empty`` period. The ``anomaly_episodes`` row linked to a
   deleted episode goes too, only when its detector is the episode's detector
   and its tenant and greenhouse match. Its explanation, AI review and verdict
   rows go with it (``ON DELETE CASCADE``). Legacy upload rules write no
   ``site_detector_episodes`` row, so their episodes are never touched.
2. ``calibrate_site_detectors(until = newest row)``.
3. ``run_site_detectors(calibrate=False, trigger="upload")`` over the span the
   change touched, cut at the newest row.

Only ``run_regime_change_in_background`` commits. Nothing here enqueues LLM
explanations. The API is a single replica (ADR-009 §0.3); a pass that overlaps
a timer tick only repeats work, because the episode upsert is idempotent.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Optional

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_detection_data import newest_raw_timestamp
from src.api.services.site_detection_runner import (
    _load_bindings,
    _plan,
    _site_context,
    _utc,
    calibrate_site_detectors,
    run_site_detectors,
)
from src.api.services.site_detection_settings import SiteDetectionSettings
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.db.session import AsyncSessionLocal
from src.models.site_detection import site_context
from src.models.site_detection.contracts import Bound, Episode
from src.models.site_detection.registry import registered_detectors

logger = logging.getLogger(__name__)

# The only regime kind in which the activity kind may keep an episode (ADR-107 D4).
_ACTIVITY_KIND = "empty"


def _detects_with_context(detector: Any) -> bool:
    """True only when the kind's CLASS attribute ``detects_with_context`` is exactly True."""
    return getattr(type(detector), "detects_with_context", False) is True


def _stored_episode(row: Any) -> Episode:
    """A ``contracts.Episode`` built from a stored ``site_detector_episodes`` row."""
    onset = pd.Timestamp(_utc(row.onset_ts))
    detected = _utc(row.detected_ts)
    end = _utc(row.end_ts)
    return Episode(
        channel=str(row.channel or ""),
        channels=tuple(row.channels or ()),
        onset=onset,
        detected=onset if detected is None else pd.Timestamp(detected),
        end=None if end is None else pd.Timestamp(end),
        ongoing=bool(row.is_ongoing),
        evidence=dict(row.evidence) if isinstance(row.evidence, dict) else {},
    )


async def reconcile_regime_episodes(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> int:
    """Delete the stored site-detector episodes the scope's marks contradict.

    Returns the number of ``site_detector_episodes`` rows deleted. A kind whose
    ``plan`` raises keeps its crop-assumption episodes this time (logged at
    WARNING); its activity rule still applies. Never commits.
    """
    bindings = await _load_bindings(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    ctx = await _site_context(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, bindings=bindings)

    # (site_detector_episodes id, anomaly_episode_id, detector_id) of every row to delete.
    doomed: list[tuple[str, Optional[str], str]] = []
    for detector in registered_detectors():
        detector_id = str(detector.detector_id)
        try:
            entries = await _plan(detector, bindings)
        except Exception:
            logger.warning(
                "regime reconcile: plan of %s failed for tenant=%s greenhouse=%s",
                detector_id,
                tenant_id,
                greenhouse_id,
                exc_info=True,
            )
            entries = []
        bounds = {e.binding_key: e for e in entries if isinstance(e, Bound)}
        activity = _detects_with_context(detector)

        rows = (
            await db.execute(
                select(SiteDetectorEpisode).where(
                    SiteDetectorEpisode.tenant_id == tenant_id,
                    SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                    SiteDetectorEpisode.detector_id == detector_id,
                )
            )
        ).scalars().all()
        for row in rows:
            period = site_context.regime_at(ctx, _utc(row.onset_ts))
            bound = bounds.get(row.binding_key)
            contradicted = (
                bound is not None
                and period is not None
                and site_context.assumes_crop(detector, bound, ctx, _stored_episode(row))
            )
            if not contradicted and activity:
                contradicted = period is None or period.kind != _ACTIVITY_KIND
            if contradicted:
                doomed.append((row.id, row.anomaly_episode_id, detector_id))

    if not doomed:
        return 0

    for _, anomaly_id, detector_id in doomed:
        if anomaly_id is None:
            continue
        await db.execute(
            delete(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.id == anomaly_id,
                AnomalyEpisodeRecord.detector == detector_id,
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            )
        )
    ids = [row_id for row_id, _, _ in doomed]
    await db.execute(
        delete(SiteDetectorEpisode).where(
            SiteDetectorEpisode.tenant_id == tenant_id,
            SiteDetectorEpisode.greenhouse_id == greenhouse_id,
            SiteDetectorEpisode.id.in_(ids),
        )
    )
    return len(ids)


async def apply_regime_change(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: Optional[dt.datetime],
) -> None:
    """Reconcile, recalibrate and re-run the touched span of one greenhouse (ADR-107 D9).

    Returns at once when the site detectors are disabled or the scope has no
    non-synthetic row. ``span_end`` None is an open end. The run covers
    ``[span_start, min(span_end, newest row)]`` and is skipped when
    ``span_start`` is after the newest row. Never commits; never enqueues
    explanations.
    """
    if not SiteDetectionSettings.from_env().enabled:
        return
    newest = await newest_raw_timestamp(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    if newest is None:
        return
    await reconcile_regime_episodes(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    await calibrate_site_detectors(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, until=newest)
    start = _utc(span_start)
    if start is None or start > newest:
        return
    end = newest if span_end is None else min(_utc(span_end), newest)
    await run_site_detectors(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        span_start=start,
        span_end=end,
        trigger="upload",
        calibrate=False,
    )


async def run_regime_change_in_background(
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: Optional[dt.datetime],
) -> None:
    """``apply_regime_change`` in its own session, then commit.

    Any exception is logged at WARNING with tenant and greenhouse and
    swallowed: the route has already answered.
    """
    try:
        async with AsyncSessionLocal() as db:
            await apply_regime_change(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                span_start=span_start,
                span_end=span_end,
            )
            await db.commit()
    except Exception:
        logger.warning(
            "regime change pass failed for tenant=%s greenhouse=%s",
            tenant_id,
            greenhouse_id,
            exc_info=True,
        )


__all__ = [
    "apply_regime_change",
    "reconcile_regime_episodes",
    "run_regime_change_in_background",
]
