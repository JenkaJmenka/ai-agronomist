"""
Configuration constants for the AI Agronomist platform.

This module centralizes all hyperparameters and configuration values used
by the LSTM-VAE model and the Synthetic Data Generator to ensure
consistency and reproducibility across the pipeline.

All values are designed to be used by:
- src/models/data_generator.py
- src/models/lstm_vae.py
"""

import logging
import os
import torch
from typing import Dict, Iterable, List, Optional, Tuple


def _select_device() -> str:
    """Return the best available compute device.

    Priority: FORCE_DEVICE env var > CUDA > CPU.

    MPS (Apple Silicon) is intentionally skipped — PyTorch's MPS backend does
    not fully support the ModuleList-of-single-layer-LSTM pattern used by
    LSTMVAE, which causes "Placeholder storage has not been allocated on MPS
    device!" at runtime.  Set FORCE_DEVICE=mps to opt in once a future
    PyTorch release resolves the issue.
    """
    import os as _os
    forced = _os.environ.get("FORCE_DEVICE", "").strip().lower()
    if forced:
        return forced
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


DEVICE: str = _select_device()

# CPU PyTorch threading. LSTM matmuls dominate cold-start training and
# portion scoring, and PyTorch sizes its intra-op pool from the HOST's cores.
# Inside a container that is wrong: on 2026-11-29 the production API
# container reported 48 CPUs (os.cpu_count) with a cgroup quota of 8
# (/sys/fs/cgroup/cpu.max = "800000 100000"); torch ran 48 threads and a
# cold-start training did not finish in 12 min, while with 2 threads it took
# 53 s. So the default is the effective CPU allowance (cgroup quota, CPU
# affinity, cpu_count: the smallest), floored to >= 1 and capped at
# TORCH_MAX_THREADS_DEFAULT. Env TORCH_NUM_THREADS overrides; 0 leaves
# PyTorch's own default.

#: Cap on the default intra-op thread count. Measured 2026-11-29 on a 2-CPU
#: box (tenant_1 scratch DB, 104921 rows; shadow checkpoint), wall seconds
#: for shadow_retrain_cold_start.py, two runs each: 1 thread 14.7/13.8,
#: 2 threads 13.1/12.7, 4 threads 16.7/17.3; one live-like batch-1 forward
#: pass: 0.61 / 0.82 / 3.9 ms. The model is small (hidden 64/32), so a
#: second thread gains ~8% on training and nothing on ticks, and every
#: thread past the CPUs available costs far more than it can gain. 4 could
#: not be measured without oversubscription there, so the cap stays at the
#: largest count shown to help, which is also the count measured in
#: production (53 s). It leaves the rest of the quota to the event loop and
#: the rule stages.
TORCH_MAX_THREADS_DEFAULT: int = 2

#: Inter-op pool size. The models here run one op graph at a time (no
#: torch.jit.fork), so a pool sized from the host's cores (48 in production)
#: only adds idle threads. Env TORCH_NUM_INTEROP_THREADS overrides; 0 leaves
#: PyTorch's default.
TORCH_NUM_INTEROP_THREADS: int = int(os.environ.get("TORCH_NUM_INTEROP_THREADS", "1"))

#: cgroup filesystem root read for the CPU quota (v2 ``cpu.max``, v1
#: ``cpu/cpu.cfs_quota_us`` + ``cpu.cfs_period_us``).
CGROUP_ROOT: str = "/sys/fs/cgroup"


def _read_text(path: str) -> "str | None":
    """File contents stripped, or None when unreadable."""
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return None


def cgroup_cpu_quota(cgroup_root: str = CGROUP_ROOT) -> "float | None":
    """CPUs allowed by the cgroup CPU quota, or None when there is no quota.

    cgroup v2: ``<root>/cpu.max`` holds ``"<quota> <period>"`` or
    ``"max <period>"``. cgroup v1 (fallback): ``cpu.cfs_quota_us`` (``-1`` =
    no quota) and ``cpu.cfs_period_us`` under ``<root>/cpu``,
    ``<root>/cpu,cpuacct`` or ``<root>``. Unreadable or malformed files count
    as no quota.
    """
    v2 = _read_text(os.path.join(cgroup_root, "cpu.max"))
    if v2 is not None:
        parts = v2.split()
        try:
            if len(parts) == 2 and parts[0] != "max" and float(parts[1]) > 0:
                return float(parts[0]) / float(parts[1])
        except ValueError:
            pass
        return None
    for sub in ("cpu", "cpu,cpuacct", ""):
        base = os.path.join(cgroup_root, sub) if sub else cgroup_root
        quota = _read_text(os.path.join(base, "cpu.cfs_quota_us"))
        period = _read_text(os.path.join(base, "cpu.cfs_period_us"))
        if quota is None or period is None:
            continue
        try:
            q, p_ = float(quota), float(period)
        except ValueError:
            return None
        return q / p_ if q > 0 and p_ > 0 else None
    return None


def effective_cpu_count(cgroup_root: str = CGROUP_ROOT) -> int:
    """CPUs this process may actually use: min of cpu_count, affinity, cgroup quota; >= 1."""
    counts = [os.cpu_count() or 1]
    if hasattr(os, "sched_getaffinity"):
        try:
            counts.append(len(os.sched_getaffinity(0)))
        except OSError:
            pass
    quota = cgroup_cpu_quota(cgroup_root)
    if quota is not None:
        counts.append(int(quota))  # floor: a 1.5-CPU quota cannot keep 2 threads busy
    return max(1, min(counts))


def default_torch_num_threads(cgroup_root: str = CGROUP_ROOT) -> int:
    """Default intra-op thread count: effective CPUs, capped at TORCH_MAX_THREADS_DEFAULT."""
    return max(1, min(effective_cpu_count(cgroup_root), TORCH_MAX_THREADS_DEFAULT))


#: Where TORCH_NUM_THREADS came from, for the one startup log line.
_TORCH_NUM_THREADS_ENV: str = os.environ.get("TORCH_NUM_THREADS", "").strip()
TORCH_NUM_THREADS_SOURCE: str = "env" if _TORCH_NUM_THREADS_ENV else "cpu_quota"
TORCH_NUM_THREADS: int = (
    int(_TORCH_NUM_THREADS_ENV) if _TORCH_NUM_THREADS_ENV else default_torch_num_threads()
)


