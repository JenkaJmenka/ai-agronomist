"""ForecastResidualDetector on fake forecasters (ADR-029 §4). No pretrained package, no tenant data.

The site is synthetic: 5-minute channel frames on harness weeks with two
indoor targets and two weather covariates, declared by a channel table built
here.
"""

from __future__ import annotations

import inspect

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.detector_api import Detector
from tests.research.injection.weeks import week_start
from tests.research.relation import rule
from tests.research.relation.channels import ChannelTable
from tests.research.foundation import forecast_detector as fd
from tests.research.foundation.forecast_detector import ForecastResidualDetector, origins

TEMP, RH, LIGHT, OUTDOOR = "temperature", "humidity", "light", "outdoor_temp"
FIT_WEEKS = (0, 1, 4)
PERIOD_MIN = 5
SAMPLES_PER_HOUR = 60 // PERIOD_MIN
CONTEXT = 4 * 24 * SAMPLES_PER_HOUR  # four days, a test setting only

TABLE = ChannelTable.from_rows(
    [
        {"channel_key": TEMP, "role": "indoor_sensor", "status": "measured"},
        {"channel_key": RH, "role": "indoor_sensor", "status": "measured"},
        {"channel_key": LIGHT, "role": "exogenous_weather", "status": "measured"},
        {"channel_key": OUTDOOR, "role": "exogenous_weather", "status": "measured"},
    ],
    name="synthetic",
)


def site(weeks=FIT_WEEKS, seed=3, noise=0.05) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.DatetimeIndex(
        np.concatenate(
            [pd.date_range(week_start(k), periods=7 * 24 * SAMPLES_PER_HOUR, freq=f"{PERIOD_MIN}min")
             for k in weeks]
        )
    )
    hours = (idx.hour + idx.minute / 60.0).to_numpy()
    daylight = np.clip(np.sin((hours - 6.0) / 12.0 * np.pi), 0.0, None)
    return pd.DataFrame(
        {
            TEMP: 20.0 + 0.2 * daylight + rng.normal(0, noise, idx.size),
            RH: 70.0 - 0.3 * daylight + rng.normal(0, noise, idx.size),
            LIGHT: 500.0 * daylight + rng.uniform(0, 2, idx.size),
            OUTDOOR: 10.0 + 3.0 * daylight + rng.normal(0, noise, idx.size),
        },
        index=idx,
    )


class Persistence:
    """Repeats the last context value: it follows whatever the context holds."""

    name = "persistence"

    def __init__(self, covariate_support: str = "none") -> None:
        self.covariate_support = covariate_support

    def forecast(self, context, horizon, covariates):
        return np.full(horizon, context[-1])


class Recorder(Persistence):
    name = "recorder"

    def __init__(self, covariate_support: str = "none") -> None:
        super().__init__(covariate_support)
        self.calls: list[dict] = []

    def forecast(self, context, horizon, covariates):
        self.calls.append(
            {"context": np.array(context), "horizon": horizon,
             "covariates": None if covariates is None else {k: np.array(v) for k, v in covariates.items()}}
        )
        return super().forecast(context, horizon, covariates)


def detector(forecaster, horizon_hours=6, **kw) -> ForecastResidualDetector:
    return ForecastResidualDetector(
        forecaster, TABLE, horizon_hours=horizon_hours, context_length=CONTEXT, **kw
    )


