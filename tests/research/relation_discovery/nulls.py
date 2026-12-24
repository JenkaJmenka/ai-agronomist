"""The null and the error rate of relation discovery (ADR-092 §4.5, §5.6).

* ``Cell``: one (method, pair, period, stratum) result, shared by every method.
* ``surrogate_shifts`` and ``shift_in_block``: the day-shift surrogates. The driver is
  shifted circularly by whole days inside its block (the stratum's period and season), so
  every daily rhythm stays and the coupling of the same hours goes.
* ``p_values``: the empirical p and the Gaussian tail p of a statistic against its null.
* ``apply_fdr``: Benjamini-Hochberg per (method, period) over the tested cells.
* ``null_site``: every channel shifted by its own number of whole days inside each period,
  so the pipeline's false-link rate can be read on the real file.
* ``run_cells``: one function over many items, with or without a process pool, in a fixed
  order.

Every fixed value comes from ``params``. Research code: nothing under ``src/`` imports it.
"""

from __future__ import annotations

import dataclasses
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Optional, Sequence

import numpy as np
import pandas as pd
from scipy.stats import norm

from tests.research.relation_discovery import params
from tests.research.relation_discovery.prep import Block, Site

TESTED = "tested"
UNTESTABLE = "untestable"
STATUSES = (TESTED, UNTESTABLE)

TOO_FEW_SAMPLES = "too_few_samples"
CONSTANT = "constant"
NO_LIGHT_CHANNEL = "no_light_channel"
NO_DATA_IN_PERIOD = "no_data_in_period"
NOT_A_CONTROLLER = "not_a_controller"
TOO_FEW_EVENTS = "too_few_events"
REASONS = (TOO_FEW_SAMPLES, CONSTANT, NO_LIGHT_CHANNEL, NO_DATA_IN_PERIOD, NOT_A_CONTROLLER, TOO_FEW_EVENTS)


def _clean_number(value: Any) -> Any:
    """A float for JSON: NaN and infinities become None; numpy scalars become Python ones."""
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return v if math.isfinite(v) else None
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_jsonable(v) for v in value.tolist()]
    return _clean_number(value)


@dataclass(frozen=True)
class Cell:
    """One (method, pair, period, stratum) result (ADR-092 §4, §4.5).

    Undirected methods: ``a < b`` (sorted keys). Directed methods: ``a`` drives, ``b``
    responds. ``q`` is None until ``apply_fdr``; an untestable cell keeps ``q`` None and
    ``significant`` False.
    """

    method: str
    a: str
    b: str
    directed: bool
    period: str
    stratum: str
    status: str
    reason: Optional[str] = None
    T: Optional[float] = None
    sign: Optional[int] = None
    lag_minutes: Optional[int] = None
    n: int = 0
    n_surrogates: int = 0
    null_mean: Optional[float] = None
    null_sd: Optional[float] = None
    p_emp: Optional[float] = None
    p_tail: Optional[float] = None
    q: Optional[float] = None
    significant: bool = False
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"cell status {self.status!r} not in {STATUSES}")
        if self.reason is not None and self.reason not in REASONS:
            raise ValueError(f"cell reason {self.reason!r} not in {REASONS}")
        if (self.status == UNTESTABLE) != (self.reason is not None):
            raise ValueError("an untestable cell needs a reason and a tested cell has none")
        if self.sign not in (None, 1, -1):
            raise ValueError(f"cell sign {self.sign!r} not in (None, 1, -1)")
        if not self.directed and not self.a < self.b:
            raise ValueError(f"undirected cell needs a < b, got {self.a!r}, {self.b!r}")

    def as_json(self) -> dict[str, Any]:
        """Every field as JSON-able data (NaN becomes None)."""
        return {f.name: _jsonable(getattr(self, f.name)) for f in dataclasses.fields(self)}

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Cell":
        """The cell of ``as_json``; raises ``ValueError`` on an unknown or a missing key."""
        names = {f.name for f in dataclasses.fields(cls)}
        unknown = sorted(set(data) - names)
        if unknown:
            raise ValueError(f"unknown cell keys: {unknown}")
        missing = sorted(names - set(data))
        if missing:
            raise ValueError(f"missing cell keys: {missing}")
        return cls(**{k: (dict(v) if k == "extra" else v) for k, v in data.items()})


