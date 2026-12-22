"""Tests of the direction methods ``granger`` and ``te`` (ADR-092 §4.2, SRD-3).

On the synthetic site of ``synthetic.py`` (seed 0, 70 days from 2026-04-01) and on made-up
15-minute series; no tenant data. Small surrogate counts keep the run short; the
pre-registered 99 are for the real run.

The synthetic site is cut here into ONE 70-day period, not the two 35-day halves of
``test_association.py``. Measured while writing this test (19 surrogates): on the 35-day
halves, granger heating_sp -> pipe has p_tail 0.76 in A and 9e-8 in B; the setpoint moves
only every 2 to 5 days, and the 7-day anomaly profile adds steps the pipe never follows, so
35 days hold too few informative steps. On the 70-day period p_tail is 0.0035.

The made-up sites put the series straight onto the 15-minute grid (each value held for the
three 5-minute samples of its block), with no anomaly transform, so the planted structure is
exactly the one the methods see.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pandas as pd
import pytest

from tests.research.relation_discovery import direction, nulls, params, prep, synthetic
from tests.research.relation_discovery.prep import Block, Channel

PERIODS = {"A": ("2026-04-01T00:00:00Z", "2026-06-10T00:00:00Z")}
PRIMARY = "A|all|all"
N_SURR = 19
MADE_UP_STRATUM = "M|all|all"


def _find(cells, method, a, b, stratum):
    hits = [c for c in cells if (c.method, c.a, c.b, c.stratum) == (method, a, b, stratum)]
    assert len(hits) == 1, (method, a, b, stratum, len(hits))
    return hits[0]


@pytest.fixture(scope="module")
def site() -> prep.Site:
    frame, channels, _ = synthetic.synthetic_site(seed=0)
    return prep.build_site(frame=frame, channels=channels, periods=PERIODS)


@pytest.fixture(scope="module")
def granger_run(site) -> list[nulls.Cell]:
    """Every ordered pair in the primary stratum, granger only, FDR over the run's granger cells."""
    return nulls.apply_fdr(direction.run(site, strata=[PRIMARY], methods=("granger",), jobs=2, n_surrogates=N_SURR))


# --------------------------------------------------------------------------- #
# Made-up sites
# --------------------------------------------------------------------------- #


def made_up_site(series: dict[str, np.ndarray], start: str = "2026-03-02") -> prep.Site:
    """A site whose coarse series are exactly ``series`` (15-minute values), one period ``M``, no light."""
    keys = sorted(series)
    n_coarse = len(next(iter(series.values())))
    assert n_coarse % 96 == 0, "whole days only"
    fine_index = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=3 * n_coarse, freq="5min", name="timestamp")
    levels = pd.DataFrame({k: np.repeat(np.asarray(series[k], dtype=float), 3) for k in keys}, index=fine_index)
    coarse = prep.coarse(levels)
    for k in keys:
        np.testing.assert_allclose(coarse[k].to_numpy(), series[k], rtol=0, atol=1e-12)
    days = n_coarse // 96
    period = (fine_index[0], fine_index[0] + pd.Timedelta(days=days))
    masks = {MADE_UP_STRATUM: np.ones(len(fine_index), dtype=bool)}
    untestable = {"M|all|day": "no_light_channel", "M|all|night": "no_light_channel"}
    positions = np.arange(len(fine_index), dtype=np.int64)
    return prep.Site(
        levels=levels,
        anomalies=levels.copy(),
        coarse=coarse,
        channels=tuple(Channel(k, "indoor_sensor", None, None, "product", True) for k in keys),
        light_key=None,
        dark_level=None,
        masks=masks,
        blocks={("M", "all"): Block("M", "all", positions, days, True)},
        summary={},
        periods={"M": period},
        untestable=untestable,
    )


