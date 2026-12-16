"""Association methods of relation discovery: ``xcorr`` and ``mi`` (ADR-092 §4.1).

Both read ``site.anomalies`` (``mi`` its 15-minute series ``site.coarse``), so the shared
daily cycle is gone before a statistic is taken. Notation (ADR-092 §4): for the sorted pair
(a, b), a lag ℓ > 0 means a at t − ℓ against b at t, so a positive peak lag reads "a leads".

* ``xcorr``: Pearson correlation of the normal scores of a(t − ℓ) and b(t) over the target
  samples of the stratum where both are finite, ℓ = −LAG_MAX … +LAG_MAX in FINE_LAG_STEP
  steps; T = max |r(ℓ)|. Every day-shift surrogate takes the same maximum over every lag, so
  the lag search is inside the null.
* ``mi``: mutual information in bits with MI_BINS quantile bins per variable on the 15-minute
  series, T = max over coarse lags −24 … +24; ``extra.mi_excess`` = MI at its lag minus the
  Gaussian MI −½ log₂(1 − r²) of the normal-score r at the same lag.

The driver's normal scores and bins are taken over its block (the stratum's period and
season), because its lagged values may lie outside the stratum (ADR-092 §3.2); the target's
over the stratum. A whole-day shift inside the block permutes the driver's block values, so
its scores and bins shift with it unchanged.

Research code: nothing under ``src/`` imports it. No LLM, no HTTP client (ADR-092 D9).
"""

from __future__ import annotations

import math
from functools import partial
from itertools import combinations
from typing import Any, Iterable, Optional, Sequence

import numpy as np
from scipy.stats import rankdata

from tests.research.relation_discovery import nulls, params, prep
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Site

METHODS = ("xcorr", "mi")

# Fine lags in 5-minute samples: -72 .. +72 (145 lags, ±6 h).
FINE_LAGS = np.arange(
    -params.LAG_MAX_MINUTES // params.FINE_LAG_STEP_MINUTES,
    params.LAG_MAX_MINUTES // params.FINE_LAG_STEP_MINUTES + 1,
    dtype=np.int64,
)
# Coarse lags in 15-minute samples: -24 .. +24 (49 lags, ±6 h).
COARSE_LAGS = np.arange(
    -params.LAG_MAX_MINUTES // params.COARSE_MINUTES,
    params.LAG_MAX_MINUTES // params.COARSE_MINUTES + 1,
    dtype=np.int64,
)

_FINE_PER_DAY = nulls.samples_per_day(params.EXPECTED_INTERVAL_MINUTES)
_COARSE_PER_DAY = nulls.samples_per_day(params.COARSE_MINUTES)


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #


def _slices(L: int, N: int) -> tuple[slice, slice]:
    """(driver slice, target slice) pairing x[t - L] with y[t]."""
    if L >= 0:
        return slice(0, N - L), slice(L, N)
    return slice(-L, N), slice(0, N + L)


