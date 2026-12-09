"""Response test: stuck or offset (ADR-029 §2.4).

Over a window, the *gain* is the least-squares slope of the observed target's
changes on the predicted changes (changes taken around the window mean, i.e. the
slope of a regression with intercept).

When the residual mean changes inside the window by more than any but the top
``1 - LEVEL_QUANTILE`` of clean windows show (``step_level``), the regression gets
a step at the most likely change point (one intercept before, one after) and the
shift is read on the segment that is shifted more. Without the step, a window that straddles the onset of an
offset mixes the jump into the gain.

Verdicts:

* ``undefined``: the prediction did not move by more than the clean noise floor,
  or the gain is too uncertain to tell 0 from 1. A still night says
  ``undefined``, never ``stuck``.
* ``stuck``: the gain is near 0 while the prediction moved. Jitter does not hide
  it: jitter is not correlated with the predictors.
* ``offset``: the gain is near 1, the residual mean is shifted and the residual
  spread is unchanged: not above what clean windows show (an offset adds no
  spread; a quieter window than usual is no evidence against it).
* ``other``: anything else.

Every level is derived from clean out-of-fold residuals (``fit_levels``), none is
typed in:

* noise floor = robust scale (MAD) of the clean residuals;
* the gain's standard error uses an effective sample size from the clean lag-1
  autocorrelation; "near" means within ``gain_z`` standard errors, where
  ``gain_z`` is the ``LEVEL_QUANTILE`` quantile of ``|gain - 1| / se`` over the
  clean windows (so a clean window reads "near 1" at that rate);
* the step level is the same quantile of the change-point statistic
  ``|mean after - mean before| * sqrt(a * b / n) / noise floor`` over the clean
  windows;
* the shift level and the spread level are the same quantile of the window
  residual mean (absolute) and of the window spread ratio over the clean windows.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from tests.research.relation.rule import MAD_TO_SIGMA, sample_minutes

STUCK = "stuck"
OFFSET = "offset"
UNDEFINED = "undefined"
OTHER = "other"
VERDICTS: tuple[str, ...] = (STUCK, OFFSET, UNDEFINED, OTHER)

LEVEL_QUANTILE = 0.99
MIN_WINDOW_SAMPLES = 3
MIN_EFFECTIVE_SAMPLES = 2.0
HALF = 0.5  # 0 and 1 are told apart only when gain_z * se is below their midpoint
CLEAN_WINDOW_STEP_SHARE = 0.5  # clean windows overlap by half their length


@dataclass(frozen=True)
class ResponseLevels:
    noise_floor: float
    rho: float
    gain_z: float
    shift_level: float
    step_level: float
    spread_level: float
    clean_windows: int


@dataclass(frozen=True)
class ResponseResult:
    verdict: str
    gain: float
    se: float
    prediction_move: float
    mean_shift: float
    spread_ratio: float


def _change_point(r: np.ndarray) -> tuple[int, float]:
    """Split ``r`` into two means with the least squared error: ``(start of part 2, statistic)``.

    The statistic is ``|mean2 - mean1| * sqrt(n1 * n2 / n)`` (unscaled).
    """
    n = r.size
    if n < 2 * MIN_WINDOW_SAMPLES:
        return 0, 0.0
    csum = np.cumsum(r)
    tau = np.arange(MIN_WINDOW_SAMPLES, n - MIN_WINDOW_SAMPLES + 1)
    m1 = csum[tau - 1] / tau
    m2 = (csum[-1] - csum[tau - 1]) / (n - tau)
    stat = np.abs(m2 - m1) * np.sqrt(tau * (n - tau) / n)
    best = int(np.argmax(stat))
    return int(tau[best]), float(stat[best])


def _segment_means(x: np.ndarray, tau: int) -> np.ndarray:
    """Per-sample mean of its segment (``[0, tau)`` and ``[tau, n)``; one segment when ``tau`` is 0)."""
    out = np.empty_like(x)
    if tau <= 0:
        out[:] = x.mean()
    else:
        out[:tau] = x[:tau].mean()
        out[tau:] = x[tau:].mean()
    return out


def _stats(obs: np.ndarray, pred: np.ndarray, noise_floor: float, rho: float, tau: int = 0) -> dict | None:
    """Gain and residual statistics of one window.

    With ``tau > 0`` the regression carries a step at ``tau`` (a separate
    intercept per segment) and the spread is taken around the segment means.
    """
    n = obs.size
    if n < MIN_WINDOW_SAMPLES:
        return None
    dp = pred - _segment_means(pred, tau)
    do = obs - _segment_means(obs, tau)
    move = float(np.sqrt(np.mean(dp**2)))
    resid = obs - pred
    _, step = _change_point(resid)
    n_eff = float(np.clip(n * (1.0 - rho) / (1.0 + rho), MIN_EFFECTIVE_SAMPLES, n))
    gain = float(np.sum(do * dp) / np.sum(dp**2)) if move > 0 else float("nan")
    se = float(noise_floor / (move * np.sqrt(n_eff))) if move > 0 else float("inf")
    return {
        "gain": gain,
        "se": se,
        "move": move,
        "resid": resid,
        "spread": float(np.std(resid - _segment_means(resid, tau)) / noise_floor),
        "step": step / noise_floor,
    }


def _shift(resid: np.ndarray, centre: np.ndarray, tau: int) -> float:
    """Residual mean minus the clean centre; with a step, on the segment that is shifted more."""
    shifts = [float(resid.mean() - centre.mean())] if tau <= 0 else [
        float(resid[:tau].mean() - centre[:tau].mean()),
        float(resid[tau:].mean() - centre[tau:].mean()),
    ]
    return max(shifts, key=abs)


def _windows(index: pd.DatetimeIndex, window_minutes: float):
    """Index positions of clean windows of length L, stepping by half a window."""
    period = sample_minutes(index)
    size = max(MIN_WINDOW_SAMPLES, round(window_minutes / period))
    step = max(1, round(size * CLEAN_WINDOW_STEP_SHARE))
    for end in range(size, len(index) + 1, step):
        yield slice(end - size, end)


def fit_levels(
    clean_oof: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    target: str,
    window_minutes: float,
    residual_centre=None,
) -> ResponseLevels:
    """Levels of ``target`` from out-of-fold clean ``(predicted, residual)`` per week.

    ``residual_centre(target, index)`` gives the clean residual centre to subtract
    before the shift statistic (``rule.HourScale.centre``); zero when omitted.
    """
    resid_all = np.concatenate([r[target].to_numpy(dtype="float64") for _, r in clean_oof])
    resid_all = resid_all[np.isfinite(resid_all)]
    centre = float(np.median(resid_all))
    noise_floor = float(MAD_TO_SIGMA * np.median(np.abs(resid_all - centre)))
    if not noise_floor > 0:
        raise ValueError(f"clean residuals of {target!r} have zero spread")
    rhos = []
    for _, r in clean_oof:
        s = r[target]
        prev = s.reindex(s.index - pd.Timedelta(minutes=sample_minutes(s.index)))
        a, b = s.to_numpy(dtype="float64"), prev.to_numpy(dtype="float64")
        ok = np.isfinite(a) & np.isfinite(b)
        if ok.sum() > MIN_WINDOW_SAMPLES:
            rhos.append(float(np.corrcoef(a[ok], b[ok])[0, 1]))
    rho = float(np.clip(np.median(rhos), 0.0, 1.0 - 1e-6)) if rhos else 0.0

    z_gain, shifts, spreads, steps = [], [], [], []
    for pred, r in clean_oof:
        p = pred[target].to_numpy(dtype="float64")
        rr = r[target].to_numpy(dtype="float64")
        c = np.zeros_like(rr) if residual_centre is None else residual_centre(target, r.index)
        for sl in _windows(r.index, window_minutes):
            ok = np.isfinite(p[sl]) & np.isfinite(rr[sl])
            st = _stats((p[sl] + rr[sl])[ok], p[sl][ok], noise_floor, rho)
            if st is None:
                continue
            spreads.append(st["spread"])
            steps.append(st["step"])
            shifts.append(abs(_shift(st["resid"], c[sl][ok], 0)))
            if st["move"] > noise_floor:
                z_gain.append(abs(st["gain"] - 1.0) / st["se"])
    gain_z = float(np.quantile(z_gain, LEVEL_QUANTILE)) if z_gain else float("inf")
    shift_level = float(np.quantile(shifts, LEVEL_QUANTILE)) if shifts else float("inf")
    step_level = float(np.quantile(steps, LEVEL_QUANTILE)) if steps else float("inf")
    spread_level = float(np.quantile(spreads, LEVEL_QUANTILE)) if spreads else float("inf")
    return ResponseLevels(noise_floor, rho, gain_z, shift_level, step_level, spread_level, len(spreads))


def response(
    observed: np.ndarray,
    predicted: np.ndarray,
    levels: ResponseLevels,
    residual_centre: np.ndarray | None = None,
) -> ResponseResult:
    """Verdict of one window (arrays of the window's samples)."""
    obs = np.asarray(observed, dtype="float64")
    pred = np.asarray(predicted, dtype="float64")
    centre = (
        np.zeros_like(obs) if residual_centre is None else np.asarray(residual_centre, dtype="float64")
    )
    ok = np.isfinite(obs) & np.isfinite(pred)
    obs, pred, centre = obs[ok], pred[ok], centre[ok]
    tau, step = _change_point(obs - pred)
    if not step / levels.noise_floor > levels.step_level:
        tau = 0
    st = _stats(obs, pred, levels.noise_floor, levels.rho, tau)
    if st is None:
        return ResponseResult(UNDEFINED, float("nan"), float("inf"), 0.0, float("nan"), float("nan"))
    shift = _shift(st["resid"], centre, tau)
    gain, se, move, spread = st["gain"], st["se"], st["move"], st["spread"]

    def result(verdict: str) -> ResponseResult:
        return ResponseResult(verdict, gain, se, move, shift, spread)

    if not move > levels.noise_floor or not levels.gain_z * se < HALF:
        return result(UNDEFINED)
    tol = levels.gain_z * se
    if abs(gain) <= tol:
        return result(STUCK)
    if abs(gain - 1.0) <= tol and abs(shift) > levels.shift_level and spread <= levels.spread_level:
        return result(OFFSET)
    return result(OTHER)
