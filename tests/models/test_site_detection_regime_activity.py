"""activity_in_empty_house: activity in a greenhouse a user marked empty (ADR-107 D7; task RP-1)."""

from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd

from src.config import (
    SITE_DETECTOR_EVIDENCE_MAX_LIST,
    SITE_REGIME_AIR_RISE_C,
    SITE_REGIME_EPISODE_GAP_HOURS,
    SITE_REGIME_PIPE_ABOVE_AIR_C,
    SITE_REGIME_POSITION_STEP,
)
from src.models.site_detection.contracts import Bound, ChannelBinding, Inactive, RegimePeriod, assert_json_value
from src.models.site_detection.regime_activity import RegimeActivityDetector, _held
from src.models.site_detection.site_context import active_regime_kinds
from src.models.site_detection.site_context import build_site_context

DET = RegimeActivityDetector()
DAY = pd.Timestamp("2026-11-15", tz="UTC")
STEP = pd.Timedelta(minutes=5)
NO_LIGHT_PARAMS = {"usable": True, "dark_levels": {}}
LIGHT_PARAMS = {"usable": True, "dark_levels": {"out_light": 5.0, "in_light": 5.0}}


def _b(key: str, role: str, quantity: str, unit: str = "degC") -> ChannelBinding:
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit=unit, location="", status="measured")


PIPE = _b("pipe", "heating_circuit", "pipe_temperature")
AIR = _b("air", "indoor_sensor", "air_temperature")
VENT = _b("vent", "actuator_state", "vent_position", "%")
SCREEN = _b("screen", "actuator_state", "screen_position", "%")
OUT_LIGHT = _b("out_light", "exogenous_weather", "global_radiation", "W/m2")
OUT_AIR = _b("out_air", "exogenous_weather", "air_temperature")
IN_LIGHT = _b("in_light", "indoor_sensor", "par", "umol/m2/s")
ALL = [PIPE, AIR, VENT, SCREEN, OUT_LIGHT, OUT_AIR, IN_LIGHT]


def _context(kind: Optional[str] = "empty", start: str = "2026-11-14", end: Optional[str] = "2026-11-25"):
    periods = []
    if kind is not None:
        periods.append(
            RegimePeriod(
                "period-1",
                kind,
                pd.Timestamp(start, tz="UTC"),
                None if end is None else pd.Timestamp(end, tz="UTC"),
            )
        )
    return build_site_context(None, ALL, regime_periods=periods)


def _index(hours: float = 12.0, start: pd.Timestamp = DAY, step: pd.Timedelta = STEP) -> pd.DatetimeIndex:
    return pd.date_range(start, start + pd.Timedelta(hours=hours), freq=step, inclusive="left")


def _frame(idx: pd.DatetimeIndex, **cols: np.ndarray) -> pd.DataFrame:
    return pd.DataFrame({k: np.asarray(v, dtype="float64") for k, v in cols.items()}, index=idx)


def _between(idx: pd.DatetimeIndex, a: str, b: str) -> np.ndarray:
    return np.asarray((idx >= DAY + pd.Timedelta(f"{a}:00")) & (idx <= DAY + pd.Timedelta(f"{b}:00")))


def _bound(rule: str, key: str) -> Bound:
    entries = {e.binding_key: e for e in DET.plan(ALL)}
    entry = entries[f"{rule}:{key}"]
    assert isinstance(entry, Bound)
    return entry


def _warm_pipe_frame(idx: pd.DatetimeIndex, a: str = "02:00", b: str = "03:00") -> pd.DataFrame:
    air = np.full(len(idx), 12.0)
    pipe = air + 1.0
    pipe[_between(idx, a, b)] = 12.0 + SITE_REGIME_PIPE_ABOVE_AIR_C + 5.0
    return _frame(idx, pipe=pipe, air=air)


