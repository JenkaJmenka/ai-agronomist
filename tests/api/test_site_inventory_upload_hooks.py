"""Upload hooks of the site inventory (ADR-026 §5.1)."""

from __future__ import annotations

from datetime import timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.cold_run_upload import run_cold_run_upload
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    RawReading,
    SiteChannel,
    SiteChannelEvent,
)
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_july_clearsky.csv"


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
    db: AsyncSession, *, persist: bool = True, fixture: Path = FIXTURE
):
    adapter = CSVAdapter({"filepath": str(fixture)})
    adapter.connect()
    response, _ = await run_cold_run_upload(
        tmp_path=str(fixture),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        chunk_size=500,
        persist_db=db if persist else None,
    )
    await db.commit()
    return response


async def _channels(db: AsyncSession) -> list[SiteChannel]:
    return list((await db.execute(select(SiteChannel))).scalars().all())


async def test_sync_upload_populates_inventory() -> None:
    async with _Db() as db:
        await _sync_upload(db)
        by_key = {c.channel_key: c for c in await _channels(db)}
        assert by_key["temperature"].status == "measured"
        assert by_key["temperature"].role == "indoor_sensor"
        assert by_key["temperature"].quantity == "air_temperature"
        assert by_key["humidity"].status == "measured"
        assert by_key["co2"].status == "imputed"
        assert by_key["light"].status == "measured"  # ADR-038 §2
        assert by_key["light"].role == "exogenous_weather"
        for key in ("outdoor_temp", "wind_speed"):
            assert by_key[key].status == "measured"
            assert by_key[key].role == "exogenous_weather"
        events = list((await db.execute(select(SiteChannelEvent))).scalars().all())
        for key in by_key:
            mine = [e for e in events if e.channel_key == key]
            assert len(mine) == 1, key
            assert mine[0].trigger == "upload"


async def test_preview_upload_writes_no_inventory() -> None:
    async with _Db() as db:
        await _sync_upload(db, persist=False)
        assert await _channels(db) == []


async def test_async_finalize_matches_sync() -> None:
    async with _Db() as sync_db:
        await _sync_upload(sync_db)
        sync_keys = {(c.channel_key, c.role, c.status) for c in await _channels(sync_db)}
    async with _Db() as async_db:
        await _run_async_upload(async_db, FIXTURE, persist=True)
        async_keys = {(c.channel_key, c.role, c.status) for c in await _channels(async_db)}
    assert sync_keys
    assert async_keys == sync_keys


async def test_inventory_failure_does_not_fail_upload() -> None:
    async with _Db() as db:
        with patch(
            "src.api.services.site_inventory.compute_channel_metrics",
            side_effect=RuntimeError("boom"),
        ):
            # native_july_clearsky raises no episode; use the stuck-fault file.
            response = await _sync_upload(db, fixture=FIXTURE_A)
        assert response.data_persisted is True
        episodes = (await db.execute(select(AnomalyEpisodeRecord))).scalars().all()
        assert list(episodes)
        assert await _channels(db) == []


# --- ADR-028 §1 (review N1): a one-day upload gets decided statuses ---------
#
# The inventory span must be the raw first/last timestamp of the upload. With
# the LSTM-sequence span (which starts at row seq_len - 1) a 288-row file is
# shorter than the decision span and every channel stays 'calibrating'.

ONE_DAY_ROWS = 288  # 24 h at 5-minute cadence


def _one_day_file(tmp_path: Path, *, constant_co2: bool = False) -> Path:
    """Header plus the first 288 data rows of native_july_clearsky.csv.

    With ``constant_co2`` an extra ``CO2 (ppm)`` column equal to 400 is
    appended to every row (the source file has no CO2 column).
    """
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    header, rows = lines[0], lines[1 : 1 + ONE_DAY_ROWS]
    assert len(rows) == ONE_DAY_ROWS
    assert "co2" not in header.lower()
    if constant_co2:
        header = f"{header};CO2 (ppm)"
        rows = [f"{r};400" for r in rows]
    name = "one_day_co2.csv" if constant_co2 else "one_day.csv"
    out = tmp_path / name
    out.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return out


def _naive_utc(ts):
    """SQLite drops tzinfo; compare instants as naive UTC."""
    if ts is not None and ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts


async def _raw_bounds(db: AsyncSession):
    lo, hi, n = (
        await db.execute(
            select(
                func.min(RawReading.timestamp),
                func.max(RawReading.timestamp),
                func.count(RawReading.id),
            ).where(
                RawReading.tenant_id == TENANT,
                RawReading.greenhouse_id == GH_ID,
            )
        )
    ).one()
    assert n == ONE_DAY_ROWS, n
    assert lo is not None and hi is not None and lo < hi
    return _naive_utc(lo), _naive_utc(hi)


async def test_one_day_file_is_decided_sync(tmp_path: Path) -> None:
    src = _one_day_file(tmp_path)
    async with _Db() as db:
        await _sync_upload(db, fixture=src)
        by_key = {c.channel_key: c for c in await _channels(db)}
        assert by_key["temperature"].status == "measured"
        assert by_key["humidity"].status == "measured"
        assert by_key["co2"].status == "imputed"
        temp = by_key["temperature"]
        assert temp.metrics["span_hours"] == 24.0
        lo, hi = await _raw_bounds(db)
        assert _naive_utc(temp.calibrated_from) == lo
        assert _naive_utc(temp.calibrated_to) == hi


async def test_one_day_file_with_constant_co2_is_placeholder_sync(
    tmp_path: Path,
) -> None:
    src = _one_day_file(tmp_path, constant_co2=True)
    async with _Db() as db:
        await _sync_upload(db, fixture=src)
        by_key = {c.channel_key: c for c in await _channels(db)}
        assert by_key["co2"].status == "placeholder"


async def test_one_day_file_async_matches_sync(tmp_path: Path) -> None:
    src = _one_day_file(tmp_path)
    async with _Db() as sync_db:
        await _sync_upload(sync_db, fixture=src)
        sync_keys = {(c.channel_key, c.role, c.status) for c in await _channels(sync_db)}
    async with _Db() as async_db:
        await _run_async_upload(async_db, src, persist=True)
        channels = await _channels(async_db)
        async_keys = {(c.channel_key, c.role, c.status) for c in channels}
        temp = next(c for c in channels if c.channel_key == "temperature")
        assert temp.status == "measured"
        lo, _ = await _raw_bounds(async_db)
        assert _naive_utc(temp.calibrated_from) == lo
    assert sync_keys
    assert async_keys == sync_keys
