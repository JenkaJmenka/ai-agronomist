"""Crop-assumption declarations of the site detector kinds (ADR-107 D6; task RP-1).

``site_context.assumes_crop(detector, bound, context, episode)`` is True only
when the kind's class attribute ``declares_crop_assumption`` is exactly True
and its own ``assumes_crop`` returns exactly True.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd

from src.models.site_detection import stuck_tolerant
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, RegimePeriod
from src.models.site_detection.pair_checks import AirCanopyPairCheck, PsychrometricPairCheck, RedundantPairCheck
from src.models.site_detection.registry import registered_detectors
from src.models.site_detection.site_context import assumes_crop, build_site_context
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

T0 = pd.Timestamp("2026-11-15 03:00", tz="UTC")


def _binding(key: str, quantity: str, unit: str = "degC", role: str = "indoor_sensor") -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status="measured")


BINDINGS = [
    _binding("air", "air_temperature"),
    _binding("canopy", "canopy_temperature"),
    _binding("rh", "relative_humidity", unit="%"),
    _binding("air2", "air_temperature"),
    _binding("vpd", "humidity_deficit", unit="g/m3"),
    _binding("rh_frac", "relative_humidity", unit="fraction"),
]
CONTEXT = build_site_context(
    None, BINDINGS, regime_periods=[RegimePeriod("p", "empty", pd.Timestamp("2026-11-01", tz="UTC"), None)]
)


def _episode(channels, evidence=None) -> Episode:
    return Episode(
        channel=channels[0], channels=tuple(channels), onset=T0, detected=T0, end=None, ongoing=True,
        evidence=dict(evidence or {}),
    )


def test_air_canopy_pair_check_assumes_a_crop():
    det = AirCanopyPairCheck()
    assert type(det).declares_crop_assumption is True
    bound = Bound("pair_air_canopy", ("air", "canopy"))
    episode = _episode(("air", "canopy"), {"verdict": "pair"})
    assert assumes_crop(det, bound, CONTEXT, episode) is True
    # Also without a context: the declaration is per episode, not per regime.
    assert assumes_crop(det, bound, None, episode) is True
    # The registered instance is the declaring kind.
    registered = {d.detector_id: d for d in registered_detectors()}
    assert assumes_crop(registered["pair_air_canopy"], bound, CONTEXT, episode) is True


def test_other_pair_checks_do_not():
    cases = [
        (PsychrometricPairCheck(), Bound("pair_psychrometric", ("air", "rh")), ("air", "rh")),
        (RedundantPairCheck(), Bound("pair_redundant", ("air", "air2")), ("air", "air2")),
    ]
    for det, bound, channels in cases:
        assert getattr(det, "declares_crop_assumption", False) is not True, det.detector_id
        assert assumes_crop(det, bound, CONTEXT, _episode(channels, {"verdict": "pair"})) is False, det.detector_id
    # The new kind reports activity, it assumes no crop.
    registered = {d.detector_id: d for d in registered_detectors()}
    activity = registered["activity_in_empty_house"]
    bound = Bound("pipe:pipe", ("pipe",), ("air",))
    assert assumes_crop(activity, bound, CONTEXT, _episode(("pipe",))) is False


def test_a_mock_detector_never_assumes_a_crop():
    mock = MagicMock()
    mock.assumes_crop.return_value = True
    bound = Bound("pair_air_canopy", ("air", "canopy"))
    episode = _episode(("air", "canopy"))
    # A MagicMock attribute is a MagicMock, not True: the identity check rejects it.
    assert assumes_crop(mock, bound, CONTEXT, episode) is False
    mock.assumes_crop.assert_not_called()

    # Declared, but the kind's answer is truthy without being True: still False.
    class Truthy:
        declares_crop_assumption = True

        def assumes_crop(self, bound, context, episode):
            return 1

    assert assumes_crop(Truthy(), bound, CONTEXT, episode) is False

    # Declared and exactly True: True (so the two checks above can fail).
    class Declared(Truthy):
        def assumes_crop(self, bound, context, episode):
            return True

    assert assumes_crop(Declared(), bound, CONTEXT, episode) is True


# --- stuck_tolerant (ADR-107 D6, ADR-108 D1) ------------------------------------------------


def _stuck(key: str, evidence) -> tuple:
    return Bound(key, (key,)), _episode((key,), evidence)


def _stuck_evidence(frozen_level, dwell_width, tolerance=0.05):
    ev = {"frozen_level": frozen_level, "spread": 0.0, "tolerance": tolerance, "min_hours": 3.0}
    if dwell_width is not None:
        ev["dwell_width"] = dwell_width
    return ev


def test_stuck_tolerant_assumes_a_crop_only_for_humidity_at_the_saturation_limit(monkeypatch):
    det = StuckTolerantDetector()
    assert type(det).declares_crop_assumption is True
    # Relative humidity frozen at 100 % and within dwell_width of it (the zone edge is inclusive).
    for frozen in (100.0, 99.9, 99.75):
        bound, episode = _stuck("rh", _stuck_evidence(frozen, 0.25))
        assert assumes_crop(det, bound, CONTEXT, episode) is True, frozen
    # Humidity deficit rests at its lower limit 0.
    bound, episode = _stuck("vpd", _stuck_evidence(0.1, 0.2))
    assert assumes_crop(det, bound, CONTEXT, episode) is True
    # The registered instance answers the same.
    registered = {d.detector_id: d for d in registered_detectors()}
    bound, episode = _stuck("rh", _stuck_evidence(100.0, 0.25))
    assert assumes_crop(registered["stuck_tolerant"], bound, CONTEXT, episode) is True
    # Without context, the binding is unknown: False.
    assert assumes_crop(det, bound, None, episode) is False
    # A relative humidity in another unit has no saturation level: False.
    bound_frac, episode_frac = _stuck("rh_frac", _stuck_evidence(100.0, 0.25))
    assert assumes_crop(det, bound_frac, CONTEXT, episode_frac) is False
    # Missing or non-finite evidence (an episode stored before dwell_width joined it): False.
    for evidence in (
        _stuck_evidence(100.0, None),
        _stuck_evidence(100.0, float("nan")),
        _stuck_evidence(float("nan"), 0.25),
        {"dwell_width": 0.25},
    ):
        bound, episode = _stuck("rh", evidence)
        assert assumes_crop(det, bound, CONTEXT, episode) is False, evidence
    # The quantity list is read at call time: without humidity in it, no crop is assumed.
    monkeypatch.setattr(stuck_tolerant, "SITE_LIMIT_REST_WITHOUT_EXPLANATION", ("humidity_deficit",))
    bound, episode = _stuck("rh", _stuck_evidence(100.0, 0.25))
    assert assumes_crop(det, bound, CONTEXT, episode) is False


def test_stuck_tolerant_does_not_for_an_air_temperature_binding():
    det = StuckTolerantDetector()
    # Any level, even one that would sit at a humidity limit: the binding quantity decides.
    for frozen in (100.0, 0.0, 21.5):
        bound, episode = _stuck("air", _stuck_evidence(frozen, 0.25))
        assert assumes_crop(det, bound, CONTEXT, episode) is False, frozen
    # A channel that has no binding in the context.
    bound, episode = _stuck("unknown", _stuck_evidence(100.0, 0.25))
    assert assumes_crop(det, bound, CONTEXT, episode) is False


def test_stuck_tolerant_does_not_for_humidity_frozen_away_from_the_limit():
    det = StuckTolerantDetector()
    # Just outside the zone and far from it.
    for frozen in (99.7, 97.0, 60.0):
        bound, episode = _stuck("rh", _stuck_evidence(frozen, 0.25))
        assert assumes_crop(det, bound, CONTEXT, episode) is False, frozen
    # tolerance is never the width: a wide tolerance does not widen the zone.
    bound, episode = _stuck("rh", _stuck_evidence(97.0, 0.25, tolerance=5.0))
    assert assumes_crop(det, bound, CONTEXT, episode) is False
    # Humidity deficit away from 0.
    bound, episode = _stuck("vpd", _stuck_evidence(3.0, 0.2))
    assert assumes_crop(det, bound, CONTEXT, episode) is False
