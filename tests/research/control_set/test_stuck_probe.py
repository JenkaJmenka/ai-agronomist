"""Tests for the stuck_tolerant probe of the rolling-z arms (ADR-101 section 11.7.8; task T-ST-5).

No tenant data. The detector tests run the registered ``stuck_tolerant`` detector's
public ``detect`` on hand-built frames (5-minute index, a jitter given by a closed
formula, no random generator) with hand-written params. The report tests use
hand-built raw child results and a hand-built cases file. One test runs the probe
through the real upload of fixture A and asserts its shape, never a count of episodes.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.models.site_detection.contracts import Bound
from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
from tests.research.control_set import schema
from tests.research.control_set import stuck_probe as sp

ORIGIN = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)   # a Monday
STEP = dt.timedelta(minutes=5)
KEY = "temperature"
LEVEL = 21.5          # the hand-built frozen level
OTHER_LEVEL = 23.0
TOLERANCE = 0.05      # stated by the test: far below the jitter's spread (about 1.0)
WIDTH = 0.05
BOUND = Bound(KEY, (KEY,), ())


def params(dwell_values: list[float] | None = None, **extra: Any) -> dict[str, Any]:
    return {"usable": True, "min_hours": 2.0, "tolerance": TOLERANCE, "dwell_width": WIDTH, "min_samples": 13,
            "dwell_values": list(dwell_values or []), **extra}


def jitter(i: int) -> float:
    """A closed formula: two incommensurate sines, far from flat at the test's tolerance."""
    return 20.0 + 0.4 * math.sin(0.9 * i) + 0.25 * math.sin(2.3 * i + 1.0)


def frame_with(stretches: list[tuple[dt.datetime, float, float]], *, start: dt.datetime = ORIGIN,
               days: int = 1) -> pd.DataFrame:
    """A jittered 5-minute frame with flat stretches ``(start, hours, level)`` (both ends included)."""
    index = pd.date_range(start, periods=days * 288, freq="5min", tz="UTC")
    values = np.array([jitter(i) for i in range(len(index))])
    for s_start, hours, level in stretches:
        values[(index >= s_start) & (index <= s_start + dt.timedelta(hours=hours))] = level
    return pd.DataFrame({KEY: values}, index=index)


def case(cid: str = "R01", start: dt.datetime = ORIGIN + dt.timedelta(hours=10), hours: float = 4.0,
         channels: tuple[str, ...] = (KEY,), kind: str = "real") -> dict[str, Any]:
    period = {"start": start.isoformat(), "end": (start + dt.timedelta(hours=hours)).isoformat()}
    return {
        "id": cid, "kind": kind, "type": "stuck_fault", "title": "hand-built",
        "channels": list(channels), "period": dict(period),
        "expected": {"episodes": "1+", "channels": list(channels), "silent_channels": [],
                     "count_types": ["*"], "period": dict(period),
                     "tolerance_start_hours": 1, "tolerance_end_hours": 1},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
        "note": "", "chart_panels": None if kind == "generated" else [list(channels)],
        "generated": {"family": "temperature_stuck", "variant": "default", "week": 1, "day": 1}
        if kind == "generated" else None,
    }


def row(p: dict[str, Any], state: str = "shadow", weeks: tuple[int, ...] = (0,)) -> dict[str, Any]:
    keys = {(ORIGIN + dt.timedelta(days=7 * w)).isoformat(): 0 for w in weeks}
    return {"state": state, "params": p, "budget": {"week_counts": keys}}


def entry(frame: pd.DataFrame, p: dict[str, Any], stored_rows: dict[str, int] | None = None,
          the_case: dict[str, Any] | None = None, state: str = "shadow") -> dict[str, Any]:
    return sp.binding_entry(
        sp.stuck_detector(), BOUND, frame, case=the_case or case(), row=row(p, state), file_start=frame.index[0],
        file_end=frame.index[-1], stored_rows=stored_rows,
    )