@pytest.mark.parametrize("horizon_hours", fd.HORIZON_HOURS_CHOICES)
def test_forecast_origin_rolls_every_horizon(horizon_hours):
    frame = site(weeks=(0,))
    # The target counts samples, so a context's last value names its position.
    frame[TEMP] = np.arange(len(frame), dtype="float64")
    rec = Recorder()
    det = detector(rec, horizon_hours)
    pred = det.predict(frame)

    steps = horizon_hours * SAMPLES_PER_HOUR
    org = origins(frame.index, horizon_hours)
    assert (np.diff(org.asi8) == pd.Timedelta(hours=horizon_hours).value).all()
    assert all(o.hour % horizon_hours == 0 and o.minute == 0 for o in org)
    temp_calls = [c for c in rec.calls if np.array_equal(c["context"], np.floor(c["context"]))]
    # One forecast per target and origin after the first (the first has no context).
    assert len(temp_calls) == len(org) - 1
    assert all(c["horizon"] == steps for c in rec.calls)
    for o, c in zip(org[1:], temp_calls, strict=True):
        pos = frame.index.get_loc(o)
        assert c["context"][-1] == pos - 1  # the context ends at the sample before the origin
        assert len(c["context"]) == min(CONTEXT, pos)
    # Inside each horizon the forecast is constant (persistence of the origin's context).
    t = pred[TEMP].dropna()
    blocks = t.groupby(((t.index - org[0]) // pd.Timedelta(hours=horizon_hours))).nunique()
    assert (blocks == 1).all() and len(blocks) == len(org) - 1


@pytest.mark.parametrize("onset_hour", [1, 3, 9, 14, 23])
def test_origin_does_not_depend_on_event_onset(onset_hour):
    clean = site(weeks=(0,))
    edited = clean.copy()
    onset = week_start(0) + pd.Timedelta(days=2, hours=onset_hour, minutes=35)
    edited.loc[edited.index >= onset, RH] += 10.0

    assert origins(edited.index, 6).equals(origins(clean.index, 6))
    rec_clean, rec_edit = Recorder(), Recorder()
    p_clean = detector(rec_clean).predict(clean)
    p_edit = detector(rec_edit).predict(edited)
    assert len(rec_clean.calls) == len(rec_edit.calls)
    assert p_clean.isna().equals(p_edit.isna())
    # No entry point of the detector can be given an event or its onset.
    for fn in (ForecastResidualDetector.__init__, ForecastResidualDetector.fit,
               ForecastResidualDetector.predict, ForecastResidualDetector.alerts, origins):
        params = " ".join(inspect.signature(fn).parameters).lower()
        assert "event" not in params and "onset" not in params


@pytest.mark.parametrize("horizon_hours", fd.HORIZON_HOURS_CHOICES)
def test_fake_forecaster_offset_is_visible_for_at_most_one_horizon(horizon_hours):
    frame = site(weeks=(0,))
    onset = week_start(0) + pd.Timedelta(days=3, hours=horizon_hours / 2)
    end = onset + pd.Timedelta(hours=3 * horizon_hours)  # the offset outlasts several horizons
    in_fault = (frame.index >= onset) & (frame.index < end)
    frame.loc[in_fault, RH] += 10.0

    res = detector(Persistence(), horizon_hours).residuals(frame)[RH]
    visible = res.index[res.abs().to_numpy() > 5.0]
    next_origin = origins(frame.index, horizon_hours)
    next_origin = next_origin[next_origin > onset][0]
    assert len(visible) > 0
    onset_side = visible[visible < end]
    assert onset_side.min() == onset
    assert onset_side.max() < next_origin
    assert onset_side.max() - onset_side.min() < pd.Timedelta(hours=horizon_hours)
    # The end of the offset is again a step the forecaster has not seen: also at most one horizon.
    end_side = visible[visible >= end]
    assert len(end_side) == 0 or end_side.max() - end_side.min() < pd.Timedelta(hours=horizon_hours)


@pytest.mark.parametrize("support", fd.COVARIATE_SUPPORT)
def test_covariates_passed_only_when_supported(support):
    frame = site(weeks=(0,))
    rec = Recorder(support)
    det = detector(rec)
    det.predict(frame)
    steps = 6 * SAMPLES_PER_HOUR
    assert rec.calls
    if support == "none":
        assert all(c["covariates"] is None for c in rec.calls)
        assert det.settings()["covariates_used"] is False
        return
    assert det.settings()["covariates_used"] is True
    plan = det._plan_for(frame)
    for c in rec.calls:
        cov = c["covariates"]
        assert cov is not None
        # Inputs are the plan's (the other target and the weather), never the target itself.
        assert set(cov) in ({RH, LIGHT, OUTDOOR}, {TEMP, LIGHT, OUTDOOR})
        n = len(c["context"])
        want = n + steps if support == "past_and_future" else n
        assert all(len(v) == want for v in cov.values())
    assert set(plan.for_target(TEMP).inputs) == {RH, LIGHT, OUTDOOR}


def test_residuals_use_the_shared_rule(monkeypatch):
    calls = []
    original = rule.calibrate_k

    def spy(residuals_by_week, L, m):
        calls.append((list(residuals_by_week), L, m))
        return original(residuals_by_week, L, m)

    monkeypatch.setattr(rule, "calibrate_k", spy)
    frame = site()
    det = detector(Persistence(), window_minutes=60, share=0.8).fit(frame, FIT_WEEKS)

    assert len(calls) == 1
    weeks, L, m = calls[0]
    assert (L, m) == (60.0, 0.8)
    # One clean residual frame per calibration week that has a forecast (week 0 has none at its start).
    assert 2 <= len(weeks) <= len(FIT_WEEKS)
    assert all(set(w.columns) == {TEMP, RH} for w in weeks)
    expected = det.residuals(frame, FIT_WEEKS)
    for w in weeks:
        pd.testing.assert_frame_equal(w, expected.loc[w.index])
    assert det.k_ == original(weeks, 60.0, 0.8)
    assert isinstance(det.scale_, rule.HourScale)


def test_given_k_skips_calibration(monkeypatch):
    monkeypatch.setattr(rule, "calibrate_k", lambda *a, **k: pytest.fail("calibrate_k called"))
    det = detector(Persistence(), k=4.0).fit(site(), FIT_WEEKS)
    assert det.k_ == 4.0


def test_offset_alerts_on_its_channel_within_one_horizon():
    clean = site()
    det = detector(Persistence(), horizon_hours=6, score_weeks=(4,)).fit(clean, FIT_WEEKS)
    assert isinstance(det, Detector)
    edited = clean.copy()
    onset = week_start(4) + pd.Timedelta(days=2, hours=1)
    edited.loc[(edited.index >= onset) & (edited.index < onset + pd.Timedelta(hours=12)), RH] += 10.0

    fault = det.alerts(edited)
    rh_alerts = [a for a in fault if a.channel == RH]
    assert rh_alerts
    assert min(a.timestamp for a in rh_alerts) >= onset
    assert min(a.timestamp for a in rh_alerts) < onset + pd.Timedelta(hours=6)
    # Scoring is limited to the given weeks.
    assert all(week_start(4) <= a.timestamp < week_start(5) for a in fault)
    s = det.settings()
    assert s["k"] == det.k_ and s["forecast_calls"] > 0 and s["seconds_per_forecast"] is not None


def test_wrong_forecast_shape_is_an_error():
    class Short(Persistence):
        def forecast(self, context, horizon, covariates):
            return np.zeros(horizon - 1)

    with pytest.raises(ValueError, match="shape"):
        detector(Short()).predict(site(weeks=(0,)))


def test_unknown_covariate_support_is_an_error():
    with pytest.raises(ValueError, match="covariate_support"):
        detector(Persistence("sometimes"))
