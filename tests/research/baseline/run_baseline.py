"""Baseline run: today's rules on the tenant year, per fault family (ADR-029 §3.3, RR-2).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.baseline.run_baseline \\
        --out tests/research/results/baseline_rules.json [--only <family>[:<variant>]] ...

What it does, one run after another (never two at once):

1. **Production-path check.** ``run_cold_run_upload`` on the tenant file in
   place, and ``RulesUploadDetector`` on the frame read from it; the two alert
   sets must be identical, or the harness is not measuring the upload path.
2. ``evaluate()`` of RR-1 (``tests/research/injection/detector_api.py``) with
   ``RulesUploadDetector``: one clean run, then one run per family variant.
3. From the same alerts (recorded, not recomputed): the day-3 events only, for
   the comparison with ADR-016 A.3 row C3 (A.1 used one event per week, day 3),
   and which rule detector hit each event.
4. ``_week_quality`` / ``_week_is_clean`` of
   ``tests/models/test_detection_accuracy_tenant.py:150-179`` for each of the
   25 clean weeks.

Output: the JSON report at ``--out`` and a Markdown report beside it (same
stem, ``.md``). Both hold counts, rates, intervals, week numbers and event
times only — never a reading value and never a row of the tenant file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.injection.detector_api import Detector, _variants, evaluate
from tests.research.injection.faults import (
    A1_FAMILIES,
    EVENT_DAYS,
    FAMILIES,
    FaultEvent,
    inject,
    schedule_events,
)
from tests.research.injection.metrics import Alert, hit_window, recall_and_coincidence, wilson_interval
from tests.research.injection.weeks import (
    CLEAN_WEEKS,
    CLEAN_WEEKS_CALIBRATION,
    CLEAN_WEEKS_TEST,
    split_of,
    week_start,
)

TENANT_CSV_ENV_VAR = "PASS1_TENANT_CSV"
SPLIT_ORDER = ("test", "calibration", "all")
A1_DAY = EVENT_DAYS[0]

# ADR-016 Appendix A.3, row C3 (measured 2026-12-07 on 74db3cb): channel hits
# out of 25 day-3 events, and the clean coincidence of the same windows.
# Figures copied from the ADR; never derived, never adjusted.
ADR016_C3: dict[str, dict[str, int]] = {
    "spike": {"hits": 25, "clean_coincidence": 1, "events": 25},
    "temperature_stuck": {"hits": 21, "clean_coincidence": 1, "events": 25},
    "noise": {"hits": 25, "clean_coincidence": 1, "events": 25},
    "level_shift": {"hits": 25, "clean_coincidence": 2, "events": 25},
    "rh_offset": {"hits": 1, "clean_coincidence": 0, "events": 25},
}
ADR016_C3_COMMIT = "74db3cb"
ADR016_C3_BUDGET = {"all": "0 / 1.6 / 4 (18)", "test": "0.5 / 1.9 / 4"}

# Explanation of each difference to C3, written after reading the measured
# figures of this run. Each carries the figures it was written for; when a
# rerun measures something else the report marks the text STALE instead of
# presenting it as current.
_DAY_CAUSE = (
    "Likely cause: the day the events fall on, not the rules. RR-1 puts day 3 at week start + 2 days; A.1 "
    "evidently used + 3 days (a 0-based day 3): with the same events moved to + 3 days, today's rules give "
    "exactly C3 in all five families (diagnostic table above). At + 2 days no clean alert on the channel lies "
    "within 6 h of any day-3 window. "
)
C3_EXPLANATIONS: dict[str, dict[str, Any]] = {
    "spike": {
        "hits": 25, "clean_coincidence": 0,
        "text": "Hits equal (25 of 25). Clean coincidence 0 against 1. " + _DAY_CAUSE
        + "C3's clean hit is the clean `spike_mad:temperature` alert of week 20 at day offset 3, 14:40 UTC, inside "
        "that week's 14:00 window. No sign of a code change since `74db3cb` in this family.",
    },
    "temperature_stuck": {
        "hits": 21, "clean_coincidence": 0,
        "text": "Hits equal (21 of 25; the stuck gate misses 4 events at both day readings). Clean coincidence "
        "0 against 1. " + _DAY_CAUSE
        + "C3's clean hit is the same week-20 `spike_mad:temperature` alert, inside the 8 h window from 14:00.",
    },
    "noise": {
        "hits": 25, "clean_coincidence": 0,
        "text": "Hits equal (25 of 25). Clean coincidence 0 against 1. " + _DAY_CAUSE
        + "C3's clean hit is the week-20 `spike_mad:temperature` alert, inside the 4 h window from 14:00.",
    },
    "level_shift": {
        "hits": 25, "clean_coincidence": 0,
        "text": "Hits equal (25 of 25, all through the noise rule). Clean coincidence 0 against 2. " + _DAY_CAUSE
        + "C3's two clean hits are the week-20 `spike_mad:temperature` alert (14:40, window from 14:00) and the "
        "week-13 `spike_mad:temperature` alert at day offset 3, 11:10 UTC, inside that week's 12 h window from "
        "02:00.",
    },
    "rh_offset": {
        "hits": 1, "clean_coincidence": 0,
        "text": "No difference: 1 of 25 hit and 0 clean, as in C3, and the same at + 3 days. The upload rules "
        "still do not detect a −10 %RH offset for 12 h. The single hit is a `noise:humidity` alert.",
    },
}


class RecordingDetector:
    """Wraps a detector and keeps every alert list it returns, in call order.

    ``evaluate`` calls the detector once on the clean frame and then once per
    variant; the recorded lists let the day-3 and per-detector figures be
    scored on exactly the alerts ``evaluate`` scored, without a second run.
    """

    def __init__(self, inner: Detector) -> None:
        self.inner = inner
        self.name = inner.name
        self.calls: list[tuple[bool, list[Alert], float]] = []
        self._clean_frame: pd.DataFrame | None = None

    def bind_clean(self, frame: pd.DataFrame) -> None:
        self._clean_frame = frame

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        started = time.monotonic()
        out = list(self.inner.alerts(raw_frame))
        self.calls.append((raw_frame is self._clean_frame, out, time.monotonic() - started))
        print(
            f"[run_baseline] run {len(self.calls)}: {len(out)} alerts "
            f"in {time.monotonic() - started:.1f} s",
            file=sys.stderr,
            flush=True,
        )
        return out


def parse_only(items: Sequence[str] | None) -> list:
    """``family`` or ``family:variant`` (``:`` inside the variant may stand for ``_``)."""
    if not items:
        return list(FAMILIES)
    out: list = []
    for item in items:
        family, sep, variant = item.partition(":")
        if family not in FAMILIES:
            raise SystemExit(f"--only {item!r}: unknown family {family!r}; known: {sorted(FAMILIES)}")
        if not sep:
            out.append(family)
            continue
        if variant not in FAMILIES[family]:
            variant = variant.replace(":", "_")
        if variant not in FAMILIES[family]:
            raise SystemExit(
                f"--only {item!r}: unknown variant; known for {family}: {sorted(FAMILIES[family])}"
            )
        out.append((family, variant))
    return out


def _kept_events(raw_frame: pd.DataFrame, family: str, variant: str, seed: int) -> list[FaultEvent]:
    """The scheduled events that ``evaluate`` counted (window holds a sample)."""
    _, report = inject(raw_frame, schedule_events(family, variant), seed=seed)
    return [r.event for r in report.events if r.samples > 0]


def _event_day(event: FaultEvent) -> int:
    return int((event.onset - week_start(event.week)) // pd.Timedelta(days=1)) + 1


def _detectors_in_window(event: FaultEvent, alerts: Sequence[Alert]) -> set[str]:
    lo, hi = hit_window(event)
    return {a.detector for a in alerts if a.channel in event.channels and lo <= a.timestamp <= hi}


def day3_block(events: Sequence[FaultEvent], fault_alerts, clean_alerts) -> dict:
    """The A.1 view: day-3 events of all 25 clean weeks, with per-event outcomes."""
    day3 = [e for e in events if _event_day(e) == A1_DAY]
    r = recall_and_coincidence(day3, fault_alerts, clean_alerts)
    per_event = []
    for e in day3:
        hit_by = sorted(_detectors_in_window(e, fault_alerts))
        clean_by = sorted(_detectors_in_window(e, clean_alerts))
        per_event.append(
            {"week": e.week, "split": split_of(e.week), "onset": e.onset.isoformat(),
             "hit": bool(hit_by), "hit_by": hit_by, "clean_hit": bool(clean_by), "clean_hit_by": clean_by}
        )
    return {
        "events": r.events,
        "hits": r.hits,
        "any_channel_hits": r.any_channel_hits,
        "clean_coincidence": r.clean_hits,
        "recall_wilson95": list(wilson_interval(r.hits, r.events)),
        "clean_coincidence_wilson95": list(wilson_interval(r.clean_hits, r.events)),
        "missed_onsets": [p["onset"] for p in per_event if not p["hit"]],
        "clean_coincident_onsets": [p["onset"] for p in per_event if p["clean_hit"]],
        "per_event": per_event,
    }


def hits_by_detector(events: Sequence[FaultEvent], fault_alerts) -> dict[str, int]:
    """Events hit by each rule detector (an event hit by two counts for both)."""
    counts: Counter = Counter()
    for e in events:
        counts.update(_detectors_in_window(e, fault_alerts))
    return dict(sorted(counts.items()))


def clean_alert_counts(clean_alerts: Sequence[Alert]) -> dict[str, int]:
    counts = Counter(f"{a.detector}:{a.channel}" for a in clean_alerts)
    return dict(sorted(counts.items()))


def build_report(detector: Detector, raw_frame: pd.DataFrame, families: Sequence, *, seed: int = 0) -> dict:
    """``evaluate()`` plus the day-3 view and per-detector hits, from one set of runs."""
    rec = RecordingDetector(detector)
    rec.bind_clean(raw_frame)
    variants = _variants(families)
    report = evaluate(rec, raw_frame, variants, seed=seed)

    if len(rec.calls) != 1 + len(variants) or not rec.calls[0][0]:
        raise RuntimeError(f"unexpected call pattern from evaluate(): {[c[0] for c in rec.calls]}")
    if any(is_clean for is_clean, _, _ in rec.calls[1:]):
        raise RuntimeError("evaluate() passed the clean frame for a fault run")
    clean_alerts = rec.calls[0][1]

    for (family, variant), (_, fault_alerts, seconds) in zip(variants, rec.calls[1:]):
        block = report["families"][family][variant]
        kept = _kept_events(raw_frame, family, variant, seed)
        block["day3"] = day3_block(kept, fault_alerts, clean_alerts)
        block["hits_by_detector"] = hits_by_detector(kept, fault_alerts)
        block["fault_run_alerts"] = len(fault_alerts)
        block["run_seconds"] = round(seconds, 1)

    report["clean_run"] = {
        "alerts": len(clean_alerts),
        "alerts_by_detector_channel": clean_alert_counts(clean_alerts),
        "run_seconds": round(rec.calls[0][2], 1),
    }
    report["runs"] = len(rec.calls)
    # Not serialised (``write_outputs`` drops it): the production-path check
    # compares against exactly these alerts.
    report["_clean_alerts"] = clean_alerts
    return report


# ---------------------------------------------------------------------------
# Diagnostic: which reading of "day 3" did ADR-016 A.1 use?
# ---------------------------------------------------------------------------

# RR-1 puts day d at week_start + (d - 1) days, so "day 3" is +2 days. A
# 0-based reading puts it at +3 days. The A.1 harness is gone, so the probe
# measures both readings with the same injection code. It never changes the
# harness schedule or any figure of the main report.
RR1_DAY3_OFFSET_DAYS = A1_DAY - 1
ALT_DAY3_OFFSET_DAYS = A1_DAY


def _shift_events(events: Sequence[FaultEvent], days: int) -> list[FaultEvent]:
    delta = pd.Timedelta(days=days)
    return [FaultEvent(e.family, e.variant, e.week, e.onset + delta, e.end + delta, e.channels) for e in events]


def a1_day_offset_probe(
    detector: Detector, raw_frame: pd.DataFrame, clean_alerts: Sequence[Alert], families: Sequence[str],
    *, seed: int = 0,
) -> dict:
    """Day-3 events moved to each day offset of the week: clean coincidence at
    every offset (no new run), and a fault run per family at the 0-based
    reading (+3 days)."""
    out: dict[str, dict] = {}
    for family in families:
        day3 = [e for e in schedule_events(family, "default")
                if (e.onset - week_start(e.week)).days == RR1_DAY3_OFFSET_DAYS]
        by_offset = {}
        for offset in range(7):
            moved = _shift_events(day3, offset - RR1_DAY3_OFFSET_DAYS)
            by_offset[str(offset)] = recall_and_coincidence(moved, [], clean_alerts).clean_hits
        alt = _shift_events(day3, ALT_DAY3_OFFSET_DAYS - RR1_DAY3_OFFSET_DAYS)
        edited, injected = inject(raw_frame, alt, seed=seed)
        kept = [r.event for r in injected.events if r.samples > 0]
        r = recall_and_coincidence(kept, detector.alerts(edited), clean_alerts)
        out[family] = {
            "clean_coincidence_by_day_offset": by_offset,
            "alt_offset_days": ALT_DAY3_OFFSET_DAYS,
            "alt_events": r.events,
            "alt_hits": r.hits,
            "alt_clean_coincidence": r.clean_hits,
        }
    return out


# ---------------------------------------------------------------------------
# Tenant-only parts: production-path check, week quality, metadata
# ---------------------------------------------------------------------------

def production_path_check(tenant_csv: Path, clean_alerts: Sequence[Alert]) -> dict:
    """``run_cold_run_upload`` on the tenant file in place versus the harness's clean run."""
    import asyncio
    import logging

    from src.api.services.cold_run_upload import run_cold_run_upload
    from src.vendors.csv_adapter import CSVAdapter
    from tests.api.test_fixture_a_stuck_contract import _mock_detector
    from tests.research.baseline.rules_upload import alerts_from_response

    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    adapter = CSVAdapter({"filepath": str(tenant_csv)})
    adapter.connect()
    try:
        response, _ = asyncio.run(
            run_cold_run_upload(
                tmp_path=str(tenant_csv),
                adapter=adapter,
                detector=_mock_detector(),
                tenant_id="research_rr2_path_check",
                greenhouse_id="gh_research_rr2_path_check",
            )
        )
    finally:
        adapter.disconnect()
        logging.disable(previous)
    original = alerts_from_response(response)
    out = compare_alert_sets(original, clean_alerts)
    out["response_episodes_budget"] = response_episode_budget(response.episodes)
    return out


