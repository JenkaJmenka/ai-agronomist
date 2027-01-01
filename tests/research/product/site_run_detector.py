"""The site detectors as a harness ``Detector``, through the production path (ADR-030 §9.2).

``SiteRunDetector(detector_ids)`` implements the ``Detector`` protocol of
``tests/research/injection/detector_api.py`` (``name`` and ``alerts``). It
measures what the product does, not what a detector's ``detect`` does when
called by hand (lesson: reproduce the production path before trusting a
harness number):

``prepare(clean_raw_frame)``
    1. a scratch SQLite database is created in a fresh directory of the system
       temp directory, outside the repository, with the ORM schema;
    2. the clean frame is written in the source CSV format
       (``corpus.write_raw_csv``) and uploaded with ``run_cold_run_upload`` and
       ``persist_db`` (as ADR-016 A.1 and RR-2 did, with RR-2's constant-score
       LSTM stand-in). So ``raw_readings`` are written by the production
       persistence, the inventory refresh declares and classifies the channels,
       and the upload trigger of PR-6 runs ``run_site_detectors`` as in
       production (``SITE_INVENTORY_ENABLED`` / ``SITE_DETECTORS_ENABLED`` are
       forced on for that call, whatever the caller's environment says);
    3. ``calibrate_site_detectors`` (PR-5) is called with ``clean_weeks`` = the
       13 calibration weeks of ``weeks.py`` as ``(start, end)`` spans. Every
       ``site_detectors`` row that holds params must then carry exactly those
       weeks (``calibrated_from``/``calibrated_to``/``clean_weeks_used``), or
       ``prepare`` raises: the calibration is frozen from here on.
    4. As information only: how many clean weeks ``select_clean_weeks`` itself
       finds per bound channel, and how many of the 25 listed weeks they overlap.

``alerts(raw_frame)``
    1. the scratch ``raw_readings`` are brought to ``raw_frame`` by **row
       replacement**: only the rows whose values differ from the rows stored
       now are written again, through the production read and persistence
       functions (``cold_run_upload._read_chunks`` with the CSV properties the
       upload detected on the clean file, ``parse_raw_rows``,
       ``persist_readings_chunk`` with ``raw_df``; ``df=None``, so
       ``sensor_readings`` are not touched: no site detector reads them). A
       variant's rows are thus restored before the next variant's are written.
       ``test_row_replacement_equals_full_reupload`` shows that this gives the
       same ``raw_readings`` rows (timestamps, source, every reading value) as
       a full re-upload of the frame, and the same alerts. One difference is
       known and shown by that test: a full re-upload re-scores the file and
       stores the upload's own scoring tags (``anomaly_columns``,
       ``anomaly_detectors``, ``UPLOAD_SCORE_KEYS``) in ``data``; row
       replacement does not score, so a replaced row carries none. No site
       detector reads these keys (``site_detection_data.load_channel_frame``
       reads only the requested channel keys);
    2. the inventory is not refreshed again and the detectors are not
       recalibrated: both stay as ``prepare`` left them (a full re-upload
       would refresh the inventory and, through the upload trigger,
       recalibrate on the faulty data);
    3. the scope's ``site_detector_episodes`` are deleted;
    4. ``run_site_detectors`` runs over the whole frame with
       ``calibrate=False`` (all registered detector kinds, as production;
       ``raise_on_error=True`` so a failing detector is an error here, not a
       silent recall of 0);
    5. one ``Alert(channel, detected_ts, detector_id)`` per
       ``site_detector_episodes`` row of ``detector_ids``, whatever its mode;
       with ``alert_on=ALERT_ON_LISTED_CHANNELS`` (PR-13, pair checks) one
       such alert per channel the row's ``channels`` list names instead.
       Beside these, ``last_spans`` keeps each row's span, in the order of
       ``last_episodes``: (detector_id, channel, channels, onset, detected,
       end, ongoing), ``end`` being the frame's last timestamp for a row left
       ongoing or without ``end_ts`` (ADR-101 section 11.12.10, D68).

With ``stored_config`` (ADR-090 sections 9.3 and 9.4), the upload runs without
the row, as in every product-harness run before; ``prepare`` then adds one
``operational_config`` row holding a deep copy of that document for the scratch
scope and commits it, after the upload and before the frozen calibration. So
the calibration on the 13 explicit weeks, every ``alerts()`` run and the rest
weeks see the season map, and the upload trigger's own calibration cannot be
kept in place of the explicit one. Without ``stored_config`` ``prepare`` is
unchanged.

``close()`` (or leaving the ``with`` block) deletes the scratch directory with
the database and every temporary CSV.

Nothing returned or reported holds a reading value: ``bindings()`` reports
states, ``min_hours``, the tolerance as a multiple of the noise floor and the
number of dwell values only.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import datetime as dt
import logging
import os
import shutil
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services import cold_run_upload as upload_mod
from src.api.services import csv_persist as persist_mod
from src.api.services import site_detection_data as data_mod
from src.api.services import site_detection_runner as runner_mod
from src.db.models import Base, OperationalConfig, RawReading, SiteChannel, SiteDetector, SiteDetectorEpisode
from src.vendors import csv_adapter as adapter_mod
from tests.research.injection.corpus import timestamp_column, timestamps, write_raw_csv
from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import (
    CLEAN_WEEKS,
    CLEAN_WEEKS_CALIBRATION,
    week_of,
    week_start,
)

REPO_ROOT = Path(__file__).resolve().parents[3]

TENANT_ID = "research_pr12_product"
GREENHOUSE_ID = "gh_research_pr12_product"
STUCK_DETECTOR_ID = "stuck_tolerant"
UPLOAD_CHUNK_SIZE = 5000
# select_clean_weeks is asked for every clean week it can find (information only).
_SELECTOR_MAX_WEEKS = 10_000

# Params keys of a site_detectors row that may be reported: settings, never a
# reading value (noise_floor, tolerance, dwell_values, quantiles are values).
_REPORTABLE_PARAMS = (
    "usable", "min_hours", "tolerance_factor", "min_samples", "weeks", "reason",
    # pair checks (PR-13): the calibrated rule (window, k, share)
    "window_minutes", "k", "share",
)
# Columns of a site_channels row that may be reported: descriptors, never metrics.
_CHANNEL_FIELDS = ("channel_key", "role", "quantity", "unit", "location", "status", "status_reason")
# How an episode becomes alerts: on its ``channel`` only (PR-12), or on every
# channel its ``channels`` list names (PR-13: a pair check cannot say which
# probe is wrong, ADR-030 §7, so the episode flags each of them).
ALERT_ON_EPISODE_CHANNEL = "episode_channel"
ALERT_ON_LISTED_CHANNELS = "listed_channels"
# Keys the upload's own scoring adds to raw_readings.data (csv_persist._build_raw_data_dict).
UPLOAD_SCORE_KEYS: frozenset[str] = frozenset({"anomaly_columns", "anomaly_detectors"})


def reading_values(rows: Sequence[tuple[dt.datetime, str | None, dict]]) -> list[tuple]:
    """``raw_rows()`` without the upload's scoring tags: timestamp, source, reading values."""
    return [(t, s, {k: v for k, v in d.items() if k not in UPLOAD_SCORE_KEYS}) for t, s, d in rows]


