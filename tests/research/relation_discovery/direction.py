"""Direction methods of relation discovery: ``granger`` and ``te`` (ADR-092 §4.2).

Both read the 15-minute series ``site.coarse`` (the 15-minute means of the anomalies) and
work per ORDERED pair x -> y: a cell has ``directed`` True, ``a`` = x (the driver) and
``b`` = y (the response). ``run`` tests both directions of every unordered pair, so a
feedback loop of the climate computer can read as both ways.

* ``granger``: target rows are the coarse samples t of the stratum (the stratum's mask taken
  at the coarse sample's start) where y_t, y_{t-1..t-p} and x_{t-1..t-p} are finite. The
  restricted model regresses y_t on a constant and y_{t-1..t-p}; the full model adds
  x_{t-1..t-p}. Lag 0 of x is never used: it would read a same-block association as
  direction. p is the order of ``GRANGER_ORDERS`` with the smallest BIC of the full model on
  its rows. Both models are ordinary least squares (``numpy.linalg.lstsq``) on the normal
  scores of the series. T = ln(RSS_restricted / RSS_full). ``extra.f_p`` is the F test's
  p-value, written and never used for a decision (it assumes independent residuals).
* ``te``: transfer entropy with ``TE_BINS`` quantile bins per variable, the bin edges taken
  from the variable's values within the stratum. T = max over l = 1 .. 24 coarse steps of
  I(y_t ; x_{t-l} | y_{t-1}) in bits, a plug-in estimate from the joint histogram.

Lagged values may lie outside the stratum (ADR-092 §3.2), not outside its block (the
stratum's period and season): the normal scores and bin codes are defined on the block's
coarse samples and are NaN elsewhere. Every day-shift surrogate shifts x's scores or codes
inside the block (``surrogate_shifts`` of the block) and takes the same statistic: Granger
with the chosen p, TE with the same maximum over l.

Research code: nothing under ``src/`` imports it. No LLM, no HTTP client (ADR-092 D9).
"""

from __future__ import annotations

import math
from functools import partial
from itertools import combinations
from typing import Any, Iterable, Optional, Sequence

import numpy as np
from scipy.stats import f as f_dist

from tests.research.relation_discovery import nulls, params, prep
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Site

METHODS = ("granger", "te")

