"""Probe of rule RN1 (a norm by regime for the air-canopy pair: the hour table split at the clean median by sun,
then by humidity) (ADR-101 section 11.13; T-RN-1).

Rule RN1 refits the ``pair_air_canopy`` norm per regime, in test code, on the scratch site
of ONE real upload, and the report says, by the unchanged labels of ADR-047 D4, what each
arm would keep, drop and newly find against the probe's own ``hour`` arm (ADR-101 sections
11.13.3 to 11.13.5). Counts only: no file under ``src/`` changes and no behaviour changes.
Nothing of the rule is a parameter of this module: no function takes a cut, a bin count, a
window or a ``k`` from the command line or the environment, and no channel key is typed.

Rule RN1, as fixed by ADR-101 section 11.13.4:

- binding, residual, clean weeks: as rule SL1 (``slope_probe.choose_binding`` with the
  channels of case :data:`PAIR_CASE_ID`; ``r = detector.residual(bound, frame)`` over the
  whole file; the clean weeks are the keys of ``budget['week_counts']`` of the stored row,
  each ``[start, start + 7 days)`` cut by ``stuck_probe.week_frame``);
- regime channels (:data:`VARIABLES`), from the scratch site's inventory, never by key:
  sun = the first binding of ``selection.usable`` whose quantity is in
  ``SITE_CONTEXT_LIGHT_QUANTITIES``; every other variable = the first binding of
  ``selection.by_quantity(role, quantity)``; a channel of the bound itself is never a
  regime channel (the next is taken). A variable is HELD when its channel exists and has a
  finite reading in the clean weeks;
- hour level = ``residual_rule.hour_scale`` of the clean residuals (called, not rebuilt);
- a split of a parent cell by a variable v: cut = the median of the finite readings of v
  over the parent's clean samples with a finite r; side ``high`` = v > cut, ``low`` =
  v <= cut; MADE only when each side holds finite clean residuals from at least
  ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` distinct clean weeks; a made side has centre = the
  median of its residuals and scale = max(``RESIDUAL_RULE_MAD_TO_SIGMA`` x their MAD, the
  floor of ``hour_scale``); a split not made leaves the parent cell as it is, and the next
  variable is split inside that parent;
- arms (:func:`arms_of`): ``hour`` (no split); ``hour_<word>`` per held variable (per UTC
  hour, one split); ``hour_sun_humidity`` (per UTC hour the sun split, then the humidity
  split inside each made sun side, or inside the hour); ``sun_humidity`` (no hour: the
  finite clean sun readings cut at their j/N quantiles, N = the number of rows of the
  ``hour_scale`` table, equal cuts merged; a rank cell is made under the same weeks
  condition, else it takes the pooled centre and scale; inside each made rank cell the
  humidity split). The last two exist only when sun and humidity are both held;
- cell of a sample: its UTC hour (or rank cell; without a finite sun reading the pooled
  cell), then for each made split on its path the side of its same-time reading when that
  reading is finite, else it stays in the parent cell; ``z = (r - centre) / scale``;
- the rule after the norm (D59, the product's own): out-of-fold z per clean week (cells
  fitted on the other clean weeks only), ``calibrate_k`` per window of
  ``RESIDUAL_RULE_WINDOW_MINUTES`` in order, the first window with a ``k``; detection with
  cells fitted on all clean weeks, ``persistent_alerts`` and ``episodes_from_alerts`` at
  its default gap, the onset one window before the first alert sample (not before the
  first index), ongoing when the end is the last index. As the product
  (``pair_checks._calibrate_weeks``), only clean weeks with a finite residual enter, and
  fewer than ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` of them give no window and ``k``;
- clean weeks out of fold (second reading): per clean week W the whole arm (cells,
  window, ``k``) is fitted on the other clean weeks and detects on W's frame; the count is
  the episodes with their onset in W (None when the other weeks give no window and ``k``).

Sides given by a code (ADR-119 D1, for rule RP1 of ``pipe_regime_probe``): ``fit_cells``, ``out_of_fold``,
``_rule_of`` and ``run_arm`` take ``given_sides`` (empty by default). For a variable named in ``given_sides`` the
sides are given by the sign of its column: ``high`` = a finite reading above 0 (:data:`GIVEN_CUT`), ``low`` = a
finite reading at or below 0, no finite reading = the parent cell; the weeks condition is unchanged. Rule RN1 never
passes it: with the empty default every cut is the clean median, as above.

``splits_made`` counts the made splits of the cells fitted on all clean weeks and
``splits_possible`` the splits the rule tried (one per parent cell and variable it
reached; a rank cell of ``sun_humidity`` is not a split).

Labels (D62): ``real_data_check.measure_episodes`` on each arm's own episodes (rows in the
form of ``read_site_episodes``) followed by the stored rows of other detectors, and
``real_data_check.classify``; no limit, rule or measure is redefined here. Kept, dropped
and new are by closed overlap with the ``hour`` arm's pieces (D61). The ``hour`` arm must
reproduce the stored rows (D60).

The verdict is one word, read on the arm :data:`PRIMARY_ARM`, the first that applies:
``no_binding``, ``no_regime_channel``, ``not_comparable``, ``no_split``, ``not_usable``,
``no_labels``, ``true_lost``, ``lost_case``, ``silent_case_worse``, ``no_gain``, ``go``.

The raw result HOLDS LEVELS (residuals, readings, cuts, centres, scales, ``k`` and
timestamps) and never leaves the process; only the counts-only report is written and
printed (ids, names, counts, integer week numbers, booleans and band, label, side and
verdict words; checked by :func:`check_counts_only` before it is returned). When the rule
was not run for an arm its figures are None, not 0.

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.regime_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports are
inside functions and limited to ``src.config`` (``SITE_CONTEXT_LIGHT_QUANTITIES``,
``RESIDUAL_RULE_SCALE_FLOOR_FRACTION``, ``RESIDUAL_RULE_MAD_TO_SIGMA``,
``RESIDUAL_RULE_WINDOW_MINUTES``, ``RESIDUAL_RULE_SHARE``,
``SITE_DETECTOR_MIN_CLEAN_WEEKS``), ``src.models.site_detection.residual_rule``
(``hour_scale``, ``standardise``, ``persistent_alerts``, ``episodes_from_alerts``,
``calibrate_k``), ``src.models.site_detection.selection`` (``usable``, ``by_quantity``),
``src.models.site_detection.budget`` (``budget_stats``, ``meets_budget``: only for the
report's ``budget_met``, as ``slope_probe`` and ``merge_probe`` read it),
``src.models.site_detection.registry`` (through ``slope_probe.pair_detector``),
``src.models.site_detection.contracts`` (``Bound``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``,
``plan_detector``), ``src.api.services.site_detection_data`` (``load_channel_frame``)
and ``src.db.models`` (``SiteDetector``); plus ``tests.research.product.real_data_check``
and ``episodes`` of this package (both import the product), imported inside functions
too. Reused, called and not copied: ``slope_probe.pair_detector``, ``choose_binding``,
``stored_week_counts``; ``merge_probe.join_pieces``, ``pieces_of``, ``covered_count``,
``read_scope_rows``; ``stuck_probe.week_frame``, ``_week_starts``;
``pinned_probe.length_band``; ``setpoint_probe.check_counts_only``; ``score.matches``,
``score.score_case``; ``episodes.run_upload``, ``read_episodes``, ``week_origin``,
``week_index``.

Cases: the case-wide keys (``cases``, ``cases_lost``, ``cases_gained``,
``silent_cases_worse``) read the cases of kind ``real`` only.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.control_set import (
    merge_probe,
    pinned_probe,
    run,
    schema,
    score,
    setpoint_probe,
    slope_probe,
    stuck_probe,
)

MODULE = "tests.research.control_set.regime_probe"
REPORT_FILE = "control_set_regime_probe.json"

# Rule RN1 (ADR-101 section 11.13.4).
RULE = "RN1"
DETECTOR_ID = "pair_air_canopy"
PAIR_CASE_ID = "R03"
ARM_HOUR = "hour"
PRIMARY_ARM = "hour_sun_humidity"
ARM_NO_HOUR = "sun_humidity"
REAL = "real"

SUN, HUMIDITY = "sun", "humidity"
# The regime variables as (word, role, quantity), role and quantity words of src/vendors/channel_roles.py:69-133.
# The sun has no single role: its quantities are SITE_CONTEXT_LIGHT_QUANTITIES of src.config, read inside
# regime_channels() (role and quantity None here; the import rule keeps src out of module import).
VARIABLES: tuple[tuple[str, str | None, str | None], ...] = (
    (SUN, None, None),
    (HUMIDITY, "indoor_sensor", "relative_humidity"),
    ("outdoor", "exogenous_weather", "air_temperature"),
    ("screen", "actuator_state", "screen_position"),
    ("vent", "actuator_state", "vent_position"),
    ("heating", "heating_circuit", "pipe_temperature"),
    ("wind", "exogenous_weather", "wind_speed"),
)
WORDS: tuple[str, ...] = tuple(v[0] for v in VARIABLES)

HIGH, LOW, NO_SPLIT = "high", "low", "no_split"
# The boundary between two side codes of a variable named in ``given_sides`` (ADR-119 D1): a code above it is the
# side ``high``, a code at or below it the side ``low``. It is not a level of a reading.
GIVEN_CUT = 0.0
LOWER, EQUAL, HIGHER = "lower", "equal", "higher"

# The label words of ADR-047 D4 (real_data_check.VERDICTS; a test pins the equality).
LABELS: tuple[str, ...] = ("true", "false", "unclear")
TRUE, FALSE, UNCLEAR = LABELS

NO_BINDING = "no_binding"
NO_REGIME_CHANNEL = "no_regime_channel"
NOT_COMPARABLE = "not_comparable"
NO_SPLIT_WORD = "no_split"
NOT_USABLE = "not_usable"
NO_LABELS = "no_labels"
TRUE_LOST = "true_lost"
LOST_CASE = "lost_case"
SILENT_CASE_WORSE = "silent_case_worse"
NO_GAIN = "no_gain"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NO_REGIME_CHANNEL, NOT_COMPARABLE, NO_SPLIT_WORD, NOT_USABLE, NO_LABELS,
                             TRUE_LOST, LOST_CASE, SILENT_CASE_WORSE, NO_GAIN, GO)

TABLE_SITE = "site_detector_episodes"
WEEK = dt.timedelta(days=7)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def _ts(value: Any) -> pd.Timestamp:
    return pd.Timestamp(score._ts(value))


def _utc_index(index: Any) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(index)
    return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")


def _frame(frame: pd.DataFrame, variables: Sequence[str]) -> pd.DataFrame:
    """Column ``r`` and one float column per variable word (all NaN when absent) on a sorted UTC index."""
    idx = _utc_index(frame.index)
    out = pd.DataFrame({"r": pd.to_numeric(frame["r"], errors="coerce").to_numpy(dtype="float64")}, index=idx)
    for v in variables:
        out[v] = (pd.to_numeric(frame[v], errors="coerce").to_numpy(dtype="float64") if v in frame.columns
                  else np.full(len(frame), np.nan))
    return out.sort_index(kind="stable")


def _robust(values: np.ndarray) -> tuple[float, float]:
    """``(median, RESIDUAL_RULE_MAD_TO_SIGMA x MAD)`` of the finite values; NaN without any."""
    from src.config import RESIDUAL_RULE_MAD_TO_SIGMA

    v = values[np.isfinite(values)]
    if v.size == 0:
        return float("nan"), float("nan")
    centre = float(np.median(v))
    return centre, float(RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(v - centre)))


def _node(centre: float, scale: float) -> dict[str, Any]:
    return {"centre": float(centre), "scale": float(scale), "split": None, "tried": []}


# ---------------------------------------------------------------------------
# rule RN1: the cells (pure; product imports inside functions)
# ---------------------------------------------------------------------------


def _stack(frames: Mapping[Any, pd.DataFrame]) -> pd.DataFrame:
    """The clean samples with a finite r of every week, with ``week`` (an int per week) and ``hour`` (UTC)."""
    parts = []
    for i, f in enumerate(frames.values()):
        ok = np.isfinite(f["r"].to_numpy())
        part = f.loc[ok].copy()
        part["week"] = i
        part["hour"] = part.index.hour
        parts.append(part)
    return pd.concat(parts) if parts else pd.DataFrame({"r": [], "week": [], "hour": []})


def _grow(node: dict[str, Any], part: pd.DataFrame, variables: Sequence[str], floor: float, min_weeks: int,
          given: frozenset[str] = frozenset()) -> None:
    """Split ``node`` (whose clean samples are ``part``) by ``variables[0]`` at the median; recurse (D57, D58).

    A variable in ``given`` is split at :data:`GIVEN_CUT` (its sides given by the sign of its code, ADR-119 D1);
    the weeks condition is the same."""
    if not variables:
        return
    v, rest = variables[0], tuple(variables[1:])
    node["tried"].append(v)
    vals = part[v].to_numpy(dtype="float64")
    fin = np.isfinite(vals)
    if fin.any():
        cut = GIVEN_CUT if v in given else float(np.median(vals[fin]))
        high = fin & (vals > cut)
        low = fin & (vals <= cut)
        weeks = part["week"].to_numpy()
        if np.unique(weeks[high]).size >= min_weeks and np.unique(weeks[low]).size >= min_weeks:
            r = part["r"].to_numpy(dtype="float64")
            split: dict[str, Any] = {"variable": v, "cut": cut}
            for word, mask in ((HIGH, high), (LOW, low)):
                centre, scale = _robust(r[mask])
                child = _node(centre, max(scale, floor))
                _grow(child, part.loc[mask], rest, floor, min_weeks, given)
                split[word] = child
            node["split"] = split
            return
    _grow(node, part, rest, floor, min_weeks, given)


def fit_cells(clean: Mapping[Any, pd.DataFrame], *, variables: Sequence[str], by_hour: bool = True,
              given_sides: Sequence[str] = ()) -> dict[str, Any]:
    """The cells of rule RN1 fitted on ``clean`` = ``{week: DataFrame with 'r' and one column per variable word}``.

    ``by_hour``: the roots are the 24 rows of ``residual_rule.hour_scale`` (called) and every root is split by
    ``variables`` in order. Else (arm ``sun_humidity``) the roots are the rank cells of ``variables[0]`` (cut at its
    j/N quantiles, N = the number of rows of the ``hour_scale`` table) and each made rank cell is split by
    ``variables[1:]``. Returns ``{'by_hour', 'variables', 'table', 'floor', 'pooled', 'cuts', 'roots'}``; a node is
    ``{'centre', 'scale', 'split', 'tried'}`` and a made split ``{'variable', 'cut', 'high', 'low'}``.

    ``given_sides`` (ADR-119 D1; empty by default, and rule RN1 never passes it): for a variable named there the
    sides are given by the sign of its column (high = a finite reading above 0, low = a finite reading at or below
    0, no finite reading = the parent cell); the weeks condition is unchanged. When it is not empty, a word that is
    not in ``variables``, or the rank variable when ``by_hour`` is False, raises ``ValueError``.
    """
    from src.config import (
        RESIDUAL_RULE_SCALE_FLOOR_FRACTION,
        SITE_DETECTOR_MIN_CLEAN_WEEKS,
    )
    from src.models.site_detection.residual_rule import hour_scale

    variables = tuple(variables)
    if given_sides:
        for word in given_sides:
            if word not in variables:
                raise ValueError(f"given side variable {word!r} is not in the variables {variables!r}")
            if not by_hour and word == variables[0]:
                raise ValueError(f"given side variable {word!r} is the rank variable of an arm without the hour")
    frames = {w: _frame(f, variables) for w, f in clean.items()}
    table = hour_scale({w: f["r"] for w, f in frames.items()})
    data = _stack(frames)
    r = data["r"].to_numpy(dtype="float64")
    pooled_centre, pooled_scale = _robust(r)
    floor = max(RESIDUAL_RULE_SCALE_FLOOR_FRACTION * pooled_scale, np.finfo("float64").eps)
    pooled = _node(pooled_centre, max(pooled_scale, floor))
    cells: dict[str, Any] = {"by_hour": bool(by_hour), "variables": variables, "table": table, "floor": floor,
                             "pooled": pooled, "cuts": None, "roots": {}}
    min_weeks = int(SITE_DETECTOR_MIN_CLEAN_WEEKS)
    if by_hour:
        hours = data["hour"].to_numpy()
        for h in table.index:
            node = _node(float(table.at[h, "centre"]), float(table.at[h, "scale"]))
            _grow(node, data.loc[hours == h], variables, floor, min_weeks, frozenset(given_sides))
            cells["roots"][int(h)] = node
        return cells
    if not variables:
        raise ValueError("an arm without the hour needs a rank variable")
    rank_var, inner = variables[0], variables[1:]
    n = len(table.index)
    vals = data[rank_var].to_numpy(dtype="float64")
    fin = np.isfinite(vals)
    cuts = (np.unique(np.quantile(vals[fin], [j / n for j in range(1, n)])) if fin.any() and n > 1
            else np.array([], dtype="float64"))
    cells["cuts"] = cuts
    rank = np.searchsorted(cuts, vals, side="right")
    weeks = data["week"].to_numpy()
    for c in range(cuts.size + 1):
        mask = fin & (rank == c)
        if np.unique(weeks[mask]).size >= min_weeks:
            centre, scale = _robust(r[mask])
            node = _node(centre, max(scale, floor))
            node["made"] = True
            _grow(node, data.loc[mask], inner, floor, min_weeks, frozenset(given_sides))
        else:
            node = _node(pooled["centre"], pooled["scale"])
            node["made"] = False
        cells["roots"][c] = node
    return cells


def _assign(frame: pd.DataFrame, cells: Mapping[str, Any]) -> tuple[pd.DatetimeIndex, np.ndarray, np.ndarray,
                                                                      np.ndarray, dict[str, np.ndarray]]:
    """Per sample of ``frame``: index, r, centre and scale of its cell, and per variable its side word."""
    variables = tuple(cells["variables"])
    f = _frame(frame, variables)
    idx = f.index
    n = len(idx)
    r = f["r"].to_numpy(dtype="float64")
    readings = {v: f[v].to_numpy(dtype="float64") for v in variables}
    centre = np.full(n, np.nan)
    scale = np.full(n, np.nan)
    sides = {v: np.full(n, NO_SPLIT, dtype=object) for v in variables}

    def walk(node: Mapping[str, Any], rows: np.ndarray) -> None:
        centre[rows] = node["centre"]
        scale[rows] = node["scale"]
        split = node["split"]
        if split is None or rows.size == 0:
            return
        v = split["variable"]
        vals = readings[v][rows]
        fin = np.isfinite(vals)
        high = rows[fin & (vals > split["cut"])]
        low = rows[fin & (vals <= split["cut"])]
        sides[v][high] = HIGH
        sides[v][low] = LOW
        walk(split[HIGH], high)
        walk(split[LOW], low)

    if cells["by_hour"]:
        hours = idx.hour.to_numpy()
        for h, node in cells["roots"].items():
            walk(node, np.flatnonzero(hours == h))
    else:
        rv = readings[variables[0]]
        fin = np.isfinite(rv)
        rank = np.searchsorted(cells["cuts"], rv, side="right")
        walk(cells["pooled"], np.flatnonzero(~fin))
        for c, node in cells["roots"].items():
            walk(node, np.flatnonzero(fin & (rank == c)))
    return idx, r, centre, scale, sides


def standardise_cells(frame: pd.DataFrame, cells: Mapping[str, Any]) -> pd.Series:
    """``z = (r - centre[cell]) / scale[cell]`` per sample of ``frame`` (sorted UTC index; NaN where r is not
    finite). For cells without a split this is ``residual_rule.standardise(r, hour_scale(...))``."""
    idx, r, centre, scale, _ = _assign(frame, cells)
    return pd.Series((r - centre) / scale, index=idx)


def splits_of(cells: Mapping[str, Any]) -> tuple[int, int]:
    """``(made, possible)``: the made splits of ``cells`` and the splits the rule tried."""
    made = possible = 0

    def walk(node: Mapping[str, Any]) -> None:
        nonlocal made, possible
        possible += len(node.get("tried") or [])
        split = node.get("split")
        if split is not None:
            made += 1
            walk(split[HIGH])
            walk(split[LOW])

    for node in cells["roots"].values():
        walk(node)
    return made, possible


def out_of_fold(clean: Mapping[Any, pd.DataFrame], *, variables: Sequence[str],
                by_hour: bool = True, given_sides: Sequence[str] = ()) -> dict[Any, pd.Series]:
    """Each clean week's z by the cells (cuts, centres, scales) fitted on the OTHER clean weeks only.

    ``given_sides`` is forwarded to :func:`fit_cells` (ADR-119 D1; empty by default, and rule RN1 never passes it):
    for a variable named there the sides are given by the sign of its column (high = a finite reading above 0,
    low = a finite reading at or below 0, no finite reading = the parent cell); the weeks condition is unchanged."""
    out = {}
    for w, f in clean.items():
        others = {o: g for o, g in clean.items() if o != w}
        out[w] = standardise_cells(f, fit_cells(others, variables=variables, by_hour=by_hour,
                                                given_sides=given_sides))
    return out


def choose_rule(z_by_week: Mapping[Any, pd.Series]) -> tuple[float, float] | None:
    """``(window, k)``: for window in sorted(``RESIDUAL_RULE_WINDOW_MINUTES``) the first ``calibrate_k`` with a k."""
    from src.config import RESIDUAL_RULE_SHARE, RESIDUAL_RULE_WINDOW_MINUTES
    from src.models.site_detection.residual_rule import calibrate_k

    for window in sorted(RESIDUAL_RULE_WINDOW_MINUTES):
        k = calibrate_k([dict(z_by_week)], window_minutes=float(window), share=RESIDUAL_RULE_SHARE)
        if k is not None:
            return float(window), float(k)
    return None


def _spans(z: pd.Series, window_minutes: float, k: float) -> list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp,
                                                                          bool]]:
    """``(onset, detected, end, ongoing)`` of the product's detection (``pair_checks._detect_one``)."""
    from src.config import RESIDUAL_RULE_SHARE
    from src.models.site_detection.residual_rule import (
        episodes_from_alerts,
        persistent_alerts,
    )

    s = pd.Series(np.asarray(z, dtype="float64"), index=_utc_index(pd.Series(z).index)).sort_index(kind="stable")
    if s.empty:
        return []
    alerts = persistent_alerts(s, k=float(k), window_minutes=float(window_minutes), share=RESIDUAL_RULE_SHARE)
    first, last = s.index[0], s.index[-1]
    win = pd.Timedelta(minutes=float(window_minutes))
    return [(max(a - win, first), a, b, bool(b == last)) for a, b in episodes_from_alerts(alerts)]


