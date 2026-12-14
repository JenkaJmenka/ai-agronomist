"""Relation catalogue: typical greenhouse relations as data (ADR-064 §3, §4).

The catalogue is UNVERIFIED: no agronomist has read it yet, so every entry of
version 1 is ``unreviewed``, and the review sheet is
``docs/architecture/relation-catalogue-review.md`` (ADR-064 §3.1).

An entry names a driver and a response, each as a selector of channel roles
and quantities, never as a channel name. ``expand_catalogue`` binds the
entries over one site's channels by role and quantity only; a channel key is
an opaque identifier and is never read to decide anything. Nothing in the
product calls this module in stage 1 (ADR-064 §8): no detector is registered.

Data and pure functions only. This module imports nothing from the vendor,
API or database packages: the vendor role module already imports
``src.models``, so the other direction would make a cycle. A test compares
the roles and quantities here with the channel vocabulary instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from src.config import SITE_DETECTOR_USABLE_STATUSES
from src.models.site_detection.contracts import ChannelBinding

CATALOGUE_VERSION: str = "adr-064.1"
# Date of the last agronomist review (ADR-064 §3.1); None: never reviewed.
CATALOGUE_REVIEWED_ON: Optional[str] = None

SIGNS: Tuple[str, ...] = ("positive", "negative", "either")
CONDITIONS: Tuple[str, ...] = ("always", "day", "night")
KINDS: Tuple[str, ...] = ("physical", "control", "identity")
GROUPS: Tuple[str, ...] = ("temperature", "humidity", "ventilation", "light", "irrigation")
SOURCES: Tuple[str, ...] = ("catalogue", "llm", "control")
REVIEW_STATUSES: Tuple[str, ...] = ("unreviewed", "confirmed", "changed", "struck")

# Role names as the channel vocabulary spells them (ADR-016 §2.1).
_WEATHER = "exogenous_weather"
_INDOOR = "indoor_sensor"
_HEATING = "heating_circuit"
_ACTUATOR = "actuator_state"
_SETPOINT = "setpoint"
_DERIVED = "derived"
_FERTIGATION = "fertigation"
_UNCLASSIFIED = "unclassified"

_COMPARTMENT_PREFIX = "compartment:"


@dataclass(frozen=True)
class ChannelSelector:
    """A channel matches when its role is in ``roles`` AND its quantity in ``quantities``."""

    roles: Tuple[str, ...]
    quantities: Tuple[str, ...]

    def matches(self, channel: ChannelBinding) -> bool:
        return channel.role in self.roles and channel.quantity in self.quantities


@dataclass(frozen=True)
class RelationEntry:
    """One typical relation: the driver moves, the response follows (ADR-064 §3)."""

    id: str
    group: str
    driver: ChannelSelector
    response: ChannelSelector
    sign: str
    lag_min_minutes: int
    lag_max_minutes: int
    condition: str
    kind: str
    bindable: bool
    explanation: str
    review_status: str = "unreviewed"


@dataclass(frozen=True)
class Hypothesis:
    """A directed edge between two channels of one site (ADR-064 §4).

    ``driver`` and ``response`` are channel keys; ``relation_id`` is None for a
    novel edge; ``source`` is one of ``SOURCES``.
    """

    driver: str
    response: str
    relation_id: Optional[str]
    sign: str
    lag_min_minutes: int
    lag_max_minutes: int
    condition: str
    kind: str
    source: str


def _sel(roles: Iterable[str], quantities: Iterable[str]) -> ChannelSelector:
    return ChannelSelector(tuple(roles), tuple(quantities))


_RADIATION = ("global_radiation", "par")
# The ADR writes the indoor light response as `par`/`global_radiation`.
_INDOOR_LIGHT = ("par", "global_radiation")
_DEFICIT = ("humidity_deficit", "vapour_pressure_deficit")


def _entry(
    entry_id: str,
    group: str,
    driver: ChannelSelector,
    response: ChannelSelector,
    sign: str,
    lag: Tuple[int, int],
    condition: str,
    kind: str,
    explanation: str,
    bindable: bool = True,
) -> RelationEntry:
    return RelationEntry(
        id=entry_id,
        group=group,
        driver=driver,
        response=response,
        sign=sign,
        lag_min_minutes=lag[0],
        lag_max_minutes=lag[1],
        condition=condition,
        kind=kind,
        bindable=bindable,
        explanation=explanation,
        review_status="unreviewed",
    )


# Version 1: the 26 bindable rows of the table in ADR-064 §3, in its order,
# then the four reserved irrigation entries. The lag ranges are the ADR's
# typed values, not tuned ones.
CATALOGUE: Tuple[RelationEntry, ...] = (
    _entry(
        "radiation_heats_air", "temperature",
        _sel([_WEATHER], _RADIATION), _sel([_INDOOR], ["air_temperature"]),
        "positive", (0, 120), "day", "physical",
        "Sunlight coming into the greenhouse warms the air inside.",
    ),
    _entry(
        "radiation_heats_canopy", "temperature",
        _sel([_WEATHER], _RADIATION), _sel([_INDOOR], ["canopy_temperature"]),
        "positive", (0, 60), "day", "physical",
        "Sunlight falling on the plants warms the leaves.",
    ),
    _entry(
        "outdoor_drives_indoor_temperature", "temperature",
        _sel([_WEATHER], ["air_temperature"]), _sel([_INDOOR], ["air_temperature"]),
        "positive", (0, 180), "always", "physical",
        "When it gets warmer or colder outside, the air inside follows through the walls and roof.",
    ),
    _entry(
        "canopy_follows_air", "temperature",
        _sel([_INDOOR], ["air_temperature"]), _sel([_INDOOR], ["canopy_temperature"]),
        "positive", (0, 30), "always", "physical",
        "The leaves warm up and cool down with the air around them.",
    ),
    _entry(
        "pipe_heats_air", "temperature",
        _sel([_HEATING], ["pipe_temperature"]), _sel([_INDOOR], ["air_temperature"]),
        "positive", (15, 180), "night", "physical",
        "Hot heating pipes warm the air of the greenhouse.",
    ),
    _entry(
        "heating_setpoint_drives_pipe", "temperature",
        _sel([_SETPOINT], ["heating_temperature_setpoint"]), _sel([_HEATING], ["pipe_temperature"]),
        "positive", (0, 120), "always", "control",
        "When the heating target goes up, the climate computer sends hotter water through the pipes.",
    ),
    _entry(
        "heating_setpoint_lifts_air", "temperature",
        _sel([_SETPOINT], ["heating_temperature_setpoint"]), _sel([_INDOOR], ["air_temperature"]),
        "positive", (0, 180), "night", "control",
        "When the heating target goes up, the air is heated until it gets warmer.",
    ),
    _entry(
        "air_temperature_lowers_rh", "humidity",
        _sel([_INDOOR], ["air_temperature"]), _sel([_INDOOR], ["relative_humidity"]),
        "negative", (0, 30), "always", "physical",
        "Warmer air can hold more water, so the same moisture reads as a lower relative humidity.",
    ),
    _entry(
        "air_temperature_raises_deficit", "humidity",
        _sel([_INDOOR], ["air_temperature"]), _sel([_INDOOR, _DERIVED], _DEFICIT),
        "positive", (0, 30), "always", "identity",
        "The moisture deficit is calculated from air temperature, so it rises when the air warms.",
    ),
    _entry(
        "rh_defines_deficit", "humidity",
        _sel([_INDOOR], ["relative_humidity"]), _sel([_INDOOR, _DERIVED], _DEFICIT),
        "negative", (0, 15), "always", "identity",
        "The moisture deficit is calculated from relative humidity, so it falls when humidity rises.",
    ),
    _entry(
        "pipe_dries_air", "humidity",
        _sel([_HEATING], ["pipe_temperature"]), _sel([_INDOOR], ["relative_humidity"]),
        "negative", (15, 180), "night", "physical",
        "Heating with the pipes dries the air of the greenhouse.",
    ),
    _entry(
        "outdoor_rh_drives_indoor_rh", "humidity",
        _sel([_WEATHER], ["relative_humidity"]), _sel([_INDOOR], ["relative_humidity"]),
        "positive", (0, 180), "always", "physical",
        "Damp or dry weather outside makes the air inside damper or drier.",
    ),
    _entry(
        "vent_lowers_rh", "ventilation",
        _sel([_ACTUATOR], ["vent_position"]), _sel([_INDOOR], ["relative_humidity"]),
        "negative", (0, 60), "always", "physical",
        "Opening the vents lets moist air out, so the humidity inside drops.",
    ),
    _entry(
        "vent_cools_air", "ventilation",
        _sel([_ACTUATOR], ["vent_position"]), _sel([_INDOOR], ["air_temperature"]),
        "negative", (0, 60), "day", "physical",
        "Opening the vents lets warm air out, so the air inside cools.",
    ),
    _entry(
        "air_temperature_opens_vent", "ventilation",
        _sel([_INDOOR], ["air_temperature"]), _sel([_ACTUATOR], ["vent_position"]),
        "positive", (0, 30), "always", "control",
        "When the air gets warm, the climate computer opens the vents.",
    ),
    _entry(
        "ventilation_setpoint_closes_vent", "ventilation",
        _sel([_SETPOINT], ["ventilation_temperature_setpoint"]), _sel([_ACTUATOR], ["vent_position"]),
        "negative", (0, 60), "always", "control",
        "When the venting target goes up, the climate computer keeps the vents more closed.",
    ),
    _entry(
        "rain_closes_vent", "ventilation",
        _sel([_WEATHER], ["rain"]), _sel([_ACTUATOR], ["vent_position"]),
        "negative", (0, 30), "always", "control",
        "When it rains, the climate computer closes the vents.",
    ),
    _entry(
        "wind_cools_air", "ventilation",
        _sel([_WEATHER], ["wind_speed"]), _sel([_INDOOR], ["air_temperature"]),
        "negative", (0, 60), "always", "physical",
        "Strong wind carries heat away from the greenhouse, so the air inside cools.",
    ),
    _entry(
        "vent_lowers_co2", "ventilation",
        _sel([_ACTUATOR], ["vent_position"]), _sel([_INDOOR], ["co2"]),
        "negative", (0, 60), "day", "physical",
        "Opening the vents lets carbon dioxide out, so its level inside drops.",
    ),
    _entry(
        "screen_keeps_heat_at_night", "light",
        _sel([_ACTUATOR], ["screen_position"]), _sel([_INDOOR], ["air_temperature"]),
        "positive", (0, 120), "night", "physical",
        "A closed screen at night keeps heat in, so the air stays warmer.",
    ),
    _entry(
        "screen_shades_canopy", "light",
        _sel([_ACTUATOR], ["screen_position"]), _sel([_INDOOR], ["canopy_temperature"]),
        "negative", (0, 60), "day", "physical",
        "A closed screen by day shades the plants, so the leaves stay cooler.",
    ),
    _entry(
        "radiation_moves_screen", "light",
        _sel([_WEATHER], _RADIATION), _sel([_ACTUATOR], ["screen_position"]),
        "either", (0, 60), "day", "control",
        "The climate computer opens or closes the screen as the sunlight changes.",
    ),
    _entry(
        "outdoor_light_drives_indoor_light", "light",
        _sel([_WEATHER], _RADIATION), _sel([_INDOOR], _INDOOR_LIGHT),
        "positive", (0, 15), "day", "physical",
        "More sunlight outside means more light inside.",
    ),
    _entry(
        "screen_dims_indoor_light", "light",
        _sel([_ACTUATOR], ["screen_position"]), _sel([_INDOOR], _INDOOR_LIGHT),
        "negative", (0, 15), "day", "physical",
        "Closing the screen lets less light reach the inside.",
    ),
    _entry(
        "radiation_lowers_co2", "light",
        _sel([_WEATHER], _RADIATION), _sel([_INDOOR], ["co2"]),
        "negative", (0, 120), "day", "physical",
        "In sunlight the plants take up carbon dioxide, so its level inside drops.",
    ),
    _entry(
        "co2_setpoint_lifts_co2", "light",
        _sel([_SETPOINT], ["co2_setpoint"]), _sel([_INDOOR], ["co2"]),
        "positive", (0, 60), "day", "control",
        "When the carbon dioxide target goes up, dosing raises its level inside.",
    ),
    # Reserved (ADR-064 §3, §13 question 3): each names a quantity the channel
    # vocabulary does not have, so these never produce a hypothesis. ADR-064
    # gives no sign, lag or condition for them; the values below are
    # placeholders that fill the fields only. render_catalogue_text leaves
    # them out, so they never reach a prompt (review RG-1 N3, option a).
    _entry(
        "irrigation_wets_substrate", "irrigation",
        _sel([_ACTUATOR], ["irrigation_event"]), _sel([_INDOOR], ["substrate_water_content"]),
        "positive", (0, 30), "always", "physical",
        "Each watering makes the growing medium wetter.",
        bindable=False,
    ),
    _entry(
        "irrigation_produces_drain", "irrigation",
        _sel([_ACTUATOR], ["irrigation_event"]), _sel([_INDOOR], ["drain_volume"]),
        "positive", (0, 60), "always", "physical",
        "Part of each watering runs out of the growing medium as drain water.",
        bindable=False,
    ),
    _entry(
        "radiation_drives_irrigation", "irrigation",
        _sel([_WEATHER], _RADIATION), _sel([_ACTUATOR], ["irrigation_event"]),
        "positive", (0, 120), "day", "control",
        "The more sunlight, the more often the plants are watered.",
        bindable=False,
    ),
    _entry(
        "irrigation_dilutes_substrate_ec", "irrigation",
        _sel([_ACTUATOR], ["irrigation_event"]), _sel([_FERTIGATION], ["substrate_ec"]),
        "negative", (0, 60), "always", "physical",
        "Fresh water from a watering lowers the salt level in the growing medium.",
        bindable=False,
    ),
)


def entry_by_id(entry_id: str, catalogue: Sequence[RelationEntry] = CATALOGUE) -> RelationEntry:
    """The entry with this id; ``KeyError`` when there is none."""
    for entry in catalogue:
        if entry.id == entry_id:
            return entry
    raise KeyError(entry_id)


def review_counts(catalogue: Sequence[RelationEntry] = CATALOGUE) -> Dict[str, int]:
    """Number of bindable entries per review status, every status present."""
    counts = {status: 0 for status in REVIEW_STATUSES}
    for entry in catalogue:
        if entry.bindable:
            counts[entry.review_status] += 1
    return counts


def _usable(channel: ChannelBinding) -> bool:
    return channel.status in SITE_DETECTOR_USABLE_STATUSES and channel.role != _UNCLASSIFIED


def _compartment(location: Optional[str]) -> Optional[str]:
    if location and location.startswith(_COMPARTMENT_PREFIX):
        return location[len(_COMPARTMENT_PREFIX):]
    return None


def _locations_match(a: Optional[str], b: Optional[str]) -> bool:
    """False only when both are ``compartment:<id>`` with different ids (ADR-064 §3).

    An empty or None location, a ``circuit:<n>`` and ``meteo`` match everything.
    """
    ca, cb = _compartment(a), _compartment(b)
    return ca is None or cb is None or ca == cb


def _hypothesis_sort_key(h: Hypothesis) -> Tuple[str, str, str, str, int, int, str, str, str]:
    # Every field: the order stays total even for a catalogue whose ids repeat.
    return (
        h.driver,
        h.response,
        h.relation_id or "",
        h.sign,
        h.lag_min_minutes,
        h.lag_max_minutes,
        h.condition,
        h.kind,
        h.source,
    )


def expand_catalogue(
    channels: Sequence[ChannelBinding],
    catalogue: Sequence[RelationEntry] = CATALOGUE,
) -> Tuple[Hypothesis, ...]:
    """Catalogue hypotheses for one site's channels, sorted and deterministic.

    One hypothesis per entry that is bindable and not ``struck``, and per
    ordered pair of different usable channels whose driver matches the entry's
    driver selector and whose response matches its response selector (role
    AND quantity), unless the location rule drops the pair.
    """
    nodes = [c for c in channels if _usable(c)]
    out: Set[Hypothesis] = set()
    for entry in catalogue:
        if not entry.bindable or entry.review_status == "struck":
            continue
        drivers = [c for c in nodes if entry.driver.matches(c)]
        responses = [c for c in nodes if entry.response.matches(c)]
        for d in drivers:
            for r in responses:
                if d is r or d.channel_key == r.channel_key:
                    continue
                if not _locations_match(d.location, r.location):
                    continue
                out.add(
                    Hypothesis(
                        driver=d.channel_key,
                        response=r.channel_key,
                        relation_id=entry.id,
                        sign=entry.sign,
                        lag_min_minutes=entry.lag_min_minutes,
                        lag_max_minutes=entry.lag_max_minutes,
                        condition=entry.condition,
                        kind=entry.kind,
                        source="catalogue",
                    )
                )
    return tuple(sorted(out, key=_hypothesis_sort_key))


def _render_selector(selector: ChannelSelector) -> str:
    return f"{'/'.join(selector.roles)} {'/'.join(selector.quantities)}"


def render_catalogue_text(catalogue: Sequence[RelationEntry] = CATALOGUE) -> str:
    """The catalogue as prompt text: one line per entry, struck entries left out.

    A reserved entry is rendered without sign, lag and condition: ADR-064 gives
    none for it, and its placeholder values must not reach a prompt.
    """
    lines: List[str] = []
    for entry in catalogue:
        if entry.review_status == "struck":
            continue
        line = (
            f"{entry.id}: group {entry.group}; "
            f"driver {_render_selector(entry.driver)} -> "
            f"response {_render_selector(entry.response)}; "
        )
        if entry.bindable:
            line += (
                f"sign {entry.sign}; lag {entry.lag_min_minutes}-{entry.lag_max_minutes} min; "
                f"condition {entry.condition}; kind {entry.kind}"
            )
        else:
            line += f"kind {entry.kind}; reserved, not available"
        lines.append(line)
    return "\n".join(lines)
