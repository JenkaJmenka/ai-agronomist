"""Broken relations of a greenhouse's relation graph (ADR-064 §6).

An anomaly here is a broken expected relation: while the driver moved, the
response did not follow as learned. A window in which the driver did not move
is NOT TESTABLE and is never an anomaly; every result says how often that is
the case and why (ADR-029 §10.5: the earlier response test was undefined in
18041 of 19046 windows, and nobody could count it).

For each confirmed, non-identity link (``relation_validation.EdgeResult``):

1. **Link model** (``fit_link``): slope ``b`` of the response anomaly on the
   driver anomaly at lag* (median of the weekly least-squares slopes), and the
   robust spread ``s`` of the residual.
2. **Window** (``window_stats``): the ``RELATION_GRAPH_WINDOW_MINUTES`` that end
   at each sample; ``coverage`` when too few valid pairs, ``driver_still`` when
   the driver did not move enough for the response to move visibly, else
   testable with the gain ratio ``g`` (1: as learned, 0: no response).
3. **Gain scale** (``gain_scale``): median and spread of ``g`` over the
   testable calibration windows, leave-one-week-out; ``z`` = (g - median) /
   spread. A scale needs ``RELATION_GRAPH_MIN_SCALE_HOURS`` of testable
   windows (``min_scale_windows``). A link whose band at ``k`` holds g = 0, or
   that has no scale or no fit, is ``unpowered`` (``power_reason``) and is
   silent: it takes part in no status and in no reason (ADR-064 §17.2, §17.3).
4. **One k for the graph** (``calibrate_k``), from clean weeks only, on two
   checks: all weeks leave-one-week-out, and forward (first half in time fits,
   later half is scored). A k at which no link is powered is not a k: the graph
   is then unusable (``no_powered_link_at_k``, ADR-064 §17.1).
5. **Channel status** and **episode status**: a vote of the channel's links.

A link with condition ``day`` or ``night`` (and an available condition) is
never fitted or scored on all samples: every function that takes masks raises
``ValueError`` when its mask is missing (ADR-064 §17.5).

The shift of the window's median residual is returned beside each window for
information only; it never enters ``z``, ``k`` or any status.

The rule and its levels are FIXED in ADR-064 §6 before any run on real data;
they live in ``src/config.py`` and nothing here tunes them. Nothing in the
product calls this module in stage 1 (ADR-064 §8); no detector is registered.
Pure functions on the anomaly frame of ``relation_validation.anomalies``; no
function can tell injected or faulty data from clean data. A window ending at
``t`` is read as the interval ``(t - window, t]``.
"""

from __future__ import annotations

import dataclasses
import math
import types
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from src.config import (
    RELATION_GRAPH_EXCITATION_MIN,
    RELATION_GRAPH_K_GRID,
    RELATION_GRAPH_MIN_SCALE_HOURS,
    RELATION_GRAPH_MIN_WEEK_HOURS,
    RELATION_GRAPH_MIN_WINDOW_FILL,
    RELATION_GRAPH_WINDOW_MINUTES,
    RESIDUAL_RULE_MAD_TO_SIGMA,
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
)
from src.models.site_detection import relation_catalogue, relation_validation
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.contracts import Episode
from src.models.site_detection.relation_validation import EdgeResult, Weeks

# -- fixed words and shares of ADR-064 §6 (definitions, not tuned values) -------

IDENTITY_KIND: str = "identity"
if IDENTITY_KIND not in relation_catalogue.KINDS:  # pragma: no cover - a catalogue change, caught at import
    raise ImportError(f"relation_catalogue.KINDS has no {IDENTITY_KIND!r}")
ALWAYS: str = "always"

# Link states of a fit.
FITTED: str = "fitted"
IDENTITY_EXCLUDED: str = "identity_excluded"
NOT_FITTED: str = "not_fitted"

# Link states in the summary (ADR-064 §6.5).
CONFIRMED_POWERED: str = "confirmed_powered"
UNPOWERED: str = "unpowered"

# Why a link is unpowered at k, in the order they are checked (ADR-064 §6.5, §17.2).
TOO_FEW_WINDOWS: str = "too_few_windows"
BAND_HOLDS_ZERO: str = "band_holds_zero"
# An unusable graph has no k, so no link is powered (§17.3); a link with a scale reads this (review N1).
GRAPH_HAS_NO_K: str = "graph_has_no_k"
POWER_REASONS: Tuple[str, ...] = (NOT_FITTED, TOO_FEW_WINDOWS, BAND_HOLDS_ZERO, GRAPH_HAS_NO_K)

# Window reasons.
COVERAGE: str = "coverage"
DRIVER_STILL: str = "driver_still"
TESTABLE: str = "testable"
NO_POWERED_LINK: str = "no_powered_link"
WINDOW_REASONS: Tuple[str, ...] = (COVERAGE, DRIVER_STILL, TESTABLE)
# Not-testable reasons of a channel; on a tie the earlier one is reported.
NOT_TESTABLE_REASONS: Tuple[str, ...] = (DRIVER_STILL, COVERAGE, NO_POWERED_LINK)

# Channel and episode statuses.
BROKEN: str = "broken"
HOLDS: str = "holds"
NOT_TESTABLE: str = "not_testable"

# Calibration outcome when no k of the grid meets the budget on both checks.
NO_K_REASON: str = "no_k_meets_budget_on_both_checks"
# Calibration outcome when the k that meets the budget has no powered link (ADR-064 §6.6, §17.1).
NO_POWERED_LINK_AT_K: str = "no_powered_link_at_k"

# The driver's excitation is its 90th minus its 10th percentile in the window (ADR-064 §6.3).
_EXCITATION_UPPER_Q: float = 0.9
_EXCITATION_LOWER_Q: float = 0.1
# A channel is broken when at least this share of its testable links is broken (ADR-064 §6.7).
_BROKEN_SHARE: float = 0.5
# "Shifted" (information only): |shift| above this leave-one-week-out quantile (ADR-064 §6, RG-3 (i)).
_SHIFT_QUANTILE: float = 0.99

# Window codes inside the vectorised paths.
_C_COVERAGE, _C_STILL, _C_TESTABLE = 0, 1, 2


# -- results ---------------------------------------------------------------------


@dataclass(frozen=True)
class Link:
    """One link's model (ADR-064 §6.1). ``b``, ``s`` and ``centre`` are in channel units and never leave as JSON."""

    driver: str
    response: str
    relation_id: Optional[str]
    kind: str
    condition: str
    lag_star_minutes: float
    condition_unavailable: bool
    state: str
    b: Optional[float] = None
    s: Optional[float] = None
    centre: Optional[float] = None
    weeks_counted: int = 0

    @property
    def fitted(self) -> bool:
        return self.state == FITTED


