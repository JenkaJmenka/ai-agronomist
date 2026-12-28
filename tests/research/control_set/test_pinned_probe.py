"""Tests of the rule D25 probe (ADR-101 section 11.9.2, 11.9.3; T-PIN-1).

No tenant file. Every frame lies on a 5-minute index and is built by a closed
formula: a healthy reading ``70.0 + 0.5 * (i % 4)`` (its smallest step is 0.5,
exact in binary), set to ``100.0`` (the limit of relative humidity) on the
stretches a test names. Case ids are the test's own (``R7x``); no test asserts a
score, a verdict or a count for a case of the real set.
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

from tests.research.control_set import pinned_probe as pp
from tests.research.control_set import schema, score

CH = "humidity"
LEVEL = 100.0
STEP = 0.5
START = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)      # a Monday: week 0 of every frame starts here
TARGET, STEP2 = "R71", "R74"


def T(day: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    return START + dt.timedelta(days=day, hours=hour, minutes=minute)


def frame(days: int, *, at=(), off=(), missing=(), at_value: float = LEVEL) -> pd.DataFrame:
    """``days`` days at 5 minutes: healthy, ``at_value`` on each closed span of ``at``, healthy again on each span of
    ``off``, and no row on each span of ``missing``."""
    idx = pd.date_range(START, periods=days * 288, freq="5min", tz="UTC")
    values = 70.0 + 0.5 * (np.arange(idx.size) % 4)
    for a, b in at:
        values[(idx >= a) & (idx <= b)] = at_value
    for a, b in off:
        inside = (idx >= a) & (idx <= b)
        values[inside] = 70.0 + 0.5 * (np.flatnonzero(inside) % 4)
    keep = np.ones(idx.size, dtype=bool)
    for a, b in missing:
        keep &= ~((idx >= a) & (idx <= b))
    return pd.DataFrame({CH: values[keep]}, index=idx[keep])


def analyse(f: pd.DataFrame, weeks, **kw) -> dict[str, Any]:
    return pp.analyse(f, channel=CH, level=LEVEL, side="upper", week_starts=[T(7 * w) for w in weeks],
                      file_start=f.index[0], file_end=f.index[-1], **kw)


def nights(days) -> list[tuple[dt.datetime, dt.datetime]]:
    """00:00 to 03:00 of each day: a healthy nightly stay of exactly 3 h."""
    return [(T(d, 0), T(d, 3)) for d in days]


def case(cid: str, lo: dt.datetime, hi: dt.datetime, *, episodes: str = "1", channels=(CH,), kind: str = "real",
         tol=(6, 1)) -> dict[str, Any]:
    return {"id": cid, "kind": kind, "type": "stuck_fault",
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": ["*"], "period": {"start": lo.isoformat(), "end": hi.isoformat()},
                         "tolerance_start_hours": tol[0], "tolerance_end_hours": tol[1]}}


def stored(source: str, lo: dt.datetime, hi: dt.datetime, channels=(CH,), mode=None) -> dict[str, Any]:
    return {"channels": list(channels), "start": lo.isoformat(), "end": hi.isoformat(), "sources": [source],
            "table": "anomaly_episodes", "mode": mode, "ongoing": False}


def report(raw, cases, **kw) -> dict[str, Any]:
    return pp.build_report(raw, cases, schema.load_types(), set_version=0, cases_sha256="test", commit="test",
                           target_id=TARGET, step2_id=STEP2, **kw)


def starts(raw) -> list[dt.datetime]:
    return [score._ts(e["start"]) for e in raw["episodes"]]


# ---------------------------------------------------------------------------
# rule D25
# ---------------------------------------------------------------------------


def test_at_the_limit_is_one_step_short_or_beyond_and_nothing_else() -> None:
    got = pp.at_the_limit([101.0, 100.0, 99.5, 99.25, 99.0, 70.0, np.nan], LEVEL, "upper", STEP)
    assert got.tolist() == [True, True, True, False, False, False, False]
    low = pp.at_the_limit([-1.0, 0.0, 0.5, 0.75, np.nan], 0.0, "lower", STEP)
    assert low.tolist() == [True, True, True, False, False]
    with pytest.raises(ValueError):
        pp.at_the_limit([100.0], LEVEL, "sideways", STEP)

    # through the rule: beyond the limit (101) and one step short (99.5) count, 99 does not
    f = frame(14, at=[(T(8, 0), T(8, 1, 55))], at_value=101.0)
    f.loc[(f.index >= T(8, 2)) & (f.index <= T(8, 3, 55)), CH] = 99.5
    f.loc[(f.index >= T(8, 4)) & (f.index <= T(8, 5, 55)), CH] = 99.0
    raw = analyse(f, [0])
    assert raw["step"] == STEP
    assert [w["at_limit_samples"] for w in raw["weeks"]] == [0, 48]
    assert raw["weeks"][1]["longest_stay_minutes"] == 235


def test_cap_is_the_longest_clean_stay_each_week_by_itself() -> None:
    crossing = (T(6, 20), T(7, 4))           # Sunday 20:00 to Monday 04:00: 8 h, cut by the week boundary
    f = frame(21, at=[crossing, (T(9, 10), T(9, 15)), (T(15, 0), T(15, 6))])
    raw = analyse(f, [0, 1])
    assert raw["usable"] is True
    assert raw["cap_source"] == pp.CLEAN_WEEKS
    assert raw["cap_hours"] == 5.0           # the 5 h stay of week 1, not the 8 h that crosses into it
    assert raw["clean_weeks_with_a_stay"] == 2
    assert [w["longest_stay_minutes"] for w in raw["weeks"]] == [235, 300, 360]
    # over the whole file the crossing stay is one stay of 8 h: an episode that starts in a calibration week
    assert starts(raw) == [T(6, 20), T(15, 0)]
    assert [f["starts_in_calibration_week"] for f in raw["episode_facts"]] == [True, False]


def test_without_a_clean_stay_the_cap_is_the_exact_gate() -> None:
    from src.config import STUCK_WALLCLOCK_MIN_HOURS

    gate = float(STUCK_WALLCLOCK_MIN_HOURS)
    short = (T(15, 0), T(15, 0) + dt.timedelta(hours=gate / 2))
    long = (T(17, 0), T(17, 0) + dt.timedelta(hours=gate + 1))
    raw = analyse(frame(21, at=[short, long]), [0, 1])
    assert raw["clean_weeks_with_a_stay"] == 0
    assert raw["cap_source"] == pp.EXACT_GATE
    assert raw["cap_hours"] == gate
    assert raw["usable"] is True
    assert raw["cap_below_exact_gate"] is False
    assert starts(raw) == [T(17, 0)]


def test_a_clean_week_at_the_limit_from_end_to_end_is_not_usable() -> None:
    f = frame(14, at=[(T(0), T(7) - dt.timedelta(minutes=5))])
    f.loc[f.index < T(7), CH] = np.where(np.arange(int((f.index < T(7)).sum())) % 2, 99.5, 100.0)
    raw = analyse(f, [0, 1])
    assert raw["step"] == STEP
    assert raw["usable"] is False
    assert raw["not_usable_reason"] == pp.CAP_FILLS_A_WEEK
    assert raw["episodes"] == []

    # the same week with its first sample off the limit can be measured
    f2 = f.copy()
    f2.iloc[0, 0] = 70.0
    raw2 = analyse(f2, [0, 1])
    assert raw2["usable"] is True and raw2["not_usable_reason"] is None

    # a channel without a step is not usable either, with its own reason
    flat = pd.DataFrame({CH: np.full(14 * 288, 80.0)}, index=pd.date_range(START, periods=14 * 288, freq="5min",
                                                                            tz="UTC"))
    raw3 = analyse(flat, [0, 1])
    assert raw3["usable"] is False and raw3["not_usable_reason"] == pp.NO_STEP and raw3["episodes"] == []


def test_a_month_at_the_limit_with_short_excursions_is_one_episode_and_healthy_nights_are_none() -> None:
    month = (T(28, 12), T(58, 12))           # thirty days at the limit
    excursions = [(T(30, 8), T(30, 8)), (T(35, 14, 5), T(35, 14, 5)), (T(40, 1), T(40, 1)),
                  (T(45, 10), T(45, 10, 25))]  # three single samples and one stretch of 30 minutes off the limit
    f = frame(70, at=[*nights(range(0, 28)), month, *nights(range(59, 70))], off=excursions)
    raw = analyse(f, [0, 1, 2])
    assert raw["cap_hours"] == 3.0
    assert len(raw["episodes"]) == 1
    only = raw["episodes"][0]
    assert score._ts(only["start"]) == T(28, 12)
    assert score._ts(only["end"]) == T(58, 12)
    assert only["channels"] == [CH] and only["sources"] == [pp.SOURCE]


def _pairs(runs) -> list[tuple[dt.datetime, dt.datetime]]:
    return [(a.to_pydatetime(), b.to_pydatetime()) for a, b in runs]


def test_a_dip_shorter_than_the_cap_does_not_end_the_stay_and_one_as_long_as_the_cap_does() -> None:
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES

    five = dt.timedelta(minutes=5)
    cap = dt.timedelta(hours=3)
    first_end = T(0, 2)
    for how in ("off", "missing"):
        # rule D25a with a cap of 3 h: the next at-limit sample 5 minutes less than the cap away joins, the cap away
        # does not (merge_runs: less than the gap is one run)
        closer = frame(1, at=[(T(0), T(0, 10))], **{how: [(first_end + five, first_end + cap - 2 * five)]})
        apart = frame(1, at=[(T(0), T(0, 10))], **{how: [(first_end + five, first_end + cap - five)]})
        assert _pairs(pp.stays(closer[CH], LEVEL, "upper", STEP, pd.Timedelta(cap))) == [(T(0), T(0, 10))], how
        assert _pairs(pp.stays(apart[CH], LEVEL, "upper", STEP, pd.Timedelta(cap))) == [
            (T(0), first_end), (first_end + cap, T(0, 10))], how
        # the unbroken runs split both (the dip is longer than the site gap)
        assert len(pp.unbroken_runs(closer[CH], LEVEL, "upper", STEP)) == 2, how

    gap = dt.timedelta(minutes=SITE_DETECTOR_EPISODE_GAP_MINUTES)
    short_cap = pd.Timedelta(gap / 2)
    for how in ("off", "missing"):
        apart = frame(1, at=[(T(0), T(0, 4))], **{how: [(first_end + five, first_end + gap - five)]})
        closer = frame(1, at=[(T(0), T(0, 4))], **{how: [(first_end + five, first_end + gap - 2 * five)]})
        two = pp.unbroken_runs(apart[CH], LEVEL, "upper", STEP)
        one = pp.unbroken_runs(closer[CH], LEVEL, "upper", STEP)
        assert _pairs(two) == [(T(0), first_end), (first_end + gap, T(0, 4))], how
        assert _pairs(one) == [(T(0), T(0, 4))], how
        # a cap shorter than the site gap changes nothing against the unbroken runs
        assert pp.stays(apart[CH], LEVEL, "upper", STEP, short_cap) == two, how
        assert pp.stays(closer[CH], LEVEL, "upper", STEP, short_cap) == one, how


MONTH = (T(28, 12), T(58, 12))                                   # thirty days at the limit
MONTH_OFF = [(T(32, 8), T(32, 9, 55)), (T(40, 8), T(40, 12, 55))]  # two hours and five hours off the limit
MONTH_MISSING = [(T(48, 8), T(48, 10, 55))]                       # three hours without a row


def _gate() -> dt.timedelta:
    from src.config import STUCK_WALLCLOCK_MIN_HOURS

    return dt.timedelta(hours=float(STUCK_WALLCLOCK_MIN_HOURS))


def _month(extra_off=()) -> pd.DataFrame:
    """Weeks 0 to 3 healthy (no at-limit sample: the cap is the exact gate), then :data:`MONTH` with its dips."""
    return frame(70, at=[MONTH], off=[*MONTH_OFF, *extra_off], missing=MONTH_MISSING)


def test_a_month_with_dips_of_hours_is_one_episode_under_d25a_and_pieces_at_the_site_gap() -> None:
    raw = analyse(_month(), [0, 1, 2])
    assert raw["usable"] is True and raw["cap_source"] == pp.EXACT_GATE
    assert raw["cap"] == pd.Timedelta(_gate()) and raw["merge_gap"] == pd.Timedelta(_gate())
    assert len(raw["episodes"]) == 1
    only = raw["episodes"][0]
    assert (score._ts(only["start"]), score._ts(only["end"])) == MONTH
    # rule D25 would cut the month at each of the three dips
    assert [(score._ts(e["start"]), score._ts(e["end"])) for e in raw["episodes_at_site_gap"]] == [
        (T(28, 12), T(32, 7, 55)), (T(32, 10), T(40, 7, 55)), (T(40, 13), T(48, 7, 55)), (T(48, 11), T(58, 12))]
    assert len(raw["runs"]) == 4
    assert raw["episode_facts"][0]["joined_gaps"] == {pp.OFF_LIMIT: 2, pp.MISSING: 1}
    # 8641 samples in the month, 36 rows missing, 84 off the limit: floor(100 * 8521 / 8605)
    assert raw["episode_facts"][0]["at_limit_percent"] == 99

    # one more dip in which consecutive at-limit samples are exactly the cap apart ends the stay
    a = T(52, 8)
    split = analyse(_month(extra_off=[(a + dt.timedelta(minutes=5), a + _gate() - dt.timedelta(minutes=5))]),
                    [0, 1, 2])
    assert split["cap"] == raw["cap"]
    assert [(score._ts(e["start"]), score._ts(e["end"])) for e in split["episodes"]] == [
        (T(28, 12), a), (a + _gate(), T(58, 12))]
    assert [f["joined_gaps"] for f in split["episode_facts"]] == [{pp.OFF_LIMIT: 2, pp.MISSING: 1},
                                                                  {pp.OFF_LIMIT: 0, pp.MISSING: 0}]


def _two_runs_a_night(second_start_hour: int) -> pd.DataFrame:
    """Weeks 0 and 1: each night at the limit 00:00 to 04:00 and again for 4 h from ``second_start_hour``;
    a day at the limit on day 15."""
    first = [(T(d, 0), T(d, 4)) for d in range(14)]
    second = [(T(d, second_start_hour), T(d, second_start_hour + 4)) for d in range(14)]
    return frame(21, at=[*first, *second, (T(15, 0), T(16, 0))])


def test_the_cap_is_measured_on_unbroken_runs_and_clean_weeks_that_join_are_not_usable() -> None:
    raw = analyse(_two_runs_a_night(7), [0, 1])          # a dip of three hours between two runs of four
    assert raw["cap_hours"] == 4.0 and raw["cap_source"] == pp.CLEAN_WEEKS
    assert raw["usable"] is False
    assert raw["not_usable_reason"] == pp.CLEAN_STAYS_JOIN == "clean_stays_join"
    assert raw["episodes"] == [] and raw["episode_facts"] == []
    assert [score._ts(e["start"]) for e in raw["episodes_at_site_gap"]] == [T(15, 0)]

    wide = analyse(_two_runs_a_night(8), [0, 1])         # the two runs exactly four hours apart
    assert wide["cap_hours"] == 4.0 and wide["cap_source"] == pp.CLEAN_WEEKS
    assert wide["usable"] is True and wide["not_usable_reason"] is None
    calibration = [w for w in wide["weeks"] if w["in_calibration"]]
    assert len(calibration) == 2
    assert [w["stays_over_cap"] for w in calibration] == [0, 0]
    assert [w["longest_stay_minutes"] for w in calibration] == [240, 240]
    assert [w["stays_over_cap"] for w in wide["weeks"] if not w["in_calibration"]] == [1]
    assert starts(wide) == [T(15, 0)]


def test_two_touches_less_than_the_cap_apart_are_one_stay_longer_than_the_cap() -> None:
    # ADR-101 section 11.9.8, "an episode can be made of touches": pinned as the rule's known limit, not a bug
    gate = _gate()
    hour = dt.timedelta(hours=1)
    first, second = (T(15, 0), T(15, 1)), (T(15, 0) + gate, T(15, 1) + gate)   # inner gap: gate less one hour
    raw = analyse(frame(21, at=[first, second]), [0, 1])
    assert raw["cap_source"] == pp.EXACT_GATE and raw["cap"] == pd.Timedelta(gate) and raw["usable"] is True
    assert second[1] - first[0] > gate and second[0] - first[1] < gate
    assert [(score._ts(e["start"]), score._ts(e["end"])) for e in raw["episodes"]] == [(first[0], second[1])]
    assert raw["episodes_at_site_gap"] == []
    facts = raw["episode_facts"][0]
    assert facts["joined_gaps"] == {pp.OFF_LIMIT: 1, pp.MISSING: 0}
    samples = int((second[1] - first[0]) / dt.timedelta(minutes=5)) + 1
    at = 2 * (int(hour / dt.timedelta(minutes=5)) + 1)
    assert facts["at_limit_percent"] == (100 * at) // samples
    assert facts["at_limit_percent"] < 50


def test_a_stay_as_long_as_the_cap_is_no_episode_and_one_sample_longer_is() -> None:
    f = frame(21, at=[(T(2, 0), T(2, 3)), (T(9, 0), T(9, 3)), (T(16, 0), T(16, 3, 5))])
    raw = analyse(f, [0])
    assert raw["cap_hours"] == 3.0
    assert starts(raw) == [T(16, 0)]
    assert [w["stays_over_cap"] for w in raw["weeks"]] == [0, 0, 1]
    rep = report(raw, [case(TARGET, T(16, 0), T(16, 3, 5))])
    assert rep["cap_minutes"] == 180
    assert rep["cap_below_exact_gate"] is True


def test_gaps_are_split_into_off_limit_and_missing() -> None:
    f = frame(21, at=[(T(13, 20), T(13, 22)), (T(14, 0), T(15, 23, 55))],
              off=[(T(14, 6, 5), T(14, 6, 30)), (T(15, 0, 5), T(15, 8))],
              missing=[(T(14, 12, 5), T(14, 14))])
    raw = analyse(f, [0])
    rep = report(raw, [case(TARGET, T(14), T(16))])
    zero = {pp.OFF_LIMIT: 0, pp.MISSING: 0}
    assert rep["gaps_in_r01"] == {
        "under_60_min": {pp.OFF_LIMIT: 1, pp.MISSING: 0},       # 06:00 to 06:35
        "60_to_360_min": {pp.OFF_LIMIT: 0, pp.MISSING: 1},      # 12:00 to 14:05, no row
        "360_min_to_1_day": {pp.OFF_LIMIT: 1, pp.MISSING: 0},   # 00:00 to 08:05
        "over_1_day": zero,
    }
    # the window opens 6 h earlier: the gap from 22:00 to 00:00 joins it
    assert rep["gaps_in_r01_window"]["60_to_360_min"] == {pp.OFF_LIMIT: 1, pp.MISSING: 1}
    assert rep["gaps_in_r01_window"]["under_60_min"] == rep["gaps_in_r01"]["under_60_min"]


def test_each_verdict_word_is_reached_in_order() -> None:
    ok = {"result": score.PASS, "matched": 1}
    v = pp.verdict_of
    cases = [
        (dict(no_binding=True, usable=False, r01={"matched": 0}, normal_week=True, cases_lost=["X"]), pp.NO_BINDING),
        (dict(no_binding=False, usable=False, r01={"matched": 2}, normal_week=True, cases_lost=["X"]), pp.NOT_USABLE),
        (dict(no_binding=False, usable=True, r01={"result": score.FAIL, "matched": 0}, normal_week=True,
              cases_lost=["X"]), pp.MISSED),
        (dict(no_binding=False, usable=True, r01={"result": score.FAIL, "matched": 2}, normal_week=True,
              cases_lost=["X"]), pp.PIECES),
        (dict(no_binding=False, usable=True, r01={"result": score.FAIL, "matched": 1}, normal_week=True,
              cases_lost=["X"]), pp.LIMITS),
        (dict(no_binding=False, usable=True, r01=ok, normal_week=True, cases_lost=["X"]), pp.NORMAL_WEEK),
        (dict(no_binding=False, usable=True, r01=ok, normal_week=False, cases_lost=["X"]), pp.LOST_CASE),
        (dict(no_binding=False, usable=True, r01=ok, normal_week=False, cases_lost=[]), pp.GO),
    ]
    assert [v(**kw) for kw, _ in cases] == [word for _, word in cases]
    assert [word for _, word in cases] == list(pp.VERDICTS)


def _rich() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Clean weeks 0 and 1 rest 3 h each night (cap 3 h); days 14 to 18 at the limit (one rule episode);
    a 2 h stay at the limit on day 22; stored rows of the exact rule, stuck_tolerant and noise."""
    f = frame(28, at=[*nights(range(0, 14)), (T(14), T(18)), (T(22, 0), T(22, 2))])
    rows = [
        stored("stuck_fault", T(15, 0), T(15, 8)),                    # at the limit, longer than the cap
        stored("stuck_fault", T(22, 0), T(22, 2)),                    # at the limit, shorter than the cap
        stored("stuck_fault", T(23, 0), T(23, 8)),                    # at another level
        stored("stuck_fault", T(15, 0), T(15, 8), channels=("temperature",)),
        stored("stuck_tolerant", T(16, 0), T(16, 9), mode="shadow"),
        stored("stuck_tolerant", T(17, 23, 30), T(18, 4), mode="shadow"),
        stored("noise", T(14, 2), T(14, 6), channels=("measured_hd",)),
        stored("noise", T(14, 2), T(14, 6), channels=(CH,)),
    ]
    evidence = [
        {"channels": [CH], "start": T(16, 0).isoformat(), "end": T(16, 9).isoformat(), "frozen_level": 100.0,
         "dwell_width": 1.0},
        {"channels": [CH], "start": T(17, 23, 30).isoformat(), "end": T(18, 4).isoformat(), "frozen_level": 98.0,
         "dwell_width": 3.0},
    ]
    raw = analyse(f, [0, 1], stored=rows, stuck_rows=evidence)
    cases = [case(TARGET, T(14), T(18)), case(STEP2, T(22), T(22, 2), tol=(0.5, 1))]
    return raw, cases


