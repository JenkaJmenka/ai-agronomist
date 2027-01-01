"""The span match of the product pair harness (ADR-101 section 11.12.10, D68 to D72; T-MG-3).

No tenant file: spans and events are built by hand or by the schedule
functions, and one synthetic run uses the frame of test_run_product_pairs.py.
"""

from __future__ import annotations

import copy
import json

import pandas as pd
import pytest

from tests.research.control_set import stuck_probe
from tests.research.injection import faults
from tests.research.injection.faults import FaultEvent, FaultSpec
from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import CLEAN_WEEKS
from tests.research.product import product_faults as pf
from tests.research.product import run_product_pairs as rpp
from tests.research.product.conftest import product_frame
from tests.research.product.test_run_product_pairs import ONLY, pair_frame

AC, PS, RD = "pair_air_canopy", "pair_psychrometric", "pair_redundant"
IDS = (PS, AC, RD)
T0 = pd.Timestamp("2026-03-10T10:00Z")
H = pd.Timedelta(hours=1)
M = pd.Timedelta(minutes=1)
# Keys of the report of run_product_pairs before T-MG-3 (run plus meta from main).
TODAY_KEYS = {
    "seed", "detector_ids", "attribution", "families", "detector", "inventory", "checks",
    "pair_fault_channels", "budget", "clean_episode_rows", "repeated_frames_identical",
    "product_path_calls", "run", "meta",
}


def event(onset: pd.Timestamp, hours: float = 12, channel: str = "measured_plant_temp", week: int = 10) -> FaultEvent:
    return FaultEvent("canopy_offset", "plus_3", week, onset, onset + pd.Timedelta(hours=hours), (channel,))


def span(onset, detected, end, did=AC, channels=("temperature", "measured_plant_temp"), ongoing=False) -> tuple:
    return (did, channels[0], tuple(channels), onset, detected, end, ongoing)


# The fault under test, and an earlier injected fault 24 h before it ends (the schedule's cycle case).
E = event(T0)
E_PREV = event(T0 - 36 * H)
EVENTS = [E_PREV, E]


def test_a_fault_inside_a_row_that_was_detected_earlier_is_span_and_not_point() -> None:
    joined = span(T0 - 36 * H - 15 * M, T0 - 35 * H, T0 + 12 * H)  # began at the earlier fault, lasts through E
    m = rpp.match_event(E, [joined], [], EVENTS, IDS)
    assert m[AC] == {"point": False, "span": True, "row": "earlier_injected", "lead": "1_to_2_days"}
    assert m[rpp.TOTAL] == m[AC]
    # A row first detected inside the window is a point (and a span) match: today's hit.
    own = span(T0 - 15 * M, T0 + 45 * M, T0 + 12 * H)
    m = rpp.match_event(E, [own], [], EVENTS, IDS)
    assert m[AC]["point"] is True and m[AC]["span"] is True and m[AC]["row"] == "in_window"
    # Both ends of the hit window [onset, end + 60 min] count for point; one minute outside does not.
    for detected, expected in ((T0, True), (T0 + 13 * H, True), (T0 - M, False), (T0 + 13 * H + M, False)):
        m = rpp.match_event(E, [span(T0 - 20 * H, detected, T0 + 20 * H)], [], EVENTS, IDS)
        assert m[AC]["point"] is expected, detected
        assert m[AC]["span"] is True


def test_a_row_equal_to_a_row_of_the_clean_run_is_not_a_span_match() -> None:
    clean = span(T0 - 5 * 24 * H, T0 - 5 * 24 * H + H, T0 + 30 * H)
    m = rpp.match_event(E, [clean], [clean], EVENTS, IDS)
    assert m[AC] == {"point": False, "span": False, "row": "none", "lead": None}
    assert m[rpp.TOTAL]["span"] is False
    # The same row with any one of its seven fields changed is not the clean row: a span match.
    for changed in (
        span(clean[3], clean[4], clean[5] + H),
        span(clean[3] + M, clean[4], clean[5]),
        span(clean[3], clean[4] + M, clean[5]),
        span(clean[3], clean[4], clean[5], ongoing=True),
        span(clean[3], clean[4], clean[5], channels=("measured_plant_temp", "temperature")),
    ):
        m = rpp.match_event(E, [changed], [clean], EVENTS, IDS)
        assert m[AC]["span"] is True and m[AC]["row"] == "earlier_other", changed


