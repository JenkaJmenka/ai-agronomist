"""Site detection data access: channel frames and clean weeks (ADR-030 §3.1, §5)."""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Callable

import numpy as np
import pandas as pd

from src.api.services.site_detection_data import (
    load_channel_frame,
    newest_raw_timestamp,
    scopes_with_rows_after,
    select_clean_weeks,
)
from src.config import SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE, SYNTHETIC_SOURCE_PREFIX
from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.db.models import (
    AnomalyEpisodeRecord,
    RawReading,
    SiteChannel,
    SiteChannelEvent,
    SiteDetectorEpisode,
)

UTC = dt.timezone.utc
TENANT, GH = "t1", "gh1"
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
WEEK = dt.timedelta(days=7)
W = [W0 + i * WEEK for i in range(6)]  # W[i] = start of week i
STEP = dt.timedelta(minutes=30)
KEYS = ["temperature", "humidity"]


def _week(i: int) -> tuple[dt.datetime, dt.datetime]:
    return (W[i], W[i] + WEEK)


def _full(i: int) -> dict[str, Any]:
    return {"temperature": 20 + math.sin(i / 10), "humidity": 60 + math.cos(i / 7)}


def _rows(
    start: dt.datetime,
    n: int,
    make: Callable[[int], dict[str, Any]] = _full,
    *,
    step: dt.timedelta = STEP,
    tenant: str = TENANT,
    gh: str = GH,
    source: str | None = "csv",
) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=tenant,
            greenhouse_id=gh,
            timestamp=start + i * step,
            source=source,
            data=make(i),
        )
        for i in range(n)
    ]


PER_WEEK = int(WEEK / STEP)


async def _seed_weeks(db, n_weeks: int = 4, make: Callable[[int], dict[str, Any]] = _full) -> None:
    db.add_all(_rows(W0, n_weeks * PER_WEEK, make))
    await db.commit()


async def _clean(db, *, until: dt.datetime = W[4], max_weeks: int = 10, keys=KEYS, **kw):
    return await select_clean_weeks(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        channel_keys=keys,
        until=until,
        max_weeks=max_weeks,
        **kw,
    )


def _anomaly(onset: dt.datetime, end: dt.datetime, *, tenant: str = TENANT, ongoing: bool = False):
    return AnomalyEpisodeRecord(
        tenant_id=tenant,
        greenhouse_id=GH,
        channel="temperature",
        detector="stuck_fault",
        fault_type="stuck_fault",
        onset_ts=onset,
        end_ts=end,
        detected_ts=end,
        severity="warning",
        is_ongoing=ongoing,
    )


def _det_episode(mode: str, onset: dt.datetime, end: dt.datetime | None):
    return SiteDetectorEpisode(
        tenant_id=TENANT,
        greenhouse_id=GH,
        detector_id="stuck_jitter",
        binding_key="temperature",
        channel="temperature",
        mode=mode,
        onset_ts=onset,
        end_ts=end,
        is_ongoing=end is None,
        trigger="upload",
    )


# ----------------------------- frame -------------------------------------- #


async def _frame(db, since, until, keys=KEYS, tenant=TENANT, gh=GH) -> pd.DataFrame:
    return await load_channel_frame(
        db, tenant_id=tenant, greenhouse_id=gh, since=since, until=until, channel_keys=keys
    )


async def test_frame_keeps_stored_cadence(db_session):
    step = dt.timedelta(minutes=5)
    db_session.add_all(_rows(W0, 24, step=step))
    await db_session.commit()
    frame = await _frame(db_session, W0, W0 + 24 * step)
    assert len(frame) == 24
    assert str(frame.index.tz) == "UTC"
    assert set(np.diff(frame.index.asi8)) == {int(step.total_seconds() * 1e9)}
    assert frame.index[0] == pd.Timestamp(W0)
    assert list(frame.columns) == KEYS
    assert frame["temperature"].iloc[3] == _full(3)["temperature"]
    # [since, until): the row at `until` is not in the frame.
    shorter = await _frame(db_session, W0, W0 + 10 * step)
    assert len(shorter) == 10


async def test_frame_excludes_synthetic_rows(db_session):
    db_session.add_all(_rows(W0, 4, source="csv"))
    db_session.add_all(_rows(W0 + 4 * STEP, 4, source=None))
    db_session.add_all(_rows(W0 + 8 * STEP, 4, source="live"))
    db_session.add_all(_rows(W0 + 12 * STEP, 4, source=f"{SYNTHETIC_SOURCE_PREFIX}stuck"))
    await db_session.commit()
    frame = await _frame(db_session, W0, W0 + 16 * STEP)
    assert len(frame) == 12
    assert frame.index.max() == pd.Timestamp(W0 + 11 * STEP)


