"""Tests of the controller-aware methods ``partial_all`` and ``controller_residual`` and of the
mediator and suppressor diagnostics (ADR-092 §4.3, SRD-4).

On the synthetic site of ``synthetic.py`` (seed 0, 70 days from 2026-04-01, ONE 70-day
period as in ``test_direction.py``) and on made-up 15-minute series; no tenant data. Small
surrogate counts keep the run short; the pre-registered 99 are for the real run.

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

from tests.research.relation_discovery import association, conditional, nulls, params, prep, synthetic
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
def partial_run(site) -> list[nulls.Cell]:
    """Every ordered pair in the primary stratum, partial_all only, FDR over the run's partial_all cells."""
    return nulls.apply_fdr(conditional.run(site, strata=[PRIMARY], methods=("partial_all",), jobs=2,
                                           n_surrogates=N_SURR))


@pytest.fixture(scope="module")
def xcorr_run(site) -> list[nulls.Cell]:
    """Every unordered pair in the primary stratum, xcorr only, FDR over the run's xcorr cells."""
    return nulls.apply_fdr(association.run(site, strata=[PRIMARY], methods=("xcorr",), jobs=2, n_surrogates=N_SURR))


# --------------------------------------------------------------------------- #
# Made-up sites
# --------------------------------------------------------------------------- #


def made_up_site(series: dict[str, np.ndarray], roles: dict[str, str] | None = None,
                 start: str = "2026-03-02") -> prep.Site:
    """A site whose coarse series are exactly ``series`` (15-minute values), one period ``M``, no light."""
    roles = roles or {}
    keys = sorted(series)
    n_coarse = len(next(iter(series.values())))
    assert n_coarse % 96 == 0, "whole days only"
    fine_index = pd.date_range(pd.Timestamp(start, tz="UTC"), periods=3 * n_coarse, freq="5min", name="timestamp")
    levels = pd.DataFrame({k: np.repeat(np.asarray(series[k], dtype=float), 3) for k in keys}, index=fine_index)
    coarse = prep.coarse(levels)
    for k in keys:
        np.testing.assert_allclose(coarse[k].to_numpy(), series[k], rtol=0, atol=1e-12)
    days = n_coarse // 96
    return prep.Site(
        levels=levels,
        anomalies=levels.copy(),
        coarse=coarse,
        channels=tuple(Channel(k, roles.get(k, "indoor_sensor"), None, None, "product", True) for k in keys),
        light_key=None,
        dark_level=None,
        masks={MADE_UP_STRATUM: np.ones(len(fine_index), dtype=bool)},
        blocks={("M", "all"): Block("M", "all", np.arange(len(fine_index), dtype=np.int64), days, True)},
        summary={},
        periods={"M": (fine_index[0], fine_index[0] + pd.Timedelta(days=days))},
        untestable={"M|all|day": "no_light_channel", "M|all|night": "no_light_channel"},
    )


