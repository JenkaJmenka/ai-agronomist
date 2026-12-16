"""HI-1: the humidity ideas report tool (ADR-065 sections 5, 9 and 10). Synthetic data only; no tenant file."""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import config
from src.models.operational_config_store import default_operational_config
from src.models.site_detection import stuck_tolerant as st
from tests.research.injection.conftest import RH_COL
from tests.research.injection.corpus import read_raw_csv, timestamps, write_raw_csv
from tests.research.injection.metrics import wilson_interval
from tests.research.product import humidity_ideas as hi
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_humidity_ideas as run_mod
from tests.research.product import run_real_data_check as real1
from tests.research.product import run_real_data_recheck as rrun
from tests.research.product.test_real_data_check import _synthetic_csv

# Limit values of the test's limits file: never round, never a synthetic level.
DAY_BAND = [61.25, 83.75]
NIGHT_BAND = [62.75, 85.25]
# The flat stretches written into the relative-humidity column of the last (never calibrated) week:
# (day of that week, start hour UTC, level). Three at one level, so S3 judges them; levels are not round.
FLATS: tuple[tuple[int, int, float], ...] = ((0, 1, 85.3), (1, 13, 85.3), (2, 1, 85.3), (3, 13, 72.4), (4, 1, 85.3))
FLAT_HOURS = 4

ENV_UNSET = (run_mod.TENANT_ENV, run_mod.LIMITS_ENV, rrun.CONFIG_ENV, run_mod.FORCE_OFF_ENV)


def limits_doc(**over) -> dict:
    doc = {
        "source": "grower", "obtained_on": "2026-12-16", "setpoints_source": None, "confirmed_by_grower": False,
        "controls_on": "relative_humidity", "limits_vary": "fixed", "day_window": {"start_hour": 6, "end_hour": 22},
        "humidity": {"day": list(DAY_BAND), "night": None},
    }
    doc.update(over)
    return doc


def write_limits(path: Path, doc: dict) -> Path:
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# PART 1: limits
# ---------------------------------------------------------------------------


def test_limits_missing_without_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(hi.LIMITS_ENV, raising=False)
    assert hi.load_limits(None) is None
    assert hi.limits_status(None) == ("missing", hi.NO_FILE)
    monkeypatch.setenv(hi.LIMITS_ENV, str(tmp_path / "absent.json"))
    assert hi.load_limits(None) is None
    assert hi.limits_status(hi.load_limits(None)) == ("missing", hi.NO_FILE)
    # a file that exists is read from the variable
    path = write_limits(tmp_path / "l.json", limits_doc(humidity={"day": [61.25, None], "night": None}))
    monkeypatch.setenv(hi.LIMITS_ENV, str(path))
    assert hi.limits_status(hi.load_limits(None)) == ("given", None)
    # humidity null, or a day band without a number: no humidity limit
    assert hi.limits_status(limits_doc(humidity=None)) == ("missing", hi.NO_HUMIDITY_LIMIT)
    assert hi.limits_status(limits_doc(humidity={"day": [None, None], "night": None})) == (
        "missing", hi.NO_HUMIDITY_LIMIT)
    block = hi.limits_block(None, *hi.limits_status(None))
    assert block["status"] == "missing" and block["reason"] == hi.NO_FILE
    assert not any(block[k] for k in ("day_low_present", "day_high_present", "night_low_present",
                                      "night_high_present", "equals_crop_template"))


def test_limits_missing_when_the_saved_row_has_no_own_setpoints() -> None:
    for sp in ("default", None):
        doc = limits_doc(source="saved_config", setpoints_source=sp)
        assert hi.limits_status(doc) == ("missing", hi.SAVED_WITHOUT_OWN), sp
    assert hi.limits_status(limits_doc(source="saved_config", setpoints_source="override")) == ("given", None)
    # the reasons are tested in order: no own setpoints comes before the template test
    template = list(config.CROP_SETPOINT_PROFILES["tomato"]["humidity"]["day"])
    doc = limits_doc(source="saved_config", setpoints_source="default", humidity={"day": template, "night": None})
    assert hi.limits_status(doc) == ("missing", hi.SAVED_WITHOUT_OWN)


def test_limits_missing_when_the_band_equals_a_crop_template_and_is_not_confirmed() -> None:
    for crop, profile in config.CROP_SETPOINT_PROFILES.items():
        band = list(profile["humidity"]["day"])
        doc = limits_doc(humidity={"day": band, "night": None}, confirmed_by_grower=False)
        assert hi.limits_status(doc) == ("missing", hi.EQUALS_TEMPLATE), crop
        # the template's null night band means its day band: the same band given for the night still equals it
        doc_night = limits_doc(humidity={"day": band, "night": band})
        assert hi.limits_status(doc_night) == ("missing", hi.EQUALS_TEMPLATE), crop
        confirmed = limits_doc(humidity={"day": band, "night": None}, confirmed_by_grower=True)
        assert hi.limits_status(confirmed) == ("given", None), crop
        assert hi.limits_block(confirmed, "given", None)["equals_crop_template"] is True
    # a night band of its own makes it not the template
    tomato = list(config.CROP_SETPOINT_PROFILES["tomato"]["humidity"]["day"])
    assert hi.limits_status(limits_doc(humidity={"day": tomato, "night": NIGHT_BAND})) == ("given", None)
    assert hi.limits_status(limits_doc()) == ("given", None)


