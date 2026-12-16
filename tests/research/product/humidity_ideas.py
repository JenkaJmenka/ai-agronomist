"""Humidity ideas A, B and C against the stuck_tolerant humidity episodes of a recheck: pure functions (ADR-065, HI-1).

Offline research only; nothing under ``src/`` imports this module. No tenant
file and no database is read here; the runner (``run_humidity_ideas``) hands
in the channel's series, the binding's stored params and the clean week frames
it kept in memory from the one upload.

What it holds (ADR-065 sections 5, 9 and 10):

- the humidity limits the grower works with: ``load_limits`` reads the file a
  person wrote (``HUMIDITY_LIMITS_FILE``), ``limits_status`` says whether they
  can be read and why not. **The code never supplies a limit**: the crop
  templates of ``CROP_SETPOINT_PROFILES`` are read only to tell whether a
  given band merely equals one of them;
- column A, ``position``: where an episode's level lies against the band of
  its regime;
- column B, ``season_rest_levels`` / ``b_for_episode``: the rest levels of the
  clean weeks of the episode's season, the episode's own weeks left out, from
  calls of ``stuck_tolerant._core`` and ``stuck_tolerant._dwell_values`` (no
  grouping code is copied here);
- column C, ``earlier_same_level``: earlier episodes of the binding at the
  same level;
- the distance from saturation, only as counts per verdict in coarse bins
  (``distance_table``);
- the three lines with Wilson intervals (``line``), the report
  (``build_report``), its check (``check_report``), its Markdown
  (``render_markdown``) and ``forbidden_keys`` (no level, no limit value, no
  calibrated value is ever written, ADR-047 D5).

The verdicts and rules are the reference recheck's; nothing here classifies an
episode again.
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src import config
from src.models.site_detection import site_context
from src.models.site_detection import stuck_tolerant as st
from tests.research.injection.metrics import wilson_interval
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr

# ---------------------------------------------------------------------------
# constants (ADR-065, fixed before any run)
# ---------------------------------------------------------------------------

LIMITS_ENV = "HUMIDITY_LIMITS_FILE"
RH_QUANTITY = "relative_humidity"
STUCK_ID = rdc.STUCK_ID
VERDICTS: tuple[str, ...] = rdc.VERDICTS
IDEAS: tuple[str, ...] = ("A", "B", "C")

# C clears an episode with at least this many earlier episodes at its level.
# Fixed in ADR-065 section 9.2 before any run; never moved after a result.
C_MIN_EARLIER = 2
# Shown beside line C and not read (ADR-065 section 9.2).
C_BESIDE: tuple[int, ...] = (1, 3)

# Bins of (saturation - level) / dwell_width; a bin holds its upper bound (ADR-065 section 9.2).
DISTANCE_BIN_EDGES: tuple[int, ...] = (1, 2, 4, 8, 16)
DISTANCE_BINS: tuple[str, ...] = (
    f"up_to_{DISTANCE_BIN_EDGES[0]}",
    *(f"{a}_to_{b}" for a, b in pairwise(DISTANCE_BIN_EDGES)),
    f"above_{DISTANCE_BIN_EDGES[-1]}",
)

SOURCES: tuple[str, ...] = ("saved_config", "grower")
SETPOINTS_SOURCES: tuple[str | None, ...] = ("override", "default", None)
CONTROLS_ON: tuple[str, ...] = ("relative_humidity", "humidity_deficit", "unknown")
LIMITS_VARY: tuple[str, ...] = ("fixed", "by_hour", "by_light", "by_season", "unknown")

# limits_status reasons, in the order they are tested (ADR-065 section 10.3).
NO_FILE = "no_file"
NO_HUMIDITY_LIMIT = "no_humidity_limit"
SAVED_WITHOUT_OWN = "saved_config_without_own_setpoints"
EQUALS_TEMPLATE = "equals_crop_template_and_not_confirmed"
CONTROL_ON_DEFICIT = "control_on_humidity_deficit"
NIGHT_WITHOUT_WINDOW = "night_band_without_day_window"
MISSING_REASONS: tuple[str, ...] = (
    NO_FILE, NO_HUMIDITY_LIMIT, SAVED_WITHOUT_OWN, EQUALS_TEMPLATE, CONTROL_ON_DEFICIT, NIGHT_WITHOUT_WINDOW,
)

# Column A words.
AT_LOWER = "at_lower_edge"
AT_UPPER = "at_upper_edge"
INSIDE = "inside"
OUTSIDE = "outside"
NOT_AT_EDGE = "not_at_edge"
LIMITS_MISSING = "limits_missing"
EDGE_WORDS: tuple[str, ...] = (AT_LOWER, AT_UPPER)

B_OK = "ok"
B_TOO_FEW = "too_few_clean_weeks"
B_MIN_OTHER_WEEKS = 2   # fewer other clean weeks of the season: b_state too_few_clean_weeks (ADR-065 section 9.2)

WORD_MET = "met"
WORD_NOT_MET = "not met"
WORD_NOT_READABLE = "not readable"

NOTE_A_MOVING = "a fixed band was compared with limits that move (limits_vary is not 'fixed')"
NOTE_C_CIRCULAR = (
    "the read of C is circular and not sufficient: 'false' is partly rule S3, which counts episodes at the same "
    "level; C also needs an agronomist's blind verdicts (ADR-065 section 5)"
)

LIMITS_OF_THE_READ: tuple[str, ...] = (
    "one site, one year: one tenant file",
    "the verdicts are by the REAL-1 rules of the reference recheck, not by a person",
    "C is circular: rule S3 of the judge counts episodes at the same level (ADR-065 section 1, finding 4)",
    "the report is in-sample: the rest levels and the episodes come from the same file",
)

REPORT_KEYS: tuple[str, ...] = (
    "meta", "limits", "reproduction", "counts", "lines", "beside_the_lines", "seasons", "distance_table",
    "episodes",
)
ROW_KEYS: tuple[str, ...] = (
    "onset", "end", "duration_hours", "verdict", "rule", "season", "regime", "a_position", "b_cleared", "b_state",
    "c_earlier_same_level", "in_clean_week",
)

# ADR-047 D5 plus ADR-065 section 9.4: no level, no limit value, no distance, at any depth.
EXTRA_FORBIDDEN_KEYS: frozenset[str] = frozenset({"setpoints", "band", "low", "high", "rest_levels", "distance",
                                                  "median"})

DECIMALS = 6


class LimitsFileError(ValueError):
    """The limits file is not a JSON object or holds an unknown word."""


# ---------------------------------------------------------------------------
# PART 1: the limits (ADR-065 section 10)
# ---------------------------------------------------------------------------


def load_limits(path: str | Path | None = None) -> dict[str, Any] | None:
    """The limits file as a dict; ``path`` None reads ``HUMIDITY_LIMITS_FILE``.

    None when the variable is unset or names no file. Raises
    ``LimitsFileError`` when the file is not a JSON object or holds an unknown
    word for ``source``, ``setpoints_source``, ``controls_on`` or
    ``limits_vary``.
    """
    if path is None:
        value = os.environ.get(LIMITS_ENV, "").strip()
        path = Path(value) if value else None
    if path is None or not Path(path).is_file():
        return None
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LimitsFileError(f"{LIMITS_ENV} does not hold JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise LimitsFileError(f"{LIMITS_ENV} must hold a JSON object")
    for key, words in (("source", SOURCES), ("setpoints_source", SETPOINTS_SOURCES),
                       ("controls_on", CONTROLS_ON), ("limits_vary", LIMITS_VARY)):
        if doc.get(key) not in words:
            raise LimitsFileError(f"{LIMITS_ENV}: unknown word for {key}: {doc.get(key)!r}; one of {list(words)}")
    return doc


def _number(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    f = float(x)
    return f if math.isfinite(f) else None


def parse_band(raw: Any) -> tuple[float | None, float | None] | None:
    """``[low, high]`` as two finite numbers or None each; None when not a pair or when neither is a number."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    lo, hi = _number(raw[0]), _number(raw[1])
    if lo is None and hi is None:
        return None
    return lo, hi


