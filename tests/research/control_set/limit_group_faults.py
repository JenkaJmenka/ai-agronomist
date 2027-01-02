"""Measure 1 of rule RG2 with the day window: per injected fault of the corpus, is its episode kept, taken into a
stay, hidden in an older group or lost. Counts only, before and after, per family, variant, channel and split
(ADR-101 section 11.23.4, D151; T-RGP-3; Mac run M27).

One process: one upload of the tenant frame as it is (the CLEAN upload) and one upload per selected family variant
of ``tests.research.injection`` (seed :data:`SEED`). ``before`` is the stored episodes of an upload; ``after`` is the
day-arm view of the probe: ``limit_group_rg2_probe.group_arm(episodes, types, ARM_DAY, stays=None, day=day)``.
Rule RG2 is NOT re-implemented here; the day window is ``limit_group_rg2_probe.day_window`` of
``src.models.site_detection.setpoint_check.WINDOW_HOURS`` (read once inside :func:`measure`), hidden is
``limit_group_rg2_probe.is_hidden``. No channel key, source name or number of hours or minutes is typed here; every
instant is compared through ``stuck_probe._utc``.

Definitions, fixed by the task (nothing of them is a parameter):

- identity of an episode: (tuple of its channels, start instant, end instant, table);
- clean set: the identities of the stored episodes of the clean upload;
- anchor of a group; absorbed rows of a group: its RG1 members plus its taken rows (an anchor is never absorbed);
- rows of a fault (an event the injection kept, samples above 0): the stored episodes of the variant's upload that
  list one of its channels, whose span overlaps ``metrics.hit_window(event)`` as closed spans, and whose identity
  is not in the clean set;
- the word of a fault, the first that applies, in the order of the checks: ``not_found_before`` (no row),
  ``kept`` (a row that is not absorbed), ``lost`` (every row absorbed, no anchor that absorbed one overlaps the hit
  window), ``hidden_in_older_group`` (every row absorbed and hidden by its anchor), ``absorbed_recent``.

The raw value (episodes and events with timestamps) goes only to ``<out-dir>/limit_group_faults_work/raw.json``
outside the repository; the report holds names, words, whole numbers and booleans only and passes
``limit_group_rg2_probe.check_counts_only`` before it is written.

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.limit_group_faults --out-dir <dir outside the repository> \
        [--all] [--only family:variant ...]

Import rule: importing this module imports nothing under ``src``. ``limit_group_rg2_probe``, ``limit_group_probe``,
``run``, ``schema`` and ``stuck_probe`` are imported at the top; ``episodes`` of this package, every module of
``tests.research.injection`` and every name from ``src`` are imported inside functions.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import limit_group_probe, limit_group_rg2_probe, run, schema, stuck_probe

MODULE = "tests.research.control_set.limit_group_faults"
REPORT_FILE = "control_set_limit_group_faults.json"
WORK_DIR_NAME = "limit_group_faults_work"
RAW_FILE = "raw.json"

RULE = "RG2"
ARM = limit_group_rg2_probe.ARM_DAY
SEED = 0

NOT_FOUND_BEFORE = "not_found_before"
KEPT = "kept"
ABSORBED_RECENT = "absorbed_recent"
HIDDEN_IN_OLDER_GROUP = "hidden_in_older_group"
LOST = "lost"
WORDS: tuple[str, ...] = (NOT_FOUND_BEFORE, KEPT, ABSORBED_RECENT, HIDDEN_IN_OLDER_GROUP, LOST)

NOT_RUN = "not_run"
NOT_COMPARABLE = "not_comparable"
ROW_LOST = "row_lost"
FAULT_LOST = "fault_lost"
FAULT_HIDDEN = "fault_hidden"
NONE_LOST_OR_HIDDEN = "none_lost_or_hidden"
VERDICTS: tuple[str, ...] = (NOT_RUN, NOT_COMPARABLE, ROW_LOST, FAULT_LOST, FAULT_HIDDEN, NONE_LOST_OR_HIDDEN)

SEL_ANCHOR_CHANNELS = "anchor_channels"
SEL_ALL = "all"
SEL_ONLY = "only"
SELECTIONS: tuple[str, ...] = (SEL_ANCHOR_CHANNELS, SEL_ALL, SEL_ONLY)

SPLIT_ALL = "all"
CLEAN_KEY = "clean"

REASON_NO_STAY = "no_stay_on_channel"
REASON_NOT_SELECTED = "not_selected"
REASON_CLEAN_NOT_RUN = "clean_not_run"
REASON_UPLOAD_FAILED = "upload_failed"

_utc = stuck_probe._utc
_one_channel = limit_group_probe._one_channel
_sources = limit_group_probe._sources


# ---------------------------------------------------------------------------
# the definitions (pure)
# ---------------------------------------------------------------------------


def identity(episode: Mapping[str, Any]) -> tuple[Any, ...]:
    """(tuple of the channels, start instant, end instant, table)."""
    channels = episode.get("channels")
    chans = tuple(str(c) for c in channels) if isinstance(channels, (list, tuple)) else ()
    return (chans, _utc(episode.get("start")), _utc(episode.get("end")), episode.get("table"))


def clean_set(episodes: Sequence[Mapping[str, Any]]) -> frozenset[tuple[Any, ...]]:
    """The identities of the stored episodes of the upload without faults."""
    return frozenset(identity(e) for e in episodes)


def hit_span(event: Any) -> tuple[dt.datetime, dt.datetime]:
    """``metrics.hit_window(event)`` as two UTC instants."""
    from tests.research.injection import metrics

    lo, hi = metrics.hit_window(event)
    return _utc(lo), _utc(hi)


def _overlaps_span(row: Mapping[str, Any], lo: dt.datetime, hi: dt.datetime) -> bool:
    """Closed spans: ``row.start <= hi and row.end >= lo``."""
    return _utc(row["start"]) <= hi and _utc(row["end"]) >= lo


def fault_rows(event: Any, episodes: Sequence[Mapping[str, Any]],
               clean: frozenset[tuple[Any, ...]] | set[tuple[Any, ...]]) -> list[Mapping[str, Any]]:
    """The rows of a fault: episodes that list one of its channels, overlap its hit window as closed spans and whose
    identity is not in the clean set (the same objects, in input order)."""
    channels = {str(c) for c in event.channels}
    lo, hi = hit_span(event)
    out = []
    for e in episodes:
        listed = e.get("channels")
        if not isinstance(listed, (list, tuple)) or not any(str(c) in channels for c in listed):
            continue
        if not _overlaps_span(e, lo, hi):
            continue
        if identity(e) in clean:
            continue
        out.append(e)
    return out


def absorbed_by(grouped: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    """``{id(row): anchor}`` for every absorbed row (RG1 member or taken row) of every group of ``grouped``."""
    out: dict[int, Mapping[str, Any]] = {}
    for g in grouped["groups"]:
        for row in [*g["members"], *(t["row"] for t in g["taken"])]:
            out[id(row)] = g["anchor"]
    return out


def word_of(event: Any, rows: Sequence[Mapping[str, Any]], absorbed: Mapping[int, Mapping[str, Any]],
            day: dt.timedelta) -> str:
    """The word of a fault, the first that applies (see the module docstring)."""
    if not rows:
        return NOT_FOUND_BEFORE
    if any(id(r) not in absorbed for r in rows):
        return KEPT
    lo, hi = hit_span(event)
    if not any(_overlaps_span(absorbed[id(r)], lo, hi) for r in rows):
        return LOST
    if all(limit_group_rg2_probe.is_hidden(r, absorbed[id(r)], day) for r in rows):
        return HIDDEN_IN_OLDER_GROUP
    return ABSORBED_RECENT


def group(episodes: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
          day: dt.timedelta | None) -> dict[str, Any]:
    """GROUPED: the probe's day arm on one upload's stored episodes (rule RG2 is the probe's)."""
    return limit_group_rg2_probe.group_arm(episodes, types, ARM, stays=None, day=day)


def anchor_channels(grouped: Mapping[str, Any]) -> list[str]:
    """The sorted one channels of the anchors of ``grouped``."""
    out = set()
    for g in grouped["groups"]:
        one = _one_channel(g["anchor"])
        if one is not None:
            out.add(one[0])
    return sorted(out)


def _splits() -> dict[str, tuple[int, ...]]:
    from tests.research.injection import detector_api

    return {str(k): tuple(v) for k, v in detector_api.SPLITS.items()}


def _split_names(splits: Mapping[str, Sequence[int]]) -> list[str]:
    return [*splits, SPLIT_ALL]


def _empty_split() -> dict[str, int]:
    return {"events": 0, **{w: 0 for w in WORDS}, "found_before": 0, "found_after": 0}


def slots_of(events: Sequence[Any]) -> list[int]:
    """The slot of each event: 1 or 2, its position among the events of its week, in the list's order."""
    seen: dict[int, int] = defaultdict(int)
    out = []
    for e in events:
        seen[int(e.week)] += 1
        out.append(seen[int(e.week)])
    return out


def variant_counts(events: Sequence[Any], samples: Sequence[int], episodes: Sequence[Mapping[str, Any]],
                   clean: frozenset[tuple[Any, ...]] | set[tuple[Any, ...]], types: Mapping[str, Any],
                   day: dt.timedelta, splits: Mapping[str, Sequence[int]] | None = None) -> dict[str, Any]:
    """The counts of one variant's upload (see the module docstring); no timestamp and no float."""
    splits = _splits() if splits is None else splits
    eps = list(episodes)
    grouped = group(eps, types, day)
    absorbed = absorbed_by(grouped)
    slots = slots_of(events)
    by_split = {s: _empty_split() for s in _split_names(splits)}
    lost_events: list[dict[str, int]] = []
    hidden_events: list[dict[str, int]] = []
    absorbed_rows: dict[int, Mapping[str, Any]] = {}
    outside = 0
    for event, n, slot in zip(events, samples, slots):
        if not int(n) > 0:
            outside += 1
            continue
        rows = fault_rows(event, eps, clean)
        word = word_of(event, rows, absorbed, day)
        for r in rows:
            if id(r) in absorbed:
                absorbed_rows[id(r)] = r
        week = int(event.week)
        names = [s for s, weeks in splits.items() if week in {int(w) for w in weeks}] + [SPLIT_ALL]
        for s in names:
            by_split[s]["events"] += 1
            by_split[s][word] += 1
        if word == LOST:
            lost_events.append({"week": week, "slot": int(slot)})
        elif word == HIDDEN_IN_OLDER_GROUP:
            hidden_events.append({"week": week, "slot": int(slot)})
    for c in by_split.values():
        c["found_before"] = c["events"] - c[NOT_FOUND_BEFORE]
        c["found_after"] = c["found_before"] - c[LOST]
    by_source: dict[str, int] = defaultdict(int)
    for r in absorbed_rows.values():
        by_source["+".join(sorted(_sources(r)))] += 1
    anchors = [g["anchor"] for g in grouped["groups"]]
    return {
        "events_scheduled": len(events),
        "events_outside_frame": outside,
        "splits": by_split,
        "anchors": len(anchors),
        "anchors_not_in_clean": sum(1 for a in anchors if identity(a) not in clean),
        "taken": int(grouped["taken"]),
        "taken_by_position": {k: int(v) for k, v in grouped["taken_by_position"].items()},
        "absorbed_by_source": dict(sorted(by_source.items())),
        "lost": int(grouped["lost"]),
        "off_channel_changed": int(grouped["off_channel_changed"]),
        "lost_events": lost_events,
        "hidden_events": hidden_events,
    }


def clean_counts(episodes: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
                 day: dt.timedelta | None) -> dict[str, Any]:
    grouped = group(list(episodes), types, day)
    return {"episodes": len(episodes), "anchors": len(grouped["groups"]),
            "anchor_channels": anchor_channels(grouped), "lost": int(grouped["lost"]),
            "off_channel_changed": int(grouped["off_channel_changed"])}


def verdict_of(*, clean: Mapping[str, Any] | None, variants: Mapping[str, Mapping[str, Mapping[str, Any]]],
               errors: Mapping[str, Any], day_ok: bool, selection: str) -> str:
    """The first word that applies, in the order of :data:`VERDICTS`."""
    if clean is None or errors:
        return NOT_RUN
    if day_ok is not True or (clean.get("anchors") == 0 and selection == SEL_ANCHOR_CHANNELS):
        return NOT_COMPARABLE
    ran = [v for fam in variants.values() for v in fam.values() if v.get("ran")]
    if any(c.get("lost") != 0 or c.get("off_channel_changed") != 0 for c in [clean, *ran]):
        return ROW_LOST
    if any(v["splits"][SPLIT_ALL][LOST] > 0 for v in ran):
        return FAULT_LOST
    if any(v["splits"][SPLIT_ALL][HIDDEN_IN_OLDER_GROUP] > 0 for v in ran):
        return FAULT_HIDDEN
    return NONE_LOST_OR_HIDDEN


# ---------------------------------------------------------------------------
# selection
# ---------------------------------------------------------------------------


def all_variants() -> list[tuple[str, str]]:
    from tests.research.injection import faults

    return [(f, v) for f in faults.FAMILIES for v in faults.FAMILIES[f]]


def channel_of(family: str, variant: str) -> str:
    from tests.research.injection import faults

    return str(faults.fault_spec(family, variant).channel)


def parse_only(items: Sequence[str] | None) -> list[tuple[str, str]]:
    """``family:variant`` items as pairs, in order, without repeats; ``ValueError`` on a bad or unknown one."""
    known = set(all_variants())
    out: list[tuple[str, str]] = []
    for item in items or []:
        family, sep, variant = str(item).partition(":")
        if not sep or (family, variant) not in known:
            raise ValueError(f"--only {item!r} names no family:variant of the corpus")
        if (family, variant) not in out:
            out.append((family, variant))
    return out


def select(clean_channels: Sequence[str] | None, *, only: Sequence[tuple[str, str]] | None,
           run_all: bool) -> tuple[str, dict[tuple[str, str], str | None]]:
    """The selection word and ``{(family, variant): None when it runs, else the reason}`` over every variant."""
    pairs = all_variants()
    if only:
        chosen = set(only)
        return SEL_ONLY, {p: (None if p in chosen else REASON_NOT_SELECTED) for p in pairs}
    if run_all:
        return SEL_ALL, {p: None for p in pairs}
    channels = set(clean_channels or [])
    return SEL_ANCHOR_CHANNELS, {p: (None if channel_of(*p) in channels else REASON_NO_STAY) for p in pairs}


def variant_key(family: str, variant: str) -> str:
    return f"{family}:{variant}"


# ---------------------------------------------------------------------------
# the run (one process)
# ---------------------------------------------------------------------------


def measure(tenant_csv: str | Path, *, only: Sequence[tuple[str, str]] | None = None,
            run_all: bool = False) -> dict[str, Any]:
    """The clean upload and one upload per selected variant; the raw value (HOLDS TIMESTAMPS; work dir only).

    ``{tenant_sha256, day_window_hours, selection, clean, variants: {family: {variant: {channel, reason, events,
    samples, upload}}}, errors}``; ``clean`` and ``upload`` are values of ``episodes.run_upload_frame``, None when
    not run or when the upload raised (its masked last line under ``errors``).
    """
    from src.models.site_detection import setpoint_check
    from tests.research.control_set import episodes
    from tests.research.injection import corpus, faults

    tenant = Path(tenant_csv)
    hours = setpoint_check.WINDOW_HOURS
    day = limit_group_rg2_probe.day_window(hours)
    types = schema.load_types(schema.TYPES_PATH)
    raw: dict[str, Any] = {"tenant_sha256": schema.file_sha256(tenant), "day_window_hours": hours,
                           "selection": None, CLEAN_KEY: None, "variants": {}, "errors": {}}

    frame = corpus.read_raw_csv(tenant)
    try:
        raw[CLEAN_KEY] = episodes.run_upload_frame(frame)
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][CLEAN_KEY] = limit_group_probe._masked_error(exc)

    clean_channels = None
    if raw[CLEAN_KEY] is not None:
        clean_channels = anchor_channels(group(list(raw[CLEAN_KEY].get("episodes") or []), types, day))
    selection, plan = select(clean_channels, only=only, run_all=run_all)
    raw["selection"] = selection

    for (family, variant), reason in plan.items():
        if reason is None and raw[CLEAN_KEY] is None:
            reason = REASON_CLEAN_NOT_RUN
        entry: dict[str, Any] = {"channel": channel_of(family, variant), "reason": reason, "events": None,
                                 "samples": None, "upload": None}
        raw["variants"].setdefault(family, {})[variant] = entry
        if reason is not None:
            continue
        try:
            events = faults.schedule_events(family, variant)
            injected, injection = faults.inject(frame, events, seed=SEED)
            entry["events"] = list(events)
            entry["samples"] = [int(r.samples) for r in injection.events]
            entry["upload"] = episodes.run_upload_frame(injected)
        except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
            entry["reason"] = REASON_UPLOAD_FAILED
            entry["upload"] = None
            raw["errors"][variant_key(family, variant)] = limit_group_probe._masked_error(exc)
    return raw


