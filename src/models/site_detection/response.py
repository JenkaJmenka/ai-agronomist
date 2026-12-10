"""Response test: stuck or offset (ADR-029 §2.4).

Over a window, regress the change of the observed target on the change of its
prediction. "Change" is taken relative to the window mean (both series are
demeaned over their paired finite samples), so the gain is
``cov(observed, predicted) / var(predicted)``; a constant offset does not move
it, and white jitter on a stuck sensor is not correlated with the prediction.

The verdict is a label on an alert; it gates nothing (ADR-029 §9A.4 item 3).
Every level comes from clean data passed in by the caller:

- ``clean_noise_floor``: the clean residual noise level in the target's units
  (for example ``RESIDUAL_RULE_MAD_TO_SIGMA`` x MAD of clean out-of-fold
  residuals);
- ``clean_gain_band``: ``(low, high)`` gains seen on clean windows.

Pure functions, no clock.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import RESIDUAL_RULE_MAD_TO_SIGMA, RESPONSE_MIN_SAMPLES, RESPONSE_SPREAD_RATIO_MAX

VERDICTS: Tuple[str, ...] = ("stuck", "offset", "undefined", "other")


def _paired(observed, predicted) -> Tuple[np.ndarray, np.ndarray]:
    """Aligned finite pairs; Series are aligned on their index, arrays by position."""
    if isinstance(observed, pd.Series) and isinstance(predicted, pd.Series):
        frame = pd.concat([observed.rename("o"), predicted.rename("p")], axis=1)
        o, p = frame["o"].to_numpy(dtype="float64"), frame["p"].to_numpy(dtype="float64")
    else:
        o = np.asarray(observed, dtype="float64")
        p = np.asarray(predicted, dtype="float64")
        if o.shape != p.shape:
            raise ValueError("observed and predicted must have the same length")
    keep = np.isfinite(o) & np.isfinite(p)
    return o[keep], p[keep]


def window_gain(observed, predicted) -> Optional[float]:
    """Gain of the observed changes on the predicted changes, or None when undefined.

    None when fewer than ``RESPONSE_MIN_SAMPLES`` paired finite samples exist or
    the prediction does not vary at all.
    """
    o, p = _paired(observed, predicted)
    if o.size < RESPONSE_MIN_SAMPLES:
        return None
    dp = p - p.mean()
    denom = float(np.dot(dp, dp))
    if denom <= 0.0:
        return None
    return float(np.dot(o - o.mean(), dp) / denom)


def response_verdict(
    observed,
    predicted,
    *,
    clean_noise_floor: float,
    clean_gain_band: Sequence[float],
) -> str:
    """One of ``'stuck'``, ``'offset'``, ``'undefined'``, ``'other'`` for one window.

    - ``'undefined'``: fewer than ``RESPONSE_MIN_SAMPLES`` paired finite
      samples, or the prediction moved (max - min) by no more than
      ``clean_noise_floor`` - a still night is never called stuck.
    - ``'stuck'``: the gain is outside the clean band and closer to 0 than to
      the band while the prediction moved.
    - ``'offset'``: the gain is inside the clean band, the residual mean is
      shifted by more than ``clean_noise_floor`` and the residual's robust
      spread is at most ``RESPONSE_SPREAD_RATIO_MAX`` x ``clean_noise_floor``.
    - ``'other'``: anything else.
    """
    low, high = sorted(float(x) for x in clean_gain_band)
    floor = float(clean_noise_floor)
    o, p = _paired(observed, predicted)
    if o.size < RESPONSE_MIN_SAMPLES:
        return "undefined"
    if float(p.max() - p.min()) <= floor:
        return "undefined"
    gain = window_gain(o, p)
    if gain is None:
        return "undefined"

    in_band = low <= gain <= high
    if not in_band:
        distance_to_band = low - gain if gain < low else gain - high
        if abs(gain) < distance_to_band:
            return "stuck"
        return "other"

    residual = o - p
    shift = float(np.mean(residual))
    centre = float(np.median(residual))
    spread = float(RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(residual - centre)))
    if abs(shift) > floor and spread <= RESPONSE_SPREAD_RATIO_MAX * floor:
        return "offset"
    return "other"
