"""Shared persistent-residual rule (ADR-029 §2.3, ADR-030 §7).

One rule for every residual detector (the pair checks, and the relation
detector if it is built):

1. a residual ``r = observed - predicted`` per target (built by the caller);
2. standardised per hour-of-day bucket by a robust centre (median) and scale
   (``RESIDUAL_RULE_MAD_TO_SIGMA`` x MAD) taken from **out-of-fold** clean
   residuals;
3. an alert sample when ``|z| >= k`` in at least a share ``m`` of the finite
   samples of the trailing window of length ``L``, and the window holds at
   least ``RESIDUAL_RULE_MIN_WINDOW_FILL`` of its expected samples;
4. ``k`` the smallest level of a grid that meets the alert budget on clean
   data only (``calibrate_k`` has no parameter through which fault data could
   enter);
5. episodes are maximal runs of alert samples, merged at
   ``SITE_DETECTOR_EPISODE_GAP_MINUTES``.

Series are ``pandas.Series`` indexed by timestamp (a naive index is taken to
be UTC); hour buckets are UTC hours 0-23. Pure functions, no clock.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    RESIDUAL_RULE_K_GRID,
    RESIDUAL_RULE_MAD_TO_SIGMA,
    RESIDUAL_RULE_MIN_WINDOW_FILL,
    RESIDUAL_RULE_SCALE_FLOOR_FRACTION,
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
)
from src.models.site_detection.budget import budget_stats, meets_budget, merge_runs
from src.models.site_detection.site_context import is_day

_HOURS = np.arange(24)


def _utc_index(series: pd.Series) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(series.index)
    return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")


def _as_utc_series(series: pd.Series) -> pd.Series:
    """``series`` as float, indexed by a sorted UTC DatetimeIndex."""
    out = pd.Series(np.asarray(series, dtype="float64"), index=_utc_index(series))
    return out.sort_index()


def _robust(values: np.ndarray) -> Tuple[float, float]:
    """``(median, MAD_TO_SIGMA * MAD)`` of the finite ``values``; NaN when there are none."""
    v = values[np.isfinite(values)]
    if v.size == 0:
        return float("nan"), float("nan")
    centre = float(np.median(v))
    return centre, float(RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(v - centre)))


def hour_scale(clean_residuals_by_week: Mapping[Any, pd.Series]) -> pd.DataFrame:
    """Robust centre and scale per UTC hour-of-day bucket of clean residuals.

    Returns a DataFrame indexed by hour 0-23 with columns ``centre`` (median)
    and ``scale`` (``RESIDUAL_RULE_MAD_TO_SIGMA`` x MAD). Every scale is at
    least ``RESIDUAL_RULE_SCALE_FLOOR_FRACTION`` x the scale of all residuals
    pooled (and strictly positive), so no bucket divides by zero. A bucket
    without finite residuals takes the pooled centre and scale.
    """
    parts = [_as_utc_series(s) for s in clean_residuals_by_week.values() if len(s)]
    if not parts:
        raise ValueError("hour_scale needs at least one clean residual")
    pooled = pd.concat(parts)
    values = pooled.to_numpy()
    if not np.isfinite(values).any():
        raise ValueError("hour_scale needs at least one finite clean residual")
    pooled_centre, pooled_scale = _robust(values)
    floor = max(RESIDUAL_RULE_SCALE_FLOOR_FRACTION * pooled_scale, np.finfo("float64").eps)

    hours = pooled.index.hour.to_numpy()
    centres, scales = [], []
    for h in _HOURS:
        centre, scale = _robust(values[hours == h])
        if not np.isfinite(centre):
            centre, scale = pooled_centre, pooled_scale
        centres.append(centre)
        scales.append(max(scale, floor))
    return pd.DataFrame({"centre": centres, "scale": scales}, index=pd.Index(_HOURS, name="hour"))


def regime_scale(clean_residuals_by_week: Mapping[Any, pd.Series], day_window: Mapping[str, int]) -> pd.DataFrame:
    """Hourly centre and one robust spread per control regime (ADR-048 D3).

    Same index and columns as ``hour_scale``. ``centre`` is ``hour_scale``'s
    centre of each UTC hour. ``scale`` is, for the hours of each regime (day or
    night by ``site_context.is_day`` with ``day_window``),
    ``RESIDUAL_RULE_MAD_TO_SIGMA`` x the MAD of ``residual - centre[hour]``
    pooled over the finite clean residuals of that regime, written to every
    hour of the regime. Every scale is at least ``hour_scale``'s floor
    (``RESIDUAL_RULE_SCALE_FLOOR_FRACTION`` x the pooled scale, strictly
    positive); a regime without finite residuals takes the pooled scale.
    """
    hourly = hour_scale(clean_residuals_by_week)
    parts = [_as_utc_series(s) for s in clean_residuals_by_week.values() if len(s)]
    pooled = pd.concat(parts)
    values = pooled.to_numpy()
    _, pooled_scale = _robust(values)
    floor = max(RESIDUAL_RULE_SCALE_FLOOR_FRACTION * pooled_scale, np.finfo("float64").eps)

    centres = hourly["centre"].reindex(_HOURS).to_numpy()
    sample_hours = pooled.index.hour.to_numpy()
    centred = values - centres[sample_hours]
    sample_day = is_day(sample_hours, day_window)
    hour_day = is_day(_HOURS, day_window)
    scales = np.empty(_HOURS.size, dtype="float64")
    for regime_is_day in (True, False):
        _, spread = _robust(centred[sample_day == regime_is_day])
        if not np.isfinite(spread):
            spread = pooled_scale
        scales[hour_day == regime_is_day] = max(spread, floor)
    return pd.DataFrame({"centre": centres, "scale": scales}, index=pd.Index(_HOURS, name="hour"))


def standardise(residual: pd.Series, scale: pd.DataFrame) -> pd.Series:
    """``z = (residual - centre[hour]) / scale[hour]`` with ``scale`` from ``hour_scale``.

    The result keeps the residual's values order and is indexed by UTC
    timestamps; non-finite residuals stay NaN.
    """
    r = _as_utc_series(residual)
    hours = r.index.hour.to_numpy()
    centre = scale["centre"].reindex(_HOURS).to_numpy()[hours]
    spread = scale["scale"].reindex(_HOURS).to_numpy()[hours]
    return pd.Series((r.to_numpy() - centre) / spread, index=r.index)


def out_of_fold_z(
    clean_residuals_by_week: Mapping[Any, pd.Series],
    *,
    scale_fn: Callable[[Mapping[Any, pd.Series]], pd.DataFrame] = hour_scale,
) -> Dict[Any, pd.Series]:
    """Each week's residuals standardised by the hour scale of the *other* weeks.

    ``scale_fn`` builds the scale from the other weeks (default ``hour_scale``;
    ``regime_scale`` with a day window for ADR-048 D3). Needs at least two
    weeks. Returns ``{week: z}`` with the input's keys.
    """
    weeks = list(clean_residuals_by_week)
    if len(weeks) < 2:
        raise ValueError("out_of_fold_z needs at least two clean weeks")
    out: Dict[Any, pd.Series] = {}
    for week in weeks:
        others = {w: clean_residuals_by_week[w] for w in weeks if w != week}
        out[week] = standardise(clean_residuals_by_week[week], scale_fn(others))
    return out


def persistent_alerts(z: pd.Series, *, k: float, window_minutes: float, share: float) -> pd.Series:
    """Boolean per sample: the trailing window ``(t - L, t]`` is a persistent residual.

    A sample alerts when, in its trailing window of ``window_minutes``,
    ``|z| >= k`` holds for at least ``share`` of the finite samples, and the
    finite samples are at least ``RESIDUAL_RULE_MIN_WINDOW_FILL`` of the
    samples expected at the series' median sample interval. A single large
    residual is therefore not an alert. Fewer than two samples never alert.
    """
    s = _as_utc_series(z)
    if len(s) < 2:
        return pd.Series(False, index=s.index, dtype=bool)
    step = pd.Series(s.index).diff().dropna().median()
    if pd.isna(step) or step <= pd.Timedelta(0):
        return pd.Series(False, index=s.index, dtype=bool)
    expected = pd.Timedelta(minutes=window_minutes) / step

    values = s.to_numpy()
    finite = np.isfinite(values)
    exceed = finite & (np.abs(np.where(finite, values, 0.0)) >= k)
    window = pd.Timedelta(minutes=window_minutes)
    n_finite = pd.Series(finite.astype("float64"), index=s.index).rolling(window).sum().to_numpy()
    n_exceed = pd.Series(exceed.astype("float64"), index=s.index).rolling(window).sum().to_numpy()

    enough = n_finite >= RESIDUAL_RULE_MIN_WINDOW_FILL * expected
    persistent = n_exceed >= share * n_finite
    return pd.Series(enough & persistent & (n_finite > 0), index=s.index, dtype=bool)


def episodes_from_alerts(
    alerts: pd.Series, gap_minutes: float = SITE_DETECTOR_EPISODE_GAP_MINUTES
) -> List[Tuple[pd.Timestamp, pd.Timestamp]]:
    """Merge the alert samples into ``(start, end)`` episodes with ``merge_runs`` (PR-2)."""
    a = pd.Series(np.asarray(alerts, dtype=bool), index=_utc_index(alerts))
    return merge_runs(list(a.index[a.to_numpy()]), gap_minutes)


def calibrate_k(
    clean_z_by_week_list: Sequence[Mapping[Any, pd.Series]],
    *,
    window_minutes: float,
    share: float,
    k_grid: Sequence[float] = RESIDUAL_RULE_K_GRID,
) -> Optional[float]:
    """Smallest ``k`` of ``k_grid`` whose clean per-week episode counts meet the budget.

    ``clean_z_by_week_list`` holds one ``{week: z}`` mapping per series (for
    example per target), all from clean, out-of-fold data. For each ``k`` the
    rule runs on every week of every series; a week's count is the sum of its
    episodes over the series. Returns None when no ``k`` of the grid meets the
    budget (``meets_budget``). Clean data only: there is deliberately no
    parameter through which fault data could enter.
    """
    weeks: List[Any] = []
    for by_week in clean_z_by_week_list:
        for w in by_week:
            if w not in weeks:
                weeks.append(w)
    if not weeks:
        return None
    for k in sorted(float(x) for x in k_grid):
        counts = {w: 0 for w in weeks}
        for by_week in clean_z_by_week_list:
            for w, z in by_week.items():
                alerts = persistent_alerts(z, k=k, window_minutes=window_minutes, share=share)
                counts[w] += len(episodes_from_alerts(alerts))
        if meets_budget(budget_stats([counts[w] for w in weeks])):
            return k
    return None