def test_exact_rows_at_the_limit_longer_than_the_cap_are_always_covered() -> None:
    raw, cases = _rich()
    assert raw["cap_hours"] == 3.0 and starts(raw) == [T(14)]
    rep = report(raw, cases)
    assert rep["exact_rule"] == {
        "rows": 3,
        "at_limit": 2,
        "at_limit_in_r01": 1,
        "at_limit_covered": 1,
        "at_limit_not_covered": [{"week": 3, "length": "under_6_h"}],
        "not_at_limit_in_r01": 0,
    }
    assert rep["episodes"] == [{"week": 2, "length": "1_to_7_days", "reaches_file_end": False, "overlaps_r01": True,
                                "starts_in_calibration_week": False, "exact_rows_covered": 1,
                                "joined_gaps": {pp.OFF_LIMIT: 0, pp.MISSING: 0}, "at_limit_percent": 100}]
    assert [w["exact_at_limit_rows"] for w in rep["weeks"]] == [0, 0, 1, 1]
    # the step-2 case: its only exact match is the short freeze at the limit
    assert rep["r04"]["stuck_fault"] == [{"week": 3, "length": "under_6_h", "at_limit": True,
                                          "overlaps_r01_window": False, "starts_after_r04_start": False}]
    assert rep["r04"]["matched_today"]["matched"] == 1
    assert rep["r04"]["matched_without_at_limit_freezes"] == 0


