"""The REAL-1 check repeated with a stored operational config: pure functions (ADR-048 D6, task CTX-5).

Offline research only; nothing under ``src/`` imports this module. What it
holds:

- ``config_arms``: the stored document per arm (``no_config``,
  ``day_window_only``, ``season_map_only``, ``full``);
- ``overlapping``: the after episodes of one binding whose span overlaps a
  before episode;
- ``compare``: per detector, the counts of both sides, which REAL-1 ``true``
  episodes are still covered, covered only by shadow episodes, or lost, and the
  episodes whose span is unchanged but whose verdict changed;
- ``params_facts``: of a binding's params only six booleans (``regime``,
  ``seasonal``, ``limit_rest``, ``heating_rest`` present;
  ``params_has_limit_always``: ``limit_rest.always`` is exactly True, the limit
  rest without explanation of ADR-061 D1; ``params_has_min_duration``:
  ``min_duration_hours`` present, the minimum-duration rule of ADR-061 D2) and
  the usable season names;
- ``attribute``: for every REAL-1 ``true`` episode lost in at least one arm,
  the arms in which it is lost and a reason built from the first one. A
  stuck_tolerant loss without a stored config is attributed against a named
  baseline recheck (``baseline``, ADR-058 2.1) and the binding's
  ``params_has_heating_rest``, ``params_has_limit_always`` and
  ``params_has_min_duration`` (ADR-061 section 6): the baseline's own reason
  when the baseline lost it too, else the one rule the binding carries, or
  "one of:" the rules it carries, else UNEXPECTED; without a baseline the light
  rule, or "one of:" the light rule and the rules the binding carries;
- ``notes_for_run``: ``NOTES``, or with a baseline only the pair_air_canopy notes;
- ``build_recheck_report`` and ``render_markdown``: the JSON and Markdown of
  the run, and ``forbidden_keys``, the check that no level of a channel and no
  calibrated value of params is written (ADR-047 D5).

The verdicts are REAL-1's (``real_data_check.classify`` through REAL-1's
``run``); nothing here classifies an episode again or changes a verdict. A note
(``NOTES``) is free text beside an entry and never changes a count or a reason.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import pandas as pd

from tests.research.product import real_data_check as rdc

ARMS: tuple[str, ...] = ("no_config", "day_window_only", "season_map_only", "full")
STUCK_ID = rdc.STUCK_ID
PAIR_ID = rdc.PAIR_ID
DETECTOR_IDS = rdc.DETECTOR_IDS
MODES = rdc.MODES
VERDICTS = rdc.VERDICTS

REASON_LIGHT = "light rule of stuck_tolerant (ADR-048 D5)"
REASON_PAIR_WITHOUT_CONFIG = "UNEXPECTED: pair_air_canopy must not change without a stored config"
REASON_REGIME = "regime spread (ADR-048 D3)"
REASON_SEASON = "per-season calibration (ADR-048 D4)"
REASON_TOGETHER = "day window and season map together"
# ADR-058 2.1: a stuck_tolerant loss without a stored config, attributed against a named baseline recheck.
REASON_HEATING_REST = "heating-rest rule of stuck_tolerant (ADR-055 section 4)"
REASON_LIGHT_OR_HEATING = "light rule or heating-rest rule of stuck_tolerant (no baseline recheck named)"
REASON_UNEXPECTED_SINCE_BASELINE = (
    "UNEXPECTED: stuck_tolerant lost without a stored config since the baseline recheck, on a binding without "
    "heating_rest"
)
# ADR-061 section 6: the two rules of stuck_tolerant that act without a stored config. No reason base holds "; "
# (``baseline_bases`` cuts there).
REASON_LIMIT_ALWAYS = "limit rest without explanation of stuck_tolerant (ADR-061 D1)"
REASON_MIN_DURATION = "minimum-duration rule of stuck_tolerant (ADR-061 D2)"

# ADR-047 D5 plus this task: no level of a channel and no calibrated value of
# params, at any depth (dark_level, level, regime centre and scale are the new
# params of ADR-048 D3 / D5).
FORBIDDEN_KEYS: frozenset[str] = rdc.FORBIDDEN_KEYS | frozenset({"dark_level", "level", "centre", "scale"})

# The keys of the recheck JSON (STEP 2 of CTX-5).
REPORT_KEYS: tuple[str, ...] = (
    "meta", "before", "arms", "true_lost", "pair_fallback_equal", "pair_fallback_differences", "old_totals_differ",
)
ARM_KEYS: tuple[str, ...] = ("document_parts", "bindings", "counts", "old_totals", "compare", "episodes")
# CTX-5's and CTX-7's committed rechecks were written with these keys and are never regenerated (ADR-058 D3).
LEGACY_BINDING_KEYS: tuple[str, ...] = (
    "detector_id", "binding_key", "channels", "state", "state_reason", "clean_weeks_used", "calibrated_from",
    "calibrated_to", "params_has_regime", "params_has_seasonal", "params_has_limit_rest", "usable_seasons",
)
# The committed heating-rest recheck (HR-3) was written with these keys and is never regenerated (ADR-061 section 6).
HEATING_REST_BINDING_KEYS: tuple[str, ...] = (
    "detector_id", "binding_key", "channels", "state", "state_reason", "clean_weeks_used", "calibrated_from",
    "calibrated_to", "params_has_regime", "params_has_seasonal", "params_has_limit_rest", "params_has_heating_rest",
    "usable_seasons",
)
BINDING_KEYS: tuple[str, ...] = (
    "detector_id", "binding_key", "channels", "state", "state_reason", "clean_weeks_used", "calibrated_from",
    "calibrated_to", "params_has_regime", "params_has_seasonal", "params_has_limit_rest", "params_has_heating_rest",
    "params_has_limit_always", "params_has_min_duration", "usable_seasons",
)

# Limits stated in the report (ADR-048 D6 and the CTX-5 brief).
LIMIT_CODE_DEFAULT = "the code default document is not the greenhouse's real config"
LIMIT_NEIGHBOUR_DAYS = (
    "the REAL-1 rules compare an episode with neighbouring days that hold no other episode of the binding, so the "
    "verdict of an unchanged episode can change when other episodes disappear"
)
LIMIT_OLD_DETECTORS = (
    "the stored document can also change the old rule detectors and through them the clean weeks: old_totals per "
    "arm are listed, a difference between arms is flagged"
)

# Engineer's notes on lost REAL-1 true episodes, keyed by
# rdc.note_key(detector, binding_key, onset). Written after reading the
# committed run; merged in by the runner; a note never changes a count or a
# reason.
_PAIR_KEY = "temperature|measured_plant_temp"
_NOTE_PAIR_REGIME = (
    "Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this "
    "span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether "
    "the spread at this hour grew; the reason names the first arm in which it disappears, nothing more."
)
_NOTE_PAIR_WINTER = (
    "Lost once the season map is stored, also in full. The onset month is winter in the default map (October to "
    "April); in these arms the binding is calibrated on 16 clean weeks from 2026-03-16 to 2026-11-09 instead of 8 "
    "from 2026-08-10, with summer and winter both usable."
)
_NOTE_PAIR_SUMMER_ONLY = (
    "Lost in season_map_only only: with the day window added (full) an episode of the binding overlaps it again."
)
_NOTE_PAIR_TOGETHER = "Lost in full only: each single-part arm still has an episode of the binding overlapping it."
_NOTE_AIR_HELD = (
    "REAL-1's own note on this episode reads it as unclear rather than true (the air held at night by the "
    "heating controller). Lost once the season map is stored; there the nearest temperature episode lies about "
    "20 h away."
)
_NOTE_PIPE = (
    "In season_map_only and full a measured_pipe_1_temp episode starts 2.0 h from this span on the same day "
    "(verdict false) without overlapping it."
)
NOTES: dict[str, str] = {
    **{f"{PAIR_ID}|{_PAIR_KEY}|{o}": _NOTE_PAIR_REGIME for o in (
        "2026-01-08T17:20:00+00:00", "2026-01-18T16:45:00+00:00", "2026-02-11T17:15:00+00:00",
        "2026-02-12T17:20:00+00:00", "2026-02-12T22:45:00+00:00", "2026-03-11T01:35:00+00:00",
        "2026-04-02T16:35:00+00:00", "2026-04-09T19:30:00+00:00", "2026-04-10T19:15:00+00:00",
        "2026-04-13T06:55:00+00:00", "2026-04-14T16:40:00+00:00", "2026-04-15T05:25:00+00:00",
        "2026-06-04T17:45:00+00:00", "2026-06-10T16:15:00+00:00", "2026-06-24T22:25:00+00:00",
        "2026-10-16T18:15:00+00:00",
    )},
    **{f"{PAIR_ID}|{_PAIR_KEY}|{o}": _NOTE_PAIR_WINTER for o in (
        "2026-02-09T23:25:00+00:00", "2026-02-24T12:20:00+00:00", "2026-04-05T02:55:00+00:00",
    )},
    **{f"{PAIR_ID}|{_PAIR_KEY}|{o}": _NOTE_PAIR_SUMMER_ONLY for o in (
        "2026-06-06T13:00:00+00:00", "2026-07-28T13:00:00+00:00", "2026-08-25T04:50:00+00:00",
        "2026-09-11T09:45:00+00:00",
    )},
    f"{PAIR_ID}|{_PAIR_KEY}|2026-02-21T02:25:00+00:00": _NOTE_PAIR_TOGETHER,
    f"{STUCK_ID}|temperature|2026-10-02T02:05:00+00:00": _NOTE_AIR_HELD,
    f"{STUCK_ID}|temperature|2026-10-11T00:35:00+00:00": _NOTE_AIR_HELD,
    f"{STUCK_ID}|measured_pipe_1_temp|2026-11-06T00:45:00+00:00": _NOTE_PIPE,
}


# ---------------------------------------------------------------------------
# arms
# ---------------------------------------------------------------------------


def config_arms(document: Mapping[str, Any]) -> dict[str, dict[str, Any] | None]:
    """The stored document per arm, in the order of ``ARMS``."""
    return {
        "no_config": None,
        "day_window_only": {"day_window": copy.deepcopy(document["day_window"])},
        "season_map_only": {"season_map": copy.deepcopy(document["season_map"])},
        "full": copy.deepcopy(dict(document)),
    }


def humidity_band_reach(document: Mapping[str, Any], key: str, level: float) -> dict[str, bool | None]:
    """Whether the stored humidity day and night bands reach ``level`` (None: no such band). No setpoint value."""
    setpoints = document.get("setpoints") if isinstance(document, Mapping) else None
    entry = setpoints.get(key) if isinstance(setpoints, Mapping) else None

    def reach(band: Any) -> bool | None:
        if not isinstance(band, (list, tuple)) or len(band) != 2:
            return None
        try:
            return float(band[1]) >= level
        except (TypeError, ValueError):
            return None

    if not isinstance(entry, Mapping):
        return {"day_reaches_100": None, "night_reaches_100": None}
    return {"day_reaches_100": reach(entry.get("day")), "night_reaches_100": reach(entry.get("night"))}


def params_facts(params: Mapping[str, Any]) -> dict[str, Any]:
    """The only facts of a binding's params that leave the run: six booleans and the usable season names."""
    params = params if isinstance(params, Mapping) else {}
    seasonal = params.get("seasonal")
    seasons = seasonal.get("seasons") if isinstance(seasonal, Mapping) else None
    limit_rest = params.get("limit_rest")
    usable = sorted(
        str(name) for name, p in (seasons or {}).items() if isinstance(p, Mapping) and p.get("usable") is True
    )
    return {
        "params_has_regime": "regime" in params,
        "params_has_seasonal": "seasonal" in params,
        "params_has_limit_rest": "limit_rest" in params,
        "params_has_heating_rest": "heating_rest" in params,
        "params_has_limit_always": isinstance(limit_rest, Mapping) and limit_rest.get("always") is True,
        "params_has_min_duration": "min_duration_hours" in params,
        "usable_seasons": usable,
    }


