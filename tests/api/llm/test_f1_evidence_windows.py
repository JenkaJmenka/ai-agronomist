"""F1 evidence windows (ADR-031 §5: review-f1 S3, N2, N3).

S3: the episode window is capped at 24 h like the baseline, and span_minutes
says how long each window is. N3: a real episode reads only real raw rows; a
synthetic episode reads its injected rows too. N2: the Setpoint items show the
band the band-breach detector itself would pick (its ``_is_day`` and
``_pick_band``), never a re-implementation of them.
"""
from __future__ import annotations

import datetime as dt

import pytest

from src.api.services.llm.evidence import build_f1_evidence
from src.db.models import AnomalyEpisodeRecord, OperationalConfig, RawReading, SiteChannel
from src.models.band_breach_detector import _is_day, _pick_band

TENANT = "tenant_acme_77"
GH = "gh_north_42"
CH = "air_temp"
ONSET = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
NIGHT_ONSET = dt.datetime(2026, 12, 1, 23, 0, tzinfo=dt.timezone.utc)
DAY = dt.timedelta(hours=24)
CAP = 8  # pinned in env by _pin_cap(), so the builder's cap does not depend on the host


@pytest.fixture(autouse=True)
def _pin_cap(monkeypatch):
    """The builder reads LLM_MAX_SERIES_LEN at call time; pin it to CAP."""
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(CAP))


def _episode(onset=ONSET, end=None, **kw) -> AnomalyEpisodeRecord:
    base = dict(
        id="ep-1", tenant_id=TENANT, greenhouse_id=GH, channel=CH, detector="statistical",
        fault_type="band_breach", onset_ts=onset, end_ts=end if end is not None else onset + dt.timedelta(hours=2),
        detected_ts=onset, severity="high", is_ongoing=False, path="live", channels=[CH],
        detectors=["statistical"], peak_score=0.8,
    )
    base.update(kw)
    return AnomalyEpisodeRecord(**base)


def _chan(key=CH) -> SiteChannel:
    return SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key=key, status="measured", role="unclassified")


def _reading(ts: dt.datetime, value: float, source: str | None = None) -> RawReading:
    return RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=ts, data={CH: value}, source=source)


def _series(start: dt.datetime, end: dt.datetime, step_min: int, value=20.0) -> list[RawReading]:
    out, ts = [], start
    while ts <= end:
        out.append(_reading(ts, value))
        ts += dt.timedelta(minutes=step_min)
    return out


def _count_in(rows: list[RawReading], lo: dt.datetime, hi: dt.datetime, *, hi_inclusive=True) -> int:
    return sum(lo <= r.timestamp <= hi if hi_inclusive else lo <= r.timestamp < hi for r in rows)


async def _seed(db, *rows):
    db.add_all(rows)
    await db.commit()


async def _build(db):
    return await build_f1_evidence(db, episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH)


def _window(pack, channel=CH):
    [w] = [w for w in pack.channel_windows if w.channel == channel]
    return w


# --- S3: 24 h cap and span_minutes -------------------------------------------------

LONG_END = ONSET + dt.timedelta(days=3)


def _long_rows() -> list[RawReading]:
    """One reading every 30 min from 2 days before the onset to the end of a 3-day episode."""
    return _series(ONSET - dt.timedelta(days=2), LONG_END, 30)


async def test_long_episode_window_is_capped(db_session):
    rows = _long_rows()
    await _seed(db_session, _episode(end=LONG_END), _chan(), *rows)
    pack = await _build(db_session)
    w = _window(pack)

    expected_ep = _count_in(rows, ONSET, ONSET + DAY)
    expected_base = _count_in(rows, ONSET - DAY, ONSET, hi_inclusive=False)
    assert expected_ep == 49 and expected_base == 48  # the seed is what the test claims
    assert w.episode.count == expected_ep
    assert w.episode.span_minutes == 1440.0
    assert w.baseline.count == expected_base
    assert w.baseline.span_minutes == 1440.0
    # The episode itself is still described whole.
    assert pack.episode.duration_minutes == 4320.0
    assert pack.episode.end == LONG_END


async def test_short_episode_window_is_whole_episode(db_session):
    end = ONSET + dt.timedelta(hours=2)
    rows = _series(ONSET - dt.timedelta(hours=4), end + dt.timedelta(hours=2), 10)
    await _seed(db_session, _episode(end=end), _chan(), *rows)
    w = _window(await _build(db_session))

    assert w.episode.span_minutes == 120.0
    assert w.baseline.span_minutes == 120.0
    assert w.episode.count == _count_in(rows, ONSET, end) == 13
    assert w.baseline.count == _count_in(rows, ONSET - dt.timedelta(hours=2), ONSET, hi_inclusive=False) == 12


async def test_zero_length_episode(db_session):
    rows = _series(ONSET - dt.timedelta(hours=2), ONSET + dt.timedelta(hours=2), 10)
    await _seed(db_session, _episode(end=ONSET), _chan(), *rows)
    pack = await _build(db_session)
    w = _window(pack)

    assert pack.episode.duration_minutes == 0.0
    assert w.baseline.count == 0
    assert w.baseline.span_minutes == 0.0
    assert w.episode.span_minutes == 0.0
    # Readings exist before the onset; a non-zero baseline would mean the empty window read them.
    assert _count_in(rows, ONSET - dt.timedelta(hours=2), ONSET, hi_inclusive=False) > 0


