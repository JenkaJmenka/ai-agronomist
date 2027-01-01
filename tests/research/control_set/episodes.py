"""Control set runner core: one plain upload into a scratch site, then the three episode tables (ADR-102 D3, D4).

What a run does, and nothing else:

1. a scratch directory from ``tempfile.mkdtemp`` (refused when it lies inside the
   repository) holding an empty SQLite database with the ORM schema and the file
   to upload (a byte copy, or a raw frame written by ``corpus.write_raw_csv``);
   with a ``stored_config`` document (ADR-102 D11, optional), ONE
   ``operational_config`` row of the scratch scope holding a deep copy of it is
   committed after the schema is created and before the upload, and the
   operational config store is reset before the upload and again at the end;
   without it nothing of this runs;
2. ONE call of ``run_cold_run_upload`` with ``persist_db``, the constant-score
   LSTM stand-in ``_mock_detector()`` and ``SITE_INVENTORY_ENABLED=true`` /
   ``SITE_DETECTORS_ENABLED=true`` (plus ``extra_env``) for that call only. The
   upload itself persists the rule episodes, runs drift watch, refreshes the
   inventory and runs the site detectors;
3. read ``anomaly_episodes``, ``site_detector_episodes`` and
   ``drift_watch_episodes`` of the scratch scope and normalise every row by the
   table of ADR-102 D4 (section 4.3 shape); with ``rest_rule`` (ADR-102 D13,
   optional), also read the ``params`` of the scope's ``stuck_tolerant`` bindings
   on ``humidity`` for ``meta['rest_rule']``: counts and names only (bindings,
   whether a season block is there, per season weeks, count, over_limit and the
   length of its levels list), never a level or any other params value; with
   ``calibration`` (ADR-101 section 11.7.3, optional), ``meta['calibration']``: per
   ``site_detectors`` row of the scope its names, state, masked reason, the
   calibration weeks as integers from the Monday of the file's first raw row and,
   for ``stuck_tolerant``, five int / bool fields of its params (``params_view``);
   with ``probe`` (ADR-101 section 11.7.8, optional), an async callable ``(db, meta)``
   awaited in the same session after those reads, on a deep copy of ``meta``; its
   value is returned under the top-level key ``result['probe']``, never in ``meta``;
   without it no key is added;
4. remove the scratch directory in a ``finally`` block, also when the upload raises.

This module calls no detector, calibration, inventory or grouping function itself.
Its product imports are limited to ``src.api.services.cold_run_upload``,
``src.vendors.csv_adapter`` and ``src.db.models`` (ADR-102 D3), plus
``src.models.operational_config_store`` (the store reset), imported only when a
``stored_config`` document is given (ADR-102 section 11): that list is the
surface the refactoring must keep or consciously change.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import datetime as dt
import logging
import math
import os
import re
import shutil
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterator, Mapping

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import cold_run_upload
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    DriftWatchEpisode,
    OperationalConfig,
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
REST_RULE_DETECTOR = "stuck_tolerant"
REST_RULE_CHANNELS = ["humidity"]
SEASON_BLOCK = "dwell_values_by_season"
CALIBRATION_PARAMS_DETECTOR = "stuck_tolerant"
WEEK = dt.timedelta(days=7)
_DIGITS = re.compile(r"\d+")
# An async callable ``(db, meta) -> value`` awaited at the end of the reads (``probe`` option).
Probe = Callable[[AsyncSession, dict[str, Any]], Awaitable[Any]]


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


def _count(value: Any) -> int | None:
    """An int count from a stored params value (never a float copied through); None otherwise."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _season_counts(params: Any) -> tuple[bool, dict[str, dict[str, Any]]]:
    """Whether ``params`` holds a season block, and per season its counts (never a level or a width)."""
    block = params.get(SEASON_BLOCK) if isinstance(params, Mapping) else None
    if not isinstance(block, Mapping):
        return False, {}
    seasons = block.get("seasons")
    out: dict[str, dict[str, Any]] = {}
    if isinstance(seasons, Mapping):
        for name in sorted(seasons, key=str):
            entry = seasons[name] if isinstance(seasons[name], Mapping) else {}
            levels = entry.get("levels")
            out[str(name)] = {
                "weeks": _count(entry.get("weeks")),
                "count": _count(entry.get("count")),
                "over_limit": bool(entry.get("over_limit")),
                "levels_count": len(levels) if isinstance(levels, (list, tuple)) else 0,
            }
    return True, out


