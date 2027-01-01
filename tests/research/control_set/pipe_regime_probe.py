"""Probe of rule RP1 (the level of each heating pipe above the air, normal per UTC hour of day and per heating regime,
demanded or not demanded) (ADR-101 sections 11.13.2, 11.13.3 D63 and 11.13.6; ADR-119; T-RN-2).

A MEASUREMENT on the scratch site of ONE real upload: it proposes no alert, changes no file under ``src/`` and no
behaviour, and writes only a counts-only report. Nothing of the rule is a parameter of this module: no function takes
a level, a margin, a lag, a window or a ``k`` from the command line or the environment, and no channel key is typed.

Rule RP1, exactly (ADR-101 section 11.13.6):

- pipes = every ``Bound`` of the registered ``stuck_tolerant`` detector (``plan_detector`` on
  ``load_channel_bindings``) that has a stored ``site_detectors`` row of that detector with the same binding key whose
  params hold a mapping ``heating_rest`` with a non-empty ``air``, a finite ``margin`` above 0 and at least one of
  ``setpoint`` and ``outdoor`` not None; sorted by binding key (:func:`pipes_of`). Each pipe is measured alone;
- frame of a pipe: ``load_channel_frame`` over the whole file for the pipe's channel and the ``air``, ``setpoint`` and
  ``outdoor`` keys of its ``heating_rest``; duplicated timestamps dropped (the first kept) before anything else;
- residual ``r = pipe - air`` on the air channel's index, NaN where either is not finite;
- regime of a sample (:func:`regime_of`; the per-sample definition of ADR-055 section 4.2,
  ``src/models/site_detection/stuck_tolerant.py:994-1004``, rewritten here because the product function is private):
  with air and setpoint finite, ``not_demanded`` when ``air - setpoint > margin``, else ``demanded``; else with air and
  outdoor finite, ``not_demanded`` when ``outdoor - air > margin``, else ``demanded``; else ``unknown``. The margin is
  the STORED one. A missing or all-NaN column is a source without data;
- clean weeks = the keys of ``budget['week_counts']`` of the pipe's stored row (``stuck_probe._week_starts``), each cut
  by ``stuck_probe.week_frame`` inside the engine;
- the engine frame (ADR-119 D3) = column ``r`` and ONE column :data:`DEMAND`: 1.0 where the regime is ``demanded``,
  0.0 where ``not_demanded``, NaN where ``unknown`` (:func:`demand_code`);
- arm ``hour`` = ``run_arm(data, week_starts, variables=())``; arm ``hour_demand`` =
  ``run_arm(data, week_starts, variables=(DEMAND,), given_sides=(DEMAND,))``: per UTC hour one split whose side
  ``high`` is the demanded samples and side ``low`` the not-demanded ones, made under the engine's weeks condition
  (each side holds finite clean residuals from at least ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` distinct clean weeks); an
  unknown sample stays in the hour's cell. Window, ``k``, detection and the out-of-fold count per clean week are the
  engine's, unchanged (D59). No cell is fitted in this module;
- place of an episode, by time only (closed spans; an ongoing one ends at the file's last timestamp; the expected
  period of a case is ``expected.period`` as written, WITHOUT the tolerance hours): ``in_event`` when it overlaps the
  expected period of case :data:`EVENT_CASE_ID`; else ``in_silent_case`` when it overlaps the expected period of a case
  of kind ``real`` whose ``expected.episodes`` is ``'0'`` and whose ``expected.channels`` hold the pipe's channel; else
  ``elsewhere``;
- sign of an episode: ``below`` when the mean of the finite z (``standardise_cells`` on the same engine frame and the
  arm's cells) whose index lies in the closed span is below 0, else ``above``.

No label: no rule of ADR-047 exists for a pipe band and none is written here.

The verdict is one word, read on the arm :data:`PRIMARY_ARM` over all pipes, the first that applies: ``no_binding``
(no pipe, no file span, or no pipe with a clean week), ``no_split`` (splits_made is 0 at every pipe), ``not_usable``
(the arm is unusable at every pipe), ``silent_case_hit`` (at some pipe an episode ``in_silent_case``), ``no_signal``
(at no pipe an episode ``in_event``), ``go``.

The raw result HOLDS LEVELS (residuals, readings, margins, cells, ``k`` and timestamps) and never leaves the process;
only the counts-only report is written and printed (ids, names, counts, integer week numbers, booleans and band,
place, sign, regime and verdict words; checked by :func:`check_counts_only` before it is returned). When the rule was
not run for an arm its figures are None, not 0.

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.pipe_regime_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports are inside functions and limited
to ``src.models.site_detection.registry`` (through ``stuck_probe.stuck_detector``),
``src.models.site_detection.contracts`` (``Bound``), ``src.models.site_detection.budget`` (``budget_stats``,
``meets_budget``: only for the report's ``budget_met``), ``src.api.services.site_detection_runner``
(``load_channel_bindings``, ``plan_detector``), ``src.api.services.site_detection_data`` (``load_channel_frame``) and
``src.db.models`` (``SiteDetector``); plus ``episodes`` of this package (``run_upload``, ``week_origin``,
``week_index``), imported inside functions too. The engine is ``regime_probe``'s: ``fit_cells``,
``standardise_cells``, ``splits_of``, ``choose_rule``, ``detect_spans`` and ``run_arm`` are imported from it, not
copied (``fit_cells``, ``splits_of``, ``choose_rule`` and the detection are reached through ``run_arm``). Reused:
``stuck_probe.week_frame``, ``_week_starts``, ``stuck_detector``; ``setpoint_probe.check_counts_only``.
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

import numpy as np
import pandas as pd

from tests.research.control_set import run, schema, setpoint_probe, stuck_probe
from tests.research.control_set.regime_probe import (  # noqa: F401  (the engine: imported, never copied)
    EQUAL,
    HIGHER,
    LOWER,
    choose_rule,
    detect_spans,
    fit_cells,
    run_arm,
    splits_of,
    standardise_cells,
)

MODULE = "tests.research.control_set.pipe_regime_probe"
REPORT_FILE = "control_set_pipe_regime_probe.json"

# Rule RP1 (ADR-101 section 11.13.6).
RULE = "RP1"
DETECTOR_ID = "stuck_tolerant"
EVENT_CASE_ID = "R14"
ARM_HOUR = "hour"
PRIMARY_ARM = "hour_demand"
REAL = "real"
SILENT = "0"

# The regime words and the engine's variable word (ADR-119 D3).
DEMANDED = "demanded"
NOT_DEMANDED = "not_demanded"
UNKNOWN = "unknown"
REGIMES: tuple[str, ...] = (DEMANDED, NOT_DEMANDED, UNKNOWN)
DEMAND = "demand"

# The inventory role and quantity of a heating pipe (src/vendors/channel_roles.py), for ``stuck_rows`` only.
PIPE_ROLE = "heating_circuit"
PIPE_QUANTITY = "pipe_temperature"

IN_EVENT, IN_SILENT_CASE, ELSEWHERE = "in_event", "in_silent_case", "elsewhere"
PLACES: tuple[str, ...] = (IN_EVENT, IN_SILENT_CASE, ELSEWHERE)
BELOW, ABOVE = "below", "above"
SIGNS: tuple[str, ...] = (BELOW, ABOVE)

NO_BINDING = "no_binding"
NO_SPLIT = "no_split"
NOT_USABLE = "not_usable"
SILENT_CASE_HIT = "silent_case_hit"
NO_SIGNAL = "no_signal"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NO_SPLIT, NOT_USABLE, SILENT_CASE_HIT, NO_SIGNAL, GO)

ARMS: tuple[str, ...] = (ARM_HOUR, PRIMARY_ARM)
HOUR = pd.Timedelta(hours=1)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def _utc_index(index: Any) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(index)
    return idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")


def _aligned(values: Any, index: pd.DatetimeIndex) -> np.ndarray:
    """``values`` (a Series, an array or None) as floats on ``index``; all NaN for None (a source without data)."""
    if values is None:
        return np.full(len(index), np.nan)
    if isinstance(values, pd.Series):
        s = pd.Series(pd.to_numeric(values, errors="coerce").to_numpy(dtype="float64"), index=_utc_index(values.index))
        s = s[~s.index.duplicated(keep="first")]
        return s.reindex(index).to_numpy(dtype="float64")
    return pd.to_numeric(pd.Series(np.asarray(values)), errors="coerce").to_numpy(dtype="float64")


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _window_word(window: Any) -> str | None:
    """As ``regime_probe._window_word``: ``w60``, ``w180``, ``w360`` or None."""
    return None if window is None else f"w{int(window)}"


def _k_word(k: Any, hour_k: Any) -> str | None:
    """As ``regime_probe._k_word``: the arm's k against the hour arm's, a word."""
    if k is None or hour_k is None:
        return None
    return LOWER if k < hour_k else HIGHER if k > hour_k else EQUAL


def _period(case: Mapping[str, Any]) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The expected period of a case as written, WITHOUT the tolerance hours (ADR-119 D5 (j))."""
    p = case["expected"]["period"]
    return pd.Timestamp(_utc(dt.datetime.fromisoformat(str(p["start"])))), \
        pd.Timestamp(_utc(dt.datetime.fromisoformat(str(p["end"]))))


