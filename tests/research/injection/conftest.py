"""Frames for the harness unit tests. No tenant data: the July fixture or synthetic frames."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.corpus import read_raw_csv
from tests.research.injection.weeks import week_start

JULY_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "native_july_clearsky.csv"

TEMP_COL = "Measured Greenhouse Temp (°C) [connext2:Compartment 1]"
RH_COL = "Measured Relative Humidity (%) [connext2:Compartment 1]"
LIGHT_COL = "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]"
OUTDOOR_COL = "Outdoor Temp (°C) [connext2:METEO]"


def synthetic_frame(weeks=(25, 26), *, rh_mean=80.0, rh_amp=15.0, seed=11) -> pd.DataFrame:
    """A 5-min raw frame over ``weeks`` with Connext headers.

    Light varies per day (scale 0.2..1.0) so the clean hour band is wide;
    humidity has a 0.1 %RH resolution; values are deliberately non-round.
    """
    rng = np.random.default_rng(seed)
    parts = []
    for k in weeks:
        parts.append(pd.date_range(week_start(k), periods=7 * 288, freq="5min"))
    ts = parts[0].append(parts[1:]) if len(parts) > 1 else parts[0]
    hours = (ts.hour + ts.minute / 60.0).to_numpy()
    day_index = ((ts - ts[0]) // pd.Timedelta(days=1)).to_numpy()
    day_scale = rng.uniform(0.2, 1.0, day_index.max() + 1)[day_index]
    daylight = np.clip(np.sin((hours - 6.0) / 12.0 * np.pi), 0.0, None)
    temp = 18.0 + 6.0 * daylight + rng.normal(0, 0.3, ts.size)
    rh = rh_mean + rh_amp * np.cos((hours - 4.0) / 24.0 * 2 * np.pi) + rng.normal(0, 0.3, ts.size)
    light = 700.0 * daylight * day_scale + rng.uniform(0.0, 3.0, ts.size)
    outdoor = 12.0 + 4.0 * daylight + rng.normal(0, 0.5, ts.size)
    return pd.DataFrame(
        {
            "Timestamp": ts,
            OUTDOOR_COL: np.round(outdoor, 2) + 0.003,
            RH_COL: np.clip(np.round(rh, 1), 0.0, 100.0),
            TEMP_COL: np.round(temp, 2) + 0.004,
            LIGHT_COL: np.round(light, 2) + 0.001,
        }
    )


@pytest.fixture(scope="module")
def july() -> pd.DataFrame:
    return read_raw_csv(JULY_FIXTURE)


@pytest.fixture(scope="module")
def synth() -> pd.DataFrame:
    return synthetic_frame()
