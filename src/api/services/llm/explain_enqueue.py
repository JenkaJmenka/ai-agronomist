"""Enqueue F1 explanations: pending rows first, publish after commit (ADR-018 §7.3).

API-side only: this module inserts ``episode_explanations`` rows and publishes
``LlmExplainMessage``; the LLM call itself runs in the worker. It never raises
into its caller (an upload or the live sink).

Daily cap (ADR-031 §4): the cap counts provider calls, enforced atomically by
the consumer. Here it is only a filter: an episode gets a pending row only
while today's counted calls plus this tenant's pending rows stay below
``daily_calls_per_tenant``; the per-upload cap applies first.

Transactions (ADR-031 §1): the module runs on the caller's session but never
rolls it back. Each of its two DB phases (insert the pending rows; mark rows
whose publish failed) runs in its own SAVEPOINT (a nested transaction) and is then
committed by this module. An error rolls back only that phase's savepoint and
is logged at WARNING. The caller must commit its own pending work before the
call; the upload call sites do so explicitly. An optional ``db_guard`` is
entered around each DB phase, never around the publish loop (ADR-031 §8).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncContextManager, Callable, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.usage import calls_today
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation
from src.db.upsert import dialect_insert
from src.mq.publisher import publish_json
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE

logger = logging.getLogger(__name__)


class _NoGuard:
    """Stand-in for ``db_guard`` when the caller passes none."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: object) -> None:
        return None


async def enqueue_explanations(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    episode_ids: list[str],
    reason: Literal["upload", "live"],
    db_guard: Callable[[], AsyncContextManager[Any]] | None = None,
) -> None:
    """Insert pending rows for ``episode_ids`` (priority order) and publish one message each.

    Settings are read first: when the feature is disabled, ``episode_ids`` is
    empty, or an ``LLM_*`` value is malformed (logged), it returns without
    touching ``db``. Otherwise the pending rows are inserted in a SAVEPOINT and
    committed by this function, then one message per inserted row is
    published within one time budget for the whole loop
    (``publish_timeout_seconds``; ids reached after it ran out are not
    published); rows whose publish failed or was skipped are marked ``failed`` /
    ``publish_failed`` in a second SAVEPOINT, again committed here. The
    caller's session is never rolled back: a failure rolls back only the
    phase's own savepoint and is logged at WARNING. Never raises.

    ``db_guard``, when given, is a factory of an async context manager entered
    around each DB phase (savepoint plus commit); it is not held while
    ``publish_json`` is awaited.
    """
    try:
        settings = LlmSettings.from_env()
    except Exception:
        logger.warning(
            "llm explain enqueue skipped for %s/%s: invalid LLM settings",
            tenant_id, greenhouse_id, exc_info=True,
        )
        return
    if not settings.enabled or not episode_ids:
        return
    guard = db_guard if db_guard is not None else _NoGuard

    try:
        async with guard():
            async with db.begin_nested():
                inserted = await _insert_pending(
                    db, settings, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                    episode_ids=episode_ids, reason=reason,
                )
            await db.commit()
    except Exception:
        logger.warning("llm explain enqueue failed for %s/%s", tenant_id, greenhouse_id, exc_info=True)
        return

    # One time budget for the whole publish loop of this call (ADR-031 §3):
    # publish_json has no timeout of its own and this runs inside the upload
    # request and on the live path.
    failed: list[str] = []
    skipped = 0
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.publish_timeout_seconds
    for episode_id in inserted:
        remaining = deadline - loop.time()
        if remaining <= 0:
            skipped += 1
            failed.append(episode_id)
            continue
        try:
            await asyncio.wait_for(
                publish_json(
                    LLM_EXPLAIN_QUEUE,
                    LlmExplainMessage(
                        episode_id=episode_id, tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id, reason=reason,
                    ),
                ),
                timeout=remaining,
            )
        except Exception:
            logger.warning("llm explain publish failed for episode %s", episode_id, exc_info=True)
            failed.append(episode_id)
    if skipped:
        logger.warning(
            "llm explain publish budget of %.1fs ran out for %s/%s: %d episodes not published",
            settings.publish_timeout_seconds, tenant_id, greenhouse_id, skipped,
        )
    if failed:
        try:
            async with guard():
                async with db.begin_nested():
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


async def _insert_pending(
    db: AsyncSession,
    settings: LlmSettings,
    *,
    tenant_id: str,
    greenhouse_id: str,
    episode_ids: list[str],
    reason: Literal["upload", "live"],
) -> list[str]:
    """Insert the pending rows; return the ids actually inserted, in order.

    Never commits: the caller (``enqueue_explanations``) runs it inside a
    SAVEPOINT and commits afterwards.
    """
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
    # This is a filter so that over-cap episodes get no row; the consumer
    # enforces the cap atomically (ADR-031 §4). Used = provider calls already
    # counted today plus this tenant's rows still waiting for their call.
    pending = (
        await db.execute(
            select(func.count()).select_from(EpisodeExplanation).where(
                EpisodeExplanation.tenant_id == tenant_id,
                EpisodeExplanation.status == "pending",
            )
        )
    ).scalar_one()
    used = await calls_today(db, tenant_id=tenant_id) + int(pending)
    ids = ids[: max(settings.daily_calls_per_tenant - used, 0)]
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
    return [i for i in ids if i in got]