# ---------------------------------------------------------------------------
# comparison
# ---------------------------------------------------------------------------


def _ts(x: Any) -> pd.Timestamp:
    t = rdc.utc(x)
    if t is None:
        raise ValueError(f"episode time missing: {x!r}")
    return t


def _span(e: Mapping[str, Any]) -> tuple[pd.Timestamp, pd.Timestamp]:
    """[onset, end]; ``end`` is REAL-1's reported end (an ongoing episode ends at its last finite sample)."""
    return _ts(e["onset"]), _ts(e["end"])


def overlapping(before_episode: Mapping[str, Any], after_episodes: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """After episodes of the same detector and binding_key whose closed span overlaps the before episode's."""
    b0, b1 = _span(before_episode)
    out = []
    for a in after_episodes:
        if a["detector"] != before_episode["detector"] or a["binding_key"] != before_episode["binding_key"]:
            continue
        a0, a1 = _span(a)
        if a0 <= b1 and b0 <= a1:
            out.append(dict(a))
    return out


def deciding_measures(e: Mapping[str, Any]) -> dict[str, Any]:
    """The numbers REAL-1's rules decide on (ratios, coverages, a difference and a word; never a level)."""
    m = e.get("measures") or {}
    if e["detector"] == STUCK_ID:
        names = ("flat_ratio", "coverage", "same_level_episodes", "level_position")
    else:
        names = ("excess_in_ref_sd", "excess", "coverage")
    return {k: m.get(k) for k in names}


def _entry(e: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "detector": e["detector"],
        "binding_key": e["binding_key"],
        "channels": list(e.get("channels") or []),
        "onset": e["onset"],
        "end": e["end"],
        "duration_hours": e.get("duration_hours"),
        "mode": e.get("mode"),
        "rule": e.get("rule"),
        "deciding_measures": deciding_measures(e),
        "deciding": rdc.deciding_numbers({"detector": e["detector"], "measures": e.get("measures") or {}}),
    }


def _counts(episodes: Sequence[Mapping[str, Any]], detector: str) -> dict[str, dict[str, int]]:
    c: Counter = Counter((e["mode"], e["verdict"]) for e in episodes if e["detector"] == detector)
    out = {}
    for mode in MODES:
        row = {v: int(c[(mode, v)]) for v in VERDICTS}
        row["total"] = sum(row.values())
        out[mode] = row
    return out


def channel_table(episodes: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Channels x verdict: one row per (detector, channels) with true / false / unclear / total."""
    c: Counter = Counter((e["detector"], ",".join(e["channels"]), e["verdict"]) for e in episodes)
    rows = []
    for det, ch in sorted({(d, k) for d, k, _ in c}):
        row = {"detector": det, "channels": ch, **{v: int(c[(det, ch, v)]) for v in VERDICTS}}
        row["total"] = sum(row[v] for v in VERDICTS)
        rows.append(row)
    return rows


def compare(before_report: Mapping[str, Any], after_report: Mapping[str, Any]) -> dict[str, Any]:
    """Per detector: counts of both sides, coverage of REAL-1 true episodes, unchanged spans with a new verdict."""
    before = list(before_report["episodes"])
    after = list(after_report["episodes"])
    after_by_span = {(a["detector"], a["binding_key"], a["onset"], a["end"]): a for a in after}
    detectors: dict[str, Any] = {}
    for det in DETECTOR_IDS:
        trues = [e for e in before if e["detector"] == det and e["verdict"] == "true"]
        covered, shadow_only, lost = 0, 0, []
        for e in trues:
            hits = overlapping(e, after)
            if not hits:
                lost.append(_entry(e))
                continue
            covered += 1
            if e["mode"] == "alert" and all(h["mode"] == "shadow" for h in hits):
                shadow_only += 1
        changed = []
        for e in before:
            if e["detector"] != det:
                continue
            a = after_by_span.get((e["detector"], e["binding_key"], e["onset"], e["end"]))
            if a is not None and a["verdict"] != e["verdict"]:
                changed.append({
                    "detector": det, "binding_key": e["binding_key"], "onset": e["onset"], "end": e["end"],
                    "verdict_before": e["verdict"], "rule_before": e.get("rule"),
                    "verdict_after": a["verdict"], "rule_after": a.get("rule"),
                })
        detectors[det] = {
            "counts_before": _counts(before, det),
            "counts_after": _counts(after, det),
            "true_before": len(trues),
            "true_still_covered": covered,
            "true_only_shadow_now": shadow_only,
            "true_lost": lost,
            "unchanged_span_verdict_changed": changed,
        }
    return {"detectors": detectors, "channels_after": channel_table(after)}


def _key(e: Mapping[str, Any]) -> tuple[str, str, str]:
    return e["detector"], e["binding_key"], e["onset"]


def _reason_base(detector: str, lost_in: Sequence[str], *, heating_rest: bool = False,
                 baseline_base: str | None = None, limit_always: bool = False, min_duration: bool = False) -> str:
    """The reason base of a lost REAL-1 true episode.

    For a stuck_tolerant loss without a stored config (ADR-058 2.1):
    ``heating_rest`` is the binding's ``params_has_heating_rest`` in arm
    no_config; ``baseline_base`` is None when no baseline recheck is named,
    the baseline's own reason base when the baseline lost the same episode in
    its no_config arm, else ``""``. Called with the first two arguments only,
    the result is CTX-5's. ``limit_always`` and ``min_duration`` are the
    binding's ``params_has_limit_always`` and ``params_has_min_duration`` in
    arm no_config (ADR-061 section 6); left False, the result is HR-3's.
    """
    if "no_config" in lost_in:
        if detector == STUCK_ID:
            rules = [text for flag, text in ((heating_rest, REASON_HEATING_REST),
                                             (limit_always, REASON_LIMIT_ALWAYS),
                                             (min_duration, REASON_MIN_DURATION)) if flag]
            if baseline_base is None:
                if not (limit_always or min_duration):
                    return REASON_LIGHT_OR_HEATING if heating_rest else REASON_LIGHT
                return "one of: " + ", ".join([REASON_LIGHT, *rules]) + " (no baseline recheck named)"
            if baseline_base:
                return baseline_base
            if not rules:
                return REASON_UNEXPECTED_SINCE_BASELINE
            if len(rules) == 1:
                return rules[0]
            return "one of: " + ", ".join(rules)
        if detector == PAIR_ID:
            return REASON_PAIR_WITHOUT_CONFIG
        return f"UNEXPECTED: {detector} lost without a stored config"
    first = lost_in[0]
    if first == "day_window_only":
        return REASON_REGIME
    if first == "season_map_only":
        return REASON_SEASON
    return REASON_TOGETHER


def baseline_bases(baseline: Mapping[str, Any] | None) -> dict[tuple[str, str, str], str] | None:
    """Per (detector, binding_key, onset) lost in the baseline's no_config arm: its reason before the first '; '.

    None when no baseline is named.
    """
    if baseline is None:
        return None
    out: dict[tuple[str, str, str], str] = {}
    for e in baseline.get("true_lost") or []:
        if "no_config" in (e.get("lost_in") or []):
            out.setdefault(_key(e), str(e.get("reason") or "").split("; ", 1)[0])
    return out


def attribute(
    lost_by_arm: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    heating_rest_of: Mapping[tuple[str, str], bool] | None = None,
    baseline: Mapping[str, Any] | None = None,
    limit_always_of: Mapping[tuple[str, str], bool] | None = None,
    min_duration_of: Mapping[tuple[str, str], bool] | None = None,
) -> list[dict[str, Any]]:
    """One entry per REAL-1 true episode lost in at least one arm: ``lost_in`` (arm order) and ``reason``.

    ``heating_rest_of`` maps (detector, binding_key) to the binding's
    ``params_has_heating_rest`` in arm no_config (missing: False);
    ``baseline`` is a loaded recheck report or None (ADR-058 2.1);
    ``limit_always_of`` and ``min_duration_of`` map the same keys to
    ``params_has_limit_always`` and ``params_has_min_duration`` in arm
    no_config (missing: False; ADR-061 section 6).
    """
    heating_rest_of = heating_rest_of or {}
    limit_always_of = limit_always_of or {}
    min_duration_of = min_duration_of or {}
    bases = baseline_bases(baseline)
    first_seen: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    arms_of: dict[tuple[str, str, str], list[str]] = {}
    for arm in ARMS:
        for e in lost_by_arm.get(arm) or []:
            k = _key(e)
            first_seen.setdefault(k, e)
            if arm not in arms_of.setdefault(k, []):
                arms_of[k].append(arm)
    out = []
    for k in sorted(first_seen):
        e = first_seen[k]
        lost_in = arms_of[k]
        base = _reason_base(
            e["detector"], lost_in,
            heating_rest=bool(heating_rest_of.get((e["detector"], e["binding_key"]), False)),
            baseline_base=None if bases is None else bases.get(k, ""),
            limit_always=bool(limit_always_of.get((e["detector"], e["binding_key"]), False)),
            min_duration=bool(min_duration_of.get((e["detector"], e["binding_key"]), False)),
        )
        deciding = e.get("deciding") or rdc.deciding_numbers(
            {"detector": e["detector"], "measures": e.get("deciding_measures") or {}})
        out.append({
            "detector": e["detector"],
            "binding_key": e["binding_key"],
            "channels": list(e.get("channels") or []),
            "onset": e["onset"],
            "end": e["end"],
            "duration_hours": e.get("duration_hours"),
            "mode_before": e.get("mode"),
            "rule": e.get("rule"),
            "deciding_measures": dict(e.get("deciding_measures") or {}),
            "lost_in": list(lost_in),
            "reason": f"{base}; REAL-1 verdict true by {e.get('rule')}: {deciding}",
        })
    return out


def lost_by_arm(arm_compares: Mapping[str, Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The true_lost entries of every detector, per arm."""
    return {
        arm: [x for det in DETECTOR_IDS for x in cmp["detectors"][det]["true_lost"]]
        for arm, cmp in arm_compares.items()
    }


def with_notes(entries: Iterable[Mapping[str, Any]], notes: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The entries with ``note`` from ``notes`` (default ``NOTES``); counts and reasons untouched."""
    notes = NOTES if notes is None else notes
    return [{**e, "note": notes.get(rdc.note_key(e["detector"], e["binding_key"], e["onset"]), "")} for e in entries]


def notes_for_run(baseline_given: bool) -> dict[str, str]:
    """``NOTES`` without a baseline; with one only the pair_air_canopy notes (CTX-5 wrote the stuck notes about its
    own run, ADR-058 2.1)."""
    if not baseline_given:
        return NOTES
    return {k: v for k, v in NOTES.items() if k.startswith(f"{PAIR_ID}|")}


def pair_fallback(before_report: Mapping[str, Any], no_config_report: Mapping[str, Any]) -> tuple[bool, dict[str, list]]:
    """Whether the pair_air_canopy episodes of arm no_config equal REAL-1's in binding_key, onset, end and mode."""

    def keys(report: Mapping[str, Any]) -> set[tuple[str, str, str, str]]:
        return {(e["binding_key"], e["onset"], e["end"], e["mode"]) for e in report["episodes"] if e["detector"] == PAIR_ID}

    b, a = keys(before_report), keys(no_config_report)
    fields = ("binding_key", "onset", "end", "mode")
    diff = {
        "only_before": [dict(zip(fields, k)) for k in sorted(b - a)],
        "only_no_config": [dict(zip(fields, k)) for k in sorted(a - b)],
    }
    return b == a, diff


def old_totals_differ(old_totals_by_arm: Mapping[str, Mapping[str, int]]) -> list[str]:
    """The arms whose old_totals differ from those of no_config."""
    ref = dict(old_totals_by_arm.get("no_config") or {})
    return [arm for arm in ARMS if arm != "no_config" and arm in old_totals_by_arm
            and dict(old_totals_by_arm[arm]) != ref]


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def arm_binding(binding: Mapping[str, Any], facts: Mapping[str, Any] | None) -> dict[str, Any]:
    """A binding of REAL-1's report for this file: state and calibration span, of params only ``params_facts``."""
    facts = facts or params_facts({})
    return {
        "detector_id": binding["detector_id"],
        "binding_key": binding["binding_key"],
        "channels": list(binding.get("channels") or []),
        "state": binding.get("state"),
        "state_reason": binding.get("state_reason"),
        "clean_weeks_used": binding.get("clean_weeks_used"),
        "calibrated_from": binding.get("calibrated_from"),
        "calibrated_to": binding.get("calibrated_to"),
        "params_has_regime": bool(facts["params_has_regime"]),
        "params_has_seasonal": bool(facts["params_has_seasonal"]),
        "params_has_limit_rest": bool(facts["params_has_limit_rest"]),
        "params_has_heating_rest": bool(facts["params_has_heating_rest"]),
        "params_has_limit_always": bool(facts.get("params_has_limit_always", False)),
        "params_has_min_duration": bool(facts.get("params_has_min_duration", False)),
        "usable_seasons": list(facts["usable_seasons"]),
    }


def before_block(before_report: Mapping[str, Any]) -> dict[str, Any]:
    """The REAL-1 side: its commit, tenant hash, counts and bindings (params dropped)."""
    meta = before_report.get("meta") or {}
    return {
        "commit": meta.get("commit"),
        "tenant_sha256": (meta.get("tenant") or {}).get("sha256"),
        "counts": [dict(r) for r in before_report["counts"]],
        "bindings": [
            {k: b.get(k) for k in ("detector_id", "binding_key", "channels", "state", "state_reason",
                                   "clean_weeks_used", "calibrated_from", "calibrated_to")}
            for b in before_report["bindings"]
        ],
    }


def build_recheck_report(
    *,
    meta: Mapping[str, Any],
    before_report: Mapping[str, Any],
    arm_reports: Mapping[str, Mapping[str, Any]],
    arm_facts: Mapping[str, Mapping[tuple[str, str], Mapping[str, Any]]],
    arm_documents: Mapping[str, Mapping[str, Any] | None],
    notes: Mapping[str, str] | None = None,
    baseline: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The recheck JSON from REAL-1's committed report and one REAL-1 report per arm.

    ``baseline``: a loaded earlier recheck that the stuck_tolerant losses without a stored config are attributed
    against (ADR-058 2.1), or None.
    """
    no_config_facts = arm_facts.get("no_config") or {}
    heating_rest_of = {k: bool((f or {}).get("params_has_heating_rest", False)) for k, f in no_config_facts.items()}
    limit_always_of = {k: bool((f or {}).get("params_has_limit_always", False)) for k, f in no_config_facts.items()}
    min_duration_of = {k: bool((f or {}).get("params_has_min_duration", False)) for k, f in no_config_facts.items()}
    arms: dict[str, Any] = {}
    compares: dict[str, Any] = {}
    for arm in ARMS:
        if arm not in arm_reports:
            continue
        rep = arm_reports[arm]
        facts = arm_facts.get(arm) or {}
        cmp = compare(before_report, rep)
        for det in DETECTOR_IDS:
            d = cmp["detectors"][det]
            d["true_lost"] = with_notes(d["true_lost"], notes)
        compares[arm] = cmp
        doc = arm_documents.get(arm)
        arms[arm] = {
            "document_parts": sorted(doc) if doc is not None else [],
            "bindings": [arm_binding(b, facts.get((b["detector_id"], b["binding_key"]))) for b in rep["bindings"]],
            "counts": [dict(r) for r in rep["counts"]],
            "old_totals": dict(rep["old_totals"]),
            "compare": cmp,
            "episodes": [dict(e) for e in rep["episodes"]],
        }
    if "no_config" in arm_reports:
        equal, diff = pair_fallback(before_report, arm_reports["no_config"])
    else:
        equal, diff = None, {"only_before": [], "only_no_config": []}
    return {
        "meta": dict(meta),
        "before": before_block(before_report),
        "arms": arms,
        "true_lost": with_notes(
            attribute(lost_by_arm(compares), heating_rest_of=heating_rest_of, baseline=baseline,
                      limit_always_of=limit_always_of, min_duration_of=min_duration_of), notes),
        "pair_fallback_equal": equal,
        "pair_fallback_differences": diff,
        "old_totals_differ": old_totals_differ({a: r["old_totals"] for a, r in arm_reports.items()}),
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
# Markdown
# ---------------------------------------------------------------------------


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _fmt(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.1f}"
    return str(x)


def _channel_rows(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    out = ["| detector | channels | true | false | unclear | total |", "|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['detector']} | {_cell(r['channels'])} | {r['true']} | {r['false']} | {r['unclear']} | "
                   f"{r['total']} |")
    return out


def render_markdown(report: Mapping[str, Any], before_episodes: Sequence[Mapping[str, Any]]) -> str:
    """The seven parts of the CTX-5 brief, in order; no conclusion, no recommendation."""
    arms = report["arms"]
    lines = ["| arm | detector | mode | true | false | unclear | total |", "|---|---|---|---|---|---|---|"]
    for side, counts in [("before", report["before"]["counts"])] + [(a, arms[a]["counts"]) for a in arms]:
        for r in counts:
            lines.append(f"| {side} | {r['detector']} | {r['mode']} | {r['true']} | {r['false']} | {r['unclear']} | "
                         f"{r['total']} |")
    lines += ["", "| detector | arm | true_before | true_still_covered | true_only_shadow_now | true_lost | "
                  "unchanged_span_verdict_changed |", "|---|---|---|---|---|---|---|"]
    for det in DETECTOR_IDS:
        for arm in arms:
            d = arms[arm]["compare"]["detectors"][det]
            lines.append(f"| {det} | {arm} | {d['true_before']} | {d['true_still_covered']} | "
                         f"{d['true_only_shadow_now']} | {len(d['true_lost'])} | "
                         f"{len(d['unchanged_span_verdict_changed'])} |")
    lines += ["", "Bindings per arm:", ""]
    for arm in arms:
        for b in arms[arm]["bindings"]:
            seasons = ", ".join(b["usable_seasons"]) or "none"
            lines.append(f"- {arm}, {b['detector_id']} `{b['binding_key']}`: {b['state']}, reason: "
                         f"{b['state_reason'] or 'none'}, clean weeks used: {_fmt(b['clean_weeks_used'])}, "
                         f"usable seasons: {seasons}")
    lines += ["", "Channels x verdict, before:", ""]
    lines += _channel_rows(channel_table(before_episodes))
    lines += ["", "Channels x verdict, full:", ""]
    lines += _channel_rows(arms["full"]["compare"]["channels_after"] if "full" in arms else [])
    lines += ["", "Lost REAL-1 true episodes:", "",
              "| detector | channels | onset | duration h | lost_in | reason | note |", "|---|---|---|---|---|---|---|"]
    for e in report["true_lost"]:
        lines.append(f"| {e['detector']} | {_cell(','.join(e['channels']))} | {e['onset']} | "
                     f"{_fmt(e['duration_hours'])} | {', '.join(e['lost_in'])} | {_cell(e['reason'])} | "
                     f"{_cell(e.get('note') or '')} |")
    if not report["true_lost"]:
        lines.append("| none | | | | | | |")
    differ = report["old_totals_differ"]
    lines += ["", f"pair_fallback_equal: {_fmt(report['pair_fallback_equal'])}",
              f"old_totals_differ: {', '.join(differ) if differ else 'none'}"]
    meta = report["meta"]
    lines += ["", f"config_source: {meta.get('config_source')}", "", "Limits:", ""]
    lines += [f"- {_cell(x)}" for x in meta.get("limits", [])]
    lines.append("")
    return "\n".join(lines)
