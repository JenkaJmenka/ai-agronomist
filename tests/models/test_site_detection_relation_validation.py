"""Validation of relation hypotheses on clean site data (ADR-064 §5, RG-2).

Every test runs on a site simulated in this file: 5-minute cadence, 13 UTC
weeks, opaque channel keys. No tenant data. The simulated channels:

- ``k01`` light: a diurnal shape times a cloud factor (AR(1), 5-minute steps);
- ``k02`` driven by the light 30 minutes earlier, plus noise;
- ``k03`` shares ONLY the daily cycle with the light: its day-to-day variation
  (a daily offset and its own AR noise) is independent of the light;
- ``k04`` follows ``k02`` with a negative slope 15 minutes later;
- ``k05`` a constant;
- ``k06`` an independent driver ``g`` (AR(1)) on a daily cycle;
- ``k07`` follows ``g`` (10 min) in 8 of 13 weeks, weakly reversed in the rest;
- ``k08`` follows ``g`` (10 min) in 5 of 13 weeks, weakly reversed in the rest;
- ``k09``/``k10`` follow ``h`` now a little and ``h`` one day earlier a lot
  (``k11`` is the driver ``h``): a same-hour link the day-shift null beats;
- ``k12`` follows ``g`` 90 minutes later;
- ``k13`` follows ``g`` 15 minutes later, inverted in the last 4 weeks.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Dict, Tuple

import numpy as np
import pandas as pd
import pytest
from scipy.signal import lfilter

from src.config import (
    RELATION_GRAPH_LAG_GRID_MINUTES,
    RELATION_GRAPH_MIN_ABS_CORRELATION,
    RELATION_GRAPH_MIN_WEEK_HOURS,
    RELATION_GRAPH_NULL_SHIFT_DAYS,
    RELATION_GRAPH_PROFILE_DAYS,
    RELATION_GRAPH_PROFILE_MIN_DAYS,
    RELATION_GRAPH_SIGN_CONSISTENCY,
    SITE_CONTEXT_DARK_QUANTILE,
)
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import Hypothesis
from src.models.site_detection.relation_validation import (
    EdgeResult,
    anomalies,
    condition_mask,
    dark_level_of,
    light_key_of,
    validate_graph,
    validate_hypothesis,
    weekly_correlations,
)

CADENCE = pd.Timedelta(minutes=5)
SPD = 288  # samples per day at 5 minutes
N_WEEKS = 13
START = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
SEED = 20261214

WEEKS: Dict[str, Tuple[pd.Timestamp, pd.Timestamp]] = {
    f"w{i:02d}": (START + pd.Timedelta(weeks=i), START + pd.Timedelta(weeks=i + 1)) for i in range(N_WEEKS)
}
CAL_WEEKS = {k: v for i, (k, v) in enumerate(WEEKS.items()) if i < 9}
TEST_WEEKS = {k: v for i, (k, v) in enumerate(WEEKS.items()) if i >= 9}

K07_PRESENT = {0, 2, 3, 5, 6, 8, 10, 11}  # 8 of 13 weeks
K08_PRESENT = {1, 4, 7, 9, 12}  # 5 of 13 weeks


def _ar1(rng: np.random.Generator, n: int, phi: float, sd: float) -> np.ndarray:
    e = rng.normal(0.0, sd * np.sqrt(1.0 - phi * phi), n)
    e[0] = rng.normal(0.0, sd)
    return lfilter([1.0], [1.0, -phi], e)


def _lagged(x: np.ndarray, steps: int) -> np.ndarray:
    """y[t] = x[t - steps]; the first samples repeat x[0]."""
    if steps == 0:
        return x.copy()
    return np.concatenate([np.full(steps, x[0]), x[:-steps]])


def build_site(n_weeks: int = N_WEEKS, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = n_weeks * 7 * SPD
    index = pd.date_range(START, periods=n, freq=CADENCE)
    hour = ((index - index.normalize()) / pd.Timedelta(hours=1)).to_numpy()
    week = np.arange(n) // (7 * SPD)
    sun = np.clip(np.sin(np.pi * (hour - 6.0) / 12.0), 0.0, None)
    cyc = np.cos(2.0 * np.pi * (hour - 14.0) / 24.0)

    cloud = np.clip(0.6 + _ar1(rng, n, 0.8, 0.2), 0.05, 1.0)
    light = 800.0 * sun * cloud
    air = 20.0 + 4.0 * cyc + 0.01 * _lagged(light, 6) + rng.normal(0.0, 0.3, n)
    day_offset = np.repeat(rng.normal(0.0, 1.5, n // SPD), SPD)
    shared = 15.0 + 8.0 * sun + day_offset + _ar1(rng, n, 0.9, 0.5)
    rh = 75.0 - 3.0 * cyc - 2.0 * (_lagged(air, 3) - 20.0) + rng.normal(0.0, 0.3, n)
    const = np.full(n, 5.0)

    g = _ar1(rng, n, 0.9, 1.0)
    c07 = np.where(np.isin(week, list(K07_PRESENT)), 1.0, -0.15)
    c08 = np.where(np.isin(week, list(K08_PRESENT)), 1.0, -0.1)
    g10 = _lagged(g, 2)
    k07 = 30.0 + 3.0 * cyc + c07 * g10 + rng.normal(0.0, 0.5, n)
    k08 = 30.0 + 3.0 * cyc + c08 * g10 + rng.normal(0.0, 0.5, n)
    k12 = 25.0 + 2.0 * cyc + _lagged(g, 18) + rng.normal(0.0, 0.3, n)
    s13 = np.where(week < 9, 1.0, -1.0)
    k13 = 25.0 + 2.0 * cyc + s13 * _lagged(g, 3) + rng.normal(0.0, 0.3, n)

    h_long = _ar1(rng, n + SPD, 0.9, 1.0)
    h_now, h_yesterday = h_long[SPD:], h_long[:-SPD]
    k09 = 40.0 + 5.0 * cyc + 1.0 * h_now + 2.0 * h_yesterday + rng.normal(0.0, 0.3, n)
    k10 = 40.0 + 5.0 * cyc + 0.3 * h_now + 2.0 * h_yesterday + rng.normal(0.0, 0.3, n)
    k11 = 10.0 + 3.0 * cyc + h_now

    return pd.DataFrame(
        {
            "k01": light,
            "k02": air,
            "k03": shared,
            "k04": rh,
            "k05": const,
            "k06": 50.0 + 10.0 * cyc + g,
            "k07": k07,
            "k08": k08,
            "k09": k09,
            "k10": k10,
            "k11": k11,
            "k12": k12,
            "k13": k13,
        },
        index=index,
    )


def hyp(
    driver: str,
    response: str,
    sign: str = "positive",
    lag: Tuple[int, int] = (0, 180),
    condition: str = "always",
    kind: str = "physical",
    source: str = "catalogue",
    relation_id: str = "sim",
) -> Hypothesis:
    return Hypothesis(
        driver=driver,
        response=response,
        relation_id=relation_id,
        sign=sign,
        lag_min_minutes=lag[0],
        lag_max_minutes=lag[1],
        condition=condition,
        kind=kind,
        source=source,
    )


@pytest.fixture(scope="module")
def site() -> pd.DataFrame:
    return build_site()


@pytest.fixture(scope="module")
def anom(site: pd.DataFrame) -> pd.DataFrame:
    return anomalies(site)


@pytest.fixture(scope="module")
def dark(site: pd.DataFrame) -> float:
    return dark_level_of(site, "k01")


def _day_mask(site: pd.DataFrame, dark: float) -> pd.Series:
    return condition_mask(site, "day", "k01", dark)


# -- constants -----------------------------------------------------------------


def test_constants_match_adr_064():
    assert RELATION_GRAPH_PROFILE_DAYS == 7
    assert RELATION_GRAPH_PROFILE_MIN_DAYS == 3
    assert RELATION_GRAPH_LAG_GRID_MINUTES == (0, 5, 10, 15, 30, 45, 60, 90, 120, 180)
    assert RELATION_GRAPH_MIN_WEEK_HOURS == 24.0
    assert RELATION_GRAPH_NULL_SHIFT_DAYS == (1, 2, 3, 4, 5, 6, 7)
    assert RELATION_GRAPH_MIN_ABS_CORRELATION == 0.3
    assert RELATION_GRAPH_SIGN_CONSISTENCY == 0.8


# -- anomalies -----------------------------------------------------------------


def _cycle_frame(days: int, noise: float, seed: int = 1) -> Tuple[pd.DataFrame, np.ndarray]:
    rng = np.random.default_rng(seed)
    index = pd.date_range(START, periods=days * SPD, freq=CADENCE)
    hour = ((index - index.normalize()) / pd.Timedelta(hours=1)).to_numpy()
    cycle = 10.0 * np.sin(2.0 * np.pi * hour / 24.0)
    values = 20.0 + cycle + rng.normal(0.0, noise, len(index)) if noise else 20.0 + cycle
    return pd.DataFrame({"q1": values}, index=index), cycle


def test_anomaly_removes_the_daily_cycle():
    pure, _ = _cycle_frame(14, 0.0)
    a = anomalies(pure)["q1"].to_numpy()
    defined = a[3 * SPD:]
    assert np.isfinite(defined).all()
    np.testing.assert_allclose(defined, 0.0, atol=1e-9)

    noisy, cycle = _cycle_frame(21, 0.5)
    raw = noisy["q1"].to_numpy()[7 * SPD:]
    an = anomalies(noisy)["q1"].to_numpy()[7 * SPD:]
    assert np.isfinite(an).all()
    assert raw.std() > 6.0  # the cycle dominates the raw series
    assert an.std() < 1.0  # the anomaly holds the noise only
    assert abs(np.corrcoef(an, cycle[7 * SPD:])[0, 1]) < 0.05


def test_anomaly_is_causal(site: pd.DataFrame):
    frame = site.iloc[: 21 * SPD][["k01", "k02", "k03"]]
    base = anomalies(frame)
    rng = np.random.default_rng(7)
    for day in (5, 10, 17):
        changed = frame.copy()
        later = changed.index >= START + pd.Timedelta(days=day)
        changed.loc[later] = changed.loc[later] + 100.0 + rng.normal(0.0, 50.0, (int(later.sum()), 3))
        moved = anomalies(changed)
        before = frame.index < START + pd.Timedelta(days=day)
        # No anomaly of an earlier day changes.
        pd.testing.assert_frame_equal(base.loc[before], moved.loc[before])
        # On day D itself only the sample's own value enters: the profile is unchanged.
        same_day = (frame.index >= START + pd.Timedelta(days=day)) & (
            frame.index < START + pd.Timedelta(days=day + 1)
        )
        profile_base = (frame - base).loc[same_day]
        profile_moved = (changed - moved).loc[same_day]
        pd.testing.assert_frame_equal(profile_base, profile_moved, atol=1e-9, rtol=0)


def test_anomaly_needs_three_days_of_history():
    frame, _ = _cycle_frame(12, 0.3)
    a = anomalies(frame)["q1"].to_numpy().reshape(12, SPD)
    assert np.isnan(a[:3]).all()  # 0, 1, 2 days of history
    assert np.isfinite(a[3]).all()  # 3 days

    gappy = frame.copy()
    gap = (gappy.index >= START + pd.Timedelta(days=2)) & (gappy.index < START + pd.Timedelta(days=6))
    gappy.loc[gap, "q1"] = np.nan
    g = anomalies(gappy)["q1"].to_numpy().reshape(12, SPD)
    assert np.isnan(g[6]).all()  # trailing days 0..5 hold only days 0 and 1
    assert np.isfinite(g[7]).all()  # trailing days 0..6 hold days 0, 1 and 6
    # The 7-day window: on day 9 the days 2..8 hold only 6, 7, 8 -> still 3 days.
    assert np.isfinite(g[9]).all()

    one_bin = frame.copy()
    bin_mask = (one_bin.index.hour == 12) & (one_bin.index.minute == 0) & (one_bin.index < START + pd.Timedelta(days=9))
    one_bin.loc[bin_mask & (one_bin.index >= START + pd.Timedelta(days=3)), "q1"] = np.nan
    b = anomalies(one_bin)["q1"]
    noon10 = START + pd.Timedelta(days=10, hours=12)
    noon11 = START + pd.Timedelta(days=11, hours=12)
    assert np.isnan(b.loc[noon10])  # bin 12:00: days 3..9 hold only day 9
    assert np.isfinite(b.loc[noon10 + CADENCE])  # the next bin is complete
    assert np.isnan(b.loc[noon11])  # days 4..10: days 9 and 10 only


# -- validation on the simulated site -----------------------------------------


def test_true_lagged_link_is_confirmed_at_its_lag(site, anom, dark):
    res = validate_hypothesis(anom, hyp("k01", "k02", lag=(0, 120), condition="day"), WEEKS, _day_mask(site, dark))
    assert res.status == "confirmed", res
    assert res.reason is None
    assert res.lag_star_minutes == 30
    assert res.r >= RELATION_GRAPH_MIN_ABS_CORRELATION
    assert res.weeks_counted == N_WEEKS
    assert res.r > res.null_max_abs
    assert res.sign_share == 1.0

    rh = validate_hypothesis(anom, hyp("k02", "k04", sign="negative", lag=(0, 30)), WEEKS, None)
    assert rh.status == "confirmed", rh
    assert rh.lag_star_minutes == 15
    assert rh.r < 0


def test_channels_sharing_only_the_daily_cycle_are_not_confirmed(site, anom, dark):
    mask = _day_mask(site, dark)
    # The raw levels do share the cycle: their raw weekly correlation is high.
    raw_weekly = weekly_correlations(site, "k01", "k03", 0, WEEKS, mask)
    raw_values = [v for v in raw_weekly.values() if v is not None]
    assert np.median(raw_values) > 0.5

    for condition, m in (("day", mask), ("always", None)):
        res = validate_hypothesis(anom, hyp("k01", "k03", sign="either", lag=(0, 180), condition=condition), WEEKS, m)
        assert res.status == "rejected", res
        assert res.reason in ("below_null", "weak"), res
        # The cycle is removed: nothing near the raw correlation is left.
        assert abs(res.r) < RELATION_GRAPH_MIN_ABS_CORRELATION, res


def test_wrong_sign_is_rejected_with_reason(anom):
    res = validate_hypothesis(anom, hyp("k02", "k04", sign="positive", lag=(0, 30)), WEEKS, None)
    assert res.status == "rejected"
    assert res.reason == "wrong_sign"
    assert res.r < 0


def test_either_sign_accepts_a_negative_link(anom):
    res = validate_hypothesis(anom, hyp("k02", "k04", sign="either", lag=(0, 30)), WEEKS, None)
    assert res.status == "confirmed", res
    assert res.r <= -RELATION_GRAPH_MIN_ABS_CORRELATION
    assert res.lag_star_minutes == 15


def test_link_present_in_few_weeks_is_unstable(anom):
    res = validate_hypothesis(anom, hyp("k06", "k07", lag=(0, 30)), WEEKS, None)
    assert res.status == "rejected", res
    assert res.reason == "unstable"
    assert res.lag_star_minutes == 10
    assert res.r >= RELATION_GRAPH_MIN_ABS_CORRELATION
    assert res.r > res.null_max_abs
    assert res.sign_share == pytest.approx(len(K07_PRESENT) / N_WEEKS)
    assert res.sign_share < RELATION_GRAPH_SIGN_CONSISTENCY


def test_constant_driver_is_untestable(anom):
    res = validate_hypothesis(anom, hyp("k05", "k02"), WEEKS, None)
    assert res.status == "untestable"
    assert res.reason == "too_few_weeks"
    assert res.weeks_counted == 0
    assert res.lag_star_minutes is None
    assert res.r is None
    assert all(v is None for v in weekly_correlations(anom, "k05", "k02", 0, WEEKS).values())


def test_lag_is_searched_only_inside_the_hypothesis_range(anom):
    full = validate_hypothesis(anom, hyp("k06", "k12", lag=(0, 180)), WEEKS, None)
    assert full.lag_star_minutes == 90
    for lo, hi in ((0, 30), (0, 60), (120, 180)):
        res = validate_hypothesis(anom, hyp("k06", "k12", lag=(lo, hi)), WEEKS, None)
        assert res.lag_star_minutes is not None
        assert lo <= res.lag_star_minutes <= hi, (lo, hi, res.lag_star_minutes)
    assert validate_hypothesis(anom, hyp("k06", "k12", lag=(45, 45)), WEEKS, None).lag_star_minutes == 45
    assert validate_hypothesis(anom, hyp("k06", "k12", lag=(60, 120)), WEEKS, None).lag_star_minutes == 90
    # A range holding no grid lag is untestable.
    empty = validate_hypothesis(anom, hyp("k06", "k12", lag=(16, 29)), WEEKS, None)
    assert empty.status == "untestable" and empty.lag_star_minutes is None


def _bindings(light_key: str = "k01") -> Tuple[ChannelBinding, ...]:
    return (
        # Keys sort before the light channel and name light, but measure no light.
        ChannelBinding("a_light", "indoor_sensor", "air_temperature", "C", "", "measured"),
        ChannelBinding("b_par", "exogenous_weather", "par", "W/m2", "meteo", "missing"),
        ChannelBinding(light_key, "exogenous_weather", "global_radiation", "W/m2", "meteo", "measured"),
        ChannelBinding("zz_par", "indoor_sensor", "par", "umol", "", "measured"),
        ChannelBinding("k02", "indoor_sensor", "air_temperature", "C", "", "measured"),
    )


def test_day_condition_uses_the_light_channel_found_by_quantity(site, anom):
    assert light_key_of(_bindings()) == "k01"
    assert light_key_of(_bindings("k00")) == "k00"
    assert light_key_of(tuple(reversed(_bindings()))) == "k01"
    assert light_key_of([b for b in _bindings() if b.quantity == "air_temperature"]) is None

    cal_frame = site.loc[site.index < CAL_WEEKS["w08"][1]]
    dark = dark_level_of(cal_frame, "k01")
    assert dark == pytest.approx(np.quantile(cal_frame["k01"].to_numpy(), SITE_CONTEXT_DARK_QUANTILE))

    day = condition_mask(site, "day", "k01", dark)
    night = condition_mask(site, "night", "k01", dark)
    np.testing.assert_array_equal(day.to_numpy(), site["k01"].to_numpy() > dark)
    np.testing.assert_array_equal(night.to_numpy(), site["k01"].to_numpy() <= dark)
    assert 0 < day.sum() < len(site)
    assert condition_mask(site, "always", "k01", dark).all()

    h_day = hyp("k01", "k02", lag=(0, 120), condition="day")
    h_night = hyp("k06", "k12", lag=(0, 180), condition="night")
    results = validate_graph(
        anom, [h_day, h_night], CAL_WEEKS, light_key_of(_bindings()), None, frame=site
    )
    assert [r.condition_unavailable for r in results] == [False, False]
    assert results[0] == validate_hypothesis(anom, h_day, CAL_WEEKS, day)
    assert results[1] == validate_hypothesis(anom, h_night, CAL_WEEKS, night)
    # The day mask is not the "always" mask: the result differs from it.
    assert results[0] != validate_hypothesis(anom, h_day, CAL_WEEKS, None)


def test_missing_light_channel_tests_as_always_and_flags_it(anom):
    h_day = hyp("k01", "k02", lag=(0, 120), condition="day")
    h_always = hyp("k02", "k04", sign="negative", lag=(0, 30))
    results = validate_graph(anom, [h_day, h_always], WEEKS, None, None)
    assert results[0].condition_unavailable is True
    assert results[1].condition_unavailable is False
    expected = validate_hypothesis(anom, h_day, WEEKS, None)
    for field in ("status", "reason", "lag_star_minutes", "r", "weeks_counted", "null_max_abs"):
        assert getattr(results[0], field) == getattr(expected, field)
    assert results[0].as_json()["condition_unavailable"] is True


def test_test_weeks_never_change_the_status(site, anom, dark):
    cases = [
        (hyp("k06", "k13", lag=(0, 30)), None),  # inverted in the test weeks
        (hyp("k01", "k02", lag=(0, 120), condition="day"), _day_mask(site, dark)),
        (hyp("k06", "k07", lag=(0, 30)), None),
        (hyp("k05", "k02"), None),
    ]
    for h, mask in cases:
        alone = validate_hypothesis(anom, h, CAL_WEEKS, mask)
        with_test = validate_hypothesis(anom, h, CAL_WEEKS, mask, test_weeks=TEST_WEEKS)
        assert alone.stability is None
        assert with_test.stability is not None
        assert with_test.status == alone.status
        assert with_test.reason == alone.reason
        assert with_test.lag_star_minutes == alone.lag_star_minutes
        assert with_test.r == alone.r
        assert replace_stability(with_test) == alone

    inverted = validate_hypothesis(anom, cases[0][0], CAL_WEEKS, None, test_weeks=TEST_WEEKS)
    assert inverted.status == "confirmed"
    assert inverted.lag_star_minutes == 15
    stab = inverted.stability
    assert stab["lag_star_minutes"] == 15
    assert stab["status"] == "rejected" and stab["reason"] == "wrong_sign"
    assert stab["r"] < 0
    assert stab["weeks_counted"] == len(TEST_WEEKS)

    stable = validate_hypothesis(anom, cases[1][0], CAL_WEEKS, cases[1][1], test_weeks=TEST_WEEKS)
    assert stable.stability["status"] == "confirmed"
    assert stable.stability["lag_star_minutes"] == stable.lag_star_minutes == 30


def replace_stability(result: EdgeResult) -> EdgeResult:
    return dataclasses.replace(result, stability=None)


def test_first_failing_reason_order(anom):
    # k09 links to h at the same hour, but more to h one day earlier.
    k09 = validate_hypothesis(anom, hyp("k11", "k09", lag=(0, 30)), WEEKS, None)
    assert k09.r > 0
    assert k09.null_max_abs > abs(k09.r)
    assert k09.status == "rejected" and k09.reason == "below_null"

    # wrong_sign is reported before below_null.
    k09_neg = validate_hypothesis(anom, hyp("k11", "k09", sign="negative", lag=(0, 30)), WEEKS, None)
    assert k09_neg.r > 0 and k09_neg.null_max_abs > abs(k09_neg.r)
    assert k09_neg.reason == "wrong_sign"

    # below_null is reported before weak.
    k10 = validate_hypothesis(anom, hyp("k11", "k10", lag=(0, 30)), WEEKS, None)
    assert 0 < k10.r < RELATION_GRAPH_MIN_ABS_CORRELATION
    assert k10.null_max_abs > abs(k10.r)
    assert k10.reason == "below_null"

    # weak is reported before unstable.
    k08 = validate_hypothesis(anom, hyp("k06", "k08", sign="either", lag=(0, 30)), WEEKS, None)
    assert abs(k08.r) < RELATION_GRAPH_MIN_ABS_CORRELATION
    assert abs(k08.r) > k08.null_max_abs
    assert k08.sign_share < RELATION_GRAPH_SIGN_CONSISTENCY
    assert k08.reason == "weak"

    # too_few_weeks makes even a true link untestable.
    few = {k: WEEKS[k] for k in ("w01", "w02", "w03")}
    short = validate_hypothesis(anom, hyp("k02", "k04", sign="positive", lag=(0, 30)), few, None)
    assert short.status == "untestable" and short.reason == "too_few_weeks"
    assert short.weeks_counted == 3


def test_result_json_holds_no_series_and_no_level(site, anom, dark):
    hyps = [
        hyp("k01", "k02", lag=(0, 120), condition="day"),
        hyp("k05", "k02"),
        hyp("k06", "k13", lag=(0, 30)),
    ]
    results = validate_graph(anom, hyps, CAL_WEEKS, "k01", dark, test_weeks=TEST_WEEKS, frame=site)
    expected_keys = {
        "driver", "response", "relation_id", "sign", "lag_min_minutes", "lag_max_minutes", "condition",
        "kind", "source", "status", "reason", "lag_star_minutes", "r", "weeks_counted", "sign_share",
        "null_max_abs", "margin_over_null", "condition_unavailable", "stability",
    }
    stability_keys = {
        "status", "reason", "lag_star_minutes", "r", "weeks_counted", "sign_share", "null_max_abs",
        "margin_over_null",
    }
    for res in results:
        data = res.as_json()
        json.dumps(data)
        assert set(data) == expected_keys
        assert set(data["stability"]) == stability_keys
        for block in (data, data["stability"]):
            for key, value in block.items():
                if key == "stability":
                    continue
                assert value is None or isinstance(value, (str, int, float, bool)), (key, value)
                if isinstance(value, float) and key not in ("r", "sign_share", "null_max_abs", "margin_over_null"):
                    raise AssertionError(f"unexpected float field {key}")
                if isinstance(value, float):
                    assert -1.0 <= value <= 1.0  # a correlation, a share or a margin, never a level


def test_validate_graph_keeps_hypothesis_order(site, anom, dark):
    hyps = [hyp("k06", "k12"), hyp("k05", "k02"), hyp("k01", "k02", condition="day", lag=(0, 120))]
    results = validate_graph(anom, hyps, WEEKS, "k01", dark, frame=site)
    assert [(r.driver, r.response) for r in results] == [(h.driver, h.response) for h in hyps]
    assert [r.status for r in results] == ["confirmed", "untestable", "confirmed"]


def test_weekly_correlation_needs_a_day_of_samples(anom):
    # A week counts with 24 h of samples that meet the mask; ten hours do not.
    week = {"w05": WEEKS["w05"]}
    start = WEEKS["w05"][0]
    ten_hours = pd.Series(
        (anom.index >= start) & (anom.index < start + pd.Timedelta(hours=10)), index=anom.index
    )
    assert weekly_correlations(anom, "k06", "k12", 90, week, ten_hours)["w05"] is None
    day_plus = pd.Series(
        (anom.index >= start) & (anom.index < start + pd.Timedelta(hours=24)), index=anom.index
    )
    assert weekly_correlations(anom, "k06", "k12", 90, week, day_plus)["w05"] is not None

