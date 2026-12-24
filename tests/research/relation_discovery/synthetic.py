"""A simulated greenhouse with planted links, FOR TESTS ONLY (ADR-092 §10, SRD-1).

Every later task of ADR-092 tests its method on this site: a method must find the planted
links, keep the uncoupled channels uncoupled and name the link the controller masks. Later
tasks may not edit this file (their ``files_scope`` excludes it).

The site runs at 5 minutes. The climate computer holds the air temperature near its
heating setpoint by moving the pipe against the deviation (feedback), so the marginal
correlation of the pipe with the temperature 60 minutes later is masked, while the pipe's
physical effect is planted as a positive term at 60 minutes.

Nothing here reads the tenant file or any vendor data.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from tests.research.relation_discovery.prep import Channel

STEP_MINUTES = 5
_PER_HOUR = 60 // STEP_MINUTES
_PER_DAY = 24 * _PER_HOUR

# Lags of the planted links, in samples of 5 minutes.
_LIGHT_TO_TEMP = 30 // STEP_MINUTES
_PIPE_TO_TEMP = 60 // STEP_MINUTES
_SP_TO_PIPE = 30 // STEP_MINUTES
_VENT_TO_HUM = 15 // STEP_MINUTES

CHANNELS: tuple[Channel, ...] = (
    Channel("daily_only", "indoor_sensor", "co2", "ppm", "product", True),
    Channel("heating_sp", "setpoint", "heating_temperature_setpoint", "°C", "product", True),
    Channel("humidity", "indoor_sensor", "relative_humidity", "%", "product", True),
    Channel("light", "exogenous_weather", "global_radiation", "W/m²", "product", True),
    Channel("noise_only", "exogenous_weather", "wind_speed", "m/s", "product", True),
    Channel("outdoor_temp", "exogenous_weather", "air_temperature", "°C", "product", True),
    Channel("pipe", "heating_circuit", "pipe_temperature", "°C", "product", True),
    Channel("temperature", "indoor_sensor", "air_temperature", "°C", "product", True),
    Channel("vent", "actuator_state", "vent_position", "%", "product", True),
)


def _ar1(rng: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    """A stationary AR(1) series with marginal standard deviation ``sd``."""
    eps = rng.normal(0.0, sd * np.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def _truth() -> dict[str, Any]:
    return {
        "links": [
            {"driver": "light", "response": "temperature", "sign": 1, "lag_minutes": 30, "kind": "physical"},
            {"driver": "pipe", "response": "temperature", "sign": 1, "lag_minutes": 60, "kind": "physical",
             "masked": True},
            {"driver": "heating_sp", "response": "pipe", "sign": 1, "lag_minutes": 30, "kind": "control"},
            {"driver": "temperature", "response": "pipe", "sign": -1, "lag_minutes": 5, "kind": "control_feedback"},
            {"driver": "temperature", "response": "vent", "sign": 1, "lag_minutes": 0, "kind": "control"},
            {"driver": "vent", "response": "humidity", "sign": -1, "lag_minutes": 15, "kind": "physical"},
            {"driver": "temperature", "response": "humidity", "sign": -1, "lag_minutes": 0, "kind": "physical"},
            {"driver": "outdoor_temp", "response": "temperature", "sign": 1, "lag_minutes": 5, "kind": "physical"},
        ],
        "indirect": [
            {"driver": "light", "response": "humidity", "through": "temperature", "sign": -1},
        ],
        "uncoupled": ["daily_only", "noise_only"],
    }


def synthetic_site(
    start: str = "2026-04-01", days: int = 70, seed: int = 0
) -> tuple[pd.DataFrame, tuple[Channel, ...], dict[str, Any]]:
    """(frame, channels, truth) of a simulated greenhouse at 5 minutes; deterministic for a seed.

    ``frame``: tz-aware UTC index on the 5-minute grid from ``start``, one float column per
    channel key. ``truth``: the planted directed links (driver, response, sign, lag), the
    indirect link and the uncoupled channels.
    """
    rng = np.random.default_rng(seed)
    n = days * _PER_DAY
    index = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=n, freq=f"{STEP_MINUTES}min", name="timestamp")
    hour = (index.hour + index.minute / 60.0).to_numpy(dtype=float)

    # Light: clear-sky day shape times an AR(1) cloud factor.
    clear = np.clip(np.sin(np.pi * (hour - 6.0) / 12.0), 0.0, None) * 850.0
    cloud = np.clip(0.6 + _ar1(rng, n, 0.985, 0.3), 0.05, 1.0)
    light = clear * cloud

    # Outdoor temperature: a day shape plus a multi-day AR weather term.
    weather = _ar1(rng, n, 0.9995, 3.0)
    outdoor = 10.0 + 4.0 * np.sin(2.0 * np.pi * (hour - 9.0) / 24.0) + weather

    # Heating setpoint: a day and a night value plus random steps every few days.
    day_part = (hour >= 6.0) & (hour < 18.0)
    base_sp = np.where(day_part, 20.0, 17.0)
    offset = np.zeros(n)
    i = 0
    level = 0.0
    while i < n:
        hold = int(rng.integers(2 * _PER_DAY, 5 * _PER_DAY))
        offset[i : i + hold] = level
        level = float(rng.normal(0.0, 1.0))
        i += hold
    heating_sp = base_sp + offset

    pipe_noise = _ar1(rng, n, 0.9, 0.6)
    temp_noise = rng.normal(0.0, 0.08, n)
    hum_noise = _ar1(rng, n, 0.97, 2.0)

    pipe = np.empty(n)
    temp = np.empty(n)
    vent = np.empty(n)
    pipe[0] = 40.0
    temp[0] = heating_sp[0]
    vent[0] = 0.0
    for t in range(1, n):
        sp_lag = heating_sp[max(t - _SP_TO_PIPE, 0)]
        # Pipe: follows the setpoint 30 minutes earlier, moves against the temperature deviation (feedback).
        error = temp[t - 1] - heating_sp[t - 1]
        target = 40.0 + 3.0 * (sp_lag - 18.0) - 10.0 * error
        pipe[t] = pipe[t - 1] + 0.1 * (target - pipe[t - 1]) + 0.3 * pipe_noise[t]
        pipe[t] = min(max(pipe[t], 15.0), 95.0)
        # Air temperature: light 30 min earlier, pipe 60 min earlier, pulled to outdoor, cooled by the vent.
        light_lag = light[max(t - _LIGHT_TO_TEMP, 0)]
        pipe_lag = pipe[max(t - _PIPE_TO_TEMP, 0)]
        dT = (
            0.02 * (outdoor[t - 1] - temp[t - 1])
            + 0.0009 * light_lag
            + 0.006 * (pipe_lag - temp[t - 1])
            - 0.0004 * vent[t - 1] * max(temp[t - 1] - outdoor[t - 1], 0.0)
        )
        temp[t] = temp[t - 1] + dT + temp_noise[t]
        # Vent: opens above the threshold, clipped to 0..100, moves only every 15 minutes (holds).
        if t % 3 == 0:
            vent[t] = min(max(30.0 * (temp[t] - (heating_sp[t] + 3.0)), 0.0), 100.0)
        else:
            vent[t] = vent[t - 1]

    vent_lag = np.concatenate([np.full(_VENT_TO_HUM, vent[0]), vent[:-_VENT_TO_HUM]])
    humidity = np.clip(80.0 - 2.5 * (temp - 18.0) - 0.12 * vent_lag + hum_noise, 5.0, 99.0)

    daily_only = 600.0 + 120.0 * np.cos(2.0 * np.pi * (hour - 3.0) / 24.0) + _ar1(rng, n, 0.95, 15.0)
    noise_only = np.clip(3.0 + _ar1(rng, n, 0.97, 1.0), 0.0, None)

    frame = pd.DataFrame(
        {
            "daily_only": daily_only,
            "heating_sp": heating_sp,
            "humidity": humidity,
            "light": light,
            "noise_only": noise_only,
            "outdoor_temp": outdoor,
            "pipe": pipe,
            "temperature": temp,
            "vent": vent,
        },
        index=index,
    )
    return frame, CHANNELS, _truth()
