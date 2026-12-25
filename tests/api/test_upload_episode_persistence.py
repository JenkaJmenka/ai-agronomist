"""Every upload rule-detector episode is persisted in ``anomaly_episodes`` (T2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.schemas.sensor_data import AnomalyEpisodeSchema, UploadInferenceResponse
from src.api.services.anomaly_episode_writer import persist_upload_episodes
from src.api.services.cold_run_upload import run_cold_run_upload
from src.db.models import AnomalyEpisodeRecord, Base, SensorReading
from src.vendors.csv_adapter import CSVAdapter
from tests._rolling_z_alert_list import every_scored_column_alerts
from tests.api.test_anomaly_episode_persistence import (
    FIXTURE_A,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_upload,
    _utc_iso,
)

_SKIP = {"stuck_fault", "lstm"}


@pytest.fixture(autouse=True)
def _every_scored_column_alerts():
    """Module-wide pin (T-ST-3): fixture A's rule episodes besides stuck_fault
    are rolling-z episodes on pipe, deficit and canopy columns, so these
    persistence mechanism tests run on the path before the allow-list."""
    with every_scored_column_alerts():
        yield


async def _sync_upload(db: AsyncSession, fixture: Path, *, persist: bool = True) -> UploadInferenceResponse:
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


def _rule_rows(rows: list[AnomalyEpisodeRecord]) -> list[AnomalyEpisodeRecord]:
    return [r for r in rows if r.detector not in _SKIP]


def _key_set(rows: list[AnomalyEpisodeRecord]) -> set[tuple[str, str, str | None]]:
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


def _ep(detector: str, start: str, end: str, *, severity: str = "warning", peak: float = 0.5,
        detected: str | None = None, ongoing: bool = False, channel: str = "temperature",
        duration: float | None = None) -> AnomalyEpisodeSchema:
    t0 = datetime.fromisoformat(start)
    t1 = datetime.fromisoformat(end)
    return AnomalyEpisodeSchema(
        channel=channel, detector=detector, start_ts=start, end_ts=end,
        duration_seconds=(t1 - t0).total_seconds() if duration is None else duration,
        peak_score=peak, sample_count=3, severity=severity, detected_ts=detected, is_ongoing=ongoing,
    )


async def _persist(db: AsyncSession, episodes: list[AnomalyEpisodeSchema]) -> list[AnomalyEpisodeRecord]:
    await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH_ID, episodes=episodes)
    await db.commit()
    return await _rows(db)


async def test_overlapping_statistical_and_lstm_statistical_become_one_row() -> None:
    async with _Db() as db:
        rows = await _persist(db, [
            _ep("statistical", "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00",
                severity="warning", peak=0.4),
            _ep("lstm+statistical", "2026-01-01T00:05:00+00:00", "2026-01-01T00:20:00+00:00",
                severity="critical", peak=0.9),
        ])
        assert len(rows) == 1
        r = rows[0]
        assert r.detector == "statistical" and r.detectors == ["statistical"]
        assert _utc_iso(r.onset_ts) == _utc_iso(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc))
        assert _utc_iso(r.end_ts) == _utc_iso(datetime(2026, 1, 1, 0, 20, tzinfo=timezone.utc))
        assert r.severity == "critical" and r.peak_score == 0.9
        assert r.duration_seconds == 1200


async def test_separate_statistical_episodes_stay_separate() -> None:
    async with _Db() as db:
        rows = await _persist(db, [
            _ep("statistical", "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00"),
            _ep("statistical", "2026-01-01T02:00:00+00:00", "2026-01-01T02:10:00+00:00"),
        ])
        assert len(rows) == 2


@pytest.mark.parametrize(
    ("detector", "fault_type", "stored"),
    [
        ("spike_mad", "spike_fault", "spike_mad"),
        ("statistical", "unknown", "statistical"),
        ("lstm+statistical", "unknown", "statistical"),
        ("not_a_detector", "unknown", "not_a_detector"),
    ],
)
async def test_fault_type_pinned_per_detector(detector: str, fault_type: str, stored: str) -> None:
    async with _Db() as db:
        rows = await _persist(db, [_ep(detector, "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00")])
        assert [(r.detector, r.fault_type) for r in rows] == [(stored, fault_type)]


async def test_new_rows_carry_detected_ts_and_source() -> None:
    async with _Db() as db:
        db.add(SensorReading(
            tenant_id=TENANT, greenhouse_id=GH_ID, timestamp=datetime(2026, 1, 1, 0, 5, tzinfo=timezone.utc),
            temperature=21.0, humidity=60.0, co2=420.0, light=300.0, source="synthetic:spike",
        ))
        await db.flush()
        rows = await _persist(db, [
            _ep("spike_mad", "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00",
                detected="2026-01-01T00:02:00+00:00"),
            _ep("spike_mad", "2026-01-01T03:00:00+00:00", "2026-01-01T03:10:00+00:00"),
        ])
        by_onset = {r.onset_ts.replace(tzinfo=None).hour: r for r in rows}
        first, second = by_onset[0], by_onset[3]
        assert first.detected_ts.replace(tzinfo=None) == datetime(2026, 1, 1, 0, 2)
        assert first.source == "synthetic:spike"
        assert second.detected_ts.replace(tzinfo=None) == datetime(2026, 1, 1, 3, 10)
        assert second.source is None


async def test_reupload_rewrites_update_columns_but_not_fault_type_or_path() -> None:
    async with _Db() as db:
        onset = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
        db.add(AnomalyEpisodeRecord(
            id="seeded-id", tenant_id=TENANT, greenhouse_id=GH_ID, channel="temperature",
            detector="spike_mad", fault_type="seeded", onset_ts=onset,
            end_ts=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc), detected_ts=onset,
            duration_seconds=60, severity="warning", is_ongoing=False, path="upload",
        ))
        await db.commit()
        rows = await _persist(db, [_ep("spike_mad", "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00")])
        assert len(rows) == 1
        r = rows[0]
        assert r.id == "seeded-id"
        assert r.end_ts.replace(tzinfo=None) == datetime(2026, 1, 1, 0, 10)
        assert r.fault_type == "seeded" and r.path == "upload"


def _as_dict(r: AnomalyEpisodeRecord) -> dict[str, Any]:
    return {c.name: getattr(r, c.name) for c in AnomalyEpisodeRecord.__table__.columns}


async def test_reupload_does_not_touch_live_row() -> None:
    async with _Db() as db:
        onset = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
        # Held until the last assertion: the read-back must come from the DB,
        # not from this object in the identity map (expire_on_commit=False).
        seeded = AnomalyEpisodeRecord(
            id="live-id", tenant_id=TENANT, greenhouse_id=GH_ID, channel="temperature",
            detector="spike_mad", fault_type="seeded", onset_ts=onset,
            end_ts=datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc),
            detected_ts=datetime(2026, 1, 1, 0, 0, 30, tzinfo=timezone.utc),
            duration_seconds=60, severity="unclassified", peak_score=0.123, is_ongoing=True,
            source=None, channels=["temperature", "humidity"], detectors=["spike_mad", "x"],
            path="live",
        )
        db.add(seeded)
        await db.commit()
        db.expire_all()
        before = _as_dict((await _rows(db))[0])
        await persist_upload_episodes(
            db, tenant_id=TENANT, greenhouse_id=GH_ID,
            episodes=[_ep("spike_mad", "2026-01-01T00:00:00+00:00", "2026-01-01T00:10:00+00:00",
                          severity="critical", peak=0.9, detected="2026-01-01T00:05:00+00:00")],
        )
        await db.commit()
        db.expire_all()
        rows = await _rows(db)
        assert len(rows) == 1
        assert _as_dict(rows[0]) == before
        assert before["path"] == "live" and before["severity"] == "unclassified"
        assert rows[0] is seeded  # same identity, state reloaded from the DB


async def test_stuck_writer_does_not_touch_live_row() -> None:
    fixture = Path("tests/fixtures/native_dec_stuck_fault.csv")
    async with _Db() as db:
        await _sync_upload(db, fixture)
        stuck = [r for r in await _rows(db) if r.detector == "stuck_fault"]
        assert stuck
        count = len(stuck)
        target = stuck[0]
        target_id = target.id
        target.path = "live"
        target.end_ts = target.onset_ts + timedelta(seconds=1)
        target.severity = "unclassified"
        target.is_ongoing = True
        target.release_ts = None  # CHECK: release_ts must be NULL while ongoing
        await db.commit()
        expected_end = target.end_ts

        await _sync_upload(db, fixture)
        db.expire_all()
        after = [r for r in await _rows(db) if r.detector == "stuck_fault"]
        assert len(after) == count
        row = next(r for r in after if r.id == target_id)
        assert row.path == "live"
        assert row.end_ts == expected_end
        assert row.severity == "unclassified"
        assert row.is_ongoing is True
