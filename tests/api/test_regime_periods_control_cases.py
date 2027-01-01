"""Regime periods on the production path: three control cases (ADR-107 D5-D9, D12; task RP-5).

Each case of ``regime_control_cases.py`` is stored on the production path:
the production weeks before the block as one upload (``raw_readings`` through
``persist_readings_chunk``, the channel inventory by ``refresh_site_inventory``,
``run_site_detectors(trigger="upload")``), then every later week as the
detection timer sees new rows (``persist_readings_chunk`` and
``run_site_detectors(trigger="timer")`` over that week; the timer never
refreshes the inventory). The real registry runs: every registered kind. A period is created or deleted only
through the API route (POST / DELETE ``/api/greenhouses/{id}/regime-periods``);
the route's own background pass (``run_regime_change_in_background``, RP-4)
applies it, on a session of the same database. Assertions read what is stored:
``site_detector_episodes``, ``anomaly_episodes`` and ``site_detectors``.

The uploaded site of a case is built once per module into an SQLite file and
copied for each test, so every test starts from the same stored state.

Why the block arrives week by week: one upload of the whole frame calibrates
on the newest complete weeks, which then include the unmarked block, and
``pair_air_canopy`` learned on them reports no episode in the block (measured
on the quiet case; reported in RP-5, not asserted here). Measured and kept by
the rule by onset (ADR-107 D6): the first night's ``pair_air_canopy`` episode
has its onset 15 minutes before the block's first day, so marking the block
does not remove it. Since rule MG1 (ADR-101 section 11.12) the nights of an
unmarked block read in one pass are one row with that onset, so the test of the
deleted period compares how far the pair rows reach into the block, not their
onsets.
"""

from __future__ import annotations

import datetime as dt
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import pandas as pd
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import regime_apply
from src.api.services.csv_persist import persist_readings_chunk
from src.api.services.site_detection_data import newest_raw_timestamp
from src.api.services.site_detection_runner import run_site_detectors
from src.api.services.site_inventory import refresh_site_inventory
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    GreenhouseRegimePeriod,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.db.session import get_db
from tests.api import regime_control_cases as cases
from tests.api.regime_control_cases import (
    AIR_FROZEN,
    BLOCK_END,
    BLOCK_FIRST_DAY,
    BLOCK_LAST_DAY,
    BLOCK_START,
    GH,
    HEATED,
    KEY_AIR,
    KEY_PIPE,
    KEY_RH,
    KEY_VENT,
    TENANT,
    VENT_OPEN,
)

UTC = dt.timezone.utc
API_KEY = {"X-API-Key": "secret-regime-ctrl"}

AIR_CANOPY = "pair_air_canopy"
STUCK = "stuck_tolerant"
ACTIVITY = "activity_in_empty_house"
PIPE_BINDING = f"pipe:{KEY_PIPE}"
VENT_BINDING = f"opening:{KEY_VENT}"
RUNNABLE = ("shadow", "alerting")
PASS_FAILED = "regime change pass failed"


# --------------------------------------------------------------------------- #
# storing a case through the production path
# --------------------------------------------------------------------------- #


