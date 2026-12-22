"""Controller-aware methods of relation discovery: ``partial_all``, ``controller_residual``
and the mediator and suppressor diagnostics (ADR-092 §4.3).

The climate computer moves its actuators WITH the disturbances it cancels, so the marginal
correlation of an actuator and the variable it controls is small or of the wrong sign
(ADR-064: ``vent_cools_air`` read ``wrong_sign``, ``pipe_heats_air`` was rejected). Holding
every other channel fixed separates the actuator's own effect; the residual after the
controller channels shows the disturbance links the control hides.

Both methods read the 15-minute series ``site.coarse`` and work per ORDERED pair x -> y (a
cell has ``directed`` True, ``a`` = x, ``b`` = y). Lags are whole coarse steps: a lag of l
minutes is l / ``COARSE_MINUTES`` steps.

* Normal scores (``prep.normal_scores``): y's over the stratum's target samples; x's and every
  conditioning channel's over the stratum's block (period and season), because their lagged
  values may lie outside the stratum (ADR-092 §3.2), never outside the block.
* ``partial_all``: Z = every channel other than x and y at each lag of
  ``CONDITIONING_LAGS_MINUTES`` before t. Rows are the stratum's target samples t where y(t),
  x(t - l) for every l of ``CONDITIONAL_LAGS_MINUTES`` and every Z column are finite (one row
  set for every lag). A Z channel with any column constant on the rows is left out and named
  in ``extra.dropped``. For each l the partial correlation of x(t - l) and y(t) given Z is the
  correlation of the two least-squares residuals on [1, Z]. T = max over l of |partial r|;
  sign and lag at the maximum. ``extra.marginal_r`` = the normal-score correlation of
  x(t - l*) and y(t) on the same rows.
* ``controller_residual``: C = the channels whose role is in ``CONTROLLER_ROLES``, EXCLUDING x
  and y, at the conditioning lags. y's residual after least squares on [1, C]; for each l
  the correlation of x(t - l) with that residual. T = max |r|; sign and lag at the maximum.
  With C empty the residual is y minus its mean and ``extra.controller_channels`` is 0.
* Surrogates (both methods): x's block scores shifted by whole days inside the block
  (``surrogate_shifts`` of the block); the rows are re-taken for the shifted x and the same
  maximum over l is computed, so the lag search is inside the null.
* ``diagnostics``: no test, no p-value (ADR-092 §4.3 "Diagnostics, not tests").

Every least-squares fit goes through ``residualize`` with the labels (channel, lag minutes) of
its design columns, so a test can see exactly which columns a method conditions on.

Research code: nothing under ``src/`` imports it. No LLM, no HTTP client (ADR-092 D9).
"""

from __future__ import annotations

from functools import partial
from itertools import combinations
from typing import Any, Iterable, Optional, Sequence

import numpy as np

from tests.research.relation_discovery import nulls, params, prep
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Site

METHODS = ("partial_all", "controller_residual")

_COARSE_PER_DAY = nulls.samples_per_day(params.COARSE_MINUTES)


def _steps(minutes: int) -> int:
    if minutes % params.COARSE_MINUTES:
        raise ValueError(f"lag {minutes} min is not a whole number of {params.COARSE_MINUTES}-min steps")
    return int(minutes // params.COARSE_MINUTES)


# The conditioning lags and the driver lags in coarse steps.
CONDITIONING_STEPS = tuple(_steps(m) for m in params.CONDITIONING_LAGS_MINUTES)
CONDITIONAL_STEPS = tuple(_steps(m) for m in params.CONDITIONAL_LAGS_MINUTES)


# --------------------------------------------------------------------------- #
# Linear algebra
# --------------------------------------------------------------------------- #


def residualize(design: np.ndarray, targets: np.ndarray, labels: Sequence[tuple[str, int]],
                rows: np.ndarray) -> np.ndarray:
    """Residuals of every column of ``targets`` after least squares on [1, ``design``].

    ``labels[j]`` = (channel key, lag minutes) of ``design[:, j]``; ``rows`` = the positions in
    ``site.coarse`` of the design's rows. Neither changes the result: they name what the fit
    conditions on (a test spies on this function).
    """
    design = np.asarray(design, dtype=float)
    targets = np.asarray(targets, dtype=float)
    if design.shape[1] != len(labels):
        raise ValueError(f"{design.shape[1]} design columns, {len(labels)} labels")
    if design.shape[0] != targets.shape[0] or design.shape[0] != len(rows):
        raise ValueError("design, targets and rows need the same number of rows")
    A = np.hstack([np.ones((design.shape[0], 1)), design])
    beta = np.linalg.lstsq(A, targets, rcond=None)[0]
    return targets - A @ beta


def column_r(columns: np.ndarray, vector: np.ndarray) -> np.ndarray:
    """Pearson r of every column of ``columns`` with ``vector`` (NaN for a constant side)."""
    c = np.asarray(columns, dtype=float)
    v = np.asarray(vector, dtype=float)
    c = c - c.mean(axis=0)
    v = v - v.mean()
    den = np.sqrt((c * c).sum(axis=0) * float(v @ v))
    num = c.T @ v
    tol = 1e-12 * max(1, v.size)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > tol, num / np.where(den > 0, den, 1.0), np.nan)


