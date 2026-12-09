"""Hour features, the paired training loop and the sensor-only score (RR-7 part 1). No tenant data."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import torch

import src.config as config
from src.config import SEQ_LEN, VAE_LOSS_REDUCTION_SUM
from tests.research.injection.conftest import synthetic_frame
from tests.research.injection.weeks import week_start
from tests.research.lstm.hour_input import (
    HOUR_INPUT_DIM,
    SENSOR_DIM,
    HourAwareDetector,
    HourInputScorer,
    add_hour_features,
    day_night_difference,
    paired_training,
    seconds_of_day,
    sensor_reconstruction_error,
    train_model,
    training_settings,
)
from tests.research.lstm.score_detector import CachedAdapter

HOUR_FEATURE_COUNT = HOUR_INPUT_DIM - SENSOR_DIM


def _windows(n: int = 8, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """``n`` normalised 4-channel windows and their 5-min sample stamps (datetime64, UTC)."""
    rng = np.random.default_rng(seed)
    seqs = rng.uniform(0.0, 1.0, (n, SEQ_LEN, SENSOR_DIM)).astype(np.float32)
    start = np.datetime64("2026-06-01T00:00", "ns")
    stamps = start + (np.arange(n)[:, None] * 37 + np.arange(SEQ_LEN)[None, :]) * np.timedelta64(5, "m")
    return seqs, stamps.astype("datetime64[ns]")


# ---------------------------------------------------------------------------
# Hour features
# ---------------------------------------------------------------------------


def test_hour_features_are_sin_cos_of_sample_time():
    stamps = pd.DatetimeIndex(["2026-03-01 00:00", "2026-03-01 06:00", "2026-03-01 12:00", "2026-03-01 18:00"],
                              tz="UTC")
    windows = np.full((1, 4, SENSOR_DIM), 0.25, dtype=np.float32)
    out = add_hour_features(windows, np.asarray(stamps, dtype=object).reshape(1, 4))
    assert out.shape == (1, 4, HOUR_INPUT_DIM)
    np.testing.assert_array_equal(out[..., :SENSOR_DIM], windows)
    expected = np.array([[0.0, 1.0], [1.0, 0.0], [0.0, -1.0], [-1.0, 0.0]])
    np.testing.assert_allclose(out[0, :, SENSOR_DIM:], expected, atol=1e-6)

    # Each sample gets its own hour, from naive datetime64 and from tz-aware non-UTC stamps (UTC wall clock).
    naive = np.array([["2026-03-01T00:00", "2026-03-01T06:00"]], dtype="datetime64[ns]")
    np.testing.assert_allclose(add_hour_features(np.zeros((1, 2, 4)), naive)[0, :, 4:], [[0, 1], [1, 0]], atol=1e-6)
    berlin = pd.Series(pd.DatetimeIndex(["2026-03-01 08:00"], tz="Etc/GMT-2"))  # 06:00 UTC
    np.testing.assert_allclose(add_hour_features(np.zeros((1, 4)), berlin)[0, 4:], [1, 0], atol=1e-6)
    # 03:00 is an eighth of a turn: (sin, cos) = (sqrt(0.5), sqrt(0.5)).
    np.testing.assert_allclose(add_hour_features(np.zeros((1, 4)), np.array(["2026-03-01T03:00"],
                               dtype="datetime64[ns]"))[0, 4:], [np.sqrt(0.5), np.sqrt(0.5)], atol=1e-6)

    with pytest.raises(ValueError):
        add_hour_features(np.zeros((1, 3, 4)), naive)


# ---------------------------------------------------------------------------
# Score
# ---------------------------------------------------------------------------


def test_six_input_score_ignores_hour_features():
    g = torch.Generator().manual_seed(0)
    target = torch.rand((5, SEQ_LEN, HOUR_INPUT_DIM), generator=g)
    recon = torch.rand((5, SEQ_LEN, HOUR_INPUT_DIM), generator=g)
    base = sensor_reconstruction_error(target, recon)
    assert base.shape == (5,)

    other_hours = target.clone()
    other_hours[..., SENSOR_DIM:] = torch.rand((5, SEQ_LEN, HOUR_FEATURE_COUNT), generator=g) * 2 - 1
    torch.testing.assert_close(sensor_reconstruction_error(other_hours, recon), base, rtol=0, atol=0)
    recon_hours = recon.clone()
    recon_hours[..., SENSOR_DIM:] += 5.0
    torch.testing.assert_close(sensor_reconstruction_error(target, recon_hours), base, rtol=0, atol=0)

    # A sensor channel does change it (the test can fail).
    sensor_changed = target.clone()
    sensor_changed[:, :, 1] += 0.5
    assert torch.all(sensor_reconstruction_error(sensor_changed, recon) != base)

    # For four channels it is the upload/live score: mean over the whole window.
    t4, r4 = target[..., :SENSOR_DIM], recon[..., :SENSOR_DIM]
    torch.testing.assert_close(sensor_reconstruction_error(t4, r4), torch.mean((t4 - r4) ** 2, dim=[1, 2]))
    # ... and the 6-input score equals the 4-channel score of the same sensor values.
    torch.testing.assert_close(base, sensor_reconstruction_error(t4, r4))



def test_scorer_feeds_hours_only_to_the_six_input_model():
    settings = {**training_settings(), "epochs": 1}
    seqs, stamps = _windows(6)
    pair = paired_training(seqs, stamps, seed=0, settings=settings)
    ranges = [(0.0, 1.0)] * SENSOR_DIM
    s4, s6 = HourInputScorer(pair["input4"][0], ranges), HourInputScorer(pair["input6"][0], ranges)
    assert s4.inputs(seqs, stamps).shape == (6, SEQ_LEN, SENSOR_DIM)
    x6 = s6.inputs(seqs, stamps)
    assert x6.shape == (6, SEQ_LEN, HOUR_INPUT_DIM)
    np.testing.assert_allclose(x6[..., SENSOR_DIM:], add_hour_features(seqs, stamps)[..., SENSOR_DIM:])
    # The 4-input score does not depend on the stamps; the 6-input model sees them.
    shifted = stamps + np.timedelta64(7, "h")
    np.testing.assert_array_equal(s4.score(seqs, stamps), s4.score(seqs, shifted))
    assert not np.array_equal(s6.score(seqs, stamps), s6.score(seqs, shifted))


# ---------------------------------------------------------------------------
# Training loop
# ---------------------------------------------------------------------------


def test_training_loop_uses_elbo_sum_settings(monkeypatch):
    s = training_settings()
    elbo = config._VAE_OBJECTIVES[config.VAE_OBJECTIVE_ELBO_SUM]
    assert s["objective"] == config.VAE_OBJECTIVE_ELBO_SUM
    assert (s["loss_reduction"], s["epochs"], s["grad_clip"]) == (
        elbo["loss_reduction"], elbo["pass2_epochs"], elbo["pass2_grad_clip"])
    assert (s["loss_reduction"], s["epochs"], s["grad_clip"]) == (VAE_LOSS_REDUCTION_SUM, 30, 1.0)
    assert (s["hidden_dims"], s["latent_dim"], s["seq_len"], s["beta"], s["dropout"]) == (
        config.HIDDEN_DIMS, config.LATENT_DIM, config.SEQ_LEN, config.BETA, config.DROPOUT_RATE)
    from src.models import bootstrap

    assert (s["batch_size"], s["learning_rate"]) == (bootstrap._TRAIN_BATCH, bootstrap._TRAIN_LR)
    assert s["early_stopping"] is False

    clips: list[float] = []
    real_clip = torch.nn.utils.clip_grad_norm_

    def spy(params, max_norm, *a, **kw):
        clips.append(max_norm)
        return real_clip(params, max_norm, *a, **kw)

    monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", spy)
    seqs, _ = _windows(8)  # one batch per epoch
    model, record = train_model(seqs, seed=0)
    assert clips == [1.0] * 30  # 30 epochs x 1 batch, each clipped at 1.0
    assert model.loss_reduction == VAE_LOSS_REDUCTION_SUM == record["model_loss_reduction"]
    assert record["training_settings"] == s
    assert not model.training


def test_paired_models_differ_only_in_input_dim():
    settings = {**training_settings(), "epochs": 2}
    seqs, stamps = _windows(12)
    pair = paired_training(seqs, stamps, seed=3, settings=settings)
    (m4, r4), (m6, r6) = pair["input4"], pair["input6"]

    assert (r4["input_dim"], r6["input_dim"]) == (SENSOR_DIM, HOUR_INPUT_DIM)
    assert (m4.input_dim, m6.input_dim) == (SENSOR_DIM, HOUR_INPUT_DIM)
    assert (m4.fc_out.out_features, m6.fc_out.out_features) == (SENSOR_DIM, HOUR_INPUT_DIM)
    for attr in ("hidden_dims", "latent_dim", "seq_len", "beta", "dropout", "loss_reduction"):
        assert getattr(m4, attr) == getattr(m6, attr), attr

    # Same seed, same rows (the sensor channels of the two training tensors), same settings.
    assert r4["seed"] == r6["seed"] == 3
    assert r4["training_settings"] == r6["training_settings"] == settings
    assert r4["train_sequences"] == r6["train_sequences"] == 12
    assert r4["sensor_windows_sha256"] == r6["sensor_windows_sha256"]
    differs = {"input_dim", "state_sha256", "train_seconds", "first_epoch_loss", "final_epoch_loss"}
    assert {k: v for k, v in r4.items() if k not in differs} == {k: v for k, v in r6.items() if k not in differs}
    assert r4["state_sha256"] != r6["state_sha256"]

    # Reproducible per seed: the record is a measurement, not an accident.
    again = paired_training(seqs, stamps, seed=3, settings=settings)
    assert again["input4"][1]["state_sha256"] == r4["state_sha256"]
    assert again["input6"][1]["state_sha256"] == r6["state_sha256"]

    with pytest.raises(ValueError):
        paired_training(add_hour_features(seqs, stamps), stamps, seed=3, settings=settings)


# ---------------------------------------------------------------------------
# Detector and day/night
# ---------------------------------------------------------------------------


class LastHourScorer:
    """Score = hour of the window's last sample, read from the stamps the detector passes."""

    def __init__(self) -> None:
        self.shapes: list[tuple] = []

    def score(self, windows: np.ndarray, stamps: np.ndarray) -> np.ndarray:
        self.shapes.append((windows.shape, stamps.shape))
        return seconds_of_day(stamps[:, -1]) / 3600.0