def _ar1(rng, n, phi, sd=1.0):
    eps = rng.normal(0.0, sd * math.sqrt(1 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def _delayed(v: np.ndarray, k: int, fill: float = 0.0) -> np.ndarray:
    return np.concatenate([np.full(k, fill), v[:-k]])


# --------------------------------------------------------------------------- #
# Granger
# --------------------------------------------------------------------------- #


def test_granger_finds_the_planted_direction(granger_run, site):
    keys = sorted(c.key for c in site.channels)
    assert len(granger_run) == len(keys) * (len(keys) - 1)  # every ordered pair once
    forward = _find(granger_run, "granger", "heating_sp", "pipe", PRIMARY)
    backward = _find(granger_run, "granger", "pipe", "heating_sp", PRIMARY)
    assert forward.status == backward.status == "tested"
    assert forward.q is not None and backward.q is not None
    assert forward.significant, forward
    assert not backward.significant, backward
    assert forward.T > backward.T
    # The planted delay is 30 minutes: the chosen order reaches it.
    assert forward.lag_minutes >= 30, forward


def test_granger_never_uses_lag_zero():
    rng = np.random.default_rng(11)
    n = 40 * 96
    x = rng.normal(0.0, 1.0, n)
    y = x + rng.normal(0.0, 0.3, n)
    # The pair is strongly tied at lag 0 (so lag 0 in the model WOULD read as a link) ...
    assert np.corrcoef(x, y)[0, 1] > 0.9
    site = made_up_site({"x": x, "y": y})
    cells = nulls.apply_fdr(direction.run(site, strata=[MADE_UP_STRATUM], methods=("granger",), n_surrogates=N_SURR))
    assert len(cells) == 2
    for cell in cells:
        assert cell.status == "tested", cell
        # ... but neither past predicts the other: not significant either way.
        assert not cell.significant, cell
        assert cell.T < 0.01, cell
        assert cell.lag_minutes >= params.COARSE_MINUTES


def _own_bic(zx: np.ndarray, zy: np.ndarray, p: int) -> float:
    """BIC of the full Granger model of order p, built row by row (independent of direction.py)."""
    rows = []
    response = []
    for t in range(p, zy.size):
        rows.append([1.0] + [zy[t - j] for j in range(1, p + 1)] + [zx[t - j] for j in range(1, p + 1)])
        response.append(zy[t])
    A = np.array(rows)
    b = np.array(response)
    beta, *_ = np.linalg.lstsq(A, b, rcond=None)
    rss = float(np.sum((b - A @ beta) ** 2))
    n = b.size
    return n * math.log(rss / n) + (1 + 2 * p) * math.log(n)


def test_granger_order_is_chosen_by_bic():
    rng = np.random.default_rng(5)
    n = 30 * 96
    x = _ar1(rng, n, 0.5)
    y = np.zeros(n)
    e = rng.normal(0.0, 0.6, n)
    for t in range(4, n):
        y[t] = 0.3 * y[t - 1] + 0.6 * x[t - 4] + e[t]
    site = made_up_site({"x": x, "y": y})
    cell = direction.granger(site, "x", "y", MADE_UP_STRATUM, n_surrogates=5)
    assert cell.status == "tested", cell
    order = cell.extra["granger_order"]
    assert order in params.GRANGER_ORDERS
    full = np.ones(n, dtype=bool)
    zx = prep.normal_scores(x, full)
    zy = prep.normal_scores(y, full)
    own = {p: _own_bic(zx, zy, p) for p in params.GRANGER_ORDERS}
    best = min(own, key=own.get)
    # Not trivially the first order: x acts at 4 steps, so the smallest BIC is at a longer order.
    assert best != params.GRANGER_ORDERS[0], own
    assert order == best, (order, own)
    assert cell.lag_minutes == best * params.COARSE_MINUTES
    assert cell.n == n - best
    # The F test's p is written, not used.
    assert 0.0 <= cell.extra["f_p"] <= 1.0
    assert cell.significant is False and cell.q is None


# --------------------------------------------------------------------------- #
# Transfer entropy
# --------------------------------------------------------------------------- #


def test_te_detects_a_nonlinear_direction():
    rng = np.random.default_rng(3)
    n = 40 * 96
    x = rng.normal(0.0, 1.0, n)
    y = np.abs(_delayed(x, 2)) + rng.normal(0.0, 0.1, n)
    # Linear tools miss it: abs(x) is uncorrelated with x.
    assert abs(np.corrcoef(x[:-2], y[2:])[0, 1]) < 0.05
    site = made_up_site({"x": x, "y": y})
    cells = nulls.apply_fdr(direction.run(site, strata=[MADE_UP_STRATUM], methods=("te",), n_surrogates=N_SURR))
    forward = _find(cells, "te", "x", "y", MADE_UP_STRATUM)
    backward = _find(cells, "te", "y", "x", MADE_UP_STRATUM)
    assert forward.status == backward.status == "tested"
    assert forward.significant, forward
    assert not backward.significant, backward
    assert forward.lag_minutes == 2 * params.COARSE_MINUTES, forward
    assert forward.T > 0.3, forward  # bits


def _plugin_mi(a: np.ndarray, b: np.ndarray, bins: int) -> float:
    joint = np.zeros((bins, bins))
    for i, j in zip(a.astype(int), b.astype(int)):
        joint[i, j] += 1
    joint /= joint.sum()
    pa, pb = joint.sum(axis=1), joint.sum(axis=0)
    nz = joint > 0
    return float(np.sum(joint[nz] * np.log2(joint[nz] / np.outer(pa, pb)[nz])))


def test_te_conditions_on_the_response_past():
    rng = np.random.default_rng(9)
    n = 40 * 96
    # y: a 4-level Markov chain that stays put with probability 0.95 (strongly autocorrelated,
    # and its past is fully summarised by y_{t-1}).
    y = np.empty(n)
    y[0] = 0
    for t in range(1, n):
        y[t] = y[t - 1] if rng.random() < 0.95 else rng.choice([v for v in range(4) if v != y[t - 1]])
    # x only echoes y's past: x_t = y_{t-1} + small noise. It carries nothing about y_t beyond y_{t-1}.
    x = _delayed(y, 1, fill=y[0]) + rng.normal(0.0, 0.05, n)
    # Without the conditioning on y_{t-1}, x_{t-1} would read as a strong driver of y_t.
    assert _plugin_mi(y[2:], np.rint(x[1:-1]).clip(0, 3), params.TE_BINS) > 0.5
    site = made_up_site({"x": x, "y": y})
    cells = nulls.apply_fdr(direction.run(site, strata=[MADE_UP_STRATUM], methods=("te",), n_surrogates=N_SURR))
    forward = _find(cells, "te", "x", "y", MADE_UP_STRATUM)
    assert forward.status == "tested", forward
    assert not forward.significant, forward
    assert forward.T < 0.02, forward


# --------------------------------------------------------------------------- #
# Run, layout and the 15-minute series
# --------------------------------------------------------------------------- #


def test_both_directions_are_run_and_cells_are_directed(site):
    strata = [PRIMARY, "A|all|day"]
    cells = direction.run(site, pairs=[("pipe", "heating_sp"), ("light", "temperature")], strata=strata,
                          n_surrogates=3)
    expected = [
        (m, x, y, s)
        for m in direction.METHODS
        for a, b in [("heating_sp", "pipe"), ("light", "temperature")]
        for x, y in ((a, b), (b, a))
        for s in strata
    ]
    assert [(c.method, c.a, c.b, c.stratum) for c in cells] == expected
    assert len(cells) == 2 * 2 * 2 * 2
    for c in cells:
        assert c.directed is True
        assert c.status == "tested", c
        assert c.sign is None
        assert c.q is None  # FDR is not applied by run()
        assert c.lag_minutes > 0 and c.lag_minutes % params.COARSE_MINUTES == 0
        assert c.n_surrogates == 3
    # Both directions of a pair are separate tests with their own statistic.
    f = _find(cells, "granger", "heating_sp", "pipe", PRIMARY)
    b = _find(cells, "granger", "pipe", "heating_sp", PRIMARY)
    assert f.T != b.T
    with pytest.raises(ValueError):
        direction.run(site, methods=("xcorr",))
    with pytest.raises(ValueError):
        direction.granger(site, "pipe", "pipe", PRIMARY, n_surrogates=3)


def _coarse_target(site: prep.Site, stratum: str) -> np.ndarray:
    """The stratum's mask at each coarse block's first 5-minute sample, inside the block."""
    fine = site.levels.index.get_indexer(site.coarse.index)
    assert (fine >= 0).all()
    starts = np.asarray(site.masks[stratum])[fine]
    block = nulls.block_of(site, stratum)
    in_block = np.zeros(len(site.coarse), dtype=bool)
    in_block[nulls.coarse_positions(site, block.positions)] = True
    return starts & in_block


def _finite_at(v: np.ndarray, lag: int) -> np.ndarray:
    out = np.zeros(v.size, dtype=bool)
    out[lag:] = np.isfinite(v[: v.size - lag])
    return out


def test_direction_uses_the_coarse_series(site):
    stratum = "A|all|day"
    co = site.coarse
    vx = co["light"].to_numpy(dtype=float)
    vy = co["temperature"].to_numpy(dtype=float)
    target = _coarse_target(site, stratum)
    assert 0 < target.sum() < len(co)

    g = direction.granger(site, "light", "temperature", stratum, n_surrogates=3)
    assert g.status == "tested", g
    p = g.extra["granger_order"]
    rows = target & np.isfinite(vy)
    for lag in range(1, p + 1):
        rows &= _finite_at(vy, lag) & _finite_at(vx, lag)
    assert g.n == int(rows.sum())

    t = direction.te(site, "light", "temperature", stratum, n_surrogates=3)
    assert t.status == "tested", t
    lag = t.lag_minutes // params.COARSE_MINUTES
    te_rows = target & np.isfinite(vy) & _finite_at(vy, 1) & _finite_at(vx, lag)
    assert t.n == int(te_rows.sum())

    # A 15-minute count, not a 5-minute one: the stratum holds about three times as many fine samples.
    fine = int((np.asarray(site.masks[stratum]) & np.isfinite(site.anomalies["temperature"].to_numpy())).sum())
    assert fine > 2.5 * g.n
    # A NaN in the coarse response removes exactly the rows that read it.
    first = int(np.flatnonzero(rows)[0])
    holed = co.copy()
    holed.iloc[first, holed.columns.get_loc("temperature")] = np.nan
    g2 = direction.granger(dataclasses.replace(site, coarse=holed), "light", "temperature", stratum, n_surrogates=3)
    assert g2.extra["granger_order"] == p
    lost = sum(bool(rows[first + k]) for k in range(0, p + 1) if first + k < rows.size)
    assert g2.n == g.n - lost


def test_direction_run_is_identical_with_one_and_two_jobs(site):
    pairs = [("heating_sp", "pipe"), ("daily_only", "noise_only")]
    strata = [PRIMARY, "A|all|night"]
    one = direction.run(site, pairs=pairs, strata=strata, jobs=1, n_surrogates=5)
    two = direction.run(site, pairs=pairs, strata=strata, jobs=2, n_surrogates=5)
    assert len(one) == 2 * 2 * 2 * 2
    assert [c.as_json() for c in one] == [c.as_json() for c in two]
    tested = [c for c in one if c.status == "tested"]
    assert len(tested) == len(one)
    # Every pair of a block gets the same surrogate shifts.
    assert {tuple(c.extra["shifts"]) for c in tested} == {nulls.surrogate_shifts(70, n=5)}


def test_untestable_cells_say_why(site):
    rng = np.random.default_rng(1)
    n = 40 * 96
    x = rng.normal(0.0, 1.0, n)
    made = made_up_site({"x": x, "y": rng.normal(0.0, 1.0, n), "flat": np.full(n, 2.0)})
    for fn in (direction.granger, direction.te):
        day = fn(made, "x", "y", "M|all|day", n_surrogates=3)
        assert day.status == "untestable" and day.reason == "no_light_channel"
        const = fn(made, "x", "flat", MADE_UP_STRATUM, n_surrogates=3)
        assert const.status == "untestable" and const.reason == "constant"
        with pytest.raises(KeyError):
            fn(made, "x", "y", "Z|all|all", n_surrogates=3)
    # Too few coarse target rows: keep MIN_STRATUM_COARSE rows (tested) or one fewer (untestable).
    short = made_up_site({"x": x[: 8 * 96], "y": x[: 8 * 96] ** 2})
    co = short.coarse.copy()
    keep = params.MIN_STRATUM_COARSE + 1  # te rows need y_{t-1}: the first row has none
    co.iloc[keep:, co.columns.get_loc("y")] = np.nan
    at = dataclasses.replace(short, coarse=co)
    assert direction.te(at, "x", "y", MADE_UP_STRATUM, n_surrogates=3).status == "tested"
    co2 = co.copy()
    co2.iloc[keep - 1:, co2.columns.get_loc("y")] = np.nan
    below = direction.te(dataclasses.replace(short, coarse=co2), "x", "y", MADE_UP_STRATUM, n_surrogates=3)
    assert below.status == "untestable" and below.reason == "too_few_samples"
    assert below.n == params.MIN_STRATUM_COARSE - 1
    g_below = direction.granger(dataclasses.replace(short, coarse=co2), "x", "y", MADE_UP_STRATUM, n_surrogates=3)
    assert g_below.status == "untestable" and g_below.reason == "too_few_samples"
    assert g_below.n == params.MIN_STRATUM_COARSE - 1  # order 1 keeps the most rows
    # An empty stratum of the synthetic layout.
    empty_site = prep.build_site(frame=synthetic.synthetic_site(seed=0)[0], channels=synthetic.CHANNELS,
                                 periods={"A": PERIODS["A"], "B": ("2026-06-10T00:00:00Z", "2026-06-20T00:00:00Z")})
    for fn in (direction.granger, direction.te):
        cell = fn(empty_site, "heating_sp", "pipe", "B|winter|all", n_surrogates=3)
        assert cell.status == "untestable" and cell.reason == "no_data_in_period"
