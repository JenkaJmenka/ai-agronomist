"""Crop-assumption declarations of the site detector kinds (ADR-102 D6; task RP-1).

``site_context.assumes_crop(detector, bound, context, episode)`` is True only
when the kind's class attribute ``declares_crop_assumption`` is exactly True
and its own ``assumes_crop`` returns exactly True.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd

from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, RegimePeriod
from src.models.site_detection.pair_checks import AirCanopyPairCheck, PsychrometricPairCheck, RedundantPairCheck
from src.models.site_detection.registry import registered_detectors
from src.models.site_detection.site_context import assumes_crop, build_site_context

T0 = pd.Timestamp("2026-11-15 03:00", tz="UTC")


def _binding(key: str, quantity: str, unit: str = "degC", role: str = "indoor_sensor") -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status="measured")


BINDINGS = [
    _binding("air", "air_temperature"),
    _binding("canopy", "canopy_temperature"),
    _binding("rh", "relative_humidity", unit="%"),
    _binding("air2", "air_temperature"),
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
