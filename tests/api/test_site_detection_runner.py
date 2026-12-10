"""Site detection runner: binding, calibration, detection, shadow lifecycle (ADR-030 §3.1, §4, §5).

Every test passes fake detectors through the ``detectors`` seam; the fakes
record the weeks they were calibrated on and the frames they detected on.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Callable

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select

from src.api.services import site_detection_runner as runner
from src.api.services.site_detection_runner import (
    bindings_from_inventory,
    calibrate_site_detectors,
    run_site_detectors,
)
from src.api.services.site_detector_store import upsert_detector_state, upsert_episodes
from src.config import SITE_DETECTOR_ALERTING_ENABLED, SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.db.models import (
    RawReading,
    SiteChannel,
    SiteDetector,
    SiteDetectorEpisode,
    SiteDetectorEvent,
)
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, Inactive

UTC = dt.timezone.utc
TENANT, GH, GH2 = "t_run", "gh_run", "gh_run_2"
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
WEEK = dt.timedelta(days=7)
HOUR = dt.timedelta(hours=1)
W = [W0 + i * WEEK for i in range(12)]
# Default span: inside week 5, so the clean-week candidates are weeks 0..4.
SPAN_START = W[5] + dt.timedelta(days=2)
SPAN_END = W[5] + dt.timedelta(days=3)
T_EP = SPAN_START + 4 * HOUR  # an episode inside the span


def _week(i: int) -> tuple[dt.datetime, dt.datetime]:
    return (W[i], W[i] + WEEK)


def _utc(ts: Any) -> dt.datetime | None:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


# --------------------------------------------------------------------------- #
# fake detector
# --------------------------------------------------------------------------- #


def _ep(onset: dt.datetime, end: dt.datetime | None, *, ongoing: bool = False, evidence=None) -> Episode:
    return Episode(
        channel="temperature",
        channels=("temperature",),
        onset=pd.Timestamp(onset),
        detected=pd.Timestamp(onset),
        end=None if end is None else pd.Timestamp(end),
        ongoing=ongoing,
        evidence={"n": 1} if evidence is None else evidence,
    )


def _covers(frame: pd.DataFrame, ts: dt.datetime) -> bool:
    return len(frame) > 0 and frame.index.min() <= ts <= frame.index.max()


def at(ts: dt.datetime, **kw) -> Callable:
    """Episodes fn: one episode at ``ts`` when the frame covers it (never on a clean week)."""

    def fn(bound, frame, params):
        if not _covers(frame, ts):
            return []
        return [
            Episode(
                channel=bound.channels[0],
                channels=tuple(bound.channels),
                onset=pd.Timestamp(ts),
                detected=pd.Timestamp(ts),
                end=pd.Timestamp(ts + HOUR),
                ongoing=False,
                evidence=kw.get("evidence", {"n": 1}),
            )
        ]

    return fn


def per_week(k: int) -> Callable:
    """Episodes fn: ``k`` episodes at the frame's first hours (out-of-fold counts)."""

    def fn(bound, frame, params):
        if len(frame) == 0:
            return []
        start = frame.index.min()
        return [
            Episode(
                channel=bound.channels[0],
                channels=tuple(bound.channels),
                onset=start + pd.Timedelta(hours=i),
                detected=start + pd.Timedelta(hours=i),
                end=start + pd.Timedelta(hours=i, minutes=30),
                ongoing=False,
                evidence={"n": 1},
            )
            for i in range(k)
        ]

    return fn


class FakeDetector:
    def __init__(
        self,
        detector_id: str = "fake",
        *,
        lookback_hours: float = 6.0,
        episodes: Callable | None = None,
        params: Callable | None = None,
    ) -> None:
        self.detector_id = detector_id
        self.lookback_hours = lookback_hours
        self._episodes = episodes or (lambda bound, frame, params: [])
        self._params = params or (lambda bound, frames: {"weeks": len(frames)})
        self.log: list[tuple] = []

    def plan(self, bindings):
        out = []
        for b in bindings:
            if b.role == "indoor_sensor" and b.status in ("measured", "suspect"):
                out.append(Bound(b.channel_key, (b.channel_key,)))
            else:
                out.append(Inactive(b.channel_key, f"missing: indoor_sensor/{b.channel_key}"))
        return out

    def calibrate(self, bound, clean_frames_by_week):
        self.log.append(("cal", bound.binding_key, frozenset(clean_frames_by_week)))
        return self._params(bound, clean_frames_by_week)

    def detect(self, bound, frame, params):
        lo = frame.index.min() if len(frame) else None
        hi = frame.index.max() if len(frame) else None
        self.log.append(("det", bound.binding_key, lo, hi))
        return self._episodes(bound, frame, params)

    def cal_calls(self) -> list[frozenset]:
        return [e[2] for e in self.log if e[0] == "cal"]

    def run_detects(self) -> list[tuple]:
        """Detect calls on the run frame (not on a clean week)."""
        return [e for e in self.log if e[0] == "det" and e[3] is not None and e[3] >= SPAN_START]