def test_the_row_word_says_where_the_covering_row_was_detected() -> None:
    cases = {
        "none": [],
        "in_window": [span(T0 - 15 * M, T0 + 45 * M, T0 + 12 * H)],
        "earlier_injected": [span(T0 - 36 * H - 15 * M, T0 - 35 * H, T0 + 12 * H)],
        "earlier_other": [span(T0 - 5 * 24 * H, T0 - 5 * 24 * H + H, T0 + 12 * H)],
        "after_window": [span(T0 + 12 * H, T0 + 14 * H, T0 + 20 * H)],
    }
    for word, spans in cases.items():
        m = rpp.match_event(E, spans, [], EVENTS, IDS)
        assert m[AC]["row"] == word, word
        assert m[AC]["span"] is (word != "none")
    assert set(cases) == set(rpp.ROW_WORDS)
    # Without the earlier event in the frame's schedule, the same row is earlier_other.
    assert rpp.match_event(E, cases["earlier_injected"], [], [E], IDS)[AC]["row"] == "earlier_other"


def test_the_row_with_the_latest_onset_gives_the_word() -> None:
    older = span(T0 - 36 * H - 15 * M, T0 - 35 * H, T0 + 12 * H)  # earlier_injected
    newer = span(T0 - 15 * M, T0 + 45 * M, T0 + 12 * H)  # in_window
    for spans in ([older, newer], [newer, older]):
        m = rpp.match_event(E, spans, [], EVENTS, IDS)
        assert m[AC]["row"] == "in_window" and m[AC]["lead"] == "under_1_h"
    # Equal onsets: the latest detected gives the word.
    a = span(T0 - 40 * H, T0 - 35 * H, T0 + 12 * H)  # detected in the earlier event's window
    b = span(T0 - 40 * H, T0 + H, T0 + 12 * H, channels=("measured_plant_temp", "temperature"))
    for spans in ([a, b], [b, a]):
        assert rpp.match_event(E, spans, [], EVENTS, IDS)[AC]["row"] == "in_window"


def test_a_row_of_another_detector_or_another_channel_does_not_match() -> None:
    other_detector = span(T0 - 15 * M, T0 + 45 * M, T0 + 12 * H, did=RD)
    other_channel = span(T0 - 15 * M, T0 + 45 * M, T0 + 12 * H, channels=("temperature", "humidity"))
    m = rpp.match_event(E, [other_detector, other_channel], [], EVENTS, IDS)
    assert m[AC] == {"point": False, "span": False, "row": "none", "lead": None}
    assert m[PS] == {"point": False, "span": False, "row": "none", "lead": None}
    assert m[RD]["point"] is True and m[RD]["span"] is True
    assert m[rpp.TOTAL]["point"] is True and m[rpp.TOTAL]["row"] == "in_window"
    # A row that does not reach the window (ends one minute before it opens) is no candidate.
    before = span(T0 - 30 * H, T0 - 29 * H, T0 - M)
    assert rpp.match_event(E, [before], [], EVENTS, IDS)[AC]["span"] is False
    touching = span(T0 - 30 * H, T0 - 29 * H, T0)
    assert rpp.match_event(E, [touching], [], EVENTS, IDS)[AC]["span"] is True


