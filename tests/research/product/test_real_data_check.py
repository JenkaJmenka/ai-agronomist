"""REAL-1 on synthetic data only: readers, measures, rules, old flags, report, run path. No tenant file."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import cold_run_upload as upload_mod
from src.api.services import site_detection_runner as runner_mod
from src.db.models import Base, SiteDetectorEpisode
from tests.research.injection.conftest import RH_COL, TEMP_COL
from tests.research.injection.corpus import timestamps, write_raw_csv
from tests.research.product import real_data_check as rdc
from tests.research.product import run_real_data_check as run_mod
from tests.research.product import site_run_detector as srd
from tests.research.product.conftest import PIPE_COL, PLANT_COL, product_frame

UTC = dt.timezone.utc
T0 = pd.Timestamp("2026-03-02T00:00:00Z")   # a Monday
CADENCE = 300.0


def ts(day: float, hour: float = 0.0) -> pd.Timestamp:
    return T0 + pd.Timedelta(days=day) + pd.Timedelta(hours=hour)


def index(days: int) -> pd.DatetimeIndex:
    return pd.date_range(T0, T0 + pd.Timedelta(days=days) - pd.Timedelta(seconds=CADENCE), freq="5min", tz="UTC")


def daily(idx: pd.DatetimeIndex, *, base: float, amp: float, noise: float, seed: int) -> pd.Series:
    rng = np.random.default_rng(seed)
    hour = idx.hour + idx.minute / 60.0
    return pd.Series(base + amp * np.sin(2 * np.pi * (hour - 6.0) / 24.0) + rng.normal(0, noise, len(idx)), index=idx)


# ---------------------------------------------------------------------------
# reader
# ---------------------------------------------------------------------------


def test_site_episodes_lists_exactly_the_two_detector_ids(tmp_path: Path) -> None:
    async def go() -> list[dict]:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'e.sqlite'}")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with sessions() as db:
                common = {"tenant_id": "t", "greenhouse_id": "g", "trigger": "upload"}
                db.add_all([
                    SiteDetectorEpisode(**common, detector_id="stuck_tolerant", binding_key="humidity",
                                        channel="humidity", channels=["humidity"], mode="shadow",
                                        onset_ts=ts(1, 2).to_pydatetime(), detected_ts=ts(1, 4).to_pydatetime(),
                                        end_ts=ts(1, 6).to_pydatetime(), is_ongoing=False,
                                        evidence={"min_hours": 2.0}),
                    SiteDetectorEpisode(**common, detector_id="pair_air_canopy", binding_key="temperature|plant",
                                        channel="temperature", channels=["temperature", "plant"], mode="alert",
                                        onset_ts=ts(2, 10).to_pydatetime(), detected_ts=ts(2, 11).to_pydatetime(),
                                        end_ts=None, is_ongoing=True, evidence={"k": 3.0}),
                    SiteDetectorEpisode(**common, detector_id="pair_redundant", binding_key="a|b", channel="a",
                                        channels=["a", "b"], mode="shadow", onset_ts=ts(3).to_pydatetime(),
                                        is_ongoing=False),
                ])
                await db.commit()
            async with sessions() as db:
                return await rdc.read_site_episodes(db, tenant_id="t", greenhouse_id="g")
        finally:
            await engine.dispose()

    rows = asyncio.run(go())
    assert [r["detector_id"] for r in rows] == ["pair_air_canopy", "stuck_tolerant"]
    pair, stuck = rows
    assert stuck == {
        "detector_id": "stuck_tolerant", "binding_key": "humidity", "channel": "humidity", "channels": ["humidity"],
        "mode": "shadow", "onset_ts": ts(1, 2), "detected_ts": ts(1, 4), "end_ts": ts(1, 6), "is_ongoing": False,
        "evidence": {"min_hours": 2.0},
    }
    assert pair["channels"] == ["temperature", "plant"] and pair["mode"] == "alert"
    assert pair["is_ongoing"] is True and pair["end_ts"] is None and pair["evidence"] == {"k": 3.0}


# ---------------------------------------------------------------------------
# reference windows and measures
# ---------------------------------------------------------------------------


def test_reference_windows_keep_clock_hours_and_skip_other_episodes() -> None:
    idx = index(20)
    start, end = ts(10, 6), ts(10, 6) + pd.Timedelta(hours=30)
    assert rdc.window_step_days(start, end) == 2
    assert rdc.window_step_days(ts(1), ts(1, 24)) == 1

    full = rdc.reference_windows(start, end, sample_times=idx, cadence_seconds=CADENCE,
                                 file_start=idx[0], file_end=idx[-1])
    shifts = sorted(int((ws - start) / pd.Timedelta(days=1)) for ws, _ in full)
    # +-2j days; -12 starts before the file, +10 ends after it.
    assert shifts == [-10, -8, -6, -4, -2, 2, 4, 6, 8]
    assert all(ws.hour == start.hour and ws.minute == start.minute and we - ws == end - start for ws, we in full)

    other = [(ts(12, 12), ts(12, 13))]                    # another episode of the binding inside the +2 window
    sparse = idx[~((idx >= ts(6, 6)) & (idx <= ts(7, 12)) & (idx.minute != 0))]  # -4 window: 1 sample per hour
    kept = rdc.reference_windows(start, end, sample_times=sparse, cadence_seconds=CADENCE,
                                 file_start=idx[0], file_end=idx[-1], other_spans=other)
    shifts = sorted(int((ws - start) / pd.Timedelta(days=1)) for ws, _ in kept)
    assert shifts == [-10, -8, -6, -2, 4, 6, 8]


def _stuck_params() -> dict:
    return {"noise_floor": 0.1, "tolerance": 0.2, "dwell_width": 0.05, "cadence_seconds": CADENCE, "usable": True}


def test_stuck_measures_tell_a_frozen_span_from_a_quiet_night() -> None:
    idx = index(21)
    s = daily(idx, base=20.0, amp=5.0, noise=0.05, seed=1)
    night = (idx.hour < 4)
    s[night] = 15.0 + np.random.default_rng(2).normal(0, 0.05, int(night.sum()))   # as flat every night
    frozen = (idx >= ts(10, 13)) & (idx <= ts(10, 17))
    s[frozen] = 22.0
    common = {"params": _stuck_params(), "others": {}, "calibrated_from": ts(0), "calibrated_to": ts(7),
              "file_start": idx[0], "file_end": idx[-1]}

    afternoon = rdc.stuck_measures(start=ts(10, 13), end=ts(10, 17), ongoing=False, series=s,
                                   other_spans=[(ts(12, 0), ts(12, 3.9))], **common)
    assert afternoon["flat_ratio"] is not None and afternoon["flat_ratio"] <= 0.25
    assert afternoon["spread"] == 0.0 and afternoon["distinct_values"] == 1
    assert afternoon["ref_windows"] == 14 and afternoon["level_position"] == "inside"
    assert afternoon["coverage"] == pytest.approx(1.0)
    assert afternoon["exit_jump_ratio"] is not None and afternoon["exit_jump_ratio"] > 1.0
    assert afternoon["onset_in_calibration_week"] is False
    assert rdc.classify_stuck(afternoon)[:2] == ("true", "S6")

    quiet = rdc.stuck_measures(start=ts(12, 0), end=ts(12, 3.9), ongoing=False, series=s,
                               other_spans=[(ts(10, 13), ts(10, 17))], **common)
    assert quiet["flat_ratio"] is not None and quiet["flat_ratio"] >= 0.5
    assert rdc.classify_stuck(quiet)[:2] == ("false", "S2")
    for m in (afternoon, quiet):
        assert set(m) == set(rdc.STUCK_MEASURES)


def _stuck_base() -> dict:
    return {"coverage": 0.9, "flat_ratio": 0.1, "same_level_episodes": 0, "level_position": "inside",
            "other_channels": 0, "other_channels_flat": 0}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"coverage": 0.3}, ("unclear", "S1")),
        ({"flat_ratio": 0.6}, ("false", "S2")),
        ({"flat_ratio": 0.5}, ("false", "S2")),
        ({"flat_ratio": 0.3, "same_level_episodes": 2}, ("false", "S3")),
        ({"same_level_episodes": 3}, ("false", "S3")),        # flat_ratio 0.1: S3 before S6
        ({"level_position": "at_min"}, ("unclear", "S4")),
        ({"level_position": "zero", "flat_ratio": None}, ("unclear", "S4")),
        ({"flat_ratio": None}, ("unclear", "S5")),
        ({"flat_ratio": 0.25}, ("true", "S6")),
        ({"flat_ratio": 0.4}, ("unclear", "S7")),
        # two rules match, the earlier wins
        ({"coverage": 0.3, "flat_ratio": 0.9}, ("unclear", "S1")),
        ({"flat_ratio": 0.7, "same_level_episodes": 4, "level_position": "at_max"}, ("false", "S2")),
    ],
)
def test_classify_stuck_applies_the_rules_in_order(change: dict, expected: tuple) -> None:
    assert [r.id for r in rdc.STUCK_RULES] == ["S1", "S2", "S3", "S4", "S5", "S6", "S7"]
    assert rdc.classify_stuck({**_stuck_base(), **change})[:2] == expected


def test_classify_stuck_whole_site_reason() -> None:
    verdict, rule, reason = rdc.classify_stuck({**_stuck_base(), "other_channels": 3, "other_channels_flat": 3})
    assert (verdict, rule) == ("true", "S6") and "whole site flat" in reason
    assert "whole site" not in rdc.classify_stuck({**_stuck_base(), "other_channels": 3, "other_channels_flat": 2})[2]


def test_pair_measures_give_the_excess_over_the_usual_gap() -> None:
    idx = index(21)
    air = daily(idx, base=20.0, amp=5.0, noise=0.05, seed=4)
    canopy = air - 1.0 + pd.Series(np.random.default_rng(5).normal(0, 0.05, len(idx)), index=idx)
    offset_span = (ts(10, 8), ts(10, 14))
    canopy[(idx >= offset_span[0]) & (idx <= offset_span[1])] += 3.0
    common = {"air": air, "canopy": canopy, "cadence_seconds": CADENCE, "air_edge_width": None,
              "canopy_edge_width": None, "stuck_spans": [],
              "evidence": {"share_beyond_k": 0.9, "k": 3.0, "window_minutes": 60.0, "residual_mean": 2.0,
                           "clean_band": {"median": -1.0}},
              "file_start": idx[0], "file_end": idx[-1]}

    hit = rdc.pair_measures(start=offset_span[0], end=offset_span[1], other_spans=[], **common)
    assert hit["excess"] == pytest.approx(3.0, abs=0.05)
    assert hit["excess_in_ref_sd"] is not None and hit["excess_in_ref_sd"] > 10
    assert hit["canopy_shift"] == pytest.approx(3.0, abs=0.1) and abs(hit["air_shift"]) < 0.1
    assert hit["ref_windows"] == 14 and hit["coverage"] == pytest.approx(1.0)
    assert (hit["share_beyond_k"], hit["k"], hit["window_minutes"]) == (0.9, 3.0, 60.0)
    assert rdc.classify_pair(hit)[:2] == ("true", "P4") and "canopy probe moved" in rdc.classify_pair(hit)[2]

    calm = rdc.pair_measures(start=ts(12, 8), end=ts(12, 14), other_spans=[offset_span], **common)
    assert abs(calm["excess"]) < 0.05
    assert calm["ref_windows"] == 13                       # the window on the offset day is skipped
    assert set(hit) == set(calm) == set(rdc.PAIR_MEASURES)


def _pair_base() -> dict:
    return {"coverage": 0.9, "air_coverage": 0.9, "canopy_coverage": 0.9, "excess_in_ref_sd": 4.0, "excess": 1.5,
            "air_shift": 0.1, "canopy_shift": 1.4}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"coverage": 0.3, "canopy_coverage": 0.3}, ("unclear", "P1")),
        ({"excess_in_ref_sd": None}, ("unclear", "P2")),
        ({"excess_in_ref_sd": 1.5}, ("false", "P3")),
        ({"excess_in_ref_sd": -2.0}, ("false", "P3")),
        ({"excess_in_ref_sd": 4.0}, ("true", "P4")),
        ({"excess_in_ref_sd": -3.0}, ("true", "P4")),
        ({"excess_in_ref_sd": 2.5}, ("unclear", "P5")),
        ({"coverage": 0.2, "excess_in_ref_sd": None}, ("unclear", "P1")),
    ],
)
def test_classify_pair_applies_the_rules_in_order(change: dict, expected: tuple) -> None:
    assert [r.id for r in rdc.PAIR_RULES] == ["P1", "P2", "P3", "P4", "P5"]
    assert rdc.classify_pair({**_pair_base(), **change})[:2] == expected


def test_classify_pair_reasons_name_the_channel_and_the_probe() -> None:
    assert "canopy channel missing" in rdc.classify_pair({**_pair_base(), "coverage": 0.3, "canopy_coverage": 0.3})[2]
    reason = rdc.classify_pair({**_pair_base(), "air_flat": True, "overlaps_stuck_tolerant": True}, "°C")[2]
    assert "+1.50 °C" in reason and "canopy probe moved" in reason
    assert "air probe flat" in reason and "overlaps a stuck episode" in reason


# ---------------------------------------------------------------------------
# old detectors
# ---------------------------------------------------------------------------


def test_old_flags_in_span_near_and_missed() -> None:
    start, end = ts(5, 10), ts(5, 14)
    mapping = {"a": "a", "b": "b"}

    def point(label: str, col: str, t: pd.Timestamp) -> dict:
        return {"label": label, "column": col, "start": t, "end": t}

    alerts = [
        point("statistical", "a", ts(5, 12)),                                      # in span
        point("noise", "a", end + pd.Timedelta(hours=3)),                         # near
        point("spike_mad", "a", end + pd.Timedelta(hours=7)),                     # nowhere
        point("statistical", "b", ts(5, 11)),                                      # other channel in span
        {"label": "episode:stuck_fault", "column": "a", "start": ts(5, 2), "end": ts(5, 10, )},  # span touching onset
        point("statistical", "unmapped", ts(5, 12)),                               # unmapped: counted nowhere
    ]
    flags = rdc.old_flags(alerts, ["a"], start, end, mapping)
    assert flags == {"old_in_span": {"episode:stuck_fault": 1, "statistical": 1}, "old_near": {"noise": 1},
                     "old_any_channel_in_span": 1, "missed_by_old": False}

    none_in = rdc.old_flags(alerts[1:3] + alerts[3:4], ["a"], start, end, mapping)
    assert none_in["missed_by_old"] is True and none_in["old_in_span"] == {}
    assert none_in["old_near"] == {"noise": 1} and none_in["old_any_channel_in_span"] == 1

    before = rdc.old_flags([point("noise", "a", start - pd.Timedelta(hours=5.5))], ["a"], start, end, mapping)
    assert before["old_near"] == {"noise": 1}


def test_channel_mapping_is_exact_and_lists_the_rest() -> None:
    mapping, unmapped = rdc.channel_mapping(["temperature", "Temp (°C)", None, "humidity"], ["temperature", "humidity"])
    assert mapping == {"humidity": "humidity", "temperature": "temperature"} and unmapped == ["Temp (°C)"]


# ---------------------------------------------------------------------------
# report and Markdown
# ---------------------------------------------------------------------------


def _record(i: int, detector: str = rdc.STUCK_ID, verdict_measures: dict | None = None, hours: float = 3.0) -> dict:
    onset = ts(1) + pd.Timedelta(hours=7 * i)
    if detector == rdc.STUCK_ID:
        measures = {k: None for k in rdc.STUCK_MEASURES} | (verdict_measures or {**_stuck_base()})
        channels = ["humidity"]
    else:
        measures = {k: None for k in rdc.PAIR_MEASURES} | (verdict_measures or {**_pair_base()})
        channels = ["temperature", "measured_plant_temp"]
    return {
        "detector": detector, "binding_key": "|".join(channels), "channels": channels,
        "mode": "shadow" if detector == rdc.STUCK_ID else "alert", "onset": rdc.iso(onset),
        "detected": rdc.iso(onset), "end": rdc.iso(onset + pd.Timedelta(hours=hours)), "end_ts_stored": None,
        "ongoing": False, "duration_hours": hours, "measures": measures,
        "old_in_span": {"statistical": 2} if i % 2 else {}, "old_near": {}, "old_any_channel_in_span": 0,
        "missed_by_old": not i % 2,
    }


def _report(records: list[dict], notes: dict | None = None) -> dict:
    return rdc.build_report(
        meta={"d1_limits": list(rdc.D1_LIMITS)},
        bindings=[{"detector_id": rdc.STUCK_ID, "binding_key": "humidity", "channels": ["humidity"],
                   "state": "shadow", "state_reason": "shadow: budget not yet met", "clean_weeks_used": 8}],
        channels=[{"channel_key": "humidity", "unit": "%"}, {"channel_key": "temperature", "unit": "°C"}],
        mapping={}, unmapped=[], totals={}, episodes=records, notes=notes or {},
    )


def test_markdown_has_the_counts_and_one_line_per_episode() -> None:
    records = [_record(0), _record(1, verdict_measures={**_stuck_base(), "flat_ratio": 0.9}),
               _record(2, rdc.PAIR_ID), _record(3, rdc.PAIR_ID, {**_pair_base(), "excess_in_ref_sd": None})]
    note = {rdc.note_key(rdc.STUCK_ID, "humidity", records[1]["onset"]): "reads like a night rest"}
    report = _report(records, note)
    assert [(c["detector"], c["mode"], c["true"], c["false"], c["unclear"], c["total"]) for c in report["counts"]] == [
        ("stuck_tolerant", "alert", 0, 0, 0, 0), ("stuck_tolerant", "shadow", 1, 1, 0, 2),
        ("pair_air_canopy", "alert", 1, 0, 1, 2), ("pair_air_canopy", "shadow", 0, 0, 0, 0)]
    assert report["episodes"][1]["note"] == "reads like a night rest" and report["episodes"][1]["verdict"] == "false"

    md = rdc.render_markdown(report)
    lines = md.splitlines()
    assert lines[0] == "| detector | mode | true | false | unclear | total |"
    assert "| stuck_tolerant | shadow | 1 | 1 | 0 | 2 |" in lines
    assert any("humidity" in ln and "shadow: budget not yet met" in ln and "clean weeks used: 8" in ln for ln in lines)
    ep_lines = [ln for ln in lines if any(r["onset"] in ln for r in records)]
    assert len(ep_lines) == 4
    assert "missed" in ep_lines[0] and "statistical x2" in ep_lines[1] and "reads like a night rest" in ep_lines[1]
    assert "true (S6)" in ep_lines[0] and "unclear (P2)" in ep_lines[3]
    assert md.rstrip().endswith(rdc.D1_LIMITS[-1])
    assert all(limit in md for limit in rdc.D1_LIMITS)


def test_markdown_caps_at_100_episodes_and_says_so() -> None:
    records = [_record(i, hours=1.0 + i * 0.01) for i in range(130)]
    report = _report(records)
    md = rdc.render_markdown(report)
    lines = md.splitlines()
    ep_lines = [ln for ln in lines if ln.startswith("| stuck_tolerant | humidity |")]
    assert len(ep_lines) == 100
    shown = {r["onset"] for r in records[30:]}
    assert all(any(o in ln for o in shown) for ln in ep_lines)
    assert "The JSON holds 130 episodes; this table shows the 100 longest." in md
    assert "| channels | true | false | unclear | total |" in lines and "| humidity | 130 | 0 | 0 | 130 |" in lines
    assert len(report["episodes"]) == 130


def test_report_holds_no_channel_level() -> None:
    idx = index(21)
    frame = pd.DataFrame({"humidity": daily(idx, base=70, amp=10, noise=0.2, seed=7),
                          "temperature": daily(idx, base=20, amp=5, noise=0.05, seed=8)})
    frame["measured_plant_temp"] = frame["temperature"] - 1.0
    frame.loc[(idx >= ts(10, 13)) & (idx <= ts(10, 17)), "humidity"] = 64.0
    params = {**_stuck_params(), "dwell_values": [64.0], "clean_spread_quantiles": {"q01": 0.1}, "min_hours": 2.0}
    detector_rows = [
        {"detector_id": rdc.STUCK_ID, "binding_key": "humidity", "channels": ["humidity"], "state": "shadow",
         "state_reason": "x", "params": params, "calibrated_from": ts(0), "calibrated_to": ts(7), "clean_weeks_used": 4},
        {"detector_id": rdc.PAIR_ID, "binding_key": "temperature|measured_plant_temp",
         "channels": ["temperature", "measured_plant_temp"], "state": "alerting", "state_reason": None,
         "params": {"usable": True, "k": 3.0, "window_minutes": 60.0, "hour_scale": {"centre": {"0": 1.0}},
                    "residual_robust_std": 0.1}, "calibrated_from": ts(0), "calibrated_to": ts(7), "clean_weeks_used": 4},
    ]
    episodes = [
        {"detector_id": rdc.STUCK_ID, "binding_key": "humidity", "channel": "humidity", "channels": ["humidity"],
         "mode": "shadow", "onset_ts": ts(10, 13), "detected_ts": ts(10, 15), "end_ts": ts(10, 17), "is_ongoing": False,
         "evidence": {"frozen_level": 64.0, "tolerance": 0.2, "spread": 0.0, "clean_spread_quantiles": {"q01": 0.1}}},
        {"detector_id": rdc.PAIR_ID, "binding_key": "temperature|measured_plant_temp", "channel": "temperature",
         "channels": ["temperature", "measured_plant_temp"], "mode": "alert", "onset_ts": ts(15, 8), "detected_ts": ts(15, 9),
         "end_ts": None, "is_ongoing": True,
         "evidence": {"residual_mean": -1.0, "clean_band": {"median": -1.0, "scale": 0.1}, "share_beyond_k": 0.8,
                      "k": 3.0, "window_minutes": 60.0}},
    ]
    records = rdc.measure_episodes(episodes=episodes, detector_rows=detector_rows, frame=frame, file_start=idx[0],
                                   file_end=idx[-1], alerts=[], mapping={})
    report = rdc.build_report(meta={"d1_limits": list(rdc.D1_LIMITS)},
                              bindings=[rdc.binding_report(r) for r in detector_rows],
                              channels=[{"channel_key": "temperature", "unit": "°C"}], mapping={}, unmapped=[],
                              totals={}, episodes=records)
    assert len(report["episodes"]) == 2
    assert rdc.forbidden_keys(report) == []
    text = json.dumps(report)
    for key in sorted(rdc.FORBIDDEN_KEYS):
        assert f'"{key}"' not in text
    for e in report["episodes"]:
        kind = rdc.STUCK_MEASURES if e["detector"] == rdc.STUCK_ID else rdc.PAIR_MEASURES
        assert set(e["measures"]) == set(kind)
    # the guard itself finds a level at any depth
    assert rdc.forbidden_keys({"a": [{"b": {"frozen_level": 1}}]}) == ["$.a[0].b.frozen_level"]


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------


def test_run_is_blocked_without_the_tenant_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture) -> None:
    out = tmp_path / "r.json"
    monkeypatch.delenv(run_mod.TENANT_ENV, raising=False)
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)
    assert run_mod.main(["--out", str(out)]) == 3
    assert "blocked: PASS1_TENANT_CSV is unset or names no file" in capsys.readouterr().err
    monkeypatch.setenv(run_mod.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert run_mod.main(["--out", str(out)]) == 3
    assert not out.exists()


def test_run_is_blocked_when_alerting_is_forced_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    csv = tmp_path / "s.csv"
    csv.write_text("x\n")
    monkeypatch.setenv(run_mod.FORCE_OFF_ENV, "all")
    assert run_mod.main(["--out", str(tmp_path / "r.json")], source=csv) == 3
    assert not (tmp_path / "r.json").exists()


def _synthetic_csv(path: Path) -> Path:
    # Seven contiguous weeks, so the production selector finds complete Monday weeks to calibrate on.
    frame = product_frame(weeks=tuple(range(7)))
    t = timestamps(frame)
    # Low-noise indoor channels: with RR-1's noise the upload's own noise rule writes an episode
    # every day, and the production selector then finds no clean week at all.
    rng = np.random.default_rng(21)
    hours = (t.dt.hour + t.dt.minute / 60.0).to_numpy()
    daylight = np.clip(np.sin((hours - 6.0) / 12.0 * np.pi), 0.0, None)
    temp = 18.0 + 6.0 * daylight + rng.normal(0, 0.02, len(t))
    frame[TEMP_COL] = np.round(temp, 2) + 0.004
    frame[PLANT_COL] = np.round(temp - 1.0 + rng.normal(0, 0.02, len(t)), 2)
    frame[RH_COL] = np.round(80.0 + 10.0 * np.cos((hours - 4.0) / 24.0 * 2 * np.pi) + rng.normal(0, 0.05, len(t)), 1)
    # The freeze lies in the last, partial Monday week: the selector only offers weeks that end at or
    # before the Monday of the last row, so the fault never reaches calibration.
    last = pd.Timestamp(t.max())
    monday = (last - pd.Timedelta(days=last.weekday())).normalize()
    fault_start = monday + pd.Timedelta(hours=3)
    frozen = ((t >= fault_start) & (t < fault_start + pd.Timedelta(hours=24))).to_numpy()
    frame.loc[frozen, PIPE_COL] = float(frame.loc[frozen, PIPE_COL].iloc[0])
    return write_raw_csv(frame, path)


def test_run_uploads_once_and_never_calibrates_by_hand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)
    source = _synthetic_csv(tmp_path / "synthetic.csv")
    calls: dict[str, list] = {"upload": [], "run": [], "calibrate": [], "prepare": [], "scratch": [], "rows": []}
    inside = {"upload": False}
    real_upload, real_run = upload_mod.run_cold_run_upload, runner_mod.run_site_detectors
    real_cal, real_scratch, real_read = runner_mod.calibrate_site_detectors, run_mod._make_scratch, run_mod._read_tables

    async def upload_spy(**kw):
        calls["upload"].append({"persist_db": kw.get("persist_db") is not None, "tmp_path": kw["tmp_path"]})
        inside["upload"] = True
        try:
            return await real_upload(**kw)
        finally:
            inside["upload"] = False

    async def run_spy(db, **kw):
        calls["run"].append({"inside_upload": inside["upload"], **kw})
        return await real_run(db, **kw)

    async def cal_spy(db, **kw):
        calls["calibrate"].append(kw)
        return await real_cal(db, **kw)

    def scratch_spy():
        path = real_scratch()
        calls["scratch"].append(path)
        return path

    async def read_spy(sessions):
        async with sessions() as db:
            rows = (await db.execute(select(
                SiteDetectorEpisode.detector_id, SiteDetectorEpisode.binding_key, SiteDetectorEpisode.mode,
                SiteDetectorEpisode.onset_ts).where(SiteDetectorEpisode.detector_id.in_(rdc.DETECTOR_IDS)))).all()
        calls["rows"] = sorted((d, b, m, rdc.iso(o)) for d, b, m, o in rows)
        return await real_read(sessions)

    monkeypatch.setattr(upload_mod, "run_cold_run_upload", upload_spy)
    monkeypatch.setattr(runner_mod, "run_site_detectors", run_spy)
    monkeypatch.setattr(runner_mod, "calibrate_site_detectors", cal_spy)
    monkeypatch.setattr(srd.SiteRunDetector, "prepare", lambda *a, **k: calls["prepare"].append(1))
    monkeypatch.setattr(run_mod, "_make_scratch", scratch_spy)
    monkeypatch.setattr(run_mod, "_read_tables", read_spy)

    out = tmp_path / "out" / "check.json"
    assert run_mod.main(["--out", str(out)], source=source) == 0

    assert len(calls["upload"]) == 1 and calls["upload"][0]["persist_db"] is True
    scratch = calls["scratch"][0]
    assert Path(calls["upload"][0]["tmp_path"]).parent == scratch and not scratch.is_relative_to(run_mod.REPO_ROOT)
    assert len(calls["run"]) == 1
    assert calls["run"][0]["trigger"] == "upload" and calls["run"][0]["inside_upload"] is True
    assert "calibrate" not in calls["run"][0] and "clean_weeks" not in calls["run"][0]
    assert [c for c in calls["calibrate"] if "clean_weeks" in c] == []
    assert calls["prepare"] == []
    assert not scratch.exists()

    report = json.loads(out.read_text())
    assert out.with_suffix(".md").is_file()
    got = sorted((e["detector"], e["binding_key"], e["mode"], e["onset"]) for e in report["episodes"])
    assert calls["rows"], "the synthetic freeze must give at least one episode"
    assert got == calls["rows"]
    assert any(e["detector"] == rdc.STUCK_ID for e in report["episodes"])
    assert {b["detector_id"] for b in report["bindings"]} == set(rdc.DETECTOR_IDS)
    assert report["meta"]["tenant"]["sha256"] == run_mod.file_sha256(source)
    assert rdc.forbidden_keys(report) == []
