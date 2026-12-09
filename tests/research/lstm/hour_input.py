"""Hour of day as two extra LSTM-VAE inputs: features, training loop, scorer (ADR-029 §5 arm C, RR-7).

Research code only; nothing under ``src/`` imports it. ADR-001 (``input_dim=4``)
and ADR-016 decision 2 are not changed: the 6-input model exists only inside
this spike.

* ``add_hour_features(windows, timestamps)`` appends ``sin`` and ``cos`` of the
  hour of day of each sample (``2 pi * seconds_of_day / 86400``), so 00:00 is
  ``(0, 1)`` and 06:00 is ``(1, 0)``. The hour is read from the timestamp's UTC
  wall clock; the upload path localises the tenant file's naive stamps to UTC
  (``tests/research/injection/corpus.py``), so this is the file's own clock.
* ``train_model`` is one small loop for both models: ``LSTMVAE(input_dim=...)``
  (``src/models/lstm_vae.py:51-53``) with the other architecture settings from
  ``src/config.py`` and the ``elbo_sum`` objective's settings
  (``src/config.py`` ``_VAE_OBJECTIVES``: loss reduction ``sum``, gradient clip
  1.0, 30 epochs), batch size and learning rate of the production Pass-2 loop
  (``src/models/bootstrap.py`` ``_TRAIN_BATCH``, ``_TRAIN_LR``). The epochs are
  fixed, as in the production Pass-2 loop: no early stopping.
* ``paired_training`` trains the 4-input control and the 6-input model on the
  same normalised sensor windows, with the same seed and settings; only the
  two hour channels differ.
* The score of either model is ``sensor_reconstruction_error``: the per-window
  mean squared reconstruction error of the **four sensor channels only**. For
  the 4-input model it equals the upload/live score; for the 6-input model the
  hour channels are left out, so both are scored on the same quantity.
* ``HourAwareDetector`` is RR-6's ``ScoreThresholdDetector`` whose scorer also
  receives each window's sample timestamps. Thresholds, alerts and calibration
  are RR-6's code unchanged.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import pandas as pd

from src.config import INPUT_DIM as SENSOR_DIM  # temperature, humidity, co2, light
from src.config import SEQ_LEN
from tests.research.lstm.score_detector import (
    ScoreThresholdDetector,
    channel_array,
    frame_digest,
    stride1_windows,
)

#: Hour features appended per sample: sine and cosine.
HOUR_FEATURES = 2
HOUR_INPUT_DIM = SENSOR_DIM + HOUR_FEATURES
SECONDS_PER_DAY = 24 * 60 * 60
NS_PER_SECOND = 1_000_000_000

#: Day and night bands for the clean-score difference, hours of the window's last sample, [start, end).
DAY_HOURS = (10, 16)
NIGHT_HOURS = (22, 4)  # wraps midnight: 22:00-24:00 and 00:00-04:00

SCORE_BATCH = 4096


# ---------------------------------------------------------------------------
# Hour features
# ---------------------------------------------------------------------------


def _utc_naive_ns(timestamps: Any) -> np.ndarray:
    """Timestamps (any shape) as int64 nanoseconds of their UTC wall clock."""
    if isinstance(timestamps, (pd.Series, pd.DatetimeIndex)):
        idx = pd.DatetimeIndex(timestamps)
        if idx.tz is not None:
            idx = idx.tz_convert("UTC").tz_localize(None)
        return idx.to_numpy("datetime64[ns]").astype(np.int64)
    arr = np.asarray(timestamps)
    if arr.dtype == object:  # pandas Timestamps, possibly tz-aware
        flat = pd.DatetimeIndex(arr.ravel())
        if flat.tz is not None:
            flat = flat.tz_convert("UTC").tz_localize(None)
        arr = flat.to_numpy("datetime64[ns]").reshape(arr.shape)
    return arr.astype("datetime64[ns]").astype(np.int64)


def seconds_of_day(timestamps: Any) -> np.ndarray:
    """Seconds since midnight (UTC wall clock) of each timestamp, same shape."""
    return np.mod(_utc_naive_ns(timestamps) // NS_PER_SECOND, SECONDS_PER_DAY)


def hour_features(timestamps: Any) -> np.ndarray:
    """``(..., 2)`` float32: sine and cosine of the hour of day of each timestamp."""
    angle = 2.0 * np.pi * seconds_of_day(timestamps).astype("float64") / SECONDS_PER_DAY
    return np.stack([np.sin(angle), np.cos(angle)], axis=-1).astype(np.float32)


def add_hour_features(windows: np.ndarray, timestamps: Any) -> np.ndarray:
    """Append sine and cosine of each sample's hour of day as the last two features.

    ``windows``: ``(n, seq_len, d)`` (or ``(T, d)``); ``timestamps``: one per
    sample, shape ``windows.shape[:-1]``. Returns ``(..., d + 2)`` float32.
    """
    windows = np.asarray(windows)
    feats = hour_features(timestamps)
    if feats.shape[:-1] != windows.shape[:-1]:
        raise ValueError(f"timestamps {feats.shape[:-1]} do not match windows {windows.shape[:-1]}")
    return np.concatenate([windows.astype(np.float32), feats], axis=-1)


# ---------------------------------------------------------------------------
# Settings and the training loop
# ---------------------------------------------------------------------------


def training_settings() -> dict[str, Any]:
    """The settings of both models; read from ``src/config.py`` and the Pass-2 loop, never typed here."""
    import src.config as config
    from src.models import bootstrap

    objective = config._VAE_OBJECTIVES[config.VAE_OBJECTIVE_ELBO_SUM]
    return {
        "objective": config.VAE_OBJECTIVE_ELBO_SUM,
        "loss_reduction": str(objective["loss_reduction"]),
        "epochs": int(objective["pass2_epochs"]),
        "grad_clip": float(objective["pass2_grad_clip"]),
        "learning_rate": float(bootstrap._TRAIN_LR),
        "batch_size": int(bootstrap._TRAIN_BATCH),
        "max_train_sequences": int(config.BOOTSTRAP_MAX_TRAIN_SEQUENCES),
        "hidden_dims": list(config.HIDDEN_DIMS),
        "latent_dim": int(config.LATENT_DIM),
        "seq_len": int(config.SEQ_LEN),
        "beta": float(config.BETA),
        "dropout": float(config.DROPOUT_RATE),
        "early_stopping": False,
    }


def build_model(input_dim: int, settings: Mapping[str, Any]):
    from src.models.lstm_vae import LSTMVAE

    return LSTMVAE(
        input_dim=input_dim,
        hidden_dims=list(settings["hidden_dims"]),
        latent_dim=settings["latent_dim"],
        seq_len=settings["seq_len"],
        beta=settings["beta"],
        dropout=settings["dropout"],
        loss_reduction=settings["loss_reduction"],
    )


def array_sha256(arr: np.ndarray) -> str:
    a = np.ascontiguousarray(arr)
    h = hashlib.sha256()
    h.update(repr((a.shape, str(a.dtype))).encode())
    h.update(a.tobytes())
    return h.hexdigest()


def state_sha256(model) -> str:
    from tests.research.lstm.train_arm import state_digest

    return state_digest(model)


def train_model(sequences: np.ndarray, *, seed: int, settings: Mapping[str, Any] | None = None):
    """Train one LSTM-VAE on ``sequences`` ``(n, seq_len, d)``; ``input_dim = d``.

    Returns ``(model, record)``. ``record`` holds settings and counts only.
    """
    import torch
    from torch.utils.data import DataLoader, TensorDataset

    from src.config import DEVICE
    from src.models.shadow_report import seed_everything

    settings = dict(settings or training_settings())
    sequences = np.asarray(sequences, dtype=np.float32)
    if sequences.ndim != 3 or sequences.shape[1] != settings["seq_len"]:
        raise ValueError(f"expected (n, {settings['seq_len']}, d) windows, got {sequences.shape}")
    input_dim = int(sequences.shape[-1])

    started = time.time()
    seed_everything(seed)
    model = build_model(input_dim, settings).to(DEVICE)
    tensor = torch.from_numpy(sequences).float().to(DEVICE)
    loader = DataLoader(TensorDataset(tensor), batch_size=settings["batch_size"], shuffle=True)
    optimizer = torch.optim.Adam(model.parameters(), lr=settings["learning_rate"])
    model.train()
    epoch_losses: list[float] = []
    for _ in range(settings["epochs"]):
        total, batches = 0.0, 0
        for (batch,) in loader:
            optimizer.zero_grad()
            recon, mu, logvar, _ = model(batch)
            loss = model.loss_function(recon, batch, mu, logvar)
            loss.backward()
            if settings["grad_clip"] > 0:
                torch.nn.utils.clip_grad_norm_(model.parameters(), settings["grad_clip"])
            optimizer.step()
            total += float(loss.detach())
            batches += 1
        epoch_losses.append(total / max(batches, 1))
    model.eval()

    record = {
        "input_dim": input_dim,
        "seed": int(seed),
        "training_settings": settings,
        "train_sequences": int(len(sequences)),
        "sensor_windows_sha256": array_sha256(sequences[..., :SENSOR_DIM]),
        "model_loss_reduction": model.loss_reduction,
        "first_epoch_loss": epoch_losses[0] if epoch_losses else None,
        "final_epoch_loss": epoch_losses[-1] if epoch_losses else None,
        "state_sha256": state_sha256(model),
        "train_seconds": round(time.time() - started, 1),
        "torch_threads": torch.get_num_threads(),
    }
    return model, record


@dataclass(frozen=True)
class TrainingRows:
    """Training windows of the Pass-1 clean rows, normalised, with each sample's timestamp."""

    sequences: np.ndarray  # (n, seq_len, 4) float32, normalised to the training ranges
    stamps: np.ndarray  # (n, seq_len) datetime64[ns], UTC wall clock
    ranges: list  # adaptive (min, max) per channel; never written to a report
    clean_rows: int
    windows_before_cap: int


