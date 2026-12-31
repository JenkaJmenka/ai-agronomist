"""Tests of the rule MG1 probe (ADR-101 section 11.12.3, 11.12.4; T-MG-1).

No tenant file. Every time lies on a 5-minute grid from a Monday; pieces, stored rows and
frames are built by closed formulas, no random generator (frames: air
``20 + 2 sin(2 pi h / 24)`` and canopy = air + ``1.0 + 0.3 sin(2 pi h / 24)``, h the UTC hour
of day). The detector handed to ``analyse`` has hand-built ``calibrate`` / ``detect`` (the
fold episodes a test names); the real detector runs only in the upload test. Case ids are
the test's own (``R8x``); no test asserts a score, a verdict or a count for a case of the
real set, or any figure of a tenant file or of ``tests/research/results/``.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.models.site_detection.contracts import Bound, Episode
from tests.research.control_set import merge_probe as mp
from tests.research.control_set import schema, score

AIR, CANOPY = "temperature", "measured_plant_temp"
BOUND = Bound(f"{AIR}|{CANOPY}", (AIR, CANOPY))
START = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)      # a Monday: week 0 of every frame starts here
H = dt.timedelta(hours=1)
EV = {"k": 3.0, "window_minutes": 60.0}
BAND = mp.band_of(EV)


def T(day: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    return START + dt.timedelta(days=day, hours=hour, minutes=minute)


def piece(lo: dt.datetime, hi: dt.datetime, band: tuple = BAND) -> dict[str, Any]:
    return {"start": lo, "end": hi, "band": band}


def index(days: int) -> pd.DatetimeIndex:
    return pd.date_range(START, periods=days * 288, freq="5min", tz="UTC")


def pair_frame(idx: pd.DatetimeIndex) -> pd.DataFrame:
    hod = idx.hour + idx.minute / 60.0
    air = 20.0 + 2.0 * np.sin(2 * np.pi * hod / 24.0)
    return pd.DataFrame({AIR: air, CANOPY: air + 1.0 + 0.3 * np.sin(2 * np.pi * hod / 24.0)}, index=idx)


def row(lo: dt.datetime, hi: dt.datetime | None, *, detector: str = mp.DETECTOR_ID, key: str = BOUND.binding_key,
        channels=(AIR, CANOPY), evidence: dict | None = None, mode: str = "shadow",
        ongoing: bool = False) -> dict[str, Any]:
    """A ``site_detector_episodes`` row in the form of ``real_data_check.read_site_episodes``."""
    return {"detector_id": detector, "binding_key": key, "channel": channels[-1], "channels": list(channels),
            "mode": mode, "onset_ts": lo, "detected_ts": lo, "end_ts": hi, "is_ongoing": ongoing,
            "evidence": dict(EV if evidence is None else evidence)}


def stored_of(rows, file_end) -> list[dict[str, Any]]:
    """The normalised episodes ``episodes.read_episodes`` makes of those rows."""
    out = []
    for r in rows:
        ongoing = r["is_ongoing"] or r["end_ts"] is None
        out.append({"channels": list(r["channels"]), "start": r["onset_ts"].isoformat(),
                    "end": (file_end if ongoing else r["end_ts"]).isoformat(), "sources": [r["detector_id"]],
                    "table": "site_detector_episodes", "mode": r["mode"], "ongoing": ongoing})
    return out


def labels_for(rows, verdicts) -> list[dict[str, Any]]:
    return [{"onset": pd.Timestamp(r["onset_ts"]), "verdict": v, "rule": {"true": "P4", "false": "P3"}.get(v, "P5")}
            for r, v in zip(rows, verdicts, strict=True)]


def budget(weeks, counts=None) -> dict[str, Any]:
    counts = counts or {}
    return {"week_counts": {T(7 * w).isoformat(): int(counts.get(w, 0)) for w in weeks}}


class Pair:
    """Hand-built ``calibrate`` / ``detect``: ``detect`` returns EVERY episode of ``found`` whatever the frame, so
    only the probe's own week filter keeps another week's episodes out of a week's count."""

    detector_id = "pair_air_canopy"

    def __init__(self, found=()) -> None:
        self.found = list(found)
        self.calibrated: list[list[pd.Timestamp]] = []

    def calibrate(self, bound: Bound, weeks, context=None) -> dict[str, Any]:
        self.calibrated.append(sorted(weeks))
        return {"usable": True}

    def detect(self, bound: Bound, frame: pd.DataFrame, params) -> list[Episode]:
        return [Episode(channel=CANOPY, channels=(AIR, CANOPY), onset=pd.Timestamp(a), detected=pd.Timestamp(a),
                        end=None if b is None else pd.Timestamp(b), ongoing=b is None, evidence=dict(EV))
                for a, b in self.found]


