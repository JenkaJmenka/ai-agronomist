"""Tests of the plausibility limits check (ADR-101 section 11.5.6, T-PV-2a)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

import numpy as np
import pytest

from src.config import CO2_RANGE, OOB_LIMITS, PLAUSIBILITY_LIMITS, TEMP_RANGE
from src.models.physical_limits import (
    CO2_OUT_OF_RANGE,
    TEMPERATURE_OUT_OF_RANGE,
    check_physical_limits,
)
from src.models.physics_validator import PhysicsValidator

_ROWS = 20


def _window(
    temperature: float = 25.0,
    humidity: float = 65.0,
    co2: float = 400.0,
    light: float = 0.0,
) -> np.ndarray:
    """A 20-row window in physical units with constant columns."""
    window = np.empty((_ROWS, 4), dtype=float)
    window[:, 0] = temperature
    window[:, 1] = humidity
    window[:, 2] = co2
    window[:, 3] = light
    return window


def test_limits_table_holds_the_numbers_of_rules_3_and_4() -> None:
    assert PLAUSIBILITY_LIMITS == {
        "temperature": (5.0, 45.0),
        "co2": (200.0, 2000.0),
    }
    assert set(PLAUSIBILITY_LIMITS) == {"temperature", "co2"}


@pytest.mark.parametrize(
    ("key", "normalisation_range"),
    [("temperature", TEMP_RANGE), ("co2", CO2_RANGE)],
)
def test_limits_table_lies_inside_oob_limits_and_contains_the_normalisation_ranges(
    key: str, normalisation_range: tuple
) -> None:
    low, high = PLAUSIBILITY_LIMITS[key]
    oob_low, oob_high = OOB_LIMITS[key]
    norm_low, norm_high = normalisation_range
    assert oob_low <= low < high <= oob_high
    assert low <= norm_low < norm_high <= high


def test_co2_uses_the_window_mean() -> None:
    assert check_physical_limits(_window(co2=150.0)) == CO2_OUT_OF_RANGE
    assert check_physical_limits(_window(co2=2500.0)) == CO2_OUT_OF_RANGE

    # Mean 1900 (inside), one single reading of 2500 (outside on its own).
    window = _window(co2=(1900.0 * _ROWS - 2500.0) / (_ROWS - 1))
    window[7, 2] = 2500.0
    assert float(np.mean(window[:, 2])) == pytest.approx(1900.0)
    assert check_physical_limits(window) is None


@pytest.mark.parametrize("outlier", [46.0, 4.0])
def test_temperature_fires_on_any_reading(outlier: float) -> None:
    window = _window(temperature=25.0)
    window[11, 0] = outlier
    assert check_physical_limits(window) == TEMPERATURE_OUT_OF_RANGE


@pytest.mark.parametrize(
    ("temperature", "co2"),
    [(25.0, 200.0), (25.0, 2000.0), (5.0, 400.0), (45.0, 400.0)],
)
def test_limits_are_exclusive_at_the_boundary(temperature: float, co2: float) -> None:
    assert check_physical_limits(_window(temperature=temperature, co2=co2)) is None


def test_co2_is_reported_before_temperature() -> None:
    assert check_physical_limits(_window(temperature=50.0, co2=2500.0)) == CO2_OUT_OF_RANGE
    assert check_physical_limits(_window(temperature=2.0, co2=150.0)) == CO2_OUT_OF_RANGE


def test_nan_follows_rules_3_and_4() -> None:
    # NaN in the CO2 column: no CO2 verdict even though the rest averages 2500.
    window = _window(temperature=25.0, co2=2500.0)
    window[3, 2] = np.nan
    assert check_physical_limits(window) is None

    # NaN among temperatures of 25: not outside.
    window = _window(temperature=25.0)
    window[5, 0] = np.nan
    assert check_physical_limits(window) is None

    # NaN beside a temperature of 50: the 50 still fires.
    window = _window(temperature=25.0)
    window[5, 0] = np.nan
    window[6, 0] = 50.0
    assert check_physical_limits(window) == TEMPERATURE_OUT_OF_RANGE


def test_wrong_shape_gives_no_verdict() -> None:
    one_d = np.full(_ROWS, 9999.0)
    assert check_physical_limits(one_d) is None

    three_columns = np.empty((_ROWS, 3), dtype=float)
    three_columns[:, 0] = 60.0   # temperature outside
    three_columns[:, 1] = 65.0
    three_columns[:, 2] = 2500.0  # CO2 outside
    assert check_physical_limits(three_columns) is None


_GRID_CO2_MEANS = [150.0, 200.0, 1000.0, 2000.0, 2500.0]
_GRID_TEMPERATURES = [4.0, 5.0, 25.0, 45.0, 46.0]
_NOON_UTC = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("temperature", _GRID_TEMPERATURES)
@pytest.mark.parametrize("co2_mean", _GRID_CO2_MEANS)
def test_agrees_with_rules_3_and_4_of_the_validator(
    co2_mean: float, temperature: float
) -> None:
    """The function returns what rules 3 and 4 of PhysicsValidator return.

    Temperature and humidity are constant and light is 0 at noon UTC, so rules
    1, 2 and 5 cannot fire. Deleted by T-PV-2 together with rules 3 and 4.
    """
    window = _window(temperature=temperature, humidity=65.0, light=0.0)
    # CO2 alternates +-10 around the mean (the mean stays exact).
    window[:, 2] = co2_mean + np.where(np.arange(_ROWS) % 2 == 0, 10.0, -10.0)
    assert float(np.mean(window[:, 2])) == co2_mean

    result: Optional[str] = check_physical_limits(window)
    reason = PhysicsValidator.validate(window, _NOON_UTC).reason
    assert reason == (result or "")