def shifted(values: np.ndarray, steps: int) -> np.ndarray:
    """``values`` delayed by ``steps`` (out[t] = values[t - steps]; NaN where t < steps)."""
    v = np.asarray(values, dtype=float)
    k = int(steps)
    if k == 0:
        return v.copy()
    out = np.full(v.shape, np.nan)
    if k < v.size:
        out[k:] = v[:-k]
    return out


def lag_matrix(values: np.ndarray, steps: Sequence[int]) -> np.ndarray:
    """Column j = ``values`` delayed by ``steps[j]``."""
    return np.column_stack([shifted(values, s) for s in steps])


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _base(method: str, x: str, y: str, stratum: str) -> dict[str, Any]:
    if x == y:
        raise ValueError(f"{method} needs two different channels, got {x!r} twice")
    return {"method": method, "a": x, "b": y, "directed": True, "period": stratum.split("|")[0], "stratum": stratum}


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


def _target_mask(site: Site, stratum: str) -> np.ndarray:
    """The stratum's mask on the coarse index, taken at each coarse sample's start."""
    fine = site.levels.index.get_indexer(site.coarse.index)
    mask = np.asarray(site.masks[stratum], dtype=bool)
    out = np.zeros(len(site.coarse.index), dtype=bool)
    ok = fine >= 0
    out[ok] = mask[fine[ok]]
    return out


class _Layout:
    """The coarse slice [lo, hi) of a stratum's block, with its block and target masks."""

    def __init__(self, site: Site, stratum: str) -> None:
        block = nulls.block_of(site, stratum)
        self.block_days = block.block_days
        cpos = nulls.coarse_positions(site, block.positions)
        self.empty = cpos.size == 0
        if self.empty:
            return
        self.lo, self.hi = int(cpos[0]), int(cpos[-1]) + 1
        self.positions = cpos - self.lo
        self.block = np.zeros(self.hi - self.lo, dtype=bool)
        self.block[self.positions] = True
        self.target = _target_mask(site, stratum)[self.lo:self.hi] & self.block
        self._site = site

    def raw(self, key: str) -> np.ndarray:
        return self._site.coarse[key].to_numpy(dtype=float)[self.lo:self.hi]

    def block_scores(self, key: str) -> np.ndarray:
        return prep.normal_scores(self.raw(key), self.block)

    def target_scores(self, key: str) -> np.ndarray:
        return prep.normal_scores(self.raw(key), self.target)

    def design(self, keys: Sequence[str]) -> tuple[np.ndarray, list[tuple[str, int]]]:
        """Every key's block scores at every conditioning lag, and the column labels."""
        cols, labels = [], []
        for key in keys:
            z = self.block_scores(key)
            for steps, minutes in zip(CONDITIONING_STEPS, params.CONDITIONING_LAGS_MINUTES):
                cols.append(shifted(z, steps))
                labels.append((key, int(minutes)))
        n = self.hi - self.lo
        return (np.column_stack(cols) if cols else np.zeros((n, 0))), labels


def _shifts(block_days: int, n_surrogates: Optional[int]) -> tuple[int, ...]:
    n = params.N_SURROGATES if n_surrogates is None else int(n_surrogates)
    return nulls.surrogate_shifts(block_days, n=n)