# TE lags in coarse steps: 1 .. 24 (15 min .. 6 h).
TE_LAGS = np.arange(1, params.LAG_MAX_MINUTES // params.COARSE_MINUTES + 1, dtype=np.int64)

_COARSE_PER_DAY = nulls.samples_per_day(params.COARSE_MINUTES)


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _base(method: str, x: str, y: str, stratum: str) -> dict[str, Any]:
    if x == y:
        raise ValueError(f"{method} needs two different channels, got {x!r} twice")
    return {"method": method, "a": x, "b": y, "directed": True, "period": stratum.split("|")[0], "stratum": stratum}


def _untestable(base: dict[str, Any], reason: str, n: int = 0, **extra: Any) -> Cell:
    return Cell(**base, status=nulls.UNTESTABLE, reason=reason, n=int(n), extra=dict(extra))


def target_mask(site: Site, stratum: str) -> np.ndarray:
    """The stratum's mask on the coarse index, taken at each coarse sample's start (its first fine sample)."""
    fine = site.levels.index.get_indexer(site.coarse.index)
    mask = np.asarray(site.masks[stratum], dtype=bool)
    out = np.zeros(len(site.coarse.index), dtype=bool)
    ok = fine >= 0
    out[ok] = mask[fine[ok]]
    return out


class _Layout:
    """The coarse slice [lo, hi) of a stratum's block, its target mask and block mask on that slice."""

    def __init__(self, site: Site, stratum: str) -> None:
        block = nulls.block_of(site, stratum)
        self.block_days = block.block_days
        cpos = nulls.coarse_positions(site, block.positions)
        self.empty = cpos.size == 0
        if self.empty:
            return
        self.lo, self.hi = int(cpos[0]), int(cpos[-1]) + 1
        self.positions = cpos - self.lo
        size = self.hi - self.lo
        self.block = np.zeros(size, dtype=bool)
        self.block[self.positions] = True
        self.target = target_mask(site, stratum)[self.lo:self.hi] & self.block

    def series(self, site: Site, key: str) -> np.ndarray:
        return site.coarse[key].to_numpy(dtype=float)[self.lo:self.hi]


def _precheck(site: Site, base: dict[str, Any], stratum: str) -> Optional[Cell]:
    """An untestable cell when the stratum itself cannot be tested, else None."""
    if stratum in site.untestable:
        return _untestable(base, nulls.NO_LIGHT_CHANNEL, detail=site.untestable[stratum])
    if stratum not in site.masks:
        raise KeyError(f"unknown stratum {stratum!r}")
    block = nulls.block_of(site, stratum)
    if not site.masks[stratum].any() or block.positions.size == 0:
        return _untestable(base, nulls.NO_DATA_IN_PERIOD)
    return None


def _shifts(block_days: int, n_surrogates: Optional[int]) -> tuple[int, ...]:
    n = params.N_SURROGATES if n_surrogates is None else int(n_surrogates)
    return nulls.surrogate_shifts(block_days, n=n)


def lagged(values: np.ndarray, lags: int) -> np.ndarray:
    """Columns j = 0 .. lags-1 hold ``values`` delayed by j + 1 steps (NaN where t - j - 1 < 0)."""
    v = np.asarray(values, dtype=float)
    out = np.full((v.size, int(lags)), np.nan)
    for j in range(int(lags)):
        k = j + 1
        if k < v.size:
            out[k:, j] = v[:-k]
    return out


def _tested(base: dict[str, Any], T: float, null: list[float], *, lag_minutes: int, n: int,
            extra: dict[str, Any]) -> Cell:
    pv = nulls.p_values(T, null)
    return Cell(
        **base,
        status=nulls.TESTED,
        T=float(T),
        sign=None,
        lag_minutes=int(lag_minutes),
        n=int(n),
        n_surrogates=pv.n,
        null_mean=pv.null_mean,
        null_sd=pv.null_sd,
        p_emp=pv.p_emp,
        p_tail=pv.p_tail,
        extra=extra,
    )


# --------------------------------------------------------------------------- #
# Granger (§4.2)
# --------------------------------------------------------------------------- #


def granger_rows(target: np.ndarray, zy: np.ndarray, ylag: np.ndarray, xlag: np.ndarray, p: int) -> np.ndarray:
    """Target rows of order p: in the target mask, y_t and the first p lags of y and of x finite."""
    return (
        np.asarray(target, dtype=bool)
        & np.isfinite(zy)
        & np.isfinite(ylag[:, :p]).all(axis=1)
        & np.isfinite(xlag[:, :p]).all(axis=1)
    )


def _rss(design: np.ndarray, response: np.ndarray) -> float:
    beta = np.linalg.lstsq(design, response, rcond=None)[0]
    resid = response - design @ beta
    return float(resid @ resid)


def granger_fit(zy: np.ndarray, ylag: np.ndarray, xlag: np.ndarray, rows: np.ndarray, p: int) -> tuple[float, float]:
    """(RSS restricted, RSS full) of order p on ``rows``: y_t on [1, y_{t-1..t-p}] and on [1, y_{t-1..t-p}, x_{t-1..t-p}]."""
    response = zy[rows]
    ones = np.ones((response.size, 1))
    restricted = np.hstack([ones, ylag[rows, :p]])
    full = np.hstack([restricted, xlag[rows, :p]])
    return _rss(restricted, response), _rss(full, response)


def bic(rss: float, n: int, k: int) -> float:
    """BIC of a Gaussian linear model: n ln(RSS / n) + k ln(n)."""
    return n * math.log(rss / n) + k * math.log(n)


def _log_ratio(rss_r: float, rss_f: float) -> float:
    tiny = np.finfo(float).tiny
    return math.log(max(rss_r, tiny) / max(rss_f, tiny))


def granger(site: Site, x: str, y: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The Granger cell of the ordered pair x -> y in ``stratum`` (ADR-092 §4.2)."""
    base = _base("granger", x, y, stratum)
    early = _precheck(site, base, stratum)
    if early is not None:
        return early
    lay = _Layout(site, stratum)
    if lay.empty or not lay.target.any():
        return _untestable(base, nulls.NO_DATA_IN_PERIOD)
    vx, vy = lay.series(site, x), lay.series(site, y)
    zx = prep.normal_scores(vx, lay.block)
    zy = prep.normal_scores(vy, lay.block)
    pmax = max(params.GRANGER_ORDERS)
    ylag = lagged(zy, pmax)
    xlag = lagged(zx, pmax)

    rows_by_p = {p: granger_rows(lay.target, zy, ylag, xlag, p) for p in params.GRANGER_ORDERS}
    counts = {p: int(r.sum()) for p, r in rows_by_p.items()}
    eligible = [p for p in params.GRANGER_ORDERS if counts[p] >= params.MIN_STRATUM_COARSE]
    if not eligible:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, max(counts.values()))
    widest = rows_by_p[eligible[0]]
    if np.ptp(vy[widest]) == 0.0 or np.ptp(vx[widest]) == 0.0:
        return _untestable(base, nulls.CONSTANT, counts[eligible[0]])
    shifts = _shifts(lay.block_days, n_surrogates)
    if not shifts:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, counts[eligible[0]])

    fits = {}
    bics = {}
    for p in eligible:
        rss_r, rss_f = granger_fit(zy, ylag, xlag, rows_by_p[p], p)
        fits[p] = (rss_r, rss_f)
        bics[p] = bic(max(rss_f, np.finfo(float).tiny), counts[p], 1 + 2 * p)
    p = min(eligible, key=lambda q: (bics[q], q))
    rss_r, rss_f = fits[p]
    n = counts[p]
    T = _log_ratio(rss_r, rss_f)
    df2 = n - (1 + 2 * p)
    if df2 > 0 and rss_f > 0:
        F = ((rss_r - rss_f) / p) / (rss_f / df2)
        f_p = float(f_dist.sf(F, p, df2))
    else:
        f_p = float("nan")

    null = []
    for d in shifts:
        sx = nulls.shift_in_block(zx, lay.positions, d, _COARSE_PER_DAY)
        sxlag = lagged(sx, p)
        rows = granger_rows(lay.target, zy, ylag, sxlag, p)
        if int(rows.sum()) <= 1 + 2 * p:
            continue
        null.append(_log_ratio(*granger_fit(zy, ylag, sxlag, rows, p)))
    if not null:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)
    return _tested(
        base, T, null,
        lag_minutes=p * params.COARSE_MINUTES,
        n=n,
        extra={"granger_order": int(p), "f_p": f_p, "shifts": list(shifts)},
    )


# --------------------------------------------------------------------------- #
# Transfer entropy (§4.2)
# --------------------------------------------------------------------------- #


def stratum_codes(values: np.ndarray, stratum: np.ndarray, domain: np.ndarray, bins: int = params.TE_BINS) -> np.ndarray:
    """Quantile bin codes 0 .. bins-1 of every finite value in ``domain``, by its rank among the stratum's values.

    A value's rank is its average rank among the finite values where ``stratum`` holds (ties
    share it; a value absent from the stratum ranks between its neighbours), and its code is
    floor((rank - 0.5) * bins / n), clipped. On the stratum's own values this is the
    equal-frequency coding of ``association.quantile_codes``. NaN outside ``domain``.
    """
    v = np.asarray(values, dtype=float)
    ref = np.sort(v[np.asarray(stratum, dtype=bool) & np.isfinite(v)])
    out = np.full(v.shape, np.nan)
    sel = np.asarray(domain, dtype=bool) & np.isfinite(v)
    n = ref.size
    if n == 0 or not sel.any():
        return out
    less = np.searchsorted(ref, v[sel], side="left").astype(float)
    leq = np.searchsorted(ref, v[sel], side="right").astype(float)
    rank = np.where(leq > less, less + (leq - less + 1.0) / 2.0, less + 0.5)
    out[sel] = np.clip(np.floor((rank - 0.5) * bins / n), 0, bins - 1)
    return out


def conditional_mi(a: np.ndarray, b: np.ndarray, c: np.ndarray, bins: int = params.TE_BINS) -> float:
    """Plug-in I(a ; b | c) in bits of integer codes 0 .. bins-1 (equal-length arrays)."""
    a = np.asarray(a, dtype=np.int64)
    b = np.asarray(b, dtype=np.int64)
    c = np.asarray(c, dtype=np.int64)
    n = a.size
    if n == 0:
        return float("nan")
    joint = np.bincount((a * bins + b) * bins + c, minlength=bins ** 3).reshape(bins, bins, bins) / n
    p_ac = joint.sum(axis=1)  # (a, c)
    p_bc = joint.sum(axis=0)  # (b, c)
    p_c = joint.sum(axis=(0, 1))  # (c,)
    ia, ib, ic = np.nonzero(joint)
    pj = joint[ia, ib, ic]
    return float(np.sum(pj * np.log2(pj * p_c[ic] / (p_ac[ia, ic] * p_bc[ib, ic]))))


def te_rows(target: np.ndarray, cy: np.ndarray, cx: np.ndarray, lag: int) -> np.ndarray:
    """Target rows of lag l: in the target mask with y_t, y_{t-1} and x_{t-l} coded."""
    N = cy.size
    ok = np.asarray(target, dtype=bool) & np.isfinite(cy)
    prev = np.zeros(N, dtype=bool)
    prev[1:] = np.isfinite(cy[:-1])
    xl = np.zeros(N, dtype=bool)
    if lag < N:
        xl[lag:] = np.isfinite(cx[:-lag])
    return ok & prev & xl


def te_by_lag(target: np.ndarray, cy: np.ndarray, cx: np.ndarray,
              lags: Sequence[int] = TE_LAGS) -> tuple[np.ndarray, np.ndarray]:
    """(TE in bits, rows) per lag: I(y_t ; x_{t-l} | y_{t-1}); NaN where rows < MIN_STRATUM_COARSE."""
    N = cy.size
    y_prev = np.full(N, np.nan)
    y_prev[1:] = cy[:-1]
    values = np.full(len(lags), np.nan)
    counts = np.zeros(len(lags), dtype=np.int64)
    for k, lag in enumerate(lags):
        lag = int(lag)
        rows = te_rows(target, cy, cx, lag)
        counts[k] = int(rows.sum())
        if counts[k] < params.MIN_STRATUM_COARSE:
            continue
        x_lag = np.full(N, np.nan)
        x_lag[lag:] = cx[:-lag]
        values[k] = conditional_mi(cy[rows], x_lag[rows], y_prev[rows])
    return values, counts


def te(site: Site, x: str, y: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The transfer-entropy cell of the ordered pair x -> y in ``stratum`` (ADR-092 §4.2)."""
    base = _base("te", x, y, stratum)
    early = _precheck(site, base, stratum)
    if early is not None:
        return early
    lay = _Layout(site, stratum)
    if lay.empty or not lay.target.any():
        return _untestable(base, nulls.NO_DATA_IN_PERIOD)
    vx, vy = lay.series(site, x), lay.series(site, y)
    cy = stratum_codes(vy, lay.target, lay.block)
    cx = stratum_codes(vx, lay.target, lay.block)

    values, counts = te_by_lag(lay.target, cy, cx)
    if not np.isfinite(values).any():
        return _untestable(base, nulls.TOO_FEW_SAMPLES, int(counts.max()))
    k = int(np.nanargmax(values))
    n = int(counts[k])
    rows = te_rows(lay.target, cy, cx, int(TE_LAGS[k]))
    if np.ptp(vy[rows]) == 0.0 or np.ptp(vx[np.flatnonzero(rows) - int(TE_LAGS[k])]) == 0.0:
        return _untestable(base, nulls.CONSTANT, n)
    shifts = _shifts(lay.block_days, n_surrogates)
    if not shifts:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)
    T = float(values[k])
    null = []
    for d in shifts:
        s_values, _ = te_by_lag(lay.target, cy, nulls.shift_in_block(cx, lay.positions, d, _COARSE_PER_DAY))
        if np.isfinite(s_values).any():
            null.append(float(np.nanmax(s_values)))
    if not null:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)
    return _tested(
        base, T, null,
        lag_minutes=int(TE_LAGS[k]) * params.COARSE_MINUTES,
        n=n,
        extra={"te_lag_steps": int(TE_LAGS[k]), "shifts": list(shifts)},
    )


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