def week_span(k: int) -> tuple[dt.datetime, dt.datetime]:
    """``[week_start(k), week_start(k + 1))`` as aware UTC datetimes."""
    return week_start(k).to_pydatetime(), week_start(k + 1).to_pydatetime()


CALIBRATION_SPANS: tuple[tuple[dt.datetime, dt.datetime], ...] = tuple(
    week_span(k) for k in CLEAN_WEEKS_CALIBRATION
)


def _utc(ts: Any) -> dt.datetime:
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.to_pydatetime()


@contextlib.contextmanager
def _env(**values: str) -> Iterator[None]:
    old = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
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


def _differing_rows(stored: pd.DataFrame, target: pd.DataFrame) -> np.ndarray:
    """Positions of the rows of ``target`` whose data differs from ``stored`` (NaN == NaN)."""
    if list(stored.columns) != list(target.columns) or len(stored) != len(target):
        raise ValueError("row replacement needs the same columns and rows as the stored frame")
    if not timestamps(stored).reset_index(drop=True).equals(timestamps(target).reset_index(drop=True)):
        raise ValueError("row replacement needs the same timestamps as the stored frame")
    ts_col = timestamp_column(target)
    cols = [c for c in target.columns if c != ts_col]
    a = stored[cols].to_numpy(dtype="float64")
    b = target[cols].to_numpy(dtype="float64")
    same = (a == b) | (np.isnan(a) & np.isnan(b))
    return np.flatnonzero(~same.all(axis=1))


