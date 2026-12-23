"""Control set runner core: one plain upload into a scratch site, then the three episode tables (ADR-102 D3, D4).

What a run does, and nothing else:

1. a scratch directory from ``tempfile.mkdtemp`` (refused when it lies inside the
   repository) holding an empty SQLite database with the ORM schema and the file
   to upload (a byte copy, or a raw frame written by ``corpus.write_raw_csv``);
2. ONE call of ``run_cold_run_upload`` with ``persist_db``, the constant-score
   LSTM stand-in ``_mock_detector()`` and ``SITE_INVENTORY_ENABLED=true`` /
   ``SITE_DETECTORS_ENABLED=true`` (plus ``extra_env``) for that call only. The
   upload itself persists the rule episodes, runs drift watch, refreshes the
   inventory and runs the site detectors;
3. read ``anomaly_episodes``, ``site_detector_episodes`` and
   ``drift_watch_episodes`` of the scratch scope and normalise every row by the
   table of ADR-102 D4 (section 4.3 shape);
4. remove the scratch directory in a ``finally`` block, also when the upload raises.

This module calls no detector, calibration, inventory or grouping function itself.
Its product imports are limited to ``src.api.services.cold_run_upload``,
``src.vendors.csv_adapter`` and ``src.db.models`` (ADR-102 D3): that list is the
surface the refactoring must keep or consciously change.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import logging
import os
import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import cold_run_upload
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    DriftWatchEpisode,
    RawReading,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.vendors.csv_adapter import CSVAdapter

REPO_ROOT = Path(__file__).resolve().parents[3]
TENANT_ID = "research_cs_tenant"
GREENHOUSE_ID = "research_cs_gh"
UPLOAD_NAME = "upload.csv"
DB_NAME = "scratch.sqlite"
SCRATCH_PREFIX = "research_cs_scratch_"
FORCED_ENV: dict[str, str] = {"SITE_INVENTORY_ENABLED": "true", "SITE_DETECTORS_ENABLED": "true"}

TABLE_ANOMALY = "anomaly_episodes"
TABLE_SITE = "site_detector_episodes"
TABLE_DRIFT = "drift_watch_episodes"
DRIFT_SOURCE = "drift_watch"
LSTM_SOURCE = "lstm"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    """A datetime (naive = UTC, as SQLite returns it) or ISO text, in UTC."""
    if value is None:
        return None
    if isinstance(value, str):
        value = dt.datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


def _iso(value: dt.datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _channels(listed: Any, single: str | None) -> list[str]:
    if listed:
        return [str(c) for c in listed]
    return [single] if single else []


def split_detector_label(label: str | None) -> list[str]:
    """A ``+`` label as its sources, without ``lstm`` and without empty parts (order kept)."""
    out: list[str] = []
    for part in (label or "").split("+"):
        part = part.strip()
        if part and part != LSTM_SOURCE and part not in out:
            out.append(part)
    return out


def _make_scratch() -> Path:
    path = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX)).resolve()
    if path.is_relative_to(REPO_ROOT):
        shutil.rmtree(path, ignore_errors=True)
        raise RuntimeError(f"scratch directory {path} would lie inside the repository")
    return path


@contextlib.contextmanager
def _env(values: Mapping[str, str]) -> Iterator[None]:
    old = {k: os.environ.get(k) for k in values}
    os.environ.update({k: str(v) for k, v in values.items()})
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def _quiet() -> Iterator[None]:
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous)


# ---------------------------------------------------------------------------
# reading the tables
# ---------------------------------------------------------------------------


def _episode(*, channels: list[str], start: dt.datetime, end: dt.datetime, sources: list[str], table: str,
             mode: str | None, ongoing: bool) -> dict[str, Any]:
    return {"channels": channels, "start": start, "end": end, "sources": sources, "table": table,
            "mode": mode, "ongoing": ongoing}


async def read_episodes_counted(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, file_end: Any
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The normalised episodes of one scope and the counts ``meta`` needs (rows, dropped rows, sources)."""
    end_of_file = _utc(file_end)
    site_rows = (
        await db.execute(
            select(SiteDetectorEpisode).where(
                SiteDetectorEpisode.tenant_id == tenant_id, SiteDetectorEpisode.greenhouse_id == greenhouse_id
            )
        )
    ).scalars().all()
    anomaly_rows = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.tenant_id == tenant_id, AnomalyEpisodeRecord.greenhouse_id == greenhouse_id
            )
        )
    ).scalars().all()
    drift_rows = (
        await db.execute(
            select(DriftWatchEpisode).where(
                DriftWatchEpisode.tenant_id == tenant_id, DriftWatchEpisode.greenhouse_id == greenhouse_id
            )
        )
    ).scalars().all()

    linked = {r.anomaly_episode_id for r in site_rows if r.anomaly_episode_id}
    built: list[dict[str, Any]] = []
    dropped_linked = 0
    dropped_lstm_only = 0

    for r in anomaly_rows:
        if r.id in linked:
            dropped_linked += 1
            continue
        sources = split_detector_label(r.detector)
        if not sources:
            dropped_lstm_only += 1
            continue
        ongoing = bool(r.is_ongoing)
        built.append(_episode(
            channels=_channels(r.channels, r.channel), start=_utc(r.onset_ts),
            end=end_of_file if ongoing else _utc(r.end_ts), sources=sources, table=TABLE_ANOMALY,
            mode=None, ongoing=ongoing,
        ))

    for r in site_rows:
        ongoing = bool(r.is_ongoing) or r.end_ts is None
        built.append(_episode(
            channels=_channels(r.channels, r.channel), start=_utc(r.onset_ts),
            end=end_of_file if ongoing else _utc(r.end_ts), sources=[str(r.detector_id)], table=TABLE_SITE,
            mode=r.mode, ongoing=ongoing,
        ))

    for r in drift_rows:
        start = r.onset_estimate_ts if r.onset_estimate_ts is not None else r.first_detected_ts
        built.append(_episode(
            channels=[str(r.target_channel)], start=_utc(start), end=_utc(r.last_confirmed_ts),
            sources=[DRIFT_SOURCE], table=TABLE_DRIFT, mode=None, ongoing=False,
        ))

    built.sort(key=lambda e: (e["start"], e["table"], e["channels"]))
    episodes = [{**e, "start": _iso(e["start"]), "end": _iso(e["end"])} for e in built]
    by_source: Counter[str] = Counter(s for e in episodes for s in e["sources"])
    counts = {
        "rows_by_table": {TABLE_ANOMALY: len(anomaly_rows), TABLE_SITE: len(site_rows), TABLE_DRIFT: len(drift_rows)},
        "dropped_linked_rows": dropped_linked,
        "dropped_lstm_only_rows": dropped_lstm_only,
        "episodes_by_source": dict(sorted(by_source.items())),
    }
    return episodes, counts


