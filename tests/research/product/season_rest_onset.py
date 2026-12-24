"""Read-only onset check of the season rest levels: booleans and counts (ADR-090 section 9.6.3).

Pure: no database, no clock, no file read. ``run_season_rest_onset`` prepares
the after arm once (no injection, no alerts), takes the stored params of the
humidity ``stuck_tolerant`` binding and the clean humidity series the detector
sees, and calls the functions here.

Per scheduled onset of the ``humidity_stuck`` family (``scheduled_onsets``):

* the held value ``h`` is the first finite sample of the clean series with
  ``onset <= t < onset + d``, ``d`` the shortest duration of the family's
  variants: what a hold copies (``tests/research/injection/faults.py:269-271``);
* ``width`` is ``params['dwell_width']``, else ``params['tolerance']``
  (``stuck_tolerant.py:1190``); "near" is ``|h - L| <= width``, the comparison
  of ``stuck_tolerant._near_any`` (``stuck_tolerant.py:266-270``);
* ``held_near_season_level``: near a level of the onset's own season in
  ``params['dwell_values_by_season']``; ``held_near_pooled_level``: near a
  value of ``params['dwell_values']``; ``held_at_limit``: near
  ``params['limit_rest']['level']`` when ``limit_rest`` is a mapping;
* ``clean_flat_before_onset``: the finite samples with
  ``onset - min_hours <= t <= onset`` number at least ``params['min_samples']``
  and their 5th-95th percentile range is at most ``params['tolerance']``
  (``stuck_tolerant.py:127-128, 195-199``). The persistence statistic of the
  detector (``_persistence_ok``) is NOT applied: this is the spread test only;
* ``clean_flat_at_season_level_before_onset``: that, and the median of those
  samples is near a level of the onset's season.

The word is the rule of ADR-090 section 9.6.3, fixed before any run, over the
test onsets the before arm finds in at least one variant: ``refuted`` when
``far_lost >= 1``; else ``confirmed`` when ``near_lost >= 1`` and
``near_kept == 0``; else ``mixed``.

The output holds booleans, counts, week numbers, ISO onsets, season names and
settings that are strings: never a reading value, a level, a width, a
tolerance, a distance or any float (``forbidden``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from src.models.site_detection.site_context import season_of
from tests.research.injection import faults
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST, split_of, week_start
from tests.research.product import season_rest_fault as srf

FAMILY = srf.FAMILY
CHANNEL = srf.CHANNEL
SPLITS: tuple[str, ...] = srf.SPLITS
RULE = "ADR-090 section 9.6.3"

WORD_CONFIRMED = "confirmed"
WORD_REFUTED = "refuted"
WORD_MIXED = "mixed"

REPORT_KEYS: tuple[str, ...] = ("meta", "word", "tables", "onsets", "band", "limits")
FACT_BOOLEANS: tuple[str, ...] = (
    "held_near_season_level", "held_near_pooled_level", "held_at_limit",
    "clean_flat_before_onset", "clean_flat_at_season_level_before_onset",
)
OUTCOME_KEYS: tuple[str, ...] = ("variants", "clean_before_variants", "found_before_variants", "lost_variants")
TABLE_KEYS: tuple[str, ...] = ("near_lost", "near_kept", "far_lost", "far_kept", "no_sample")

# The limits, word for word (HI-15 brief).
LIMIT_NO_VALUES = "Booleans and counts only; no value, level or width is written."
LIMIT_SPREAD_ONLY = "The flat test before the onset uses the spread only, not the persistence statistic of the detector."
LIMIT_ONE_SITE = "One site, one seed, levels from the 13 calibration weeks."
LIMITS: tuple[str, ...] = (LIMIT_NO_VALUES, LIMIT_SPREAD_ONLY, LIMIT_ONE_SITE)

# The spread statistic of stuck_tolerant (_SPREAD_LOW_Q, _SPREAD_HIGH_Q, stuck_tolerant.py:127-128).
_SPREAD_LOW_Q = 0.05
_SPREAD_HIGH_Q = 0.95
_COUNTED_WEEKS: tuple[int, ...] = tuple(sorted(set(CLEAN_WEEKS_TEST) | set(CLEAN_WEEKS_CALIBRATION)))


# ---------------------------------------------------------------------------
# The schedule
# ---------------------------------------------------------------------------


def scheduled_onsets() -> list[dict[str, Any]]:
    """The distinct (week, day, onset) of the family's schedule over the test and calibration weeks.

    One dict per onset with ``week``, ``day`` (``season_rest_fault.event_day``),
    ``split`` (``weeks.split_of``) and ``onset`` (a UTC ``pd.Timestamp``),
    sorted by (week, day). Raises ``ValueError`` when two variants schedule the
    same (week, day) at different onsets.
    """
    seen: dict[tuple[int, int], pd.Timestamp] = {}
    for variant in faults.FAMILIES[FAMILY]:
        for event in faults.schedule_events(FAMILY, variant):
            if event.week not in _COUNTED_WEEKS:
                continue
            key = (int(event.week), srf.event_day(event))
            onset = pd.Timestamp(event.onset)
            if key in seen and seen[key] != onset:
                raise ValueError(f"variants disagree on the onset of week {key[0]} day {key[1]}")
            seen[key] = onset
    return [{"week": w, "day": d, "split": split_of(w), "onset": seen[(w, d)]} for w, d in sorted(seen)]


def shortest_duration() -> pd.Timedelta:
    """The shortest duration of the family's variants: the hold window every variant shares."""
    return min(spec.duration for spec in faults.FAMILIES[FAMILY].values())


