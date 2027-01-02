"""Tests for measure 1 of rule RG2 with the day window: the rows of an injected fault, its word, the counts per
split, the selection, the verdict and the counts-only report (ADR-101 section 11.23.4, D151; T-RGP-3).

No tenant data. Episodes, events, types, splits and the day window are hand-built with made-up channel keys
(``ch_a``, ``ch_b``) and made-up family sources (``jitter_src``, ``hold_src``); ``pinned_at_limit`` and
``stuck_fault`` are the anchor and member names fixed by rule RG1 itself (``limit_group_probe``). Every timestamp
comes from a closed formula on :data:`T0` and ``datetime.timedelta``; no random generator. The minutes after a
fault's end come from ``faults.HIT_WINDOW_AFTER_END`` (the value ``metrics.hit_window`` adds). No test reads a
tenant file, ``tests/research/results/`` or a brief, and none asserts a count or a verdict for the real site.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from tests.research.control_set import limit_group_faults as f
from tests.research.control_set import limit_group_rg2_probe as rg
from tests.research.control_set import run, schema
from tests.research.injection import faults

REPO_ROOT = Path(__file__).resolve().parents[3]
SITE, ANOMALY = "site_detector_episodes", "anomaly_episodes"
STAY_SRC, MEMBER_SRC = "pinned_at_limit", "stuck_fault"     # fixed by rule RG1 (limit_group_probe)
JITTER, HOLD, OTHER = "jitter_src", "hold_src", "spike_src"  # made up
CH, CH_B = "ch_a", "ch_b"                                    # made up

TYPES: dict[str, Any] = {
    "sources": {STAY_SRC: "held", MEMBER_SRC: "held_long", JITTER: "jitter", HOLD: "held_long", OTHER: "spiky"},
    "types": {"held": {"name": "held", "target": "stuck_at_physical_limit"},
              "held_long": {"name": "held_long", "target": "stuck"},
              "jitter": {"name": "jitter", "target": "noise"},
              "spiky": {"name": "spiky", "target": "spike"}},
}
SPLITS: dict[str, tuple[int, ...]] = {"calibration": (1, 2), "test": (3, 4)}   # the tests' own weeks
DAY_H = 24                                                                      # the tests' own day window
DAY = dt.timedelta(hours=DAY_H)
AFTER = faults.HIT_WINDOW_AFTER_END.to_pytimedelta()
T0 = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)


def _h(hours: float) -> dt.timedelta:
    return dt.timedelta(hours=hours)


def _week(w: int) -> dt.datetime:
    return T0 + dt.timedelta(days=7 * w)


def _ep(channels: list[str] | str, start: dt.datetime | str, end: dt.datetime | str, sources: list[str] | str, *,
        table: str = SITE) -> dict[str, Any]:
    chans = [channels] if isinstance(channels, str) else list(channels)
    srcs = [sources] if isinstance(sources, str) else list(sources)
    return {"channels": chans, "start": start, "end": end, "sources": srcs, "table": table,
            "mode": "alert" if table == SITE else None, "ongoing": False}


def _stay(start: dt.datetime, end: dt.datetime, channel: str = CH) -> dict[str, Any]:
    return _ep(channel, start, end, STAY_SRC)


def _event(onset: dt.datetime, hours: float, *, week: int = 1, channel: str = CH, family: str = "fam_x",
           variant: str = "v1") -> faults.FaultEvent:
    return faults.FaultEvent(family, variant, week, pd.Timestamp(onset), pd.Timestamp(onset + _h(hours)), (channel,))


def _counts(events: list, episodes: list, clean: list | None = None, samples: list | None = None) -> dict:
    return f.variant_counts(events, samples if samples is not None else [12] * len(events), episodes,
                            f.clean_set(clean or []), TYPES, DAY, SPLITS)


def _word(event: faults.FaultEvent, episodes: list, clean: list | None = None) -> str:
    c = _counts([event], episodes, clean)
    words = [w for w in f.WORDS if c["splits"][f.SPLIT_ALL][w]]
    assert len(words) == 1 and c["splits"][f.SPLIT_ALL]["events"] == 1
    return words[0]


def _raw(clean: list | None, variants: dict[tuple[str, str], dict[str, Any]], *, selection: str = "anchor_channels",
         errors: dict | None = None, day_h: Any = DAY_H) -> dict[str, Any]:
    raw: dict[str, Any] = {"tenant_sha256": "ab" * 32, "day_window_hours": day_h, "selection": selection,
                           f.CLEAN_KEY: None if clean is None else {"episodes": clean, "meta": {}},
                           "variants": {}, "errors": dict(errors or {})}
    for (family, variant), v in variants.items():
        raw["variants"].setdefault(family, {})[variant] = v
    return raw


def _ran(channel: str, events: list, episodes: list, samples: list | None = None) -> dict[str, Any]:
    return {"channel": channel, "reason": None, "events": events,
            "samples": samples if samples is not None else [12] * len(events),
            "upload": {"episodes": episodes, "meta": {}}}


# --- scenarios shared by several tests --------------------------------------------------------------------------

def _lost_scenario(w: int = 1, slot_hour: float = 0.0):
    """A fault whose only row is a lead row of a stay that starts after the hit window ends, within the day."""
    o = _week(w) + _h(slot_hour)
    event = _event(o, 4, week=w)                           # hit window [o, o + 4 h + AFTER]
    row = _ep(CH, o + _h(1), o + _h(3), JITTER)
    stay = _stay(o + _h(10), o + _h(40))                   # 7 h after the row's end, after the window's end
    return event, [row], [stay]                            # variant-only rows, rows in both uploads


def _hidden_scenario(w: int = 1, slot_hour: float = 0.0):
    """A fault inside a stay that began more than a day before it."""
    s0 = _week(w) + _h(slot_hour)
    event = _event(s0 + dt.timedelta(days=2), 4, week=w)
    row = _ep(CH, s0 + dt.timedelta(days=2) + _h(1), s0 + dt.timedelta(days=2) + _h(3), JITTER)
    stay = _stay(s0, s0 + dt.timedelta(days=5))
    return event, [row], [stay]


def _kept_scenario(w: int = 1, slot_hour: float = 0.0):
    o = _week(w) + _h(slot_hour)
    event = _event(o, 4, week=w)
    return event, [_ep(CH, o + _h(1), o + _h(3), JITTER)], []


# --- the word of a fault ----------------------------------------------------------------------------------------

def test_a_fault_with_a_row_of_its_own_is_kept() -> None:
    o = _week(1)
    event = _event(o, 4)
    own = _ep(CH, o + _h(1), o + _h(3), JITTER)
    far_stay = _stay(o + _h(4) + DAY + _h(2), o + dt.timedelta(days=4))     # more than a day after: no lead
    other_stay = _stay(o, o + _h(8), channel=CH_B)                          # another channel
    episodes = [other_stay, own, far_stay]
    grouped = f.group(episodes, TYPES, DAY)
    assert len(grouped["groups"]) == 2 and grouped["taken"] == 0
    assert f.fault_rows(event, episodes, f.clean_set([])) == [own]
    assert _word(event, episodes) == f.KEPT
    c = _counts([event], episodes)
    assert c["splits"]["all"]["kept"] == 1 and c["splits"]["all"]["found_after"] == 1
    assert c["absorbed_by_source"] == {} and c["lost_events"] == [] and c["hidden_events"] == []


def test_a_fault_whose_row_is_the_stay_itself_is_kept() -> None:
    o = _week(1)
    event = _event(o, 72)
    stay = _stay(o + _h(1), o + _h(72))                        # made by the injection: not in the clean upload
    piece_taken = _ep(CH, o, o + _h(2), JITTER)                # taken inside
    piece_member = _ep(CH, o + _h(3), o + _h(5), MEMBER_SRC)   # an RG1 member
    episodes = [piece_taken, stay, piece_member]
    grouped = f.group(episodes, TYPES, DAY)
    absorbed = f.absorbed_by(grouped)
    assert id(piece_taken) in absorbed and id(piece_member) in absorbed and id(stay) not in absorbed
    rows = f.fault_rows(event, episodes, f.clean_set([]))
    assert rows == episodes
    assert _word(event, episodes) == f.KEPT
    c = _counts([event], episodes)
    assert c["anchors"] == 1 and c["anchors_not_in_clean"] == 1 and c["taken"] == 1
    assert c["absorbed_by_source"] == {JITTER: 1, MEMBER_SRC: 1}
    # the same stay in the clean upload too: its pieces alone are the fault's rows, and they are absorbed recently
    assert _word(event, episodes, clean=[_stay(o + _h(1), o + _h(72))]) == f.ABSORBED_RECENT


def test_a_fault_whose_only_row_is_a_lead_row_of_a_later_stay_is_lost() -> None:
    event, own, both = _lost_scenario()
    episodes = [*own, *both]
    lo, hi = f.hit_span(event)
    assert rg._utc(both[0]["start"]) > hi                                   # the stay starts after the window
    assert rg._utc(both[0]["start"]) - rg._utc(own[0]["end"]) <= DAY        # within the day
    grouped = f.group(episodes, TYPES, DAY)
    assert grouped["taken_by_position"] == {"inside": 0, "lead": 1}
    assert _word(event, episodes, clean=both) == f.LOST
    c = _counts([event], episodes, clean=both)
    assert c["splits"]["all"]["lost"] == 1 and c["splits"]["all"]["found_before"] == 1
    assert c["splits"]["all"]["found_after"] == 0 and c["anchors_not_in_clean"] == 0
    assert c["lost_events"] == [{"week": 1, "slot": 1}]


def test_a_fault_taken_inside_a_stay_that_began_more_than_a_day_earlier_is_hidden_in_an_older_group() -> None:
    event, own, both = _hidden_scenario()
    episodes = [*both, *own]
    assert _word(event, episodes, clean=both) == f.HIDDEN_IN_OLDER_GROUP
    c = _counts([event], episodes, clean=both)
    assert c["hidden_events"] == [{"week": 1, "slot": 1}] and c["splits"]["all"]["found_after"] == 1
    # the same fault exactly a day after the stay's start is absorbed_recent
    s0 = rg._utc(both[0]["start"])
    at_day = _event(s0 + DAY, 4)
    row = _ep(CH, s0 + DAY, s0 + DAY + _h(2), JITTER)
    assert _word(at_day, [*both, row], clean=both) == f.ABSORBED_RECENT


def test_a_fault_with_one_recent_and_one_older_absorbed_row_is_absorbed_recent() -> None:
    s0 = _week(1)
    stay = _stay(s0, s0 + dt.timedelta(days=10))
    event = _event(s0 + DAY - _h(2), 4)
    recent = _ep(CH, s0 + DAY - _h(1), s0 + DAY, JITTER)              # starts within the day
    older = _ep(CH, s0 + DAY + _h(1), s0 + DAY + _h(2), HOLD)         # starts more than a day after the stay
    assert not rg.is_hidden(recent, stay, DAY) and rg.is_hidden(older, stay, DAY)
    episodes = [stay, recent, older]
    assert f.fault_rows(event, episodes, f.clean_set([stay])) == [recent, older]
    assert _word(event, episodes, clean=[stay]) == f.ABSORBED_RECENT
    assert _counts([event], episodes, clean=[stay])["absorbed_by_source"] == {HOLD: 1, JITTER: 1}


# --- the rows of a fault ----------------------------------------------------------------------------------------

def test_a_row_equal_to_a_row_of_the_clean_upload_is_not_a_row_of_the_fault() -> None:
    o = _week(1)
    event = _event(o, 4)
    row = _ep(CH, o + _h(1), o + _h(3), JITTER)
    plus_two = dt.timezone(_h(2))
    same = _ep(CH, (o + _h(1)).astimezone(plus_two).isoformat(), (o + _h(3)).astimezone(plus_two).isoformat(),
               OTHER)                                                  # same four fields, as text in another offset
    assert f.identity(same) == f.identity(row)
    assert f.fault_rows(event, [row], f.clean_set([])) == [row]
    assert _word(event, [row]) == f.KEPT
    assert f.fault_rows(event, [row], f.clean_set([same])) == []
    assert _word(event, [row], clean=[same]) == f.NOT_FOUND_BEFORE
    c = _counts([event], [row], clean=[same])
    assert c["splits"]["all"]["events"] == 1 and c["splits"]["all"]["found_before"] == 0
    other_table = _ep(CH, o + _h(1), o + _h(3), JITTER, table=ANOMALY)   # one field differs: a row of the fault
    assert f.fault_rows(event, [other_table], f.clean_set([same])) == [other_table]


def test_a_row_on_another_channel_or_outside_the_hit_window_is_not_a_row_of_the_fault() -> None:
    o = _week(1)
    end = o + _h(4)
    event = _event(o, 4)
    lo, hi = f.hit_span(event)
    assert lo == o and hi == end + AFTER and AFTER > dt.timedelta(0)
    five = dt.timedelta(minutes=5)
    other_channel = _ep(CH_B, o + _h(1), o + _h(2), JITTER)
    before = _ep(CH, o - _h(2), o - five, JITTER)
    after = _ep(CH, hi + five, hi + _h(1), JITTER)
    touches_start = _ep(CH, o - _h(1), o, JITTER)
    in_after_minutes = _ep(CH, end + AFTER / 2, end + AFTER / 2, JITTER)
    touches_end = _ep(CH, hi, hi + _h(1), JITTER)
    two_channels = _ep([CH_B, CH], o + _h(1), o + _h(2), JITTER)
    episodes = [other_channel, before, after, touches_start, in_after_minutes, touches_end, two_channels]
    assert f.fault_rows(event, episodes, f.clean_set([])) == [touches_start, in_after_minutes, touches_end,
                                                              two_channels]
    assert f.fault_rows(event, [other_channel, before, after], f.clean_set([])) == []
    assert _word(event, [other_channel, before, after]) == f.NOT_FOUND_BEFORE


# --- counts per split and the named events ----------------------------------------------------------------------

def test_found_after_is_found_before_minus_lost_in_every_split() -> None:
    e1, own1, both1 = _lost_scenario(w=1)              # calibration: lost
    e2, own2, both2 = _kept_scenario(w=2)              # calibration: kept
    e3, own3, both3 = _lost_scenario(w=3)              # test: lost
    e4, own4, both4 = _hidden_scenario(w=4)            # test: hidden
    e5 = _event(_week(4) + dt.timedelta(days=4), 4, week=4)    # test: no row
    e6, own6, both6 = _lost_scenario(w=6)              # in no split: lost
    e7 = _event(_week(7), 4, week=7)                   # outside the frame (no samples)
    events = [e1, e2, e3, e4, e5, e6, e7]
    clean = [*both1, *both2, *both3, *both4, *both6]
    episodes = [*clean, *own1, *own2, *own3, *own4, *own6]
    c = _counts(events, episodes, clean=clean, samples=[12, 12, 12, 12, 12, 12, 0])
    assert c["events_scheduled"] == 7 and c["events_outside_frame"] == 1
    s = c["splits"]
    assert set(s) == {"calibration", "test", "all"}
    assert (s["calibration"]["events"], s["calibration"]["lost"], s["calibration"]["kept"]) == (2, 1, 1)
    assert (s["test"]["events"], s["test"]["lost"], s["test"]["hidden_in_older_group"],
            s["test"]["not_found_before"]) == (3, 1, 1, 1)
    assert (s["all"]["events"], s["all"]["lost"], s["all"]["not_found_before"]) == (6, 3, 1)
    for name, split in s.items():
        assert split["found_before"] == split["events"] - split["not_found_before"], name
        assert split["found_after"] == split["found_before"] - split["lost"], name
        assert split["events"] == sum(split[w] for w in f.WORDS), name
    assert (s["all"]["found_before"], s["all"]["found_after"]) == (5, 2)


def test_lost_and_hidden_events_are_named_by_week_and_slot() -> None:
    k1, ownk, bothk = _kept_scenario(w=1, slot_hour=0)              # week 1 slot 1: kept
    l1, ownl, bothl = _lost_scenario(w=1, slot_hour=72)             # week 1 slot 2: lost
    h3, ownh, bothh = _hidden_scenario(w=3, slot_hour=0)            # week 3 slot 1: hidden
    l3, ownl3, bothl3 = _lost_scenario(w=3, slot_hour=130)          # week 3 slot 2: lost, after the stay
    events = [k1, l1, h3, l3]
    assert f.slots_of(events) == [1, 2, 1, 2]
    clean = [*bothk, *bothl, *bothh, *bothl3]
    c = _counts(events, [*clean, *ownk, *ownl, *ownh, *ownl3], clean=clean)
    assert c["lost_events"] == [{"week": 1, "slot": 2}, {"week": 3, "slot": 2}]
    assert c["hidden_events"] == [{"week": 3, "slot": 1}]
    for e in [*c["lost_events"], *c["hidden_events"]]:
        assert set(e) == {"week", "slot"} and all(type(v) is int for v in e.values())


# --- selection, verdict, grouping ---------------------------------------------------------------------------------

def _patch_measure(monkeypatch, tmp_path, clean_eps: list, uploads: dict, *, fail: set | None = None):
    """Replace the uploads and the corpus of :func:`f.measure` by hand-built values; return the call log."""
    from tests.research.control_set import episodes as episodes_mod
    from tests.research.injection import corpus

    specs = {"fam_a": {"v1": SimpleNamespace(channel=CH), "v2": SimpleNamespace(channel=CH)},
             "fam_b": {"v1": SimpleNamespace(channel=CH_B)}}
    events_of = {("fam_a", "v1"): [_event(_week(1), 4, family="fam_a")],
                 ("fam_a", "v2"): [_event(_week(1), 4, family="fam_a", variant="v2")],
                 ("fam_b", "v1"): [_event(_week(1), 4, channel=CH_B, family="fam_b")]}
    clean_frame = object()
    calls: list[Any] = []

    def schedule(family, variant):
        return list(events_of[(family, variant)])

    def inject(frame, events, *, seed):
        assert frame is clean_frame and seed == f.SEED == 0
        key = (events[0].family, events[0].variant)
        return ("injected", key), SimpleNamespace(events=tuple(SimpleNamespace(samples=12) for _ in events))

    def upload(frame, **kwargs):
        key = "clean" if frame is clean_frame else frame[1]
        calls.append(key)
        if key in (fail or set()):
            raise RuntimeError("scratch upload 123 failed")
        return {"episodes": clean_eps if key == "clean" else uploads[key], "meta": {}}

    monkeypatch.setattr(faults, "FAMILIES", specs)
    monkeypatch.setattr(faults, "fault_spec", lambda fam, var: specs[fam][var])
    monkeypatch.setattr(faults, "schedule_events", schedule)
    monkeypatch.setattr(faults, "inject", inject)
    monkeypatch.setattr(corpus, "read_raw_csv", lambda path: clean_frame)
    monkeypatch.setattr(episodes_mod, "run_upload_frame", upload)
    monkeypatch.setattr(schema, "load_types", lambda *a, **k: copy.deepcopy(TYPES))
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("made up\n", encoding="utf-8")
    return tenant, calls


def test_the_default_selection_runs_the_variants_on_a_channel_with_a_stay_and_lists_the_others(monkeypatch,
                                                                                           tmp_path) -> None:
    stay = _stay(_week(3), _week(4))
    kept_row = _ep(CH, _week(1) + _h(1), _week(1) + _h(2), JITTER)
    uploads = {("fam_a", "v1"): [stay, kept_row], ("fam_a", "v2"): [stay], ("fam_b", "v1"): [stay]}
    tenant, calls = _patch_measure(monkeypatch, tmp_path, [stay], uploads)
    raw = f.measure(tenant, only=None, run_all=False)
    assert calls == ["clean", ("fam_a", "v1"), ("fam_a", "v2")]
    assert raw["selection"] == "anchor_channels" and raw["errors"] == {}
    report = f.build_report(raw, TYPES, SPLITS)
    assert report["selection"] == "anchor_channels"
    assert report["clean"] == {"episodes": 1, "anchors": 1, "anchor_channels": [CH], "lost": 0,
                               "off_channel_changed": 0}
    v = report["variants"]
    assert v["fam_b"]["v1"] == {"channel": CH_B, "ran": False, "reason": "no_stay_on_channel"}
    assert v["fam_a"]["v1"]["ran"] is True and v["fam_a"]["v2"]["ran"] is True
    assert v["fam_a"]["v1"]["splits"]["all"]["kept"] == 1
    assert v["fam_a"]["v2"]["splits"]["all"]["not_found_before"] == 1
    assert report["by_family"]["fam_a"]["variants_run"] == 2 and report["by_family"]["fam_b"]["variants_not_run"] == 1
    assert report["by_channel"][CH]["all"]["found_before"] == 1 and report["by_channel"][CH_B]["variants_run"] == 0
    assert report["verdict"] == "none_lost_or_hidden"

    calls.clear()
    raw_all = f.measure(tenant, only=None, run_all=True)
    assert raw_all["selection"] == "all" and calls == ["clean", ("fam_a", "v1"), ("fam_a", "v2"), ("fam_b", "v1")]
    calls.clear()
    raw_only = f.measure(tenant, only=[("fam_b", "v1")], run_all=False)
    assert raw_only["selection"] == "only" and calls == ["clean", ("fam_b", "v1")]
    only_report = f.build_report(raw_only, TYPES, SPLITS)
    assert only_report["variants"]["fam_b"]["v1"]["ran"] is True
    assert only_report["variants"]["fam_a"]["v1"]["ran"] is False


def test_each_verdict_word_is_reached_in_order(monkeypatch, tmp_path) -> None:
    def word(raw: dict) -> str:
        return f.build_report(raw, TYPES, SPLITS)["verdict"]

    el, ownl, bothl = _lost_scenario(w=1)
    eh, ownh, bothh = _hidden_scenario(w=2)
    ek, ownk, bothk = _kept_scenario(w=3)
    lost_v = _ran(CH, [el], [*bothl, *ownl])
    hidden_v = _ran(CH, [eh], [*bothh, *ownh])
    kept_v = _ran(CH, [ek], [*bothk, *bothl, *ownk])

    # not_run: the clean upload failed, or a selected variant's upload failed
    assert word(_raw(None, {}, errors={"clean": "RuntimeError: x"})) == "not_run"
    failed = {"channel": CH, "reason": "upload_failed", "events": None, "samples": None, "upload": None}
    assert word(_raw(bothl, {("fam_x", "v1"): failed}, errors={"fam_x:v1": "RuntimeError: x"})) == "not_run"
    tenant, _ = _patch_measure(monkeypatch, tmp_path, [_stay(_week(3), _week(4))],
                               {("fam_a", "v1"): [], ("fam_a", "v2"): []}, fail={("fam_a", "v2")})
    raw = f.measure(tenant)
    assert raw["errors"] == {"fam_a:v2": "RuntimeError: scratch upload # failed"}
    assert word(raw) == "not_run"
    # not_comparable: no positive day window; or no anchor in the clean upload under the default selection
    assert word(_raw(bothl, {("fam_x", "v1"): lost_v}, day_h=0)) == "not_comparable"
    no_anchor = [_ep(CH, _week(9), _week(9) + _h(1), JITTER)]
    assert word(_raw(no_anchor, {("fam_x", "v1"): _ran(CH, [ek], [*no_anchor, *ownk])})) == "not_comparable"
    assert word(_raw(no_anchor, {("fam_x", "v1"): _ran(CH, [ek], [*no_anchor, *ownk])},
                     selection="all")) == "none_lost_or_hidden"
    # row_lost: 0 by construction in group_arm, so the count is put in by hand
    report = f.build_report(_raw(bothl, {("fam_x", "v1"): lost_v}), TYPES, SPLITS)
    assert report["verdict"] == "fault_lost"
    for where in ("clean", "variant"):
        for key in ("lost", "off_channel_changed"):
            bad = copy.deepcopy(report)
            (bad["clean"] if where == "clean" else bad["variants"]["fam_x"]["v1"])[key] = 1
            assert f.verdict_of(clean=bad["clean"], variants=bad["variants"], errors={}, day_ok=True,
                                selection="anchor_channels") == "row_lost", (where, key)
    # fault_lost, fault_hidden, none_lost_or_hidden; a lost and a hidden fault together read fault_lost
    clean = [*bothl, *bothh, *bothk]
    assert word(_raw(clean, {("fam_x", "v1"): hidden_v})) == "fault_hidden"
    assert word(_raw(clean, {("fam_x", "v1"): kept_v})) == "none_lost_or_hidden"
    assert word(_raw(clean, {("fam_x", "v1"): lost_v, ("fam_y", "v1"): hidden_v})) == "fault_lost"
    both_one = _ran(CH, [el, eh], [*bothl, *bothh, *ownl, *ownh])
    assert word(_raw(clean, {("fam_x", "v1"): both_one})) == "fault_lost"


def test_the_grouping_is_the_day_arm_of_the_rg2_probe(monkeypatch) -> None:
    seen: list[tuple[str, Any, Any]] = []
    hidden_calls: list[int] = []
    original_group, original_hidden = rg.group_arm, rg.is_hidden

    def spy(episodes, types, arm, *, stays, day, grouping=None):
        seen.append((arm, stays, day))
        return original_group(episodes, types, arm, stays=stays, day=day, grouping=grouping)

    def hidden_spy(row, anchor, day):
        hidden_calls.append(1)
        return original_hidden(row, anchor, day)

    monkeypatch.setattr(rg, "group_arm", spy)
    monkeypatch.setattr(rg, "is_hidden", hidden_spy)
    eh, ownh, bothh = _hidden_scenario(w=1)
    report = f.build_report(_raw(bothh, {("fam_x", "v1"): _ran(CH, [eh], [*bothh, *ownh])}), TYPES, SPLITS)
    assert report["variants"]["fam_x"]["v1"]["splits"]["all"]["hidden_in_older_group"] == 1
    assert len(seen) == 2                                     # the clean upload and the variant's upload
    assert all(arm == rg.ARM_DAY == "day" and stays is None and day == DAY for arm, stays, day in seen)
    assert hidden_calls
    assert f.ARM == "day" and report["arm"] == "day" and report["day_minutes"] == DAY_H * 60
    text = Path(f.__file__).read_text(encoding="utf-8")
    for name in ("def group_arm", "def is_hidden", "def position_of", "def window_of", "def family_sources",
                 "def day_window", "ARM_OWN_GAP"):
        assert name not in text, name


def test_report_is_counts_only() -> None:
    el, ownl, bothl = _lost_scenario(w=1)
    eh, ownh, bothh = _hidden_scenario(w=2)
    clean = [*bothl, *bothh]
    raw = _raw(clean, {("fam_x", "v1"): _ran(CH, [el, eh], [*clean, *ownl, *ownh])})
    report = f.build_report(raw, TYPES, SPLITS)
    f.check_counts_only(report)
    rg.check_counts_only(report)
    assert json.loads(json.dumps(report)) == report
    v = report["variants"]["fam_x"]["v1"]
    assert v["lost_events"] == [{"week": 1, "slot": 1}] and v["hidden_events"] == [{"week": 2, "slot": 1}]
    assert str(T0.year) + "-" not in json.dumps(report)
    assert list(report)[:7] == ["rule", "arm", "selection", "seed", "commit", "tenant_sha256", "day_minutes"]
    for put_in in (
        lambda r: r["variants"]["fam_x"]["v1"]["lost_events"][0].__setitem__("onset", el.onset.isoformat()),
        lambda r: r["variants"]["fam_x"]["v1"]["hidden_events"][0].__setitem__("onset", str(eh.onset)),
        lambda r: r["variants"]["fam_x"]["v1"]["splits"]["all"].__setitem__("lost", 1.0),
        lambda r: r["clean"].__setitem__("day_hours", float(DAY_H)),
    ):
        bad = copy.deepcopy(report)
        put_in(bad)
        with pytest.raises(ValueError):
            f.check_counts_only(bad)


# --- the command --------------------------------------------------------------------------------------------------

def test_without_the_tenant_file_or_with_a_bad_selection_the_command_is_blocked(monkeypatch, tmp_path,
                                                                                capsys) -> None:
    def no_upload(*args, **kwargs):
        raise AssertionError("no upload may start")

    monkeypatch.setattr(f, "measure", no_upload)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert f.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert f.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("made up\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert f.main(["--out-dir", str(REPO_ROOT / "faults_out")]) == 3              # inside the repository
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (REPO_ROOT / "faults_out").exists()
    family = sorted(faults.FAMILIES)[0]
    variant = sorted(faults.FAMILIES[family])[0]
    for bad in (["--only", "no_such_family:default"], ["--only", f"{family}:no_such_variant"],
                ["--only", family], ["--only", f"{family}:{variant}", "--all"]):
        assert f.main(["--out-dir", str(out), *bad]) == 3, bad
        assert capsys.readouterr().out.startswith("blocked:"), bad
    monkeypatch.setenv(run.FORCE_OFF_ENV, "all")
    assert f.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


def test_the_command_writes_the_report_and_keeps_the_raw_file_in_the_work_directory(monkeypatch, tmp_path,
                                                                                    capsys) -> None:
    el, ownl, bothl = _lost_scenario(w=1)
    eh, ownh, bothh = _hidden_scenario(w=2)
    clean = [*bothl, *bothh]
    raw = _raw(clean, {("fam_x", "v1"): _ran(CH, [el, eh], [*clean, *ownl, *ownh]),
                       ("fam_y", "v1"): {"channel": CH_B, "reason": "no_stay_on_channel", "events": None,
                                         "samples": None, "upload": None}})
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("made up\n", encoding="utf-8")
    calls: list[tuple[str, Any, bool]] = []

    def fake_measure(tenant_csv, *, only=None, run_all=False):
        calls.append((str(tenant_csv), only, run_all))
        out_raw = copy.deepcopy(raw)
        if only:
            out_raw["selection"] = "only"
        return out_raw

    monkeypatch.setattr(f, "measure", fake_measure)
    monkeypatch.setattr(schema, "load_types", lambda *a, **k: copy.deepcopy(TYPES))
    monkeypatch.setattr(f, "_splits", lambda: dict(SPLITS))
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert f.main(["--out-dir", str(out)]) == 0
    assert calls == [(str(tenant), None, False)]
    text = (out / f.REPORT_FILE).read_text(encoding="utf-8")
    assert text.startswith("{\n \"rule\": \"RG2\"") and text.endswith("}\n")
    written = json.loads(text)
    f.check_counts_only(written)
    assert written["verdict"] == "fault_lost"
    raw_path = out / f.WORK_DIR_NAME / "raw.json"
    assert raw_path.is_file()
    year = str(T0.year) + "-"
    assert year in raw_path.read_text(encoding="utf-8") and year not in text
    assert sorted(p.name for p in out.iterdir()) == sorted([f.REPORT_FILE, f.WORK_DIR_NAME])
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].startswith("limit group faults: verdict=fault_lost rule=RG2 arm=day "
                                 "selection=anchor_channels variants_run=1 variants_not_run=1")
    assert "merge gate" not in printed[0]
    assert sum(line.startswith("clean ") for line in printed) == 1
    variant_lines = [line for line in printed if line.startswith("variant ")]
    assert len(variant_lines) == 2
    ran_line = next(line for line in variant_lines if "fam_x:v1" in line)
    for word in ("channel=ch_a", "ran=True", "events=2", "found_before=2", "found_after=1", "lost=1",
                 "hidden_in_older_group=1", "kept=0", "absorbed_recent=0", "not_found_before=0"):
        assert word in ran_line, word
    assert sum(line.startswith("family ") for line in printed) == 2
    assert sum(line.startswith("channel ") for line in printed) == 2
    events_lines = [line for line in printed if line.startswith("events ")]
    assert events_lines == ["events fam_x:v1 lost=w1s1 hidden=w2s1"]
    assert not any(year in line for line in printed)

    family = sorted(faults.FAMILIES)[0]
    variant = sorted(faults.FAMILIES[family])[0]
    assert f.main(["--out-dir", str(out), "--only", f"{family}:{variant}"]) == 0
    assert calls[-1] == (str(tenant), [(family, variant)], False)
    first = capsys.readouterr().out.splitlines()[0]
    assert "selection=only" in first and "cannot clear the merge gate" in first
