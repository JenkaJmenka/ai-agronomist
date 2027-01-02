"""Tests for the excuse probe of stuck_tolerant and rule EC1 (ADR-101 section 11.15; task T-EX-1).

No tenant data. The detector tests run the registered ``stuck_tolerant`` detector's
public ``detect`` on hand-built frames (5-minute index, a jitter given by a closed
formula, no random generator) with hand-written params, built as
``test_stuck_probe.py`` builds its frames. The report tests use hand-built raw results
and a hand-built cases file. Two tests run the probe through the real upload of
fixture A and assert its shape, never a count of episodes. No test reads a figure of
the real set, a tenant file or ``tests/research/results/``.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.models.site_detection.contracts import Bound, Episode
from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
from tests.research.control_set import excuse_probe as ep
from tests.research.control_set import schema
from tests.research.control_set import stuck_probe as sp

ORIGIN = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)   # a Monday
WEEK = dt.timedelta(days=7)
KEY = "humidity"
OTHER_KEY = "temperature"
LEVEL = 80.0          # the hand-built rest level
OTHER_LEVEL = 60.0
TOLERANCE = 0.05      # stated by the test: far below the jitter's spread (about 1.0)
WIDTH = 0.05
BOUND = Bound(KEY, (KEY,), ())
DAY = 288             # 5-minute samples per day


def params(dwell_values: list[float] | None = None, **extra: Any) -> dict[str, Any]:
    return {"usable": True, "min_hours": 2.0, "tolerance": TOLERANCE, "dwell_width": WIDTH, "min_samples": 13,
            "dwell_values": list(dwell_values or []), **extra}


def jitter(i: int) -> float:
    """A closed formula: two incommensurate sines, far from flat at the test's tolerance."""
    return 70.0 + 0.4 * math.sin(0.9 * i) + 0.25 * math.sin(2.3 * i + 1.0)


def held(i: int, level: float = LEVEL) -> float:
    """A hold with jitter: flat within the tolerance (spread about 0.03), never exactly equal."""
    return level + 0.01 * math.sin(2.3 * i) + 0.005 * math.sin(2.9 * i + 0.5)


def values_with(stretches: list[tuple[dt.datetime, float, float]] = (),
                holds: list[tuple[dt.datetime, float]] = (), *, days: int = 21) -> tuple[pd.DatetimeIndex, np.ndarray]:
    index = pd.date_range(ORIGIN, periods=days * DAY, freq="5min", tz="UTC")
    values = np.array([jitter(i) for i in range(len(index))])
    for start, hours, level in stretches:
        values[(index >= start) & (index <= start + dt.timedelta(hours=hours))] = level
    for start, hours in holds:
        mask = (index >= start) & (index <= start + dt.timedelta(hours=hours))
        values[mask] = [held(i) for i in np.flatnonzero(mask)]
    return index, values


def frame_with(stretches: list[tuple[dt.datetime, float, float]] = (),
               holds: list[tuple[dt.datetime, float]] = (), *, days: int = 21) -> pd.DataFrame:
    """A jittered 5-minute frame with exact flat stretches ``(start, hours, level)`` and jittered holds."""
    index, values = values_with(stretches, holds, days=days)
    return pd.DataFrame({KEY: values}, index=index)


def starts(*weeks: int) -> list[dt.datetime]:
    return [ORIGIN + w * WEEK for w in weeks]


def row(p: dict[str, Any], state: str = "shadow", weeks: tuple[int, ...] = (0, 1)) -> dict[str, Any]:
    return {"state": state, "params": p, "budget": {"week_counts": {s.isoformat(): 0 for s in starts(*weeks)}}}


def case(cid: str = ep.TARGET_ID, start: dt.datetime = ORIGIN + 2 * WEEK + dt.timedelta(days=3, hours=2),
         hours: float = 24.0, channels: tuple[str, ...] = (KEY,), kind: str = "generated",
         episodes: str = "1+") -> dict[str, Any]:
    period = {"start": start.isoformat(), "end": (start + dt.timedelta(hours=hours)).isoformat()}
    return {
        "id": cid, "kind": kind, "type": "stuck_fault", "title": "hand-built",
        "channels": list(channels), "period": dict(period),
        "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                     "count_types": ["*"], "period": dict(period),
                     "tolerance_start_hours": 1, "tolerance_end_hours": 1},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
        "note": "", "chart_panels": None if kind == "generated" else [list(channels)],
        "generated": {"family": "temperature_stuck", "variant": "default", "week": 1, "day": 1}
        if kind == "generated" else None,
    }


def detector() -> Any:
    return sp.stuck_detector()


# Two calibration weeks that rest at LEVEL for 3 h each (a rest lasts 3 h 10 min: the freeze plus one
# jitter sample on each side), and in week 2 a 24 h hold with jitter at LEVEL: longer than any clean rest.
CLEAN = [(ORIGIN + dt.timedelta(days=1, hours=2), 3.0, LEVEL), (ORIGIN + WEEK + dt.timedelta(days=2, hours=2), 3.0, LEVEL)]
HOLD_START = ORIGIN + 2 * WEEK + dt.timedelta(days=3, hours=2)
HOLD = [(HOLD_START, 24.0)]


