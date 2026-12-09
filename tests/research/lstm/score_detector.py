"""A threshold on the LSTM-VAE score as a harness ``Detector`` (ADR-029 §5, RR-6).

Research code only. The LSTM-VAE gives a score only (ADR-014 B9); this module
asks, offline, whether a threshold on that score would find injected faults
within the alert budget. Nothing under ``src/`` uses it.

``ScoreThresholdDetector.alerts(raw_frame)``:

1. turns the raw frame into the *adapter frame*: the raw frame is written in
   the source CSV format (``corpus.write_raw_csv``) to a temporary file outside
   the repository and read back with ``CSVAdapter`` (``read`` + ``normalize``),
   as ``tests/models/test_detection_accuracy_tenant.py:125-128`` loads the
   tenant file. The file is deleted afterwards;
2. takes the four canonical channels (temperature, humidity, co2, light) with
   the upload scorer's missing-value handling (``bootstrap._df_to_array``) and
   builds stride-1 windows of ``SEQ_LEN`` samples;
3. asks a *scorer* for one score per window. ``CheckpointScorer`` normalises
   with the checkpoint's stored ranges and returns the per-window
   reconstruction MSE, the score of ``Pass2BootstrapDetector.infer`` and of the
   live path (``src/models/inference.py``). Tests use a fake scorer;
4. alerts at the window's **last** timestamp when the score is at or above the
   threshold.

**Channel.** The score belongs to the whole window, not to a channel. Every
alert carries the channel ``LSTM_CHANNEL``, which is no sensor channel, so
RR-1's channel ``hits`` stay 0 by construction and the LSTM's hit is RR-1's
*any-channel* hit (``any_view``). Reports must say so.

**Threshold.** ``calibrate_threshold`` reads clean scores of the calibration
weeks only (see its docstring for why it scans from the top).
"""

from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

import numpy as np
import pandas as pd

from src.config import SEQ_LEN
from tests.research.injection.metrics import Alert, episodes
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, WEEK, week_start

REPO_ROOT = Path(__file__).resolve().parents[3]

#: The four canonical model channels, in model input order.
CHANNELS: tuple[str, ...] = ("temperature", "humidity", "co2", "light")

#: Channel label of every LSTM alert: the score has no channel.
LSTM_CHANNEL = "lstm_window"

#: ADR-016 §4.4 alert budget, episodes per clean calibration week.
BUDGET_MEDIAN_MAX = 1.0
BUDGET_P90_MAX = 3.0
#: Episode gap of RR-1 ``metrics.episodes`` (minutes).
EPISODE_GAP_MINUTES = 60.0


@runtime_checkable
class Scorer(Protocol):
    def score(self, windows: np.ndarray) -> np.ndarray:
        """``windows``: ``(n, SEQ_LEN, 4)`` raw channel values -> ``(n,)`` scores."""
        ...


# ---------------------------------------------------------------------------
# Raw frame -> adapter frame
# ---------------------------------------------------------------------------


def _temp_csv_path() -> Path:
    fd, name = tempfile.mkstemp(prefix="rr6_adapter_", suffix=".csv")
    os.close(fd)
    path = Path(name).resolve()
    if path.is_relative_to(REPO_ROOT):
        path.unlink()
        raise RuntimeError(f"temporary file {path} would lie inside the repository")
    return path


def adapter_frame(raw_frame: pd.DataFrame) -> pd.DataFrame:
    """The raw frame as ``CSVAdapter`` delivers it (see the module docstring)."""
    from src.vendors.csv_adapter import CSVAdapter
    from tests.research.injection.corpus import write_raw_csv

    path = _temp_csv_path()
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        write_raw_csv(raw_frame, path)
        adapter = CSVAdapter({"filepath": str(path)})
        adapter.connect()
        try:
            return adapter.normalize(adapter.read())
        finally:
            adapter.disconnect()
    finally:
        logging.disable(previous)
        path.unlink(missing_ok=True)


def frame_digest(frame: pd.DataFrame) -> str:
    """Content digest of a frame (values, index and column names)."""
    h = hashlib.sha256()
    h.update(repr(list(map(str, frame.columns))).encode())
    h.update(pd.util.hash_pandas_object(frame, index=True).to_numpy().tobytes())
    return h.hexdigest()


class CachedAdapter:
    """``adapter_frame`` memoised by frame content, shared by several detectors."""

    def __init__(self, convert: Callable[[pd.DataFrame], pd.DataFrame] = adapter_frame) -> None:
        self._convert = convert
        self._cache: dict[str, pd.DataFrame] = {}

    def __call__(self, raw_frame: pd.DataFrame) -> pd.DataFrame:
        key = frame_digest(raw_frame)
        if key not in self._cache:
            self._cache[key] = self._convert(raw_frame)
        return self._cache[key]


# ---------------------------------------------------------------------------
# Windows and scores
# ---------------------------------------------------------------------------