# --------------------------------------------------------------------------- #
# seeding and reading
# --------------------------------------------------------------------------- #


async def _seed(db, *, n_weeks: int = 6, gh: str = GH, channels=None, statuses=None, roles=None) -> None:
    """Hourly rows for ``n_weeks`` weeks from W0, plus inventory rows."""
    db.add_all(
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=gh,
            timestamp=W0 + i * HOUR,
            source="csv",
            data={"temperature": 20 + math.sin(i / 10), "humidity": 60 + math.cos(i / 7)},
        )
        for i in range(n_weeks * 168)
    )
    for key in channels or ["temperature"]:
        db.add(
            SiteChannel(
                tenant_id=TENANT,
                greenhouse_id=gh,
                channel_key=key,
                role=(roles or {}).get(key, "indoor_sensor"),
                quantity=key,
                unit="x",
                status=(statuses or {}).get(key, "measured"),
            )
        )
    await db.commit()


async def _state(db, key: str = "temperature", det: str = "fake", gh: str = GH) -> SiteDetector | None:
    return (
        await db.execute(
            select(SiteDetector)
            .where(
                SiteDetector.tenant_id == TENANT,
                SiteDetector.greenhouse_id == gh,
                SiteDetector.detector_id == det,
                SiteDetector.binding_key == key,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _episodes(db, det: str | None = None, gh: str = GH) -> list[SiteDetectorEpisode]:
    stmt = select(SiteDetectorEpisode).where(
        SiteDetectorEpisode.tenant_id == TENANT, SiteDetectorEpisode.greenhouse_id == gh
    )
    if det is not None:
        stmt = stmt.where(SiteDetectorEpisode.detector_id == det)
    stmt = stmt.order_by(SiteDetectorEpisode.onset_ts).execution_options(populate_existing=True)
    return list((await db.execute(stmt)).scalars().all())


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def _run(db, detectors, *, gh: str = GH, **kw) -> int:
    kw.setdefault("span_start", SPAN_START)
    kw.setdefault("span_end", SPAN_END)
    kw.setdefault("trigger", "upload")
    return await run_site_detectors(db, tenant_id=TENANT, greenhouse_id=gh, detectors=detectors, **kw)


@pytest.fixture
def switch(monkeypatch):
    def set_(detector_id: str, value: bool) -> None:
        monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, detector_id, value)

    return set_


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


def test_bindings_from_inventory_copies_descriptor_as_strings():
    row = SiteChannel(
        tenant_id=TENANT, greenhouse_id=GH, channel_key="t", role="indoor_sensor",
        quantity=None, unit="°C", location=None, status="measured",
    )
    assert bindings_from_inventory([row]) == [
        ChannelBinding(channel_key="t", role="indoor_sensor", quantity="", unit="°C", location="", status="measured")
    ]


async def test_inactive_plan_is_stored_with_reason(db_session):
    await _seed(db_session, channels=["temperature", "humidity"], roles={"humidity": "unclassified"})
    det = FakeDetector()
    await _run(db_session, [det])
    row = await _state(db_session, "humidity")
    assert row.state == "inactive"
    assert row.state_reason == "missing: indoor_sensor/humidity"
    assert row.params is None
    assert all(e[1] != "humidity" for e in det.log)


async def test_fewer_than_min_clean_weeks_is_calibrating_and_writes_no_episode(db_session):
    await _seed(db_session, n_weeks=4)
    det = FakeDetector(episodes=lambda b, f, p: [_ep(W[3] + 2 * WEEK / 7, None, ongoing=True)])
    written = await _run(
        db_session, [det], span_start=W[3] + dt.timedelta(days=2), span_end=W[3] + dt.timedelta(days=3)
    )
    row = await _state(db_session)
    assert row.state == "calibrating"
    assert row.state_reason == f"calibrating: 3 of {SITE_DETECTOR_MIN_CLEAN_WEEKS} clean weeks"
    assert row.params is None and row.budget is None
    assert written == 0
    assert await _episodes(db_session) == []
    assert det.log == []  # neither calibrate nor detect ran
    assert _utc(row.evaluated_to) == W[3] + dt.timedelta(days=3)


async def test_calibrated_binding_is_shadow_when_switch_off(db_session, switch):
    switch("fake", False)
    await _seed(db_session)
    await _run(db_session, [FakeDetector()])
    row = await _state(db_session)
    assert row.state == "shadow"
    assert row.state_reason == "shadow: alerting not enabled"
    assert row.params == {"weeks": 5}
    assert row.clean_weeks_used == 5
    assert _utc(row.calibrated_from) == W[0] and _utc(row.calibrated_to) == W[5]
    assert row.budget["weeks"] == 5 and row.budget["median"] == 0.0


@pytest.mark.parametrize(
    ("switch_on", "per_week_count", "state", "reason"),
    [
        (True, 0, "alerting", None),
        (True, 2, "shadow", "shadow: budget not yet met"),
        (False, 0, "shadow", "shadow: alerting not enabled"),
    ],
)
async def test_alerting_needs_switch_and_budget(db_session, switch, switch_on, per_week_count, state, reason):
    switch("fake", switch_on)
    await _seed(db_session)
    await calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=SPAN_END,
        detectors=[FakeDetector(episodes=per_week(per_week_count))],
    )
    row = await _state(db_session)
    assert (row.state, row.state_reason) == (state, reason)
    assert row.budget["median"] == float(per_week_count)


async def test_budget_is_summed_over_the_kinds_bindings(db_session, switch):
    switch("fake", True)
    # One episode per week per binding: each binding alone meets the budget
    # (median 1), the kind in total over two bindings does not (median 2).
    await _seed(db_session, channels=["temperature", "humidity"])
    await _seed(db_session, gh=GH2, channels=["temperature"])
    for gh in (GH, GH2):
        await calibrate_site_detectors(
            db_session, tenant_id=TENANT, greenhouse_id=gh, until=SPAN_END,
            detectors=[FakeDetector(episodes=per_week(1))],
        )
    for key in ("temperature", "humidity"):
        row = await _state(db_session, key)
        assert row.budget["median"] == 1.0
        assert (row.state, row.state_reason) == ("shadow", "shadow: budget not yet met")
    single = await _state(db_session, "temperature", gh=GH2)
    assert single.state == "alerting"


async def test_out_of_fold_budget_never_detects_on_a_week_it_calibrated_on(db_session):
    await _seed(db_session)
    det = FakeDetector(episodes=per_week(1))
    await calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=SPAN_END, detectors=[det]
    )
    all_weeks = frozenset(pd.Timestamp(W[i]) for i in range(5))
    assert det.log[0] == ("cal", "temperature", all_weeks)
    last_cal: frozenset | None = None
    detected_weeks = []
    for entry in det.log[1:]:
        if entry[0] == "cal":
            last_cal = entry[2]
            continue
        week = entry[2].floor("D") - pd.Timedelta(days=entry[2].weekday())
        assert last_cal is not None
        assert week not in last_cal, f"detected on {week} with params calibrated on it"
        assert last_cal == all_weeks - {week}
        assert entry[3] < week + pd.Timedelta(days=7)  # the frame holds that week only
        detected_weeks.append(week)
    assert sorted(detected_weeks) == sorted(all_weeks)
    row = await _state(db_session)
    assert row.budget["week_counts"] == {W[i].isoformat(): 1 for i in range(5)}


