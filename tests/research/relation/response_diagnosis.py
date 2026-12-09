"""Why a window reads ``undefined``: the gate of ``response.response`` that stops it (ADR-029 §9A.4 step 1).

``undefined_cause`` repeats the steps of ``response.response`` on one window, in
the same order and with the same helpers, and names the first gate that
returns ``undefined``:

``too_few_samples``
    fewer than ``MIN_WINDOW_SAMPLES`` finite samples (``_stats`` returns None).
``prediction_did_not_move``
    first gate: the prediction's move is not above the noise floor.
``gain_z_infinite``
    the prediction moved, but ``levels.gain_z`` is infinite: no clean window of
    the fit passed the move gate, so no window can ever be defined.
``gain_too_uncertain``
    second gate: ``gain_z * se`` is not below ``HALF``; ``n_eff_at_floor`` says
    whether the effective sample size was clipped to ``MIN_EFFECTIVE_SAMPLES``.

It returns ``None`` when the window does not read ``undefined``. Nothing here
changes a verdict; it only reads the same numbers.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from tests.research.relation.response import (
    HALF,
    MIN_EFFECTIVE_SAMPLES,
    MIN_WINDOW_SAMPLES,
    UNDEFINED,
    ResponseLevels,
    _change_point,
    _stats,
    response,
)

TOO_FEW_SAMPLES = "too_few_samples"
NO_MOVE = "prediction_did_not_move"
GAIN_Z_INFINITE = "gain_z_infinite"
GAIN_UNCERTAIN = "gain_too_uncertain"
CAUSES: tuple[str, ...] = (TOO_FEW_SAMPLES, NO_MOVE, GAIN_Z_INFINITE, GAIN_UNCERTAIN)


@dataclass(frozen=True)
class UndefinedCause:
    cause: str
    samples: int
    n_eff: float | None
    n_eff_at_floor: bool | None
    move_over_floor: float | None  # prediction move / noise floor
    gain_z_se: float | None  # gain_z * se, compared with HALF


def effective_samples(n: int, rho: float) -> float:
    """The effective sample size of ``response._stats`` (AR(1), clipped to [MIN_EFFECTIVE_SAMPLES, n])."""
    return float(np.clip(n * (1.0 - rho) / (1.0 + rho), MIN_EFFECTIVE_SAMPLES, n))


def undefined_cause(
    observed: np.ndarray,
    predicted: np.ndarray,
    levels: ResponseLevels,
    residual_centre: np.ndarray | None = None,
) -> UndefinedCause | None:
    """The gate that makes ``response(observed, predicted, levels, residual_centre)`` read ``undefined``."""
    obs = np.asarray(observed, dtype="float64")
    pred = np.asarray(predicted, dtype="float64")
    ok = np.isfinite(obs) & np.isfinite(pred)
    obs, pred = obs[ok], pred[ok]
    n = int(obs.size)
    if n < MIN_WINDOW_SAMPLES:
        cause = UndefinedCause(TOO_FEW_SAMPLES, n, None, None, None, None)
    else:
        tau, step = _change_point(obs - pred)
        if not step / levels.noise_floor > levels.step_level:
            tau = 0
        st = _stats(obs, pred, levels.noise_floor, levels.rho, tau)
        n_eff = effective_samples(n, levels.rho)
        at_floor = bool(n * (1.0 - levels.rho) / (1.0 + levels.rho) <= MIN_EFFECTIVE_SAMPLES)
        move_ratio = st["move"] / levels.noise_floor
        gz_se = levels.gain_z * st["se"] if math.isfinite(levels.gain_z) else float("inf")
        if not st["move"] > levels.noise_floor:
            cause = UndefinedCause(NO_MOVE, n, n_eff, at_floor, move_ratio, gz_se)
        elif not math.isfinite(levels.gain_z):
            cause = UndefinedCause(GAIN_Z_INFINITE, n, n_eff, at_floor, move_ratio, gz_se)
        elif not levels.gain_z * st["se"] < HALF:
            cause = UndefinedCause(GAIN_UNCERTAIN, n, n_eff, at_floor, move_ratio, gz_se)
        else:
            cause = None
    verdict = response(observed, predicted, levels, residual_centre).verdict
    if (cause is None) != (verdict != UNDEFINED):
        raise AssertionError(f"diagnosis {cause} disagrees with response verdict {verdict!r}")
    return cause


def count_causes(causes: Iterable[UndefinedCause | None]) -> dict:
    """Windows, defined windows and undefined windows per cause; uncertain ones split by the n_eff floor."""
    tally: Counter = Counter()
    at_floor = 0
    n = 0
    for c in causes:
        n += 1
        if c is None:
            tally["defined"] += 1
            continue
        tally[c.cause] += 1
        if c.cause == GAIN_UNCERTAIN and c.n_eff_at_floor:
            at_floor += 1
    undefined = n - tally["defined"]
    return {
        "windows": n,
        "defined": int(tally["defined"]),
        "undefined": int(undefined),
        "undefined_share": undefined / n if n else None,
        "causes": {c: int(tally.get(c, 0)) for c in CAUSES},
        "gain_too_uncertain_with_n_eff_at_floor": int(at_floor),
    }
