"""Tests of the association methods ``xcorr`` and ``mi`` (ADR-092 §4.1, SRD-2).

On the synthetic site of ``synthetic.py`` (seed 0, 70 days from 2026-04-01, cut into two
35-day periods) and on a made-up non-monotone pair; no tenant data. Small surrogate counts
keep the run short; the pre-registered 99 are for the real run.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pytest

from tests.research.relation_discovery import association, nulls, params, prep, synthetic
from tests.research.relation_discovery.prep import Channel

PERIODS = {"A": ("2026-04-01T00:00:00Z", "2026-05-06T00:00:00Z"), "B": ("2026-05-06T00:00:00Z", "2026-06-10T00:00:00Z")}
PRIMARY = ("A|all|all", "B|all|all")
N_SURR = 19


# ADR-092 §12 (amended 2026-12-16): temperature integrates light (thermal time constant of
# about 3 h), so the cross-correlation peak lies 20 to 60 min AFTER the planted delay.
PEAK_AFTER_DELAY_MINUTES = (20, 60)


@pytest.fixture(scope="module")
def synthetic_truth() -> dict:
    return synthetic.synthetic_site(seed=0)[2]


@pytest.fixture(scope="module")
def site() -> prep.Site:
    frame, channels, _ = synthetic.synthetic_site(seed=0)
    return prep.build_site(frame=frame, channels=channels, periods=PERIODS)


@pytest.fixture(scope="module")
def full_run(site) -> list[nulls.Cell]:
    """Every pair, every stratum, both methods, FDR applied once over the run (as the runner does)."""
    cells = association.run(site, jobs=2, n_surrogates=N_SURR)
    return nulls.apply_fdr(cells)


def _find(cells, method, a, b, stratum):
    hits = [c for c in cells if (c.method, c.a, c.b, c.stratum) == (method, a, b, stratum)]
    assert len(hits) == 1, (method, a, b, stratum, len(hits))
    return hits[0]


def test_full_run_covers_every_pair_and_stratum(site, full_run):
    keys = sorted(c.key for c in site.channels)
    n_pairs = len(keys) * (len(keys) - 1) // 2
    assert n_pairs == 36
    assert len(full_run) == 2 * n_pairs * 18
    tested = [c for c in full_run if c.status == "tested"]
    assert tested and all(c.q is not None and c.p_tail is not None for c in tested)
    assert all(not c.directed and c.a < c.b for c in full_run)
    # A|summer (May 1-5) is short, B|winter is empty.
    assert {c.reason for c in full_run if c.stratum.startswith("A|summer")} == {"too_few_samples"}
    assert {c.reason for c in full_run if c.stratum.startswith("B|winter")} == {"no_data_in_period"}


def test_xcorr_finds_the_planted_lag_and_sign(full_run, synthetic_truth):
    planted = [
        link for link in synthetic_truth["links"]
        if (link["driver"], link["response"]) == ("light", "temperature")
    ]
    assert len(planted) == 1, planted
    delay = planted[0]["lag_minutes"]
    assert planted[0]["sign"] == 1 and delay > 0, planted
    low, high = delay + PEAK_AFTER_DELAY_MINUTES[0], delay + PEAK_AFTER_DELAY_MINUTES[1]
    for stratum in PRIMARY:
        cell = _find(full_run, "xcorr", "light", "temperature", stratum)
        assert cell.status == "tested", cell
        assert cell.sign == 1, cell
        assert cell.lag_minutes > 0, cell  # light (the first key) leads
        assert cell.significant, cell
        assert low <= cell.lag_minutes <= high, (
            f"{stratum}: xcorr peak lag {cell.lag_minutes} min, planted delay {delay} min, "
            f"allowed {low}..{high} (T={cell.T:.3f})"
        )


def test_daily_cycle_alone_does_not_make_a_link(full_run):
    for stratum in PRIMARY:
        cell = _find(full_run, "xcorr", "daily_only", "light", stratum)
        assert cell.status == "tested" and cell.n >= params.MIN_STRATUM_SAMPLES, cell
        assert not cell.significant, cell
        # Both channels carry a strong daily cycle; on the anomalies it is gone, so the peak stays small.
        assert cell.T < 0.3, cell


def test_uncoupled_pair_is_not_significant(full_run):
    cells = [c for c in full_run if (c.a, c.b) == ("daily_only", "noise_only")]
    assert len(cells) == 2 * 18
    for method in association.METHODS:
        assert sum(c.status == "tested" and c.method == method for c in cells) >= 6
    significant = [c for c in cells if c.significant]
    assert significant == [], significant


def test_surrogate_maximum_includes_the_lag_search(site, monkeypatch):
    calls: list[tuple[bytes, np.ndarray]] = []
    original = association.lagged_r

    def recording(x, y, lags):
        r = original(x, y, lags)
        calls.append((np.asarray(x).tobytes(), np.asarray(lags).copy(), float(np.nanmax(np.abs(r)))))
        return r

    monkeypatch.setattr(association, "lagged_r", recording)
    cell = association.xcorr(site, "light", "temperature", "A|all|all", n_surrogates=7)
    assert cell.status == "tested" and cell.n_surrogates == 7
    assert len(calls) == 1 + 7
    grid = np.arange(-params.LAG_MAX_MINUTES, params.LAG_MAX_MINUTES + 1, params.FINE_LAG_STEP_MINUTES)
    assert grid.size == 145
    for _, lags, _ in calls:
        np.testing.assert_array_equal(np.asarray(lags) * params.FINE_LAG_STEP_MINUTES, grid)
    # The first call is the observed series, the others are seven distinct shifted drivers.
    assert len({x for x, _, _ in calls}) == 8
    assert cell.T == pytest.approx(calls[0][2])
    surrogate_max = [m for _, _, m in calls[1:]]
    assert cell.null_mean == pytest.approx(np.mean(surrogate_max))
    assert cell.null_sd == pytest.approx(np.std(surrogate_max, ddof=1))


def _made_up_site(days: int = 28, seed: int = 7) -> prep.Site:
    """x symmetric around 0; y_quad = x^2 + noise; y_lin = x + the same amount of noise; no daily cycle."""
    rng = np.random.default_rng(seed)
    n = days * 288
    idx = pd.date_range(pd.Timestamp("2026-03-02", tz="UTC"), periods=n, freq="5min", name="timestamp")
    x = np.empty(n)
    x[0] = 0.0
    eps = rng.normal(0.0, np.sqrt(1 - 0.9**2), n)
    for i in range(1, n):
        x[i] = 0.9 * x[i - 1] + eps[i]
    noise_q = rng.normal(0.0, 0.5, n)
    noise_l = rng.normal(0.0, 0.5, n)
    frame = pd.DataFrame(
        {
            "x": 2500.0 + 200.0 * x,
            "y_lin": 2500.0 + 200.0 * (x + noise_l),
            "y_quad": 1000.0 + 200.0 * (x * x + noise_q),
        },
        index=idx,
    )
    channels = tuple(Channel(k, "indoor_sensor", "co2", "ppm", "product", True) for k in ("x", "y_lin", "y_quad"))
    return prep.build_site(frame=frame, channels=channels,
                           periods={"A": ("2026-03-02T00:00:00Z", f"2026-03-{2 + days:02d}T00:00:00Z")})


def test_mi_detects_a_non_monotone_link():
    site = _made_up_site()
    cells = nulls.apply_fdr(association.run(site, strata=["A|all|all"], n_surrogates=N_SURR))
    mi_quad = _find(cells, "mi", "x", "y_quad", "A|all|all")
    assert mi_quad.status == "tested" and mi_quad.sign is None
    assert mi_quad.significant, mi_quad
    assert mi_quad.extra["mi_excess"] > 0, mi_quad
    assert abs(mi_quad.lag_minutes) <= 15, mi_quad  # the link is at lag 0
    xc_quad = _find(cells, "xcorr", "x", "y_quad", "A|all|all")
    xc_lin = _find(cells, "xcorr", "x", "y_lin", "A|all|all")
    assert xc_quad.status == xc_lin.status == "tested"
    assert xc_quad.T < xc_lin.T, (xc_quad.T, xc_lin.T)
    assert xc_lin.significant and xc_lin.lag_minutes == 0 and xc_lin.sign == 1
    # A linear link has little excess over its Gaussian MI; the quadratic one has much more.
    mi_lin = _find(cells, "mi", "x", "y_lin", "A|all|all")
    assert mi_quad.extra["mi_excess"] > mi_lin.extra["mi_excess"]
    # Untestable strata (no light channel here) say why.
    day = association.xcorr(site, "x", "y_quad", "A|all|day", n_surrogates=3)
    assert day.status == "untestable" and day.reason == "no_light_channel"


def _with(site: prep.Site, frame_name: str, key: str, values: np.ndarray) -> prep.Site:
    frame = getattr(site, frame_name).copy()
    frame[key] = values
    return dataclasses.replace(site, **{frame_name: frame})


def _keep_first(values: np.ndarray, sel: np.ndarray, keep: int) -> np.ndarray:
    """``values`` with NaN at every selected position after the first ``keep``."""
    out = values.copy()
    pos = np.flatnonzero(sel)
    out[pos[keep:]] = np.nan
    return out


def test_untestable_when_too_few_samples(site):
    stratum = "A|all|all"
    mask = site.masks[stratum]
    anom = site.anomalies
    both = mask & np.isfinite(anom["light"].to_numpy()) & np.isfinite(anom["temperature"].to_numpy())
    # Exactly MIN_STRATUM_SAMPLES target samples: tested; one fewer: untestable.
    at_min = _with(site, "anomalies", "temperature",
                   _keep_first(anom["temperature"].to_numpy(), both, params.MIN_STRATUM_SAMPLES))
    below = _with(site, "anomalies", "temperature",
                  _keep_first(anom["temperature"].to_numpy(), both, params.MIN_STRATUM_SAMPLES - 1))
    ok = association.xcorr(at_min, "light", "temperature", stratum, n_surrogates=3)
    assert ok.status == "tested" and ok.n == params.MIN_STRATUM_SAMPLES
    few = association.xcorr(below, "light", "temperature", stratum, n_surrogates=3)
    assert few.status == "untestable" and few.reason == "too_few_samples"
    assert few.n == params.MIN_STRATUM_SAMPLES - 1
    assert few.T is None and few.p_tail is None and few.q is None and not few.significant

    # mi: the same on the 15-minute series with MIN_STRATUM_COARSE.
    cmask = nulls.coarse_mask(site, mask)
    co = site.coarse
    cboth = cmask & np.isfinite(co["light"].to_numpy()) & np.isfinite(co["temperature"].to_numpy())
    c_at = _with(site, "coarse", "temperature", _keep_first(co["temperature"].to_numpy(), cboth, params.MIN_STRATUM_COARSE))
    c_below = _with(site, "coarse", "temperature",
                    _keep_first(co["temperature"].to_numpy(), cboth, params.MIN_STRATUM_COARSE - 1))
    assert association.mi(c_at, "light", "temperature", stratum, n_surrogates=3).status == "tested"
    mi_few = association.mi(c_below, "light", "temperature", stratum, n_surrogates=3)
    assert mi_few.status == "untestable" and mi_few.reason == "too_few_samples"
    assert mi_few.n == params.MIN_STRATUM_COARSE - 1

    # A short stratum of the real layout (May 1-5) and an empty one.
    for fn in (association.xcorr, association.mi):
        short = fn(site, "light", "temperature", "A|summer|all", n_surrogates=3)
        assert short.status == "untestable" and short.reason == "too_few_samples" and 0 < short.n
        empty = fn(site, "light", "temperature", "B|winter|all", n_surrogates=3)
        assert empty.status == "untestable" and empty.reason == "no_data_in_period"

    # A constant side.
    flat = _with(site, "anomalies", "temperature", np.where(np.isfinite(anom["temperature"]), 1.5, np.nan))
    const = association.xcorr(flat, "light", "temperature", stratum, n_surrogates=3)
    assert const.status == "untestable" and const.reason == "constant"
    cflat = _with(site, "coarse", "temperature", np.where(np.isfinite(co["temperature"]), 1.5, np.nan))
    assert association.mi(cflat, "light", "temperature", stratum, n_surrogates=3).reason == "constant"

    # The pair must be sorted.
    with pytest.raises(ValueError):
        association.xcorr(site, "temperature", "light", stratum, n_surrogates=3)


def test_association_run_is_identical_with_one_and_two_jobs(site):
    pairs = [("temperature", "light"), ("daily_only", "noise_only"), ("humidity", "vent")]
    strata = ["A|all|all", "B|all|day", "A|summer|all"]
    one = association.run(site, pairs=pairs, strata=strata, jobs=1, n_surrogates=5)
    two = association.run(site, pairs=pairs, strata=strata, jobs=2, n_surrogates=5)
    assert [c.as_json() for c in one] == [c.as_json() for c in two]
    # Fixed order: method, then pair (sorted inside), then stratum.
    order = [(c.method, c.a, c.b, c.stratum) for c in one]
    assert order == [
        (m, a, b, s)
        for m in association.METHODS
        for a, b in [("light", "temperature"), ("daily_only", "noise_only"), ("humidity", "vent")]
        for s in strata
    ]
    tested = [c for c in one if c.status == "tested"]
    assert len(tested) == 2 * 3 * 2 and all(c.q is None for c in one)  # FDR is not applied by run()
    # Every pair of a block gets the same surrogate shifts.
    by_block: dict[tuple[str, str], set] = {}
    for c in tested:
        by_block.setdefault((c.method, c.stratum), set()).add(tuple(c.extra["shifts"]))
    assert all(len(v) == 1 for v in by_block.values())
    assert by_block[("xcorr", "A|all|all")] == {nulls.surrogate_shifts(35, n=5)}
    with pytest.raises(ValueError):
        association.run(site, methods=("granger",))