@dataclass(frozen=True)
class GainScale:
    """Leave-one-week-out band of the gain ratio of one link (ADR-064 §6.4, §6.5).

    ``windows``: the testable windows the scale rests on; ``min_windows``: the
    minimum it was built against (``min_scale_windows``). Below the minimum,
    ``median`` and ``spread`` are None (ADR-064 §17.2). ``reason_counts`` is
    stored read-only and left out of the hash, as RG-2 did for its stability;
    a ``mappingproxy`` cannot be deep-copied or pickled, so serialise a graph
    through ``summary_json``, not ``dataclasses.asdict`` (review N4).
    """

    median: Optional[float]
    spread: Optional[float]
    windows: int
    reason_counts: Mapping[str, int] = field(default_factory=dict, hash=False)
    shift_q99: Optional[float] = None
    min_windows: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.reason_counts, types.MappingProxyType):
            object.__setattr__(self, "reason_counts", types.MappingProxyType(dict(self.reason_counts)))

    @property
    def too_few_windows(self) -> bool:
        """True when the scale has no median: fewer testable windows than its minimum (ADR-064 §17.2)."""
        return self.median is None or self.windows < self.min_windows

    def power_ratio(self) -> float:
        """|median| / spread; the link is powered at k when this is above k (-inf: never)."""
        if self.median is None or self.spread is None or not self.spread > 0:
            return -math.inf
        return abs(self.median) / self.spread

    def powered(self, k: float) -> bool:
        """False when the band median +- k x spread contains g = 0 (ADR-064 §6.5)."""
        return self.power_ratio() > k


@dataclass(frozen=True)
class GraphLink:
    link: Link
    scale: Optional[GainScale]

    @property
    def voting(self) -> bool:
        """A confirmed link that is not identity (it may vote when powered)."""
        return self.link.kind != IDENTITY_KIND

    def power_ratio(self) -> float:
        if not self.voting or not self.link.fitted or self.scale is None:
            return -math.inf
        return self.scale.power_ratio()

    def powered(self, k: Optional[float]) -> bool:
        """Powered at k: a voting, fitted link whose gain scale exists and whose band at k excludes g = 0."""
        return k is not None and self.power_ratio() > k


def power_reason(graph_link: GraphLink, k: Optional[float]) -> Optional[str]:
    """Why ``graph_link`` is unpowered at ``k`` (ADR-064 §6.5, §17.2); None when powered or identity.

    The first that applies of ``not_fitted`` (no fit or no scale),
    ``too_few_windows`` (the scale rests on fewer windows than
    ``min_scale_windows``), ``band_holds_zero`` for a scale whose spread is
    zero, ``graph_has_no_k`` when k is None (an unusable graph: no link is
    powered, ADR-064 §17.3, review N1), and ``band_holds_zero`` (the band
    median +- k x spread holds g = 0).
    """
    if not graph_link.voting or graph_link.powered(k):
        return None
    scale = graph_link.scale
    if not graph_link.link.fitted or scale is None:
        return NOT_FITTED
    if scale.too_few_windows:
        return TOO_FEW_WINDOWS
    if scale.spread is None or not scale.spread > 0:
        return BAND_HOLDS_ZERO
    if k is None:
        return GRAPH_HAS_NO_K
    return BAND_HOLDS_ZERO


@dataclass(frozen=True)
class CalibrationResult:
    """The one k of the graph (ADR-064 §6.6, §17.1). Counts are episodes per week, over all channels.

    ``first_k_both_checks``: the smallest k of the grid that meets the budget on
    both checks, whatever is powered (None when none does). ``k`` is that value
    when at least one link is powered at it; else the graph is unusable with
    reason ``no_powered_link_at_k``. ``voting_links``: confirmed links that are
    not identity. ``powered_links``: for every k of the grid, in grid order,
    ``(k, number of voting links powered at k)`` when fitted on all the given
    weeks (the fit ``build_graph`` makes). ``min_scale_windows``: the minimum
    of a gain scale at this frame's cadence.
    """

    k: Optional[float]
    usable: bool
    reason: Optional[str]
    first_k_all_weeks: Optional[float]
    first_k_forward: Optional[float]
    checks: Tuple[Tuple[float, bool, bool], ...]
    all_weeks_counts: Tuple[int, ...]
    forward_counts: Tuple[int, ...]
    calibration_weeks: Tuple[str, ...]
    forward_fit_weeks: Tuple[str, ...]
    forward_score_weeks: Tuple[str, ...]
    first_k_both_checks: Optional[float]
    voting_links: int
    min_scale_windows: int
    powered_links: Tuple[Tuple[float, int], ...]

    def powered_at(self, k: Optional[float]) -> Optional[int]:
        """The number of powered links at grid value ``k`` (None off the grid)."""
        return next((n for kk, n in self.powered_links if k is not None and math.isclose(kk, k)), None)


@dataclass(frozen=True)
class GraphModel:
    links: Tuple[GraphLink, ...]
    k: Optional[float]
    usable: bool
    calibration: CalibrationResult

    def channels(self) -> Tuple[str, ...]:
        keys = set()
        for gl in self.links:
            keys.update((gl.link.driver, gl.link.response))
        return tuple(sorted(keys))


@dataclass(frozen=True)
class GraphScore:
    """Per-window results of a graph on one anomaly frame.

    ``links``: one DataFrame per link (columns ``reason``, ``g``, ``z``,
    ``shift``, ``shifted``, ``broken``, ``powered``); ``status`` and
    ``reason``: one column per channel. Index: the anomaly frame's index. A
    link frame's ``reason`` is the window's testability, not the link's vote:
    only rows of a link whose constant ``powered`` column is True (powered at
    the graph's k; False for every link of an unusable graph) take part in a
    channel status or reason (ADR-064 §17.3, review N2).
    """

    index: pd.DatetimeIndex
    window: pd.Timedelta
    status: pd.DataFrame
    reason: pd.DataFrame
    links: Tuple[Tuple[GraphLink, pd.DataFrame], ...] = ()


# -- helpers ---------------------------------------------------------------------


def _utc(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _window_samples(interval: pd.Timedelta) -> int:
    n = int(round(pd.Timedelta(minutes=RELATION_GRAPH_WINDOW_MINUTES) / interval))
    if n < 1:
        raise ValueError("window is shorter than the sample interval")
    return n


def min_scale_windows(interval: Any) -> int:
    """Fewest testable windows a gain scale rests on at ``interval`` (ADR-064 §6.4, §17.2).

    ``RELATION_GRAPH_MIN_SCALE_HOURS`` divided by the sample interval, rounded
    up: 288 at 5 minutes, 96 at 15 minutes. The same rule in every fold.
    """
    step = pd.Timedelta(interval).value
    if step <= 0:
        raise ValueError("sample interval must be positive")
    need = pd.Timedelta(hours=RELATION_GRAPH_MIN_SCALE_HOURS).value
    return int(-(-need // step))


def _windows(values: np.ndarray, width: int) -> np.ndarray:
    """Row i holds samples i - width + 1 .. i (NaN before the first sample)."""
    padded = np.concatenate([np.full(width - 1, np.nan), values])
    return sliding_window_view(padded, width)


def _row_quantile(sorted_rows: np.ndarray, counts: np.ndarray, q: float) -> np.ndarray:
    """Linear quantile (numpy's default) of each row's first ``counts`` values; rows sorted, NaN last."""
    out = np.full(sorted_rows.shape[0], np.nan)
    ok = counts > 0
    if not ok.any():
        return out
    rows = sorted_rows[ok]
    pos = (counts[ok] - 1) * q
    lo = np.floor(pos).astype(np.int64)
    hi = np.ceil(pos).astype(np.int64)
    vlo = np.take_along_axis(rows, lo[:, None], axis=1)[:, 0]
    vhi = np.take_along_axis(rows, hi[:, None], axis=1)[:, 0]
    out[ok] = vlo + (vhi - vlo) * (pos - lo)
    return out


def _mad_spread(values: np.ndarray) -> Tuple[float, float]:
    centre = float(np.median(values))
    return centre, float(RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(values - centre)))


def _onsets(ns: np.ndarray) -> np.ndarray:
    """Onsets of the runs of sorted timestamps (ns); a gap of the episode gap or more starts a new run."""
    if ns.size == 0:
        return ns
    gap = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES).value
    new = np.concatenate([[True], np.diff(ns) >= gap])
    return ns[new]


def _runs(ns: np.ndarray) -> List[Tuple[int, int, int]]:
    """``(onset, end, samples)`` of each run, with the same gap rule as ``_onsets``."""
    if ns.size == 0:
        return []
    gap = pd.Timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES).value
    starts = np.flatnonzero(np.concatenate([[True], np.diff(ns) >= gap]))
    ends = np.concatenate([starts[1:], [ns.size]])
    return [(int(ns[a]), int(ns[b - 1]), int(b - a)) for a, b in zip(starts, ends)]