def _air_rise_frame(light: float = 0.0, outdoor_start: float = 5.0, outdoor_end: float = 5.0) -> pd.DataFrame:
    idx = _index(6.0)
    air = np.full(len(idx), 10.0)
    ramp = _between(idx, "02:00", "03:00")
    air[ramp] = np.linspace(10.0, 10.0 + SITE_REGIME_AIR_RISE_C + 2.0, int(ramp.sum()))
    air[idx > DAY + pd.Timedelta("03:00:00")] = 10.0 + SITE_REGIME_AIR_RISE_C + 2.0
    out_air = np.full(len(idx), outdoor_start)
    out_air[ramp] = np.linspace(outdoor_start, outdoor_end, int(ramp.sum()))
    out_air[idx > DAY + pd.Timedelta("03:00:00")] = outdoor_end
    return _frame(idx, air=air, out_light=np.full(len(idx), light), out_air=out_air)


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


def test_plans_one_binding_per_subject_channel_and_an_inactive_entry_with_a_reason_for_a_missing_sensor():
    entries = {e.binding_key: e for e in DET.plan(ALL)}
    assert set(entries) == {"pipe:pipe", "opening:vent", "opening:screen", "air_rise:air", "light:in_light"}
    assert entries["pipe:pipe"] == Bound("pipe:pipe", ("pipe",), ("air",))
    assert entries["opening:vent"] == Bound("opening:vent", ("vent",), ())
    assert entries["opening:screen"] == Bound("opening:screen", ("screen",), ())
    # Outdoor light before indoor light; then outdoor air.
    assert entries["air_rise:air"] == Bound("air_rise:air", ("air",), ("out_light", "out_air"))
    assert entries["light:in_light"] == Bound("light:in_light", ("in_light",), ("out_light",))

    # Two pipes: one binding each.
    pipe2 = _b("pipe2", "heating_circuit", "pipe_temperature")
    keys = [e.binding_key for e in DET.plan(ALL + [pipe2])]
    assert "pipe:pipe" in keys and "pipe:pipe2" in keys

    without = [b for b in ALL if b not in (PIPE, VENT, SCREEN)]
    entries = {e.binding_key: e for e in DET.plan(without)}
    assert entries["pipe"] == Inactive("pipe", "missing: heating_circuit/pipe_temperature")
    assert entries["opening"] == Inactive("opening", "missing: actuator_state/vent_position")
    # A pipe without indoor air: the witness is missing.
    entries = {e.binding_key: e for e in DET.plan([PIPE])}
    assert entries["pipe"] == Inactive("pipe", "missing: indoor_sensor/air_temperature")
    # Indoor light without an outdoor light witness.
    entries = {e.binding_key: e for e in DET.plan([IN_LIGHT, AIR, OUT_AIR])}
    assert entries["light"] == Inactive("light", "missing: exogenous_weather/global_radiation")
    # A channel that is not usable is not a subject.
    imputed = ChannelBinding("pipe", "heating_circuit", "pipe_temperature", "degC", "", "imputed")
    entries = {e.binding_key: e for e in DET.plan([imputed, AIR])}
    assert entries["pipe"] == Inactive("pipe", "missing: heating_circuit/pipe_temperature")


def test_air_rise_is_inactive_without_a_light_or_outdoor_witness():
    no_light = [b for b in ALL if b not in (OUT_LIGHT, IN_LIGHT)]
    entries = {e.binding_key: e for e in DET.plan(no_light)}
    assert entries["air_rise"] == Inactive("air_rise", "missing: exogenous_weather/global_radiation")
    assert "air_rise:air" not in entries

    no_outdoor_air = [b for b in ALL if b is not OUT_AIR]
    entries = {e.binding_key: e for e in DET.plan(no_outdoor_air)}
    assert entries["air_rise"] == Inactive("air_rise", "missing: exogenous_weather/air_temperature")

    # An indoor light is enough as the light witness when there is no outdoor light.
    only_indoor_light = [b for b in ALL if b is not OUT_LIGHT]
    entries = {e.binding_key: e for e in DET.plan(only_indoor_light)}
    assert entries["air_rise:air"] == Bound("air_rise:air", ("air",), ("in_light", "out_air"))


