"""Band promotion needs a changed setpoint band for the breached channel.

Saving ``crop`` (or any non-setpoint key) leaves the default bands in force
and must not turn a band breach into an anomaly. A saved humidity setpoint
promotes humidity breaches only.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.comprehensive_pipeline import (
    ComprehensiveInferencePipeline,
    promotable_band_findings,
    saved_band_channels,
)
from src.config import SEQ_LEN
from src.db.models import Base
from src.models.data_utils import SENSOR_RANGES, normalize_data
from src.models.inference import AnomalyDetector
from src.models.operational_config_store import (
    default_operational_config,
    get_operational_config_store,
)
from tests.api.test_band_breach_default_profile import (
    _CHECKPOINT,
    _NOON,
    _breach_window,
)

_TENANT = "band-promotion-saved-setpoints"
_GREENHOUSE = "default"
_HUMIDITY_SETPOINT = {"humidity": {"day": [60.0, 75.0], "night": None}}


def _humidity_breach_window() -> np.ndarray:
    """Noon window with humidity held above the 80 %RH default day maximum."""
    step = np.arange(SEQ_LEN, dtype=float)
    wave = np.sin(2.0 * np.pi * step / SEQ_LEN)
    temperature = 22.0 + 0.2 * wave
    humidity = 88.0 - 0.5 * wave
    co2 = 420.0 + 3.0 * wave
    light = 480.0 + 12.0 * np.sin(2.0 * np.pi * step / 8.0)
    return np.column_stack([temperature, humidity, co2, light])


async def _score(window: np.ndarray, overrides: dict[str, Any] | None) -> dict:
    store = get_operational_config_store()
    store.reset(_TENANT, _GREENHOUSE)
    if overrides is not None:
        store.set_overrides(_TENANT, _GREENHOUSE, overrides)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        pipeline = ComprehensiveInferencePipeline(
            detector=AnomalyDetector(checkpoint_path=str(_CHECKPOINT))
        )
        normalized = normalize_data(window, SENSOR_RANGES)
        async with factory() as session:
            result = await pipeline.run(
                customer_id=_TENANT,
                sequence=normalized.tolist(),
                db=session,
                greenhouse_id=_GREENHOUSE,
                sequence_timestamp=_NOON.isoformat(),
            )
        return {
            "is_anomaly": bool(result["is_anomaly"]),
            "fault_type": result.get("fault_type"),
            "scada_types": [
                a.get("anomaly_type") for a in result.get("scada_anomalies") or []
            ],
        }
    finally:
        store.reset(_TENANT, _GREENHOUSE)
        await engine.dispose()


def test_saved_crop_only_does_not_promote_band_breach() -> None:
    """``{"crop": "tomato"}`` keeps default bands: breach is visible, not an anomaly.

    A saved humidity setpoint does not promote a temperature breach either.
    """
    assert saved_band_channels({"crop": "tomato"}) == frozenset()
    crop_only = asyncio.run(_score(_breach_window(), {"crop": "tomato"}))
    assert "TEMP_BAND_HIGH" in crop_only["scada_types"], crop_only
    assert crop_only["is_anomaly"] is False, crop_only

    other_channel = asyncio.run(
        _score(_breach_window(), {"setpoints": _HUMIDITY_SETPOINT})
    )
    assert other_channel["is_anomaly"] is False, other_channel
    assert promotable_band_findings(
        [{"anomaly_type": "TEMP_BAND_HIGH"}], saved_band_channels({"setpoints": _HUMIDITY_SETPOINT})
    ) == []


def test_saved_humidity_setpoint_promotes_humidity_breach() -> None:
    """A saved humidity band promotes a humidity breach to an anomaly."""
    report = asyncio.run(
        _score(_humidity_breach_window(), {"setpoints": _HUMIDITY_SETPOINT})
    )
    assert "HUMIDITY_BAND_HIGH" in report["scada_types"], report
    assert report["is_anomaly"] is True, report
    assert report["fault_type"] is not None, report


def test_no_saved_config_does_not_promote_band_breach() -> None:
    """No stored config: the same humidity breach stays off ``is_anomaly``."""
    report = asyncio.run(_score(_humidity_breach_window(), None))
    assert "HUMIDITY_BAND_HIGH" in report["scada_types"], report
    assert report["is_anomaly"] is False, report


def test_full_default_setpoints_with_other_edit_do_not_promote() -> None:
    """The UI sends the whole document: default setpoints plus a changed season_map.

    Saved bands equal to the crop default promote nothing. Changing the
    humidity day band is what makes humidity promotable.
    """
    full = default_operational_config("tomato")
    full["season_map"] = {**full["season_map"], "4": "summer"}
    assert saved_band_channels(full) == frozenset()
    report = asyncio.run(_score(_humidity_breach_window(), full))
    assert "HUMIDITY_BAND_HIGH" in report["scada_types"], report
    assert report["is_anomaly"] is False, report

    full["setpoints"]["humidity"]["day"] = [60.0, 75.0]
    assert saved_band_channels(full) == frozenset({"humidity"})
    report = asyncio.run(_score(_humidity_breach_window(), full))
    assert report["is_anomaly"] is True, report
