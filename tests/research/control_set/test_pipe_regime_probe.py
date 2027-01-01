"""Tests of the rule RP1 probe (ADR-101 section 11.13.6, ADR-119; T-RN-2).

No tenant file. Every frame lies on a 5-minute index from a Monday and is built by a closed formula, no random
generator: the air ``18 + 2 sin(2 pi h / 24)`` (h the UTC hour of day); the heating setpoint 1.0 above the air where
the test wants heat demanded and 3.0 below it where not (the stored margin of every pipe here is 0.5); the pipe 20.0
above the air when demanded and 2.0 above it when not, plus ``0.02 ((day % 5) - 2) + 0.01 (minute / 5)``, and the
steps a test names. The channel keys and the case ids (``R9x``; the event case is built under the module's
``EVENT_CASE_ID`` with the test's own period) are the test's own; no test asserts a verdict or any count for a case
of the real set, or a figure of a tenant file or of ``tests/research/results/``.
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

from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.models.site_detection.contracts import Bound, ChannelBinding
from tests.research.control_set import pipe_regime_probe as pr
from tests.research.control_set import regime_probe as rp
from tests.research.control_set import schema

PIPE, AIR, SP, OUT = "pipe_a", "air_in", "heat_sp", "out_t"
START = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)      # a Monday: week 0 of every frame starts here
MARGIN = 0.5
WARM, REST = 20.0, 2.0


def T(day: int, hour: int = 0, minute: int = 0) -> pd.Timestamp:
    return pd.Timestamp(START + dt.timedelta(days=day, hours=hour, minutes=minute))


def index(days: int) -> pd.DatetimeIndex:
    return pd.date_range(START, periods=days * 288, freq="5min", tz="UTC")


def days_of(idx: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))


def starts(n: int) -> list[dt.datetime]:
    return [START + dt.timedelta(days=7 * w) for w in range(n)]


def within(idx: pd.DatetimeIndex, day: int, lo_hour: int, hi_hour: int) -> np.ndarray:
    return (idx >= T(day, lo_hour)) & (idx < T(day, hi_hour))


def heating_frame(days: int, demanded: np.ndarray, *, level: np.ndarray | None = None) -> pd.DataFrame:
    """The pipe's frame: the air, the heating setpoint (demand where ``demanded``) and the pipe (``level`` above the
    air where given, else WARM when demanded and REST when not, plus the small closed-formula spread)."""
    idx = index(days)
    day = days_of(idx)
    hod = idx.hour + idx.minute / 60.0
    air = 18.0 + 2.0 * np.sin(2 * np.pi * hod / 24.0)
    spread = 0.02 * ((day % 5) - 2) + 0.01 * (idx.minute / 5.0)
    above = np.where(demanded, WARM, REST) if level is None else level
    return pd.DataFrame({AIR: air, SP: np.where(demanded, air + 1.0, air - 3.0), PIPE: air + above + spread},
                        index=idx)


def pipe(*, weeks: int = 5, setpoint: str | None = SP, outdoor: str | None = OUT, margin: float = MARGIN,
         key: str = PIPE) -> dict[str, Any]:
    return {"binding_key": key, "channel": key, "air": AIR, "setpoint": setpoint, "outdoor": outdoor,
            "margin": margin, "week_starts": starts(weeks)}


def arms_of(frame: pd.DataFrame, weeks: int = 5) -> tuple[pd.DataFrame, pd.Series, dict[str, Any]]:
    data, regime = pr.engine_frame(frame, pipe(weeks=weeks))
    return data, regime, pr.run_arms(data, starts(weeks))


def z_of(data: pd.DataFrame, arm: dict[str, Any]) -> np.ndarray:
    return pr.standardise_cells(data, arm["cells"]).to_numpy()


def overlaps(e: dict[str, Any], lo: Any, hi: Any) -> bool:
    return e["start"] <= hi and lo <= e["end"]


def case(cid: str, lo, hi, *, episodes: str = "0", channels=(PIPE,), kind: str = "real", tol=(2, 2)) -> dict[str, Any]:
    return {"id": cid, "kind": kind, "type": "statistical",
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": ["statistical"],
                         "period": {"start": pd.Timestamp(lo).isoformat(), "end": pd.Timestamp(hi).isoformat()},
                         "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]}}


def ep(lo, hi, *, ongoing: bool = False) -> dict[str, Any]:
    return {"start": pd.Timestamp(lo), "detected": pd.Timestamp(lo), "end": pd.Timestamp(hi), "ongoing": ongoing,
            "verdict": None, "rule": None}


def hand_arm(episodes=(), signs=None, *, usable: bool = True, splits=(24, 24), k: float = 2.0, window: float = 60.0,
             folds=()) -> dict[str, Any]:
    eps = list(episodes)
    return {"usable": usable, "window": window if usable else None, "k": k if usable else None, "cells": None,
            "splits_made": splits[0], "splits_possible": splits[1], "episodes": eps if usable else None,
            "signs": (list(signs) if signs is not None else [pr.ABOVE] * len(eps)) if usable else None,
            "folds": list(folds)}


def hand_pipe(arms: dict[str, Any], *, channel: str = PIPE) -> dict[str, Any]:
    return {"channel": channel, "air": AIR, "setpoint": SP, "outdoor": None, "week_starts": starts(5),
            "calibration_weeks": [0, 1, 2, 3, 4], "samples": {"demanded": 3, "not_demanded": 2, "unknown": 1},
            "event_hours": {"demanded": 1, "not_demanded": 0, "unknown": 0}, "silent_cases": ["R91"], "arms": arms}


FILE_END = T(48, 23, 55)


def hand_raw(pipes, *, start=T(0), end=FILE_END, no_binding: bool = False) -> dict[str, Any]:
    raw = pr.raw_base(file_start=start, file_end=end, stuck_rows=1)
    raw.update(no_binding=no_binding, pipes=list(pipes))
    return raw


def report(raw, cases) -> dict[str, Any]:
    return pr.build_report(raw, cases, set_version=0, cases_sha256="test", commit="test")


EVENT = case(pr.EVENT_CASE_ID, T(36), T(38), episodes="1")     # the test's own period under the module's event id


# ---------------------------------------------------------------------------
# the regime and the pipes
# ---------------------------------------------------------------------------


def test_the_regime_of_a_sample_is_the_heating_demand_definition_of_adr_055() -> None:
    idx = pd.date_range(START, periods=9, freq="5min", tz="UTC")
    nan = np.nan
    #                       0      1      2      3      4      5      6      7      8
    air = pd.Series([20.0, 20.0, 20.5, 20.0, 20.0, 20.5, 20.0, nan, 20.0], index=idx)
    setpoint = pd.Series([19.0, 21.0, 20.0, nan, nan, nan, nan, 10.0, nan], index=idx)
    outdoor = pd.Series([30.0, 10.0, 30.0, 21.0, 10.0, 21.0, nan, 30.0, 20.25], index=idx)
    words = pr.regime_of(air, setpoint, outdoor, MARGIN).tolist()
    assert words == [
        pr.NOT_DEMANDED,   # setpoint: air - setpoint = 1.0 > margin (the outdoor would say the same)
        pr.DEMANDED,       # setpoint: -1.0; the outdoor (10 below the air) is not read when the setpoint is finite
        pr.DEMANDED,       # setpoint: exactly the margin is demanded; the outdoor (9.5 above the air) is not read
        pr.NOT_DEMANDED,   # no setpoint: outdoor - air = 1.0 > margin
        pr.DEMANDED,       # no setpoint: outdoor - air = -10.0
        pr.DEMANDED,       # no setpoint: outdoor - air = 0.5, exactly the margin, is demanded
        pr.UNKNOWN,        # neither source finite
        pr.UNKNOWN,        # no air
        pr.DEMANDED,       # no setpoint: outdoor - air = 0.25 <= margin
    ]
    # a missing source (None) or an all-NaN column is a source without data
    only_outdoor = pr.regime_of(air, None, outdoor, MARGIN).tolist()
    assert only_outdoor[:3] == [pr.NOT_DEMANDED, pr.DEMANDED, pr.NOT_DEMANDED]      # the outdoor decides now
    assert pr.regime_of(air, pd.Series(np.nan, index=idx), outdoor, MARGIN).tolist() == only_outdoor
    assert set(pr.regime_of(air, None, None, MARGIN)) == {pr.UNKNOWN}
    # the stored margin is the one read: a wider margin turns sample 0 into demanded
    assert pr.regime_of(air, setpoint, outdoor, 1.5).tolist()[0] == pr.DEMANDED

    codes = pr.demand_code(pd.Series([pr.DEMANDED, pr.NOT_DEMANDED, pr.UNKNOWN], index=idx[:3]))
    assert codes.dtype == np.float64 and codes.index.equals(idx[:3])
    assert np.array_equal(codes.to_numpy(), [1.0, 0.0, np.nan], equal_nan=True)


def test_a_pipe_needs_a_stored_heating_rest_block_with_air_margin_and_one_demand_source() -> None:
    def row(hr: Any, weeks: int = 5) -> dict[str, Any]:
        return {"params": {"usable": True, "heating_rest": hr},
                "budget": {"week_counts": {s.isoformat(): 0 for s in starts(weeks)}}}

    good = {"air": AIR, "setpoint": SP, "outdoor": None, "margin": 0.4}
    bounds = [Bound(k, (k,), (AIR, SP)) for k in ("p_z", "p_a", "p_m", "p_none", "p_other")] + [Bound("p_empty", ())]
    bounds += [Bound(k, (k,)) for k in ("p_nohr", "p_list", "p_air", "p_m0", "p_mneg", "p_mnan", "p_minf", "p_mbool",
                                       "p_nosrc", "p_mstr")]
    rows = {
        "p_z": row(good),
        "p_a": row({**good, "setpoint": None, "outdoor": OUT}),          # the outdoor alone is a source
        "p_m": row({**good, "margin": 2}, weeks=3),
        "p_empty": row(good),                                           # a bound without a channel
        "p_nohr": {"params": {"usable": True}, "budget": {}},
        "p_list": row([AIR, SP]),
        "p_air": row({**good, "air": " "}),
        "p_m0": row({**good, "margin": 0.0}),
        "p_mneg": row({**good, "margin": -0.2}),
        "p_mnan": row({**good, "margin": float("nan")}),
        "p_minf": row({**good, "margin": float("inf")}),
        "p_mbool": row({**good, "margin": True}),
        "p_mstr": row({**good, "margin": "0.4"}),
        "p_nosrc": row({**good, "setpoint": None, "outdoor": None}),
        "p_stray": row(good),                                           # a row without a bound
        "p_other_key": row(good),                                       # p_other's row is under another key
    }
    found = pr.pipes_of(bounds, rows)
    assert [p["binding_key"] for p in found] == ["p_a", "p_m", "p_z"]                 # sorted by binding key
    by_key = {p["binding_key"]: p for p in found}
    assert by_key["p_z"] == {"binding_key": "p_z", "channel": "p_z", "air": AIR, "setpoint": SP, "outdoor": None,
                             "margin": 0.4, "week_starts": starts(5)}
    assert (by_key["p_a"]["setpoint"], by_key["p_a"]["outdoor"]) == (None, OUT)
    assert by_key["p_m"]["margin"] == 2.0 and by_key["p_m"]["week_starts"] == starts(3)

    # stuck_rows: the stored rows of channels the inventory calls pipes, whether or not they hold heating_rest
    def b(key: str, role: str, quantity: str) -> ChannelBinding:
        return ChannelBinding(key, role, quantity, "", "", "measured")

    bindings = [b("p_z", pr.PIPE_ROLE, pr.PIPE_QUANTITY), b("p_nohr", pr.PIPE_ROLE, pr.PIPE_QUANTITY),
                b("p_a", pr.PIPE_ROLE, "air_temperature"), b("p_m", "indoor_sensor", pr.PIPE_QUANTITY),
                b("p_gone", pr.PIPE_ROLE, pr.PIPE_QUANTITY)]
    assert pr.stuck_rows_of(bindings, rows) == 2
    assert pr.stuck_rows_of([], rows) == 0


# ---------------------------------------------------------------------------
# the split by regime
# ---------------------------------------------------------------------------


def test_the_demand_split_needs_both_regimes_in_enough_clean_weeks() -> None:
    assert SITE_DETECTOR_MIN_CLEAN_WEEKS == 4          # the constructions below count weeks against this
    idx = index(42)
    day = days_of(idx)
    after = day >= 35                                  # after the clean weeks both regimes occur, by day

    def split_counts(demanded: np.ndarray) -> tuple[dict[str, Any], np.ndarray, np.ndarray]:
        data, _, arms = arms_of(heating_frame(42, demanded))
        return arms[pr.PRIMARY_ARM], z_of(data, arms[pr.PRIMARY_ARM]), z_of(data, arms[pr.ARM_HOUR])

    # one regime only in the clean weeks
    one, z_one, z_hour = split_counts(np.where(after, day % 2 == 0, True))
    assert (one["splits_made"], one["splits_possible"]) == (0, 24)
    assert np.isfinite(z_one).all() and np.array_equal(z_one, z_hour)              # the hour arm's z

    # not demanded on one day a week in weeks 0-2 only: three weeks on that side
    few = np.where(after, day % 2 == 0, ~((day % 7 == 3) & (day < 21)))
    arm, z_few, z_hour = split_counts(few)
    assert arm["splits_made"] == 0 and np.array_equal(z_few, z_hour)

    # the same in weeks 0-3: four weeks on that side, the split is made at every hour
    four = np.where(after, day % 2 == 0, ~((day % 7 == 3) & (day < 28)))
    arm, z_four, z_hour = split_counts(four)
    assert arm["splits_made"] == 24 and not np.array_equal(z_four, z_hour)


def test_the_demand_split_is_made_whichever_regime_holds_most_of_an_hours_clean_samples() -> None:
    idx = index(35)
    day = days_of(idx)
    mostly_demanded = day % 7 <= 4                     # five days of seven
    mostly_resting = day % 7 <= 1                      # two days of seven
    for demanded in (mostly_demanded, mostly_resting):
        data, regime, arms = arms_of(heating_frame(35, demanded))
        arm = arms[pr.PRIMARY_ARM]
        assert (arm["splits_made"], arm["splits_possible"]) == (24, 24)
        cells = arm["cells"]
        z = z_of(data, arm)
        r = data["r"].to_numpy()
        hours = data.index.hour.to_numpy()
        is_demanded = (regime == pr.DEMANDED).to_numpy()
        assert is_demanded.any() and (~is_demanded).any()
        for h in (0, 7, 13, 23):
            split = cells["roots"][h]["split"]
            high, low = split["high"], split["low"]
            at = hours == h
            # the demanded samples take the engine's side 'high', the others its side 'low'
            assert np.array_equal(z[at & is_demanded], (r[at & is_demanded] - high["centre"]) / high["scale"])
            assert np.array_equal(z[at & ~is_demanded], (r[at & ~is_demanded] - low["centre"]) / low["scale"])
            assert high["centre"] == float(np.median(r[at & is_demanded]))
            assert high["centre"] > low["centre"] + WARM - REST - 1.0                 # warm when heat is demanded


def test_an_unknown_sample_stays_in_the_hour_cell() -> None:
    idx = index(42)
    day = days_of(idx)
    demanded = day % 2 == 0
    frame = heating_frame(42, demanded)
    unknown = idx.minute == 0                          # neither demand source at minute 0 of every hour
    frame.loc[unknown, SP] = np.nan
    frame.loc[unknown, PIPE] = frame.loc[unknown, AIR] + 50.0
    data, regime, arms = arms_of(frame)
    assert (regime[unknown] == pr.UNKNOWN).all() and (regime[~unknown] != pr.UNKNOWN).all()
    assert np.isnan(data[pr.DEMAND].to_numpy()[unknown]).all()

    arm = arms[pr.PRIMARY_ARM]
    assert arm["splits_made"] == 24
    clean = data.index < T(35)
    r = data["r"].to_numpy()
    hours = data.index.hour.to_numpy()
    z = z_of(data, arm)
    for h in (3, 12):
        root = arm["cells"]["roots"][h]
        split = root["split"]
        at = hours == h
        # at fit time an unknown sample is on neither side
        assert split["high"]["centre"] == float(np.median(r[clean & at & demanded & ~unknown]))
        assert split["low"]["centre"] == float(np.median(r[clean & at & ~demanded & ~unknown]))
        # at detection it takes the hour's cell
        rows = at & unknown & ~clean
        assert rows.sum() == 7
        assert np.array_equal(z[rows], (r[rows] - root["centre"]) / root["scale"])
        assert root["centre"] != split["high"]["centre"] and root["centre"] != split["low"]["centre"]


def test_a_pipe_cold_while_heat_is_demanded_is_an_episode_below_and_a_warm_pipe_at_rest_hours_is_not_hidden() -> None:
    idx = index(42)
    day = days_of(idx)
    demanded = day % 2 == 0                            # days 36 and 38 demanded, 37 and 39 not
    level = np.where(demanded, WARM, REST)
    cold = within(idx, 36, 8, 14)                      # demanded, the pipe near the air
    level = np.where(cold, REST, level)
    warm = within(idx, 39, 8, 14)                      # not demanded, the pipe warm
    level = np.where(warm, WARM, level)
    data, regime, arms = arms_of(heating_frame(42, demanded, level=level))
    assert (regime[cold] == pr.DEMANDED).all() and (regime[warm] == pr.NOT_DEMANDED).all()

    arm = arms[pr.PRIMARY_ARM]
    assert arm["usable"] is True and arm["splits_made"] == 24
    eps = arm["episodes"]
    signs = dict(zip(range(len(eps)), arm["signs"], strict=True))
    at_cold = [i for i, e in enumerate(eps) if overlaps(e, T(36, 8), T(36, 14))]
    at_warm = [i for i, e in enumerate(eps) if overlaps(e, T(39, 8), T(39, 14))]
    assert at_cold and all(signs[i] == pr.BELOW for i in at_cold)
    assert at_warm and all(signs[i] == pr.ABOVE for i in at_warm)
    # the same pipe level as the cold stretch, in a not-demanded stretch, is its normal: no episode
    assert not any(overlaps(e, T(37, 8), T(37, 14)) for e in eps)
    assert not any(overlaps(e, T(38, 8), T(38, 14)) for e in eps)                 # a normal demanded day
    # the sign is the mean of the arm's finite z inside the closed span
    z = pr.standardise_cells(data, arm["cells"])
    for i in at_cold + at_warm:
        inside = z[(z.index >= eps[i]["start"]) & (z.index <= eps[i]["end"])]
        assert (inside.mean() < 0) == (signs[i] == pr.BELOW)
    assert pr.sign_of(z, (T(36, 9), T(36, 12))) == pr.BELOW
    assert pr.sign_of(pd.Series([np.nan], index=pd.DatetimeIndex([T(1)])), (T(0), T(2))) == pr.ABOVE


# ---------------------------------------------------------------------------
# place, engine, verdict, report
# ---------------------------------------------------------------------------


def test_episodes_are_placed_by_time_in_the_event_in_a_silent_case_or_elsewhere() -> None:
    cases = [
        EVENT,                                                          # days 36-38
        case("R91", T(20), T(22)),                                      # silent, names the pipe
        case("R92", T(25), T(27), channels=("other_pipe",)),            # silent, another channel
        case("R93", T(30), T(31), kind="generated"),                    # not real
        case("R94", T(32), T(33), episodes="1"),                        # expects an episode
        case("R95", T(47), T(48)),                                      # silent, near the file's end
        case("R96", T(37), T(37, 12)),                                  # silent, inside the event's period
    ]
    end = FILE_END
    assert pr.place_of(ep(T(36, 5), T(36, 9)), cases, PIPE, end) == pr.IN_EVENT
    assert pr.place_of(ep(T(37, 1), T(37, 2)), cases, PIPE, end) == pr.IN_EVENT       # the event decides first
    assert pr.place_of(ep(T(35), T(36)), cases, PIPE, end) == pr.IN_EVENT              # closed: touching counts
    assert pr.place_of(ep(T(21), T(23)), cases, PIPE, end) == pr.IN_SILENT_CASE
    assert pr.place_of((T(19), T(20)), cases, PIPE, end) == pr.IN_SILENT_CASE          # a (start, end) pair
    assert pr.place_of(ep(T(26), T(26, 5)), cases, PIPE, end) == pr.ELSEWHERE         # R92 does not name the pipe
    assert pr.place_of(ep(T(26), T(26, 5)), cases, "other_pipe", end) == pr.IN_SILENT_CASE
    assert pr.place_of(ep(T(30, 5), T(30, 6)), cases, PIPE, end) == pr.ELSEWHERE      # generated
    assert pr.place_of(ep(T(32, 5), T(32, 6)), cases, PIPE, end) == pr.ELSEWHERE      # expects '1'
    # the tolerance hours are not part of the expected period
    assert pr.place_of(ep(T(19, 23), T(19, 23, 55)), cases, PIPE, end) == pr.ELSEWHERE
    assert pr.place_of(ep(T(38, 1), T(38, 2)), cases, PIPE, end) == pr.ELSEWHERE
    # an ongoing episode ends at the file's last timestamp
    assert pr.place_of(ep(T(46), T(46, 1), ongoing=True), cases, PIPE, end) == pr.IN_SILENT_CASE
    assert pr.place_of(ep(T(46), T(46, 1)), cases, PIPE, end) == pr.ELSEWHERE

    eps = [ep(T(36, 5), T(36, 9)), ep(T(37, 1), T(37, 2)), ep(T(21), T(23)), ep(T(26), T(26, 5)),
           ep(T(46), T(46, 1), ongoing=True)]
    signs = [pr.BELOW, pr.ABOVE, pr.ABOVE, pr.BELOW, pr.ABOVE]
    raw = hand_raw([hand_pipe({pr.ARM_HOUR: hand_arm([]), pr.PRIMARY_ARM: hand_arm(eps, signs)})])
    arm = next(a for a in report(raw, cases)["pipes"][0]["arms"] if a["arm"] == pr.PRIMARY_ARM)
    assert arm["episodes"] == 5
    assert arm["by_place"] == {"in_event": 2, "in_silent_case": 2, "elsewhere": 1}
    assert arm["by_sign"] == {"below": 2, "above": 3}
    assert arm["event_by_sign"] == {"below": 1, "above": 1}
    assert arm["silent_case_ids"] == ["R91", "R95", "R96"]       # R96 overlapped, though the event placed it


def test_the_engine_is_the_pair_probes() -> None:
    for name in ("fit_cells", "standardise_cells", "splits_of", "choose_rule", "detect_spans", "run_arm"):
        assert getattr(pr, name) is getattr(rp, name), name
    assert (pr.LOWER, pr.EQUAL, pr.HIGHER) == (rp.LOWER, rp.EQUAL, rp.HIGHER)
    assert pr.LOWER is rp.LOWER


def test_each_verdict_word_is_reached_in_order() -> None:
    inputs: dict[str, Any] = {"no_binding": True, "splits_made": [0, None], "usable": [False, False],
                              "in_silent_case": [1, None], "in_event": [0, None]}
    steps = [
        (pr.NO_BINDING, {}),
        (pr.NO_SPLIT, {"no_binding": False}),
        (pr.NOT_USABLE, {"splits_made": [0, 3]}),
        (pr.SILENT_CASE_HIT, {"usable": [False, True]}),
        (pr.NO_SIGNAL, {"in_silent_case": [0, None]}),
        (pr.GO, {"in_event": [0, 2]}),
    ]
    for word, change in steps:
        inputs.update(change)
        assert pr.verdict_of(**inputs) == word, (word, inputs)
    assert pr.VERDICTS == tuple(w for w, _ in steps)
    assert pr.verdict_of(**{**inputs, "in_silent_case": [0, 1]}) == pr.SILENT_CASE_HIT   # read before no_signal
    assert pr.verdict_of(**{**inputs, "splits_made": []}) == pr.NO_SPLIT

    # through build_report, on the arm hour_demand only
    cases = [EVENT, case("R91", T(20), T(22))]
    in_event, in_silent, elsewhere = ep(T(36, 5), T(36, 9)), ep(T(21), T(22)), ep(T(10), T(11))

    def one(primary: dict[str, Any], hour: dict[str, Any] | None = None, **kw: Any) -> str:
        return report(hand_raw([hand_pipe({pr.ARM_HOUR: hour or hand_arm([in_event]),
                                           pr.PRIMARY_ARM: primary})], **kw), cases)["verdict"]

    assert report(pr.raw_base(file_start=T(0), file_end=FILE_END), cases)["verdict"] == pr.NO_BINDING
    assert one(hand_arm([in_event]), start=None) == pr.NO_BINDING                          # no file span
    assert report(hand_raw([hand_pipe({})], no_binding=True), cases)["verdict"] == pr.NO_BINDING   # no clean week
    assert one(hand_arm([in_event], splits=(0, 24))) == pr.NO_SPLIT
    assert one(hand_arm(usable=False)) == pr.NOT_USABLE
    assert one(hand_arm([in_event, in_silent])) == pr.SILENT_CASE_HIT
    assert one(hand_arm([elsewhere]), hour=hand_arm([in_silent])) == pr.NO_SIGNAL            # the hour arm decides nothing
    assert one(hand_arm([elsewhere, in_event])) == pr.GO
    # over all pipes: a split at one pipe and an event episode at another
    two = hand_raw([hand_pipe({pr.ARM_HOUR: hand_arm(), pr.PRIMARY_ARM: hand_arm(splits=(0, 24))}),
                    hand_pipe({pr.ARM_HOUR: hand_arm(), pr.PRIMARY_ARM: hand_arm([in_event])}, channel="pipe_b")])
    assert report(two, cases)["verdict"] == pr.GO


def test_report_is_counts_only() -> None:
    idx = index(49)
    day = days_of(idx)
    demanded = day % 2 == 0
    level = np.where(within(idx, 44, 8, 14), REST, np.where(demanded, WARM, REST))   # cold while demanded
    frame = heating_frame(49, demanded, level=level)
    frame[OUT] = np.nan                                                    # an all-NaN source
    frame.loc[within(idx, 47, 0, 2), SP] = np.nan                          # two unknown hours
    frame = pd.concat([frame, frame.iloc[:3]])                             # duplicated timestamps: the first kept
    cases = [case(pr.EVENT_CASE_ID, T(44), T(46), episodes="1"), case("R91", T(20), T(22)),
             case("R92", T(25), T(27), channels=("other",))]
    pipes = [pipe(weeks=6), pipe(key="pipe_b", weeks=0)]
    raw = pr.analyse({PIPE: frame, "pipe_b": None}, pipes=pipes, cases=cases, file_start=idx[0], file_end=idx[-1],
                     stuck_rows=3)
    assert raw["no_binding"] is False
    held = raw["pipes"][0]
    assert held["arms"][pr.PRIMARY_ARM]["k"] > 0.0                         # the raw holds levels

    rep = report(raw, cases)
    pr.check_counts_only(rep)
    assert list(rep) == ["rule", "set_version", "cases_sha256", "commit", "verdict", "primary_arm", "event_case",
                         "stuck_rows", "pipes"]
    assert (rep["rule"], rep["primary_arm"], rep["event_case"], rep["stuck_rows"]) == ("RP1", "hour_demand", "R14", 3)
    assert rep["verdict"] in pr.VERDICTS and rep["verdict"] != pr.NO_BINDING
    first, second = rep["pipes"]
    assert list(first) == ["channel", "air", "setpoint", "outdoor", "calibration_weeks", "samples", "event_hours",
                           "silent_cases", "arms"]
    assert (first["channel"], first["air"], first["setpoint"], first["outdoor"]) == (PIPE, AIR, SP, OUT)
    assert first["calibration_weeks"] == [0, 1, 2, 3, 4, 5]
    assert first["samples"] == {"demanded": int(demanded.sum()), "not_demanded": int((~demanded).sum()) - 24,
                                "unknown": 24}
    assert first["event_hours"] == {"demanded": 24, "not_demanded": 24, "unknown": 0}       # days 44 and 45
    assert first["silent_cases"] == ["R91"]
    hour, primary = first["arms"]
    assert [hour["arm"], primary["arm"]] == ["hour", "hour_demand"]
    assert list(primary) == ["arm", "usable", "window", "k_against_hour", "splits_made", "splits_possible",
                             "episodes", "by_place", "by_sign", "event_by_sign", "silent_case_ids", "clean_weeks",
                             "clean_fold_sum", "budget_met"]
    assert primary["usable"] is True and primary["window"] in ("w60", "w180", "w360")
    assert primary["splits_made"] == 24 and primary["event_by_sign"]["below"] >= 1
    assert [w["week"] for w in primary["clean_weeks"]] == [0, 1, 2, 3, 4, 5]
    assert all(type(w["fold"]) is int for w in primary["clean_weeks"])
    assert primary["clean_fold_sum"] == sum(w["fold"] for w in primary["clean_weeks"])
    assert isinstance(primary["budget_met"], bool)
    # a pipe without a clean week: the rule was not run, its figures are None
    assert second["calibration_weeks"] == [] and second["samples"] == {"demanded": 0, "not_demanded": 0, "unknown": 0}
    for a in second["arms"]:
        assert a["usable"] is False and a["splits_made"] is None and a["episodes"] is None
        assert a["by_place"] is None and a["clean_fold_sum"] is None and a["budget_met"] is None
    text = json.dumps(rep)
    assert "2026-" not in text and "margin" not in text and "centre" not in text

    for where, value in [("margin", float(MARGIN)), ("k", float(held["arms"][pr.PRIMARY_ARM]["k"])),
                         ("start", T(36, 8).isoformat())]:
        bad = copy.deepcopy(rep)
        bad["pipes"][0]["arms"][1][where] = value
        with pytest.raises(ValueError):
            pr.check_counts_only(bad)

    lines = pr.render_text(rep)
    assert lines[0].startswith(f"pipe regime probe: verdict={rep['verdict']} rule=RP1 arm=hour_demand pipes=2 ")
    assert f"{PIPE}:splits=24," in lines[0]
    assert [ln.split()[0] for ln in lines[1:]] == ["arm"] * 4 + ["event"] * 2 + ["samples"] * 2


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    def no_upload(*args, **kwargs):
        raise AssertionError("the command uploaded although it was blocked")

    monkeypatch.setattr(episodes, "run_upload", no_upload)
    monkeypatch.delenv(pr.run.TENANT_ENV, raising=False)
    out = tmp_path / "out"
    assert pr.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(pr.run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert pr.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(pr.run.TENANT_ENV, str(stand_in))
    assert pr.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / pr.REPORT_FILE).exists()


def test_probe_through_the_upload_returns_a_verdict_word(monkeypatch, tmp_path, capsys) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=pr.make_probe(cases))
    rep = pr.build_report(result["probe"], cases, set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert rep["verdict"] in pr.VERDICTS                      # no_binding accepted; no count asserted
    pr.check_counts_only(rep)

    # the command on the same result: one upload call with calibration and a probe, the report written outside
    calls: list[dict[str, Any]] = []

    def same_upload(path, **kwargs):
        calls.append({"path": str(path), **kwargs})
        return result

    monkeypatch.setattr(episodes, "run_upload", same_upload)
    monkeypatch.setenv(pr.run.TENANT_ENV, str(FIXTURE_A))
    assert pr.main(["--out-dir", str(tmp_path)]) == 0
    assert len(calls) == 1 and calls[0]["path"] == str(FIXTURE_A) and calls[0]["calibration"] is True
    assert callable(calls[0]["probe"])
    text = (tmp_path / pr.REPORT_FILE).read_text(encoding="utf-8")
    written = json.loads(text)
    assert text.endswith("}\n") and text.startswith("{\n \"rule\"")
    assert written["verdict"] in pr.VERDICTS and written["rule"] == pr.RULE
    assert capsys.readouterr().out.startswith(f"pipe regime probe: verdict={written['verdict']} rule=RP1 ")
