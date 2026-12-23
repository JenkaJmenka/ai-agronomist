"""ADR-055 D-B5 / D-B7: the API and worker with ``LSTM_VAE_ENABLED=false``.

- GET /api/live/status passes the new ``disabled`` detector state through.
- POST /api/feedback/mark-anomaly records the verdict but does not feed the
  online learner.

The ``/api/learning/*`` routes and the online-training worker this module also
covered were removed (no caller).
"""

from __future__ import annotations

from typing import AsyncGenerator, List
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.config
from src.api.main import app
from src.api.services import online_learning_manager as manager_module
from src.api.services.orchestrator_registry import clear_orchestrator_cache
from src.config import LATENT_DIM, SEQ_LEN
from src.db.incident_memory import IncidentMemory
from src.db.models import Base
from src.db.session import get_db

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
    monkeypatch.setattr(manager_module, "get_online_learning_manager", spy)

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