class FileSite:
    """One site in an SQLite file; ``factory`` opens sessions on it (no shared connection)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{path}", poolclass=NullPool)
        self.factory = async_sessionmaker(bind=self.engine, class_=AsyncSession, expire_on_commit=False)

    async def close(self) -> None:
        await self.engine.dispose()


def _raw_df(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.reset_index()
    out["timestamp"] = [t.to_pydatetime() for t in out["timestamp"]]
    out["source"] = "csv"
    return out


async def _persist(db: AsyncSession, frame: pd.DataFrame) -> tuple[dt.datetime, dt.datetime]:
    for start in range(0, len(frame), 2016):
        await persist_readings_chunk(
            db=db, tenant_id=TENANT, greenhouse_id=GH, df=None, raw_df=_raw_df(frame.iloc[start : start + 2016])
        )
    await db.commit()
    return frame.index.min().to_pydatetime(), frame.index.max().to_pydatetime()


async def _store(db: AsyncSession, frame: pd.DataFrame) -> None:
    """The production weeks before the block as one upload, then each later week as a timer run."""
    await _upload(db, frame[frame.index < BLOCK_START])
    week_start = BLOCK_START
    while week_start <= frame.index.max():
        part = frame[(frame.index >= week_start) & (frame.index < week_start + cases.WEEK)]
        span = await _persist(db, part)
        await run_site_detectors(
            db,
            tenant_id=TENANT,
            greenhouse_id=GH,
            span_start=span[0],
            span_end=span[1],
            trigger="timer",
            raise_on_error=True,
        )
        await db.commit()
        week_start += cases.WEEK


async def _upload(db: AsyncSession, frame: pd.DataFrame) -> None:
    """What a persisted upload does for the site detectors: store, refresh the inventory, run."""
    span = await _persist(db, frame)
    await refresh_site_inventory(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=span[0],
        span_end=span[1],
        trigger="upload",
        imputed_channels=[],
        raise_on_error=True,
    )
    await db.commit()
    await run_site_detectors(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=span[0],
        span_end=span[1],
        trigger="upload",
        raise_on_error=True,
    )
    await db.commit()


@pytest.fixture(scope="module")
def template_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("regime_control_templates")


_TEMPLATES: dict[tuple[str, int], Path] = {}


@pytest.fixture
def detectors_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    monkeypatch.delenv("SITE_DETECTOR_ALERTING_FORCE_OFF", raising=False)


@pytest.fixture
def uploaded(
    template_dir: Path, tmp_path: Path, detectors_enabled: None
) -> Callable[..., Any]:
    """``await uploaded(builder, weeks_after=0)``: a fresh copy of the case's stored site.

    Engines use NullPool, so no connection outlives a test's sessions.
    """

    async def make(builder: Callable[..., tuple[pd.DataFrame, str]], weeks_after: int = 0) -> FileSite:
        key = (builder.__name__, weeks_after)
        if key not in _TEMPLATES:
            path = template_dir / f"{builder.__name__}_{weeks_after}.sqlite"
            frame, _ = builder(weeks_after=weeks_after)
            site = FileSite(path)
            async with site.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            async with site.factory() as db:
                await _store(db, frame)
            await site.close()
            _TEMPLATES[key] = path
        copy = tmp_path / f"{builder.__name__}_{weeks_after}.sqlite"
        shutil.copyfile(_TEMPLATES[key], copy)
        return FileSite(copy)

    return make


@pytest.fixture
async def api(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Callable[[FileSite], AsyncClient]]:
    """``api(site)``: an HTTP client on the real app whose requests and background pass use ``site``."""
    clients: list[AsyncClient] = []

    def bind(site: FileSite) -> AsyncClient:
        async def override_get_db() -> AsyncIterator[AsyncSession]:
            async with site.factory() as db:
                yield db

        app.dependency_overrides[get_db] = override_get_db
        # The background pass opens its own session (ADR-107 D9): on the same database.
        monkeypatch.setattr(regime_apply, "AsyncSessionLocal", site.factory)
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        clients.append(client)
        return client

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, API_KEY["X-API-Key"])
    try:
        yield bind
    finally:
        for c in clients:
            await c.aclose()
        app.dependency_overrides.pop(get_db, None)
        clear_test_api_keys()


def _periods_url(period_id: str | None = None) -> str:
    base = f"/api/greenhouses/{GH}/regime-periods"
    return base if period_id is None else f"{base}/{period_id}"


async def post_period(
    client: AsyncClient, caplog: pytest.LogCaptureFixture, kind: str, start: dt.date, end: dt.date | None
) -> dict:
    """POST a period; the route's background pass has run when the response is back."""
    caplog.clear()
    body = {
        "tenant_id": TENANT,
        "kind": kind,
        "start_date": start.isoformat(),
        "end_date": None if end is None else end.isoformat(),
    }
    r = await client.post(_periods_url(), json=body, headers=API_KEY)
    assert r.status_code == 201, r.text
    assert not [rec for rec in caplog.records if PASS_FAILED in rec.getMessage()], "the background pass failed"
    return r.json()


