"""The episode list shows a stay at the limit as ONE row (ADR-101 section 11.23, D143 to D149).

Seeded in-memory databases in the pattern of ``test_anomaly_episode_spans.py``
and ``test_site_detection_alerts.py``; every instant by a closed formula;
channel keys made up. The stay is one ``anomaly_episodes`` alert row of
``pinned_at_limit``; the rows under it come from flagged readings (and, for
``stuck_fault``, their stored records).
"""

from __future__ import annotations

import datetime as dt
from typing import AsyncIterator

import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import src.api.services.anomaly_episode_service as svc
from src.api.services.anomaly_episode_service import fetch_anomaly_episodes, fetch_episode_spans
from src.db.models import AnomalyEpisodeRecord, Base, SensorReading, SiteDetectorEpisode
from src.models.episode_grouper import _parse_iso

T, G = "t_limit_stay_list", "g_limit_stay_list"
UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
MIN = dt.timedelta(minutes=1)
CH = "rh_probe_k"
OTHER = "rh_probe_m"
S = dt.datetime(2026, 12, 10, 6, 0, tzinfo=UTC)  # the stay's start
S_END = S + 96 * HOUR
WINDOW = (S - 10 * 24 * HOUR, S + 10 * 24 * HOUR)
STAY_ID = "stay-pinned-1"

# Row starts, by closed formula.
STUCK_A = S + 10 * HOUR
STUCK_B = S + 30 * HOUR
NOISE_IN = S + 50 * HOUR
NOISE_LEAD = S - 8 * HOUR  # three readings, the last at S - 8h + 10 min
STAT_IN = S + 70 * HOUR
STUCK_OTHER = S + 20 * HOUR

MEMBERS = {
    (CH, "stuck_fault", STUCK_A),
    (CH, "stuck_fault", STUCK_B),
    (CH, "noise", NOISE_IN),
    (CH, "noise", NOISE_LEAD),
}
OTHERS = {(CH, "statistical", STAT_IN), (OTHER, "stuck_fault", STUCK_OTHER)}
STAY = (CH, "pinned_at_limit", S)


def _flagged(ts: dt.datetime, channel: str, detector: str) -> SensorReading:
    return SensorReading(
        tenant_id=T, greenhouse_id=G, timestamp=ts, temperature=22.0,
        humidity=100.0, co2=400.0, light=300.0, anomaly_score=0.9,
        trigger_channel=channel, trigger_detector=detector,
        detected_severity="warning", trigger_value=100.0,
    )


def _run(start: dt.datetime, channel: str, detector: str, n: int = 3) -> list[SensorReading]:
    return [_flagged(start + 5 * k * MIN, channel, detector) for k in range(n)]


def _stuck_record(channel: str, onset: dt.datetime) -> AnomalyEpisodeRecord:
    end = onset + 4 * HOUR
    return AnomalyEpisodeRecord(
        id=f"stuck-{channel}-{onset:%d%H}", tenant_id=T, greenhouse_id=G,
        channel=channel, channels=[channel], detector="stuck_fault",
        fault_type="stuck_fault", onset_ts=onset, end_ts=end, detected_ts=onset,
        duration_seconds=int((end - onset).total_seconds()), severity="warning",
        is_ongoing=False, path="upload",
    )


def _stay_rows() -> list:
    return [
        AnomalyEpisodeRecord(
            id=STAY_ID, tenant_id=T, greenhouse_id=G, channel=CH, channels=[CH],
            detector="pinned_at_limit", fault_type="stuck_fault", onset_ts=S,
            end_ts=S_END, detected_ts=S + HOUR, severity="warning",
            is_ongoing=False, path="upload",
        ),
        SiteDetectorEpisode(
            tenant_id=T, greenhouse_id=G, detector_id="pinned_at_limit",
            binding_key=CH, channel=CH, channels=[CH], mode="alert", onset_ts=S,
            detected_ts=S + HOUR, end_ts=S_END, is_ongoing=False,
            evidence={"n": 1}, trigger="upload", anomaly_episode_id=STAY_ID,
        ),
    ]


def _seed_rows() -> list:
    return [
        *_run(STUCK_A, CH, "stuck_fault", n=1), _stuck_record(CH, STUCK_A),
        *_run(STUCK_B, CH, "stuck_fault", n=1), _stuck_record(CH, STUCK_B),
        *_run(NOISE_IN, CH, "noise"),
        *_run(NOISE_LEAD, CH, "noise"),
        *_run(STAT_IN, CH, "statistical"),
        *_run(STUCK_OTHER, OTHER, "stuck_fault", n=1), _stuck_record(OTHER, STUCK_OTHER),
    ]