def test_detector_passes_each_windows_sample_stamps():
    raw = synthetic_frame(weeks=(25,))
    scorer = LastHourScorer()
    det = HourAwareDetector(scorer, threshold=12.0, to_adapter_frame=CachedAdapter())
    s = det.scores(raw)
    (wshape, sshape), = scorer.shapes
    assert wshape == (len(raw) - SEQ_LEN + 1, SEQ_LEN, SENSOR_DIM) and sshape == wshape[:2]
    idx = pd.DatetimeIndex(s.index)
    np.testing.assert_allclose(s.to_numpy(), idx.hour + idx.minute / 60.0)
    assert idx[0] == week_start(25) + (SEQ_LEN - 1) * pd.Timedelta(minutes=5)
    alerts = det.alerts(raw)
    assert alerts and all(a.timestamp.hour >= 12 for a in alerts)
    det.scores(raw)
    assert len(scorer.shapes) == 1  # memoised


def test_day_night_difference_reads_bands_on_the_given_weeks():
    stamps = pd.date_range(week_start(25), periods=7 * 24, freq="h")
    hours = stamps.hour.to_numpy()
    values = np.where((hours >= 10) & (hours < 16), 3.0, np.where((hours >= 22) | (hours < 4), 1.0, 100.0))
    s = pd.Series(values, index=stamps)
    other = pd.Series(50.0, index=pd.date_range(week_start(26), periods=24, freq="h"))
    d = day_night_difference(pd.concat([s, other]), (25,))
    assert (d["day_windows"], d["night_windows"]) == (7 * 6, 7 * 6)
    assert d["mean_difference"] == pytest.approx(2.0) and d["median_difference"] == pytest.approx(2.0)
    assert day_night_difference(s, (30,))["mean_difference"] is None


