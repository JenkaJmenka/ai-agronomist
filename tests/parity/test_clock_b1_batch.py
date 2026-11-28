"""ADR-014 B1 remainder: /api/inference/batch accepts per-window end times.

With ``timestamps`` each window is scored at its own event time, so the
night/physics verdict does not depend on the machine clock. Without them the
wall-clock fallback stays exactly as it was.
"""

from __future__ import annotations

import contextlib
import importlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.models.data_utils import SENSOR_RANGES, normalize_data
from tests.parity import _golden_corpus as gc


def _clock(now: datetime) -> type:
    class _At(gc.FrozenDatetime):
        @classmethod
        def now(cls, tz=None):  # noqa: D102
            return now if tz else now.replace(tzinfo=None)

        @classmethod
        def utcnow(cls):  # noqa: D102
            return now.replace(tzinfo=None)

    return _At


@contextlib.contextmanager
def _client(now: datetime, db_file: Path) -> Iterator[TestClient]:
    from src.api.main import app
    from src.api.routes import inference_integrated
    from src.db.session import get_db

    fake = _clock(now)
    stub_model = {
        "model_id": "b1b", "customer_id": "b1b", "model_type": "lstm_vae",
        "checkpoint_path": str(gc.CHECKPOINT), "metrics": {}, "created_at": None,
    }

    async def _db():
        from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
        from sqlalchemy.pool import NullPool

        from src.db.models import Base

        engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)() as s:
            yield s
        await engine.dispose()

    saved = dict(inference_integrated._pipeline_cache)
    inference_integrated._pipeline_cache.clear()
    app.dependency_overrides[get_db] = _db
    try:
        with contextlib.ExitStack() as stack:
            for name in gc._CLOCK_MODULES:
                stack.enter_context(patch.object(importlib.import_module(name), "datetime", fake))
            stack.enter_context(patch(
                "src.models.model_registry.ModelRegistry.get_active_model",
                new=AsyncMock(return_value=stub_model),
            ))
            stack.enter_context(patch("src.live.runtime.LiveRuntime", side_effect=RuntimeError("off")))
            with TestClient(app) as client:
                yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        inference_integrated._pipeline_cache.clear()
        inference_integrated._pipeline_cache.update(saved)


def _night_body() -> tuple[dict[str, Any], str]:
    case = next(c for c in gc.build_corpus() if c.case_id == "night_light")
    seq = normalize_data(case.window_array.astype(np.float32), SENSOR_RANGES).tolist()
    return {"customer_id": "b1b", "greenhouse_id": "default", "sequences": [seq]}, case.window_end.isoformat()


def _physics_rules(client: TestClient, body: dict[str, Any]) -> tuple[Any, ...]:
    resp = client.post("/api/inference/batch", json=body)
    assert resp.status_code == 200, resp.text
    result = resp.json()["results"][0]
    rules = sorted(a["anomaly_type"] for a in result.get("scada_anomalies") or [])
    return result["is_anomaly"], result.get("fault_type"), rules, result.get("physics_validation")


def test_batch_timestamps_make_night_verdict_independent_of_machine_clock(tmp_path: Path) -> None:
    body, end = _night_body()
    noon = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
    night = datetime(2026, 11, 24, 2, 0, tzinfo=timezone.utc)
    with_ts = {**body, "timestamps": [end]}
    with _client(noon, tmp_path / 'a.db') as c:
        at_noon = _physics_rules(c, with_ts)
        no_ts_noon = _physics_rules(c, body)
    with _client(night, tmp_path / 'b.db') as c:
        at_night = _physics_rules(c, with_ts)
        no_ts_night = _physics_rules(c, body)

    assert at_noon == at_night  # event time, not the machine clock
    assert end.startswith("2026-07-03T02:00")
    # Fallback unchanged: no timestamps, the verdict follows the wall clock.
    assert no_ts_noon != no_ts_night
    # The 02:00 event time at a noon clock equals the true-02:00 wall clock.
    assert at_noon == no_ts_night


def test_batch_timestamps_length_mismatch_is_422(tmp_path: Path) -> None:
    body, end = _night_body()
    with _client(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc), tmp_path / 'c.db') as c:
        resp = c.post("/api/inference/batch", json={**body, "timestamps": [end, end]})
    assert resp.status_code == 422