def a_entry(frame: pd.DataFrame, p: dict[str, Any], *, the_case: dict[str, Any] | None = None,
            state: str = "shadow", stored_rows: dict[str, int] | None = None) -> dict[str, Any]:
    return ep.target_entry(detector(), BOUND, frame, case=the_case or case(), row=row(p, state),
                           quantity="relative_humidity", file_end=frame.index[-1], stored_rows=stored_rows)


# ---------------------------------------------------------------------------
# the param variants
# ---------------------------------------------------------------------------


def full_params() -> dict[str, Any]:
    return params(
        dwell_values=[LEVEL, OTHER_LEVEL], noise_floor=0.04, min_duration_hours=3.0,
        dwell_values_by_season={"season_map": {"1": "winter"}, "seasons": {"winter": {"levels": [LEVEL],
                                                                                     "max_rest_hours": [5.0]}}},
        limit_rest={"level": 100.0, "always": True}, heating_rest={"air": OTHER_KEY, "margin": 0.5},
    )


def test_each_excuse_is_removed_alone_and_kept_alone_and_the_input_is_not_changed() -> None:
    stored = full_params()
    before = copy.deepcopy(stored)
    assert ep.present(stored) == list(ep.EXCUSES)
    others = {"usable", "min_hours", "tolerance", "dwell_width", "min_samples", "noise_floor", "min_duration_hours"}
    for excuse in ep.EXCUSES:
        out = ep.without(stored, excuse)
        assert ep.present(out) == [e for e in ep.EXCUSES if e != excuse], excuse
        kept = ep.only(stored, excuse)
        assert ep.present(kept) == [excuse], excuse
        for variant in (out, kept):
            assert {k: variant[k] for k in others} == {k: stored[k] for k in others}
    # Removing the pooled values empties the list; the other three are popped.
    assert ep.without(stored, "pooled_dwell")["dwell_values"] == []
    for excuse, key in (("season_rest", "dwell_values_by_season"), ("limit_rest", "limit_rest"),
                        ("heating_rest", "heating_rest")):
        assert key not in ep.without(stored, excuse)
        assert ep.without(stored, excuse)["dwell_values"] == [LEVEL, OTHER_LEVEL]
    none = ep.no_excuse(stored)
    assert ep.present(none) == [] and none["dwell_values"] == []
    assert {k: none[k] for k in others} == {k: stored[k] for k in others}      # min_duration_hours too
    bare = ep.no_excuse_no_min(stored)
    assert ep.present(bare) == [] and "min_duration_hours" not in bare
    assert {k: bare[k] for k in others - {"min_duration_hours"}} == {k: stored[k] for k in others - {"min_duration_hours"}}
    assert stored == before                                    # the input is not changed
    ep.only(stored, "limit_rest")["limit_rest"]["level"] = 0.0
    ep.without(stored, "pooled_dwell")["dwell_values_by_season"]["seasons"]["winter"]["levels"].append(1.0)
    assert stored == before                                    # deep copies
    # What is not present: an empty list, a season block without levels, a value that is not a mapping.
    assert ep.present(params(dwell_values=[], limit_rest=None, heating_rest="x",
                             dwell_values_by_season={"season_map": {"1": "w"},
                                                     "seasons": {"w": {"levels": []}}})) == []
    with pytest.raises(KeyError):
        ep.without(stored, "dark_rest")


# ---------------------------------------------------------------------------
# part A on hand-built frames, with the registered detector's public detect
# ---------------------------------------------------------------------------


def test_a_hold_at_a_pooled_value_is_cleared_by_pooled_dwell_alone() -> None:
    frame = frame_with(CLEAN, HOLD)
    p = params(dwell_values=[LEVEL])
    # The hold is longer than any clean rest of the calibration weeks.
    rests = ep.clean_rests(detector(), BOUND, frame, p, starts(0, 1))
    assert all(len(week) == 1 for week in rests)
    assert ep.caps_of([LEVEL], rests, WIDTH)[0] < 24.0
    e = a_entry(frame, p)
    assert e["no_binding"] is False and e["excuses_present"] == ["pooled_dwell"]
    assert e["counts"]["stored"] == 0
    assert e["counts"]["none"] >= 1 and e["counts"]["none_no_min"] >= 1
    assert e["counts"]["only"] == {"pooled_dwell": 0} and e["counts"]["without"]["pooled_dwell"] >= 1
    assert e["clears_alone"] == ["pooled_dwell"] and e["needed"] == ["pooled_dwell"]
    assert e["level_at"] == {"pooled_dwell": True, "season_rest": False, "limit_rest": False}
    assert e["limit_rest_parts"] is None
    assert e["hold_bands"]["minutes_over_360"] >= 1
    assert e["cleared_by"] == "pooled_dwell"


def test_a_hold_that_two_excuses_clear_alone_reads_several_and_names_both() -> None:
    frame = frame_with(CLEAN, HOLD)
    p = params(dwell_values=[LEVEL], limit_rest={"level": LEVEL, "always": True})
    e = a_entry(frame, p)
    assert e["excuses_present"] == ["pooled_dwell", "limit_rest"]
    assert e["counts"]["stored"] == 0 and e["counts"]["none"] >= 1
    assert e["clears_alone"] == ["pooled_dwell", "limit_rest"]
    assert e["needed"] == []            # either one alone still clears the hold
    assert e["level_at"]["pooled_dwell"] is True and e["level_at"]["limit_rest"] is True
    assert e["limit_rest_parts"] == {"always": True, "light": False, "setpoint": False}
    assert e["cleared_by"] == "several"


