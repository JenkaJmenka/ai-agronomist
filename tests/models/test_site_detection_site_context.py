"""Site context in the site-detector contract (ADR-048 D1, D2, D4; task CTX-1)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

import numpy as np
import pandas as pd

from src.config import DEFAULT_SEASON_MAP
from src.models.band_breach_detector import _is_day as band_breach_is_day
from src.models.site_detection.contracts import (
    Bound,
    ChannelBinding,
    Episode,
    RegimePeriod,
    SiteContext,
    assert_json_value,
)
from src.models.site_detection.site_context import (
    active_regime_kinds,
    build_site_context,
    calibrate_by_season,
    context_signature,
    detect_by_season,
    detects_with_context,
    in_regime,
    is_day,
    regime_at,
    regime_spans,
    week_in_regime,
    season_names,
    season_of,
    week_season,
)

MIN_WEEKS = 4  # the fake calibrator's own rule, mirrors SITE_DETECTOR_MIN_CLEAN_WEEKS

JULY_WEEKS = ["2026-06-29", "2026-07-06", "2026-07-13", "2026-07-20", "2026-07-27"]
DECEMBER_WEEKS = ["2026-12-07", "2026-12-14"]

JULY_ONSET = pd.Timestamp("2026-07-15 10:00", tz="UTC")
DECEMBER_ONSET = pd.Timestamp("2026-12-15 10:00", tz="UTC")


def _week_frame(week_start: str) -> pd.DataFrame:
    idx = pd.date_range(pd.Timestamp(week_start, tz="UTC"), periods=7 * 24, freq="h")
    return pd.DataFrame({"a": np.linspace(0.0, 1.0, len(idx))}, index=idx)


def _weeks(starts: List[str]) -> Dict[Any, pd.DataFrame]:
    return {pd.Timestamp(s, tz="UTC"): _week_frame(s) for s in starts}


def _count_calibrate(frames: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
    n = len(frames)
    return {"usable": n >= MIN_WEEKS, "weeks": n}


def _episode(onset: pd.Timestamp, evidence: Dict[str, Any]) -> Episode:
    return Episode("a", ("a",), onset, onset + pd.Timedelta(hours=1), None, True, evidence)


def _july_and_december_detect(frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
    tag = {"weeks": params["weeks"], "params_usable": bool(params["usable"])}
    return [_episode(DECEMBER_ONSET, dict(tag)), _episode(JULY_ONSET, dict(tag))]


def test_bound_and_episode_defaults_are_unchanged() -> None:
    assert Bound("a", ("a",)) == Bound("a", ("a",), context_channels=())
    assert Bound("a", ("a",)).context_channels == ()
    onset = pd.Timestamp("2026-07-01", tz="UTC")
    ep = Episode("a", ("a",), onset, onset, None, True, {"n": 1})
    assert ep.shadow_only is False
    ctx = SiteContext()
    assert (ctx.day_window, ctx.season_map, ctx.setpoints, ctx.bindings) == (None, None, None, ())


def test_build_site_context_takes_only_valid_stored_parts() -> None:
    binding = ChannelBinding("a", "indoor_sensor", "temperature", "C", "zone1", "measured")

    empty = build_site_context(None, [binding])
    assert (empty.day_window, empty.season_map, empty.setpoints) == (None, None, None)
    assert empty.bindings == (binding,)

    for bad in (
        {"start_hour": 8, "end_hour": 8},
        {"start_hour": True, "end_hour": 20},
        {"start_hour": 6, "end_hour": 24},
        {"start_hour": 6},
        "6-22",
    ):
        assert build_site_context({"day_window": bad}, []).day_window is None, bad

    good = build_site_context({"day_window": {"start_hour": 22, "end_hour": 6}}, [])
    assert good.day_window == {"start_hour": 22, "end_hour": 6}

    no_july = {k: v for k, v in DEFAULT_SEASON_MAP.items() if k != "7"}
    doc = {"day_window": {"start_hour": 6, "end_hour": 22}, "season_map": no_july, "setpoints": ["x"]}
    ctx = build_site_context(doc, [])
    assert ctx.season_map is None
    assert ctx.day_window == {"start_hour": 6, "end_hour": 22}
    assert ctx.setpoints is None

    empty_name = dict(DEFAULT_SEASON_MAP, **{"3": ""})
    assert build_site_context({"season_map": empty_name}, []).season_map is None

    int_keys = {int(k): v for k, v in DEFAULT_SEASON_MAP.items()}
    full = build_site_context({"season_map": int_keys, "setpoints": {"humidity": {"day": [60, 85]}}}, [])
    assert full.season_map == {str(k): v for k, v in int_keys.items()}
    assert full.setpoints == {"humidity": {"day": [60, 85]}}
    assert full.day_window is None


def test_is_day_matches_the_band_breach_convention() -> None:
    hours = np.arange(24)
    for start, end in ((6, 22), (22, 6), (0, 12)):
        window = {"start_hour": start, "end_hour": end}
        got = is_day(hours, window)
        assert got.dtype == bool
        expected = np.array([band_breach_is_day(int(h), window) for h in hours])
        np.testing.assert_array_equal(got, expected)


def test_week_season_is_the_season_of_the_thursday() -> None:
    assert week_season(pd.Timestamp("2026-09-28", tz="UTC"), DEFAULT_SEASON_MAP) == "winter"
    assert week_season(pd.Timestamp("2026-04-27", tz="UTC"), DEFAULT_SEASON_MAP) == "winter"
    assert week_season(pd.Timestamp("2026-05-04", tz="UTC"), DEFAULT_SEASON_MAP) == "summer"
    assert season_names(DEFAULT_SEASON_MAP) == ("summer", "winter")
    idx = pd.DatetimeIndex(["2026-04-30 23:00", "2026-05-01 00:00"], tz="UTC")
    assert list(season_of(idx, DEFAULT_SEASON_MAP)) == ["winter", "summer"]


def test_calibrate_by_season_keeps_pooled_params_at_the_top_level() -> None:
    frames = _weeks(JULY_WEEKS)
    # December weeks keyed by an int: their season comes from the frame's first sample.
    for i, start in enumerate(DECEMBER_WEEKS):
        frames[i] = _week_frame(start)
    params = calibrate_by_season(_count_calibrate, frames, DEFAULT_SEASON_MAP)
    assert params["weeks"] == 7
    assert params["usable"] is True
    assert params["pooled_usable"] is True
    seasons = params["seasonal"]["seasons"]
    assert seasons["summer"] == {"usable": True, "weeks": 5}
    assert seasons["winter"] == {"usable": False, "weeks": 2}
    assert params["seasonal"]["season_map"] == DEFAULT_SEASON_MAP


def test_calibrate_by_season_is_usable_when_only_a_season_is() -> None:
    frames = _weeks(JULY_WEEKS + DECEMBER_WEEKS)

    def summer_only(weeks: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        months = {pd.Timestamp(k).month for k in weeks}
        return {"usable": bool(weeks) and months <= {6, 7}, "weeks": len(weeks)}

    params = calibrate_by_season(summer_only, frames, DEFAULT_SEASON_MAP)
    assert params["pooled_usable"] is False
    assert params["seasonal"]["seasons"]["summer"]["usable"] is True
    assert params["seasonal"]["seasons"]["winter"]["usable"] is False
    assert params["usable"] is True
    assert params["weeks"] == 7


def test_detect_by_season_uses_season_params_and_marks_pooled_as_shadow_only() -> None:
    params = calibrate_by_season(_count_calibrate, _weeks(JULY_WEEKS + DECEMBER_WEEKS), DEFAULT_SEASON_MAP)
    frame = _week_frame("2026-07-13")
    episodes = detect_by_season(_july_and_december_detect, frame, params)
    assert len(episodes) == 2
    july, december = episodes
    assert july.onset == JULY_ONSET
    assert july.shadow_only is False
    assert july.evidence == {"weeks": 5, "params_usable": True, "season": "summer", "calibration": "season"}
    assert december.onset == DECEMBER_ONSET
    assert december.shadow_only is True
    assert december.evidence == {"weeks": 7, "params_usable": True, "season": "winter", "calibration": "pooled"}
    assert "seasonal" in params  # input not mutated
    assert params["seasonal"]["seasons"]["winter"]["usable"] is False


def test_detect_by_season_without_seasonal_key_is_a_plain_call() -> None:
    params = {"usable": True, "weeks": 9}
    calls: List[Mapping[str, Any]] = []

    def detect_one(frame: pd.DataFrame, p: Mapping[str, Any]) -> List[Episode]:
        calls.append(p)
        return _july_and_december_detect(frame, p)

    frame = _week_frame("2026-07-13")
    got = detect_by_season(detect_one, frame, params)
    assert calls == [params] and calls[0] is params
    assert got == _july_and_december_detect(frame, params)
    assert all(ep.shadow_only is False and "season" not in ep.evidence for ep in got)


def test_detect_by_season_writes_nothing_for_a_season_with_no_usable_params() -> None:
    frame = _week_frame("2026-07-13")
    summer_ok = {
        "usable": True,
        "weeks": 3,
        "pooled_usable": False,
        "seasonal": {
            "season_map": dict(DEFAULT_SEASON_MAP),
            "seasons": {"summer": {"usable": True, "weeks": 5}, "winter": {"usable": False, "weeks": 2}},
        },
    }
    got = detect_by_season(_july_and_december_detect, frame, summer_ok)
    assert [ep.onset for ep in got] == [JULY_ONSET]
    assert got[0].evidence["calibration"] == "season"

    nothing = dict(summer_ok, usable=False)
    nothing["seasonal"] = {
        "season_map": dict(DEFAULT_SEASON_MAP),
        "seasons": {"summer": {"usable": False, "weeks": 1}, "winter": {"usable": False, "weeks": 2}},
    }
    assert detect_by_season(_july_and_december_detect, frame, nothing) == []


def test_context_signature_is_stable_and_none_for_nothing() -> None:
    a = context_signature({"day_window": {"start_hour": 6, "end_hour": 22}, "season_map": dict(DEFAULT_SEASON_MAP)})
    b = context_signature({"season_map": dict(DEFAULT_SEASON_MAP), "day_window": {"end_hour": 22, "start_hour": 6}})
    assert a is not None and a == b
    assert len(a) == 64 and int(a, 16) >= 0
    assert context_signature({}) is None
    assert context_signature({"day_window": None}) is None
    with_none = context_signature(
        {"day_window": {"start_hour": 6, "end_hour": 22}, "season_map": dict(DEFAULT_SEASON_MAP), "setpoints": None}
    )
    assert with_none == a
    other = context_signature({"day_window": {"start_hour": 7, "end_hour": 22}, "season_map": dict(DEFAULT_SEASON_MAP)})
    assert other != a


def test_seasonal_params_and_evidence_are_json_values() -> None:
    frames = _weeks(JULY_WEEKS + DECEMBER_WEEKS)
    params = calibrate_by_season(_count_calibrate, frames, {int(k): v for k, v in DEFAULT_SEASON_MAP.items()})
    assert_json_value(params)
    episodes = detect_by_season(_july_and_december_detect, _week_frame("2026-07-13"), params)
    assert episodes
    for ep in episodes:
        assert_json_value(ep.evidence)


# ---------------------------------------------------------------------------
# regime periods (ADR-107 D2, D3; task RP-1)
# ---------------------------------------------------------------------------

UTC = "UTC"


def _ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz=UTC)


def _period(pid: str, kind: str, start: str, end) -> RegimePeriod:
    return RegimePeriod(period_id=pid, kind=kind, start=_ts(start), end=None if end is None else _ts(end))


def _regime_context(*periods: RegimePeriod) -> SiteContext:
    return build_site_context(None, [], regime_periods=periods)


def test_regime_at_returns_the_period_that_holds_the_time():
    nov = _period("p-nov", "empty", "2026-11-12", "2026-11-20")
    dec = _period("p-dec", "no_crop", "2026-12-01", "2026-12-10")
    ctx = _regime_context(dec, nov)
    assert regime_at(ctx, _ts("2026-11-15 06:00")).period_id == "p-nov"
    assert regime_at(ctx, _ts("2026-12-05 23:59")).period_id == "p-dec"
    assert regime_at(ctx, _ts("2026-11-25 12:00")) is None
    # A naive timestamp is UTC.
    assert regime_at(ctx, pd.Timestamp("2026-11-12 00:00")).period_id == "p-nov"
    # A timestamp of another zone is compared in UTC: 2026-11-12 00:30+01:00 is 2026-11-11 23:30 UTC.
    assert regime_at(ctx, pd.Timestamp("2026-11-12 00:30", tz="Europe/Amsterdam")) is None


def test_regime_at_treats_the_end_as_exclusive_and_an_open_period_as_endless():
    closed = _period("closed", "empty", "2026-11-12", "2026-11-20")
    ctx = _regime_context(closed)
    assert regime_at(ctx, _ts("2026-11-12 00:00")).period_id == "closed"  # start inclusive
    assert regime_at(ctx, _ts("2026-11-19 23:59:59")).period_id == "closed"
    assert regime_at(ctx, _ts("2026-11-20 00:00")) is None  # end exclusive
    assert regime_at(ctx, _ts("2026-11-11 23:59:59")) is None

    open_ctx = _regime_context(_period("open", "empty", "2026-11-12", None))
    assert regime_at(open_ctx, _ts("2026-11-11 23:59")) is None
    assert regime_at(open_ctx, _ts("2099-01-01")).period_id == "open"


def test_regime_at_is_none_without_context_or_periods():
    t = _ts("2026-11-15")
    assert regime_at(None, t) is None
    assert regime_at(build_site_context(None, []), t) is None
    assert regime_at(SiteContext(), t) is None
    # The same time is found once a period holds it (the check can fail).
    assert regime_at(_regime_context(_period("p", "empty", "2026-11-01", None)), t) is not None


def test_build_site_context_drops_malformed_periods_and_sorts_the_rest():
    late = _period("late", "no_crop", "2026-12-01", None)
    early = _period("early", "empty", "2026-11-01", "2026-11-05")
    unknown_kind = _period("bad-kind", "fallow", "2026-10-01", "2026-10-05")
    end_before_start = _period("bad-order", "empty", "2026-10-10", "2026-10-09")
    zero_length = _period("zero", "empty", "2026-10-20", "2026-10-20")
    not_a_period = {"period_id": "dict", "kind": "empty", "start": "2026-09-01", "end": None}
    unparseable = RegimePeriod(period_id="garbage", kind="empty", start="not a date", end=None)
    ctx = build_site_context(
        {"day_window": {"start_hour": 6, "end_hour": 20}},
        [],
        regime_periods=[late, unknown_kind, end_before_start, early, zero_length, not_a_period, unparseable],
    )
    assert [p.period_id for p in ctx.regime_periods] == ["early", "late"]
    assert regime_spans(ctx) == [(_ts("2026-11-01"), _ts("2026-11-05")), (_ts("2026-12-01"), None)]
    # A naive start is taken as UTC; the other parts of the context are kept.
    naive = build_site_context(None, [], [RegimePeriod("n", "empty", pd.Timestamp("2026-11-01"), None)])
    assert naive.regime_periods[0].start == _ts("2026-11-01")
    assert ctx.day_window == {"start_hour": 6, "end_hour": 20}
    assert build_site_context(None, []).regime_periods == ()


def test_week_in_regime_is_true_for_a_partly_covered_week():
    # Period from Wednesday to Friday of the week of 2026-11-09 (a Monday).
    ctx = _regime_context(_period("mid", "empty", "2026-11-11", "2026-11-13"))
    week = (_ts("2026-11-09"), _ts("2026-11-16"))
    assert week_in_regime(ctx, *week) is True
    # A week that the period starts in at its last day.
    assert week_in_regime(_regime_context(_period("s", "no_crop", "2026-11-15", None)), *week) is True
    # A week that a period started before and ends in.
    assert week_in_regime(_regime_context(_period("e", "empty", "2026-11-01", "2026-11-10")), *week) is True
    # Half-open on both sides: a period ending at the week start, or starting at the week end, does not overlap.
    assert week_in_regime(_regime_context(_period("b", "empty", "2026-11-01", "2026-11-09")), *week) is False
    assert week_in_regime(_regime_context(_period("a", "empty", "2026-11-16", None)), *week) is False
    assert week_in_regime(None, *week) is False


def test_in_regime_filters_by_kind():
    ctx = _regime_context(
        _period("e", "empty", "2026-11-12 00:00", "2026-11-12 03:00"),
        _period("n", "no_crop", "2026-11-12 03:00", "2026-11-12 06:00"),
    )
    idx = pd.date_range(_ts("2026-11-11 23:00"), periods=9, freq="h")  # 23:00 .. 07:00
    any_kind = in_regime(ctx, idx)
    only_empty = in_regime(ctx, idx, kinds=("empty",))
    only_no_crop = in_regime(ctx, idx, kinds=("no_crop",))
    assert any_kind.dtype == bool and any_kind.shape == (9,)
    assert any_kind.tolist() == [False, True, True, True, True, True, True, False, False]
    assert only_empty.tolist() == [False, True, True, True, False, False, False, False, False]
    assert only_no_crop.tolist() == [False, False, False, False, True, True, True, False, False]
    assert not in_regime(None, idx).any()
    # A naive index is UTC.
    assert in_regime(ctx, idx.tz_localize(None), kinds=("empty",)).tolist() == only_empty.tolist()


# ---------------------------------------------------------------------------
# kind declarations read from the class (ADR-109 D5, D6)
# ---------------------------------------------------------------------------


def test_detects_with_context_is_read_from_the_class_and_only_exactly_true():
    class Declares:
        detects_with_context = True

    class Truthy:
        detects_with_context = 1

    class StringTrue:
        detects_with_context = "True"

    class Absent:
        pass

    class InstanceOnly:
        def __init__(self) -> None:
            self.detects_with_context = True

    class ClassFalseInstanceTrue:
        detects_with_context = False

        def __init__(self) -> None:
            self.detects_with_context = True

    assert detects_with_context(Declares()) is True
    assert detects_with_context(Truthy()) is False
    assert detects_with_context(StringTrue()) is False
    assert detects_with_context(Absent()) is False
    instance_only = InstanceOnly()
    assert instance_only.detects_with_context is True
    assert detects_with_context(instance_only) is False
    assert detects_with_context(ClassFalseInstanceTrue()) is False


def test_active_regime_kinds_is_a_class_tuple_of_known_kinds_or_none():
    class Absent:
        pass

    class AList:
        active_only_in_regimes = ["empty"]

    class Unknown:
        active_only_in_regimes = ("empty", "harvest")

    class EmptyTuple:
        active_only_in_regimes = ()

    class InstanceOnly:
        def __init__(self) -> None:
            self.active_only_in_regimes = ("empty",)

    class Empty:
        active_only_in_regimes = ("empty",)

    class Both:
        active_only_in_regimes = ("empty", "no_crop")

    for kind in (Absent(), AList(), Unknown(), EmptyTuple(), InstanceOnly()):
        assert active_regime_kinds(kind) is None, type(kind).__name__
    assert active_regime_kinds(Empty()) == ("empty",)
    assert active_regime_kinds(Both()) == ("empty", "no_crop")
