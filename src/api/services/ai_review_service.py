"""AI review verdict of one alert card (ADR-085 §5): ``run_ai_review``.

One call through ``LlmGateway.complete`` per run, with the F1 pack of the
episode (``build_f1_evidence``, ``repeats`` included) as the card. No KB, no
retrieval, no tool. No route and no queue here (AG2-2 adds them).

Order of a run (ADR-085 §5.2, modelled on ``llm_explain_consumer``):

1. Load the ``anomaly_episodes`` row (tenant and greenhouse filtered):
   ``AiReviewNotFound`` when absent; ``AiReviewNotReviewable`` when it is not an
   alert card (``reviewable``).
2. Flag off (``LLM_ENABLED`` and ``LLM_AI_REVIEW_ENABLED`` both required, D7):
   the row ends ``failed`` / ``ai_review_disabled``; no call.
3. Evidence hash of the full pack **including** ``repeats``
   (``evidence_hash(pack.to_json())``, not ``hash_json()``): when the stored row
   has that hash and an answer, its status is restored and no call is made.
4. One unit of the per-tenant daily counter shared with F1 (``reserve_call``),
   committed before the call; a refused unit is ``failed`` / ``daily_cap``.
5. The call. ``LlmDisabled`` / ``EgressViolation``: the unit is given back and
   the row is ``failed``. ``LlmSchemaError``: ``unknown`` /
   ``ungrounded_output:schema`` with the raw answer kept. A parsed answer goes
   through ``validate_ai_review``.

Never logged: the pack, the reason, the raw answer.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.ai_review import (
    AI_REVIEW_SYSTEM_PROMPT,
    PROMPT_VERSION,
    UNKNOWN_SCHEMA,
    AiReviewVerdict,
    reviewable,
    validate_ai_review,
)
from src.api.services.llm.errors import EgressViolation, LlmDisabled, LlmSchemaError
from src.api.services.llm.evidence import EpisodeNotFound, build_f1_evidence
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse, evidence_hash
from src.api.services.llm.usage import release_call, reserve_call
from src.db.models import AnomalyEpisodeRecord, EpisodeAiReview
from src.db.upsert import dialect_insert

logger = logging.getLogger("services.ai_review")


class AiReviewNotFound(LookupError):
    """No ``anomaly_episodes`` row with this id for this tenant and greenhouse."""


class AiReviewNotReviewable(ValueError):
    """The episode is not an alert card (drift-watch path or synthetic source)."""


async def _ensure_row(db: AsyncSession, *, episode_id: str, tenant_id: str, greenhouse_id: str) -> None:
    """One row per episode: insert a ``pending`` row unless one exists (no overwrite).

    This insert is the only place ``requested_at`` is set: it keeps the first
    request and is never overwritten by a re-run (ADR-085 section 12, C3).
    """
    stmt = (
        dialect_insert(db)(EpisodeAiReview)
        .values(
            episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
            status="pending", requested_at=dt.datetime.now(dt.timezone.utc),
        )
        .on_conflict_do_nothing(index_elements=["episode_id"])
    )
    await db.execute(stmt)


async def _save(db: AsyncSession, *, episode_id: str, tenant_id: str, **values: Any) -> None:
    await db.execute(
        update(EpisodeAiReview)
        .where(EpisodeAiReview.episode_id == episode_id, EpisodeAiReview.tenant_id == tenant_id)
        .values(**values)
    )
    await db.commit()


async def _load(db: AsyncSession, *, episode_id: str, tenant_id: str) -> EpisodeAiReview:
    return (
        await db.execute(
            select(EpisodeAiReview)
            .where(EpisodeAiReview.episode_id == episode_id, EpisodeAiReview.tenant_id == tenant_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _log_outcome(episode_id: str, status: str, reason: str | None, ev_hash: str | None,
                 output_tokens: int | None, model: str | None) -> None:
    """One INFO record per written outcome. Never the pack, the reason text or the raw answer."""
    def _v(value: Any) -> Any:
        return "-" if value is None else value

    logger.info(
        "ai_review outcome episode=%s status=%s reason=%s evidence=%s output_tokens=%s model=%s",
        _v(episode_id), _v(status), _v(reason), _v(ev_hash[:12] if ev_hash else None),
        _v(output_tokens), _v(model),
    )


async def run_ai_review(
    db: AsyncSession,
    *,
    episode_id: str,
    tenant_id: str,
    greenhouse_id: str,
    gateway: LlmGateway | None = None,
) -> EpisodeAiReview:
    """Review one alert card and upsert its ``episode_ai_reviews`` row (ADR-085 §5)."""
    record = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.id == episode_id,
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    if record is None:
        raise AiReviewNotFound(episode_id)
    if not reviewable(record):
        raise AiReviewNotReviewable(episode_id)

    ids = dict(episode_id=episode_id, tenant_id=tenant_id)
    await _ensure_row(db, episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    await db.commit()

    settings = LlmSettings.from_env()
    # ADR-085 D7: the review flag is effective only with LLM_ENABLED.
    if not (settings.enabled and settings.ai_review_enabled):
        await _save(db, **ids, status="failed", error="ai_review_disabled")
        _log_outcome(episode_id, "failed", "ai_review_disabled", None, None, None)
        return await _load(db, **ids)

    try:
        pack = await build_f1_evidence(db, episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    except EpisodeNotFound as exc:
        raise AiReviewNotFound(episode_id) from exc
    # ADR-085 §5.2: the AI review hash INCLUDES `repeats` (to_json, not hash_json).
    ev_hash = evidence_hash(pack.to_json())

    row = await _load(db, **ids)
    if row.evidence_hash == ev_hash and (row.verdict is not None or row.unknown_reason is not None):
        # The hash is written only with an answer: restore it, no call.
        restored = "unknown" if row.unknown_reason is not None else "reviewed"
        await _save(db, **ids, status=restored, error=None)
        _log_outcome(episode_id, restored, "evidence_unchanged", ev_hash, None, None)
        return await _load(db, **ids)
    evidence = pack.model_dump(mode="json")

    # One unit of the per-tenant counter shared with F1, committed before the call (ADR-085 §5.2).
    now = dt.datetime.now(dt.timezone.utc)
    if not await reserve_call(db, tenant_id=tenant_id, cap=settings.daily_calls_per_tenant, now=now):
        await _save(db, **ids, status="failed", error="daily_cap")
        _log_outcome(episode_id, "failed", "daily_cap", ev_hash, None, None)
        return await _load(db, **ids)
    await db.commit()

    request = LlmRequest(
        task="ai_review",
        system=AI_REVIEW_SYSTEM_PROMPT,
        evidence=pack,
        output_schema=AiReviewVerdict,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_seconds,
    )
    resp: LlmResponse | None = None
    failure: str | None = None
    schema_error: LlmSchemaError | None = None
    # A new gateway is built per run when none is passed; a caller that runs many reviews (the AG2-2
    # consumer) passes one shared gateway, as llm_explain_consumer._get_gateway does (ADR-085 section 12, P1).
    gw = gateway or LlmGateway(settings)
    # The handlers only record what happened; every DB write is after the try.
    try:
        resp = await gw.complete(
            request, tenant_id=tenant_id, greenhouse_id=greenhouse_id
        )
    except LlmDisabled:
        failure = "llm_disabled"
    except EgressViolation:
        failure = "egress_violation"
    except LlmSchemaError as exc:
        schema_error = exc  # never retried; the raw answer is kept

    if failure is not None:
        # No provider call was made: give the unit back.
        await release_call(db, tenant_id=tenant_id, now=now)
        await _save(db, **ids, status="failed", error=failure)
        _log_outcome(episode_id, "failed", failure, ev_hash, None, None)
        return await _load(db, **ids)

    common = dict(evidence=evidence, evidence_hash=ev_hash, prompt_version=PROMPT_VERSION, error=None)
    if schema_error is not None:
        await _save(
            db, **ids, status="unknown", unknown_reason=UNKNOWN_SCHEMA,
            raw_output=schema_error.raw_text, provider=schema_error.provider, model=schema_error.model,
            input_tokens=schema_error.input_tokens, output_tokens=schema_error.output_tokens,
            latency_ms=schema_error.latency_ms,
            verdict=None, reason=None, confidence=None, evidence_refs=None,
            **common,
        )
        _log_outcome(episode_id, "unknown", UNKNOWN_SCHEMA, ev_hash, schema_error.output_tokens, schema_error.model)
        return await _load(db, **ids)

    if resp is None:
        # Unreachable: the try either sets resp or sets failure / schema_error.
        raise RuntimeError("ai_review: no response and no recorded failure")
    result = validate_ai_review(resp.parsed if resp.parsed is not None else resp.raw_text, pack)
    grounded = result.status == "reviewed" and result.verdict is not None
    answer = result.verdict if grounded else None
    await _save(
        db, **ids,
        status=result.status,
        verdict=answer.verdict if answer else None,
        reason=answer.reason if answer else None,
        confidence=answer.confidence if answer else None,
        evidence_refs=list(answer.evidence_refs) if answer else None,
        unknown_reason=result.unknown_reason,
        raw_output=None if grounded else resp.raw_text,
        provider=resp.provider, model=resp.model,
        input_tokens=resp.input_tokens, output_tokens=resp.output_tokens, latency_ms=resp.latency_ms,
        **common,
    )
    _log_outcome(episode_id, result.status, result.unknown_reason, ev_hash, resp.output_tokens, resp.model)
    return await _load(db, **ids)