def detect_spans(z: pd.Series, *, window_minutes: float, k: float) -> list[tuple[pd.Timestamp, pd.Timestamp, bool]]:
    """``(onset, end, ongoing)`` per episode: ``persistent_alerts`` and ``episodes_from_alerts`` at its default gap;
    onset = max(start - window, first index); ongoing = the end is the last index."""
    return [(onset, end, ongoing) for onset, _, end, ongoing in _spans(z, window_minutes, k)]


def _rule_of(clean: Mapping[Any, pd.DataFrame], variables: Sequence[str], by_hour: bool,
             given_sides: Sequence[str] = ()) -> tuple[float, float] | None:
    """The arm's (window, k) on ``clean``: None below ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` weeks (the product's gate).

    ``given_sides`` is forwarded to :func:`out_of_fold` (ADR-119 D1; empty by default, and rule RN1 never passes
    it): for a variable named there the sides are given by the sign of its column (high = a finite reading above 0,
    low = a finite reading at or below 0, no finite reading = the parent cell); the weeks condition is unchanged."""
    from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS

    if len(clean) < max(int(SITE_DETECTOR_MIN_CLEAN_WEEKS), 2):
        return None
    return choose_rule(out_of_fold(clean, variables=variables, by_hour=by_hour, given_sides=given_sides))


