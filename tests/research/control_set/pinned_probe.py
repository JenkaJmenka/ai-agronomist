"""Probe of rule D25 (humidity pinned at its physical limit) on the real upload (ADR-101 section 11.9; T-PIN-1).

The rule is applied in test code to the stored rows of the scratch site of ONE real
upload; its episodes are scored against R01 and the report answers the five
questions of the R01 chain (ADR-101 sections 11.8.7 and 11.9.3). Counts only: no
file under ``src/`` changes and no behaviour changes. Nothing of the rule is a
parameter of this module.

Rule D25, as fixed by ADR-101 section 11.9.2:

- channel = the binding whose status is in ``SITE_DETECTOR_USABLE_STATUSES``, whose
  role (one of ``SITE_DETECTOR_SCORABLE_ROLES``) is :data:`ROLE` and quantity is
  :data:`QUANTITY`, and whose quantity has an entry ``(level, side, unit)`` in
  ``SITE_SATURATION_REST_LEVELS`` with the binding's unit equal to the entry's unit
  when that is not None; with several, the one whose channel_key is an expected
  channel of R01 (their count is reported);
- calibration weeks = the keys of ``budget['week_counts']`` of the stored
  ``stuck_tolerant`` row whose channels are exactly ``[channel]``, each the frame
  ``[start, start + 7 days)`` cut by ``stuck_probe.week_frame``;
- step = the second value of ``light_level.noise_floor`` over the channel's finite
  samples of the calibration weeks, one array per week;
- a finite sample is AT THE LIMIT when ``x >= level - step`` (side ``upper``) or
  ``x <= level + step`` (side ``lower``);
- an UNBROKEN RUN = one run of ``budget.merge_runs`` over the timestamps of the
  at-limit samples at ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` (what D25 called a
  stay; the CAP below is measured on unbroken runs); a STAY (rule D25a, ADR-101
  section 11.9.8) = one run of ``budget.merge_runs`` over the same timestamps at
  the larger of ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` and the CAP in minutes:
  at-limit samples less than that apart are one stay, whatever lies between them
  (readings off the limit or missing rows); each runs from its first to its last
  at-limit sample and its length is last minus first;
- CAP = the longest stay over the calibration weeks, each week frame by itself
  (``cap_source`` ``clean_weeks``); ``STUCK_WALLCLOCK_MIN_HOURS`` hours when no
  calibration week holds an at-limit sample (``cap_source`` ``exact_gate``);
- not usable: ``no_step`` when the step is not above 0; ``cap_fills_a_week`` when a
  calibration-week unbroken run runs from that week frame's first finite sample of
  the channel to its last; ``clean_stays_join`` (tested after both) when a
  calibration week frame, read by itself, holds a STAY longer than CAP;
- detection on ONE frame of ``[channel]`` over the whole file: a stay whose length
  is greater than CAP (strict) is one rule episode, from its first to its last
  at-limit sample.

The verdict is one word, the first that applies: ``no_binding``, ``not_usable``,
``missed``, ``pieces``, ``limits``, ``normal_week``, ``lost_case``, ``go``.

The raw result HOLDS LEVELS (the samples, the level, the step, the cap and
timestamps) and never leaves the process; only the counts-only report is written
and printed (ids, names, counts, integer week numbers, whole minutes, booleans and
band and level words; checked by :func:`check_counts_only` before it is written).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.pinned_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports
are inside functions and limited to ``src.config``
(``SITE_DETECTOR_EPISODE_GAP_MINUTES``, ``SITE_DETECTOR_USABLE_STATUSES``,
``SITE_DETECTOR_SCORABLE_ROLES``, ``SITE_SATURATION_REST_LEVELS``,
``STUCK_WALLCLOCK_MIN_HOURS``, ``STUCK_WALLCLOCK_EPSILON``),
``src.models.site_detection.light_level`` (``noise_floor``),
``src.models.site_detection.budget`` (``merge_runs``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``),
``src.api.services.site_detection_data`` (``load_channel_frame``) and
``src.db.models`` (``SiteDetector``, ``SiteDetectorEpisode``); plus ``episodes`` of
this package (which imports the product), imported inside functions too.

Cases: the case-wide keys (``windows``, ``cases_lost``, ``cases_gained`` and the
``normal_week`` test) read the cases of kind ``real`` only: a generated case is
scored on its own upload, never on this one (``run.run_arm``).
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.control_set import run, schema, score, setpoint_probe, stuck_probe

MODULE = "tests.research.control_set.pinned_probe"
REPORT_FILE = "control_set_pinned_probe.json"

RULE = "D25a"
SOURCE = "pinned_at_limit"
TARGET_ID = "R01"
STEP2_ID = "R04"
ROLE = "indoor_sensor"
QUANTITY = "relative_humidity"
CALIBRATION_DETECTOR = "stuck_tolerant"
EXACT_SOURCE = "stuck_fault"
PIECE_SOURCES: tuple[str, ...] = ("stuck_tolerant", "noise")
REAL = "real"

UPPER, LOWER = "upper", "lower"
CLEAN_WEEKS = "clean_weeks"
EXACT_GATE = "exact_gate"
NO_STEP = "no_step"
CAP_FILLS_A_WEEK = "cap_fills_a_week"
CLEAN_STAYS_JOIN = "clean_stays_join"

NO_BINDING = "no_binding"
NOT_USABLE = "not_usable"
MISSED = "missed"
PIECES = "pieces"
LIMITS = "limits"
NORMAL_WEEK = "normal_week"
LOST_CASE = "lost_case"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NOT_USABLE, MISSED, PIECES, LIMITS, NORMAL_WEEK, LOST_CASE, GO)

# Report bands (words only reach the report); the lower edge of each band is included.
LENGTH_BANDS: tuple[str, ...] = ("under_6_h", "6_h_to_1_day", "1_to_7_days", "over_7_days")
GAP_BANDS: tuple[str, ...] = setpoint_probe.GAP_BANDS
OFF_LIMIT, MISSING = "off_limit", "missing"
AT_LIMIT_WORD, NEAR_LIMIT_WORD, BELOW_LIMIT_WORD, UNKNOWN_WORD = "at_limit", "near_limit", "below_limit", "unknown"
NARROWER, EQUAL, WIDER = "narrower", "equal", "wider"

WEEK = dt.timedelta(days=7)
_HOUR = pd.Timedelta(hours=1)
_MINUTE = pd.Timedelta(minutes=1)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# rule D25 (pure; product imports inside functions)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def finite_series(frame: pd.DataFrame, key: str) -> pd.Series:
    """The finite samples of column ``key``, sorted by UTC timestamp, the first of a duplicate kept."""
    return setpoint_probe.finite_series(frame, key)


def at_the_limit(values: Any, level: float, side: str, step: float) -> np.ndarray:
    """Rule D25: at or beyond the limit, or no more than one step short of it (one bool per value)."""
    x = np.asarray(values, dtype="float64")
    if side == UPPER:
        return np.isfinite(x) & (x >= level - step)
    if side == LOWER:
        return np.isfinite(x) & (x <= level + step)
    raise ValueError(f"side must be {UPPER!r} or {LOWER!r}, got {side!r}")


def step_of(weeks: Sequence[pd.DataFrame], channel: str) -> float:
    """The second value of ``light_level.noise_floor`` over the channel's finite samples, one array per week."""
    from src.models.site_detection.light_level import noise_floor

    _, step = noise_floor([finite_series(w, channel).to_numpy() for w in weeks])
    return float(step)


