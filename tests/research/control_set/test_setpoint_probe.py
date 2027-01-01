"""Tests for the probe of the setpoint rule D24 (ADR-101 sections 11.8.4, 11.8.5; task T-SP-1).

No tenant data. Frames are on a 5-minute index built by closed formulas (no random
generator). Case ids of the hand-built cases are not ids of the real set (``T14``,
``W02``, ``N11``..``N13``), so no test asserts anything about a real case. One test
runs the probe through the real upload of fixture A and asserts only that the
report carries one of the seven verdict words.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from tests.research.control_set import schema, score
from tests.research.control_set import setpoint_probe as sp

ORIGIN = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)   # a Monday
STEP = dt.timedelta(minutes=5)
PER_DAY = 288
DAY = dt.timedelta(days=1)
WEEK = dt.timedelta(days=7)
AIR = "temperature"
SETPOINT = "calculated_heating_temp"

TARGET = "T14"
WINDOW_IDS = ("W02", "N11", "N12", "N13")
NORMAL_IDS = ("N11", "N12", "N13")


# ---------------------------------------------------------------------------
# closed-formula frames
# ---------------------------------------------------------------------------


def index(days: int, start: dt.datetime = ORIGIN) -> pd.DatetimeIndex:
    return pd.date_range(start, periods=days * PER_DAY, freq="5min", tz="UTC")


def setpoint_of(i: int) -> float:
    """18 at night, 20 from 06:00 to 18:00."""
    hour = (i % PER_DAY) / 12.0
    return 20.0 if 6.0 <= hour < 18.0 else 18.0


def jitter(i: int) -> float:
    return 0.2 * math.sin(2.0 * math.pi * i / 37.0)


def lagging_frame(days: int, shortfall: tuple[dt.datetime, dt.timedelta, float] | None = None) -> pd.DataFrame:
    """The air follows the setpoint two hours late each morning and evening; a shortfall puts it ``depth`` below."""
    idx = index(days)
    sp_values = np.array([setpoint_of(i) for i in range(len(idx))])
    air = np.array([setpoint_of(i - 24) + jitter(i) for i in range(len(idx))])
    if shortfall is not None:
        start, length, depth = shortfall
        inside = (idx >= start) & (idx < start + length)
        air[inside] = sp_values[inside] - depth + np.array([jitter(i) for i in np.flatnonzero(inside)])
    return pd.DataFrame({AIR: air, SETPOINT: sp_values}, index=idx)


def sine_frame(days: int, *, air_base: float, amplitudes: list[float], setpoint: float = 20.0) -> pd.DataFrame:
    """Air = ``air_base - a_week * sin(2 pi t / day)``, the amplitude per week from ``amplitudes``."""
    idx = index(days)
    week = np.arange(len(idx)) // (7 * PER_DAY)
    amp = np.array([amplitudes[min(w, len(amplitudes) - 1)] for w in week])
    air = air_base - amp * np.sin(2.0 * math.pi * np.arange(len(idx)) / PER_DAY)
    return pd.DataFrame({AIR: air, SETPOINT: np.full(len(idx), setpoint)}, index=idx)


def a_case(cid: str, start: dt.datetime, end: dt.datetime, *, episodes: str = "0",
           count_types: tuple[str, ...] = ("*",), tol: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    period = {"start": start.isoformat(), "end": end.isoformat()}
    return {
        "id": cid, "kind": "real", "type": "setpoint_not_reached", "title": "hand-built",
        "channels": [AIR], "period": dict(period),
        "expected": {"episodes": episodes, "channels": [AIR], "silent_channels": [SETPOINT],
                     "count_types": list(count_types), "period": dict(period),
                     "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
        "note": "", "chart_panels": [[AIR]], "generated": None,
    }


def hand_cases(target_start: dt.datetime, target_end: dt.datetime) -> list[dict[str, Any]]:
    """A target case of type setpoint_not_reached and four windows, each a week after the file's first."""
    out = [a_case(TARGET, target_start, target_end, episodes="1", count_types=(sp.SOURCE,), tol=(48, 48))]
    for n, cid in enumerate(WINDOW_IDS):
        lo = ORIGIN + (5 + n) * WEEK
        out.append(a_case(cid, lo, lo + WEEK))
    return out


def report_of(raw: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, Any]:
    return sp.build_report(raw, cases, schema.load_types(), set_version=3, cases_sha256="abc", commit="def",
                           target_id=TARGET, window_ids=WINDOW_IDS, normal_ids=NORMAL_IDS)


# ---------------------------------------------------------------------------
# the statistic
# ---------------------------------------------------------------------------


