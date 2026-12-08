"""LiveEpisodeSink: live rule episodes persist to anomaly_episodes (ADR-018 s6)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Iterable, List, Optional
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import AnomalyEpisodeRecord
from src.config import RULE_EPISODE_QUIET_TICKS, SENSOR_NAMES, SEQ_LEN
from src.live.enrichment import RuleDecision
from src.live.episode_store import LiveEpisodeSink
from src.live.events import LiveReadingEvent
from src.live.scoring import LiveScorer

T0 = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
TENANT, GH = "t-ep", "gh-ep"


def _decision(
    anomaly: bool,
    sensors: Iterable[str] = ("temperature",),
    detectors: Iterable[str] = ("statistical",),
) -> RuleDecision:
    return RuleDecision(
        is_anomaly=anomaly, fault_type="temp_band_high" if anomaly else None,
        affected_sensors=tuple(sensors) if anomaly else (),
        detectors=tuple(detectors) if anomaly else (), reasoning="r",
    )


class _Hub:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    async def publish(self, tenant_id: str, greenhouse_id: str, kind: str, event: Any) -> None:
        self.events.append((kind, event))


class _Resolver:
    state = "none"

    async def resolve(self) -> Any:
        return None  # rules only, no LSTM


class _Enrichment:
    """Scripted rule verdicts; one per ``evaluate_rules`` call."""

    def __init__(self) -> None:
        self.script: List[RuleDecision] = []

    async def evaluate_rules(self, *_a: Any, **_k: Any) -> Optional[RuleDecision]:
        return self.script.pop(0) if self.script else _decision(False)

    def spawn(self, *_a: Any, **_k: Any) -> None:
        pass

    async def close(self) -> None:
        pass


@pytest_asyncio.fixture
async def factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from src.db.models import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'ep.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sm = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    with patch("src.db.session.AsyncSessionLocal", sm):
        yield sm
    await engine.dispose()


async def _rows(sm: async_sessionmaker[AsyncSession]) -> list[AnomalyEpisodeRecord]:

    async with sm() as s:
        return list((await s.execute(select(AnomalyEpisodeRecord))).scalars())


class _Rig:
    def __init__(self, sink: LiveEpisodeSink) -> None:
        self.hub = _Hub()
        self.enrichment = _Enrichment()
        self.sink = sink
        self.scorer = LiveScorer(
            tenant_id=TENANT, greenhouse_id=GH, hub=self.hub, resolver=_Resolver(),
            enrichment=self.enrichment, episodes=sink,
        )
        self.n = 0

    async def tick(self, decision: Optional[RuleDecision] = None) -> LiveReadingEvent:
        if decision is not None:
            self.enrichment.script.append(decision)
        ev = LiveReadingEvent(
            seq=f"r{self.n}", timestamp=T0 + timedelta(seconds=10 * self.n),
            tenant_id=TENANT, greenhouse_id=GH,
            channels={k: 20.0 for k in SENSOR_NAMES}, sources={k: "t" for k in SENSOR_NAMES},
        )
        self.n += 1
        return await self.scorer.score(ev)

    async def warm_up(self) -> None:
        # SEQ_LEN-1 ticks fill the window; the next one is the first evaluated.
        for _ in range(SEQ_LEN - 1):
            await self.tick()

    def anomalies(self) -> list:
        return [e for k, e in self.hub.events if k == "anomaly"]


@pytest.mark.asyncio
async def test_open_extend_close_writes_one_row(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    rig = _Rig(sink)
    await rig.warm_up()
    await rig.tick(_decision(True, ("temperature",), ("statistical",)))
    seq = rig.anomalies()[0].seq
    open_ts = rig.anomalies()[0].timestamp
    await sink.aclose()
    rows = await _rows(factory)
    assert [r.id for r in rows] == [seq]
    assert rows[0].path == "live" and rows[0].is_ongoing is True
    assert rows[0].channel == "temperature" and rows[0].detector == "statistical"
    assert rows[0].severity == "unclassified" and rows[0].release_ts is None
    first_end = rows[0].end_ts

    # Re-emit is debounced by wall clock: force it, with a second channel/detector.
    rig.scorer._last_anomaly_emit = -1e9
    await rig.tick(_decision(True, ("humidity",), ("physics",)))
    await sink.aclose()
    rows = await _rows(factory)
    assert len(rows) == 1 and rows[0].id == seq
    assert rows[0].end_ts > first_end
    assert set(rows[0].channels) == {"temperature", "humidity"}
    assert set(rows[0].detectors) == {"statistical", "physics"}
    assert rows[0].is_ongoing is True

    for _ in range(RULE_EPISODE_QUIET_TICKS):
        await rig.tick(_decision(False))
    await rig.scorer.close()
    rows = await _rows(factory)
    assert len(rows) == 1
    assert rows[0].is_ongoing is False and rows[0].release_ts is None
    assert rows[0].end_ts > first_end
    assert rows[0].duration_seconds == int((rows[0].end_ts - rows[0].onset_ts).total_seconds())
    assert rows[0].onset_ts.replace(tzinfo=None) == open_ts.replace(tzinfo=None)
    assert rows[0].detected_ts == rows[0].onset_ts


@pytest.mark.asyncio
async def test_db_failure_does_not_break_scoring(factory, caplog) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)

    async def boom(_values: dict) -> None:
        raise RuntimeError("db down")

    sink._write = boom  # type: ignore[method-assign]
    rig = _Rig(sink)
    await rig.warm_up()
    scored = await rig.tick(_decision(True))
    assert scored is not None
    await asyncio.sleep(0)
    assert len(rig.anomalies()) == 1
    await rig.tick(_decision(False))  # scoring keeps working after the failure
    await rig.scorer.close()
    assert "Live episode write failed" in caplog.text
    assert await _rows(factory) == []


@pytest.mark.asyncio
async def test_tick_does_not_wait_for_db(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    gate: asyncio.Future = asyncio.get_running_loop().create_future()
    started = asyncio.Event()

    async def blocked(_values: dict) -> None:
        started.set()
        await gate

    sink._write = blocked  # type: ignore[method-assign]
    rig = _Rig(sink)
    await rig.warm_up()
    await asyncio.wait_for(rig.tick(_decision(True)), timeout=2)
    await asyncio.wait_for(started.wait(), timeout=2)  # the write is in flight, unresolved
    assert not gate.done()
    assert len(rig.anomalies()) == 1
    await asyncio.wait_for(rig.tick(_decision(True)), timeout=2)
    gate.set_result(None)
    await sink.aclose()


@pytest.mark.asyncio
async def test_scorer_close_closes_open_episode(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    rig = _Rig(sink)
    await rig.warm_up()
    await rig.tick(_decision(True))
    assert sink.open_seqs
    await rig.scorer.close()
    rows = await _rows(factory)
    assert len(rows) == 1
    assert rows[0].is_ongoing is False
    assert sink.open_seqs == []


@pytest.mark.asyncio
async def test_unattributed_channel_and_rules_detector_defaults(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    sink.opened("abc", T0, _decision(True, sensors=("soil",), detectors=()), None)
    await sink.aclose()
    (row,) = await _rows(factory)
    assert row.channel == "unattributed" and row.detector == "rules"
    assert row.peak_score is None


@pytest.mark.asyncio
async def test_default_sink_persists_and_waits_for_explain_run_on_sqlite(factory) -> None:
    """ADR-022: PR #213 CI parity failure. The default sink, built as
    runtime_builder builds it (no ``episodes``), must still persist, and on
    SQLite must not write while an explain run is in flight.

    Root cause: ``opened()`` starts the sink's upsert just before the explain
    run is spawned, and both write the same SQLite file. In
    ``ComprehensiveInferencePipeline._save_trackers``
    (src/api/services/comprehensive_pipeline.py:2509) the explain run opens a
    transaction with ``begin_nested()`` (SAVEPOINT), reads ``learning_states``
    and so holds SHARED, then tries to INSERT (needs RESERVED). If the sink has
    run its INSERT but not yet committed (it holds RESERVED and waits for
    EXCLUSIVE), SQLite does not wait the busy timeout: it fails the explain run
    at once with "database is locked" to avoid a deadlock. The INSERT INTO
    incidents then fails the same way, and src/live/enrichment.py:252-256
    swallows it, so no anomaly-detail is published: 'enrichment': {'ran':
    false}. Locally the sink commits within about 2 ms, long before the
    SAVEPOINT about 50 ms later. A slow CI worker (4 xdist workers, torch
    threads) delays the sink's commit into that window.

    Reproduction: this widens the gap between the sink's INSERT and its COMMIT
    to 0.3 s and changes nothing else. Run from the repo root. It fails on
    b5ac86d (noise is among the failures) and passes with this fix::

        ACCURACY_SEEDED=1 scripts/agents/venv-python.sh - <<'EOF'
        import asyncio, sys, pytest
        from sqlalchemy.ext.asyncio import AsyncSession
        ex, co = AsyncSession.execute, AsyncSession.commit
        async def execute(self, stmt, *a, **k):
            if "anomaly_episodes" in str(getattr(stmt, "table", "")):
                self.info["ep"] = True
            return await ex(self, stmt, *a, **k)
        async def commit(self):
            if self.info.pop("ep", False):
                await asyncio.sleep(0.3)
            return await co(self)
        AsyncSession.execute, AsyncSession.commit = execute, commit
        sys.exit(pytest.main(["-p", "no:randomly", "-q", "-W", "ignore",
                              "tests/parity/test_scoring_parity.py"]))
        EOF
    """
    enrichment = _Enrichment()
    hub = _Hub()
    scorer = LiveScorer(
        tenant_id=TENANT, greenhouse_id=GH, hub=hub, resolver=_Resolver(),
        enrichment=enrichment,
    )

    async def tick(n: int, decision: RuleDecision) -> None:
        enrichment.script.append(decision)
        await scorer.score(LiveReadingEvent(
            seq=f"r{n}", timestamp=T0 + timedelta(seconds=10 * n),
            tenant_id=TENANT, greenhouse_id=GH,
            channels={k: 20.0 for k in SENSOR_NAMES}, sources={k: "t" for k in SENSOR_NAMES},
        ))

    enrichment.script.clear()
    for n in range(SEQ_LEN - 1):  # warm-up ticks are not evaluated
        await tick(n, _decision(False))
        enrichment.script.clear()
    explain = asyncio.get_running_loop().create_future()
    enrichment.tasks = {explain}  # an explain run is in flight
    await tick(SEQ_LEN - 1, _decision(True))
    await asyncio.sleep(0.2)
    assert await _rows(factory) == []
    enrichment.tasks = set()  # the explain run finished
    await scorer.close()
    (row,) = await _rows(factory)
    assert row.path == "live"
    assert row.id == [e for k, e in hub.events if k == "anomaly"][0].seq


async def _row_as_dict(factory: async_sessionmaker[AsyncSession], row_id: str) -> dict[str, Any]:
    """Every column of one anomaly_episodes row, read in a fresh session."""
    async with factory() as s:
        r = await s.get(AnomalyEpisodeRecord, row_id)
        assert r is not None
        return {c.name: getattr(r, c.name) for c in AnomalyEpisodeRecord.__table__.columns}


@pytest.mark.asyncio
async def test_live_upsert_does_not_take_over_upload_row(factory, caplog) -> None:
    seeded = dict(
        id="up-1", tenant_id=TENANT, greenhouse_id=GH, path="upload",
        channel="temperature", detector="statistical", onset_ts=T0,
        detected_ts=T0, end_ts=T0 + timedelta(seconds=60), duration_seconds=60,
        fault_type="unknown", severity="warning", channels=["temperature"],
        detectors=["statistical"], peak_score=None, is_ongoing=False,
    )
    async with factory() as s:
        s.add(AnomalyEpisodeRecord(**seeded))
        await s.commit()
    before = await _row_as_dict(factory, "up-1")

    caplog.set_level(logging.INFO, logger="src.live.episode_store")
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    sink.opened("seq-1", T0, _decision(True), 0.9)
    sink.extended(
        "seq-1", T0 + timedelta(seconds=120), _decision(True, ("humidity",), ("physics",)), 0.95,
    )
    sink.closed("seq-1", T0 + timedelta(seconds=180))
    await sink.aclose()
    assert await _row_as_dict(factory, "up-1") == before

    (row,) = await _rows(factory)
    assert row.id == "up-1" and row.path == "upload"
    assert row.tenant_id == TENANT and row.greenhouse_id == GH
    assert row.channel == "temperature" and row.detector == "statistical"
    assert row.onset_ts.replace(tzinfo=None) == T0.replace(tzinfo=None)
    assert row.end_ts.replace(tzinfo=None) == (T0 + timedelta(seconds=60)).replace(tzinfo=None)
    assert row.fault_type == "unknown" and row.severity == "warning"
    assert row.channels == ["temperature"] and row.detectors == ["statistical"]
    assert row.peak_score is None and row.is_ongoing is False
    lines = [m for m in caplog.messages if "not persisted" in m and "seq-1" in m]
    assert len(lines) == 1


@pytest.mark.asyncio
async def test_aclose_propagates_caller_cancellation() -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    never = asyncio.Event()
    cancelled_once = asyncio.Event()

    async def stubborn(_values: dict[str, Any]) -> bool:
        try:
            await never.wait()
        except asyncio.CancelledError:
            cancelled_once.set()
            await never.wait()  # ignores the first cancellation
        return True

    sink._write = stubborn  # type: ignore[method-assign]
    try:
        with patch("src.live.episode_store._DRAIN_TIMEOUT_SECONDS", 0.05):
            sink.opened("seq-1", T0, _decision(True), None)
            closer = asyncio.get_running_loop().create_task(sink.aclose())
            await asyncio.wait_for(cancelled_once.wait(), timeout=2)
            closer.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(closer, timeout=2)
    finally:
        never.set()
        if sink._task is not None:
            await asyncio.wait_for(asyncio.gather(sink._task, return_exceptions=True), timeout=2)


@pytest.mark.asyncio
async def test_end_ts_is_last_anomalous_tick(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    rig = _Rig(sink)
    await rig.warm_up()
    for _ in range(3):
        last = await rig.tick(_decision(True))
    for _ in range(RULE_EPISODE_QUIET_TICKS):
        await rig.tick(_decision(False))
    await rig.scorer.close()
    rows = await _rows(factory)
    assert len(rows) == 1
    assert rows[0].end_ts.replace(tzinfo=None) == last.timestamp.replace(tzinfo=None)
    assert rows[0].duration_seconds == 20
    assert rows[0].is_ongoing is False


@pytest.mark.asyncio
async def test_scorer_close_keeps_last_anomalous_tick(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    rig = _Rig(sink)
    await rig.warm_up()
    ev = await rig.tick(_decision(True))
    # One clean tick (fewer than RULE_EPISODE_QUIET_TICKS) keeps the episode
    # open but makes close()'s last-window timestamp later than the anomalous
    # tick, so a closed() that moved end_ts would be caught.
    assert RULE_EPISODE_QUIET_TICKS > 1
    close_ev = await rig.tick(_decision(False))
    assert close_ev.timestamp > ev.timestamp
    assert sink.open_seqs
    await rig.scorer.close()
    rows = await _rows(factory)
    assert len(rows) == 1
    assert rows[0].end_ts.replace(tzinfo=None) == ev.timestamp.replace(tzinfo=None)


@pytest.mark.asyncio
async def test_channels_between_reemits_are_kept(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    rig = _Rig(sink)
    await rig.warm_up()
    await rig.tick(_decision(True, ("temperature",), ("statistical",)))
    await rig.tick(_decision(True, ("humidity",), ("physics",)))  # no forced re-emit
    for _ in range(RULE_EPISODE_QUIET_TICKS):
        await rig.tick(_decision(False))
    await rig.scorer.close()
    rows = await _rows(factory)
    assert len(rows) == 1
    assert "humidity" in rows[0].channels
    assert "physics" in rows[0].detectors


@pytest.mark.asyncio
async def test_observed_keeps_peak_without_write(factory) -> None:
    sink = LiveEpisodeSink(tenant_id=TENANT, greenhouse_id=GH)
    real_write = sink._write
    calls: list[dict[str, Any]] = []

    async def counting(values: dict[str, Any]) -> bool:
        calls.append(values)
        return await real_write(values)

    sink._write = counting  # type: ignore[method-assign]
    # opened() and observed() are synchronous and the drain task cannot run
    # before the next await, so the queue depth here is exact: the open write
    # only, none from observed().
    sink.opened("s", T0, _decision(True), 0.5)
    sink.observed("s", T0 + timedelta(seconds=10), _decision(True), 0.9)
    assert sink._queue is not None
    assert sink._queue.qsize() == 1
    sink.closed("s", T0 + timedelta(seconds=60))
    await sink.aclose()
    assert len(calls) == 2
    rows = await _rows(factory)
    assert len(rows) == 1
    assert rows[0].peak_score == pytest.approx(0.9)
    assert rows[0].end_ts.replace(tzinfo=None) == (T0 + timedelta(seconds=10)).replace(tzinfo=None)