# ---------------------------------------------------------------------------
# detect
# ---------------------------------------------------------------------------


def test_a_warm_pipe_in_an_empty_period_gives_one_episode_with_channel_value_and_time():
    idx = _index()
    frame = _warm_pipe_frame(idx)
    episodes = DET.detect(_bound("pipe", "pipe"), frame, NO_LIGHT_PARAMS, _context("empty"))
    assert len(episodes) == 1
    ep = episodes[0]
    assert ep.channel == "pipe" and ep.channels == ("pipe",)
    assert ep.onset == DAY + pd.Timedelta("02:00:00")
    assert ep.detected == ep.onset
    assert ep.end == DAY + pd.Timedelta("03:00:00")
    assert ep.ongoing is False
    facts = ep.evidence["facts"]
    assert facts["channel"] == "pipe"
    assert facts["value"] == 12.0 + SITE_REGIME_PIPE_ABOVE_AIR_C + 5.0
    assert pd.Timestamp(facts["time"]) == DAY + pd.Timedelta("02:00:00")
    assert facts["rule"] == "pipe"

    # Still warm at the last sample of the frame: ongoing, no end.
    ongoing = _warm_pipe_frame(idx, "11:00", "12:00")
    (ep,) = DET.detect(_bound("pipe", "pipe"), ongoing, NO_LIGHT_PARAMS, _context("empty"))
    assert ep.ongoing is True and ep.end is None

    # Warm for less than the minimum time: nothing.
    short = _warm_pipe_frame(idx, "02:00", "02:10")
    assert DET.detect(_bound("pipe", "pipe"), short, NO_LIGHT_PARAMS, _context("empty")) == []


def test_a_warm_pipe_outside_every_period_gives_nothing():
    frame = _warm_pipe_frame(_index())
    bound = _bound("pipe", "pipe")
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS, _context(None)) == []
    # A period that ends before the frame, and one that starts after the warm run.
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("empty", "2026-11-01", "2026-11-15")) == []
    late = _context("empty", "2026-11-15 06:00", None)
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS, late) == []
    # The same frame inside a period fires (so the checks above can fail).
    assert len(DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("empty"))) == 1


def test_a_warm_pipe_in_a_no_crop_period_gives_nothing():
    frame = _warm_pipe_frame(_index())
    bound = _bound("pipe", "pipe")
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("no_crop")) == []
    assert len(DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("empty"))) == 1


def test_a_vent_step_in_an_empty_period_gives_an_episode():
    idx = _index()
    vent = np.zeros(len(idx))
    vent[idx >= DAY + pd.Timedelta("04:00:00")] = SITE_REGIME_POSITION_STEP + 15.0
    vent[idx == DAY + pd.Timedelta("03:00:00")] = np.nan  # a missing sample does not hide the step
    bound = _bound("opening", "vent")
    (ep,) = DET.detect(bound, _frame(idx, vent=vent), NO_LIGHT_PARAMS, _context("empty"))
    assert ep.channel == "vent"
    assert ep.onset == DAY + pd.Timedelta("04:00:00")
    assert ep.evidence["facts"]["value"] == SITE_REGIME_POSITION_STEP + 15.0
    # A change below the step does not fire.
    small = np.where(vent > 0, SITE_REGIME_POSITION_STEP / 2.0, 0.0)
    assert DET.detect(bound, _frame(idx, vent=small), NO_LIGHT_PARAMS, _context("empty")) == []


def test_an_air_rise_with_dark_light_and_flat_outdoor_air_gives_an_episode():
    frame = _air_rise_frame(light=0.0)
    (ep,) = DET.detect(_bound("air_rise", "air"), frame, LIGHT_PARAMS, _context("empty"))
    assert ep.channel == "air"
    assert DAY + pd.Timedelta("02:00:00") < ep.onset <= DAY + pd.Timedelta("03:00:00")
    assert ep.evidence["rule"] == "air_rise"
    witnesses = ep.evidence["context"]["witnesses"]
    assert witnesses["light"] == {"channel": "out_light", "value": 0.0}
    assert witnesses["outdoor_air"] == {"channel": "out_air", "value": 5.0}


