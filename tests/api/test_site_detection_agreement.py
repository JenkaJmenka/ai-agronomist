"""Upload and timer runs of the site detectors agree (ADR-030 §0 principles 1-2, §3; PR-14).

One simulated site, built here and shared with ``test_site_detection_invariance.py``:
5-minute rows for six clean weeks plus one fault week, stored as ``raw_readings``
through the production persistence (``persist_readings_chunk``), classified by
the production inventory (``refresh_site_inventory``) and scored by the real
registry (``stuck_tolerant`` and the three pair checks) through the real
``run_site_detectors`` / ``run_timer_once``. Nothing here is a fake detector.

Channels (keys are what ``declare_interim`` maps them by; no test selects a
detector by key):

- ``temperature``          indoor air temperature        (indoor_sensor / air_temperature)
- ``humidity``             indoor relative humidity      (indoor_sensor / relative_humidity)
- ``measured_plant_temp``  canopy temperature            (indoor_sensor / canopy_temperature)
- ``measured_hd``          humidity deficit, measured with its own error, not computed
                           from the two probes above     (indoor_sensor / humidity_deficit)
- ``t_outdoor``            outdoor temperature           (exogenous_weather / air_temperature)
- ``zq_probe_17``          a key no table knows          (unclassified)
- ``co2``                  only in the sites that ask for it (indoor_sensor / co2)

Faults, all in the fault week (week 6):

- ``humidity`` frozen with a small jitter for 8 h (day 1, 02:00-10:00);
- ``measured_plant_temp`` 3 °C above its usual offset to air for 6 h (day 2, 01:00-07:00);
- ``zq_probe_17`` frozen to one exact value from day 1 00:00 to the end.

Every fault is shorter than the 12 h detection lookback, so a timer run that
starts inside a fault still sees its onset (ADR-030 §3.1 frame
``[span_start - lookback, span_end]``).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import functools
import logging
import math
import os
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence
from unittest import mock

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services import site_detection_timer as timer_mod
from src.api.services.csv_persist import persist_readings_chunk
from src.api.services.site_detection_runner import run_site_detectors
from src.api.services.site_inventory import refresh_site_inventory
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    SiteChannel,
    SiteDetector,
    SiteDetectorEpisode,
    SiteDetectorEvent,
)
from src.models.psychrometric_validator import calculate_humidity_deficit

UTC = dt.timezone.utc
TENANT = "t_pr14"
GH = "gh_pr14"

STEP = dt.timedelta(minutes=5)
DAY = dt.timedelta(days=1)
HOUR = dt.timedelta(hours=1)
WEEK = dt.timedelta(days=7)
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday, 00:00 UTC
CLEAN_WEEKS = 6
FAULT_WEEK_START = W0 + CLEAN_WEEKS * WEEK  # week 6
END = FAULT_WEEK_START + WEEK  # exclusive

KEY_T = "temperature"
KEY_RH = "humidity"
KEY_CANOPY = "measured_plant_temp"
KEY_HD = "measured_hd"
KEY_OUT = "t_outdoor"
KEY_UNKNOWN = "zq_probe_17"
KEY_CO2 = "co2"
ALL_KEYS = (KEY_T, KEY_RH, KEY_CANOPY, KEY_HD, KEY_OUT, KEY_UNKNOWN)

RH_FREEZE = (FAULT_WEEK_START + DAY + 2 * HOUR, FAULT_WEEK_START + DAY + 10 * HOUR)
CANOPY_OFFSET = (FAULT_WEEK_START + 2 * DAY + 1 * HOUR, FAULT_WEEK_START + 2 * DAY + 7 * HOUR)
UNKNOWN_FREEZE_FROM = FAULT_WEEK_START + DAY

STUCK = "stuck_tolerant"
PSYCHRO = "pair_psychrometric"
AIR_CANOPY = "pair_air_canopy"
REDUNDANT = "pair_redundant"
NEW_DETECTOR_IDS = (STUCK, PSYCHRO, AIR_CANOPY, REDUNDANT)


# --------------------------------------------------------------------------- #
# the simulated site
# --------------------------------------------------------------------------- #


def _ar1(rng: np.random.Generator, n: int, std: float, tau_minutes: float) -> np.ndarray:
    """Stationary AR(1) at the 5-minute step: slow weather-like wander."""
    phi = math.exp(-5.0 / tau_minutes)
    innov = rng.normal(0.0, std * math.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal(0.0, std)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + innov[i]
    return out


def build_site_frame(*, with_co2: bool = False, seed: int = 20261210) -> pd.DataFrame:
    """The simulated site: one row per 5 minutes from W0 to END, one column per channel key."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range(W0, END, freq="5min", inclusive="left", tz="UTC")
    n = len(ts)
    hours = (ts - pd.Timestamp(W0)).total_seconds().to_numpy() / 3600.0
    diurnal = np.sin(2.0 * math.pi * (hours - 9.0) / 24.0)

    t_true = 20.0 + 4.0 * diurnal + _ar1(rng, n, 1.0, 360.0)
    rh_true = np.clip(70.0 - 10.0 * diurnal + _ar1(rng, n, 4.0, 360.0), 40.0, 95.0)

    t_meas = t_true + rng.normal(0.0, 0.1, n)
    rh_meas = rh_true + rng.normal(0.0, 0.5, n)
    hd_true = np.array([calculate_humidity_deficit(float(a), float(b)) for a, b in zip(t_true, rh_true)])
    hd_meas = hd_true + rng.normal(0.0, 0.3, n)
    canopy = t_true - 1.0 + 0.8 * diurnal + rng.normal(0.0, 0.15, n)
    outdoor = 8.0 + 6.0 * diurnal + _ar1(rng, n, 2.0, 720.0) + rng.normal(0.0, 0.2, n)
    unknown = 50.0 + np.cumsum(rng.normal(0.0, 0.3, n)) * 0.1 + rng.normal(0.0, 0.5, n)

    # Faults (fault week only).
    idx = ts
    freeze = (idx >= RH_FREEZE[0]) & (idx < RH_FREEZE[1])
    frozen_at = float(rh_meas[np.flatnonzero(freeze)[0] - 1])
    rh_meas = np.where(freeze, frozen_at + rng.normal(0.0, 0.05, n), rh_meas)
    offset = (idx >= CANOPY_OFFSET[0]) & (idx < CANOPY_OFFSET[1])
    canopy = np.where(offset, canopy + 3.0, canopy)
    unknown_frozen = idx >= UNKNOWN_FREEZE_FROM
    unknown = np.where(unknown_frozen, 47.25, unknown)

    data = {
        KEY_T: np.round(t_meas, 2),
        KEY_RH: np.round(rh_meas, 2),
        KEY_CANOPY: np.round(canopy, 2),
        KEY_HD: np.round(hd_meas, 3),
        KEY_OUT: np.round(outdoor, 2),
        KEY_UNKNOWN: np.round(unknown, 2),
    }
    if with_co2:
        data[KEY_CO2] = np.round(600.0 + 150.0 * diurnal + _ar1(rng, n, 40.0, 240.0) + rng.normal(0.0, 8.0, n), 1)
    frame = pd.DataFrame(data, index=ts)
    frame.index.name = "timestamp"
    return frame


