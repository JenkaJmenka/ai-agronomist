"""Probe of ``stuck_tolerant`` per rolling-z arm: why a case stretch is found or cleared (ADR-101 section 11.7.8; T-ST-5).

Per arm of :data:`statistical_arms.ARMS` (each in a fresh child process), per case
(default R02, R08, R09, R10, R11) and per ``stuck_tolerant`` binding whose bound
channel is an expected channel of the case, the probe reads what the product
computed and stored in the scratch site of the real upload, and runs the
detector's PUBLIC ``detect`` on it:

- the calibration weeks of the binding, and against arm ``today`` the weeks only
  in ``today`` and only in the arm;
- the names of the params that differ from ``today`` (raw values, a dwell list of
  equal count with other values counts as changed);
- the longest run of exactly equal samples inside the case period, in minutes;
- the ``detect`` episodes that overlap the case window with the stored params and
  with the same params without dwell values, and the stored rows by mode; plus
  the matches the score counts;
- whether the case level lies at a dwell value of the arm and of ``today``;
- the teaching weeks: each calibration week in which ``detect`` with bare params
  rests at the case level;
- one verdict word, the first that applies: ``no_binding``, ``found``,
  ``lost_after_detect``, ``cleared_by_dwell``, ``not_flat``.

No file under ``src/`` changes and no behaviour changes. The report and the
printed lines hold ids, names, counts, integer week numbers and booleans only:
no level, tolerance, width, noise floor, spread or timestamp. The children's raw
results hold levels and go only to a work directory outside the repository.

Command lines::

    # the report (PASS1_TENANT_CSV names the tenant file)
    python -m tests.research.control_set.stuck_probe --out-dir <dir outside the repository> \
        [--cases <path>] [--case-ids R02,R08,R09,R10,R11] [--timeout <s>]

    # one arm (started by run_child, not by hand)
    python -m tests.research.control_set.stuck_probe --arm-child <name> --json-out <file> \
        [--cases <path>] [--case-ids ...]

Import rule: importing this module imports nothing under ``src`` (the child must
apply its arm first). Product imports are inside functions and limited to
``src.api.services.site_detection_runner`` (``load_channel_bindings``,
``plan_detector``), ``src.api.services.site_detection_data``
(``load_channel_frame``), ``src.models.site_detection.registry``
(``registered_detectors``), ``src.models.site_detection.contracts`` (``Bound``)
and ``src.db.models`` (``SiteDetector``, ``SiteDetectorEpisode``); plus
``episodes`` of this package, which the child has imported for the upload by
then. Only the public ``detect`` of the registered kind ``stuck_tolerant`` is
called; no private function of ``stuck_tolerant.py`` is imported.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.control_set import leave_one_out, run, schema, score, statistical_arms

MODULE = "tests.research.control_set.stuck_probe"
REPORT_FILE = "control_set_stuck_probe.json"
WORK_DIR_NAME = "stuck_probe_work"

DETECTOR_ID = "stuck_tolerant"
DEFAULT_CASE_IDS: tuple[str, ...] = ("R02", "R08", "R09", "R10", "R11")
ARMS = statistical_arms.ARMS
ARM_TODAY = statistical_arms.ARM_TODAY
REAL, GENERATED = run.REAL, run.GENERATED
STATUS_OK = statistical_arms.STATUS_OK
STATUS_ERROR = statistical_arms.STATUS_ERROR
STATISTICAL = statistical_arms.STATISTICAL
RUNNABLE_STATES = ("shadow", "alerting")
MODES = ("alert", "shadow")
SEASON_BLOCK = "dwell_values_by_season"

NO_BINDING = "no_binding"
FOUND = "found"
LOST_AFTER_DETECT = "lost_after_detect"
CLEARED_BY_DWELL = "cleared_by_dwell"
NOT_FLAT = "not_flat"
VERDICTS: tuple[str, ...] = (NO_BINDING, FOUND, LOST_AFTER_DETECT, CLEARED_BY_DWELL, NOT_FLAT)

# The params whose raw values the report compares with arm today (names only reach the report).
PARAM_NAMES: tuple[str, ...] = (
    "usable", "min_hours", "tolerance_factor", "min_samples", "tolerance", "dwell_width", "noise_floor",
    "smallest_step", "dwell_values",
)
BARE_KEYS: tuple[str, ...] = ("usable", "min_hours", "tolerance", "min_samples", "dwell_width")
SHORT_MINUTES = 180
LONG_MINUTES = 360
WEEK = dt.timedelta(days=7)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# definitions (pure; no product import)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    """An aware UTC datetime from a datetime, a pandas Timestamp or ISO text (naive = UTC); None for None."""
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        value = value.to_pydatetime()
    if isinstance(value, str):
        value = dt.datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def width_of(params: Mapping[str, Any]) -> float | None:
    """``params['dwell_width']``, else ``params['tolerance']`` (as ``detect`` reads it); None when neither is a number."""
    width = _finite(params.get("dwell_width"))
    return width if width is not None else _finite(params.get("tolerance"))


def at_dwell(level: Any, params: Mapping[str, Any] | None) -> bool:
    """``abs(level - d) <= width`` for some ``d`` of ``params['dwell_values']``."""
    lvl = _finite(level)
    if lvl is None or not isinstance(params, Mapping):
        return False
    width = width_of(params)
    values = params.get("dwell_values")
    if width is None or not isinstance(values, (list, tuple)):
        return False
    return any(abs(lvl - float(d)) <= width for d in values if _finite(d) is not None)


def no_dwell_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of ``params`` with ``dwell_values`` ``[]`` and without the season block; every other key kept."""
    out = copy.deepcopy(dict(params))
    out["dwell_values"] = []
    out.pop(SEASON_BLOCK, None)
    return out