def channel_array(frame: pd.DataFrame) -> np.ndarray:
    """``(T, 4)`` float32 of the canonical channels, as the upload scorer reads them."""
    from src.models.bootstrap import _df_to_array

    missing = [c for c in CHANNELS if c not in frame.columns]
    if missing:
        raise KeyError(f"adapter frame lacks channels {missing}")
    return _df_to_array(frame.loc[:, list(CHANNELS)])


def stride1_windows(values: np.ndarray, seq_len: int = SEQ_LEN) -> np.ndarray:
    """``(T - seq_len + 1, seq_len, D)`` view of every stride-1 window (read only)."""
    if len(values) < seq_len:
        return np.empty((0, seq_len, values.shape[1]), dtype=values.dtype)
    view = np.lib.stride_tricks.sliding_window_view(values, seq_len, axis=0)
    return view.transpose(0, 2, 1)


def window_scores(frame: pd.DataFrame, scorer: Scorer, seq_len: int = SEQ_LEN) -> pd.Series:
    """One score per stride-1 window, indexed by the window's last timestamp (UTC)."""
    frame = frame.sort_values("timestamp").reset_index(drop=True)
    values = channel_array(frame)
    windows = stride1_windows(values, seq_len)
    stamps = pd.to_datetime(frame["timestamp"], utc=True).iloc[seq_len - 1:]
    if len(windows) == 0:
        return pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64")
    scores = np.asarray(scorer.score(windows), dtype="float64").reshape(-1)
    if scores.shape != (len(windows),):
        raise ValueError(f"scorer returned {scores.shape} for {len(windows)} windows")
    return pd.Series(scores, index=pd.DatetimeIndex(stamps.to_numpy()), name="score")


class CheckpointScorer:
    """Per-window reconstruction MSE of a saved Pass-2 model, with its stored ranges."""

    def __init__(self, checkpoint_path: str, batch_size: int = 4096) -> None:
        from src.models.bootstrap import Pass2BootstrapDetector

        detector = Pass2BootstrapDetector.from_checkpoint(checkpoint_path)
        self.model = detector.trained_model
        self.ranges = detector.sensor_ranges
        self.stored_threshold = detector.calibration_threshold
        self.batch_size = batch_size

    def score(self, windows: np.ndarray) -> np.ndarray:
        import torch

        from src.config import DEVICE
        from src.models.data_utils import normalize_data

        self.model.eval()
        out = np.empty(len(windows), dtype="float64")
        with torch.no_grad():
            for i in range(0, len(windows), self.batch_size):
                batch = normalize_data(np.ascontiguousarray(windows[i:i + self.batch_size]), self.ranges)
                x = torch.from_numpy(batch).float().to(DEVICE)
                recon, _, _, _ = self.model(x)
                out[i:i + len(batch)] = torch.mean((x - recon) ** 2, dim=[1, 2]).cpu().numpy()
        return out


# ---------------------------------------------------------------------------
# The detector
# ---------------------------------------------------------------------------


class ScoreThresholdDetector:
    """Alert at a window's last timestamp when its score is >= ``threshold``."""

    def __init__(
        self,
        scorer: Scorer,
        threshold: float = float("inf"),
        *,
        name: str = "lstm_score",
        to_adapter_frame: Callable[[pd.DataFrame], pd.DataFrame] = adapter_frame,
    ) -> None:
        self.scorer = scorer
        self.threshold = float(threshold)
        self.name = name
        self._to_adapter = to_adapter_frame
        self._scores: dict[str, pd.Series] = {}

    def scores(self, raw_frame: pd.DataFrame) -> pd.Series:
        """Window scores of ``raw_frame`` (memoised by content; independent of the threshold)."""
        key = frame_digest(raw_frame)
        if key not in self._scores:
            self._scores[key] = window_scores(self._to_adapter(raw_frame), self.scorer)
        return self._scores[key]

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        s = self.scores(raw_frame)
        return alerts_from_scores(s, self.threshold, detector=self.name)

    def with_threshold(self, threshold: float, name: str | None = None) -> "ScoreThresholdDetector":
        """A detector with the same scorer and score cache, another threshold."""
        other = ScoreThresholdDetector(
            self.scorer, threshold, name=name or self.name, to_adapter_frame=self._to_adapter
        )
        other._scores = self._scores
        return other


def alerts_from_scores(scores: pd.Series, threshold: float, *, detector: str = "lstm_score") -> list[Alert]:
    stamps = scores.index[scores.to_numpy() >= threshold]
    return [Alert(channel=LSTM_CHANNEL, timestamp=ts, detector=detector) for ts in stamps]


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------


def scores_by_week(scores: pd.Series, weeks: Sequence[int] = CLEAN_WEEKS_CALIBRATION) -> dict[int, pd.Series]:
    """Scores whose window ends in each of ``weeks``."""
    out: dict[int, pd.Series] = {}
    for k in weeks:
        start = week_start(k)
        out[int(k)] = scores[(scores.index >= start) & (scores.index < start + WEEK)]
    return out


