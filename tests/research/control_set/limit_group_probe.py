"""Probe of rule RG1: the rows inside one stay at the limit counted as ONE episode, for both ends of the R01
label, counts only (ADR-101 section 11.19; T-RG-1).

One process, two uploads (real, generated), no switch, no child. The real upload runs with ``calibration=True``
and the probe callable ``noise_probe.make_probe(rule=False, labels=True)``; the generated upload runs without a
probe. Two views of the stored episodes of each upload:

- ``today``: the stored episodes untouched;
- ``grouped``: the same list in the same order with each anchor replaced by its group episode and its members
  removed (the input list and its episodes are not changed).

Each view is scored under each of two label ends of the case :data:`TARGET_ID`, as ``run.run_arm`` scores in its
steps (e) and (f) (``run._case_errors``, ``score.score_cases`` per upload kind with its own file span,
``run._merge``):

- ``end_0715``: the cases as ``schema.load_cases`` returns them;
- ``end_0850``: a deep copy in which ``period.end`` and ``expected.period.end`` of :data:`TARGET_ID` only are
  :data:`END_ALT`; the tolerances stay; the cases file is never written.

Which end is right is Eugene's open point: the probe reports both and chooses none.

Rule RG1, as fixed by ADR-101 section 11.19.3 (nothing of it is a parameter: no function argument, command-line
option or environment variable varies it; no channel key, quantity or number of hours is typed here; every
instant is compared through ``stuck_probe._utc``, never as text):

- anchor: a normalised episode whose ``table`` is ``site_detector_episodes``, whose ``sources`` are exactly
  ``[ANCHOR_SOURCE]`` and whose ``channels`` are a list of exactly one key; any mode; taken in the order of their
  start instant, then input order (:func:`is_anchor`);
- member of an anchor: an episode that is not an anchor, whose ``channels`` equal the anchor's one-key list, whose
  ``sources`` are a non-empty list with every entry in :data:`MEMBER_SOURCES`, and whose span overlaps the
  anchor's (closed spans); any table, any mode; a row that overlaps two anchors is a member of the first only;
- beyond: a member that starts before its anchor's start or ends after its anchor's end;
- not grouped, unchanged: every other episode; ``mixed`` and ``other_source`` count those on exactly an anchor's
  channel that overlap that anchor (with a source of the three and one outside them; with none of the three,
  under each of its sources);
- group episode: the anchor's channels, start, end, table, mode and ongoing, and the sorted set of the sources of
  the anchor and its members (:func:`group_episodes`).

The verdict is one word, the first that applies, in the order of :data:`VERDICTS`.

The raw value (episodes with timestamps, the labelled rows) is written only to
``<out-dir>/limit_group_probe_work/raw.json`` outside the repository; only the counts-only report is written and
printed (ids, kind, source, mode, label-end and view names, counts, booleans, result, reason and verdict words;
checked by :func:`check_counts_only` before it is written; neither END constant is in it).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.limit_group_probe --out-dir <dir outside the repository> \
        [--cases <path>]

Import rule: importing this module imports nothing under ``src``, and the module imports no name from ``src``
anywhere. ``noise_probe``, ``humidity_stuck_probe``, ``run``, ``schema``, ``score``, ``leave_one_out`` and
``stuck_probe`` are imported at the top (they import nothing under ``src``); ``episodes`` and ``generated`` of
this package and ``tests.research.injection.corpus`` (which import the product) are imported inside functions.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import (
    humidity_stuck_probe,
    leave_one_out,
    noise_probe,
    run,
    schema,
    score,
    stuck_probe,
)

MODULE = "tests.research.control_set.limit_group_probe"
REPORT_FILE = "control_set_limit_group_probe.json"
WORK_DIR_NAME = "limit_group_probe_work"
RAW_FILE = "raw.json"

RULE = "RG1"
ANCHOR_SOURCE = "pinned_at_limit"
MEMBER_SOURCES: tuple[str, ...] = ("pinned_at_limit", "stuck_fault", "stuck_tolerant")
TARGET_ID = "R01"

# The question's fixed input (ADR-101 D119): the stored end of the target's label and the end where the data
# leaves the limit. Which is right is Eugene's open point; neither is written into the report.
END_STORED = "2026-12-25T07:15:00+00:00"
END_ALT = "2026-12-25T08:50:00+00:00"
END_0715 = "end_0715"
END_0850 = "end_0850"
LABEL_ENDS: tuple[str, ...] = (END_0715, END_0850)

VIEW_TODAY = "today"
VIEW_GROUPED = "grouped"
VIEWS: tuple[str, ...] = (VIEW_TODAY, VIEW_GROUPED)

INTERPLAY_IDS: tuple[str, ...] = ("R01", "R04", "G05")
LABELLED: tuple[str, ...] = ("stuck_tolerant", "pair_air_canopy")
LABEL_WORDS: tuple[str, ...] = ("true", "false", "unclear")
ABSORBED_DETECTOR = "stuck_tolerant"
MODES: tuple[str, ...] = ("alert", "shadow")
OTHER = "other"

# The value of episodes.TABLE_SITE, spelled out so that importing this module imports nothing under src
# (episodes imports the product); a test pins the equality.
TABLE_SITE = "site_detector_episodes"

NOT_RUN = "not_run"
NOT_COMPARABLE = "not_comparable"
NO_ANCHOR = "no_anchor"
ROW_LOST = "row_lost"
MEMBER_BEYOND_SPAN = "member_beyond_span"
WIDER = "wider"
LOST_CASE = "lost_case"
R01_FAILS_BOTH = "r01_fails_both"
R01_ONLY_0850 = "r01_only_0850"
R01_ONLY_0715 = "r01_only_0715"
R01_BOTH = "r01_both"
VERDICTS: tuple[str, ...] = (NOT_RUN, NOT_COMPARABLE, NO_ANCHOR, ROW_LOST, MEMBER_BEYOND_SPAN, WIDER, LOST_CASE,
                             R01_FAILS_BOTH, R01_ONLY_0850, R01_ONLY_0715, R01_BOTH)

REAL, GENERATED = run.REAL, run.GENERATED
KINDS: tuple[str, ...] = (REAL, GENERATED)
_DIGITS = re.compile(r"\d+")


# ---------------------------------------------------------------------------
# rule RG1 (pure)
# ---------------------------------------------------------------------------


def _one_channel(episode: Mapping[str, Any]) -> list[str] | None:
    """The episode's channels as a list of exactly one key, else None."""
    channels = episode.get("channels")
    if isinstance(channels, (list, tuple)) and len(channels) == 1:
        return [str(channels[0])]
    return None


