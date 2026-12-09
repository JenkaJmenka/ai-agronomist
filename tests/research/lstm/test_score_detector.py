"""ScoreThresholdDetector and calibrate_threshold (RR-6 part 1). No tenant data, no model."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.config import SEQ_LEN
from tests.research.injection.conftest import RH_COL, synthetic_frame
from tests.research.injection.detector_api import Detector, evaluate
from tests.research.injection.metrics import Alert, episodes
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST, week_start
from tests.research.lstm.score_detector import (
    BUDGET_MEDIAN_MAX,
    BUDGET_P90_MAX,
    CHANNELS,
    LSTM_CHANNEL,
    CachedAdapter,
    ScoreThresholdDetector,
    any_view,
    calibrate_detector,
    calibrate_threshold,
    episode_count,
    episodes_per_week,
    scores_by_week,
    threshold_from_clean_scores,
)

HUMIDITY = CHANNELS.index("humidity")


class LastHumidityScorer:
    """Score = humidity of the window's last sample."""

    def score(self, windows: np.ndarray) -> np.ndarray:
        return windows[:, -1, HUMIDITY].astype("float64")


class DiffScorer:
    """Score = largest absolute difference to the clean frame's window at the same position."""

    def __init__(self, clean_windows: np.ndarray) -> None:
        self.clean = np.array(clean_windows, dtype="float64")

    def score(self, windows: np.ndarray) -> np.ndarray:
        return np.abs(np.asarray(windows, dtype="float64") - self.clean).max(axis=(1, 2))


def _week_series(rng: np.random.Generator, k: int, noise: float, spikes: list[tuple[int, float]]) -> pd.Series:
    stamps = pd.date_range(week_start(k), periods=7 * 288, freq="5min")
    values = rng.uniform(0.0, noise, stamps.size)
    for i, height in spikes:
        values[i] = height
    return pd.Series(values, index=stamps)


def _calibration_scores(seed: int = 3) -> dict[int, pd.Series]:
    """Noise below 1 everywhere, plus isolated spikes (1.5..9) a few hours apart."""
    rng = np.random.default_rng(seed)
    out = {}
    for k in CLEAN_WEEKS_CALIBRATION:
        n_spikes = int(rng.integers(0, 7))
        positions = sorted(rng.choice(np.arange(0, 7 * 288, 36), size=n_spikes, replace=False))
        out[k] = _week_series(rng, k, 1.0, [(int(i), float(rng.uniform(1.5, 9.0))) for i in positions])
    return out


def test_detector_satisfies_the_protocol() -> None:
    assert isinstance(ScoreThresholdDetector(LastHumidityScorer(), 1.0), Detector)


def test_alert_timestamp_is_window_end() -> None:
    """Through the real CSVAdapter: one high sample alerts only for the window that ends on it."""
    frame = synthetic_frame(weeks=(25,))
    k = 500
    frame.loc[k, RH_COL] = 99.0
    others = frame[RH_COL].drop(index=k)
    assert others.max() < 99.0
    detector = ScoreThresholdDetector(LastHumidityScorer(), threshold=99.0)
    alerts = detector.alerts(frame)
    assert [a.timestamp for a in alerts] == [pd.Timestamp(frame.loc[k, "Timestamp"]).tz_convert("UTC")]
    assert all(a.channel == LSTM_CHANNEL and a.detector == "lstm_score" for a in alerts)
    scores = detector.scores(frame)
    # One window per stride-1 position, labelled by its last sample.
    assert len(scores) == len(frame) - SEQ_LEN + 1
    assert scores.index[0] == pd.Timestamp(frame.loc[SEQ_LEN - 1, "Timestamp"]).tz_convert("UTC")
    # At or above: the threshold equal to the score alerts, just above it does not.
    assert detector.with_threshold(np.nextafter(99.0, np.inf)).alerts(frame) == []


def test_episode_count_matches_rr1_episodes() -> None:
    rng = np.random.default_rng(0)
    base = week_start(25)
    for _ in range(20):
        offsets = np.sort(rng.choice(np.arange(2016), size=int(rng.integers(0, 60)), replace=False))
        stamps = [base + pd.Timedelta(minutes=5 * int(o)) for o in offsets]
        expected = len(episodes([Alert(LSTM_CHANNEL, ts) for ts in stamps]))
        got = episode_count(pd.DatetimeIndex(stamps, tz="UTC").tz_localize(None).to_numpy() if stamps else [])
        assert got == expected


