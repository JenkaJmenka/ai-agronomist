"""Probe of rule SL1 (slope and size of the canopy-minus-air residual, two adjacent hours) (ADR-101 section 11.11; T-SL-1).

Rule SL1 is applied in test code, as a filter on whole episodes, to the stored
``pair_air_canopy`` episodes of the scratch site of ONE real upload. Each episode is
labelled by the unchanged rules of ADR-047 D4, and the report says what SL1 would
keep and drop (ADR-101 sections 11.11.2 to 11.11.4). Counts only: no file under
``src/`` changes and no behaviour changes. Nothing of the rule is a parameter of this
module: :data:`WINDOW_MINUTES`, :data:`LAMBDA` and :data:`ROW` are the source rule's
numbers (ADR-101 section 11.11.2 D37, D38) and no function or command-line option
varies them.

Rule SL1, as fixed by ADR-101 section 11.11.3:

- binding = the ``Bound`` of the registered ``pair_air_canopy`` detector (planned by
  ``plan_detector`` on the bindings of ``load_channel_bindings``) that has a stored
  ``site_detectors`` row of that detector with the same binding key; with several,
  the one whose channels hold both expected channels of case R03 (their count is
  reported);
- residual ``r`` = ``detector.residual(bound, frame)`` on ONE frame of the bound's
  channels over the whole file; cadence = the median positive interval of its index;
- hour block = the finite samples of ``r`` in ``[H, H + 60 min)``, H a UTC clock
  hour; VALID when it holds at least ``RESIDUAL_RULE_MIN_WINDOW_FILL`` x
  (60 min / cadence) finite samples and at least two; ``slope(H)`` = the
  least-squares slope of ``r`` against time in minutes inside the block, ``end(H)`` =
  the block's last finite sample;
- clean weeks = the keys of ``budget['week_counts']`` of the stored row, each the
  frame ``[start, start + 7 days)`` cut by ``stuck_probe.week_frame``;
- clean tables = ``residual_rule.hour_scale`` of the clean weeks' slope series and of
  their end series (indexed by H, valid blocks only);
- ``z_slope``, ``z_end`` = ``residual_rule.standardise`` of the whole-file series by
  those tables; MET(H) = valid and ``|z_slope(H)| > LAMBDA`` and ``|z_end(H)| > LAMBDA``
  (strict);
- an episode ``[start, end]`` TOUCHES H when ``H <= end`` and ``H + 60 min > start``;
  it is KEPT when two adjacent hours H and H + 60 min both touch it and both are MET;
  else DROPPED with the first reason word that applies: ``no_valid_block``,
  ``size_never``, ``slope_never``, ``never_together``, ``not_in_a_row``;
- clean weeks, out of fold (D39): per clean week W the detector is calibrated by its
  public ``calibrate`` on the other weeks and detects by its public ``detect`` on W;
  ``before(W)`` = ``budget.episodes_per_week`` of those episodes for W (the count the
  runner stores); the z of W's blocks = ``residual_rule.out_of_fold_z`` (each week by
  the tables of the other weeks); ``after(W)`` = those episodes SL1 keeps with that z.

Labels (D40): ``real_data_check.measure_episodes`` and ``real_data_check.classify`` on
this run's stored rows, unchanged (rules P1 to P5); no limit, rule or measure is
redefined here. The probe only joins the label to its episode by the binding's
channels and the onset.

The verdict is one word, the first that applies: ``no_binding``, ``not_usable``,
``not_comparable``, ``no_labels``, ``true_lost``, ``lost_case``, ``no_gain``, ``go``.

The raw result HOLDS LEVELS (residuals, slopes, z values, scales and timestamps) and
never leaves the process; only the counts-only report is written and printed (ids,
names, counts, integer week numbers, booleans and band, label and reason words;
checked by :func:`check_counts_only` before it is returned). When SL1 cannot be
applied (``no_binding``, or ``not_usable``) every kept, dropped and after figure is
``None``: the rule was not run, which is not the same as 0.

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.slope_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports are
inside functions and limited to ``src.config`` (``RESIDUAL_RULE_MIN_WINDOW_FILL``,
``SITE_DETECTOR_MIN_CLEAN_WEEKS``), ``src.models.site_detection.residual_rule``
(``hour_scale``, ``standardise``, ``out_of_fold_z``),
``src.models.site_detection.budget`` (``episodes_per_week``, ``budget_stats``,
``meets_budget``), ``src.models.site_detection.registry``
(``registered_detectors``), ``src.models.site_detection.contracts`` (``Bound``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``,
``plan_detector``, ``load_site_context``), ``src.api.services.site_detection_data``
(``load_channel_frame``) and ``src.db.models`` (``SiteDetector``); plus
``tests.research.product.real_data_check`` and ``episodes`` of this package (both
import the product), imported inside functions too.

Cases: the case-wide keys (``cases``, ``cases_lost``, ``cases_gained``) read the cases
of kind ``real`` only: a generated case is scored on its own upload, never on this one.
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

from tests.research.control_set import pinned_probe, run, schema, score, setpoint_probe, stuck_probe

MODULE = "tests.research.control_set.slope_probe"
REPORT_FILE = "control_set_slope_probe.json"

# Rule SL1 (ADR-101 section 11.11.2 D37, D38): the source rule's numbers, not parameters.
RULE = "SL1"
DETECTOR_ID = "pair_air_canopy"
PAIR_CASE_ID = "R03"
WINDOW_MINUTES = 60
LAMBDA = 3.0
ROW = 2          # hours in a row
REAL = "real"

# Reason words of a dropped episode, in the order they are tested.
NO_VALID_BLOCK = "no_valid_block"
SIZE_NEVER = "size_never"
SLOPE_NEVER = "slope_never"
NEVER_TOGETHER = "never_together"
NOT_IN_A_ROW = "not_in_a_row"
REASONS: tuple[str, ...] = (NO_VALID_BLOCK, SIZE_NEVER, SLOPE_NEVER, NEVER_TOGETHER, NOT_IN_A_ROW)

# The label and rule-id words of ADR-047 D4 (real_data_check.VERDICTS and the ids of its PAIR_RULES; a test pins
# the equality). Vocabulary only: the rules themselves are only ever read from real_data_check.
LABELS: tuple[str, ...] = ("true", "false", "unclear")
TRUE = "true"
RULE_IDS: tuple[str, ...] = ("P1", "P2", "P3", "P4", "P5")

NO_BINDING = "no_binding"
NOT_USABLE = "not_usable"
NOT_COMPARABLE = "not_comparable"
NO_LABELS = "no_labels"
TRUE_LOST = "true_lost"
LOST_CASE = "lost_case"
NO_GAIN = "no_gain"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NOT_USABLE, NOT_COMPARABLE, NO_LABELS, TRUE_LOST, LOST_CASE, NO_GAIN, GO)

LENGTH_BANDS: tuple[str, ...] = pinned_probe.LENGTH_BANDS

WEEK = dt.timedelta(days=7)
_WINDOW = pd.Timedelta(minutes=WINDOW_MINUTES)
_MINUTE = pd.Timedelta(minutes=1)
_TICK = dt.timedelta(microseconds=1)
_COLUMNS = ("slope", "end", "valid")

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# rule SL1 (pure; product imports inside functions)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def _ts(value: Any) -> pd.Timestamp:
    return pd.Timestamp(score._ts(value))


def _series(values: Any) -> pd.Series:
    """``values`` as a float series on a sorted UTC index (a naive index is UTC)."""
    s = pd.Series(values)
    idx = pd.DatetimeIndex(s.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return pd.Series(np.asarray(s, dtype="float64"), index=idx).sort_index()


def cadence_of(residual: pd.Series) -> pd.Timedelta | None:
    """The median positive interval of the residual's index; None when it has none."""
    steps = np.diff(_series(residual).index.asi8)
    steps = steps[steps > 0]
    return None if steps.size == 0 else pd.Timedelta(float(np.median(steps)), unit="ns")


