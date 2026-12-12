"""Uploads with LSTM_VAE_ENABLED=false (ADR-055 §3, D-B2, D-B3; task LV-2).

With the switch off an upload looks up no model, trains none and runs no
LSTM forward pass, yet keeps the window timestamps, so drift watch, the
inventory refresh and the site detectors still run, and its rule alerts and
episodes equal an enabled upload's over a constant-score LSTM stand-in.

The switch is flipped with ``monkeypatch.setattr(src.config,
"LSTM_VAE_ENABLED", ...)``: every consumer reads it at call time through
``src.api.services.lstm_switch.lstm_enabled``.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import src.config
from src.api.main import app
from src.api.services import site_detection_runner as runner_mod
from src.api.services import site_inventory as inventory_mod
from src.api.services import cold_run_upload as cold_run_mod
from src.api.services.cold_run_upload import (
    _calibrate_ranges_from_head,
    _read_chunks,
    _strip_raw_records,
    run_cold_run_upload,
)
from src.api.services.cold_start_training import ColdStartTrainResult
from src.api.services.lstm_switch import LSTM_DISABLED_REASON
from src.api.services.upload_checkpoint import resolve_upload_checkpoint
from src.api.services.upload_portions import finalize_scores, score_portion
from src.config import LATENT_DIM
from src.db.session import get_db
from src.models.model_registry import ModelRegistry
from src.models.scoring.stream_stages import UploadStreamState
from src.mq.schemas import UploadPortionMessage
from src.vendors.csv_adapter import CSVAdapter, parse_raw_rows
from src.workers import upload_consumer as consumer_mod
from src.workers.upload_consumer import handle_upload_portion

# Fixture A: 3457 rows at 5 min with stuck humidity runs (rule alerts and
# episodes guaranteed; tests/fixtures/NATIVE_FIXTURES.md).
FIXTURE_A = Path(__file__).resolve().parents[1] / "fixtures" / "native_dec_stuck_fault.csv"
SEQ_LEN = 20
CHUNK_SIZE = 500
TENANT = "tenant_lstm_switch"
GH_ID = "gh_lstm_switch"


# ------------------------------- helpers ---------------------------------- #


def _set_switch(monkeypatch, enabled: bool) -> None:
    monkeypatch.setattr(src.config, "LSTM_VAE_ENABLED", enabled)


def _stand_in_detector() -> MagicMock:
    """Constant sub-threshold LSTM score (as tests/api/test_fixture_a_stuck_contract.py)."""
    detector = MagicMock()
    detector.predict_batch_enriched.side_effect = lambda seqs: (
        np.full(len(seqs), 0.05, dtype=np.float32),
        np.zeros((len(seqs), LATENT_DIM), dtype=np.float32),
        np.zeros(len(seqs), dtype=np.float32),
    )
    return detector


def _adapter(path: Path = FIXTURE_A) -> CSVAdapter:
    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    return adapter


def _score_chunks(detector, *, max_chunks: int | None = None):
    """score_portion over fixture A chunk by chunk, as run_cold_run_upload does."""
    adapter = _adapter()
    csv_props = adapter._csv_props
    adaptive_ranges, imputed = _calibrate_ranges_from_head(
        str(FIXTURE_A), CHUNK_SIZE, csv_props, adapter
    )
    state = UploadStreamState.initial(SEQ_LEN, imputed)
    overlap = pd.DataFrame()
    portions = []
    for i, raw_chunk in enumerate(_read_chunks(str(FIXTURE_A), CHUNK_SIZE, csv_props)):
        if max_chunks is not None and i >= max_chunks:
            break
        normalized = adapter.normalize(raw_chunk)
        adapter.validate(normalized, allow_oob=True)
        raw_df, _ = parse_raw_rows(raw_chunk)
        raw_rows = _strip_raw_records(raw_df) if not raw_df.empty else []
        portion, overlap, state = score_portion(
            normalized_df=normalized,
            prev_overlap_df=overlap,
            raw_rows=raw_rows,
            state=state,
            adaptive_ranges=adaptive_ranges,
            detector=detector,
            seq_len=SEQ_LEN,
            include_embeddings=True,
        )
        portions.append(portion)
    return portions, state, imputed


def _dump(hits) -> list[dict[str, Any]]:
    return [h.model_dump() for h in hits]


def _alert_keys(response) -> list[tuple]:
    return sorted(
        (h.detector, h.column, h.timestamp, h.severity) for h in response.high_anomalies
    )


def _episode_keys(response) -> list[tuple]:
    return sorted((e.channel, e.detector, e.start_ts, e.end_ts) for e in response.episodes)


async def _upload(db, detector, *, persist: bool):
    response, _ = await run_cold_run_upload(
        tmp_path=str(FIXTURE_A),
        adapter=_adapter(),
        detector=detector,
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        chunk_size=CHUNK_SIZE,
        persist_db=db if persist else None,
    )
    return response


# ------------------------------ the gate ---------------------------------- #


async def test_disabled_gate_neither_reads_the_registry_nor_trains(monkeypatch, db_session):
    _set_switch(monkeypatch, False)
    lookup = AsyncMock(return_value=None)
    train = AsyncMock()
    with patch.object(ModelRegistry, "get_active_model", new=lookup), patch(
        "src.api.services.upload_checkpoint.train_cold_start_from_csv", new=train
    ):
        for train_model in (False, True):
            result = await resolve_upload_checkpoint(
                db_session, TENANT, str(FIXTURE_A), train_model
            )
            assert result == (None, False, None, "lstm_disabled")
    lookup.assert_not_called()
    train.assert_not_called()


async def test_enabled_gate_still_trains_without_a_model(monkeypatch, db_session):
    _set_switch(monkeypatch, True)
    trained = ColdStartTrainResult(
        model_id="m1", checkpoint_path="db://ckpt/m1", pass1_clean_rows=1, pass1_anomaly_rows=0
    )
    train = AsyncMock(return_value=trained)
    with patch.object(
        ModelRegistry, "get_active_model", new=AsyncMock(return_value=None)
    ), patch("src.api.services.upload_checkpoint.train_cold_start_from_csv", new=train):
        result = await resolve_upload_checkpoint(db_session, TENANT, str(FIXTURE_A), False)
    train.assert_called_once()
    assert result == ("db://ckpt/m1", True, "m1", None)


# ---------------------------- score / finalize ---------------------------- #


def test_disabled_score_portion_keeps_window_timestamps(monkeypatch):
    _set_switch(monkeypatch, False)
    (enabled,), _, _ = _score_chunks(_stand_in_detector(), max_chunks=1)
    (disabled,), _, _ = _score_chunks(None, max_chunks=1)

    assert enabled.rows_processed >= 3 * SEQ_LEN
    assert len(enabled.scores) > 0
    assert disabled.sequence_timestamps, "no window timestamps with detector=None"
    assert disabled.sequence_timestamps == enabled.sequence_timestamps
    assert len(disabled.sequence_timestamps) == len(enabled.scores)
    for field in ("oob_hits", "stuck_hits", "stat_hits", "mad_hits", "noise_hits"):
        assert _dump(getattr(disabled, field)) == _dump(getattr(enabled, field)), field
    assert disabled.scores == []
    assert disabled.embeddings == []
    assert disabled.uncertainties == []


def test_disabled_finalize_reports_lstm_disabled(monkeypatch):
    _set_switch(monkeypatch, True)
    on_portions, on_state, imputed = _score_chunks(_stand_in_detector())
    on_response, _, _ = finalize_scores(
        on_portions, tenant_id=TENANT, greenhouse_id=GH_ID,
        imputed_channels=imputed, state=on_state,
    )

    _set_switch(monkeypatch, False)
    off_portions, off_state, imputed_off = _score_chunks(None)
    calibrate = MagicMock(side_effect=AssertionError("calibrate_threshold called"))
    with patch("src.api.services.upload_portions.calibrate_threshold", new=calibrate):
        off_response, _, _ = finalize_scores(
            off_portions, tenant_id=TENANT, greenhouse_id=GH_ID,
            imputed_channels=imputed_off, state=off_state,
        )
    calibrate.assert_not_called()

    assert off_response.threshold_used == 0.0
    assert off_response.threshold_method == "lstm_disabled"
    assert off_response.anomaly_scores == []
    assert on_response.high_anomalies, "fixture A must raise rule alerts"
    assert _dump(off_response.high_anomalies) == _dump(on_response.high_anomalies)
    assert _dump(off_response.episodes) == _dump(on_response.episodes)


# ------------------------------ full upload ------------------------------- #


async def test_disabled_upload_runs_drift_inventory_and_site_detectors(monkeypatch, db_session):
    _set_switch(monkeypatch, False)
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "true")
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "true")
    drift_calls: list[tuple] = []
    refresh_calls: list[dict] = []
    site_calls: list[dict] = []

    async def drift_spy(*args, **kwargs):
        drift_calls.append(args)

    async def refresh_spy(db, **kwargs):
        refresh_calls.append(kwargs)

    async def site_spy(db, **kwargs):
        site_calls.append(kwargs)
        return 0

    monkeypatch.setattr(cold_run_mod, "run_drift_watch_shadow", drift_spy)
    monkeypatch.setattr(inventory_mod, "refresh_site_inventory", refresh_spy)
    monkeypatch.setattr(runner_mod, "run_site_detectors", site_spy)

    response = await _upload(db_session, None, persist=True)

    # The input reaches the `if _dw_ts` gate only through these timestamps.
    assert response.sequence_timestamps, "no window timestamps: the gate is not reached"
    assert response.data_persisted is True
    assert len(drift_calls) == 1
    assert len(refresh_calls) == 1
    assert len(site_calls) == 1


async def test_disabled_upload_rule_alerts_equal_enabled_upload(monkeypatch):
    _set_switch(monkeypatch, True)
    enabled = await _upload(None, _stand_in_detector(), persist=False)
    _set_switch(monkeypatch, False)
    disabled = await _upload(None, None, persist=False)

    assert enabled.high_anomalies and enabled.episodes
    assert _alert_keys(disabled) == _alert_keys(enabled)
    assert _episode_keys(disabled) == _episode_keys(enabled)
    assert disabled.threshold_method == "lstm_disabled"


# ------------------------------- sync route ------------------------------- #


def test_disabled_sync_route_needs_no_model(monkeypatch, db_session):
    _set_switch(monkeypatch, False)

    async def override_get_db():
        yield db_session

    detector_spy = MagicMock(side_effect=AssertionError("get_cached_detector called"))
    app.dependency_overrides[get_db] = override_get_db
    try:
        with patch(
            "src.live.runtime.LiveRuntime", side_effect=RuntimeError("disabled in test")
        ), patch("src.api.routes.inference.get_cached_detector", new=detector_spy):
            with TestClient(app) as client:
                response = client.post(
                    "/api/inference/upload",
                    files={"file": ("a.csv", FIXTURE_A.read_bytes(), "text/csv")},
                    data={"tenant_id": TENANT, "greenhouse_id": GH_ID},
                )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["model_trained"] is False
    assert body["training_skipped_reason"] == LSTM_DISABLED_REASON
    assert body["threshold_method"] == "lstm_disabled"
    detector_spy.assert_not_called()


# ------------------------------ async portion ----------------------------- #


async def _produce_portions(db) -> list[UploadPortionMessage]:
    from src.api.services.upload_producer import produce_upload_portions

    published: list[tuple[str, Any]] = []

    async def capture(routing_key, payload, **kwargs):
        published.append((routing_key, payload))

    with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as tmp:
        tmp.write(FIXTURE_A.read_bytes())
        tmp_name = tmp.name
    try:
        with patch("src.api.services.upload_producer.publish_json", side_effect=capture):
            await produce_upload_portions(
                tmp_path=tmp_name,
                adapter=_adapter(Path(tmp_name)),
                db=db,
                tenant_id=TENANT,
                greenhouse_id=GH_ID,
                checkpoint_path=None,
                persist_data=False,
                filename="a.csv",
                portion_rows=CHUNK_SIZE,
            )
    finally:
        os.unlink(tmp_name)
    return [m for key, m in published if key == "upload.portions"]


async def test_disabled_async_portion_loads_no_checkpoint(monkeypatch, db_session):
    _set_switch(monkeypatch, False)
    messages = await _produce_portions(db_session)
    assert messages
    msg = messages[0]
    assert msg.checkpoint_path is None

    recorded: list[dict[str, Any]] = []
    real_record = consumer_mod.record_portion_result

    async def record_spy(db, **kwargs):
        recorded.append(kwargs["result"])
        return await real_record(db, **kwargs)

    resolve_spy = AsyncMock(side_effect=AssertionError("resolve_checkpoint called"))
    detector_spy = MagicMock(side_effect=AssertionError("get_cached_detector called"))
    monkeypatch.setattr(consumer_mod, "record_portion_result", record_spy)
    with patch("src.models.artifact_store.resolve_checkpoint", new=resolve_spy), patch(
        "src.api.routes.inference.get_cached_detector", new=detector_spy
    ), patch("src.workers.upload_consumer.publish_json", new=AsyncMock()):
        await handle_upload_portion(msg, db_session)

    resolve_spy.assert_not_called()
    detector_spy.assert_not_called()
    assert len(recorded) == 1
    assert recorded[0]["scores"] == []
    assert recorded[0]["sequence_timestamps"], "portion recorded no window timestamps"


@pytest.fixture(autouse=True)
def _site_env(monkeypatch):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