def _ordered_weeks(weeks: Weeks) -> List[str]:
    return sorted(weeks, key=lambda key: (_utc(weeks[key][0]), key))


def forward_split(weeks: Weeks) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """Weeks ordered by start: the first ceil(n/2) fit, the later ones are scored (ADR-029 §9A.5)."""
    ordered = _ordered_weeks(weeks)
    n_fit = math.ceil(len(ordered) / 2)
    return tuple(ordered[:n_fit]), tuple(ordered[n_fit:])


class _Grid:
    """The anomaly frame on its regular sample grid (missing samples become NaN rows)."""

    def __init__(self, anom: pd.DataFrame) -> None:
        self.interval = relation_validation.sample_interval(anom.index)
        idx = anom.index.tz_convert("UTC")
        full = pd.date_range(idx[0], idx[-1], freq=self.interval)
        if len(full) == len(idx) and full.equals(idx):
            self.pos = np.arange(len(idx))
            self.frame = anom.set_axis(idx)
        else:
            self.pos = full.get_indexer(idx)
            if (self.pos < 0).any():
                raise ValueError("anomaly frame samples must lie on a regular grid")
            self.frame = anom.set_axis(idx).reindex(full)
        self.index = full
        self.ns = full.asi8
        self.width = _window_samples(self.interval)
        self.original_index = anom.index

    def rows(self, start: Any, end: Any) -> np.ndarray:
        a = int(self.index.searchsorted(_utc(start), side="left"))
        b = int(self.index.searchsorted(_utc(end), side="left"))
        return np.arange(a, b)

    def mask(self, mask: Optional[pd.Series]) -> np.ndarray:
        if mask is None:
            return np.ones(len(self.index), dtype=bool)
        m = mask.copy()
        m.index = m.index.tz_convert("UTC")
        return m.reindex(self.index, fill_value=False).to_numpy(dtype=bool)


def _needs_mask(kind: str, condition: str, condition_unavailable: bool) -> bool:
    """A non-identity link with condition ``day`` or ``night`` whose condition is available (ADR-064 §17.5)."""
    return kind != IDENTITY_KIND and condition != ALWAYS and not condition_unavailable


def _require_mask(kind: str, condition: str, condition_unavailable: bool, mask: Optional[pd.Series]) -> None:
    if mask is None and _needs_mask(kind, condition, condition_unavailable):
        raise ValueError(f"a link with condition {condition!r} needs its mask; it is never fitted on all samples")


def _edge_mask(edge: EdgeResult, masks: Optional[Mapping[str, pd.Series]]) -> Optional[pd.Series]:
    """The condition mask of an edge: None for identity, ``always`` or an unavailable condition.

    ValueError when the edge needs a mask and ``masks`` is None or lacks its
    condition: a ``day`` or ``night`` link is never calibrated or scored on all
    samples silently (ADR-064 §17.5).
    """
    if not _needs_mask(edge.kind, edge.condition, bool(edge.condition_unavailable)):
        return None
    if masks is None or edge.condition not in masks:
        raise ValueError(f"no mask for condition {edge.condition!r} of link {edge.driver!r} -> {edge.response!r}")
    return masks[edge.condition]


def _check_edge(edge: EdgeResult) -> None:
    if edge.status != "confirmed":
        raise ValueError("only confirmed edges are links")
    if edge.lag_star_minutes is None:
        raise ValueError("a confirmed edge has a lag*")


def _confirmed(edges: Sequence[EdgeResult]) -> List[EdgeResult]:
    return [e for e in edges if e.status == "confirmed" and e.lag_star_minutes is not None]


def _identity_link(edge: EdgeResult, state: str) -> Link:
    return Link(
        driver=edge.driver,
        response=edge.response,
        relation_id=edge.relation_id,
        kind=edge.kind,
        condition=edge.condition,
        lag_star_minutes=float(edge.lag_star_minutes),
        condition_unavailable=bool(edge.condition_unavailable),
        state=state,
    )