async def test_frame_has_nan_for_missing_or_non_numeric(db_session):
    values: list[Any] = [21.5, "x", None, "missing", float("inf"), float("nan"), True, "22.0"]

    def make(i: int) -> dict[str, Any]:
        v = values[i]
        return {"humidity": 50.0} if v == "missing" else {"temperature": v, "humidity": 50.0}

    db_session.add_all(_rows(W0, len(values), make))
    await db_session.commit()
    frame = await _frame(db_session, W0, W0 + WEEK, keys=["temperature", "humidity", "co2"])
    assert frame.dtypes.tolist() == [np.float64] * 3
    temp = frame["temperature"].tolist()
    assert temp[0] == 21.5
    assert all(math.isnan(v) for v in temp[1:7])
    assert temp[7] == 22.0  # a numeric string is a number, as in drift watch
    assert frame["co2"].isna().all()
    assert (frame["humidity"] == 50.0).all()


async def test_frame_other_tenant_ignored(db_session):
    db_session.add_all(_rows(W0, 6))
    db_session.add_all(_rows(W0, 6, tenant="t2", make=lambda i: {"temperature": 99.0}))
    db_session.add_all(_rows(W0, 6, gh="gh2", make=lambda i: {"temperature": 98.0}))
    await db_session.commit()
    frame = await _frame(db_session, W0, W0 + WEEK)
    assert len(frame) == 6
    assert not (frame["temperature"] >= 98.0).any()
    other = await _frame(db_session, W0, W0 + WEEK, tenant="t2")
    assert (other["temperature"] == 99.0).all()


async def test_empty_frame_has_requested_columns(db_session):
    frame = await _frame(db_session, W0, W0 + WEEK)
    assert frame.empty
    assert list(frame.columns) == KEYS


# ----------------------------- clean weeks -------------------------------- #


async def test_clean_week_needs_coverage(db_session):
    floor = SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE
    low = floor - 0.05  # finite share below the floor
    high = floor + (1 - floor) / 2  # finite share above the floor

    def make(i: int) -> dict[str, Any]:
        week, pos = divmod(i, PER_WEEK)
        row = _full(i)
        if week == 1 and pos >= low * PER_WEEK:
            row["humidity"] = None
        if week == 2 and pos >= high * PER_WEEK:
            row["humidity"] = "n/a"
        return row

    await _seed_weeks(db_session, 4, make)
    weeks = await _clean(db_session)
    assert weeks == [_week(3), _week(2), _week(0)]
    # Channels not asked for do not count.
    assert await _clean(db_session, keys=["temperature"]) == [_week(i) for i in (3, 2, 1, 0)]


async def test_clean_week_coverage_uses_own_cadence(db_session):
    # Week 0 at 30 min, week 1 at 60 min: both full at their own cadence.
    db_session.add_all(_rows(W[0], PER_WEEK))
    db_session.add_all(_rows(W[1], PER_WEEK // 2, step=2 * STEP))
    # Week 2 at 30 min with every other row missing for 3 days.
    db_session.add_all(
        [r for k, r in enumerate(_rows(W[2], PER_WEEK)) if not (k < 3 * 48 and k % 2)]
    )
    await db_session.commit()
    assert await _clean(db_session, until=W[3]) == [_week(1), _week(0)]


async def test_week_with_anomaly_episode_is_not_clean(db_session):
    await _seed_weeks(db_session, 4)
    db_session.add(_anomaly(W[1] + dt.timedelta(days=2), W[1] + dt.timedelta(days=2, hours=6)))
    # Another tenant's episode in week 2 does not count.
    db_session.add(_anomaly(W[2] + dt.timedelta(days=1), W[2] + dt.timedelta(days=1, hours=1), tenant="t2"))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(2), _week(0)]


async def test_anomaly_episode_spanning_and_ongoing(db_session):
    await _seed_weeks(db_session, 4)
    # Ends exactly at the start of week 1: overlaps weeks 0 and 1 (end is inclusive).
    db_session.add(_anomaly(W[0] + dt.timedelta(days=6), W[1]))
    # Ongoing from week 3: overlaps week 3 although end_ts is earlier.
    db_session.add(_anomaly(W[3] + dt.timedelta(days=5), W[3] + dt.timedelta(days=5), ongoing=True))
    await db_session.commit()
    assert await _clean(db_session) == [_week(2)]


async def test_week_with_alert_mode_detector_episode_is_not_clean(db_session):
    await _seed_weeks(db_session, 4)
    db_session.add(_det_episode("alert", W[2] + dt.timedelta(hours=3), W[2] + dt.timedelta(hours=9)))
    # In week 0's last hour.
    db_session.add(_det_episode("alert", W[1] - dt.timedelta(hours=1), W[1] - dt.timedelta(minutes=30)))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(1)]


