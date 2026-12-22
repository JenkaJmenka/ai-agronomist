"""Responses to setpoint and actuator steps: ``event_response`` (ADR-092 §4.3, amended §14).

A step of a setpoint or an actuator is the closest thing to an experiment the climate
computer runs by itself: what moves after it, and how much, tells the effect the feedback
hides in the continuous series.

* ``candidate_changes(site, x, period)``: on ``site.levels[x]`` (the 5-minute grid) the change
  over ``EVENT_STEP_MINUTES``, d(t) = x(t) - x(t - 15 min), both samples inside the period.
  Candidates: |d(t)| at or above the ``EVENT_QUANTILE`` quantile of the finite |d| of the
  period and above 0. Their times, in time order.
* ``detect_events(site, x, period)``: scanning the candidates in time order, a candidate is an
  event when it lies at least ``EVENT_MIN_GAP_MINUTES`` after the previous ACCEPTED event, so
  the consecutive candidates of one step (or one ramp) give one event, the first. The event
  time t0 is the time t of that first candidate: for a clean step, the first sample at the
  new level. Direction = sign of d(t0). The events are a subset of the candidates.
* ``control_times(site, x, stratum)``: per event of x in the stratum, the grid times a control
  may take (ADR-092 §14.2 decision 2): in the stratum's mask (so in the same period and season
  stratum), UTC minute of day within ``EVENT_MATCH_MINUTES`` of the event's (circular over
  midnight), and at least ``EVENT_MIN_GAP_MINUTES``, before or after, from EVERY candidate
  change of x in the period, accepted as an event or not. An event with at least one control
  time is MATCHED; one with none is UNMATCHED and enters neither the statistic nor the null
  (§14.2 decision 1).
* ``event_response(site, x, y, stratum)``: only for x with a role in ``CONTROLLER_ROLES`` (else
  untestable ``not_a_controller``). The events of x in the stratum's period whose time lies in
  the stratum's mask; fewer than ``EVENT_MIN_COUNT`` events, or fewer than ``EVENT_MIN_COUNT``
  MATCHED events: untestable ``too_few_events``. For a matched event at t0 and each horizon
  h = 15, 30, ..., 360 min the response is
  (mean of y's anomaly over [t0 + h - 15, t0 + h) - its mean over [t0 - EVENT_PRE_MINUTES, t0))
  / s, s = MAD x 1.4826 of y's 6-hour anomaly changes in the period (no unit). Means skip NaN;
  a window without a finite sample gives NaN, which the mean over events skips. A down event's
  response is multiplied by -1 and pooled with the up events. ``statistic`` = the mean over
  the matched events per h; T = max over h of its absolute value, with its sign and h* as
  ``lag_minutes``; n = the number of matched events.
* The null (ADR-092 §4.3 and §14.2 decision 3, not a day shift): ``draw_controls`` draws
  ``n_surrogates`` sets with ``SURROGATE_SEED``; each set holds ONE control time per matched
  event, uniformly from that event's control times and independently of the other events,
  with the event's direction; the same ``statistic`` and the same maximum over h on each set.
  So T and every null value are means over the same number of times with the same directions.
  A null whose finite values are fewer than two distinct numbers has no spread (``p_values``
  would give p_tail 0.0): untestable ``too_few_events`` with ``extra.detail``
  ``degenerate_null``.
* ``run``: every ordered pair whose driver has a controller role, every stratum, through
  ``nulls.run_cells``. FDR is not applied here.

Research code: nothing under ``src/`` imports it. No LLM, no HTTP client (ADR-092 D9).
"""

from __future__ import annotations

from functools import partial
from typing import Any, Iterable, Optional

import numpy as np
import pandas as pd

from tests.research.relation_discovery import nulls, params, prep
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Site

METHOD = "event_response"
DEGENERATE_NULL = "degenerate_null"

