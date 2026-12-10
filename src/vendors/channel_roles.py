"""Channel descriptor and interim channel declarer (ADR-026 §3, ADR-016 §2.1, ADR-034).

This is the interim declarer of ADR-026 §3. ``INTERIM_ROLE_MAP`` (exact keys)
and ``INTERIM_ROLE_PATTERNS`` (full-match key patterns) are the interim Connext
map of ADR-034 §2: data only, looked up by ``declare_interim``. P1a replaces
both tables with vendor role maps that return the same ``ChannelDescriptor``.
No other module may import the two tables.
Per ADR-038 §2 the key ``light`` is the meteo light sensor (``exogenous_weather`` /
``global_radiation``) with no unit, since the cleaned key may come from a lux source.

``is_gas_column`` and ``is_exogenous_weather_column`` are substring helpers;
they are used here for declaration only (ADR-016 §1.4).

No database or API imports belong in this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from src.dashboard.components.sensor_columns import is_gas_column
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

    Order (ADR-034 §2): exact table, patterns, gas, exogenous weather, else
    unclassified. Patterns precede the weather branch, which would otherwise
    take ``measured_windward_vent_<N>`` because the key contains "wind".
    """
    out: list[ChannelDescriptor] = []
    for key in sorted(set(channel_keys)):
        matched = _match_pattern(key)
        if key in INTERIM_ROLE_MAP:
            role, quantity, unit, location = INTERIM_ROLE_MAP[key]
        elif matched is not None:
            role, quantity, unit, location = matched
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
