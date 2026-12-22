"""Tests of the link scoring of relation discovery (ADR-092 §5; SRD-6).

The rules run on made-up cell lists, so each case holds exactly the evidence the rule reads.
The physics labels run on hand-made ``ChannelBinding`` nodes whose keys hold no quantity word,
so a label can only come from role and quantity. One end-to-end test runs the whole chain on
the synthetic site: ``association.run``, ``direction.run``, ``conditional.run``, ``events.run``,
``nulls.apply_fdr`` and ``build_links``, with a small number of surrogates and two periods of
its own. No tenant data.
"""

from __future__ import annotations

import json
import types

import pandas as pd
import pytest

from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import expand_catalogue
from tests.research.relation_discovery import (
    association,
    conditional,
    direction,
    events,
    links,
    nulls,
    params,
    prep,
    synthetic,
)
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Channel

TOL = params.REPLICATION_LAG_TOL_MINUTES
LEAD = params.LEAD_MIN_MINUTES


# --------------------------------------------------------------------------- #
# Made-up cells and channels
# --------------------------------------------------------------------------- #


def cell(method: str, a: str, b: str, period: str = "A", tail: str = "all|all", *, sig: bool = False,
         p: float | None = None, sign: int | None = None, lag: int | None = 30, T: float = 0.3,
         untestable: bool = False) -> Cell:
    """One made-up cell. ``sig`` sets q 0.01 and significant; otherwise q 0.5. Signed methods default to sign +1."""
    directed = method not in ("xcorr", "mi")
    if untestable:
        return Cell(method, a, b, directed, period, f"{period}|{tail}", "untestable", reason="too_few_samples")
    if sign is None and method in links.SIGNED:
        sign = 1
    if p is None:
        p = 0.001 if sig else 0.5
    return Cell(method, a, b, directed, period, f"{period}|{tail}", "tested", T=T, sign=sign, lag_minutes=lag,
                n=5000, n_surrogates=19, null_mean=0.1, null_sd=0.05, p_emp=0.05, p_tail=p,
                q=0.01 if sig else 0.5, significant=sig)


def ch(key: str, role: str = "indoor_sensor", quantity: str | None = None, origin: str = "product") -> Channel:
    in_inv = role != prep.NOT_IN_INVENTORY
    return Channel(key, role, quantity if in_inv else None, None, origin, in_inv)


def site_of(channels) -> types.SimpleNamespace:
    """``build_links`` reads only ``site.channels``."""
    return types.SimpleNamespace(channels=tuple(channels))


def nodes_of(channels) -> list[ChannelBinding]:
    """The inventory nodes: channels with an inventory row, as the production inventory gives them."""
    return [ChannelBinding(c.key, c.role, c.quantity or "", "", "", "measured") for c in channels if c.in_inventory]


def plain(*keys: str) -> list[Channel]:
    return [ch(k) for k in keys]


def by_pair(result) -> dict:
    return {(lk["a"], lk["b"]): lk for lk in result["links"]}


def build(cells, channels=None):
    channels = plain(*sorted({k for c in cells for k in (c.a, c.b)})) if channels is None else channels
    return links.build_links(cells, site_of(channels), nodes_of(channels))


# Hand-made physics nodes: no key holds a quantity word.
AIR = ch("c01", "indoor_sensor", "air_temperature")
CANOPY = ch("c02", "indoor_sensor", "canopy_temperature")
RH = ch("c03", "indoor_sensor", "relative_humidity")
DEFICIT = ch("c04", "indoor_sensor", "humidity_deficit")
WIND = ch("c05", "exogenous_weather", "wind_speed")
SCREEN = ch("c06", "actuator_state", "screen_position")
RAIN = ch("c07", prep.NOT_IN_INVENTORY, None, origin="raw_only")
VENT = ch("c08", "actuator_state", "vent_position")
LIGHT = ch("c11", "exogenous_weather", "global_radiation")
PHYSICS_CHANNELS = [AIR, CANOPY, RH, DEFICIT, WIND, SCREEN, RAIN, VENT, LIGHT]

_QUANTITY_WORDS = ("air", "canopy", "temp", "humid", "deficit", "wind", "speed", "screen", "rain", "vent",
                   "radiation", "light")


def test_hand_made_keys_hold_no_quantity_word():
    for c in PHYSICS_CHANNELS:
        assert not any(w in c.key for w in _QUANTITY_WORDS), c.key