def _event_case(cases: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    return next((c for c in cases if str(c.get("id")) == EVENT_CASE_ID), None)


def silent_cases_of(cases: Sequence[Mapping[str, Any]], channel: str) -> list[Mapping[str, Any]]:
    """The cases of kind ``real`` that expect ``'0'`` and name ``channel`` among ``expected.channels``."""
    return [c for c in cases if c.get("kind", REAL) == REAL and str(c["expected"].get("episodes")) == SILENT
            and str(channel) in [str(k) for k in c["expected"].get("channels") or []]]


# ---------------------------------------------------------------------------
# rule RP1: regime, pipes, engine frame (pure; product imports inside functions)
# ---------------------------------------------------------------------------


def regime_of(air: pd.Series, setpoint: Any, outdoor: Any, margin: float) -> pd.Series:
    """Per sample of ``air`` (its index): ``demanded``, ``not_demanded`` or ``unknown``.

    The per-sample definition of ADR-055 section 4.2 as ``src/models/site_detection/stuck_tolerant.py:994-1004``
    writes it (``_heating_explained``; private, so rewritten here): with air and setpoint finite, not demanded =
    ``air - setpoint > margin``; else with air and outdoor finite, not demanded = ``outdoor - air > margin``; else no
    demand data (``unknown``). ``setpoint`` and ``outdoor`` are Series aligned on the air index by time, or None (a
    source without data); ``margin`` is the stored ``heating_rest['margin']``.
    """
    idx = _utc_index(air.index)
    a = _aligned(air, idx) if isinstance(air, pd.Series) else _aligned(np.asarray(air), idx)
    sp = _aligned(setpoint, idx)
    od = _aligned(outdoor, idx)
    m = float(margin)
    air_ok = np.isfinite(a)
    by_setpoint = air_ok & np.isfinite(sp)                       # stuck_tolerant.py:996
    by_outdoor = air_ok & np.isfinite(od) & ~by_setpoint         # stuck_tolerant.py:997
    with np.errstate(invalid="ignore"):
        not_demanded = np.where(by_setpoint, (a - sp) > m,       # stuck_tolerant.py:998-1003
                                np.where(by_outdoor, (od - a) > m, False))
    known = by_setpoint | by_outdoor                             # stuck_tolerant.py:1004
    words = np.where(known, np.where(not_demanded, NOT_DEMANDED, DEMANDED), UNKNOWN)
    return pd.Series(words.astype(object), index=idx)


def demand_code(regime: pd.Series) -> pd.Series:
    """The engine's :data:`DEMAND` column of a regime Series: 1.0 demanded, 0.0 not demanded, NaN unknown."""
    codes = {DEMANDED: 1.0, NOT_DEMANDED: 0.0}
    return pd.Series([codes.get(str(w), np.nan) for w in regime.to_numpy()], index=regime.index, dtype="float64")


def _heating_rest(params: Any) -> dict[str, Any] | None:
    """The stored ``heating_rest`` block of a pipe when RP1 can read it (air, margin, one demand source), else None."""
    p = params if isinstance(params, Mapping) else {}
    hr = p.get("heating_rest")
    if not isinstance(hr, Mapping):
        return None
    air = hr.get("air")
    if air is None or not str(air).strip():
        return None
    margin = _finite_number(hr.get("margin"))
    if margin is None or not margin > 0.0:
        return None
    setpoint, outdoor = hr.get("setpoint"), hr.get("outdoor")
    if setpoint is None and outdoor is None:
        return None
    return {"air": str(air), "setpoint": None if setpoint is None else str(setpoint),
            "outdoor": None if outdoor is None else str(outdoor), "margin": margin}


def pipes_of(bounds: Sequence[Any], rows: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The pipes of rule RP1, sorted by binding key.

    ``bounds`` = the ``Bound`` entries of the registered ``stuck_tolerant`` plan; ``rows`` = ``{binding_key:
    {'params', 'budget'}}`` of the stored ``stuck_tolerant`` rows. A pipe is a bound with a row of the same binding
    key whose params hold ``heating_rest`` with a non-empty ``air``, a finite ``margin`` above 0 and a ``setpoint`` or
    an ``outdoor`` key. Returns ``{'binding_key', 'channel', 'air', 'setpoint', 'outdoor', 'margin', 'week_starts'}``
    (HOLDS the margin; never reported).
    """
    out = []
    for b in bounds:
        if not getattr(b, "channels", None):
            continue
        row = rows.get(str(b.binding_key))
        if not isinstance(row, Mapping):
            continue
        hr = _heating_rest(row.get("params"))
        if hr is None:
            continue
        out.append({"binding_key": str(b.binding_key), "channel": str(b.channels[0]), **hr,
                    "week_starts": stuck_probe._week_starts(copy.deepcopy(row.get("budget")))})
    return sorted(out, key=lambda p: p["binding_key"])


def stuck_rows_of(bindings: Sequence[Any], rows: Mapping[str, Any]) -> int:
    """The stored ``stuck_tolerant`` rows whose binding key is the channel key of a binding with role
    :data:`PIPE_ROLE` and quantity :data:`PIPE_QUANTITY`, whether or not they hold ``heating_rest``."""
    keys = {str(getattr(b, "channel_key", "")) for b in bindings
            if getattr(b, "role", None) == PIPE_ROLE and getattr(b, "quantity", None) == PIPE_QUANTITY}
    return sum(1 for k in rows if str(k) in keys)


def engine_frame(frame: pd.DataFrame, pipe: Mapping[str, Any]) -> tuple[pd.DataFrame, pd.Series]:
    """``(data, regime)`` of one pipe on ``frame`` (the whole file): ``data`` has ``r = pipe - air`` and the
    :data:`DEMAND` column on the air channel's index (duplicated timestamps dropped, the first kept); ``regime`` the
    words of :func:`regime_of` on the same index."""
    frame = frame[~frame.index.duplicated(keep="first")]
    idx = _utc_index(frame.index)

    def column(key: Any) -> pd.Series | None:
        if key is None or str(key) not in frame.columns:
            return None
        return pd.Series(pd.to_numeric(frame[str(key)], errors="coerce").to_numpy(dtype="float64"), index=idx)

    air = column(pipe["air"])
    air = air if air is not None else pd.Series(np.full(len(idx), np.nan), index=idx)
    pipe_col = column(pipe["channel"])
    p = pipe_col.to_numpy() if pipe_col is not None else np.full(len(idx), np.nan)
    a = air.to_numpy()
    ok = np.isfinite(p) & np.isfinite(a)
    r = np.where(ok, p - a, np.nan)
    regime = regime_of(air, column(pipe.get("setpoint")), column(pipe.get("outdoor")), pipe["margin"])
    data = pd.DataFrame({"r": r, DEMAND: demand_code(regime).to_numpy()}, index=idx)
    order = np.argsort(idx.asi8, kind="stable")
    return data.iloc[order], regime.iloc[order]


def run_arms(data: pd.DataFrame, week_starts: Sequence[Any]) -> dict[str, dict[str, Any]]:
    """The two arms of RP1 on an engine frame, by the engine's ``run_arm``; each raw arm gains ``signs`` (one word
    per episode, by the mean finite z of ``standardise_cells`` on the same frame inside the closed span)."""
    arms = {ARM_HOUR: run_arm(data, week_starts, variables=()),
            PRIMARY_ARM: run_arm(data, week_starts, variables=(DEMAND,), given_sides=(DEMAND,))}
    for name, arm in arms.items():
        arm["arm"] = name
        arm["signs"] = None
        if arm["usable"] and arm["cells"] is not None:
            z = standardise_cells(data, arm["cells"])
            arm["signs"] = [sign_of(z, e) for e in arm["episodes"]]
    return arms


def _span(e: Any) -> tuple[pd.Timestamp, pd.Timestamp, bool]:
    if isinstance(e, Mapping):
        return pd.Timestamp(_utc(e["start"])), pd.Timestamp(_utc(e["end"])), bool(e.get("ongoing"))
    return pd.Timestamp(_utc(e[0])), pd.Timestamp(_utc(e[1])), False


def sign_of(z: pd.Series, episode: Any) -> str:
    """``below`` when the mean of the finite z whose index lies in the closed span is below 0, else ``above``."""
    lo, hi, _ = _span(episode)
    idx = _utc_index(z.index)
    vals = np.asarray(z, dtype="float64")[(idx >= lo) & (idx <= hi)]
    vals = vals[np.isfinite(vals)]
    return BELOW if vals.size and float(vals.mean()) < 0.0 else ABOVE


def silent_hits(span: Any, cases: Sequence[Mapping[str, Any]], channel: str, file_end: Any) -> list[str]:
    """Sorted ids of the silent cases naming ``channel`` whose expected period the span overlaps (closed spans)."""
    lo, hi = _closed(span, file_end)
    return sorted(str(c["id"]) for c in silent_cases_of(cases, channel) if _overlaps((lo, hi), _period(c)))


def _closed(span: Any, file_end: Any) -> tuple[pd.Timestamp, pd.Timestamp]:
    lo, hi, ongoing = _span(span)
    if ongoing and _utc(file_end) is not None:
        hi = pd.Timestamp(_utc(file_end))
    return lo, hi


def _overlaps(a: tuple[Any, Any], b: tuple[Any, Any]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def place_of(span: Any, cases: Sequence[Mapping[str, Any]], channel: str, file_end: Any) -> str:
    """``in_event``, ``in_silent_case`` or ``elsewhere`` of an episode (a mapping with ``start``, ``end`` and
    ``ongoing``, or a ``(start, end)`` pair), by time only; an ongoing one ends at ``file_end``."""
    lo, hi = _closed(span, file_end)
    event = _event_case(cases)
    if event is not None and _overlaps((lo, hi), _period(event)):
        return IN_EVENT
    if silent_hits(span, cases, channel, file_end):
        return IN_SILENT_CASE
    return ELSEWHERE


def event_hours_of(regime: pd.Series, cases: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The whole hours of the event case's expected period by the regime of most of the hour's samples; a tie, or
    an hour without a sample, is ``unknown``. All 0 without the event case."""
    out = {w: 0 for w in REGIMES}
    event = _event_case(cases)
    if event is None:
        return out
    lo, hi = _period(event)
    idx = _utc_index(regime.index)
    hours = idx.floor("h")
    words = pd.Series(regime.to_numpy(), index=hours)
    t = lo.ceil("h")
    counted = {h: Counter(g.to_numpy().tolist()) for h, g in words.groupby(level=0)} if len(words) else {}
    while t + HOUR <= hi:
        c = counted.get(t, Counter())
        top = c.most_common()
        if not top or (len(top) > 1 and top[0][1] == top[1][1]):
            out[UNKNOWN] += 1
        else:
            out[str(top[0][0])] += 1
        t += HOUR
    return out


# ---------------------------------------------------------------------------
# the analysis (pure; runs in a thread)
# ---------------------------------------------------------------------------


def raw_base(*, file_start: Any = None, file_end: Any = None, stuck_rows: int = 0) -> dict[str, Any]:
    """The raw result of a probe that found no pipe (rule RP1 not run)."""
    return {"no_binding": True,
            "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
            "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
            "stuck_rows": int(stuck_rows), "pipes": []}


def analyse_pipe(frame: pd.DataFrame | None, pipe: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], *,
                 file_start: Any) -> dict[str, Any]:
    """Rule RP1 on one pipe; the raw pipe entry (HOLDS LEVELS)."""
    from tests.research.control_set import episodes as episodes_mod

    origin = episodes_mod.week_origin(file_start)
    starts = list(pipe.get("week_starts") or [])
    entry: dict[str, Any] = {
        "channel": str(pipe["channel"]), "air": str(pipe["air"]), "setpoint": pipe.get("setpoint"),
        "outdoor": pipe.get("outdoor"), "week_starts": starts,
        "calibration_weeks": [] if origin is None else sorted({int(episodes_mod.week_index(origin, s)) for s in starts}),
        "samples": {w: 0 for w in REGIMES}, "event_hours": {w: 0 for w in REGIMES},
        "silent_cases": sorted(str(c["id"]) for c in silent_cases_of(cases, pipe["channel"])), "arms": {},
    }
    if frame is None:
        return entry
    data, regime = engine_frame(frame, pipe)
    counts = Counter(regime.to_numpy().tolist())
    entry["samples"] = {w: int(counts.get(w, 0)) for w in REGIMES}
    entry["event_hours"] = event_hours_of(regime, cases)
    if starts:
        entry["arms"] = run_arms(data, starts)
    return entry


