"""B4 follow-up: the rules-every-tick CPU work runs off the event loop.

``run_rules`` drives the rule stage in one worker thread; the DB lookups the
stage needs are awaited on the loop. These tests pin that split and that the
offload changes no result.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
import pytest_asyncio

from src.api.services import comprehensive_pipeline as cp
from src.api.services import scoring_history


@pytest_asyncio.fixture
async def session_factory(tmp_path: Path):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from src.db.models import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'off.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def _kwargs(case: Any, tenant: str, session: Any) -> dict[str, Any]:
    from src.models.data_utils import SENSOR_RANGES, normalize_data

    sequence = normalize_data(case.window_array.astype(np.float32), SENSOR_RANGES).tolist()
    return dict(
        customer_id=tenant, sequence=sequence, db=session, greenhouse_id="gh",
        sequence_timestamp=case.window_end.isoformat(),
    )


@pytest.mark.asyncio
async def test_offloaded_run_rules_equals_on_loop_run_on_golden_windows(session_factory) -> None:
    """Same result dict (bar the wall-clock stamp) with and without the thread hop."""
    from src.api.services.detector_cache import get_cached_detector
    from tests.parity._golden_corpus import CHECKPOINT, build_corpus

    detector = get_cached_detector(str(CHECKPOINT))
    flagged = {}
    async with session_factory() as session:
        for case in build_corpus():
            results = []
            for mode, drive in (("thread", cp._drive_in_thread), ("loop", cp._drive_on_loop)):
                pipeline = cp.ComprehensiveInferencePipeline(
                    detector=detector, profile=cp.PIPELINE_PROFILE
                )
                with patch.object(cp, "_drive_in_thread", drive):
                    result = await pipeline.run_rules(
                        **_kwargs(case, f"off-{mode}-{case.case_id}", session)
                    )
                results.append({k: v for k, v in dict(result).items() if k != "timestamp"})
            assert results[0] == results[1], case.case_id
            flagged[case.case_id] = results[0]["is_anomaly"]
    assert not flagged["clean_day"] and flagged["stuck"] and flagged["oob"]


@pytest.mark.asyncio
async def test_rule_votes_run_in_one_worker_thread_and_lookups_on_the_loop(session_factory) -> None:
    """One hop per call: detectors off the loop thread, DB lookups on it."""
    from src.api.services.detector_cache import get_cached_detector
    from tests.parity._golden_corpus import CHECKPOINT, build_corpus

    loop_thread = threading.get_ident()
    vote_threads: set[int] = set()
    lookup_threads: set[int] = set()
    real_noise, real_scaler = cp.noise_vote, scoring_history.load_seasonal_scaler

    def noise_probe(*args: Any, **kwargs: Any) -> Any:
        vote_threads.add(threading.get_ident())
        return real_noise(*args, **kwargs)

    async def scaler_probe(*args: Any, **kwargs: Any) -> Any:
        lookup_threads.add(threading.get_ident())
        return await real_scaler(*args, **kwargs)

    hops = []
    real_to_thread = asyncio.to_thread

    async def counting_to_thread(*args: Any, **kwargs: Any) -> Any:
        hops.append(1)
        return await real_to_thread(*args, **kwargs)

    case = build_corpus()[0]
    pipeline = cp.ComprehensiveInferencePipeline(
        detector=get_cached_detector(str(CHECKPOINT)), profile=cp.PIPELINE_PROFILE
    )
    with (
        patch.object(cp, "noise_vote", noise_probe),
        patch.object(scoring_history, "load_seasonal_scaler", scaler_probe),
        patch.object(cp.asyncio, "to_thread", counting_to_thread),
    ):
        async with session_factory() as session:
            await pipeline.run_rules(**_kwargs(case, "off-threads", session))

    assert vote_threads and loop_thread not in vote_threads
    assert lookup_threads == {loop_thread}
    assert len(hops) == 1


@pytest.mark.asyncio
async def test_physics_only_verdict_carries_the_channels_physics_found(session_factory) -> None:
    """A physics-only rules result names the implicated channel, not ``[]``."""
    from src.api.services.detector_cache import get_cached_detector
    from tests.parity._golden_corpus import CHECKPOINT, build_corpus

    detector = get_cached_detector(str(CHECKPOINT))
    expected = {"night_light": ["light"], "heat_excursion": ["temperature"]}
    async with session_factory() as session:
        for case in build_corpus():
            if case.case_id not in expected:
                continue
            pipeline = cp.ComprehensiveInferencePipeline(
                detector=detector, profile=cp.PIPELINE_PROFILE
            )
            result = await pipeline.run_rules(**_kwargs(case, f"phys-{case.case_id}", session))
            assert result["is_anomaly"] and result["fault_type"] == "spike_fault", case.case_id
            assert result["detector_scores"] == {}, case.case_id  # no rule vote: physics only
            assert result["affected_sensors"] == expected[case.case_id], case.case_id
