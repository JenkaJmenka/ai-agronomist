"""Repeat facts of one persisted episode (ADR-085 §3.1-§3.4): src/api/services/episode_repeats.py."""
from __future__ import annotations

import datetime as dt
import itertools
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services import episode_repeats
from src.api.services.episode_repeats import compute_repeat_facts
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.db.models import AnomalyEpisodeRecord, Base, SiteDetector, SiteDetectorEpisode

TENANT = "tenant_rep_1"
GH = "gh_rep_1"
OTHER_TENANT = "tenant_rep_2"
OTHER_GH = "gh_rep_2"
T0 = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.timezone.utc)
DAY = dt.timedelta(days=1)
ST = "stuck_tolerant"
REC_ID = "ep-rec"
_ids = itertools.count(1)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'rep.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(factory):
    async with factory() as session:
        yield session


def _rec(*, id: str = REC_ID, detector: str = ST, channel: str = "rh", onset: dt.datetime = T0,
         tenant: str = TENANT, gh: str = GH, source: str | None = None) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=id, tenant_id=tenant, greenhouse_id=gh, channel=channel, detector=detector,
        fault_type="stuck_sensor", onset_ts=onset, end_ts=onset + dt.timedelta(hours=2), detected_ts=onset,
        severity="warning", is_ongoing=False, path="upload", channels=[channel], detectors=[detector],
        source=source,
    )


def _site(*, onset: dt.datetime, level: Any = 70.0, detector: str = ST, channel: str = "rh",
          binding: str = "b1", mode: str = "shadow", linked: str | None = None,
          tenant: str = TENANT, gh: str = GH, evidence: Any = "default") -> SiteDetectorEpisode:
    if evidence == "default":
        evidence = {"frozen_level": level, "spread": 0.0} if level is not None else {"spread": 0.0}
    return SiteDetectorEpisode(
        id=f"sde-{next(_ids):05d}", tenant_id=tenant, greenhouse_id=gh, detector_id=detector,
        binding_key=binding, channel=channel, channels=[channel], mode=mode, onset_ts=onset,
        end_ts=onset + dt.timedelta(hours=2), is_ongoing=False, evidence=evidence, trigger="upload",
        anomaly_episode_id=linked,
    )


def _binding(params: Any, *, detector: str = ST, binding: str = "b1") -> SiteDetector:
    return SiteDetector(
        tenant_id=TENANT, greenhouse_id=GH, detector_id=detector, binding_key=binding, state="shadow",
        params=params,
    )


async def _seed(db, *rows) -> None:
    db.add_all(rows)
    await db.commit()


async def _linked_setup(db, *others, level: Any = 70.0, params: Any = None, detector: str = ST,
                        evidence: Any = "default") -> AnomalyEpisodeRecord:
    """A record linked from one alert-mode site row at T0, its binding, and the given other rows."""
    rec = _rec(detector=detector)
    await _seed(
        db, rec,
        _site(onset=T0, level=level, mode="alert", linked=REC_ID, detector=detector, evidence=evidence),
        _binding({"dwell_width": 0.5, "tolerance": 2.0} if params is None else params, detector=detector),
        *others,
    )
    return rec


async def _facts(db, rec):
    return await compute_repeat_facts(db, record=rec, tenant_id=TENANT, greenhouse_id=GH)


async def test_site_source_counts_shadow_and_alert_episodes(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 10 * DAY, mode="shadow"),
        _site(onset=T0 - 5 * DAY, mode="alert", linked="ep-other"),
        _site(onset=T0 + 3 * DAY, mode="shadow"),
    )
    f = await _facts(db, rec)
    assert f.source == "site_detector_episodes" and f.includes_shadow is True
    assert (f.detector_id, f.channel) == (ST, "rh")
    assert f.same_detector.count == 3
    assert f.same_detector.earlier_count == 2


async def test_other_detector_and_other_channel_are_not_counted(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 2 * DAY),
        _site(onset=T0 - 3 * DAY, detector="flatline_x", binding="b9"),
        _site(onset=T0 - 4 * DAY, channel="air_temp", binding="b8"),
    )
    f = await _facts(db, rec)
    assert f.same_detector.count == 1
    assert f.same_detector.first_onset == T0 - 2 * DAY


async def test_window_is_180_days_each_side(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 180 * DAY),
        _site(onset=T0 + 180 * DAY),
        _site(onset=T0 - 181 * DAY),
        _site(onset=T0 + 181 * DAY),
    )
    f = await _facts(db, rec)
    assert f.window_start == T0 - 180 * DAY and f.window_end == T0 + 180 * DAY
    assert f.window_start.tzinfo is not None and f.window_end.utcoffset() == dt.timedelta(0)
    assert f.same_detector.count == 2
    assert (f.same_detector.first_onset, f.same_detector.last_onset) == (T0 - 180 * DAY, T0 + 180 * DAY)


