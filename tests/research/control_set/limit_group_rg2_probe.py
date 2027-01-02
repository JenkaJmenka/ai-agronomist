"""Probe of rule RG2: the family rows shortly before a stay at the limit, and the noise rows inside it, counted
with the stay as ONE episode, in two window arms; and whether R04's start tolerance lets a correct step detector
pass. Counts only (ADR-101 section 11.22; T-RG-2).

One process, two uploads (real, generated), no switch, no child. The real upload runs with ``calibration=True``
and the probe callable ``make_probe(labels=True)`` (the labelled rows of
``noise_probe.make_probe(rule=False, labels=True)`` plus the stored stay rows); the generated upload runs with
``make_probe(labels=False)`` (the stay rows only). Four views of the stored episodes of each upload:

- ``today``: the stored episodes untouched;
- ``rg1``: the view of rule RG1 (``limit_group_probe.group_episodes``; RG1 is not re-implemented here);
- ``rg2_own_gap`` and ``rg2_day``: the stored list in the same order with each anchor replaced by its group
  episode of that arm and every RG1 member and taken row removed (the input list and its dicts are not changed).

Rule RG2, as fixed by ADR-101 section 11.22.5 (nothing of it is a parameter: no function argument of the run,
command-line option or environment variable varies it; no channel key, source name, quantity or number of hours
or minutes is typed here, only the three target words of :data:`FAMILY_TARGETS` and the evidence key
:data:`GAP_KEY`; every instant is compared through ``stuck_probe._utc``, never as text):

- family sources: the sources of ``types.json`` whose type has a target in :data:`FAMILY_TARGETS`;
- family row: an episode whose sources are a non-empty list of family sources;
- window of an anchor: arm ``own_gap``, the stored ``merge_gap_hours`` of the one stay record that is the same row
  as the anchor (a finite number above 0, not a bool), else no window; arm ``day``,
  ``src.models.site_detection.setpoint_check.WINDOW_HOURS`` (read once inside :func:`measure`);
- taken row: not an anchor and not an RG1 member, exactly the anchor's one channel, a family row, and either
  ``inside`` (closed spans overlap) or ``lead`` (it ends before the anchor's start with a silence, measured from
  the anchor's start only, not longer than the window); anchors in RG1's order, a row joins the first it fits;
- group episode: the anchor's channels, start, end, table, mode and ongoing; the sorted set of the sources of
  the anchor, its RG1 members and its taken rows. The span never grows.

The verdict is one word per arm, the first that applies, in the order of :data:`VERDICTS`: ``verdict`` for the arm
``own_gap`` (the rule), ``verdict_day`` for the arm ``day``.

The raw value (episodes with timestamps, the labelled rows, the stay records, float hours) is written only to
``<out-dir>/limit_group_rg2_probe_work/raw.json`` outside the repository; only the counts-only report is written
and printed (checked by :func:`check_counts_only` before it is written; :data:`END_EXPECTED` is not in it).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.limit_group_rg2_probe --out-dir <dir outside the repository> \
        [--cases <path>]

Import rule: importing this module imports nothing under ``src``, and the module imports no name from ``src`` at
module level. ``limit_group_probe``, ``noise_probe``, ``humidity_stuck_probe``, ``run``, ``schema``, ``score``,
``leave_one_out`` and ``stuck_probe`` are imported at the top (they import nothing under ``src``); ``episodes``
and ``generated`` of this package, ``tests.research.injection.corpus``, ``tests.research.injection.faults`` and
every name from ``src`` (``src.db.models``, ``src.models.site_detection.setpoint_check``) are imported inside
:func:`measure`, the async probe of :func:`make_probe`, or :func:`sample_step`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import (
    humidity_stuck_probe,
    leave_one_out,
    limit_group_probe,
    noise_probe,
    run,
    schema,
    score,
    stuck_probe,
)

MODULE = "tests.research.control_set.limit_group_rg2_probe"
REPORT_FILE = "control_set_limit_group_rg2_probe.json"
WORK_DIR_NAME = "limit_group_rg2_probe_work"
RAW_FILE = "raw.json"

RULE = "RG2"
TARGET_ID = limit_group_probe.TARGET_ID
END_EXPECTED = limit_group_probe.END_ALT
STEP_CASE_ID = "R04"
FAMILY_TARGETS: tuple[str, ...] = ("stuck", "stuck_at_physical_limit", "noise")
GAP_KEY = "merge_gap_hours"
CAP_SOURCE_KEY = "cap_source"

ARM_OWN_GAP = "own_gap"
ARM_DAY = "day"
ARMS: tuple[str, ...] = (ARM_OWN_GAP, ARM_DAY)

VIEW_TODAY = "today"
VIEW_RG1 = "rg1"
VIEWS: tuple[str, ...] = (VIEW_TODAY, VIEW_RG1, "rg2_" + ARM_OWN_GAP, "rg2_" + ARM_DAY)

INSIDE = "inside"
LEAD = "lead"
POSITIONS: tuple[str, ...] = (INSIDE, LEAD)
UNLABELLED = "unlabelled"
FORMS: tuple[str, ...] = ("to_label_end", "one_sample")
FORM_TO_LABEL_END, FORM_ONE_SAMPLE = FORMS

NOT_RUN = "not_run"
NOT_COMPARABLE = "not_comparable"
NO_ANCHOR = "no_anchor"
ROW_LOST = "row_lost"
MEMBER_BEYOND_SPAN = "member_beyond_span"
WIDER = "wider"
MATCH_REMOVED = "match_removed"
LOST_CASE = "lost_case"
HIDDEN_IN_OLDER_GROUP = "hidden_in_older_group"
NO_GAIN = "no_gain"
R01_FAILS = "r01_fails"
R01_PASSES = "r01_passes"
VERDICTS: tuple[str, ...] = (NOT_RUN, NOT_COMPARABLE, NO_ANCHOR, ROW_LOST, MEMBER_BEYOND_SPAN, WIDER, MATCH_REMOVED,
                             LOST_CASE, HIDDEN_IN_OLDER_GROUP, NO_GAIN, R01_FAILS, R01_PASSES)

REAL, GENERATED = limit_group_probe.REAL, limit_group_probe.GENERATED
KINDS: tuple[str, ...] = limit_group_probe.KINDS
LABEL_WORDS: tuple[str, ...] = limit_group_probe.LABEL_WORDS

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]

_one_channel = limit_group_probe._one_channel
_sources = limit_group_probe._sources
_overlaps = limit_group_probe._overlaps
_utc = stuck_probe._utc


def view_of(arm: str) -> str:
    """The view name of an arm: ``'rg2_' + arm``."""
    if arm not in ARMS:
        raise ValueError(f"arm must be one of {ARMS}, not {arm!r}")
    return "rg2_" + arm


# ---------------------------------------------------------------------------
# rule RG2 (pure)
# ---------------------------------------------------------------------------


def family_sources(types: Mapping[str, Any]) -> frozenset[str]:
    """The keys ``s`` of ``types['sources']`` whose type ``types['types'][types['sources'][s]]`` has a target in
    :data:`FAMILY_TARGETS`; a source whose type is missing or has no target is not one."""
    sources = types.get("sources") or {}
    type_table = types.get("types") or {}
    out = set()
    for s, t in sources.items():
        entry = type_table.get(t) if isinstance(t, str) else None
        if isinstance(entry, Mapping) and entry.get("target") in FAMILY_TARGETS:
            out.add(str(s))
    return frozenset(out)


def is_family_row(episode: Mapping[str, Any], family: frozenset[str] | set[str]) -> bool:
    """The episode's ``sources`` are a non-empty list and every entry is a family source."""
    sources = episode.get("sources")
    if not isinstance(sources, (list, tuple)) or not sources:
        return False
    return all(str(s) in family for s in sources)


