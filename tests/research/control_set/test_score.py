"""The pure scoring of the control set on hand-made dicts (ADR-102 D4, D8, section 4.4; task CS-2)."""

from __future__ import annotations

import copy

import pytest

from tests.research.control_set import score

FILE_START = "2026-01-01T00:00:00+00:00"
FILE_END = "2026-12-31T23:55:00+00:00"
P_START = "2026-06-10T00:00:00+00:00"
P_END = "2026-06-12T00:00:00+00:00"

# Section 4.2 shape: every type has name and target; one type without target on purpose
# (score.py reads name only and must not fail on target or on its absence).
TYPES = {
    "types": {
        "stuck_fault": {"name": "stuck_fault", "target": "stuck"},
        "stuck_tolerant": {"name": "stuck_tolerant", "target": "stuck"},
        "statistical": {"name": "statistical", "target": None},
        "noise": {"name": "noise", "target": "noise"},
        "drift": {"name": "drift", "target": "drift"},
        "setpoint_not_reached": {"name": "setpoint_not_reached", "target": "setpoint_not_reached"},
        "normal": {"name": "normal"},
    },
    "sources": {
        "stuck_fault": "stuck_fault",
        "stuck_tolerant": "stuck_tolerant",
        "statistical": "statistical",
        "noise": "noise",
        "drift_watch": "drift",
        "setpoint_not_reached": "setpoint_not_reached",
    },
}


def case(cid="C1", *, episodes="1+", channels=("temperature",), count_types=("*",), start=P_START, end=P_END,
         tol_start=0, tol_end=0, ctype="stuck_fault", label="proposed", silent=None):
    expected = {"episodes": episodes, "channels": list(channels), "count_types": list(count_types),
                "period": {"start": start, "end": end},
                "tolerance_start_hours": tol_start, "tolerance_end_hours": tol_end}
    if silent is not None:
        expected["silent_channels"] = list(silent)
    return {"id": cid, "kind": "real", "type": ctype, "title": "t", "channels": list(channels),
            "period": {"start": start, "end": end}, "expected": expected, "label_status": label,
            "confirmed_by": None, "confirmed_at": None, "source_ref": "F", "note": "",
            "chart_panels": None, "generated": None}


def ep(start, end, *, channels=("temperature",), sources=("stuck_fault",), table="anomaly_episodes"):
    return {"channels": list(channels), "start": start, "end": end, "sources": list(sources), "table": table,
            "mode": None, "ongoing": False}


def judge(c, episodes, **kw):
    return score.score_case(c, episodes, TYPES, file_start=FILE_START, file_end=FILE_END, **kw)


def test_zero_expected_passes_only_without_a_matching_episode() -> None:
    c = case(episodes="0")
    assert judge(c, [])["result"] == "pass"
    # an episode on the expected channel but outside the window does not count
    far = ep("2026-03-01T00:00:00+00:00", "2026-03-02T00:00:00+00:00")
    out = judge(c, [far])
    assert (out["result"], out["reason"], out["matched"]) == ("pass", None, 0)
    inside = ep("2026-06-11T00:00:00+00:00", "2026-06-11T03:00:00+00:00")
    out = judge(c, [far, inside])
    assert (out["result"], out["reason"], out["matched"]) == ("fail", "count", 1)


def test_one_or_more_passes_with_any_overlapping_episode() -> None:
    c = case(episodes="1+")
    assert (judge(c, [])["result"], judge(c, [])["reason"]) == ("fail", "count")
    # overlaps only partly, far longer than the period, start and end way off: "1+" does not care
    long = ep("2026-05-01T00:00:00+00:00", "2026-06-10T06:00:00+00:00")
    out = judge(c, [long])
    assert (out["result"], out["matched"]) == ("pass", 1)
    out = judge(c, [long, ep("2026-06-11T00:00:00+00:00", "2026-06-11T01:00:00+00:00")])
    assert (out["result"], out["matched"]) == ("pass", 2)


def test_exactly_one_fails_on_two_pieces() -> None:
    c = case(episodes="1", tol_start=1, tol_end=1)
    whole = ep(P_START, P_END)
    assert judge(c, [whole])["result"] == "pass"
    first = ep(P_START, "2026-06-11T00:00:00+00:00")
    second = ep("2026-06-11T00:05:00+00:00", P_END)
    out = judge(c, [first, second])
    assert (out["result"], out["reason"], out["matched"]) == ("fail", "count", 2)


