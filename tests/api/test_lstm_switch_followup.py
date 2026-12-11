"""ADR-059 (LV-5 review notes) with ``LSTM_VAE_ENABLED`` switched on and off.

- D1: POST /api/models/{tenant}/train answers 409 while the switch is off; the
  retrain worker fails a claimed job without loading a model and leaves a
  finished job alone on redelivery.
- D2: the online-portion worker's disabled guard runs after the redelivery
  check, so a recorded portion never rewrites a completed job.
- D3: one ``LSTM_DISABLED_REASON`` object, defined in ``src.config``.
- D4: the ``detector_state`` description names ``disabled``.
- The enabled side of ``finalize_scores``: with the switch on, a file with no
  LSTM window still calibrates (LV-2 mutant 4).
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
from src.api.schemas.live import LiveStatusResponse
from src.api.services import lstm_switch
from src.api.services import upload_portions
from src.api.services.lstm_switch import LSTM_DISABLED_DETAIL
from src.config import SEQ_LEN
from src.db.jobs import create_job, get_job, record_portion_result, set_job_result
from src.db.models import Base, Job
from src.db.session import get_db
from src.models.model_registry import ModelRegistry
from src.models.scoring.stream_stages import UploadStreamState
from src.mq.schemas import OnlineTrainingPortionMessage, RetrainJobMessage

TENANT = "lv7_tenant"
GH = "gh_lv7"


def _set_switch(monkeypatch: pytest.MonkeyPatch, enabled: bool) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", enabled)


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
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)


async def _job_count(db: AsyncSession) -> int:
    result = await db.execute(select(func.count(Job.id)))
    return int(result.scalar() or 0)


# ---------------------------------------------------------------------------
# D1: the train route
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_train_route_answers_409(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_switch(monkeypatch, False)
    get_active = AsyncMock(return_value=None)
    create = AsyncMock()
    publish = AsyncMock()
    monkeypatch.setattr(ModelRegistry, "get_active_model", get_active)
    monkeypatch.setattr(jobs_module, "create_job", create)
    monkeypatch.setattr(publisher_module, "publish_json", publish)

    resp = await client.post(f"/api/models/{TENANT}/train")

    assert resp.status_code == 409, resp.text
    # src/api/main.py's HTTPException handler carries the detail as "message".
    assert resp.json()["message"] == LSTM_DISABLED_DETAIL
    get_active.assert_not_called()
    create.assert_not_called()
    publish.assert_not_called()
    assert await _job_count(db_session) == 0


@pytest.mark.asyncio
async def test_enabled_train_route_still_queues(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_switch(monkeypatch, True)
    publish = AsyncMock()
    monkeypatch.setattr(publisher_module, "publish_json", publish)

    resp = await client.post(f"/api/models/{TENANT}/train")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "started"
    assert body["job_id"]
    publish.assert_called_once()
    assert await _job_count(db_session) == 1


# ---------------------------------------------------------------------------
# D1: the retrain worker
# ---------------------------------------------------------------------------


def _spy_retrain_loading(monkeypatch: pytest.MonkeyPatch):
    from src.workers import retrain_consumer

    resolve = AsyncMock(return_value=None)
    learner_cls = MagicMock()
    monkeypatch.setattr(retrain_consumer, "resolve_checkpoint", resolve)
    monkeypatch.setattr(retrain_consumer, "TransferLearner", learner_cls)
    return retrain_consumer, resolve, learner_cls


@pytest.mark.asyncio
async def test_disabled_retrain_worker_fails_job_without_training(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_switch(monkeypatch, False)
    retrain_consumer, resolve, learner_cls = _spy_retrain_loading(monkeypatch)
    job = await create_job(db_session, tenant_id=TENANT, job_type="training_retrain")
    assert job.status == "pending"

    await retrain_consumer.handle_retrain_job(
        RetrainJobMessage(job_id=job.id, tenant_id=TENANT), db_session
    )

    fetched = await get_job(db_session, job.id)
    assert fetched.status == "failed"
    assert fetched.error == LSTM_DISABLED_DETAIL
    assert fetched.finished_at is not None
    resolve.assert_not_called()
    learner_cls.assert_not_called()


@pytest.mark.asyncio
async def test_disabled_retrain_redelivery_keeps_finished_job(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_switch(monkeypatch, False)
    retrain_consumer, resolve, learner_cls = _spy_retrain_loading(monkeypatch)
    job = await create_job(db_session, tenant_id=TENANT, job_type="training_retrain")
    await set_job_result(
        db_session, job.id, status="completed", result={"registered": False}
    )
    assert (await get_job(db_session, job.id)).status == "completed"

    await retrain_consumer.handle_retrain_job(
        RetrainJobMessage(job_id=job.id, tenant_id=TENANT), db_session
    )

    fetched = await get_job(db_session, job.id)
    assert fetched.status == "completed"
    assert fetched.error is None
    resolve.assert_not_called()
    learner_cls.assert_not_called()


# ---------------------------------------------------------------------------
# D2: the online-portion worker
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_online_redelivery_keeps_completed_job(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.workers.training_consumer as tc

    load_base = MagicMock()
    get_manager = MagicMock()
    monkeypatch.setattr(tc, "_load_base_model", load_base)
    monkeypatch.setattr(tc, "_get_manager", get_manager)
    monkeypatch.setattr(tc, "_manager", None)

    job = await create_job(
        db_session, tenant_id=TENANT, job_type="training_online", total_portions=1,
    )
    recorded = await record_portion_result(
        db_session, job_id=job.id, portion_idx=0, status="completed",
        result={"observed": 1},
    )
    assert recorded is True
    await set_job_result(db_session, job.id, status="completed", result={"observed": 1})
    assert (await get_job(db_session, job.id)).status == "completed"

    _set_switch(monkeypatch, False)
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
    assert fetched.status == "completed"
    assert fetched.error is None
    load_base.assert_not_called()
    get_manager.assert_not_called()


# ---------------------------------------------------------------------------
# finalize_scores, the enabled side of the zero-window branch
# ---------------------------------------------------------------------------


def _no_window_portions() -> tuple[list[upload_portions.PortionScores], UploadStreamState]:
    """Two portions that scored no LSTM window (too few rows, no detector output)."""
    portions = [
        upload_portions.PortionScores(rows_processed=5),
        upload_portions.PortionScores(rows_processed=3),
    ]
    assert all(not p.scores for p in portions)
    return portions, UploadStreamState.initial(SEQ_LEN, [])


def test_enabled_finalize_without_windows_calibrates(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = MagicMock(return_value=(0.5, "spy"))
    monkeypatch.setattr(upload_portions, "_calibrate_upload_threshold", spy)

    _set_switch(monkeypatch, True)
    portions, state = _no_window_portions()
    on_response, _, _ = upload_portions.finalize_scores(
        portions, tenant_id=TENANT, greenhouse_id=GH, imputed_channels=[], state=state,
    )
    spy.assert_called_once()
    assert len(spy.call_args.args[0]) == 0
    assert on_response.threshold_method == "spy"
    assert on_response.threshold_method != "lstm_disabled"
    assert on_response.threshold_used == 0.5

    spy.reset_mock()
    _set_switch(monkeypatch, False)
    portions, state = _no_window_portions()
    off_response, _, _ = upload_portions.finalize_scores(
        portions, tenant_id=TENANT, greenhouse_id=GH, imputed_channels=[], state=state,
    )
    spy.assert_not_called()
    assert off_response.threshold_method == "lstm_disabled"
    assert off_response.threshold_used == 0.0


# ---------------------------------------------------------------------------
# D3 and D4
# ---------------------------------------------------------------------------


def test_disabled_reason_is_one_constant() -> None:
    assert lstm_switch.LSTM_DISABLED_REASON is src.config.LSTM_DISABLED_REASON
    assert src.config.LSTM_DISABLED_REASON == "lstm_disabled"
    # CPython interns identifier-like literals, so a second "lstm_disabled"
    # literal in lstm_switch.py would also pass the identity check above.
    # Check that the module binds the config attribute and has no literal.
    import inspect

    source = inspect.getsource(lstm_switch)
    assert "LSTM_DISABLED_REASON = src.config.LSTM_DISABLED_REASON" in source
    assert '"lstm_disabled"' not in source
    assert "'lstm_disabled'" not in source


def test_live_status_description_names_disabled() -> None:
    description = LiveStatusResponse.model_fields["detector_state"].description
    assert description is not None
    assert "'disabled'" in description
    assert "LSTM_VAE_ENABLED=false" in description