def bands(limits: Mapping[str, Any] | None) -> dict[str, tuple[float | None, float | None] | None]:
    """The day and the night band of the file (None: not given). Never a code default."""
    hum = limits.get("humidity") if isinstance(limits, Mapping) else None
    if not isinstance(hum, Mapping):
        return {"day": None, "night": None}
    return {"day": parse_band(hum.get("day")), "night": parse_band(hum.get("night"))}


def day_window(limits: Mapping[str, Any] | None) -> dict[str, int] | None:
    """The file's valid day window (UTC hours) or None (``site_context._valid_day_window``)."""
    return site_context._valid_day_window(limits.get("day_window")) if isinstance(limits, Mapping) else None


def equals_crop_template(limits: Mapping[str, Any] | None) -> bool:
    """The day band, and the night band when given, equal the humidity band of any crop template.

    The only read of ``CROP_SETPOINT_PROFILES``: an equality test. It never
    produces a limit.
    """
    b = bands(limits)
    if b["day"] is None:
        return False
    for profile in config.CROP_SETPOINT_PROFILES.values():
        hum = profile.get("humidity") if isinstance(profile, Mapping) else None
        if not isinstance(hum, Mapping):
            continue
        crop_day = parse_band(hum.get("day"))
        crop_night = parse_band(hum.get("night")) or crop_day   # a null night band means the day band
        if crop_day is not None and b["day"] == crop_day and (b["night"] is None or b["night"] == crop_night):
            return True
    return False


