"""Shared persistent-residual rule and response test (PR-8; ADR-029 §2.3-§2.4, ADR-030 §7).

All series are simulated here; no fixture data, no fault injection harness.
"""

import inspect

import numpy as np
import pandas as pd
import pytest

from src.config import (
    RESIDUAL_RULE_K_GRID,
    RESIDUAL_RULE_MAD_TO_SIGMA,
    RESIDUAL_RULE_SHARE,
    RESIDUAL_RULE_WINDOW_MINUTES,
)
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.residual_rule import (
    calibrate_k,
    episodes_from_alerts,
    hour_scale,
    out_of_fold_z,
    persistent_alerts,
    standardise,
)
from src.models.site_detection.response import VERDICTS, response_verdict, window_gain

STEP = pd.Timedelta(minutes=5)
WEEK0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
K = 4.0
L = RESIDUAL_RULE_WINDOW_MINUTES[0]  # 60 min
SHARE = RESIDUAL_RULE_SHARE


def _index(start, periods):
    return pd.date_range(start, periods=periods, freq=STEP)


def _week_index(week):
    return _index(WEEK0 + pd.Timedelta(days=7 * week), 7 * 24 * 12)


def _hour_noise_week(rng, week, night_sigma, day_sigma):
    """Clean residuals: small spread at night (UTC 0-5), large otherwise."""
    idx = _week_index(week)
    sigma = np.where(idx.hour < 6, night_sigma, day_sigma)
    return pd.Series(rng.normal(0.0, 1.0, len(idx)) * sigma, index=idx)


def test_constants():
    assert RESIDUAL_RULE_WINDOW_MINUTES == (60, 180, 360)
    assert RESIDUAL_RULE_SHARE == 0.8
    assert RESIDUAL_RULE_K_GRID[0] == 2.0 and RESIDUAL_RULE_K_GRID[-1] == 8.0
    assert np.allclose(np.diff(RESIDUAL_RULE_K_GRID), 0.5)
    assert set(VERDICTS) == {"stuck", "offset", "undefined", "other"}


# --- hour scale ------------------------------------------------------------------------


def test_scale_is_per_hour_bucket():
    rng = np.random.default_rng(1)
    clean = {w: _hour_noise_week(rng, w, night_sigma=0.1, day_sigma=2.0) for w in range(4)}
    scale = hour_scale(clean)
    assert list(scale.index) == list(range(24))
    assert scale.loc[2, "scale"] < scale.loc[12, "scale"]

    # A test day with the same residual (1.5) for 3 h at night and 3 h at noon:
    # large for the night bucket, normal for the noon bucket.
    idx = _index(WEEK0 + pd.Timedelta(days=28), 24 * 12)
    residual = pd.Series(0.0, index=idx)
    night = (idx.hour >= 1) & (idx.hour < 4)
    noon = (idx.hour >= 11) & (idx.hour < 14)
    residual[night | noon] = 1.5
    alerts = persistent_alerts(standardise(residual, scale), k=K, window_minutes=L, share=SHARE)

    assert alerts[night].any()
    assert not alerts[noon].any()
    # The only alerts are the night burst plus the trailing window after it.
    assert not alerts[idx >= idx[night][-1] + pd.Timedelta(minutes=L)].any()


def test_scale_floor_never_zero():
    idx = _week_index(0)
    constant = pd.Series(1.0, index=idx)
    scale = hour_scale({0: constant})
    assert (scale["scale"] > 0).all()
    # Bucket without data takes the pooled centre/scale.
    only_noon = pd.Series(np.linspace(-1, 1, 12), index=_index(WEEK0 + pd.Timedelta(hours=12), 12))
    s = hour_scale({0: only_noon})
    assert s.loc[3, "centre"] == pytest.approx(s.loc[12, "centre"])
    assert np.isfinite(standardise(only_noon, s)).all()


def test_out_of_fold_z_excludes_own_week():
    rng = np.random.default_rng(2)
    clean = {w: _hour_noise_week(rng, w, 1.0, 1.0) for w in range(4)}
    clean[3] = clean[3] * 5.0 + 3.0  # one week unlike the others
    oof = out_of_fold_z(clean)

    assert set(oof) == set(clean)
    others = {w: clean[w] for w in (0, 1, 2)}
    expected = standardise(clean[3], hour_scale(others))
    pd.testing.assert_series_equal(oof[3], expected)
    with_own = standardise(clean[3], hour_scale(clean))
    assert not np.allclose(oof[3].to_numpy(), with_own.to_numpy())
    assert np.median(np.abs(oof[3])) > np.median(np.abs(with_own))

    with pytest.raises(ValueError):
        out_of_fold_z({0: clean[0]})


