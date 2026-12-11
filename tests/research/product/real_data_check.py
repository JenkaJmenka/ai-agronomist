"""Detection V2 episodes of one upload checked against the readings (ADR-047 D2 to D6, task REAL-1).

Offline research only; nothing under ``src/`` imports this module. What it
holds:

- the **table readers** of the scratch database the upload wrote
  (``read_site_episodes``, ``read_detector_rows``, ``read_channel_rows``,
  ``read_old_episodes``, ``read_drift_episodes``, ``read_file_span``);
- the **measures** of ADR-047 D4 per episode (``stuck_measures``,
  ``pair_measures``) on the readings ``load_channel_frame`` returns, so the
  check sees what the detector saw;
- the **rules** S1-S7 and P1-P5 of ADR-047 D4 (``classify_stuck``,
  ``classify_pair``), with the limits as named constants written before any
  run (``.agents/rules/common.md`` 3: never moved after a result);
- the **old detectors** of the same upload per episode (``old_flags``,
  ADR-047 D3);
- the **report** (``build_report``) and its Markdown (``render_markdown``),
  and ``forbidden_keys``, the check that no level of a channel is written
  (ADR-047 D5).

Definitions that ADR-047 leaves to the implementation, fixed here before the
run:

- the expected sample count of a span of length ``D`` is ``D / cadence + 1``
  (as ``stuck_tolerant.calibrate`` counts the samples of ``min_hours``);
- the cadence of a ``stuck_tolerant`` binding is its calibrated
  ``cadence_seconds``; a ``pair_air_canopy`` binding has none, so it takes the
  calibrated ``cadence_seconds`` of the ``stuck_tolerant`` binding of its air
  channel, else of its canopy channel, else the median interval of the paired
  finite samples of the file;
- the span of an ongoing ``pair_air_canopy`` episode ends at the last sample
  where both channels are finite (one channel ends it for ``stuck_tolerant``);
- ``flat_ratio`` when ``ref_spread`` is 0: 1.0 if the span's spread is 0 too
  (as flat as the comparable hours), else null;
- ``air_shift`` / ``canopy_shift`` use the same valid reference windows as
  ``ref_gap_median`` and are null when it is;
- ``other_channels`` are the other ``stuck_tolerant`` bindings in ``shadow``
  or ``alerting`` with usable params; one with no finite sample in the span
  is not flat;
- an old alert is an ``UploadHighAnomalyDetail`` with a rule label (a point at
  its ``timestamp``), an ``anomaly_episodes`` row with a rule label whose
  detector is not a site-detector id (a span; an ongoing row runs to the end
  of the file), or a ``drift_watch_episodes`` row (a span from its onset
  estimate, else its first detection, to its last confirmation).
"""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import (
    AnomalyEpisodeRecord,
    DriftWatchEpisode,
    RawReading,
    SiteChannel,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.db.provenance import non_synthetic_source
from src.models.site_detection.stuck_tolerant import _spread as detector_spread
from tests.research.baseline.rules_upload import rule_label
from tests.research.product.site_run_detector import _CHANNEL_FIELDS, _REPORTABLE_PARAMS

# ---------------------------------------------------------------------------
# constants (ADR-047, fixed before any run)
# ---------------------------------------------------------------------------

STUCK_ID = "stuck_tolerant"
PAIR_ID = "pair_air_canopy"
DETECTOR_IDS: tuple[str, ...] = (STUCK_ID, PAIR_ID)
MODES: tuple[str, ...] = ("alert", "shadow")
VERDICTS: tuple[str, ...] = ("true", "false", "unclear")
RUNNABLE_STATES: tuple[str, ...] = ("shadow", "alerting")

# D4 common definitions.
REF_DAYS = 7                      # reference windows: S moved by +-j*m days, j = 1..REF_DAYS
DAY = dt.timedelta(days=1)
MIN_SAMPLE_SHARE = 0.5            # a window holds at least this share of its expected samples
MIN_REF_WINDOWS_STUCK = 3         # ref_spread is null below this many valid windows
MIN_REF_WINDOWS_PAIR = 5          # ref_gap_median / ref_gap_sd are null below this many
MAD_TO_SD = 1.4826                # normal-consistency factor of the MAD (a mathematical constant)
PAIR_FLAT_MAX_DISTINCT = 2        # air_flat / canopy_flat: distinct_values <= this

# D4 rule limits (stuck_tolerant).
S1_MIN_COVERAGE = 0.5
S2_FLAT_RATIO_FALSE = 0.5
S3_SAME_LEVEL_EPISODES = 2
S6_FLAT_RATIO_TRUE = 0.25
S6_WHOLE_SITE_MIN_CHANNELS = 2

# D4 rule limits (pair_air_canopy).
P1_MIN_COVERAGE = 0.5
P3_FALSE_MAX_SD = 2.0
P4_TRUE_MIN_SD = 3.0

# D3: old alerts within this many hours of the span are "near".
NEAR_HOURS = 6.0

# Markdown cap (D6).
MARKDOWN_MAX_EPISODES = 100

# Decimals of every float measure in the report (the rules classify the rounded value).
DECIMALS = 6

LIMITS: dict[str, float | int] = {
    "S1_min_coverage": S1_MIN_COVERAGE,
    "S2_flat_ratio_false": S2_FLAT_RATIO_FALSE,
    "S3_same_level_episodes": S3_SAME_LEVEL_EPISODES,
    "S6_flat_ratio_true": S6_FLAT_RATIO_TRUE,
    "P1_min_coverage": P1_MIN_COVERAGE,
    "P3_false_max_ref_sd": P3_FALSE_MAX_SD,
    "P4_true_min_ref_sd": P4_TRUE_MIN_SD,
    "reference_days": REF_DAYS,
    "min_sample_share": MIN_SAMPLE_SHARE,
    "min_ref_windows_stuck": MIN_REF_WINDOWS_STUCK,
    "min_ref_windows_pair": MIN_REF_WINDOWS_PAIR,
    "near_hours": NEAR_HOURS,
}

# ADR-047 D1: the four limits of this path, stated in the report.
D1_LIMITS: tuple[str, ...] = (
    ("1. LSTM stand-in: the LSTM is the constant-score stand-in of tests/api/test_fixture_a_stuck_contract.py "
     "(_mock_detector); it gives a score only and cannot change a rule alert (ADR-014 B9), so LSTM-only rows "
     "are not old detectors."),
    ("2. Empty site, one upload: the site is empty before the upload and gets exactly one upload; production "
     "may hold other uploads, timer runs and states that already moved. This is what the code of the commit "
     "does with this file, not a read of production."),
    ("3. SQLite and the sync path: a scratch SQLite database, not PostgreSQL; the API sync upload path, not "
     "the worker. Both call the same run_site_detectors."),
    ("4. Alerting switch as merged: SITE_DETECTOR_ALERTING_FORCE_OFF must be unset (the run stops if it is "
     "set); the effective SITE_DETECTOR_ALERTING_ENABLED values are in meta.alerting."),
)

STUCK_MEASURES: tuple[str, ...] = (
    "spread", "range", "std", "distinct_values", "coverage", "ref_spread", "ref_windows", "flat_ratio",
    "before_spread", "after_spread", "exit_jump_ratio", "level_position", "same_level_episodes",
    "other_channels_flat", "other_channels", "onset_in_calibration_week",
)
PAIR_MEASURES: tuple[str, ...] = (
    "gap_median", "gap_abs_max", "duration_hours", "coverage", "air_coverage", "canopy_coverage",
    "ref_gap_median", "ref_gap_sd", "ref_windows", "excess", "excess_in_ref_sd", "air_shift",
    "canopy_shift", "air_flat", "canopy_flat", "air_at_edge", "canopy_at_edge", "overlaps_stuck_tolerant",
    "share_beyond_k", "k", "window_minutes",
)
OLD_FIELDS: tuple[str, ...] = ("old_in_span", "old_near", "old_any_channel_in_span", "missed_by_old")

# ADR-047 D5: keys that would carry a level of a channel (or a calibrated
# value of one); never written anywhere in the report, at any depth.
FORBIDDEN_KEYS: frozenset[str] = frozenset({
    "frozen_level", "residual_mean", "clean_band", "hour_scale", "dwell_values", "noise_floor",
    "tolerance", "dwell_width",
    # HR-1's calibrated heating_rest threshold, the air channel's clean noise floor (ADR-047 D5, ADR-058 D3)
    "margin",
})

# Engineer's notes, keyed by note_key(detector, binding_key, onset). A note is
# free text next to the rule's verdict; it never changes a verdict or a count
# (test_committed_verdicts_match_the_rules). Written after reading the
# episodes of the committed real run; the onsets below are episode times.
_HUMIDITY_REST_STUCK_FAULT = (
    "I read this as unclear, not false. S3 excuses it because humidity rests at this level in many other "
    "episodes, but a sensor that sticks at the same value again and again gives the same count. The span lasts "
    "more than 12 h, the same hours on the neighbouring days are episodes too (flat_ratio null), measured_hd is "
    "flat over the same hours, and the exact stuck_fault rule also flags stuck humidity in this span."
)
_HD_FOLLOWS_HUMIDITY = (
    "measured_hd is computed from temperature and humidity at this site (pair_psychrometric calls it derived); "
    "this span starts within 15 minutes of a humidity episode of more than 12 h and follows it, so I read it as "
    "unclear like that one, not false."
)
_AIR_HELD_AT_NIGHT = (
    "I read this as unclear rather than true. The air temperature leaves the span without a jump "
    "(exit_jump_ratio below 1 noise floor), and about 2 h in the evening or night within one or two resolution "
    "steps is also what a heating controller holding its setpoint gives; flat_ratio is low because other nights "
    "are not held as tightly."
)
_GAP_SHIFT_AFTER_CALIBRATION = (
    "No comparable day: pair episodes cover the same hours on most neighbouring days, in Nov to Dec after the "
    "calibration span ended (2026-11-09). The gap stayed outside its calibrated band for more than 12 h; a "
    "seasonal change the clean weeks did not contain gives that as well as a moved probe, and the readings alone "
    "do not tell which."
)

_HUMIDITY_REST_STUCK_FAULT_ONSETS: tuple[str, ...] = (
    "2026-11-24T21:55:00+00:00",
    "2026-11-26T14:25:00+00:00",
    "2026-11-27T20:20:00+00:00",
    "2026-11-28T21:50:00+00:00",
    "2026-12-02T11:15:00+00:00",
    "2026-12-06T19:35:00+00:00",
    "2026-12-09T16:45:00+00:00",
    "2026-12-10T13:35:00+00:00",
    "2026-12-12T11:35:00+00:00",
    "2026-12-13T11:45:00+00:00",
    "2026-12-16T11:15:00+00:00",
    "2026-12-18T12:55:00+00:00",
)
_HD_FOLLOWS_HUMIDITY_ONSETS: tuple[str, ...] = (
    "2026-11-24T22:00:00+00:00",
    "2026-11-26T14:25:00+00:00",
    "2026-11-27T20:30:00+00:00",
    "2026-11-28T21:50:00+00:00",
    "2026-12-02T11:30:00+00:00",
    "2026-12-06T19:40:00+00:00",
    "2026-12-09T16:50:00+00:00",
    "2026-12-10T13:35:00+00:00",
    "2026-12-12T11:35:00+00:00",
    "2026-12-13T11:45:00+00:00",
    "2026-12-16T11:15:00+00:00",
    "2026-12-18T13:00:00+00:00",
)
_AIR_HELD_AT_NIGHT_ONSETS: tuple[str, ...] = (
    "2026-10-02T02:05:00+00:00",
    "2026-10-10T01:00:00+00:00",
    "2026-10-11T00:35:00+00:00",
    "2026-11-06T21:10:00+00:00",
    "2026-11-21T18:40:00+00:00",
    "2026-11-26T19:00:00+00:00",
    "2026-12-01T20:50:00+00:00",
    "2026-12-05T20:30:00+00:00",
    "2026-12-08T22:45:00+00:00",
)
_GAP_SHIFT_AFTER_CALIBRATION_ONSETS: tuple[str, ...] = (
    "2026-11-16T15:45:00+00:00",
    "2026-11-17T15:45:00+00:00",
    "2026-11-18T15:15:00+00:00",
    "2026-11-19T13:05:00+00:00",
    "2026-11-22T17:25:00+00:00",
    "2026-11-23T20:40:00+00:00",
    "2026-11-24T14:00:00+00:00",
    "2026-11-27T16:45:00+00:00",
    "2026-11-28T15:45:00+00:00",
    "2026-11-29T15:35:00+00:00",
    "2026-11-30T12:45:00+00:00",
    "2026-12-02T16:45:00+00:00",
    "2026-12-03T12:50:00+00:00",
    "2026-12-04T12:00:00+00:00",
    "2026-12-06T13:05:00+00:00",
    "2026-12-07T15:45:00+00:00",
    "2026-12-09T11:00:00+00:00",
    "2026-12-12T15:05:00+00:00",
    "2026-12-13T14:35:00+00:00",
    "2026-12-15T12:45:00+00:00",
    "2026-12-16T15:50:00+00:00",
    "2026-12-17T15:45:00+00:00",
    "2026-12-18T16:20:00+00:00",
    "2026-12-20T12:15:00+00:00",
    "2026-12-21T15:20:00+00:00",
    "2026-12-22T15:05:00+00:00",
    "2026-12-23T12:45:00+00:00",
    "2026-12-26T16:45:00+00:00",
    "2026-12-27T16:35:00+00:00",
    "2026-12-28T16:00:00+00:00",
    "2026-12-29T17:20:00+00:00",
    "2026-12-30T17:45:00+00:00",
)

NOTES: dict[str, str] = {
    **{f"{STUCK_ID}|humidity|{o}": _HUMIDITY_REST_STUCK_FAULT for o in _HUMIDITY_REST_STUCK_FAULT_ONSETS},
    **{f"{STUCK_ID}|measured_hd|{o}": _HD_FOLLOWS_HUMIDITY for o in _HD_FOLLOWS_HUMIDITY_ONSETS},
    **{f"{STUCK_ID}|temperature|{o}": _AIR_HELD_AT_NIGHT for o in _AIR_HELD_AT_NIGHT_ONSETS},
    **{f"{PAIR_ID}|temperature|measured_plant_temp|{o}": _GAP_SHIFT_AFTER_CALIBRATION
       for o in _GAP_SHIFT_AFTER_CALIBRATION_ONSETS},
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def utc(ts: Any) -> pd.Timestamp | None:
    """An aware UTC ``pd.Timestamp``; naive values (SQLite) are UTC; None / NaT stay None."""
    if ts is None:
        return None
    t = pd.Timestamp(ts)
    if pd.isna(t):
        return None
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def iso(ts: Any) -> str | None:
    t = utc(ts)
    return None if t is None else t.isoformat()


def note_key(detector: str, binding_key: str, onset: Any) -> str:
    return f"{detector}|{binding_key}|{iso(onset)}"


def _num(x: Any) -> float | None:
    """A finite float rounded to ``DECIMALS``, else None."""
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return round(f, DECIMALS) if math.isfinite(f) else None


def _finite(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").astype("float64")
    return s[np.isfinite(s.to_numpy())]


def _between(s: pd.Series, a: pd.Timestamp, b: pd.Timestamp) -> pd.Series:
    """Samples of ``s`` with ``a <= t <= b``."""
    return s[(s.index >= a) & (s.index <= b)]


def _overlaps(a0: pd.Timestamp, a1: pd.Timestamp, b0: pd.Timestamp, b1: pd.Timestamp) -> bool:
    """Closed intervals ``[a0, a1]`` and ``[b0, b1]`` meet."""
    return a0 <= b1 and b0 <= a1


def _hours(d: pd.Timedelta) -> float:
    return d.total_seconds() / 3600.0


def expected_samples(duration: pd.Timedelta, cadence_seconds: float | None) -> float | None:
    """Samples the cadence expects in a closed span of ``duration``: ``D / cadence + 1``."""
    if cadence_seconds is None or not cadence_seconds > 0:
        return None
    return duration.total_seconds() / float(cadence_seconds) + 1.0


def median_interval_seconds(index: pd.DatetimeIndex) -> float | None:
    if len(index) < 2:
        return None
    g = np.diff(index.asi8) / 1e9
    g = g[g > 0]
    return float(np.median(g)) if g.size else None


def episode_span(onset: Any, end: Any, ongoing: bool, last_finite: Any) -> tuple[pd.Timestamp, pd.Timestamp]:
    """``S = [onset, end]``; an ongoing (or open) episode ends at the channel's last finite sample."""
    a = utc(onset)
    b = utc(end)
    if ongoing or b is None:
        b = utc(last_finite)
        if b is None or b < a:
            b = a
    return a, b


def window_step_days(start: pd.Timestamp, end: pd.Timestamp) -> int:
    """``m = max(1, ceil(D / 24 h))``."""
    return max(1, math.ceil((end - start) / pd.Timedelta(DAY)))


def reference_windows(
    start: pd.Timestamp,
    end: pd.Timestamp,
    *,
    sample_times: pd.DatetimeIndex,
    cadence_seconds: float | None,
    file_start: pd.Timestamp,
    file_end: pd.Timestamp,
    other_spans: Sequence[tuple[pd.Timestamp, pd.Timestamp]] = (),
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """The valid reference windows of span ``[start, end]`` (ADR-047 D4).

    Candidates are the span moved by ``+-j*m`` days, ``j = 1..REF_DAYS``: the
    same clock hours on other days. A candidate is kept when it lies inside
    ``[file_start, file_end]``, holds at least ``MIN_SAMPLE_SHARE`` of the
    samples the cadence expects (``sample_times`` are the finite samples that
    count) and overlaps none of ``other_spans`` (the other episodes of the
    same detector on the same binding). Ordered by shift.
    """
    m = window_step_days(start, end)
    need = expected_samples(end - start, cadence_seconds)
    times = sample_times.asi8
    out: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for j in range(1, REF_DAYS + 1):
        for sign in (-1, 1):
            shift = pd.Timedelta(days=sign * j * m)
            ws, we = start + shift, end + shift
            if ws < file_start or we > file_end:
                continue
            if any(_overlaps(ws, we, o0, o1) for o0, o1 in other_spans):
                continue
            n = int(np.searchsorted(times, we.value, side="right") - np.searchsorted(times, ws.value, side="left"))
            if need is None or n < MIN_SAMPLE_SHARE * need:
                continue
            out.append((ws, we))
    out.sort(key=lambda w: w[0])
    return out


def _spread(values: np.ndarray) -> float | None:
    """The detector's own statistic (5th to 95th percentile range); None without samples."""
    return None if values.size == 0 else float(detector_spread(values))


# ---------------------------------------------------------------------------
# measures: stuck_tolerant
# ---------------------------------------------------------------------------


def stuck_measures(
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    ongoing: bool,
    series: pd.Series,
    params: Mapping[str, Any],
    other_spans: Sequence[tuple[pd.Timestamp, pd.Timestamp]],
    others: Mapping[str, tuple[pd.Series, float]],
    calibrated_from: Any,
    calibrated_to: Any,
    file_start: pd.Timestamp,
    file_end: pd.Timestamp,
) -> dict[str, Any]:
    """ADR-047 D4 measures of one ``stuck_tolerant`` episode with span ``[start, end]``.

    ``series`` is the channel over the whole file (NaN allowed); ``params``
    the binding's calibrated params (``noise_floor``, ``dwell_width``,
    ``cadence_seconds`` are read, never returned); ``other_spans`` the spans
    of the other episodes of this binding; ``others`` per other channel the
    detector runs on: (its series, its calibrated tolerance).
    """
    s = _finite(series).sort_index()
    cadence = params.get("cadence_seconds") or median_interval_seconds(s.index)
    noise_floor = params.get("noise_floor")
    width = params.get("dwell_width", params.get("tolerance", 0.0)) or 0.0
    duration = end - start
    seg = _between(s, start, end).to_numpy()
    need = expected_samples(duration, cadence)

    spread = _spread(seg)
    med = float(np.median(seg)) if seg.size else None

    windows = reference_windows(
        start, end, sample_times=s.index, cadence_seconds=cadence,
        file_start=file_start, file_end=file_end, other_spans=other_spans,
    )
    ref_spreads = [_spread(_between(s, a, b).to_numpy()) for a, b in windows]
    ref_spread = float(np.median(ref_spreads)) if len(ref_spreads) >= MIN_REF_WINDOWS_STUCK else None
    if ref_spread is None or spread is None:
        flat_ratio = None
    elif ref_spread > 0:
        flat_ratio = spread / ref_spread
    else:
        flat_ratio = 1.0 if spread == 0 else None

    before = s[(s.index >= start - duration) & (s.index < start)].to_numpy()
    after = s[(s.index > end) & (s.index <= end + duration)].to_numpy()

    exit_jump = None
    if not ongoing and med is not None and noise_floor and noise_floor > 0:
        nxt = s[s.index > end]
        if not nxt.empty:
            exit_jump = abs(float(nxt.iloc[0]) - med) / float(noise_floor)

    level_position = None
    if med is not None and not s.empty:
        lo, hi = float(s.min()), float(s.max())
        if abs(med - lo) <= width:
            level_position = "at_min"
        elif abs(med - hi) <= width:
            level_position = "at_max"
        elif abs(med) <= width:
            level_position = "zero"
        else:
            level_position = "inside"

    same_level = None
    if med is not None:
        same_level = 0
        for a, b in other_spans:
            o = _between(s, a, b).to_numpy()
            if o.size and abs(float(np.median(o)) - med) <= width:
                same_level += 1

    n_flat = 0
    for oseries, tol in others.values():
        o = _between(_finite(oseries), start, end).to_numpy()
        if o.size and _spread(o) <= tol:
            n_flat += 1

    cf, ct = utc(calibrated_from), utc(calibrated_to)
    in_cal = None if cf is None or ct is None else bool(cf <= start < ct)

    return {
        "spread": _num(spread),
        "range": _num(float(seg.max() - seg.min())) if seg.size else None,
        "std": _num(float(np.std(seg, ddof=1))) if seg.size >= 2 else None,
        "distinct_values": int(np.unique(seg).size),
        "coverage": _num(seg.size / need) if need else None,
        "ref_spread": _num(ref_spread),
        "ref_windows": len(windows),
        "flat_ratio": _num(flat_ratio),
        "before_spread": _num(_spread(before)),
        "after_spread": _num(_spread(after)),
        "exit_jump_ratio": _num(exit_jump),
        "level_position": level_position,
        "same_level_episodes": same_level,
        "other_channels_flat": n_flat,
        "other_channels": len(others),
        "onset_in_calibration_week": in_cal,
    }


# ---------------------------------------------------------------------------
# measures: pair_air_canopy
# ---------------------------------------------------------------------------


def _at_edge(seg: np.ndarray, whole: np.ndarray, width: float | None) -> bool | None:
    if seg.size == 0 or whole.size == 0:
        return None
    med = float(np.median(seg))
    lo, hi = float(whole.min()), float(whole.max())
    if width is None:
        return bool(med == lo or med == hi)
    return bool(abs(med - lo) <= width or abs(med - hi) <= width)


def pair_measures(
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
    air: pd.Series,
    canopy: pd.Series,
    cadence_seconds: float | None,
    other_spans: Sequence[tuple[pd.Timestamp, pd.Timestamp]],
    air_edge_width: float | None,
    canopy_edge_width: float | None,
    stuck_spans: Sequence[tuple[pd.Timestamp, pd.Timestamp]],
    evidence: Mapping[str, Any] | None,
    file_start: pd.Timestamp,
    file_end: pd.Timestamp,
) -> dict[str, Any]:
    """ADR-047 D4 measures of one ``pair_air_canopy`` episode (gap = canopy - air).

    ``air`` and ``canopy`` are the two channels over the whole file on one
    index (NaN allowed). ``*_edge_width`` is the channel's calibrated
    ``stuck_tolerant`` noise floor, or None (exact edge). ``stuck_spans`` are
    the ``stuck_tolerant`` episode spans of either channel.
    """
    air = pd.to_numeric(air, errors="coerce").astype("float64").sort_index()
    canopy = pd.to_numeric(canopy, errors="coerce").astype("float64").reindex(air.index)
    a_ok = np.isfinite(air.to_numpy())
    c_ok = np.isfinite(canopy.to_numpy())
    paired = a_ok & c_ok
    gap = pd.Series(canopy.to_numpy() - air.to_numpy(), index=air.index)[paired]
    cadence = cadence_seconds or median_interval_seconds(gap.index)
    duration = end - start
    need = expected_samples(duration, cadence)

    in_s = (air.index >= start) & (air.index <= end)
    g = gap[(gap.index >= start) & (gap.index <= end)].to_numpy()
    a_seg = air.to_numpy()[in_s & a_ok]
    c_seg = canopy.to_numpy()[in_s & c_ok]
    gap_median = float(np.median(g)) if g.size else None

    windows = reference_windows(
        start, end, sample_times=gap.index, cadence_seconds=cadence,
        file_start=file_start, file_end=file_end, other_spans=other_spans,
    )
    ref_gap_median = ref_gap_sd = air_shift = canopy_shift = None
    if len(windows) >= MIN_REF_WINDOWS_PAIR:
        meds = np.array([float(np.median(_between(gap, a, b).to_numpy())) for a, b in windows])
        ref_gap_median = float(np.median(meds))
        ref_gap_sd = MAD_TO_SD * float(np.median(np.abs(meds - ref_gap_median)))
        a_f, c_f = air[a_ok], canopy[c_ok]
        a_meds = [np.median(x) for x in (_between(a_f, a, b).to_numpy() for a, b in windows) if x.size]
        c_meds = [np.median(x) for x in (_between(c_f, a, b).to_numpy() for a, b in windows) if x.size]
        if a_seg.size and a_meds:
            air_shift = float(np.median(a_seg)) - float(np.median(a_meds))
        if c_seg.size and c_meds:
            canopy_shift = float(np.median(c_seg)) - float(np.median(c_meds))

    excess = None if gap_median is None or ref_gap_median is None else gap_median - ref_gap_median
    excess_sd = None if excess is None or not ref_gap_sd else excess / ref_gap_sd
    ev = evidence if isinstance(evidence, Mapping) else {}

    return {
        "gap_median": _num(gap_median),
        "gap_abs_max": _num(float(np.max(np.abs(g)))) if g.size else None,
        "duration_hours": _num(_hours(duration)),
        "coverage": _num(g.size / need) if need else None,
        "air_coverage": _num(a_seg.size / need) if need else None,
        "canopy_coverage": _num(c_seg.size / need) if need else None,
        "ref_gap_median": _num(ref_gap_median),
        "ref_gap_sd": _num(ref_gap_sd),
        "ref_windows": len(windows),
        "excess": _num(excess),
        "excess_in_ref_sd": _num(excess_sd),
        "air_shift": _num(air_shift),
        "canopy_shift": _num(canopy_shift),
        "air_flat": bool(np.unique(a_seg).size <= PAIR_FLAT_MAX_DISTINCT) if a_seg.size else None,
        "canopy_flat": bool(np.unique(c_seg).size <= PAIR_FLAT_MAX_DISTINCT) if c_seg.size else None,
        "air_at_edge": _at_edge(a_seg, air.to_numpy()[a_ok], air_edge_width),
        "canopy_at_edge": _at_edge(c_seg, canopy.to_numpy()[c_ok], canopy_edge_width),
        "overlaps_stuck_tolerant": any(_overlaps(start, end, a, b) for a, b in stuck_spans),
        "share_beyond_k": _num(ev.get("share_beyond_k")),
        "k": _num(ev.get("k")),
        "window_minutes": _num(ev.get("window_minutes")),
    }


# ---------------------------------------------------------------------------
# rules (ADR-047 D4), first match wins
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """One row of a rule table of ADR-047 D4: id, condition, verdict, reason."""

    id: str
    applies: Callable[[Mapping[str, Any]], bool]
    verdict: str
    reason: Callable[[Mapping[str, Any], str], str]


def _lt(x: Any, limit: float) -> bool:
    return x is not None and x < limit


def _ge(x: Any, limit: float) -> bool:
    return x is not None and x >= limit


def _text(s: str) -> Callable[[Mapping[str, Any], str], str]:
    return lambda m, unit: s


def _s6_reason(m: Mapping[str, Any], unit: str) -> str:
    reason = "flat against the same hours on other days"
    n_other = m.get("other_channels") or 0
    if n_other >= S6_WHOLE_SITE_MIN_CHANNELS and m.get("other_channels_flat") == n_other:
        reason += "; whole site flat (data fault upstream of the sensor)"
    return reason


def _p1_reason(m: Mapping[str, Any], unit: str) -> str:
    short = [name for name in ("air", "canopy") if _lt(m.get(f"{name}_coverage"), P1_MIN_COVERAGE)]
    which = (" and ".join(short) + " channel missing") if short else "the two channels are finite at different times"
    return f"too few paired samples ({which})"


def _p4_reason(m: Mapping[str, Any], unit: str) -> str:
    z = m["excess_in_ref_sd"]
    parts = [f"the gap is real: excess {m.get('excess'):+.2f}{(' ' + unit) if unit else ''} = {z:+.1f} ref sd"]
    a, c = m.get("air_shift"), m.get("canopy_shift")
    if a is not None and c is not None:
        parts.append(("air" if abs(a) > abs(c) else "canopy") + " probe moved")
    for name in ("air", "canopy"):
        if m.get(f"{name}_flat"):
            parts.append(f"{name} probe flat")
        if m.get(f"{name}_at_edge"):
            parts.append(f"{name} probe at the edge of its range")
    if m.get("overlaps_stuck_tolerant"):
        parts.append("overlaps a stuck episode")
    return "; ".join(parts)


# ADR-047 D4, stuck_tolerant: first rule that applies wins.
STUCK_RULES: tuple[Rule, ...] = (
    Rule("S1", lambda m: _lt(m.get("coverage"), S1_MIN_COVERAGE), "unclear",
         _text("too few samples in the span")),
    Rule("S2", lambda m: _ge(m.get("flat_ratio"), S2_FLAT_RATIO_FALSE), "false",
         _text("the same hours on other days are as flat: a normal quiet period")),
    Rule("S3", lambda m: _ge(m.get("same_level_episodes"), S3_SAME_LEVEL_EPISODES), "false",
         _text("the channel rests at this level repeatedly: a setpoint or a controlled rest, not a frozen sensor")),
    Rule("S4", lambda m: m.get("level_position") is not None and m.get("level_position") != "inside", "unclear",
         _text("at the edge of the channel's range: a floor, a saturation or an off state cannot be told from "
               "a fault by the readings alone")),
    Rule("S5", lambda m: m.get("flat_ratio") is None, "unclear", _text("no comparable days")),
    Rule("S6", lambda m: m["flat_ratio"] <= S6_FLAT_RATIO_TRUE, "true", _s6_reason),
    Rule("S7", lambda m: True, "unclear", _text("flatter than usual, but not clearly")),
)

# ADR-047 D4, pair_air_canopy: first rule that applies wins.
PAIR_RULES: tuple[Rule, ...] = (
    Rule("P1", lambda m: _lt(m.get("coverage"), P1_MIN_COVERAGE), "unclear", _p1_reason),
    Rule("P2", lambda m: m.get("excess_in_ref_sd") is None, "unclear", _text("no comparable days")),
    Rule("P3", lambda m: abs(m["excess_in_ref_sd"]) <= P3_FALSE_MAX_SD, "false",
         _text("the gap is within its day-to-day variation at these hours")),
    Rule("P4", lambda m: abs(m["excess_in_ref_sd"]) >= P4_TRUE_MIN_SD, "true", _p4_reason),
    Rule("P5", lambda m: True, "unclear", _text("larger than usual, but not clearly")),
)


def _first_match(rules: Sequence[Rule], m: Mapping[str, Any], unit: str) -> tuple[str, str, str]:
    for rule in rules:
        if rule.applies(m):
            return rule.verdict, rule.id, rule.reason(m, unit)
    raise AssertionError("the last rule of a table applies to every input")


def classify_stuck(m: Mapping[str, Any]) -> tuple[str, str, str]:
    """Rules S1-S7 of ADR-047 D4 (``STUCK_RULES``) in order; returns (verdict, rule, reason)."""
    return _first_match(STUCK_RULES, m, "")


def classify_pair(m: Mapping[str, Any], unit: str = "") -> tuple[str, str, str]:
    """Rules P1-P5 of ADR-047 D4 (``PAIR_RULES``) in order; returns (verdict, rule, reason)."""
    return _first_match(PAIR_RULES, m, unit)


def classify(detector: str, measures: Mapping[str, Any], unit: str = "") -> tuple[str, str, str]:
    return classify_stuck(measures) if detector == STUCK_ID else classify_pair(measures, unit)


# ---------------------------------------------------------------------------
# old detectors (ADR-047 D3)
# ---------------------------------------------------------------------------


def channel_mapping(columns: Iterable[str | None], channel_keys: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """Old-alert column -> site channel key, by exact key only; and the columns left unmapped.

    Nothing is guessed: a column maps only when a site channel has exactly
    that key.
    """
    keys = set(channel_keys)
    mapping: dict[str, str] = {}
    unmapped: set[str] = set()
    for c in columns:
        if not c:
            continue
        if c in keys:
            mapping[c] = c
        else:
            unmapped.add(c)
    return dict(sorted(mapping.items())), sorted(unmapped)


def old_alerts_from_response(response: Any) -> list[dict[str, Any]]:
    """The rule alerts of an upload response as point alerts (an LSTM-only row is left out)."""
    out = []
    for hit in getattr(response, "high_anomalies", None) or []:
        label = rule_label(hit.detector)
        if label is None or not hit.column:
            continue
        t = utc(hit.timestamp)
        out.append({"label": label, "column": str(hit.column), "start": t, "end": t})
    return out


def old_alerts_from_episodes(rows: Iterable[Mapping[str, Any]], file_end: pd.Timestamp) -> list[dict[str, Any]]:
    """``anomaly_episodes`` rows (already without site-detector ids) as span alerts, one per channel."""
    out = []
    for r in rows:
        label = rule_label(r["detector"])
        if label is None:
            continue
        start = utc(r["onset_ts"])
        end = file_end if r.get("is_ongoing") or r.get("end_ts") is None else utc(r["end_ts"])
        chans = [c for c in (r.get("channels") or []) if c] or ([r["channel"]] if r.get("channel") else [])
        for c in chans:
            out.append({"label": f"episode:{label}", "column": str(c), "start": start, "end": end})
    return out


def old_alerts_from_drift(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        start = utc(r.get("onset_estimate_ts")) or utc(r["first_detected_ts"])
        end = utc(r["last_confirmed_ts"]) or start
        label = "drift_watch" if not r.get("suppressed_by") else "drift_watch(suppressed)"
        out.append({"label": label, "column": str(r["target_channel"]), "start": min(start, end), "end": max(start, end)})
    return out


def old_flags(
    alerts: Iterable[Mapping[str, Any]],
    channels: Sequence[str],
    start: pd.Timestamp,
    end: pd.Timestamp,
    mapping: Mapping[str, str],
    near_hours: float = NEAR_HOURS,
) -> dict[str, Any]:
    """ADR-047 D3 per episode: in span, near (within ``near_hours``, not in span), other channels, missed.

    An alert's channel is ``mapping[column]``; an unmapped column is on no
    known channel and is counted nowhere.
    """
    near = pd.Timedelta(hours=near_hours)
    chans = set(channels)
    in_span: Counter = Counter()
    near_c: Counter = Counter()
    other = 0
    for a in alerts:
        ch = mapping.get(a["column"])
        if ch is None:
            continue
        a0, a1 = a["start"], a["end"]
        hit = _overlaps(a0, a1, start, end)
        if ch in chans:
            if hit:
                in_span[a["label"]] += 1
            elif _overlaps(a0, a1, start - near, end + near):
                near_c[a["label"]] += 1
        elif hit:
            other += 1
    return {
        "old_in_span": dict(sorted(in_span.items())),
        "old_near": dict(sorted(near_c.items())),
        "old_any_channel_in_span": other,
        "missed_by_old": not in_span,
    }


def old_totals(alerts: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(a["label"] for a in alerts).items()))


# ---------------------------------------------------------------------------
# table readers (the scratch database of the upload)
# ---------------------------------------------------------------------------


async def read_site_episodes(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[dict[str, Any]]:
    """Every ``site_detector_episodes`` row of ``DETECTOR_IDS``, whatever its mode."""
    rows = (
        await db.execute(
            select(SiteDetectorEpisode)
            .where(
                SiteDetectorEpisode.tenant_id == tenant_id,
                SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                SiteDetectorEpisode.detector_id.in_(DETECTOR_IDS),
            )
            .order_by(SiteDetectorEpisode.detector_id, SiteDetectorEpisode.binding_key, SiteDetectorEpisode.onset_ts)
        )
    ).scalars()
    return [
        {
            "detector_id": r.detector_id,
            "binding_key": r.binding_key,
            "channel": r.channel,
            "channels": list(r.channels) if r.channels else ([r.channel] if r.channel else []),
            "mode": r.mode,
            "onset_ts": utc(r.onset_ts),
            "detected_ts": utc(r.detected_ts),
            "end_ts": utc(r.end_ts),
            "is_ongoing": bool(r.is_ongoing),
            "evidence": r.evidence,
        }
        for r in rows
    ]


async def read_detector_rows(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[dict[str, Any]]:
    """``site_detectors`` rows of ``DETECTOR_IDS`` with full params (internal: use ``binding_report``)."""
    rows = (
        await db.execute(
            select(SiteDetector)
            .where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id.in_(DETECTOR_IDS),
            )
            .order_by(SiteDetector.detector_id, SiteDetector.binding_key)
        )
    ).scalars()
    return [
        {
            "detector_id": r.detector_id,
            "binding_key": r.binding_key,
            "channels": list(r.channels) if r.channels else [],
            "state": r.state,
            "state_reason": r.state_reason,
            "params": r.params if isinstance(r.params, dict) else {},
            "calibrated_from": utc(r.calibrated_from),
            "calibrated_to": utc(r.calibrated_to),
            "clean_weeks_used": r.clean_weeks_used,
        }
        for r in rows
    ]


async def read_channel_rows(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[dict[str, Any]]:
    """``site_channels`` descriptors (no metrics, no reading value)."""
    rows = (
        await db.execute(
            select(SiteChannel)
            .where(SiteChannel.tenant_id == tenant_id, SiteChannel.greenhouse_id == greenhouse_id)
            .order_by(SiteChannel.channel_key)
        )
    ).scalars()
    return [{f: getattr(r, f) for f in _CHANNEL_FIELDS} for r in rows]


async def read_old_episodes(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, site_detector_ids: Iterable[str]
) -> list[dict[str, Any]]:
    """``anomaly_episodes`` rows whose detector is not a site-detector id."""
    ids = list(site_detector_ids)
    stmt = select(
        AnomalyEpisodeRecord.detector,
        AnomalyEpisodeRecord.channel,
        AnomalyEpisodeRecord.channels,
        AnomalyEpisodeRecord.onset_ts,
        AnomalyEpisodeRecord.end_ts,
        AnomalyEpisodeRecord.is_ongoing,
    ).where(
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
        AnomalyEpisodeRecord.detector.not_in(ids),
    )
    return [
        {"detector": d, "channel": c, "channels": list(cs) if cs else [], "onset_ts": o, "end_ts": e, "is_ongoing": bool(g)}
        for d, c, cs, o, e, g in (await db.execute(stmt)).all()
    ]


async def read_drift_episodes(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[dict[str, Any]]:
    stmt = select(
        DriftWatchEpisode.target_channel,
        DriftWatchEpisode.first_detected_ts,
        DriftWatchEpisode.last_confirmed_ts,
        DriftWatchEpisode.onset_estimate_ts,
        DriftWatchEpisode.suppressed_by,
    ).where(DriftWatchEpisode.tenant_id == tenant_id, DriftWatchEpisode.greenhouse_id == greenhouse_id)
    return [
        {"target_channel": t, "first_detected_ts": f, "last_confirmed_ts": lc, "onset_estimate_ts": o, "suppressed_by": s}
        for t, f, lc, o, s in (await db.execute(stmt)).all()
    ]


async def read_file_span(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> tuple[pd.Timestamp, pd.Timestamp, int]:
    """First and last non-synthetic ``raw_readings`` timestamp of the scope, and the row count."""
    lo, hi, n = (
        await db.execute(
            select(func.min(RawReading.timestamp), func.max(RawReading.timestamp), func.count()).where(
                RawReading.tenant_id == tenant_id,
                RawReading.greenhouse_id == greenhouse_id,
                non_synthetic_source(RawReading.source),
            )
        )
    ).one()
    return utc(lo), utc(hi), int(n)


# ---------------------------------------------------------------------------
# per-episode assembly
# ---------------------------------------------------------------------------


def binding_report(row: Mapping[str, Any]) -> dict[str, Any]:
    """A ``site_detectors`` row for the report: state and settings, never a reading value."""
    params = row.get("params") or {}
    return {
        "detector_id": row["detector_id"],
        "binding_key": row["binding_key"],
        "channels": list(row.get("channels") or []),
        "state": row["state"],
        "state_reason": row.get("state_reason"),
        "clean_weeks_used": row.get("clean_weeks_used"),
        "calibrated_from": iso(row.get("calibrated_from")),
        "calibrated_to": iso(row.get("calibrated_to")),
        "params": {k: params[k] for k in _REPORTABLE_PARAMS if k in params},
    }


def _last_finite(s: pd.Series) -> pd.Timestamp | None:
    f = _finite(s)
    return None if f.empty else f.index.max()


def measure_episodes(
    *,
    episodes: Sequence[Mapping[str, Any]],
    detector_rows: Sequence[Mapping[str, Any]],
    frame: pd.DataFrame,
    file_start: pd.Timestamp,
    file_end: pd.Timestamp,
    alerts: Sequence[Mapping[str, Any]],
    mapping: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Episode records (times, channels, measures, old-detector fields) for ``build_report``.

    ``frame`` holds the bound channels over the whole file
    (``load_channel_frame``).
    """
    rows = {(r["detector_id"], r["binding_key"]): r for r in detector_rows}
    stuck_rows = {r["binding_key"]: r for r in detector_rows if r["detector_id"] == STUCK_ID}

    def col(key: str) -> pd.Series:
        return frame[key] if key in frame.columns else pd.Series(np.nan, index=frame.index)

    # Spans of every episode first: reference windows and overlaps need all of them.
    spans: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for ep in episodes:
        chans = ep["channels"]
        if ep["detector_id"] == PAIR_ID and len(chans) >= 2:
            both = col(chans[0]).where(np.isfinite(col(chans[1])))
            last = _last_finite(both)
        else:
            last = _last_finite(col(chans[0])) if chans else None
        spans.append(episode_span(ep["onset_ts"], ep["end_ts"], ep["is_ongoing"], last))

    by_binding: dict[tuple[str, str], list[int]] = {}
    stuck_by_channel: dict[str, list[int]] = {}
    for i, ep in enumerate(episodes):
        by_binding.setdefault((ep["detector_id"], ep["binding_key"]), []).append(i)
        if ep["detector_id"] == STUCK_ID:
            for c in ep["channels"]:
                stuck_by_channel.setdefault(c, []).append(i)

    runnable_stuck = {
        k: r for k, r in stuck_rows.items()
        if r["state"] in RUNNABLE_STATES and (r.get("params") or {}).get("usable") and r["channels"]
    }

    out = []
    for i, ep in enumerate(episodes):
        start, end = spans[i]
        did, bkey = ep["detector_id"], ep["binding_key"]
        row = rows.get((did, bkey), {})
        params = row.get("params") or {}
        others_same = [spans[j] for j in by_binding[(did, bkey)] if j != i]
        if did == STUCK_ID:
            channel = ep["channels"][0]
            others = {
                r["channels"][0]: (col(r["channels"][0]), float(r["params"]["tolerance"]))
                for k, r in runnable_stuck.items()
                if r["channels"][0] != channel and "tolerance" in r["params"]
            }
            measures = stuck_measures(
                start=start, end=end, ongoing=ep["is_ongoing"], series=col(channel), params=params,
                other_spans=others_same, others=others,
                calibrated_from=row.get("calibrated_from"), calibrated_to=row.get("calibrated_to"),
                file_start=file_start, file_end=file_end,
            )
        else:
            air_key, canopy_key = ep["channels"][0], ep["channels"][1]

            def stuck_param(key: str, name: str) -> float | None:
                p = (stuck_rows.get(key) or {}).get("params") or {}
                v = p.get(name) if p.get("usable") else None
                return float(v) if v else None

            cadence = stuck_param(air_key, "cadence_seconds") or stuck_param(canopy_key, "cadence_seconds")
            stuck_spans = [spans[j] for c in (air_key, canopy_key) for j in stuck_by_channel.get(c, [])]
            measures = pair_measures(
                start=start, end=end, air=col(air_key), canopy=col(canopy_key), cadence_seconds=cadence,
                other_spans=others_same,
                air_edge_width=stuck_param(air_key, "noise_floor"),
                canopy_edge_width=stuck_param(canopy_key, "noise_floor"),
                stuck_spans=stuck_spans, evidence=ep.get("evidence"),
                file_start=file_start, file_end=file_end,
            )
        out.append({
            "detector": did,
            "binding_key": bkey,
            "channels": list(ep["channels"]),
            "mode": ep["mode"],
            "onset": iso(ep["onset_ts"]),
            "detected": iso(ep.get("detected_ts")),
            "end": iso(end),
            "end_ts_stored": iso(ep.get("end_ts")),
            "ongoing": bool(ep["is_ongoing"]),
            "duration_hours": _num(_hours(end - start)),
            "measures": measures,
            **old_flags(alerts, ep["channels"], start, end, mapping),
        })
    return out


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def tally(episodes: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Counts per detector and mode: true / false / unclear / total (zero rows included)."""
    c: Counter = Counter((e["detector"], e["mode"], e["verdict"]) for e in episodes)
    rows = []
    for did in DETECTOR_IDS:
        for mode in MODES:
            row = {"detector": did, "mode": mode, **{v: int(c[(did, mode, v)]) for v in VERDICTS}}
            row["total"] = sum(row[v] for v in VERDICTS)
            rows.append(row)
    return rows


def build_report(
    *,
    meta: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    channels: Sequence[Mapping[str, Any]],
    mapping: Mapping[str, str],
    unmapped: Sequence[str],
    totals: Mapping[str, int],
    episodes: Sequence[Mapping[str, Any]],
    notes: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The JSON report of STEP 6. Verdicts come from the rules; notes are added beside them."""
    notes = NOTES if notes is None else notes
    units = {c["channel_key"]: (c.get("unit") or "") for c in channels}
    out_eps = []
    for e in episodes:
        verdict, rule, reason = classify(e["detector"], e["measures"], units.get(e["channels"][0], ""))
        out_eps.append({
            "detector": e["detector"],
            "binding_key": e["binding_key"],
            "channels": list(e["channels"]),
            "mode": e["mode"],
            "onset": e["onset"],
            "detected": e.get("detected"),
            "end": e["end"],
            "end_ts_stored": e.get("end_ts_stored"),
            "ongoing": e["ongoing"],
            "duration_hours": e["duration_hours"],
            "measures": dict(e["measures"]),
            "verdict": verdict,
            "rule": rule,
            "reason": reason,
            **{k: e[k] for k in OLD_FIELDS},
            "note": notes.get(note_key(e["detector"], e["binding_key"], e["onset"]), ""),
        })
    return {
        "meta": dict(meta),
        "bindings": [dict(b) for b in bindings],
        "channels": [dict(c) for c in channels],
        "channel_mapping": dict(mapping),
        "unmapped_columns": list(unmapped),
        "old_totals": dict(totals),
        "counts": tally(out_eps),
        "episodes": out_eps,
    }


def forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    """Paths of every key of ``FORBIDDEN_KEYS`` in ``obj``, at any depth."""
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k in FORBIDDEN_KEYS:
                found.append(p)
            found.extend(forbidden_keys(v, p))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(forbidden_keys(v, f"{path}[{i}]"))
    return found


# ---------------------------------------------------------------------------
# Markdown (ADR-047 D6)
# ---------------------------------------------------------------------------


def _fmt(x: Any, digits: int = 2) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.{digits}f}"
    return str(x)


def deciding_numbers(e: Mapping[str, Any]) -> str:
    m = e["measures"]
    if e["detector"] == STUCK_ID:
        return (f"flat_ratio {_fmt(m.get('flat_ratio'))}, coverage {_fmt(m.get('coverage'))}, "
                f"same_level {_fmt(m.get('same_level_episodes'))}, {m.get('level_position')}")
    return (f"excess_in_ref_sd {_fmt(m.get('excess_in_ref_sd'), 1)}, excess {_fmt(m.get('excess'))}, "
            f"coverage {_fmt(m.get('coverage'))}")


def _old_text(e: Mapping[str, Any]) -> str:
    if e["missed_by_old"]:
        return "missed"
    return ", ".join(f"{k} x{v}" for k, v in e["old_in_span"].items())


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(report: Mapping[str, Any]) -> str:
    eps = list(report["episodes"])
    lines = ["| detector | mode | true | false | unclear | total |", "|---|---|---|---|---|---|"]
    for r in report["counts"]:
        lines.append(f"| {r['detector']} | {r['mode']} | {r['true']} | {r['false']} | {r['unclear']} | {r['total']} |")
    lines += ["", "Bindings:", ""]
    for b in report["bindings"]:
        lines.append(f"- {b['detector_id']} `{b['binding_key']}`: {b['state']}, reason: {b['state_reason'] or 'none'}, "
                     f"clean weeks used: {_fmt(b['clean_weeks_used'])}")
    lines.append("")
    shown = eps
    if len(eps) > MARKDOWN_MAX_EPISODES:
        shown = sorted(eps, key=lambda e: (-(e["duration_hours"] or 0.0), e["onset"]))[:MARKDOWN_MAX_EPISODES]
        lines += [(f"The JSON holds {len(eps)} episodes; this table shows the {MARKDOWN_MAX_EPISODES} longest. "
                   "Counts per channel and verdict of all episodes:"), ""]
        c = Counter((",".join(e["channels"]), e["verdict"]) for e in eps)
        lines += ["| channels | true | false | unclear | total |", "|---|---|---|---|---|"]
        for ch in sorted({k for k, _ in c}):
            n = [c[(ch, v)] for v in VERDICTS]
            lines.append(f"| {_cell(ch)} | {n[0]} | {n[1]} | {n[2]} | {sum(n)} |")
        lines.append("")
    lines += ["| detector | channels | onset | duration h | mode | verdict | deciding numbers | old detectors in span | note |",
              "|---|---|---|---|---|---|---|---|---|"]
    for e in shown:
        lines.append(
            f"| {e['detector']} | {_cell(','.join(e['channels']))} | {e['onset']} | {_fmt(e['duration_hours'], 1)} | "
            f"{e['mode']} | {e['verdict']} ({e['rule']}) | {_cell(deciding_numbers(e))} | {_cell(_old_text(e))} | "
            f"{_cell(e.get('note') or '')} |"
        )
    lines += ["", "Limits of this run (ADR-047 D1):", ""]
    lines += list(report["meta"].get("d1_limits", D1_LIMITS))
    lines.append("")
    return "\n".join(lines)
