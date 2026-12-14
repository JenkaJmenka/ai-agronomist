"""Relation catalogue and its expansion over a site's channels (ADR-064 §3, §4, RG-1)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pandas as pd

from src.models.site_detection import relation_catalogue as rc
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import (
    CATALOGUE,
    CATALOGUE_REVIEWED_ON,
    CATALOGUE_VERSION,
    CONDITIONS,
    GROUPS,
    KINDS,
    REVIEW_STATUSES,
    SIGNS,
    SOURCES,
    entry_by_id,
    expand_catalogue,
    render_catalogue_text,
    review_counts,
)
from src.vendors.channel_roles import ROLES, declare_interim
from src.vendors.channel_vocabulary import QUANTITIES, ROLE_QUANTITIES
from src.vendors.connext_headers import connext_vendor_fields
from src.vendors.csv_adapter import (
    detect_csv_properties_from_bytes,
    pandas_csv_reader_kwargs,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_july_clearsky.csv"

BINDABLE_IDS = [
    "radiation_heats_air",
    "radiation_heats_canopy",
    "outdoor_drives_indoor_temperature",
    "canopy_follows_air",
    "pipe_heats_air",
    "heating_setpoint_drives_pipe",
    "heating_setpoint_lifts_air",
    "air_temperature_lowers_rh",
    "air_temperature_raises_deficit",
    "rh_defines_deficit",
    "pipe_dries_air",
    "outdoor_rh_drives_indoor_rh",
    "vent_lowers_rh",
    "vent_cools_air",
    "air_temperature_opens_vent",
    "ventilation_setpoint_closes_vent",
    "rain_closes_vent",
    "wind_cools_air",
    "vent_lowers_co2",
    "screen_keeps_heat_at_night",
    "screen_shades_canopy",
    "radiation_moves_screen",
    "outdoor_light_drives_indoor_light",
    "screen_dims_indoor_light",
    "radiation_lowers_co2",
    "co2_setpoint_lifts_co2",
]
RESERVED_IDS = [
    "irrigation_wets_substrate",
    "irrigation_produces_drain",
    "radiation_drives_irrigation",
    "irrigation_dilutes_substrate_ec",
]


def _ch(key, role, quantity, location="", status="measured"):
    return ChannelBinding(
        channel_key=key, role=role, quantity=quantity, unit="", location=location, status=status
    )


def _rich_site(keys=None):
    """A site with one channel of most catalogue quantities, keyed opaquely."""
    descriptors = [
        ("exogenous_weather", "global_radiation", "meteo"),
        ("exogenous_weather", "air_temperature", "meteo"),
        ("exogenous_weather", "relative_humidity", "meteo"),
        ("indoor_sensor", "air_temperature", ""),
        ("indoor_sensor", "relative_humidity", ""),
        ("indoor_sensor", "canopy_temperature", ""),
        ("indoor_sensor", "humidity_deficit", ""),
        ("heating_circuit", "pipe_temperature", "circuit:1"),
        ("actuator_state", "vent_position", ""),
        ("actuator_state", "screen_position", ""),
        ("setpoint", "heating_temperature_setpoint", ""),
        ("indoor_sensor", "co2", ""),
    ]
    if keys is None:
        keys = [f"c{i:02d}" for i in range(1, len(descriptors) + 1)]
    return [_ch(k, r, q, loc) for k, (r, q, loc) in zip(keys, descriptors)]


def _ids(hyps):
    return {h.relation_id for h in hyps}


def test_catalogue_ids_are_the_adr_064_list():
    assert CATALOGUE_VERSION == "adr-064.1"
    assert [e.id for e in CATALOGUE if e.bindable] == BINDABLE_IDS
    assert [e.id for e in CATALOGUE if not e.bindable] == RESERVED_IDS
    assert [e.id for e in CATALOGUE] == BINDABLE_IDS + RESERVED_IDS
    for entry_id in BINDABLE_IDS + RESERVED_IDS:
        assert entry_by_id(entry_id).id == entry_id


def test_every_entry_uses_the_closed_vocabularies():
    assert SIGNS == ("positive", "negative", "either")
    assert CONDITIONS == ("always", "day", "night")
    assert KINDS == ("physical", "control", "identity")
    assert GROUPS == ("temperature", "humidity", "ventilation", "light", "irrigation")
    assert SOURCES == ("catalogue", "llm", "control")
    assert REVIEW_STATUSES == ("unreviewed", "confirmed", "changed", "struck")
    for e in CATALOGUE:
        assert e.sign in SIGNS, e.id
        assert e.condition in CONDITIONS, e.id
        assert e.kind in KINDS, e.id
        assert e.group in GROUPS, e.id
        assert e.review_status in REVIEW_STATUSES, e.id
        assert 0 <= e.lag_min_minutes <= e.lag_max_minutes, e.id
        assert e.explanation.strip(), e.id
        assert e.driver.roles and e.driver.quantities, e.id
        assert e.response.roles and e.response.quantities, e.id
    for e in CATALOGUE:
        assert (e.group == "irrigation") == (not e.bindable), e.id


def test_every_bindable_entry_uses_roles_and_quantities_of_the_vocabulary():
    for e in CATALOGUE:
        if not e.bindable:
            continue
        for selector in (e.driver, e.response):
            for role in selector.roles:
                assert role in ROLES, (e.id, role)
                assert role != "unclassified", e.id
            for q in selector.quantities:
                assert q in QUANTITIES, (e.id, q)
                assert any(q in ROLE_QUANTITIES[r] for r in selector.roles), (e.id, q)


def test_reserved_entries_name_a_quantity_outside_the_vocabulary():
    for entry_id in RESERVED_IDS:
        e = entry_by_id(entry_id)
        assert e.bindable is False
        assert e.group == "irrigation"
        named = set(e.driver.quantities) | set(e.response.quantities)
        assert named - set(QUANTITIES), entry_id


def test_reserved_entries_never_expand():
    reserved = [entry_by_id(i) for i in RESERVED_IDS]
    # A site that carries every quantity the reserved entries name, under
    # their roles: the entries still give nothing.
    channels = []
    n = 0
    for e in reserved:
        for sel in (e.driver, e.response):
            for role in sel.roles:
                for q in sel.quantities:
                    n += 1
                    channels.append(_ch(f"c{n:02d}", role, q))
    assert len(channels) >= 4
    assert expand_catalogue(channels, catalogue=reserved) == ()
    assert not _ids(expand_catalogue(channels)) & set(RESERVED_IDS)
    # The same entries made bindable would expand: the test can fail.
    opened = [dataclasses.replace(e, bindable=True) for e in reserved]
    assert _ids(expand_catalogue(channels, catalogue=opened)) == set(RESERVED_IDS)


def test_expansion_binds_by_role_and_quantity_never_by_key():
    opaque = _rich_site()
    misleading_keys = [
        "relative_humidity_out",
        "pipe_temp_1",
        "co2_meteo",
        "humidity_x",  # an indoor air temperature
        "temperature",  # an indoor relative humidity
        "vent_1",
        "screen",
        "light",
        "air_temperature",  # a vent
        "vpd",  # a screen
        "outdoor_temp",
        "heating_setpoint",
    ]
    misleading = _rich_site(misleading_keys)
    rename = {o.channel_key: m.channel_key for o, m in zip(opaque, misleading)}
    expected = {
        dataclasses.replace(h, driver=rename[h.driver], response=rename[h.response])
        for h in expand_catalogue(opaque)
    }
    got = expand_catalogue(misleading)
    assert set(got) == expected
    assert len(got) == len(expected) > 0
    # air_temperature_lowers_rh binds the air temperature keyed 'humidity_x'
    # as driver and the humidity keyed 'temperature' as response.
    hits = [h for h in got if h.relation_id == "air_temperature_lowers_rh"]
    assert [(h.driver, h.response) for h in hits] == [("humidity_x", "temperature")]

    # Quantity matters as well as role: an indoor channel of a quantity the
    # entry does not name is not a driver of it, whatever its role.
    co2_only = [_ch("c01", "indoor_sensor", "co2"), _ch("c02", "indoor_sensor", "relative_humidity")]
    assert expand_catalogue(co2_only) == ()
    # And role matters as well as quantity: a weather air temperature is not
    # the indoor driver of air_temperature_lowers_rh.
    weather_t = [
        _ch("c01", "exogenous_weather", "air_temperature", "meteo"),
        _ch("c02", "indoor_sensor", "relative_humidity"),
    ]
    assert expand_catalogue(weather_t) == ()
    # A weather channel without quantity (empty string) drives nothing.
    no_q = [_ch("c01", "exogenous_weather", ""), _ch("c02", "indoor_sensor", "air_temperature")]
    assert expand_catalogue(no_q) == ()


def test_unclassified_and_unusable_channels_are_never_nodes():
    base = [_ch("c01", "indoor_sensor", "air_temperature"), _ch("c02", "indoor_sensor", "relative_humidity")]
    assert _ids(expand_catalogue(base)) == {"air_temperature_lowers_rh"}
    suspect = [dataclasses.replace(base[0], status="suspect"), base[1]]
    assert _ids(expand_catalogue(suspect)) == {"air_temperature_lowers_rh"}
    for status in ("missing", "derived", "flat", "unknown", ""):
        site = [dataclasses.replace(base[0], status=status), base[1]]
        assert expand_catalogue(site) == (), status
        site = [base[0], dataclasses.replace(base[1], status=status)]
        assert expand_catalogue(site) == (), status
    unclassified = [
        _ch("c01", "unclassified", "air_temperature"),
        _ch("c02", "indoor_sensor", "relative_humidity"),
    ]
    assert expand_catalogue(unclassified) == ()
    # No catalogue selector names 'unclassified', so the check above cannot
    # fail by itself. An entry whose selectors do name it must still give
    # nothing: the exclusion is in the expansion, not only in the data.
    template = entry_by_id("air_temperature_lowers_rh")
    open_entry = dataclasses.replace(
        template,
        driver=rc.ChannelSelector(("unclassified", "indoor_sensor"), ("air_temperature",)),
        response=rc.ChannelSelector(("unclassified", "indoor_sensor"), ("relative_humidity",)),
    )
    assert _ids(expand_catalogue(base, catalogue=(open_entry,))) == {"air_temperature_lowers_rh"}
    assert expand_catalogue(unclassified, catalogue=(open_entry,)) == ()
    unclassified_rh = [base[0], _ch("c02", "unclassified", "relative_humidity")]
    assert expand_catalogue(unclassified_rh, catalogue=(open_entry,)) == ()
    # No node in the rich site's expansion is an unusable or unclassified channel.
    site = _rich_site() + [
        _ch("c90", "unclassified", ""),
        _ch("c91", "indoor_sensor", "air_temperature", status="missing"),
    ]
    keys = {k for h in expand_catalogue(site) for k in (h.driver, h.response)}
    assert "c90" not in keys and "c91" not in keys


def test_different_compartments_are_not_paired_and_unknown_location_is():
    def site(loc_t, loc_rh):
        return [
            _ch("c01", "indoor_sensor", "air_temperature", loc_t),
            _ch("c02", "indoor_sensor", "relative_humidity", loc_rh),
        ]

    assert expand_catalogue(site("compartment:1", "compartment:2")) == ()
    assert _ids(expand_catalogue(site("compartment:1", "compartment:1"))) == {"air_temperature_lowers_rh"}
    for other in ("", "circuit:3", "meteo"):
        assert _ids(expand_catalogue(site("compartment:1", other))) == {"air_temperature_lowers_rh"}, other
        assert _ids(expand_catalogue(site(other, "compartment:2"))) == {"air_temperature_lowers_rh"}, other
    # None is treated like an empty location.
    none_site = [dataclasses.replace(c, location=None) for c in site("", "")]
    none_site[1] = dataclasses.replace(none_site[1], location="compartment:7")
    assert _ids(expand_catalogue(none_site)) == {"air_temperature_lowers_rh"}


def test_contradicting_entries_both_expand():
    site = [_ch("c01", "actuator_state", "vent_position"), _ch("c02", "indoor_sensor", "air_temperature")]
    hyps = expand_catalogue(site)
    by_id = {h.relation_id: h for h in hyps}
    assert set(by_id) == {"vent_cools_air", "air_temperature_opens_vent"}
    assert (by_id["vent_cools_air"].driver, by_id["vent_cools_air"].response) == ("c01", "c02")
    assert by_id["vent_cools_air"].sign == "negative"
    assert (by_id["air_temperature_opens_vent"].driver, by_id["air_temperature_opens_vent"].response) == (
        "c02",
        "c01",
    )
    assert by_id["air_temperature_opens_vent"].sign == "positive"
    for h in hyps:
        e = entry_by_id(h.relation_id)
        assert h.source == "catalogue"
        assert (h.sign, h.lag_min_minutes, h.lag_max_minutes, h.condition, h.kind) == (
            e.sign,
            e.lag_min_minutes,
            e.lag_max_minutes,
            e.condition,
            e.kind,
        )


def test_identity_entries_are_the_two_deficit_entries():
    assert {e.id for e in CATALOGUE if e.kind == "identity"} == {
        "rh_defines_deficit",
        "air_temperature_raises_deficit",
    }


def test_every_entry_of_version_1_is_unreviewed():
    assert len(CATALOGUE) == 30
    assert all(e.review_status == "unreviewed" for e in CATALOGUE)
    assert CATALOGUE_REVIEWED_ON is None
    assert review_counts() == {"unreviewed": 26, "confirmed": 0, "changed": 0, "struck": 0}
    doc = rc.__doc__ or ""
    assert "docs/architecture/relation-catalogue-review.md" in doc
    assert "unreviewed" in doc


def test_struck_entry_never_expands_and_is_not_rendered():
    struck_id = "air_temperature_lowers_rh"
    copy = tuple(
        dataclasses.replace(e, review_status="struck") if e.id == struck_id else e for e in CATALOGUE
    )
    site = _rich_site()
    before = expand_catalogue(site)
    after = expand_catalogue(site, catalogue=copy)
    assert struck_id in _ids(before)
    assert struck_id not in _ids(after)
    assert after == tuple(h for h in before if h.relation_id != struck_id)
    assert review_counts(copy)["struck"] == 1
    assert struck_id in render_catalogue_text()
    text = render_catalogue_text(copy)
    assert struck_id not in text
    for e in CATALOGUE:
        if e.id != struck_id:
            assert e.id in text


def test_confirmed_and_changed_entries_expand_like_unreviewed_ones():
    site = _rich_site()
    before = expand_catalogue(site)
    for status in ("confirmed", "changed"):
        copy = tuple(dataclasses.replace(e, review_status=status) for e in CATALOGUE)
        assert expand_catalogue(site, catalogue=copy) == before, status


def test_expansion_is_sorted_and_deterministic():
    site = _rich_site()
    first = expand_catalogue(site)
    assert isinstance(first, tuple)
    assert len(first) > 10
    assert expand_catalogue(list(reversed(site))) == first
    assert expand_catalogue(tuple(site)) == first
    keys = [(h.driver, h.response, h.relation_id) for h in first]
    assert keys == sorted(keys)
    assert len(set(first)) == len(first)
    assert all(h.driver != h.response for h in first)
    assert all(h.source == "catalogue" for h in first)
    # Two distinct bindings that share one key are one channel: no self-loop.
    same_key = [
        _ch("c01", "indoor_sensor", "air_temperature"),
        _ch("c01", "indoor_sensor", "relative_humidity"),
    ]
    assert expand_catalogue(same_key) == ()
    assert _ids(expand_catalogue([same_key[0], dataclasses.replace(same_key[1], channel_key="c02")])) == {
        "air_temperature_lowers_rh"
    }
    # A catalogue whose ids repeat with different lags still sorts totally:
    # the order does not depend on set iteration.
    # Seven twins make a match by chance of the hash order unlikely (1 in 5040).
    entry = entry_by_id("air_temperature_lowers_rh")
    twins = tuple(dataclasses.replace(entry, lag_min_minutes=m, lag_max_minutes=60) for m in range(7))
    pair = [_ch("c01", "indoor_sensor", "air_temperature"), _ch("c02", "indoor_sensor", "relative_humidity")]
    got = expand_catalogue(pair, catalogue=tuple(reversed(twins)))
    assert [h.lag_min_minutes for h in got] == list(range(7))
    assert expand_catalogue(pair, catalogue=twins) == got


def _july_channels():
    kwargs = pandas_csv_reader_kwargs(detect_csv_properties_from_bytes(FIXTURE.read_bytes()))
    header = list(pd.read_csv(FIXTURE, nrows=0, **kwargs).columns)
    keys = list(connext_vendor_fields(header))
    return [
        ChannelBinding(
            channel_key=d.channel_key,
            role=d.role,
            quantity=d.quantity or "",
            unit=d.unit or "",
            location=d.location or "",
            status="measured",
        )
        for d in declare_interim(keys)
    ]


def test_july_fixture_header_expands():
    channels = _july_channels()
    by_key = {c.channel_key: c for c in channels}
    assert by_key["temperature"].quantity == "air_temperature"
    assert by_key["humidity"].quantity == "relative_humidity"
    hyps = expand_catalogue(channels)
    pairs = {(h.relation_id, h.driver, h.response) for h in hyps}
    assert ("air_temperature_lowers_rh", "temperature", "humidity") in pairs
    assert not any(entry_by_id(h.relation_id).group == "irrigation" for h in hyps)
    assert all(h.source == "catalogue" for h in hyps)


def test_render_text_names_every_entry_and_marks_reserved():
    text = render_catalogue_text()
    lines = text.splitlines()
    assert len(lines) == len(CATALOGUE)
    for e, line in zip(CATALOGUE, lines):
        assert line.startswith(e.id), e.id
        assert e.group in line
        assert f"kind {e.kind}" in line
        if e.bindable:
            assert f"sign {e.sign}" in line
            assert f"condition {e.condition}" in line
            assert f"lag {e.lag_min_minutes}-{e.lag_max_minutes} min" in line
        else:
            # ADR-064 gives no sign, lag or condition for a reserved entry:
            # its placeholder values never reach the prompt (review N3).
            assert "sign " not in line, e.id
            assert "lag " not in line, e.id
            assert "condition " not in line, e.id
            assert f"{e.lag_min_minutes}-{e.lag_max_minutes}" not in line, e.id
        for sel in (e.driver, e.response):
            for role in sel.roles:
                assert role in line, (e.id, role)
            for q in sel.quantities:
                assert q in line, (e.id, q)
        assert ("reserved, not available" in line) == (not e.bindable), e.id
        assert "unreviewed" not in line
