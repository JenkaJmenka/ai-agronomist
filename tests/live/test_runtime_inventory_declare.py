"""LiveRuntime declares the scope's source channels on connect (ADR-026 §5.2)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.live.runtime import LiveRuntime
from src.live.runtime_builder import ScopeContext

_T, _G = "decl_t", "decl_g"


class _Connector:
    def __init__(self, source_id: str, channels: list[str]) -> None:
        self.config = SimpleNamespace(source_id=source_id, channels=channels)


async def _idle(*_a, **_k) -> None:
    await asyncio.sleep(3600)


class _Merger:
    run = staticmethod(_idle)


def _runtime() -> LiveRuntime:
    scope = ScopeContext(
        tenant_id=_T,
        greenhouse_id=_G,
        connectors=[
            _Connector("a", ["temperature", "co2"]),
            _Connector("b", ["humidity", "co2"]),
        ],
        merger=_Merger(),
        scorer=None,
    )
    return LiveRuntime(hub=None, scopes=[scope], batcher=None)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


async def _run(rt: LiveRuntime):
    scope = rt._scopes_by_key[(_T, _G)]
    with patch("src.live.runtime.run_connector", _idle):
        result = await rt._start_scope_locked(scope)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return result


async def _cleanup(rt: LiveRuntime) -> None:
    for tasks in rt._scope_tasks.values():
        for t in tasks:
            t.cancel()
    await asyncio.gather(
        *(t for ts in rt._scope_tasks.values() for t in ts), return_exceptions=True
    )


async def test_start_scope_declares_source_channels() -> None:
    rt = _runtime()
    mock = AsyncMock()
    try:
        with patch("src.api.services.site_inventory.declare_live_channels", mock):
            assert await _run(rt) is True
        mock.assert_awaited_once_with(_T, _G, ["co2", "humidity", "temperature", "vpd"])
    finally:
        await _cleanup(rt)


async def test_start_scope_survives_declare_failure() -> None:
    rt = _runtime()
    mock = AsyncMock(side_effect=RuntimeError("db down"))
    try:
        with patch("src.api.services.site_inventory.declare_live_channels", mock):
            assert await _run(rt) is True
        assert rt._scope_tasks[(_T, _G)]
        mock.assert_awaited_once()
    finally:
        await _cleanup(rt)


async def test_no_declare_when_disabled(monkeypatch) -> None:
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "false")
    rt = _runtime()
    mock = AsyncMock()
    try:
        with patch("src.api.services.site_inventory.declare_live_channels", mock):
            assert await _run(rt) is True
        mock.assert_not_called()
    finally:
        await _cleanup(rt)


async def test_second_start_scope_does_not_redeclare() -> None:
    rt = _runtime()
    mock = AsyncMock()
    try:
        with patch("src.api.services.site_inventory.declare_live_channels", mock):
            assert await _run(rt) is True
            assert await _run(rt) is False
        assert mock.await_count == 1
    finally:
        await _cleanup(rt)


# ---------------------------------------------------------------------------
# ADR-028 §4 (review N4): fire-and-forget tasks are held until they finish.
# ---------------------------------------------------------------------------


def _gated(started: asyncio.Event, release: asyncio.Event):
    async def _wait(*_a, **_k) -> None:
        started.set()
        await release.wait()

    return _wait


async def _finish(rt: LiveRuntime, release: asyncio.Event) -> None:
    release.set()
    held = list(rt._background_tasks)
    await asyncio.gather(*held, return_exceptions=True)
    # Done-callbacks run on the next loop iteration after completion.
    await asyncio.sleep(0)


class _StubScorer:
    def __init__(self) -> None:
        self.seeding_started = 0

    def mark_seeding_started(self) -> None:
        self.seeding_started += 1


async def test_declare_task_is_held_until_done() -> None:
    rt = _runtime()
    started, release = asyncio.Event(), asyncio.Event()
    try:
        with patch(
            "src.api.services.site_inventory.declare_live_channels",
            _gated(started, release),
        ):
            assert await _run(rt) is True
        assert started.is_set()
        held = list(rt._background_tasks)
        assert len(held) == 1
        assert held[0].get_name() == f"declare_channels_{_T}_{_G}"
        assert not held[0].done()

        await _finish(rt, release)
        assert held[0].done()
        assert rt._background_tasks == set()
    finally:
        release.set()
        for t in list(rt._background_tasks):
            t.cancel()
        await _cleanup(rt)


async def test_seed_task_is_held_until_done(monkeypatch) -> None:
    # Keep the declaration task out so the seed task is the only one held.
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "false")
    rt = _runtime()
    scorer = _StubScorer()
    rt._scopes_by_key[(_T, _G)].scorer = scorer
    started, release = asyncio.Event(), asyncio.Event()
    try:
        with patch("src.live.ring_seed.seed_scorer", _gated(started, release)):
            assert await _run(rt) is True
        assert scorer.seeding_started == 1
        assert started.is_set()
        held = list(rt._background_tasks)
        assert len(held) == 1
        assert held[0].get_name() == f"seed_ring_{_T}_{_G}"
        assert not held[0].done()

        await _finish(rt, release)
        assert held[0].done()
        assert rt._background_tasks == set()
    finally:
        release.set()
        for t in list(rt._background_tasks):
            t.cancel()
        await _cleanup(rt)