def _episode(onset: Any, detected: Any, end: Any, ongoing: bool) -> dict[str, Any]:
    return {"start": pd.Timestamp(onset), "detected": pd.Timestamp(detected), "end": pd.Timestamp(end),
            "ongoing": bool(ongoing), "verdict": None, "rule": None}


def run_arm(frame: pd.DataFrame, week_starts: Sequence[Any], *, variables: Sequence[str],
            by_hour: bool = True, given_sides: Sequence[str] = ()) -> dict[str, Any]:
    """One arm on ``frame`` (column ``r`` and the variable columns, whole file); returns the raw arm (HOLDS LEVELS):
    ``usable``, ``window``, ``k``, ``cells``, ``splits_made``, ``splits_possible``, ``episodes`` and ``folds``
    (``[{'start', 'fold'}]`` per clean week).

    ``given_sides`` is forwarded to :func:`fit_cells` and :func:`_rule_of` (ADR-119 D1; empty by default, and rule
    RN1 never passes it): for a variable named there the sides are given by the sign of its column (high = a finite
    reading above 0, low = a finite reading at or below 0, no finite reading = the parent cell); the weeks condition
    is unchanged."""
    variables = tuple(variables)
    data = _frame(frame, variables)
    starts = [pd.Timestamp(_utc(w)) for w in week_starts]
    frames = {w: stuck_probe.week_frame(data, w.to_pydatetime()) for w in starts}
    clean = {w: f for w, f in frames.items() if np.isfinite(f["r"].to_numpy()).any()}
    arm: dict[str, Any] = {"variables": variables, "by_hour": bool(by_hour), "usable": False, "window": None,
                           "k": None, "cells": None, "splits_made": None, "splits_possible": None, "episodes": None,
                           "labels_complete": None, "folds": []}
    if clean:
        cells = fit_cells(clean, variables=variables, by_hour=by_hour, given_sides=given_sides)
        made, possible = splits_of(cells)
        arm.update(cells=cells, splits_made=made, splits_possible=possible)
        rule = _rule_of(clean, variables, by_hour, given_sides)
        if rule is not None:
            window, k = rule
            z = standardise_cells(data, cells)
            arm.update(usable=True, window=window, k=k,
                       episodes=[_episode(*e) for e in _spans(z, window, k)])
    for w, f in frames.items():
        others = {o: g for o, g in clean.items() if o != w}
        fold = None
        rule = _rule_of(others, variables, by_hour, given_sides)
        if rule is not None:
            z = standardise_cells(f, fit_cells(others, variables=variables, by_hour=by_hour, given_sides=given_sides))
            fold = sum(1 for onset, _, _, _ in _spans(z, *rule) if w <= onset < w + WEEK)
        arm["folds"].append({"start": w, "fold": fold})
    return arm