def test_limits_missing_when_control_is_on_deficit() -> None:
    assert hi.limits_status(limits_doc(controls_on="humidity_deficit")) == ("missing", hi.CONTROL_ON_DEFICIT)
    assert hi.limits_status(limits_doc(controls_on="unknown")) == ("given", None)


def test_limits_missing_for_a_night_band_without_a_day_window() -> None:
    hum = {"day": list(DAY_BAND), "night": list(NIGHT_BAND)}
    for window in (None, {"start_hour": 6, "end_hour": 6}, {"start_hour": 6}, {"start_hour": 6, "end_hour": 24}):
        assert hi.limits_status(limits_doc(humidity=hum, day_window=window)) == (
            "missing", hi.NIGHT_WITHOUT_WINDOW), window
    assert hi.limits_status(limits_doc(humidity=hum)) == ("given", None)
    # without a night band no day window is needed
    assert hi.limits_status(limits_doc(day_window=None)) == ("given", None)


def test_limits_file_inside_the_repository_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture) -> None:
    for name in ENV_UNSET:
        monkeypatch.delenv(name, raising=False)
    csv = tmp_path / "s.csv"
    csv.write_text("x\n")
    out = tmp_path / "r.json"
    inside = Path(run_mod.__file__)   # any path inside the repository; refused before it is read
    monkeypatch.setenv(hi.LIMITS_ENV, str(inside))
    assert run_mod.main(["--out", str(out)], source=csv) == 3
    assert "inside the repository" in capsys.readouterr().err
    assert not out.exists()


def test_limits_file_that_is_not_an_object_or_has_an_unknown_word_is_blocked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    for name in ENV_UNSET:
        monkeypatch.delenv(name, raising=False)
    csv = tmp_path / "s.csv"
    csv.write_text("x\n")
    out = tmp_path / "r.json"
    bad = [
        ("list.json", "[1, 2]"),
        ("source.json", json.dumps(limits_doc(source="climate_computer"))),
        ("controls.json", json.dumps(limits_doc(controls_on="vpd"))),
        ("vary.json", json.dumps(limits_doc(limits_vary="sometimes"))),
    ]
    for name, text in bad:
        path = tmp_path / name
        path.write_text(text)
        monkeypatch.setenv(hi.LIMITS_ENV, str(path))
        assert run_mod.main(["--out", str(out)], source=csv) == 3, name
        assert capsys.readouterr().err.startswith("blocked: "), name
        assert not out.exists()


# ---------------------------------------------------------------------------
# PART 2: columns
# ---------------------------------------------------------------------------


def test_position_words() -> None:
    band = (60.0, 80.0)
    w = 0.5
    assert hi.position(60.4, w, band) == hi.AT_LOWER
    assert hi.position(59.6, w, band) == hi.AT_LOWER
    assert hi.position(79.6, w, band) == hi.AT_UPPER
    assert hi.position(80.5, w, band) == hi.AT_UPPER
    assert hi.position(70.0, w, band) == hi.INSIDE
    assert hi.position(85.0, w, band) == hi.OUTSIDE
    assert hi.position(55.0, w, band) == hi.OUTSIDE
    assert hi.position(79.8, w, (None, 80.0)) == hi.AT_UPPER
    assert hi.position(70.0, w, (None, 80.0)) == hi.NOT_AT_EDGE
    assert hi.position(60.2, w, (60.0, None)) == hi.AT_LOWER
    assert hi.position(90.0, w, (60.0, None)) == hi.NOT_AT_EDGE
    assert hi.position(70.0, w, None) == hi.LIMITS_MISSING