async def test_week_with_shadow_episode_stays_clean(db_session):
    await _seed_weeks(db_session, 4)
    db_session.add(_det_episode("shadow", W[1] + dt.timedelta(hours=3), W[1] + dt.timedelta(hours=9)))
    db_session.add(_det_episode("shadow", W[2] + dt.timedelta(days=1), None))
    await db_session.commit()
    assert await _clean(db_session) == [_week(i) for i in (3, 2, 1, 0)]


async def test_week_with_suspect_event_is_not_clean(db_session):
    await _seed_weeks(db_session, 4)
    for key in ("temperature", "humidity", "co2"):
        db_session.add(
            SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key=key, status="measured")
        )
    await db_session.flush()

    def event(key: str, new_status: str, at: dt.datetime) -> SiteChannelEvent:
        return SiteChannelEvent(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key=key,
            old_status="measured",
            new_status=new_status,
            trigger="daily",
            occurred_at=at,
        )

    db_session.add(event("humidity", "suspect", W[1] + dt.timedelta(days=3)))
    # Not a requested channel, or not a suspect transition: no effect.
    db_session.add(event("co2", "suspect", W[2] + dt.timedelta(days=3)))
    db_session.add(event("temperature", "measured", W[3] + dt.timedelta(days=3)))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(2), _week(0)]


async def test_weeks_start_monday_utc_and_end_before_until(db_session):
    # Rows from a Wednesday before W0 to the Wednesday of week 3.
    start = W0 - dt.timedelta(days=5)
    n = int((W[3] + dt.timedelta(days=2) - start) / STEP)
    db_session.add_all(_rows(start, n))
    await db_session.commit()
    until = W[3] + dt.timedelta(days=2, hours=12)  # Wednesday of week 3
    weeks = await _clean(db_session, until=until)
    assert weeks == [_week(2), _week(1), _week(0)]
    for ws, we in weeks:
        assert ws.tzinfo is not None and ws.utcoffset() == dt.timedelta(0)
        assert ws.weekday() == 0 and (ws.hour, ws.minute, ws.second) == (0, 0, 0)
        assert we - ws == WEEK
        assert we <= until
    # A week that ends exactly at `until` is included.
    assert (await _clean(db_session, until=W[3]))[0] == _week(2)
    # `until` given in another timezone means the same instant.
    plus2 = dt.timezone(dt.timedelta(hours=2))
    assert await _clean(db_session, until=W[3].astimezone(plus2)) == weeks


async def test_max_weeks_newest_first(db_session):
    await _seed_weeks(db_session, 5)
    db_session.add(_anomaly(W[3] + dt.timedelta(days=1), W[3] + dt.timedelta(days=1, hours=2)))
    await db_session.commit()
    assert await _clean(db_session, until=W[5], max_weeks=2) == [_week(4), _week(2)]
    assert await _clean(db_session, until=W[5], max_weeks=3) == [_week(4), _week(2), _week(1)]
    assert await _clean(db_session, until=W[5], max_weeks=0) == []


async def test_no_rows_no_weeks(db_session):
    assert await _clean(db_session) == []


# ----------------------- excluded spans (ADR-107 D5) ---------------------- #

DAY = dt.timedelta(days=1)


async def test_a_week_that_overlaps_an_excluded_span_is_not_clean(db_session):
    await _seed_weeks(db_session, 5)
    # One day inside week 1.
    assert await _clean(db_session, excluded_spans=[(W[1] + 2 * DAY, W[1] + 3 * DAY)]) == [
        _week(3),
        _week(2),
        _week(0),
    ]
    # An open span from the middle of week 2 removes weeks 2 and 3.
    assert await _clean(db_session, excluded_spans=[(W[2] + 3 * DAY, None)]) == [_week(1), _week(0)]
    # max_weeks counts the weeks that remain.
    assert await _clean(
        db_session, until=W[5], max_weeks=2, excluded_spans=[(W[4] + DAY, W[4] + 2 * DAY)]
    ) == [_week(3), _week(2)]