_FUNCTIONS = {"granger": granger, "te": te}


def _one(site: Site, n_surrogates: Optional[int], item: tuple[str, str, str, str]) -> Cell:
    method, x, y, stratum = item
    return _FUNCTIONS[method](site, x, y, stratum, n_surrogates=n_surrogates)


def run(
    site: Site,
    pairs: Optional[Iterable[tuple[str, str]]] = None,
    strata: Optional[Iterable[str]] = None,
    methods: Sequence[str] = METHODS,
    jobs: int = 1,
    n_surrogates: Optional[int] = None,
) -> list[Cell]:
    """Every (method, unordered pair, direction, stratum) cell, in that order; FDR is NOT applied here.

    Each unordered pair (a, b), sorted, gives a -> b then b -> a. ``pairs`` default: every
    unordered pair of the site's channel keys; ``strata`` default: every stratum id of the
    site's periods. The runner applies ``apply_fdr`` once over every cell of a method and period.
    """
    unknown = [m for m in methods if m not in _FUNCTIONS]
    if unknown:
        raise ValueError(f"unknown direction methods: {unknown}")
    keys = sorted(c.key for c in site.channels)
    pair_list = list(combinations(keys, 2)) if pairs is None else [tuple(sorted(p)) for p in pairs]
    strata_list = prep.stratum_ids(site.periods) if strata is None else list(strata)
    items = [
        (m, x, y, s)
        for m in methods
        for (a, b) in pair_list
        for (x, y) in ((a, b), (b, a))
        for s in strata_list
    ]
    return nulls.run_cells(partial(_one, site, n_surrogates), jobs, items)
