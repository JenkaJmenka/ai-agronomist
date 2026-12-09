"""Response test, second iteration (ADR-029 §9A.4 step 2): a longer response window and a per-hour noise floor.

RR-4's ``response.response`` reads the gain over the alert window ``L`` (1 h for
the selected configuration). The diagnosis (``response_diagnosis``) found that
in a window that short the prediction rarely moves by more than the clean noise
floor, so the first gate returns ``undefined`` almost always. The two means that
ADR-029 §9A.4 allows and that are used here:

* **Response window** ``R`` (minutes), longer than ``L``: the gain is read over
  the ``R`` minutes that end at the alert sample. ``R`` is one of
  ``RESPONSE_WINDOW_CHOICES`` (3, 6, 12, 24 h) and is chosen by
  ``choose_response_window`` from clean out-of-fold calibration windows only.
* **Noise floor per hour of day** (optional): the robust scale (MAD) of the
  clean out-of-fold residuals per hour bucket; a window's floor is the root mean
  square of its samples' hour floors (one hour bucket with too few samples falls
  back to the global floor, as ``rule.HourScale`` does).

Everything else is ``response.response`` and ``response.fit_levels`` unchanged:
the levels (``gain_z``, shift, step and spread levels) are refitted on clean
out-of-fold windows of length ``R``, with the same quantile. A still window
(the prediction does not move by more than the floor) still reads
``undefined``, never ``stuck``. The verdict is a label; it never gates an alert.

``fit_levels_v2(..., noise_floor_by_hour=False)`` over windows of ``R = L``
reproduces ``response.fit_levels`` exactly (a test checks it), so RR-4 is a
special case.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from tests.research.relation.response import (
    LEVEL_QUANTILE,
    MIN_WINDOW_SAMPLES,
    UNDEFINED,
    ResponseLevels,
    ResponseResult,
    _shift,
    _stats,
    _windows,
    fit_levels,
    response,
)
from tests.research.relation.rule import (
    HOUR_BUCKETS,
    MAD_TO_SIGMA,
    MIN_BUCKET_SAMPLES,
    hour_bucket,
)
from tests.research.relation.response_diagnosis import undefined_cause

RESPONSE_WINDOW_CHOICES: tuple[int, ...] = (180, 360, 720, 1440)


@dataclass(frozen=True)
class ResponseLevelsV2:
    """``ResponseLevels`` of window ``R`` and, optionally, a noise floor per hour bucket."""

    base: ResponseLevels
    response_minutes: float
    floor_by_hour: tuple[float, ...] | None = None

    def window_levels(self, index: pd.DatetimeIndex | None) -> ResponseLevels:
        """The levels with the noise floor of a window whose samples have timestamps ``index``."""
        if self.floor_by_hour is None or index is None or len(index) == 0:
            return self.base
        floors = np.asarray(self.floor_by_hour)[hour_bucket(pd.DatetimeIndex(index), len(self.floor_by_hour))]
        return dataclasses.replace(self.base, noise_floor=float(np.sqrt(np.mean(floors**2))))


def _residual_pool(clean_oof, target):
    idx = pd.DatetimeIndex(np.concatenate([r.index.asi8 for _, r in clean_oof])).tz_localize("UTC")
    vals = np.concatenate([r[target].to_numpy(dtype="float64") for _, r in clean_oof])
    ok = np.isfinite(vals)
    return idx[ok], vals[ok]


def hour_floors(clean_oof, target: str, buckets: int = HOUR_BUCKETS) -> tuple[float, ...]:
    """Robust residual scale per hour bucket from clean out-of-fold residuals (global floor as fallback)."""
    idx, vals = _residual_pool(clean_oof, target)
    centre = float(np.median(vals))
    g = float(MAD_TO_SIGMA * np.median(np.abs(vals - centre)))
    if not g > 0:
        raise ValueError(f"clean residuals of {target!r} have zero spread")
    b = hour_bucket(idx, buckets)
    out = []
    for h in range(buckets):
        sel = vals[b == h]
        if sel.size >= MIN_BUCKET_SAMPLES:
            c = float(np.median(sel))
            s = float(MAD_TO_SIGMA * np.median(np.abs(sel - c)))
            out.append(s if s > 0 else g)
        else:
            out.append(g)
    return tuple(out)


def fit_levels_v2(
    clean_oof: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    target: str,
    response_minutes: float,
    residual_centre=None,
    *,
    noise_floor_by_hour: bool = False,
) -> ResponseLevelsV2:
    """``response.fit_levels`` over clean windows of length ``response_minutes``, optionally with hour floors.

    The global noise floor and the lag-1 autocorrelation are those of
    ``fit_levels``. With ``noise_floor_by_hour`` every clean window is measured
    against its own window floor, exactly as ``response_v2`` measures a window.
    """
    base = fit_levels(clean_oof, target, response_minutes, residual_centre)
    if not noise_floor_by_hour:
        return ResponseLevelsV2(base, float(response_minutes), None)
    floors = hour_floors(clean_oof, target)
    shell = ResponseLevelsV2(base, float(response_minutes), floors)
    z_gain, shifts, spreads, steps = [], [], [], []
    for pred, r in clean_oof:
        p = pred[target].to_numpy(dtype="float64")
        rr = r[target].to_numpy(dtype="float64")
        c = np.zeros_like(rr) if residual_centre is None else residual_centre(target, r.index)
        for sl in _windows(r.index, response_minutes):
            ok = np.isfinite(p[sl]) & np.isfinite(rr[sl])
            lv = shell.window_levels(r.index[sl][ok])
            st = _stats((p[sl] + rr[sl])[ok], p[sl][ok], lv.noise_floor, lv.rho)
            if st is None:
                continue
            spreads.append(st["spread"])
            steps.append(st["step"])
            shifts.append(abs(_shift(st["resid"], c[sl][ok], 0)))
            if st["move"] > lv.noise_floor:
                z_gain.append(abs(st["gain"] - 1.0) / st["se"])

    def q(values):
        return float(np.quantile(values, LEVEL_QUANTILE)) if values else float("inf")

    refit = dataclasses.replace(base, gain_z=q(z_gain), shift_level=q(shifts), step_level=q(steps),
                                spread_level=q(spreads), clean_windows=len(spreads))
    return ResponseLevelsV2(refit, float(response_minutes), floors)


def response_v2(
    observed: np.ndarray,
    predicted: np.ndarray,
    levels: ResponseLevelsV2,
    residual_centre: np.ndarray | None = None,
    index: pd.DatetimeIndex | None = None,
) -> ResponseResult:
    """``response.response`` with the window's noise floor (``index``: the window's timestamps)."""
    obs = np.asarray(observed, dtype="float64")
    pred = np.asarray(predicted, dtype="float64")
    ok = np.isfinite(obs) & np.isfinite(pred)
    lv = levels.window_levels(None if index is None else pd.DatetimeIndex(index)[ok])
    return response(obs, pred, lv, residual_centre)


def undefined_cause_v2(observed, predicted, levels: ResponseLevelsV2, residual_centre=None, index=None):
    obs = np.asarray(observed, dtype="float64")
    pred = np.asarray(predicted, dtype="float64")
    ok = np.isfinite(obs) & np.isfinite(pred)
    lv = levels.window_levels(None if index is None else pd.DatetimeIndex(index)[ok])
    return undefined_cause(obs, pred, lv, residual_centre)


def window_slice(index: pd.DatetimeIndex, pos: int, minutes: float) -> slice:
    """Positions of the trailing window ``(t - minutes, t]`` that ends at sample ``pos``."""
    lo = int(index.searchsorted(index[pos] - pd.Timedelta(minutes=minutes), side="right"))
    return slice(lo, pos + 1)


def clean_undefined_share(clean_oof, target: str, levels: ResponseLevelsV2, residual_centre=None) -> dict:
    """``undefined`` share over the clean out-of-fold windows of length ``R`` (as the levels were fitted)."""
    n = undefined = 0
    for pred, r in clean_oof:
        p = pred[target].to_numpy(dtype="float64")
        rr = r[target].to_numpy(dtype="float64")
        c = np.zeros_like(rr) if residual_centre is None else residual_centre(target, r.index)
        for sl in _windows(r.index, levels.response_minutes):
            res = response_v2(p[sl] + rr[sl], p[sl], levels, c[sl], r.index[sl])
            n += 1
            undefined += res.verdict == UNDEFINED
    return {"windows": n, "undefined": undefined, "undefined_share": undefined / n if n else None}


FLOOR_OPTIONS: tuple[bool, ...] = (False, True)  # global floor first: it wins a tie


def choose_response_window(
    clean_oof: Sequence[tuple[pd.DataFrame, pd.DataFrame]],
    targets: Sequence[str],
    residual_centre=None,
    *,
    longer_than: float = 0.0,
    choices: Sequence[int] = RESPONSE_WINDOW_CHOICES,
    floor_options: Sequence[bool] = FLOOR_OPTIONS,
) -> tuple[dict[str, ResponseLevelsV2], dict, list[dict]]:
    """The ``(R, floor)`` with the lowest ``undefined`` share on clean out-of-fold windows.

    ``R`` runs over the ``choices`` longer than ``longer_than`` (the alert window
    ``L``), the floor over global and per hour. The share is pooled over
    ``targets``; ties go to the shorter window (the label comes sooner), then to
    the global floor (the simpler one). Reads clean calibration residuals only:
    there is no argument through which fault data or a test week could enter,
    and no share is typed in. Returns ``(levels per target, chosen row, all rows)``.
    """
    rows, fitted = [], {}
    for minutes in [c for c in choices if c > longer_than]:
        for by_hour in floor_options:
            n = undefined = 0
            per_target, levels = {}, {}
            for t in targets:
                lv = fit_levels_v2(clean_oof, t, minutes, residual_centre, noise_floor_by_hour=by_hour)
                s = clean_undefined_share(clean_oof, t, lv, residual_centre)
                per_target[t] = {**s, "gain_z": lv.base.gain_z}
                levels[t] = lv
                n += s["windows"]
                undefined += s["undefined"]
            fitted[(int(minutes), bool(by_hour))] = levels
            rows.append({"response_minutes": int(minutes), "noise_floor_by_hour": bool(by_hour), "windows": n,
                         "undefined": undefined, "undefined_share": undefined / n if n else None,
                         "per_target": per_target})
    if not rows:
        raise ValueError(f"no response window in {tuple(choices)} is longer than {longer_than} min")
    best = min(rows, key=lambda r: (r["undefined_share"] if r["undefined_share"] is not None else 2.0,
                                    r["response_minutes"], r["noise_floor_by_hour"]))
    return fitted[(best["response_minutes"], best["noise_floor_by_hour"])], best, rows


__all__ = [
    "FLOOR_OPTIONS",
    "MIN_WINDOW_SAMPLES",
    "RESPONSE_WINDOW_CHOICES",
    "ResponseLevelsV2",
    "choose_response_window",
    "clean_undefined_share",
    "fit_levels_v2",
    "hour_floors",
    "response_v2",
    "undefined_cause_v2",
    "window_slice",
]