def _positive_hours(value: Any) -> dt.timedelta | None:
    """``timedelta(hours=value)`` for an int or float (not a bool), finite and above 0; else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return dt.timedelta(hours=value)


def stay_of(anchor: Mapping[str, Any], stays: Sequence[Mapping[str, Any]] | None) -> Mapping[str, Any] | None:
    """The one stay record that is the same row as the anchor (``humidity_stuck_probe.same_row``); None when
    there is none or more than one."""
    found = [s for s in (stays or []) if humidity_stuck_probe.same_row(anchor, s)]
    return found[0] if len(found) == 1 else None


def own_gap(anchor: Mapping[str, Any], stays: Sequence[Mapping[str, Any]] | None) -> dt.timedelta | None:
    """The stored gap of the anchor's one stay record as a timedelta, when it is a finite number above 0."""
    stay = stay_of(anchor, stays)
    return None if stay is None else _positive_hours(stay.get(GAP_KEY))


def day_window(hours: Any) -> dt.timedelta | None:
    """The day window as a timedelta, when ``hours`` is a finite number above 0; else None."""
    return _positive_hours(hours)


def window_of(anchor: Mapping[str, Any], arm: str, *, stays: Sequence[Mapping[str, Any]] | None,
              day: dt.timedelta | None) -> dt.timedelta | None:
    """The window of an anchor in an arm: its own stored gap (``own_gap``) or the day window (``day``)."""
    if arm == ARM_OWN_GAP:
        return own_gap(anchor, stays)
    if arm == ARM_DAY:
        return day
    raise ValueError(f"arm must be one of {ARMS}, not {arm!r}")


def position_of(row: Mapping[str, Any], anchor: Mapping[str, Any], window: dt.timedelta | None) -> str | None:
    """``inside`` (closed spans overlap), ``lead`` (``row.end < anchor.start`` and ``anchor.start - row.end <=
    window``; never without a window) or None. Instants, never texts; the silence is from the anchor's start."""
    if _overlaps(row, anchor):
        return INSIDE
    if window is None:
        return None
    row_end, start = _utc(row["end"]), _utc(anchor["start"])
    if row_end < start and start - row_end <= window:
        return LEAD
    return None


def _on_channel(episode: Mapping[str, Any], anchor: Mapping[str, Any]) -> bool:
    channels = episode.get("channels")
    return isinstance(channels, (list, tuple)) and [str(c) for c in channels] == _one_channel(anchor)