class SiteRunDetector:
    """``run_site_detectors`` on a scratch database written by the upload path."""

    def __init__(
        self,
        detector_ids: Sequence[str] = (STUCK_DETECTOR_ID,),
        *,
        alert_on: str = ALERT_ON_EPISODE_CHANNEL,
        stored_config: Mapping[str, Any] | None = None,
    ) -> None:
        self.detector_ids = tuple(detector_ids)
        if not self.detector_ids:
            raise ValueError("detector_ids must not be empty")
        if alert_on not in (ALERT_ON_EPISODE_CHANNEL, ALERT_ON_LISTED_CHANNELS):
            raise ValueError(f"alert_on must be {ALERT_ON_EPISODE_CHANNEL!r} or {ALERT_ON_LISTED_CHANNELS!r}")
        self.alert_on = alert_on
        # The operational config document prepare stores after the upload and before the frozen
        # calibration, so the upload trigger's calibration cannot be kept in place of the explicit
        # one (ADR-090 section 9.4); None: no row.
        self.stored_config = stored_config
        # (detector_id, channel, channels, detected_ts) per episode row of the last alerts() call.
        self.last_episodes: list[tuple[str, str, tuple[str, ...], pd.Timestamp]] = []
        # (detector_id, channel, channels, onset, detected, end, ongoing) per row, same order (D68).
        self.last_spans: list[tuple[str, str, tuple[str, ...], pd.Timestamp, pd.Timestamp, pd.Timestamp, bool]] = []
        self.name = "site_run:" + "+".join(self.detector_ids)
        self.scratch_dir: Path | None = None
        self.last_episode_rows = 0
        self.rows_replaced_last = 0
        self.selector: dict[str, dict[str, Any]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._engine = None
        self._sessions: async_sessionmaker | None = None
        self._stored: pd.DataFrame | None = None
        self._csv_props: dict[str, Any] | None = None
        self._span: tuple[dt.datetime, dt.datetime] | None = None

    # -- lifecycle ---------------------------------------------------------

    def __enter__(self) -> "SiteRunDetector":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def db_path(self) -> Path | None:
        return None if self.scratch_dir is None else self.scratch_dir / "scratch.sqlite"

    def _open(self) -> None:
        if self.scratch_dir is not None:
            return
        path = Path(tempfile.mkdtemp(prefix="pr12_scratch_")).resolve()
        if path.is_relative_to(REPO_ROOT):
            shutil.rmtree(path, ignore_errors=True)
            raise RuntimeError(f"scratch directory {path} would lie inside the repository")
        self.scratch_dir = path
        self._loop = asyncio.new_event_loop()
        self._engine = create_async_engine(f"sqlite+aiosqlite:///{self.db_path}")
        self._sessions = async_sessionmaker(bind=self._engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with self._engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        self._run(create())

    def close(self) -> None:
        """Dispose the engine and delete the scratch directory (database and CSVs)."""
        try:
            if self._engine is not None and self._loop is not None:
                self._loop.run_until_complete(self._engine.dispose())
        finally:
            if self._loop is not None:
                self._loop.close()
            if self.scratch_dir is not None:
                shutil.rmtree(self.scratch_dir, ignore_errors=True)
            self._loop = self._engine = self._sessions = None
            self.scratch_dir = None
            self._stored = None

    def _run(self, coro):
        assert self._loop is not None
        return self._loop.run_until_complete(coro)

    def _require_prepared(self) -> None:
        if self._stored is None:
            raise RuntimeError("call prepare(clean_raw_frame) first")

    def _temp_csv(self, frame: pd.DataFrame, stem: str) -> Path:
        assert self.scratch_dir is not None
        return write_raw_csv(frame, self.scratch_dir / f"{stem}.csv")

    # -- upload ------------------------------------------------------------

    async def _upload(self, db: AsyncSession, path: Path) -> dict[str, Any]:
        adapter = adapter_mod.CSVAdapter({"filepath": str(path)})
        adapter.connect()
        try:
            from tests.api.test_fixture_a_stuck_contract import _mock_detector

            await upload_mod.run_cold_run_upload(
                tmp_path=str(path),
                adapter=adapter,
                detector=_mock_detector(),
                tenant_id=TENANT_ID,
                greenhouse_id=GREENHOUSE_ID,
                chunk_size=UPLOAD_CHUNK_SIZE,
                persist_db=db,
            )
            await db.commit()
            return dict(adapter._csv_props)
        finally:
            adapter.disconnect()

    def reupload(self, raw_frame: pd.DataFrame, *, site_detectors: bool = False) -> None:
        """Full re-upload of ``raw_frame`` over the scratch rows (the alternative to row replacement).

        With ``site_detectors=False`` the upload trigger is switched off, so it
        cannot recalibrate on the given data. Not used by ``alerts``.
        """
        self._require_prepared()
        path = self._temp_csv(raw_frame, "reupload")

        async def go() -> None:
            async with self._sessions() as db:
                await self._upload(db, path)

        flag = "true" if site_detectors else "false"
        try:
            with _quiet(), _env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED=flag):
                self._run(go())
        finally:
            path.unlink(missing_ok=True)
        self._stored = raw_frame.copy()

    def replace_rows(self, raw_frame: pd.DataFrame) -> int:
        """Write again only the rows of ``raw_frame`` that differ from the stored ones."""
        self._require_prepared()
        idx = _differing_rows(self._stored, raw_frame)
        self.rows_replaced_last = int(idx.size)
        if idx.size == 0:
            return 0
        path = self._temp_csv(raw_frame.iloc[idx], "replace")

        async def go() -> None:
            async with self._sessions() as db:
                for chunk in upload_mod._read_chunks(str(path), UPLOAD_CHUNK_SIZE, self._csv_props):
                    if chunk.empty:
                        continue
                    raw_df, _ = adapter_mod.parse_raw_rows(chunk)
                    if raw_df.empty:
                        continue
                    await persist_mod.persist_readings_chunk(
                        db=db,
                        tenant_id=TENANT_ID,
                        greenhouse_id=GREENHOUSE_ID,
                        df=None,
                        raw_df=raw_df,
                    )
                    await db.commit()

        try:
            with _quiet():
                self._run(go())
        finally:
            path.unlink(missing_ok=True)
        self._stored = raw_frame.copy()
        return int(idx.size)

    # -- prepare -----------------------------------------------------------

    def prepare(self, clean_raw_frame: pd.DataFrame) -> None:
        """Upload the clean frame, calibrate on the 13 calibration weeks, freeze (module docstring)."""
        self._open()
        ts = timestamps(clean_raw_frame)
        self._span = (_utc(ts.min()), _utc(ts.max()))
        path = self._temp_csv(clean_raw_frame, "clean")

        async def go() -> None:
            async with self._sessions() as db:
                self._csv_props = await self._upload(db, path)
            if self.stored_config is not None:
                async with self._sessions() as db:
                    db.add(OperationalConfig(
                        tenant_id=TENANT_ID,
                        greenhouse_id=GREENHOUSE_ID,
                        config_json=copy.deepcopy(dict(self.stored_config)),
                    ))
                    await db.commit()
            async with self._sessions() as db:
                await runner_mod.calibrate_site_detectors(
                    db,
                    tenant_id=TENANT_ID,
                    greenhouse_id=GREENHOUSE_ID,
                    until=self._span[1],
                    clean_weeks=list(CALIBRATION_SPANS),
                    raise_on_error=True,
                )
                await db.commit()

        try:
            with _quiet(), _env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED="true"):
                self._run(go())
        finally:
            path.unlink(missing_ok=True)
        self._stored = clean_raw_frame.copy()
        self._check_frozen_calibration()
        self.selector = self._selector_info()

    def _check_frozen_calibration(self) -> None:
        expected_from = min(s for s, _ in CALIBRATION_SPANS)
        expected_to = max(e for _, e in CALIBRATION_SPANS)
        for row in self.detector_rows():
            if row["params"] is None:
                continue
            got = (row["calibrated_from"], row["calibrated_to"], row["clean_weeks_used"])
            if got != (expected_from, expected_to, len(CALIBRATION_SPANS)):
                raise RuntimeError(
                    f"{row['detector_id']}/{row['binding_key']} is not calibrated on the "
                    f"{len(CALIBRATION_SPANS)} calibration weeks: from/to/used = {got}"
                )

    # -- reading the scratch database --------------------------------------

    def detector_rows(self, detector_id: str | None = None) -> list[dict[str, Any]]:
        """The scope's ``site_detectors`` rows as plain dicts (full params: not for reports)."""

        async def go() -> list[dict[str, Any]]:
            stmt = select(SiteDetector).where(
                SiteDetector.tenant_id == TENANT_ID, SiteDetector.greenhouse_id == GREENHOUSE_ID
            )
            if detector_id is not None:
                stmt = stmt.where(SiteDetector.detector_id == detector_id)
            async with self._sessions() as db:
                rows = (await db.execute(stmt.order_by(SiteDetector.detector_id, SiteDetector.binding_key))).scalars()
                return [
                    {
                        "detector_id": r.detector_id,
                        "binding_key": r.binding_key,
                        "channels": list(r.channels) if r.channels else [],
                        "state": r.state,
                        "state_reason": r.state_reason,
                        "params": r.params,
                        "calibrated_from": None if r.calibrated_from is None else _utc(r.calibrated_from),
                        "calibrated_to": None if r.calibrated_to is None else _utc(r.calibrated_to),
                        "clean_weeks_used": r.clean_weeks_used,
                    }
                    for r in rows
                ]

        return self._run(go())

    def bound_channels(self, detector_id: str = STUCK_DETECTOR_ID) -> list[str]:
        """Channels of the detector's bound ``site_detectors`` rows (an inactive row has none)."""
        out: dict[str, None] = {}
        for row in self.detector_rows(detector_id):
            for c in row["channels"]:
                out[str(c)] = None
        return list(out)

    def bindings(self) -> list[dict[str, Any]]:
        """Bindings of ``detector_ids`` for a report: state and settings, no reading value."""
        out = []
        for row in self.detector_rows():
            if row["detector_id"] not in self.detector_ids:
                continue
            params = row["params"] if isinstance(row["params"], dict) else {}
            reported = {k: params[k] for k in _REPORTABLE_PARAMS if k in params}
            if "dwell_values" in params:
                reported["dwell_values_count"] = len(params["dwell_values"])
            out.append(
                {
                    "detector_id": row["detector_id"],
                    "binding_key": row["binding_key"],
                    "channels": row["channels"],
                    "state": row["state"],
                    "state_reason": row["state_reason"],
                    "clean_weeks_used": row["clean_weeks_used"],
                    "calibrated_weeks": None
                    if row["calibrated_from"] is None
                    else [week_of(pd.Timestamp(row["calibrated_from"])),
                          week_of(pd.Timestamp(row["calibrated_to"])) - 1],
                    "params": reported,
                }
            )
        return out

    def channel_rows(self) -> list[dict[str, Any]]:
        """The scope's ``site_channels`` rows: descriptors only (no ``metrics``, no reading value)."""

        async def go() -> list[dict[str, Any]]:
            stmt = (
                select(SiteChannel)
                .where(SiteChannel.tenant_id == TENANT_ID, SiteChannel.greenhouse_id == GREENHOUSE_ID)
                .order_by(SiteChannel.channel_key)
            )
            async with self._sessions() as db:
                rows = (await db.execute(stmt)).scalars()
                return [{f: getattr(r, f) for f in _CHANNEL_FIELDS} for r in rows]

        return self._run(go())

    def raw_rows(self) -> list[tuple[dt.datetime, str | None, dict]]:
        """The scope's ``raw_readings`` as (timestamp, source, data), in timestamp order."""

        async def go():
            stmt = (
                select(RawReading.timestamp, RawReading.source, RawReading.data)
                .where(RawReading.tenant_id == TENANT_ID, RawReading.greenhouse_id == GREENHOUSE_ID)
                .order_by(RawReading.timestamp)
            )
            async with self._sessions() as db:
                return [(_utc(t), s, dict(d or {})) for t, s, d in (await db.execute(stmt)).all()]

        return self._run(go())

    def _selector_info(self) -> dict[str, dict[str, Any]]:
        """Per bound channel of the detectors: weeks ``select_clean_weeks`` finds (information)."""
        listed = {k: week_span(k) for k in CLEAN_WEEKS}
        channels: dict[str, None] = {}
        for did in self.detector_ids:
            for c in self.bound_channels(did):
                channels[c] = None

        async def go() -> dict[str, dict[str, Any]]:
            out: dict[str, dict[str, Any]] = {}
            async with self._sessions() as db:
                for channel in channels:
                    weeks = await data_mod.select_clean_weeks(
                        db,
                        tenant_id=TENANT_ID,
                        greenhouse_id=GREENHOUSE_ID,
                        channel_keys=[channel],
                        until=self._span[1],
                        max_weeks=_SELECTOR_MAX_WEEKS,
                    )
                    weeks = [(_utc(a), _utc(b)) for a, b in weeks]
                    overlapped = sorted(
                        k for k, (ls, le) in listed.items() if any(ws < le and ls < we for ws, we in weeks)
                    )
                    out[channel] = {
                        "selector_clean_weeks": len(weeks),
                        "listed_weeks_overlapped": len(overlapped),
                        "listed_weeks_overlapped_ids": overlapped,
                    }
            return out

        return self._run(go())

    # -- Detector protocol -------------------------------------------------

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        """Episodes of ``detector_ids`` written by ``run_site_detectors`` on ``raw_frame``."""
        self._require_prepared()
        self.replace_rows(raw_frame)
        ts = timestamps(raw_frame)
        span_start, span_end = _utc(ts.min()), _utc(ts.max())

        async def go() -> list[Alert]:
            async with self._sessions() as db:
                await db.execute(
                    delete(SiteDetectorEpisode).where(
                        SiteDetectorEpisode.tenant_id == TENANT_ID,
                        SiteDetectorEpisode.greenhouse_id == GREENHOUSE_ID,
                    )
                )
                await db.commit()
                await runner_mod.run_site_detectors(
                    db,
                    tenant_id=TENANT_ID,
                    greenhouse_id=GREENHOUSE_ID,
                    span_start=span_start,
                    span_end=span_end,
                    trigger="upload",
                    calibrate=False,
                    raise_on_error=True,
                )
                await db.commit()
                full_rows = (
                    await db.execute(
                        select(
                            SiteDetectorEpisode.detector_id,
                            SiteDetectorEpisode.channel,
                            SiteDetectorEpisode.detected_ts,
                            SiteDetectorEpisode.channels,
                            SiteDetectorEpisode.onset_ts,
                            SiteDetectorEpisode.end_ts,
                            SiteDetectorEpisode.is_ongoing,
                        )
                        .where(
                            SiteDetectorEpisode.tenant_id == TENANT_ID,
                            SiteDetectorEpisode.greenhouse_id == GREENHOUSE_ID,
                            SiteDetectorEpisode.detector_id.in_(self.detector_ids),
                        )
                        .order_by(SiteDetectorEpisode.detected_ts, SiteDetectorEpisode.channel)
                    )
                ).all()
            rows = [tuple(r[:4]) for r in full_rows]
            self.last_episode_rows = len(rows)
            self.last_episodes = [
                (str(did), str(ch), tuple(str(c) for c in (chs or [ch])), pd.Timestamp(_utc(det)))
                for did, ch, det, chs in rows
            ]
            frame_end = pd.Timestamp(span_end)
            self.last_spans = [
                (*episode[:3], pd.Timestamp(_utc(onset)), episode[3],
                 frame_end if (ongoing or end is None) else pd.Timestamp(_utc(end)), bool(ongoing))
                for episode, (_did, _ch, _det, _chs, onset, end, ongoing) in zip(self.last_episodes, full_rows)
            ]
            out: list[Alert] = []
            for did, ch, chs, det in self.last_episodes:
                targets = chs if self.alert_on == ALERT_ON_LISTED_CHANNELS else (ch,)
                out.extend(Alert(channel=c, timestamp=det, detector=did) for c in targets)
            return out

        with _quiet():
            return self._run(go())
