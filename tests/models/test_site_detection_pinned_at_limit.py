"""The site-detector kind ``pinned_at_limit`` (rule D25a; ADR-101 sections 11.9.2 and 11.9.8; T-PIN-2).

Every frame is built here on a 5-minute index by a closed formula of the
timestamp (a daily sine and a short sine, quantised to quarter points so that
the clean step is exactly 0.25 and every comparison against the limit is
exact in binary floating point). No random generator, no tenant file and no
case id of the control set.
"""

from __future__ import annotations

import json
import math
from typing import Dict, List

import numpy as np
import pandas as pd

from src.config import (
    SITE_DETECTOR_ALERTING_ENABLED,
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
    STUCK_WALLCLOCK_MIN_HOURS,
)
from src.models.site_detection import pinned_at_limit
from src.models.site_detection.contracts import (
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    SiteDetector,
    assert_json_value,
    assert_params_value,
)
from src.models.site_detection.pinned_at_limit import PinnedAtLimitCheck
from src.models.site_detection.registry import registered_detectors

KIND = "pinned_at_limit"
KEY = "rh"
BOUND = Bound(f"relative_humidity:{KEY}", (KEY,), ())
LEVEL = 100.0
QUARTER = 0.25  # the clean step of the formula below

STEP = pd.Timedelta(minutes=5)
HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
WEEK = pd.Timedelta(days=7)
T0 = pd.Timestamp("2026-03-02 00:00", tz="UTC")  # a Monday
CLEAN_WEEKS = 4
AFTER = T0 + CLEAN_WEEKS * WEEK  # the first week after the clean weeks
EXACT_GATE = pd.Timedelta(hours=float(STUCK_WALLCLOCK_MIN_HOURS))
SITE_GAP = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES)

SIGN = (
    "Look at the humidity line: it stayed at its physical limit for longer than in any clean week of this site. "
    "The humidity sensor is probably faulty."
)


# --------------------------------------------------------------------------- #
# frames by formula
# --------------------------------------------------------------------------- #


