"""Channel descriptor and interim channel declarer (ADR-026 §3, ADR-016 §2.1, ADR-034, ADR-035).

This is the interim declarer of ADR-026 §3. ``INTERIM_ROLE_MAP`` (exact keys)
and ``INTERIM_ROLE_PATTERNS`` (full-match key patterns) are the interim Connext
map of ADR-034 §2: data only, looked up by ``declare_interim``. P1a replaces
both tables with vendor role maps that return the same ``ChannelDescriptor``.
No other module may import the two tables.
Per ADR-038 §2 the key ``light`` is the meteo light sensor (``exogenous_weather`` /
``global_radiation``) with no unit, since the cleaned key may come from a lux source.
Per ADR-064 §15.3 the exact key ``wind_speed`` is ``exogenous_weather`` / ``wind_speed``
at ``meteo`` with no unit; every other wind-named key keeps the weather branch with
no quantity, and ``measured_windward_vent_<N>`` stays an actuator through its pattern.

``INTERIM_ALIAS_ROLES`` (ADR-035 §2) declares a key whose lower-cased form
equals an entry of one of five ``src.config`` alias tuples (plant temperature,
measured HD, heating setpoint, ventilation setpoint, outdoor temperature). The
tuples are imported, never copied; it is read after the two tables above.
``SOLAR_COLUMN_ALIASES`` is deliberately absent ("light" stays unclassified,
ADR-026 §3; the other solar names are ambiguous).

``is_gas_column`` (``src.common.sensor_columns``) and ``is_exogenous_weather_column``
(``src.models.cold_run_detector``) are substring helpers;
they are used here for declaration only (ADR-016 §1.4).

No database or API imports belong in this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from src.common.sensor_columns import is_gas_column
from src.config import (
    MEASURED_HD_COLUMN_ALIASES,
    OUTDOOR_TEMP_COLUMN_ALIASES,
    PLANT_TEMP_COLUMN_ALIASES,
    SETPOINT_COLUMN_ALIASES,
    VENTILATION_SETPOINT_COLUMN_ALIASES,
)
from src.models.cold_run_detector import is_exogenous_weather_column

ROLES: tuple[str, ...] = (
    "indoor_sensor",
    "heating_circuit",
    "actuator_state",
    "setpoint",
    "exogenous_weather",
    "derived",
    "gas",
    "fertigation",
    "unclassified",
)


@dataclass(frozen=True)
class ChannelDescriptor:
    channel_key: str
    role: str
    quantity: str | None
    unit: str | None
    location: str | None
    vendor_field: str | None
    declared_by: Literal["adapter", "operator"] = "adapter"


INTERIM_ROLE_MAP: dict[str, tuple[str, str | None, str | None, str | None]] = {
    "temperature": ("indoor_sensor", "air_temperature", "°C", None),
    "humidity": ("indoor_sensor", "relative_humidity", "%", None),
    "co2": ("indoor_sensor", "co2", "ppm", None),
    "vpd": ("derived", "vapour_pressure_deficit", "kPa", None),
    "light": ("exogenous_weather", "global_radiation", None, "meteo"),
    "wind_speed": ("exogenous_weather", "wind_speed", None, "meteo"),
    "measured_hd": ("indoor_sensor", "humidity_deficit", "g/m³", None),
    "measured_plant_temp": ("indoor_sensor", "canopy_temperature", "°C", None),
    "calculated_heating_temp": ("setpoint", "heating_temperature_setpoint", "°C", None),
}

# (pattern matched with re.fullmatch on the whole key, role, quantity, unit,
# location template). The template is formatted with the pattern's named groups.
INTERIM_ROLE_PATTERNS: tuple[
    tuple[re.Pattern[str], str, str | None, str | None, str | None], ...
] = (
    (
        re.compile(r"measured_pipe_(?P<n>[0-9]+)_temp"),
        "heating_circuit",
        "pipe_temperature",
        "°C",
        "circuit:{n}",
    ),
    (
        re.compile(r"measured_screen_(?P<n>[0-9]+)"),
        "actuator_state",
        "screen_position",
        "%",
        None,
    ),
    (
        re.compile(r"measured_leeward_vent_(?P<n>[0-9]+)"),
        "actuator_state",
        "vent_position",
        "%",
        None,
    ),
    (
        re.compile(r"measured_windward_vent_(?P<n>[0-9]+)"),
        "actuator_state",
        "vent_position",
        "%",
        None,
    ),
)


# ADR-035 §2: (alias tuple from src.config, role, quantity, unit, location).
# Whole-key equality on the lower-cased key only, no substring test.
INTERIM_ALIAS_ROLES: tuple[
    tuple[tuple[str, ...], str, str | None, str | None, str | None], ...
] = (
    (PLANT_TEMP_COLUMN_ALIASES, "indoor_sensor", "canopy_temperature", "°C", None),
    (MEASURED_HD_COLUMN_ALIASES, "indoor_sensor", "humidity_deficit", "g/m³", None),
    (SETPOINT_COLUMN_ALIASES, "setpoint", "heating_temperature_setpoint", "°C", None),
    (
        VENTILATION_SETPOINT_COLUMN_ALIASES,
        "setpoint",
        "ventilation_temperature_setpoint",
        "°C",
        None,
    ),
    (OUTDOOR_TEMP_COLUMN_ALIASES, "exogenous_weather", "air_temperature", "°C", "meteo"),
)


def _match_alias(key: str) -> tuple[str, str | None, str | None, str | None] | None:
    lowered = key.lower()
    for aliases, role, quantity, unit, location in INTERIM_ALIAS_ROLES:
        if lowered in aliases:
            return role, quantity, unit, location
    return None


def _match_pattern(key: str) -> tuple[str, str | None, str | None, str | None] | None:
    for pattern, role, quantity, unit, location_template in INTERIM_ROLE_PATTERNS:
        m = pattern.fullmatch(key)
        if m is not None:
            location = (
                location_template.format(**m.groupdict()) if location_template else None
            )
            return role, quantity, unit, location
    return None


def declare_interim(channel_keys: Iterable[str]) -> list[ChannelDescriptor]:
    """One descriptor per distinct key, sorted by channel_key.

    Order (ADR-034 §2, ADR-035 §2): exact table, patterns, alias tuples, gas,
    exogenous weather, else unclassified. Patterns precede the weather branch,
    which would otherwise take ``measured_windward_vent_<N>`` because the key
    contains "wind"; the alias branch precedes it so the outdoor-temperature
    names also get their quantity and unit.
    """
    out: list[ChannelDescriptor] = []
    for key in sorted(set(channel_keys)):
        matched = _match_pattern(key)
        if key in INTERIM_ROLE_MAP:
            role, quantity, unit, location = INTERIM_ROLE_MAP[key]
        elif matched is not None:
            role, quantity, unit, location = matched
        elif (alias := _match_alias(key)) is not None:
            role, quantity, unit, location = alias
        elif is_gas_column(key):
            role, quantity, unit, location = "gas", key, None, None
        elif is_exogenous_weather_column(key):
            role, quantity, unit, location = "exogenous_weather", None, None, "meteo"
        else:
            role, quantity, unit, location = "unclassified", None, None, None
        out.append(
            ChannelDescriptor(
                channel_key=key,
                role=role,
                quantity=quantity,
                unit=unit,
                location=location,
                vendor_field=None,
                declared_by="adapter",
            )
        )
    return out
