"""The alerting switch matches the recorded gates (ADR-030 §9.1, §12; PR-16).

``SITE_DETECTOR_ALERTING_ENABLED`` may hold True only for the detector ids a
``go`` row of the ADR-030 gate table names in its "Alerting go for detector ids
... only" clause: ``PR-G3`` (stuck and pair kinds) and, once it is ``go``,
``PR-G4`` (``relation_residual``). Every gate is parsed the same way; a ``go``
row without the clause fails the test (ADR-044 §2, note 2). An id switched on
by another record is listed in ``RECORDED_OUTSIDE_GATES`` with that record
(``activity_in_empty_house``: ADR-107 D8; ``setpoint_not_reached`` and
``pinned_at_limit``: ADR-101 section 11.10, Eugene, 2026-12-28).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.models.site_detection.registry import registered_detectors

ADR_PATH = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "ADR-030-detection-product-plan.md"

# Ids switched on by a record outside the ADR-030 gate table, with the record.
# ADR-107 D8: the gate of activity_in_empty_house is the user's own mark (the
# kind fires only inside periods a user declared empty). A new id needs its own
# record named here. ADR-101 section 11.10: Eugene typed the gate on 2026-12-28
# for setpoint_not_reached and pinned_at_limit only (shown in the episode list).
RECORDED_OUTSIDE_GATES: dict[str, str] = {
    "activity_in_empty_house": "ADR-107 D8",
    "setpoint_not_reached": "ADR-101 section 11.10 (Eugene, 2026-12-28)",
    "pinned_at_limit": "ADR-101 section 11.10 (Eugene, 2026-12-28)",
}

# "Alerting go for detector ids `a` and `b` only" - the approved ids of a gate row, for every gate.
_GO_CLAUSE = re.compile(r"Alerting go for detector ids (?P<ids>.*?) only", re.IGNORECASE)
_BACKTICKED = re.compile(r"`([a-z][a-z0-9_]*)`")


def _gate_rows() -> dict[str, list[str]]:
    """Gate-table rows keyed by gate id: [status, by, note] (stripped cells)."""
    rows: dict[str, list[str]] = {}
    for line in ADR_PATH.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        # Gate table rows: | PR-Gn | status | by | note |  (status is go/open/...)
        # A row whose decision is spelled any other way is dropped on purpose: the
        # `"PR-G3" in rows and "PR-G4" in rows` assertion then fails with the list of
        # rows (loud, not silent). The filter also keeps out the later ADR-030 tables
        # whose rows start with a gate id (ADR-044 section 2, note 3).
        if len(cells) >= 4 and re.fullmatch(r"PR-G\d+", cells[0]) and cells[1] in {"go", "open", "no-go", "no go"}:
            rows.setdefault(cells[0], [cells[1], cells[2], "|".join(cells[3:])])
    return rows


def _approved_ids(gate: str, note: str) -> set[str]:
    match = _GO_CLAUSE.search(note)
    if match:
        return set(_BACKTICKED.findall(match.group("ids")))
    raise AssertionError(f"{gate} is go but its note names no 'Alerting go for detector ids ... only' clause")


def test_enabled_ids_equal_the_gate_record() -> None:
    rows = _gate_rows()
    assert "PR-G3" in rows and "PR-G4" in rows, sorted(rows)

    status_g3, by_g3, note_g3 = rows["PR-G3"]
    assert status_g3 == "go"
    assert re.fullmatch(r"Eugene, 20\d{2}-\d{2}-\d{2}", by_g3), by_g3

    expected = _approved_ids("PR-G3", note_g3)
    # Sentinel: pins what the parser returns for the PR-G3 row as recorded on
    # 2026-12-10, so a parser regression cannot pass together with a matching
    # config. An amendment of the PR-G3 row needs this line edited in the same change.
    assert expected == {"stuck_tolerant", "pair_air_canopy"}, expected

    status_g4, _, note_g4 = rows["PR-G4"]
    if status_g4 == "go":
        expected |= _approved_ids("PR-G4", note_g4)

    expected |= set(RECORDED_OUTSIDE_GATES)

    enabled = {k for k, v in SITE_DETECTOR_ALERTING_ENABLED.items() if v is True}
    assert enabled == expected

    registered = {d.detector_id for d in registered_detectors()}
    assert registered, "no registered detectors"
    assert registered <= set(SITE_DETECTOR_ALERTING_ENABLED), registered - set(SITE_DETECTOR_ALERTING_ENABLED)


def test_switch_values_are_plain_bools() -> None:
    assert all(type(v) is bool for v in SITE_DETECTOR_ALERTING_ENABLED.values())


def test_go_row_without_ids_clause_is_rejected_for_every_gate() -> None:
    for gate in ("PR-G3", "PR-G4"):
        with pytest.raises(AssertionError, match=gate):
            _approved_ids(gate, "Alerting for `relation_residual`")


def test_ids_clause_is_parsed_the_same_for_every_gate() -> None:
    one_id = (
        "Alerting go for detector ids `relation_residual` only. "
        "Shadow output of `stuck_tolerant` was reviewed."
    )
    two_ids = (
        "Alerting go for detector ids `stuck_tolerant` and `pair_air_canopy` only; "
        "`pair_redundant` stays shadow."
    )
    for gate in ("PR-G3", "PR-G4"):
        assert _approved_ids(gate, one_id) == {"relation_residual"}
        assert _approved_ids(gate, two_ids) == {"stuck_tolerant", "pair_air_canopy"}
