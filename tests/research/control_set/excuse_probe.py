"""Probe of the excuses of ``stuck_tolerant`` for case G09, and of rule EC1 (ADR-101 section 11.15; T-EX-1).

Two questions, counts only, before any product change:

- **Part A, which excuse.** For the case :data:`TARGET_ID` and each ``stuck_tolerant``
  binding on its expected channels, on the GENERATED upload: the ``detect`` episodes
  that overlap the case window with the stored params, with no excuse, with no
  excuse and no minimum duration, without each present excuse and with each
  present excuse alone. One word per binding (:data:`CLEARED_WORDS`, the first
  that applies).
- **Part B, rule EC1** (ADR-101 section 11.15.3, exactly): a time cap on the pooled
  dwell values, the cap of a value being the longest clean rest within the width
  over the binding's calibration weeks, each week read by itself. The capped
  params move the pooled values into a season block with their caps and empty
  ``dwell_values``. Four scores (:data:`ARMS`) on the same two uploads, and one
  verdict word (:data:`VERDICTS`, the first that applies).

No file under ``src/`` changes and no behaviour changes. Nothing of rule EC1 is a
parameter: nothing of it can be set from the command line or the environment. The
report and the printed lines hold ids, channel keys, quantity and kind names,
counts, integer week numbers, booleans and band, reason, status and verdict words
only: no level, width, tolerance, cap, hours, reading or timestamp. The probe's raw
value (levels, caps and timestamps) goes only to ``<out-dir>/excuse_probe_work/raw.json``
outside the repository.

Command line (PASS1_TENANT_CSV names the tenant file)::

    python -m tests.research.control_set.excuse_probe --out-dir <dir outside the repository> [--cases <path>]

One process, no child, no switch: the real upload and then the generated upload,
one after the other.

Import rule: importing this module imports nothing under ``src``. Product imports
are inside functions and limited to ``src.api.services.site_detection_runner``
(``load_channel_bindings``, ``plan_detector``), ``src.api.services.site_detection_data``
(``load_channel_frame``), ``src.models.site_detection.registry`` (through
``stuck_probe.stuck_detector``), ``src.models.site_detection.contracts`` (``Bound``),
``src.models.site_detection.budget`` (``budget_stats``, ``meets_budget``) and
``src.db.models`` (``SiteDetector``, ``SiteDetectorEpisode``); plus ``episodes`` and
``generated`` of this package and ``tests.research.injection.corpus``, all inside
functions. Only the public ``detect`` of the registered kind ``stuck_tolerant`` is
called; no name of ``stuck_tolerant.py`` is imported.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.control_set import leave_one_out, run, schema, score, stuck_probe

MODULE = "tests.research.control_set.excuse_probe"
RULE = "EC1"
TARGET_ID = "G09"
DETECTOR_ID = "stuck_tolerant"
REPORT_FILE = "control_set_excuse_probe.json"
WORK_DIR_NAME = "excuse_probe_work"
RAW_FILE = "raw.json"

EXCUSES: tuple[str, ...] = ("pooled_dwell", "season_rest", "limit_rest", "heating_rest")
POOLED_DWELL, SEASON_REST, LIMIT_REST, HEATING_REST = EXCUSES
SEASON_BLOCK = "dwell_values_by_season"
ONE_SEASON = "all"
ARMS: tuple[str, ...] = ("stored", "detect_stored", "cap_quantity", "cap_all")
ARM_STORED, ARM_DETECT_STORED, ARM_CAP_QUANTITY, ARM_CAP_ALL = ARMS
CAP_ARMS: tuple[str, ...] = (ARM_CAP_QUANTITY, ARM_CAP_ALL)

NO_BINDING = "no_binding"
FOUND = "found"
LOST_AFTER_DETECT = "lost_after_detect"
NOT_FLAT = "not_flat"
TOO_SHORT = "too_short"
SEVERAL = "several"
JOINT = "joint"
CLEARED_WORDS: tuple[str, ...] = (
    NO_BINDING, FOUND, LOST_AFTER_DETECT, NOT_FLAT, TOO_SHORT, *EXCUSES, SEVERAL, JOINT,
)
EXCUSE_WORDS: tuple[str, ...] = (*EXCUSES, SEVERAL, JOINT)

NO_POOLED = "no_pooled_values"
NOT_REPRODUCED = "dwell_not_reproduced"
SEASON_UNCAPPED = "season_uncapped"
TRANSPORT = "transport_differs"
REASONS: tuple[str, ...] = (NO_POOLED, NOT_REPRODUCED, SEASON_UNCAPPED, TRANSPORT)

VERDICTS: tuple[str, ...] = (
    "not_run", "no_binding", "not_comparable", "found_today", "no_excuse", "other_excuse", "not_built",
    "no_gain", "lost_case", "row_lost", "silent_gain", "go_quantity", "go",
)

REAL, GENERATED = run.REAL, run.GENERATED
UPLOADS: tuple[str, ...] = (REAL, GENERATED)
RUNNABLE_STATES = stuck_probe.RUNNABLE_STATES
MODES = stuck_probe.MODES
_TICK = dt.timedelta(microseconds=1)

# The params key of each excuse. Removing the pooled values empties the list; the others are popped.
_EXCUSE_KEY: dict[str, str] = {
    POOLED_DWELL: "dwell_values",
    SEASON_REST: SEASON_BLOCK,
    LIMIT_REST: "limit_rest",
    HEATING_REST: "heating_rest",
}
_MIN_DURATION_KEY = "min_duration_hours"

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]
_utc = stuck_probe._utc


# ---------------------------------------------------------------------------
# small helpers (pure)
# ---------------------------------------------------------------------------


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _pooled(params: Mapping[str, Any]) -> list[float]:
    """The pooled dwell values of ``params`` as floats, in order (``[]`` without a list)."""
    values = params.get("dwell_values")
    if not isinstance(values, (list, tuple)):
        return []
    return [float(v) for v in values]


def _season_entries(params: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The entries of ``params[SEASON_BLOCK]['seasons']`` that are mappings (``[]`` without a block)."""
    block = params.get(SEASON_BLOCK)
    if not isinstance(block, Mapping):
        return []
    seasons = block.get("seasons")
    if not isinstance(seasons, Mapping):
        return []
    return [e for e in seasons.values() if isinstance(e, Mapping)]


