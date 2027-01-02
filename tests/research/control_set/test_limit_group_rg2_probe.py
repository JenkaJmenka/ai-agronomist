"""Tests for the limit group RG2 probe: rule RG2 in its two window arms, the four views, the removed and hidden
counts, the verdict words, the R04 start check and the counts-only report (ADR-101 section 11.22; T-RG-2).

No tenant data. Cases, types, episodes, stay records and labelled rows are hand-built with made-up channel keys
(``rh_a`` .. ``rh_h``). Every timestamp comes from a closed formula on :data:`rg.END_EXPECTED` and
``datetime.timedelta`` (:data:`E`, :data:`S`, :data:`A`, :data:`G0`); no random generator. The window values
(:data:`DAY_H`, the stored gaps) are the tests' own inputs. Only
``test_a_step_episode_at_the_step_sample_or_one_sample_late_passes_the_committed_step_case`` reads the committed
set, and it asserts only that the offsets 0 and 1 pass in both forms.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.research.control_set import limit_group_probe as lg
from tests.research.control_set import limit_group_rg2_probe as rg
from tests.research.control_set import run, schema

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
SITE, ANOMALY = "site_detector_episodes", "anomaly_episodes"
CHANNELS = ["rh_a", "rh_b", "rh_c", "rh_d", "rh_e", "rh_f", "rh_g", "rh_h"]

DAY_H = 24                                           # the tests' own day window, in hours
GAP_H = 7.0                                          # the tests' own stored gap of the target's stay
E = dt.datetime.fromisoformat(rg.END_EXPECTED)       # the target's period end
S = E - dt.timedelta(days=30)                        # the target's period start
A = S + dt.timedelta(hours=4)                        # the target's stay starts here
G0 = E - dt.timedelta(days=60)                       # a stay of the generated upload, far from the target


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


def _stay(start: dt.datetime = A, end: dt.datetime = E, channel: str = "rh_a", mode: str = "alert") -> dict:
    return _ep(channel, start, end, "pinned_at_limit", mode=mode)


def _record(anchor: dict[str, Any], gap: Any = GAP_H, cap: Any = "exact_gate") -> dict[str, Any]:
    return {"channels": list(anchor["channels"]), "start": anchor["start"], rg.GAP_KEY: gap, "cap_source": cap}


def _members(channel: str = "rh_a") -> list[dict[str, Any]]:
    return [_ep(channel, A + _h(1), A + _h(4), "stuck_fault", table=ANOMALY),
            _ep(channel, A + _h(5), A + _h(8), "stuck_tolerant")]


def _lead_noise(channel: str = "rh_a", silence: float = 6) -> dict[str, Any]:
    """A noise row ending ``silence`` hours before the target's stay, one hour long."""
    return _ep(channel, A - _h(silence + 1), A - _h(silence), "noise", table=ANOMALY)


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
            "generated": {"family": "noise", "variant": "default", "week": 1, "day": 2}
            if kind == "generated" else None}


def _target(end: dt.datetime | str = E) -> dict[str, Any]:
    """The target case, built by hand: exactly one episode, 6 h before the start, 0.1 h after the end."""
    case = _case(rg.TARGET_ID, "real", "pinned_at_limit", channels=["rh_a"], episodes="1", start=S, end=E,
                 tol_start=6, tol_end=0.1)
    if isinstance(end, str):
        case["period"]["end"] = case["expected"]["period"]["end"] = end
    elif end != E:
        case["period"]["end"] = case["expected"]["period"]["end"] = end.isoformat()
    return case


