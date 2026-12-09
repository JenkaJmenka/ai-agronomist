"""``llm.explain`` consumer: one F1 explanation per message (ADR-018 §3.1, §5, §7.3).

The only place an LLM call runs. The provider is reached only through
``LlmGateway.complete``; ``LlmRequest.payload_json`` is never set here (the
gateway sets it after the egress guard).

Daily cap (ADR-031 §4): this consumer is the enforcement point. Before the
provider call it takes one slot of the tenant's per-day counter with
``reserve_call`` and commits it, so the unit counts even when the call later
fails. When the cap is reached the row ends ``failed`` / ``daily_cap`` with no
provider call and no retry. The slot is given back only when the gateway made
no provider call (``LlmDisabled``, ``EgressViolation``). A settle re-publish, a
missing row or episode, and an evidence-hash skip reserve nothing.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.errors import EgressViolation, LlmDisabled, LlmSchemaError
from src.api.services.llm.evidence import EpisodeNotFound, build_f1_evidence
from src.api.services.llm.f1 import F1Explanation, F1_SYSTEM_PROMPT, PROMPT_VERSION, validate_f1
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, evidence_hash
from src.api.services.llm.usage import release_call, reserve_call
from src.db.models import AnomalyEpisodeRecord, EpisodeExplanation
from src.mq.publisher import publish_json
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE, retry_queue

logger = logging.getLogger("worker.llm_explain")

_gateway: LlmGateway | None = None


def _get_gateway() -> LlmGateway:
    global _gateway
    if _gateway is None:
        _gateway = LlmGateway(LlmSettings.from_env())
    return _gateway


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


async def _save(db: AsyncSession, msg: LlmExplainMessage, **values: Any) -> None:
    await db.execute(
        update(EpisodeExplanation)
        .where(
            EpisodeExplanation.episode_id == msg.episode_id,
            EpisodeExplanation.tenant_id == msg.tenant_id,
        )
        .values(**values)
    )
    await db.commit()


async def handle_llm_explain(
    msg: LlmExplainMessage, db: AsyncSession, *, gateway: LlmGateway | None = None
) -> None:
    row = (
        await db.execute(
            select(EpisodeExplanation).where(
                EpisodeExplanation.episode_id == msg.episode_id,
                EpisodeExplanation.tenant_id == msg.tenant_id,
            )
        )
    ).scalar_one_or_none()
    episode = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.id == msg.episode_id,
                AnomalyEpisodeRecord.tenant_id == msg.tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == msg.greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    if row is None or episode is None:
        return

    settings = LlmSettings.from_env()

    # Waiting for a live episode to settle is not a failure and costs no provider call.
    if msg.reason == "live":
        age = dt.datetime.now(dt.timezone.utc) - _utc(episode.onset_ts)
        if age < dt.timedelta(seconds=settings.live_settle_seconds):
            await publish_json(retry_queue(LLM_EXPLAIN_QUEUE), msg, attempt=0)
            return

    try:
        pack = await build_f1_evidence(
            db, episode_id=msg.episode_id, tenant_id=msg.tenant_id, greenhouse_id=msg.greenhouse_id
        )
    except EpisodeNotFound:
        return
    ev_hash = evidence_hash(pack.to_json())
    if row.evidence_hash == ev_hash and row.status in ("explained", "unknown"):
        return
    evidence = pack.model_dump(mode="json")

    # One provider-call slot per attempt, taken and committed before the call
    # (ADR-031 §4): a failed or retried call keeps its unit.
    now = dt.datetime.now(dt.timezone.utc)
    if not await reserve_call(db, tenant_id=msg.tenant_id, cap=settings.daily_calls_per_tenant, now=now):
        await _save(db, msg, status="failed", error="daily_cap")  # no provider call, no retry
        return
    await db.commit()

    request = LlmRequest(
        task="f1_explain",
        system=F1_SYSTEM_PROMPT,
        evidence=pack,
        output_schema=F1Explanation,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_seconds,
    )
    resp = None
    failure: str | None = None
    schema_error: LlmSchemaError | None = None
    # The handlers below only record what happened; every DB write is after the
    # try, so no exception of ours chains onto the gateway's.
    try:
        resp = await (gateway or _get_gateway()).complete(
            request, tenant_id=msg.tenant_id, greenhouse_id=msg.greenhouse_id
        )
    except LlmDisabled:
        failure = "llm_disabled"
    except EgressViolation:
        failure = "egress_violation"  # no retry: the same pack would fail again
    except LlmSchemaError as exc:
        schema_error = exc  # never retried (ADR-018 §3.1); the raw answer is kept (§5.3)

    if failure is not None:
        # No provider call was made: give the slot back.
        await release_call(db, tenant_id=msg.tenant_id, now=now)
        await _save(db, msg, status="failed", error=failure)
        return

    common = dict(
        evidence=evidence, evidence_hash=ev_hash, prompt_version=PROMPT_VERSION, error=None,
    )
    if schema_error is not None:
        await _save(
            db, msg, status="unknown", unknown_reason="ungrounded_output:schema",
            raw_output=schema_error.raw_text, provider=schema_error.provider,
            model=schema_error.model, input_tokens=schema_error.input_tokens,
            output_tokens=schema_error.output_tokens, latency_ms=schema_error.latency_ms,
            likely_cause_code=None, likely_cause_label=None, confidence=None, result=None,
            **common,
        )
        return

    assert resp is not None
    verdict = validate_f1(resp.raw_text, pack)
    grounded = verdict.rule is None
    cause = verdict.explanation.likely_cause if (grounded and verdict.explanation) else None
    await _save(
        db, msg,
        status=verdict.status,
        likely_cause_code=cause.code if cause else None,
        likely_cause_label=cause.label if cause else None,
        confidence=cause.confidence if cause else None,
        result=verdict.explanation.model_dump(mode="json") if (grounded and verdict.explanation) else None,
        unknown_reason=verdict.unknown_reason,
        raw_output=None if grounded else verdict.raw_text,
        provider=resp.provider, model=resp.model,
        input_tokens=resp.input_tokens, output_tokens=resp.output_tokens,
        latency_ms=resp.latency_ms,
        **common,
    )


async def _terminal_llm_explain(db: AsyncSession, msg: LlmExplainMessage, error: str, attempt: int) -> None:
    """Retries exhausted: the row ends ``failed`` with the last error."""
    await _save(db, msg, status="failed", error=error)
