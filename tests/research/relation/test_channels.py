"""Channel table -> model plan (ADR-029 §2.1). No tenant data: tables are written here,
plus the two tenant_1 role tables, which hold channel keys and roles only."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.research.injection.corpus import channel_columns, read_raw_csv
from tests.research.relation.channels import (
    ChannelTable,
    build_plan,
    load_table,
)

JULY_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "native_july_clearsky.csv"


def _table(*rows):
    return ChannelTable.from_rows(
        [dict(zip(("channel_key", "role", "status", "sources"), r)) for r in rows]
    )


def test_derived_and_duplicate_channels_are_not_predictors_of_their_source():
    table = _table(
        ("temperature", "indoor_sensor", "measured", ()),
        ("humidity", "indoor_sensor", "measured", ()),
        ("plant_temp", "indoor_sensor", "measured", ()),
        ("hd", "derived", "derived", ("temperature", "humidity")),
        ("tair", "indoor_sensor", "duplicate", ("temperature",)),
        ("outdoor_temp", "exogenous_weather", "measured", ()),
    )
    plan = build_plan(table)
    assert set(plan.target_keys) == {"temperature", "humidity", "plant_temp"}
    temp = plan.for_target("temperature")
    assert "hd" not in temp.inputs and "tair" not in temp.inputs
    assert set(temp.inputs) == {"humidity", "plant_temp", "outdoor_temp"}
    rh = plan.for_target("humidity")
    assert "hd" not in rh.inputs
    # Not derived from the plant temperature: allowed as its predictor.
    assert "hd" in plan.for_target("plant_temp").inputs
    # The optimistic run of ADR-029 §2.1 lifts the exclusion, and only it.
    optimistic = build_plan(table, include_related=True)
    assert "hd" in optimistic.for_target("temperature").inputs
    assert "tair" in optimistic.for_target("temperature").inputs


def test_covariates_are_never_targets():
    table = _table(
        ("temperature", "indoor_sensor", "measured", ()),
        ("outdoor_temp", "exogenous_weather", "measured", ()),
        ("heating_setpoint", "setpoint", "measured", ()),
        ("vent", "actuator_state", "measured", ()),
        ("pipe", "heating_circuit", "measured", ()),
    )
    plan = build_plan(table)
    assert plan.target_keys == ("temperature",)
    tp = plan.for_target("temperature")
    assert set(tp.covariates) == {"outdoor_temp", "heating_setpoint", "vent"}
    assert tp.predictors == ("pipe",)
    # A site of covariates only has no target at all.
    covariates_only = build_plan(
        _table(
            ("outdoor_temp", "exogenous_weather", "measured", ()),
            ("vent", "actuator_state", "measured", ()),
        )
    )
    assert not covariates_only.has_model
    assert covariates_only.reason


def test_single_channel_site_has_no_model_and_a_reason():
    plan = build_plan(_table(("temperature", "indoor_sensor", "measured", ())))
    assert not plan.has_model
    assert plan.targets == ()
    assert "at least 2" in plan.reason
    # A duplicate or a placeholder is not a second channel.
    plan = build_plan(
        _table(
            ("temperature", "indoor_sensor", "measured", ()),
            ("tair", "indoor_sensor", "duplicate", ("temperature",)),
            ("co2", "indoor_sensor", "placeholder", ()),
        )
    )
    assert not plan.has_model and "at least 2" in plan.reason
    # A channel of the table that the frame lacks does not count either.
    plan = build_plan(
        _table(
            ("temperature", "indoor_sensor", "measured", ()),
            ("humidity", "indoor_sensor", "measured", ()),
        ),
        available=["temperature"],
    )
    assert not plan.has_model and plan.ignored["humidity"] == "absent from the frame"


def test_unclassified_channel_is_ignored():
    table = _table(
        ("temperature", "indoor_sensor", "measured", ()),
        ("humidity", "indoor_sensor", "measured", ()),
        ("mystery", "unclassified", "measured", ()),
    )
    plan = build_plan(table)
    assert "mystery" not in plan.target_keys
    assert all("mystery" not in t.inputs for t in plan.targets)
    assert "mystery" in plan.ignored
    assert "mystery" not in plan.channels()
    # An unclassified channel does not make a site of one channel into two.
    single = build_plan(
        _table(("temperature", "indoor_sensor", "measured", ()), ("mystery", "unclassified", "measured", ()))
    )
    assert not single.has_model


def test_unknown_role_or_status_is_rejected():
    with pytest.raises(ValueError):
        _table(("x", "thermometer", "measured", ()))
    with pytest.raises(ValueError):
        _table(("x", "indoor_sensor", "fine", ()))
    with pytest.raises(ValueError):
        _table(("x", "derived", "derived", ()))  # derived without sources


@pytest.fixture(scope="module")
def july_channels():
    return sorted(channel_columns(read_raw_csv(JULY_FIXTURE)))


def test_tenant_tables_cover_the_connext_header(july_channels):
    for name in ("tenant_1_s_interim", "tenant_1_s_roles"):
        table = load_table(name)
        assert sorted(r.channel_key for r in table.rows) == july_channels
        hd = next(r for r in table.rows if r.channel_key == "measured_hd")
        assert hd.status == "derived" and set(hd.sources) == {"temperature", "humidity"}


def test_s_interim_plan(july_channels):
    plan = build_plan(load_table("tenant_1_s_interim"), july_channels)
    assert set(plan.target_keys) == {"temperature", "humidity"}
    for tp in plan.targets:
        assert set(tp.covariates) == {"outdoor_temp", "wind_speed"}
        assert "light" not in tp.inputs and "measured_hd" not in tp.inputs
    assert plan.for_target("temperature").predictors == ("humidity",)


def test_s_roles_plan(july_channels):
    plan = build_plan(load_table("tenant_1_s_roles"), july_channels)
    assert set(plan.target_keys) == {"temperature", "humidity", "measured_plant_temp"}
    temp = plan.for_target("temperature")
    assert "light" in temp.covariates
    assert {"measured_screen_1", "measured_leeward_vent_2", "calculated_heating_temp", "rain"} <= set(
        temp.covariates
    )
    assert {"measured_pipe_1_temp", "measured_pipe_2_temp", "measured_plant_temp", "humidity"} <= set(
        temp.predictors
    )
    for target in ("temperature", "humidity"):
        assert "measured_hd" not in plan.for_target(target).inputs
    assert "measured_hd" in plan.for_target("measured_plant_temp").inputs
    for weather in ("light", "rain", "outdoor_temp", "wind_speed"):
        assert weather not in plan.target_keys