# ---------------------------------------------------------------------------
# the report (counts only)
# ---------------------------------------------------------------------------

_SUMMED = ("events_scheduled", "events_outside_frame", "anchors", "anchors_not_in_clean", "taken", "lost",
           "off_channel_changed")


def _add(total: dict[str, Any], v: Mapping[str, Any]) -> None:
    total["variants_run"] += 1
    for k in _SUMMED:
        total[k] += int(v[k])
    for k, n in v["splits"][SPLIT_ALL].items():
        total["all"][k] += int(n)
    for k, n in v["taken_by_position"].items():
        total["taken_by_position"][k] = total["taken_by_position"].get(k, 0) + int(n)
    for k, n in v["absorbed_by_source"].items():
        total["absorbed_by_source"][k] = total["absorbed_by_source"].get(k, 0) + int(n)


def _empty_total() -> dict[str, Any]:
    return {"variants_run": 0, "variants_not_run": 0, **{k: 0 for k in _SUMMED}, "all": _empty_split(),
            "taken_by_position": {}, "absorbed_by_source": {}}


def totals(variants: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(by_family, by_channel)``: the counts of the variants summed, split ``all``."""
    by_family: dict[str, Any] = {}
    by_channel: dict[str, Any] = {}
    for family, vs in variants.items():
        for v in vs.values():
            for table, key in ((by_family, family), (by_channel, v["channel"])):
                t = table.setdefault(key, _empty_total())
                if v.get("ran"):
                    _add(t, v)
                else:
                    t["variants_not_run"] += 1
    for table in (by_family, by_channel):
        for t in table.values():
            t["taken_by_position"] = dict(sorted(t["taken_by_position"].items()))
            t["absorbed_by_source"] = dict(sorted(t["absorbed_by_source"].items()))
    return dict(sorted(by_family.items())), dict(sorted(by_channel.items()))


def build_report(raw: Mapping[str, Any], types: Mapping[str, Any],
                 splits: Mapping[str, Sequence[int]] | None = None) -> dict[str, Any]:
    """The counts-only report of a :func:`measure` value; checked by ``check_counts_only``."""
    splits = _splits() if splits is None else splits
    day = limit_group_rg2_probe.day_window(raw.get("day_window_hours"))
    errors = dict(raw.get("errors") or {})
    clean_upload = raw.get(CLEAN_KEY)
    clean_eps = None if clean_upload is None else list(clean_upload.get("episodes") or [])
    clean = None if clean_eps is None else clean_counts(clean_eps, types, day)
    cset = None if clean_eps is None else clean_set(clean_eps)

    variants: dict[str, dict[str, Any]] = {}
    for family, vs in (raw.get("variants") or {}).items():
        for variant, entry in vs.items():
            out: dict[str, Any] = {"channel": str(entry["channel"]), "ran": False, "reason": entry.get("reason")}
            upload = entry.get("upload")
            if upload is not None and cset is not None and day is not None and entry.get("reason") is None:
                out = {"channel": out["channel"], "ran": True, "reason": None,
                       **variant_counts(list(entry["events"]), list(entry["samples"]),
                                        list(upload.get("episodes") or []), cset, types, day, splits)}
            variants.setdefault(str(family), {})[str(variant)] = out
    by_family, by_channel = totals(variants)
    selection = raw.get("selection")
    report: dict[str, Any] = {
        "rule": RULE,
        "arm": ARM,
        "selection": selection,
        "seed": SEED,
        "commit": run._git("rev-parse", "HEAD"),
        "tenant_sha256": raw.get("tenant_sha256"),
        "day_minutes": limit_group_rg2_probe._whole_minutes(day),
        "verdict": verdict_of(clean=clean, variants=variants, errors=errors, day_ok=day is not None,
                              selection=selection),
        "clean": clean,
        "variants": variants,
        "by_family": by_family,
        "by_channel": by_channel,
        "errors": sorted(errors),
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """``limit_group_rg2_probe.check_counts_only``: ``ValueError`` on a float or a timestamp text."""
    limit_group_rg2_probe.check_counts_only(report)


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


def _flat(value: Any) -> str:
    return limit_group_rg2_probe._flat(value)


def _run_counts(report: Mapping[str, Any]) -> tuple[int, int]:
    vs = [v for fam in report["variants"].values() for v in fam.values()]
    ran = sum(1 for v in vs if v.get("ran"))
    return ran, len(vs) - ran


def render_text(report: Mapping[str, Any]) -> list[str]:
    ran, not_ran = _run_counts(report)
    head = (f"limit group faults: verdict={report['verdict']} rule={report['rule']} arm={report['arm']} "
            f"selection={report['selection']} variants_run={ran} variants_not_run={not_ran}")
    if report["selection"] == SEL_ONLY:
        head += " narrowed_with_only=True (this run cannot clear the merge gate)"
    lines = [head]
    c = report["clean"]
    lines.append("clean None" if c is None else "clean " + " ".join(f"{k}={_flat(v)}" for k, v in c.items())
                 + f" day_minutes={report['day_minutes']}")
    for family, vs in report["variants"].items():
        for variant, v in vs.items():
            line = f"variant {family}:{variant} channel={v['channel']} ran={v['ran']}"
            if v["ran"]:
                a = v["splits"][SPLIT_ALL]
                line += (f" events={a['events']} found_before={a['found_before']} found_after={a['found_after']} "
                         + " ".join(f"{w}={a[w]}" for w in WORDS)
                         + f" anchors={v['anchors']} anchors_not_in_clean={v['anchors_not_in_clean']}"
                         f" taken={v['taken']} lost_rows={v['lost']}"
                         f" off_channel_changed={v['off_channel_changed']}")
            else:
                line += f" reason={v['reason']}"
            lines.append(line)
    for word, table in (("family", report["by_family"]), ("channel", report["by_channel"])):
        for key, t in table.items():
            a = t["all"]
            lines.append(f"{word} {key} variants_run={t['variants_run']} variants_not_run={t['variants_not_run']} "
                         f"events={a['events']} found_before={a['found_before']} found_after={a['found_after']} "
                         + " ".join(f"{w}={a[w]}" for w in WORDS))
    for family, vs in report["variants"].items():
        for variant, v in vs.items():
            if v["ran"] and (v["lost_events"] or v["hidden_events"]):
                def slots(items: Sequence[Mapping[str, int]]) -> str:
                    return ",".join(f"w{e['week']}s{e['slot']}" for e in items) or "-"
                lines.append(f"events {family}:{variant} lost={slots(v['lost_events'])} "
                             f"hidden={slots(v['hidden_events'])}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def _raw_default(value: Any) -> Any:
    to_dict = getattr(value, "to_dict", None)
    return to_dict() if callable(to_dict) else str(value)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", type=Path, required=True, help="directory outside the repository")
    parser.add_argument("--all", dest="run_all", action="store_true", help="run every variant")
    parser.add_argument("--only", action="append", default=None, metavar="family:variant",
                        help="run only this variant (repeatable; such a run cannot clear the merge gate)")
    args = parser.parse_args(argv)

    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the limit group faults report")
        work = run.refuse_inside_repository(out_dir / WORK_DIR_NAME, "the raw file")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED
    if args.only and args.run_all:
        print("blocked: --only and --all exclude each other")
        return run.EXIT_BLOCKED
    try:
        only = parse_only(args.only)
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    raw = measure(tenant, only=only or None, run_all=args.run_all)
    (work / RAW_FILE).write_text(json.dumps(raw, indent=1, ensure_ascii=False, default=_raw_default) + "\n",
                                 encoding="utf-8")
    report = build_report(raw, schema.load_types(schema.TYPES_PATH))
    check_counts_only(report)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    for key, why in sorted((raw.get("errors") or {}).items()):
        print(f"error {key}: {why}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
