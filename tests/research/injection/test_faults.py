"""Clean weeks, corpus round trip, schedule and fault families (ADR-029 §3.1)."""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import pytest

from src.config import STUCK_WALLCLOCK_EPSILON, STUCK_WALLCLOCK_MIN_SAMPLES
from src.vendors.csv_adapter import CSVAdapter
from tests.research.injection.conftest import (
    JULY_FIXTURE,
    LIGHT_COL,
    RH_COL,
    TEMP_COL,
    synthetic_frame,
)
from tests.research.injection.corpus import (
    channel_columns,
    column_for,
    read_raw_csv,
    timestamps,
    write_raw_csv,
)
from tests.research.injection.faults import (
    FAMILIES,
    ONSET_HOURS,
    channel_resolution,
    clean_hour_band,
    inject,
    schedule_events,
)
from tests.research.injection.weeks import (
    CLEAN_WEEKS,
    CLEAN_WEEKS_CALIBRATION,
    CLEAN_WEEKS_TEST,
    split_of,
    week_of,
    week_slice,
    week_start,
)

ALL_VARIANTS = [(f, v) for f, vs in FAMILIES.items() for v in vs]


def _event_mask(frame, event) -> np.ndarray:
    ts = timestamps(frame)
    return ((ts >= event.onset) & (ts < event.end)).to_numpy()


def _active(report):
    active = [r for r in report.events if r.samples > 0]
    assert active, "no scheduled event falls inside the test frame"
    return active


# --- weeks -----------------------------------------------------------------

def test_clean_week_lists_match_adr_016():
    assert CLEAN_WEEKS_CALIBRATION == (0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24)
    assert CLEAN_WEEKS_TEST == (25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42)
    assert len(CLEAN_WEEKS_CALIBRATION) == 13
    assert len(CLEAN_WEEKS_TEST) == 12
    assert not set(CLEAN_WEEKS_CALIBRATION) & set(CLEAN_WEEKS_TEST)
    assert len(CLEAN_WEEKS) == 25


def test_week_start_and_slice(july):
    assert week_start(0) == pd.Timestamp("2026-01-01T00:00Z")
    assert week_start(26) == pd.Timestamp("2026-07-02T00:00Z")
    assert week_of(pd.Timestamp("2026-07-01T23:55Z")) == 25
    assert week_of(pd.Timestamp("2026-07-02T00:00")) == 26
    assert (split_of(0), split_of(42), split_of(2)) == ("calibration", "test", "other")
    w26 = week_slice(july, 26)
    assert len(w26) == 6 * 288  # 2 .. 7 July; the fixture ends 7 July 23:55
    assert timestamps(w26).min() == week_start(26)
    assert len(week_slice(july, 25)) == 288  # 1 July only
    assert week_slice(july, 27).empty


# --- corpus ----------------------------------------------------------------

def test_channel_map_uses_upload_raw_keys(july):
    mapping = channel_columns(july)
    assert mapping["temperature"] == TEMP_COL
    assert mapping["humidity"] == RH_COL
    assert mapping["light"] == LIGHT_COL
    assert "Timestamp" not in mapping.values()
    assert len(mapping) == 13
    with pytest.raises(KeyError):
        column_for(july, "co2")


def _adapter_frame(path) -> pd.DataFrame:
    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    return adapter.normalize(adapter.read())


def test_csv_round_trip_preserves_adapter_frame(july, tmp_path):
    out = write_raw_csv(july, tmp_path / "round_trip.csv")
    expected = _adapter_frame(JULY_FIXTURE)
    actual = _adapter_frame(out)
    assert len(expected) == 2016
    pd.testing.assert_frame_equal(actual, expected)
    # Header and number format of the source (fixture lines 1-2).
    src_lines = JULY_FIXTURE.read_text(encoding="utf-8").splitlines()
    out_lines = out.read_text(encoding="utf-8").splitlines()
    assert out_lines[:2] == src_lines[:2]


def test_edited_frame_round_trips_through_raw_reader(synth, tmp_path):
    edited, _ = inject(synth, schedule_events("noise", "default"), seed=3)
    back = read_raw_csv(write_raw_csv(edited, tmp_path / "edited.csv"))
    pd.testing.assert_frame_equal(back, edited.reset_index(drop=True), check_exact=False, rtol=0, atol=1e-9)
    assert not np.allclose(back[TEMP_COL], synth[TEMP_COL])  # the edit survived the write


# --- schedule --------------------------------------------------------------

@pytest.mark.parametrize("family,variant", ALL_VARIANTS)
def test_events_two_per_week_on_day_3_and_day_5(family, variant):
    events = schedule_events(family, variant)
    assert len(events) == 2 * len(CLEAN_WEEKS)
    by_week: dict[int, list] = {}
    for e in events:
        by_week.setdefault(e.week, []).append(e)
        assert e.family == family and e.variant == variant
        assert e.end > e.onset
        assert e.channels
    assert sorted(by_week) == sorted(CLEAN_WEEKS)
    for week, pair in by_week.items():
        days = sorted((e.onset - week_start(week)).days + 1 for e in pair)
        assert days == [3, 5], (week, days)
    hours = [e.onset.hour for e in events]
    fixed = FAMILIES[family][variant].fixed_hour
    if fixed is not None:
        assert set(hours) == {fixed}
    else:
        day3 = [e.onset.hour for e in events if (e.onset - week_start(e.week)).days == 2]
        assert day3 == [ONSET_HOURS[i % 6] for i in range(len(CLEAN_WEEKS))]
        assert set(hours) == set(ONSET_HOURS)


