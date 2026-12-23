"""Site detection runner and the marked regime periods (ADR-107 D2, D3, D5, D6, D7; task RP-3).

The runner fills the site context from ``greenhouse_regime_periods`` and acts on
it in three places: clean weeks (a marked week is never one, and params learned
on a week marked later are stale), silence (an episode of a crop-assumption
binding whose onset lies in a marked period is not written) and the context /
continuation of a kind that declares ``detects_with_context`` /
``continues_episodes``.

Fake detectors here are this file's own; the declarations are class attributes,
as the runner reads them.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Callable, Optional

import pandas as pd
import pytest
from sqlalchemy import select

from src.api.services.site_detection_runner import calibrate_site_detectors, run_site_detectors
from src.api.services.site_detector_store import upsert_episodes
from src.config import SITE_DETECTOR_ALERTING_ENABLED, SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.db.models import GreenhouseRegimePeriod, RawReading, SiteDetector, SiteDetectorEpisode
from src.models.site_detection import site_context
from src.models.site_detection.contracts import Bound, Episode, SiteContext

UTC = dt.timezone.utc
TENANT, GH, GH2 = "t_regime", "gh_regime", "gh_regime_2"
WEEK = dt.timedelta(days=7)
DAY = dt.timedelta(days=1)
HOUR = dt.timedelta(hours=1)
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
W = [W0 + i * WEEK for i in range(12)]
# Inside week 6: the clean-week candidates of a run are weeks 0..5.
SPAN_START = W[6] + 2 * DAY
SPAN_END = W[6] + 3 * DAY
T_EP = SPAN_START + 4 * HOUR

_UNSET = object()


# --------------------------------------------------------------------------- #
# fake detectors
# --------------------------------------------------------------------------- #


def at(ts: dt.datetime, *, end: Optional[dt.datetime] = None) -> Callable:
    """Episodes fn: one episode at ``ts`` when the frame covers it (never on a clean week)."""

    def fn(bound, frame):
        if len(frame) == 0 or not (frame.index.min() <= ts <= frame.index.max()):
            return []
        return [
            Episode(
                channel=bound.channels[0],
                channels=tuple(bound.channels),
                onset=pd.Timestamp(ts),
                detected=pd.Timestamp(ts),
                end=pd.Timestamp(end if end is not None else ts + HOUR),
                ongoing=False,
                evidence={"n": 1},
            )
        ]

    return fn


class RegimeFake:
    """No declaration: plain two-argument calibrate, three-argument detect."""

    def __init__(self, detector_id: str = "regime_fake", *, episodes: Optional[Callable] = None) -> None:
        self.detector_id = detector_id
        self.lookback_hours = 6.0
        self._episodes = episodes or (lambda bound, frame: [])
        self.cal_weeks: list[frozenset] = []
        self.detect_contexts: list[Any] = []

    def plan(self, bindings):
        return [Bound("a", ("a",))]

    def calibrate(self, bound, clean_frames_by_week):
        self.cal_weeks.append(frozenset(pd.Timestamp(k).to_pydatetime() for k in clean_frames_by_week))
        return {"weeks": len(clean_frames_by_week)}

    def detect(self, bound, frame, params):
        return self._episodes(bound, frame)


class CropFake(RegimeFake):
    """Declares a crop assumption for every episode."""

    declares_crop_assumption = True

    def assumes_crop(self, bound, context, episode):
        return True


class UndeclaredCropFake(RegimeFake):
    """Says True per episode but does not declare: the runner must not ask it."""

    def assumes_crop(self, bound, context, episode):
        return True


class DeclaredNoAssumptionFake(RegimeFake):
    """Declares, but says this episode assumes no crop (a sensor fault)."""

    declares_crop_assumption = True

    def assumes_crop(self, bound, context, episode):
        return False


class ContextFake(RegimeFake):
    """``detects_with_context = True``: records the context of every detect call."""

    detects_with_context = True

    def detect(self, bound, frame, params, context=_UNSET):
        self.detect_contexts.append(context)
        return self._episodes(bound, frame)


class TruthyContextFake(RegimeFake):
    """``detects_with_context = 1`` is not exactly True: the three-argument call (a fourth raises)."""

    detects_with_context = 1


class AcceptingFake(RegimeFake):
    """``accepts_site_context = True``: records the context of every calibrate call."""

    accepts_site_context = True

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.contexts: list[Optional[SiteContext]] = []

    def calibrate(self, bound, clean_frames_by_week, context=None):
        self.contexts.append(context)
        return super().calibrate(bound, clean_frames_by_week)


class ContinuingFake(RegimeFake):
    continues_episodes = True
    episode_gap_hours = 72.0


class TruthyContinuingFake(RegimeFake):
    continues_episodes = 1
    episode_gap_hours = 72.0


# --------------------------------------------------------------------------- #
# seeding and reading
# --------------------------------------------------------------------------- #


def _data(ts: dt.datetime, i: int) -> dict:
    return {"a": 20 + math.sin(i / 10)}


async def _seed_weeks(db, week_starts, *, gh: str = GH) -> None:
    for ws in week_starts:
        db.add_all(
            RawReading(
                tenant_id=TENANT,
                greenhouse_id=gh,
                timestamp=ws + i * HOUR,
                source="csv",
                data=_data(ws + i * HOUR, i),
            )
            for i in range(168)
        )
    await db.commit()


async def _mark(
    db, kind: str, start: dt.date, end: Optional[dt.date], *, gh: str = GH, tenant: str = TENANT
) -> str:
    row = GreenhouseRegimePeriod(tenant_id=tenant, greenhouse_id=gh, kind=kind, start_date=start, end_date=end)
    db.add(row)
    await db.commit()
    return row.id


async def _row(db, det: str, key: str = "a") -> Optional[SiteDetector]:
    return (
        await db.execute(
            select(SiteDetector)
            .where(
                SiteDetector.tenant_id == TENANT,
                SiteDetector.greenhouse_id == GH,
                SiteDetector.detector_id == det,
                SiteDetector.binding_key == key,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _episodes(db, det: str, key: str = "a") -> list[tuple[dt.datetime, Optional[dt.datetime], str]]:
    rows = (
        await db.execute(
            select(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.end_ts, SiteDetectorEpisode.mode)
            .where(
                SiteDetectorEpisode.tenant_id == TENANT,
                SiteDetectorEpisode.greenhouse_id == GH,
                SiteDetectorEpisode.detector_id == det,
                SiteDetectorEpisode.binding_key == key,
            )
            .order_by(SiteDetectorEpisode.onset_ts)
        )
    ).all()
    return [(_utc(o), _utc(e), m) for o, e, m in rows]


def _utc(ts: Any) -> Optional[dt.datetime]:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


async def _calibrate(db, detectors, *, until: dt.datetime = SPAN_END, **kw) -> None:
    await calibrate_site_detectors(
        db, tenant_id=TENANT, greenhouse_id=GH, until=until, detectors=detectors, raise_on_error=True, **kw
    )


async def _run(db, detectors, **kw) -> int:
    kw.setdefault("span_start", SPAN_START)
    kw.setdefault("span_end", SPAN_END)
    kw.setdefault("trigger", "upload")
    kw.setdefault("raise_on_error", True)
    return await run_site_detectors(db, tenant_id=TENANT, greenhouse_id=GH, detectors=detectors, **kw)


async def _store_episode(
    db, det: str, onset: dt.datetime, end: Optional[dt.datetime], *, key: str = "a", mode: str = "shadow"
) -> None:
    await upsert_episodes(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        detector_id=det,
        binding_key=key,
        episodes=[
            Episode(
                channel="a",
                channels=("a",),
                onset=pd.Timestamp(onset),
                detected=pd.Timestamp(onset),
                end=None if end is None else pd.Timestamp(end),
                ongoing=end is None,
                evidence={"n": 1},
            )
        ],
        mode=mode,
        trigger="upload",
    )
    await db.commit()


# --------------------------------------------------------------------------- #
# the context
# --------------------------------------------------------------------------- #


async def test_the_context_holds_the_stored_periods_as_utc_day_spans(db_session):
    await _seed_weeks(db_session, W[:6])
    empty_id = await _mark(db_session, "empty", dt.date(2026, 4, 21), dt.date(2026, 4, 22))
    open_id = await _mark(db_session, "no_crop", dt.date(2026, 5, 4), None)
    # Another greenhouse and another tenant: not in this scope's context.
    await _mark(db_session, "empty", dt.date(2026, 3, 3), dt.date(2026, 3, 4), gh=GH2)
    await _mark(db_session, "empty", dt.date(2026, 3, 5), dt.date(2026, 3, 6), tenant="t_other")
    det = AcceptingFake()
    await _calibrate(db_session, [det])

    assert det.contexts, "calibrate was not called"
    ctx = det.contexts[0]
    assert site_context.regime_spans(ctx) == [
        (pd.Timestamp("2026-04-21T00:00:00Z"), pd.Timestamp("2026-04-23T00:00:00Z")),
        (pd.Timestamp("2026-05-04T00:00:00Z"), None),
    ]
    first = site_context.regime_at(ctx, dt.datetime(2026, 4, 22, 23, 59, tzinfo=UTC))
    assert first is not None and (first.period_id, first.kind) == (empty_id, "empty")
    # The day after end_date is outside (end exclusive), the day before start_date too.
    assert site_context.regime_at(ctx, dt.datetime(2026, 4, 23, 0, 0, tzinfo=UTC)) is None
    assert site_context.regime_at(ctx, dt.datetime(2026, 4, 20, 23, 59, tzinfo=UTC)) is None
    later = site_context.regime_at(ctx, dt.datetime(2027, 1, 1, tzinfo=UTC))
    assert later is not None and (later.period_id, later.kind) == (open_id, "no_crop")
    assert site_context.regime_at(ctx, dt.datetime(2026, 3, 3, 12, tzinfo=UTC)) is None
    assert site_context.regime_at(ctx, dt.datetime(2026, 3, 5, 12, tzinfo=UTC)) is None
    assert all(c == ctx for c in det.contexts)


# --------------------------------------------------------------------------- #
# clean weeks (D5)
# --------------------------------------------------------------------------- #


async def test_a_marked_week_is_not_used_for_calibration(db_session):
    await _seed_weeks(db_session, W[:6])
    await _mark(db_session, "empty", (W[2] + 2 * DAY).date(), (W[2] + 2 * DAY).date())
    det = RegimeFake()
    await _calibrate(db_session, [det])

    assert det.cal_weeks, "calibrate was not called"
    assert det.cal_weeks[0] == frozenset(W[i] for i in (0, 1, 3, 4, 5))
    assert (await _row(db_session, "regime_fake")).clean_weeks_used == 5

    # Explicit clean weeks given by a caller are filtered too.
    explicit = RegimeFake("regime_explicit")
    await _calibrate(db_session, [explicit], clean_weeks=[(W[i], W[i] + WEEK) for i in range(6)])
    assert explicit.cal_weeks[0] == frozenset(W[i] for i in (0, 1, 3, 4, 5))


async def test_a_binding_calibrated_on_a_week_that_is_marked_later_is_recalibrated_without_it(db_session):
    await _seed_weeks(db_session, W[:6])
    det = RegimeFake()
    await _calibrate(db_session, [det])
    row = await _row(db_session, "regime_fake")
    assert row.params == {"weeks": 6} and row.clean_weeks_used == 6
    assert len(row.budget["week_counts"]) == 6
    calls = len(det.cal_weeks)

    await _mark(db_session, "no_crop", (W[2] + DAY).date(), (W[2] + DAY).date())
    await _calibrate(db_session, [det])

    assert len(det.cal_weeks) > calls, "the binding kept its stale params"
    assert det.cal_weeks[calls] == frozenset(W[i] for i in (0, 1, 3, 4, 5))
    row = await _row(db_session, "regime_fake")
    assert row.params == {"weeks": 5}
    assert row.clean_weeks_used == 5
    assert W[2].isoformat() not in row.budget["week_counts"]
    assert row.state == "shadow"


async def test_it_goes_to_calibrating_when_too_few_clean_weeks_remain(db_session):
    await _seed_weeks(db_session, W[:SITE_DETECTOR_MIN_CLEAN_WEEKS])
    until = W[SITE_DETECTOR_MIN_CLEAN_WEEKS]
    det = RegimeFake()
    await _calibrate(db_session, [det], until=until)
    assert (await _row(db_session, "regime_fake")).state == "shadow"

    await _mark(db_session, "empty", (W[1] + DAY).date(), (W[1] + 2 * DAY).date())
    await _calibrate(db_session, [det], until=until)

    row = await _row(db_session, "regime_fake")
    assert row.state == "calibrating"
    assert row.state_reason == (
        f"calibrating: {SITE_DETECTOR_MIN_CLEAN_WEEKS - 1} of {SITE_DETECTOR_MIN_CLEAN_WEEKS} clean weeks"
    )


# --------------------------------------------------------------------------- #
# silence (D6)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("alerting", [False, True], ids=["shadow", "alerting"])
async def test_an_episode_of_a_crop_assumption_binding_with_onset_in_a_marked_period_is_not_written(
    db_session, monkeypatch, alerting
):
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "crop_fake", alerting)
    await _seed_weeks(db_session, W[:7])
    await _mark(db_session, "empty", T_EP.date(), T_EP.date())
    det = CropFake("crop_fake", episodes=at(T_EP))
    written = await _run(db_session, [det])

    assert written == 0
    assert await _episodes(db_session, "crop_fake") == []
    row = await _row(db_session, "crop_fake")
    assert row.state == ("alerting" if alerting else "shadow")
    assert _utc(row.evaluated_to) == SPAN_END


async def test_the_same_episode_is_written_when_no_period_is_marked(db_session):
    await _seed_weeks(db_session, W[:7])
    # Marked at another greenhouse only.
    await _mark(db_session, "empty", T_EP.date(), T_EP.date(), gh=GH2)
    det = CropFake("crop_fake", episodes=at(T_EP))
    written = await _run(db_session, [det])

    assert written == 1
    assert [o for o, _, _ in await _episodes(db_session, "crop_fake")] == [T_EP]


async def test_an_episode_of_that_binding_with_onset_before_the_period_is_written(db_session):
    await _seed_weeks(db_session, W[:7])
    # The period starts the day after the onset; the episode runs into it.
    await _mark(db_session, "empty", (T_EP + DAY).date(), None)
    det = CropFake("crop_fake", episodes=at(T_EP, end=T_EP + 30 * HOUR))
    await _run(db_session, [det], span_end=T_EP + 2 * DAY)

    assert await _episodes(db_session, "crop_fake") == [(T_EP, T_EP + 30 * HOUR, "shadow")]


async def test_a_kind_that_declares_no_crop_assumption_writes_its_episode_inside_a_marked_period(db_session):
    await _seed_weeks(db_session, W[:7])
    await _mark(db_session, "empty", T_EP.date(), T_EP.date())
    plain = RegimeFake("plain_fake", episodes=at(T_EP))
    undeclared = UndeclaredCropFake("undeclared_fake", episodes=at(T_EP))
    sensor = DeclaredNoAssumptionFake("sensor_fake", episodes=at(T_EP))
    crop = CropFake("crop_fake", episodes=at(T_EP))
    await _run(db_session, [plain, undeclared, sensor, crop])

    for det_id in ("plain_fake", "undeclared_fake", "sensor_fake"):
        assert [o for o, _, _ in await _episodes(db_session, det_id)] == [T_EP], det_id
    # Control in the same run: the declaring kind is silent.
    assert await _episodes(db_session, "crop_fake") == []


# --------------------------------------------------------------------------- #
# context at detection and continuation (D7)
# --------------------------------------------------------------------------- #


async def test_a_kind_with_detects_with_context_gets_the_context_and_others_do_not(db_session):
    await _seed_weeks(db_session, W[:7])
    await _mark(db_session, "empty", T_EP.date(), T_EP.date())
    with_ctx = ContextFake("ctx_fake", episodes=at(T_EP))
    # Their detect takes three arguments: a context argument would raise TypeError.
    plain = RegimeFake("plain_fake", episodes=at(T_EP))
    truthy = TruthyContextFake("truthy_fake", episodes=at(T_EP))
    await _run(db_session, [with_ctx, plain, truthy])

    # Six out-of-fold calls in calibration, one detection call.
    assert len(with_ctx.detect_contexts) == 6 + 1
    for ctx in with_ctx.detect_contexts:
        assert isinstance(ctx, SiteContext)
        period = site_context.regime_at(ctx, T_EP)
        assert period is not None and period.kind == "empty"
    for det_id in ("ctx_fake", "plain_fake", "truthy_fake"):
        assert [o for o, _, _ in await _episodes(db_session, det_id)] == [T_EP], det_id


async def test_a_continuing_kind_extends_its_stored_episode_instead_of_opening_a_new_onset(db_session):
    await _seed_weeks(db_session, W[:7])
    older = (SPAN_START - 60 * HOUR, SPAN_START - 50 * HOUR)
    newer = (SPAN_START - 30 * HOUR, SPAN_START - 20 * HOUR)
    await _store_episode(db_session, "cont_fake", *older)
    await _store_episode(db_session, "cont_fake", *newer)
    new_onset, new_end = SPAN_START + HOUR, SPAN_START + 3 * HOUR
    det = ContinuingFake("cont_fake", episodes=at(new_onset, end=new_end))
    await _run(db_session, [det])

    # Both stored episodes qualify (51 h and 21 h < 72 h): the newest is extended.
    assert await _episodes(db_session, "cont_fake") == [
        (older[0], older[1], "shadow"),
        (newer[0], new_end, "shadow"),
    ]


async def test_a_continuing_kind_opens_a_new_episode_after_a_pause_longer_than_its_gap(db_session):
    await _seed_weeks(db_session, W[:7])
    stored = (SPAN_START - 90 * HOUR, SPAN_START - 80 * HOUR)
    await _store_episode(db_session, "cont_fake", *stored)
    # An ongoing episode of another binding and of another kind do not count.
    await _store_episode(db_session, "cont_fake", SPAN_START - 10 * HOUR, None, key="other")
    await _store_episode(db_session, "other_fake", SPAN_START - 10 * HOUR, None)
    new_onset, new_end = SPAN_START + HOUR, SPAN_START + 3 * HOUR
    det = ContinuingFake("cont_fake", episodes=at(new_onset, end=new_end))
    await _run(db_session, [det])

    assert await _episodes(db_session, "cont_fake") == [
        (stored[0], stored[1], "shadow"),
        (new_onset, new_end, "shadow"),
    ]


async def test_a_non_continuing_kind_keeps_its_own_onset(db_session):
    await _seed_weeks(db_session, W[:7])
    stored = (SPAN_START - 30 * HOUR, SPAN_START - 20 * HOUR)
    new_onset, new_end = SPAN_START + HOUR, SPAN_START + 3 * HOUR
    for det_id in ("plain_fake", "truthy_cont_fake"):
        await _store_episode(db_session, det_id, *stored)
    plain = RegimeFake("plain_fake", episodes=at(new_onset, end=new_end))
    truthy = TruthyContinuingFake("truthy_cont_fake", episodes=at(new_onset, end=new_end))
    await _run(db_session, [plain, truthy])

    for det_id in ("plain_fake", "truthy_cont_fake"):
        assert await _episodes(db_session, det_id) == [
            (stored[0], stored[1], "shadow"),
            (new_onset, new_end, "shadow"),
        ], det_id
