"""ADR-014 B5: the checkpoint records its training ranges; scoring paths use them.

Four tests by design (user directive: minimal and efficient):

1. ranges are saved when a cold-start model is trained and saved;
2. with ``legacy_ignore_checkpoint_ranges`` False, each path's model input is
   normalised with the loaded checkpoint's ranges (live, upload, API, and the
   pipeline forward pass that serves live enrichment and ``/comprehensive``);
3. a checkpoint saved before B5 keeps each path's legacy normalisation and
   logs one warning per load;
4. the shipped flags (decision 2026-11-29: stream and api False, batch
   True): stream, API and the pipeline normalise with a ranged checkpoint's
   ranges; batch stays byte-identical to the legacy input.
"""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path
from typing import List, Tuple

import numpy as np
import pandas as pd
import pytest
import torch

from src.api.services.comprehensive_pipeline import PIPELINE_PROFILE, ComprehensiveInferencePipeline
from src.config import CHECKPOINT_NORMALISATION_RANGES_KEY, SEQ_LEN
from src.models.bootstrap import Pass2BootstrapDetector
from src.models.data_utils import SENSOR_RANGES, normalize_data
from src.models.inference import AnomalyDetector
from src.models.lstm_vae import LSTMVAE
from src.models.scoring import API_PROFILE, BATCH_PROFILE, PROFILES, STREAM_PROFILE
from src.models.scoring.lstm import checkpoint_ranges_of, lstm_input_ranges, normalise_window

_FIXTURE_CKPT = Path(__file__).resolve().parents[1] / "fixtures" / "epoch_0072_trained_baseline.pt"
#: Winter-like training ranges, far outside SENSOR_RANGES (20-30 C, 50-80 %RH).
_RANGES: List[Tuple[float, float]] = [(5.0, 34.0), (48.0, 103.0), (300.0, 500.0), (-50.0, 990.0)]
_FILE_RANGES: List[Tuple[float, float]] = [(8.0, 20.0), (70.0, 101.0), (300.0, 500.0), (0.0, 400.0)]


def _physical_window() -> np.ndarray:
    """One live-like window: 12 C, 100 %RH, default CO2, low light."""
    rng = np.random.default_rng(0)
    base = np.array([12.0, 100.0, 400.0, 30.0], dtype=np.float32)
    return base + rng.normal(0.0, [0.2, 0.3, 1.0, 2.0], size=(SEQ_LEN, 4)).astype(np.float32)


@pytest.fixture(scope="module")
def ranged_checkpoint(tmp_path_factory: pytest.TempPathFactory) -> str:
    """A checkpoint saved with ``_RANGES`` (fresh weights; only input routing matters)."""
    path = tmp_path_factory.mktemp("b5") / "ranged.pt"
    torch.manual_seed(0)
    LSTMVAE().save_checkpoint(str(path), epoch=0, loss=0.1, accuracy=0.0, normalisation_ranges=_RANGES)
    return str(path)


def test_cold_start_train_saves_its_adaptive_ranges(tmp_path: Path) -> None:
    rows = 120
    index = pd.date_range("2026-01-08", periods=rows, freq="5min")
    t = np.arange(rows, dtype=np.float64)
    frame = pd.DataFrame(
        {
            "temperature": 12.0 + 3.0 * np.sin(t / 15.0),
            "humidity": 90.0 + 8.0 * np.cos(t / 20.0),
            "co2": 420.0 + 30.0 * np.sin(t / 10.0),
            "light": np.clip(200.0 * np.sin(t / 30.0), 0.0, None),
        },
        index=index,
    )
    clean = tmp_path / "clean.csv"
    frame.to_csv(clean)
    detector = Pass2BootstrapDetector()
    detector.train(str(clean))
    assert detector.trained_model is not None

    path = tmp_path / "cold_start.pt"
    detector.save_checkpoint(str(path))

    stored = torch.load(path, weights_only=False)[CHECKPOINT_NORMALISATION_RANGES_KEY]
    assert stored == [list(pair) for pair in detector.sensor_ranges]
    assert detector.sensor_ranges != list(SENSOR_RANGES)  # adaptive, not the fixed table
    assert AnomalyDetector(str(path)).normalisation_ranges == detector.sensor_ranges
    assert Pass2BootstrapDetector.from_checkpoint(str(path)).sensor_ranges == detector.sensor_ranges


