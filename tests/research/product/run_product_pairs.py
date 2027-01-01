"""The three pair checks on the RR-1 harness through the product path (ADR-030 §7, §9.2; PR-13).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.product.run_product_pairs \\
        --out tests/research/results/product_pairs.json [--only <family>[:<variant>]] ...

One ``SiteRunDetector(["pair_psychrometric", "pair_air_canopy", "pair_redundant"])``
(PR-12) is prepared once on the clean tenant year: upload with ``persist_db``,
inventory, PR-6 trigger, then ``calibrate_site_detectors`` on the 13
calibration weeks, frozen. Then, one family after another, RR-1's
``evaluate()`` runs for

* ``canopy_offset`` and ``deficit_offset`` (``product_faults.PRODUCT_FAMILIES``,
  channels found by quantity in the scratch ``site_channels`` rows), and
* RR-1's ``level_shift``, ``rh_offset``, ``humidity_offset`` and
  ``decouple_temp_up`` (every variant, ``faults.FAMILIES``).

Attribution. A pair check cannot say which probe is wrong (ADR-030 §7): its
episode row names every bound channel in ``channels`` (``channel`` holds only
the first). The detector therefore runs with
``alert_on=ALERT_ON_LISTED_CHANNELS``: one alert per listed channel, so an
episode of ``temperature|measured_plant_temp`` counts as a hit for an event on
either channel. The budget is counted on episode rows (one per row, on its
``channel``), not on these per-channel alerts.

Per detector id. ``evaluate()`` is called once with the detector (all three
ids together, ``total``) through a recorder that keeps the episodes of every
``alerts`` call by frame digest. For each detector id ``evaluate()`` is then
called again with a replay detector that returns only that id's recorded
alerts for the same frames; the injection is recomputed (deterministic), the
product path is not run again. So every per-id figure comes from the same
product runs as the total.

Span match (ADR-101 section 11.12.10, D68 to D72). Besides the unchanged
figures, the JSON gets one more top-level key, ``span_match``: per injected
fault of the calibration and test weeks, the point match (today's hit) beside
a span match (a row of the check that lists the fault's channel, overlaps its
hit window and is not a row of the clean run), the word of the covering row
and a lead band, built from the spans the recorder kept (no more product
runs). The Markdown report does not read it.

Output: the JSON at ``--out`` and, for a full run (no ``--only``), a Markdown
report beside it (same stem, ``.md``). Both hold counts, rates, week numbers
and settings only: never a reading value or a row of the tenant file.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.control_set import merge_probe, stuck_probe
from tests.research.injection import detector_api
from tests.research.injection.faults import FAMILIES, FaultEvent
from tests.research.injection.metrics import Alert, budget, hit_window
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.product import product_faults as pf
from tests.research.product import run_product_stuck as rps
from tests.research.product.site_run_detector import ALERT_ON_LISTED_CHANNELS, SiteRunDetector

REPO_ROOT = rps.REPO_ROOT
BASELINE_JSON = rps.BASELINE_JSON
TENANT_ENV = rps.TENANT_ENV
EXIT_BLOCKED = rps.EXIT_BLOCKED
INJECTION_SEED = rps.INJECTION_SEED
SPLITS_SHOWN = rps.SPLITS_SHOWN
RULES_KEYS = rps.RULES_KEYS

PAIR_DETECTOR_IDS: tuple[str, ...] = ("pair_psychrometric", "pair_air_canopy", "pair_redundant")
TOTAL = "total"
RR1_FAMILIES: tuple[str, ...] = ("level_shift", "rh_offset", "humidity_offset", "decouple_temp_up")
ALL_FAMILIES: tuple[str, ...] = (*pf.PAIR_FAMILIES, *RR1_FAMILIES)
# Params a check's report may carry: settings and counts (never residual spreads or the hour scale).
CHECK_PARAMS: tuple[str, ...] = ("usable", "reason", "weeks", "window_minutes", "k", "share")
BLOCK_KEYS: tuple[str, ...] = (
    "events", "hits", "clean_coincidence", "recall", "clean_coincidence_rate",
    "recall_wilson95", "clean_coincidence_wilson95", "weakened_events", "median_delay_minutes",
    "any_channel_hits", "clean_any_channel_coincidence",
)
ATTRIBUTION = (
    "a pair episode counts on every channel its site_detector_episodes.channels lists "
    "(ADR-030 §7: a pair check cannot say which probe is wrong)"
)


# ---------------------------------------------------------------------------
# Selection (--only)
# ---------------------------------------------------------------------------


def parse_only(items: Sequence[str]) -> list[tuple[str, str | None]]:
    """``family`` or ``family:variant`` -> ``(family, variant | None)``; variant names are checked."""
    out: list[tuple[str, str | None]] = []
    for item in items:
        family, sep, variant = item.partition(":")
        if family not in ALL_FAMILIES:
            raise ValueError(f"--only {item!r}: family must be one of {ALL_FAMILIES}")
        if sep and not variant:
            raise ValueError(f"--only {item!r}: empty variant")
        known = list(FAMILIES[family]) if family in RR1_FAMILIES else pf.pair_variant_names(family)
        if variant and variant not in known:
            raise ValueError(f"--only {item!r}: unknown variant; known: {sorted(known)}")
        out.append((family, variant or None))
    return out


def resolve_selection(selection: Sequence[tuple[str, str | None]]) -> dict[str, list]:
    """Per family the items to pass to ``evaluate`` (family name or ``(family, variant)`` pairs).

    A pair family whose quantity the site lacks has no registered variant: it
    maps to ``[]`` and its reason is reported instead of figures.
    """
    def available(family: str, variant: str | None) -> bool:
        if family in RR1_FAMILIES:
            return True
        registered = pf.PRODUCT_FAMILIES.get(family, {})
        return bool(registered) if variant is None else variant in registered

    wanted: dict[str, list] = {}
    if not selection:
        selection = [(f, None) for f in ALL_FAMILIES]
    for family, variant in selection:
        items = wanted.setdefault(family, [])
        if not available(family, variant):
            continue
        if variant is None:
            wanted[family] = [family]
        elif items != [family] and (family, variant) not in items:
            items.append((family, variant))
    return wanted


# ---------------------------------------------------------------------------
# Recording and replay
# ---------------------------------------------------------------------------


def frame_digest(frame: pd.DataFrame) -> str:
    """A content digest of a frame (values, columns and row order)."""
    h = hashlib.sha256()
    h.update(json.dumps([str(c) for c in frame.columns]).encode())
    h.update(pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes())
    return h.hexdigest()


class RecordingDetector:
    """Runs the product path on every call and keeps its episodes and alerts per frame digest.

    ``repeats_identical`` turns False if a frame seen before gives other
    episodes the second time (row replacement must restore the stored rows).
    """

    def __init__(self, inner: SiteRunDetector) -> None:
        self.inner = inner
        self.name = inner.name
        self.calls = 0
        self.repeats_identical = True
        self.alerts_by_frame: dict[str, list[Alert]] = {}
        self.episodes_by_frame: dict[str, list[tuple]] = {}
        self.spans_by_frame: dict[str, list[tuple]] = {}

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        key = frame_digest(raw_frame)
        alerts = list(self.inner.alerts(raw_frame))
        episodes = list(self.inner.last_episodes)
        self.calls += 1
        if key in self.episodes_by_frame and self.episodes_by_frame[key] != episodes:
            self.repeats_identical = False
        self.alerts_by_frame[key] = alerts
        self.episodes_by_frame[key] = episodes
        self.spans_by_frame[key] = list(getattr(self.inner, "last_spans", []))
        return alerts


class ReplayDetector:
    """The recorded alerts of one detector id, for frames the recorder has seen."""

    def __init__(self, recorder: RecordingDetector, detector_id: str) -> None:
        self.recorder = recorder
        self.detector_id = detector_id
        self.name = f"replay:{detector_id}"

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        key = frame_digest(raw_frame)
        if key not in self.recorder.alerts_by_frame:
            raise KeyError("replay of a frame the product path never ran on")
        return [a for a in self.recorder.alerts_by_frame[key] if a.detector == self.detector_id]


def episode_alerts(episodes: Sequence[tuple]) -> list[Alert]:
    """One alert per episode row, on its ``channel`` (for the budget)."""
    return [Alert(channel=ch, timestamp=det, detector=did) for did, ch, _chs, det in episodes]


def budget_per_check(clean_episodes: Sequence[tuple], detector_ids: Sequence[str]) -> dict:
    """Episodes per clean week, per check and in total, on the test and calibration weeks."""
    alerts = episode_alerts(clean_episodes)
    out: dict[str, dict] = {}
    for split in SPLITS_SHOWN:
        weeks = detector_api.SPLITS[split]
        b = budget(alerts, weeks)
        empty = {"weeks": len(weeks), "median": 0.0, "p90": 0.0, "max": 0, "sum": 0}
        per = {did: dict(b["per_detector"].get(did) or empty) for did in detector_ids}
        per[TOTAL] = {k: b["total"][k] for k in ("weeks", "median", "p90", "max", "sum")}
        per[TOTAL]["per_week"] = b["total"]["per_week"]
        out[split] = per
    return out


# ---------------------------------------------------------------------------
# Span match (ADR-101 section 11.12.10, D68 to D72)
# ---------------------------------------------------------------------------

# A span is (detector_id, channel, channels, onset, detected, end, ongoing), SiteRunDetector.last_spans.
SPAN_SPLITS: tuple[str, ...] = ("calibration", "test")
ROW_WORDS: tuple[str, ...] = ("none", "in_window", "earlier_injected", "earlier_other", "after_window")
# Report bands for (fault onset - row onset), not parameters: (word, lower end included).
LEAD_BANDS: tuple[tuple[str, pd.Timedelta], ...] = (
    ("under_1_h", pd.Timedelta(0)),
    ("1_to_6_h", pd.Timedelta(hours=1)),
    ("6_to_24_h", pd.Timedelta(hours=6)),
    ("1_to_2_days", pd.Timedelta(days=1)),
    ("2_to_7_days", pd.Timedelta(days=2)),
    ("over_7_days", pd.Timedelta(days=7)),
)
LEAD_NOT_EARLIER = "not_earlier"
LEAD_WORDS: tuple[str, ...] = (LEAD_NOT_EARLIER, *(w for w, _ in LEAD_BANDS))
PAIR_CHECKS_PATH = "src/models/site_detection/pair_checks.py"
MATCH_KEYS: tuple[str, ...] = ("point", "span", "row", "lead")


def lead_band(lead: pd.Timedelta) -> str:
    """The band word of ``lead`` = fault onset - row onset; a boundary belongs to the band it starts."""
    if lead <= pd.Timedelta(0):
        return LEAD_NOT_EARLIER
    word = LEAD_BANDS[0][0]
    for name, lower in LEAD_BANDS:
        if lead >= lower:
            word = name
    return word


def _inside(ts, window: tuple[pd.Timestamp, pd.Timestamp]) -> bool:
    return bool(window[0] <= ts <= window[1])


def row_word(detected, event: FaultEvent, events: Sequence[FaultEvent]) -> str:
    """Where a covering row was first detected, against ``event`` and the other events of its frame."""
    window = hit_window(event)
    if _inside(detected, window):
        return "in_window"
    if any(_inside(detected, hit_window(e)) for e in events if e != event):
        return "earlier_injected"
    if detected < window[0]:
        return "earlier_other"
    return "after_window"


def match_event(event: FaultEvent, spans: Sequence[tuple], clean_spans: Sequence[tuple],
                events: Sequence[FaultEvent], detector_ids: Sequence[str]) -> dict:
    """Per detector id and ``total``: ``{point, span, row, lead}`` of one injected fault (D68, D70)."""
    lo, hi = hit_window(event)
    channels = set(event.channels)
    clean = set(clean_spans)
    out: dict[str, dict] = {}
    for did in (*detector_ids, TOTAL):
        own = [s for s in spans if (did == TOTAL or s[0] == did) and channels & set(s[2])]
        point = any(lo <= s[4] <= hi for s in own)
        candidates = [s for s in own if s[3] <= hi and s[5] >= lo and s not in clean]
        if not candidates:
            out[did] = {"point": point, "span": False, "row": "none", "lead": None}
            continue
        row = max(candidates, key=lambda s: (s[3], s[4]))
        out[did] = {"point": point, "span": True, "row": row_word(row[4], event, events),
                    "lead": lead_band(_as_utc(event.onset) - row[3])}
    return out


def _as_utc(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def one_cycle_after_previous(event: FaultEvent, events: Sequence[FaultEvent]) -> bool:
    """Not the first event of its week, and its onset is not later than the previous one's end + the cycle."""
    same_week = [e for e in events if e.week == event.week]
    i = same_week.index(event)
    if i == 0:
        return False
    # The day cycle of rule MG1 (ADR-101 section 11.12.3), used here as a report flag only.
    return bool(_as_utc(event.onset) <= _as_utc(same_week[i - 1].end) + merge_probe.CYCLE)


