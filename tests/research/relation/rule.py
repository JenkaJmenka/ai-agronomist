"""Persistent-residual rule and the calibration of ``k`` (ADR-029 §2.3).

1. Residual ``r = observed - predicted`` per target (``models.residuals``).
2. ``HourScale``: robust centre (median) and scale (MAD x 1.4826) per hour-of-day
   bucket (UTC), fitted on out-of-fold clean residuals. ``z = (r - centre) / scale``.
3. ``window_alerts``: a sample is an alert sample when ``|z| >= k`` in at least a
   share ``m`` of the samples a trailing window of length ``L`` ending at it
   should hold (``ceil(m * L / sample period)``). Missing samples never count as
   exceedances, so a gap cannot create an alert.
4. ``calibrate_k``: the smallest ``k`` of a grid at which the episodes per clean
   week, in total over the targets, have median <= 1 and p90 <= 3 (ADR-016 §4.4;
   episodes as ``tests/research/injection/metrics.episodes``). It reads clean
   residuals only; there is no argument through which fault data could enter.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from tests.research.injection.metrics import Alert, episodes
from tests.research.relation.features import HOURS_PER_DAY, hour_of_day

MAD_TO_SIGMA = 1.4826
HOUR_BUCKETS = 24
MIN_BUCKET_SAMPLES = 30
MIN_SCALE_SHARE = 0.1  # floor of a bucket scale, as a share of the target's global scale
DEFAULT_WINDOW_SHARE = 0.8
WINDOW_MINUTES_CHOICES: tuple[int, ...] = (60, 180, 360)
DEFAULT_WINDOW_MINUTES = 60
BUDGET_MEDIAN = 1.0
BUDGET_P90 = 3.0
BUDGET_P90_PERCENTILE = 90
K_START = 1.0
K_STOP = 12.0
K_STEP = 0.25
K_GRID: tuple[float, ...] = tuple(
    float(k) for k in np.round(np.arange(K_START, K_STOP + K_STEP / 2, K_STEP), 6)
)
_SHARE_EPS = 1e-9


def _mad_scale(values: np.ndarray, centre: float) -> float:
    return float(MAD_TO_SIGMA * np.median(np.abs(values - centre)))


def hour_bucket(index: pd.DatetimeIndex, buckets: int = HOUR_BUCKETS) -> np.ndarray:
    b = np.floor(hour_of_day(index) * buckets / HOURS_PER_DAY).astype(int)
    return np.clip(b, 0, buckets - 1)


class HourScale:
    """Robust centre and scale per target and hour-of-day bucket."""

    def __init__(self, buckets: int = HOUR_BUCKETS) -> None:
        self.buckets = int(buckets)
        self.centre_: dict[str, np.ndarray] = {}
        self.scale_: dict[str, np.ndarray] = {}
        self.global_scale_: dict[str, float] = {}

    @classmethod
    def fit(cls, residuals: pd.DataFrame, buckets: int = HOUR_BUCKETS) -> HourScale:
        self = cls(buckets)
        bucket = hour_bucket(residuals.index, buckets)
        for target in residuals.columns:
            r = residuals[target].to_numpy(dtype="float64")
            ok = np.isfinite(r)
            if not ok.any():
                raise ValueError(f"no finite clean residual for {target!r}")
            g_centre = float(np.median(r[ok]))
            g_scale = _mad_scale(r[ok], g_centre)
            if not g_scale > 0:
                raise ValueError(f"clean residuals of {target!r} have zero spread")
            centre = np.full(buckets, g_centre)
            scale = np.full(buckets, g_scale)
            for b in range(buckets):
                sel = r[ok & (bucket == b)]
                if sel.size >= MIN_BUCKET_SAMPLES:
                    centre[b] = float(np.median(sel))
                    scale[b] = max(_mad_scale(sel, centre[b]), MIN_SCALE_SHARE * g_scale)
            self.centre_[target], self.scale_[target] = centre, scale
            self.global_scale_[target] = g_scale
        return self

    def centre(self, target: str, index: pd.DatetimeIndex) -> np.ndarray:
        return self.centre_[target][hour_bucket(index, self.buckets)]

    def scale(self, target: str, index: pd.DatetimeIndex) -> np.ndarray:
        return self.scale_[target][hour_bucket(index, self.buckets)]

    def z(self, residuals: pd.DataFrame) -> pd.DataFrame:
        out = {}
        for target in residuals.columns:
            r = residuals[target].to_numpy(dtype="float64")
            out[target] = (r - self.centre(target, residuals.index)) / self.scale(target, residuals.index)
        return pd.DataFrame(out, index=residuals.index)


def sample_minutes(index: pd.DatetimeIndex) -> float:
    """The typical sample period (median step) in minutes."""
    if len(index) < 2:
        raise ValueError("need at least two samples to know the sample period")
    return float(pd.Series(index).diff().dropna().median() / pd.Timedelta(minutes=1))


def required_exceedances(window_minutes: float, share: float, period_minutes: float) -> int:
    expected = window_minutes / period_minutes
    return max(1, math.ceil(share * expected - _SHARE_EPS))


def window_alerts(
    z: pd.Series,
    k: float,
    window_minutes: float = DEFAULT_WINDOW_MINUTES,
    share: float = DEFAULT_WINDOW_SHARE,
    period_minutes: float | None = None,
) -> pd.Series:
    """Boolean series: ``|z| >= k`` in at least ``share`` of the trailing window ``(t - L, t]``."""
    if period_minutes is None:
        period_minutes = sample_minutes(z.index)
    vals = z.to_numpy(dtype="float64")
    exceed = pd.Series((np.isfinite(vals) & (np.abs(vals) >= k)).astype("float64"), index=z.index)
    counts = exceed.rolling(pd.Timedelta(minutes=window_minutes), closed="right").sum()
    need = required_exceedances(window_minutes, share, period_minutes)
    return counts >= need


def alert_mask(
    z: pd.DataFrame,
    k: float,
    window_minutes: float = DEFAULT_WINDOW_MINUTES,
    share: float = DEFAULT_WINDOW_SHARE,
) -> pd.DataFrame:
    period = sample_minutes(z.index)
    return pd.DataFrame(
        {t: window_alerts(z[t], k, window_minutes, share, period) for t in z.columns}, index=z.index
    )


def mask_alerts(mask: pd.DataFrame, detector: str = "") -> list[Alert]:
    out: list[Alert] = []
    for target in mask.columns:
        for ts in mask.index[mask[target].to_numpy(dtype=bool)]:
            out.append(Alert(target, ts, detector))
    return out


def _as_weeks(residuals_by_week: Mapping | Sequence) -> list[pd.DataFrame]:
    weeks = list(residuals_by_week.values()) if isinstance(residuals_by_week, Mapping) else list(residuals_by_week)
    if not weeks:
        raise ValueError("no clean week given")
    return weeks


def episodes_per_week(
    residuals_by_week: Mapping | Sequence,
    scale: HourScale,
    k: float,
    window_minutes: float = DEFAULT_WINDOW_MINUTES,
    share: float = DEFAULT_WINDOW_SHARE,
) -> list[int]:
    """Episodes per week, in total over the targets, at level ``k``."""
    counts = []
    for res in _as_weeks(residuals_by_week):
        if len(res) < 2:
            counts.append(0)
            continue
        mask = alert_mask(scale.z(res), k, window_minutes, share)
        counts.append(len(episodes(mask_alerts(mask))))
    return counts


def meets_budget(counts: Sequence[int]) -> bool:
    arr = np.asarray(counts, dtype="float64")
    return bool(np.median(arr) <= BUDGET_MEDIAN and np.percentile(arr, BUDGET_P90_PERCENTILE) <= BUDGET_P90)


def fit_scale(residuals_by_week: Mapping | Sequence, buckets: int = HOUR_BUCKETS) -> HourScale:
    return HourScale.fit(pd.concat(_as_weeks(residuals_by_week)), buckets)


def calibrate_k(
    clean_residuals_by_week: Mapping | Sequence,
    L: float = DEFAULT_WINDOW_MINUTES,
    m: float = DEFAULT_WINDOW_SHARE,
) -> float | None:
    """Smallest ``k`` of ``K_GRID`` meeting the budget on clean weeks; ``None`` if none does.

    ``clean_residuals_by_week``: out-of-fold clean residuals, one frame per week
    (columns: targets). ``L`` in minutes, ``m`` the window share.
    """
    weeks = _as_weeks(clean_residuals_by_week)
    scale = fit_scale(weeks)
    for k in K_GRID:
        if meets_budget(episodes_per_week(weeks, scale, k, L, m)):
            return k
    return None
