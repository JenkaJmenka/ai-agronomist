"""F2 channel-mapping runs and proposal decisions, API side (ADR-041 §5.1, §5.6, §6).

No LLM call runs here (ADR-018 §7.3, §9.2): ``create_run`` inserts a pending
run and commits, ``publish_run`` then publishes one ``LlmMapMessage`` to F2's own
queue within ``LLM_PUBLISH_TIMEOUT_SECONDS``; the worker makes the call.

``decide_proposal`` confirms through the P3 write path
(``declare_site_channel(..., source='f2_proposal')``, ADR-041 §3.2) and never
applies a proposal by itself. Every query filters ``tenant_id`` and
``greenhouse_id``.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
import weakref
from collections.abc import Sequence
from typing import Any, Optional

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer

from src.api.services.llm.f2_evidence import select_targets
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.usage import calls_today
from src.api.services.site_channel_declaration import declare_site_channel
from src.api.services.site_inventory import list_site_channels
from src.db.models import ChannelMappingProposal, ChannelMappingRun
from src.mq.publisher import publish_json
from src.mq.schemas import LlmMapMessage
from src.mq.topology import LLM_MAP_QUEUE

logger = logging.getLogger(__name__)

# Proposal statuses an operator may still decide.
OPEN_PROPOSAL_STATUSES = ("proposed", "unknown")

# One create_run at a time per (tenant, greenhouse). The pending check and the
# insert are separated by several awaits, so two interleaved requests (a
# double-click) would both pass the check. The API is a single replica
# (CLAUDE.md, ADR-009 §0.3), so a per-process lock closes that window, as
# site_channel_declaration's per-process re-run map does. Weak values: a lock
# lives only while a request holds or awaits it.
_create_locks: "weakref.WeakValueDictionary[tuple[str, str], asyncio.Lock]" = weakref.WeakValueDictionary()


def _create_lock(tenant_id: str, greenhouse_id: str) -> asyncio.Lock:
    key = (tenant_id, greenhouse_id)
    lock = _create_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _create_locks[key] = lock
    return lock


class ChannelMappingError(Exception):
    """Base of the expected failures; ``detail`` is the API's error code."""

    detail: str = "channel_mapping_error"

    def __init__(self, detail: Optional[str] = None) -> None:
        if detail is not None:
            self.detail = detail
        super().__init__(self.detail)


class F2Disabled(ChannelMappingError):
    detail = "f2_disabled"


class RunInProgress(ChannelMappingError):
    detail = "run_in_progress"


class NoTargetsError(ChannelMappingError):
    detail = "no_targets"


class InvalidTarget(ChannelMappingError):
    def __init__(self, key: str) -> None:
        super().__init__(f"invalid_target:{key}")
        self.key = key


class DailyCapReached(ChannelMappingError):
    detail = "daily_cap"


class PublishFailed(ChannelMappingError):
    detail = "publish_failed"


class ProposalNotFound(ChannelMappingError):
    detail = "proposal_not_found"


class ProposalNotOpen(ChannelMappingError):
    detail = "proposal_not_open"


class NeedsDescriptor(ChannelMappingError):
    detail = "needs_descriptor"


def f2_enabled(settings: LlmSettings) -> bool:
    """F2 runs only when both switches are on (ADR-041 §5.8)."""
    return bool(settings.enabled and settings.f2_enabled)


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