def _split_of(week: int) -> str | None:
    return next((split for split in SPAN_SPLITS if week in detector_api.SPLITS[split]), None)


def _schedule_and_inject(raw: pd.DataFrame, family: str, variant: str, seed: int):
    """The events and the injected frame of one variant, from the functions ``evaluate()`` uses."""
    registry = contextlib.nullcontext() if family in RR1_FAMILIES else rps._product_registry()
    with registry:
        scheduled = detector_api.schedule_events(family, variant)
        edited, injection = detector_api.inject(raw, scheduled, seed=seed)
    return scheduled, injection, frame_digest(edited)


def span_entries(scheduled: Sequence[FaultEvent], kept: Sequence[FaultEvent], spans: Sequence[tuple],
                 clean_spans: Sequence[tuple], detector_ids: Sequence[str]) -> list[dict]:
    """One entry per kept event of a calibration or test week, in schedule order (D72: week and slot only)."""
    kept_set = set(kept)
    out: list[dict] = []
    for event in scheduled:
        split = _split_of(event.week)
        if split is None or event not in kept_set:
            continue
        same_week = [e for e in scheduled if e.week == event.week]
        out.append({
            "week": int(event.week),
            "slot": same_week.index(event) + 1,
            "split": split,
            "one_cycle_after_previous": one_cycle_after_previous(event, scheduled),
            "by_detector": match_event(event, spans, clean_spans, scheduled, detector_ids),
        })
    return out