def unbroken_runs(series: pd.Series, level: float, side: str,
                  step: float) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The unbroken runs of ``series`` (finite samples): ``budget.merge_runs`` of the at-limit timestamps at the
    site gap (what rule D25 called a stay; the cap is measured on them)."""
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES
    from src.models.site_detection.budget import merge_runs

    mask = at_the_limit(series.to_numpy(), level, side, step)
    return merge_runs(list(series.index[mask]), SITE_DETECTOR_EPISODE_GAP_MINUTES)


def merge_gap(cap: pd.Timedelta) -> pd.Timedelta:
    """Rule D25a: the larger of ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` and ``cap``."""
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES

    return max(pd.Timedelta(minutes=float(SITE_DETECTOR_EPISODE_GAP_MINUTES)), pd.Timedelta(cap))


def stays(series: pd.Series, level: float, side: str, step: float,
          cap: pd.Timedelta) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The stays of rule D25a: ``budget.merge_runs`` of the at-limit timestamps at :func:`merge_gap` of ``cap``.

    Only the timestamps of at-limit samples are read: what lies inside a gap (readings off the limit or no row)
    does not matter.
    """
    from src.models.site_detection.budget import merge_runs

    mask = at_the_limit(series.to_numpy(), level, side, step)
    return merge_runs(list(series.index[mask]), merge_gap(cap) / _MINUTE)


def _length(stay: tuple[Any, Any]) -> pd.Timedelta:
    return pd.Timestamp(stay[1]) - pd.Timestamp(stay[0])


def calibrate(frame: pd.DataFrame, channel: str, level: float, side: str,
              week_starts: Sequence[dt.datetime]) -> dict[str, Any]:
    """Step, cap and usability of rule D25a on the calibration weeks of ``frame`` (HOLDS LEVELS).

    The cap, its source, ``no_step`` and ``cap_fills_a_week`` are read on the unbroken runs (as rule D25);
    ``clean_stays_join`` is tested last, on the D25a stays of each calibration week frame by itself.
    """
    from src.config import STUCK_WALLCLOCK_MIN_HOURS

    weeks = [stuck_probe.week_frame(frame, s) for s in week_starts]
    step = step_of(weeks, channel)
    out: dict[str, Any] = {"step": step, "cap": None, "cap_source": None, "usable": False,
                           "not_usable_reason": None, "clean_weeks_with_a_stay": 0,
                           "cadence": setpoint_probe.cadence_seconds(weeks, channel), "merge_gap": None}
    if not step > 0.0:
        out["not_usable_reason"] = NO_STEP
        return out
    longest: pd.Timedelta | None = None
    fills = False
    with_a_stay = 0
    for w in weeks:
        s = finite_series(w, channel)
        week_stays = unbroken_runs(s, level, side, step)
        if week_stays:
            with_a_stay += 1
        for stay in week_stays:
            if pd.Timestamp(stay[0]) == s.index[0] and pd.Timestamp(stay[1]) == s.index[-1]:
                fills = True
            if longest is None or _length(stay) > longest:
                longest = _length(stay)
    out["clean_weeks_with_a_stay"] = with_a_stay
    if longest is None:
        out["cap"], out["cap_source"] = pd.Timedelta(hours=float(STUCK_WALLCLOCK_MIN_HOURS)), EXACT_GATE
    else:
        out["cap"], out["cap_source"] = longest, CLEAN_WEEKS
    out["merge_gap"] = merge_gap(out["cap"])
    if fills:
        out["not_usable_reason"] = CAP_FILLS_A_WEEK
        return out
    for w in weeks:
        if any(_length(st) > out["cap"] for st in stays(finite_series(w, channel), level, side, step, out["cap"])):
            out["not_usable_reason"] = CLEAN_STAYS_JOIN
            return out
    out["usable"] = True
    return out


def rule_episode(channel: str, start: Any, end: Any) -> dict[str, Any]:
    """The normalised form the score reads (the form of ``setpoint_probe.rule_episode``)."""
    return {"channels": [str(channel)], "start": _utc(start).isoformat(), "end": _utc(end).isoformat(),
            "sources": [SOURCE]}


def length_band(start: Any, end: Any) -> str:
    """under_6_h, 6_h_to_1_day, 1_to_7_days, over_7_days (the lower edge of each band included)."""
    length = _utc(end) - _utc(start)
    if length < dt.timedelta(hours=6):
        return LENGTH_BANDS[0]
    if length < dt.timedelta(days=1):
        return LENGTH_BANDS[1]
    if length < WEEK:
        return LENGTH_BANDS[2]
    return LENGTH_BANDS[3]


def width_word(step: float | None, channel: str | None) -> str:
    """The step against ``STUCK_WALLCLOCK_EPSILON[channel]``: narrower, equal, wider, or unknown.

    ``equal`` is ``math.isclose`` (a step taken from decimal readings carries float error, e.g. 0.010000000000005).
    """
    from src.config import STUCK_WALLCLOCK_EPSILON

    eps = STUCK_WALLCLOCK_EPSILON.get(str(channel)) if channel is not None else None
    if eps is None or step is None or not step > 0.0:
        return UNKNOWN_WORD
    if math.isclose(step, float(eps)):
        return EQUAL
    return NARROWER if step < float(eps) else WIDER


def joined_gaps(series: pd.Series, mask: np.ndarray, start: Any, end: Any) -> dict[str, int]:
    """The gaps of ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` or more between consecutive at-limit samples in
    ``[start, end]``: ``off_limit`` when a finite sample not at the limit lies strictly inside, else ``missing``
    (the split of :func:`gaps_between`). Counts only; the join itself never reads them."""
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES

    out = {OFF_LIMIT: 0, MISSING: 0}
    mask = np.asarray(mask, dtype=bool)
    at = series.index[mask].asi8
    off = series.index[~mask].asi8
    lo_ns, hi_ns = pd.Timestamp(start).value, pd.Timestamp(end).value
    at = at[(at >= lo_ns) & (at <= hi_ns)]
    site_gap_ns = pd.Timedelta(minutes=float(SITE_DETECTOR_EPISODE_GAP_MINUTES)).value
    for a, b in zip(at, at[1:]):
        if b - a >= site_gap_ns:
            inside = np.searchsorted(off, b, side="left") - np.searchsorted(off, a, side="right")
            out[OFF_LIMIT if inside > 0 else MISSING] += 1
    return out


def at_limit_percent(series: pd.Series, mask: np.ndarray, start: Any, end: Any) -> int:
    """The floor of 100 times the at-limit samples over the finite samples of ``series`` in ``[start, end]``."""
    idx = series.index
    inside = (idx >= pd.Timestamp(start)) & (idx <= pd.Timestamp(end)) & np.isfinite(series.to_numpy())
    total = int(inside.sum())
    return 0 if total == 0 else (100 * int((np.asarray(mask, dtype=bool) & inside).sum())) // total


def raw_base(*, channel: str | None, channels: int, level: float | None, side: str | None, file_start: Any,
             file_end: Any, stored: Sequence[Mapping[str, Any]] = (),
             stuck_rows: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The raw result of a probe that found no binding (nothing computed)."""
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES

    return {
        "no_binding": True,
        "channel": channel,
        "channels": int(channels),
        "level": level,
        "side": side,
        "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
        "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
        "gap_minutes": SITE_DETECTOR_EPISODE_GAP_MINUTES,
        "week_starts": [],
        "calibration_weeks": [],
        "step": None,
        "usable": False,
        "not_usable_reason": None,
        "cap": None,
        "cap_hours": None,
        "cap_source": None,
        "cap_below_exact_gate": False,
        "clean_weeks_with_a_stay": 0,
        "width_vs_exact_epsilon": UNKNOWN_WORD,
        "cadence": None,
        "series": pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC")),
        "at_limit": np.zeros(0, dtype=bool),
        "merge_gap": None,
        "runs": [],
        "stays": [],
        "episode_runs": [],
        "episodes": [],
        "episodes_at_site_gap": [],
        "episode_facts": [],
        "weeks": [],
        "stored": [dict(e) for e in stored],
        "stuck_rows": [dict(r) for r in stuck_rows],
    }