async def test_query_reads_no_row_after_the_window(db_session):
    rows = _long_rows()
    outlier_ts = ONSET + DAY + dt.timedelta(minutes=15)  # inside the episode, after the window
    assert ONSET + DAY < outlier_ts < LONG_END
    await _seed(db_session, _episode(end=LONG_END), _chan(), *rows, _reading(outlier_ts, 999.0))
    w = _window(await _build(db_session))

    assert w.episode.count == 49
    assert w.episode.max == 20.0


# --- N3: provenance filter ------------------------------------------------------------

SPIKE = 500.0


def _mixed_rows() -> list[RawReading]:
    """Real rows (source None and 'csv') every 10 min, injected spikes in between."""
    end = ONSET + dt.timedelta(hours=2)
    real = _series(ONSET - dt.timedelta(hours=2), end, 10)
    for i, r in enumerate(real):
        if i % 2:
            r.source = "csv"
    spikes = [
        _reading(ONSET + dt.timedelta(minutes=m), SPIKE, source="synthetic:spike")
        for m in (5, 35, 65)
    ]
    return real + spikes


async def test_synthetic_rows_excluded_for_real_episode(db_session):
    rows = _mixed_rows()
    await _seed(db_session, _episode(source=None), _chan(), *rows)
    w = _window(await _build(db_session))

    real_in_ep = sum(
        ONSET <= r.timestamp <= ONSET + dt.timedelta(hours=2) and r.source != "synthetic:spike" for r in rows
    )
    assert real_in_ep == 13
    assert w.episode.count == real_in_ep
    assert w.episode.max == 20.0
    assert w.baseline.count == 12


async def test_synthetic_rows_included_for_synthetic_episode(db_session):
    rows = _mixed_rows()
    await _seed(db_session, _episode(source="synthetic:spike"), _chan(), *rows)
    w = _window(await _build(db_session))

    assert w.episode.max == SPIKE
    assert w.episode.count == 13 + 3


# --- N2: the detector's day/night band ------------------------------------------------

BANDS = {CH: {"day": [18, 24], "night": [16, 20]}}


async def _setpoints(db, cfg, onset=NIGHT_ONSET, channels=(CH,)):
    await _seed(
        db,
        _episode(onset=onset, channels=list(channels), channel=channels[0]),
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json=cfg),
    )
    pack = await _build(db)
    return {s.channel: (s.band_low, s.band_high) for s in pack.setpoints}


async def test_night_onset_gets_night_band(db_session):
    dw = {"start_hour": 6, "end_hour": 20}
    got = await _setpoints(db_session, {"setpoints": BANDS, "day_window": dw})

    detector = _pick_band(BANDS, CH, is_day=_is_day(NIGHT_ONSET.hour, dw))
    assert detector == (16.0, 20.0)
    assert got == {CH: detector}


async def test_null_night_falls_back_to_day_band(db_session):
    dw = {"start_hour": 6, "end_hour": 20}
    sp = {CH: {"day": [18, 24], "night": None}}
    got = await _setpoints(db_session, {"setpoints": sp, "day_window": dw})

    assert _is_day(NIGHT_ONSET.hour, dw) is False
    detector = _pick_band(sp, CH, is_day=False)
    assert detector == (18.0, 24.0)
    assert got == {CH: detector}


async def test_missing_day_window_uses_detector_default(db_session):
    got = await _setpoints(db_session, {"setpoints": BANDS})

    assert _is_day(NIGHT_ONSET.hour, {}) is False  # detector default window is 6-22
    detector = _pick_band(BANDS, CH, is_day=_is_day(NIGHT_ONSET.hour, {}))
    assert detector == (16.0, 20.0)
    assert got == {CH: detector}


async def test_band_the_detector_rejects_gives_no_setpoint(db_session):
    sp = {CH: {"day": [24, 18]}, "humidity": {"day": [60, 80]}}
    got = await _setpoints(db_session, {"setpoints": sp}, onset=ONSET)

    assert _is_day(ONSET.hour, {}) is True
    assert _pick_band(sp, CH, is_day=True) is None
    assert _pick_band(sp, "humidity", is_day=True) == (60.0, 80.0)
    assert got == {"humidity": (60.0, 80.0)}


async def test_malformed_day_window_gives_no_setpoints(db_session):
    dw = {"start_hour": "six", "end_hour": 20}
    with pytest.raises(ValueError):
        _is_day(NIGHT_ONSET.hour, dw)  # the detector rejects this window
    got = await _setpoints(db_session, {"setpoints": BANDS, "day_window": dw})

    assert got == {}


async def test_malformed_day_window_control_valid_window_gives_setpoints(db_session):
    """Control for the test above: the same bands with a valid window do produce a setpoint."""
    got = await _setpoints(db_session, {"setpoints": BANDS, "day_window": {"start_hour": 6, "end_hour": 20}})
    assert got == {CH: (16.0, 20.0)}