def span_summary(entries: Sequence[dict], detector_ids: Sequence[str]) -> dict:
    """Counts per split and detector id (and ``total``) of the entries."""
    out: dict[str, dict] = {}
    for split in SPAN_SPLITS:
        in_split = [e for e in entries if e["split"] == split]
        per: dict[str, dict] = {}
        for did in (*detector_ids, TOTAL):
            rows = {w: 0 for w in ROW_WORDS}
            leads = {w: 0 for w in LEAD_WORDS}
            for e in in_split:
                m = e["by_detector"][did]
                rows[m["row"]] += 1
                if m["lead"] is not None:
                    leads[m["lead"]] += 1
            per[did] = {
                "events": len(in_split),
                "point": sum(1 for e in in_split if e["by_detector"][did]["point"]),
                "span": sum(1 for e in in_split if e["by_detector"][did]["span"]),
                "rows": rows,
                "leads": leads,
                "one_cycle_after_previous": sum(1 for e in in_split if e["one_cycle_after_previous"]),
            }
        out[split] = per
    return out


def span_consistent(span_variants: dict, families: dict, detector_ids: Sequence[str]) -> bool:
    """False when a summary's events or point differ from the block's events or hits (reported, not repaired)."""
    for family, variants in span_variants.items():
        for variant, block in variants.items():
            by_detector = families[family]["variants"][variant]["by_detector"]
            for split in SPAN_SPLITS:
                for did in (*detector_ids, TOTAL):
                    s, b = block["summary"][split][did], by_detector[did][split]
                    if s["events"] != b["events"] or s["point"] != b["hits"]:
                        return False
    return True


