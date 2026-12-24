"""Apply a regime-period change to stored data at once (ADR-107 D9).

After a period is created, edited or deleted, the API starts one background
pass for the greenhouse:

1. ``reconcile_regime_episodes`` deletes the stored site-detector episodes the
   new marks contradict: (a) an episode of a planned binding that assumes a
   crop (``site_context.assumes_crop``) and whose onset lies in a marked
   period (D6), and (b) an episode of a kind that declares the regime kinds it
   is active in only (``site_context.active_regime_kinds``, the class
   attribute ``active_only_in_regimes``; ADR-109 D5) whose onset lies in no
   period or in a period whose kind it does not declare. A kind without a
   declaration is never touched by rule (b), also when it detects with the
   context. The ``anomaly_episodes`` rows linked to the deleted episodes go
   too, in one statement, each only when its detector is the episode's
   detector and its tenant and greenhouse match. Their explanation, AI review
   and verdict rows go with them (``ON DELETE CASCADE``). Legacy upload rules
   write no ``site_detector_episodes`` row, so their episodes are never
   touched.
2. ``calibrate_site_detectors(until = newest row)``.
3. ``run_site_detectors(calibrate=False, trigger="upload")`` over the span the
   change touched, cut at the newest row.

Only ``run_regime_change_in_background`` commits. Nothing here enqueues LLM
explanations. Passes of one greenhouse run one after the other in this
process: each holds the greenhouse's lock from before its session opens until
after its commit (ADR-109 D3). The API is a single replica (ADR-009 §0.3) and
this lock does not make a second replica safe. A timer run does not take the
lock (ADR-109 section 3 item 2).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections import defaultdict
from typing import Any, Optional

import pandas as pd
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_detection_data import newest_raw_timestamp
from src.api.services.site_detection_runner import (
    calibrate_site_detectors,
    load_channel_bindings,
    load_site_context,
    plan_detector,
    run_site_detectors,
    to_utc,
)
from src.api.services.site_detection_settings import SiteDetectionSettings
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.db.session import AsyncSessionLocal
from src.models.site_detection import site_context
from src.models.site_detection.contracts import Bound, Episode
from src.models.site_detection.registry import registered_detectors

logger = logging.getLogger(__name__)

# One lock per (tenant_id, greenhouse_id), created on first use and never
# removed (ADR-109 D3). Per process: the API is a single replica.
_SCOPE_LOCKS: dict[tuple[str, str], asyncio.Lock] = {}


def _scope_lock(tenant_id: str, greenhouse_id: str) -> asyncio.Lock:
    """The lock of the scope's regime passes, created on first use."""
    key = (tenant_id, greenhouse_id)
    lock = _SCOPE_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _SCOPE_LOCKS[key] = lock
    return lock


def _stored_episode(row: Any) -> Episode:
    """A ``contracts.Episode`` built from a stored ``site_detector_episodes`` row."""
    onset = pd.Timestamp(to_utc(row.onset_ts))
    detected = to_utc(row.detected_ts)
    end = to_utc(row.end_ts)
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
    bindings = await load_channel_bindings(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    ctx = await load_site_context(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, bindings=bindings)

    # (site_detector_episodes id, anomaly_episode_id, detector_id) of every row to delete.
    doomed: list[tuple[str, Optional[str], str]] = []
    for detector in registered_detectors():
        detector_id = str(detector.detector_id)
        try:
            entries = await plan_detector(detector, bindings)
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
        kinds = site_context.active_regime_kinds(detector)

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
            period = site_context.regime_at(ctx, to_utc(row.onset_ts))
            bound = bounds.get(row.binding_key)
            contradicted = (
                bound is not None
                and period is not None
                and site_context.assumes_crop(detector, bound, ctx, _stored_episode(row))
            )
            if not contradicted and kinds is not None:
                contradicted = period is None or period.kind not in kinds
            if contradicted:
                doomed.append((row.id, row.anomaly_episode_id, detector_id))

    if not doomed:
        return 0

    # One statement for every linked row; the detector stays a condition per
    # row, so a linked row of another detector is kept. No tuple IN.
    linked: dict[str, list[str]] = defaultdict(list)
    for _, anomaly_id, detector_id in doomed:
        if anomaly_id is not None:
            linked[detector_id].append(anomaly_id)
    if linked:
        await db.execute(
            delete(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                or_(
                    *(
                        and_(AnomalyEpisodeRecord.detector == det, AnomalyEpisodeRecord.id.in_(ids))
                        for det, ids in linked.items()
                    )
                ),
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
    start = to_utc(span_start)
    if start is None or start > newest:
        return
    end = newest if span_end is None else min(to_utc(span_end), newest)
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
    """``apply_regime_change`` in its own session, then commit, under the scope's lock.

    The lock of ``(tenant_id, greenhouse_id)`` is held from before the session
    opens until after the commit, so the next pass of the greenhouse reads what
    this one committed (ADR-109 D3); it is released when the pass raises. Any
    exception is logged at WARNING with tenant and greenhouse and swallowed:
    the route has already answered.
    """
    try:
        async with _scope_lock(tenant_id, greenhouse_id):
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
