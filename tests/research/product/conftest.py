"""Synthetic multi-week frames in the RR-1 raw format for the product harness tests. No tenant data."""

from __future__ import annotations

import numpy as np
import pandas as pd

from tests.research.injection.conftest import TEMP_COL, synthetic_frame

PLANT_COL = "Measured Plant Temp (°C) [connext2:Compartment 1]"
PIPE_COL = "Measured Pipe 1 Temp (°C) [connext2:Compartment 1]"

# Calibration weeks 0, 1, 4, 5 (>= SITE_DETECTOR_MIN_CLEAN_WEEKS), week 2 (in
# no list: must never reach calibration) and test week 25 (faults go there).
PRODUCT_WEEKS: tuple[int, ...] = (0, 1, 2, 4, 5, 25)
SMALL_WEEKS: tuple[int, ...] = (0, 1, 4, 5)


def product_frame(weeks=PRODUCT_WEEKS, seed: int = 3) -> pd.DataFrame:
    """RR-1's synthetic Connext frame plus a plant-temperature and a pipe-temperature column.

    Both extra columns get a scorable role from the inventory (``indoor_sensor``
    and ``heating_circuit``), so ``stuck_tolerant`` binds them next to
    temperature and humidity.
    """
    frame = synthetic_frame(weeks=weeks)
    rng = np.random.default_rng(seed)
    n = len(frame)
    frame[PLANT_COL] = np.round(frame[TEMP_COL] - 1.0 + rng.normal(0.0, 0.2, n), 2)
    frame[PIPE_COL] = np.round(40.0 + 5.0 * np.sin(np.arange(n) / 50.0) + rng.normal(0.0, 0.3, n), 1)
    return frame