def _drop_constant(design: np.ndarray, labels: list[tuple[str, int]], rows: np.ndarray
                   ) -> tuple[np.ndarray, list[tuple[str, int]], list[str]]:
    """Leave out every channel with a column constant on ``rows``; returns the kept design, labels, dropped keys."""
    dropped = sorted({k for j, (k, _) in enumerate(labels) if np.ptp(design[rows, j]) == 0.0}) if rows.any() else []
    keep = [j for j, (k, _) in enumerate(labels) if k not in dropped]
    return design[:, keep], [labels[j] for j in keep], dropped


def _tested(base: dict[str, Any], r: np.ndarray, null: list[float], *, n: int, extra: dict[str, Any]) -> Cell:
    k = int(np.nanargmax(np.abs(r)))
    T = float(abs(r[k]))
    pv = nulls.p_values(T, null)
    extra = dict(extra)
    extra["r"] = float(r[k])
    extra["r_by_lag"] = {int(m): float(v) for m, v in zip(params.CONDITIONAL_LAGS_MINUTES, r)}
    return Cell(
        **base,
        status=nulls.TESTED,
        T=T,
        sign=1 if r[k] > 0 else -1,
        lag_minutes=int(params.CONDITIONAL_LAGS_MINUTES[k]),
        n=int(n),
        n_surrogates=pv.n,
        null_mean=pv.null_mean,
        null_sd=pv.null_sd,
        p_emp=pv.p_emp,
        p_tail=pv.p_tail,
        extra=extra,
    )


class _Scan:
    """What both methods share: y's target scores, x's block scores and lags, the design, the rows."""

    def __init__(self, lay: _Layout, x: str, y: str, design_keys: Sequence[str]) -> None:
        self.lay = lay
        self.zy = lay.target_scores(y)
        self.zx = lay.block_scores(x)
        self.vx = lay.raw(x)
        self.vy = lay.raw(y)
        self.design, self.labels = lay.design(design_keys)
        # Rows without x: the target, y finite, every design column finite.
        self.base_rows = lay.target & np.isfinite(self.zy) & np.isfinite(self.design).all(axis=1)
        self.X = lag_matrix(self.zx, CONDITIONAL_STEPS)
        self.rows = self.base_rows & np.isfinite(self.X).all(axis=1)
        self.n = int(self.rows.sum())

    def absolute(self, rows: np.ndarray) -> np.ndarray:
        return np.flatnonzero(rows) + self.lay.lo

    def x_constant(self) -> bool:
        idx = np.flatnonzero(self.rows)
        return any(np.ptp(self.vx[idx - s]) == 0.0 for s in CONDITIONAL_STEPS) or np.ptp(self.vy[idx]) == 0.0

    def surrogate_rows(self, d: int) -> tuple[np.ndarray, np.ndarray]:
        sx = nulls.shift_in_block(self.zx, self.lay.positions, d, _COARSE_PER_DAY)
        SX = lag_matrix(sx, CONDITIONAL_STEPS)
        return SX, self.base_rows & np.isfinite(SX).all(axis=1)


def _prepare(site: Site, base: dict[str, Any], stratum: str, x: str, y: str,
             design_keys: Sequence[str]) -> tuple[Optional[Cell], Optional[_Scan]]:
    early = _precheck(site, base, stratum)
    if early is not None:
        return early, None
    lay = _Layout(site, stratum)
    if lay.empty or not lay.target.any():
        return _untestable(base, nulls.NO_DATA_IN_PERIOD), None
    scan = _Scan(lay, x, y, design_keys)
    if scan.n < params.MIN_STRATUM_COARSE:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, scan.n), None
    if scan.x_constant():
        return _untestable(base, nulls.CONSTANT, scan.n), None
    scan.design, scan.labels, scan.dropped = _drop_constant(scan.design, scan.labels, scan.rows)
    return None, scan


def _min_rows(design: np.ndarray) -> int:
    return design.shape[1] + 3


# --------------------------------------------------------------------------- #
# partial_all (§4.3)
# --------------------------------------------------------------------------- #


