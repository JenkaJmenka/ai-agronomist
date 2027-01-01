"""Tests of the rule RN1 probe (ADR-101 sections 11.13.3 to 11.13.5; T-RN-1).

No tenant file. Every frame lies on a 5-minute index from a Monday and is built by a closed
formula, no random generator: the pair residual ``1.0 + 0.3 sin(2 pi h / 24) + 0.02 ((day % 5)
- 2)`` (h the UTC hour of day) plus the steps a test names; regime readings (sun, humidity) are
written per test from the hour, the day and the week. The product's own ``AirCanopyPairCheck``
is the reference of the hour arm; the probe's other functions are fed hand-built inputs. Case
ids are the test's own (``R9x``); no test asserts a score, a verdict, a label count or any
count for a case of the real set, or a figure of a tenant file or of ``tests/research/results/``.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.config import (
    RESIDUAL_RULE_MAD_TO_SIGMA,
    RESIDUAL_RULE_SCALE_FLOOR_FRACTION,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
)
from src.models.site_detection import residual_rule
from src.models.site_detection.contracts import Bound, ChannelBinding
from src.models.site_detection.pair_checks import AirCanopyPairCheck
from src.models.site_detection.residual_rule import hour_scale, standardise
from tests.research.control_set import merge_probe, schema, score, stuck_probe
from tests.research.control_set import regime_probe as rp

AIR, CANOPY = "temperature", "measured_plant_temp"
LIGHT, RH = "light", "humidity"
BOUND = Bound(f"{AIR}|{CANOPY}", (AIR, CANOPY))
START = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)      # a Monday: week 0 of every frame starts here
H = pd.Timedelta(hours=1)
REGIME = {"sun": LIGHT, "humidity": RH, "outdoor": None, "screen": None, "vent": None, "heating": None, "wind": None}


def T(day: int, hour: int = 0, minute: int = 0) -> pd.Timestamp:
    return pd.Timestamp(START + dt.timedelta(days=day, hours=hour, minutes=minute))


def index(days: int) -> pd.DatetimeIndex:
    return pd.date_range(START, periods=days * 288, freq="5min", tz="UTC")


def days_of(idx: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))


def base_residual(idx: pd.DatetimeIndex) -> np.ndarray:
    hod = idx.hour + idx.minute / 60.0
    return 1.0 + 0.3 * np.sin(2 * np.pi * hod / 24.0) + 0.02 * ((days_of(idx) % 5) - 2)


def level(idx: pd.DatetimeIndex, lo: pd.Timestamp, hi: pd.Timestamp, height: float) -> np.ndarray:
    return np.where((idx >= lo) & (idx < hi), height, 0.0)


def pair_frame(idx: pd.DatetimeIndex, residual: np.ndarray) -> pd.DataFrame:
    hod = idx.hour + idx.minute / 60.0
    air = 20.0 + 2.0 * np.sin(2 * np.pi * hod / 24.0)
    return pd.DataFrame({AIR: air, CANOPY: air + residual}, index=idx)


def starts(n: int) -> list[dt.datetime]:
    return [START + dt.timedelta(days=7 * w) for w in range(n)]


def clean_of(frame: pd.DataFrame, n: int) -> dict[pd.Timestamp, pd.DataFrame]:
    return {pd.Timestamp(s): stuck_probe.week_frame(frame, s) for s in starts(n)}


def spans(arm: dict[str, Any]) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    return [(e["start"], e["end"]) for e in arm["episodes"]]


def overlaps(span: tuple[Any, Any], lo: Any, hi: Any) -> bool:
    return span[0] <= hi and lo <= span[1]


def sun_gap_frame() -> pd.DataFrame:
    """Six weeks: weeks 0-4 hold one bright day a week (day % 7 == 2), days 35-39 are bright, 40-41 dull.

    Sun 800 on a bright day's daytime (06:00-18:00 UTC), 200 on a dull day's, 0 at night; the pair's gap is 1.0
    larger on a bright day's daytime (a gap the sun explains); a +3 canopy offset on dull day 40, 08:00-14:00.
    Humidity alternates 80 / 90 by day.
    """
    idx = index(42)
    day = days_of(idx)
    daytime = (idx.hour >= 6) & (idx.hour < 18)
    bright = np.where(day < 35, day % 7 == 2, day < 40)
    r = base_residual(idx) + np.where(daytime & bright, 1.0, 0.0) + level(idx, T(40, 8), T(40, 14), 3.0)
    frame = pair_frame(idx, r)
    frame[LIGHT] = np.where(daytime, np.where(bright, 800.0, 200.0), 0.0)
    frame[RH] = 80.0 + 10.0 * (day % 2)
    return frame


def regime_data(frame: pd.DataFrame) -> pd.DataFrame:
    """The probe's arm frame of a pair frame: ``r`` and the words ``sun`` and ``humidity``."""
    r = AirCanopyPairCheck().residual(BOUND, frame)
    return pd.DataFrame({"r": r, "sun": frame[LIGHT].to_numpy(), "humidity": frame[RH].to_numpy()}, index=r.index)


def site_row(lo, hi, *, k=2.0, window=60.0, detector="pair_air_canopy", key=BOUND.binding_key,
             channels=(AIR, CANOPY), ongoing=False) -> dict[str, Any]:
    return {"detector_id": detector, "binding_key": key, "channel": channels[0], "channels": list(channels),
            "mode": "shadow", "onset_ts": pd.Timestamp(lo).to_pydatetime(), "detected_ts": pd.Timestamp(lo).to_pydatetime(),
            "end_ts": None if ongoing else pd.Timestamp(hi).to_pydatetime(), "is_ongoing": ongoing,
            "evidence": {"k": k, "window_minutes": window}}


def stored(lo, hi, *, channels=(AIR, CANOPY), source="pair_air_canopy") -> dict[str, Any]:
    return {"channels": list(channels), "start": pd.Timestamp(lo).isoformat(), "end": pd.Timestamp(hi).isoformat(),
            "sources": [source], "table": "site_detector_episodes", "mode": "shadow", "ongoing": False}