def _env_flag(name: str, default: bool) -> bool:
    """Parse a boolean env var (1/true/yes/on -> True), falling back to *default*."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# Toggle for the PROFILE phase-timing logs emitted by src/utils/profiling.py.
# Enabled by default so the upload -> train -> find pipeline can be measured in
# production; set PROFILE_LOGGING_ENABLED=0 (or false/no/off) on the service to
# silence it once tuning is done — no code change, just a restart.
PROFILE_LOGGING_ENABLED: bool = _env_flag("PROFILE_LOGGING_ENABLED", True)

# LSTM-VAE env switch (ADR-055 D-B1). True (default) runs the LSTM-VAE as
# today; False skips LSTM scoring, cold-start training and online learning
# while the rules and the site detectors keep running. Only 0/false/no/off
# (case-insensitive, stripped) turn it off; unset, empty or 1/true/yes/on keep
# it on; any other value keeps it on and logs one warning, so a typo never
# changes behaviour (deliberately NOT _env_flag, which maps unknown -> False).
# Read once at import. Set it on the api AND the worker service. Consumers read
# the module attribute src.config.LSTM_VAE_ENABLED at call time (no
# `from src.config import LSTM_VAE_ENABLED`), so tests can monkeypatch it.
LSTM_VAE_ENABLED_ENV: str = "LSTM_VAE_ENABLED"


def lstm_vae_enabled_from_env(raw: Optional[str]) -> bool:
    """Parse the raw LSTM_VAE_ENABLED value (pure: reads no env, no global)."""
    if raw is None:
        return True
    value = raw.strip().lower()
    if not value:
        return True
    if value in ("0", "false", "no", "off"):
        return False
    if value in ("1", "true", "yes", "on"):
        return True
    logging.getLogger(__name__).warning(
        "%s=%r is not a recognised boolean; the LSTM-VAE stays on",
        "LSTM_VAE_ENABLED",
        raw,
    )
    return True


LSTM_VAE_ENABLED: bool = lstm_vae_enabled_from_env(os.environ.get(LSTM_VAE_ENABLED_ENV))
# ADR-059 D3: switch-off reason (upload threshold_method/training_skipped_reason, live lstm_skip_reason); no src.api import
LSTM_DISABLED_REASON: str = "lstm_disabled"

# =============================================================================
# Reproducibility & Global Settings
# =============================================================================
RANDOM_SEED: int = 42
# Note: Using 42 as standard seed for reproducibility

# =============================================================================
# LSTM-VAE Model Architecture
# =============================================================================
# The number of features per time step (temperature, humidity, CO2, light)
INPUT_DIM: int = 4

# The length of each input sequence
SEQ_LEN: int = 20

# The dimensionality of the latent space bottleneck
LATENT_DIM: int = 8

# List of dimensions for the hidden LSTM layers
HIDDEN_DIMS: List[int] = [64, 32]

# Derived from HIDDEN_DIMS
NUM_LAYERS: int = len(HIDDEN_DIMS)

# Dropout probability for regularization
DROPOUT_RATE: float = 0.2

# Weight of the KL divergence term in the VAE loss function
BETA: float = 0.1

# -----------------------------------------------------------------------------
# LSTM-VAE training objective (backlog 9c — posterior collapse)
# -----------------------------------------------------------------------------
# Every LSTM-VAE trained before 9c collapsed: KL per latent dim ~0, encoder mu
# constant across windows, and reconstruction identical with mu, z = 0 or a
# shuffled mu. Two causes, both measured on the tenant corpus:
#
# 1. Loss scale. The legacy loss is the per-ELEMENT mean MSE plus beta times
#    the KL SUMMED over latent dims. A window has SEQ_LEN * INPUT_DIM = 80
#    elements, so the KL is weighted 80x heavier than in a per-window ELBO.
#    With [0, 1] min-max inputs the whole reconstruction term is at most the
#    input variance (~0.03), while carrying even 1 nat in the latent costs
#    beta * 1 = 0.1: using the latent can never pay, and collapse is the
#    optimum, not an optimiser failure. A legacy run at 5x the epochs still
#    collapses. ``"sum"`` sums the squared error over the window (mean over
#    the batch), the reduction the KL already uses.
# 2. Optimisation. At init the encoder barely distinguishes windows, and the
#    first ~40 Pass-2 steps (gradient norm ~50 under ``"sum"``) can saturate
#    the encoder LSTM into a constant code it never leaves — reproduced with
#    beta = 0 at 50 epochs. Clipping the gradient norm (as ``VAETrainer``
#    already does) prevents it, and the escape from the "reconstruct the mean"
#    plateau takes ~15-25 epochs, more than Pass 2's legacy 10.
#
# Selected as one named objective so a shadow retrain flips one variable:
# ``VAE_OBJECTIVE=elbo_sum``. Each setting can still be overridden on its own.
# The default stays ``legacy`` so existing checkpoints, the threshold they
# carry and every scoring path are unchanged until a retrain is activated.
# The settings a model was trained with are stored in its checkpoint under
# ``VAE_TRAINING_SETTINGS_KEY``.
VAE_OBJECTIVE_LEGACY: str = "legacy"
VAE_OBJECTIVE_ELBO_SUM: str = "elbo_sum"
VAE_LOSS_REDUCTION_MEAN: str = "mean"
VAE_LOSS_REDUCTION_SUM: str = "sum"
VAE_LOSS_REDUCTIONS: Tuple[str, ...] = (VAE_LOSS_REDUCTION_MEAN, VAE_LOSS_REDUCTION_SUM)

_VAE_OBJECTIVES: Dict[str, Dict[str, object]] = {
    VAE_OBJECTIVE_LEGACY: {
        "loss_reduction": VAE_LOSS_REDUCTION_MEAN,
        "pass2_epochs": 10,
        "pass2_grad_clip": 0.0,
    },
    VAE_OBJECTIVE_ELBO_SUM: {
        "loss_reduction": VAE_LOSS_REDUCTION_SUM,
        "pass2_epochs": 30,
        "pass2_grad_clip": 1.0,
    },
}

VAE_OBJECTIVE: str = os.environ.get("VAE_OBJECTIVE", VAE_OBJECTIVE_LEGACY).strip().lower()
if VAE_OBJECTIVE not in _VAE_OBJECTIVES:
    raise ValueError(
        f"VAE_OBJECTIVE={VAE_OBJECTIVE!r} is not one of {sorted(_VAE_OBJECTIVES)}"
    )
_VAE_OBJECTIVE_DEFAULTS: Dict[str, object] = _VAE_OBJECTIVES[VAE_OBJECTIVE]

# Reconstruction reduction for ``LSTMVAE.loss_function``: "mean" (legacy,
# per element) or "sum" (over the window's SEQ_LEN x INPUT_DIM elements).
VAE_LOSS_REDUCTION: str = os.environ.get(
    "VAE_LOSS_REDUCTION", str(_VAE_OBJECTIVE_DEFAULTS["loss_reduction"])
).strip().lower()

# Cold-start Pass-2 training epochs (was the module constant _TRAIN_EPOCHS=10).
BOOTSTRAP_PASS2_EPOCHS: int = int(
    os.environ.get("BOOTSTRAP_PASS2_EPOCHS", str(_VAE_OBJECTIVE_DEFAULTS["pass2_epochs"]))
)

# Cold-start Pass-2 gradient-norm clip; 0 disables clipping (legacy).
BOOTSTRAP_PASS2_GRAD_CLIP: float = float(
    os.environ.get("BOOTSTRAP_PASS2_GRAD_CLIP", str(_VAE_OBJECTIVE_DEFAULTS["pass2_grad_clip"]))
)

# Checkpoint key for the training settings a model was trained with.
VAE_TRAINING_SETTINGS_KEY: str = "training_settings"

# =============================================================================
# Training Hyperparameters
# =============================================================================
# Number of training samples processed in one iteration
BATCH_SIZE: int = 32

# Initial learning rate for the optimizer
LEARNING_RATE: float = 1e-3

# Total number of training epochs
NUM_EPOCHS: int = 100

# L2 regularization coefficient applied by the optimizer
WEIGHT_DECAY: float = 1e-5

# Number of epochs without validation improvement before stopping early
EARLY_STOPPING_PATIENCE: int = 10

# Proportion of data held out for validation during training
VALIDATION_SPLIT: float = 0.2

# =============================================================================
# Filesystem Paths
# =============================================================================
# Directories for model checkpoints, generated data, and training logs
PATHS: dict = {
    "checkpoint_dir": "models/checkpoints/",
    "data_dir": "data/synthetic/",
    "log_dir": "logs/tensorboard/",
}

# Directory where per-customer fine-tuned model checkpoints are saved.
# Override via CUSTOMER_MODEL_DIR env var (e.g. point at a persistent volume
# in containerised deploys, or at tmp_path in tests).
CUSTOMER_MODEL_DIR: str = os.environ.get("CUSTOMER_MODEL_DIR", "models/")

# =============================================================================
# Synthetic Data Generation & Normalization
# =============================================================================
# Total number of synthetic sequences to generate
NUM_SAMPLES: int = 1000

# The range for normalized sensor data [0, 1]
NORM_MIN: float = 0.0
NORM_MAX: float = 1.0

# Physical bounds for sensor readings (unnormalized)
TEMP_RANGE: Tuple[float, float] = (20.0, 30.0)      # Celsius
HUMIDITY_RANGE: Tuple[float, float] = (50.0, 80.0)  # Percentage
CO2_RANGE: Tuple[float, float] = (300.0, 500.0)     # ppm
# Canonical light unit: W/m² (solar irradiance).
# The comment "lux" on this constant was incorrect — the numeric band matches
# solar irradiance in W/m², not lux (0-1000 lux is near-darkness; clear-sky
# greenhouse solar irradiance reaches 1000-1200 W/m²).  The upper bound is
# raised from 1000.0 to 1200.0 to accommodate measured clear-sky peaks
# (fixture max: 1019.98 W/m² on 2026-07-02).  All callers must supply and
# interpret light values in W/m².  See LIGHT_CANONICAL_UNIT below.
LIGHT_RANGE: Tuple[float, float] = (0.0, 1200.0)    # W/m² irradiance

# Single source of truth for the canonical physical unit of the light channel.
LIGHT_CANONICAL_UNIT: str = "W/m²"

# Conversion factors from non-canonical units to W/m².
# Source (lux): CIE S 010/E luminous efficacy for standard daylight (D65),
#   ~120 lm/W → 1 lux ≈ 1/120 W/m².
# Source (PPFD): Thimijan & Heins (1983), PAR 400-700 nm band;
#   1 W/m² ≈ 4.57 µmol·m⁻²·s⁻¹ → 1 µmol·m⁻²·s⁻¹ ≈ 1/4.57 W/m².
LIGHT_LUX_TO_W_PER_M2: float = 1.0 / 120.0
LIGHT_PPFD_TO_W_PER_M2: float = 1.0 / 4.57

# Metadata for sensor identification
SENSOR_NAMES: List[str] = ["temperature", "humidity", "co2", "light"]

SENSOR_UNITS: Dict[str, str] = {
    "temperature": "°C",
    "humidity": "%",
    "co2": " ppm",
    "light": " W/m²",  # canonical unit; see LIGHT_CANONICAL_UNIT
}

# =============================================================================
# Synthetic Signal Generation Parameters
# =============================================================================
# Tunable signal-shape and noise constants used by SyntheticDataGenerator to
# build the per-channel diurnal/trend signals plus Gaussian sensor noise.
# These are externalized here so the generator contains no magic numbers.

# Divisor applied to a channel's (high - low) span to derive its sine amplitude.
AMPLITUDE_DIVISOR: float = 4.0

# Temperature channel: diurnal sine frequency and additive noise std.
TEMP_SINE_FREQ: float = 0.2
TEMP_NOISE_STD: float = 0.5

# Humidity channel: inverse-coupling factor to temperature and noise std.
HUMIDITY_COUPLING_FACTOR: float = 0.5
HUMIDITY_NOISE_STD: float = 1.0

# CO2 channel: upward trend slope (per time step) and noise std.
CO2_TREND_SLOPE: float = 0.1
CO2_NOISE_STD: float = 5.0

# Light channel: day/night sine amplitude, sine frequency and noise std.
LIGHT_AMPLITUDE: float = 400.0
LIGHT_SINE_FREQ: float = 0.1
LIGHT_NOISE_STD: float = 50.0

# Moving-average window size used to smooth raw signals into continuous series.
SMOOTHING_KERNEL_SIZE: int = 3

# =============================================================================
# Aggregated Configuration Dictionaries
# =============================================================================
# These dicts are derived from the flat constants above and provide a grouped
# view of the configuration consumed by the model, training, and data layers.
MODEL_CONFIG: dict = {
    "input_dim": INPUT_DIM,
    "hidden_dims": HIDDEN_DIMS,
    "latent_dim": LATENT_DIM,
    "seq_len": SEQ_LEN,
    "beta": BETA,
    "dropout": DROPOUT_RATE,
}

TRAINING_CONFIG: dict = {
    "epochs": NUM_EPOCHS,
    "batch_size": BATCH_SIZE,
    "learning_rate": LEARNING_RATE,
    "weight_decay": WEIGHT_DECAY,
    "early_stopping_patience": EARLY_STOPPING_PATIENCE,
    "validation_split": VALIDATION_SPLIT,
}


DATA_CONFIG: dict = {
    "num_sequences": NUM_SAMPLES,
    "seq_len": SEQ_LEN,
    "input_dim": INPUT_DIM,
    "random_seed": RANDOM_SEED,
}

# =============================================================================
# Anomaly Detection and Post-Processing
# =============================================================================
ANOMALY_THRESHOLD: float = 0.8
ANOMALY_SCALING_FACTOR: float = 2.0

# Cold-run CSV upload inference (/api/inference/upload)
COLD_RUN_THRESHOLD_METHOD: str = "percentile"
COLD_RUN_PERCENTILE: float = 99.9
COLD_RUN_MIN_ANOMALIES: int = 1
COLD_RUN_BASELINE_FRACTION: float = 0.2

# Absolute anomalousness gate layered on top of the file-relative threshold
# above.  COLD_RUN_PERCENTILE is a quantile of the uploaded file's own scores,
# so it flags 0.1 % of ANY file by construction -- a clean 105 120-row year
# yields ~105 "anomalies" and a 10x larger file yields 10x more.  The gate
# raises the threshold to median + z * MAD of the same scores, which tracks how
# far the tail sits from the bulk instead of how many rows there are: a clean
# file then yields zero hits and a file with N genuine faults yields ~N.
#
# Enabled by default.  It only ever RAISES the threshold, so enabling it can
# never add anomalies.  Measured 2026-11-23 on the tenant year corpus: the
# percentile threshold (p99.9) produced 105 LSTM alerts on a 105k-row file,
# all in the December fault period; the robust gate (z=5.5) produced 0 on
# the same file, on the July fixture, and on the December stuck fixture.
# The LSTM score distribution (median 0.076, max 0.211) is too narrow for
# any MAD-based gate to separate faults from clean data: the LSTM is a
# score shown to operators, not an alert source on the upload path.
# Set COLD_RUN_ROBUST_GATE_ENABLED=0 to restore the percentile-only mode.
COLD_RUN_ROBUST_GATE_ENABLED: bool = _env_flag("COLD_RUN_ROBUST_GATE_ENABLED", True)
# Robust z-score a raw score must clear above the bulk of the distribution.
# Matches COLD_RUN_STAT_Z_MIN so both cold-run detectors agree on how far out
# "anomalous" starts.
COLD_RUN_ROBUST_GATE_Z: float = float(os.environ.get("COLD_RUN_ROBUST_GATE_Z", "5.5"))
# Hours after FaultWindow.release_ts (first non-frozen sample) during which
# statistical hits on the faulted channel are suppressed.  Distinct from
# baseline exclusion, which ends at last_frozen_ts.
#
# Rationale: after a stuck fault releases, the rolling baseline
# (window=288, min_periods=72) needs 72 valid samples to produce a non-NaN
# rolling mean.  At the fixture's 5-min cadence, 72 samples ≈ 6.0 h wall-
# clock.  Measured on the Dec stuck-fault fixture: 73 valid samples / 6.08 h
# for the last release (12-25 08:55 → first non-NaN at 15:00).  N = 6 h
# covers the measured blind time within one sample.
COLD_RUN_STAT_POST_RELEASE_SUPPRESS_HOURS: float = 6.0

# Rolling-window statistical detection (5-min data → 288 = 24 h).
COLD_RUN_STAT_ROLLING_WINDOW: int = 288
COLD_RUN_STAT_Z_MIN: float = 5.5
COLD_RUN_STAT_MIN_CONSECUTIVE: int = 3
COLD_RUN_STAT_USE_IQR: bool = False
# Substrings that identify a column as excluded from statistical detection.
# A column whose lowered name contains any of these tokens is excluded from
# rolling-z scoring on the upload path, even when it also matches an include
# token (temp/humid/deficit/wind) in src/models/cold_run_detector.py.
#
# The list is deliberately narrow.  It covers actuator positions (screen,
# vent), diurnal or weather signals that a rolling z-score reads as faults
# (light, rain), and the climate-computer heating setpoint.  The include
# tokens already keep plain screen/vent/light/rain columns out; these
# exclusions catch names that carry an include token as well (for example a
# vent or screen channel whose name contains "temp").
#
# "heating" is excluded because calculated_heating_temp is a setpoint, not a
# measurement.  Measured 2026-11-23 on the production upload path over the
# tenant year: 27 statistical hits, all 27 in December, inside the fault
# window -- knock-on effects of that fault, not independent evidence.  On
# tests/fixtures/native_dec_stuck_fault.csv it accounts for 27 of 102 hits.
#
# Pipe temperatures, outdoor temperature, wind speed and plant temperature are
# NOT excluded.  Acceptance tests depend on their excursions (pipe_1 in the
# fixture-A recovery-tag test, outdoor_temp hits), and on the tenant year
# their hits (total / December / rest) are pipe_2 91/60/31, pipe_1 55/36/19,
# plant 16/10/6, outdoor 5/0/5, wind 5/0/5 -- mostly in the fault month, or few.
#
# Vendor-agnostic: the tokens are physical-role keywords, not vendor column
# names.  Columns are matched after csv_adapter canonicalization (_clean_col_name
# + _canonicalize_raw_column), which strips vendor prefixes and unit suffixes.
COLD_RUN_STAT_EXCLUDE_SUBSTRINGS: Tuple[str, ...] = (
    "light",     # diurnal signal (solar cycle)
    "rain",      # outdoor weather (rain sensor)
    "screen",    # actuator (screen position)
    "vent",      # actuator (vent opening)
    "heating",   # climate-computer setpoint (calculated_heating_temp)
)
# Rows sampled from the head of an uploaded CSV to calibrate adaptive sensor
# ranges before the single scoring pass (bounds upload memory on large files).
# Override via ADAPTIVE_RANGE_SAMPLE_ROWS env var.
ADAPTIVE_RANGE_SAMPLE_ROWS: int = int(os.environ.get("ADAPTIVE_RANGE_SAMPLE_ROWS", "20000"))

# Maximum number of pipeline instances kept in the LRU cache.
# Override via MAX_PIPELINE_CACHE_SIZE env var (e.g. set to 1 on memory-constrained hosts).
MAX_PIPELINE_CACHE_SIZE: int = int(os.environ.get("MAX_PIPELINE_CACHE_SIZE", "1"))

# Maximum number of AnomalyMetrics detection events held in the bounded deque.
# Older events are automatically evicted when the cap is reached.
MAX_METRICS_RETENTION_EVENTS: int = 10000

# =============================================================================
# Anomaly Embeddings (Gap 1 — Vector Embeddings)
# =============================================================================
# An embedding whose latent-space uncertainty (mean std) is below this value
# is considered a confident representation of the anomaly.
EMBEDDING_CONFIDENCE_THRESHOLD: float = 0.15

# Default number of KMeans clusters when grouping anomaly embeddings.
DEFAULT_EMBEDDING_CLUSTERS: int = 5

# Default number of neighbors returned by nearest-embedding search.
DEFAULT_NEAREST_NEIGHBORS: int = 5

# Cumulative PCA variance ratio used to estimate effective dimensionality.
PCA_VARIANCE_TARGET: float = 0.95

# Output dimensionality for visualization projections (t-SNE / UMAP).
PROJECTION_COMPONENTS_2D: int = 2

# Size of the HNSW candidate list kept during a similarity search, applied per
# query by src/db/vector_search.py. Trades query latency for recall; must be >= k.
# Measured recall@10 on 30k incidents (see alembic/versions/023_*.py):
# pgvector's default of 40 gives 98.3%, 100 gives 100%. PostgreSQL only —
# the SQLite fallback computes distances exactly in Python and ignores this.
HNSW_EF_SEARCH: int = 100

# =============================================================================
# Online Learning (Gap 3 — Online Learning Pipeline)
# =============================================================================
# SGD step size for streaming fine-tuning (much smaller than offline
# LEARNING_RATE to avoid destabilizing the pretrained model).
ONLINE_LEARNING_RATE: float = 1e-4

# Momentum for the online SGD optimizer (helps with noisy streaming gradients).
ONLINE_SGD_MOMENTUM: float = 0.9

# Maximum number of sequences retained in the general replay buffer.
REPLAY_BUFFER_CAPACITY: int = 1000

# Maximum number of sequences retained in the specialized anomaly buffer.
ANOMALY_BUFFER_CAPACITY: int = 100

# Perform one online SGD update every N observed sequences.
ONLINE_UPDATE_INTERVAL: int = 50

# Mini-batch size sampled from the replay buffer per online update.
ONLINE_BATCH_SIZE: int = 32

# Elastic Weight Consolidation regularization strength (lambda).
EWC_LAMBDA: float = 0.4

# EWC activation: sequences an online learner must observe before its Fisher
# information is computed (once) from the replay buffer, and how many
# mini-batches to average over. Until then the penalty is 0 — forgetting
# protection then rests only on the small LR, grad clipping, and replay mix.
EWC_FISHER_WARMUP_SAMPLES: int = int(
    os.environ.get("EWC_FISHER_WARMUP_SAMPLES", "200")
)
EWC_FISHER_BATCHES: int = int(os.environ.get("EWC_FISHER_BATCHES", "10"))

# Synaptic Intelligence regularization strength (lambda).
SI_LAMBDA: float = 0.4

# Synaptic Intelligence damping term (xi) preventing division by ~0 deltas.
SI_DAMPING: float = 0.1

# Prioritized replay: priority exponent (0 = uniform, 1 = full prioritization).
PRIORITY_ALPHA: float = 0.6

# Prioritized replay: importance-sampling weight exponent (beta).
IMPORTANCE_WEIGHT_BETA: float = 0.6

# Max global gradient norm during online updates (explosion guard).
GRAD_CLIP_NORM: float = 1.0

# Drift detection: size of the recent-loss comparison window.
DRIFT_WINDOW_SIZE: int = 100

# Drift detection: normalized recent-vs-historical loss increase that
# triggers a drift alert / retraining recommendation.
DRIFT_THRESHOLD: float = 0.3

# Online learner trend analysis: number of most recent losses treated as
# "recent" when compared against the older history.
ONLINE_TREND_WINDOW: int = 50

# Log an INFO line every N online updates (keeps streaming logs quiet).
ONLINE_LOG_EVERY_N_UPDATES: int = 10

# Small epsilon for numerical stability in priority/drift ratio computations.
NUMERICAL_EPSILON: float = 1e-6

# Maximum number of sequences accepted by one /api/learning/observe request.
MAX_OBSERVE_BATCH: int = 256

# Maximum number of masked/unmasked rows fed to the model in a single
# attribution forward pass. Batched attribution builds B*(num_sensors+1)
# rows; this caps each micro-batch to bound peak memory on large batches.
# Override via ATTRIBUTION_MAX_BATCH env var.
ATTRIBUTION_MAX_BATCH: int = int(os.environ.get("ATTRIBUTION_MAX_BATCH", "256"))

# --- Message queue (RabbitMQ) ---------------------------------------------
# Broker URL; on Railway reference the RabbitMQ service's private domain.
RABBITMQ_URL: str = os.environ.get("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
# Unacked messages a worker consumes at once (torch inference is heavy; keep low).
MQ_PREFETCH_COUNT: int = int(os.environ.get("MQ_PREFETCH_COUNT", "2"))
# Delivery attempts before a message is parked in the dead-letter queue.
MQ_MAX_RETRIES: int = int(os.environ.get("MQ_MAX_RETRIES", "3"))
# Delay between retries, applied via TTL-backed retry queues.
MQ_RETRY_DELAY_MS: int = int(os.environ.get("MQ_RETRY_DELAY_MS", "30000"))
# Hard per-message handler deadline: a hung handler (e.g. a wedged DB call)
# must surface as a visible retry, never a silent prefetch-window jam.
MQ_HANDLER_TIMEOUT_SECONDS: float = float(os.environ.get("MQ_HANDLER_TIMEOUT_SECONDS", "600"))
# Retraining legitimately runs long — separate, generous deadline.
MQ_RETRAIN_HANDLER_TIMEOUT_SECONDS: float = float(
    os.environ.get("MQ_RETRAIN_HANDLER_TIMEOUT_SECONDS", "3600")
)
# Upload preparation (cold-start train + portion production) runs on the worker
# and can take minutes; deadline sits between the portion (600s) and retrain
# (3600s) timeouts so a hung prep surfaces as a visible retry, never a jam.
MQ_PREPARE_HANDLER_TIMEOUT_SECONDS: float = float(
    os.environ.get("MQ_PREPARE_HANDLER_TIMEOUT_SECONDS", "1800")
)
# Backstop stale-prepare sweep: an upload job stuck 'preparing' (or 'running'
# with total_portions NULL) with no activity for this long is treated as lost
# (prepare message never delivered / DLQ hook failed) and failed, its blob
# deleted. Kept safely above the prepare handler timeout + retry budget so it
# never fails legitimately in-flight preparation.
STALE_PREPARE_MINUTES: int = int(os.environ.get("STALE_PREPARE_MINUTES", "45"))
# Watchdog cadence: exit for a clean container restart when the MQ connection
# or any consumer channel dies (aio-pika channel restore can fail after a
# broker restart, leaving a zombie process that consumes nothing).
MQ_WATCHDOG_INTERVAL_SECONDS: float = float(os.environ.get("MQ_WATCHDOG_INTERVAL_SECONDS", "60"))
# AMQP heartbeat interval negotiated with the broker. Default broker-side is
# 60s — too tight around CPU-heavy inference; brief event-loop stalls must not
# get the connection reset ('Connection reset by peer' requeue loops).
MQ_HEARTBEAT_SECONDS: int = int(os.environ.get("MQ_HEARTBEAT_SECONDS", "300"))
# Rows per upload portion message (~1 MB JSON for typical sensor CSVs).
UPLOAD_PORTION_ROWS: int = int(os.environ.get("UPLOAD_PORTION_ROWS", "5000"))
# Sequences per online-learning portion message.
ONLINE_PORTION_SEQUENCES: int = int(os.environ.get("ONLINE_PORTION_SEQUENCES", "64"))
# Rows per DB page when a retrain job streams training data.
RETRAIN_PORTION_ROWS: int = int(os.environ.get("RETRAIN_PORTION_ROWS", "10000"))
# Files at or below this row count keep the synchronous upload path.
UPLOAD_SYNC_MAX_ROWS: int = int(os.environ.get("UPLOAD_SYNC_MAX_ROWS", "20000"))

# Hard cap on rows returned by any /api/readings list endpoint.
READINGS_MAX_ROWS: int = int(os.environ.get("READINGS_MAX_ROWS", "50000"))
# Default landing-page window for the Monitoring dashboard (item C2).
READINGS_RECENT_HOURS: int = int(os.environ.get("READINGS_RECENT_HOURS", "24"))

# =============================================================================
# Anomaly Attribution (Phase 1.9.1 Week 1 — Anomaly Attributor)
# =============================================================================
# Minimum normalized contribution for a sensor to be reported as "affected".
ATTRIBUTION_AFFECTED_SENSOR_THRESHOLD: float = 0.15

# Scale applied to the maximum normalized contribution to derive a confidence
# score (a single sensor dominating at >=50% maps to confidence 1.0).
ATTRIBUTION_CONFIDENCE_SCALE: float = 2.0

# Minimum absolute mean deviation (in normalized sensor units) for a sensor
# to be mentioned in the natural-language attribution explanation.
EXPLANATION_DEVIATION_THRESHOLD: float = 0.1

# Maximum page size accepted by /api/learning/history queries.
MAX_HISTORY_LIMIT: int = 1000

# =============================================================================
# Pattern Detection (Phase 1.9.1 Week 1 — Pattern Detector)
# =============================================================================
# Minimum sequence length (time steps) accepted by the pattern detector;
# variance and correlation are undefined on shorter sequences.
PATTERN_MIN_SEQ_LEN: int = 2

# DRIFT: a sensor is "stuck" when its in-sequence variance falls below this
# fraction of its baseline variance.
PATTERN_DRIFT_VARIANCE_RATIO: float = 0.01

# SPIKE: |z-score| above this marks a point as an outlier.
PATTERN_SPIKE_Z_THRESHOLD: float = 3.0

# SPIKE: outliers must span at most this fraction of the sequence to count as
# a *sudden* spike (longer excursions are sustained shifts, not spikes).
PATTERN_SPIKE_MAX_DURATION_FRACTION: float = 0.25

# SPIKE: peak z-score reaching THRESHOLD * SCALE maps to spike score 1.0.
PATTERN_SPIKE_SCORE_SCALE: float = 2.0

# DEPENDENCY: a pairwise |corr_now - corr_baseline| above this flags the pair
# (and both its sensors) as a broken dependency.
PATTERN_DEPENDENCY_PAIR_THRESHOLD: float = 0.5

# LAG: maximum cross-correlation shift (time steps) searched in each direction.
PATTERN_LAG_MAX_STEPS: int = 5

# LAG: minimum sequence length for a meaningful cross-correlation search.
PATTERN_LAG_MIN_SEQ_LEN: int = 10

# LAG: sequence length is divided by this value to derive the lag search
# window (ensures the search window scales with sequence length).
PATTERN_LAG_WINDOW_FRACTION: int = 4

# LAG: only sensor pairs at least this correlated in the baseline are
# candidates for lag detection ("normally correlated but delayed").
PATTERN_LAG_MIN_BASELINE_CORRELATION: float = 0.5

# LAG: |cross-correlation| at the best non-zero shift must reach this value.
PATTERN_LAG_MIN_CORRELATION: float = 0.5

# LAG: the best non-zero shift must beat the zero-shift correlation by this
# margin (otherwise the signals are simply aligned).
PATTERN_LAG_IMPROVEMENT_MARGIN: float = 0.2

# SATURATION: boundary band width as a fraction of the baseline value range;
# readings within this band of the baseline min/max count as "at boundary".
PATTERN_SATURATION_BOUNDARY_TOLERANCE: float = 0.02

# SATURATION: fraction of time steps a sensor must spend at a boundary to be
# considered saturated/railed.
PATTERN_SATURATION_FRACTION_THRESHOLD: float = 0.9

# CYCLIC: minimum sequence length for a usable FFT periodicity estimate.
PATTERN_CYCLIC_MIN_SEQ_LEN: int = 20

# CYCLIC: a sensor counts as periodic in the baseline when its dominant
# non-DC frequency holds at least this fraction of total non-DC power.
PATTERN_CYCLIC_MIN_BASELINE_POWER: float = 0.3

# CYCLIC: the cycle is "broken" when the sequence's power fraction at the
# baseline-dominant frequency drops below this ratio of the baseline fraction.
PATTERN_CYCLIC_POWER_DROP_RATIO: float = 0.5

# CASCADE: a sensor participates in a cascade when its mean |z-score| over
# the sequence exceeds this value.
PATTERN_CASCADE_MIN_SENSOR_Z: float = 2.0

# CASCADE: minimum number of simultaneously deviating sensors for a cascade.
PATTERN_CASCADE_MIN_SENSORS: int = 2

# Confidence: gap between the top-2 pattern scores is scaled by this factor
# (a gap of 1/SCALE or larger maps to full confidence 1.0).
PATTERN_CONFIDENCE_GAP_SCALE: float = 2.0

# =============================================================================
# Confidence Scoring (Phase 1.9.1 Week 2 — Confidence Scorer)
# =============================================================================
# Default weights for combining the four confidence signals; must sum to 1.0.
# Tunable per customer based on false-positive feedback.
CONFIDENCE_SIGNAL_WEIGHTS: dict = {
    "recon_error": 0.4,
    "pattern_clarity": 0.3,
    "ensemble_agreement": 0.2,
    "uncertainty": 0.1,
}

# Reconstruction error at this multiple of the baseline error maps to a full
# (1.0) reconstruction-error signal.
CONFIDENCE_ERROR_RATIO_SCALE: float = 3.0

# Expected reconstruction error on normal data, used when the caller does not
# supply a measured baseline error.
CONFIDENCE_DEFAULT_BASELINE_ERROR: float = 0.05

# Total number of detectors in the ensemble; agreement is normalized by this.
CONFIDENCE_ENSEMBLE_SIZE: int = 4

# =============================================================================
# Ensemble Detector (Gap 4)
# =============================================================================
# Weighted vote across lstm_vae, isolation_forest, statistical, correlation.
ENSEMBLE_DETECTOR_WEIGHTS: Dict[str, float] = {
    "lstm_vae": 0.25,
    "isolation_forest": 0.25,
    "statistical": 0.25,
    "correlation": 0.25,
}
ENSEMBLE_ANOMALY_THRESHOLD: float = 0.5
ENSEMBLE_MIN_AGREEMENT: int = 2
ENSEMBLE_LSTM_VAE_THRESHOLD: float = ANOMALY_THRESHOLD
ENSEMBLE_ISOLATION_FOREST_THRESHOLD: float = 0.5
ENSEMBLE_STATISTICAL_THRESHOLD: float = 3.0
ENSEMBLE_CORRELATION_THRESHOLD: float = 0.35

# Max absolute delta when grid-searching ANOMALY_THRESHOLD during retrain.
ACTIVE_LEARNING_MAX_THRESHOLD_DELTA: float = 0.15

# Confidence at or above this threshold is "high confidence" (actionable).
CONFIDENCE_HIGH_THRESHOLD: float = 0.75

# Confidence at or below this threshold is "low confidence" (possibly noise).
CONFIDENCE_LOW_THRESHOLD: float = 0.4

# Ordered (lower-bound, label) pairs for human-readable confidence levels;
# evaluated top-down, anything below the last bound is CONFIDENCE_MIN_LEVEL.
CONFIDENCE_LEVEL_BOUNDS: List[Tuple[float, str]] = [
    (0.85, "very_high"),
    (0.75, "high"),
    (0.6, "medium"),
    (0.4, "low"),
]

# Label for confidence below every CONFIDENCE_LEVEL_BOUNDS lower bound.
CONFIDENCE_MIN_LEVEL: str = "very_low"

# =============================================================================
# Root Cause Analysis (Phase 1.9.1 Week 2 — Root Cause Analyzer)
# =============================================================================
# Minimum normalized attribution contribution for a sensor to be counted as
# "affected" when matching diagnosis rules.
ROOT_CAUSE_ATTRIBUTION_THRESHOLD: float = 0.15

# Fallback confidence when no diagnosis rule matches the anomaly.
ROOT_CAUSE_UNKNOWN_CONFIDENCE: float = 0.5

# More than this many affected sensors triggers the "multi_sensor" cascade
# rule (strict greater-than comparison: 3+ sensors when set to 2).
ROOT_CAUSE_MULTI_SENSOR_MIN: int = 2

# Near-zero variance threshold: sensor variance below this value is evidence
# of a stuck/drifting sensor (used in supporting-evidence gathering).
ROOT_CAUSE_VARIANCE_THRESHOLD: float = 0.001

# =============================================================================
# Recommendation Engine (Phase 1.9.1 Week 2 — Recommendation Engine)
# =============================================================================
# Maximum number of actions returned per severity level.
RECOMMENDATION_MAX_ACTIONS: dict = {"high": 5, "medium": 3, "low": 2}

# Root causes that warrant "urgent" urgency classification.
RECOMMENDATION_URGENT_CAUSES: List[str] = [
    "compressor_failure",
    "power_supply_issue",
    "ventilation_failure",
]

# Substring keywords — a root cause containing any of these requires a
# technician, UNLESS it also matches a "not required" keyword.
RECOMMENDATION_TECH_REQUIRED_KEYWORDS: List[str] = [
    "failure",
    "compressor",
    "power",
]

# Exclusion keywords — sensor-level issues that do NOT need a technician
# even when they contain a "required" keyword (e.g. "sensor_failure").
RECOMMENDATION_TECH_NOT_REQUIRED_KEYWORDS: List[str] = ["sensor"]

# =============================================================================
# Active Learning (Phase 1.9.1 Week 3 — Feedback Loop)
# =============================================================================
# Maximum number of feedback entries retained in the circular buffer.
ACTIVE_LEARNING_FEEDBACK_CAPACITY: int = 1000

# Minimum number of high-quality labels required before retraining.
ACTIVE_LEARNING_MIN_QUALITY_LABELS: int = 20

# Operator accuracy (EMA) must be at or above this to count as "high quality".
ACTIVE_LEARNING_OPERATOR_ACCURACY_THRESHOLD: float = 0.85

# Minimum distinct pattern types in the high-quality set before retraining.
ACTIVE_LEARNING_MIN_PATTERN_TYPES: int = 2

# Cooldown: minimum hours between consecutive retrain triggers.
ACTIVE_LEARNING_MIN_RETRAIN_INTERVAL_HOURS: int = 4

# EMA smoothing factor for operator reliability updates (higher = more weight
# on the latest outcome).
ACTIVE_LEARNING_OPERATOR_ALPHA: float = 0.2

# Default reliability assigned to operators with no recorded outcomes.
ACTIVE_LEARNING_OPERATOR_RELIABILITY_DEFAULT: float = 0.5

# Outcome count below which reliability is dampened toward the default.
ACTIVE_LEARNING_MIN_OPERATOR_SAMPLES: int = 5

# Maximum number of training samples drawn per retrain cycle.
ACTIVE_LEARNING_MAX_TRAINING_SAMPLES: int = 100

# Minimum training samples required to proceed with retraining.
ACTIVE_LEARNING_MIN_TRAINING_SAMPLES: int = 10

# Model improvement (fraction) required to promote a retrained model.
ACTIVE_LEARNING_IMPROVEMENT_THRESHOLD: float = 0.05

# IsolationForest contamination applied when sanitizing training data.
TRAINING_IF_CONTAMINATION: float = 0.05

# Lookback window (days) for recent feedback in retraining decisions.
ACTIVE_LEARNING_FEEDBACK_WINDOW_DAYS: int = 30

# Default operator self-assessed confidence when not provided.
ACTIVE_LEARNING_DEFAULT_OPERATOR_CONFIDENCE: float = 0.8

# =============================================================================
# API Authentication (Phase D — production hardening; Phase 2 credential model)
# =============================================================================
import dataclasses
import json
from typing import FrozenSet, Union

# Deployment environment name. "production" gates behavior that must never
# run with auth disabled — see assert_auth_configured() in src/api/auth.py,
# called at FastAPI startup (not per-request).
#
# Defaults to "production", not "development": a deployment that forgets to
# set this must refuse to start (loud, safe) rather than silently serving
# every tenant-scoped route to anyone. Non-production is the state that must
# be declared explicitly (local dev / CI / tests set ENVIRONMENT=development
# or =test) — see tests/conftest.py and docker-compose.yml for where that
# happens in this repo.
ENVIRONMENT: str = os.environ.get("ENVIRONMENT", "production").strip().lower()

# Railway always sets this (any deployed environment, not just the one named
# "production") even though the app's own ENVIRONMENT var is not guaranteed
# to be configured on every service. Used as a second, independent signal in
# assert_auth_configured() so a deployment can't fail open just because one
# of the two variables was forgotten.
RAILWAY_ENVIRONMENT_NAME: str = os.environ.get("RAILWAY_ENVIRONMENT_NAME", "").strip().lower()

# A credential may be scoped to every tenant ("*") only when caller_type is
# "web": the BFF holds exactly one such credential and resolves the actual
# tenant per-request from the caller's session via the X-Tenant-Id header
# (see src/api/auth.py:require_api_key). An "integration" credential is
# scoped to its own fixed tenant and never accepts a caller-supplied
# tenant override.
_CALLER_TYPES = ("web", "integration")


@dataclasses.dataclass(frozen=True)
class ApiCredential:
    """One issued API credential. Never holds the raw key — only its hash."""

    key_hash: str
    caller_type: str
    name: str
    tenant_ids: Union[FrozenSet[str], str]  # FrozenSet[str], or "*" (web only)
    scopes: FrozenSet[str] = dataclasses.field(default_factory=frozenset)


def _build_credential(key_id: str, raw: dict) -> ApiCredential:
    """Validate and construct one credential entry.

    Raises ``ValueError`` on any malformed field so a bad
    ``API_CREDENTIALS_JSON`` fails the whole startup instead of silently
    dropping or under-scoping a credential.
    """
    missing = [f for f in ("key_hash", "caller_type", "name", "tenant_ids") if f not in raw]
    if missing:
        raise ValueError(f"API credential {key_id!r} missing field(s): {missing}")

    caller_type = raw["caller_type"]
    if caller_type not in _CALLER_TYPES:
        raise ValueError(
            f"API credential {key_id!r} has invalid caller_type {caller_type!r}; "
            f"expected one of {_CALLER_TYPES}"
        )

    tenant_ids_raw = raw["tenant_ids"]
    tenant_ids: Union[FrozenSet[str], str]
    if tenant_ids_raw == "*":
        if caller_type != "web":
            raise ValueError(
                f"API credential {key_id!r}: tenant_ids='*' is only permitted "
                "for caller_type='web'"
            )
        tenant_ids = "*"
    else:
        if not isinstance(tenant_ids_raw, list) or not tenant_ids_raw:
            raise ValueError(
                f"API credential {key_id!r}: tenant_ids must be a non-empty "
                "list of tenant ids, or '*' for caller_type='web'"
            )
        tenant_ids = frozenset(tenant_ids_raw)
        if caller_type == "integration" and len(tenant_ids) != 1:
            raise ValueError(
                f"API credential {key_id!r}: integration credentials must be "
                "scoped to exactly one tenant"
            )

    key_hash = raw["key_hash"]
    if not isinstance(key_hash, str) or len(key_hash) != 64:
        raise ValueError(
            f"API credential {key_id!r}: key_hash must be a 64-char SHA-256 hex digest"
        )

    return ApiCredential(
        key_hash=key_hash.lower(),
        caller_type=caller_type,
        name=raw["name"],
        tenant_ids=tenant_ids,
        scopes=frozenset(raw.get("scopes", [])),
    )


def _parse_api_credentials() -> Dict[str, ApiCredential]:
    """Parse ``API_CREDENTIALS_JSON`` — a JSON object of ``key_id -> credential``.

    Replaces the flat ``TENANT_API_KEYS=tenant:key,...`` map, which had no
    caller-type or scope concept and stored raw keys rather than hashes.
    Nothing is deployed against the old format, so this is a breaking change.

    Credential shape::

        {
          "<key_id>": {
            "key_hash": "<sha256 hex digest of the raw key>",
            "caller_type": "web" | "integration",
            "name": "<human label>",
            "tenant_ids": ["tenant_a", ...] | "*",   # "*" only for caller_type=web
            "scopes": ["..."]                         # optional, defaults to []
          }
        }

    Raises ``ValueError`` (crashing startup) on any malformed entry.
    """
    raw_env = os.environ.get("API_CREDENTIALS_JSON", "").strip()
    if not raw_env:
        return {}
    try:
        parsed = json.loads(raw_env)
    except json.JSONDecodeError as exc:
        raise ValueError(f"API_CREDENTIALS_JSON is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("API_CREDENTIALS_JSON must be a JSON object of key_id -> credential")
    return {key_id: _build_credential(key_id, entry) for key_id, entry in parsed.items()}


# =============================================================================
# EWMA / POT Adaptive Thresholding (SCADA — Phase 2)
# =============================================================================
# Smoothing factor for the EWMA anomaly-score tracker (higher = faster adapt).
EWMA_ALPHA: float = 0.1

# Number of EWMA standard deviations above the mean for the dynamic threshold.
EWMA_K: float = 3.0

# Quantile of the residual buffer used as the initial POT exceedance threshold.
POT_Q: float = 0.90

# Target false-positive rate for the POT/GPD-derived threshold.
POT_FPR: float = 0.001

# Capacity of the POT circular residual buffer.
POT_BUFFER_SIZE: int = 500

# =============================================================================
# Gas Sensor Detection (SCADA — Phase 4)
# =============================================================================
# Column names for gas sensors stored in RawReading.data JSON.
GAS_SENSOR_COLUMNS: List[str] = [
    "c2h4",
    "gas_co2",
    "no",
    "no2",
    "nox",
    "co",
]

# Z-score thresholds for gas anomaly severity classification. Shared with
# cold_run_detector.py, which imports these (not local copies) so the two
# statistical detectors agree on where "warning" becomes "critical".
GAS_Z_WARNING: float = 2.0
GAS_Z_CRITICAL: float = 3.0

# =============================================================================
# SCADA Spike / CUSUM / Dropout Detection (Phase A)
# =============================================================================
# Per-sensor velocity limits for spike detection (units per timestep).
VELOCITY_LIMITS: dict[str, float] = {
    "temperature": 2.0,
    "humidity": 5.0,
    "co2": 50.0,
    "light": 200.0,
}

# CUSUM drift detector parameters (standardised-residual space).
# Names include _SIGMA suffix to document that units are standard deviations,
# not raw sensor units.
# spec ref: K=0.2, H=1.0 (docs/anomaly_framework_spec.md §4); production uses
# K=0.25/H=4.0 for ARL0 ≈ 340 (fewer false drift alarms on live telemetry).
CUSUM_K_SIGMA: float = float(os.environ.get("CUSUM_K_SIGMA", "0.25"))   # production-sensitive: detects 0.5σ shifts
CUSUM_H_SIGMA: float = float(os.environ.get("CUSUM_H_SIGMA", "4.0"))   # ARL₀ ≈ 340 samples

# Polling dropout: P consecutive steps with any null/NaN triggers alarm
# (SCADA spec section 1.5 — consecutive-step formulation).
DROPOUT_CONSECUTIVE_P: int = 5

# Stuck-fault rolling window size (SCADA spec section 1.3).
# spec ref: w=5, epsilon=1e-3 (docs/anomaly_framework_spec.md §3); production
# uses a longer window and a 10x stricter epsilon (requires near-exact flatness).
STUCK_WINDOW_K: int = 10
STUCK_VARIANCE_THRESHOLD: float = 1e-4
# Normalized-space range below which a window is treated as truly flat (stuck).
STUCK_FLAT_RANGE_THRESHOLD: float = 1e-4

# Wall-clock stuck-fault gate for the CSV upload path.
# Unlike the sample-indexed detectors above (STUCK_WINDOW_K, STUCK_EPSILON),
# this gate uses elapsed wall-clock time so it works correctly regardless of
# the input's sampling cadence.  A freeze must persist for at least
# STUCK_WALLCLOCK_MIN_HOURS AND have at least STUCK_WALLCLOCK_MIN_SAMPLES
# identical readings (so a sparse two-sample gap cannot satisfy the gate).
STUCK_WALLCLOCK_MIN_HOURS: float = float(
    os.environ.get("STUCK_WALLCLOCK_MIN_HOURS", "6.0")
)
STUCK_WALLCLOCK_MIN_SAMPLES: int = int(
    os.environ.get("STUCK_WALLCLOCK_MIN_SAMPLES", "12")
)

# Per-channel epsilon for the wall-clock stuck detector (raw sensor units).
# Two readings whose absolute difference is <= epsilon are treated as identical.
# Calibrated against native Connext export resolution per sensor type.
STUCK_WALLCLOCK_EPSILON: Dict[str, float] = {
    "temperature": 0.01,   # °C  — native resolution ~0.01
    "humidity": 0.01,       # %   — native resolution ~0.01
    "co2": 1.0,             # ppm — native resolution ~1
    "light": 1.0,           # W/m² — native resolution ~1
}

# Channels checked by the wall-clock stuck detector.  Light is excluded
# because diurnal zero (nighttime darkness) is normal, not a stuck sensor.
STUCK_WALLCLOCK_CHANNELS: Tuple[str, ...] = ("temperature", "humidity", "co2")

# Ensemble sample-indexed stuck pre-check (EnsembleAnomalyDetector.detect).
# Light is excluded for the same reason as STUCK_WALLCLOCK_CHANNELS: a
# 20-step night window is legitimately ~0 W/m² and must not short-circuit
# is_anomaly. Temperature, humidity, and CO2 still do. Callers of
# StuckFaultDetector.detect that omit skip_channels, and detect_series on
# a single channel, are unchanged.
ENSEMBLE_STUCK_SKIP_CHANNELS: Tuple[str, ...] = ("light",)

# Expected inter-sample cadence (seconds) and tolerance factor.
# The cadence check flags input whose median interval deviates beyond
# CADENCE_EXPECTED_SECONDS × CADENCE_TOLERANCE_FACTOR.
CADENCE_EXPECTED_SECONDS: int = int(
    os.environ.get("CADENCE_EXPECTED_SECONDS", "300")
)
CADENCE_TOLERANCE_FACTOR: float = float(
    os.environ.get("CADENCE_TOLERANCE_FACTOR", "1.5")
)

# Minimum number of inter-sample intervals that must have been observed BEFORE
# a freeze's onset for that pre-onset sample to pin its cadence.  The pinned
# cadence scales the freeze's raw_slot_count (expected readings), so a single
# anomalous interval — one outage immediately before onset — must not be able
# to set it.  Three is the smallest count whose median survives one outlier.
#
# This floor is not a threshold for falling back to CADENCE_EXPECTED_SECONDS:
# a freeze that fails it pins the median of its OWN intervals instead, at the
# moment the detector's gate fires (src/models/stuck_fault_detector.py,
# _in_freeze_cadence_seconds).  Raising the floor therefore only moves freezes
# that begin early in a file from one measured cadence to the other, and the
# constant scales no fired episode's raw_slot_count at all — scoring a 900 s
# file against the 300 s default reported 178 expected slots against 60 frozen
# samples, inventing a gap of 118 readings that were never missing.
CADENCE_PIN_MIN_INTERVALS: int = int(
    os.environ.get("CADENCE_PIN_MIN_INTERVALS", "3")
)

# =============================================================================
# Setpoint-aware SCADA rules (dynamic climate-computer detection)
# =============================================================================
# Temperature margin (°C): under-heating fires when air is more than this
# below the heating setpoint; over-heating when air is more than this above
# the ventilation setpoint (see the two alias tuples below).
SETPOINT_TEMP_DELTA_C: float = float(os.environ.get("SETPOINT_TEMP_DELTA_C", "2.0"))

# Solar / outdoor conditions that naturally explain over-heating (no alarm).
OVERHEAT_SOLAR_WM2: float = float(os.environ.get("OVERHEAT_SOLAR_WM2", "400.0"))
OVERHEAT_OUTDOOR_TEMP_C: float = float(os.environ.get("OVERHEAT_OUTDOOR_TEMP_C", "25.0"))

# Relative humidity condensation / dehumidification thresholds.
RH_CRIT_PERCENT: float = float(os.environ.get("RH_CRIT_PERCENT", "95.0"))
RH_ABSOLUTE_MAX_PERCENT: float = float(os.environ.get("RH_ABSOLUTE_MAX_PERCENT", "98.0"))

# Range a value must fall inside before operator-facing text may quote it as a
# relative humidity percentage.  Anything outside is not RH in physical units —
# most likely a normalized model input, which is how "Humidity at 1.0%" reached
# the UI for a 55.9 % RH row.  Callers that cannot prove a number is physical
# must describe the condition without quoting it.
RH_PLAUSIBLE_RANGE_PERCENT: Tuple[float, float] = (0.0, 100.0)
# Humidity deficit (g/m³) at/below which dehumidification is considered failed.
# Corrected 2026-07: rescaled 10× (was 0.5) after psychrometric HD coefficient
# fix (216.7 → 2167.0 for kPa inputs).  The old 0.5 was calibrated to an HD
# scale that was 10× too small; 5.0 preserves the same physical meaning on the
# corrected g/m³ scale.  At RH ≥ 95% (the gate for this rule), typical HD
# values are 0.5–2.0 g/m³ — well below this ceiling — so all near-saturation
# conditions correctly trigger DEHUMIDIFICATION_FAILURE.
DEHUMID_HD_CRIT_G_M3: float = float(os.environ.get("DEHUMID_HD_CRIT_G_M3", "5.0"))

# Crop microclimate: canopy vs greenhouse air (°C).
THERMAL_DIVERGENCE_CRIT_C: float = float(
    os.environ.get("THERMAL_DIVERGENCE_CRIT_C", "5.0")
)
THERMAL_DIVERGENCE_SEVERE_C: float = float(
    os.environ.get("THERMAL_DIVERGENCE_SEVERE_C", "10.0")
)

# Sensor flatline: variance window (N) and consecutive identical samples.
# At 5-minute sampling, N=12 ≈ 1 h; 24 identical samples ≈ 2 h.
FLATLINE_VARIANCE_WINDOW: int = int(os.environ.get("FLATLINE_VARIANCE_WINDOW", "12"))
FLATLINE_IDENTICAL_STEPS: int = int(os.environ.get("FLATLINE_IDENTICAL_STEPS", "24"))
# Near-zero tolerance. Exact ``== 0`` misses a frozen channel after a
# normalize/denormalize round trip: on 40 stuck ideal windows the exact
# check fired 17/40, and eps=1e-6 still fired 17/40. eps=1e-4 fired 40/40
# (proto_upload_mad.json). Peak-to-peak is compared to this value; variance
# is compared to its square, the scale of a series bounded by eps.
FLATLINE_VARIANCE_EPS: float = float(os.environ.get("FLATLINE_VARIANCE_EPS", "1e-4"))

# Column aliases for optional climate-computer / microclimate context.
#
# A climate computer keeps two AIR temperature setpoints: the heating
# setpoint (heat is added below it) and the ventilation setpoint (vents open
# above it, normally heating setpoint + a dead band). Air between the two is
# normal control, not a fault. So the heating setpoint is the reference for
# under-heating only, and over-heating needs the ventilation setpoint.
#
# Heating setpoint (lower reference). Priva-style "Calculated Heating Temp"
# is this value: on the tenant year it spans 14-28 °C and follows the air
# temperature (r=0.78), not a pipe temperature (30-80 °C, r=0.29).
SETPOINT_COLUMN_ALIASES: Tuple[str, ...] = (
    "t_setpoint",
    "heating_setpoint",
    "calculated_heating_temp",
    "setpoint_temp",
    "heating_temp",
)
# Ventilation setpoint (upper reference). When no column matches, the
# over-heating rule does not fire: the heating setpoint is never used as the
# upper reference. Vent POSITION columns (e.g. "measured_leeward_vent_2", %)
# are an actuator reading, not a setpoint, and must not match.
VENTILATION_SETPOINT_COLUMN_ALIASES: Tuple[str, ...] = (
    "t_vent_setpoint",
    "ventilation_setpoint",
    "vent_setpoint",
    "calculated_ventilation_temp",
    "ventilation_temp",
)
PLANT_TEMP_COLUMN_ALIASES: Tuple[str, ...] = (
    "t_plant",
    "measured_plant_temp",
    "plant_temp",
    "canopy_temp",
)
OUTDOOR_TEMP_COLUMN_ALIASES: Tuple[str, ...] = (
    "t_outdoor",
    "outdoor_temp",
    "outside_temp",
    "ambient_outdoor_temp",
)
# Solar input that explains over-heating. ``light`` is last: it is the
# canonical light channel, already W/m² on raw records (LIGHT_CANONICAL_UNIT;
# parse_raw_rows converts lux / PPFD), so a file with no dedicated radiation
# column still feeds the solar explanation. A dedicated column wins.
SOLAR_COLUMN_ALIASES: Tuple[str, ...] = (
    "i_solar",
    "solar_radiation",
    "radiation_wm2",
    "solar",
    "radiation",
    "light",
)
MEASURED_HD_COLUMN_ALIASES: Tuple[str, ...] = (
    "measured_hd",
    "humidity_deficit",
    "hd",
    "humidity_deficit_g_m3",
    "hd_g_m3",
)

# =============================================================================
# Noise / Precision Degradation Detection (SCADA spec section 1.4)
# =============================================================================
# Multiplier applied to per-sensor noise targets: alarm when rolling_std
# of the high-pass filtered signal exceeds σ_target × NOISE_ALPHA.
NOISE_ALPHA: float = 3.0

# Per-sensor manufacturer noise floor in raw sensor units (RMS).
# Alarm when rolling high-pass std exceeds target × NOISE_ALPHA.
SENSOR_NOISE_TARGETS: Dict[str, float] = {
    "temperature": 0.05,   # °C RMS
    "humidity": 0.1,       # % RMS
    "co2": 5.0,            # ppm RMS
    "light": 2.0,          # W/m² RMS
}

# =============================================================================
# Two-Pass Cold-Start Bootstrap (Pass 1 — Physics-Informed Bootstrapping)
# =============================================================================
# Minimum rows required after Pass 1 filtering to proceed with Pass 2.
BOOTSTRAP_MIN_CLEAN_ROWS: int = 100

# Minimum valid (non-NaN) rows required for IsolationForest fitting.
BOOTSTRAP_MIN_IF_ROWS: int = 10

# Drop a gas sensor column from IF input if more than this fraction is null.
BOOTSTRAP_GAS_NULL_THRESHOLD: float = 0.95

# IsolationForest contamination parameter for Pass 1 outlier removal.
BOOTSTRAP_IF_CONTAMINATION: float = 0.04

# Resampling cadence applied to raw SCADA data before bootstrap processing.
BOOTSTRAP_RESAMPLE_INTERVAL: str = "5min"

# Chunk size (rows) for streaming CSV reads in the bootstrap loader.
# Keeps memory bounded without discarding data — every chunk is processed.
# Override via BOOTSTRAP_LOADER_CHUNK_SIZE env var.
BOOTSTRAP_LOADER_CHUNK_SIZE: int = int(
    os.environ.get("BOOTSTRAP_LOADER_CHUNK_SIZE", "5000")
)

# Random seed used by the bootstrap loader for reproducible sampling when a
# row cap is active.  Mirrors RANDOM_SEED but is independent so upstream
# changes to the global seed do not silently alter bootstrap outputs.
BOOTSTRAP_LOADER_RANDOM_SEED: int = int(
    os.environ.get("BOOTSTRAP_LOADER_RANDOM_SEED", str(RANDOM_SEED))
)

# Output paths for the bootstrap pipeline.
BOOTSTRAP_CLEAN_PATH: str = "data/bootstrapped_clean.csv"
BOOTSTRAP_ANOMALY_PATH: str = "data/pass1_suspected_anomalies.csv"

# Percentile used to derive the dynamic detection threshold (tau) for Pass 2.
BOOTSTRAP_THRESHOLD_PERCENTILE: float = 99.0

# Cap on the number of training sequences fed to the Pass 2 LSTM-VAE. Cold-start
# training time scales with the resampled row count (≈ the upload's time span);
# an uncapped long-span upload exceeded the worker prepare timeout and drove a
# retrain loop. An even-stride subsample keeps training bounded regardless of
# file size while preserving coverage across the whole range. Override via
# BOOTSTRAP_MAX_TRAIN_SEQUENCES; set to 0 to disable the cap.
BOOTSTRAP_MAX_TRAIN_SEQUENCES: int = int(
    os.environ.get("BOOTSTRAP_MAX_TRAIN_SEQUENCES", "5000")
)

# Psychrometric validation (Tetens equation): max allowable absolute error
# between measured humidity deficit and the value computed from T_air + RH.
# Recalibrated from 0.05 to 0.5 g/m³ after fixing the HD coefficient
# (216.7 → 2167.0 for kPa inputs): the correct-scale HD for typical
# greenhouse conditions (20-30°C, 50-80% RH) ranges ~3-12 g/m³, so
# 0.5 g/m³ tolerance is ≈ 5-15% relative — comparable to the previous
# 0.05 tolerance on the 10x-too-small scale.
# Override via PSYCHROMETRIC_HD_TOLERANCE env var.
PSYCHROMETRIC_HD_TOLERANCE: float = float(
    os.environ.get("PSYCHROMETRIC_HD_TOLERANCE", "0.5")
)  # g/m³

# Bootstrap Pass 1 physics gate: computed HD values above this ceiling are
# considered physically impossible (e.g. RH 5% at 40°C → HD ≈ 40 g/m³).
# Calibrated to the correct HD scale (post-fix); the highest physically
# plausible HD (hot + very dry greenhouse) is ~30 g/m³. Override via
# BOOTSTRAP_PHYSICS_HD_MAX env var.
BOOTSTRAP_PHYSICS_HD_MAX: float = float(
    os.environ.get("BOOTSTRAP_PHYSICS_HD_MAX", "35.0")
)

# Pass-1 MAD robust Z-score cull (Iglewicz–Hoaglin). Rows with any channel
# |z| above this threshold are scrubbed before IsolationForest fit.
BOOTSTRAP_MAD_Z_THRESHOLD: float = float(
    os.environ.get("BOOTSTRAP_MAD_Z_THRESHOLD", "3.5")
)

# Channels the Pass-1 MAD scrub never evaluates, by name. The scrub takes one
# whole-file median/MAD per channel, a statistic that assumes a *unimodal*
# distribution. `light` is structurally bimodal — night zeros and day
# irradiance — and when the dark rows sit near half the window every zero
# deviates from the median by exactly the median, so MAD == median identically
# and the cull boundary collapses to median x (1 + z/0.6745), about 6.19x the
# median at z = 3.5. On the year-long tenant_1 corpus that boundary is
# 8.36 W/m^2: it culled 47.4% of all rows and 100% of midday rows (BACKLOG-14).
# Comma-separated; set to an empty string to scrub every channel.
BOOTSTRAP_MAD_EXCLUDED_CHANNELS: frozenset = frozenset(
    name.strip()
    for name in os.environ.get("BOOTSTRAP_MAD_EXCLUDED_CHANNELS", "light").split(",")
    if name.strip()
)

# Generic degeneracy guard for the Pass-1 MAD scrub: skip any channel where a
# single value accounts for more than this fraction of its finite samples.
# A dominant mode drags the median onto itself, which both shrinks MAD toward
# the mode's own spread and makes the cull boundary a multiple of the mode
# rather than of the channel's real variation. 0.40 sits below the 0.44 modal
# share `light` reaches on the tenant_1 corpus and well above the 0.08 that
# `humidity` reaches there, so it catches the degenerate case without
# suppressing a channel whose culls are genuine.
BOOTSTRAP_MAD_MAX_MODAL_SHARE: float = float(
    os.environ.get("BOOTSTRAP_MAD_MAX_MODAL_SHARE", "0.40")
)

# MAD floor for the Pass-1 scrub: at or below this the channel is treated as
# constant and contributes no culls. Sensor values arrive as decimal text with
# at most four fractional digits, so the smallest MAD a genuinely varying
# channel can show is 1e-4; float64 round-off on greenhouse magnitudes is
# ~1e-13. 1e-9 sits between the two by five and four orders of magnitude
# respectively, so it separates "constant" from "coarsely quantized but real"
# without being reachable by either. Subsumes the exact MAD == 0 case.
BOOTSTRAP_MAD_MIN_SPREAD: float = float(
    os.environ.get("BOOTSTRAP_MAD_MIN_SPREAD", "1e-9")
)

# Pass-1 discard guard. The denominator for both thresholds is rows *carrying
# data* (at least one finite sensor value), not rows in the frame: a mostly-NaN
# upload once showed a 44.6% cull of real readings as 3.84% of the frame.
# At or above the warn fraction Pass 1 returns a warning; at or above the fail
# fraction it raises ExcessivePass1DiscardError and training stops.
BOOTSTRAP_CULL_WARN_FRACTION: float = float(
    os.environ.get("BOOTSTRAP_CULL_WARN_FRACTION", "0.15")
)
BOOTSTRAP_CULL_FAIL_FRACTION: float = float(
    os.environ.get("BOOTSTRAP_CULL_FAIL_FRACTION", "0.25")
)

# Per-channel MAD cull warning threshold, as a fraction of that channel's
# finite values. Was hardcoded as `_CULL_WARN_FRACTION` in mad_scrub.py, where
# it only ever reached the log — it fired on every tenant_1 run from July to
# October and nobody saw it. Warnings are now returned on the Pass-1 result.
BOOTSTRAP_CHANNEL_CULL_WARN_FRACTION: float = float(
    os.environ.get("BOOTSTRAP_CHANNEL_CULL_WARN_FRACTION", "0.10")
)

# Seasonal baseline / scaler (σ_season relative to global σ).
SEASONAL_MIN_SAMPLES: int = int(os.environ.get("SEASONAL_MIN_SAMPLES", "500"))
SEASONAL_SCALE_MIN: float = float(os.environ.get("SEASONAL_SCALE_MIN", "0.5"))
SEASONAL_SCALE_MAX: float = float(os.environ.get("SEASONAL_SCALE_MAX", "2.0"))
SEASONAL_BASELINE_ROW_CAP: int = int(
    os.environ.get("SEASONAL_BASELINE_ROW_CAP", "50000")
)

# Band-breach detector: last-k mean debounce before comparing to [min, max].
BAND_BREACH_DEBOUNCE_K: int = int(os.environ.get("BAND_BREACH_DEBOUNCE_K", "3"))

# CO2 enrichment flag default — conservative False so un-enriched greenhouses are
# never flooded by CO2_BAND_LOW alarms.
#
# Rationale: tomato/cucumber lower CO2 bounds (~600-800 ppm) sit well above ambient
# outdoor air (~420 ppm).  A greenhouse WITHOUT CO2 enrichment equipment runs at
# ambient, so CO2_BAND_LOW would fire on literally every reading, carrying zero
# diagnostic information and causing alarm fatigue.  CO2_BAND_HIGH (excess CO2
# buildup from respiration) needs no special equipment to be actionable and is
# always emitted regardless of this flag.
#
# Growers with enrichment hardware opt in by setting co2_enrichment=true in their
# operational config, unlocking the "enrichment system underperforming" signal.
DEFAULT_CO2_ENRICHMENT: bool = False

# Spike detector velocity limits per sensor (physical units per 5-min step).
SPIKE_DELTA_MAX: Dict[str, float] = {
    "temperature": 5.0,   # °C
    "humidity": 10.0,     # %
    "co2": 50.0,          # ppm
    "light": 200.0,       # W/m² per 5-min step
}

# =============================================================================
# SCADA Advanced Anomaly Detectors (Phase B)
# =============================================================================

# Spike / Transient Outlier — MAD-based detector.
# spec ref: k=5, c>=2.5 (docs/anomaly_framework_spec.md §1); production uses a
# longer window for a steadier rolling median on live telemetry.
SPIKE_MAD_WINDOW_K: int = int(os.environ.get("SPIKE_MAD_WINDOW_K", "10"))
SPIKE_MAD_TUNING_C: float = float(os.environ.get("SPIKE_MAD_TUNING_C", "3.0"))
# Per-sensor MAD noise floor (physical units). The rolling MAD is clamped to
# at least this value before thresholding: on a near-constant series the MAD
# collapses to ~0 and `delta > c*MAD` flags ordinary measurement noise.
# Floors sit at ~2x the SENSOR_NOISE_TARGETS RMS values.
SPIKE_MAD_FLOOR: Dict[str, float] = {
    "temperature": 0.1,   # °C
    "humidity": 0.2,      # %
    "co2": 10.0,          # ppm
    "light": 4.0,         # W/m² (was labelled lux; canonical unit is W/m²; numeric floor unchanged)
}
# Upload-path MAD. Live scoring keeps SPIKE_MAD_TUNING_C / SPIKE_MAD_FLOOR.
# On the July clear-sky week (proto_upload_mad.json) c=8 and a 0.5 °C
# temperature floor caught 12/12 injected +6 °C spikes (one sample and a
# 15-minute hold) with 0 clean false hits. The live pair (c=3, floor=0.1 °C)
# produced 267 clean false hits on that same week, so the upload gate must
# not reuse it. Humidity, CO₂, and light were not in that sweep and are
# omitted rather than given an unmeasured floor (callers treat a missing
# key as mad_floor=0).
UPLOAD_SPIKE_MAD_TUNING_C: float = float(
    os.environ.get("UPLOAD_SPIKE_MAD_TUNING_C", "8.0")
)
UPLOAD_SPIKE_MAD_FLOOR: Dict[str, float] = {
    "temperature": float(os.environ.get("UPLOAD_SPIKE_MAD_FLOOR_TEMP", "0.5")),
}

# Reversion confirmation for MAD spikes (SpikeMADDetector.reversion_offsets).
# Measured 2026-11-15 on tests/fixtures/native_july_clearsky.csv (A) and on
# March and July of the tenant year (B, 5-minute cadence, 8928 rows each);
# pairs chosen on the first half of each, reported on the second half.
#
# Why: the unconfirmed pair above (c=8, 0.5 °C) is clean on A only. Over the
# tenant year (21 Nov - 26 Dec excluded) it fires 122 times, 98 of them
# between 17:00 and 20:00: evening cool-down steps (4-6.5 °C in March) that do not come
# back. A causal trailing-median test cannot tell a step's first sample from
# a spike, so no lower floor was clean (c*floor sweep, c in {4,5,6,8}, floor
# in {0.1,0.2,0.3,0.5} °C: zero pairs with 0 clean hits on B-March).
#
# With confirmation (a flagged sample counts only if one of the next
# `horizon` samples is back within SPIKE_REVERT_FRACTION of its deviation
# from the pre-event median) the same pair gives 0 hits over the year, and
# the sweep has zero-clean pairs on every choosing half:
#
#   confirmed clean hits, choosing halves A / B-Mar / B-Jul, horizon 3
#   c \ floor   0.1        0.2        0.3       0.5
#   4          5/25/33    4/12/19    1/6/6     0/0/1
#   5          2/12/16    2/6/4      0/2/0     0/0/0
#   6          1/5/8      1/2/2      0/1/0     0/0/0
#   8          0/3/1      0/1/0      0/0/0     0/0/0
#
# Smallest zero pair is c=8 / 0.3 °C (2.4 °C); one step of margin gives
# c=5 / 0.5 °C (2.5 °C). Reporting halves, c=5 / 0.5 °C, horizon 3: 0 clean
# hits on A, B-Mar and B-Jul; 7 over the whole tenant year (was 122).
# Injected single-sample spikes caught (60 sites): +3 °C 46, +4 °C 58,
# +6 °C 59, -3 °C 40, -4 °C 52; 15-minute hold of +3 °C 48. Before (c=8,
# unconfirmed): +3 °C 3, +4 °C 23, +6 °C 57, -4 °C 27. The misses at 3 °C are
# daytime ramps where c*MAD, not c*floor, sets the threshold.
#
# SPIKE_REVERT_FRACTION 0.5 means "came at least half-way back". 0.25 was
# also measured: it allows c=8 / 0.2 °C (1.6 °C) on the choosing halves but
# caught fewer +3 °C spikes there (42 vs 52 of 60) and is not used.
SPIKE_REVERT_FRACTION: float = float(os.environ.get("SPIKE_REVERT_FRACTION", "0.5"))
# Upload path: the whole file is present, so confirmation looks ahead.
# Horizon 3 = 15 minutes at 5-minute cadence, so a 3-sample hold still
# confirms. 0 switches confirmation off and restores the unconfirmed pair
# above. A deviation that does not revert is not a spike on this path; level
# shifts belong to the change-point detector.
UPLOAD_SPIKE_REVERT_HORIZON: int = int(os.environ.get("UPLOAD_SPIKE_REVERT_HORIZON", "3"))
UPLOAD_SPIKE_CONFIRMED_TUNING_C: float = float(
    os.environ.get("UPLOAD_SPIKE_CONFIRMED_TUNING_C", "5.0")
)
UPLOAD_SPIKE_CONFIRMED_FLOOR: Dict[str, float] = {
    "temperature": float(os.environ.get("UPLOAD_SPIKE_CONFIRMED_FLOOR_TEMP", "0.5")),
}
# Humidity and CO2 are NOT keys above, so the upload path does not score
# them at all (_upload_mad_settings skips a sensor with no key). Plan item
# B2 measured both on 2026-11-23. Neither met the bar, so neither is added.
#
# Humidity. Production upload MAD (horizon 3) on the July fixture and the
# tenant year. Clean hits = humidity spike_mad hits on the uninjected files;
# today both are 0. Every (c, floor) in c {4,5,6,8} x floor {0.5..4.0} %RH
# adds tenant-year hits. The fewest is 1 (c=6/4.0, c=8/3.0, c=8/4.0, which
# are thresholds of 24-32 %RH). Selected rows (c=5 is the only c that a
# config key can use, because the upload c is shared by all sensors):
#
#   c / floor   clean July / year   recall +10 / +15 / +20 %RH, 1 sample
#                                   tenant quiet (60)    July quiet (8)
#   5 / 1.5        2 / 48           58 / 60 / 60         8 / 8 / 8
#   5 / 2.0        0 / 17           35 / 60 / 60         6 / 8 / 8
#   5 / 2.5        0 /  5            5 / 58 / 60         0 / 8 / 8
#   5 / 3.0        0 /  3            0 / 35 / 60         0 / 6 / 8
#   5 / 3.6        0 /  2            0 /  2 / 57         0 / 0 / 8
#   5 / 4.0        0 /  2            0 /  0 / 35         0 / 0 / 6
#
# +5 %RH is never caught at a floor that is clean on July. 2- and 3-sample
# holds move these counts by at most 6. On non-quiet tenant sites (60,
# no step filter) the best +20 recall is 52/60. The remaining tenant hits
# are 2026-05-19 21:00 (a -18 %RH dip) and 2026-11-24 14:10/14:15 (+30 %RH
# over three samples, then a step). They have no label, so they count as
# clean hits. Full tables: the B2 measurement commit message.
#
# CO2. No fixture and no tenant file has a CO2 column (the tenant CO2 is
# imputed at a constant 400 ppm, which never flags). The only generator is
# the live mock (MockScadaSource co2: diurnal dip + Gaussian noise, sd 5
# ppm). On that trace every floor from 5 to 30 ppm (c=5 and c=8) gives 0
# clean hits over a synthetic year, so the trace cannot choose a floor;
# recall only follows c*floor. Not validated on real data, so no key and
# no flag. Also, csv_adapter fills NaN in a PRESENT co2 column with 400 ppm:
# one missing sample at 800 ppm then reads as a reverting -400 ppm spike.
# A CO2 key needs that fill kept out of the MAD path first.
# Pipeline enrichment votes on sample t-d, confirmed by the d samples after
# it, with the pairs below; a spike alert therefore arrives d*5 minutes after
# the sample (d=1: 5 minutes). 0 restores the old behaviour: an unconfirmed
# vote on the LAST sample with the unconfirmed pair, which fires on evening
# cool-down steps (122 clean votes over the tenant year for temperature).
# Measured at d=1: 0 clean temperature votes on every choosing and reporting
# half and 0 over the tenant year, same single-sample detection as the
# upload row above. Default 1 since 2026-11-15 (owner decision). The accuracy
# gate injects its spike at the voted sample, index -1-d
# (tests/models/test_detection_accuracy.py::_inject); a spike on the last
# sample is not voted until the next reading arrives.
# Known cost, measured the same day: on windows of pure 1 °C-sigma temperature
# noise the confirmed vote labels 6 of 2000 (1 of the gate's 40) spike_fault
# instead of accuracy_decline; they are still flagged. Requiring the deviation
# to be 2x or 3x the largest other one in the window left 4 and 2 of 2000 and
# cost detection on the choosing halves, so no isolation rule is applied.
ENRICHMENT_SPIKE_CONFIRM_LAG: int = int(os.environ.get("ENRICHMENT_SPIKE_CONFIRM_LAG", "1"))
# (c, floor) per sensor for the CONFIRMED enrichment vote only (lag > 0, the
# default). Never used when the lag is 0 and never used by the upload path. Humidity: unconfirmed,
# no pair was clean (c=8 / 1.0 %RH: 35 and 15 clean votes on the B choosing
# halves); confirmed, c=6 / 1.5 %RH (9 %RH, smallest zero pair c=8 / 1.0 plus
# one step) has 0 clean votes on every choosing and reporting half at d=1 and
# catches +10 %RH 39/60, +15 %RH 51/60, -15 %RH 54/60. A sensor absent here
# keeps the unconfirmed pair and still has to revert.
ENRICHMENT_SPIKE_CONFIRMED_PAIRS: Dict[str, Tuple[float, float]] = {
    "temperature": (UPLOAD_SPIKE_CONFIRMED_TUNING_C, UPLOAD_SPIKE_CONFIRMED_FLOOR["temperature"]),
    "humidity": (6.0, 1.5),
}

# Out-of-Bounds — hard physical / hardware limits per sensor.
OOB_LIMITS: Dict[str, Tuple[float, float]] = {
    "temperature": (-40.0, 80.0),
    "humidity": (0.0, 100.0),
    "co2": (0.0, 5000.0),
    # W/m² hard limit.  The previous value of 200000.0 was lux-scaled — only
    # valid if the canonical unit were lux.  2000.0 W/m² is far above the
    # clear-sky solar maximum at Earth's surface (~1400 W/m²) and only flags
    # hardware faults (stuck-high, direct sensor illumination, cable short).
    "light": (0.0, 2000.0),
}

# Stuck-at — 1-D series epsilon for the document-aligned detector.
STUCK_EPSILON: float = float(os.environ.get("STUCK_EPSILON", "1e-4"))

# CUSUM drift — EMA baseline estimator smoothing factor.
CUSUM_EMA_ALPHA: float = float(os.environ.get("CUSUM_EMA_ALPHA", "0.01"))
# Per-sensor floor on the EMA standard deviation, in physical units.
# Opt-in: ``EMABaselineEstimator.for_physical_series()`` or
# ``min_std_by_sensor=CUSUM_EMA_MIN_STD``. The scalar ``min_std`` default
# stays 1e-6 so existing callers (including the pipeline, which currently
# feeds normalized last-steps) are unchanged. These floors are the wrong
# scale for normalized model input.
#
# With alpha=0.01 the second sample's residual equals
# 1/sqrt(alpha*(1-alpha)) ≈ 10 for any nonzero step, which exceeds CUSUM
# H=4 immediately. A floor at the sensor's own noise scale stops that for
# ordinary noise. Temperature 0.05 °C is the value the stationary prototype
# used (SENSOR_NOISE_TARGETS). Humidity, CO₂, and light were not in that
# run; they reuse the same noise-target table so a CO₂ residual is not
# floored at 0.05 ppm. The prototype also reset the CUSUM after each alarm
# (see ``CUSUMDriftDetector.update_and_reset``): floor alone does not clear
# a latched accumulator.
CUSUM_EMA_MIN_STD: Dict[str, float] = {
    "temperature": float(os.environ.get("CUSUM_EMA_MIN_STD_TEMP", "0.05")),
    "humidity": float(os.environ.get("CUSUM_EMA_MIN_STD_HUMIDITY", "0.1")),
    "co2": float(os.environ.get("CUSUM_EMA_MIN_STD_CO2", "5.0")),
    "light": float(os.environ.get("CUSUM_EMA_MIN_STD_LIGHT", "2.0")),
}

# Noise / Precision Degradation — hybrid Butterworth + variance-ratio.
# The detect statistic is normalised second-difference variance:
#   var(diff(hp, n=2)) / gain,  gain = sum([1,-2,1]^2) = 6
# which estimates sigma^2 for white noise.  All fixed baselines and ratio
# thresholds below are on the sigma^2 scale and need no adjustment.
NOISE_HYBRID_WINDOW: int = int(os.environ.get("NOISE_HYBRID_WINDOW", "5"))
NOISE_BASELINE_VARIANCE: Dict[str, float] = {
    # spec ref: sigma_baseline^2=0.02 (docs/anomaly_framework_spec.md §5).
    # These are sigma^2 values.  The normalised d2-var statistic estimates
    # sigma^2 for white noise, so these keep their original meaning.
    "temperature": 0.01,   # (deg C)^2 — calibrated sensor noise floor
    # humidity 0.5 set 2026-11-15 from two datasets (normalised d2-var, ratio 10).
    # Clean-window statistic medians: July clearsky 0.261 (p95 3.53), tenant year
    # 0.114 (p95 1.87, Nov21-Dec26 excluded).  Clean humidity flags at the old
    # 0.04: 44.7% / 19.5%; at 0.5: 1.8% / 0.7% (0.3 gave 7.5% / 2.0%).  Recall on
    # injected Gaussian noise (20 windows each, July / tenant): sigma 1.0 was
    # 20/20 / 20/20 at 0.04, now 2/20 / 0/20; sigma 2.0 now 7/20 / 6/20;
    # sigma 3.0 now 19/20 / 20/20.  The calibrated path's floor
    # (resolve_noise_baseline) is decoupled: see NOISE_CALIBRATED_FLOOR_VARIANCE.
    "humidity": 0.5,       # (%)^2
    "co2": 25.0,           # (ppm)^2
    "light": 100.0,        # (W/m^2)^2
}
# Lower bound applied only to a CALIBRATED noise baseline (see
# resolve_noise_baseline: stored value is max(calibrated, floor)), so a
# near-flat calibration window cannot produce a tiny baseline.  It is NOT the
# cold-start baseline; NOISE_BASELINE_VARIANCE above is.  Values are the
# pre-2026-11-15 fixed baselines.
NOISE_CALIBRATED_FLOOR_VARIANCE: Dict[str, float] = {
    "temperature": 0.01,   # (deg C)^2
    "humidity": 0.04,      # (%)^2
    "co2": 25.0,           # (ppm)^2
    "light": 100.0,        # (W/m^2)^2
}
# spec ref: theta_noise=50.0 (docs/anomaly_framework_spec.md S5); production
# uses 10.0 (5x more sensitive) for earlier precision-degradation alerts.
# This ratio pairs with the fixed NOISE_BASELINE_VARIANCE cold start.
# Cold-start fires on July clearsky eval (167 windows, pipeline channels):
#   plain var:         140/167 (84%), ring refused 127/167
#   normalised d2-var:  81/167 (49%), ring refused  81/167
NOISE_RATIO_THRESHOLD: float = float(os.environ.get("NOISE_RATIO_THRESHOLD", "10.0"))
# Ratio for the calibrated noise path (with calibrate_noise_baseline).
# The normalised d2-var statistic is scale-free on the calibrated path
# (numerator and denominator both divide by gain 6).  On the merged
# (real) path, resolve_noise_baseline's max(calibrated, fixed) can
# pick the fixed floor when calibrated < fixed (temperature: 0.0024
# vs fixed 0.01), tightening sigma-0.5 recall.
# Ratio sweep 2026-11-15, July clearsky, normalised d2-var (merged base):
#   ratio | cal_fires | eval_fires | s1.0 r | s0.5 i/r  | s0.3 i/r
#      30 |         0 |          0 |     40 |  40 / 16  |  26 /  0
#      20 |         5 |          6 |     40 |  40 / 27  |  35 /  1
#      15 |        11 |         14 |     40 |  40 / 33  |  40 /  4
#      10 |        23 |         29 |     40 |  40 / 40  |  40 / 17
#       5 |        43 |         57 |     40 |  40 / 40  |  40 / 34
# Lowest ratio with zero cal fires: 30.  One-step margin: 30 (no higher).
NOISE_CALIBRATED_RATIO_TARGET: float = float(
    os.environ.get("NOISE_CALIBRATED_RATIO_TARGET", "30.0")
)
# Per-process LRU of calibrate_noise_baseline results, keyed on the CONTENT
# of the clean windows (a digest of their float64 bytes and shapes) plus the
# sensor names and cutoff.  Since ADR-014 B4 the live rule stage runs on every
# tick per scope and its clean-window ring changes only when a clean window is
# admitted, so most ticks repeat the previous calibration (~45 ms for a full
# 32-window ring).  One entry per active live scope is the working set; an
# entry is a few floats plus a 16-byte key, so the size is about memory-free.
# A miss only recomputes: the cache cannot change a result.
NOISE_CALIBRATION_CACHE_SIZE: int = 256
# lru_cache size for the Butterworth high-pass coefficients (keyed on the
# cutoff and order).  Production uses a single cutoff; a few spare slots
# cover detectors built with a non-default hp_cutoff.
NOISE_BUTTER_CACHE_SIZE: int = 8

# Per-sensor calibrated ratio, chosen from data 2026-11-15. Rule: lowest ratio
# with zero clean flags on July clearsky's calibration half AND <= 1 % clean
# flags on each one-week customer calibration window (Mar, Jul), then one
# step up the list (5, 10, 15, 20, 30) as margin. Clean flags, calibration
# half (evaluation half in brackets), recall on 20 injected windows:
#   temp  ratio | July cal | Mar cal | Jul cal | recall s0.3 / 0.5 / 1.0
#           10  |  2 (0)   |  0 (0)  |  1 (0)  |   6 / 19 / 20  (July)
#           15  |  0 (0)   |  0 (0)  |  0 (0)  |   1 / 17 / 20  (July)
#           20  |  0 (0)   |  0 (0)  |  0 (0)  |   0 / 12 / 20  (July)  <- ship
#           30  |  0 (0)   |  0 (0)  |  0 (0)  |   0 /  5 / 20  (July)
#   humi  ratio | July cal | Mar cal | Jul cal | recall s1 / 2 / 3 %RH
#           20  |  5 (6)   |  0 (0)  |  0 (7)  |   1 /  8 / 19  (July)
#           30  |  0 (0)   |  0 (0)  |  0 (2)  |   1 /  4 / 14  (July)  <- ship
# Humidity qualifies only at 30 (July clearsky's calibration half flags 5 at
# 20), so it stays at 30. CO2 (synthetic in the fixture) and light (never
# scored) keep the scalar default.
NOISE_CALIBRATED_RATIO_BY_SENSOR: Dict[str, float] = {
    "temperature": 20.0,
    "humidity": 30.0,
}

# Bias / Constant Offset — dual-sensor cross-difference.
# spec ref: w=3, theta_bias=1.5°C (docs/anomaly_framework_spec.md §6);
# production uses a longer window and a tighter threshold (3x more sensitive).
BIAS_DUAL_WINDOW: int = int(os.environ.get("BIAS_DUAL_WINDOW", "10"))
BIAS_DUAL_THRESHOLD: float = float(os.environ.get("BIAS_DUAL_THRESHOLD", "0.5"))
# Single-sensor EMA fallback.
BIAS_EMA_SPAN: int = int(os.environ.get("BIAS_EMA_SPAN", "288"))
BIAS_EMA_THRESHOLD: float = float(os.environ.get("BIAS_EMA_THRESHOLD", "2.0"))
# Per-sensor absolute deviation limits for the EMA bias check. A single
# absolute threshold cannot serve sensors whose scales differ by orders of
# magnitude: 2 W/m² of light jitter is measurement noise, while a 2°C
# temperature offset is a real calibration fault.
BIAS_EMA_THRESHOLD_BY_SENSOR: Dict[str, float] = {
    "temperature": 2.0,   # °C
    "humidity": 5.0,      # %
    "co2": 50.0,          # ppm
    "light": 100.0,       # W/m²
}

# Spatial Correlation Breakdown — rolling Pearson pair detector.
# spec ref: w=5, theta_corr=0.70 (docs/anomaly_framework_spec.md §7);
# production uses a longer window and a stricter correlation floor.
CORR_BREAKDOWN_WINDOW: int = int(os.environ.get("CORR_BREAKDOWN_WINDOW", "12"))
CORR_BREAKDOWN_THRESHOLD: float = float(os.environ.get("CORR_BREAKDOWN_THRESHOLD", "0.80"))

# Diurnal Profile Deviation — hourly Z-score.
# spec ref: theta_diurnal=3.0 (docs/anomaly_framework_spec.md §9); production
# uses 2.5 (more sensitive) for earlier profile-deviation alerts.
DIURNAL_Z_THRESHOLD: float = float(os.environ.get("DIURNAL_Z_THRESHOLD", "2.5"))
# Auto-built hourly profiles: trailing history window and the minimum reading
# count below which a tenant is considered too new for diurnal baselines.
DIURNAL_PROFILE_HISTORY_DAYS: int = int(
    os.environ.get("DIURNAL_PROFILE_HISTORY_DAYS", "14")
)
DIURNAL_PROFILE_MIN_ROWS: int = int(
    os.environ.get("DIURNAL_PROFILE_MIN_ROWS", "288")
)
# Pipeline-side maturity gate: seven distinct calendar days with readings
# are needed before the diurnal vote is reliable.  Counting days rather
# than rows is cadence-independent (2016 rows = 7 days at 5-min but only
# 1.4 days at 1-min).  The profile builder uses a lower gate
# (DIURNAL_PROFILE_MIN_ROWS) so profiles can be persisted and inspected,
# but the pipeline will not cast a vote until this bar is met.
DIURNAL_VOTE_MIN_DAYS: int = int(
    os.environ.get("DIURNAL_VOTE_MIN_DAYS", "7")
)

# Per-sensor std floor applied before computing the diurnal Z-score. Even with
# seven or more days, some hour bins may have artificially tight distributions
# (e.g. temperature-controlled greenhouses). The floor prevents a one-degree
# natural shift from producing a z > 2.5 alert.  Values reflect the minimum
# realistic day-to-day variation for each channel in a production greenhouse.
DIURNAL_STD_FLOOR: Dict[str, float] = {
    "temperature": 1.5,   # C  - inter-day weather variation
    "humidity": 4.0,      # %  - inter-day weather variation
    "co2": 10.0,          # ppm - ventilation pattern variation
    "light": 50.0,        # W/m2 - cloud cover variation
}

# Hour-of-day temperature residual (unwired). A multi-day level bias is
# invisible to a rolling z-score. Each sample is compared to the median of
# other days at the same clock hour, and a flag requires this many
# consecutive hourly exceedances. Eight hours is longer than one afternoon
# (about 12:00-18:00), so a single warm afternoon cannot complete a run.
# 2.0°C is the temperature bias scale: a 2°C offset is a calibration fault,
# and the upload gap is a multi-day +3°C bias, which clears it.
HOUR_RESIDUAL_EXCESS_C: float = float(
    os.environ.get("HOUR_RESIDUAL_EXCESS_C", "2.0")
)
HOUR_RESIDUAL_PERSISTENCE_HOURS: int = int(
    os.environ.get("HOUR_RESIDUAL_PERSISTENCE_HOURS", "8")
)
# Other calendar days required at that clock hour before a center exists.
HOUR_RESIDUAL_MIN_OTHER_DAYS: int = int(
    os.environ.get("HOUR_RESIDUAL_MIN_OTHER_DAYS", "3")
)

# Multivariate joint-implausibility check (rolling-window Mahalanobis).
# 18.47 = chi-square df=4 at p=0.999 — flags only strong joint outliers.
# Fallback for score_last_against_history when history is too short to
# calibrate an empirical cutoff (below 2 rows per sensor, or a singular fit).
MAHALANOBIS_CHI2_THRESHOLD: float = float(
    os.environ.get("MAHALANOBIS_CHI2_THRESHOLD", "18.47")
)

# Quantile of in-sample squared Mahalanobis distances on the fitted history.
# Not a chi-square table value. Measured 2026-11-16 on
# tests/fixtures/native_july_clearsky.csv: physical windows, seq_len 20,
# stride 6, second-half evaluation (167). History is earlier calendar days
# inside +/- MAHALANOBIS_HOUR_WINDOW, scored day left out of the fit.
#   chi-square 18.47:                         19/167 clean flags
#   in-sample quantile 0.999:                 35/167 clean flags,
#                                             joint fault caught 158/167
#   same distances at 0.9995 (one step):      35/167 clean flags,
#                                             joint fault caught 157/167
# 0.9995 sits on the same sample maximum (108-216 rows per band), so it
# does not move the flag count. Leave-one-out at 0.999 was 31/167 clean
# (fault 155/167); a 10% trimmed refit was 18/167 clean (fault 136/167).
# No variant is at or under ~3/167. 0.999 stays the default because the
# only allowed step did not reduce clean flags and dropped a fault catch.
# This constant does not re-arm the pipeline vote. The joint fault is the
# last sample shifted by +5 C and -15 %RH together, other channels kept.
MAHALANOBIS_DISTANCE_QUANTILE: float = float(
    os.environ.get("MAHALANOBIS_DISTANCE_QUANTILE", "0.999")
)

# Half-width, in clock hours, of the history band around the scored sample.
# 1 keeps the reference hour and its two neighbours, wrapping midnight.
# The hour is the timestamp's own wall clock; nothing is timezone-shifted.
MAHALANOBIS_HOUR_WINDOW: int = int(
    os.environ.get("MAHALANOBIS_HOUR_WINDOW", "1")
)

# Minimum sample count for the Mahalanobis self-fit path (detect()).
# Chi-square calibration assumes i.i.d. samples.  A 20-step sensor
# window has strong auto-correlation (diurnal ramp), so the effective
# degrees of freedom are far below the row count and the test over-fires.
# Measured 2026-11-15: detect() on 20-step July clear-sky windows flagged
# 26/167 clean windows (16 % FPR at p=0.001); disabling the self-fit path
# eliminated all 26.  score_last_against_history (external history) is
# unaffected.  Override via MAHALANOBIS_DETECT_MIN_SAMPLES env var.
MAHALANOBIS_DETECT_MIN_SAMPLES: int = int(
    os.environ.get("MAHALANOBIS_DETECT_MIN_SAMPLES", "50")
)

# Bayesian online change-point detection (level shifts beside CUSUM).
# hazard_lambda = expected run length between changes; min_run = stable
# steps required before a run-length collapse counts as a change-point.
BOCPD_HAZARD_LAMBDA: float = float(os.environ.get("BOCPD_HAZARD_LAMBDA", "250.0"))
BOCPD_MIN_RUN: int = int(os.environ.get("BOCPD_MIN_RUN", "8"))
# A change-point must appear on at least this many sensors simultaneously
# to vote (a single channel's level shift is usually a control action).
BOCPD_MIN_SENSORS: int = int(os.environ.get("BOCPD_MIN_SENSORS", "2"))

# =============================================================================
# OT Network Security Detectors
# =============================================================================

# Max tenants kept in the per-tenant network detector registries (LRU).
NETWORK_REGISTRY_MAX_TENANTS: int = int(
    os.environ.get("NETWORK_REGISTRY_MAX_TENANTS", "500")
)

# RTT / Jitter.
# spec ref: theta_jitter=50ms (docs/anomaly_framework_spec.md §10); production
# uses 20ms (2.5x more sensitive). RTT baseline/multiplier match spec exactly.
RTT_BASELINE_MS: float = float(os.environ.get("RTT_BASELINE_MS", "2.0"))
RTT_MULTIPLIER: float = float(os.environ.get("RTT_MULTIPLIER", "3.0"))
JITTER_THRESHOLD_MS: float = float(os.environ.get("JITTER_THRESHOLD_MS", "20.0"))

# Inter-Packet Interval variation (IAT CV).
# spec ref: w=5 (docs/anomaly_framework_spec.md §11); production uses 20 for
# a steadier CV estimate on jittery links.
IAT_CV_WINDOW: int = int(os.environ.get("IAT_CV_WINDOW", "20"))
# spec ref: theta_CV=1.5, spacing multiplier=3.0 (docs/anomaly_framework_spec.md
# §11); production is more sensitive on both (CV 1.0, spacing 2.5x).
IAT_CV_THRESHOLD: float = float(os.environ.get("IAT_CV_THRESHOLD", "1.0"))
IAT_BASELINE_MEAN: float = float(os.environ.get("IAT_BASELINE_MEAN", "1.0"))
IAT_SPACING_MULTIPLIER: float = float(os.environ.get("IAT_SPACING_MULTIPLIER", "2.5"))

# TCP Handshake timing.
# spec ref: c=2.5 → 12.5ms limit (docs/anomaly_framework_spec.md §12);
# production uses 2.0 → 10ms limit (more sensitive).
TCP_BASELINE_MS: float = float(os.environ.get("TCP_BASELINE_MS", "5.0"))
TCP_DELAY_FACTOR: float = float(os.environ.get("TCP_DELAY_FACTOR", "2.0"))

# Service Response Duration.
# spec ref: N=100 (docs/anomaly_framework_spec.md §14); production uses a
# larger rolling window (1000) for a smoother dynamic P99 threshold.
SERVICE_RESPONSE_WINDOW: int = int(os.environ.get("SERVICE_RESPONSE_WINDOW", "1000"))
# spec ref: P99 (docs/anomaly_framework_spec.md §14); production uses P99.5.
SERVICE_RESPONSE_PERCENTILE: float = float(os.environ.get("SERVICE_RESPONSE_PERCENTILE", "99.5"))
SERVICE_RESPONSE_BASELINE_MS: float = float(os.environ.get("SERVICE_RESPONSE_BASELINE_MS", "120.0"))

# Isolation Forest threat scoring (19-feature).
# spec ref: theta_threat=70.0 (docs/anomaly_framework_spec.md §15); production
# uses 65.0 (more sensitive).
THREAT_SCORE_THRESHOLD: float = float(os.environ.get("THREAT_SCORE_THRESHOLD", "65.0"))
IF_THREAT_N_ESTIMATORS: int = int(os.environ.get("IF_THREAT_N_ESTIMATORS", "200"))
IF_THREAT_CONTAMINATION: float = float(os.environ.get("IF_THREAT_CONTAMINATION", "0.01"))

AUTH_ENABLED: bool = os.environ.get("AUTH_ENABLED", "false").lower() in (
    "1",
    "true",
    "yes",
)
API_CREDENTIALS: Dict[str, ApiCredential] = _parse_api_credentials()

# Single source of truth for the Redis connection default — previously
# duplicated as a literal in both src/api/main.py (FastAPICache init) and
# src/api/services/live_hub_provider.py (LiveHub publisher/subscriber clients).
REDIS_URL: str = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
REDIS_CACHE_EXPIRE_SECONDS: int = int(os.environ.get("REDIS_CACHE_EXPIRE_SECONDS", "300"))

# Server-side downsampling (migration plan G1) — readings endpoints.
DOWNSAMPLE_MAX_POINTS_FLOOR: int = int(os.environ.get("DOWNSAMPLE_MAX_POINTS_FLOOR", "100"))
DOWNSAMPLE_MAX_POINTS_CEIL: int = int(os.environ.get("DOWNSAMPLE_MAX_POINTS_CEIL", "10000"))
# Rows whose anomaly_score sits in this top quantile always survive downsampling.
# Fallback only — used when the caller does not say which rows it will highlight.
DOWNSAMPLE_ANOMALY_QUANTILE: float = float(os.environ.get("DOWNSAMPLE_ANOMALY_QUANTILE", "0.90"))
# Share of the point budget reserved for threshold-flagged rows. The live path
# scores EVERY reading, so preserving all flagged rows unconditionally would
# defeat downsampling; past this share we fall back to the quantile heuristic.
DOWNSAMPLE_ANOMALY_BUDGET_RATIO: float = float(
    os.environ.get("DOWNSAMPLE_ANOMALY_BUDGET_RATIO", "0.5")
)

# Anomaly aggregation endpoints (migration plan G3/G4).
ANOMALY_ENRICHED_DEFAULT_LIMIT: int = int(
    os.environ.get("ANOMALY_ENRICHED_DEFAULT_LIMIT", "50")
)
ANOMALY_ENRICHED_MAX_LIMIT: int = int(os.environ.get("ANOMALY_ENRICHED_MAX_LIMIT", "500"))
ANOMALY_GROUP_SAMPLE_IDS: int = int(os.environ.get("ANOMALY_GROUP_SAMPLE_IDS", "5"))

# Job progress SSE stream (migration plan G5).
JOB_EVENTS_POLL_SECONDS: float = float(os.environ.get("JOB_EVENTS_POLL_SECONDS", "2.0"))
JOB_EVENTS_MAX_SECONDS: float = float(os.environ.get("JOB_EVENTS_MAX_SECONDS", "3600"))

# === Live Monitoring (SSE) ===
# Mock SCADA data source for development and testing.
MOCK_SCADA_ENABLED: bool = _env_flag("MOCK_SCADA_ENABLED", True)
# Opt-in by design: empty means no mock scope exists, so a zero-config deploy
# generates nothing. The previous default, "tenant_1:gh_A", named a REAL
# tenant holding a customer CSV upload, and it has already caused one
# incident: on 2026-09-14/15 the mock feed wrote 11,119 and 19,394 synthetic
# rows at ~2s cadence into that scope, and 96.7% of flagged anomalies came
# from them (purged via wipe_live_demo_data on 2026-09-15). Since migration
# 028 a /resume against such a scope also survives a redeploy, so the blast
# radius grew. An operator who wants mock data must now name the scope
# explicitly, e.g. MOCK_SCADA_SCOPES="demo_tenant:gh_demo".
MOCK_SCADA_SCOPES: str = os.environ.get("MOCK_SCADA_SCOPES", "")
MOCK_SCADA_INTERVAL_SECONDS: float = float(os.environ.get("MOCK_SCADA_INTERVAL_SECONDS", "2.0"))
MOCK_SCADA_ANOMALY_RATE: float = float(os.environ.get("MOCK_SCADA_ANOMALY_RATE", "0.02"))

# Live sources stay muted until an explicit Go Live from the UI, so mock/SCADA
# data never pollutes an uploaded CSV dataset. Set to true for headless/demo
# deployments that want data flowing without a browser.
LIVE_AUTOSTART_ENABLED: bool = _env_flag("LIVE_AUTOSTART_ENABLED", False)

# Merge grace period: wait this long for all sources to report before
# emitting a merged reading (handles clock skew between vendors).
LIVE_MERGE_GRACE_SECONDS: float = float(os.environ.get("LIVE_MERGE_GRACE_SECONDS", "1.0"))

# Maximum entries retained in each Redis stream (approximate XADD trimming).
LIVE_REPLAY_BUFFER_SIZE: int = int(os.environ.get("LIVE_REPLAY_BUFFER_SIZE", "1200"))

# SSE heartbeat interval; the hub yields idle ticks at this cadence.
LIVE_HEARTBEAT_SECONDS: float = float(os.environ.get("LIVE_HEARTBEAT_SECONDS", "15.0"))

# Hard cap on a single SSE stream connection.
LIVE_MAX_STREAM_SECONDS: float = float(os.environ.get("LIVE_MAX_STREAM_SECONDS", "3600.0"))

# Whether to persist live readings to the database (disable for dry-run).
LIVE_PERSIST_ENABLED: bool = _env_flag("LIVE_PERSIST_ENABLED", True)

# Flush cadence for the live-to-DB persistence writer.
LIVE_PERSIST_FLUSH_SECONDS: float = float(os.environ.get("LIVE_PERSIST_FLUSH_SECONDS", "10.0"))

# How old the newest persisted row for a *live* scope may get before
# GET /api/live/status reports that scope as stale.
#
# Default 180 s = 18x the persistence flush cadence (10 s) and 90x the mock
# poll interval (2 s), so an ordinary flush cycle, a connector reconnect, or
# a supervised() back-off restart never trips it — only a feed that has
# genuinely stopped writing does.  Raise it for slow real SCADA vendors whose
# poll interval approaches this value.
#
# A live scope with no rows at all is also stale: "Go Live is on and nothing
# has ever been written" is precisely the production failure this signal
# exists to surface.
LIVE_STALE_AFTER_SECONDS: float = float(
    os.environ.get("LIVE_STALE_AFTER_SECONDS", "180.0")
)

# Anomaly threshold for the live scoring path.
#
# IMPORTANT: this MUST NOT inherit ANOMALY_THRESHOLD (0.8, the batch/fused-
# detector scale).  Live scores are raw LSTM-VAE reconstruction errors whose
# noise floor is ~0.017 and demo peaks reach ~0.36 — a completely different
# regime from the batch path.  The default 0.05 is calibrated so that compound
# demo episodes (scoring ≥ 0.08) reliably fire while normal noise (≤ 0.02)
# does not.  Override via the LIVE_ANOMALY_THRESHOLD env var for per-deployment
# tuning; prod already pins 0.05.
LIVE_ANOMALY_THRESHOLD: float = float(
    os.environ.get("LIVE_ANOMALY_THRESHOLD", "0.05")
)

# ---------------------------------------------------------------------------
# ADR-005 — Canonical anomaly score scale (§2, §7)
#
# SCORE_SCALE_CALIBRATION is the ONE place (p, hi) calibration pairs live.
# Do NOT write a second copy anywhere else — import this dict instead.
#
#   p  = the producer's own decision threshold (raw, pre-canonical)
#   hi = saturation value (None for unbounded scales)
#
# The upload path computes p per-file at runtime; it is NOT a constant and
# therefore has no entry here.  Pass p at the call site using the value
# returned by calibrate_threshold().
# ---------------------------------------------------------------------------
SCORE_SCALE_CALIBRATION: dict[str, tuple[float, float | None]] = {
    "live":  (LIVE_ANOMALY_THRESHOLD, None),   # raw LSTM-VAE recon error, unbounded
    "batch": (ANOMALY_THRESHOLD,      1.0),    # fused detector probability in [0, 1]
}

# Threshold on the canonical scale — simultaneously correct for every producer.
# 0.5 == the producing detector's own decision point by construction.
CANONICAL_ANOMALY_THRESHOLD: float = 0.5

# Score bands for ground-truth (synthetic) rows.  These are emitted DIRECTLY
# without running the transform — the generator has no detector and no raw score.
# Injected faults land in [0.75, 0.99]; background filler in [0.05, 0.20].
# Filler deliberately sits below the live noise floor (canonical ~0.17) so a
# fabricated normal row never outranks a real measured one.
SYNTHETIC_ANOMALY_SCORE_RANGE: tuple[float, float] = (0.75, 0.99)
SYNTHETIC_CONTEXT_SCORE_RANGE: tuple[float, float] = (0.05, 0.20)

# "<prefix><anomaly_type>" / "<prefix>context" marker written to
# SensorReading.source / RawReading.source by the inject-test synthetic
# generator (ADR-010) and read back by delete_synthetic_anomalies and the
# gas-anomaly real-data filter (src/api/routes/gas_anomalies.py). Routed
# through synthetic_source() so every writer/reader agrees on the exact
# string -- a hand-typed "synthetic_" or "Synthetic:" would make removal
# silently blind to those rows instead of raising an error.
SYNTHETIC_SOURCE_PREFIX: str = "synthetic:"


def synthetic_source(anomaly_type: str | None) -> str:
    """Build the ``source`` provenance marker for a synthetic row.

    ``anomaly_type=None`` denotes the background filler ("context") rows.
    """
    return f"{SYNTHETIC_SOURCE_PREFIX}{anomaly_type or 'context'}"


# Fixed provenance marker written to RawReading.source for every row that
# came through a plain CSV upload. Before this constant existed, the column
# instead held the CSV's own timestamp-column header string (e.g.
# "Timestamp", "datetime") -- user-controlled text that could collide with
# the "live" marker src/live/persistence.py writes (the bare literal only --
# neither persistence.py nor anything else in src/ ever writes a
# "live:<...>"-prefixed value), or with this module's own
# "synthetic:<...>" prefix above. Only the "live:<...>" prefix form is
# actually reachable from a CSV header (a bare "live" header contains none
# of the "timestamp"/"datetime"/"date"/"time" substrings csv_adapter.py's
# ts_candidates detection requires, so it is never even read as a timestamp
# column) -- a header such as "live:timestamp" wiped a whole tenant's
# upload via wipe_live_demo_data (see docs/handoff/
# source_column_collision_backfill.md). This CSV header path was the only
# producer of "live:<...>" that has ever existed; wipe_live_demo_data's
# LIKE 'live:%' arm was therefore only ever matching this bug, never a
# real live row. Nothing in src/ or tests/ reads the header string itself
# -- it was only ever carried through to this column -- so the fix drops
# that tracking entirely rather than relocating it: a fixed literal is now
# written on every CSV upload regardless of the file's own column headers,
# which is what makes collision with a reserved prefix structurally
# impossible rather than merely unlikely.
CSV_UPLOAD_RAW_SOURCE: str = "csv"


# inject_synthetic_anomalies() tuning constants
# (src/api/services/synthetic_anomalies.py).
SYNTHETIC_SAMPLE_SIZE: int = 500  # recent RawReadings sampled to learn column ranges
SYNTHETIC_DEFAULT_WINDOW_HOURS: int = 48  # injection window when none is requested
SYNTHETIC_MIN_INTERVAL_SECONDS: int = 60  # floor on spacing between injected rows

# Canonical sensor fallback statistics (min, max, mean) used when a tenant has
# no RawReading history yet to learn real column ranges from.
SYNTHETIC_CANONICAL_STATS: dict[str, tuple[float, float, float]] = {
    "temperature": (19.0, 28.0, 23.0),
    "humidity": (55.0, 72.0, 63.0),
    "co2": (380.0, 520.0, 420.0),
    "light": (0.0, 950.0, 200.0),
}

# Minimum seconds between re-emissions of a LiveAnomalyEvent while an anomaly
# episode persists (debounce to avoid flooding the SSE stream).
LIVE_ANOMALY_REEMIT_SECONDS: float = float(
    os.environ.get("LIVE_ANOMALY_REEMIT_SECONDS", "60.0")
)

# ADR-014 B4 (rules on every tick): a live rule episode ends only after this
# many consecutive ticks without a rule verdict, so a fault whose window
# rules (noise, change-point) flap for a few ticks stays one event. One
# window length.
RULE_EPISODE_QUIET_TICKS: int = SEQ_LEN

# JSON list of external data-source definitions (parsed at startup).
LIVE_SOURCES_JSON: str = os.environ.get("LIVE_SOURCES_JSON", "")

# XREAD block timeout in milliseconds (Redis Streams consumer loop).
LIVE_HUB_BLOCK_MS: int = int(os.environ.get("LIVE_HUB_BLOCK_MS", "5000"))

# Forward-fill staleness: if a channel hasn't reported in this many ticks
# (multiples of the scorer's emit_interval), the window is treated as not-warm
# and scoring pauses until the channel returns.
LIVE_FORWARD_FILL_MAX_TICKS: int = int(os.environ.get("LIVE_FORWARD_FILL_MAX_TICKS", "5"))

# --- Live detector resolution cadence ---
# How long a resolved detector is reused before the live path re-resolves the
# tenant's active model.  Five minutes is short enough that promoting a newly
# trained model takes effect without a redeploy, and long enough that the
# registry lookup plus torch.load cost is amortised over thousands of events
# on a 2 s feed.
LIVE_DETECTOR_REFRESH_SECONDS: float = float(
    os.environ.get("LIVE_DETECTOR_REFRESH_SECONDS", "300.0")
)

# Back-off after a FAILED resolution (no active model, or the checkpoint will
# not load), which is a separate interval from the success refresh above
# because the retry rate was effectively unbounded: the resolver only stamps
# its _resolved_at on success, so a tenant with no model re-ran the whole
# lookup on EVERY event.  Measured on a 2 s mock feed: 23.7 failed resolutions
# and 47.3 torch.load attempts per minute.  60 s brings that to ~1/min while
# still surfacing a newly deployed model within a minute of deployment.
LIVE_DETECTOR_MISSING_RETRY_SECONDS: float = float(
    os.environ.get("LIVE_DETECTOR_MISSING_RETRY_SECONDS", "60.0")
)

# --- Demo mode: guaranteed anomaly injection ---
# When enabled, the mock climate source (which carries ML-scored channels)
# will schedule guaranteed episodes at random intervals to ensure the demo
# always shows anomaly activity.  Does not affect non-ML sources.
MOCK_SCADA_DEMO_MODE: bool = _env_flag("MOCK_SCADA_DEMO_MODE", True)
MOCK_SCADA_DEMO_ANOMALY_MIN_SECONDS: float = float(
    os.environ.get("MOCK_SCADA_DEMO_ANOMALY_MIN_SECONDS", "60.0")
)
MOCK_SCADA_DEMO_ANOMALY_MAX_SECONDS: float = float(
    os.environ.get("MOCK_SCADA_DEMO_ANOMALY_MAX_SECONDS", "120.0")
)
# Sigma multiplier for compound demo episodes — each affected channel is
# offset by DEMO_SPIKE_SIGMA × channel_noise_std.  Empirically tuned so that
# the resulting multi-channel compound episode reliably scores >= 0.08 on the
# baseline LSTM-VAE detector (comfortable margin over a 0.05 live threshold).
MOCK_SCADA_DEMO_SPIKE_SIGMA: float = float(
    os.environ.get("MOCK_SCADA_DEMO_SPIKE_SIGMA", "25.0")
)
# Duration range (ticks) for compound demo episodes. Longer durations fill
# more of the 20-step scoring window, increasing peak score.
MOCK_SCADA_DEMO_COMPOUND_MIN_TICKS: int = int(
    os.environ.get("MOCK_SCADA_DEMO_COMPOUND_MIN_TICKS", "8")
)
MOCK_SCADA_DEMO_COMPOUND_MAX_TICKS: int = int(
    os.environ.get("MOCK_SCADA_DEMO_COMPOUND_MAX_TICKS", "12")
)

# =============================================================================
# SCADA Operational Config (Phase P1)
# =============================================================================
import json as _json


def _parse_json_env(name: str, default: dict) -> dict:
    """Parse a JSON env var; fall back to *default* on missing or parse errors."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return _json.loads(raw)
    except Exception:
        return default


