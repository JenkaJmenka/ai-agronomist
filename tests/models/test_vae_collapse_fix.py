"""Backlog 9c: LSTM-VAE posterior collapse — loss scaling, collapse metric, metadata.

The legacy objective (per-element mean MSE + beta * KL summed over latent dims)
makes collapse the optimum; ``loss_reduction="sum"`` with Pass-2 gradient
clipping (the ``elbo_sum`` objective) lets the encoder carry information.
"""

from __future__ import annotations

import functools

import numpy as np
import pandas as pd
import pytest
import torch
import torch.nn.functional as F

from src.config import (
    INPUT_DIM,
    LATENT_DIM,
    SEQ_LEN,
    VAE_LOSS_REDUCTION_MEAN,
    VAE_LOSS_REDUCTION_SUM,
    VAE_TRAINING_SETTINGS_KEY,
)
from src.models import bootstrap
from src.models.lstm_vae import LSTMVAE

# Collapse criteria (Burda et al. 2016 active units; KL floor in nats).
ACTIVE_KL_NATS = 0.01
ACTIVE_COV = 0.01
# Relative reconstruction gap (shuffled mu vs mu) read as "same" / "clearly different".
SAME_RECON_REL = 0.01
DIFFERENT_RECON_REL = 0.10


def _kl_reference(mu: torch.Tensor, logvar: torch.Tensor) -> torch.Tensor:
    return (-0.5 * (1 + logvar - mu.pow(2) - logvar.exp())).sum(dim=1).mean()


def test_loss_reduction_scaling_and_per_sample_consistency() -> None:
    """"mean" is the legacy formula; "sum" weights the window like the KL."""
    torch.manual_seed(0)
    batch = 5
    x = torch.rand(batch, SEQ_LEN, INPUT_DIM)
    recon = torch.rand(batch, SEQ_LEN, INPUT_DIM)
    mu = torch.randn(batch, LATENT_DIM)
    logvar = torch.randn(batch, LATENT_DIM) * 0.1
    kl = _kl_reference(mu, logvar)

    legacy = LSTMVAE(loss_reduction=VAE_LOSS_REDUCTION_MEAN)
    summed = LSTMVAE(loss_reduction=VAE_LOSS_REDUCTION_SUM)
    mse_mean = F.mse_loss(recon, x, reduction="mean")

    torch.testing.assert_close(
        legacy.loss_function(recon, x, mu, logvar), mse_mean + legacy.beta * kl
    )
    torch.testing.assert_close(
        summed.loss_function(recon, x, mu, logvar),
        mse_mean * SEQ_LEN * INPUT_DIM + summed.beta * kl,
    )
    for model in (legacy, summed):
        per_window = model.per_sample_reconstruction(recon, x)
        assert per_window.shape == (batch,)
        torch.testing.assert_close(
            per_window.mean() + model.beta * kl, model.loss_function(recon, x, mu, logvar)
        )
    with pytest.raises(ValueError):
        LSTMVAE(loss_reduction="median")


def _synthetic_windows(n: int, seed: int) -> np.ndarray:
    """Windows whose per-channel level and phase vary, so a latent pays off."""
    rng = np.random.default_rng(seed)
    t = np.arange(SEQ_LEN)[None, :, None]
    level = rng.uniform(0.0, 1.0, (n, 1, INPUT_DIM))
    phase = rng.uniform(0.0, 2 * np.pi, (n, 1, INPUT_DIM))
    return (level + 0.15 * np.sin(2 * np.pi * t / SEQ_LEN + phase)).astype(np.float32)


