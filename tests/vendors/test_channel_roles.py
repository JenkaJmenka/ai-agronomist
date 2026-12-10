import dataclasses

import pytest

from src.vendors.channel_roles import ROLES, ChannelDescriptor, declare_interim


def _one(key):
    (d,) = declare_interim([key])
    return d


def test_roles_vocabulary():
    assert ROLES == (
        "indoor_sensor", "heating_circuit", "actuator_state", "setpoint",
        "exogenous_weather", "derived", "gas", "fertigation", "unclassified",
    )


def test_interim_map_canonical_keys():
    expected = {
        "temperature": ("indoor_sensor", "air_temperature", "°C", None),
        "humidity": ("indoor_sensor", "relative_humidity", "%", None),
        "co2": ("indoor_sensor", "co2", "ppm", None),
        "vpd": ("derived", "vapour_pressure_deficit", "kPa", None),
        "light": ("exogenous_weather", "global_radiation", None, "meteo"),
    }
    for key, want in expected.items():
        d = _one(key)
        assert (d.role, d.quantity, d.unit, d.location) == want


def test_light_lookalike_keys_stay_unclassified():
    # ADR-038 §2: the map has one exact key 'light', no substring rule.
    assert _one("light").role == "exogenous_weather"
    for key in ("light_intensity", "lights", "light_2", "par"):
        d = _one(key)
        assert (d.role, d.quantity, d.unit, d.location) == (
            "unclassified", None, None, None,
        ), key


def test_weather_keys_are_exogenous():
    for key in ("outdoor_temp", "wind_speed"):
        d = _one(key)
        assert d.role == "exogenous_weather"
        assert d.location == "meteo"


def test_gas_key():
    d = _one("c2h4")
    assert d.role == "gas"
    assert d.quantity == "c2h4"


def test_co2_is_never_gas():
    assert _one("co2").role == "indoor_sensor"


def test_unknown_keys_unclassified():
    # ADR-034 §2 "Index only": the patterns generalise over the number and
    # nothing else, so these keys stay unclassified.
    for key in ("weird_col", "measured_pipe_temp", "measured_vent_2",
                "measured_pipe_1_temp_avg", "measured_greenhouse_temp"):
        d = _one(key)
        assert d.role == "unclassified", key
        assert d.quantity is None, key
        assert (d.unit, d.location) == (None, None), key


# ADR-034 §2: (role, quantity, unit, location) of the interim Connext keys.
CONNEXT_ROLES = {
    "measured_hd": ("indoor_sensor", "humidity_deficit", "g/m³", None),
    "measured_plant_temp": ("indoor_sensor", "canopy_temperature", "°C", None),
    "calculated_heating_temp": ("setpoint", "heating_temperature_setpoint", "°C", None),
    "measured_pipe_1_temp": ("heating_circuit", "pipe_temperature", "°C", "circuit:1"),
    "measured_pipe_2_temp": ("heating_circuit", "pipe_temperature", "°C", "circuit:2"),
    "measured_pipe_12_temp": ("heating_circuit", "pipe_temperature", "°C", "circuit:12"),
    "measured_screen_1": ("actuator_state", "screen_position", "%", None),
    "measured_leeward_vent_2": ("actuator_state", "vent_position", "%", None),
    # contains "wind": must not fall through to exogenous_weather
    "measured_windward_vent_1": ("actuator_state", "vent_position", "%", None),
}


@pytest.mark.parametrize("key", sorted(CONNEXT_ROLES))
def test_connext_keys_have_roles(key):
    d = _one(key)
    assert (d.role, d.quantity, d.unit, d.location) == CONNEXT_ROLES[key]
    assert (d.vendor_field, d.declared_by) == (None, "adapter")


def test_output_sorted_distinct_with_null_vendor_field():
    out = declare_interim(["vpd", "co2", "vpd", "co2", "temperature"])
    assert [d.channel_key for d in out] == ["co2", "temperature", "vpd"]
    assert all(d.vendor_field is None and d.declared_by == "adapter" for d in out)


def test_descriptor_is_frozen():
    d = _one("co2")
    assert isinstance(d, ChannelDescriptor)
    with pytest.raises(dataclasses.FrozenInstanceError):
        d.role = "gas"  # type: ignore[misc]