def test_band_is_chosen_by_the_majority_regime_and_night_null_means_day() -> None:
    window = {"start_hour": 6, "end_hour": 22}
    t0 = pd.Timestamp("2026-01-07T21:00:00Z")
    mostly_night = pd.date_range(t0, t0 + pd.Timedelta(minutes=175), freq="5min")   # 12 day, 24 night samples
    assert hi.regime(mostly_night, t0, window) == "night"
    tie = pd.date_range(t0, t0 + pd.Timedelta(minutes=115), freq="5min")            # 12 day, 12 night
    assert hi.regime(tie, t0, window) == "day"
    t1 = pd.Timestamp("2026-01-07T05:00:00Z")
    tie_night_onset = pd.date_range(t1, t1 + pd.Timedelta(minutes=115), freq="5min")
    assert hi.regime(tie_night_onset, t1, window) == "night"
    mostly_day = pd.date_range(pd.Timestamp("2026-01-07T05:30:00Z"), periods=36, freq="5min")
    assert hi.regime(mostly_day, mostly_day[0], window) == "day"

    both = {"day": (60.0, 80.0), "night": (65.0, 85.0)}
    level, w = 84.8, 0.5
    assert hi.position(level, w, hi.band_of(both, "night")) == hi.AT_UPPER
    assert hi.position(level, w, hi.band_of(both, "day")) == hi.OUTSIDE
    assert hi.at_edge_any_regime(level, w, both) is True
    day_only = hi.bands(limits_doc(humidity={"day": [60.0, 80.0], "night": None}))
    assert day_only["night"] is None
    assert hi.band_of(day_only, "night") == (60.0, 80.0)
    assert hi.position(79.8, w, hi.band_of(day_only, "night")) == hi.AT_UPPER


PARAMS = {"min_hours": 2.0, "min_samples": 13, "tolerance": 0.05, "dwell_width": 0.05}
KEY = "rh_probe"


def week_frame(start: str, flats: list[tuple[int, int, float]], seed: int = 0) -> pd.DataFrame:
    """One clean week of 5-min samples: a daily wave with noise and 3-hour flat stretches (day, hour, level)."""
    t0 = pd.Timestamp(start)
    idx = pd.date_range(t0, periods=7 * 288, freq="5min")
    rng = np.random.default_rng(seed)
    hours = (idx.hour + idx.minute / 60.0).to_numpy()
    vals = 70.0 + 10.0 * np.sin(2 * np.pi * hours / 24.0) + rng.normal(0.0, 0.3, idx.size)
    for day, hour, level in flats:
        a = t0 + pd.Timedelta(days=day, hours=hour)
        vals[(idx >= a) & (idx < a + pd.Timedelta(hours=3))] = level
    return pd.DataFrame({KEY: vals}, index=idx)


def levels_of(frames: dict[str, pd.DataFrame]) -> dict[pd.Timestamp, list[float]]:
    return {pd.Timestamp(k): hi.week_rest_levels(f, KEY, PARAMS) for k, f in frames.items()}


def seasons_of(levels: dict) -> dict:
    return {k: hi.season_of(k, config.DEFAULT_SEASON_MAP) for k in levels}


def test_week_rest_levels_come_from_the_runs_of_core() -> None:
    lv = hi.week_rest_levels(week_frame("2026-01-05T00:00:00Z", [(2, 1, 77.7)]), KEY, PARAMS)
    assert lv == [pytest.approx(77.7)]
    assert hi.week_rest_levels(week_frame("2026-01-05T00:00:00Z", []), KEY, PARAMS) == []


def test_rest_levels_leave_out_the_episodes_own_week() -> None:
    w = PARAMS["dwell_width"]
    frames = {
        "2026-01-05T00:00:00Z": week_frame("2026-01-05T00:00:00Z", [(2, 1, 77.7)], seed=1),   # the episode's week
        "2026-01-12T00:00:00Z": week_frame("2026-01-12T00:00:00Z", [(3, 1, 77.7)], seed=2),
    }
    onset, end = pd.Timestamp("2026-01-07T01:00:00Z"), pd.Timestamp("2026-01-07T04:00:00Z")
    levels = levels_of(frames)
    res = hi.b_for_episode(level=77.7, w=w, onset=onset, end=end, season="winter", levels_by_week=levels,
                           week_seasons=seasons_of(levels))
    assert res["b_cleared"] is False
    assert res["b_state"] == hi.B_TOO_FEW and res["other_weeks"] == 1

    frames["2026-01-19T00:00:00Z"] = week_frame("2026-01-19T00:00:00Z", [(1, 13, 77.7)], seed=3)
    levels = levels_of(frames)
    res = hi.b_for_episode(level=77.7, w=w, onset=onset, end=end, season="winter", levels_by_week=levels,
                           week_seasons=seasons_of(levels))
    assert res["b_cleared"] is True
    assert res["b_state"] == hi.B_OK and res["other_weeks"] == 2
    # an episode that crosses into the next week leaves both weeks out
    assert hi.weeks_touched(pd.Timestamp("2026-01-11T22:00:00Z"), pd.Timestamp("2026-01-12T02:00:00Z")) == {
        pd.Timestamp("2026-01-05T00:00:00Z"), pd.Timestamp("2026-01-12T00:00:00Z")}