def base(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Relative humidity in ``[start, end)``: 70 +- 10 daily plus a short sine, in quarter points (40 to 81)."""
    idx = pd.date_range(start, end, freq="5min", inclusive="left", tz="UTC")
    h = ((idx - T0) / HOUR).to_numpy(dtype="float64")
    j = ((idx - T0) / STEP).to_numpy(dtype="float64")
    v = 70.0 + 10.0 * np.sin(2.0 * math.pi * (h - 9.0) / 24.0) + 0.6 * np.sin(2.0 * math.pi * j / 7.3)
    frame = pd.DataFrame({KEY: np.round(v / QUARTER) * QUARTER}, index=idx)
    frame.index.name = "timestamp"
    return frame


def pin(frame: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp, value: float = LEVEL) -> pd.DataFrame:
    """``frame`` with the samples ``first`` to ``last`` (both included) set to ``value``."""
    out = frame.copy()
    out.loc[(out.index >= first) & (out.index <= last), KEY] = value
    return out


def drop(frame: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp) -> pd.DataFrame:
    """``frame`` without the rows ``first`` to ``last`` (both included)."""
    return frame.loc[~((frame.index >= first) & (frame.index <= last))].copy()


def weeks_of(frame: pd.DataFrame, n: int = CLEAN_WEEKS, start: pd.Timestamp = T0) -> Dict[pd.Timestamp, pd.DataFrame]:
    """The week frames ``[start + k weeks, start + (k + 1) weeks)`` of ``frame``, k < n (as the runner cuts them)."""
    out = {}
    for k in range(n):
        ws = start + k * WEEK
        out[ws] = frame.loc[(frame.index >= ws) & (frame.index < ws + WEEK)].copy()
    return out


def clean_base() -> Dict[pd.Timestamp, pd.DataFrame]:
    """Clean weeks that never touch the limit."""
    return weeks_of(base(T0, AFTER))


def calibrated(weeks: Dict[pd.Timestamp, pd.DataFrame]) -> dict:
    return PinnedAtLimitCheck().calibrate(BOUND, weeks)


def detect(frame: pd.DataFrame, params: dict) -> List[Episode]:
    return PinnedAtLimitCheck().detect(BOUND, frame, params)


def binding(key: str, quantity: str, unit: str, role: str = "indoor_sensor", status: str = "measured") -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status=status)


def nightly(frame: pd.DataFrame, days: range, first_h: float, last_h: float, start: pd.Timestamp = T0) -> pd.DataFrame:
    """``frame`` at the limit from ``first_h`` to ``last_h`` hours after midnight on each day of ``days``."""
    for d in days:
        midnight = start + d * DAY
        frame = pin(frame, midnight + first_h * HOUR, midnight + last_h * HOUR)
    return frame


# --------------------------------------------------------------------------- #
# plan
# --------------------------------------------------------------------------- #


def test_plan_binds_relative_humidity_in_percent_and_is_inactive_without_it() -> None:
    det = PinnedAtLimitCheck()
    rh = binding("a1", "relative_humidity", "%")
    deficit = binding("a2", "humidity_deficit", "g/m3")
    other_unit = binding("a3", "relative_humidity", "fraction")
    outdoor = binding("a4", "relative_humidity", "%", role="exogenous_weather")
    missing = binding("a5", "relative_humidity", "%", status="missing")
    second = binding("a6", "relative_humidity", "%")
    assert det.plan([deficit, rh, other_unit, outdoor, missing, second]) == [
        Bound("relative_humidity:a1", ("a1",), ()),
        Bound("relative_humidity:a6", ("a6",), ()),
    ]
    inactive = [Inactive(KIND, "missing: indoor_sensor/relative_humidity")]
    assert det.plan([deficit, other_unit, outdoor, missing]) == inactive
    assert det.plan([]) == inactive


# --------------------------------------------------------------------------- #
# calibration
# --------------------------------------------------------------------------- #


def test_at_the_limit_is_one_step_short_or_beyond_and_nothing_else() -> None:
    upper = pinned_at_limit.at_the_limit([99.5, 99.74, 99.75, 100.0, 101.0, np.nan], LEVEL, "upper", QUARTER)
    assert upper.tolist() == [False, False, True, True, True, False]
    lower = pinned_at_limit.at_the_limit([-1.0, 0.0, 0.25, 0.26, 0.5], 0.0, "lower", QUARTER)
    assert lower.tolist() == [True, True, True, False, False]

    params = calibrated(clean_base())
    assert params["usable"] is True and params["step"] == QUARTER and params["side"] == "upper"
    first = AFTER + DAY + 2 * HOUR
    last = first + 7 * HOUR
    week = base(AFTER, AFTER + WEEK)
    for value, expected in ((LEVEL - QUARTER, 1), (LEVEL, 1), (LEVEL + 1.0, 1), (LEVEL - 2 * QUARTER, 0)):
        got = detect(pin(week, first, last, value), params)
        assert len(got) == expected, value
        if expected:
            assert (got[0].onset, got[0].end) == (first, last)


def test_cap_is_the_longest_clean_stay_each_week_by_itself() -> None:
    frame = base(T0, AFTER)
    # Two-hour runs on the Tuesday and Thursday nights of every clean week.
    frame = nightly(frame, range(1, 7 * CLEAN_WEEKS, 7), 1.0, 3.0)
    frame = nightly(frame, range(3, 7 * CLEAN_WEEKS, 7), 1.0, 3.0)
    # One run of three hours on the Wednesday of week 1.
    frame = nightly(frame, range(9, 10), 1.0, 4.0)
    # One run of four hours across the boundary of weeks 2 and 3: two halves of under three hours.
    boundary = T0 + 3 * WEEK
    frame = pin(frame, boundary - 2 * HOUR, boundary + 2 * HOUR)
    params = calibrated(weeks_of(frame))
    assert params["usable"] is True, params
    assert params["cap_source"] == "clean_weeks"
    assert params["cap_hours"] == 3.0
    assert params["merge_gap_hours"] == 3.0
    assert params["clean_weeks"] == CLEAN_WEEKS and params["clean_weeks_with_a_stay"] == CLEAN_WEEKS
    assert params["level"] == LEVEL and params["step"] == QUARTER


def test_without_a_clean_stay_the_cap_is_the_exact_gate() -> None:
    params = calibrated(clean_base())
    assert params["usable"] is True
    assert params["cap_source"] == "exact_gate"
    assert params["cap_hours"] == float(STUCK_WALLCLOCK_MIN_HOURS)
    assert params["merge_gap_hours"] == max(SITE_GAP, EXACT_GATE) / HOUR
    assert params["clean_weeks_with_a_stay"] == 0
    # A short touch of the limit is not an episode; one longer than the gate is.
    week = base(AFTER, AFTER + WEEK)
    first = AFTER + 2 * DAY + 3 * HOUR
    assert detect(pin(week, first, first + HOUR), params) == []
    (ep,) = detect(pin(week, first, first + EXACT_GATE + STEP), params)
    assert (ep.onset, ep.end) == (first, first + EXACT_GATE + STEP)


def test_a_clean_week_at_the_limit_from_end_to_end_is_not_usable() -> None:
    frame = base(T0, AFTER)
    frame = pin(frame, T0 + 2 * WEEK, T0 + 3 * WEEK - STEP)
    params = calibrated(weeks_of(frame))
    assert params["usable"] is False
    assert "cut by the week" in params["reason"]
    assert params["cap_source"] == "clean_weeks" and params["cap_hours"] == (WEEK - STEP) / HOUR
    month = pin(base(AFTER, AFTER + 3 * WEEK), AFTER + DAY, AFTER + 2 * WEEK)
    assert detect(month, params) == []


def test_clean_weeks_whose_stays_join_are_not_usable() -> None:
    def nights(second_first_h: float) -> Dict[pd.Timestamp, pd.DataFrame]:
        frame = base(T0, AFTER)
        frame = nightly(frame, range(7 * CLEAN_WEEKS), 0.0, 4.0)
        frame = nightly(frame, range(7 * CLEAN_WEEKS), second_first_h, second_first_h + 4.0)
        return weeks_of(frame)

    # A run of four hours, a dip of three hours and a run of four hours, every night.
    params = calibrated(nights(7.0))
    assert params["cap_hours"] == 4.0 and params["cap_source"] == "clean_weeks"
    assert params["usable"] is False
    assert params["reason"] == pinned_at_limit.REASON_CLEAN_STAYS_JOIN
    assert "less than the cap" in params["reason"]
    month = pin(base(AFTER, AFTER + 3 * WEEK), AFTER + DAY, AFTER + 2 * WEEK)
    assert detect(month, params) == []
    # The two runs exactly four hours apart: two stays each night, usable with the same cap.
    apart = calibrated(nights(8.0))
    assert apart["usable"] is True, apart
    assert apart["cap_hours"] == 4.0 and apart["cap_source"] == "clean_weeks"


# --------------------------------------------------------------------------- #
# detection
# --------------------------------------------------------------------------- #


def test_a_month_at_the_limit_with_short_excursions_is_one_episode() -> None:
    params = calibrated(clean_base())
    assert params["cap_source"] == "exact_gate"
    first = AFTER + DAY
    last = first + 30 * DAY
    frame = pin(base(AFTER, last + 2 * DAY), first, last)
    # A few single samples off the limit.
    for d in (2, 9, 17, 25):
        t = first + d * DAY + 13 * HOUR
        frame = pin(frame, t, t, 97.0)
    # One stretch of two hours and one of five hours off the limit.
    frame = pin(frame, first + 5 * DAY, first + 5 * DAY + 2 * HOUR - STEP, 96.0)
    frame = pin(frame, first + 12 * DAY, first + 12 * DAY + 5 * HOUR - STEP, 95.0)
    # The rows of one stretch of three hours removed.
    frame = drop(frame, first + 20 * DAY, first + 20 * DAY + 3 * HOUR - STEP)

    got = detect(frame, params)
    assert len(got) == 1, [(e.onset, e.end) for e in got]
    (ep,) = got
    assert ep.onset == first and ep.end == last and ep.ongoing is False
    assert ep.detected - ep.onset > EXACT_GATE
    assert ep.detected == first + EXACT_GATE + STEP
    assert ep.evidence["interruptions"] == 3
    assert ep.evidence["duration_hours"] == (last - first) / HOUR
    assert ep.channel == KEY and ep.channels == (KEY,)


def test_a_dip_as_long_as_the_cap_gives_two_episodes_and_a_shorter_one_does_not() -> None:
    params = calibrated(clean_base())
    cap = pd.Timedelta(hours=params["cap_hours"])
    a_first = AFTER + DAY
    a_last = a_first + 10 * HOUR
    for dip in (cap, cap - STEP):
        b_first = a_last + dip
        b_last = b_first + 10 * HOUR
        pinned = pin(pin(base(AFTER, AFTER + WEEK), a_first, a_last), b_first, b_last)
        off_limit = pinned
        missing = drop(pinned, a_last + STEP, b_first - STEP)
        for frame in (off_limit, missing):
            got = [(e.onset, e.end) for e in detect(frame, params)]
            if dip == cap:
                assert got == [(a_first, a_last), (b_first, b_last)]
            else:
                assert got == [(a_first, b_last)]


def test_a_stay_as_long_as_the_cap_is_no_episode_and_one_sample_longer_is() -> None:
    params = calibrated(clean_base())
    cap = pd.Timedelta(hours=params["cap_hours"])
    first = AFTER + 2 * DAY + HOUR
    week = base(AFTER, AFTER + WEEK)
    assert detect(pin(week, first, first + cap), params) == []
    (ep,) = detect(pin(week, first, first + cap + STEP), params)
    assert ep.onset == first and ep.end == first + cap + STEP
    assert ep.detected == first + cap + STEP


def test_clean_weeks_hold_no_episode() -> None:
    frame = base(T0, AFTER)
    frame = nightly(frame, range(1, 7 * CLEAN_WEEKS, 7), 1.0, 3.0)
    frame = nightly(frame, range(9, 10), 1.0, 4.0)
    frame = nightly(frame, range(16, 17), 1.0, 4.0)
    weeks = weeks_of(frame)
    params = calibrated(weeks)
    assert params["usable"] is True and params["cap_hours"] == 3.0
    for ws, week in weeks.items():
        assert detect(week, params) == [], ws


def test_kind_and_probe_rule_agree() -> None:
    from tests.research.control_set import pinned_probe

    end = T0 + 7 * WEEK
    frame = base(T0, end)
    # Nightly runs of two hours over all seven weeks, one of three hours in week 2.
    frame = nightly(frame, range(7 * 7), 1.0, 3.0)
    frame = nightly(frame, range(15, 16), 1.0, 4.0)
    # One long stay in week 5, from Tuesday 06:00 for three days.
    first = T0 + 5 * WEEK + DAY + 6 * HOUR
    last = first + 3 * DAY
    frame = pin(frame, first, last)
    # Dips shorter than an hour, dips between an hour and the cap, rows missing for two hours,
    # and one dip longer than the cap that splits the stay in two.
    for k, (offset, hours, value) in enumerate(
        ((3, 0.5, 98.0), (9, 0.75, 97.0), (14, 1.5, 96.0), (20, 2.5, 95.0), (52, 4.0, 90.0), (60, 2.0, 96.5))
    ):
        start = first + offset * HOUR
        frame = pin(frame, start, start + hours * HOUR - STEP, value)
    frame = drop(frame, first + 30 * HOUR, first + 32 * HOUR - STEP)

    week_starts = [T0 + k * WEEK for k in range(CLEAN_WEEKS)]
    params = calibrated(weeks_of(frame))
    assert params["usable"] is True and params["cap_hours"] == 3.0
    raw = pinned_probe.analyse(
        frame, channel=KEY, level=LEVEL, side="upper", week_starts=[t.to_pydatetime() for t in week_starts],
        file_start=frame.index[0], file_end=frame.index[-1],
    )
    assert raw["usable"] is True
    assert raw["cap_hours"] == params["cap_hours"]
    kind = [(e.onset, e.end) for e in detect(frame, params)]
    probe = [(pd.Timestamp(e["start"]), pd.Timestamp(e["end"])) for e in raw["episodes"]]
    assert kind == probe
    assert len(kind) == 2
    assert kind[0][0] == first and kind[-1][1] == last


def test_params_and_evidence_are_json_values_and_the_episode_says_sensor_probably_faulty() -> None:
    params = calibrated(clean_base())
    assert_params_value(params)
    assert json.loads(json.dumps(params)) == params
    assert set(params) == {
        "usable", "level", "side", "step", "cap_hours", "cap_source", "merge_gap_hours", "clean_weeks",
        "clean_weeks_with_a_stay",
    }
    first = AFTER + DAY
    frame = pin(base(AFTER, AFTER + WEEK), first, first + 2 * DAY)
    (ep,) = detect(frame, params)
    assert_json_value(ep.evidence)
    assert json.loads(json.dumps(ep.evidence)) == ep.evidence
    assert ep.evidence["probable_cause"] == "sensor_fault"
    assert ep.evidence["data_quality"] is True
    assert ep.evidence["sign"] == SIGN
    assert ep.evidence["level"] == LEVEL and ep.evidence["side"] == "upper"
    assert ep.evidence["cap_hours"] == params["cap_hours"] and ep.evidence["cap_source"] == "exact_gate"
    assert ep.evidence["at_limit_samples"] == int(2 * DAY / STEP) + 1
    assert ep.evidence["interruptions"] == 0
    assert ep.evidence["clean_weeks"] == CLEAN_WEEKS
    assert ep.channel == KEY and ep.channels == (KEY,)
    # Not usable params are a JSON value too, with a reason.
    bad = PinnedAtLimitCheck().calibrate(Bound("unknown_quantity:x", ("x",), ()), clean_base())
    assert_params_value(bad)
    assert bad["usable"] is False and bad["reason"]


def test_the_kind_is_registered_last_and_its_alerting_switch_is_off() -> None:
    kinds = registered_detectors()
    assert isinstance(kinds[-1], PinnedAtLimitCheck)
    assert kinds[-1].detector_id == KIND
    assert [k.detector_id for k in kinds].count(KIND) == 1
    assert isinstance(kinds[-1], SiteDetector)
    assert SITE_DETECTOR_ALERTING_ENABLED[KIND] is False
    assert PinnedAtLimitCheck.private_lookback is True
    assert PinnedAtLimitCheck.continues_episodes is True
    assert PinnedAtLimitCheck.lookback_hours == 168.0
    assert PinnedAtLimitCheck.episode_gap_hours == SITE_DETECTOR_EPISODE_GAP_MINUTES / 60
    for name in (
        "accepts_site_context", "calibrates_per_season", "rest_levels_per_season", "declares_crop_assumption",
        "detects_with_context", "active_only_in_regimes",
    ):
        assert not hasattr(PinnedAtLimitCheck, name), name


def test_continued_from_moves_the_onset_and_grows_the_duration() -> None:
    params = calibrated(clean_base())
    first = AFTER + DAY
    (ep,) = detect(pin(base(AFTER, AFTER + WEEK), first, first + DAY), params)
    before = dict(ep.evidence)
    stored = first - 30 * HOUR
    moved = PinnedAtLimitCheck().continued_from(ep, stored)
    assert moved.onset == stored
    assert moved.evidence["duration_hours"] == before["duration_hours"] + 30.0
    assert {k: v for k, v in moved.evidence.items() if k != "duration_hours"} == {
        k: v for k, v in before.items() if k != "duration_hours"
    }
    assert (moved.detected, moved.end, moved.ongoing, moved.channel, moved.channels) == (
        ep.detected, ep.end, ep.ongoing, ep.channel, ep.channels,
    )
    # The input is not mutated.
    assert ep.onset == first and ep.evidence == before
    # An onset that is not earlier leaves the episode as it is.
    assert PinnedAtLimitCheck().continued_from(ep, first) is ep