# --------------------------------------------------------------------------- #
# §5.1 found
# --------------------------------------------------------------------------- #


def test_found_requires_a_significant_cell():
    cells = [
        cell("xcorr", "k1", "k2", "A", sig=True),
        # strong p but not FDR-significant: not found
        cell("xcorr", "k1", "k3", "A", p=0.0001),
        cell("granger", "k3", "k1", "B", p=0.0001, lag=45),
        # untestable only: not found
        cell("xcorr", "k2", "k3", "A", untestable=True),
        # significant in B only: found
        cell("te", "k4", "k2", "B", sig=True, lag=60),
    ]
    assert links.found_pairs(cells) == [("k1", "k2"), ("k2", "k4")]
    result = build(cells)
    assert sorted(by_pair(result)) == [("k1", "k2"), ("k2", "k4")]
    assert sum(result["counts"]["by_grade"].values()) == 2


def test_cells_of_an_unknown_period_or_method_are_refused():
    with pytest.raises(ValueError, match="period"):
        links.found_pairs([cell("xcorr", "k1", "k2", "C", sig=True)])
    with pytest.raises(ValueError, match="method"):
        links.found_pairs([Cell("other", "k1", "k2", False, "A", "A|all|all", "untestable", reason="constant")])
    with pytest.raises(ValueError, match="stratum"):
        links.found_pairs([Cell("xcorr", "k1", "k2", False, "A", "B|all|all", "untestable", reason="constant")])
    with pytest.raises(ValueError, match="duplicate"):
        links.found_pairs([cell("xcorr", "k1", "k2", "A", sig=True), cell("xcorr", "k1", "k2", "A")])


# --------------------------------------------------------------------------- #
# §5.2 replication
# --------------------------------------------------------------------------- #


def test_replication_rules():
    first = cell("xcorr", "k1", "k2", "A", sig=True, sign=1, lag=30)

    def rep(*others):
        return links.replicated(first, [first, *others])

    # the other period's cell with the same method, stratum, direction, sign and close lag replicates
    assert rep(cell("xcorr", "k1", "k2", "B", p=0.01, sign=1, lag=30)) is True
    # another sign does not
    assert rep(cell("xcorr", "k1", "k2", "B", p=0.01, sign=-1, lag=30)) is False
    # a lag difference of TOL + 5 does not; exactly TOL does
    assert rep(cell("xcorr", "k1", "k2", "B", p=0.01, sign=1, lag=30 + TOL + 5)) is False
    assert rep(cell("xcorr", "k1", "k2", "B", p=0.01, sign=1, lag=30 + TOL)) is True
    assert rep(cell("xcorr", "k1", "k2", "B", p=0.01, sign=1, lag=30 - TOL)) is True
    # another stratum does not
    assert rep(cell("xcorr", "k1", "k2", "B", "all|day", p=0.01, sign=1, lag=30)) is False
    assert rep(cell("xcorr", "k1", "k2", "B", "summer|all", p=0.01, sign=1, lag=30)) is False
    # an untestable cell does not
    assert rep(cell("xcorr", "k1", "k2", "B", untestable=True)) is False
    # p_tail must be below REPLICATION_P
    assert rep(cell("xcorr", "k1", "k2", "B", p=params.REPLICATION_P, sign=1, lag=30)) is False
    # the same period never replicates itself; nothing in B: no replication
    assert rep() is False
    # another method does not
    assert rep(cell("mi", "k1", "k2", "B", p=0.01, lag=30)) is False
    # a non-significant cell never replicates
    weak = cell("xcorr", "k1", "k2", "A", p=0.02, sign=1, lag=30)
    assert links.replicated(weak, [weak, cell("xcorr", "k1", "k2", "B", p=0.01, sign=1, lag=30)]) is False

    # directed: the same direction is needed; an unsigned method ignores the sign
    g = cell("granger", "k1", "k2", "A", sig=True, lag=45)
    assert links.replicated(g, [g, cell("granger", "k2", "k1", "B", p=0.001, lag=45)]) is False
    assert links.replicated(g, [g, cell("granger", "k1", "k2", "B", p=0.001, lag=45)]) is True

    # a link found only in B replicates on A
    b_only = cell("partial_all", "k2", "k1", "B", sig=True, sign=-1, lag=60)
    a_side = cell("partial_all", "k2", "k1", "A", p=0.02, sign=-1, lag=90)
    assert links.replicated(b_only, [a_side, b_only]) is True
    lk = by_pair(build([a_side, b_only]))[("k1", "k2")]
    assert lk["replicated"] is True
    assert lk["replicated_cells"] == [{"method": "partial_all", "a": "k2", "b": "k1", "period": "B",
                                       "stratum": "B|all|all"}]