def _empty_blocks() -> pd.DataFrame:
    idx = pd.DatetimeIndex([], tz="UTC", name="hour")
    return pd.DataFrame({"slope": pd.Series([], dtype="float64"), "end": pd.Series([], dtype="float64"),
                         "valid": pd.Series([], dtype=bool)}, index=idx)


def hour_blocks(residual: pd.Series, *, cadence: pd.Timedelta | None = None) -> pd.DataFrame:
    """One row per UTC clock hour H from the residual's first hour to its last: ``slope``, ``end``, ``valid``.

    ``slope`` = the least-squares slope of the finite samples in ``[H, H + 60 min)`` against time in minutes (NaN
    below two samples); ``end`` = the block's last finite sample (NaN without one); ``valid`` = at least
    ``RESIDUAL_RULE_MIN_WINDOW_FILL`` x (60 min / cadence) finite samples and at least two. ``cadence`` defaults to
    :func:`cadence_of` the residual; the probe hands every clean week the whole file's cadence (rule SL1).
    """
    from src.config import RESIDUAL_RULE_MIN_WINDOW_FILL

    r = _series(residual)
    if r.empty:
        return _empty_blocks()
    if cadence is None:
        cadence = cadence_of(r)
    hours = r.index.floor(_WINDOW)
    full = pd.date_range(hours.min(), hours.max(), freq=_WINDOW, name="hour")
    values = r.to_numpy()
    ok = np.isfinite(values)
    t = np.asarray((r.index[ok] - hours[ok]) / _MINUTE, dtype="float64")
    v = values[ok]
    df = pd.DataFrame({"h": hours[ok], "t": t, "r": v, "tt": t * t, "tr": t * v})
    g = df.groupby("h", sort=True)
    n = g.size().astype("float64")
    st, sr, stt, s_tr = g["t"].sum(), g["r"].sum(), g["tt"].sum(), g["tr"].sum()
    den = n * stt - st * st
    slope = ((n * s_tr - st * sr) / den).where((n >= 2) & (den > 0))
    need = (RESIDUAL_RULE_MIN_WINDOW_FILL * (_WINDOW / cadence)
            if cadence is not None and cadence > pd.Timedelta(0) else float("inf"))
    valid = (n >= need) & (n >= 2)
    out = pd.DataFrame({"slope": slope, "end": g["r"].last(), "valid": valid}).reindex(full)
    out["slope"] = out["slope"].astype("float64")
    out["end"] = out["end"].astype("float64")
    out["valid"] = out["valid"].eq(True).astype(bool)      # an hour without a finite sample is not valid
    out.index.name = "hour"
    return out


