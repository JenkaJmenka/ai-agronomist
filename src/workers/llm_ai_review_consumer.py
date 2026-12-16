"""``llm.ai_review`` consumer: one AI review verdict per message (ADR-085 sections 5.2, 12).

The only caller of ``run_ai_review``: no request makes a provider call. The
route moves the ``episode_ai_reviews`` row to ``pending`` and commits it before
it publishes, so this consumer can load the row by ``episode_id`` and tenant.

- No row, or a row that is not ``pending``: return, no call, no write (C5: a
  duplicate message after a finished run costs nothing).
- ``AiReviewNotFound`` / ``AiReviewNotReviewable``: a row still ``pending``
  ends ``failed`` / ``not_reviewable`` (one value for both, ADR-085 section 12
  AG2-R2), one log line, no retry. A DB error from that write is not caught:
  the worker retries and the terminal hook ends the row ``consumer_failed``.
- Transient and config errors (``LlmTimeout``, ``LlmConnectionError``,
  ``LlmHttpError``, ``LlmConfigError``, DB errors) are not caught: they
  propagate so the worker retries the message (C1). The daily-cap unit taken
  for that attempt is kept, as F1 keeps it (``llm_explain_consumer``).
- After the retries, ``_terminal_llm_ai_review`` marks a row that is still
  ``pending`` ``failed`` / ``consumer_failed``; a finished row is not touched.

The gateway is one module-level instance (P1), as in ``llm_explain_consumer``.
Never logged: the pack, the reason, the raw answer, the error text.
"""
from __future__ import annotations

import logging

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.ai_review_service import AiReviewNotFound, AiReviewNotReviewable, run_ai_review
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.db.models import EpisodeAiReview
from src.mq.schemas import LlmAiReviewMessage

logger = logging.getLogger("worker.llm_ai_review")

TERMINAL_ERROR = "consumer_failed"
NOT_REVIEWABLE = "not_reviewable"

_gateway: LlmGateway | None = None


def _get_gateway() -> LlmGateway:
    global _gateway
    if _gateway is None:
        _gateway = LlmGateway(LlmSettings.from_env())
    return _gateway


def _row_filter(msg: LlmAiReviewMessage) -> tuple[ColumnElement[bool], ...]:
    return (
        EpisodeAiReview.episode_id == msg.episode_id,
        EpisodeAiReview.tenant_id == msg.tenant_id,
        EpisodeAiReview.greenhouse_id == msg.greenhouse_id,
    )


async def handle_llm_ai_review(
    msg: LlmAiReviewMessage, db: AsyncSession, *, gateway: LlmGateway | None = None
) -> None:
    status = (
        await db.execute(select(EpisodeAiReview.status).where(*_row_filter(msg)))
    ).scalar_one_or_none()
    if status != "pending":
        # No row, or a run already finished it: nothing to do, no call (ADR-085 section 12, C5).
        return

    try:
        await run_ai_review(
            db,
            episode_id=msg.episode_id,
            tenant_id=msg.tenant_id,
            greenhouse_id=msg.greenhouse_id,
            gateway=gateway or _get_gateway(),
        )
    except (AiReviewNotFound, AiReviewNotReviewable) as exc:
        # Permanent: the same message would fail again. The pending row ends failed, no retry.
        # A DB error here is not caught: the worker retries, the terminal hook ends the row.
        await db.execute(
            update(EpisodeAiReview)
            .where(*_row_filter(msg), EpisodeAiReview.status == "pending")
            .values(status="failed", error=NOT_REVIEWABLE)
        )
        await db.commit()
        logger.warning(
            "llm_ai_review episode=%s dropped, marked failed: %s", msg.episode_id, type(exc).__name__
        )


async def _terminal_llm_ai_review(
    db: AsyncSession, msg: LlmAiReviewMessage, error: str, attempt: int
) -> None:
    """Retries exhausted: a row still ``pending`` ends ``failed`` / ``consumer_failed``.

    A row a parallel run already finished is not overwritten. The error text
    is not logged (it may carry provider output).
    """
    result = await db.execute(
        update(EpisodeAiReview)
        .where(*_row_filter(msg), EpisodeAiReview.status == "pending")
        .values(status="failed", error=TERMINAL_ERROR)
    )
    await db.commit()
    logger.warning(
        "llm_ai_review episode=%s retries exhausted (attempt %s): %s",
        msg.episode_id, attempt, "marked failed" if result.rowcount == 1 else "row not pending, unchanged",
    )
