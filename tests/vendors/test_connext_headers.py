"""Original Connext headers per channel key (ADR-062 §4, PR-23)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.vendors.channel_roles import declare_interim
from src.vendors.connext_headers import connext_vendor_fields
from src.vendors.csv_adapter import CSVAdapter, pandas_csv_reader_kwargs, parse_raw_rows

TESTS = Path(__file__).resolve().parents[1]
FIXTURE = TESTS / "fixtures" / "native_july_clearsky.csv"
S_ROLES = TESTS / "research" / "relation" / "tables" / "tenant_1_s_roles.json"

# Keys of connext_vendor_fields(July header) that parse_raw_rows does not
# return for the fixture's first rows, each with its reason. Empty: every
# tagged data header of the July file is a stored column.
KEYS_NOT_IN_PARSED_COLUMNS: dict[str, str] = {}


def _july_reader_kwargs() -> dict:
    adapter = CSVAdapter({"filepath": str(FIXTURE)})
    adapter.connect()
    return pandas_csv_reader_kwargs(adapter._csv_props)


def _july_header() -> list[str]:
    return list(pd.read_csv(FIXTURE, nrows=0, **_july_reader_kwargs()).columns)


def test_keys_cover_parse_raw_rows_columns() -> None:
    head = pd.read_csv(FIXTURE, nrows=50, **_july_reader_kwargs())
    raw_df, parsed_cols = parse_raw_rows(head)
    assert not raw_df.empty
    assert parsed_cols
    result = connext_vendor_fields(list(head.columns))
    missing = [c for c in parsed_cols if c not in result]
    assert missing == [], missing
    extra = {k for k in result if k not in parsed_cols}
    assert extra == set(KEYS_NOT_IN_PARSED_COLUMNS), extra


def test_value_is_the_original_header() -> None:
    result = connext_vendor_fields(_july_header())
    assert result["light"] == "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]"
    assert (
        result["temperature"]
        == "Measured Greenhouse Temp (°C) [connext2:Compartment 1]"
    )


def test_header_without_connext_tag_is_not_returned() -> None:
    assert connext_vendor_fields(["Measured Pipe 1 Temp (°C)"]) == {}


def test_non_data_header_is_not_returned() -> None:
    assert connext_vendor_fields(["Rain [connext2:METEO]"]) == {}


def test_first_header_wins_on_key_collision() -> None:
    first = "Measured Greenhouse Temp (°C) [connext2:Compartment 1]"
    second = "Greenhouse Temp (°C) [connext2:Compartment 2]"
    assert connext_vendor_fields([first, second]) == {"temperature": first}


def test_timestamp_header_without_tag_is_not_returned() -> None:
    assert "timestamp" not in connext_vendor_fields(_july_header())


# --- agreement with the spike's S-roles table (ADR-062 §4, spec part 5) ------

AGREEING = (
    "temperature",
    "humidity",
    "measured_plant_temp",
    "measured_pipe_1_temp",
    "measured_pipe_2_temp",
    "calculated_heating_temp",
    "measured_screen_1",
    "measured_leeward_vent_2",
    "light",
)

# Known differences between the product's interim declaration and the S-roles
# table. None is fixed by PR-23; each is checked below to still be a difference.
KNOWN_DIFFERENCES: dict[str, str] = {
    "rain": "parse_raw_rows drops 'Rain' as non-data (_NON_DATA_PATTERNS), so "
    "the product has no rain channel",
    "measured_hd": "the table marks it derived from temperature and humidity; "
    "the product declares indoor_sensor / humidity_deficit, and PR-19 keeps it "
    "out of the humidity model by its quantity (ADR-033 §1)",
    "outdoor_temp": "table quantity outdoor_temperature; the product declares "
    "exogenous_weather / air_temperature (ADR-049 §2)",
    "wind_speed": "table quantity wind_speed; the product declares "
    "exogenous_weather with quantity None",
}


def test_inventory_roles_agree_with_spike_s_roles_table() -> None:
    if not S_ROLES.is_file():
        pytest.fail(f"S-roles table not found: {S_ROLES}")
    table = {
        c["channel_key"]: (c["role"], c["quantity"])
        for c in json.loads(S_ROLES.read_text(encoding="utf-8"))["channels"]
    }
    keys = connext_vendor_fields(_july_header())
    product = {d.channel_key: (d.role, d.quantity) for d in declare_interim(keys)}

    # Every channel of the table is either agreeing or a listed difference.
    assert set(table) == set(AGREEING) | set(KNOWN_DIFFERENCES)
    assert not set(AGREEING) & set(KNOWN_DIFFERENCES)

    for key in AGREEING:
        assert key in product, key
        assert product[key] == table[key], (key, product[key], table[key])

    # Each listed difference is still a difference, as described.
    assert "rain" not in product
    assert product["measured_hd"] == ("indoor_sensor", "humidity_deficit")
    assert table["measured_hd"] == ("derived", "humidity_deficit")
    assert product["outdoor_temp"] == ("exogenous_weather", "air_temperature")
    assert table["outdoor_temp"] == ("exogenous_weather", "outdoor_temperature")
    assert product["wind_speed"] == ("exogenous_weather", None)
    assert table["wind_speed"] == ("exogenous_weather", "wind_speed")
    for key in KNOWN_DIFFERENCES:
        assert product.get(key) != table[key], key