def _write_cases(root: Path, cases: list[dict[str, Any]]) -> Path:
    doc = {"set_version": 4, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _upload(eps: list[dict[str, Any]], probe: Any) -> dict[str, Any]:
    out = {"episodes": copy.deepcopy(eps),
           "meta": {"file_start": (G0 - dt.timedelta(days=10)).isoformat(),
                    "file_end": (E + dt.timedelta(days=5)).isoformat()}}
    if probe is not None:
        out["probe"] = probe
    return out


def _raw(real_eps: list[dict[str, Any]], gen_eps: list[dict[str, Any]] | None = None, *,
         stays: list[dict[str, Any]] | None = None, gen_stays: list[dict[str, Any]] | None = None,
         labelled: list[dict[str, Any]] | None = None, complete: Any = True, day: Any = DAY_H,
         generated_ids: tuple[str, ...] = ()) -> dict[str, Any]:
    real_probe = {"file_start": None, "file_end": None, "window_samples": 1, "channels": None,
                  "labelled": list(labelled or []), "labels_complete": complete, "stays": list(stays or [])}
    gen_probe = {"labelled": None, "labels_complete": None, "stays": list(gen_stays or [])}
    return {
        "tenant_sha256": "0" * 8,
        "channel_keys": list(CHANNELS),
        "injection": {gid: {"samples": 12, "clipped": 0, "weakened": False, "not_injected": False}
                      for gid in generated_ids},
        run.REAL: _upload(real_eps, real_probe),
        run.GENERATED: _upload(gen_eps or [], gen_probe),
        "errors": {},
        "day_window_hours": day,
        "sample_minutes": 5,
    }


def _label(episode: dict[str, Any], word: str) -> dict[str, Any]:
    did = episode["sources"][0]
    return {"detector_id": did, "binding_key": f"{did}:{'+'.join(episode['channels'])}",
            "channels": list(episode["channels"]), "start": episode["start"], "end": episode["end"],
            "label": word}


def _types() -> dict[str, Any]:
    return schema.load_types(TYPES_SOURCE)


def _case_entry(report: dict[str, Any], cid: str) -> dict[str, Any]:
    found = [c for c in report["cases"] if c["id"] == cid]
    assert len(found) == 1
    return found[0]


def _scenario(silence: float = 6, gap: Any = GAP_H) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The target's stay with two RG1 members and one noise row ``silence`` hours before it (stored gap ``gap``)."""
    stay = _stay()
    real = [_lead_noise(silence=silence), stay, *_members()]
    return real, {"stays": [_record(stay, gap)]}


# ---------------------------------------------------------------------------
# rule RG2 (pure)
# ---------------------------------------------------------------------------


def test_the_family_is_read_from_the_types_file_by_target() -> None:
    types = {
        "types": {"stuck_fault": {"name": "stuck_fault", "target": "stuck"},
                  "pinned_at_limit": {"name": "pinned_at_limit", "target": "stuck_at_physical_limit"},
                  "statistical": {"name": "statistical", "target": None},
                  "pair_air_canopy": {"name": "pair_air_canopy", "target": "pair_divergence"},
                  "setpoint_not_reached": {"name": "setpoint_not_reached", "target": "setpoint_not_reached"},
                  "hiss": {"name": "hiss", "target": "noise"}},
        "sources": {"src_stuck": "stuck_fault", "src_limit": "pinned_at_limit", "src_null": "statistical",
                    "src_pair": "pair_air_canopy", "src_setpoint": "setpoint_not_reached",
                    "src_made_up": "hiss", "src_no_type": "no_such_type"},
    }
    family = rg.family_sources(types)
    assert family == {"src_stuck", "src_limit", "src_made_up"}
    for out in ("src_null", "src_pair", "src_setpoint", "src_no_type", "src_not_in_file"):
        assert out not in family
        assert rg.is_family_row(_ep("rh_a", A, E, out), family) is False
    assert rg.is_family_row(_ep("rh_a", A, E, ["src_made_up", "src_stuck"]), family) is True
    assert rg.is_family_row(_ep("rh_a", A, E, ["src_made_up", "src_null"]), family) is False
    assert rg.is_family_row(_ep("rh_a", A, E, []), family) is False
    # the committed types file: the two stuck sources, the limit and noise are in; statistical is out
    committed = rg.family_sources(_types())
    assert {"pinned_at_limit", "stuck_fault", "stuck_tolerant", "noise"} <= committed
    assert "statistical" not in committed and "pair_air_canopy" not in committed


def test_a_family_row_that_ends_within_the_window_before_the_stay_is_taken_and_the_group_keeps_the_stay_span() \
        -> None:
    window = _h(6)
    stay = _stay()
    exact = _ep("rh_a", A - window - _h(1), _offset(A - window, 9), "noise", table=ANOMALY)
    eps = [exact, stay]
    before = copy.deepcopy(eps)
    out = rg.group_arm(eps, _types(), rg.ARM_DAY, stays=[], day=window)
    assert eps == before                                           # the input is unchanged
    assert out["taken"] == 1 and out["taken_by_position"] == {"inside": 0, "lead": 1}
    (group,) = out["groups"]
    assert group["taken"] == [{"row": exact, "position": "lead"}]
    assert group["episode"]["start"] == stay["start"] and group["episode"]["end"] == stay["end"]
    assert group["episode"]["sources"] == ["noise", "pinned_at_limit"]
    assert out["view"] == [group["episode"]]
    assert out["starts_before_window"] == 1 and out["beyond_end"] == 0

    late = _ep("rh_a", A - window - _h(1), _offset(A - window - dt.timedelta(microseconds=1), -5), "noise",
               table=ANOMALY)
    out = rg.group_arm([late, stay], _types(), rg.ARM_DAY, stays=[], day=window)
    assert out["taken"] == 0
    assert out["view"][0] is late and out["view"][1]["sources"] == ["pinned_at_limit"]


def test_a_noise_row_inside_the_stay_is_taken_and_rows_outside_the_family_are_not() -> None:
    stay = _stay(end=A + _h(20))
    noise_in = _ep("rh_a", A + _h(2), A + _h(3), "noise", table=ANOMALY)
    stat_in = _ep("rh_a", A + _h(4), A + _h(5), "statistical")
    stat_lead = _ep("rh_a", A - _h(3), A - _h(2), "statistical")
    mixed = _ep("rh_a", A + _h(6), A + _h(7), ["noise", "statistical"], table=ANOMALY)
    other_channel = _ep("rh_b", A + _h(2), A + _h(3), "noise", table=ANOMALY)
    two_channels = _ep(["rh_a", "rh_b"], A + _h(2), A + _h(3), "noise", table=ANOMALY)
    eps = [stat_lead, stay, noise_in, stat_in, mixed, other_channel, two_channels]
    for arm in rg.ARMS:
        out = rg.group_arm(eps, _types(), arm, stays=[_record(stay, 6)], day=_h(DAY_H))
        (group,) = out["groups"]
        assert [t["row"] for t in group["taken"]] == [noise_in]
        assert group["taken"][0]["position"] == "inside"
        assert out["taken"] == 1 and group["episode"]["sources"] == ["noise", "pinned_at_limit"]
        assert out["not_family"] == {"noise": 1, "statistical": 3}
        kept = [stat_lead, stat_in, mixed, other_channel, two_channels]
        assert all(any(v is e for v in out["view"]) for e in kept)
        assert len(out["view"]) == 1 + len(kept)
        assert out["lost"] == 0 and out["off_channel_changed"] == 0


def test_the_own_gap_arm_reads_each_stay_stored_gap_and_the_day_arm_one_window() -> None:
    stays, records, eps = [], [], []
    inside_rows, lead_rows = {}, {}
    gaps: dict[str, Any] = {"rh_a": 3.0, "rh_b": 8, "rh_c": "none", "rh_d": True, "rh_e": 0, "rh_f": math.nan,
                            "rh_g": math.inf, "rh_h": "twice"}
    for ch, gap in gaps.items():
        stay = _stay(channel=ch, end=A + _h(10))
        stays.append(stay)
        inside_rows[ch] = _ep(ch, A + _h(1), A + _h(2), "noise", table=ANOMALY)
        lead_rows[ch] = _ep(ch, A - _h(6), A - _h(5), "noise", table=ANOMALY)   # 5 h of silence
        eps += [stay, inside_rows[ch], lead_rows[ch]]
        if gap == "none":
            continue
        if gap == "twice":
            records += [_record(stay, 8), _record(stay, 8)]
            continue
        records.append(_record(stay, gap))
    by_channel = {}
    out = rg.group_arm(eps, _types(), rg.ARM_OWN_GAP, stays=records, day=_h(DAY_H))
    for g in out["groups"]:
        by_channel[g["anchor"]["channels"][0]] = g
    assert by_channel["rh_a"]["window"] == _h(3) and by_channel["rh_b"]["window"] == _h(8)
    assert [t["row"] for t in by_channel["rh_a"]["taken"]] == [inside_rows["rh_a"]]            # 5 h > 3 h
    assert [t["row"] for t in by_channel["rh_b"]["taken"]] == [inside_rows["rh_b"], lead_rows["rh_b"]]
    for ch in ("rh_c", "rh_d", "rh_e", "rh_f", "rh_g", "rh_h"):
        assert by_channel[ch]["window"] is None, ch
        assert [t["row"] for t in by_channel[ch]["taken"]] == [inside_rows[ch]], ch
    assert out["taken_by_position"] == {"inside": 8, "lead": 1}

    out = rg.group_arm(eps, _types(), rg.ARM_DAY, stays=records, day=_h(DAY_H))
    for g in out["groups"]:
        ch = g["anchor"]["channels"][0]
        assert g["window"] == _h(DAY_H)
        assert [t["row"] for t in g["taken"]] == [inside_rows[ch], lead_rows[ch]], ch
    assert out["taken_by_position"] == {"inside": 8, "lead": 8}


def test_the_silence_is_measured_from_the_stay_start_and_never_from_a_taken_row() -> None:
    stay = _stay()
    near = _ep("rh_a", A - _h(3), A - _h(2), "noise", table=ANOMALY)      # 2 h before the stay: taken
    far = _ep("rh_a", A - _h(8), A - _h(7), "noise", table=ANOMALY)       # 7 h before the stay, 4 h before near
    inside = _ep("rh_a", A + _h(1), A + _h(2), "noise", table=ANOMALY)
    for arm, kwargs in ((rg.ARM_DAY, {"stays": [], "day": _h(6)}),
                        (rg.ARM_OWN_GAP, {"stays": [_record(stay, 6)], "day": _h(DAY_H)})):
        out = rg.group_arm([far, near, stay, inside], _types(), arm, **kwargs)
        (group,) = out["groups"]
        assert {id(t["row"]) for t in group["taken"]} == {id(near), id(inside)}, arm
        assert out["view"][0] is far


def test_a_row_that_fits_two_stays_is_taken_by_the_first() -> None:
    first = _stay(start=A, end=A + _h(2))
    second = _stay(start=A + _h(5), end=A + _h(9))
    row = _ep("rh_a", A + _h(1), A + _h(3), "noise", table=ANOMALY)   # inside the first, lead of the second
    out = rg.group_arm([second, row, first], _types(), rg.ARM_DAY, stays=[], day=_h(DAY_H))
    assert [g["anchor"] for g in out["groups"]] == [first, second]      # RG1's order, not the input order
    assert out["groups"][0]["taken"] == [{"row": row, "position": "inside"}]
    assert out["groups"][1]["taken"] == []
    assert out["taken"] == 1 and out["beyond_end"] == 1
    assert out["lost"] == 0 and len(out["view"]) == 2
    assert out["groups"][1]["episode"]["sources"] == ["pinned_at_limit"]


def test_the_rg1_view_is_the_view_of_limit_group_probe(tmp_path) -> None:
    real, probe = _scenario()
    real.append(_ep("rh_b", A, A + _h(2), "statistical"))
    out = rg.group_arm(real, _types(), rg.ARM_DAY, stays=probe["stays"], day=_h(DAY_H))
    expected = lg.group_episodes(real)
    assert out["rg1"]["grouped"] == expected["grouped"]
    assert [g["members"] for g in out["rg1"]["groups"]] == [g["members"] for g in expected["groups"]]
    assert [g["members"] for g in out["groups"]] == [g["members"] for g in expected["groups"]]
    report = rg.build_report(_write_cases(tmp_path, [_target()]), _raw(real, **probe))
    assert report["groups"]["real"]["rg1"] == lg._group_counts(real, expected)
    assert report["groups"]["real"]["rg1"]["members"] == 2
    # without a family row near the stay, every RG2 view is the RG1 view
    bare = [r for r in real if r["sources"] != ["noise"]]
    for arm in rg.ARMS:
        assert rg.group_arm(bare, _types(), arm, stays=probe["stays"], day=_h(DAY_H))["view"] == \
            lg.group_episodes(bare)["grouped"]


def test_every_row_is_unchanged_or_in_exactly_one_group() -> None:
    first = _stay(end=A + _h(12))
    second = _stay(channel="rh_b", start=A + _h(1), end=A + _h(10))
    eps = [_lead_noise(), first, *_members(), _lead_noise("rh_b", silence=2), second,
           _ep("rh_b", A + _h(2), A + _h(3), "stuck_fault", table=ANOMALY),
           _ep("rh_b", A + _h(4), A + _h(5), "noise", table=ANOMALY),
           _ep("rh_a", A + _h(6), A + _h(7), "statistical"), _ep("rh_c", A, A + _h(1), "noise", table=ANOMALY),
           _ep(["rh_a", "rh_c"], A, A + _h(1), "statistical")]
    before = copy.deepcopy(eps)
    for arm in rg.ARMS:
        out = rg.group_arm(eps, _types(), arm, stays=[_record(first, 7), _record(second, 7)], day=_h(DAY_H))
        assert out["lost"] == 0 and out["off_channel_changed"] == 0
        assert out["taken"] == 3
        group_eps = {id(g["episode"]) for g in out["groups"]}
        for e in eps:
            in_view = sum(1 for v in out["view"] if v is e)
            in_groups = sum(1 for g in out["groups"]
                            for r in [g["anchor"], *g["members"], *(t["row"] for t in g["taken"])] if r is e)
            assert in_view + in_groups == 1, e
        # twelve rows: two anchors become two groups, three RG1 members and three taken rows leave the view
        assert len(out["view"]) == len(eps) - 3 - 3
        assert sum(1 for v in out["view"] if id(v) in group_eps) == 2
    assert eps == before


# ---------------------------------------------------------------------------
# the report: scores, words, hidden and removed rows
# ---------------------------------------------------------------------------


def test_the_target_passes_when_the_row_before_the_stay_is_taken(tmp_path) -> None:
    real, probe = _scenario(silence=6, gap=GAP_H)
    report = rg.build_report(_write_cases(tmp_path, [_target()]), _raw(real, **probe))
    views = report["r01"]["views"]
    for v in ("today", "rg1"):
        assert (views[v]["result"], views[v]["reason"]) == ("fail", "count"), v
    assert views["today"]["matched"] == 4 and views["rg1"]["matched"] == 2
    assert views["rg1"]["outside_group_by_source"] == {"noise": 1}
    for v in ("rg2_own_gap", "rg2_day"):
        assert (views[v]["result"], views[v]["reason"], views[v]["matched"]) == ("pass", None, 1), v
        assert views[v]["groups_matched"] == 1 and views[v]["outside_group_by_source"] == {}
        assert views[v]["group_alone_result"] == "pass"
    assert views["today"]["groups_matched"] is None
    assert report["r01"]["passes"] == {"own_gap": True, "day": True}
    assert report["r01"]["gap_known"] is True and report["r01"]["anchors_matched"] == 1
    assert report["compare"]["own_gap"]["vs_rg1"] == {"gained": ["R01"], "lost": []}
    assert report["windows"]["day_minutes"] == DAY_H * 60
    assert report["windows"]["anchors"]["real"] == [{"mode": "alert", "gap_minutes": int(GAP_H * 60),
                                                     "gap_source": "exact_gate", "matches_target": True}]
    assert (report["verdict"], report["verdict_day"]) == ("r01_passes", "r01_passes")


def test_a_row_outside_the_stay_gap_and_inside_the_day_reads_no_gain_and_r01_passes(tmp_path) -> None:
    real, probe = _scenario(silence=6, gap=5)
    report = rg.build_report(_write_cases(tmp_path, [_target()]), _raw(real, **probe))
    assert report["groups"]["real"]["arms"]["own_gap"]["taken"] == 0
    assert report["groups"]["real"]["arms"]["day"]["taken"] == 1
    assert report["r01"]["passes"] == {"own_gap": False, "day": True}
    assert report["compare"]["own_gap"]["vs_rg1"]["gained"] == []
    assert (report["verdict"], report["verdict_day"]) == ("no_gain", "r01_passes")


def test_a_silent_case_whose_only_row_is_taken_reads_match_removed_and_not_a_gain(tmp_path) -> None:
    real, probe = _scenario()
    # a second stay on another channel, far from the target, with a noise row 6 h before it (gap 7 h)
    second = _stay(start=G0, end=G0 + _h(10), channel="rh_b")
    real += [_ep("rh_b", G0 - _h(7), G0 - _h(6), "noise", table=ANOMALY), second]
    probe["stays"].append(_record(second, GAP_H))
    silent = _case("R02", "real", "normal", channels=["rh_b"], episodes="0", start=G0 - _h(7), end=G0 - _h(6),
                   tol_start=0.5, tol_end=0.5)
    report = rg.build_report(_write_cases(tmp_path, [_target(), silent]), _raw(real, **probe))
    entry = _case_entry(report, "R02")
    assert entry["views"]["today"]["result"] == "fail" and entry["views"]["rg1"]["result"] == "fail"
    for arm in rg.ARMS:
        assert entry["views"][rg.view_of(arm)]["result"] == "pass"
        assert entry["arms"][arm] == {"wider": 0, "matches_absorbed": 1, "matches_removed": 1,
                                      "matches_hidden": 0}
        assert "R02" in report["compare"][arm]["vs_today"]["gained"]
    assert report["r01"]["passes"] == {"own_gap": True, "day": True}
    assert (report["verdict"], report["verdict_day"]) == ("match_removed", "match_removed")

    # a removed match is read before no_gain: the target already passes under RG1 (no row before its stay), so
    # nothing is gained against RG1; a 1+ case keeps a second noise row in the arm own_gap and passes there
    stay = _stay()
    removed_row = _ep("rh_b", G0 - _h(7), G0 - _h(6), "noise", table=ANOMALY)        # 6 h before: taken
    kept_row = _ep("rh_b", G0 - _h(9), G0 - _h(8.5), "noise", table=ANOMALY)         # 8.5 h: own_gap keeps it
    real = [stay, *_members(), kept_row, removed_row, second]
    watch = _case("R03", "real", "noise", channels=["rh_b"], episodes="1+", start=G0 - _h(9), end=G0 - _h(6),
                  tol_start=0.5, tol_end=0.5, count_types=["noise"])
    report = rg.build_report(_write_cases(tmp_path / "no_gain", [_target(), watch]),
                             _raw(real, stays=[_record(stay, GAP_H), _record(second, GAP_H)]))
    assert report["compare"]["own_gap"]["vs_rg1"] == {"gained": [], "lost": []}
    entry = _case_entry(report, "R03")
    assert entry["views"]["rg2_own_gap"]["result"] == "pass"
    assert entry["arms"]["own_gap"]["matches_removed"] == 1
    assert report["verdict"] == "match_removed"


def _generated_case(cid: str, start: dt.datetime, end: dt.datetime) -> dict[str, Any]:
    return _case(cid, "generated", "noise", channels=["rh_b"], episodes="1+", start=start, end=end,
                 tol_start=0.5, tol_end=0.5, count_types=["noise"])


def test_an_injected_fault_taken_more_than_a_day_after_the_group_start_is_hidden_in_an_older_group(tmp_path) \
        -> None:
    real, probe = _scenario()
    gen_stay = _stay(start=G0, end=G0 + dt.timedelta(days=10), channel="rh_b")
    for offset, hidden, word in ((_h(DAY_H) + dt.timedelta(minutes=5), 1, "hidden_in_older_group"),
                                 (_h(DAY_H), 0, "r01_passes")):
        fault = _ep("rh_b", G0 + offset, G0 + offset + _h(1), "noise", table=ANOMALY)
        case = _generated_case("G01", G0 + offset, G0 + offset + _h(1))
        path = _write_cases(tmp_path / str(hidden), [_target(), case])
        report = rg.build_report(path, _raw(real, [gen_stay, fault], **probe, generated_ids=("G01",)))
        entry = _case_entry(report, "G01")
        for arm in rg.ARMS:
            assert entry["views"][rg.view_of(arm)]["result"] == "pass", arm
            assert entry["arms"][arm] == {"wider": 0, "matches_absorbed": 1, "matches_removed": 0,
                                          "matches_hidden": hidden}
            assert report["hidden"][arm]["added_case_matches"] == hidden
            assert report["groups"]["generated"]["arms"][arm]["taken"] == 1
        assert entry["views"]["today"]["result"] == "pass"
        assert (report["verdict"], report["verdict_day"]) == (word, word)


def test_hidden_rows_of_the_rg1_members_are_reported_and_are_no_condition(tmp_path) -> None:
    real, probe = _scenario()
    second = _stay(start=G0, end=G0 + _h(100), channel="rh_b")                    # far from the target
    late = _ep("rh_b", G0 + _h(DAY_H + 2), G0 + _h(DAY_H + 3), "stuck_tolerant")  # an RG1 member, late
    real += [second, late]
    watch = _case("R05", "real", "stuck_tolerant", channels=["rh_b"], episodes="1+", start=G0 + _h(DAY_H + 2),
                  end=G0 + _h(DAY_H + 3), tol_start=0.5, tol_end=0.5, count_types=["stuck_tolerant"])
    report = rg.build_report(_write_cases(tmp_path, [_target(), watch]),
                             _raw(real, **probe, labelled=[_label(late, "true")]))
    for arm in rg.ARMS:
        assert report["hidden"][arm] == {"added_true": 0, "added_case_matches": 0, "rg1_true": 1,
                                         "rg1_case_matches": 1}
    assert report["labels"]["absorbed_rg1"] == {"true": 1, "false": 0, "unclear": 0}
    assert (report["verdict"], report["verdict_day"]) == ("r01_passes", "r01_passes")


def test_taken_rows_are_counted_by_source_channel_mode_position_and_label(tmp_path) -> None:
    stay = _stay(end=A + _h(30))
    lead_noise = _lead_noise(silence=2)                                          # anomaly table: mode other
    inside_1 = _ep("rh_a", A + _h(10), A + _h(11), "noise", mode="shadow")
    inside_2 = _ep("rh_a", A + _h(12), A + _h(13), "noise", mode="shadow")
    lead_tolerant = _ep("rh_a", A - _h(5), A - _h(4), "stuck_tolerant", mode="alert")
    gen_stay = _stay(start=G0, end=G0 + _h(10), channel="rh_b")
    gen_lead = _ep("rh_b", G0 - _h(3), G0 - _h(2), "stuck_tolerant", mode="alert")
    raw = _raw([lead_tolerant, lead_noise, stay, inside_1, inside_2], [gen_stay, gen_lead],
               stays=[_record(stay, 6)], gen_stays=[_record(gen_stay, 6)],
               labelled=[_label(lead_tolerant, "false"), {**_label(gen_lead, "true")}])
    report = rg.build_report(_write_cases(tmp_path, [_target(end=A + _h(30))]), raw)
    for arm in rg.ARMS:
        real_arm = report["groups"]["real"]["arms"][arm]
        assert real_arm["rows"] == [
            {"sources": "noise", "channel": "rh_a", "mode": "other", "position": "lead", "label": "unlabelled",
             "count": 1},
            {"sources": "noise", "channel": "rh_a", "mode": "shadow", "position": "inside",
             "label": "unlabelled", "count": 2},
            {"sources": "stuck_tolerant", "channel": "rh_a", "mode": "alert", "position": "lead",
             "label": "false", "count": 1},
        ]
        assert real_arm["taken"] == 4 and real_arm["taken_by_position"] == {"inside": 2, "lead": 2}
        assert report["groups"]["generated"]["arms"][arm]["rows"] == [
            {"sources": "stuck_tolerant", "channel": "rh_b", "mode": "alert", "position": "lead",
             "label": "unlabelled", "count": 1}]
        assert report["labels"]["absorbed_taken"][arm] == {"true": 0, "false": 1, "unclear": 0}


def test_a_case_that_passes_today_or_under_rg1_and_fails_in_an_arm_is_lost(tmp_path) -> None:
    real, probe = _scenario()
    second = _stay(start=G0, end=G0 + _h(200), channel="rh_b")                    # far from the target
    inside = _ep("rh_b", G0 + _h(100), G0 + _h(101), "noise", table=ANOMALY)
    real += [second, inside]
    exact = _case("R06", "real", "noise", channels=["rh_b"], episodes="1", start=G0 + _h(100),
                  end=G0 + _h(101), tol_start=0.5, tol_end=0.5, count_types=["noise"])
    report = rg.build_report(_write_cases(tmp_path, [_target(), exact]), _raw(real, **probe))
    entry = _case_entry(report, "R06")
    assert entry["views"]["today"]["result"] == "pass" and entry["views"]["rg1"]["result"] == "pass"
    for arm in rg.ARMS:
        assert (entry["views"][rg.view_of(arm)]["result"],
                entry["views"][rg.view_of(arm)]["reason"]) == ("fail", "start_out_of_tolerance")
        assert entry["arms"][arm]["wider"] == 0 and entry["arms"][arm]["matches_removed"] == 0
        assert report["compare"][arm] == {"vs_today": {"gained": ["R01"], "lost": ["R06"]},
                                          "vs_rg1": {"gained": ["R01"], "lost": ["R06"]}}
    assert (report["verdict"], report["verdict_day"]) == ("lost_case", "lost_case")
    # lost against RG1 alone is lost too
    d = _verdict_base()
    d["compare"]["own_gap"]["vs_rg1"]["lost"] = ["R07"]
    assert rg.verdict_of("own_gap", **d) == "lost_case"
    assert rg.verdict_of("day", **d) == "r01_passes"


def _verdict_base() -> dict[str, Any]:
    clean_rg1 = {"lost": 0, "off_channel_changed": 0, "beyond": 0}
    clean_arm = {"lost": 0, "off_channel_changed": 0, "beyond_end": 0}
    per_kind = {"rg1": dict(clean_rg1), "arms": {arm: dict(clean_arm) for arm in rg.ARMS}}
    return {"ran": True, "day_ok": True,
            "r01": {"in_set": True, "stored_end_matches": True, "anchors_matched": 1, "gap_known": True,
                    "passes": {arm: True for arm in rg.ARMS}},
            "labels": {"complete": True},
            "groups": {"real": copy.deepcopy(per_kind), "generated": copy.deepcopy(per_kind)},
            "cases": [{"id": "R02", "arms": {arm: {"wider": 0, "matches_absorbed": 0, "matches_removed": 0,
                                                   "matches_hidden": 0} for arm in rg.ARMS}}],
            "compare": {arm: {"vs_today": {"gained": ["R01"], "lost": []},
                              "vs_rg1": {"gained": ["R01"], "lost": []}} for arm in rg.ARMS},
            "hidden": {arm: {"added_true": 0, "added_case_matches": 0, "rg1_true": 0, "rg1_case_matches": 0}
                       for arm in rg.ARMS}}


def test_each_verdict_word_is_reached_in_order(tmp_path) -> None:
    arm = "own_gap"

    def r01_fails(d):
        d["r01"]["passes"][arm] = False

    def no_gain(d):
        d["compare"][arm]["vs_rg1"]["gained"] = []

    def hidden(d):
        d["hidden"][arm]["added_true"] = 1

    def lost(d):
        d["compare"][arm]["vs_today"]["lost"] = ["R03"]

    def removed(d):
        d["cases"][0]["arms"][arm]["matches_removed"] = 1

    def wider(d):
        d["cases"][0]["arms"][arm]["wider"] = 1

    def beyond(d):
        d["groups"]["generated"]["arms"][arm]["beyond_end"] = 1

    def row_lost(d):
        d["groups"]["real"]["arms"][arm]["lost"] = 1

    def no_anchor(d):
        d["r01"]["anchors_matched"] = 0

    def not_comparable(d):
        d["labels"]["complete"] = False

    def not_run(d):
        d["ran"] = False

    inputs = _verdict_base()
    assert rg.verdict_of(arm, **inputs) == "r01_passes"
    reached = ["r01_passes"]
    # each step adds the condition of the earlier word and keeps every later one: the earlier word wins
    for change, word in ((r01_fails, "r01_fails"), (no_gain, "no_gain"), (hidden, "hidden_in_older_group"),
                         (lost, "lost_case"), (removed, "match_removed"), (wider, "wider"),
                         (beyond, "member_beyond_span"), (row_lost, "row_lost"), (no_anchor, "no_anchor"),
                         (not_comparable, "not_comparable"), (not_run, "not_run")):
        change(inputs)
        assert rg.verdict_of(arm, **inputs) == word
        alone = _verdict_base()
        change(alone)
        assert rg.verdict_of(arm, **alone) == word
        assert rg.verdict_of("day", **alone) == ("r01_passes" if word not in ("no_anchor", "not_comparable",
                                                                              "not_run") else word)
        reached.append(word)
    assert reached[::-1] == list(rg.VERDICTS)

    # the other conditions of each word
    for change, word in (
        (lambda d: d["r01"].__setitem__("in_set", False), "not_comparable"),
        (lambda d: d["r01"].__setitem__("stored_end_matches", None), "not_comparable"),
        (lambda d: d.__setitem__("day_ok", False), "not_comparable"),
        (lambda d: d["groups"]["real"]["rg1"].__setitem__("off_channel_changed", 1), "row_lost"),
        (lambda d: d["groups"]["generated"]["rg1"].__setitem__("lost", 1), "row_lost"),
        (lambda d: d["groups"]["real"]["arms"][arm].__setitem__("off_channel_changed", 1), "row_lost"),
        (lambda d: d["groups"]["real"]["rg1"].__setitem__("beyond", 1), "member_beyond_span"),
        (lambda d: d["compare"][arm]["vs_rg1"].__setitem__("lost", ["R03"]), "lost_case"),
        (lambda d: d["hidden"][arm].__setitem__("added_case_matches", 1), "hidden_in_older_group"),
        (lambda d: d["hidden"][arm].__setitem__("rg1_true", 5), "r01_passes"),
        (lambda d: d["hidden"][arm].__setitem__("rg1_case_matches", 5), "r01_passes"),
        (lambda d: d["r01"]["passes"].__setitem__(arm, None), "r01_fails"),
    ):
        d = _verdict_base()
        change(d)
        assert rg.verdict_of(arm, **d) == word

    # through the report
    real, probe = _scenario()
    path = _write_cases(tmp_path, [_target()])
    for kind in (run.REAL, run.GENERATED):
        raw = _raw(real, **probe)
        raw[kind] = None
        report = rg.build_report(path, raw)
        assert (report["verdict"], report["verdict_day"]) == ("not_run", "not_run")
        assert report["scores"] == {v: None for v in rg.VIEWS}
        assert report["groups"][kind] is None
        assert report["r04_tolerance"]["in_set"] is False
        raw = _raw(real, **probe)
        del raw[kind]["probe"]
        assert rg.build_report(path, raw)["verdict"] == "not_run"
    report = rg.build_report(path, _raw(real, **probe, complete=False))
    assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "not_comparable")
    for day in (0, -1, None, True, math.inf):
        report = rg.build_report(path, _raw(real, **probe, day=day))
        assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "not_comparable"), day
        assert report["windows"]["day_minutes"] is None
    report = rg.build_report(path, _raw([_stay(start=A + _h(48)), *_members()[1:]], stays=[]))
    assert report["r01"]["anchors_matched"] == 1
    other = _write_cases(tmp_path / "far", [_target()])
    far_stay = _stay(start=G0, end=G0 + _h(5))
    report = rg.build_report(other, _raw([far_stay], stays=[_record(far_stay)]))
    assert report["r01"]["anchors_matched"] == 0 and report["r01"]["gap_known"] is True
    assert (report["verdict"], report["verdict_day"]) == ("no_anchor", "no_anchor")


