"""Channel descriptor vocabulary (ADR-041 §3.1, ADR-016 §2.1).

One source for the operator write path (ADR-041 §3.2), the F2 validator
(§5.5) and the UI. Data only: no database, API or ``src.models`` import.

``ROLES`` is imported from ``src.vendors.channel_roles`` and never copied.
Every descriptor ``declare_interim`` returns for the tenant_1 keys and the gas
aliases passes ``validate_descriptor`` (tests/vendors/test_channel_vocabulary.py),
so this vocabulary is a superset of what the adapter already declares.
"""

from __future__ import annotations

import re
from typing import Any

from src.vendors.channel_roles import ROLES

QUANTITIES: tuple[str, ...] = (
    "air_temperature",
    "relative_humidity",
    "co2",
    "par",
    "global_radiation",
    "canopy_temperature",
    "humidity_deficit",
    "vapour_pressure_deficit",
    "vent_position",
    "screen_position",
    "pipe_temperature",
    "wind_speed",
    "wind_direction",
    "rain",
    "heating_temperature_setpoint",
    "ventilation_temperature_setpoint",
    "co2_setpoint",
    "relative_humidity_setpoint",
    "c2h4",
    "no",
    "no2",
    "nox",
    "co",
    "gas_co2",
    "ec",
    "ph",
)

# The only roles whose quantity may be None. 'unclassified' must have quantity,
# unit and location all None.
ROLES_WITHOUT_QUANTITY: frozenset[str] = frozenset(
    {"exogenous_weather", "derived", "unclassified"}
)

ROLE_QUANTITIES: dict[str, frozenset[str]] = {
    "indoor_sensor": frozenset(
        {
            "air_temperature",
            "relative_humidity",
            "co2",
            "par",
            "global_radiation",
            "canopy_temperature",
            "humidity_deficit",
            "vapour_pressure_deficit",
        }
    ),
    "heating_circuit": frozenset({"pipe_temperature"}),
    "actuator_state": frozenset({"vent_position", "screen_position"}),
    "setpoint": frozenset(
        {
            "heating_temperature_setpoint",
            "ventilation_temperature_setpoint",
            "co2_setpoint",
            "relative_humidity_setpoint",
        }
    ),
    "exogenous_weather": frozenset(
        {
            "air_temperature",
            "relative_humidity",
            "global_radiation",
            "par",
            "wind_speed",
            "wind_direction",
            "rain",
        }
    ),
    "derived": frozenset({"vapour_pressure_deficit", "humidity_deficit"}),
    "gas": frozenset({"c2h4", "no", "no2", "nox", "co", "gas_co2"}),
    "fertigation": frozenset({"ec", "ph"}),
    "unclassified": frozenset(),
}

_TEMPERATURE_UNITS = frozenset({"°C"})
_GAS_UNITS = frozenset({"ppm", "ppb"})

# Allowed unit strings per quantity. A unit of None (unknown) is always allowed:
# ADR-038 declares ``light`` with no unit, since the cleaned key may come from a
# lux source.
QUANTITY_UNITS: dict[str, frozenset[str]] = {
    "air_temperature": _TEMPERATURE_UNITS,
    "relative_humidity": frozenset({"%"}),
    "co2": frozenset({"ppm"}),
    "par": frozenset({"µmol/m²/s"}),
    "global_radiation": frozenset({"W/m²"}),
    "canopy_temperature": _TEMPERATURE_UNITS,
    "humidity_deficit": frozenset({"g/m³", "g/kg"}),
    "vapour_pressure_deficit": frozenset({"kPa", "hPa"}),
    "vent_position": frozenset({"%"}),
    "screen_position": frozenset({"%"}),
    "pipe_temperature": _TEMPERATURE_UNITS,
    "wind_speed": frozenset({"m/s", "km/h"}),
    "wind_direction": frozenset({"°"}),
    "rain": frozenset({"mm", "mm/h"}),
    "heating_temperature_setpoint": _TEMPERATURE_UNITS,
    "ventilation_temperature_setpoint": _TEMPERATURE_UNITS,
    "co2_setpoint": frozenset({"ppm"}),
    "relative_humidity_setpoint": frozenset({"%"}),
    "c2h4": _GAS_UNITS,
    "no": _GAS_UNITS,
    "no2": _GAS_UNITS,
    "nox": _GAS_UNITS,
    "co": _GAS_UNITS,
    "gas_co2": frozenset({"ppm"}),
    "ec": frozenset({"mS/cm", "dS/m"}),
    "ph": frozenset({"pH"}),
}

