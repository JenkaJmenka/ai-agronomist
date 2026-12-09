"""Relation-residual layer on a small simulated site (ADR-029 §2). No tenant data.

The site is built here: 5-minute data on harness weeks; diurnal light with a
cloud factor per day; outdoor temperature with a daily cycle; indoor temperature
driven by light 30 minutes earlier and by the outdoor temperature, plus AR(1)
noise; humidity driven by the indoor temperature, plus AR(1) noise. The
detector is fitted on ``FIT_WEEKS``; events go into ``EVENT_WEEK``, which it has
not seen. Faults are made with the harness's own ``inject``.
"""

from __future__ import annotations

import inspect
from collections import Counter

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.corpus import timestamps
from tests.research.injection.faults import (
    FaultEvent,
    clean_hour_band,
    fault_spec,
    inject,
)
from tests.research.injection.metrics import Alert, episodes, hit_window
from tests.research.injection.weeks import week_slice, week_start
from tests.research.relation.channels import ChannelTable, build_plan
from tests.research.relation.detector import RelationResidualDetector
from tests.research.relation.features import build_features, channel_frame, lag_name
from tests.research.relation.models import (
    BoostedTreesRelationModel,
    RelationModel,
    RidgeRelationModel,
    make_model,
    out_of_fold,
    residuals,
)
from tests.research.relation.response import OFFSET, STUCK, UNDEFINED, response
from tests.research.relation.rule import (
    BUDGET_MEDIAN,
    BUDGET_P90,
    DEFAULT_WINDOW_SHARE,
    K_GRID,
    K_STEP,
    HourScale,
    alert_mask,
    calibrate_k,
    fit_scale,
    mask_alerts,
)

FIT_WEEKS = (0, 1, 4, 5, 6, 8)
EVENT_WEEK = 13  # also a harness clean week, so clean_hour_band covers it
SAMPLES_PER_WEEK = 7 * 288
EVENT_DAY = 2  # day 3 of the week, as in the harness schedule

TEMP, RH, LIGHT, OUTDOOR = "temperature", "humidity", "light", "outdoor_temp"

TABLE = ChannelTable.from_rows(
    [
        {"channel_key": TEMP, "role": "indoor_sensor", "status": "measured"},
        {"channel_key": RH, "role": "indoor_sensor", "status": "measured"},
        {"channel_key": LIGHT, "role": "exogenous_weather", "status": "measured"},
        {"channel_key": OUTDOOR, "role": "exogenous_weather", "status": "measured"},
    ]
)


def _ar1(rng, n, rho, sigma):
    e = rng.normal(0.0, sigma, n)
    out = np.empty(n)
    acc = 0.0
    for i in range(n):
        acc = rho * acc + e[i]
        out[i] = acc
    return out


