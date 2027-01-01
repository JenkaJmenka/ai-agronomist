"""Probe of rule NC1 (the noise level of each channel taken from the site's clean weeks), two arms, counts only
(ADR-101 section 11.14; T-NC-1).

Two arms, each in a fresh child process (started as ``statistical_arms.run_child`` starts its children):

- ``today``: sets nothing; the code as merged;
- ``clean_weeks``: the typed noise stage of the upload off through the existing ``noise`` switch of
  ``switches`` (``switches.apply_switch('noise')``, applied before any other module under ``src`` is
  imported), PLUS rule NC1 applied in test code to the stored rows of each upload, with the clean weeks
  the runner itself chose in that upload. The arm scores the stored episodes plus one episode per NC1
  episode (source :data:`SOURCE`, site table, mode ``shadow``).

Each child does what ``run.run_arm`` does in its steps (a) to (g), with ``calibration=True`` on both uploads
and a probe callable (:func:`make_probe`) read in the upload's own scratch session. No file under ``src/``
changes, no production flag is touched, and nothing of rule NC1 is a parameter of this module: no function,
command-line option or environment variable varies it.

Rule NC1, as fixed by ADR-101 section 11.14.3:

- channels: every binding of ``selection.scorable(load_channel_bindings(...))`` whose (role, quantity) is in
  :data:`CHANNELS`, sorted by channel key; each channel alone (:func:`choose_channels`);
- series: the channel's finite samples of ``load_channel_frame`` over the whole file, in time order, the first
  of a duplicated timestamp kept;
- window ending at sample ``i``: the ``N = SEQ_LEN`` samples ``i - N + 1 .. i``; VALID when every step between
  neighbouring samples inside it is strictly shorter than ``SITE_DETECTOR_EPISODE_GAP_MINUTES`` minutes;
- statistic of a valid window: ``numpy.var`` (ddof 0) of the second differences of the window after
  ``scipy.signal.filtfilt`` with ``butter(2, NoiseDetector.HP_CUTOFF, btype='high')``, divided by the sum of
  squares of :data:`D2_COEFFICIENTS` (computed from that tuple); an invalid window has none (NaN)
  (:func:`window_statistic`);
- clean weeks: the keys of ``budget['week_counts']`` of the stored ``stuck_tolerant`` row whose channels are
  exactly ``[channel]`` (the first by binding_key); each week frame is ``stuck_probe.week_frame`` of the
  channel frame, read by itself; no row or no key: reason :data:`NO_WEEKS`;
- calibration: baseline = the median of the finite statistics of all clean weeks pooled; ratio = their maximum
  divided by baseline; usable when at least ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` clean weeks hold a finite
  statistic (else :data:`FEW_WEEKS`) and baseline is above 0 (else :data:`FLAT_BASELINE`)
  (:func:`calibrate_levels`);
- alert sample: the last sample of a valid window whose ``statistic / baseline > ratio``;
- episode: the alert timestamps merged by ``budget.merge_runs`` at ``SITE_DETECTOR_EPISODE_GAP_MINUTES``;
  start = the first sample of the first alerting window of the run; end = the run's last alert sample;
  ongoing when that is the channel's last sample (:func:`rule_episodes`);
- out of fold, per clean week W: the level from the other clean weeks (None when they give no usable level)
  and the number of episodes on W's own frame (:func:`fold_counts`).

Labels (ADR-047 D4, unchanged): every stored ``site_detector_episodes`` row whose detector_id is in
:data:`LABELLED` gets the first element of ``real_data_check.classify(detector_id, measures)`` on the measures of
``real_data_check.measure_episodes`` (``alerts=[]``, ``mapping={}``) of the rows ``read_site_episodes`` and
``read_detector_rows`` return, on the label frame read as ``merge_probe`` and ``slope_probe`` read it. No label
rule or limit is redefined here.

The verdict is one word, the first that applies: ``not_run``, ``no_binding``, ``not_comparable``,
``true_lost``, ``lost_case``, ``noise_missed``, ``no_gain``, ``go``.

The raw results and the children's detail files HOLD LEVELS (statistics, baselines, ratios, timestamps) and
stay in the work directory outside the repository; only the counts-only report is written and printed (ids,
names, counts, integer week numbers, booleans and band, reason, status and verdict words; checked by
:func:`check_counts_only` before it is written).

Command lines::

    # the report (PASS1_TENANT_CSV names the tenant file)
    python -m tests.research.control_set.noise_probe --out-dir <dir outside the repository> [--cases <path>] \
        [--timeout <seconds per arm>]

    # one arm (started by run_child, not by hand)
    python -m tests.research.control_set.noise_probe --arm-child <name> --json-out <file> [--cases <path>]

Import rule: importing this module imports nothing under ``src`` (the child must set the switch first; the
rule of ``statistical_arms``). Product imports are inside functions and limited to ``src.config``
(``SEQ_LEN``, ``SITE_DETECTOR_EPISODE_GAP_MINUTES``, ``SITE_DETECTOR_MIN_CLEAN_WEEKS``),
``src.models.noise_detector`` (``NoiseDetector``, for its ``HP_CUTOFF``), ``src.models.site_detection.budget``
(``merge_runs``, ``budget_stats``, ``meets_budget``), ``src.models.site_detection.selection`` (``scorable``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``),
``src.api.services.site_detection_data`` (``load_channel_frame``) and ``src.db.models`` (``SiteDetector``);
plus ``tests.research.product.real_data_check``, ``episodes`` and ``generated`` of this package and
``tests.research.injection.corpus`` (which import the product), all imported inside functions too.
``calibrate_noise_baseline`` is called by the tests only.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import butter, filtfilt

from tests.research.control_set import (
    leave_one_out,
    pinned_probe,
    run,
    schema,
    score,
    setpoint_probe,
    statistical_arms,
    stuck_probe,
    switches,
)

MODULE = "tests.research.control_set.noise_probe"
REPORT_FILE = "control_set_noise_probe.json"
WORK_DIR_NAME = "noise_probe_work"

RULE = "NC1"
SOURCE = "noise"
TARGET_ID = "R13"

ARM_TODAY = "today"
ARM_CLEAN = "clean_weeks"
ARMS: tuple[str, ...] = (ARM_TODAY, ARM_CLEAN)
SWITCH = "noise"    # the arm name of switches.py

# The channel kinds of rule NC1, by role and quantity (ADR-101 section 11.14.2 D78); never a channel key.
CHANNELS: tuple[tuple[str, str], ...] = (("indoor_sensor", "air_temperature"),
                                         ("indoor_sensor", "relative_humidity"))
CALIBRATION_DETECTOR = "stuck_tolerant"
LABELLED: tuple[str, ...] = ("stuck_tolerant", "pair_air_canopy")
NOISE_TYPE = "noise"

# The statistic of the noise stage (noise_detector.py): a 2nd-order high-pass and the second-difference
# filter (1, -2, 1); the normalising gain is computed from that tuple.
HIGHPASS_ORDER = 2
D2_COEFFICIENTS: tuple[int, ...] = (1, -2, 1)

NO_WEEKS = "no_weeks"
FEW_WEEKS = "few_weeks"
FLAT_BASELINE = "flat_baseline"

NOT_RUN = "not_run"
NO_BINDING = "no_binding"
NOT_COMPARABLE = "not_comparable"
TRUE_LOST = "true_lost"
LOST_CASE = "lost_case"
NOISE_MISSED = "noise_missed"
NO_GAIN = "no_gain"
GO = "go"
VERDICTS: tuple[str, ...] = (NOT_RUN, NO_BINDING, NOT_COMPARABLE, TRUE_LOST, LOST_CASE, NOISE_MISSED, NO_GAIN, GO)

# The label words of ADR-047 D4 (real_data_check.VERDICTS; a test pins the equality).
LABEL_WORDS: tuple[str, ...] = ("true", "false", "unclear")
TRUE, FALSE, UNCLEAR = LABEL_WORDS
UNDER_TRUE, UNDER_FALSE, UNDER_UNCLEAR, ALONE = "under_true", "under_false", "under_unclear", "alone"
ROW_WORDS: tuple[str, ...] = (UNDER_TRUE, UNDER_FALSE, UNDER_UNCLEAR, ALONE)

RULE_MODE = "shadow"
REAL, GENERATED = run.REAL, run.GENERATED
STATUS_OK = switches.STATUS_OK
STATUS_UNAVAILABLE = switches.STATUS_UNAVAILABLE
STATUS_ERROR = leave_one_out.STATUS_ERROR
STATUS_INCOMPLETE = leave_one_out.STATUS_INCOMPLETE

WEEK = dt.timedelta(days=7)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# small helpers (pure)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def _iso(value: Any) -> str | None:
    t = _utc(value)
    return None if t is None else t.isoformat()


def _empty_series() -> pd.Series:
    return pd.Series([], dtype="float64", index=pd.DatetimeIndex([], tz="UTC"))


def clean_series(series: pd.Series) -> pd.Series:
    """The finite samples of ``series`` in time order (UTC), the first of a duplicated timestamp kept."""
    if series is None or len(series) == 0:
        return _empty_series()
    values = pd.to_numeric(pd.Series(series), errors="coerce").to_numpy(dtype="float64")
    s = pd.Series(values, index=pd.DatetimeIndex(pd.to_datetime(series.index, utc=True)))
    s = s.sort_index(kind="stable")
    s = s[np.isfinite(s.to_numpy())]
    return s[~s.index.duplicated(keep="first")]


def finite_series(frame: pd.DataFrame | None, key: str) -> pd.Series:
    """The series of rule NC1 for column ``key`` of ``frame`` (:func:`clean_series`); empty without the column."""
    if frame is None or frame.empty or key not in frame.columns:
        return _empty_series()
    return clean_series(frame[key])


def _week_series(frame: pd.DataFrame | None, start: dt.datetime, key: str) -> pd.Series:
    if frame is None or frame.empty or key not in frame.columns:
        return _empty_series()
    return finite_series(stuck_probe.week_frame(frame, start), key)


def _overlaps(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Closed spans: ``a.start <= b.end`` and ``a.end >= b.start``."""
    return _utc(a["start"]) <= _utc(b["end"]) and _utc(a["end"]) >= _utc(b["start"])