def bare_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """Only usable, min_hours, tolerance, min_samples and dwell_width of ``params``, with ``dwell_values`` ``[]``."""
    out = {k: copy.deepcopy(params[k]) for k in BARE_KEYS if k in params}
    out["dwell_values"] = []
    return out


def params_facts(params: Any) -> dict[str, Any]:
    """The raw values of :data:`PARAM_NAMES` (None when absent). Holds levels: the raw result only."""
    p = params if isinstance(params, Mapping) else {}
    return {k: copy.deepcopy(p.get(k)) for k in PARAM_NAMES}


def _period(case: Mapping[str, Any]) -> tuple[dt.datetime, dt.datetime]:
    period = case["expected"]["period"]
    return _utc(period["start"]), _utc(period["end"])


def _inside(series: pd.Series, lo: dt.datetime, hi: dt.datetime) -> pd.Series:
    idx = series.index
    return series[(idx >= lo) & (idx <= hi)]


def case_level(series: pd.Series, case: Mapping[str, Any]) -> float | None:
    """The median of the finite samples of ``series`` inside ``expected.period`` (closed); None without one."""
    lo, hi = _period(case)
    values = pd.to_numeric(_inside(series, lo, hi), errors="coerce").to_numpy(dtype="float64")
    values = values[np.isfinite(values)]
    return float(np.median(values)) if values.size else None