# --------------------------------------------------------------------------- #
# §5.4 confidence
# --------------------------------------------------------------------------- #


def test_confidence_grades_follow_the_table():
    cells = [
        # high: two families (association, direction) and replicated
        cell("xcorr", "k1", "k2", "A", sig=True, T=0.5),
        cell("granger", "k1", "k2", "A", sig=True, lag=45),
        cell("xcorr", "k1", "k2", "B", p=0.01, T=0.4),
        # medium by replication: one family, replicated
        cell("xcorr", "k1", "k3", "A", sig=True, T=0.6),
        cell("xcorr", "k1", "k3", "B", p=0.01, T=0.5),
        # medium by two families: association and controller, not replicated
        cell("xcorr", "k1", "k4", "A", sig=True, T=0.2),
        cell("partial_all", "k4", "k1", "A", sig=True, lag=60),
        cell("xcorr", "k1", "k4", "B", p=0.4, T=0.1),
        cell("partial_all", "k4", "k1", "B", p=0.4, lag=60),
        # low: one family, not replicated
        cell("mi", "k1", "k5", "A", sig=True, T=0.3),
        cell("mi", "k1", "k5", "B", p=0.3),
    ]
    result = build(cells)
    got = {pair: (lk["grade"], lk["families"], lk["replicated"]) for pair, lk in by_pair(result).items()}
    assert got == {
        ("k1", "k2"): ("high", ["association", "direction"], True),
        ("k1", "k3"): ("medium", ["association"], True),
        ("k1", "k4"): ("medium", ["association", "controller"], False),
        ("k1", "k5"): ("low", ["association"], False),
    }
    # sorted by grade, then by the larger |r| (k1-k3 with 0.6 before k1-k4 with 0.2)
    assert [(lk["a"], lk["b"]) for lk in result["links"]] == [("k1", "k2"), ("k1", "k3"), ("k1", "k4"), ("k1", "k5")]
    assert result["counts"]["by_grade"] == {"high": 1, "medium": 2, "low": 1}
    # the table itself
    assert links.grade(["association", "direction"], True) == "high"
    assert links.grade(["association"], True) == "medium"
    assert links.grade(["association", "controller"], False) == "medium"
    assert links.grade(["direction"], False) == "low"
    assert links.grade([], True) is None


# --------------------------------------------------------------------------- #
# §5.4 suggestive
# --------------------------------------------------------------------------- #


def test_suggestive_is_not_counted_as_found():
    cells = [
        # suggestive: p < SUGGESTIVE_P in A, p < 0.05 with the same sign in B, nothing significant
        cell("xcorr", "k1", "k2", "A", p=0.005, sign=-1),
        cell("xcorr", "k1", "k2", "B", p=0.03, sign=-1),
        # opposite sign in B: not suggestive
        cell("xcorr", "k1", "k3", "A", p=0.005, sign=1),
        cell("xcorr", "k1", "k3", "B", p=0.03, sign=-1),
        # p not below SUGGESTIVE_P in either period: not suggestive
        cell("xcorr", "k1", "k4", "A", p=params.SUGGESTIVE_P, sign=1),
        cell("xcorr", "k1", "k4", "B", p=0.03, sign=1),
        # unsigned method, the strong side in B: suggestive
        cell("te", "k6", "k2", "A", p=0.04, lag=60),
        cell("te", "k6", "k2", "B", p=0.002, lag=60),
        # found pair with the same pattern: found, so not suggestive
        cell("xcorr", "k1", "k5", "A", sig=True),
        cell("xcorr", "k1", "k5", "B", p=0.005),
    ]
    result = build(cells)
    assert sorted(by_pair(result)) == [("k1", "k5")]
    assert [(s["a"], s["b"]) for s in result["suggestive"]] == [("k1", "k2"), ("k2", "k6")]
    assert result["suggestive"] == links.suggestive(cells)
    assert result["counts"]["suggestive"] == 2
    assert sum(result["counts"]["by_grade"].values()) == 1
    ev = result["suggestive"][1]["evidence"]
    assert [(e["period"], e["p_tail"], e["other_period"], e["other_p_tail"]) for e in ev] == [("B", 0.002, "A", 0.04)]