# ---------------------------------------------------------------------------
# regime channels and arms
# ---------------------------------------------------------------------------


def regime_channels(bindings: Sequence[Any], bound_channels: Sequence[str]) -> dict[str, str | None]:
    """``{word: channel key or None}`` per variable of :data:`VARIABLES`, by role and quantity only."""
    from src.config import SITE_CONTEXT_LIGHT_QUANTITIES
    from src.models.site_detection.selection import by_quantity, usable

    bound = {str(c) for c in bound_channels}
    out: dict[str, str | None] = {}
    for word, role, quantity in VARIABLES:
        if role is None:
            found = [b for b in usable(bindings) if b.quantity in SITE_CONTEXT_LIGHT_QUANTITIES]
        else:
            found = by_quantity(bindings, role, quantity)
        pick = next((b for b in found if str(b.channel_key) not in bound), None)
        out[word] = None if pick is None else str(pick.channel_key)
    return out


def held_variables(frame: pd.DataFrame, channels: Mapping[str, str | None],
                   week_starts: Sequence[Any]) -> dict[str, bool]:
    """Per word: its channel exists and has a finite reading in the clean weeks."""
    idx = _utc_index(frame.index)
    inside = np.zeros(len(idx), dtype=bool)
    for w in week_starts:
        s = pd.Timestamp(_utc(w))
        inside |= (idx >= s) & (idx < s + WEEK)
    out = {}
    for word in WORDS:
        key = channels.get(word)
        if key is None or key not in frame.columns:
            out[word] = False
            continue
        vals = pd.to_numeric(frame[key], errors="coerce").to_numpy(dtype="float64")
        out[word] = bool(np.isfinite(vals[inside]).any())
    return out


def arms_of(held: Sequence[str]) -> list[tuple[str, tuple[str, ...], bool]]:
    """``(name, variables, by_hour)`` of every arm, in the report's order, for the held variable words."""
    have = set(held)
    out: list[tuple[str, tuple[str, ...], bool]] = [(ARM_HOUR, (), True)]
    out += [(f"hour_{word}", (word,), True) for word in WORDS if word in have]
    if SUN in have and HUMIDITY in have:
        out += [(PRIMARY_ARM, (SUN, HUMIDITY), True), (ARM_NO_HOUR, (SUN, HUMIDITY), False)]
    return out