def test_a_stored_end_that_is_not_the_expected_end_reads_not_comparable(tmp_path) -> None:
    real, probe = _scenario()
    for name, end in (("later", E + _h(0.25)), ("earlier", E - _h(0.25))):
        report = rg.build_report(_write_cases(tmp_path / name, [_target(end=end)]), _raw(real, **probe))
        assert report["r01"]["in_set"] is True and report["r01"]["stored_end_matches"] is False
        assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "not_comparable")
    same = _write_cases(tmp_path / "same", [_target(end=rg.END_EXPECTED)])
    report = rg.build_report(same, _raw(real, **probe))
    assert report["r01"]["stored_end_matches"] is True
    assert (report["verdict"], report["verdict_day"]) == ("r01_passes", "r01_passes")
    absent = _write_cases(tmp_path / "absent", [
        _case("R02", "real", "normal", channels=["rh_a"], episodes="1+", start=S, end=E)])
    report = rg.build_report(absent, _raw(real, **probe))
    assert report["r01"]["in_set"] is False and report["r01"]["stored_end_matches"] is None
    assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "not_comparable")


def test_a_target_stay_without_a_stored_gap_reads_not_comparable_in_the_own_gap_arm_only(tmp_path) -> None:
    path = _write_cases(tmp_path, [_target()])
    for gap in (None, False, 0, math.nan):
        real, probe = _scenario(gap=gap)
        report = rg.build_report(path, _raw(real, **probe))
        assert report["r01"]["gap_known"] is False, gap
        assert report["windows"]["anchors"]["real"][0]["gap_minutes"] is None
        assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "r01_passes"), gap
    real, _ = _scenario()
    report = rg.build_report(path, _raw(real, stays=[]))
    assert report["r01"]["gap_known"] is False
    assert report["windows"]["anchors"]["real"][0]["gap_source"] is None
    assert (report["verdict"], report["verdict_day"]) == ("not_comparable", "r01_passes")