async def read_rest_rule(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> dict[str, Any]:
    """Counts-only view of the humidity rest-level rule's params in one scope (ADR-102 D13)."""
    rows = (
        await db.execute(
            select(SiteDetector).where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id == REST_RULE_DETECTOR,
            )
        )
    ).scalars().all()
    humidity = [r for r in rows if list(r.channels or []) == REST_RULE_CHANNELS]
    view: dict[str, Any] = {"humidity_bindings": len(humidity)}
    if len(humidity) == 1:
        present, seasons = _season_counts(humidity[0].params)
        view["season_levels_present"] = present
        view["seasons"] = seasons
    return view


# ---------------------------------------------------------------------------
# the counts-only calibration view (ADR-101 section 11.7.3; task T-ST-1)
# ---------------------------------------------------------------------------


def week_origin(file_start: Any) -> dt.datetime | None:
    """Monday 00:00 UTC of the week that holds ``file_start`` (the file's first raw row); None without one."""
    start = _utc(file_start)
    if start is None:
        return None
    day = dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc)
    return day - dt.timedelta(days=day.weekday())


def week_index(origin: dt.datetime, value: Any) -> int:
    """Whole weeks between ``origin`` and ``value`` (floor; negative before the origin)."""
    return (_utc(value) - origin) // WEEK