# ---------------------------------------------------------------------------
# comparison, labels, reproduction
# ---------------------------------------------------------------------------


def _span(e: Any) -> tuple[pd.Timestamp, pd.Timestamp]:
    if isinstance(e, Mapping):
        return _ts(e["start"]), _ts(e["end"])
    return _ts(e[0]), _ts(e[1])


def _overlap(a: tuple[Any, Any], b: tuple[Any, Any]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def compare(hour_episodes: Sequence[Any], arm_episodes: Sequence[Any]) -> dict[str, list[bool]]:
    """D61, closed spans: ``kept`` per piece of the hour arm (some arm episode overlaps it) and ``new`` per arm
    episode (it overlaps no piece of the hour arm)."""
    hours = [_span(e) for e in hour_episodes]
    arms = [_span(e) for e in arm_episodes]
    return {"kept": [any(_overlap(h, a) for a in arms) for h in hours],
            "new": [not any(_overlap(a, h) for h in hours) for a in arms]}


def label_arm(episodes: Sequence[Mapping[str, Any]], *, binding_key: str, channels: Sequence[str], k: Any,
              window: Any, other_rows: Sequence[Mapping[str, Any]] = (), detector_rows: Sequence[Mapping[str, Any]] = (),
              frame: pd.DataFrame | None, file_start: Any, file_end: Any) -> tuple[list[tuple[str, str] | None], bool]:
    """Per episode its ``(verdict, rule)`` by ``real_data_check.classify`` of ``measure_episodes`` (D62), and
    whether every episode got exactly one label (joined by onset).

    The rows are the arm's episodes in the form of ``read_site_episodes`` followed by ``other_rows`` whose
    detector_id is not the pair's.
    """
    from tests.research.product import real_data_check as rdc

    eps = list(episodes)
    if not eps:
        return [], True
    if frame is None or file_start is None or file_end is None:
        return [None] * len(eps), False
    chans = [str(c) for c in channels]
    rows = [{"detector_id": rdc.PAIR_ID, "binding_key": str(binding_key), "channel": chans[0], "channels": list(chans),
             "mode": "shadow", "onset_ts": rdc.utc(e["start"]), "detected_ts": rdc.utc(e.get("detected", e["start"])),
             "end_ts": None if e["ongoing"] else rdc.utc(e["end"]), "is_ongoing": bool(e["ongoing"]),
             "evidence": {"k": k, "window_minutes": window}} for e in eps]
    rows += [dict(r) for r in other_rows if str(r.get("detector_id")) != rdc.PAIR_ID]
    records = rdc.measure_episodes(episodes=rows, detector_rows=list(detector_rows), frame=frame,
                                   file_start=file_start, file_end=file_end, alerts=[], mapping={})
    labels = []
    for rec in records:
        if (rec["detector"] != rdc.PAIR_ID or str(rec["binding_key"]) != str(binding_key)
                or [str(c) for c in rec["channels"]] != chans):
            continue
        verdict, rule, _ = rdc.classify(rdc.PAIR_ID, rec["measures"])
        labels.append((pd.Timestamp(rec["onset"]), str(verdict), str(rule)))
    out: list[tuple[str, str] | None] = []
    for e in eps:
        found = [(v, r) for onset, v, r in labels if onset == _ts(e["start"])]
        out.append(found[0] if len(found) == 1 else None)
    return out, all(lab is not None for lab in out)


def reproduces(params: Any, hour: Mapping[str, Any] | None, rows: Sequence[Mapping[str, Any]]) -> bool:
    """D60: the stored params hold neither ``seasonal`` nor ``regime``; the hour arm is usable with the params'
    window and k; every hour episode lies inside exactly one stored row (``merge_probe.covered_count``) and every
    stored row holds at least one hour episode. ``rows`` are ``merge_probe.pieces_of`` of the binding."""
    p = params if isinstance(params, Mapping) else {}
    if "seasonal" in p or "regime" in p or hour is None or not hour.get("usable"):
        return False
    if p.get("window_minutes") is None or p.get("k") is None:
        return False
    if float(hour["window"]) != float(p["window_minutes"]) or float(hour["k"]) != float(p["k"]):
        return False
    pieces = [{"start": _utc(e["start"]), "end": _utc(e["end"])} for e in hour["episodes"]]
    spans = [(_utc(r["start"]), _utc(r["end"])) for r in rows]
    if merge_probe.covered_count(pieces, spans) != len(pieces):
        return False
    return all(any(s <= q["start"] and q["end"] <= e for q in pieces) for s, e in spans)


def _majority(words: np.ndarray) -> str:
    """high, low or no_split: the word of most samples; a tie is high (then low)."""
    if len(words) == 0:
        return NO_SPLIT
    c = Counter(str(w) for w in words)
    return max((HIGH, LOW, NO_SPLIT), key=lambda w: c[w])


# ---------------------------------------------------------------------------
# the analysis of one binding (pure; runs in a thread)
# ---------------------------------------------------------------------------


def raw_base(*, channels: Sequence[str] | None = None, bindings: int = 0, file_start: Any = None, file_end: Any = None,
             stored: Sequence[Mapping[str, Any]] = (),
             regime: Mapping[str, str | None] | None = None) -> dict[str, Any]:
    """The raw result of a probe that found no binding (rule RN1 not run)."""
    regime = regime or {}
    return {
        "no_binding": True,
        "channels": [str(c) for c in channels or []],
        "binding_key": None,
        "bindings": int(bindings),
        "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
        "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
        "week_starts": [],
        "calibration_weeks": [],
        "week_counts": {},
        "params_seasonal": False,
        "params_regime": False,
        "variables": {w: {"channel": regime.get(w), "held": False} for w in WORDS},
        "samples": {"total": 0, "without_sun": 0, "without_humidity": 0},
        "arms": {},
        "hour_reproduces": False,
        "stored_rows": 0,
        "stored": [dict(e) for e in stored],
    }


def analyse(frame: pd.DataFrame | None, *, detector: Any, bound: Any, params: Any, budget: Any,
            regime: Mapping[str, str | None], stored: Sequence[Mapping[str, Any]] = (),
            site_rows: Sequence[Mapping[str, Any]] = (), label_rows: Sequence[Mapping[str, Any]] = (),
            detector_rows: Sequence[Mapping[str, Any]] = (), label_frame: pd.DataFrame | None = None,
            label_start: Any = None, label_end: Any = None, file_start: Any, file_end: Any,
            bindings: int = 1) -> dict[str, Any]:
    """Rule RN1 and every arm on ``frame`` (the whole file: the bound's channels and the regime channels) for
    ``bound``; returns the raw result (HOLDS LEVELS).

    ``regime`` = :func:`regime_channels`; ``stored`` = ``episodes.read_episodes``; ``site_rows`` =
    ``merge_probe.read_scope_rows``; ``label_rows``, ``detector_rows``, ``label_frame``, ``label_start`` and
    ``label_end`` = the label reads of ``real_data_check`` (as ``slope_probe`` reads them). Only the detector's
    public ``residual`` is called.
    """
    from tests.research.control_set import episodes as episodes_mod

    raw = raw_base(channels=list(bound.channels) if bound is not None else None, bindings=bindings,
                   file_start=file_start, file_end=file_end, stored=stored, regime=regime)
    origin = episodes_mod.week_origin(file_start)
    starts = stuck_probe._week_starts(copy.deepcopy(budget))
    if bound is None or frame is None or origin is None or _utc(file_end) is None or not starts:
        return raw
    p = params if isinstance(params, Mapping) else {}
    raw.update(no_binding=False, binding_key=str(bound.binding_key), week_starts=starts,
               calibration_weeks=sorted({int(episodes_mod.week_index(origin, s)) for s in starts}),
               week_counts=slope_probe.stored_week_counts(budget),
               params_seasonal="seasonal" in p, params_regime="regime" in p)

    frame = frame[~frame.index.duplicated(keep="first")]
    r = detector.residual(bound, frame[[c for c in bound.channels if c in frame.columns]])
    held = held_variables(frame, regime, starts)
    raw["variables"] = {w: {"channel": regime.get(w), "held": bool(held[w])} for w in WORDS}
    data = pd.DataFrame({"r": np.asarray(r, dtype="float64")}, index=_utc_index(r.index))
    fidx = _utc_index(frame.index)
    for w in WORDS:
        if held[w]:
            col = pd.Series(pd.to_numeric(frame[regime[w]], errors="coerce").to_numpy(dtype="float64"), index=fidx)
            data[w] = col.reindex(data.index).to_numpy(dtype="float64")
    fin = np.isfinite(data["r"].to_numpy())

    def without(word: str) -> int:
        if word not in data.columns:
            return int(fin.sum())
        return int((fin & ~np.isfinite(data[word].to_numpy())).sum())

    raw["samples"] = {"total": int(fin.sum()), "without_sun": without(SUN), "without_humidity": without(HUMIDITY)}

    arms: dict[str, dict[str, Any]] = {}
    for name, variables, by_hour in arms_of([w for w in WORDS if held[w]]):
        arm = run_arm(data, starts, variables=variables, by_hour=by_hour)
        arm["arm"] = name
        if arm["usable"]:
            labels, complete = label_arm(arm["episodes"], binding_key=str(bound.binding_key), channels=bound.channels,
                                         k=arm["k"], window=arm["window"], other_rows=label_rows,
                                         detector_rows=detector_rows, frame=label_frame, file_start=label_start,
                                         file_end=label_end)
            for e, lab in zip(arm["episodes"], labels, strict=True):
                if lab is not None:
                    e["verdict"], e["rule"] = lab
            arm["labels_complete"] = complete
        arms[name] = arm
    raw["arms"] = arms

    hour, primary = arms.get(ARM_HOUR), arms.get(PRIMARY_ARM)
    if hour is not None and hour["usable"] and primary is not None and primary["cells"] is not None:
        idx, rv, _, _, sides = _assign(data, primary["cells"])
        ok = np.isfinite(rv)
        for e in hour["episodes"]:
            inside = ok & (idx >= e["start"]) & (idx <= e["end"])
            e["sun_side"] = _majority(sides[SUN][inside])
            e["humidity_side"] = _majority(sides[HUMIDITY][inside])

    rows = merge_probe.pieces_of(site_rows, bound.binding_key, file_end)
    raw.update(stored_rows=len(rows), hour_reproduces=reproduces(p, hour, rows))
    return raw


def compute(frame: pd.DataFrame | None, **kwargs: Any) -> dict[str, Any]:
    """:func:`analyse` (the thread's entry)."""
    return analyse(frame, **kwargs)


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def _case_channels(cases: Sequence[Mapping[str, Any]]) -> list[str]:
    for c in cases:
        if c.get("id") == PAIR_CASE_ID:
            return [str(k) for k in (c["expected"].get("channels") or [])]
    return []


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import (
        load_channel_bindings,
        plan_detector,
    )
    from src.db.models import SiteDetector
    from src.models.site_detection.contracts import Bound
    from tests.research.control_set import episodes
    from tests.research.product import real_data_check as rdc

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = slope_probe.pair_detector()
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    plan = await plan_detector(detector, bindings)
    bounds = [e for e in plan if isinstance(e, Bound)]
    rows = {
        str(r.binding_key): {"params": copy.deepcopy(r.params), "budget": copy.deepcopy(r.budget)}
        for r in (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == DETECTOR_ID,
        ))).scalars().all()
    }
    bound, n = slope_probe.choose_binding(bounds, list(rows), _case_channels(cases))
    stored = await episodes.read_episodes(db, tenant_id=tenant, greenhouse_id=gh, file_end=file_end)
    site_rows = await merge_probe.read_scope_rows(db, tenant_id=tenant, greenhouse_id=gh)
    regime = regime_channels(bindings, bound.channels if bound is not None else ())
    base = {"channels": None if bound is None else list(bound.channels), "bindings": n, "file_start": file_start,
            "file_end": file_end, "stored": stored, "regime": regime}
    if bound is None or file_start is None or file_end is None:
        return raw_base(**base)
    row = rows[str(bound.binding_key)]
    if not stuck_probe._week_starts(copy.deepcopy(row["budget"])):
        return raw_base(**base)
    columns = list(dict.fromkeys([*bound.channels, *(k for k in regime.values() if k is not None)]))
    frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                     until=file_end + _TICK, channel_keys=columns)

    # the label reads, as slope_probe reads them (tests/research/product/run_real_data_check.py's tables)
    scope = {"tenant_id": tenant, "greenhouse_id": gh}
    label_rows = await rdc.read_site_episodes(db, **scope)
    detector_rows = await rdc.read_detector_rows(db, **scope)
    label_start, label_end, _ = await rdc.read_file_span(db, **scope)
    keys: dict[str, None] = {}
    for r in detector_rows:
        for c in r["channels"]:
            keys[str(c)] = None
    for e in label_rows:
        for c in e["channels"]:
            keys[str(c)] = None
    label_frame = await load_channel_frame(
        db, **scope, since=label_start, until=label_end + _TICK, channel_keys=list(keys)
    ) if label_start is not None else None

    return await asyncio.to_thread(
        compute, frame, detector=detector, bound=bound, params=row["params"], budget=row["budget"], regime=regime,
        stored=stored, site_rows=site_rows, label_rows=label_rows, detector_rows=detector_rows,
        label_frame=label_frame, label_start=label_start, label_end=label_end, file_start=file_start,
        file_end=file_end, bindings=n,
    )


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, no_regime_channel: bool, hour_reproduces: bool, labels_complete: bool,
               splits_made: int | None, usable: bool, hour_true: int | None, true_dropped: int | None,
               cases_lost: Sequence[str], silent_cases_worse: Sequence[str], noise: int | None,
               hour_noise: int | None) -> str:
    """The first that applies, on the primary arm: no_binding, no_regime_channel, not_comparable, no_split,
    not_usable, no_labels, true_lost, lost_case, silent_case_worse, no_gain, go."""
    if no_binding:
        return NO_BINDING
    if no_regime_channel:
        return NO_REGIME_CHANNEL
    if not hour_reproduces or not labels_complete:
        return NOT_COMPARABLE
    if not splits_made:
        return NO_SPLIT_WORD
    if not usable:
        return NOT_USABLE
    if not hour_true:
        return NO_LABELS
    if true_dropped:
        return TRUE_LOST
    if cases_lost:
        return LOST_CASE
    if silent_cases_worse:
        return SILENT_CASE_WORSE
    if noise is None or hour_noise is None or noise >= hour_noise:
        return NO_GAIN
    return GO