# ---------------------------------------------------------------------------
# the R04 check
# ---------------------------------------------------------------------------


def _step_case(tol_start: float, count_types: list[str] | None = None) -> dict[str, Any]:
    return _case("R09", "real", "statistical", channels=["rh_a", "rh_b"], episodes="1", start=E + _h(0.25),
                 end=E + _h(0.75), tol_start=tol_start, tol_end=1, count_types=count_types)


def test_start_offsets_on_hand_built_cases() -> None:
    types = {"types": {"hiss": {"name": "hiss", "target": "noise"}, "odd": {"name": "odd", "target": None}},
             "sources": {"zz_hiss": "hiss", "aa_odd": "odd"}}
    five = dt.timedelta(minutes=5)
    assert rg.start_offsets(_step_case(0.1), types, step=five) == {"to_label_end": [-1, 0, 1],
                                                                  "one_sample": [-1, 0, 1]}
    assert rg.start_offsets(_step_case(0.1, ["hiss"]), types, step=five) == {"to_label_end": [-1, 0, 1],
                                                                            "one_sample": [-1, 0, 1]}
    assert rg.start_offsets(_step_case(0), types, step=five) == {"to_label_end": [0], "one_sample": [0]}
    three = dt.timedelta(minutes=3)                                      # 0.1 h is two steps of three minutes
    assert rg.start_offsets(_step_case(0.1), types, step=three) == {"to_label_end": [-2, -1, 0, 1, 2],
                                                                   "one_sample": [-2, -1, 0, 1, 2]}
    # no counted source: nothing can be built, nothing passes
    assert rg.start_offsets(_step_case(0.1, ["drift"]), types, step=five) == {"to_label_end": [],
                                                                             "one_sample": []}
    # an episode whose end is before its start is not built: a short period, a long step
    short = _case("R09", "real", "statistical", channels=["rh_a"], episodes="1", start=E, end=E + _h(0.05),
                  tol_start=2, tol_end=2)
    hour = dt.timedelta(hours=1)
    offsets = rg.start_offsets(short, types, step=hour)
    # to_label_end: from k = 1 on the start is after the period end (3 min long), so no episode is built;
    # one_sample at k = -2 ends 2 h 3 min before the period end, beyond the 2 h end tolerance
    assert offsets["to_label_end"] == [-2, -1, 0] and offsets["one_sample"] == [-1, 0, 1, 2]
    report = rg.r04_tolerance([{**_step_case(0.1), "id": rg.STEP_CASE_ID}], types, five)
    assert report == {"case": "R04", "in_set": True, "sample_seconds": 300, "tolerance_start_seconds": 360,
                      "forms": {f: {"passes_at_step": True, "passes_one_sample_late": True,
                                    "earliest_offset": -1, "latest_offset": 1} for f in rg.FORMS}}
    assert rg.r04_tolerance([_step_case(0.1)], types, five)["forms"]["one_sample"]["earliest_offset"] is None


