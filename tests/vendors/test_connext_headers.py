"""Original Connext headers per channel key (ADR-062 §4, PR-23)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from src.vendors.channel_roles import declare_interim
from src.api.services.llm.types import VENDOR_FIELD_MAX
from src.vendors.connext_headers import VENDOR_FIELD_MAX_CHARS, connext_vendor_fields
from src.vendors.csv_adapter import (
    detect_csv_properties_from_bytes,
    pandas_csv_reader_kwargs,
    parse_raw_rows,
)

TESTS = Path(__file__).resolve().parents[1]
FIXTURE = TESTS / "fixtures" / "native_july_clearsky.csv"
S_ROLES = TESTS / "research" / "relation" / "tables" / "tenant_1_s_roles.json"

# Keys of connext_vendor_fields(July header) that parse_raw_rows does not
# return for the fixture's first rows, each with its reason. Empty: every
# tagged data header of the July file is a stored column.
KEYS_NOT_IN_PARSED_COLUMNS: dict[str, str] = {}


def _july_reader_kwargs() -> dict:
    # Public detector (review N7): no read of the adapter's private _csv_props.
    return pandas_csv_reader_kwargs(detect_csv_properties_from_bytes(FIXTURE.read_bytes()))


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


# --- review N1: the collision rule is the one parse_raw_rows uses ------------

TAGGED_TEMP = "Measured Greenhouse Temp (°C) [connext2:Compartment 1]"


def test_untagged_first_claimant_keeps_the_key_out() -> None:
    # parse_raw_rows stores the untagged 'Temperature' column under the key;
    # the later tagged header must not be returned for data it did not supply.
    assert connext_vendor_fields(["Temperature", TAGGED_TEMP]) == {}


def test_tagged_first_claimant_wins_over_later_untagged() -> None:
    assert connext_vendor_fields([TAGGED_TEMP, "Temperature"]) == {"temperature": TAGGED_TEMP}


def test_timestamp_candidate_header_is_not_returned() -> None:
    # Contains 'time': a timestamp candidate, which parse_raw_rows never stores.
    assert connext_vendor_fields(["Greenhouse Daytime Temp [connext2:Compartment 1]"]) == {}


def test_skipped_timestamp_candidate_claims_no_key() -> None:
    # The first header canonicalizes to 'temperature' but is a timestamp
    # candidate ('time' in it), so the later header is the stored column.
    skipped = "Measured Greenhouse Temp (time) [connext2:Compartment 1]"
    stored = "Greenhouse Temp (°C) [connext2:Compartment 2]"
    assert connext_vendor_fields(["Timestamp", skipped, stored]) == {"temperature": stored}


def test_header_containing_a_timestamp_candidate_name_is_not_returned() -> None:
    # 'Date' is a candidate, so every header containing 'date' is skipped,
    # including one that is not a candidate itself ('update' excludes it).
    assert connext_vendor_fields(["Date", "Last update value [connext2:X]"]) == {}


def test_non_string_entries_are_ignored() -> None:
    assert connext_vendor_fields([None, 3, TAGGED_TEMP]) == {"temperature": TAGGED_TEMP}  # type: ignore[list-item]


def _winning_headers(headers: list[str]) -> dict[str, str]:
    """Key -> header whose data parse_raw_rows stored, found from the data.

    Each column carries values unique to it, so the stored values name the
    header that supplied them.
    """
    n = 3
    data: dict[str, list] = {"Timestamp": ["2026-07-01 00:00", "2026-07-01 00:05", "2026-07-01 00:10"]}
    owner: dict[tuple[float, ...], str] = {}
    for i, h in enumerate(headers):
        values = [float(1000 * (i + 1) + j) for j in range(n)]
        data[h] = values
        owner[tuple(values)] = h
    frame = pd.DataFrame(data, columns=["Timestamp", *headers])
    raw_df, cols = parse_raw_rows(frame)
    out: dict[str, str] = {}
    for key in cols:
        stored = tuple(float(v) for v in raw_df[key])
        # light is converted only for lux/PPFD headers; these are W/m² or none.
        out[key] = owner[stored]
    return out


PARITY_CASES: dict[str, list[str]] = {
    "july": [h for h in pd.read_csv(FIXTURE, nrows=0, sep=";").columns if h != "Timestamp"],
    "untagged_first": ["Temperature", TAGGED_TEMP, "Measured Plant Temp (°C) [connext2:A]"],
    "tagged_first": [TAGGED_TEMP, "Temperature"],
    "candidate_collision": [
        "Measured Greenhouse Temp (time) [connext2:A]",
        "Greenhouse Temp (°C) [connext2:B]",
    ],
    "alias_collision": ["Measured NO [connext2:A]", "NO [connext2:B]"],
    "non_data_and_short": ["Rain [connext2:METEO]", "X [connext2:A]", "Serial number [connext2:A]"],
    "untagged_only": ["Measured Pipe 1 Temp (°C)", "Wind Speed (m/s)"],
}


@pytest.mark.parametrize("case", sorted(PARITY_CASES))
def test_parity_with_parse_raw_rows(case: str) -> None:
    """Review N5: the header rules of connext_vendor_fields are pinned against
    parse_raw_rows itself, so a drift of either copy fails here."""
    headers = PARITY_CASES[case]
    winners = _winning_headers(headers)
    expected = {k: h for k, h in winners.items() if "[connext2:" in h}
    assert connext_vendor_fields(["Timestamp", *headers]) == expected


# --- review N3: a kept header is capped in length ---------------------------


def test_long_header_is_cut_to_the_cap() -> None:
    long = "Measured Plant Temp " + "x" * 400 + " [connext2:Compartment 1]"
    result = connext_vendor_fields([long])
    assert len(result) == 1
    (value,) = result.values()
    assert value == long[:VENDOR_FIELD_MAX_CHARS]
    assert len(value) == VENDOR_FIELD_MAX_CHARS


def test_cap_equals_the_f2_pack_limit_and_july_headers_fit() -> None:
    assert VENDOR_FIELD_MAX_CHARS == VENDOR_FIELD_MAX
    result = connext_vendor_fields(_july_header())
    assert all(v in _july_header() for v in result.values())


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