def test_rest_levels_are_per_season() -> None:
    w = PARAMS["dwell_width"]
    frames = {
        "2026-01-05T00:00:00Z": week_frame("2026-01-05T00:00:00Z", [], seed=4),
        "2026-01-12T00:00:00Z": week_frame("2026-01-12T00:00:00Z", [], seed=5),
        "2026-07-06T00:00:00Z": week_frame("2026-07-06T00:00:00Z", [(2, 1, 66.6)], seed=6),
        "2026-07-13T00:00:00Z": week_frame("2026-07-13T00:00:00Z", [(4, 13, 66.6)], seed=7),
    }
    levels = levels_of(frames)
    ws = seasons_of(levels)
    assert sorted(ws.values()) == ["summer", "summer", "winter", "winter"]
    winter_onset = pd.Timestamp("2026-01-21T01:00:00Z")
    assert hi.season_of(winter_onset, config.DEFAULT_SEASON_MAP) == "winter"
    res = hi.b_for_episode(level=66.6, w=w, onset=winter_onset, end=winter_onset + pd.Timedelta(hours=3),
                           season="winter", levels_by_week=levels, week_seasons=ws)
    assert res["b_cleared"] is False and res["b_state"] == hi.B_OK
    summer_onset = pd.Timestamp("2026-07-22T01:00:00Z")
    res = hi.b_for_episode(level=66.6, w=w, onset=summer_onset, end=summer_onset + pd.Timedelta(hours=3),
                           season=hi.season_of(summer_onset, config.DEFAULT_SEASON_MAP), levels_by_week=levels,
                           week_seasons=ws)
    assert res["b_cleared"] is True


