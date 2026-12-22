"""Tests of the fixed values, the data preparation and the simulated site (ADR-092 §2, §3, §8; SRD-1).

No tenant data: the only file read is ``tests/fixtures/native_july_clearsky.csv`` and copies of
it written to ``tmp_path``.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm, spearmanr

import src.config
from src.config import LIGHT_LUX_TO_W_PER_M2
from src.vendors.csv_adapter import _detect_csv_properties, pandas_csv_reader_kwargs, parse_raw_rows
from tests.research.injection.corpus import read_raw_csv, write_raw_csv
from tests.research.relation_discovery import params, prep, synthetic
from tests.research.relation_discovery.prep import Blocked, Channel
from tests.research.relation_graph import inventory

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "fixtures" / "native_july_clearsky.csv"
PACKAGE = Path(__file__).resolve().parent

FORBIDDEN_SUMMARY_KEYS = {"level", "value", "values", "series", "min", "max", "mean", "median"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _ch(key: str, role: str, quantity: str | None, unit: str | None = None, origin: str = "product") -> Channel:
    return Channel(key, role, quantity, unit, origin, role != prep.NOT_IN_INVENTORY)


def _grid(n: int, start: str = "2026-03-02") -> pd.DatetimeIndex:
    return pd.date_range(pd.Timestamp(start, tz="UTC"), periods=n, freq="5min", name="timestamp")


def _walk(rng: np.random.Generator, n: int, level: float, sd: float) -> np.ndarray:
    return level + np.cumsum(rng.normal(0.0, sd, n))


def _keys(node) -> set[str]:
    if isinstance(node, dict):
        out = {str(k) for k in node}
        for v in node.values():
            out |= _keys(v)
        return out
    if isinstance(node, (list, tuple)):
        out = set()
        for v in node:
            out |= _keys(v)
        return out
    return set()


def _periods_short() -> dict[str, tuple[str, str]]:
    return {"A": ("2026-04-20T00:00:00Z", "2026-05-02T00:00:00Z"), "B": ("2026-05-02T00:00:00Z", "2026-05-12T00:00:00Z")}


@pytest.fixture(scope="module")
def fixture_site() -> prep.Site:
    return prep.build_site(FIXTURE)


@pytest.fixture(scope="module")
def synth() -> tuple[pd.DataFrame, tuple[Channel, ...], dict]:
    return synthetic.synthetic_site()


@pytest.fixture(scope="module")
def synth_site(synth) -> prep.Site:
    frame, channels, _ = synth
    return prep.build_site(frame=frame, channels=channels)


@pytest.fixture(scope="module")
def short_site() -> prep.Site:
    """April 20 to May 15: winter (April) and summer (May); light NaN at a few samples; a tail outside the periods."""
    frame, channels, _ = synthetic.synthetic_site(start="2026-04-20", days=25, seed=3)
    frame = frame.copy()
    frame.iloc[[100, 2000, 5000], frame.columns.get_loc("light")] = np.nan
    return prep.build_site(frame=frame, channels=channels, periods=_periods_short())


# --------------------------------------------------------------------------- #
# params
# --------------------------------------------------------------------------- #


def test_params_values_are_the_adr_values():
    inf = math.inf
    expected = {
        "EXPECTED_INTERVAL_MINUTES": 5,
        "PERIODS": {
            "A": ("2026-01-01T00:00:00Z", "2026-07-02T00:00:00Z"),
            "B": ("2026-07-02T00:00:00Z", "2026-11-12T00:00:00Z"),
        },
        "SEASONS": ("all", "winter", "summer"),
        "LIGHT_CONDITIONS": ("all", "day", "night"),
        "PLAUSIBLE_RANGES": {
            "air_temperature": (-40.0, 80.0),
            "canopy_temperature": (-40.0, 80.0),
            "relative_humidity": (0.0, 100.0),
            "global_radiation": (0.0, 2000.0),
            "co2": (0.0, 5000.0),
            "pipe_temperature": (-10.0, 130.0),
            "heating_temperature_setpoint": (-10.0, 130.0),
            "ventilation_temperature_setpoint": (-10.0, 60.0),
            "vent_position": (0.0, 100.0),
            "screen_position": (0.0, 100.0),
            "humidity_deficit": (0.0, 60.0),
            "vapour_pressure_deficit": (0.0, 10.0),
            "wind_speed": (0.0, 60.0),
            "par": (0.0, 3000.0),
            "rain": (0.0, inf),
        },
        "UNIT_SUSPECT_SHARE": 0.01,
        "SPIKE_QUANTITIES": (
            "air_temperature", "canopy_temperature", "relative_humidity", "humidity_deficit", "pipe_temperature",
        ),
        "SPIKE_FACTOR": 8.0,
        "FILL_RUN_MIN_SAMPLES": 12,
        "FILL_SHARE": 0.5,
        "MIN_STRATUM_SAMPLES": 2016,
        "MIN_STRATUM_COARSE": 672,
        "COARSE_MINUTES": 15,
        "COARSE_MIN_FINITE": 2,
        "LAG_MAX_MINUTES": 360,
        "FINE_LAG_STEP_MINUTES": 5,
        "MI_BINS": 8,
        "TE_BINS": 4,
        "GRANGER_ORDERS": (1, 2, 4, 8, 12, 24),
        "CONTROLLER_ROLES": ("setpoint", "actuator_state", "heating_circuit"),
        "CONDITIONING_LAGS_MINUTES": (0, 30, 60, 120),
        "CONDITIONAL_LAGS_MINUTES": (0, 15, 30, 60, 90, 120, 180, 240, 300, 360),
        "EVENT_QUANTILE": 0.95,
        "EVENT_STEP_MINUTES": 15,
        "EVENT_MIN_GAP_MINUTES": 120,
        "EVENT_PRE_MINUTES": 60,
        "EVENT_MATCH_MINUTES": 30,
        "EVENT_MIN_COUNT": 10,
        "N_SURROGATES": 99,
        "SURROGATE_SEED": 20261216,
        "FDR_Q": 0.05,
        "REPLICATION_P": 0.05,
        "REPLICATION_LAG_TOL_MINUTES": 60,
        "SUGGESTIVE_P": 0.01,
        "LEAD_MIN_MINUTES": 15,
        "PREFLIGHT_MAX_HOURS": 12,
    }
    for name, value in expected.items():
        got = getattr(params, name)
        assert got == value, f"params.{name} = {got!r}, ADR-092 says {value!r}"
        assert type(got) is type(value), f"params.{name} has type {type(got).__name__}"
    # The first four ranges are the product's OOB limits (ADR-092 §3.1 item 5).
    oob = src.config.OOB_LIMITS
    assert params.PLAUSIBLE_RANGES["air_temperature"] == oob["temperature"]
    assert params.PLAUSIBLE_RANGES["relative_humidity"] == oob["humidity"]
    assert params.PLAUSIBLE_RANGES["co2"] == oob["co2"]
    assert params.PLAUSIBLE_RANGES["global_radiation"] == oob["light"]
    # Null-site shift rule (ADR-092 §5.6).
    assert [params.null_site_shift_days(i) for i in range(4)] == [10, 17, 24, 31]
    # The run's meta: every constant, strict JSON.
    meta = params.as_json()
    assert set(expected) | {"SEASON_MAP", "NULL_SITE_SHIFT_RULE"} == set(meta)
    text = json.dumps(meta, allow_nan=False)
    back = json.loads(text)
    assert back["PLAUSIBLE_RANGES"]["rain"] == [0.0, None]
    assert back["GRANGER_ORDERS"] == [1, 2, 4, 8, 12, 24]
    assert back["SEASON_MAP"] == dict(src.config.DEFAULT_SEASON_MAP)
    assert back["NULL_SITE_SHIFT_RULE"] == "7 * (i + 1) + 3"


def test_season_map_is_the_product_object():
    assert params.SEASON_MAP is src.config.DEFAULT_SEASON_MAP


def test_package_imports_no_llm_or_http_client():
    pattern = re.compile(r"^\s*(import|from)\s+(src[.]api[.]services[.]llm|anthropic|openai|httpx|requests)\b", re.M)
    files = sorted(PACKAGE.glob("*.py"))
    assert len(files) >= 5
    hits = [f.name for f in files if pattern.search(f.read_text(encoding="utf-8"))]
    assert hits == []


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def test_parse_uses_production_keys_and_adds_rain_as_raw_only(fixture_site):
    props = _detect_csv_properties(str(FIXTURE))
    whole = pd.read_csv(FIXTURE, **pandas_csv_reader_kwargs(props))
    parsed, col_names = parse_raw_rows(whole)
    assert len(col_names) == 12

    frame, info = prep.load_levels(FIXTURE)
    assert info["product_keys"] == sorted(col_names)
    assert info["raw_only"] == ["rain"]
    assert sorted(frame.columns) == sorted(col_names + ["rain"])
    assert len(frame) == len(parsed) == 2016
    assert info["duplicates"] == 0
    # Product values are the parse's values (light in W/m², converted by the product).
    np.testing.assert_array_equal(frame["temperature"].to_numpy(), parsed["temperature"].to_numpy(dtype=float))
    # Rain comes from the raw reader.
    raw = read_raw_csv(FIXTURE)
    rain_col = next(c for c in raw.columns if "rain" in c.lower())
    np.testing.assert_array_equal(frame["rain"].to_numpy(), raw[rain_col].to_numpy(dtype=float))

    by_key = {c.key: c for c in fixture_site.channels}
    assert set(by_key) == set(col_names) | {"rain"}
    assert by_key["rain"].origin == "raw_only"
    assert by_key["rain"].role == prep.NOT_IN_INVENTORY
    assert all(by_key[k].origin == "product" for k in col_names)


def test_lux_light_is_converted_by_the_product_constant(tmp_path):
    raw = read_raw_csv(FIXTURE)
    light_col = next(c for c in raw.columns if c.lower().startswith("light"))
    lux = raw.rename(columns={light_col: "Light Intensity (lux) [connext2:METEO LIGHT SENSOR]"})
    path = write_raw_csv(lux, tmp_path / "lux.csv")

    original, info_w = prep.load_levels(FIXTURE)
    converted, info_lux = prep.load_levels(path)
    assert info_w["light_source_unit"] == "W/m²"
    assert info_lux["light_source_unit"] == "lux"
    assert (original["light"] > 0).sum() > 100
    np.testing.assert_allclose(
        converted["light"].to_numpy(), original["light"].to_numpy() * LIGHT_LUX_TO_W_PER_M2, rtol=1e-12, atol=0
    )
    # The unit table names the source unit on the light row.
    chans = [_ch(k, "x", None) for k in converted.columns]
    table = prep.unit_table(chans, converted, info_lux)
    assert next(r for r in table if r["key"] == "light")["light_source_unit"] == "lux"


def test_duplicate_timestamps_keep_the_first_row(tmp_path):
    raw = read_raw_csv(FIXTURE).iloc[:50].reset_index(drop=True)
    temp_col = next(c for c in raw.columns if "Greenhouse Temp" in c)
    rain_col = next(c for c in raw.columns if "rain" in c.lower())
    altered = raw.iloc[[10]].copy()
    altered[temp_col] = 33.25
    altered[rain_col] = 7.5
    # The altered copy comes first in the file, the original row second.
    edited = pd.concat([raw.iloc[:10], altered, raw.iloc[10:]], ignore_index=True)
    path = write_raw_csv(edited, tmp_path / "dup.csv")

    frame, info = prep.load_levels(path)
    assert info["duplicates"] == 1
    assert info["rows_read"] == 51
    assert len(frame) == 50 and frame.index.is_unique and frame.index.is_monotonic_increasing
    stamp = raw.iloc[10][raw.columns[0]]
    assert frame.loc[stamp, "temperature"] == 33.25
    assert frame.loc[stamp, "rain"] == 7.5
    # The row after it is the file's own.
    assert frame.iloc[11]["temperature"] == raw.iloc[11][temp_col]


# --------------------------------------------------------------------------- #
# Grid
# --------------------------------------------------------------------------- #


def test_off_grid_timestamp_blocks():
    idx = _grid(100)
    stamps = idx.to_list()
    stamps[40] = stamps[40] + pd.Timedelta(minutes=2)
    frame = pd.DataFrame({"temperature": np.arange(100.0)}, index=pd.DatetimeIndex(stamps))
    with pytest.raises(Blocked, match="off the 5-minute grid"):
        prep.regular_grid(frame)
    # The same frame on the grid passes.
    ok, missing = prep.regular_grid(pd.DataFrame({"temperature": np.arange(100.0)}, index=idx))
    assert missing == 0 and len(ok) == 100


def test_wrong_interval_blocks():
    idx = pd.date_range(pd.Timestamp("2026-03-02", tz="UTC"), periods=50, freq="10min")
    with pytest.raises(Blocked, match="median interval 10 min"):
        prep.regular_grid(pd.DataFrame({"temperature": np.arange(50.0)}, index=idx))


def test_missing_samples_become_nan_on_the_grid():
    idx = _grid(60)
    values = np.arange(60.0)
    keep = np.ones(60, dtype=bool)
    keep[[5, 6, 30]] = False
    frame = pd.DataFrame({"temperature": values[keep]}, index=idx[keep])
    out, missing = prep.regular_grid(frame)
    assert missing == 3
    assert out.index.equals(idx)
    assert np.isnan(out["temperature"].to_numpy()[[5, 6, 30]]).all()
    np.testing.assert_array_equal(out["temperature"].to_numpy()[keep], values[keep])


# --------------------------------------------------------------------------- #
# Cleaning
# --------------------------------------------------------------------------- #


def test_range_rule_sets_nan_and_counts():
    rng = np.random.default_rng(1)
    n = 500
    frame = pd.DataFrame(
        {
            "temperature": _walk(rng, n, 20.0, 0.05),
            "ec": rng.normal(2.0, 0.1, n),
            "rain": np.abs(rng.normal(0.0, 1.0, n)),
        },
        index=_grid(n),
    )
    frame.iloc[[50, 300], 0] = [85.0, -45.0]
    frame.iloc[200, 1] = 1e6  # quantity without a range: left alone
    frame.iloc[[7], 2] = -1.0
    channels = [
        _ch("temperature", "indoor_sensor", "air_temperature", "°C"),
        _ch("ec", "fertigation", "ec", "mS/cm"),
        _ch("rain", prep.NOT_IN_INVENTORY, None, None, origin="raw_only"),
    ]
    out, counts = prep.clean(frame, channels)
    assert counts["range"] == {"temperature": 2, "ec": prep.NO_RANGE, "rain": 1}
    assert np.isnan(out["temperature"].to_numpy()[[50, 300]]).all()
    assert np.isnan(out["rain"].to_numpy()[7])
    assert out["ec"].to_numpy()[200] == 1e6
    assert int(np.isnan(out.to_numpy()).sum()) == 3


def test_spike_rule_only_on_spike_quantities():
    rng = np.random.default_rng(2)
    n = 600
    frame = pd.DataFrame(
        {
            "temperature": _walk(rng, n, 20.0, 0.05),
            "vent": np.clip(_walk(rng, n, 50.0, 0.05), 0, 100),
            "light": _walk(rng, n, 500.0, 0.5),
        },
        index=_grid(n),
    )
    before = frame.copy()
    frame.iloc[300, 0] += 25.0
    frame.iloc[300, 1] += 25.0
    frame.iloc[300, 2] += 250.0
    channels = [
        _ch("temperature", "indoor_sensor", "air_temperature", "°C"),
        _ch("vent", "actuator_state", "vent_position", "%"),
        _ch("light", "exogenous_weather", "global_radiation", "W/m²"),
    ]
    out, counts = prep.clean(frame, channels)
    assert np.isnan(out["temperature"].iloc[300])
    assert counts["spike"] == {"temperature": 1}
    assert out["vent"].iloc[300] == frame["vent"].iloc[300] == before["vent"].iloc[300] + 25.0
    assert out["light"].iloc[300] == frame["light"].iloc[300]
    assert int(out["temperature"].isna().sum()) == 1
    assert not out[["vent", "light"]].isna().any().any()


def _fill_frame(line_samples: int) -> tuple[pd.DataFrame, list[Channel], int]:
    """Continuous channels with a straight line of ``line_samples`` zero-second-difference samples at s."""
    rng = np.random.default_rng(4)
    n = 400
    frame = pd.DataFrame(
        {
            "temperature": _walk(rng, n, 20.0, 0.1),
            "humidity": _walk(rng, n, 70.0, 0.2),
            "outdoor_temp": _walk(rng, n, 10.0, 0.1),
            "pipe": _walk(rng, n, 40.0, 0.2),
            "vent": np.clip(_walk(rng, n, 50.0, 0.3), 0, 100),
            "light": np.abs(_walk(rng, n, 300.0, 2.0)),
        },
        index=_grid(n),
    )
    s = 200
    for col in ("temperature", "humidity", "outdoor_temp", "pipe"):
        x = frame[col].to_numpy().copy()
        base = np.round(x[s - 1] * 4.0) / 4.0
        # line_samples + 2 collinear points give line_samples zero second differences (s .. s+line_samples-1).
        x[s - 1 : s + line_samples + 1] = base + 0.25 * np.arange(line_samples + 2)
        frame[col] = x
    channels = [
        _ch("temperature", "indoor_sensor", "air_temperature", "°C"),
        _ch("humidity", "indoor_sensor", "relative_humidity", "%"),
        _ch("outdoor_temp", "exogenous_weather", "air_temperature", "°C"),
        _ch("pipe", "heating_circuit", "pipe_temperature", "°C"),
        _ch("vent", "actuator_state", "vent_position", "%"),
        _ch("light", "exogenous_weather", "global_radiation", "W/m²"),
    ]
    return frame, channels, s


def test_fill_artefact_run_blanks_all_channels():
    n_run = params.FILL_RUN_MIN_SAMPLES
    frame, channels, s = _fill_frame(n_run)
    assert prep.fill_check_keys(channels) == ["humidity", "outdoor_temp", "pipe", "temperature"]
    out, counts = prep.clean(frame, channels)
    run = out.iloc[s : s + n_run]
    assert run.isna().all().all(), "every channel, the vent and light included, is blanked in the run"
    assert not out.iloc[s - 1].isna().any() and not out.iloc[s + n_run].isna().any()
    assert counts["fill_runs"] == 1 and counts["fill_samples"] == n_run
    assert counts["fill"] == {c.key: n_run for c in channels}
    assert int(out.isna().to_numpy().sum()) == n_run * len(channels)

    shorter, channels, s = _fill_frame(n_run - 1)
    out, counts = prep.clean(shorter, channels)
    pd.testing.assert_frame_equal(out, shorter)
    assert counts["fill_runs"] == 0 and counts["fill_samples"] == 0
    assert set(counts["spike"].values()) == {0}


# --------------------------------------------------------------------------- #
# Units
# --------------------------------------------------------------------------- #


def _unit_frame(share_bad: float) -> tuple[pd.DataFrame, list[Channel]]:
    rng = np.random.default_rng(5)
    n = 1000
    frame = pd.DataFrame(
        {"temperature": _walk(rng, n, 20.0, 0.05), "humidity": np.clip(_walk(rng, n, 70.0, 0.05), 1, 99)},
        index=_grid(n),
    )
    bad = int(round(share_bad * n))
    frame.iloc[np.arange(bad) * 37 % n, 1] = 150.0
    channels = [
        _ch("temperature", "indoor_sensor", "air_temperature", "°C"),
        _ch("humidity", "indoor_sensor", "relative_humidity", "%"),
    ]
    return frame, channels


def test_unit_suspect_blocks_with_reason():
    frame, channels = _unit_frame(0.0)
    wrong_unit = [_ch("temperature", "indoor_sensor", "air_temperature", "°F"), channels[1]]
    with pytest.raises(Blocked) as exc:
        prep.build_site(frame=frame, channels=wrong_unit)
    msg = str(exc.value)
    assert "temperature" in msg and prep.UNIT_NOT_ALLOWED in msg
    assert "humidity" not in msg

    frame, channels = _unit_frame(0.02)
    with pytest.raises(Blocked) as exc:
        prep.build_site(frame=frame, channels=channels)
    msg = str(exc.value)
    assert msg.splitlines() == ["unit_suspect: humidity reason=share_outside_range unit=% share=0.0200"]

    # At or below the share, nothing blocks.
    frame, channels = _unit_frame(0.01)
    table = prep.unit_table(channels, frame, {})
    assert next(r for r in table if r["key"] == "humidity")["share_outside_range"] == 0.01
    assert prep.unit_suspects(table) == []


def test_unit_share_is_measured_before_the_range_rule():
    frame, channels = _unit_frame(0.02)
    table = prep.unit_table(channels, frame, {})
    row = next(r for r in table if r["key"] == "humidity")
    assert row["share_outside_range"] == 0.02 and row["outside_range"] == 20
    # After the range rule the same channel would read clean: the share must come from before it.
    cleaned, counts = prep.clean(frame, channels)
    assert counts["range"]["humidity"] == 20
    after = next(r for r in prep.unit_table(channels, cleaned, {}) if r["key"] == "humidity")
    assert after["share_outside_range"] == 0.0
    with pytest.raises(Blocked, match="humidity reason=share_outside_range"):
        prep.build_site(frame=frame, channels=channels)


# --------------------------------------------------------------------------- #
# Periods, strata, blocks
# --------------------------------------------------------------------------- #


def test_samples_outside_every_period_are_in_no_mask():
    frame, channels, _ = synthetic.synthetic_site(start="2026-04-01", days=20, seed=1)
    periods = {"A": ("2026-04-01T00:00:00Z", "2026-04-08T00:00:00Z"), "B": ("2026-04-10T00:00:00Z", "2026-04-15T00:00:00Z")}
    site = prep.build_site(frame=frame, channels=channels, periods=periods)
    idx = site.levels.index
    outside = ((idx >= pd.Timestamp("2026-04-08", tz="UTC")) & (idx < pd.Timestamp("2026-04-10", tz="UTC"))) | (
        idx >= pd.Timestamp("2026-04-15", tz="UTC")
    )
    assert outside.sum() == 2 * 288 + 6 * 288
    assert set(site.masks) == set(prep.stratum_ids(periods))
    union = np.zeros(len(idx), dtype=bool)
    for sid, mask in site.masks.items():
        assert not mask[outside].any(), sid
        union |= mask
    assert union[~np.asarray(outside)].all()
    for block in site.blocks.values():
        assert not np.asarray(outside)[block.positions].any()
    assert site.masks["A|all|all"].sum() == 7 * 288 and site.masks["B|all|all"].sum() == 5 * 288


def test_stratum_ids_and_masks(short_site):
    expected = [
        f"{p}|{s}|{li}" for p in ("A", "B") for s in ("all", "winter", "summer") for li in ("all", "day", "night")
    ]
    assert prep.stratum_ids() == expected
    assert len(expected) == 18 and expected[:4] == ["A|all|all", "A|all|day", "A|all|night", "A|winter|all"]

    site = short_site
    idx = site.levels.index
    assert set(site.masks) == set(prep.stratum_ids(_periods_short())) and site.untestable == {}
    assert site.light_key == "light" and site.dark_level is not None
    light = site.levels["light"].to_numpy()
    assert np.isnan(light).sum() >= 3
    month_season = np.array([src.config.DEFAULT_SEASON_MAP[str(m)] for m in idx.month])
    for p, (start, end) in _periods_short().items():
        in_p = np.asarray((idx >= pd.Timestamp(start)) & (idx < pd.Timestamp(end)))
        for s in ("all", "winter", "summer"):
            sel = in_p if s == "all" else in_p & (month_season == s)
            np.testing.assert_array_equal(site.masks[f"{p}|{s}|all"], sel)
            day, night = site.masks[f"{p}|{s}|day"], site.masks[f"{p}|{s}|night"]
            assert not (day & night).any()
            np.testing.assert_array_equal(day | night, sel & np.isfinite(light))
            if sel.any():
                assert day.any() and night.any()
    # April is winter, May summer: period A holds both, B summer only.
    assert site.masks["A|winter|all"].sum() == 11 * 288 and site.masks["A|summer|all"].sum() == 1 * 288
    assert site.masks["B|winter|all"].sum() == 0 and site.masks["B|summer|all"].sum() == 10 * 288


def test_no_light_channel_makes_day_and_night_untestable(synth):
    frame, channels, _ = synth
    frame = frame.drop(columns=["light"]).iloc[: 20 * 288]
    channels = [c for c in channels if c.key != "light"]
    site = prep.build_site(frame=frame, channels=channels)
    assert site.light_key is None and site.dark_level is None
    day_night = [sid for sid in prep.stratum_ids() if not sid.endswith("|all")]
    assert len(day_night) == 12
    assert site.untestable == {sid: prep.NO_LIGHT_CHANNEL for sid in day_night}
    assert set(site.masks) == {sid for sid in prep.stratum_ids() if sid.endswith("|all")}
    assert site.masks["A|all|all"].sum() == 20 * 288
    assert site.summary["untestable_strata"] == site.untestable


def test_blocks_per_period_and_season(short_site):
    site = short_site
    blocks = prep.blocks(site)
    assert set(blocks) == {(p, s) for p in ("A", "B") for s in ("all", "winter", "summer")}
    a_all = blocks[("A", "all")]
    np.testing.assert_array_equal(a_all.positions, np.flatnonzero(site.masks["A|all|all"]))
    assert a_all.block_days == 12 and a_all.contiguous
    assert blocks[("A", "winter")].block_days == 11 and blocks[("A", "summer")].block_days == 1
    assert blocks[("B", "summer")].block_days == 10 and blocks[("B", "summer")].contiguous
    assert blocks[("B", "winter")].positions.size == 0 and blocks[("B", "winter")].block_days == 0
    for b in blocks.values():
        assert np.all(np.diff(b.positions) > 0)
    assert site.blocks.keys() == blocks.keys()

    # A winter that spans the summer: April and October in one period, not contiguous.
    idx = pd.date_range(pd.Timestamp("2026-04-29", tz="UTC"), pd.Timestamp("2026-10-03", tz="UTC"), freq="5min",
                        inclusive="left")
    fake = SimpleNamespace(levels=pd.DataFrame(index=idx),
                           periods={"X": (pd.Timestamp("2026-04-29", tz="UTC"), pd.Timestamp("2026-10-03", tz="UTC"))})
    split = prep.blocks(fake)
    assert not split[("X", "winter")].contiguous and split[("X", "winter")].block_days == 4
    assert split[("X", "summer")].contiguous and split[("X", "all")].contiguous


# --------------------------------------------------------------------------- #
# Transforms
# --------------------------------------------------------------------------- #


def test_normal_scores_are_rank_based():
    np.testing.assert_allclose(prep.normal_scores([3.0, 1.0, 2.0], [True, True, True]), norm.ppf([0.75, 0.25, 0.5]))

    rng = np.random.default_rng(6)
    x = rng.normal(0.0, 1.0, 300)
    x[[3, 50]] = np.nan
    mask = rng.random(300) < 0.6
    scores = prep.normal_scores(x, mask)
    sel = mask & np.isfinite(x)
    assert np.isfinite(scores[sel]).all() and np.isnan(scores[~sel]).all()
    assert sel.sum() > 100
    same = prep.normal_scores(np.exp(x) * 3.0 + 1.0, mask)
    np.testing.assert_array_equal(same, scores)
    # Not every transform gives the same scores: a non-monotone one changes them.
    assert not np.allclose(prep.normal_scores(x**2, mask)[sel], scores[sel])


def test_coarse_needs_two_of_three_samples():
    idx = _grid(9, start="2026-03-02 00:00")
    frame = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0, np.nan, 6.0, np.nan, 8.0, np.nan]}, index=idx)
    out = prep.coarse(frame)
    assert list(out.index) == list(pd.date_range(idx[0], periods=3, freq="15min"))
    np.testing.assert_array_equal(out["a"].to_numpy()[:2], [2.0, 5.0])
    assert np.isnan(out["a"].to_numpy()[2])
    # Blocks are aligned to the grid, not to the first sample.
    late = prep.coarse(frame.iloc[1:])
    assert late.index[0] == idx[0] and late["a"].iloc[0] == 2.5


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #


def test_inventory_roles_come_from_the_production_upload(monkeypatch):
    calls: list[list[str]] = []
    real = inventory.site_rows
    seen_rows: list = []

    def spy(paths):
        calls.append([str(p) for p in paths])
        rows = real(paths)
        seen_rows.extend(rows)
        return rows

    monkeypatch.setattr(inventory, "site_rows", spy)
    site = prep.build_site(FIXTURE)
    assert calls == [[str(FIXTURE)]]
    by_row = {r.channel_key: r for r in seen_rows}
    assert by_row
    for ch in site.channels:
        if ch.key in by_row:
            row = by_row[ch.key]
            assert (ch.role, ch.quantity, ch.unit, ch.in_inventory) == (row.role, row.quantity, row.unit, True)
        else:
            assert (ch.role, ch.quantity, ch.unit, ch.in_inventory) == (prep.NOT_IN_INVENTORY, None, None, False)
    assert {c.key for c in site.channels if not c.in_inventory} == {"rain"}
    assert {c.key: c.role for c in site.channels}["measured_pipe_1_temp"] == "heating_circuit"

    # Unclassified rows and every status are kept with their role.
    rows = [SimpleNamespace(channel_key="x1", role="unclassified", quantity=None, unit=None, status="missing"),
            SimpleNamespace(channel_key="x2", role="indoor_sensor", quantity="co2", unit="ppm", status="imputed")]
    got = prep.channels_from_inventory(["x2", "x1", "x3"], rows)
    assert [(c.key, c.role, c.quantity, c.unit, c.in_inventory) for c in got] == [
        ("x1", "unclassified", None, None, True),
        ("x2", "indoor_sensor", "co2", "ppm", True),
        ("x3", prep.NOT_IN_INVENTORY, None, None, False),
    ]


# --------------------------------------------------------------------------- #
# Synthetic site
# --------------------------------------------------------------------------- #


def test_synthetic_site_is_deterministic_and_has_the_planted_channels(synth, synth_site):
    frame, channels, truth = synth
    again, channels2, truth2 = synthetic.synthetic_site()
    pd.testing.assert_frame_equal(frame, again)
    assert channels == channels2 and truth == truth2
    other, _, _ = synthetic.synthetic_site(seed=1)
    assert not frame.equals(other)

    keys = {"light", "outdoor_temp", "heating_sp", "pipe", "temperature", "vent", "humidity", "daily_only", "noise_only"}
    assert set(frame.columns) == keys == {c.key for c in channels}
    assert len(frame) == 70 * 288 and frame.index[0] == pd.Timestamp("2026-04-01", tz="UTC")
    assert (np.diff(frame.index.asi8) == 5 * 60 * 10**9).all()
    roles = {c.key: (c.role, c.quantity) for c in channels}
    assert roles["pipe"] == ("heating_circuit", "pipe_temperature")
    assert roles["heating_sp"] == ("setpoint", "heating_temperature_setpoint")
    assert roles["vent"] == ("actuator_state", "vent_position")
    assert roles["light"] == ("exogenous_weather", "global_radiation")
    assert roles["noise_only"] == ("exogenous_weather", "wind_speed")
    assert roles["daily_only"] == ("indoor_sensor", "co2")

    links = {(l["driver"], l["response"]): (l["sign"], l["lag_minutes"]) for l in truth["links"]}
    for pair, sign_lag in {
        ("light", "temperature"): (1, 30),
        ("pipe", "temperature"): (1, 60),
        ("heating_sp", "pipe"): (1, 30),
        ("vent", "humidity"): (-1, 15),
        ("temperature", "humidity"): (-1, 0),
    }.items():
        assert links[pair] == sign_lag
    assert ("temperature", "vent") in links and ("outdoor_temp", "temperature") in links
    assert next(l for l in truth["links"] if l["driver"] == "pipe")["masked"] is True
    assert truth["indirect"] == [{"driver": "light", "response": "humidity", "through": "temperature", "sign": -1}]
    assert truth["uncoupled"] == ["daily_only", "noise_only"]
    for key in truth["uncoupled"]:
        assert all(key not in pair for pair in links)

    # The generator stays inside every range and passes the unit check: build_site does not block.
    assert synth_site.light_key == "light" and synth_site.untestable == {}
    assert synth_site.summary["cleaning"]["fill_runs"] == 0
    # The vent holds between moves and stays inside 0..100.
    assert frame["vent"].between(0, 100).all() and (frame["vent"].diff() == 0).mean() > 0.6
    assert (frame["vent"] > 0).any() and (frame["vent"] == 0).any()


def _spearman_lagged(anom: pd.DataFrame, driver: str, response: str, lag_samples: int) -> float:
    x = anom[driver].shift(lag_samples).to_numpy()
    y = anom[response].to_numpy()
    ok = np.isfinite(x) & np.isfinite(y)
    assert ok.sum() > 10000
    return float(spearmanr(x[ok], y[ok])[0])


def test_synthetic_pipe_link_is_masked_marginally(synth_site):
    anom = synth_site.anomalies
    pipe = abs(_spearman_lagged(anom, "pipe", "temperature", 12))
    light = abs(_spearman_lagged(anom, "light", "temperature", 6))
    assert pipe < light
    # The uncoupled channel stays uncoupled and a planted unmasked link is visible.
    assert abs(_spearman_lagged(anom, "noise_only", "temperature", 0)) < 0.15
    assert _spearman_lagged(anom, "temperature", "humidity", 0) < -0.3


def test_summary_holds_no_level(fixture_site, synth_site):
    for site in (fixture_site, synth_site):
        summary = site.summary
        assert summary["rows"] > 0 and summary["unit_table"] and summary["cleaning"]["range"]
        keys = _keys(summary)
        assert not keys & FORBIDDEN_SUMMARY_KEYS, keys & FORBIDDEN_SUMMARY_KEYS
        json.dumps(summary, allow_nan=False)
    assert fixture_site.summary["rows"] == 2016 and fixture_site.summary["missing"] == 0


def test_build_site_uses_the_given_inventory_rows(monkeypatch, fixture_site, synth):
    """ADR-092 §16.5 (review N4): with ``inventory_rows`` the site is built from those rows and the inventory is
    not fetched again; a frame has no inventory, so the argument is refused with it."""
    rows = inventory.site_rows([str(FIXTURE)])
    assert rows
    calls: list = []
    real = inventory.site_rows

    def spy(paths):
        calls.append([str(p) for p in paths])
        return real(paths)

    monkeypatch.setattr(inventory, "site_rows", spy)
    site = prep.build_site(FIXTURE, inventory_rows=rows)
    assert calls == []
    roles = {c.key: c.role for c in site.channels}
    assert roles and roles == {c.key: c.role for c in fixture_site.channels}

    # The given rows are the ones read: one role edited in them is the role of the built channel.
    pipe = "measured_pipe_1_temp"
    assert roles[pipe] == "heating_circuit"
    fields = ("channel_key", "role", "quantity", "unit", "location", "status")
    edited = [SimpleNamespace(**{f: getattr(r, f) for f in fields}) for r in rows]
    next(r for r in edited if r.channel_key == pipe).role = "unclassified"
    other = prep.build_site(FIXTURE, inventory_rows=edited)
    assert calls == []
    assert {c.key: c.role for c in other.channels}[pipe] == "unclassified"

    frame, channels, _ = synth
    with pytest.raises(ValueError, match="inventory_rows"):
        prep.build_site(frame=frame, channels=channels, inventory_rows=rows)
    assert calls == []
