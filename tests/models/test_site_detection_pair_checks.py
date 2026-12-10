"""Pair checks: psychrometric, air vs canopy, redundant pair (PR-9; ADR-030 §7).

Every series is simulated here: air temperature with a diurnal cycle and a
day-to-day level, canopy temperature following it with an hour-dependent gap,
RH, and a humidity-deficit channel measured with its own noise (or, in the
derived variant, exactly the Tetens value of the same T and RH).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.config import (
    RESIDUAL_RULE_K_GRID,
    RESIDUAL_RULE_WINDOW_MINUTES,
    SITE_DETECTOR_ALERTING_ENABLED,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
)
from src.models.psychrometric_validator import calculate_humidity_deficit
from src.models.site_detection import (
    Bound,
    ChannelBinding,
    Inactive,
    SiteDetector,
    assert_json_value,
    registered_detectors,
)
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.pair_checks import (
    DERIVED_REASON,
    AirCanopyPairCheck,
    PsychrometricPairCheck,
    RedundantPairCheck,
)

STEP = pd.Timedelta(minutes=5)
WEEK0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
SAMPLES_PER_WEEK = 7 * 24 * 12
LOC = "compartment:1"
AIR, CANOPY, RH, HD = "ch_01", "ch_02", "ch_03", "ch_04"
N_CLEAN = SITE_DETECTOR_MIN_CLEAN_WEEKS + 2
HELD_OUT = (20, 21, 22, 23)


def _b(key, quantity, *, role="indoor_sensor", status="measured", location=LOC, unit=""):
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location=location, status=status)


SITE = [
    _b(AIR, "air_temperature", unit="degC"),
    _b(CANOPY, "canopy_temperature", unit="degC"),
    _b(RH, "relative_humidity", unit="%"),
    _b(HD, "humidity_deficit", unit="g/m3"),
]


def _tetens(t, rh):
    return np.array([calculate_humidity_deficit(float(a), float(b)) for a, b in zip(t, rh, strict=True)])


def _ar1(rng, n, sd, phi=0.98):
    """Slowly wandering noise (AR(1), stationary sd ``sd``): probes drift a little between samples."""
    e = rng.normal(0.0, sd * np.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + e[i]
    return out


def _week(week, *, derived=False, air_day=None, wander=True):
    """One simulated week.

    ``air_day`` (7 values) fixes the day-level air temperature offsets;
    ``wander=False`` drops the slow probe wander (white sensor noise only).
    """
    rng = np.random.default_rng(1000 + week)
    idx = pd.date_range(WEEK0 + pd.Timedelta(days=7 * week), periods=SAMPLES_PER_WEEK, freq=STEP)
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    t_days = np.arange(SAMPLES_PER_WEEK) * STEP / pd.Timedelta(days=1)
    mid = np.arange(-1, 8) + 0.5
    day_air = rng.normal(0.0, 1.5, mid.size) if air_day is None else np.r_[air_day[0], air_day, air_day[-1]]
    day_rh = rng.normal(0.0, 3.0, mid.size)
    air = (
        22.0
        + 4.0 * np.sin(2 * np.pi * (hour - 9.0) / 24.0)
        + np.interp(t_days, mid, day_air)
        + rng.normal(0.0, 0.1, idx.size)
    )
    # canopy follows air with a gap that depends on the hour: warmer by day, cooler by night.
    gap = 0.5 + 1.5 * np.sin(2 * np.pi * (hour - 7.0) / 24.0)
    canopy = air + gap + rng.normal(0.0, 0.15, idx.size) + wander * _ar1(rng, idx.size, 0.2)
    rh = np.clip(
        70.0 - 8.0 * np.sin(2 * np.pi * (hour - 9.0) / 24.0) + np.interp(t_days, mid, day_rh) + rng.normal(0.0, 1.0, idx.size),
        5.0,
        95.0,
    )
    hd_calc = _tetens(air, rh)
    hd = hd_calc if derived else hd_calc + rng.normal(0.0, 0.3, idx.size) + wander * _ar1(rng, idx.size, 0.15)
    return pd.DataFrame({AIR: air, CANOPY: canopy, RH: rh, HD: hd}, index=idx)


@pytest.fixture(scope="module")
def clean_weeks():
    return {WEEK0 + pd.Timedelta(days=7 * w): _week(w) for w in range(N_CLEAN)}


@pytest.fixture(scope="module")
def derived_weeks():
    return {WEEK0 + pd.Timedelta(days=7 * w): _week(w, derived=True) for w in range(N_CLEAN)}


@pytest.fixture(scope="module")
def held_out():
    return [_week(w) for w in HELD_OUT]


def _only_bound(detector, bindings):
    plan = detector.plan(bindings)
    assert len(plan) == 1 and isinstance(plan[0], Bound), plan
    return plan[0]


@pytest.fixture(scope="module")
def psy(clean_weeks):
    det = PsychrometricPairCheck()
    bound = _only_bound(det, SITE)
    return det, bound, det.calibrate(bound, clean_weeks)


@pytest.fixture(scope="module")
def air_canopy(clean_weeks):
    det = AirCanopyPairCheck()
    bound = _only_bound(det, SITE)
    return det, bound, det.calibrate(bound, clean_weeks)


def _overlaps(episodes, start, end, last_ts):
    for e in episodes:
        e_end = last_ts if e.end is None else e.end
        if e.onset <= end and e_end >= start:
            return True
    return False


def _fault_window(frame, day=3, start_hour=8, hours=12):
    start = frame.index[0] + pd.Timedelta(days=day, hours=start_hour)
    return start, start + pd.Timedelta(hours=hours) - STEP


# --- registry / config ---------------------------------------------------------------------


def test_registered_after_stuck_tolerant_and_alerting_on_for_pr_g3_ids():
    ids = [d.detector_id for d in registered_detectors()]
    assert ids == ["stuck_tolerant", "pair_psychrometric", "pair_air_canopy", "pair_redundant"]
    for det in registered_detectors()[1:]:
        assert isinstance(det, SiteDetector)
        assert det.lookback_hours == max(RESIDUAL_RULE_WINDOW_MINUTES) / 60.0
    # Gate PR-G3 (ADR-030 section 12, Eugene 2026-12-10) switched on stuck_tolerant and pair_air_canopy only.
    assert SITE_DETECTOR_ALERTING_ENABLED["stuck_tolerant"] is True
    assert SITE_DETECTOR_ALERTING_ENABLED["pair_psychrometric"] is False
    assert SITE_DETECTOR_ALERTING_ENABLED["pair_air_canopy"] is True
    assert SITE_DETECTOR_ALERTING_ENABLED["pair_redundant"] is False


# --- psychrometric -------------------------------------------------------------------------


def test_psychrometric_inactive_without_deficit_channel():
    plan = PsychrometricPairCheck().plan([b for b in SITE if b.channel_key != HD])
    assert len(plan) == 1 and isinstance(plan[0], Inactive)
    assert plan[0].reason.startswith("missing: indoor_sensor/humidity_deficit")


def test_psychrometric_unusable_when_deficit_is_derived(derived_weeks):
    det = PsychrometricPairCheck()
    bound = _only_bound(det, SITE)
    params = det.calibrate(bound, derived_weeks)
    assert params["usable"] is False
    assert params["reason"] == DERIVED_REASON
    assert params["reason"] == "derived: humidity deficit is computed from temperature and humidity"
    assert det.detect(bound, next(iter(derived_weeks.values())), params) == []


def test_psychrometric_independent_deficit_is_usable(psy):
    _, _, params = psy
    assert params["usable"] is True, params
    assert params["residual_robust_std"] > 0.1


def test_psychrometric_flags_rh_offset_when_deficit_is_independent(psy, held_out):
    det, bound, params = psy
    clean = held_out[0]
    start, end = _fault_window(clean)
    faulty = clean.copy()
    faulty.loc[start:end, RH] += 10.0
    assert faulty[RH].max() <= 100.0
    last = clean.index[-1]
    assert not _overlaps(det.detect(bound, clean, params), start, end, last)
    assert _overlaps(det.detect(bound, faulty, params), start, end, last)


def test_psychrometric_residual_is_nan_where_tetens_raises():
    det = PsychrometricPairCheck()
    bound = _only_bound(det, SITE)
    idx = pd.date_range(WEEK0, periods=3, freq=STEP)
    frame = pd.DataFrame({AIR: [20.0, 20.0, -300.0], RH: [50.0, 150.0, 50.0], HD: [9.0, 9.0, 9.0]}, index=idx)
    r = det.residual(bound, frame)
    assert np.isfinite(r.iloc[0])
    assert np.isnan(r.iloc[1]) and np.isnan(r.iloc[2])


# --- air vs canopy -------------------------------------------------------------------------


def test_air_canopy_inactive_without_canopy_channel():
    plan = AirCanopyPairCheck().plan([b for b in SITE if b.channel_key != CANOPY])
    assert len(plan) == 1 and isinstance(plan[0], Inactive)
    assert plan[0].reason == "missing: indoor_sensor/canopy_temperature"


def test_air_canopy_flags_offset_inside_each_channels_normal_range(air_canopy, clean_weeks):
    det, bound, params = air_canopy
    assert params["usable"] is True, params
    # A mild day: the air level of each day is at its usual mean.
    clean = _week(HELD_OUT[1], air_day=np.zeros(7))
    start, end = _fault_window(clean)
    faulty = clean.copy()
    faulty.loc[start:end, CANOPY] += 1.5

    pooled = pd.concat(clean_weeks.values())
    edited = faulty.loc[start:end]
    for key in (AIR, CANOPY):
        band = pooled[key].groupby(pooled.index.hour).quantile([0.01, 0.99]).unstack()
        lo = band[0.01].reindex(edited.index.hour).to_numpy()
        hi = band[0.99].reindex(edited.index.hour).to_numpy()
        vals = edited[key].to_numpy()
        assert np.all((vals >= lo) & (vals <= hi)), key

    last = clean.index[-1]
    assert not _overlaps(det.detect(bound, clean, params), start, end, last)
    assert _overlaps(det.detect(bound, faulty, params), start, end, last)


def test_air_canopy_ignores_the_normal_hourly_gap(air_canopy):
    det, bound, params = air_canopy
    # Two clean days (the first gives the window its lookback) whose only
    # structure in canopy - air is the usual day/night gap plus white noise.
    days = _week(HELD_OUT[2], wander=False).iloc[: 24 * 12 * 2]
    gap = days[CANOPY] - days[AIR]
    by_hour = gap.groupby(gap.index.hour).mean()
    assert by_hour.max() - by_hour.min() > 2.5  # the usual day/night gap is large
    assert det.detect(bound, days, params) == []
    # Not vacuous: with one centre for every hour the same gap would alert.
    flat = dict(params)
    centres = params["hour_scale"]["centre"]
    one = float(np.median(list(centres.values())))
    flat["hour_scale"] = {"centre": {h: one for h in centres}, "scale": params["hour_scale"]["scale"]}
    assert det.detect(bound, days, flat) != []


# --- redundant pair ------------------------------------------------------------------------


def test_redundant_pair_binds_same_quantity_and_location_only():
    bindings = [
        _b("t_b", "air_temperature"),
        _b("t_a", "air_temperature"),
        _b("t_c", "air_temperature"),
        _b("t_other_room", "air_temperature", location="compartment:2"),
        _b("rh_1", "relative_humidity"),
        _b("x_none_1", "co2", location=None),
        _b("x_none_2", "co2", location=None),
        _b("t_dup", "air_temperature", status="duplicate"),
        _b("t_out", "air_temperature", role="outdoor_sensor"),
    ]
    plan = RedundantPairCheck().plan(bindings)
    assert all(isinstance(p, Bound) for p in plan)
    assert [(p.binding_key, p.channels) for p in plan] == [
        ("t_a|t_b", ("t_a", "t_b")),
        ("t_a|t_c", ("t_a", "t_c")),
        ("t_b|t_c", ("t_b", "t_c")),
        ("x_none_1|x_none_2", ("x_none_1", "x_none_2")),
    ]


def test_redundant_pair_single_channel_is_inactive():
    plan = RedundantPairCheck().plan(SITE)
    assert plan == [Inactive("pair_redundant", "missing: second indoor_sensor of one quantity")]


def test_redundant_pair_flags_offset_on_one_probe():
    def site_week(w):
        f = _week(w)
        rng = np.random.default_rng(50 + w)
        return pd.DataFrame({"p1": f[AIR], "p2": f[AIR] + rng.normal(0.0, 0.1, len(f))}, index=f.index)

    det = RedundantPairCheck()
    bound = _only_bound(det, [_b("p2", "air_temperature"), _b("p1", "air_temperature")])
    assert bound.channels == ("p1", "p2")
    params = det.calibrate(bound, {w: site_week(w) for w in range(N_CLEAN)})
    assert params["usable"] is True, params
    clean = site_week(HELD_OUT[3])
    start, end = _fault_window(clean)
    faulty = clean.copy()
    faulty.loc[start:end, "p2"] += 1.0
    last = clean.index[-1]
    assert not _overlaps(det.detect(bound, clean, params), start, end, last)
    eps = det.detect(bound, faulty, params)
    assert _overlaps(eps, start, end, last)
    assert all(e.channels == ("p1", "p2") for e in eps)


# --- shared behaviour ----------------------------------------------------------------------


@pytest.mark.parametrize("status", ["imputed", "placeholder"])
def test_unusable_status_channel_is_not_bound(status):
    bindings = [b if b.channel_key != CANOPY else _b(CANOPY, "canopy_temperature", status=status) for b in SITE]
    plan = AirCanopyPairCheck().plan(bindings)
    assert plan == [Inactive("pair_air_canopy", f"channel {CANOPY} is {status}")]
    # Nor does the redundant pair take it.
    assert all(CANOPY not in p.channels for p in RedundantPairCheck().plan(bindings) if isinstance(p, Bound))


def test_clean_weeks_meet_budget_at_calibrated_k(psy, air_canopy, held_out):
    for det, bound, params in (psy, air_canopy):
        assert params["usable"] is True, params
        assert params["window_minutes"] in RESIDUAL_RULE_WINDOW_MINUTES
        assert params["k"] in RESIDUAL_RULE_K_GRID
        assert meets_budget(params["clean_budget"])
        counts = [len(det.detect(bound, week, params)) for week in held_out]
        assert meets_budget(budget_stats(counts)), (det.detector_id, counts)


def test_calibrate_needs_enough_clean_weeks(clean_weeks):
    det = AirCanopyPairCheck()
    bound = _only_bound(det, SITE)
    few = dict(list(clean_weeks.items())[: SITE_DETECTOR_MIN_CLEAN_WEEKS - 1])
    params = det.calibrate(bound, few)
    assert params["usable"] is False
    assert params["reason"].startswith("calibrating:")


def _faulty_canopy(held_out):
    clean = held_out[1]
    start, end = _fault_window(clean)
    faulty = clean.copy()
    faulty.loc[start:end, CANOPY] += 3.0
    return faulty


def test_episode_lists_both_channels_and_says_pair(air_canopy, held_out):
    det, bound, params = air_canopy
    eps = det.detect(bound, _faulty_canopy(held_out), params)
    assert eps
    for e in eps:
        assert e.channel == AIR
        assert e.channels == (AIR, CANOPY)
        assert e.evidence["verdict"] == "pair"
        assert e.onset <= e.detected
        assert e.evidence["k"] == params["k"]
        assert e.evidence["window_minutes"] == params["window_minutes"]
        assert 0.0 <= e.evidence["share_beyond_k"] <= 1.0
        assert set(e.evidence["clean_band"]) == {"median", "scale"}
        assert e.evidence["residual_mean"] > e.evidence["clean_band"]["median"]


def test_evidence_is_json_and_has_no_series(psy, air_canopy, held_out):
    _, _, psy_params = psy
    det, bound, params = air_canopy
    assert_json_value(params)
    assert_json_value(psy_params)
    eps = det.detect(bound, _faulty_canopy(held_out), params)
    assert eps
    for e in eps:
        assert_json_value(e.evidence)

        def walk(v):
            assert not isinstance(v, (list, tuple, np.ndarray, pd.Series)), v
            if isinstance(v, dict):
                for x in v.values():
                    walk(x)

        walk(e.evidence)


def test_binding_ignores_channel_names():
    # Keys say the opposite of what each channel measures.
    misleading = [
        _b("canopy_temperature_probe", "air_temperature"),
        _b("air_temperature_probe", "canopy_temperature"),
        _b("humidity_deficit_hd", "relative_humidity"),
        _b("rh_relative_humidity", "humidity_deficit"),
    ]
    assert _only_bound(AirCanopyPairCheck(), misleading).channels == (
        "canopy_temperature_probe",
        "air_temperature_probe",
    )
    assert _only_bound(PsychrometricPairCheck(), misleading).channels == (
        "canopy_temperature_probe",
        "humidity_deficit_hd",
        "rh_relative_humidity",
    )
    # A key that names a quantity does not make a channel of it.
    named_only = [_b("canopy_temperature", "par"), _b("air_temperature", "air_temperature")]
    assert AirCanopyPairCheck().plan(named_only) == [
        Inactive("pair_air_canopy", "missing: indoor_sensor/canopy_temperature")
    ]
