"""Site-detector ids and fixed rule-hit reasoning for F1 (ADR-056 D3-D5).

No DB, no I/O. The id sets are read from the site-detector registry at import
time (src/models/site_detection/registry.py), never copied as literals. The
reasoning texts are fixed templates whose only slot is the detector id token:
no number ever enters them (ADR-018 §4.3).
"""
from __future__ import annotations

from src.models.site_detection.registry import registered_detectors

SITE_DETECTOR_IDS: frozenset[str] = frozenset(d.detector_id for d in registered_detectors())
PAIR_CHECK_IDS: frozenset[str] = frozenset(i for i in SITE_DETECTOR_IDS if i.startswith("pair_"))

PAIR_CHECK_REASONING = "two readings differ, the check cannot say which probe is wrong"
PAIR_NIGHT_NOTE = "This check still raises many false episodes at night."
PAIR_ALLOWED_CAUSES: frozenset[str] = frozenset({"sensor_fault", "external_weather", "other_unlisted"})

_NIGHT_NOTE_IDS: frozenset[str] = frozenset({"pair_air_canopy"})


def reasoning_for(detector_id: str) -> str:
    """The RuleHit reasoning for one detector id (fixed template, id slot only)."""
    if detector_id in PAIR_CHECK_IDS:
        text = f"Pair check {detector_id}: {PAIR_CHECK_REASONING}."
        if detector_id in _NIGHT_NOTE_IDS:
            text += " " + PAIR_NIGHT_NOTE
        return text
    return f"Detector {detector_id} contributed to this episode"
