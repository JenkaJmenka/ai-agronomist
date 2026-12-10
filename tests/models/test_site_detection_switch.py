"""The alerting switch matches the recorded gates (ADR-030 §9.1, §12; PR-16).

``SITE_DETECTOR_ALERTING_ENABLED`` may hold True only for the detector ids a
``go`` row of the ADR-030 gate table names: ``PR-G3`` (stuck and pair kinds)
and, once it is ``go``, ``PR-G4`` (``relation_residual``).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Set

from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.models.site_detection.registry import registered_detectors

ADR_PATH = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "ADR-030-detection-product-plan.md"

# "Alerting go for detector ids `a` and `b` only" - the approved ids of a gate row.
_GO_CLAUSE = re.compile(r"Alerting go for detector ids (?P<ids>.*?) only", re.IGNORECASE)
_BACKTICKED = re.compile(r"`([a-z][a-z0-9_]*)`")


def _gate_rows() -> Dict[str, List[str]]:
    """Gate-table rows keyed by gate id: [status, by, note] (stripped cells)."""
    rows: Dict[str, List[str]] = {}
    for line in ADR_PATH.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        # Gate table rows: | PR-Gn | status | by | note |  (status is go/open/...)
        if len(cells) >= 4 and re.fullmatch(r"PR-G\d+", cells[0]) and cells[1] in {"go", "open", "no-go", "no go"}:
            rows.setdefault(cells[0], [cells[1], cells[2], "|".join(cells[3:])])
    return rows


def _approved_ids(gate: str, note: str) -> Set[str]:
    match = _GO_CLAUSE.search(note)
    if match:
        return set(_BACKTICKED.findall(match.group("ids")))
    if gate == "PR-G4":
        # PR-G4 is the gate for relation_residual alone (ADR-030 §12).
        return {"relation_residual"}
    raise AssertionError(f"{gate} is go but its note names no 'Alerting go for detector ids ... only' clause")


def test_enabled_ids_equal_the_gate_record() -> None:
    rows = _gate_rows()
    assert "PR-G3" in rows and "PR-G4" in rows, sorted(rows)

    status_g3, by_g3, note_g3 = rows["PR-G3"]
    assert status_g3 == "go"
    assert re.fullmatch(r"Eugene, 20\d{2}-\d{2}-\d{2}", by_g3), by_g3

    expected = _approved_ids("PR-G3", note_g3)
    assert expected == {"stuck_tolerant", "pair_air_canopy"}, expected

    status_g4, _, note_g4 = rows["PR-G4"]
    if status_g4 == "go":
        expected |= _approved_ids("PR-G4", note_g4)
    else:
        assert SITE_DETECTOR_ALERTING_ENABLED.get("relation_residual", False) is False

    enabled = {k for k, v in SITE_DETECTOR_ALERTING_ENABLED.items() if v is True}
    assert enabled == expected

    registered = {d.detector_id for d in registered_detectors()}
    assert registered, "no registered detectors"
    assert registered <= set(SITE_DETECTOR_ALERTING_ENABLED), registered - set(SITE_DETECTOR_ALERTING_ENABLED)


def test_switch_values_are_plain_bools() -> None:
    assert all(type(v) is bool for v in SITE_DETECTOR_ALERTING_ENABLED.values())