def group_arm(episodes: Sequence[Mapping[str, Any]], types: Mapping[str, Any], arm: str, *,
              stays: Sequence[Mapping[str, Any]] | None, day: dt.timedelta | None,
              grouping: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Rule RG2 in one arm on one upload's stored episodes.

    ``{view, rg1, groups: [{anchor, members, taken: [{row, position}], episode, window}], taken, taken_by_position,
    beyond_end, starts_before_window, not_family: {source: count}, lost, off_channel_changed}``. ``rg1`` is
    ``limit_group_probe.group_episodes(episodes)`` (or ``grouping`` when given). The input list and its dicts are
    not changed; every episode that is not an anchor, an RG1 member or a taken row is in ``view`` as the same
    object.
    """
    eps = list(episodes)
    rg1 = grouping if grouping is not None else limit_group_probe.group_episodes(eps)
    family = family_sources(types)
    rg1_groups = list(rg1["groups"])
    anchors = [g["anchor"] for g in rg1_groups]
    windows = [window_of(a, arm, stays=stays, day=day) for a in anchors]
    anchor_ids = {id(a) for a in anchors}
    member_ids = {id(m) for g in rg1_groups for m in g["members"]}

    taken: list[list[dict[str, Any]]] = [[] for _ in rg1_groups]
    taken_ids: set[int] = set()
    not_family: dict[str, int] = defaultdict(int)
    for e in eps:
        if id(e) in anchor_ids or id(e) in member_ids:
            continue
        family_row = is_family_row(e, family)
        placed = False
        near_not_family = False
        for i, anchor in enumerate(anchors):         # the first anchor it fits, in RG1's order
            if not _on_channel(e, anchor):
                continue
            position = position_of(e, anchor, windows[i])
            if position is None:
                continue
            if family_row:
                taken[i].append({"row": e, "position": position})
                taken_ids.add(id(e))
                placed = True
                break
            near_not_family = True
        if not placed and near_not_family:
            for s in _sources(e):
                not_family[s] += 1

    groups: list[dict[str, Any]] = []
    episode_of: dict[int, dict[str, Any]] = {}
    beyond_end = 0
    before_window = 0
    by_position = {p: 0 for p in POSITIONS}
    for i, g in enumerate(rg1_groups):
        anchor = g["anchor"]
        start, end = _utc(anchor["start"]), _utc(anchor["end"])
        opens = start - windows[i] if windows[i] is not None else start
        for t in taken[i]:
            by_position[t["position"]] += 1
            if _utc(t["row"]["end"]) > end:
                beyond_end += 1
            if _utc(t["row"]["start"]) < opens:
                before_window += 1
        sources = set(_sources(anchor))
        for row in [*g["members"], *(t["row"] for t in taken[i])]:
            sources.update(_sources(row))
        episode = {"channels": list(anchor["channels"]), "start": anchor["start"], "end": anchor["end"],
                   "sources": sorted(sources), "table": anchor.get("table"), "mode": anchor.get("mode"),
                   "ongoing": anchor.get("ongoing")}
        episode_of[id(anchor)] = episode
        groups.append({"anchor": anchor, "members": list(g["members"]), "taken": taken[i], "episode": episode,
                       "window": windows[i]})

    view: list[Mapping[str, Any]] = []
    for e in eps:
        if id(e) in episode_of:
            view.append(episode_of[id(e)])
        elif id(e) in member_ids or id(e) in taken_ids:
            continue
        else:
            view.append(e)

    lost = limit_group_probe.row_lost(
        eps, {"grouped": view,
              "groups": [{"anchor": g["anchor"], "members": [*g["members"], *(t["row"] for t in g["taken"])]}
                         for g in groups]})
    return {"view": view, "rg1": rg1, "groups": groups, "taken": sum(len(t) for t in taken),
            "taken_by_position": by_position, "beyond_end": beyond_end, "starts_before_window": before_window,
            "not_family": dict(sorted(not_family.items())), **lost}


def is_hidden(row: Mapping[str, Any], anchor: Mapping[str, Any], day: dt.timedelta) -> bool:
    """The row starts MORE than the day window after its group's (anchor's) start; exactly a day is not hidden."""
    return _utc(row["start"]) - _utc(anchor["start"]) > day


def label_of(row: Mapping[str, Any], labelled: Sequence[Mapping[str, Any]] | None) -> str:
    """The word of the labelled row that is the same row, when it is one of the label words; else unlabelled."""
    for lab in labelled or []:
        if lab.get("label") in LABEL_WORDS and humidity_stuck_probe.same_row(row, lab):
            return str(lab["label"])
    return UNLABELLED


def _mode_word(mode: Any) -> str:
    return mode if mode in limit_group_probe.MODES else limit_group_probe.OTHER


def taken_rows(grouped: Mapping[str, Any], labelled: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """The taken rows by sources, channel, mode, position and label, sorted by those five words."""
    counts: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for g in grouped["groups"]:
        channel = _one_channel(g["anchor"])[0]
        for t in g["taken"]:
            row = t["row"]
            key = ("+".join(sorted(_sources(row))), channel, _mode_word(row.get("mode")), t["position"],
                   label_of(row, labelled))
            counts[key] += 1
    return [{"sources": k[0], "channel": k[1], "mode": k[2], "position": k[3], "label": k[4], "count": n}
            for k, n in sorted(counts.items())]


def arm_counts(grouped: Mapping[str, Any], labelled: Sequence[Mapping[str, Any]] | None) -> dict[str, Any]:
    return {"taken": int(grouped["taken"]), "taken_by_position": dict(grouped["taken_by_position"]),
            "beyond_end": int(grouped["beyond_end"]), "starts_before_window": int(grouped["starts_before_window"]),
            "not_family": dict(grouped["not_family"]), "rows": taken_rows(grouped, labelled),
            "lost": int(grouped["lost"]), "off_channel_changed": int(grouped["off_channel_changed"])}


def case_arm(case: Mapping[str, Any], grouped: Mapping[str, Any], types: Mapping[str, Any],
             day: dt.timedelta | None) -> dict[str, Any]:
    """``{wider, matches_absorbed, matches_removed, matches_hidden}`` of one case in one arm on its own upload.

    ``matches_hidden`` is None without a day window and counted only for a case whose expected episodes are not
    ``'0'``, per group whose anchor does not match the case."""
    wider = absorbed = removed = hidden = 0
    silent = str(case["expected"]["episodes"]) == "0"
    for g in grouped["groups"]:
        rows = [t["row"] for t in g["taken"]]
        group_matches = score.matches(case, g["episode"], types)
        anchor_matches = score.matches(case, g["anchor"], types)
        if (group_matches and not anchor_matches
                and not any(score.matches(case, m, types) for m in g["members"])
                and not any(score.matches(case, r, types) for r in rows)):
            wider += 1
        for r in rows:
            if not score.matches(case, r, types):
                continue
            absorbed += 1
            if not group_matches:
                removed += 1
            if day is not None and not silent and not anchor_matches and is_hidden(r, g["anchor"], day):
                hidden += 1
    return {"wider": wider, "matches_absorbed": absorbed, "matches_removed": removed,
            "matches_hidden": None if day is None else hidden}


def rg1_case_hidden(case: Mapping[str, Any], grouped: Mapping[str, Any], types: Mapping[str, Any],
                    day: dt.timedelta) -> int:
    """The rule of ``matches_hidden`` applied to the RG1 members."""
    if str(case["expected"]["episodes"]) == "0":
        return 0
    return sum(1 for g in grouped["groups"] if not score.matches(case, g["anchor"], types)
               for m in g["members"] if score.matches(case, m, types) and is_hidden(m, g["anchor"], day))


def true_hidden(grouped: Mapping[str, Any], labelled: Sequence[Mapping[str, Any]] | None, day: dt.timedelta,
                *, members: bool) -> int:
    """The taken rows (or, with ``members``, the RG1 members) labelled true that are hidden."""
    out = 0
    for g in grouped["groups"]:
        rows = g["members"] if members else [t["row"] for t in g["taken"]]
        out += sum(1 for r in rows if is_hidden(r, g["anchor"], day) and label_of(r, labelled) == "true")
    return out


# ---------------------------------------------------------------------------
# the R04 check (pure)
# ---------------------------------------------------------------------------


def _step_source(case: Mapping[str, Any], types: Mapping[str, Any]) -> str | None:
    counted = set(case["expected"].get("count_types") or [])
    mapping = types.get("sources") or {}
    for s in sorted(mapping):
        if score.STAR in counted or mapping[s] in counted:
            return str(s)
    return None


def start_offsets(case: Mapping[str, Any], types: Mapping[str, Any], *, step: dt.timedelta) -> dict[str, list[int]]:
    """Per form, the sorted integer offsets ``k`` for which a hand-made episode starting at ``period.start + k *
    step`` matches the case and passes it alone (``score.matches`` and ``score.score_case``).

    ``k`` runs from ``-reach`` to ``reach``, ``reach`` = the whole number of steps in the start tolerance plus two.
    Form ``to_label_end`` ends at the period end, ``one_sample`` at its own start; an episode whose end is before
    its start is not built.
    """
    exp = case["expected"]
    tolerance = dt.timedelta(hours=float(exp.get("tolerance_start_hours") or 0))
    reach = int(tolerance // step) + 2
    period_start, period_end = _utc(exp["period"]["start"]), _utc(exp["period"]["end"])
    channel = str(list(exp["channels"])[0])
    source = _step_source(case, types)
    out: dict[str, list[int]] = {f: [] for f in FORMS}
    if source is None:
        return out
    for k in range(-reach, reach + 1):
        start = period_start + k * step
        for form in FORMS:
            end = period_end if form == FORM_TO_LABEL_END else start
            if end < start:
                continue
            episode = {"channels": [channel], "start": start.isoformat(), "end": end.isoformat(),
                       "sources": [source], "table": limit_group_probe.TABLE_SITE, "mode": None, "ongoing": False}
            if not score.matches(case, episode, types):
                continue
            entry = score.score_case(case, [episode], types, file_start=min(period_start, start),
                                     file_end=max(period_end, end))
            if entry["result"] == score.PASS:
                out[form].append(k)
    return {f: sorted(v) for f, v in out.items()}


def sample_step() -> dt.timedelta:
    """The harness sample step (``tests.research.injection.faults.SAMPLE_MINUTES``)."""
    from tests.research.injection import faults

    return dt.timedelta(minutes=faults.SAMPLE_MINUTES)


def r04_tolerance(cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
                  step: dt.timedelta) -> dict[str, Any]:
    """The report key ``r04_tolerance``: built from the cases alone (None values without the case)."""
    case = next((c for c in cases if c.get("id") == STEP_CASE_ID), None)
    out: dict[str, Any] = {"case": STEP_CASE_ID, "in_set": case is not None,
                           "sample_seconds": int(step.total_seconds()), "tolerance_start_seconds": None,
                           "forms": {f: {"passes_at_step": None, "passes_one_sample_late": None,
                                         "earliest_offset": None, "latest_offset": None} for f in FORMS}}
    if case is None:
        return out
    out["tolerance_start_seconds"] = int(dt.timedelta(
        hours=float(case["expected"].get("tolerance_start_hours") or 0)).total_seconds())
    offsets = start_offsets(case, types, step=step)
    for f in FORMS:
        ks = offsets[f]
        out["forms"][f] = {"passes_at_step": 0 in ks, "passes_one_sample_late": 1 in ks,
                           "earliest_offset": min(ks) if ks else None, "latest_offset": max(ks) if ks else None}
    return out


# ---------------------------------------------------------------------------
# the verdict (pure)
# ---------------------------------------------------------------------------


def verdict_of(arm: str, *, ran: bool, day_ok: bool, r01: Mapping[str, Any] | None,
               labels: Mapping[str, Any] | None, groups: Mapping[str, Any] | None,
               cases: Sequence[Mapping[str, Any]] | None, compare: Mapping[str, Any] | None,
               hidden: Mapping[str, Any] | None) -> str:
    """The first word that applies for one arm, in the order of :data:`VERDICTS`."""
    if not ran:
        return NOT_RUN
    r01 = r01 or {}
    if (r01.get("in_set") is not True or r01.get("stored_end_matches") is not True
            or (labels or {}).get("complete") is not True or day_ok is not True
            or (arm == ARM_OWN_GAP and r01.get("gap_known") is not True)):
        return NOT_COMPARABLE
    if r01.get("anchors_matched") == 0:
        return NO_ANCHOR
    per_kind = [(groups or {}).get(kind) or {} for kind in KINDS]
    rg1s = [g.get("rg1") or {} for g in per_kind]
    arms = [(g.get("arms") or {}).get(arm) or {} for g in per_kind]
    if any(c.get("lost") != 0 or c.get("off_channel_changed") != 0 for c in [*rg1s, *arms]):
        return ROW_LOST
    if any((r.get("beyond") or 0) > 0 for r in rg1s) or any((a.get("beyond_end") or 0) > 0 for a in arms):
        return MEMBER_BEYOND_SPAN
    per_case = [((c.get("arms") or {}).get(arm) or {}) for c in (cases or [])]
    if any((c.get("wider") or 0) > 0 for c in per_case):
        return WIDER
    if any((c.get("matches_removed") or 0) > 0 for c in per_case):
        return MATCH_REMOVED
    mine = (compare or {}).get(arm) or {}
    vs_today, vs_rg1 = mine.get("vs_today") or {}, mine.get("vs_rg1") or {}
    if vs_today.get("lost") or vs_rg1.get("lost"):
        return LOST_CASE
    h = (hidden or {}).get(arm) or {}
    if (h.get("added_true") or 0) + (h.get("added_case_matches") or 0) > 0:
        return HIDDEN_IN_OLDER_GROUP
    if not vs_rg1.get("gained"):
        return NO_GAIN
    if ((r01.get("passes") or {}).get(arm)) is not True:
        return R01_FAILS
    return R01_PASSES


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def stay_record(row: Any) -> dict[str, Any]:
    """One stored stay row as ``{channels, start, merge_gap_hours, cap_source}`` (HOLDS A TIMESTAMP)."""
    evidence = row.evidence if isinstance(row.evidence, Mapping) else None
    channels = [str(c) for c in row.channels] if row.channels else ([str(row.channel)] if row.channel else [])
    cap = evidence.get(CAP_SOURCE_KEY) if evidence is not None else None
    return {"channels": channels, "start": _utc(row.onset_ts).isoformat(),
            GAP_KEY: evidence.get(GAP_KEY) if evidence is not None else None,
            CAP_SOURCE_KEY: cap if isinstance(cap, str) else None}


def make_probe(*, labels: bool) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(...)`` / ``run_upload_frame(...)``.

    With ``labels``: the value of ``noise_probe.make_probe(rule=False, labels=True)`` awaited with the same
    ``(db, meta)``; without: ``{labelled: None, labels_complete: None}`` (noise_probe is not called). Either way
    the key ``stays`` is added: one :func:`stay_record` per stored site row of ``limit_group_probe.ANCHOR_SOURCE``
    of the scope.
    """
    want_labels = bool(labels)

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        from sqlalchemy import select

        from src.db.models import SiteDetectorEpisode
        from tests.research.control_set import episodes

        if want_labels:
            out = dict(await noise_probe.make_probe(rule=False, labels=True)(db, meta))
        else:
            out = {"labelled": None, "labels_complete": None}
        rows = (await db.execute(select(SiteDetectorEpisode).where(
            SiteDetectorEpisode.tenant_id == episodes.TENANT_ID,
            SiteDetectorEpisode.greenhouse_id == episodes.GREENHOUSE_ID,
            SiteDetectorEpisode.detector_id == limit_group_probe.ANCHOR_SOURCE,
        ))).scalars().all()
        out["stays"] = [stay_record(r) for r in rows]
        return out

    return probe