# --------------------------------------------------------------------------- #
# §5.3 direction, strength, lag
# --------------------------------------------------------------------------- #


def _direction(cells):
    return by_pair(build(cells))[("k1", "k2")]["direction"]


def test_direction_rules_in_order():
    # a->b: directional cells one way only; the xcorr lead the other way does not matter
    assert _direction([
        cell("granger", "k1", "k2", "A", sig=True), cell("te", "k1", "k2", "B", sig=True),
        cell("granger", "k2", "k1", "A", p=0.04),
        cell("xcorr", "k1", "k2", "A", sig=True, lag=-120),
    ]) == "k1->k2"
    assert _direction([cell("event_response", "k2", "k1", "A", sig=True)]) == "k2->k1"
    # both: significant both ways, by any directional methods
    assert _direction([cell("granger", "k1", "k2", "A", sig=True), cell("te", "k2", "k1", "B", sig=True)]) == "both"
    # partial_all is not a directional method
    assert _direction([cell("partial_all", "k2", "k1", "A", sig=True),
                       cell("xcorr", "k1", "k2", "A", p=0.3, lag=0)]) == "undetermined"
    # lead: LEAD_MIN_MINUTES exactly, in every period where the primary xcorr cell is significant
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=LEAD),
                       cell("xcorr", "k1", "k2", "B", sig=True, lag=LEAD + 30)]) == "lead:k1->k2"
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=-LEAD)]) == "lead:k2->k1"
    # a non-significant period does not vote
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=LEAD),
                       cell("xcorr", "k1", "k2", "B", p=0.3, lag=-200)]) == "lead:k1->k2"
    # below LEAD_MIN_MINUTES: undetermined
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=LEAD - 5)]) == "undetermined"
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=LEAD),
                       cell("xcorr", "k1", "k2", "B", sig=True, lag=LEAD - 5)]) == "undetermined"
    # the two periods disagree: undetermined
    assert _direction([cell("xcorr", "k1", "k2", "A", sig=True, lag=60),
                       cell("xcorr", "k1", "k2", "B", sig=True, lag=-60)]) == "undetermined"
    # a lead in a non-primary stratum does not count
    assert _direction([cell("xcorr", "k1", "k2", "A", "all|day", sig=True, lag=60),
                       cell("xcorr", "k1", "k2", "A", p=0.3, lag=60)]) == "undetermined"
    # only mi: undetermined
    assert _direction([cell("mi", "k1", "k2", "A", sig=True, lag=60)]) == "undetermined"


def test_strength_and_lag_come_from_the_primary_xcorr_cells():
    cells = [
        cell("xcorr", "k1", "k2", "A", p=0.2, sign=-1, T=0.4, lag=20),
        cell("xcorr", "k1", "k2", "B", sig=True, sign=1, T=0.6, lag=-40),
        cell("xcorr", "k1", "k2", "A", "all|day", sig=True, sign=-1, T=0.8, lag=100),
        cell("xcorr", "k1", "k2", "B", "winter|night", p=0.9, sign=1, T=0.79, lag=0),
        cell("mi", "k1", "k2", "A", p=0.3, T=0.12, lag=15),
        cell("mi", "k1", "k2", "B", untestable=True),
        cell("granger", "k2", "k1", "A", sig=True, lag=45),
    ]
    lk = by_pair(build(cells))[("k1", "k2")]
    assert lk["strength"] == {"r_A": -0.4, "r_B": 0.6, "mi_A": 0.12, "mi_B": None, "r_max": -0.8,
                              "r_max_stratum": "A|all|day"}
    # the stronger period is B (|0.6| > |-0.4|): its primary lag; positive would mean k1 leads
    assert lk["lag"]["minutes"] == -40
    assert lk["lag"]["period"] == "B"
    assert [(s["method"], s["stratum"], s["lag_minutes"]) for s in lk["lag"]["significant"]] == [
        ("granger", "A|all|all", 45), ("xcorr", "A|all|day", 100), ("xcorr", "B|all|all", -40)]
    assert lk["strata"] == ["A|all|all", "A|all|day", "B|all|all"]
    assert lk["methods"] == ["granger", "xcorr"]
    assert lk["diagnostics"] is None

    # A is the stronger period: its lag; an untestable primary cell gives no r
    other = by_pair(build([
        cell("xcorr", "k1", "k3", "A", sig=True, sign=1, T=0.5, lag=25),
        cell("xcorr", "k1", "k3", "B", untestable=True),
    ]))[("k1", "k3")]
    assert (other["strength"]["r_A"], other["strength"]["r_B"]) == (0.5, None)
    assert (other["lag"]["minutes"], other["lag"]["period"]) == (25, "A")

    # found by another method only: still shows no xcorr figures when it has none
    lone = by_pair(build([cell("te", "k1", "k4", "A", sig=True)]))[("k1", "k4")]
    assert lone["strength"] == {"r_A": None, "r_B": None, "mi_A": None, "mi_B": None, "r_max": None,
                                "r_max_stratum": None}
    assert (lone["lag"]["minutes"], lone["lag"]["period"]) == (None, None)