async def delete_period(client: AsyncClient, caplog: pytest.LogCaptureFixture, period_id: str) -> None:
    caplog.clear()
    r = await client.delete(_periods_url(period_id), params={"tenant_id": TENANT}, headers=API_KEY)
    assert r.status_code == 204, r.text
    assert not [rec for rec in caplog.records if PASS_FAILED in rec.getMessage()], "the background pass failed"


# --------------------------------------------------------------------------- #
# reading what is stored
# --------------------------------------------------------------------------- #


def _utc(ts: Any) -> dt.datetime | None:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


@dataclass(frozen=True)
class Ep:
    id: str
    detector_id: str
    binding_key: str
    channel: str
    onset: dt.datetime
    end: dt.datetime | None
    mode: str
    anomaly_episode_id: str | None
    evidence: Any


async def episodes(site: FileSite) -> list[Ep]:
    async with site.factory() as db:
        rows = (
            await db.execute(
                select(SiteDetectorEpisode).where(
                    SiteDetectorEpisode.tenant_id == TENANT, SiteDetectorEpisode.greenhouse_id == GH
                )
            )
        ).scalars().all()
    return sorted(
        (
            Ep(
                id=r.id,
                detector_id=r.detector_id,
                binding_key=r.binding_key,
                channel=r.channel,
                onset=_utc(r.onset_ts),
                end=_utc(r.end_ts),
                mode=r.mode,
                anomaly_episode_id=r.anomaly_episode_id,
                evidence=r.evidence,
            )
            for r in rows
        ),
        key=lambda e: (e.detector_id, e.binding_key, e.onset),
    )


async def anomaly_rows(site: FileSite) -> dict[str, str]:
    """``anomaly_episodes`` id -> detector of the scope."""
    async with site.factory() as db:
        rows = (
            await db.execute(
                select(AnomalyEpisodeRecord.id, AnomalyEpisodeRecord.detector).where(
                    AnomalyEpisodeRecord.tenant_id == TENANT, AnomalyEpisodeRecord.greenhouse_id == GH
                )
            )
        ).all()
    return {str(i): str(d) for i, d in rows}


@dataclass(frozen=True)
class State:
    state: str
    reason: str | None
    params: Any
    budget: Any
    calibrated_to: dt.datetime | None


async def states(site: FileSite) -> dict[tuple[str, str], State]:
    async with site.factory() as db:
        rows = (
            await db.execute(
                select(SiteDetector).where(SiteDetector.tenant_id == TENANT, SiteDetector.greenhouse_id == GH)
            )
        ).scalars().all()
    return {
        (r.detector_id, r.binding_key): State(r.state, r.state_reason, r.params, r.budget, _utc(r.calibrated_to))
        for r in rows
    }


async def period_count(site: FileSite) -> int:
    async with site.factory() as db:
        return int(
            (await db.execute(select(func.count()).select_from(GreenhouseRegimePeriod))).scalar_one()
        )


def in_block(ts: dt.datetime) -> bool:
    return BLOCK_START <= ts < BLOCK_END


def crop_check_in_block(rows: list[Ep]) -> list[Ep]:
    return [e for e in rows if e.detector_id == AIR_CANOPY and in_block(e.onset)]


def crop_check_reach(rows: list[Ep]) -> dt.datetime:
    """How far into the block the pair_air_canopy rows report, by span and not by onset (ADR-101 section 11.12.9).

    Starts from BLOCK_START; every pair_air_canopy row with its onset before BLOCK_END
    reaches its end cut at BLOCK_END (a row without an end reaches BLOCK_END).
    """
    reach = BLOCK_START
    for e in rows:
        if e.detector_id == AIR_CANOPY and e.onset < BLOCK_END:
            reach = max(reach, BLOCK_END if e.end is None else min(e.end, BLOCK_END))
    return reach


