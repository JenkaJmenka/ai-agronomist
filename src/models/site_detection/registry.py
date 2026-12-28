"""Registry of site detector kinds (ADR-030 §4).

A new kind is one file in this package plus one line in ``_DETECTORS``. Each
kind's alerting switch lives in ``SITE_DETECTOR_ALERTING_ENABLED``
(src/config.py), added with False by the kind's own task.
"""

from __future__ import annotations

from typing import Tuple

from src.models.site_detection.contracts import SiteDetector
from src.models.site_detection.pair_checks import AirCanopyPairCheck, PsychrometricPairCheck, RedundantPairCheck
from src.models.site_detection.pinned_at_limit import PinnedAtLimitCheck
from src.models.site_detection.regime_activity import RegimeActivityDetector
from src.models.site_detection.setpoint_check import SetpointNotReachedCheck
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

_DETECTORS: Tuple[SiteDetector, ...] = (
    StuckTolerantDetector(),
    PsychrometricPairCheck(),
    AirCanopyPairCheck(),
    RedundantPairCheck(),
    RegimeActivityDetector(),
    SetpointNotReachedCheck(),
    PinnedAtLimitCheck(),
)


def registered_detectors() -> Tuple[SiteDetector, ...]:
    """The registered detector kinds, in registration order."""
    return _DETECTORS
