"""Enqueue F1 explanations: pending rows first, publish after commit (ADR-018 §7.3).

API-side only: this module inserts ``episode_explanations`` rows and publishes
``LlmExplainMessage``; the LLM call itself runs in the worker. It never raises
into its caller (an upload or the live sink).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.settings import LlmSettings
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation
from src.db.upsert import dialect_insert
from src.mq.publisher import publish_json
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE

logger = logging.getLogger(__name__)


async def enqueue_explanations(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    episode_ids: list[str],
    reason: Literal["upload", "live"],
) -> None:
    """Insert pending rows for ``episode_ids`` (priority order) and publish one message each."""
    try:
        settings = LlmSettings.from_env()
        if not settings.enabled or not episode_ids:
            return
        inserted = await _insert_pending(
            db, settings, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
            episode_ids=episode_ids, reason=reason,
        )
    except Exception:
        logger.warning("llm explain enqueue failed for %s/%s", tenant_id, greenhouse_id, exc_info=True)
        try:
            await db.rollback()
        except Exception:
            logger.warning("rollback after failed explain enqueue also failed", exc_info=True)
        return

    failed: list[str] = []
    for episode_id in inserted:
        try:
            await publish_json(
                LLM_EXPLAIN_QUEUE,
                LlmExplainMessage(
                    episode_id=episode_id, tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id, reason=reason,
                ),
            )
        except Exception:
            logger.warning("llm explain publish failed for episode %s", episode_id, exc_info=True)
            failed.append(episode_id)
    if failed:
        try:
            await db.execute(
                update(EpisodeExplanation)
                .where(
                    EpisodeExplanation.tenant_id == tenant_id,
                    EpisodeExplanation.episode_id.in_(failed),
                )
                .values(status="failed", error="publish_failed")
            )
            await db.commit()
        except Exception:
            logger.warning("could not mark %d explanation rows publish_failed", len(failed), exc_info=True)
            try:
                await db.rollback()
            except Exception:
                pass


async def _insert_pending(
    db: AsyncSession,
    settings: LlmSettings,
    *,
    tenant_id: str,
    greenhouse_id: str,
    episode_ids: list[str],
    reason: str,
) -> list[str]:
    """Insert and commit the pending rows; return the ids actually inserted, in order."""
    ids = list(dict.fromkeys(episode_ids))

    # Only this tenant's persisted episodes (also keeps the foreign key valid).
    existing_eps = set(
        (
            await db.execute(
                select(AnomalyEpisodeRecord.id).where(
                    AnomalyEpisodeRecord.tenant_id == tenant_id,
                    AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                    AnomalyEpisodeRecord.id.in_(ids),
                )
            )
        ).scalars()
    )
    ids = [i for i in ids if i in existing_eps]
    # An episode that already has a row takes no new row and no cap slot.
    has_row = set(
        (
            await db.execute(
                select(EpisodeExplanation.episode_id).where(
                    EpisodeExplanation.tenant_id == tenant_id,
                    EpisodeExplanation.episode_id.in_(ids),
                )
            )
        ).scalars()
    ) if ids else set()
    ids = [i for i in ids if i not in has_row]
    if not ids:
        return []

    if reason == "upload":
        ids = ids[: max(settings.explain_max_per_upload, 0)]
    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    used = (
        await db.execute(
            select(func.count()).select_from(EpisodeExplanation).where(
                EpisodeExplanation.tenant_id == tenant_id,
                EpisodeExplanation.created_at >= midnight,
            )
        )
    ).scalar_one()
    ids = ids[: max(settings.daily_calls_per_tenant - int(used), 0)]
    if not ids:
        return []

    stmt = (
        dialect_insert(db)(EpisodeExplanation)
        .values(
            [
                {"episode_id": i, "tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "status": "pending"}
                for i in ids
            ]
        )
        .on_conflict_do_nothing(index_elements=["episode_id"])
        .returning(EpisodeExplanation.episode_id)
    )
    got = set((await db.execute(stmt)).scalars())
    await db.commit()
    return [i for i in ids if i in got]