def response_episode_budget(episodes: Sequence[Any]) -> dict:
    """ADR-016 A.3's unit: the response's own ``episodes``, counted by ``start_ts`` per clean week."""
    from tests.research.injection.metrics import _summary
    from tests.research.injection.weeks import WEEK

    starts = [pd.Timestamp(e.start_ts) for e in episodes]
    starts = [t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC") for t in starts]
    out = {}
    for split, weeks in (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION), ("all", CLEAN_WEEKS)):
        counts = [sum(1 for t in starts if week_start(k) <= t < week_start(k) + WEEK) for k in weeks]
        out[split] = {**_summary(counts), "per_week": dict(zip(map(str, weeks), counts))}
    return out


def compare_alert_sets(original: Sequence[Alert], harness: Sequence[Alert]) -> dict:
    def key(a: Alert):
        return (a.detector, a.channel, a.timestamp)

    a, b = Counter(map(key, original)), Counter(map(key, harness))
    only_original = Counter(f"{d}:{c}" for (d, c, _), n in (a - b).items() for _ in range(n))
    only_harness = Counter(f"{d}:{c}" for (d, c, _), n in (b - a).items() for _ in range(n))
    return {
        "identical": a == b,
        "original_file_alerts": sum(a.values()),
        "harness_clean_alerts": sum(b.values()),
        "only_in_original": dict(sorted(only_original.items())),
        "only_in_harness": dict(sorted(only_harness.items())),
    }