def test_fixed_hours_and_durations():
    e = schedule_events("decouple_temp_up", "delta_3")[0]
    assert (e.onset.hour, e.end - e.onset, e.channels) == (14, pd.Timedelta(hours=4), ("temperature",))
    e = schedule_events("decouple_light_down", "f_0.25")[0]
    assert (e.onset.hour, e.end - e.onset, e.channels) == (10, pd.Timedelta(hours=4), ("light",))
    e = schedule_events("spike", "default")[0]
    assert e.end - e.onset == pd.Timedelta(minutes=5)
    e = schedule_events("humidity_offset", "-10_72h")[0]
    assert e.end - e.onset == pd.Timedelta(hours=72)
    assert schedule_events("humidity_stuck", "24h_sigma_0.3")[0].channels == ("humidity",)
    with pytest.raises(KeyError):
        schedule_events("decouple_temp_up", "delta_5")


# --- families --------------------------------------------------------------

def test_decouple_temp_up_leaves_light_untouched_and_stays_in_band(july):
    events = schedule_events("decouple_temp_up", "delta_4")
    edited, report = inject(july, events, seed=1)
    band = clean_hour_band(july, "temperature")
    pd.testing.assert_series_equal(edited[LIGHT_COL], july[LIGHT_COL])
    ts = timestamps(july)
    total_clipped = 0
    for r in _active(report):
        mask = _event_mask(july, r.event)
        hours = ts[mask].dt.hour.to_numpy()
        lo, hi = band["p01"].to_numpy()[hours], band["p99"].to_numpy()[hours]
        new = edited.loc[mask, TEMP_COL].to_numpy()
        old = july.loc[mask, TEMP_COL].to_numpy()
        assert np.all(new >= lo - 1e-9) and np.all(new <= hi + 1e-9), "edited value left the clean hour band"
        elapsed_h = (ts[mask] - r.event.onset).dt.total_seconds().to_numpy() / 3600.0
        ramp = old + 4.0 * np.minimum(elapsed_h / 3.0, 1.0)
        assert r.clipped == int((np.abs(np.clip(ramp, lo, hi) - ramp) > 1e-12).sum())
        unclipped = (ramp >= lo) & (ramp <= hi)
        assert unclipped.any()
        np.testing.assert_allclose(new[unclipped], ramp[unclipped])
        assert r.weakened == (r.clipped > r.samples / 2)
        total_clipped += r.clipped
    assert total_clipped > 0, "the test frame never exercises the band clip"


def test_decouple_light_down_scales_light_only(synth):
    edited, report = inject(synth, schedule_events("decouple_light_down", "f_0.5"), seed=1)
    band = clean_hour_band(synth, "light")
    ts = timestamps(synth)
    for col in synth.columns:
        if col != LIGHT_COL:
            pd.testing.assert_series_equal(edited[col], synth[col])
    exact = 0
    for r in _active(report):
        mask = _event_mask(synth, r.event)
        assert r.samples == 48
        hours = ts[mask].dt.hour.to_numpy()
        lo, hi = band["p01"].to_numpy()[hours], band["p99"].to_numpy()[hours]
        scaled = synth.loc[mask, LIGHT_COL].to_numpy() * 0.5
        np.testing.assert_allclose(edited.loc[mask, LIGHT_COL].to_numpy(), np.clip(scaled, lo, hi))
        exact += int(((scaled >= lo) & (scaled <= hi)).sum())
    assert exact > 0
    assert len(_active(report)) == 4


def test_humidity_stuck_exact_holds_onset_value(july):
    edited, report = inject(july, schedule_events("humidity_stuck", "24h_sigma_0"), seed=1)
    for r in _active(report):
        mask = _event_mask(july, r.event)
        assert r.samples == 288
        onset_value = july.loc[mask, RH_COL].to_numpy()[0]
        held = edited.loc[mask, RH_COL].to_numpy()
        assert np.all(held == onset_value)
        assert np.ptp(july.loc[mask, RH_COL].to_numpy()) > 1.0  # the original moved
        assert r.clipped == 0


def _longest_flat_run(values: np.ndarray, eps: float) -> int:
    longest = run = 1
    for a, b in itertools.pairwise(values):
        run = run + 1 if abs(b - a) <= eps + 1e-9 else 1
        longest = max(longest, run)
    return longest