# ---------------------------------------------------------------------------
# the run (one process, the two uploads one after the other)
# ---------------------------------------------------------------------------


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """Both uploads; the raw value (HOLDS TIMESTAMPS; the work directory only).

    ``{tenant_sha256, channel_keys, injection, real, generated, errors, day_window_hours, sample_minutes}``:
    ``real`` is the value of ``episodes.run_upload(tenant, calibration=True, probe=make_probe(labels=True))``,
    ``generated`` that of ``episodes.run_upload_frame(injected, probe=make_probe(labels=False))``; None when the
    upload raised (its masked last line under ``errors``).
    """
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")

    schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    from src.models.site_detection import setpoint_check
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus, faults

    frame = corpus.read_raw_csv(tenant)
    raw: dict[str, Any] = {"tenant_sha256": schema.file_sha256(tenant),
                           "channel_keys": sorted(corpus.channel_columns(frame)),
                           "injection": None, REAL: None, GENERATED: None, "errors": {},
                           "day_window_hours": setpoint_check.WINDOW_HOURS,
                           "sample_minutes": faults.SAMPLE_MINUTES}

    try:
        raw[REAL] = episodes.run_upload(tenant, calibration=True, probe=make_probe(labels=True))
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][REAL] = limit_group_probe._masked_error(exc)

    try:
        injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
        del frame
        raw["injection"] = dict(injection)
        raw[GENERATED] = episodes.run_upload_frame(injected, probe=make_probe(labels=False))
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][GENERATED] = limit_group_probe._masked_error(exc)
    return raw


