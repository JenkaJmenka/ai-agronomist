"""LSTM-only API routes with LSTM_VAE_ENABLED=false (ADR-055 §3, D-B6; task LV-4).

POST /api/inference, POST /api/inference/comprehensive, POST /api/inference/batch,
POST /api/backfill/scores and POST /api/v1/bootstrap/run exist only to run or
train the LSTM-VAE. With the switch off each answers 409 with the shared
detail text before any registry lookup, detector resolution, file read or
training call. With the switch on, the same requests for a tenant with no
model answer their usual status, so the 409 is shown to come from the switch.

The switch is flipped with ``monkeypatch.setattr(src.config,
"LSTM_VAE_ENABLED", ...)``: the routes read it at call time through
``src.api.services.lstm_switch.lstm_enabled``.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

import src.config
from src.api.main import app
from src.api.routes import backfill as backfill_routes
from src.api.routes import inference as inference_routes
from src.api.routes import inference_integrated as integrated_routes
from src.api.services.lstm_switch import LSTM_DISABLED_DETAIL
from src.config import INPUT_DIM, SEQ_LEN
from src.db.session import get_db
from src.models.bootstrap import InsufficientDataError
from src.models.model_registry import ModelRegistry

TENANT = "tenant_lstm_switch_routes"

_SEQUENCE = [[0.5] * INPUT_DIM for _ in range(SEQ_LEN)]
_CSV = (
    b"timestamp,temperature,humidity,co2,light\n"
    b"2026-01-01 00:00:00,22.0,60.0,400.0,100.0\n"
    b"2026-01-01 00:05:00,22.1,60.5,401.0,110.0\n"
)


@dataclass
class Spies:
    get_active_model: AsyncMock
    inference_get_cached_detector: MagicMock
    integrated_resolve_tenant_detector: AsyncMock
    backfill_resolve_tenant_detector: AsyncMock
    cold_start_bootstrap: MagicMock
    pass2_detector: MagicMock


@pytest.fixture
def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def spies():
    """Spy on every model / detector / training entry point of the five routes.

    ``get_active_model`` reports no model (a tenant with nothing deployed); the
    detector resolvers wrap the real functions; the bootstrap engine classes
    are replaced so no training ever runs (Pass 1 raises InsufficientDataError,
    the route's usual 400 for a too-small CSV).
    """
    get_active_model = AsyncMock(return_value=None)
    inference_gcd = MagicMock(wraps=inference_routes.get_cached_detector)
    integrated_rtd = AsyncMock(wraps=integrated_routes.resolve_tenant_detector)
    backfill_rtd = AsyncMock(wraps=backfill_routes.resolve_tenant_detector)
    cold_start = MagicMock()
    cold_start.return_value.run.side_effect = InsufficientDataError("too few rows")
    pass2 = MagicMock()
    with contextlib.ExitStack() as stack:
        stack.enter_context(
            patch.object(ModelRegistry, "get_active_model", new=get_active_model)
        )
        stack.enter_context(
            patch.object(inference_routes, "get_cached_detector", new=inference_gcd)
        )
        stack.enter_context(
            patch.object(integrated_routes, "resolve_tenant_detector", new=integrated_rtd)
        )
        stack.enter_context(
            patch.object(backfill_routes, "resolve_tenant_detector", new=backfill_rtd)
        )
        stack.enter_context(
            patch("src.api.routes.bootstrap.ColdStartBootstrap", new=cold_start)
        )
        stack.enter_context(
            patch("src.api.routes.bootstrap.Pass2BootstrapDetector", new=pass2)
        )
        yield Spies(
            get_active_model=get_active_model,
            inference_get_cached_detector=inference_gcd,
            integrated_resolve_tenant_detector=integrated_rtd,
            backfill_resolve_tenant_detector=backfill_rtd,
            cold_start_bootstrap=cold_start,
            pass2_detector=pass2,
        )


def _set_switch(monkeypatch, enabled: bool) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", enabled)


# ------------------------------ requests ---------------------------------- #


def _post_inference(client: TestClient):
    return client.post(
        "/api/inference",
        json={"tenant_id": TENANT, "greenhouse_id": "gh1", "sequences": [_SEQUENCE]},
    )


def _post_comprehensive(client: TestClient):
    return client.post(
        "/api/inference/comprehensive",
        json={"customer_id": TENANT, "sequence": _SEQUENCE},
    )


def _post_batch(client: TestClient):
    return client.post(
        "/api/inference/batch",
        json={"customer_id": TENANT, "sequences": [_SEQUENCE, _SEQUENCE]},
    )


def _post_backfill(client: TestClient):
    return client.post(
        "/api/backfill/scores",
        json={
            "tenant_id": TENANT,
            "greenhouse_id": "gh1",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )


def _post_bootstrap(client: TestClient):
    return client.post(
        "/api/v1/bootstrap/run",
        data={"tenant_id": TENANT},
        files={"file": ("scada.csv", _CSV, "text/csv")},
    )


def _assert_disabled(response) -> None:
    assert response.status_code == 409, response.text
    # The app-wide HTTPException handler (src/api/main.py) carries the
    # detail as "message".
    assert response.json()["message"] == LSTM_DISABLED_DETAIL


# ------------------------------- switch off ------------------------------- #


def test_disabled_inference_route_answers_409(client, spies, monkeypatch) -> None:
    _set_switch(monkeypatch, False)

    _assert_disabled(_post_inference(client))

    spies.get_active_model.assert_not_called()
    spies.inference_get_cached_detector.assert_not_called()


def test_disabled_comprehensive_routes_answer_409(client, spies, monkeypatch) -> None:
    _set_switch(monkeypatch, False)

    _assert_disabled(_post_comprehensive(client))
    _assert_disabled(_post_batch(client))

    spies.get_active_model.assert_not_called()
    spies.integrated_resolve_tenant_detector.assert_not_called()


def test_disabled_backfill_answers_409(client, spies, monkeypatch) -> None:
    _set_switch(monkeypatch, False)

    _assert_disabled(_post_backfill(client))

    spies.get_active_model.assert_not_called()
    spies.backfill_resolve_tenant_detector.assert_not_called()


def test_disabled_bootstrap_run_answers_409(client, spies, monkeypatch) -> None:
    _set_switch(monkeypatch, False)

    _assert_disabled(_post_bootstrap(client))

    spies.get_active_model.assert_not_called()
    spies.cold_start_bootstrap.assert_not_called()
    spies.pass2_detector.assert_not_called()


# -------------------------------- switch on ------------------------------- #


def test_enabled_routes_do_not_answer_409(client, spies, monkeypatch) -> None:
    """Same five requests, switch on, tenant with no model: the usual statuses.

    /api/inference falls through to a detector for a None checkpoint (patched to a
    random-weight stub by tests/api/conftest.py) and scores; the comprehensive
    routes and backfill find no active model (503); bootstrap Pass 1 reports
    too few rows (400). Each call reaches the code the guard sits in front of.
    """
    _set_switch(monkeypatch, True)

    inference = _post_inference(client)
    assert inference.status_code == 200, inference.text
    spies.inference_get_cached_detector.assert_called_once()

    comprehensive = _post_comprehensive(client)
    batch = _post_batch(client)
    assert comprehensive.status_code == 503, comprehensive.text
    assert batch.status_code == 503, batch.text
    assert spies.integrated_resolve_tenant_detector.await_count == 2

    backfill = _post_backfill(client)
    assert backfill.status_code == 503, backfill.text
    spies.backfill_resolve_tenant_detector.assert_awaited_once()

    bootstrap = _post_bootstrap(client)
    assert bootstrap.status_code == 400, bootstrap.text
    spies.cold_start_bootstrap.assert_called_once()

    assert spies.get_active_model.await_count >= 4
    for response in (inference, comprehensive, batch, backfill, bootstrap):
        assert response.status_code != 409
        assert response.json().get("message") != LSTM_DISABLED_DETAIL