def case(cid: str, lo, hi, *, episodes: str = "1", channels=(AIR, CANOPY), silent=(), kind: str = "real",
         tol=(2, 2)) -> dict[str, Any]:
    return {"id": cid, "kind": kind, "type": "pair_air_canopy",
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": list(silent),
                         "count_types": ["pair_air_canopy"],
                         "period": {"start": pd.Timestamp(lo).isoformat(), "end": pd.Timestamp(hi).isoformat()},
                         "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]}}


def ep(lo, hi, verdict=None, *, ongoing=False) -> dict[str, Any]:
    return {"start": pd.Timestamp(lo), "detected": pd.Timestamp(lo), "end": pd.Timestamp(hi), "ongoing": ongoing,
            "verdict": verdict, "rule": None}


def hand_arm(episodes, *, k=2.0, window=60.0, splits=(3, 5), folds=()) -> dict[str, Any]:
    return {"usable": True, "window": window, "k": k, "cells": None, "splits_made": splits[0],
            "splits_possible": splits[1], "episodes": list(episodes), "labels_complete": True, "folds": list(folds)}


FILE_END = T(27, 23, 55)


def hand_raw(arms: dict[str, Any], stored_eps=(), *, end=FILE_END) -> dict[str, Any]:
    raw = rp.raw_base(channels=[AIR, CANOPY], bindings=1, file_start=T(0), file_end=end, stored=stored_eps,
                      regime=REGIME)
    raw.update(no_binding=False, hour_reproduces=True, arms=arms, calibration_weeks=[0],
               variables={w: {"channel": REGIME[w], "held": REGIME[w] is not None} for w in rp.WORDS})
    return raw


def report(raw, cases, **kw) -> dict[str, Any]:
    return rp.build_report(raw, cases, schema.load_types(), set_version=0, cases_sha256="test", commit="test", **kw)


# ---------------------------------------------------------------------------
# the hour arm is the product's rule
# ---------------------------------------------------------------------------


def test_the_hour_arm_is_the_products_rule() -> None:
    idx = index(49)
    day = days_of(idx)
    r = base_residual(idx)
    # two bumps a week in the clean weeks push k off the bottom of the grid; two offsets after them, four days apart
    r = r + np.where((day < 35) & (day % 7 == 1) & (idx.hour >= 10) & (idx.hour < 13), 0.3, 0.0)
    r = r + np.where((day < 35) & (day % 7 == 3) & (idx.hour >= 10) & (idx.hour < 13), 0.6, 0.0)
    r = r + level(idx, T(37, 8), T(37, 14), 3.0) + level(idx, T(41, 2), T(41, 9), -3.0)
    frame = pair_frame(idx, r)
    weeks = {s: stuck_probe.week_frame(frame, s) for s in starts(5)}

    product = AirCanopyPairCheck()
    params = product.calibrate(BOUND, weeks)
    found = product.detect(BOUND, frame, params)
    assert params["usable"] is True and len(found) >= 2
    assert params["k"] > min(residual_rule.RESIDUAL_RULE_K_GRID)          # the bumps moved k off the grid's bottom

    residual = product.residual(BOUND, frame)
    arm = rp.run_arm(pd.DataFrame({"r": residual}), starts(5), variables=())
    assert arm["usable"] is True
    assert (arm["window"], arm["k"]) == (params["window_minutes"], params["k"])
    assert [(e["start"], e["end"], e["ongoing"]) for e in arm["episodes"]] == [
        (e.onset, e.end if e.end is not None else residual.index[-1], e.ongoing) for e in found]
    assert any(overlaps(s, T(37, 8), T(37, 14)) for s in spans(arm))
    assert any(overlaps(s, T(41, 2), T(41, 9)) for s in spans(arm))

    table = hour_scale({s: product.residual(BOUND, f) for s, f in weeks.items()})
    z = rp.standardise_cells(pd.DataFrame({"r": residual}), arm["cells"])
    expected = standardise(residual, table)
    assert z.index.equals(expected.index)
    assert np.array_equal(z.to_numpy(), expected.to_numpy(), equal_nan=True)
    assert rp.splits_of(arm["cells"]) == (0, 0)
    # the product's stored table is the arm's hour level
    stored_scale = params["hour_scale"]
    assert [arm["cells"]["roots"][h]["centre"] for h in range(24)] == [stored_scale["centre"][str(h)] for h in range(24)]
    assert [arm["cells"]["roots"][h]["scale"] for h in range(24)] == [stored_scale["scale"][str(h)] for h in range(24)]


# ---------------------------------------------------------------------------
# splits
# ---------------------------------------------------------------------------


def _hour12(high_weeks: set[int], *, weeks: int = 8) -> pd.DataFrame:
    """r varies by minute; sun at 12:00-12:55 = 700 + 10 x week in ``high_weeks``, 100 in the others; 0 elsewhere."""
    idx = index(7 * weeks)
    week = days_of(idx) // 7
    r = 1.0 + 0.01 * (idx.minute / 5.0) + 0.5 * np.isin(week, list(high_weeks)) * (idx.hour == 12)
    sun = np.where(idx.hour == 12, np.where(np.isin(week, list(high_weeks)), 700.0 + 10.0 * week, 100.0), 0.0)
    return pd.DataFrame({"r": r, "sun": sun}, index=idx)


def test_a_split_is_at_the_clean_median_and_needs_enough_clean_weeks_on_both_sides() -> None:
    assert SITE_DETECTOR_MIN_CLEAN_WEEKS == 4          # the construction below counts weeks against this

    def readings(frame: pd.DataFrame, n: int) -> np.ndarray:
        clean = clean_of(frame, n)
        both = pd.concat(clean.values())
        both = both[(both.index.hour == 12) & np.isfinite(both["r"].to_numpy())]
        return both["sun"].to_numpy()

    # made: four high weeks, four low weeks; the cut is the median of hour 12's clean readings
    made = _hour12({0, 1, 2, 3})
    cells = rp.fit_cells(clean_of(made, 8), variables=("sun",))
    split = cells["roots"][12]["split"]
    assert split is not None and split["variable"] == "sun"
    vals = readings(made, 8)
    assert split["cut"] == float(np.median(vals)) and split["cut"] != pytest.approx(float(np.mean(vals)))
    assert cells["roots"][3]["split"] is None and cells["roots"][3]["tried"] == ["sun"]   # one sun level: no split

    # not made: the high side holds three weeks (the low side five)
    few_high = _hour12({0, 1, 2})
    cells = rp.fit_cells(clean_of(few_high, 8), variables=("sun",))
    table = hour_scale({w: f["r"] for w, f in clean_of(few_high, 8).items()})
    root = cells["roots"][12]
    assert root["split"] is None and root["tried"] == ["sun"]
    assert (root["centre"], root["scale"]) == (float(table.at[12, "centre"]), float(table.at[12, "scale"]))

    # not made: the low side holds three weeks. Weeks 0-2 hold every hour-12 sample with sun 100..161, weeks 3-7
    # one finite residual a day (sun 800): the median falls among weeks 0-2, whose lower half alone is the low side
    idx = index(56)
    week, day = days_of(idx) // 7, days_of(idx)
    sun = np.where(idx.hour == 12, np.where(week < 3, 100.0 + idx.minute + (day % 7), 800.0), 0.0)
    r = np.where((idx.hour == 12) & (week >= 3) & (idx.minute != 0), np.nan, 1.0 + 0.01 * (idx.minute / 5.0))
    few_low = pd.DataFrame({"r": r, "sun": sun}, index=idx)
    cells = rp.fit_cells(clean_of(few_low, 8), variables=("sun",))
    table = hour_scale({w: f["r"] for w, f in clean_of(few_low, 8).items()})
    root = cells["roots"][12]
    assert root["split"] is None
    assert (root["centre"], root["scale"]) == (float(table.at[12, "centre"]), float(table.at[12, "scale"]))
    vals = readings(few_low, 8)
    cut = float(np.median(vals))
    assert 100.0 < cut < 800.0 and (vals > cut).sum() > 0      # both sides hold samples; the weeks decide


def _night_and_day(weeks: int = 8) -> pd.DataFrame:
    """Sun 0 at night (00:00-06:00, 18:00-24:00); by day 800 in weeks 0-3, 200 + the minute in weeks 4-7. Humidity
    80 / 90 on alternate days. r is 0.5 higher under high sun and 0.2 higher on humid days."""
    idx = index(7 * weeks)
    day = days_of(idx)
    week = day // 7
    daytime = (idx.hour >= 6) & (idx.hour < 18)
    sun = np.where(daytime, np.where(week < 4, 800.0, 200.0 + idx.minute), 0.0)
    humidity = 80.0 + 10.0 * (day % 2)
    r = 1.0 + 0.01 * (idx.minute / 5.0) + 0.5 * (sun > 500.0) + 0.2 * (day % 2)
    return pd.DataFrame({"r": r, "sun": sun, "humidity": humidity}, index=idx)


def test_a_night_hour_with_one_sun_level_is_not_split_by_sun_and_is_still_split_by_humidity() -> None:
    cells = rp.fit_cells(clean_of(_night_and_day(), 8), variables=("sun", "humidity"))
    night = cells["roots"][2]
    assert night["tried"] == ["sun", "humidity"]
    assert night["split"] is not None and night["split"]["variable"] == "humidity"
    assert night["split"]["high"]["split"] is None and night["split"]["low"]["split"] is None

    day = cells["roots"][12]
    assert day["split"]["variable"] == "sun"
    for side in ("high", "low"):
        assert day["split"][side]["split"]["variable"] == "humidity"      # the humidity split inside each sun side
    # 12 night hours: 1 made of 2 tried; 12 day hours: 3 made of 3 tried
    assert rp.splits_of(cells) == (12 * 1 + 12 * 3, 12 * 2 + 12 * 3)

    # the single-variable arm by humidity splits every hour; by sun only the day hours
    assert rp.splits_of(rp.fit_cells(clean_of(_night_and_day(), 8), variables=("humidity",))) == (24, 24)
    assert rp.splits_of(rp.fit_cells(clean_of(_night_and_day(), 8), variables=("sun",))) == (12, 24)


def test_a_sample_without_a_regime_reading_takes_its_parent_cell() -> None:
    cells = rp.fit_cells(clean_of(_night_and_day(), 8), variables=("sun", "humidity"))
    hour12 = cells["roots"][12]
    high = hour12["split"]["high"]
    humid_high = high["split"]["high"]
    night = cells["roots"][2]

    t = [T(60, 2, 5), T(60, 12, 5), T(60, 12, 10), T(60, 12, 15), T(60, 12, 20)]
    frame = pd.DataFrame({"r": [1.7, 1.7, 1.7, 1.7, 1.7],
                          "sun": [0.0, np.nan, 800.0, 800.0, np.nan],
                          "humidity": [np.nan, np.nan, np.nan, 90.0, 90.0]}, index=pd.DatetimeIndex(t))
    z = rp.standardise_cells(frame, cells).to_numpy()
    expect = [night, hour12, high, humid_high, hour12]       # a missing reading stops the walk at the parent
    assert list(z) == [(1.7 - n["centre"]) / n["scale"] for n in expect]
    low = hour12["split"]["low"]
    assert hour12["centre"] != low["centre"] and hour12["centre"] != high["centre"]    # the cells differ

    # at fit time a sample without a reading is in the parent, in no side
    clean = clean_of(_night_and_day(), 8)
    holed = {w: f.assign(sun=np.where(f.index.minute == 0, np.nan, f["sun"])) for w, f in clean.items()}
    fitted = rp.fit_cells(holed, variables=("sun",))
    both = pd.concat(holed.values())
    at12 = both[both.index.hour == 12]
    sides = at12[np.isfinite(at12["sun"].to_numpy())]
    cut = fitted["roots"][12]["split"]["cut"]
    assert fitted["roots"][12]["split"]["high"]["centre"] == float(np.median(sides.loc[sides["sun"] > cut, "r"]))
    assert fitted["roots"][12]["split"]["low"]["centre"] == float(np.median(sides.loc[sides["sun"] <= cut, "r"]))


def test_a_made_side_has_its_own_median_and_floored_scale() -> None:
    idx = index(56)
    week = days_of(idx) // 7
    at12 = idx.hour == 12
    sun = np.where(at12, np.where(week < 4, 800.0, 100.0 + idx.minute), 0.0)
    # the high side's residual is constant (MAD 0, so the floor decides); the low side's varies by the minute
    r = np.where(at12 & (week < 4), 1.5, 1.0 + 0.02 * (idx.minute / 5.0) + 0.01 * (idx.hour % 3))
    frame = pd.DataFrame({"r": r, "sun": sun}, index=idx)
    clean = clean_of(frame, 8)
    cells = rp.fit_cells(clean, variables=("sun",))
    split = cells["roots"][12]["split"]

    pooled = pd.concat(clean.values())["r"].to_numpy()
    pooled_scale = RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(pooled - np.median(pooled)))
    floor = max(RESIDUAL_RULE_SCALE_FLOOR_FRACTION * pooled_scale, np.finfo("float64").eps)
    assert cells["floor"] == floor and floor > np.finfo("float64").eps

    both = pd.concat(clean.values())
    hour = both[both.index.hour == 12]
    hi = hour.loc[hour["sun"] > split["cut"], "r"].to_numpy()
    lo = hour.loc[hour["sun"] <= split["cut"], "r"].to_numpy()
    assert split["high"]["centre"] == float(np.median(hi)) == 1.5
    assert split["high"]["scale"] == floor                              # MAD 0: the floor of hour_scale
    lo_scale = RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(lo - np.median(lo)))
    assert split["low"]["centre"] == float(np.median(lo))
    assert split["low"]["scale"] == lo_scale and lo_scale > floor
    assert split["low"]["centre"] != cells["roots"][12]["centre"]       # not the hour's