# --------------------------------------------------------------------------- #
# Surrogates (§4.5)
# --------------------------------------------------------------------------- #


def surrogate_shifts(block_days: int, n: int = params.N_SURROGATES, seed: int = params.SURROGATE_SEED) -> tuple[int, ...]:
    """Distinct signed whole-day shifts d with 1 <= |d| <= block_days // 2 (ADR-092 §4.5).

    ``n`` of them drawn without replacement with ``seed``; all of them, in increasing order,
    when fewer than ``n`` exist. The seed does not depend on the pair, so every pair of a
    block gets the same shifts.
    """
    half = int(block_days) // 2
    candidates = np.array([d for d in range(-half, half + 1) if d != 0], dtype=np.int64)
    if candidates.size <= n:
        return tuple(int(d) for d in candidates)
    rng = np.random.default_rng(seed)
    return tuple(int(d) for d in rng.choice(candidates, size=int(n), replace=False))


def shift_in_block(values: Any, positions: Any, d_days: int, samples_per_day: int) -> np.ndarray:
    """``values`` with the block's samples shifted circularly by ``d_days`` whole days.

    The block is ``positions`` (in time order); the value at the k-th block position moves to
    the (k + d_days * samples_per_day)-th, modulo the block's length. Values outside the block
    are unchanged. Returns a new array.
    """
    out = np.array(values, dtype=float, copy=True)
    pos = np.asarray(positions, dtype=np.int64)
    if pos.size:
        out[pos] = np.roll(out[pos], int(d_days) * int(samples_per_day))
    return out


