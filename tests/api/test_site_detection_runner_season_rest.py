"""Site detection runner: rest weeks per season for a kind that opts in (ADR-090 D4; task HI-4).

A kind that accepts the site context and declares ``rest_levels_per_season =
True`` gets, with a stored season map, ``season_rest_levels`` after every
calibrate call: once with all rest weeks (the explicit clean weeks, else the
newest ``SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON`` clean weeks of each
season), and per fold with the rest weeks without the fold week. The pooled
weeks, ``calibrated_from`` / ``calibrated_to`` / ``clean_weeks_used`` stay
those of before ADR-090. Params are checked with ``assert_params_value``.

Seeding, inventory and config helpers come from
``test_site_detection_runner_context.py``; the fakes are this file's own.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from src.api.services import site_detection_runner as runner_mod
from src.config import (
    DEFAULT_SEASON_MAP,
    SITE_DETECTOR_EVIDENCE_MAX_LIST,
    SITE_DETECTOR_PARAMS_MAX_LIST,
)
from src.db.models import RawReading
from src.models.site_detection import site_context
from src.models.site_detection.contracts import Bound
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector
from tests.api.test_site_detection_runner_context import (
    A_INVENTORY,
    GH,
    GH2,
    SUMMER,
    TENANT,
    UNTIL_JAN,
    WINTER,
    AcceptingFake,
    _calibrate,
    _row,
    _seed_inventory,
    _seed_weeks,
    _store_config,
)

UTC = dt.timezone.utc
WEEK = dt.timedelta(days=7)
SEASON_MAP = dict(DEFAULT_SEASON_MAP)
# 8 newest clean weeks overall of SUMMER (12) + WINTER (5): the pooled weeks.
POOLED = frozenset(pd.Timestamp(w) for w in WINTER + SUMMER[-3:])
ALL_WEEKS = frozenset(pd.Timestamp(w) for w in SUMMER + WINTER)


class RestFake(AcceptingFake):
    """An accepting fake that records ``season_rest_levels`` calls (rest week keys per call)."""

    def __init__(self, detector_id: str = "rest_fake", *, rest_attr: Any = True, has_attr: bool = True,
                 extra_params: Optional[dict] = None, **kw: Any) -> None:
        super().__init__(detector_id, **kw)
        if has_attr:
            self.rest_levels_per_season = rest_attr
        self._extra = dict(extra_params or {})
        self.rest_calls: list[frozenset] = []
        self.rest_contexts: list[Any] = []

    def calibrate(self, bound, clean_frames_by_week, context=None):
        params = super().calibrate(bound, clean_frames_by_week, context=context)
        params.update(self._extra)
        return params

    def season_rest_levels(self, bound, params, rest_frames_by_week, context=None):
        self.rest_calls.append(frozenset(rest_frames_by_week))
        self.rest_contexts.append(context)
        return {**params, "rest_weeks": len(rest_frames_by_week)}


def _mock_detector(detector_id: str = "mock_rest") -> MagicMock:
    """A MagicMock that accepts the context; ``rest_levels_per_season`` is a MagicMock attribute."""
    det = MagicMock()
    det.detector_id = detector_id
    det.lookback_hours = 6.0
    det.accepts_site_context = True
    det.calibrates_per_season = False
    det.plan.return_value = [Bound("a", ("a",))]
    det.context_signature.return_value = None
    det.calibrate.side_effect = lambda bound, frames, context=None: {"weeks": len(frames)}
    det.detect.return_value = []
    return det


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


async def _seed_two_seasons(db, gh: str = GH, *, season_map: Optional[dict] = SEASON_MAP) -> None:
    await _seed_weeks(db, SUMMER + WINTER, gh=gh)
    await _seed_inventory(db, A_INVENTORY, gh=gh)
    if season_map is not None:
        await _store_config(db, {"season_map": dict(season_map)}, gh=gh)


# --------------------------------------------------------------------------- #
# who gets rest weeks
# --------------------------------------------------------------------------- #


async def test_rest_weeks_go_only_to_a_kind_that_opts_in(db_session):
    await _seed_two_seasons(db_session)
    opted = RestFake("opted")
    without = RestFake("without", has_attr=False)
    not_true = RestFake("not_true", rest_attr=1)
    mock_attr = RestFake("mock_attr", rest_attr=MagicMock())
    mocked = _mock_detector()
    assert not hasattr(without, "rest_levels_per_season")
    await _calibrate(db_session, [opted, without, not_true, mock_attr, mocked], until=UNTIL_JAN)

    assert len(opted.rest_calls) == 1 + len(POOLED)  # full calibration + one per fold
    assert all(c is not None and c.season_map == SEASON_MAP for c in opted.rest_contexts)
    assert (await _row(db_session, "opted", "a")).params["rest_weeks"] == len(ALL_WEEKS)
    for fake in (without, not_true, mock_attr):
        assert fake.cal_weeks, f"{fake.detector_id}: calibrate was not called"
        assert fake.rest_calls == [], fake.detector_id
        assert (await _row(db_session, fake.detector_id, "a")).params == {"weeks": len(POOLED)}
    assert mocked.calibrate.called
    assert not mocked.season_rest_levels.called
    assert (await _row(db_session, "mock_rest", "a")).params == {"weeks": len(POOLED)}


async def test_pooled_weeks_are_unchanged(db_session):
    for gh in (GH, GH2):
        await _seed_two_seasons(db_session, gh)
    with_attr = RestFake()
    without = RestFake(has_attr=False)
    await _calibrate(db_session, [with_attr], gh=GH, until=UNTIL_JAN)
    await _calibrate(db_session, [without], gh=GH2, until=UNTIL_JAN)

    assert with_attr.rest_calls, "season_rest_levels was not called"
    assert with_attr.cal_weeks == without.cal_weeks
    assert with_attr.cal_weeks[0] == POOLED
    # The rest weeks reach beyond the pooled weeks: the pooled set did not grow to them.
    assert with_attr.rest_calls[0] == ALL_WEEKS


async def test_rest_weeks_are_selected_per_season_and_capped(db_session, monkeypatch):
    await _seed_two_seasons(db_session)
    monkeypatch.setattr(runner_mod, "SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON", 3)
    real_select = runner_mod.select_clean_weeks
    rest_filters: list[Any] = []

    async def spy(db, **kw):
        if kw.get("max_weeks") == 3:
            rest_filters.append(kw.get("week_filter"))
        return await real_select(db, **kw)

    monkeypatch.setattr(runner_mod, "select_clean_weeks", spy)
    det = RestFake()
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    # Only the newest 3 of each season: summer has 12 clean weeks, winter 5.
    assert det.rest_calls[0] == frozenset(pd.Timestamp(w) for w in SUMMER[-3:] + WINTER[-3:])
    assert det.cal_weeks[0] == POOLED
    names = site_context.season_names(SEASON_MAP)
    assert len(rest_filters) == len(names)
    probe = {"summer": SUMMER[0], "winter": WINTER[0]}
    assert set(names) == set(probe)
    for name in names:
        accepted = [f for f in rest_filters if f is not None and f(probe[name], probe[name] + WEEK)]
        assert len(accepted) == 1, f"season {name} was not asked exactly once"


async def test_no_season_map_no_rest_weeks(db_session):
    await _seed_two_seasons(db_session, season_map=None)
    det = RestFake()
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    assert det.cal_weeks, "calibrate was not called"
    assert det.contexts[0].season_map is None
    assert det.rest_calls == []
    assert (await _row(db_session, "rest_fake", "a")).params == {"weeks": len(POOLED)}


async def test_explicit_clean_weeks_are_the_rest_weeks(db_session):
    await _seed_two_seasons(db_session)
    explicit = [(w, w + WEEK) for w in SUMMER[:4] + WINTER[:2]]
    det = RestFake()
    await runner_mod.calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=UNTIL_JAN, detectors=[det],
        clean_weeks=explicit, raise_on_error=True,
    )
    keys = frozenset(pd.Timestamp(ws) for ws, _ in explicit)
    assert det.cal_weeks[0] == keys
    assert det.rest_calls[0] == keys
    assert len(det.rest_calls) == 1 + len(keys)


async def test_fold_leaves_its_week_out_of_the_rest_weeks(db_session):
    await _seed_two_seasons(db_session)
    det = RestFake()
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    assert len(det.cal_weeks) == len(det.rest_calls) == 1 + len(POOLED)
    all_rest = det.rest_calls[0]
    assert all_rest == ALL_WEEKS
    folds = set()
    for cal, rest in zip(det.cal_weeks[1:], det.rest_calls[1:]):
        (fold_week,) = det.cal_weeks[0] - cal
        folds.add(fold_week)
        assert fold_week in all_rest
        assert fold_week not in rest
        assert rest == all_rest - {fold_week}
    assert folds == set(POOLED)


async def test_calibrated_from_and_clean_weeks_used_describe_the_pooled_weeks(db_session):
    await _seed_two_seasons(db_session)
    det = RestFake()
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    assert det.rest_calls[0] == ALL_WEEKS  # the rest weeks start with SUMMER[0]
    row = await _row(db_session, "rest_fake", "a")
    assert row.clean_weeks_used == len(POOLED)
    assert _utc(row.calibrated_from) == min(POOLED).to_pydatetime()
    assert _utc(row.calibrated_from) == SUMMER[-3]
    assert _utc(row.calibrated_to) == WINTER[-1] + WEEK


async def test_params_list_longer_than_the_evidence_limit_is_stored(db_session):
    await _seed_two_seasons(db_session)
    fits = RestFake("fits", has_attr=False,
                    extra_params={"levels": [float(i) for i in range(SITE_DETECTOR_EVIDENCE_MAX_LIST + 1)]})
    too_long = RestFake("too_long", has_attr=False,
                        extra_params={"levels": [float(i) for i in range(SITE_DETECTOR_PARAMS_MAX_LIST + 1)]})
    await runner_mod.calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=UNTIL_JAN, detectors=[fits, too_long],
        raise_on_error=False,
    )
    await db_session.commit()

    row = await _row(db_session, "fits", "a")
    assert row is not None and isinstance(row.params, dict)
    assert len(row.params["levels"]) == SITE_DETECTOR_EVIDENCE_MAX_LIST + 1
    assert too_long.cal_weeks, "calibrate was not called"
    assert await _row(db_session, "too_long", "a") is None


# --------------------------------------------------------------------------- #
# the real detector
# --------------------------------------------------------------------------- #


STUCK_INVENTORY = [("rh", "indoor_sensor", "relative_humidity", "%", "house")]
FIVE_MIN = dt.timedelta(minutes=5)
REAL_SUMMER = [dt.datetime(2026, 7, 6, tzinfo=UTC) + i * WEEK for i in range(8)]
REAL_WINTER = [dt.datetime(2026, 11, 2, tzinfo=UTC) + i * WEEK for i in range(8)]


def _rh_rows(gh: str, week_starts: list[dt.datetime], seed: int) -> list[RawReading]:
    rng = np.random.default_rng(seed)
    rows: list[RawReading] = []
    for ws in week_starts:
        n = int(WEEK / FIVE_MIN)
        idx = [ws + i * FIVE_MIN for i in range(n)]
        hours = np.array([t.hour + t.minute / 60.0 for t in idx])
        rh = 75.0 + 13.0 * np.cos(2 * np.pi * (hours - 3.0) / 24.0) + rng.normal(0.0, 0.4, n)
        rh = np.round(np.clip(rh, 55.0, 95.0), 1)
        rows.extend(
            RawReading(tenant_id=TENANT, greenhouse_id=gh, timestamp=t, source="csv", data={"rh": float(v)})
            for t, v in zip(idx, rh)
        )
    return rows


async def test_real_stuck_tolerant_stores_rest_levels_per_season(db_session):
    for gh in (GH, GH2):
        db_session.add_all(_rh_rows(gh, REAL_SUMMER + REAL_WINTER, seed=90))
        await db_session.commit()
        await _seed_inventory(db_session, STUCK_INVENTORY, gh=gh)
    await _store_config(db_session, {"season_map": SEASON_MAP}, gh=GH)

    for gh in (GH, GH2):
        await _calibrate(db_session, [StuckTolerantDetector()], gh=gh, until=UNTIL_JAN)
    await db_session.commit()

    with_map = await _row(db_session, "stuck_tolerant", "rh")
    no_map = await _row(db_session, "stuck_tolerant", "rh", gh=GH2)
    assert with_map is not None and isinstance(with_map.params, dict), with_map and with_map.state_reason
    assert no_map is not None and isinstance(no_map.params, dict), no_map and no_map.state_reason
    assert with_map.params.get("usable") is True

    by_season = with_map.params["dwell_values_by_season"]
    assert set(by_season["seasons"]) == {"summer", "winter"}
    assert by_season["seasons"]["summer"]["weeks"] == len(REAL_SUMMER)
    assert by_season["seasons"]["winter"]["weeks"] == len(REAL_WINTER)
    assert "dwell_values_by_season" not in no_map.params
    assert set(with_map.params) - {"dwell_values_by_season"} == set(no_map.params)
    assert with_map.clean_weeks_used == no_map.clean_weeks_used == 8