def humidity_at_limit_in_block(rows: list[Ep]) -> list[Ep]:
    """stuck_tolerant episodes on relative humidity frozen at 100 % (within their dwell width) with onset in the block."""
    out = []
    for e in rows:
        if e.detector_id != STUCK or e.channel != KEY_RH or not in_block(e.onset):
            continue
        ev = e.evidence if isinstance(e.evidence, dict) else {}
        level, width = ev.get("frozen_level"), ev.get("dwell_width")
        if level is None or width is None or abs(float(level) - 100.0) <= float(width):
            out.append(e)
    return out


def brief(rows: list[Ep]) -> list[tuple[str, str, str, str]]:
    """(detector, binding, onset, mode) per episode: a short failure message."""
    return [(e.detector_id, e.binding_key, e.onset.isoformat(), e.mode) for e in rows]


def activity(rows: list[Ep]) -> list[Ep]:
    return [e for e in rows if e.detector_id == ACTIVITY]


def calibration_weeks(st: dict[tuple[str, str], State]) -> dict[tuple[str, str], list[dt.datetime]]:
    """Stored calibration week list (budget ``week_counts`` keys) per binding that has one."""
    out: dict[tuple[str, str], list[dt.datetime]] = {}
    for key, s in st.items():
        wc = s.budget.get("week_counts") if isinstance(s.budget, dict) else None
        if isinstance(wc, dict) and wc:
            out[key] = sorted(_utc(dt.datetime.fromisoformat(k)) for k in wc)
    return out


def block_weeks_in(weeks: dict[tuple[str, str], list[dt.datetime]]) -> dict[tuple[str, str], list[dt.datetime]]:
    """Per binding, the stored calibration weeks that overlap the block (bindings without one are left out)."""
    out = {k: [w for w in ws if w < BLOCK_END and w + cases.WEEK > BLOCK_START] for k, ws in weeks.items()}
    return {k: ws for k, ws in out.items() if ws}


def assert_runnable(st: dict[tuple[str, str], State], *keys: tuple[str, str]) -> None:
    for key in keys:
        assert key in st, f"{key} has no site_detectors row"
        assert st[key].state in RUNNABLE, f"{key} is {st[key].state} ({st[key].reason}), not runnable"


def air_canopy_key(st: dict[tuple[str, str], State]) -> tuple[str, str]:
    keys = [k for k in st if k[0] == AIR_CANOPY]
    assert len(keys) == 1, keys
    return keys[0]


def _ts(value: Any) -> dt.datetime:
    return _utc(pd.Timestamp(value).to_pydatetime())


def assert_activity_mode(
    ep: Ep, st: dict[tuple[str, str], State], anomalies: dict[str, str], record_property: Callable
) -> str:
    """The episode's mode follows its binding's state; an alert-mode episode has its anomaly_episodes row."""
    state = st[(ACTIVITY, ep.binding_key)].state
    record_property(f"{ep.binding_key} state", state)
    if state == "alerting":
        assert ep.mode == "alert", f"{ep.binding_key}: alerting binding wrote mode {ep.mode}"
        assert ep.anomaly_episode_id is not None, f"{ep.binding_key}: alert episode without anomaly_episodes row"
        assert anomalies.get(ep.anomaly_episode_id) == ACTIVITY
    else:
        assert state == "shadow"
        assert ep.mode == "shadow" and ep.anomaly_episode_id is None
    return state


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


async def test_nothing_marked_the_crop_checks_report_the_block_and_no_activity_episode_exists(uploaded) -> None:
    site = await uploaded(cases.case_quiet_empty_house)
    assert await period_count(site) == 0
    rows = await episodes(site)
    st = await states(site)
    # The activity rules are runnable, so their silence is the regime rule, not a missing binding.
    assert_runnable(st, air_canopy_key(st), (ACTIVITY, PIPE_BINDING), (ACTIVITY, VENT_BINDING))

    assert crop_check_in_block(rows), "no pair_air_canopy episode has its onset in the unmarked block"
    assert activity(rows) == [], f"activity episodes without a marked period: {brief(activity(rows))}"


