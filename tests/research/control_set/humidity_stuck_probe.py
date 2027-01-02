"""Probe of rule HL1: the ``stuck_tolerant`` rows of the relative-humidity channel left out, counts only
(ADR-101 section 11.16; T-HL-1).

One process, two uploads (real, generated), no switch, no child. Each upload runs with ``calibration=True`` and
a probe callable (:func:`make_probe`) read in the upload's own scratch session. Two arms are scored on the SAME
cases, as ``run.run_arm`` scores in its steps (e) and (f) (``run._case_errors``, ``score.score_cases`` per upload
kind, ``run._merge``):

- ``today``: the stored episodes of each upload untouched;
- ``without_humidity``: the same list without the episodes rule HL1 leaves out.

Rule HL1, as fixed by ADR-101 section 11.16.3 (nothing of it is a parameter: no function argument, command-line
option or environment variable varies it, and no channel key is typed in this module):

- scope of an upload: the sorted channel keys of the bindings of ``load_channel_bindings`` whose ``quantity`` is
  :data:`QUANTITY` (the role and the status are not read) (:func:`scope_of`);
- left-out episode: a normalised episode whose ``table`` is ``site_detector_episodes``, whose ``sources`` are
  exactly ``[DETECTOR_ID]`` and whose ``channels`` are a list of exactly one key of the scope; every other episode
  stays as it is (:func:`is_left_out`, :func:`split_episodes`);
- labels (real upload only): the rows of ``noise_probe.make_probe(rule=False, labels=True)`` (ADR-047 D4, no label
  rule redefined here); a labelled row is in scope when its detector_id is :data:`DETECTOR_ID` and its channels are
  exactly one key of the scope (:func:`in_scope_rows`); TRUE LOST = the in-scope rows labelled ``true``, covered or
  not;
- the same row: a left-out episode and a labelled row with the same single channel and the same start instant
  (compared through ``stuck_probe._utc``, never as text);
- cover of a lost true row (reported only): the sorted sources of the episodes of arm ``without_humidity`` of the
  real upload that share its channel and overlap it (closed spans) (:func:`cover_of`);
- budget both ways, per upload: over the stored ``site_detectors`` rows of :data:`DETECTOR_ID` whose budget holds a
  non-empty ``week_counts``, the counts summed per week key and ``meets_budget(budget_stats(sums))`` (the arithmetic
  of the runner), once over every row (``all``) and once without the rows whose channels are exactly one key of the
  scope (``without``); ``moves`` when both exist and differ (:func:`kind_budget`).

The verdict is one word, the first that applies: ``not_run``, ``no_binding``, ``not_comparable``, ``not_shadow``,
``lost_case``, ``true_lost``, ``no_gain``, ``budget_moves``, ``go``.

The raw value (episodes with timestamps, week keys, labelled rows) is written only to
``<out-dir>/humidity_stuck_probe_work/raw.json`` outside the repository; only the counts-only report is written
and printed (ids, channel keys, quantity, kind and source names, counts, integer week numbers, booleans, state,
reason, result and verdict words; checked by :func:`check_counts_only` before it is written).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.humidity_stuck_probe --out-dir <dir outside the repository> \
        [--cases <path>]

Import rule: importing this module imports nothing under ``src``. ``noise_probe``, ``run``, ``schema``,
``score``, ``leave_one_out`` and ``stuck_probe`` are imported at the top (they import nothing under ``src``).
Product imports are inside functions and limited to ``src.api.services.site_detection_runner``
(``load_channel_bindings``), ``src.models.site_detection.budget`` (``budget_stats``, ``meets_budget``) and
``src.db.models`` (``SiteDetector``); plus ``episodes`` and ``generated`` of this package and
``tests.research.injection.corpus`` (which import the product), all imported inside functions too.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import leave_one_out, noise_probe, run, schema, score, stuck_probe

MODULE = "tests.research.control_set.humidity_stuck_probe"
REPORT_FILE = "control_set_humidity_stuck_probe.json"
WORK_DIR_NAME = "humidity_stuck_probe_work"
RAW_FILE = "raw.json"

RULE = "HL1"
QUANTITY = "relative_humidity"
DETECTOR_ID = "stuck_tolerant"
LABELLED: tuple[str, ...] = ("stuck_tolerant", "pair_air_canopy")
LABEL_WORDS: tuple[str, ...] = ("true", "false", "unclear")
TRUE = LABEL_WORDS[0]

# The value of episodes.TABLE_SITE, spelled out so that importing this module imports nothing under src
# (episodes imports the product); a test pins the equality.
TABLE_SITE = "site_detector_episodes"

ARM_TODAY = "today"
ARM_WITHOUT = "without_humidity"
ARMS: tuple[str, ...] = (ARM_TODAY, ARM_WITHOUT)
INTERPLAY_IDS: tuple[str, ...] = ("R01", "R04", "G05")
MODES: tuple[str, ...] = ("alert", "shadow")
OTHER = "other"

NOT_RUN = "not_run"
NO_BINDING = "no_binding"
NOT_COMPARABLE = "not_comparable"
NOT_SHADOW = "not_shadow"
LOST_CASE = "lost_case"
TRUE_LOST = "true_lost"
NO_GAIN = "no_gain"
BUDGET_MOVES = "budget_moves"
GO = "go"
VERDICTS: tuple[str, ...] = (NOT_RUN, NO_BINDING, NOT_COMPARABLE, NOT_SHADOW, LOST_CASE, TRUE_LOST, NO_GAIN,
                             BUDGET_MOVES, GO)

REAL, GENERATED = run.REAL, run.GENERATED
KINDS: tuple[str, ...] = (REAL, GENERATED)
_DIGITS = re.compile(r"\d+")

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# rule HL1 (pure)
# ---------------------------------------------------------------------------


def _one_in_scope(channels: Any, scope: Sequence[str]) -> bool:
    """``channels`` is a list of exactly one key, and that key is in ``scope``."""
    return isinstance(channels, (list, tuple)) and len(channels) == 1 and str(channels[0]) in set(scope)


def scope_of(bindings: Sequence[Mapping[str, Any]]) -> list[str]:
    """The sorted channel keys of the bindings (``{channel, role, quantity, status}``) whose quantity is
    :data:`QUANTITY`. The role and the status are not read; no channel key is compared."""
    return sorted({str(b["channel"]) for b in bindings if b.get("quantity") == QUANTITY})


def is_left_out(episode: Mapping[str, Any], scope: Sequence[str]) -> bool:
    """A site-table episode whose sources are exactly ``[DETECTOR_ID]`` on exactly one channel of ``scope``."""
    sources = episode.get("sources")
    return (episode.get("table") == TABLE_SITE
            and isinstance(sources, (list, tuple)) and list(sources) == [DETECTOR_ID]
            and _one_in_scope(episode.get("channels"), scope))


def split_episodes(episodes: Sequence[Mapping[str, Any]],
                   scope: Sequence[str]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """``(kept, left_out)`` in the input order; the input list and its episodes are not changed."""
    kept: list[Mapping[str, Any]] = []
    left: list[Mapping[str, Any]] = []
    for e in episodes:
        (left if is_left_out(e, scope) else kept).append(e)
    return kept, left


def in_scope_rows(labelled: Sequence[Mapping[str, Any]], scope: Sequence[str]) -> list[Mapping[str, Any]]:
    """The labelled rows of :data:`DETECTOR_ID` whose channels are exactly one key of ``scope``."""
    return [r for r in labelled if r.get("detector_id") == DETECTOR_ID and _one_in_scope(r.get("channels"), scope)]


def _overlaps(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Closed spans: ``a.start <= b.end`` and ``a.end >= b.start``."""
    return stuck_probe._utc(a["start"]) <= stuck_probe._utc(b["end"]) \
        and stuck_probe._utc(a["end"]) >= stuck_probe._utc(b["start"])