def lagged_r(x: Any, y: Any, lags: Sequence[int]) -> np.ndarray:
    """Pearson r of x[t - L] and y[t] over the t where both are finite, for every L in ``lags``.

    NaN at a lag with fewer than 3 pairs or a constant side.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.shape != y.shape:
        raise ValueError("x and y need the same length")
    N = x.size
    fx = np.isfinite(x)
    fy = np.isfinite(y)
    X = np.where(fx, x, 0.0)
    Y = np.where(fy, y, 0.0)
    X2 = X * X
    Y2 = Y * Y
    fxf = fx.astype(float)
    fyf = fy.astype(float)
    out = np.full(len(lags), np.nan)
    for k, L in enumerate(lags):
        L = int(L)
        if abs(L) >= N:
            continue
        xs, ys = _slices(L, N)
        n = float(fxf[xs] @ fyf[ys])
        if n < 3:
            continue
        sx = float(X[xs] @ fyf[ys])
        sxx = float(X2[xs] @ fyf[ys])
        sy = float(fxf[xs] @ Y[ys])
        syy = float(fxf[xs] @ Y2[ys])
        sxy = float(X[xs] @ Y[ys])
        vx = sxx - sx * sx / n
        vy = syy - sy * sy / n
        if vx <= 1e-12 * n or vy <= 1e-12 * n:
            continue
        out[k] = (sxy - sx * sy / n) / math.sqrt(vx * vy)
    return out


def quantile_codes(values: Any, mask: Any, bins: int = params.MI_BINS) -> np.ndarray:
    """Equal-frequency bin codes 0 .. bins-1 of the finite values where ``mask`` holds; NaN elsewhere.

    Ties share a bin (average ranks).
    """
    x = np.asarray(values, dtype=float)
    sel = np.asarray(mask, dtype=bool) & np.isfinite(x)
    out = np.full(x.shape, np.nan)
    n = int(sel.sum())
    if n:
        ranks = rankdata(x[sel])
        out[sel] = np.clip(np.floor((ranks - 0.5) * bins / n), 0, bins - 1)
    return out


def lagged_mi(x_codes: Any, y_codes: Any, lags: Sequence[int], bins: int = params.MI_BINS) -> np.ndarray:
    """Plug-in mutual information in bits of codes x[t - L] and y[t] for every L in ``lags``."""
    x = np.asarray(x_codes, dtype=float)
    y = np.asarray(y_codes, dtype=float)
    N = x.size
    fx = np.isfinite(x)
    fy = np.isfinite(y)
    xi = np.where(fx, x, 0).astype(np.int64)
    yi = np.where(fy, y, 0).astype(np.int64)
    out = np.full(len(lags), np.nan)
    for k, L in enumerate(lags):
        L = int(L)
        if abs(L) >= N:
            continue
        xs, ys = _slices(L, N)
        ok = fx[xs] & fy[ys]
        n = int(ok.sum())
        if n < 2:
            continue
        joint = np.bincount(xi[xs][ok] * bins + yi[ys][ok], minlength=bins * bins).reshape(bins, bins) / n
        px = joint.sum(axis=1)
        py = joint.sum(axis=0)
        nz = joint > 0
        out[k] = float(np.sum(joint[nz] * np.log2(joint[nz] / np.outer(px, py)[nz])))
    return out


# --------------------------------------------------------------------------- #
# Cells
# --------------------------------------------------------------------------- #


def _base(method: str, a: str, b: str, stratum: str) -> dict[str, Any]:
    if not a < b:
        raise ValueError(f"{method} takes the sorted pair (a < b), got {a!r}, {b!r}")
    return {"method": method, "a": a, "b": b, "directed": False, "period": stratum.split("|")[0], "stratum": stratum}


def _untestable(base: dict[str, Any], reason: str, n: int = 0, **extra: Any) -> Cell:
    return Cell(**base, status=nulls.UNTESTABLE, reason=reason, n=int(n), extra=dict(extra))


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


def _constant(*arrays: np.ndarray) -> bool:
    return any(np.ptp(v) == 0.0 for v in arrays)


def _shifts(block_days: int, n_surrogates: Optional[int]) -> tuple[int, ...]:
    n = params.N_SURROGATES if n_surrogates is None else int(n_surrogates)
    return nulls.surrogate_shifts(block_days, n=n)


def _tested(base: dict[str, Any], T: float, null: list[float], *, sign: Optional[int], lag_minutes: int, n: int,
            extra: dict[str, Any]) -> Cell:
    pv = nulls.p_values(T, null)
    return Cell(
        **base,
        status=nulls.TESTED,
        T=float(T),
        sign=sign,
        lag_minutes=int(lag_minutes),
        n=int(n),
        n_surrogates=pv.n,
        null_mean=pv.null_mean,
        null_sd=pv.null_sd,
        p_emp=pv.p_emp,
        p_tail=pv.p_tail,
        extra=extra,
    )


def xcorr(site: Site, a: str, b: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The lagged rank cross-correlation cell of the sorted pair (a, b) in ``stratum`` (ADR-092 §4.1)."""
    base = _base("xcorr", a, b, stratum)
    early = _precheck(site, base, stratum)
    if early is not None:
        return early
    mask = np.asarray(site.masks[stratum], dtype=bool)
    block = nulls.block_of(site, stratum)
    lo, hi = int(block.positions[0]), int(block.positions[-1]) + 1
    block_mask = np.zeros(mask.size, dtype=bool)
    block_mask[block.positions] = True
    va = site.anomalies[a].to_numpy(dtype=float)
    vb = site.anomalies[b].to_numpy(dtype=float)

    target = mask & np.isfinite(va) & np.isfinite(vb)
    n = int(target.sum())
    if n < params.MIN_STRATUM_SAMPLES:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)
    if _constant(va[target], vb[target]):
        return _untestable(base, nulls.CONSTANT, n)
    shifts = _shifts(block.block_days, n_surrogates)
    if not shifts:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)

    za = prep.normal_scores(va, block_mask)[lo:hi]
    zb = prep.normal_scores(vb, mask)[lo:hi]
    positions = block.positions - lo

    r = lagged_r(za, zb, FINE_LAGS)
    k = int(np.nanargmax(np.abs(r)))
    T = float(abs(r[k]))
    null = [
        float(np.nanmax(np.abs(lagged_r(nulls.shift_in_block(za, positions, d, _FINE_PER_DAY), zb, FINE_LAGS))))
        for d in shifts
    ]
    return _tested(
        base, T, null,
        sign=1 if r[k] > 0 else -1,
        lag_minutes=int(FINE_LAGS[k]) * params.FINE_LAG_STEP_MINUTES,
        n=n,
        extra={"r": float(r[k]), "shifts": list(shifts)},
    )


