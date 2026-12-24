"""Tests of ``event_response``: responses to setpoint and actuator steps with a matched-control
null (ADR-092 §4.3, amended §14; SRD-5).

The synthetic check follows ADR-092 §14.3: ``synthetic.synthetic_site(days=140, seed=0)`` as ONE
140-day period, ``events.run`` over every pair in the primary stratum with the pre-registered
number of surrogates, then ``nulls.apply_fdr``. Everything else runs on made-up series put
straight on the 5-minute grid (anomalies = levels, no anomaly transform), so the planted steps
are exactly the ones the method sees. No tenant data.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.research.relation_discovery import events, nulls, params, prep, synthetic
from tests.research.relation_discovery.prep import Block, Channel

STRATUM = "M|all|all"
PER_DAY = 288
GAP = pd.Timedelta(minutes=params.EVENT_MIN_GAP_MINUTES)
N_SURR = 19  # made-up sites only; the synthetic check uses the default (params.N_SURROGATES)
START = "2026-03-02"


# --------------------------------------------------------------------------- #
# Made-up sites
# --------------------------------------------------------------------------- #


def made_up_site(series: dict[str, np.ndarray], roles: dict[str, str], mask: np.ndarray | None = None) -> prep.Site:
    """A site on the 5-minute grid whose levels and anomalies are exactly ``series``; one period ``M``."""
    keys = sorted(series)
    n = len(next(iter(series.values())))
    assert n % PER_DAY == 0, "whole days only"
    days = n // PER_DAY
    index = pd.date_range(pd.Timestamp(START, tz="UTC"), periods=n, freq="5min", name="timestamp")
    levels = pd.DataFrame({k: np.asarray(series[k], dtype=float) for k in keys}, index=index)
    m = np.ones(n, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
    return prep.Site(
        levels=levels,
        anomalies=levels.copy(),
        coarse=prep.coarse(levels),
        channels=tuple(Channel(k, roles.get(k, "indoor_sensor"), None, None, "product", True) for k in keys),
        light_key=None,
        dark_level=None,
        masks={STRATUM: m},
        blocks={("M", "all"): Block("M", "all", np.arange(n, dtype=np.int64), days, True)},
        summary={},
        periods={"M": (index[0], index[0] + pd.Timedelta(days=days))},
        untestable={"M|all|day": "no_light_channel", "M|all|night": "no_light_channel"},
    )


def _ar1(rng: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    eps = rng.normal(0.0, sd * np.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def _steps(days: int, steps: list[tuple[int, float]]) -> np.ndarray:
    """A piecewise-constant series: each (grid position, delta) adds delta from that position on."""
    x = np.zeros(days * PER_DAY)
    for pos, delta in steps:
        x[pos:] += delta
    return 17.0 + x


def _at(day: int, hh: int, mm: int = 0) -> int:
    return day * PER_DAY + (hh * 60 + mm) // 5


def _daily_switch(days: int) -> list[tuple[int, float]]:
    """Up by 3 at 06:00 and down by 3 at 18:00 UTC every day, never otherwise."""
    return [s for d in range(days) for s in ((_at(d, 6), 3.0), (_at(d, 18), -3.0))]


def _pulses(days_and_times: list[tuple[int, int, int]], hold_minutes: int = 150) -> list[tuple[int, float]]:
    """An up step of 1 at each (day, hh, mm) and the down step back after ``hold_minutes``."""
    out = []
    for d, hh, mm in days_and_times:
        p = _at(d, hh, mm)
        out += [(p, 1.0), (p + hold_minutes // 5, -1.0)]
    return out


def _drifting(days: int, every_minutes: int = 455, offset_minutes: int = 95,
              deltas: tuple[float, ...] = (1.0, -1.0)) -> list[tuple[int, float]]:
    """Steps every ``every_minutes`` (so their hour of day drifts), deltas cycled."""
    out, k, t = [], 0, offset_minutes
    while t // 5 < days * PER_DAY:
        out.append((t // 5, deltas[k % len(deltas)]))
        k += 1
        t += every_minutes
    return out


def _follower(x: np.ndarray, seed: int, gain: float = 1.0, lag_minutes: int = 30, noise_sd: float = 0.3) -> np.ndarray:
    """y(t) = gain * x(t - lag) + AR(1) noise."""
    k = lag_minutes // 5
    lagged = np.concatenate([np.full(k, x[0]), x[:-k]])
    return gain * lagged + _ar1(np.random.default_rng(seed), x.size, 0.9, noise_sd)


def _site_xy(x: np.ndarray, seed: int = 3, mask: np.ndarray | None = None, **extra: np.ndarray) -> prep.Site:
    return made_up_site({"x": x, "y": _follower(x, seed), **extra}, {"x": "setpoint"}, mask)


def _positions(site: prep.Site, times) -> np.ndarray:
    return np.asarray(site.levels.index.get_indexer(pd.DatetimeIndex(list(times))), dtype=np.int64)


def _minute(ts: pd.Timestamp) -> int:
    ts = ts.tz_convert("UTC")
    return ts.hour * 60 + ts.minute


def _circ(a: int, b: int) -> int:
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


def _find(cells, a, b, stratum):
    hits = [c for c in cells if (c.method, c.a, c.b, c.stratum) == (events.METHOD, a, b, stratum)]
    assert len(hits) == 1, (a, b, stratum, len(hits))
    return hits[0]


class _StatSpy:
    """Records every call of ``events.statistic`` (positions and directions) and passes it through."""

    def __init__(self, real):
        self.real = real
        self.calls: list[tuple[np.ndarray, np.ndarray]] = []

    def __call__(self, windows, positions, directions, scale):
        self.calls.append((np.array(positions, dtype=np.int64, copy=True), np.array(directions, copy=True)))
        return self.real(windows, positions, directions, scale)


class _DrawSpy:
    """Records every array ``events.draw_controls`` returns."""

    def __init__(self, real):
        self.real = real
        self.draws: list[np.ndarray] = []

    def __call__(self, candidates, n_draws, *args, **kwargs):
        out = self.real(candidates, n_draws, *args, **kwargs)
        self.draws.append(np.array(out, copy=True))
        return out


# --------------------------------------------------------------------------- #
# Events
# --------------------------------------------------------------------------- #


def test_events_are_large_steps_with_gaps():
    days = 10
    planted = [
        (_at(1, 3), 2.0),        # event
        (_at(1, 9, 20), -2.0),   # event
        (_at(2, 10), 2.0),       # event
        (_at(2, 11), 2.0),       # 60 min after the previous event: a candidate, not an event
        (_at(3, 15), -4.0),      # event
        (_at(5, 22, 45), 2.0),   # event
    ]
    ramp_start = _at(7, 4)
    ramp = [(ramp_start + i, 0.5) for i in range(4)]  # +2 spread over four 5-minute samples: one event
    x = _steps(days, planted + ramp + [(_at(8, 12), -2.0)])
    site = made_up_site({"x": x, "y": np.zeros_like(x)}, {"x": "setpoint"})
    idx = site.levels.index

    found = events.detect_events(site, "x", "M")
    expected = [(idx[_at(1, 3)], 1), (idx[_at(1, 9, 20)], -1), (idx[_at(2, 10)], 1), (idx[_at(3, 15)], -1),
                (idx[_at(5, 22, 45)], 1), (idx[ramp_start], 1), (idx[_at(8, 12)], -1)]
    assert found == expected
    times = [t for t, _ in found]
    assert all(b - a >= GAP for a, b in zip(times, times[1:]))
    # The dropped step and the later samples of each step and of the ramp are candidates, not events.
    cands = events.candidate_changes(site, "x", "M")
    assert set(times) <= set(cands)
    assert idx[_at(2, 11)] in cands and idx[_at(2, 11)] not in times
    ramp_cands = [t for t in cands if idx[ramp_start] <= t < idx[ramp_start] + GAP]
    assert len(ramp_cands) >= 4  # the ramp gives several candidates and one event
    assert cands == sorted(cands)


def test_too_few_events_untestable():
    days = 14
    x = _steps(days, _pulses([(2, 10, 0), (6, 14, 0)]))
    site = _site_xy(x)
    found = events.detect_events(site, "x", "M")
    assert 0 < len(found) < params.EVENT_MIN_COUNT
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "untestable" and cell.reason == "too_few_events"
    assert cell.extra["n_events"] == len(found)
    assert cell.extra["n_matched"] + cell.extra["n_unmatched"] == len(found)


def test_event_response_only_for_controller_roles():
    days = 30
    x = _steps(days, _drifting(days))
    site = made_up_site({"w": x, "s": x.copy(), "y": _follower(x, 4)},
                        {"w": "exogenous_weather", "s": "setpoint"})
    cells = events.run(site, strata=[STRATUM], n_surrogates=N_SURR)
    assert cells, "the setpoint driver must give cells"
    assert {c.a for c in cells} == {"s"}
    assert {(c.a, c.b) for c in cells} == {("s", "w"), ("s", "y")}
    direct = events.event_response(site, "w", "y", STRATUM, n_surrogates=N_SURR)
    assert direct.status == "untestable" and direct.reason == "not_a_controller"
    assert direct.method == "event_response" and direct.directed and (direct.a, direct.b) == ("w", "y")
    # The same series under a controller role is tested.
    assert _find(cells, "s", "y", STRATUM).status == "tested"


# --------------------------------------------------------------------------- #
# Matched controls
# --------------------------------------------------------------------------- #


def test_fixed_hour_daily_switch_is_untestable():
    days = 21
    x = _steps(days, _daily_switch(days))
    site = _site_xy(x)
    found = events.detect_events(site, "x", "M")
    assert len(found) >= params.EVENT_MIN_COUNT
    assert {_minute(t) for t, _ in found} == {6 * 60, 18 * 60}
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "untestable" and cell.reason == "too_few_events", cell
    assert cell.extra["n_events"] == len(found)
    assert cell.extra["n_matched"] == 0
    assert cell.extra["n_unmatched"] == cell.extra["n_events"]


def test_controls_keep_the_gap_from_every_candidate_change():
    days = 12
    dropped = _at(1, 11, 45)   # 105 min after the event at 10:00: all three of its candidates are dropped
    planted = [(_at(1, 10), 1.0), (dropped, 1.0), (_at(4, 12, 10), -2.0), (_at(8, 3), 1.0), (_at(9, 20), -1.0)]
    x = _steps(days, planted)
    site = _site_xy(x)
    idx = site.levels.index
    found = events.detect_events(site, "x", "M")
    times = [t for t, _ in found]
    cands = events.candidate_changes(site, "x", "M")
    t_dropped = idx[dropped]
    assert t_dropped in cands and t_dropped not in times

    # The dropped candidate lies inside the hour window of the event at 12:10 on day 4.
    other = idx[_at(4, 12, 10)]
    assert other in times
    assert _circ(_minute(t_dropped), _minute(other)) <= params.EVENT_MATCH_MINUTES

    # A time 35 min after the dropped candidate (12:20): same hour as that event, and far from every ACCEPTED event,
    # so a gap from accepted events alone would admit it.
    near = t_dropped + pd.Timedelta(minutes=35)
    assert _circ(_minute(near), _minute(other)) <= params.EVENT_MATCH_MINUTES
    assert min(abs(near - t) for t in times) >= GAP
    assert site.masks[STRATUM][idx.get_loc(near)]

    controls = dict(events.control_times(site, "x", STRATUM))
    assert list(controls) == times
    assert len(controls[other]) > 0, "the event at 12:10 must have control times on other days"
    assert near not in controls[other]
    all_controls = pd.DatetimeIndex(sorted({t for c in controls.values() for t in c}))
    assert len(all_controls) > 0
    cand_ns = pd.DatetimeIndex(cands).asi8
    dist = np.abs(all_controls.asi8[:, None] - cand_ns[None, :]).min(axis=1)
    assert dist.min() >= GAP.value


def _mixed_site(days: int, pulse_days: list[int], seed: int = 3) -> prep.Site:
    """Daily switches at 06:00 and 18:00 (unmatched) plus one pulse at a quiet hour on each pulse day (matched)."""
    hours = [(8, 30), (9, 15), (10, 0), (10, 45), (11, 30), (12, 15), (13, 0), (21, 0), (21, 45), (0, 30), (1, 0)]
    pulses = [(d, *hours[i % len(hours)]) for i, d in enumerate(pulse_days)]
    x = _steps(days, _daily_switch(days) + _pulses(pulses))
    return _site_xy(x, seed=seed)


def test_too_few_matched_events_untestable():
    site = _mixed_site(20, [2, 7, 12])
    found = events.detect_events(site, "x", "M")
    assert len(found) >= params.EVENT_MIN_COUNT
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "untestable" and cell.reason == "too_few_events", cell
    assert cell.extra["n_events"] == len(found)
    assert 0 < cell.extra["n_matched"] < params.EVENT_MIN_COUNT
    assert cell.extra["n_unmatched"] == cell.extra["n_events"] - cell.extra["n_matched"] > 0


def test_statistic_and_null_use_the_same_matched_events(monkeypatch):
    site = _mixed_site(30, list(range(1, 13)))
    controls = events.control_times(site, "x", STRATUM)
    matched_times = [t for t, c in controls if len(c) > 0]
    unmatched_times = [t for t, c in controls if len(c) == 0]
    assert len(matched_times) >= params.EVENT_MIN_COUNT and unmatched_times
    directions = dict(events.detect_events(site, "x", "M"))

    spy = _StatSpy(events.statistic)
    monkeypatch.setattr(events, "statistic", spy)
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "tested", cell
    assert len(spy.calls) == 1 + N_SURR
    observed_pos, observed_dir = spy.calls[0]
    np.testing.assert_array_equal(observed_pos, _positions(site, matched_times))
    np.testing.assert_array_equal(observed_dir, [directions[t] for t in matched_times])
    for pos, d in spy.calls[1:]:
        assert pos.size == observed_pos.size
        np.testing.assert_array_equal(d, observed_dir)
    assert cell.n == cell.extra["n_matched"] == len(matched_times)
    assert cell.extra["n_unmatched"] == len(unmatched_times)
    assert cell.extra["n_up"] + cell.extra["n_down"] == cell.extra["n_matched"]


def test_null_without_spread_is_untestable(monkeypatch):
    site = _mixed_site(30, list(range(1, 13)))
    assert events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR).status == "tested"

    real = events.draw_controls

    def same_every_draw(candidates, n_draws, *args, **kwargs):
        out = real(candidates, n_draws, *args, **kwargs)
        return np.repeat(out[:1], out.shape[0], axis=0)

    monkeypatch.setattr(events, "draw_controls", same_every_draw)
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "untestable" and cell.reason == "too_few_events", cell
    assert cell.extra["detail"] == "degenerate_null"
    assert cell.extra["n_matched"] >= params.EVENT_MIN_COUNT


def test_matched_controls_share_hour_and_stratum(monkeypatch):
    days = 30
    x = _steps(days, _drifting(days))
    mask = np.ones(days * PER_DAY, dtype=bool)
    mask[_at(10, 0):_at(15, 0)] = False  # five days outside the stratum
    site = _site_xy(x, mask=mask)
    idx = site.levels.index
    matched = [t for t, c in events.control_times(site, "x", STRATUM) if len(c) > 0]
    assert len(matched) >= params.EVENT_MIN_COUNT

    spy = _DrawSpy(events.draw_controls)
    monkeypatch.setattr(events, "draw_controls", spy)
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "tested", cell
    assert len(spy.draws) == 1
    draws = spy.draws[0]
    assert draws.shape == (N_SURR, len(matched))
    event_minutes = [_minute(t) for t in matched]
    across_midnight = 0
    for row in draws:
        for j, p in enumerate(row):
            assert mask[p], idx[p]
            m = _minute(idx[p])
            assert _circ(m, event_minutes[j]) <= params.EVENT_MATCH_MINUTES, (idx[p], matched[j])
            if abs(m - event_minutes[j]) > params.EVENT_MATCH_MINUTES:
                across_midnight += 1
    assert across_midnight > 0, "some control must match its event across midnight"


# --------------------------------------------------------------------------- #
# The statistic
# --------------------------------------------------------------------------- #


def test_down_events_are_sign_flipped_and_pooled():
    days = 30
    # A sawtooth: three up steps of 1, then one down step of 3; y follows x.
    x = _steps(days, _drifting(days, deltas=(1.0, 1.0, 1.0, -3.0)))
    site = _site_xy(x)
    cell = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    assert cell.status == "tested", cell
    assert cell.extra["n_up"] > 0 and cell.extra["n_down"] > 0
    assert cell.sign == 1

    directions = dict(events.detect_events(site, "x", "M"))
    matched = [t for t, c in events.control_times(site, "x", STRATUM) if len(c) > 0]
    up = [t for t in matched if directions[t] > 0]
    down = [t for t in matched if directions[t] < 0]
    windows = events._Windows(site.anomalies["y"].to_numpy(dtype=float))
    scale = events.robust_change_sd(site, "y", "M")
    up_stat = events.statistic(windows, _positions(site, up), np.ones(len(up)), scale)
    down_stat = events.statistic(windows, _positions(site, down), -np.ones(len(down)), scale)
    k_up, k_down = int(np.nanargmax(np.abs(up_stat))), int(np.nanargmax(np.abs(down_stat)))
    assert up_stat[k_up] > 0 and down_stat[k_down] > 0  # the same sign for both, after the flip
    assert cell.T > float(abs(up_stat[k_up]))


def test_response_is_unitless():
    days = 30
    x = _steps(days, _drifting(days))
    y = _follower(x, 5)
    site = made_up_site({"x": x, "y": y, "y_k": 1000.0 * y}, {"x": "setpoint"})
    a = events.event_response(site, "x", "y", STRATUM, n_surrogates=N_SURR)
    b = events.event_response(site, "x", "y_k", STRATUM, n_surrogates=N_SURR)
    assert a.status == b.status == "tested"
    assert a.T > 0
    assert b.T == pytest.approx(a.T, rel=1e-9)
    assert b.p_tail == pytest.approx(a.p_tail, rel=1e-9, abs=1e-15)
    assert (a.sign, a.lag_minutes) == (b.sign, b.lag_minutes)


def test_events_run_is_identical_with_one_and_two_jobs():
    days = 30
    x = _steps(days, _drifting(days))
    site = made_up_site({"x": x, "y": _follower(x, 6), "z": _follower(x, 7, gain=-0.5)},
                        {"x": "setpoint", "z": "actuator_state"})
    one = events.run(site, strata=[STRATUM], n_surrogates=N_SURR, jobs=1)
    two = events.run(site, strata=[STRATUM], n_surrogates=N_SURR, jobs=2)
    assert any(c.status == "tested" for c in one)
    assert [c.as_json() for c in one] == [c.as_json() for c in two]


# --------------------------------------------------------------------------- #
# The synthetic site (ADR-092 §14.3)
# --------------------------------------------------------------------------- #

SYNTH_DAYS = 140
SYNTH_PRIMARY = "A|all|all"


@pytest.fixture(scope="module")
def synthetic_run():
    frame, channels, truth = synthetic.synthetic_site(days=140, seed=0)
    start = frame.index[0]
    site = prep.build_site(frame=frame, channels=channels,
                           periods={"A": (start, start + pd.Timedelta(days=SYNTH_DAYS))})
    assert site.masks[SYNTH_PRIMARY].all()
    cells = nulls.apply_fdr(events.run(site, strata=[SYNTH_PRIMARY]))
    return site, cells, truth


def test_event_response_finds_setpoint_to_pipe(synthetic_run):
    site, cells, _ = synthetic_run
    controllers = {c.key for c in site.channels if c.role in params.CONTROLLER_ROLES}
    keys = {c.key for c in site.channels}
    assert {(c.a, c.b) for c in cells} == {(x, y) for x in controllers for y in keys if y != x}
    cell = _find(cells, "heating_sp", "pipe", SYNTH_PRIMARY)
    assert cell.status == "tested", cell
    assert cell.n_surrogates == params.N_SURROGATES
    assert cell.significant, cell
    assert cell.sign == 1
    assert cell.n == cell.extra["n_matched"]
    assert cell.extra["n_unmatched"] > 0
    assert cell.extra["n_events"] == cell.extra["n_matched"] + cell.extra["n_unmatched"]


def test_uncoupled_responses_are_not_significant(synthetic_run):
    _, cells, truth = synthetic_run
    uncoupled = truth["uncoupled"]
    assert uncoupled
    for key in uncoupled:
        cell = _find(cells, "heating_sp", key, SYNTH_PRIMARY)
        assert cell.status == "tested", cell
        assert not cell.significant, cell


# --------------------------------------------------------------------------- #
# Edge cases: each says why
# --------------------------------------------------------------------------- #


def test_edge_cases_are_untestable_or_raise_with_a_reason():
    days = 30
    x = _steps(days, _drifting(days))
    site = made_up_site({"x": x, "y": _follower(x, 8), "flat": np.full(x.size, 3.0), "c": np.full(x.size, 5.0)},
                        {"x": "setpoint", "c": "setpoint"})
    # A stratum without a light channel says so.
    day = events.event_response(site, "x", "y", "M|all|day", n_surrogates=N_SURR)
    assert day.status == "untestable" and day.reason == "no_light_channel"
    # A constant response has no robust scale.
    flat = events.event_response(site, "x", "flat", STRATUM, n_surrogates=N_SURR)
    assert flat.status == "untestable" and flat.reason == "constant"
    assert flat.extra["n_matched"] >= params.EVENT_MIN_COUNT
    # A constant driver has no candidate change and no event.
    assert events.candidate_changes(site, "c", "M") == []
    assert events.detect_events(site, "c", "M") == []
    const = events.event_response(site, "c", "y", STRATUM, n_surrogates=N_SURR)
    assert const.status == "untestable" and const.reason == "too_few_events" and const.extra["n_events"] == 0
    # An empty stratum mask leaves every event out of the stratum.
    empty = made_up_site({"x": x, "y": _follower(x, 8)}, {"x": "setpoint"}, mask=np.zeros(x.size, dtype=bool))
    assert events.control_times(empty, "x", STRATUM) == []
    # Unknown names and a pair of one channel raise.
    with pytest.raises(ValueError):
        events.event_response(site, "x", "x", STRATUM)
    with pytest.raises(KeyError):
        events.event_response(site, "x", "nope", STRATUM)
    with pytest.raises(KeyError):
        events.event_response(site, "x", "y", "M|winter|all")
    with pytest.raises(KeyError):
        events.detect_events(site, "x", "Z")
    with pytest.raises(ValueError):
        events.draw_controls([np.array([1, 2]), np.zeros(0, dtype=np.int64)], 3)
    with pytest.raises(ValueError):
        events._samples(7)
    # A response without a finite 6-hour change has no scale.
    gaps = made_up_site({"x": x, "y": np.full(x.size, np.nan)}, {"x": "setpoint"})
    assert np.isnan(events.robust_change_sd(gaps, "y", "M"))
    assert np.isfinite(events.robust_change_sd(site, "y", "M"))
    # Explicit pairs: only the controller directions give cells.
    cells = events.run(site, pairs=[("y", "x"), ("y", "flat")], strata=[STRATUM], n_surrogates=N_SURR)
    assert [(c.a, c.b) for c in cells] == [("x", "y")]