def test_a_varying_stretch_is_not_flat_and_a_hold_under_the_minimum_duration_is_too_short() -> None:
    varying = a_entry(frame_with(CLEAN), params(dwell_values=[LEVEL]))
    assert varying["counts"]["none_no_min"] == 0 and varying["counts"]["stored"] == 0
    assert varying["cleared_by"] == "not_flat"
    short = frame_with(CLEAN, [(HOLD_START, 3.0)])
    e = a_entry(short, params(dwell_values=[OTHER_LEVEL], min_duration_hours=5.0))
    assert e["counts"]["stored"] == 0 and e["counts"]["none"] == 0
    assert e["counts"]["none_no_min"] >= 1
    assert e["cleared_by"] == "too_short"
    # The same hold without a minimum duration is found by detect: lost_after_detect, or found with a stored row.
    found = a_entry(short, params(dwell_values=[OTHER_LEVEL]))
    assert found["counts"]["stored"] >= 1 and found["cleared_by"] == "lost_after_detect"
    assert a_entry(short, params(), stored_rows={"shadow": 1})["cleared_by"] == "found"
    # A binding that cannot run gets an entry with no count.
    blocked = a_entry(short, params(), state="calibrating")
    assert blocked["cleared_by"] == "no_binding" and blocked["counts"] is None


# ---------------------------------------------------------------------------
# rule EC1
# ---------------------------------------------------------------------------


def test_the_cap_of_a_value_is_the_longest_clean_rest_within_the_width_each_week_by_itself() -> None:
    # Values a binary float holds exactly, so "exactly at the width" is exact.
    width = 0.5
    rests = [
        [(20.0, 3.0), (20.5, 7.0)],             # 20.5 is exactly at the width: counts, and is the longest
        [(20.5 + 2 ** -10, 11.0), (19.75, 5.0)],  # just beyond the width: does not count
        [],
    ]
    assert ep.caps_of([20.0, 30.0], rests, width) == [7.0, None]
    assert ep.caps_of([19.5], rests, width) == [5.0]
    # A rest that crosses a week edge is read per week: each week's frame by itself.
    frame = frame_with([(ORIGIN + WEEK - dt.timedelta(hours=3), 6.0, LEVEL)])
    whole = [e.evidence["duration_hours"] for e in sp._detect(detector(), BOUND, frame, sp.bare_params(params()))]
    assert len(whole) == 1 and whole[0] > 6.0
    per_week = ep.clean_rests(detector(), BOUND, frame, params(dwell_values=[LEVEL]), starts(0, 1))
    assert [len(week) for week in per_week] == [1, 1]
    hours = [h for week in per_week for _, h in week]
    assert all(h < 3.5 for h in hours)
    (cap,) = ep.caps_of([LEVEL], per_week, WIDTH)
    assert cap == max(hours)
    assert cap < whole[0] / 2 + 0.5


def test_a_pooled_value_without_a_clean_rest_is_not_built() -> None:
    frame = frame_with(CLEAN)
    p = params(dwell_values=[LEVEL, OTHER_LEVEL])
    out = ep.build_cap(detector(), BOUND, frame, p, starts(0, 1))
    assert out["built"] is False and out["reason"] == ep.NOT_REPRODUCED
    assert out["values_without_rest"] == 1
    assert out["caps"][0] is not None and out["caps"][1] is None
    assert out["capped"] is None
    with pytest.raises(ValueError) as exc:
        ep.capped_params(p, [3.0, None])
    assert exc.value.args[0] == ep.NOT_REPRODUCED
    with pytest.raises(ValueError) as exc:
        ep.capped_params(params(), [])
    assert exc.value.args[0] == ep.NO_POOLED
    none = ep.build_cap(detector(), BOUND, frame, params(), starts(0, 1))
    assert none["built"] is False and none["reason"] == ep.NO_POOLED and none["rests"] is None


class StandIn:
    """The registered detector, but one answer differs when the params carry a season block."""

    def __init__(self) -> None:
        self.inner = detector()

    def detect(self, bound: Bound, frame: pd.DataFrame, p: dict[str, Any]) -> list[Any]:
        found = list(self.inner.detect(bound, frame, p))
        return found[:-1] if ep.SEASON_BLOCK in p else found


def test_caps_that_never_bind_give_the_stored_episodes_and_a_difference_is_not_built() -> None:
    # A freeze at another level: the stored params find it; the pooled value rests in the clean weeks.
    frame = frame_with([*CLEAN, (ORIGIN + 2 * WEEK + dt.timedelta(days=1, hours=5), 4.0, OTHER_LEVEL)])
    p = params(dwell_values=[LEVEL])
    stored = [(e.onset, e.end, e.ongoing) for e in sp._detect(detector(), BOUND, frame, p)]
    assert stored, "the stored params must find the freeze at the other level"
    never = ep.capped_params(p, [math.inf])
    assert [(e.onset, e.end, e.ongoing) for e in sp._detect(detector(), BOUND, frame, never)] == stored
    out = ep.build_cap(detector(), BOUND, frame, p, starts(0, 1))
    assert out["built"] is True and out["reason"] is None
    assert out["capped"]["dwell_values"] == []
    differs = ep.build_cap(StandIn(), BOUND, frame, p, starts(0, 1))
    assert differs["built"] is False and differs["reason"] == ep.TRANSPORT