def _partial_r(scan: _Scan, X: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """Partial r of every lag column of X with y given the design, on ``rows``."""
    targets = np.column_stack([scan.zy[rows], X[rows]])
    res = residualize(scan.design[rows], targets, scan.labels, scan.absolute(rows))
    return column_r(res[:, 1:], res[:, 0])


def partial_all(site: Site, x: str, y: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The partial-correlation cell of x -> y given every other channel (ADR-092 §4.3)."""
    base = _base("partial_all", x, y, stratum)
    others = sorted(c.key for c in site.channels if c.key not in (x, y))
    early, scan = _prepare(site, base, stratum, x, y, others)
    if early is not None:
        return early
    r = _partial_r(scan, scan.X, scan.rows)
    if not np.isfinite(r).any():
        return _untestable(base, nulls.CONSTANT, scan.n)
    shifts = _shifts(scan.lay.block_days, n_surrogates)
    null = []
    for d in shifts:
        SX, srows = scan.surrogate_rows(d)
        if int(srows.sum()) < _min_rows(scan.design):
            continue
        rs = _partial_r(scan, SX, srows)
        if np.isfinite(rs).any():
            null.append(float(np.nanmax(np.abs(rs))))
    if not null:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, scan.n)
    k = int(np.nanargmax(np.abs(r)))
    marginal = float(column_r(scan.X[scan.rows][:, [k]], scan.zy[scan.rows])[0])
    return _tested(
        base, r, null,
        n=scan.n,
        extra={
            "marginal_r": marginal,
            "dropped": list(scan.dropped),
            "conditioning_channels": len({key for key, _ in scan.labels}),
            "conditioning_columns": len(scan.labels),
            "shifts": list(shifts),
        },
    )


# --------------------------------------------------------------------------- #
# controller_residual (§4.3)
# --------------------------------------------------------------------------- #


def controller_keys(site: Site, x: str, y: str) -> list[str]:
    """The controller channels of the site (role in ``CONTROLLER_ROLES``) other than x and y, sorted."""
    return sorted(c.key for c in site.channels if c.role in params.CONTROLLER_ROLES and c.key not in (x, y))


def _residual_r(scan: _Scan, X: np.ndarray, rows: np.ndarray) -> np.ndarray:
    ry = residualize(scan.design[rows], scan.zy[rows][:, None], scan.labels, scan.absolute(rows))[:, 0]
    return column_r(X[rows], ry)


def controller_residual(site: Site, x: str, y: str, stratum: str, n_surrogates: Optional[int] = None) -> Cell:
    """The cell of x -> (y's residual after the controller channels other than x and y) (ADR-092 §4.3)."""
    base = _base("controller_residual", x, y, stratum)
    keys = controller_keys(site, x, y)
    early, scan = _prepare(site, base, stratum, x, y, keys)
    if early is not None:
        return early
    r = _residual_r(scan, scan.X, scan.rows)
    if not np.isfinite(r).any():
        return _untestable(base, nulls.CONSTANT, scan.n)
    shifts = _shifts(scan.lay.block_days, n_surrogates)
    null = []
    for d in shifts:
        SX, srows = scan.surrogate_rows(d)
        if int(srows.sum()) < _min_rows(scan.design):
            continue
        rs = _residual_r(scan, SX, srows)
        if np.isfinite(rs).any():
            null.append(float(np.nanmax(np.abs(rs))))
    if not null:
        return _untestable(base, nulls.TOO_FEW_SAMPLES, scan.n)
    kept = sorted({key for key, _ in scan.labels})
    return _tested(
        base, r, null,
        n=scan.n,
        extra={
            "controller_channels": len(kept),
            "controller_keys": kept,
            "dropped": list(scan.dropped),
            "shifts": list(shifts),
        },
    )


# --------------------------------------------------------------------------- #
# Diagnostics: mediator and suppressor (§4.3), no p-value
# --------------------------------------------------------------------------- #


def _r(a: np.ndarray, b: np.ndarray) -> float:
    return float(column_r(a[:, None], b)[0])


def partial_one(r_xy: float, r_xz: float, r_yz: float) -> float:
    """First-order partial correlation r_xy.z."""
    den = np.sqrt((1.0 - r_xz * r_xz) * (1.0 - r_yz * r_yz))
    return float((r_xy - r_xz * r_yz) / den) if den > 0 else float("nan")


def diagnostics(site: Site, a: str, b: str, lag_minutes: int, period: str) -> dict[str, Any]:
    """Mediator and suppressor of the pair (a, b) at its lag, in the period's primary stratum.

    ``lag_minutes`` >= 0: a leads b (a is the driver); < 0: b leads a. The lag is rounded to
    whole coarse steps. For every third channel z at its own best lag to the response (the lag
    of ``CONDITIONAL_LAGS_MINUTES`` with the largest |r| of z(t - lz) and the response), the
    partial correlation of driver(t - l) and response(t) given z alone, against the pair's r
    on the same rows. ``mediator`` = the z with the largest drop of |r| and the share of |r|
    it removes; ``suppressor`` = the z with the largest rise and the rise; each None when no z
    lowers or raises |r|. No p-value: a diagnostic, not a test.
    """
    if a == b:
        raise ValueError(f"diagnostics needs two different channels, got {a!r} twice")
    stratum = prep.stratum_id(period, "all", "all")
    driver, response = (a, b) if lag_minutes >= 0 else (b, a)
    steps = int(round(abs(lag_minutes) / params.COARSE_MINUTES))
    out: dict[str, Any] = {
        "driver": driver, "response": response, "stratum": stratum,
        "lag_minutes": steps * params.COARSE_MINUTES,
        "status": nulls.TESTED, "reason": None,
        "r": None, "n": 0, "per_channel": {}, "mediator": None, "suppressor": None,
    }
    probe = _precheck(site, _base("diagnostics", driver, response, stratum), stratum)
    if probe is not None:
        out.update(status=nulls.UNTESTABLE, reason=probe.reason)
        return out
    lay = _Layout(site, stratum)
    if lay.empty or not lay.target.any():
        out.update(status=nulls.UNTESTABLE, reason=nulls.NO_DATA_IN_PERIOD)
        return out
    zr = lay.target_scores(response)
    dl = shifted(lay.block_scores(driver), steps)
    pair_rows = lay.target & np.isfinite(zr) & np.isfinite(dl)
    out["n"] = int(pair_rows.sum())
    if out["n"] < 3:
        out.update(status=nulls.UNTESTABLE, reason=nulls.TOO_FEW_SAMPLES)
        return out
    r_pair = _r(dl[pair_rows], zr[pair_rows])
    out["r"] = r_pair
    if not np.isfinite(r_pair):
        out.update(status=nulls.UNTESTABLE, reason=nulls.CONSTANT)
        return out

    per: dict[str, dict[str, Any]] = {}
    for z in sorted(c.key for c in site.channels if c.key not in (driver, response)):
        Zl = lag_matrix(lay.block_scores(z), CONDITIONAL_STEPS)
        best_r = np.full(len(CONDITIONAL_STEPS), np.nan)
        for j in range(len(CONDITIONAL_STEPS)):
            rows = pair_rows & np.isfinite(Zl[:, j])
            if rows.sum() >= 3:
                best_r[j] = _r(Zl[rows, j], zr[rows])
        if not np.isfinite(best_r).any():
            continue
        j = int(np.nanargmax(np.abs(best_r)))
        rows = pair_rows & np.isfinite(Zl[:, j])
        zv = Zl[rows, j]
        r_xy = _r(dl[rows], zr[rows])
        pr = partial_one(r_xy, _r(dl[rows], zv), _r(zr[rows], zv))
        if not np.isfinite(pr):
            continue
        per[z] = {
            "lag_minutes": int(params.CONDITIONAL_LAGS_MINUTES[j]),
            "r": r_xy,
            "partial_r": pr,
            "change": abs(pr) - abs(r_xy),
            "n": int(rows.sum()),
        }
    out["per_channel"] = per
    lowering = {z: v for z, v in per.items() if v["change"] < 0}
    raising = {z: v for z, v in per.items() if v["change"] > 0}
    if lowering:
        z = min(lowering, key=lambda k: (lowering[k]["change"], k))
        v = lowering[z]
        out["mediator"] = {"channel": z, "lag_minutes": v["lag_minutes"], "r": v["r"], "partial_r": v["partial_r"],
                           "share_removed": -v["change"] / abs(v["r"])}
    if raising:
        z = max(raising, key=lambda k: (raising[k]["change"], k))
        v = raising[z]
        out["suppressor"] = {"channel": z, "lag_minutes": v["lag_minutes"], "r": v["r"], "partial_r": v["partial_r"],
                             "rise": v["change"]}
    return out


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #


_FUNCTIONS = {"partial_all": partial_all, "controller_residual": controller_residual}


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
        raise ValueError(f"unknown conditional methods: {unknown}")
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