def test_exactly_one_fails_when_start_or_end_is_outside_its_tolerance() -> None:
    c = case(episodes="1", tol_start=2, tol_end=2)
    ok = judge(c, [ep("2026-06-10T01:59:00+00:00", "2026-06-11T22:01:00+00:00")])
    assert (ok["result"], ok["reason"]) == ("pass", None)
    late_start = judge(c, [ep("2026-06-10T02:01:00+00:00", P_END)])
    assert (late_start["result"], late_start["reason"], late_start["matched"]) == (
        "fail", "start_out_of_tolerance", 1)
    early_end = judge(c, [ep(P_START, "2026-06-11T21:59:00+00:00")])
    assert (early_end["result"], early_end["reason"], early_end["matched"]) == ("fail", "end_out_of_tolerance", 1)
    # both off: the start is checked first
    both = judge(c, [ep("2026-06-10T03:00:00+00:00", "2026-06-11T21:00:00+00:00")])
    assert both["reason"] == "start_out_of_tolerance"


def test_each_tolerance_widens_only_its_own_end() -> None:
    # start tolerance 6 h, end tolerance 1 h
    c = case(episodes="1+", tol_start=6, tol_end=1)
    before = ep("2026-06-09T20:00:00+00:00", "2026-06-09T21:00:00+00:00")  # ends 3 h before the start
    after = ep("2026-06-12T03:00:00+00:00", "2026-06-12T04:00:00+00:00")  # starts 3 h after the end
    just_after = ep("2026-06-12T00:30:00+00:00", "2026-06-12T00:40:00+00:00")
    assert judge(c, [before])["result"] == "pass"
    assert (judge(c, [after])["result"], judge(c, [after])["matched"]) == ("fail", 0)
    assert judge(c, [just_after])["result"] == "pass"
    # the reverse: end tolerance 6 h, start tolerance 1 h
    r = case(episodes="1+", tol_start=1, tol_end=6)
    assert (judge(r, [before])["result"], judge(r, [before])["matched"]) == ("fail", 0)
    assert judge(r, [after])["result"] == "pass"


def test_episode_on_another_channel_is_not_counted() -> None:
    c = case(episodes="1+", channels=("humidity",))
    other = ep(P_START, P_END, channels=("temperature",))
    out = judge(c, [other])
    assert (out["result"], out["matched"]) == ("fail", 0)
    assert judge(c, [ep(P_START, P_END, channels=("temperature", "humidity"))])["matched"] == 1


def test_count_types_limits_which_episodes_count() -> None:
    c = case(episodes="0", count_types=("statistical",))
    stuck = ep(P_START, P_END, sources=("stuck_fault",))
    assert judge(c, [stuck])["result"] == "pass"
    stat = ep(P_START, P_END, sources=("statistical",))
    out = judge(c, [stuck, stat])
    assert (out["result"], out["reason"], out["matched"], out["matched_by_source"]) == (
        "fail", "count", 1, {"statistical": 1})
    assert score.matches(c, stat, TYPES) and not score.matches(c, stuck, TYPES)


def test_star_counts_an_unmapped_source_and_names_it() -> None:
    star = case("S", episodes="1+", count_types=("*",))
    typed = case("T", episodes="1+", count_types=("stuck_fault",))
    odd = ep(P_START, P_END, sources=("brand_new_detector",))
    assert score.episode_types(odd, TYPES) == {"unmapped"}
    res = score.score_cases([star, typed], [odd], TYPES, file_start=FILE_START, file_end=FILE_END)
    by_id = {c["id"]: c for c in res["cases"]}
    assert (by_id["S"]["result"], by_id["S"]["matched_by_source"]) == ("pass", {"brand_new_detector": 1})
    assert (by_id["T"]["result"], by_id["T"]["matched"]) == ("fail", 0)
    assert res["unmapped_sources"] == ["brand_new_detector"]


def test_episode_with_two_sources_counts_once() -> None:
    c = case(episodes="1", count_types=("*",))
    both = ep(P_START, P_END, sources=("stuck_fault", "statistical"))
    out = judge(c, [both])
    assert (out["result"], out["matched"]) == ("pass", 1)
    assert out["matched_by_source"] == {"stuck_fault": 1, "statistical": 1}


