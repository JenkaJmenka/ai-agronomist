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
        "light": ("unclassified", None, "W/m²", None),
    }
    for key, want in expected.items():
        d = _one(key)
        assert (d.role, d.quantity, d.unit, d.location) == want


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
    for key in ("measured_plant_temp", "measured_hd",
                "calculated_heating_temp", "measured_screen_1"):
        d = _one(key)
        assert d.role == "unclassified"
        assert d.quantity is None


def test_output_sorted_distinct_with_null_vendor_field():
    out = declare_interim(["vpd", "co2", "vpd", "co2", "temperature"])
    assert [d.channel_key for d in out] == ["co2", "temperature", "vpd"]
    assert all(d.vendor_field is None and d.declared_by == "adapter" for d in out)


def test_descriptor_is_frozen():
    d = _one("co2")
    assert isinstance(d, ChannelDescriptor)
    with pytest.raises(dataclasses.FrozenInstanceError):
        d.role = "gas"  # type: ignore[misc]
