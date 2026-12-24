"""
Physics-informed validation layer for greenhouse anomaly detection.

Two confirmation rules, no suppression:

1. Psychrometric impossibility: temperature and humidity both rise fast
   in the same window.
2. Nocturnal light: light above the threshold at a local night hour.

The validator never suppresses a window. The CO2 and temperature
plausibility limits are checked by ``src/models/physical_limits.py`` and
the hardware limits by ``OutOfBoundsDetector`` (ADR-101 sections 6 R11
and 11.5.6).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of physics-based anomaly validation.

    Attributes:
        suppressed: True if the anomaly should be discarded
            (physically explained, not a real fault).
        confirmed: True if the anomaly is confirmed by physics rules
            (bypass ensemble, mark as anomaly directly).
        reason: Short machine-readable tag describing the rule that
            fired (empty string when no rule matched).
    """

    suppressed: bool
    confirmed: bool
    reason: str


# Temperature trend threshold (deg C per timestep) for psychrometric rule.
_TEMP_TREND_THRESHOLD: float = 0.5

# Humidity trend threshold (% per timestep) for psychrometric rule.
_HUM_TREND_THRESHOLD: float = 1.0

# Light intensity threshold (lux) for nocturnal-light rule.
_NOCTURNAL_LIGHT_THRESHOLD: float = 50.0

# Hours (UTC) considered "night" for the nocturnal-light rule.
_NIGHT_HOURS: set[int] = {22, 23, 0, 1, 2, 3, 4}


class PhysicsValidator:
    """Stateless physics-rule engine for greenhouse sensor sequences.

    All rules operate on denormalized (physical-unit) sensor values.
    Column order: ``[temperature, humidity, co2, light]``.
    """

    @staticmethod
    def validate(
        sequence: np.ndarray,
        timestamp: datetime,
        utc_offset_hours: int = 0,
    ) -> ValidationResult:
        """Apply physics rules to a sensor sequence.

        Two confirmation rules are evaluated in order; the first match
        wins. No rule suppresses: ``suppressed`` is always False. CO2
        and temperature limits are not checked here; see
        ``src/models/physical_limits.py`` and ``OutOfBoundsDetector``.

        Args:
            sequence: Array of shape ``(seq_len, 4)`` in physical units.
            timestamp: Observation timestamp (used for time-of-day rules).
            utc_offset_hours: Offset from UTC for the greenhouse location.
                Defaults to 0 (UTC).  E.g. pass ``-5`` for US Eastern,
                ``+2`` for Eastern European time.

        Returns:
            A ``ValidationResult`` indicating whether the anomaly is
            confirmed or unclassified.
        """
        if sequence.ndim != 2 or sequence.shape[1] < 4:
            return ValidationResult(
                suppressed=False, confirmed=False, reason=""
            )

        # Rule 1: Psychrometric impossibility
        temp_diff = np.diff(sequence[:, 0])
        hum_diff = np.diff(sequence[:, 1])
        temp_trend = float(np.mean(temp_diff))
        hum_trend = float(np.mean(hum_diff))

        if temp_trend > _TEMP_TREND_THRESHOLD and hum_trend > _HUM_TREND_THRESHOLD:
            return ValidationResult(
                suppressed=False,
                confirmed=True,
                reason="psychrometric_impossibility",
            )

        # Rule 2: Nocturnal light (timezone-aware)
        local_hour = (timestamp.hour + utc_offset_hours) % 24
        max_light = float(np.max(sequence[:, 3]))

        if max_light > _NOCTURNAL_LIGHT_THRESHOLD and local_hour in _NIGHT_HOURS:
            return ValidationResult(
                suppressed=False,
                confirmed=True,
                reason="nocturnal_light",
            )

        # No rule matched
        return ValidationResult(
            suppressed=False, confirmed=False, reason=""
        )