def valid_series(blocks: pd.DataFrame, column: str) -> pd.Series:
    """Column ``slope`` or ``end`` of the valid blocks only, indexed by H."""
    return blocks.loc[blocks["valid"].to_numpy(dtype=bool), column].astype("float64")


def clean_tables(week_blocks: Mapping[Any, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """``residual_rule.hour_scale`` of the clean weeks' slope series and of their end series (valid blocks)."""
    from src.models.site_detection.residual_rule import hour_scale

    return (hour_scale({w: valid_series(b, "slope") for w, b in week_blocks.items()}),
            hour_scale({w: valid_series(b, "end") for w, b in week_blocks.items()}))


def facts_of(blocks: pd.DataFrame, z_slope: pd.Series, z_end: pd.Series) -> pd.DataFrame:
    """``valid``, ``z_slope`` and ``z_end`` per H of ``blocks`` (z NaN where none is given)."""
    return pd.DataFrame({"valid": blocks["valid"].to_numpy(dtype=bool),
                         "z_slope": _series(z_slope).reindex(blocks.index).to_numpy(dtype="float64"),
                         "z_end": _series(z_end).reindex(blocks.index).to_numpy(dtype="float64")},
                        index=blocks.index)


def whole_file_facts(blocks: pd.DataFrame, tables: tuple[pd.DataFrame, pd.DataFrame]) -> pd.DataFrame:
    """The whole file's valid blocks standardised by the clean tables (``residual_rule.standardise``)."""
    from src.models.site_detection.residual_rule import standardise

    slope_table, end_table = tables
    return facts_of(blocks, standardise(valid_series(blocks, "slope"), slope_table),
                    standardise(valid_series(blocks, "end"), end_table))


def out_of_fold_facts(week_blocks: Mapping[Any, pd.DataFrame]) -> dict[Any, pd.DataFrame]:
    """Each clean week's blocks with the z of ``residual_rule.out_of_fold_z`` (the tables of the other weeks).

    Only the weeks that hold a valid block enter ``out_of_fold_z`` (a week without one adds nothing to a table);
    such a week gets no z, so nothing in it is MET.
    """
    from src.models.site_detection.residual_rule import out_of_fold_z

    with_block = [w for w, b in week_blocks.items() if bool(b["valid"].any())]
    z_slope = out_of_fold_z({w: valid_series(week_blocks[w], "slope") for w in with_block})
    z_end = out_of_fold_z({w: valid_series(week_blocks[w], "end") for w in with_block})
    empty = pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))
    return {w: facts_of(b, z_slope.get(w, empty), z_end.get(w, empty)) for w, b in week_blocks.items()}


def met(z_slope: pd.Series, z_end: pd.Series, valid: pd.Series) -> pd.Series:
    """MET(H) = valid and ``|z_slope| > LAMBDA`` and ``|z_end| > LAMBDA`` (strict; a NaN z is not beyond)."""
    v = pd.Series(valid).astype(bool)
    zs = pd.Series(z_slope).reindex(v.index).to_numpy(dtype="float64")
    ze = pd.Series(z_end).reindex(v.index).to_numpy(dtype="float64")
    with np.errstate(invalid="ignore"):
        out = v.to_numpy() & (np.abs(zs) > LAMBDA) & (np.abs(ze) > LAMBDA)
    return pd.Series(out, index=v.index, dtype=bool)


def met_of(facts: pd.DataFrame) -> pd.Series:
    return met(facts["z_slope"], facts["z_end"], facts["valid"])