# Matched with re.fullmatch. None (location unknown) is allowed.
LOCATION_PATTERN: re.Pattern[str] = re.compile(
    r"(?:compartment|circuit):[A-Za-z0-9_-]{1,32}|meteo"
)

_TEMPERATURE_RANGE = (-60.0, 120.0)
_PERCENT_RANGE = (-1.0, 101.0)

PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "relative_humidity": _PERCENT_RANGE,
    "relative_humidity_setpoint": _PERCENT_RANGE,
    "vent_position": _PERCENT_RANGE,
    "screen_position": _PERCENT_RANGE,
    "air_temperature": _TEMPERATURE_RANGE,
    "canopy_temperature": _TEMPERATURE_RANGE,
    "pipe_temperature": _TEMPERATURE_RANGE,
    "heating_temperature_setpoint": _TEMPERATURE_RANGE,
    "ventilation_temperature_setpoint": _TEMPERATURE_RANGE,
    "co2": (0.0, 10000.0),
    "co2_setpoint": (0.0, 10000.0),
    "global_radiation": (-5.0, 3000.0),
    "par": (-5.0, 3000.0),
    "wind_speed": (0.0, 80.0),
    "humidity_deficit": (-1.0, 60.0),
}
"""Physical bounds (low, high) per quantity (ADR-041 §3.1).

Read only by the F2 validator (ADR-041 §5.5), never by a detector or a
classifier. These are not detection thresholds, which is why they are not in
``src/config.py``. Not part of ``vocabulary_payload``.
"""


def validate_descriptor(
    role: str | None,
    quantity: str | None,
    unit: str | None,
    location: str | None,
) -> str | None:
    """The name of the first failing rule, or None when the descriptor is valid.

    Rules, in order: 'role' (not in ROLES), 'unclassified_fields' (an
    unclassified role with any of quantity, unit, location set),
    'quantity_required' (no quantity for a role that needs one), 'quantity'
    (quantity not allowed for the role), 'unit' (unit not allowed for the
    quantity, or a unit without a quantity), 'location' (not matching
    LOCATION_PATTERN).
    """
    if role not in ROLES:
        return "role"
    if role == "unclassified":
        if quantity is not None or unit is not None or location is not None:
            return "unclassified_fields"
        return None
    if quantity is None:
        if role not in ROLES_WITHOUT_QUANTITY:
            return "quantity_required"
    elif quantity not in ROLE_QUANTITIES.get(role, frozenset()):
        return "quantity"
    if unit is not None:
        if quantity is None or unit not in QUANTITY_UNITS.get(quantity, frozenset()):
            return "unit"
    if location is not None:
        if not isinstance(location, str) or LOCATION_PATTERN.fullmatch(location) is None:
            return "location"
    return None


def vocabulary_payload() -> dict[str, Any]:
    """The vocabulary for the UI (ADR-041 §3.2), without PLAUSIBLE_RANGES."""
    return {
        "roles": list(ROLES),
        "roles_without_quantity": [r for r in ROLES if r in ROLES_WITHOUT_QUANTITY],
        "quantities": [
            {
                "quantity": q,
                "roles": [r for r in ROLES if q in ROLE_QUANTITIES.get(r, frozenset())],
                "units": sorted(QUANTITY_UNITS[q]),
            }
            for q in QUANTITIES
        ],
        "location_pattern": LOCATION_PATTERN.pattern,
    }