def _collapse_metrics(model: LSTMVAE, windows: np.ndarray) -> dict:
    model.eval()
    x = torch.from_numpy(windows)
    with torch.no_grad():
        mu, logvar = model.encode(x)
        kl_per_dim = (0.5 * (mu.pow(2) + logvar.exp() - 1 - logvar)).mean(dim=0)
        shuffled = mu[torch.randperm(len(mu), generator=torch.Generator().manual_seed(0))]
        mse_mu = float(((model.decode(mu) - x) ** 2).mean())
        mse_shuffled = float(((model.decode(shuffled) - x) ** 2).mean())
    return {
        "active_kl": int((kl_per_dim > ACTIVE_KL_NATS).sum()),
        "active_cov": int((mu.var(dim=0) > ACTIVE_COV).sum()),
        "mse_mu": mse_mu,
        "mse_shuffled": mse_shuffled,
    }


def test_pass2_loop_collapses_with_legacy_loss_and_not_with_elbo_sum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same data, seed and loop: legacy has 0 active units, elbo_sum has some."""
    windows = _synthetic_windows(512, seed=0)
    monkeypatch.setattr(bootstrap, "_TRAIN_EPOCHS", 15)
    monkeypatch.setattr(bootstrap, "_TRAIN_BATCH", 32)
    results = {}
    for reduction, clip in ((VAE_LOSS_REDUCTION_MEAN, 0.0), (VAE_LOSS_REDUCTION_SUM, 1.0)):
        monkeypatch.setattr(bootstrap, "_TRAIN_GRAD_CLIP", clip)
        torch.manual_seed(0)
        model = LSTMVAE(loss_reduction=reduction)
        bootstrap._train_loop(model, windows)
        results[reduction] = _collapse_metrics(model, windows)

    legacy, fixed = results[VAE_LOSS_REDUCTION_MEAN], results[VAE_LOSS_REDUCTION_SUM]
    assert legacy["active_kl"] == 0 and legacy["active_cov"] == 0, legacy
    assert fixed["active_kl"] > 0 and fixed["active_cov"] > 0, fixed
    # Decoder dependence on the latent: a shuffled code reconstructs the same
    # under collapse (< 1 % apart) and clearly worse with the fix (> 10 %).
    gap = lambda m: (m["mse_shuffled"] - m["mse_mu"]) / m["mse_mu"]  # noqa: E731
    assert abs(gap(legacy)) < SAME_RECON_REL, legacy
    assert gap(fixed) > DIFFERENT_RECON_REL, fixed


def test_pass2_checkpoint_stores_training_settings(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The checkpoint records the objective; model_config stays loadable."""
    monkeypatch.setattr(bootstrap, "_TRAIN_EPOCHS", 1)
    monkeypatch.setattr(bootstrap, "_TRAIN_GRAD_CLIP", 1.0)
    monkeypatch.setattr(
        bootstrap, "LSTMVAE", functools.partial(LSTMVAE, loss_reduction=VAE_LOSS_REDUCTION_SUM)
    )
    rng = np.random.default_rng(0)
    n = 200
    frame = pd.DataFrame(
        {
            "temperature": rng.uniform(20, 30, n),
            "humidity": rng.uniform(50, 80, n),
            "co2": rng.uniform(300, 500, n),
            "light": rng.uniform(0, 1000, n),
        },
        index=pd.date_range("2026-01-01", periods=n, freq="5min"),
    )
    clean = tmp_path / "clean.csv"
    frame.to_csv(clean)

    detector = bootstrap.Pass2BootstrapDetector()
    detector.train(str(clean))
    path = tmp_path / "ckpt.pt"
    detector.save_checkpoint(str(path))

    checkpoint = torch.load(path, map_location="cpu", weights_only=False)
    settings = checkpoint[VAE_TRAINING_SETTINGS_KEY]
    assert settings["loss_reduction"] == VAE_LOSS_REDUCTION_SUM
    assert settings["epochs"] == 1
    assert settings["grad_clip"] == 1.0
    assert settings["trainer"] == "bootstrap_pass2"
    assert settings["beta"] == detector.trained_model.beta
    assert {"objective", "learning_rate", "batch_size", "train_sequences"} <= set(settings)
    # Loaders build LSTMVAE(**model_config): it must not carry the new keys.
    LSTMVAE(**checkpoint["model_config"]).load_state_dict(checkpoint["model_state_dict"])
