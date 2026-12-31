"""Probe of rule MG1 (pair-check episodes of one binding not more than one day cycle apart are one episode)
(ADR-101 section 11.12; T-MG-1).

Rule MG1 is applied in test code to the stored ``pair_air_canopy`` rows of the scratch site
of ONE real upload. Each piece is labelled by the unchanged rules of ADR-047 D4, and the
report says how many pieces the rule joins, what the joined episodes hold and how the
real cases score before and after (ADR-101 sections 11.12.3, 11.12.4). Counts only: no
file under ``src/`` changes and no behaviour changes. The rule JOINS only: nothing is
dropped, split or moved. Nothing of the rule is a parameter of this module:
:data:`CYCLE` is :data:`HOURS_OF_DAY` hours, the number of hour buckets of the product's
hour-of-day table, and no function, command-line option or environment variable varies it.

Rule MG1 on stored rows, as fixed by ADR-101 section 11.12.3 (and the brief of T-MG-1):

- binding = the ``Bound`` of the registered ``pair_air_canopy`` detector chosen exactly as
  ``slope_probe.choose_binding`` chooses it (a stored ``site_detectors`` row of the same
  binding key; with several, the one whose channels hold case R03's channels);
- pieces = the ``site_detector_episodes`` rows of the scratch scope with detector_id
  ``pair_air_canopy`` and the binding's ``binding_key``, whatever their mode, sorted by
  ``onset_ts``; span = ``[onset_ts, end_ts]``, and for a row that is ongoing or has no
  ``end_ts`` the file's last timestamp (as ``episodes.read_episodes_counted`` normalises it);
- band of a piece = ``(evidence['k'], evidence['window_minutes'], evidence.get('season'),
  evidence.get('calibration'))``; absent equals absent;
- walk the pieces in order with one chain: the next piece B JOINS the chain when
  ``B.start <= chain_end + CYCLE`` and B's band equals the band of the chain's last piece;
  ``chain_end`` is the latest end of the chain's pieces; otherwise B starts a new chain;
- a joined episode = one chain: start = its first piece's start, end = the latest end,
  channels = the binding's, sources ``['pair_air_canopy']``, table and mode of its first piece;
- clean weeks, out of fold (ADR-101 section 11.11.2 D39): per key W of the stored row's
  ``budget['week_counts']`` the detector is calibrated by its public ``calibrate`` (with
  the site context) on the other clean week frames and detects by its public ``detect`` on
  W's frame; ``pieces(W)`` = ``budget.episodes_per_week`` of those episodes for W;
  ``joined(W)`` = the number of chains of :func:`join_pieces` over the fold episodes that
  are counted in ``pieces(W)`` (so pieces join inside one week only).

Labels (ADR-101 section 11.11.2 D40): ``real_data_check.measure_episodes`` and
``real_data_check.classify`` on this run's stored rows, unchanged, through
``slope_probe.labels_of`` and ``slope_probe.attach_labels``; no label rule or limit is
redefined here.

The verdict is one word, the first that applies: ``no_binding``, ``not_comparable``,
``no_labels``, ``piece_lost``, ``lost_case``, ``wider``, ``no_gain``, ``go``.

The raw result HOLDS LEVELS (timestamps, bands with ``k``) and never leaves the process;
only the counts-only report is written and printed (ids, names, counts, integer week
numbers, booleans and band, label and verdict words; checked by :func:`check_counts_only`
before it is returned).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.merge_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. Product imports are
inside functions and limited to ``src.models.site_detection.budget``
(``episodes_per_week``, ``budget_stats``, ``meets_budget``),
``src.models.site_detection.site_context`` (``detects_with_context``),
``src.models.site_detection.contracts`` (``Bound``),
``src.api.services.site_detection_runner`` (``load_channel_bindings``, ``plan_detector``,
``load_site_context``), ``src.api.services.site_detection_data`` (``load_channel_frame``) and
``src.db.models`` (``SiteDetector``, ``SiteDetectorEpisode``); plus ``slope_probe`` and
``episodes`` of this package and ``tests.research.product.real_data_check`` (which import
the product), imported inside functions too. ``slope_probe`` gives ``pair_detector``,
``choose_binding``, ``_case_channels``, ``labels_of``, ``attach_labels``,
``stored_week_counts``, ``without`` and ``_scored``.

Cases: the case-wide keys (``cases_lost``, ``cases_gained``, ``cases_wider``) read the cases
of kind ``real`` only: a generated case is scored on its own upload, never on this one.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.control_set import pinned_probe, run, schema, score, setpoint_probe, stuck_probe

MODULE = "tests.research.control_set.merge_probe"
REPORT_FILE = "control_set_merge_probe.json"

# Rule MG1 (ADR-101 section 11.12.3).
RULE = "MG1"
DETECTOR_ID = "pair_air_canopy"
TARGET_ID = "R02"
# The number of hour buckets of the product's hour-of-day table (residual_rule.py:40, ``_HOURS = np.arange(24)``);
# not a tuned value. One day cycle = that many hours.
HOURS_OF_DAY = 24
CYCLE = dt.timedelta(hours=HOURS_OF_DAY)

REAL = "real"
TABLE_SITE = "site_detector_episodes"     # episodes.TABLE_SITE (a test pins the equality)

# The label words of ADR-047 D4 (real_data_check.VERDICTS; a test pins the equality).
LABELS: tuple[str, ...] = ("true", "false", "unclear")
TRUE, FALSE, UNCLEAR = LABELS

ABOVE, BELOW, NONE = "above", "below", "none"

NO_BINDING = "no_binding"
NOT_COMPARABLE = "not_comparable"
NO_LABELS = "no_labels"
PIECE_LOST = "piece_lost"
LOST_CASE = "lost_case"
WIDER = "wider"
NO_GAIN = "no_gain"
GO = "go"
VERDICTS: tuple[str, ...] = (NO_BINDING, NOT_COMPARABLE, NO_LABELS, PIECE_LOST, LOST_CASE, WIDER, NO_GAIN, GO)

# Report bands of the silence from one piece's end to the next piece's start (lower edge included; a zero or
# negative silence is an overlap). Bands of the report, not parameters of the rule.
SILENCE_BANDS: tuple[str, ...] = ("overlap", "under_1_h", "1_to_3_h", "3_to_6_h", "6_to_12_h", "12_h_to_1_day",
                                  "1_to_2_days", "2_to_7_days", "over_7_days")
_SILENCE_EDGES: tuple[dt.timedelta, ...] = (dt.timedelta(hours=1), dt.timedelta(hours=3), dt.timedelta(hours=6),
                                            dt.timedelta(hours=12), dt.timedelta(days=1), dt.timedelta(days=2),
                                            dt.timedelta(days=7))
CONTENT_WORDS: tuple[str, ...] = ("true_only", "with_true", "false_only", "unclear_only", "false_and_unclear")

_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# rule MG1 (pure; no product import)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def band_of(evidence: Any) -> tuple[Any, Any, Any, Any]:
    """``(k, window_minutes, season, calibration)`` of a piece's evidence; absent season or calibration is None.

    A row without ``k`` or ``window_minutes`` in its evidence raises ``ValueError``: the band is not defined
    for it and the probe stops (the brief of T-MG-1).
    """
    if not isinstance(evidence, Mapping) or "k" not in evidence or "window_minutes" not in evidence:
        raise ValueError(f"a {DETECTOR_ID} row has no 'k' or 'window_minutes' in its evidence: stop and report")
    return (evidence["k"], evidence["window_minutes"], evidence.get("season"), evidence.get("calibration"))


def join_pieces(pieces: Sequence[Mapping[str, Any]]) -> list[list[int]]:
    """Rule MG1: the chains of ``pieces`` as lists of indexes into ``pieces``.

    ``pieces`` hold ``'start'`` and ``'end'`` (UTC datetimes) and ``'band'`` (a tuple) and are sorted by start.
    The next piece joins the chain when its start is not later than the chain's latest end plus
    :data:`CYCLE` and its band equals the band of the chain's last piece; otherwise it starts a new chain.
    Every index lies in exactly one chain, in order.
    """
    chains: list[list[int]] = []
    chain_end: Any = None
    for i, piece in enumerate(pieces):
        if chains and piece["start"] <= chain_end + CYCLE and piece["band"] == pieces[chains[-1][-1]]["band"]:
            chains[-1].append(i)
            chain_end = max(chain_end, piece["end"])
        else:
            chains.append([i])
            chain_end = piece["end"]
    return chains


def sign_of(evidence: Any) -> str:
    """'above' when ``residual_mean`` > ``clean_band['median']``, 'below' when lower, else 'none'."""
    ev = evidence if isinstance(evidence, Mapping) else {}
    band = ev.get("clean_band") if isinstance(ev.get("clean_band"), Mapping) else {}
    mean, median = ev.get("residual_mean"), band.get("median")
    if mean is None or median is None:
        return NONE
    if mean > median:
        return ABOVE
    if mean < median:
        return BELOW
    return NONE


def silence_band(end: Any, start: Any) -> str:
    """The band of the silence from ``end`` (one piece) to ``start`` (the next); zero or negative = overlap."""
    gap = _utc(start) - _utc(end)
    if gap <= dt.timedelta(0):
        return SILENCE_BANDS[0]
    for edge, band in zip(_SILENCE_EDGES, SILENCE_BANDS[1:], strict=False):
        if gap < edge:
            return band
    return SILENCE_BANDS[-1]


def silences_of(spans: Sequence[tuple[Any, Any]]) -> dict[str, int]:
    """``{band: count}`` over neighbouring spans (sorted by start) of one binding; every band present."""
    ordered = sorted(spans, key=lambda s: _utc(s[0]))
    c = Counter(silence_band(a[1], b[0]) for a, b in zip(ordered, ordered[1:], strict=False))
    return {band: int(c[band]) for band in SILENCE_BANDS}


def joined_spans(pieces: Sequence[Mapping[str, Any]], chains: Sequence[Sequence[int]]) -> list[tuple[Any, Any]]:
    """``(start, end)`` of each joined episode: the first piece's start and the latest end."""
    return [(pieces[c[0]]["start"], max(pieces[i]["end"] for i in c)) for c in chains]