def test_read_of_b_ignores_the_list_cut_and_the_cut_count_is_beside_it(monkeypatch: pytest.MonkeyPatch) -> None:
    w = PARAMS["dwell_width"]
    cap = st.SITE_DETECTOR_EVIDENCE_MAX_LIST
    others = [50.0 + 2.0 * k for k in range(1, cap + 2)]      # cap + 1 levels, each in three weeks
    target = 50.0                                             # in two weeks only: the least frequent, cut first

    def flats(levels: list[float]) -> list[tuple[int, int, float]]:
        return [(k % 7, 1 + 12 * (k // 7), lv) for k, lv in enumerate(levels)]

    frames = {
        "2026-01-05T00:00:00Z": week_frame("2026-01-05T00:00:00Z", flats([target, *others]), seed=8),
        "2026-01-12T00:00:00Z": week_frame("2026-01-12T00:00:00Z", flats([target, *others]), seed=9),
        "2026-01-19T00:00:00Z": week_frame("2026-01-19T00:00:00Z", flats(others), seed=10),
    }
    levels = levels_of(frames)
    per_week = list(levels.values())
    uncut = hi.season_rest_levels(per_week, w)
    with_cut = hi.season_rest_levels(per_week, w, cut=True)
    assert len(uncut) == len(others) + 1 > cap
    assert len(with_cut) == cap
    assert st.SITE_DETECTOR_EVIDENCE_MAX_LIST == cap

    onset = pd.Timestamp("2026-01-28T01:00:00Z")
    res = hi.b_for_episode(level=target, w=w, onset=onset, end=onset + pd.Timedelta(hours=3), season="winter",
                           levels_by_week=levels, week_seasons=seasons_of(levels))
    assert res["b_cleared"] is True
    assert res["b_cleared_with_cut"] is False
    assert st.SITE_DETECTOR_EVIDENCE_MAX_LIST == cap

    seen: list[int] = []

    def boom(levels_by_week, width):
        seen.append(st.SITE_DETECTOR_EVIDENCE_MAX_LIST)
        raise RuntimeError("boom")

    monkeypatch.setattr(st, "_dwell_values", boom)
    with pytest.raises(RuntimeError, match="boom"):
        hi.season_rest_levels(per_week, w)
    assert seen and seen[0] > len(uncut)
    assert st.SITE_DETECTOR_EVIDENCE_MAX_LIST == cap


def test_c_counts_only_earlier_episodes_at_the_same_level() -> None:
    day = pd.Timedelta(days=1)
    t0 = pd.Timestamp("2026-01-05T01:00:00Z")
    spans = [(t0 + i * day, t0 + i * day + pd.Timedelta(hours=3)) for i in range(4)]
    levels = [80.0, 80.04, 80.0, 81.0]
    w = 0.05
    assert [hi.earlier_same_level(i, levels, spans, w) for i in range(4)] == [0, 1, 2, 0]
    # an episode still running at this onset has not ended before it
    overlapping = spans + [(spans[2][0] - pd.Timedelta(hours=1), spans[3][0] + pd.Timedelta(hours=1))]
    lv = levels + [80.0]
    assert hi.earlier_same_level(3, [80.0, 80.0, 80.0, 80.0, 80.0], overlapping, w) == 3
    assert hi.earlier_same_level(2, lv, overlapping, w) == 2
    # same_level_all counts before and after (the reference's S3 count)
    assert [hi.same_level_all(i, levels, w) for i in range(4)] == [2, 2, 2, 0]
    assert hi.C_MIN_EARLIER == 2


def test_distance_table_bins_by_verdict_and_holds_no_per_episode_distance(humidity_runs) -> None:
    assert hi.DISTANCE_BIN_EDGES == (1, 2, 4, 8, 16)
    levels = [99.5, 99.0, 98.0, 97.0, 84.0, 50.0, 101.0, 93.0]
    verdicts = ["false", "false", "true", "unclear", "false", "true", "false", "false"]
    table = hi.distance_table(levels, verdicts, 1.0)
    assert hi.saturation_level() == config.SITE_SATURATION_REST_LEVELS["relative_humidity"][0]
    assert set(table) == set(hi.VERDICTS)
    assert table["false"] == {"up_to_1": 3, "1_to_2": 0, "2_to_4": 0, "4_to_8": 1, "8_to_16": 1, "above_16": 0}
    assert table["true"] == {"up_to_1": 0, "1_to_2": 1, "2_to_4": 0, "4_to_8": 0, "8_to_16": 0, "above_16": 1}
    assert table["unclear"] == {"up_to_1": 0, "1_to_2": 0, "2_to_4": 1, "4_to_8": 0, "8_to_16": 0, "above_16": 0}
    assert sum(sum(r.values()) for r in table.values()) == len(levels)

    report = humidity_runs["limits"]["report"]
    assert sum(sum(r.values()) for r in report["distance_table"].values()) == report["counts"]["total"] > 0
    for row in report["episodes"]:
        assert set(row) == set(hi.ROW_KEYS)
        assert not any("distance" in k or "bin" in k for k in row)


def test_line_met_needs_separated_wilson_intervals() -> None:
    ln = hi.line(100, 136, 0, 8, 3)
    assert ln["false_interval"] == [round(x, 6) for x in wilson_interval(100, 136)]
    assert ln["true_interval"] == [round(x, 6) for x in wilson_interval(0, 8)]
    assert ln["false_interval"][0] > ln["true_interval"][1]
    assert ln["word"] == hi.WORD_MET
    assert (ln["f"], ln["n_false"], ln["t"], ln["n_true"], ln["cleared_unclear"]) == (100, 136, 0, 8, 3)


def test_line_not_met_when_intervals_overlap() -> None:
    ln = hi.line(30, 136, 1, 8, 0)
    assert 30 / 136 > 1 / 8                                  # the point shares alone would say met
    assert ln["false_interval"][0] <= ln["true_interval"][1]
    assert ln["word"] == hi.WORD_NOT_MET
    assert ln["reason"] is None


def test_line_not_met_with_an_empty_side() -> None:
    ln = hi.line(5, 10, 0, 0, 0)
    assert ln["word"] == hi.WORD_NOT_MET and "no true episode" in ln["reason"]
    ln = hi.line(0, 0, 0, 8, 0)
    assert ln["word"] == hi.WORD_NOT_MET and "no false episode" in ln["reason"]


def test_humidity_channel_is_selected_by_inventory_quantity() -> None:
    rows = [
        {"detector_id": "stuck_tolerant", "binding_key": "rh_probe", "channels": ["rh_probe"]},
        {"detector_id": "stuck_tolerant", "binding_key": "humidity_x", "channels": ["humidity_x"]},
        {"detector_id": "pair_air_canopy", "binding_key": "a|rh_probe", "channels": ["a", "rh_probe"]},
    ]
    channels = [
        {"channel_key": "rh_probe", "quantity": "relative_humidity"},
        {"channel_key": "humidity_x", "quantity": "humidity_deficit"},
        {"channel_key": "a", "quantity": "air_temperature"},
    ]
    found = hi.humidity_bindings(rows, channels)
    assert [r["binding_key"] for r in found] == ["rh_probe"]
    assert hi.humidity_bindings(rows, [c for c in channels if c["channel_key"] != "rh_probe"]) == []


# ---------------------------------------------------------------------------
# PART 3: the runner on the synthetic file
# ---------------------------------------------------------------------------


def _variant_csv(path: Path) -> tuple[Path, list[float]]:
    """``_synthetic_csv`` plus flat stretches on the relative-humidity column in the last week (never calibrated)."""
    _synthetic_csv(path)
    frame = read_raw_csv(path)
    t = timestamps(frame)
    last = pd.Timestamp(t.max())
    monday = (last - pd.Timedelta(days=last.weekday())).normalize()
    for day, hour, level in FLATS:
        a = monday + pd.Timedelta(days=day, hours=hour)
        frame.loc[((t >= a) & (t < a + pd.Timedelta(hours=FLAT_HOURS))).to_numpy(), RH_COL] = level
    write_raw_csv(frame, path)
    return path, sorted({lv for _, _, lv in FLATS})


def _reference(source: Path) -> dict:
    """A recheck of arm full made from the same synthetic file with REAL-1's and the recheck's own code."""
    doc = default_operational_config()
    full = rr.config_arms(doc)["full"]
    report, facts = rrun.run_arm(source, {"arm": "full"}, full)
    meta = {"commit": "synthetic", "config_source": "code default", "tenant": {"sha256": real1.file_sha256(source)},
            "document": {"day_window": doc["day_window"], "season_map": doc["season_map"]}}
    return rr.build_recheck_report(meta=meta, before_report=report, arm_reports={"full": report},
                                   arm_facts={"full": facts}, arm_documents={"full": full})


def _rh_episodes(recheck: dict) -> list[dict]:
    return [e for e in recheck["arms"]["full"]["episodes"]
            if e["detector"] == rdc.STUCK_ID and e["binding_key"] == "humidity"]


def _run(mp: pytest.MonkeyPatch, out: Path, source: Path, recheck: Path, limits: Path | None) -> int:
    for name in ENV_UNSET:
        mp.delenv(name, raising=False)
    if limits is not None:
        mp.setenv(hi.LIMITS_ENV, str(limits))
    return run_mod.main(["--out", str(out), "--recheck", str(recheck)], source=source)


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory: pytest.TempPathFactory) -> dict:
    d = tmp_path_factory.mktemp("humidity_ideas")
    source, flat_levels = _variant_csv(d / "synthetic.csv")
    recheck = _reference(source)
    path = d / "recheck.json"
    path.write_text(json.dumps(recheck), encoding="utf-8")
    hum = {"day": list(DAY_BAND), "night": list(NIGHT_BAND)}
    limits = write_limits(d / "limits.json", limits_doc(humidity=hum, confirmed_by_grower=True))
    # every episode level of the synthetic run, by the level rule, from the file itself
    frame = read_raw_csv(source)
    series = pd.Series(frame[RH_COL].to_numpy(dtype=float), index=pd.DatetimeIndex(timestamps(frame)))
    ep_levels = [hi.episode_level(series, e["onset"], e["end"]) for e in _rh_episodes(recheck)]
    return {"dir": d, "source": source, "recheck_path": path, "recheck": recheck, "limits": limits,
            "flat_levels": flat_levels, "episode_levels": ep_levels}


@pytest.fixture(scope="module")
def humidity_runs(synthetic: dict) -> Iterator[dict]:
    out: dict = {}
    with pytest.MonkeyPatch.context() as mp:
        for name, limits in (("no_limits", None), ("limits", synthetic["limits"])):
            path = synthetic["dir"] / name / "humidity_ideas_report.json"
            try:
                code = _run(mp, path, synthetic["source"], synthetic["recheck_path"], limits)
            except Exception as exc:  # noqa: BLE001 - recorded, so each test fails on its own assertion
                code = repr(exc)
            out[name] = {"code": code, "path": path,
                         "report": json.loads(path.read_text()) if path.exists() else None,
                         "md": path.with_suffix(".md").read_text() if path.with_suffix(".md").exists() else None}
    yield out


def test_blocked_without_the_tenant_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture) -> None:
    for name in ENV_UNSET:
        monkeypatch.delenv(name, raising=False)
    out = tmp_path / "r.json"
    assert run_mod.main(["--out", str(out)]) == 3
    assert "blocked: PASS1_TENANT_CSV is unset or names no file" in capsys.readouterr().err
    monkeypatch.setenv(run_mod.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert run_mod.main(["--out", str(out)]) == 3
    # a file whose hash is not the committed recheck's
    other = tmp_path / "other.csv"
    other.write_text("Timestamp;x\n01.01.2026 00:00;1\n")
    monkeypatch.setenv(run_mod.TENANT_ENV, str(other))
    assert run_mod.main(["--out", str(out)]) == 3
    assert "differs from the recheck's" in capsys.readouterr().err
    monkeypatch.setenv(run_mod.FORCE_OFF_ENV, "all")
    assert run_mod.main(["--out", str(out)], source=other) == 3
    assert not out.exists()


def test_blocked_when_the_episodes_differ_from_the_recheck(synthetic: dict, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch,
                                                           capsys: pytest.CaptureFixture) -> None:
    recheck = copy.deepcopy(synthetic["recheck"])
    eps = _rh_episodes(recheck)
    assert eps
    eps[0]["onset"] = (rdc.utc(eps[0]["onset"]) + pd.Timedelta(minutes=5)).isoformat()
    path = tmp_path / "moved.json"
    path.write_text(json.dumps(recheck))
    out = tmp_path / "out" / "r.json"
    assert _run(monkeypatch, out, synthetic["source"], path, None) == 3
    err = capsys.readouterr().err
    assert "blocked: " in err and "(i) episodes equal False" in err and "1 only in the run" in err
    assert not out.exists() and not out.with_suffix(".md").exists()


def test_blocked_when_same_level_counts_differ(synthetic: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture) -> None:
    recheck = copy.deepcopy(synthetic["recheck"])
    eps = _rh_episodes(recheck)
    eps[-1]["measures"]["same_level_episodes"] += 1
    path = tmp_path / "same.json"
    path.write_text(json.dumps(recheck))
    out = tmp_path / "out" / "r.json"
    assert _run(monkeypatch, out, synthetic["source"], path, None) == 3
    err = capsys.readouterr().err
    assert "(i) episodes equal True" in err and "(ii) same-level counts equal False" in err and "1 differ" in err
    assert not out.exists()


def test_run_end_to_end_on_the_synthetic_file(synthetic: dict, humidity_runs: dict) -> None:
    ref = sorted((e["onset"], e["end"], e["verdict"], e["rule"]) for e in _rh_episodes(synthetic["recheck"]))
    assert ref, "the synthetic file must give at least one relative-humidity stuck_tolerant episode"
    for name in ("no_limits", "limits"):
        run = humidity_runs[name]
        assert run["code"] == 0, name
        report = run["report"]
        assert report is not None and run["md"] is not None
        assert tuple(report) == hi.REPORT_KEYS
        assert report["meta"]["channel"] == {"key": "humidity", "quantity": "relative_humidity"}
        assert report["meta"]["arm"] == "full"
        assert report["meta"]["tenant"]["sha256"] == real1.file_sha256(synthetic["source"])
        assert report["meta"]["constants"] == {"C_MIN_EARLIER": 2, "DISTANCE_BIN_EDGES": [1, 2, 4, 8, 16]}
        got = sorted((r["onset"], r["end"], r["verdict"], r["rule"]) for r in report["episodes"])
        assert got == ref
        assert report["reproduction"]["episodes_equal"] is True and report["reproduction"]["same_level_equal"] is True
        assert report["counts"]["total"] == len(ref)
        winter = next(s for s in report["seasons"] if s["season"] == "winter")
        assert winter["clean_weeks"] > 0 and winter["episodes"] == len(ref)
        for idea in ("B", "C"):
            assert isinstance(report["lines"][idea]["f"], int)
    assert real1._upload.__name__ == "_upload" and real1._read_tables.__name__ == "_read_tables"
    # with limits every row has a word of column A; the two edges of the test's band are found
    rows = humidity_runs["limits"]["report"]["episodes"]
    assert {r["a_position"] for r in rows} <= {hi.AT_LOWER, hi.AT_UPPER, hi.INSIDE, hi.OUTSIDE}
    assert {r["regime"] for r in rows} <= {"day", "night"}
    assert humidity_runs["limits"]["report"]["lines"]["A"]["word"] in (hi.WORD_MET, hi.WORD_NOT_MET)


def test_no_code_default_becomes_a_limit(humidity_runs: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(hi.LIMITS_ENV, raising=False)
    assert hi.limits_status(hi.load_limits(None)) == ("missing", hi.NO_FILE)
    run = humidity_runs["no_limits"]
    assert run["code"] == 0
    report = run["report"]
    assert report["limits"]["status"] == "missing" and report["limits"]["reason"] == hi.NO_FILE
    rows = report["episodes"]
    assert rows and all(r["a_position"] == hi.LIMITS_MISSING for r in rows)
    a = report["lines"]["A"]
    assert a["word"] == hi.WORD_NOT_READABLE and a["f"] is None and a["t"] is None
    assert hi.NO_FILE in a["reason"]
    assert report["beside_the_lines"]["at_edge_any_regime"] is None
    for idea in ("B", "C"):
        ln = report["lines"][idea]
        assert ln["word"] in (hi.WORD_MET, hi.WORD_NOT_MET)
        assert isinstance(ln["f"], int) and isinstance(ln["t"], int)
        assert ln["n_false"] == report["counts"]["false"]


def _numbers(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _json_numbers(obj) -> list[float]:
    if isinstance(obj, bool) or obj is None:
        return []
    if isinstance(obj, (int, float)):
        return [float(obj)]
    if isinstance(obj, str):
        return _numbers(obj)
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _numbers(str(k)) + _json_numbers(v)]
    if isinstance(obj, list):
        return [x for v in obj for x in _json_numbers(v)]
    return []


def test_report_holds_no_level_and_no_limit_value(synthetic: dict, humidity_runs: dict) -> None:
    secret = [*DAY_BAND, *NIGHT_BAND, *synthetic["flat_levels"], *synthetic["episode_levels"]]
    assert synthetic["episode_levels"] and all(not float(x).is_integer() for x in secret)
    for name in ("no_limits", "limits"):
        run = humidity_runs[name]
        assert run["code"] == 0
        assert hi.forbidden_keys(run["report"]) == []
        found = [x for x in _json_numbers(run["report"]) + _numbers(run["md"])
                 if any(math.isclose(x, s, abs_tol=1e-9) for s in secret)]
        assert found == [], name
    block = humidity_runs["limits"]["report"]["limits"]
    assert block["day_low_present"] and block["day_high_present"] and block["night_low_present"]
    assert block["status"] == "given"


def test_runner_raises_on_a_forbidden_key(tmp_path: Path) -> None:
    for key in sorted(hi.EXTRA_FORBIDDEN_KEYS | rr.FORBIDDEN_KEYS):
        report = {"meta": {}, "limits": {"status": "given", key: 61.25}}
        out = tmp_path / f"{key}.json"
        with pytest.raises(RuntimeError, match="would hold"):
            run_mod.write_report(report, out)
        assert not out.exists()
    assert hi.forbidden_keys({"a": [{"limits": {"low": 1}}]}) == ["$.a[0].limits.low"]


def test_markdown_starts_with_the_three_lines(humidity_runs: dict) -> None:
    for name in ("no_limits", "limits"):
        report, md = humidity_runs[name]["report"], humidity_runs[name]["md"]
        first = md.splitlines()[:3]
        for idea, text in zip(hi.IDEAS, first):
            ln = report["lines"][idea]
            assert text.startswith(f"{idea}: "), text
            if ln["word"] == hi.WORD_NOT_READABLE:
                assert text.startswith(f"{idea}: {hi.WORD_NOT_READABLE} (limits missing: ")
            else:
                assert f"unclear cleared {ln['cleared_unclear']}: {ln['word']}" in text
                assert f"f = {ln['f']} of {ln['n_false']} false" in text
                assert f"t = {ln['t']} of {ln['n_true']} true" in text
                assert f"[{ln['false_interval'][0]:.3f}, {ln['false_interval'][1]:.3f}]" in text
        assert "circular" in first[2]


def test_markdown_says_limits_missing_in_words(humidity_runs: dict) -> None:
    md = humidity_runs["no_limits"]["md"].splitlines()
    missing = [x for x in md if x.startswith("LIMITS MISSING:")]
    assert missing == [f"LIMITS MISSING: {hi.NO_FILE}."]
    after = md[md.index(missing[0]) + 1]
    assert after == "Column A was not computed and no limit was assumed."
    assert md[0].startswith(f"A: {hi.WORD_NOT_READABLE}")
    assert not any(x.startswith("LIMITS MISSING:") for x in humidity_runs["limits"]["md"].splitlines())


def test_check_passes_on_a_fresh_report(humidity_runs: dict, capsys: pytest.CaptureFixture) -> None:
    for name in ("no_limits", "limits"):
        assert run_mod.main(["--check", str(humidity_runs[name]["path"])]) == 0, capsys.readouterr().out


def _edited(tmp_path: Path, report: dict, name: str, edit) -> Path:
    r = copy.deepcopy(report)
    edit(r)
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(r))
    return path


def test_check_fails_when_a_count_a_word_or_a_position_is_edited(humidity_runs: dict, tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture) -> None:
    given = humidity_runs["limits"]["report"]
    missing = humidity_runs["no_limits"]["report"]

    def count(r):
        r["counts"]["false"] += 1

    def word(r):
        r["lines"]["B"]["word"] = hi.WORD_MET if r["lines"]["B"]["word"] == hi.WORD_NOT_MET else hi.WORD_NOT_MET

    def f_value(r):
        r["lines"]["C"]["f"] += 1

    def interval(r):
        r["lines"]["C"]["false_interval"] = [0.0, 1.0]

    def position_given(r):
        row = r["episodes"][0]
        row["a_position"] = hi.INSIDE if row["a_position"] in hi.EDGE_WORDS else hi.AT_UPPER

    def position_missing(r):
        r["episodes"][0]["a_position"] = hi.AT_UPPER

    def a_readable(r):
        r["lines"]["A"]["word"] = hi.WORD_NOT_MET

    def extra_key(r):
        r["limits"]["high"] = 83.75

    cases = [(given, "count", count), (given, "word", word), (given, "f", f_value), (given, "interval", interval),
             (given, "position", position_given), (missing, "position_missing", position_missing),
             (missing, "a_readable", a_readable), (given, "extra_key", extra_key)]
    for report, name, edit in cases:
        path = _edited(tmp_path, report, name, edit)
        assert run_mod.main(["--check", str(path)]) == 1, name
        assert capsys.readouterr().out.strip(), name