def test_cases_lost_names_a_passing_case_that_the_rule_episodes_fail() -> None:
    f = frame(28, at=[*nights(range(0, 14)), (T(14), T(18))])
    raw = analyse(f, [0, 1])
    cases = [
        case(TARGET, T(14), T(18)),
        case("R72", T(15), T(16), episodes="0"),                              # passes today, fails with the rule
        case("R73", T(16), T(17), episodes="1+"),                             # fails today, passes with the rule
        case("R75", T(15), T(16), episodes="0", channels=("temperature",)),   # another channel: untouched
        case("G01", T(15), T(16), episodes="0", kind="generated"),            # scored on its own upload
    ]
    rep = report(raw, cases)
    assert rep["cases_lost"] == ["R72"]
    assert rep["cases_gained"] == [TARGET, "R73"]
    assert rep["windows"] == {TARGET: 1, "R72": 1, "R73": 1}
    assert rep["verdict"] == pp.NORMAL_WEEK
    without_r72 = report(raw, [c for c in cases if c["id"] != "R72"])
    assert without_r72["cases_lost"] == [] and without_r72["verdict"] == pp.GO


def test_report_is_counts_only() -> None:
    raw, cases = _rich()
    rep = report(raw, cases)
    pp.check_counts_only(rep)
    assert rep["verdict"] in pp.VERDICTS
    assert [p["level_word"] for p in rep["r01_other_pieces"]["stuck_tolerant"]] == ["at_limit", "near_limit"]
    assert [p["inside_rule_episode"] for p in rep["r01_other_pieces"]["stuck_tolerant"]] == [True, False]
    assert [p["at_stay_edge"] for p in rep["r01_other_pieces"]["stuck_tolerant"]] == [False, True]
    assert [p["channels"] for p in rep["r01_other_pieces"]["noise"]] == [[CH]]
    lines = pp.render_text(rep)
    assert lines[0].startswith("pinned probe: verdict=") and "rule=D25a " in lines[0]
    assert sum(line.startswith("episode ") for line in lines) == len(rep["episodes"]) == 1
    assert sum(line.startswith("exact_not_covered ") for line in lines) == 1
    assert sum(line.startswith("piece ") for line in lines) == 3
    assert sum(line.startswith("week ") for line in lines) == len(rep["weeks"])
    assert any(line.startswith("gaps ") for line in lines) and any(line.startswith("gaps_window ") for line in lines)
    assert any(line.startswith("r04 ") for line in lines)

    for key, value in (("step", raw["step"]), ("cap_hours", raw["cap_hours"]), ("start", raw["episodes"][0]["start"])):
        bad = copy.deepcopy(rep)
        bad[key] = value
        with pytest.raises(ValueError):
            pp.check_counts_only(bad)
    nested = copy.deepcopy(rep)
    nested["episodes"][0]["start"] = raw["episodes"][0]["start"]
    with pytest.raises(ValueError):
        pp.check_counts_only(nested)