def cover_of(row: Mapping[str, Any], arm_episodes: Sequence[Mapping[str, Any]]) -> list[str]:
    """The sorted sources of the episodes that share the row's channel and overlap it; empty = uncovered."""
    channels = set(str(c) for c in row.get("channels") or [])
    found = {str(s) for e in arm_episodes
             if channels & {str(c) for c in e.get("channels") or []} and _overlaps(e, row)
             for s in e.get("sources") or []}
    return sorted(found)


def kind_budget(detector_rows: Sequence[Mapping[str, Any]], scope: Sequence[str]) -> dict[str, Any]:
    """The kind's budget decision both ways: ``{all, without, moves}``.

    Over the rows whose ``week_counts`` is a non-empty mapping: the counts summed per week key and
    ``meets_budget(budget_stats(sums))`` (the arithmetic of the runner). ``all`` over every such row, ``without``
    over those whose channels are NOT exactly one key of ``scope``; None when no row is left to sum.
    """
    from src.models.site_detection.budget import budget_stats, meets_budget

    counted = [r for r in detector_rows if isinstance(r.get("week_counts"), Mapping) and r["week_counts"]]

    def decide(rows: Sequence[Mapping[str, Any]]) -> bool | None:
        if not rows:
            return None
        total: dict[str, int] = defaultdict(int)
        for r in rows:
            for week, count in r["week_counts"].items():
                total[str(week)] += int(count)
        return bool(meets_budget(budget_stats(list(total.values()))))

    every = decide(counted)
    without = decide([r for r in counted if not _one_in_scope(r.get("channels"), scope)])
    return {"all": every, "without": without,
            "moves": every is not None and without is not None and every != without}