@functools.lru_cache(maxsize=4)
def _cached_frame(with_co2: bool) -> pd.DataFrame:
    return build_site_frame(with_co2=with_co2)


def site_frame(*, with_co2: bool = False, drop: Sequence[str] = ()) -> pd.DataFrame:
    """A copy of the simulated site, without the channels named in ``drop``."""
    return _cached_frame(with_co2).drop(columns=list(drop)).copy()


# --------------------------------------------------------------------------- #
# one database per site
# --------------------------------------------------------------------------- #


class SiteDb:
    """An in-memory database holding one site; ``factory`` opens sessions on it."""

    def __init__(self) -> None:
        self.engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        self.factory = async_sessionmaker(bind=self.engine, class_=AsyncSession, expire_on_commit=False)

    async def __aenter__(self) -> "SiteDb":
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.engine.dispose()


def _raw_df(frame: pd.DataFrame) -> pd.DataFrame:
    """The raw chunk ``persist_readings_chunk`` takes: timestamp, source and channel columns."""
    out = frame.reset_index()
    out["timestamp"] = [t.to_pydatetime() for t in out["timestamp"]]
    out["source"] = "csv"
    return out


async def persist_rows(db: AsyncSession, frame: pd.DataFrame, *, chunk_rows: int = 2016) -> None:
    """Store ``frame`` as raw_readings rows through the production persistence, then commit."""
    for start in range(0, len(frame), chunk_rows):
        part = frame.iloc[start : start + chunk_rows]
        await persist_readings_chunk(
            db=db, tenant_id=TENANT, greenhouse_id=GH, df=None, raw_df=_raw_df(part)
        )
    await db.commit()


