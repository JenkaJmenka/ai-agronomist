"""Jitter-tolerant stuck detector (ADR-030 §6, PR-7).

Every channel is simulated here: 5-minute data over several weeks, a diurnal
signal plus climate-control cycling plus noise, quantised to a step. No tenant
data. The channel keys are opaque; the detector never sees a quantity name.
"""

from __future__ import annotations

import inspect
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import pytest

from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES
from src.models.site_detection import Bound, ChannelBinding, SiteDetector, assert_json_value
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector
from src.models.stuck_fault_detector import StuckCarry, WallclockStuckDetector

KEY = "ch_01"
BOUND = Bound(KEY, (KEY,))
WEEK = 2016  # 5-minute samples per week
CLEAN_WEEKS = 6
T0 = pd.Timestamp("2026-03-02", tz="UTC")  # a Monday
FIVE_MIN = pd.Timedelta(minutes=5)

# Simulated channel (humidity-like numbers, but nothing depends on the unit).
BASE, AMP, CYCLE, CYCLE_MIN, SIGMA, STEP = 60.0, 8.0, 0.6, 50.0, 0.15, 0.1


def _simulate(
    seed: int,
    weeks: int = CLEAN_WEEKS + 1,
    sigma: float = SIGMA,
    step: float = STEP,
    cycle: float = CYCLE,
) -> pd.Series:
    """Diurnal signal (daily amplitude varies) + control cycling + slow walk + noise, quantised."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(T0, periods=weeks * WEEK, freq="5min", tz="UTC")
    h = (idx - idx[0]).total_seconds().to_numpy() / 3600.0
    day = (h // 24).astype(int)
    day_amp = rng.uniform(0.6, 1.4, day.max() + 1)[day]
    x = (
        BASE
        + AMP * day_amp * np.sin(2 * np.pi * h / 24.0)
        + cycle * np.sin(2 * np.pi * h * 60.0 / CYCLE_MIN)
        + np.cumsum(rng.normal(0.0, 0.02, h.size))
        + rng.normal(0.0, sigma, h.size)
    )
    return pd.Series(np.round(x / step) * step, index=idx)


def _weeks(series: pd.Series, n: int = CLEAN_WEEKS) -> Dict[pd.Timestamp, pd.DataFrame]:
    return {T0 + pd.Timedelta(days=7 * i): series.iloc[i * WEEK : (i + 1) * WEEK].to_frame(KEY) for i in range(n)}


def _test_week(series: pd.Series) -> pd.Series:
    return series.iloc[CLEAN_WEEKS * WEEK : (CLEAN_WEEKS + 1) * WEEK].copy()


def _fault_window(week: pd.Series, day: float = 2.0, hours: float = 8.0) -> Tuple[pd.Timestamp, pd.Timestamp, np.ndarray]:
    f0 = week.index[0] + pd.Timedelta(days=day)
    f1 = f0 + pd.Timedelta(hours=hours)
    mask = (week.index >= f0) & (week.index < f1)
    return f0, f1, mask


def _overlaps(ep, f0, f1) -> bool:
    end = ep.end if ep.end is not None else pd.Timestamp.max.tz_localize("UTC")
    return ep.onset < f1 and end >= f0


def _timing(eps) -> List[tuple]:
    return [(e.onset, e.detected, e.end, e.ongoing) for e in eps]


@pytest.fixture(scope="module")
def det() -> StuckTolerantDetector:
    return StuckTolerantDetector()


@pytest.fixture(scope="module")
def channel() -> pd.Series:
    return _simulate(seed=11)


@pytest.fixture(scope="module")
def params(det, channel) -> dict:
    p = det.calibrate(BOUND, _weeks(channel))
    assert p["usable"], p
    return p


@pytest.fixture(scope="module")
def faults(channel) -> Tuple[pd.Series, dict]:
    """Test week with an exact freeze (day 1) and a jittered freeze (day 4), 8 h each."""
    week = _test_week(channel)
    e0, e1, emask = _fault_window(week, day=1.0)
    week[emask] = float(week[e0])
    j0, j1, jmask = _fault_window(week, day=4.0)
    rng = np.random.default_rng(5)
    week[jmask] = np.round((float(week[j0]) + rng.normal(0.0, 2 * SIGMA, int(jmask.sum()))) / STEP) * STEP
    return week, {"exact": (e0, e1), "jitter": (j0, j1)}


# ---------------------------------------------------------------------------


def test_detector_satisfies_protocol(det):
    assert isinstance(det, SiteDetector)
    assert det.detector_id == "stuck_tolerant"


def test_exact_freeze_is_detected(det, channel, params):
    week = _test_week(channel)
    f0, f1, mask = _fault_window(week)
    week[mask] = float(week[f0])
    eps = det.detect(BOUND, week.to_frame(KEY), params)
    hits = [e for e in eps if _overlaps(e, f0, f1)]
    assert len(hits) == 1
    ep = hits[0]
    assert ep.channel == KEY and ep.channels == (KEY,)
    # end = last sample of the flat window: the last frozen sample, or a
    # post-fault sample still within tolerance of the frozen level (the
    # 5th-95th percentile range absorbs a single outlying sample).
    gap = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES)
    assert f1 - FIVE_MIN <= ep.end < f1 + gap
    assert f0 - gap < ep.onset <= f0
    assert not ep.ongoing
    assert ep.detected <= f0 + pd.Timedelta(hours=params["min_hours"])
    # The clean part of the same week raises nothing at the fault-free level.
    clean = det.detect(BOUND, _test_week(channel).to_frame(KEY), params)
    assert not [e for e in clean if _overlaps(e, f0, f1)]


def test_freeze_with_jitter_is_detected(det, channel, params):
    week = _test_week(channel)
    f0, f1, mask = _fault_window(week)
    rng = np.random.default_rng(7)
    jitter_sigma = 2 * SIGMA  # twice the simulated noise floor
    week[mask] = np.round((float(week[f0]) + rng.normal(0.0, jitter_sigma, int(mask.sum()))) / STEP) * STEP
    assert week[mask].nunique() > 3  # really jittered, not an exact hold

    # The existing wall-clock gate (default epsilon) does not see it.
    # (Its named channels are fixed in src/config.py; the test feeds the
    # simulated series as one of them.)
    legacy = pd.DataFrame({"timestamp": week.index, "humidity": week.to_numpy()})
    carry = StuckCarry()
    wall = WallclockStuckDetector()
    alerts = wall.detect_chunk(legacy, carry) + wall.flush(carry)
    assert alerts == []

    eps = det.detect(BOUND, week.to_frame(KEY), params)
    assert any(_overlaps(e, f0, f1) for e in eps), (params, _timing(eps))


def test_clean_weeks_meet_budget_at_calibrated_params(det, channel, params):
    weeks = _weeks(channel)
    counts = [len(det.detect(BOUND, f, params)) for f in weeks.values()]
    assert meets_budget(budget_stats(counts)), counts
    assert params["clean_budget"] == budget_stats(counts)


def _plateau_channel(seed: int, plateau_hours: float, weeks: int = CLEAN_WEEKS) -> pd.Series:
    """A channel that holds exactly at a new random level every ``plateau_hours``."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(T0, periods=weeks * WEEK, freq="5min", tz="UTC")
    per = int(round(plateau_hours * 12))
    levels = np.round(rng.uniform(0.0, 1000.0, len(idx) // per + 1) / STEP) * STEP
    return pd.Series(levels[np.arange(len(idx)) // per], index=idx)


def test_calibration_prefers_shortest_duration_then_largest_tolerance(det):
    # (a) Exact 3 h plateaus: every 2 h window is flat whatever the
    # tolerance, so no 2 h pair meets the budget; at 4 h every window spans a
    # level change, so all tolerances meet it and the largest is chosen.
    p = det.calibrate(BOUND, _weeks(_plateau_channel(3, plateau_hours=3.0)))
    assert p["usable"], p
    assert (p["min_hours"], p["tolerance_factor"]) == (4.0, 8.0)

    # (b) The diurnal channel without control cycling: its peaks are flat
    # within noise for about 2 h, at a different level each day, so at 2 h
    # only a tight tolerance meets the budget, and it is preferred over any
    # 4 h pair.
    weeks = _weeks(_simulate(seed=4, weeks=CLEAN_WEEKS, cycle=0.0))
    p = det.calibrate(BOUND, weeks)
    assert p["usable"], p
    assert p["min_hours"] == 2.0
    chosen = p["tolerance_factor"]
    assert 0.0 < chosen < 8.0
    # The next larger factor at 2 h was rightly rejected: over budget on clean weeks.
    larger = min(f for f in (0.0, 1.0, 2.0, 4.0, 8.0) if f > chosen)
    trial = dict(p, tolerance=larger * p["noise_floor"], tolerance_factor=larger, dwell_values=[])
    counts = [len(det.detect(BOUND, f, trial)) for f in weeks.values()]
    assert not meets_budget(budget_stats(counts)), counts


def test_no_pair_meets_budget_gives_unusable_params_and_no_episode(det):
    # Exact 14 h plateaus at random levels: even the longest window (12 h)
    # at the tightest tolerance rests about once a day in clean weeks.
    series = _plateau_channel(9, plateau_hours=14.0, weeks=CLEAN_WEEKS + 1)
    p = det.calibrate(BOUND, _weeks(series))
    assert p["usable"] is False
    assert "budget" in p["reason"]
    assert_json_value(p)
    assert det.detect(BOUND, _test_week(series).to_frame(KEY), p) == []


def _light_like(seed: int, weeks: int = CLEAN_WEEKS + 1) -> pd.Series:
    """Rests at exactly 0 every night; daytime half-sine with persistent cloud variation."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(T0, periods=weeks * WEEK, freq="5min", tz="UTC")
    h = (idx - idx[0]).total_seconds().to_numpy() / 3600.0
    sun = np.clip(np.sin(2 * np.pi * (h - 6.0) / 24.0), 0.0, None)
    cloud = np.empty(h.size)
    cloud[0] = 0.0
    shocks = rng.normal(0.0, 0.03, h.size)
    for i in range(1, h.size):
        cloud[i] = 0.95 * cloud[i - 1] + shocks[i]
    x = 500.0 * sun * (1.0 + cloud) + rng.normal(0.0, 3.0, h.size) * (sun > 0)
    return pd.Series(np.round(np.clip(x, 0.0, None)), index=idx)


def test_dwell_value_is_not_a_fault(det):
    series = _light_like(21)
    p = det.calibrate(BOUND, _weeks(series))
    assert p["usable"], p
    assert any(abs(v) <= p["dwell_width"] for v in p["dwell_values"]), p["dwell_values"]

    week = _test_week(series)
    # A night at 0 (every night of the test week) gives no episode.
    assert det.detect(BOUND, week.to_frame(KEY), p) == []
    # A freeze at a daytime level does.
    f0 = week.index[0] + pd.Timedelta(days=3, hours=10)
    f1 = f0 + pd.Timedelta(hours=8)
    mask = (week.index >= f0) & (week.index < f1)
    level = float(week[f0])
    assert level > 10 * p["dwell_width"]
    week[mask] = level
    eps = det.detect(BOUND, week.to_frame(KEY), p)
    assert [e for e in eps if _overlaps(e, f0, f1)]


def test_gap_does_not_extend_or_break_run(det, channel, params):
    week = _test_week(channel)
    f0, f1, mask = _fault_window(week)
    week[mask] = float(week[f0])
    frame = week.to_frame(KEY)
    gap_minutes = 2 * SITE_DETECTOR_EPISODE_GAP_MINUTES  # longer than the merge gap
    # NaN gap in the middle of the freeze: does not break it.
    mid = f0 + pd.Timedelta(hours=4)
    frame.loc[(frame.index >= mid) & (frame.index < mid + pd.Timedelta(minutes=gap_minutes)), KEY] = np.nan
    # NaN gap right after the freeze: does not extend it.
    frame.loc[(frame.index >= f1) & (frame.index < f1 + pd.Timedelta(minutes=gap_minutes)), KEY] = np.nan
    base = [e for e in det.detect(BOUND, week.to_frame(KEY), params) if _overlaps(e, f0, f1)]
    hits = [e for e in det.detect(BOUND, frame, params) if _overlaps(e, f0, f1)]
    assert len(base) == 1
    assert len(hits) == 1
    assert hits[0].onset == base[0].onset
    # The NaN run right after the freeze does not extend it: the episode ends
    # on the last frozen (finite) sample.
    assert hits[0].end == f1 - FIVE_MIN <= base[0].end
    assert not hits[0].ongoing
    finite = frame[KEY].loc[hits[0].onset : hits[0].end].notna().sum()
    assert hits[0].evidence["sample_count"] == int(finite)
    assert hits[0].evidence["duration_hours"] == (hits[0].end - hits[0].onset).total_seconds() / 3600.0


def test_detected_is_after_onset_by_min_hours(det, channel, params, faults):
    week, _ = faults
    eps = det.detect(BOUND, week.to_frame(KEY), params)
    assert eps
    for e in eps:
        assert e.detected - e.onset == pd.Timedelta(hours=params["min_hours"])
        assert e.onset <= e.detected <= (e.end if e.end is not None else e.detected)


def test_frame_cut_does_not_change_episodes(det, params, faults):
    week, windows = faults
    frame = week.to_frame(KEY)
    whole = det.detect(BOUND, frame, params)
    assert all(any(_overlaps(e, *w) for e in whole) for w in windows.values())
    lookback = pd.Timedelta(hours=det.lookback_hours)
    j0, j1 = windows["jitter"]
    e0, e1 = windows["exact"]
    cuts = [j0 + pd.Timedelta(hours=5), e0 + pd.Timedelta(hours=1), e1 + pd.Timedelta(minutes=30), week.index[WEEK // 2]]
    gap = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES)
    split_ongoing = 0
    for b in cuts:
        first = det.detect(BOUND, frame.loc[: b - FIVE_MIN], params)
        second = det.detect(BOUND, frame.loc[b - lookback :], params)
        split_ongoing += any(e.ongoing for e in first)
        # Merge by onset: an episode of the later piece that continues one of
        # the earlier piece (that one was ongoing at the cut, or this one is
        # detected within the episode gap of its end) keeps the earlier onset
        # and detection and takes the later piece's end.
        tagged = [(e, 0) for e in first] + [(e, 1) for e in second]
        merged: List[list] = []
        for e, piece in sorted(tagged, key=lambda x: (x[0].onset, x[1])):
            if merged:
                prev = merged[-1]
                if prev[3] or e.detected - prev[2] < gap:
                    if piece > prev[4]:
                        prev[2], prev[3], prev[4] = e.end, e.ongoing, piece
                    continue
            merged.append([e.onset, e.detected, e.end, e.ongoing, piece])
        assert [tuple(m[:4]) for m in merged] == _timing(whole), b
    assert split_ongoing >= 1  # at least one cut falls inside a detected episode


def test_channel_of_any_unit_works(det, channel, faults):
    week, _ = faults
    clean = channel.iloc[: CLEAN_WEEKS * WEEK]
    reference = None
    for scale in (1.0, 1000.0, 0.001):
        p = det.calibrate(BOUND, _weeks(clean * scale))
        assert p["usable"], (scale, p)
        eps = det.detect(BOUND, (week * scale).to_frame(KEY), p)
        got = (p["min_hours"], p["tolerance_factor"], _timing(eps))
        if reference is None:
            reference = got
            assert len(eps) >= 2
        assert got == reference, scale


def test_plan_binds_only_scorable_channels(det):
    def b(key, role="indoor_sensor", quantity="relative_humidity", status="measured", unit="%"):
        return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status=status)

    bindings = [
        b("Temperature_Air", quantity="relative_humidity"),
        b("RH_percent", quantity="air_temperature", unit="degC"),
        b("pipe_1", role="heating_circuit", quantity="water_temperature", status="suspect"),
        b("ghost", status="placeholder"),
        b("filled", status="imputed"),
        b("weather", role="outdoor_sensor"),
        b("misc", role="unclassified"),
    ]
    plan = det.plan(bindings)
    assert plan == [
        Bound("Temperature_Air", ("Temperature_Air",)),
        Bound("RH_percent", ("RH_percent",)),
        Bound("pipe_1", ("pipe_1",)),
    ]
    assert det.plan([]) == []


def test_evidence_is_json_and_has_no_series(det, params, faults):
    assert_json_value(params)
    week, _ = faults
    eps = det.detect(BOUND, week.to_frame(KEY), params)
    assert eps
    expected = {"frozen_level", "spread", "tolerance", "dwell_width", "min_hours", "clean_spread_quantiles", "duration_hours", "sample_count"}
    for e in eps:
        assert_json_value(e.evidence)
        assert set(e.evidence) == expected
        assert e.evidence["sample_count"] > 20  # an aggregate over many samples ...
        flat = [v for v in e.evidence.values() if isinstance(v, (list, tuple))]
        assert all(len(v) < e.evidence["sample_count"] for v in flat)  # ... and no series of them
        assert e.evidence["clean_spread_quantiles"] == params["clean_spread_quantiles"]
        assert e.evidence["dwell_width"] == params["dwell_width"]


def test_calibrate_signature_has_no_fault_input(det):
    # ADR-048 D1: a kind that declares accepts_site_context takes the site context (stored config and bindings) as its only further calibration input; never fault data.
    accepts = getattr(StuckTolerantDetector, "accepts_site_context", False) is True
    expected = ["bound", "clean_frames_by_week", "context"] if accepts else ["bound", "clean_frames_by_week"]
    assert list(inspect.signature(det.calibrate).parameters) == expected
    class_params = inspect.signature(StuckTolerantDetector.calibrate).parameters
    assert list(class_params) == ["self"] + expected
    if accepts:
        assert class_params["context"].default is None
    for name in class_params:
        for word in ("fault", "inject", "event", "label", "test"):
            assert word not in name, f"calibrate parameter {name!r} contains {word!r}"