def _ar1(rng, n, phi, sd=1.0):
    eps = rng.normal(0.0, sd * math.sqrt(1 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + eps[i]
    return out


def _delayed(v: np.ndarray, k: int) -> np.ndarray:
    return np.concatenate([np.full(k, v[0]), v[:-k]])


class _Spy:
    """Records every call of ``conditional.residualize`` and passes it through."""

    def __init__(self, real):
        self.real = real
        self.calls: list[dict] = []

    def __call__(self, design, targets, labels, rows):
        self.calls.append({"design": np.array(design, copy=True), "labels": list(labels),
                           "rows": np.array(rows, copy=True), "targets": np.array(targets, copy=True)})
        return self.real(design, targets, labels, rows)


def _block_scores(site: prep.Site, stratum: str, key: str) -> np.ndarray:
    """A channel's normal scores over the stratum's coarse block, on the whole coarse index (independent of conditional.py)."""
    block = nulls.block_of(site, stratum)
    in_block = np.zeros(len(site.coarse), dtype=bool)
    in_block[nulls.coarse_positions(site, block.positions)] = True
    return prep.normal_scores(site.coarse[key].to_numpy(dtype=float), in_block)


def _check_design_columns(site: prep.Site, stratum: str, call: dict, x: str, y: str) -> None:
    """Every design column is its label's channel at its label's lag before t, and is neither x nor y at any lag."""
    rows = call["rows"]
    assert rows.size == call["design"].shape[0] > 0
    assert len(call["labels"]) == call["design"].shape[1]
    for j, (key, lag) in enumerate(call["labels"]):
        steps = lag // params.COARSE_MINUTES
        expected = _block_scores(site, stratum, key)[rows - steps]
        np.testing.assert_allclose(call["design"][:, j], expected, rtol=0, atol=1e-12, err_msg=f"{key}@{lag}")
    for pair_key in (x, y):
        z = _block_scores(site, stratum, pair_key)
        for steps in range(0, 25):
            ref = z[rows - steps]
            ok = np.isfinite(ref)
            for j in range(call["design"].shape[1]):
                col = call["design"][ok, j]
                if np.ptp(col) == 0.0:
                    continue
                r = np.corrcoef(col, ref[ok])[0, 1]
                assert abs(r) < 0.999, (pair_key, steps, call["labels"][j], r)


# --------------------------------------------------------------------------- #
# partial_all on the synthetic site
# --------------------------------------------------------------------------- #


def test_partial_all_unmasks_the_controlled_pipe_link(partial_run, site):
    keys = sorted(c.key for c in site.channels)
    assert len(partial_run) == len(keys) * (len(keys) - 1)  # every ordered pair once
    assert all(c.status == "tested" and c.q is not None for c in partial_run)
    cell = _find(partial_run, "partial_all", "pipe", "temperature", PRIMARY)
    assert cell.significant, cell
    assert cell.sign == 1, cell
    # The controller hides the link in the marginal correlation; holding the others fixed shows it.
    assert cell.T > abs(cell.extra["marginal_r"]), cell
    assert cell.extra["dropped"] == []
    assert cell.extra["conditioning_channels"] == len(keys) - 2
    assert cell.extra["conditioning_columns"] == (len(keys) - 2) * len(params.CONDITIONING_LAGS_MINUTES)
    assert cell.lag_minutes in params.CONDITIONAL_LAGS_MINUTES
    assert cell.extra["r_by_lag"][cell.lag_minutes] == pytest.approx(cell.extra["r"])
    assert cell.T == pytest.approx(max(abs(v) for v in cell.extra["r_by_lag"].values()))


def test_partial_all_drops_the_indirect_link(partial_run, xcorr_run):
    xc = _find(xcorr_run, "xcorr", "humidity", "light", PRIMARY)
    assert xc.status == "tested" and xc.significant, xc
    cell = _find(partial_run, "partial_all", "light", "humidity", PRIMARY)
    assert cell.status == "tested", cell
    assert not cell.significant, cell
    # The marginal correlation on the same rows is strong: the drop is the conditioning's work.
    assert abs(cell.extra["marginal_r"]) > 0.4, cell
    assert cell.T < abs(cell.extra["marginal_r"]) / 4, cell


def test_conditioning_uses_only_the_fixed_lags_before_t(site, monkeypatch):
    spy = _Spy(conditional.residualize)
    monkeypatch.setattr(conditional, "residualize", spy)
    x, y = "pipe", "temperature"
    cell = conditional.partial_all(site, x, y, PRIMARY, n_surrogates=3)
    assert cell.status == "tested", cell
    assert len(spy.calls) == 1 + cell.n_surrogates  # the real fit, then one per surrogate
    others = sorted(c.key for c in site.channels if c.key not in (x, y))
    expected = [(k, lag) for k in others for lag in params.CONDITIONING_LAGS_MINUTES]
    for call in spy.calls:
        assert call["labels"] == expected
    first = spy.calls[0]
    assert first["rows"].size == cell.n
    _check_design_columns(site, PRIMARY, first, x, y)
    # Every row is a target sample t of the stratum.
    assert _target(site, PRIMARY)[first["rows"]].all()
    # The targets are y(t) (scored over the stratum) and x(t - l) for every conditional lag, on the same rows.
    assert first["targets"].shape == (cell.n, 1 + len(params.CONDITIONAL_LAGS_MINUTES))
    zy = prep.normal_scores(site.coarse[y].to_numpy(dtype=float), _target(site, PRIMARY))
    np.testing.assert_allclose(first["targets"][:, 0], zy[first["rows"]], rtol=0, atol=1e-12)
    zx = _block_scores(site, PRIMARY, x)
    for j, lag in enumerate(params.CONDITIONAL_LAGS_MINUTES):
        np.testing.assert_allclose(first["targets"][:, 1 + j], zx[first["rows"] - lag // params.COARSE_MINUTES],
                                   rtol=0, atol=1e-12)


def _target(site: prep.Site, stratum: str) -> np.ndarray:
    fine = site.levels.index.get_indexer(site.coarse.index)
    block = nulls.block_of(site, stratum)
    in_block = np.zeros(len(site.coarse), dtype=bool)
    in_block[nulls.coarse_positions(site, block.positions)] = True
    return np.asarray(site.masks[stratum])[fine] & in_block


# --------------------------------------------------------------------------- #
# controller_residual
# --------------------------------------------------------------------------- #


def test_controller_residual_excludes_the_pair_from_the_controller_set(site, monkeypatch):
    controllers = sorted(c.key for c in site.channels if c.role in params.CONTROLLER_ROLES)
    assert controllers == ["heating_sp", "pipe", "vent"]
    for x, y in [("pipe", "temperature"), ("heating_sp", "pipe"), ("temperature", "vent")]:
        spy = _Spy(conditional.residualize)
        monkeypatch.setattr(conditional, "residualize", spy)
        cell = conditional.controller_residual(site, x, y, PRIMARY, n_surrogates=3)
        assert cell.status == "tested", cell
        assert spy.calls, (x, y)
        expected_keys = [k for k in controllers if k not in (x, y)]
        expected = [(k, lag) for k in expected_keys for lag in params.CONDITIONING_LAGS_MINUTES]
        for call in spy.calls:
            assert call["labels"] == expected, (x, y, call["labels"])
            assert not {k for k, _ in call["labels"]} & {x, y}
        _check_design_columns(site, PRIMARY, spy.calls[0], x, y)
        assert cell.extra["controller_keys"] == expected_keys
        assert cell.extra["controller_channels"] == len(expected_keys)


def test_controller_residual_reveals_a_disturbance_link():
    rng = np.random.default_rng(21)
    n = 40 * 96
    d = _ar1(rng, n, 0.9)  # the disturbance
    noise_u = _ar1(rng, n, 0.5)
    u = d + noise_u  # the actuator cancels d at once, with its own error
    y = d - u + rng.normal(0.0, 0.3, n)  # what is left of d on y is nothing
    made = made_up_site({"d": d, "u": u, "y": y}, roles={"u": "actuator_state"})
    xc = nulls.apply_fdr([association.xcorr(made, "d", "y", MADE_UP_STRATUM, n_surrogates=N_SURR)])[0]
    assert xc.status == "tested", xc
    assert not xc.significant, xc
    cells = nulls.apply_fdr(conditional.run(made, pairs=[("d", "y")], strata=[MADE_UP_STRATUM],
                                            methods=("controller_residual",), n_surrogates=N_SURR))
    cell = _find(cells, "controller_residual", "d", "y", MADE_UP_STRATUM)
    assert cell.extra["controller_keys"] == ["u"]
    assert cell.significant, cell
    assert cell.sign == 1 and cell.lag_minutes == 0, cell
    assert cell.T > 0.3, cell


def test_controller_residual_without_controllers_is_computed():
    rng = np.random.default_rng(4)
    n = 30 * 96
    x = _ar1(rng, n, 0.8)
    y = _delayed(x, 2) + rng.normal(0.0, 0.5, n)
    made = made_up_site({"x": x, "y": y})
    cell = conditional.controller_residual(made, "x", "y", MADE_UP_STRATUM, n_surrogates=5)
    assert cell.status == "tested", cell
    assert cell.extra["controller_channels"] == 0 and cell.extra["controller_keys"] == []
    assert cell.lag_minutes == 30 and cell.sign == 1, cell
    # With no controller the residual is y minus its mean: r is the normal-score correlation.
    full = np.ones(n, dtype=bool)
    zx, zy = prep.normal_scores(x, full), prep.normal_scores(y, full)
    rows = np.arange(24, n)  # every conditional lag of x finite
    assert cell.n == rows.size
    assert cell.extra["r"] == pytest.approx(np.corrcoef(zx[rows - 2], zy[rows])[0, 1], abs=1e-9)


# --------------------------------------------------------------------------- #
# Diagnostics
# --------------------------------------------------------------------------- #


def test_mediator_is_the_middle_channel_of_a_made_up_chain():
    rng = np.random.default_rng(8)
    n = 30 * 96
    x = _ar1(rng, n, 0.7)
    m = _delayed(x, 1) + rng.normal(0.0, 0.4, n)
    y = _delayed(m, 1) + rng.normal(0.0, 0.4, n)
    z = _ar1(rng, n, 0.7)  # unrelated to x, m and y
    made = made_up_site({"x": x, "m": m, "y": y, "z": z})
    out = conditional.diagnostics(made, "x", "y", 30, "M")
    assert out["status"] == "tested" and out["driver"] == "x" and out["response"] == "y"
    assert out["lag_minutes"] == 30
    assert set(out["per_channel"]) == {"m", "z"}
    assert out["per_channel"]["m"]["lag_minutes"] == 15  # y follows m by one 15-minute step
    # Both third channels lower |r| (z only by chance, and barely), so the test checks the
    # ranking: the mediator is the z with the LARGEST drop, which is m.
    assert out["per_channel"]["z"]["change"] < 0, out["per_channel"]
    assert out["per_channel"]["m"]["change"] < out["per_channel"]["z"]["change"]
    assert out["mediator"]["channel"] == "m", out
    assert out["mediator"]["share_removed"] > 0.8, out
    assert "p_tail" not in out and "p" not in out
    # The pair given in the other order with a negative lag reads the same way round.
    back = conditional.diagnostics(made, "y", "x", -30, "M")
    assert (back["driver"], back["response"], back["mediator"]["channel"]) == ("x", "y", "m")


def test_suppressor_is_reported_when_a_third_channel_raises_the_correlation():
    rng = np.random.default_rng(13)
    n = 30 * 96
    s = _ar1(rng, n, 0.6)
    z = _ar1(rng, n, 0.6)
    w = _ar1(rng, n, 0.6)
    x = s + z  # z contaminates x ...
    y = s - 0.3 * z + rng.normal(0.0, 0.3, n)  # ... and pulls y the other way
    made = made_up_site({"x": x, "y": y, "z": z, "w": w})
    out = conditional.diagnostics(made, "x", "y", 0, "M")
    assert out["status"] == "tested"
    assert out["suppressor"] is not None, out
    assert out["suppressor"]["channel"] == "z", out
    assert out["suppressor"]["lag_minutes"] == 0
    assert out["suppressor"]["rise"] > 0.2, out
    assert abs(out["suppressor"]["partial_r"]) > abs(out["suppressor"]["r"])
    # With no third channel that raises |r|, the suppressor is None.
    plain = made_up_site({"x": x, "y": s + rng.normal(0.0, 0.3, n), "m": s})
    assert conditional.diagnostics(plain, "x", "y", 0, "M")["suppressor"] is None


@pytest.fixture(scope="module")
def period_site() -> tuple[prep.Site, dict]:
    """The synthetic site (seed 0) with the 70-day period and its two 35-day halves, and its truth."""
    frame, channels, truth = synthetic.synthetic_site(seed=0)
    return prep.build_site(frame=frame, channels=channels, periods=DIAGNOSTIC_PERIODS), truth


DIAGNOSTIC_PERIODS = {
    "A": ("2026-04-01T00:00:00Z", "2026-06-10T00:00:00Z"),
    "H1": ("2026-04-01T00:00:00Z", "2026-05-06T00:00:00Z"),
    "H2": ("2026-05-06T00:00:00Z", "2026-06-10T00:00:00Z"),
}


@pytest.mark.parametrize("period", sorted(DIAGNOSTIC_PERIODS))
def test_mediator_of_light_humidity_is_temperature_or_vent(period_site, period):
    """ADR-092 §13 (amended 2026-12-16): the simulator plants light -> temperature -> humidity and
    light -> temperature -> vent -> humidity, so the single channel that removes the most |r| may
    be either temperature or vent."""
    site, truth = period_site
    stratum = prep.stratum_id(period, "all", "all")
    xc = association.xcorr(site, "humidity", "light", stratum, n_surrogates=N_SURR)
    assert xc.status == "tested", xc
    out = conditional.diagnostics(site, xc.a, xc.b, xc.lag_minutes, period)
    assert out["status"] == "tested" and out["stratum"] == stratum, out
    assert (out["driver"], out["response"]) == ("light", "humidity"), out  # light leads
    uncoupled = set(truth["uncoupled"])
    assert uncoupled and uncoupled <= set(out["per_channel"])  # the uncoupled channels were candidates
    med = out["mediator"]
    assert med is not None, out
    assert med["channel"] in {"temperature", "vent"}, med
    assert med["channel"] not in uncoupled, med
    assert med["share_removed"] > 0, med
    # The reported mediator is the candidate with the largest drop of |r| (spec (1)).
    assert out["per_channel"][med["channel"]]["change"] == min(v["change"] for v in out["per_channel"].values())
    shares = {z: -v["change"] / abs(v["r"]) for z, v in out["per_channel"].items()}
    print(f"\n{period}: mediator={med['channel']} share={med['share_removed']:.3f} "
          f"temperature_share={shares['temperature']:.3f} vent_share={shares['vent']:.3f} lag={out['lag_minutes']}")


def test_diagnostics_untestable():
    rng = np.random.default_rng(2)
    n = 10 * 96
    made = made_up_site({"x": rng.normal(size=n), "y": rng.normal(size=n), "flat": np.full(n, 1.0)})
    with pytest.raises(ValueError):
        conditional.diagnostics(made, "x", "x", 0, "M")
    assert conditional.diagnostics(made, "x", "flat", 0, "M")["reason"] == "constant"
    holed = made.coarse.copy()
    holed["y"] = np.nan
    assert conditional.diagnostics(dataclasses.replace(made, coarse=holed), "x", "y", 0, "M")["reason"] == \
        "too_few_samples"
    with pytest.raises(KeyError):
        conditional.diagnostics(made, "x", "y", 0, "Z")


# --------------------------------------------------------------------------- #
# Run and untestable cells
# --------------------------------------------------------------------------- #


def test_conditional_run_is_identical_with_one_and_two_jobs(site):
    pairs = [("heating_sp", "pipe"), ("daily_only", "noise_only")]
    strata = [PRIMARY, "A|all|night"]
    one = conditional.run(site, pairs=pairs, strata=strata, jobs=1, n_surrogates=5)
    two = conditional.run(site, pairs=pairs, strata=strata, jobs=2, n_surrogates=5)
    expected = [
        (m, x, y, s)
        for m in conditional.METHODS
        for a, b in [("heating_sp", "pipe"), ("daily_only", "noise_only")]
        for x, y in ((a, b), (b, a))
        for s in strata
    ]
    assert [(c.method, c.a, c.b, c.stratum) for c in one] == expected
    assert [c.as_json() for c in one] == [c.as_json() for c in two]
    assert all(c.status == "tested" and c.directed and c.q is None for c in one)
    assert {tuple(c.extra["shifts"]) for c in one} == {nulls.surrogate_shifts(70, n=5)}
    with pytest.raises(ValueError):
        conditional.run(site, methods=("xcorr",))


def test_a_constant_conditioning_channel_is_dropped_and_named():
    rng = np.random.default_rng(6)
    n = 30 * 96
    x = _ar1(rng, n, 0.8)
    y = x + rng.normal(0.0, 0.5, n)
    made = made_up_site({"x": x, "y": y, "flat": np.full(n, 3.0), "w": _ar1(rng, n, 0.8)},
                        roles={"flat": "setpoint", "w": "setpoint"})
    cell = conditional.partial_all(made, "x", "y", MADE_UP_STRATUM, n_surrogates=5)
    assert cell.status == "tested", cell
    assert cell.extra["dropped"] == ["flat"]
    assert cell.extra["conditioning_channels"] == 1
    res = conditional.controller_residual(made, "x", "y", MADE_UP_STRATUM, n_surrogates=5)
    assert res.extra["dropped"] == ["flat"] and res.extra["controller_keys"] == ["w"]


def test_untestable_cells_say_why(site):
    rng = np.random.default_rng(1)
    n = 40 * 96
    made = made_up_site({"x": rng.normal(size=n), "y": rng.normal(size=n), "flat": np.full(n, 2.0)})
    for fn in (conditional.partial_all, conditional.controller_residual):
        assert fn(made, "x", "y", "M|all|day", n_surrogates=3).reason == "no_light_channel"
        assert fn(made, "x", "flat", MADE_UP_STRATUM, n_surrogates=3).reason == "constant"
        with pytest.raises(KeyError):
            fn(made, "x", "y", "Z|all|all", n_surrogates=3)
        with pytest.raises(ValueError):
            fn(made, "x", "x", MADE_UP_STRATUM, n_surrogates=3)
    # Too few coarse rows: MIN_STRATUM_COARSE rows test, one fewer does not.
    first = 24  # x needs every conditional lag up to 360 min
    for keep, status in ((params.MIN_STRATUM_COARSE, "tested"), (params.MIN_STRATUM_COARSE - 1, "untestable")):
        short = made_up_site({"x": rng.normal(size=8 * 96), "y": rng.normal(size=8 * 96)})
        co = short.coarse.copy()
        co.iloc[first + keep:, co.columns.get_loc("y")] = np.nan
        cell = conditional.partial_all(dataclasses.replace(short, coarse=co), "x", "y", MADE_UP_STRATUM,
                                       n_surrogates=3)
        assert cell.status == status and cell.n == keep, cell
    empty_site = prep.build_site(frame=synthetic.synthetic_site(seed=0)[0], channels=synthetic.CHANNELS,
                                 periods={"A": PERIODS["A"], "B": ("2026-06-10T00:00:00Z", "2026-06-20T00:00:00Z")})
    for fn in (conditional.partial_all, conditional.controller_residual):
        cell = fn(empty_site, "heating_sp", "pipe", "B|winter|all", n_surrogates=3)
        assert cell.status == "untestable" and cell.reason == "no_data_in_period"


def test_residualize_checks_its_inputs():
    design = np.arange(12.0).reshape(6, 2)
    with pytest.raises(ValueError):
        conditional.residualize(design, np.ones((6, 1)), [("a", 0)], np.arange(6))
    with pytest.raises(ValueError):
        conditional.residualize(design, np.ones((5, 1)), [("a", 0), ("b", 0)], np.arange(6))
    rng = np.random.default_rng(0)
    A = rng.normal(size=(50, 2))
    t = A @ np.array([2.0, -1.0]) + 4.0
    res = conditional.residualize(A, t[:, None], [("a", 0), ("b", 30)], np.arange(50))
    np.testing.assert_allclose(res, 0.0, atol=1e-9)
    with pytest.raises(ValueError):
        conditional._steps(10)