async def test_quiet_empty_house_marking_the_block_empty_removes_the_crop_check_episodes_and_writes_no_activity_episode(
    uploaded, api, caplog
) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_quiet_empty_house)
    # Precondition: the unmarked block is reported (as in the test above).
    assert crop_check_in_block(await episodes(site))

    await post_period(api(site), caplog, "empty", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)

    rows = await episodes(site)
    st = await states(site)
    pair_key = air_canopy_key(st)
    assert_runnable(st, pair_key, (STUCK, KEY_RH), (ACTIVITY, PIPE_BINDING), (ACTIVITY, VENT_BINDING))
    # The humidity binding carries the limit-rest block of its saturation limit (ADR-061 D1).
    limit_rest = st[(STUCK, KEY_RH)].params.get("limit_rest")
    assert isinstance(limit_rest, dict) and limit_rest.get("level") == 100.0 and limit_rest.get("always") is True
    # The pair check is calibrated on the weeks before the block.
    assert st[pair_key].calibrated_to is not None and st[pair_key].calibrated_to <= BLOCK_START

    assert crop_check_in_block(rows) == [], f"crop-check episodes left in the block: {brief(crop_check_in_block(rows))}"
    assert humidity_at_limit_in_block(rows) == [], brief(humidity_at_limit_in_block(rows))
    assert activity(rows) == [], f"activity episodes in a quiet empty house: {brief(activity(rows))}"
    assert block_weeks_in(calibration_weeks(st)) == {}, "a week of the marked block is still a calibration week"
    # No anomaly_episodes row of a deleted crop-check episode is left behind.
    anomalies = await anomaly_rows(site)
    linked = {e.anomaly_episode_id for e in rows if e.anomaly_episode_id}
    assert set(anomalies) == linked


async def test_heating_in_an_empty_house_one_activity_episode_per_channel_with_channel_value_and_time(
    uploaded, api, caplog, record_property
) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_heating_in_empty_house)
    frame, _ = cases.case_heating_in_empty_house()
    assert activity(await episodes(site)) == []

    await post_period(api(site), caplog, "empty", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)

    rows = await episodes(site)
    st = await states(site)
    anomalies = await anomaly_rows(site)
    assert_runnable(st, (ACTIVITY, PIPE_BINDING), (ACTIVITY, VENT_BINDING))

    pipe = [e for e in activity(rows) if e.binding_key == PIPE_BINDING]
    assert len(pipe) == 1, f"pipe activity episodes: {brief(pipe)}"
    facts = pipe[0].evidence["facts"]
    assert facts["channel"] == KEY_PIPE and pipe[0].channel == KEY_PIPE
    t = _ts(facts["time"])
    assert HEATED[0] <= t < HEATED[1], f"pipe peak at {t}, outside the heated hours {HEATED}"
    air_then = float(frame.loc[pd.Timestamp(t), KEY_AIR])
    assert facts["value"] > air_then, f"pipe value {facts['value']} is not above the air {air_then} at {t}"
    assert facts["value"] == pytest.approx(float(frame.loc[pd.Timestamp(t), KEY_PIPE]))

    vent = [e for e in activity(rows) if e.binding_key == VENT_BINDING]
    assert len(vent) == 1, f"vent activity episodes: {brief(vent)}"
    vfacts = vent[0].evidence["facts"]
    assert vfacts["channel"] == KEY_VENT and vent[0].channel == KEY_VENT
    vt = _ts(vfacts["time"])
    assert VENT_OPEN[0] <= vt <= VENT_OPEN[1], f"vent step at {vt}, outside {VENT_OPEN}"
    assert vfacts["value"] == pytest.approx(float(frame.loc[pd.Timestamp(vt), KEY_VENT]))

    modes = {e.binding_key: assert_activity_mode(e, st, anomalies, record_property) for e in (pipe[0], vent[0])}
    record_property("observed activity binding states", modes)