# ---------------------------------------------------------------------------
# the report (counts only)
# ---------------------------------------------------------------------------


def _whole_minutes(delta: dt.timedelta | None) -> int | None:
    return None if delta is None else int(round(delta.total_seconds() / 60))


def _r01_view(tcase: Mapping[str, Any], view: str, entry: Mapping[str, Any] | None,
              view_eps: Sequence[Mapping[str, Any]] | None, group_eps: Sequence[Mapping[str, Any]] | None,
              types: Mapping[str, Any], span: tuple[Any, Any] | None) -> dict[str, Any]:
    result, reason, matched, by_source = limit_group_probe._case_view(entry)
    out = {"result": result, "reason": reason, "matched": matched, "by_source": by_source, "groups_matched": None,
           "outside_group_by_source": None, "group_alone_result": None, "group_alone_reason": None}
    if view == VIEW_TODAY or view_eps is None or group_eps is None:
        return out
    ids = {id(e) for e in group_eps}
    matched_groups = [e for e in group_eps if score.matches(tcase, e, types)]
    out["groups_matched"] = len(matched_groups)
    out["outside_group_by_source"] = limit_group_probe._source_counts(
        [e for e in view_eps if id(e) not in ids and score.matches(tcase, e, types)])
    if len(matched_groups) == 1 and span is not None:
        alone = score.score_case(tcase, matched_groups, types, file_start=span[0], file_end=span[1])
        out["group_alone_result"] = str(alone["result"])
        out["group_alone_reason"] = None if alone["reason"] is None else str(alone["reason"])
    return out


