"""Site detector store (ADR-030 section 5) and its share of the tenant wipe."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.site_detector_store import (
    get_detector_states,
    list_episodes,
    set_evaluated_to,
    upsert_detector_state,
    upsert_episodes,
)
from src.api.services.site_detector_mutes import muted_detector_ids, set_detector_mute
from src.api.services.tenant_data_wipe import wipe_tenant_data
from src.db.models import (
    Base,
    SiteDetector,
    SiteDetectorEpisode,
    SiteDetectorEvent,
    SiteDetectorMute,
)
from src.models.site_detection.contracts import Episode

TENANT, OTHER = "t_sd", "t_sd_other"
GH, OTHER_GH = "gh_sd", "gh_sd_other"
DET, BIND = "flatline", "temp_in"
T0 = pd.Timestamp("2026-03-01T00:00:00Z")
H = pd.Timedelta(hours=1)


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


async def _state(db, state, *, tenant=TENANT, gh=GH, binding=BIND, reason=None, **kw) -> bool:
    return await upsert_detector_state(
        db,
        tenant_id=tenant,
        greenhouse_id=gh,
        detector_id=DET,
        binding_key=binding,
        state=state,
        reason=reason,
        channels=["temp_1"],
        **kw,
    )


async def _events(db, tenant=TENANT, gh=GH) -> list[SiteDetectorEvent]:
    rows = await db.execute(
        select(SiteDetectorEvent)
        .where(SiteDetectorEvent.tenant_id == tenant, SiteDetectorEvent.greenhouse_id == gh)
        .order_by(SiteDetectorEvent.id)
    )
    return list(rows.scalars().all())


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


def _ep(onset_h=0, end_h=None, ongoing=True, evidence=None) -> Episode:
    return Episode(
        channel="temp_1",
        channels=("temp_1",),
        onset=T0 + onset_h * H,
        detected=T0 + (onset_h + 1) * H,
        end=None if end_h is None else T0 + end_h * H,
        ongoing=ongoing,
        evidence=evidence if evidence is not None else {"run_minutes": 60},
    )


async def _upsert(db, episodes, *, mode="shadow", trigger="upload", tenant=TENANT, gh=GH) -> int:
    return await upsert_episodes(
        db,
        tenant_id=tenant,
        greenhouse_id=gh,
        detector_id=DET,
        binding_key=BIND,
        episodes=episodes,
        mode=mode,
        trigger=trigger,
    )


def _naive_utc(ts: pd.Timestamp) -> dt.datetime:
    return ts.tz_convert("UTC").tz_localize(None).to_pydatetime()


def _as_naive(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=None) if value.tzinfo else value


# ----------------------------- detector state ------------------------------ #


async def test_first_upsert_writes_event_with_null_old_state(db) -> None:
    changed = await _state(db, "calibrating", reason="first sight")
    events = await _events(db)
    assert changed is True
    assert len(events) == 1
    assert events[0].old_state is None
    assert events[0].new_state == "calibrating"
    assert events[0].reason == "first sight"
    rows = await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH)
    assert [(r.detector_id, r.binding_key, r.state, r.channels) for r in rows] == [
        (DET, BIND, "calibrating", ["temp_1"])
    ]


async def test_same_state_writes_no_event(db) -> None:
    await _state(db, "shadow")
    changed = await _state(db, "shadow", reason="still shadow")
    assert changed is False
    assert len(await _events(db)) == 1
    (row,) = await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH)
    assert row.state_reason == "still shadow"


async def test_state_change_writes_one_event(db) -> None:
    await _state(db, "calibrating")
    await _state(
        db,
        "shadow",
        reason="calibrated",
        params={"threshold": 3.5},
        budget={"per_week": 2},
        calibrated_from=T0,
        calibrated_to=T0 + 24 * 7 * H,
        clean_weeks_used=1,
    )
    events = await _events(db)
    assert [(e.old_state, e.new_state) for e in events] == [(None, "calibrating"), ("calibrating", "shadow")]
    # A later change without calibration arguments keeps the stored calibration.
    await _state(db, "suspended", reason="budget exhausted")
    events = await _events(db)
    assert len(events) == 3
    assert (events[-1].old_state, events[-1].new_state) == ("shadow", "suspended")
    db.expire_all()
    (row,) = await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH)
    assert row.params == {"threshold": 3.5}
    assert row.budget == {"per_week": 2}
    assert row.clean_weeks_used == 1
    assert _as_naive(row.calibrated_from) == _naive_utc(T0)


async def test_unknown_state_and_non_json_params_rejected(db) -> None:
    with pytest.raises(ValueError):
        await _state(db, "bogus")
    with pytest.raises(ValueError):
        await _state(db, "shadow", params={"blob": b"\x00\x01"})
    with pytest.raises(ValueError):
        await _state(db, "shadow", params={"x": float("nan")})
    assert await _count(db, SiteDetector) == 0


async def test_set_evaluated_to(db) -> None:
    assert not await set_evaluated_to(
        db, tenant_id=TENANT, greenhouse_id=GH, detector_id=DET, binding_key=BIND, evaluated_to=T0
    )
    await _state(db, "shadow")
    assert await set_evaluated_to(
        db, tenant_id=TENANT, greenhouse_id=GH, detector_id=DET, binding_key=BIND, evaluated_to=T0 + H
    )
    db.expire_all()
    (row,) = await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH)
    assert _as_naive(row.evaluated_to) == _naive_utc(T0 + H)


# ----------------------------- episodes ------------------------------------ #


async def test_episode_upsert_is_idempotent(db) -> None:
    episodes = [_ep(0), _ep(5, end_h=7, ongoing=False)]
    assert await _upsert(db, episodes) == 2
    first = {r.id for r in await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH)}
    await _upsert(db, episodes)
    rows = await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH)
    assert len(rows) == 2
    assert await _count(db, SiteDetectorEpisode) == 2
    assert {r.id for r in rows} == first


async def test_episode_upsert_extends_end_and_keeps_mode_and_id(db) -> None:
    await _upsert(db, [_ep(0)], mode="shadow", trigger="upload")
    (before,) = await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH)
    original_id = before.id
    assert before.is_ongoing is True and before.end_ts is None
    await db.execute(
        SiteDetectorEpisode.__table__.update()
        .where(SiteDetectorEpisode.id == original_id)
        .values(anomaly_episode_id="ae-1")
    )

    await _upsert(
        db,
        [_ep(0, end_h=4, ongoing=False, evidence={"run_minutes": 240})],
        mode="alert",
        trigger="timer",
    )
    db.expire_all()
    rows = await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH)
    assert len(rows) == 1
    (after,) = rows
    assert after.id == original_id
    assert after.mode == "shadow"
    assert after.trigger == "upload"
    assert after.anomaly_episode_id == "ae-1"
    assert after.is_ongoing is False
    assert _as_naive(after.end_ts) == _naive_utc(T0 + 4 * H)
    assert after.evidence == {"run_minutes": 240}


async def test_list_episodes_filters(db) -> None:
    await _upsert(db, [_ep(0)], mode="shadow")
    await _upsert(db, [_ep(10)], mode="alert")
    assert [r.mode for r in await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH)] == ["alert", "shadow"]
    assert len(await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH, mode="alert")) == 1
    assert len(await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH, since=T0 + 5 * H)) == 1
    assert len(await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH, detector_id="other")) == 0
    assert len(await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH, limit=1)) == 1


async def test_episode_evidence_must_be_aggregates(db) -> None:
    with pytest.raises(ValueError):
        await _upsert(db, [_ep(0, evidence={"x": float("inf")})])
    with pytest.raises(ValueError):
        await _upsert(db, [_ep(0)], mode="loud")


# ----------------------------- tenancy ------------------------------------- #


async def test_other_tenant_rows_invisible(db) -> None:
    await _state(db, "shadow", tenant=OTHER)
    await _state(db, "alerting", gh=OTHER_GH)
    await _upsert(db, [_ep(0)], tenant=OTHER)
    await _upsert(db, [_ep(1)], gh=OTHER_GH)

    assert await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH) == []
    assert await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH) == []
    assert not await set_evaluated_to(
        db, tenant_id=TENANT, greenhouse_id=GH, detector_id=DET, binding_key=BIND, evaluated_to=T0
    )
    # Same detector key in this tenant: its first upsert is a first sight,
    # not a change of the other tenant's row.
    await _state(db, "calibrating")
    (event,) = await _events(db, TENANT)
    assert event.old_state is None
    (own,) = await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH)
    assert own.state == "calibrating"
    (other,) = await get_detector_states(db, tenant_id=OTHER, greenhouse_id=GH)
    assert other.state == "shadow"


class _FakeLiveRuntime:
    def suppress_persistence(self, tenant_id: str, greenhouse_id: str) -> None:
        pass


async def test_wipe_removes_detector_rows_of_that_tenant_only(db) -> None:
    for tenant, gh in ((TENANT, GH), (OTHER, GH), (TENANT, OTHER_GH)):
        await _state(db, "calibrating", tenant=tenant, gh=gh)
        await _state(db, "shadow", tenant=tenant, gh=gh)
        await _upsert(db, [_ep(0), _ep(3)], tenant=tenant, gh=gh)
    await db.commit()
    assert (await _count(db, SiteDetector), await _count(db, SiteDetectorEvent)) == (3, 6)
    assert await _count(db, SiteDetectorEpisode) == 6

    await wipe_tenant_data(db, _FakeLiveRuntime(), TENANT, GH)

    assert await get_detector_states(db, tenant_id=TENANT, greenhouse_id=GH) == []
    assert await list_episodes(db, tenant_id=TENANT, greenhouse_id=GH) == []
    assert await _count(db, SiteDetector) == 2
    assert await _count(db, SiteDetectorEvent) == 4
    assert await _count(db, SiteDetectorEpisode) == 4
    remaining = {
        (r.tenant_id, r.greenhouse_id)
        for r in (await db.execute(select(SiteDetectorEvent))).scalars().all()
    }
    assert remaining == {(OTHER, GH), (TENANT, OTHER_GH)}


async def test_wipe_removes_operator_mutes_of_that_scope_only(db) -> None:
    """ADR-076 §2: Clear all data deletes the greenhouse's mutes (and muted_by)."""
    scopes = ((TENANT, GH), (OTHER, GH), (TENANT, OTHER_GH))
    for tenant, gh in scopes:
        for det in ("stuck_tolerant", "pair_redundant"):
            await set_detector_mute(
                db, tenant_id=tenant, greenhouse_id=gh, detector_id=det,
                muted=True, operator_id="anna@example.org",
            )
    await db.commit()
    assert await _count(db, SiteDetectorMute) == 6

    await wipe_tenant_data(db, _FakeLiveRuntime(), TENANT, GH)

    assert await muted_detector_ids(db, tenant_id=TENANT, greenhouse_id=GH) == frozenset()
    remaining = sorted(
        (r.tenant_id, r.greenhouse_id, r.detector_id)
        for r in (await db.execute(select(SiteDetectorMute))).scalars().all()
    )
    assert remaining == sorted(
        (t, g, d) for t, g in ((OTHER, GH), (TENANT, OTHER_GH))
        for d in ("stuck_tolerant", "pair_redundant")
    )