async def test_explicit_clean_weeks_override_is_used(db_session):
    await _seed(db_session, n_weeks=7)
    det = FakeDetector()
    explicit = [_week(i) for i in (1, 2, 3, 5)]
    await calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=W[7], detectors=[det], clean_weeks=explicit
    )
    assert det.cal_calls()[0] == frozenset(pd.Timestamp(W[i]) for i in (1, 2, 3, 5))
    row = await _state(db_session)
    assert row.clean_weeks_used == 4
    assert _utc(row.calibrated_from) == W[1] and _utc(row.calibrated_to) == W[6]


async def test_suspect_channel_suspends_binding(db_session):
    await _seed(db_session, statuses={"temperature": "suspect"})
    det = FakeDetector(episodes=at(T_EP))
    written = await _run(db_session, [det])
    row = await _state(db_session)
    assert row.state == "suspended"
    assert row.state_reason == "suspended: channel temperature suspect"
    assert det.log == []
    assert written == 0 and await _episodes(db_session) == []


async def test_shadow_state_writes_shadow_mode_and_alerting_writes_alert_mode(db_session, switch):
    switch("fake_alert", True)
    switch("fake_shadow", False)
    await _seed(db_session)
    dets = [FakeDetector("fake_alert", episodes=at(T_EP)), FakeDetector("fake_shadow", episodes=at(T_EP))]
    written = await _run(db_session, dets)
    assert written == 2
    assert (await _state(db_session, det="fake_alert")).state == "alerting"
    assert (await _state(db_session, det="fake_shadow")).state == "shadow"
    assert [e.mode for e in await _episodes(db_session, "fake_alert")] == ["alert"]
    assert [e.mode for e in await _episodes(db_session, "fake_shadow")] == ["shadow"]
    ep = (await _episodes(db_session, "fake_alert"))[0]
    assert _utc(ep.onset_ts) == T_EP and ep.trigger == "upload"