def training_rows(clean_path: str) -> TrainingRows:
    """Windows as ``Pass2BootstrapDetector.train`` builds them, plus their timestamps.

    Read the Pass-1 clean CSV, adaptive ranges (``compute_adaptive_sensor_ranges``),
    ``normalize_data``, stride-1 windows (``preprocess_sequences``) and the
    production even-stride cap (``_cap_training_sequences``), applied to the
    window indices so the timestamps follow the same windows.
    """
    from src.models.bootstrap import _cap_training_sequences, _df_to_array
    from src.models.data_utils import (
        SENSOR_RANGES,
        compute_adaptive_sensor_ranges,
        normalize_data,
        preprocess_sequences,
    )

    df = pd.read_csv(clean_path, index_col=0, parse_dates=True)
    data = _df_to_array(df)
    ranges = compute_adaptive_sensor_ranges(data, SENSOR_RANGES)
    sequences = preprocess_sequences(normalize_data(data, ranges), seq_len=SEQ_LEN)
    idx = _cap_training_sequences(np.arange(len(sequences)))
    ns = _utc_naive_ns(pd.DatetimeIndex(pd.to_datetime(df.index, utc=True)))
    stamps = np.lib.stride_tricks.sliding_window_view(ns, SEQ_LEN)[idx].astype("datetime64[ns]")
    return TrainingRows(
        sequences=np.ascontiguousarray(sequences[idx]),
        stamps=np.ascontiguousarray(stamps),
        ranges=list(ranges),
        clean_rows=int(len(df)),
        windows_before_cap=int(len(sequences)),
    )