def test_deficit24_is_the_trailing_day_mean_and_needs_half_a_day() -> None:
    idx = index(3)
    values = np.array([1.0 + 0.1 * (i % 7) + 0.01 * (i % 11) for i in range(len(idx))])
    series = pd.Series(values, index=idx)
    need = sp.min_samples_for(300.0)
    assert need == math.ceil(0.5 * 86400 / 300) == 144
    d24 = sp.deficit24(series, need)

    # Half a day: 143 samples are not enough, 144 are.
    assert d24.iloc[:143].isna().all()
    assert d24.iloc[143] == pytest.approx(values[:144].mean())
    # A full day: (t - 24 h, t], so the sample exactly 24 h before t is out and t itself is in.
    t = 400
    assert idx[t] - idx[t - PER_DAY] == DAY
    assert d24.iloc[t] == pytest.approx(values[t - PER_DAY + 1:t + 1].mean())
    assert d24.iloc[t] != pytest.approx(values[t - PER_DAY:t + 1].mean(), abs=1e-9)
    assert d24.iloc[t] != pytest.approx(values[t - PER_DAY + 1:t].mean(), abs=1e-9)

    # A hole: a window with fewer than half a day of samples is not defined.
    holed = series.drop(idx[300:560])
    h24 = sp.deficit24(holed, need)
    assert math.isnan(h24.loc[idx[560]])            # 26 + 1 samples in its day
    assert not math.isnan(h24.loc[idx[299]])
    assert sp.deficit24(series, None).isna().all()

    # deficit = setpoint - air, only where both are finite.
    frame = pd.DataFrame({AIR: 18.0 + 0.0 * values, SETPOINT: 18.0 + values}, index=idx)
    frame.iloc[5, 0] = np.nan
    frame.iloc[6, 1] = np.inf
    d = sp.deficit(frame, AIR, SETPOINT)
    assert len(d) == len(idx) - 2 and idx[5] not in d.index and idx[6] not in d.index
    assert d.iloc[0] == pytest.approx(values[0])
    # A week frame starts with no history: its first half day is undefined again.
    week1 = sp.stuck_probe.week_frame(frame, ORIGIN + DAY)
    assert sp.deficit24(sp.deficit(week1, AIR, SETPOINT), need).iloc[:143].isna().all()


def test_threshold_is_the_largest_clean_day_and_never_below_the_noise_floor() -> None:
    from src.models.site_detection.light_level import noise_floor

    weeks = [ORIGIN, ORIGIN + WEEK]
    # Peak wins: the air swings around the setpoint, more in the second week.
    frame = sine_frame(14, air_base=20.0, amplitudes=[1.5, 3.0])
    cal = sp.calibrate(frame, AIR, SETPOINT, weeks)
    assert cal["usable"] is True
    assert cal["cadence"] == 300.0 and cal["min_samples"] == 144
    per_week = [sp.deficit24(sp.deficit(sp.stuck_probe.week_frame(frame, w), AIR, SETPOINT), 144).max()
                for w in weeks]
    assert cal["peak"] == pytest.approx(max(per_week)) == pytest.approx(per_week[1])
    # Each week by itself: the whole two weeks in one frame would give a lower largest value.
    joint = sp.deficit24(sp.deficit(frame, AIR, SETPOINT), 144).max()
    assert cal["peak"] > joint + 0.1
    robust_std, step = noise_floor([frame[AIR].to_numpy()[:2016], frame[AIR].to_numpy()[2016:]])
    assert cal["noise"] == pytest.approx(max(robust_std, step)) and 0.0 < cal["noise"] < cal["peak"]
    assert cal["threshold"] == cal["peak"]

    # Noise wins: the air is always above the setpoint, so every deficit24 is negative.
    warm = sine_frame(14, air_base=22.0, amplitudes=[0.5])
    cal = sp.calibrate(warm, AIR, SETPOINT, weeks)
    assert cal["usable"] is True and cal["peak"] < 0.0 < cal["noise"]
    assert cal["threshold"] == cal["noise"]

    # Not usable: no defined window, or a noise floor of 0.
    assert sp.calibrate(frame, AIR, SETPOINT, [ORIGIN + 10 * WEEK])["usable"] is False
    flat = pd.DataFrame({AIR: np.full(PER_DAY * 7, 17.0), SETPOINT: np.full(PER_DAY * 7, 18.0)}, index=index(7))
    cal = sp.calibrate(flat, AIR, SETPOINT, [ORIGIN])
    assert cal["noise"] == 0.0 and cal["peak"] == pytest.approx(1.0)
    assert cal["usable"] is False and cal["threshold"] is None


