"""Anomaly annotation keys of RawReading.data are not channels.

``csv_persist.py`` writes ``anomaly_columns`` / ``anomaly_detectors`` into a
reading's data. The site inventory never declares them, and the channel
readers hide rows an earlier refresh stored under them (no destructive
migration: the rows stay in the table).
"""

from __future__ import annotations

import datetime as dt
import math

import pytest
from sqlalchemy import select

from src.api.services import site_inventory as svc
from src.api.services.llm import evidence as evidence_mod
from src.api.services.reading_annotations import ANNOTATION_KEYS
from src.db.models import RawReading, SiteChannel
from tests.api.test_site_channels_api import (  # noqa: F401  (fixtures)
    GH,
    KEY,
    TENANT,
    _channel,
    client,
    session,
)

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 11, 2, tzinfo=UTC)


def test_annotation_keys_are_the_two_csv_persist_keys() -> None:
    assert ANNOTATION_KEYS == frozenset({"anomaly_columns", "anomaly_detectors"})
    # The evidence pack uses the same shared constant, not a copy.
    assert evidence_mod.ANNOTATION_KEYS is ANNOTATION_KEYS


def test_compute_all_drops_annotation_keys_from_rows_and_extra_keys() -> None:
    rows = [
        (T0 + dt.timedelta(hours=i), {
            "temperature": 20.0 + i,
            "anomaly_columns": ["temperature"],
            "anomaly_detectors": ["stuck_fault"],
        })
        for i in range(4)
    ]
    metrics = svc._compute_all(rows, ["anomaly_columns", "humidity"], require_rows=False)
    assert set(metrics) == {"temperature", "humidity"}


@pytest.fixture
def _inventory_on(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


@pytest.mark.asyncio
async def test_refresh_never_declares_annotation_keys(session, _inventory_on) -> None:
    session.add_all(
        RawReading(
            tenant_id=TENANT, greenhouse_id=GH, timestamp=T0 + dt.timedelta(hours=i),
            source="csv",
            data={
                "temperature": 20 + math.sin(i / 5),
                **({"anomaly_columns": ["temperature"], "anomaly_detectors": ["x"]} if i % 3 == 0 else {}),
            },
        )
        for i in range(48)
    )
    await session.commit()
    events = await svc.refresh_site_inventory(
        session, tenant_id=TENANT, greenhouse_id=GH,
        span_start=T0, span_end=T0 + dt.timedelta(hours=48), trigger="upload",
        raise_on_error=True,
    )
    await session.commit()
    stored = (await session.execute(select(SiteChannel.channel_key))).scalars().all()
    assert stored == ["temperature"]
    assert [key for key, _, _ in events] == ["temperature"]


@pytest.mark.asyncio
async def test_daily_refresh_leaves_stored_annotation_rows_untouched(session, _inventory_on) -> None:
    legacy = _channel("anomaly_columns", status="measured")
    session.add(legacy)
    session.add_all(
        RawReading(
            tenant_id=TENANT, greenhouse_id=GH, timestamp=T0 + dt.timedelta(hours=i),
            source="csv", data={"temperature": 20 + math.sin(i / 5)},
        )
        for i in range(30)
    )
    await session.commit()
    events = await svc.refresh_site_inventory(
        session, tenant_id=TENANT, greenhouse_id=GH,
        span_start=T0, span_end=T0 + dt.timedelta(hours=30), trigger="daily",
        raise_on_error=True,
    )
    await session.commit()
    assert "anomaly_columns" not in {key for key, _, _ in events}
    row = (
        await session.execute(
            select(SiteChannel).where(SiteChannel.channel_key == "anomaly_columns")
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert row.status == "measured" and row.metrics == {"row_count": 3}


@pytest.mark.asyncio
async def test_get_channels_hides_stored_annotation_rows(session, client) -> None:
    session.add_all([
        _channel("temp_a"),
        _channel("anomaly_columns"),
        _channel("anomaly_detectors"),
    ])
    await session.commit()
    r = client.get(f"/api/greenhouses/{GH}/channels", params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    assert [c["channel_key"] for c in r.json()["channels"]] == ["temp_a"]
    # Hidden, not deleted.
    stored = (await session.execute(select(SiteChannel.channel_key))).scalars().all()
    assert sorted(stored) == ["anomaly_columns", "anomaly_detectors", "temp_a"]
    listed = await svc.list_site_channels(session, tenant_id=TENANT, greenhouse_id=GH)
    assert [c.channel_key for c in listed] == ["temp_a"]