# Crop setpoint profiles: per-channel day/night [lo, hi] bands.
# ``night: null`` means no separate night band — callers fall back to the day band.
# Seeded from Table 1 (Tomato / Cucumber / Sweet Pepper / Strawberry).
# Env-overridable via CROP_SETPOINT_PROFILES (JSON string).
CROP_SETPOINT_PROFILES: dict = _parse_json_env(
    "CROP_SETPOINT_PROFILES",
    {
        "tomato": {
            "temperature": {"day": [18.0, 26.0], "night": [15.0, 20.0]},
            "humidity":    {"day": [60.0, 80.0], "night": None},
            "vpd":         {"day": [0.7, 1.0],   "night": None},
            "co2":         {"day": [600.0, 1100.0], "night": None},
        },
        "cucumber": {
            "temperature": {"day": [24.0, 28.0], "night": [19.0, 22.0]},
            "humidity":    {"day": [70.0, 90.0], "night": None},
            "vpd":         {"day": [0.5, 0.8],   "night": None},
            "co2":         {"day": [800.0, 1000.0], "night": None},
        },
        "sweet_pepper": {
            "temperature": {"day": [24.0, 28.0], "night": [18.0, 22.0]},
            "humidity":    {"day": [60.0, 75.0], "night": None},
            "vpd":         {"day": [0.6, 0.9],   "night": None},
            "co2":         {"day": [600.0, 1000.0], "night": None},
        },
        "strawberry": {
            "temperature": {"day": [18.0, 24.0], "night": [10.0, 16.0]},
            "humidity":    {"day": [65.0, 75.0], "night": None},
            "vpd":         {"day": [0.2, 0.4],   "night": None},
            "co2":         {"day": [800.0, 1000.0], "night": None},
        },
    },
)