def build_report(cases_path: str | Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report of a :func:`measure` value; checked by :func:`check_counts_only`. The R04 check
    reads its step from the harness (:func:`sample_step`) and is present whatever the uploads did."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])
    by_id = {str(c["id"]): c for c in cases}
    target = by_id.get(TARGET_ID)

    day_hours = raw.get("day_window_hours")
    day = day_window(day_hours)
    uploads = {kind: raw.get(kind) for kind in KINDS}
    probes = {k: (uploads[k].get("probe") if uploads[k] is not None else None) for k in KINDS}
    ran = all(uploads[k] is not None and probes[k] is not None for k in KINDS)
    labelled_real = probes[REAL].get("labelled") if probes[REAL] is not None else None
    labelled_of = {REAL: labelled_real, GENERATED: None}

    today: dict[str, list | None] = {}
    rg1: dict[str, dict[str, Any] | None] = {}
    arm_of: dict[str, dict[str, dict[str, Any] | None]] = {arm: {} for arm in ARMS}
    stays_of: dict[str, list] = {}
    for k in KINDS:
        stays_of[k] = list((probes[k] or {}).get("stays") or [])
        if uploads[k] is None:
            today[k] = rg1[k] = None
            for arm in ARMS:
                arm_of[arm][k] = None
            continue
        today[k] = list(uploads[k].get("episodes") or [])
        rg1[k] = limit_group_probe.group_episodes(today[k])
        for arm in ARMS:
            arm_of[arm][k] = group_arm(today[k], types, arm, stays=stays_of[k], day=day, grouping=rg1[k])

    views: dict[str, dict[str, list | None]] = {
        VIEW_TODAY: dict(today),
        VIEW_RG1: {k: (None if rg1[k] is None else rg1[k]["grouped"]) for k in KINDS},
    }
    group_eps: dict[str, dict[str, list | None]] = {
        VIEW_TODAY: {k: None for k in KINDS},
        VIEW_RG1: {k: (None if rg1[k] is None else [g["episode"] for g in rg1[k]["groups"]]) for k in KINDS},
    }
    for arm in ARMS:
        views[view_of(arm)] = {k: (None if arm_of[arm][k] is None else arm_of[arm][k]["view"]) for k in KINDS}
        group_eps[view_of(arm)] = {k: (None if arm_of[arm][k] is None
                                       else [g["episode"] for g in arm_of[arm][k]["groups"]]) for k in KINDS}

    # the four scores, each kind on its own upload
    results: dict[str, dict[str, Any] | None] = {v: None for v in VIEWS}
    spans: dict[str, tuple[Any, Any]] = {}
    if ran:
        errors = run._case_errors(cases, set(raw.get("channel_keys") or []), raw.get("injection") or {})
        spans = {k: (uploads[k]["meta"]["file_start"], uploads[k]["meta"]["file_end"]) for k in KINDS}
        for v in VIEWS:
            results[v] = limit_group_probe.score_view(cases, types, views[v], spans, errors)

    def cmp(a: str, b: str) -> dict[str, list[str]] | None:
        if results[a] is None or results[b] is None:
            return None
        c = leave_one_out.compare(results[a], results[b])
        return {"gained": sorted(c["gained"]), "lost": sorted(c["lost"])}

    compare: dict[str, Any] = {VIEW_RG1: cmp(VIEW_TODAY, VIEW_RG1)}
    for arm in ARMS:
        compare[arm] = {"vs_today": cmp(VIEW_TODAY, view_of(arm)), "vs_rg1": cmp(VIEW_RG1, view_of(arm))}
    entries = {v: ({c["id"]: c for c in results[v]["cases"]} if results[v] is not None else {}) for v in VIEWS}

    # windows
    windows = {"day_minutes": _whole_minutes(day), "anchors": {}}
    for k in KINDS:
        if rg1[k] is None:
            windows["anchors"][k] = None
            continue
        rows = []
        for g in rg1[k]["groups"]:
            anchor = g["anchor"]
            stay = stay_of(anchor, stays_of[k])
            cap = None if stay is None else stay.get(CAP_SOURCE_KEY)
            rows.append({"mode": _mode_word(anchor.get("mode")),
                         "gap_minutes": _whole_minutes(own_gap(anchor, stays_of[k])),
                         "gap_source": cap if isinstance(cap, str) else None,
                         "matches_target": None if target is None else score.matches(target, anchor, types)})
        windows["anchors"][k] = rows

    # groups per upload
    groups: dict[str, Any] = {}
    for k in KINDS:
        if rg1[k] is None:
            groups[k] = None
            continue
        groups[k] = {"rg1": limit_group_probe._group_counts(today[k], rg1[k]),
                     "arms": {arm: arm_counts(arm_of[arm][k], labelled_of[k]) for arm in ARMS}}

    # every case
    case_entries = []
    for case in cases:
        cid, kind = str(case["id"]), str(case["kind"])
        case_views = {}
        for v in VIEWS:
            r, s, m, b = limit_group_probe._case_view(entries[v].get(cid))
            case_views[v] = {"result": r, "reason": s, "matched": m, "by_source": b}
        case_arms = {arm: (None if arm_of[arm].get(kind) is None else case_arm(case, arm_of[arm][kind], types, day))
                     for arm in ARMS}
        case_entries.append({"id": cid, "kind": kind, "expected": str(case["expected"]["episodes"]),
                             "views": case_views, "arms": case_arms})

    # hidden
    hidden: dict[str, Any] = {}
    for arm in ARMS:
        if day is None or not all(arm_of[arm][k] is not None for k in KINDS):
            hidden[arm] = {"added_true": None, "added_case_matches": None, "rg1_true": None,
                           "rg1_case_matches": None}
            continue
        hidden[arm] = {
            "added_true": true_hidden(arm_of[arm][REAL], labelled_real, day, members=False),
            "added_case_matches": sum(int((c["arms"][arm] or {}).get("matches_hidden") or 0) for c in case_entries),
            "rg1_true": true_hidden(arm_of[arm][REAL], labelled_real, day, members=True),
            "rg1_case_matches": sum(rg1_case_hidden(c, arm_of[arm][str(c["kind"])], types, day) for c in cases),
        }

    # the target
    r01: dict[str, Any] = {"in_set": target is not None, "stored_end_matches": None, "anchors_matched": None,
                           "gap_known": None, "passes": {arm: None for arm in ARMS},
                           "views": {v: None for v in VIEWS}}
    if target is not None:
        r01["stored_end_matches"] = _utc(target["expected"]["period"]["end"]) == _utc(END_EXPECTED)
        tkind = str(target["kind"])
        if rg1[REAL] is not None:
            matched = [g["anchor"] for g in rg1[REAL]["groups"] if score.matches(target, g["anchor"], types)]
            r01["anchors_matched"] = len(matched)
            r01["gap_known"] = all(own_gap(a, stays_of[REAL]) is not None for a in matched)
        for arm in ARMS:
            entry = entries[view_of(arm)].get(TARGET_ID)
            r01["passes"][arm] = None if entry is None else entry["result"] == score.PASS
        for v in VIEWS:
            r01["views"][v] = _r01_view(target, v, entries[v].get(TARGET_ID), views[v].get(tkind),
                                        group_eps[v].get(tkind), types, spans.get(tkind))

    # labels of the real upload
    labels: dict[str, Any] | None = None
    if probes[REAL] is not None:
        labels = {"complete": probes[REAL].get("labels_complete") is True}
        if labelled_real is None:
            labels.update({did: None for did in limit_group_probe.LABELLED})
            labels.update({"absorbed_rg1": None, "absorbed_taken": {arm: None for arm in ARMS}})
        else:
            labels.update({did: limit_group_probe._label_counts(labelled_real, did)
                           for did in limit_group_probe.LABELLED})
            labels["absorbed_rg1"] = (limit_group_probe.absorbed_of(labelled_real, rg1[REAL]["groups"])
                                      if rg1[REAL] is not None else None)
            labels["absorbed_taken"] = {
                arm: (None if arm_of[arm][REAL] is None else limit_group_probe.absorbed_of(
                    labelled_real, [{"members": [t["row"] for t in g["taken"]]}
                                    for g in arm_of[arm][REAL]["groups"]]))
                for arm in ARMS}

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "verdict_day": None,
        "target": TARGET_ID,
        "views": list(VIEWS),
        "arms": list(ARMS),
        "windows": windows,
        "scores": {v: (None if results[v] is None else {"passed": int(results[v]["total"]["passed"]),
                                                        "cases": int(results[v]["total"]["cases"])})
                   for v in VIEWS},
        "compare": compare,
        "groups": groups,
        "r01": r01,
        "cases": case_entries,
        "hidden": hidden,
        "labels": labels,
        "r04_tolerance": r04_tolerance(cases, types, sample_step()),
    }
    words = {arm: verdict_of(arm, ran=ran, day_ok=day is not None, r01=r01, labels=labels, groups=groups,
                             cases=case_entries, compare=compare, hidden=hidden) for arm in ARMS}
    report["verdict"], report["verdict_day"] = words[ARM_OWN_GAP], words[ARM_DAY]
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``score._check_value`` on the whole
    report)."""
    score._check_value(dict(report), "$")


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


def _ids(ids: Sequence[str] | None) -> str:
    if ids is None:
        return "None"
    return ",".join(ids) if ids else "-"


def _flat(value: Any) -> str:
    if isinstance(value, Mapping):
        return "{" + ",".join(f"{k}:{_flat(v)}" for k, v in value.items()) + "}" if value else "-"
    if isinstance(value, (list, tuple)):
        return "[" + ";".join(_flat(v) for v in value) + "]"
    return str(value)


def _fields(fields: Mapping[str, Any] | None) -> str:
    if fields is None:
        return "None"
    return " ".join(f"{k}={_flat(v)}" for k, v in fields.items())


def _score_text(s: Mapping[str, Any] | None) -> str:
    return "None" if s is None else f"{s['passed']}/{s['cases']}"


def _cmp_text(name: str, c: Mapping[str, Any] | None) -> str:
    return (f" {name}_gained={_ids(None if c is None else c['gained'])}"
            f" {name}_lost={_ids(None if c is None else c['lost'])}")


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line, then ``windows``, ``groups``, ``taken``, ``r01``, ``hidden``, ``labels``, ``case`` and
    ``r04 tolerance:`` lines."""
    head = (f"limit group rg2 probe: verdict={report['verdict']} verdict_day={report['verdict_day']} "
            f"rule={report['rule']} target={report['target']}")
    for v in VIEWS:
        head += f" {v}={_score_text(report['scores'][v])}"
    compare = report["compare"]
    head += _cmp_text("rg1", compare[VIEW_RG1])
    for arm in ARMS:
        head += _cmp_text(f"{arm}_vs_today", compare[arm]["vs_today"])
        head += _cmp_text(f"{arm}_vs_rg1", compare[arm]["vs_rg1"])
    for arm in ARMS:
        head += f" r01_passes_{arm}={report['r01']['passes'][arm]}"
    lines = [head]
    w = report["windows"]
    lines.append(f"windows day_minutes={w['day_minutes']} "
                 + " ".join(f"{k}={_flat(w['anchors'][k])}" for k in KINDS))
    for kind in KINDS:
        g = report["groups"].get(kind)
        for arm in ARMS:
            if g is None:
                lines.append(f"groups {kind} {arm} None")
                continue
            a = dict(g["arms"][arm])
            rows = a.pop("rows")
            lines.append(f"groups {kind} {arm} {_fields(a)} rg1: {_fields(g['rg1'])}")
            for r in rows:
                lines.append(f"taken {kind} {arm} {_fields(r)}")
    r01 = report["r01"]
    for v in VIEWS:
        lines.append(f"r01 {v} in_set={r01['in_set']} stored_end_matches={r01['stored_end_matches']} "
                     f"anchors_matched={r01['anchors_matched']} gap_known={r01['gap_known']} "
                     + _fields(r01["views"][v]))
    for arm in ARMS:
        lines.append(f"hidden {arm} {_fields(report['hidden'][arm])}")
    lines.append("labels " + _fields(report["labels"]))
    for c in report["cases"]:
        lines.append(f"case {c['id']} kind={c['kind']} expected={c['expected']} "
                     + " ".join(f"{v}={_flat(c['views'][v])}" for v in VIEWS) + " "
                     + " ".join(f"{arm}={_flat(c['arms'][arm])}" for arm in ARMS))
    lines.append("r04 tolerance: " + _fields(report["r04_tolerance"]))
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--out-dir", type=Path, required=True, help="directory outside the repository")
    args = parser.parse_args(argv)

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the limit group rg2 probe report")
        work = run.refuse_inside_repository(out_dir / WORK_DIR_NAME, "the raw file")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    raw = measure(tenant, args.cases)
    (work / RAW_FILE).write_text(json.dumps(raw, indent=1, ensure_ascii=False, default=str) + "\n",
                                 encoding="utf-8")
    report = build_report(args.cases, raw)
    check_counts_only(report)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    for kind, why in sorted((raw.get("errors") or {}).items()):
        print(f"error {kind}: {why}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