def mi(site: Site, a: str, b: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The lagged mutual-information cell of the sorted pair (a, b) in ``stratum`` (ADR-092 §4.1)."""
    base = _base("mi", a, b, stratum)
    early = _precheck(site, base, stratum)
    if early is not None:
        return early
    block = nulls.block_of(site, stratum)
    cmask = nulls.coarse_mask(site, site.masks[stratum])
    cpos = nulls.coarse_positions(site, block.positions)
    if cpos.size == 0 or not cmask.any():
        return _untestable(base, nulls.NO_DATA_IN_PERIOD)
    lo, hi = int(cpos[0]), int(cpos[-1]) + 1
    cblock = np.zeros(cmask.size, dtype=bool)
    cblock[cpos] = True
    va = site.coarse[a].to_numpy(dtype=float)
    vb = site.coarse[b].to_numpy(dtype=float)

    target = cmask & np.isfinite(va) & np.isfinite(vb)
    n = int(target.sum())
    if n < params.MIN_STRATUM_COARSE:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)
    if _constant(va[target], vb[target]):
        return _untestable(base, nulls.CONSTANT, n)
    shifts = _shifts(block.block_days, n_surrogates)
    if not shifts:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, n)

    qa = quantile_codes(va, cblock)[lo:hi]
    qb = quantile_codes(vb, cmask)[lo:hi]
    positions = cpos - lo

    values = lagged_mi(qa, qb, COARSE_LAGS)
    k = int(np.nanargmax(values))
    T = float(values[k])
    lag = int(COARSE_LAGS[k])
    za = prep.normal_scores(va, cblock)[lo:hi]
    zb = prep.normal_scores(vb, cmask)[lo:hi]
    r = float(lagged_r(za, zb, [lag])[0])
    gaussian = -0.5 * math.log2(1.0 - r * r) if math.isfinite(r) and abs(r) < 1.0 else float("nan")
    null = [
        float(np.nanmax(lagged_mi(nulls.shift_in_block(qa, positions, d, _COARSE_PER_DAY), qb, COARSE_LAGS)))
        for d in shifts
    ]
    return _tested(
        base, T, null,
        sign=None,
        lag_minutes=lag * params.COARSE_MINUTES,
        n=n,
        extra={"mi_excess": T - gaussian, "r_at_lag": r, "gaussian_mi": gaussian, "shifts": list(shifts)},
    )


_FUNCTIONS = {"xcorr": xcorr, "mi": mi}


def _one(site: Site, n_surrogates: Optional[int], item: tuple[str, str, str, str]) -> Cell:
    method, a, b, stratum = item
    return _FUNCTIONS[method](site, a, b, stratum, n_surrogates=n_surrogates)


def run(
    site: Site,
    pairs: Optional[Iterable[tuple[str, str]]] = None,
    strata: Optional[Iterable[str]] = None,
    methods: Sequence[str] = METHODS,
    jobs: int = 1,
    n_surrogates: Optional[int] = None,
) -> list[Cell]:
    """Every (method, unordered pair, stratum) cell, in that order; FDR is NOT applied here.

    ``pairs`` default: every unordered pair of the site's channel keys (sorted); ``strata``
    default: every stratum id of the site's periods. The runner applies ``apply_fdr`` once over
    every cell of a method and period.
    """
    unknown = [m for m in methods if m not in _FUNCTIONS]
    if unknown:
        raise ValueError(f"unknown association methods: {unknown}")
    keys = sorted(c.key for c in site.channels)
    pair_list = list(combinations(keys, 2)) if pairs is None else [tuple(sorted(p)) for p in pairs]
    strata_list = prep.stratum_ids(site.periods) if strata is None else list(strata)
    items = [(m, a, b, s) for m in methods for (a, b) in pair_list for s in strata_list]
    return nulls.run_cells(partial(_one, site, n_surrogates), jobs, items)