# Month → season mapping (string keys "1".."12").
# Transition months 4 (April) and 10 (October) are conservatively mapped to
# 'winter' so season-dependent detector limits use tighter cold-season thresholds
# during ambiguous shoulder periods.
# Env-overridable via DEFAULT_SEASON_MAP (JSON string).
DEFAULT_SEASON_MAP: dict = _parse_json_env(
    "DEFAULT_SEASON_MAP",
    {
        "1": "winter",
        "2": "winter",
        "3": "winter",
        "4": "winter",   # transition — conservative
        "5": "summer",
        "6": "summer",
        "7": "summer",
        "8": "summer",
        "9": "summer",
        "10": "winter",  # transition — conservative
        "11": "winter",
        "12": "winter",
    },
)

# Photoperiod window defining "day" vs "night" setpoint selection (0–23 hours).
# Env-overridable via DEFAULT_DAY_WINDOW (JSON string).
DEFAULT_DAY_WINDOW: dict = _parse_json_env(
    "DEFAULT_DAY_WINDOW",
    {"start_hour": 6, "end_hour": 22},
)

# =============================================================================
# Episode Grouping & Recovery Tagging (Tasks 3 + 5 + 5b)
# =============================================================================
# Maximum gap (seconds) between consecutive alerts on the same channel before
# they are split into separate episodes. Default: 2× expected cadence (10 min).
EPISODE_GAP_SECONDS: int = int(os.environ.get("EPISODE_GAP_SECONDS", "600"))