def test_the_lead_band_reads_the_rows_onset_against_the_faults_onset() -> None:
    cases = [
        (-2 * H, "not_earlier"), (pd.Timedelta(0), "not_earlier"), (M, "under_1_h"),
        (H - M, "under_1_h"), (H, "1_to_6_h"), (6 * H - M, "1_to_6_h"), (6 * H, "6_to_24_h"),
        (24 * H - M, "6_to_24_h"), (24 * H, "1_to_2_days"), (48 * H - M, "1_to_2_days"),
        (48 * H, "2_to_7_days"), (7 * 24 * H - M, "2_to_7_days"), (7 * 24 * H, "over_7_days"),
        (30 * 24 * H, "over_7_days"),
    ]
    for lead, band in cases:
        row = span(T0 - lead, T0 + 30 * M, T0 + H)
        m = rpp.match_event(E, [row], [], [E], IDS)
        assert m[AC]["lead"] == band, (lead, band)
        assert rpp.lead_band(lead) == band
    assert {b for _, b in cases} == set(rpp.LEAD_WORDS)


def test_second_event_of_a_week_exactly_one_cycle_after_the_first_ends_is_flagged(monkeypatch) -> None:
    spec = FaultSpec("canopy_offset", "plus_3", "measured_plant_temp", "add", pd.Timedelta(hours=12),
                     None, {"amount": 3.0}, "band")
    monkeypatch.setitem(pf.PRODUCT_FAMILIES, "canopy_offset", {"plus_3": spec})
    events = pf.schedule_product_events("canopy_offset", "plus_3")
    assert len(events) == 2 * len(CLEAN_WEEKS)
    flagged = 0
    for week in CLEAN_WEEKS:
        first, second = [e for e in events if e.week == week]
        assert rpp.one_cycle_after_previous(first, events) is False
        expected = first.onset.hour > second.onset.hour
        assert rpp.one_cycle_after_previous(second, events) is expected, week
        if expected:
            assert second.onset - first.end == pd.Timedelta(hours=24)  # exactly one cycle, the boundary
            flagged += 1
    assert 0 < flagged < len(CLEAN_WEEKS)
    decouple = faults.schedule_events("decouple_temp_up", "delta_3")
    assert decouple and not any(rpp.one_cycle_after_previous(e, decouple) for e in decouple)


@pytest.fixture(scope="module")
def synthetic_run(tmp_path_factory):
    """rpp.main on the frame and selection of test_run_product_pairs.py, built the same way."""
    saved = dict(pf.PRODUCT_FAMILIES)
    saved_reasons = dict(pf.PAIR_FAULT_REASONS)
    out = tmp_path_factory.mktemp("t_mg_3_span") / "report.json"
    argv = ["--out", str(out)]
    for item in ONLY:
        argv += ["--only", item]
    try:
        code = rpp.main(argv, frame=pair_frame())
    finally:
        pf.PRODUCT_FAMILIES.clear()
        pf.PRODUCT_FAMILIES.update(saved)
        pf.PAIR_FAULT_REASONS.clear()
        pf.PAIR_FAULT_REASONS.update(saved_reasons)
    return {"code": code, "report": json.loads(out.read_text())}


def test_the_span_block_of_a_synthetic_run_is_consistent_with_the_blocks(synthetic_run) -> None:
    assert synthetic_run["code"] == 0
    r = synthetic_run["report"]
    sm = r["span_match"]
    assert sm["consistent"] is True
    assert sm["cycle_hours"] == 24
    digest = sm["product_sha256"][rpp.PAIR_CHECKS_PATH]
    assert len(digest) == 64 and int(digest, 16) >= 0
    assert set(sm["variants"]) == set(r["families"])
    checked = 0
    for family, variants in sm["variants"].items():
        assert set(variants) == set(r["families"][family]["variants"])
        for variant, block in variants.items():
            by_detector = r["families"][family]["variants"][variant]["by_detector"]
            for split in rpp.SPAN_SPLITS:
                assert [e["split"] for e in block["events"]].count(split) == by_detector[rpp.TOTAL][split]["events"]
                for did in (*IDS, rpp.TOTAL):
                    s, b = block["summary"][split][did], by_detector[did][split]
                    assert s["events"] == b["events"] and s["point"] == b["hits"], (family, variant, split, did)
                    assert s["events"] > 0
                    checked += 1
    assert checked == 3 * 2 * 4
    test_events = [e for e in sm["variants"]["canopy_offset"]["plus_3"]["events"] if e["split"] == "test"]
    assert len(test_events) == 2
    assert all(e["by_detector"][AC]["point"] and e["by_detector"][AC]["span"] for e in test_events)
    assert r["product_path_calls"] == 6
    # The flag is reported as `consistent` false, not repaired, when a count does not match its block.
    broken = copy.deepcopy(sm["variants"])
    broken["level_shift"]["default"]["summary"]["test"][AC]["point"] += 1
    assert rpp.span_consistent(broken, r["families"], IDS) is False
    assert rpp.span_consistent(sm["variants"], r["families"], IDS) is True


