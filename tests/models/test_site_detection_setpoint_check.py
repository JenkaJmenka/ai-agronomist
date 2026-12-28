"""The site-detector kind ``setpoint_not_reached`` (rule D24a; ADR-101 sections 11.8.4, 11.8.9; T-SP-2).

Every frame is on a 5-minute index and built by a closed formula (no random
generator). The air follows a daily sine around 21 degC with a small faster
sine; the heating setpoint is 18 degC. A clean day's mean deficit
(setpoint - air) is about -3 degC.
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence, Tuple

import numpy as np
import pandas as pd
import pytest

from src.config import SITE_DETECTOR_ALERTING_ENABLED, SITE_DETECTOR_EPISODE_GAP_MINUTES
from src.models.site_detection import setpoint_check
from src.models.site_detection.contracts import (
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    assert_json_value,
    assert_params_value,
)
from src.models.site_detection.light_level import noise_floor
from src.models.site_detection.registry import registered_detectors
from src.models.site_detection.setpoint_check import SetpointNotReachedCheck

AIR = "air_a"
AIR_2 = "air_b"
SP = "sp_a"
SP_2 = "sp_b"
T0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
STEP = pd.Timedelta(minutes=5)
HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
WEEK = pd.Timedelta(days=7)
SETPOINT_C = 18.0
CLEAN_WEEKS = 4

# (start hour, end hour, added degC) from T0: an offset of the air over [start, end).
Offsets = Sequence[Tuple[float, float, float]]


def _b(key: str, role: str, quantity: str, status: str = "measured") -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit="degC", location="", status=status)


def _air(key: str = AIR, status: str = "measured") -> ChannelBinding:
    return _b(key, "indoor_sensor", "air_temperature", status)


def _sp(key: str = SP, status: str = "measured") -> ChannelBinding:
    return _b(key, "setpoint", "heating_temperature_setpoint", status)


BOUND = Bound(AIR, (AIR,), (SP,))


def site_frame(start_day: float, days: float, offsets: Offsets = ()) -> pd.DataFrame:
    """Rows every 5 minutes over ``[T0 + start_day, T0 + start_day + days)``; the air shifted by ``offsets``."""
    idx = pd.date_range(T0 + pd.Timedelta(days=start_day), periods=int(round(days * 288)), freq="5min")
    hours = ((idx - T0) / HOUR).to_numpy(dtype="float64")
    air = 21.0 + 3.0 * np.sin(2.0 * math.pi * (hours - 9.0) / 24.0) + 0.2 * np.sin(2.0 * math.pi * hours / 5.3)
    for lo, hi, delta in offsets:
        air = np.where((hours >= lo) & (hours < hi), air + delta, air)
    return pd.DataFrame({AIR: np.round(air, 2), SP: np.full(len(idx), SETPOINT_C)}, index=idx)


def drop_hours(frame: pd.DataFrame, spans: Sequence[Tuple[float, float]]) -> pd.DataFrame:
    """``frame`` without its rows in each ``[start hour, end hour)`` from T0."""
    hours = ((frame.index - T0) / HOUR).to_numpy(dtype="float64")
    keep = np.ones(len(frame), dtype=bool)
    for lo, hi in spans:
        keep &= ~((hours >= lo) & (hours < hi))
    return frame.loc[keep]


def weekly(frame: pd.DataFrame, n_weeks: int = CLEAN_WEEKS) -> Dict[pd.Timestamp, pd.DataFrame]:
    """The weeks ``[T0 + i * WEEK, T0 + (i + 1) * WEEK)`` of ``frame``, as the runner cuts them."""
    out = {}
    for i in range(n_weeks):
        ws = T0 + i * WEEK
        out[ws] = frame.loc[(frame.index >= ws) & (frame.index < ws + WEEK)]
    return out


# A clean day in week 2 whose mean air is 0.5 degC below the setpoint: the
# largest clean deficit24 is then above the noise floor.
MILD_DAY: Offsets = ((24.0 * 17, 24.0 * 18, -3.5),)


def clean_weeks(offsets: Offsets = ()) -> Dict[pd.Timestamp, pd.DataFrame]:
    return weekly(site_frame(0, 7 * CLEAN_WEEKS, offsets))


def calibrated(offsets: Offsets = MILD_DAY) -> dict:
    params = SetpointNotReachedCheck().calibrate(BOUND, clean_weeks(offsets))
    assert params["usable"] is True
    return params


def expected_peak(weeks: Dict[pd.Timestamp, pd.DataFrame]) -> float:
    """The largest trailing-day mean of setpoint - air, each week by itself (computed here, not by the kind)."""
    need = math.ceil(0.5 * 86400 / STEP.total_seconds())
    peaks = []
    for f in weeks.values():
        d = (f[SP] - f[AIR]).astype("float64")
        peaks.append(float(d.rolling("24h", closed="right", min_periods=need).mean().max()))
    return max(peaks)


def expected_noise(weeks: Dict[pd.Timestamp, pd.DataFrame]) -> float:
    robust_std, step = noise_floor([f[AIR].to_numpy(dtype="float64") for f in weeks.values()])
    return max(robust_std, step)


def detect(frame: pd.DataFrame, params: dict | None = None) -> List[Episode]:
    return SetpointNotReachedCheck().detect(BOUND, frame, calibrated() if params is None else params)


# A shortfall: the air about 12 degC lower than its usual day (about 9 degC against 18).
SHORT = -12.0


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


def test_plan_binds_the_air_with_the_setpoint_as_context_and_is_inactive_without_a_setpoint() -> None:
    kind = SetpointNotReachedCheck()
    other = _b("rh", "indoor_sensor", "relative_humidity")
    plan = kind.plan([other, _sp(SP_2, status="imputed"), _air(AIR), _sp(SP), _air(AIR_2), _sp("sp_c")])
    assert plan == [Bound(AIR, (AIR,), (SP,)), Bound(AIR_2, (AIR_2,), (SP,))]

    assert kind.plan([other, _air(AIR), _sp(SP_2, status="imputed")]) == [
        Inactive("setpoint_not_reached", "missing: setpoint/heating_temperature_setpoint")
    ]
    assert kind.plan([_sp(SP), _air(AIR, status="imputed")]) == [
        Inactive("setpoint_not_reached", "missing: indoor_sensor/air_temperature")
    ]
    assert kind.plan([]) == [Inactive("setpoint_not_reached", "missing: indoor_sensor/air_temperature")]


def test_threshold_is_the_largest_clean_day_and_never_below_the_noise_floor() -> None:
    kind = SetpointNotReachedCheck()

    with_mild = clean_weeks(MILD_DAY)
    params = kind.calibrate(BOUND, with_mild)
    peak, noise = expected_peak(with_mild), expected_noise(with_mild)
    assert peak > noise > 0.0
    assert params["usable"] is True
    assert params["threshold"] == pytest.approx(peak, abs=1e-9)
    assert params["noise_floor"] == pytest.approx(noise, abs=1e-12)
    assert params["min_samples"] == 144
    assert params["window_hours"] == 24.0
    assert params["setpoint_channel"] == SP
    assert params["clean_weeks"] == CLEAN_WEEKS

    plain = clean_weeks()
    params = kind.calibrate(BOUND, plain)
    peak, noise = expected_peak(plain), expected_noise(plain)
    assert peak < 0.0 < noise
    assert params["threshold"] == pytest.approx(noise, abs=1e-12)

    # No day window defined in any clean week: not usable.
    short = {ws: f.iloc[:100] for ws, f in plain.items()}
    params = kind.calibrate(BOUND, short)
    assert params["usable"] is False and params["threshold"] is None and params["reason"]


def test_a_shortfall_with_missing_hours_is_one_episode_on_the_air_channel_only() -> None:
    frame = site_frame(28, 10, ((24.0 * 30, 24.0 * 35, SHORT),))
    frame = drop_hours(frame, ((24.0 * 31 + 4, 24.0 * 31 + 6), (24.0 * 33 + 10, 24.0 * 33 + 15)))
    episodes = detect(frame)
    assert len(episodes) == 1
    (ep,) = episodes
    assert ep.channel == AIR and ep.channels == (AIR,)
    assert all(SP not in e.channels and e.channel != SP for e in episodes)
    assert ep.onset > T0 + 30 * DAY and ep.onset < T0 + 31 * DAY
    assert ep.ongoing is False and ep.end > T0 + 35 * DAY
    assert ep.detected == ep.onset


def test_two_shortfalls_a_day_or_more_apart_are_two_episodes() -> None:
    # The second shortfall starts 44 h after the first ends.
    first = (24.0 * 30, 24.0 * 32)
    second = (first[1] + 44.0, first[1] + 44.0 + 48.0)
    frame = site_frame(28, 10, ((*first, SHORT), (*second, SHORT)))
    episodes = detect(frame)
    assert len(episodes) == 2
    distance = episodes[1].onset - episodes[0].end
    # The input's own distance between the last flagged sample of the first and the
    # first flagged sample of the second: at least one window, less than two.
    assert pd.Timedelta(hours=24) <= distance < pd.Timedelta(hours=48)
    assert all(e.channels == (AIR,) for e in episodes)


def test_a_cold_morning_and_a_sunny_day_above_the_setpoint_give_no_episode() -> None:
    cold_morning = (24.0 * 30 + 5, 24.0 * 30 + 8, -6.0)
    sunny_day = (24.0 * 32 + 8, 24.0 * 32 + 18, 10.0)
    frame = site_frame(28, 7, (cold_morning, sunny_day))
    params = calibrated()
    # The input is what the test says: the air is below the setpoint by more than
    # the threshold, sample by sample, during the cold morning.
    hours = ((frame.index - T0) / HOUR).to_numpy()
    morning = (hours >= cold_morning[0]) & (hours < cold_morning[1])
    assert ((frame[SP] - frame[AIR]).to_numpy()[morning] > params["threshold"]).all()
    assert (frame[AIR].to_numpy()[(hours >= sunny_day[0]) & (hours < sunny_day[1])] > SETPOINT_C + 5).all()
    assert detect(frame, params) == []


def test_clean_weeks_hold_no_episode() -> None:
    weeks = clean_weeks(MILD_DAY)
    kind = SetpointNotReachedCheck()
    params = kind.calibrate(BOUND, weeks)
    # The mild day reaches the threshold exactly; the comparison is strict.
    assert params["threshold"] == pytest.approx(expected_peak(weeks), abs=1e-9)
    for frame in weeks.values():
        assert kind.detect(BOUND, frame, params) == []


def test_kind_and_probe_rule_agree() -> None:
    from tests.research.control_set import setpoint_probe

    offsets = MILD_DAY + ((24.0 * 30, 24.0 * 33, SHORT), (24.0 * 37, 24.0 * 39 + 12, SHORT))
    frame = site_frame(0, 42, offsets)
    frame = drop_hours(frame, ((24.0 * 31 + 3, 24.0 * 31 + 5), (24.0 * 32 + 1, 24.0 * 32 + 6)))
    assert frame.index[-1] - frame.index[0] >= 6 * WEEK - STEP
    week_starts = [(T0 + i * WEEK).to_pydatetime() for i in range(CLEAN_WEEKS)]

    kind = SetpointNotReachedCheck()
    params = kind.calibrate(BOUND, weekly(frame))
    episodes = kind.detect(BOUND, frame, params)

    raw = setpoint_probe.analyse(
        frame,
        air=AIR,
        setpoint=SP,
        setpoint_channels=1,
        week_starts=week_starts,
        file_start=frame.index[0],
        file_end=frame.index[-1],
    )
    assert raw["usable"] is True
    assert raw["threshold"] == pytest.approx(params["threshold"], abs=1e-12)
    probe = [(pd.Timestamp(e["start"]), pd.Timestamp(e["end"])) for e in raw["episodes"]]
    assert len(probe) == 2
    assert all(not e.ongoing for e in episodes)
    assert [(e.onset, e.end) for e in episodes] == probe


def test_params_and_evidence_are_json_values() -> None:
    kind = SetpointNotReachedCheck()
    params = calibrated()
    assert_params_value(params)
    assert set(params) >= {
        "usable", "threshold", "noise_floor", "min_samples", "window_hours", "setpoint_channel", "clean_weeks",
    }

    flat = {ws: f.assign(**{AIR: 20.0}) for ws, f in clean_weeks().items()}
    unusable = kind.calibrate(BOUND, flat)
    assert unusable["usable"] is False and unusable["reason"]
    assert_params_value(unusable)
    assert kind.detect(BOUND, site_frame(28, 7, ((24.0 * 30, 24.0 * 33, SHORT),)), unusable) == []

    # One finished episode and one that reaches the frame's end.
    frame = site_frame(28, 10, ((24.0 * 30, 24.0 * 32, SHORT), (24.0 * 36, 24.0 * 38, SHORT)))
    episodes = kind.detect(BOUND, frame, params)
    assert [e.ongoing for e in episodes] == [False, True]
    assert episodes[1].end is None
    for ep in episodes:
        assert_json_value(ep.evidence)
        ev = ep.evidence
        assert ev["threshold"] == params["threshold"]
        assert ev["window_hours"] == 24.0
        assert ev["clean_weeks"] == CLEAN_WEEKS
        assert ev["mean_deficit24"] > params["threshold"]
        assert ev["mean_air"] < ev["mean_setpoint"] == pytest.approx(SETPOINT_C)
        assert ev["duration_hours"] > 24.0
        assert isinstance(ev["sign"], str) and "setpoint" in ev["sign"]
        assert not any(isinstance(v, list) for v in ev.values())


def test_the_kind_is_registered_last_and_its_alerting_switch_is_off() -> None:
    kinds = registered_detectors()
    assert isinstance(kinds[-2], SetpointNotReachedCheck)
    assert kinds[-2].detector_id == "setpoint_not_reached"
    assert kinds[-1].detector_id == "pinned_at_limit"
    assert [k.detector_id for k in kinds].count("setpoint_not_reached") == 1
    assert SITE_DETECTOR_ALERTING_ENABLED["setpoint_not_reached"] is False
    assert SetpointNotReachedCheck.private_lookback is True
    assert SetpointNotReachedCheck.continues_episodes is True
    assert SetpointNotReachedCheck.episode_gap_hours == setpoint_check.WINDOW_HOURS == 24.0
    assert SetpointNotReachedCheck.lookback_hours == 2 * setpoint_check.WINDOW_HOURS
    # The merge gap is the window, not the shared site gap.
    assert setpoint_check.WINDOW_HOURS * 60 != SITE_DETECTOR_EPISODE_GAP_MINUTES
    for name in (
        "accepts_site_context",
        "detects_with_context",
        "calibrates_per_season",
        "rest_levels_per_season",
        "declares_crop_assumption",
        "active_only_in_regimes",
    ):
        assert not hasattr(SetpointNotReachedCheck, name), name


def test_continued_from_moves_the_onset_and_grows_the_duration() -> None:
    kind = SetpointNotReachedCheck()
    (ep,) = detect(site_frame(28, 7, ((24.0 * 30, 24.0 * 32, SHORT),)))
    before = dict(ep.evidence)
    stored_onset = ep.onset - pd.Timedelta(hours=10)

    moved = kind.continued_from(ep, stored_onset)
    assert moved.onset == stored_onset
    assert moved.evidence["duration_hours"] == pytest.approx(before["duration_hours"] + 10.0)
    assert {k: v for k, v in moved.evidence.items() if k != "duration_hours"} == {
        k: v for k, v in before.items() if k != "duration_hours"
    }
    assert (moved.channel, moved.channels, moved.end, moved.ongoing, moved.detected) == (
        ep.channel, ep.channels, ep.end, ep.ongoing, ep.detected,
    )
    # The input is not mutated.
    assert ep.evidence == before and ep.onset == stored_onset + pd.Timedelta(hours=10)
    assert_json_value(moved.evidence)

    assert kind.continued_from(ep, ep.onset + pd.Timedelta(hours=1)) is ep