def same_row(episode: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """The same single channel and the same start instant (through ``stuck_probe._utc``, not as text)."""
    ec, rc = episode.get("channels"), row.get("channels")
    if not (isinstance(ec, (list, tuple)) and isinstance(rc, (list, tuple)) and len(ec) == 1 and len(rc) == 1):
        return False
    if str(ec[0]) != str(rc[0]) or episode.get("start") is None or row.get("start") is None:
        return False
    return stuck_probe._utc(episode["start"]) == stuck_probe._utc(row["start"])


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def _week_counts(budget: Any) -> dict[str, int]:
    counts = budget.get("week_counts") if isinstance(budget, Mapping) else None
    if not isinstance(counts, Mapping):
        return {}
    return {str(k): int(v) for k, v in copy.deepcopy(dict(counts)).items()}


def make_probe(*, labels: bool) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``.

    ``raw = {bindings: [{channel, role, quantity, status}], detector_rows: [{binding_key, channels, state,
    week_counts}], labelled, labels_complete}``; with ``labels`` the last two are those of
    ``noise_probe.make_probe(rule=False, labels=True)`` awaited with the same ``(db, meta)``, else None.
    """
    want_labels = bool(labels)

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        from sqlalchemy import select

        from src.api.services.site_detection_runner import load_channel_bindings
        from src.db.models import SiteDetector
        from tests.research.control_set import episodes

        tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
        bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
        rows = (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == DETECTOR_ID,
        ))).scalars().all()
        out: dict[str, Any] = {
            "bindings": [{"channel": str(b.channel_key), "role": str(b.role), "quantity": str(b.quantity),
                          "status": str(b.status)} for b in bindings],
            "detector_rows": [{"binding_key": str(r.binding_key), "channels": [str(c) for c in (r.channels or [])],
                               "state": None if r.state is None else str(r.state),
                               "week_counts": _week_counts(r.budget)}
                              for r in sorted(rows, key=lambda r: str(r.binding_key))],
            "labelled": None,
            "labels_complete": None,
        }
        if want_labels:
            labelled = await noise_probe.make_probe(rule=False, labels=True)(db, meta)
            out["labelled"] = labelled.get("labelled")
            out["labels_complete"] = labelled.get("labels_complete")
        return out

    return probe


# ---------------------------------------------------------------------------
# the run (one process, the two uploads one after the other)
# ---------------------------------------------------------------------------


def _masked_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}".strip().splitlines()
    return _DIGITS.sub("#", text[-1] if text else type(exc).__name__)


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """Both uploads with the probe; the raw value (HOLDS TIMESTAMPS AND WEEK KEYS; the work directory only).

    ``{tenant_sha256, channel_keys, injection, real, generated, errors}``: ``real`` and ``generated`` are the
    values of ``episodes.run_upload`` / ``run_upload_frame`` (``episodes``, ``meta``, ``probe``), None when the
    upload raised (its masked last line under ``errors``).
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
        raw[REAL] = episodes.run_upload(tenant, calibration=True, probe=make_probe(labels=True))
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][REAL] = _masked_error(exc)

    # (c) the generated upload, after the real one
    try:
        injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
        del frame
        raw["injection"] = dict(injection)
        raw[GENERATED] = episodes.run_upload_frame(injected, calibration=True, probe=make_probe(labels=False))
    except Exception as exc:  # noqa: BLE001 - reported as not_run, never hidden
        raw["errors"][GENERATED] = _masked_error(exc)
    return raw


