"""Tests for the limit group probe: rule RG1, the two label ends and the counts-only report (ADR-101 section
11.19; T-RG-1).

No tenant data. Cases, types, episodes and labelled rows are hand-built with made-up channel keys (``rh_w``,
``rh_x``, ``rh_y``, ``t_y``). Every timestamp comes from a closed formula on the module's two END constants and
``datetime.timedelta`` (:data:`E0715`, :data:`E0850`, :data:`MID`, :data:`S`); no random generator. No test
asserts a score, a verdict or a count of the real set.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from tests.research.control_set import limit_group_probe as lg
from tests.research.control_set import noise_probe, run, schema

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
SITE, ANOMALY = "site_detector_episodes", "anomaly_episodes"
CHANNELS = ["rh_w", "rh_x", "rh_y", "t_y"]

E0715 = dt.datetime.fromisoformat(lg.END_STORED)
E0850 = dt.datetime.fromisoformat(lg.END_ALT)
MID = E0715 + (E0850 - E0715) / 2                    # within the end tolerance of both label ends
S = E0715 - dt.timedelta(hours=24)                   # the hand-built target's period start
D = S - dt.timedelta(days=10)                        # a second stay, far from the target's window


def _h(hours: float) -> dt.timedelta:
    return dt.timedelta(hours=hours)


def _offset(t: dt.datetime, hours: float) -> str:
    """The same instant as ISO text in another UTC offset."""
    return t.astimezone(dt.timezone(_h(hours))).isoformat()


def _ep(channels: list[str] | str, start: dt.datetime | str, end: dt.datetime | str, sources: list[str] | str, *,
        table: str = SITE, mode: str | None = "shadow", ongoing: bool = False) -> dict[str, Any]:
    chans = [channels] if isinstance(channels, str) else list(channels)
    srcs = [sources] if isinstance(sources, str) else list(sources)
    return {"channels": chans, "start": start if isinstance(start, str) else start.isoformat(),
            "end": end if isinstance(end, str) else end.isoformat(), "sources": srcs, "table": table,
            "mode": mode if table == SITE else None, "ongoing": ongoing}


def _stay(end: dt.datetime = MID, channel: str = "rh_w", start: dt.datetime | None = None,
          mode: str = "alert") -> dict[str, Any]:
    return _ep(channel, start if start is not None else S + _h(1), end, "pinned_at_limit", mode=mode)


def _members(channel: str = "rh_w") -> list[dict[str, Any]]:
    return [_ep(channel, S + _h(2), S + _h(5), "stuck_fault", table=ANOMALY),
            _ep(channel, S + _h(6), S + _h(9), "stuck_tolerant", mode="shadow")]


def _case(cid: str, kind: str, ctype: str, *, channels: list[str], episodes: str, start: dt.datetime,
          end: dt.datetime, tol_start: float = 1, tol_end: float = 1,
          count_types: list[str] | None = None) -> dict[str, Any]:
    period = {"start": start.isoformat(), "end": end.isoformat()}
    return {"id": cid, "kind": kind, "type": ctype, "title": "Hand made case", "channels": list(channels),
            "period": dict(period),
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": list(count_types or ["*"]), "period": dict(period),
                         "tolerance_start_hours": tol_start, "tolerance_end_hours": tol_end},
            "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
            "note": "", "chart_panels": None if kind == "generated" else [list(channels)],
            "generated": {"family": "stuck", "variant": "default", "week": 1, "day": 2}
            if kind == "generated" else None}


def _target(end: dt.datetime | str = E0715, channel: str = "rh_w") -> dict[str, Any]:
    """The target case, built by hand: exactly one episode, the set's tolerances (6 h before, 1 h after)."""
    case = _case(lg.TARGET_ID, "real", "stuck_fault", channels=[channel], episodes="1", start=S, end=E0715,
                 tol_start=6, tol_end=1)
    if isinstance(end, str):
        case["period"]["end"] = case["expected"]["period"]["end"] = end
    elif end != E0715:
        case["period"]["end"] = case["expected"]["period"]["end"] = end.isoformat()
    return case


