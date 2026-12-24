"""Greenhouse plausibility limits of the live tick and the API run.

ADR-101 section 11.5.6: the CO2 and temperature limits checked as one function
of their own, so that rules 3 and 4 of the old physics validator can be removed
without losing their alarms. The outcome is the same as those rules:

* CO2 first (rule 3 stood before rule 4), judged on the plain window mean;
  a NaN in the column gives a NaN mean and therefore no verdict.
* Temperature (rule 4) on any single reading; a NaN reading is not outside.
* Strict comparisons: a value exactly on a limit is inside.
* A window that is not 2-D or has fewer than four columns gets no verdict.

The limits are read from ``config.PLAUSIBILITY_LIMITS`` and from nowhere else.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from src.config import PLAUSIBILITY_LIMITS

# Reason strings of rules 3 and 4; the pipeline maps them to a fault type.
CO2_OUT_OF_RANGE: str = "co2_out_of_range"
TEMPERATURE_OUT_OF_RANGE: str = "temperature_out_of_range"

# Column indices of the physical-unit window [temperature, humidity, co2, light].
_TEMPERATURE_COL: int = 0
_CO2_COL: int = 2
_N_COLUMNS: int = 4


def check_physical_limits(window: np.ndarray) -> Optional[str]:
    """Check a window against the greenhouse plausibility limits.

    Limits of the live tick and the API run, with the same outcome as rules 3
    and 4 of the old physics validator (ADR-101 section 11.5.6).

    Args:
        window: Array of shape ``(seq_len, 4)`` in physical units, columns
            ``[temperature, humidity, co2, light]``.

    Returns:
        ``CO2_OUT_OF_RANGE`` when the CO2 window mean lies strictly outside
        ``PLAUSIBILITY_LIMITS["co2"]``; else ``TEMPERATURE_OUT_OF_RANGE`` when
        any temperature reading lies strictly outside
        ``PLAUSIBILITY_LIMITS["temperature"]``; else ``None`` (also for a
        window of the wrong shape).
    """
    if window.ndim != 2 or window.shape[1] < _N_COLUMNS:
        return None

    co2_low, co2_high = PLAUSIBILITY_LIMITS["co2"]
    co2_mean = float(np.mean(window[:, _CO2_COL]))
    if co2_mean < co2_low or co2_mean > co2_high:
        return CO2_OUT_OF_RANGE

    temp_low, temp_high = PLAUSIBILITY_LIMITS["temperature"]
    temperature = window[:, _TEMPERATURE_COL]
    if np.any(temperature < temp_low) or np.any(temperature > temp_high):
        return TEMPERATURE_OUT_OF_RANGE

    return None