# Window (hours) after a stuck-fault's release during which a statistical hit
# on a DIFFERENT channel is TAGGED is_recovery=True — e.g. a heating setpoint
# or pipe-temp excursion that is a physically real controller response to the
# fault clearing, not an independent event.  Tagging is informational only:
# it never suppresses the hit or changes its score (Task 5 repurposes this
# constant from a same-channel score cap to cross-channel tagging; see
# docs/handoff/task5_spec.md).  Reused rather than duplicated so the env-var
# override key does not change.
RECOVERY_KNOCKON_WINDOW_HOURS: float = float(
    os.environ.get("RECOVERY_KNOCKON_WINDOW_HOURS", "4.0")
)

# Query-time episode merging (docs/architecture/episode_grouping.md) — groups
# historical flagged rows into episodes at request time, using the same
# CONTIGUITY GAP as the upload-path detector by default.
#
# That shared gap is the whole of the claim: the two groupers split on the
# same silence.  It does NOT mean the two views agree in general — they do
# not, and no gap constant could make them.  The query-time path sees only
# the flagged rows that were stored, and a stuck fault's span is not
# recoverable from those (one freeze stores exactly one alert row, at its
# onset), while its grouping key carries a `direction` component the
# upload-path grouper has no equivalent for.  Agreement on a stuck fault's
# span requires a shared SOURCE for the span — the persisted
# `anomaly_episodes` row — not a shared gap.
# NOTE: placed here (not near ANOMALY_GROUP_SAMPLE_IDS) because the default
# below references EPISODE_GAP_SECONDS, which must already be defined.
#
# This constant INTENTIONALLY SHADOWS EPISODE_GAP_SECONDS above and is kept
# separate on purpose — do not "unify" the two into one knob.  It defaults to
# EPISODE_GAP_SECONDS, so the detection-time and query-time groupers apply the
# same gap unless someone deliberately sets ANOMALY_EPISODE_GAP_SECONDS — the
# same gap, which is not the same as the same episodes.  It exists so the
# query-time path can be retuned independently against historical rows — a
# different gap there changes how stored readings merge on read, with no
# redeploy of the detector
# and no effect on what detection persists.  Collapsing them would remove that
# override and make any query-side experiment a change to detection.
ANOMALY_EPISODE_GAP_SECONDS: int = int(
    os.environ.get("ANOMALY_EPISODE_GAP_SECONDS", str(EPISODE_GAP_SECONDS))
)
ANOMALY_EPISODE_MAX: int = int(os.environ.get("ANOMALY_EPISODE_MAX", "200"))
# Slope magnitude below this fraction of the channel's band span per hour
# reads as "flat" rather than worsening/easing — keeps sensor noise from
# flipping the trend label.
ANOMALY_TREND_FLAT_DEADBAND: float = float(
    os.environ.get("ANOMALY_TREND_FLAT_DEADBAND", "0.05")
)