# A 4 h freeze: 49 equal samples. The detector's episode also takes the one jitter sample on each
# side (its 5 %..95 % spread ignores one sample of a window), so it lasts 4 h 10 min and, with two
# outliers in 51 samples, its own spread is still exactly 0.
FROZEN = [(ORIGIN + dt.timedelta(hours=10), 4.0, LEVEL)]


# ---------------------------------------------------------------------------
# detect on hand-built frames
# ---------------------------------------------------------------------------


def test_a_frozen_stretch_without_a_dwell_value_is_found_by_detect() -> None:
    e = entry(frame_with(FROZEN), params())
    assert e["detect_stored"] >= 1
    assert e["detect_no_dwell"] == e["detect_stored"]
    assert e["spread_zero"] == e["detect_stored"]       # an exact freeze has a spread of 0
    assert e["distinct_levels"] == 1
    assert e["minutes_180_to_360"] == 1 and e["minutes_under_180"] == 0 and e["minutes_over_360"] == 0
    assert e["level_at_dwell"] is False
    assert e["case_level"] == pytest.approx(LEVEL)
    assert e["longest_equal_run_minutes"] == 240
    assert e["weeks"] == [0]
    assert e["verdict"] == sp.LOST_AFTER_DETECT
    # A stored row in the window turns it into found.
    assert entry(frame_with(FROZEN), params(), stored_rows={"shadow": 1})["verdict"] == sp.FOUND


def test_a_stretch_at_a_dwell_value_is_cleared_by_dwell() -> None:
    e = entry(frame_with(FROZEN), params(dwell_values=[18.0, LEVEL + 0.03]))
    assert e["detect_stored"] == 0
    assert e["detect_no_dwell"] >= 1
    assert e["level_at_dwell"] is True
    assert e["verdict"] == sp.CLEARED_BY_DWELL


def test_a_varying_stretch_is_not_flat() -> None:
    e = entry(frame_with([]), params())
    assert e["detect_stored"] == 0 and e["detect_no_dwell"] == 0
    assert e["case_level"] is not None and e["longest_equal_run_minutes"] == 0
    assert e["verdict"] == sp.NOT_FLAT


def test_a_detected_stretch_without_a_stored_row_is_lost_after_detect() -> None:
    frame = frame_with(FROZEN)
    lost = entry(frame, params(), stored_rows={"alert": 0, "shadow": 0})
    assert lost["detect_stored"] >= 1 and sum(lost["stored_rows"].values()) == 0
    assert lost["verdict"] == sp.LOST_AFTER_DETECT
    assert entry(frame, params(), stored_rows={"alert": 1})["verdict"] == sp.FOUND
    # A binding that cannot run gives no_binding and no detect call.
    for blocked in (entry(frame, params(), state="calibrating"), entry(frame, {**params(), "usable": False})):
        assert blocked["verdict"] == sp.NO_BINDING
        assert blocked["detect_stored"] is None and blocked["teaching_weeks"] == []
    missing = sp.binding_entry(sp.stuck_detector(), BOUND, frame, case=case(), row=None,
                               file_start=frame.index[0], file_end=frame.index[-1])
    assert missing["verdict"] == sp.NO_BINDING and missing["weeks"] == []


def test_longest_equal_run_is_exact_and_ends_at_a_gap() -> None:
    index = pd.date_range(ORIGIN, periods=25, freq="5min", tz="UTC")
    exact = pd.Series([7.0] * 25, index=index)
    assert sp.longest_equal_run_minutes(exact) == 120
    differs = exact.copy()
    differs.iloc[12] = 7.0001
    assert sp.longest_equal_run_minutes(differs) == 55
    gap = exact.copy()
    gap.iloc[12] = np.nan
    assert sp.longest_equal_run_minutes(gap) == 55
    inf = exact.copy()
    inf.iloc[12] = np.inf
    assert sp.longest_equal_run_minutes(inf) == 55
    assert sp.longest_equal_run_minutes(pd.Series([jitter(i) for i in range(25)], index=index)) == 0
    assert sp.longest_equal_run_minutes(pd.Series([], dtype="float64", index=index[:0])) == 0