def test_a_shortfall_of_several_days_is_one_episode_and_a_cold_morning_is_none() -> None:
    stretch = ORIGIN + 22 * DAY + dt.timedelta(hours=9)
    length = dt.timedelta(days=4)
    frame = lagging_frame(35, shortfall=(stretch, length, 5.0))
    # The mornings are cold: the air is 2 degrees below the setpoint for two hours each day.
    morning = sp.deficit(frame, AIR, SETPOINT).loc[ORIGIN + dt.timedelta(hours=6, minutes=30)]
    assert morning > 1.5
    raw = sp.analyse(frame, air=AIR, setpoint=SETPOINT, setpoint_channels=1, week_starts=[ORIGIN, ORIGIN + WEEK],
                     file_start=frame.index[0], file_end=frame.index[-1])
    assert raw["no_binding"] is False and raw["usable"] is True
    assert raw["threshold"] < 1.0 < morning                 # a cold morning is far above the threshold itself
    assert len(raw["episodes"]) == 1, raw["episodes"]
    episode = raw["episodes"][0]
    start, end = dt.datetime.fromisoformat(episode["start"]), dt.datetime.fromisoformat(episode["end"])
    assert stretch <= start <= stretch + DAY
    assert stretch + length <= end <= stretch + length + DAY
    assert episode["channels"] == [AIR] and episode["sources"] == [sp.SOURCE]
    # Nothing is flagged outside the shortfall and its trailing day.
    assert all(stretch <= t <= stretch + length + DAY for t in raw["flagged"])
    by_week = {w["week"]: w for w in raw["weeks"]}
    assert sorted(by_week) == [0, 1, 2, 3, 4]
    assert by_week[0]["in_calibration"] and by_week[1]["in_calibration"] and not by_week[2]["in_calibration"]
    assert sum(w["flagged_samples"] for w in raw["weeks"]) == len(raw["flagged"]) > 0
    assert by_week[0]["flagged_samples"] == by_week[1]["flagged_samples"] == by_week[2]["flagged_samples"] == 0


def run_of(start: dt.datetime, n: int) -> list[pd.Timestamp]:
    return [pd.Timestamp(start + k * STEP) for k in range(n)]


def test_flagged_samples_less_than_a_day_apart_are_one_episode_and_a_day_apart_are_two() -> None:
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES as gap

    assert sp.RULE == "D24a"
    # Rule D24a: the merge gap is the rule's own window.
    e = run_of(ORIGIN, 13)                                              # 00:00 .. 01:00
    f = run_of(e[-1] + dt.timedelta(hours=23, minutes=55), 13)           # 23 h 55 min later: merges
    g = run_of(f[-1] + DAY, 13)                                          # exactly 24 h later: splits
    assert f[0] - e[-1] < DAY and g[0] - f[-1] == DAY
    runs = sp.merged_runs(e + f + g)
    assert runs == [(e[0], f[-1]), (g[0], g[-1])]
    episodes = [sp.rule_episode(AIR, s, t) for s, t in runs]
    assert episodes[0] == {"channels": [AIR], "start": e[0].isoformat(), "end": f[-1].isoformat(),
                           "sources": [sp.SOURCE]}
    assert sp.merged_runs([]) == [] and sp.site_gap_runs([]) == []
    # At the site gap the same samples are three episodes.
    assert sp.site_gap_runs(e + f + g) == [(e[0], e[-1]), (f[0], f[-1]), (g[0], g[-1])]

    # site_gap_runs still splits at SITE_DETECTOR_EPISODE_GAP_MINUTES; D24a merges all of these.
    a = run_of(ORIGIN, 25)                                              # 00:00 .. 02:00
    b = run_of(a[-1] + dt.timedelta(minutes=gap - 5), 13)                # within the hour: merges
    c = run_of(b[-1] + dt.timedelta(minutes=gap), 13)                    # exactly the gap: splits
    d = run_of(c[-1] + dt.timedelta(minutes=gap + 120), 3)               # longer: splits
    assert sp.site_gap_runs(a + b + c + d) == [(a[0], b[-1]), (c[0], c[-1]), (d[0], d[-1])]
    assert sp.merged_runs(a + b + c + d) == [(a[0], d[-1])]

    # The gap counts of the report read the same flagged samples inside the target's period.
    case = a_case(TARGET, ORIGIN, ORIGIN + DAY)
    gaps = sp.gaps_in_period(a + b + c + d, 300.0, case)
    assert gaps == {"under_60_min": 1, "60_to_360_min": 2, "360_min_to_1_day": 0, "over_1_day": 0}
    assert sp.gaps_in_period(a + b, None, case) == dict.fromkeys(sp.GAP_BANDS, 0)
    assert [sp.gap_band(m) for m in (59, 60, 359, 360, 1439, 1440)] == [
        "under_60_min", "60_to_360_min", "60_to_360_min", "360_min_to_1_day", "360_min_to_1_day", "over_1_day"]


