"""Wider budget search of RR-8 (ADR-029 §9A.5) on made-up residuals. No tenant data, nothing skipped."""

from __future__ import annotations

import inspect

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.metrics import Alert, episodes
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, week_start
from tests.research.relation.rule import K_GRID, fit_scale, meets_budget, required_exceedances, window_alerts
from tests.research.relation.rule_v2 import (
    EARLY_WEEKS,
    K_GRID_V2,
    LATE_WEEKS,
    MIN_EPISODE_MINUTES,
    SHARES_V2,
    WINDOWS_V2,
    _WeekSeries,
    calibrate_k_v2,
    calibrate_k_v2_many,
    episodes_per_week_v2,
    min_episode_filter,
    window_alerts_v2,
    window_order_statistic,
)
from tests.research.relation.run_spike_v2 import config_id_v2, main_config_ids_v2, parse_config_id_v2

PERIOD = pd.Timedelta(minutes=5)


def _series(flags, start="2026-03-02T00:00Z") -> pd.Series:
    idx = pd.date_range(start, periods=len(flags), freq=PERIOD)
    return pd.Series(np.asarray(flags, dtype=bool), index=idx)


def _runs(n: int, runs: list[tuple[int, int]]) -> np.ndarray:
    """Boolean array of ``n`` samples, True on ``[start, start + length)`` for each (start, length)."""
    out = np.zeros(n, dtype=bool)
    for start, length in runs:
        out[start:start + length] = True
    return out


# -- minimum episode length ------------------------------------------------------

def test_min_episode_length_is_causal():
    two_h, five_h = 24, 60  # samples
    flags = _runs(400, [(10, two_h), (100, five_h)])
    s = _series(flags)
    kept = min_episode_filter(s, 180)
    # A 2 h run never lasts 3 h: no alert.
    assert not kept.iloc[10:10 + two_h].any()
    # A 5 h run gives alerts only from 3 h after its start, and every sample from then on.
    run = kept.iloc[100:100 + five_h]
    elapsed = (run.index - run.index[0]) / pd.Timedelta(minutes=1)
    assert (run.to_numpy() == (elapsed >= 180)).all()
    assert run.to_numpy().sum() == five_h - 36
    assert kept.sum() == five_h - 36
    # A gap under 60 min does not restart the episode; a gap of 60 min does.
    joined = min_episode_filter(_series(_runs(400, [(0, 24), (34, 30)])), 180)  # last 23, next 34: 55 min
    assert joined.iloc[36:64].all() and not joined.iloc[:36].any() and not joined.iloc[64:].any()
    split = min_episode_filter(_series(_runs(400, [(0, 24), (35, 30)])), 180)  # last 23, next 35: 60 min
    assert not split.any()
    # Causal: changing any samples after a timestamp does not change whether that timestamp is kept.
    rng = np.random.default_rng(7)
    base = _runs(400, [(10, 24), (100, 60), (200, 45), (260, 50)])
    ref = min_episode_filter(_series(base), 180).to_numpy()
    for cut in range(0, 400, 7):
        changed = base.copy()
        changed[cut + 1:] = rng.random(400 - cut - 1) < 0.5
        out = min_episode_filter(_series(changed), 180).to_numpy()
        assert (out[: cut + 1] == ref[: cut + 1]).all(), cut


def test_min_episode_length_on_z_two_and_five_hours():
    """The same through the window rule: |z| above k for 2 h gives no alert at D 180, for 5 h from 3 h on."""
    z = np.zeros(400)
    z[10:34] = 9.0  # 2 h
    z[100:160] = 9.0  # 5 h
    zs = pd.Series(z, index=pd.date_range("2026-03-02T00:00Z", periods=400, freq=PERIOD))
    plain = window_alerts(zs, 3.0, 60, 0.8)
    kept = window_alerts_v2(zs, 3.0, 60, 0.8, 180)
    assert plain.iloc[10:40].any() and not kept.iloc[10:40].any()
    first_plain = plain.iloc[100:].idxmax()
    first_kept = kept.iloc[100:].idxmax()
    assert first_kept - first_plain == pd.Timedelta(minutes=180)