def test_a_rest_as_long_as_the_cap_stays_cleared_and_a_longer_one_is_an_episode() -> None:
    rest_start = ORIGIN + dt.timedelta(days=1, hours=2)
    index, values = values_with([(rest_start, 3.0, LEVEL)])
    # Week 2 repeats the clean rest of week 0 sample for sample (3 h of jitter on each side too).
    first = int(np.flatnonzero(index >= rest_start - dt.timedelta(hours=3))[0])
    last = int(np.flatnonzero(index <= rest_start + dt.timedelta(hours=6))[-1])
    copy_values = values.copy()
    copy_values[first + 14 * DAY:last + 1 + 14 * DAY] = values[first:last + 1]
    same = pd.DataFrame({KEY: copy_values}, index=index)
    p = params(dwell_values=[LEVEL])
    built = ep.build_cap(detector(), BOUND, same, p, starts(0, 1))
    assert built["built"] is True
    assert sp._detect(detector(), BOUND, same, built["capped"]) == []
    assert sp._detect(detector(), BOUND, same, sp.bare_params(p)), "bare params see both rests"
    # The same stretch made longer: past the cap it is an episode; the stored params clear it.
    longer_start = rest_start + 2 * WEEK
    longer = frame_with([(rest_start, 3.0, LEVEL), (longer_start, 5.0, LEVEL)])
    capped = ep.build_cap(detector(), BOUND, longer, p, starts(0, 1))
    assert capped["built"] is True and capped["caps"] == built["caps"]
    found = sp._detect(detector(), BOUND, longer, capped["capped"])
    assert len(found) == 1
    assert longer_start <= found[0].end and found[0].onset <= longer_start + dt.timedelta(hours=5)
    assert sp._detect(detector(), BOUND, longer, p) == []


def test_a_stored_season_block_keeps_its_levels_and_gains_the_pooled_ones_and_a_season_without_caps_is_not_built() -> None:
    smap = {str(m): ("cold" if m <= 6 else "warm") for m in range(1, 13)}
    smap["12"] = "dark"                                  # a season name without a stored entry
    stored = params(dwell_values=[LEVEL, OTHER_LEVEL], dwell_values_by_season={
        "season_map": smap,
        "seasons": {"cold": {"levels": [50.0], "max_rest_hours": [5.0], "weeks": 3},
                    "warm": {"levels": [], "max_rest_hours": [], "weeks": 1},
                    "spare": {"levels": [40.0], "max_rest_hours": [2.0]}},
    })
    before = copy.deepcopy(stored)
    out = ep.capped_params(stored, [3.0, 4.5])
    assert stored == before
    assert out["dwell_values"] == []
    block = out["dwell_values_by_season"]
    assert block["season_map"] == smap
    assert block["seasons"]["cold"] == {"levels": [50.0, LEVEL, OTHER_LEVEL], "max_rest_hours": [5.0, 3.0, 4.5],
                                        "weeks": 3}
    assert block["seasons"]["warm"] == {"levels": [LEVEL, OTHER_LEVEL], "max_rest_hours": [3.0, 4.5], "weeks": 1}
    assert block["seasons"]["dark"] == {"levels": [LEVEL, OTHER_LEVEL], "max_rest_hours": [3.0, 4.5]}
    assert block["seasons"]["spare"] == {"levels": [40.0], "max_rest_hours": [2.0]}   # not in the map: kept
    # Without a stored block: one season for the twelve months.
    plain = ep.capped_params(params(dwell_values=[LEVEL]), [3.0])
    assert plain["dwell_values_by_season"] == {
        "season_map": {str(m): ep.ONE_SEASON for m in range(1, 13)},
        "seasons": {ep.ONE_SEASON: {"levels": [LEVEL], "max_rest_hours": [3.0]}},
    }
    # A stored season with levels and no valid cap list: not built.
    for bad in ([], [float("nan")], [-1.0], [1.0, 2.0], None, [True]):
        uncapped = copy.deepcopy(stored)
        entry = uncapped["dwell_values_by_season"]["seasons"]["cold"]
        if bad is None:
            entry.pop("max_rest_hours")
        else:
            entry["max_rest_hours"] = bad
        with pytest.raises(ValueError) as exc:
            ep.capped_params(uncapped, [3.0, 4.5])
        assert exc.value.args[0] == ep.SEASON_UNCAPPED, bad


def test_the_fold_cap_comes_from_the_other_weeks_only() -> None:
    frame = frame_with([*CLEAN, (ORIGIN + 2 * WEEK + dt.timedelta(days=4, hours=2), 6.0, LEVEL)])
    p = params(dwell_values=[LEVEL])
    weeks = starts(0, 1, 2)
    built = ep.build_cap(detector(), BOUND, frame, p, weeks)
    assert built["built"] is True
    folds = ep.fold_counts(detector(), BOUND, frame, p, weeks, built["rests"])
    assert [f["stored"] for f in folds] == [0, 0, 0]
    assert folds[2]["fold"] > folds[2]["stored"]          # its rest is longer than every other week's
    assert folds[0]["fold"] == 0 and folds[1]["fold"] == 0
    raw = ep.analyse_binding(detector(), BOUND, frame, row=row(p, weeks=(0, 1, 2)), quantity="relative_humidity",
                             stored_rows=0, file_start=frame.index[0], file_end=frame.index[-1])
    assert raw["clean_weeks"] == [{"week": 0, "stored": 0, "fold": 0}, {"week": 1, "stored": 0, "fold": 0},
                                  {"week": 2, "stored": 0, "fold": folds[2]["fold"]}]
    assert raw["weeks"] == [0, 1, 2] and raw["built"] is True


