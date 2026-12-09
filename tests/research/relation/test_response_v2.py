"""Response diagnosis and fix of RR-8 (ADR-029 §9A.4) on made-up windows and the simulated site. No tenant data."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.research.relation.response import STUCK, UNDEFINED, ResponseLevels, fit_levels, response
from tests.research.relation.response_diagnosis import (
    GAIN_UNCERTAIN,
    GAIN_Z_INFINITE,
    NO_MOVE,
    TOO_FEW_SAMPLES,
    count_causes,
    undefined_cause,
)
from tests.research.relation.response_report import AFTER, BEFORE, AlertScorer
from tests.research.relation.response_v2 import (
    ResponseLevelsV2,
    choose_response_window,
    fit_levels_v2,
    response_v2,
)
from tests.research.relation.spike import SpikeModelSet
from tests.research.relation.test_relation_residual import FIT_WEEKS, RH, TABLE, sim_week

NO_STEP = 1e9  # a step level no window reaches: the change-point split stays off


def _levels(*, rho: float = 0.0, gain_z: float = 2.0, noise_floor: float = 1.0) -> ResponseLevels:
    return ResponseLevels(noise_floor=noise_floor, rho=rho, gain_z=gain_z, shift_level=1.0, step_level=NO_STEP,
                          spread_level=10.0, clean_windows=100)


def test_undefined_cause_names_each_gate():
    rng = np.random.default_rng(3)
    # Too few samples: two finite samples (and NaNs that do not count).
    c = undefined_cause(np.array([1.0, 2.0, np.nan]), np.array([1.0, 2.5, 3.0]), _levels())
    assert c.cause == TOO_FEW_SAMPLES and c.samples == 2
    # Prediction did not move above the noise floor.
    n = 72
    obs = rng.normal(0.0, 1.0, n)
    still = rng.normal(0.0, 0.1, n)
    c = undefined_cause(obs, still, _levels())
    assert c.cause == NO_MOVE and c.move_over_floor < 1.0
    # Gain too uncertain: 12 samples, high autocorrelation -> n_eff at its floor of 2; the prediction
    # moves 1.5 noise floors (above the floor) but gain_z * se = 2 / (1.5 * sqrt 2) = 0.94 >= 0.5.
    pred = np.linspace(-1.5 * np.sqrt(3), 1.5 * np.sqrt(3), 12)
    c = undefined_cause(pred + rng.normal(0, 0.1, 12), pred, _levels(rho=0.95))
    assert c.cause == GAIN_UNCERTAIN and c.n_eff_at_floor is True and c.n_eff == 2.0
    assert c.move_over_floor > 1.0 and c.gain_z_se >= 0.5
    # Infinite gain_z: the prediction moves a lot, but no clean window ever gave a finite level.
    moving = np.linspace(0.0, 40.0, n)
    c = undefined_cause(moving + rng.normal(0, 1, n), moving, _levels(gain_z=float("inf")))
    assert c.cause == GAIN_Z_INFINITE and c.move_over_floor > 1.0
    # A window the test can read has no cause, and the diagnosis agrees with response() every time.
    assert undefined_cause(obs, moving, _levels()) is None
    assert response(obs, moving, _levels()).verdict == STUCK
    tally = count_causes([undefined_cause(obs, still, _levels()), None, None])
    assert tally["windows"] == 3 and tally["defined"] == 2 and tally["causes"][NO_MOVE] == 1


def _day_frames(n_hours: int = 30):
    """obs and pred over ``n_hours`` of 5-min samples: the prediction swings for a day, then a still last hour.

    The sensor is stuck (constant plus jitter) the whole time.
    """
    n = n_hours * 12
    idx = pd.date_range("2026-03-02T00:00Z", periods=n, freq="5min")
    rng = np.random.default_rng(4)
    hours = np.arange(n) / 12.0
    pred = 10.0 * np.sin(hours / 24.0 * 2 * np.pi)
    pred[-12:] = pred[-13]  # the last hour: a still night, the prediction does not move
    obs = 50.0 + rng.normal(0.0, 0.3, n)
    mask = np.zeros(n, dtype=bool)
    mask[-1] = True
    frame = lambda a: pd.DataFrame({RH: a}, index=idx)  # noqa: E731
    return frame(obs), frame(pred), frame(mask)


def test_response_fix_reads_the_longer_window():
    """The fix: the 'after' reading uses the response window R ending at the alert, not the alert window L.

    Over the 1 h alert window the prediction is still, so RR-4's reading is undefined; over the 24 h response
    window the prediction swings and the stuck sensor reads stuck.
    """
    obs, pred, mask = _day_frames()
    lv = _levels(gain_z=3.0)
    scorer = AlertScorer(obs, pred, mask, lambda t, idx: np.zeros(len(idx)), {RH: lv}, 60,
                         {RH: ResponseLevelsV2(lv, 1440.0)})
    pos = len(mask) - 1
    before = scorer.read(RH, pos, BEFORE)
    after = scorer.read(RH, pos, AFTER)
    assert before[0] == UNDEFINED and before[1] == NO_MOVE
    assert after[0] == STUCK and after[1] is None


def test_still_night_reads_undefined_after_the_fix():
    n = 24 * 12
    idx = pd.date_range("2026-03-02T00:00Z", periods=n, freq="5min")
    rng = np.random.default_rng(6)
    obs = 50.0 + rng.normal(0.0, 1.0, n)
    still = 50.0 + rng.normal(0.0, 0.05, n)
    lv = ResponseLevelsV2(_levels(gain_z=3.0), 1440.0)
    assert response_v2(obs, still, lv, None, idx).verdict == UNDEFINED
    hourly = ResponseLevelsV2(_levels(gain_z=3.0), 1440.0, tuple([1.0] * 24))
    assert response_v2(obs, still, hourly, None, idx).verdict == UNDEFINED


@pytest.fixture(scope="module")
def sim_model_set():
    site = pd.concat([sim_week(k) for k in FIT_WEEKS], ignore_index=True)
    return SpikeModelSet(TABLE, "ridge", weeks=FIT_WEEKS).fit(site)


def test_fit_levels_v2_without_hour_floor_is_rr4(sim_model_set):
    ms = sim_model_set
    for t in ms.plan.target_keys:
        ref = fit_levels(ms.oof, t, 60, ms.scale.centre)
        assert fit_levels_v2(ms.oof, t, 60, ms.scale.centre).base == ref
        hourly = fit_levels_v2(ms.oof, t, 360, ms.scale.centre, noise_floor_by_hour=True)
        assert hourly.floor_by_hour is not None and len(hourly.floor_by_hour) == 24
        assert all(f > 0 for f in hourly.floor_by_hour)


def test_choose_response_window_reads_clean_windows_and_prefers_shorter_on_ties(sim_model_set):
    ms = sim_model_set
    targets = list(ms.plan.target_keys)
    levels, chosen, rows = choose_response_window(ms.oof, targets, ms.scale.centre, longer_than=60)
    assert {r["response_minutes"] for r in rows} == {180, 360, 720, 1440}
    best = min(r["undefined_share"] for r in rows)
    assert chosen["undefined_share"] == best
    tied = [r for r in rows if r["undefined_share"] == best]
    assert (chosen["response_minutes"], chosen["noise_floor_by_hour"]) == min(
        (r["response_minutes"], r["noise_floor_by_hour"]) for r in tied)
    assert all(lv.response_minutes == chosen["response_minutes"] for lv in levels.values())
    _, _, rows_12h = choose_response_window(ms.oof, targets, ms.scale.centre, longer_than=720)
    assert {r["response_minutes"] for r in rows_12h} == {1440}
    assert list(choose_response_window.__code__.co_varnames[:3]) == ["clean_oof", "targets", "residual_centre"]