def test_an_air_rise_with_sun_or_with_warming_outdoor_air_gives_nothing():
    bound = _bound("air_rise", "air")
    ctx = _context("empty")
    # Sun: light above its dark level in the window.
    assert DET.detect(bound, _air_rise_frame(light=500.0), LIGHT_PARAMS, ctx) == []
    # Outdoor air warmed by 3 degC in the window (still below indoor air).
    assert DET.detect(bound, _air_rise_frame(outdoor_start=5.0, outdoor_end=8.0), LIGHT_PARAMS, ctx) == []
    # Outdoor air flat but warmer than indoor air.
    assert DET.detect(bound, _air_rise_frame(outdoor_start=20.0, outdoor_end=20.0), LIGHT_PARAMS, ctx) == []
    # No finite light sample in the window: no claim.
    no_light = _air_rise_frame(light=0.0)
    no_light["out_light"] = np.nan
    assert DET.detect(bound, no_light, LIGHT_PARAMS, ctx) == []
    # Control: the dark, flat case fires.
    assert len(DET.detect(bound, _air_rise_frame(light=0.0), LIGHT_PARAMS, ctx)) == 1


def _clean_light_weeks() -> Dict[pd.Timestamp, pd.DataFrame]:
    weeks = {}
    for w in range(4):
        start = pd.Timestamp("2026-10-05", tz="UTC") + pd.Timedelta(weeks=w)
        idx = pd.date_range(start, start + pd.Timedelta(days=7), freq=STEP, inclusive="left")
        hours = idx.hour + idx.minute / 60.0
        sun = np.clip(np.sin(np.pi * (hours - 6.0) / 12.0), 0.0, None)
        weeks[start] = _frame(idx, in_light=300.0 * sun, out_light=600.0 * sun)
    return weeks


def test_indoor_light_with_dark_outdoor_light_gives_an_episode_and_with_bright_outdoor_light_gives_nothing():
    bound = _bound("light", "in_light")
    params = DET.calibrate(bound, _clean_light_weeks(), _context("empty"))
    assert params["usable"] is True
    assert set(params["dark_levels"]) == {"in_light", "out_light"}
    assert all(0.0 <= v < 50.0 for v in params["dark_levels"].values()), params
    assert_json_value(params)

    idx = _index()
    lamps = np.zeros(len(idx))
    lamps[_between(idx, "01:00", "02:00")] = 250.0
    dark_outside = _frame(idx, in_light=lamps, out_light=np.zeros(len(idx)))
    (ep,) = DET.detect(bound, dark_outside, params, _context("empty"))
    assert ep.channel == "in_light"
    assert ep.onset == DAY + pd.Timedelta("01:00:00") and ep.end == DAY + pd.Timedelta("02:00:00")
    assert ep.evidence["calibration"] == {"dark_levels": params["dark_levels"]}

    bright_outside = _frame(idx, in_light=lamps, out_light=np.full(len(idx), 500.0))
    assert DET.detect(bound, bright_outside, params, _context("empty")) == []

    # A light channel without clean samples cannot be calibrated.
    empty_weeks = {k: f.assign(out_light=np.nan) for k, f in _clean_light_weeks().items()}
    assert DET.calibrate(bound, empty_weeks, _context("empty"))["usable"] is False