async def _open_proposal_keys(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> set[str]:
    """Channel keys whose newest proposal is still undecided ('proposed').

    One bounded statement: only 'proposed' rows with no newer proposal of the
    same channel, served by the (tenant, greenhouse, channel_key, created_at)
    index; never the whole proposal history.
    """
    p = ChannelMappingProposal
    newer = aliased(ChannelMappingProposal)
    newer_exists = exists().where(
        newer.tenant_id == p.tenant_id,
        newer.greenhouse_id == p.greenhouse_id,
        newer.channel_key == p.channel_key,
        or_(newer.created_at > p.created_at, and_(newer.created_at == p.created_at, newer.id > p.id)),
    )
    rows = (
        await db.execute(
            select(p.channel_key).where(
                p.tenant_id == tenant_id,
                p.greenhouse_id == greenhouse_id,
                p.status == "proposed",
                ~newer_exists,
            )
        )
    ).scalars().all()
    return set(rows)


async def create_run(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    operator_id: str,
    channel_keys: Optional[Sequence[str]],
    settings: LlmSettings,
    now: Optional[dt.datetime] = None,
) -> ChannelMappingRun:
    """Apply the checks of ADR-041 §5.6 in order, then insert a pending run and commit.

    Raises F2Disabled, RunInProgress, InvalidTarget(key), NoTargetsError or
    DailyCapReached. A stale pending run is set ``failed`` / ``stale_pending``
    (committed) before the in-progress check. Calls for the same greenhouse
    run one at a time (``_create_lock``), so a concurrent second call sees the
    first one's pending run and gets RunInProgress.
    """
    if not f2_enabled(settings):
        raise F2Disabled()
    async with _create_lock(tenant_id, greenhouse_id):
        return await _create_run_locked(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            operator_id=operator_id,
            channel_keys=channel_keys,
            settings=settings,
            now=now or dt.datetime.now(dt.timezone.utc),
        )


async def _create_run_locked(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    operator_id: str,
    channel_keys: Optional[Sequence[str]],
    settings: LlmSettings,
    now: dt.datetime,
) -> ChannelMappingRun:
    """``create_run`` under its per-greenhouse lock."""
    pending = (
        await db.execute(
            select(ChannelMappingRun.id, ChannelMappingRun.created_at).where(
                ChannelMappingRun.tenant_id == tenant_id,
                ChannelMappingRun.greenhouse_id == greenhouse_id,
                ChannelMappingRun.status == "pending",
            )
        )
    ).all()
    max_age = dt.timedelta(seconds=settings.pending_max_age_seconds)
    stale = [run_id for run_id, created in pending if now - _utc(created) >= max_age]
    if stale:
        await db.execute(
            update(ChannelMappingRun)
            .where(
                ChannelMappingRun.tenant_id == tenant_id,
                ChannelMappingRun.greenhouse_id == greenhouse_id,
                ChannelMappingRun.status == "pending",
                ChannelMappingRun.id.in_(stale),
            )
            .values(status="failed", error="stale_pending")
        )
        await db.commit()
        logger.info(
            "channel mapping: %d stale pending run(s) failed for %s/%s", len(stale), tenant_id, greenhouse_id
        )
    if len(stale) < len(pending):
        raise RunInProgress()

    rows = await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    requested: Optional[list[str]] = None
    if channel_keys is not None:
        requested = list(dict.fromkeys(channel_keys))
        unclassified = {r.channel_key for r in rows if r.status == "unclassified"}
        for key in requested:
            if key not in unclassified:
                raise InvalidTarget(key)
    open_keys = await _open_proposal_keys(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    targets = select_targets(rows, open_keys, requested)
    if not targets:
        raise NoTargetsError()
    # The pack holds at most max_series_len targets (ADR-041 §5.2); the run
    # records the ones it will send. A site with more runs again.
    targets = targets[: max(settings.max_series_len, 0)]
    if not targets:
        raise NoTargetsError()

    # A filter only: the consumer reserves atomically (ADR-031 §4).
    if await calls_today(db, tenant_id=tenant_id, now=now) >= settings.daily_calls_per_tenant:
        raise DailyCapReached()

    run = ChannelMappingRun(
        id=uuid.uuid4().hex,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        status="pending",
        requested_by=operator_id,
        channel_keys=targets,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    return run


async def publish_run(db: AsyncSession, run: ChannelMappingRun, *, settings: LlmSettings) -> None:
    """Publish the run's message to ``llm.map``; call only after ``create_run`` committed.

    On failure or timeout the run ends ``failed`` / ``publish_failed`` (committed)
    and PublishFailed is raised.
    """
    message = LlmMapMessage(run_id=run.id, tenant_id=run.tenant_id, greenhouse_id=run.greenhouse_id)
    try:
        # publish_json has no timeout of its own (ADR-031 §3).
        await asyncio.wait_for(
            publish_json(LLM_MAP_QUEUE, message), timeout=settings.publish_timeout_seconds
        )
    except Exception:
        logger.warning("channel mapping publish failed for run %s", run.id, exc_info=True)
        await db.execute(
            update(ChannelMappingRun)
            .where(
                ChannelMappingRun.id == run.id,
                ChannelMappingRun.tenant_id == run.tenant_id,
                ChannelMappingRun.greenhouse_id == run.greenhouse_id,
            )
            .values(status="failed", error="publish_failed")
        )
        await db.commit()
        raise PublishFailed()


def evidence_ref_keys(evidence: Any) -> dict[str, str] | None:
    """``{ref: channel_key}`` of a stored pack, targets then context (ADR-057 D2).

    None when ``evidence`` is not a dict (pending run, no pack). Only items that
    are dicts with a string ``ref`` and a string ``channel_key`` count; the first
    occurrence of a ref wins. Nothing else of the pack is returned.
    """
    if not isinstance(evidence, dict):
        return None
    out: dict[str, str] = {}
    for section in ("targets", "context"):
        items = evidence.get(section)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            key = item.get("channel_key")
            if isinstance(ref, str) and isinstance(key, str) and ref not in out:
                out[ref] = key
    return out


def _run_dict(run: ChannelMappingRun, proposals: list[ChannelMappingProposal]) -> dict[str, Any]:
    # Explicit fields: evidence, evidence_hash and raw_output never leave here;
    # only the ref -> channel_key map of the evidence does (ADR-057 D2).
    return {
        "id": run.id,
        "status": run.status,
        "requested_by": run.requested_by,
        "channel_keys": list(run.channel_keys or []),
        "unknown_reason": run.unknown_reason,
        "error": run.error,
        "provider": run.provider,
        "model": run.model,
        "prompt_version": run.prompt_version,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "latency_ms": run.latency_ms,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "evidence_ref_keys": evidence_ref_keys(run.evidence),
        "proposals": proposals,
    }


def run_view(run: ChannelMappingRun) -> dict[str, Any]:
    """A run with no proposals (a new run), in the response shape."""
    return _run_dict(run, [])


async def list_runs(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, limit: int
) -> list[dict[str, Any]]:
    """Newest runs first, each with its proposals: one statement for the runs, one for the proposals.

    ``evidence`` is loaded in the runs statement to build ``evidence_ref_keys``
    (ADR-057 D2); ``raw_output`` stays deferred.
    """
    runs = list(
        (
            await db.execute(
                select(ChannelMappingRun)
                .options(defer(ChannelMappingRun.raw_output))
                .where(
                    ChannelMappingRun.tenant_id == tenant_id,
                    ChannelMappingRun.greenhouse_id == greenhouse_id,
                )
                .order_by(ChannelMappingRun.created_at.desc(), ChannelMappingRun.id.desc())
                .limit(limit)
            )
        ).scalars().all()
    )
    if not runs:
        return []
    by_run: dict[str, list[ChannelMappingProposal]] = {r.id: [] for r in runs}
    proposals = (
        await db.execute(
            select(ChannelMappingProposal)
            .where(
                ChannelMappingProposal.tenant_id == tenant_id,
                ChannelMappingProposal.greenhouse_id == greenhouse_id,
                ChannelMappingProposal.run_id.in_(list(by_run)),
            )
            .order_by(ChannelMappingProposal.channel_key, ChannelMappingProposal.id)
        )
    ).scalars().all()
    for p in proposals:
        by_run[p.run_id].append(p)
    return [_run_dict(r, by_run[r.id]) for r in runs]


async def decide_proposal(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    proposal_id: int,
    operator_id: str,
    decision: str,
    role: Optional[str] = None,
    quantity: Optional[str] = None,
    unit: Optional[str] = None,
    location: Optional[str] = None,
    now: Optional[dt.datetime] = None,
) -> ChannelMappingProposal:
    """Confirm or reject one proposal; one commit.

    Raises ProposalNotFound, ProposalNotOpen, NeedsDescriptor, and on confirm
    the write path's ChannelNotFound / InvalidDescriptor (the session is rolled
    back before any of them leaves).
    """
    if decision not in ("confirm", "reject"):
        raise ValueError(f"unknown decision: {decision!r}")
    proposal = (
        await db.execute(
            select(ChannelMappingProposal).where(
                ChannelMappingProposal.id == proposal_id,
                ChannelMappingProposal.tenant_id == tenant_id,
                ChannelMappingProposal.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    if proposal is None:
        raise ProposalNotFound()
    if proposal.status not in OPEN_PROPOSAL_STATUSES:
        raise ProposalNotOpen()
    now = now or dt.datetime.now(dt.timezone.utc)

    if decision == "reject":
        try:
            await _close_proposal(db, proposal, status="rejected", operator_id=operator_id, now=now)
        except ProposalNotOpen:
            await db.rollback()
            raise
        await db.commit()
        await db.refresh(proposal)
        return proposal

    edited = any(v is not None for v in (role, quantity, unit, location))
    if edited:
        descriptor = (role, quantity, unit, location)
    elif proposal.status == "unknown":
        raise NeedsDescriptor()
    else:
        descriptor = (proposal.role, proposal.quantity, proposal.unit, proposal.location)

    try:
        # The write path locks the site_channels row first (PostgreSQL), so
        # concurrent confirms of the same channel run one after the other; the
        # conditional status change below then sees the first one's outcome.
        await declare_site_channel(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            channel_key=proposal.channel_key,
            operator_id=operator_id,
            action="declare",
            role=descriptor[0],
            quantity=descriptor[1],
            unit=descriptor[2],
            location=descriptor[3],
            source="f2_proposal",
            proposal_id=proposal.id,
        )
        await _close_proposal(db, proposal, status="confirmed", operator_id=operator_id, now=now)
    except Exception:
        # Also undoes the declaration when the proposal was closed meanwhile.
        await db.rollback()
        raise
    await db.execute(
        update(ChannelMappingProposal)
        .where(
            ChannelMappingProposal.tenant_id == tenant_id,
            ChannelMappingProposal.greenhouse_id == greenhouse_id,
            ChannelMappingProposal.channel_key == proposal.channel_key,
            ChannelMappingProposal.status == "proposed",
            ChannelMappingProposal.id != proposal.id,
        )
        .values(status="superseded")
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    await db.refresh(proposal)
    return proposal


async def _close_proposal(
    db: AsyncSession,
    proposal: ChannelMappingProposal,
    *,
    status: str,
    operator_id: str,
    now: dt.datetime,
) -> None:
    """Move an open proposal to ``status``; ProposalNotOpen when it was closed meanwhile.

    A conditional UPDATE, not an in-memory check: a concurrent decision (or a
    supersede by another confirm) that committed since the load makes it match
    no row.
    """
    result = await db.execute(
        update(ChannelMappingProposal)
        .where(
            ChannelMappingProposal.id == proposal.id,
            ChannelMappingProposal.tenant_id == proposal.tenant_id,
            ChannelMappingProposal.greenhouse_id == proposal.greenhouse_id,
            ChannelMappingProposal.status.in_(OPEN_PROPOSAL_STATUSES),
        )
        .values(status=status, decided_by=operator_id, decided_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise ProposalNotOpen()