def _has_levels(entry: Any) -> bool:
    if not isinstance(entry, Mapping):
        return False
    levels = entry.get("levels")
    return isinstance(levels, (list, tuple)) and len(levels) > 0


def _valid_caps(entry: Mapping[str, Any]) -> bool:
    """``max_rest_hours`` is a list of numbers, not NaN and not below zero, as long as the entry's levels."""
    levels = entry.get("levels") or []
    raw = entry.get("max_rest_hours")
    if not isinstance(raw, (list, tuple)) or len(raw) != len(levels):
        return False
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or math.isnan(float(v)) or float(v) < 0:
            return False
    return True


def _within(level: float | None, targets: Sequence[Any], width: float | None) -> bool:
    if level is None or width is None:
        return False
    return any(abs(level - float(t)) <= width for t in targets if _finite(t) is not None)


def _span(episode: Any) -> tuple[Any, Any, bool]:
    """(onset, end, ongoing) of a detector episode, UTC; ``end`` None while ongoing or without one."""
    end = None if episode.ongoing or episode.end is None else _utc(episode.end)
    return _utc(episode.onset), end, bool(episode.ongoing)


def _closed(episode: Any, file_end: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    return _utc(episode.onset), _utc(stuck_probe._episode_end(episode, file_end))


def _overlap(a: tuple[dt.datetime, dt.datetime], b: tuple[dt.datetime, dt.datetime]) -> bool:
    return a[0] <= b[1] and a[1] >= b[0]


def _hours(episodes: Sequence[Any]) -> list[Any]:
    return [(e.evidence or {}).get("duration_hours") for e in episodes]


# ---------------------------------------------------------------------------
# the param variants (pure; each returns a deep copy and never mutates its input)
# ---------------------------------------------------------------------------


def _check_excuse(excuse: str) -> None:
    if excuse not in EXCUSES:
        raise KeyError(f"no excuse {excuse!r}; the excuses are {list(EXCUSES)}")


def is_present(params: Mapping[str, Any], excuse: str) -> bool:
    """Whether ``excuse`` is present in ``params`` (the definitions of ADR-101 section 11.15.4, T-EX-1)."""
    _check_excuse(excuse)
    if excuse == POOLED_DWELL:
        values = params.get("dwell_values")
        return isinstance(values, list) and len(values) > 0
    if excuse == SEASON_REST:
        return any(_has_levels(e) for e in _season_entries(params))
    return isinstance(params.get(_EXCUSE_KEY[excuse]), Mapping)


def present(params: Mapping[str, Any]) -> list[str]:
    """The excuses present in ``params``, in the order of :data:`EXCUSES`."""
    if not isinstance(params, Mapping):
        return []
    return [e for e in EXCUSES if is_present(params, e)]


def _drop(out: dict[str, Any], excuse: str) -> None:
    if excuse == POOLED_DWELL:
        out["dwell_values"] = []
    else:
        out.pop(_EXCUSE_KEY[excuse], None)


def without(params: Mapping[str, Any], excuse: str) -> dict[str, Any]:
    """A deep copy of ``params`` with ``excuse`` removed; every other key kept."""
    _check_excuse(excuse)
    out = copy.deepcopy(dict(params))
    _drop(out, excuse)
    return out


def only(params: Mapping[str, Any], excuse: str) -> dict[str, Any]:
    """A deep copy of ``params`` with the other three excuses removed; every other key kept."""
    _check_excuse(excuse)
    out = copy.deepcopy(dict(params))
    for other in EXCUSES:
        if other != excuse:
            _drop(out, other)
    return out


def no_excuse(params: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of ``params`` with all four excuses removed; every other key kept (``min_duration_hours`` too)."""
    out = copy.deepcopy(dict(params))
    for excuse in EXCUSES:
        _drop(out, excuse)
    return out


def no_excuse_no_min(params: Mapping[str, Any]) -> dict[str, Any]:
    """:func:`no_excuse` with ``min_duration_hours`` popped."""
    out = no_excuse(params)
    out.pop(_MIN_DURATION_KEY, None)
    return out


# ---------------------------------------------------------------------------
# part A: which excuse
# ---------------------------------------------------------------------------


def cleared_by(entry: Mapping[str, Any]) -> str:
    """One word of :data:`CLEARED_WORDS`, the first that applies."""
    if entry.get("no_binding"):
        return NO_BINDING
    stored_rows = entry.get("stored_rows") or {}
    if sum(int(v or 0) for v in stored_rows.values()) >= 1:
        return FOUND
    counts = entry.get("counts") or {}
    if int(counts.get("stored") or 0) >= 1:
        return LOST_AFTER_DETECT
    if int(counts.get("none_no_min") or 0) == 0:
        return NOT_FLAT
    if int(counts.get("none") or 0) == 0:
        return TOO_SHORT
    alone = list(entry.get("clears_alone") or [])
    if len(alone) == 1:
        return str(alone[0])
    if len(alone) > 1:
        return SEVERAL
    return JOINT


def _usable(row: Mapping[str, Any] | None) -> bool:
    if row is None:
        return False
    params = row.get("params")
    return (row.get("state") is not None and str(row["state"]) in RUNNABLE_STATES
            and isinstance(params, Mapping) and params.get("usable") is True)


def target_entry(
    detector: Any,
    bound: Any,
    frame: pd.DataFrame,
    *,
    case: Mapping[str, Any],
    row: Mapping[str, Any] | None,
    quantity: str | None,
    file_end: Any,
    stored_rows: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """The part A entry of one binding for ``case`` (HOLDS THE CASE LEVEL: the raw result only).

    ``row``: the binding's stored ``state``, ``params`` and ``budget`` (None without a row).
    ``stored_rows``: ``stuck_probe.count_stored_rows`` of the binding in the case window.
    """
    lo, hi = score._window(case)
    end = _utc(file_end)
    key = bound.channels[0]
    params = (row or {}).get("params")
    params = params if isinstance(params, Mapping) else {}
    state = None if row is None or row.get("state") is None else str(row["state"])
    excuses = present(params)
    series = frame[key] if key in frame.columns else pd.Series([], dtype="float64",
                                                               index=pd.DatetimeIndex([], tz="UTC"))
    level = stuck_probe.case_level(series, case)
    width = stuck_probe.width_of(params)
    seasons_levelled = [e for e in _season_entries(params) if _has_levels(e)]
    season_levels = [v for e in seasons_levelled for v in e["levels"]]
    limit = params.get("limit_rest")
    entry: dict[str, Any] = {
        "channel": str(key),
        "binding_key": str(bound.binding_key),
        "quantity": None if quantity is None else str(quantity),
        "state": state,
        "no_binding": not _usable(row),
        "excuses_present": excuses,
        "clears_alone": None,
        "needed": None,
        "counts": None,
        "stored_rows": {m: int((stored_rows or {}).get(m, 0)) for m in MODES},
        "case_level": level,
        "level_at": {
            POOLED_DWELL: POOLED_DWELL in excuses and stuck_probe.at_dwell(level, params),
            SEASON_REST: SEASON_REST in excuses and _within(level, season_levels, width),
            LIMIT_REST: LIMIT_REST in excuses and _within(level, [limit.get("level")], width),
        },
        "limit_rest_parts": None if not isinstance(limit, Mapping) else {
            "always": limit.get("always") is True,
            "light": "light" in limit,
            "setpoint": "setpoint" in limit,
        },
        "seasons_with_levels": len(seasons_levelled),
        "seasons_capped": sum(1 for e in seasons_levelled if _valid_caps(e)),
        "hold_bands": None,
    }
    if not entry["no_binding"]:
        def in_window(p: Mapping[str, Any]) -> list[Any]:
            return stuck_probe.episodes_in_window(stuck_probe._detect(detector, bound, frame, p), lo, hi, end)

        none_eps = in_window(no_excuse(params))
        counts = {
            "stored": len(in_window(params)),
            "none": len(none_eps),
            "none_no_min": len(in_window(no_excuse_no_min(params))),
            "without": {e: len(in_window(without(params, e))) for e in excuses},
            "only": {e: len(in_window(only(params, e))) for e in excuses},
        }
        entry.update(
            counts=counts,
            clears_alone=[e for e in EXCUSES if e in excuses and counts["only"][e] == 0],
            needed=[e for e in EXCUSES if e in excuses and counts["without"][e] >= 1],
            hold_bands=stuck_probe.duration_bands(_hours(none_eps)),
        )
    entry["cleared_by"] = cleared_by(entry)
    return entry


# ---------------------------------------------------------------------------
# rule EC1 (ADR-101 section 11.15.3), exactly
# ---------------------------------------------------------------------------


def clean_rests(detector: Any, bound: Any, frame: pd.DataFrame, params: Mapping[str, Any],
                week_starts: Sequence[dt.datetime]) -> list[list[tuple[float, float]]]:
    """Per week start, the rests (frozen_level, duration_hours) of ``detect`` with the bare params on that week alone."""
    bare = stuck_probe.bare_params(params)
    out: list[list[tuple[float, float]]] = []
    for start in week_starts:
        rests: list[tuple[float, float]] = []
        for e in stuck_probe._detect(detector, bound, stuck_probe.week_frame(frame, start), bare):
            evidence = e.evidence or {}
            frozen_level = _finite(evidence.get("frozen_level"))
            hours = _finite(evidence.get("duration_hours"))
            if frozen_level is not None and hours is not None:
                rests.append((frozen_level, hours))
        out.append(rests)
    return out


def caps_of(values: Sequence[Any], rests_by_week: Sequence[Sequence[tuple[float, float]]],
            width: float | None) -> list[float | None]:
    """Per pooled value d, the largest duration_hours of the rests of all weeks within the width; None without one."""
    caps: list[float | None] = []
    for value in values:
        d = float(value)
        hours = [
            duration_hours
            for rests in rests_by_week
            for frozen_level, duration_hours in rests
            if width is not None and abs(frozen_level - d) <= width
        ]
        caps.append(max(hours) if hours else None)
    return caps


def capped_params(params: Mapping[str, Any], caps: Sequence[float | None]) -> dict[str, Any]:
    """The capped params of EC1: ``dwell_values`` empty, the pooled values and ``caps`` in the season block.

    ``ValueError`` whose first argument is the reason word (:data:`NO_POOLED`,
    :data:`NOT_REPRODUCED`, :data:`SEASON_UNCAPPED`, the first that applies) when it
    cannot be built.
    """
    values = _pooled(params)
    if not values:
        raise ValueError(NO_POOLED)
    if len(caps) != len(values) or any(c is None for c in caps):
        raise ValueError(NOT_REPRODUCED)
    if any(_has_levels(e) and not _valid_caps(e) for e in _season_entries(params)):
        raise ValueError(SEASON_UNCAPPED)
    pooled_caps = [float(c) for c in caps]  # type: ignore[arg-type]
    out = copy.deepcopy(dict(params))
    out["dwell_values"] = []
    stored = params.get(SEASON_BLOCK)
    if not (isinstance(stored, Mapping) and isinstance(stored.get("season_map"), Mapping)
            and isinstance(stored.get("seasons"), Mapping)):
        out[SEASON_BLOCK] = {
            "season_map": {str(m): ONE_SEASON for m in range(1, 13)},
            "seasons": {ONE_SEASON: {"levels": list(values), "max_rest_hours": list(pooled_caps)}},
        }
        return out
    block = copy.deepcopy(dict(stored))
    seasons = dict(block["seasons"])
    for name in dict.fromkeys(str(v) for v in stored["season_map"].values()):
        entry = seasons.get(name)
        new = dict(entry) if isinstance(entry, Mapping) else {}
        if _has_levels(entry):
            new["levels"] = list(entry["levels"]) + list(values)
            new["max_rest_hours"] = list(entry["max_rest_hours"]) + list(pooled_caps)
        else:
            new["levels"] = list(values)
            new["max_rest_hours"] = list(pooled_caps)
        seasons[name] = new
    block["seasons"] = seasons
    out[SEASON_BLOCK] = block
    return out


def build_cap(detector: Any, bound: Any, frame: pd.DataFrame, params: Mapping[str, Any],
              week_starts: Sequence[dt.datetime], *, stored_episodes: Sequence[Any] | None = None) -> dict[str, Any]:
    """EC1 for one binding: ``{built, reason, caps, capped, rests, values_without_rest}`` (HOLDS CAPS).

    ``stored_episodes``: the whole-frame ``detect`` episodes with the stored params, when the caller has them.
    """
    out: dict[str, Any] = {"built": False, "reason": None, "caps": None, "capped": None, "rests": None,
                           "values_without_rest": None}
    values = _pooled(params)
    if not values:
        out["reason"] = NO_POOLED
        return out
    rests = clean_rests(detector, bound, frame, params, week_starts)
    caps = caps_of(values, rests, stuck_probe.width_of(params))
    out.update(rests=rests, caps=caps, values_without_rest=sum(1 for c in caps if c is None))
    try:
        capped = capped_params(params, caps)
    except ValueError as exc:
        if not exc.args or exc.args[0] not in REASONS:
            raise
        out["reason"] = exc.args[0]
        return out
    # The control (part of the rule): caps that never bind give exactly the stored params' episodes.
    stored = list(stored_episodes) if stored_episodes is not None else stuck_probe._detect(detector, bound, frame, params)
    control = capped_params(params, [math.inf] * len(values))
    if [_span(e) for e in stuck_probe._detect(detector, bound, frame, control)] != [_span(e) for e in stored]:
        out["reason"] = TRANSPORT
        return out
    out.update(built=True, capped=capped)
    return out


def fold_counts(detector: Any, bound: Any, frame: pd.DataFrame, params: Mapping[str, Any],
                week_starts: Sequence[dt.datetime],
                rests_by_week: Sequence[Sequence[tuple[float, float]]]) -> list[dict[str, Any]]:
    """Per week W: ``{start, stored, fold}``, fold with the caps of the other weeks only (0.0 without a rest there)."""
    values = _pooled(params)
    width = stuck_probe.width_of(params)
    out: list[dict[str, Any]] = []
    for i, start in enumerate(week_starts):
        others = [r for j, r in enumerate(rests_by_week) if j != i]
        caps = [0.0 if c is None else c for c in caps_of(values, others, width)]
        fold_params = capped_params(params, caps)
        wf = stuck_probe.week_frame(frame, start)
        out.append({
            "start": start,
            "stored": len(stuck_probe._detect(detector, bound, wf, params)),
            "fold": len(stuck_probe._detect(detector, bound, wf, fold_params)),
        })
    return out


def classify_episodes(stored: Sequence[Any], capped: Sequence[Any], file_end: Any) -> dict[str, list[Any]]:
    """The capped episodes that are new, grown or joined, and the stored ones no capped episode covers (by overlap)."""
    end = _utc(file_end)
    s_spans = [_closed(e, end) for e in stored]
    out: dict[str, list[Any]] = {"new": [], "grown": [], "joined": [], "stored_not_covered": []}
    for e in capped:
        c = _closed(e, end)
        hit = [i for i, s in enumerate(s_spans) if _overlap(c, s)]
        if not hit:
            out["new"].append(e)
        elif len(hit) == 1:
            if _span(e) != _span(stored[hit[0]]):
                out["grown"].append(e)
        else:
            out["joined"].append(e)
    c_spans = [_closed(e, end) for e in capped]
    out["stored_not_covered"] = [e for e, s in zip(stored, s_spans) if not any(_overlap(c, s) for c in c_spans)]
    return out


# ---------------------------------------------------------------------------
# one binding, one upload (pure but for the detector; runs in a thread)
# ---------------------------------------------------------------------------


def normalise(episode: Any, channel: str, state: str | None, file_end: Any) -> dict[str, Any]:
    """A detect episode as a normalised ``site_detector_episodes`` episode of ADR-102 section 4.3."""
    from tests.research.control_set import episodes

    end = _utc(stuck_probe._episode_end(episode, _utc(file_end)))
    return {
        "channels": [str(channel)],
        "start": _utc(episode.onset).isoformat(),
        "end": end.isoformat(),
        "sources": [DETECTOR_ID],
        "table": episodes.TABLE_SITE,
        "mode": "alert" if state == "alerting" else "shadow",
        "ongoing": bool(episode.ongoing),
    }


def analyse_binding(
    detector: Any,
    bound: Any,
    frame: pd.DataFrame,
    *,
    row: Mapping[str, Any] | None,
    quantity: str | None,
    stored_rows: int,
    file_start: Any,
    file_end: Any,
) -> dict[str, Any]:
    """The raw result of one ``stuck_tolerant`` binding of an upload (HOLDS CAPS AND TIMESTAMPS).

    ``row``: the binding's stored ``state``, ``params`` and ``budget`` (None without a row);
    ``stored_rows``: its ``site_detector_episodes`` rows, a count.
    """
    from tests.research.control_set import episodes

    key = str(bound.channels[0])
    params = (row or {}).get("params")
    params = params if isinstance(params, Mapping) else None
    state = None if row is None or row.get("state") is None else str(row["state"])
    origin = episodes.week_origin(file_start)
    budget = copy.deepcopy((row or {}).get("budget"))
    usable = _usable(row)
    out: dict[str, Any] = {
        "channel": key,
        "binding_key": str(bound.binding_key),
        "quantity": None if quantity is None else str(quantity),
        "state": state,
        "usable": usable,
        "excuses_present": present(params) if params is not None else None,
        "pooled_values": len(_pooled(params)) if params is not None else None,
        "built": None,
        "reason": None,
        "values_without_rest": None,
        "caps": None,
        "weeks": episodes.calibration_weeks(budget, origin) if row is not None else None,
        "stored_rows": int(stored_rows),
        "detect_stored": None,
        "detect_capped": None,
        "new": None,
        "grown": None,
        "joined": None,
        "stored_not_covered": None,
        "new_hours": None,
        "clean_weeks": None,
        "budget_met": None,
        "episodes_stored": [],
        "episodes_capped": None,
    }
    if not usable or params is None:
        return out
    stored = stuck_probe._detect(detector, bound, frame, params)
    starts = stuck_probe._week_starts(budget)
    cap = build_cap(detector, bound, frame, params, starts, stored_episodes=stored)
    out.update(
        built=bool(cap["built"]),
        reason=cap["reason"],
        values_without_rest=cap["values_without_rest"],
        caps=cap["caps"],
        detect_stored=len(stored),
        episodes_stored=[normalise(e, key, state, file_end) for e in stored],
    )
    if not cap["built"]:
        return out
    capped = stuck_probe._detect(detector, bound, frame, cap["capped"])
    kinds = classify_episodes(stored, capped, file_end)
    folds = fold_counts(detector, bound, frame, params, starts, cap["rests"])
    fold_list = [int(f["fold"]) for f in folds]
    if folds:
        from src.models.site_detection.budget import budget_stats, meets_budget

        budget_met: bool | None = bool(meets_budget(budget_stats(fold_list)))
    else:
        budget_met = None
    out.update(
        detect_capped=len(capped),
        new=len(kinds["new"]),
        grown=len(kinds["grown"]),
        joined=len(kinds["joined"]),
        stored_not_covered=len(kinds["stored_not_covered"]),
        new_hours=_hours(kinds["new"]),
        clean_weeks=[
            {"week": None if origin is None else int(episodes.week_index(origin, f["start"])),
             "stored": int(f["stored"]), "fold": int(f["fold"])}
            for f in folds
        ],
        budget_met=budget_met,
        episodes_capped=[normalise(e, key, state, file_end) for e in capped],
    )
    return out


def analyse_upload(
    detector: Any,
    bounds: Sequence[Any],
    rows: Mapping[str, Mapping[str, Any]],
    episode_rows: Sequence[Any],
    quantity_of: Mapping[str, str],
    frame: pd.DataFrame,
    cases: Sequence[Mapping[str, Any]],
    file_start: Any,
    file_end: Any,
) -> dict[str, Any]:
    """``{'bindings': [...], 'target': [...]}`` of one upload (raw: holds levels, caps and timestamps)."""
    end = _utc(file_end)
    ordered = sorted(bounds, key=lambda b: (str(b.channels[0]), str(b.binding_key)))
    bindings: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for bound in ordered:
        key = str(bound.binding_key)
        raw = analyse_binding(
            detector, bound, frame, row=rows.get(key), quantity=quantity_of.get(str(bound.channels[0])),
            stored_rows=sum(1 for r in episode_rows if str(r.binding_key) == key),
            file_start=file_start, file_end=file_end,
        )
        bindings.append(raw)
        by_key[key] = raw
    target: list[dict[str, Any]] = []
    case = next((c for c in cases if c.get("id") == TARGET_ID), None)
    if case is not None:
        lo, hi = score._window(case)
        wanted = {str(c) for c in case["expected"].get("channels") or []}
        for bound in ordered:
            if str(bound.channels[0]) not in wanted:
                continue
            key = str(bound.binding_key)
            entry = target_entry(
                detector, bound, frame, case=case, row=rows.get(key), quantity=quantity_of.get(str(bound.channels[0])),
                file_end=end, stored_rows=stuck_probe.count_stored_rows(episode_rows, key, lo, hi, end),
            )
            raw = by_key[key]
            capped = raw["episodes_capped"]
            entry.update(
                cap_built=raw["built"],
                cap_reason=raw["reason"],
                cap_in_window=None if capped is None else sum(
                    1 for e in capped if stuck_probe.overlaps_window(e["start"], e["end"], lo, hi)),
            )
            target.append(entry)
    return {"bindings": bindings, "target": target}


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> {'bindings': [...], 'target': [...]}`` for ``episodes.run_upload(..., probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio
    from types import SimpleNamespace

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings, plan_detector
    from src.db.models import SiteDetector, SiteDetectorEpisode
    from src.models.site_detection.contracts import Bound
    from tests.research.control_set import episodes

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = stuck_probe.stuck_detector()
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    if file_start is None or file_end is None:
        return {"bindings": [], "target": []}
    inventory = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    quantity_of = {str(b.channel_key): str(b.quantity) for b in inventory}
    plan = await plan_detector(detector, inventory)
    bounds = [e for e in plan if isinstance(e, Bound) and e.channels]
    rows = {
        str(r.binding_key): {"state": r.state, "params": copy.deepcopy(r.params), "budget": copy.deepcopy(r.budget)}
        for r in (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == DETECTOR_ID,
        ))).scalars().all()
    }
    episode_rows = [
        SimpleNamespace(binding_key=r.binding_key, mode=r.mode, onset_ts=r.onset_ts, end_ts=r.end_ts,
                        is_ongoing=r.is_ongoing)
        for r in (await db.execute(select(SiteDetectorEpisode).where(
            SiteDetectorEpisode.tenant_id == tenant, SiteDetectorEpisode.greenhouse_id == gh,
            SiteDetectorEpisode.detector_id == DETECTOR_ID,
        ))).scalars().all()
    ]
    usable = [b for b in bounds if _usable(rows.get(str(b.binding_key)))]
    columns = list(dict.fromkeys(c for b in usable for c in [*b.channels, *(b.context_channels or ())]))
    if columns:
        frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                         until=file_end + _TICK, channel_keys=columns)
    else:
        frame = pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC"))
    return await asyncio.to_thread(analyse_upload, detector, bounds, rows, episode_rows, quantity_of, frame, cases,
                                   file_start, file_end)


# ---------------------------------------------------------------------------
# the two uploads
# ---------------------------------------------------------------------------


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """The real upload, then the generated upload, each with the probe; the raw result (holds levels, timestamps)."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    # (a) as run.run_arm: cases and types, validated
    schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    tenant = Path(tenant_csv)
    frame = corpus.read_raw_csv(tenant)
    channel_keys = sorted(corpus.channel_columns(frame))
    # (b) the real upload
    real = episodes.run_upload(tenant, calibration=True, probe=make_probe(cases))
    # (c) the generated upload, after the real one
    injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
    del frame
    gen = episodes.run_upload_frame(injected, calibration=True, probe=make_probe(cases))
    del injected

    def upload(result: Mapping[str, Any]) -> dict[str, Any]:
        return {"episodes": list(result["episodes"]), "file_start": result["meta"].get("file_start"),
                "file_end": result["meta"].get("file_end"), "probe": result.get("probe")}

    return {"uploads": {REAL: upload(real), GENERATED: upload(gen)}, "channel_keys": channel_keys,
            "injection": {str(k): dict(v) for k, v in injection.items()}}


# ---------------------------------------------------------------------------
# the arms and their scores (pure)
# ---------------------------------------------------------------------------


def replace_episodes(stored_episodes: Sequence[Mapping[str, Any]],
                     per_binding: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The stored episodes without the ``stuck_tolerant`` site rows of the channels of ``per_binding``, plus its episodes.

    ``per_binding``: bound channel of a usable binding -> that binding's detect episodes (normalised).
    """
    from tests.research.control_set import episodes

    channels = {str(c) for c in per_binding}
    kept = [
        dict(e) for e in stored_episodes
        if not (e.get("table") == episodes.TABLE_SITE and list(e.get("sources") or []) == [DETECTOR_ID]
                and len(e.get("channels") or []) == 1 and str(e["channels"][0]) in channels)
    ]
    return kept + [dict(e) for c in per_binding for e in per_binding[c]]


def arm_episodes(upload: Mapping[str, Any], arm: str, target_quantities: Sequence[str]) -> list[dict[str, Any]]:
    """The episodes of ``upload`` in ``arm`` (:data:`ARMS`)."""
    if arm not in ARMS:
        raise KeyError(f"no arm {arm!r}; the arms are {list(ARMS)}")
    stored = list(upload.get("episodes") or [])
    if arm == ARM_STORED:
        return [dict(e) for e in stored]
    per_binding: dict[str, list[dict[str, Any]]] = {}
    for b in ((upload.get("probe") or {}).get("bindings") or []):
        if not b.get("usable"):
            continue
        capped = b.get("built") is True and (
            arm == ARM_CAP_ALL or (arm == ARM_CAP_QUANTITY and b.get("quantity") in target_quantities))
        chosen = b.get("episodes_capped") if capped else b.get("episodes_stored")
        per_binding.setdefault(str(b["channel"]), []).extend(chosen or [])
    return replace_episodes(stored, per_binding)


def score_arm(cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
              episodes_by_upload: Mapping[str, Sequence[Mapping[str, Any]]],
              uploads: Mapping[str, Mapping[str, Any]], errors: Mapping[str, str]) -> dict[str, Any]:
    """The cases scored as ``run.run_arm`` steps (e) and (f): each kind on its own upload, merged."""
    parts = []
    for kind in UPLOADS:
        up = uploads[kind]
        parts.append(score.score_cases([c for c in cases if c["kind"] == kind], episodes_by_upload[kind], types,
                                       file_start=up["file_start"], file_end=up["file_end"], errors=errors))
    return run._merge([c["id"] for c in cases], parts)


def rows_lost_of(cases: Sequence[Mapping[str, Any]], arm: str) -> list[str]:
    """Signal cases passing in detect_stored with a stuck_tolerant row there and none in ``arm`` (sorted ids)."""
    return sorted(
        str(c["id"]) for c in cases
        if c["expected"] != "0" and c["result"][ARM_DETECT_STORED] == score.PASS
        and c["stuck"][ARM_DETECT_STORED] >= 1 and c["stuck"][arm] == 0
    )


def silent_gain_of(cases: Sequence[Mapping[str, Any]], arm: str) -> list[str]:
    """Silent cases without a stuck_tolerant row in detect_stored that have one in ``arm`` (sorted ids)."""
    return sorted(
        str(c["id"]) for c in cases
        if c["expected"] == "0" and c["stuck"][ARM_DETECT_STORED] == 0 and c["stuck"][arm] >= 1
    )


def verdict_of(report: Mapping[str, Any], *, probes_complete: bool = True) -> str:
    """One word of :data:`VERDICTS`, the first that applies (ADR-101 section 11.15.4)."""
    target = next((c for c in report.get("cases") or [] if c.get("id") == TARGET_ID), None)
    if not probes_complete or (target is not None and target["result"].get(ARM_STORED) == score.ERROR):
        return "not_run"
    entries = list(report.get("target_bindings") or [])
    if not entries or all(e.get("cleared_by") == NO_BINDING for e in entries):
        return "no_binding"
    scores = report["scores"]
    if scores[ARM_DETECT_STORED]["differs"]:
        return "not_comparable"
    if target is not None and target["result"].get(ARM_STORED) == score.PASS:
        return "found_today"
    if not any(e.get("cleared_by") in EXCUSE_WORDS for e in entries):
        return "no_excuse"
    if (not any(POOLED_DWELL in (e.get("clears_alone") or []) for e in entries)
            and not any(e.get("cleared_by") == JOINT for e in entries)):
        return "other_excuse"
    if not any(e.get("cap_built") is True for e in entries):
        return "not_built"
    if TARGET_ID not in scores[ARM_CAP_QUANTITY]["gained"]:
        return "no_gain"
    if scores[ARM_CAP_QUANTITY]["lost"]:
        return "lost_case"
    if report["rows_lost"][ARM_CAP_QUANTITY]:
        return "row_lost"
    if report["silent_gain"][ARM_CAP_QUANTITY]:
        return "silent_gain"
    if scores[ARM_CAP_ALL]["lost"] or report["rows_lost"][ARM_CAP_ALL] or report["silent_gain"][ARM_CAP_ALL]:
        return "go_quantity"
    return "go"


# ---------------------------------------------------------------------------
# the report (pure but for the commit; counts only)
# ---------------------------------------------------------------------------


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    return int(value)


def _bool_or_none(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _report_target(raw: Mapping[str, Any]) -> dict[str, Any]:
    counts = raw.get("counts")
    return {
        "channel": str(raw["channel"]),
        "quantity": raw.get("quantity"),
        "state": raw.get("state"),
        "cleared_by": str(raw["cleared_by"]),
        "excuses_present": list(raw.get("excuses_present") or []),
        "clears_alone": None if raw.get("clears_alone") is None else list(raw["clears_alone"]),
        "needed": None if raw.get("needed") is None else list(raw["needed"]),
        "counts": None if counts is None else {
            "stored": int(counts["stored"]), "none": int(counts["none"]), "none_no_min": int(counts["none_no_min"]),
            "without": {str(k): int(v) for k, v in counts["without"].items()},
            "only": {str(k): int(v) for k, v in counts["only"].items()},
        },
        "stored_rows": {m: int((raw.get("stored_rows") or {}).get(m, 0)) for m in MODES},
        "level_at": {str(k): bool(v) for k, v in (raw.get("level_at") or {}).items()},
        "limit_rest_parts": None if raw.get("limit_rest_parts") is None else {
            str(k): bool(v) for k, v in raw["limit_rest_parts"].items()},
        "seasons_with_levels": _int_or_none(raw.get("seasons_with_levels")),
        "seasons_capped": _int_or_none(raw.get("seasons_capped")),
        "hold_bands": None if raw.get("hold_bands") is None else {
            str(k): int(v) for k, v in raw["hold_bands"].items()},
        "cap_built": _bool_or_none(raw.get("cap_built")),
        "cap_reason": raw.get("cap_reason"),
        "cap_in_window": _int_or_none(raw.get("cap_in_window")),
    }


def _report_binding(raw: Mapping[str, Any], target_quantities: Sequence[str]) -> dict[str, Any]:
    built = raw.get("built") is True
    return {
        "channel": str(raw["channel"]),
        "quantity": raw.get("quantity"),
        "state": raw.get("state"),
        "usable": bool(raw.get("usable")),
        "in_quantity_scope": raw.get("quantity") is not None and raw.get("quantity") in target_quantities,
        "excuses_present": None if raw.get("excuses_present") is None else list(raw["excuses_present"]),
        "pooled_values": _int_or_none(raw.get("pooled_values")),
        "built": _bool_or_none(raw.get("built")),
        "reason": raw.get("reason"),
        "values_without_rest": _int_or_none(raw.get("values_without_rest")),
        "cap_bands": stuck_probe.duration_bands(raw.get("caps") or []) if built else None,
        "weeks": None if raw.get("weeks") is None else [int(w) for w in raw["weeks"]],
        "stored_rows": _int_or_none(raw.get("stored_rows")),
        "detect_stored": _int_or_none(raw.get("detect_stored")),
        "detect_capped": _int_or_none(raw.get("detect_capped")),
        "new": _int_or_none(raw.get("new")),
        "grown": _int_or_none(raw.get("grown")),
        "joined": _int_or_none(raw.get("joined")),
        "stored_not_covered": _int_or_none(raw.get("stored_not_covered")),
        "new_bands": stuck_probe.duration_bands(raw.get("new_hours") or []) if built else None,
        "clean_weeks": None if raw.get("clean_weeks") is None else [
            {"week": _int_or_none(w.get("week")), "stored": int(w["stored"]), "fold": int(w["fold"])}
            for w in raw["clean_weeks"]],
        "budget_met": _bool_or_none(raw.get("budget_met")),
    }


def _stuck_by_channel(case: Mapping[str, Any], result: str, episodes: Sequence[Mapping[str, Any]],
                      types: Mapping[str, Any]) -> dict[str, int]:
    if result == score.ERROR:
        return {}
    counts: Counter[str] = Counter(
        str(ch) for e in episodes if DETECTOR_ID in (e.get("sources") or []) and score.matches(case, e, types)
        for ch in e.get("channels") or []
    )
    return dict(sorted(counts.items()))


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``score._check_value``)."""
    score._check_value(dict(report), "$")


def build_report(cases_path: str | Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report of the raw result of :func:`measure`; checked before it is returned."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])
    uploads = raw["uploads"]
    probes = {kind: (uploads.get(kind) or {}).get("probe") for kind in UPLOADS}
    probes_complete = all(isinstance(p, Mapping) for p in probes.values())
    target_raw = list((probes[GENERATED] or {}).get("target") or [])
    target_quantities = sorted({str(t["quantity"]) for t in target_raw
                                if not t.get("no_binding") and t.get("quantity") is not None})

    errors = run._case_errors(cases, set(raw.get("channel_keys") or []), raw.get("injection") or {})
    arm_eps = {arm: {kind: arm_episodes(uploads[kind], arm, target_quantities) for kind in UPLOADS}
               for arm in ARMS}
    merged = {arm: score_arm(cases, types, arm_eps[arm], uploads, errors) for arm in ARMS}
    by_id = {arm: {c["id"]: c for c in merged[arm]["cases"]} for arm in ARMS}

    case_entries: list[dict[str, Any]] = []
    for case in cases:
        cid = case["id"]
        result = {arm: by_id[arm][cid]["result"] for arm in ARMS}
        case_entries.append({
            "id": cid,
            "kind": case["kind"],
            "expected": case["expected"]["episodes"],
            "result": result,
            "stuck": {arm: int(by_id[arm][cid]["matched_by_source"].get(DETECTOR_ID, 0)) for arm in ARMS},
            "stuck_by_channel": {
                arm: _stuck_by_channel(case, result[arm], arm_eps[arm][case["kind"]], types)
                for arm in (ARM_DETECT_STORED, ARM_CAP_ALL)
            },
        })

    differs = sorted(c["id"] for c in case_entries if c["result"][ARM_DETECT_STORED] != c["result"][ARM_STORED])
    scores: dict[str, Any] = {
        ARM_STORED: dict(merged[ARM_STORED]["total"]),
        ARM_DETECT_STORED: {**merged[ARM_DETECT_STORED]["total"], "differs": differs},
    }
    for arm in CAP_ARMS:
        cmp = leave_one_out.compare(merged[ARM_DETECT_STORED], merged[arm])
        scores[arm] = {"passed": cmp["passed"], "cases": cmp["cases"], "gained": list(cmp["gained"]),
                       "lost": list(cmp["lost"])}

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "target": TARGET_ID,
        "quantities": target_quantities,
        "target_bindings": [_report_target(t) for t in target_raw],
        "scores": scores,
        "bindings": {
            kind: [_report_binding(b, target_quantities) for b in ((probes[kind] or {}).get("bindings") or [])]
            for kind in UPLOADS
        },
        "cases": case_entries,
        "rows_lost": {arm: rows_lost_of(case_entries, arm) for arm in CAP_ARMS},
        "silent_gain": {arm: silent_gain_of(case_entries, arm) for arm in CAP_ARMS},
    }
    report["verdict"] = verdict_of(report, probes_complete=probes_complete)
    check_counts_only(report)
    return report


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


def _ids(values: Sequence[Any] | None) -> str:
    if values is None:
        return "null"
    return ",".join(str(v) for v in values) if values else "-"


def _pairs(values: Mapping[str, Any] | None) -> str:
    if values is None:
        return "null"
    return ",".join(f"{k}:{v}" for k, v in values.items()) if values else "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The head line, one ``target`` line per part A entry, ``binding``, ``clean_week`` and ``case`` lines."""
    s = report["scores"]
    lines = [
        f"excuse probe: verdict={report['verdict']} rule={report['rule']} target={report['target']} "
        f"stored={s['stored']['passed']}/{s['stored']['cases']} "
        f"detect_stored={s['detect_stored']['passed']}/{s['detect_stored']['cases']} "
        f"cap_quantity={s['cap_quantity']['passed']}/{s['cap_quantity']['cases']} "
        f"cap_all={s['cap_all']['passed']}/{s['cap_all']['cases']} differs={_ids(s['detect_stored']['differs'])} "
        f"cap_quantity_gained={_ids(s['cap_quantity']['gained'])} cap_quantity_lost={_ids(s['cap_quantity']['lost'])} "
        f"cap_all_gained={_ids(s['cap_all']['gained'])} cap_all_lost={_ids(s['cap_all']['lost'])} "
        f"rows_lost_cap_quantity={_ids(report['rows_lost']['cap_quantity'])} "
        f"rows_lost_cap_all={_ids(report['rows_lost']['cap_all'])} "
        f"silent_gain_cap_quantity={_ids(report['silent_gain']['cap_quantity'])} "
        f"silent_gain_cap_all={_ids(report['silent_gain']['cap_all'])} quantities={_ids(report['quantities'])}"
    ]
    for t in report["target_bindings"]:
        c = t["counts"] or {}
        lines.append(
            f"target {t['cleared_by']} {t['channel']}: quantity={t['quantity']} state={t['state']} "
            f"excuses_present={_ids(t['excuses_present'])} clears_alone={_ids(t['clears_alone'])} "
            f"needed={_ids(t['needed'])} stored={c.get('stored')} none={c.get('none')} "
            f"none_no_min={c.get('none_no_min')} without={_pairs(c.get('without'))} only={_pairs(c.get('only'))} "
            f"stored_rows={_pairs(t['stored_rows'])} level_at={_pairs(t['level_at'])} "
            f"limit_rest_parts={_pairs(t['limit_rest_parts'])} seasons_with_levels={t['seasons_with_levels']} "
            f"seasons_capped={t['seasons_capped']} hold_bands={_pairs(t['hold_bands'])} "
            f"cap_built={t['cap_built']} cap_reason={t['cap_reason']} cap_in_window={t['cap_in_window']}"
        )
    for kind in UPLOADS:
        for b in report["bindings"][kind]:
            lines.append(
                f"binding {kind} {b['channel']}: quantity={b['quantity']} state={b['state']} usable={b['usable']} "
                f"in_quantity_scope={b['in_quantity_scope']} excuses_present={_ids(b['excuses_present'])} "
                f"pooled_values={b['pooled_values']} built={b['built']} reason={b['reason']} "
                f"values_without_rest={b['values_without_rest']} cap_bands={_pairs(b['cap_bands'])} "
                f"weeks={_ids(b['weeks'])} stored_rows={b['stored_rows']} detect_stored={b['detect_stored']} "
                f"detect_capped={b['detect_capped']} new={b['new']} grown={b['grown']} joined={b['joined']} "
                f"stored_not_covered={b['stored_not_covered']} new_bands={_pairs(b['new_bands'])} "
                f"budget_met={b['budget_met']}"
            )
            for w in b["clean_weeks"] or []:
                lines.append(f"clean_week {kind} {b['channel']}: week={w['week']} stored={w['stored']} "
                             f"fold={w['fold']}")
    for c in report["cases"]:
        lines.append(
            f"case {c['id']}: kind={c['kind']} expected={c['expected']} result={_pairs(c['result'])} "
            f"stuck={_pairs(c['stuck'])} stuck_detect_stored={_pairs(c['stuck_by_channel']['detect_stored'])} "
            f"stuck_cap_all={_pairs(c['stuck_by_channel']['cap_all'])}"
        )
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    args = parser.parse_args(argv)
    if args.out_dir is None:
        parser.error("--out-dir is required")

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the excuse probe report")
        work = run.refuse_inside_repository(out_dir / WORK_DIR_NAME, "the excuse probe's raw result")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    raw = measure(tenant, args.cases)
    work.mkdir(parents=True, exist_ok=True)
    (work / RAW_FILE).write_text(json.dumps(raw, indent=1, ensure_ascii=False, default=str) + "\n",
                                 encoding="utf-8")
    report = build_report(args.cases, raw)
    check_counts_only(report)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