def _by_label(entries: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {lab: sum(1 for e in entries if e.get("verdict") == lab) for lab in LABELS}


def _as_episode(e: Mapping[str, Any], channels: Sequence[str]) -> dict[str, Any]:
    return {"channels": [str(c) for c in channels], "start": _utc(e["start"]), "end": _utc(e["end"]),
            "sources": [DETECTOR_ID], "table": TABLE_SITE, "mode": "shadow", "ongoing": bool(e.get("ongoing"))}


def _replaced(stored: Sequence[Mapping[str, Any]], channels: Sequence[str],
              arm_episodes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """``stored`` with the binding's pair episodes replaced by ``arm_episodes``."""
    want = [str(c) for c in channels]
    kept = [dict(e) for e in stored
            if not (list(e.get("sources") or []) == [DETECTOR_ID] and [str(c) for c in e.get("channels") or []] == want)]
    return kept + [_as_episode(e, channels) for e in arm_episodes]


def _scored(case: Mapping[str, Any], eps: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
            raw: Mapping[str, Any]) -> dict[str, Any]:
    if raw.get("file_start") is None or raw.get("file_end") is None:
        return score.score_case(case, eps, types, file_start=None, file_end=None, error="no_file_span")
    return score.score_case(case, eps, types, file_start=raw["file_start"], file_end=raw["file_end"])


def _window_word(window: Any) -> str | None:
    return None if window is None else f"w{int(window)}"


def _k_word(k: Any, hour_k: Any) -> str | None:
    if k is None or hour_k is None:
        return None
    return LOWER if k < hour_k else HIGHER if k > hour_k else EQUAL


def _arm_entry(name: str, arm: Mapping[str, Any], hour: Mapping[str, Any] | None, week_of: Callable[[Any], int | None],
               week_counts: Mapping[Any, int]) -> dict[str, Any]:
    from src.models.site_detection.budget import budget_stats, meets_budget

    usable = bool(arm.get("usable"))
    eps = list(arm["episodes"]) if usable else None
    hour_ok = hour is not None and bool(hour.get("usable"))
    hour_eps = list(hour["episodes"]) if hour_ok else None
    cmp = compare(hour_eps, eps) if usable and hour_ok else None
    folds = [{"week": week_of(f["start"]), "stored": week_counts.get(_utc(f["start"])),
              "fold": None if f["fold"] is None else int(f["fold"])} for f in arm.get("folds") or []]
    known = bool(folds) and all(f["fold"] is not None for f in folds)
    return {
        "arm": name,
        "usable": usable,
        "window": _window_word(arm.get("window")) if usable else None,
        "k_against_hour": _k_word(arm.get("k"), hour.get("k")) if usable and hour_ok else None,
        "splits_made": None if arm.get("splits_made") is None else int(arm["splits_made"]),
        "splits_possible": None if arm.get("splits_possible") is None else int(arm["splits_possible"]),
        "episodes": None if eps is None else len(eps),
        "by_label": None if eps is None else _by_label(eps),
        "kept": None if cmp is None else _by_label([p for p, k in zip(hour_eps, cmp["kept"], strict=True) if k]),
        "dropped": None if cmp is None else _by_label([p for p, k in zip(hour_eps, cmp["kept"], strict=True)
                                                       if not k]),
        "new": None if cmp is None else _by_label([e for e, n in zip(eps, cmp["new"], strict=True) if n]),
        "noise": None if eps is None else sum(1 for e in eps if e.get("verdict") in (FALSE, UNCLEAR)),
        "joined": None if eps is None else len(merge_probe.join_pieces(
            [{"start": _utc(e["start"]), "end": _utc(e["end"]), "band": (arm["k"], arm["window"], None, None)}
             for e in eps])),
        "clean_weeks": folds,
        "clean_fold_sum": int(sum(f["fold"] for f in folds)) if known else None,
        "budget_met": bool(meets_budget(budget_stats([f["fold"] for f in folds]))) if known else None,
    }


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], *,
                 set_version: Any, cases_sha256: str, commit: str) -> dict[str, Any]:
    """The counts-only report of a raw result; :func:`check_counts_only` runs before it is returned."""
    from tests.research.control_set import episodes as episodes_mod

    no_binding = bool(raw.get("no_binding"))
    channels = [str(c) for c in raw.get("channels") or []]
    origin = episodes_mod.week_origin(raw.get("file_start"))
    stored = [dict(e) for e in raw.get("stored") or []]
    arms = dict(raw.get("arms") or {}) if not no_binding else {}
    hour, primary = arms.get(ARM_HOUR), arms.get(PRIMARY_ARM)
    variables = {w: {"held": bool((raw.get("variables") or {}).get(w, {}).get("held")) and not no_binding,
                     "channel": (raw.get("variables") or {}).get(w, {}).get("channel")} for w in WORDS}
    week_counts = {_utc(k): int(v) for k, v in (raw.get("week_counts") or {}).items()}
    real = [c for c in cases if c.get("kind", REAL) == REAL]

    def week_of(value: Any) -> int | None:
        return None if origin is None else int(episodes_mod.week_index(origin, value))

    entries = [_arm_entry(name, arm, hour, week_of, week_counts) for name, arm in arms.items()]
    hour_ok = hour is not None and bool(hour.get("usable"))
    primary_ok = primary is not None and bool(primary.get("usable"))
    hour_eps = list(hour["episodes"]) if hour_ok else []
    primary_eps = list(primary["episodes"]) if primary_ok else []
    cmp = compare(hour_eps, primary_eps) if hour_ok and primary_ok else None

    humidity_key = variables[HUMIDITY]["channel"] if variables[HUMIDITY]["held"] else None
    other_spans = [_span(e) for e in stored
                   if humidity_key is not None and DETECTOR_ID not in (e.get("sources") or [])
                   and humidity_key in [str(c) for c in e.get("channels") or []]]

    def under_other(e: Mapping[str, Any]) -> bool:
        return any(_overlap(_span(e), s) for s in other_spans)

    primary_entry = next((x for x in entries if x["arm"] == PRIMARY_ARM), None)
    if primary_entry is not None:
        if cmp is None:
            primary_entry.update(true_dropped=None, dropped_under_other_kind=None)
        else:
            dropped = [p for p, k in zip(hour_eps, cmp["kept"], strict=True) if not k]
            primary_entry["true_dropped"] = [
                {"week": week_of(p["start"]), "length": pinned_probe.length_band(p["start"], p["end"]),
                 "sun_side": str(p.get("sun_side") or NO_SPLIT), "humidity_side": str(p.get("humidity_side") or NO_SPLIT),
                 "cases": sorted(str(c["id"]) for c in real if score.matches(c, _as_episode(p, channels), types)),
                 "under_other_kind": under_other(p)}
                for p in dropped if p.get("verdict") == TRUE]
            primary_entry["dropped_under_other_kind"] = {
                lab: sum(1 for p in dropped if p.get("verdict") == lab and under_other(p)) for lab in LABELS}

    case_entries: list[dict[str, Any]] = []
    lost: list[str] = []
    gained: list[str] = []
    for c in real:
        before_s = _scored(c, _replaced(stored, channels, hour_eps), types, raw) if hour_ok else None
        after_s = _scored(c, _replaced(stored, channels, primary_eps), types, raw) if primary_ok else None
        if before_s is not None and after_s is not None:
            if before_s["result"] == score.PASS and after_s["result"] == score.FAIL:
                lost.append(str(c["id"]))
            elif before_s["result"] == score.FAIL and after_s["result"] == score.PASS:
                gained.append(str(c["id"]))
        exp = c["expected"]
        if not set(channels) & {str(k) for k in [*(exp.get("channels") or []), *(exp.get("silent_channels") or [])]}:
            continue
        hit_hour = [i for i, p in enumerate(hour_eps) if score.matches(c, _as_episode(p, channels), types)]
        hit_arm = [i for i, e in enumerate(primary_eps) if score.matches(c, _as_episode(e, channels), types)]
        case_entries.append({
            "id": str(c["id"]),
            "expected": str(exp["episodes"]),
            "kind_before": len(hit_hour) if hour_ok else None,
            "kind_after": len(hit_arm) if primary_ok else None,
            "kept": None if cmp is None else _by_label([hour_eps[i] for i in hit_hour if cmp["kept"][i]]),
            "dropped": None if cmp is None else _by_label([hour_eps[i] for i in hit_hour if not cmp["kept"][i]]),
            "new": None if cmp is None else _by_label([primary_eps[i] for i in hit_arm if cmp["new"][i]]),
            "matched_before": None if before_s is None else int(before_s["matched"]),
            "matched_after": None if after_s is None else int(after_s["matched"]),
            "result_before": None if before_s is None else str(before_s["result"]),
            "result_after": None if after_s is None else str(after_s["result"]),
        })
    silent_worse = sorted(e["id"] for e in case_entries if e["expected"] == "0" and e["kind_before"] is not None
                          and e["kind_after"] is not None and e["kind_after"] > e["kind_before"])

    hour_entry = next((x for x in entries if x["arm"] == ARM_HOUR), None)
    labels_complete = (not no_binding and hour is not None and hour.get("labels_complete") is True
                       and (primary is None or not primary.get("usable") or primary.get("labels_complete") is True))
    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(
            no_binding=no_binding,
            no_regime_channel=not (variables[SUN]["held"] and variables[HUMIDITY]["held"]),
            hour_reproduces=bool(raw.get("hour_reproduces")) and not no_binding,
            labels_complete=labels_complete,
            splits_made=None if primary_entry is None else primary_entry["splits_made"],
            usable=primary_ok,
            hour_true=None if hour_entry is None or hour_entry["by_label"] is None else hour_entry["by_label"][TRUE],
            true_dropped=None if primary_entry is None or primary_entry["dropped"] is None
            else primary_entry["dropped"][TRUE],
            cases_lost=lost, silent_cases_worse=silent_worse,
            noise=None if primary_entry is None else primary_entry["noise"],
            hour_noise=None if hour_entry is None else hour_entry["noise"]),
        "primary_arm": PRIMARY_ARM,
        "channels": channels,
        "bindings": int(raw.get("bindings") or 0),
        "calibration_weeks": [int(w) for w in raw.get("calibration_weeks") or []],
        "variables": variables,
        "params_seasonal": bool(raw.get("params_seasonal")),
        "params_regime": bool(raw.get("params_regime")),
        "hour_reproduces": bool(raw.get("hour_reproduces")) and not no_binding,
        "stored_rows": int(raw.get("stored_rows") or 0),
        "rows_are_pieces": hour_ok and int(raw.get("stored_rows") or 0) == len(hour_eps),
        "labels_complete": labels_complete,
        "samples": {k: int((raw.get("samples") or {}).get(k) or 0) for k in ("total", "without_sun", "without_humidity")},
        "arms": entries,
        "cases": case_entries,
        "cases_lost": sorted(lost),
        "cases_gained": sorted(gained),
        "silent_cases_worse": silent_worse,
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _tfu(d: Mapping[str, Any] | None) -> str:
    return "None" if d is None else "/".join(str(d[lab]) for lab in LABELS)


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict, the rule and the primary arm; ``arm``, ``true_dropped``, ``case`` and
    ``variable`` lines."""
    arms = {a["arm"]: a for a in report["arms"]}
    hour = arms.get(ARM_HOUR) or {}
    prim = arms.get(PRIMARY_ARM) or {}
    lines = [(
        f"regime probe: verdict={report['verdict']} rule={report['rule']} arm={report['primary_arm']} "
        f"hour_reproduces={report['hour_reproduces']} labels_complete={report['labels_complete']} "
        f"hour_episodes={hour.get('episodes')} hour_by_label={_tfu(hour.get('by_label'))} "
        f"episodes={prim.get('episodes')} kept={_tfu(prim.get('kept'))} dropped={_tfu(prim.get('dropped'))} "
        f"new={_tfu(prim.get('new'))} noise={prim.get('noise')} "
        f"cases_lost={','.join(report['cases_lost']) or '-'} "
        f"silent_cases_worse={','.join(report['silent_cases_worse']) or '-'} "
        f"stored_rows={report['stored_rows']} rows_are_pieces={report['rows_are_pieces']} "
        f"channels={','.join(report['channels']) or '-'} bindings={report['bindings']}"
    )]
    for a in report["arms"]:
        lines.append(f"arm {a['arm']} usable={a['usable']} window={a['window']} k_against_hour={a['k_against_hour']} "
                     f"splits={a['splits_made']}/{a['splits_possible']} episodes={a['episodes']} "
                     f"by_label={_tfu(a['by_label'])} kept={_tfu(a['kept'])} dropped={_tfu(a['dropped'])} "
                     f"new={_tfu(a['new'])} noise={a['noise']} joined={a['joined']} "
                     f"clean_fold_sum={a['clean_fold_sum']} budget_met={a['budget_met']} "
                     f"folds={','.join(str(w['fold']) for w in a['clean_weeks']) or '-'}")
    for t in prim.get("true_dropped") or []:
        lines.append(f"true_dropped week={t['week']} length={t['length']} sun_side={t['sun_side']} "
                     f"humidity_side={t['humidity_side']} cases={','.join(t['cases']) or '-'} "
                     f"under_other_kind={t['under_other_kind']}")
    for c in report["cases"]:
        lines.append(f"case {c['id']} expected={c['expected']} kind_before={c['kind_before']} "
                     f"kind_after={c['kind_after']} kept={_tfu(c['kept'])} dropped={_tfu(c['dropped'])} "
                     f"new={_tfu(c['new'])} matched_before={c['matched_before']} matched_after={c['matched_after']} "
                     f"result_before={c['result_before']} result_after={c['result_after']}")
    for w, v in report["variables"].items():
        lines.append(f"variable {w} held={v['held']} channel={v['channel'] or '-'}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", type=Path, required=True, help="directory outside the repository")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    args = parser.parse_args(argv)

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the regime probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    from tests.research.control_set import episodes

    cases_path = Path(args.cases)
    doc = schema.load_cases(cases_path)
    types = schema.load_types(cases_path.with_name("types.json"))
    cases = list(doc["cases"])
    result = episodes.run_upload(tenant, calibration=True, probe=make_probe(cases))
    report = build_report(result["probe"], cases, types, set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(cases_path), commit=run._git("rev-parse", "HEAD"))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