def _in_week(e: Mapping[str, Any], start: Any) -> bool:
    """The episode meets the week ``[start, start + 7 days)``."""
    ws = _utc(start)
    return _utc(e["start"]) < ws + WEEK and _utc(e["end"]) >= ws


# ---------------------------------------------------------------------------
# rule NC1 (pure; the product values are arguments)
# ---------------------------------------------------------------------------


def window_statistic(series: pd.Series, *, window: int, gap_minutes: float, hp_cutoff: float) -> pd.Series:
    """The statistic of rule NC1 of every window of ``series``, on the window-end timestamps.

    One value per sample ``i >= window - 1`` of the finite series; NaN where the window is not valid (a step
    inside it of ``gap_minutes`` or more). All windows at once: numpy sliding windows, ``filtfilt`` along the
    window axis.
    """
    s = clean_series(series)
    n = int(window)
    if n < 1:
        raise ValueError(f"window must be at least 1, got {window!r}")
    if s.size < n:
        return _empty_series()
    windows = sliding_window_view(s.to_numpy(), n)
    b, a = butter(HIGHPASS_ORDER, float(hp_cutoff), btype="high")
    filtered = filtfilt(b, a, windows, axis=1)
    gain = float(np.sum(np.square(np.asarray(D2_COEFFICIENTS, dtype="float64"))))
    stat = np.var(np.diff(filtered, n=2, axis=1), axis=1) / gain
    if n > 1:
        steps = np.diff(s.index.asi8)
        long_step = steps >= pd.Timedelta(minutes=float(gap_minutes)).value
        invalid = sliding_window_view(long_step, n - 1).any(axis=1)
        stat = np.where(invalid, np.nan, stat)
    return pd.Series(stat, index=s.index[n - 1:])