def test_episode_touching_the_window_edge_counts() -> None:
    c = case(episodes="1+", tol_start=1, tol_end=1)
    # one sample (start == end) exactly on the widened start, and one exactly on the widened end
    at_start = ep("2026-06-09T23:00:00+00:00", "2026-06-09T23:00:00+00:00")
    at_end = ep("2026-06-12T01:00:00+00:00", "2026-06-12T01:00:00+00:00")
    assert judge(c, [at_start])["matched"] == 1
    assert judge(c, [at_end])["matched"] == 1
    # one minute past either edge: no overlap
    assert judge(c, [ep("2026-06-09T22:59:00+00:00", "2026-06-09T22:59:00+00:00")])["matched"] == 0
    assert judge(c, [ep("2026-06-12T01:01:00+00:00", "2026-06-12T01:01:00+00:00")])["matched"] == 0


def test_case_outside_the_file_span_is_an_error_and_not_passed() -> None:
    late = case("L", episodes="0", start="2026-12-31T00:00:00+00:00", end="2027-01-02T00:00:00+00:00")
    early = case("E", episodes="0", start="2025-12-31T00:00:00+00:00", end="2026-01-02T00:00:00+00:00")
    inside = case("I", episodes="0")
    for c in (late, early):
        out = judge(c, [])
        assert (out["result"], out["reason"]) == ("error", "period_outside_file")
    res = score.score_cases([late, early, inside], [], TYPES, file_start=FILE_START, file_end=FILE_END)
    assert res["total"] == {"passed": 1, "cases": 3}


def test_given_error_reason_is_kept() -> None:
    c = case("M", episodes="0")
    assert judge(c, [])["result"] == "pass"
    out = judge(c, [], error="channel_missing")
    assert (out["result"], out["reason"]) == ("error", "channel_missing")
    res = score.score_cases([c, case("N", episodes="0")], [], TYPES, file_start=FILE_START, file_end=FILE_END,
                            errors={"N": "not_injected"})
    by_id = {e["id"]: e for e in res["cases"]}
    assert (by_id["N"]["result"], by_id["N"]["reason"]) == ("error", "not_injected")
    assert by_id["M"]["result"] == "pass"
    assert res["total"] == {"passed": 1, "cases": 2}


def test_totals_confirmed_and_per_type_add_up() -> None:
    cases = [
        case("A", episodes="0", ctype="statistical", label="confirmed_by_eugene"),
        case("B", episodes="1+", ctype="statistical"),
        case("C", episodes="1+", ctype="stuck_fault", label="confirmed_by_eugene"),
        case("D", episodes="0", ctype="normal", channels=("humidity",)),
    ]
    episodes = [ep(P_START, P_END)]  # one stuck_fault episode on temperature
    res = score.score_cases(cases, episodes, TYPES, file_start=FILE_START, file_end=FILE_END)
    results = {e["id"]: e["result"] for e in res["cases"]}
    assert results == {"A": "fail", "B": "pass", "C": "pass", "D": "pass"}
    assert res["total"] == {"passed": 3, "cases": 4}
    assert res["confirmed"] == {"passed": 1, "cases": 2}
    assert res["by_type"] == [
        {"name": "normal", "passed": 1, "cases": 1},
        {"name": "statistical", "passed": 1, "cases": 2},
        {"name": "stuck_fault", "passed": 1, "cases": 1},
    ]
    assert sum(t["cases"] for t in res["by_type"]) == res["total"]["cases"]
    assert sum(t["passed"] for t in res["by_type"]) == res["total"]["passed"]
    lines = score.render_text({"set_version": 7, **res})
    assert lines[0] == "control set v7: 3/4 passed"
    assert lines[1] == "confirmed: 1/2 passed"
    assert lines[2:5] == ["type normal: 1/1 passed", "type statistical: 1/2 passed", "type stuck_fault: 1/1 passed"]
    assert [ln.split(":")[0] for ln in lines[5:9]] == ["A", "B", "C", "D"]
    assert score.render_text(res)[0] == "control set: 3/4 passed"


def test_two_type_keys_with_one_name_share_a_score_line() -> None:
    types = copy.deepcopy(TYPES)
    types["types"]["stuck_tolerant"]["name"] = "stuck"
    types["types"]["stuck_fault"]["name"] = "stuck"
    cases = [case("A", ctype="stuck_fault"), case("B", ctype="stuck_tolerant"), case("C", ctype="noise")]
    res = score.score_cases(cases, [ep(P_START, P_END)], types, file_start=FILE_START, file_end=FILE_END)
    assert res["by_type"] == [{"name": "noise", "passed": 1, "cases": 1}, {"name": "stuck", "passed": 2, "cases": 2}]


