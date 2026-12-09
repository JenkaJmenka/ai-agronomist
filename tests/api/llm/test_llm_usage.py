"""Per-tenant daily LLM call counter (ADR-031 section 4, review-f1 S6)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm.usage import calls_today, release_call, reserve_call
from src.db.models import Base, LlmDailyUsage

TENANT = "tenant_a"
OTHER = "tenant_b"
NOW = datetime(2026, 12, 1, 23, 30, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'usage.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(factory):
    async with factory() as session:
        yield session


async def _rows(factory) -> dict[tuple[str, date], int]:
    async with factory() as s:
        return {(r.tenant_id, r.day): r.calls for r in (await s.execute(select(LlmDailyUsage))).scalars()}


async def _count(factory, tenant=TENANT, now=NOW) -> int:
    async with factory() as s:
        return await calls_today(s, tenant_id=tenant, now=now)


async def test_reserve_until_cap_then_refused(db, factory):
    got = [await reserve_call(db, tenant_id=TENANT, cap=2, now=NOW) for _ in range(3)]
    await db.commit()
    assert got == [True, True, False]
    assert await _count(factory) == 2
    assert await _rows(factory) == {(TENANT, NOW.date()): 2}


async def test_zero_or_negative_cap_refuses_without_row(db, factory):
    assert await reserve_call(db, tenant_id=TENANT, cap=0, now=NOW) is False
    assert await reserve_call(db, tenant_id=TENANT, cap=-1, now=NOW) is False
    await db.commit()
    assert await _rows(factory) == {}
    assert await _count(factory) == 0


async def test_tenants_are_independent(db, factory):
    assert await reserve_call(db, tenant_id=TENANT, cap=1, now=NOW) is True
    assert await reserve_call(db, tenant_id=TENANT, cap=1, now=NOW) is False
    # The other tenant's cap is untouched by the first tenant's spent cap.
    assert await reserve_call(db, tenant_id=OTHER, cap=1, now=NOW) is True
    await db.commit()
    assert await _count(factory, TENANT) == 1
    assert await _count(factory, OTHER) == 1
    async with factory() as s:
        await release_call(s, tenant_id=OTHER, now=NOW)
        await s.commit()
    assert await _count(factory, TENANT) == 1
    assert await _count(factory, OTHER) == 0


async def test_new_utc_day_starts_at_zero(db, factory):
    assert await reserve_call(db, tenant_id=TENANT, cap=1, now=NOW) is True
    assert await reserve_call(db, tenant_id=TENANT, cap=1, now=NOW) is False
    tomorrow = NOW + timedelta(days=1)
    assert await reserve_call(db, tenant_id=TENANT, cap=1, now=tomorrow) is True
    await db.commit()
    assert await _count(factory, now=tomorrow) == 1
    assert await _rows(factory) == {(TENANT, NOW.date()): 1, (TENANT, tomorrow.date()): 1}


async def test_utc_day_of_an_aware_non_utc_now(db, factory):
    # 23:30 UTC on Dec 1 is already Dec 2 in UTC+2: the day must be the UTC date.
    local = NOW.astimezone(timezone(timedelta(hours=2)))
    assert local.date() != NOW.date()
    assert await reserve_call(db, tenant_id=TENANT, cap=5, now=local) is True
    await db.commit()
    assert await _rows(factory) == {(TENANT, NOW.date()): 1}


async def test_release_lowers_and_never_goes_below_zero(db, factory):
    for _ in range(2):
        assert await reserve_call(db, tenant_id=TENANT, cap=5, now=NOW) is True
    await db.commit()
    await release_call(db, tenant_id=TENANT, now=NOW)
    await db.commit()
    assert await _count(factory) == 1
    for _ in range(3):
        await release_call(db, tenant_id=TENANT, now=NOW)
    await db.commit()
    assert await _count(factory) == 0
    assert await _rows(factory) == {(TENANT, NOW.date()): 0}
    # Release with no row at all creates nothing.
    await release_call(db, tenant_id=OTHER, now=NOW)
    await db.commit()
    assert (OTHER, NOW.date()) not in await _rows(factory)


async def test_reserve_does_not_commit(db, factory):
    assert await reserve_call(db, tenant_id=TENANT, cap=5, now=NOW) is True
    assert await calls_today(db, tenant_id=TENANT, now=NOW) == 1  # visible in its own transaction
    await db.rollback()
    assert await _count(factory) == 0
    assert await _rows(factory) == {}