async def test_the_weeks_around_an_excluded_span_stay_clean(db_session):
    await _seed_weeks(db_session, 4)
    # Exactly week 1, half-open: the end at W[2] does not touch week 2.
    assert await _clean(db_session, excluded_spans=[(W[1], W[2])]) == [_week(3), _week(2), _week(0)]


async def _seed_ongoing_rows_from_week_1(db) -> None:
    await _seed_weeks(db, 4)
    onset = W[1] + 2 * DAY
    db.add(_anomaly(onset, onset, ongoing=True))
    db.add(_det_episode("alert", onset + dt.timedelta(hours=1), None))
    await db.commit()


async def test_an_ongoing_episode_that_starts_in_an_excluded_span_does_not_block_later_weeks(db_session):
    await _seed_ongoing_rows_from_week_1(db_session)
    assert await _clean(db_session, excluded_spans=[(W[1], W[2])]) == [_week(3), _week(2), _week(0)]


async def test_the_same_ongoing_episode_blocks_later_weeks_without_the_span(db_session):
    await _seed_ongoing_rows_from_week_1(db_session)
    assert await _clean(db_session) == [_week(0)]
    # A span that does not hold the onset leaves the rows blocking.
    assert await _clean(db_session, excluded_spans=[(W[0], W[1])]) == []


async def test_without_excluded_spans_the_result_is_unchanged(db_session):
    await _seed_weeks(db_session, 4)
    db_session.add(_anomaly(W[1] + 2 * DAY, W[1] + 2 * DAY + dt.timedelta(hours=6)))
    await db_session.commit()
    expected = [_week(3), _week(2), _week(0)]
    assert await _clean(db_session) == expected
    assert await _clean(db_session, excluded_spans=None) == expected
    assert await _clean(db_session, excluded_spans=[]) == expected


# ----------------------------- timer -------------------------------------- #


async def test_newest_raw_timestamp_skips_synthetic(db_session):
    db_session.add_all(_rows(W0, 4))
    db_session.add_all(_rows(W0 + 4 * STEP, 2, source=f"{SYNTHETIC_SOURCE_PREFIX}x"))
    db_session.add_all(_rows(W0 + 10 * STEP, 2, tenant="t2"))
    await db_session.commit()
    newest = await newest_raw_timestamp(db_session, tenant_id=TENANT, greenhouse_id=GH)
    assert newest == W0 + 3 * STEP
    assert await newest_raw_timestamp(db_session, tenant_id=TENANT, greenhouse_id="none") is None


async def test_scopes_with_rows_after(db_session):
    db_session.add_all(_rows(W0, 4))  # t1/gh1 newest real: W0 + 3 steps
    db_session.add_all(_rows(W0 + 4 * STEP, 2, source=f"{SYNTHETIC_SOURCE_PREFIX}x"))
    db_session.add_all(_rows(W0, 4, gh="gh2"))
    db_session.add_all(_rows(W0, 1, tenant="t2"))
    await db_session.commit()
    result = await scopes_with_rows_after(
        db_session,
        after_by_scope={
            (TENANT, GH): W0 + 3 * STEP,  # only synthetic rows after it
            (TENANT, "gh2"): W0 + 2 * STEP,
            ("t2", GH): None,
            ("t3", GH): None,
        },
    )
    assert result == [(TENANT, "gh2"), ("t2", GH)]


# ------------------ frozen runs, condition (e) (ADR-101 §11.7.7) ---------- #

HOUR = dt.timedelta(hours=1)


def _wk(i: int) -> tuple[dt.datetime, dt.datetime]:
    """Week i from W0, also beyond the six weeks of ``W``."""
    return (W0 + i * WEEK, W0 + (i + 1) * WEEK)


def _flat(
    stretches: dict[int, list[tuple[dt.timedelta, dt.timedelta]]],
    *,
    key: str = "temperature",
    value: float = 18.5,
    gaps: dict[int, list[dt.timedelta]] | None = None,
) -> Callable[[int], dict[str, Any]]:
    """``_full`` rows, but ``key`` holds ``value`` on the rows of each week whose
    offset from the week's Monday lies in ``[a, b]`` (inclusive), and is None at
    the offsets in ``gaps``."""
    gaps = gaps or {}

    def make(i: int) -> dict[str, Any]:
        week, pos = divmod(i, PER_WEEK)
        offset = pos * STEP
        row = _full(i)
        if any(a <= offset <= b for a, b in stretches.get(week, [])):
            row[key] = value
        if offset in gaps.get(week, []):
            row[key] = None
        return row

    return make