def covered_count(pieces: Sequence[Mapping[str, Any]], spans: Sequence[tuple[Any, Any]]) -> int:
    """The pieces whose span lies inside exactly one joined episode."""
    return sum(1 for p in pieces if sum(1 for s, e in spans if s <= p["start"] and p["end"] <= e) == 1)


# ---------------------------------------------------------------------------
# stored rows -> pieces (pure)
# ---------------------------------------------------------------------------


def _row_channels(row: Mapping[str, Any]) -> list[str]:
    listed = row.get("channels")
    if listed:
        return [str(c) for c in listed]
    return [str(row["channel"])] if row.get("channel") else []


def _row_span(row: Mapping[str, Any], file_end: Any) -> tuple[dt.datetime, dt.datetime, bool]:
    ongoing = bool(row.get("is_ongoing")) or row.get("end_ts") is None
    return _utc(row["onset_ts"]), _utc(file_end) if ongoing else _utc(row["end_ts"]), ongoing


def pieces_of(site_rows: Sequence[Mapping[str, Any]], binding_key: Any, file_end: Any) -> list[dict[str, Any]]:
    """The binding's ``pair_air_canopy`` rows as pieces, sorted by onset (the normalised form the score reads,
    plus ``band`` and ``sign``)."""
    mine = [r for r in site_rows
            if str(r.get("detector_id")) == DETECTOR_ID and str(r.get("binding_key")) == str(binding_key)]
    mine.sort(key=lambda r: _utc(r["onset_ts"]))
    out = []
    for r in mine:
        start, end, ongoing = _row_span(r, file_end)
        out.append({"channels": _row_channels(r), "start": start, "end": end, "sources": [DETECTOR_ID],
                    "table": TABLE_SITE, "mode": r.get("mode"), "ongoing": ongoing,
                    "band": band_of(r.get("evidence")), "sign": sign_of(r.get("evidence")),
                    "verdict": None, "rule": None})
    return out