def episode_count(stamps: np.ndarray, gap_minutes: float = EPISODE_GAP_MINUTES) -> int:
    """Episodes of one channel's alert timestamps; equals ``len(metrics.episodes(...))``."""
    if len(stamps) == 0:
        return 0
    s = np.unique(np.asarray(stamps, dtype="datetime64[ns]"))
    gaps = np.diff(s) >= np.timedelta64(int(gap_minutes * 60e9), "ns")
    return 1 + int(gaps.sum())


def _budget_stats(counts: Sequence[int]) -> tuple[float, float]:
    arr = np.asarray(counts, dtype="float64")
    return float(np.median(arr)), float(np.percentile(arr, 90))


def _week_arrays(clean_scores_by_week: Mapping[int, pd.Series]) -> list[tuple[np.ndarray, np.ndarray]]:
    out = []
    for _, s in sorted(clean_scores_by_week.items()):
        stamps = pd.DatetimeIndex(s.index).tz_convert("UTC").tz_localize(None).to_numpy("datetime64[ns]")
        out.append((s.to_numpy(dtype="float64"), stamps))
    return out


def episodes_per_week(clean_scores_by_week: Mapping[int, pd.Series], threshold: float) -> dict[int, int]:
    """Episodes per week at ``threshold``, counted with RR-1 ``metrics.episodes``."""
    out = {}
    for k, s in sorted(clean_scores_by_week.items()):
        out[int(k)] = len(episodes(alerts_from_scores(s, threshold)))
    return out


def calibrate_threshold(clean_scores_by_week: Mapping[int, pd.Series]) -> float:
    """The smallest threshold that keeps the budget, scanning down from the top.

    Budget (ADR-016 §4.4): median <= 1 and p90 <= 3 episodes per clean
    calibration week, episodes as RR-1 ``metrics.episodes`` (60 min gap).

    The plain "smallest threshold that meets the budget" is degenerate: at the
    lowest score every window alerts, each week is one unbroken episode, and
    the budget (1 per week) is met by an always-on alarm. So the returned
    threshold is the smallest candidate ``t`` such that the budget holds at
    ``t`` **and at every candidate above it**: candidates (the distinct clean
    scores) are scanned from the highest down, and the scan stops at the first
    one that breaks the budget. Above the top score no window alerts.

    Only the scores passed in are read: pass the clean calibration weeks.
    """
    weeks = _week_arrays(clean_scores_by_week)
    if not weeks:
        raise ValueError("no calibration weeks")
    all_scores = np.concatenate([w[0] for w in weeks]) if weeks else np.array([])
    all_scores = all_scores[np.isfinite(all_scores)]
    if all_scores.size == 0:
        return float("inf")
    candidates = np.unique(all_scores)[::-1]
    # Sort each week's samples by score (descending) once; at threshold t the
    # alert set is a prefix of that order.
    order = [np.argsort(-sc, kind="stable") for sc, _ in weeks]
    best = float(np.nextafter(candidates[0], np.inf))  # no alert at all
    for t in candidates:
        counts = []
        for (sc, st), o in zip(weeks, order):
            n = int(np.searchsorted(-sc[o], -t, side="right"))
            counts.append(episode_count(st[o[:n]]))
        median, p90 = _budget_stats(counts)
        if median > BUDGET_MEDIAN_MAX or p90 > BUDGET_P90_MAX:
            break
        best = float(t)
    return best


def threshold_from_clean_scores(
    clean_scores: pd.Series, weeks: Sequence[int] = CLEAN_WEEKS_CALIBRATION
) -> tuple[float, dict[int, int]]:
    """Calibrate on the clean run's scores of ``weeks``; also the episodes per week there."""
    by_week = scores_by_week(clean_scores, weeks)
    t = calibrate_threshold(by_week)
    return t, episodes_per_week(by_week, t)


def calibrate_detector(
    detector: ScoreThresholdDetector,
    clean_raw_frame: pd.DataFrame,
    weeks: Sequence[int] = CLEAN_WEEKS_CALIBRATION,
) -> tuple[float, dict[int, int]]:
    """Set ``detector.threshold`` from the clean frame's scores in ``weeks``; no injected frame is read."""
    t, per_week = threshold_from_clean_scores(detector.scores(clean_raw_frame), weeks)
    detector.threshold = t
    return t, per_week


def any_view(block: dict) -> dict:
    """An RR-1 split block read for a channel-less detector: any-channel hits are the hits."""
    from tests.research.injection.metrics import wilson_interval

    n = block["events"]
    hits, clean = block["any_channel_hits"], block["clean_any_channel_coincidence"]
    return {
        "events": n,
        "hits": hits,
        "clean_coincidence": clean,
        "recall": hits / n if n else None,
        "clean_coincidence_rate": clean / n if n else None,
        "recall_wilson95": list(wilson_interval(hits, n)),
        "clean_coincidence_wilson95": list(wilson_interval(clean, n)),
    }
