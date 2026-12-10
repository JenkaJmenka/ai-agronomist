"""The product fault registry and its wrappers (PR-12 acceptance 1). No database here."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.research.injection import faults as rr1
from tests.research.injection.corpus import column_for, timestamps
from tests.research.injection.faults import FAMILIES, _build_families, schedule_events
from tests.research.product import product_faults as pf
from tests.research.product.conftest import PIPE_COL, product_frame


def _row(detector_id, channels):
    return {"detector_id": detector_id, "binding_key": "|".join(channels), "channels": list(channels)}


@pytest.fixture
def registry():
    saved = dict(pf.PRODUCT_FAMILIES)
    yield pf.PRODUCT_FAMILIES
    pf.PRODUCT_FAMILIES.clear()
    pf.PRODUCT_FAMILIES.update(saved)


@pytest.fixture(scope="module")
def frame():
    return product_frame(weeks=(25, 26))


def test_product_families_are_not_in_rr1_families(registry) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_pipe_1_temp"])])
    assert registry["channel_stuck"], "registration gave no variant"
    assert set(registry).isdisjoint(set(FAMILIES))
    rr1_variants = {v for fam in FAMILIES.values() for v in fam}
    assert rr1_variants.isdisjoint(set(registry["channel_stuck"]))
    # FAMILIES is exactly what faults.py builds: nothing was added or changed.
    fresh = _build_families()
    assert set(FAMILIES) == set(fresh)
    for family, variants in fresh.items():
        assert FAMILIES[family] == variants
    with pytest.raises(KeyError):
        rr1.fault_spec("channel_stuck", next(iter(registry["channel_stuck"])))


def test_channel_stuck_channels_come_from_detector_rows(registry) -> None:
    rows = [
        _row("stuck_tolerant", ["temperature"]),
        _row("stuck_tolerant", ["humidity"]),
        _row("stuck_tolerant", ["measured_plant_temp"]),
        _row("stuck_tolerant", ["some_channel_no_list_knows"]),
        _row("pair_air_canopy", ["temperature", "outdoor_temp"]),  # another detector: ignored
        {"detector_id": "stuck_tolerant", "binding_key": "x", "channels": None},  # inactive row
    ]
    specs = pf.register_channel_stuck(rows)
    assert registry["channel_stuck"] is specs
    by_channel: dict[str, list[str]] = {}
    for spec in specs.values():
        assert (spec.family, spec.kind, spec.clip, spec.fixed_hour) == ("channel_stuck", "hold", None, None)
        by_channel.setdefault(spec.channel, []).append(spec.variant)
    assert set(by_channel) == {"measured_plant_temp", "some_channel_no_list_knows"}
    for channel, variants in by_channel.items():
        assert sorted(variants) == sorted(
            f"{channel}_{h}h_jitter_{f:g}" for h in (8, 24) for f in (0.0, 0.5, 1.0)
        )
        assert all(":" not in v for v in variants)
    durations = {s.duration for s in specs.values()}
    assert durations == {pd.Timedelta(hours=8), pd.Timedelta(hours=24)}
    assert {s.params["sigma_factor"] for s in specs.values()} == {0.0, 0.5, 1.0}
    # Rows decide: a different inventory gives different channels.
    assert set(s.channel for s in pf.register_channel_stuck([_row("stuck_tolerant", ["co2"])]).values()) == {"co2"}
    assert pf.register_channel_stuck([_row("stuck_tolerant", ["temperature"])]) == {}


def test_schedule_matches_rr1_rotation(registry) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_pipe_1_temp"])])
    variant = pf.channel_stuck_variant("measured_pipe_1_temp", 8, 0.0)
    ours = pf.schedule_product_events("channel_stuck", variant)
    theirs = schedule_events("temperature_stuck", "default")  # also 8 h, rotated hours
    assert len(ours) == len(theirs) == 50
    assert [(e.week, e.onset, e.end) for e in ours] == [(e.week, e.onset, e.end) for e in theirs]
    assert {e.channels for e in ours} == {("measured_pipe_1_temp",)}
    with pytest.raises(KeyError, match="unknown product family"):
        pf.schedule_product_events("channel_stuck", "nope")


def _events_in(frame, variant):
    return [e for e in pf.schedule_product_events("channel_stuck", variant) if e.week in (25, 26)]


def test_inject_holds_onset_value_without_jitter(registry, frame) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_pipe_1_temp"])])
    events = _events_in(frame, pf.channel_stuck_variant("measured_pipe_1_temp", 24, 0.0))
    edited, report = pf.inject_product(frame, events, seed=0)
    ts = timestamps(frame)
    inside = np.zeros(len(frame), dtype=bool)
    for e in events:
        m = ((ts >= e.onset) & (ts < e.end)).to_numpy()
        inside |= m
        held = edited.loc[m, PIPE_COL].to_numpy()
        assert held.size == 24 * 12
        assert np.all(held == frame.loc[m, PIPE_COL].to_numpy()[0])
        assert frame.loc[m, PIPE_COL].nunique() > 1  # the clean window moved
    assert [r.samples for r in report.events] == [288] * len(events)
    pd.testing.assert_frame_equal(edited.loc[~inside], frame.loc[~inside])
    other = [c for c in frame.columns if c != PIPE_COL]
    pd.testing.assert_frame_equal(edited[other], frame[other])


def test_inject_jitter_is_a_multiple_of_the_noise_floor_on_the_step_grid(registry, frame) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_pipe_1_temp"])])
    clean_weeks_frame = product_frame(weeks=(0, 1, 4, 5, 25, 26))
    sigma_unit = pf.clean_diff_robust_std(clean_weeks_frame, "measured_pipe_1_temp")
    step = rr1.channel_resolution(clean_weeks_frame, "measured_pipe_1_temp")
    assert sigma_unit > step > 0
    spreads = {}
    for factor in (0.0, 0.5, 1.0):
        variant = pf.channel_stuck_variant("measured_pipe_1_temp", 24, factor)
        spec = pf.product_fault_spec("channel_stuck", variant)
        assert pf.jitter_sigma(clean_weeks_frame, spec) == pytest.approx(factor * sigma_unit)
        events = [e for e in pf.schedule_product_events("channel_stuck", variant) if e.week == 25]
        edited, _ = pf.inject_product(clean_weeks_frame, events, seed=1)
        ts = timestamps(clean_weeks_frame)
        m = ((ts >= events[0].onset) & (ts < events[0].end)).to_numpy()
        held = edited.loc[m, PIPE_COL].to_numpy()
        onset_value = clean_weeks_frame.loc[m, PIPE_COL].to_numpy()[0]
        offsets = (held - onset_value) / step
        assert np.allclose(offsets, np.round(offsets), atol=1e-6)
        spreads[factor] = float(np.std(held))
        # Same seed, same output.
        again, _ = pf.inject_product(clean_weeks_frame, events, seed=1)
        pd.testing.assert_frame_equal(again, edited)
    assert spreads[0.0] == 0.0
    assert 0.0 < spreads[0.5] < spreads[1.0]
    assert spreads[1.0] == pytest.approx(sigma_unit, rel=0.35)


def test_inject_leaves_events_outside_the_frame_and_refuses_other_kinds(registry, frame) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_pipe_1_temp"])])
    variant = pf.channel_stuck_variant("measured_pipe_1_temp", 8, 0.0)
    week0 = [e for e in pf.schedule_product_events("channel_stuck", variant) if e.week == 0]
    edited, report = pf.inject_product(frame, week0, seed=0)
    assert [r.samples for r in report.events] == [0, 0]
    pd.testing.assert_frame_equal(edited, frame)
    registry["fake"] = {"v": rr1.FaultSpec("fake", "v", "measured_pipe_1_temp", "noise", pd.Timedelta(hours=1))}
    ev = rr1.FaultEvent("fake", "v", 25, week0[0].onset, week0[0].end, ("measured_pipe_1_temp",))
    with pytest.raises(ValueError, match="hold"):
        pf.inject_product(frame, [ev], seed=0)


def test_product_variants_expand_and_check(registry) -> None:
    pf.register_channel_stuck([_row("stuck_tolerant", ["measured_plant_temp"])])
    all_variants = pf.product_variants(["channel_stuck"])
    assert len(all_variants) == 6
    one = all_variants[0]
    assert pf.product_variants([one]) == [one]
    with pytest.raises(KeyError):
        pf.product_variants([("channel_stuck", "missing")])


def test_clean_diff_robust_std_needs_clean_data(frame) -> None:
    with pytest.raises(ValueError, match="no clean-week differences"):
        pf.clean_diff_robust_std(product_frame(weeks=(2, 3)), "measured_pipe_1_temp")
    assert column_for(frame, "measured_pipe_1_temp") == PIPE_COL
