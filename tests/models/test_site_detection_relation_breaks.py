"""Broken relations on a simulated site (ADR-064 §6, RG-3).

Every test runs on a site simulated in this file: 5-minute cadence, 13 UTC
weeks, opaque channel keys. No tenant data. The channels:

- ``c1`` a weather driver (radiation-like): moves by day with a slow cloud
  factor, rests at night (zero plus a little sensor noise);
- ``c2`` a response driven by ``c1`` 30 minutes earlier;
- ``c3`` a response driven by ``c1`` 15 minutes earlier (day only) and by the
  actuator ``c4`` 10 minutes earlier;
- ``c4`` an actuator that moves day and night;
- ``c5`` computed from ``c2`` (an identity pair: ``c2`` -> ``c5``);
- ``c6`` a response that follows ``c1`` so weakly that its gain ratio cannot
  show a stopped response (an unpowered link).

The confirmed edges are built in this file (status ``confirmed``, lag* set), so
the tests read the rule of §6 and not the validation of §5. Weeks 0-9 are the
clean calibration weeks; faults are injected into weeks 10-12 only.
"""

from __future__ import annotations

import inspect
import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest
from scipy.signal import lfilter

from src.config import (
    RELATION_GRAPH_EXCITATION_MIN,
    RELATION_GRAPH_K_GRID,
    RELATION_GRAPH_MIN_WINDOW_FILL,
    RELATION_GRAPH_WINDOW_MINUTES,
)
from src.models.site_detection import relation_breaks as rb
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.relation_validation import EdgeResult, anomalies

CADENCE = pd.Timedelta(minutes=5)
SPD = 288  # samples per day at 5 minutes
N_WEEKS = 13
N_CAL = 10
START = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
SEED = 20261214

WEEKS: Dict[str, Tuple[pd.Timestamp, pd.Timestamp]] = {
    f"w{i:02d}": (START + pd.Timedelta(weeks=i), START + pd.Timedelta(weeks=i + 1)) for i in range(N_WEEKS)
}
CAL_WEEKS = {k: v for i, (k, v) in enumerate(WEEKS.items()) if i < N_CAL}