def analyse(frame: pd.DataFrame, *, channel: str, level: float, side: str, week_starts: Sequence[Any],
            file_start: Any, file_end: Any, channels: int = 1, stored: Sequence[Mapping[str, Any]] = (),
            stuck_rows: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """Rule D25a on ``frame`` (the whole file, column ``channel``) with the calibration weeks ``week_starts``.

    Returns the raw result (HOLDS LEVELS): ``episodes`` (the normalised rule episodes, from the D25a stays),
    ``cap_hours``, ``usable``, ``runs`` (the unbroken runs), ``episodes_at_site_gap`` (the normalised episodes
    rule D25 would give: the unbroken runs longer than the cap) and the rest the report reads. ``stored`` are the stored episodes (``episodes.read_episodes``
    form) and ``stuck_rows`` the stored ``stuck_tolerant`` rows of the channel
    (``{channels, start, end, frozen_level, dwell_width}``); both are only carried to the report.
    """
    from src.config import STUCK_WALLCLOCK_MIN_HOURS
    from tests.research.control_set import episodes

    raw = raw_base(channel=channel, channels=channels, level=level, side=side, file_start=file_start,
                   file_end=file_end, stored=stored, stuck_rows=stuck_rows)
    origin = episodes.week_origin(file_start)
    starts = sorted({_utc(s) for s in week_starts})
    raw["no_binding"] = channel is None or origin is None or not starts
    if raw["no_binding"]:
        return raw
    calib = calibrate(frame, channel, level, side, starts)
    series = finite_series(frame, channel)
    step = calib["step"]
    mask = at_the_limit(series.to_numpy(), level, side, step) if step > 0.0 else np.zeros(series.size, dtype=bool)
    cap = calib["cap"]
    unbroken = unbroken_runs(series, level, side, step) if step > 0.0 else []
    whole = stays(series, level, side, step, cap) if step > 0.0 else []
    usable = bool(calib["usable"])
    runs = [st for st in whole if _length(st) > cap] if usable else []
    at_site_gap = ([st for st in unbroken if _length(st) > cap]
                   if step > 0.0 and calib["not_usable_reason"] != CAP_FILLS_A_WEEK else [])
    calibration_weeks = sorted({int(episodes.week_index(origin, s)) for s in starts})
    raw.update(
        week_starts=starts,
        calibration_weeks=calibration_weeks,
        step=step,
        usable=usable,
        not_usable_reason=calib["not_usable_reason"],
        cap=cap,
        cap_hours=None if cap is None else cap / _HOUR,
        cap_source=calib["cap_source"],
        cap_below_exact_gate=bool(usable and cap < pd.Timedelta(hours=float(STUCK_WALLCLOCK_MIN_HOURS))),
        clean_weeks_with_a_stay=int(calib["clean_weeks_with_a_stay"]),
        width_vs_exact_epsilon=width_word(step, channel),
        cadence=calib["cadence"],
        series=series,
        at_limit=mask,
        merge_gap=calib["merge_gap"],
        runs=unbroken,
        stays=whole,
        episode_runs=runs,
    )
    last = series.index[-1] if series.size else None
    raw["episodes"] = [rule_episode(channel, s, e) for s, e in runs]
    raw["episodes_at_site_gap"] = [rule_episode(channel, s, e) for s, e in at_site_gap]
    raw["episode_facts"] = [
        {"week": int(episodes.week_index(origin, s)), "length": length_band(s, e),
         "reaches_file_end": last is not None and pd.Timestamp(e) == last,
         "starts_in_calibration_week": any(w <= _utc(s) < w + WEEK for w in starts),
         "joined_gaps": joined_gaps(series, mask, s, e),
         "at_limit_percent": at_limit_percent(series, mask, s, e)}
        for s, e in runs
    ]
    end = _utc(file_end)
    weeks: list[dict[str, Any]] = []
    for w in range(0, int(episodes.week_index(origin, end)) + 1 if end is not None else 0):
        start = origin + w * WEEK
        s = finite_series(stuck_probe.week_frame(frame, start), channel)
        week_stays = stays(s, level, side, step, cap) if step > 0.0 else []
        longest = max((_length(st) for st in week_stays), default=pd.Timedelta(0))
        weeks.append({
            "week": w,
            "start": start,
            "in_calibration": w in calibration_weeks,
            "at_limit_samples": int(at_the_limit(s.to_numpy(), level, side, step).sum()) if step > 0.0 else 0,
            "longest_stay_minutes": int(math.floor(longest / _MINUTE)),
            "stays_over_cap": sum(1 for st in week_stays if _length(st) > cap) if usable else 0,
        })
    raw["weeks"] = weeks
    return raw


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def _target_channels(cases: Sequence[Mapping[str, Any]], target_id: str = TARGET_ID) -> list[str]:
    for c in cases:
        if c.get("id") == target_id:
            return [str(k) for k in (c["expected"].get("channels") or [])]
    return []


def choose_channel(bindings: Sequence[Any], target_channels: Sequence[str]) -> dict[str, Any]:
    """``{'channel', 'channels', 'level', 'side'}`` from the inventory bindings (rule D25's channel)."""
    from src.config import SITE_DETECTOR_SCORABLE_ROLES, SITE_DETECTOR_USABLE_STATUSES, SITE_SATURATION_REST_LEVELS

    def has_level(b: Any) -> bool:
        entry = SITE_SATURATION_REST_LEVELS.get(str(b.quantity))
        return entry is not None and (entry[2] is None or str(b.unit) == entry[2])

    candidates = [b for b in bindings
                  if str(b.status) in tuple(SITE_DETECTOR_USABLE_STATUSES)
                  and b.role in tuple(SITE_DETECTOR_SCORABLE_ROLES)
                  and (b.role, b.quantity) == (ROLE, QUANTITY) and has_level(b)]
    chosen = candidates
    if len(candidates) > 1:
        wanted = {str(c) for c in target_channels}
        chosen = [b for b in candidates if str(b.channel_key) in wanted]
    if not chosen:
        return {"channel": None, "channels": len(candidates), "level": None, "side": None}
    level, side, _ = SITE_SATURATION_REST_LEVELS[str(chosen[0].quantity)]
    return {"channel": str(chosen[0].channel_key), "channels": len(candidates), "level": float(level),
            "side": str(side)}


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


def _stuck_row(r: Any, file_end: dt.datetime) -> dict[str, Any]:
    evidence = r.evidence if isinstance(r.evidence, Mapping) else {}
    ongoing = bool(r.is_ongoing) or r.end_ts is None
    return {"channels": [str(c) for c in (r.channels or ([r.channel] if r.channel else []))],
            "start": _utc(r.onset_ts).isoformat(),
            "end": (file_end if ongoing else _utc(r.end_ts)).isoformat(),
            "frozen_level": evidence.get("frozen_level"), "dwell_width": evidence.get("dwell_width")}


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings
    from src.db.models import SiteDetector, SiteDetectorEpisode
    from tests.research.control_set import episodes

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    chosen = choose_channel(bindings, _target_channels(cases))
    channel = chosen["channel"]
    stored = await episodes.read_episodes(db, tenant_id=tenant, greenhouse_id=gh, file_end=file_end)
    base = {"channel": channel, "channels": chosen["channels"], "level": chosen["level"], "side": chosen["side"],
            "file_start": file_start, "file_end": file_end, "stored": stored}
    if channel is None or file_start is None or file_end is None:
        return raw_base(**base)
    rows = (await db.execute(select(SiteDetector).where(
        SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
        SiteDetector.detector_id == CALIBRATION_DETECTOR,
    ))).scalars().all()
    mine = sorted((r for r in rows if [str(c) for c in (r.channels or [])] == [channel]),
                  key=lambda r: str(r.binding_key))
    week_starts = stuck_probe._week_starts(copy.deepcopy(mine[0].budget)) if mine else []
    site_rows = (await db.execute(select(SiteDetectorEpisode).where(
        SiteDetectorEpisode.tenant_id == tenant, SiteDetectorEpisode.greenhouse_id == gh,
        SiteDetectorEpisode.detector_id == CALIBRATION_DETECTOR,
    ))).scalars().all()
    stuck_rows = [_stuck_row(r, file_end) for r in site_rows]
    stuck_rows = [r for r in stuck_rows if channel in r["channels"]]
    if not week_starts:
        return raw_base(**base, stuck_rows=stuck_rows)
    frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                     until=file_end + _TICK, channel_keys=[channel])
    return await asyncio.to_thread(
        analyse, frame, channel=channel, level=chosen["level"], side=chosen["side"], week_starts=week_starts,
        file_start=file_start, file_end=file_end, channels=chosen["channels"], stored=stored,
        stuck_rows=stuck_rows,
    )


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, usable: bool, r01: Mapping[str, Any], normal_week: bool,
               cases_lost: Sequence[str]) -> str:
    """The first that applies: no_binding, not_usable, missed, pieces, limits, normal_week, lost_case, go."""
    if no_binding:
        return NO_BINDING
    if not usable:
        return NOT_USABLE
    matched = int(r01.get("matched") or 0)
    if matched == 0:
        return MISSED
    if matched > 1:
        return PIECES
    if r01.get("result") == score.FAIL:
        return LIMITS
    if normal_week:
        return NORMAL_WEEK
    if cases_lost:
        return LOST_CASE
    return GO