def test_cuts_and_cells_of_a_fold_come_from_the_other_weeks_only() -> None:
    # every hour: minutes 0-25 sun 100 and r 1.0, minutes 30-55 sun 800 and r 2.0; week 4 sun 500 and r 2.0
    idx = index(35)
    week = days_of(idx) // 7
    first_half = idx.minute < 30
    sun = np.where(week == 4, 500.0, np.where(first_half, 100.0, 800.0))
    r = np.where((week != 4) & first_half, 1.0, 2.0)
    frame = pd.DataFrame({"r": r, "sun": sun}, index=idx)
    clean = clean_of(frame, 5)
    w4 = pd.Timestamp(starts(5)[4])

    all_weeks = rp.fit_cells(clean, variables=("sun",))
    others = rp.fit_cells({w: f for w, f in clean.items() if w != w4}, variables=("sun",))
    assert all_weeks["roots"][7]["split"]["cut"] == 500.0               # week 4's own readings would move the cut
    assert others["roots"][7]["split"]["cut"] == 450.0

    z = rp.out_of_fold(clean, variables=("sun",))
    assert np.array_equal(z[w4].to_numpy(), rp.standardise_cells(clean[w4], others).to_numpy())
    assert np.all(z[w4].to_numpy() == 0.0)                             # week 4 on the others' high side
    assert np.abs(rp.standardise_cells(clean[w4], all_weeks).to_numpy()).min() > 1.0   # not so by all weeks' cut

    arm = rp.run_arm(frame, starts(5), variables=("sun",))
    folds = {f["start"]: f["fold"] for f in arm["folds"]}
    assert folds[w4] == 0
    assert set(folds) == {pd.Timestamp(s) for s in starts(5)}


def test_a_gap_explained_by_the_sun_is_dropped_and_a_probe_offset_is_kept() -> None:
    data = regime_data(sun_gap_frame())
    hour = rp.run_arm(data, starts(5), variables=())
    sun = rp.run_arm(data, starts(5), variables=("sun",))
    assert hour["usable"] and sun["usable"]
    assert sun["splits_made"] > 0

    bright = [(T(d, 6), T(d, 17, 55)) for d in range(35, 40)]
    offset = (T(40, 8), T(40, 14))
    assert all(any(overlaps(s, *b) for s in spans(hour)) for b in bright)        # the hour arm sees bright days
    assert not any(overlaps(s, *b) for s in spans(sun) for b in bright)          # the sun explains them
    assert any(overlaps(s, *offset) for s in spans(hour))
    assert any(overlaps(s, *offset) for s in spans(sun))                         # the offset stays on both

    cmp = rp.compare(hour["episodes"], sun["episodes"])
    late = [i for i, s in enumerate(spans(hour)) if s[0] >= T(35)]
    kept = {spans(hour)[i]: cmp["kept"][i] for i in late}
    assert [k for s, k in kept.items() if overlaps(s, *offset)] == [True]
    assert [k for s, k in kept.items() if any(overlaps(s, *b) for b in bright)] == [False] * 5
    assert cmp["new"] == [False] * len(sun["episodes"])