def without(frame: pd.DataFrame, *holes: tuple[dt.datetime, dt.timedelta]) -> pd.DataFrame:
    """``frame`` with the samples of each ``[start, start + length)`` removed (missing, not unflagged)."""
    keep = np.ones(len(frame), dtype=bool)
    for start, length in holes:
        keep &= ~((frame.index >= start) & (frame.index < start + length))
    return frame[keep]


def cold_spell(frame: pd.DataFrame, start: dt.datetime, length: dt.timedelta, depth: float) -> pd.DataFrame:
    """``frame`` with the air ``depth`` below the setpoint over ``[start, start + length)``."""
    out = frame.copy()
    inside = (out.index >= start) & (out.index < start + length)
    out.loc[inside, AIR] = out.loc[inside, SETPOINT] - depth + np.array([jitter(i) for i in np.flatnonzero(inside)])
    return out


def test_a_shortfall_with_missing_hours_is_one_episode_under_d24a_and_pieces_at_the_site_gap() -> None:
    stretch = ORIGIN + 22 * DAY + dt.timedelta(hours=9)
    length = dt.timedelta(days=4)
    two_hours = (stretch + DAY + dt.timedelta(hours=12), dt.timedelta(hours=2))
    five_hours = (stretch + 2 * DAY + dt.timedelta(hours=12), dt.timedelta(hours=5))
    full = lagging_frame(35, shortfall=(stretch, length, 5.0))
    frame = without(full, two_hours, five_hours)
    assert len(frame) == len(full) - 24 - 60
    raw = sp.analyse(frame, air=AIR, setpoint=SETPOINT, setpoint_channels=1, week_starts=[ORIGIN, ORIGIN + WEEK],
                     file_start=frame.index[0], file_end=frame.index[-1])
    assert raw["usable"] is True and raw["flagged"]

    # D24a: one episode over the whole shortfall.
    assert len(raw["episodes"]) == 1, raw["episodes"]
    episode = raw["episodes"][0]
    start, end = dt.datetime.fromisoformat(episode["start"]), dt.datetime.fromisoformat(episode["end"])
    assert stretch <= start <= stretch + DAY and stretch + length <= end <= stretch + length + DAY
    assert raw["episode_facts"] == [{"week": 3, "length": "1_to_7_days", "reaches_file_end": False,
                                     "starts_in_first_day": False}]

    # At the site gap the missing hours split it: three pieces, cut exactly at the two holes.
    pieces = raw["episodes_at_site_gap"]
    assert len(pieces) == 3, pieces
    assert all(p["channels"] == [AIR] and p["sources"] == [sp.SOURCE] for p in pieces)
    assert pieces[0]["start"] == episode["start"] and pieces[-1]["end"] == episode["end"]
    cuts = [(dt.datetime.fromisoformat(p["end"]), dt.datetime.fromisoformat(q["start"]))
            for p, q in zip(pieces, pieces[1:])]
    assert cuts == [(h0 - STEP, h0 + hl) for h0, hl in (two_hours, five_hours)]
    gaps = sp.gaps_in_period(raw["flagged"], raw["cadence"], a_case(TARGET, stretch, stretch + length))
    assert gaps == {"under_60_min": 0, "60_to_360_min": 2, "360_min_to_1_day": 0, "over_1_day": 0}


# ---------------------------------------------------------------------------
# verdict and report
# ---------------------------------------------------------------------------


P0 = ORIGIN + 14 * DAY
P1 = ORIGIN + 28 * DAY
FILE_END = ORIGIN + 70 * DAY


def raw_with(episodes: list[tuple[dt.datetime, dt.datetime]], *, no_binding: bool = False,
             usable: bool = True) -> dict[str, Any]:
    raw = sp.raw_base({"air": AIR, "setpoint": SETPOINT, "setpoint_channels": 1}, ORIGIN, FILE_END)
    raw.update(no_binding=no_binding, usable=usable, threshold=0.5, cadence=300.0, air_samples=100,
               deficit_samples=50, calibration_weeks=[0, 1])
    raw["episodes"] = [sp.rule_episode(AIR, s, e) for s, e in episodes]
    raw["episode_facts"] = [{"week": (s - ORIGIN) // WEEK, "length": sp.length_band(s, e),
                             "reaches_file_end": e == FILE_END} for s, e in episodes]
    for fact, (s, _) in zip(raw["episode_facts"], episodes):
        fact["starts_in_first_day"] = s - ORIGIN < DAY
    return raw