def test_teaching_weeks_name_the_weeks_that_rest_at_the_case_level() -> None:
    week = dt.timedelta(days=7)
    frame = frame_with(
        [
            (ORIGIN + dt.timedelta(days=1, hours=2), 3.0, LEVEL),             # week 0
            (ORIGIN + dt.timedelta(days=3, hours=1), 4.0, LEVEL + 0.02),      # week 0, within the width
            (ORIGIN + week + dt.timedelta(days=2, hours=2), 3.0, OTHER_LEVEL),  # week 1, another level
            (ORIGIN + 2 * week + dt.timedelta(days=4, hours=2), 3.0, LEVEL),  # week 2
        ],
        days=21,
    )
    budget = row(params(), weeks=(0, 1, 2))["budget"]
    # The stored dwell value sits at the case level: bare params must drop it to see the rests.
    weeks = sp.teaching_weeks(sp.stuck_detector(), BOUND, frame, params(dwell_values=[LEVEL]), LEVEL, budget, ORIGIN)
    assert [w["week"] for w in weeks] == [0, 2]
    # A rest lasts its freeze plus one jitter sample on each side (see FROZEN); the equal run is the freeze.
    assert weeks[0] == {"week": 0, "rests_at_level": 2, "longest_rest_minutes": 250,
                        "longest_equal_run_minutes": 240}
    assert weeks[1] == {"week": 2, "rests_at_level": 1, "longest_rest_minutes": 190,
                        "longest_equal_run_minutes": 180}
    other = sp.teaching_weeks(sp.stuck_detector(), BOUND, frame, params(), OTHER_LEVEL, budget, ORIGIN)
    assert [w["week"] for w in other] == [1]
    assert sp.teaching_weeks(sp.stuck_detector(), BOUND, frame, params(), None, budget, ORIGIN) == []


def test_no_dwell_params_drop_the_season_block_and_keep_the_rest() -> None:
    stored = params(dwell_values=[LEVEL, 18.0], noise_floor=0.04, tolerance_factor=1.5,
                    limit_rest={"level": 100.0}, min_duration_hours=3.0,
                    dwell_values_by_season={"season_map": {"1": "winter"},
                                            "seasons": {"winter": {"levels": [LEVEL]}}})
    before = copy.deepcopy(stored)
    out = sp.no_dwell_params(stored)
    assert out["dwell_values"] == []
    assert "dwell_values_by_season" not in out
    assert {k: v for k, v in out.items() if k != "dwell_values"} == {
        k: v for k, v in stored.items() if k not in ("dwell_values", "dwell_values_by_season")}
    assert stored == before                       # the stored params are not touched
    out["limit_rest"]["level"] = 0.0
    assert stored["limit_rest"]["level"] == 100.0  # a deep copy
    bare = sp.bare_params(stored)
    assert bare == {"usable": True, "min_hours": 2.0, "tolerance": TOLERANCE, "min_samples": 13,
                    "dwell_width": WIDTH, "dwell_values": []}
    assert sp.width_of({"tolerance": 0.2}) == 0.2 and sp.width_of({"tolerance": 0.2, "dwell_width": 0.1}) == 0.1


# ---------------------------------------------------------------------------
# the report, on hand-built raw child results
# ---------------------------------------------------------------------------


