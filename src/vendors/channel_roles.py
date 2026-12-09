"""Channel descriptor and interim channel declarer (ADR-026 §3, ADR-016 §2.1).

This is the interim declarer of ADR-026 §3. P1a replaces ``declare_interim``
with vendor role maps that return the same ``ChannelDescriptor``.

``is_gas_column`` and ``is_exogenous_weather_column`` are substring helpers;
they are used here for declaration only (ADR-016 §1.4).

No database or API imports belong in this module.
"""

from __future__ import annotations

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
    "light": ("unclassified", None, "W/m²", None),
}


def declare_interim(channel_keys: Iterable[str]) -> list[ChannelDescriptor]:
    """One descriptor per distinct key, sorted by channel_key."""
    out: list[ChannelDescriptor] = []
    for key in sorted(set(channel_keys)):
        if key in INTERIM_ROLE_MAP:
            role, quantity, unit, location = INTERIM_ROLE_MAP[key]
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