def _ts(value: Any) -> pd.Timestamp:
    return pd.Timestamp(score._ts(value))


def _overlaps_span(episode: Mapping[str, Any], lo: Any, hi: Any) -> bool:
    return score._overlaps(episode, score._ts(lo), score._ts(hi))


def gaps_between(raw: Mapping[str, Any], lo: Any, hi: Any) -> dict[str, dict[str, int]]:
    """Gaps between consecutive at-limit samples longer than one cadence step, both ends in ``[lo, hi]``.

    Per gap band: ``off_limit`` when a finite sample not at the limit lies strictly inside the gap, else ``missing``.
    """
    out = {band: {OFF_LIMIT: 0, MISSING: 0} for band in GAP_BANDS}
    cadence = raw.get("cadence")
    series = raw.get("series")
    if cadence is None or series is None or not series.size:
        return out
    mask = np.asarray(raw.get("at_limit"), dtype=bool)
    at = series.index[mask].asi8
    off = series.index[~mask].asi8
    lo_ns, hi_ns = _ts(lo).value, _ts(hi).value
    for a, b in zip(at, at[1:]):
        seconds = (b - a) / 1e9
        if seconds > cadence and lo_ns <= a and b <= hi_ns:
            inside = np.searchsorted(off, b, side="left") - np.searchsorted(off, a, side="right")
            out[setpoint_probe.gap_band(seconds / 60.0)][OFF_LIMIT if inside > 0 else MISSING] += 1
    return out