def test_report_names_the_rule_and_remeasures_the_count_on_unbroken_runs() -> None:
    from src.config import SITE_DETECTOR_EPISODE_GAP_MINUTES

    raw = analyse(_month(), [0, 1, 2])
    rep = report(raw, [case(TARGET, *MONTH)])
    pp.check_counts_only(rep)
    assert rep["rule"] == pp.RULE == "D25a"
    assert rep["cap_minutes"] == int(_gate() / dt.timedelta(minutes=1))
    assert rep["merge_gap_minutes"] == max(SITE_DETECTOR_EPISODE_GAP_MINUTES, rep["cap_minutes"])
    # D25a joins the month; the count of D25 is re-measured on the unbroken runs
    assert rep["r01"]["matched"] == 1 and rep["stays_in_r01"] == 1 and rep["stays_over_cap_in_r01"] == 1
    assert rep["r01_matched_at_site_gap"] == 4
    assert rep["episodes_total_at_site_gap"] == 4
    assert rep["runs_in_r01"] == 4
    assert [(e["joined_gaps"], e["at_limit_percent"]) for e in rep["episodes"]] == [
        ({pp.OFF_LIMIT: 2, pp.MISSING: 1}, 99)]
    for key in ("merge_gap_minutes", "r01_matched_at_site_gap", "episodes_total_at_site_gap", "runs_in_r01"):
        assert type(rep[key]) is int, key
    lines = pp.render_text(rep)
    assert "rule=D25a " in lines[0] and "matched=1 " in lines[0] and "matched_at_site_gap=4 " in lines[0]
    assert f"merge_gap_minutes={rep['merge_gap_minutes']} " in lines[0]
    assert [line for line in lines if line.startswith("episode ")][0].endswith(
        "joined_off_limit=2 joined_missing=1 at_limit_percent=99")

    # a cap shorter than the site gap: the merge gap is the site gap
    short = report(analyse(frame(21, at=[(T(d, 0), T(d, 0, 30)) for d in range(14)]), [0, 1]),
                   [case(TARGET, T(15), T(16))])
    assert short["cap_minutes"] == 30 and short["merge_gap_minutes"] == SITE_DETECTOR_EPISODE_GAP_MINUTES
    # clean weeks that join: the third reason reaches the report, the cap still gives the merge gap
    joined = report(analyse(_two_runs_a_night(7), [0, 1]), [case(TARGET, T(15), T(16))])
    assert joined["not_usable_reason"] == pp.CLEAN_STAYS_JOIN and joined["verdict"] == pp.NOT_USABLE
    assert joined["merge_gap_minutes"] == 240 and joined["episodes"] == []
    assert joined["episodes_total_at_site_gap"] == 1 and joined["r01_matched_at_site_gap"] == 1
    pp.check_counts_only(joined)