def test_the_arm_without_the_hour_ranks_the_sun_in_the_hour_tables_number_of_cells_and_merges_equal_cuts(
        monkeypatch) -> None:
    # half the samples are night (sun 0); by day the sun is 100 x (week + 1) + the hour, so each daytime rank cell
    # holds one or two weeks (not made) and the night cell all five (made)
    idx = index(35)
    week = days_of(idx) // 7
    daytime = (idx.hour >= 6) & (idx.hour < 18)
    sun = np.where(daytime, 100.0 * (week + 1) + idx.hour, 0.0)
    humidity = 80.0 + 10.0 * (days_of(idx) % 2)
    r = 1.0 + 0.01 * (idx.minute / 5.0) + 0.2 * (days_of(idx) % 2) + 0.001 * sun
    frame = pd.DataFrame({"r": r, "sun": sun, "humidity": humidity}, index=idx)
    clean = clean_of(frame, 5)
    readings = pd.concat(clean.values())["sun"].to_numpy()

    cells = rp.fit_cells(clean, variables=("sun", "humidity"), by_hour=False)
    n = len(hour_scale({w: f["r"] for w, f in clean.items()}))
    expected = np.unique(np.quantile(readings, [j / n for j in range(1, n)]))
    assert np.array_equal(cells["cuts"], expected)
    assert 0 < len(cells["cuts"]) < n - 1                                  # equal cuts merged
    assert sorted(cells["roots"]) == list(range(len(cells["cuts"]) + 1))
    made = {c: node["made"] for c, node in cells["roots"].items()}
    assert True in made.values() and False in made.values()
    pooled = cells["pooled"]
    for node in cells["roots"].values():
        if not node["made"]:
            assert (node["centre"], node["scale"]) == (pooled["centre"], pooled["scale"]) and node["split"] is None
        else:
            assert node["split"] is not None and node["split"]["variable"] == "humidity"
    made_cells, _ = rp.splits_of(cells)
    assert made_cells == sum(made.values())                                # a rank cell is not a split

    # a reading equal to a cut falls in the cell above it; a sample without a sun reading takes the pooled cell
    cut = float(cells["cuts"][-1])
    t = pd.DatetimeIndex([T(50, 3), T(50, 4)])
    z = rp.standardise_cells(pd.DataFrame({"r": [1.3, 1.3], "sun": [cut, np.nan], "humidity": [np.nan, np.nan]},
                                          index=t), cells).to_numpy()
    top = cells["roots"][len(cells["cuts"])]
    assert list(z) == [(1.3 - top["centre"]) / top["scale"], (1.3 - pooled["centre"]) / pooled["scale"]]

    # N is read from the hour_scale table: a table of twelve rows gives at most eleven cuts
    real = residual_rule.hour_scale
    monkeypatch.setattr(residual_rule, "hour_scale", lambda weeks: real(weeks).iloc[:12])
    twelve = rp.fit_cells(clean, variables=("sun", "humidity"), by_hour=False)
    assert np.array_equal(twelve["cuts"], np.unique(np.quantile(readings, [j / 12 for j in range(1, 12)])))
    assert not np.array_equal(twelve["cuts"], cells["cuts"])


def test_single_variable_arms_exist_only_for_held_variables_and_never_use_a_bound_channel() -> None:
    def b(key, role, quantity, status="measured"):
        return ChannelBinding(key, role, quantity, "", "", status)

    bound = ("a_air", "a_leaf")
    bindings = [
        b("a_air", "indoor_sensor", "air_temperature"),
        b("a_leaf", "exogenous_weather", "global_radiation"),          # a light quantity, but a bound channel
        b("rh_broken", "indoor_sensor", "relative_humidity", status="missing"),
        b("rh1", "indoor_sensor", "relative_humidity"),
        b("sun2", "exogenous_weather", "par"),
        b("scr", "actuator_state", "screen_position"),
        b("pipe", "heating_circuit", "pipe_temperature"),
    ]
    channels = rp.regime_channels(bindings, bound)
    assert channels == {"sun": "sun2", "humidity": "rh1", "outdoor": None, "screen": "scr", "vent": None,
                        "heating": "pipe", "wind": None}
    assert not set(bound) & {v for v in channels.values() if v}

    idx = index(21)
    frame = pd.DataFrame({"sun2": 1.0, "rh1": 80.0, "scr": np.nan, "pipe": 40.0}, index=idx)
    frame.loc[idx >= T(14), "scr"] = 50.0                                # a screen reading only after the clean weeks
    held = rp.held_variables(frame, channels, starts(2))
    assert held == {"sun": True, "humidity": True, "outdoor": False, "screen": False, "vent": False, "heating": True,
                    "wind": False}
    names = [a[0] for a in rp.arms_of([w for w, h in held.items() if h])]
    assert names == ["hour", "hour_sun", "hour_humidity", "hour_heating", rp.PRIMARY_ARM, rp.ARM_NO_HOUR]
    assert [a[0] for a in rp.arms_of(["sun", "outdoor"])] == ["hour", "hour_sun", "hour_outdoor"]
    every = rp.arms_of(rp.WORDS)
    assert [a[0] for a in every] == ["hour"] + [f"hour_{w}" for w in rp.WORDS] + [rp.PRIMARY_ARM, rp.ARM_NO_HOUR]
    assert every[-2] == (rp.PRIMARY_ARM, ("sun", "humidity"), True)
    assert every[-1] == (rp.ARM_NO_HOUR, ("sun", "humidity"), False)


def test_kept_dropped_and_new_are_by_overlap_with_the_hour_arms_pieces() -> None:
    hour = [(T(1, 10), T(1, 12), False), (T(2, 10), T(2, 12), False), (T(3, 10), T(3, 12), False)]
    arm = [
        (T(1, 11), T(1, 13), False),     # overlaps piece 1 with another onset: kept
        (T(2, 12), T(2, 14), False),     # touches piece 2's end exactly (closed spans): kept
        (T(5, 10), T(5, 12), True),      # overlaps no piece: new
    ]
    out = rp.compare(hour, arm)
    assert out == {"kept": [True, True, False], "new": [False, False, True]}
    as_dicts = rp.compare([ep(a, b) for a, b, _ in hour], [ep(a, b) for a, b, _ in arm])
    assert as_dicts == out
    assert rp.compare(hour, []) == {"kept": [False, False, False], "new": []}

    # the report counts them by label: kept / dropped by the hour arm's labels, new by the arm's
    hour_eps = [ep(T(1, 10), T(1, 12), "true"), ep(T(2, 10), T(2, 12), "false"), ep(T(3, 10), T(3, 12), "unclear")]
    arm_eps = [ep(T(1, 11), T(1, 13), "unclear"), ep(T(2, 12), T(2, 14), "false"), ep(T(5, 10), T(5, 12), "false")]
    rep = report(hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm(arm_eps)}), [])
    prim = next(a for a in rep["arms"] if a["arm"] == rp.PRIMARY_ARM)
    assert prim["kept"] == {"true": 1, "false": 1, "unclear": 0}
    assert prim["dropped"] == {"true": 0, "false": 0, "unclear": 1}
    assert prim["new"] == {"true": 0, "false": 1, "unclear": 0}
    assert prim["by_label"] == {"true": 0, "false": 2, "unclear": 1} and prim["noise"] == 3


