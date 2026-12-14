"""The original Connext header is kept as vendor_field (ADR-062 §4, PR-23).

No role, quantity, unit or location changes: every descriptor column still
comes from ``declare_interim`` alone.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import upload_producer
from src.api.services.cold_run_upload import read_header_columns, run_cold_run_upload
from src.api.services.site_inventory import refresh_site_inventory
from src.db.models import Base, RawReading, SiteChannel
from src.vendors.channel_roles import declare_interim
from src.vendors.connext_headers import connext_vendor_fields
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import (
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_july_clearsky.csv"
OTHER_GH = f"{GH_ID}_fresh"


@pytest.fixture(autouse=True)
def _enabled(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


class _Db:
    async def __aenter__(self) -> AsyncSession:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.session = async_sessionmaker(
            bind=self.engine, class_=AsyncSession, expire_on_commit=False
        )()
        return self.session

    async def __aexit__(self, *exc) -> None:
        await self.session.close()
        await self.engine.dispose()


async def _sync_upload(
    db: AsyncSession,
    *,
    fixture: Path = FIXTURE,
    greenhouse_id: str = GH_ID,
    persist: bool = True,
) -> None:
    adapter = CSVAdapter({"filepath": str(fixture)})
    adapter.connect()
    await run_cold_run_upload(
        tmp_path=str(fixture),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=greenhouse_id,
        chunk_size=500,
        persist_db=db if persist else None,
    )
    await db.commit()


async def _rows(db: AsyncSession, greenhouse_id: str = GH_ID) -> dict[str, SiteChannel]:
    found = (
        await db.execute(
            select(SiteChannel)
            .where(SiteChannel.tenant_id == TENANT, SiteChannel.greenhouse_id == greenhouse_id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    return {r.channel_key: r for r in found}


def _header_map(fixture: Path = FIXTURE) -> dict[str, str]:
    adapter = CSVAdapter({"filepath": str(fixture)})
    adapter.connect()
    return connext_vendor_fields(read_header_columns(str(fixture), adapter._csv_props))


def _untagged_file(tmp_path: Path) -> Path:
    """The July fixture with every '[connext2:...]' suffix removed from the header."""
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    header = re.sub(r"\s*\[connext2:[^\]]*\]", "", lines[0])
    assert "connext2" not in header
    out = tmp_path / "native_july_untagged.csv"
    out.write_text("\n".join([header, *lines[1:]]) + "\n", encoding="utf-8")
    return out


def _snapshot(rows: dict[str, SiteChannel]) -> dict[str, tuple[Any, ...]]:
    return {
        k: (r.role, r.quantity, r.unit, r.location, r.vendor_field, r.status)
        for k, r in rows.items()
    }


# --------------------------------------------------------------------------- #


async def test_sync_upload_of_connext_file_stores_the_header() -> None:
    headers = _header_map()
    assert headers["light"] == "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]"
    async with _Db() as db:
        await _sync_upload(db)
        rows = await _rows(db)
    assert set(headers) <= set(rows)
    tagged = [k for k in rows if k in headers]
    assert len(tagged) == len(headers) >= 10
    for key, row in rows.items():
        if key in headers:
            assert row.vendor_field == headers[key], key
        else:
            assert row.vendor_field is None, key


async def test_tagged_upload_changes_no_descriptor() -> None:
    async with _Db() as db:
        await _sync_upload(db)
        rows = await _rows(db)
    expected = {d.channel_key: d for d in declare_interim(rows)}
    assert set(expected) == set(rows)
    for key, row in rows.items():
        d = expected[key]
        assert (row.role, row.quantity, row.unit, row.location) == (
            d.role,
            d.quantity,
            d.unit,
            d.location,
        ), key


async def test_air_and_canopy_keep_one_location() -> None:
    async with _Db() as db:
        await _sync_upload(db)
        rows = await _rows(db)
    assert rows["temperature"].vendor_field is not None
    assert rows["measured_plant_temp"].vendor_field is not None
    assert rows["temperature"].location == rows["measured_plant_temp"].location


async def test_async_finalize_matches_sync() -> None:
    async with _Db() as sync_db:
        await _sync_upload(sync_db)
        sync_rows = _snapshot(await _rows(sync_db))
    async with _Db() as async_db:
        await _run_async_upload(async_db, FIXTURE, persist=True)
        async_rows = _snapshot(await _rows(async_db))
    assert sync_rows
    assert any(v[4] is not None for v in sync_rows.values())
    assert async_rows == sync_rows


async def test_daily_refresh_keeps_vendor_field() -> None:
    async with _Db() as db:
        await _sync_upload(db)
        before = {k: r.vendor_field for k, r in (await _rows(db)).items()}
        assert any(v is not None for v in before.values())
        lo, hi = (
            await db.execute(
                select(func.min(RawReading.timestamp), func.max(RawReading.timestamp)).where(
                    RawReading.tenant_id == TENANT, RawReading.greenhouse_id == GH_ID
                )
            )
        ).one()
        assert lo is not None and hi is not None
        # A 26 h span ending at the last row of the upload.
        end = hi.replace(tzinfo=dt.timezone.utc) if hi.tzinfo is None else hi
        await refresh_site_inventory(
            db,
            tenant_id=TENANT,
            greenhouse_id=GH_ID,
            span_start=end - dt.timedelta(hours=26),
            span_end=end,
            trigger="daily",
            raise_on_error=True,
        )
        await db.commit()
        rows = await _rows(db)
        # The daily run did visit the rows.
        assert any(
            r.calibrated_from is not None
            and pd.Timestamp(r.calibrated_from).tz_localize(None)
            > pd.Timestamp(lo).tz_localize(None)
            for r in rows.values()
        )
        after = {k: r.vendor_field for k, r in rows.items()}
    assert after == before


async def test_later_upload_without_tag_keeps_vendor_field(tmp_path: Path) -> None:
    untagged = _untagged_file(tmp_path)
    assert _header_map(untagged) == {}
    async with _Db() as db:
        await _sync_upload(db)
        before = {k: r.vendor_field for k, r in (await _rows(db)).items()}
        assert any(v is not None for v in before.values())
        await _sync_upload(db, fixture=untagged)
        after = {k: r.vendor_field for k, r in (await _rows(db)).items()}
    assert after == before


async def test_untagged_file_in_fresh_scope_has_null_vendor_field(tmp_path: Path) -> None:
    untagged = _untagged_file(tmp_path)
    async with _Db() as db:
        await _sync_upload(db, fixture=untagged, greenhouse_id=OTHER_GH)
        rows = await _rows(db, OTHER_GH)
    assert rows
    assert all(r.vendor_field is None for r in rows.values())


async def test_operator_row_is_not_written() -> None:
    now = dt.datetime.now(dt.timezone.utc)
    async with _Db() as db:
        db.add(
            SiteChannel(
                tenant_id=TENANT,
                greenhouse_id=GH_ID,
                channel_key="temperature",
                role="derived",
                quantity="operator_quantity",
                unit="K",
                location="operator:zone",
                vendor_field="operator's own field",
                declared_by="operator",
                status="measured",
                created_at=now,
            )
        )
        await db.commit()
        await _sync_upload(db)
        rows = await _rows(db)
    op = rows["temperature"]
    assert op.declared_by == "operator"
    assert (op.role, op.quantity, op.unit, op.location, op.vendor_field) == (
        "derived",
        "operator_quantity",
        "K",
        "operator:zone",
        "operator's own field",
    )
    # The adapter rows of the same upload did get their header.
    assert rows["humidity"].vendor_field == _header_map()["humidity"]


async def test_preview_upload_declares_nothing() -> None:
    async with _Db() as db:
        await _sync_upload(db, persist=False)
        assert (await db.execute(select(func.count()).select_from(SiteChannel))).scalar() == 0


async def test_job_payload_without_header_columns_still_finalizes() -> None:
    real_create_job = upload_producer.create_job

    async def _old_create_job(db, **kwargs):
        payload = dict(kwargs.pop("payload"))
        assert "header_columns" in payload
        payload.pop("header_columns")
        return await real_create_job(db, payload=payload, **kwargs)

    async with _Db() as db:
        with patch.object(upload_producer, "create_job", side_effect=_old_create_job):
            await _run_async_upload(db, FIXTURE, persist=True)
        rows = await _rows(db)
    assert rows
    assert rows["temperature"].status == "measured"
    assert all(r.vendor_field is None for r in rows.values())