def _hand_report() -> dict:
    split = {"events": 2, "hits": 1, "clean_coincidence": 0, "recall": 0.5, "clean_coincidence_rate": 0.0,
             "recall_wilson95": [0.1, 0.9], "clean_coincidence_wilson95": [0.0, 0.6], "weakened_events": 0,
             "median_delay_minutes": 45.0, "any_channel_hits": 1, "clean_any_channel_coincidence": 0}
    budget = {"weeks": 12, "median": 0.0, "p90": 1.0, "max": 1, "sum": 2}
    check = {"active": True, "status": "active", "reason": "shadow", "window_minutes": 60.0, "k": 4.0,
             "bindings": [{"binding_key": "temperature|measured_plant_temp",
                           "channels": ["temperature", "measured_plant_temp"], "clean_weeks_used": 13}]}
    off = {"active": False, "status": "inactive", "reason": "missing", "window_minutes": None, "k": None,
           "bindings": []}
    return {
        "meta": {"commit": "a" * 40, "commit_date": "x", "run_started_utc": "y", "duration_seconds": 12.0,
                 "tenant_sha256": "0" * 64, "tenant_rows": 100},
        "seed": 0, "detector_ids": list(IDS), "attribution": rpp.ATTRIBUTION,
        "checks": {PS: off, AC: check, RD: off},
        "pair_fault_channels": {"canopy_offset": {"quantity": "canopy_temperature", "channel": "measured_plant_temp",
                                                  "reason": None},
                                "deficit_offset": {"quantity": "humidity_deficit", "channel": None, "reason": "none"}},
        "budget": {s: {d: dict(budget) for d in (*IDS, rpp.TOTAL)} for s in ("test", "calibration")},
        "repeated_frames_identical": True,
        "families": {"canopy_offset": {"reason": None, "variants": {"plus_3": {
            "channel": "measured_plant_temp", "settings": {"amount": 3.0}, "hours": 12.0, "clip": "band",
            "clipped_samples": 0,
            "by_detector": {d: {"test": dict(split), "calibration": dict(split)} for d in (*IDS, rpp.TOTAL)},
            "found_on_test_weeks": {d: False for d in (*IDS, rpp.TOTAL)}, "rules": None}}}},
        "span_match": {"cycle_hours": 24, "consistent": True, "product_sha256": {rpp.PAIR_CHECKS_PATH: "b" * 64},
                       "variants": {"canopy_offset": {"plus_3": {"events": [], "summary": {}}}}},
    }


def test_the_markdown_and_every_other_key_do_not_read_the_span_block(synthetic_run) -> None:
    full = _hand_report()
    without = {k: v for k, v in full.items() if k != "span_match"}
    md = rpp.render_markdown(full)
    assert "| plus_3 | pair_air_canopy | 1/2 = 50 %" in md
    assert md == rpp.render_markdown(without)
    # A span block that would break any reader leaves the Markdown as it is.
    assert rpp.render_markdown({**full, "span_match": None}) == md
    r = synthetic_run["report"]
    assert TODAY_KEYS <= set(r)
    assert set(r) == TODAY_KEYS | {"span_match"}
    no_span = {k: v for k, v in r.items() if k != "span_match"}
    assert rpp.render_markdown(r) == rpp.render_markdown(no_span)