def calibrate_levels(week_statistics: Sequence[Any], *, min_weeks: int) -> dict[str, Any]:
    """The level of rule NC1 from the statistics of the clean weeks (one array or Series per week).

    ``{usable, reason, baseline, ratio, weeks_with_windows, clean_windows}``: baseline = the median of the
    finite statistics of all weeks pooled, ratio = their maximum over baseline. Reason :data:`NO_WEEKS` without
    weeks, :data:`FEW_WEEKS` when fewer than ``min_weeks`` weeks hold a finite statistic, :data:`FLAT_BASELINE`
    when baseline is not above 0.
    """
    finite = []
    for w in week_statistics:
        arr = np.asarray(w, dtype="float64").ravel()
        finite.append(arr[np.isfinite(arr)])
    pooled = np.concatenate(finite) if finite else np.zeros(0, dtype="float64")
    out: dict[str, Any] = {"usable": False, "reason": None, "baseline": None, "ratio": None,
                           "weeks_with_windows": sum(1 for f in finite if f.size),
                           "clean_windows": int(pooled.size)}
    if not finite:
        out["reason"] = NO_WEEKS
        return out
    if pooled.size:
        out["baseline"] = float(np.median(pooled))
        if out["baseline"] > 0.0:
            out["ratio"] = float(np.max(pooled)) / out["baseline"]
    if out["weeks_with_windows"] < int(min_weeks):
        out["reason"] = FEW_WEEKS
        return out
    if not out["baseline"] > 0.0:
        out["reason"] = FLAT_BASELINE
        return out
    out["usable"] = True
    return out


def rule_episodes(series: pd.Series, levels: Mapping[str, Any] | None, *, window: int, gap_minutes: float,
                  hp_cutoff: float) -> list[dict[str, Any]]:
    """The episodes of rule NC1 on ``series`` with ``levels`` (:func:`calibrate_levels`); none without a usable
    level. Each ``{start, first_alert, end, ongoing}`` (timestamps)."""
    if not levels or not levels.get("usable"):
        return []
    # The rule merges with the product's own merge (ADR-101 section 11.14.3): its only product import.
    from src.models.site_detection.budget import merge_runs

    s = clean_series(series)
    stat = window_statistic(s, window=window, gap_minutes=gap_minutes, hp_cutoff=hp_cutoff)
    if stat.empty:
        return []
    baseline, ratio = float(levels["baseline"]), float(levels["ratio"])
    with np.errstate(invalid="ignore"):
        alert = stat.to_numpy() / baseline > ratio
    runs = merge_runs(list(stat.index[alert]), gap_minutes)
    n = int(window)
    last = s.index[-1]
    out = []
    for first, end in runs:
        i = s.index.get_loc(pd.Timestamp(first))
        out.append({"start": s.index[i - n + 1], "first_alert": pd.Timestamp(first), "end": pd.Timestamp(end),
                    "ongoing": bool(pd.Timestamp(end) == last)})
    return out


def fold_counts(week_series: Sequence[pd.Series], *, window: int, gap_minutes: float, hp_cutoff: float,
                min_weeks: int) -> list[int | None]:
    """Per clean week W (in order): the number of rule episodes on W's own series with the level of the OTHER
    clean weeks, or None when they give no usable level."""
    cleaned = [clean_series(w) for w in week_series]
    stats = [window_statistic(w, window=window, gap_minutes=gap_minutes, hp_cutoff=hp_cutoff) for w in cleaned]
    out: list[int | None] = []
    for i, w in enumerate(cleaned):
        levels = calibrate_levels([st for j, st in enumerate(stats) if j != i], min_weeks=min_weeks)
        if not levels["usable"]:
            out.append(None)
            continue
        out.append(len(rule_episodes(w, levels, window=window, gap_minutes=gap_minutes, hp_cutoff=hp_cutoff)))
    return out


def choose_channels(bindings: Sequence[Any]) -> list[Any]:
    """The bindings of rule NC1: ``selection.scorable`` ones whose (role, quantity) is in :data:`CHANNELS`,
    sorted by channel key. Chosen by role and quantity only."""
    from src.models.site_detection.selection import scorable

    return sorted((b for b in scorable(list(bindings)) if (b.role, b.quantity) in CHANNELS),
                  key=lambda b: str(b.channel_key))


def analyse_channel(frame: pd.DataFrame | None, *, channel: str, quantity: str, week_starts: Sequence[Any],
                    file_start: Any, file_end: Any, window: int, gap_minutes: float, hp_cutoff: float,
                    min_weeks: int) -> dict[str, Any]:
    """Rule NC1 on one channel: ``frame`` is the whole file (column ``channel``), ``week_starts`` the clean weeks.

    The raw result (HOLDS LEVELS; JSON-safe): channel, quantity, week_starts, calibration_weeks (ints from
    ``episodes.week_origin`` / ``week_index``), the keys of :func:`calibrate_levels`, ``episodes`` over the
    whole file and ``folds`` ``[{start, week, fold}]``.
    """
    from tests.research.control_set import episodes

    origin = episodes.week_origin(file_start)
    starts = sorted({_utc(s) for s in week_starts})
    series = finite_series(frame, channel)
    raw: dict[str, Any] = {
        "channel": str(channel), "quantity": str(quantity),
        "file_start": _iso(file_start), "file_end": _iso(file_end),
        "week_starts": [s.isoformat() for s in starts],
        "calibration_weeks": sorted({int(episodes.week_index(origin, s)) for s in starts}) if origin else [],
        "usable": False, "reason": NO_WEEKS, "baseline": None, "ratio": None,
        "weeks_with_windows": 0, "clean_windows": 0,
        "samples": int(series.size), "last_sample": _iso(series.index[-1]) if series.size else None,
        "episodes": [], "folds": [],
    }
    if not starts:
        return raw
    product = {"window": window, "gap_minutes": gap_minutes, "hp_cutoff": hp_cutoff}
    weeks = [_week_series(frame, s, channel) for s in starts]
    levels = calibrate_levels([window_statistic(w, **product) for w in weeks], min_weeks=min_weeks)
    raw.update({k: levels[k] for k in ("usable", "reason", "baseline", "ratio")},
               weeks_with_windows=int(levels["weeks_with_windows"]), clean_windows=int(levels["clean_windows"]))
    raw["episodes"] = [
        {"start": _iso(e["start"]), "first_alert": _iso(e["first_alert"]), "end": _iso(e["end"]),
         "ongoing": bool(e["ongoing"])}
        for e in rule_episodes(series, levels, **product)
    ]
    folds = fold_counts(weeks, min_weeks=min_weeks, **product)
    raw["folds"] = [{"start": s.isoformat(), "week": int(episodes.week_index(origin, s)) if origin else None,
                     "fold": None if f is None else int(f)} for s, f in zip(starts, folds, strict=True)]
    return raw