def test_each_verdict_word_is_reached_in_order() -> None:
    cases = hand_cases(P0, P1)
    good = (P0 + dt.timedelta(hours=10), P1 - dt.timedelta(hours=3))
    late = (P0 + dt.timedelta(days=3), P1)
    piece_a = (P0 + DAY, P0 + 3 * DAY)
    piece_b = (P0 + 5 * DAY, P1)
    n11 = (ORIGIN + 6 * WEEK + DAY, ORIGIN + 6 * WEEK + 2 * DAY)        # in N11's window only
    w02 = (ORIGIN + 5 * WEEK + DAY, ORIGIN + 5 * WEEK + 2 * DAY)        # in W02's window only (not normal)

    expected = [
        (raw_with([piece_a, piece_b, n11], no_binding=True), sp.NO_BINDING),
        (raw_with([piece_a, piece_b, n11], usable=False), sp.NOT_USABLE),
        (raw_with([n11]), sp.MISSED),
        (raw_with([piece_a, piece_b, n11]), sp.PIECES),
        (raw_with([late, n11]), sp.LIMITS),
        (raw_with([good, n11]), sp.NORMAL_WEEK),
        (raw_with([good, w02]), sp.GO),
    ]
    got = [report_of(raw, cases)["verdict"] for raw, _ in expected]
    assert got == [word for _, word in expected]
    assert sorted(set(got)) == sorted(sp.VERDICTS)

    limits = report_of(raw_with([late, n11]), cases)
    assert limits["r14"] == {"result": "fail", "reason": "start_out_of_tolerance", "matched": 1}
    assert limits["windows"] == {"W02": 0, "N11": 1, "N12": 0, "N13": 0}
    go = report_of(raw_with([good, w02]), cases)
    assert go["r14"]["result"] == "pass" and go["windows"]["W02"] == 1
    assert go["episodes_outside_r14"] == [{"week": 5, "length": "1_to_7_days", "reaches_file_end": False}]

    # The same order straight on the fields.
    pieces = {"result": "fail", "reason": "count", "matched": 2}
    normal = {"N11": 1}
    assert sp.verdict_of(no_binding=True, usable=True, r14=pieces, windows=normal) == sp.NO_BINDING
    assert sp.verdict_of(no_binding=False, usable=False, r14=pieces, windows=normal) == sp.NOT_USABLE
    assert sp.verdict_of(no_binding=False, usable=True, r14=pieces, windows=normal,
                         normal_ids=NORMAL_IDS) == sp.PIECES


def test_report_is_counts_only() -> None:
    stretch = ORIGIN + 22 * DAY + dt.timedelta(hours=9)
    frame = lagging_frame(35, shortfall=(stretch, dt.timedelta(days=4), 5.0))
    raw = sp.analyse(frame, air=AIR, setpoint=SETPOINT, setpoint_channels=2, week_starts=[ORIGIN, ORIGIN + WEEK],
                     file_start=frame.index[0], file_end=frame.index[-1])
    assert isinstance(raw["threshold"], float) and raw["flagged"]
    cases = hand_cases(stretch, stretch + dt.timedelta(days=4))
    report = report_of(raw, cases)
    assert set(report) == {
        "set_version", "cases_sha256", "commit", "verdict", "air_channel", "setpoint_channel", "setpoint_channels",
        "calibration_weeks", "usable", "coverage_percent", "r14", "windows", "episodes_total",
        "episodes_outside_r14", "gaps_in_r14", "weeks",
        "rule", "episodes", "r14_matched_at_site_gap", "episodes_total_at_site_gap", "gaps_in_r14_window",
    }
    sp.check_counts_only(report)
    assert report["air_channel"] == AIR and report["setpoint_channel"] == SETPOINT
    assert report["setpoint_channels"] == 2 and report["calibration_weeks"] == [0, 1]
    assert report["coverage_percent"] == 100 and report["episodes_total"] == 1
    assert report["r14"]["matched"] == 1
    assert len(report["weeks"]) == 5
    assert all(set(w) == {"week", "in_calibration", "defined", "peak_percent", "flagged_samples"}
               for w in report["weeks"])
    assert all(isinstance(w["peak_percent"], int) for w in report["weeks"])
    assert max(w["peak_percent"] for w in report["weeks"] if w["in_calibration"]) == 100
    assert json.loads(json.dumps(report)) == report
    text = json.dumps(report)
    assert repr(raw["threshold"]) not in text and "T" + "09:" not in text

    leaked = copy.deepcopy(report)
    leaked["threshold"] = raw["threshold"]
    with pytest.raises(ValueError, match="float"):
        sp.check_counts_only(leaked)
    stamped = copy.deepcopy(report)
    stamped["weeks"][0]["start"] = ORIGIN.isoformat()
    with pytest.raises(ValueError, match="timestamp"):
        sp.check_counts_only(stamped)

    lines = sp.render_text(report)
    assert lines[0].startswith(f"setpoint probe: verdict={report['verdict']} r14=")
    assert "W02=" in lines[0] and "N13=" in lines[0]
    assert sum(1 for ln in lines if ln.startswith("gaps ")) == 1
    assert sum(1 for ln in lines if ln.startswith("week ")) == 5
    assert not any(repr(raw["threshold"]) in ln for ln in lines)
    assert " rule=D24a matched_at_site_gap=1" in lines[0]
    assert sum(1 for ln in lines if ln.startswith("gaps_window ")) == 1
    assert [ln for ln in lines if ln.startswith("episode ")] == [
        "episode week=3 length=1_to_7_days reaches_file_end=False starts_in_first_day=False overlaps_r14=True"]