# ---------------------------------------------------------------------------
# episodes by overlap, and the arms
# ---------------------------------------------------------------------------


def ep_at(onset_h: float, end_h: float | None, ongoing: bool = False) -> Episode:
    onset = pd.Timestamp(ORIGIN + dt.timedelta(hours=onset_h))
    end = None if end_h is None else pd.Timestamp(ORIGIN + dt.timedelta(hours=end_h))
    return Episode(channel=KEY, channels=(KEY,), onset=onset, detected=onset, end=end, ongoing=ongoing)


def test_new_grown_and_joined_are_by_overlap_with_the_stored_params_episodes() -> None:
    file_end = ORIGIN + dt.timedelta(hours=100)
    stored = [ep_at(10, 12), ep_at(20, 22), ep_at(30, 32), ep_at(40, 42), ep_at(50, 52), ep_at(60, 62),
              ep_at(90, 95)]
    capped = [
        ep_at(0, 2),               # new
        ep_at(10, 12),             # the same episode: none of the three
        ep_at(19, 22),             # grown (another onset)
        ep_at(29, 45),             # joined (two stored episodes)
        ep_at(60, 62, True),       # grown: the same span, but ongoing (ends at the file end: overlaps 90..95 too)
        ep_at(70, 72),             # new
    ]
    out = ep.classify_episodes(stored, capped, file_end)
    assert [(e.onset, e.end) for e in out["new"]] == [(capped[0].onset, capped[0].end), (capped[5].onset, capped[5].end)]
    assert out["grown"] == [capped[2]]
    assert out["joined"] == [capped[3], capped[4]]
    assert out["stored_not_covered"] == [stored[4]]
    # An episode that touches a stored one at a single instant overlaps it (closed spans).
    touch = ep.classify_episodes([ep_at(10, 12)], [ep_at(12, 14)], file_end)
    assert touch["new"] == [] and len(touch["grown"]) == 1 and touch["stored_not_covered"] == []


def norm(channel: str, start_h: float, end_h: float, *, sources: tuple[str, ...] = ("stuck_tolerant",),
         table: str = "site_detector_episodes", mode: str | None = "shadow") -> dict[str, Any]:
    return {"channels": [channel], "start": (ORIGIN + dt.timedelta(hours=start_h)).isoformat(),
            "end": (ORIGIN + dt.timedelta(hours=end_h)).isoformat(), "sources": list(sources), "table": table,
            "mode": mode, "ongoing": False}


def test_an_arm_replaces_the_stuck_tolerant_site_rows_of_its_bindings_and_no_other_episode() -> None:
    dropped = norm(KEY, 1, 2)
    anomaly = norm(KEY, 3, 4, table="anomaly_episodes", mode=None)
    other_kind = norm(KEY, 5, 6, sources=("pinned_at_limit",))
    not_usable = norm(OTHER_KEY, 7, 8)
    joined = {**norm(KEY, 9, 10), "channels": [KEY, OTHER_KEY]}
    stored = [dropped, anomaly, other_kind, not_usable, joined]
    added = [norm(KEY, 11, 12), norm(KEY, 13, 14)]
    out = ep.replace_episodes(stored, {KEY: added})
    assert out == [anomaly, other_kind, not_usable, joined, *added]
    assert stored == [dropped, anomaly, other_kind, not_usable, joined]       # the input is not changed
    # A usable binding whose detect finds nothing still drops its stored rows.
    assert ep.replace_episodes(stored, {KEY: []}) == [anomaly, other_kind, not_usable, joined]
    # Through an arm: only the bindings that are usable.
    upload = {"episodes": stored, "probe": {"bindings": [
        {"channel": KEY, "usable": True, "built": False, "quantity": "q", "episodes_stored": added,
         "episodes_capped": None},
        {"channel": OTHER_KEY, "usable": False, "built": None, "quantity": "q", "episodes_stored": [],
         "episodes_capped": None},
    ]}}
    assert ep.arm_episodes(upload, "detect_stored", ["q"]) == out
    assert ep.arm_episodes(upload, "stored", ["q"]) == stored
    with pytest.raises(KeyError):
        ep.arm_episodes(upload, "today", ["q"])