# ---------------------------------------------------------------------------
# labels (ADR-047 D4, unchanged: real_data_check decides)
# ---------------------------------------------------------------------------


def label_rows(site_episodes: Sequence[Mapping[str, Any]], detector_rows: Sequence[Mapping[str, Any]],
               frame: pd.DataFrame | None, label_start: Any, label_end: Any,
               file_end: Any) -> tuple[list[dict[str, Any]], bool]:
    """Every stored row whose detector_id is in :data:`LABELLED`, with its label, and whether each got one.

    The label is the first element of ``real_data_check.classify(detector_id, record['measures'])`` of the one
    record of ``real_data_check.measure_episodes`` with the row's detector, binding key and onset. ``end`` is
    ``file_end`` when the row is ongoing or has no end.
    """
    from tests.research.product import real_data_check as rdc

    mine = [dict(e) for e in site_episodes if str(e.get("detector_id")) in LABELLED]
    records = []
    if mine and frame is not None:
        records = rdc.measure_episodes(episodes=mine, detector_rows=list(detector_rows), frame=frame,
                                       file_start=label_start, file_end=label_end, alerts=[], mapping={})
    out: list[dict[str, Any]] = []
    complete = True
    for e in mine:
        onset = rdc.iso(e["onset_ts"])
        found = [r for r in records if str(r["detector"]) == str(e["detector_id"])
                 and str(r["binding_key"]) == str(e["binding_key"]) and r["onset"] == onset]
        label = str(rdc.classify(str(e["detector_id"]), found[0]["measures"])[0]) if len(found) == 1 else None
        complete = complete and label is not None
        ongoing = bool(e.get("is_ongoing")) or e.get("end_ts") is None
        out.append({"detector_id": str(e["detector_id"]), "binding_key": str(e["binding_key"]),
                    "channels": [str(c) for c in e.get("channels") or []],
                    "start": onset, "end": _iso(file_end if ongoing else e["end_ts"]), "label": label})
    return out, complete


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def make_probe(*, rule: bool, labels: bool) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``.

    ``rule``: per channel the raw result of rule NC1 (``raw['channels']``, else None); ``labels``: the labelled
    rows (``raw['labelled']`` and ``raw['labels_complete']``, else None).
    """
    want_rule, want_labels = bool(rule), bool(labels)

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, rule=want_rule, labels=want_labels)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], *, rule: bool, labels: bool) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings
    from src.config import SEQ_LEN, SITE_DETECTOR_EPISODE_GAP_MINUTES, SITE_DETECTOR_MIN_CLEAN_WEEKS
    from src.db.models import SiteDetector
    from src.models.noise_detector import NoiseDetector
    from tests.research.control_set import episodes
    from tests.research.product import real_data_check as rdc

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    out: dict[str, Any] = {"file_start": _iso(file_start), "file_end": _iso(file_end),
                           "window_samples": int(SEQ_LEN), "channels": None, "labelled": None,
                           "labels_complete": None}
    if rule:
        bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
        rows = (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == CALIBRATION_DETECTOR,
        ))).scalars().all()
        results = []
        for b in choose_channels(bindings):
            key = str(b.channel_key)
            mine = sorted((r for r in rows if [str(c) for c in (r.channels or [])] == [key]),
                          key=lambda r: str(r.binding_key))
            week_starts = stuck_probe._week_starts(copy.deepcopy(mine[0].budget)) if mine else []
            frame = None
            if file_start is not None and file_end is not None:
                frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                                 until=file_end + _TICK, channel_keys=[key])
            results.append(await asyncio.to_thread(
                analyse_channel, frame, channel=key, quantity=str(b.quantity), week_starts=week_starts,
                file_start=file_start, file_end=file_end, window=int(SEQ_LEN),
                gap_minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES, hp_cutoff=NoiseDetector.HP_CUTOFF,
                min_weeks=SITE_DETECTOR_MIN_CLEAN_WEEKS,
            ))
        out["channels"] = results
    if labels:
        # the label reads, as merge_probe and slope_probe read them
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
        labelled, complete = await asyncio.to_thread(label_rows, site_episodes, detector_rows, label_frame,
                                                     label_start, label_end, file_end)
        out["labelled"], out["labels_complete"] = labelled, bool(complete)
    return out


# ---------------------------------------------------------------------------
# the arms (applied inside the child only)
# ---------------------------------------------------------------------------


def apply_arm(name: str) -> str:
    """Apply arm ``name`` in THIS process; ``'ok'`` or ``'switch_unavailable'``.

    ``today`` sets nothing. ``clean_weeks`` calls ``switches.apply_switch('noise')`` (which refuses when the
    profiles are already imported) and returns its word.
    """
    if name not in ARMS:
        raise KeyError(f"no arm {name!r}; the arms are {list(ARMS)}")
    if name == ARM_TODAY:
        return STATUS_OK
    return switches.apply_switch(SWITCH)


def typed_noise_left(stored: Sequence[Mapping[str, Any]]) -> int:
    """The stored episodes that carry :data:`SOURCE`."""
    return sum(1 for e in stored if SOURCE in (e.get("sources") or []))


def scored_episodes(stored: Sequence[Mapping[str, Any]], rule_channels: Sequence[Mapping[str, Any]] | None, *,
                    rule: bool) -> list[dict[str, Any]]:
    """The episodes an arm scores: the stored ones, plus with ``rule`` one per NC1 episode of each channel
    (``{channels: [channel], start, end, sources: [SOURCE], table: episodes.TABLE_SITE, mode: 'shadow',
    ongoing}``)."""
    from tests.research.control_set import episodes

    out = [dict(e) for e in stored]
    if not rule:
        return out
    for ch in rule_channels or []:
        for ep in ch.get("episodes") or []:
            out.append({"channels": [str(ch["channel"])], "start": ep["start"], "end": ep["end"],
                        "sources": [SOURCE], "table": episodes.TABLE_SITE, "mode": RULE_MODE,
                        "ongoing": bool(ep["ongoing"])})
    return out


def run_noise_arm(tenant_csv: str | Path, *, cases_path: str | Path, arm: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """What ``run.run_arm`` does in its steps (a) to (g), for one arm of this probe.

    Returns the counts-only result (section 4.4 plus ``meta``; ``meta`` also holds ``arm``, ``window_samples``
    and ``typed_noise_left``) and the detail (per upload kind the scored episodes, the raw rule result and the
    labelled rows; timestamps, for the work directory only).
    """
    if arm not in ARMS:
        raise KeyError(f"no arm {arm!r}; the arms are {list(ARMS)}")
    t_total = time.monotonic()
    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    rule = arm == ARM_CLEAN

    # (a) cases and types, validated
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    # (b) the tenant file's hash
    tenant_sha = schema.file_sha256(tenant)

    # Imported here: they import src (the child has applied its arm by now).
    from src.config import SEQ_LEN
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(tenant)
    channel_keys = set(corpus.channel_columns(frame))

    # (c) the real upload: the rule (arm clean_weeks) and the labels
    t0 = time.monotonic()
    real = episodes.run_upload(tenant, calibration=True, probe=make_probe(rule=rule, labels=True))
    real_seconds = round(time.monotonic() - t0, 1)

    # (d) the generated upload: the rule only, and no probe in arm today
    t0 = time.monotonic()
    injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
    del frame
    gen_options: dict[str, Any] = {"calibration": True}
    if rule:
        gen_options["probe"] = make_probe(rule=True, labels=False)
    gen = episodes.run_upload_frame(injected, **gen_options)
    del injected
    gen_seconds = round(time.monotonic() - t0, 1)

    # (e) each kind on its own upload: the stored episodes, plus the NC1 episodes in arm clean_weeks
    uploads_raw = {REAL: real, GENERATED: gen}
    left = sum(typed_noise_left(u["episodes"]) for u in uploads_raw.values())
    scored = {kind: scored_episodes(u["episodes"], (u.get("probe") or {}).get("channels"), rule=rule)
              for kind, u in uploads_raw.items()}
    errors = run._case_errors(cases, channel_keys, injection)
    real_cases = [c for c in cases if c["kind"] == REAL]
    gen_cases = [c for c in cases if c["kind"] == GENERATED]
    parts = [
        score.score_cases(real_cases, scored[REAL], types, file_start=real["meta"]["file_start"],
                          file_end=real["meta"]["file_end"], errors=errors),
        score.score_cases(gen_cases, scored[GENERATED], types, file_start=gen["meta"]["file_start"],
                          file_end=gen["meta"]["file_end"], errors=errors),
    ]

    # (f) one result of section 4.4 plus meta
    cases_sha = schema.file_sha256(cases_path)
    result: dict[str, Any] = {"set_version": doc["set_version"], "cases_sha256": cases_sha,
                              **run._merge([c["id"] for c in cases], parts)}
    uploads: dict[str, Any] = {
        REAL: {**run._upload_meta(real["meta"]), "seconds": real_seconds},
        GENERATED: {**run._upload_meta(gen["meta"]), "seconds": gen_seconds, "injection": dict(injection)},
    }
    for kind, upload, kind_cases in ((REAL, real, real_cases), (GENERATED, gen, gen_cases)):
        uploads[kind]["calibration"] = list(upload["meta"].get("calibration") or [])
        uploads[kind]["case_weeks"] = run.case_weeks(kind_cases, upload["meta"]["file_start"])
    result["meta"] = {
        "set_version": doc["set_version"],
        "cases_sha256": cases_sha,
        "types_sha256": schema.file_sha256(types_path),
        "commit": run._git("rev-parse", "HEAD"),
        "tracked_changes_at_run": bool(run._git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": tenant_sha, "data_lines": run._data_lines(tenant)},
        "uploads": uploads,
        "arm": arm,
        "window_samples": int(SEQ_LEN),
        "typed_noise_left": int(left),
        "seconds_total": round(time.monotonic() - t_total, 1),
        "limits": dict(run.LIMITS),
    }

    # (g) counts only
    score.assert_counts_only(result)

    detail = {
        kind: {
            "file_start": u["meta"].get("file_start"),
            "file_end": u["meta"].get("file_end"),
            "episodes": scored[kind],
            "rule": (u.get("probe") or {}).get("channels"),
            "labelled": (u.get("probe") or {}).get("labelled"),
            "labels_complete": (u.get("probe") or {}).get("labels_complete"),
        }
        for kind, u in uploads_raw.items()
    }
    return result, detail


# ---------------------------------------------------------------------------
# one child per arm
# ---------------------------------------------------------------------------


def child_paths(name: str, work_dir: str | Path) -> tuple[Path, Path]:
    """The child's result file and its detail file (timestamps and levels; outside the repository only)."""
    base = Path(work_dir)
    return base / f"arm_{name}.json", base / f"arm_{name}_detail.json"