async def _open(with_stay: bool) -> tuple:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    session = factory()
    session.add_all(_seed_rows() + (_stay_rows() if with_stay else []))
    await session.commit()
    return engine, session


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine, session = await _open(with_stay=True)
    yield session
    await session.close()
    await engine.dispose()


@pytest_asyncio.fixture
async def db_no_stay() -> AsyncIterator[AsyncSession]:
    engine, session = await _open(with_stay=False)
    yield session
    await session.close()
    await engine.dispose()


async def _list(db: AsyncSession, window=WINDOW) -> list[dict]:
    return await fetch_anomaly_episodes(
        db, tenant_id=T, greenhouse_id=G, start=window[0], end=window[1],
        threshold=0.5, sample_limit=5, incidents=[],
    )


async def _spans(db: AsyncSession, window=WINDOW) -> list[dict]:
    spans, _truncated = await fetch_episode_spans(
        db, tenant_id=T, greenhouse_id=G, start=window[0], end=window[1], threshold=0.5,
    )
    return spans


def _key(ep: dict) -> tuple:
    return (ep["channel"], ep["detector"], _parse_iso(ep["start_ts"]))


async def test_the_list_shows_the_stay_as_one_row_and_not_the_rows_under_it(db, monkeypatch):
    listed = await _list(db)
    monkeypatch.setattr(svc, "_without_limit_stay_members", lambda r, s: (r, s))
    ungrouped = await _list(db)

    # The seed really gives every row when nothing is grouped.
    assert {_key(e) for e in ungrouped} == MEMBERS | OTHERS | {STAY}
    assert len(ungrouped) == len(MEMBERS | OTHERS | {STAY})
    # The list: the stay and the two other rows; none of the four members.
    assert {_key(e) for e in listed} == OTHERS | {STAY}
    assert len(listed) == len(OTHERS | {STAY})
    # The stay's row is unchanged (same fields, same values) and the other rows too.
    by_key = {_key(e): e for e in ungrouped}
    for ep in listed:
        assert ep == by_key[_key(ep)]
    stay = next(e for e in listed if e["detector"] == "pinned_at_limit")
    assert stay["record_id"] == STAY_ID
    assert set(stay) == set(by_key[STAY])


async def test_without_an_alert_row_of_the_stay_the_list_is_unchanged(db_no_stay):
    listed = await _list(db_no_stay)
    assert {_key(e) for e in listed} == MEMBERS | OTHERS
    assert len(listed) == len(MEMBERS | OTHERS)


async def test_a_row_before_the_stay_stays_listed_when_the_page_does_not_hold_the_stay(db):
    lead_end = NOISE_LEAD + 10 * MIN
    page = (WINDOW[0], lead_end + (S - lead_end) / 2)
    assert lead_end < page[1] < S
    listed = await _list(db, page)
    assert {_key(e) for e in listed} == {(CH, "noise", NOISE_LEAD)}
    spans = await _spans(db, page)
    assert {_key(sp) for sp in spans} == {(CH, "noise", NOISE_LEAD)}


async def test_the_spans_hold_the_same_rows_as_the_list(db):
    listed = await _list(db)
    spans = await _spans(db)
    assert sorted(sp["episode_id"] for sp in spans) == sorted(e["episode_id"] for e in listed)
    assert {_key(sp) for sp in spans} == OTHERS | {STAY}


async def _count_statements(db: AsyncSession) -> int:
    seen: list[str] = []
    eng = db.bind.sync_engine
    listener = lambda conn, cur, stmt, *a: seen.append(stmt)  # noqa: E731
    event.listen(eng, "before_cursor_execute", listener)
    try:
        await _list(db)
    finally:
        event.remove(eng, "before_cursor_execute", listener)
    return len(seen)


async def test_a_page_with_a_stay_issues_as_many_statements_as_the_same_page_without_it(
    db, db_no_stay,
):
    with_stay = await _count_statements(db)
    without_stay = await _count_statements(db_no_stay)
    assert with_stay == without_stay
    assert with_stay > 0


async def _stored(db: AsyncSession) -> tuple[list, list]:
    ae = AnomalyEpisodeRecord.__table__
    sde = SiteDetectorEpisode.__table__
    a = (await db.execute(select(ae).order_by(ae.c.id))).all()
    s = (await db.execute(select(sde).order_by(sde.c.id))).all()
    return [tuple(r) for r in a], [tuple(r) for r in s]


async def test_the_stored_rows_are_untouched_by_a_list_request(db):
    before = await _stored(db)
    assert before[0] and before[1]
    await _list(db)
    await _spans(db)
    await db.commit()
    assert await _stored(db) == before