def samples_per_day(minutes: int) -> int:
    """Grid samples per day at ``minutes`` per sample."""
    return int(24 * 60 // minutes)


# --------------------------------------------------------------------------- #
# p-values (§4.5)
# --------------------------------------------------------------------------- #


class PValues(NamedTuple):
    p_emp: float
    p_tail: float
    null_mean: float
    null_sd: float
    n: int


def p_values(T: float, null: Iterable[float]) -> PValues:
    """p_emp = (1 + #{null >= T}) / (1 + N); p_tail = 1 - Phi((T - mean) / sd), sd with ddof 1.

    Non-finite null values are dropped (N counts the finite ones). With sd 0 (or a single
    surrogate), p_tail is 0.0 when T > mean and 1.0 otherwise.
    """
    arr = np.asarray(list(null), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        raise ValueError("p_values needs at least one finite null value")
    N = int(arr.size)
    p_emp = (1.0 + float(np.sum(arr >= T))) / (1.0 + N)
    mean = float(arr.mean())
    sd = float(arr.std(ddof=1)) if N > 1 else 0.0
    if sd > 0.0:
        p_tail = float(norm.sf((T - mean) / sd))
    else:
        p_tail = 0.0 if T > mean else 1.0
    return PValues(p_emp, p_tail, mean, sd, N)


# --------------------------------------------------------------------------- #
# FDR (§4.5)
# --------------------------------------------------------------------------- #


def bh_qvalues(p: Sequence[float]) -> np.ndarray:
    """Benjamini-Hochberg q-values of ``p`` (in the input order), capped at 1."""
    arr = np.asarray(p, dtype=float)
    m = arr.size
    if m == 0:
        return arr.copy()
    order = np.argsort(arr, kind="stable")
    ranked = arr[order] * m / np.arange(1, m + 1)
    ranked = np.minimum.accumulate(ranked[::-1])[::-1]
    q = np.empty(m)
    q[order] = np.minimum(ranked, 1.0)
    return q


def apply_fdr(cells: Sequence[Cell]) -> list[Cell]:
    """The cells (same order) with BH q-values per (method, period) over the tested cells, by p_tail.

    ``significant`` = q <= ``FDR_Q``. Untestable cells keep q None and significant False.
    """
    out = list(cells)
    groups: dict[tuple[str, str], list[int]] = {}
    for i, c in enumerate(out):
        if c.status == TESTED:
            if c.p_tail is None:
                raise ValueError(f"tested cell without p_tail: {c.method} {c.a} {c.b} {c.stratum}")
            groups.setdefault((c.method, c.period), []).append(i)
        else:
            out[i] = dataclasses.replace(c, q=None, significant=False)
    for idx in groups.values():
        q = bh_qvalues([out[i].p_tail for i in idx])
        for i, qi in zip(idx, q):
            out[i] = dataclasses.replace(out[i], q=float(qi), significant=bool(qi <= params.FDR_Q))
    return out


# --------------------------------------------------------------------------- #
# Coarse helpers (shared by the 15-minute methods)
# --------------------------------------------------------------------------- #


def coarse_positions(site: Site, positions: Any) -> np.ndarray:
    """Positions in ``site.coarse`` of the 15-minute blocks that hold the fine ``positions``."""
    pos = np.asarray(positions, dtype=np.int64)
    if pos.size == 0:
        return np.zeros(0, dtype=np.int64)
    floors = site.levels.index[pos].floor(f"{params.COARSE_MINUTES}min").unique()
    idx = site.coarse.index.get_indexer(floors)
    return np.sort(idx[idx >= 0]).astype(np.int64)


def coarse_mask(site: Site, mask: Any) -> np.ndarray:
    """A fine mask on the coarse index: True where at least ``COARSE_MIN_FINITE`` of a block's samples are in it."""
    m = pd.Series(np.asarray(mask, dtype=float), index=site.levels.index)
    count = m.groupby(site.levels.index.floor(f"{params.COARSE_MINUTES}min")).sum()
    return (count.reindex(site.coarse.index).fillna(0.0) >= params.COARSE_MIN_FINITE).to_numpy(dtype=bool)


# --------------------------------------------------------------------------- #
# The null site (§5.6)
# --------------------------------------------------------------------------- #


def _period_positions(index: pd.DatetimeIndex, start: pd.Timestamp, end: pd.Timestamp) -> np.ndarray:
    return np.flatnonzero(np.asarray((index >= start) & (index < end)))


def _shift_frame(frame: pd.DataFrame, periods: Mapping[str, tuple[pd.Timestamp, pd.Timestamp]],
                 order: Sequence[str]) -> pd.DataFrame:
    if len(frame.index) < 2:
        return frame.copy()
    step = int(round(float(np.median(np.diff(frame.index.asi8))) / 60e9))
    per_day = samples_per_day(step)
    out = frame.copy()
    for start, end in periods.values():
        pos = _period_positions(frame.index, start, end)
        for key in frame.columns:
            days = params.null_site_shift_days(order.index(key))
            out[key] = shift_in_block(out[key].to_numpy(dtype=float), pos, days, per_day)
    return out


def null_site(site: Site) -> Site:
    """A copy of ``site`` with every channel shifted by ``null_site_shift_days(i)`` whole days per period.

    ``i`` is the channel's index in sorted key order. Levels, anomalies and the coarse series
    are shifted, each circularly inside each period; masks, blocks, channels, the light key
    and the dark level are the real site's. ``summary`` gains ``null_site: True``.
    """
    order = sorted(site.levels.columns)
    summary = dict(site.summary)
    summary["null_site"] = True
    summary["null_site_shift_rule"] = params.NULL_SITE_SHIFT_RULE
    return Site(
        levels=_shift_frame(site.levels, site.periods, order),
        anomalies=_shift_frame(site.anomalies, site.periods, order),
        coarse=_shift_frame(site.coarse, site.periods, order),
        channels=site.channels,
        light_key=site.light_key,
        dark_level=site.dark_level,
        masks=site.masks,
        blocks=site.blocks,
        summary=summary,
        periods=dict(site.periods),
        untestable=dict(site.untestable),
    )


# --------------------------------------------------------------------------- #
# Running many cells
# --------------------------------------------------------------------------- #


def run_cells(function: Callable[[Any], Any], jobs: int, items: Sequence[Any]) -> list[Any]:
    """``function`` over every item, in the items' order whatever ``jobs`` is.

    ``jobs > 1`` uses a ``ProcessPoolExecutor``: ``function`` and the items must pickle.
    """
    items = list(items)
    if jobs <= 1 or len(items) <= 1:
        return [function(item) for item in items]
    chunk = max(1, math.ceil(len(items) / (4 * jobs)))
    with ProcessPoolExecutor(max_workers=int(jobs)) as pool:
        return list(pool.map(function, items, chunksize=chunk))


def block_of(site: Site, stratum: str) -> Block:
    """The block (period, season) of a stratum id ``period|season|light``."""
    period, season, _ = stratum.split("|")
    return site.blocks[(period, season)]
