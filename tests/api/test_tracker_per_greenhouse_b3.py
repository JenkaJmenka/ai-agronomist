"""ADR-014 B3 (row 25): EWMA/POT and CUSUM/EMA state keyed per (tenant, greenhouse)."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.comprehensive_pipeline import (
    PIPELINE_PROFILE,
    ComprehensiveInferencePipeline,
)
from src.db.models import Base, LearningState

TENANT = "b3-tenant"


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def _pipeline(tenant_only: bool) -> ComprehensiveInferencePipeline:
    profile = replace(PIPELINE_PROFILE, legacy_tracker_key_tenant_only=tenant_only)
    return ComprehensiveInferencePipeline(detector=MagicMock(), profile=profile)


async def _feed(p: ComprehensiveInferencePipeline, db: AsyncSession, gh: str, level: float) -> float:
    ewma, pot = await p._load_trackers(TENANT, gh, db)
    for i in range(40):
        ewma.update(level + 0.01 * (i % 5))
        pot.update(level + 0.01 * (i % 5))
    await p._save_trackers(TENANT, gh, ewma, pot, db)
    return ewma.get_threshold()


@pytest.mark.asyncio
async def test_two_greenhouses_do_not_share_tracker_state(factory) -> None:
    async with factory() as db:
        p = _pipeline(tenant_only=False)
        low = await _feed(p, db, "gh-a", 0.1)
        high = await _feed(p, db, "gh-b", 0.6)
        assert low != high
        assert (await p._load_trackers(TENANT, "gh-a", db))[0].get_threshold() == low
        assert {(TENANT, "gh-a"), (TENANT, "gh-b")} == set(p._tracker_cache)
        # Legacy flag: one shared slot, the last greenhouse's trackers win.
        q = _pipeline(tenant_only=True)
        await _feed(q, db, "gh-a", 0.1)
        shared = (await q._load_trackers(TENANT, "gh-b", db))[0]
        assert list(q._tracker_cache) == [TENANT] and shared.get_threshold() == low


@pytest.mark.asyncio
async def test_persisted_state_survives_restart_per_greenhouse(factory) -> None:
    async with factory() as db:
        first = _pipeline(tenant_only=False)
        low = await _feed(first, db, "gh-a", 0.1)
        high = await _feed(first, db, "gh-b", 0.6)
        await db.commit()
    async with factory() as db:
        restarted = _pipeline(tenant_only=False)
        assert (await restarted._load_trackers(TENANT, "gh-a", db))[0].get_threshold() == low
        assert (await restarted._load_trackers(TENANT, "gh-b", db))[0].get_threshold() == high


@pytest.mark.asyncio
async def test_legacy_tenant_blob_is_not_copied_to_a_greenhouse(factory) -> None:
    """Backfill rule: a greenhouse with no sub-dict starts cold, not from the tenant blob."""
    async with factory() as db:
        legacy = _pipeline(tenant_only=True)
        trained = await _feed(legacy, db, "gh-a", 0.4)
        await db.commit()
    async with factory() as db:
        p = _pipeline(tenant_only=False)
        ewma, _ = await p._load_trackers(TENANT, "gh-b", db)
        assert ewma.get_threshold() != trained
        row = await db.get(LearningState, TENANT)
        assert "ewma_pot_trackers" in row.state_json  # legacy blob left in place
        await _feed(p, db, "gh-b", 0.4)
        row = await db.get(LearningState, TENANT)
        assert set(row.state_json["by_greenhouse"]) == {"gh-b"}