def _ar1(rng: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    e = rng.normal(0.0, sd * np.sqrt(1.0 - phi * phi), n)
    e[0] = rng.normal(0.0, sd)
    return lfilter([1.0], [1.0, -phi], e)


def _lagged(x: np.ndarray, steps: int) -> np.ndarray:
    if steps == 0:
        return x.copy()
    return np.concatenate([np.full(steps, x[0]), x[:-steps]])


def build_site(
    n_weeks: int = N_WEEKS,
    seed: int = SEED,
    extra_responses: int = 0,
    gain_drift: Optional[np.ndarray] = None,
    decouple_blocks_per_week: int = 0,
    response_noise: float = 0.3,
) -> pd.DataFrame:
    """The simulated site. ``gain_drift``: per-week factor on the c1 -> c2 coupling.

    ``extra_responses``: more responses ``e1``.. driven by ``c1`` and ``c4``
    (for the timing measurement). ``decouple_blocks_per_week``: 2-hour blocks in
    which ``c2`` stops following ``c1`` (a site that cannot meet the budget).
    ``response_noise``: the sensor noise of ``c2`` and ``c3``.
    """
    rng = np.random.default_rng(seed)
    n = n_weeks * 7 * SPD
    index = pd.date_range(START, periods=n, freq=CADENCE)
    hour = ((index - index.normalize()) / pd.Timedelta(hours=1)).to_numpy()
    week = np.arange(n) // (7 * SPD)
    sun = np.clip(np.sin(np.pi * (hour - 6.0) / 12.0), 0.0, None)
    cyc = np.cos(2.0 * np.pi * (hour - 14.0) / 24.0)

    cloud = np.clip(0.6 + _ar1(rng, n, 0.97, 0.25), 0.05, 1.0)
    c1 = 600.0 * sun * cloud + rng.normal(0.0, 0.5, n)
    gain = np.ones(n) if gain_drift is None else np.asarray(gain_drift, dtype=float)[week]
    drive2 = gain * _lagged(c1, 6)
    if decouple_blocks_per_week:
        for w in range(n_weeks):
            days = rng.choice(7, size=decouple_blocks_per_week, replace=False)
            for d in days:
                a = (w * 7 + d) * SPD + 10 * 12  # 10:00 UTC
                drive2[a : a + 24] = drive2[a]
    c2 = 18.0 + 3.0 * cyc + 0.01 * drive2 + rng.normal(0.0, response_noise, n)
    c4 = np.clip(40.0 + 10.0 * cyc + _ar1(rng, n, 0.98, 10.0), 0.0, 100.0)
    c3 = 70.0 - 5.0 * cyc + 0.01 * _lagged(c1, 3) - 0.2 * _lagged(c4, 2) + rng.normal(0.0, response_noise, n)
    c5 = 2.0 * c2 - 10.0 + rng.normal(0.0, 0.005, n)
    c6 = 5.0 + 0.0005 * c1 + rng.normal(0.0, 0.5, n)
    cols = {"c1": c1, "c2": c2, "c3": c3, "c4": c4, "c5": c5, "c6": c6}
    for i in range(extra_responses):
        cols[f"e{i + 1}"] = (
            30.0 + 2.0 * cyc + 0.015 * _lagged(c1, 2 + i) - 0.1 * _lagged(c4, 1 + i) + rng.normal(0.0, 0.1, n)
        )
    return pd.DataFrame(cols, index=index)


def _edge(driver: str, response: str, lag: float, kind: str = "physical", condition: str = "always") -> EdgeResult:
    return EdgeResult(
        driver=driver,
        response=response,
        relation_id=None,
        sign="either",
        lag_min_minutes=0,
        lag_max_minutes=180,
        condition=condition,
        kind=kind,
        source="catalogue",
        status="confirmed",
        reason=None,
        lag_star_minutes=lag,
        r=0.9,
        weeks_counted=N_CAL,
        sign_share=1.0,
        null_max_abs=0.1,
        margin_over_null=0.8,
    )


EDGES: List[EdgeResult] = [
    _edge("c1", "c2", 30),
    _edge("c1", "c3", 15, condition="day"),
    _edge("c4", "c3", 10),
    _edge("c2", "c5", 0, kind="identity"),
    _edge("c1", "c6", 0),
]


def extra_edges(n_extra: int) -> List[EdgeResult]:
    out = []
    for i in range(n_extra):
        out.append(_edge("c1", f"e{i + 1}", 5 * (2 + i)))
        out.append(_edge("c4", f"e{i + 1}", 5 * (1 + i)))
    return out


def day_mask(frame: pd.DataFrame) -> pd.Series:
    return frame["c1"] > 5.0


# -- fixtures and helpers ----------------------------------------------------------

WINDOW = pd.Timedelta(minutes=RELATION_GRAPH_WINDOW_MINUTES)
DRIFT = np.array([1.0] * 5 + [0.6] * 5 + [1.0] * 3)  # weeks 5-9: the c1 -> c2 gain drops


class Site:
    def __init__(self, frame: pd.DataFrame, edges: List[EdgeResult] = EDGES, weeks=CAL_WEEKS) -> None:
        self.frame = frame
        self.anom = anomalies(frame)
        self.masks = {"day": day_mask(frame)}
        self.edges = edges
        self.weeks = weeks
        self.model = rb.build_graph(self.anom, edges, self.masks, weeks)
        self.clean = rb.score_graph(self.anom, self.model, self.masks)

    def score(self, frame: pd.DataFrame, model: Optional[rb.GraphModel] = None) -> rb.GraphScore:
        return rb.score_graph(anomalies(frame), model or self.model, {"day": day_mask(frame)})


@pytest.fixture(scope="module")
def site() -> Site:
    return Site(build_site())


def freeze(frame: pd.DataFrame, channel: str, day: int, hour: float, hours: float = 3.0, jitter: float = 0.02):
    """``channel`` holds its value plus small noise for ``hours`` from ``day``/``hour`` (UTC)."""
    out = frame.copy()
    t0 = START + pd.Timedelta(days=day, hours=hour)
    t1 = t0 + pd.Timedelta(hours=hours)
    sel = (out.index >= t0) & (out.index < t1)
    held = float(out.loc[sel, channel].iloc[0])
    out.loc[sel, channel] = held + np.random.default_rng(day * 100 + int(hour)).normal(0.0, jitter, int(sel.sum()))
    return out, t0, t1


def span(index: pd.DatetimeIndex, t0: pd.Timestamp, t1: pd.Timestamp) -> np.ndarray:
    """Windows that hold a sample of [t0, t1): they end in (t0, t1 + window)."""
    return np.asarray((index > t0) & (index < t1 + WINDOW))


def link_frame(score: rb.GraphScore, driver: str, response: str) -> pd.DataFrame:
    for gl, frame in score.links:
        if gl.link.driver == driver and gl.link.response == response:
            return frame
    raise KeyError((driver, response))


def overlapping(episodes, channel: str, t0: pd.Timestamp, t1: pd.Timestamp):
    return [e for e in episodes if e.channel == channel and e.onset < t1 + WINDOW and e.end >= t0]


def meets(counts) -> bool:
    return meets_budget(budget_stats(list(counts)))


def without_link(model: rb.GraphModel, driver: str, response: str) -> rb.GraphModel:
    links = tuple(gl for gl in model.links if not (gl.link.driver == driver and gl.link.response == response))
    return rb.GraphModel(links=links, k=model.k, usable=model.usable, calibration=model.calibration)


DAY_FREEZE = (85, 9.0)  # day 85 (week 12), 09:00-12:00 UTC: the driver moves
NIGHT_FREEZE = (85, 0.0)  # day 85, 00:00-03:00 UTC: the driver rests
DRIVER_FREEZE = (82, 13.0)  # day 82 (week 11), 13:00-16:00 UTC


# -- tests -------------------------------------------------------------------------


def test_constants_match_adr_064():
    assert RELATION_GRAPH_WINDOW_MINUTES == 120
    assert RELATION_GRAPH_MIN_WINDOW_FILL == 0.5
    assert RELATION_GRAPH_EXCITATION_MIN == 2.0
    assert len(RELATION_GRAPH_K_GRID) == 21
    assert RELATION_GRAPH_K_GRID[0] == 2.0 and RELATION_GRAPH_K_GRID[-1] == 12.0
    assert all(math.isclose(b - a, 0.5) for a, b in zip(RELATION_GRAPH_K_GRID, RELATION_GRAPH_K_GRID[1:]))
    assert list(RELATION_GRAPH_K_GRID) == [2.0 + 0.5 * i for i in range(21)]


def test_response_frozen_with_jitter_while_driver_moves_is_broken(site):
    frame, t0, t1 = freeze(site.frame, "c2", *DAY_FREEZE)
    score = site.score(frame)
    inside = span(score.index, t0, t1)
    # The driver moved: the c1 -> c2 link is testable in the span.
    assert (link_frame(score, "c1", "c2")["reason"].to_numpy()[inside] == rb.TESTABLE).any()
    assert (score.status["c2"].to_numpy()[inside] == rb.BROKEN).any()
    assert overlapping(rb.episodes_of(score), "c2", t0, t1)
    # The same span of the clean frame has no broken window and no episode, on any channel.
    for channel in site.clean.status.columns:
        assert not (site.clean.status[channel].to_numpy()[inside] == rb.BROKEN).any()
        assert not overlapping(rb.episodes_of(site.clean), channel, t0, t1)


def test_still_driver_is_not_testable_and_never_broken(site):
    frame, t0, t1 = freeze(site.frame, "c2", *NIGHT_FREEZE)
    score = site.score(frame)
    inside = span(score.index, t0, t1)
    for channel in score.status.columns:
        assert not (score.status[channel].to_numpy()[inside] == rb.BROKEN).any()
    assert not overlapping(rb.episodes_of(score), "c2", t0, t1)
    assert set(score.status["c2"].to_numpy()[inside]) == {rb.NOT_TESTABLE}
    assert set(score.reason["c2"].to_numpy()[inside]) == {rb.DRIVER_STILL}
    assert set(link_frame(score, "c1", "c2")["reason"].to_numpy()[inside]) == {rb.DRIVER_STILL}


def test_frozen_driver_breaks_its_outgoing_links(site):
    frame, t0, t1 = freeze(site.frame, "c1", *DRIVER_FREEZE, jitter=0.5)
    score = site.score(frame)
    inside = span(score.index, t0, t1)
    driver_broken = inside & (score.status["c1"].to_numpy() == rb.BROKEN)
    assert driver_broken.any()
    assert overlapping(rb.episodes_of(score), "c1", t0, t1)
    # Where the driver channel is broken, an outgoing link of it is broken.
    outgoing = np.zeros(len(score.index), dtype=bool)
    for gl, lf in score.links:
        if gl.link.driver == "c1":
            outgoing |= lf["broken"].to_numpy()
    assert outgoing[driver_broken].all()
    assert not (site.clean.status["c1"].to_numpy()[inside] == rb.BROKEN).any()


def test_clean_calibration_weeks_meet_the_budget_at_k(site):
    cal = site.model.calibration
    assert site.model.usable and cal.usable and cal.reason is None
    assert cal.k in RELATION_GRAPH_K_GRID and site.model.k == cal.k
    assert len(cal.all_weeks_counts) == N_CAL
    assert meets(cal.all_weeks_counts) and meets(cal.forward_counts)
    # Recomputed from the public functions, independent of the calibration's own bookkeeping.
    assert rb.lowo_episode_counts(site.anom, EDGES, site.masks, CAL_WEEKS, cal.k) == list(cal.all_weeks_counts)
    fit, score = rb.forward_split(CAL_WEEKS)
    fwd = rb.episode_counts(
        site.anom, EDGES, site.masks, {w: CAL_WEEKS[w] for w in fit}, {w: CAL_WEEKS[w] for w in score}, cal.k
    )
    assert fwd == list(cal.forward_counts) and meets(fwd)
    # Not met by switching every link off: at least one link is powered at k.
    assert any(gl.scale is not None and gl.scale.powered(cal.k) for gl in site.model.links)
    # The smallest such k: every smaller grid value fails a check.
    assert all(not (a and f) for k, a, f in cal.checks if k < cal.k)


def test_k_needs_both_checks():
    drift = Site(build_site(gain_drift=DRIFT))
    cal = drift.model.calibration
    fit, later = rb.forward_split(CAL_WEEKS)
    fit_weeks = {w: CAL_WEEKS[w] for w in fit}
    later_weeks = {w: CAL_WEEKS[w] for w in later}

    def all_ok(k):
        return meets(rb.lowo_episode_counts(drift.anom, EDGES, drift.masks, CAL_WEEKS, k))

    def fwd_ok(k):
        return meets(rb.episode_counts(drift.anom, EDGES, drift.masks, fit_weeks, later_weeks, k))

    first_all = next(k for k in RELATION_GRAPH_K_GRID if all_ok(k))
    # Set-up: the drift makes the all-weeks check pass at a k that fails the forward check.
    assert not fwd_ok(first_all)
    assert cal.k is not None and cal.k != first_all and cal.k > first_all
    assert all_ok(cal.k) and fwd_ok(cal.k)
    between = [k for k in RELATION_GRAPH_K_GRID if first_all < k < cal.k]
    assert all(not (all_ok(k) and fwd_ok(k)) for k in between)
    assert cal.first_k_all_weeks == first_all


def test_forward_split_is_first_half_in_time_order(site):
    # Seven weeks, keys that sort against time, inserted in a shuffled order.
    ordered = list(CAL_WEEKS.items())[1:8]
    named = {f"z{9 - i}": span_ for i, (_, span_) in enumerate(ordered)}
    shuffled = {key: named[key] for key in ["z5", "z9", "z3", "z7", "z4", "z8", "z6"]}
    by_time = [f"z{9 - i}" for i in range(7)]
    fit, later = rb.forward_split(shuffled)
    assert list(fit) == by_time[:4] and list(later) == by_time[4:]
    cal = rb.calibrate_k(site.anom, EDGES, site.masks, shuffled)
    assert list(cal.forward_fit_weeks) == by_time[:4]
    assert list(cal.forward_score_weeks) == by_time[4:]
    assert list(cal.calibration_weeks) == by_time
    if cal.usable:
        fwd = rb.episode_counts(
            site.anom,
            EDGES,
            site.masks,
            {w: shuffled[w] for w in by_time[:4]},
            {w: shuffled[w] for w in by_time[4:]},
            cal.k,
        )
        assert fwd == list(cal.forward_counts)


def test_no_k_gives_unusable_graph_with_reason():
    # A tight c1 -> c2 link that stops following its driver in 2-hour blocks of every clean week.
    bad = Site(build_site(response_noise=0.05, decouple_blocks_per_week=3))
    cal = bad.model.calibration
    assert bad.model.usable is False and cal.usable is False
    assert bad.model.k is None and cal.k is None
    assert cal.reason == rb.NO_K_REASON
    assert not any(a and f for _, a, f in cal.checks)
    assert cal.first_k_all_weeks == next((k for k, a, _ in cal.checks if a), None)
    assert cal.first_k_forward == next((k for k, _, f in cal.checks if f), None)
    summary = rb.summary_json(bad.model)
    assert summary["usable"] is False and summary["k"] is None and summary["reason"] == rb.NO_K_REASON
    assert "first_k_all_weeks" in summary and "first_k_forward" in summary
    assert rb.graph_alerts(bad.anom, bad.model, bad.masks) == []


def test_unpowered_link_takes_no_part(site):
    frame, t0, t1 = freeze(site.frame, "c2", *DAY_FREEZE)
    # The powered model sees the freeze on c2 (see the test above).
    powered = site.score(frame)
    inside = span(powered.index, t0, t1)
    assert (powered.status["c2"].to_numpy()[inside] == rb.BROKEN).any()
    # The same link with a band that holds g = 0 at every k of the grid.
    weak = rb.GainScale(median=1.0, spread=0.6, windows=100, reason_counts={}, shift_q99=None)
    links = tuple(
        rb.GraphLink(gl.link, weak) if (gl.link.driver, gl.link.response) == ("c1", "c2") else gl
        for gl in site.model.links
    )
    model = rb.GraphModel(links, site.model.k, site.model.usable, site.model.calibration)
    assert not weak.powered(RELATION_GRAPH_K_GRID[0])
    score = site.score(frame, model)
    assert not (score.status["c2"].to_numpy() == rb.BROKEN).any()
    assert set(score.reason["c2"].to_numpy()) == {rb.NO_POWERED_LINK}
    assert not link_frame(score, "c1", "c2")["broken"].any()
    # Every channel status equals that of the graph without the link.
    absent = site.score(frame, without_link(model, "c1", "c2"))
    for channel in absent.status.columns:
        pd.testing.assert_series_equal(score.status[channel], absent.status[channel])
    state = {(e["driver"], e["response"]): e["state"] for e in rb.summary_json(model)["links"]}
    assert state[("c1", "c2")] == rb.UNPOWERED


def test_identity_links_are_excluded(site):
    identity = next(e for e in EDGES if e.kind == "identity")
    link = rb.fit_link(site.anom, identity, CAL_WEEKS, None)
    assert link.state == rb.IDENTITY_EXCLUDED and link.b is None and link.s is None
    assert rb.gain_scale(site.anom, identity, CAL_WEEKS, None) is None
    # c5 is computed from c2; its only link is the identity. A frozen c5 while c2 moves is never broken.
    frame, t0, t1 = freeze(site.frame, "c5", *DAY_FREEZE)
    score = site.score(frame)
    assert not (score.status["c5"].to_numpy() == rb.BROKEN).any()
    assert set(score.reason["c5"].to_numpy()) == {rb.NO_POWERED_LINK}
    assert set(link_frame(score, "c2", "c5")["reason"]) == {rb.IDENTITY_EXCLUDED}
    absent = site.score(frame, without_link(site.model, "c2", "c5"))
    pd.testing.assert_series_equal(score.status["c2"], absent.status["c2"])
    pd.testing.assert_series_equal(score.reason["c2"], absent.reason["c2"])
    state = {(e["driver"], e["response"]): e["state"] for e in rb.summary_json(site.model)["links"]}
    assert state[("c2", "c5")] == rb.IDENTITY_EXCLUDED


def test_channel_status_needs_half_of_its_testable_links():
    B, H = rb.BROKEN, rb.HOLDS
    assert rb.combine_votes([B]) == (B, None)
    assert rb.combine_votes([B, H]) == (B, None)  # half
    assert rb.combine_votes([B, H, H]) == (H, None)  # fewer than half
    assert rb.combine_votes([B, B, H, H]) == (B, None)
    assert rb.combine_votes([B, H, H, H]) == (H, None)
    # Links that are not testable do not count in the half.
    assert rb.combine_votes([B, H, rb.DRIVER_STILL, rb.COVERAGE, rb.NO_POWERED_LINK]) == (B, None)
    assert rb.combine_votes([H, rb.DRIVER_STILL]) == (H, None)
    # None testable: the most frequent reason; ties go in the order driver_still, coverage, no_powered_link.
    assert rb.combine_votes([rb.COVERAGE, rb.DRIVER_STILL, rb.COVERAGE]) == (rb.NOT_TESTABLE, rb.COVERAGE)
    assert rb.combine_votes([rb.COVERAGE, rb.DRIVER_STILL]) == (rb.NOT_TESTABLE, rb.DRIVER_STILL)
    assert rb.combine_votes([rb.NO_POWERED_LINK]) == (rb.NOT_TESTABLE, rb.NO_POWERED_LINK)
    assert rb.combine_votes([]) == (rb.NOT_TESTABLE, rb.NO_POWERED_LINK)


def test_single_link_break_is_attributed_to_both_ends(site):
    frame, t0, t1 = freeze(site.frame, "c2", *DAY_FREEZE)
    score = site.score(frame)
    only = link_frame(score, "c1", "c2")["broken"].to_numpy()
    others = np.zeros(len(score.index), dtype=bool)
    for gl, lf in score.links:
        if (gl.link.driver, gl.link.response) != ("c1", "c2"):
            others |= lf["broken"].to_numpy()
    both = (score.status["c1"].to_numpy() == rb.BROKEN) & (score.status["c2"].to_numpy() == rb.BROKEN)
    assert (both & only & ~others).any()
    # Wherever the one link is broken and c1 has no other testable link, both ends read broken.
    c1_others_testable = np.zeros(len(score.index), dtype=bool)
    for gl, lf in score.links:
        if gl.link.driver == "c1" and gl.link.response != "c2" and gl.scale is not None:
            if gl.scale.powered(site.model.k):
                c1_others_testable |= lf["reason"].to_numpy() == rb.TESTABLE
    lone = only & ~c1_others_testable
    assert lone.any()
    assert (score.status["c1"].to_numpy()[lone] == rb.BROKEN).all()
    assert (score.status["c2"].to_numpy()[lone] == rb.BROKEN).all()


def _status_score(broken_at: List[pd.Timestamp], index: pd.DatetimeIndex) -> rb.GraphScore:
    status = pd.DataFrame({"c": rb.HOLDS}, index=index)
    reason = pd.DataFrame({"c": None}, index=index, dtype=object)
    for t in broken_at:
        status.loc[t, "c"] = rb.BROKEN
    return rb.GraphScore(index=index, window=WINDOW, status=status, reason=reason)


def test_episode_status_reads_only_windows_inside_the_episode():
    index = pd.date_range(START, periods=SPD, freq=CADENCE)
    onset = START + pd.Timedelta(hours=8)
    end = START + pd.Timedelta(hours=12)
    # A broken window that ends before onset + window, or after the end, does not count.
    for t in (onset, onset + WINDOW - CADENCE, end + CADENCE, end + pd.Timedelta(hours=1)):
        assert rb.episode_status(_status_score([t], index), "c", onset, end) == (rb.HOLDS, None), t
    # One that lies inside counts, at both edges.
    for t in (onset + WINDOW, end):
        assert rb.episode_status(_status_score([t], index), "c", onset, end) == (rb.BROKEN, None), t
    # An episode shorter than the window reads the one window ending at its end.
    short_end = onset + pd.Timedelta(minutes=60)
    assert rb.episode_status(_status_score([short_end], index), "c", onset, short_end) == (rb.BROKEN, None)
    for t in (short_end - CADENCE, onset, short_end + CADENCE):
        assert rb.episode_status(_status_score([t], index), "c", onset, short_end) == (rb.HOLDS, None), t
    # Nothing holds or breaks: the most frequent reason of the read windows.
    status = pd.DataFrame({"c": rb.NOT_TESTABLE}, index=index)
    reason = pd.DataFrame({"c": rb.COVERAGE}, index=index, dtype=object)
    reason.loc[onset + WINDOW : end, "c"] = rb.DRIVER_STILL
    reason.loc[end - pd.Timedelta(minutes=10) : end, "c"] = rb.COVERAGE
    score = rb.GraphScore(index=index, window=WINDOW, status=status, reason=reason)
    assert rb.episode_status(score, "c", onset, end) == (rb.NOT_TESTABLE, rb.DRIVER_STILL)


def test_shift_statistic_changes_no_status(site, monkeypatch):
    frames = [freeze(site.frame, "c2", *DAY_FREEZE), freeze(site.frame, "c1", *DRIVER_FREEZE, jitter=0.5)]
    baseline = [site.score(f) for f, _, _ in frames]
    for gl, frame in baseline[0].links:
        if gl.link.fitted:
            assert frame["shift"].notna().any()

    def episode_statuses(score: rb.GraphScore):
        out = []
        for channel in score.status.columns:
            for onset, end in [(t0, t1) for _, t0, t1 in frames] + [(START + pd.Timedelta(days=60), None)]:
                out.append(rb.episode_status(score, channel, onset, end))
        return out

    rng = np.random.default_rng(3)
    patches = [
        lambda data, rows, link: np.full(rows.size, 1e6),
        lambda data, rows, link: np.full(rows.size, -1e6),
        lambda data, rows, link: np.zeros(rows.size),
        lambda data, rows, link: np.full(rows.size, np.nan),
        lambda data, rows, link: rng.normal(0.0, 50.0, rows.size),
    ]
    for patch in patches:
        monkeypatch.setattr(rb, "_window_shift", patch)
        for (frame, _, _), base in zip(frames, baseline):
            got = site.score(frame)
            pd.testing.assert_frame_equal(got.status, base.status)
            pd.testing.assert_frame_equal(got.reason, base.reason)
            for (_, a), (_, b) in zip(got.links, base.links):
                pd.testing.assert_series_equal(a["broken"], b["broken"])
                pd.testing.assert_series_equal(a["z"], b["z"])
            assert episode_statuses(got) == episode_statuses(base)
            assert [(e.channel, e.onset, e.end) for e in rb.episodes_of(got)] == [
                (e.channel, e.onset, e.end) for e in rb.episodes_of(base)
            ]
    # The patch reached the shift: with 1e6 every scored window of a fitted link is "shifted".
    monkeypatch.setattr(rb, "_window_shift", patches[0])
    got = site.score(frames[0][0])
    lf = link_frame(got, "c1", "c2")
    assert lf.loc[lf["reason"] != rb.COVERAGE, "shifted"].all()


def test_calibration_signature_has_no_fault_input():
    params = list(inspect.signature(rb.calibrate_k).parameters)
    assert params == ["anom", "edges", "masks", "weeks"]
    banned = ("fault", "inject", "label", "truth", "event", "episode", "anomal_mask", "test")
    for fn in (rb.calibrate_k, rb.build_graph, rb.fit_link, rb.gain_scale):
        for name in inspect.signature(fn).parameters:
            assert not any(word in name for word in banned), (fn.__name__, name)


def _walk(value, key=None):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v, key)
    else:
        yield key, value