@pytest.fixture()
def cases_file(tmp_path: Path) -> Path:
    doc = {"set_version": 5, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"},
           "cases": [case("R01"), case("R02", channels=("humidity",)), case("G01", kind="generated")]}
    schema.validate_cases(doc, schema.load_types(schema.TYPES_PATH))
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "types.json").write_text(schema.TYPES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def raw_entry(cid: str, *, weeks: list[int], dwell: list[float], level: float, at: bool,
              teach: list[int] = (), key: str = KEY) -> dict[str, Any]:
    p = params(dwell_values=dwell, noise_floor=0.04, smallest_step=0.1, tolerance_factor=1.0)
    return {
        "case": cid, "binding_key": key, "channels": [key], "state": "shadow", "weeks": list(weeks),
        "params": sp.params_facts(p), "params_view": {"usable": True, "min_hours_minutes": 120,
                                                      "tolerance_factor_x100": 100,
                                                      "dwell_values_count": len(dwell), "min_samples": 13},
        "case_level": level, "longest_equal_run_minutes": 180, "stored_rows": {"alert": 0, "shadow": 0},
        "no_binding": False, "detect_stored": 0, "detect_no_dwell": 1, "spread_zero": 0, "distinct_levels": 0,
        "minutes_under_180": 0, "minutes_180_to_360": 0, "minutes_over_360": 0, "level_at_dwell": at,
        "teaching_weeks": [{"week": w, "rests_at_level": 2, "longest_rest_minutes": 185,
                            "longest_equal_run_minutes": 170} for w in teach],
        "verdict": sp.CLEARED_BY_DWELL,
    }


def raw_arm(entries: list[dict[str, Any]], matched: dict[str, int] | None = None) -> dict[str, Any]:
    return {"status": "ok", "exit_code": 0, "stderr_last": None, "seconds": 1,
            "result": {"probe": {"entries": entries}, "score_matched": matched or {"R01": 0},
                       "statistical_episodes": [], "meta": {"file_start": "2026-03-02T00:00:00+00:00"}}}


def hand_raws() -> dict[str, dict[str, Any]]:
    today = raw_arm([raw_entry("R01", weeks=[1, 2, 3, 4], dwell=[18.0, 19.5], level=LEVEL, at=False)])
    off = raw_arm([raw_entry("R01", weeks=[2, 3, 4, 5], dwell=[18.0, LEVEL], level=LEVEL, at=True, teach=[2, 5])],
                  matched={"R01": 0})
    narrow = {"status": "error", "result": None, "exit_code": 1, "stderr_last": "boom #", "seconds": 1}
    return {"today": today, "statistical_off": off, "statistical_narrow": narrow}


def test_report_compares_each_arm_with_today(cases_file: Path) -> None:
    raws = hand_raws()
    report = sp.build_report(cases_file, ["R01"], raws)
    off = report["arms"]["statistical_off"]
    assert off["status"] == "ok"
    (b,) = off["bindings"]
    assert b["weeks_only_arm"] == [5] and b["weeks_only_today"] == [1]
    # The dwell list has the same count in both arms; one value differs, so it is named.
    assert b["params_view"]["dwell_values_count"] == report["arms"]["today"]["bindings"][0]["params_view"][
        "dwell_values_count"]
    assert b["params_changed"] == ["dwell_values"]
    assert b["level_at_dwell"] is True and b["level_at_dwell_today"] is False
    assert [(w["week"], w["in_today_weeks"]) for w in b["teaching_weeks"]] == [(2, True), (5, False)]
    assert b["verdict"] == sp.CLEARED_BY_DWELL
    (t,) = report["arms"]["today"]["bindings"]
    assert t["params_changed"] == [] and t["weeks_only_arm"] == [] and t["level_at_dwell_today"] is False
    # The same level against a today that holds it as a dwell value.
    raws["today"] = raw_arm([raw_entry("R01", weeks=[1], dwell=[LEVEL - 0.04, 19.5], level=LEVEL, at=True)])
    again = sp.build_report(cases_file, ["R01"], raws)["arms"]["statistical_off"]["bindings"][0]
    assert again["level_at_dwell_today"] is True
    assert again["params_changed"] == ["dwell_values"]
    # An arm without a result has no bindings; an arm without today compares with nothing.
    assert report["arms"]["statistical_narrow"]["bindings"] is None
    assert report["arms"]["statistical_narrow"]["status"] == "error"
    raws["today"] = {"status": "error", "result": None, "exit_code": 2, "stderr_last": "x", "seconds": 0}
    alone = sp.build_report(cases_file, ["R01"], raws)["arms"]["statistical_off"]["bindings"][0]
    assert alone["weeks_only_arm"] is None and alone["params_changed"] is None
    assert alone["level_at_dwell_today"] is None
    lines = sp.render_text(report)
    assert any(ln.startswith("probe statistical_off R01 stuck_tolerant[temperature]: verdict=cleared_by_dwell")
               for ln in lines)
    assert sum(ln.startswith("teach statistical_off R01") for ln in lines) == 2


def _floats(value: Any) -> list[Any]:
    if isinstance(value, float):
        return [value]
    if isinstance(value, dict):
        return [f for v in value.values() for f in _floats(v)]
    if isinstance(value, list):
        return [f for v in value for f in _floats(v)]
    return []


def test_report_is_counts_only(cases_file: Path) -> None:
    raws = hand_raws()
    assert raws["statistical_off"]["result"]["probe"]["entries"][0]["case_level"] == LEVEL   # levels in the raw file
    report = sp.build_report(cases_file, ["R01"], raws)
    sp.check_counts_only(report)
    assert _floats(report) == []
    text = json.dumps(report)
    for word in ("case_level", "tolerance\"", "dwell_width", "noise_floor", "spread\"", "2026-"):
        assert word not in text, word
    assert report["arms"]["statistical_off"]["bindings"], "the report must hold the hand-built binding"
    leaked = copy.deepcopy(report)
    leaked["arms"]["statistical_off"]["bindings"][0]["case_level"] = LEVEL
    with pytest.raises(ValueError):
        sp.check_counts_only(leaked)
    stamped = copy.deepcopy(report)
    stamped["arms"]["today"]["bindings"][0]["state"] = "2026-03-02T10:00:00+00:00"
    with pytest.raises(ValueError):
        sp.check_counts_only(stamped)


def test_an_unknown_or_generated_case_id_is_refused(cases_file: Path, tmp_path: Path,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    doc = schema.load_cases(cases_file)
    assert [c["id"] for c in sp.select_cases(doc, ["R02", "R01"])] == ["R02", "R01"]
    for bad in (["R99"], ["G01"], ["R01", "G01"], []):
        with pytest.raises(ValueError):
            sp.select_cases(doc, bad)
    assert sp.parse_case_ids(["R01,R02", "R02", " R01 "]) == ["R01", "R02"]
    for bad in ("R99", "G01"):
        code = sp.main(["--out-dir", str(tmp_path / "out"), "--cases", str(cases_file), "--case-ids", bad])
        assert code == 3
        assert capsys.readouterr().out.startswith("blocked:")
    assert not (tmp_path / "out").exists()
    assert sp.DEFAULT_CASE_IDS == ("R02", "R08", "R09", "R10", "R11")


# ---------------------------------------------------------------------------
# through the real upload of fixture A
# ---------------------------------------------------------------------------


def test_probe_through_the_upload_reads_the_stuck_tolerant_bindings() -> None:
    from tests.research.control_set import episodes

    channel = "humidity"
    the_case = case("R01", start=dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc), hours=24.0,
                    channels=(channel,))
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe([the_case]))
    views = [v for v in result["meta"]["calibration"]
             if v["detector_id"] == "stuck_tolerant" and v["channels"][:1] == [channel]]
    assert views, "fixture A binds stuck_tolerant on humidity"
    entries = result["probe"]["entries"]
    assert len(entries) == len(views)
    for e, v in zip(entries, views, strict=True):
        assert e["case"] == "R01" and e["channels"][0] == channel
        assert e["weeks"] == v["weeks"]
        assert e["state"] == v["state"]
        assert e["verdict"] in sp.VERDICTS
        assert isinstance(e["longest_equal_run_minutes"], int)
    assert "probe" not in result["meta"]