def longest_duration() -> pd.Timedelta:
    """The longest duration of the family's variants."""
    return max(spec.duration for spec in faults.FAMILIES[FAMILY].values())


# ---------------------------------------------------------------------------
# Facts per onset
# ---------------------------------------------------------------------------


def _finite(series: pd.Series) -> pd.Series:
    s = pd.Series(pd.to_numeric(series, errors="coerce").astype("float64").to_numpy(),
                  index=pd.DatetimeIndex(series.index))
    s.index = s.index.tz_localize("UTC") if s.index.tz is None else s.index.tz_convert("UTC")
    s = s.sort_index(kind="mergesort")
    return s[np.isfinite(s.to_numpy())]


def _width(params: Mapping[str, Any]) -> float:
    return float(params["dwell_width"]) if "dwell_width" in params else float(params["tolerance"])


def _season_levels(params: Mapping[str, Any], season: str) -> list[float]:
    block = params.get("dwell_values_by_season")
    if not isinstance(block, Mapping):
        return []
    seasons = block.get("seasons")
    entry = seasons.get(season) if isinstance(seasons, Mapping) else None
    if not isinstance(entry, Mapping):
        return []
    return [float(v) for v in entry.get("levels") or []]


def _near(value: float, levels: Iterable[float], width: float) -> bool:
    """``|value - L| <= width`` for some L: the comparison of ``stuck_tolerant._near_any``."""
    return any(abs(value - float(level)) <= width for level in levels)


def _limit_level(params: Mapping[str, Any]) -> list[float]:
    limit = params.get("limit_rest")
    if isinstance(limit, Mapping) and limit.get("level") is not None:
        return [float(limit["level"])]
    return []


def _spread(values: np.ndarray) -> float:
    lo, hi = np.quantile(values, [_SPREAD_LOW_Q, _SPREAD_HIGH_Q])
    return float(hi - lo)


def season_name(onset: Any, season_map: Mapping[Any, Any]) -> str:
    """The season of an onset by its UTC month (as ``season_rest_fault.event_outcomes``)."""
    return str(season_of([pd.Timestamp(onset)], season_map)[0])