# --- persistent alerts -----------------------------------------------------------------


def test_single_large_residual_is_not_an_alert():
    rng = np.random.default_rng(3)
    idx = _index(WEEK0, 24 * 12)
    z = pd.Series(np.clip(rng.normal(0.0, 1.0, len(idx)), -3, 3), index=idx)
    z.iloc[100] = 50.0
    alerts = persistent_alerts(z, k=K, window_minutes=L, share=SHARE)
    assert alerts.dtype == bool and len(alerts) == len(z)
    assert not alerts.any()


def test_persistent_residual_alerts_after_share_of_window():
    rng = np.random.default_rng(4)
    idx = _index(WEEK0, 24 * 12)
    z = pd.Series(np.clip(rng.normal(0.0, 0.5, len(idx)), -2, 2), index=idx)
    t0 = WEEK0 + pd.Timedelta(hours=10)
    t1 = t0 + pd.Timedelta(hours=3)
    z[(idx >= t0) & (idx < t1)] = 6.0
    alerts = persistent_alerts(z, k=K, window_minutes=L, share=SHARE)

    # 12 samples per 60 min window: the 10th large sample (t0 + 45 min) is the
    # first where at least 80 % of the window is large.
    first = t0 + pd.Timedelta(minutes=45)
    assert not alerts[idx < first].any()
    assert alerts[first]
    assert alerts[(idx >= first) & (idx < t1)].all()

    episodes = episodes_from_alerts(alerts)
    assert len(episodes) == 1
    assert episodes[0][0] == first


def test_sparse_window_does_not_alert():
    rng = np.random.default_rng(5)
    idx = _index(WEEK0, 24 * 12)
    base = pd.Series(np.clip(rng.normal(0.0, 0.5, len(idx)), -2, 2), index=idx)
    t0 = WEEK0 + pd.Timedelta(hours=10)
    seg = (idx >= t0) & (idx < t0 + pd.Timedelta(hours=2))

    dense = base.copy()
    dense[seg] = 10.0
    assert persistent_alerts(dense, k=K, window_minutes=L, share=SHARE)[seg].any()  # control

    sparse = base.copy()
    sparse[seg] = np.nan
    keep = idx[seg][::4]  # one sample per 20 min: 3 per 60 min window, 12 expected
    sparse[keep] = 10.0
    assert not persistent_alerts(sparse, k=K, window_minutes=L, share=SHARE).any()

    # Same with the gap dropped instead of NaN.
    dropped = sparse.dropna()
    assert not persistent_alerts(dropped, k=K, window_minutes=L, share=SHARE).any()


# --- calibrate_k -----------------------------------------------------------------------


def _burst_week(week, levels):
    """Zeros with 2 h bursts at the given z levels, 6 h apart."""
    idx = _week_index(week)
    z = pd.Series(0.0, index=idx)
    for i, level in enumerate(levels):
        start = idx[0] + pd.Timedelta(hours=12 + 6 * i)
        z[(idx >= start) & (idx < start + pd.Timedelta(hours=2))] = level
    return z


def _weekly_counts(series_list, k):
    weeks = sorted({w for s in series_list for w in s})
    counts = []
    for w in weeks:
        n = 0
        for s in series_list:
            if w in s:
                n += len(episodes_from_alerts(persistent_alerts(s[w], k=k, window_minutes=L, share=SHARE)))
        counts.append(n)
    return counts


def test_calibrate_k_is_smallest_k_meeting_budget():
    weeks = range(4)
    # Two series: summed per week, 3 episodes at k <= 3.0 and 1 episode for 3.0 < k <= 4.5.
    a = {w: _burst_week(w, [3.2]) for w in weeks}
    b = {w: _burst_week(w, [3.2, 4.7]) for w in weeks}
    k = calibrate_k([a, b], window_minutes=L, share=SHARE, k_grid=RESIDUAL_RULE_K_GRID)

    assert k == 3.5
    grid = sorted(RESIDUAL_RULE_K_GRID)
    lower = grid[grid.index(k) - 1]
    assert meets_budget(budget_stats(_weekly_counts([a, b], k)))
    assert not meets_budget(budget_stats(_weekly_counts([a, b], lower)))
    # Each series alone would meet the budget at the lower level: counts are summed.
    assert calibrate_k([a], window_minutes=L, share=SHARE) == RESIDUAL_RULE_K_GRID[0]


