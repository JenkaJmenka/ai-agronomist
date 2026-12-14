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


# ADR-035 §2: keys equal to an entry of a src.config alias tuple.
def _declared(key):
    d = _one(key)
    assert (d.vendor_field, d.declared_by) == (None, "adapter"), key
    return (d.role, d.quantity, d.unit, d.location)


def test_plant_temp_aliases_are_canopy_temperature():
    from src.config import PLANT_TEMP_COLUMN_ALIASES

    assert PLANT_TEMP_COLUMN_ALIASES
    for key in PLANT_TEMP_COLUMN_ALIASES:
        assert _declared(key) == ("indoor_sensor", "canopy_temperature", "°C", None), key


def test_measured_hd_aliases_are_humidity_deficit():
    from src.config import MEASURED_HD_COLUMN_ALIASES

    assert MEASURED_HD_COLUMN_ALIASES
    for key in MEASURED_HD_COLUMN_ALIASES:
        assert _declared(key) == ("indoor_sensor", "humidity_deficit", "g/m³", None), key


def test_heating_setpoint_aliases_use_the_quantity_name_on_main():
    from src.config import SETPOINT_COLUMN_ALIASES

    main_quantity = _one("calculated_heating_temp").quantity
    assert main_quantity == "heating_temperature_setpoint"
    assert SETPOINT_COLUMN_ALIASES
    for key in SETPOINT_COLUMN_ALIASES:
        assert _declared(key) == ("setpoint", main_quantity, "°C", None), key


def test_ventilation_setpoint_aliases_have_role_setpoint():
    from src.config import VENTILATION_SETPOINT_COLUMN_ALIASES

    assert VENTILATION_SETPOINT_COLUMN_ALIASES
    for key in VENTILATION_SETPOINT_COLUMN_ALIASES:
        assert _declared(key) == (
            "setpoint", "ventilation_temperature_setpoint", "°C", None,
        ), key


def test_outdoor_temp_aliases_are_weather_air_temperature():
    from src.config import OUTDOOR_TEMP_COLUMN_ALIASES

    assert OUTDOOR_TEMP_COLUMN_ALIASES
    for key in OUTDOOR_TEMP_COLUMN_ALIASES:
        assert _declared(key) == (
            "exogenous_weather", "air_temperature", "°C", "meteo",
        ), key


def test_alias_lookup_is_exact_and_case_insensitive():
    assert _declared("Plant_Temp") == _declared("plant_temp")
    assert _declared("Plant_Temp")[0] == "indoor_sensor"
    for key in ("plant_temp_2", "my_hd"):
        assert _declared(key) == ("unclassified", None, None, None), key


def test_solar_aliases_get_no_role():
    from src.config import SOLAR_COLUMN_ALIASES

    # Main's ADR-038 §2 (PR 259) declares the exact key 'light' as the meteo light sensor; the other solar names stay unclassified.
    assert "light" in SOLAR_COLUMN_ALIASES
    others = [key for key in SOLAR_COLUMN_ALIASES if key != "light"]
    assert others
    assert _declared("light") == ("exogenous_weather", "global_radiation", None, "meteo")
    for key in others:
        assert _one(key).role == "unclassified", key


def test_wind_speed_has_its_quantity():
    # ADR-064 §15.3.1: the exact key wind_speed gets the quantity; role, unit and location unchanged.
    d = _one("wind_speed")
    assert d == ChannelDescriptor(
        channel_key="wind_speed",
        role="exogenous_weather",
        quantity="wind_speed",
        unit=None,
        location="meteo",
        vendor_field=None,
        declared_by="adapter",
    )


def test_other_wind_named_keys_keep_no_quantity():
    # ADR-064 §15.3.1: an exact key, no substring rule.
    for key in ("wind", "wind_direction", "wind_speed_2", "outdoor_wind_speed"):
        d = _one(key)
        assert (d.role, d.quantity, d.unit, d.location) == (
            "exogenous_weather", None, None, "meteo",
        ), key


def test_wind_quantity_changes_no_site_detector_plan():
    # ADR-064 §15.3.1 item 2-3: no registered detector plans differently with the wind quantity.
    from types import SimpleNamespace

    from src.api.services.site_detection_runner import bindings_from_inventory
    from src.models.site_detection.contracts import Bound
    from src.models.site_detection.registry import registered_detectors

    # The 12 tenant_1 Connext data keys (same tuple as TENANT_1_KEYS in
    # tests/vendors/test_channel_vocabulary.py; copied, not imported across test modules).
    tenant_1_keys = (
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
    # Inventory-shaped rows through the production conversion, so the test follows it.
    bindings = bindings_from_inventory(
        SimpleNamespace(
            channel_key=d.channel_key,
            role=d.role,
            quantity=d.quantity,
            unit=d.unit,
            location=d.location,
            status="measured",
        )
        for d in declare_interim(tenant_1_keys)
    )
    wind = [b for b in bindings if b.channel_key == "wind_speed"]
    assert len(wind) == 1 and wind[0].quantity == "wind_speed"
    without = [
        dataclasses.replace(b, quantity="") if b.channel_key == "wind_speed" else b
        for b in bindings
    ]

    detectors = registered_detectors()
    assert detectors
    seen = set()
    for det in detectors:
        seen.add(det.detector_id)
        with_plan = det.plan(bindings)
        assert with_plan == det.plan(without), det.detector_id
        for entry in with_plan:
            if isinstance(entry, Bound):
                assert "wind_speed" not in entry.channels, det.detector_id
                assert "wind_speed" not in entry.context_channels, det.detector_id
        if det.detector_id == "pair_air_canopy":
            bound = [e for e in with_plan if isinstance(e, Bound)]
            assert len(bound) == 1
            assert sorted(bound[0].channels) == ["measured_plant_temp", "temperature"]
    # Not vacuous: the registry holds pair_air_canopy, so its plan was checked.
    assert "pair_air_canopy" in seen