def test_the_quantity_scope_caps_only_bindings_of_the_target_quantity() -> None:
    h_stored, h_capped = [norm(KEY, 1, 2)], [norm(KEY, 1, 9)]
    t_stored, t_capped = [norm(OTHER_KEY, 1, 2)], [norm(OTHER_KEY, 1, 9)]
    c_stored = [norm("co2", 1, 2)]
    upload = {"episodes": [*h_stored, *t_stored, *c_stored], "probe": {"bindings": [
        {"channel": KEY, "usable": True, "built": True, "quantity": "relative_humidity",
         "episodes_stored": h_stored, "episodes_capped": h_capped},
        {"channel": OTHER_KEY, "usable": True, "built": True, "quantity": "air_temperature",
         "episodes_stored": t_stored, "episodes_capped": t_capped},
        {"channel": "co2", "usable": True, "built": False, "quantity": "relative_humidity",
         "episodes_stored": c_stored, "episodes_capped": None},
    ]}}
    scope = ["relative_humidity"]
    assert sorted(map(json.dumps, ep.arm_episodes(upload, "cap_quantity", scope))) == sorted(
        map(json.dumps, [*h_capped, *t_stored, *c_stored]))
    assert sorted(map(json.dumps, ep.arm_episodes(upload, "cap_all", scope))) == sorted(
        map(json.dumps, [*h_capped, *t_capped, *c_stored]))
    assert sorted(map(json.dumps, ep.arm_episodes(upload, "detect_stored", scope))) == sorted(
        map(json.dumps, [*h_stored, *t_stored, *c_stored]))
    assert sorted(map(json.dumps, ep.arm_episodes(upload, "cap_quantity", []))) == sorted(
        map(json.dumps, [*h_stored, *t_stored, *c_stored]))


def case_entry(cid: str, expected: str, result_ds: str, stuck: dict[str, int]) -> dict[str, Any]:
    return {"id": cid, "expected": expected,
            "result": {"stored": "pass", "detect_stored": result_ds, "cap_quantity": "pass", "cap_all": "pass"},
            "stuck": {"stored": 0, **stuck}}


def test_rows_lost_and_silent_gain_are_read_against_detect_stored() -> None:
    cases = [
        case_entry("A1", "1+", "pass", {"detect_stored": 1, "cap_quantity": 0, "cap_all": 1}),   # lost in cap_quantity
        case_entry("A2", "1", "pass", {"detect_stored": 2, "cap_quantity": 0, "cap_all": 0}),    # lost in both
        case_entry("A3", "1+", "fail", {"detect_stored": 1, "cap_quantity": 0, "cap_all": 0}),   # not passing there
        case_entry("A4", "0", "pass", {"detect_stored": 1, "cap_quantity": 0, "cap_all": 0}),    # silent: no row lost
        case_entry("A5", "1+", "pass", {"detect_stored": 0, "cap_quantity": 0, "cap_all": 0}),   # no row there
        case_entry("S1", "0", "pass", {"detect_stored": 0, "cap_quantity": 1, "cap_all": 2}),    # gain in both
        case_entry("S2", "0", "fail", {"detect_stored": 0, "cap_quantity": 0, "cap_all": 1}),    # gain in cap_all
        case_entry("S3", "0", "fail", {"detect_stored": 1, "cap_quantity": 3, "cap_all": 3}),    # a row already
        case_entry("S4", "1+", "pass", {"detect_stored": 0, "cap_quantity": 1, "cap_all": 1}),   # not silent
    ]
    assert ep.rows_lost_of(cases, "cap_quantity") == ["A1", "A2"]
    assert ep.rows_lost_of(cases, "cap_all") == ["A2"]
    assert ep.silent_gain_of(cases, "cap_quantity") == ["S1"]
    assert ep.silent_gain_of(cases, "cap_all") == ["S1", "S2"]


# ---------------------------------------------------------------------------
# the words, in order
# ---------------------------------------------------------------------------


def test_each_cleared_by_word_is_reached_in_order() -> None:
    # Start where every condition holds, then undo one at a time: each step reads the next word.
    entry: dict[str, Any] = {
        "no_binding": True, "stored_rows": {"alert": 1, "shadow": 0},
        "counts": {"stored": 1, "none": 0, "none_no_min": 0}, "clears_alone": ["pooled_dwell", "limit_rest"],
    }
    seen = [ep.cleared_by(entry)]
    entry["no_binding"] = False
    seen.append(ep.cleared_by(entry))
    entry["stored_rows"] = {"alert": 0, "shadow": 0}
    seen.append(ep.cleared_by(entry))
    entry["counts"]["stored"] = 0
    seen.append(ep.cleared_by(entry))
    entry["counts"]["none_no_min"] = 1
    entry["clears_alone"] = ["pooled_dwell"]
    seen.append(ep.cleared_by(entry))
    entry["counts"]["none"] = 1
    for excuse in ep.EXCUSES:
        entry["clears_alone"] = [excuse]
        seen.append(ep.cleared_by(entry))
    entry["clears_alone"] = ["season_rest", "heating_rest"]
    seen.append(ep.cleared_by(entry))
    entry["clears_alone"] = []
    seen.append(ep.cleared_by(entry))
    assert tuple(seen) == ep.CLEARED_WORDS
    assert len(set(seen)) == 11


def verdict_report() -> dict[str, Any]:
    """An input where every condition of every verdict word holds."""
    return {
        "cases": [{"id": ep.TARGET_ID, "result": {"stored": "error"}}],
        "target_bindings": [{"cleared_by": "no_binding", "clears_alone": None, "cap_built": None}],
        "scores": {"detect_stored": {"differs": ["R01"]},
                   "cap_quantity": {"gained": [], "lost": ["R02"]},
                   "cap_all": {"gained": [], "lost": ["R02"]}},
        "rows_lost": {"cap_quantity": ["R03"], "cap_all": ["R03"]},
        "silent_gain": {"cap_quantity": ["R04"], "cap_all": ["R04"]},
    }