def span_of(frame: pd.DataFrame) -> tuple[dt.datetime, dt.datetime]:
    return frame.index.min().to_pydatetime(), frame.index.max().to_pydatetime()


async def refresh_inventory(
    db: AsyncSession,
    span: tuple[dt.datetime, dt.datetime],
    *,
    trigger: str = "upload",
    imputed: Sequence[str] = (),
) -> None:
    await refresh_site_inventory(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=span[0],
        span_end=span[1],
        trigger=trigger,
        imputed_channels=list(imputed),
        raise_on_error=True,
    )
    await db.commit()


async def upload(
    db: AsyncSession,
    frame: pd.DataFrame,
    *,
    imputed: Sequence[str] = (),
    raise_on_error: bool = True,
) -> int:
    """What a persisted upload does for the site detectors: store, refresh inventory, run (trigger 'upload')."""
    await persist_rows(db, frame)
    span = span_of(frame)
    await refresh_inventory(db, span, imputed=imputed)
    written = await run_site_detectors(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=span[0],
        span_end=span[1],
        trigger="upload",
        raise_on_error=raise_on_error,
    )
    await db.commit()
    return written


async def build_uploaded_site(frame: pd.DataFrame, **kw: Any) -> SiteDb:
    """A fresh database with ``frame`` uploaded once. The caller closes it."""
    site = SiteDb()
    await site.__aenter__()
    async with site.factory() as db:
        await upload(db, frame, **kw)
    return site


# --------------------------------------------------------------------------- #
# reading the results
# --------------------------------------------------------------------------- #


def _utc(ts: Any) -> dt.datetime | None:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


@dataclass(frozen=True)
class EpisodeRow:
    id: str
    detector_id: str
    binding_key: str
    channel: str
    onset: dt.datetime
    end: dt.datetime | None
    ongoing: bool
    mode: str
    trigger: str
    evidence: Any

    @property
    def key(self) -> tuple[str, str, str, dt.datetime]:
        return (self.detector_id, self.binding_key, self.channel, self.onset)


async def episodes(db: AsyncSession) -> list[EpisodeRow]:
    rows = (
        await db.execute(
            select(SiteDetectorEpisode).where(
                SiteDetectorEpisode.tenant_id == TENANT, SiteDetectorEpisode.greenhouse_id == GH
            )
        )
    ).scalars().all()
    return sorted(
        (
            EpisodeRow(
                id=r.id,
                detector_id=r.detector_id,
                binding_key=r.binding_key,
                channel=r.channel,
                onset=_utc(r.onset_ts),
                end=_utc(r.end_ts),
                ongoing=bool(r.is_ongoing),
                mode=r.mode,
                trigger=r.trigger,
                evidence=r.evidence,
            )
            for r in rows
        ),
        key=lambda e: (e.detector_id, e.binding_key, e.onset),
    )


async def detector_states(db: AsyncSession) -> dict[tuple[str, str], SiteDetector]:
    rows = (
        await db.execute(
            select(SiteDetector).where(SiteDetector.tenant_id == TENANT, SiteDetector.greenhouse_id == GH)
        )
    ).scalars().all()
    return {(r.detector_id, r.binding_key): r for r in rows}


async def channel_inventory(db: AsyncSession) -> dict[str, tuple[str, str | None, str]]:
    rows = (
        await db.execute(
            select(SiteChannel).where(SiteChannel.tenant_id == TENANT, SiteChannel.greenhouse_id == GH)
        )
    ).scalars().all()
    return {r.channel_key: (r.role, r.quantity, r.status) for r in rows}


async def count(db: AsyncSession, model: Any) -> int:
    return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


def in_window(ts: dt.datetime, window: tuple[dt.datetime, dt.datetime], slack: dt.timedelta) -> bool:
    return window[0] - slack <= ts <= window[1] + slack


