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
from collections.abc import Mapping, MutableMapping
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
from src.models.site_detection.contracts import Bound, SiteContext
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
    """An accepting fake that records ``season_rest_levels`` calls (rest week keys and cache per call)."""

    def __init__(self, detector_id: str = "rest_fake", *, rest_attr: Any = True, has_attr: bool = True,
                 extra_params: Optional[dict] = None, **kw: Any) -> None:
        super().__init__(detector_id, **kw)
        if has_attr:
            self.rest_levels_per_season = rest_attr
        self._extra = dict(extra_params or {})
        self.rest_calls: list[frozenset] = []
        self.rest_contexts: list[Any] = []
        self.rest_caches: list[Optional[MutableMapping[Any, Any]]] = []

    def calibrate(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
    ) -> dict[str, Any]:
        params = super().calibrate(bound, clean_frames_by_week, context=context)
        params.update(self._extra)
        return params

    def season_rest_levels(
        self,
        bound: Bound,
        params: Mapping[str, Any],
        rest_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
        week_levels_cache: Optional[MutableMapping[Any, Any]] = None,
    ) -> dict[str, Any]:
        self.rest_calls.append(frozenset(rest_frames_by_week))
        self.rest_contexts.append(context)
        self.rest_caches.append(week_levels_cache)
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
    # Review N2: the pooled VALUES equal those of the run without a season map
    # (same rows, seed=90), except the context signature.
    for k in no_map.params:
        if k != "site_context_signature":
            assert with_map.params[k] == no_map.params[k], k


# --------------------------------------------------------------------------- #
# ADR-090 section 9.5: rest weeks only after both gates, per binding, frame
# over the needed spans, one week-level cache per calibration
# --------------------------------------------------------------------------- #


def _rest_select_spy(monkeypatch) -> list[dict[str, Any]]:
    """Spy on ``runner_mod.select_clean_weeks``; returns the kwargs of the rest-level calls."""
    real_select = runner_mod.select_clean_weeks
    rest_calls: list[dict[str, Any]] = []

    async def spy(db, **kw):
        if kw.get("max_weeks") == runner_mod.SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON:
            rest_calls.append(kw)
        return await real_select(db, **kw)

    monkeypatch.setattr(runner_mod, "select_clean_weeks", spy)
    return rest_calls


def _load_spy(monkeypatch) -> list[tuple[dt.datetime, dt.datetime]]:
    """Spy on ``runner_mod.load_channel_frame``; returns the ``[since, until)`` span of each call."""
    real_load = runner_mod.load_channel_frame
    spans: list[tuple[dt.datetime, dt.datetime]] = []

    async def spy(db, **kw):
        spans.append((_utc(kw["since"]), _utc(kw["until"])))
        return await real_load(db, **kw)

    monkeypatch.setattr(runner_mod, "load_channel_frame", spy)
    return spans


async def test_kept_params_and_calibrating_bindings_select_no_rest_weeks(db_session, monkeypatch):
    # Ten clean weeks of two seasons: the first calibration pools 8; the second
    # (same until) finds 10 < 8 + SITE_DETECTOR_MIN_CLEAN_WEEKS: the keep-params gate.
    await _seed_weeks(db_session, SUMMER[-5:] + WINTER, gh=GH)
    await _seed_inventory(db_session, A_INVENTORY, gh=GH)
    await _store_config(db_session, {"season_map": dict(SEASON_MAP)}, gh=GH)
    # Fewer clean weeks than SITE_DETECTOR_MIN_CLEAN_WEEKS: the calibrating gate.
    few = SUMMER[: runner_mod.SITE_DETECTOR_MIN_CLEAN_WEEKS - 1]
    await _seed_weeks(db_session, few, gh=GH2)
    await _seed_inventory(db_session, A_INVENTORY, gh=GH2)
    await _store_config(db_session, {"season_map": dict(SEASON_MAP)}, gh=GH2)
    rest_selects = _rest_select_spy(monkeypatch)
    names = site_context.season_names(SEASON_MAP)

    # First calibration: rest weeks are selected, one call per season (not vacuous).
    det = RestFake()
    await _calibrate(db_session, [det], gh=GH, until=UNTIL_JAN)
    assert len(rest_selects) == len(names)
    assert det.rest_calls, "season_rest_levels was not called"
    first = await _row(db_session, "rest_fake", "a", gh=GH)
    assert first.clean_weeks_used == 8
    params_before = dict(first.params)
    n_cal, n_rest = len(det.cal_weeks), len(det.rest_calls)

    # Second calibration, nothing new: the keep-params gate, no rest-level select.
    await _calibrate(db_session, [det], gh=GH, until=UNTIL_JAN)
    assert len(det.cal_weeks) == n_cal, "the keep-params gate was not taken"
    assert len(det.rest_calls) == n_rest
    assert len(rest_selects) == len(names)
    assert (await _row(db_session, "rest_fake", "a", gh=GH)).params == params_before

    # Too few clean weeks: the calibrating gate, no rest-level select.
    young = RestFake("young")
    await _calibrate(db_session, [young], gh=GH2, until=UNTIL_JAN)
    row = await _row(db_session, "young", "a", gh=GH2)
    assert row is not None and row.state == "calibrating", row and row.state
    assert young.cal_weeks == [] and young.rest_calls == []
    assert len(rest_selects) == len(names)