def onset_facts(
    series: pd.Series,
    params: Mapping[str, Any],
    onsets: Sequence[Mapping[str, Any]],
    season_map: Mapping[Any, Any],
) -> list[dict[str, Any]]:
    """Per onset: identity, season, ``no_sample`` and the five booleans (module docstring).

    ``series`` is the clean humidity series the detector sees, ``params`` the
    stored params of the humidity ``stuck_tolerant`` binding. The flat test
    before the onset is the spread test only; the persistence statistic of
    the detector is not applied. An onset without a finite sample in its hold
    window gets ``no_sample: True`` and None for the five booleans.
    """
    s = _finite(series)
    width = _width(params)
    tolerance = float(params["tolerance"])
    min_hours = pd.Timedelta(hours=float(params["min_hours"]))
    min_samples = int(params["min_samples"])
    pooled = [float(v) for v in params.get("dwell_values") or []]
    limit = _limit_level(params)
    hold = shortest_duration()
    out: list[dict[str, Any]] = []
    for o in onsets:
        onset = pd.Timestamp(o["onset"])
        onset = onset.tz_localize("UTC") if onset.tzinfo is None else onset.tz_convert("UTC")
        season = season_name(onset, season_map)
        row: dict[str, Any] = {
            "week": int(o["week"]), "day": int(o["day"]), "split": str(o["split"]),
            "onset": onset.isoformat(), "season": season,
        }
        window = s[(s.index >= onset) & (s.index < onset + hold)]
        if window.empty:
            row["no_sample"] = True
            row.update({k: None for k in FACT_BOOLEANS})
            out.append(row)
            continue
        held = float(window.iloc[0])
        levels = _season_levels(params, season)
        before = s[(s.index >= onset - min_hours) & (s.index <= onset)].to_numpy()
        flat = bool(before.size >= min_samples and before.size > 0 and _spread(before) <= tolerance)
        flat_at_level = bool(flat and _near(float(np.median(before)), levels, width))
        row["no_sample"] = False
        row["held_near_season_level"] = _near(held, levels, width)
        row["held_near_pooled_level"] = _near(held, pooled, width)
        row["held_at_limit"] = _near(held, limit, width)
        row["clean_flat_before_onset"] = flat
        row["clean_flat_at_season_level_before_onset"] = flat_at_level
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Outcomes from the two arm documents
# ---------------------------------------------------------------------------


