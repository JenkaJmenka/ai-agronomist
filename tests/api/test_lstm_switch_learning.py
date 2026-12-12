"""ADR-055 D-B5 / D-B7: the API and worker with ``LSTM_VAE_ENABLED=false``.

- GET /api/live/status passes the new ``disabled`` detector state through.
- POST /api/feedback/mark-anomaly records the verdict but does not feed the
  online learner.
- POST /api/learning/observe, /jobs/observe and /predict answer 409 before any
  manager, model or queue access.
- The online-training worker fails the job with the shared detail and loads
  no base model.
"""

from __future__ import annotations

from typing import AsyncGenerator, List
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.config
import src.db.jobs as jobs_module
import src.mq.publisher as publisher_module
from src.api.main import app
from src.api.routes import learning as learning_module
from src.api.services.lstm_switch import LSTM_DISABLED_DETAIL
from src.api.services.orchestrator_registry import clear_orchestrator_cache
from src.config import LATENT_DIM, SEQ_LEN
from src.db.incident_memory import IncidentMemory
from src.db.jobs import create_job, get_job
from src.db.models import Base, Job
from src.db.session import get_db
from src.mq.schemas import OnlineTrainingPortionMessage

TENANT = "lv3_tenant"
GH = "gh_1"


def _sequence() -> List[List[float]]:
    row = [0.5, 0.6, 0.4, 0.5]
    return [row[:] for _ in range(SEQ_LEN)]


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    had_runtime = hasattr(app.state, "live_runtime")
    previous_runtime = getattr(app.state, "live_runtime", None)
    clear_orchestrator_cache()
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        if had_runtime:
            app.state.live_runtime = previous_runtime
        elif hasattr(app.state, "live_runtime"):
            delattr(app.state, "live_runtime")
        clear_orchestrator_cache()


# ---------------------------------------------------------------------------
# Live status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_status_reports_disabled(client: AsyncClient) -> None:
    runtime = MagicMock()
    runtime.source_statuses.return_value = [
        {"source_id": "climate", "vendor": "mock", "status": "online", "last_seen": None}
    ]
    runtime.is_scope_active.return_value = True
    runtime.is_scope_configured.return_value = True
    runtime.detector_state.return_value = "disabled"
    app.state.live_runtime = runtime

    resp = await client.get(
        "/api/live/status", params={"tenant_id": TENANT, "greenhouse_id": GH},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["detector_state"] == "disabled"
    assert body["detector_state"] != "unknown"
    runtime.detector_state.assert_called_once_with(TENANT, GH)


# ---------------------------------------------------------------------------
# Feedback → online learner
# ---------------------------------------------------------------------------


async def _store_incident(db: AsyncSession) -> str:
    return await IncidentMemory(db).store_incident(
        tenant_id=TENANT,
        greenhouse_id=GH,
        embedding=[0.1] * LATENT_DIM,
        anomaly_score=0.75,
        sequence=_sequence(),
        embedding_uncertainty=0.1,
        root_cause="ventilation_failure",
    )


async def _mark(client: AsyncClient, incident_id: str):
    return await client.post(
        "/api/feedback/mark-anomaly",
        json={
            "incident_id": incident_id,
            "is_true_anomaly": True,
            "operator_id": "op_lv3",
            "customer_id": TENANT,
        },
    )


@pytest.mark.asyncio
async def test_disabled_feedback_skips_the_online_learner(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = MagicMock(return_value=MagicMock(name="manager"))
    monkeypatch.setattr(learning_module, "_get_manager", spy)

    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", False)
    incident_off = await _store_incident(db_session)
    resp = await _mark(client, incident_off)
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "feedback_recorded"
    assert resp.json()["incident_id"] == incident_off
    spy.assert_not_called()

    # Switch on: the same request feeds the learner (the guard is what differs).
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", True)
    incident_on = await _store_incident(db_session)
    resp_on = await _mark(client, incident_on)
    assert resp_on.status_code == 200, resp_on.text
    spy.assert_called_once()


# ---------------------------------------------------------------------------
# Learning routes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_learning_routes_answer_409(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", False)
    get_manager = MagicMock()
    load_base = MagicMock()
    publish = AsyncMock()
    create = AsyncMock()
    monkeypatch.setattr(learning_module, "_get_manager", get_manager)
    monkeypatch.setattr(learning_module, "_load_base_model", load_base)
    monkeypatch.setattr(publisher_module, "publish_json", publish)
    monkeypatch.setattr(jobs_module, "create_job", create)

    observe_body = {"tenant_id": TENANT, "greenhouse_id": GH, "sequences": [_sequence()]}
    calls = [
        ("/api/learning/observe", observe_body),
        ("/api/learning/jobs/observe", observe_body),
        ("/api/learning/predict", {"tenant_id": TENANT, "sequence": _sequence()}),
    ]
    for path, body in calls:
        resp = await client.post(path, json=body)
        assert resp.status_code == 409, (path, resp.status_code, resp.text)
        # src/api/main.py's HTTPException handler carries the detail as "message".
        assert resp.json()["message"] == LSTM_DISABLED_DETAIL, path

    get_manager.assert_not_called()
    load_base.assert_not_called()
    publish.assert_not_called()
    create.assert_not_called()
    jobs = await db_session.execute(select(func.count(Job.id)))
    assert jobs.scalar() == 0


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_training_consumer_loads_no_model(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.workers.training_consumer as tc

    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", False)
    load_base = MagicMock()
    get_manager = MagicMock()
    monkeypatch.setattr(tc, "_load_base_model", load_base)
    monkeypatch.setattr(tc, "_get_manager", get_manager)
    monkeypatch.setattr(tc, "_manager", None)

    job = await create_job(
        db_session, tenant_id=TENANT, job_type="training_online", total_portions=1,
    )
    msg = OnlineTrainingPortionMessage(
        job_id=job.id,
        tenant_id=TENANT,
        greenhouse_id=GH,
        portion_idx=0,
        portion_count=1,
        sequences=[_sequence()],
    )

    await tc.handle_online_portion(msg, db_session)

    fetched = await get_job(db_session, job.id)
    assert fetched.status == "failed"
    assert fetched.error == LSTM_DISABLED_DETAIL
    assert fetched.finished_at is not None
    load_base.assert_not_called()
    get_manager.assert_not_called()