def test_the_arm_child_writes_a_raw_result_that_builds_a_counts_only_report(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The child entry point in this process, arm today, on fixture A (not a tenant file): shape only."""
    day = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)
    doc = {"set_version": 5, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"},
           "cases": [case("R01", start=day, hours=24.0, channels=("humidity",))]}
    schema.validate_cases(doc, schema.load_types(schema.TYPES_PATH))
    cases_path = tmp_path / "cases.json"
    cases_path.write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "types.json").write_text(schema.TYPES_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv(sp.run.TENANT_ENV, str(FIXTURE_A))
    json_out = tmp_path / "work" / "probe_today.json"
    assert sp.main(["--arm-child", "today", "--json-out", str(json_out), "--cases", str(cases_path),
                    "--case-ids", "R01"]) == 0
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["status"] == "ok"
    result = payload["result"]
    assert set(result["score_matched"]) == {"R01"} and isinstance(result["score_matched"]["R01"], int)
    assert result["probe"]["entries"], "fixture A binds stuck_tolerant on humidity"
    raw = {"status": "ok", "result": result, "exit_code": 0, "stderr_last": None, "seconds": 1}
    report = sp.build_report(cases_path, ["R01"], {name: raw for name in sp.ARMS})
    sp.check_counts_only(report)
    for name in sp.ARMS:
        bindings = report["arms"][name]["bindings"]
        assert len(bindings) == len(result["probe"]["entries"])
        assert all(b["verdict"] in sp.VERDICTS and b["params_changed"] == [] for b in bindings)
    with pytest.raises(ValueError):
        sp.main(["--arm-child", "today", "--json-out", str(Path(__file__).with_name("never.json")),
                 "--cases", str(cases_path), "--case-ids", "R01"])
    assert not Path(__file__).with_name("never.json").exists()


def test_stored_rows_levels_and_bands_are_counted_as_defined() -> None:
    from types import SimpleNamespace as NS

    lo, hi = ORIGIN + dt.timedelta(hours=9), ORIGIN + dt.timedelta(hours=15)
    file_end = ORIGIN + dt.timedelta(days=1)

    def r(key: str, mode: str, onset_h: float, end_h: float | None, ongoing: bool = False) -> NS:
        end = None if end_h is None else ORIGIN + dt.timedelta(hours=end_h)
        return NS(binding_key=key, mode=mode, onset_ts=ORIGIN + dt.timedelta(hours=onset_h), end_ts=end,
                  is_ongoing=ongoing)

    rows = [
        r(KEY, "alert", 10, 11),            # inside
        r(KEY, "shadow", 2, 9),             # ends exactly at the window start: closed, counted
        r(KEY, "shadow", 1, 3),             # before the window
        r(KEY, "shadow", 20, None),         # after the window, ongoing to the file end
        r(KEY, "shadow", 5, 6, True),       # ongoing: ends at the file end, so it overlaps
        r("humidity", "alert", 10, 11),     # another binding
    ]
    assert sp.count_stored_rows(rows, KEY, lo, hi, file_end) == {"alert": 1, "shadow": 2}
    assert sp.count_stored_rows([], KEY, lo, hi, file_end) == {"alert": 0, "shadow": 0}
    assert sp.distinct_levels([21.5, 21.54, 21.56, 23.0, float("nan")], 0.05) == 3
    assert sp.distinct_levels([21.5, 21.54], 0.05) == 1
    assert sp.distinct_levels([], 0.05) == 0 and sp.distinct_levels([1.0, 1.0], None) == 1
    assert sp.duration_bands([1.0, 2.99, 3.0, 6.0, 6.01, None, float("inf")]) == {
        "minutes_under_180": 2, "minutes_180_to_360": 2, "minutes_over_360": 1}
    assert sp.at_dwell(LEVEL, None) is False and sp.at_dwell(None, params(dwell_values=[LEVEL])) is False
    assert sp.at_dwell(LEVEL, {"dwell_values": "x", "tolerance": 1.0}) is False
    assert sp.at_dwell(LEVEL, {"dwell_values": [LEVEL]}) is False          # no width
    assert sp.at_dwell(LEVEL, params(dwell_values=[LEVEL + 0.04])) is True
    assert sp.at_dwell(LEVEL, params(dwell_values=[LEVEL + 2 * WIDTH])) is False
    assert sp.verdict_of({"no_binding": True, "stored_rows": {"alert": 3}}) == sp.NO_BINDING


def test_run_child_and_the_parent_command_line(tmp_path: Path, cases_file: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    """The child launch and the parent's report, with the launch replaced: no upload runs."""
    import subprocess

    raws = hand_raws()
    calls: list[list[str]] = []

    def fake_launch(cmd, *, env, timeout):
        calls.append(list(cmd))
        assert "ANTHROPIC_API_KEY" not in env and "VOYAGE_API_KEY" not in env
        name = cmd[cmd.index("--arm-child") + 1]
        out = Path(cmd[cmd.index("--json-out") + 1])
        if name == "statistical_narrow":
            return subprocess.CompletedProcess(cmd, 1, "", "Traceback\nValueError: level 21.5 at 2026-03-02\n")
        out.write_text(json.dumps({"arm": name, "status": "ok", "result": raws[name]["result"]}), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(sp.leave_one_out, "_launch", fake_launch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    tenant = tmp_path / "stand_in.csv"
    tenant.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(sp.run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(sp.run.FORCE_OFF_ENV, raising=False)
    out_dir = tmp_path / "out"
    assert sp.main(["--out-dir", str(out_dir), "--cases", str(cases_file), "--case-ids", "R01"]) == 0
    assert [c[c.index("--arm-child") + 1] for c in calls] == list(sp.ARMS)
    assert all(c[c.index("--case-ids") + 1] == "R01" for c in calls)
    printed = capsys.readouterr().out.splitlines()
    assert any(ln.startswith("probe statistical_off R01 stuck_tolerant[temperature]: verdict=") for ln in printed)
    narrow = next(ln for ln in printed if ln.startswith("probe statistical_narrow:"))
    assert "status=error" in narrow and "21.5" not in narrow     # the child's last line is masked
    report = json.loads((out_dir / sp.REPORT_FILE).read_text(encoding="utf-8"))
    assert report["case_ids"] == ["R01"] and report["arms"]["statistical_narrow"]["exit_code"] == 1
    sp.check_counts_only(report)

    def no_file(cmd, *, env, timeout):
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def too_slow(cmd, *, env, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    for launch, why in ((no_file, "the child wrote no result file"), (too_slow, "timeout after 5.0 s")):
        monkeypatch.setattr(sp.leave_one_out, "_launch", launch)
        got = sp.run_child("today", tenant, cases_path=cases_file, case_ids=["R01"], work_dir=tmp_path / "w",
                           timeout=5.0)
        assert got["status"] == "error" and got["result"] is None and got["stderr_last"] == why
    with pytest.raises(KeyError):
        sp.run_child("nope", tenant, cases_path=cases_file, case_ids=["R01"], work_dir=tmp_path / "w")
    with pytest.raises(ValueError):
        sp.run_child("today", tenant, cases_path=cases_file, case_ids=["R01"], work_dir=Path(__file__).parent)
    # An arm that gave an empty probe says so in one line.
    empty = {"arms": {"today": {"status": "ok", "bindings": []}}}
    assert sp.render_text(empty) == ["probe today: status=ok no stuck_tolerant binding on a case channel"]