def test_humidity_stuck_jitter_has_no_long_flat_run(july):
    eps = STUCK_WALLCLOCK_EPSILON["humidity"]
    resolution = channel_resolution(july, "humidity")
    assert resolution == pytest.approx(0.01)
    edited, report = inject(july, schedule_events("humidity_stuck", "8h_sigma_0.5"), seed=1)
    for r in _active(report):
        mask = _event_mask(july, r.event)
        assert r.samples == 96
        onset_value = july.loc[mask, RH_COL].to_numpy()[0]
        jittered = edited.loc[mask, RH_COL].to_numpy()
        assert _longest_flat_run(jittered, eps) < STUCK_WALLCLOCK_MIN_SAMPLES
        assert abs(jittered.mean() - onset_value) <= 0.2
        steps = np.round((jittered - onset_value) / resolution, 6)
        np.testing.assert_array_equal(steps, np.round(steps))  # on the channel's own grid


def test_humidity_offset_shifts_by_ten_and_clips_at_100():
    frame = synthetic_frame(rh_mean=88.0, rh_amp=10.0)  # RH spans ~77..99
    edited, report = inject(frame, schedule_events("humidity_offset", "+10_12h"), seed=1)
    shifted = clipped = 0
    for r in _active(report):
        mask = _event_mask(frame, r.event)
        old = frame.loc[mask, RH_COL].to_numpy()
        new = edited.loc[mask, RH_COL].to_numpy()
        np.testing.assert_allclose(new, np.minimum(old + 10.0, 100.0))
        assert r.clipped == int((old + 10.0 > 100.0).sum())
        shifted += int((old + 10.0 <= 100.0).sum())
        clipped += r.clipped
    assert shifted > 0 and clipped > 0
    assert max(edited[RH_COL]) == 100.0

    down, report = inject(frame, schedule_events("humidity_offset", "-10_72h"), seed=1)
    for r in _active(report):
        mask = _event_mask(frame, r.event)
        np.testing.assert_allclose(down.loc[mask, RH_COL], frame.loc[mask, RH_COL] - 10.0)


def test_a1_families_edit_as_defined(synth):
    expectations = {
        "spike": lambda old, new: (new[0] - old[0] == pytest.approx(6.0)) and np.all(new[1:] == old[1:]),
        "temperature_stuck": lambda old, new: np.all(new == old[0]) and old.size == 96,
        "level_shift": lambda old, new: np.allclose(new - old, 3.0) and old.size == 144,
        "noise": lambda old, new: old.size == 48 and 0.6 < np.std(new - old) < 1.4,
    }
    for family, check in expectations.items():
        edited, report = inject(synth, schedule_events(family, "default"), seed=5)
        for r in _active(report):
            mask = _event_mask(synth, r.event)
            assert check(synth.loc[mask, TEMP_COL].to_numpy(), edited.loc[mask, TEMP_COL].to_numpy()), family
    edited, report = inject(synth, schedule_events("rh_offset", "default"), seed=5)
    for r in _active(report):
        mask = _event_mask(synth, r.event)
        np.testing.assert_allclose(edited.loc[mask, RH_COL], np.maximum(synth.loc[mask, RH_COL] - 10.0, 0.0))


@pytest.mark.parametrize("family,variant", ALL_VARIANTS)
def test_rows_outside_events_are_unchanged(synth, family, variant):
    events = schedule_events(family, variant)
    edited, report = inject(synth, events, seed=9)
    target = column_for(synth, FAMILIES[family][variant].channel)
    inside = np.zeros(len(synth), dtype=bool)
    for r in _active(report):
        inside |= _event_mask(synth, r.event)
    assert inside.any()
    pd.testing.assert_frame_equal(edited.loc[~inside], synth.loc[~inside])
    others = [c for c in synth.columns if c != target]
    pd.testing.assert_frame_equal(edited[others], synth[others])
    assert not np.array_equal(edited.loc[inside, target].to_numpy(), synth.loc[inside, target].to_numpy())


def test_injection_is_deterministic_for_a_seed(synth):
    for family, variant in (("noise", "default"), ("humidity_stuck", "8h_sigma_0.3")):
        events = schedule_events(family, variant)
        a, ra = inject(synth, events, seed=42)
        b, rb = inject(synth, events, seed=42)
        c, _ = inject(synth, events, seed=43)
        pd.testing.assert_frame_equal(a, b)
        assert ra == rb
        assert not a.equals(c), "a different seed must change the stochastic edit"
        d, _ = inject(synth, list(reversed(events)), seed=42)
        pd.testing.assert_frame_equal(a, d)


def test_event_outside_frame_reports_no_samples(synth):
    _, report = inject(synth, schedule_events("spike", "default"), seed=0)
    assert len(report.events) == 50
    assert sum(r.samples > 0 for r in report.events) == 4  # weeks 25 and 26, two each
    assert all(r.clipped == 0 and not r.weakened for r in report.events if r.samples == 0)
    assert report.to_dict()["events"][0]["samples"] == 0


def test_clean_hour_band_uses_clean_weeks_only():
    frame = synthetic_frame(weeks=(26, 31))  # 31 is not a clean week
    frame.loc[timestamps(frame) >= week_start(31), TEMP_COL] = 99.0
    band = clean_hour_band(frame, "temperature")
    assert list(band.index) == list(range(24))
    assert band["p99"].max() < 40.0
    assert (band["p01"] <= band["p99"]).all()
    with pytest.raises(ValueError):
        clean_hour_band(synthetic_frame(weeks=(31,)), "temperature")