def limits_status(limits: Mapping[str, Any] | None) -> tuple[str, str | None]:
    """``('given', None)`` or ``('missing', reason)``; the reasons are tested in the order of ADR-065 section 10.3."""
    if limits is None:
        return "missing", NO_FILE
    b = bands(limits)
    if b["day"] is None:
        return "missing", NO_HUMIDITY_LIMIT
    if limits.get("source") == "saved_config" and limits.get("setpoints_source") != "override":
        return "missing", SAVED_WITHOUT_OWN
    if equals_crop_template(limits) and limits.get("confirmed_by_grower") is not True:
        return "missing", EQUALS_TEMPLATE
    if limits.get("controls_on") == "humidity_deficit":
        return "missing", CONTROL_ON_DEFICIT
    if b["night"] is not None and day_window(limits) is None:
        return "missing", NIGHT_WITHOUT_WINDOW
    return "given", None


def limits_block(limits: Mapping[str, Any] | None, status: str, reason: str | None) -> dict[str, Any]:
    """The facts about the limits for the report: words, a date, hours and booleans. Never a limit value."""
    lim = limits if isinstance(limits, Mapping) else {}
    b = bands(lim)
    day, night = b["day"] or (None, None), b["night"] or (None, None)
    return {
        "status": status,
        "reason": reason,
        "source": lim.get("source"),
        "obtained_on": lim.get("obtained_on"),
        "setpoints_source": lim.get("setpoints_source"),
        "confirmed_by_grower": lim.get("confirmed_by_grower"),
        "controls_on": lim.get("controls_on"),
        "limits_vary": lim.get("limits_vary"),
        "day_window": day_window(lim),
        "day_low_present": day[0] is not None,
        "day_high_present": day[1] is not None,
        "night_low_present": night[0] is not None,
        "night_high_present": night[1] is not None,
        "equals_crop_template": equals_crop_template(lim) if limits is not None else False,
    }


# ---------------------------------------------------------------------------
# PART 2: the columns (ADR-065 section 9.2)
# ---------------------------------------------------------------------------


def episode_level(series: pd.Series, start: Any, end: Any) -> float | None:
    """L: the median of the channel's finite samples in ``[start, end]`` (``real_data_check.py`` rule S3)."""
    seg = rdc._between(rdc._finite(series), rdc.utc(start), rdc.utc(end)).to_numpy()
    return float(np.median(seg)) if seg.size else None


def regime(sample_times: pd.DatetimeIndex, onset: Any, window: Mapping[str, int] | None) -> str | None:
    """'day' or 'night' by the regime of most finite samples (UTC hour); a tie takes the onset's. None without window."""
    if window is None:
        return None
    idx = pd.DatetimeIndex(sample_times)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    day = site_context.is_day(idx.hour.to_numpy(), window)
    n_day, n_night = int(day.sum()), int((~day).sum())
    if n_day == n_night:
        return "day" if bool(site_context.is_day(np.array([rdc.utc(onset).hour]), window)[0]) else "night"
    return "day" if n_day > n_night else "night"


def band_of(b: Mapping[str, Any], reg: str | None) -> tuple[float | None, float | None] | None:
    """The night band at night when one is given; else the day band (a null night band means the day band)."""
    if reg == "night" and b.get("night") is not None:
        return b["night"]
    return b.get("day")


def position(level: float, w: float, band: tuple[float | None, float | None] | None) -> str:
    """Column A word of ``level`` against ``band`` with edge width ``w``."""
    if band is None or (band[0] is None and band[1] is None):
        return LIMITS_MISSING
    lo, hi = band
    if lo is not None and abs(level - lo) <= w:
        return AT_LOWER
    if hi is not None and abs(level - hi) <= w:
        return AT_UPPER
    if lo is None or hi is None:
        return NOT_AT_EDGE
    return INSIDE if lo < level < hi else OUTSIDE


def at_edge_any_regime(level: float, w: float, b: Mapping[str, Any]) -> bool:
    """At an edge of the day band or of the night band (shown beside A, not read)."""
    return any(position(level, w, band) in EDGE_WORDS for band in (b.get("day"), b.get("night")) if band is not None)