def test_min_episode_length_zero_equals_window_alerts():
    rng = np.random.default_rng(11)
    n = 3000
    z = rng.normal(0.0, 1.0, n)
    for start in rng.integers(0, n - 80, 25):
        z[start:start + rng.integers(5, 80)] += rng.uniform(2.0, 8.0)
    z[rng.integers(0, n, 40)] = np.nan
    idx = pd.date_range("2026-03-02T00:00Z", periods=n, freq=PERIOD)
    idx = idx.delete(list(range(500, 530)))  # a gap in the data
    zs = pd.Series(z[: len(idx)], index=idx)
    for L in WINDOWS_V2:
        for m in SHARES_V2:
            for k in (1.5, 3.0, 4.75):
                ref = window_alerts(zs, k, L, m)
                assert window_alerts_v2(zs, k, L, m, 0).equals(ref), (L, m, k)
                need = required_exceedances(L, m, 5.0)
                assert ((window_order_statistic(zs, L, need) >= k) == ref.to_numpy()).all(), (L, m, k)


# -- k from two checks -------------------------------------------------------------

def _week_frame(k: int, rng, bumps: int = 0, level: float = 0.0) -> pd.DataFrame:
    idx = pd.date_range(week_start(k), periods=7 * 288, freq=PERIOD)
    r = rng.normal(0.0, 1.0, idx.size)
    for i in range(bumps):  # persistent 3 h residual runs, as a later season would show
        start = 288 * (i % 7) + 100
        r[start:start + 36] += level
    return pd.DataFrame({"humidity": r}, index=idx)


@pytest.fixture(scope="module")
def made_up():
    rng = np.random.default_rng(5)
    all_weeks = [_week_frame(k, rng) for k in CLEAN_WEEKS_CALIBRATION]
    fwd_oof = [_week_frame(k, rng) for k in EARLY_WEEKS]
    late = [_week_frame(k, rng, bumps=4, level=6.0) for k in LATE_WEEKS]
    return all_weeks, fwd_oof, late


def test_calibrate_k_v2_needs_both_checks(made_up):
    all_weeks, fwd_oof, late = made_up
    L, m, D = 60, 0.8, 0
    res = calibrate_k_v2_many(all_weeks, fwd_oof, late, L, m, [D])[D]
    k = calibrate_k_v2(all_weeks, fwd_oof, late, L, m, D)
    assert k == res["k"] is not None
    k_all = res["first_k_all_weeks"]
    # Some k meets the all-weeks budget and fails the forward check ...
    assert k_all is not None and k_all < k
    all_scale, fwd_scale = fit_scale(all_weeks), fit_scale(fwd_oof)
    assert meets_budget(episodes_per_week_v2(all_weeks, all_scale, k_all, L, m, D))
    assert not meets_budget(episodes_per_week_v2(late, fwd_scale, k_all, L, m, D))
    # ... and that k is not returned: the returned one is the first that meets both.
    assert meets_budget(episodes_per_week_v2(all_weeks, all_scale, k, L, m, D))
    assert meets_budget(episodes_per_week_v2(late, fwd_scale, k, L, m, D))
    for smaller in (x for x in K_GRID_V2 if x < k):
        both = (meets_budget(episodes_per_week_v2(all_weeks, all_scale, smaller, L, m, D))
                and meets_budget(episodes_per_week_v2(late, fwd_scale, smaller, L, m, D)))
        assert not both, smaller
    assert res["all_weeks"]["meets_budget"] and res["forward"]["meets_budget"]
    assert len(res["forward"]["episodes_per_week"]) == len(LATE_WEEKS)
    assert len(res["all_weeks"]["episodes_per_week"]) == len(CLEAN_WEEKS_CALIBRATION)


def test_calibrate_k_v2_without_any_k_is_not_eligible(made_up):
    all_weeks, fwd_oof, _ = made_up
    rng = np.random.default_rng(9)
    # A late season that drifts for good: every day a 6 h run far above any grid level.
    late = [_week_frame(k, rng, bumps=7, level=1e4) for k in LATE_WEEKS]
    res = calibrate_k_v2_many(all_weeks, fwd_oof, late, 60, 0.8, [0])[0]
    assert res["k"] is None and not res["eligible"]
    assert "forward first met at None" in res["reason"]


