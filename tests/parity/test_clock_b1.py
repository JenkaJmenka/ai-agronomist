"""ADR-014 step B1: one event-time clock on the live and /api/inference paths.

Two tests, both about the wall clock reaching a decision:

1. Live enrichment reads no wall clock while it scores. Every ``datetime.now``
   in the modules the three paths use is recorded; the only reads allowed are
   result stamps (output metadata, not scoring inputs): ``now`` in
   ``ComprehensiveInferencePipeline._run_with_components`` and, since ADR-014
   B4 runs the rules on every tick, the ``timestamp`` field that
   ``_suppressed_result`` stamps on the rules-only result (the scorer reads
   only the decision from it).
2. ``/api/inference`` stamps each flagged window with its own end, and keeps
   the response-time stamp only for a request without usable timestamps.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import linecache
import sys
from datetime import datetime as _real_datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.parity import _golden_corpus as gc


class _Recorder:
    sites: list[tuple[str, str]] = []


class _RecordingDatetime(_real_datetime):
    @classmethod
    def now(cls, tz=None):  # noqa: D102
        frame = sys._getframe(1)
        line = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
        _Recorder.sites.append((frame.f_code.co_name, line))
        return gc.FROZEN_NOW if tz else gc.FROZEN_NOW.replace(tzinfo=None)

    @classmethod
    def utcnow(cls):  # noqa: D102
        _Recorder.sites.append((sys._getframe(1).f_code.co_name, "utcnow"))
        return gc.FROZEN_NOW.replace(tzinfo=None)


def test_live_enrichment_reads_no_wall_clock_for_scoring(tmp_path: Path) -> None:
    from src.api.services.detector_cache import get_cached_detector

    _Recorder.sites = []
    # heat_excursion still starts the explain run (a live episode from the
    # limits check, temperature_out_of_range). night_light was the probe while
    # the nocturnal-light rule existed; it is quiet since T-PV-3 (ADR-101 C4).
    case = next(c for c in gc.build_corpus() if c.case_id == "heat_excursion")
    detector = get_cached_detector(str(gc.CHECKPOINT))
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'b1.db'}"

    async def _go() -> dict[str, Any]:
        from src.db.models import Base

        engine = create_async_engine(db_url, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        spy = gc._PipelineSpy()
        try:
            with patch("src.db.session.AsyncSessionLocal", factory), spy.installed():
                return await gc._run_live(case, detector, spy)
        finally:
            await engine.dispose()

    with contextlib.ExitStack() as stack:
        for name in gc._CLOCK_MODULES:
            stack.enter_context(patch.object(importlib.import_module(name), "datetime", _RecordingDatetime))
        record = asyncio.run(_go())

    assert record["enrichment"]["ran"] is True
    # The explain run got the data's own time (the window end, July), not the
    # frozen wall clock (November).
    assert record["enrichment_got_timestamp"] is True
    assert record["enrichment_sequence_timestamp"] == case.window_end.isoformat()
    assert case.window_end.isoformat() != gc.FROZEN_NOW.isoformat()
    stamps = {
        ("_run_with_components", "now = datetime.now(timezone.utc)"),
        # ADR-014 B4: run_rules builds its result on _suppressed_result.
        ("_suppressed_result", "timestamp=datetime.now(timezone.utc).isoformat(),"),
    }
    assert [s for s in _Recorder.sites if s not in stamps] == []


def test_inference_stamps_each_flagged_window_with_its_own_end() -> None:
    from fastapi.testclient import TestClient

    from src.api.main import app
    from src.db.session import get_db

    ends = ["2026-07-02T12:00:00Z", "2026-07-02T12:05:00Z", "2026-07-02T12:10:00Z"]
    detector = MagicMock()
    detector.predict_batch_enriched.return_value = (
        np.array([1e6, 0.0, 1e6]), [[0.0] * 8] * 3, [0.0] * 3,
    )
    sequences = np.full((3, 20, 4), 0.5).tolist()
    body = {"tenant_id": "b1-clock", "greenhouse_id": "default", "sequences": sequences}

    async def _db():
        yield MagicMock()

    app.dependency_overrides[get_db] = _db
    try:
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch(
                "src.models.model_registry.ModelRegistry.get_active_model",
                new=AsyncMock(return_value=None),
            ))
            stack.enter_context(patch("src.api.routes.inference.resolve_checkpoint", new=AsyncMock(return_value=None)))
            stack.enter_context(patch("src.api.routes.inference.get_cached_detector", return_value=detector))
            stack.enter_context(patch("src.live.runtime.LiveRuntime", side_effect=RuntimeError("off")))
            with TestClient(app) as client:
                with_ts = client.post("/api/inference", json={**body, "timestamps": ends})
                without = client.post("/api/inference", json=body)
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert with_ts.status_code == 200, with_ts.text
    flagged = with_ts.json()["high_anomalies"]
    assert [(h["sequence_index"], h["timestamp"]) for h in flagged] == [(0, ends[0]), (2, ends[2])]
    # No timestamps: the response-time fallback, kept and documented.
    assert without.status_code == 200, without.text
    assert all(h["timestamp"] not in ends for h in without.json()["high_anomalies"])