def _sources(episode: Mapping[str, Any]) -> list[str]:
    sources = episode.get("sources")
    return [str(s) for s in sources] if isinstance(sources, (list, tuple)) else []


def _overlaps(row: Mapping[str, Any], anchor: Mapping[str, Any]) -> bool:
    """Closed spans compared as instants: ``row.start <= anchor.end and row.end >= anchor.start``."""
    return (stuck_probe._utc(row["start"]) <= stuck_probe._utc(anchor["end"])
            and stuck_probe._utc(row["end"]) >= stuck_probe._utc(anchor["start"]))


def is_anchor(episode: Mapping[str, Any]) -> bool:
    """A site-table episode whose sources are exactly ``[ANCHOR_SOURCE]`` on a list of exactly one channel."""
    sources = episode.get("sources")
    return (episode.get("table") == TABLE_SITE
            and isinstance(sources, (list, tuple)) and list(sources) == [ANCHOR_SOURCE]
            and _one_channel(episode) is not None)


def _is_member(episode: Mapping[str, Any], anchor: Mapping[str, Any]) -> bool:
    """Not an anchor, exactly the anchor's one channel, every source among the three, the spans overlap."""
    if is_anchor(episode):
        return False
    channels = episode.get("channels")
    if not isinstance(channels, (list, tuple)) or [str(c) for c in channels] != _one_channel(anchor):
        return False
    sources = _sources(episode)
    if not sources or any(s not in MEMBER_SOURCES for s in sources):
        return False
    return _overlaps(episode, anchor)


