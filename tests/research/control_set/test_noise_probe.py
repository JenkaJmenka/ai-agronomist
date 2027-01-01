"""Tests for the noise probe: rule NC1 and its two arms (ADR-101 section 11.14; T-NC-1).

No tenant data. The rule tests use series on a 5-minute index built by a closed formula: a level, a daily
sine amplitude envelope and a jitter from a fixed arithmetic sequence (``((37 k) mod 11 - 5) / 5``), never a
random generator. The report tests use hand-built arm results (scored with ``score.score_cases``) and hand-built
detail files. One test starts a fresh interpreter for the switch; one uploads fixture A through the product
with the probe and asserts the shape of what it returns, never a count.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from tests.research.control_set import noise_probe as nc
from tests.research.control_set import run, schema, score

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
ORIGIN = dt.datetime(2026, 3, 2, tzinfo=dt.timezone.utc)      # a Monday
STEP = dt.timedelta(minutes=5)
PER_DAY = 288
PER_WEEK = 7 * PER_DAY
AMP = 0.05


def _product() -> dict[str, Any]:
    from src.config import SEQ_LEN, SITE_DETECTOR_EPISODE_GAP_MINUTES
    from src.models.noise_detector import NoiseDetector

    return {"window": int(SEQ_LEN), "gap_minutes": SITE_DETECTOR_EPISODE_GAP_MINUTES,
            "hp_cutoff": NoiseDetector.HP_CUTOFF}


def _min_weeks() -> int:
    from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS

    return int(SITE_DETECTOR_MIN_CLEAN_WEEKS)


def _jitter(k: np.ndarray, amp: float) -> np.ndarray:
    """A closed-form jitter: a daily amplitude envelope times a fixed arithmetic sequence taken mod 11."""
    return amp * (1.0 + 0.5 * np.sin(2.0 * np.pi * k / PER_DAY)) * ((((k * 37) % 11) - 5) / 5.0)


def _index(k: np.ndarray, start: dt.datetime = ORIGIN) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([start + int(i) * STEP for i in k])


def _week(w: int, amp_factor: float = 1.0) -> pd.Series:
    """Week ``w`` from ORIGIN: level 20, the jitter at ``AMP * amp_factor``."""
    k = np.arange(w * PER_WEEK, (w + 1) * PER_WEEK)
    return pd.Series(20.0 + _jitter(k, AMP * amp_factor), index=_index(k))


def _stat(series: pd.Series) -> pd.Series:
    return nc.window_statistic(series, **_product())


# ---------------------------------------------------------------------------
# the statistic and the window
# ---------------------------------------------------------------------------


def test_the_statistic_is_the_products_for_one_window() -> None:
    from src.models.noise_detector import calibrate_noise_baseline

    n = _product()["window"]
    k = np.arange(400)
    values = 18.0 + 3.0 * np.sin(2.0 * np.pi * k / PER_DAY) + _jitter(k, AMP)
    series = pd.Series(values, index=_index(k))
    stat = _stat(series)
    assert list(stat.index) == list(series.index[n - 1:])
    checked = 0
    for end in (n - 1, n, 57, 123, 250, 399):
        window = values[end - n + 1:end + 1]
        expected = calibrate_noise_baseline([window.reshape(-1, 1)], ["x"])["x"]
        got = float(stat.loc[series.index[end]])
        assert expected > 0.0
        assert got == pytest.approx(expected, rel=1e-9), end
        checked += 1
    assert checked == 6


def test_a_window_with_a_step_as_long_as_the_site_gap_has_no_statistic() -> None:
    p = _product()
    n, gap = p["window"], dt.timedelta(minutes=p["gap_minutes"])

    def with_hole(step: dt.timedelta) -> pd.Series:
        before = [ORIGIN + i * STEP for i in range(100)]
        after = [before[-1] + step + i * STEP for i in range(100)]
        k = np.arange(200)
        return pd.Series(20.0 + _jitter(k, AMP), index=pd.DatetimeIndex(before + after))

    shorter = _stat(with_hole(gap - STEP))           # one sample shorter than the gap: every window is read
    assert len(shorter) == 200 - n + 1
    assert bool(np.isfinite(shorter.to_numpy()).all())

    series = with_hole(gap)                          # a step equal to the gap: every window holding it has none
    stat = _stat(series)
    h = 100                                          # the first sample after the hole
    finite = pd.Series(np.isfinite(stat.to_numpy()), index=stat.index)
    assert finite.loc[series.index[h - 1]]           # the last window before the hole
    for i in range(h, h + n - 1):
        assert not finite.loc[series.index[i]], i    # windows that hold the step
    assert finite.loc[series.index[h + n - 1]]       # back when N samples lie after the hole
    assert int((~finite).sum()) == n - 1


# ---------------------------------------------------------------------------
# the level
# ---------------------------------------------------------------------------


def test_the_level_is_the_median_and_the_largest_clean_statistic_and_a_clean_week_has_no_episode() -> None:
    hand = nc.calibrate_levels([np.array([1.0, 2.0, 3.0]), np.array([10.0, np.nan]), np.array([4.0, 5.0]),
                                np.array([6.0])], min_weeks=4)
    assert hand["usable"] is True and hand["reason"] is None
    assert hand["baseline"] == 4.0                   # the median of 1..6 and 10 (the mean is 31/7)
    assert hand["ratio"] == 10.0 / 4.0
    assert (hand["weeks_with_windows"], hand["clean_windows"]) == (4, 7)

    weeks = [_week(w, f) for w, f in enumerate((1.0, 1.15, 0.9, 1.05, 1.2))]
    stats = [_stat(w) for w in weeks]
    levels = nc.calibrate_levels(stats, min_weeks=_min_weeks())
    pooled = np.concatenate([s.to_numpy()[np.isfinite(s.to_numpy())] for s in stats])
    assert levels["usable"] is True
    assert levels["baseline"] == float(np.median(pooled))
    assert levels["baseline"] != pytest.approx(float(np.mean(pooled)), rel=1e-6)
    assert levels["ratio"] == float(np.max(pooled)) / float(np.median(pooled))
    assert levels["clean_windows"] == pooled.size
    for w in weeks:                                  # in sample, no clean week has an episode
        assert nc.rule_episodes(w, levels, **_product()) == []


def test_a_statistic_equal_to_the_level_is_no_alert_and_the_next_float_above_is() -> None:
    series = _week(0)
    stat = _stat(series)
    values = stat.to_numpy()
    top = float(np.max(values))
    assert int(np.sum(values == top)) == 1
    baseline = float(np.median(values))
    at = stat.index[int(np.argmax(values))]

    equal = {"usable": True, "baseline": baseline, "ratio": top / baseline}
    assert nc.rule_episodes(series, equal, **_product()) == []

    below = {"usable": True, "baseline": baseline, "ratio": float(np.nextafter(top / baseline, -np.inf))}
    eps = nc.rule_episodes(series, below, **_product())
    assert len(eps) == 1
    assert eps[0]["first_alert"] == at and eps[0]["end"] == at


def test_a_channel_with_too_few_clean_weeks_or_a_flat_baseline_has_no_level() -> None:
    m = _min_weeks()
    none = nc.calibrate_levels([], min_weeks=m)
    assert (none["usable"], none["reason"]) == (False, nc.NO_WEEKS)

    few = nc.calibrate_levels([_stat(_week(w)) for w in range(m - 1)], min_weeks=m)
    assert (few["usable"], few["reason"], few["weeks_with_windows"]) == (False, nc.FEW_WEEKS, m - 1)
    short = _week(m - 1).iloc[:10]                   # a week with fewer samples than one window
    few2 = nc.calibrate_levels([_stat(_week(w)) for w in range(m - 1)] + [_stat(short)], min_weeks=m)
    assert (few2["usable"], few2["reason"], few2["weeks_with_windows"]) == (False, nc.FEW_WEEKS, m - 1)

    flat_weeks = [pd.Series(0.0, index=_index(np.arange(w * PER_WEEK, (w + 1) * PER_WEEK))) for w in range(m)]
    flat = nc.calibrate_levels([_stat(w) for w in flat_weeks], min_weeks=m)
    assert (flat["usable"], flat["reason"], flat["baseline"]) == (False, nc.FLAT_BASELINE, 0.0)

    # without a usable level the rule is silent, even on a week it would flag
    rough = _week(m, 6.0)
    for levels in (none, few, few2, flat):
        assert nc.rule_episodes(rough, levels, **_product()) == []
    frame = pd.DataFrame({"air": pd.concat([_week(w) for w in range(m)] + [rough])})
    kwargs = {"channel": "air", "quantity": "air_temperature", "file_start": frame.index[0],
              "file_end": frame.index[-1], "min_weeks": m, **_product()}
    raw = nc.analyse_channel(frame, week_starts=[], **kwargs)
    assert (raw["usable"], raw["reason"], raw["episodes"], raw["folds"]) == (False, nc.NO_WEEKS, [], [])
    raw = nc.analyse_channel(frame, week_starts=[ORIGIN + w * nc.WEEK for w in range(m - 1)], **kwargs)
    assert (raw["usable"], raw["reason"], raw["episodes"]) == (False, nc.FEW_WEEKS, [])


# ---------------------------------------------------------------------------
# episodes and folds
# ---------------------------------------------------------------------------


def _clean_levels() -> dict[str, Any]:
    return nc.calibrate_levels([_stat(_week(w, f)) for w, f in enumerate((1.0, 1.1, 0.95, 1.05))],
                               min_weeks=_min_weeks())


def test_an_episode_starts_at_the_first_sample_of_the_first_alerting_window_and_alerts_within_the_site_gap_are_one() -> None:
    p = _product()
    n = p["window"]
    levels = _clean_levels()
    assert levels["usable"]
    gap_steps = int(p["gap_minutes"] // 5)           # 12 samples of 5 minutes

    def spiked(*positions: int) -> pd.Series:
        s = _week(5)
        values = s.to_numpy().copy()
        for pos in positions:
            values[pos] += 5.0
        return pd.Series(values, index=s.index)

    a = 500
    # alerts of the second spike start (gap_steps - 1) steps after the first run ends: 55 minutes, one episode
    b = a + n + gap_steps - 2
    s = spiked(a, b)
    eps = nc.rule_episodes(s, levels, **p)
    assert len(eps) == 1
    assert eps[0]["start"] == s.index[a - n + 1]     # the first sample of the first alerting window
    assert eps[0]["first_alert"] == s.index[a]
    assert eps[0]["end"] == s.index[b + n - 1]
    assert eps[0]["ongoing"] is False

    # one step later the alerts are exactly the site gap apart: two episodes
    s = spiked(a, b + 1)
    eps = nc.rule_episodes(s, levels, **p)
    assert [(e["start"], e["first_alert"], e["end"]) for e in eps] == [
        (s.index[a - n + 1], s.index[a], s.index[a + n - 1]),
        (s.index[b + 1 - n + 1], s.index[b + 1], s.index[b + 1 + n - 1]),
    ]

    # an episode that runs to the channel's last sample is ongoing
    last = len(s) - 1
    eps = nc.rule_episodes(spiked(last - 3), levels, **p)
    assert len(eps) == 1 and eps[0]["ongoing"] is True and eps[0]["end"] == s.index[last]


def test_the_fold_level_comes_from_the_other_weeks_only() -> None:
    p = _product()
    m = _min_weeks()
    weeks = [_week(w) for w in range(m)] + [_week(m, 3.0)]        # the last clean week is rougher
    levels = nc.calibrate_levels([_stat(w) for w in weeks], min_weeks=m)
    assert levels["usable"]
    assert nc.rule_episodes(weeks[-1], levels, **p) == []         # in sample: 0 by the rule's form
    folds = nc.fold_counts(weeks, min_weeks=m, **p)
    assert folds[:m] == [0] * m
    assert isinstance(folds[m], int) and folds[m] > 0             # out of fold: the calm weeks' level flags it
    # with only min_weeks clean weeks the others never give a level
    assert nc.fold_counts(weeks[:m], min_weeks=m, **p) == [None] * m


def test_jitter_added_after_the_clean_weeks_is_an_episode_and_a_slow_ramp_is_not() -> None:
    p = _product()
    m = _min_weeks()
    factors = (1.0, 1.1, 0.95, 1.05, 1.0)
    clean = [_week(w, f) for w, f in enumerate(factors)]
    nw = len(clean)
    # week nw: a slow ramp on calm jitter, then the level stays where the ramp ended
    k = np.arange(nw * PER_WEEK, (nw + 2) * PER_WEEK)
    ramp = 0.005 * np.clip(k - nw * PER_WEEK, 0, PER_WEEK)
    values = 20.0 + _jitter(k, AMP) + ramp
    # week nw + 1: six hours of four times the jitter on day 2
    burst_lo = (nw + 1) * PER_WEEK + 2 * PER_DAY
    burst = (k >= burst_lo) & (k < burst_lo + 72)
    values = np.where(burst, 20.0 + ramp + _jitter(k, 4 * AMP), values)
    after = pd.Series(values, index=_index(k))
    frame = pd.DataFrame({"air": pd.concat(clean + [after])})

    raw = nc.analyse_channel(frame, channel="air", quantity="air_temperature",
                             week_starts=[ORIGIN + w * nc.WEEK for w in range(nw)], file_start=frame.index[0],
                             file_end=frame.index[-1], min_weeks=m, **p)
    assert raw["usable"] is True and raw["reason"] is None
    assert raw["calibration_weeks"] == list(range(nw))
    assert len(raw["folds"]) == nw and all(isinstance(f["fold"], int) for f in raw["folds"])
    eps = raw["episodes"]
    assert len(eps) >= 1
    lo, hi = _index(np.array([burst_lo]))[0], _index(np.array([burst_lo + 71]))[0]
    ramp_week = (ORIGIN + nw * nc.WEEK, ORIGIN + (nw + 1) * nc.WEEK)
    for e in eps:
        start, end = pd.Timestamp(e["start"]), pd.Timestamp(e["end"])
        assert start <= hi and end >= lo, e                       # every episode lies on the burst
        assert not (start < ramp_week[1] and end >= ramp_week[0]), e


# ---------------------------------------------------------------------------
# channels
# ---------------------------------------------------------------------------


def test_channels_are_chosen_by_role_and_quantity_never_by_key() -> None:
    from src.models.site_detection.contracts import ChannelBinding

    def b(key: str, role: str, quantity: str, status: str = "measured") -> ChannelBinding:
        return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit="", location="", status=status)

    bindings = [
        b("zq_7", "indoor_sensor", "relative_humidity"),
        b("temperature", "exogenous_weather", "air_temperature"),        # outdoor air temperature
        b("humidity", "actuator_state", "relative_humidity"),            # an actuator, not suspect
        b("ab_3", "indoor_sensor", "air_temperature", status="suspect"),
        b("mm_1", "indoor_sensor", "air_temperature", status="calibrating"),
        b("pp_9", "heating_circuit", "water_temperature"),
        b("co2", "indoor_sensor", "co2_concentration"),
    ]
    chosen = nc.choose_channels(bindings)
    assert [c.channel_key for c in chosen] == ["ab_3", "zq_7"]
    assert nc.choose_channels(list(reversed(bindings))) == chosen
    assert nc.CHANNELS == (("indoor_sensor", "air_temperature"), ("indoor_sensor", "relative_humidity"))


# ---------------------------------------------------------------------------
# the arm's episodes
# ---------------------------------------------------------------------------


def _ep(channel: str, start: str, end: str, sources: list[str], table: str = "anomaly_episodes") -> dict[str, Any]:
    return {"channels": [channel], "start": start, "end": end, "sources": sources, "table": table, "mode": None,
            "ongoing": False}


def _rule_raw(channel: str, spans: list[tuple[str, str]], *, usable: bool = True,
              folds: list[tuple[str, int, int | None]] = ()) -> dict[str, Any]:
    return {"channel": channel, "quantity": "air_temperature", "usable": usable,
            "reason": None if usable else nc.FEW_WEEKS, "calibration_weeks": [w for _, w, _ in folds],
            "clean_windows": 99, "baseline": 0.0123, "ratio": 2.5,
            "episodes": [{"start": s, "first_alert": s, "end": e, "ongoing": False} for s, e in spans],
            "folds": [{"start": s, "week": w, "fold": f} for s, w, f in folds]}


def _case(cid: str, kind: str, ctype: str, *, period: dict[str, str], episodes: str, gen: dict | None = None):
    return {"id": cid, "kind": kind, "type": ctype, "title": "Hand made case", "channels": ["air"],
            "period": dict(period),
            "expected": {"episodes": episodes, "channels": ["air"], "silent_channels": [], "count_types": ["*"],
                         "period": dict(period), "tolerance_start_hours": 1, "tolerance_end_hours": 1},
            "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
            "note": "", "chart_panels": None if kind == "generated" else [["air"]], "generated": gen}


R13_PERIOD = {"start": "2026-03-09T00:00:00+00:00", "end": "2026-03-16T00:00:00+00:00"}
G03_PERIOD = {"start": "2026-03-20T14:00:00+00:00", "end": "2026-03-20T18:00:00+00:00"}
CASES = [
    _case("R13", "real", "normal", period=R13_PERIOD, episodes="0"),
    _case("G03", "generated", "noise", period=G03_PERIOD, episodes="1+",
          gen={"family": "noise", "variant": "default", "week": 2, "day": 4}),
]
SPAN = ("2026-03-02T00:00:00+00:00", "2026-04-13T00:00:00+00:00")


def _write_cases(root: Path, cases=CASES) -> Path:
    doc = {"set_version": 7, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def test_the_arm_scores_the_stored_episodes_plus_the_rule_episodes(tmp_path, monkeypatch) -> None:
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    stored = [_ep("air", "2026-03-03T01:00:00+00:00", "2026-03-03T02:00:00+00:00", ["noise", "statistical"]),
              _ep("air", "2026-03-04T01:00:00+00:00", "2026-03-04T09:00:00+00:00", ["stuck_tolerant"],
                  table="site_detector_episodes")]
    rule = [_rule_raw("air", [("2026-03-20T15:00:00+00:00", "2026-03-20T16:00:00+00:00")]),
            _rule_raw("hum", [("2026-03-22T15:00:00+00:00", "2026-03-22T16:00:00+00:00")], usable=True)]
    assert nc.typed_noise_left(stored) == 1
    assert nc.scored_episodes(stored, rule, rule=False) == stored
    scored = nc.scored_episodes(stored, rule, rule=True)
    assert scored[:2] == stored
    assert scored[2:] == [
        {"channels": ["air"], "start": "2026-03-20T15:00:00+00:00", "end": "2026-03-20T16:00:00+00:00",
         "sources": ["noise"], "table": episodes.TABLE_SITE, "mode": "shadow", "ongoing": False},
        {"channels": ["hum"], "start": "2026-03-22T15:00:00+00:00", "end": "2026-03-22T16:00:00+00:00",
         "sources": ["noise"], "table": episodes.TABLE_SITE, "mode": "shadow", "ongoing": False},
    ]

    # through the arm's own steps, with the uploads replaced: G03 is matched only by the NC1 episode
    cases_path = _write_cases(tmp_path / "set")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("ts;air\n1;2\n", encoding="utf-8")
    calls: list[dict[str, Any]] = []

    def upload(kind: str):
        def fake(_source, **kwargs):
            calls.append({"kind": kind, **kwargs})
            meta = {"file_start": SPAN[0], "file_end": SPAN[1], "raw_rows": 3, "calibration": []}
            return {"episodes": copy.deepcopy(stored), "meta": meta,
                    "probe": {"channels": copy.deepcopy(rule), "labelled": [], "labels_complete": True}}
        return fake

    monkeypatch.setattr(corpus, "read_raw_csv", lambda path: pd.DataFrame({"air": [1.0]}))
    monkeypatch.setattr(corpus, "channel_columns", lambda frame: {"air": "air"})
    monkeypatch.setattr(generated, "build_generated", lambda frame, cases, seed: (frame, {
        "G03": {"samples": 5, "clipped": 0, "weakened": False, "not_injected": False}}))
    monkeypatch.setattr(episodes, "run_upload", upload("real"))
    monkeypatch.setattr(episodes, "run_upload_frame", upload("generated"))

    by_arm = {}
    for arm in nc.ARMS:
        result, detail = nc.run_noise_arm(tenant, cases_path=cases_path, arm=arm)
        by_arm[arm] = ({c["id"]: c for c in result["cases"]}, result, detail)
    today, arm_r = by_arm["today"][0], by_arm["clean_weeks"][0]
    assert (today["G03"]["result"], today["G03"]["matched"]) == ("fail", 0)
    assert (arm_r["G03"]["result"], arm_r["G03"]["matched_by_source"]) == ("pass", {"noise": 1})
    assert by_arm["clean_weeks"][1]["meta"]["typed_noise_left"] == 2          # both uploads' stored noise rows
    assert by_arm["clean_weeks"][2]["generated"]["episodes"] == scored
    assert by_arm["today"][2]["generated"]["episodes"] == stored
    assert all(c["calibration"] is True for c in calls)
    probes = {(c["kind"], i // 2): callable(c.get("probe")) for i, c in enumerate(calls)}
    assert probes == {("real", 0): True, ("generated", 0): False, ("real", 1): True, ("generated", 1): True}


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def test_kept_dropped_and_new_are_by_overlap_on_the_channel() -> None:
    raw = _rule_raw("air", [("2026-03-03T10:00:00+00:00", "2026-03-03T12:00:00+00:00"),
                            ("2026-03-05T10:00:00+00:00", "2026-03-05T20:00:00+00:00")],
                    folds=[("2026-03-02T00:00:00+00:00", 0, 1), ("2026-03-09T00:00:00+00:00", 1, 0)])
    today = [
        _ep("air", "2026-03-03T12:00:00+00:00", "2026-03-03T13:00:00+00:00", ["noise"]),   # touches the end: kept
        _ep("air", "2026-03-11T01:00:00+00:00", "2026-03-11T02:00:00+00:00", ["noise"]),   # dropped
        _ep("hum", "2026-03-05T11:00:00+00:00", "2026-03-05T12:00:00+00:00", ["noise"]),   # another channel
        _ep("air", "2026-03-05T11:00:00+00:00", "2026-03-05T12:00:00+00:00", ["stuck_tolerant"]),
    ]
    entry = nc.channel_entry(raw, today)
    assert (entry["today_noise"], entry["kept"], entry["dropped"], entry["new"]) == (2, 1, 1, 1)
    assert entry["episodes"] == 2
    assert entry["lengths"] == {"under_6_h": 1, "6_h_to_1_day": 1, "1_to_7_days": 0, "over_7_days": 0}
    assert entry["clean_weeks"] == [{"week": 0, "fold": 1, "today_noise": 1}, {"week": 1, "fold": 0, "today_noise": 1}]
    assert entry["clean_fold_sum"] == 1 and isinstance(entry["budget_met"], bool)
    assert entry["calibration_weeks"] == [0, 1]

    not_usable = nc.channel_entry(_rule_raw("air", [], usable=False,
                                            folds=[("2026-03-02T00:00:00+00:00", 0, None)]), today)
    assert (not_usable["episodes"], not_usable["lengths"], not_usable["kept"], not_usable["dropped"]) == \
        (None, None, 0, 2)
    assert (not_usable["clean_fold_sum"], not_usable["budget_met"]) == (None, None)
    assert nc.channel_entry(raw, None)["today_noise"] is None


def _row(did: str, key: str, channels: list[str], start: str, end: str, label: str | None) -> dict[str, Any]:
    return {"detector_id": did, "binding_key": key, "channels": channels, "start": start, "end": end, "label": label}


D1 = ("2026-03-03T00:00:00+00:00", "2026-03-04T00:00:00+00:00")
D1_IN = ("2026-03-03T06:00:00+00:00", "2026-03-03T08:00:00+00:00")


def test_a_true_row_is_kept_only_by_a_row_of_the_same_kind_and_binding() -> None:
    today = [_row("stuck_tolerant", "b1", ["air"], *D1, "true"),
             _row("pair_air_canopy", "p1", ["air", "can"], *D1, "true"),
             _row("stuck_tolerant", "b2", ["hum"], *D1, "false")]
    others = [_row("stuck_tolerant", "b2", ["air"], *D1_IN, "true"),        # another binding
              _row("pair_air_canopy", "b1", ["air", "can"], *D1_IN, "true"),  # another kind
              _row("stuck_tolerant", "b1", ["air"], *D1_IN, None),           # no label
              _row("pair_air_canopy", "p1", ["air", "can"], "2026-03-05T00:00:00+00:00",
                   "2026-03-05T02:00:00+00:00", "false")]                     # same binding, no overlap
    assert nc.true_rows(today, others) == ({"stuck_tolerant": 0, "pair_air_canopy": 0},
                                           {"stuck_tolerant": 1, "pair_air_canopy": 1})
    same = others + [_row("stuck_tolerant", "b1", ["air"], D1[1], "2026-03-04T05:00:00+00:00", "unclear")]
    assert nc.true_rows(today, same) == ({"stuck_tolerant": 1, "pair_air_canopy": 0},
                                         {"stuck_tolerant": 0, "pair_air_canopy": 1})


def test_noise_rows_are_worded_by_the_labelled_row_over_them() -> None:
    ep = {"channels": ["air"], "start": D1_IN[0], "end": D1_IN[1], "sources": ["noise"]}
    hum_true = _row("stuck_tolerant", "h", ["hum"], *D1, "true")
    air_false = _row("stuck_tolerant", "a", ["air"], *D1, "false")
    air_unclear = _row("stuck_tolerant", "a", ["air"], *D1, "unclear")
    pair_true = _row("pair_air_canopy", "p", ["air", "can"], *D1, "true")
    later_true = _row("stuck_tolerant", "a", ["air"], "2026-03-06T00:00:00+00:00", "2026-03-07T00:00:00+00:00",
                      "true")
    unlabelled = _row("stuck_tolerant", "a", ["air"], *D1, None)
    assert nc.row_word(ep, [hum_true, air_false, air_unclear, pair_true]) == nc.UNDER_TRUE
    assert nc.row_word(ep, [hum_true, air_unclear, air_false]) == nc.UNDER_FALSE
    assert nc.row_word(ep, [hum_true, air_unclear, later_true]) == nc.UNDER_UNCLEAR
    assert nc.row_word(ep, [hum_true, later_true, unlabelled]) == nc.ALONE
    assert nc._words([ep, ep], [air_false]) == {"under_true": 0, "under_false": 2, "under_unclear": 0, "alone": 0}


def test_each_verdict_word_is_reached_in_order() -> None:
    ok = {"today": "ok", "clean_weeks": "ok"}
    go = {"statuses": ok, "same_inputs": True, "channels_real": [{"usable": False}, {"usable": True}],
          "labels": {"today": {"complete": True}, "clean_weeks": {"complete": True}},
          "true_lost": {"stuck_tolerant": 0, "pair_air_canopy": 0}, "cases_lost": [], "noise_missed": [],
          "cases_gained": ["R13"]}
    # the condition of each word after not_run; each word's input also meets every LATER condition, so the
    # order is what decides
    condition = {
        nc.NO_BINDING: {"channels_real": [{"usable": False}]},
        nc.NOT_COMPARABLE: {"labels": {"today": {"complete": False}, "clean_weeks": {"complete": True}}},
        nc.TRUE_LOST: {"true_lost": {"stuck_tolerant": 1, "pair_air_canopy": 0}},
        nc.LOST_CASE: {"cases_lost": ["R01"]},
        nc.NOISE_MISSED: {"noise_missed": ["G03"]},
        nc.NO_GAIN: {"cases_gained": ["R02"]},
    }
    steps = [(nc.NOT_RUN, {"statuses": {"today": "ok", "clean_weeks": "switch_incomplete"}}),
             (nc.NOT_RUN, {"same_inputs": False}),
             (nc.NOT_RUN, {"statuses": {"today": "error", "clean_weeks": "ok"}}),
             (nc.NO_BINDING, {"channels_real": []}),
             (nc.NOT_COMPARABLE, {"labels": {"today": {"complete": True}, "clean_weeks": {"complete": False}}}),
             (nc.TRUE_LOST, {"true_lost": {"stuck_tolerant": 0, "pair_air_canopy": 2}})]
    steps += list(condition.items())
    for word, change in steps:
        later = {}
        for w in nc.VERDICTS[nc.VERDICTS.index(word) + 1:]:
            later.update(condition.get(w, {}))
        args = {**go, **later, **change}
        assert nc.verdict_of(**args) == word, (word, args)
    assert nc.verdict_of(**go) == nc.GO
    assert {w for w, _ in steps} | {nc.GO} == set(nc.VERDICTS)


def _result(cases: list[dict], eps: dict[str, list[dict]], *, commit: str = "c1",
            typed_left: int = 0) -> dict[str, Any]:
    types = schema.load_types(TYPES_SOURCE)
    parts = [score.score_cases([c for c in cases if c["kind"] == k], eps[k], types, file_start=SPAN[0],
                               file_end=SPAN[1]) for k in (run.REAL, run.GENERATED)]
    view = {"detector_id": "stuck_tolerant", "channels": ["air"], "state": "shadow", "reason": None,
            "clean_weeks_used": 4, "weeks": [0, 1, 2, 3], "params_view": {"usable": True}}
    return {"set_version": 7, "cases_sha256": "sha", **run._merge([c["id"] for c in cases], parts),
            "meta": {"commit": commit, "tenant": {"sha256": "t"}, "window_samples": 20,
                     "typed_noise_left": typed_left,
                     "uploads": {run.REAL: {"calibration": [view]}, run.GENERATED: {"calibration": []}}}}


def _raws() -> dict[str, dict[str, Any]]:
    """A 'go' world: today a typed noise row fails R13 and matches G03; in the arm NC1 leaves R13 silent and
    matches G03; the true stuck row is kept by the same binding."""
    r13_noise = _ep("air", "2026-03-10T10:00:00+00:00", "2026-03-10T11:00:00+00:00", ["noise"])
    g03_noise = _ep("air", "2026-03-20T15:00:00+00:00", "2026-03-20T16:00:00+00:00", ["noise"])
    rule_real = [_rule_raw("air", [("2026-03-25T01:00:00+00:00", "2026-03-25T02:00:00+00:00")],
                           folds=[("2026-03-02T00:00:00+00:00", 0, 0), ("2026-03-09T00:00:00+00:00", 1, 0)])]
    rule_gen = [_rule_raw("air", [("2026-03-20T15:30:00+00:00", "2026-03-20T16:30:00+00:00")])]
    stuck = _row("stuck_tolerant", "b1", ["air"], "2026-03-25T00:00:00+00:00", "2026-03-25T06:00:00+00:00", "true")
    today_eps = {run.REAL: [r13_noise], run.GENERATED: [g03_noise]}
    arm_eps = {run.REAL: nc.scored_episodes([], rule_real, rule=True),
               run.GENERATED: nc.scored_episodes([], rule_gen, rule=True)}
    return {
        "today": {"status": "ok", "result": _result(CASES, today_eps),
                  "detail": {run.REAL: {"episodes": today_eps[run.REAL], "rule": None, "labelled": [stuck],
                                        "labels_complete": True},
                             run.GENERATED: {"episodes": today_eps[run.GENERATED], "rule": None, "labelled": None,
                                             "labels_complete": None}}},
        "clean_weeks": {"status": "ok", "result": _result(CASES, arm_eps),
                        "detail": {run.REAL: {"episodes": arm_eps[run.REAL], "rule": rule_real,
                                              "labelled": [dict(stuck)], "labels_complete": True},
                                   run.GENERATED: {"episodes": arm_eps[run.GENERATED], "rule": rule_gen,
                                                   "labelled": None, "labels_complete": None}}},
    }


def test_report_is_counts_only(tmp_path) -> None:
    cases_path = _write_cases(tmp_path / "set")
    report = nc.build_report(cases_path, _raws())
    nc.check_counts_only(report)
    assert report["verdict"] == nc.GO and report["rule"] == "NC1" and report["target"] == "R13"
    assert report["cases_gained"] == ["R13"] and report["cases_lost"] == [] and report["noise_missed"] == []
    assert report["arms"]["clean_weeks"]["typed_noise_left"] == 0 and report["window_samples"] == 20
    assert [c["id"] for c in report["cases"]] == ["R13", "G03"]
    assert report["channels"]["real"][0]["channel"] == "air" and report["channels"]["generated"][0]["kept"] == 1
    assert report["true_kept"] == {"stuck_tolerant": 1, "pair_air_canopy": 0}
    assert report["noise_rows"]["rule"] == {"under_true": 1, "under_false": 0, "under_unclear": 0, "alone": 0}
    assert report["labels"]["today"]["stuck_tolerant"] == {"true": 1, "false": 0, "unclear": 0}
    assert report["calibration_equal_today"] == {"real": True, "generated": True}
    assert report["calibration_differs"] == {"real": [], "generated": []}
    lines = nc.render_text(report)
    assert lines[0].startswith("noise probe: verdict=go rule=NC1 ")
    assert any(ln.startswith("channel real air ") for ln in lines)
    assert sum(ln.startswith("clean_week ") for ln in lines) == 2
    assert sum(ln.startswith("case ") for ln in lines) == 2 and any(ln.startswith("noise_rows ") for ln in lines)

    for name, change in (("baseline", lambda r: r["channels"]["real"][0].update(baseline=0.0123)),
                         ("ratio", lambda r: r["channels"]["real"][0].update(ratio=2.5)),
                         ("start", lambda r: r["cases"][0].update(start="2026-03-10T10:00:00+00:00"))):
        bad = copy.deepcopy(report)
        change(bad)
        with pytest.raises(ValueError):
            nc.check_counts_only(bad)
        assert name


def test_an_arm_without_a_result_or_with_typed_noise_left_reads_not_run(tmp_path) -> None:
    cases_path = _write_cases(tmp_path / "set")
    raws = _raws()
    raws["clean_weeks"]["result"]["meta"]["typed_noise_left"] = 1
    report = nc.build_report(cases_path, raws)
    assert report["arms"]["clean_weeks"]["status"] == nc.STATUS_INCOMPLETE and report["verdict"] == nc.NOT_RUN

    raws = _raws()
    raws["clean_weeks"] = {"status": "error", "result": None, "detail": None}
    report = nc.build_report(cases_path, raws)
    assert report["verdict"] == nc.NOT_RUN
    assert report["arms"]["clean_weeks"]["passed"] is None and report["channels"] == {"real": None, "generated": None}
    assert report["cases_gained"] is None and report["true_lost"] is None
    nc.check_counts_only(report)

    raws = _raws()
    raws["clean_weeks"]["result"]["meta"]["commit"] = "other"
    assert nc.build_report(cases_path, raws)["verdict"] == nc.NOT_RUN


def test_each_labelled_row_gets_the_first_word_of_classify_or_the_set_is_incomplete(monkeypatch) -> None:
    from tests.research.product import real_data_check as rdc

    t0 = pd.Timestamp("2026-03-03T00:00:00+00:00")
    rows = [
        {"detector_id": "stuck_tolerant", "binding_key": "b1", "channels": ["air"], "onset_ts": t0,
         "end_ts": t0 + pd.Timedelta(hours=7), "is_ongoing": False},
        {"detector_id": "pair_air_canopy", "binding_key": "p1", "channels": ["air", "can"], "onset_ts": t0,
         "end_ts": None, "is_ongoing": True},
        {"detector_id": "other_kind", "binding_key": "o1", "channels": ["air"], "onset_ts": t0, "end_ts": None,
         "is_ongoing": True},
    ]
    seen: dict[str, Any] = {}

    def measure(**kwargs):
        seen.update(kwargs)
        return [{"detector": e["detector_id"], "binding_key": e["binding_key"], "onset": rdc.iso(e["onset_ts"]),
                 "measures": {"tag": e["binding_key"]}} for e in kwargs["episodes"]]

    def classify(detector, measures, unit=""):
        return ({"b1": "true", "p1": "unclear"}[measures["tag"]], "R", "reason")

    monkeypatch.setattr(rdc, "measure_episodes", measure)
    monkeypatch.setattr(rdc, "classify", classify)
    frame = pd.DataFrame({"air": [1.0]}, index=pd.DatetimeIndex([t0]))
    file_end = t0 + pd.Timedelta(days=9)
    out, complete = nc.label_rows(rows, [{"detector_id": "stuck_tolerant"}], frame, t0, file_end, file_end)
    assert complete is True
    assert [(r["detector_id"], r["binding_key"], r["label"]) for r in out] == [
        ("stuck_tolerant", "b1", "true"), ("pair_air_canopy", "p1", "unclear")]
    assert out[0]["end"] == (t0 + pd.Timedelta(hours=7)).isoformat() and out[1]["end"] == file_end.isoformat()
    assert (seen["alerts"], seen["mapping"], len(seen["episodes"])) == ([], {}, 2)

    # a row without exactly one record has no label, and the set is not complete
    monkeypatch.setattr(rdc, "measure_episodes", lambda **kw: measure(**kw)[:1])
    out, complete = nc.label_rows(rows, [], frame, t0, file_end, file_end)
    assert complete is False and [r["label"] for r in out] == ["true", None]
    out, complete = nc.label_rows(rows, [], None, None, None, file_end)
    assert complete is False and [r["label"] for r in out] == [None, None]
    assert nc.label_rows([], [], None, None, None, file_end) == ([], True)


def test_label_words_are_real_data_checks() -> None:
    from tests.research.product import real_data_check as rdc

    assert nc.LABEL_WORDS == rdc.VERDICTS
    assert nc.LABELLED == rdc.DETECTOR_IDS
    assert nc.CALIBRATION_DETECTOR == rdc.STUCK_ID


# ---------------------------------------------------------------------------
# the switch, the command and the probe through the product
# ---------------------------------------------------------------------------


_SWITCH_CHILD = """
import json, sys
from tests.research.control_set import noise_probe as p
name = sys.argv[1]
status = p.apply_arm(name) if name else None
import tests.research.control_set.episodes  # the upload modules (cold_run_upload, the profiles)
from src import config
from src.models.scoring.profiles import BATCH_PROFILE
print(json.dumps({"status": status, "noise": BATCH_PROFILE.legacy_noise_rule_enabled,
                  "merged": config.LEGACY_NOISE_RULE_ENABLED["batch"]}))
