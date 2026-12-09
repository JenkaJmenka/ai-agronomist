"""The Detector protocol and ``evaluate`` (ADR-029 §3.2).

``evaluate`` runs a detector once on the clean raw frame and once per family
variant on the injected frame, and returns one JSON-serialisable report. The
report holds counts, rates, intervals and delays only — never a reading value
and never an event's timestamps — so it can be committed or pasted without
leaking customer data.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Protocol, runtime_checkable

import pandas as pd

from tests.research.injection.faults import (
    FAMILIES,
    FaultEvent,
    inject,
    schedule_events,
)
from tests.research.injection.metrics import (
    Alert,
    budget,
    recall_and_coincidence,
    wilson_interval,
)
from tests.research.injection.weeks import (
    CLEAN_WEEKS,
    CLEAN_WEEKS_CALIBRATION,
    CLEAN_WEEKS_TEST,
)

SPLITS: dict[str, tuple[int, ...]] = {
    "calibration": CLEAN_WEEKS_CALIBRATION,
    "test": CLEAN_WEEKS_TEST,
}


@runtime_checkable
class Detector(Protocol):
    name: str

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        ...


def _variants(families: Iterable) -> list[tuple[str, str]]:
    """Family names expand to all their variants; ``(family, variant)`` pairs are kept."""
    out: list[tuple[str, str]] = []
    for item in families:
        if isinstance(item, str):
            out.extend((item, v) for v in FAMILIES[item])
        else:
            family, variant = item
            FAMILIES[family][variant]  # KeyError on an unknown pair
            out.append((family, variant))
    return out


def _split_block(events: Sequence[FaultEvent], weakened: int, fault_alerts, clean_alerts) -> dict:
    r = recall_and_coincidence(events, fault_alerts, clean_alerts)
    n = r.events

    def rate(k: int) -> float | None:
        return k / n if n else None

    return {
        "events": n,
        "hits": r.hits,
        "any_channel_hits": r.any_channel_hits,
        "clean_coincidence": r.clean_hits,
        "clean_any_channel_coincidence": r.clean_any_channel_hits,
        "recall": rate(r.hits),
        "any_channel_recall": rate(r.any_channel_hits),
        "clean_coincidence_rate": rate(r.clean_hits),
        "recall_wilson95": list(wilson_interval(r.hits, n)),
        "clean_coincidence_wilson95": list(wilson_interval(r.clean_hits, n)),
        "weakened_events": weakened,
        "median_delay_minutes": r.median_delay_minutes,
    }


def evaluate(detector: Detector, raw_frame: pd.DataFrame, families: Iterable, *, seed: int = 0) -> dict:
    """Recall, clean coincidence and budget of ``detector`` on ``raw_frame``.

    Events whose window holds no sample of the frame are left out of the counts
    and reported as ``events_outside_frame``.
    """
    clean_alerts = list(detector.alerts(raw_frame))
    variants: dict[str, dict[str, dict]] = {}
    for family, variant in _variants(families):
        scheduled = schedule_events(family, variant)
        edited, report = inject(raw_frame, scheduled, seed=seed)
        fault_alerts = list(detector.alerts(edited))
        kept = [r for r in report.events if r.samples > 0]
        block: dict[str, object] = {
            "events_scheduled": len(scheduled),
            "events_outside_frame": len(scheduled) - len(kept),
            "clipped_samples": sum(r.clipped for r in kept),
        }
        for split, weeks in (*SPLITS.items(), ("all", CLEAN_WEEKS)):
            in_split = [r for r in kept if r.event.week in weeks]
            block[split] = _split_block(
                [r.event for r in in_split],
                sum(r.weakened for r in in_split),
                fault_alerts,
                clean_alerts,
            )
        variants.setdefault(family, {})[variant] = block

    return {
        "detector": detector.name,
        "seed": int(seed),
        "families": variants,
        "budget": {split: budget(clean_alerts, weeks) for split, weeks in
                   (*SPLITS.items(), ("all", CLEAN_WEEKS))},
    }
