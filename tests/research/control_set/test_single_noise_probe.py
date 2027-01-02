"""Tests for the single noise probe: rule SR1, its two arms, the readings, the labels, the weeks and the verdict
(ADR-101 section 11.17; T-N1-1).

No tenant data. Cases, types, episodes, stored rows and labelled rows are built by hand with made-up channel keys
(``air``, ``hum``, ``leaf``); every timestamp is ``ORIGIN + hours`` (a closed formula), never a random generator.
One test uploads fixture A through the product with the probe and asserts the shape of what it returns, never a
count.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from tests.research.control_set import noise_probe, run, schema
from tests.research.control_set import single_noise_probe as sp

TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
REPO_ROOT = Path(__file__).resolve().parents[3]
UTC = dt.timezone.utc
ORIGIN = dt.datetime(2026, 3, 2, tzinfo=UTC)         # a Monday
WEEK_H = 7 * 24
FILE_WEEKS = 8


def _t(hours: float) -> str:
    return (ORIGIN + dt.timedelta(hours=hours)).isoformat()


def _ep(ch: str, start_h: float, end_h: float, sources: list[str], *, table: str = sp.TABLE_ANOMALY,
        ongoing: bool = False) -> dict[str, Any]:
    return {"channels": [ch], "start": _t(start_h), "end": _t(end_h), "sources": list(sources), "table": table,
            "mode": None, "ongoing": ongoing}


def _row(ch: str, start_h: float, end_h: float | None, sources: list[str], *, ongoing: bool = False,
         linked: bool = False, readings: int | None = 1) -> dict[str, Any]:
    return {"channels": [ch], "sources": list(sources), "start": _t(start_h),
            "end": None if end_h is None else _t(end_h), "ongoing": ongoing, "linked": linked, "readings": readings}


def _span(start_h: float, end_h: float | None, *, ongoing: bool = False) -> dict[str, Any]:
    return {"start": _t(start_h), "end": None if end_h is None else _t(end_h), "ongoing": ongoing}


def _rows_of(episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The stored anomaly rows that give exactly ``episodes`` (the anomaly-table ones), one reading each."""
    return [{"channels": list(e["channels"]), "sources": list(e["sources"]), "start": e["start"],
             "end": e["end"], "ongoing": e["ongoing"], "linked": False, "readings": 1}
            for e in episodes if e["table"] == sp.TABLE_ANOMALY]


def _label(did: str, ch: str, start_h: float, end_h: float, word: str | None) -> dict[str, Any]:
    return {"detector_id": did, "binding_key": f"{did}:{ch}", "channels": [ch], "start": _t(start_h),
            "end": _t(end_h), "label": word}


def _case(cid: str, kind: str, ctype: str, *, start_h: float, end_h: float, episodes: str,
          channel: str = "air") -> dict[str, Any]:
    period = {"start": _t(start_h), "end": _t(end_h)}
    gen = {"family": ctype, "variant": "default", "week": 1, "day": 1} if kind == "generated" else None
    return {"id": cid, "kind": kind, "type": ctype, "title": "Hand made case", "channels": [channel],
            "period": dict(period),
            "expected": {"episodes": episodes, "channels": [channel], "silent_channels": [], "count_types": ["*"],
                         "period": dict(period), "tolerance_start_hours": 0, "tolerance_end_hours": 0},
            "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
            "note": "", "chart_panels": None if kind == "generated" else [[channel]], "generated": gen}


