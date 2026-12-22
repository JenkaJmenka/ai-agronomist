"""stuck_tolerant rest levels per season (ADR-090 D1, D2, D3, D5, D6; task HI-3).

For a quantity listed in ``SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` and a
context with a season map, ``season_rest_levels`` adds, after the pooled
calibration, the rest levels the clean weeks of each season rest at in at
least two of them, uncut at ``SITE_DETECTOR_EVIDENCE_MAX_LIST`` and empty over
``SITE_DETECTOR_PARAMS_MAX_LIST``. Detection clears a flat window at a level of
its own sample's season (UTC month); it never flags one. The pooled params
and calibration are unchanged; the season map joins the context signature for
a listed quantity only.

All data are synthetic, built here (the style of
``test_site_detection_stuck_context.py``): clean UTC weeks at a 5 minute
cadence of a humidity-like channel ``rh`` (daily cycle between about 62 and 88
plus noise) and of a humidity-deficit-like channel ``hd``. A "rest" is a
stretch of hours held exactly at one value.
"""

from __future__ import annotations

import copy
import inspect
from typing import Dict, List, Sequence, Tuple

import numpy as np
import pandas as pd
import pytest

from src.config import DEFAULT_SEASON_MAP
from src.models.site_detection import Bound, ChannelBinding, assert_json_value, assert_params_value
from src.models.site_detection import stuck_tolerant
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

RH, HD = "rh", "hd"
WEEK = 2016  # 5-minute samples per week
DAY = 288  # 5-minute samples per day
CLEAN_WEEKS = 8
STEP = 0.1
SUMMER_T0 = pd.Timestamp("2026-07-06", tz="UTC")  # a Monday; 8 weeks of July and August
WINTER_T0 = pd.Timestamp("2026-11-02", tz="UTC")  # a Monday; November is winter in the default map
SUMMER_DAY = pd.Timestamp("2026-07-20", tz="UTC")
WINTER_DAY = pd.Timestamp("2026-12-14", tz="UTC")
# A rest level of the winter rest weeks, far from the daily cycle's extremes
# (the pooled dwell values) and mid-cycle, so the clean data never rests there.
WINTER_LEVEL = 75.0
OTHER_LEVEL = 70.0
# More levels than SITE_DETECTOR_EVIDENCE_MAX_LIST, each away from the others
# and from the cycle's extremes by more than twice the pooled dwell width.
MANY_LEVELS: Tuple[float, ...] = (66.0, 68.0, 70.0, 72.0, 74.0, 76.0, 78.0, 80.0, 82.0, 84.0)
REST_HOURS = 4.0
DET = StuckTolerantDetector()
OTHER_SEASON_MAP = {str(m): ("cold" if m in (1, 2, 3, 12) else "warm") for m in range(1, 13)}


# ---------------------------------------------------------------------------
# synthetic data
# ---------------------------------------------------------------------------


def _binding(key: str, quantity: str, unit: str) -> ChannelBinding:
    return ChannelBinding(channel_key=key, role="indoor_sensor", quantity=quantity, unit=unit, location="", status="measured")


RH_BINDING = _binding(RH, "relative_humidity", "%")
HD_BINDING = _binding(HD, "humidity_deficit", "g/m³")


def _hours(idx: pd.DatetimeIndex) -> np.ndarray:
    idx = idx.tz_convert("UTC")
    return idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0


