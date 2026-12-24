"""
Learning-progress endpoint of the active learning feedback loop (Phase 3.1).

GET /api/feedback/learning-progress/{tenant_id} reports progress toward the
next retrain trigger. Operators record verdicts through
POST /api/feedback/mark-anomaly (``feedback_integrated.py``) and
POST /api/feedback/episode-verdict (``review_queue.py``). The older
``/mark``, ``/statistics/{tenant_id}`` and ``/record-outcome`` routes here were
removed: no caller.

Follows the same async pattern as ``src/api/routes/incidents.py``:
``async def``, Pydantic v2.
"""

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.auth import enforce_tenant_access, require_api_key
from src.api.schemas.feedback import LearningProgressResponse
from src.api.services.orchestrator_registry import get_orchestrator
from src.config import ACTIVE_LEARNING_MIN_QUALITY_LABELS
from src.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.get(
    "/learning-progress/{tenant_id}",
    response_model=LearningProgressResponse,
)
async def learning_progress(
    tenant_id: str,
    db: AsyncSession = Depends(get_db),
    auth_tenant: str | None = Depends(require_api_key),
) -> LearningProgressResponse:
    """Return detailed progress toward the next retrain trigger."""
    enforce_tenant_access(auth_tenant, tenant_id)
    orch = await get_orchestrator(tenant_id, db)
    stats = orch.learner.get_statistics()
    if stats["total_feedback"] == 0:
        return LearningProgressResponse(
            customer_id=tenant_id,
            progress_percent=0.0,
            samples_needed=ACTIVE_LEARNING_MIN_QUALITY_LABELS,
            high_quality_count=0,
            total_feedback=0,
            last_retrain=None,
        )

    progress = orch.get_progress()
    return LearningProgressResponse(**progress)