def test_a_step_episode_at_the_step_sample_or_one_sample_late_passes_the_committed_step_case() -> None:
    from tests.research.injection import faults

    doc = schema.load_cases()
    case = next(c for c in doc["cases"] if c["id"] == rg.STEP_CASE_ID)
    offsets = rg.start_offsets(case, _types(), step=dt.timedelta(minutes=faults.SAMPLE_MINUTES))
    for form in rg.FORMS:
        assert 0 in offsets[form], (form, offsets)
        assert 1 in offsets[form], (form, offsets)


# ---------------------------------------------------------------------------
# the probe callable
# ---------------------------------------------------------------------------


def test_the_probe_adds_the_stay_rows_and_calls_noise_probe_only_with_labels(monkeypatch) -> None:
    import asyncio

    onset = A.astimezone(dt.timezone(_h(3)))
    rows = [SimpleNamespace(channels=["rh_a"], channel=None, onset_ts=onset,
                            evidence={rg.GAP_KEY: GAP_H, "cap_source": "exact_gate"}),
            SimpleNamespace(channels=None, channel="rh_b", onset_ts=A, evidence=None),
            SimpleNamespace(channels=[], channel="rh_c", onset_ts=A, evidence={"cap_source": 3})]

    class _Db:
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def execute(self, query: Any) -> Any:
            self.queries.append(str(query))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(rows)))

    calls: list[tuple[bool, bool]] = []

    def fake_noise(*, rule: bool, labels: bool):
        calls.append((rule, labels))

        async def probe(db, meta):
            return {"labelled": [{"label": "true"}], "labels_complete": True, "channels": None}
        return probe

    monkeypatch.setattr(rg.noise_probe, "make_probe", fake_noise)
    db = _Db()
    out = asyncio.run(rg.make_probe(labels=True)(db, {}))
    assert calls == [(False, True)]
    assert out["labelled"] == [{"label": "true"}] and out["labels_complete"] is True
    assert out["stays"] == [
        {"channels": ["rh_a"], "start": A.isoformat(), rg.GAP_KEY: GAP_H, "cap_source": "exact_gate"},
        {"channels": ["rh_b"], "start": A.isoformat(), rg.GAP_KEY: None, "cap_source": None},
        {"channels": ["rh_c"], "start": A.isoformat(), rg.GAP_KEY: None, "cap_source": None},
    ]
    assert "detector_id" in db.queries[0]
    out = asyncio.run(rg.make_probe(labels=False)(_Db(), {}))
    assert calls == [(False, True)]                                   # noise_probe is not called
    assert out["labelled"] is None and out["labels_complete"] is None and len(out["stays"]) == 3


