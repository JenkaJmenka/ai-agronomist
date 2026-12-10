"""Pair-fault families canopy_offset and deficit_offset (PR-13 acceptance 1). No database, no tenant file."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.research.injection import faults as rr1
from tests.research.injection.corpus import column_for, timestamps
from tests.research.injection.faults import FAMILIES, _build_families, schedule_events
from tests.research.product import product_faults as pf
from tests.research.product.conftest import PIPE_COL, PLANT_COL, product_frame
from tests.research.product.run_product_pairs import resolve_selection

HD_COL = "Measured Humidity Deficit (g/m³) [connext2:Compartment 1]"
WEEKS = (0, 1, 4, 5, 25)


def _ch(key, quantity, role="indoor_sensor", status="measured"):
    return {"channel_key": key, "role": role, "quantity": quantity, "unit": None,
            "location": None, "status": status, "status_reason": None}


SITE_ROWS = [
    _ch("temperature", "air_temperature"),
    _ch("humidity", "relative_humidity"),
    _ch("measured_hd", "humidity_deficit"),
    _ch("measured_plant_temp", "canopy_temperature"),
    _ch("outdoor_temp", "air_temperature", role="exogenous_weather"),
]


@pytest.fixture
def registry():
    saved = dict(pf.PRODUCT_FAMILIES)
    saved_reasons = dict(pf.PAIR_FAULT_REASONS)
    yield pf.PRODUCT_FAMILIES
    pf.PRODUCT_FAMILIES.clear()
    pf.PRODUCT_FAMILIES.update(saved)
    pf.PAIR_FAULT_REASONS.clear()
    pf.PAIR_FAULT_REASONS.update(saved_reasons)


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    f = product_frame(weeks=WEEKS)
    f[HD_COL] = np.round(5.0 + np.random.default_rng(7).normal(0.0, 0.1, len(f)), 1)  # narrow band
    return f


def _week25(family: str, variant: str):
    return [e for e in pf.schedule_product_events(family, variant) if e.week == 25]


def _mask(frame, events):
    ts = timestamps(frame)
    m = np.zeros(len(frame), dtype=bool)
    for e in events:
        m |= ((ts >= e.onset) & (ts < e.end)).to_numpy()
    return m


def test_pair_families_are_not_in_rr1_families(registry) -> None:
    specs = pf.register_pair_faults(SITE_ROWS)
    assert set(specs) == {"canopy_offset", "deficit_offset"}
    assert set(registry["canopy_offset"]) == {"plus_2", "plus_3"}
    assert set(registry["deficit_offset"]) == {"plus_1", "plus_2"}
    assert pf.PAIR_FAULT_REASONS == {"canopy_offset": None, "deficit_offset": None}
    assert set(pf.PAIR_FAMILIES).isdisjoint(FAMILIES)
    assert set(registry).isdisjoint(FAMILIES)
    fresh = _build_families()
    assert set(FAMILIES) == set(fresh)
    for family, variants in fresh.items():
        assert FAMILIES[family] == variants
    for family in pf.PAIR_FAMILIES:
        with pytest.raises(KeyError):
            rr1.fault_spec(family, "plus_2")
    for spec in (*registry["canopy_offset"].values(), *registry["deficit_offset"].values()):
        assert (spec.kind, spec.clip, spec.duration, spec.fixed_hour) == ("add", "band", pd.Timedelta(hours=12), None)
        assert ":" not in spec.variant
    assert {s.params["amount"] for s in registry["canopy_offset"].values()} == {2.0, 3.0}
    assert {s.params["amount"] for s in registry["deficit_offset"].values()} == {1.0, 2.0}
    # RR-1's schedule: 2 events per clean week, same rotation as level_shift (also 12 h).
    ours = pf.schedule_product_events("canopy_offset", "plus_3")
    theirs = schedule_events("level_shift", "default")
    assert [(e.week, e.onset, e.end) for e in ours] == [(e.week, e.onset, e.end) for e in theirs]
    assert {e.channels for e in ours} == {("measured_plant_temp",)}


def test_pair_fault_channels_are_found_by_quantity(registry, frame) -> None:
    # The canopy channel carries a pipe-like key, the plant column a pipe quantity: the rows decide.
    rows = [
        _ch("temperature", "air_temperature"),
        _ch("measured_pipe_1_temp", "canopy_temperature"),
        _ch("measured_plant_temp", "pipe_temperature", role="heating_circuit"),
        _ch("measured_hd", "humidity_deficit"),
    ]
    pf.register_pair_faults(rows)
    assert {s.channel for s in registry["canopy_offset"].values()} == {"measured_pipe_1_temp"}
    assert {s.channel for s in registry["deficit_offset"].values()} == {"measured_hd"}

    wide = frame.copy()
    rng = np.random.default_rng(5)
    days = ((timestamps(wide) - timestamps(wide).iloc[0]) // pd.Timedelta(days=1)).to_numpy()
    wide[PIPE_COL] = wide[PIPE_COL] + rng.uniform(-15.0, 15.0, days.max() + 1)[days]  # wide clean band
    events = _week25("canopy_offset", "plus_2")
    edited, report = pf.inject_product(wide, events, seed=0)
    m = _mask(wide, events)
    assert m.sum() == 2 * 12 * 12
    diff = edited.loc[m, PIPE_COL].to_numpy() - wide.loc[m, PIPE_COL].to_numpy()
    unclipped = np.isclose(diff, 2.0)
    assert unclipped.sum() > 0.5 * m.sum(), "the misleadingly keyed canopy column was not edited by +2"
    assert np.all(diff <= 2.0 + 1e-9) and np.all(diff >= -1e-9)
    assert sum(r.clipped for r in report.events) == int((~unclipped).sum())
    # Only that column, only inside the events.
    pd.testing.assert_frame_equal(edited.loc[~m], wide.loc[~m])
    other = [c for c in wide.columns if c != PIPE_COL]
    pd.testing.assert_frame_equal(edited[other], wide[other])
    assert column_for(wide, "measured_plant_temp") == PLANT_COL

    # An indoor_sensor row wins over an earlier row of another role with the same quantity.
    assert pf.channel_for_quantity(
        [_ch("outdoor_temp", "air_temperature", role="exogenous_weather"), _ch("temperature", "air_temperature")],
        "air_temperature",
    ) == ("temperature", None)
    assert pf.channel_for_quantity([_ch("x", "co2", role="setpoint")], "co2") == ("x", None)


def test_pair_fault_missing_quantity_gives_no_events_and_a_reason(registry) -> None:
    rows = [r for r in SITE_ROWS if r["quantity"] != "humidity_deficit"]
    pf.register_pair_faults(rows)
    assert registry["deficit_offset"] == {}
    assert registry["canopy_offset"], "canopy_temperature is present: canopy_offset keeps its variants"
    reason = pf.PAIR_FAULT_REASONS["deficit_offset"]
    assert reason == "missing: no site_channels row with quantity humidity_deficit"
    assert pf.PAIR_FAULT_REASONS["canopy_offset"] is None
    assert pf.product_variants(["deficit_offset"]) == []
    with pytest.raises(KeyError):
        pf.schedule_product_events("deficit_offset", "plus_1")
    # The runner then evaluates nothing for it and reports the reason instead.
    plan = resolve_selection([("deficit_offset", None), ("deficit_offset", "plus_2"), ("canopy_offset", "plus_3")])
    assert plan == {"deficit_offset": [], "canopy_offset": [("canopy_offset", "plus_3")]}
    # No row at all: both families empty, both with a reason.
    pf.register_pair_faults([])
    assert registry["canopy_offset"] == {} and registry["deficit_offset"] == {}
    assert all("missing" in pf.PAIR_FAULT_REASONS[f] for f in pf.PAIR_FAMILIES)


def test_pair_faults_clip_into_clean_hour_band(registry, frame) -> None:
    pf.register_pair_faults(SITE_ROWS)
    band = rr1.clean_hour_band(frame, "measured_plant_temp")
    hours = timestamps(frame).dt.hour.to_numpy()
    for variant in ("plus_2", "plus_3"):
        events = _week25("canopy_offset", variant)
        edited, report = pf.inject_product(frame, events, seed=0)
        amount = pf.product_fault_spec("canopy_offset", variant).params["amount"]
        for e, r in zip(events, report.events):
            m = _mask(frame, [e])
            lo, hi = band["p01"].to_numpy()[hours[m]], band["p99"].to_numpy()[hours[m]]
            original = frame.loc[m, PLANT_COL].to_numpy()
            got = edited.loc[m, PLANT_COL].to_numpy()
            expected = np.clip(original + amount, lo, hi)
            np.testing.assert_allclose(got, expected)
            assert np.all(got >= lo - 1e-12) and np.all(got <= hi + 1e-12)
            n_expected = int((np.abs(expected - (original + amount)) > 1e-12).sum())
            assert r.samples == m.sum() == 144
            assert r.clipped == n_expected
            assert r.weakened == (n_expected > 0.5 * r.samples)
        # The synthetic plant band is narrow (noise only): +2 and +3 push most samples past p99.
        assert report.clipped > 0
        assert report.weakened == len(events)
    # Deficit offset clips into the deficit channel's own band, and only touches that column.
    events = _week25("deficit_offset", "plus_1")
    edited, report = pf.inject_product(frame, events, seed=0)
    m = _mask(frame, events)
    hd_band = rr1.clean_hour_band(frame, "measured_hd")
    assert np.all(edited.loc[m, HD_COL].to_numpy() <= hd_band["p99"].to_numpy()[hours[m]] + 1e-12)
    assert report.clipped == 2 * 144  # HD noise 0.1 g/m³: +1 lies past p99 everywhere
    other = [c for c in frame.columns if c != HD_COL]
    pd.testing.assert_frame_equal(edited[other], frame[other])


def test_pair_fault_band_needs_clean_data_and_known_clip(registry, frame) -> None:
    pf.register_pair_faults(SITE_ROWS)
    no_clean = product_frame(weeks=(2, 3))
    events = [e for e in pf.schedule_product_events("canopy_offset", "plus_2") if e.week == 25]
    shifted = [rr1.FaultEvent(e.family, e.variant, 2, e.onset - pd.Timedelta(weeks=23),
                              e.end - pd.Timedelta(weeks=23), e.channels) for e in events]
    with pytest.raises(ValueError, match="clean weeks"):
        pf.inject_product(no_clean, shifted, seed=0)
    registry["fake"] = {"v": rr1.FaultSpec("fake", "v", "measured_plant_temp", "add", pd.Timedelta(hours=1),
                                           None, {"amount": 1.0}, "oob")}
    ev = rr1.FaultEvent("fake", "v", 25, events[0].onset, events[0].end, ("measured_plant_temp",))
    with pytest.raises(ValueError, match="clip"):
        pf.inject_product(frame, [ev], seed=0)
    # add without clip: a plain offset, nothing clipped.
    registry["fake"] = {"v": rr1.FaultSpec("fake", "v", "measured_plant_temp", "add", pd.Timedelta(hours=1),
                                           None, {"amount": 1.0}, None)}
    edited, report = pf.inject_product(frame, [ev], seed=0)
    m = _mask(frame, [ev])
    np.testing.assert_allclose(edited.loc[m, PLANT_COL].to_numpy(), frame.loc[m, PLANT_COL].to_numpy() + 1.0)
    assert report.clipped == 0 and report.events[0].samples == 144  # the 12 h window of the event