def paired_training(
    sensor_sequences: np.ndarray,
    stamps: np.ndarray,
    *,
    seed: int,
    settings: Mapping[str, Any] | None = None,
) -> dict[str, tuple[Any, dict]]:
    """The 4-input control and the 6-input model, same windows, seed and settings.

    Returns ``{"input4": (model, record), "input6": (model, record)}``.
    """
    settings = dict(settings or training_settings())
    sensor_sequences = np.asarray(sensor_sequences, dtype=np.float32)
    if sensor_sequences.shape[-1] != SENSOR_DIM:
        raise ValueError(f"expected {SENSOR_DIM} sensor channels, got {sensor_sequences.shape[-1]}")
    return {
        "input4": train_model(sensor_sequences, seed=seed, settings=settings),
        "input6": train_model(add_hour_features(sensor_sequences, stamps), seed=seed, settings=settings),
    }


# ---------------------------------------------------------------------------
# Score
# ---------------------------------------------------------------------------


def sensor_reconstruction_error(target, recon, n_channels: int = SENSOR_DIM):
    """Per-window mean squared error over the first ``n_channels`` (sensor) channels only.

    ``target``, ``recon``: torch tensors ``(n, seq_len, d)``, ``d >= n_channels``.
    """
    diff = target[..., :n_channels] - recon[..., :n_channels]
    return (diff ** 2).mean(dim=(1, 2))


class TimedScorer(Protocol):
    def score(self, windows: np.ndarray, stamps: np.ndarray) -> np.ndarray:
        """``windows`` ``(n, SEQ_LEN, 4)`` raw channel values, ``stamps`` ``(n, SEQ_LEN)`` -> ``(n,)``."""
        ...


