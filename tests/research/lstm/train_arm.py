"""Train one LSTM-VAE arm with the production cold-start function, in its own process (RR-6).

Run (``run_lstm_recall`` does this; one process per arm and seed, because
``VAE_OBJECTIVE`` is read when ``src.config`` is imported, ``src/config.py:235``)::

    VAE_OBJECTIVE=<legacy|elbo_sum> PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh \\
        -m tests.research.lstm.train_arm --objective <legacy|elbo_sum> --seed <n> --out-dir <dir>

What it does:

1. reads the tenant file in place through ``CSVAdapter`` (the frame the upload
   path stores in ``sensor_readings``, from which production trains);
2. writes it with ``write_readings_csv`` (``src/models/shadow_retrain.py:416``)
   to a temporary directory outside the repository;
3. ``train_shadow_model(csv_path, work_dir, seed)``
   (``src/models/shadow_retrain.py:460``) on the **whole year**, as production
   cold-start training does — test weeks included;
4. saves the checkpoint with ``save_shadow_checkpoint`` to ``--out-dir``
   (outside the repository) and measures, on the exact training windows,
   whether the latent carries information, as
   ``tests/models/test_vae_collapse_fix.py`` does (KL per latent dimension,
   active units by KL and by the variance of mu, reconstruction with mu against
   a shuffled mu);
5. writes ``summary.json`` beside the checkpoint: settings and counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

#: Environment overrides that would change an objective's settings; removed for a clean arm.
OBJECTIVE_OVERRIDES = (
    "VAE_LOSS_REDUCTION",
    "BOOTSTRAP_PASS2_EPOCHS",
    "BOOTSTRAP_PASS2_GRAD_CLIP",
    "BOOTSTRAP_MAX_TRAIN_SEQUENCES",
)


def outside_repo(path: str | Path) -> Path:
    p = Path(path).resolve()
    if p.is_relative_to(REPO_ROOT):
        raise RuntimeError(f"{p} lies inside the repository; checkpoints and training files must not")
    return p


def state_digest(model) -> str:
    """sha256 over the model's tensors (key order), independent of the checkpoint's timestamp."""
    h = hashlib.sha256()
    for key, tensor in sorted(model.state_dict().items()):
        h.update(key.encode())
        h.update(tensor.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collapse_metrics(model, windows) -> dict:
    """``tests/models/test_vae_collapse_fix.py`` ``_collapse_metrics``, with the KL per dimension kept."""
    import torch

    from tests.models.test_vae_collapse_fix import ACTIVE_COV, ACTIVE_KL_NATS

    model.eval()
    x = torch.from_numpy(windows).float()
    with torch.no_grad():
        mu, logvar = model.encode(x)
        kl_per_dim = (0.5 * (mu.pow(2) + logvar.exp() - 1 - logvar)).mean(dim=0)
        mu_var = mu.var(dim=0)
        shuffled = mu[torch.randperm(len(mu), generator=torch.Generator().manual_seed(0))]
        mse_mu = float(((model.decode(mu) - x) ** 2).mean())
        mse_shuffled = float(((model.decode(shuffled) - x) ** 2).mean())
    return {
        "windows": int(len(windows)),
        "active_kl_nats_floor": ACTIVE_KL_NATS,
        "active_cov_floor": ACTIVE_COV,
        "kl_per_dim": [float(v) for v in kl_per_dim],
        "kl_total": float(kl_per_dim.sum()),
        "mu_var_per_dim": [float(v) for v in mu_var],
        "active_kl": int((kl_per_dim > ACTIVE_KL_NATS).sum()),
        "active_cov": int((mu_var > ACTIVE_COV).sum()),
        "mse_mu": mse_mu,
        "mse_shuffled_mu": mse_shuffled,
        "shuffled_gap_rel": (mse_shuffled - mse_mu) / mse_mu if mse_mu else None,
    }


def training_windows(clean_path: str, ranges):
    """The Pass-2 training windows, rebuilt as ``Pass2BootstrapDetector.train`` builds them."""
    import pandas as pd

    from src.config import SEQ_LEN
    from src.models.bootstrap import _cap_training_sequences, _df_to_array
    from src.models.data_utils import normalize_data, preprocess_sequences

    df = pd.read_csv(clean_path, index_col=0, parse_dates=True)
    norm = normalize_data(_df_to_array(df), ranges)
    return _cap_training_sequences(preprocess_sequences(norm, seq_len=SEQ_LEN))


def train(objective: str, seed: int, out_dir: Path, tenant_csv: Path) -> dict:
    import torch

    import src.config as config
    from src.models.shadow_retrain import (
        pass1_summary,
        save_shadow_checkpoint,
        train_shadow_model,
        write_readings_csv,
    )
    from tests.models.test_detection_accuracy import _load_csv

    if config.VAE_OBJECTIVE != objective:
        raise RuntimeError(f"src.config.VAE_OBJECTIVE={config.VAE_OBJECTIVE!r}, wanted {objective!r}")
    present = [k for k in OBJECTIVE_OVERRIDES if k in os.environ]
    if present:
        raise RuntimeError(f"objective overrides set in the environment: {present}")

    out_dir.mkdir(parents=True, exist_ok=True)
    frame = _load_csv(tenant_csv)
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="rr6_train_") as work:
        outside_repo(work)
        csv_path = os.path.join(work, "readings.csv")
        omitted = write_readings_csv(frame, csv_path)
        result = train_shadow_model(csv_path, work, seed)
        windows = training_windows(os.path.join(work, "pass1_clean.csv"), result.ranges)
    train_seconds = time.time() - started

    model = result.detector.trained_model
    collapse = collapse_metrics(model, windows)
    ckpt_path = out_dir / "checkpoint.pt"
    save_shadow_checkpoint(result.detector, str(ckpt_path), {"research": "RR-6", "seed": seed})
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)

    summary = {
        "objective_env": objective,
        "seed": seed,
        "rows": int(len(frame)),
        "imputed_channels_omitted": omitted,
        "pass1": pass1_summary(result.pass1),
        "training_settings": ckpt.get(config.VAE_TRAINING_SETTINGS_KEY),
        "model_config": ckpt.get("model_config"),
        "stored_calibration_threshold": float(ckpt.get("loss")),
        "collapse": collapse,
        "state_sha256": state_digest(model),
        "torch_version": torch.__version__,
        "torch_threads": torch.get_num_threads(),
        "train_seconds": round(train_seconds, 1),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--objective", required=True, choices=["legacy", "elbo_sum"])
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)

    from tests.research.injection.corpus import tenant_csv_path

    out_dir = outside_repo(args.out_dir)
    summary = train(args.objective, args.seed, out_dir, tenant_csv_path())
    print(json.dumps({k: summary[k] for k in ("objective_env", "seed", "train_seconds", "state_sha256")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