def test_calibrate_k_v2_takes_clean_residuals_only():
    params = list(inspect.signature(calibrate_k_v2).parameters)
    assert params == ["clean_oof_by_week", "forward_oof_by_week", "forward_late_by_week", "L", "m", "D"]
    params_many = list(inspect.signature(calibrate_k_v2_many).parameters)
    assert params_many == ["clean_oof_by_week", "forward_oof_by_week", "forward_late_by_week", "L", "m", "Ds"]


def test_fast_episode_count_equals_metrics_episodes(made_up):
    all_weeks, _, late = made_up
    scale = fit_scale(all_weeks)
    for L, m in ((60, 0.6), (180, 0.95), (720, 0.8)):
        ws = _WeekSeries(late, scale, L, m)
        for k in (1.0, 2.0, 4.0):
            for D in MIN_EPISODE_MINUTES:
                assert ws.counts(k, D) == episodes_per_week_v2(late, scale, k, L, m, D), (L, m, k, D)


def test_episodes_per_week_v2_counts_kept_samples_with_metrics_episodes():
    idx = pd.date_range(week_start(16), periods=7 * 288, freq=PERIOD)
    z = np.zeros(idx.size)
    z[100:160] = 9.0  # one 5 h run
    z[400:424] = 9.0  # one 2 h run
    frame = pd.DataFrame({"humidity": z}, index=idx)

    class Unit:
        def z(self, res):
            return res

    for D, expected in ((0, 2), (60, 2), (180, 1), (360, 0)):
        assert episodes_per_week_v2([frame], Unit(), 3.0, 60, 0.8, D) == [expected]
    kept = window_alerts_v2(frame["humidity"], 3.0, 60, 0.8, 180)
    assert len(episodes([Alert("humidity", t) for t in kept.index[kept.to_numpy()]])) == 1


# -- grid ----------------------------------------------------------------------------

def test_v2_grid_matches_adr_029_9a():
    assert WINDOWS_V2 == (60, 180, 360, 720)
    assert SHARES_V2 == (0.6, 0.8, 0.95)
    assert MIN_EPISODE_MINUTES == (0, 60, 180, 360)
    assert K_GRID_V2[0] == 1.0 and K_GRID_V2[-1] == 30.0
    assert np.allclose(np.diff(K_GRID_V2), 0.25) and len(K_GRID_V2) == 117
    assert K_GRID[-1] == 12.0  # RR-4's grid is unchanged
    assert EARLY_WEEKS == (0, 1, 4, 5, 6, 8, 13)
    assert LATE_WEEKS == (16, 18, 20, 21, 23, 24)
    ids = main_config_ids_v2()
    assert len(ids) == 96 and len(set(ids)) == 96
    assert "ridge:S-roles:6h:m0.8:d180" in ids
    assert ids[0] == "ridge:S-roles:1h:m0.6:d0" and ids[-1] == "boosted_trees:S-roles:12h:m0.95:d360"
    assert parse_config_id_v2("ridge:S-roles:6h:m0.8:d180") == ("ridge", "S-roles", 360, 0.8, 180, None)
    assert parse_config_id_v2("boosted_trees:S-roles:12h:m0.95:d0:target_lags")[-1] == "target_lags"
    assert config_id_v2("ridge", "S-interim", 60, 0.6, 360) == "ridge:S-interim:1h:m0.6:d360"
    for bad in ("ridge:S-roles:6h", "ridge:S-roles:6h:m0.7:d180", "ridge:S-roles:6h:m0.8:d120",
                "ridge:S-roles:2h:m0.8:d0", "lasso:S-roles:6h:m0.8:d0", "ridge:S-interim:6h:m0.8:d0:optimistic",
                "ridge:S-roles:6h:m0.80:d0"):
        with pytest.raises(ValueError):
            parse_config_id_v2(bad)