def other_kinds_of(site_rows: Sequence[Mapping[str, Any]], file_end: Any) -> dict[str, dict[str, list[tuple]]]:
    """``{detector_id: {binding_key: [(start, end), ...]}}`` for every detector_id other than ``pair_air_canopy``."""
    out: dict[str, dict[str, list[tuple]]] = {}
    for r in site_rows:
        did = str(r.get("detector_id"))
        if did == DETECTOR_ID:
            continue
        start, end, _ = _row_span(r, file_end)
        out.setdefault(did, {}).setdefault(str(r.get("binding_key")), []).append((start, end))
    return {did: {k: sorted(v, key=lambda s: s[0]) for k, v in sorted(by.items())} for did, by in sorted(out.items())}


def joined_episode(pieces: Sequence[Mapping[str, Any]], chain: Sequence[int], channels: Sequence[str]) -> dict[str, Any]:
    """The normalised joined episode of one chain."""
    first = pieces[chain[0]]
    last_end = max(pieces[i]["end"] for i in chain)
    return {"channels": [str(c) for c in channels], "start": first["start"], "end": last_end,
            "sources": [DETECTOR_ID], "table": first["table"], "mode": first["mode"],
            "ongoing": any(pieces[i]["ongoing"] and pieces[i]["end"] == last_end for i in chain)}