# ---------------------------------------------------------------------------
# the source mapping, the command and the upload
# ---------------------------------------------------------------------------


def test_the_new_source_maps_to_the_limit_type() -> None:
    types = schema.load_types(schema.TYPES_PATH)
    assert types["sources"][pp.SOURCE] == "pinned_at_limit"
    assert types["types"]["pinned_at_limit"] == {"name": "pinned_at_limit", "target": "stuck_at_physical_limit"}
    assert "stuck_at_physical_limit" in schema.TARGET_NAMES
    assert score.episode_types({"sources": [pp.SOURCE]}, types) == {"pinned_at_limit"}
    schema.load_cases()     # the committed set still validates against the committed types


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import episodes

    def no_upload(*args, **kwargs):
        raise AssertionError("the command uploaded although it was blocked")

    monkeypatch.setattr(episodes, "run_upload", no_upload)
    monkeypatch.delenv(pp.run.TENANT_ENV, raising=False)
    out = tmp_path / "out"
    assert pp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(pp.run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert pp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(pp.run.TENANT_ENV, str(stand_in))
    assert pp.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / pp.REPORT_FILE).exists()


def test_probe_through_the_upload_returns_a_verdict_word(monkeypatch, tmp_path, capsys) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    doc = schema.load_cases()
    cases = list(doc["cases"])
    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=pp.make_probe(cases))
    rep = pp.build_report(result["probe"], cases, schema.load_types(), set_version=doc["set_version"],
                          cases_sha256=schema.file_sha256(schema.CASES_PATH), commit="test")
    assert rep["verdict"] in pp.VERDICTS
    pp.check_counts_only(rep)

    # fixture A (12 days) stores no calibration week: handed its first Monday, the probe reads the frame through
    # the product loader and runs the rule (shape only, no count)
    monkeypatch.setattr(pp.stuck_probe, "_week_starts", lambda budget: [dt.datetime(2026, 12, 14,
                                                                                    tzinfo=dt.timezone.utc)])
    loaded = episodes.run_upload(FIXTURE_A, calibration=True, probe=pp.make_probe(cases))["probe"]
    assert loaded["channel"] is not None, "fixture A binds relative humidity in %"
    assert loaded["no_binding"] is False and loaded["calibration_weeks"] == [0]
    assert loaded["series"].size > 0
    rep2 = pp.build_report(loaded, cases, schema.load_types(), set_version=doc["set_version"],
                           cases_sha256="test", commit="test")
    assert rep2["verdict"] in pp.VERDICTS and rep2["verdict"] != pp.NO_BINDING
    pp.check_counts_only(rep2)

    # the command on the same result: one upload call with calibration and a probe, the report written outside
    calls: list[dict[str, Any]] = []

    def same_upload(path, **kwargs):
        calls.append({"path": str(path), **kwargs})
        return result

    monkeypatch.setattr(episodes, "run_upload", same_upload)
    monkeypatch.setenv(pp.run.TENANT_ENV, str(FIXTURE_A))
    assert pp.main(["--out-dir", str(tmp_path)]) == 0
    assert len(calls) == 1 and calls[0]["path"] == str(FIXTURE_A) and calls[0]["calibration"] is True
    assert callable(calls[0]["probe"])
    written = json.loads((tmp_path / pp.REPORT_FILE).read_text(encoding="utf-8"))
    assert written["verdict"] in pp.VERDICTS and written["rule"] == pp.RULE
    assert capsys.readouterr().out.startswith(f"pinned probe: verdict={written['verdict']} rule=D25a ")