def _write_cases(root: Path, cases: list[dict[str, Any]]) -> Path:
    doc = {"set_version": 3, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _upload(eps: list[dict[str, Any]], probe: Any) -> dict[str, Any]:
    out = {"episodes": copy.deepcopy(eps),
           "meta": {"file_start": (S - dt.timedelta(days=40)).isoformat(),
                    "file_end": (E0850 + dt.timedelta(days=5)).isoformat()}}
    if probe is not None:
        out["probe"] = probe
    return out


def _raw(real_eps: list[dict[str, Any]], gen_eps: list[dict[str, Any]] | None = None, *,
         labelled: list[dict[str, Any]] | None = None, complete: Any = True,
         generated_ids: tuple[str, ...] = ()) -> dict[str, Any]:
    probe = {"file_start": None, "file_end": None, "window_samples": 1, "channels": None,
             "labelled": list(labelled or []), "labels_complete": complete}
    return {
        "tenant_sha256": "0" * 8,
        "channel_keys": list(CHANNELS),
        "injection": {gid: {"samples": 12, "clipped": 0, "weakened": False, "not_injected": False}
                      for gid in generated_ids},
        run.REAL: _upload(real_eps, probe),
        run.GENERATED: _upload(gen_eps or [], None),
        "errors": {},
    }


def _label(episode: dict[str, Any], word: str, *, start: str | None = None) -> dict[str, Any]:
    did = episode["sources"][0]
    return {"detector_id": did, "binding_key": f"{did}:{'+'.join(episode['channels'])}",
            "channels": list(episode["channels"]), "start": start if start is not None else episode["start"],
            "end": episode["end"], "label": word}


def _case_entry(report: dict[str, Any], cid: str) -> dict[str, Any]:
    found = [c for c in report["cases"] if c["id"] == cid]
    assert len(found) == 1
    return found[0]


def _types() -> dict[str, Any]:
    return schema.load_types(TYPES_SOURCE)


# ---------------------------------------------------------------------------
# rule RG1
# ---------------------------------------------------------------------------


def test_an_anchor_is_a_site_row_of_the_kind_alone_on_exactly_one_channel() -> None:
    from tests.research.control_set import episodes

    assert lg.TABLE_SITE == episodes.TABLE_SITE
    assert lg.LABELLED == noise_probe.LABELLED
    for mode in ("alert", "shadow", None):
        assert lg.is_anchor(_ep("rh_x", S, MID, "pinned_at_limit", mode=mode)) is True
    not_anchors = [
        _ep("rh_x", S, MID, "pinned_at_limit", table=ANOMALY),                  # the source on another table
        _ep("rh_x", S, MID, ["pinned_at_limit", "stuck_fault"]),                # a second source
        _ep(["rh_x", "rh_y"], S, MID, "pinned_at_limit"),                       # two channels
        _ep("rh_x", S, MID, "stuck_fault"),                                     # another source
        {**_ep("rh_x", S, MID, "pinned_at_limit"), "channels": []},             # no channel
    ]
    assert [lg.is_anchor(e) for e in not_anchors] == [False] * len(not_anchors)
    grouping = lg.group_episodes(not_anchors)
    assert grouping["groups"] == [] and grouping["grouped"] == not_anchors


def test_rows_of_the_three_sources_that_overlap_the_stay_on_its_channel_are_one_episode() -> None:
    anchor = _stay(end=MID, channel="rh_x", mode="alert")
    anchor["ongoing"] = True
    fault_other_table = _ep("rh_x", S + _h(2), S + _h(4), "stuck_fault", table=ANOMALY)
    tolerant_shadow = _ep("rh_x", S + _h(5), S + _h(8), "stuck_tolerant", mode="shadow")
    touching = _ep("rh_x", _offset(MID, 2), MID + _h(2), "stuck_fault")     # starts at the anchor's end instant
    lonely = _stay(end=MID, channel="rh_y")                                 # an anchor without members
    episodes = [fault_other_table, anchor, tolerant_shadow, lonely, touching]
    before = copy.deepcopy(episodes)
    ids = [id(e) for e in episodes]

    grouping = lg.group_episodes(episodes)
    first, second = grouping["groups"]
    assert first["anchor"] is anchor
    assert first["members"] == [fault_other_table, tolerant_shadow, touching]
    group = first["episode"]
    assert group == {"channels": ["rh_x"], "start": anchor["start"], "end": anchor["end"],
                     "sources": ["pinned_at_limit", "stuck_fault", "stuck_tolerant"], "table": SITE,
                     "mode": "alert", "ongoing": True}
    assert second["anchor"] is lonely and second["members"] == [] and second["episode"] == lonely
    assert grouping["grouped"] == [group, second["episode"]]
    assert grouping["grouped"][0] is group
    assert grouping["beyond"] == 1 and grouping["mixed"] == 0 and grouping["other_source"] == {}
    assert lg.row_lost(episodes, grouping) == {"lost": 0, "off_channel_changed": 0}
    assert episodes == before and [id(e) for e in episodes] == ids       # the input is not changed


def test_noise_mixed_other_channel_and_rows_outside_the_stay_are_not_grouped() -> None:
    anchor = _stay(end=MID, channel="rh_x")
    noise_inside = _ep("rh_x", S + _h(2), S + _h(3), "noise")
    two_other = _ep("rh_x", S + _h(4), S + _h(5), ["noise", "statistical"])
    mixed = _ep("rh_x", S + _h(6), S + _h(7), ["noise", "stuck_fault"])
    other_channel = _ep("rh_y", S + _h(2), S + _h(3), "stuck_fault")
    two_channels = _ep(["rh_x", "rh_y"], S + _h(2), S + _h(3), "stuck_fault")
    before_stay = _ep("rh_x", S - _h(3), S, "stuck_fault")                  # ends before the stay starts
    pair = _ep(["rh_x", "t_y"], S + _h(2), S + _h(3), "pair_air_canopy")
    unchanged = [noise_inside, two_other, mixed, other_channel, two_channels, before_stay, pair]
    episodes = [anchor, *unchanged]

    grouping = lg.group_episodes(episodes)
    (only,) = grouping["groups"]
    assert only["members"] == []
    assert only["episode"] == anchor
    assert grouping["grouped"][1:] == unchanged
    assert all(a is b for a, b in zip(grouping["grouped"][1:], unchanged))
    assert grouping["mixed"] == 1
    assert grouping["other_source"] == {"noise": 2, "statistical": 1}
    assert grouping["beyond"] == 0
    assert lg.row_lost(episodes, grouping) == {"lost": 0, "off_channel_changed": 0}


def test_a_member_that_reaches_outside_the_stay_is_counted_beyond_and_the_group_keeps_the_stay_span() -> None:
    anchor = _stay(end=E0715, channel="rh_x")
    early = _ep("rh_x", S - _h(2), S + _h(3), "stuck_fault")
    late = _ep("rh_x", E0715 - _h(1), E0850, "stuck_tolerant")
    inside = _ep("rh_x", S + _h(4), S + _h(6), "stuck_fault")
    grouping = lg.group_episodes([early, anchor, inside, late])
    (group,) = grouping["groups"]
    assert group["members"] == [early, inside, late]
    assert grouping["beyond"] == 2
    assert group["episode"]["start"] == anchor["start"] and group["episode"]["end"] == anchor["end"]
    assert grouping["grouped"] == [group["episode"]]


def test_a_row_that_overlaps_two_stays_joins_the_first() -> None:
    first = _stay(start=S, end=S + _h(10), channel="rh_x")
    second = _stay(start=S + _h(8), end=S + _h(20), channel="rh_x")
    row = _ep("rh_x", S + _h(9), S + _h(9.5), "stuck_fault")
    later = _ep("rh_x", S + _h(15), S + _h(16), "stuck_fault")
    grouping = lg.group_episodes([second, row, first, later])              # the later stay listed first
    g1, g2 = grouping["groups"]
    assert g1["anchor"] is first and g1["members"] == [row]
    assert g2["anchor"] is second and g2["members"] == [later]
    assert g1["episode"]["sources"] == ["pinned_at_limit", "stuck_fault"]
    assert grouping["grouped"] == [g2["episode"], g1["episode"]]
    assert lg.row_lost([second, row, first, later], grouping) == {"lost": 0, "off_channel_changed": 0}


# ---------------------------------------------------------------------------
# the two label ends
# ---------------------------------------------------------------------------


def test_the_second_label_end_is_set_on_a_copy_for_the_target_case_only(tmp_path) -> None:
    cases = [
        _case("R02", "real", "normal", channels=["rh_y"], episodes="0", start=D, end=D + _h(4)),
        _target(),
        _case("G01", "generated", "humidity_stuck", channels=["rh_w"], episodes="1+", start=S, end=E0715),
    ]
    path = _write_cases(tmp_path, cases)
    loaded = schema.load_cases(path, path.with_name("types.json"))["cases"]
    before = copy.deepcopy(loaded)

    assert lg.cases_for(loaded, lg.END_0715) is loaded
    later = lg.cases_for(loaded, lg.END_0850)
    assert later is not loaded
    assert loaded == before                                                # the loaded list is unchanged
    by_id = {c["id"]: c for c in later}
    target = by_id[lg.TARGET_ID]
    assert target["period"]["end"] == lg.END_ALT and target["expected"]["period"]["end"] == lg.END_ALT
    # nothing else differs: with the two ends put back, the copy equals the loaded case (tolerances included)
    restored = copy.deepcopy(target)
    restored["period"]["end"] = restored["expected"]["period"]["end"] = lg.END_STORED
    assert restored == before[1]
    assert target["expected"]["tolerance_end_hours"] == 1 and target["expected"]["tolerance_start_hours"] == 6
    assert [c for c in later if c["id"] != lg.TARGET_ID] == [c for c in before if c["id"] != lg.TARGET_ID]
    with pytest.raises(ValueError):
        lg.cases_for(loaded, "end_0800")

    stored = path.read_bytes()
    report = lg.build_report(path, _raw([_stay(), *_members()]))
    assert path.read_bytes() == stored                                     # the cases file is never written
    assert report["label_ends"] == ["end_0715", "end_0850"]


def test_four_scores_each_kind_on_its_own_upload(tmp_path) -> None:
    cases = [
        _target(),
        _case("R02", "real", "humidity_stuck", channels=["rh_y"], episodes="1+", start=D, end=D + _h(4)),
        _case("G01", "generated", "humidity_stuck", channels=["rh_y"], episodes="1+", start=D, end=D + _h(4)),
    ]
    real = [_stay(end=MID), *_members(), _ep("rh_y", D + _h(1), D + _h(2), "stuck_tolerant")]
    gen = [_ep("t_y", D + _h(1), D + _h(2), "stuck_tolerant")]             # nothing on rh_y in the generated one
    report = lg.build_report(_write_cases(tmp_path, cases), _raw(real, gen, generated_ids=("G01",)))
    for end in lg.LABEL_ENDS:
        assert report["scores"][end] == {"today": {"passed": 1, "cases": 3}, "grouped": {"passed": 2, "cases": 3}}
        assert report["cases_gained"][end] == ["R01"] and report["cases_lost"][end] == []
        real_case = _case_entry(report, "R02")["ends"][end]
        assert (real_case["result_today"], real_case["result_grouped"]) == ("pass", "pass")
        gen_case = _case_entry(report, "G01")["ends"][end]
        assert (gen_case["result_today"], gen_case["reason_today"]) == ("fail", "count")
        assert gen_case["matched_today"] == gen_case["matched_grouped"] == 0
    assert report["groups"]["real"]["anchors"] == 1 and report["groups"]["generated"]["anchors"] == 0
    assert report["groups"]["real"]["members_by_source"] == {"stuck_fault": 1, "stuck_tolerant": 1}
    assert report["groups"]["real"]["anchors_by_mode"] == {"alert": 1, "shadow": 0, "other": 0}
    assert report["groups"]["real"]["members_by_mode"] == {"alert": 0, "shadow": 1, "other": 1}
    assert report["verdict"] == "r01_both"


def test_a_gain_of_the_label_alone_is_the_label_effect_and_not_a_gain_of_the_grouping(tmp_path) -> None:
    cases = [_target()]
    real = [_ep("rh_w", S + _h(1), E0850, "stuck_fault")]                   # one row, no stay
    report = lg.build_report(_write_cases(tmp_path, cases), _raw(real))
    early = _case_entry(report, lg.TARGET_ID)["ends"]["end_0715"]
    late = _case_entry(report, lg.TARGET_ID)["ends"]["end_0850"]
    assert (early["result_today"], early["result_grouped"]) == ("fail", "fail")
    assert early["reason_today"] == early["reason_grouped"] == "end_out_of_tolerance"
    assert (late["result_today"], late["result_grouped"]) == ("pass", "pass")
    assert report["label_effect"] == {"gained": [lg.TARGET_ID], "lost": []}
    assert report["cases_gained"] == {"end_0715": [], "end_0850": []}
    assert report["cases_lost"] == {"end_0715": [], "end_0850": []}
    assert report["r01"]["anchors_matched"] == 0
    assert report["verdict"] == "no_anchor"


def test_a_row_before_the_stay_keeps_the_target_failing_on_count_with_both_ends(tmp_path) -> None:
    cases = [_target()]
    noise = _ep("rh_w", S - _h(3), S - _h(2), "noise")                      # inside the widened window
    real = [noise, _stay(end=E0715), *_members()]
    report = lg.build_report(_write_cases(tmp_path, cases), _raw(real))
    r01 = report["r01"]
    assert r01["passes"] == {"end_0715": False, "end_0850": False}
    assert r01["anchors_matched"] == 1
    for end in lg.LABEL_ENDS:
        e = r01["ends"][end]
        assert (e["result_grouped"], e["reason_grouped"]) == ("fail", "count")
        assert e["matched_today"] == 4 and e["matched_grouped"] == 2
        assert e["outside_group_by_source"] == {"noise": 1}
        assert e["groups_matched"] == 1
    assert (r01["ends"]["end_0715"]["group_alone_result"], r01["ends"]["end_0715"]["group_alone_reason"]) \
        == ("pass", None)
    assert (r01["ends"]["end_0850"]["group_alone_result"], r01["ends"]["end_0850"]["group_alone_reason"]) \
        == ("fail", "end_out_of_tolerance")
    assert report["groups"]["real"]["other_source"] == {}                   # before the stay: not overlapping
    assert report["verdict"] == "r01_fails_both"


def test_the_target_passes_grouped_only_with_the_later_end(tmp_path) -> None:
    cases = [_target()]
    report = lg.build_report(_write_cases(tmp_path, cases), _raw([_stay(end=E0850), *_members()]))
    r01 = report["r01"]
    assert (r01["ends"]["end_0715"]["result_grouped"], r01["ends"]["end_0715"]["reason_grouped"]) \
        == ("fail", "end_out_of_tolerance")
    assert (r01["ends"]["end_0850"]["result_grouped"], r01["ends"]["end_0850"]["reason_grouped"]) == ("pass", None)
    assert r01["ends"]["end_0850"]["group_alone_result"] == "pass"
    assert r01["ends"]["end_0715"]["reason_today"] == "count"
    assert r01["passes"] == {"end_0715": False, "end_0850": True}
    assert report["verdict"] == "r01_only_0850"


def test_the_target_passes_with_both_ends_and_with_the_stored_end_only(tmp_path) -> None:
    path = _write_cases(tmp_path, [_target()])
    both = lg.build_report(path, _raw([_stay(end=MID), *_members()]))
    assert both["r01"]["passes"] == {"end_0715": True, "end_0850": True}
    assert both["verdict"] == "r01_both"
    stored = lg.build_report(path, _raw([_stay(end=E0715), *_members()]))
    assert stored["r01"]["passes"] == {"end_0715": True, "end_0850": False}
    assert stored["r01"]["ends"]["end_0850"]["reason_grouped"] == "end_out_of_tolerance"
    assert stored["verdict"] == "r01_only_0715"


def test_a_group_that_matches_a_case_none_of_its_rows_matched_reads_wider(tmp_path) -> None:
    stuck = ["stuck_fault", "stuck_tolerant"]
    cases = [
        _target(),
        _case("R02", "real", "humidity_stuck", channels=["rh_x"], episodes="1+", start=D + _h(5),
              end=D + _h(10), count_types=stuck),
    ]
    stay_x = _stay(start=D, end=D + _h(48), channel="rh_x")
    member_x = _ep("rh_x", D + _h(40), D + _h(44), "stuck_fault")          # in the stay, outside R02's window
    real = [_stay(end=MID), *_members(), stay_x, member_x]
    report = lg.build_report(_write_cases(tmp_path, cases), _raw(real))
    for end in lg.LABEL_ENDS:
        entry = _case_entry(report, "R02")["ends"][end]
        assert (entry["result_today"], entry["result_grouped"]) == ("fail", "pass")
        assert entry["wider"] == 1
        assert _case_entry(report, lg.TARGET_ID)["ends"][end]["wider"] == 0
        assert "R02" in report["cases_gained"][end]
    assert report["wider"] == ["R02"]
    assert lg.wider_of(cases[1], lg.group_episodes(real)["groups"], _types()) == 1
    assert report["r01"]["passes"] == {"end_0715": True, "end_0850": True}
    assert report["verdict"] == "wider"


def test_a_case_that_passes_today_and_fails_grouped_is_lost(tmp_path) -> None:
    cases = [
        _target(),
        _case("R03", "real", "stuck_fault", channels=["rh_x"], episodes="1", start=D + _h(20), end=D + _h(24),
              count_types=["stuck_fault"]),
    ]
    stay_x = _stay(start=D, end=D + _h(48), channel="rh_x")
    member_x = _ep("rh_x", D + _h(20), D + _h(24), "stuck_fault")
    report = lg.build_report(_write_cases(tmp_path, cases), _raw([_stay(end=MID), *_members(), stay_x, member_x]))
    for end in lg.LABEL_ENDS:
        entry = _case_entry(report, "R03")["ends"][end]
        assert (entry["result_today"], entry["result_grouped"]) == ("pass", "fail")
        assert entry["reason_grouped"] == "start_out_of_tolerance"
        assert entry["wider"] == 0
        assert report["cases_lost"][end] == ["R03"]
    assert report["wider"] == []
    assert report["verdict"] == "lost_case"


def test_absorbed_labelled_rows_are_counted_by_word_and_none_is_dropped(tmp_path) -> None:
    true_member = _ep("rh_w", S + _h(2), S + _h(4), "stuck_tolerant")
    false_member = _ep("rh_w", S + _h(5), S + _h(7), "stuck_tolerant")
    stay_x = _stay(start=D, end=D + _h(48), channel="rh_x")
    unclear_member = _ep("rh_x", D + _h(3), D + _h(5), "stuck_tolerant")   # in a stay the target does not match
    true_outside = _ep("rh_y", S + _h(2), S + _h(4), "stuck_tolerant")
    pair = _ep(["rh_w", "t_y"], S + _h(2), S + _h(4), "pair_air_canopy")
    real = [_stay(end=MID), true_member, false_member, stay_x, unclear_member, true_outside, pair]
    labelled = [
        _label(true_member, "true", start=_offset(S + _h(2), 1)),           # the same instant, other text
        _label(false_member, "false", start=_offset(S + _h(5), -3)),
        _label(unclear_member, "unclear"),
        _label(true_outside, "true"),
        _label(pair, "true"),
    ]
    assert labelled[0]["start"] != true_member["start"]
    groups = lg.group_episodes(real)["groups"]
    assert lg.absorbed_of(labelled, groups) == {"true": 1, "false": 1, "unclear": 1}
    report = lg.build_report(_write_cases(tmp_path, [_target()]), _raw(real, labelled=labelled))
    labels = report["labels"]
    assert labels["complete"] is True
    assert labels["stuck_tolerant"] == {"true": 2, "false": 1, "unclear": 1}
    assert labels["pair_air_canopy"] == {"true": 1, "false": 0, "unclear": 0}
    assert labels["absorbed"] == {"true": 1, "false": 1, "unclear": 1}
    assert labels["absorbed_in_target"] == {"true": 1, "false": 1, "unclear": 0}
    assert report["groups"]["real"]["lost"] == 0 and report["groups"]["real"]["off_channel_changed"] == 0
    assert report["groups"]["real"]["members"] == 3


def test_interplay_counts_the_episodes_two_cases_both_match_per_view_and_end(tmp_path) -> None:
    cases = [
        _target(),
        _case("R04", "real", "statistical", channels=["rh_w", "t_y"], episodes="1",
              start=E0850 + _h(0.25), end=E0850 + _h(0.75), tol_start=0.5, tol_end=1),
        _case("G05", "generated", "humidity_stuck", channels=["rh_w"], episodes="1+", start=D, end=D + _h(24)),
    ]
    real = [_stay(end=E0850), _ep("rh_w", E0850 - _h(2), E0850, "stuck_fault"),
            _ep(["rh_w", "t_y"], E0850 + _h(0.25), E0850 + _h(0.5), "statistical")]
    gen = [_ep("rh_w", D + _h(2), D + _h(4), "stuck_tolerant")]
    report = lg.build_report(_write_cases(tmp_path, cases), _raw(real, gen, generated_ids=("G05",)))
    assert report["interplay"]["ids"] == ["R01", "R04", "G05"]
    assert report["interplay"]["shared"] == [
        {"a": "R01", "b": "R04", "end": "end_0715", "today": 2, "grouped": 1},
        {"a": "R01", "b": "R04", "end": "end_0850", "today": 3, "grouped": 2},
    ]


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------


def _verdict_base() -> dict[str, Any]:
    clean = {"lost": 0, "off_channel_changed": 0, "beyond": 0}
    return {"ran": True,
            "r01": {"in_set": True, "stored_end_matches": True, "anchors_matched": 1,
                    "passes": {"end_0715": True, "end_0850": True}},
            "labels": {"complete": True},
            "groups": {"real": dict(clean), "generated": dict(clean)},
            "wider": [],
            "cases_lost": {"end_0715": [], "end_0850": []}}


def test_each_verdict_word_is_reached_in_order(tmp_path) -> None:
    def only_0715(d):
        d["r01"]["passes"] = {"end_0715": True, "end_0850": False}

    def only_0850(d):
        d["r01"]["passes"] = {"end_0715": False, "end_0850": True}

    def fails_both(d):
        d["r01"]["passes"] = {"end_0715": False, "end_0850": False}

    def lost(d):
        d["cases_lost"]["end_0850"] = ["R03"]

    def wider(d):
        d["wider"] = ["R02"]

    def beyond(d):
        d["groups"]["generated"]["beyond"] = 1

    def row_lost(d):
        d["groups"]["real"]["lost"] = 1

    def no_anchor(d):
        d["r01"]["anchors_matched"] = 0

    def not_comparable(d):
        d["r01"]["stored_end_matches"] = False

    def not_run(d):
        d["ran"] = False

    inputs = _verdict_base()
    assert lg.verdict_of(**inputs) == "r01_both"
    reached = ["r01_both"]
    # the four r01 words exclude each other; from r01_fails_both on, each step adds the condition of the earlier
    # word and keeps every later one: the earlier word wins
    for change, word in ((only_0715, "r01_only_0715"), (only_0850, "r01_only_0850"),
                         (fails_both, "r01_fails_both"), (lost, "lost_case"), (wider, "wider"),
                         (beyond, "member_beyond_span"), (row_lost, "row_lost"), (no_anchor, "no_anchor"),
                         (not_comparable, "not_comparable"), (not_run, "not_run")):
        change(inputs)
        assert lg.verdict_of(**inputs) == word
        alone = _verdict_base()
        change(alone)
        assert lg.verdict_of(**alone) == word
        reached.append(word)
    assert reached[::-1] == list(lg.VERDICTS)
    # the other conditions
    d = _verdict_base()
    d["r01"]["in_set"] = False
    assert lg.verdict_of(**d) == "not_comparable"
    d = _verdict_base()
    d["labels"]["complete"] = False
    assert lg.verdict_of(**d) == "not_comparable"
    d = _verdict_base()
    d["groups"]["generated"]["off_channel_changed"] = 1
    assert lg.verdict_of(**d) == "row_lost"
    d = _verdict_base()
    d["cases_lost"]["end_0715"] = ["R03"]
    assert lg.verdict_of(**d) == "lost_case"

    # through the report
    path = _write_cases(tmp_path, [_target()])
    raw = _raw([_stay(), *_members()])
    raw["real"] = None
    report = lg.build_report(path, raw)
    assert report["verdict"] == "not_run"
    assert report["scores"]["end_0715"] == {"today": None, "grouped": None}
    assert report["groups"]["real"] is None and report["labels"] is None
    raw = _raw([_stay(), *_members()])
    del raw["real"]["probe"]
    assert lg.build_report(path, raw)["verdict"] == "not_run"
    raw = _raw([_stay(), *_members()])
    raw["generated"] = None
    assert lg.build_report(path, raw)["verdict"] == "not_run"
    assert lg.build_report(path, _raw([_stay(), *_members()], complete=False))["verdict"] == "not_comparable"
    other = _write_cases(tmp_path / "other", [
        _case("R02", "real", "humidity_stuck", channels=["rh_w"], episodes="1+", start=S, end=E0715)])
    report = lg.build_report(other, _raw([_stay(), *_members()]))
    assert report["r01"]["in_set"] is False and report["r01"]["stored_end_matches"] is None
    assert report["verdict"] == "not_comparable"
    report = lg.build_report(path, _raw([_stay(start=S + _h(2), end=MID), _ep("rh_w", S, S + _h(3), "stuck_fault")]))
    assert report["groups"]["real"]["beyond"] == 1
    assert report["verdict"] == "member_beyond_span"


def test_a_stored_end_that_is_not_the_first_constant_reads_not_comparable(tmp_path) -> None:
    moved = _write_cases(tmp_path / "moved", [_target(end=E0715 + _h(0.25))])
    report = lg.build_report(moved, _raw([_stay(), *_members()]))
    assert report["r01"]["in_set"] is True and report["r01"]["stored_end_matches"] is False
    assert report["verdict"] == "not_comparable"
    earlier = _write_cases(tmp_path / "earlier", [_target(end=E0715 - _h(0.25))])
    report = lg.build_report(earlier, _raw([_stay(), *_members()]))
    assert report["r01"]["stored_end_matches"] is False
    assert report["verdict"] == "not_comparable"
    # the stored end as the first constant: the same input reads an r01 word
    same = _write_cases(tmp_path / "same", [_target(end=lg.END_STORED)])
    report = lg.build_report(same, _raw([_stay(), *_members()]))
    assert report["r01"]["stored_end_matches"] is True
    assert report["verdict"] == "r01_both"


# ---------------------------------------------------------------------------
# the report and the command
# ---------------------------------------------------------------------------


def _full() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cases = [
        _target(),
        _case("R04", "real", "statistical", channels=["rh_w", "t_y"], episodes="1",
              start=E0850 + _h(0.25), end=E0850 + _h(0.75), tol_start=0.5, tol_end=1),
        _case("R02", "real", "normal", channels=["rh_y"], episodes="0", start=D, end=D + _h(4)),
        _case("G05", "generated", "humidity_stuck", channels=["rh_w"], episodes="1+", start=D, end=D + _h(24)),
    ]
    tolerant = _ep("rh_w", S + _h(6), S + _h(9), "stuck_tolerant")
    real = [_ep("rh_w", S - _h(3), S - _h(2), "noise"), _stay(end=E0850),
            _ep("rh_w", S + _h(2), S + _h(5), "stuck_fault", table=ANOMALY), tolerant,
            _ep(["rh_w", "t_y"], E0850 + _h(0.25), E0850 + _h(0.5), "statistical")]
    raw = _raw(real, [_ep("rh_w", D + _h(2), D + _h(4), "stuck_tolerant")], generated_ids=("G05",),
               labelled=[_label(tolerant, "true")])
    return cases, raw


def test_report_is_counts_only(tmp_path) -> None:
    cases, raw = _full()
    report = lg.build_report(_write_cases(tmp_path, cases), raw)
    lg.check_counts_only(report)
    text = json.dumps(report)
    assert lg.END_STORED not in text and lg.END_ALT not in text
    assert str(E0715.year) + "-" not in text
    assert report["cases"] and report["r01"]["ends"]["end_0715"] is not None
    assert report["labels"]["absorbed"] == {"true": 1, "false": 0, "unclear": 0}
    for put_in in (
        lambda r: r["r01"].__setitem__("end", lg.END_ALT),
        lambda r: r["cases"][0].__setitem__("start", raw["real"]["episodes"][1]["start"]),
        lambda r: r["groups"]["real"].__setitem__("share", 0.5),
    ):
        bad = copy.deepcopy(report)
        put_in(bad)
        with pytest.raises(ValueError):
            lg.check_counts_only(bad)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_upload(*args, **kwargs):
        raise AssertionError("no upload may start")

    monkeypatch.setattr(lg, "measure", no_upload)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert lg.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert lg.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert lg.main(["--out-dir", str(REPO_ROOT / "lg_out")]) == 3                # inside the repository
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (REPO_ROOT / "lg_out").exists()
    monkeypatch.setenv(run.FORCE_OFF_ENV, "all")
    assert lg.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


def test_the_command_writes_the_report_and_keeps_the_raw_file_in_the_work_directory(monkeypatch, tmp_path,
                                                                                    capsys) -> None:
    cases, raw = _full()
    cases_path = _write_cases(tmp_path / "set", cases)
    stored = cases_path.read_bytes()
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    calls: list[tuple[str, str]] = []

    def fake_measure(tenant_csv, cases_arg):
        calls.append((str(tenant_csv), str(cases_arg)))
        return copy.deepcopy(raw)

    monkeypatch.setattr(lg, "measure", fake_measure)
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert lg.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    assert calls == [(str(tenant), str(cases_path))]
    assert cases_path.read_bytes() == stored
    text = (out / lg.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n") and text.startswith("{\n \"rule\": \"RG1\"")
    written = json.loads(text)
    lg.check_counts_only(written)
    assert written["verdict"] in lg.VERDICTS and written["target"] == lg.TARGET_ID
    raw_path = out / lg.WORK_DIR_NAME / "raw.json"
    assert raw_path.is_file()
    year = str(E0715.year) + "-"
    assert year in raw_path.read_text(encoding="utf-8") and year not in text
    assert sorted(p.name for p in out.iterdir()) == sorted([lg.REPORT_FILE, lg.WORK_DIR_NAME])
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].startswith(f"limit group probe: verdict={written['verdict']} rule=RG1 target=R01 ")
    for word in ("end_0715_today=", "end_0850_grouped=", "cases_gained_end_0850=", "cases_lost_end_0715=",
                 "label_effect=", "wider=", "r01_passes_end_0850="):
        assert word in printed[0], word
    assert sum(line.startswith("groups ") for line in printed) == 2
    assert sum(line.startswith("r01 ") for line in printed) == 2
    assert sum(line.startswith("labels ") for line in printed) == 1
    assert sum(line.startswith("case ") for line in printed) == 2 * len(cases)
    assert sum(line.startswith("interplay ") for line in printed) == len(written["interplay"]["shared"]) == 2
    assert not any(year in line for line in printed)