def test_labels_are_those_of_the_adr_047_rules_for_each_arms_own_episodes() -> None:
    from tests.research.product import real_data_check as rdc

    assert rp.LABELS == rdc.VERDICTS
    idx = index(14)
    day = days_of(idx)
    gap = 1.0 + 0.1 * (day % 3)                                       # a day-to-day spread
    windows = [(T(7, 10), T(7, 12)), (T(8, 10), T(8, 12)), (T(9, 10), T(9, 12))]
    gap = gap + np.where((idx >= windows[0][0]) & (idx <= windows[0][1]), 2.0, 0.0)   # far from the same hours
    air = 20.0 + 0.0 * day
    canopy = air + gap
    canopy[(idx >= windows[2][0]) & (idx <= windows[2][1])] = np.nan                  # too few paired samples
    frame = pd.DataFrame({AIR: air, CANOPY: canopy}, index=idx)
    key = BOUND.binding_key
    detector_rows = [{"detector_id": rdc.PAIR_ID, "binding_key": key, "channels": [AIR, CANOPY], "state": "shadow",
                      "state_reason": None, "params": {}, "calibrated_from": None, "calibrated_to": None,
                      "clean_weeks_used": None}]
    arm_eps = [ep(a, b) for a, b in windows]
    # a stored pair row of the binding is not the arm's: it is left out of the arm's own label run
    stale = site_row(T(7, 11), T(9, 11))
    other = site_row(T(12, 1), T(12, 2), detector=rdc.STUCK_ID, key=AIR, channels=(AIR,))
    detector_rows.append({"detector_id": rdc.STUCK_ID, "binding_key": AIR, "channels": [AIR], "state": "shadow",
                          "state_reason": None, "params": {}, "calibrated_from": None, "calibrated_to": None,
                          "clean_weeks_used": None})
    labels, complete = rp.label_arm(arm_eps, binding_key=key, channels=[AIR, CANOPY], k=2.5, window=60.0,
                                    other_rows=[stale, other], detector_rows=detector_rows, frame=frame,
                                    file_start=idx[0], file_end=idx[-1])

    rows = [site_row(a, b, k=2.5, window=60.0) for a, b in windows] + [other]
    records = rdc.measure_episodes(episodes=rows, detector_rows=detector_rows, frame=frame, file_start=idx[0],
                                   file_end=idx[-1], alerts=[], mapping={})
    expected = [tuple(rdc.classify(rdc.PAIR_ID, rec["measures"])[:2]) for rec in records if rec["detector"] == rdc.PAIR_ID]
    assert [v for v, _ in expected] == ["true", "false", "unclear"]      # the construction reaches three words
    assert complete is True and labels == expected

    # labels depend on the arm's own episode set: without the first episode the others are measured again
    alone, _ = rp.label_arm(arm_eps[1:], binding_key=key, channels=[AIR, CANOPY], k=2.5, window=60.0,
                            other_rows=[other], detector_rows=detector_rows, frame=frame, file_start=idx[0],
                            file_end=idx[-1])
    records = rdc.measure_episodes(episodes=rows[1:], detector_rows=detector_rows, frame=frame, file_start=idx[0],
                                   file_end=idx[-1], alerts=[], mapping={})
    assert alone == [tuple(rdc.classify(rdc.PAIR_ID, rec["measures"])[:2]) for rec in records
                     if rec["detector"] == rdc.PAIR_ID]
    assert rp.label_arm([], binding_key=key, channels=[AIR, CANOPY], k=2.5, window=60.0, frame=None,
                        file_start=None, file_end=None) == ([], True)
    assert rp.label_arm(arm_eps, binding_key=key, channels=[AIR, CANOPY], k=2.5, window=60.0, frame=None,
                        file_start=idx[0], file_end=idx[-1]) == ([None, None, None], False)


def test_the_hour_arm_must_reproduce_the_stored_rows() -> None:
    end = T(27, 23, 55)
    pieces = [ep(T(3, 10), T(3, 12)), ep(T(3, 20), T(3, 22)), ep(T(9, 1), T(9, 4))]
    hour = hand_arm(pieces, k=2.5, window=60.0)
    params = {"usable": True, "window_minutes": 60.0, "k": 2.5}

    def rows(*site):
        return merge_probe.pieces_of(list(site), BOUND.binding_key, end)

    as_pieces = rows(*(site_row(e["start"], e["end"], k=2.5) for e in pieces))
    assert rp.reproduces(params, hour, as_pieces) is True
    chains = rows(site_row(T(3, 10), T(3, 22), k=2.5), site_row(T(9, 1), T(9, 4), k=2.5))   # MG1's joined rows
    assert rp.reproduces(params, hour, chains) is True
    # an ongoing row ends at the file's end
    ongoing = hand_arm([ep(T(27, 20), end, ongoing=True)], k=2.5)
    assert rp.reproduces(params, ongoing, rows(site_row(T(27, 20), None, k=2.5, ongoing=True))) is True

    assert rp.reproduces(params, hour, as_pieces + rows(site_row(T(15, 1), T(15, 2), k=2.5))) is False  # row, no piece
    assert rp.reproduces(params, hour, as_pieces[:2]) is False                                           # piece, no row
    assert rp.reproduces(params, hour, rows(site_row(T(3, 10), T(3, 22), k=2.5), site_row(T(3, 9), T(3, 23), k=2.5),
                                            site_row(T(9, 1), T(9, 4), k=2.5))) is False                # in two rows
    assert rp.reproduces({**params, "k": 3.0}, hour, as_pieces) is False
    assert rp.reproduces({**params, "window_minutes": 180.0}, hour, as_pieces) is False
    assert rp.reproduces({**params, "seasonal": {}}, hour, as_pieces) is False
    assert rp.reproduces({**params, "regime": {}}, hour, as_pieces) is False
    assert rp.reproduces(params, {**hour, "usable": False}, as_pieces) is False
    assert rp.reproduces(params, None, as_pieces) is False
    assert rp.reproduces({"usable": False}, hour, as_pieces) is False