# --------------------------------------------------------------------------- #
# §5.5 physics labels
# --------------------------------------------------------------------------- #


def _labels(cells, channels):
    return {pair: (lk["physics"]["label"], lk["physics"]["catalogue_ids"], lk["physics"]["nearest_entry"])
            for pair, lk in by_pair(links.build_links(cells, site_of(channels), nodes_of(channels))).items()}


def test_physics_label_expected_identity_new_no_role():
    cells = [
        cell("xcorr", "c01", "c02", "A", sig=True),  # air, canopy
        cell("xcorr", "c03", "c04", "A", sig=True),  # relative humidity, humidity deficit
        cell("xcorr", "c05", "c06", "A", sig=True),  # wind speed, screen position
        cell("xcorr", "c07", "c08", "A", sig=True),  # raw-only rain, vent
    ]
    labels = _labels(cells, PHYSICS_CHANNELS)
    assert labels == {
        ("c01", "c02"): ("expected", ["canopy_follows_air"], None),
        ("c03", "c04"): ("identity", ["rh_defines_deficit"], None),
        ("c05", "c06"): ("new", [], None),
        ("c07", "c08"): ("no_role", [], "rain_closes_vent"),
    }
    result = links.build_links(cells, site_of(PHYSICS_CHANNELS), nodes_of(PHYSICS_CHANNELS))
    assert result["counts"]["by_label_and_grade"] == {
        "identity": {"high": 0, "medium": 0, "low": 1},
        "expected": {"high": 0, "medium": 0, "low": 1},
        "new": {"high": 0, "medium": 0, "low": 1},
        "no_role": {"high": 0, "medium": 0, "low": 1},
    }
    lk = by_pair(result)[("c07", "c08")]
    assert (lk["role_a"], lk["role_b"]) == (prep.NOT_IN_INVENTORY, "actuator_state")
    # a channel outside the inventory with a non-vent partner: no_role, no nearest entry
    assert _labels([cell("xcorr", "c05", "c07", "A", sig=True)], PHYSICS_CHANNELS) == {
        ("c05", "c07"): ("no_role", [], None)}
    # a key with neither a channel row nor a node is refused
    with pytest.raises(ValueError, match="neither"):
        _labels([cell("xcorr", "c01", "zz", "A", sig=True)], PHYSICS_CHANNELS)


def test_label_does_not_read_the_key_spelling():
    cells = [
        cell("xcorr", "c03", "c04", "A", sig=True),
        cell("xcorr", "c04", "c05", "A", sig=True),
        cell("xcorr", "c01", "c02", "A", sig=True),
    ]
    before = _labels(cells, PHYSICS_CHANNELS)
    # the keys of relative humidity (c03) and wind speed (c05) swapped; nothing else changes
    swapped = [ch("c05", "indoor_sensor", "relative_humidity") if c is RH else
               ch("c03", "exogenous_weather", "wind_speed") if c is WIND else c for c in PHYSICS_CHANNELS]
    after = _labels(cells, swapped)
    assert before[("c03", "c04")][0] == "identity" and after[("c03", "c04")][0] == "new"
    assert before[("c04", "c05")][0] == "new" and after[("c04", "c05")] == ("identity", ["rh_defines_deficit"], None)
    # the pair whose quantities did not change keeps its label
    assert before[("c01", "c02")] == after[("c01", "c02")] == ("expected", ["canopy_follows_air"], None)
    # the same quantities under keys of another spelling give the same labels
    renamed = {c.key: f"zq{i}" for i, c in enumerate(PHYSICS_CHANNELS)}
    renamed_channels = [Channel(renamed[c.key], c.role, c.quantity, c.unit, c.origin, c.in_inventory)
                        for c in PHYSICS_CHANNELS]
    renamed_cells = [cell("xcorr", *sorted((renamed[c.a], renamed[c.b])), "A", sig=True) for c in cells]
    assert sorted(v[0] for v in _labels(renamed_cells, renamed_channels).values()) == sorted(
        v[0] for v in before.values())