_GRID = params.EXPECTED_INTERVAL_MINUTES
_MAD_TO_SD = 1.4826
_CHANGE_MINUTES = 360  # "6-hour anomaly changes" of ADR-092 §4.3
_MINUTES_PER_DAY = 24 * 60


def _samples(minutes: int) -> int:
    if minutes % _GRID:
        raise ValueError(f"{minutes} min is not a whole number of {_GRID}-min grid steps")
    return int(minutes // _GRID)


STEP_SAMPLES = _samples(params.EVENT_STEP_MINUTES)
GAP_SAMPLES = _samples(params.EVENT_MIN_GAP_MINUTES)
PRE_SAMPLES = _samples(params.EVENT_PRE_MINUTES)
CHANGE_SAMPLES = _samples(_CHANGE_MINUTES)
# Horizons h = 15, 30, ..., 360 min (ADR-092 §4.3).
HORIZONS_MINUTES = tuple(range(params.EVENT_STEP_MINUTES, params.LAG_MAX_MINUTES + 1, params.EVENT_STEP_MINUTES))


# --------------------------------------------------------------------------- #
# Positions
# --------------------------------------------------------------------------- #


def _period_bounds(site: Site, period: str) -> tuple[int, int]:
    """Grid positions [lo, hi) of the period in ``site.levels``."""
    if period not in site.periods:
        raise KeyError(f"unknown period {period!r}")
    start, end = site.periods[period]
    index = site.levels.index
    return int(index.searchsorted(start, side="left")), int(index.searchsorted(end, side="left"))


def _minute_of_day(index: pd.DatetimeIndex, positions: np.ndarray) -> np.ndarray:
    ts = index[np.asarray(positions, dtype=np.int64)].tz_convert("UTC")
    return np.asarray(ts.hour * 60 + ts.minute, dtype=np.int64)


def _circular_minutes(a: np.ndarray, b: Any) -> np.ndarray:
    d = np.abs(np.asarray(a, dtype=np.int64) - np.asarray(b, dtype=np.int64)) % _MINUTES_PER_DAY
    return np.minimum(d, _MINUTES_PER_DAY - d)


# --------------------------------------------------------------------------- #
# Candidates and events
# --------------------------------------------------------------------------- #


def _candidates(site: Site, x: str, period: str) -> tuple[np.ndarray, np.ndarray]:
    """(grid positions of every candidate change of x in the period, in time order; the change series)."""
    lo, hi = _period_bounds(site, period)
    values = site.levels[x].to_numpy(dtype=float)
    change = np.full(values.shape, np.nan)
    start = lo + STEP_SAMPLES
    if hi > start:
        change[start:hi] = values[start:hi] - values[lo:hi - STEP_SAMPLES]
    finite = np.abs(change[np.isfinite(change)])
    if finite.size == 0:
        return np.zeros(0, dtype=np.int64), change
    threshold = float(np.quantile(finite, params.EVENT_QUANTILE))
    with np.errstate(invalid="ignore"):
        size = np.abs(change)
        candidates = np.flatnonzero(np.isfinite(change) & (size >= threshold) & (size > 0.0))
    return candidates.astype(np.int64), change


def _event_positions(site: Site, x: str, period: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(event positions, event directions, every candidate position) of x in the period."""
    candidates, change = _candidates(site, x, period)
    accepted: list[int] = []
    last = None
    for p in candidates:
        if last is None or p - last >= GAP_SAMPLES:
            accepted.append(int(p))
            last = int(p)
    pos = np.asarray(accepted, dtype=np.int64)
    return pos, np.sign(change[pos]).astype(np.int64), candidates


def candidate_changes(site: Site, x: str, period: str) -> list[pd.Timestamp]:
    """The times of every candidate change of x in the period, in time order, before the gap rule."""
    candidates, _ = _candidates(site, x, period)
    return [site.levels.index[p] for p in candidates]


def detect_events(site: Site, x: str, period: str) -> list[tuple[pd.Timestamp, int]]:
    """The events of channel x in the period: (time, direction +1 or -1), in time order (ADR-092 §4.3)."""
    pos, direction, _ = _event_positions(site, x, period)
    return [(site.levels.index[p], int(d)) for p, d in zip(pos, direction)]


# --------------------------------------------------------------------------- #
# Responses
# --------------------------------------------------------------------------- #


def robust_change_sd(site: Site, y: str, period: str) -> float:
    """MAD x 1.4826 of y's 6-hour anomaly changes with both samples in the period (NaN if none)."""
    lo, hi = _period_bounds(site, period)
    a = site.anomalies[y].to_numpy(dtype=float)[lo:hi]
    if a.size <= CHANGE_SAMPLES:
        return float("nan")
    d = a[CHANGE_SAMPLES:] - a[:-CHANGE_SAMPLES]
    d = d[np.isfinite(d)]
    if d.size == 0:
        return float("nan")
    return float(np.median(np.abs(d - np.median(d))) * _MAD_TO_SD)


class _Windows:
    """Window means of one anomaly series by cumulative sums (NaN skipped; no finite sample: NaN)."""

    def __init__(self, values: np.ndarray) -> None:
        v = np.asarray(values, dtype=float)
        ok = np.isfinite(v)
        self.n = v.size
        self.sum = np.concatenate([[0.0], np.cumsum(np.where(ok, v, 0.0))])
        self.count = np.concatenate([[0], np.cumsum(ok.astype(np.int64))])

    def mean(self, start: np.ndarray, stop: np.ndarray) -> np.ndarray:
        """Mean over [start, stop) per element, clipped to the series."""
        s = np.clip(start, 0, self.n)
        e = np.clip(stop, 0, self.n)
        total = self.sum[e] - self.sum[s]
        count = self.count[e] - self.count[s]
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(count > 0, total / np.where(count > 0, count, 1), np.nan)


def responses(windows: _Windows, positions: np.ndarray, directions: np.ndarray, scale: float) -> np.ndarray:
    """Signed, scaled responses: rows = times, columns = ``HORIZONS_MINUTES``."""
    p = np.asarray(positions, dtype=np.int64)
    pre = windows.mean(p - PRE_SAMPLES, p)
    cols = []
    for h in HORIZONS_MINUTES:
        k = _samples(h)
        cols.append(windows.mean(p + k - STEP_SAMPLES, p + k) - pre)
    out = np.column_stack(cols) if cols else np.zeros((p.size, 0))
    return out * np.asarray(directions, dtype=float)[:, None] / scale


def statistic(windows: _Windows, positions: np.ndarray, directions: np.ndarray, scale: float) -> np.ndarray:
    """The statistic per horizon: the mean over the given times of the signed responses (NaN skipped).

    Called once for the observed matched events and once per draw of controls (a test spies on it).
    """
    r = responses(windows, positions, directions, scale)
    finite = np.isfinite(r)
    count = finite.sum(axis=0)
    total = np.where(finite, r, 0.0).sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / np.where(count > 0, count, 1), np.nan)


# --------------------------------------------------------------------------- #
# Matched controls (the null)
# --------------------------------------------------------------------------- #


def eligible_controls(site: Site, stratum: str, event_positions: np.ndarray, candidate_positions: np.ndarray
                      ) -> list[np.ndarray]:
    """Per event: the grid positions a control may take (ADR-092 §4.3, §14.2 decision 2).

    In the stratum's mask (same period, season and light stratum), UTC minute of day within
    ``EVENT_MATCH_MINUTES`` of the event's (circular), and at least ``EVENT_MIN_GAP_MINUTES``
    from every position of ``candidate_positions`` (every candidate change of x in the period).
    """
    mask = np.asarray(site.masks[stratum], dtype=bool).copy()
    for p in np.asarray(candidate_positions, dtype=np.int64):
        mask[max(int(p) - GAP_SAMPLES + 1, 0):int(p) + GAP_SAMPLES] = False
    pool = np.flatnonzero(mask)
    if pool.size == 0:
        return [pool.copy() for _ in event_positions]
    pool_minutes = _minute_of_day(site.levels.index, pool)
    event_minutes = _minute_of_day(site.levels.index, np.asarray(event_positions, dtype=np.int64))
    return [pool[_circular_minutes(pool_minutes, m) <= params.EVENT_MATCH_MINUTES] for m in event_minutes]


def draw_controls(candidates: list[np.ndarray], n_draws: int, seed: int = params.SURROGATE_SEED) -> np.ndarray:
    """``n_draws`` x events array of control positions: one per event per draw, uniform and independent.

    Every array of ``candidates`` must be non-empty (only matched events are drawn).
    """
    rng = np.random.default_rng(seed)
    out = np.empty((int(n_draws), len(candidates)), dtype=np.int64)
    for j, c in enumerate(candidates):
        if c.size == 0:
            raise ValueError("draw_controls needs at least one control time per event")
        out[:, j] = c[rng.integers(0, c.size, size=int(n_draws))]
    return out


def _stratum_events(site: Site, x: str, stratum: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(positions, directions) of x's events in the stratum, and every candidate position of x in its period."""
    if stratum not in site.masks:
        raise KeyError(f"unknown stratum {stratum!r}")
    period = stratum.split("|")[0]
    all_pos, all_dir, cand = _event_positions(site, x, period)
    keep = np.asarray(site.masks[stratum], dtype=bool)[all_pos] if all_pos.size else np.zeros(0, dtype=bool)
    return all_pos[keep], all_dir[keep], cand


def control_times(site: Site, x: str, stratum: str) -> list[tuple[pd.Timestamp, pd.DatetimeIndex]]:
    """Per event of x in the stratum, in time order: (event time, the grid times a control may take).

    An empty index marks an UNMATCHED event (ADR-092 §14.2 decision 1).
    """
    pos, _, cand = _stratum_events(site, x, stratum)
    pools = eligible_controls(site, stratum, pos, cand)
    index = site.levels.index
    return [(index[p], index[c]) for p, c in zip(pos, pools)]


def _distinct_days(index: pd.DatetimeIndex, positions: np.ndarray) -> int:
    return int(pd.Index(index[positions].tz_convert("UTC").normalize()).nunique())


# --------------------------------------------------------------------------- #
# The cell
# --------------------------------------------------------------------------- #


def _role(site: Site, key: str) -> str:
    for c in site.channels:
        if c.key == key:
            return c.role
    raise KeyError(f"unknown channel {key!r}")


def _base(x: str, y: str, stratum: str) -> dict[str, Any]:
    if x == y:
        raise ValueError(f"{METHOD} needs two different channels, got {x!r} twice")
    return {"method": METHOD, "a": x, "b": y, "directed": True, "period": stratum.split("|")[0], "stratum": stratum}


def _untestable(base: dict[str, Any], reason: str, n: int = 0, **extra: Any) -> Cell:
    return Cell(**base, status=nulls.UNTESTABLE, reason=reason, n=int(n), extra=dict(extra))


def event_response(site: Site, x: str, y: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The event-response cell of x -> y in the stratum (ADR-092 §4.3, §14)."""
    base = _base(x, y, stratum)
    _role(site, y)
    if _role(site, x) not in params.CONTROLLER_ROLES:
        return _untestable(base, nulls.NOT_A_CONTROLLER)
    if stratum in site.untestable:
        return _untestable(base, nulls.NO_LIGHT_CHANNEL, detail=site.untestable[stratum])
    period = base["period"]

    pos, direction, cand = _stratum_events(site, x, stratum)
    pools = eligible_controls(site, stratum, pos, cand)
    matched = np.array([c.size > 0 for c in pools], dtype=bool)
    counts: dict[str, Any] = {
        "n_events": int(pos.size),
        "n_matched": int(matched.sum()),
        "n_unmatched": int((~matched).sum()),
    }
    if pos.size < params.EVENT_MIN_COUNT or counts["n_matched"] < params.EVENT_MIN_COUNT:
        return _untestable(base, nulls.TOO_FEW_EVENTS, counts["n_matched"], **counts)

    m_pos, m_dir = pos[matched], direction[matched]
    m_pools = [c for c, ok in zip(pools, matched) if ok]
    days = [_distinct_days(site.levels.index, c) for c in m_pools]
    counts.update({
        "n_up": int((m_dir > 0).sum()),
        "n_down": int((m_dir < 0).sum()),
        "control_days_fewest": int(min(days)),
        "control_days_typical": float(np.median(days)),
    })
    n_matched = counts["n_matched"]

    scale = robust_change_sd(site, y, period)
    if not np.isfinite(scale) or scale <= 0.0:
        return _untestable(base, nulls.CONSTANT, n_matched, **counts)
    windows = _Windows(site.anomalies[y].to_numpy(dtype=float))
    profile = statistic(windows, m_pos, m_dir, scale)
    if not np.isfinite(profile).any():
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n_matched, **counts)

    n = params.N_SURROGATES if n_surrogates is None else int(n_surrogates)
    draws = draw_controls(m_pools, n)
    null = []
    for row in draws:
        stat = statistic(windows, row, m_dir, scale)
        if np.isfinite(stat).any():
            null.append(float(np.nanmax(np.abs(stat))))
    if np.unique(np.asarray(null, dtype=float)).size < 2:
        return _untestable(base, nulls.TOO_FEW_EVENTS, n_matched, detail=DEGENERATE_NULL, **counts)

    k = int(np.nanargmax(np.abs(profile)))
    T = float(abs(profile[k]))
    pv = nulls.p_values(T, null)
    extra = dict(counts)
    extra["response_by_horizon"] = {int(h): float(v) for h, v in zip(HORIZONS_MINUTES, profile)}
    return Cell(
        **base,
        status=nulls.TESTED,
        T=T,
        sign=1 if profile[k] > 0 else -1,
        lag_minutes=int(HORIZONS_MINUTES[k]),
        n=n_matched,
        n_surrogates=pv.n,
        null_mean=pv.null_mean,
        null_sd=pv.null_sd,
        p_emp=pv.p_emp,
        p_tail=pv.p_tail,
        extra=extra,
    )


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


def _one(site: Site, n_surrogates: Optional[int], item: tuple[str, str, str]) -> Cell:
    x, y, stratum = item
    return event_response(site, x, y, stratum, n_surrogates=n_surrogates)


def run(
    site: Site,
    pairs: Optional[Iterable[tuple[str, str]]] = None,
    strata: Optional[Iterable[str]] = None,
    jobs: int = 1,
    n_surrogates: Optional[int] = None,
) -> list[Cell]:
    """Every (ordered pair, stratum) cell whose driver has a controller role; FDR is NOT applied here.

    ``pairs``: unordered pairs; each gives a -> b and b -> a (sorted a < b first), and only the
    directions whose driver has a role in ``CONTROLLER_ROLES`` give a cell. Default: every
    unordered pair of the site's channel keys. ``strata`` default: every stratum id of the
    site's periods. Order: pair, direction, stratum.
    """
    keys = sorted(c.key for c in site.channels)
    roles = {c.key: c.role for c in site.channels}
    if pairs is None:
        pair_list = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:]]
    else:
        pair_list = [tuple(sorted(p)) for p in pairs]
    strata_list = prep.stratum_ids(site.periods) if strata is None else list(strata)
    items = [
        (x, y, s)
        for (a, b) in pair_list
        for (x, y) in ((a, b), (b, a))
        if roles[x] in params.CONTROLLER_ROLES
        for s in strata_list
    ]
    return nulls.run_cells(partial(_one, site, n_surrogates), jobs, items)