def row_state(rows: Sequence[EpisodeRow]) -> list[tuple[Any, ...]]:
    """Everything a rerun must leave alone: id, key, end, ongoing, mode, trigger and evidence."""
    return [(e.id, e.key, e.end, e.ongoing, e.mode, e.trigger, e.evidence) for e in rows]


async def stored_params(db: AsyncSession) -> dict[tuple[str, str], Any]:
    return {k: s.params for k, s in (await detector_states(db)).items() if s.params is not None}


def assert_faults_detected(rows: Sequence[EpisodeRow]) -> None:
    """The fixture is not vacuous: both injected sensor faults are found."""
    slack = 2 * HOUR
    assert any(
        e.detector_id == STUCK and e.channel == KEY_RH and in_window(e.onset, RH_FREEZE, slack) for e in rows
    ), "the 8 h humidity freeze was not detected by stuck_tolerant"
    assert any(
        e.detector_id == AIR_CANOPY and in_window(e.onset, CANOPY_OFFSET, slack) for e in rows
    ), "the 6 h canopy offset was not detected by pair_air_canopy"


def assert_no_overlapping_episodes(rows: Sequence[EpisodeRow]) -> None:
    """One fault is one row: no two episodes of one binding overlap in time.

    The unique key already forbids an equal onset; a re-detection that found the
    same fault with a different onset would show up here as an overlap.
    """
    by_binding: dict[tuple[str, str], list[EpisodeRow]] = {}
    for e in rows:
        by_binding.setdefault((e.detector_id, e.binding_key), []).append(e)
    for binding, eps in by_binding.items():
        eps = sorted(eps, key=lambda e: e.onset)
        for a, b in zip(eps, eps[1:]):
            a_end = a.end if (a.end is not None and not a.ongoing) else dt.datetime.max.replace(tzinfo=UTC)
            assert b.onset > a_end, f"{binding}: episode at {b.onset} overlaps the one at {a.onset}"


# Timer increments: the first holds the six clean weeks and ends inside the
# humidity freeze, the next ones split the fault week at irregular points, two
# of them inside a fault (an ongoing episode must be extended, not duplicated).
#
# Why the first increment ends inside the fault week and not at its Monday:
# calibration uses the complete UTC weeks before ``span_end`` and keeps its
# params until 4 more clean weeks exist (ADR-030 §5). A tick whose newest row
# is Sunday 23:55 of week 5 calibrates on weeks 0-4 only, the upload of the
# same rows on weeks 0-5, and the episodes then differ because the params do
# (measured: 3 vs 24 episodes, humidity onset 01:40 vs 01:25). Agreement is a
# claim about one detection path over equal state; the test asserts the params
# are equal before it compares episodes.
TIMER_CUTS = (
    FAULT_WEEK_START + DAY + 5 * HOUR,  # inside the humidity freeze
    FAULT_WEEK_START + 2 * DAY + 4 * HOUR,  # inside the canopy offset
    FAULT_WEEK_START + 3 * DAY,
    FAULT_WEEK_START + 4 * DAY + 13 * HOUR,
    FAULT_WEEK_START + 6 * DAY,
    END,
)


@pytest.fixture
def detectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