FILE_END = T(27, 23, 55)


def analyse(rows=(), *, labels=None, frame=None, weeks=(0,), counts=None, detector=None, params=None,
            stored=None, file_end=FILE_END) -> dict[str, Any]:
    rows = list(rows)
    pair_rows = [r for r in rows if r["detector_id"] == mp.DETECTOR_ID and r["binding_key"] == BOUND.binding_key]
    return mp.analyse(frame, detector=detector or Pair(), bound=BOUND,
                      params={"usable": True} if params is None else params, budget=budget(weeks, counts),
                      site_rows=rows, stored=stored_of(rows, file_end) if stored is None else stored,
                      labels=labels_for(pair_rows, ["true"] * len(pair_rows)) if labels is None else labels,
                      file_start=T(0), file_end=file_end)


def report(raw, cases=()) -> dict[str, Any]:
    return mp.build_report(raw, list(cases), schema.load_types(), set_version=0, cases_sha256="test", commit="test")


def case(cid: str, lo, hi, *, episodes: str = "1", channels=(AIR, CANOPY), kind: str = "real",
         tol=(2, 2)) -> dict[str, Any]:
    return {"id": cid, "kind": kind, "type": "pair_air_canopy",
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": ["pair_air_canopy"],
                         "period": {"start": lo.isoformat(), "end": hi.isoformat()},
                         "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]}}


# ---------------------------------------------------------------------------
# rule MG1
# ---------------------------------------------------------------------------


def test_pieces_within_a_day_cycle_are_one_chain_and_the_order_is_kept() -> None:
    assert mp.HOURS_OF_DAY == 24 and mp.CYCLE == dt.timedelta(hours=24)
    nights = [piece(T(d, 22), T(d + 1, 4)) for d in range(1, 5)]       # silences of 18 h: one chain
    later = [piece(T(9, 22), T(10, 4)), piece(T(10, 22), T(11, 4))]   # 5 days 18 h later: a second chain
    assert mp.join_pieces(nights + later) == [[0, 1, 2, 3], [4, 5]]
    assert mp.join_pieces([]) == []
    assert mp.join_pieces([piece(T(1), T(1, 1))]) == [[0]]
    spans = mp.joined_spans(nights + later, [[0, 1, 2, 3], [4, 5]])
    assert spans == [(T(1, 22), T(5, 4)), (T(9, 22), T(11, 4))]


def test_a_start_exactly_one_cycle_after_the_end_joins_and_five_minutes_later_does_not() -> None:
    a = piece(T(1, 2), T(1, 6))
    assert mp.join_pieces([a, piece(T(2, 6), T(2, 8))]) == [[0, 1]]                 # exactly end + 24 h: joins
    assert mp.join_pieces([a, piece(T(2, 6, 5), T(2, 8))]) == [[0], [1]]            # 5 minutes later: does not
    assert mp.join_pieces([a, piece(T(1, 4), T(1, 5))]) == [[0, 1]]                 # an overlap joins
    assert mp.join_pieces([a, piece(T(3, 6), T(3, 8))]) == [[0], [1]]               # two days later: does not


def test_the_chain_end_is_the_latest_end_not_the_last_pieces_end() -> None:
    long = piece(T(1, 0), T(3, 0))           # 48 h
    short = piece(T(1, 10), T(1, 12))        # inside the long one
    late = piece(T(3, 20), T(3, 22))         # 20 h after the long one's end; 2 days 8 h after the short one's
    assert late["start"] > short["end"] + mp.CYCLE and late["start"] <= long["end"] + mp.CYCLE
    assert mp.join_pieces([long, short, late]) == [[0, 1, 2]]
    assert mp.joined_spans([long, short, late], [[0, 1, 2]]) == [(T(1, 0), T(3, 22))]
    # the joined episode ends at the latest end even when the last piece ends earlier
    assert mp.joined_spans([long, short], [[0, 1]]) == [(T(1, 0), T(3, 0))]


def test_pieces_of_another_band_are_not_joined_and_absent_equals_absent() -> None:
    evs = [{"k": 3.0, "window_minutes": 60.0},
           {"k": 3.0, "window_minutes": 60.0},                                     # absent = absent: joins
           {"k": 3.0, "window_minutes": 60.0, "season": "winter"},                 # season differs
           {"k": 3.0, "window_minutes": 60.0, "season": "winter", "calibration": "season"},   # calibration differs
           {"k": 3.5, "window_minutes": 60.0, "season": "winter", "calibration": "season"},   # k differs
           {"k": 3.5, "window_minutes": 180.0, "season": "winter", "calibration": "season"},  # window differs
           {"k": 3.5, "window_minutes": 180.0, "season": "winter", "calibration": "season"}]  # same again: joins
    pieces = [piece(T(1, 2 * i), T(1, 2 * i + 1), mp.band_of(ev)) for i, ev in enumerate(evs)]
    assert mp.join_pieces(pieces) == [[0, 1], [2], [3], [4], [5, 6]]
    assert mp.band_of({"k": 3.0, "window_minutes": 60.0}) == (3.0, 60.0, None, None)
    for bad in ({"window_minutes": 60.0}, {"k": 3.0}, None):
        with pytest.raises(ValueError):
            mp.band_of(bad)

    rows = [row(T(1, 2 * i), T(1, 2 * i + 1), evidence=ev) for i, ev in enumerate(evs)]
    rep = report(analyse(rows))
    assert rep["not_joined_other_band"] == 4          # the four boundaries between the five chains, 1 h apart each
    assert rep["episodes"] == {"pieces": 7, "joined": 5, "joined_of_two_or_more": 2,
                               "pieces_in_joined_of_two_or_more": 4}


def generated_pieces(n: int) -> list[dict[str, Any]]:
    """``n`` pieces: duration 2 + (7 i mod 5) h, every 11th 40 h; silence before piece i by i mod 8 from
    (2 h, 30 h, 23 h, -1 h, 24 h, 70 h, 12 h, 25 h 5 min)."""
    silences = [2 * H, 30 * H, 23 * H, -1 * H, 24 * H, 70 * H, 12 * H, 25 * H + dt.timedelta(minutes=5)]
    out = []
    end = T(0)
    for i in range(n):
        start = end + silences[i % 8] if out else T(0, 1)
        dur = 40 * H if i % 11 == 10 else (2 + (7 * i) % 5) * H
        end = start + dur
        out.append(piece(start, end))
    return out


def test_every_piece_lies_in_exactly_one_joined_episode() -> None:
    pieces = generated_pieces(48)
    assert all(a["start"] <= b["start"] for a, b in zip(pieces, pieces[1:]))
    chains = mp.join_pieces(pieces)
    assert [i for c in chains for i in c] == list(range(48))                 # each index once, in order
    assert 2 < len(chains) < 48 and any(len(c) >= 3 for c in chains)
    spans = mp.joined_spans(pieces, chains)
    for p in pieces:
        assert sum(1 for s, e in spans if s <= p["start"] and p["end"] <= e) == 1
    assert mp.covered_count(pieces, spans) == 48
    # an independent reading of the rule: inside a chain each start is within a cycle of the latest end so far;
    # between chains the next start is beyond it
    for c in chains:
        latest = pieces[c[0]]["end"]
        for i in c[1:]:
            assert pieces[i]["start"] <= latest + mp.CYCLE
            latest = max(latest, pieces[i]["end"])
    for (s0, e0), c1 in zip(spans, chains[1:]):
        assert pieces[c1[0]]["start"] > e0 + mp.CYCLE

    rows = [row(p["start"], p["end"]) for p in pieces]
    rep = report(analyse(rows, file_end=pieces[-1]["end"] + H))
    assert rep["pieces_covered"] == rep["episodes"]["pieces"] == 48
    assert rep["episodes"]["joined"] == len(chains)


def test_nothing_is_joined_when_every_silence_is_longer_than_a_cycle() -> None:
    gaps = [mp.CYCLE + dt.timedelta(minutes=5), 3 * mp.CYCLE, 2 * mp.CYCLE]
    pieces, start = [], T(0, 3)
    for i in range(7):
        pieces.append(piece(start, start + 4 * H))
        start = start + 4 * H + gaps[i % 3]
    assert mp.join_pieces(pieces) == [[i] for i in range(7)]
    rep = report(analyse([row(p["start"], p["end"]) for p in pieces]))
    assert rep["episodes"] == {"pieces": 7, "joined": 7, "joined_of_two_or_more": 0,
                               "pieces_in_joined_of_two_or_more": 0}
    assert rep["joined_episodes"] == [] and rep["pieces_covered"] == 7
    assert rep["silences"]["1_to_2_days"] == 2 and rep["silences"]["2_to_7_days"] == 4


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------


def test_labels_are_those_of_the_adr_047_rules() -> None:
    from tests.research.product import real_data_check as rdc

    assert mp.LABELS == rdc.VERDICTS
    idx = index(14)
    day = np.asarray((idx - pd.Timestamp(START)) // pd.Timedelta(days=1))
    gap = 1.0 + 0.1 * (day % 3)                                       # 1.0 / 1.1 / 1.2 by day: a day-to-day spread
    spans = [(T(7, 10), T(7, 12)), (T(8, 10), T(8, 12)), (T(9, 10), T(9, 12))]
    gap = gap + np.where((idx >= spans[0][0]) & (idx <= spans[0][1]), 2.0, 0.0)   # far from the same hours
    air = 20.0 + 0.0 * day
    canopy = air + gap
    canopy[(idx >= spans[2][0]) & (idx <= spans[2][1])] = np.nan                  # too few paired samples
    frame = pd.DataFrame({AIR: air, CANOPY: canopy}, index=idx)
    rows = [row(a, b) for a, b in spans]
    detector_rows = [{"detector_id": rdc.PAIR_ID, "binding_key": BOUND.binding_key, "channels": [AIR, CANOPY],
                      "state": "shadow", "state_reason": None, "params": {}, "calibrated_from": None,
                      "calibrated_to": None, "clean_weeks_used": None}]
    records = rdc.measure_episodes(episodes=rows, detector_rows=detector_rows, frame=frame,
                                   file_start=idx[0], file_end=idx[-1], alerts=[], mapping={})
    expected = [rdc.classify(rdc.PAIR_ID, r["measures"])[:2] for r in records]
    assert [v for v, _ in expected] == ["true", "false", "unclear"]      # the construction reaches three words

    label_inputs = {"site_episodes": rows, "detector_rows": detector_rows, "frame": frame,
                    "file_start": idx[0], "file_end": idx[-1], "channels": [AIR, CANOPY]}
    extra = row(T(10, 10), T(10, 12))                                    # a stored row no record labels
    raw = mp.compute(None, label_inputs, detector=Pair(), bound=BOUND, params={"usable": True},
                     budget=budget([0]), site_rows=rows + [extra], stored=stored_of(rows + [extra], T(13, 23, 55)),
                     file_start=T(0), file_end=T(13, 23, 55))
    assert [(p["verdict"], p["rule"]) for p in raw["pieces"][:3]] == expected
    assert raw["pieces"][3]["verdict"] is None
    assert raw["label_mismatch"] == 1 and raw["labels_complete"] is False
    rep = report(raw)
    assert rep["by_label"] == {"true": {"pieces": 1, "in_joined_of_two_or_more": 1},
                               "false": {"pieces": 1, "in_joined_of_two_or_more": 1},
                               "unclear": {"pieces": 1, "in_joined_of_two_or_more": 1}}
    assert rep["labels_complete"] is False and rep["verdict"] == mp.NOT_COMPARABLE

    # labelled completely, the same pieces: labels_complete holds
    full = mp.compute(None, label_inputs, detector=Pair(), bound=BOUND, params={"usable": True}, budget=budget([0]),
                      site_rows=rows, stored=stored_of(rows, T(13, 23, 55)), file_start=T(0),
                      file_end=T(13, 23, 55))
    assert full["labels_complete"] is True and [p["verdict"] for p in full["pieces"]] == ["true", "false", "unclear"]


# ---------------------------------------------------------------------------
# cases
# ---------------------------------------------------------------------------


def test_case_results_replace_the_pieces_by_the_joined_episodes() -> None:
    rows = [row(T(10, 0), T(10, 4)), row(T(10, 20), T(11, 4)), row(T(11, 22), T(12, 3))]
    stuck = row(T(20, 6), T(20, 9), detector="stuck_tolerant", key=AIR, channels=(AIR,))
    raw = analyse(rows + [stuck])
    cases = [
        case("R81", T(10, 0), T(12, 3)),                                     # '1': three pieces fail, one joined passes
        case("R82", T(10, 8), T(10, 12), episodes="0", tol=(1, 1)),          # inside a 16 h silence
        case("R83", T(10, 0), T(12, 3), kind="generated"),
        case("R84", T(20, 6), T(20, 9), episodes="1+", channels=("humidity",)),   # not the binding's channels
        case("R85", T(20, 6), T(20, 9), episodes="1+", channels=(AIR,)),     # the stuck row stays in the score
    ]
    cases[4]["expected"]["count_types"] = ["*"]
    rep = report(raw, cases)
    entries = {c["id"]: c for c in rep["cases"]}
    assert list(entries) == ["R81", "R82", "R85"]
    assert entries["R81"] == {"id": "R81", "expected": "1", "kind_before": 3, "kind_after": 1, "matched_before": 3,
                              "matched_after": 1, "result_before": score.FAIL, "result_after": score.PASS}
    assert (entries["R82"]["matched_before"], entries["R82"]["matched_after"]) == (0, 1)
    assert (entries["R82"]["kind_before"], entries["R82"]["kind_after"]) == (0, 1)
    assert (entries["R82"]["result_before"], entries["R82"]["result_after"]) == (score.PASS, score.FAIL)
    assert (entries["R85"]["result_before"], entries["R85"]["result_after"]) == (score.PASS, score.PASS)
    assert entries["R85"]["matched_after"] == 1
    assert rep["cases_gained"] == ["R81"] and rep["cases_lost"] == ["R82"] and rep["cases_wider"] == ["R82"]
    assert rep["joined_episodes"] == [{"week": 1, "length": "1_to_7_days", "pieces": 3, "true": 3, "false": 0,
                                       "unclear": 0}]


# ---------------------------------------------------------------------------
# clean weeks and the budget
# ---------------------------------------------------------------------------


def test_clean_weeks_are_counted_out_of_fold_and_joined_inside_the_week_only() -> None:
    found = [
        (T(1, 0), T(1, 4)), (T(1, 20), T(2, 3)),        # week 0: one chain of two
        (T(6, 22), T(6, 23)),                           # week 0: Sunday night, alone inside week 0
        (T(7, 0), T(7, 3)),                             # week 1: Monday, one hour later, but another week
        (T(15, 10), None), (T(20, 6), T(20, 8)),        # week 2: ongoing to the frame's last index, holds the next
    ]
    pair = Pair(found=found)
    raw = analyse([], frame=pair_frame(index(28)), weeks=[0, 1, 2, 3], counts={0: 3, 1: 1, 2: 2, 3: 0},
                  detector=pair)
    assert [(c["week"], c["stored"], c["pieces"], c["joined"]) for c in raw["clean"]] == [
        (0, 3, 3, 2), (1, 1, 1, 1), (2, 2, 2, 1), (3, 0, 0, 0)]
    weeks = [pd.Timestamp(T(7 * w)) for w in range(4)]
    assert pair.calibrated == [[w for w in weeks if w != x] for x in weeks]       # each fold: the other weeks only
    rep = report(raw)
    assert rep["clean_counts_agree"] is True
    assert (rep["clean_pieces_sum"], rep["clean_joined_sum"]) == (6, 4)
    assert rep["clean_weeks"] == [{"week": 0, "stored": 3, "pieces": 3, "joined": 2},
                                  {"week": 1, "stored": 1, "pieces": 1, "joined": 1},
                                  {"week": 2, "stored": 2, "pieces": 2, "joined": 1},
                                  {"week": 3, "stored": 0, "pieces": 0, "joined": 0}]
    assert rep["calibration_weeks"] == [0, 1, 2, 3]

    # a stored count that differs from the out-of-fold pieces is not comparable
    off = analyse([row(T(1), T(1, 2))], frame=pair_frame(index(28)), weeks=[0, 1, 2, 3],
                  counts={0: 2, 1: 1, 2: 2, 3: 0}, detector=Pair(found=found))
    assert report(off)["clean_counts_agree"] is False and report(off)["verdict"] == mp.NOT_COMPARABLE


def nightly(per_week: int, weeks: int, *, apart_days: int = 1) -> list[tuple]:
    return [(T(7 * w + 1 + apart_days * n, 0), T(7 * w + 1 + apart_days * n, 4))
            for w in range(weeks) for n in range(per_week)]


def test_budget_flip_is_true_only_when_the_joined_counts_meet_the_budget_and_the_pieces_do_not() -> None:
    frame = pair_frame(index(28))

    def flip(found, per_week):
        raw = analyse([], frame=frame, weeks=[0, 1, 2, 3], counts=dict.fromkeys(range(4), per_week),
                      detector=Pair(found=found))
        rep = report(raw)
        return rep["budget_met_before"], rep["budget_met_after"], rep["budget_flip"], rep["clean_joined_sum"]

    # four nightly pieces a week (20 h silences): 4 a week before, 1 after
    assert flip(nightly(4, 4), 4) == (False, True, True, 4)
    # one piece a week: met before and after
    assert flip(nightly(1, 4), 1) == (True, True, False, 4)
    # three pieces a week two days apart (44 h silences): nothing joins, met neither before nor after
    assert flip(nightly(3, 4, apart_days=2), 3) == (False, False, False, 12)


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------


def test_each_verdict_word_is_reached_in_order(monkeypatch) -> None:
    inputs = {"no_binding": True, "labels_complete": False, "clean_counts_agree": False, "true_pieces": 0,
              "pieces": 5, "pieces_covered": 4, "cases_lost": ["R80"], "cases_wider": ["R81"],
              "target": {"kind_before": 3, "kind_after": 3}}
    steps = [
        (mp.NO_BINDING, {}),
        (mp.NOT_COMPARABLE, {"no_binding": False}),
        (mp.NOT_COMPARABLE, {"labels_complete": True}),            # clean counts still differ
        (mp.NO_LABELS, {"clean_counts_agree": True}),
        (mp.PIECE_LOST, {"true_pieces": 2}),
        (mp.LOST_CASE, {"pieces_covered": 5}),
        (mp.WIDER, {"cases_lost": []}),
        (mp.NO_GAIN, {"cases_wider": []}),
        (mp.GO, {"target": {"kind_before": 3, "kind_after": 1}}),
    ]
    for word, change in steps:
        inputs.update(change)
        assert mp.verdict_of(**inputs) == word, (word, inputs)
    assert mp.verdict_of(**{**inputs, "clean_counts_agree": False, "labels_complete": True}) == mp.NOT_COMPARABLE
    assert mp.verdict_of(**{**inputs, "target": None}) == mp.NO_GAIN
    assert mp.verdict_of(**{**inputs, "target": {"kind_before": 1, "kind_after": 2}}) == mp.NO_GAIN
    assert set(mp.VERDICTS) == {w for w, _ in steps} and len(mp.VERDICTS) == 8

    # through build_report: no bound, params not usable, no piece
    assert report(mp.raw_base(channels=[AIR, CANOPY], bindings=1, file_start=T(0), file_end=FILE_END))["verdict"] \
        == mp.NO_BINDING
    assert report(analyse([row(T(1), T(1, 2))], params={"usable": False}))["verdict"] == mp.NO_BINDING
    assert report(analyse([]))["verdict"] == mp.NO_BINDING
    # go through build_report: the target's pieces join, every case keeps its result, labels and weeks agree. The
    # target is a hand-built case under a test id (the probe reads its target by id; no case of the real set here)
    assert mp.TARGET_ID == "R02"
    monkeypatch.setattr(mp, "TARGET_ID", "R89")
    frame = pair_frame(index(28))
    rows = [row(T(10, 0), T(10, 4)), row(T(10, 20), T(11, 4))]
    raw = analyse(rows, frame=frame, weeks=[0, 1, 2, 3], detector=Pair())
    target = case(mp.TARGET_ID, T(10, 0), T(11, 4), episodes="1+")
    assert report(raw, [target])["verdict"] == mp.GO
    assert report(raw, [case(mp.TARGET_ID, T(20), T(21), episodes="0")])["verdict"] == mp.NO_GAIN


def test_other_kinds_get_silence_bands_and_no_rule() -> None:
    a, b = "a_binding", "b_binding"
    rows = [
        row(T(1, 0), T(1, 2)), row(T(1, 10), T(1, 12)),                                   # the binding's pieces
        row(T(1, 0), T(1, 2), key="other|pair"),                                          # another pair binding
        row(T(2, 0), T(2, 1), detector="stuck_tolerant", key=a, channels=(AIR,)),
        row(T(2, 1, 30), T(2, 2), detector="stuck_tolerant", key=a, channels=(AIR,)),     # 30 min after: under_1_h
        row(T(2, 20), None, detector="stuck_tolerant", key=a, channels=(AIR,), ongoing=True),  # 18 h: 12_h_to_1_day
        row(T(2, 1, 10), T(2, 1, 20), detector="stuck_tolerant", key=b, channels=(CANOPY,)),
        row(T(5, 0), T(5, 1), detector="stuck_tolerant", key=b, channels=(CANOPY,)),      # 2 days 23 h: 2_to_7_days
        row(T(3, 0), T(3, 1), detector="setpoint_not_reached", key=AIR, channels=(AIR,)),
    ]
    rep = report(analyse(rows))
    assert rep["episodes"]["pieces"] == 2 and rep["episodes"]["joined"] == 1
    assert set(rep["other_kinds"]) == {"stuck_tolerant", "setpoint_not_reached"}     # the pair kind is not here
    st = rep["other_kinds"]["stuck_tolerant"]
    assert set(st) == {"rows", "bindings", "silences"}                               # no joined count: no rule
    assert (st["rows"], st["bindings"]) == (5, 2)
    assert st["silences"] == {**dict.fromkeys(mp.SILENCE_BANDS, 0), "under_1_h": 1, "12_h_to_1_day": 1,
                              "2_to_7_days": 1}
    sp_ = rep["other_kinds"]["setpoint_not_reached"]
    assert (sp_["rows"], sp_["bindings"], sum(sp_["silences"].values())) == (1, 1, 0)
    assert mp.silence_band(T(1, 2), T(1, 1)) == "overlap" and mp.silence_band(T(1, 2), T(1, 2)) == "overlap"
    assert mp.silence_band(T(1), T(2)) == "1_to_2_days" and mp.silence_band(T(1), T(8)) == "over_7_days"


# ---------------------------------------------------------------------------
# the report and the command
# ---------------------------------------------------------------------------


def test_report_is_counts_only() -> None:
    rows = [row(T(10, 0), T(10, 4), evidence={**EV, "residual_mean": 1.5, "clean_band": {"median": 1.0}}),
            row(T(10, 20), T(11, 4), evidence={**EV, "residual_mean": 0.5, "clean_band": {"median": 1.0}}),
            row(T(20, 0), T(20, 4), evidence={**EV, "season": "winter"}),
            row(T(20, 6), T(20, 8))]
    labels = labels_for(rows, ["true", "false", "unclear", "true"])
    raw = analyse(rows, labels=labels, frame=pair_frame(index(28)), weeks=[0, 1, 2, 3],
                  detector=Pair(found=nightly(1, 4)), counts=dict.fromkeys(range(4), 1))
    rep = report(raw, [case("R86", T(10, 0), T(11, 4))])
    mp.check_counts_only(rep)
    assert rep["episodes"] == {"pieces": 4, "joined": 3, "joined_of_two_or_more": 1,
                               "pieces_in_joined_of_two_or_more": 2}
    assert rep["joins_opposite_sign"] == 1 and rep["not_joined_other_band"] == 1
    assert rep["joined_by_content"] == {"true_only": 0, "with_true": 1, "false_only": 0, "unclear_only": 0,
                                        "false_and_unclear": 0}
    assert rep["labels_complete"] is True and rep["clean_counts_agree"] is True
    assert list(rep) == ["rule", "set_version", "cases_sha256", "commit", "verdict", "channels", "bindings", "usable",
                         "calibration_weeks", "labels_complete", "clean_counts_agree", "episodes", "pieces_covered",
                         "by_label", "joined_by_content", "joined_episodes", "silences", "joins_opposite_sign",
                         "not_joined_other_band", "cases", "cases_lost", "cases_gained", "cases_wider",
                         "clean_weeks", "clean_pieces_sum", "clean_joined_sum", "budget_met_before",
                         "budget_met_after", "budget_flip", "other_kinds"]
    text = json.dumps(rep)
    assert "2026-" not in text and "residual" not in text and '"k"' not in text

    k = raw["pieces"][0]["band"][0]
    residual = rows[0]["evidence"]["residual_mean"]
    assert isinstance(k, float) and isinstance(residual, float)
    for where, value in [("episodes", {**rep["episodes"], "k": k}),
                         ("clean_weeks", [{**rep["clean_weeks"][0], "residual": residual}]),
                         ("joined_episodes", [{**rep["joined_episodes"][0], "start": T(10).isoformat()}])]:
        bad = copy.deepcopy(rep)
        bad[where] = value
        with pytest.raises(ValueError):
            mp.check_counts_only(bad)

    lines = mp.render_text(rep)
    assert lines[0].startswith(f"merge probe: verdict={rep['verdict']} rule=MG1 ")
    assert [ln.split()[0] for ln in lines[1:]] == ["case", "joined", "silences"] + ["clean_week"] * 4


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    def no_upload(*args, **kwargs):
        raise AssertionError("the command uploaded although it was blocked")

    monkeypatch.setattr(episodes, "run_upload", no_upload)
    monkeypatch.delenv(mp.run.TENANT_ENV, raising=False)
    out = tmp_path / "out"
    assert mp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(mp.run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert mp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(mp.run.TENANT_ENV, str(stand_in))
    assert mp.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / mp.REPORT_FILE).exists()


def test_probe_through_the_upload_returns_a_verdict_word(monkeypatch, tmp_path, capsys) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    assert mp.TABLE_SITE == episodes.TABLE_SITE
    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=mp.make_probe(cases))
    rep = mp.build_report(result["probe"], cases, schema.load_types(), set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert rep["verdict"] in mp.VERDICTS                       # no_binding accepted
    mp.check_counts_only(rep)

    # the command on the same result: one upload call with calibration and a probe, the report written outside
    calls: list[dict[str, Any]] = []

    def same_upload(path, **kwargs):
        calls.append({"path": str(path), **kwargs})
        return result

    monkeypatch.setattr(episodes, "run_upload", same_upload)
    monkeypatch.setenv(mp.run.TENANT_ENV, str(FIXTURE_A))
    assert mp.main(["--out-dir", str(tmp_path)]) == 0
    assert len(calls) == 1 and calls[0]["path"] == str(FIXTURE_A) and calls[0]["calibration"] is True
    assert callable(calls[0]["probe"])
    text = (tmp_path / mp.REPORT_FILE).read_text(encoding="utf-8")
    written = json.loads(text)
    assert text.endswith("}\n") and text.startswith("{\n \"rule\"")
    assert written["verdict"] in mp.VERDICTS and written["rule"] == mp.RULE
    assert capsys.readouterr().out.startswith(f"merge probe: verdict={written['verdict']} rule=MG1 ")