def analyse(frames: Mapping[str, pd.DataFrame | None], *, pipes: Sequence[Mapping[str, Any]],
            cases: Sequence[Mapping[str, Any]], file_start: Any, file_end: Any, stuck_rows: int = 0) -> dict[str, Any]:
    """Rule RP1 on every pipe; ``frames`` = ``{binding_key: the pipe's frame over the whole file}``. Returns the raw
    result (HOLDS LEVELS)."""
    raw = raw_base(file_start=file_start, file_end=file_end, stuck_rows=stuck_rows)
    if not pipes or _utc(file_start) is None or _utc(file_end) is None:
        return raw
    raw["pipes"] = [analyse_pipe(frames.get(str(p["binding_key"])), p, cases, file_start=file_start) for p in pipes]
    raw["no_binding"] = not any(p["week_starts"] for p in raw["pipes"])
    return raw


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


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

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = stuck_probe.stuck_detector()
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
    stuck_rows = stuck_rows_of(bindings, rows)
    pipes = pipes_of(bounds, rows)
    if not pipes or file_start is None or file_end is None:
        return raw_base(file_start=file_start, file_end=file_end, stuck_rows=stuck_rows)
    frames: dict[str, pd.DataFrame] = {}
    for p in pipes:
        keys = list(dict.fromkeys(k for k in (p["channel"], p["air"], p["setpoint"], p["outdoor"]) if k is not None))
        frames[p["binding_key"]] = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                                            until=file_end + _TICK, channel_keys=keys)
    return await asyncio.to_thread(analyse, frames, pipes=pipes, cases=cases, file_start=file_start,
                                   file_end=file_end, stuck_rows=stuck_rows)


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, splits_made: Sequence[int | None], usable: Sequence[bool],
               in_silent_case: Sequence[int | None], in_event: Sequence[int | None]) -> str:
    """The first that applies, on the arm ``hour_demand``, one value per pipe in each sequence: no_binding, no_split,
    not_usable, silent_case_hit, no_signal, go."""
    if no_binding:
        return NO_BINDING
    if not any(splits_made):
        return NO_SPLIT
    if not any(usable):
        return NOT_USABLE
    if any(in_silent_case):
        return SILENT_CASE_HIT
    if not any(in_event):
        return NO_SIGNAL
    return GO