def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def test_summary_json_holds_ratios_only(site):
    summary = rb.summary_json(site.model)
    json.dumps(summary)
    keys = set(_keys(summary))
    assert not keys & {"slope", "level", "median_value", "scale", "b", "s", "centre"}
    assert not any("slope" in k or "level" in k or "value" in k for k in keys)
    counts = {"calibration_weeks", "calibration_windows", "gain_windows"}
    shares = set(rb.WINDOW_REASONS)
    ratios = {"gain_ratio_median", "gain_ratio_spread"}
    k_values = {"k", "first_k_all_weeks", "first_k_forward"}
    numbers = []
    for key, value in _walk(summary):
        if isinstance(value, bool) or value is None or isinstance(value, str):
            continue
        assert key in counts | shares | ratios | k_values, key
        if key in counts:
            assert isinstance(value, int) and value >= 0
        if key in shares:
            assert 0.0 <= value <= 1.0
        if key in k_values:
            assert value in RELATION_GRAPH_K_GRID
        numbers.append(float(value))
    assert summary["k"] == site.model.k and summary["usable"] is True
    by_pair = {(e["driver"], e["response"]): e for e in summary["links"]}
    assert set(by_pair) == {(e.driver, e.response) for e in EDGES}
    for gl in site.model.links:
        entry = by_pair[(gl.link.driver, gl.link.response)]
        if entry["testability_share"] is not None:
            assert math.isclose(sum(entry["testability_share"].values()), 1.0)
        # No slope in channel units and no s anywhere in the summary.
        for secret in (gl.link.b, gl.link.s, gl.link.centre):
            if secret is not None:
                assert all(not math.isclose(secret, n) for n in numbers)
    assert by_pair[("c1", "c2")]["state"] == rb.CONFIRMED_POWERED


def test_window_stats_and_fit_link_agree_with_the_graph(site):
    edge = EDGES[0]
    link = rb.fit_link(site.anom, edge, CAL_WEEKS, None)
    assert link.state == rb.FITTED and link.b > 0 and link.s > 0
    gl = next(g for g in site.model.links if (g.link.driver, g.link.response) == ("c1", "c2"))
    assert math.isclose(link.b, gl.link.b) and math.isclose(link.s, gl.link.s)
    stats = rb.window_stats(site.anom, link, None)
    lf = link_frame(site.clean, "c1", "c2")
    assert (stats["reason"] == lf["reason"]).all()
    np.testing.assert_allclose(stats["g"].to_numpy(), lf["g"].to_numpy(), equal_nan=True)
    assert set(stats["reason"]) == set(rb.WINDOW_REASONS)
    # Coverage exactly where fewer than half of the window's samples are valid pairs.
    width = int(WINDOW / CADENCE)
    assert ((stats["valid"] < RELATION_GRAPH_MIN_WINDOW_FILL * width) == (stats["reason"] == rb.COVERAGE)).all()
    # The gain ratio is near 1 on clean testable windows.
    assert 0.8 < gl.scale.median < 1.2
