"""Channel vocabulary (ADR-041 §3.1)."""

from __future__ import annotations

import pytest

from src.vendors import channel_roles, channel_vocabulary
from src.vendors.channel_roles import declare_interim
from src.vendors.channel_vocabulary import validate_descriptor, vocabulary_payload

# The 12 data keys of the tenant_1 Connext export after cleaning
# (tests/fixtures/native_july_clearsky.csv:1; Rain is dropped at parse).
TENANT_1_KEYS = (
    "outdoor_temp",
    "measured_hd",
    "humidity",
    "measured_plant_temp",
    "temperature",
    "calculated_heating_temp",
    "measured_pipe_2_temp",
    "measured_screen_1",
    "light",
    "measured_leeward_vent_2",
    "measured_pipe_1_temp",
    "wind_speed",
)
GAS_KEYS = ("c2h4", "no", "no2", "nox", "co", "gas_co2")
UNKNOWN_KEY = "zz_opaque_channel_17"


def test_declare_interim_descriptors_pass_vocabulary() -> None:
    keys = TENANT_1_KEYS + GAS_KEYS + (UNKNOWN_KEY,)
    descriptors = declare_interim(keys)
    assert len(descriptors) == len(keys)
    by_key = {d.channel_key: d for d in descriptors}
    # The inputs reach the branches they are meant to cover.
    assert by_key[UNKNOWN_KEY].role == "unclassified"
    assert {by_key[k].role for k in GAS_KEYS} == {"gas"}
    assert by_key["wind_speed"].role == "exogenous_weather"
    failures = {
        d.channel_key: validate_descriptor(d.role, d.quantity, d.unit, d.location)
        for d in descriptors
    }
    assert {k: v for k, v in failures.items() if v is not None} == {}


# Gas aliases the adapter declares as ("gas", key, None, None) through
# is_gas_column, but whose key is not in the closed QUANTITIES list of
# ADR-041 §3.1 (code review N2). Pinned as a known gap so that it stays
# visible: closing it needs channel_roles.py (canonical mapping) or an ADR
# change, which the architect decides. When it is closed, this test fails.
GAS_ALIAS_KEYS = ("measured_no2", "measured_o3", "measured_voc", "carbon_dioxide", "gas_h2s")


def test_gas_alias_descriptors_are_a_known_vocabulary_gap() -> None:
    descriptors = declare_interim(GAS_ALIAS_KEYS)
    assert {(d.role, d.quantity) for d in descriptors} == {("gas", k) for k in GAS_ALIAS_KEYS}
    assert {
        d.channel_key: validate_descriptor(d.role, d.quantity, d.unit, d.location)
        for d in descriptors
    } == {k: "quantity" for k in GAS_ALIAS_KEYS}


@pytest.mark.parametrize(
    ("role", "quantity", "unit", "location", "expected"),
    [
        ("bogus_role", "air_temperature", "°C", None, "role"),
        (None, None, None, None, "role"),
        ("indoor_sensor", None, None, None, "quantity_required"),
        ("heating_circuit", "co2", None, None, "quantity"),
        ("indoor_sensor", "not_a_quantity", None, None, "quantity"),
        ("indoor_sensor", "air_temperature", "ppm", None, "unit"),
        ("exogenous_weather", None, "m/s", None, "unit"),
        ("indoor_sensor", "air_temperature", "°C", "greenhouse 1", "location"),
        ("heating_circuit", "pipe_temperature", "°C", "circuit:" + "x" * 33, "location"),
        ("unclassified", "air_temperature", None, None, "unclassified_fields"),
        ("unclassified", None, "°C", None, "unclassified_fields"),
        ("unclassified", None, None, "meteo", "unclassified_fields"),
        ("unclassified", None, None, None, None),
        ("exogenous_weather", None, None, "meteo", None),
        ("heating_circuit", "pipe_temperature", "°C", "circuit:2", None),
        ("indoor_sensor", "relative_humidity", "%", "compartment:A-1", None),
    ],
)
def test_validate_descriptor_rules(role, quantity, unit, location, expected) -> None:
    assert validate_descriptor(role, quantity, unit, location) == expected


def test_roles_are_imported() -> None:
    assert channel_vocabulary.ROLES is channel_roles.ROLES


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        out = set(obj)
        for v in obj.values():
            out |= _keys(v)
        return out
    if isinstance(obj, list):
        out: set[str] = set()
        for v in obj:
            out |= _keys(v)
        return out
    return set()


def _numbers(obj) -> list:
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in _numbers(v)]
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [n for v in obj for n in _numbers(v)]
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return [obj]
    return []


def test_vocabulary_payload_has_no_ranges() -> None:
    payload = vocabulary_payload()
    keys = _keys(payload)
    assert not [k for k in keys if "range" in k.lower() or "plausible" in k.lower()]
    # No range bound hidden as a value either: the payload carries no number.
    assert _numbers(payload) == []
    assert payload["roles"] == list(channel_roles.ROLES)
    assert [q["quantity"] for q in payload["quantities"]] == list(channel_vocabulary.QUANTITIES)