async def test_earlier_count_and_first_last_onset(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 30 * DAY),
        _site(onset=T0 - 7 * DAY),
        _site(onset=T0 - 1 * DAY),
        _site(onset=T0 + 12 * DAY),
    )
    f = await _facts(db, rec)
    assert f.same_detector.count == 4
    assert f.same_detector.earlier_count == 3
    assert f.same_detector.first_onset == T0 - 30 * DAY
    assert f.same_detector.last_onset == T0 + 12 * DAY
    assert f.same_detector.first_onset.tzinfo is not None


async def test_earlier_count_and_first_last_onset_are_empty_without_others(db):
    rec = await _linked_setup(db)
    f = await _facts(db, rec)
    assert (f.same_detector.count, f.same_detector.earlier_count) == (0, 0)
    assert (f.same_detector.first_onset, f.same_detector.last_onset) == (None, None)
    assert f.same_level is not None and f.same_level.count == 0 and f.same_level.first_onset is None


async def test_same_onset_and_the_record_itself_are_not_counted(db):
    rec = await _linked_setup(
        db,
        # A second binding on the same channel with the record's own onset: not "other".
        _site(onset=T0, binding="b2"),
        # Two bindings with one onset: counted once.
        _site(onset=T0 - 4 * DAY, binding="b1"),
        _site(onset=T0 - 4 * DAY, binding="b2"),
    )
    f = await _facts(db, rec)
    assert f.same_detector.count == 1
    assert f.same_detector.earlier_count == 1
    assert f.same_level is not None and f.same_level.count == 1


async def test_same_level_within_dwell_width(db):
    level, width = 70.0, 0.5
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 3 * DAY, level=level),
        _site(onset=T0 - 2 * DAY, level=level + width),
        _site(onset=T0 - 1 * DAY, level=level + width + 0.001),
        level=level, params={"dwell_width": width, "tolerance": 5.0},
    )
    f = await _facts(db, rec)
    assert f.no_level_reason is None
    assert f.level_rule == "frozen_level_within_dwell_width"
    assert f.same_detector.count == 3
    assert f.same_level is not None
    assert f.same_level.count == 2
    assert f.same_level.earlier_count == 2
    assert (f.same_level.first_onset, f.same_level.last_onset) == (T0 - 3 * DAY, T0 - 2 * DAY)
    assert f.others_without_level == 0


async def test_width_falls_back_to_tolerance(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 3 * DAY, level=71.0),
        _site(onset=T0 - 2 * DAY, level=73.0),
        level=70.0, params={"tolerance": 1.5},
    )
    f = await _facts(db, rec)
    assert f.no_level_reason is None
    assert f.same_level is not None and f.same_level.count == 1
    assert f.same_level.first_onset == T0 - 3 * DAY


@pytest.mark.parametrize(
    "case, reason",
    [
        ("other_detector", "detector_gives_no_level"),
        ("level_missing", "level_missing"),
        ("level_not_finite", "level_missing"),
        ("width_missing", "width_missing"),
        ("width_negative", "width_missing"),
        ("width_not_finite", "width_missing"),
        ("too_many", "too_many_episodes"),
    ],
)
async def test_no_level_reasons(db, monkeypatch, case, reason):
    detector = "flatline_x" if case == "other_detector" else ST
    others = [_site(onset=T0 - (i + 1) * DAY, detector=detector) for i in range(3)]
    kw: dict[str, Any] = {"detector": detector}
    if case == "level_missing":
        kw["level"] = None
    elif case == "level_not_finite":
        kw["level"] = float("nan")
    elif case == "width_missing":
        kw["params"] = {"min_hours": 6}
    elif case == "width_negative":
        kw["params"] = {"dwell_width": -0.1}
    elif case == "width_not_finite":
        kw["params"] = {"dwell_width": float("inf")}
    elif case == "too_many":
        monkeypatch.setattr(episode_repeats, "REPEAT_LEVEL_SCAN_MAX", 2)
    rec = await _linked_setup(db, *others, **kw)
    f = await _facts(db, rec)
    assert f.no_level_reason == reason
    assert f.same_level is None and f.level_rule is None
    assert f.same_detector.count == 3
    assert f.others_without_level is None


async def test_no_level_reason_for_stuck_tolerant_without_linked_site_row(db):
    rec = _rec()
    await _seed(db, rec, _rec(id="ep-2", onset=T0 - DAY))
    f = await _facts(db, rec)
    assert f.source == "anomaly_episodes" and f.no_level_reason == "detector_gives_no_level"
    assert f.same_detector.count == 1 and f.same_level is None


async def test_no_level_reason_when_binding_row_is_missing(db):
    rec = _rec()
    await _seed(db, rec, _site(onset=T0, mode="alert", linked=REC_ID), _site(onset=T0 - DAY))
    f = await _facts(db, rec)
    assert f.no_level_reason == "width_missing" and f.same_detector.count == 1


async def test_others_without_level_counted(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 4 * DAY, level=70.0),
        _site(onset=T0 - 3 * DAY, level=None),
        _site(onset=T0 - 2 * DAY, level=float("nan")),
        _site(onset=T0 - 1 * DAY, evidence=None),
        _site(onset=T0 + 1 * DAY, level="70.0"),
    )
    f = await _facts(db, rec)
    assert f.no_level_reason is None
    assert f.same_detector.count == 5
    assert f.others_without_level == 4
    assert f.same_level is not None and f.same_level.count == 1


