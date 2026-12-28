"""Tests of the control set's cases file, type names and validator (ADR-102 CS-1).

Rule tests build a valid document in memory, check that it is accepted, then break one field.
No test demands that a committed case is ``proposed``: Eugene's confirmations change labels later.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from tests.research.control_set import generated as control_generated
from tests.research.control_set import schema
from tests.research.injection import faults
from tests.research.injection.conftest import synthetic_frame
from tests.research.injection.weeks import CLEAN_WEEKS_TEST, week_start

ROLES_PATH = Path(__file__).resolve().parents[1] / "relation" / "tables" / "tenant_1_s_roles.json"
PLANNED_IDS = [f"R{i:02d}" for i in range(1, 15)] + [f"G{i:02d}" for i in range(1, 10)]


# ---------------------------------------------------------------------------
# In-memory builders
# ---------------------------------------------------------------------------

def _types_doc() -> dict:
    return {
        "types": {
            "stuck_fault": {"name": "stuck_fault", "target": "stuck"},
            "statistical": {"name": "statistical", "target": None},
            "spike": {"name": "spike", "target": "spike"},
            "pair_air_canopy": {"name": "pair_air_canopy", "target": "pair_divergence"},
            "setpoint_not_reached": {"name": "setpoint_not_reached", "target": "setpoint_not_reached"},
        },
        "sources": {"stuck_fault": "stuck_fault", "statistical": "statistical"},
    }


def _real(cid="R01", *, channels=("humidity",), start="2026-03-01T00:00:00+00:00",
          end="2026-03-02T00:00:00+00:00", episodes="1+", count_types=("*",), tol=(1, 1),
          silent=(), note="") -> dict:
    period = {"start": start, "end": end}
    return {
        "id": cid, "kind": "real", "type": "stuck_fault", "title": "Humidity flat",
        "channels": list(channels) + list(silent), "period": dict(period),
        "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": list(silent),
                     "count_types": list(count_types), "period": dict(period),
                     "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "F", "note": note,
        "chart_panels": [list(channels) + list(silent)], "generated": None,
    }


def _generated(cid="G01") -> dict:
    period = {"start": "2026-06-27T06:00:00+00:00", "end": "2026-06-27T06:05:00+00:00"}
    return {
        "id": cid, "kind": "generated", "type": "spike", "title": "Spike on the air",
        "channels": ["temperature"], "period": dict(period),
        "expected": {"episodes": "1+", "channels": ["temperature"], "silent_channels": [],
                     "count_types": ["*"], "period": dict(period),
                     "tolerance_start_hours": 1, "tolerance_end_hours": 1},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "INJ", "note": "", "chart_panels": None,
        "generated": {"family": "spike", "variant": "default", "week": 25, "day": 3},
    }


def _doc(*cases) -> dict:
    return {
        "set_version": 1, "timezone": "UTC", "generated_seed": 0,
        "sources": {"F": "findings", "INJ": "tests/research/injection/faults.py"},
        "cases": list(cases) if cases else [_real(), _generated()],
    }


def _accepts(doc, types=None) -> None:
    schema.validate_cases(doc, types if types is not None else _types_doc())


def _rejects(doc, *fragments, types=None) -> str:
    with pytest.raises(ValueError) as err:
        _accepts(doc, types)
    message = str(err.value)
    for fragment in fragments:
        assert fragment in message, message
    return message


@pytest.fixture
def doc() -> dict:
    d = _doc()
    _accepts(d)  # the base document is valid; every rule test breaks one field of it
    return d


def _case(d, cid) -> dict:
    return next(c for c in d["cases"] if c["id"] == cid)


@pytest.fixture(scope="module")
def committed() -> dict:
    return schema.load_cases()


@pytest.fixture(scope="module")
def committed_types() -> dict:
    return schema.load_types()


# ---------------------------------------------------------------------------
# The committed files
# ---------------------------------------------------------------------------

def test_committed_cases_and_types_files_are_valid(committed, committed_types):
    # load_* validate; re-run explicitly so the test names what it checks
    schema.validate_types(committed_types)
    schema.validate_cases(committed, committed_types)
    assert len(committed["cases"]) == 23
    assert len(committed_types["types"]) == 18
    assert schema.conflicts(committed["cases"]) == []
    assert len(schema.file_sha256(schema.CASES_PATH)) == 64


def test_set_has_the_planned_ids(committed):
    ids = [c["id"] for c in committed["cases"]]
    assert sorted(ids) == sorted(PLANNED_IDS)
    assert len(ids) == len(set(ids)) == 23
    assert {c["id"] for c in committed["cases"] if c["kind"] == "real"} == set(PLANNED_IDS[:14])
    assert {c["id"] for c in committed["cases"] if c["kind"] == "generated"} == set(PLANNED_IDS[14:])


def test_real_case_channels_are_known_channel_keys(committed):
    known = {ch["channel_key"] for ch in json.loads(ROLES_PATH.read_text())["channels"]}
    assert {"temperature", "calculated_heating_temp", "outdoor_temp", "measured_pipe_1_temp"} <= known
    real = [c for c in committed["cases"] if c["kind"] == "real"]
    assert len(real) == 14
    for case in real:
        used = set(case["channels"]) | set(case["expected"]["channels"]) | set(case["expected"]["silent_channels"])
        used |= {ch for panel in case["chart_panels"] for ch in panel}
        assert used, case["id"]
        assert used <= known, (case["id"], sorted(used - known))


def test_generated_case_periods_equal_the_harness_schedule(committed):
    generated = [c for c in committed["cases"] if c["kind"] == "generated"]
    assert len(generated) == 9
    for case in generated:
        g = case["generated"]
        day = (week_start(g["week"]) + pd.Timedelta(days=g["day"] - 1)).date()
        events = [e for e in faults.schedule_events(g["family"], g["variant"])
                  if e.week == g["week"] and e.onset.date() == day]
        assert len(events) == 1, (case["id"], events)
        event = events[0]
        onset, end = pd.Timestamp(case["period"]["start"]), pd.Timestamp(case["period"]["end"])
        assert (event.onset, event.end) == (onset, end), case["id"]
        assert case["expected"]["period"] == case["period"], case["id"]
        assert list(event.channels) == case["channels"] == case["expected"]["channels"], case["id"]
        assert event.channels == (faults.fault_spec(g["family"], g["variant"]).channel,)
        assert case["type"] == g["family"], case["id"]


def test_generated_cases_use_distinct_test_weeks(committed):
    weeks = [c["generated"]["week"] for c in committed["cases"] if c["kind"] == "generated"]
    assert len(weeks) == 9
    assert len(set(weeks)) == len(weeks), weeks
    assert set(weeks) <= set(CLEAN_WEEKS_TEST), weeks


def test_humidity_freeze_case_sits_on_the_onset_where_the_fault_check_lost_its_faults(committed):
    # ADR-102 section 5 (G09) and 10: the fault check of the humidity rest-level rule
    # (agent/HI-10R) lost its faults at week 35 day 5.
    g09 = _case(committed, "G09")
    assert g09["kind"] == "generated"
    assert g09["generated"] == {"family": "humidity_stuck", "variant": "24h_sigma_0.1", "week": 35, "day": 5}
    assert g09["channels"] == ["humidity"]
    # literal oracle, independent of the schedule code
    assert g09["period"] == {"start": "2026-09-07T02:00:00+00:00", "end": "2026-09-08T02:00:00+00:00"}
    in_week_35 = [c["id"] for c in committed["cases"] if c["kind"] == "generated" and c["generated"]["week"] == 35]
    assert in_week_35 == ["G09"]


def test_humidity_freeze_case_counts_only_the_stuck_types(committed, committed_types):
    count_types = _case(committed, "G09")["expected"]["count_types"]
    assert count_types == ["stuck_fault", "stuck_tolerant"]
    assert "*" not in count_types
    types = committed_types["types"]
    for key in count_types:
        assert key in types, key
        assert types[key]["target"] == "stuck", key
    assert _case(committed, "G05")["expected"]["count_types"] == ["*"]


def test_committed_generated_cases_pass_the_builder_in_one_frame(committed):
    frame = synthetic_frame(weeks=(35, 37))
    _, report = control_generated.build_generated(frame, committed["cases"], seed=committed["generated_seed"])
    generated_ids = {c["id"] for c in committed["cases"] if c["kind"] == "generated"}
    assert len(generated_ids) == 9
    assert set(report) == generated_ids
    assert report["G08"]["samples"] > 0, report["G08"]
    assert report["G09"]["samples"] > 0, report["G09"]


# ---------------------------------------------------------------------------
# Rules, each broken alone
# ---------------------------------------------------------------------------

def _at(d, level):
    real = _case(d, "R01")
    return {"top": d, "case": real, "expected": real["expected"], "period": real["period"],
            "expected.period": real["expected"]["period"], "generated": _case(d, "G01")["generated"]}[level]


@pytest.mark.parametrize("level", ["top", "case", "expected", "period", "expected.period", "generated"])
def test_unknown_or_missing_key_is_rejected(doc, level):
    extra = copy.deepcopy(doc)
    _at(extra, level)["surprise"] = 1
    assert "unknown key" in _rejects(extra)

    missing = copy.deepcopy(doc)
    target = _at(missing, level)
    target.pop(sorted(target)[0])
    assert "missing key" in _rejects(missing)


def test_duplicate_id_is_rejected(doc):
    doc["cases"].append(copy.deepcopy(_case(doc, "R01")))
    # the copy also conflicts with nothing: it is caught as a duplicate first
    _rejects(doc, "R01", "id", "duplicate")
    bad = _doc(_real(cid="X01"))
    _rejects(bad, "id")


def test_unknown_type_or_count_type_is_rejected(doc):
    bad = copy.deepcopy(doc)
    _case(bad, "R01")["type"] = "flat_line"
    _rejects(bad, "R01", "type")

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["expected"]["count_types"] = ["flat_line"]
    _rejects(bad, "R01", "expected.count_types")

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["expected"]["count_types"] = ["*", "stuck_fault"]
    _rejects(bad, "R01", "expected.count_types")

    ok = copy.deepcopy(doc)
    _case(ok, "R01")["expected"]["count_types"] = ["stuck_fault", "statistical"]
    _accepts(ok)


@pytest.mark.parametrize("value", ["2", "1-", "", "many", 1, None])
def test_expected_episodes_accepts_only_the_three_values(doc, value):
    for good in ("0", "1", "1+"):
        ok = copy.deepcopy(doc)
        _case(ok, "R01")["expected"]["episodes"] = good
        _accepts(ok)
    bad = copy.deepcopy(doc)
    _case(bad, "R01")["expected"]["episodes"] = value
    _rejects(bad, "R01", "expected.episodes")


@pytest.mark.parametrize("field", ["period", "expected.period"])
def test_period_must_start_before_it_ends(doc, field):
    def period(d):
        case = _case(d, "R01")
        return case["period"] if field == "period" else case["expected"]["period"]

    equal = copy.deepcopy(doc)
    period(equal)["end"] = period(equal)["start"]
    _rejects(equal, "R01", field, "before")

    reversed_ = copy.deepcopy(doc)
    p = period(reversed_)
    p["start"], p["end"] = p["end"], p["start"]
    _rejects(reversed_, "R01", field, "before")

    naive = copy.deepcopy(doc)
    period(naive)["start"] = "2026-03-01T00:00:00"
    _rejects(naive, "R01", f"{field}.start")

    not_iso = copy.deepcopy(doc)
    period(not_iso)["end"] = "first of March"
    _rejects(not_iso, "R01", f"{field}.end")


def test_confirmed_needs_eugene_and_a_date(doc):
    ok = copy.deepcopy(doc)
    case = _case(ok, "R01")
    case.update(label_status="confirmed_by_eugene", confirmed_by="eugene", confirmed_at="2026-12-24")
    _accepts(ok)

    for confirmed_by, confirmed_at, field in [(None, "2026-12-24", "confirmed_by"),
                                              ("eugene", None, "confirmed_at"),
                                              ("eugene", "Christmas", "confirmed_at")]:
        bad = copy.deepcopy(doc)
        _case(bad, "R01").update(label_status="confirmed_by_eugene", confirmed_by=confirmed_by,
                                 confirmed_at=confirmed_at)
        _rejects(bad, "R01", field)

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["label_status"] = "confirmed"
    _rejects(bad, "R01", "label_status")


def test_proposed_must_not_carry_a_confirmer(doc):
    for confirmed_by, confirmed_at in [("eugene", None), (None, "2026-12-24"), ("eugene", "2026-12-24")]:
        bad = copy.deepcopy(doc)
        _case(bad, "R01").update(confirmed_by=confirmed_by, confirmed_at=confirmed_at)
        _rejects(bad, "R01", "confirmed_by")


@pytest.mark.parametrize("who", ["Eugene", "architect", "agronomist", "eugene ", ""])
def test_no_other_confirmer_than_eugene(doc, who):
    bad = copy.deepcopy(doc)
    _case(bad, "R01").update(label_status="confirmed_by_eugene", confirmed_by=who, confirmed_at="2026-12-24")
    _rejects(bad, "R01", "confirmed_by")


@pytest.mark.parametrize("where, field, value, fragment", [
    ("top", "set_version", 0, "set_version"),
    ("top", "set_version", True, "set_version"),
    ("top", "set_version", "1", "set_version"),
    ("top", "timezone", "Europe/Amsterdam", "timezone"),
    ("top", "generated_seed", "0", "generated_seed"),
    ("top", "sources", {}, "sources"),
    ("top", "sources", {"F": ""}, "sources.F"),
    ("top", "cases", [], "cases"),
    ("case", "source_ref", "Z", "source_ref"),
    ("case", "kind", "synthetic", "kind"),
    ("case", "channels", [], "channels"),
    ("case", "channels", ["humidity", "humidity"], "channels"),
    ("case", "channels", [""], "channels"),
    ("case", "note", None, "note"),
    ("expected", "tolerance_start_hours", -1, "expected.tolerance_start_hours"),
    ("expected", "tolerance_end_hours", True, "expected.tolerance_end_hours"),
    ("expected", "tolerance_end_hours", "1", "expected.tolerance_end_hours"),
    ("expected", "channels", [], "expected.channels"),
    ("expected", "silent_channels", "humidity", "expected.silent_channels"),
    ("expected", "count_types", [], "expected.count_types"),
    ("expected", "count_types", ["stuck_fault", "stuck_fault"], "expected.count_types"),
    ("generated", "week", "25", "generated.week"),
    ("generated", "day", -1, "generated.day"),
    ("generated", "family", "", "generated.family"),
])
def test_top_level_and_field_values_are_checked(doc, where, field, value, fragment):
    target = {"top": doc, "case": _case(doc, "R01"), "expected": _case(doc, "R01")["expected"],
              "generated": _case(doc, "G01")["generated"]}[where]
    target[field] = value
    _rejects(doc, fragment)


def test_non_object_documents_are_rejected():
    with pytest.raises(ValueError, match="top level"):
        schema.validate_cases([], _types_doc())
    with pytest.raises(ValueError, match="case"):
        _accepts(_doc("R01"))
    for bad in ({"types": {}, "sources": {}}, {"types": [], "sources": {}}):
        with pytest.raises(ValueError, match="types"):
            schema.validate_types(bad)
    no_name = _types_doc()
    no_name["types"]["spike"]["name"] = ""
    with pytest.raises(ValueError, match="spike: name"):
        schema.validate_types(no_name)
    bad_sources = _types_doc()
    bad_sources["sources"] = []
    with pytest.raises(ValueError, match="sources"):
        schema.validate_types(bad_sources)
    # validate_cases accepts the bare types mapping as well as the document
    schema.validate_cases(_doc(), _types_doc()["types"])


def test_title_and_note_hold_no_digit(doc, committed):
    texts = [(c["title"], c["note"]) for c in committed["cases"]]
    assert len(texts) == 23 and all(title for title, _ in texts)
    assert not [t for pair in texts for t in pair if any(ch.isdigit() for ch in t)]

    for field, value in [("title", "Humidity flat for 3 days"), ("note", "about 4 h"),
                         ("note", "week two, day 3"), ("title", "")]:
        bad = copy.deepcopy(doc)
        _case(bad, "R01")[field] = value
        _rejects(bad, "R01", field)
    ok = copy.deepcopy(doc)
    _case(ok, "R01")["note"] = "no number here"
    _accepts(ok)


def test_real_and_generated_blocks_exclude_each_other(doc):
    gen_block = copy.deepcopy(_case(doc, "G01")["generated"])

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["generated"] = gen_block
    _rejects(bad, "R01", "generated")

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["chart_panels"] = None
    _rejects(bad, "R01", "chart_panels")

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["chart_panels"] = [[]]
    _rejects(bad, "R01", "chart_panels")

    bad = copy.deepcopy(doc)
    _case(bad, "R01")["chart_panels"] = [["light"]]
    _rejects(bad, "R01", "chart_panels", "humidity")

    bad = copy.deepcopy(doc)
    _case(bad, "G01")["chart_panels"] = [["temperature"]]
    _rejects(bad, "G01", "chart_panels")

    bad = copy.deepcopy(doc)
    _case(bad, "G01")["generated"] = None
    _rejects(bad, "G01", "generated")


def test_window_widens_each_end_by_its_own_tolerance():
    case = _real(start="2026-03-01T10:00:00+00:00", end="2026-03-02T10:00:00+00:00", tol=(6, 0.5))
    start, end = schema.window(case)
    assert start == datetime(2026, 3, 1, 4, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 3, 2, 10, 30, tzinfo=timezone.utc)
    assert start.utcoffset() == timedelta(0) and end.utcoffset() == timedelta(0)

    swapped = _real(start="2026-03-01T10:00:00+00:00", end="2026-03-02T10:00:00+00:00", tol=(0.5, 6))
    assert schema.window(swapped) == (datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc),
                                      datetime(2026, 3, 2, 16, 0, tzinfo=timezone.utc))


def test_conflicting_cases_are_found():
    quiet = _real("R01", channels=("humidity",), episodes="0", tol=(0, 0))
    event = _real("R02", channels=("humidity",), episodes="1+", tol=(0, 0),
                  start="2026-03-01T12:00:00+00:00", end="2026-03-03T00:00:00+00:00")
    assert schema.conflicts([quiet, event]) == [("R01", "R02")]
    _rejects(_doc(quiet, event), "R01/R02", "conflict")

    elsewhere = _real("R02", channels=("temperature",), episodes="1+", tol=(0, 0),
                      start="2026-03-01T12:00:00+00:00", end="2026-03-03T00:00:00+00:00")
    assert schema.conflicts([quiet, elsewhere]) == []
    _accepts(_doc(quiet, elsewhere))

    # '1' against '1+' on one channel is a conflict too; windows apart are not
    one = copy.deepcopy(event)
    one["expected"]["episodes"] = "1"
    plus = _real("R03", channels=("humidity",), episodes="1+", tol=(0, 0))
    assert schema.conflicts([one, plus]) == [("R02", "R03")]
    later = _real("R03", channels=("humidity",), episodes="1+", tol=(1, 1),
                  start="2026-04-01T00:00:00+00:00", end="2026-04-02T00:00:00+00:00")
    assert schema.conflicts([quiet, later]) == []

    # different kinds are scored on different uploads and never conflict
    gen = _generated("G01")
    gen_quiet = _real("R05", channels=("temperature",), episodes="0", tol=(0, 0),
                      start=gen["period"]["start"], end=gen["period"]["end"])
    assert schema.conflicts([gen_quiet, gen]) == []


def test_types_sources_point_at_known_types(committed_types):
    types, sources = committed_types["types"], committed_types["sources"]
    assert sources, "no sources"
    assert set(sources) == {"stuck_fault", "stuck_tolerant", "pair_air_canopy", "pair_psychrometric",
                            "pair_redundant", "statistical", "noise", "drift_watch", "setpoint_not_reached",
                            "pinned_at_limit"}
    assert all(key in types for key in sources.values())
    assert sources["drift_watch"] == "drift"
    assert all(sources[k] == k for k in sources if k != "drift_watch")

    bad = _types_doc()
    bad["sources"]["drift_watch"] = "drift"  # 'drift' is not a type of the in-memory doc
    with pytest.raises(ValueError, match="drift_watch.*sources"):
        schema.validate_types(bad)


def test_every_type_has_a_target_name_or_none(committed_types):
    assert schema.TARGET_NAMES == {"gap", "out_of_range", "spike", "level_shift", "noise", "stuck",
                                   "pair_divergence", "setpoint_not_reached", "drift",
                                   "stuck_at_physical_limit"}
    types = committed_types["types"]
    assert len(types) == 19
    for key, entry in types.items():
        assert "target" in entry, key
        assert entry["target"] is None or entry["target"] in schema.TARGET_NAMES, key
    assert types["statistical"]["target"] is None
    assert types["normal"]["target"] is None
    assert types["stuck_fault"]["target"] == types["stuck_tolerant"]["target"] == "stuck"
    assert types["setpoint_not_reached"]["target"] == types["setpoint_excursion"]["target"] == "setpoint_not_reached"

    schema.validate_types(_types_doc())
    no_target = _types_doc()
    del no_target["types"]["spike"]["target"]
    with pytest.raises(ValueError, match="spike.*missing"):
        schema.validate_types(no_target)
    extra = _types_doc()
    extra["types"]["spike"]["colour"] = "red"
    with pytest.raises(ValueError, match="spike.*unknown"):
        schema.validate_types(extra)
    outside = _types_doc()
    outside["types"]["spike"]["target"] = "flat"
    with pytest.raises(ValueError, match="spike: target"):
        schema.validate_types(outside)


def test_silent_channel_must_not_be_an_expected_channel_and_must_be_on_the_chart():
    base = _real(channels=("temperature",), silent=("calculated_heating_temp",), episodes="1")
    _accepts(_doc(base))

    also_expected = copy.deepcopy(base)
    also_expected["expected"]["channels"].append("calculated_heating_temp")
    _rejects(_doc(also_expected), "R01", "expected.silent_channels")

    off_chart = copy.deepcopy(base)
    off_chart["chart_panels"] = [["temperature"]]
    off_chart["channels"] = ["temperature"]
    _rejects(_doc(off_chart), "R01", "chart_panels", "silent")

    twice = copy.deepcopy(base)
    twice["expected"]["silent_channels"] = ["calculated_heating_temp", "calculated_heating_temp"]
    _rejects(_doc(twice), "R01", "expected.silent_channels")


def test_cause_open_note_requires_exactly_one_episode():
    for episodes in ("1+", "0"):
        _rejects(_doc(_real(note="cause open", episodes=episodes)), "R01", "expected.episodes", "cause open")
        _rejects(_doc(_real(note="cause open; more words", episodes=episodes)), "R01", "expected.episodes")
    _accepts(_doc(_real(note="cause open", episodes="1")))
    _accepts(_doc(_real(note="cause known", episodes="1+")))


def test_two_exactly_one_cases_conflict_unless_one_episode_can_pass_both():
    a = _real("R01", channels=("temperature",), episodes="1", tol=(48, 24),
              start="2026-11-12T00:00:00+00:00", end="2026-12-25T00:00:00+00:00")
    b = _real("R02", channels=("temperature",), episodes="1", tol=(48, 48), count_types=("stuck_fault",),
              start="2026-11-12T00:00:00+00:00", end="2026-12-25T00:00:00+00:00")
    assert schema.conflicts([a, b]) == []
    _accepts(_doc(a, b))

    far = copy.deepcopy(a)
    far["expected"]["period"]["end"] = "2026-12-17T00:00:00+00:00"  # 8 days apart, beyond 24 h and 48 h
    assert schema.conflicts([far, b]) == [("R01", "R02")]
    _rejects(_doc(far, b), "R01/R02")

    # starts too far apart, ends equal: also no single episode
    late = copy.deepcopy(b)
    late["expected"]["period"]["start"] = "2026-11-20T00:00:00+00:00"
    assert schema.conflicts([a, late]) == [("R01", "R02")]

    # no common type: the two cases never count the same episode
    c = copy.deepcopy(far)
    c["expected"]["count_types"] = ["statistical"]
    assert schema.conflicts([c, b]) == []


def test_silent_channel_conflicts_with_a_case_expecting_an_episode_there():
    silent = _real("R14", channels=("temperature",), silent=("calculated_heating_temp",), episodes="1",
                   start="2026-11-12T00:00:00+00:00", end="2026-12-25T00:00:00+00:00", tol=(48, 48))
    there = _real("R20", channels=("calculated_heating_temp",), episodes="1+", tol=(0, 0),
                  start="2026-12-01T00:00:00+00:00", end="2026-12-02T00:00:00+00:00")
    assert schema.conflicts([silent, there]) == [("R14", "R20")]
    assert schema.conflicts([there, silent]) == [("R20", "R14")]

    quiet_there = copy.deepcopy(there)
    quiet_there["expected"]["episodes"] = "0"
    assert schema.conflicts([silent, quiet_there]) == []

    apart = _real("R20", channels=("calculated_heating_temp",), episodes="1+", tol=(0, 0),
                  start="2027-02-01T00:00:00+00:00", end="2027-02-02T00:00:00+00:00")
    assert schema.conflicts([silent, apart]) == []