# `direction` ("drop" / "spike") is QUERY-SIDE ONLY: it is a migration-024
# trigger column on sensor_readings and a component of this path's grouping
# key.  The upload-path grouper (src/models/episode_grouper.py) has no such
# field and should not grow one.  It is also MEANINGLESS for a stuck fault on
# either path — a frozen sensor has not dropped or spiked, it has stopped
# moving — so a stuck-fault episode carries no direction at all, rather than
# an "unknown" one.
#
# Rows whose trigger_detector/direction were never persisted (LSTM-only score
# backfill, live ingestion — neither writes the migration-024 trigger columns)
# fall back to a degraded grouping key: detector="unknown", direction=None.
# That key alone cannot tell two unrelated in-band excursions on the same
# channel apart, so a channel that spends all day inside its normal band
# (e.g. the light curve's diurnal ramp) merges into one multi-hour "episode".
# When both components are degraded simultaneously, cap how far a group's
# value is allowed to drift — as a fraction of the channel's configured band
# span — before forcing a split, even if consecutive rows are within
# ANOMALY_EPISODE_GAP_SECONDS of each other.  No-ops for channels with no
# configured band (SCADA columns) — there is nothing to measure the drift
# against, so those fall back to time-gap-only contiguity.
ANOMALY_EPISODE_DEGRADED_VALUE_SPAN_FRACTION: float = float(
    os.environ.get("ANOMALY_EPISODE_DEGRADED_VALUE_SPAN_FRACTION", "0.25")
)

# =============================================================================
# Drift Watch — vendor-agnostic CUSUM on weather-removed residuals
# (2026-11-14 measurement on tenant 1d year corpus)
# =============================================================================

# Rolling baseline fit window length (weeks).
# Measured 2026-11-14: 8-week baseline captures enough weather variation
# for stable residual statistics.
DRIFT_WATCH_BASELINE_WEEKS: int = 8


# Gap between the end of the fit window and the start of the calibration
# or scoring period (weeks).  Decided on principle (2026-11-15):
#
# Q: Does a gap protect the baseline from a fault that has already
#    started but not yet alarmed?
# A: With the episode-based excursion logic and the rolling refit's
#    elevated-z exclusion (|z| > ELEVATED_Z_CEIL hours dropped from
#    refit), the baseline is already protected: early fault hours with
#    high residuals are excluded from the refit window regardless of
#    their temporal proximity. A fixed gap is therefore redundant for
#    baseline protection.
#
# A gap still has one minor benefit: it prevents autocorrelation leakage
# from the tail of the fit window into the first scored hours. For R4
# (rho_1=0.89, e-folding ~9h), two weeks of gap is generous; for R2
# (rho_1=0.84) it is similarly conservative. But the effect on measured
# FA and detection is small (see gap sensitivity table in verification).
#
# Set to 0 as the default; callers may override per-tenant.
DRIFT_WATCH_GAP_WEEKS: int = 0

# Minimum total history (weeks) before calibration is permitted.
# Layout: 8 weeks baseline + 8 weeks calibration = 16 weeks.
DRIFT_WATCH_MIN_HISTORY_WEEKS: int = 16

# Target false-alarm budget (alarms per calendar month) used when
# calibrating the CUSUM decision interval h.
# Measured 2026-11-14: 1 FA/month achieved for R1, R2, R4 on held-out data.
DRIFT_WATCH_FA_BUDGET_PER_MONTH: float = 1.0

# Minimum detection rate a self-test fault must achieve for the input to be
# ARMED (vs SHADOW). A rate below this means the input cannot reliably
# detect its target shift at the chosen threshold.
DRIFT_WATCH_DETECTION_RATE_THRESHOLD: float = 0.6

# Upper bound on h during binary search.
# Measured 2026-11-14: R4 (RH virtual sensor) required h=200 to approach
# 1 FA/month on calibration data.
DRIFT_WATCH_CALIBRATION_H_MAX: float = 200.0

# DEPRECATED: superseded by episode-based excursion logic (2026-11-15).
# The old re-arm fraction governed when a direction could fire again
# after an alarm. The new logic resets the accumulator to zero after
# each alarm and uses QUIET_HOURS to separate episodes instead.
# Kept for backward compatibility; not imported by drift_watch.py.
DRIFT_WATCH_REARM_FRACTION: float = 0.5






# Physics (Tetens) independence test: if the baseline residual sigma is at
# or below this value (g/m^3), the humidity deficit is classified as
# *derived* from temperature + RH (not an independent measurement).
# Measured 2026-11-14: tenant 1d corpus baseline sigma = 0.043 g/m^3,
# which is at the integer-rounding quantisation level. True independent
# HD sensors (capacitive / chilled mirror) show sigma > 0.5 g/m^3.
DRIFT_WATCH_PHYSICS_DERIVED_SIGMA_CEIL: float = 0.1

# Schema version for serialised DriftInputState (bump on breaking changes).
DRIFT_WATCH_SCHEMA_VERSION: int = 2

# Default minimum-shift targets in native units (passed by the caller via
# DriftInputSpec.min_shift; these are reference values for documentation).
# Measured 2026-11-14: these shifts are reliably detected with the
# calibrated CUSUM at <= 1 FA/month.
DRIFT_WATCH_DEFAULT_SHIFT_TEMP_C: float = 0.5   # C
DRIFT_WATCH_DEFAULT_SHIFT_RH_PCT: float = 2.0   # %RH
DRIFT_WATCH_DEFAULT_SHIFT_HD_GM3: float = 0.3   # g/m^3

# Self-test injection parameters.
# Bias levels as multiples of min_shift (e.g. [1, 2, 4] -> 0.5, 1.0, 2.0 C).
DRIFT_WATCH_INJECT_BIAS_LEVELS: Tuple[float, ...] = (1.0, 2.0, 4.0)
# Drift rate as a multiple of min_shift per week.
DRIFT_WATCH_INJECT_DRIFT_RATE: float = 1.0
# Drift duration (weeks).
DRIFT_WATCH_INJECT_DRIFT_WEEKS: int = 4
# Number of injection start points spread across the calibration period.
DRIFT_WATCH_INJECT_N_STARTS: int = 5

# Episode-based excursion logic: after a CUSUM alarm, the accumulator
# resets to zero and keeps accumulating. Consecutive alarms while the
# residual stays shifted are reported as ONE ongoing episode. A new
# episode starts only after the direction has been quiet (no alarm) for
# this many hours.
# 72 hours (3 days) separates noise-driven re-triggers from genuine
# independent events: typical autocorrelation e-folding time for R4
# (rho_1=0.89) is ~9 hours, so a noise excursion decays within 30 hours.
DRIFT_WATCH_QUIET_HOURS: int = 72

# Rolling baseline refit interval (weeks). For model-based inputs
# (paired_probes, virtual_sensor), the Ridge model and residual scale
# (mu, sigma) are refit on the trailing baseline window every this many
# weeks. Physics inputs stay frozen (no model to refit).
DRIFT_WATCH_REFIT_INTERVAL_WEEKS: int = 1

