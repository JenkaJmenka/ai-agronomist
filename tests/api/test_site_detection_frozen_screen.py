"""Site detection runner: the frozen-run screen of the pooled weeks (ADR-101 §11.7.7; task T-ST-3a).

Only a kind whose ``detector_id`` is ``stuck_tolerant`` asks
``select_clean_weeks`` for ``exclude_frozen=True``, and only in the pooled call
(no ``week_filter``). The rest weeks per season are chosen as before.

The fakes, seeding and helpers are this file's own, built the way
``test_site_detection_runner_season_rest.py`` and
``test_site_detection_runner_context.py`` build theirs.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

import pandas as pd
from sqlalchemy import select

from src.api.services import site_detection_runner as runner_mod
from src.api.services.site_detection_runner import calibrate_site_detectors
from src.config import DEFAULT_SEASON_MAP
from src.db.models import OperationalConfig, RawReading, SiteChannel
from src.models.site_detection.contracts import Bound, SiteContext

UTC = dt.timezone.utc
TENANT, GH = "t_frozen", "gh_frozen"
WEEK = dt.timedelta(days=7)
HOUR = dt.timedelta(hours=1)
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
N_WEEKS = 10
W = [W0 + i * WEEK for i in range(N_WEEKS + 1)]
UNTIL = W[N_WEEKS]  # candidates: weeks 0 .. N_WEEKS - 1, newest W[N_WEEKS - 1]
NEWEST = W[N_WEEKS - 1]
# Inside the newest week: Wednesday 00:00, 01:00, 02:00 hold one value (2 h).
FROZEN_FROM = NEWEST + dt.timedelta(days=2)
FROZEN_TO = FROZEN_FROM + 2 * HOUR
FROZEN_VALUE = 18.5


# --------------------------------------------------------------------------- #
# fake detector
# --------------------------------------------------------------------------- #


class WeekFake:
    """Records the week keys of every calibrate call; optionally opts in to rest weeks."""

    accepts_site_context = True
    calibrates_per_season = False

    def __init__(self, detector_id: str, *, rest: bool = False) -> None:
        self.detector_id = detector_id
        self.lookback_hours = 6.0
        if rest:
            self.rest_levels_per_season = True
        self.cal_weeks: list[frozenset] = []
        self.rest_calls: list[frozenset] = []

    def plan(self, bindings):
        return [Bound("a", ("a",))]

    def context_signature(self, bound, context):
        return None

    def calibrate(self, bound, clean_frames_by_week, context: Optional[SiteContext] = None):
        self.cal_weeks.append(frozenset(clean_frames_by_week))
        return {"weeks": len(clean_frames_by_week)}

    def season_rest_levels(self, bound, params, rest_frames_by_week, context=None, week_levels_cache=None):
        self.rest_calls.append(frozenset(rest_frames_by_week))
        return {**params, "rest_weeks": len(rest_frames_by_week)}

    def detect(self, bound, frame, params):
        return []


# --------------------------------------------------------------------------- #
# seeding and helpers
# --------------------------------------------------------------------------- #


def _varying(ts: dt.datetime, i: int) -> dict:
    return {"a": 20 + math.sin(i / 10)}


def _frozen_newest(ts: dt.datetime, i: int) -> dict:
    if FROZEN_FROM <= ts <= FROZEN_TO:
        return {"a": FROZEN_VALUE}
    return _varying(ts, i)


async def _seed(db, data_fn=_varying, *, season_map: Optional[dict] = None) -> None:
    for ws in W[:N_WEEKS]:
        db.add_all(
            RawReading(
                tenant_id=TENANT,
                greenhouse_id=GH,
                timestamp=ws + h * HOUR,
                source="csv",
                data=data_fn(ws + h * HOUR, h),
            )
            for h in range(168)
        )
    db.add(
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key="a",
            role="indoor_sensor",
            quantity="air_temperature",
            unit="°C",
            location="house",
            status="measured",
        )
    )
    if season_map is not None:
        db.add(OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json={"season_map": season_map}))
    await db.commit()


async def _calibrate(db, detectors) -> None:
    await calibrate_site_detectors(
        db, tenant_id=TENANT, greenhouse_id=GH, until=UNTIL, detectors=detectors, raise_on_error=True
    )


def _select_spy(monkeypatch) -> list[dict[str, Any]]:
    """Spy on ``runner_mod.select_clean_weeks``; returns the kwargs of every call."""
    real_select = runner_mod.select_clean_weeks
    calls: list[dict[str, Any]] = []

    async def spy(db, **kw):
        calls.append(kw)
        return await real_select(db, **kw)

    monkeypatch.setattr(runner_mod, "select_clean_weeks", spy)
    return calls


# --------------------------------------------------------------------------- #
# who asks for the screen
# --------------------------------------------------------------------------- #


async def test_stuck_tolerant_pooled_weeks_ask_for_the_frozen_screen(db_session, monkeypatch):
    await _seed(db_session)
    calls = _select_spy(monkeypatch)
    det = WeekFake("stuck_tolerant")
    await _calibrate(db_session, [det])

    assert det.cal_weeks, "calibrate was not called"
    pooled = [kw for kw in calls if kw.get("week_filter") is None]
    assert len(pooled) == 1
    assert pooled[0].get("exclude_frozen") is True


async def test_other_kinds_do_not_ask_for_the_frozen_screen(db_session, monkeypatch):
    await _seed(db_session)
    calls = _select_spy(monkeypatch)
    det = WeekFake("stuck_jitter")
    await _calibrate(db_session, [det])

    assert det.cal_weeks, "calibrate was not called"
    assert calls, "select_clean_weeks was not called"
    assert not any(kw.get("exclude_frozen") is True for kw in calls)


async def test_rest_weeks_are_not_screened(db_session, monkeypatch):
    await _seed(db_session, season_map=dict(DEFAULT_SEASON_MAP))
    calls = _select_spy(monkeypatch)
    det = WeekFake("stuck_tolerant", rest=True)
    await _calibrate(db_session, [det])

    assert det.rest_calls, "season_rest_levels was not called"
    filtered = [kw for kw in calls if kw.get("week_filter") is not None]
    assert filtered, "no rest-week call was made"
    assert not any(kw.get("exclude_frozen") is True for kw in filtered)
    # The pooled call of the same run is still screened.
    pooled = [kw for kw in calls if kw.get("week_filter") is None]
    assert [kw.get("exclude_frozen") for kw in pooled] == [True]


# --------------------------------------------------------------------------- #
# the effect on the calibration weeks
# --------------------------------------------------------------------------- #


async def test_a_frozen_week_is_not_a_calibration_week_of_stuck_tolerant(db_session):
    await _seed(db_session, _frozen_newest)
    screened = WeekFake("stuck_tolerant")
    other = WeekFake("stuck_jitter")
    await _calibrate(db_session, [screened, other])

    newest = pd.Timestamp(NEWEST)
    assert screened.cal_weeks and other.cal_weeks, "calibrate was not called"
    assert newest not in screened.cal_weeks[0]
    assert newest in other.cal_weeks[0]
    # The screened kind takes an older week in its place, one the other kind does not reach.
    older = screened.cal_weeks[0] - other.cal_weeks[0]
    assert older, "no older week replaced the frozen week"
    assert all(w < min(other.cal_weeks[0]) for w in older)
    assert len(screened.cal_weeks[0]) == len(other.cal_weeks[0])