def product_sha256() -> dict:
    """The sha256 of the pair-check file this process imported (the arm is named by content, D73)."""
    from src.models.site_detection import pair_checks

    return {PAIR_CHECKS_PATH: rps.file_sha256(pair_checks.__file__)}


def span_match_block(raw: pd.DataFrame, recorder: RecordingDetector, clean_key: str, families: dict,
                     seed: int, detector_ids: Sequence[str]) -> dict:
    """``report['span_match']`` from the recorded spans; the injection is recomputed, no product run."""
    clean_spans = recorder.spans_by_frame.get(clean_key, [])
    span_variants: dict[str, dict] = {}
    for family in ALL_FAMILIES:
        for variant in (families.get(family) or {}).get("variants", {}):
            scheduled, injection, key = _schedule_and_inject(raw, family, variant, seed)
            kept = [r.event for r in injection.events if r.samples > 0]
            entries = span_entries(scheduled, kept, recorder.spans_by_frame.get(key, []), clean_spans,
                                   detector_ids)
            span_variants.setdefault(family, {})[variant] = {
                "events": entries, "summary": span_summary(entries, detector_ids)}
    return {
        "cycle_hours": int(merge_probe.CYCLE // pd.Timedelta(hours=1)),
        "product_sha256": product_sha256(),
        "consistent": span_consistent(span_variants, families, detector_ids),
        "variants": span_variants,
    }


# ---------------------------------------------------------------------------
# Check states
# ---------------------------------------------------------------------------


def check_states(bindings: Sequence[dict], detector_ids: Sequence[str] = PAIR_DETECTOR_IDS) -> dict:
    """Per detector id: active or not at the site, why, and its calibrated settings.

    ``status`` is ``active`` (a binding with usable params: the check runs,
    in shadow or alerting), ``unusable`` (calibrated params say
    ``usable: False``, e.g. the deficit is derived), or the stored state
    (``inactive``, ``calibrating``, ``suspended``) when no binding is usable.
    """
    out: dict[str, dict] = {}
    for did in detector_ids:
        rows = [b for b in bindings if b["detector_id"] == did]
        entries = []
        for b in rows:
            params = {k: b["params"][k] for k in CHECK_PARAMS if k in b["params"]}
            usable = params.get("usable")
            if usable is True:
                status, reason = "active", b["state_reason"]
            elif usable is False:
                status, reason = "unusable", params.get("reason")
            else:
                status, reason = b["state"], b["state_reason"]
            entries.append({
                "binding_key": b["binding_key"], "channels": list(b["channels"]),
                "stored_state": b["state"], "stored_reason": b["state_reason"],
                "status": status, "reason": reason, "clean_weeks_used": b["clean_weeks_used"],
                "calibrated_weeks": b["calibrated_weeks"], "params": params,
            })
        active = [e for e in entries if e["status"] == "active"]
        lead = active[0] if active else (entries[0] if entries else None)
        out[did] = {
            "active": bool(active),
            "status": lead["status"] if lead else "absent",
            "reason": lead["reason"] if lead else "no site_detectors row",
            "window_minutes": lead["params"].get("window_minutes") if active else None,
            "k": lead["params"].get("k") if active else None,
            "bindings": entries,
        }
    return out


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _evaluate(det, raw: pd.DataFrame, family: str, items: list, seed: int) -> dict:
    if family in RR1_FAMILIES:
        return detector_api.evaluate(det, raw, items, seed=seed)
    return rps.product_evaluate(det, raw, items, seed=seed)


def _slim(block: dict) -> dict:
    return {split: {k: block[split][k] for k in BLOCK_KEYS} for split in SPLITS_SHOWN}


def _rules_block(baseline: dict | None, family: str, variant: str) -> dict | None:
    if baseline is None:
        return None
    block = baseline.get("families", {}).get(family, {}).get(variant)
    if block is None:
        return None
    return {split: {k: block[split][k] for k in RULES_KEYS} for split in SPLITS_SHOWN}


def _spec_info(family: str, variant: str) -> dict:
    spec = FAMILIES[family][variant] if family in RR1_FAMILIES else pf.product_fault_spec(family, variant)
    info: dict[str, Any] = {
        "channel": spec.channel,
        "kind": spec.kind,
        "hours": spec.duration / pd.Timedelta(hours=1),
        "clip": spec.clip,
        "settings": {k: v for k, v in spec.params.items()},
    }
    if family in pf.PAIR_FAULTS:
        info["quantity"] = pf.PAIR_FAULTS[family][0]
    return info


def run(raw: pd.DataFrame, selection: Sequence[tuple[str, str | None]] = (), *,
        baseline: dict | None = None, seed: int = INJECTION_SEED,
        detector_ids: Sequence[str] = PAIR_DETECTOR_IDS) -> dict:
    """Prepare once, then ``evaluate`` per family (total and per detector id)."""
    started = time.monotonic()
    detector_ids = tuple(detector_ids)
    report: dict[str, Any] = {"seed": int(seed), "detector_ids": list(detector_ids),
                              "attribution": ATTRIBUTION, "families": {}}
    with SiteRunDetector(detector_ids, alert_on=ALERT_ON_LISTED_CHANNELS) as det:
        t0 = time.monotonic()
        det.prepare(raw)
        prepare_seconds = time.monotonic() - t0
        channel_rows = det.channel_rows()
        pf.register_pair_faults(channel_rows)
        report["detector"] = det.name
        report["inventory"] = [{k: r[k] for k in ("channel_key", "role", "quantity", "status", "location")}
                               for r in channel_rows]
        report["checks"] = check_states(det.bindings(), detector_ids)
        report["pair_fault_channels"] = {
            fam: {"quantity": pf.PAIR_FAULTS[fam][0],
                  "channel": next((s.channel for s in pf.PRODUCT_FAMILIES[fam].values()), None),
                  "reason": pf.PAIR_FAULT_REASONS.get(fam)}
            for fam in pf.PAIR_FAMILIES
        }
        recorder = RecordingDetector(det)
        clean_key = frame_digest(raw)
        plan = resolve_selection(selection)
        timings: dict[str, float] = {}
        for family in ALL_FAMILIES:
            if family not in plan:
                continue
            if not plan[family]:
                report["families"][family] = {"variants": {}, "reason": pf.PAIR_FAULT_REASONS.get(family)}
                continue
            t0 = time.monotonic()
            total = _evaluate(recorder, raw, family, plan[family], seed)
            per_id = {did: _evaluate(ReplayDetector(recorder, did), raw, family, plan[family], seed)
                      for did in detector_ids}
            timings[family] = round(time.monotonic() - t0, 1)
            variants: dict[str, dict] = {}
            for variant, block in total["families"].get(family, {}).items():
                entry: dict[str, Any] = _spec_info(family, variant)
                entry["events_scheduled"] = block["events_scheduled"]
                entry["events_outside_frame"] = block["events_outside_frame"]
                entry["clipped_samples"] = block["clipped_samples"]
                entry["by_detector"] = {TOTAL: _slim(block)}
                for did in detector_ids:
                    entry["by_detector"][did] = _slim(per_id[did]["families"][family][variant])
                entry["found_on_test_weeks"] = {d: rps.detected(b) for d, b in entry["by_detector"].items()}
                entry["rules"] = _rules_block(baseline, family, variant)
                variants[variant] = entry
            report["families"][family] = {"variants": variants, "reason": None}
        if not timings:
            raise ValueError("selection evaluated nothing")
        report["budget"] = budget_per_check(recorder.episodes_by_frame[clean_key], detector_ids)
        report["clean_episode_rows"] = len(recorder.episodes_by_frame[clean_key])
        report["repeated_frames_identical"] = recorder.repeats_identical
        report["product_path_calls"] = recorder.calls
        report["span_match"] = span_match_block(raw, recorder, clean_key, report["families"], seed, detector_ids)
        if recorder.calls != report["product_path_calls"]:
            raise RuntimeError("the span block ran the product path")
        stuck_probe.check_counts_only(report["span_match"])
    report["run"] = {
        "replacement": "row replacement (SiteRunDetector.replace_rows), equal to a full re-upload "
                       "by test_row_replacement_equals_full_reupload",
        "prepare_seconds": round(prepare_seconds, 1),
        "evaluate_seconds": timings,
        "duration_seconds": round(time.monotonic() - started, 1),
    }
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_pct, _wilson, _num = rps._pct, rps._wilson, rps._num


def _recall(s: dict | None) -> str:
    if s is None:
        return "not measured"
    return f"{s['hits']}/{s['events']} = {_pct(s['recall'])} {_wilson(s['recall_wilson95'])}"


def _clean(s: dict | None) -> str:
    if s is None:
        return "not measured"
    return (f"{s['clean_coincidence']}/{s['events']} = {_pct(s['clean_coincidence_rate'])} "
            f"{_wilson(s['clean_coincidence_wilson95'])}")


def _settings_text(entry: dict) -> str:
    s = entry["settings"]
    if "amount" in s:
        return f"{s['amount']:+g} for {entry['hours']:g} h"
    if "delta" in s:
        return f"ramp to {s['delta']:+g} over {s['ramp_hours']:g} h, hold to {entry['hours']:g} h"
    return f"{entry['hours']:g} h"


def render_markdown(report: dict) -> str:
    meta = report["meta"]
    ids = report["detector_ids"]
    lines = [
        "# Pair checks on the RR-1 harness through the product path (PR-13)",
        "",
        f"ADR-030 §7 and §9.2. Commit `{meta['commit']}` ({meta['commit_date']}), run started "
        f"{meta['run_started_utc']}, {meta['duration_seconds']:.0f} s. Injection seed {report['seed']}. "
        f"Tenant file sha256 `{(meta['tenant_sha256'] or '')[:16]}…`, {meta['tenant_rows']} rows (not copied).",
        "",
        "Path: the clean year is uploaded with `run_cold_run_upload(persist_db=…)` into a scratch SQLite "
        "database outside the repository (inventory refresh and PR-6 upload trigger as in production), "
        f"then `calibrate_site_detectors` on the {len(CLEAN_WEEKS_CALIBRATION)} calibration weeks "
        f"{list(CLEAN_WEEKS_CALIBRATION)}, frozen. Each fault frame reaches `raw_readings` by row replacement "
        "through the production persistence functions; the scope's episodes are deleted and "
        "`run_site_detectors(calibrate=False)` runs over the whole year.",
        "",
        f"Attribution: {report['attribution']}. Per-check figures replay the alerts of that check from the same "
        "product runs as the total. Budget: episode rows per clean week (one per row). Recall and clean "
        "coincidence carry 95 % Wilson intervals; test weeks are "
        f"{list(CLEAN_WEEKS_TEST)}. \"Rules\" are the figures of the same variant in `baseline_rules.json` "
        "(RR-2); `canopy_offset` and `deficit_offset` have none (RR-2 did not inject them).",
        "",
        "## State of each check at tenant_1",
        "",
        "| check | active | status | reason | binding | window (min) | k | clean weeks used |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for did in ids:
        c = report["checks"][did]
        binding = ", ".join(b["binding_key"].replace("|", "\\|") for b in c["bindings"]) or "–"
        used = ", ".join(_num(b["clean_weeks_used"]) for b in c["bindings"]) or "–"
        lines.append(f"| {did} | {'yes' if c['active'] else 'no'} | {c['status']} | {c['reason'] or '–'} | "
                     f"{binding} | {_num(c['window_minutes'])} | {_num(c['k'])} | {used} |")
    lines += ["", "Why, per check:", ""]
    for did in ids:
        c = report["checks"][did]
        if c["active"]:
            why = (f"active: bound to {', '.join(c['bindings'][0]['channels'])}, calibrated window "
                   f"{_num(c['window_minutes'])} min and k = {_num(c['k'])}; runs in shadow ({c['reason']}).")
        else:
            why = f"not active ({c['status']}): {c['reason']}. Reported as measured; not worked around."
        lines.append(f"- **{did}**: {why}")

    lines += ["", "Fault channels, found by quantity in the scratch `site_channels` rows:", ""]
    for fam, info in report["pair_fault_channels"].items():
        lines.append(f"- `{fam}`: quantity `{info['quantity']}` → "
                     f"{'`' + info['channel'] + '`' if info['channel'] else 'none (' + str(info['reason']) + ')'}")

    lines += ["", "## Budget per check on the clean run (episodes per week)", "",
              "| check | test weeks | test median | test p90 | test max | test sum | "
              "calibration weeks | calibration median | calibration p90 | calibration max | calibration sum |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for did in (*ids, TOTAL):
        t, c = report["budget"]["test"][did], report["budget"]["calibration"][did]
        lines.append(f"| {did} | {t['weeks']} | {_num(t['median'])} | {_num(t['p90'])} | {_num(t['max'])} | "
                     f"{_num(t['sum'])} | {c['weeks']} | {_num(c['median'])} | {_num(c['p90'])} | {_num(c['max'])} | "
                     f"{_num(c['sum'])} |")
    lines += ["", f"Repeated frames gave the same episodes: {report['repeated_frames_identical']}."]

    for family in ALL_FAMILIES:
        fam = report["families"].get(family)
        if fam is None:
            continue
        lines += ["", f"## {family}", ""]
        if not fam["variants"]:
            lines.append(f"No variant at this site: {fam['reason']}.")
            continue
        lines += ["| variant | check | test recall | test clean coincidence | calibration recall | "
                  "calibration clean coincidence | median delay (min, test) | found |",
                  "|---|---|---|---|---|---|---|---|"]
        for variant, entry in fam["variants"].items():
            for did in (*ids, TOTAL):
                b = entry["by_detector"][did]
                lines.append(
                    f"| {variant} | {did} | {_recall(b['test'])} | {_clean(b['test'])} | "
                    f"{_recall(b['calibration'])} | {_clean(b['calibration'])} | "
                    f"{_num(b['test']['median_delay_minutes'])} | "
                    f"{'yes' if entry['found_on_test_weeks'][did] else 'no'} |")
            rules = entry["rules"] or {}
            lines.append(
                f"| {variant} | rules (RR-2) | {_recall(rules.get('test'))} | {_clean(rules.get('test'))} | "
                f"{_recall(rules.get('calibration'))} | {_clean(rules.get('calibration'))} | "
                f"{_num((rules.get('test') or {}).get('median_delay_minutes'))} | – |")
        lines += ["", "Fault per variant: channel, edit, clipped samples (into the clean hour band where the "
                      "spec clips), weakened events (test | calibration):", ""]
        for variant, entry in fam["variants"].items():
            tw = entry["by_detector"][TOTAL]["test"]["weakened_events"]
            cw = entry["by_detector"][TOTAL]["calibration"]["weakened_events"]
            lines.append(f"- `{variant}`: `{entry['channel']}`, {_settings_text(entry)}, clip {entry['clip'] or 'none'}, "
                         f"{entry['clipped_samples']} clipped samples, weakened {tw} | {cw}")

    lines += ["", "Found = more hits than clean coincidences on the test weeks and the lower Wilson bound of "
                  "the test recall above the test clean coincidence rate (PR-12's rule, fixed before the run).",
              "", "Nothing was tuned toward these figures: the calibration, the check settings and the fault "
                  "specs are the ones fixed before the run.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None, *, frame: pd.DataFrame | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--only", action="append", default=[], metavar="FAMILY[:VARIANT]")
    args = parser.parse_args(argv)
    selection = parse_only(args.only)

    tenant: Path | None = None
    if frame is None:
        value = os.environ.get(TENANT_ENV, "")
        tenant = Path(value) if value else None
        if tenant is None or not tenant.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
        from tests.research.injection.corpus import read_raw_csv

        frame = read_raw_csv(tenant)
    baseline = json.loads(BASELINE_JSON.read_text()) if BASELINE_JSON.is_file() else None

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    report = run(frame, selection, baseline=baseline)
    report["meta"] = rps._meta(tenant, frame, args.only, started, time.monotonic() - t0)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=False, default=_json_default) + "\n",
                        encoding="utf-8")
    print(f"wrote {args.out}")
    if not selection:
        md = args.out.with_suffix(".md")
        md.write_text(render_markdown(report), encoding="utf-8")
        print(f"wrote {md}")
    return 0


def _json_default(x: Any) -> Any:
    if isinstance(x, np.generic):
        return x.item()
    raise TypeError(f"not JSON serialisable: {type(x).__name__}")


if __name__ == "__main__":
    sys.exit(main())
