"""Every upload rule-detector episode is persisted in ``anomaly_episodes`` (T2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.cold_run_upload import run_cold_run_upload
from src.db.models import AnomalyEpisodeRecord, Base
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
    _utc_iso,
)

_SKIP = {"stuck_fault", "lstm"}


async def _sync_upload(db: AsyncSession, fixture: Path, *, persist: bool = True):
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


async def _rows(db: AsyncSession) -> list[AnomalyEpisodeRecord]:
    return list((await db.execute(select(AnomalyEpisodeRecord))).scalars().all())


def _rule_rows(rows):
    return [r for r in rows if r.detector not in _SKIP]


def _key_set(rows) -> set[tuple[str, str, str | None]]:
    return {(r.channel, r.detector, _utc_iso(r.onset_ts)) for r in _rule_rows(rows)}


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


async def test_every_rule_detector_episode_is_persisted() -> None:
    async with _Db() as db:
        response = await _sync_upload(db, FIXTURE_A)
        expected = [e for e in response.episodes if e.detector not in _SKIP]
        assert expected, "fixture produced no non-stuck, non-lstm episode"
        rows = _rule_rows(await _rows(db))
        got = {(r.channel, r.detector, _utc_iso(r.onset_ts)): r for r in rows}
        assert len(rows) == len(got) == len(
            {(e.channel, e.detector, e.start_ts) for e in expected}
        )
        for ep in expected:
            matches = [
                r for k, r in got.items()
                if k[0] == ep.channel and k[1] == ep.detector
                and k[2] == _utc_iso(datetime.fromisoformat(
                    ep.start_ts.replace("Z", "+00:00")))
            ]
            assert len(matches) == 1, (ep.channel, ep.detector, ep.start_ts)
            r = matches[0]
            assert r.path == "upload"
            assert r.channels == [ep.channel] and r.detectors == [ep.detector]
            assert r.peak_score == ep.peak_score
            assert r.severity == ep.severity


async def test_reupload_is_idempotent() -> None:
    async with _Db() as db:
        await _sync_upload(db, FIXTURE_A)
        first = await _rows(db)
        assert _rule_rows(first)
        await _sync_upload(db, FIXTURE_A)
        second = await _rows(db)
        assert len(second) == len(first)
        assert _key_set(second) == _key_set(first)


async def test_async_finalize_matches_sync() -> None:
    async with _Db() as sync_db:
        await _sync_upload(sync_db, FIXTURE_A)
        sync_keys = _key_set(await _rows(sync_db))
    async with _Db() as async_db:
        await _run_async_upload(async_db, FIXTURE_A, persist=True)
        async_keys = _key_set(await _rows(async_db))
    assert sync_keys
    assert async_keys == sync_keys


async def test_no_rows_without_persist() -> None:
    async with _Db() as db:
        response = await _sync_upload(db, FIXTURE_A, persist=False)
        assert [e for e in response.episodes if e.detector not in _SKIP]
        assert await _rows(db) == []