async def test_the_same_block_marked_no_crop_writes_no_activity_episode(uploaded, api, caplog) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_heating_in_empty_house)
    assert crop_check_in_block(await episodes(site))

    await post_period(api(site), caplog, "no_crop", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)

    rows = await episodes(site)
    st = await states(site)
    assert_runnable(st, (ACTIVITY, PIPE_BINDING), (ACTIVITY, VENT_BINDING))
    assert activity(rows) == [], f"activity episodes in a no_crop period: {brief(activity(rows))}"
    # The period is applied: no_crop silences the crop checks like empty does (ADR-107 D4).
    assert crop_check_in_block(rows) == [], brief(crop_check_in_block(rows))


async def test_a_sensor_check_stays_on_in_an_empty_period(uploaded, api, caplog) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_stuck_air_sensor_in_empty_house)

    await post_period(api(site), caplog, "empty", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)

    rows = await episodes(site)
    st = await states(site)
    assert_runnable(st, (STUCK, KEY_AIR))
    # The period is applied (the crop checks are silent) ...
    assert crop_check_in_block(rows) == [], brief(crop_check_in_block(rows))
    # ... and the sensor check on the air probe is written.
    # The onset of a stuck episode is the start of its trailing window, which may reach back
    # up to min_hours before the freeze; the frozen day is one episode of at least half a day.
    stuck_air = [
        e
        for e in rows
        if e.detector_id == STUCK
        and e.channel == KEY_AIR
        and AIR_FROZEN[0] - dt.timedelta(hours=float(e.evidence["min_hours"])) <= e.onset < AIR_FROZEN[1]
        and float(e.evidence["duration_hours"]) >= 12.0
    ]
    assert stuck_air, "no stuck_tolerant episode on the frozen air temperature in the empty period"


async def test_deleting_the_period_brings_the_crop_check_episodes_back_and_removes_the_activity_episodes(
    uploaded, api, caplog
) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_heating_in_empty_house)
    client = api(site)
    period = await post_period(client, caplog, "empty", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)
    marked = await episodes(site)
    assert crop_check_in_block(marked) == [], brief(crop_check_in_block(marked))
    marked_reach = crop_check_reach(marked)
    assert {e.binding_key for e in activity(marked)} >= {PIPE_BINDING, VENT_BINDING}
    activity_anomaly_ids = {e.anomaly_episode_id for e in activity(marked) if e.anomaly_episode_id}

    await delete_period(client, caplog, period["id"])

    rows = await episodes(site)
    assert await period_count(site) == 0
    # Since rule MG1 the block's nights are one row whose onset is the first night's, before the
    # block, so the test reads how far the rows reach into the block against the marked state
    # (ADR-101 section 11.12.9).
    assert crop_check_reach(rows) > marked_reach, "the crop-check episodes of the block did not come back"
    assert activity(rows) == [], f"activity episodes left after the period was deleted: {brief(activity(rows))}"
    anomalies = await anomaly_rows(site)
    assert ACTIVITY not in anomalies.values()
    assert not (activity_anomaly_ids & set(anomalies))


async def test_a_period_that_lies_wholly_in_the_past_of_the_stored_data_works(uploaded, api, caplog) -> None:
    caplog.set_level(logging.WARNING)
    site = await uploaded(cases.case_heating_in_empty_house, weeks_after=2)
    before_rows = await episodes(site)
    # The block is not the newest data: production weeks follow it.
    async with site.factory() as db:
        newest = _utc(await newest_raw_timestamp(db, tenant_id=TENANT, greenhouse_id=GH))
    assert newest >= BLOCK_END + 2 * cases.WEEK - cases.DAY
    assert crop_check_in_block(before_rows)

    await post_period(api(site), caplog, "empty", BLOCK_FIRST_DAY, BLOCK_LAST_DAY)

    rows = await episodes(site)
    st = await states(site)
    assert crop_check_in_block(rows) == [], brief(crop_check_in_block(rows))
    pipe = [e for e in activity(rows) if e.binding_key == PIPE_BINDING]
    assert len(pipe) == 1, f"pipe activity episodes: {brief(pipe)}"
    assert HEATED[0] <= _ts(pipe[0].evidence["facts"]["time"]) < HEATED[1]
    assert all(in_block(e.onset) for e in activity(rows))
    assert block_weeks_in(calibration_weeks(st)) == {}