def test_each_verdict_word_is_reached_in_order() -> None:
    inputs = {"no_binding": True, "no_regime_channel": True, "hour_reproduces": False, "labels_complete": False,
              "splits_made": 0, "usable": False, "hour_true": 0, "true_dropped": 1, "cases_lost": ["R90"],
              "silent_cases_worse": ["R91"], "noise": 5, "hour_noise": 5}
    steps = [
        (rp.NO_BINDING, {}),
        (rp.NO_REGIME_CHANNEL, {"no_binding": False}),
        (rp.NOT_COMPARABLE, {"no_regime_channel": False}),
        (rp.NOT_COMPARABLE, {"hour_reproduces": True}),          # labels still incomplete
        (rp.NO_SPLIT_WORD, {"labels_complete": True}),
        (rp.NOT_USABLE, {"splits_made": 3}),
        (rp.NO_LABELS, {"usable": True}),
        (rp.TRUE_LOST, {"hour_true": 2}),
        (rp.LOST_CASE, {"true_dropped": 0}),
        (rp.SILENT_CASE_WORSE, {"cases_lost": []}),
        (rp.NO_GAIN, {"silent_cases_worse": []}),
        (rp.GO, {"noise": 4}),
    ]
    for word, change in steps:
        inputs.update(change)
        assert rp.verdict_of(**inputs) == word, (word, inputs)
    assert set(rp.VERDICTS) == {w for w, _ in steps} and len(rp.VERDICTS) == 11
    assert rp.verdict_of(**{**inputs, "hour_reproduces": False, "labels_complete": True}) == rp.NOT_COMPARABLE
    assert rp.verdict_of(**{**inputs, "noise": 6}) == rp.NO_GAIN
    assert rp.verdict_of(**{**inputs, "noise": None}) == rp.NO_GAIN
    # no_gain is read after true_lost: a dropped true piece decides even when the noise falls
    assert rp.verdict_of(**{**inputs, "true_dropped": 1}) == rp.TRUE_LOST

    # through build_report, on the primary arm only
    assert report(rp.raw_base(channels=[AIR, CANOPY], bindings=1, file_start=T(0), file_end=T(13)), [])["verdict"] \
        == rp.NO_BINDING
    hour_eps = [ep(T(1, 10), T(1, 12), "true"), ep(T(2, 10), T(2, 12), "false")]
    good = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm(hour_eps[:1])})
    assert report(good, [])["verdict"] == rp.GO
    # a second-reading arm with less noise decides nothing
    no_gain = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), "hour_wind": hand_arm(hour_eps[:1]),
                        rp.PRIMARY_ARM: hand_arm(hour_eps)})
    assert report(no_gain, [])["verdict"] == rp.NO_GAIN
    lost = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm([])})
    assert report(lost, [])["verdict"] == rp.TRUE_LOST
    no_sun = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps)})
    no_sun["variables"]["sun"] = {"channel": None, "held": False}
    assert report(no_sun, [])["verdict"] == rp.NO_REGIME_CHANNEL
    unsplit = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm(hour_eps[:1], splits=(0, 48))})
    assert report(unsplit, [])["verdict"] == rp.NO_SPLIT_WORD
    unusable = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps),
                         rp.PRIMARY_ARM: {**hand_arm([]), "usable": False, "episodes": None}})
    assert report(unusable, [])["verdict"] == rp.NOT_USABLE
    unlabelled = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps),
                           rp.PRIMARY_ARM: {**hand_arm(hour_eps[:1]), "labels_complete": False}})
    assert report(unlabelled, [])["verdict"] == rp.NOT_COMPARABLE
    not_reproduced = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm(hour_eps[:1])})
    not_reproduced["hour_reproduces"] = False
    assert report(not_reproduced, [])["verdict"] == rp.NOT_COMPARABLE


def test_case_results_replace_the_binding_s_episodes_by_each_arm_s() -> None:
    p, q, s = (T(5, 6), T(5, 9)), (T(12, 6), T(12, 9)), (T(19, 6), T(19, 9))
    stored_eps = [stored(*p), stored(*q),                                  # the binding's stored pair rows
                  stored(*p, channels=(AIR,), source="stuck_tolerant"),     # another source stays
                  stored(*s, channels=(RH,), source="stuck_tolerant")]
    hour_eps = [ep(*q, "true")]                                            # today's rule has no episode at p
    prim_eps = [ep(*p, "false"), ep(*s, "unclear")]                        # the arm finds p and s, drops q
    raw = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm(prim_eps)}, stored_eps)
    cases = [
        case("R92", *p),                                  # '1' at p: fails on the hour arm, passes on the arm
        case("R93", *q, episodes="1+"),                   # '1+' at q: passes on the hour arm, fails on the arm
        case("R94", *s, episodes="0"),                    # expects silence at s
        case("R95", *q, episodes="1+", kind="generated"),
        case("R96", *s, episodes="1+", channels=(RH,)),    # not the binding's channels
    ]
    rep = report(raw, cases)
    entries = {c["id"]: c for c in rep["cases"]}
    assert list(entries) == ["R92", "R93", "R94"]
    assert entries["R92"] == {"id": "R92", "expected": "1", "kind_before": 0, "kind_after": 1,
                              "kept": {"true": 0, "false": 0, "unclear": 0},
                              "dropped": {"true": 0, "false": 0, "unclear": 0},
                              "new": {"true": 0, "false": 1, "unclear": 0},
                              "matched_before": 0, "matched_after": 1,
                              "result_before": score.FAIL, "result_after": score.PASS}
    assert (entries["R93"]["result_before"], entries["R93"]["result_after"]) == (score.PASS, score.FAIL)
    assert entries["R93"]["dropped"] == {"true": 1, "false": 0, "unclear": 0}
    assert (entries["R94"]["kind_before"], entries["R94"]["kind_after"]) == (0, 1)
    assert rep["cases_lost"] == ["R93", "R94"] and rep["cases_gained"] == ["R92"]
    assert rep["silent_cases_worse"] == ["R94"]
    assert rep["verdict"] == rp.TRUE_LOST

    # the stored pair episode at p did not count on either side: only the arms' episodes stand for the binding
    without_arm = hand_raw({rp.ARM_HOUR: hand_arm([]), rp.PRIMARY_ARM: hand_arm([])}, stored_eps)
    e92 = next(c for c in report(without_arm, cases)["cases"] if c["id"] == "R92")
    assert (e92["matched_before"], e92["matched_after"]) == (0, 0)

    # a true piece dropped by the arm: its week, length band, sides, the cases it lies in and the humidity episodes
    hour_eps = [{**ep(*s, "true"), "sun_side": "high", "humidity_side": "no_split"}]
    raw = hand_raw({rp.ARM_HOUR: hand_arm(hour_eps), rp.PRIMARY_ARM: hand_arm([])}, stored_eps)
    prim = next(a for a in report(raw, cases)["arms"] if a["arm"] == rp.PRIMARY_ARM)
    assert prim["true_dropped"] == [{"week": 2, "length": "under_6_h", "sun_side": "high", "humidity_side": "no_split",
                                     "cases": ["R94"], "under_other_kind": True}]
    assert prim["dropped_under_other_kind"] == {"true": 1, "false": 0, "unclear": 0}