def test_each_verdict_word_is_reached_in_order() -> None:
    r = verdict_report()
    seen = [ep.verdict_of(r, probes_complete=False)]
    assert ep.verdict_of(r) == "not_run"                       # G09 scores error
    r["cases"][0]["result"]["stored"] = "pass"
    seen.append(ep.verdict_of(r))
    r["target_bindings"] = [{"cleared_by": "not_flat", "clears_alone": [], "cap_built": False}]
    seen.append(ep.verdict_of(r))
    r["scores"]["detect_stored"]["differs"] = []
    seen.append(ep.verdict_of(r))
    r["cases"][0]["result"]["stored"] = "fail"
    seen.append(ep.verdict_of(r))
    r["target_bindings"] = [{"cleared_by": "limit_rest", "clears_alone": ["limit_rest"], "cap_built": False}]
    seen.append(ep.verdict_of(r))
    r["target_bindings"] = [{"cleared_by": "pooled_dwell", "clears_alone": ["pooled_dwell"], "cap_built": False}]
    seen.append(ep.verdict_of(r))
    r["target_bindings"][0]["cap_built"] = True
    seen.append(ep.verdict_of(r))
    r["scores"]["cap_quantity"]["gained"] = [ep.TARGET_ID]
    seen.append(ep.verdict_of(r))
    r["scores"]["cap_quantity"]["lost"] = []
    seen.append(ep.verdict_of(r))
    r["rows_lost"]["cap_quantity"] = []
    seen.append(ep.verdict_of(r))
    r["silent_gain"]["cap_quantity"] = []
    seen.append(ep.verdict_of(r))
    # go_quantity by each of its three parts, then go.
    for key in ("lost", "rows_lost", "silent_gain"):
        assert ep.verdict_of(r) == "go_quantity", key
        if key == "lost":
            r["scores"]["cap_all"]["lost"] = []
        else:
            r[key]["cap_all"] = []
    seen.append(ep.verdict_of(r))
    assert tuple(seen) == ep.VERDICTS
    # joint keeps the pooled values in play; a binding without a cap reads not_built.
    joint = verdict_report()
    joint["cases"][0]["result"]["stored"] = "fail"
    joint["scores"]["detect_stored"]["differs"] = []
    joint["target_bindings"] = [{"cleared_by": "joint", "clears_alone": [], "cap_built": False},
                                {"cleared_by": "no_binding", "clears_alone": None, "cap_built": None}]
    assert ep.verdict_of(joint) == "not_built"
    assert ep.verdict_of({**joint, "target_bindings": []}) == "no_binding"


# ---------------------------------------------------------------------------
# the report, on a hand-built raw result
# ---------------------------------------------------------------------------