def test_each_path_normalises_with_checkpoint_ranges_when_flag_off(ranged_checkpoint: str) -> None:
    detector = AnomalyDetector(ranged_checkpoint)
    loaded = checkpoint_ranges_of(detector)
    assert loaded == _RANGES
    window = _physical_window()
    expected = normalize_data(window, _RANGES)

    stream = dataclasses.replace(STREAM_PROFILE, legacy_ignore_checkpoint_ranges=False)
    batch = dataclasses.replace(BATCH_PROFILE, legacy_ignore_checkpoint_ranges=False)
    api = dataclasses.replace(API_PROFILE, legacy_ignore_checkpoint_ranges=False)
    # Live tick and upload / backfill (physical input): the ranges they pass to normalize_data.
    assert lstm_input_ranges(stream, loaded) == _RANGES
    assert lstm_input_ranges(batch, loaded, _FILE_RANGES) == _RANGES
    # /api/inference: the caller's SENSOR_RANGES-normalised window is re-scaled.
    caller = normalize_data(window, SENSOR_RANGES)
    np.testing.assert_allclose(normalise_window(caller, api, checkpoint_ranges=loaded), expected, atol=1e-4)

    # Pipeline forward pass (live enrichment, /comprehensive, /batch).
    seen: List[np.ndarray] = []
    original = detector.predict_batch_enriched

    def spy(sequences):  # type: ignore[no-untyped-def]
        seen.append(np.asarray(sequences[0]))
        return original(sequences)

    detector.predict_batch_enriched = spy  # type: ignore[method-assign]
    pipeline_profile = dataclasses.replace(PIPELINE_PROFILE, legacy_ignore_checkpoint_ranges=False)
    pipeline = ComprehensiveInferencePipeline(detector=detector, profile=pipeline_profile)
    pipeline._run_lstm_vae(caller)
    np.testing.assert_allclose(seen[0], expected, atol=1e-4)


def test_legacy_checkpoint_keeps_legacy_normalisation_and_warns_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="src.models.checkpoint_ranges"):
        detector = AnomalyDetector(str(_FIXTURE_CKPT))
    warnings = [r for r in caplog.records if r.name == "src.models.checkpoint_ranges"]
    assert len(warnings) == 1
    assert detector.normalisation_ranges is None

    loaded = checkpoint_ranges_of(detector)
    stream = dataclasses.replace(STREAM_PROFILE, legacy_ignore_checkpoint_ranges=False)
    batch = dataclasses.replace(BATCH_PROFILE, legacy_ignore_checkpoint_ranges=False)
    api = dataclasses.replace(API_PROFILE, legacy_ignore_checkpoint_ranges=False)
    assert lstm_input_ranges(stream, loaded) == list(SENSOR_RANGES)
    assert lstm_input_ranges(batch, loaded, _FILE_RANGES) == _FILE_RANGES
    caller = normalize_data(_physical_window(), SENSOR_RANGES)
    assert np.array_equal(normalise_window(caller, api, checkpoint_ranges=loaded), caller)


def test_shipped_flags_stream_api_use_checkpoint_ranges_batch_stays_legacy(
    ranged_checkpoint: str,
) -> None:
    loaded = checkpoint_ranges_of(AnomalyDetector(ranged_checkpoint))
    assert loaded == _RANGES
    shipped = {name: p.legacy_ignore_checkpoint_ranges for name, p in PROFILES.items()}
    assert shipped == {"batch": True, "stream": False, "api": False}
    assert PIPELINE_PROFILE.legacy_ignore_checkpoint_ranges is False
    window = _physical_window()
    caller = normalize_data(window, SENSOR_RANGES)
    for profile in (*PROFILES.values(), PIPELINE_PROFILE):
        physical_or_caller = caller if profile.legacy_normalisation.value == "caller_normalised" else window
        file_ranges = _FILE_RANGES if profile.legacy_normalisation.value == "file_adaptive" else None
        with_ckpt = normalise_window(physical_or_caller, profile, file_ranges, checkpoint_ranges=loaded)
        legacy = normalise_window(physical_or_caller, profile, file_ranges)
        assert with_ckpt.dtype == legacy.dtype, profile.name
        if profile.legacy_ignore_checkpoint_ranges:
            assert np.array_equal(with_ckpt, legacy), profile.name
        else:
            assert np.allclose(with_ckpt, normalize_data(window, _RANGES), atol=1e-5), profile.name
    assert lstm_input_ranges(STREAM_PROFILE, loaded) == _RANGES
    assert lstm_input_ranges(BATCH_PROFILE, loaded, _FILE_RANGES) == _FILE_RANGES
