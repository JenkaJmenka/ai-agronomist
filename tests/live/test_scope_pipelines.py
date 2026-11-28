"""ADR-014 B2: one long-lived scorer pipeline per live scope."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from src.api.services.comprehensive_pipeline import ComprehensiveInferencePipeline
from src.live import scope_pipelines
from src.live.enrichment import EnrichmentRunner
from src.live.runtime import LiveRuntime
from src.live.scope_control import clear_all_suppressed_scopes

TS = datetime(2026, 7, 2, 12, 0, tzinfo=timezone.utc)


class _Resolver:
    def __init__(self, detector: object) -> None:
        self._detector = detector

    async def resolve(self) -> object:
        return self._detector


@pytest.fixture(autouse=True)
def _clean_state():
    scope_pipelines.clear_scope_pipelines()
    clear_all_suppressed_scopes()
    yield
    scope_pipelines.clear_scope_pipelines()
    clear_all_suppressed_scopes()


@asynccontextmanager
async def _fake_session():
    yield MagicMock()


async def _episode(runner: EnrichmentRunner, seen: list) -> None:
    async def _run(self, **_kwargs):
        seen.append(self)
        return {}

    hub_publish = runner._hub.publish
    with patch("src.db.session.AsyncSessionLocal", _fake_session), patch.object(
        ComprehensiveInferencePipeline, "run", _run
    ):
        await runner._run_enrichment(
            np.full((20, 4), 25.0, dtype=np.float32), "seq", sequence_timestamp=TS
        )
    assert hub_publish.called


def _runner(tenant: str, gh: str, detector: object) -> EnrichmentRunner:
    hub = MagicMock()

    async def _pub(*_a, **_k):
        return None

    hub.publish = MagicMock(side_effect=_pub)
    return EnrichmentRunner(
        tenant_id=tenant, greenhouse_id=gh, hub=hub, resolver=_Resolver(detector)
    )


@pytest.mark.asyncio
async def test_state_persists_across_two_episodes_in_one_scope() -> None:
    detector = object()
    runner = _runner("t", "g", detector)
    seen: list = []
    await _episode(runner, seen)
    seen[0]._cusum_cache[("t", "g")] = sentinel = object()
    await _episode(runner, seen)
    assert seen[0] is seen[1]
    assert seen[1]._cusum_cache[("t", "g")] is sentinel


@pytest.mark.asyncio
async def test_two_scopes_do_not_share_state() -> None:
    detector = object()
    seen: list = []
    await _episode(_runner("t", "g1", detector), seen)
    await _episode(_runner("t", "g2", detector), seen)
    assert seen[0] is not seen[1]
    assert seen[0]._cusum_cache is not seen[1]._cusum_cache
    assert seen[0]._diurnal_profiles_cache is not seen[1]._diurnal_profiles_cache


@pytest.mark.asyncio
async def test_scope_stop_evicts_only_that_scope() -> None:
    detector = object()
    seen: list = []
    await _episode(_runner("t", "g1", detector), seen)
    await _episode(_runner("t", "g2", detector), seen)
    runtime = LiveRuntime(hub=MagicMock(), scopes=[], batcher=None)
    await runtime.stop_scope("t", "g1")
    assert not scope_pipelines.has_scope_pipeline("t", "g1")
    assert scope_pipelines.has_scope_pipeline("t", "g2")
    # A new episode after restart starts from a fresh pipeline.
    await _episode(_runner("t", "g1", detector), seen)
    assert seen[2] is not seen[0]