class WantsFake(RestFake):
    """A ``RestFake`` that answers ``wants_season_rest_levels`` with a fixed value."""

    def __init__(self, detector_id: str, answer: Any) -> None:
        super().__init__(detector_id)
        self._answer = answer
        self.asked: list[str] = []

    def wants_season_rest_levels(self, bound: Bound, context: Optional[SiteContext]) -> Any:
        self.asked.append(bound.binding_key)
        return self._answer


def _temp_rows(gh: str, week_starts: list[dt.datetime], seed: int) -> list[RawReading]:
    """Air temperature rows with the pattern of ``_rh_rows`` (channel ``t``)."""
    rng = np.random.default_rng(seed)
    rows: list[RawReading] = []
    for ws in week_starts:
        n = int(WEEK / FIVE_MIN)
        idx = [ws + i * FIVE_MIN for i in range(n)]
        hours = np.array([t.hour + t.minute / 60.0 for t in idx])
        temp = 20.0 + 4.0 * np.cos(2 * np.pi * (hours - 14.0) / 24.0) + rng.normal(0.0, 0.2, n)
        temp = np.round(temp, 1)
        rows.extend(
            RawReading(tenant_id=TENANT, greenhouse_id=gh, timestamp=t, source="csv", data={"t": float(v)})
            for t, v in zip(idx, temp)
        )
    return rows


async def test_binding_the_detector_does_not_want_gets_no_rest_weeks(db_session, monkeypatch):
    await _seed_two_seasons(db_session)
    rest_selects = _rest_select_spy(monkeypatch)
    spans = _load_spy(monkeypatch)
    names = site_context.season_names(SEASON_MAP)
    pooled_span = (min(POOLED).to_pydatetime(), max(POOLED).to_pydatetime() + WEEK)

    # False and 1 (truthy, not True): no rest weeks, the calls of before ADR-090.
    for answer in (False, 1):
        det = WantsFake(f"wants_{answer!r}", answer)
        rest_selects.clear()
        spans.clear()
        await _calibrate(db_session, [det], until=UNTIL_JAN)
        assert det.asked == ["a"], answer
        assert det.cal_weeks and det.cal_weeks[0] == POOLED, answer
        assert rest_selects == [], answer
        assert det.rest_calls == [], answer
        assert spans and all(s == pooled_span for s in spans), (answer, spans)
        assert (await _row(db_session, det.detector_id, "a")).params == {"weeks": len(POOLED)}

    # True: rest weeks as in test_fold_leaves_its_week_out_of_the_rest_weeks.
    det = WantsFake("wants_true", True)
    rest_selects.clear()
    await _calibrate(db_session, [det], until=UNTIL_JAN)
    assert det.asked == ["a"]
    assert len(rest_selects) == len(names)
    assert len(det.cal_weeks) == len(det.rest_calls) == 1 + len(POOLED)
    assert det.rest_calls[0] == ALL_WEEKS
    for cal, rest in zip(det.cal_weeks[1:], det.rest_calls[1:]):
        (fold_week,) = det.cal_weeks[0] - cal
        assert rest == ALL_WEEKS - {fold_week}

    # The real detector on an air temperature channel: it does not want rest weeks.
    db_session.add_all(_temp_rows(GH2, REAL_SUMMER + REAL_WINTER, seed=91))
    await db_session.commit()
    await _seed_inventory(db_session, [("t", "indoor_sensor", "air_temperature", "°C", "house")], gh=GH2)
    await _store_config(db_session, {"season_map": SEASON_MAP}, gh=GH2)
    rest_selects.clear()
    await _calibrate(db_session, [StuckTolerantDetector()], gh=GH2, until=UNTIL_JAN)
    await db_session.commit()
    row = await _row(db_session, "stuck_tolerant", "t", gh=GH2)
    assert row is not None and isinstance(row.params, dict), row and row.state_reason
    assert row.clean_weeks_used == 8  # recalibrated: both gates passed
    assert rest_selects == []
    assert "dwell_values_by_season" not in row.params