def _on_anchor(episode: Mapping[str, Any], anchors: Sequence[Mapping[str, Any]]) -> bool:
    """On exactly an anchor's one channel and overlapping that anchor."""
    channels = episode.get("channels")
    if not isinstance(channels, (list, tuple)):
        return False
    chans = [str(c) for c in channels]
    return any(chans == _one_channel(a) and _overlaps(episode, a) for a in anchors)


def _group_episode(anchor: Mapping[str, Any], members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    sources = set(_sources(anchor))
    for m in members:
        sources.update(_sources(m))
    return {"channels": list(anchor["channels"]), "start": anchor["start"], "end": anchor["end"],
            "sources": sorted(sources), "table": anchor.get("table"), "mode": anchor.get("mode"),
            "ongoing": anchor.get("ongoing")}


def group_episodes(episodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Rule RG1 on one upload's stored episodes.

    ``{grouped, groups: [{anchor, members, episode}], beyond, mixed, other_source: {source: count}}``; ``groups``
    in the order of the anchors' start instants, then input order; ``grouped`` in the input order with each
    anchor replaced by its group episode and the members removed. The input list and its episodes are not
    changed; every episode that is not an anchor or a member is in ``grouped`` as the same object.
    """
    eps = list(episodes)
    anchor_idx = sorted((i for i, e in enumerate(eps) if is_anchor(e)),
                        key=lambda i: (stuck_probe._utc(eps[i]["start"]), i))
    members: dict[int, list[int]] = {i: [] for i in anchor_idx}
    member_of: dict[int, int] = {}
    for j, e in enumerate(eps):
        if j in members:
            continue
        for i in anchor_idx:                       # the first anchor it joins, in anchor order
            if _is_member(e, eps[i]):
                members[i].append(j)
                member_of[j] = i
                break

    anchors = [eps[i] for i in anchor_idx]
    groups = []
    episode_of: dict[int, dict[str, Any]] = {}
    beyond = 0
    for i in anchor_idx:
        anchor = eps[i]
        mine = [eps[j] for j in members[i]]
        lo, hi = stuck_probe._utc(anchor["start"]), stuck_probe._utc(anchor["end"])
        beyond += sum(1 for m in mine if stuck_probe._utc(m["start"]) < lo or stuck_probe._utc(m["end"]) > hi)
        episode = _group_episode(anchor, mine)
        episode_of[i] = episode
        groups.append({"anchor": anchor, "members": mine, "episode": episode})

    mixed = 0
    other_source: dict[str, int] = defaultdict(int)
    grouped: list[Mapping[str, Any]] = []
    for j, e in enumerate(eps):
        if j in episode_of:
            grouped.append(episode_of[j])
            continue
        if j in member_of:
            continue
        grouped.append(e)
        if not _on_anchor(e, anchors):
            continue
        sources = _sources(e)
        inside = [s for s in sources if s in MEMBER_SOURCES]
        if inside and len(inside) < len(sources):
            mixed += 1
        elif not inside:
            for s in sources:
                other_source[s] += 1
    return {"grouped": grouped, "groups": groups, "beyond": beyond, "mixed": mixed,
            "other_source": dict(sorted(other_source.items()))}


def row_lost(today: Sequence[Mapping[str, Any]], grouping: Mapping[str, Any]) -> dict[str, int]:
    """``{lost, off_channel_changed}`` of one upload; both are 0 by construction.

    ``lost = len(today) - (len(grouped) + members)``; ``off_channel_changed`` = the episodes of ``today`` whose
    channels are not exactly one anchor channel and that are not in ``grouped`` as the same object.
    """
    grouped = grouping["grouped"]
    groups = grouping["groups"]
    members = sum(len(g["members"]) for g in groups)
    anchor_channels = [_one_channel(g["anchor"]) for g in groups]
    kept = {id(e) for e in grouped}
    off = 0
    for e in today:
        channels = e.get("channels")
        chans = [str(c) for c in channels] if isinstance(channels, (list, tuple)) else None
        if chans in anchor_channels:
            continue
        if id(e) not in kept:
            off += 1
    return {"lost": len(today) - (len(grouped) + members), "off_channel_changed": off}


# ---------------------------------------------------------------------------
# the two label ends (pure)
# ---------------------------------------------------------------------------


def cases_for(cases: list[dict[str, Any]], label_end: str) -> list[dict[str, Any]]:
    """The cases under one label end: the loaded list itself for :data:`END_0715`; for :data:`END_0850` a deep
    copy in which ``period['end']`` and ``expected['period']['end']`` of :data:`TARGET_ID` only are
    :data:`END_ALT` (the tolerances stay). Any other word raises ``ValueError``."""
    if label_end == END_0715:
        return cases
    if label_end == END_0850:
        out = copy.deepcopy(cases)
        for case in out:
            if case.get("id") == TARGET_ID:
                case["period"]["end"] = END_ALT
                case["expected"]["period"]["end"] = END_ALT
        return out
    raise ValueError(f"label_end must be one of {LABEL_ENDS}, not {label_end!r}")


# ---------------------------------------------------------------------------
# scores and counts (pure)
# ---------------------------------------------------------------------------


def score_view(cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
               episodes_by_kind: Mapping[str, Sequence[Mapping[str, Any]]], spans: Mapping[str, tuple[Any, Any]],
               errors: Mapping[str, str]) -> dict[str, Any]:
    """One merged section 4.4 body: real cases on the real view, generated cases on the generated view
    (``score.score_cases`` per kind with its own file span, then ``run._merge``), as ``run.run_arm`` (e), (f)."""
    parts = [score.score_cases([c for c in cases if c["kind"] == kind], episodes_by_kind[kind], types,
                               file_start=spans[kind][0], file_end=spans[kind][1], errors=errors)
             for kind in KINDS]
    return run._merge([c["id"] for c in cases], parts)


def wider_of(case: Mapping[str, Any], groups: Sequence[Mapping[str, Any]], types: Mapping[str, Any]) -> int:
    """The group episodes that match the case while neither their anchor nor any of their members does."""
    return sum(1 for g in groups
               if score.matches(case, g["episode"], types)
               and not score.matches(case, g["anchor"], types)
               and not any(score.matches(case, m, types) for m in g["members"]))


def absorbed_of(labelled: Sequence[Mapping[str, Any]], groups: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """``{true, false, unclear}``: the labelled ``stuck_tolerant`` rows that are the same row
    (``humidity_stuck_probe.same_row``) as a member of one of ``groups``, counted once each by their word."""
    out = {w: 0 for w in LABEL_WORDS}
    members = [m for g in groups for m in g["members"]]
    for row in labelled:
        if row.get("detector_id") != ABSORBED_DETECTOR or row.get("label") not in LABEL_WORDS:
            continue
        if any(humidity_stuck_probe.same_row(m, row) for m in members):
            out[row["label"]] += 1
    return out


def _by_mode(eps: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    out = {m: 0 for m in MODES}
    out[OTHER] = 0
    for e in eps:
        mode = e.get("mode")
        out[mode if mode in MODES else OTHER] += 1
    return out


def _group_counts(today: Sequence[Mapping[str, Any]], grouping: Mapping[str, Any]) -> dict[str, Any]:
    groups = grouping["groups"]
    anchors = [g["anchor"] for g in groups]
    members = [m for g in groups for m in g["members"]]
    by_source: dict[str, int] = defaultdict(int)
    for m in members:
        for s in sorted(set(_sources(m))):
            by_source[s] += 1
    return {"anchors": len(anchors), "anchors_by_mode": _by_mode(anchors), "members": len(members),
            "members_by_source": dict(sorted(by_source.items())), "members_by_mode": _by_mode(members),
            "beyond": int(grouping["beyond"]), "mixed": int(grouping["mixed"]),
            "other_source": dict(grouping["other_source"]), **row_lost(today, grouping)}


def _source_counts(eps: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for e in eps:
        for s in _sources(e):
            out[s] += 1
    return dict(sorted(out.items()))


def _case_view(entry: Mapping[str, Any] | None) -> tuple[Any, Any, Any, Any]:
    """``(result, reason, matched, by_source)`` of one score entry, all None without one."""
    if entry is None:
        return None, None, None, None
    return (str(entry["result"]), None if entry["reason"] is None else str(entry["reason"]),
            int(entry["matched"]), dict(entry["matched_by_source"]))


def verdict_of(*, ran: bool, r01: Mapping[str, Any] | None, labels: Mapping[str, Any] | None,
               groups: Mapping[str, Any] | None, wider: Sequence[str] | None,
               cases_lost: Mapping[str, Sequence[str] | None] | None) -> str:
    """The first that applies, in the order of :data:`VERDICTS`."""
    if not ran:
        return NOT_RUN
    r01 = r01 or {}
    if (r01.get("in_set") is not True or r01.get("stored_end_matches") is not True
            or (labels or {}).get("complete") is not True):
        return NOT_COMPARABLE
    if r01.get("anchors_matched") == 0:
        return NO_ANCHOR
    per_kind = [(groups or {}).get(kind) or {} for kind in KINDS]
    if any(g.get("lost") != 0 or g.get("off_channel_changed") != 0 for g in per_kind):
        return ROW_LOST
    if any((g.get("beyond") or 0) > 0 for g in per_kind):
        return MEMBER_BEYOND_SPAN
    if wider:
        return WIDER
    if any((cases_lost or {}).get(end) for end in LABEL_ENDS):
        return LOST_CASE
    passes = r01.get("passes") or {}
    early, late = passes.get(END_0715) is True, passes.get(END_0850) is True
    if not early and not late:
        return R01_FAILS_BOTH
    if late and not early:
        return R01_ONLY_0850
    if early and not late:
        return R01_ONLY_0715
    return R01_BOTH


# ---------------------------------------------------------------------------
# the run (one process, the two uploads one after the other)
# ---------------------------------------------------------------------------


def _masked_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}".strip().splitlines()
    return _DIGITS.sub("#", text[-1] if text else type(exc).__name__)


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """Both uploads; the raw value (HOLDS TIMESTAMPS; the work directory only).

    ``{tenant_sha256, channel_keys, injection, real, generated, errors}``: ``real`` is the value of
    ``episodes.run_upload(tenant, calibration=True, probe=noise_probe.make_probe(rule=False, labels=True))``,
    ``generated`` that of ``episodes.run_upload_frame(injected)``; None when the upload raised (its masked last
    line under ``errors``).
    """
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")

    # (a) cases and types, validated
    schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(tenant)
    raw: dict[str, Any] = {"tenant_sha256": schema.file_sha256(tenant),
                           "channel_keys": sorted(corpus.channel_columns(frame)),
                           "injection": None, REAL: None, GENERATED: None, "errors": {}}

    # (b) the real upload, with the labels
    try:
        raw[REAL] = episodes.run_upload(tenant, calibration=True,
                                        probe=noise_probe.make_probe(rule=False, labels=True))
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][REAL] = _masked_error(exc)

    # (c) the generated upload, after the real one, without a probe
    try:
        injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
        del frame
        raw["injection"] = dict(injection)
        raw[GENERATED] = episodes.run_upload_frame(injected)
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][GENERATED] = _masked_error(exc)
    return raw


# ---------------------------------------------------------------------------
# the report (counts only)
# ---------------------------------------------------------------------------


def _label_counts(labelled: Sequence[Mapping[str, Any]], did: str) -> dict[str, int]:
    return {w: sum(1 for r in labelled if r.get("detector_id") == did and r.get("label") == w) for w in LABEL_WORDS}


def build_report(cases_path: str | Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report of a :func:`measure` value; checked by :func:`check_counts_only`."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])
    by_id = {str(c["id"]): c for c in cases}

    uploads = {kind: raw.get(kind) for kind in KINDS}
    probe_real = uploads[REAL].get("probe") if uploads[REAL] is not None else None
    ran = all(uploads[k] is not None for k in KINDS) and probe_real is not None

    today: dict[str, list | None] = {}
    grouping: dict[str, dict[str, Any] | None] = {}
    for k in KINDS:
        if uploads[k] is None:
            today[k] = grouping[k] = None
            continue
        today[k] = list(uploads[k].get("episodes") or [])
        grouping[k] = group_episodes(today[k])
    views: dict[str, dict[str, list | None]] = {
        VIEW_TODAY: dict(today),
        VIEW_GROUPED: {k: (None if grouping[k] is None else grouping[k]["grouped"]) for k in KINDS},
    }
    group_counts = {k: (None if grouping[k] is None else _group_counts(today[k], grouping[k])) for k in KINDS}
    groups_of = {k: ([] if grouping[k] is None else grouping[k]["groups"]) for k in KINDS}

    end_cases = {end: cases_for(cases, end) for end in LABEL_ENDS}
    spans: dict[str, tuple[Any, Any]] = {}

    # the four scores, each kind on its own upload
    results: dict[str, dict[str, dict[str, Any] | None]] = {end: {v: None for v in VIEWS} for end in LABEL_ENDS}
    if ran:
        errors = run._case_errors(cases, set(raw.get("channel_keys") or []), raw.get("injection") or {})
        spans = {k: (uploads[k]["meta"]["file_start"], uploads[k]["meta"]["file_end"]) for k in KINDS}
        for end in LABEL_ENDS:
            for v in VIEWS:
                results[end][v] = score_view(end_cases[end], types, views[v], spans, errors)

    compared = {end: (leave_one_out.compare(results[end][VIEW_TODAY], results[end][VIEW_GROUPED])
                      if results[end][VIEW_TODAY] is not None else None) for end in LABEL_ENDS}
    label_compared = (leave_one_out.compare(results[END_0715][VIEW_TODAY], results[END_0850][VIEW_TODAY])
                      if results[END_0715][VIEW_TODAY] is not None else None)

    entries = {end: {v: ({c["id"]: c for c in results[end][v]["cases"]} if results[end][v] is not None else {})
                     for v in VIEWS} for end in LABEL_ENDS}

    def view_fields(end: str, cid: str) -> dict[str, Any]:
        rt, st, mt, bt = _case_view(entries[end][VIEW_TODAY].get(cid))
        rg, sg, mg, bg = _case_view(entries[end][VIEW_GROUPED].get(cid))
        return {"result_today": rt, "result_grouped": rg, "reason_today": st, "reason_grouped": sg,
                "matched_today": mt, "matched_grouped": mg, "by_source_today": bt, "by_source_grouped": bg}

    # every case, per label end
    end_by_id = {end: {str(c["id"]): c for c in end_cases[end]} for end in LABEL_ENDS}
    case_entries = []
    for case in cases:
        cid, kind = str(case["id"]), str(case["kind"])
        ends: dict[str, Any] = {}
        for end in LABEL_ENDS:
            fields = view_fields(end, cid)
            errored = score.ERROR in (fields["result_today"], fields["result_grouped"])
            fields["wider"] = (None if errored or fields["result_today"] is None or grouping.get(kind) is None
                               else wider_of(end_by_id[end][cid], groups_of[kind], types))
            ends[end] = fields
        case_entries.append({"id": cid, "kind": kind, "expected": str(case["expected"]["episodes"]),
                             "ends": ends})
    wider = sorted({c["id"] for c in case_entries
                    for end in LABEL_ENDS if (c["ends"][end]["wider"] or 0) > 0})

    # the target
    target = by_id.get(TARGET_ID)
    r01: dict[str, Any] = {"in_set": target is not None, "stored_end_matches": None, "anchors_matched": None,
                           "passes": {end: None for end in LABEL_ENDS}, "ends": {end: None for end in LABEL_ENDS}}
    target_groups: list[Mapping[str, Any]] | None = None
    if target is not None:
        r01["stored_end_matches"] = (stuck_probe._utc(target["expected"]["period"]["end"])
                                     == stuck_probe._utc(END_STORED))
        tkind = str(target["kind"])
        if grouping[REAL] is not None:
            target_groups = [g for g in groups_of[REAL] if score.matches(target, g["anchor"], types)]
            r01["anchors_matched"] = len(target_groups)
        for end in LABEL_ENDS:
            tcase = end_by_id[end][TARGET_ID]
            fields = view_fields(end, TARGET_ID)
            r01["passes"][end] = (None if fields["result_grouped"] is None
                                  else fields["result_grouped"] == score.PASS)
            gview = views[VIEW_GROUPED].get(tkind)
            fields.update({"groups_matched": None, "outside_group_by_source": None, "group_alone_result": None,
                           "group_alone_reason": None})
            if gview is not None:
                group_eps = [g["episode"] for g in groups_of[tkind]]
                ids = {id(e) for e in group_eps}
                matched_groups = [e for e in group_eps if score.matches(tcase, e, types)]
                fields["groups_matched"] = len(matched_groups)
                fields["outside_group_by_source"] = _source_counts(
                    [e for e in gview if id(e) not in ids and score.matches(tcase, e, types)])
                if len(matched_groups) == 1 and tkind in spans:
                    alone = score.score_case(tcase, matched_groups, types, file_start=spans[tkind][0],
                                             file_end=spans[tkind][1])
                    fields["group_alone_result"] = str(alone["result"])
                    fields["group_alone_reason"] = None if alone["reason"] is None else str(alone["reason"])
            r01["ends"][end] = fields

    # interplay of R01, R04 and G05
    present = [i for i in INTERPLAY_IDS if i in by_id]
    shared = []
    for end in LABEL_ENDS:
        for i, ida in enumerate(present):
            for idb in present[i + 1:]:
                ca, cb = end_by_id[end][ida], end_by_id[end][idb]
                if ca["kind"] != cb["kind"]:
                    continue
                kind = str(ca["kind"])

                def both(eps: Sequence[Mapping[str, Any]] | None) -> int | None:
                    if eps is None:
                        return None
                    return sum(1 for e in eps if score.matches(ca, e, types) and score.matches(cb, e, types))

                shared.append({"a": ida, "b": idb, "end": end, "today": both(views[VIEW_TODAY].get(kind)),
                               "grouped": both(views[VIEW_GROUPED].get(kind))})

    # labels of the real upload
    labels: dict[str, Any] | None = None
    if probe_real is not None:
        labelled = probe_real.get("labelled")
        labels = {"complete": probe_real.get("labels_complete") is True}
        if labelled is None:
            labels.update({did: None for did in LABELLED})
            labels.update({"absorbed": None, "absorbed_in_target": None})
        else:
            labels.update({did: _label_counts(labelled, did) for did in LABELLED})
            labels["absorbed"] = absorbed_of(labelled, groups_of[REAL]) if grouping[REAL] is not None else None
            labels["absorbed_in_target"] = (absorbed_of(labelled, target_groups)
                                            if target_groups is not None else None)

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "target": TARGET_ID,
        "label_ends": list(LABEL_ENDS),
        "scores": {end: {v: (None if results[end][v] is None
                             else {"passed": int(results[end][v]["total"]["passed"]),
                                   "cases": int(results[end][v]["total"]["cases"])})
                         for v in VIEWS} for end in LABEL_ENDS},
        "cases_gained": {end: (None if compared[end] is None else sorted(compared[end]["gained"]))
                         for end in LABEL_ENDS},
        "cases_lost": {end: (None if compared[end] is None else sorted(compared[end]["lost"]))
                       for end in LABEL_ENDS},
        "label_effect": (None if label_compared is None
                         else {"gained": sorted(label_compared["gained"]), "lost": sorted(label_compared["lost"])}),
        "groups": group_counts,
        "r01": r01,
        "cases": case_entries,
        "wider": wider,
        "interplay": {"ids": present, "shared": shared},
        "labels": labels,
    }
    report["verdict"] = verdict_of(ran=ran, r01=r01, labels=labels, groups=group_counts, wider=wider,
                                   cases_lost=report["cases_lost"])
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``score._check_value`` on the whole
    report, as ``humidity_stuck_probe.check_counts_only`` does)."""
    score._check_value(dict(report), "$")


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


def _ids(ids: Sequence[str] | None) -> str:
    if ids is None:
        return "None"
    return ",".join(ids) if ids else "-"


def _pairs(d: Mapping[str, Any] | None) -> str:
    if d is None:
        return "None"
    return ",".join(f"{k}:{v}" for k, v in d.items()) or "-"


def _score_text(s: Mapping[str, Any] | None) -> str:
    return "None" if s is None else f"{s['passed']}/{s['cases']}"


def _fields_text(fields: Mapping[str, Any]) -> str:
    return " ".join(f"{k}={_pairs(v) if isinstance(v, Mapping) else v}" for k, v in fields.items())


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict, then ``groups``, ``r01``, ``labels``, ``case`` and ``interplay`` lines."""
    scores = report["scores"]
    head = f"limit group probe: verdict={report['verdict']} rule={report['rule']} target={report['target']}"
    for end in LABEL_ENDS:
        for v in VIEWS:
            head += f" {end}_{v}={_score_text(scores[end][v])}"
    for end in LABEL_ENDS:
        head += (f" cases_gained_{end}={_ids(report['cases_gained'][end])}"
                 f" cases_lost_{end}={_ids(report['cases_lost'][end])}")
    effect = report["label_effect"]
    head += (f" label_effect=gained:{_ids(None if effect is None else effect['gained'])},"
             f"lost:{_ids(None if effect is None else effect['lost'])}")
    head += f" wider={_ids(report['wider'])}"
    for end in LABEL_ENDS:
        head += f" r01_passes_{end}={report['r01']['passes'][end]}"
    lines = [head]
    for kind in KINDS:
        g = report["groups"].get(kind)
        lines.append(f"groups {kind} " + ("None" if g is None else _fields_text(g)))
    r01 = report["r01"]
    for end in LABEL_ENDS:
        fields = r01["ends"][end]
        lines.append(f"r01 {end} in_set={r01['in_set']} stored_end_matches={r01['stored_end_matches']} "
                     f"anchors_matched={r01['anchors_matched']} passes={r01['passes'][end]} "
                     + ("None" if fields is None else _fields_text(fields)))
    labels = report["labels"]
    lines.append("labels " + ("None" if labels is None else _fields_text(labels)))
    for c in report["cases"]:
        for end in LABEL_ENDS:
            lines.append(f"case {c['id']} {end} kind={c['kind']} expected={c['expected']} "
                         + _fields_text(c["ends"][end]))
    for s in report["interplay"]["shared"]:
        lines.append(f"interplay {s['a']}+{s['b']} {s['end']} today={s['today']} grouped={s['grouped']}")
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the limit group probe report")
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