def sim_week(k: int) -> pd.DataFrame:
    rng = np.random.default_rng(1000 + 17 * k)
    ts = pd.date_range(week_start(k), periods=SAMPLES_PER_WEEK, freq="5min")
    n = ts.size
    hour = (ts.hour + ts.minute / 60.0).to_numpy()
    day = ((ts - ts[0]) // pd.Timedelta(days=1)).to_numpy()
    cloud = rng.uniform(0.3, 1.0, 7)[day]
    daylight = np.clip(np.sin((hour - 6.0) / 12.0 * np.pi), 0.0, None)
    light = 600.0 * daylight * cloud * (1.0 + _ar1(rng, n, 0.95, 0.02))
    light = np.clip(light + rng.uniform(0.0, 2.0, n), 0.0, None)
    outdoor = (
        10.0 + 4.0 * np.sin((hour - 9.0) / 24.0 * 2 * np.pi) + rng.normal(0.0, 2.0, 7)[day]
        + _ar1(rng, n, 0.98, 0.1)
    )
    light_30_min_ago = np.concatenate([np.zeros(6), light[:-6]])
    temp = 15.0 + 0.012 * light_30_min_ago + 0.35 * outdoor + _ar1(rng, n, 0.9, 0.1) + rng.normal(0, 0.05, n)
    rh = 92.0 - 1.6 * (temp - 15.0) + _ar1(rng, n, 0.9, 0.2)
    return pd.DataFrame(
        {
            "Timestamp": ts,
            OUTDOOR: np.round(outdoor, 2),
            LIGHT: np.round(light, 1),
            TEMP: np.round(temp, 2),
            RH: np.round(rh, 1),
        }
    )


@pytest.fixture(scope="module")
def fit_frames():
    return [sim_week(k) for k in FIT_WEEKS]


@pytest.fixture(scope="module")
def site(fit_frames):
    """The whole simulated site (fit weeks and the event week), clean."""
    return pd.concat([*fit_frames, sim_week(EVENT_WEEK)], ignore_index=True)


@pytest.fixture(scope="module")
def det_1h(fit_frames):
    return RelationResidualDetector(TABLE, window_minutes=60).fit(fit_frames)


def _event(family: str, variant: str, hour: int) -> FaultEvent:
    spec = fault_spec(family, variant)
    onset = week_start(EVENT_WEEK) + pd.Timedelta(days=EVENT_DAY, hours=hour)
    return FaultEvent(family, variant, EVENT_WEEK, onset, onset + spec.duration, (spec.channel,))


def _in_window(alerts, event: FaultEvent, channel: str | None = None):
    lo, hi = hit_window(event)
    return [a for a in alerts if lo <= a.timestamp <= hi and (channel is None or a.channel == channel)]


def _alert_details_in_window(det, frame, event, channel):
    lo, hi = hit_window(event)
    return [d for d in det.alert_details(frame) if lo <= d.alert.timestamp <= hi and d.alert.channel == channel]


# -- features and models ---------------------------------------------------


def test_no_target_lag_in_features_by_default(fit_frames):
    frame = channel_frame(fit_frames[0])
    x = build_features(frame, RH, [TEMP, LIGHT, OUTDOOR])
    assert not [c for c in x.columns if c.startswith(RH)]
    assert lag_name(TEMP, 0) in x.columns and lag_name(LIGHT, 60) in x.columns
    assert {"hour_sin", "hour_cos"} <= set(x.columns)
    ablation = build_features(frame, RH, [TEMP, LIGHT, OUTDOOR], include_target_lags=True)
    target_cols = [c for c in ablation.columns if c.startswith(RH)]
    assert target_cols == [lag_name(RH, m) for m in (5, 15, 30, 60)]  # never lag 0
    # The models follow the default too.
    model = RidgeRelationModel(build_plan(TABLE)).fit(fit_frames[:2])
    for target, names in model.feature_names_.items():
        assert not [c for c in names if c.startswith(target + "@")]


def test_ridge_and_boosted_trees_share_one_interface(fit_frames):
    plan = build_plan(TABLE)
    held = channel_frame(sim_week(EVENT_WEEK))
    outputs = []
    for family, cls in (("ridge", RidgeRelationModel), ("boosted_trees", BoostedTreesRelationModel)):
        model = make_model(family, plan)
        assert isinstance(model, cls) and isinstance(model, RelationModel)
        assert model.fit(fit_frames[:3]) is model
        pred = model.predict(held)
        assert list(pred.columns) == list(plan.target_keys)
        assert pred.index.equals(held.index)
        res = residuals(model, held)
        for t in plan.target_keys:
            # It learned the relation: residual spread well below the target's own spread.
            assert np.nanstd(res[t]) < 0.5 * np.nanstd(held[t])
        outputs.append(pred)
    assert outputs[0].shape == outputs[1].shape


def test_fit_is_deterministic_for_a_seed(fit_frames):
    held = sim_week(EVENT_WEEK)
    plan = build_plan(TABLE)
    a = BoostedTreesRelationModel(plan, seed=3).fit(fit_frames[:3]).predict(held)
    b = BoostedTreesRelationModel(plan, seed=3).fit(fit_frames[:3]).predict(held)
    pd.testing.assert_frame_equal(a, b)
    d1 = RelationResidualDetector(TABLE, family="boosted_trees", seed=3).fit(fit_frames[:3])
    d2 = RelationResidualDetector(TABLE, family="boosted_trees", seed=3).fit(fit_frames[:3])
    assert d1.k_ == d2.k_
    assert d1.alerts(held) == d2.alerts(held)


# -- rule -------------------------------------------------------------------


def test_scale_is_per_hour_bucket():
    idx = pd.date_range(week_start(0), periods=4 * SAMPLES_PER_WEEK, freq="5min")
    hour = idx.hour.to_numpy()
    sigma = np.where(hour < 6, 0.2, np.where((hour >= 12) & (hour < 18), 2.0, 1.0))
    rng = np.random.default_rng(7)
    res = pd.DataFrame({"x": rng.normal(0.0, 1.0, idx.size) * sigma}, index=idx)
    scale = HourScale.fit(res)
    at = pd.DatetimeIndex([week_start(5) + pd.Timedelta(hours=3), week_start(5) + pd.Timedelta(hours=14)])
    night, noon = scale.scale("x", at)
    assert night == pytest.approx(0.2, rel=0.15)
    assert noon == pytest.approx(2.0, rel=0.15)
    z = scale.z(pd.DataFrame({"x": [1.0, 1.0]}, index=at))["x"].to_numpy()
    assert abs(z[0]) > 4.0  # five night sigmas
    assert abs(z[1]) < 1.0  # half a noon sigma


def test_single_large_residual_is_not_an_alert(det_1h):
    week = sim_week(EVENT_WEEK)
    i = 3 * 288 + 156  # day 4, 13:00
    spiked = week.copy()
    spiked.loc[i, TEMP] += 30 * det_1h.scale_.global_scale_[TEMP]
    _, _, z, _ = det_1h.score(spiked)
    assert abs(z[TEMP].iloc[i]) >= det_1h.k_  # the residual is large ...
    t0 = week.loc[i, "Timestamp"]
    near = [
        a for a in det_1h.alerts(spiked)
        if t0 - pd.Timedelta(hours=1) <= a.timestamp <= t0 + pd.Timedelta(hours=2)
    ]
    assert near == []  # ... and alone it is not an alert


def test_window_needs_the_share_of_its_samples():
    idx = pd.date_range(week_start(0), periods=48, freq="5min")
    z = pd.DataFrame({"x": np.zeros(48)}, index=idx)
    z.iloc[10:19, 0] = 9.0  # 9 of 12 samples of an hour: below 0.8
    assert not alert_mask(z, 3.0, 60, DEFAULT_WINDOW_SHARE)["x"].any()
    z.iloc[10:20, 0] = 9.0  # 10 of 12: at the share
    assert alert_mask(z, 3.0, 60, DEFAULT_WINDOW_SHARE)["x"].sum() >= 1


def test_calibrate_k_meets_budget_on_clean_weeks(fit_frames):
    plan = build_plan(TABLE)
    oof = out_of_fold(lambda: RidgeRelationModel(plan), fit_frames)
    by_week = {k: r for k, (_, r) in zip(FIT_WEEKS, oof)}
    L, m = 60, DEFAULT_WINDOW_SHARE
    k = calibrate_k(by_week, L, m)
    assert k is not None
    scale = fit_scale(by_week)

    def per_week(level):
        return [len(episodes(mask_alerts(alert_mask(scale.z(r), level, L, m)))) for r in by_week.values()]

    def ok(counts):
        return np.median(counts) <= BUDGET_MEDIAN and np.percentile(counts, 90) <= BUDGET_P90

    assert ok(per_week(k))
    lower = round(k - K_STEP, 6)
    assert lower >= K_GRID[0], "the simulated site should need more than the lowest level"
    assert not ok(per_week(lower))


def test_calibrate_k_takes_clean_data_only():
    assert list(inspect.signature(calibrate_k).parameters) == ["clean_residuals_by_week", "L", "m"]


# -- response -----------------------------------------------------------------


def test_response_is_undefined_when_predictors_do_not_move(det_1h):
    levels = det_1h.levels_[RH]
    n = 72
    rng = np.random.default_rng(1)
    obs = 80.0 + rng.normal(0.0, levels.noise_floor, n)
    still = np.full(n, 80.0) + rng.normal(0.0, 0.1 * levels.noise_floor, n)
    assert response(obs, still, levels).verdict == UNDEFINED
    # Same observation, a prediction that moves: now the test can speak.
    moving = 80.0 + np.linspace(0.0, 20 * levels.noise_floor, n)
    assert response(obs, moving, levels).verdict == STUCK


# -- detector on injected faults ---------------------------------------------------


def test_decoupled_light_and_temperature_is_flagged(site, det_1h):
    event = _event("decouple_temp_up", "delta_3", hour=14)  # light falls in the afternoon
    edited_site, report = inject(site, [event], seed=0)
    clean = week_slice(site, EVENT_WEEK)
    edited = week_slice(edited_site, EVENT_WEEK)
    lo, hi = hit_window(event)
    ts = timestamps(clean)
    in_win = ((ts >= lo) & (ts <= hi)).to_numpy()
    changed = (edited[TEMP].to_numpy() != clean[TEMP].to_numpy())

    # The event is what the test says: light falls, the edit lifts temperature by degrees.
    on = (ts >= event.onset).to_numpy() & (ts < event.end).to_numpy()
    assert clean[LIGHT].to_numpy()[on][-1] < clean[LIGHT].to_numpy()[on][0]
    assert (edited[TEMP] - clean[TEMP]).max() >= 2.0
    assert report.events[0].samples > 0

    # 1) A per-channel band check on the clean per-hour 1st-99th band flags nothing new.
    hours = ts.dt.hour.to_numpy()
    for ch in (TEMP, LIGHT, OUTDOOR, RH):
        band = clean_hour_band(site, ch)
        lo_b, hi_b = band["p01"].to_numpy()[hours], band["p99"].to_numpy()[hours]

        def flags(frame, ch=ch, lo_b=lo_b, hi_b=hi_b):
            v = frame[ch].to_numpy()
            return set(np.flatnonzero(in_win & ((v < lo_b - 1e-9) | (v > hi_b + 1e-9))))

        assert flags(edited) <= flags(clean)
        if ch == TEMP:
            assert not (flags(edited) & set(np.flatnonzero(changed)))

    # 2) The relation detector alerts in the event window, and not in the clean run's.
    assert _in_window(det_1h.alerts(edited), event, TEMP)
    assert _in_window(det_1h.alerts(clean), event) == []


def test_humidity_stuck_with_jitter_reads_stuck(site, fit_frames):
    det = RelationResidualDetector(TABLE, window_minutes=360, include_target_lags=False).fit(fit_frames)
    event = _event("humidity_stuck", "8h_sigma_0.5", hour=6)  # predictors move in the morning
    edited = week_slice(inject(site, [event], seed=0)[0], EVENT_WEEK)
    details = _alert_details_in_window(det, edited, event, RH)
    assert details, "no humidity alert in the event window"
    verdicts = Counter(d.verdict for d in details)
    assert verdicts.most_common(1)[0][0] == STUCK, verdicts
    assert all(RH in d.targets_in_window for d in details)
    clean = week_slice(site, EVENT_WEEK)
    assert _in_window(det.alerts(clean), event, RH) == []


def test_humidity_offset_reads_offset(site, fit_frames):
    det = RelationResidualDetector(TABLE, window_minutes=360).fit(fit_frames)
    event = _event("humidity_offset", "+10_12h", hour=6)
    edited = week_slice(inject(site, [event], seed=0)[0], EVENT_WEEK)
    details = _alert_details_in_window(det, edited, event, RH)
    assert details, "no humidity alert in the event window"
    verdicts = Counter(d.verdict for d in details)
    assert verdicts.most_common(1)[0][0] == OFFSET, verdicts
    clean = week_slice(site, EVENT_WEEK)
    assert _in_window(det.alerts(clean), event, RH) == []


def test_alerts_are_harness_alerts_on_target_channels(site, det_1h):
    event = _event("decouple_temp_up", "delta_3", hour=14)
    edited = week_slice(inject(site, [event], seed=0)[0], EVENT_WEEK)
    alerts = det_1h.alerts(edited)
    assert alerts and all(isinstance(a, Alert) for a in alerts)
    assert {a.channel for a in alerts} <= {TEMP, RH}
    details = det_1h.alert_details(edited)
    assert [d.alert for d in details] == alerts