async def run_timer_over_increments(
    site: SiteDb, frame: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> list[list[EpisodeRow]]:
    """Store ``frame`` in the increments of ``TIMER_CUTS`` and tick the real timer after each.

    The inventory is refreshed once, after the first increment (what an
    upload does; the timer itself never refreshes it). The first tick passes
    ``now`` so the timer's new-scope window starts at the site's first row:
    the site is new to the timer and its whole history is one span. Returns
    the episodes after each tick.
    """
    monkeypatch.setattr(timer_mod, "AsyncSessionLocal", site.factory)
    after_tick: list[list[EpisodeRow]] = []
    prev = W0
    for i, cut in enumerate(TIMER_CUTS):
        part = frame[(frame.index >= prev) & (frame.index < cut)]
        assert len(part) > 0
        async with site.factory() as db:
            await persist_rows(db, part)
            if i == 0:
                await refresh_inventory(db, span_of(part))
        now = W0 + timer_mod.NEW_SCOPE_WINDOW if i == 0 else cut
        ran = await timer_mod.run_timer_once(now=now)
        assert ran == 1, f"tick {i}: the timer ran {ran} scopes, expected the one site"
        async with site.factory() as db:
            after_tick.append(await episodes(db))
        prev = cut
    return after_tick


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


async def test_upload_and_timer_give_same_episodes(detectors_enabled: None, monkeypatch: pytest.MonkeyPatch) -> None:
    frame = site_frame()
    uploaded = await build_uploaded_site(frame)
    try:
        async with uploaded.factory() as db:
            by_upload = await episodes(db)
            upload_params = await stored_params(db)
            upload_inventory = await channel_inventory(db)
    finally:
        await uploaded.__aexit__()

    async with SiteDb() as live:
        after_tick = await run_timer_over_increments(live, frame, monkeypatch)
        async with live.factory() as db:
            by_timer = await episodes(db)
            timer_params = await stored_params(db)
            timer_inventory = await channel_inventory(db)

    # Preconditions: the same inventory and the same calibration on both paths.
    assert timer_inventory == upload_inventory
    assert timer_params == upload_params and len(upload_params) >= 6
    assert_faults_detected(by_upload)
    assert {e.trigger for e in by_upload} == {"upload"}
    assert {e.trigger for e in by_timer} == {"timer"}

    upload_keys = {e.key for e in by_upload}
    # Onsets never move between ticks: each tick's episodes are upload episodes.
    for i, rows in enumerate(after_tick):
        assert {e.key for e in rows} <= upload_keys, f"tick {i} wrote an episode the upload did not"
    # An ongoing fault at a cut is extended by the next tick, never duplicated.
    assert any(e.ongoing for e in after_tick[0]), "the first tick should end inside the humidity freeze"

    assert {e.key for e in by_timer} == upload_keys
    assert len(by_timer) == len(by_upload)
    assert {e.key: (e.end, e.ongoing) for e in by_timer} == {e.key: (e.end, e.ongoing) for e in by_upload}


async def test_second_run_writes_nothing_new(detectors_enabled: None, monkeypatch: pytest.MonkeyPatch) -> None:
    frame = site_frame()
    span = span_of(frame)
    site = await build_uploaded_site(frame)
    try:
        async with site.factory() as db:
            first = await episodes(db)
            events_before = await count(db, SiteDetectorEvent)
        assert_faults_detected(first)

        # The same rows again, through both triggers.
        for trigger in ("upload", "timer"):
            async with site.factory() as db:
                await run_site_detectors(
                    db,
                    tenant_id=TENANT,
                    greenhouse_id=GH,
                    span_start=span[0],
                    span_end=span[1],
                    trigger=trigger,
                    raise_on_error=True,
                )
                await db.commit()
            async with site.factory() as db:
                again = await episodes(db)
                assert row_state(again) == row_state(first), f"a second run with trigger {trigger!r} changed rows"
                assert await count(db, SiteDetectorEpisode) == len(first)
                assert await count(db, SiteDetectorEvent) == events_before

        # The timer sees no row after evaluated_to: no scope is due.
        monkeypatch.setattr(timer_mod, "AsyncSessionLocal", site.factory)
        assert await timer_mod.run_timer_once(now=END) == 0
        async with site.factory() as db:
            assert row_state(await episodes(db)) == row_state(first)
    finally:
        await site.__aexit__()


async def test_out_of_order_upload_of_an_older_span_does_not_duplicate(detectors_enabled: None) -> None:
    frame = site_frame()
    site = await build_uploaded_site(frame)
    try:
        async with site.factory() as db:
            first = await episodes(db)
        assert_faults_detected(first)

        # Older spans uploaded after the newest rows: one starts inside the
        # humidity freeze (its onset lies in the lookback), one is a clean week
        # that already holds shadow episodes.
        older_spans = (
            (FAULT_WEEK_START + DAY + 6 * HOUR, FAULT_WEEK_START + 3 * DAY),
            (W0 + 3 * WEEK, W0 + 4 * WEEK),
        )
        for lo, hi in older_spans:
            part = frame[(frame.index >= lo) & (frame.index < hi)]
            async with site.factory() as db:
                await upload(db, part)
            async with site.factory() as db:
                again = await episodes(db)
            assert row_state(again) == row_state(first), f"re-upload of [{lo}, {hi}) changed episode rows"
            assert_no_overlapping_episodes(again)
    finally:
        await site.__aexit__()