def week_quality_table(canonical_frame: pd.DataFrame) -> list[dict]:
    """``_week_quality`` and ``_week_is_clean`` for each of the 25 clean weeks."""
    from tests.models.test_detection_accuracy_tenant import _week_is_clean, _week_quality, _week_slice

    rows = []
    for k in CLEAN_WEEKS:
        quality = _week_quality(_week_slice(canonical_frame, week_start(k).to_pydatetime()))
        rows.append({"week": k, "split": split_of(k), "clean": bool(_week_is_clean(quality)),
                     **{name: int(value) for name, value in quality.items()}})
    return rows


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True,
                          cwd=Path(__file__).resolve().parent).stdout.strip()


def run_metadata() -> dict:
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(status),
        "run_started_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.0f} %"


def _ci(interval: Sequence[float]) -> str:
    return f"{100 * interval[0]:.0f}–{100 * interval[1]:.0f} %"


def _num(x: Any) -> str:
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def _family_table(family: str, variants: dict[str, dict]) -> list[str]:
    lines = [
        f"### {family}",
        "",
        "| variant | split | events | hits (recall, Wilson 95 %) | clean coincidence (rate, Wilson 95 %) "
        "| any-channel hits / clean | weakened | median delay (min) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for variant, block in variants.items():
        for split in ("test", "calibration"):
            s = block[split]
            lines.append(
                f"| {variant} | {split} | {s['events']} "
                f"| {s['hits']} ({_pct(s['recall'])}, {_ci(s['recall_wilson95'])}) "
                f"| {s['clean_coincidence']} ({_pct(s['clean_coincidence_rate'])}, "
                f"{_ci(s['clean_coincidence_wilson95'])}) "
                f"| {s['any_channel_hits']} / {s['clean_any_channel_coincidence']} "
                f"| {s['weakened_events']} | {_num(s['median_delay_minutes'])} |"
            )
    lines.append("")
    lines.append("Hits by rule detector (all 50 events; an event hit by two detectors counts for both), "
                 "clipped samples, events outside the frame:")
    lines.append("")
    for variant, block in variants.items():
        by = ", ".join(f"{d} {n}" for d, n in block.get("hits_by_detector", {}).items()) or "none"
        lines.append(f"- {variant}: {by}; clipped {block['clipped_samples']}; "
                     f"outside frame {block['events_outside_frame']}")
    lines.append("")
    return lines


def _budget_lines(budget: dict) -> list[str]:
    lines = [
        "| split | detector | weeks | median | p90 | max | sum |",
        "|---|---|---|---|---|---|---|",
    ]
    for split in SPLIT_ORDER:
        b = budget[split]
        rows = [("**total**", b["total"]), *b["per_detector"].items()]
        for name, s in rows:
            lines.append(f"| {split} | {name} | {s['weeks']} | {_num(s['median'])} | {_num(s['p90'])} "
                         f"| {_num(s['max'])} | {s['sum']} |")
    lines.append("")
    per_week = budget["all"]["total"]["per_week"]
    lines.append("Episodes per clean week (total): " + ", ".join(f"wk {k}: {v}" for k, v in per_week.items()))
    lines.append("")
    return lines


def _budget_triplet(s: dict) -> str:
    return f"{_num(s['median'])} / {_num(s['p90'])} / {_num(s['max'])} ({s['sum']})"


def _c3_lines(report: dict) -> list[str]:
    fams = report["families"]
    lines = [
        f"## Comparison with ADR-016 A.3 row C3 (`{ADR016_C3_COMMIT}`, 2026-12-07)",
        "",
        "Same family definitions (A.1), day-3 events only (one per clean week, 25 events, onset hours "
        "02/06/10/14/18/22 in turn), channel hits in [onset, end + 60 min]. C3 figures are copied from the ADR, "
        "not adjusted.",
        "",
        "| family | C3 hits / 25 (clean) | measured hits / events (clean) | difference | missed day-3 onsets |",
        "|---|---|---|---|---|",
    ]
    for family in A1_FAMILIES:
        c3 = ADR016_C3[family]
        if family not in fams:
            lines.append(f"| {family} | {c3['hits']} ({c3['clean_coincidence']}) | not run | — | — |")
            continue
        d = fams[family]["default"]["day3"]
        diff = d["hits"] - c3["hits"]
        cdiff = d["clean_coincidence"] - c3["clean_coincidence"]
        missed = (", ".join(o[:16] for o in d["missed_onsets"]) or "none") if len(d["missed_onsets"]) <= 6 \
            else f"{len(d['missed_onsets'])} of {d['events']} (listed in the JSON)"
        lines.append(
            f"| {family} | {c3['hits']} ({c3['clean_coincidence']}) | {d['hits']} / {d['events']} "
            f"({d['clean_coincidence']}) | hits {diff:+d}, clean {cdiff:+d} | {missed} |"
        )
    lines.append("")
    rb_ = (report.get("production_path_check") or {}).get("response_episodes_budget")
    if rb_:
        h = report["budget"]
        lines += [
            "**Budget.** A.3 row C3: clean 25 weeks median / p90 / max (sum) "
            f"{ADR016_C3_BUDGET['all']}; test12 {ADR016_C3_BUDGET['test']}. Measured now in A.3's unit (the "
            "response's `episodes` by `start_ts`): "
            f"{_budget_triplet(rb_['all'])}; test12 {_budget_triplet(rb_['test'])}. In the harness unit "
            "(alerts on one detector and channel less than 60 min apart): "
            f"{_budget_triplet(h['all']['total'])}; test12 {_budget_triplet(h['test']['total'])}.",
            "",
        ]
    probe = report.get("a1_day_offset_probe")
    if probe:
        lines += [
            "**Diagnostic: the reading of \"day 3\".** RR-1 puts day *d* at week start + (*d* − 1) days, so "
            f"day 3 is +{RR1_DAY3_OFFSET_DAYS} days. The A.1 harness is gone; a 0-based reading would put day 3 "
            f"at +{ALT_DAY3_OFFSET_DAYS} days. Same day-3 events moved to each day offset; clean coincidence from "
            f"the clean run, and one fault run per family at +{ALT_DAY3_OFFSET_DAYS} days. Diagnostic only: the "
            "tables above keep RR-1's schedule.",
            "",
            "| family | clean coincidence at day offset 0 · 1 · 2 · 3 · 4 · 5 · 6 | "
            f"hits / events (clean) at +{ALT_DAY3_OFFSET_DAYS} days | C3 |",
            "|---|---|---|---|",
        ]
        for family, p in probe.items():
            by = " · ".join(str(p["clean_coincidence_by_day_offset"][str(k)]) for k in range(7))
            c3 = ADR016_C3[family]
            lines.append(f"| {family} | {by} | {p['alt_hits']} / {p['alt_events']} ({p['alt_clean_coincidence']}) "
                         f"| {c3['hits']} ({c3['clean_coincidence']}) |")
        lines.append("")
    for family in A1_FAMILIES:
        if family not in fams:
            continue
        d = fams[family]["default"]["day3"]
        note = C3_EXPLANATIONS.get(family)
        lines.append(f"**{family}.** ")
        if note is None:
            lines.append("No explanation recorded for this run.")
        elif (note["hits"], note["clean_coincidence"]) != (d["hits"], d["clean_coincidence"]):
            lines.append(
                f"STALE: the explanation below was written for {note['hits']} hits, "
                f"{note['clean_coincidence']} clean; this run measured {d['hits']}, {d['clean_coincidence']}. "
                + note["text"]
            )
        else:
            lines.append(note["text"])
        lines.append("")
    return lines


def failed_criteria(row: dict) -> list[str]:
    """The ``_week_is_clean`` conditions a week-quality row breaks, by name."""
    from tests.models.test_detection_accuracy_tenant import _MAX_FLAT_RUN, _ROWS_PER_WEEK

    failed = []
    if row["rows"] != _ROWS_PER_WEEK:
        failed.append(f"rows = {row['rows']} (expected {_ROWS_PER_WEEK})")
    for key in ("irregular_steps", "nan_cells", "humidity_saturated_rows"):
        if row[key] != 0:
            failed.append(f"{key} = {row[key]}")
    for key in [k for k in row if k.endswith("_oob_rows")]:
        if row[key] != 0:
            failed.append(f"{key} = {row[key]}")
    for key in [k for k in row if k.endswith("_longest_flat_run")]:
        if row[key] >= _MAX_FLAT_RUN:
            failed.append(f"{key} = {row[key]} (limit < {_MAX_FLAT_RUN})")
    return failed


def _week_quality_lines(rows: list[dict]) -> list[str]:
    if not rows:
        return ["Week quality not measured in this run.", ""]
    keys = [k for k in rows[0] if k not in ("week", "split", "clean")]
    lines = [
        "| week | split | clean | " + " | ".join(keys) + " |",
        "|---|---|---|" + "---|" * len(keys),
    ]
    for r in rows:
        lines.append(f"| {r['week']} | {r['split']} | {'yes' if r['clean'] else '**no**'} | "
                     + " | ".join(str(r[k]) for k in keys) + " |")
    failing = [r for r in rows if not r["clean"]]
    lines.append("")
    lines.append(f"Weeks failing `_week_is_clean`: {len(failing)} of {len(rows)}. "
                 "The list of 25 weeks is kept as ADR-016 A.1 defines it.")
    for r in failing:
        lines.append(f"- week {r['week']} ({r['split']}): fails on {', '.join(failed_criteria(r))}")
    lines.append("")
    return lines


def render_markdown(report: dict) -> str:
    meta = report.get("meta", {})
    check = report.get("production_path_check")
    lines = [
        "# Baseline: today's rules on the injection harness (ADR-029 §3.3, RR-2)",
        "",
        f"- Commit of the run: `{meta.get('commit', '?')}` ({meta.get('commit_date', '?')}); "
        f"tracked changes at run: {meta.get('tracked_changes_at_run', '?')}",
        f"- Run started: {meta.get('run_started_utc', '?')}; duration {meta.get('duration_seconds', '?')} s; "
        f"runs: {report.get('runs', '?')} (one clean, one per variant, sequential)",
        f"- Detector: `{report['detector']}` = `run_cold_run_upload`, `CSVAdapter`, `BATCH_PROFILE`, "
        "constant-score LSTM stand-in (score only since ADR-014 B9); seed "
        f"{report['seed']}",
        f"- Corpus: tenant year, {meta.get('tenant_rows', '?')} rows, sha256 `{meta.get('tenant_sha256', '?')}`. "
        "Read in place, never copied.",
        f"- Weeks: test {', '.join(map(str, CLEAN_WEEKS_TEST))}; "
        f"calibration {', '.join(map(str, CLEAN_WEEKS_CALIBRATION))}. Two events per week (day 3, day 5): "
        "24 test and 26 calibration events per variant.",
    ]
    if check is not None:
        lines.append(
            f"- Production-path check: upload of the tenant file in place gives {check['original_file_alerts']} "
            f"rule alerts, the harness's clean run {check['harness_clean_alerts']}; identical: "
            f"**{check['identical']}**."
        )
    lines += [
        "",
        "A recall near its clean coincidence is not a detection (ADR-016 A.1). Decisions read the test weeks; "
        "calibration weeks are shown beside them.",
        "",
        "## Recall and clean coincidence per family",
        "",
    ]
    for family, variants in report["families"].items():
        lines += _family_table(family, variants)
    lines += ["## Alert budget (clean run, episodes per clean week by episode start)", ""]
    lines += _budget_lines(report["budget"])
    clean = report.get("clean_run")
    if clean:
        lines.append(f"Clean-run rule alerts: {clean['alerts']} — "
                     + ", ".join(f"{k} {v}" for k, v in clean["alerts_by_detector_channel"].items()))
        lines.append("")
    lines += _c3_lines(report)
    lines += ["## Week quality (`_week_quality`, `_week_is_clean`)", ""]
    lines += _week_quality_lines(report.get("week_quality", []))
    return "\n".join(lines).rstrip() + "\n"


def write_outputs(report: dict, out: Path) -> tuple[Path, Path]:
    report = {k: v for k, v in report.items() if not k.startswith("_")}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(render_markdown(report), encoding="utf-8")
    return out, md


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="JSON report path; the .md goes beside it")
    parser.add_argument("--only", action="append", help="family or family:variant (repeatable)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-path-check", action="store_true", help="skip the production-path check")
    args = parser.parse_args(argv)

    raw_path = os.environ.get(TENANT_CSV_ENV_VAR)
    if not raw_path or not Path(raw_path).expanduser().is_file():
        print(f"{TENANT_CSV_ENV_VAR} is unset or not a file: no tenant corpus, no figures.", file=sys.stderr)
        return 2
    tenant_csv = Path(raw_path).expanduser()
    families = parse_only(args.only)

    from tests.models.test_detection_accuracy import _load_csv
    from tests.research.baseline.rules_upload import RulesUploadDetector
    from tests.research.injection.corpus import read_raw_csv

    meta = run_metadata()
    started = time.monotonic()
    raw_frame = read_raw_csv(tenant_csv)
    meta["tenant_rows"] = int(len(raw_frame))
    meta["tenant_sha256"] = _sha256(tenant_csv)

    report = build_report(RulesUploadDetector(), raw_frame, families, seed=args.seed)
    a1_run = [f for f, v in _variants(families) if f in A1_FAMILIES and v == "default"]
    if a1_run:
        report["a1_day_offset_probe"] = a1_day_offset_probe(
            RulesUploadDetector(), raw_frame, report["_clean_alerts"], a1_run, seed=args.seed
        )
    if not args.no_path_check:
        report["production_path_check"] = production_path_check(tenant_csv, report["_clean_alerts"])
    report["week_quality"] = week_quality_table(_load_csv(tenant_csv))
    meta["duration_seconds"] = round(time.monotonic() - started, 1)
    report["meta"] = meta
    json_path, md_path = write_outputs(report, args.out)
    print(f"[run_baseline] wrote {json_path} and {md_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
