"""Operator Feedback review queue and episode verdicts (ADR-040 section 2).

The queue is the union of two disjoint sources (ADR-040 section 2.4):

- open ``Incident`` rows (``resolved IS FALSE``), the filter of
  ``IncidentMemory.list_open_incidents``;
- open upload ``anomaly_episodes`` rows: ``path = 'upload'``, not synthetic,
  and no ``episode_verdicts`` row (ADR-040 section 2.2).

Any verdict row closes the item, ``unclear`` included: it is the operator's
answer, so the queue filter does not look at the value (ADR-076 D3).

``fetch_review_queue`` runs at most four statements whatever the number of
items (two lists, two counts; ADR-040 section 2.8). ``record_episode_verdict``
stores the label and does nothing else (ADR-040 section 2.6): no learner, no
``Incident`` write.

Every query filters ``tenant_id``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from src.api.schemas.review_queue import EpisodeVerdictRequest, ReviewQueueItem
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation, EpisodeVerdict, Incident

QUEUE_PATH = "upload"
VERDICT_CONFIRMED = "confirmed_anomaly"
VERDICT_FALSE_POSITIVE = "false_positive"
VERDICT_UNCLEAR = "unclear"

_KIND_ORDER = {"episode": 0, "incident": 1}


class EpisodeNotFoundError(LookupError):
    """The tenant has no ``anomaly_episodes`` row with this id."""


class EpisodeNotReviewableError(ValueError):
    """The row exists but is not one the review queue lists (ADR-040 section 2.2)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _as_utc(value: dt.datetime) -> dt.datetime:
    """Naive datetimes (SQLite) are read as UTC; aware ones are converted to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _is_synthetic(source: Optional[str]) -> bool:
    return source is not None and source.startswith(SYNTHETIC_SOURCE_PREFIX)


def _incident_filters(tenant_id: str, greenhouse_id: Optional[str]) -> list[Any]:
    filters: list[Any] = [Incident.tenant_id == tenant_id, Incident.resolved.is_(False)]
    if greenhouse_id:
        filters.append(Incident.greenhouse_id == greenhouse_id)
    return filters


def _episode_filters(tenant_id: str, greenhouse_id: Optional[str]) -> list[Any]:
    has_verdict = exists().where(
        EpisodeVerdict.episode_id == AnomalyEpisodeRecord.id,
        EpisodeVerdict.tenant_id == AnomalyEpisodeRecord.tenant_id,
    )
    filters: list[Any] = [
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.path == QUEUE_PATH,
        or_(
            AnomalyEpisodeRecord.source.is_(None),
            ~AnomalyEpisodeRecord.source.like(f"{SYNTHETIC_SOURCE_PREFIX}%"),
        ),
        ~has_verdict,
    ]
    if greenhouse_id:
        filters.append(AnomalyEpisodeRecord.greenhouse_id == greenhouse_id)
    return filters


async def fetch_review_queue(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: Optional[str],
    limit: int,
) -> tuple[list[ReviewQueueItem], int]:
    """Return (newest-first open items capped at ``limit``, uncapped open count)."""
    incident_filters = _incident_filters(tenant_id, greenhouse_id)
    episode_filters = _episode_filters(tenant_id, greenhouse_id)

    incident_stmt = (
        select(Incident)
        .where(*incident_filters)
        .options(defer(Incident.sequence), defer(Incident.embedding))
        .order_by(Incident.detected_at.desc(), Incident.id)
        .limit(limit)
    )
    incidents = (await db.execute(incident_stmt)).scalars().all()

    episode_stmt = (
        select(
            AnomalyEpisodeRecord,
            EpisodeExplanation.status,
            EpisodeExplanation.likely_cause_label,
            EpisodeExplanation.confidence,
        )
        .outerjoin(
            EpisodeExplanation,
            and_(
                EpisodeExplanation.episode_id == AnomalyEpisodeRecord.id,
                EpisodeExplanation.tenant_id == AnomalyEpisodeRecord.tenant_id,
            ),
        )
        .where(*episode_filters)
        .order_by(AnomalyEpisodeRecord.onset_ts.desc(), AnomalyEpisodeRecord.id)
        .limit(limit)
    )
    episode_rows = (await db.execute(episode_stmt)).all()

    incident_count = (
        await db.execute(select(func.count(Incident.id)).where(*incident_filters))
    ).scalar_one()
    episode_count = (
        await db.execute(
            select(func.count(AnomalyEpisodeRecord.id)).where(*episode_filters)
        )
    ).scalar_one()

    items: list[ReviewQueueItem] = [
        ReviewQueueItem(
            kind="incident",
            id=str(inc.id),
            tenant_id=inc.tenant_id,
            greenhouse_id=inc.greenhouse_id,
            detected_at=_as_utc(inc.detected_at),
            anomaly_score=inc.anomaly_score,
            fault_type=inc.fault_type,
            root_cause=inc.root_cause,
            root_cause_details=inc.root_cause_details,
        )
        for inc in incidents
    ]
    for record, expl_status, cause_label, expl_confidence in episode_rows:
        items.append(
            ReviewQueueItem(
                kind="episode",
                id=record.id,
                tenant_id=record.tenant_id,
                greenhouse_id=record.greenhouse_id,
                detected_at=_as_utc(record.onset_ts),
                end_ts=_as_utc(record.end_ts) if record.end_ts is not None else None,
                anomaly_score=record.peak_score,
                fault_type=record.fault_type,
                channel=record.channel,
                detector=record.detector,
                severity=record.severity,
                is_ongoing=record.is_ongoing,
                explanation_status=expl_status,
                likely_cause_label=cause_label,
                explanation_confidence=expl_confidence,
            )
        )

    # Newest first; ties by kind then id. Two stable sorts: ascending tiebreak,
    # then descending time.
    items.sort(key=lambda item: (_KIND_ORDER[item.kind], item.id))
    items.sort(key=lambda item: item.detected_at, reverse=True)
    return items[:limit], int(incident_count) + int(episode_count)


async def _load_episode(db: AsyncSession, *, tenant_id: str, episode_id: str) -> AnomalyEpisodeRecord:
    stmt = select(AnomalyEpisodeRecord).where(
        AnomalyEpisodeRecord.id == episode_id,
        AnomalyEpisodeRecord.tenant_id == tenant_id,
    )
    record = (await db.execute(stmt)).scalar_one_or_none()
    if record is None:
        raise EpisodeNotFoundError(episode_id)
    if record.path != QUEUE_PATH:
        raise EpisodeNotReviewableError(
            f"Episode path is '{record.path}', not '{QUEUE_PATH}': drift-watch episodes are "
            "labelled through POST /api/drift-watch/feedback, live episodes through their incident"
        )
    if _is_synthetic(record.source):
        raise EpisodeNotReviewableError(
            "Episode is synthetic (inject-test) and is not operator work"
        )
    return record


async def _upsert_verdict(
    db: AsyncSession, record: AnomalyEpisodeRecord, request: EpisodeVerdictRequest
) -> EpisodeVerdict:
    if request.verdict is not None:
        verdict = request.verdict
    else:
        verdict = VERDICT_CONFIRMED if request.is_true_anomaly else VERDICT_FALSE_POSITIVE
    now = dt.datetime.now(dt.timezone.utc)
    existing = (
        await db.execute(
            select(EpisodeVerdict).where(
                EpisodeVerdict.episode_id == record.id,
                EpisodeVerdict.tenant_id == record.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        row = EpisodeVerdict(
            episode_id=record.id,
            tenant_id=record.tenant_id,
            greenhouse_id=record.greenhouse_id,
            verdict=verdict,
            operator_id=request.operator_id,
            operator_confidence=request.operator_confidence,
            pattern_type_observed=request.pattern_type_observed,
            actual_root_cause=request.actual_root_cause,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row = existing
        row.verdict = verdict
        row.operator_id = request.operator_id
        row.operator_confidence = request.operator_confidence
        row.pattern_type_observed = request.pattern_type_observed
        row.actual_root_cause = request.actual_root_cause
        row.updated_at = now
    await db.commit()
    return row


async def record_episode_verdict(db: AsyncSession, request: EpisodeVerdictRequest) -> EpisodeVerdict:
    """Insert or overwrite the verdict of one open upload episode row; commit.

    Raises ``EpisodeNotFoundError`` when the tenant has no such row (another
    tenant's id included) and ``EpisodeNotReviewableError`` when the row is not
    one the queue lists. Stores the label only (ADR-040 section 2.6).
    """
    record = await _load_episode(db, tenant_id=request.tenant_id, episode_id=request.episode_id)
    try:
        return await _upsert_verdict(db, record, request)
    except IntegrityError:
        # A concurrent first verdict on the same episode won the insert; retry
        # once as an overwrite.
        await db.rollback()
        record = await _load_episode(db, tenant_id=request.tenant_id, episode_id=request.episode_id)
        return await _upsert_verdict(db, record, request)