# Elevated z-score ceiling for excluding hours from a rolling refit.
# Hours where |z| > this threshold are excluded from the refit baseline
# to prevent fault contamination. This is a robust-estimation proxy for
# the coordinator's requirement that elevated/alarm hours be excluded.
DRIFT_WATCH_ELEVATED_Z_CEIL: float = 3.0

# Master switch for the shadow drift-watch run at the end of each CSV upload.
# Default on; "0"/"false"/"no"/"off" disable it entirely (a disabled call
# returns without touching the database).
DRIFT_WATCH_SHADOW_ENABLED: bool = _env_flag("DRIFT_WATCH_SHADOW_ENABLED", True)

# -----------------------------------------------------------------------------
# Drift Watch alert policy — ADR-013 (docs/architecture/ADR-013-drift-watch-
# alert-policy.md). These govern when a drift-watch episode may become an
# operator alert. The detector itself is unaffected: episodes are stored and
# shown on the Drift Watch page whatever these say.
# -----------------------------------------------------------------------------

# Global kill switch for drift-watch alerts (ADR-013 §7). Default OFF: with it
# off, no input's alert_state leaves ``off`` and no ``drift_watch`` row reaches
# ``anomaly_episodes``. Per-scope enabling is a separate admin action on top of
# this flag, so turning it on alone alerts nobody.
DRIFT_WATCH_ALERTS_ENABLED: bool = _env_flag("DRIFT_WATCH_ALERTS_ENABLED", False)

# Minimum |robust offset| for an alert, as a multiple of the input's min_shift
# (ADR-013 §5): 2.0 -> 1.0 C, 4.0 %RH, 0.6 g/m^3 at the default shifts.
# min_shift is a detection target chosen so the self-test can prove
# sensitivity, not an action threshold: 0.5 C is inside normal probe
# tolerance. 2x is the middle self-test bias level, so detection is proven
# there, and it stays below the upload EMA bias limit (2 C, 5 %RH) so drift
# watch still adds value under that detector. 1x was rejected (not
# actionable), 4x was rejected (overlaps the bias detector).
DRIFT_WATCH_ALERT_MIN_OFFSET_MULT: float = 2.0

# Weeks of out-of-sample scored data (strictly after calibration_window_end)
# an input needs before it can become alert-eligible (ADR-013 §3). The
# calibration rate rests on about one episode in 1.84 months, in-sample and
# one season; 12 weeks is close to one full rate window of independent
# evidence before the rate is trusted.
DRIFT_WATCH_ALERT_MIN_OOS_WEEKS: int = 12

# Trailing window (weeks, about 3 months) over which the out-of-sample
# false-alarm count is taken (ADR-013 §3). At the 1.0/month budget the mean
# count per window is about 3, which the ENABLE/SUSPEND edges below assume.
DRIFT_WATCH_ALERT_RATE_WINDOW_WEEKS: int = 13

# off/suspended -> eligible needs a trailing-window OOS count <= this
# (ADR-013 §3): 3 per 13 weeks is about 1.0/month, the FA budget
# (DRIFT_WATCH_FA_BUDGET_PER_MONTH). Unlabelled episodes count, so the figure
# is an upper bound on the true false-alarm rate.
DRIFT_WATCH_ALERT_ENABLE_MAX_COUNT: int = 3

# enabled -> suspended (automatic) when the trailing-window OOS count is
# >= this (ADR-013 §3). At a true rate equal to the budget (Poisson mean 3
# per window), P(count >= 7) is about 3.4% per window, so a healthy input is
# rarely suspended by chance; P(count >= 6) of about 8.4% was judged too
# jumpy. The gap 3..7 is hysteresis so the state does not flap.
DRIFT_WATCH_ALERT_SUSPEND_MIN_COUNT: int = 7

# An alert is written only if the episode's last_confirmed_ts is within this
# many days of the newest scored hour (ADR-013 §4). Uploading a year of
# history then raises historical episodes on the page, not a burst of
# alerts at once.
DRIFT_WATCH_ALERT_RECENCY_DAYS: int = 14

# =============================================================================
# ADR-014 step A2 -- scoring-profile ``legacy_*`` values
# =============================================================================
# docs/architecture/ADR-014-one-scoring-path.md §2.3: during migration every
# ACCIDENTAL difference between the three scoring paths is held as a
# temporary profile field named ``legacy_*`` whose value is today's
# behaviour. The values live here, one dict per field, keyed by profile name
# (``batch`` = upload sync + async, ``stream`` = live, ``api`` = the
# inference routes); src/models/scoring/profiles.py turns them into the
# three ScoringProfile instances. Intentional differences (spike horizon vs
# lag, spike pairs, OOB policy, LSTM decision, explain policy) are NOT here:
# they are built from the existing constants they come from today.
#
# Nothing reads a profile yet (A2 adds types only), so changing a value
# below changes no behaviour until the core is wired in (A3-A8). Each
# convergence PR in Phase B flips one field to the shared value and then
# deletes the dict. Do not add per-deployment env overrides: these record
# what the code does, they are not tuning knobs.
#
# String values are enum member values of the matching type in
# src/models/scoring/profile.py; an unknown string fails at import.

# §1 row 1 (verdict ?), converges in B5. Upload computes file-adaptive
# ranges from a head sample (cold_run_upload.py); live normalises with the
# fixed SENSOR_RANGES; the API is sent an already-normalised window and the
# pipeline denormalises with config ranges. The checkpoint does not record
# its training ranges (OQ3), so no path can be called correct yet.
LEGACY_NORMALISATION: Dict[str, str] = {
    "batch": "file_adaptive",
    "stream": "fixed_sensor_ranges",
    "api": "caller_normalised",
}

# §1 row 4. A6 (#158) removed live's own MSE copy: attribution.py's
# forward_pass_sync is now ModelScorer (models/inference.py), so the tick
# score is the core's maths. "stream" stays True because a second forward
# pass still runs on that path: live enrichment builds the pipeline, and
# ComprehensiveInferencePipeline._run_lstm_vae scores the same window again
# through AnomalyDetector.predict_batch_enriched (a separate copy of the
# maths, proved bit-equal to ModelScorer by the A3 tests). Batch and API run
# one pass per window. Converges when live hands its one score to the core
# instead of re-scoring in enrichment (B2/B4).
LEGACY_DUPLICATE_LSTM_FORWARD: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": False,
}

# §1 rows 2, 6-9, 12-13, 18 (§1 summary item 1). B4 converged 2026-11-28
# (user decision "Score only + rules"): every path runs the rule detectors
# on every window, and live publishes its LSTM score as a field only. True
# is the legacy live mode, which ran the rules only after the LSTM score
# crossed LIVE_ANOMALY_THRESHOLD. Reason for the change: live normalises
# with the fixed SENSOR_RANGES, so the live LSTM flags 40-100% of clean
# ticks; as a gate it both floods operators and hides faults (a spike, band
# breach or OOB row the LSTM scores low was never checked).
LEGACY_RULES_BEHIND_LSTM: Dict[str, bool] = {
    "batch": False,
    "stream": False,
    "api": False,
}

# §1 rows 6 (upload), 7, 8 (upload), 12, 13, decided per detector in B7.
# The window rules (setpoint/climate, band breach, noise, diurnal, BOCPD)
# exist only inside the comprehensive pipeline, which upload never calls.
# B7 may keep some of them off on upload, but only after a measurement.
LEGACY_WINDOW_RULES_ENABLED: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}

# §1 row 9 ("seasonal scaling on one path A"). B8 converged 2026-11-29
# (user decision): no path scales the MAD spike floor, so every path uses
# the configured floor as-is, as upload always did. True is the legacy
# pipeline mode, which multiplied the floor by the seasonal scaler factor.
# Reason for the change, measured on one tenant-year: false spike flags
# (live votes / upload rows) were 1/9 with scaling OFF against 10/17 with
# it ON (scaler fitted on the production DB window, cap 50k rows) or 5/13
# (fitted on the full year). ON gained only 0-4 of 60 injected +3 C
# spikes and nothing at +6 C. The accuracy gate is identical either way
# (0.99701) because its scaler is identity. The ON factor also depends on
# which rows are in the DB window (temp winter 0.75 at cap 50k, 1.00 on the
# full year), so ON results are not stable. The scaler itself stays: the
# noise target and the CUSUM decision interval still read it.
LEGACY_SPIKE_FLOOR_SEASONAL_SCALING: Dict[str, bool] = {
    "batch": False,
    "stream": False,
    "api": False,
}

# §1 row 11 (verdict ?). Dual-sensor bias / correlation runs only when the
# caller passes ``sensor_pairs``, which only the comprehensive API routes
# accept; upload has paired columns but never passes them, live has none.
LEGACY_SENSOR_PAIRS_SUPPORTED: Dict[str, bool] = {
    "batch": False,
    "stream": False,
    "api": True,
}

# §1 rows 12, 15, 25, converges in B2. Live enrichment builds a NEW
# pipeline per episode (live/enrichment.py), so diurnal, CUSUM/EMA and
# every other cache start cold each time; CUSUM/EMA is also only updated on
# LSTM-flagged windows. Upload holds per-upload carries; the API keeps one
# cached pipeline.
LEGACY_PIPELINE_PER_EPISODE: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": False,
}

# §1 rows 12, 16, 26, converges in B1. When no sequence_timestamp reaches
# the pipeline it reads the wall clock for day/night bands, diurnal hour,
# season and the nocturnal-light check (#123 is fixed only where a timestamp
# is passed). Upload uses data timestamps ("never"); live enrichment never
# passes one ("always"); /comprehensive passes one but /batch does not, and
# /api/inference stamps high_anomalies with now() ("when_timestamp_absent").
LEGACY_WALLCLOCK: Dict[str, str] = {
    "batch": "never",
    "stream": "always",
    "api": "when_timestamp_absent",
}

# §1 row 17 (verdict ?). The 288-row rolling z-score over all raw columns
# needs history and runs on upload only. Since A7 its core form is
# src/models/scoring/stream_stages.rolling_z_stage (gated by this field).
LEGACY_ROLLING_Z_ENABLED: Dict[str, bool] = {
    "batch": True,
    "stream": False,
    "api": False,
}

# §1 row 18, converges in B4. The 6 h duration-based stuck detector
# (StuckCarry, data timestamps) runs on upload only; live and the API see
# only the 20-sample setpoint flatline, so a long freeze is invisible there.
# Since A7 its core form is stream_stages.duration_stuck_stage (gated here).
LEGACY_DURATION_STUCK_ENABLED: Dict[str, bool] = {
    "batch": True,
    "stream": False,
    "api": False,
}

# §1 row 20, converges in A4/A8. Upload picks the trigger per timestamp by
# anomaly_rank_key (cold_run_upload.py); the pipeline uses
# _RULE_PRECEDENCE with band breach last.
LEGACY_PRECEDENCE: Dict[str, str] = {
    "batch": "upload_rank_key",
    "stream": "rule_precedence",
    "api": "rule_precedence",
}

# §1 row 21, converges in A8. Upload labels at READ time from
# trigger_detector (fault_classification.py); a live tick carries
# attribution only and fault_type arrives later on anomaly-detail; the
# comprehensive API returns fault_type in the response.
LEGACY_LABELLING: Dict[str, str] = {
    "batch": "read_time_trigger_map",
    "stream": "deferred_anomaly_detail",
    "api": "in_response",
}

# §1 row 22. Upload groups alerts with group_alerts_into_episodes and
# persists stuck episodes; live keeps an in-memory LSTM episode (uuid,
# monotonic debounce, not persisted); the API has no episodes.
LEGACY_EPISODE_GROUPING: Dict[str, str] = {
    "batch": "upload_grouper",
    "stream": "in_memory_lstm_episode",
    "api": "none",
}

# §1 row 24, converges in B6. Drift watch runs from the on-upload hook
# only; a live-only scope gets drift episodes only from the manual backfill.
LEGACY_DRIFT_WATCH_HOOK: Dict[str, bool] = {
    "batch": True,
    "stream": False,
    "api": False,
}

# §1 row 25, converged in B3 (2026-11-28). Before B3 the pipeline's EWMA/POT
# tracker cache and its LearningState row were keyed by tenant only
# (comprehensive_pipeline _load_trackers), so greenhouses of one tenant
# shared an adaptive threshold and CUSUM/EMA state, and the last greenhouse
# to save won. Now every path keys that state by (tenant, greenhouse); a
# greenhouse with no saved entry starts cold, and the legacy tenant-level
# blob is kept for rollback (set True to restore it). Live reaches the same
# code through its per-scope pipeline. Upload has no EWMA/POT.
LEGACY_TRACKER_KEY_TENANT_ONLY: Dict[str, bool] = {
    "batch": False,
    "stream": False,
    "api": False,
}

# §1 row 1, step B5. A checkpoint now records the (min, max) per channel it
# was trained with (CHECKPOINT_NORMALISATION_RANGES_KEY below), and a path
# with this flag False normalises the LSTM input with those ranges. True is
# today's behaviour per path, as LEGACY_NORMALISATION describes it: upload
# uses the file-adaptive head-sample ranges, live uses the fixed
# SENSOR_RANGES, the API feeds the caller's SENSOR_RANGES-normalised window
# to the model as-is. A checkpoint with no stored ranges (every checkpoint
# saved before B5) keeps that legacy behaviour on its path even when the flag
# is False, so flipping the flag changes nothing for a model until it is
# retrained or backfilled. The pipeline's API input contract (a window
# normalised with SENSOR_RANGES, denormalised for the rules) does not change:
# with the flag False the pipeline re-scales that window to the checkpoint's
# ranges for the forward pass only.
#
# "stream" and "api" flip to False by user decision 2026-11-29, measured on
# production (tenant_1 shadow model, 3 clean weeks, 1997 live windows each):
# live LSTM false flags 906/919/1235 with the legacy SENSOR_RANGES fell to
# 0/75/169 with the checkpoint's ranges. Checkpoints without ranges keep the
# legacy behaviour on both paths. "batch" stays True: the upload score flip
# needs its own measurement.
LEGACY_IGNORE_CHECKPOINT_RANGES: Dict[str, bool] = {
    "batch": True,
    "stream": False,
    "api": False,
}

# ADR-016 §1.1 (live warm-up). True is the legacy behaviour: the live scorer
# waits until all four canonical channels have been seen, and the rules wait
# for a deployed LSTM model. False runs the rules on every tick with the
# channels the site measures (an absent channel stays NaN, never a value), and
# scores the LSTM only when a model is deployed and every channel it reads is
# present. Only "stream" is read; the other paths have no live warm-up.
# "stream" is False (new behaviour): replaying 25 clean weeks of the tenant
# year with the CO2 column absent gave 50381 scored ticks and 8 / 12 / 17
# episodes per week (median / p90 / max); True gave 0 ticks and 0 episodes.
LEGACY_LIVE_REQUIRE_ALL_CHANNELS: Dict[str, bool] = {
    "batch": True,
    "stream": False,
    "api": True,
}

# §1 row 5, step B9 (OQ2). User decision 2026-11-29, "Score only
# everywhere": the LSTM gives a score on every path and never raises an alert
# by itself; only the rules raise alerts. True is the legacy behaviour: an
# LSTM score above the profile's lstm_decision threshold alone makes the
# window an anomaly. "api" (the comprehensive pipeline: /comprehensive,
# /batch, and the live explain run, which uses the same profile) flips to
# False here; the pipeline still computes the threshold (max(EWMA, POT),
# fallback ANOMALY_THRESHOLD) and returns it with the score as information,
# and the EWMA/POT trackers keep learning from every score. "stream" is
# False since B4: the live tick runs the rules on every reading and the LSTM
# is a field only. "batch" (upload_portions.finalize_scores: an LSTM high row
# for every score above the file threshold) flips to False by user decision
# 2026-11-29 ("score only everywhere"); the scores and the file threshold
# (threshold_used, threshold_method) stay on the upload response as
# information. Measured 2026-11-29 with run_cold_run_upload: with the fixture
# checkpoint the robust gate (COLD_RUN_ROBUST_GATE_Z) lifts the cutoff above
# every score, so no LSTM row exists and the flip is a no-op; with a tenant
# cold-start checkpoint the gate does not lift it, P99.9 applies, and the
# flip removes 2 LSTM-only rows (1 "__lstm__" episode) per tenant clean week
# and 105 rows (12 episodes) on the tenant year, all persisted as fault_type
# "unknown". It removes those rows and their episodes and nothing else.
LEGACY_LSTM_ALERTS: Dict[str, bool] = {
    "batch": False,
    "stream": False,
    "api": False,
}

# Top-level checkpoint key that holds the training normalisation ranges as a
# list of [min, max] pairs, one per input channel, in physical units. Not
# inside ``model_config``: AnomalyDetector passes that dict to LSTMVAE(**...).
CHECKPOINT_NORMALISATION_RANGES_KEY: str = "normalisation_ranges"

# =============================================================================
# ADR-014 step B7 -- upload window rules, one measured decision per rule
# =============================================================================
# docs/architecture/ADR-014-one-scoring-path.md §1 rows 6, 7, 8, 12, 13 and
# Phase B row B7. Live and the inference API run five window rules inside
# the per-window votes (src/models/scoring/votes.py, window_rules.py), gated
# there by LEGACY_WINDOW_RULES_ENABLED. Upload never ran them. B7 adds each
# rule as a vectorised upload stream stage
# (src/models/scoring/window_stages.py), and each stage reads ONLY its own
# dict below, so each rule can be switched on (or left off) after its own
# measurement. "stream" and "api" record that the rule runs on that path
# today (through the window vote); the upload stages read only "batch".
#
# "batch" was False for all five when B7 landed (no upload output change);
# noise is now on (see its dict), the other four stay off. A rule is
# switched on for upload only with the measurement that justifies it
# (accuracy gate, tenant-year clean alerts per week, injected-fault recall),
# and then the dict is deleted when every path agrees. Not a tuning knob: no env override.

# §1 row 8. Variance-ratio noise vote (high-pass + second-difference
# variance) on the 20-row window ending at each row.
# "batch" True: user decision 2026-11-30 to include noise in upload alerts,
# accepting B7's tenant-year rate of median 0 / p90 5.8 / max 11 upload
# episodes per clean week (mostly July-August), over the alert budget.
LEGACY_NOISE_RULE_ENABLED: Dict[str, bool] = {
    "batch": True,
    "stream": True,
    "api": True,
}

# §1 row 13. BOCPD change point on >= BOCPD_MIN_SENSORS non-light sensors in
# the 20-row window ending at each row.
LEGACY_CHANGE_POINT_RULE_ENABLED: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}

# §1 row 12. Hourly z-score of each row against a diurnal profile. The
# upload diurnal stage was removed (ADR-106): this dict is a record with no
# reader (the profile field it fills is read by nothing) until the B7 flags
# are decided together.
LEGACY_DIURNAL_RULE_ENABLED: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}

# §1 row 7. Operator day/night crop band breach of the last
# BAND_BREACH_DEBOUNCE_K rows. Findings only: promotion to an anomaly stays
# precedence (precedence.band_promotion: stored overrides, nothing else
# fired).
LEGACY_BAND_RULE_ENABLED: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}

# §1 row 6. Setpoint / RH / thermal-divergence / 20-sample flatline rules.
# On upload the climate extras (setpoint, plant, outdoor, solar, measured HD
# columns) come from each row's raw record.
LEGACY_SETPOINT_RULE_ENABLED: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}

# B7 upload window stages: windows scored per vectorised block. Memory bound
# only (a block of BOCPD run-length posteriors is rows x seq_len floats); the
# result does not depend on it.
UPLOAD_WINDOW_RULE_BLOCK_ROWS: int = 8192

# =============================================================================
# Upload precision: daylight noise baseline and exogenous rolling-z columns
# =============================================================================
# "batch" is False on both flags (user decision 2026-12-05, accepting the
# measured recall cost below); "stream" and "api" stay True. Only the upload
# stages read them (window_stages.noise_stage, stream_stages.rolling_z_stage);
# "stream" and "api" record that those paths keep the legacy behaviour (live and
# the inference API do not run either stage). Not a tuning knob: no env override.
#
# Measured 2026-12-05 on the real upload path (run_cold_run_upload, tenant
# year, both flags True): 50 of the 69 episodes in the 25 clean weeks are the
# noise rule and 3 are rolling z on wind speed. Both False: 18 episodes, 2 of
# them noise (per clean week median 0 / p90 1.6 / max 4, was 1 / 8 / 11). Clean windows exceed the fixed noise ratio only
# when the window's mean light is above NOISE_DAYLIGHT_LIGHT_WM2: vents are
# open (median vent 68 % on humidity episodes, 34 % on temperature, against a
# 7 % daytime median) and outside air mixes in. That is process variance, not
# a sensor losing precision (docs/ANOMALY_CATALOG.md §5).

# True: the batch noise stage uses the fixed NOISE_BASELINE_VARIANCE in every
# window (legacy; batch until 2026-12-05). False: a window whose mean light exceeds
# NOISE_DAYLIGHT_LIGHT_WM2 must exceed NOISE_DAYLIGHT_BASELINE_FACTOR times
# the ratio threshold; darker windows, and windows with no finite light, are
# scored with the fixed baseline.
LEGACY_NOISE_DAYLIGHT_FIXED_BASELINE: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}
# Window mean light (canonical W/m²) above which ventilation is treated as
# active. Calibrated on the first 13 clean tenant weeks (weeks 0-24 of 2026)
# only: the lowest light bin (0-10, 10-100, 100-300, 300-600, 600+) with any
# clean window above the fixed ratio. Below 300 the clean maximum ratio was
# 8.1 (temperature) and 3.7 (humidity), against a threshold of 10.
NOISE_DAYLIGHT_LIGHT_WM2: float = 300.0
# Ratio multiplier in those windows. The lowest of 1.5, 2, 2.5, 3, 4 that left
# no daylight noise episode in the same 13 calibration weeks (1.5: 6, 2: 4,
# 2.5: 1, 3: 0). No margin step was added. Recall cost: injected temperature
# noise of sigma 1 °C stays above 3 x 10 in about 95 % of pure-noise windows;
# smaller noise, and humidity noise below about sigma 4 %, is then found only
# in darker windows.
NOISE_DAYLIGHT_BASELINE_FACTOR: float = 3.0