def humidity_bindings(detector_rows: Iterable[Mapping[str, Any]],
                      channels: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The stuck_tolerant bindings whose channel has inventory quantity relative_humidity (never by its key)."""
    quantity = {c.get("channel_key"): c.get("quantity") for c in channels}
    return [r for r in detector_rows
            if r.get("detector_id") == STUCK_ID and r.get("channels")
            and quantity.get(r["channels"][0]) == RH_QUANTITY]


def week_start(ts: Any) -> pd.Timestamp:
    """The UTC Monday 00:00 of the week holding ``ts``."""
    t = rdc.utc(ts)
    return (t - pd.Timedelta(days=t.weekday())).normalize()


def weeks_touched(start: Any, end: Any) -> set[pd.Timestamp]:
    """The UTC Monday weeks that ``[start, end]`` touches."""
    a, b = week_start(start), week_start(end)
    out = set()
    while a <= b:
        out.add(a)
        a = a + pd.Timedelta(days=7)
    return out


def week_rest_levels(week_frame: pd.DataFrame, key: str, params: Mapping[str, Any]) -> list[float]:
    """The medians of the runs of ``_core`` on one clean week, as calibration builds ``levels_by_week``.

    ``stuck_tolerant.py`` calibrate: ``_core(f, key, min_hours, min_samples,
    tolerance, (), dwell_width, c)`` and the median of each run; here with the
    binding's stored ``min_hours``, ``min_samples``, ``tolerance`` and
    ``dwell_width``.
    """
    s, _, runs, _ = st._core(week_frame, key, float(params["min_hours"]), int(params["min_samples"]),
                             float(params["tolerance"]), (), float(params["dwell_width"]))
    vals = s.to_numpy()
    return [float(np.median(vals[o: e + 1])) for o, _, e, _ in runs]


def season_rest_levels(levels_by_week: Sequence[Sequence[float]], w: float, *, cut: bool = False) -> list[float]:
    """``stuck_tolerant._dwell_values`` of the weeks; without the list cut unless ``cut``.

    Without the cut, ``stuck_tolerant.SITE_DETECTOR_EVIDENCE_MAX_LIST`` is set
    above the number of groups for the call and restored in ``finally``.
    """
    weeks = [list(x) for x in levels_by_week]
    if cut:
        return list(st._dwell_values(weeks, w))
    original = st.SITE_DETECTOR_EVIDENCE_MAX_LIST
    st.SITE_DETECTOR_EVIDENCE_MAX_LIST = sum(len(x) for x in weeks) + 1
    try:
        return list(st._dwell_values(weeks, w))
    finally:
        st.SITE_DETECTOR_EVIDENCE_MAX_LIST = original


def season_of(ts: Any, season_map: Mapping[Any, Any]) -> str:
    """The season of the UTC month of ``ts``."""
    return {str(k): str(v) for k, v in season_map.items()}[str(rdc.utc(ts).month)]


def b_for_episode(
    *,
    level: float,
    w: float,
    onset: Any,
    end: Any,
    season: str,
    levels_by_week: Mapping[pd.Timestamp, Sequence[float]],
    week_seasons: Mapping[pd.Timestamp, str],
) -> dict[str, Any]:
    """Column B: cleared when within ``w`` of a rest level of the other clean weeks of the episode's season."""
    own = weeks_touched(onset, end)
    others = sorted(k for k in levels_by_week if week_seasons.get(k) == season and k not in own)
    per_week = [levels_by_week[k] for k in others]

    def near(values: Sequence[float]) -> bool:
        return any(abs(level - v) <= w for v in values)

    return {
        "b_cleared": near(season_rest_levels(per_week, w)),
        "b_cleared_with_cut": near(season_rest_levels(per_week, w, cut=True)),
        "b_state": B_OK if len(others) >= B_MIN_OTHER_WEEKS else B_TOO_FEW,
        "other_weeks": len(others),
    }


def earlier_same_level(i: int, levels: Sequence[float], spans: Sequence[tuple[Any, Any]], w: float) -> int:
    """Column C: other episodes that ended before episode ``i``'s onset with a level within ``w`` of its level."""
    onset = rdc.utc(spans[i][0])
    return sum(1 for j, (lv, (_, e)) in enumerate(zip(levels, spans))
               if j != i and rdc.utc(e) < onset and abs(lv - levels[i]) <= w)


def same_level_all(i: int, levels: Sequence[float], w: float) -> int:
    """Other episodes (before and after) within ``w`` of episode ``i``'s level (``real_data_check.py`` S3 sameness)."""
    return sum(1 for j, lv in enumerate(levels) if j != i and abs(lv - levels[i]) <= w)


def saturation_level() -> float:
    """The relative-humidity saturation level of ``SITE_SATURATION_REST_LEVELS`` (a physical limit, not a setpoint)."""
    return float(config.SITE_SATURATION_REST_LEVELS[RH_QUANTITY][0])


def distance_bin(d: float) -> str:
    """The bin of ``d`` in units of ``w``; a bin holds its upper bound."""
    for edge, name in zip(DISTANCE_BIN_EDGES, DISTANCE_BINS):
        if d <= edge:
            return name
    return DISTANCE_BINS[-1]


def distance_table(levels: Sequence[float], verdicts: Sequence[str], w: float,
                   limit: float | None = None) -> dict[str, dict[str, int]]:
    """Counts per verdict and bin of ``(limit - L) / w``; no distance and no bin per episode leaves this function."""
    limit = saturation_level() if limit is None else limit
    table = {v: {b: 0 for b in DISTANCE_BINS} for v in VERDICTS}
    for lv, verdict in zip(levels, verdicts, strict=True):
        table.setdefault(verdict, {b: 0 for b in DISTANCE_BINS})[distance_bin((limit - lv) / w)] += 1
    return table


# ---------------------------------------------------------------------------
# the lines (ADR-065 sections 5 and 9.3)
# ---------------------------------------------------------------------------


def _interval(hits: int, n: int) -> list[float]:
    lo, hi = wilson_interval(hits, n)
    return [round(lo, DECIMALS), round(hi, DECIMALS)]


def line(f: int, n_false: int, t: int, n_true: int, cleared_unclear: int, notes: Sequence[str] = ()) -> dict[str, Any]:
    """One read: 'met' only when the lower Wilson bound of f/n_false is above the upper bound of t/n_true."""
    fi, ti = _interval(f, n_false), _interval(t, n_true)
    if n_false == 0 or n_true == 0:
        word = WORD_NOT_MET
        reason = "empty side: " + ", ".join(s for s, n in (("no false episode", n_false), ("no true episode", n_true))
                                            if n == 0)
    else:
        word = WORD_MET if fi[0] > ti[1] else WORD_NOT_MET
        reason = None
    return {"f": f, "n_false": n_false, "t": t, "n_true": n_true, "cleared_unclear": cleared_unclear,
            "false_interval": fi, "true_interval": ti, "word": word, "reason": reason, "notes": list(notes)}


def not_readable_line(n_false: int, n_true: int, reason: str | None, notes: Sequence[str] = ()) -> dict[str, Any]:
    return {"f": None, "n_false": n_false, "t": None, "n_true": n_true, "cleared_unclear": None,
            "false_interval": None, "true_interval": None, "word": WORD_NOT_READABLE,
            "reason": f"limits missing: {reason}", "notes": list(notes)}


def cleared(row: Mapping[str, Any], idea: str, c_min: int = C_MIN_EARLIER) -> bool:
    """Whether idea ``idea`` clears the episode of ``row``."""
    if idea == "A":
        return row["a_position"] in EDGE_WORDS
    if idea == "B":
        return bool(row["b_cleared"])
    return int(row["c_earlier_same_level"]) >= c_min


def count_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    c = Counter(r["verdict"] for r in rows)
    out = {v: int(c[v]) for v in VERDICTS}
    out["total"] = len(rows)
    return out


def build_lines(rows: Sequence[Mapping[str, Any]], counts: Mapping[str, int], limits: Mapping[str, Any],
                c_min: int = C_MIN_EARLIER) -> dict[str, Any]:
    """Lines A, B and C from the episode rows (A 'not readable' when the limits are missing)."""
    out: dict[str, Any] = {}
    for idea in IDEAS:
        notes: list[str] = []
        if idea == "A" and limits.get("limits_vary") not in (None, "fixed") and limits.get("status") == "given":
            notes.append(NOTE_A_MOVING)
        if idea == "C":
            notes.append(NOTE_C_CIRCULAR)
        if idea == "A" and limits.get("status") != "given":
            out[idea] = not_readable_line(counts["false"], counts["true"], limits.get("reason"), notes)
            continue
        hit = Counter(r["verdict"] for r in rows if cleared(r, idea, c_min))
        out[idea] = line(int(hit["false"]), counts["false"], int(hit["true"]), counts["true"], int(hit["unclear"]),
                         notes)
    return out


# ---------------------------------------------------------------------------
# reproduction (ADR-065 section 9.1)
# ---------------------------------------------------------------------------


def _ep_key(e: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return e["binding_key"], rdc.iso(e["onset"]), rdc.iso(e["end"]), e["verdict"]


def _onset_order(episodes: Sequence[Mapping[str, Any]]) -> list[int]:
    return sorted(range(len(episodes)), key=lambda i: (rdc.utc(episodes[i]["onset"]), rdc.utc(episodes[i]["end"])))


def reproduction(run_episodes: Sequence[Mapping[str, Any]], reference_episodes: Sequence[Mapping[str, Any]],
                 same_level_counts: Sequence[int]) -> dict[str, Any]:
    """The two checks of ADR-065 section 9.1, each on its own.

    (i) the sets of (binding_key, onset, end, verdict) are equal. (ii) the
    same-level count the report computes for each run episode
    (``same_level_counts``, in the order of ``run_episodes``) equals the
    reference's ``measures.same_level_episodes``, episodes paired in onset
    order; a different number of episodes fails (ii) too.
    """
    a = {_ep_key(e) for e in run_episodes}
    b = {_ep_key(e) for e in reference_episodes}
    mine = [same_level_counts[i] for i in _onset_order(run_episodes)]
    ref = [(reference_episodes[i].get("measures") or {}).get("same_level_episodes")
           for i in _onset_order(reference_episodes)]
    differ = sum(1 for x, y in zip(mine, ref) if x != y) + abs(len(mine) - len(ref))
    return {
        "episodes_equal": a == b,
        "episodes_in_run": len(a),
        "episodes_in_reference": len(b),
        "only_in_run": len(a - b),
        "only_in_reference": len(b - a),
        "same_level_equal": differ == 0,
        "same_level_checked": max(len(mine), len(ref)),
        "same_level_differ": differ,
    }


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def _verdict_counts(flags: Iterable[tuple[str, bool]]) -> dict[str, int]:
    c = Counter(v for v, ok in flags if ok)
    return {v: int(c[v]) for v in VERDICTS}


def build_report(
    *,
    meta: Mapping[str, Any],
    limits: Mapping[str, Any] | None,
    reproduction_block: Mapping[str, Any],
    episodes: Sequence[Mapping[str, Any]],
    series: pd.Series,
    params: Mapping[str, Any],
    week_frames: Mapping[pd.Timestamp, pd.DataFrame],
    key: str,
    season_map: Mapping[Any, Any],
) -> dict[str, Any]:
    """The report of ADR-065 section 9 from the reference's episodes of the binding (onset, end, duration_hours,
    verdict, rule), the channel's series, the binding's stored params and the clean week frames.

    No level, no limit value, no rest level, no ``w`` and no distance is written.
    """
    status, reason = limits_status(limits)
    lim_block = limits_block(limits, status, reason)
    b = bands(limits) if status == "given" else {"day": None, "night": None}
    window = day_window(limits) if status == "given" else None
    w = float(params["dwell_width"])
    finite = rdc._finite(series)

    eps = sorted(episodes, key=lambda e: (rdc.utc(e["onset"]), rdc.utc(e["end"])))
    spans = [(rdc.utc(e["onset"]), rdc.utc(e["end"])) for e in eps]
    levels = [episode_level(series, a, z) for a, z in spans]
    if any(lv is None for lv in levels):
        raise ValueError("an episode holds no finite sample of the channel")

    levels_by_week = {pd.Timestamp(k): week_rest_levels(f, key, params) for k, f in week_frames.items()}
    week_seasons = {k: site_context.week_season(k, season_map) for k in levels_by_week}

    rows: list[dict[str, Any]] = []
    beside: dict[str, list[tuple[str, bool]]] = {"at_edge_any_regime": [], "b_with_cut": [],
                                                  **{f"c_{n}_or_more": [] for n in C_BESIDE}}
    for i, e in enumerate(eps):
        a, z = spans[i]
        lv = levels[i]
        seas = season_of(a, season_map)
        reg = regime(rdc._between(finite, a, z).index, a, window)
        if status == "given":
            pos = position(lv, w, band_of(b, reg))
            beside["at_edge_any_regime"].append((e["verdict"], at_edge_any_regime(lv, w, b)))
        else:
            pos = LIMITS_MISSING
        bcol = b_for_episode(level=lv, w=w, onset=a, end=z, season=seas, levels_by_week=levels_by_week,
                             week_seasons=week_seasons)
        c = earlier_same_level(i, levels, spans, w)
        beside["b_with_cut"].append((e["verdict"], bcol["b_cleared_with_cut"]))
        for n in C_BESIDE:
            beside[f"c_{n}_or_more"].append((e["verdict"], c >= n))
        rows.append({
            "onset": rdc.iso(a),
            "end": rdc.iso(z),
            "duration_hours": e.get("duration_hours"),
            "verdict": e["verdict"],
            "rule": e.get("rule"),
            "season": seas,
            "regime": reg,
            "a_position": pos,
            "b_cleared": bcol["b_cleared"],
            "b_state": bcol["b_state"],
            "c_earlier_same_level": c,
            "in_clean_week": bool(weeks_touched(a, z) & set(levels_by_week)),
        })

    counts = count_rows(rows)
    seasons = []
    for name in site_context.season_names(season_map):
        wk = sorted(k for k, s in week_seasons.items() if s == name)
        per_week = [levels_by_week[k] for k in wk]
        seasons.append({
            "season": name,
            "clean_weeks": len(wk),
            "week_starts": [k.date().isoformat() for k in wk],
            "rest_level_count": len(season_rest_levels(per_week, w)),
            "rest_level_count_with_cut": len(season_rest_levels(per_week, w, cut=True)),
            "episodes": sum(1 for r in rows if r["season"] == name),
            "episodes_too_few_clean_weeks": sum(1 for r in rows if r["season"] == name and r["b_state"] == B_TOO_FEW),
        })

    return {
        "meta": dict(meta),
        "limits": lim_block,
        "reproduction": dict(reproduction_block),
        "counts": counts,
        "lines": build_lines(rows, counts, lim_block),
        "beside_the_lines": {k: (None if k == "at_edge_any_regime" and status != "given" else _verdict_counts(v))
                             for k, v in beside.items()},
        "seasons": seasons,
        "distance_table": distance_table(levels, [e["verdict"] for e in eps], w),
        "episodes": rows,
    }


def _walk_keys(obj: Any, names: frozenset[str], path: str = "$") -> list[str]:
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k in names:
                found.append(p)
            found.extend(_walk_keys(v, names, p))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(_walk_keys(v, names, f"{path}[{i}]"))
    return found


def forbidden_keys(report: Any) -> list[str]:
    """``real_data_recheck.forbidden_keys`` plus any key named setpoints, band, low, high, rest_levels, distance or
    median, at any depth."""
    return rr.forbidden_keys(report) + _walk_keys(report, EXTRA_FORBIDDEN_KEYS)


# ---------------------------------------------------------------------------
# --check
# ---------------------------------------------------------------------------


def check_report(report: Mapping[str, Any]) -> list[str]:
    """Every difference between the report and a recount of its own rows; empty when all agree."""
    diffs: list[str] = []
    if tuple(report.keys()) != REPORT_KEYS:
        diffs.append(f"top-level keys {list(report.keys())} differ from {list(REPORT_KEYS)}")
    found = forbidden_keys(report)
    if found:
        diffs.append(f"forbidden keys: {found}")
    rows = report.get("episodes") or []
    counts = count_rows(rows)
    for k, v in counts.items():
        if (report.get("counts") or {}).get(k) != v:
            diffs.append(f"counts.{k} is {(report.get('counts') or {}).get(k)}, the rows give {v}")
    limits = report.get("limits") or {}
    c_min = (((report.get("meta") or {}).get("constants") or {}).get("C_MIN_EARLIER"))
    if not isinstance(c_min, int):
        diffs.append(f"meta.constants.C_MIN_EARLIER is {c_min!r}")
        c_min = C_MIN_EARLIER
    missing = limits.get("status") != "given"
    if missing:
        bad = sum(1 for r in rows if r.get("a_position") != LIMITS_MISSING)
        if bad:
            diffs.append(f"limits missing but {bad} rows have an a_position other than {LIMITS_MISSING}")
    expected = build_lines(rows, counts, limits, c_min)
    lines = report.get("lines") or {}
    for idea in IDEAS:
        got = lines.get(idea) or {}
        exp = expected[idea]
        for field in ("f", "n_false", "t", "n_true", "cleared_unclear", "false_interval", "true_interval", "word"):
            if got.get(field) != exp[field]:
                diffs.append(f"lines.{idea}.{field} is {got.get(field)!r}, the recount gives {exp[field]!r}")
    if missing and (lines.get("A") or {}).get("word") != WORD_NOT_READABLE:
        diffs.append(f"limits missing but line A is not '{WORD_NOT_READABLE}'")
    return diffs


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.1f}"
    return str(x).replace("|", "\\|").replace("\n", " ")


def _iv(x: Sequence[float] | None) -> str:
    return "null" if x is None else f"[{x[0]:.3f}, {x[1]:.3f}]"


def line_text(idea: str, ln: Mapping[str, Any]) -> str:
    if ln["word"] == WORD_NOT_READABLE:
        text = f"{idea}: {WORD_NOT_READABLE} ({ln['reason']}); false {ln['n_false']}, true {ln['n_true']}"
    else:
        text = (f"{idea}: clears f = {ln['f']} of {ln['n_false']} false (Wilson 95 % {_iv(ln['false_interval'])}) "
                f"and t = {ln['t']} of {ln['n_true']} true ({_iv(ln['true_interval'])}), unclear cleared "
                f"{ln['cleared_unclear']}: {ln['word']}")
        if ln.get("reason"):
            text += f" ({ln['reason']})"
    for note in ln.get("notes") or []:
        text += f". Note: {note}"
    return text


def render_markdown(report: Mapping[str, Any]) -> str:
    """The three lines first, then limits, reproduction, beside-counts, seasons, distances, months, episodes, limits
    of the read. No conclusion and no recommendation."""
    lines_ = report["lines"]
    out = [line_text(idea, lines_[idea]) for idea in IDEAS]
    lim = report["limits"]
    out += ["", "## Limits", ""]
    if lim["status"] != "given":
        out.append(f"LIMITS MISSING: {lim['reason']}.")
        out.append("Column A was not computed and no limit was assumed.")
    else:
        out.append("Limits given.")
    for k in ("source", "obtained_on", "setpoints_source", "confirmed_by_grower", "controls_on", "limits_vary"):
        out.append(f"- {k}: {_cell(lim.get(k))}")
    dw = lim.get("day_window")
    hours = "null" if dw is None else "{} to {}".format(dw["start_hour"], dw["end_hour"])
    out.append(f"- day window (UTC hours): {hours}")
    out.append(f"- present: day lower {_cell(lim['day_low_present'])}, day upper {_cell(lim['day_high_present'])}, "
               f"night lower {_cell(lim['night_low_present'])}, night upper {_cell(lim['night_high_present'])}")
    out.append(f"- equals a crop template: {_cell(lim['equals_crop_template'])}")

    rep = report["reproduction"]
    out += ["", "## Reproduction of the reference recheck", ""]
    for k, v in rep.items():
        out.append(f"- {k}: {_cell(v)}")

    out += ["", "## Beside the lines (not read)", "", "| count | true | false | unclear |", "|---|---|---|---|"]
    for k, v in report["beside_the_lines"].items():
        if v is None:
            out.append(f"| {k} | not computed | not computed | not computed |")
        else:
            out.append(f"| {k} | {v['true']} | {v['false']} | {v['unclear']} |")

    out += ["", "## Seasons", "",
            "| season | clean weeks | week starts | rest level count | with the cut | episodes | too few clean weeks |",
            "|---|---|---|---|---|---|---|"]
    for s in report["seasons"]:
        out.append(f"| {s['season']} | {s['clean_weeks']} | {', '.join(s['week_starts']) or 'none'} | "
                   f"{s['rest_level_count']} | {s['rest_level_count_with_cut']} | {s['episodes']} | "
                   f"{s['episodes_too_few_clean_weeks']} |")

    out += ["", "## Distance from saturation in units of dwell_width (counts)", "",
            "| verdict | " + " | ".join(DISTANCE_BINS) + " |", "|---|" + "---|" * len(DISTANCE_BINS)]
    for v, row in report["distance_table"].items():
        out.append(f"| {v} | " + " | ".join(str(row[b]) for b in DISTANCE_BINS) + " |")

    rows = report["episodes"]
    c_min = int((report["meta"].get("constants") or {}).get("C_MIN_EARLIER", C_MIN_EARLIER))
    a_read = lines_["A"]["word"] != WORD_NOT_READABLE
    out += ["", "## Cleared per onset month (false / true / unclear)", "",
            "| month | episodes | A | B | C |", "|---|---|---|---|---|"]
    for month in sorted({r["onset"][:7] for r in rows}):
        mr = [r for r in rows if r["onset"][:7] == month]

        def per(idea: str, mr: list = mr) -> str:
            if idea == "A" and not a_read:
                return "not computed"
            c = Counter(r["verdict"] for r in mr if cleared(r, idea, c_min))
            return " / ".join(str(c[v]) for v in ("false", "true", "unclear"))

        out.append(f"| {month} | {len(mr)} | {per('A')} | {per('B')} | {per('C')} |")

    out += ["", "## Episodes", "",
            ("| onset | end | duration h | verdict | rule | season | regime | A | B | b_state | C earlier | "
             "in clean week |"), "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['onset']} | {r['end']} | {_cell(r['duration_hours'])} | {r['verdict']} | "
                   f"{_cell(r['rule'])} | {r['season']} | {_cell(r['regime'])} | {r['a_position']} | "
                   f"{_cell(r['b_cleared'])} | {r['b_state']} | {r['c_earlier_same_level']} | "
                   f"{_cell(r['in_clean_week'])} |")

    out += ["", "## Limits of the read", ""]
    out += [f"- {_cell(x)}" for x in report["meta"].get("limits_of_the_read") or []]
    out.append("")
    return "\n".join(out)
