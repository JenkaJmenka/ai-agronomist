"""Read access to ``episode_explanations`` (ADR-018 §7.2). Every query filters ``tenant_id``."""

from __future__ import annotations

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