# True: rolling z scores every column is_cold_run_stat_column accepts,
# outdoor weather included (legacy; batch until 2026-12-05). False: columns whose lowered name contains
# a ROLLING_Z_EXOGENOUS_SUBSTRINGS token are left out of rolling z. They stay
# in the raw rows, so psychrometric and setpoint context still read them.
LEGACY_ROLLING_Z_EXOGENOUS_COLUMNS: Dict[str, bool] = {
    "batch": False,
    "stream": True,
    "api": True,
}
# Outside-weather roles among the columns rolling z can accept (the include
# tokens are temp/humid/wind/deficit/measured_hd, so light, rain and
# radiation never reach it). An outdoor excursion is weather, not a
# greenhouse fault. Pipe temperatures (heating circuit) and plant temperature
# are greenhouse quantities and are NOT listed: a heating-circuit failure is a
# real fault and rolling z is its only upload detector.
ROLLING_Z_EXOGENOUS_SUBSTRINGS: Tuple[str, ...] = (
    "outdoor",
    "outside",
    "external",
    "wind",
)

# =============================================================================
# Shadow cold-start retrain (B5 rollout steps 1-2, user approval 2026-11-29)
# =============================================================================
# scripts/shadow_retrain_cold_start.py stores a shadow checkpoint under
# "<SHADOW_ARTIFACT_PREFIX>/<tenant>/<greenhouse>/<run_id>" in model_artifacts
# and writes NO model_version / model_deployment row, so no selection rule
# (ModelRegistry.get_active_model: model_deployment.is_current) can reach it.
# The key is version-scoped and written insert-only (never the upsert
# put_checkpoint does), so it can never replace the bytes of an existing key
# (BACKLOG-9: every tenant_1 model_version row points at cold_start/<tenant>).
SHADOW_ARTIFACT_PREFIX: str = "shadow/cold_start"

# Key prefixes production code writes with the put_checkpoint upsert:
# cold-start training (src/api/services/cold_start_training.py), the retrain
# worker (src/workers/retrain_consumer.py) and upload blobs. A shadow key
# must not start with any of them.
PRODUCTION_ARTIFACT_PREFIXES: Tuple[str, ...] = ("cold_start/", "retrained/", "uploads/")

# Rows per keyset page when the shadow tools read sensor_readings. Bounded so
# each statement stays well inside DB_COMMAND_TIMEOUT on Railway.
SHADOW_READINGS_PAGE_ROWS: int = 20000

# run_id format (UTC) used in the shadow artifact key when none is given.
SHADOW_RUN_ID_FORMAT: str = "%Y%m%dT%H%M%SZ"

# Key inside a shadow checkpoint dict that carries its provenance (tenant,
# greenhouse, rows, seed, Pass-1 metrics, artifact key). Loaders ignore it.
SHADOW_METADATA_KEY: str = "shadow_metadata"

# =============================================================================
# Site channel inventory (ADR-016 §2.2/§2.4, ADR-026 §4.3, phase P1b)
# =============================================================================
# Minimal defaults chosen in ADR-026, NOT calibrated values. These are
# uncalibrated P1b defaults owned by P1c, which calibrates them; do not tune
# them here. Plain constants, no environment override (the backend reads them
# as is).

# A channel whose span of finite samples (last - first + its median sample
# interval) is shorter than this stays 'calibrating'. ADR-016 §2.2 says
# placeholder, imputed, duplicate and flatline are decidable in 1 day.
SITE_INVENTORY_MIN_DECISION_SPAN_HOURS: float = 24.0

# Trailing window of the daily inventory refresh: the 24 h decision span plus
# 2 h slack for edge samples and a late run.
SITE_INVENTORY_DAILY_WINDOW_HOURS: float = 26.0

# =============================================================================
# Site detectors on stored readings (ADR-030 §4, §5, §9.1)
# =============================================================================
# Read by src/models/site_detection/. Plain constants, no environment
# override, except SITE_DETECTOR_ALERTING_FORCE_OFF, which can only force
# alerting off (ADR-045 §5).

# Alert budget per detector and per site, in episodes per clean week
# (ADR-016 §4.4): median <= 1 and p90 <= 3.
SITE_DETECTOR_BUDGET_MEDIAN: float = 1.0
SITE_DETECTOR_BUDGET_P90: float = 3.0

# Clean weeks a calibration needs: at least 4, target 8 (ADR-016 §4.2).
SITE_DETECTOR_MIN_CLEAN_WEEKS: int = 4
SITE_DETECTOR_TARGET_CLEAN_WEEKS: int = 8

# Roles a per-channel detector may score (ADR-016 §4.1).
SITE_DETECTOR_SCORABLE_ROLES: Tuple[str, ...] = ("indoor_sensor", "heating_circuit")

# Channel statuses that satisfy a requirement (ADR-016 §2.2, ADR-030 §4).
SITE_DETECTOR_USABLE_STATUSES: Tuple[str, ...] = ("measured", "suspect")

# Alert-sample runs less than this many minutes apart are one episode
# (ADR-029 §2.3 item 5).
SITE_DETECTOR_EPISODE_GAP_MINUTES: int = 60

# Longest list allowed in detector params/evidence: evidence holds aggregates,
# never a series. Same as the LLM_MAX_SERIES_LEN default (ADR-018 §4.3).
SITE_DETECTOR_EVIDENCE_MAX_LIST: int = 8

# Longest list allowed in detector params (assert_params_value), ADR-090 D3.
# A SAFETY LIMIT, NOT A TUNED VALUE: set before any run of the build, far below
# the 288 samples of one day at the five-minute cadence, so a params list still
# cannot hold a series. Evidence keeps SITE_DETECTOR_EVIDENCE_MAX_LIST.
SITE_DETECTOR_PARAMS_MAX_LIST: int = 64

# Coverage floor of the bound channels for a UTC week to count as clean
# (ADR-030 §5). A default, NOT a calibrated value.
SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE: float = 0.9

# Alerting switch per detector kind, keyed by detector id (ADR-030 §9.1).
# Every detector id is added here with False by its own task. A True needs a
# recorded gate (ADR-030 §9, §12). Not a tuning knob: no env override towards
# on. SITE_DETECTOR_ALERTING_FORCE_OFF can only force ids off (ADR-045 §5,
# applied right below the literal); it must be set on the api AND the worker
# service, since site detectors run in both.
# Gate PR-G3: go, Eugene, 2026-12-10 (ADR-030 §12) for stuck_tolerant and
# pair_air_canopy only. Evidence: tests/research/results/product_stuck.md,
# tests/research/results/product_pairs.md. A site still alerts only while it
# meets its own out-of-fold budget (run_site_detectors), otherwise shadow.
SITE_DETECTOR_ALERTING_ENABLED: Dict[str, bool] = {
    "stuck_tolerant": True,
    "pair_psychrometric": False,
    "pair_air_canopy": True,
    "pair_redundant": False,
    # Record: ADR-107 D8 (not an ADR-030 gate). The gate is the user's own mark:
    # the kind fires only inside periods a user declared empty.
    "activity_in_empty_house": True,
}

# Kill switch (ADR-045 §5): a comma list of detector ids, or `all`, whose
# alerting is forced off. Read once at import; can never switch an id on.
SITE_DETECTOR_ALERTING_FORCE_OFF_ENV: str = "SITE_DETECTOR_ALERTING_FORCE_OFF"

# activity_in_empty_house (ADR-107 D7): activity in a greenhouse a user marked
# empty. Every value below is a TYPED DEFAULT, NOT CALIBRATED and NOT MEASURED
# (ADR-107 section 9 item 3); no environment override.
# Runs of one binding less than this many hours apart are one episode. Typed
# default, not calibrated, not measured: with 72 h a binding opens at most 3
# episodes in a week, so the over-budget demotion (more than 3 in each of two
# weeks) cannot switch the rule off silently (ADR-107 D7).
SITE_REGIME_EPISODE_GAP_HOURS: float = 72.0
# A pipe or light condition must hold this many minutes. Typed default, not
# calibrated, not measured.
SITE_REGIME_MIN_MINUTES: int = 30
# Pipe warmer than indoor air by at least this many degC. Typed default, not
# calibrated, not measured.
SITE_REGIME_PIPE_ABOVE_AIR_C: float = 5.0
# A vent or screen position change of at least this much between consecutive
# samples. Typed default, not calibrated, not measured.
SITE_REGIME_POSITION_STEP: float = 5.0
# Indoor air rise of at least this many degC within the window below. Typed
# default, not calibrated, not measured.
SITE_REGIME_AIR_RISE_C: float = 3.0
# Window of the air rise rule, in minutes. Typed default, not calibrated, not
# measured.
SITE_REGIME_AIR_RISE_WINDOW_MINUTES: int = 120
# Outdoor air rise below this many degC in the window counts as "outdoor air did
# not rise". Typed default, not calibrated, not measured.
SITE_REGIME_OUTDOOR_RISE_C: float = 1.0


def _force_off_tokens(raw: Optional[str]) -> List[str]:
    if raw is None or not raw.strip():
        return []
    tokens = [t.strip().lower() for t in raw.split(",")]
    return [t for t in tokens if t]


def site_detector_alerting_forced_off_ids(
    keys: Iterable[str], raw: Optional[str]
) -> FrozenSet[str]:
    """The ids of ``keys`` the kill switch value ``raw`` forces off.

    Same parsing as ``site_detector_alerting_after_force_off``: blank forces
    nothing; ``all`` or any unknown token forces every key; else the listed
    keys. Pure: no logging, no environment read.
    """
    known = set(keys)
    tokens = _force_off_tokens(raw)
    if not tokens:
        return frozenset()
    if "all" in tokens or any(t not in known for t in tokens):
        return frozenset(known)
    return frozenset(tokens)


def site_detector_alerting_after_force_off(
    enabled: Dict[str, bool], raw: Optional[str]
) -> Dict[str, bool]:
    """Return a new dict: ``enabled[key] and not forced`` for every key.

    ``raw`` None/empty/blank forces nothing. Otherwise it is split on commas;
    tokens are stripped and lower-cased, empty ones dropped. ``all`` or any
    token that is not a key of ``enabled`` forces every key off (a typo fails
    to the safe side); else the listed keys are forced off. Never mutates
    ``enabled`` and reads no environment or global state.
    """
    if raw is None or not raw.strip():
        return {key: enabled[key] for key in enabled}
    tokens = _force_off_tokens(raw)
    unknown = sorted({t for t in tokens if t != "all" and t not in enabled})
    forced = set(site_detector_alerting_forced_off_ids(enabled, raw))
    result = {key: bool(enabled[key] is True and key not in forced) for key in enabled}
    message = "%s=%r: site-detector alerting forced off for %s"
    args: List[object] = [
        "SITE_DETECTOR_ALERTING_FORCE_OFF",
        raw,
        sorted(forced),
    ]
    if unknown:
        message += "; unknown id(s) %s force every kind off"
        args.append(unknown)
    logging.getLogger(__name__).warning(message, *args)
    return result


SITE_DETECTOR_ALERTING_ENABLED = site_detector_alerting_after_force_off(
    SITE_DETECTOR_ALERTING_ENABLED, os.environ.get(SITE_DETECTOR_ALERTING_FORCE_OFF_ENV)
)

# -----------------------------------------------------------------------------
# Shared persistent-residual rule and response test (ADR-029 §2.3-§2.4,
# ADR-030 §7). Read by src/models/site_detection/residual_rule.py and
# response.py. Plain constants, no environment override.
# -----------------------------------------------------------------------------

# Window lengths L a caller may choose from: 1 h, 3 h, 6 h (ADR-029 §2.3 item 3).
RESIDUAL_RULE_WINDOW_MINUTES: Tuple[int, ...] = (60, 180, 360)

# Share m of the finite window samples that must have |z| >= k (ADR-029 §2.3).
RESIDUAL_RULE_SHARE: float = 0.8

# Grid of k levels calibrate_k searches, smallest first: 2.0 to 8.0 by 0.5.
RESIDUAL_RULE_K_GRID: Tuple[float, ...] = tuple(2.0 + 0.5 * i for i in range(13))

# MAD -> standard deviation under a normal law (1 / Phi^-1(0.75)).
RESIDUAL_RULE_MAD_TO_SIGMA: float = 1.4826

# Floor of a per-hour scale, as a fraction of the scale of all clean residuals
# pooled, so that a quiet hour bucket never divides by (near) zero.
RESIDUAL_RULE_SCALE_FLOOR_FRACTION: float = 0.1

# A trailing window can alert only when it holds at least this fraction of the
# samples expected at the series' median sample interval: one large residual
# in a sparse window is not an alert.
RESIDUAL_RULE_MIN_WINDOW_FILL: float = 0.5

# Fewest paired finite samples for which the response test reads a gain.
RESPONSE_MIN_SAMPLES: int = 6

# The residual spread in a window counts as unchanged while its robust scale is
# at most this multiple of the clean noise floor (offset verdict, ADR-029 §2.4).
RESPONSE_SPREAD_RATIO_MAX: float = 2.0

# Jitter-tolerant stuck detector (ADR-030 §6, src/models/site_detection/
# stuck_tolerant.py). These are SEARCH GRIDS for per-channel calibration on
# clean weeks, NOT thresholds: calibrate() picks one pair per channel, the
# shortest min_hours first and then the largest tolerance, that meets the
# alert budget above. Tolerance = factor x the channel's clean noise floor
# (robust std of first differences, at least the smallest non-zero step);
# factor 0.0 means half the smallest non-zero step (an exact freeze on
# quantised data). No unit, quantity or vendor is implied. The largest
# min_hours is also the detector's lookback_hours.
STUCK_TOLERANT_MIN_HOURS_GRID: Tuple[float, ...] = (2.0, 4.0, 6.0, 12.0)
STUCK_TOLERANT_TOLERANCE_FACTORS: Tuple[float, ...] = (0.0, 1.0, 2.0, 4.0, 8.0)

# stuck_tolerant and a rest at saturation (ADR-048 D5). These are PHYSICAL
# CONSTANTS AND DEFINITIONS, not values tuned on data; none has an environment
# override. A flat window resting at one of these levels is left alone only
# when the light channel or the operator's humidity band explains the rest.
# Saturation state of air, keyed by inventory quantity: (level, side, required
# unit or None for any unit). Relative humidity is 100 at saturation (only in
# '%'); the humidity deficit is 0 at saturation. A physical fact.
SITE_SATURATION_REST_LEVELS: Dict[str, Tuple[float, str, Optional[str]]] = {
    "relative_humidity": (100.0, "upper", "%"),
    "humidity_deficit": (0.0, "lower", None),
}
# Inventory quantities that measure light (a definition: the ADR-038 vocabulary).
SITE_CONTEXT_LIGHT_QUANTITIES: Tuple[str, ...] = ("global_radiation", "par")
# Definition of "dark": at or below this quantile of the light channel's own
# clean samples plus its noise floor; no radiation value is typed (ADR-048 D5).
SITE_CONTEXT_DARK_QUANTILE: float = 0.10
# Definition of "most of the rest is dark": at least this share of the rest's
# finite light samples is dark (a majority rule, ADR-048 D5).
SITE_SATURATION_DARK_SHARE: float = 0.5
# Definition of "light is known over the rest": finite light for at least this
# share of the rest's samples (half, ADR-048 D5).
SITE_SATURATION_MIN_LIGHT_COVERAGE: float = 0.5
# The stored setpoint key of the humidity band (the operational config schema),
# and the band's upper bound at which the operator runs the house up to
# saturation on purpose (relative humidity 100 %, a physical fact).
SITE_SATURATION_SETPOINT_KEY: str = "humidity"
SITE_SATURATION_SETPOINT_LEVEL: float = 100.0
# Inventory quantities of SITE_SATURATION_REST_LEVELS whose physical limit is a
# rest level by itself: a flat window at the limit is left alone by day and by
# night, with no light channel and no stored band (ADR-061 D1). A definition,
# not a value tuned on data. An empty tuple gives ADR-048 D5 exactly.
SITE_LIMIT_REST_WITHOUT_EXPLANATION: Tuple[str, ...] = ("relative_humidity", "humidity_deficit")
# Minimum duration of a stuck_tolerant episode per channel class, keyed by
# inventory quantity; the one row is humidity deficit. Relative humidity has no
# row since the amendment of 2026-12-14 (ADR-061 section 11): its true episodes
# on the tenant file last under 4 h and no minimum keeps them. A flagged run is
# reported only once it has lasted this long from its onset (ADR-061 D2). THIS
# IS A TUNED VALUE, chosen on 2026-12-14 from the episode durations of one
# tenant file, unlike the definitions around it. Every value must be at most the
# largest value of STUCK_TOLERANT_MIN_HOURS_GRID (the detector's lookback). An
# empty dict gives today's behaviour.
SITE_STUCK_MIN_DURATION_HOURS: Dict[str, float] = {"humidity_deficit": 4.0}
# Inventory quantities whose stuck_tolerant binding gets rest levels per season,
# learned from the clean weeks of each season of the stored season map and added
# after the pooled calibration (ADR-090 D1, D2). A definition chosen by Eugene at
# gate HI-G1, not a value tuned on data. An empty tuple gives the detector of
# before ADR-090 exactly.
SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES: Tuple[str, ...] = ("relative_humidity",)
# Most clean weeks per season the runner selects as rest weeks for the rest
# levels per season (ADR-090 D4; read by the runner). A bound on the cost, not a
# tuned value: on a file of one year it selects every clean week of a season.
SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON: int = 52
# stuck_tolerant heating rest (ADR-055 section 4): a heating pipe resting while
# heating is not demanded is not a fault. Inventory (role, quantity) pairs of the
# heating pipes the rule applies to (a definition: the vocabulary of
# src/vendors/channel_roles.py), not a value tuned on data.
SITE_HEATING_REST_CHANNELS: Tuple[Tuple[str, str], ...] = (("heating_circuit", "pipe_temperature"),)
# The indoor air temperature channel heating demand is judged on (a definition: a
# role/quantity pair of src/vendors/channel_roles.py), not a value tuned on data.
SITE_HEATING_DEMAND_AIR: Tuple[str, str] = ("indoor_sensor", "air_temperature")
# The heating setpoint channel: not demanded when air is above it (a definition:
# a role/quantity pair of src/vendors/channel_roles.py), not a value tuned on data.
SITE_HEATING_DEMAND_SETPOINT: Tuple[str, str] = ("setpoint", "heating_temperature_setpoint")
# The outdoor air temperature channel, used when no setpoint is known: not
# demanded when outside is warmer than inside (a definition: a role/quantity
# pair of src/vendors/channel_roles.py), not a value tuned on data.
SITE_HEATING_DEMAND_OUTDOOR: Tuple[str, str] = ("exogenous_weather", "air_temperature")
# Definition of "demand is known over the window": demand data for at least this
# share of the window's samples (0.5 meaning "most"), not a value tuned on data.
SITE_HEATING_REST_MIN_COVERAGE: float = 0.5
# Definition of "heating is not demanded over the window": at least this share of
# the window's samples with demand data are not demanded (0.5 meaning "most"),
# not a value tuned on data.
SITE_HEATING_REST_SHARE: float = 0.5

# -----------------------------------------------------------------------------
# Relation graph validation (ADR-064 section 5). Read by
# src/models/site_detection/relation_validation.py. These are the PRE-REGISTERED
# values of ADR-064 section 5, fixed in the ADR before any measurement on real
# data. They are NOT tuned values and have NO environment override; changing one
# after a run is a new, in-sample decision (ADR-064 section 12).
# -----------------------------------------------------------------------------
# Trailing days of the time-of-day profile; the current day is excluded.
RELATION_GRAPH_PROFILE_DAYS: int = 7
# Fewest of those days with a finite value in the bin for an anomaly to exist.
RELATION_GRAPH_PROFILE_MIN_DAYS: int = 3
# Lags tried, in minutes, each rounded to the frame's sample interval.
RELATION_GRAPH_LAG_GRID_MINUTES: Tuple[int, ...] = (0, 5, 10, 15, 30, 45, 60, 90, 120, 180)
# A week counts only with at least this many hours of samples that meet the condition.
RELATION_GRAPH_MIN_WEEK_HOURS: float = 24.0
# Whole-day shifts of the driver for the null, each applied with + and - (14 values).
RELATION_GRAPH_NULL_SHIFT_DAYS: Tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)
# Smallest |r(lag*)| of a confirmed link.
RELATION_GRAPH_MIN_ABS_CORRELATION: float = 0.3
# Smallest share of counting weeks whose correlation has the sign of r(lag*).
RELATION_GRAPH_SIGN_CONSISTENCY: float = 0.8

# Broken relation (ADR-064 section 6). Read by
# src/models/site_detection/relation_breaks.py. PRE-REGISTERED values of
# ADR-064 section 6, fixed in the ADR before any measurement on real data; NOT
# tuned and with NO environment override.
# Window that ends at each sample: the true humidity episodes last 2.0-3.9 h (ADR-061 section 1).
RELATION_GRAPH_WINDOW_MINUTES: int = 120
# Smallest share of the window's expected samples that must be valid pairs.
RELATION_GRAPH_MIN_WINDOW_FILL: float = 0.5
# Testable only when |b| x (p90 - p10 of the driver anomaly in the window) >= this many s.
RELATION_GRAPH_EXCITATION_MIN: float = 2.0
# Levels k tried for the one k of the graph, ascending: 2.0 to 12.0 in steps of 0.5.
RELATION_GRAPH_K_GRID: Tuple[float, ...] = tuple(2.0 + 0.5 * i for i in range(21))
# A gain scale (median and spread of g) exists only with at least this many
# hours of testable leave-one-week-out windows, counted as window ends at the
# frame's cadence (288 at 5 minutes); with fewer, the link is unpowered at every
# k (ADR-064 sections 6.4 and 17.2). The value is the length of a counting week
# of ADR-064 section 5.3 (RELATION_GRAPH_MIN_WEEK_HOURS) on purpose, kept as its
# own constant so that the two meanings cannot change together. PRE-REGISTERED,
# NOT tuned, NO environment override.
RELATION_GRAPH_MIN_SCALE_HOURS: float = 24.0