def test_report_is_counts_only() -> None:
    from tests.research.product import real_data_check as rdc

    frame = sun_gap_frame()
    key = BOUND.binding_key
    detector_rows = [{"detector_id": rdc.PAIR_ID, "binding_key": key, "channels": [AIR, CANOPY], "state": "shadow",
                      "state_reason": None, "params": {}, "calibrated_from": None, "calibrated_to": None,
                      "clean_weeks_used": None}]
    budget = {"week_counts": {pd.Timestamp(s).isoformat(): 1 for s in starts(5)}}
    stuck = site_row(T(38, 1), T(38, 20), detector=rdc.STUCK_ID, key=RH, channels=(RH,))
    stored_eps = [stored(T(38, 1), T(38, 20), channels=(RH,), source="stuck_tolerant")]

    def run_once(params, site_rows):
        return rp.analyse(frame, detector=AirCanopyPairCheck(), bound=BOUND, params=params, budget=budget,
                          regime=REGIME, stored=stored_eps, site_rows=site_rows, label_rows=[stuck],
                          detector_rows=detector_rows, label_frame=frame[[AIR, CANOPY, RH]],
                          label_start=frame.index[0], label_end=frame.index[-1], file_start=frame.index[0],
                          file_end=frame.index[-1])

    first = run_once({"usable": True}, [])
    hour = first["arms"][rp.ARM_HOUR]
    assert [a for a in first["arms"]] == ["hour", "hour_sun", "hour_humidity", rp.PRIMARY_ARM, rp.ARM_NO_HOUR]
    assert first["hour_reproduces"] is False                             # no stored row yet
    # the stored rows and params the product would have written for the hour arm: the arm reproduces them
    rows = [site_row(e["start"], e["end"], k=hour["k"], window=hour["window"], ongoing=e["ongoing"])
            for e in hour["episodes"]]
    raw = run_once({"usable": True, "window_minutes": hour["window"], "k": hour["k"]}, rows)
    assert raw["hour_reproduces"] is True and raw["stored_rows"] == len(hour["episodes"]) > 0
    prim = raw["arms"][rp.PRIMARY_ARM]
    assert prim["cells"]["roots"][12]["split"]["cut"] > 0.0                # the raw holds levels

    rep = report(raw, [case("R97", T(36, 6), T(36, 18), episodes="0")])
    rp.check_counts_only(rep)
    assert rep["hour_reproduces"] is True and rep["rows_are_pieces"] is True and rep["labels_complete"] is True
    assert rep["variables"]["sun"] == {"held": True, "channel": LIGHT}
    assert rep["variables"]["wind"] == {"held": False, "channel": None}
    assert rep["samples"] == {"total": len(frame), "without_sun": 0, "without_humidity": 0}
    assert rep["verdict"] in rp.VERDICTS and rep["verdict"] not in (rp.NO_BINDING, rp.NO_REGIME_CHANNEL,
                                                                     rp.NOT_COMPARABLE)
    arms = {a["arm"]: a for a in rep["arms"]}
    assert arms["hour"]["window"] == "w60" and arms["hour"]["k_against_hour"] == "equal"
    assert [w["week"] for w in arms["hour"]["clean_weeks"]] == [0, 1, 2, 3, 4]
    assert all(w["stored"] == 1 for w in arms["hour"]["clean_weeks"])
    assert arms["hour"]["clean_fold_sum"] == sum(w["fold"] for w in arms["hour"]["clean_weeks"])
    assert isinstance(arms[rp.PRIMARY_ARM]["true_dropped"], list)
    text = json.dumps(rep)
    assert "2026-" not in text and "cut" not in text and "centre" not in text

    cut = float(prim["cells"]["roots"][12]["split"]["cut"])
    for where, value in [("arms", [{**rep["arms"][0], "cut": cut}]),
                         ("samples", {**rep["samples"], "k": float(hour["k"])}),
                         ("cases", [{**rep["cases"][0], "start": T(36, 6).isoformat()}])]:
        bad = copy.deepcopy(rep)
        bad[where] = value
        with pytest.raises(ValueError):
            rp.check_counts_only(bad)

    lines = rp.render_text(rep)
    assert lines[0].startswith(f"regime probe: verdict={rep['verdict']} rule=RN1 arm=hour_sun_humidity ")
    tags = [ln.split()[0] for ln in lines[1:]]
    assert tags == (["arm"] * 5 + ["true_dropped"] * len(arms[rp.PRIMARY_ARM]["true_dropped"]) + ["case"]
                    + ["variable"] * 7)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    def no_upload(*args, **kwargs):
        raise AssertionError("the command uploaded although it was blocked")

    monkeypatch.setattr(episodes, "run_upload", no_upload)
    monkeypatch.delenv(rp.run.TENANT_ENV, raising=False)
    out = tmp_path / "out"
    assert rp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(rp.run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert rp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(rp.run.TENANT_ENV, str(stand_in))
    assert rp.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / rp.REPORT_FILE).exists()


def test_probe_through_the_upload_returns_a_verdict_word(monkeypatch, tmp_path, capsys) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=rp.make_probe(cases))
    rep = rp.build_report(result["probe"], cases, schema.load_types(), set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert rep["verdict"] in rp.VERDICTS
    rp.check_counts_only(rep)

    # fixture A (12 days) stores no clean week: handed its first Monday, the probe reads the frame, the regime
    # channels and the label tables through the product loaders (shape only; one week gives no window and k)
    monkeypatch.setattr(rp.stuck_probe, "_week_starts",
                        lambda budget: [dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)])
    loaded = episodes.run_upload(FIXTURE_A, calibration=True, probe=rp.make_probe(cases))["probe"]
    assert loaded["no_binding"] is False and loaded["calibration_weeks"] == [0]
    assert rp.ARM_HOUR in loaded["arms"]
    rep2 = rp.build_report(loaded, cases, schema.load_types(), set_version=doc["set_version"], cases_sha256="test",
                           commit="test")
    assert rep2["verdict"] in rp.VERDICTS
    rp.check_counts_only(rep2)

    # the command on the same result: one upload call with calibration and a probe, the report written outside
    calls: list[dict[str, Any]] = []

    def same_upload(path, **kwargs):
        calls.append({"path": str(path), **kwargs})
        return result

    monkeypatch.setattr(episodes, "run_upload", same_upload)
    monkeypatch.setenv(rp.run.TENANT_ENV, str(FIXTURE_A))
    assert rp.main(["--out-dir", str(tmp_path)]) == 0
    assert len(calls) == 1 and calls[0]["path"] == str(FIXTURE_A) and calls[0]["calibration"] is True
    assert callable(calls[0]["probe"])
    text = (tmp_path / rp.REPORT_FILE).read_text(encoding="utf-8")
    written = json.loads(text)
    assert text.endswith("}\n") and text.startswith("{\n \"rule\"")
    assert written["verdict"] in rp.VERDICTS and written["rule"] == rp.RULE
    assert capsys.readouterr().out.startswith(f"regime probe: verdict={written['verdict']} rule=RN1 ")


# ---------------------------------------------------------------------------
# PART A of T-RN-2: a split by given sides (ADR-119 D1, D2)
# ---------------------------------------------------------------------------


def _coded(weeks: int, *, swapped: bool = False) -> pd.DataFrame:
    """Column ``d``: 1.0 on samples i with i % 5 < 3 (three of every five consecutive samples, so the positive code
    holds most of every hour of every week), else 0.0; ``swapped`` exchanges the two codes. r is 0.5 higher on the
    samples of the first code and varies by the minute and the day."""
    idx = index(7 * weeks)
    first = (np.arange(len(idx)) % 5) < 3
    r = 1.0 + 0.5 * first + 0.01 * (idx.minute / 5.0) + 0.02 * ((days_of(idx) % 5) - 2)
    d = np.where(first, 0.0, 1.0) if swapped else np.where(first, 1.0, 0.0)
    return pd.DataFrame({"r": r, "d": d}, index=idx)


