"""Read access to ``episode_explanations`` (ADR-018 §7.2). Every query filters ``tenant_id``."""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import EpisodeExplanation


async def get_explanation(
    db: AsyncSession, tenant_id: str, greenhouse_id: str, episode_id: str
) -> EpisodeExplanation | None:
    """The explanation row for one persisted episode, or ``None``."""
    stmt = select(EpisodeExplanation).where(
        EpisodeExplanation.tenant_id == tenant_id,
        EpisodeExplanation.greenhouse_id == greenhouse_id,
        EpisodeExplanation.episode_id == episode_id,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_explanation_summaries(
    db: AsyncSession, tenant_id: str, greenhouse_id: str, episode_ids: Iterable[str]
) -> dict[str, tuple[str, str | None, str | None]]:
    """Batch lookup for the episode list.

    Returns ``{episode_id: (status, likely_cause_label, confidence)}``. Episodes
    without an explanation row are absent.
    """
    ids = sorted(set(episode_ids))
    if not ids:
        return {}
    stmt = select(
        EpisodeExplanation.episode_id,
        EpisodeExplanation.status,
        EpisodeExplanation.likely_cause_label,
        EpisodeExplanation.confidence,
    ).where(
        EpisodeExplanation.tenant_id == tenant_id,
        EpisodeExplanation.greenhouse_id == greenhouse_id,
        EpisodeExplanation.episode_id.in_(ids),
    )
    return {
        row.episode_id: (row.status, row.likely_cause_label, row.confidence)
        for row in (await db.execute(stmt)).all()
    }