def keep(start: Any, end: Any, met_series: pd.Series, facts: pd.DataFrame) -> tuple[bool, str | None]:
    """``(True, None)`` when :data:`ROW` adjacent hours all touch ``[start, end]`` and all are MET; else
    ``(False, reason)`` with the first reason word that applies (see :data:`REASONS`)."""
    s, e = _ts(start), _ts(end)
    idx = pd.DatetimeIndex(met_series.index)
    touches = (idx <= e) & (idx + _WINDOW > s)
    touched = idx[touches]
    met_touched = np.asarray(met_series.to_numpy(dtype=bool)[touches], dtype=bool)
    met_hours = {pd.Timestamp(h) for h in touched[met_touched]}
    for h in met_hours:
        if all(h + k * _WINDOW in met_hours for k in range(1, ROW)):
            return True, None
    f = facts.reindex(touched)
    valid = f["valid"].fillna(False).to_numpy(dtype=bool)
    with np.errstate(invalid="ignore"):
        size = valid & (np.abs(f["z_end"].to_numpy(dtype="float64")) > LAMBDA)
        slope = valid & (np.abs(f["z_slope"].to_numpy(dtype="float64")) > LAMBDA)
    if not valid.any():
        return False, NO_VALID_BLOCK
    if not size.any():
        return False, SIZE_NEVER
    if not slope.any():
        return False, SLOPE_NEVER
    if not met_touched.any():
        return False, NEVER_TOGETHER
    return False, NOT_IN_A_ROW


# ---------------------------------------------------------------------------
# labels (ADR-047 D4, unchanged: real_data_check decides)
# ---------------------------------------------------------------------------


def labels_of(*, site_episodes: Sequence[Mapping[str, Any]], detector_rows: Sequence[Mapping[str, Any]],
              frame: pd.DataFrame | None, file_start: Any, file_end: Any,
              channels: Sequence[str]) -> list[dict[str, Any]]:
    """``{'onset', 'verdict', 'rule'}`` of every pair record on ``channels``.

    The records are ``real_data_check.measure_episodes(..., alerts=[], mapping={})`` of the rows
    ``read_site_episodes`` and ``read_detector_rows`` return; verdict and rule are the first two elements of
    ``real_data_check.classify(real_data_check.PAIR_ID, record['measures'])``.
    """
    from tests.research.product import real_data_check as rdc

    if not site_episodes or frame is None:
        return []
    records = rdc.measure_episodes(episodes=list(site_episodes), detector_rows=list(detector_rows), frame=frame,
                                   file_start=file_start, file_end=file_end, alerts=[], mapping={})
    out = []
    for rec in records:
        if rec["detector"] != rdc.PAIR_ID or [str(c) for c in rec["channels"]] != [str(c) for c in channels]:
            continue
        verdict, rule, _ = rdc.classify(rdc.PAIR_ID, rec["measures"])
        out.append({"onset": _ts(rec["onset"]), "verdict": str(verdict), "rule": str(rule)})
    return out


def attach_labels(episodes: Sequence[Mapping[str, Any]],
                  labels: Sequence[Mapping[str, Any]]) -> tuple[list[tuple[str, str] | None], int]:
    """Per episode its ``(verdict, rule)`` when exactly one label has its onset, else None; and the count of
    episodes without exactly one label (``label_mismatch``)."""
    out: list[tuple[str, str] | None] = []
    mismatch = 0
    for ep in episodes:
        onset = _ts(ep["start"])
        found = [lab for lab in labels if pd.Timestamp(lab["onset"]) == onset]
        if len(found) == 1:
            out.append((str(found[0]["verdict"]), str(found[0]["rule"])))
        else:
            out.append(None)
            mismatch += 1
    return out, mismatch


# ---------------------------------------------------------------------------
# the analysis of one binding (pure; runs in a thread)
# ---------------------------------------------------------------------------


def binding_episodes(stored: Sequence[Mapping[str, Any]], channels: Sequence[str]) -> list[dict[str, Any]]:
    """The stored episodes whose sources are ``[DETECTOR_ID]`` and whose channels are ``channels``."""
    want = [str(c) for c in channels]
    return [dict(e) for e in stored
            if list(e.get("sources") or []) == [DETECTOR_ID] and [str(c) for c in e.get("channels") or []] == want]


def stored_week_counts(budget: Any) -> dict[dt.datetime, int]:
    """``budget['week_counts']`` by parsed UTC week start (keys that do not parse are skipped)."""
    week_counts = budget.get("week_counts") if isinstance(budget, Mapping) else None
    out: dict[dt.datetime, int] = {}
    if not isinstance(week_counts, Mapping):
        return out
    for key, value in week_counts.items():
        try:
            out[_utc(dt.datetime.fromisoformat(str(key)))] = int(value)
        except (TypeError, ValueError):
            continue
    return out


def _episode_entry(e: Mapping[str, Any]) -> dict[str, Any]:
    return {"channels": [str(c) for c in e.get("channels") or []], "start": e["start"], "end": e["end"],
            "sources": [str(s) for s in e.get("sources") or []], "kept": None, "reason": None, "verdict": None,
            "rule": None}