# ---------------------------------------------------------------------------
# the report and the command
# ---------------------------------------------------------------------------


def _full() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    real, probe = _scenario()
    tolerant = _members()[1]
    cases = [
        _target(),
        _case("R04", "real", "statistical", channels=["rh_a", "rh_b"], episodes="1", start=E + _h(0.25),
              end=E + _h(0.75), tol_start=0.1, tol_end=1),
        _case("R02", "real", "normal", channels=["rh_c"], episodes="0", start=G0, end=G0 + _h(4)),
        _generated_case("G01", G0 + _h(2), G0 + _h(3)),
    ]
    gen_stay = _stay(start=G0, end=G0 + _h(10), channel="rh_b")
    raw = _raw(real, [gen_stay, _ep("rh_b", G0 + _h(2), G0 + _h(3), "noise", table=ANOMALY)],
               **probe, gen_stays=[_record(gen_stay, 2.5)], generated_ids=("G01",),
               labelled=[_label(tolerant, "true")])
    return cases, raw


def test_report_is_counts_only(tmp_path) -> None:
    cases, raw = _full()
    report = rg.build_report(_write_cases(tmp_path, cases), raw)
    rg.check_counts_only(report)
    text = json.dumps(report)
    assert rg.END_EXPECTED not in text and str(E.year) + "-" not in text
    assert report["cases"] and report["r01"]["views"]["rg1"] is not None
    assert report["windows"]["anchors"]["generated"][0]["gap_minutes"] == 150
    assert report["r04_tolerance"]["in_set"] is True
    assert set(report) == {"rule", "set_version", "cases_sha256", "commit", "verdict", "verdict_day", "target",
                           "views", "arms", "windows", "scores", "compare", "groups", "r01", "cases", "hidden",
                           "labels", "r04_tolerance"}
    for put_in in (
        lambda r: r["r01"].__setitem__("end", rg.END_EXPECTED),
        lambda r: r["cases"][0].__setitem__("start", raw["real"]["episodes"][1]["start"]),
        lambda r: r["windows"]["anchors"]["real"][0].__setitem__("gap_minutes", GAP_H),
        lambda r: r["windows"]["anchors"]["real"][0].__setitem__("gap", raw["real"]["probe"]["stays"][0]
                                                                  [rg.GAP_KEY]),
    ):
        bad = copy.deepcopy(report)
        put_in(bad)
        with pytest.raises(ValueError):
            rg.check_counts_only(bad)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_upload(*args, **kwargs):
        raise AssertionError("no upload may start")

    monkeypatch.setattr(rg, "measure", no_upload)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert rg.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert rg.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert rg.main(["--out-dir", str(REPO_ROOT / "rg2_out")]) == 3                # inside the repository
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (REPO_ROOT / "rg2_out").exists()
    monkeypatch.setenv(run.FORCE_OFF_ENV, "all")
    assert rg.main(["--out-dir", str(out)]) == 3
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

    monkeypatch.setattr(rg, "measure", fake_measure)
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert rg.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    assert calls == [(str(tenant), str(cases_path))]
    assert cases_path.read_bytes() == stored
    text = (out / rg.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n") and text.startswith("{\n \"rule\": \"RG2\"")
    written = json.loads(text)
    rg.check_counts_only(written)
    assert written["verdict"] in rg.VERDICTS and written["verdict_day"] in rg.VERDICTS
    raw_path = out / rg.WORK_DIR_NAME / "raw.json"
    assert raw_path.is_file()
    year = str(E.year) + "-"
    assert year in raw_path.read_text(encoding="utf-8") and year not in text
    assert json.loads(raw_path.read_text(encoding="utf-8"))["day_window_hours"] == DAY_H
    assert sorted(p.name for p in out.iterdir()) == sorted([rg.REPORT_FILE, rg.WORK_DIR_NAME])
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].startswith(f"limit group rg2 probe: verdict={written['verdict']} "
                                 f"verdict_day={written['verdict_day']} rule=RG2 target=R01 ")
    for word in ("today=", "rg1=", "rg2_own_gap=", "rg2_day=", "rg1_gained=", "own_gap_vs_today_lost=",
                 "day_vs_rg1_gained=", "r01_passes_own_gap=", "r01_passes_day="):
        assert word in printed[0], word
    taken = sum(len(written["groups"][k]["arms"][a]["rows"]) for k in rg.KINDS for a in rg.ARMS)
    assert taken > 0
    assert sum(line.startswith("windows ") for line in printed) == 1
    assert sum(line.startswith("groups ") for line in printed) == 4
    assert sum(line.startswith("taken ") for line in printed) == taken
    assert sum(line.startswith("r01 ") for line in printed) == 4
    assert sum(line.startswith("hidden ") for line in printed) == 2
    assert sum(line.startswith("labels ") for line in printed) == 1
    assert sum(line.startswith("case ") for line in printed) == len(cases)
    r04 = [line for line in printed if line.startswith("r04 tolerance:")]
    assert len(r04) == 1 and "passes_at_step" in r04[0] and "earliest_offset" in r04[0]
    assert not any(year in line for line in printed)