class _LinkData:
    """One link on one anomaly frame: the lagged pairs, the per-week slopes and the raw window statistics."""

    def __init__(self, grid: _Grid, edge: EdgeResult, mask: Optional[pd.Series], weeks: Optional[Weeks]) -> None:
        self.grid = grid
        self.edge = edge
        steps = int(round(pd.Timedelta(minutes=float(edge.lag_star_minutes)) / grid.interval))
        x = grid.frame[edge.driver].to_numpy(dtype=float)
        if steps >= x.size:
            x = np.full(x.size, np.nan)
        elif steps > 0:
            x = np.concatenate([np.full(steps, np.nan), x[:-steps]])
        y = grid.frame[edge.response].to_numpy(dtype=float)
        valid = np.isfinite(x) & np.isfinite(y) & grid.mask(mask)
        self.valid = valid
        self.xv = np.where(valid, x, np.nan)
        self.yv = np.where(valid, y, np.nan)

        w = grid.width
        xw = _windows(self.xv, w)
        yw = _windows(self.yv, w)
        self.n_valid = np.convolve(valid.astype(np.int64), np.ones(w, dtype=np.int64))[: len(valid)]
        xs = np.sort(xw, axis=1)
        ys = np.sort(yw, axis=1)
        self.drange = _row_quantile(xs, self.n_valid, _EXCITATION_UPPER_Q) - _row_quantile(
            xs, self.n_valid, _EXCITATION_LOWER_Q
        )
        mx = _row_quantile(xs, self.n_valid, 0.5)
        my = _row_quantile(ys, self.n_valid, 0.5)
        dx = xw - mx[:, None]
        dy = yw - my[:, None]
        sxx = np.nansum(dx * dx, axis=1)
        sxy = np.nansum(dx * dy, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            self.wslope = np.where(sxx > 0, sxy / sxx, np.nan)

        self.week_rows: Dict[str, np.ndarray] = {}
        self.week_slope: Dict[str, Optional[float]] = {}
        if weeks is not None:
            self.add_weeks(weeks)
        self._fits: Dict[FrozenSet[str], Optional[Tuple[float, float, float, int]]] = {}

    def add_weeks(self, weeks: Weeks) -> None:
        min_samples = pd.Timedelta(hours=RELATION_GRAPH_MIN_WEEK_HOURS) / self.grid.interval
        for key, (start, end) in weeks.items():
            rows = self.grid.rows(start, end)
            self.week_rows[key] = rows
            keep = self.valid[rows]
            if keep.sum() < min_samples:
                self.week_slope[key] = None
                continue
            x = self.xv[rows][keep]
            y = self.yv[rows][keep]
            dx = x - x.mean()
            sxx = float(np.dot(dx, dx))
            self.week_slope[key] = float(np.dot(dx, y - y.mean()) / sxx) if sxx > 0 else None

    def fit(self, keys: Sequence[str]) -> Optional[Tuple[float, float, float, int]]:
        """``(b, s, centre, weeks_counted)`` on the given weeks; None when no fit exists."""
        subset = frozenset(keys)
        if subset in self._fits:
            return self._fits[subset]
        slopes = [self.week_slope[k] for k in sorted(subset) if self.week_slope.get(k) is not None]
        out: Optional[Tuple[float, float, float, int]] = None
        if slopes:
            b = float(np.median(slopes))
            if b != 0.0 and math.isfinite(b):
                rows = np.concatenate([self.week_rows[k] for k in sorted(subset)])
                keep = self.valid[rows]
                if keep.any():
                    res = self.yv[rows][keep] - b * self.xv[rows][keep]
                    centre, s = _mad_spread(res)
                    if s > 0 and math.isfinite(s):
                        out = (b, s, centre, len(slopes))
        self._fits[subset] = out
        return out

    def codes(self, rows: np.ndarray, b: float, s: float) -> Tuple[np.ndarray, np.ndarray]:
        """Window code (coverage, driver_still, testable) and gain ratio g (NaN unless testable)."""
        n_valid = self.n_valid[rows]
        coverage = n_valid < RELATION_GRAPH_MIN_WINDOW_FILL * self.grid.width
        with np.errstate(invalid="ignore"):
            still = ~coverage & ~(abs(b) * self.drange[rows] >= RELATION_GRAPH_EXCITATION_MIN * s)
        code = np.full(rows.size, _C_TESTABLE, dtype=np.int8)
        code[coverage] = _C_COVERAGE
        code[still] = _C_STILL
        g = np.where(code == _C_TESTABLE, self.wslope[rows] / b, np.nan)
        return code, g


def _window_shift(data: _LinkData, rows: np.ndarray, link: Link) -> np.ndarray:
    """Window median of the residual (y - b x - centre) divided by s; information only (ADR-064 §6)."""
    resid = data.yv - link.b * data.xv - link.centre
    sorted_rows = np.sort(_windows(resid, data.grid.width)[rows], axis=1)
    return _row_quantile(sorted_rows, data.n_valid[rows], 0.5) / link.s


def _link_from_fit(edge: EdgeResult, fit: Optional[Tuple[float, float, float, int]]) -> Link:
    if fit is None:
        return _identity_link(edge, NOT_FITTED)
    b, s, centre, n = fit
    return dataclasses.replace(_identity_link(edge, FITTED), b=b, s=s, centre=centre, weeks_counted=n)


def _scale(data: _LinkData, train: Sequence[str], with_shift: bool) -> GainScale:
    """Leave-one-week-out gain scale over ``train`` (ADR-064 §6.4, §17.2).

    With fewer testable windows than ``min_scale_windows`` of the frame's
    interval, the scale keeps its window count and reason counts and has no
    median and no spread.
    """
    minimum = min_scale_windows(data.grid.interval)
    gains: List[np.ndarray] = []
    shifts: List[np.ndarray] = []
    counts = {reason: 0 for reason in WINDOW_REASONS}
    for v in train:
        fit = data.fit([k for k in train if k != v])
        rows = data.week_rows[v]
        if fit is None:
            continue
        b, s, _, _ = fit
        code, g = data.codes(rows, b, s)
        for c, reason in ((_C_COVERAGE, COVERAGE), (_C_STILL, DRIVER_STILL), (_C_TESTABLE, TESTABLE)):
            counts[reason] += int((code == c).sum())
        gains.append(g[code == _C_TESTABLE])
        if with_shift:
            fold_link = _link_from_fit(data.edge, fit)
            shift = _window_shift(data, rows[code != _C_COVERAGE], fold_link)
            shifts.append(np.abs(shift[np.isfinite(shift)]))
    pooled = np.concatenate(gains) if gains else np.empty(0)
    pooled = pooled[np.isfinite(pooled)]
    if pooled.size < minimum:
        return GainScale(None, None, int(pooled.size), counts, None, minimum)
    median, spread = _mad_spread(pooled)
    q99: Optional[float] = None
    if with_shift and shifts:
        all_shift = np.concatenate(shifts)
        if all_shift.size:
            q99 = float(np.quantile(all_shift, _SHIFT_QUANTILE))
    return GainScale(median, spread if spread > 0 else None, int(pooled.size), counts, q99, minimum)


def _fit_graph_link(data: Optional[_LinkData], edge: EdgeResult, train: Sequence[str], with_shift: bool) -> GraphLink:
    if data is None:
        return GraphLink(_identity_link(edge, IDENTITY_EXCLUDED), None)
    link = _link_from_fit(edge, data.fit(train))
    scale = _scale(data, train, with_shift) if link.fitted else None
    return GraphLink(link, scale)


# -- (a) link model --------------------------------------------------------------


def fit_link(anom: pd.DataFrame, edge: EdgeResult, weeks: Weeks, mask: Optional[pd.Series]) -> Link:
    """The link model of one confirmed edge on the given weeks (ADR-064 §6.1).

    ``b``: median of the weekly least-squares slopes of the response anomaly on
    the driver anomaly at lag* (samples where ``mask`` holds and both are
    finite; a week with less than ``RELATION_GRAPH_MIN_WEEK_HOURS`` of them, or
    a constant driver, does not count). ``s``: MAD x
    ``RESIDUAL_RULE_MAD_TO_SIGMA`` of the residual y - b x over those weeks;
    ``centre``: its median. An ``identity`` edge is never fitted (state
    ``identity_excluded``); a fit without a counting week, with b = 0 or s = 0
    has state ``not_fitted``. ValueError when ``mask`` is None for an edge with
    condition ``day`` or ``night`` that is available (ADR-064 §17.5).
    """
    _check_edge(edge)
    if edge.kind == IDENTITY_KIND:
        return _identity_link(edge, IDENTITY_EXCLUDED)
    _require_mask(edge.kind, edge.condition, bool(edge.condition_unavailable), mask)
    data = _LinkData(_Grid(anom), edge, mask, weeks)
    return _link_from_fit(edge, data.fit(list(weeks)))


# -- (b) windows -----------------------------------------------------------------


def window_stats(anom: pd.DataFrame, link: Link, mask: Optional[pd.Series]) -> pd.DataFrame:
    """Per sample t, the window of ``RELATION_GRAPH_WINDOW_MINUTES`` ending at t (ADR-064 §6.2-§6.4).

    Columns: ``valid`` (pairs that are finite and meet ``mask``), ``reason``
    (``coverage``, ``driver_still`` or ``testable``), ``g`` (gain ratio,
    testable windows only) and ``shift`` (median residual / s, information
    only; NaN for a ``coverage`` window). ValueError for a link without a fit,
    and when ``mask`` is None for a link with condition ``day`` or ``night``
    that is available (ADR-064 §17.5).
    """
    if not link.fitted:
        raise ValueError(f"link has no fit (state {link.state})")
    _require_mask(link.kind, link.condition, link.condition_unavailable, mask)
    grid = _Grid(anom)
    edge = _edge_of(link)
    data = _LinkData(grid, edge, mask, None)
    rows = np.arange(len(grid.index))
    code, g = data.codes(rows, link.b, link.s)
    shift = np.full(rows.size, np.nan)
    keep = code != _C_COVERAGE
    shift[keep] = _window_shift(data, rows[keep], link)
    pos = grid.pos
    return pd.DataFrame(
        {
            "valid": data.n_valid[pos],
            "reason": np.asarray(WINDOW_REASONS, dtype=object)[code[pos]],
            "g": g[pos],
            "shift": shift[pos],
        },
        index=anom.index,
    )


def _edge_of(link: Link) -> EdgeResult:
    """A minimal confirmed EdgeResult carrying the link's identity (for the window computation)."""
    return EdgeResult(
        driver=link.driver,
        response=link.response,
        relation_id=link.relation_id,
        sign="either",
        lag_min_minutes=0,
        lag_max_minutes=0,
        condition=link.condition,
        kind=link.kind,
        source="catalogue",
        status="confirmed",
        reason=None,
        lag_star_minutes=link.lag_star_minutes,
        r=None,
        weeks_counted=link.weeks_counted,
        sign_share=None,
        null_max_abs=None,
        margin_over_null=None,
        condition_unavailable=link.condition_unavailable,
    )


# -- (c) gain scale --------------------------------------------------------------


def gain_scale(anom: pd.DataFrame, edge: EdgeResult, weeks: Weeks, mask: Optional[pd.Series]) -> Optional[GainScale]:
    """Median and spread (MAD x ``RESIDUAL_RULE_MAD_TO_SIGMA``) of g over the testable windows (ADR-064 §6.4).

    Leave-one-week-out: the windows ending in week w are judged with the b and s
    fitted on the other weeks. Also holds the count of windows per reason and the
    99th percentile of |shift| (information only). None for an identity edge.
    With fewer testable windows than ``min_scale_windows`` the scale has no
    median and no spread (ADR-064 §17.2). ValueError when ``mask`` is None for
    an edge with condition ``day`` or ``night`` that is available (§17.5).
    """
    _check_edge(edge)
    if edge.kind == IDENTITY_KIND:
        return None
    _require_mask(edge.kind, edge.condition, bool(edge.condition_unavailable), mask)
    data = _LinkData(_Grid(anom), edge, mask, weeks)
    return _scale(data, list(weeks), with_shift=True)


# -- (f) channel status (vectorised) ---------------------------------------------


def _status_arrays(
    n_test: np.ndarray, n_broken: np.ndarray, reason_counts: Mapping[str, np.ndarray]
) -> Tuple[np.ndarray, np.ndarray]:
    """Channel status and not-testable reason from the votes of its links (ADR-064 §6.7, §17.3).

    ``reason_counts[no_powered_link]`` is nonzero only for a channel without a
    powered link, where the other two counts are zero; otherwise the more
    frequent of ``driver_still`` and ``coverage`` wins, a tie reading
    ``driver_still``.
    """
    broken = _broken_rows(n_test, n_broken)
    holds = (n_test >= 1) & ~broken
    status = np.full(n_test.shape, NOT_TESTABLE, dtype=object)
    status[holds] = HOLDS
    status[broken] = BROKEN
    stacked = np.stack([reason_counts[r] for r in NOT_TESTABLE_REASONS])
    best = np.asarray(NOT_TESTABLE_REASONS, dtype=object)[np.argmax(stacked, axis=0)]
    best[stacked.sum(axis=0) == 0] = NO_POWERED_LINK
    reason = np.where(status == NOT_TESTABLE, best, None)
    return status, reason


def _broken_rows(n_test: np.ndarray, n_broken: np.ndarray) -> np.ndarray:
    """At least one and at least half of the testable links are broken."""
    return (n_broken >= 1) & (n_broken >= _BROKEN_SHARE * n_test)


def combine_votes(votes: Sequence[str]) -> Tuple[str, Optional[str]]:
    """Channel status from its links' votes in one window (ADR-064 §6.7, §17.3).

    A vote is ``broken`` or ``holds`` for a testable, powered, non-identity link,
    else its reason (``driver_still``, ``coverage``, ``no_powered_link``). A
    ``no_powered_link`` vote is ignored unless there is no other vote: an
    unpowered link is silent. Returns ``(status, reason)``; reason is None
    unless ``not_testable``.
    """
    others = [v for v in votes if v != NO_POWERED_LINK]
    n_broken = sum(1 for v in others if v == BROKEN)
    n_test = n_broken + sum(1 for v in others if v == HOLDS)
    counts = {r: np.array([sum(1 for v in others if v == r)]) for r in (DRIVER_STILL, COVERAGE)}
    counts[NO_POWERED_LINK] = np.array([0 if others else len(votes)])
    status, reason = _status_arrays(np.array([n_test]), np.array([n_broken]), counts)
    return str(status[0]), reason[0]


_Voter = Tuple[int, int, np.ndarray, np.ndarray, float]
_Part = Tuple[GraphLink, Optional[np.ndarray], Optional[np.ndarray]]
_Votes = Tuple[np.ndarray, np.ndarray, Dict[str, np.ndarray]]


class _Scored:
    """The links of a graph on a set of rows: window codes, |z| and power ratio of each fitted, scaled link."""

    def __init__(self, links: Sequence[GraphLink], datas: Sequence[Optional[_LinkData]], rows: np.ndarray) -> None:
        self.rows = rows
        self.channels: List[str] = sorted({c for gl in links for c in (gl.link.driver, gl.link.response)})
        pos = {c: i for i, c in enumerate(self.channels)}
        self.voters: List[_Voter] = []
        self.parts: List[_Part] = []
        for gl, data in zip(links, datas):
            if not gl.voting or data is None or not gl.link.fitted or gl.scale is None:
                # Identity, unfitted or without a scale: never powered, so silent (ADR-064 §17.3).
                self.parts.append((gl, None, None))
                continue
            code, g = data.codes(rows, gl.link.b, gl.link.s)
            if gl.scale.spread is not None and gl.scale.median is not None:
                absz = np.abs((g - gl.scale.median) / gl.scale.spread)
            else:
                absz = np.full(rows.size, np.nan)
            self.voters.append((pos[gl.link.driver], pos[gl.link.response], code, absz, gl.power_ratio()))
            self.parts.append((gl, code, g))

    def votes(self, k: Optional[float]) -> _Votes:
        """Per channel and row: testable count, broken count and reason counts at level k (ADR-064 §6.7, §17.3).

        Only links powered at k count (None: nothing is powered). The
        ``no_powered_link`` count is 1 in every row of a channel without a
        powered link and 0 elsewhere: an unpowered link adds nothing.
        """
        shape = (len(self.channels), self.rows.size)
        n_test = np.zeros(shape, dtype=np.int64)
        n_broken = np.zeros(shape, dtype=np.int64)
        reasons = {r: np.zeros(shape, dtype=np.int64) for r in NOT_TESTABLE_REASONS}
        has_powered = np.zeros(len(self.channels), dtype=bool)
        for a, b, code, absz, ratio in self.voters:
            if k is None or not ratio > k:
                continue
            testable = code == _C_TESTABLE
            with np.errstate(invalid="ignore"):
                broken = testable & (absz >= k)
            still = code == _C_STILL
            cov = code == _C_COVERAGE
            for end in {a, b}:
                has_powered[end] = True
                n_test[end] += testable
                n_broken[end] += broken
                reasons[DRIVER_STILL][end] += still
                reasons[COVERAGE][end] += cov
        reasons[NO_POWERED_LINK][~has_powered] = 1
        return n_test, n_broken, reasons

    def broken(self, k: Optional[float]) -> np.ndarray:
        n_test, n_broken, _ = self.votes(k)
        return _broken_rows(n_test, n_broken)


# -- (e) calibration -------------------------------------------------------------


def _prepare(
    grid: _Grid, edges: Sequence[EdgeResult], masks: Optional[Mapping[str, pd.Series]], weeks: Weeks
) -> Tuple[List[EdgeResult], List[Optional[_LinkData]]]:
    """The confirmed edges and their link data; every mask is checked before any is built (ADR-064 §17.5)."""
    confirmed = _confirmed(edges)
    edge_masks = [_edge_mask(edge, masks) for edge in confirmed]
    datas: List[Optional[_LinkData]] = []
    for edge, mask in zip(confirmed, edge_masks):
        if edge.kind == IDENTITY_KIND:
            datas.append(None)
        else:
            datas.append(_LinkData(grid, edge, mask, weeks))
    return confirmed, datas


def _counts_by_k(
    grid: _Grid,
    links: Sequence[GraphLink],
    datas: Sequence[Optional[_LinkData]],
    score_weeks: Sequence[Tuple[Any, Any]],
    ks: Sequence[float],
) -> Dict[float, List[int]]:
    """Episodes per score week (by onset, all channels) for each k; the score weeks are scored as one span."""
    rows = np.concatenate([grid.rows(a, b) for a, b in score_weeks]) if score_weeks else np.empty(0, dtype=np.int64)
    rows = np.unique(rows)
    scored = _Scored(links, datas, rows)
    starts = np.array([_utc(a).value for a, _ in score_weeks], dtype=np.int64)
    ends = np.array([_utc(b).value for _, b in score_weeks], dtype=np.int64)
    ns = grid.ns[rows]
    out: Dict[float, List[int]] = {}
    for k in ks:
        broken = scored.broken(k)
        counts = np.zeros(len(score_weeks), dtype=np.int64)
        for ch in range(broken.shape[0]):
            for onset in _onsets(ns[broken[ch]]):
                counts += (starts <= onset) & (onset < ends)
        out[k] = [int(c) for c in counts]
    return out


def _all_weeks_counts(
    grid: _Grid,
    confirmed: Sequence[EdgeResult],
    datas: Sequence[Optional[_LinkData]],
    weeks: Weeks,
    ks: Sequence[float],
) -> Dict[float, List[int]]:
    keys = _ordered_weeks(weeks)
    per_k: Dict[float, List[int]] = {k: [] for k in ks}
    for w in keys:
        train = [v for v in keys if v != w]
        links = [_fit_graph_link(d, e, train, False) for d, e in zip(datas, confirmed)]
        got = _counts_by_k(grid, links, datas, [weeks[w]], ks)
        for k in ks:
            per_k[k].extend(got[k])
    return per_k


def _forward_counts(
    grid: _Grid,
    confirmed: Sequence[EdgeResult],
    datas: Sequence[Optional[_LinkData]],
    fit_keys: Sequence[str],
    score_keys: Sequence[str],
    weeks: Weeks,
    ks: Sequence[float],
) -> Dict[float, List[int]]:
    links = [_fit_graph_link(d, e, list(fit_keys), False) for d, e in zip(datas, confirmed)]
    return _counts_by_k(grid, links, datas, [weeks[w] for w in score_keys], ks)


def lowo_episode_counts(
    anom: pd.DataFrame, edges: Sequence[EdgeResult], masks: Optional[Mapping[str, pd.Series]], weeks: Weeks, k: float
) -> List[int]:
    """Episodes per week (all channels) when each week is scored by the graph fitted on the other weeks.

    ValueError when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5).
    """
    grid = _Grid(anom)
    confirmed, datas = _prepare(grid, edges, masks, weeks)
    return _all_weeks_counts(grid, confirmed, datas, weeks, [k])[k]


def episode_counts(
    anom: pd.DataFrame,
    edges: Sequence[EdgeResult],
    masks: Optional[Mapping[str, pd.Series]],
    fit_weeks: Weeks,
    score_weeks: Weeks,
    k: float,
) -> List[int]:
    """Episodes per score week (all channels; score weeks in time order) of the graph fitted on ``fit_weeks``.

    ValueError when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5).
    """
    grid = _Grid(anom)
    both = {**dict(fit_weeks), **dict(score_weeks)}
    confirmed, datas = _prepare(grid, edges, masks, both)
    order = _ordered_weeks(score_weeks)
    return _forward_counts(grid, confirmed, datas, list(fit_weeks), order, both, [k])[k]


def _calibrate(
    grid: _Grid,
    confirmed: Sequence[EdgeResult],
    datas: Sequence[Optional[_LinkData]],
    weeks: Weeks,
    full_links: Sequence[GraphLink],
) -> CalibrationResult:
    """``calibrate_k`` on prepared link data; ``full_links``: every link fitted on all ``weeks``."""
    ks = [float(k) for k in RELATION_GRAPH_K_GRID]
    all_counts = _all_weeks_counts(grid, confirmed, datas, weeks, ks)
    fit_keys, score_keys = forward_split(weeks)
    fwd_counts = _forward_counts(grid, confirmed, datas, fit_keys, score_keys, weeks, ks)

    checks: List[Tuple[float, bool, bool]] = []
    first_both: Optional[float] = None
    first_all: Optional[float] = None
    first_fwd: Optional[float] = None
    for k in ks:
        all_ok = meets_budget(budget_stats(all_counts[k]))
        fwd_ok = meets_budget(budget_stats(fwd_counts[k]))
        checks.append((k, all_ok, fwd_ok))
        if all_ok and first_all is None:
            first_all = k
        if fwd_ok and first_fwd is None:
            first_fwd = k
        if first_both is None and all_ok and fwd_ok:
            first_both = k

    voting = [gl for gl in full_links if gl.voting]
    powered_links = tuple((k, sum(1 for gl in voting if gl.powered(k))) for k in ks)
    n_powered = dict(powered_links)
    # A k at which no link is powered is not a k (ADR-064 §6.6, §17.1): nothing could vote.
    chosen = first_both if first_both is not None and n_powered[first_both] > 0 else None
    if chosen is not None:
        reason: Optional[str] = None
    elif first_both is not None:
        reason = NO_POWERED_LINK_AT_K
    else:
        reason = NO_K_REASON
    return CalibrationResult(
        k=chosen,
        usable=chosen is not None,
        reason=reason,
        first_k_all_weeks=first_all,
        first_k_forward=first_fwd,
        checks=tuple(checks),
        all_weeks_counts=tuple(all_counts[chosen]) if chosen is not None else (),
        forward_counts=tuple(fwd_counts[chosen]) if chosen is not None else (),
        calibration_weeks=tuple(_ordered_weeks(weeks)),
        forward_fit_weeks=fit_keys,
        forward_score_weeks=score_keys,
        first_k_both_checks=first_both,
        voting_links=len(voting),
        min_scale_windows=min_scale_windows(grid.interval),
        powered_links=powered_links,
    )


def calibrate_k(
    anom: pd.DataFrame,
    edges: Sequence[EdgeResult],
    masks: Optional[Mapping[str, pd.Series]],
    weeks: Weeks,
) -> CalibrationResult:
    """ONE k for the whole graph, from clean weeks only (ADR-064 §6.6, §17.1).

    ``first_k_both_checks`` = the smallest value of ``RELATION_GRAPH_K_GRID``
    at which the graph's episodes (all channels together, per week by onset)
    meet the budget (``budget.meets_budget``: median <=
    ``SITE_DETECTOR_BUDGET_MEDIAN`` and p90 <= ``SITE_DETECTOR_BUDGET_P90``) on
    BOTH checks: every week scored by the graph fitted on the other weeks; and
    forward, the first ceil(n/2) weeks in time order fit, the later ones are
    scored. k is that value when at least one voting link is powered at it
    (fitted on all the weeks). No such grid value: ``usable`` False with reason
    ``no_k_meets_budget_on_both_checks`` and the first k at which each check
    alone was met (None when never). A value with no powered link (also a graph
    without a voting link): ``usable`` False, k None, reason
    ``no_powered_link_at_k``; the number of powered links cannot rise with k,
    so no larger k helps. ``powered_links`` holds the count for every grid
    value, ``voting_links`` the confirmed non-identity links. ``weeks`` must be
    clean weeks: the function has no other input that could tell it which data
    is faulty. ValueError when a ``day`` or ``night`` link lacks its mask
    (ADR-064 §17.5).
    """
    grid = _Grid(anom)
    confirmed, datas = _prepare(grid, edges, masks, weeks)
    keys = _ordered_weeks(weeks)
    full_links = [_fit_graph_link(d, e, keys, False) for d, e in zip(datas, confirmed)]
    return _calibrate(grid, confirmed, datas, weeks, full_links)


def build_graph(
    anom: pd.DataFrame,
    edges: Sequence[EdgeResult],
    masks: Optional[Mapping[str, pd.Series]],
    weeks: Weeks,
) -> GraphModel:
    """The graph model on clean calibration weeks: every link fitted on all the weeks, and ``calibrate_k``.

    The link data is built once and shared with the calibration (review F4);
    the numbers equal those of ``calibrate_k`` on the same input. ValueError
    when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5).
    """
    grid = _Grid(anom)
    confirmed, datas = _prepare(grid, edges, masks, weeks)
    keys = _ordered_weeks(weeks)
    links = tuple(_fit_graph_link(d, e, keys, True) for d, e in zip(datas, confirmed))
    calibration = _calibrate(grid, confirmed, datas, weeks, links)
    return GraphModel(links=links, k=calibration.k, usable=calibration.usable, calibration=calibration)


# -- (f)-(h) scoring a frame -----------------------------------------------------


def _masks_for_links(
    links: Sequence[GraphLink], masks: Optional[Mapping[str, pd.Series]]
) -> List[Optional[pd.Series]]:
    """The mask of every link; ValueError when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5)."""
    return [_edge_mask(_edge_of(gl.link), masks) for gl in links]


def score_graph(
    anom: pd.DataFrame, graph_model: GraphModel, masks: Optional[Mapping[str, pd.Series]] = None
) -> GraphScore:
    """Every window of every link and every channel status on ``anom`` (ADR-064 §6.7, §6 shift, §17).

    ``masks``: condition -> mask on ``anom``'s index. None is accepted only for
    a graph without an available ``day`` or ``night`` link; otherwise a missing
    mask raises ValueError (ADR-064 §17.5). Only links powered at k vote; an
    unpowered link adds nothing, and a channel reads ``no_powered_link``
    exactly when it has no powered link at k (§17.3). An unusable graph (no k)
    has no powered link: every channel is ``not_testable``
    (``no_powered_link``). Missing samples are scored as NaN rows of the
    frame's regular grid and the results come back on ``anom``'s own index; a
    timestamp off that grid raises ValueError.
    """
    grid = _Grid(anom)
    k = graph_model.k if graph_model.usable else None
    datas: List[Optional[_LinkData]] = []
    for gl, mask in zip(graph_model.links, _masks_for_links(graph_model.links, masks)):
        if gl.link.kind == IDENTITY_KIND:
            datas.append(None)
        else:
            datas.append(_LinkData(grid, _edge_of(gl.link), mask, None))
    rows = np.arange(len(grid.index))
    scored = _Scored(graph_model.links, datas, rows)
    n_test, n_broken, reasons = scored.votes(k)
    status, reason = _status_arrays(n_test, n_broken, reasons)
    pos = grid.pos
    status_df = pd.DataFrame(status[:, pos].T, index=anom.index, columns=scored.channels)
    reason_df = pd.DataFrame(reason[:, pos].T, index=anom.index, columns=scored.channels)

    parts: List[Tuple[GraphLink, pd.DataFrame]] = []
    for (gl, code, g), data in zip(scored.parts, datas):
        frame = _link_frame(gl, code, g, data, rows, k)
        parts.append((gl, frame.iloc[pos].set_axis(anom.index)))
    return GraphScore(
        index=anom.index,
        window=pd.Timedelta(minutes=RELATION_GRAPH_WINDOW_MINUTES),
        status=status_df,
        reason=reason_df,
        links=tuple(parts),
    )


def _link_frame(
    gl: GraphLink,
    code: Optional[np.ndarray],
    g: Optional[np.ndarray],
    data: Optional[_LinkData],
    rows: np.ndarray,
    k: Optional[float],
) -> pd.DataFrame:
    n = rows.size
    if code is None or g is None or data is None:
        reason = np.full(n, IDENTITY_EXCLUDED if gl.link.kind == IDENTITY_KIND else NO_POWERED_LINK, dtype=object)
        nan = np.full(n, np.nan)
        return pd.DataFrame(
            {
                "reason": reason,
                "g": nan,
                "z": nan,
                "shift": nan,
                "shifted": np.zeros(n, bool),
                "broken": np.zeros(n, bool),
                "powered": np.zeros(n, bool),
            }
        )
    reason = np.asarray(WINDOW_REASONS, dtype=object)[code]
    z = (g - gl.scale.median) / gl.scale.spread if gl.scale.spread else np.full(n, np.nan)
    shift = np.full(n, np.nan)
    keep = code != _C_COVERAGE
    shift[keep] = _window_shift(data, rows[keep], gl.link)
    q99 = gl.scale.shift_q99
    powered = gl.powered(k)
    with np.errstate(invalid="ignore"):
        shifted = np.abs(shift) > q99 if q99 is not None else np.zeros(n, bool)
        broken = (code == _C_TESTABLE) & (np.abs(z) >= k) if powered else np.zeros(n, bool)
    return pd.DataFrame(
        {
            "reason": reason,
            "g": g,
            "z": z,
            "shift": shift,
            "shifted": shifted,
            "broken": broken,
            "powered": np.full(n, powered, dtype=bool),
        }
    )


def channel_status(score: GraphScore, channel: str, t: Any) -> Tuple[str, Optional[str]]:
    """``(status, reason)`` of ``channel`` in the window ending at sample ``t`` (ADR-064 §6.7)."""
    ts = _utc(t)
    return score.status.at[ts, channel], score.reason.at[ts, channel]


def graph_alerts(
    anom: pd.DataFrame, graph_model: GraphModel, masks: Optional[Mapping[str, pd.Series]] = None
) -> List[Tuple[str, pd.Timestamp]]:
    """The ``(channel, timestamp)`` pairs whose channel status is ``broken``, by channel then time.

    ValueError when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5).
    """
    return _alerts(score_graph(anom, graph_model, masks))


def _alerts(score: GraphScore) -> List[Tuple[str, pd.Timestamp]]:
    out: List[Tuple[str, pd.Timestamp]] = []
    for channel in score.status.columns:
        hit = score.status[channel].to_numpy() == BROKEN
        out.extend((channel, ts) for ts in score.index[hit])
    return out


def graph_episodes(
    anom: pd.DataFrame, graph_model: GraphModel, masks: Optional[Mapping[str, pd.Series]] = None
) -> List[Episode]:
    """The alerts merged per channel into episodes with ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` (shadow only).

    ValueError when a ``day`` or ``night`` link lacks its mask (ADR-064 §17.5).
    """
    return episodes_of(score_graph(anom, graph_model, masks))


def episodes_of(score: GraphScore) -> List[Episode]:
    out: List[Episode] = []
    for channel in score.status.columns:
        hit = score.status[channel].to_numpy() == BROKEN
        ns = score.index[hit].tz_convert("UTC").asi8
        for onset, end, samples in _runs(ns):
            out.append(
                Episode(
                    channel=channel,
                    channels=(channel,),
                    onset=pd.Timestamp(onset, tz="UTC"),
                    detected=pd.Timestamp(onset, tz="UTC"),
                    end=pd.Timestamp(end, tz="UTC"),
                    ongoing=False,
                    evidence={"detector": "relation_breaks", "broken_windows": samples},
                    shadow_only=True,
                )
            )
    return out


def episode_status(score: GraphScore, channel: str, onset: Any, end: Any) -> Tuple[str, Optional[str]]:
    """Status of an episode of another detector on ``channel`` (ADR-064 §6.8).

    Reads the windows (t - window, t] that lie inside [onset, end], i.e.
    onset + window <= t <= end. An episode shorter than the window reads the one
    window ending at its end (the last sample at or before ``end``). ``broken``
    if any read window is broken, else ``holds`` if any holds, else
    ``not_testable`` with the most frequent reason (``coverage`` when no window
    could be read). ``end`` None: up to the last sample.
    """
    idx = score.index
    start = _utc(onset)
    stop = _utc(end) if end is not None else idx[-1]
    if stop >= start + score.window:
        sel = np.flatnonzero((idx >= start + score.window) & (idx <= stop))
    else:
        p = int(idx.searchsorted(stop, side="right")) - 1
        sel = np.array([p]) if p >= 0 else np.empty(0, dtype=np.int64)
    if sel.size == 0:
        return NOT_TESTABLE, COVERAGE
    statuses = score.status[channel].to_numpy()[sel]
    if (statuses == BROKEN).any():
        return BROKEN, None
    if (statuses == HOLDS).any():
        return HOLDS, None
    reasons = list(score.reason[channel].to_numpy()[sel])
    counts = [reasons.count(r) for r in NOT_TESTABLE_REASONS]
    return NOT_TESTABLE, NOT_TESTABLE_REASONS[int(np.argmax(counts))]


# -- (j) summary -----------------------------------------------------------------


def summary_json(graph_model: GraphModel) -> Dict[str, Any]:
    """Counts, shares, gain RATIOS and k only (ADR-064 §7, §17.1, ADR-047 D5).

    Per link: ``state`` (``confirmed_powered``, ``unpowered`` or
    ``identity_excluded``; power is judged at k, and at k None for an unusable
    graph, as ``score_graph`` judges it: no link is powered, every voting link
    is ``unpowered`` and every channel is without a powered link, review N1,
    ADR-064 §17.3), ``power_reason`` (None when powered or identity), the
    share of leave-one-week-out calibration windows per testability reason,
    ``gain_windows`` (the testable windows the gain scale rests on) and the
    median and spread of the gain ratio g. Graph: k, usable, reason, the first
    k of each check and of both, ``gain_windows_min`` (``min_scale_windows`` of
    the calibration) and a block ``power`` that reports the powered links
    beside k (§17.1): ``judged_at_k`` (k; None for an unusable graph), ``links`` (voting links),
    ``links_powered``, ``channels`` (ends of confirmed links),
    ``channels_with_powered_link``, ``channels_without_powered_link`` (sorted
    keys; these channels can never read broken) and ``powered_links_by_k``
    from the calibration. No slope in channel units, no s, no level, no series.
    """
    cal = graph_model.calibration
    # The same k as score_graph: None for an unusable graph, where nothing is powered (review N1).
    k_eval = graph_model.k if graph_model.usable else None
    links: List[Dict[str, Any]] = []
    for gl in graph_model.links:
        entry: Dict[str, Any] = {
            "driver": gl.link.driver,
            "response": gl.link.response,
            "relation_id": gl.link.relation_id,
            "kind": gl.link.kind,
        }
        if not gl.voting:
            entry.update(state=IDENTITY_EXCLUDED, power_reason=None, calibration_windows=0, testability_share=None)
            entry.update(gain_ratio_median=None, gain_ratio_spread=None, gain_windows=0)
            links.append(entry)
            continue
        entry["state"] = CONFIRMED_POWERED if gl.powered(k_eval) else UNPOWERED
        entry["power_reason"] = power_reason(gl, k_eval)
        counts = dict(gl.scale.reason_counts) if gl.scale is not None else {}
        total = int(sum(counts.values()))
        entry["calibration_windows"] = total
        entry["testability_share"] = (
            {r: counts.get(r, 0) / total for r in WINDOW_REASONS} if total else None
        )
        entry["gain_ratio_median"] = gl.scale.median if gl.scale is not None else None
        entry["gain_ratio_spread"] = gl.scale.spread if gl.scale is not None else None
        entry["gain_windows"] = gl.scale.windows if gl.scale is not None else 0
        links.append(entry)

    channels = graph_model.channels()
    with_power = sorted({c for gl in graph_model.links if gl.powered(k_eval) for c in (gl.link.driver, gl.link.response)})
    power = {
        "judged_at_k": k_eval,
        "links": sum(1 for gl in graph_model.links if gl.voting),
        "links_powered": sum(1 for gl in graph_model.links if gl.powered(k_eval)),
        "channels": len(channels),
        "channels_with_powered_link": len(with_power),
        "channels_without_powered_link": [c for c in channels if c not in with_power],
        "powered_links_by_k": [{"k": k, "links_powered": n} for k, n in cal.powered_links],
    }
    return {
        "k": graph_model.k,
        "usable": bool(graph_model.usable),
        "reason": cal.reason,
        "first_k_all_weeks": cal.first_k_all_weeks,
        "first_k_forward": cal.first_k_forward,
        "first_k_both_checks": cal.first_k_both_checks,
        "calibration_weeks": len(cal.calibration_weeks),
        "gain_windows_min": cal.min_scale_windows,
        "power": power,
        "links": links,
    }