def longest_equal_run_minutes(series: pd.Series) -> int:
    """The longest row of consecutive finite samples all equal to its first, in whole minutes first to last.

    A non-finite or different value ends a run (condition (e) of ADR-101 section 11.7.7; no tolerance).
    """
    values = pd.to_numeric(series, errors="coerce").to_numpy(dtype="float64")
    stamps = list(series.index)
    best = 0
    first: int | None = None
    for i, v in enumerate(values):
        if not math.isfinite(v):
            first = None
            continue
        if first is None or v != values[first]:
            first = i
            continue
        minutes = int((stamps[i] - stamps[first]).total_seconds() // 60)
        best = max(best, minutes)
    return best


def _episode_end(episode: Any, file_end: dt.datetime) -> dt.datetime:
    end = None if episode.ongoing else _utc(episode.end)
    return file_end if end is None else end


def overlaps_window(onset: Any, end: Any, lo: dt.datetime, hi: dt.datetime) -> bool:
    """``onset <= hi`` and ``end >= lo`` (closed)."""
    return _utc(onset) <= hi and _utc(end) >= lo


def episodes_in_window(episodes: Sequence[Any], lo: dt.datetime, hi: dt.datetime, file_end: dt.datetime) -> list[Any]:
    """The detector episodes that overlap ``[lo, hi]``; an ongoing one ends at ``file_end``."""
    return [e for e in episodes if overlaps_window(e.onset, _episode_end(e, file_end), lo, hi)]


def distinct_levels(levels: Sequence[float], width: float | None) -> int:
    """Groups of the sorted ``levels`` such that a group spans at most ``width``."""
    vals = sorted(v for v in (_finite(x) for x in levels) if v is not None)
    if not vals:
        return 0
    w = width if width is not None else 0.0
    groups = 1
    first = vals[0]
    for v in vals[1:]:
        if v - first > w:
            groups += 1
            first = v
    return groups


def duration_bands(hours: Sequence[Any]) -> dict[str, int]:
    """Counts of durations under 180, 180 to 360 and over 360 minutes."""
    out = {"minutes_under_180": 0, "minutes_180_to_360": 0, "minutes_over_360": 0}
    for h in hours:
        value = _finite(h)
        if value is None:
            continue
        minutes = value * 60.0
        if minutes < SHORT_MINUTES:
            out["minutes_under_180"] += 1
        elif minutes <= LONG_MINUTES:
            out["minutes_180_to_360"] += 1
        else:
            out["minutes_over_360"] += 1
    return out


def count_stored_rows(rows: Sequence[Any], binding_key: str, lo: dt.datetime, hi: dt.datetime,
                      file_end: dt.datetime) -> dict[str, int]:
    """The ``site_detector_episodes`` rows of ``binding_key`` that overlap the window, counted by mode."""
    counts: Counter[str] = Counter()
    for r in rows:
        if str(r.binding_key) != str(binding_key):
            continue
        end = None if (r.is_ongoing or r.end_ts is None) else _utc(r.end_ts)
        if overlaps_window(r.onset_ts, file_end if end is None else end, lo, hi):
            counts[str(r.mode)] += 1
    return {m: int(counts.get(m, 0)) for m in MODES}


def verdict_of(entry: Mapping[str, Any]) -> str:
    """The first that applies: no_binding, found, lost_after_detect, cleared_by_dwell, not_flat."""
    if entry.get("no_binding"):
        return NO_BINDING
    stored = entry.get("stored_rows") or {}
    if sum(int(v or 0) for v in stored.values()) >= 1:
        return FOUND
    if int(entry.get("detect_stored") or 0) >= 1:
        return LOST_AFTER_DETECT
    if int(entry.get("detect_no_dwell") or 0) >= 1:
        return CLEARED_BY_DWELL
    return NOT_FLAT


def week_frame(frame: pd.DataFrame, start: dt.datetime) -> pd.DataFrame:
    """The rows of ``frame`` in ``[start, start + 7 days)`` (as the runner cuts its week frames)."""
    idx = frame.index
    return frame.loc[(idx >= start) & (idx < start + WEEK)].copy()


def _frame_columns(bound: Any, frame: pd.DataFrame) -> list[str]:
    wanted = dict.fromkeys([*bound.channels, *(getattr(bound, "context_channels", ()) or ())])
    return [c for c in wanted if c in frame.columns]


def _detect(detector: Any, bound: Any, frame: pd.DataFrame, params: Mapping[str, Any]) -> list[Any]:
    """The public ``detect`` on the bound and context columns of ``frame``."""
    return list(detector.detect(bound, frame[_frame_columns(bound, frame)], params))


def _week_starts(budget: Any) -> list[dt.datetime]:
    week_counts = budget.get("week_counts") if isinstance(budget, Mapping) else None
    if not isinstance(week_counts, Mapping):
        return []
    out: set[dt.datetime] = set()
    for key in week_counts:
        try:
            out.add(_utc(dt.datetime.fromisoformat(str(key))))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def teaching_weeks(detector: Any, bound: Any, frame: pd.DataFrame, params: Mapping[str, Any], level: Any,
                   budget: Any, origin: dt.datetime | None) -> list[dict[str, Any]]:
    """Per calibration week in which ``detect`` with bare params rests within the width of ``level``.

    Each entry: the week number, ``rests_at_level``, ``longest_rest_minutes`` and the week's
    ``longest_equal_run_minutes``. Empty without a level, a width or a week origin.
    """
    from tests.research.control_set import episodes

    lvl = _finite(level)
    width = width_of(params)
    if lvl is None or width is None or origin is None:
        return []
    bare = bare_params(params)
    key = bound.channels[0]
    out: list[dict[str, Any]] = []
    for start in _week_starts(budget):
        wf = week_frame(frame, start)
        rests = [
            e for e in _detect(detector, bound, wf, bare)
            if _finite((e.evidence or {}).get("frozen_level")) is not None
            and abs(float(e.evidence["frozen_level"]) - lvl) <= width
        ]
        if not rests:
            continue
        hours = [_finite((e.evidence or {}).get("duration_hours")) or 0.0 for e in rests]
        out.append({
            "week": int(episodes.week_index(origin, start)),
            "rests_at_level": len(rests),
            "longest_rest_minutes": round(max(hours) * 60.0),
            "longest_equal_run_minutes": longest_equal_run_minutes(wf[key]) if key in wf.columns else 0,
        })
    return out


def binding_entry(
    detector: Any,
    bound: Any,
    frame: pd.DataFrame,
    *,
    case: Mapping[str, Any],
    row: Mapping[str, Any] | None,
    file_start: Any,
    file_end: Any,
    stored_rows: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """The raw entry of one case and one binding (HOLDS LEVELS: the child's raw result only).

    ``row``: the binding's stored ``state``, ``params`` and ``budget`` (None without a row).
    """
    from tests.research.control_set import episodes

    lo, hi = score._window(case)
    end = _utc(file_end)
    origin = episodes.week_origin(file_start)
    key = bound.channels[0]
    series = frame[key] if key in frame.columns else pd.Series([], dtype="float64",
                                                               index=pd.DatetimeIndex([], tz="UTC"))
    p_lo, p_hi = _period(case)
    params = (row or {}).get("params")
    params = params if isinstance(params, Mapping) else {}
    state = None if row is None or row.get("state") is None else str(row["state"])
    level = case_level(series, case)
    entry: dict[str, Any] = {
        "case": str(case["id"]),
        "binding_key": str(bound.binding_key),
        "channels": [str(c) for c in bound.channels],
        "state": state,
        "weeks": episodes.calibration_weeks((row or {}).get("budget"), origin),
        "params": params_facts(params),
        "params_view": episodes.params_view(params),
        "case_level": level,
        "longest_equal_run_minutes": longest_equal_run_minutes(_inside(series, p_lo, p_hi)),
        "stored_rows": {m: int((stored_rows or {}).get(m, 0)) for m in MODES},
        "no_binding": row is None or state not in RUNNABLE_STATES or params.get("usable") is not True,
        "detect_stored": None,
        "detect_no_dwell": None,
        "spread_zero": None,
        "distinct_levels": None,
        "minutes_under_180": None,
        "minutes_180_to_360": None,
        "minutes_over_360": None,
        "level_at_dwell": at_dwell(level, params),
        "teaching_weeks": [],
    }
    if not entry["no_binding"]:
        stored = episodes_in_window(_detect(detector, bound, frame, params), lo, hi, end)
        no_dwell = episodes_in_window(_detect(detector, bound, frame, no_dwell_params(params)), lo, hi, end)
        evidence = [e.evidence or {} for e in stored]
        entry.update(
            detect_stored=len(stored),
            detect_no_dwell=len(no_dwell),
            spread_zero=sum(1 for ev in evidence if ev.get("spread") == 0),
            distinct_levels=distinct_levels([ev.get("frozen_level") for ev in evidence], width_of(params)),
            **duration_bands([ev.get("duration_hours") for ev in evidence]),
            teaching_weeks=teaching_weeks(detector, bound, frame, params, level, (row or {}).get("budget"), origin),
        )
    entry["verdict"] = verdict_of(entry)
    return entry


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def stuck_detector() -> Any:
    """The registered detector whose ``detector_id`` is ``stuck_tolerant``."""
    from src.models.site_detection.registry import registered_detectors

    found = [d for d in registered_detectors() if getattr(d, "detector_id", None) == DETECTOR_ID]
    if not found:
        raise LookupError(f"no registered detector {DETECTOR_ID!r}")
    return found[0]


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> {'entries': [...]}`` for ``episodes.run_upload(..., probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings, plan_detector
    from src.db.models import SiteDetector, SiteDetectorEpisode
    from src.models.site_detection.contracts import Bound
    from tests.research.control_set import episodes

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = stuck_detector()
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    wanted = {str(c) for case in cases for c in (case["expected"].get("channels") or [])}
    bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    plan = await plan_detector(detector, bindings)
    bounds = [e for e in plan if isinstance(e, Bound) and e.channels and e.channels[0] in wanted]
    if not bounds or file_start is None or file_end is None:
        return {"entries": []}

    rows = {
        str(r.binding_key): {"state": r.state, "params": copy.deepcopy(r.params), "budget": copy.deepcopy(r.budget)}
        for r in (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == DETECTOR_ID,
        ))).scalars().all()
    }
    episode_rows = (await db.execute(select(SiteDetectorEpisode).where(
        SiteDetectorEpisode.tenant_id == tenant, SiteDetectorEpisode.greenhouse_id == gh,
        SiteDetectorEpisode.detector_id == DETECTOR_ID,
    ))).scalars().all()
    columns = list(dict.fromkeys(c for b in bounds for c in [*b.channels, *(b.context_channels or ())]))
    frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                     until=file_end + _TICK, channel_keys=columns)

    entries: list[dict[str, Any]] = []
    for case in cases:
        lo, hi = score._window(case)
        channels = set(case["expected"].get("channels") or [])
        for bound in bounds:
            if bound.channels[0] not in channels:
                continue
            stored = count_stored_rows(episode_rows, bound.binding_key, lo, hi, file_end)
            entries.append(await asyncio.to_thread(
                binding_entry, detector, bound, frame, case=case, row=rows.get(str(bound.binding_key)),
                file_start=file_start, file_end=file_end, stored_rows=stored,
            ))
    return {"entries": entries}