async def test_calibration_frame_is_loaded_over_the_pooled_span_and_the_rest_weeks(db_session, monkeypatch):
    # SUMMER[5] has rows, but only every other hour holds a finite value
    # (coverage 0.5 < SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE): it is not clean,
    # so not a rest week. It lies between the rest weeks SUMMER[4] and
    # SUMMER[6] and before the pooled span, which starts at SUMMER[9].
    hole = SUMMER[5]
    await _seed_weeks(db_session, SUMMER[:5] + SUMMER[6:] + WINTER)
    await _seed_weeks(db_session, [hole], data_fn=lambda ts, i: {"a": 20.0 if i % 2 else None})
    await _seed_inventory(db_session, A_INVENTORY)
    await _store_config(db_session, {"season_map": dict(SEASON_MAP)})
    spans = _load_spy(monkeypatch)
    det = RestFake()
    await _calibrate(db_session, [det], until=UNTIL_JAN)

    rest_weeks = ALL_WEEKS - {pd.Timestamp(hole)}
    assert det.cal_weeks[0] == POOLED
    assert det.rest_calls[0] == rest_weeks
    assert spans, "load_channel_frame was not called"
    assert spans == sorted(spans), "spans are not loaded oldest first"
    for since, until in spans:
        assert not (since < hole + WEEK and hole < until), f"span {since}..{until} overlaps {hole}"
    for week in POOLED | rest_weeks:
        ws = week.to_pydatetime()
        assert any(since <= ws and ws + WEEK <= until for since, until in spans), ws
    # SUMMER[0..4] alone; SUMMER[6..8] touches the pooled span and is merged with it.
    assert spans == [(SUMMER[0], hole), (SUMMER[6], WINTER[-1] + WEEK)]


class TwoBindingFake(RestFake):
    """A ``RestFake`` with two bindings on channel ``a``; records the binding of each cache."""

    def __init__(self, detector_id: str = "two_bindings") -> None:
        super().__init__(detector_id)
        self.cache_keys: list[tuple[str, Any]] = []

    def plan(self, bindings: Any) -> list[Bound]:
        return [Bound("a", ("a",)), Bound("a2", ("a",))]

    def season_rest_levels(
        self,
        bound: Bound,
        params: Mapping[str, Any],
        rest_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
        week_levels_cache: Optional[MutableMapping[Any, Any]] = None,
    ) -> dict[str, Any]:
        self.cache_keys.append((bound.binding_key, week_levels_cache))
        return super().season_rest_levels(
            bound, params, rest_frames_by_week, context=context, week_levels_cache=week_levels_cache
        )


async def test_one_week_levels_cache_per_binding_calibration(db_session):
    for gh in (GH, GH2):
        await _seed_two_seasons(db_session, gh)
    det = TwoBindingFake()
    await _calibrate(db_session, [det], gh=GH, until=UNTIL_JAN)
    await _calibrate(db_session, [det], gh=GH2, until=UNTIL_JAN)

    # Per (greenhouse run, binding): 1 full call + 1 per fold, all with one dict.
    per_call = 1 + len(POOLED)
    assert len(det.cache_keys) == 4 * per_call
    groups = [det.cache_keys[i : i + per_call] for i in range(0, len(det.cache_keys), per_call)]
    assert [g[0][0] for g in groups] == ["a", "a2", "a", "a2"]
    caches = []
    for group in groups:
        first = group[0][1]
        assert isinstance(first, dict)
        assert all(key == group[0][0] and cache is first for key, cache in group)
        caches.append(first)
    # Another binding and another calibration get another dict.
    assert len({id(c) for c in caches}) == len(caches)
