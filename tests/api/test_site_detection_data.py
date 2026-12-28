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
from src.db.models import (
    AnomalyEpisodeRecord,
    CalibrationScreenSpan,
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


def _anomaly(
    onset: dt.datetime, end: dt.datetime, *, tenant: str = TENANT, ongoing: bool = False, detector: str = "stuck_fault"
):
    return AnomalyEpisodeRecord(
        tenant_id=tenant,
        greenhouse_id=GH,
        channel="temperature",
        detector=detector,
        fault_type=detector,
        onset_ts=onset,
        end_ts=end,
        detected_ts=end,
        severity="warning",
        is_ongoing=ongoing,
    )


def _screen(
    onset: dt.datetime,
    end: dt.datetime,
    *,
    tenant: str = TENANT,
    gh: str = GH,
    channel: str = "measured_pipe_1_temp",
):
    """A rolling-z calibration screen row (ADR-101 section 11.7.9)."""
    return CalibrationScreenSpan(
        tenant_id=tenant,
        greenhouse_id=gh,
        source="rolling_z",
        channel=channel,
        onset_ts=onset,
        end_ts=end,
    )


def _det_episode(mode: str, onset: dt.datetime, end: dt.datetime | None, *, detector_id: str = "stuck_jitter"):
    return SiteDetectorEpisode(
        tenant_id=TENANT,
        greenhouse_id=GH,
        detector_id=detector_id,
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


async def test_an_alert_row_takes_its_weeks_out_of_later_calibrations_and_a_shadow_row_does_not(db_session):
    # F22 (ADR-101 sections 11.10.4, 11.10.9): once setpoint_not_reached and
    # pinned_at_limit alert, their rows block their weeks under rules (b) and (c).
    await _seed_weeks(db_session, 4)
    baseline = await _clean(db_session)
    assert baseline == [_week(3), _week(2), _week(1), _week(0)]
    without_w = [_week(3), _week(2), _week(0)]
    onset, end = W[1] + dt.timedelta(days=2), W[1] + dt.timedelta(days=2, hours=6)  # inside W = _week(1)

    async def clean_with(*rows) -> list[tuple[dt.datetime, dt.datetime]]:
        db_session.add_all(rows)
        await db_session.commit()
        result = await _clean(db_session)
        for row in rows:
            await db_session.delete(row)
        await db_session.commit()
        return result

    # select_clean_weeks does not read the detector id; the ids are there to name the F22 case.
    for kind in ("setpoint_not_reached", "pinned_at_limit"):
        assert await clean_with(_det_episode("shadow", onset, end, detector_id=kind)) == baseline, kind
        assert await clean_with(_det_episode("alert", onset, end, detector_id=kind)) == without_w, kind
        assert await clean_with(_anomaly(onset, end, detector=kind)) == without_w, kind
        both = (_det_episode("alert", onset, end, detector_id=kind), _anomaly(onset, end, detector=kind))
        assert await clean_with(*both) == without_w, kind
    assert await _clean(db_session) == baseline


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


# ------------------ calibration screen, condition (e) -------------------- #
# ADR-101 section 11.7.9: the weeks the upload's rolling-z rule flags are kept
# as calibration_screen_spans rows and block their weeks as anomaly rows do.


async def test_a_screen_span_blocks_its_week(db_session):
    await _seed_weeks(db_session, 4)
    assert await _clean(db_session) == [_week(3), _week(2), _week(1), _week(0)]
    db_session.add(_screen(W[1] + 2 * DAY, W[1] + 2 * DAY + dt.timedelta(minutes=20)))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(2), _week(0)]
    # Every channel key set and every caller sees it: no kind, no argument.
    assert await _clean(db_session, keys=["temperature"]) == [_week(3), _week(2), _week(0)]


async def test_a_screen_span_of_another_tenant_or_greenhouse_blocks_nothing(db_session):
    await _seed_weeks(db_session, 4)
    db_session.add(_screen(W[1] + DAY, W[1] + DAY + dt.timedelta(hours=1), tenant="t2"))
    db_session.add(_screen(W[2] + DAY, W[2] + DAY + dt.timedelta(hours=1), gh="gh2"))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(2), _week(1), _week(0)]


async def test_a_screen_span_blocks_the_same_weeks_as_an_anomaly_row_of_the_same_span(db_session):
    await _seed_weeks(db_session, 4)
    nothing = await _clean(db_session)
    assert nothing == [_week(3), _week(2), _week(1), _week(0)]
    cases = {
        "inside one week": (W[1] + 3 * DAY, W[1] + 3 * DAY + dt.timedelta(hours=2)),
        "crosses a week boundary": (W[2] - dt.timedelta(hours=1), W[2] + dt.timedelta(hours=1)),
        "ends exactly at a week start": (W[1] + 6 * DAY, W[2]),
        "ends exactly at the oldest week start": (W[0] - dt.timedelta(hours=2), W[0]),
    }
    for name, (onset, end) in cases.items():
        row = _screen(onset, end)
        db_session.add(row)
        await db_session.commit()
        as_screen = await _clean(db_session)
        await db_session.delete(row)
        await db_session.commit()

        row = _anomaly(onset, end)
        db_session.add(row)
        await db_session.commit()
        as_anomaly = await _clean(db_session)
        await db_session.delete(row)
        await db_session.commit()

        assert as_screen == as_anomaly, name
        assert as_screen != nothing, name
    assert await _clean(db_session) == nothing


async def test_a_screen_span_with_its_onset_in_an_excluded_span_blocks_no_week(db_session):
    await _seed_weeks(db_session, 4)
    # Onset in week 1, end in week 2.
    db_session.add(_screen(W[1] + 5 * DAY, W[2] + DAY))
    await db_session.commit()
    assert await _clean(db_session) == [_week(3), _week(0)]
    # Week 1 is marked: it is dropped, and the row (onset inside it) leaves week 2 clean.
    assert await _clean(db_session, excluded_spans=[(W[1], W[2])]) == [_week(3), _week(2), _week(0)]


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