def test_runs_closer_than_the_gap_are_one_episode():
    idx = _index(hours=24.0 * 9, step=pd.Timedelta(minutes=15))
    air = np.full(len(idx), 12.0)
    pipe = air.copy()
    warm = 12.0 + SITE_REGIME_PIPE_ABOVE_AIR_C + 5.0
    gap = pd.Timedelta(hours=SITE_REGIME_EPISODE_GAP_HOURS)

    def warm_hour(start: pd.Timestamp) -> None:
        pipe[(idx >= start) & (idx <= start + pd.Timedelta(hours=1))] = warm

    first = DAY + pd.Timedelta(hours=2)
    warm_hour(first)
    warm_hour(first + gap - pd.Timedelta(hours=6))  # starts less than the gap after the first run ends
    bound = _bound("pipe", "pipe")
    frame = _frame(idx, pipe=pipe, air=air)
    (ep,) = DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("empty"))
    assert ep.onset == first
    assert ep.end == first + gap - pd.Timedelta(hours=5)

    # A third run more than the gap after the second: a second episode.
    third = first + 2 * gap + pd.Timedelta(hours=12)
    warm_hour(third)
    episodes = DET.detect(bound, _frame(idx, pipe=pipe, air=air), NO_LIGHT_PARAMS, _context("empty"))
    assert [e.onset for e in episodes] == [first, third]


def test_detect_without_context_gives_nothing():
    frame = _warm_pipe_frame(_index())
    bound = _bound("pipe", "pipe")
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS) == []
    assert DET.detect(bound, frame, NO_LIGHT_PARAMS, None) == []
    # Unusable params give nothing either; the usable call fires.
    assert DET.detect(bound, frame, {"usable": False}, _context("empty")) == []
    assert len(DET.detect(bound, frame, NO_LIGHT_PARAMS, _context("empty"))) == 1


def test_evidence_is_a_json_value_with_the_section_5_1_fields():
    idx = _index(hours=24.0)
    frame = _warm_pipe_frame(idx, "02:00", "10:00")  # a long run: still no series in the evidence
    (ep,) = DET.detect(_bound("pipe", "pipe"), frame, NO_LIGHT_PARAMS, _context("empty"))
    ev = ep.evidence
    assert_json_value(ev)
    assert set(ev) == {"type", "owner", "rule", "subject", "observed", "expected", "calibration", "context", "facts"}
    assert ev["type"] == ev["owner"] == "activity_in_empty_house"
    assert ev["rule"] == "pipe"
    assert ev["subject"] == {"channel": "pipe", "role": "heating_circuit", "quantity": "pipe_temperature"}
    observed = ev["observed"]
    assert observed["peak_value"] == 12.0 + SITE_REGIME_PIPE_ABOVE_AIR_C + 5.0
    assert pd.Timestamp(observed["peak_time"]) == DAY + pd.Timedelta("02:00:00")
    assert observed["firing_samples"] == 8 * 12 + 1
    assert observed["duration_hours"] == 8.0
    assert ev["expected"]["pipe_above_air_c"] == SITE_REGIME_PIPE_ABOVE_AIR_C
    assert ev["calibration"] is None
    assert ev["context"]["regime"] == {
        "period_id": "period-1",
        "kind": "empty",
        "start": pd.Timestamp("2026-11-14", tz="UTC").isoformat(),
        "end": pd.Timestamp("2026-11-25", tz="UTC").isoformat(),
    }
    assert ev["context"]["witnesses"] == {"air": {"channel": "air", "value": 12.0}}
    assert set(ev["facts"]) == {"channel", "value", "time", "rule"}

    def lists(obj):
        if isinstance(obj, dict):
            for v in obj.values():
                yield from lists(v)
        elif isinstance(obj, list):
            yield obj
            for v in obj:
                yield from lists(v)

    assert all(len(lst) <= SITE_DETECTOR_EVIDENCE_MAX_LIST for lst in lists(ev))
    # An open period has end None in the evidence.
    (ep,) = DET.detect(_bound("pipe", "pipe"), frame, NO_LIGHT_PARAMS, _context("empty", end=None))
    assert ep.evidence["context"]["regime"]["end"] is None


# ---------------------------------------------------------------------------
# the declaration, _held, continued_from (ADR-109 D5, D8, D10)
# ---------------------------------------------------------------------------


def test_the_activity_kind_declares_the_empty_regime_only():
    assert RegimeActivityDetector.active_only_in_regimes == ("empty",)
    assert "active_only_in_regimes" in vars(RegimeActivityDetector)  # a class attribute
    assert active_regime_kinds(DET) == ("empty",)