# ---------------------------------------------------------------------------
# the cases
# ---------------------------------------------------------------------------


def parse_case_ids(values: Sequence[str] | None) -> list[str]:
    """``['R02,R08', 'R09']`` -> ``['R02', 'R08', 'R09']`` (order kept, duplicates dropped)."""
    out: list[str] = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def select_cases(doc: Mapping[str, Any], case_ids: Sequence[str]) -> list[dict[str, Any]]:
    """The real cases of ``doc`` named by ``case_ids``; ``ValueError`` for an unknown or generated id."""
    by_id = {c["id"]: c for c in doc["cases"]}
    if not case_ids:
        raise ValueError("no case id given")
    bad = [cid for cid in case_ids if cid not in by_id or by_id[cid].get("kind") != REAL]
    if bad:
        raise ValueError(f"not a real case of the set: {', '.join(bad)}")
    return [by_id[cid] for cid in case_ids]


# ---------------------------------------------------------------------------
# one child per arm
# ---------------------------------------------------------------------------


def child_path(name: str, work_dir: str | Path) -> Path:
    return Path(work_dir) / f"probe_{name}.json"


def run_child(name: str, tenant_csv: str | Path, *, cases_path: str | Path, case_ids: Sequence[str],
              work_dir: str | Path, timeout: float | None = None) -> dict[str, Any]:
    """Run arm ``name`` in a fresh child; ``{'status', 'result', 'exit_code', 'stderr_last', 'seconds'}``."""
    if name not in ARMS:
        raise KeyError(f"no arm {name!r}; the arms are {list(ARMS)}")
    work = run.refuse_inside_repository(work_dir, "the probe files")
    work.mkdir(parents=True, exist_ok=True)
    json_out = child_path(name, work)
    json_out.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", MODULE, "--arm-child", name, "--json-out", str(json_out),
           "--cases", str(Path(cases_path).resolve()), "--case-ids", ",".join(case_ids)]
    t0 = time.monotonic()

    def failed(exit_code: int | None, why: str) -> dict[str, Any]:
        return {"status": STATUS_ERROR, "result": None, "exit_code": exit_code, "stderr_last": why,
                "seconds": round(time.monotonic() - t0)}

    try:
        proc = leave_one_out._launch(cmd, env=leave_one_out.child_env(Path(tenant_csv).resolve()), timeout=timeout)
    except subprocess.TimeoutExpired:
        return failed(None, f"timeout after {timeout} s")
    if proc.returncode != 0:
        return failed(proc.returncode, leave_one_out._last_line(proc.stderr))
    if not json_out.is_file():
        return failed(proc.returncode, "the child wrote no result file")
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    return {"status": payload.get("status") or STATUS_ERROR, "result": payload.get("result"), "exit_code": 0,
            "stderr_last": None, "seconds": round(time.monotonic() - t0)}