# ---------------------------------------------------------------------------
# the report (counts only)
# ---------------------------------------------------------------------------


def _by_mode(eps: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    out = {m: 0 for m in MODES}
    out[OTHER] = 0
    for e in eps:
        mode = e.get("mode")
        out[mode if mode in MODES else OTHER] += 1
    return out


def dropped_of(left_out: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """``{rows, by_mode: {alert, shadow, other}, by_channel: {key: count}}`` of the left-out episodes."""
    by_channel: dict[str, int] = defaultdict(int)
    for e in left_out:
        for c in e.get("channels") or []:
            by_channel[str(c)] += 1
    return {"rows": len(left_out), "by_mode": _by_mode(left_out), "by_channel": dict(sorted(by_channel.items()))}


def binding_entries(upload: Mapping[str, Any], scope: Sequence[str],
                    inventory: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One entry per calibration view of :data:`DETECTOR_ID` of the upload, sorted by channels."""
    quantity_of: dict[str, str] = {}
    for b in inventory:
        quantity_of.setdefault(str(b["channel"]), b.get("quantity"))
    views = [v for v in (upload.get("meta") or {}).get("calibration") or [] if v.get("detector_id") == DETECTOR_ID]
    views.sort(key=lambda v: [str(c) for c in v.get("channels") or []])
    eps = list(upload.get("episodes") or [])
    out = []
    for v in views:
        chans = [str(c) for c in v.get("channels") or []]
        first = chans[0] if chans else None
        rows = [e for e in eps if e.get("table") == TABLE_SITE and list(e.get("sources") or []) == [DETECTOR_ID]
                and [str(c) for c in e.get("channels") or []] == chans]
        out.append({
            "channel": first,
            "quantity": None if first is None else quantity_of.get(first),
            "in_scope": _one_in_scope(chans, scope),
            "state": None if v.get("state") is None else str(v["state"]),
            "reason": None if v.get("reason") is None else _DIGITS.sub("#", str(v["reason"])),
            "weeks": [int(w) for w in v.get("weeks") or []],
            "rows": len(rows),
            "rows_by_mode": _by_mode(rows),
        })
    return out


def label_counts(labelled: Sequence[Mapping[str, Any]] | None, complete: Any, scope: Sequence[str],
                 inventory: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The labels of the real upload: per kind of :data:`LABELLED` the three words, the stuck_tolerant rows per
    channel (with quantity and scope) and the number of in-scope rows."""
    if labelled is None:
        return None
    quantity_of: dict[str, str] = {}
    for b in inventory:
        quantity_of.setdefault(str(b["channel"]), b.get("quantity"))
    out: dict[str, Any] = {"complete": complete is True}
    for did in LABELLED:
        out[did] = {w: sum(1 for r in labelled if r.get("detector_id") == did and r.get("label") == w)
                    for w in LABEL_WORDS}
    per: dict[str, dict[str, int]] = {}
    for r in labelled:
        if r.get("detector_id") != DETECTOR_ID:
            continue
        for c in r.get("channels") or []:
            slot = per.setdefault(str(c), {w: 0 for w in LABEL_WORDS})
            if r.get("label") in LABEL_WORDS:
                slot[r["label"]] += 1
    out["stuck_by_channel"] = [{"channel": c, "quantity": quantity_of.get(c), "in_scope": c in set(scope),
                                **per[c]} for c in sorted(per)]
    out["in_scope_rows"] = len(in_scope_rows(labelled, scope))
    return out


def lost_true(labelled: Sequence[Mapping[str, Any]], scope: Sequence[str],
              arm_episodes: Sequence[Mapping[str, Any]]) -> tuple[int, dict[str, Any]]:
    """``(true_lost, {uncovered, by_source})``: every in-scope row labelled true is lost, covered or not."""
    lost = [r for r in in_scope_rows(labelled, scope) if r.get("label") == TRUE]
    uncovered = 0
    by_source: dict[str, int] = defaultdict(int)
    for r in lost:
        cover = cover_of(r, arm_episodes)
        if not cover:
            uncovered += 1
        for s in cover:
            by_source[s] += 1
    return len(lost), {"uncovered": uncovered, "by_source": dict(sorted(by_source.items()))}


def _stuck_by_channel(case: Mapping[str, Any], eps: Sequence[Mapping[str, Any]],
                      types: Mapping[str, Any]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for e in eps:
        if DETECTOR_ID in (e.get("sources") or []) and score.matches(case, e, types):
            for c in e.get("channels") or []:
                out[str(c)] += 1
    return dict(sorted(out.items()))


def score_arm(cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any],
              eps: Mapping[str, Sequence[Mapping[str, Any]]], spans: Mapping[str, tuple[Any, Any]],
              errors: Mapping[str, str]) -> dict[str, Any]:
    """One section 4.4 body: real cases on the real episodes, generated cases on the generated ones
    (``score.score_cases`` per kind with its own file span, then ``run._merge``)."""
    parts = [score.score_cases([c for c in cases if c["kind"] == kind], eps[kind], types,
                               file_start=spans[kind][0], file_end=spans[kind][1], errors=errors)
             for kind in KINDS]
    return run._merge([c["id"] for c in cases], parts)


def verdict_of(*, ran: bool, bindings_real: Sequence[Mapping[str, Any]] | None,
               labels: Mapping[str, Any] | None, dropped: Mapping[str, Any] | None,
               cases_lost: Sequence[str] | None, true_lost: int | None, cases_gained: Sequence[str] | None,
               budget: Mapping[str, Any] | None) -> str:
    """The first that applies, in the order of :data:`VERDICTS`."""
    if not ran:
        return NOT_RUN
    if not any(b.get("in_scope") is True for b in bindings_real or []):
        return NO_BINDING
    dropped = dropped or {}
    real_rows = (dropped.get(REAL) or {}).get("rows")
    if (labels or {}).get("complete") is not True or (labels or {}).get("in_scope_rows") != real_rows:
        return NOT_COMPARABLE
    for kind in KINDS:
        modes = (dropped.get(kind) or {}).get("by_mode") or {}
        if int(modes.get("alert") or 0) + int(modes.get(OTHER) or 0) > 0:
            return NOT_SHADOW
    if cases_lost:
        return LOST_CASE
    if true_lost is not None and true_lost > 0:
        return TRUE_LOST
    if not cases_gained:
        return NO_GAIN
    if any(((budget or {}).get(kind) or {}).get("moves") is True for kind in KINDS):
        return BUDGET_MOVES
    return GO


def build_report(cases_path: str | Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The counts-only report of a :func:`measure` value; checked by :func:`check_counts_only`."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    uploads = {kind: raw.get(kind) for kind in KINDS}
    probes = {kind: (u.get("probe") if u is not None else None) for kind, u in uploads.items()}
    ran = all(uploads[k] is not None and probes[k] is not None for k in KINDS)

    inventory = {k: (list(probes[k].get("bindings") or []) if probes[k] is not None else None) for k in KINDS}
    scope = {k: (scope_of(inventory[k]) if inventory[k] is not None else None) for k in KINDS}
    today_eps: dict[str, list | None] = {}
    arm_eps: dict[str, list | None] = {}
    left: dict[str, list | None] = {}
    for k in KINDS:
        if uploads[k] is None or scope[k] is None:
            today_eps[k] = arm_eps[k] = left[k] = None
            continue
        today_eps[k] = list(uploads[k].get("episodes") or [])
        arm_eps[k], left[k] = split_episodes(today_eps[k], scope[k])

    dropped = {k: (dropped_of(left[k]) if left[k] is not None else None) for k in KINDS}
    bindings = {k: (binding_entries(uploads[k], scope[k], inventory[k]) if scope[k] is not None else None)
                for k in KINDS}
    budget = {k: (kind_budget(list(probes[k].get("detector_rows") or []), scope[k])
                  if scope[k] is not None else None) for k in KINDS}

    labelled = probes[REAL].get("labelled") if probes[REAL] is not None else None
    labels = (label_counts(labelled, probes[REAL].get("labels_complete"), scope[REAL], inventory[REAL])
              if probes[REAL] is not None else None)
    true_lost: int | None = None
    cover: dict[str, Any] | None = None
    if labelled is not None and arm_eps[REAL] is not None:
        true_lost, cover = lost_true(labelled, scope[REAL], arm_eps[REAL])

    # the two scores, each kind on its own upload
    results: dict[str, dict[str, Any] | None] = {ARM_TODAY: None, ARM_WITHOUT: None}
    if ran:
        errors = run._case_errors(cases, set(raw.get("channel_keys") or []), raw.get("injection") or {})
        spans = {k: (uploads[k]["meta"]["file_start"], uploads[k]["meta"]["file_end"]) for k in KINDS}
        results[ARM_TODAY] = score_arm(cases, types, today_eps, spans, errors)
        results[ARM_WITHOUT] = score_arm(cases, types, arm_eps, spans, errors)
    today, arm = results[ARM_TODAY], results[ARM_WITHOUT]
    compared = leave_one_out.compare(today, arm) if today is not None and arm is not None else None

    by_today = {c["id"]: c for c in today["cases"]} if today is not None else {}
    by_arm = {c["id"]: c for c in arm["cases"]} if arm is not None else {}
    case_entries = []
    for case in cases:
        cid, kind = str(case["id"]), str(case["kind"])
        t, a = by_today.get(cid), by_arm.get(cid)
        entry: dict[str, Any] = {
            "id": cid, "kind": kind, "expected": str(case["expected"]["episodes"]),
            "result_today": None if t is None else str(t["result"]),
            "result_arm": None if a is None else str(a["result"]),
            "reason_today": None if t is None or t["reason"] is None else str(t["reason"]),
            "reason_arm": None if a is None or a["reason"] is None else str(a["reason"]),
            "matched_today": None if t is None else int(t["matched"]),
            "matched_arm": None if a is None else int(a["matched"]),
            "by_source_today": None if t is None else dict(t["matched_by_source"]),
            "by_source_arm": None if a is None else dict(a["matched_by_source"]),
            "stuck_by_channel_today": None, "stuck_by_channel_arm": None, "left_out": None, "left_out_true": None,
        }
        errored = score.ERROR in (entry["result_today"], entry["result_arm"])
        if t is not None and a is not None and not errored and today_eps.get(kind) is not None:
            entry["stuck_by_channel_today"] = _stuck_by_channel(case, today_eps[kind], types)
            entry["stuck_by_channel_arm"] = _stuck_by_channel(case, arm_eps[kind], types)
            gone = [e for e in today_eps[kind] if score.matches(case, e, types) and is_left_out(e, scope[kind])]
            entry["left_out"] = len(gone)
            if kind == REAL and labelled is not None:
                entry["left_out_true"] = sum(
                    1 for e in gone if any(r.get("label") == TRUE and same_row(e, r) for r in labelled))
        case_entries.append(entry)

    silent_reduced = [
        {"id": c["id"], "matched_today": c["matched_today"], "matched_arm": c["matched_arm"],
         "remaining_by_source": c["by_source_arm"]}
        for c in case_entries
        if c["expected"] == "0" and c["result_today"] == score.FAIL and c["result_arm"] == score.FAIL
        and c["matched_arm"] < c["matched_today"]
    ]

    by_id = {str(c["id"]): c for c in cases}
    present = [i for i in INTERPLAY_IDS if i in by_id]
    shared = []
    for i, ida in enumerate(present):
        for idb in present[i + 1:]:
            ca, cb = by_id[ida], by_id[idb]
            if ca["kind"] != cb["kind"]:
                continue
            kind = ca["kind"]

            def both(eps: Sequence[Mapping[str, Any]] | None) -> int | None:
                if eps is None:
                    return None
                return sum(1 for e in eps if score.matches(ca, e, types) and score.matches(cb, e, types))

            shared.append({"a": ida, "b": idb, "today": both(today_eps.get(kind)), "arm": both(arm_eps.get(kind))})

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "quantity": QUANTITY,
        "scope": scope,
        "scores": {name: (None if r is None else {"passed": int(r["total"]["passed"]),
                                                   "cases": int(r["total"]["cases"])})
                   for name, r in results.items()},
        "cases_gained": sorted(compared["gained"]) if compared is not None else None,
        "cases_lost": sorted(compared["lost"]) if compared is not None else None,
        "dropped": dropped,
        "bindings": bindings,
        "budget": budget,
        "labels": labels,
        "true_lost": true_lost,
        "true_lost_cover": cover,
        "cases": case_entries,
        "silent_case_reduced": silent_reduced,
        "interplay": {"ids": present, "shared": shared},
    }
    report["verdict"] = verdict_of(
        ran=ran, bindings_real=bindings[REAL], labels=labels, dropped=dropped,
        cases_lost=report["cases_lost"], true_lost=true_lost, cases_gained=report["cases_gained"], budget=budget,
    )
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``score._check_value`` on the whole
    report, as ``leave_one_out.check_counts_only`` does)."""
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


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict, then ``binding``, ``labels``, ``case``, ``silent_case_reduced`` and
    ``interplay`` lines."""
    scores, dropped, budget = report["scores"], report["dropped"] or {}, report["budget"] or {}
    cover = report["true_lost_cover"]
    head = (
        f"humidity stuck probe: verdict={report['verdict']} rule={report['rule']} quantity={report['quantity']} "
        f"today={_score_text(scores.get(ARM_TODAY))} {ARM_WITHOUT}={_score_text(scores.get(ARM_WITHOUT))} "
        f"cases_gained={_ids(report['cases_gained'])} cases_lost={_ids(report['cases_lost'])} "
        f"true_lost={report['true_lost']} "
        f"cover=uncovered:{None if cover is None else cover['uncovered']},"
        f"by_source:{_pairs(None if cover is None else cover['by_source'])}"
    )
    for kind in KINDS:
        d = dropped.get(kind)
        head += f" dropped_{kind}={None if d is None else d['rows']}"
        if d is not None:
            head += f"({_pairs(d['by_mode'])})"
    for kind in KINDS:
        b = budget.get(kind)
        head += (f" budget_{kind}=all:{None if b is None else b['all']},without:{None if b is None else b['without']},"
                 f"moves:{None if b is None else b['moves']}")
    lines = [head]
    for kind in KINDS:
        for b in (report["bindings"] or {}).get(kind) or []:
            lines.append(f"binding {kind} {b['channel']} quantity={b['quantity']} in_scope={b['in_scope']} "
                         f"state={b['state']} reason={b['reason'] or '-'} "
                         f"weeks={','.join(str(w) for w in b['weeks']) or '-'} rows={b['rows']} "
                         f"by_mode={_pairs(b['rows_by_mode'])}")
    labels = report["labels"]
    if labels is not None:
        for s in labels["stuck_by_channel"]:
            lines.append(f"labels {s['channel']} quantity={s['quantity']} in_scope={s['in_scope']} "
                         + " ".join(f"{w}={s[w]}" for w in LABEL_WORDS))
    for c in report["cases"]:
        lines.append(
            f"case {c['id']} kind={c['kind']} expected={c['expected']} "
            f"result={c['result_today']}->{c['result_arm']} reason={c['reason_today']}->{c['reason_arm']} "
            f"matched={c['matched_today']}->{c['matched_arm']} "
            f"by_source={_pairs(c['by_source_today'])}->{_pairs(c['by_source_arm'])} "
            f"stuck_by_channel={_pairs(c['stuck_by_channel_today'])}->{_pairs(c['stuck_by_channel_arm'])} "
            f"left_out={c['left_out']} left_out_true={c['left_out_true']}"
        )
    for s in report["silent_case_reduced"]:
        lines.append(f"silent_case_reduced {s['id']} matched={s['matched_today']}->{s['matched_arm']} "
                     f"remaining={_pairs(s['remaining_by_source'])}")
    for s in report["interplay"]["shared"]:
        lines.append(f"interplay {s['a']}+{s['b']} today={s['today']} arm={s['arm']}")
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the humidity stuck probe report")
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
