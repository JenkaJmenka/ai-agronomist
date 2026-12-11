"""``llm.map`` consumer: one F2 channel-mapping run per message (ADR-041 §5.1, §5.5).

The provider is reached only through ``LlmGateway.complete``;
``LlmRequest.payload_json`` is never set here (the gateway sets it after the
egress guard). F2 never uses F1's queue.

Flow per message: load the run (id, tenant, greenhouse) and return unless it is
``pending``; build the ``MappingEvidencePack`` from ``site_channels``; take one
slot of the shared per-tenant daily counter with ``reserve_call`` and commit it
before the call (ADR-031 §4); make one provider call; validate with
``validate_f2`` and write the run outcome and its proposals in one transaction.

- No target left: the run ends ``unknown`` / ``no_targets`` with no reservation.
- Cap reached: ``failed`` / ``daily_cap`` with no provider call.
- ``LlmDisabled`` / ``EgressViolation``: no provider call was made, so the slot
  is given back; the run ends ``failed``.
- ``LlmSchemaError``: ``unknown`` / ``ungrounded_output:schema`` with the raw
  text kept; never retried (ADR-018 §3.1).

Each written outcome emits one INFO ``llm_map outcome`` line on
``worker.llm_map`` (status, reason, proposal count, model); never answer text.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.errors import EgressViolation, LlmDisabled, LlmSchemaError
from src.api.services.llm.f2 import F2_SYSTEM_PROMPT, PROMPT_VERSION, F2Answer, validate_f2
from src.api.services.llm.f2_evidence import NoTargets, build_mapping_pack
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, evidence_hash
from src.api.services.llm.usage import release_call, reserve_call
from src.db.models import ChannelMappingProposal, ChannelMappingRun
from src.mq.schemas import LlmMapMessage

logger = logging.getLogger("worker.llm_map")

# channel_mapping_runs.error is String(255).
_ERROR_MAX = 255
# workers/main.py words a handler timeout as "handler timeout after <n>s".
_TIMEOUT_PREFIX = "handler timeout"

_gateway: LlmGateway | None = None


def _get_gateway() -> LlmGateway:
    global _gateway
    if _gateway is None:
        _gateway = LlmGateway(LlmSettings.from_env())
    return _gateway


def _run_filter(msg: LlmMapMessage) -> tuple[Any, ...]:
    return (
        ChannelMappingRun.id == msg.run_id,
        ChannelMappingRun.tenant_id == msg.tenant_id,
        ChannelMappingRun.greenhouse_id == msg.greenhouse_id,
    )


async def _update_run(db: AsyncSession, msg: LlmMapMessage, **values: Any) -> bool:
    """Write the outcome only while the run is still ``pending``; False when it no longer is.

    The run may have changed while the call was in flight: a later POST marked
    it ``failed`` / ``stale_pending``, or a redelivered copy finished first. Its
    terminal status is then never overwritten.
    """
    result = await db.execute(
        update(ChannelMappingRun)
        .where(*_run_filter(msg), ChannelMappingRun.status == "pending")
        .values(**values)
    )
    return result.rowcount == 1


async def _save(db: AsyncSession, msg: LlmMapMessage, **values: Any) -> bool:
    """``_update_run`` and commit (a slot release in the same transaction is kept either way)."""
    written = await _update_run(db, msg, **values)
    await db.commit()
    if not written:
        _log_dropped(msg.run_id)
    return written


def _log_dropped(run_id: str) -> None:
    logger.info("llm_map outcome dropped run=%s: run no longer pending", run_id)


def _log_outcome(
    run_id: str, status: str, reason: str | None, proposals: int, model: str | None
) -> None:
    """One INFO record per written outcome. Never the answer text."""
    def _v(value: Any) -> Any:
        return "-" if value is None else value

    logger.info(
        "llm_map outcome run=%s status=%s reason=%s proposals=%s model=%s",
        _v(run_id), _v(status), _v(reason), proposals, _v(model),
    )


async def handle_llm_map(
    msg: LlmMapMessage, db: AsyncSession, *, gateway: LlmGateway | None = None
) -> None:
    run = (
        await db.execute(select(ChannelMappingRun).where(*_run_filter(msg)))
    ).scalar_one_or_none()
    if run is None or run.status != "pending":
        return
    channel_keys = list(run.channel_keys or [])

    settings = LlmSettings.from_env()

    # The F2 kill switch also stops a run queued before it was turned off.
    if not (settings.enabled and settings.f2_enabled):
        if await _save(db, msg, status="failed", error="llm_disabled"):
            _log_outcome(msg.run_id, "failed", "llm_disabled", 0, None)
        return

    try:
        pack = await build_mapping_pack(
            db,
            tenant_id=msg.tenant_id,
            greenhouse_id=msg.greenhouse_id,
            channel_keys=channel_keys,
            max_items=settings.max_series_len,
        )
    except NoTargets:
        # Nothing to ask: no reservation, no provider call.
        if await _save(db, msg, status="unknown", unknown_reason="no_targets", prompt_version=PROMPT_VERSION):
            _log_outcome(msg.run_id, "unknown", "no_targets", 0, None)
        return

    ev_hash = evidence_hash(pack.to_json())
    common: dict[str, Any] = dict(
        evidence=pack.model_dump(mode="json"), evidence_hash=ev_hash, prompt_version=PROMPT_VERSION,
    )

    # One provider-call slot per run attempt, taken and committed before the call
    # (ADR-031 §4); the counter is shared with F1 (ADR-041 §10 choice 2).
    now = dt.datetime.now(dt.timezone.utc)
    if not await reserve_call(db, tenant_id=msg.tenant_id, cap=settings.daily_calls_per_tenant, now=now):
        if await _save(db, msg, status="failed", error="daily_cap", **common):
            _log_outcome(msg.run_id, "failed", "daily_cap", 0, None)
        return
    await db.commit()

    request = LlmRequest(
        task="f2_map",
        system=F2_SYSTEM_PROMPT,
        evidence=pack,
        output_schema=F2Answer,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_seconds,
    )
    resp = None
    failure: str | None = None
    schema_error: LlmSchemaError | None = None
    # The handlers only record what happened; every DB write is after the try.
    try:
        resp = await (gateway or _get_gateway()).complete(
            request, tenant_id=msg.tenant_id, greenhouse_id=msg.greenhouse_id
        )
    except LlmDisabled:
        failure = "llm_disabled"
    except EgressViolation:
        failure = "egress_violation"  # no retry: the same pack would fail again
    except LlmSchemaError as exc:
        schema_error = exc  # never retried (ADR-018 §3.1); the raw answer is kept

    if failure is not None:
        # No provider call was made: give the slot back.
        await release_call(db, tenant_id=msg.tenant_id, now=now)
        if await _save(db, msg, status="failed", error=failure, **common):
            _log_outcome(msg.run_id, "failed", failure, 0, None)
        return

    if schema_error is not None:
        reason = "ungrounded_output:schema"
        if await _save(
            db, msg, status="unknown", unknown_reason=reason, raw_output=schema_error.raw_text,
            provider=schema_error.provider, model=schema_error.model,
            input_tokens=schema_error.input_tokens, output_tokens=schema_error.output_tokens,
            latency_ms=schema_error.latency_ms, error=None, **common,
        ):
            _log_outcome(msg.run_id, "unknown", reason, 0, schema_error.model)
        return

    assert resp is not None
    verdict = validate_f2(resp.raw_text, pack)
    grounded = verdict.rule is None
    # Run outcome and proposals in one transaction; no proposals for a run
    # that is no longer pending.
    written = await _update_run(
        db, msg,
        status=verdict.status,
        unknown_reason=verdict.unknown_reason,
        raw_output=None if grounded else verdict.raw_text,
        provider=resp.provider, model=resp.model,
        input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
        latency_ms=resp.latency_ms, error=None,
        **common,
    )
    if not written:
        await db.rollback()
        _log_dropped(msg.run_id)
        return
    db.add_all(
        ChannelMappingProposal(
            run_id=msg.run_id,
            tenant_id=msg.tenant_id,
            greenhouse_id=msg.greenhouse_id,
            channel_key=p.channel_key,
            status=p.status,
            role=p.role,
            quantity=p.quantity,
            unit=p.unit,
            location=p.location,
            confidence=p.confidence,
            evidence_refs=list(p.evidence_refs),
            unknown_reason=p.unknown_reason,
        )
        for p in verdict.proposals
    )
    await db.commit()
    _log_outcome(msg.run_id, verdict.status, verdict.unknown_reason, len(verdict.proposals), resp.model)


def _terminal_error_code(error: str) -> str:
    """A short code for ``run.error``, which ``GET /runs`` returns.

    The raw text is ``str(exc)`` of the last failure (workers/main.py) and can
    hold SQL, bound parameters or a provider error body; it goes to the log,
    never to the row.
    """
    if (error or "").startswith(_TIMEOUT_PREFIX):
        return "retries_exhausted:handler_timeout"
    return "retries_exhausted"


async def _terminal_llm_map(db: AsyncSession, msg: LlmMapMessage, error: str, attempt: int) -> None:
    """Retries exhausted: a still-pending run ends ``failed`` with a short error code."""
    code = _terminal_error_code(error)
    logger.warning("llm_map run=%s retries exhausted (attempt %s): %s", msg.run_id, attempt, error)
    result = await db.execute(
        update(ChannelMappingRun)
        .where(*_run_filter(msg), ChannelMappingRun.status == "pending")
        .values(status="failed", error=code[:_ERROR_MAX])
    )
    await db.commit()
    if result.rowcount == 1:
        _log_outcome(msg.run_id, "failed", code, 0, None)
    else:
        _log_dropped(msg.run_id)