async def test_second_run_over_same_span_writes_nothing_new(db_session, switch):
    switch("fake", False)
    await _seed(db_session)
    det = FakeDetector(episodes=at(T_EP))
    await _run(db_session, [det])
    await db_session.commit()
    first = [(e.id, e.mode, _utc(e.onset_ts)) for e in await _episodes(db_session)]
    events = await _count(db_session, SiteDetectorEvent)
    cal_calls = len(det.cal_calls())
    await _run(db_session, [det])
    await db_session.commit()
    assert [(e.id, e.mode, _utc(e.onset_ts)) for e in await _episodes(db_session)] == first
    assert len(first) == 1
    assert await _count(db_session, SiteDetectorEvent) == events
    assert len(det.cal_calls()) == cal_calls  # no recalibration either


async def test_lookback_rows_are_loaded_before_span_start(db_session):
    await _seed(db_session)
    det = FakeDetector(lookback_hours=6.0)
    await _run(db_session, [det])
    (call,) = det.run_detects()
    assert call[2] == pd.Timestamp(SPAN_START - 6 * HOUR)
    assert call[3] == pd.Timestamp(SPAN_END)  # span_end is inclusive


async def test_episode_ending_before_span_start_is_not_written(db_session):
    await _seed(db_session)

    def eps(bound, frame, params):
        if not _covers(frame, SPAN_START):
            return []
        return [
            _ep(SPAN_START - 5 * HOUR, SPAN_START - HOUR),  # in lookback only
            _ep(SPAN_START - 2 * HOUR, SPAN_START + HOUR),  # reaches into the span
            _ep(SPAN_START + 3 * HOUR, None, ongoing=True),
        ]

    written = await _run(db_session, [FakeDetector(episodes=eps)])
    onsets = [_utc(e.onset_ts) for e in await _episodes(db_session)]
    assert onsets == [SPAN_START - 2 * HOUR, SPAN_START + 3 * HOUR]
    assert written == 2