async def read_episodes(db: AsyncSession, *, tenant_id: str, greenhouse_id: str, file_end: Any) -> list[dict[str, Any]]:
    """Every episode of the scope, normalised by the table of ADR-102 D4 (section 4.3 shape)."""
    episodes, _ = await read_episodes_counted(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, file_end=file_end)
    return episodes


async def _read_file_span(db: AsyncSession) -> tuple[dt.datetime | None, dt.datetime | None, int]:
    lo, hi, n = (
        await db.execute(
            select(func.min(RawReading.timestamp), func.max(RawReading.timestamp), func.count()).where(
                RawReading.tenant_id == TENANT_ID, RawReading.greenhouse_id == GREENHOUSE_ID
            )
        )
    ).one()
    return _utc(lo), _utc(hi), int(n)


async def _read_bindings(db: AsyncSession) -> int:
    return int((
        await db.execute(
            select(func.count()).select_from(SiteDetector).where(
                SiteDetector.tenant_id == TENANT_ID, SiteDetector.greenhouse_id == GREENHOUSE_ID
            )
        )
    ).scalar_one())


# ---------------------------------------------------------------------------
# the one upload
# ---------------------------------------------------------------------------


async def _upload(sessions: async_sessionmaker, path: Path) -> None:
    from tests.api.test_fixture_a_stuck_contract import _mock_detector

    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    try:
        async with sessions() as db:
            await cold_run_upload.run_cold_run_upload(
                tmp_path=str(path),
                adapter=adapter,
                detector=_mock_detector(),
                tenant_id=TENANT_ID,
                greenhouse_id=GREENHOUSE_ID,
                persist_db=db,
            )
            await db.commit()
    finally:
        adapter.disconnect()


async def _read_all(sessions: async_sessionmaker) -> dict[str, Any]:
    async with sessions() as db:
        file_start, file_end, raw_rows = await _read_file_span(db)
        episodes, counts = await read_episodes_counted(
            db, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, file_end=file_end
        )
        bindings = await _read_bindings(db)
    meta = {
        "file_start": _iso(file_start),
        "file_end": _iso(file_end),
        "raw_rows": raw_rows,
        **counts,
        "site_detector_bindings": bindings,
    }
    return {"episodes": episodes, "meta": meta}


def _run(write: Callable[[Path], Any], extra_env: Mapping[str, str] | None) -> dict[str, Any]:
    t0 = time.monotonic()
    env = {**FORCED_ENV, **dict(extra_env or {})}
    scratch = _make_scratch()
    loop = asyncio.new_event_loop()
    engine = None
    try:
        upload_path = scratch / UPLOAD_NAME
        write(upload_path)
        engine = create_async_engine(f"sqlite+aiosqlite:///{scratch / DB_NAME}")
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        loop.run_until_complete(create())
        with _quiet(), _env(env):
            loop.run_until_complete(_upload(sessions, upload_path))
        result = loop.run_until_complete(_read_all(sessions))
        result["meta"]["seconds"] = round(time.monotonic() - t0, 1)
        return result
    finally:
        try:
            if engine is not None:
                loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
            shutil.rmtree(scratch, ignore_errors=True)


def run_upload(csv_path: str | Path, *, extra_env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """One plain upload of a byte copy of ``csv_path``; ``{'episodes': [...], 'meta': {...}}``."""
    source = Path(csv_path)
    return _run(lambda dest: shutil.copyfile(source, dest), extra_env)


def run_upload_frame(frame: Any, *, extra_env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """One plain upload of a raw frame written in the source format into the scratch directory."""
    from tests.research.injection.corpus import write_raw_csv

    return _run(lambda dest: write_raw_csv(frame, dest), extra_env)