def raw_base(*, channels: Sequence[str] | None = None, bindings: int = 0, file_start: Any = None,
             file_end: Any = None, stored: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The raw result of a probe that found no binding (rule SL1 not run)."""
    chans = [str(c) for c in channels or []]
    mine = binding_episodes(stored, chans) if chans else []
    return {
        "no_binding": True,
        "channels": chans,
        "bindings": int(bindings),
        "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
        "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
        "week_starts": [],
        "calibration_weeks": [],
        "params_usable": False,
        "params_seasonal": False,
        "params_regime": False,
        "weeks_with_valid_block": 0,
        "usable": False,
        "cadence": None,
        "blocks": _empty_blocks(),
        "facts": facts_of(_empty_blocks(), pd.Series([], dtype="float64"), pd.Series([], dtype="float64")),
        "tables": None,
        "episodes": [_episode_entry(e) for e in mine],
        "stored": [dict(e) for e in stored],
        "label_mismatch": len(mine),
        "labels_complete": False,
        "clean": [],
    }


def _columns(bound: Any, frame: pd.DataFrame) -> list[str]:
    wanted = dict.fromkeys([*bound.channels, *(getattr(bound, "context_channels", ()) or ())])
    return [c for c in wanted if c in frame.columns]


def analyse(frame: pd.DataFrame, *, detector: Any, bound: Any, params: Any, budget: Any, context: Any = None,
            stored: Sequence[Mapping[str, Any]] = (), labels: Sequence[Mapping[str, Any]] = (), file_start: Any,
            file_end: Any, bindings: int = 1) -> dict[str, Any]:
    """Rule SL1 on ``frame`` (the whole file, the bound's columns) for ``bound`` and its stored ``params`` and
    ``budget``; returns the raw result (HOLDS LEVELS).

    ``stored`` are all stored episodes (``episodes.read_episodes`` form); the binding's are those of
    :func:`binding_episodes`. ``labels`` come from :func:`labels_of`. ``detector`` is the registered
    ``pair_air_canopy`` kind: only its public ``residual``, ``calibrate`` (with ``context=``) and ``detect`` are
    called.
    """
    from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS
    from src.models.site_detection.budget import episodes_per_week
    from tests.research.control_set import episodes as episodes_mod

    raw = raw_base(channels=list(bound.channels) if bound is not None else None, bindings=bindings,
                   file_start=file_start, file_end=file_end, stored=stored)
    origin = episodes_mod.week_origin(file_start)
    counts = stored_week_counts(budget)
    starts = stuck_probe._week_starts(copy.deepcopy(budget))
    if bound is None or origin is None or _utc(file_end) is None or not starts:
        return raw
    p = params if isinstance(params, Mapping) else {}
    raw.update(no_binding=False, week_starts=starts,
               calibration_weeks=sorted({int(episodes_mod.week_index(origin, s)) for s in starts}),
               params_usable=p.get("usable") is True, params_seasonal="seasonal" in p, params_regime="regime" in p)

    view = frame[_columns(bound, frame)]
    r = detector.residual(bound, view)
    cadence = cadence_of(r)
    blocks = hour_blocks(r, cadence=cadence)
    frames = {pd.Timestamp(s): stuck_probe.week_frame(view, s) for s in starts}
    week_blocks = {w: hour_blocks(detector.residual(bound, f), cadence=cadence) for w, f in frames.items()}
    with_block = sum(1 for b in week_blocks.values() if bool(b["valid"].any()))
    usable = raw["params_usable"] and with_block >= SITE_DETECTOR_MIN_CLEAN_WEEKS
    raw.update(cadence=cadence, blocks=blocks, weeks_with_valid_block=with_block, usable=usable)

    mine = raw["episodes"]
    attached, mismatch = attach_labels(mine, labels)
    for entry, lab in zip(mine, attached, strict=True):
        if lab is not None:
            entry["verdict"], entry["rule"] = lab
    raw.update(label_mismatch=mismatch, labels_complete=mismatch == 0)

    fold_facts: dict[Any, pd.DataFrame] = {}
    if usable:
        tables = clean_tables(week_blocks)
        facts = whole_file_facts(blocks, tables)
        met_series = met_of(facts)
        raw.update(tables=tables, facts=facts)
        for entry in mine:
            entry["kept"], entry["reason"] = keep(entry["start"], entry["end"], met_series, facts)
        fold_facts = out_of_fold_facts(week_blocks)

    clean = []
    for w, f in frames.items():
        others = {k: v for k, v in frames.items() if k != w}
        fold_params = detector.calibrate(bound, others, context=context)
        fold = list(detector.detect(bound, f, fold_params))
        before = int(episodes_per_week(fold, [w])[0])
        after = None
        if usable:
            counted = [e for e in fold if w <= _ts(e.onset) < w + WEEK]
            wf = fold_facts[w]
            wm = met_of(wf)
            last = f.index[-1] if len(f.index) else w
            after = sum(1 for e in counted
                        if keep(e.onset, last if (e.ongoing or e.end is None) else e.end, wm, wf)[0])
        clean.append({"start": w.to_pydatetime(), "week": int(episodes_mod.week_index(origin, w)),
                      "stored": counts.get(_utc(w.to_pydatetime())), "before": before, "after": after})
    raw["clean"] = clean
    return raw


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def pair_detector() -> Any:
    """The registered detector whose ``detector_id`` is ``pair_air_canopy``."""
    from src.models.site_detection.registry import registered_detectors

    found = [d for d in registered_detectors() if getattr(d, "detector_id", None) == DETECTOR_ID]
    if not found:
        raise LookupError(f"no registered detector {DETECTOR_ID!r}")
    return found[0]


def _case_channels(cases: Sequence[Mapping[str, Any]], case_id: str = PAIR_CASE_ID) -> list[str]:
    for c in cases:
        if c.get("id") == case_id:
            return [str(k) for k in (c["expected"].get("channels") or [])]
    return []


def choose_binding(bounds: Sequence[Any], stored_keys: Sequence[str],
                   case_channels: Sequence[str]) -> tuple[Any | None, int]:
    """The bound of rule SL1 and the count of candidates (bounds with a stored row of the same binding key)."""
    keys = {str(k) for k in stored_keys}
    candidates = sorted((b for b in bounds if str(b.binding_key) in keys), key=lambda b: str(b.binding_key))
    chosen = candidates
    if len(candidates) > 1:
        want = {str(c) for c in case_channels}
        chosen = [b for b in candidates if want <= {str(c) for c in b.channels}]
    return (chosen[0] if chosen else None), len(candidates)


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


def _compute(frame: pd.DataFrame, label_inputs: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    labels = labels_of(**label_inputs)
    return analyse(frame, labels=labels, **kwargs)


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings, load_site_context, plan_detector
    from src.db.models import SiteDetector
    from src.models.site_detection.contracts import Bound
    from tests.research.control_set import episodes
    from tests.research.product import real_data_check as rdc

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = pair_detector()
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
    bound, n = choose_binding(bounds, list(rows), _case_channels(cases))
    stored = await episodes.read_episodes(db, tenant_id=tenant, greenhouse_id=gh, file_end=file_end)
    base = {"channels": None if bound is None else list(bound.channels), "bindings": n, "file_start": file_start,
            "file_end": file_end, "stored": stored}
    if bound is None or file_start is None or file_end is None:
        return raw_base(**base)
    row = rows[str(bound.binding_key)]
    if not stuck_probe._week_starts(copy.deepcopy(row["budget"])):
        return raw_base(**base)
    ctx = await load_site_context(db, tenant_id=tenant, greenhouse_id=gh, bindings=bindings)
    columns = list(dict.fromkeys([*bound.channels, *(bound.context_channels or ())]))
    frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                     until=file_end + _TICK, channel_keys=columns)

    # the label reads, as tests/research/product/run_real_data_check.py reads its tables
    scope = {"tenant_id": tenant, "greenhouse_id": gh}
    site_episodes = await rdc.read_site_episodes(db, **scope)
    detector_rows = await rdc.read_detector_rows(db, **scope)
    label_start, label_end, _ = await rdc.read_file_span(db, **scope)
    keys: dict[str, None] = {}
    for r in detector_rows:
        for c in r["channels"]:
            keys[str(c)] = None
    for e in site_episodes:
        for c in e["channels"]:
            keys[str(c)] = None
    label_frame = await load_channel_frame(
        db, **scope, since=label_start, until=label_end + _TICK, channel_keys=list(keys)
    ) if label_start is not None else None
    label_inputs = {"site_episodes": site_episodes, "detector_rows": detector_rows, "frame": label_frame,
                    "file_start": label_start, "file_end": label_end, "channels": list(bound.channels)}

    return await asyncio.to_thread(
        _compute, frame, label_inputs, detector=detector, bound=bound, params=row["params"], budget=row["budget"],
        context=ctx, stored=stored, file_start=file_start, file_end=file_end, bindings=n,
    )


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, usable: bool, clean_counts_agree: bool, labels_complete: bool, true_total: int,
               true_dropped: int, cases_lost: Sequence[str], clean_before_sum: int,
               clean_after_sum: int | None) -> str:
    """The first that applies: no_binding, not_usable, not_comparable, no_labels, true_lost, lost_case, no_gain,
    go."""
    if no_binding:
        return NO_BINDING
    if not usable:
        return NOT_USABLE
    if not clean_counts_agree or not labels_complete:
        return NOT_COMPARABLE
    if true_total == 0:
        return NO_LABELS
    if true_dropped > 0:
        return TRUE_LOST
    if cases_lost:
        return LOST_CASE
    if clean_after_sum is None or clean_after_sum >= clean_before_sum:
        return NO_GAIN
    return GO


def _key(e: Mapping[str, Any]) -> tuple[Any, ...]:
    return (tuple(str(s) for s in e.get("sources") or []), tuple(str(c) for c in e.get("channels") or []),
            _ts(e["start"]), _ts(e["end"]))


def without(stored: Sequence[Mapping[str, Any]], dropped: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """``stored`` without one entry per dropped episode (matched by sources, channels, start and end)."""
    left = Counter(_key(e) for e in dropped)
    out = []
    for e in stored:
        k = _key(e)
        if left[k] > 0:
            left[k] -= 1
            continue
        out.append(dict(e))
    return out


def _scored(case: Mapping[str, Any], eps: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
            raw: Mapping[str, Any]) -> dict[str, Any]:
    if raw.get("file_start") is None or raw.get("file_end") is None:
        return score.score_case(case, eps, types, file_start=None, file_end=None, error="no_file_span")
    return score.score_case(case, eps, types, file_start=raw["file_start"], file_end=raw["file_end"])


def _split(entries: Sequence[Mapping[str, Any]], applied: bool) -> dict[str, int | None]:
    if not applied:
        return {"kept": None, "dropped": None}
    return {"kept": sum(1 for e in entries if e["kept"] is True),
            "dropped": sum(1 for e in entries if e["kept"] is False)}


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], *,
                 set_version: Any, cases_sha256: str, commit: str) -> dict[str, Any]:
    """The counts-only report of a raw result; :func:`check_counts_only` runs before it is returned."""
    from src.models.site_detection.budget import budget_stats, meets_budget
    from tests.research.control_set import episodes as episodes_mod

    no_binding = bool(raw.get("no_binding"))
    usable = bool(raw.get("usable")) and not no_binding
    applied = usable
    channels = [str(c) for c in raw.get("channels") or []]
    origin = episodes_mod.week_origin(raw.get("file_start"))
    eps = sorted((dict(e) for e in raw.get("episodes") or []), key=lambda e: _ts(e["start"]))
    stored = [dict(e) for e in raw.get("stored") or []]
    clean = list(raw.get("clean") or [])
    starts = [_utc(s) for s in raw.get("week_starts") or []]

    def week_of(value: Any) -> int | None:
        return None if origin is None else int(episodes_mod.week_index(origin, value))

    by_label = {lab: _split([e for e in eps if e["verdict"] == lab], applied) for lab in LABELS}
    by_label_rule = {rid: sum(1 for e in eps if e["rule"] == rid) for rid in RULE_IDS}
    drop_reasons = {lab: {reason: sum(1 for e in eps if e["verdict"] == lab and e["kept"] is False
                                      and e["reason"] == reason) for reason in REASONS} for lab in LABELS}
    true_dropped = [{"week": week_of(e["start"]), "length": pinned_probe.length_band(e["start"], e["end"]),
                     "reason": str(e["reason"])}
                    for e in eps if applied and e["verdict"] == TRUE and e["kept"] is False]
    dropped = [e for e in eps if e["kept"] is False]
    after_stored = without(stored, dropped)

    case_entries = []
    lost: list[str] = []
    gained: list[str] = []
    for c in cases:
        if c.get("kind", REAL) != REAL:
            continue
        exp = c["expected"]
        before_s = _scored(c, stored, types, raw)
        after_s = _scored(c, after_stored, types, raw)
        if before_s["result"] == score.PASS and after_s["result"] == score.FAIL:
            lost.append(str(c["id"]))
        elif before_s["result"] == score.FAIL and after_s["result"] == score.PASS:
            gained.append(str(c["id"]))
        if not set(channels) & {str(k) for k in [*(exp.get("channels") or []), *(exp.get("silent_channels") or [])]}:
            continue
        hit = [e for e in eps if score.matches(c, e, types)]
        entry: dict[str, Any] = {"id": str(c["id"]), "expected": str(exp["episodes"]), "before": len(hit),
                                 **_split(hit, applied)}
        for lab in LABELS:
            split = _split([e for e in hit if e["verdict"] == lab], applied)
            entry[f"{lab}_kept"], entry[f"{lab}_dropped"] = split["kept"], split["dropped"]
        entry.update(result_before=str(before_s["result"]), result_after=str(after_s["result"]),
                     matched_before=int(before_s["matched"]), matched_after=int(after_s["matched"]))
        case_entries.append(entry)

    clean_weeks = [{"week": int(w["week"]), "stored": None if w["stored"] is None else int(w["stored"]),
                    "before": int(w["before"]),
                    "after": None if w["after"] is None else int(w["after"])} for w in clean]
    before_counts = [w["before"] for w in clean_weeks]
    after_counts = [w["after"] for w in clean_weeks]
    after_known = applied and all(a is not None for a in after_counts)
    clean_before_sum = int(sum(before_counts))
    clean_after_sum = int(sum(after_counts)) if after_known else None
    agree = bool(clean_weeks) and all(w["before"] == w["stored"] for w in clean_weeks)
    labels_complete = bool(raw.get("labels_complete")) and not no_binding

    calibration_weeks = [int(w) for w in raw.get("calibration_weeks") or []]
    weeks = []
    end = _utc(raw.get("file_end"))
    for w in range(0, week_of(end) + 1 if origin is not None and end is not None else 0):
        inside = [e for e in eps if week_of(e["start"]) == w]
        weeks.append({"week": w, "in_calibration": w in calibration_weeks, "before": len(inside),
                      "after": sum(1 for e in inside if e["kept"] is True) if applied else None})

    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(
            no_binding=no_binding, usable=usable, clean_counts_agree=agree, labels_complete=labels_complete,
            true_total=sum(1 for e in eps if e["verdict"] == TRUE),
            true_dropped=sum(1 for e in eps if e["verdict"] == TRUE and e["kept"] is False),
            cases_lost=lost, clean_before_sum=clean_before_sum, clean_after_sum=clean_after_sum),
        "channels": channels,
        "bindings": int(raw.get("bindings") or 0),
        "calibration_weeks": calibration_weeks,
        "usable": usable,
        "params_seasonal": bool(raw.get("params_seasonal")),
        "params_regime": bool(raw.get("params_regime")),
        "clean_counts_agree": agree,
        "labels_complete": labels_complete,
        "episodes": {"total": len(eps), **_split(eps, applied)},
        "by_label": by_label,
        "by_label_rule": by_label_rule,
        "drop_reasons": drop_reasons,
        "true_dropped": true_dropped,
        "episodes_starting_in_clean_weeks": sum(1 for e in eps if any(s <= _utc(e["start"]) < s + WEEK
                                                                       for s in starts)),
        "cases": case_entries,
        "cases_lost": sorted(lost),
        "cases_gained": sorted(gained),
        "clean_weeks": clean_weeks,
        "clean_before_sum": clean_before_sum,
        "clean_after_sum": clean_after_sum,
        "budget_met_before": bool(clean_weeks) and bool(meets_budget(budget_stats(before_counts))),
        "budget_met_after": after_known and bool(clean_weeks) and bool(meets_budget(budget_stats(after_counts))),
        "weeks": weeks,
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _pair(split: Mapping[str, Any]) -> str:
    return f"{split['kept']}/{split['dropped']}"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict and the rule; ``case``, ``true_dropped``, ``reasons``, ``clean_week`` and
    ``week`` lines."""
    e = report["episodes"]
    bl = report["by_label"]
    lines = [
        f"slope probe: verdict={report['verdict']} rule={report['rule']} episodes={e['total']} kept={e['kept']} "
        f"dropped={e['dropped']} true={_pair(bl['true'])} false={_pair(bl['false'])} "
        f"unclear={_pair(bl['unclear'])} clean_before_sum={report['clean_before_sum']} "
        f"clean_after_sum={report['clean_after_sum']} clean_counts_agree={report['clean_counts_agree']} "
        f"cases_lost={','.join(report['cases_lost']) or '-'} cases_gained={','.join(report['cases_gained']) or '-'} "
        f"labels_complete={report['labels_complete']} usable={report['usable']} "
        f"channels={','.join(report['channels']) or '-'} bindings={report['bindings']}"
    ]
    for c in report["cases"]:
        lines.append(f"case {c['id']} expected={c['expected']} before={c['before']} kept={c['kept']} "
                     f"dropped={c['dropped']} true={c['true_kept']}/{c['true_dropped']} "
                     f"false={c['false_kept']}/{c['false_dropped']} unclear={c['unclear_kept']}/{c['unclear_dropped']} "
                     f"result_before={c['result_before']} result_after={c['result_after']} "
                     f"matched_before={c['matched_before']} matched_after={c['matched_after']}")
    for t in report["true_dropped"]:
        lines.append(f"true_dropped week={t['week']} length={t['length']} reason={t['reason']}")
    for lab, reasons in report["drop_reasons"].items():
        lines.append(f"reasons {lab} " + " ".join(f"{k}={v}" for k, v in reasons.items()))
    for w in report["clean_weeks"]:
        lines.append(f"clean_week {w['week']} stored={w['stored']} before={w['before']} after={w['after']}")
    for w in report["weeks"]:
        lines.append(f"week {w['week']} in_calibration={w['in_calibration']} before={w['before']} after={w['after']}")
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the slope probe report")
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