@pytest.fixture()
def cases_file(tmp_path: Path) -> Path:
    doc = {"set_version": 5, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"},
           "cases": [case("R01", start=ORIGIN + dt.timedelta(days=1, hours=2), hours=3.0, kind="real"),
                     case("R02", start=ORIGIN + dt.timedelta(days=5), hours=3.0, kind="real", episodes="0"),
                     case(ep.TARGET_ID, start=ORIGIN + 2 * WEEK + dt.timedelta(days=4, hours=2), hours=6.0)]}
    schema.validate_cases(doc, schema.load_types(schema.TYPES_PATH))
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "types.json").write_text(schema.TYPES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def hand_raw(cases_path: Path) -> dict[str, Any]:
    """A raw result built by the probe's own functions on a hand-built frame (both uploads the same frame)."""
    frame = frame_with([*CLEAN, (ORIGIN + 2 * WEEK + dt.timedelta(days=4, hours=2), 6.0, LEVEL)])
    p = params(dwell_values=[LEVEL])
    the_row = row(p, weeks=(0, 1))          # week 2 is not a calibration week: its rest is past the cap
    doc = schema.load_cases(cases_path)
    upload: dict[str, Any] = {}
    for kind in ("real", "generated"):
        probe = ep.analyse_upload(detector(), [BOUND], {KEY: the_row}, [], {KEY: "relative_humidity"}, frame,
                                  [c for c in doc["cases"] if c["kind"] == kind] if kind == "real" else doc["cases"],
                                  frame.index[0], frame.index[-1])
        upload[kind] = {"episodes": [norm(KEY, 1, 2, table="anomaly_episodes", mode=None)],
                        "file_start": frame.index[0].isoformat(), "file_end": frame.index[-1].isoformat(),
                        "probe": probe}
    return {"uploads": upload, "channel_keys": [KEY],
            "injection": {ep.TARGET_ID: {"samples": 10, "clipped": 0, "weakened": False, "not_injected": False}}}


def _floats(value: Any) -> list[Any]:
    if isinstance(value, float):
        return [value]
    if isinstance(value, dict):
        return [f for v in value.values() for f in _floats(v)]
    if isinstance(value, list):
        return [f for v in value for f in _floats(v)]
    return []


def test_report_is_counts_only(cases_file: Path) -> None:
    raw = hand_raw(cases_file)
    binding = raw["uploads"]["generated"]["probe"]["bindings"][0]
    assert binding["built"] is True and binding["caps"] and isinstance(binding["caps"][0], float)   # hours in raw
    target = raw["uploads"]["generated"]["probe"]["target"]
    assert target and isinstance(target[0]["case_level"], float)                                  # a level in raw
    report = ep.build_report(cases_file, raw)
    ep.check_counts_only(report)
    assert _floats(report) == []
    text = json.dumps(report)
    for word in ("case_level", "\"caps\"", "tolerance\"", "dwell_width", "2026-", "new_hours", "episodes_"):
        assert word not in text, word
    assert report["rule"] == "EC1" and report["target"] == ep.TARGET_ID and report["verdict"] in ep.VERDICTS
    assert report["quantities"] == ["relative_humidity"]
    (tb,) = report["target_bindings"]
    assert tb["cap_built"] is True and tb["cleared_by"] in ep.CLEARED_WORDS
    (gb,) = report["bindings"]["generated"]
    assert gb["built"] is True and gb["in_quantity_scope"] is True and gb["cap_bands"] is not None
    assert [w["week"] for w in gb["clean_weeks"]] == [0, 1]
    assert [c["id"] for c in report["cases"]] == ["R01", "R02", ep.TARGET_ID]
    assert set(report["cases"][0]["result"]) == set(ep.ARMS)
    # The hand-built week-2 rest is past the cap: in the arm with the cap, G09 gains a stuck_tolerant match.
    g09 = report["cases"][2]
    assert g09["stuck"]["detect_stored"] == 0 and g09["stuck"]["cap_all"] >= 1
    assert g09["stuck_by_channel"]["cap_all"] == {KEY: g09["stuck"]["cap_all"]}
    assert report["scores"]["cap_all"]["gained"] == [ep.TARGET_ID]
    lines = ep.render_text(report)
    assert lines[0].startswith(f"excuse probe: verdict={report['verdict']} rule=EC1 target=G09")
    assert sum(ln.startswith("target ") for ln in lines) == 1
    assert sum(ln.startswith("binding ") for ln in lines) == 2
    assert sum(ln.startswith("clean_week ") for ln in lines) == 4
    assert sum(ln.startswith("case ") for ln in lines) == 3
    for leak in (("cap", binding["caps"][0]), ("level", target[0]["case_level"]),
                 ("start", "2026-03-02T10:00:00+00:00")):
        bad = copy.deepcopy(report)
        bad["bindings"]["generated"][0][leak[0]] = leak[1]
        with pytest.raises(ValueError):
            ep.check_counts_only(bad)
    # A missing probe result reads not_run.
    gone = copy.deepcopy(raw)
    gone["uploads"]["real"]["probe"] = None
    assert ep.build_report(cases_file, gone)["verdict"] == "not_run"


# ---------------------------------------------------------------------------
# the command line, and through the real upload of fixture A
# ---------------------------------------------------------------------------


def test_without_the_tenant_file_the_command_is_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("no upload may run")

    monkeypatch.setattr(ep, "measure", never)
    monkeypatch.delenv(ep.run.TENANT_ENV, raising=False)
    monkeypatch.delenv(ep.run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert ep.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(ep.run.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert ep.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(ep.run.TENANT_ENV, str(FIXTURE_A))
    monkeypatch.setenv(ep.run.FORCE_OFF_ENV, "1")
    assert ep.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.delenv(ep.run.FORCE_OFF_ENV)
    assert ep.main(["--out-dir", str(Path(__file__).parent / "never_out")]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists() and not (Path(__file__).parent / "never_out").exists()


def fixture_case() -> dict[str, Any]:
    return case(ep.TARGET_ID, start=dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc), hours=24.0)


def test_probe_through_the_upload_returns_a_raw_result() -> None:
    from tests.research.control_set import episodes

    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=ep.make_probe([fixture_case()]))
    raw = result["probe"]
    assert isinstance(raw["bindings"], list) and isinstance(raw["target"], list)
    for b in raw["bindings"]:
        assert isinstance(b["channel"], str) and isinstance(b["usable"], bool)
        assert b["built"] in (None, True, False)
    for t in raw["target"]:
        assert t["channel"] == KEY and t["cleared_by"] in ep.CLEARED_WORDS
    assert "probe" not in result["meta"]


def test_the_command_on_fixture_a_writes_a_counts_only_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    """The whole command, one process, on fixture A (not a tenant file) and a hand-built real case: shape only."""
    doc = {"set_version": 5, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"},
           "cases": [case("R01", start=dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc), hours=24.0, kind="real")]}
    schema.validate_cases(doc, schema.load_types(schema.TYPES_PATH))
    cases_path = tmp_path / "cases" / "cases.json"
    cases_path.parent.mkdir()
    cases_path.write_text(json.dumps(doc), encoding="utf-8")
    (cases_path.parent / "types.json").write_text(schema.TYPES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv(ep.run.TENANT_ENV, str(FIXTURE_A))
    monkeypatch.delenv(ep.run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert ep.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("excuse probe: verdict=") and " rule=EC1 target=G09 " in lines[0]
    report = json.loads((out / ep.REPORT_FILE).read_text(encoding="utf-8"))
    ep.check_counts_only(report)
    assert report["verdict"] in ep.VERDICTS and set(report["bindings"]) == {"real", "generated"}
    assert [c["id"] for c in report["cases"]] == ["R01"]
    assert sum(ln.startswith("case R01:") for ln in lines) == 1
    raw = json.loads((out / ep.WORK_DIR_NAME / "raw.json").read_text(encoding="utf-8"))
    assert set(raw["uploads"]) == {"real", "generated"}
