"""A broken ``src.live.scoring`` import fails the scope build.

It used to be caught, and every configured scope ran unscored with only a
warning in the log: live anomaly detection off, runtime looking healthy.
"""

from __future__ import annotations

import sys
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis

from src.live.hub import LiveHub
from src.live.runtime_builder import build_scopes_from_config
from tests.live.conftest import _safe_redis_close

_SCOPE = "ff_tenant:ff_gh"


@pytest_asyncio.fixture
async def hub() -> AsyncGenerator[LiveHub, None]:
    client = FakeRedis()
    yield LiveHub(redis_client=client, block_ms=10)
    await _safe_redis_close(client)


@pytest.fixture(autouse=True)
def _one_mock_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", True)
    monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_SCOPES", _SCOPE)
    monkeypatch.setattr("src.live.runtime_builder.LIVE_PERSIST_ENABLED", False)
    monkeypatch.setattr("src.live.runtime_builder.LIVE_SOURCES_JSON", "")


def test_scoring_module_imports() -> None:
    from src.live.scoring import LiveScorer

    assert callable(LiveScorer)


async def test_broken_scoring_import_fails_the_build(
    hub: LiveHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    # None in sys.modules makes `from src.live.scoring import ...` raise.
    monkeypatch.setitem(sys.modules, "src.live.scoring", None)
    with pytest.raises(ImportError):
        build_scopes_from_config(hub)


async def test_build_attaches_a_real_scorer(hub: LiveHub) -> None:
    from src.live.scoring import LiveScorer

    scopes, _batcher = build_scopes_from_config(hub)
    assert len(scopes) == 1
    assert isinstance(scopes[0].scorer, LiveScorer)
