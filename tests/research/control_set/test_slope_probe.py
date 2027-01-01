"""Tests of the rule SL1 probe (ADR-101 section 11.11.3, 11.11.4; T-SL-1).

No tenant file. Every frame lies on a 5-minute index from a Monday and is built by a
closed formula, no random generator: air ``20 + 2 sin(2 pi h / 24)`` and canopy = air +
the residual ``1.0 + 0.3 sin(2 pi h / 24) + 0.02 ((day % 5) - 2)`` (h the UTC hour of
day), plus the ramps, steps and offsets a test names. The detector handed to
``analyse`` uses the product's own ``AirCanopyPairCheck.residual`` and hand-built
``calibrate`` / ``detect`` (the fold episodes a test names); the real detector runs
only in the upload test. Case ids are the test's own (``R8x``); no test asserts a
score, a verdict or a count for a case of the real set.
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

from src.models.site_detection.contracts import Bound, Episode
from src.models.site_detection.pair_checks import AirCanopyPairCheck
from src.models.site_detection.residual_rule import hour_scale, standardise
from tests.research.control_set import schema, score
from tests.research.control_set import slope_probe as sp

AIR, CANOPY = "temperature", "measured_plant_temp"
BOUND = Bound(f"{AIR}|{CANOPY}", (AIR, CANOPY))
START = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)      # a Monday: week 0 of every frame starts here
H = pd.Timedelta(hours=1)


def T(day: int, hour: int = 0, minute: int = 0) -> pd.Timestamp:
    return pd.Timestamp(START + dt.timedelta(days=day, hours=hour, minutes=minute))


def index(days: int) -> pd.DatetimeIndex:
    return pd.date_range(START, periods=days * 288, freq="5min", tz="UTC")


def base_residual(idx: pd.DatetimeIndex) -> np.ndarray:
    hod = idx.hour + idx.minute / 60.0
    day = np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))
    return 1.0 + 0.3 * np.sin(2 * np.pi * hod / 24.0) + 0.02 * ((day % 5) - 2)


def pair_frame(idx: pd.DatetimeIndex, residual: np.ndarray) -> pd.DataFrame:
    hod = idx.hour + idx.minute / 60.0
    air = 20.0 + 2.0 * np.sin(2 * np.pi * hod / 24.0)
    return pd.DataFrame({AIR: air, CANOPY: air + residual}, index=idx)


def ramp(idx: pd.DatetimeIndex, lo: pd.Timestamp, hours: float, height: float) -> np.ndarray:
    """``height`` x (t - lo) / ``hours`` on ``[lo, lo + hours)``, 0 elsewhere."""
    inside = (idx >= lo) & (idx < lo + hours * H)
    return np.where(inside, height * np.asarray((idx - lo) / (hours * H), dtype="float64"), 0.0)


def level(idx: pd.DatetimeIndex, lo: pd.Timestamp, hi: pd.Timestamp, height: float) -> np.ndarray:
    """``height`` on ``[lo, hi)``, 0 elsewhere."""
    return np.where((idx >= lo) & (idx < hi), height, 0.0)


class Pair:
    """The product's residual; ``calibrate`` / ``detect`` hand-built (``found`` = the fold episodes' spans)."""

    detector_id = "pair_air_canopy"

    def __init__(self, found=()) -> None:
        self.found = [(pd.Timestamp(a), pd.Timestamp(b)) for a, b in found]
        self.calibrated: list[list[pd.Timestamp]] = []

    def residual(self, bound: Bound, frame: pd.DataFrame) -> pd.Series:
        return AirCanopyPairCheck().residual(bound, frame)

    def calibrate(self, bound: Bound, weeks, context=None) -> dict[str, Any]:
        self.calibrated.append(sorted(weeks))
        return {"usable": True}

    def detect(self, bound: Bound, frame: pd.DataFrame, params) -> list[Episode]:
        if frame.empty:
            return []
        return [Episode(channel=CANOPY, channels=(AIR, CANOPY), onset=a, detected=a, end=b, ongoing=False)
                for a, b in self.found if frame.index[0] <= a <= frame.index[-1]]


def budget(weeks, counts=None) -> dict[str, Any]:
    counts = counts or {}
    return {"week_counts": {pd.Timestamp(START + dt.timedelta(days=7 * w)).isoformat(): int(counts.get(w, 0))
                            for w in weeks}}


def stored(lo, hi, *, channels=(AIR, CANOPY), source="pair_air_canopy") -> dict[str, Any]:
    return {"channels": list(channels), "start": pd.Timestamp(lo).isoformat(), "end": pd.Timestamp(hi).isoformat(),
            "sources": [source], "table": "site_detector_episodes", "mode": "shadow", "ongoing": False}


def analyse(frame: pd.DataFrame, weeks, *, detector=None, counts=None, params=None, **kw) -> dict[str, Any]:
    return sp.analyse(frame, detector=detector or Pair(), bound=BOUND,
                      params={"usable": True} if params is None else params, budget=budget(weeks, counts),
                      file_start=frame.index[0], file_end=frame.index[-1], **kw)


def report(raw, cases, **kw) -> dict[str, Any]:
    return sp.build_report(raw, cases, schema.load_types(), set_version=0, cases_sha256="test", commit="test", **kw)


def case(cid: str, lo, hi, *, episodes: str = "1", channels=(AIR, CANOPY), kind: str = "real",
         tol=(2, 2)) -> dict[str, Any]:
    return {"id": cid, "kind": kind, "type": "pair_air_canopy",
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": ["pair_air_canopy"],
                         "period": {"start": pd.Timestamp(lo).isoformat(), "end": pd.Timestamp(hi).isoformat()},
                         "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]}}


def by_start(raw) -> dict[pd.Timestamp, dict[str, Any]]:
    return {pd.Timestamp(e["start"]): e for e in raw["episodes"]}


# ---------------------------------------------------------------------------
# the three faults of one frame (shared by the ramp test and the counts-only test)
# ---------------------------------------------------------------------------

RAMP = (T(29, 8), T(29, 11, 55))       # +3 rising 08:00 to 10:00, held to 12:00
STEP = (T(30, 14, 30), T(30, 17, 55))  # +3 from 14:30 (inside the hour) to 18:00
OFFSET = (T(31, 6), T(31, 11, 55))     # +3 from 06:00 to 12:00 exactly (clock-hour edges)


def three_faults() -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    idx = index(35)
    r = base_residual(idx)
    r = r + ramp(idx, T(29, 8), 2, 3.0) + level(idx, T(29, 10), T(29, 12), 3.0)
    r = r + level(idx, T(30, 14, 30), T(30, 18), 3.0)
    r = r + level(idx, T(31, 6), T(31, 12), 3.0)
    return pair_frame(idx, r), [stored(*RAMP), stored(*STEP), stored(*OFFSET)]


# ---------------------------------------------------------------------------
# hour blocks
# ---------------------------------------------------------------------------


def test_the_slope_is_per_minute_and_the_end_is_the_last_finite_sample_of_the_clock_hour() -> None:
    idx = pd.date_range(T(0, 0, 10), T(0, 1, 55), freq="5min", tz="UTC")
    minutes = np.asarray((idx - T(0)) / pd.Timedelta(minutes=1), dtype="float64")
    r = pd.Series(4.0 + 0.5 * minutes, index=idx)      # 0.5 per minute = 2.5 per 5-minute step = 1/120 per second
    r[T(0, 1, 55)] = np.nan                            # the last sample of hour 1 is not finite
    blocks = sp.hour_blocks(r)

    assert list(blocks.index) == [T(0, 0), T(0, 1)]
    assert list(blocks.columns) == ["slope", "end", "valid"]
    assert blocks["slope"].to_numpy() == pytest.approx([0.5, 0.5])
    assert blocks.loc[T(0, 0), "end"] == 4.0 + 0.5 * 55     # 00:55: the sample at 01:00 belongs to hour 1
    assert blocks.loc[T(0, 1), "end"] == 4.0 + 0.5 * 110    # 01:50: the last FINITE sample of hour 1
    assert blocks["valid"].tolist() == [True, True]

    # a residual that falls: a negative slope, in the same unit
    falling = pd.Series(10.0 - 0.25 * np.arange(12) * 5.0, index=pd.date_range(T(1, 3), periods=12, freq="5min"))
    assert sp.hour_blocks(falling)["slope"].iloc[0] == pytest.approx(-0.25)


def test_a_block_with_too_few_samples_is_not_valid() -> None:
    idx = index(1)
    r = pd.Series(base_residual(idx), index=idx)
    r[(idx >= T(0, 2)) & (idx < T(0, 2, 30))] = np.nan       # hour 2: 6 of 12 finite = the fill (0.5 x 12)
    r[(idx >= T(0, 3)) & (idx < T(0, 3, 35))] = np.nan       # hour 3: 5 of 12 finite: one short
    r[(idx >= T(0, 4)) & (idx < T(0, 5))] = np.nan           # hour 4: none
    blocks = sp.hour_blocks(r)
    assert blocks.loc[T(0, 1), "valid"]
    assert blocks.loc[T(0, 2), "valid"]
    assert not blocks.loc[T(0, 3), "valid"]
    assert not blocks.loc[T(0, 4), "valid"] and np.isnan(blocks.loc[T(0, 4), "end"])
    assert np.isfinite(blocks.loc[T(0, 3), "slope"])           # measured, but not valid

    # hourly cadence: 0.5 x 1 sample is met by one sample, but a block needs at least two
    hourly = pd.Series([1.0, 2.0, 3.0], index=pd.DatetimeIndex([T(0, 0), T(0, 1), T(0, 2)]))
    assert sp.cadence_of(hourly) == pd.Timedelta(hours=1)
    assert not sp.hour_blocks(hourly)["valid"].any()
    assert sp.hour_blocks(pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))).empty

    # a clean week's blocks are counted at the cadence handed in (the whole file's), not at their own
    sparse = r.iloc[::2]                                        # 10-minute samples: 6 per hour
    assert sparse.loc[T(0, 1):T(0, 1, 55)].size == 6
    assert sp.hour_blocks(sparse).loc[T(0, 1), "valid"]
    assert not sp.hour_blocks(sparse, cadence=pd.Timedelta(minutes=2)).loc[T(0, 1), "valid"]


def test_thresholds_are_per_utc_hour_of_the_clean_weeks() -> None:
    idx = index(35)
    day = np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))
    r = base_residual(idx)
    # every day a ramp of about 4 over 10:00 to 12:00 (heights 3.8 / 4.0 / 4.2 by day % 3), back at 12:00
    for d in range(35):
        r = r + ramp(idx, T(d, 10), 2, 4.0 * (1 + 0.05 * ((d % 3) - 1)))
    usual = (T(30, 10), T(30, 11, 55))                          # day 30: height 3.8, as the clean days
    r = r + ramp(idx, T(31, 3), 2, 4.0)                         # the same ramp at 03:00, where no clean day has one
    unusual = (T(31, 3), T(31, 4, 55))
    assert (day[idx == T(30, 10)] % 3 == 0).all()
    raw = analyse(pair_frame(idx, r), [0, 1, 2, 3], stored=[stored(*usual), stored(*unusual)])

    assert raw["usable"] is True
    eps = by_start(raw)
    assert eps[usual[0]]["kept"] is False
    assert eps[unusual[0]]["kept"] is True
    facts = raw["facts"]
    assert abs(facts.loc[T(30, 10), "z_slope"]) < sp.LAMBDA       # usual slope at 10:00 ...
    assert abs(facts.loc[T(31, 3), "z_slope"]) > sp.LAMBDA        # ... unusual at 03:00
    assert facts.loc[T(30, 10), "valid"] and facts.loc[T(31, 3), "valid"]


def test_a_two_hour_ramp_is_kept_and_a_step_and_a_steady_offset_are_dropped() -> None:
    frame, eps = three_faults()
    raw = analyse(frame, [0, 1, 2, 3], stored=eps)
    assert raw["usable"] is True and raw["weeks_with_valid_block"] == 4
    got = by_start(raw)

    assert (got[RAMP[0]]["kept"], got[RAMP[0]]["reason"]) == (True, None)
    # the step: one steep hour (14:00) and flat hours after it
    assert (got[STEP[0]]["kept"], got[STEP[0]]["reason"]) == (False, sp.NOT_IN_A_ROW)
    # the offset starts and ends on clock-hour edges, so no hour holds the jump: every touched hour is beyond in
    # size and none in slope, hence slope_never (never_together would need a slope somewhere)
    assert (got[OFFSET[0]]["kept"], got[OFFSET[0]]["reason"]) == (False, sp.SLOPE_NEVER)

    met = sp.met_of(raw["facts"])
    assert met[T(29, 8)] and met[T(29, 9)]
    assert met[T(30, 14)] and not met[T(30, 15)] and not met[T(30, 13)]
    assert not met[T(31, 6):T(31, 11)].any()


def test_two_met_hours_must_be_adjacent_and_both_touch_the_episode() -> None:
    hours = pd.date_range(T(2, 0), periods=8, freq="1h", tz="UTC")
    facts = pd.DataFrame({"valid": True, "z_slope": 0.0, "z_end": 10.0}, index=hours)

    def met_at(*hs):
        f = facts.copy()
        for h in hs:
            f.loc[T(2, h), "z_slope"] = 10.0
        return sp.met_of(f), f

    m, f = met_at(1, 3)                                         # two met hours, not adjacent
    assert sp.keep(T(2, 0), T(2, 6), m, f) == (False, sp.NOT_IN_A_ROW)

    m, f = met_at(1, 2)                                         # adjacent
    assert sp.keep(T(2, 1), T(2, 2, 55), m, f) == (True, None)
    assert sp.keep(T(2, 1, 59), T(2, 2), m, f) == (True, None)  # touches 01:00 (01:00 + 60 min > 01:59) and 02:00
    # starts at 02:00: 01:00 + 60 min is not after the start, so 01:00 is not touched
    assert sp.keep(T(2, 2), T(2, 3, 30), m, f) == (False, sp.NOT_IN_A_ROW)
    # ends at 00:59: 01:00 is after the end, so only 00:00 is touched
    assert sp.keep(T(2, 0), T(2, 0, 59), m, f) == (False, sp.SLOPE_NEVER)
    assert sp.keep(T(2, 0), T(2, 1), m, f) == (False, sp.NOT_IN_A_ROW)
    assert sp.ROW == 2

    # no touched hour has a valid block
    invalid = f.assign(valid=False)
    assert sp.keep(T(2, 1), T(2, 2), sp.met_of(invalid), invalid) == (False, sp.NO_VALID_BLOCK)


def test_slope_alone_or_size_alone_is_not_met() -> None:
    hours = pd.date_range(T(3, 0), periods=4, freq="1h", tz="UTC")
    z_slope = pd.Series([10.0, 0.0, 10.0, -10.0], index=hours)
    z_end = pd.Series([0.0, 10.0, 10.0, -10.0], index=hours)
    valid = pd.Series([True, True, True, True], index=hours)
    assert sp.met(z_slope, z_end, valid).tolist() == [False, False, True, True]
    assert sp.met(z_slope, z_end, valid.where(hours != T(3, 2), False)).tolist() == [False, False, False, True]
    assert not sp.met(pd.Series(np.nan, index=hours), z_end, valid).any()

    def facts(slopes, ends):
        return pd.DataFrame({"valid": True, "z_slope": slopes, "z_end": ends}, index=hours)

    f = facts([10.0, 10.0, 10.0, 10.0], [0.0, 0.0, 0.0, 0.0])        # slope every hour, size never
    assert sp.keep(T(3, 0), T(3, 3), sp.met_of(f), f) == (False, sp.SIZE_NEVER)
    f = facts([0.0, 0.0, 0.0, 0.0], [10.0, 10.0, 10.0, 10.0])        # size every hour, slope never
    assert sp.keep(T(3, 0), T(3, 3), sp.met_of(f), f) == (False, sp.SLOPE_NEVER)
    f = facts([10.0, 0.0, 10.0, 0.0], [0.0, 10.0, 0.0, 10.0])        # both occur, never in the same hour
    assert sp.keep(T(3, 0), T(3, 3), sp.met_of(f), f) == (False, sp.NEVER_TOGETHER)


def test_exactly_lambda_is_not_beyond_it() -> None:
    assert sp.LAMBDA == 3.0
    hours = pd.date_range(T(4, 0), periods=5, freq="1h", tz="UTC")
    z_slope = pd.Series([3.0, -3.0, 4.0, 3.0 + 1e-9, -3.0 - 1e-9], index=hours)
    z_end = pd.Series([4.0, 4.0, 3.0, 4.0, -4.0], index=hours)
    valid = pd.Series(True, index=hours)
    assert sp.met(z_slope, z_end, valid).tolist() == [False, False, False, True, True]

    f = pd.DataFrame({"valid": True, "z_slope": [3.0, 3.0, 0.0, 0.0, 0.0], "z_end": [3.0, 3.0, 0.0, 0.0, 0.0]},
                     index=hours)
    assert sp.keep(T(4, 0), T(4, 1), sp.met_of(f), f) == (False, sp.SIZE_NEVER)


def test_clean_weeks_are_read_out_of_fold() -> None:
    idx = index(28)
    week = np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=7))
    hod = idx.hour
    r = base_residual(idx)
    # week 3: every day a ramp of 4 over 03:00 to 05:00; weeks 0 to 2: no residual at those hours at all
    for d in range(21, 28):
        r = r + ramp(idx, T(d, 3), 2, 4.0)
    r = np.where((week < 3) & ((hod == 3) | (hod == 4)), np.nan, r)
    frame = pair_frame(idx, r)
    fold = (T(23, 3), T(23, 4, 55))
    pair = Pair(found=[fold])
    raw = analyse(frame, [0, 1, 2, 3], detector=pair, counts={3: 1})

    # in sample (the tables of all four weeks), week 3's own ramps make up the 03:00 and 04:00 tables: hidden
    week3 = sp.hour_blocks(pair.residual(BOUND, frame[week == 3]), cadence=pd.Timedelta(minutes=5))
    all_weeks = {w: sp.hour_blocks(pair.residual(BOUND, frame[week == w]), cadence=pd.Timedelta(minutes=5))
                 for w in range(4)}
    in_sample = sp.whole_file_facts(week3, sp.clean_tables(all_weeks))
    assert sp.keep(*fold, sp.met_of(in_sample), in_sample)[0] is False

    # out of fold: week 3 is read by the tables of weeks 0 to 2, and its episode is kept
    by_week = {c["week"]: c for c in raw["clean"]}
    assert {k: v for k, v in by_week[3].items() if k != "start"} == {"week": 3, "stored": 1, "before": 1, "after": 1}
    assert [(c["before"], c["after"]) for c in raw["clean"] if c["week"] != 3] == [(0, 0)] * 3
    # each fold is calibrated on the other weeks only
    weeks = [pd.Timestamp(START + dt.timedelta(days=7 * w)) for w in range(4)]
    assert pair.calibrated == [[w for w in weeks if w != x] for x in weeks]


def test_labels_are_those_of_the_adr_047_rules() -> None:
    from tests.research.product import real_data_check as rdc

    assert sp.LABELS == rdc.VERDICTS
    assert sp.RULE_IDS == tuple(rule.id for rule in rdc.PAIR_RULES)

    idx = index(14)
    day = np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))
    gap = 1.0 + 0.1 * (day % 3)                                       # 1.0 / 1.1 / 1.2 by day: a day-to-day spread
    spans = [(T(7, 10), T(7, 12)), (T(8, 10), T(8, 12)), (T(9, 10), T(9, 12))]
    gap = gap + np.where((idx >= spans[0][0]) & (idx <= spans[0][1]), 2.0, 0.0)   # far from the same hours
    air = 20.0 + 0.0 * day
    canopy = air + gap
    canopy[(idx >= spans[2][0]) & (idx <= spans[2][1])] = np.nan                  # too few paired samples
    frame = pd.DataFrame({AIR: air, CANOPY: canopy}, index=idx)
    key = BOUND.binding_key
    site_episodes = [{"detector_id": rdc.PAIR_ID, "binding_key": key, "channel": CANOPY, "channels": [AIR, CANOPY],
                      "mode": "shadow", "onset_ts": a, "detected_ts": a, "end_ts": b, "is_ongoing": False,
                      "evidence": {}} for a, b in spans]
    detector_rows = [{"detector_id": rdc.PAIR_ID, "binding_key": key, "channels": [AIR, CANOPY], "state": "shadow",
                      "state_reason": None, "params": {}, "calibrated_from": None, "calibrated_to": None,
                      "clean_weeks_used": None}]
    records = rdc.measure_episodes(episodes=site_episodes, detector_rows=detector_rows, frame=frame,
                                   file_start=idx[0], file_end=idx[-1], alerts=[], mapping={})
    expected = [rdc.classify(rdc.PAIR_ID, r["measures"])[:2] for r in records]
    assert [v for v, _ in expected] == ["true", "false", "unclear"]      # the construction reaches three words

    labels = sp.labels_of(site_episodes=site_episodes, detector_rows=detector_rows, frame=frame,
                          file_start=idx[0], file_end=idx[-1], channels=[AIR, CANOPY])
    extra = stored(T(10, 10), T(10, 12))                                 # a stored episode no record labels
    other = stored(T(7, 10), T(7, 12), channels=(AIR,), source="stuck_tolerant")   # not the binding's
    raw = analyse(frame, [0, 1], stored=[stored(a, b) for a, b in spans] + [extra, other], labels=labels)
    got = by_start(raw)
    assert [(got[a]["verdict"], got[a]["rule"]) for a, _ in spans] == expected
    assert got[T(10, 10)]["verdict"] is None
    assert len(raw["episodes"]) == 4
    assert raw["label_mismatch"] == 1 and raw["labels_complete"] is False
    assert sp.labels_of(site_episodes=[], detector_rows=detector_rows, frame=frame, file_start=idx[0],
                        file_end=idx[-1], channels=[AIR, CANOPY]) == []


def test_each_verdict_word_is_reached_in_order() -> None:
    inputs = {"no_binding": True, "usable": False, "clean_counts_agree": False, "labels_complete": False,
              "true_total": 0, "true_dropped": 1, "cases_lost": ["R80"], "clean_before_sum": 1,
              "clean_after_sum": 1}
    steps = [
        (sp.NO_BINDING, {}),
        (sp.NOT_USABLE, {"no_binding": False}),
        (sp.NOT_COMPARABLE, {"usable": True}),
        (sp.NOT_COMPARABLE, {"clean_counts_agree": True}),       # labels still incomplete
        (sp.NO_LABELS, {"labels_complete": True}),
        (sp.TRUE_LOST, {"true_total": 2}),
        (sp.LOST_CASE, {"true_dropped": 0}),
        (sp.NO_GAIN, {"cases_lost": []}),
        (sp.GO, {"clean_after_sum": 0}),
    ]
    for word, change in steps:
        inputs.update(change)
        assert sp.verdict_of(**inputs) == word, (word, inputs)
    assert sp.verdict_of(**{**inputs, "clean_counts_agree": False}) == sp.NOT_COMPARABLE
    assert sp.verdict_of(**{**inputs, "clean_after_sum": 1, "clean_before_sum": 1}) == sp.NO_GAIN
    assert sp.verdict_of(**{**inputs, "clean_after_sum": None}) == sp.NO_GAIN
    assert set(sp.VERDICTS) == {w for w, _ in steps}

    # the words reached through build_report: no binding, and a binding whose params are not usable
    raw = sp.raw_base(channels=[AIR, CANOPY], bindings=1, file_start=T(0), file_end=T(13))
    assert report(raw, [])["verdict"] == sp.NO_BINDING
    frame, eps = three_faults()
    assert report(analyse(frame, [0, 1, 2, 3], stored=eps, params={"usable": False}), [])["verdict"] == sp.NOT_USABLE
    assert report(analyse(frame, [0, 1, 2], stored=eps), [])["verdict"] == sp.NOT_USABLE   # 3 < 4 clean weeks


def test_cases_lost_and_gained_follow_the_score_without_the_dropped_episodes() -> None:
    raw = sp.raw_base(channels=[AIR, CANOPY], bindings=1, file_start=T(0), file_end=T(27, 23, 55))
    e1, e2, e3 = stored(T(10, 6), T(10, 9)), stored(T(10, 12), T(10, 14)), stored(T(20, 6), T(20, 9))
    other = stored(T(20, 6), T(20, 9), channels=(AIR,), source="stuck_tolerant")
    raw.update(no_binding=False, usable=True, labels_complete=True, stored=[e1, e2, e3, other],
               week_starts=[T(0).to_pydatetime()], calibration_weeks=[0],
               clean=[{"week": 0, "stored": 0, "before": 0, "after": 0}],
               episodes=[{**e, "kept": k, "reason": r, "verdict": v, "rule": p}
                         for e, k, r, v, p in [(e1, True, None, "true", "P4"), (e2, False, sp.SIZE_NEVER, "false", "P3"),
                                               (e3, False, sp.NOT_IN_A_ROW, "true", "P4")]])
    cases = [
        case("R81", T(10, 6), T(10, 9), tol=(4, 6)),               # '1': e1 and e2 match today, e1 alone after
        case("R82", T(20, 6), T(20, 9), episodes="1+"),            # '1+': only e3 matches, and it is dropped
        case("R83", T(20, 6), T(20, 9), episodes="1+", kind="generated"),
        case("R84", T(20, 6), T(20, 9), episodes="1+", channels=("humidity",)),   # not the binding's channels
    ]
    rep = report(raw, cases)
    assert rep["cases_lost"] == ["R82"] and rep["cases_gained"] == ["R81"]
    entries = {c["id"]: c for c in rep["cases"]}
    assert set(entries) == {"R81", "R82"}
    assert entries["R81"] == {
        "id": "R81", "expected": "1", "before": 2, "kept": 1, "dropped": 1, "true_kept": 1, "true_dropped": 0,
        "false_kept": 0, "false_dropped": 1, "unclear_kept": 0, "unclear_dropped": 0, "result_before": score.FAIL,
        "result_after": score.PASS, "matched_before": 2, "matched_after": 1}
    assert (entries["R82"]["result_before"], entries["R82"]["result_after"]) == (score.PASS, score.FAIL)
    assert (entries["R82"]["matched_before"], entries["R82"]["matched_after"]) == (1, 0)
    assert rep["verdict"] == sp.TRUE_LOST
    assert rep["true_dropped"] == [{"week": 2, "length": "under_6_h", "reason": sp.NOT_IN_A_ROW}]
    assert rep["by_label"]["true"] == {"kept": 1, "dropped": 1} and rep["by_label_rule"]["P4"] == 2
    assert rep["drop_reasons"]["false"][sp.SIZE_NEVER] == 1

    # the stuck_tolerant episode on the same span stays in the score: only the dropped pair episode leaves
    assert len(sp.without(raw["stored"], [e3])) == 3 and other in sp.without(raw["stored"], [e3])


def test_report_is_counts_only() -> None:
    frame, eps = three_faults()
    labels = [{"onset": pd.Timestamp(RAMP[0]), "verdict": "false", "rule": "P3"},
              {"onset": pd.Timestamp(STEP[0]), "verdict": "true", "rule": "P4"},
              {"onset": pd.Timestamp(OFFSET[0]), "verdict": "unclear", "rule": "P5"}]
    raw = analyse(frame, [0, 1, 2, 3], stored=eps, labels=labels)
    assert raw["blocks"]["slope"].notna().any() and raw["facts"]["z_end"].notna().any()   # the raw holds levels
    rep = report(raw, [case("R85", *STEP)])
    sp.check_counts_only(rep)
    assert rep["episodes"] == {"total": 3, "kept": 1, "dropped": 2}
    assert rep["labels_complete"] is True and rep["clean_counts_agree"] is True
    assert rep["true_dropped"] == [{"week": 4, "length": "under_6_h", "reason": sp.NOT_IN_A_ROW}]
    assert rep["verdict"] == sp.TRUE_LOST
    assert [w["week"] for w in rep["clean_weeks"]] == [0, 1, 2, 3] and rep["calibration_weeks"] == [0, 1, 2, 3]
    assert [(w["week"], w["in_calibration"], w["before"]) for w in rep["weeks"]][-1] == (4, False, 3)
    text = json.dumps(rep)
    assert "slope" not in json.dumps(list(rep)) and "2026-" not in text

    slope = float(raw["blocks"]["slope"].dropna().iloc[0])
    z = float(raw["facts"]["z_end"].dropna().iloc[0])
    for where, value in [("episodes", {"total": 3, "kept": 1, "dropped": 2, "slope": slope}),
                         ("clean_weeks", [{**rep["clean_weeks"][0], "z_end": z}]),
                         ("true_dropped", [{**rep["true_dropped"][0], "start": STEP[0].isoformat()}])]:
        bad = copy.deepcopy(rep)
        bad[where] = value
        with pytest.raises(ValueError):
            sp.check_counts_only(bad)

    lines = sp.render_text(rep)
    assert lines[0].startswith(f"slope probe: verdict={rep['verdict']} rule=SL1 ")
    assert [ln.split()[0] for ln in lines[1:]] == (["case"] + ["true_dropped"] + ["reasons"] * 3
                                                    + ["clean_week"] * 4 + ["week"] * 5)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    def no_upload(*args, **kwargs):
        raise AssertionError("the command uploaded although it was blocked")

    monkeypatch.setattr(episodes, "run_upload", no_upload)
    monkeypatch.delenv(sp.run.TENANT_ENV, raising=False)
    out = tmp_path / "out"
    assert sp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(sp.run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert sp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(sp.run.TENANT_ENV, str(stand_in))
    assert sp.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / sp.REPORT_FILE).exists()


def test_probe_through_the_upload_returns_a_verdict_word(monkeypatch, tmp_path, capsys) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe(cases))
    rep = sp.build_report(result["probe"], cases, schema.load_types(), set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert rep["verdict"] in sp.VERDICTS
    sp.check_counts_only(rep)

    # fixture A (12 days) stores no clean week: handed its first Monday, the probe reads the frame and the label
    # tables through the product loaders and runs the real kind's residual, calibrate and detect (shape only)
    monkeypatch.setattr(sp.stuck_probe, "_week_starts",
                        lambda budget: [dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)])
    loaded = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe(cases))["probe"]
    assert loaded["no_binding"] is False and loaded["calibration_weeks"] == [0]
    assert loaded["channels"] == [AIR, CANOPY], "fixture A binds air and canopy temperature"
    assert loaded["blocks"]["valid"].any()
    rep2 = sp.build_report(loaded, cases, schema.load_types(), set_version=doc["set_version"],
                           cases_sha256="test", commit="test")
    assert rep2["verdict"] in sp.VERDICTS and rep2["verdict"] != sp.NO_BINDING
    sp.check_counts_only(rep2)

    # the command on the same result: one upload call with calibration and a probe, the report written outside
    calls: list[dict[str, Any]] = []

    def same_upload(path, **kwargs):
        calls.append({"path": str(path), **kwargs})
        return result

    monkeypatch.setattr(episodes, "run_upload", same_upload)
    monkeypatch.setenv(sp.run.TENANT_ENV, str(FIXTURE_A))
    assert sp.main(["--out-dir", str(tmp_path)]) == 0
    assert len(calls) == 1 and calls[0]["path"] == str(FIXTURE_A) and calls[0]["calibration"] is True
    assert callable(calls[0]["probe"])
    text = (tmp_path / sp.REPORT_FILE).read_text(encoding="utf-8")
    written = json.loads(text)
    assert text.endswith("}\n") and text.startswith("{\n \"rule\"")
    assert written["verdict"] in sp.VERDICTS and written["rule"] == sp.RULE
    assert capsys.readouterr().out.startswith(f"slope probe: verdict={written['verdict']} rule=SL1 ")


def test_choose_binding_needs_a_stored_row_and_with_several_the_case_channels() -> None:
    a = Bound("a|b", ("a", "b"))
    pair = Bound(f"{AIR}|{CANOPY}", (AIR, CANOPY))
    assert sp.choose_binding([a, pair], [], [AIR, CANOPY]) == (None, 0)
    assert sp.choose_binding([a, pair], ["a|b"], [AIR, CANOPY]) == (a, 1)
    assert sp.choose_binding([a, pair], ["a|b", pair.binding_key], [AIR, CANOPY]) == (pair, 2)
    assert sp.choose_binding([a, pair], ["a|b", pair.binding_key], ["x"]) == (None, 2)
    assert sp._case_channels([case(sp.PAIR_CASE_ID, T(0), T(1))]) == [AIR, CANOPY]
    assert sp.pair_detector().detector_id == sp.DETECTOR_ID
    assert sp.stored_week_counts({"week_counts": {"not a date": 1, T(0).isoformat(): 2}}) == {T(0).to_pydatetime(): 2}
    assert sp.stored_week_counts(None) == {}