def _write_cases(root: Path, cases: list[dict[str, Any]]) -> Path:
    doc = {"set_version": 7, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _upload(episodes: list[dict[str, Any]], *, rows: list[dict[str, Any]] | None = None,
            alert: list | None = None, screen: list | None = None, labelled: list | None = None,
            complete: bool | None = None, calibration: list | None = None) -> dict[str, Any]:
    meta = {"file_start": _t(0), "file_end": _t(FILE_WEEKS * WEEK_H), "calibration": list(calibration or [])}
    probe = {"file_start": meta["file_start"], "file_end": meta["file_end"],
             "anomaly_rows": _rows_of(episodes) if rows is None else rows,
             "alert_rows": list(alert or []), "screen_rows": list(screen or []),
             "labelled": labelled, "labels_complete": complete}
    return {"episodes": episodes, "meta": meta, "probe": probe}


def _raw(real: dict[str, Any], gen: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"errors": {}, run.REAL: real, run.GENERATED: gen if gen is not None else _upload([])}


def _by_id(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in report["cases"]}


# ---------------------------------------------------------------------------
# rule SR1
# ---------------------------------------------------------------------------


def test_only_closed_noise_only_rows_whose_start_is_their_end_are_left_out() -> None:
    from tests.research.control_set import episodes

    assert sp.TABLE_ANOMALY == episodes.TABLE_ANOMALY
    assert sp.LABEL_WORDS == noise_probe.LABEL_WORDS and sp.LABELLED == noise_probe.LABELLED

    # the same instant in two text forms with different UTC offsets
    left = {"channels": ["air"], "start": "2026-03-03T10:00:00+00:00", "end": "2026-03-03T12:00:00+02:00",
            "sources": ["noise"], "table": sp.TABLE_ANOMALY, "mode": None, "ongoing": False}
    two_instants = _ep("air", 30, 30.25, ["noise"])
    ongoing = _ep("air", 40, 40, ["noise"], ongoing=True)
    mixed = _ep("air", 50, 50, ["noise", "statistical"])
    other_source = _ep("air", 60, 60, ["statistical"])
    site_row = _ep("air", 70, 70, ["noise"], table="site_detector_episodes")
    eps = [two_instants, left, ongoing, mixed, other_source, site_row]
    before = copy.deepcopy(eps)

    assert [sp.is_left_out(e) for e in eps] == [False, True, False, False, False, False]
    assert [sp.is_single(e) for e in eps] == [False, True, False, True, False, False]
    assert [sp.is_noise(e) for e in eps] == [True, True, True, True, False, False]
    kept, left_out = sp.split_episodes(eps)
    assert left_out == [left]
    assert kept == [two_instants, ongoing, mixed, other_source, site_row]
    assert eps == before

    counts = sp.noise_counts(eps, _rows_of(eps))
    assert (counts["episodes"], counts["single"], counts["left_out"], counts["mixed"], counts["ongoing"]) == \
        (4, 2, 1, 1, 1)
    assert (counts["raw_rows"], counts["raw_left_out"]) == (4, 1)

    # the stored-row form of the same rule: not linked, sources exactly [noise], closed, one instant
    raw_left = {**_rows_of([left])[0]}
    assert sp.raw_left_out(raw_left)
    assert not sp.raw_left_out({**raw_left, "linked": True})
    assert not sp.raw_left_out({**raw_left, "ongoing": True})
    assert not sp.raw_left_out({**raw_left, "sources": ["noise", "statistical"]})
    assert not sp.raw_left_out({**raw_left, "end": "2026-03-03T10:15:00+00:00"})
    assert not sp.raw_left_out({**raw_left, "end": None})


def test_the_arm_scores_the_same_cases_without_the_left_out_rows(tmp_path) -> None:
    cases = [_case("R13", "real", "normal", start_h=WEEK_H, end_h=2 * WEEK_H, episodes="0"),
             _case("R20", "real", "normal", start_h=3 * WEEK_H, end_h=3 * WEEK_H + 24, episodes="1+")]
    cases_path = _write_cases(tmp_path / "set", cases)
    real = [_ep("air", WEEK_H + 30, WEEK_H + 30, ["noise"]),                 # R13's only match, left out
            _ep("air", 3 * WEEK_H + 2, 3 * WEEK_H + 2, ["noise"]),           # R20: left out
            _ep("air", 3 * WEEK_H + 5, 3 * WEEK_H + 6, ["noise"])]           # R20: two instants, stays
    report = sp.build_report(cases_path, _raw(_upload(real, labelled=[], complete=True)))

    assert report["scores"] == {"today": {"passed": 1, "cases": 2}, "without_single": {"passed": 2, "cases": 2}}
    assert report["cases_gained"] == ["R13"] and report["cases_lost"] == []
    assert report["target_gained"] is True
    by_id = _by_id(report)
    assert (by_id["R13"]["result_today"], by_id["R13"]["result_arm"]) == ("fail", "pass")
    assert (by_id["R13"]["reason_today"], by_id["R13"]["reason_arm"]) == ("count", None)
    assert (by_id["R13"]["matched_today"], by_id["R13"]["matched_arm"], by_id["R13"]["left_out"]) == (1, 0, 1)
    r20 = by_id["R20"]
    assert (r20["result_today"], r20["result_arm"]) == ("pass", "pass")
    assert (r20["noise_today"], r20["noise_arm"], r20["left_out"]) == (2, 1, 1)
    assert r20["by_source_arm"] == {"noise": 1}
    assert r20["only_on_left_out"] is False


def test_a_case_that_passes_only_on_left_out_rows_is_lost_and_says_so(tmp_path) -> None:
    cases = [_case("R21", "real", "normal", start_h=WEEK_H, end_h=WEEK_H + 24, episodes="1+"),
             _case("R22", "real", "normal", start_h=2 * WEEK_H, end_h=2 * WEEK_H + 24, episodes="1+")]
    cases_path = _write_cases(tmp_path / "set", cases)
    real = [_ep("air", WEEK_H + 3, WEEK_H + 3, ["noise"]),
            _ep("air", 2 * WEEK_H + 3, 2 * WEEK_H + 3, ["noise"]),
            _ep("air", 2 * WEEK_H + 5, 2 * WEEK_H + 7, ["statistical"])]
    report = sp.build_report(cases_path, _raw(_upload(real, labelled=[], complete=True)))

    by_id = _by_id(report)
    assert report["cases_lost"] == ["R21"]
    assert (by_id["R21"]["result_today"], by_id["R21"]["result_arm"]) == ("pass", "fail")
    assert (by_id["R21"]["matched_today"], by_id["R21"]["left_out"]) == (1, 1)
    assert by_id["R21"]["only_on_left_out"] is True
    assert (by_id["R22"]["result_today"], by_id["R22"]["result_arm"]) == ("pass", "pass")
    assert (by_id["R22"]["matched_today"], by_id["R22"]["left_out"]) == (2, 1)
    assert by_id["R22"]["only_on_left_out"] is False
    assert by_id["R22"]["by_source_arm"] == {"statistical": 1}
    assert report["verdict"] == sp.LOST_CASE


def test_a_generated_noise_case_that_keeps_passing_on_another_source_is_noise_missed(tmp_path) -> None:
    cases = [_case("R30", "real", "noise", start_h=WEEK_H, end_h=WEEK_H + 24, episodes="1+"),
             _case("G30", "generated", "noise", start_h=WEEK_H, end_h=WEEK_H + 24, episodes="1+"),
             _case("G31", "generated", "spike", start_h=2 * WEEK_H, end_h=2 * WEEK_H + 24, episodes="1+")]
    cases_path = _write_cases(tmp_path / "set", cases)
    same_state = [_ep("air", WEEK_H + 3, WEEK_H + 3, ["noise"]),
                  _ep("air", WEEK_H + 5, WEEK_H + 7, ["statistical"])]
    gen = same_state + [_ep("air", 2 * WEEK_H + 3, 2 * WEEK_H + 3, ["noise"]),
                        _ep("air", 2 * WEEK_H + 5, 2 * WEEK_H + 7, ["statistical"])]
    report = sp.build_report(cases_path, _raw(_upload(copy.deepcopy(same_state), labelled=[], complete=True),
                                              _upload(gen)))

    assert report["noise_missed"] == ["G30"]
    by_id = _by_id(report)
    for cid in ("R30", "G30", "G31"):
        assert (by_id[cid]["result_today"], by_id[cid]["result_arm"]) == ("pass", "pass")
        assert (by_id[cid]["noise_today"], by_id[cid]["noise_arm"]) == (1, 0)
    assert report["cases_lost"] == []
    assert report["verdict"] == sp.NOISE_MISSED


# ---------------------------------------------------------------------------
# readings
# ---------------------------------------------------------------------------


def test_readings_are_counted_on_the_closed_span_and_banded() -> None:
    idx = pd.DatetimeIndex([ORIGIN + dt.timedelta(minutes=5 * k) for k in range(8)])
    values = [20.0 + 0.1 * k for k in range(8)]
    values[2] = math.nan
    series = pd.Series(values, index=idx)
    minute = dt.timedelta(minutes=1)

    assert sp.reading_count(series, idx[1], idx[1]) == 1                        # start == end on a sample
    assert sp.reading_count(series, idx[0], idx[1]) == 2                        # both ends count
    assert sp.reading_count(series, idx[1], idx[3]) == 2                        # the NaN at idx[2] does not
    assert sp.reading_count(series, idx[3] + minute, idx[4] - minute) == 0
    assert sp.reading_count(series, idx[3].isoformat(), idx[6].isoformat()) == 4

    assert [sp.reading_band(n) for n in (0, 1, 2, 3, 7, None)] == \
        ["readings_0", "readings_1", "readings_2", "readings_3_plus", "readings_3_plus", "unknown"]

    frame = pd.DataFrame({"air": values}, index=idx)
    rows = [{"channels": ["air"], "start": idx[4].isoformat(), "end": idx[4].isoformat(), "ongoing": False},
            {"channels": ["air", "hum"], "start": idx[5].isoformat(), "end": idx[5].isoformat(), "ongoing": True},
            {"channels": ["leaf"], "start": idx[1].isoformat(), "end": idx[1].isoformat(), "ongoing": False}]
    counts = sp.count_readings(rows, frame, idx[7])
    assert counts == [1, 3, None]                                  # an ongoing row ends at the file's end
    assert [sp.reading_band(n) for n in counts] == ["readings_1", "readings_3_plus", "unknown"]

    # the report's bands are over the raw noise rows, and the left-out rows that are not of one reading
    rows = [_row("air", 1, 1, ["noise"], readings=1), _row("air", 2, 2, ["noise"], readings=2),
            _row("air", 3, 4, ["noise"], readings=0), _row("air", 5, 5, ["noise"], readings=None),
            _row("air", 6, 6, ["noise"], readings=5, linked=True), _row("air", 7, 7, ["statistical"], readings=9)]
    counts = sp.noise_counts([], rows)
    assert counts["lengths"] == {"readings_0": 1, "readings_1": 1, "readings_2": 1, "readings_3_plus": 0,
                                 "unknown": 1}
    assert (counts["raw_rows"], counts["raw_left_out"], counts["left_out_not_one_reading"]) == (4, 3, 2)


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------


def test_a_left_out_row_under_a_true_labelled_row_is_true_lost(tmp_path) -> None:
    left_a = _ep("air", 30, 30, ["noise"])                          # a true row on air over it: lost
    left_b = _ep("air", 50, 50, ["noise"])                          # true on hum, false on air: not lost
    two = _ep("air", 70, 71, ["noise"])                             # true over it, but not left out
    labelled = [_label("stuck_tolerant", "air", 29, 31, "true"),
                _label("stuck_tolerant", "hum", 49, 51, "true"),
                _label("pair_air_canopy", "air", 49, 51, "false"),
                _label("pair_air_canopy", "air", 70, 72, "true"),
                _label("pair_air_canopy", "leaf", 90, 90, "true"),          # single
                _label("stuck_tolerant", "leaf", 95, 95, "false"),          # single
                _label("stuck_tolerant", "leaf", 96, 97, "unclear")]
    eps = [left_a, left_b, two]
    assert sp.true_lost_of([left_a, left_b], labelled) == 1
    assert sp.true_lost_of([left_b], labelled) == 0

    cases_path = _write_cases(tmp_path / "set", [_case("R13", "real", "normal", start_h=WEEK_H,
                                                       end_h=2 * WEEK_H, episodes="0")])
    report = sp.build_report(cases_path, _raw(_upload(eps, labelled=labelled, complete=True)))
    assert report["true_lost"] == 1
    assert report["verdict"] == sp.TRUE_LOST
    assert report["noise_words"] == {"all": {"under_true": 2, "under_false": 1, "under_unclear": 0, "alone": 0},
                                     "left_out": {"under_true": 1, "under_false": 1, "under_unclear": 0,
                                                  "alone": 0}}
    labels = report["labels"]
    assert labels["complete"] is True
    assert labels["stuck_tolerant"] == {"true": 2, "false": 1, "unclear": 1}
    assert labels["pair_air_canopy"] == {"true": 2, "false": 1, "unclear": 0}
    assert labels["single"] == {"stuck_tolerant": {"true": 0, "false": 1, "unclear": 0},
                                "pair_air_canopy": {"true": 1, "false": 0, "unclear": 0}}


# ---------------------------------------------------------------------------
# weeks
# ---------------------------------------------------------------------------


def test_a_row_meets_a_week_as_the_product_rule_says() -> None:
    ws = _t(WEEK_H)                                          # week 1
    assert not sp.meets_week(_row("air", 2 * WEEK_H, 2 * WEEK_H + 1, ["noise"]), ws)   # onset at the week's end
    assert sp.meets_week(_row("air", 2 * WEEK_H - 1, 2 * WEEK_H - 1, ["noise"]), ws)   # onset just inside
    assert sp.meets_week(_row("air", 10, WEEK_H, ["noise"]), ws)                       # end at the week's start
    assert not sp.meets_week(_row("air", 10, WEEK_H - 1, ["noise"]), ws)               # end before it
    assert sp.meets_week(_row("air", 10, 11, ["noise"], ongoing=True), ws)             # ongoing, began earlier
    assert sp.meets_week(_row("air", 10, None, ["noise"]), ws)                         # no end, began earlier
    assert sp.meets_week(_span(10, None), ws) and not sp.meets_week(_span(10, 11), ws)


def test_a_week_is_freed_only_when_no_other_anomaly_alert_or_screen_row_meets_it() -> None:
    def at(week: int, hours: float) -> float:
        return week * WEEK_H + hours

    anomaly = [
        _row("air", at(0, 10), at(0, 10), ["noise"]),                                  # week 0: alone
        _row("air", at(1, 10), at(1, 10), ["noise"]),                                  # week 1: two left out
        _row("hum", at(1, 20), at(1, 20), ["noise"]),
        _row("air", at(2, 10), at(2, 10), ["noise"]),                                  # week 2: with a linked row
        _row("hum", at(2, 20), at(2, 20), ["noise"], linked=True),
        _row("air", at(4, 10), at(4, 10), ["noise"]),                                  # week 4: another row
        _row("leaf", at(3, 100), at(4, 5), ["stuck_fault"]),                           # began in week 3
        _row("air", at(5, 10), at(5, 10), ["noise"]),                                  # week 5: a screen span
        _row("air", at(6, 10), at(6, 10), ["noise"]),                                  # week 6: an alert row
    ]
    alert = [_span(at(6, 1), at(6, 1), ongoing=True)]
    screen = [_span(at(5, 0), at(5, 30))]
    entries = sp.weeks_of(anomaly, alert, screen, _t(3))
    assert entries == [
        {"week": 0, "single": 1, "other_anomaly": 0, "alert_site": 0, "screen": 0},
        {"week": 1, "single": 2, "other_anomaly": 0, "alert_site": 0, "screen": 0},
        {"week": 2, "single": 1, "other_anomaly": 1, "alert_site": 0, "screen": 0},
        {"week": 4, "single": 1, "other_anomaly": 1, "alert_site": 0, "screen": 0},
        {"week": 5, "single": 1, "other_anomaly": 0, "alert_site": 0, "screen": 1},
        {"week": 6, "single": 1, "other_anomaly": 0, "alert_site": 1, "screen": 0},
    ]
    assert sp.freed_weeks(entries) == [0, 1]
    assert sp.weeks_of(anomaly, alert, screen, None) == []


def test_freed_weeks_newer_than_the_oldest_calibration_week_are_counted() -> None:
    def entry(week: int, other: int = 0) -> dict[str, int]:
        return {"week": week, "single": 1, "other_anomaly": other, "alert_site": 0, "screen": 0}

    entries = [entry(0), entry(2), entry(5), entry(7, other=1)]
    assert sp.freed_newer_than_oldest_used(entries, [{"weeks": [3, 4]}, {"weeks": [2]}, {"weeks": []}]) == 1
    assert sp.freed_newer_than_oldest_used(entries, [{"weeks": [0]}]) == 2
    assert sp.freed_newer_than_oldest_used(entries, [{"weeks": [9]}]) == 0
    assert sp.freed_newer_than_oldest_used(entries, [{"weeks": []}, {}]) is None
    assert sp.freed_newer_than_oldest_used(entries, None) is None

    up = _upload([_ep("air", 10, 10, ["noise"]), _ep("air", 3 * WEEK_H + 1, 3 * WEEK_H + 1, ["noise"])],
                 calibration=[{"detector_id": "stuck_tolerant", "weeks": [1, 2]}])
    week = sp.week_entry(up["probe"], up["meta"])
    assert (week["with_single"], week["freed_at_most"], week["freed_newer_than_oldest_used"]) == (2, 2, 1)
    assert [e["week"] for e in week["list"]] == [0, 3]


def test_stored_rows_that_are_not_the_episodes_read_not_comparable(tmp_path) -> None:
    cases_path = _write_cases(tmp_path / "set", [_case("R13", "real", "normal", start_h=WEEK_H,
                                                       end_h=2 * WEEK_H, episodes="0")])
    eps = [_ep("air", WEEK_H + 3, WEEK_H + 3, ["noise"])]

    same = sp.build_report(cases_path, _raw(_upload(eps, labelled=[], complete=True)))
    assert same["verdict"] != sp.NOT_COMPARABLE
    assert same["noise"]["real"]["raw_left_out"] == same["noise"]["real"]["left_out"] == 1

    extra_left = _rows_of(eps) + [_row("hum", 20, 20, ["noise"])]
    report = sp.build_report(cases_path, _raw(_upload(eps, rows=extra_left, labelled=[], complete=True)))
    assert (report["noise"]["real"]["raw_left_out"], report["noise"]["real"]["left_out"]) == (2, 1)
    assert report["verdict"] == sp.NOT_COMPARABLE

    extra_row = _rows_of(eps) + [_row("hum", 20, 22, ["noise"])]
    report = sp.build_report(cases_path, _raw(_upload(eps, rows=extra_row, labelled=[], complete=True)))
    assert (report["noise"]["real"]["raw_rows"], report["noise"]["real"]["episodes"]) == (2, 1)
    assert report["verdict"] == sp.NOT_COMPARABLE

    gen_extra = _upload([], rows=[_row("hum", 20, 20, ["noise"])])
    report = sp.build_report(cases_path, _raw(_upload(eps, labelled=[], complete=True), gen_extra))
    assert report["verdict"] == sp.NOT_COMPARABLE

    incomplete = sp.build_report(cases_path, _raw(_upload(eps, labelled=[], complete=False)))
    assert incomplete["labels"]["complete"] is False
    assert incomplete["verdict"] == sp.NOT_COMPARABLE


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------


def _verdict_inputs() -> dict[str, Any]:
    """Inputs that read ``go``."""
    noise = {"episodes": 1, "single": 1, "left_out": 1, "raw_rows": 1, "raw_left_out": 1}
    return {"ran": True, "noise": {"real": dict(noise), "generated": dict(noise)}, "labels_complete": True,
            "true_lost": 0, "cases_lost": [], "noise_missed": [], "cases_gained": ["R13"],
            "weeks": {"real": {"freed_at_most": 0}, "generated": {"freed_at_most": 0}}}


def test_each_verdict_word_is_reached_in_order(tmp_path) -> None:
    def word(**changes: Any) -> str:
        inputs = _verdict_inputs()
        for key, value in changes.items():
            inputs[key] = value
        return sp.verdict_of(**inputs)

    zero = {"episodes": 1, "single": 0, "left_out": 0, "raw_rows": 1, "raw_left_out": 0}
    odd = {"episodes": 1, "single": 1, "left_out": 1, "raw_rows": 2, "raw_left_out": 1}
    freed = {"real": {"freed_at_most": 0}, "generated": {"freed_at_most": 1}}

    assert word() == sp.GO
    assert word(weeks=freed) == sp.WEEKS_MOVE
    assert word(cases_gained=[]) == sp.NO_GAIN
    assert word(noise_missed=["G30"]) == sp.NOISE_MISSED
    assert word(cases_lost=["R21"]) == sp.LOST_CASE
    assert word(true_lost=1) == sp.TRUE_LOST
    assert word(labels_complete=False) == sp.NOT_COMPARABLE
    assert word(noise={"real": dict(odd), "generated": dict(odd)}) == sp.NOT_COMPARABLE
    assert word(noise={"real": dict(zero), "generated": dict(zero)}) == sp.NO_SINGLE
    assert word(ran=False) == sp.NOT_RUN
    reached = {word(), word(weeks=freed), word(cases_gained=[]), word(noise_missed=["G30"]),
               word(cases_lost=["R21"]), word(true_lost=1), word(labels_complete=False),
               word(noise={"real": dict(zero), "generated": dict(zero)}), word(ran=False)}
    assert reached == set(sp.VERDICTS)

    # two conditions at once: the earlier word
    assert word(weeks=freed, cases_gained=["R13"]) == sp.WEEKS_MOVE
    assert word(weeks=freed, cases_gained=[]) == sp.NO_GAIN
    assert word(cases_lost=["R21"], cases_gained=[]) == sp.LOST_CASE
    assert word(cases_lost=["R21"], noise_missed=["G30"]) == sp.LOST_CASE
    assert word(noise_missed=["G30"], cases_gained=[]) == sp.NOISE_MISSED
    assert word(true_lost=2, cases_lost=["R21"]) == sp.TRUE_LOST
    assert word(labels_complete=False, true_lost=1) == sp.NOT_COMPARABLE
    assert word(noise={"real": dict(zero), "generated": dict(zero)}, labels_complete=False) == sp.NO_SINGLE
    assert word(ran=False, true_lost=1, cases_lost=["R21"]) == sp.NOT_RUN
    # one upload with a left-out episode is enough
    assert word(noise={"real": dict(zero), "generated": _verdict_inputs()["noise"]["generated"]}) == sp.GO

    # through the report: a missing upload or probe value reads not_run, every value None
    cases_path = _write_cases(tmp_path / "set", [_case("R13", "real", "normal", start_h=WEEK_H,
                                                       end_h=2 * WEEK_H, episodes="0")])
    for raw in (None, {"errors": {}, "real": _upload([])}, _raw({**_upload([]), "probe": None})):
        report = sp.build_report(cases_path, raw)
        assert report["verdict"] == sp.NOT_RUN
        assert report["scores"]["today"] == {"passed": None, "cases": None}
        assert report["cases_gained"] is None and report["true_lost"] is None
        assert report["noise"]["real"]["left_out"] is None and report["weeks"]["real"]["freed_at_most"] is None
    report = sp.build_report(cases_path, _raw(_upload([_ep("air", 3, 4, ["noise"])], labelled=[], complete=True)))
    assert report["verdict"] == sp.NO_SINGLE


def test_report_is_counts_only(tmp_path) -> None:
    cases = [_case("R13", "real", "normal", start_h=WEEK_H, end_h=2 * WEEK_H, episodes="0"),
             _case("G30", "generated", "noise", start_h=WEEK_H, end_h=WEEK_H + 24, episodes="1+")]
    cases_path = _write_cases(tmp_path / "set", cases)
    real = [_ep("air", WEEK_H + 30, WEEK_H + 30, ["noise"])]
    gen = [_ep("air", WEEK_H + 3, WEEK_H + 3, ["noise"]), _ep("air", WEEK_H + 5, WEEK_H + 7, ["noise"])]
    labelled = [_label("stuck_tolerant", "air", 10, 12, "false")]
    report = sp.build_report(cases_path, _raw(_upload(real, labelled=labelled, complete=True), _upload(gen)))

    sp.check_counts_only(report)
    assert report["cases"] and report["weeks"]["real"]["list"]              # entries to put a value into
    text = json.dumps(report)
    assert "2026-" not in text and "T00:" not in text
    assert set(report) == {"rule", "set_version", "cases_sha256", "commit", "verdict", "target", "target_gained",
                           "scores", "cases_gained", "cases_lost", "noise", "labels", "noise_words", "true_lost",
                           "noise_missed", "cases", "weeks"}

    with_time = copy.deepcopy(report)
    with_time["weeks"]["real"]["list"][0]["start"] = real[0]["start"]
    with pytest.raises(ValueError):
        sp.check_counts_only(with_time)
    with_time = copy.deepcopy(report)
    with_time["cases"][0]["start"] = real[0]["start"]
    with pytest.raises(ValueError):
        sp.check_counts_only(with_time)
    with_float = copy.deepcopy(report)
    with_float["noise"]["real"]["episodes"] = 0.5
    with pytest.raises(ValueError):
        sp.check_counts_only(with_float)


# ---------------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------------


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_measure(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("measure must not run")

    monkeypatch.setattr(sp, "measure", no_measure)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert sp.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert sp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,air\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert sp.main(["--out-dir", str(REPO_ROOT / "snp_out")]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.FORCE_OFF_ENV, "1")
    assert sp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


def test_the_command_writes_the_report_and_keeps_the_raw_file_in_the_work_directory(monkeypatch, tmp_path,
                                                                                    capsys) -> None:
    cases = [_case("R13", "real", "normal", start_h=WEEK_H, end_h=2 * WEEK_H, episodes="0")]
    cases_path = _write_cases(tmp_path / "set", cases)
    raw = _raw(_upload([_ep("air", WEEK_H + 30, WEEK_H + 30, ["noise"])], labelled=[], complete=True))
    calls: list[tuple[str, str]] = []

    def fake_measure(tenant: Any, cases_arg: Any) -> dict[str, Any]:
        calls.append((str(tenant), str(cases_arg)))
        return copy.deepcopy(raw)

    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,air\n", encoding="utf-8")
    monkeypatch.setattr(sp, "measure", fake_measure)
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert sp.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    assert calls == [(str(tenant), str(cases_path))]

    text = (out / sp.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n")
    written = json.loads(text)
    sp.check_counts_only(written)
    assert written["verdict"] == sp.WEEKS_MOVE and written["cases_gained"] == ["R13"]
    assert "2026-" not in text
    assert json.loads((out / sp.WORK_DIR_NAME / "raw.json").read_text(encoding="utf-8")) == raw

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("single noise probe: verdict=weeks_move rule=SR1 target=R13 ")
    for part in ("today=0/1", "without_single=1/1", "cases_gained=R13", "cases_lost=-", "target_gained=True",
                 "true_lost=0", "noise_missed=-", "freed_at_most[real]=1", "freed_at_most[generated]=0"):
        assert part in lines[0]
    assert [ln.split()[1] for ln in lines if ln.startswith("noise ")] == ["real", "generated"]
    assert sum(1 for ln in lines if ln.startswith("labels ")) == 1
    assert [ln.split()[1] for ln in lines if ln.startswith("case ")] == ["R13"]
    assert [ln for ln in lines if ln.startswith("week ")] == [
        "week real week=1 single=1 other_anomaly=0 alert_site=0 screen=0"]
    assert not any("2026-" in ln for ln in lines[:-1])


def test_probe_through_the_upload_returns_a_raw_result() -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=sp.make_probe(labels=True))
    raw = result["probe"]
    assert isinstance(raw["anomaly_rows"], list)       # empty lists are accepted
    assert isinstance(raw["alert_rows"], list)
    assert isinstance(raw["screen_rows"], list)
    assert isinstance(raw["labelled"], list) and isinstance(raw["labels_complete"], bool)
    for row in raw["anomaly_rows"]:
        assert set(row) == {"channels", "sources", "start", "end", "ongoing", "linked", "readings"}
        assert row["readings"] is None or isinstance(row["readings"], int)
    for row in raw["alert_rows"] + raw["screen_rows"]:
        assert set(row) == {"start", "end", "ongoing"}
    for row in raw["labelled"]:
        assert row["detector_id"] in sp.LABELLED and row["label"] in (*sp.LABEL_WORDS, None)
    json.dumps(raw)                                    # the raw file can hold it
