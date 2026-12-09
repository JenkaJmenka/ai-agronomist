"""Wider budget search (ADR-029 §9A.5): minimum episode length and ``k`` from two clean checks.

A configuration is ``(family, L, m, D)`` on S-roles. ``L`` and ``m`` are the
window rule of RR-3 (``rule.window_alerts``), unchanged. New here:

* **Minimum episode length** ``D`` (``min_episode_filter``). Episodes are
  formed as ``tests/research/injection/metrics.episodes`` forms them: alert
  samples on one target less than ``EPISODE_GAP_MINUTES`` apart are one
  episode. An alert sample is kept only if, at that sample, its episode has
  already lasted at least ``D``: ``t - start of its episode >= D``. Only that
  sample and earlier ones are read (causal); ``D = 0`` keeps every sample, so
  it gives exactly ``rule.window_alerts``.
* **``k`` from two checks** (``calibrate_k_v2``): the smallest value of
  ``K_GRID_V2`` (1.0 to 30.0, step 0.25) at which **both**

  1. *all weeks*: the 13 calibration weeks on leave-one-week-out residuals,
     scaled by the ``HourScale`` of those residuals (as RR-4), and
  2. *forward*: the late calibration weeks ``LATE_WEEKS`` scored by a model
     fitted on the early weeks ``EARLY_WEEKS`` only, scaled by the
     ``HourScale`` of the leave-one-week-out residuals inside the early weeks,

  meet the budget statistic of ``rule.meets_budget`` (median <= 1 and p90 <= 3
  episodes per week, in total over the targets). Episodes per week are counted
  as ``rule.episodes_per_week`` counts them (one frame per week, episodes by
  ``metrics.episodes`` on the kept samples). The function takes clean residual
  frames only: there is no argument through which fault data or a test week
  could enter.

Speed: the search scans up to 117 levels for 4 values of ``D``. For each week
and target the ``need``-th largest finite ``|z|`` of the trailing window is
computed once (``window_order_statistic``); ``|z| >= k`` in at least ``need``
samples of the window is the same as that order statistic being ``>= k``. The
episode count of the scan is then a few array operations. The ``k`` that is
returned is counted again with the unchanged ``rule.alert_mask`` and
``metrics.episodes`` and must give the same counts (else ``AssertionError``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from tests.research.injection.metrics import episodes
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION
from tests.research.relation.rule import (
    BUDGET_P90_PERCENTILE,
    K_STEP,
    HourScale,
    _as_weeks,
    fit_scale,
    mask_alerts,
    meets_budget,
    required_exceedances,
    sample_minutes,
    window_alerts,
)

WINDOWS_V2: tuple[int, ...] = (60, 180, 360, 720)
SHARES_V2: tuple[float, ...] = (0.6, 0.8, 0.95)
MIN_EPISODE_MINUTES: tuple[int, ...] = (0, 60, 180, 360)
K_START_V2 = 1.0
K_STOP_V2 = 30.0
K_STEP_V2 = K_STEP
K_GRID_V2: tuple[float, ...] = tuple(
    float(k) for k in np.round(np.arange(K_START_V2, K_STOP_V2 + K_STEP_V2 / 2, K_STEP_V2), 6)
)
EARLY_WEEKS: tuple[int, ...] = (0, 1, 4, 5, 6, 8, 13)
LATE_WEEKS: tuple[int, ...] = (16, 18, 20, 21, 23, 24)
EPISODE_GAP_MINUTES = 60  # metrics.episodes' default gap
ALL_WEEKS_CHECK = "all_weeks"
FORWARD_CHECK = "forward"

assert set(EARLY_WEEKS) | set(LATE_WEEKS) == set(CLEAN_WEEKS_CALIBRATION)
assert not set(EARLY_WEEKS) & set(LATE_WEEKS)


# ---------------------------------------------------------------------------
# Minimum episode length
# ---------------------------------------------------------------------------

def min_episode_keep(timestamps: np.ndarray, flags: np.ndarray, min_minutes: float,
                     gap_minutes: float = EPISODE_GAP_MINUTES) -> np.ndarray:
    """Boolean array: alert samples whose episode, at that sample, has lasted at least ``min_minutes``.

    ``timestamps`` are int64 nanoseconds in time order, ``flags`` the alert
    samples. Walks forward only: a sample's start of episode depends on that
    sample and earlier alert samples.
    """
    flags = np.asarray(flags, dtype=bool)
    keep = np.zeros(flags.shape, dtype=bool)
    pos = np.flatnonzero(flags)
    if pos.size == 0:
        return keep
    if min_minutes <= 0:
        keep[pos] = True
        return keep
    ts = np.asarray(timestamps, dtype="int64")[pos]
    gap = int(pd.Timedelta(minutes=gap_minutes).value)
    new = np.empty(pos.size, dtype=bool)
    new[0] = True
    new[1:] = np.diff(ts) >= gap
    start = ts[np.flatnonzero(new)][np.cumsum(new) - 1]
    keep[pos] = (ts - start) >= int(pd.Timedelta(minutes=min_minutes).value)
    return keep


def min_episode_filter(alerts: pd.Series, min_minutes: float) -> pd.Series:
    """``alerts`` (boolean, time index) with the samples whose episode is still shorter than ``D`` dropped."""
    keep = min_episode_keep(alerts.index.asi8, alerts.to_numpy(dtype=bool), min_minutes)
    return pd.Series(keep, index=alerts.index)


def window_alerts_v2(z: pd.Series, k: float, window_minutes: float, share: float, min_minutes: float,
                     period_minutes: float | None = None) -> pd.Series:
    """``rule.window_alerts`` followed by the minimum-episode filter."""
    return min_episode_filter(window_alerts(z, k, window_minutes, share, period_minutes), min_minutes)


def alert_mask_v2(z: pd.DataFrame, k: float, window_minutes: float, share: float,
                  min_minutes: float) -> pd.DataFrame:
    period = sample_minutes(z.index)
    return pd.DataFrame(
        {t: window_alerts_v2(z[t], k, window_minutes, share, min_minutes, period) for t in z.columns},
        index=z.index,
    )


def episodes_per_week_v2(residuals_by_week: Mapping | Sequence, scale: HourScale, k: float,
                         window_minutes: float, share: float, min_minutes: float) -> list[int]:
    """Episodes per week in total over the targets, counted with ``metrics.episodes`` on the kept samples."""
    counts = []
    for res in _as_weeks(residuals_by_week):
        if len(res) < 2:
            counts.append(0)
            continue
        mask = alert_mask_v2(scale.z(res), k, window_minutes, share, min_minutes)
        counts.append(len(episodes(mask_alerts(mask))))
    return counts


# ---------------------------------------------------------------------------
# Fast scan
# ---------------------------------------------------------------------------

def window_order_statistic(z: pd.Series, window_minutes: float, need: int) -> np.ndarray:
    """Per sample, the ``need``-th largest finite ``|z|`` in the trailing window ``(t - L, t]``.

    ``-inf`` when the window holds fewer than ``need`` finite values. Then
    ``window_order_statistic(z, L, need) >= k`` equals ``rule.window_alerts(z, k, L, m)``
    for ``need = rule.required_exceedances(L, m, period)``.
    """
    vals = np.abs(z.to_numpy(dtype="float64"))
    vals = np.where(np.isfinite(vals), vals, -np.inf)
    ts = z.index.asi8
    n = vals.size
    if n == 0:
        return np.empty(0)
    lo = np.searchsorted(ts, ts - int(pd.Timedelta(minutes=window_minutes).value), side="right")
    width = int((np.arange(n) - lo).max()) + 1
    if need > width:
        return np.full(n, -np.inf)
    padded = np.concatenate([np.full(width - 1, -np.inf), vals])
    mat = np.lib.stride_tricks.sliding_window_view(padded, width).copy()  # row i: positions i-width+1 .. i
    first = np.arange(n) - width + 1
    too_old = np.arange(width)[None, :] < (lo - first)[:, None]
    mat[too_old] = -np.inf
    return -np.partition(-mat, need - 1, axis=1)[:, need - 1]


def _count_episodes(ts: np.ndarray, kept: np.ndarray, gap_ns: int) -> int:
    t = ts[kept]
    if t.size == 0:
        return 0
    return int(1 + np.count_nonzero(np.diff(t) >= gap_ns))


class _WeekSeries:
    """Order statistics of one set of weeks for one ``(L, m)``: per week a list of (timestamps, stat)."""

    def __init__(self, residuals_by_week: Sequence[pd.DataFrame], scale: HourScale, window_minutes: float,
                 share: float) -> None:
        self.weeks = []
        for res in residuals_by_week:
            if len(res) < 2:
                self.weeks.append([])
                continue
            z = scale.z(res)
            need = required_exceedances(window_minutes, share, sample_minutes(z.index))
            self.weeks.append([(z.index.asi8, window_order_statistic(z[t], window_minutes, need))
                               for t in z.columns])

    def counts(self, k: float, min_minutes: float) -> list[int]:
        gap = int(pd.Timedelta(minutes=EPISODE_GAP_MINUTES).value)
        out = []
        for week in self.weeks:
            total = 0
            for ts, stat in week:
                kept = min_episode_keep(ts, stat >= k, min_minutes)
                total += _count_episodes(ts, kept, gap)
            out.append(total)
        return out


def budget_summary(counts: Sequence[int]) -> dict:
    arr = np.asarray(counts, dtype="float64")
    return {"weeks": int(arr.size), "median": float(np.median(arr)),
            "p90": float(np.percentile(arr, BUDGET_P90_PERCENTILE)), "max": int(arr.max()),
            "sum": int(arr.sum()), "meets_budget": meets_budget(counts)}


def calibrate_k_v2_many(
    clean_oof_by_week: Mapping | Sequence,
    forward_oof_by_week: Mapping | Sequence,
    forward_late_by_week: Mapping | Sequence,
    L: float,
    m: float,
    Ds: Sequence[float],
) -> dict[float, dict]:
    """``calibrate_k_v2`` for several ``D`` at once (the order statistics are shared). Returns D -> result."""
    all_res = _as_weeks(clean_oof_by_week)
    fwd_oof = _as_weeks(forward_oof_by_week)
    late = _as_weeks(forward_late_by_week)
    all_scale = fit_scale(all_res)
    fwd_scale = fit_scale(fwd_oof)
    all_ws = _WeekSeries(all_res, all_scale, L, m)
    late_ws = _WeekSeries(late, fwd_scale, L, m)
    out: dict[float, dict] = {}
    for D in Ds:
        first_all = first_fwd = None
        chosen = None
        for k in K_GRID_V2:
            ok_all = meets_budget(all_ws.counts(k, D))
            ok_fwd = meets_budget(late_ws.counts(k, D))
            if ok_all and first_all is None:
                first_all = k
            if ok_fwd and first_fwd is None:
                first_fwd = k
            if ok_all and ok_fwd:
                chosen = k
                break
        result: dict = {"k": chosen, "eligible": chosen is not None,
                        "first_k_all_weeks": first_all, "first_k_forward": first_fwd}
        if chosen is None:
            result["reason"] = (
                f"no k in {K_START_V2:g}..{K_STOP_V2:g} (step {K_STEP_V2:g}) meets the budget on both checks: "
                f"all weeks first met at {first_all}, forward first met at {first_fwd}"
            )
            at = K_GRID_V2[-1]
        else:
            at = chosen
        # The figures at the returned k (or at the top of the grid), counted with the unchanged
        # rule.alert_mask and metrics.episodes; the scan must agree with them.
        all_counts = episodes_per_week_v2(all_res, all_scale, at, L, m, D)
        late_counts = episodes_per_week_v2(late, fwd_scale, at, L, m, D)
        if all_counts != all_ws.counts(at, D) or late_counts != late_ws.counts(at, D):
            raise AssertionError(f"fast episode count disagrees with metrics.episodes at k={at}, L={L}, m={m}, D={D}")
        result[ALL_WEEKS_CHECK] = {"at_k": at, "episodes_per_week": all_counts, **budget_summary(all_counts)}
        result[FORWARD_CHECK] = {"at_k": at, "episodes_per_week": late_counts, **budget_summary(late_counts)}
        out[D] = result
    return out


def calibrate_k_v2(
    clean_oof_by_week: Mapping | Sequence,
    forward_oof_by_week: Mapping | Sequence,
    forward_late_by_week: Mapping | Sequence,
    L: float,
    m: float,
    D: float,
) -> float | None:
    """Smallest ``k`` of ``K_GRID_V2`` meeting the budget on both clean checks; ``None`` if none does.

    ``clean_oof_by_week``: leave-one-week-out residuals of the 13 calibration
    weeks. ``forward_oof_by_week``: leave-one-week-out residuals inside the
    early weeks (they give the forward scale). ``forward_late_by_week``: the
    late weeks' residuals of the model fitted on the early weeks. One frame per
    week, columns the targets. ``L`` and ``D`` in minutes, ``m`` the window share.
    """
    return calibrate_k_v2_many(clean_oof_by_week, forward_oof_by_week, forward_late_by_week, L, m, [D])[D]["k"]
