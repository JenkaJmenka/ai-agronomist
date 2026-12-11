"""wipe_tenant_data deletes F2 channel-mapping runs and proposals of its scope (ADR-041 section 5.7).

site_channels are deliberately not wiped; neighbouring greenhouses and tenants
are untouched. SQLite runs without PRAGMA foreign_keys, so the proposal rows
survive a run delete unless the wipe deletes them explicitly.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import tenant_data_wipe
from src.api.services.tenant_data_wipe import wipe_tenant_data
from src.db.models import Base, ChannelMappingProposal, ChannelMappingRun, SiteChannel

TENANT, OTHER_TENANT = "t_cm", "t_cm_other"
GH, OTHER_GH = "gh_cm", "gh_cm_other"
_SCOPES = ((TENANT, GH), (TENANT, OTHER_GH), (OTHER_TENANT, GH))


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
def no_side_effects(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    suppressed: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "src.live.scope_control.suppress_live_scope",
        lambda tenant_id, greenhouse_id: suppressed.append((tenant_id, greenhouse_id)),
    )

    async def _no_cache(context: object) -> bool:
        return False

    async def _no_stream(tenant_id: str, greenhouse_id: str, context: object) -> bool:
        return False

    monkeypatch.setattr(tenant_data_wipe, "invalidate_response_cache", _no_cache)
    monkeypatch.setattr(tenant_data_wipe, "_clear_live_stream", _no_stream)
    return suppressed


async def _seed(db: AsyncSession) -> None:
    for i, (tenant, gh) in enumerate(_SCOPES):
        run_id = f"run{i}"
        db.add(
            ChannelMappingRun(
                id=run_id,
                tenant_id=tenant,
                greenhouse_id=gh,
                status="done",
                requested_by="op",
                channel_keys=["temp_1", "rh_1"],
            )
        )
        await db.flush()
        for key in ("temp_1", "rh_1"):
            db.add(
                ChannelMappingProposal(
                    run_id=run_id,
                    tenant_id=tenant,
                    greenhouse_id=gh,
                    channel_key=key,
                    status="proposed",
                    confidence="medium",
                )
            )
        db.add(
            SiteChannel(
                tenant_id=tenant,
                greenhouse_id=gh,
                channel_key="temp_1",
                status="measured",
            )
        )
    await db.commit()


async def _scopes(
    db: AsyncSession, model: type[ChannelMappingRun] | type[ChannelMappingProposal]
) -> list[tuple[str, str]]:
    rows = (await db.execute(select(model.tenant_id, model.greenhouse_id))).all()
    return sorted((r[0], r[1]) for r in rows)


@pytest.mark.asyncio
async def test_wipe_deletes_channel_mapping_of_scope_only(
    db: AsyncSession, no_side_effects: list[tuple[str, str]]
) -> None:
    await _seed(db)
    # Seed sanity: every scope has one run and two proposals before the wipe.
    assert await _scopes(db, ChannelMappingRun) == sorted(_SCOPES)
    assert len(await _scopes(db, ChannelMappingProposal)) == 6

    result = await wipe_tenant_data(db, None, TENANT, GH)

    assert result["cleared"] is True
    assert no_side_effects == [(TENANT, GH)]
    kept = sorted(((TENANT, OTHER_GH), (OTHER_TENANT, GH)))
    assert await _scopes(db, ChannelMappingRun) == kept
    assert await _scopes(db, ChannelMappingProposal) == sorted(kept * 2)
    proposal_runs = (await db.execute(select(ChannelMappingProposal.run_id))).scalars().all()
    assert "run0" not in proposal_runs
    # site_channels are not wiped, in any scope.
    assert await _scopes(db, SiteChannel) == sorted(_SCOPES)
