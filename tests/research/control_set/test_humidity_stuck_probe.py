"""Tests for the humidity stuck probe: rule HL1 and its counts-only report (ADR-101 section 11.16; T-HL-1).

No tenant data. Cases, types, episodes, bindings and labelled rows are hand-built with made-up channel keys
(``rh_a``, ``rh_b``, ``t_a``, ...); the quantity decides the scope, never the key. Timestamps come from a closed
formula (:func:`_t`: day and hour after a fixed Monday). One test uploads fixture A through the product with the
probe and asserts the shape of what it returns, never a count.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import pytest

from tests.research.control_set import humidity_stuck_probe as hl
from tests.research.control_set import noise_probe, run, schema

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
ORIGIN = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)      # a Monday
SITE, ANOMALY = "site_detector_episodes", "anomaly_episodes"
RH = "relative_humidity"
INVENTORY = [("rh_a", RH), ("rh_b", RH), ("t_a", "air_temperature")]


def _t(day: float, hour: float = 0.0) -> str:
    """ISO text of ``ORIGIN + day days + hour hours``."""
    return (ORIGIN + dt.timedelta(days=day, hours=hour)).isoformat()


def _ep(channels: list[str] | str, day: float, start_h: float, end_h: float, sources: list[str] | str, *,
        table: str = SITE, mode: str | None = "shadow") -> dict[str, Any]:
    chans = [channels] if isinstance(channels, str) else list(channels)
    srcs = [sources] if isinstance(sources, str) else list(sources)
    return {"channels": chans, "start": _t(day, start_h), "end": _t(day, end_h), "sources": srcs, "table": table,
            "mode": mode if table == SITE else None, "ongoing": False}


def _binding(channel: str, quantity: str, role: str = "indoor_sensor", status: str = "measured") -> dict[str, str]:
    return {"channel": channel, "role": role, "quantity": quantity, "status": status}


def _row(channels: list[str] | str, day: float, start_h: float, end_h: float, label: str | None, *,
         detector_id: str = "stuck_tolerant", start: str | None = None) -> dict[str, Any]:
    chans = [channels] if isinstance(channels, str) else list(channels)
    return {"detector_id": detector_id, "binding_key": f"{detector_id}:{'+'.join(chans)}", "channels": chans,
            "start": start if start is not None else _t(day, start_h), "end": _t(day, end_h), "label": label}


def _case(cid: str, kind: str, ctype: str, *, channels: list[str], episodes: str, day: int,
          silent: list[str] | None = None) -> dict[str, Any]:
    period = {"start": _t(day), "end": _t(day + 1)}
    return {"id": cid, "kind": kind, "type": ctype, "title": "Hand made case", "channels": list(channels),
            "period": dict(period),
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": list(silent or []),
                         "count_types": ["*"], "period": dict(period), "tolerance_start_hours": 1,
                         "tolerance_end_hours": 1},
            "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
            "note": "", "chart_panels": None if kind == "generated" else [list(channels) + list(silent or [])],
            "generated": {"family": "stuck", "variant": "default", "week": day // 7, "day": day % 7}
            if kind == "generated" else None}


def _write_cases(root: Path, cases: list[dict[str, Any]]) -> Path:
    doc = {"set_version": 3, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _auto_labels(eps: list[dict[str, Any]], word: str = "false") -> list[dict[str, Any]]:
    """One labelled row per stored site row of the labelled kinds (their start as the label path writes it)."""
    return [{"detector_id": e["sources"][0], "binding_key": f"{e['sources'][0]}:{'+'.join(e['channels'])}",
             "channels": list(e["channels"]), "start": e["start"], "end": e["end"], "label": word}
            for e in eps if e["table"] == SITE and len(e["sources"]) == 1 and e["sources"][0] in hl.LABELLED]


def _views(inventory: list[tuple[str, str]], state: str = "shadow") -> list[dict[str, Any]]:
    return [{"detector_id": "stuck_tolerant", "channels": [ch], "state": state, "reason": "budget not met",
             "clean_weeks_used": 3, "weeks": [1, 2, 3]} for ch, _ in inventory]


def _upload(eps: list[dict[str, Any]], inventory: list[tuple[str, str]], *, labelled: Any, complete: Any,
            views: list[dict[str, Any]] | None, rows: list[dict[str, Any]] | None) -> dict[str, Any]:
    return {
        "episodes": copy.deepcopy(eps),
        "meta": {"file_start": _t(0), "file_end": _t(42), "calibration": views if views is not None
                 else _views(inventory)},
        "probe": {"bindings": [_binding(ch, q) for ch, q in inventory], "detector_rows": list(rows or []),
                  "labelled": labelled, "labels_complete": complete},
    }


def _raw(real_eps: list[dict[str, Any]], gen_eps: list[dict[str, Any]] | None = None, *,
         inventory: list[tuple[str, str]] = INVENTORY, labelled: Any = "auto", complete: Any = True,
         views: list[dict[str, Any]] | None = None, gen_views: list[dict[str, Any]] | None = None,
         rows: list[dict[str, Any]] | None = None, gen_rows: list[dict[str, Any]] | None = None,
         generated_ids: tuple[str, ...] = ()) -> dict[str, Any]:
    labels = _auto_labels(real_eps) if labelled == "auto" else labelled
    return {
        "tenant_sha256": "0" * 8,
        "channel_keys": sorted(ch for ch, _ in inventory),
        "injection": {gid: {"samples": 12, "clipped": 0, "weakened": False, "not_injected": False}
                      for gid in generated_ids},
        run.REAL: _upload(real_eps, inventory, labelled=labels, complete=complete, views=views, rows=rows),
        run.GENERATED: _upload(gen_eps or [], inventory, labelled=None, complete=None, views=gen_views,
                               rows=gen_rows),
        "errors": {},
    }


def _case_entry(report: dict[str, Any], cid: str) -> dict[str, Any]:
    found = [c for c in report["cases"] if c["id"] == cid]
    assert len(found) == 1
    return found[0]


# ---------------------------------------------------------------------------
# rule HL1
# ---------------------------------------------------------------------------


def test_the_scope_is_every_channel_of_the_quantity_and_never_a_key() -> None:
    bindings = [
        _binding("rh_west", RH),
        _binding("rh_east", RH, role="outdoor_sensor", status="estimated"),   # role and status are not read
        _binding("humidity", "air_temperature"),                             # the vendor key, another quantity
        _binding("hd_1", "humidity_deficit"),
        _binding("t_a", "air_temperature"),
    ]
    scope = hl.scope_of(bindings)
    assert scope == ["rh_east", "rh_west"]
    assert "humidity" not in scope and "hd_1" not in scope
    # an episode of the kind on the key `humidity` stays: that key is not of the quantity
    on_key = _ep("humidity", 1, 0, 4, "stuck_tolerant")
    assert not hl.is_left_out(on_key, scope)
    assert hl.is_left_out(_ep("rh_west", 1, 0, 4, "stuck_tolerant"), scope)
    assert hl.scope_of([_binding("humidity", "humidity_deficit")]) == []


def test_only_site_rows_of_the_kind_on_exactly_one_scope_channel_are_left_out() -> None:
    scope = ["rh_a", "rh_b"]
    left_a = _ep("rh_a", 1, 0, 4, "stuck_tolerant")
    left_b = _ep("rh_b", 2, 0, 4, "stuck_tolerant")
    stays = [
        _ep("rh_a", 3, 0, 4, "stuck_tolerant", table=ANOMALY),                 # anomaly_episodes with the source
        _ep("rh_a", 4, 0, 4, "pinned_at_limit"),                              # another kind on the channel
        _ep("t_a", 5, 0, 4, "stuck_tolerant"),                                # the kind on another channel
        _ep("rh_a", 6, 0, 4, ["stuck_tolerant", "pair_air_canopy"]),          # a second source
        _ep(["rh_a", "t_a"], 7, 0, 4, "stuck_tolerant"),                      # a second channel
    ]
    episodes = [stays[0], left_a, stays[1], stays[2], left_b, stays[3], stays[4]]
    before = copy.deepcopy(episodes)
    kept, left = hl.split_episodes(episodes, scope)
    assert left == [left_a, left_b]
    assert kept == stays
    assert episodes == before                                                 # the input is not changed
    assert [hl.is_left_out(e, scope) for e in stays] == [False] * 5
    assert hl.is_left_out(left_a, scope) and hl.is_left_out(left_b, scope)
    assert hl.split_episodes(episodes, []) == (episodes, [])


def test_the_arm_scores_the_same_cases_without_the_left_out_rows(tmp_path) -> None:
    cases = [
        _case("R02", "real", "normal", channels=["rh_a"], episodes="0", day=7),
        _case("R03", "real", "temperature_stuck", channels=["t_a"], episodes="1+", day=14),
    ]
    real = [
        _ep("rh_a", 7, 2, 5, "stuck_tolerant"),
        _ep("rh_a", 7, 9, 12, "stuck_tolerant"),
        _ep("t_a", 14, 3, 8, "stuck_tolerant"),
    ]
    report = hl.build_report(_write_cases(tmp_path, cases), _raw(real))
    assert report["scope"] == {"real": ["rh_a", "rh_b"], "generated": ["rh_a", "rh_b"]}
    assert report["scores"] == {"today": {"passed": 1, "cases": 2}, "without_humidity": {"passed": 2, "cases": 2}}
    assert report["cases_gained"] == ["R02"] and report["cases_lost"] == []
    silent = _case_entry(report, "R02")
    assert (silent["result_today"], silent["result_arm"]) == ("fail", "pass")
    assert (silent["matched_today"], silent["matched_arm"]) == (2, 0)
    assert silent["stuck_by_channel_today"] == {"rh_a": 2} and silent["stuck_by_channel_arm"] == {}
    other = _case_entry(report, "R03")
    assert (other["result_today"], other["result_arm"]) == ("pass", "pass")
    assert other["by_source_today"] == other["by_source_arm"] == {"stuck_tolerant": 1}
    assert other["stuck_by_channel_today"] == other["stuck_by_channel_arm"] == {"t_a": 1}
    assert other["left_out"] == 0
    assert report["dropped"]["real"] == {"rows": 2, "by_mode": {"alert": 0, "shadow": 2, "other": 0},
                                         "by_channel": {"rh_a": 2}}
    assert report["silent_case_reduced"] == []
    assert report["verdict"] == "go"


def test_a_silent_case_that_still_fails_with_fewer_rows_is_reduced_and_not_gained(tmp_path) -> None:
    cases = [_case("R06", "real", "normal", channels=["rh_a"], episodes="0", day=9)]
    real = [
        _ep("rh_a", 9, 1, 3, "stuck_tolerant"),
        _ep("rh_a", 9, 6, 8, "stuck_tolerant"),
        _ep(["rh_a", "t_a"], 9, 10, 14, "pair_air_canopy"),
    ]
    report = hl.build_report(_write_cases(tmp_path, cases), _raw(real))
    entry = _case_entry(report, "R06")
    assert (entry["result_today"], entry["result_arm"]) == ("fail", "fail")
    assert report["silent_case_reduced"] == [
        {"id": "R06", "matched_today": 3, "matched_arm": 1, "remaining_by_source": {"pair_air_canopy": 1}}]
    assert report["cases_gained"] == []
    assert report["verdict"] == "no_gain"


def test_a_case_that_passes_only_on_a_left_out_row_is_lost(tmp_path) -> None:
    cases = [
        _case("R07", "real", "humidity_stuck", channels=["rh_a"], episodes="1+", day=11),
        _case("R09", "real", "normal", channels=["rh_b"], episodes="0", day=20),
    ]
    real = [_ep("rh_a", 11, 4, 9, "stuck_tolerant"), _ep("rh_b", 20, 4, 9, "stuck_tolerant")]
    report = hl.build_report(_write_cases(tmp_path, cases), _raw(real))
    entry = _case_entry(report, "R07")
    assert (entry["result_today"], entry["result_arm"]) == ("pass", "fail")
    assert entry["left_out"] == 1
    assert report["cases_lost"] == ["R07"]
    assert report["cases_gained"] == ["R09"]                  # a gain elsewhere does not hide the loss
    assert report["verdict"] == "lost_case"


def test_every_true_row_on_the_channel_is_lost_and_its_cover_is_by_source(tmp_path) -> None:
    scope = ["rh_a", "rh_b"]
    covered = _row("rh_a", 1, 0, 6, "true")
    uncovered = _row("rh_b", 2, 0, 6, "true")
    outside = _row("t_a", 3, 0, 6, "true")
    false_row = _row("rh_a", 4, 0, 6, "false")
    pair_true = _row(["rh_a", "t_a"], 5, 0, 6, "true", detector_id="pair_air_canopy")
    labelled = [covered, uncovered, outside, false_row, pair_true]
    arm = [
        _ep("rh_a", 1, 6, 9, "pinned_at_limit"),        # touches the covered row at its end (closed spans)
        _ep("t_a", 2, 1, 3, "statistical"),             # overlaps the uncovered row on another channel only
        _ep("rh_b", 1, 20, 23, "pinned_at_limit"),      # on the channel, but ends before the row starts
    ]
    assert hl.in_scope_rows(labelled, scope) == [covered, uncovered, false_row]
    assert hl.cover_of(covered, arm) == ["pinned_at_limit"]
    assert hl.cover_of(uncovered, arm) == []
    lost, cover = hl.lost_true(labelled, scope, arm)
    assert lost == 2
    assert cover == {"uncovered": 1, "by_source": {"pinned_at_limit": 1}}

    # through the report: the left-out rows are the labelled in-scope rows, and the true ones are lost
    cases = [_case("R02", "real", "normal", channels=["t_a"], episodes="0", day=30)]
    real = [_ep("rh_a", 1, 0, 6, "stuck_tolerant"), _ep("rh_a", 1, 6, 9, "pinned_at_limit"),
            _ep("rh_b", 2, 0, 6, "stuck_tolerant"), _ep("rh_a", 4, 0, 6, "stuck_tolerant"),
            _ep("t_a", 3, 0, 6, "stuck_tolerant")]
    labels = [covered, uncovered, false_row, outside]
    report = hl.build_report(_write_cases(tmp_path, cases), _raw(real, labelled=labels))
    assert report["true_lost"] == 2
    assert report["true_lost_cover"] == {"uncovered": 1, "by_source": {"pinned_at_limit": 1}}
    assert report["labels"]["in_scope_rows"] == report["dropped"]["real"]["rows"] == 3
    assert report["labels"]["stuck_tolerant"] == {"true": 3, "false": 1, "unclear": 0}
    assert report["labels"]["stuck_by_channel"] == [
        {"channel": "rh_a", "quantity": RH, "in_scope": True, "true": 1, "false": 1, "unclear": 0},
        {"channel": "rh_b", "quantity": RH, "in_scope": True, "true": 1, "false": 0, "unclear": 0},
        {"channel": "t_a", "quantity": "air_temperature", "in_scope": False, "true": 1, "false": 0, "unclear": 0},
    ]
    assert report["verdict"] == "true_lost"


def test_labels_that_are_not_the_left_out_rows_read_not_comparable(tmp_path) -> None:
    cases = [_case("R02", "real", "normal", channels=["rh_a"], episodes="0", day=7)]
    real = [_ep("rh_a", 7, 2, 5, "stuck_tolerant"), _ep("rh_b", 8, 2, 5, "stuck_tolerant")]
    path = _write_cases(tmp_path, cases)
    assert hl.build_report(path, _raw(real))["verdict"] == "go"                     # the control
    one_short = _auto_labels(real)[:1]
    report = hl.build_report(path, _raw(real, labelled=one_short))
    assert (report["labels"]["in_scope_rows"], report["dropped"]["real"]["rows"]) == (1, 2)
    assert report["verdict"] == "not_comparable"
    report = hl.build_report(path, _raw(real, complete=False))
    assert report["labels"]["complete"] is False
    assert report["verdict"] == "not_comparable"


def test_the_kind_budget_is_summed_over_the_bindings_with_and_without_the_channel() -> None:
    from src.config import SITE_DETECTOR_BUDGET_MEDIAN, SITE_DETECTOR_BUDGET_P90
    from src.models.site_detection.budget import budget_stats, meets_budget

    inside = int(math.floor(SITE_DETECTOR_BUDGET_MEDIAN))          # a weekly count inside the budget
    over = int(math.floor(SITE_DETECTOR_BUDGET_P90)) + 1           # a weekly count over the p90 budget
    assert inside >= 1 and 2 * inside > SITE_DETECTOR_BUDGET_MEDIAN and inside <= SITE_DETECTOR_BUDGET_P90
    weeks = [_t(7 * w) for w in range(4)]

    def row(channels: list[str], count: int, week_keys: list[str] = weeks) -> dict[str, Any]:
        return {"binding_key": "stuck_tolerant:" + "+".join(channels), "channels": channels, "state": "shadow",
                "week_counts": {k: count for k in week_keys}}

    scope = ["rh_a"]
    # over the budget with the scope binding, inside it without: moves
    assert hl.kind_budget([row(["t_a"], inside), row(["rh_a"], over)], scope) == \
        {"all": False, "without": True, "moves": True}
    # two bindings each inside the budget whose per-week sum is over it: the kind does not meet it
    a, b = row(["t_a"], inside), row(["t_b"], inside)
    assert meets_budget(budget_stats(list(a["week_counts"].values()))) is True
    assert meets_budget(budget_stats(list(b["week_counts"].values()))) is True
    assert hl.kind_budget([a, b], scope) == {"all": False, "without": False, "moves": False}
    # the same counts on weeks that do not meet are summed per week key: each week stays inside
    c = row(["t_b"], inside, [_t(7 * w) for w in range(4, 8)])
    assert hl.kind_budget([a, c], scope)["all"] is True
    # a scope binding alone: nothing left to sum without it
    assert hl.kind_budget([row(["rh_a"], inside)], scope) == {"all": True, "without": None, "moves": False}
    # rows without week counts are not summed; a binding on two channels is not the scope's
    empty = {"binding_key": "x", "channels": ["rh_a"], "state": "shadow", "week_counts": {}}
    assert hl.kind_budget([empty], scope) == {"all": None, "without": None, "moves": False}
    assert hl.kind_budget([row(["rh_a", "t_a"], over)], scope) == {"all": False, "without": False, "moves": False}


def test_a_left_out_row_in_alert_mode_reads_not_shadow(tmp_path) -> None:
    cases = [_case("R02", "real", "normal", channels=["t_a"], episodes="0", day=30)]
    path = _write_cases(tmp_path, cases)
    shadow = [_ep("rh_a", 7, 2, 5, "stuck_tolerant")]
    assert hl.build_report(path, _raw(shadow))["verdict"] == "no_gain"              # the control
    alert = [_ep("rh_a", 7, 2, 5, "stuck_tolerant", mode="alert")]
    report = hl.build_report(path, _raw(alert))
    assert report["dropped"]["real"]["by_mode"] == {"alert": 1, "shadow": 0, "other": 0}
    assert report["verdict"] == "not_shadow"
    # a mode outside alert and shadow (None included) on the generated upload
    report = hl.build_report(path, _raw(shadow, [_ep("rh_b", 8, 2, 5, "stuck_tolerant", mode=None)]))
    assert report["dropped"]["generated"]["by_mode"] == {"alert": 0, "shadow": 0, "other": 1}
    assert report["verdict"] == "not_shadow"


def test_stuck_rows_per_channel_and_left_out_rows_are_counted_per_case(tmp_path) -> None:
    cases = [
        _case("R08", "real", "humidity_stuck", channels=["rh_a", "t_a"], episodes="1+", day=10),
        _case("G02", "generated", "humidity_stuck", channels=["rh_a"], episodes="1+", day=15),
        _case("R11", "real", "normal", channels=["missing_key"], episodes="0", day=25),
    ]
    first = _ep("rh_a", 10, 1, 3, "stuck_tolerant")
    second = _ep("rh_a", 10, 5, 7, "stuck_tolerant")
    real = [first, second, _ep("t_a", 10, 2, 9, "stuck_tolerant"), _ep(["rh_a", "t_a"], 10, 2, 4, "pair_air_canopy"),
            _ep("rh_b", 25, 2, 4, "stuck_tolerant")]
    # the same instants written in other text forms: an offset and a space instead of the T
    same_first = (ORIGIN + dt.timedelta(days=10, hours=1)).astimezone(dt.timezone(dt.timedelta(hours=2)))
    assert same_first.isoformat() != first["start"]
    labels = [
        _row("rh_a", 10, 1, 3, "true", start=same_first.isoformat()),
        _row("rh_a", 10, 5, 7, "false", start=(ORIGIN + dt.timedelta(days=10, hours=5)).isoformat(sep=" ")),
        _row("t_a", 10, 2, 9, "true"),
        _row("rh_b", 25, 2, 4, "true"),
    ]
    gen = [_ep("rh_a", 15, 3, 6, "stuck_tolerant")]
    raw = _raw(real, gen, labelled=labels, generated_ids=("G02",))
    assert "missing_key" not in raw["channel_keys"]            # R11 reads error / channel_missing
    report = hl.build_report(_write_cases(tmp_path, cases), raw)
    entry = _case_entry(report, "R08")
    assert entry["stuck_by_channel_today"] == {"rh_a": 2, "t_a": 1}
    assert entry["stuck_by_channel_arm"] == {"t_a": 1}
    assert entry["left_out"] == 2
    assert entry["left_out_true"] == 1
    gen_entry = _case_entry(report, "G02")
    assert gen_entry["left_out"] == 1 and gen_entry["left_out_true"] is None
    assert gen_entry["stuck_by_channel_today"] == {"rh_a": 1} and gen_entry["stuck_by_channel_arm"] == {}
    error_entry = _case_entry(report, "R11")
    assert error_entry["result_today"] == "error"
    assert [error_entry[k] for k in ("stuck_by_channel_today", "stuck_by_channel_arm", "left_out",
                                     "left_out_true")] == [None, None, None, None]
    assert hl.same_row(first, labels[0]) and hl.same_row(second, labels[1])
    assert not hl.same_row(first, labels[1]) and not hl.same_row(first, _row("rh_b", 10, 1, 3, "true"))


def test_interplay_counts_the_episodes_two_cases_both_match(tmp_path) -> None:
    cases = [
        _case("R01", "real", "humidity_stuck", channels=["rh_a"], episodes="1+", day=10),
        _case("R04", "real", "humidity_stuck", channels=["rh_a"], episodes="1+", day=11),
        _case("G05", "generated", "humidity_stuck", channels=["rh_a"], episodes="1+", day=15),
    ]
    real = [
        _ep("rh_a", 10, 20, 30, "stuck_tolerant"),       # both windows; left out
        _ep("rh_a", 10, 22, 28, "pinned_at_limit"),      # both windows; kept
        _ep("rh_a", 10, 2, 4, "pinned_at_limit"),        # R01 only
        _ep("t_a", 10, 20, 30, "statistical"),           # neither: another channel
    ]
    report = hl.build_report(_write_cases(tmp_path, cases), _raw(real, generated_ids=("G05",)))
    assert report["interplay"]["ids"] == ["R01", "R04", "G05"]
    assert report["interplay"]["shared"] == [{"a": "R01", "b": "R04", "today": 2, "arm": 1}]
    # only the ids cases.json holds
    report = hl.build_report(_write_cases(tmp_path / "two", cases[1:]), _raw(real, generated_ids=("G05",)))
    assert report["interplay"] == {"ids": ["R04", "G05"], "shared": []}


def test_each_verdict_word_is_reached_in_order(tmp_path) -> None:
    def base() -> dict[str, Any]:
        quiet = {"alert": 0, "shadow": 0, "other": 0}
        return {"ran": True, "bindings_real": [{"in_scope": False}, {"in_scope": True}],
                "labels": {"complete": True, "in_scope_rows": 2},
                "dropped": {"real": {"rows": 2, "by_mode": {**quiet, "shadow": 2}},
                            "generated": {"rows": 0, "by_mode": dict(quiet)}},
                "cases_lost": [], "true_lost": 0, "cases_gained": ["R02"],
                "budget": {"real": {"all": True, "without": True, "moves": False},
                           "generated": {"all": None, "without": None, "moves": False}}}

    def moves(d):
        d["budget"]["generated"]["moves"] = True

    def no_gain(d):
        d["cases_gained"] = []

    def true_lost(d):
        d["true_lost"] = 1

    def lost(d):
        d["cases_lost"] = ["R03"]

    def alert(d):
        d["dropped"]["generated"]["by_mode"]["other"] = 1

    def labels(d):
        d["labels"]["in_scope_rows"] = 1

    def binding(d):
        d["bindings_real"] = [{"in_scope": False}]

    def not_run(d):
        d["ran"] = False

    inputs = base()
    assert hl.verdict_of(**inputs) == "go"
    reached = ["go"]
    # each step adds the condition of the earlier word and keeps every later one: the earlier word wins
    for change, word in ((moves, "budget_moves"), (no_gain, "no_gain"), (true_lost, "true_lost"),
                         (lost, "lost_case"), (alert, "not_shadow"), (labels, "not_comparable"),
                         (binding, "no_binding"), (not_run, "not_run")):
        change(inputs)
        assert hl.verdict_of(**inputs) == word
        alone = base()
        change(alone)
        assert hl.verdict_of(**alone) == word
        reached.append(word)
    assert sorted(reached) == sorted(hl.VERDICTS)
    assert reached[::-1] == list(hl.VERDICTS)
    # the other conditions of not_comparable, not_shadow and budget_moves
    d = base()
    d["labels"]["complete"] = False
    assert hl.verdict_of(**d) == "not_comparable"
    d = base()
    d["dropped"]["real"]["by_mode"]["alert"] = 1
    assert hl.verdict_of(**d) == "not_shadow"
    d = base()
    d["budget"]["real"]["moves"] = True
    assert hl.verdict_of(**d) == "budget_moves"

    # through the report: an upload without its probe value reads not_run, and the report stays counts only
    cases = [_case("R02", "real", "normal", channels=["rh_a"], episodes="0", day=7)]
    raw = _raw([_ep("rh_a", 7, 2, 5, "stuck_tolerant")])
    raw["generated"]["probe"] = None
    report = hl.build_report(_write_cases(tmp_path, cases), raw)
    assert report["verdict"] == "not_run"
    assert report["scores"] == {"today": None, "without_humidity": None}
    assert report["cases_gained"] is None and report["scope"]["generated"] is None
    raw = _raw([_ep("rh_a", 7, 2, 5, "stuck_tolerant")])
    raw["real"] = None
    assert hl.build_report(_write_cases(tmp_path, cases), raw)["verdict"] == "not_run"
    # no stored stuck_tolerant binding on a channel of the quantity on the real upload
    raw = _raw([_ep("rh_a", 7, 2, 5, "stuck_tolerant")], views=_views([("t_a", "air_temperature")]))
    report = hl.build_report(_write_cases(tmp_path, cases), raw)
    assert [b["in_scope"] for b in report["bindings"]["real"]] == [False]
    assert report["verdict"] == "no_binding"


def _full_raw() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cases = [
        _case("R01", "real", "humidity_stuck", channels=["rh_a"], episodes="1+", day=10),
        _case("R04", "real", "humidity_stuck", channels=["rh_a"], episodes="1+", day=11),
        _case("R06", "real", "normal", channels=["rh_b"], episodes="0", day=20),
        _case("G05", "generated", "humidity_stuck", channels=["rh_a"], episodes="1+", day=15),
    ]
    real = [
        _ep("rh_a", 10, 20, 30, "stuck_tolerant"),
        _ep("rh_a", 10, 22, 28, "pinned_at_limit"),
        _ep("rh_b", 20, 1, 3, "stuck_tolerant"),
        _ep(["rh_b", "t_a"], 20, 4, 6, "pair_air_canopy"),
    ]
    weeks = {_t(7 * w): 1 for w in range(3)}
    rows = [{"binding_key": "stuck_tolerant:rh_a", "channels": ["rh_a"], "state": "shadow",
             "week_counts": dict(weeks)}]
    raw = _raw(real, [_ep("rh_a", 15, 3, 6, "stuck_tolerant")], generated_ids=("G05",), rows=rows, gen_rows=rows)
    raw["real"]["probe"]["labelled"][0]["label"] = "true"
    return cases, raw


def test_report_is_counts_only(tmp_path) -> None:
    cases, raw = _full_raw()
    report = hl.build_report(_write_cases(tmp_path, cases), raw)
    hl.check_counts_only(report)
    text = json.dumps(report)
    assert "2026-" not in text and report["cases"] and report["bindings"]["real"]
    assert report["bindings"]["real"][0] == {
        "channel": "rh_a", "quantity": RH, "in_scope": True, "state": "shadow", "reason": "budget not met",
        "weeks": [1, 2, 3], "rows": 1, "rows_by_mode": {"alert": 0, "shadow": 1, "other": 0}}
    assert report["bindings"]["real"][2]["in_scope"] is False                  # t_a
    for put_in in (
        lambda r: r["budget"]["real"].__setitem__(next(iter(raw["real"]["probe"]["detector_rows"][0]["week_counts"])), 1),
        lambda r: r["bindings"]["real"][0].__setitem__("level", 61.5),
        lambda r: r["cases"][0].__setitem__("start", raw["real"]["episodes"][0]["start"]),
    ):
        bad = copy.deepcopy(report)
        put_in(bad)
        with pytest.raises(ValueError):
            hl.check_counts_only(bad)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_upload(*args, **kwargs):
        raise AssertionError("no upload may start")

    monkeypatch.setattr(hl, "measure", no_upload)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert hl.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert hl.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert hl.main(["--out-dir", str(REPO_ROOT / "hl_out")]) == 3                # inside the repository
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.FORCE_OFF_ENV, "all")
    assert hl.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


def test_the_command_writes_the_report_and_keeps_the_raw_file_in_the_work_directory(monkeypatch, tmp_path,
                                                                                    capsys) -> None:
    cases, raw = _full_raw()
    cases_path = _write_cases(tmp_path / "set", cases)
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    calls: list[tuple[str, str]] = []

    def fake_measure(tenant_csv, cases_arg):
        calls.append((str(tenant_csv), str(cases_arg)))
        return copy.deepcopy(raw)

    monkeypatch.setattr(hl, "measure", fake_measure)
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert hl.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    assert calls == [(str(tenant), str(cases_path))]
    text = (out / hl.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n") and text.startswith("{\n \"rule\": \"HL1\"")
    written = json.loads(text)
    hl.check_counts_only(written)
    assert written["verdict"] in hl.VERDICTS and written["quantity"] == RH
    raw_path = out / hl.WORK_DIR_NAME / "raw.json"
    assert raw_path.is_file()
    assert "2026-" in raw_path.read_text(encoding="utf-8") and "2026-" not in text
    assert sorted(p.name for p in out.iterdir()) == sorted([hl.REPORT_FILE, hl.WORK_DIR_NAME])
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].startswith(f"humidity stuck probe: verdict={written['verdict']} rule=HL1 quantity={RH} ")
    for word in ("binding", "labels", "case", "silent_case_reduced", "interplay"):
        assert any(line.startswith(word + " ") for line in printed), word
    assert sum(line.startswith("case ") for line in printed) == len(cases)
    assert not any("2026-" in line for line in printed)


def test_the_constants_match_the_helpers_they_mirror() -> None:
    from tests.research.control_set import episodes
    from tests.research.product import real_data_check as rdc

    assert hl.TABLE_SITE == episodes.TABLE_SITE
    assert hl.LABELLED == noise_probe.LABELLED
    assert tuple(hl.LABEL_WORDS) == tuple(rdc.VERDICTS)


def test_probe_through_the_upload_returns_a_raw_result() -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=hl.make_probe(labels=True))
    raw = result["probe"]
    assert isinstance(raw["bindings"], list)             # empty lists are accepted
    assert isinstance(raw["detector_rows"], list)
    assert isinstance(raw["labelled"], list) and isinstance(raw["labels_complete"], bool)
    for b in raw["bindings"]:
        assert set(b) == {"channel", "role", "quantity", "status"}
    for r in raw["detector_rows"]:
        assert set(r) == {"binding_key", "channels", "state", "week_counts"}
        assert all(isinstance(k, str) and isinstance(v, int) for k, v in r["week_counts"].items())
    for row in raw["labelled"]:
        assert row["detector_id"] in hl.LABELLED and row["label"] in (*hl.LABEL_WORDS, None)
    json.dumps(raw)
