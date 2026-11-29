"""Shadow cold-start retrain (B5 rollout): the two safety properties.

1. A shadow write refuses to overwrite or touch the active model's artifact.
2. A saved shadow checkpoint carries its training normalisation ranges.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config import SHADOW_METADATA_KEY
from src.db.models import Base
from src.models.artifact_store import ArtifactKeyExistsError, put_checkpoint, put_new_checkpoint
from src.models.bootstrap import Pass2BootstrapDetector
from src.models.inference import AnomalyDetector
from src.models.lstm_vae import LSTMVAE
from src.models.model_registry import ModelRegistry
from src.models.shadow_retrain import (
    ShadowWriteRefused,
    assert_shadow_write_safe,
    save_shadow_checkpoint,
    shadow_artifact_key,
    snapshot_protected_state,
    store_shadow_artifact,
)


async def _session_factory() -> async_sessionmaker:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


def test_shadow_write_refuses_to_overwrite_or_touch_the_active_model(tmp_path: Path) -> None:
    active_file = tmp_path / "active.pt"
    LSTMVAE().save_checkpoint(str(active_file), epoch=0, loss=0.1, accuracy=0.0)
    other_file = tmp_path / "other.pt"
    LSTMVAE().save_checkpoint(str(other_file), epoch=1, loss=0.2, accuracy=0.0)

    async def scenario() -> None:
        factory = await _session_factory()
        async with factory() as db:
            # Production shape (BACKLOG-9): two versions, one shared key.
            path = await put_checkpoint(db, "cold_start/t1", str(active_file))
            await ModelRegistry(db).register_model("t1", "cold_start", path)
            await ModelRegistry(db).register_model("t1", "cold_start", path)
            before = await snapshot_protected_state(db, "t1")

            for bad_key in ("cold_start/t1", "retrained/t1", "shadow-not-prefixed/t1"):
                with pytest.raises(ShadowWriteRefused):
                    await assert_shadow_write_safe(db, bad_key)
            with pytest.raises(ArtifactKeyExistsError):
                await put_new_checkpoint(db, "cold_start/t1", str(other_file))

            key = shadow_artifact_key("t1", "gh", "20261129T000000Z")
            await store_shadow_artifact(db, key, str(other_file))
            with pytest.raises(ShadowWriteRefused):  # same key, other bytes
                await store_shadow_artifact(db, key, str(active_file))

            after = await snapshot_protected_state(db, "t1")
            assert after.digest() == before.digest()
            assert after.active_model_id == before.active_model_id
            assert after.artifacts["cold_start/t1"] == before.artifacts["cold_start/t1"]
            assert all(v[3] != f"db://model_artifacts/{key}" for v in after.versions)

    asyncio.run(scenario())


def test_saved_shadow_checkpoint_carries_normalisation_ranges(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    n = 240
    index = pd.date_range("2026-01-01", periods=n, freq="5min", tz="UTC")
    clean = pd.DataFrame(
        {
            "temperature": 5.0 + 25.0 * rng.random(n),
            "humidity": 50.0 + 40.0 * rng.random(n),
            "co2": 400.0 + rng.normal(0.0, 5.0, n),
            "light": 900.0 * rng.random(n),
        },
        index=index,
    )
    clean_path = tmp_path / "clean.csv"
    clean.to_csv(clean_path)
    detector = Pass2BootstrapDetector()
    detector.train(str(clean_path))
    assert detector.trained_model is not None

    path = tmp_path / "shadow.pt"
    stored = save_shadow_checkpoint(detector, str(path), {"status": "shadow", "tenant_id": "t1"})

    assert stored == detector.sensor_ranges
    assert stored[0] != (20.0, 30.0)  # adaptive, not the static SENSOR_RANGES
    loaded = AnomalyDetector(checkpoint_path=str(path))
    assert loaded.normalisation_ranges == stored
    raw = torch.load(str(path), map_location="cpu", weights_only=False)
    assert raw[SHADOW_METADATA_KEY]["status"] == "shadow"


def _gate_report(rules_shadow: int, live_shadow: int, with_rules: bool = True) -> dict:
    """Minimal comparison report: one week, gates (a) and (c) passing."""
    def block(rules: int, live: int) -> dict:
        faults = {}
        for kind in ("clean", "spike", "noise", "level_shift"):
            entry = {"n": 40, "live_flagged": live, "upload_flagged": 0}
            if with_rules:
                entry["rules_flagged"] = 0 if kind == "clean" else rules
            faults[kind] = entry
        return {"w1": {"upload": {"lstm_rows_above_threshold": 2},
                       "live": {"false_flags": 900}, "faults": faults}}

    return {
        "weeks": ["w1"],
        "results": {"active": {"legacy": block(30, 20)}, "shadow": {"legacy": block(rules_shadow, live_shadow)}},
        "accuracy": {"active__api_legacy": {"composite": 0.997}, "shadow__api_legacy": {"composite": 0.997}},
    }


def test_gate_b_gates_on_rule_recall_and_reports_lstm_flags_as_info() -> None:
    from src.models.shadow_gates import evaluate_gates, format_gate_table, gates_pass

    # LSTM flags on faults drop (20 -> 19 of 40): informational, still passes.
    rows = evaluate_gates(_gate_report(rules_shadow=30, live_shadow=19))
    assert gates_pass(rows)
    info = [r for r in rows if not r.gating]
    assert info and all(r.gate == "b" and r.item.startswith("info: ") for r in info)
    assert any(not r.passed for r in info)  # the drop is visible, not hidden
    assert "INFO (not gating)" in format_gate_table(rows)
    gating_b = [r for r in rows if r.gate == "b" and r.gating]
    assert [r.item for r in gating_b] == [f"{k} rules alert recall" for k in ("spike", "noise", "level_shift")]

    # One fewer rule alert on the injected faults refuses activation.
    assert not gates_pass(evaluate_gates(_gate_report(rules_shadow=29, live_shadow=40)))
    # A report from before the rule-path scoring has no rules_flagged: refused.
    assert not gates_pass(evaluate_gates(_gate_report(30, 20, with_rules=False)))