"""

_TOO_LATE_CHILD = """
import json
import src.models.scoring.profiles
from tests.research.control_set import noise_probe as p, switches
try:
    p.apply_arm("clean_weeks")
    out = "applied"
except switches.SwitchTooLate:
    out = "too_late"
print(json.dumps({"out": out}))
"""


def _child(code: str, *args: str) -> dict:
    proc = subprocess.run([sys.executable, "-c", code, *args], cwd=REPO_ROOT, capture_output=True, text=True,
                          check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_the_clean_weeks_arm_sets_the_noise_switch_before_the_profiles_are_imported() -> None:
    control = _child(_SWITCH_CHILD, "")
    today = _child(_SWITCH_CHILD, "today")
    clean = _child(_SWITCH_CHILD, "clean_weeks")
    assert today == {**control, "status": "ok"}                     # what the merged code says
    assert clean["status"] == "ok"
    assert clean["noise"] is False and clean["merged"] is False
    assert _child(_TOO_LATE_CHILD) == {"out": "too_late"}            # the profiles already read it


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_child(*args, **kwargs):
        raise AssertionError("the command started an arm although it was blocked")

    monkeypatch.setattr(nc, "run_child", no_child)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert nc.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()

    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert nc.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(stand_in))
    assert nc.main(["--out-dir", str(Path(__file__).parent)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (Path(__file__).parent / nc.REPORT_FILE).exists()

    monkeypatch.setenv(run.FORCE_OFF_ENV, "1")
    assert nc.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


class FakeLaunch:
    """Stands in for ``leave_one_out._launch``: writes what a child would write and records each start."""

    def __init__(self, raws: dict[str, dict[str, Any]]):
        self.raws = raws
        self.calls: list[dict[str, Any]] = []
        self.running = 0

    def __call__(self, cmd, *, env, timeout):
        assert self.running == 0, "two arms at once"
        self.running += 1
        try:
            name = cmd[cmd.index("--arm-child") + 1]
            json_out = Path(cmd[cmd.index("--json-out") + 1])
            self.calls.append({"name": name, "tenant": env[run.TENANT_ENV], "timeout": timeout,
                               "cases": cmd[cmd.index("--cases") + 1]})
            raw = self.raws[name]
            if raw.get("exit"):
                return subprocess.CompletedProcess(cmd, raw["exit"], "", "Traceback\nValueError: level 12.5 at 2026-03-01")
            payload: dict[str, Any] = {"arm": name, "status": raw["status"]}
            if raw["status"] == "ok":
                payload["result"] = raw["result"]
                nc.child_paths(name, json_out.parent)[1].write_text(json.dumps(raw["detail"]), encoding="utf-8")
            json_out.write_text(json.dumps(payload), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        finally:
            self.running -= 1


def test_the_command_runs_the_arms_one_after_the_other_and_writes_the_report(monkeypatch, tmp_path, capsys) -> None:
    from tests.research.control_set import leave_one_out

    cases_path = _write_cases(tmp_path / "set")
    stand_in = tmp_path / "stand_in.csv"
    stand_in.write_text("not read\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(stand_in))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    fake = FakeLaunch(_raws())
    monkeypatch.setattr(leave_one_out, "_launch", fake)
    out = tmp_path / "out"
    assert nc.main(["--out-dir", str(out), "--cases", str(cases_path), "--timeout", "30"]) == 0
    assert [c["name"] for c in fake.calls] == ["today", "clean_weeks"]
    assert all(c["tenant"] == str(stand_in.resolve()) and c["timeout"] == 30.0 for c in fake.calls)
    text = (out / nc.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n")
    written = json.loads(text)
    nc.check_counts_only(written)
    assert written["verdict"] == nc.GO
    assert (out / nc.WORK_DIR_NAME / "arm_clean_weeks_detail.json").is_file()
    printed = capsys.readouterr().out
    assert printed.startswith("noise probe: verdict=go rule=NC1 ")
    assert "2026-" not in printed

    # a child that fails: status error with its masked last line, the verdict not_run, the report still written
    raws = _raws()
    raws["clean_weeks"] = {"exit": 2}
    monkeypatch.setattr(leave_one_out, "_launch", FakeLaunch(raws))
    entry = nc.run_child("clean_weeks", stand_in, cases_path=cases_path, work_dir=tmp_path / "w2")
    assert (entry["status"], entry["result"], entry["exit_code"]) == ("error", None, 2)
    assert entry["stderr_last"] == "ValueError: level #.# at #-#-#"
    assert nc.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("noise probe: verdict=not_run ") and "error clean_weeks: exit=2" in printed

    raws["clean_weeks"] = {"status": "switch_unavailable"}
    monkeypatch.setattr(leave_one_out, "_launch", FakeLaunch(raws))
    entry = nc.run_child("clean_weeks", stand_in, cases_path=cases_path, work_dir=tmp_path / "w3")
    assert (entry["status"], entry["result"]) == ("switch_unavailable", None)
    with pytest.raises(KeyError):
        nc.run_child("statistical_off", stand_in, cases_path=cases_path, work_dir=tmp_path / "w4")
    with pytest.raises(ValueError):
        nc.run_child("today", stand_in, cases_path=cases_path, work_dir=Path(__file__).parent / "nc_work")


def test_the_child_applies_its_arm_first_and_writes_the_detail_beside_its_result(monkeypatch, tmp_path) -> None:
    assert nc.apply_arm("today") == "ok"
    with pytest.raises(KeyError):
        nc.apply_arm("statistical")
    with pytest.raises(KeyError):
        nc.run_noise_arm("unused.csv", cases_path="unused.json", arm="statistical")
    order: list[str] = []
    real_apply = nc.apply_arm

    def apply(name):
        order.append(f"apply {name}")
        return real_apply(name) if name == "today" else "switch_unavailable"

    def arm(tenant, *, cases_path, arm):
        order.append(f"run {arm}")
        return {"total": {"passed": 0, "cases": 0}}, {"real": {"episodes": []}}

    monkeypatch.setattr(nc, "apply_arm", apply)
    monkeypatch.setattr(nc, "run_noise_arm", arm)
    monkeypatch.setenv(run.TENANT_ENV, "unused.csv")
    json_out = tmp_path / "arm_today.json"
    assert nc.main(["--arm-child", "today", "--json-out", str(json_out)]) == 0
    assert order == ["apply today", "run today"]
    assert json.loads(json_out.read_text(encoding="utf-8"))["status"] == "ok"
    assert json.loads((tmp_path / "arm_today_detail.json").read_text(encoding="utf-8")) == {"real": {"episodes": []}}

    order.clear()
    json_out = tmp_path / "arm_clean_weeks.json"
    assert nc.main(["--arm-child", "clean_weeks", "--json-out", str(json_out)]) == 0
    assert order == ["apply clean_weeks"]                                   # no upload without the switch
    assert json.loads(json_out.read_text(encoding="utf-8")) == {"arm": "clean_weeks", "status": "switch_unavailable"}


def test_both_arms_run_in_real_children_on_fixture_a(tmp_path) -> None:
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A

    period = {"start": "2026-12-16T00:00:00+00:00", "end": "2026-12-17T00:00:00+00:00"}
    case = _case("R13", "real", "normal", period=period, episodes="0")
    case["channels"] = ["humidity"]                  # a channel fixture A holds
    case["expected"]["channels"] = ["humidity"]
    case["chart_panels"] = [["humidity"]]
    cases_path = _write_cases(tmp_path / "set", [case])
    work = tmp_path / "work"
    raws = {name: nc.run_child(name, FIXTURE_A, cases_path=cases_path, work_dir=work) for name in nc.ARMS}
    for name in nc.ARMS:
        assert raws[name]["status"] == "ok", raws[name]
        assert isinstance(raws[name]["result"]["meta"]["typed_noise_left"], int)
        for kind in (run.REAL, run.GENERATED):
            assert isinstance(raws[name]["detail"][kind]["episodes"], list)
    assert raws["today"]["detail"]["real"]["rule"] is None                  # arm today runs no rule
    assert isinstance(raws["clean_weeks"]["detail"]["real"]["rule"], list)
    assert isinstance(raws["clean_weeks"]["detail"]["generated"]["rule"], list)
    assert raws["clean_weeks"]["detail"]["generated"]["labelled"] is None  # no labels on the generated upload
    report = nc.build_report(cases_path, raws)
    assert report["verdict"] in nc.VERDICTS and report["arms"]["today"]["status"] == "ok"
    nc.check_counts_only(report)


def test_probe_through_the_upload_returns_a_raw_result() -> None:
    from src.config import SEQ_LEN
    from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
    from tests.research.control_set import episodes

    result = episodes.run_upload(FIXTURE_A, calibration=True, probe=nc.make_probe(rule=True, labels=True))
    raw = result["probe"]
    assert isinstance(raw["channels"], list)         # an empty list is accepted
    assert isinstance(raw["labelled"], list) and isinstance(raw["labels_complete"], bool)
    assert raw["window_samples"] == int(SEQ_LEN)
    for ch in raw["channels"]:
        assert ch["usable"] or ch["reason"] in (nc.NO_WEEKS, nc.FEW_WEEKS, nc.FLAT_BASELINE)
        assert isinstance(ch["episodes"], list) and isinstance(ch["folds"], list)
    for row in raw["labelled"]:
        assert row["detector_id"] in nc.LABELLED and row["label"] in (*nc.LABEL_WORDS, None)
    json.dumps(raw)                                  # the detail file can hold it