def child_run(tenant_csv: str | Path, cases_path: str | Path, case_ids: Sequence[str]) -> dict[str, Any]:
    """Inside the child, after the arm: ONE real upload with the probe; the raw result (holds levels)."""
    from tests.research.control_set import episodes

    cases_path = Path(cases_path)
    types = schema.load_types(cases_path.with_name("types.json"))
    cases = select_cases(schema.load_cases(cases_path), case_ids)
    result = episodes.run_upload(tenant_csv, calibration=True, probe=make_probe(cases))
    eps = result["episodes"]
    return {
        "probe": result["probe"],
        "score_matched": {c["id"]: sum(1 for e in eps if score.matches(c, e, types)) for c in cases},
        "statistical_episodes": [{"sources": list(e["sources"]), "channels": list(e["channels"])}
                                 for e in eps if STATISTICAL in (e.get("sources") or [])],
        "meta": result["meta"],
    }


def _arm_child(name: str, json_out: Path, cases_path: Path, case_ids: Sequence[str]) -> int:
    """Inside the child: the arm FIRST, then the one upload with the probe."""
    status = statistical_arms.apply_arm(name)
    out = run.refuse_inside_repository(json_out, "the probe's raw result")
    payload: dict[str, Any] = {"arm": name, "status": status}
    if status == STATUS_OK:
        payload["result"] = child_run(os.environ[run.TENANT_ENV], cases_path, case_ids)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def _entries(result: Mapping[str, Any] | None) -> dict[tuple[str, str], Mapping[str, Any]]:
    probe = (result or {}).get("probe") or {}
    return {(str(e["case"]), str(e["binding_key"])): e for e in probe.get("entries") or []}