def _entries(lk):
    return {e["id"]: (e["direction_agrees"], e["sign_agrees"], e["lag_in_range"], e["condition_agrees"])
            for e in lk["physics"]["entries"]}


def test_expected_link_reports_sign_lag_and_condition_agreement():
    cells = [
        # light (c11) and air (c01): radiation_heats_air (light -> air, positive, 0..120, day).
        # sorted pair (c01, c11): a negative xcorr lag means the second key (light) leads.
        cell("xcorr", "c01", "c11", "A", sig=True, sign=1, lag=-50, T=0.5),
        cell("xcorr", "c01", "c11", "A", "all|day", sig=True, sign=1, lag=-50),
        cell("te", "c11", "c01", "A", sig=True),
        # air (c01) and vent (c08): air_temperature_opens_vent (air -> vent, positive, 0..30, always) and
        # vent_cools_air (vent -> air, negative, 0..60, day). Air leads by 10 min, positive, at night only.
        cell("xcorr", "c01", "c08", "A", sig=True, sign=1, lag=10, T=0.4),
        cell("xcorr", "c01", "c08", "A", "all|night", sig=True, sign=1, lag=10),
        cell("granger", "c01", "c08", "A", sig=True),
        # light (c11) and screen (c06): radiation_moves_screen, sign either; no direction (lag below LEAD).
        # sorted pair (c06, c11): lag -5 means light leads by 5 min, inside 0..60
        cell("xcorr", "c06", "c11", "A", sig=True, sign=-1, lag=-5),
        # the weaker period's lag (screen leading) is not read
        cell("xcorr", "c06", "c11", "B", sig=True, sign=-1, lag=10, T=0.1),
        # air (c01) and canopy (c02): canopy_follows_air (0..30); the lag is outside the range
        cell("xcorr", "c01", "c02", "A", p=0.2, sign=1, lag=10, T=0.2),
        cell("xcorr", "c01", "c02", "B", sig=True, sign=1, lag=45, T=0.7),
        # air and relative humidity: air_temperature_lowers_rh; only the mi is significant, no xcorr cell
        cell("mi", "c01", "c03", "A", sig=True),
    ]
    got = by_pair(links.build_links(cells, site_of(PHYSICS_CHANNELS), nodes_of(PHYSICS_CHANNELS)))
    assert _entries(got[("c01", "c11")]) == {"radiation_heats_air": ("yes", "yes", True, "yes")}
    assert got[("c01", "c11")]["direction"] == "c11->c01"
    assert _entries(got[("c01", "c08")]) == {
        "air_temperature_opens_vent": ("yes", "yes", True, "n/a"),
        "vent_cools_air": ("no", "no", False, "no"),
    }
    assert got[("c01", "c08")]["physics"]["catalogue_ids"] == ["air_temperature_opens_vent", "vent_cools_air"]
    assert _entries(got[("c06", "c11")]) == {"radiation_moves_screen": ("undetermined", "n/a", True, "undetermined")}
    # the stronger period (B) gives sign and lag: 45 min is outside 0..30; the lead agrees with air -> canopy
    assert got[("c01", "c02")]["direction"] == "lead:c01->c02"
    assert _entries(got[("c01", "c02")]) == {"canopy_follows_air": ("yes", "yes", False, "n/a")}
    assert _entries(got[("c01", "c03")]) == {"air_temperature_lowers_rh": ("undetermined", "undetermined", None,
                                                                           "n/a")}
    entry = got[("c01", "c11")]["physics"]["entries"][0]
    assert (entry["driver"], entry["response"], entry["kind"], entry["condition"]) == ("c11", "c01", "physical",
                                                                                       "day")
    # 'both' holds the entry's direction too
    both = by_pair(links.build_links([cell("granger", "c01", "c02", "A", sig=True),
                                      cell("granger", "c02", "c01", "A", sig=True)],
                                     site_of(PHYSICS_CHANNELS), nodes_of(PHYSICS_CHANNELS)))[("c01", "c02")]
    assert both["direction"] == "both"
    assert _entries(both)["canopy_follows_air"][0] == "yes"