async def test_detector_exception_does_not_break_caller_transaction(db_session, monkeypatch):
    await _seed(db_session)

    def boom(bound, frame, params):
        if _covers(frame, SPAN_START):
            raise RuntimeError("detector bug")
        return []

    # The caller's own pending row, not yet flushed.
    db_session.add(
        RawReading(tenant_id=TENANT, greenhouse_id="caller", timestamp=W0, source="csv", data={"a": 1.0})
    )
    assert await _run(db_session, [FakeDetector(episodes=boom)]) == 0

    # An infrastructure failure outside any detector is swallowed as well.
    db_session.add(
        RawReading(tenant_id=TENANT, greenhouse_id="caller", timestamp=W0 + HOUR, source="csv", data={"a": 2.0})
    )

    async def broken_frame(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(runner, "load_channel_frame", broken_frame)
    assert await _run(db_session, [FakeDetector(episodes=at(T_EP))], calibrate=False) == 0
    with pytest.raises(RuntimeError, match="database gone"):
        await _run(db_session, [FakeDetector()], calibrate=False, raise_on_error=True)

    await db_session.commit()
    n = (
        await db_session.execute(
            select(func.count()).select_from(RawReading).where(RawReading.greenhouse_id == "caller")
        )
    ).scalar_one()
    assert n == 2
    assert await _episodes(db_session) == []


async def test_invalid_evidence_fails_only_that_detector(db_session):
    await _seed(db_session)
    bad_evidence = FakeDetector("bad_evidence", episodes=at(T_EP, evidence={"x": float("nan")}))
    bad_params = FakeDetector("bad_params", episodes=at(T_EP), params=lambda b, f: {"x": np.float64(1.0)})
    good = FakeDetector("good", episodes=at(T_EP))
    written = await _run(db_session, [bad_evidence, bad_params, good])
    assert written == 1
    assert [e.detector_id for e in await _episodes(db_session)] == ["good"]
    assert (await _state(db_session, det="bad_params")) is None  # its writes rolled back
    bad_row = await _state(db_session, det="bad_evidence")
    assert bad_row.state == "shadow" and bad_row.evaluated_to is None
    assert _utc((await _state(db_session, det="good")).evaluated_to) == SPAN_END


async def _alerting_with_alerts(db, gh: str, per_week_counts: dict[int, int]) -> None:
    await upsert_detector_state(
        db, tenant_id=TENANT, greenhouse_id=gh, detector_id="fake", binding_key="temperature",
        state="alerting", reason=None, channels=["temperature"], params={"k": 1},
        budget={"median": 0.0, "p90": 0.0, "max": 0.0, "weeks": 5, "week_counts": {}},
        clean_weeks_used=5,
    )
    for week, n in per_week_counts.items():
        await upsert_episodes(
            db, tenant_id=TENANT, greenhouse_id=gh, detector_id="fake", binding_key="temperature",
            episodes=[_ep(W[week] + i * 2 * HOUR, W[week] + (i * 2 + 1) * HOUR) for i in range(n)],
            mode="alert", trigger="timer",
        )
    await db.commit()


async def test_demotion_after_two_weeks_over_p90(db_session, switch):
    switch("fake", True)
    await _seed(db_session)
    await _seed(db_session, gh=GH2)
    # The two newest complete weeks before SPAN_END are weeks 3 and 4.
    await _alerting_with_alerts(db_session, GH, {3: 4, 4: 4})
    await _alerting_with_alerts(db_session, GH2, {3: 3, 4: 5})  # only one week over p90 = 3
    for gh in (GH, GH2):
        await _run(db_session, [FakeDetector()], gh=gh, calibrate=False)

    row = await _state(db_session)
    assert (row.state, row.state_reason) == ("shadow", "shadow: over budget")
    event = (
        await db_session.execute(
            select(SiteDetectorEvent).where(
                SiteDetectorEvent.greenhouse_id == GH, SiteDetectorEvent.new_state == "shadow"
            )
        )
    ).scalar_one()
    assert (event.old_state, event.reason) == ("alerting", "shadow: over budget")
    assert (await _state(db_session, gh=GH2)).state == "alerting"

    # A demoted binding is not promoted again before it recalibrates.
    await _run(db_session, [FakeDetector()], gh=GH, calibrate=True)
    row = await _state(db_session)
    assert (row.state, row.state_reason) == ("shadow", "shadow: over budget")


async def test_recalibration_only_after_enough_new_clean_weeks(db_session):
    await _seed(db_session, n_weeks=10)
    det = FakeDetector()

    async def calibrate(until_week: int) -> None:
        await calibrate_site_detectors(
            db_session, tenant_id=TENANT, greenhouse_id=GH, until=W[until_week], detectors=[det]
        )

    await calibrate(5)  # 5 clean weeks: full calibration + 5 out-of-fold folds
    assert len(det.cal_calls()) == 1 + 5
    assert (await _state(db_session)).clean_weeks_used == 5
    for until_week in (6, 7, 8):  # 6..8 clean weeks: fewer than 5 + 4
        await calibrate(until_week)
        assert len(det.cal_calls()) == 6
        assert (await _state(db_session)).clean_weeks_used == 5
    await calibrate(9)  # 9 = 5 + SITE_DETECTOR_MIN_CLEAN_WEEKS
    assert len(det.cal_calls()) == 6 + 1 + 9
    row = await _state(db_session)
    assert row.clean_weeks_used == 9
    assert row.params == {"weeks": 9}
    assert _utc(row.calibrated_from) == W[0] and _utc(row.calibrated_to) == W[9]