def test_the_new_source_counts_for_a_setpoint_case() -> None:
    types = schema.load_types()
    assert types["sources"][sp.SOURCE] == "setpoint_not_reached"
    case = a_case(TARGET, P0, P1, episodes="1", count_types=("setpoint_not_reached",), tol=(48, 48))
    episode = sp.rule_episode(AIR, P0 + DAY, P1 - DAY)
    got = score.score_case(case, [episode], types, file_start=ORIGIN, file_end=FILE_END)
    assert got["result"] == "pass" and got["matched"] == 1

    without = copy.deepcopy(types)
    del without["sources"][sp.SOURCE]
    got = score.score_case(case, [episode], without, file_start=ORIGIN, file_end=FILE_END)
    assert got["result"] == "fail" and got["reason"] == "count" and got["matched"] == 0


def test_report_names_the_rule_and_lists_every_episode() -> None:
    # A cold spell from the frame's first sample (the trailing window is short there) and a later shortfall with
    # two missing hours; the calibration weeks are weeks 1 and 2, both clean.
    stretch = ORIGIN + 22 * DAY + dt.timedelta(hours=9)
    length = dt.timedelta(days=4)
    hole = (stretch + 2 * DAY, dt.timedelta(hours=2))
    frame = cold_spell(lagging_frame(35, shortfall=(stretch, length, 5.0)), ORIGIN, 2 * DAY, 5.0)
    frame = without(frame, hole)
    raw = sp.analyse(frame, air=AIR, setpoint=SETPOINT, setpoint_channels=1,
                     week_starts=[ORIGIN + WEEK, ORIGIN + 2 * WEEK],
                     file_start=frame.index[0], file_end=frame.index[-1])
    assert raw["usable"] is True
    assert len(raw["episodes"]) == 2 and len(raw["episodes_at_site_gap"]) == 3, raw["episodes_at_site_gap"]
    assert [f["starts_in_first_day"] for f in raw["episode_facts"]] == [True, False]

    report = report_of(raw, hand_cases(stretch, stretch + length))
    sp.check_counts_only(report)
    assert report["rule"] == "D24a" == sp.RULE
    assert report["episodes_total"] == 2 and report["r14"]["matched"] == 1
    # The site-gap episodes: three in all, two of them in the target's window.
    assert report["episodes_total_at_site_gap"] == 3
    assert report["r14_matched_at_site_gap"] == 2
    eps = report["episodes"]
    assert len(eps) == report["episodes_total"]
    assert all(set(e) == {"week", "length", "reaches_file_end", "starts_in_first_day", "overlaps_r14"} for e in eps)
    first, later = eps
    assert first["week"] == 0 and first["starts_in_first_day"] is True and first["overlaps_r14"] is False
    assert later["week"] == 3 and later["starts_in_first_day"] is False and later["overlaps_r14"] is True
    assert first["length"] in (sp.LENGTH_UNDER_1_DAY, sp.LENGTH_1_TO_7_DAYS, sp.LENGTH_OVER_7_DAYS)
    assert later["length"] == sp.LENGTH_1_TO_7_DAYS
    assert first["reaches_file_end"] is False and later["reaches_file_end"] is False
    # The episode outside the target is the same one the existing key lists.
    assert report["episodes_outside_r14"] == [
        {k: first[k] for k in ("week", "length", "reaches_file_end")}]

    # Only counts, names and booleans: a start time copied into an entry is rejected.
    stamped = copy.deepcopy(report)
    stamped["episodes"][0]["start"] = raw["episodes"][0]["start"]
    with pytest.raises(ValueError, match="timestamp"):
        sp.check_counts_only(stamped)

    # The order is the time order, whatever order the raw result holds them in.
    swapped = copy.deepcopy(raw)
    swapped["episodes"].reverse()
    swapped["episode_facts"].reverse()
    assert report_of(swapped, hand_cases(stretch, stretch + length))["episodes"] == eps