# ---------------------------------------------------------------------------
# the analysis of one binding (pure; runs in a thread)
# ---------------------------------------------------------------------------


def raw_base(*, channels: Sequence[str] | None = None, bindings: int = 0, file_start: Any = None,
             file_end: Any = None, stored: Sequence[Mapping[str, Any]] = (),
             site_rows: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The raw result of a probe that found no binding (rule MG1 not applied to any piece)."""
    return {
        "no_binding": True,
        "usable": False,
        "channels": [str(c) for c in channels or []],
        "bindings": int(bindings),
        "file_start": None if _utc(file_start) is None else _utc(file_start).isoformat(),
        "file_end": None if _utc(file_end) is None else _utc(file_end).isoformat(),
        "calibration_weeks": [],
        "pieces": [],
        "label_mismatch": 0,
        "labels_complete": False,
        "stored": [dict(e) for e in stored],
        "clean": [],
        "other_kinds": other_kinds_of(site_rows, file_end) if _utc(file_end) is not None else {},
    }


def _detect(detector: Any, bound: Any, frame: pd.DataFrame, params: Any, context: Any) -> list[Any]:
    """The runner's call (``site_detection_runner._call_detect``): with the context only for a kind that
    detects with it."""
    from src.models.site_detection.site_context import detects_with_context

    if detects_with_context(detector):
        return list(detector.detect(bound, frame, params, context=context))
    return list(detector.detect(bound, frame, params))


def fold_pieces(episodes: Sequence[Any], last: Any) -> list[dict[str, Any]]:
    """Fold episodes as pieces sorted by onset: span ``[onset, end]`` (an ongoing one ends at ``last``), band
    from the episode's evidence."""
    out = []
    for e in sorted(episodes, key=lambda e: _utc(e.onset)):
        end = last if (e.ongoing or e.end is None) else e.end
        out.append({"start": _utc(e.onset), "end": _utc(end), "band": band_of(e.evidence)})
    return out


def analyse(frame: pd.DataFrame | None, *, detector: Any, bound: Any, params: Any, budget: Any, context: Any = None,
            site_rows: Sequence[Mapping[str, Any]] = (), stored: Sequence[Mapping[str, Any]] = (),
            labels: Sequence[Mapping[str, Any]] = (), file_start: Any, file_end: Any,
            bindings: int = 1) -> dict[str, Any]:
    """Rule MG1 on the binding's stored rows and the out-of-fold clean weeks; returns the raw result (HOLDS
    LEVELS).

    ``site_rows`` are the scope's ``site_detector_episodes`` rows (the form of
    ``real_data_check.read_site_episodes``, every detector_id); ``stored`` all normalised episodes
    (``episodes.read_episodes``); ``labels`` from ``slope_probe.labels_of``; ``frame`` the whole file, the
    bound's columns. Only the detector's public ``calibrate`` (with ``context=``) and ``detect`` are called.
    """
    from src.models.site_detection.budget import episodes_per_week
    from tests.research.control_set import episodes as episodes_mod
    from tests.research.control_set import slope_probe as sp

    raw = raw_base(channels=list(bound.channels) if bound is not None else None, bindings=bindings,
                   file_start=file_start, file_end=file_end, stored=stored, site_rows=site_rows)
    origin = episodes_mod.week_origin(file_start)
    if bound is None or origin is None or _utc(file_end) is None:
        return raw
    p = params if isinstance(params, Mapping) else {}
    starts = stuck_probe._week_starts(copy.deepcopy(budget))
    pieces = pieces_of(site_rows, bound.binding_key, file_end)
    attached, mismatch = sp.attach_labels(pieces, labels)
    for piece, lab in zip(pieces, attached, strict=True):
        if lab is not None:
            piece["verdict"], piece["rule"] = lab
    usable = p.get("usable") is True
    raw.update(no_binding=False, usable=usable, pieces=pieces, label_mismatch=mismatch,
               labels_complete=mismatch == 0,
               calibration_weeks=sorted({int(episodes_mod.week_index(origin, s)) for s in starts}))
    if not usable or not starts or frame is None:
        return raw

    counts = sp.stored_week_counts(budget)
    wanted = dict.fromkeys([*bound.channels, *(getattr(bound, "context_channels", ()) or ())])
    view = frame[[c for c in wanted if c in frame.columns]]
    frames = {pd.Timestamp(s): stuck_probe.week_frame(view, s) for s in starts}
    clean = []
    for w, f in frames.items():
        others = {k: v for k, v in frames.items() if k != w}
        fold_params = detector.calibrate(bound, others, context=context)
        fold = _detect(detector, bound, f, fold_params, context)
        counted = [e for e in fold if int(episodes_per_week([e], [w])[0]) == 1]
        last = f.index[-1] if len(f.index) else w
        clean.append({"start": w.to_pydatetime(), "week": int(episodes_mod.week_index(origin, w)),
                      "stored": counts.get(_utc(w.to_pydatetime())),
                      "pieces": int(episodes_per_week(fold, [w])[0]),
                      "joined": len(join_pieces(fold_pieces(counted, last)))})
    raw["clean"] = clean
    return raw


def compute(frame: pd.DataFrame | None, label_inputs: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    """:func:`analyse` with the labels of ``slope_probe.labels_of(**label_inputs)``."""
    from tests.research.control_set import slope_probe as sp

    return analyse(frame, labels=sp.labels_of(**label_inputs), **kwargs)


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


async def read_scope_rows(db: Any, *, tenant_id: str, greenhouse_id: str) -> list[dict[str, Any]]:
    """Every ``site_detector_episodes`` row of the scope, whatever its detector and mode, in the form of
    ``real_data_check.read_site_episodes``."""
    from sqlalchemy import select

    from src.db.models import SiteDetectorEpisode

    rows = (await db.execute(
        select(SiteDetectorEpisode).where(SiteDetectorEpisode.tenant_id == tenant_id,
                                          SiteDetectorEpisode.greenhouse_id == greenhouse_id)
        .order_by(SiteDetectorEpisode.detector_id, SiteDetectorEpisode.binding_key, SiteDetectorEpisode.onset_ts)
    )).scalars().all()
    return [{"detector_id": str(r.detector_id), "binding_key": str(r.binding_key), "channel": r.channel,
             "channels": list(r.channels) if r.channels else ([r.channel] if r.channel else []),
             "mode": r.mode, "onset_ts": _utc(r.onset_ts), "detected_ts": _utc(r.detected_ts),
             "end_ts": _utc(r.end_ts), "is_ongoing": bool(r.is_ongoing), "evidence": copy.deepcopy(r.evidence)}
            for r in rows]


def make_probe(cases: Sequence[Mapping[str, Any]]) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``."""
    chosen = [copy.deepcopy(dict(c)) for c in cases]

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, chosen)

    return probe


async def _probe(db: Any, meta: Mapping[str, Any], cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.api.services.site_detection_runner import load_channel_bindings, load_site_context, plan_detector
    from src.db.models import SiteDetector
    from src.models.site_detection.contracts import Bound
    from tests.research.control_set import episodes
    from tests.research.control_set import slope_probe as sp
    from tests.research.product import real_data_check as rdc

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    detector = sp.pair_detector()
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))
    bindings = await load_channel_bindings(db, tenant_id=tenant, greenhouse_id=gh)
    plan = await plan_detector(detector, bindings)
    bounds = [e for e in plan if isinstance(e, Bound)]
    rows = {
        str(r.binding_key): {"params": copy.deepcopy(r.params), "budget": copy.deepcopy(r.budget)}
        for r in (await db.execute(select(SiteDetector).where(
            SiteDetector.tenant_id == tenant, SiteDetector.greenhouse_id == gh,
            SiteDetector.detector_id == DETECTOR_ID,
        ))).scalars().all()
    }
    bound, n = sp.choose_binding(bounds, list(rows), sp._case_channels(cases))
    stored = await episodes.read_episodes(db, tenant_id=tenant, greenhouse_id=gh, file_end=file_end)
    site_rows = await read_scope_rows(db, tenant_id=tenant, greenhouse_id=gh)
    if bound is None or file_start is None or file_end is None:
        return raw_base(channels=None if bound is None else list(bound.channels), bindings=n,
                        file_start=file_start, file_end=file_end, stored=stored, site_rows=site_rows)
    row = rows[str(bound.binding_key)]
    usable = isinstance(row["params"], Mapping) and row["params"].get("usable") is True
    frame = None
    ctx = None
    if usable and stuck_probe._week_starts(copy.deepcopy(row["budget"])):
        ctx = await load_site_context(db, tenant_id=tenant, greenhouse_id=gh, bindings=bindings)
        columns = list(dict.fromkeys([*bound.channels, *(bound.context_channels or ())]))
        frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                         until=file_end + _TICK, channel_keys=columns)

    # the label reads, as slope_probe reads them (tests/research/product/run_real_data_check.py's tables)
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
    label_inputs = {"site_episodes": site_episodes, "detector_rows": detector_rows, "frame": label_frame,
                    "file_start": label_start, "file_end": label_end, "channels": list(bound.channels)}

    return await asyncio.to_thread(
        compute, frame, label_inputs, detector=detector, bound=bound, params=row["params"], budget=row["budget"],
        context=ctx, site_rows=site_rows, stored=stored, file_start=file_start, file_end=file_end, bindings=n,
    )


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def verdict_of(*, no_binding: bool, labels_complete: bool, clean_counts_agree: bool, true_pieces: int, pieces: int,
               pieces_covered: int, cases_lost: Sequence[str], cases_wider: Sequence[str],
               target: Mapping[str, Any] | None) -> str:
    """The first that applies: no_binding, not_comparable, no_labels, piece_lost, lost_case, wider, no_gain, go.

    ``target`` is the case entry of :data:`TARGET_ID` (None when missing).
    """
    if no_binding:
        return NO_BINDING
    if not labels_complete or not clean_counts_agree:
        return NOT_COMPARABLE
    if true_pieces == 0:
        return NO_LABELS
    if pieces_covered != pieces:
        return PIECE_LOST
    if cases_lost:
        return LOST_CASE
    if cases_wider:
        return WIDER
    if target is None or target["kind_after"] >= target["kind_before"]:
        return NO_GAIN
    return GO


def content_word(verdicts: Sequence[Any]) -> str | None:
    """What a joined episode holds: true_only, with_true, false_only, unclear_only, false_and_unclear (None
    when it holds no label)."""
    have = {v for v in verdicts if v in LABELS}
    if TRUE in have:
        return "true_only" if have == {TRUE} else "with_true"
    if have == {FALSE}:
        return "false_only"
    if have == {UNCLEAR}:
        return "unclear_only"
    if have == {FALSE, UNCLEAR}:
        return "false_and_unclear"
    return None


def build_report(raw: Mapping[str, Any], cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], *,
                 set_version: Any, cases_sha256: str, commit: str) -> dict[str, Any]:
    """The counts-only report of a raw result; :func:`check_counts_only` runs before it is returned."""
    from src.models.site_detection.budget import budget_stats, meets_budget
    from tests.research.control_set import episodes as episodes_mod
    from tests.research.control_set import slope_probe as sp

    channels = [str(c) for c in raw.get("channels") or []]
    origin = episodes_mod.week_origin(raw.get("file_start"))
    pieces = [dict(p) for p in raw.get("pieces") or []]
    stored = [dict(e) for e in raw.get("stored") or []]
    clean = list(raw.get("clean") or [])
    usable = bool(raw.get("usable")) and not raw.get("no_binding")
    no_binding = bool(raw.get("no_binding")) or not usable or not pieces

    def week_of(value: Any) -> int | None:
        return None if origin is None else int(episodes_mod.week_index(origin, value))

    chains = join_pieces(pieces)
    joined = [joined_episode(pieces, c, channels) for c in chains]
    spans = joined_spans(pieces, chains)
    multi = [i for i, c in enumerate(chains) if len(c) >= 2]
    in_multi = {i for k in multi for i in chains[k]}
    chain_of = {i: k for k, c in enumerate(chains) for i in c}

    by_label = {lab: {"pieces": sum(1 for p in pieces if p["verdict"] == lab),
                      "in_joined_of_two_or_more": sum(1 for i, p in enumerate(pieces)
                                                      if p["verdict"] == lab and i in in_multi)}
                for lab in LABELS}
    content = Counter(content_word([pieces[i]["verdict"] for i in chains[k]]) for k in multi)
    joined_entries = []
    for k in multi:
        held = [pieces[i]["verdict"] for i in chains[k]]
        joined_entries.append({"week": week_of(joined[k]["start"]),
                               "length": pinned_probe.length_band(joined[k]["start"], joined[k]["end"]),
                               "pieces": len(chains[k]), **{lab: held.count(lab) for lab in LABELS}})

    pairs = list(zip(range(len(pieces)), range(1, len(pieces)), strict=False))
    joins_opposite = sum(1 for a, b in pairs if chain_of[a] == chain_of[b]
                         and {pieces[a]["sign"], pieces[b]["sign"]} == {ABOVE, BELOW})
    other_band = sum(1 for a, b in pairs if chain_of[a] != chain_of[b]
                     and pieces[b]["start"] <= pieces[a]["end"] + CYCLE and pieces[a]["band"] != pieces[b]["band"])

    after_stored = sp.without(stored, pieces) + joined
    case_entries = []
    lost: list[str] = []
    gained: list[str] = []
    wider: list[str] = []
    for c in cases:
        if c.get("kind", REAL) != REAL:
            continue
        exp = c["expected"]
        before_s = sp._scored(c, stored, types, raw)
        after_s = sp._scored(c, after_stored, types, raw)
        if before_s["result"] == score.PASS and after_s["result"] == score.FAIL:
            lost.append(str(c["id"]))
        elif before_s["result"] == score.FAIL and after_s["result"] == score.PASS:
            gained.append(str(c["id"]))
        if int(after_s["matched"]) > int(before_s["matched"]):
            wider.append(str(c["id"]))
        if not set(channels) & {str(k) for k in [*(exp.get("channels") or []), *(exp.get("silent_channels") or [])]}:
            continue
        case_entries.append({
            "id": str(c["id"]), "expected": str(exp["episodes"]),
            "kind_before": sum(1 for p in pieces if score.matches(c, p, types)),
            "kind_after": sum(1 for j in joined if score.matches(c, j, types)),
            "matched_before": int(before_s["matched"]), "matched_after": int(after_s["matched"]),
            "result_before": str(before_s["result"]), "result_after": str(after_s["result"]),
        })

    clean_weeks = [{"week": int(w["week"]), "stored": None if w["stored"] is None else int(w["stored"]),
                    "pieces": int(w["pieces"]), "joined": int(w["joined"])} for w in clean]
    piece_counts = [w["pieces"] for w in clean_weeks]
    joined_counts = [w["joined"] for w in clean_weeks]
    agree = bool(clean_weeks) and all(w["pieces"] == w["stored"] for w in clean_weeks)
    labels_complete = bool(raw.get("labels_complete")) and not no_binding
    met_before = bool(clean_weeks) and bool(meets_budget(budget_stats(piece_counts)))
    met_after = bool(clean_weeks) and bool(meets_budget(budget_stats(joined_counts)))
    covered = covered_count(pieces, spans)
    target = next((e for e in case_entries if e["id"] == TARGET_ID), None)

    other_kinds = {}
    for did, by_key in (raw.get("other_kinds") or {}).items():
        sil = {band: 0 for band in SILENCE_BANDS}
        for spans_of_key in by_key.values():
            for band, n in silences_of(spans_of_key).items():
                sil[band] += n
        other_kinds[str(did)] = {"rows": sum(len(v) for v in by_key.values()), "bindings": len(by_key),
                                 "silences": sil}

    report = {
        "rule": RULE,
        "set_version": set_version,
        "cases_sha256": str(cases_sha256),
        "commit": str(commit),
        "verdict": verdict_of(no_binding=no_binding, labels_complete=labels_complete, clean_counts_agree=agree,
                              true_pieces=by_label[TRUE]["pieces"], pieces=len(pieces), pieces_covered=covered,
                              cases_lost=lost, cases_wider=wider, target=target),
        "channels": channels,
        "bindings": int(raw.get("bindings") or 0),
        "usable": usable,
        "calibration_weeks": [int(w) for w in raw.get("calibration_weeks") or []],
        "labels_complete": labels_complete,
        "clean_counts_agree": agree,
        "episodes": {"pieces": len(pieces), "joined": len(chains), "joined_of_two_or_more": len(multi),
                     "pieces_in_joined_of_two_or_more": len(in_multi)},
        "pieces_covered": covered,
        "by_label": by_label,
        "joined_by_content": {word: int(content[word]) for word in CONTENT_WORDS},
        "joined_episodes": joined_entries,
        "silences": silences_of([(p["start"], p["end"]) for p in pieces]),
        "joins_opposite_sign": joins_opposite,
        "not_joined_other_band": other_band,
        "cases": case_entries,
        "cases_lost": sorted(lost),
        "cases_gained": sorted(gained),
        "cases_wider": sorted(wider),
        "clean_weeks": clean_weeks,
        "clean_pieces_sum": int(sum(piece_counts)),
        "clean_joined_sum": int(sum(joined_counts)),
        "budget_met_before": met_before,
        "budget_met_after": met_after,
        "budget_flip": met_after and not met_before,
        "other_kinds": other_kinds,
    }
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``setpoint_probe.check_counts_only``)."""
    setpoint_probe.check_counts_only(report)


def _words(d: Mapping[str, Any]) -> str:
    return " ".join(f"{k}={v}" for k, v in d.items())


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict and the rule; ``case``, ``joined``, ``silences``, ``clean_week`` and
    ``kind`` lines."""
    e = report["episodes"]
    bl = report["by_label"]
    lines = [
        f"merge probe: verdict={report['verdict']} rule={report['rule']} pieces={e['pieces']} joined={e['joined']} "
        f"joined_of_two_or_more={e['joined_of_two_or_more']} "
        f"pieces_in_joined_of_two_or_more={e['pieces_in_joined_of_two_or_more']} "
        f"pieces_covered={report['pieces_covered']} "
        + " ".join(f"{lab}={bl[lab]['pieces']}/{bl[lab]['in_joined_of_two_or_more']}" for lab in LABELS)
        + f" clean_pieces_sum={report['clean_pieces_sum']} clean_joined_sum={report['clean_joined_sum']} "
        f"budget_flip={report['budget_flip']} cases_lost={','.join(report['cases_lost']) or '-'} "
        f"cases_wider={','.join(report['cases_wider']) or '-'} labels_complete={report['labels_complete']} "
        f"clean_counts_agree={report['clean_counts_agree']} usable={report['usable']} "
        f"channels={','.join(report['channels']) or '-'} bindings={report['bindings']}"
    ]
    for c in report["cases"]:
        lines.append(f"case {c['id']} expected={c['expected']} kind_before={c['kind_before']} "
                     f"kind_after={c['kind_after']} matched_before={c['matched_before']} "
                     f"matched_after={c['matched_after']} result_before={c['result_before']} "
                     f"result_after={c['result_after']}")
    for j in report["joined_episodes"]:
        lines.append(f"joined week={j['week']} length={j['length']} pieces={j['pieces']} true={j['true']} "
                     f"false={j['false']} unclear={j['unclear']}")
    lines.append("silences " + _words(report["silences"]) + f" joins_opposite_sign={report['joins_opposite_sign']} "
                 f"not_joined_other_band={report['not_joined_other_band']}")
    for w in report["clean_weeks"]:
        lines.append(f"clean_week {w['week']} stored={w['stored']} pieces={w['pieces']} joined={w['joined']}")
    for did, k in report["other_kinds"].items():
        lines.append(f"kind {did} rows={k['rows']} bindings={k['bindings']} " + _words(k["silences"]))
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
        out_dir = run.refuse_inside_repository(args.out_dir, "the merge probe report")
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