def test_threshold_from_clean_weeks_meets_budget() -> None:
    by_week = _calibration_scores()
    t = calibrate_threshold(by_week)
    counts = list(episodes_per_week(by_week, t).values())
    assert np.median(counts) <= BUDGET_MEDIAN_MAX
    assert np.percentile(counts, 90) <= BUDGET_P90_MAX
    # Not the degenerate always-on level, which also gives 1 episode per week.
    lowest = min(float(s.min()) for s in by_week.values())
    always_on = list(episodes_per_week(by_week, lowest).values())
    assert np.median(always_on) <= 1 and t > 1.0
    # The budget holds at every distinct score above t, and breaks at the next one below.
    all_scores = np.unique(np.concatenate([s.to_numpy() for s in by_week.values()]))
    above = all_scores[all_scores > t]
    for cand in above:
        c = list(episodes_per_week(by_week, cand).values())
        assert np.median(c) <= BUDGET_MEDIAN_MAX and np.percentile(c, 90) <= BUDGET_P90_MAX
    below = all_scores[all_scores < t].max()
    c = list(episodes_per_week(by_week, below).values())
    assert np.median(c) > BUDGET_MEDIAN_MAX or np.percentile(c, 90) > BUDGET_P90_MAX


def test_threshold_is_above_all_scores_when_every_level_breaks_the_budget() -> None:
    rng = np.random.default_rng(1)
    # Every week has the same 10 isolated spikes at one height: any threshold that
    # lets them through gives 10 episodes per week.
    by_week = {k: _week_series(rng, k, 0.1, [(i * 150, 5.0) for i in range(10)]) for k in CLEAN_WEEKS_CALIBRATION}
    t = calibrate_threshold(by_week)
    assert t > 5.0
    assert all(v == 0 for v in episodes_per_week(by_week, t).values())


def test_threshold_uses_clean_scores_only() -> None:
    rng = np.random.default_rng(5)
    by_week = _calibration_scores(seed=5)
    calibration = pd.concat(by_week.values())
    test_weeks = pd.concat(
        [_week_series(rng, k, 1.0, [(i * 40, 50.0 + i) for i in range(40)]) for k in CLEAN_WEEKS_TEST]
    )
    expected = calibrate_threshold(by_week)
    t_all, per_week = threshold_from_clean_scores(pd.concat([calibration, test_weeks]).sort_index())
    assert t_all == expected
    assert sorted(per_week) == sorted(CLEAN_WEEKS_CALIBRATION)
    assert sorted(scores_by_week(test_weeks)) == sorted(CLEAN_WEEKS_CALIBRATION)
    assert all(len(s) == 0 for s in scores_by_week(test_weeks).values())

    # calibrate_detector scores the clean frame only: the frames it converts are
    # exactly the one it was given, and the result is the threshold of those scores.
    frame = synthetic_frame(weeks=(0, 1, 25))
    seen: list[pd.DataFrame] = []

    def to_adapter(raw: pd.DataFrame) -> pd.DataFrame:
        seen.append(raw)
        out = pd.DataFrame({"timestamp": pd.to_datetime(raw["Timestamp"], utc=True)})
        out["temperature"], out["humidity"], out["co2"], out["light"] = 20.0, raw[RH_COL].to_numpy(), 400.0, 0.0
        return out

    detector = ScoreThresholdDetector(LastHumidityScorer(), name="x", to_adapter_frame=to_adapter)
    t, weeks = calibrate_detector(detector, frame)
    assert len(seen) == 1 and seen[0] is frame
    assert sorted(weeks) == sorted(CLEAN_WEEKS_CALIBRATION)
    assert t == calibrate_threshold(scores_by_week(detector.scores(frame)))
    assert detector.threshold == t


def test_hit_is_counted_on_any_channel() -> None:
    """An RH event found by the score counts as an any-channel hit; channel hits stay 0."""
    frame = synthetic_frame()
    adapter = CachedAdapter()
    clean = adapter(frame).sort_values("timestamp").reset_index(drop=True)
    from tests.research.lstm.score_detector import channel_array, stride1_windows

    scorer = DiffScorer(stride1_windows(channel_array(clean)))
    detector = ScoreThresholdDetector(scorer, threshold=1.0, to_adapter_frame=adapter)
    assert detector.alerts(frame) == []
    report = evaluate(detector, frame, [("humidity_offset", "-10_12h")])
    block = report["families"]["humidity_offset"]["-10_12h"]["test"]
    assert block["events"] == 4
    assert block["hits"] == 0  # no alert carries a sensor channel
    assert block["any_channel_hits"] == 4
    view = any_view(block)
    assert view["hits"] == 4 and view["recall"] == 1.0
    assert view["clean_coincidence"] == 0 and view["clean_coincidence_rate"] == 0.0


@pytest.mark.parametrize("bad", [np.zeros(3), np.zeros((2, 2))])
def test_scorer_output_shape_is_checked(bad) -> None:
    class Bad:
        def score(self, windows):
            return bad

    frame = synthetic_frame(weeks=(25,))
    with pytest.raises(ValueError):
        ScoreThresholdDetector(Bad(), 1.0).scores(frame)