def test_gaps_are_counted_in_the_period_and_in_the_whole_window() -> None:
    cases = hand_cases(P0, P1)                                          # tolerances of 48 h on both sides
    lo, hi = score._window(cases[0])
    assert (lo, hi) == (P0 - 2 * DAY, P1 + 2 * DAY)
    far = run_of(P0 - dt.timedelta(hours=72), 3)                        # before the window
    band = run_of(P0 - dt.timedelta(hours=3), 13)                       # in the start tolerance band
    p1 = run_of(P0 + dt.timedelta(hours=1), 13)                         # 3 h after the band run: one end in band
    p2 = run_of(p1[-1] + dt.timedelta(hours=7), 13)                     # 7 h later: both ends in the period
    end_a = [pd.Timestamp(P1 - dt.timedelta(hours=1))]                  # about 13 days later: both in the period
    end_b = run_of(P1 + dt.timedelta(hours=2), 3)                       # 3 h later, in the end tolerance band
    raw = raw_with([(P0 - dt.timedelta(hours=3), P1 + dt.timedelta(hours=2))])
    raw["flagged"] = far + band + p1 + p2 + end_a + end_b

    report = report_of(raw, cases)
    assert report["gaps_in_r14"] == {"under_60_min": 0, "60_to_360_min": 0, "360_min_to_1_day": 1, "over_1_day": 1}
    assert report["gaps_in_r14_window"] == {
        "under_60_min": 0, "60_to_360_min": 2, "360_min_to_1_day": 1, "over_1_day": 1}
    # The gap from the run before the window is in neither count.
    assert sp.gaps_in_window(far + band, 300.0, cases[0]) == dict.fromkeys(sp.GAP_BANDS, 0)
    assert sp.gaps_in_window(band + p1, None, cases[0]) == dict.fromkeys(sp.GAP_BANDS, 0)
    lines = sp.render_text(report)
    assert [ln for ln in lines if ln.startswith("gaps_window ")] == [
        "gaps_window under_60_min=0 60_to_360_min=2 360_min_to_1_day=1 over_1_day=1"]


# ---------------------------------------------------------------------------
# channels
# ---------------------------------------------------------------------------


def binding(key: str, role: str, quantity: str, status: str = "measured") -> SimpleNamespace:
    return SimpleNamespace(channel_key=key, role=role, quantity=quantity, status=status, unit="", location="")


def test_channels_are_chosen_by_role_and_the_target_channel() -> None:
    air = ("indoor_sensor", "air_temperature")
    spt = ("setpoint", "heating_temperature_setpoint")
    inventory = [
        binding("temp_b", *air), binding(AIR, *air), binding("sp_bad", *spt, status="missing"),
        binding(SETPOINT, *spt), binding("sp_2", *spt, status="suspect"),
    ]
    got = sp.choose_channels(inventory, [AIR])
    assert got == {"air": AIR, "setpoint": SETPOINT, "setpoint_channels": 2}
    assert sp.choose_channels(inventory, ["other"])["air"] is None
    assert sp.choose_channels([binding("only", *air)], [])["air"] == "only"
    assert sp.choose_channels([binding("only", *air)], [])["setpoint"] is None
    assert sp._target_channels(hand_cases(P0, P1), TARGET) == [AIR]
    assert sp._target_channels([], TARGET) == []


def test_without_bindings_or_weeks_the_raw_result_is_no_binding() -> None:
    frame = lagging_frame(7)
    raw = sp.analyse(frame, air=AIR, setpoint=SETPOINT, setpoint_channels=1, week_starts=[],
                     file_start=frame.index[0], file_end=frame.index[-1])
    report = report_of(raw, hand_cases(P0, P1))
    assert report["verdict"] == sp.NO_BINDING and report["weeks"] == [] and report["coverage_percent"] is None
    empty = sp.raw_base({"air": None, "setpoint": None, "setpoint_channels": 0}, None, None)
    report = report_of(empty, hand_cases(P0, P1))
    assert report["verdict"] == sp.NO_BINDING and report["r14"]["result"] == "error"
    assert report["air_channel"] is None and report["setpoint_channels"] == 0
    # Usable false: weeks are listed without a percent.
    flat = pd.DataFrame({AIR: np.full(PER_DAY * 7, 17.0), SETPOINT: np.full(PER_DAY * 7, 18.0)}, index=index(7))
    raw = sp.analyse(flat, air=AIR, setpoint=SETPOINT, setpoint_channels=1, week_starts=[ORIGIN],
                     file_start=flat.index[0], file_end=flat.index[-1])
    report = report_of(raw, hand_cases(P0, P1))
    assert report["verdict"] == sp.NOT_USABLE
    assert report["weeks"] == [{"week": 0, "in_calibration": True, "defined": True, "peak_percent": None,
                                "flagged_samples": 0}]
    assert sp.length_band(ORIGIN, ORIGIN + 8 * DAY) == "over_7_days"
    assert sp.length_band(ORIGIN, ORIGIN + dt.timedelta(hours=23)) == "under_1_day"