def arm_outcomes(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Per (week, day): split and the counts of ``OUTCOME_KEYS`` over the variants of the before arm.

    ``found = hit and not clean`` (``season_rest_fault.py:309-310``); a
    variant is lost when its before ``clean`` is false, it is found before
    and not found after. Keyed ``"<week>|<day>"``.
    """
    after_events = {e["key"]: e for e in after["events"]}
    out: dict[str, dict[str, Any]] = {}
    for e in sorted(before["events"], key=lambda x: (x["week"], x["day"], x["variant"])):
        key = f"{int(e['week'])}|{int(e['day'])}"
        row = out.setdefault(key, {"week": int(e["week"]), "day": int(e["day"]), "split": e["split"],
                                   **{k: 0 for k in OUTCOME_KEYS}})
        a = after_events.get(e["key"])
        found_after = a is not None and bool(a["hit"]) and not bool(a["clean"])
        row["variants"] += 1
        row["clean_before_variants"] += bool(e["clean"])
        row["found_before_variants"] += bool(e["hit"]) and not bool(e["clean"])
        row["lost_variants"] += (not bool(e["clean"])) and bool(e["hit"]) and not found_after
    return out


def onset_set(doc: Mapping[str, Any]) -> set[tuple[int, int]]:
    """The (week, day) of every event of an arm document."""
    return {(int(e["week"]), int(e["day"])) for e in doc["events"]}


# ---------------------------------------------------------------------------
# Tables and the word
# ---------------------------------------------------------------------------


def tables(facts: Sequence[Mapping[str, Any]], outcomes: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Per split, over the onsets found before in at least one variant: the counts of ``TABLE_KEYS``.

    near = ``held_near_season_level``, lost = ``lost_variants > 0``. An onset
    with ``no_sample`` is counted in ``no_sample`` and in none of the four.
    """
    out = {split: {k: 0 for k in TABLE_KEYS} for split in SPLITS}
    for f in facts:
        o = outcomes.get(f"{int(f['week'])}|{int(f['day'])}")
        if o is None or f["split"] not in out or int(o["found_before_variants"]) <= 0:
            continue
        table = out[f["split"]]
        if f["no_sample"]:
            table["no_sample"] += 1
            continue
        near = "near" if f["held_near_season_level"] else "far"
        lost = "lost" if int(o["lost_variants"]) > 0 else "kept"
        table[f"{near}_{lost}"] += 1
    return out


def word(test_table: Mapping[str, int]) -> str:
    """The rule of ADR-090 section 9.6.3, from the four counts of the test split only."""
    if test_table["far_lost"] >= 1:
        return WORD_REFUTED
    if test_table["near_lost"] >= 1 and test_table["near_kept"] == 0:
        return WORD_CONFIRMED
    return WORD_MIXED


# ---------------------------------------------------------------------------
# The band per season
# ---------------------------------------------------------------------------


def band(series: pd.Series, params: Mapping[str, Any], season_map: Mapping[Any, Any],
         weeks: Iterable[int]) -> dict[str, dict[str, int]]:
    """Per season name of ``season_map``: finite samples of ``weeks`` in that season, and those near its levels."""
    s = _finite(series)
    width = _width(params)
    in_weeks = np.zeros(len(s), dtype=bool)
    for k in weeks:
        start = week_start(int(k))
        in_weeks |= (s.index >= start) & (s.index < start + pd.Timedelta(days=7))
    s = s[in_weeks]
    names = season_of(s.index, season_map) if len(s) else np.array([], dtype=str)
    out: dict[str, dict[str, int]] = {}
    for name in sorted({str(v) for v in season_map.values()}):
        values = s.to_numpy()[names == name]
        levels = _season_levels(params, name)
        near = np.zeros(values.shape, dtype=bool)
        for level in levels:
            near |= np.abs(values - level) <= width
        out[name] = {"samples": int(values.size), "samples_near_season_level": int(near.sum())}
    return out


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def forbidden(obj: Any, path: str = "$") -> list[str]:
    """``season_rest_fault.forbidden_keys`` plus the path of every float, at any depth."""
    return srf.forbidden_keys(obj, path) + _float_paths(obj, path)


def _float_paths(obj: Any, path: str) -> list[str]:
    if isinstance(obj, (float, np.floating)):
        return [path]
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            found.extend(_float_paths(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(_float_paths(v, f"{path}[{i}]"))
    return found


def report(meta: Mapping[str, Any], facts: Sequence[Mapping[str, Any]],
           outcomes: Mapping[str, Mapping[str, Any]], band_counts: Mapping[str, Any]) -> dict[str, Any]:
    """The document of ``REPORT_KEYS``; raises ``RuntimeError`` when ``forbidden`` finds anything."""
    tabs = tables(facts, outcomes)
    rows = []
    for f in facts:
        o = outcomes.get(f"{int(f['week'])}|{int(f['day'])}")
        row = dict(f)
        row.update({k: (None if o is None else int(o[k])) for k in OUTCOME_KEYS})
        rows.append(row)
    doc: dict[str, Any] = {
        "meta": dict(meta),
        "word": word(tabs["test"]),
        "tables": tabs,
        "onsets": rows,
        "band": dict(band_counts),
        "limits": list(LIMITS),
    }
    bad = forbidden(doc)
    if bad:
        raise RuntimeError(f"the onset check would hold forbidden keys or floats: {bad}")
    return doc


def _cell(v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    return str(v)


def render_markdown(doc: Mapping[str, Any]) -> str:
    """Word first, the two tables, one row per onset, the band counts, the limits. No recommendation."""
    meta = doc["meta"]
    lines = [
        "# Onset check of the season rest levels (ADR-090 section 9.6)",
        "",
        f"**Word: {doc['word']}**",
        "",
        f"Rule: {meta.get('rule')}: refuted when far_lost >= 1; else confirmed when near_lost >= 1 and "
        "near_kept == 0; else mixed (test split only). Over the onsets the before arm finds in at least one "
        "variant; near = held_near_season_level, lost = lost in at least one variant.",
        "",
        f"Family `{meta.get('family')}`, channel `{meta.get('channel')}`, commit `{meta.get('commit')}`.",
        "",
    ]
    for split in SPLITS:
        t = doc["tables"][split]
        lines += [f"## {split}", "", "| | lost | kept |", "|---|---|---|",
                  f"| near a season level | {t['near_lost']} | {t['near_kept']} |",
                  f"| not near | {t['far_lost']} | {t['far_kept']} |", "",
                  f"No sample in the hold window: {t['no_sample']}.", ""]
    cols = ("week", "day", "split", "season", "no_sample", *FACT_BOOLEANS, *OUTCOME_KEYS)
    lines += ["## Per onset", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in doc["onsets"]:
        lines.append("| " + " | ".join(_cell(r.get(c)) for c in cols) + " |")
    lines += ["", "## Clean samples of the test weeks near a level of their season", "",
              "| season | samples | near a season level |", "|---|---|---|"]
    for name, b in doc["band"].items():
        lines.append(f"| {name} | {b['samples']} | {b['samples_near_season_level']} |")
    lines += ["", "## Limits", ""]
    lines += [f"- {text}" for text in doc["limits"]]
    lines.append("")
    return "\n".join(lines)