def run_child(name: str, tenant_csv: str | Path, *, cases_path: str | Path, work_dir: str | Path,
              timeout: float | None = None) -> dict[str, Any]:
    """Run arm ``name`` in a fresh child process (as ``statistical_arms.run_child``).

    Returns ``{'status', 'result', 'detail', 'exit_code', 'stderr_last', 'seconds'}``; a failing child gives
    status ``error`` with its exit code and the masked last line of its stderr, and no result.
    """
    if name not in ARMS:
        raise KeyError(f"no arm {name!r}; the arms are {list(ARMS)}")
    work = run.refuse_inside_repository(work_dir, "the arm files")
    work.mkdir(parents=True, exist_ok=True)
    json_out, detail_out = child_paths(name, work)
    for path in (json_out, detail_out):
        path.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", MODULE, "--arm-child", name, "--json-out", str(json_out),
           "--cases", str(Path(cases_path).resolve())]
    t0 = time.monotonic()

    def failed(exit_code: int | None, why: str) -> dict[str, Any]:
        return {"status": STATUS_ERROR, "result": None, "detail": None, "exit_code": exit_code,
                "stderr_last": why, "seconds": round(time.monotonic() - t0)}

    try:
        proc = leave_one_out._launch(cmd, env=leave_one_out.child_env(Path(tenant_csv).resolve()), timeout=timeout)
    except subprocess.TimeoutExpired:
        return failed(None, f"timeout after {timeout} s")
    if proc.returncode != 0:
        return failed(proc.returncode, leave_one_out._last_line(proc.stderr))
    if not json_out.is_file():
        return failed(proc.returncode, "the child wrote no result file")
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    status = payload.get("status")
    seconds = round(time.monotonic() - t0)
    if status != STATUS_OK:
        return {"status": status, "result": None, "detail": None, "exit_code": 0, "stderr_last": None,
                "seconds": seconds}
    detail = json.loads(detail_out.read_text(encoding="utf-8"))
    return {"status": STATUS_OK, "result": payload["result"], "detail": detail, "exit_code": 0,
            "stderr_last": None, "seconds": seconds}