def params_changed(arm: Mapping[str, Any] | None, today: Mapping[str, Any] | None) -> list[str]:
    """The names of :data:`PARAM_NAMES` whose raw values differ (a list of equal count, other values: changed)."""
    a, t = arm or {}, today or {}
    return [k for k in PARAM_NAMES if a.get(k) != t.get(k)]


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    return int(value)


def report_entry(raw: Mapping[str, Any], today: Mapping[str, Any] | None,
                 score_matched: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report entry of one raw binding entry against the same binding of arm today."""
    weeks = [int(w) for w in raw.get("weeks") or []]
    t_weeks = None if today is None else [int(w) for w in today.get("weeks") or []]
    stored = raw.get("stored_rows") or {}
    return {
        "case": str(raw["case"]),
        "channels": [str(c) for c in raw.get("channels") or []],
        "state": None if raw.get("state") is None else str(raw["state"]),
        "verdict": verdict_of(raw),
        "weeks": weeks,
        "weeks_only_today": None if t_weeks is None else sorted(set(t_weeks) - set(weeks)),
        "weeks_only_arm": None if t_weeks is None else sorted(set(weeks) - set(t_weeks)),
        "params_view": {str(k): (v if isinstance(v, bool) or v is None else int(v))
                        for k, v in (raw.get("params_view") or {}).items()},
        "params_changed": None if today is None else params_changed(raw.get("params"), today.get("params")),
        "longest_equal_run_minutes": _int_or_none(raw.get("longest_equal_run_minutes")),
        "detect_stored": _int_or_none(raw.get("detect_stored")),
        "detect_no_dwell": _int_or_none(raw.get("detect_no_dwell")),
        "stored_rows": {m: int(stored.get(m, 0) or 0) for m in MODES},
        "score_matched": _int_or_none(score_matched.get(str(raw["case"]))),
        "spread_zero": _int_or_none(raw.get("spread_zero")),
        "distinct_levels": _int_or_none(raw.get("distinct_levels")),
        "minutes_under_180": _int_or_none(raw.get("minutes_under_180")),
        "minutes_180_to_360": _int_or_none(raw.get("minutes_180_to_360")),
        "minutes_over_360": _int_or_none(raw.get("minutes_over_360")),
        "level_at_dwell": bool(raw.get("level_at_dwell")),
        "level_at_dwell_today": None if today is None else at_dwell(raw.get("case_level"), today.get("params")),
        "teaching_weeks": [
            {
                "week": int(w["week"]),
                "rests_at_level": int(w["rests_at_level"]),
                "longest_rest_minutes": int(w["longest_rest_minutes"]),
                "longest_equal_run_minutes": int(w["longest_equal_run_minutes"]),
                "in_today_weeks": None if t_weeks is None else int(w["week"]) in t_weeks,
            }
            for w in raw.get("teaching_weeks") or []
        ],
    }


def arm_status(name: str, raw: Mapping[str, Any]) -> str:
    """The child's status, checked as ``statistical_arms.arm_status`` checks its arms (real upload only)."""
    result = raw.get("result") or {}
    shim = {"status": raw.get("status") or STATUS_ERROR,
            "episodes": {REAL: list(result.get("statistical_episodes") or []), GENERATED: []}}
    return statistical_arms.arm_status(name, shim)


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``score._check_value``)."""
    score._check_value(dict(report), "$")


def build_report(cases_path: str | Path, case_ids: Sequence[str], raws: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The report of the arms in ``raws`` (``run_child`` outputs keyed by arm name); checked before it is returned."""
    cases_path = Path(cases_path)
    select_cases(schema.load_cases(cases_path), case_ids)
    today_result = (raws.get(ARM_TODAY) or {}).get("result")
    today_entries = _entries(today_result) if today_result is not None else {}
    arms: dict[str, Any] = {}
    for name in ARMS:
        raw = raws.get(name) or {"status": STATUS_ERROR}
        result = raw.get("result")
        entry: dict[str, Any] = {"status": arm_status(name, raw), "bindings": None}
        if result is not None:
            matched = result.get("score_matched") or {}
            entry["bindings"] = [
                report_entry(e, today_entries.get(k) if today_result is not None else None, matched)
                for k, e in _entries(result).items()
            ]
        if entry["status"] == STATUS_ERROR:
            entry["exit_code"] = raw.get("exit_code")
            entry["stderr_last"] = raw.get("stderr_last")
        arms[name] = entry
    report = {
        "set_version": schema.load_cases(cases_path)["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "case_ids": list(case_ids),
        "arms": arms,
    }
    check_counts_only(report)
    return report


def _ids(values: Sequence[Any] | None) -> str:
    if values is None:
        return "null"
    return ",".join(str(v) for v in values) if values else "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """One ``probe`` line per arm, case and binding, and one ``teach`` line per teaching week."""
    lines: list[str] = []
    for name, arm in report["arms"].items():
        if arm.get("bindings") is None:
            line = f"probe {name}: status={arm['status']} no result"
            if arm["status"] == STATUS_ERROR:
                line += f" exit={arm.get('exit_code')}: {arm.get('stderr_last') or '-'}"
            lines.append(line)
            continue
        if not arm["bindings"]:
            lines.append(f"probe {name}: status={arm['status']} no stuck_tolerant binding on a case channel")
        for b in arm["bindings"]:
            label = f"{name} {b['case']} stuck_tolerant[{'+'.join(b['channels'])}]"
            stored = b["stored_rows"]
            lines.append(
                f"probe {label}: verdict={b['verdict']} status={arm['status']} state={b['state']} "
                f"weeks={_ids(b['weeks'])} weeks_only_today={_ids(b['weeks_only_today'])} "
                f"weeks_only_arm={_ids(b['weeks_only_arm'])} params_changed={_ids(b['params_changed'])} "
                f"longest_equal_run_minutes={b['longest_equal_run_minutes']} detect_stored={b['detect_stored']} "
                f"detect_no_dwell={b['detect_no_dwell']} stored_alert={stored['alert']} "
                f"stored_shadow={stored['shadow']} score_matched={b['score_matched']} "
                f"spread_zero={b['spread_zero']} distinct_levels={b['distinct_levels']} "
                f"minutes_under_180={b['minutes_under_180']} minutes_180_to_360={b['minutes_180_to_360']} "
                f"minutes_over_360={b['minutes_over_360']} level_at_dwell={b['level_at_dwell']} "
                f"level_at_dwell_today={b['level_at_dwell_today']}"
            )
            for w in b["teaching_weeks"]:
                lines.append(
                    f"teach {label}: week={w['week']} rests_at_level={w['rests_at_level']} "
                    f"longest_rest_minutes={w['longest_rest_minutes']} "
                    f"longest_equal_run_minutes={w['longest_equal_run_minutes']} "
                    f"in_today_weeks={w['in_today_weeks']}"
                )
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--arm-child", choices=ARMS, default=None, help="run one arm in this (fresh) process")
    parser.add_argument("--json-out", type=Path, default=None, help="the child's raw result (outside the repository)")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--case-ids", nargs="+", default=None,
                        help=f"real case ids, comma or space separated (default: {','.join(DEFAULT_CASE_IDS)})")
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    parser.add_argument("--timeout", type=float, default=None, help="seconds per arm (default: none)")
    args = parser.parse_args(argv)
    case_ids = parse_case_ids(args.case_ids) if args.case_ids is not None else list(DEFAULT_CASE_IDS)

    if args.arm_child is not None:
        if args.json_out is None:
            parser.error("--arm-child needs --json-out")
        return _arm_child(args.arm_child, args.json_out, args.cases, case_ids)

    if args.out_dir is None:
        parser.error("--out-dir is required")
    try:
        select_cases(schema.load_cases(args.cases), case_ids)
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED
    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the stuck_tolerant probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / WORK_DIR_NAME
    raws = {name: run_child(name, tenant, cases_path=args.cases, case_ids=case_ids, work_dir=work,
                            timeout=args.timeout)
            for name in ARMS}
    report = build_report(args.cases, case_ids, raws)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
