"""Control cases for greenhouse regime periods (ADR-107 D5-D9, D12; task RP-5).

Builders only: this module holds no test, no fixture and no database access.
``test_regime_periods_control_cases.py`` stores each frame through the
production path and the control-set thread may reuse the cases.

One simulated greenhouse of a made-up tenant (D12: no real tenant id, no real
date range). One row per 5 minutes. Channel keys are the ones the interim
declarer (``src/vendors/channel_roles.py``) classifies, so the real inventory
binds them by role and quantity:

======================== ==================================================
key                      inventory role / quantity
======================== ==================================================
``temperature``          indoor_sensor / air_temperature (°C)
``measured_plant_temp``  indoor_sensor / canopy_temperature (°C)
``humidity``             indoor_sensor / relative_humidity (%)
``measured_pipe_1_temp`` heating_circuit / pipe_temperature (°C)
``measured_leeward_vent_1`` actuator_state / vent_position (%)
``t_outdoor``            exogenous_weather / air_temperature (°C)
``light``                exogenous_weather / global_radiation (outdoor)
======================== ==================================================

Layout: ``CLEAN_WEEKS`` weeks of a house in production (crop present, heated,
vents working), then a ``BLOCK_WEEKS``-week block whose shape depends on the
case, then ``weeks_after`` more production weeks (0 by default, so the block
is the newest data). Every week starts on a Monday 00:00 UTC.

The block of every case carries the crop-check signs of an empty house: the
canopy probe reads clearly above the air at night (no transpiring leaf cools
it), relative humidity rests flat at 100 % and the house is unheated (the pipe
sits at air temperature) with the vent still. The values are made up, not
measured, and are not tuned to any threshold.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd

UTC = dt.timezone.utc

# Made-up scope (ADR-107 D12).
TENANT = "t_regime_ctrl"
GH = "gh_regime_ctrl"

KEY_AIR = "temperature"
KEY_CANOPY = "measured_plant_temp"
KEY_RH = "humidity"
KEY_PIPE = "measured_pipe_1_temp"
KEY_VENT = "measured_leeward_vent_1"
KEY_OUT = "t_outdoor"
KEY_LIGHT = "light"
ALL_KEYS = (KEY_AIR, KEY_CANOPY, KEY_RH, KEY_PIPE, KEY_VENT, KEY_OUT, KEY_LIGHT)

HOUR = dt.timedelta(hours=1)
DAY = dt.timedelta(days=1)
WEEK = dt.timedelta(days=7)

# A Monday 00:00 UTC in a made-up season (not any tenant's stored range).
W0 = dt.datetime(2032, 3, 1, tzinfo=UTC)
CLEAN_WEEKS = 6
BLOCK_WEEKS = 4
BLOCK_START = W0 + CLEAN_WEEKS * WEEK
BLOCK_END = BLOCK_START + BLOCK_WEEKS * WEEK  # exclusive
BLOCK_FIRST_DAY = BLOCK_START.date()
BLOCK_LAST_DAY = (BLOCK_END - DAY).date()

# case_heating_in_empty_house: the pipe well above air on one day, a vent step on another.
HEATED = (BLOCK_START + 8 * DAY + 10 * HOUR, BLOCK_START + 8 * DAY + 15 * HOUR)
VENT_OPEN = (BLOCK_START + 16 * DAY + 11 * HOUR, BLOCK_START + 16 * DAY + 13 * HOUR)
PIPE_ABOVE_AIR_C = 15.0
VENT_OPEN_PCT = 25.0

# case_stuck_air_sensor_in_empty_house: the indoor air probe frozen for one day.
AIR_FROZEN = (BLOCK_START + 12 * DAY, BLOCK_START + 13 * DAY)

_SEED = 20321201


def end_of(weeks_after: int) -> dt.datetime:
    """The exclusive end of a case frame with ``weeks_after`` production weeks after the block."""
    return BLOCK_END + weeks_after * WEEK


def _ar1(rng: np.random.Generator, n: int, std: float, tau_minutes: float) -> np.ndarray:
    """Stationary AR(1) at the 5-minute step: slow weather-like wander."""
    phi = math.exp(-5.0 / tau_minutes)
    innov = rng.normal(0.0, std * math.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, std)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + innov[i]
    return out


def _base(weeks_after: int) -> tuple[pd.DatetimeIndex, dict[str, np.ndarray], np.ndarray]:
    """Production values over the whole frame, quiet empty-house values in the block.

    Returns the index, the columns and the block mask. The random draws do not
    depend on the case, so the three cases differ only where their block does.
    """
    if weeks_after < 0:
        raise ValueError("weeks_after must be >= 0")
    rng = np.random.default_rng(_SEED)
    ts = pd.date_range(W0, end_of(weeks_after), freq="5min", inclusive="left", tz="UTC")
    n = len(ts)
    hours = (ts - pd.Timestamp(W0)).total_seconds().to_numpy() / 3600.0
    diurnal = np.sin(2.0 * math.pi * (hours - 9.0) / 24.0)  # +1 at 15:00, -1 at 03:00
    sun = np.sin(2.0 * math.pi * (hours - 6.0) / 24.0)  # > 0 from 06:00 to 18:00

    outdoor = 8.0 + 5.0 * diurnal + _ar1(rng, n, 2.0, 720.0) + rng.normal(0.0, 0.2, n)
    light = np.clip(550.0 * sun, 0.0, None) * (1.0 + 0.15 * _ar1(rng, n, 1.0, 120.0))
    light = np.clip(light, 0.0, None)

    # A house in production: heated, crop present, vents working.
    air = 20.0 + 3.0 * diurnal + _ar1(rng, n, 0.8, 360.0) + rng.normal(0.0, 0.1, n)
    canopy = air - 1.0 + 0.8 * diurnal + rng.normal(0.0, 0.15, n)
    rh = np.clip(72.0 - 10.0 * diurnal + _ar1(rng, n, 4.0, 360.0) + rng.normal(0.0, 0.5, n), 40.0, 95.0)
    pipe = 38.0 - 8.0 * diurnal + _ar1(rng, n, 1.5, 240.0) + rng.normal(0.0, 0.2, n)
    vent = np.clip(10.0 + 35.0 * diurnal + _ar1(rng, n, 6.0, 120.0), 0.0, 100.0)

    # The block: an empty, unheated, closed house.
    block = (ts >= BLOCK_START) & (ts < BLOCK_END)
    air_empty = 12.0 + 1.2 * diurnal + _ar1(rng, n, 0.5, 360.0) + rng.normal(0.0, 0.1, n)
    # Canopy against air: as in production by day; at night up to 2.7 °C above the air (at 03:00),
    # where a crop would read 1.8 °C below it. Night only, as the case is specified.
    canopy_empty = (
        air_empty - 1.0 + 0.8 * diurnal + 4.5 * np.clip(-diurnal, 0.0, None) + rng.normal(0.0, 0.15, n)
    )
    pipe_empty = air_empty + rng.normal(0.0, 0.1, n)
    air = np.where(block, air_empty, air)
    canopy = np.where(block, canopy_empty, canopy)
    rh = np.where(block, 100.0, rh)
    pipe = np.where(block, pipe_empty, pipe)
    vent = np.where(block, 0.0, vent)

    cols = {
        KEY_AIR: air,
        KEY_CANOPY: canopy,
        KEY_RH: rh,
        KEY_PIPE: pipe,
        KEY_VENT: vent,
        KEY_OUT: outdoor,
        KEY_LIGHT: light,
    }
    return ts, cols, block


def _frame(ts: pd.DatetimeIndex, cols: dict[str, np.ndarray]) -> pd.DataFrame:
    decimals = {KEY_RH: 1, KEY_VENT: 1, KEY_LIGHT: 1}
    frame = pd.DataFrame({k: np.round(cols[k], decimals.get(k, 2)) for k in ALL_KEYS}, index=ts)
    frame.index.name = "timestamp"
    return frame


def case_quiet_empty_house(*, weeks_after: int = 0) -> tuple[pd.DataFrame, str]:
    """The block has the crop-check signs and no activity."""
    ts, cols, _ = _base(weeks_after)
    return _frame(ts, cols), (
        f"Quiet empty house: {BLOCK_WEEKS} weeks from {BLOCK_FIRST_DAY} with the canopy probe up to 2.7 °C above "
        "the air at night (as in production by day), relative humidity flat at 100 %, the pipe at air temperature and the vent still; "
        f"{CLEAN_WEEKS} production weeks before it, {weeks_after} after it."
    )


def case_heating_in_empty_house(*, weeks_after: int = 0) -> tuple[pd.DataFrame, str]:
    """The quiet block with the pipe well above air for several hours on one day and a vent step on another."""
    ts, cols, _ = _base(weeks_after)
    heated = (ts >= HEATED[0]) & (ts < HEATED[1])
    cols[KEY_PIPE] = np.where(heated, cols[KEY_AIR] + PIPE_ABOVE_AIR_C, cols[KEY_PIPE])
    opened = (ts >= VENT_OPEN[0]) & (ts < VENT_OPEN[1])
    cols[KEY_VENT] = np.where(opened, VENT_OPEN_PCT, cols[KEY_VENT])
    return _frame(ts, cols), (
        f"Heating in an empty house: the quiet block, with the pipe {PIPE_ABOVE_AIR_C:g} °C above the air "
        f"from {HEATED[0]:%Y-%m-%d %H:%M} to {HEATED[1]:%H:%M} UTC and the vent at {VENT_OPEN_PCT:g} % "
        f"from {VENT_OPEN[0]:%Y-%m-%d %H:%M} to {VENT_OPEN[1]:%H:%M} UTC."
    )


def case_stuck_air_sensor_in_empty_house(*, weeks_after: int = 0) -> tuple[pd.DataFrame, str]:
    """The quiet block with the indoor air temperature frozen for a day."""
    ts, cols, _ = _base(weeks_after)
    frozen = (ts >= AIR_FROZEN[0]) & (ts < AIR_FROZEN[1])
    first = int(np.flatnonzero(frozen)[0])
    cols[KEY_AIR] = np.where(frozen, cols[KEY_AIR][first - 1], cols[KEY_AIR])
    return _frame(ts, cols), (
        f"Stuck air sensor in an empty house: the quiet block, with the indoor air temperature frozen "
        f"from {AIR_FROZEN[0]:%Y-%m-%d %H:%M} to {AIR_FROZEN[1]:%Y-%m-%d %H:%M} UTC."
    )


__all__ = [
    "ALL_KEYS",
    "AIR_FROZEN",
    "BLOCK_END",
    "BLOCK_FIRST_DAY",
    "BLOCK_LAST_DAY",
    "BLOCK_START",
    "BLOCK_WEEKS",
    "CLEAN_WEEKS",
    "GH",
    "HEATED",
    "TENANT",
    "VENT_OPEN",
    "W0",
    "case_heating_in_empty_house",
    "case_quiet_empty_house",
    "case_stuck_air_sensor_in_empty_house",
    "end_of",
]
