"""Tests of the null and the error rate (ADR-092 §4.5, §5.6, SRD-2).

On the synthetic site of ``synthetic.py`` and on hand-made numbers; no tenant data.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from tests.research.relation_discovery import nulls, params, prep, synthetic
from tests.research.relation_discovery.nulls import Cell

# Two 30-day periods: every null-site shift (10, 17, 24, ... days) is a real move modulo 30.
PERIODS_30 = {"A": ("2026-04-01T00:00:00Z", "2026-05-01T00:00:00Z"), "B": ("2026-05-01T00:00:00Z", "2026-05-31T00:00:00Z")}


def _cell(method: str, period: str, p: float, a: str = "a", b: str = "zz", stratum: str | None = None) -> Cell:
    return Cell(method=method, a=a, b=b, directed=False, period=period, stratum=stratum or f"{period}|all|all",
                status="tested", T=1.0, p_tail=p, p_emp=0.5, n=3000, n_surrogates=19)


@pytest.fixture(scope="module")
def site30() -> prep.Site:
    frame, channels, _ = synthetic.synthetic_site()
    return prep.build_site(frame=frame, channels=channels, periods=PERIODS_30)


# --------------------------------------------------------------------------- #
# Surrogates
# --------------------------------------------------------------------------- #


def test_surrogate_shifts_are_whole_days_distinct_and_deterministic():
    shifts = nulls.surrogate_shifts(182)
    assert len(shifts) == params.N_SURROGATES == 99
    assert all(isinstance(d, int) for d in shifts)
    assert len(set(shifts)) == len(shifts)
    assert all(1 <= abs(d) <= 91 for d in shifts)
    assert any(d < 0 for d in shifts) and any(d > 0 for d in shifts)
    # Deterministic: the default seed is SURROGATE_SEED; a call has no pair argument, so every pair of a block
    # gets these same shifts.
    assert nulls.surrogate_shifts(182) == shifts
    assert nulls.surrogate_shifts(182, seed=params.SURROGATE_SEED) == shifts
    assert nulls.surrogate_shifts(182, seed=params.SURROGATE_SEED + 1) != shifts
    # A smaller n is a draw of n distinct shifts.
    small = nulls.surrogate_shifts(182, n=19)
    assert len(small) == 19 and len(set(small)) == 19 and all(1 <= abs(d) <= 91 for d in small)
    # Fewer candidates than n: all of them.
    assert nulls.surrogate_shifts(35) == tuple(list(range(-17, 0)) + list(range(1, 18)))
    assert nulls.surrogate_shifts(5) == (-2, -1, 1, 2)
    assert nulls.surrogate_shifts(3) == (-1, 1)
    assert nulls.surrogate_shifts(1) == ()
    assert nulls.surrogate_shifts(0) == ()
    # Exactly n candidates: all of them, n = 2 * (block_days // 2).
    assert sorted(nulls.surrogate_shifts(199, n=198)) == [d for d in range(-99, 100) if d != 0]


def test_shift_stays_inside_its_block():
    values = np.arange(12, dtype=float)
    positions = np.array([2, 3, 4, 5, 6, 7])  # three days of two samples
    out = nulls.shift_in_block(values, positions, 1, 2)
    np.testing.assert_array_equal(out, [0, 1, 6, 7, 2, 3, 4, 5, 8, 9, 10, 11])
    back = nulls.shift_in_block(values, positions, -1, 2)
    np.testing.assert_array_equal(back, [0, 1, 4, 5, 6, 7, 2, 3, 8, 9, 10, 11])
    # A whole cycle is the identity; the input is not modified.
    np.testing.assert_array_equal(nulls.shift_in_block(values, positions, 3, 2), values)
    np.testing.assert_array_equal(values, np.arange(12, dtype=float))
    # Non-contiguous block (a season split by another): the shift follows the block's positions in time order.
    gap_pos = np.array([0, 1, 6, 7, 10, 11])
    gap = nulls.shift_in_block(values, gap_pos, 1, 2)
    np.testing.assert_array_equal(gap, [10, 11, 2, 3, 4, 5, 0, 1, 8, 9, 6, 7])
    # Time of day is kept: every value stays in its own slot of the day.
    rng = np.random.default_rng(5)
    per_day = 4
    pos = np.arange(8, 8 + 10 * per_day)
    v = rng.normal(size=60)
    shifted = nulls.shift_in_block(v, pos, 3, per_day)
    for k, p in enumerate(pos):
        src = pos[(k - 3 * per_day) % pos.size]
        assert shifted[p] == v[src] and (p - src) % per_day == 0
    outside = np.setdiff1d(np.arange(60), pos)
    np.testing.assert_array_equal(shifted[outside], v[outside])
    # NaN moves with its sample.
    with_nan = values.copy()
    with_nan[2] = np.nan
    moved = nulls.shift_in_block(with_nan, positions, 1, 2)
    assert np.isnan(moved[4]) and np.isfinite(moved[2])


# --------------------------------------------------------------------------- #
# p-values
# --------------------------------------------------------------------------- #


def test_p_values_empirical_and_tail():
    null = [1.0, 2.0, 3.0, 4.0]
    pv = nulls.p_values(3.0, null)
    # #{null >= 3} = 2 -> (1 + 2) / (1 + 4).
    assert pv.p_emp == pytest.approx(0.6)
    assert pv.null_mean == pytest.approx(2.5)
    # sd with ddof 1: sqrt((2.25 + 0.25 + 0.25 + 2.25) / 3) = sqrt(5 / 3).
    assert pv.null_sd == pytest.approx(math.sqrt(5.0 / 3.0))
    z = 0.5 / math.sqrt(5.0 / 3.0)
    assert pv.p_tail == pytest.approx(0.5 * math.erfc(z / math.sqrt(2.0)), rel=1e-12)
    assert pv.p_tail == pytest.approx(0.34926, abs=1e-5)
    assert pv.n == 4
    # T above every surrogate: the empirical floor 1 / (1 + N).
    high = nulls.p_values(5.0, null)
    assert high.p_emp == pytest.approx(0.2)
    assert high.p_tail == pytest.approx(0.5 * math.erfc((2.5 / math.sqrt(5.0 / 3.0)) / math.sqrt(2.0)))
    # T below every surrogate.
    low = nulls.p_values(0.0, null)
    assert low.p_emp == pytest.approx(1.0) and low.p_tail > 0.97
    # A tie counts as >= T.
    assert nulls.p_values(4.0, null).p_emp == pytest.approx(0.4)
    # sd 0: p_tail 0.0 when T > mean, else 1.0.
    flat = [2.0, 2.0, 2.0]
    above = nulls.p_values(2.5, flat)
    assert above.null_sd == 0.0 and above.p_tail == 0.0 and above.p_emp == pytest.approx(0.25)
    equal = nulls.p_values(2.0, flat)
    assert equal.p_tail == 1.0 and equal.p_emp == pytest.approx(1.0)
    assert nulls.p_values(1.0, flat).p_tail == 1.0
    # Non-finite surrogates are dropped; an empty null is an error.
    assert nulls.p_values(3.0, [1.0, 2.0, float("nan"), 3.0, 4.0]).n == 4
    with pytest.raises(ValueError):
        nulls.p_values(1.0, [])


# --------------------------------------------------------------------------- #
# FDR
# --------------------------------------------------------------------------- #


def test_bh_matches_a_hand_computed_example():
    p = [0.01, 0.04, 0.035, 0.20, 0.005]
    # Sorted: 0.005 0.01 0.035 0.04 0.20; p * 5 / rank: 0.025 0.025 0.0583 0.05 0.20; running min from the top:
    # 0.025 0.025 0.05 0.05 0.20. 0.035 passes only through the step-up (its own ratio is 0.0583).
    expected = [0.025, 0.04 * 5 / 4, 0.04 * 5 / 4, 0.20, 0.025]
    np.testing.assert_allclose(nulls.bh_qvalues(p), expected, rtol=1e-12)

    cells = [_cell("xcorr", "A", pi, a=f"a{i}", b=f"b{i}") for i, pi in enumerate(p)]
    untestable = Cell(method="xcorr", a="u", b="v", directed=False, period="A", stratum="A|all|day",
                      status="untestable", reason="too_few_samples", n=10)
    out = nulls.apply_fdr(cells[:2] + [untestable] + cells[2:])
    assert [c.a for c in out] == ["a0", "a1", "u", "a2", "a3", "a4"]  # order kept
    q = [c.q for c in out if c.status == "tested"]
    np.testing.assert_allclose(q, expected, rtol=1e-12)  # m = 5: the untestable cell is not a test
    assert [c.significant for c in out] == [True, True, False, True, False, True]
    assert out[2].q is None and out[2].significant is False
    # Capped at 1.
    assert nulls.bh_qvalues([0.9, 0.95])[1] == pytest.approx(0.95)
    assert max(nulls.bh_qvalues([0.6, 0.8, 0.99])) <= 1.0


def test_fdr_is_per_method_and_period():
    low = [0.001, 0.01, 0.02, 0.03]
    high = [0.2, 0.4, 0.6, 0.8]
    cells = (
        [_cell("xcorr", "A", p, a=f"x{i}") for i, p in enumerate(low)]
        + [_cell("mi", "A", p, a=f"m{i}") for i, p in enumerate(high)]
        + [_cell("xcorr", "B", p, a=f"y{i}") for i, p in enumerate(high)]
    )
    out = nulls.apply_fdr(cells)
    by_group: dict[tuple[str, str], list[Cell]] = {}
    for c in out:
        by_group.setdefault((c.method, c.period), []).append(c)
    # Each group's q-values are a separate BH run over that group only.
    np.testing.assert_allclose([c.q for c in by_group[("xcorr", "A")]], nulls.bh_qvalues(low), rtol=1e-12)
    np.testing.assert_allclose([c.q for c in by_group[("mi", "A")]], nulls.bh_qvalues(high), rtol=1e-12)
    np.testing.assert_allclose([c.q for c in by_group[("xcorr", "B")]], nulls.bh_qvalues(high), rtol=1e-12)
    # By hand, m = 4: 0.004 0.02 0.0267 0.03 -> all four significant.
    np.testing.assert_allclose([c.q for c in by_group[("xcorr", "A")]], [0.004, 0.02, 0.08 / 3, 0.03], rtol=1e-12)
    assert all(c.significant for c in by_group[("xcorr", "A")])
    assert not any(c.significant for c in by_group[("mi", "A")] + by_group[("xcorr", "B")])
    # Pooled over both methods of period A (m = 8) the last two would fail: 0.0533 and 0.06.
    pooled = nulls.bh_qvalues(low + high)[:4]
    np.testing.assert_allclose(pooled, [0.008, 0.04, 0.16 / 3, 0.06], rtol=1e-12)
    assert sum(q <= params.FDR_Q for q in pooled) == 2


# --------------------------------------------------------------------------- #
# The null site
# --------------------------------------------------------------------------- #


def _expected_shift(series: np.ndarray, pos: np.ndarray, days: int, per_day: int) -> np.ndarray:
    """By index arithmetic, not by ``shift_in_block``: out[pos[k]] = series[pos[(k - days * per_day) mod L]]."""
    out = series.copy()
    L = pos.size
    for k in range(L):
        out[pos[k]] = series[pos[(k - days * per_day) % L]]
    return out


def test_null_site_shifts_each_channel_by_its_own_days_and_keeps_masks(site30):
    site = site30
    levels_before = site.levels.copy()
    ns = nulls.null_site(site)
    keys = sorted(site.levels.columns)
    assert len(keys) == 9
    frames = (("levels", 288), ("anomalies", 288), ("coarse", 96))
    for name, per_day in frames:
        real = getattr(site, name)
        null = getattr(ns, name)
        assert list(null.columns) == list(real.columns) and null.index.equals(real.index)
        in_any = np.zeros(len(real), dtype=bool)
        for start, end in site.periods.values():
            pos = np.flatnonzero((real.index >= start) & (real.index < end))
            assert pos.size == 30 * per_day
            in_any[pos] = True
            for i, key in enumerate(keys):
                days = params.null_site_shift_days(i)
                assert days == 7 * (i + 1) + 3
                want = _expected_shift(real[key].to_numpy(), pos, days, per_day)
                np.testing.assert_array_equal(null[key].to_numpy()[pos], want[pos], err_msg=f"{name} {key}")
                # Not the identity: the shift is a real move inside a 30-day period.
                moved = null[key].to_numpy()[pos]
                orig = real[key].to_numpy()[pos]
                both = np.isfinite(moved) & np.isfinite(orig)
                assert both.sum() > 0 and np.any(moved[both] != orig[both]), f"{name} {key} unshifted"
        # Outside every period (the tail after 2026-05-31): unchanged.
        assert (~in_any).sum() > 0
        np.testing.assert_array_equal(null.to_numpy()[~in_any], real.to_numpy()[~in_any])
    # Masks, blocks, channels, light key and dark level are the real site's.
    assert ns.masks.keys() == site.masks.keys()
    for sid in site.masks:
        np.testing.assert_array_equal(ns.masks[sid], site.masks[sid])
    assert ns.blocks.keys() == site.blocks.keys()
    for k in site.blocks:
        np.testing.assert_array_equal(ns.blocks[k].positions, site.blocks[k].positions)
    assert ns.channels == site.channels
    assert ns.light_key == site.light_key == "light"
    assert ns.dark_level == site.dark_level and ns.dark_level is not None
    assert ns.periods == site.periods and ns.untestable == site.untestable
    assert ns.summary["null_site"] is True
    assert "null_site" not in site.summary
    # The real site is untouched.
    assert levels_before.equals(site.levels)
    # And the planted coupling is gone: light against temperature 50 minutes later.
    za = site.anomalies["light"].to_numpy()
    zb = site.anomalies["temperature"].to_numpy()
    nza = ns.anomalies["light"].to_numpy()
    nzb = ns.anomalies["temperature"].to_numpy()

    def r_at(x, y, lag):
        ok = np.isfinite(x[:-lag]) & np.isfinite(y[lag:])
        return float(np.corrcoef(x[:-lag][ok], y[lag:][ok])[0, 1])

    assert r_at(za, zb, 10) > 0.4
    assert abs(r_at(nza, nzb, 10)) < 0.15


# --------------------------------------------------------------------------- #
# run_cells
# --------------------------------------------------------------------------- #


class _PoolRecorder:
    created: list[int] = []

    def __init__(self, inner):
        self.inner = inner

    def __call__(self, max_workers=None, **kw):
        type(self).created.append(max_workers)
        return self.inner(max_workers=max_workers, **kw)


def test_run_cells_is_identical_with_one_and_two_jobs(monkeypatch):
    items = [7, 3, 11, 0, 5, 2, 9, 4, 13, 1, 8, 6, 12, 10] * 3
    expected = [math.factorial(i) for i in items]
    _PoolRecorder.created = []
    monkeypatch.setattr(nulls, "ProcessPoolExecutor", _PoolRecorder(nulls.ProcessPoolExecutor))
    one = nulls.run_cells(math.factorial, 1, items)
    assert _PoolRecorder.created == []  # one job: no pool
    two = nulls.run_cells(math.factorial, 2, items)
    assert _PoolRecorder.created == [2]  # two jobs: a pool of two processes
    assert one == two == expected
    assert nulls.run_cells(math.factorial, 2, []) == []


# --------------------------------------------------------------------------- #
# Cell
# --------------------------------------------------------------------------- #


def test_cell_round_trips_and_loader_rejects_unknown_keys():
    cell = Cell(method="xcorr", a="light", b="temperature", directed=False, period="A", stratum="A|all|all",
                status="tested", T=0.56, sign=1, lag_minutes=50, n=9216, n_surrogates=19, null_mean=0.12,
                null_sd=0.03, p_emp=0.05, p_tail=1e-18, q=1e-16, significant=True,
                extra={"r": 0.56, "shifts": [-3, 2], "nested": {"k": None}})
    data = cell.as_json()
    assert set(data) == {f for f in Cell.__dataclass_fields__}
    text = json.dumps(data, allow_nan=False)
    back = Cell.from_json(json.loads(text))
    assert back == cell
    # Untestable, directed, NaN figures become null.
    other = Cell(method="granger", a="pipe", b="temperature", directed=True, period="B", stratum="B|winter|day",
                 status="untestable", reason="no_data_in_period", extra={"x": float("nan"), "y": np.float64(2.0)})
    data2 = other.as_json()
    assert data2["extra"] == {"x": None, "y": 2.0}
    json.dumps(data2, allow_nan=False)
    assert Cell.from_json(json.loads(json.dumps(data2))).reason == "no_data_in_period"
    # Strict loader: an unknown key, a missing key.
    with pytest.raises(ValueError, match="unknown"):
        Cell.from_json({**data, "colour": "red"})
    missing = dict(data)
    missing.pop("p_tail")
    with pytest.raises(ValueError, match="missing"):
        Cell.from_json(missing)
    # Invalid values.
    with pytest.raises(ValueError):
        Cell.from_json({**data, "status": "maybe"})
    with pytest.raises(ValueError):
        Cell.from_json({**data, "status": "untestable", "reason": "two words"})
    with pytest.raises(ValueError):
        Cell.from_json({**data, "a": "temperature", "b": "light"})  # undirected needs a < b
    with pytest.raises(ValueError):
        Cell.from_json({**data, "sign": 0})
