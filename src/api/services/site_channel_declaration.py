"""Operator write path for a site channel's descriptor (ADR-041 §3.2, §6).

``declare_site_channel`` serves the P3 form (via the PUT route) and the F2
confirm path (called directly). It flushes and never commits: the caller owns
the transaction. ``rerun_site_detectors_after_declaration`` is the background
re-run the route schedules after a successful commit (ADR-041 §6).

Kept out of ``site_inventory.py`` (F2-4 edits it in parallel); ``classify``,
``apply_transition`` and ``run_site_detectors`` are imported, not changed.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Awaitable, Callable, Literal, Optional, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.services.reading_annotations import ANNOTATION_KEYS
from src.api.services.site_detection_data import newest_raw_timestamp
from src.api.services.site_detection_runner import run_site_detectors
from src.api.services.site_detection_timer import NEW_SCOPE_WINDOW
from src.api.services.site_inventory import apply_transition, classify
from src.config import SITE_INVENTORY_MIN_DECISION_SPAN_HOURS
from src.db.models import SiteChannel, SiteChannelEvent
from src.db.session import AsyncSessionLocal
from src.vendors.channel_roles import ChannelDescriptor, declare_interim
from src.vendors.channel_vocabulary import validate_descriptor

logger = logging.getLogger(__name__)

ACTIONS = ("declare", "reset", "confirm_absent")
# The re-run covers the same newest week the timer uses for a new scope.
RERUN_WINDOW = NEW_SCOPE_WINDOW

# Scopes whose re-run is in progress in this process -> whether another edit
# arrived meanwhile. The API is a single replica (CLAUDE.md, ADR-009 §0.3), so
# a per-process map merges a burst of edits into at most one follow-up run.
_rerun_pending: dict[tuple[str, str], bool] = {}


class DeclarationError(Exception):
    """Base of the write path's expected failures."""


class ChannelNotFound(DeclarationError):
    """No row for (tenant_id, greenhouse_id, channel_key); the write never creates one."""


class InvalidDescriptor(DeclarationError):
    """``validate_descriptor`` failed; ``rule`` is the failing rule's name."""

    def __init__(self, rule: str) -> None:
        super().__init__(rule)
        self.rule = rule


class NotSuspect(DeclarationError):
    """``confirm_absent`` on a channel whose status is not 'suspect'."""


def _descriptor_of(row: SiteChannel) -> dict[str, Any]:
    return {
        "role": row.role,
        "quantity": row.quantity,
        "unit": row.unit,
        "location": row.location,
        "declared_by": row.declared_by,
    }


def _event(row: SiteChannel, old: str, new: str, reason: str) -> SiteChannelEvent:
    return SiteChannelEvent(
        tenant_id=row.tenant_id,
        greenhouse_id=row.greenhouse_id,
        channel_key=row.channel_key,
        old_status=old,
        new_status=new,
        reason=reason,
        trigger="operator",
    )


def _reclassify(db: AsyncSession, row: SiteChannel, default_reason: str) -> None:
    """Re-compute the status from the stored metrics (ADR-041 §3.2)."""
    d = ChannelDescriptor(
        row.channel_key, row.role, row.quantity, row.unit, row.location,
        row.vendor_field, cast(Literal["adapter", "operator"], row.declared_by),
    )
    computed = classify(
        d,
        row.metrics or {},
        imputed=(row.status == "imputed"),
        min_span_hours=SITE_INVENTORY_MIN_DECISION_SPAN_HOURS,
    )
    old = row.status
    stored, reason, write_event = apply_transition(old, computed)
    reason = reason or default_reason
    row.status = stored
    if write_event:
        row.status_reason = reason
        db.add(_event(row, old, stored, reason))


