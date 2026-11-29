"""ADR-014 B9 (OQ2, "score only everywhere"): the LSTM never alerts by itself.

/api/inference/comprehensive and /batch used to alert when the LSTM score
was above max(EWMA, POT) (fallback ANOMALY_THRESHOLD). Now only the rules
alert; the score, the threshold and the tracker values stay on the response
as information, and the EWMA/POT trackers keep learning from every score.
"""

from __future__ import annotations

import dataclasses
from typing import List
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest
import pytest_asyncio
import torch
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src import config
from src.api.routes.inference_integrated import _to_response
from src.api.services.comprehensive_pipeline import ComprehensiveInferencePipeline
from src.config import INPUT_DIM, LATENT_DIM, MODEL_CONFIG, RANDOM_SEED, SEQ_LEN
from src.db.models import Base
from src.models.inference import AnomalyDetector
from src.models.lstm_vae import LSTMVAE
from src.models.physics_validator import ValidationResult
from src.api.services import upload_portions
from src.api.services.upload_portions import PortionScores, UploadStreamState, finalize_scores
from src.models.scoring import API_PROFILE, BATCH_PROFILE, STREAM_PROFILE
from src.models.scoring.lstm import lstm_alert

_RAW_SCORE_ABOVE_FALLBACK = 2.0  # scaled 1.0 > ANOMALY_THRESHOLD (0.8)


def _quiet_sequence() -> List[List[float]]:
    """Mid-range normalised readings that trip no rule."""
    rng = np.random.default_rng(RANDOM_SEED)
    mids = np.full((SEQ_LEN, INPUT_DIM), 0.5, dtype=np.float32)
    return np.clip(mids + rng.normal(0.0, 0.002, mids.shape), 0.0, 1.0).tolist()


def _high_scores(seqs: list) -> tuple:
    n = len(seqs)
    return (
        np.full(n, _RAW_SCORE_ABOVE_FALLBACK, dtype=np.float32),
        np.zeros((n, LATENT_DIM), dtype=np.float32),
        np.full(n, 0.1, dtype=np.float32),
    )


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def test_lstm_alert_is_off_on_the_shipped_pipeline_profiles() -> None:
    """API and live never alert on the LSTM; the legacy flag restores it."""
    assert config.LEGACY_LSTM_ALERTS["api"] is False
    assert API_PROFILE.legacy_lstm_alerts is False
    assert STREAM_PROFILE.legacy_lstm_alerts is False
    assert lstm_alert(1.0, 0.8, API_PROFILE) is False
    legacy = dataclasses.replace(API_PROFILE, legacy_lstm_alerts=True)
    assert lstm_alert(1.0, 0.8, legacy) is True
    assert lstm_alert(0.8, 0.8, legacy) is False  # API compares with ">"


@pytest.mark.asyncio
async def test_lstm_above_threshold_alone_is_not_an_alert(
    tmp_path, db_session: AsyncSession
) -> None:
    """High LSTM score, no rule, no physics: no alert, no Incident, info kept."""
    path = str(tmp_path / "b9.pt")
    torch.save(
        {"model_config": MODEL_CONFIG, "model_state_dict": LSTMVAE(**MODEL_CONFIG).state_dict()},
        path,
    )
    pipeline = ComprehensiveInferencePipeline(detector=AnomalyDetector(checkpoint_path=path))
    neutral = ValidationResult(suppressed=False, confirmed=False, reason="")
    with patch(
        "src.models.inference.AnomalyDetector.predict_batch_enriched",
        side_effect=_high_scores,
    ), patch(
        "src.api.services.comprehensive_pipeline.PhysicsValidator.validate",
        return_value=neutral,
    ), patch(
        "src.api.services.comprehensive_pipeline.BandBreachDetector.detect",
        return_value=[],
    ), patch.object(
        pipeline, "_save_trackers", new_callable=AsyncMock
    ) as save_trackers:
        result = await pipeline.run(
            customer_id="b9-score-only",
            sequence=_quiet_sequence(),
            db=db_session,
            sequence_timestamp="2026-07-02T12:00:00+00:00",
        )

    assert result["anomaly_score"] == pytest.approx(1.0)
    assert result["lstm_above_threshold"] is True
    assert result["lstm_threshold"] == pytest.approx(config.ANOMALY_THRESHOLD)
    assert result["lstm_threshold_method"] in ("adaptive", "fallback")
    assert result["is_anomaly"] is False
    assert result["incident_id"] is None
    assert result["fault_type"] is None
    save_trackers.assert_awaited_once()  # trackers still learn from the score

    response = _to_response(result)
    assert response.is_anomaly is False
    assert response.lstm_above_threshold is True
    assert response.lstm_threshold == pytest.approx(result["lstm_threshold"])
    assert response.lstm_threshold_method == result["lstm_threshold_method"]


def _upload_with_one_lstm_outlier(
    monkeypatch: pytest.MonkeyPatch, legacy: bool
) -> object:
    """finalize_scores on quiet scores plus one far outlier, batch flag set."""
    monkeypatch.setattr(
        upload_portions,
        "BATCH_PROFILE",
        dataclasses.replace(BATCH_PROFILE, legacy_lstm_alerts=legacy),
    )
    rng = np.random.default_rng(RANDOM_SEED)
    scores = (0.02 + rng.normal(0.0, 0.002, 2000)).tolist()
    scores[1500] = 0.9
    start = np.datetime64("2026-07-01T00:00:00")
    stamps = [f"{start + np.timedelta64(5 * i, 'm')}+00:00" for i in range(len(scores))]
    response, _, _ = finalize_scores(
        [PortionScores(scores=scores, sequence_timestamps=stamps, rows_processed=2019)],
        tenant_id="b9-upload",
        greenhouse_id="default",
        imputed_channels=[],
        state=UploadStreamState.initial(SEQ_LEN, []),
    )
    return response


def test_upload_lstm_row_follows_the_batch_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """Upload builds LSTM high rows only while the batch profile keeps the legacy alert.

    The shipped batch value is False (B9, user decision 2026-11-29): no LSTM
    row, no LSTM episode; the scores and the file threshold stay as
    information. True (legacy) restores the LSTM row.
    """
    assert config.LEGACY_LSTM_ALERTS["batch"] is False
    assert BATCH_PROFILE.legacy_lstm_alerts is False
    legacy = _upload_with_one_lstm_outlier(monkeypatch, legacy=True)
    score_only = _upload_with_one_lstm_outlier(monkeypatch, legacy=False)

    lstm_rows = [h for h in legacy.high_anomalies if h.detector == "lstm"]
    assert [h.sequence_index for h in lstm_rows] == [1500]
    assert all(h.detector != "lstm" for h in score_only.high_anomalies)
    assert [e.detector for e in legacy.episodes] == ["lstm"]
    assert score_only.episodes == []
    assert score_only.anomalies_detected == legacy.anomalies_detected - 1
    assert score_only.threshold_used == legacy.threshold_used
    assert score_only.threshold_method == legacy.threshold_method
    assert score_only.anomaly_scores == legacy.anomaly_scores