class HourInputScorer:
    """Score of a model of this loop: normalise with the training ranges, add hours if 6-input."""

    def __init__(self, model, ranges, batch_size: int = SCORE_BATCH) -> None:
        if model.input_dim not in (SENSOR_DIM, HOUR_INPUT_DIM):
            raise ValueError(f"input_dim {model.input_dim} is neither {SENSOR_DIM} nor {HOUR_INPUT_DIM}")
        self.model = model
        self.ranges = list(ranges)
        self.batch_size = batch_size

    def inputs(self, windows: np.ndarray, stamps: np.ndarray) -> np.ndarray:
        from src.models.data_utils import normalize_data

        x = normalize_data(np.ascontiguousarray(windows), self.ranges).astype(np.float32)
        if self.model.input_dim == HOUR_INPUT_DIM:
            x = add_hour_features(x, stamps)
        return x

    def score(self, windows: np.ndarray, stamps: np.ndarray) -> np.ndarray:
        import torch

        from src.config import DEVICE

        self.model.eval()
        out = np.empty(len(windows), dtype="float64")
        with torch.no_grad():
            for i in range(0, len(windows), self.batch_size):
                x = torch.from_numpy(self.inputs(windows[i:i + self.batch_size],
                                                 stamps[i:i + self.batch_size])).to(DEVICE)
                recon, _, _, _ = self.model(x)
                out[i:i + len(x)] = sensor_reconstruction_error(x, recon).cpu().numpy()
        return out


def timed_window_scores(frame: pd.DataFrame, scorer: TimedScorer, seq_len: int = SEQ_LEN) -> pd.Series:
    """``score_detector.window_scores`` with each window's sample timestamps passed to the scorer."""
    frame = frame.sort_values("timestamp").reset_index(drop=True)
    windows = stride1_windows(channel_array(frame), seq_len)
    ts = pd.to_datetime(frame["timestamp"], utc=True)
    if len(windows) == 0:
        return pd.Series([], index=pd.DatetimeIndex([], tz="UTC"), dtype="float64")
    ns = _utc_naive_ns(pd.DatetimeIndex(ts))
    stamps = np.lib.stride_tricks.sliding_window_view(ns, seq_len).astype("datetime64[ns]")
    scores = np.asarray(scorer.score(windows, stamps), dtype="float64").reshape(-1)
    if scores.shape != (len(windows),):
        raise ValueError(f"scorer returned {scores.shape} for {len(windows)} windows")
    return pd.Series(scores, index=pd.DatetimeIndex(ts.iloc[seq_len - 1:].to_numpy()), name="score")


class HourAwareDetector(ScoreThresholdDetector):
    """RR-6's detector; only the window scoring passes timestamps to the scorer."""

    def scores(self, raw_frame: pd.DataFrame) -> pd.Series:
        key = frame_digest(raw_frame)
        if key not in self._scores:
            self._scores[key] = timed_window_scores(self._to_adapter(raw_frame), self.scorer)
        return self._scores[key]


# ---------------------------------------------------------------------------
# Day / night
# ---------------------------------------------------------------------------


def _in_band(hours: np.ndarray, band: tuple[int, int]) -> np.ndarray:
    lo, hi = band
    return (hours >= lo) & (hours < hi) if lo < hi else (hours >= lo) | (hours < hi)


def day_night_difference(scores: pd.Series, weeks) -> dict[str, Any]:
    """Clean-score difference day minus night on ``weeks``, by the hour of each window's last sample."""
    from tests.research.lstm.score_detector import scores_by_week

    parts = [s for s in scores_by_week(scores, weeks).values() if len(s)]
    s = pd.concat(parts) if parts else scores.iloc[:0]
    hours = seconds_of_day(pd.DatetimeIndex(s.index)) / 3600.0
    vals = s.to_numpy(dtype="float64")
    day, night = vals[_in_band(hours, DAY_HOURS)], vals[_in_band(hours, NIGHT_HOURS)]

    def stat(f, a):
        return float(f(a)) if a.size else None

    out = {
        "day_hours": list(DAY_HOURS),
        "night_hours": list(NIGHT_HOURS),
        "day_windows": int(day.size),
        "night_windows": int(night.size),
        "day_mean": stat(np.mean, day),
        "night_mean": stat(np.mean, night),
        "day_median": stat(np.median, day),
        "night_median": stat(np.median, night),
    }
    out["mean_difference"] = (None if out["day_mean"] is None or out["night_mean"] is None
                              else out["day_mean"] - out["night_mean"])
    out["median_difference"] = (None if out["day_median"] is None or out["night_median"] is None
                                else out["day_median"] - out["night_median"])
    return out