async def declare_site_channel(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channel_key: str,
    operator_id: str,
    action: str,
    role: Optional[str] = None,
    quantity: Optional[str] = None,
    unit: Optional[str] = None,
    location: Optional[str] = None,
    source: str = "manual",
    proposal_id: Optional[int] = None,
) -> SiteChannel:
    """Apply one operator action to one channel; flushes, never commits.

    Raises ChannelNotFound, InvalidDescriptor(rule) or NotSuspect before any
    column is written.
    """
    if action not in ACTIONS:
        raise ValueError(f"unknown action: {action!r}")
    # Annotation keys are not channels (ADR-081 §5): a row stored under one
    # by an earlier refresh is hidden, so it cannot be declared either.
    if channel_key in ANNOTATION_KEYS:
        raise ChannelNotFound(channel_key)
    row = (
        await db.execute(
            select(SiteChannel).where(
                SiteChannel.tenant_id == tenant_id,
                SiteChannel.greenhouse_id == greenhouse_id,
                SiteChannel.channel_key == channel_key,
            )
            # Locks the row on PostgreSQL (no-op on SQLite). It closes the
            # race with an inventory refresh only once the refresh locks its
            # rows too (follow-up, site_inventory.py is outside this task).
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise ChannelNotFound(channel_key)

    now = dt.datetime.now(dt.timezone.utc)

    def audit(previous: dict[str, Any]) -> dict[str, Any]:
        # A declaration records who did it and when, from this request.
        return {
            "action": action,
            "source": source,
            "proposal_id": proposal_id,
            "operator_id": operator_id,
            "at": now.isoformat(),
            "previous": previous,
        }

    if action == "declare":
        rule = validate_descriptor(role, quantity, unit, location)
        if rule is not None:
            raise InvalidDescriptor(rule)
        assert role is not None  # validate_descriptor rejects a None role
        previous = _descriptor_of(row)
        row.role = role
        row.quantity = quantity
        row.unit = unit
        row.location = location
        row.declared_by = "operator"
        row.operator_override = audit(previous)
        _reclassify(db, row, "operator:declare")
    elif action == "reset":
        previous = _descriptor_of(row)
        d = declare_interim([channel_key])[0]
        row.role = d.role
        row.quantity = d.quantity
        row.unit = d.unit
        row.location = d.location
        row.declared_by = "adapter"
        # ADR-041 §3.2: the override keeps its last value (source,
        # proposal_id, operator_id, at of the declaration), with only
        # action='reset' and the new previous.
        row.operator_override = {
            **(row.operator_override or {}),
            "action": "reset",
            "previous": previous,
        }
        _reclassify(db, row, "operator:reset")
    else:  # confirm_absent
        if row.status != "suspect":
            raise NotSuspect(channel_key)
        reason = "operator:confirm_absent"
        db.add(_event(row, row.status, "absent", reason))
        row.status = "absent"
        row.status_reason = reason

    row.updated_at = now
    await db.flush()
    return row


async def rerun_site_detectors_after_declaration(
    tenant_id: str,
    greenhouse_id: str,
    *,
    session_factory: async_sessionmaker[AsyncSession] | Callable[[], Any] = AsyncSessionLocal,
    runner: Callable[..., Awaitable[Any]] = run_site_detectors,
) -> None:
    """Re-run the site detectors over the newest week of real readings (ADR-041 §6).

    Own session, own commit. trigger='timer' because the episode CHECK allows
    only 'upload' and 'timer' (ADR-030 §5). No non-synthetic rows: nothing to
    do. Any exception is logged at WARNING and swallowed, as the timer does.

    Edits that arrive while a re-run of the same scope is in progress do not
    start their own: they mark the scope, and the running call does one more
    pass when it finishes. Edits made during one run share one follow-up run.
    """
    scope = (tenant_id, greenhouse_id)
    if scope in _rerun_pending:
        _rerun_pending[scope] = True
        return
    _rerun_pending[scope] = False
    try:
        while True:
            await _rerun_once(tenant_id, greenhouse_id, session_factory, runner)
            if not _rerun_pending.get(scope):
                break
            _rerun_pending[scope] = False
    finally:
        _rerun_pending.pop(scope, None)


async def _rerun_once(
    tenant_id: str,
    greenhouse_id: str,
    session_factory: async_sessionmaker[AsyncSession] | Callable[[], Any],
    runner: Callable[..., Awaitable[Any]],
) -> None:
    try:
        async with session_factory() as db:
            newest = await newest_raw_timestamp(
                db, tenant_id=tenant_id, greenhouse_id=greenhouse_id
            )
            if newest is None:
                return
            alert_ids: list[str] = []
            await runner(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                span_start=newest - RERUN_WINDOW,
                span_end=newest,
                trigger="timer",
                calibrate=True,
                alert_episode_ids=alert_ids,
            )
            await db.commit()
            # ADR-056 D2: offer the new site alerts to F1 after the commit.
            # ADR-056 D9: an enqueue failure logs its own message and never
            # reads as a re-run failure.
            if alert_ids:
                try:
                    from src.api.services.llm.explain_enqueue import enqueue_explanations

                    await enqueue_explanations(
                        db,
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        episode_ids=alert_ids,
                        reason="live",
                    )
                except Exception:
                    logger.warning(
                        "Explanation enqueue after site detector re-run failed for "
                        "tenant=%s greenhouse=%s",
                        tenant_id,
                        greenhouse_id,
                        exc_info=True,
                    )
    except Exception:
        logger.warning(
            "site detector re-run after declaration failed for tenant=%s greenhouse=%s",
            tenant_id,
            greenhouse_id,
            exc_info=True,
        )