def _arm_entry(name: str, arm: Mapping[str, Any] | None, hour: Mapping[str, Any] | None,
               cases: Sequence[Mapping[str, Any]], channel: str, file_end: Any,
               week_of: Callable[[Any], int | None]) -> dict[str, Any]:
    from src.models.site_detection.budget import budget_stats, meets_budget

    arm = arm or {}
    usable = bool(arm.get("usable"))
    eps = list(arm.get("episodes") or []) if usable else None
    signs = list(arm.get("signs") or []) if usable else None
    places = None if eps is None else [place_of(e, cases, channel, file_end) for e in eps]
    hour_ok = hour is not None and bool(hour.get("usable"))
    folds = [{"week": week_of(f["start"]), "fold": None if f["fold"] is None else int(f["fold"])}
             for f in arm.get("folds") or []]
    known = bool(folds) and all(f["fold"] is not None for f in folds)
    silent_ids = None if eps is None else sorted({i for e in eps for i in silent_hits(e, cases, channel, file_end)})
    return {
        "arm": name,
        "usable": usable,
        "window": _window_word(arm.get("window")) if usable else None,
        "k_against_hour": _k_word(arm.get("k"), hour.get("k")) if usable and hour_ok else None,
        "splits_made": None if arm.get("splits_made") is None else int(arm["splits_made"]),
        "splits_possible": None if arm.get("splits_possible") is None else int(arm["splits_possible"]),
        "episodes": None if eps is None else len(eps),
        "by_place": None if places is None else {w: places.count(w) for w in PLACES},
        "by_sign": None if signs is None else {w: signs.count(w) for w in SIGNS},
        "event_by_sign": None if signs is None else {
            w: sum(1 for p, s in zip(places, signs, strict=True) if p == IN_EVENT and s == w) for w in SIGNS},
        "silent_case_ids": silent_ids,
        "clean_weeks": folds,
        "clean_fold_sum": int(sum(f["fold"] for f in folds)) if known else None,
        "budget_met": bool(meets_budget(budget_stats([f["fold"] for f in folds]))) if known else None,
    }


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], *, set_version: Any, cases_sha256: str,
                 commit: str) -> dict[str, Any]:
    """The counts-only report of a raw result; :func:`check_counts_only` runs before it is returned."""
    from tests.research.control_set import episodes as episodes_mod

    origin = episodes_mod.week_origin(raw.get("file_start"))
    file_end = raw.get("file_end")

    def week_of(value: Any) -> int | None:
        return None if origin is None else int(episodes_mod.week_index(origin, value))

    pipes = []
    for p in raw.get("pipes") or []:
        arms = dict(p.get("arms") or {})
        hour = arms.get(ARM_HOUR)
        pipes.append({
            "channel": str(p["channel"]),
            "air": str(p["air"]),
            "setpoint": None if p.get("setpoint") is None else str(p["setpoint"]),
            "outdoor": None if p.get("outdoor") is None else str(p["outdoor"]),
            "calibration_weeks": [int(w) for w in p.get("calibration_weeks") or []],
            "samples": {w: int((p.get("samples") or {}).get(w) or 0) for w in REGIMES},
            "event_hours": {w: int((p.get("event_hours") or {}).get(w) or 0) for w in REGIMES},
            "silent_cases": sorted(str(c) for c in p.get("silent_cases") or []),
            "arms": [_arm_entry(name, arms.get(name), hour, cases, str(p["channel"]), file_end, week_of)
                     for name in ARMS],
        })
    no_binding = (bool(raw.get("no_binding")) or not pipes or raw.get("file_start") is None
                  or raw.get("file_end") is None)
    primary = [next(a for a in p["arms"] if a["arm"] == PRIMARY_ARM) for p in pipes]
    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(
            no_binding=no_binding,
            splits_made=[a["splits_made"] for a in primary],
            usable=[a["usable"] for a in primary],
            in_silent_case=[None if a["by_place"] is None else a["by_place"][IN_SILENT_CASE] for a in primary],
            in_event=[None if a["by_place"] is None else a["by_place"][IN_EVENT] for a in primary]),
        "primary_arm": PRIMARY_ARM,
        "event_case": EVENT_CASE_ID,
        "stuck_rows": int(raw.get("stuck_rows") or 0),
        "pipes": pipes,
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _counts(d: Mapping[str, Any] | None, words: Sequence[str]) -> str:
    return "None" if d is None else "/".join(str(d[w]) for w in words)


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict, the rule and the primary arm; per pipe ``arm``, ``event`` and ``samples``
    lines."""
    def arm(p: Mapping[str, Any], name: str) -> Mapping[str, Any]:
        return next(a for a in p["arms"] if a["arm"] == name)

    per_pipe = " ".join(
        f"{p['channel']}:splits={arm(p, PRIMARY_ARM)['splits_made']},episodes={arm(p, PRIMARY_ARM)['episodes']},"
        f"by_place={_counts(arm(p, PRIMARY_ARM)['by_place'], PLACES)}" for p in report["pipes"])
    lines = [f"pipe regime probe: verdict={report['verdict']} rule={report['rule']} arm={report['primary_arm']} "
             f"pipes={len(report['pipes'])} stuck_rows={report['stuck_rows']} {per_pipe or '-'}".rstrip()]
    for p in report["pipes"]:
        for a in p["arms"]:
            lines.append(f"arm {p['channel']} {a['arm']} usable={a['usable']} window={a['window']} "
                         f"k_against_hour={a['k_against_hour']} splits={a['splits_made']}/{a['splits_possible']} "
                         f"episodes={a['episodes']} by_place={_counts(a['by_place'], PLACES)} "
                         f"by_sign={_counts(a['by_sign'], SIGNS)} event_by_sign={_counts(a['event_by_sign'], SIGNS)} "
                         f"silent_case_ids={','.join(a['silent_case_ids'] or []) or '-'} "
                         f"clean_fold_sum={a['clean_fold_sum']} budget_met={a['budget_met']} "
                         f"folds={','.join(str(w['fold']) for w in a['clean_weeks']) or '-'}")
    for p in report["pipes"]:
        signs = " ".join(f"{a['arm']}_event_by_sign={_counts(a['event_by_sign'], SIGNS)}" for a in p["arms"])
        lines.append(f"event {p['channel']} case={report['event_case']} "
                     f"event_hours={_counts(p['event_hours'], REGIMES)} {signs}")
    for p in report["pipes"]:
        lines.append(f"samples {p['channel']} air={p['air']} setpoint={p['setpoint'] or '-'} "
                     f"outdoor={p['outdoor'] or '-'} calibration_weeks={','.join(map(str, p['calibration_weeks'])) or '-'} "
                     f"samples={_counts(p['samples'], REGIMES)} silent_cases={','.join(p['silent_cases']) or '-'}")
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the pipe regime probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    from tests.research.control_set import episodes

    cases_path = Path(args.cases)
    doc = schema.load_cases(cases_path)
    cases = list(doc["cases"])
    result = episodes.run_upload(tenant, calibration=True, probe=make_probe(cases))
    report = build_report(result["probe"], cases, set_version=doc["set_version"],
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