async def test_alert_table_source_for_a_non_site_record_skips_synthetic_rows(db):
    rec = _rec(detector="stuck_fault")
    await _seed(
        db, rec,
        _rec(id="ep-real", detector="stuck_fault", onset=T0 - 2 * DAY),
        _rec(id="ep-live-src", detector="stuck_fault", onset=T0 - 3 * DAY, source="live"),
        _rec(id="ep-syn", detector="stuck_fault", onset=T0 - 4 * DAY, source=f"{SYNTHETIC_SOURCE_PREFIX}stuck"),
        # A site row of the same detector and channel, not linked to rec: not this source.
        _site(onset=T0 - 5 * DAY, detector="stuck_fault"),
    )
    f = await _facts(db, rec)
    assert f.source == "anomaly_episodes" and f.includes_shadow is False
    assert f.same_detector.count == 2
    assert f.same_detector.first_onset == T0 - 3 * DAY
    assert f.no_level_reason == "detector_gives_no_level" and f.others_without_level is None


async def test_alert_table_source_for_a_synthetic_record_counts_synthetic_rows(db):
    rec = _rec(detector="stuck_fault", source=f"{SYNTHETIC_SOURCE_PREFIX}stuck")
    await _seed(
        db, rec,
        _rec(id="ep-real", detector="stuck_fault", onset=T0 - 2 * DAY),
        _rec(id="ep-syn", detector="stuck_fault", onset=T0 - 4 * DAY, source=f"{SYNTHETIC_SOURCE_PREFIX}stuck"),
    )
    f = await _facts(db, rec)
    assert f.same_detector.count == 2


async def test_other_tenant_and_greenhouse_are_not_counted(db):
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 1 * DAY),
        _site(onset=T0 - 2 * DAY, tenant=OTHER_TENANT),
        _site(onset=T0 - 3 * DAY, gh=OTHER_GH),
        # A row of another tenant linking to the same record id does not decide the source either.
        _site(onset=T0 - 4 * DAY, tenant=OTHER_TENANT, linked=REC_ID),
    )
    f = await _facts(db, rec)
    assert f.same_detector.count == 1
    assert f.same_level is not None and f.same_level.count == 1

    plain = _rec(id="ep-plain", detector="stuck_fault", channel="co2")
    await _seed(
        db, plain,
        _rec(id="ep-t2", detector="stuck_fault", channel="co2", onset=T0 - DAY, tenant=OTHER_TENANT),
        _rec(id="ep-g2", detector="stuck_fault", channel="co2", onset=T0 - DAY, gh=OTHER_GH),
        _site(onset=T0 - DAY, tenant=OTHER_TENANT, gh=GH, linked="ep-plain"),
    )
    g = await _facts(db, plain)
    assert g.source == "anomaly_episodes" and g.same_detector.count == 0


async def _count_statements(factory, n_others: int) -> tuple[int, Any]:
    async with factory() as db:
        others = [_site(onset=T0 - (i + 1) * DAY, level=70.0 if i % 2 else None) for i in range(n_others)]
        rec = await _linked_setup(db, *others)
    async with factory() as db:
        seen: list[str] = []
        eng = db.bind.sync_engine

        def listener(conn, cursor, statement, *a):
            seen.append(statement)

        event.listen(eng, "before_cursor_execute", listener)
        try:
            f = await _facts(db, rec)
        finally:
            event.remove(eng, "before_cursor_execute", listener)
    return len(seen), f


@pytest.mark.parametrize("n_small, n_large", [(3, 30)])
async def test_statement_count_does_not_grow_with_episodes(tmp_path, n_small, n_large):
    counts = []
    for n in (n_small, n_large):
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / f'stmt_{n}.db'}", poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        try:
            fac = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            n_stmts, f = await _count_statements(fac, n)
        finally:
            await engine.dispose()
        # The level scan ran (no_level_reason None) and saw every row.
        assert f.no_level_reason is None
        assert f.same_detector.count == n
        assert f.same_level.count + f.others_without_level == n
        counts.append(n_stmts)
    assert counts[0] == counts[1], counts
    assert counts[0] > 0


async def test_shared_onset_with_mixed_level_counts_only_at_level(db):
    """ADR-085 §3.1 'Shared onsets': an onset with any row at the level counts only at the level."""
    level, width = 70.0, 0.5
    rec = await _linked_setup(
        db,
        _site(onset=T0 - 2 * DAY, level=level, binding="b1"),
        _site(onset=T0 - 2 * DAY, level=None, binding="b2"),
        _site(onset=T0 - 1 * DAY, level=None),
        level=level, params={"dwell_width": width, "tolerance": 5.0},
    )
    f = await _facts(db, rec)
    assert f.no_level_reason is None
    assert f.same_detector.count == 2
    assert f.same_level is not None
    assert f.same_level.count == 1
    assert f.same_level.first_onset == T0 - 2 * DAY
    assert f.others_without_level == 1
    assert f.same_level.count + f.others_without_level <= f.same_detector.count