def _scaled(value: Any, factor: int) -> int | None:
    """``round(value * factor)`` as an int for a finite number, else None (never the float itself)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(value * factor)


def params_view(params: Any) -> dict[str, Any]:
    """The five int / bool fields of a ``stuck_tolerant`` params block; never a level, a width or a tolerance."""
    p = params if isinstance(params, Mapping) else {}
    dwell = p.get("dwell_values")
    return {
        "usable": p.get("usable") is True,
        "min_hours_minutes": _scaled(p.get("min_hours"), 60),
        "tolerance_factor_x100": _scaled(p.get("tolerance_factor"), 100),
        "dwell_values_count": len(dwell) if isinstance(dwell, (list, tuple)) else 0,
        "min_samples": _scaled(p.get("min_samples"), 1),
    }


def calibration_weeks(budget: Any, origin: dt.datetime | None) -> list[int]:
    """The keys of ``budget['week_counts']`` as week numbers from ``origin``, sorted; unparseable keys skipped."""
    week_counts = budget.get("week_counts") if isinstance(budget, Mapping) else None
    if not isinstance(week_counts, Mapping) or origin is None:
        return []
    out: set[int] = set()
    for key in week_counts:
        try:
            out.add(week_index(origin, dt.datetime.fromisoformat(str(key))))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def _masked(text: Any) -> str | None:
    return None if text is None else _DIGITS.sub("#", str(text))


async def read_calibration(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, file_start: Any
) -> list[dict[str, Any]]:
    """One counts-only entry per ``SiteDetector`` row of the scope, sorted by (detector_id, binding_key).

    Copies names, the state, the reason with its digits masked, ``clean_weeks_used``,
    the calibration weeks as integers (from ``week_origin(file_start)``) and, for
    ``stuck_tolerant`` only, :func:`params_view`. No float and no timestamp text.
    """
    rows = (
        await db.execute(
            select(SiteDetector).where(SiteDetector.tenant_id == tenant_id, SiteDetector.greenhouse_id == greenhouse_id)
        )
    ).scalars().all()
    origin = week_origin(file_start)
    out: list[dict[str, Any]] = []
    for r in sorted(rows, key=lambda r: (str(r.detector_id), str(r.binding_key))):
        entry: dict[str, Any] = {
            "detector_id": str(r.detector_id),
            "channels": [str(c) for c in (r.channels or [])],
            "state": None if r.state is None else str(r.state),
            "reason": _masked(r.state_reason),
            "clean_weeks_used": None if r.clean_weeks_used is None else int(r.clean_weeks_used),
            "weeks": calibration_weeks(r.budget, origin),
        }
        if r.detector_id == CALIBRATION_PARAMS_DETECTOR:
            entry["params_view"] = params_view(r.params)
        out.append(entry)
    return out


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


async def _store_config(sessions: async_sessionmaker, document: Mapping[str, Any]) -> None:
    async with sessions() as db:
        db.add(OperationalConfig(
            tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, config_json=copy.deepcopy(dict(document)),
        ))
        await db.commit()


async def _read_all(sessions: async_sessionmaker, *, rest_rule: bool = False,
                    calibration: bool = False, probe: Probe | None = None) -> dict[str, Any]:
    async with sessions() as db:
        file_start, file_end, raw_rows = await _read_file_span(db)
        episodes, counts = await read_episodes_counted(
            db, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, file_end=file_end
        )
        bindings = await _read_bindings(db)
        rule = await read_rest_rule(db, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID) if rest_rule else None
        calib = (
            await read_calibration(db, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, file_start=file_start)
            if calibration else None
        )
        meta = {
            "file_start": _iso(file_start),
            "file_end": _iso(file_end),
            "raw_rows": raw_rows,
            **counts,
            "site_detector_bindings": bindings,
        }
        if rule is not None:
            meta["rest_rule"] = rule
        if calib is not None:
            meta["calibration"] = calib
        # The probe (ADR-101 section 11.7.8) reads in this session, after every other read, from a copy of meta.
        probed = await probe(db, copy.deepcopy(meta)) if probe is not None else None
    result: dict[str, Any] = {"episodes": episodes, "meta": meta}
    if probe is not None:
        result["probe"] = probed
    return result


def _run(
    write: Callable[[Path], Any],
    extra_env: Mapping[str, str] | None,
    stored_config: Mapping[str, Any] | None = None,
    rest_rule: bool = False,
    calibration: bool = False,
    probe: Probe | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    env = {**FORCED_ENV, **dict(extra_env or {})}
    scratch = _make_scratch()
    loop = asyncio.new_event_loop()
    engine = None
    store = None
    try:
        upload_path = scratch / UPLOAD_NAME
        write(upload_path)
        engine = create_async_engine(f"sqlite+aiosqlite:///{scratch / DB_NAME}")
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        loop.run_until_complete(create())
        if stored_config is not None:
            from src.models.operational_config_store import get_operational_config_store

            store = get_operational_config_store()
            loop.run_until_complete(_store_config(sessions, stored_config))
            store.reset()
        with _quiet(), _env(env):
            loop.run_until_complete(_upload(sessions, upload_path))
        result = loop.run_until_complete(
            _read_all(sessions, rest_rule=rest_rule, calibration=calibration, probe=probe)
        )
        result["meta"]["seconds"] = round(time.monotonic() - t0, 1)
        return result
    finally:
        if store is not None:
            store.reset()
        try:
            if engine is not None:
                loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
            shutil.rmtree(scratch, ignore_errors=True)


def run_upload(
    csv_path: str | Path,
    *,
    extra_env: Mapping[str, str] | None = None,
    stored_config: Mapping[str, Any] | None = None,
    rest_rule: bool = False,
    calibration: bool = False,
    probe: Probe | None = None,
) -> dict[str, Any]:
    """One plain upload of a byte copy of ``csv_path``; ``{'episodes': [...], 'meta': {...}}``.

    ``stored_config``: a document stored as the scope's ``operational_config`` row before
    the upload; ``rest_rule``: add the counts-only ``meta['rest_rule']`` (ADR-102 D11, D13);
    ``calibration``: add the counts-only ``meta['calibration']`` (ADR-101 section 11.7.3);
    ``probe``: an async callable ``(db, meta)`` awaited in the reading session after the other
    reads, its value returned under the top-level key ``'probe'`` (ADR-101 section 11.7.8);
    without it no key is added.
    """
    source = Path(csv_path)
    return _run(lambda dest: shutil.copyfile(source, dest), extra_env, stored_config, rest_rule, calibration, probe)


def run_upload_frame(
    frame: Any,
    *,
    extra_env: Mapping[str, str] | None = None,
    stored_config: Mapping[str, Any] | None = None,
    rest_rule: bool = False,
    calibration: bool = False,
    probe: Probe | None = None,
) -> dict[str, Any]:
    """One plain upload of a raw frame written in the source format into the scratch directory."""
    from tests.research.injection.corpus import write_raw_csv

    return _run(lambda dest: write_raw_csv(frame, dest), extra_env, stored_config, rest_rule, calibration, probe)