def _held_reference(cond: np.ndarray, index: pd.DatetimeIndex, minutes: float) -> np.ndarray:
    """A plain loop: every run of consecutive true samples lasting at least ``minutes`` (first to last)."""
    out = np.zeros(cond.shape, dtype=bool)
    need = pd.Timedelta(minutes=minutes)
    i, n = 0, len(cond)
    while i < n:
        if not cond[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and cond[j + 1]:
            j += 1
        if index[j] - index[i] >= need:
            out[i : j + 1] = True
        i = j + 1
    return out


def test_held_equals_a_plain_loop_on_random_masks_and_uneven_timestamps():
    rng = np.random.default_rng(20261223)
    minutes = 30.0
    checked = 0
    for _ in range(300):
        n = int(rng.integers(1, 120))
        gaps = rng.integers(1, 20, size=n)  # uneven steps of 1..19 minutes
        index = DAY + pd.to_timedelta(np.cumsum(gaps), unit="min")
        cond = rng.random(n) < rng.uniform(0.2, 0.95)
        expected = _held_reference(cond, index, minutes)
        got = _held(cond, index, minutes)
        assert got.dtype == bool and got.shape == cond.shape
        assert np.array_equal(got, expected), (cond.tolist(), list(gaps))
        checked += 1
    assert checked >= 200
    # Edge cases: empty mask, all true, all false, one sample, a run of exactly the minimum.
    idx = DAY + pd.to_timedelta(np.arange(7) * 5, unit="min")
    edge_cases = [
        (np.zeros(0, dtype=bool), idx[:0]),
        (np.ones(7, dtype=bool), idx),
        (np.zeros(7, dtype=bool), idx),
        (np.ones(1, dtype=bool), idx[:1]),
        (np.array([False, True, True, True, True, True, True]), idx),  # 25 min: short of 30
        (np.array([True, True, True, True, True, True, True]), idx),  # exactly 30 min
    ]
    for cond, index in edge_cases:
        assert np.array_equal(_held(cond, index, minutes), _held_reference(cond, index, minutes)), cond.tolist()
    assert _held(np.ones(7, dtype=bool), idx, minutes).all()  # exactly the minimum is held
    assert not _held(edge_cases[4][0], idx, minutes).any()
    assert not _held(np.ones(1, dtype=bool), idx[:1], minutes).any()
    assert _held(np.ones(1, dtype=bool), idx[:1], 0.0).all()


def test_continued_from_takes_the_earlier_onset_and_counts_the_duration_from_it():
    idx = _index()
    (ep,) = DET.detect(_bound("pipe", "pipe"), _warm_pipe_frame(idx), NO_LIGHT_PARAMS, _context("empty"))
    before = {**ep.evidence, "observed": dict(ep.evidence["observed"])}
    duration = ep.evidence["observed"]["duration_hours"]
    earlier = ep.onset - pd.Timedelta(hours=10)

    moved = DET.continued_from(ep, earlier)

    assert moved.onset == earlier
    assert moved.evidence["observed"]["duration_hours"] == duration + 10.0
    observed_rest = {k: v for k, v in moved.evidence["observed"].items() if k != "duration_hours"}
    assert observed_rest == {k: v for k, v in before["observed"].items() if k != "duration_hours"}
    assert {k: v for k, v in moved.evidence.items() if k != "observed"} == {
        k: v for k, v in before.items() if k != "observed"
    }
    assert (moved.channel, moved.channels, moved.detected, moved.end, moved.ongoing) == (
        ep.channel,
        ep.channels,
        ep.detected,
        ep.end,
        ep.ongoing,
    )
    assert_json_value(moved.evidence)
    # The input episode and its evidence are unchanged.
    assert ep.onset == DAY + pd.Timedelta("02:00:00")
    assert ep.evidence == before
    assert ep.evidence["observed"]["duration_hours"] == duration

    # An onset later than the episode's own: returned unchanged.
    later = ep.onset + pd.Timedelta(hours=1)
    assert DET.continued_from(ep, later) is ep
    assert DET.continued_from(ep, ep.onset) is ep
