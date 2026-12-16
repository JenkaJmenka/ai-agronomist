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

Re-queue (ADR-036 §2, ADR-037 §2): episode ids are stable across a re-upload,
so on ``reason="upload"`` an id whose row is ``failed`` is set back to
``pending`` (error cleared, ``created_at`` reset, the stored answer and evidence
hash kept) and published again. An id whose row is ``unknown`` is re-queued the
same way only when its evidence changed: the row has no stored evidence hash,
or the hash of a freshly built evidence pack (the consumer's computation)
differs from the stored one. That hash leaves the pack's ``repeats`` item out
(ADR-085 D4), so a new neighbouring episode alone never re-queues a
row. An unknown row with unchanged evidence is left alone and takes
no slot. The order is: ids without a row, then failed rows,
then changed unknown rows, all through the same per-upload and daily filters;
an unknown row is compared only while both filters still have a free slot, at
most ``_MAX_EVIDENCE_CHECKS`` times per call, each build in its own SAVEPOINT
(an error skips only that row). An ``explained`` or ``pending`` row, and on
``reason="live"`` any row, is left alone, and ``live`` builds no pack.

Every call that returns logs exactly one ``llm explain enqueue summary`` line
with the counts per filter and the outcome, at WARNING when the daily cap cut
ids (ADR-035 §2); ``requeued`` counts the rows set back to pending (ADR-036 §4),
split into ``requeued_failed`` and ``requeued_unknown_changed``, followed by
``skipped_unknown_unchanged`` and ``unknown_unchecked`` (ADR-037 §3).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, AsyncContextManager, Callable, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import evidence_hash
from src.api.services.llm.usage import calls_today
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation
from src.db.upsert import dialect_insert
from src.mq.publisher import publish_json
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE

logger = logging.getLogger(__name__)


_SUMMARY_FORMAT = (
    "llm explain enqueue summary tenant=%s greenhouse=%s reason=%s outcome=%s enabled=%s "
    "offered=%s unknown_episode=%s had_row=%s cut_upload_cap=%s cut_daily_cap=%s "
    "calls_today=%s pending=%s daily_cap=%s inserted=%s published=%s publish_failed=%s "
    "requeued=%s requeued_failed=%s requeued_unknown_changed=%s skipped_unknown_unchanged=%s unknown_unchecked=%s"
)

# Row statuses an upload enqueue may set back to pending: failed always, unknown
# only when its evidence changed (ADR-036 §2, ADR-037 §2).
_REQUEUE_STATUSES = ("failed", "unknown")

# Most evidence packs one upload enqueue builds to compare unknown rows (ADR-037 §2).
_MAX_EVIDENCE_CHECKS = 60


@dataclass
class _EnqueueStats:
    """Counts per filter, filled by ``_insert_pending`` as it goes (``None`` = not computed)."""

    unknown_episode: int | None = None
    had_row: int | None = None
    cut_upload_cap: int | None = None
    cut_daily_cap: int | None = None
    calls_today: int | None = None
    pending: int | None = None
    requeued: int = 0  # rows the re-queue UPDATE changed (ADR-036 §4)
    # ADR-037 §3: requeued split by the status read before the UPDATE ...
    requeued_failed: int = 0
    requeued_unknown_changed: int = 0
    # ... unknown rows whose evidence was unchanged, and unknown rows not compared
    # (check bound reached or the build failed).
    skipped_unknown_unchanged: int = 0
    unknown_unchecked: int = 0


def _log_summary(
    *,
    tenant_id: str,
    greenhouse_id: str,
    reason: str,
    outcome: str | None,
    settings: LlmSettings | None,
    episode_ids: list[str],
    stats: _EnqueueStats | None,
    inserted: int = 0,
    publish_failed: int = 0,
    requeued: int = 0,
) -> None:
    """Emit the one summary record of a call (ADR-035 §2); never raises.

    ``outcome`` is ``None`` when it follows from the counts. Carries no episode
    id, no settings value other than ``daily_calls_per_tenant`` and no exception.
    """
    try:
        def v(x: int | None) -> object:
            return "-" if x is None else x

        st = stats if stats is not None else _EnqueueStats()
        if outcome is None:
            if inserted + requeued > 0:
                outcome = "enqueued"
            elif (st.cut_daily_cap or 0) > 0:
                outcome = "daily_cap"
            elif (st.cut_upload_cap or 0) > 0:
                outcome = "upload_cap"
            else:
                outcome = "nothing_new"
        # ADR-037 §3 counts; 0 on an error path, where nothing was re-queued, so
        # requeued_failed + requeued_unknown_changed always equals requeued.
        new_counts = (
            (0, 0, 0, 0) if outcome in ("settings_invalid", "insert_failed") else (
                st.requeued_failed, st.requeued_unknown_changed,
                st.skipped_unknown_unchanged, st.unknown_unchecked,
            )
        )
        # The error paths already logged their WARNING; their summary is INFO.
        level = (
            logging.WARNING
            if outcome not in ("settings_invalid", "insert_failed")
            and st.cut_daily_cap is not None and st.cut_daily_cap > 0
            else logging.INFO
        )
        logger.log(
            level, _SUMMARY_FORMAT,
            tenant_id, greenhouse_id, reason, outcome,
            "-" if settings is None else ("true" if settings.enabled else "false"),
            len(dict.fromkeys(episode_ids or ())),
            v(st.unknown_episode), v(st.had_row), v(st.cut_upload_cap), v(st.cut_daily_cap),
            v(st.calls_today), v(st.pending),
            "-" if settings is None else settings.daily_calls_per_tenant,
            inserted, inserted + requeued - publish_failed, publish_failed, requeued,
            *new_counts,
        )
    except Exception:  # the summary must never break the call
        pass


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
    touching ``db``. Otherwise the pending rows are inserted, and on
    ``reason="upload"`` the ``failed`` rows of offered ids, and their
    ``unknown`` rows whose evidence changed, are set back to ``pending``
    (ADR-036 §2, ADR-037 §2), in a SAVEPOINT committed by this function;
    then one message per inserted or re-queued row is published within one time budget for the whole loop
    (``publish_timeout_seconds``; ids reached after it ran out are not
    published); rows whose publish failed or was skipped are marked ``failed`` /
    ``publish_failed`` in a second SAVEPOINT, again committed here. The
    caller's session is never rolled back: a failure rolls back only the
    phase's own savepoint and is logged at WARNING. Never raises.

    ``db_guard``, when given, is a factory of an async context manager entered
    around each DB phase (savepoint plus commit); it is not held while
    ``publish_json`` is awaited.

    Every return is preceded by exactly one ``llm explain enqueue summary`` log
    record with the counts per filter and the outcome (ADR-035 §2).
    """
    try:
        settings = LlmSettings.from_env()
    except Exception:
        logger.warning(
            "llm explain enqueue skipped for %s/%s: invalid LLM settings",
            tenant_id, greenhouse_id, exc_info=True,
        )
        _log_summary(
            tenant_id=tenant_id, greenhouse_id=greenhouse_id, reason=reason,
            outcome="settings_invalid", settings=None, episode_ids=episode_ids, stats=None,
        )
        return
    if not settings.enabled or not episode_ids:
        _log_summary(
            tenant_id=tenant_id, greenhouse_id=greenhouse_id, reason=reason,
            outcome="disabled" if not settings.enabled else "no_episodes",
            settings=settings, episode_ids=episode_ids, stats=None,
        )
        return
    guard = db_guard if db_guard is not None else _NoGuard
    stats = _EnqueueStats()

    try:
        async with guard():
            async with db.begin_nested():
                inserted = await _insert_pending(
                    db, settings, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                    episode_ids=episode_ids, reason=reason, stats=stats,
                )
            await db.commit()
    except Exception:
        logger.warning("llm explain enqueue failed for %s/%s", tenant_id, greenhouse_id, exc_info=True)
        _log_summary(
            tenant_id=tenant_id, greenhouse_id=greenhouse_id, reason=reason,
            outcome="insert_failed", settings=settings, episode_ids=episode_ids, stats=stats,
        )
        return

    # ``inserted`` holds the new ids, then the re-queued ids (ADR-036 §2): both
    # are published, and marked publish_failed, alike.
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
    _log_summary(
        tenant_id=tenant_id, greenhouse_id=greenhouse_id, reason=reason,
        outcome=None, settings=settings, episode_ids=episode_ids, stats=stats,
        inserted=len(inserted) - stats.requeued, publish_failed=len(failed),
        requeued=stats.requeued,
    )


async def _insert_pending(
    db: AsyncSession,
    settings: LlmSettings,
    *,
    tenant_id: str,
    greenhouse_id: str,
    episode_ids: list[str],
    reason: Literal["upload", "live"],
    stats: _EnqueueStats | None = None,
) -> list[str]:
    """Insert the pending rows and re-queue rows; return the ids to publish.

    The returned list is the ids actually inserted, in offered order, then the
    failed ids the re-queue UPDATE changed, then the changed unknown ids it
    changed (``reason="upload"`` only, ADR-036 §2, ADR-037 §2), each in offered
    order. Never commits: the caller (``enqueue_explanations``) runs it inside a
    SAVEPOINT and commits afterwards. ``stats``, when given, receives the count
    each filter dropped as it is computed (for the summary line, ADR-035 §2,
    ADR-037 §3).
    """
    st = stats if stats is not None else _EnqueueStats()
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
    before = len(ids)
    ids = [i for i in ids if i in existing_eps]
    st.unknown_episode = before - len(ids)
    # An episode that already has a row takes no new row and no cap slot,
    # except on an upload whose row is failed (a re-queue candidate after the
    # ids without a row) or unknown (a candidate after the failed ones, kept
    # only when its evidence changed) (ADR-036 §2, ADR-037 §2).
    existing_rows = {
        eid: (status, stored_hash)
        for eid, status, stored_hash in (
            await db.execute(
                select(
                    EpisodeExplanation.episode_id,
                    EpisodeExplanation.status,
                    EpisodeExplanation.evidence_hash,
                ).where(
                    EpisodeExplanation.tenant_id == tenant_id,
                    EpisodeExplanation.episode_id.in_(ids),
                )
            )
        ).all()
    } if ids else {}
    new_ids = [i for i in ids if i not in existing_rows]
    if reason == "upload":
        failed_ids = [i for i in ids if i in existing_rows and existing_rows[i][0] == "failed"]
        unknown_ids = [i for i in ids if i in existing_rows and existing_rows[i][0] == "unknown"]
    else:
        failed_ids, unknown_ids = [], []
    st.had_row = len(ids) - len(new_ids) - len(failed_ids) - len(unknown_ids)
    if not (new_ids or failed_ids or unknown_ids):
        return []

    # This is a filter so that over-cap episodes get no row; the consumer
    # enforces the cap atomically (ADR-031 §4). Used = provider calls already
    # counted today plus this tenant's rows still waiting for their call.
    # Read once, before any evidence comparison and any write (ADR-037 §2).
    pending = (
        await db.execute(
            select(func.count()).select_from(EpisodeExplanation).where(
                EpisodeExplanation.tenant_id == tenant_id,
                EpisodeExplanation.status == "pending",
            )
        )
    ).scalar_one()
    st.pending = int(pending)
    counted = await calls_today(db, tenant_id=tenant_id)
    st.calls_today = counted
    used = counted + int(pending)
    daily_slots = max(settings.daily_calls_per_tenant - used, 0)

    # Firm candidates (no row, then failed) take the slots first, in that order.
    firm = new_ids + failed_ids
    upload_slots = max(settings.explain_max_per_upload, 0) if reason == "upload" else len(firm)
    after_upload = firm[:upload_slots]
    kept = after_upload[:daily_slots]
    st.cut_upload_cap = len(firm) - len(after_upload)
    st.cut_daily_cap = len(after_upload) - len(kept)

    # Unknown rows (upload only): compared, lazily, only while both filters have
    # a free slot; an unchanged one is skipped and takes no slot (ADR-037 §2).
    unknown_kept: list[str] = []
    builds = 0
    for eid in unknown_ids:
        taken = len(kept) + len(unknown_kept)
        if taken >= upload_slots:
            st.cut_upload_cap += 1
            continue
        if taken >= daily_slots:
            st.cut_daily_cap += 1
            continue
        stored_hash = existing_rows[eid][1]
        if stored_hash is None:
            unknown_kept.append(eid)  # no stored answer hash: treated as changed
            continue
        if builds >= _MAX_EVIDENCE_CHECKS:
            st.unknown_unchecked += 1
            continue
        builds += 1
        try:
            # The consumer's own computation (src/workers/llm_explain_consumer.py).
            async with db.begin_nested():
                pack = await build_f1_evidence(
                    db, episode_id=eid, tenant_id=tenant_id, greenhouse_id=greenhouse_id
                )
                current_hash = evidence_hash(pack.hash_json())
        except Exception:
            logger.warning(
                "llm explain evidence check failed for episode %s; not re-queued", eid, exc_info=True
            )
            st.unknown_unchecked += 1
            continue
        if current_hash == stored_hash:
            st.skipped_unknown_unchanged += 1
        else:
            unknown_kept.append(eid)

    kept_set = set(kept)
    new_kept = [i for i in new_ids if i in kept_set]
    failed_kept = [i for i in failed_ids if i in kept_set]
    requeue_kept = failed_kept + unknown_kept
    if not (new_kept or requeue_kept):
        return []

    inserted: list[str] = []
    if new_kept:
        stmt = (
            dialect_insert(db)(EpisodeExplanation)
            .values(
                [
                    {"episode_id": i, "tenant_id": tenant_id, "greenhouse_id": greenhouse_id, "status": "pending"}
                    for i in new_kept
                ]
            )
            .on_conflict_do_nothing(index_elements=["episode_id"])
            .returning(EpisodeExplanation.episode_id)
        )
        got = set((await db.execute(stmt)).scalars())
        inserted = [i for i in new_kept if i in got]
    requeued: list[str] = []
    if requeue_kept:
        # The status condition skips a row another transaction changed since the
        # read above; only the ids RETURNING reports are published and counted.
        changed = set(
            (
                await db.execute(
                    update(EpisodeExplanation)
                    .where(
                        EpisodeExplanation.tenant_id == tenant_id,
                        EpisodeExplanation.episode_id.in_(requeue_kept),
                        EpisodeExplanation.status.in_(_REQUEUE_STATUSES),
                    )
                    .values(status="pending", error=None, created_at=func.now())
                    .returning(EpisodeExplanation.episode_id)
                )
            ).scalars()
        )
        requeued = [i for i in requeue_kept if i in changed]
    st.requeued = len(requeued)
    st.requeued_failed = sum(1 for i in failed_kept if i in changed) if requeue_kept else 0
    st.requeued_unknown_changed = st.requeued - st.requeued_failed
    return inserted + requeued