def test_a_given_side_variable_is_split_by_its_sign_whatever_the_majority() -> None:
    weeks = SITE_DETECTOR_MIN_CLEAN_WEEKS + 2
    majority, minority = _coded(weeks), _coded(weeks, swapped=True)
    clean_maj, clean_min = clean_of(majority, weeks), clean_of(minority, weeks)
    for f in clean_maj.values():                    # the construction: the positive code holds most of every hour
        share = f.groupby(f.index.hour)["d"].mean()
        assert len(share) == 24 and (share > 0.5).all()

    given_maj = rp.fit_cells(clean_maj, variables=("d",), given_sides=("d",))
    given_min = rp.fit_cells(clean_min, variables=("d",), given_sides=("d",))
    assert rp.splits_of(given_maj) == (24, 24) and rp.splits_of(given_min) == (24, 24)
    z_maj = rp.standardise_cells(majority, given_maj)
    z_min = rp.standardise_cells(minority, given_min)
    assert np.isfinite(z_maj.to_numpy()).all()
    assert np.array_equal(z_maj.to_numpy(), z_min.to_numpy())          # the same partition, whichever code is high

    for frame, cells in ((majority, given_maj), (minority, given_min)):
        both = pd.concat(clean_of(frame, weeks).values())
        for h in (0, 12, 23):
            at = both[both.index.hour == h]
            split = cells["roots"][h]["split"]
            assert split["cut"] == rp.GIVEN_CUT == 0.0
            assert split["high"]["centre"] == float(np.median(at.loc[at["d"] > 0.0, "r"]))
            assert split["low"]["centre"] == float(np.median(at.loc[at["d"] <= 0.0, "r"]))
            assert split["high"]["centre"] != split["low"]["centre"]

    # without given_sides the median split: the majority coding's median is the positive code, so no sample lies
    # above it and no split is made; this is the gap the keyword closes
    median_maj = rp.splits_of(rp.fit_cells(clean_maj, variables=("d",)))
    median_min = rp.splits_of(rp.fit_cells(clean_min, variables=("d",)))
    assert median_maj == (0, 24) and median_min == (24, 24)


def test_a_given_side_split_needs_enough_clean_weeks_on_both_sides_and_a_sample_without_a_side_stays_in_its_parent_cell(
        ) -> None:
    assert SITE_DETECTOR_MIN_CLEAN_WEEKS == 4          # the construction below counts weeks against this
    weeks = 8

    def frame(positive_weeks: set[int], code_elsewhere: float) -> pd.DataFrame:
        """At 12:00-12:55 the code is 1.0 in ``positive_weeks`` and 0.0 in the others (r 0.5 higher on 1.0); at the
        other hours the code is ``code_elsewhere``."""
        idx = index(7 * weeks)
        week = days_of(idx) // 7
        pos = np.isin(week, list(positive_weeks)) & (idx.hour == 12)
        d = np.where(idx.hour == 12, np.where(pos, 1.0, 0.0), code_elsewhere)
        r = 1.0 + 0.01 * (idx.minute / 5.0) + 0.5 * pos
        return pd.DataFrame({"r": r, "d": d}, index=idx)

    # made: four weeks on the high side, eight on the low side
    made = rp.fit_cells(clean_of(frame({0, 1, 2, 3}, 0.0), weeks), variables=("d",), given_sides=("d",))
    assert made["roots"][12]["split"] is not None
    assert made["roots"][3]["split"] is None and made["roots"][3]["tried"] == ["d"]     # one side empty: not made

    # not made: the high side holds three weeks (the low side eight)
    few_high = frame({0, 1, 2}, 0.0)
    cells = rp.fit_cells(clean_of(few_high, weeks), variables=("d",), given_sides=("d",))
    table = hour_scale({w: f["r"] for w, f in clean_of(few_high, weeks).items()})
    root = cells["roots"][12]
    assert root["split"] is None and root["tried"] == ["d"]
    assert (root["centre"], root["scale"]) == (float(table.at[12, "centre"]), float(table.at[12, "scale"]))

    # not made: the low side holds three weeks (the high side eight)
    few_low = frame({0, 1, 2, 3, 4}, 1.0)
    cells = rp.fit_cells(clean_of(few_low, weeks), variables=("d",), given_sides=("d",))
    table = hour_scale({w: f["r"] for w, f in clean_of(few_low, weeks).items()})
    root = cells["roots"][12]
    assert root["split"] is None
    assert (root["centre"], root["scale"]) == (float(table.at[12, "centre"]), float(table.at[12, "scale"]))

    # at detection: a code above 0 takes the high side, at or below 0 the low side, NaN the hour's cell
    hour12 = made["roots"][12]
    t = [T(60, 12, 5), T(60, 12, 10), T(60, 12, 15), T(60, 12, 20), T(60, 12, 25)]
    probe = pd.DataFrame({"r": [1.7] * 5, "d": [1.0, 0.0, np.nan, -1.0, 0.25]}, index=pd.DatetimeIndex(t))
    z = rp.standardise_cells(probe, made).to_numpy()
    expect = [hour12["split"]["high"], hour12["split"]["low"], hour12, hour12["split"]["low"], hour12["split"]["high"]]
    assert list(z) == [(1.7 - n["centre"]) / n["scale"] for n in expect]
    assert len({hour12["centre"], hour12["split"]["high"]["centre"], hour12["split"]["low"]["centre"]}) == 3


def test_given_sides_reach_the_fold_cells_and_the_arm() -> None:
    weeks = SITE_DETECTOR_MIN_CLEAN_WEEKS + 2
    frame = _coded(weeks)                    # the majority coding: the median split is not made
    clean = clean_of(frame, weeks)

    oof = rp.out_of_fold(clean, variables=("d",), given_sides=("d",))
    median = rp.out_of_fold(clean, variables=("d",))
    assert list(oof) == list(clean)
    for w, f in clean.items():
        others = {o: g for o, g in clean.items() if o != w}
        expected = rp.standardise_cells(f, rp.fit_cells(others, variables=("d",), given_sides=("d",)))
        assert np.array_equal(oof[w].to_numpy(), expected.to_numpy(), equal_nan=True)
        assert not np.array_equal(oof[w].to_numpy(), median[w].to_numpy(), equal_nan=True)   # the keyword counts

    assert rp.run_arm(frame, starts(weeks), variables=("d",))["splits_made"] == 0
    arm = rp.run_arm(frame, starts(weeks), variables=("d",), given_sides=("d",))
    assert arm["usable"] is True and arm["splits_made"] > 0
    assert arm["cells"]["roots"][12]["split"]["cut"] == rp.GIVEN_CUT
    assert len(arm["folds"]) == weeks
    assert all(type(f["fold"]) is int for f in arm["folds"])


def test_without_given_sides_the_engine_is_the_median_split() -> None:
    import inspect

    for fn in (rp.fit_cells, rp.out_of_fold, rp._rule_of, rp.run_arm):
        assert inspect.signature(fn).parameters["given_sides"].default == (), fn.__name__
    assert inspect.signature(rp._grow).parameters["given"].default == frozenset()

    made = _hour12({0, 1, 2, 3})
    clean = clean_of(made, 8)
    plain = rp.fit_cells(clean, variables=("sun",))
    empty = rp.fit_cells(clean, variables=("sun",), given_sides=())
    cuts = {h: (n["split"] or {}).get("cut") for h, n in plain["roots"].items()}
    assert cuts == {h: (n["split"] or {}).get("cut") for h, n in empty["roots"].items()}
    assert np.array_equal(rp.standardise_cells(made, plain).to_numpy(), rp.standardise_cells(made, empty).to_numpy(),
                          equal_nan=True)
    both = pd.concat(clean.values())
    at12 = both[(both.index.hour == 12) & np.isfinite(both["r"].to_numpy())]
    assert cuts[12] == float(np.median(at12["sun"].to_numpy())) and cuts[12] != rp.GIVEN_CUT

    with pytest.raises(ValueError):
        rp.fit_cells(clean, variables=("sun",), given_sides=("humidity",))
    with pytest.raises(ValueError):
        rp.fit_cells(clean_of(_night_and_day(), 8), variables=("sun", "humidity"), by_hour=False, given_sides=("sun",))
