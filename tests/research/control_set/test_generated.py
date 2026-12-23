"""Tests for the fixed generated faults of the control set (ADR-102 D5, section 4.1).

Synthetic frames only (``tests/research/injection/conftest.synthetic_frame``); no tenant data.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.research.control_set import generated
from tests.research.control_set.generated import build_generated, event_for
from tests.research.injection import faults
from tests.research.injection.conftest import LIGHT_COL, RH_COL, TEMP_COL, synthetic_frame
from tests.research.injection.corpus import timestamps
from tests.research.injection.weeks import week_start

CHANNEL_COL = {"temperature": TEMP_COL, "humidity": RH_COL, "light": LIGHT_COL}
UTC = "+00:00"


def _case(case_id, family, variant, week, day, *, period=None):
    spec = {"family": family, "variant": variant, "week": week, "day": day}
    if period is None:
        ev = faults.schedule_events(family, variant)
        ev = next(e for e in ev if e.week == week and e.onset.floor("D") == week_start(week) + pd.Timedelta(days=day - 1))
        period = (ev.onset.isoformat(), ev.end.isoformat())
    return {
        "id": case_id, "kind": "generated", "type": family, "title": "generated fault",
        "channels": [faults.fault_spec(family, variant).channel],
        "period": {"start": period[0], "end": period[1]},
        "expected": {"episodes": "1+", "channels": [], "silent_channels": []},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "INJ", "note": "", "chart_panels": None,
        "generated": spec,
    }


def _mask(frame, case):
    ts = timestamps(frame)
    start, end = pd.Timestamp(case["period"]["start"]), pd.Timestamp(case["period"]["end"])
    return ((ts >= start) & (ts < end)).to_numpy()


def _changed(a: pd.Series, b: pd.Series) -> np.ndarray:
    x, y = a.to_numpy(dtype="float64"), b.to_numpy(dtype="float64")
    return ~((x == y) | (np.isnan(x) & np.isnan(y)))


@pytest.fixture(scope="module")
def frame4():
    return synthetic_frame(weeks=(25, 26, 27, 28))


# ---------------------------------------------------------------------------


def test_event_is_taken_from_the_schedule_by_week_and_day():
    # Expected periods: ADR-102 section 5, rows G01, G02, G06, G08 (an oracle independent of the code).
    cases = [
        (("spike", "default", 25, 3), "2026-06-27T06:00", "2026-06-27T06:05"),
        (("temperature_stuck", "default", 26, 3), "2026-07-04T10:00", "2026-07-04T18:00"),
        (("humidity_offset", "-10_72h", 33, 3), "2026-08-22T06:00", "2026-08-25T06:00"),
        (("decouple_light_down", "f_0.25", 35, 3), "2026-09-05T10:00", "2026-09-05T14:00"),
    ]
    for (family, variant, week, day), start, end in cases:
        ev = event_for({"family": family, "variant": variant, "week": week, "day": day})
        assert (ev.family, ev.variant, ev.week) == (family, variant, week)
        assert ev.onset == pd.Timestamp(start + UTC)
        assert ev.end == pd.Timestamp(end + UTC)
        assert ev in faults.schedule_events(family, variant)

    # Day 5 of the same week is the other scheduled event, two days later, twelve hours of day apart.
    d3 = event_for({"family": "noise", "variant": "default", "week": 27, "day": 3})
    d5 = event_for({"family": "noise", "variant": "default", "week": 27, "day": 5})
    assert d5 != d3
    assert d5.onset.floor("D") == week_start(27) + pd.Timedelta(days=4)
    assert d5 in faults.schedule_events("noise", "default")
    assert abs(d5.onset.hour - d3.onset.hour) == 12


def test_unknown_week_or_day_is_an_error(monkeypatch):
    bad = [
        {"family": "spike", "variant": "default", "week": 2, "day": 3},    # week 2 is not a clean week
        {"family": "spike", "variant": "default", "week": 25, "day": 4},   # events are on day 3 and day 5 only
        {"family": "spike", "variant": "default", "week": 25, "day": 1},
        {"family": "spike", "variant": "nope", "week": 25, "day": 3},      # unknown variant
        {"family": "spike", "variant": "default", "week": 25},             # day missing
    ]
    for spec in bad:
        with pytest.raises(ValueError) as exc:
            event_for(spec)
        assert repr(spec) in str(exc.value), str(exc.value)
    # Control: the same family on a valid week and day is found.
    assert event_for({"family": "spike", "variant": "default", "week": 25, "day": 5}).week == 25

    # More than one scheduled event for one (week, day) is an error too, not a silent pick.
    real = faults.schedule_events("spike", "default")
    monkeypatch.setattr(generated.faults, "schedule_events", lambda f, v: real + real)
    spec = {"family": "spike", "variant": "default", "week": 25, "day": 3}
    with pytest.raises(ValueError) as exc:
        event_for(spec)
    assert repr(spec) in str(exc.value) and "matches 2" in str(exc.value)


def test_case_period_must_equal_its_event():
    frame = synthetic_frame(weeks=(25,))
    good = _case("G01", "spike", "default", 25, 3)
    _, report = build_generated(frame, [good], seed=0)
    assert report["G01"]["samples"] == 1

    shifts = [
        ("2026-06-27T06:00:00+00:00", "2026-06-27T06:10:00+00:00"),   # end differs
        ("2026-06-27T05:55:00+00:00", "2026-06-27T06:05:00+00:00"),   # start differs
        ("2026-06-29T06:00:00+00:00", "2026-06-29T06:05:00+00:00"),   # the day-5 date, wrong hour
    ]
    for period in shifts:
        bad = _case("G01x", "spike", "default", 25, 3, period=period)
        with pytest.raises(ValueError) as exc:
            build_generated(frame, [bad], seed=0)
        assert "G01x" in str(exc.value)


def test_two_cases_in_one_week_are_refused():
    frame = synthetic_frame(weeks=(25, 26))
    a = _case("A", "spike", "default", 25, 3)
    b = _case("B", "level_shift", "default", 25, 5)
    with pytest.raises(ValueError) as exc:
        build_generated(frame, [a, b], seed=0)
    assert "25" in str(exc.value) and "B" in str(exc.value)
    # Control: the same two families in different weeks are accepted.
    c = _case("C", "level_shift", "default", 26, 5)
    _, report = build_generated(frame, [a, c], seed=0)
    assert set(report) == {"A", "C"}


def test_same_seed_gives_the_same_frame_and_another_seed_another_noise(frame4):
    noise = _case("N", "noise", "default", 25, 3)
    stuck = _case("S", "temperature_stuck", "default", 26, 3)
    cases = [noise, stuck]
    out_a, rep_a = build_generated(frame4, cases, seed=0)
    out_b, rep_b = build_generated(frame4, cases, seed=0)
    out_c, _ = build_generated(frame4, cases, seed=1)
    pd.testing.assert_frame_equal(out_a, out_b)
    assert rep_a == rep_b

    n, s = _mask(frame4, noise), _mask(frame4, stuck)
    assert n.sum() == 48 and s.sum() == 96
    # Noise is random: the injected values move with the seed (at almost every sample).
    assert _changed(out_a.loc[n, TEMP_COL], out_c.loc[n, TEMP_COL]).sum() >= 40
    # Stuck (sigma 0) is not random: identical for both seeds, and actually injected.
    np.testing.assert_array_equal(out_a.loc[s, TEMP_COL].to_numpy(), out_c.loc[s, TEMP_COL].to_numpy())
    assert _changed(out_a.loc[s, TEMP_COL], frame4.loc[s, TEMP_COL]).sum() > 0


def test_rows_outside_the_events_are_unchanged(frame4):
    cases = [
        _case("G1", "level_shift", "default", 25, 3),
        _case("G2", "humidity_offset", "-10_12h", 26, 5),
        _case("G3", "decouple_light_down", "f_0.5", 27, 3),
        _case("G4", "temperature_stuck", "default", 28, 5),
    ]
    before = frame4.copy(deep=True)
    out, _ = build_generated(frame4, cases, seed=0)
    pd.testing.assert_frame_equal(frame4, before)          # the input frame is not mutated
    assert out is not frame4
    assert list(out.columns) == list(frame4.columns) and out.index.equals(frame4.index)

    inside = np.zeros(len(frame4), dtype=bool)
    for c in cases:
        inside |= _mask(frame4, c)
    assert 0 < inside.sum() < len(frame4)
    pd.testing.assert_frame_equal(out.loc[~inside], frame4.loc[~inside])
    # Non-vacuous: something did change inside the events.
    changed_inside = sum(_changed(out.loc[inside, col], frame4.loc[inside, col]).sum() for col in CHANNEL_COL.values())
    assert changed_inside > 0


def test_each_event_changes_its_own_channel_inside_its_period_only(frame4):
    cases = [
        _case("T", "level_shift", "default", 25, 3),
        _case("H", "humidity_offset", "-10_12h", 26, 5),
        _case("L", "decouple_light_down", "f_0.5", 27, 3),
        _case("P", "spike", "default", 28, 3),
    ]
    out, _ = build_generated(frame4, cases, seed=0)
    for c in cases:
        own = CHANNEL_COL[c["channels"][0]]
        m = _mask(frame4, c)
        assert m.sum() > 0
        changed_own = _changed(out[own], frame4[own])
        # its own channel changes inside its period ...
        assert changed_own[m].sum() > 0, c["id"]
        # ... and the other channels do not change there
        for col in CHANNEL_COL.values():
            if col != own:
                assert not _changed(out.loc[m, col], frame4.loc[m, col]).any(), (c["id"], col)
    # Each channel changes only inside the periods of the events on that channel.
    for channel, col in CHANNEL_COL.items():
        allowed = np.zeros(len(frame4), dtype=bool)
        for c in cases:
            if c["channels"][0] == channel:
                allowed |= _mask(frame4, c)
        changed = _changed(out[col], frame4[col])
        assert changed.any(), channel
        assert not (changed & ~allowed).any(), channel
    # The spike edits one sample only.
    p = _changed(out[TEMP_COL], frame4[TEMP_COL]) & _mask(frame4, cases[3])
    assert p.sum() == 1


def test_real_cases_are_ignored(frame4):
    gen = [_case("G1", "level_shift", "default", 25, 3), _case("G2", "noise", "default", 26, 3)]
    real = {
        "id": "R14", "kind": "real", "type": "setpoint_not_reached", "title": "real case",
        "channels": ["temperature"],
        # same week as G1, a period no schedule gives, and no generated block
        "period": {"start": "2026-06-25T00:00:00+00:00", "end": "2026-06-30T00:00:00+00:00"},
        "expected": {"episodes": "1", "channels": ["temperature"], "silent_channels": []},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "E", "note": "", "chart_panels": [["temperature"]], "generated": None,
    }
    out_mixed, rep_mixed = build_generated(frame4, [real, gen[0], real | {"id": "R15"}, gen[1]], seed=0)
    out_gen, rep_gen = build_generated(frame4, gen, seed=0)
    assert set(rep_mixed) == {"G1", "G2"}
    assert rep_mixed == rep_gen
    pd.testing.assert_frame_equal(out_mixed, out_gen)
    # Only real cases: nothing is injected, the frame is returned unchanged and the report is empty.
    out_real, rep_real = build_generated(frame4, [real], seed=0)
    assert rep_real == {}
    pd.testing.assert_frame_equal(out_real, frame4)


def test_event_outside_the_frame_is_reported_not_injected():
    frame = synthetic_frame(weeks=(25, 26), rh_mean=96.0, rh_amp=2.0)
    inside = _case("IN", "level_shift", "default", 25, 3)
    outside = _case("OUT", "spike", "default", 27, 3)                 # week 27 is not in the frame
    weakened = _case("WK", "humidity_offset", "+10_12h", 26, 3)      # +10 %RH on ~96 %RH: clipped at 100
    out, report = build_generated(frame, [inside, outside, weakened], seed=0)

    assert report["OUT"]["samples"] == 0
    assert report["OUT"]["not_injected"] is True
    assert report["WK"]["samples"] > 0 and report["WK"]["weakened"] is True
    assert report["WK"]["clipped"] > report["WK"]["samples"] / 2
    assert report["WK"]["not_injected"] is True
    # Control: an event inside the frame and not clipped is injected.
    assert report["IN"]["samples"] == 144 and report["IN"]["weakened"] is False
    assert report["IN"]["not_injected"] is False
    assert _changed(out[TEMP_COL], frame[TEMP_COL])[_mask(frame, inside)].all()


def test_report_holds_counts_only(frame4):
    cases = [
        _case("G1", "level_shift", "default", 25, 3),
        _case("G2", "humidity_stuck", "24h_sigma_0.3", 26, 3),
        _case("G3", "decouple_temp_up", "delta_4", 27, 3),
    ]
    _, report = build_generated(frame4, cases, seed=0)
    assert list(report) == ["G1", "G2", "G3"]
    for case_id, entry in report.items():
        assert set(entry) == {"samples", "clipped", "weakened", "not_injected"}, case_id
        assert type(entry["samples"]) is int and type(entry["clipped"]) is int
        assert type(entry["weakened"]) is bool and type(entry["not_injected"]) is bool
        assert entry["samples"] > 0
        assert 0 <= entry["clipped"] <= entry["samples"]
        assert entry["not_injected"] == (entry["samples"] == 0 or entry["weakened"])
    assert report["G1"]["samples"] == 144 and report["G2"]["samples"] == 288 and report["G3"]["samples"] == 48
    # No value, timestamp or event object leaks into the report.
    assert generated.REPORT_KEYS == ("samples", "clipped", "weakened", "not_injected")
