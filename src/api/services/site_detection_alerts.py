"""Alert rows for alerting site detectors (ADR-030 §9.3).

``write_alert_rows`` gives every alert-mode ``site_detector_episodes`` row of
one scope its ``anomaly_episodes`` row and links the two through
``site_detector_episodes.anomaly_episode_id``. Shadow rows are never touched.
A binding writes ``mode='alert'`` only while it is ``alerting``, which needs
its kind's ``SITE_DETECTOR_ALERTING_ENABLED`` switch on: with every switch
False this module writes nothing.

Rules:

- The row is upserted on the key every ``anomaly_episodes`` writer uses
  (``_EPISODE_CONFLICT_COLS``), through ``bulk_upsert_rows``, so a second call
  writes no second row; the link makes a second call skip the episode anyway.
- ``path`` is ``'upload'`` for the upload trigger and ``'live'`` for the timer:
  no new path value (every reader and the ``EvidencePack`` path Literal keep
  their vocabulary). ``severity`` is ``'unclassified'`` (no severity exists),
  ``peak_score`` NULL (the LSTM score is not an input, ADR-014 B9).
  ``fault_type`` is ``'stuck_fault'`` for ``stuck_tolerant``, the detector id
  itself for ``setpoint_not_reached`` and ``pinned_at_limit`` (ADR-101 §11.10),
  and ``'unknown'`` for every other detector id.
- A linked row gets ``end_ts``, ``duration_seconds`` and ``is_ongoing`` from
  its episode, only when the linked row's detector is the episode's detector.
- De-duplication: a ``stuck_tolerant`` episode overlapped in time by a
  ``stuck_fault`` row on the same channel (the exact rule already told the
  grower) gets no row and stays unlinked; the reason goes to the log only.
- Operator mute (ADR-081 §2): an unlinked episode of a kind muted at this
  greenhouse gets no row and no link (so nothing is enqueued for an LLM
  explanation). An episode linked before the mute is not rewritten; its row
  keeps following the episode's end until it runs out.
- Never commits; the caller owns the transaction (``run_site_detectors``
  calls this inside its SAVEPOINT).
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from collections.abc import Collection
from typing import Any, Optional

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.anomaly_episode_writer import (
    _EPISODE_CONFLICT_COLS,
    _naive_utc,
    _synthetic_source_for_window,
)
from src.api.services.site_detector_mutes import muted_detector_ids
from src.db.models import AnomalyEpisodeRecord, SiteDetectorEpisode
from src.db.upsert import bulk_upsert_rows

logger = logging.getLogger(__name__)

_STUCK_TOLERANT = "stuck_tolerant"
_EXACT_STUCK = "stuck_fault"
_SEVERITY = "unclassified"
_PATH_BY_TRIGGER = {"upload": "upload", "timer": "live"}
# The columns an extending episode changes on its linked row.
_EXTEND_COLS: tuple[str, ...] = ("end_ts", "duration_seconds", "is_ongoing")


def _utc(ts: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


# Site-detector kinds whose alert row names its own kind as the fault type
# (ADR-101 §11.10): the grower reads the kind, not ``unknown``.
_SELF_NAMED_FAULT_TYPES: frozenset[str] = frozenset({"setpoint_not_reached", "pinned_at_limit"})


def fault_type_for(detector_id: str) -> str:
    """The ``fault_type`` of a site detector's alert row (ADR-030 §9.3, ADR-101 §11.10).

    ``stuck_fault`` for ``stuck_tolerant``; the id itself for
    ``setpoint_not_reached`` and ``pinned_at_limit``; ``unknown`` for every
    other id, including one never seen before.
    """
    if detector_id == _STUCK_TOLERANT:
        return _EXACT_STUCK
    if detector_id in _SELF_NAMED_FAULT_TYPES:
        return detector_id
    return "unknown"


def _channel_of(ep: SiteDetectorEpisode) -> str:
    if ep.channel:
        return str(ep.channel)
    channels = list(ep.channels or ())
    return str(channels[0]) if channels else str(ep.binding_key)


def _span(ep: SiteDetectorEpisode) -> tuple[dt.datetime, dt.datetime, dt.datetime, int]:
    """``(onset, end, detected, duration_seconds)``; an open end reads as the latest known time."""
    onset = _utc(ep.onset_ts)
    detected = _utc(ep.detected_ts) or onset
    end = _utc(ep.end_ts) or max(onset, detected)
    end = max(end, onset)
    return onset, end, detected, int(round((end - onset).total_seconds()))


async def _exact_stuck_spans(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, channels: set[str]
) -> dict[str, list[tuple[dt.datetime, dt.datetime]]]:
    """``stuck_fault`` row spans per channel (one statement; none without channels)."""
    if not channels:
        return {}
    rows = (
        await db.execute(
            select(
                AnomalyEpisodeRecord.channel,
                AnomalyEpisodeRecord.onset_ts,
                AnomalyEpisodeRecord.end_ts,
            ).where(
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                AnomalyEpisodeRecord.detector == _EXACT_STUCK,
                AnomalyEpisodeRecord.channel.in_(channels),
            )
        )
    ).all()
    out: dict[str, list[tuple[dt.datetime, dt.datetime]]] = {}
    for channel, onset, end in rows:
        out.setdefault(channel, []).append((_utc(onset), _utc(end)))
    return out


def _covered(
    spans: list[tuple[dt.datetime, dt.datetime]], onset: dt.datetime, end: dt.datetime
) -> bool:
    return any(s_onset <= end and s_end >= onset for s_onset, s_end in spans)


async def _extend_linked(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, linked: list[SiteDetectorEpisode]
) -> None:
    """Copy end, duration and ongoing to each linked row of the same detector, when changed."""
    if not linked:
        return
    ids = {ep.anomaly_episode_id for ep in linked}
    current = {
        r.id: r
        for r in (
            await db.execute(
                select(
                    AnomalyEpisodeRecord.id,
                    AnomalyEpisodeRecord.detector,
                    AnomalyEpisodeRecord.end_ts,
                    AnomalyEpisodeRecord.duration_seconds,
                    AnomalyEpisodeRecord.is_ongoing,
                ).where(
                    AnomalyEpisodeRecord.tenant_id == tenant_id,
                    AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                    AnomalyEpisodeRecord.id.in_(ids),
                )
            )
        ).all()
    }
    for ep in linked:
        row = current.get(ep.anomaly_episode_id)
        if row is None or row.detector != ep.detector_id:
            continue
        _onset, end, _detected, duration = _span(ep)
        is_ongoing = bool(ep.is_ongoing)
        if (
            _utc(row.end_ts) == end
            and row.duration_seconds == duration
            and bool(row.is_ongoing) == is_ongoing
        ):
            continue
        await db.execute(
            update(AnomalyEpisodeRecord)
            .where(
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                AnomalyEpisodeRecord.id == row.id,
                AnomalyEpisodeRecord.detector == ep.detector_id,
            )
            .values(end_ts=end, duration_seconds=duration, is_ongoing=is_ongoing)
            .execution_options(synchronize_session=False)
        )


async def _ids_at_keys(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    keys: set[tuple[str, str, dt.datetime]],
) -> dict[tuple[str, str, dt.datetime], str]:
    """Row id at each ``(channel, detector, onset_ts)`` key (one statement)."""
    wanted = {(c, d, _naive_utc(o)) for c, d, o in keys}
    stmt = select(
        AnomalyEpisodeRecord.id,
        AnomalyEpisodeRecord.channel,
        AnomalyEpisodeRecord.detector,
        AnomalyEpisodeRecord.onset_ts,
    ).where(
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
        AnomalyEpisodeRecord.channel.in_({k[0] for k in keys}),
        AnomalyEpisodeRecord.detector.in_({k[1] for k in keys}),
        AnomalyEpisodeRecord.onset_ts.in_({k[2] for k in keys}),
    )
    out: dict[tuple[str, str, dt.datetime], str] = {}
    for rid, channel, detector, onset in (await db.execute(stmt)).all():
        key = (channel, detector, _naive_utc(onset))
        if key in wanted:
            out[key] = rid
    return out


async def write_alert_rows(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    trigger: str,
    muted: Collection[str] | None = None,
) -> list[str]:
    """Write and link the ``anomaly_episodes`` rows of the scope's alert-mode episodes.

    Returns the ids of the ``anomaly_episodes`` rows this call inserted (an
    episode whose key already had a row is linked to it, its id not
    returned). ``trigger`` is ``'upload'`` or ``'timer'``. ``muted`` is the
    caller's snapshot of the kinds muted at this greenhouse; ``None`` reads
    it here. Unlinked episodes of a muted kind are skipped.
    """
    path = _PATH_BY_TRIGGER.get(trigger)
    if path is None:
        raise ValueError(f"unknown trigger {trigger!r}; expected one of {sorted(_PATH_BY_TRIGGER)}")

    episodes = list(
        (
            await db.execute(
                select(SiteDetectorEpisode)
                .where(
                    SiteDetectorEpisode.tenant_id == tenant_id,
                    SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                    SiteDetectorEpisode.mode == "alert",
                )
                .order_by(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    if not episodes:
        return []

    linked = [ep for ep in episodes if ep.anomaly_episode_id is not None]
    await _extend_linked(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, linked=linked)

    unlinked = [ep for ep in episodes if ep.anomaly_episode_id is None]
    if not unlinked:
        return []
    if muted is None:
        muted = await muted_detector_ids(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    unlinked = [ep for ep in unlinked if ep.detector_id not in muted]
    if not unlinked:
        return []

    stuck_spans = await _exact_stuck_spans(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        channels={_channel_of(ep) for ep in unlinked if ep.detector_id == _STUCK_TOLERANT},
    )

    rows: list[dict[str, Any]] = []
    key_of_episode: list[tuple[SiteDetectorEpisode, tuple[str, str, dt.datetime]]] = []
    seen_keys: set[tuple[str, str, dt.datetime]] = set()
    for ep in unlinked:
        channel = _channel_of(ep)
        onset, end, detected, duration = _span(ep)
        if ep.detector_id == _STUCK_TOLERANT and _covered(stuck_spans.get(channel, []), onset, end):
            logger.info(
                "site detector alert row not written: %s",
                {
                    "tenant_id": tenant_id,
                    "greenhouse_id": greenhouse_id,
                    "site_detector_episode_id": ep.id,
                    "detector": ep.detector_id,
                    "channel": channel,
                    "onset_ts": onset.isoformat(),
                    "covered_by": _EXACT_STUCK,
                },
            )
            continue
        key = (channel, ep.detector_id, onset)
        key_of_episode.append((ep, key))
        if key in seen_keys:
            # Two bindings of one kind with the same channel and onset share
            # one row: one ON CONFLICT statement may not touch a row twice.
            continue
        seen_keys.add(key)
        source = await _synthetic_source_for_window(
            db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, start_dt=onset, end_dt=end
        )
        rows.append(
            {
                "id": str(uuid.uuid4()),
                "tenant_id": tenant_id,
                "greenhouse_id": greenhouse_id,
                "channel": channel,
                "detector": ep.detector_id,
                "channels": [str(c) for c in (ep.channels or [channel])],
                "detectors": [ep.detector_id],
                "fault_type": fault_type_for(ep.detector_id),
                "onset_ts": onset,
                "end_ts": end,
                "detected_ts": detected,
                "release_ts": None,
                "duration_seconds": duration,
                "severity": _SEVERITY,
                "peak_score": None,
                "is_ongoing": bool(ep.is_ongoing),
                "path": path,
                "source": source,
            }
        )

    if not rows:
        return []

    new_ids = {r["id"] for r in rows}
    await bulk_upsert_rows(
        db,
        AnomalyEpisodeRecord,
        rows,
        update_cols=_EXTEND_COLS,
        conflict_cols=_EPISODE_CONFLICT_COLS,
    )
    ids = await _ids_at_keys(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        keys={key for _ep, key in key_of_episode},
    )

    inserted: list[str] = []
    for ep, (channel, detector, onset) in key_of_episode:
        rid = ids.get((channel, detector, _naive_utc(onset)))
        if rid is None:
            continue
        await db.execute(
            update(SiteDetectorEpisode)
            .where(
                SiteDetectorEpisode.tenant_id == tenant_id,
                SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                SiteDetectorEpisode.id == ep.id,
            )
            .values(anomaly_episode_id=rid)
            .execution_options(synchronize_session=False)
        )
        if rid in new_ids and rid not in inserted:
            inserted.append(rid)
    return inserted


async def linked_alert_episode_ids(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
) -> list[str]:
    """Ids of the ``anomaly_episodes`` rows linked from alert-mode episodes overlapping a span.

    Per ADR-056 D8 an upload offers F1 every linked site alert of the scope
    whose ``site_detector_episodes`` row overlaps ``[span_start, span_end]``
    (onset at or before ``span_end``; ongoing, open-ended or ending at or after
    ``span_start``), not only the rows ``write_alert_rows`` inserted, so an
    alert cut by a cap, written with ``LLM_ENABLED`` off or whose explanation
    ended ``failed`` reaches the re-queue on a re-upload. Shadow rows and
    unlinked rows are never returned. Ordered by onset then row id, each id
    once at its first position. The select runs in a SAVEPOINT; any error is
    logged at WARNING and yields ``[]`` (never raises, never rolls the
    caller's session back).
    """
    start = _utc(span_start)
    end = _utc(span_end)
    try:
        async with db.begin_nested():
            rows = (
                await db.execute(
                    select(SiteDetectorEpisode.anomaly_episode_id)
                    .where(
                        SiteDetectorEpisode.tenant_id == tenant_id,
                        SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                        SiteDetectorEpisode.mode == "alert",
                        SiteDetectorEpisode.anomaly_episode_id.is_not(None),
                        SiteDetectorEpisode.onset_ts <= end,
                        or_(
                            SiteDetectorEpisode.is_ongoing.is_(True),
                            SiteDetectorEpisode.end_ts.is_(None),
                            SiteDetectorEpisode.end_ts >= start,
                        ),
                    )
                    .order_by(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.id)
                )
            ).all()
    except Exception:
        logger.warning(
            "Linked site alert lookup failed for tenant=%s greenhouse=%s",
            tenant_id,
            greenhouse_id,
            exc_info=True,
        )
        return []
    return list(dict.fromkeys(str(r[0]) for r in rows))


__all__ = ["fault_type_for", "linked_alert_episode_ids", "write_alert_rows"]