def test_result_holds_counts_and_names_only() -> None:
    cases = [case("A", episodes="1", silent=["humidity"]), case("B", episodes="0", count_types=("statistical",))]
    episodes = [ep(P_START, P_END, sources=("stuck_fault", "mystery")),
                ep(P_START, P_END, channels=("humidity",), sources=("noise",))]
    res = score.score_cases(cases, episodes, TYPES, file_start=FILE_START, file_end=FILE_END)
    full = {"set_version": 1, "cases_sha256": "ab" * 32, **res,
            "meta": {"seconds": 12.5, "file_start": FILE_START}}
    assert res["cases"] and res["unmapped_sources"] == ["mystery"]
    score.assert_counts_only(res)
    score.assert_counts_only(full)  # a float and a timestamp inside meta are allowed

    with_float = copy.deepcopy(full)
    with_float["cases"][0]["matched"] = 1.0
    with pytest.raises(ValueError, match="float"):
        score.assert_counts_only(with_float)
    extra_top = copy.deepcopy(full)
    extra_top["episodes"] = []
    with pytest.raises(ValueError, match="keys outside"):
        score.assert_counts_only(extra_top)
    extra_case = copy.deepcopy(full)
    extra_case["cases"][1]["first_onset"] = None
    with pytest.raises(ValueError, match="keys outside"):
        score.assert_counts_only(extra_case)
    with_ts = copy.deepcopy(full)
    with_ts["cases"][0]["reason"] = "2026-06-10T00:00:00+00:00"
    with pytest.raises(ValueError, match="timestamp"):
        score.assert_counts_only(with_ts)


def test_episode_on_a_silent_channel_alone_fails_the_case() -> None:
    # R14's form: expected channel a, silent channel b, one counted type key
    c = case("R14", episodes="1", channels=("temperature",), silent=["calculated_heating_temp"],
             count_types=("setpoint_not_reached",), tol_start=48, tol_end=48, ctype="setpoint_not_reached")
    on_a = ep(P_START, P_END, channels=("temperature",), sources=("setpoint_not_reached",))
    out = judge(c, [on_a])
    assert (out["result"], out["reason"], out["matched"], out["silent_matched"]) == ("pass", None, 1, 0)
    assert out["silent_by_source"] == {}

    on_b = ep("2026-06-11T00:00:00+00:00", "2026-06-11T06:00:00+00:00", channels=("calculated_heating_temp",),
              sources=("stuck_tolerant",))
    out = judge(c, [on_a, on_b])
    assert (out["result"], out["reason"], out["matched"]) == ("fail", "silent_channel_episode", 1)
    assert (out["silent_matched"], out["silent_by_source"]) == (1, {"stuck_tolerant": 1})

    outside = ep("2026-08-01T00:00:00+00:00", "2026-08-01T06:00:00+00:00", channels=("calculated_heating_temp",),
                 sources=("stuck_tolerant",))
    out = judge(c, [on_a, outside])
    assert (out["result"], out["reason"], out["silent_matched"]) == ("pass", None, 0)
    # a case dict without the key behaves as []
    plain = case("P", episodes="1", count_types=("setpoint_not_reached",), tol_start=48, tol_end=48)
    assert "silent_channels" not in plain["expected"]
    assert judge(plain, [on_a, on_b])["result"] == "pass"


def test_episode_listing_an_expected_and_a_silent_channel_is_the_one_episode() -> None:
    c = case("R14", episodes="1", channels=("temperature",), silent=["calculated_heating_temp"],
             count_types=("setpoint_not_reached",), tol_start=48, tol_end=48)
    both = ep(P_START, P_END, channels=("temperature", "calculated_heating_temp"), sources=("setpoint_not_reached",))
    out = judge(c, [both])
    assert (out["result"], out["reason"], out["matched"], out["silent_matched"]) == ("pass", None, 1, 0)
    assert out["silent_by_source"] == {}


def test_expected_episode_without_any_match_is_missed_with_matched_zero() -> None:
    c = case("R14", episodes="1", channels=("temperature",), silent=["calculated_heating_temp"],
             count_types=("setpoint_not_reached",), tol_start=48, tol_end=48)
    others = [ep(P_START, "2026-06-10T12:00:00+00:00", sources=("stuck_tolerant",)),
              ep("2026-06-11T00:00:00+00:00", P_END, sources=("statistical",))]
    out = judge(c, others)
    assert (out["result"], out["reason"], out["matched"], out["matched_by_source"]) == ("fail", "count", 0, {})
    # count comes before silent_channel_episode when both apply
    on_b = ep(P_START, P_END, channels=("calculated_heating_temp",), sources=("noise",))
    out = judge(c, others + [on_b])
    assert (out["result"], out["reason"], out["matched"], out["silent_matched"]) == ("fail", "count", 0, 1)