def _arm_child(name: str, json_out: Path, cases_path: Path) -> int:
    """Inside the child: the arm FIRST, then both uploads with the probe."""
    status = apply_arm(name)
    payload: dict[str, Any] = {"arm": name, "status": status}
    if status == STATUS_OK:
        _, detail_out = child_paths(name, json_out.parent)
        result, detail = run_noise_arm(os.environ[run.TENANT_ENV], cases_path=cases_path, arm=name)
        detail_out.write_text(json.dumps(detail, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        payload["result"] = result
    json_out.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def arm_result(name: str, raw: Mapping[str, Any], today: Mapping[str, Any] | None) -> dict[str, Any]:
    """The report entry of one arm: ``{status, passed, cases}``, and for ``clean_weeks`` also ``gained``,
    ``lost`` (``leave_one_out.compare`` against ``today``) and ``typed_noise_left``. ``switch_incomplete`` when a
    stored episode of arm ``clean_weeks`` still carries :data:`SOURCE`."""
    result = raw.get("result")
    status = str(raw.get("status") or STATUS_ERROR)
    if status == STATUS_OK and result is None:
        status = STATUS_ERROR
    left = None if result is None else int((result.get("meta") or {}).get("typed_noise_left") or 0)
    if status == STATUS_OK and name == ARM_CLEAN and left:
        status = STATUS_INCOMPLETE
    entry: dict[str, Any] = {"status": status, "passed": None, "cases": None}
    if result is not None:
        entry.update(passed=int(result["total"]["passed"]), cases=int(result["total"]["cases"]))
    if name == ARM_CLEAN:
        entry.update(gained=None, lost=None, typed_noise_left=left)
        if result is not None and today is not None:
            figures = leave_one_out.compare(today, result)
            entry.update(gained=list(figures["gained"]), lost=list(figures["lost"]))
    return entry


def _same_inputs(today: Mapping[str, Any] | None, arm: Mapping[str, Any] | None) -> bool:
    """Both arms ran on the same set version, cases hash, commit and tenant file."""
    if today is None or arm is None:
        return False

    def key(r: Mapping[str, Any]) -> tuple[Any, ...]:
        meta = r.get("meta") or {}
        return (r.get("set_version"), r.get("cases_sha256"), meta.get("commit"),
                (meta.get("tenant") or {}).get("sha256"))

    return key(today) == key(arm)


def verdict_of(*, statuses: Mapping[str, str], same_inputs: bool, channels_real: Sequence[Mapping[str, Any]] | None,
               labels: Mapping[str, Any] | None, true_lost: Mapping[str, Any] | None,
               cases_lost: Sequence[str] | None, noise_missed: Sequence[str] | None,
               cases_gained: Sequence[str] | None, target_id: str = TARGET_ID) -> str:
    """The first that applies: not_run, no_binding, not_comparable, true_lost, lost_case, noise_missed, no_gain,
    go."""
    if any(statuses.get(name) != STATUS_OK for name in ARMS) or not same_inputs:
        return NOT_RUN
    if not any(bool(c.get("usable")) for c in channels_real or []):
        return NO_BINDING
    labels = labels or {}
    if any((labels.get(name) or {}).get("complete") is not True for name in ARMS):
        return NOT_COMPARABLE
    if any(int(v or 0) > 0 for v in (true_lost or {}).values()):
        return TRUE_LOST
    if cases_lost:
        return LOST_CASE
    if noise_missed:
        return NOISE_MISSED
    if target_id not in (cases_gained or []):
        return NO_GAIN
    return GO


def _source_on(eps: Sequence[Mapping[str, Any]], channel: str) -> list[Mapping[str, Any]]:
    return [e for e in eps if SOURCE in (e.get("sources") or []) and channel in (e.get("channels") or [])]


def channel_entry(raw: Mapping[str, Any], today_eps: Sequence[Mapping[str, Any]] | None) -> dict[str, Any]:
    """The counts-only entry of one NC1 channel; ``today_eps`` are arm today's scored episodes of the same upload
    kind (None when arm today gave no result)."""
    from src.models.site_detection.budget import budget_stats, meets_budget

    channel = str(raw["channel"])
    usable = bool(raw.get("usable"))
    rule_eps = list(raw.get("episodes") or []) if usable else []
    entry: dict[str, Any] = {
        "channel": channel,
        "quantity": str(raw.get("quantity")),
        "usable": usable,
        "reason": None if raw.get("reason") is None else str(raw["reason"]),
        "calibration_weeks": [int(w) for w in raw.get("calibration_weeks") or []],
        "clean_windows": int(raw.get("clean_windows") or 0),
        "episodes": len(rule_eps) if usable else None,
        "lengths": ({band: sum(1 for e in rule_eps if pinned_probe.length_band(e["start"], e["end"]) == band)
                     for band in pinned_probe.LENGTH_BANDS} if usable else None),
        "today_noise": None, "kept": None, "dropped": None, "new": None,
    }
    noise = _source_on(today_eps, channel) if today_eps is not None else None
    if noise is not None:
        kept = sum(1 for e in noise if any(_overlaps(e, r) for r in rule_eps))
        entry.update(today_noise=len(noise), kept=kept, dropped=len(noise) - kept,
                     new=sum(1 for r in rule_eps if not any(_overlaps(r, e) for e in noise)))
    folds = [f.get("fold") for f in raw.get("folds") or []]
    entry["clean_weeks"] = [
        {"week": None if f.get("week") is None else int(f["week"]),
         "fold": None if f.get("fold") is None else int(f["fold"]),
         "today_noise": None if noise is None else sum(1 for e in noise if _in_week(e, f["start"]))}
        for f in raw.get("folds") or []
    ]
    any_none = any(f is None for f in folds)
    entry["clean_fold_sum"] = None if any_none else int(sum(folds))
    entry["budget_met"] = None if any_none else bool(meets_budget(budget_stats([int(f) for f in folds])))
    return entry


def _label_counts(detail: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if detail is None:
        return None
    rows = detail.get("labelled") or []
    out: dict[str, Any] = {"complete": detail.get("labels_complete") is True}
    for did in LABELLED:
        out[did] = {w: sum(1 for r in rows if r.get("detector_id") == did and r.get("label") == w)
                    for w in LABEL_WORDS}
    return out


def true_rows(today_rows: Sequence[Mapping[str, Any]], arm_rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, int], dict[str, int]]:
    """``(true_kept, true_lost)`` per kind of :data:`LABELLED`: a row labelled true in arm today is KEPT when a
    labelled row of the arm with the same detector_id and binding_key overlaps it (closed spans), else LOST."""
    kept = {did: 0 for did in LABELLED}
    lost = {did: 0 for did in LABELLED}
    for r in today_rows:
        if r.get("label") != TRUE or r.get("detector_id") not in kept:
            continue
        hit = any(a.get("label") is not None and a.get("detector_id") == r["detector_id"]
                  and str(a.get("binding_key")) == str(r.get("binding_key")) and _overlaps(a, r) for a in arm_rows)
        (kept if hit else lost)[r["detector_id"]] += 1
    return kept, lost


def row_word(episode: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> str:
    """under_true, under_false, under_unclear or alone, by the labelled rows that share a channel with
    ``episode`` and overlap it."""
    channels = set(episode.get("channels") or [])
    over = {r.get("label") for r in rows
            if r.get("label") is not None and channels & set(r.get("channels") or []) and _overlaps(r, episode)}
    if TRUE in over:
        return UNDER_TRUE
    if FALSE in over:
        return UNDER_FALSE
    if UNCLEAR in over:
        return UNDER_UNCLEAR
    return ALONE


def _words(episodes: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    words = [row_word(e, rows) for e in episodes]
    return {w: words.count(w) for w in ROW_WORDS}


def _rule_episodes_of(rule_channels: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """The NC1 episodes of a raw rule result in the form the score reads (channels, start, end, sources)."""
    return [{"channels": [str(ch["channel"])], "start": e["start"], "end": e["end"], "sources": [SOURCE]}
            for ch in rule_channels or [] if ch.get("usable") for e in ch.get("episodes") or []]


def build_report(cases_path: str | Path, raws: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The counts-only report of the arms in ``raws`` (``run_child`` outputs keyed by arm name); checked by
    :func:`check_counts_only` before it is returned."""
    cases_path = Path(cases_path)
    doc = schema.load_cases(cases_path, cases_path.with_name("types.json"))
    results = {name: (raws.get(name) or {}).get("result") for name in ARMS}
    details = {name: ((raws.get(name) or {}).get("detail") if results[name] is not None else None) for name in ARMS}
    today, arm = results[ARM_TODAY], results[ARM_CLEAN]
    arms = {name: arm_result(name, raws.get(name) or {"status": STATUS_ERROR}, today) for name in ARMS}

    def views(result: Mapping[str, Any] | None, kind: str) -> list[Any] | None:
        if result is None:
            return None
        return list(((result.get("meta") or {}).get("uploads") or {}).get(kind, {}).get("calibration") or [])

    differs = {kind: (None if today is None or arm is None
                      else statistical_arms.differing_bindings(views(arm, kind), views(today, kind)))
               for kind in (REAL, GENERATED)}

    channels: dict[str, Any] = {}
    for kind in (REAL, GENERATED):
        arm_detail = (details[ARM_CLEAN] or {}).get(kind) if details[ARM_CLEAN] is not None else None
        today_detail = (details[ARM_TODAY] or {}).get(kind) if details[ARM_TODAY] is not None else None
        if arm_detail is None:
            channels[kind] = None
            continue
        today_eps = list(today_detail.get("episodes") or []) if today_detail is not None else None
        channels[kind] = [channel_entry(raw, today_eps) for raw in arm_detail.get("rule") or []]

    real_detail = {name: ((details[name] or {}).get(REAL) if details[name] is not None else None) for name in ARMS}
    labels = {name: _label_counts(real_detail[name]) for name in ARMS}
    if real_detail[ARM_TODAY] is not None and real_detail[ARM_CLEAN] is not None:
        kept, lost = true_rows(real_detail[ARM_TODAY].get("labelled") or [],
                               real_detail[ARM_CLEAN].get("labelled") or [])
    else:
        kept, lost = None, None

    noise_rows: dict[str, Any] = {ARM_TODAY: None, "rule": None}
    if real_detail[ARM_TODAY] is not None:
        d = real_detail[ARM_TODAY]
        noise_rows[ARM_TODAY] = _words([e for e in d.get("episodes") or [] if SOURCE in (e.get("sources") or [])],
                                       d.get("labelled") or [])
    if real_detail[ARM_CLEAN] is not None:
        d = real_detail[ARM_CLEAN]
        noise_rows["rule"] = _words(_rule_episodes_of(d.get("rule")), d.get("labelled") or [])

    by_today = {c["id"]: c for c in today["cases"]} if today is not None else {}
    by_arm = {c["id"]: c for c in arm["cases"]} if arm is not None else {}

    def noise_of(entry: Mapping[str, Any] | None) -> int | None:
        return None if entry is None else int((entry.get("matched_by_source") or {}).get(SOURCE, 0))

    case_entries = []
    missed: list[str] = []
    for case in doc["cases"]:
        cid = str(case["id"])
        t, a = by_today.get(cid), by_arm.get(cid)
        nt, na = noise_of(t), noise_of(a)
        if case.get("kind") == GENERATED and case.get("type") == NOISE_TYPE and nt is not None and na is not None \
                and nt > 0 and na == 0:
            missed.append(cid)
        if cid != TARGET_ID and not (nt or 0) > 0 and not (na or 0) > 0:
            continue
        case_entries.append({
            "id": cid, "kind": str(case.get("kind")), "type": str(case.get("type")),
            "expected": str(case["expected"]["episodes"]),
            "result_today": None if t is None else str(t["result"]),
            "result_arm": None if a is None else str(a["result"]),
            "matched_today": None if t is None else int(t["matched"]),
            "matched_arm": None if a is None else int(a["matched"]),
            "noise_today": nt, "noise_arm": na,
        })
    both = today is not None and arm is not None
    compared = leave_one_out.compare(today, arm) if both else None

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "target": TARGET_ID,
        "window_samples": next((int(r["meta"]["window_samples"]) for r in (arm, today)
                                if r is not None and (r.get("meta") or {}).get("window_samples") is not None), None),
        "arms": arms,
        "calibration_equal_today": statistical_arms.calibration_equal_today(ARM_CLEAN, arm, today),
        "calibration_differs": differs,
        "channels": channels,
        "labels": labels,
        "true_kept": kept,
        "true_lost": lost,
        "noise_rows": noise_rows,
        "cases": case_entries,
        "cases_gained": sorted(compared["gained"]) if compared is not None else None,
        "cases_lost": sorted(compared["lost"]) if compared is not None else None,
        "noise_missed": sorted(missed) if both else None,
    }
    report["verdict"] = verdict_of(
        statuses={name: arms[name]["status"] for name in ARMS}, same_inputs=_same_inputs(today, arm),
        channels_real=channels[REAL], labels=labels, true_lost=lost, cases_lost=report["cases_lost"],
        noise_missed=report["noise_missed"], cases_gained=report["cases_gained"],
    )
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _ids(ids: Sequence[str] | None) -> str:
    if ids is None:
        return "None"
    return ",".join(ids) if ids else "-"


def _pairs(d: Mapping[str, Any] | None) -> str:
    if d is None:
        return "None"
    return ",".join(f"{k}:{v}" for k, v in d.items()) or "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict and the rule; ``channel``, ``clean_week``, ``case``, ``noise_rows`` and
    ``differs`` lines."""
    arms = report["arms"]
    t, a = arms[ARM_TODAY], arms[ARM_CLEAN]
    lines = [
        f"noise probe: verdict={report['verdict']} rule={report['rule']} "
        f"today={t['status']} {t['passed']}/{t['cases']} "
        f"clean_weeks={a['status']} {a['passed']}/{a['cases']} typed_noise_left={a['typed_noise_left']} "
        f"cases_gained={_ids(report['cases_gained'])} cases_lost={_ids(report['cases_lost'])} "
        f"noise_missed={_ids(report['noise_missed'])} true_lost={_pairs(report['true_lost'])} "
        f"true_kept={_pairs(report['true_kept'])} "
        f"calibration_equal_today={_pairs(report['calibration_equal_today'])} "
        f"window_samples={report['window_samples']}"
    ]
    for kind in (REAL, GENERATED):
        for c in report["channels"].get(kind) or []:
            lines.append(
                f"channel {kind} {c['channel']} quantity={c['quantity']} usable={c['usable']} "
                f"reason={c['reason'] or '-'} calibration_weeks={','.join(str(w) for w in c['calibration_weeks']) or '-'} "
                f"clean_windows={c['clean_windows']} episodes={c['episodes']} lengths={_pairs(c['lengths'])} "
                f"today_noise={c['today_noise']} kept={c['kept']} dropped={c['dropped']} new={c['new']} "
                f"clean_fold_sum={c['clean_fold_sum']} budget_met={c['budget_met']}"
            )
    for c in report["channels"].get(REAL) or []:
        for w in c["clean_weeks"]:
            lines.append(f"clean_week {c['channel']} week={w['week']} fold={w['fold']} today_noise={w['today_noise']}")
    for c in report["cases"]:
        lines.append(f"case {c['id']} kind={c['kind']} type={c['type']} expected={c['expected']} "
                     f"result={c['result_today']}->{c['result_arm']} matched={c['matched_today']}->{c['matched_arm']} "
                     f"noise={c['noise_today']}->{c['noise_arm']}")
    labels = report["labels"]
    lines.append(
        f"noise_rows today={_pairs(report['noise_rows'][ARM_TODAY])} rule={_pairs(report['noise_rows']['rule'])} "
        + " ".join(f"labels[{name}]=complete:{(labels.get(name) or {}).get('complete')}"
                   + "".join(f",{did}:{_pairs((labels.get(name) or {}).get(did))}" for did in LABELLED)
                   for name in ARMS)
    )
    for kind in (REAL, GENERATED):
        for b in report["calibration_differs"].get(kind) or []:
            lines.append(f"differs {kind} {b['detector_id']}[{'+'.join(b['channels'])}]: "
                         f"weeks_changed={b['weeks_changed']} state_changed={b['state_changed']} "
                         f"params_changed={_ids(b['params_changed'])}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--arm-child", choices=ARMS, default=None, help="run one arm in this (fresh) process")
    parser.add_argument("--json-out", type=Path, default=None, help="the child's result file")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    parser.add_argument("--timeout", type=float, default=None, help="seconds per arm (default: none)")
    args = parser.parse_args(argv)

    if args.arm_child is not None:
        if args.json_out is None:
            parser.error("--arm-child needs --json-out")
        return _arm_child(args.arm_child, args.json_out, args.cases)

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
        out_dir = run.refuse_inside_repository(args.out_dir, "the noise probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / WORK_DIR_NAME
    raws: dict[str, dict[str, Any]] = {}
    for name in ARMS:       # one after the other, never at once
        raws[name] = run_child(name, tenant, cases_path=args.cases, work_dir=work, timeout=args.timeout)
    report = build_report(args.cases, raws)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    for name in ARMS:
        if raws[name].get("status") == STATUS_ERROR:
            print(f"error {name}: exit={raws[name].get('exit_code')}: {raws[name].get('stderr_last') or '-'}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