def _humidity(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Daily cycle between about 62 and 88 (low at 15:00 UTC, high at 03:00) plus noise."""
    h = _hours(idx)
    x = 75.0 + 13.0 * np.cos(2 * np.pi * (h - 3.0) / 24.0) + rng.normal(0.0, 0.4, h.size)
    return np.round(np.clip(x, 55.0, 95.0) / STEP) * STEP


def _deficit(idx: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """Humidity deficit between about 2 and 8 g/m³ plus noise; never 0."""
    h = _hours(idx)
    x = 5.0 + 3.0 * np.cos(2 * np.pi * (h - 15.0) / 24.0) + rng.normal(0.0, 0.1, h.size)
    return np.round(np.clip(x, 1.0, 10.0) / STEP) * STEP


def _frame(start: pd.Timestamp, periods: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=periods, freq="5min", tz="UTC")
    return pd.DataFrame({RH: _humidity(idx, rng), HD: _deficit(idx, rng)}, index=idx)


def _weeks(start: pd.Timestamp, n: int, seed: int) -> Dict[pd.Timestamp, pd.DataFrame]:
    full = _frame(start, n * WEEK, seed)
    return {start + pd.Timedelta(days=7 * i): full.iloc[i * WEEK : (i + 1) * WEEK] for i in range(n)}


def _set(frame: pd.DataFrame, key: str, f0, f1, value: float) -> pd.DataFrame:
    out = frame.copy()
    out.loc[(out.index >= f0) & (out.index < f1), key] = value
    return out


def _rest(frame: pd.DataFrame, day: pd.Timestamp, start_h: float, value: float, hours: float = REST_HOURS):
    f0 = day + pd.Timedelta(hours=start_h)
    return _set(frame, RH, f0, f0 + pd.Timedelta(hours=hours), value)


def _with_rests(weeks: Dict[pd.Timestamp, pd.DataFrame], levels: Sequence[float]) -> Dict[pd.Timestamp, pd.DataFrame]:
    """Each week rests at each of ``levels``: one rest of REST_HOURS from 01:00 or 13:00 UTC, two per day."""
    out = {}
    for week, frame in weeks.items():
        for i, level in enumerate(levels):
            frame = _rest(frame, week + pd.Timedelta(days=i // 2), 1.0 + 12.0 * (i % 2), level)
        out[week] = frame
    return out


def _test_frame(day: pd.Timestamp, days: int = 3, seed: int = 101) -> pd.DataFrame:
    """``days`` days from the day before ``day`` (so a trailing window always fits), another seed."""
    return _frame(day - pd.Timedelta(days=1), days * DAY, seed)


def _span(day: pd.Timestamp, start_h: float, hours: float):
    f0 = day + pd.Timedelta(hours=start_h)
    return f0, f0 + pd.Timedelta(hours=hours)


def _overlaps(ep, f0, f1) -> bool:
    end = ep.end if ep.end is not None else pd.Timestamp.max.tz_localize("UTC")
    return ep.onset < f1 and end >= f0


def _hits(eps, f0, f1) -> List:
    return [e for e in eps if _overlaps(e, f0, f1)]


def _context(bindings: Sequence[ChannelBinding], season_map=None) -> SiteContext:
    return SiteContext(day_window=None, season_map=season_map, setpoints=None, bindings=tuple(bindings))


def _bound(key: str) -> Bound:
    return Bound(key, (key,))


@pytest.fixture(scope="module")
def summer_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    return _weeks(SUMMER_T0, CLEAN_WEEKS, seed=7)


@pytest.fixture(scope="module")
def pooled(summer_weeks) -> Dict:
    """The pooled params of ``rh`` on the summer weeks, without context."""
    params = DET.calibrate(_bound(RH), summer_weeks)
    assert params["usable"] is True
    return params


@pytest.fixture(scope="module")
def winter_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    return _weeks(WINTER_T0, 3, seed=21)


def _rest_frames(summer_weeks, winter_weeks, winter_levels: Sequence[float]) -> Dict[pd.Timestamp, pd.DataFrame]:
    return {**summer_weeks, **_with_rests(winter_weeks, winter_levels)}


def _season_params(pooled, rest_frames, season_map=DEFAULT_SEASON_MAP) -> Dict:
    return DET.season_rest_levels(_bound(RH), pooled, rest_frames, _context([RH_BINDING], season_map))


def _near(values: Sequence[float], level: float, width: float) -> bool:
    return any(abs(v - level) <= width for v in values)


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


def test_calibrate_is_unchanged_but_for_the_signature(summer_weeks):
    assert stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES == ("relative_humidity",)
    bound = _bound(RH)
    without_map = DET.calibrate(bound, summer_weeks, context=_context([RH_BINDING]))
    with_map = DET.calibrate(bound, summer_weeks, context=_context([RH_BINDING], DEFAULT_SEASON_MAP))
    assert with_map["usable"] is True
    assert set(with_map) == set(without_map)
    for key in without_map:
        if key != "site_context_signature":
            assert with_map[key] == without_map[key], key
    # Not vacuous: the season map is part of the signature for relative humidity.
    assert with_map["site_context_signature"] != without_map.get("site_context_signature")
    assert "dwell_values_by_season" not in with_map
    assert list(inspect.signature(StuckTolerantDetector.calibrate).parameters) == [
        "self",
        "bound",
        "clean_frames_by_week",
        "context",
    ]


def test_pooled_params_are_unchanged_by_season_rest_levels(pooled, summer_weeks, winter_weeks):
    out = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL]))
    assert set(out) == set(pooled) | {"dwell_values_by_season"}
    for key, value in pooled.items():
        assert out[key] == value, key
    block = out["dwell_values_by_season"]
    assert block["season_map"] == {str(k): str(v) for k, v in DEFAULT_SEASON_MAP.items()}
    assert set(block["seasons"]) == {"summer", "winter"}
    assert block["seasons"]["summer"]["weeks"] == CLEAN_WEEKS
    assert block["seasons"]["winter"]["weeks"] == len(winter_weeks)


def test_a_winter_rest_level_clears_a_winter_window_and_not_a_summer_window(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    width = pooled["dwell_width"]
    assert not _near(pooled["dwell_values"], WINTER_LEVEL, width)
    params = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL]))
    seasons = params["dwell_values_by_season"]["seasons"]
    assert _near(seasons["winter"]["levels"], WINTER_LEVEL, width)
    assert not _near(seasons["summer"]["levels"], WINTER_LEVEL, width)

    winter_span = _span(WINTER_DAY, 1.0, 6.0)
    winter = _rest(_test_frame(WINTER_DAY), WINTER_DAY, 1.0, WINTER_LEVEL, hours=6.0)
    assert _hits(DET.detect(bound, winter, params), *winter_span) == []
    # Not vacuous: the pooled params alone flag the same window.
    assert len(_hits(DET.detect(bound, winter, pooled), *winter_span)) >= 1

    summer_span = _span(SUMMER_DAY, 1.0, 6.0)
    summer = _rest(_test_frame(SUMMER_DAY), SUMMER_DAY, 1.0, WINTER_LEVEL, hours=6.0)
    assert len(_hits(DET.detect(bound, summer, params), *summer_span)) >= 1
    assert DET.detect(bound, summer, params) == DET.detect(bound, summer, pooled)


def test_season_rest_levels_only_clear(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    params = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL]))
    frame = _test_frame(WINTER_DAY, days=4)
    day1, day2 = WINTER_DAY, WINTER_DAY + pd.Timedelta(days=1)
    frame = _rest(frame, day1, 1.0, WINTER_LEVEL, hours=5.0)
    frame = _rest(frame, day1, 13.0, OTHER_LEVEL, hours=5.0)
    # One flat stretch: other level, the winter level, the other level again.
    frame = _rest(frame, day2, 1.0, OTHER_LEVEL, hours=3.0)
    frame = _rest(frame, day2, 4.0, WINTER_LEVEL, hours=3.0)
    frame = _rest(frame, day2, 7.0, OTHER_LEVEL, hours=3.0)
    frame = _rest(frame, day2, 15.0, WINTER_LEVEL, hours=8.0)

    with_levels = DET.detect(bound, frame, params)
    without = DET.detect(bound, frame, pooled)
    assert without, "not vacuous: the frame has episodes without the season levels"
    for ep in with_levels:
        assert any(_overlaps(other, ep.onset, ep.end or frame.index[-1]) for other in without), ep
    splits = sum(
        max(0, sum(1 for ep in with_levels if _overlaps(ep, o.onset, o.end or frame.index[-1])) - 1) for o in without
    )
    assert len(with_levels) <= len(without) + splits
    # Not vacuous: the season levels cleared something.
    assert len(with_levels) < len(without)


def test_a_season_level_needs_two_weeks_of_its_season(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    width = pooled["dwell_width"]
    winter_keys = sorted(winter_weeks)
    winter_span = _span(WINTER_DAY, 1.0, 6.0)
    winter = _rest(_test_frame(WINTER_DAY), WINTER_DAY, 1.0, WINTER_LEVEL, hours=6.0)

    # One winter week rests at the level: no winter level there.
    one = dict(winter_weeks)
    one[winter_keys[0]] = _with_rests({winter_keys[0]: winter_weeks[winter_keys[0]]}, [WINTER_LEVEL])[winter_keys[0]]
    params = _season_params(pooled, {**summer_weeks, **one})
    assert not _near(params["dwell_values_by_season"]["seasons"]["winter"]["levels"], WINTER_LEVEL, width)
    assert len(_hits(DET.detect(bound, winter, params), *winter_span)) >= 1

    # One winter week and one summer week: still not a level of either season.
    summer_key = sorted(summer_weeks)[0]
    summer = dict(summer_weeks)
    summer[summer_key] = _with_rests({summer_key: summer_weeks[summer_key]}, [WINTER_LEVEL])[summer_key]
    params = _season_params(pooled, {**summer, **one})
    for entry in params["dwell_values_by_season"]["seasons"].values():
        assert not _near(entry["levels"], WINTER_LEVEL, width)
    assert len(_hits(DET.detect(bound, winter, params), *winter_span)) >= 1

    # Not vacuous: two winter weeks make it a winter level.
    two = dict(one)
    two[winter_keys[1]] = _with_rests({winter_keys[1]: winter_weeks[winter_keys[1]]}, [WINTER_LEVEL])[winter_keys[1]]
    params = _season_params(pooled, {**summer_weeks, **two})
    assert _near(params["dwell_values_by_season"]["seasons"]["winter"]["levels"], WINTER_LEVEL, width)
    assert _hits(DET.detect(bound, winter, params), *winter_span) == []


def test_season_list_is_not_cut_at_the_evidence_limit(pooled, summer_weeks, winter_weeks):
    assert len(MANY_LEVELS) > stuck_tolerant.SITE_DETECTOR_EVIDENCE_MAX_LIST
    params = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, MANY_LEVELS))
    winter = params["dwell_values_by_season"]["seasons"]["winter"]
    width = pooled["dwell_width"]
    assert winter["over_limit"] is False
    assert winter["count"] == len(winter["levels"])
    assert winter["count"] > stuck_tolerant.SITE_DETECTOR_EVIDENCE_MAX_LIST
    for level in MANY_LEVELS:
        assert _near(winter["levels"], level, width), level
    assert len(params["dwell_values"]) <= stuck_tolerant.SITE_DETECTOR_EVIDENCE_MAX_LIST
    assert params["dwell_values"] == pooled["dwell_values"]


def test_season_list_over_the_params_limit_adds_nothing(monkeypatch, pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    count = _season_params(pooled, rest_frames)["dwell_values_by_season"]["seasons"]["winter"]["count"]
    assert count >= 2
    monkeypatch.setattr(stuck_tolerant, "SITE_DETECTOR_PARAMS_MAX_LIST", count - 1)
    params = _season_params(pooled, rest_frames)
    winter = params["dwell_values_by_season"]["seasons"]["winter"]
    assert winter == {"weeks": len(winter_weeks), "count": count, "over_limit": True, "levels": []}

    frame = _rest(_test_frame(WINTER_DAY), WINTER_DAY, 1.0, WINTER_LEVEL, hours=6.0)
    without_key = {k: v for k, v in params.items() if k != "dwell_values_by_season"}
    eps = DET.detect(bound, frame, params)
    assert eps == DET.detect(bound, frame, without_key)
    assert len(_hits(eps, *_span(WINTER_DAY, 1.0, 6.0))) >= 1


def test_quantity_outside_the_table_is_unchanged(summer_weeks, winter_weeks):
    bound = _bound(HD)
    bindings = [HD_BINDING]
    params = DET.calibrate(bound, summer_weeks, context=_context(bindings, DEFAULT_SEASON_MAP))
    assert params["usable"] is True
    out = DET.season_rest_levels(
        bound, params, {**summer_weeks, **winter_weeks}, _context(bindings, DEFAULT_SEASON_MAP)
    )
    assert out == params
    assert "dwell_values_by_season" not in out
    assert DET.context_signature(bound, _context(bindings, DEFAULT_SEASON_MAP)) == DET.context_signature(
        bound, _context(bindings)
    )


def test_no_season_map_or_unusable_params_or_no_rest_frames_is_unchanged(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    no_map = DET.season_rest_levels(bound, pooled, rest_frames, _context([RH_BINDING]))
    assert no_map == pooled
    no_context = DET.season_rest_levels(bound, pooled, rest_frames, None)
    assert no_context == pooled
    unusable = {"usable": False, "reason": "calibrating"}
    assert DET.season_rest_levels(bound, unusable, rest_frames, _context([RH_BINDING], DEFAULT_SEASON_MAP)) == unusable
    no_frames = DET.season_rest_levels(bound, pooled, {}, _context([RH_BINDING], DEFAULT_SEASON_MAP))
    assert no_frames == pooled
    # Not vacuous: with all four the key is added.
    assert "dwell_values_by_season" in _season_params(pooled, rest_frames)


def test_signature_holds_the_season_map_only_for_a_listed_quantity():
    rh, hd = _bound(RH), _bound(HD)
    rh_sigs = {
        DET.context_signature(rh, _context([RH_BINDING], DEFAULT_SEASON_MAP)),
        DET.context_signature(rh, _context([RH_BINDING], OTHER_SEASON_MAP)),
        DET.context_signature(rh, _context([RH_BINDING])),
    }
    assert len(rh_sigs) == 3
    hd_sigs = {
        DET.context_signature(hd, _context([HD_BINDING], DEFAULT_SEASON_MAP)),
        DET.context_signature(hd, _context([HD_BINDING], OTHER_SEASON_MAP)),
        DET.context_signature(hd, _context([HD_BINDING])),
    }
    assert len(hd_sigs) == 1
    assert None not in hd_sigs


def test_empty_table_gives_todays_detector(monkeypatch, summer_weeks, winter_weeks):
    bound = _bound(RH)
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    frame = _rest(_test_frame(WINTER_DAY), WINTER_DAY, 1.0, WINTER_LEVEL, hours=6.0)
    with_map = _context([RH_BINDING], DEFAULT_SEASON_MAP)
    # Not vacuous: with the table, the map changes the signature and the episodes.
    listed = DET.season_rest_levels(bound, DET.calibrate(bound, summer_weeks, context=with_map), rest_frames, with_map)
    assert "dwell_values_by_season" in listed

    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES", ())
    today = DET.calibrate(bound, summer_weeks, context=_context([RH_BINDING]))
    params = DET.calibrate(bound, summer_weeks, context=with_map)
    assert params == today
    assert DET.context_signature(bound, with_map) == DET.context_signature(bound, _context([RH_BINDING]))
    assert listed["site_context_signature"] != today["site_context_signature"]
    out = DET.season_rest_levels(bound, params, rest_frames, with_map)
    assert out == today
    assert DET.detect(bound, frame, out) == DET.detect(bound, frame, today)
    assert DET.detect(bound, frame, listed) != DET.detect(bound, frame, today)


def test_season_is_taken_per_sample_by_utc_month(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    params = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL]))
    assert DEFAULT_SEASON_MAP["9"] == "summer" and DEFAULT_SEASON_MAP["10"] == "winter"
    boundary = pd.Timestamp("2026-10-01", tz="UTC")
    span = (boundary - pd.Timedelta(hours=6), boundary + pd.Timedelta(hours=4))
    utc = _set(_test_frame(boundary), RH, *span, WINTER_LEVEL)
    # The local month in Tokyo (UTC+9) turns at 15:00 UTC on 30 September.
    tokyo = utc.tz_convert("Asia/Tokyo")
    for frame in (utc, tokyo):
        without = _hits(DET.detect(bound, frame, pooled), *span)
        assert len(without) == 1 and without[0].end >= boundary
        hits = _hits(DET.detect(bound, frame, params), *span)
        assert len(hits) == 1
        (ep,) = hits
        # Flagged up to the last September sample (UTC), cleared from the first October one.
        assert ep.end == boundary - pd.Timedelta(minutes=5)
        assert ep.onset == without[0].onset


def test_season_rest_levels_does_not_mutate_its_inputs(pooled, summer_weeks, winter_weeks):
    bound = _bound(RH)
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    context = _context([RH_BINDING], dict(DEFAULT_SEASON_MAP))
    params = copy.deepcopy(pooled)
    params_before = copy.deepcopy(params)
    frames_before = {k: v.copy() for k, v in rest_frames.items()}
    context_before = copy.deepcopy(context)
    out = DET.season_rest_levels(bound, params, rest_frames, context)
    assert "dwell_values_by_season" in out
    assert params == params_before
    assert set(rest_frames) == set(frames_before)
    for k, frame in rest_frames.items():
        pd.testing.assert_frame_equal(frame, frames_before[k])
    assert context == context_before
    # The result shares no mutable part with the input.
    out["dwell_values"].append(-1.0)
    out["clean_budget"]["mutated"] = True
    assert params == params_before


def test_dwell_values_default_cut_reads_the_module_limit_at_call_time(monkeypatch):
    levels_by_week = [[1.0, 2.0, 3.0, 4.0, 5.0], [1.0, 2.0, 3.0, 4.0, 5.0]]
    assert len(stuck_tolerant._dwell_values(levels_by_week, 0.1)) == 5
    monkeypatch.setattr(stuck_tolerant, "SITE_DETECTOR_EVIDENCE_MAX_LIST", 2)
    assert len(stuck_tolerant._dwell_values(levels_by_week, 0.1)) == 2
    assert stuck_tolerant._dwell_values(levels_by_week, 0.1, cut=False) == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_params_with_season_levels_pass_assert_params_value(pooled, summer_weeks, winter_weeks):
    params = _season_params(pooled, _rest_frames(summer_weeks, winter_weeks, MANY_LEVELS))
    winter = params["dwell_values_by_season"]["seasons"]["winter"]
    assert len(winter["levels"]) > stuck_tolerant.SITE_DETECTOR_EVIDENCE_MAX_LIST
    assert_params_value(params)
    for value in winter["levels"]:
        assert type(value) is float
    with pytest.raises(ValueError, match="SITE_DETECTOR_EVIDENCE_MAX_LIST"):
        assert_json_value(params)


# ---------------------------------------------------------------------------
# review fixes (ADR-090 section 9.5.2 A1, A2; N4; task HI-13)
# ---------------------------------------------------------------------------


def _without_map(context):
    if context is None:
        return None
    return SiteContext(
        day_window=context.day_window, season_map=None, setpoints=context.setpoints, bindings=context.bindings
    )


def _cached_call(params, rest_frames, cache, context=None) -> Dict:
    context = _context([RH_BINDING], DEFAULT_SEASON_MAP) if context is None else context
    return DET.season_rest_levels(_bound(RH), params, rest_frames, context, week_levels_cache=cache)


def _counting(monkeypatch) -> List[int]:
    calls = [0]
    real = stuck_tolerant._week_rest_levels

    def wrapper(*args, **kwargs):
        calls[0] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(stuck_tolerant, "_week_rest_levels", wrapper)
    return calls


def test_wants_season_rest_levels_follows_the_table(monkeypatch, pooled, summer_weeks, winter_weeks):
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    both = [RH_BINDING, HD_BINDING]

    def check(bound, context) -> bool:
        wants = DET.wants_season_rest_levels(bound, context)
        assert type(wants) is bool
        out = DET.season_rest_levels(bound, pooled, rest_frames, context)
        assert wants == ("dwell_values_by_season" in out)
        changed = DET.context_signature(bound, context) != DET.context_signature(bound, _without_map(context))
        assert wants == changed
        return wants

    assert check(_bound(RH), _context(both, DEFAULT_SEASON_MAP)) is True
    assert check(_bound(RH), _context([RH_BINDING], OTHER_SEASON_MAP)) is True
    assert check(_bound(HD), _context(both, DEFAULT_SEASON_MAP)) is False
    assert check(_bound(RH), _context(both)) is False
    assert check(_bound(RH), None) is False
    # The table is read at call time: emptied after import, nothing wants levels.
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES", ())
    assert check(_bound(RH), _context(both, DEFAULT_SEASON_MAP)) is False


def test_week_levels_cache_gives_the_same_params(pooled, summer_weeks, winter_weeks):
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    cache: Dict = {}
    full = _cached_call(pooled, rest_frames, cache)
    assert "dwell_values_by_season" in full
    assert full == _season_params(pooled, rest_frames)
    assert len(cache) > 0
    # The runner's folds: every rest week left out in turn, one shared cache.
    for week in sorted(rest_frames):
        others = {k: v for k, v in rest_frames.items() if k != week}
        assert _cached_call(pooled, others, cache) == _season_params(pooled, others), week


def test_week_levels_cache_skips_the_second_computation(monkeypatch, pooled, summer_weeks, winter_weeks):
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    expected = _season_params(pooled, rest_frames)
    calls = _counting(monkeypatch)
    cache: Dict = {}
    assert _cached_call(pooled, rest_frames, cache) == expected
    assert calls[0] == len(rest_frames)
    assert _cached_call(pooled, rest_frames, cache) == expected
    assert calls[0] == len(rest_frames)
    # Not vacuous: without a cache every week is computed again.
    _season_params(pooled, rest_frames)
    assert calls[0] == 2 * len(rest_frames)


def test_week_levels_cache_misses_when_a_pooled_value_differs(monkeypatch, pooled, summer_weeks, winter_weeks):
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    other_tolerance = dict(pooled, tolerance=float(pooled["tolerance"]) * 2.0)
    other_hours = [h for h in stuck_tolerant.STUCK_TOLERANT_MIN_HOURS_GRID if float(h) != float(pooled["min_hours"])]
    other_min_hours = dict(pooled, min_hours=float(other_hours[0]))
    expected_tolerance = _season_params(other_tolerance, rest_frames)
    expected_min_hours = _season_params(other_min_hours, rest_frames)
    calls = _counting(monkeypatch)
    cache: Dict = {}
    _cached_call(pooled, rest_frames, cache)
    assert calls[0] == len(rest_frames)
    assert _cached_call(other_tolerance, rest_frames, cache) == expected_tolerance
    assert calls[0] == 2 * len(rest_frames)
    assert _cached_call(other_min_hours, rest_frames, cache) == expected_min_hours
    assert calls[0] == 3 * len(rest_frames)


def test_week_levels_cache_is_not_aliased(pooled, summer_weeks, winter_weeks):
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    expected = _season_params(pooled, rest_frames)
    cache: Dict = {}
    first = _cached_call(pooled, rest_frames, cache)
    cache_before = copy.deepcopy(cache)
    cached_ids = {id(v) for v in cache.values()}
    for entry in first["dwell_values_by_season"]["seasons"].values():
        assert id(entry["levels"]) not in cached_ids
        entry["levels"].append(-1.0)
        entry["levels"].insert(0, 999.0)
    assert cache == cache_before
    assert _cached_call(pooled, rest_frames, cache) == expected


def test_detector_keeps_no_state_with_a_cache(pooled, summer_weeks, winter_weeks):
    detector = StuckTolerantDetector()
    rest_frames = _rest_frames(summer_weeks, winter_weeks, [WINTER_LEVEL])
    context = _context([RH_BINDING], DEFAULT_SEASON_MAP)
    before = copy.deepcopy(vars(detector))
    cache: Dict = {}
    out = detector.season_rest_levels(_bound(RH), pooled, rest_frames, context, week_levels_cache=cache)
    detector.season_rest_levels(_bound(RH), pooled, rest_frames, context, week_levels_cache=cache)
    assert "dwell_values_by_season" in out and cache
    assert vars(detector) == before


def test_week_season_of_is_public():
    from src.models.site_detection import site_context

    smap = {str(k): str(v) for k, v in DEFAULT_SEASON_MAP.items()}
    assert site_context.week_season_of(WINTER_T0, None, smap) == site_context.week_season(WINTER_T0, smap) == "winter"
    assert site_context.week_season_of(SUMMER_T0, None, smap) == "summer"
    # Another key: the Monday of the frame's first sample (a Wednesday here).
    frame = _frame(WINTER_T0 + pd.Timedelta(days=2, hours=5), DAY, seed=3)
    assert site_context.week_season_of("w1", frame, smap) == site_context.week_season(WINTER_T0, smap)
    assert site_context.week_season_of("w1", frame.iloc[:0], smap) is None
    assert not hasattr(site_context, "_" + site_context.week_season_of.__name__)