async def test_week_with_a_frozen_run_is_not_clean_when_asked(db_session):
    # Week 2: temperature holds one value on consecutive rows 00:00 .. 02:00.
    await _seed_weeks(db_session, 6, _flat({2: [(dt.timedelta(0), 2 * HOUR)]}))
    with_screen = await _clean(db_session, until=_wk(6)[0], exclude_frozen=True)
    assert _wk(2) not in with_screen
    assert with_screen == [_wk(i) for i in (5, 4, 3, 1, 0)]
    without = await _clean(db_session, until=_wk(6)[0])
    assert without == [_wk(i) for i in (5, 4, 3, 2, 1, 0)]


async def test_frozen_run_shorter_than_the_shortest_window_stays_clean(db_session):
    await _seed_weeks(db_session, 6, _flat({2: [(dt.timedelta(0), 90 * dt.timedelta(minutes=1))]}))
    assert await _clean(db_session, until=_wk(6)[0], exclude_frozen=True) == [
        _wk(i) for i in (5, 4, 3, 2, 1, 0)
    ]


async def test_a_non_finite_value_ends_a_frozen_run(db_session):
    # One value on every row 00:00 .. 04:00 except a None at 02:00: two flat
    # stretches of 1 h 30 (00:00-01:30 and 02:30-04:00). Without the None the
    # run would last 4 h.
    make = _flat({2: [(dt.timedelta(0), 4 * HOUR)]}, gaps={2: [2 * HOUR]})
    await _seed_weeks(db_session, 6, make)
    assert await _clean(db_session, until=_wk(6)[0], exclude_frozen=True) == [
        _wk(i) for i in (5, 4, 3, 2, 1, 0)
    ]


async def test_a_frozen_run_on_any_requested_channel_blocks_the_week(db_session):
    await _seed_weeks(db_session, 6, _flat({2: [(dt.timedelta(0), 3 * HOUR)]}, key="humidity"))
    both = await _clean(db_session, until=_wk(6)[0], exclude_frozen=True)
    assert _wk(2) not in both
    assert both == [_wk(i) for i in (5, 4, 3, 1, 0)]
    temp_only = await _clean(db_session, until=_wk(6)[0], keys=["temperature"], exclude_frozen=True)
    assert temp_only == [_wk(i) for i in (5, 4, 3, 2, 1, 0)]


async def test_frozen_weeks_are_replaced_by_older_weeks(db_session):
    stretch = [(dt.timedelta(days=2), dt.timedelta(days=2) + 2 * HOUR)]
    await _seed_weeks(db_session, 8, _flat({7: stretch, 6: stretch}))
    weeks = await _clean(db_session, until=_wk(8)[0], max_weeks=4, exclude_frozen=True)
    assert weeks == [_wk(5), _wk(4), _wk(3), _wk(2)]
    assert await _clean(db_session, until=_wk(8)[0], max_weeks=4) == [_wk(i) for i in (7, 6, 5, 4)]


async def test_frozen_screen_falls_back_when_too_few_weeks_pass(db_session):
    n = SITE_DETECTOR_MIN_CLEAN_WEEKS + 3
    passing = SITE_DETECTOR_MIN_CLEAN_WEEKS - 1
    stretch = [(dt.timedelta(days=1), dt.timedelta(days=1) + 2 * HOUR)]
    # The newest weeks are frozen; the oldest `passing` weeks are not.
    await _seed_weeks(db_session, n, _flat({w: stretch for w in range(passing, n)}))
    for max_weeks in (n, SITE_DETECTOR_MIN_CLEAN_WEEKS):
        without = await _clean(db_session, until=_wk(n)[0], max_weeks=max_weeks)
        assert without == [_wk(i) for i in range(n - 1, n - 1 - max_weeks, -1)]
        assert await _clean(db_session, until=_wk(n)[0], max_weeks=max_weeks, exclude_frozen=True) == without


async def test_without_exclude_frozen_the_result_is_unchanged(db_session):
    await _seed_weeks(db_session, 6, _flat({3: [(dt.timedelta(0), 5 * HOUR)]}))
    without = await _clean(db_session, until=_wk(6)[0])
    assert without == await _clean(db_session, until=_wk(6)[0], exclude_frozen=False)
    assert _wk(3) in without
    assert without == [_wk(i) for i in (5, 4, 3, 2, 1, 0)]