def row_at_limit(raw: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Every finite sample of the channel in ``[start, end]`` of ``row`` is at the limit, and there is one."""
    series = raw.get("series")
    if raw.get("channel") not in (row.get("channels") or []) or series is None or not series.size:
        return False
    if raw.get("step") is None or not raw["step"] > 0.0:
        return False
    idx = series.index
    inside = (idx >= _ts(row["start"])) & (idx <= _ts(row["end"]))
    mask = np.asarray(raw.get("at_limit"), dtype=bool)
    return bool(inside.any() and mask[inside].all())


def level_word(raw: Mapping[str, Any], row: Mapping[str, Any] | None) -> str:
    """at_limit (by D25), near_limit (within ``dwell_width`` of the level), below_limit, or unknown."""
    if row is None:
        return UNKNOWN_WORD
    frozen = stuck_probe._finite(row.get("frozen_level"))
    level, step, side = raw.get("level"), raw.get("step"), raw.get("side")
    if frozen is None or level is None or step is None or not step > 0.0 or side not in (UPPER, LOWER):
        return UNKNOWN_WORD
    if bool(at_the_limit([frozen], float(level), side, float(step))[0]):
        return AT_LIMIT_WORD
    width = stuck_probe._finite(row.get("dwell_width"))
    if width is None:
        return UNKNOWN_WORD
    return NEAR_LIMIT_WORD if abs(frozen - float(level)) <= width else BELOW_LIMIT_WORD


def _same_row(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return (sorted(a.get("channels") or []) == sorted(b.get("channels") or [])
            and _ts(a["start"]) == _ts(b["start"]) and _ts(a["end"]) == _ts(b["end"]))


def _week(origin: dt.datetime | None, value: Any) -> int | None:
    from tests.research.control_set import episodes

    return None if origin is None else int(episodes.week_index(origin, value))


def _scored(case: Mapping[str, Any], eps: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
            raw: Mapping[str, Any]) -> dict[str, Any]:
    if raw.get("file_start") is None or raw.get("file_end") is None:
        return score.score_case(case, eps, types, file_start=None, file_end=None, error="no_file_span")
    return score.score_case(case, eps, types, file_start=raw["file_start"], file_end=raw["file_end"])


def _short(scored: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": str(scored["result"]), "reason": scored["reason"], "matched": int(scored["matched"])}


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], *,
                 set_version: Any, cases_sha256: str, commit: str, target_id: str | None = None,
                 step2_id: str | None = None) -> dict[str, Any]:
    """The counts-only report of a raw result; :func:`check_counts_only` runs before it is returned.

    The case ids default to :data:`TARGET_ID` and :data:`STEP2_ID`.
    """
    from tests.research.control_set import episodes

    target_id = TARGET_ID if target_id is None else target_id
    step2_id = STEP2_ID if step2_id is None else step2_id
    by_id = {str(c["id"]): c for c in cases}
    real = [c for c in cases if c.get("kind", REAL) == REAL]
    target = by_id[target_id]
    channel = raw.get("channel")
    origin = episodes.week_origin(raw.get("file_start"))
    gap = pd.Timedelta(minutes=float(raw.get("gap_minutes") or 0))
    eps = [dict(e) for e in raw.get("episodes") or []]
    stored = [dict(e) for e in raw.get("stored") or []]
    no_binding = bool(raw.get("no_binding"))
    usable = bool(raw.get("usable")) and not no_binding
    cap = raw.get("cap")

    r01 = _short(_scored(target, eps, types, raw))
    p_lo, p_hi = target["expected"]["period"]["start"], target["expected"]["period"]["end"]
    w_lo, w_hi = score._window(target)
    whole = [rule_episode(channel, s, e) for s, e in raw.get("stays") or []] if channel is not None else []
    stays_in_r01 = sum(1 for e in whole if _overlaps_span(e, p_lo, p_hi))
    stays_over_cap_in_r01 = sum(1 for e in eps if _overlaps_span(e, p_lo, p_hi))
    unbroken = [rule_episode(channel, s, e) for s, e in raw.get("runs") or []] if channel is not None else []
    runs_in_r01 = sum(1 for e in unbroken if _overlaps_span(e, p_lo, p_hi))
    at_site_gap = [dict(e) for e in raw.get("episodes_at_site_gap") or []]
    r01_matched_at_site_gap = int(_scored(target, at_site_gap, types, raw)["matched"])
    gap_of_merge = raw.get("merge_gap")

    windows = {}
    normal_week = False
    lost: list[str] = []
    gained: list[str] = []
    for c in real:
        exp = c["expected"]
        if channel is not None and channel in [*(exp.get("channels") or []), *(exp.get("silent_channels") or [])]:
            lo, hi = score._window(c)
            windows[str(c["id"])] = sum(1 for e in eps if score._overlaps(e, lo, hi))
        if exp.get("episodes") == "0" and any(score.matches(c, e, types) for e in eps):
            normal_week = True
        if raw.get("file_start") is None or raw.get("file_end") is None:
            continue
        before = _scored(c, stored, types, raw)["result"]
        after = _scored(c, stored + eps, types, raw)["result"]
        if before == score.PASS and after == score.FAIL:
            lost.append(str(c["id"]))
        elif before == score.FAIL and after == score.PASS:
            gained.append(str(c["id"]))

    exact = [e for e in stored if EXACT_SOURCE in (e.get("sources") or []) and channel in (e.get("channels") or [])]
    exact_at = [e for e in exact if row_at_limit(raw, e)]
    covered = [e for e in exact_at if any(score._overlaps(r, score._ts(e["start"]), score._ts(e["end"]))
                                          for r in eps)]
    exact_rule = {
        "rows": len(exact),
        "at_limit": len(exact_at),
        "at_limit_in_r01": sum(1 for e in exact_at if score._overlaps(e, w_lo, w_hi)),
        "at_limit_covered": len(covered),
        "at_limit_not_covered": [
            {"week": _week(origin, e["start"]), "length": length_band(e["start"], e["end"])}
            for e in sorted(exact_at, key=lambda e: _ts(e["start"])) if not any(e is c for c in covered)
        ],
        "not_at_limit_in_r01": sum(1 for e in exact if score._overlaps(e, w_lo, w_hi)
                                   and not any(e is a for a in exact_at)),
    }

    facts = list(raw.get("episode_facts") or [])
    every_episode = [
        {"week": int(f["week"]), "length": str(f["length"]), "reaches_file_end": bool(f["reaches_file_end"]),
         "overlaps_r01": bool(score._overlaps(e, w_lo, w_hi)),
         "starts_in_calibration_week": bool(f["starts_in_calibration_week"]),
         "exact_rows_covered": sum(1 for x in exact if score._overlaps(e, score._ts(x["start"]),
                                                                       score._ts(x["end"]))),
         "joined_gaps": {OFF_LIMIT: int(f["joined_gaps"][OFF_LIMIT]), MISSING: int(f["joined_gaps"][MISSING])},
         "at_limit_percent": int(f["at_limit_percent"])}
        for e, f in sorted(zip(eps, facts, strict=True), key=lambda pair: _ts(pair[0]["start"]))
    ]

    runs = [(_ts(e["start"]), _ts(e["end"])) for e in eps]
    pieces: dict[str, list[dict[str, Any]]] = {s: [] for s in PIECE_SOURCES}
    for e in sorted(stored, key=lambda e: _ts(e["start"])):
        for source in PIECE_SOURCES:
            if source not in (e.get("sources") or []) or not score.matches(target, e, types):
                continue
            s, t = _ts(e["start"]), _ts(e["end"])
            entry: dict[str, Any] = {
                "channels": [str(c) for c in e.get("channels") or []],
                "week": _week(origin, e["start"]),
                "length": length_band(e["start"], e["end"]),
                "mode": None if e.get("mode") is None else str(e["mode"]),
                "inside_rule_episode": any(a <= s and t <= b for a, b in runs),
                "at_stay_edge": any(abs(x - y) < gap for a, b in runs for x in (s, t) for y in (a, b)),
            }
            if source == CALIBRATION_DETECTOR:
                row = next((r for r in raw.get("stuck_rows") or [] if _same_row(r, e)), None)
                entry["level_word"] = level_word(raw, row)
            pieces[source].append(entry)

    step2 = by_id.get(step2_id)
    if step2 is None:
        r04: dict[str, Any] = {"matched_today": None, "stuck_fault": [], "matched_without_at_limit_freezes": None}
    else:
        today = _scored(step2, stored, types, raw)
        s2_start = score._ts(step2["expected"]["period"]["start"])
        r04 = {
            "matched_today": _short(today),
            "stuck_fault": [
                {"week": _week(origin, e["start"]), "length": length_band(e["start"], e["end"]),
                 "at_limit": row_at_limit(raw, e), "overlaps_r01_window": bool(score._overlaps(e, w_lo, w_hi)),
                 "starts_after_r04_start": score._ts(e["start"]) > s2_start}
                for e in sorted(stored, key=lambda e: _ts(e["start"]))
                if EXACT_SOURCE in (e.get("sources") or []) and score.matches(step2, e, types)
            ],
            "matched_without_at_limit_freezes": int(_scored(
                step2, [e for e in stored if not any(e is a for a in exact_at)], types, raw)["matched"]),
        }

    weeks = []
    for w in raw.get("weeks") or []:
        lo, hi = w["start"], w["start"] + WEEK
        weeks.append({
            "week": int(w["week"]),
            "in_calibration": bool(w["in_calibration"]),
            "at_limit_samples": int(w["at_limit_samples"]),
            "longest_stay_minutes": int(w["longest_stay_minutes"]),
            "stays_over_cap": int(w["stays_over_cap"]) if usable else 0,
            "exact_at_limit_rows": sum(1 for e in exact_at if score._ts(e["start"]) < hi
                                       and score._ts(e["end"]) >= lo),
        })

    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(no_binding=no_binding, usable=usable, r01=r01, normal_week=normal_week,
                              cases_lost=lost),
        "channel": None if channel is None else str(channel),
        "channels": int(raw.get("channels") or 0),
        "calibration_weeks": [int(w) for w in raw.get("calibration_weeks") or []],
        "usable": usable,
        "not_usable_reason": None if raw.get("not_usable_reason") is None else str(raw["not_usable_reason"]),
        "cap_source": None if raw.get("cap_source") is None else str(raw["cap_source"]),
        "cap_minutes": int(math.floor(cap / _MINUTE)) if usable and cap is not None else None,
        "clean_weeks_with_a_stay": int(raw.get("clean_weeks_with_a_stay") or 0),
        "cap_below_exact_gate": bool(raw.get("cap_below_exact_gate")) and usable,
        "width_vs_exact_epsilon": str(raw.get("width_vs_exact_epsilon") or UNKNOWN_WORD),
        "merge_gap_minutes": None if gap_of_merge is None else int(math.floor(gap_of_merge / _MINUTE)),
        "r01": r01,
        "r01_matched_at_site_gap": r01_matched_at_site_gap,
        "episodes_total_at_site_gap": len(at_site_gap),
        "runs_in_r01": runs_in_r01,
        "stays_in_r01": stays_in_r01,
        "stays_over_cap_in_r01": stays_over_cap_in_r01,
        "gaps_in_r01": gaps_between(raw, p_lo, p_hi),
        "gaps_in_r01_window": gaps_between(raw, w_lo, w_hi),
        "windows": windows,
        "cases_lost": sorted(lost),
        "cases_gained": sorted(gained),
        "episodes": every_episode,
        "exact_rule": exact_rule,
        "r01_other_pieces": pieces,
        "r04": r04,
        "weeks": weeks,
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (as ``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _bands(gaps: Mapping[str, Mapping[str, int]]) -> str:
    return " ".join(f"{band}={v[OFF_LIMIT]}/{v[MISSING]}" for band, v in gaps.items())


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict and the rule; ``episode``, ``gaps``, ``gaps_window``, ``exact_not_covered``,
    ``piece``, ``r04`` and ``week`` lines."""
    r01 = report["r01"]
    not_covered = report["exact_rule"]["at_limit_not_covered"]
    lines = [
        f"pinned probe: verdict={report['verdict']} rule={report['rule']} r01={r01['result']} "
        f"reason={r01['reason'] or '-'} matched={r01['matched']} "
        f"matched_at_site_gap={report['r01_matched_at_site_gap']} cap_source={report['cap_source']} "
        f"cap_minutes={report['cap_minutes']} merge_gap_minutes={report['merge_gap_minutes']} "
        f"stays_in_r01={report['stays_in_r01']} "
        f"stays_over_cap_in_r01={report['stays_over_cap_in_r01']} "
        f"cases_lost={','.join(report['cases_lost']) or '-'} at_limit_not_covered={len(not_covered)} "
        f"channel={report['channel']} channels={report['channels']} usable={report['usable']} "
        f"not_usable_reason={report['not_usable_reason'] or '-'}"
    ]
    for e in report["episodes"]:
        lines.append(f"episode week={e['week']} length={e['length']} reaches_file_end={e['reaches_file_end']} "
                     f"overlaps_r01={e['overlaps_r01']} starts_in_calibration_week={e['starts_in_calibration_week']} "
                     f"exact_rows_covered={e['exact_rows_covered']} "
                     f"joined_off_limit={e['joined_gaps'][OFF_LIMIT]} joined_missing={e['joined_gaps'][MISSING]} "
                     f"at_limit_percent={e['at_limit_percent']}")
    lines.append("gaps (off_limit/missing) " + _bands(report["gaps_in_r01"]))
    lines.append("gaps_window (off_limit/missing) " + _bands(report["gaps_in_r01_window"]))
    for e in not_covered:
        lines.append(f"exact_not_covered week={e['week']} length={e['length']}")
    for source, entries in report["r01_other_pieces"].items():
        for p in entries:
            lines.append(f"piece source={source} channels={','.join(p['channels'])} week={p['week']} "
                         f"length={p['length']} mode={p['mode']} inside_rule_episode={p['inside_rule_episode']} "
                         f"at_stay_edge={p['at_stay_edge']} level_word={p.get('level_word', '-')}")
    r04 = report["r04"]
    today = r04["matched_today"] or {}
    lines.append(f"r04 result={today.get('result')} matched={today.get('matched')} "
                 f"matched_without_at_limit_freezes={r04['matched_without_at_limit_freezes']} "
                 + " ".join(f"stuck_fault(week={s['week']},length={s['length']},at_limit={s['at_limit']},"
                            f"overlaps_r01_window={s['overlaps_r01_window']},"
                            f"starts_after_r04_start={s['starts_after_r04_start']})" for s in r04["stuck_fault"]))
    for w in report["weeks"]:
        lines.append(f"week {w['week']} in_calibration={w['in_calibration']} at_limit_samples={w['at_limit_samples']} "
                     f"longest_stay_minutes={w['longest_stay_minutes']} stays_over_cap={w['stays_over_cap']} "
                     f"exact_at_limit_rows={w['exact_at_limit_rows']}")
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the pinned probe report")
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
