"""Rule MG1 in the pair checks: the pieces of one event are one episode (ADR-101 section 11.12; T-MG-2).

Every frame here is a closed formula on a 5-minute index (no random
generator): air temperature with a daily shape, canopy temperature following
it with an hour-dependent gap and a fixed high-frequency wiggle made of
incommensurate sines (so the per-hour clean scale is not zero), and, where a
test needs it, a canopy offset that is on at night and off by day.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
import pytest

from src.config import RESIDUAL_RULE_K_GRID, RESIDUAL_RULE_SHARE, SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.models.site_detection import Bound, ChannelBinding, assert_json_value, site_context
from src.models.site_detection.budget import budget_stats, meets_budget
from src.models.site_detection.contracts import REGIME_EMPTY, Episode, RegimePeriod, SiteContext
from src.models.site_detection.pair_checks import (
    AirCanopyPairCheck,
    PsychrometricPairCheck,
    RedundantPairCheck,
    join_day_cycle,
)
from src.models.site_detection.residual_rule import episodes_from_alerts, out_of_fold_z, persistent_alerts
from tests.research.control_set.merge_probe import join_pieces, joined_spans

STEP = pd.Timedelta(minutes=5)
HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
WEEK = pd.Timedelta(days=7)
# The cycle the rule must use, written here as a number on purpose: the test pins it.
CYCLE = pd.Timedelta(hours=24)
WEEK0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
N_CLEAN = SITE_DETECTOR_MIN_CLEAN_WEEKS + 1
FAULT0 = WEEK0 + N_CLEAN * WEEK
LOC = "compartment:1"
AIR, CANOPY = "ch_air", "ch_canopy"
NIGHT_START_HOUR, NIGHT_HOURS = 1, 4
OFFSET = 3.0
PAIR_KINDS = (PsychrometricPairCheck, AirCanopyPairCheck, RedundantPairCheck)


def _b(key: str, quantity: str) -> ChannelBinding:
    return ChannelBinding(channel_key=key, role="indoor_sensor", quantity=quantity, unit="degC", location=LOC, status="measured")


SITE = [_b(AIR, "air_temperature"), _b(CANOPY, "canopy_temperature")]


def _nights(idx: pd.DatetimeIndex, start: pd.Timestamp, days: Iterable[int], *, size: float = OFFSET,
            from_hour: int = NIGHT_START_HOUR, hours: int = NIGHT_HOURS) -> np.ndarray:
    """``size`` on ``[start + d days + from_hour h, + hours h)`` for every ``d`` of ``days``, else 0."""
    out = np.zeros(len(idx))
    for d in days:
        lo = start + d * DAY + from_hour * HOUR
        out[(idx >= lo) & (idx < lo + hours * HOUR)] = size
    return out


def _frame(start: pd.Timestamp, days: int, offset_days: Iterable[int] = (), **night: Any) -> pd.DataFrame:
    """``days`` days from ``start``; a canopy offset on the nights of ``offset_days`` (counted from ``start``)."""
    idx = pd.date_range(start, periods=days * 288, freq=STEP)
    i = ((idx - WEEK0) / STEP).to_numpy(dtype="float64")
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    air = 22.0 + 4.0 * np.sin(2 * np.pi * (hour - 9.0) / 24.0) + 0.5 * np.sin(2 * np.pi * i / (288 * 3.3))
    wiggle = 0.2 * np.sin(i * 2.399) + 0.15 * np.sin(i * 0.731 + 0.5) + 0.1 * np.sin(i * 5.113 + 1.3)
    gap = 0.5 + 1.5 * np.sin(2 * np.pi * (hour - 7.0) / 24.0)
    canopy = air + gap + wiggle + _nights(idx, start, offset_days, **night)
    return pd.DataFrame({AIR: air, CANOPY: canopy}, index=idx)


def _clean_weeks(**kw: Any) -> Dict[pd.Timestamp, pd.DataFrame]:
    return {WEEK0 + w * WEEK: _frame(WEEK0 + w * WEEK, 7, **kw) for w in range(N_CLEAN)}


@pytest.fixture(scope="module")
def calibrated():
    det = AirCanopyPairCheck()
    (bound,) = det.plan(SITE)
    assert isinstance(bound, Bound)
    params = det.calibrate(bound, _clean_weeks())
    assert params["usable"] is True, params
    return det, bound, params


def _end(ep: Episode, frame: pd.DataFrame) -> pd.Timestamp:
    return frame.index[-1] if ep.end is None else pd.Timestamp(ep.end)


def _inside_exactly_one(piece: Episode, episodes: List[Episode], frame: pd.DataFrame) -> int:
    return sum(1 for e in episodes if e.onset <= piece.onset and _end(piece, frame) <= _end(e, frame))


def _assert_no_overlap(episodes: List[Episode], frame: pd.DataFrame) -> None:
    ordered = sorted(episodes, key=lambda e: e.onset)
    for a, b in zip(ordered, ordered[1:]):
        assert _end(a, frame) < b.onset, (a.onset, a.end, b.onset)


def _ep(onset: pd.Timestamp, end: Optional[pd.Timestamp], *, shadow_only: bool = False, **evidence: Any) -> Episode:
    ev: Dict[str, Any] = {"verdict": "pair", "k": 3.0, "window_minutes": 60.0}
    ev.update(evidence)
    if "duration_hours" not in ev and end is not None:
        ev["duration_hours"] = float((end - onset) / HOUR)
    ev.setdefault("sample_count", 12)
    return Episode(
        channel=AIR, channels=(AIR, CANOPY), onset=onset, detected=onset + HOUR, end=end,
        ongoing=end is None, evidence=ev, shadow_only=shadow_only,
    )


T0 = pd.Timestamp("2026-03-02 01:00", tz="UTC")
_DROP = object()


# --------------------------------------------------------------------------- #
# detect on generated frames
# --------------------------------------------------------------------------- #


def test_nightly_offsets_less_than_a_day_apart_are_one_episode(calibrated) -> None:
    det, bound, params = calibrated
    frame = _frame(FAULT0, 8, offset_days=range(7))
    pieces = det._detect_one(bound, frame, params)
    assert len(pieces) == 7, [(p.onset, p.end) for p in pieces]
    (ep,) = det.detect(bound, frame, params)
    assert ep.onset == pieces[0].onset
    assert ep.end == pieces[-1].end and ep.ongoing is False
    assert ep.evidence["pieces"] == 7
    assert FAULT0 <= ep.onset < FAULT0 + DAY
    assert FAULT0 + 6 * DAY < ep.end < FAULT0 + 7 * DAY
    assert_json_value(ep.evidence)


def test_every_piece_of_today_lies_inside_one_joined_episode(calibrated) -> None:
    det, bound, params = calibrated
    # Nights 0-2, a silence of more than a day, nights 5-6, a long day-time offset on day 10, night 11.
    frame = _frame(FAULT0, 14, offset_days=(0, 1, 2, 5, 6, 11))
    frame[CANOPY] += _nights(frame.index, FAULT0, (10,), from_hour=8, hours=10)
    pieces = det._detect_one(bound, frame, params)
    joined = det.detect(bound, frame, params)
    assert len(pieces) == 7 and len(joined) == 3, ([(p.onset, p.end) for p in pieces], len(joined))
    for piece in pieces:
        assert _inside_exactly_one(piece, joined, frame) == 1, (piece.onset, piece.end)
    _assert_no_overlap(joined, frame)
    assert sum(e.evidence.get("pieces", 1) for e in joined) == len(pieces)


def test_an_episode_with_no_neighbour_within_a_day_is_todays_episode_unchanged(calibrated) -> None:
    det, bound, params = calibrated
    frame = _frame(FAULT0, 7, offset_days=(2,))
    (piece,) = det._detect_one(bound, frame, params)
    (ep,) = det.detect(bound, frame, params)
    assert ep == piece
    assert set(ep.evidence) == set(piece.evidence)
    for key, value in piece.evidence.items():
        assert ep.evidence[key] == value, key
    assert "pieces" not in ep.evidence and "active_hours" not in ep.evidence


def test_with_a_season_map_the_join_comes_after_the_season_tagging(calibrated) -> None:
    det, bound, params = calibrated
    start = pd.Timestamp("2026-01-26", tz="UTC")
    # Nights of 29 Jan to 3 Feb: the month changes between two nights less than a day apart.
    frame = _frame(start, 10, offset_days=range(3, 9))
    season_map = {str(m): ("winter" if m == 1 else "spring" if m == 2 else "rest") for m in range(1, 13)}
    seasonal = {
        **params,
        "pooled_usable": True,
        "seasonal": {"season_map": season_map, "seasons": {"winter": dict(params), "spring": dict(params)}},
    }

    def detect_one(f, p):
        return det._detect_one(bound, f, p)

    pieces = site_context.detect_by_season(detect_one, frame, seasonal)
    assert {p.evidence["season"] for p in pieces} == {"winter", "spring"}
    joined = det.detect(bound, frame, seasonal)
    assert [e.evidence["season"] for e in joined] == ["winter", "spring"]
    assert [e.onset.month for e in joined] == [1, 2]
    for piece in pieces:
        assert _inside_exactly_one(piece, joined, frame) == 1, (piece.onset, piece.evidence["season"])
    by_season = {e.evidence["season"]: e.evidence.get("pieces", 1) for e in joined}
    assert by_season == {s: sum(1 for p in pieces if p.evidence["season"] == s) for s in ("winter", "spring")}


def test_a_piece_that_starts_in_a_marked_period_is_not_joined_to_one_outside_it(calibrated) -> None:
    det, bound, params = calibrated
    frame = _frame(FAULT0, 7, offset_days=range(5))
    period_end = FAULT0 + 2 * DAY + 12 * HOUR
    ctx = SiteContext(regime_periods=(RegimePeriod("p1", REGIME_EMPTY, FAULT0 - WEEK, period_end),))
    with_ctx = det.detect(bound, frame, params, context=ctx)
    assert len(with_ctx) == 2, [(e.onset, e.end) for e in with_ctx]
    inside, after = with_ctx
    assert site_context.regime_at(ctx, inside.onset) is not None
    assert site_context.regime_at(ctx, after.onset) is None and after.onset >= period_end
    assert (inside.evidence["pieces"], after.evidence["pieces"]) == (3, 2)
    (without,) = det.detect(bound, frame, params)
    assert without.evidence["pieces"] == 5


def test_k_and_window_are_chosen_on_the_pieces_not_on_the_joined_episodes() -> None:
    det = AirCanopyPairCheck()
    (bound,) = det.plan(SITE)
    # Every clean week holds two short noise nights a day apart (days 2 and 3).
    weeks = _clean_weeks(offset_days=(2, 3), size=1.0, hours=2)
    params = det.calibrate(bound, weeks)
    assert params["usable"] is True, params
    window, k = params["window_minutes"], params["k"]
    lowest = min(RESIDUAL_RULE_K_GRID)
    assert k > lowest

    z_oof = out_of_fold_z({w: det.residual(bound, f) for w, f in weeks.items()})

    def spans(kk: float) -> List[list]:
        return [episodes_from_alerts(persistent_alerts(z, k=kk, window_minutes=window, share=RESIDUAL_RULE_SHARE))
                for z in z_oof.values()]

    def joined_count(week_spans: list, kk: float) -> int:
        eps = [_ep(s - pd.Timedelta(minutes=window), e, k=kk, window_minutes=window) for s, e in week_spans]
        return len(join_day_cycle(eps))

    # The premise: at the lowest k the pieces break the budget, their joined count would meet it.
    low = spans(lowest)
    assert not meets_budget(budget_stats([len(s) for s in low])), [len(s) for s in low]
    assert meets_budget(budget_stats([joined_count(s, lowest) for s in low])), [joined_count(s, lowest) for s in low]
    # The stored budget counts the pieces at the chosen k.
    assert params["clean_budget"] == budget_stats([len(s) for s in spans(k)])


def test_kind_and_probe_rule_agree(calibrated) -> None:
    det, bound, params = calibrated
    # 28 days: nights 1-3, a silence of more than two days, nights 6-7, nights 20-21, night 26.
    frame = _frame(FAULT0, 28, offset_days=(1, 2, 3, 6, 7, 20, 21, 26))
    pieces = det._detect_one(bound, frame, params)
    probe_pieces = [
        {
            "start": p.onset.to_pydatetime(),
            "end": _end(p, frame).to_pydatetime(),
            "band": (p.evidence["k"], p.evidence["window_minutes"], p.evidence.get("season"),
                     p.evidence.get("calibration"), p.shadow_only),
        }
        for p in pieces
    ]
    chains = join_pieces(probe_pieces)
    expected = [(pd.Timestamp(s), pd.Timestamp(e)) for s, e in joined_spans(probe_pieces, chains)]
    kind = [(e.onset, _end(e, frame)) for e in det.detect(bound, frame, params)]
    assert len(chains) == 4
    assert kind == expected


# --------------------------------------------------------------------------- #
# the join function on hand-built episodes
# --------------------------------------------------------------------------- #


def test_an_onset_exactly_one_cycle_after_the_end_joins_and_one_sample_later_does_not() -> None:
    a = _ep(T0, T0 + 4 * HOUR)
    on_time = _ep(T0 + 4 * HOUR + CYCLE, T0 + 6 * HOUR + CYCLE)
    late = _ep(T0 + 4 * HOUR + CYCLE + STEP, T0 + 6 * HOUR + CYCLE)
    (joined,) = join_day_cycle([a, on_time])
    assert (joined.onset, joined.end, joined.evidence["pieces"]) == (a.onset, on_time.end, 2)
    first, second = join_day_cycle([a, late])
    assert first is a and second is late
    # The chain end is the latest end of its pieces, and the pieces are taken in order of onset.
    long = _ep(T0, T0 + 30 * HOUR)
    short = _ep(T0 + 2 * HOUR, T0 + 3 * HOUR)
    after = _ep(T0 + 30 * HOUR + CYCLE, T0 + 31 * HOUR + CYCLE)
    (chained,) = join_day_cycle([after, short, long])
    assert chained.evidence["pieces"] == 3 and chained.onset == long.onset


def test_the_joined_evidence_is_weighted_by_samples_and_counts_its_pieces() -> None:
    p1 = _ep(T0, T0 + 4 * HOUR, sample_count=48, residual_mean=3.0, share_beyond_k=0.9,
             clean_band={"median": 0.5, "scale": 0.2})
    p2 = _ep(T0 + 20 * HOUR, T0 + 26 * HOUR, sample_count=72, residual_mean=2.0, share_beyond_k=0.8,
             clean_band={"median": 1.0, "scale": 0.3})
    p3 = _ep(T0 + 44 * HOUR, T0 + 46 * HOUR, sample_count=24, residual_mean=None, share_beyond_k=1.0,
             clean_band={"median": None, "scale": 0.1})
    before = copy.deepcopy([p1, p2, p3])
    (ep,) = join_day_cycle([p1, p2, p3])
    ev = ep.evidence
    assert ev["residual_mean"] == pytest.approx((3.0 * 48 + 2.0 * 72) / 120)
    assert ev["share_beyond_k"] == pytest.approx((0.9 * 48 + 0.8 * 72 + 1.0 * 24) / 144)
    assert ev["clean_band"]["median"] == pytest.approx((0.5 * 48 + 1.0 * 72) / 120)
    assert ev["clean_band"]["scale"] == pytest.approx((0.2 * 48 + 0.3 * 72 + 0.1 * 24) / 144)
    assert ev["sample_count"] == 144
    assert ev["duration_hours"] == pytest.approx(46.0)
    assert ev["active_hours"] == pytest.approx(4.0 + 6.0 + 2.0)
    assert ev["pieces"] == 3
    assert (ev["verdict"], ev["k"], ev["window_minutes"]) == ("pair", 3.0, 60.0)
    assert (ep.onset, ep.detected, ep.end, ep.ongoing) == (p1.onset, p1.detected, p3.end, False)
    assert_json_value(ev)
    assert [p1, p2, p3] == before
    # None everywhere, or weights summing to 0: the mean is None.
    q1 = _ep(T0, T0 + HOUR, sample_count=0, residual_mean=1.0, share_beyond_k=None)
    q2 = _ep(T0 + 2 * HOUR, T0 + 3 * HOUR, sample_count=0, residual_mean=2.0, share_beyond_k=None)
    (q,) = join_day_cycle([q1, q2])
    assert q.evidence["residual_mean"] is None and q.evidence["share_beyond_k"] is None
    # An ongoing last piece: the joined episode is ongoing, its duration runs to the piece's own.
    (open_ep,) = join_day_cycle([p1, _ep(T0 + 20 * HOUR, None, duration_hours=10.0)])
    assert open_ep.ongoing is True and open_ep.end is None
    assert open_ep.evidence["duration_hours"] == pytest.approx(30.0)


def test_pieces_of_another_band_or_another_shadow_only_are_not_joined() -> None:
    a = _ep(T0, T0 + 4 * HOUR, season="winter", calibration="season")
    def near(**kw: Any) -> Episode:
        ev = {"season": "winter", "calibration": "season"}
        shadow = kw.pop("shadow_only", False)
        ev.update(kw)
        ev = {key: v for key, v in ev.items() if v is not _DROP}
        return _ep(T0 + 20 * HOUR, T0 + 24 * HOUR, shadow_only=shadow, **ev)

    same = near()
    assert len(join_day_cycle([a, same])) == 1
    for other in (
        near(k=3.5),
        near(window_minutes=180.0),
        near(season="spring"),
        near(calibration="pooled"),
        near(calibration=_DROP),
        near(shadow_only=True),
    ):
        out = join_day_cycle([a, other])
        assert len(out) == 2 and out[0] is a and out[1] is other, other.evidence


# --------------------------------------------------------------------------- #
# across runs
# --------------------------------------------------------------------------- #


def test_the_three_pair_kinds_continue_their_stored_episode_for_one_cycle() -> None:
    for kind in PAIR_KINDS:
        assert kind.__dict__.get("continues_episodes", kind.continues_episodes) is True, kind
        assert kind.continues_episodes is True
        assert kind.episode_gap_hours == 24.0
        assert kind.lookback_hours == 6.0
    assert site_context.detects_with_context(AirCanopyPairCheck()) is True
    assert site_context.detects_with_context(PsychrometricPairCheck()) is False
    assert site_context.detects_with_context(RedundantPairCheck()) is False


def test_continued_from_moves_the_onset_and_grows_the_duration() -> None:
    det = AirCanopyPairCheck()
    ep = _ep(T0 + 20 * HOUR, T0 + 26 * HOUR, residual_mean=2.0, pieces=2, active_hours=5.0)
    before = copy.deepcopy(ep)
    moved = det.continued_from(ep, T0)
    assert moved.onset == T0
    assert moved.evidence["duration_hours"] == pytest.approx(26.0)
    assert {k: v for k, v in moved.evidence.items() if k != "duration_hours"} == {
        k: v for k, v in ep.evidence.items() if k != "duration_hours"
    }
    assert (moved.end, moved.detected, moved.ongoing) == (ep.end, ep.detected, ep.ongoing)
    assert ep == before
    assert det.continued_from(ep, ep.onset) is ep
    assert det.continued_from(ep, ep.onset + HOUR) is ep
