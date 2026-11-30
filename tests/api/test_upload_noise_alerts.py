"""Upload noise alerts (B7 noise window rule, user decision 2026-11-30).

The precedence rule on one row: stuck_fault (urgent), out_of_bounds and MAD
spike win over noise; a noise-only row is labelled with the shared precedence
table's "noise" fault type on both the write-time and read-time maps.
"""

from __future__ import annotations

from src.api.schemas.sensor_data import UploadHighAnomalyDetail
from src.api.services.cold_run_upload import build_trigger_data_by_timestamp
from src.api.services.fault_classification import _fault_type_from_detector
from src.models.scoring import BATCH_PROFILE
from src.models.scoring.labels import legacy_upload_fault_label
from src.models.scoring.precedence import RULE_VOTE_PROFILES

_TS = "2026-07-01T12:00:00+00:00"


def _hit(detector: str, column: str, severity: str) -> UploadHighAnomalyDetail:
    return UploadHighAnomalyDetail(
        score=1.0, timestamp=_TS, detector=detector, column=column, severity=severity,
    )


def test_noise_loses_the_row_to_stuck_oob_and_spike_and_labels_accuracy_decline() -> None:
    """Trigger attribution on a shared row, and the noise label on its own."""
    # "humidity" sorts before "temperature": the column tiebreak would pick
    # the noise hit if precedence did not decide first.
    noise = _hit("noise", "temperature", "high")
    winners = {
        "stuck_fault": _hit("stuck_fault", "humidity", "urgent"),
        "out_of_bounds": _hit("out_of_bounds", "humidity", "high"),
        "spike_mad": _hit("spike_mad", "humidity", "high"),
    }
    for name, winner in winners.items():
        for order in ([noise, winner], [winner, noise]):
            trigger = build_trigger_data_by_timestamp(order)
            assert [t["detector"] for t in trigger.values()] == [name], name

    alone = build_trigger_data_by_timestamp([noise])
    (only,) = alone.values()
    assert only["detector"] == "noise"
    expected = RULE_VOTE_PROFILES["noise"]["fault_type"]
    assert expected == "accuracy_decline"
    assert legacy_upload_fault_label("noise", BATCH_PROFILE) == expected
    assert _fault_type_from_detector("noise") == expected