class _Recorder:
    def __init__(self, spans_by_frame: dict) -> None:
        self.spans_by_frame = spans_by_frame
        self.calls = 0


def _built_block() -> dict:
    """span_match_block on a synthetic frame with hand-put spans (no product run)."""
    raw = product_frame()
    scheduled, injection, key = rpp._schedule_and_inject(raw, "level_shift", "default", 0)
    kept = [r.event for r in injection.events if r.samples > 0]
    assert kept
    first = kept[0]
    spans = [span(first.onset - 15 * M, first.onset + 45 * M, first.end, channels=("temperature", "measured_plant_temp"))]
    recorder = _Recorder({key: spans, "clean": []})
    n = {s: sum(1 for e in kept if rpp._split_of(e.week) == s) for s in rpp.SPAN_SPLITS}
    hits = {s: int(rpp._split_of(first.week) == s) for s in rpp.SPAN_SPLITS}
    blocks = {did: {s: {"events": n[s], "hits": hits[s] if did in (AC, rpp.TOTAL) else 0} for s in rpp.SPAN_SPLITS}
              for did in (*IDS, rpp.TOTAL)}
    families = {"level_shift": {"variants": {"default": {"by_detector": blocks}}}}
    block = rpp.span_match_block(raw, recorder, "clean", families, 0, IDS)
    assert recorder.calls == 0
    return block


def _leaves(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _leaves(v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(v)
    else:
        yield value


def test_the_span_block_is_counts_only() -> None:
    block = _built_block()
    assert block["consistent"] is True
    events = block["variants"]["level_shift"]["default"]["events"]
    assert events and events[0]["by_detector"][AC]["point"] is True
    stuck_probe.check_counts_only(block)
    assert all(v is None or type(v) in (bool, int, str) for v in _leaves(block))
    json.dumps(block)
    with_text = copy.deepcopy(block)
    with_text["variants"]["level_shift"]["default"]["events"][0]["onset"] = "2026-03-10T10:00:00+00:00"
    with pytest.raises(ValueError):
        stuck_probe.check_counts_only(with_text)
    with_float = copy.deepcopy(block)
    with_float["variants"]["level_shift"]["default"]["summary"]["test"][AC]["point"] = 1.5
    with pytest.raises(ValueError):
        stuck_probe.check_counts_only(with_float)


def test_the_recorder_keeps_spans_and_works_without_them() -> None:
    ts = pd.Timestamp("2026-06-01T00:00Z")
    row = span(ts - H, ts, ts + H)

    class WithSpans:
        name = "with"

        def __init__(self):
            self.last_episodes = []
            self.last_spans = []

        def alerts(self, frame):
            self.last_episodes = [(AC, "temperature", row[2], ts)]
            self.last_spans = [row]
            return [Alert("temperature", ts, AC)]

    class WithoutSpans:
        name = "without"

        def __init__(self):
            self.last_episodes = []

        def alerts(self, frame):
            self.last_episodes = [(AC, "temperature", row[2], ts)]
            return [Alert("temperature", ts, AC)]

    frame = pair_frame().iloc[:50]
    key = rpp.frame_digest(frame)
    rec = rpp.RecordingDetector(WithSpans())
    assert len(rec.alerts(frame)) == 1
    assert rec.spans_by_frame == {key: [row]}
    assert rec.episodes_by_frame[key] == [(AC, "temperature", row[2], ts)]
    rec2 = rpp.RecordingDetector(WithoutSpans())
    assert [a.channel for a in rec2.alerts(frame)] == ["temperature"]
    assert rec2.spans_by_frame == {key: []} and rec2.calls == 1
    assert [a.detector for a in rpp.ReplayDetector(rec2, AC).alerts(frame)] == [AC]