def test_parse_only_selects_seed_and_family():
    from tests.research.lstm.run_hour_input import parse_only

    sel = parse_only(["seed0:humidity_offset"])
    assert sel.seed_list() == [0] and sel.families(0) == ["humidity_offset"]
    assert parse_only([]).seed_list() == [0, 1, 2]
    assert parse_only(["seed1:humidity_offset:+10_12h"]).families(1) == [("humidity_offset", "+10_12h")]
    for bad in ("A:seed0", "seed9", "seed0:nope", "seed0:humidity_offset:nope"):
        with pytest.raises((ValueError, KeyError)):
            parse_only([bad])


def test_training_rows_keep_each_windows_stamps_through_the_cap(tmp_path, monkeypatch):
    from src.models import bootstrap
    from tests.research.lstm.hour_input import training_rows

    monkeypatch.setattr(bootstrap, "BOOTSTRAP_MAX_TRAIN_SEQUENCES", 10)
    idx = pd.date_range("2026-04-01", periods=200, freq="5min", tz="UTC")
    idx = idx.delete(range(50, 60))  # a Pass-1 gap: stamps follow the rows, not a regular grid
    rng = np.random.default_rng(1)
    df = pd.DataFrame(rng.uniform(1.0, 2.0, (len(idx), 4)), index=idx,
                      columns=["temperature", "humidity", "co2", "light"])
    df["light"] = np.arange(len(idx), dtype=float)  # row number, to find each window's rows
    path = tmp_path / "clean.csv"
    df.to_csv(path)

    rows = training_rows(str(path))
    assert rows.clean_rows == 190 and rows.windows_before_cap == 190 - SEQ_LEN + 1
    assert rows.sequences.shape == (10, SEQ_LEN, SENSOR_DIM) and rows.stamps.shape == (10, SEQ_LEN)
    lo, hi = rows.ranges[3]
    first_rows = np.rint(rows.sequences[:, :, 3] * (hi - lo) + lo).astype(int)
    expected = idx.tz_localize(None).to_numpy("datetime64[ns]")[first_rows]
    np.testing.assert_array_equal(rows.stamps, expected)