def test_missed_catalogue_hypotheses_carry_the_adr064_status(tmp_path):
    channels = [AIR, CANOPY, RH, LIGHT]
    nodes = nodes_of(channels)
    hyps = {(h.driver, h.response, h.relation_id) for h in expand_catalogue(nodes)}
    assert hyps == {("c01", "c02", "canopy_follows_air"), ("c01", "c03", "air_temperature_lowers_rh"),
                    ("c11", "c01", "radiation_heats_air"), ("c11", "c02", "radiation_heats_canopy")}
    cells = [
        cell("xcorr", "c01", "c02", "A", sig=True),           # found
        cell("xcorr", "c01", "c03", "A", p=0.005, sign=-1),   # suggestive
        cell("xcorr", "c01", "c03", "B", p=0.02, sign=-1),
        cell("xcorr", "c01", "c11", "A", p=0.3),              # tested, nothing
        cell("granger", "c11", "c01", "B", p=0.12),
        cell("xcorr", "c01", "c11", "B", untestable=True),
    ]                                                          # c02-c11: no cell at all
    report = {
        "report_kind": "relation_graph",
        "sources": {"catalogue": {"hypotheses": [
            {"driver": "c01", "response": "c03", "relation_id": "air_temperature_lowers_rh",
             "status": "rejected", "reason": "wrong_sign"},
            {"driver": "c11", "response": "c01", "relation_id": "radiation_heats_air",
             "status": "confirmed", "reason": None},
            {"driver": "c01", "response": "c02", "relation_id": "canopy_follows_air",
             "status": "confirmed", "reason": None},
        ]}},
    }
    path = tmp_path / "relation_graph.json"
    path.write_text(json.dumps(report))
    adr064 = json.loads(path.read_text())

    result = links.build_links(cells, site_of(channels), nodes, adr064=adr064)
    got = {(m["driver"], m["response"]): (m["relation_id"], m["best_p_tail"], m["suggestive"], m["adr064_status"],
                                          m["adr064_reason"]) for m in result["missed"]}
    assert got == {
        ("c01", "c03"): ("air_temperature_lowers_rh", 0.005, True, "rejected", "wrong_sign"),
        ("c11", "c01"): ("radiation_heats_air", 0.12, False, "confirmed", None),
        ("c11", "c02"): ("radiation_heats_canopy", None, False, None, None),
    }
    assert result["missed"] == links.missed(cells, nodes, adr064)
    without = links.missed(cells, nodes)
    assert [(m["driver"], m["response"]) for m in without] == [(m["driver"], m["response"]) for m in result["missed"]]
    assert all(m["adr064_status"] is None and m["adr064_reason"] is None for m in without)


# --------------------------------------------------------------------------- #
# JSON
# --------------------------------------------------------------------------- #


def _report():
    cells = [
        cell("xcorr", "c01", "c02", "A", sig=True, T=0.5),
        cell("xcorr", "c01", "c02", "B", p=0.01, T=0.45),
        cell("granger", "c01", "c02", "A", sig=True),
        cell("xcorr", "c03", "c04", "A", "all|day", sig=True),
        cell("xcorr", "c07", "c08", "B", sig=True),
        cell("xcorr", "c05", "c06", "A", p=0.005),
        cell("xcorr", "c05", "c06", "B", p=0.02),
        cell("mi", "c01", "c11", "A", untestable=True),
    ]
    return links.build_links(cells, site_of(PHYSICS_CHANNELS), nodes_of(PHYSICS_CHANNELS),
                             adr064={"sources": {"catalogue": {"hypotheses": []}}})