# ---------------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------------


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


def test_the_command_writes_the_report_and_prints_its_lines(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    cases = hand_cases(P0, P1)
    cases_file = tmp_path / "cases.json"
    cases_file.write_text(json.dumps({"set_version": 9, "cases": cases}), encoding="utf-8")
    (tmp_path / "types.json").write_text(json.dumps(schema.load_types()), encoding="utf-8")
    raw = raw_with([(P0 + dt.timedelta(hours=10), P1), (ORIGIN + 9 * WEEK, FILE_END)])
    calls: list[str] = []

    def fake_upload(path, *, calibration, probe):
        calls.append(str(path))
        assert calibration is True and callable(probe)
        return {"episodes": [], "meta": {}, "probe": raw}

    monkeypatch.setattr(episodes, "run_upload", fake_upload)
    monkeypatch.setattr(sp, "TARGET_ID", TARGET)
    monkeypatch.setattr(sp, "WINDOW_IDS", WINDOW_IDS)
    monkeypatch.setattr(sp, "NORMAL_IDS", NORMAL_IDS)
    # The hand-built set is not a validated cases file: read it as plain JSON.
    monkeypatch.setattr(schema, "load_cases", lambda path: json.loads(Path(path).read_text(encoding="utf-8")))
    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(sp.run.TENANT_ENV, str(stand_in))
    out = tmp_path / "out"
    assert sp.main(["--out-dir", str(out), "--cases", str(cases_file)]) == 0
    assert calls == [str(stand_in)]
    printed = capsys.readouterr().out.splitlines()
    report = json.loads((out / sp.REPORT_FILE).read_text(encoding="utf-8"))
    sp.check_counts_only(report)
    assert report["set_version"] == 9 and report["verdict"] in sp.VERDICTS
    assert printed[0].startswith(f"setpoint probe: verdict={report['verdict']}")
    assert [ln for ln in printed if ln.startswith("outside")] == [
        "outside week=9 length=1_to_7_days reaches_file_end=True"]
    assert sum(1 for ln in printed if ln.startswith("gaps ")) == 1
    assert sum(1 for ln in printed if ln.startswith("gaps_window ")) == 1
    assert [ln for ln in printed if ln.startswith("episode ")] == [
        "episode week=2 length=over_7_days reaches_file_end=False starts_in_first_day=False overlaps_r14=True",
        "episode week=9 length=1_to_7_days reaches_file_end=True starts_in_first_day=False overlaps_r14=False"]
    assert printed[-1] == f"wrote {out / sp.REPORT_FILE}"


# ---------------------------------------------------------------------------
# through the real upload of fixture A
# ---------------------------------------------------------------------------


def test_probe_through_the_upload_returns_a_verdict_word() -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe(cases))
    assert "probe" not in result["meta"]
    report = sp.build_report(result["probe"], cases, schema.load_types(), set_version=doc["set_version"],
                             cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert report["verdict"] in sp.VERDICTS
    sp.check_counts_only(report)
    assert set(report["windows"]) == set(sp.WINDOW_IDS)
    assert set(report["r14"]) == {"result", "reason", "matched"}


def test_probe_reads_the_frame_through_the_product_loader(monkeypatch) -> None:
    """Fixture A's air binding has no stored week (the file is 12 days): the test hands it its first week."""
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    seen: list[Any] = []

    def first_week(budget: Any) -> list[dt.datetime]:
        seen.append(budget)
        return [dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc)]      # the Monday of fixture A's first row

    monkeypatch.setattr(sp.stuck_probe, "_week_starts", first_week)
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe(schema.load_cases()["cases"]))
    raw = result["probe"]
    assert len(seen) == 1, "the probe reads the stored stuck_tolerant row of the air channel once"
    assert raw["no_binding"] is False
    assert raw["air_channel"] is not None and raw["setpoint_channel"] is not None
    assert raw["calibration_weeks"] == [0]
    assert raw["air_samples"] > 0 and 0 < raw["deficit_samples"] <= raw["air_samples"]
    assert [w["week"] for w in raw["weeks"]] == [0, 1]
    assert raw["weeks"][0]["in_calibration"] is True and raw["weeks"][1]["in_calibration"] is False