def test_calibrate_k_returns_none_when_grid_fails():
    weeks = range(4)
    noisy = {w: _burst_week(w, [20.0, 20.0, 20.0]) for w in weeks}
    assert calibrate_k([noisy], window_minutes=L, share=SHARE, k_grid=RESIDUAL_RULE_K_GRID) is None
    assert calibrate_k([], window_minutes=L, share=SHARE) is None


def test_calibrate_k_signature_has_no_fault_input():
    params = inspect.signature(calibrate_k).parameters
    assert list(params) == ["clean_z_by_week_list", "window_minutes", "share", "k_grid"]
    for name in params:
        assert not any(word in name for word in ("fault", "inject", "event", "label", "test"))


# --- response test ---------------------------------------------------------------------

N_WINDOW = 36  # 3 h at 5 min
SIGMA = 1.0


def _prediction(phase=0.0, amplitude=2.5):
    t = np.arange(N_WINDOW)
    return 20.0 + amplitude * np.sin(2 * np.pi * t / N_WINDOW + phase)


@pytest.fixture(scope="module")
def clean_levels():
    """Noise floor and gain band from simulated clean windows (observed = predicted + noise)."""
    rng = np.random.default_rng(10)
    residuals, gains = [], []
    for _ in range(200):
        p = _prediction(rng.uniform(0, 2 * np.pi))
        o = p + rng.normal(0.0, SIGMA, N_WINDOW)
        residuals.append(o - p)
        gains.append(window_gain(o, p))
    r = np.concatenate(residuals)
    floor = RESIDUAL_RULE_MAD_TO_SIGMA * float(np.median(np.abs(r - np.median(r))))
    return floor, (float(np.min(gains)), float(np.max(gains)))


def test_response_stuck_with_jitter(clean_levels):
    floor, band = clean_levels
    rng = np.random.default_rng(11)
    p = _prediction(0.3)
    o = 21.0 + rng.normal(0.0, SIGMA, N_WINDOW)  # constant plus white noise
    assert response_verdict(o, p, clean_noise_floor=floor, clean_gain_band=band) == "stuck"


def test_response_offset(clean_levels):
    floor, band = clean_levels
    rng = np.random.default_rng(12)
    p = _prediction(1.1)
    assert response_verdict(p + 3.0, p, clean_noise_floor=floor, clean_gain_band=band) == "offset"
    o = p + 3.0 + rng.normal(0.0, SIGMA, N_WINDOW)
    assert response_verdict(o, p, clean_noise_floor=floor, clean_gain_band=band) == "offset"
    # Series input aligned on the index.
    idx = _index(WEEK0, N_WINDOW)
    assert (
        response_verdict(pd.Series(o, idx), pd.Series(p, idx), clean_noise_floor=floor, clean_gain_band=band)
        == "offset"
    )


def test_response_undefined_when_prediction_still(clean_levels):
    floor, band = clean_levels
    rng = np.random.default_rng(13)
    p = _prediction(0.0, amplitude=0.1 * floor)  # a still night
    stuck_like = 21.0 + rng.normal(0.0, SIGMA, N_WINDOW)
    assert response_verdict(stuck_like, p, clean_noise_floor=floor, clean_gain_band=band) == "undefined"
    p_moving = _prediction(0.0)
    few = response_verdict(stuck_like[:3], p_moving[:3], clean_noise_floor=floor, clean_gain_band=band)
    assert few == "undefined"


def test_response_other(clean_levels):
    floor, band = clean_levels
    rng = np.random.default_rng(14)
    p = _prediction(0.7)
    healthy = p + rng.normal(0.0, SIGMA, N_WINDOW)
    assert response_verdict(healthy, p, clean_noise_floor=floor, clean_gain_band=band) == "other"
    amplified = 20.0 + 2.5 * (p - 20.0) + rng.normal(0.0, SIGMA, N_WINDOW)
    assert response_verdict(amplified, p, clean_noise_floor=floor, clean_gain_band=band) == "other"
    noisy_shift = p + 3.0 + rng.normal(0.0, 4.0 * SIGMA, N_WINDOW)  # shifted but spread grew
    assert response_verdict(noisy_shift, p, clean_noise_floor=floor, clean_gain_band=band) != "offset"