def test_links_round_trip_and_loader_rejects_unknown_keys():
    report = _report()
    assert len(report["links"]) == 3 and report["suggestive"] and report["missed"]
    text = json.dumps(report, allow_nan=False)
    loaded = links.load_links(json.loads(text))
    assert loaded == report
    assert json.dumps(loaded, allow_nan=False) == text
    assert report["counts"]["tests_per_method_and_period"] == {"granger": {"A": 1}, "xcorr": {"A": 3, "B": 3}}
    assert report["counts"]["untestable_per_method_and_reason"] == {"mi": {"too_few_samples": 1}}
    assert report["counts"]["significant_per_stratum"] == {"A|all|all": 1, "A|all|day": 1, "B|all|all": 1}

    def broken(mutate):
        data = json.loads(text)
        mutate(data)
        return data

    cases = [
        lambda d: d.__setitem__("extra", 1),
        lambda d: d.pop("missed"),
        lambda d: d["links"][0].__setitem__("colour", "red"),
        lambda d: d["links"][0].pop("direction"),
        lambda d: d["links"][0]["strength"].__setitem__("r_C", 0.1),
        lambda d: d["links"][0]["lag"].__setitem__("x", 0),
        lambda d: d["links"][0]["lag"]["significant"][0].__setitem__("x", 0),
        lambda d: d["links"][0]["replicated_cells"][0].__setitem__("x", 0),
        lambda d: d["links"][0]["physics"].__setitem__("x", 0),
        lambda d: d["links"][0]["physics"]["entries"][0].__setitem__("x", 0),
        lambda d: d["links"][0].__setitem__("grade", "suggestive"),
        lambda d: d["links"][0]["physics"].__setitem__("label", "physics"),
        lambda d: d["suggestive"][0].__setitem__("x", 0),
        lambda d: d["suggestive"][0]["evidence"][0].__setitem__("x", 0),
        lambda d: d["missed"][0].__setitem__("x", 0),
        lambda d: d["counts"].__setitem__("x", 0),
        lambda d: d["counts"]["by_grade"].pop("low"),
        lambda d: d.__setitem__("links", {}),
        lambda d: d["links"].__setitem__(0, []),
    ]
    for mutate in cases:
        with pytest.raises(ValueError):
            links.load_links(broken(mutate))


# --------------------------------------------------------------------------- #
# The synthetic site, end to end
# --------------------------------------------------------------------------- #

# Two periods of 70 days each, the 140-day site of seed 0 (as SRD-5's check); season 'all' only
# (April is winter, May to August summer: a season stratum would hold one block of each period).
SYNTH_START = "2026-04-01"
SYNTH_DAYS = 140
SYNTH_PERIODS = {"A": ("2026-04-01T00:00:00Z", "2026-06-10T00:00:00Z"),
                 "B": ("2026-06-10T00:00:00Z", "2026-08-19T00:00:00Z")}
SYNTH_STRATA = [f"{p}|all|{light}" for p in SYNTH_PERIODS for light in params.LIGHT_CONDITIONS]
SYNTH_SURROGATES = 19


@pytest.fixture(scope="module")
def synthetic_links():
    frame, channels, truth = synthetic.synthetic_site(start=SYNTH_START, days=SYNTH_DAYS, seed=0)
    site = prep.build_site(frame=frame, channels=channels, periods=SYNTH_PERIODS)
    kw = {"strata": SYNTH_STRATA, "jobs": 2, "n_surrogates": SYNTH_SURROGATES}
    cells = (association.run(site, **kw) + direction.run(site, **kw) + conditional.run(site, **kw)
             + events.run(site, **kw))
    cells = nulls.apply_fdr(cells)
    nodes = [ChannelBinding(c.key, c.role, c.quantity or "", c.unit or "", "", "measured")
             for c in site.channels if c.in_inventory]
    return cells, links.build_links(cells, site, nodes), truth


def test_synthetic_site_end_to_end(synthetic_links):
    cells, result, truth = synthetic_links
    assert {c.period for c in cells} == {"A", "B"}
    assert {c.method for c in cells} == set(links.METHODS)
    found = {(lk["a"], lk["b"]) for lk in result["links"]}
    planted = {tuple(sorted((lk["driver"], lk["response"]))) for lk in truth["links"]}
    assert planted, truth
    assert planted <= found, sorted(planted - found)
    a, b = sorted(truth["uncoupled"])
    assert (a, b) == ("daily_only", "noise_only")
    assert (a, b) not in found, by_pair(result).get((a, b))
    recount = {g: sum(1 for lk in result["links"] if lk["grade"] == g) for g in links.GRADES}
    assert result["counts"]["by_grade"] == recount
    assert sum(recount.values()) == len(result["links"]) > 0
    assert links.load_links(json.loads(json.dumps(result, allow_nan=False))) == result
