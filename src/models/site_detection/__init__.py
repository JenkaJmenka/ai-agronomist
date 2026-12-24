"""Site detectors on stored readings (ADR-030).

Detector protocol, channel binding, selection by role/quantity/status, alert
budget helpers and the detector registry. Imports nothing from ``src.api``,
``src.db``, ``src.live`` or ``src.vendors`` and reads no clock.
"""

from src.models.site_detection.contracts import (
    STATES,
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    SiteDetector,
    assert_json_value,
    assert_params_value,
)
from src.models.site_detection.registry import registered_detectors

__all__ = [
    "STATES",
    "Bound",
    "ChannelBinding",
    "Episode",
    "Inactive",
    "SiteDetector",
    "assert_json_value",
    "assert_params_value",
    "registered_detectors",
]
