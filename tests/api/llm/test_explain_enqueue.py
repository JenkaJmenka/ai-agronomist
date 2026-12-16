"""enqueue_explanations: pending rows committed before publish, caps, ownership (ADR-018 §7.3)."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.schemas.sensor_data import AnomalyEpisodeSchema
from src.api.services.anomaly_episode_writer import persist_upload_episodes
from src.api.services.llm import explain_enqueue
from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.explain_enqueue import enqueue_explanations
from src.api.services.llm.types import evidence_hash
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, LlmDailyUsage, SiteChannel
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE

TENANT = "tenant_a"
OTHER = "tenant_b"
GH = "gh_1"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'enq.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def db(factory):
    async with factory() as session:
        yield session


@pytest.fixture
def llm_on(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")


class FakePublisher:
    def __init__(self, fail_for=()):
        self.calls: list[tuple[str, LlmExplainMessage]] = []
        self.fail_for = set(fail_for)

    async def __call__(self, routing_key, payload, *, attempt=0):
        if payload.episode_id in self.fail_for:
            raise ConnectionError("broker down")
        self.calls.append((routing_key, payload))


@pytest.fixture
def pub(monkeypatch):
    p = FakePublisher()
    monkeypatch.setattr(explain_enqueue, "publish_json", p)
    return p


def _episode(eid, *, tenant=TENANT, severity="warning", onset_min=0, path="upload", channel="air_temp"):
    onset = T0 + timedelta(minutes=onset_min)
    return AnomalyEpisodeRecord(
        id=eid, tenant_id=tenant, greenhouse_id=GH, channel=channel, detector="statistical",
        fault_type="band_breach", onset_ts=onset, end_ts=onset + timedelta(minutes=5), detected_ts=onset,
        severity=severity, is_ongoing=False, path=path,
    )


async def _explanations(factory) -> dict[str, EpisodeExplanation]:
    async with factory() as s:
        return {r.episode_id: r for r in (await s.execute(select(EpisodeExplanation))).scalars()}


async def _seed(db, *rows):
    db.add_all(rows)
    await db.commit()


async def _enqueue(db, ids, reason="upload", tenant=TENANT):
    await enqueue_explanations(db, tenant_id=tenant, greenhouse_id=GH, episode_ids=ids, reason=reason)


async def test_disabled_inserts_and_publishes_nothing(db, factory, pub, monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "false")
    await _seed(db, _episode("e1"))
    await _enqueue(db, ["e1"])
    assert pub.calls == []
    assert await _explanations(factory) == {}


async def test_pending_row_committed_before_publish(db, factory, llm_on, monkeypatch):
    seen: list[str | None] = []

    async def fake(routing_key, payload, *, attempt=0):
        async with factory() as fresh:
            row = (await fresh.execute(
                select(EpisodeExplanation).where(EpisodeExplanation.episode_id == payload.episode_id)
            )).scalar_one_or_none()
        seen.append(row.status if row else None)
        assert routing_key == LLM_EXPLAIN_QUEUE

    monkeypatch.setattr(explain_enqueue, "publish_json", fake)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    await _enqueue(db, ["e1", "e2"], reason="live")
    assert seen == ["pending", "pending"]


async def test_upload_cap_keeps_most_severe(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "1")
    await _seed(db, _episode("warn", severity="warning"), _episode("urgent", severity="urgent", onset_min=10))
    await _enqueue(db, ["urgent", "warn"])  # caller passes priority order
    assert set(await _explanations(factory)) == {"urgent"}
    assert [m.episode_id for _, m in pub.calls] == ["urgent"]


async def test_daily_cap_per_tenant(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "2")
    await _seed(
        db, _episode("a1"), _episode("a2", onset_min=1), _episode("a3", onset_min=2),
        _episode("b1", tenant=OTHER), _episode("b2", tenant=OTHER, onset_min=1),
    )
    await _enqueue(db, ["a1", "a2", "a3"])
    await _enqueue(db, ["b1", "b2"], tenant=OTHER)
    assert set(await _explanations(factory)) == {"a1", "a2", "b1", "b2"}
    # The cap is spent: a later enqueue for the same tenant gets nothing.
    await _seed(db, _episode("a4", onset_min=3))
    await _enqueue(db, ["a4"], reason="live")
    assert "a4" not in await _explanations(factory)


async def test_publish_failure_marks_failed(db, factory, llm_on, monkeypatch):
    pub = FakePublisher(fail_for={"e1"})
    monkeypatch.setattr(explain_enqueue, "publish_json", pub)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    await _enqueue(db, ["e1", "e2"])  # must not raise
    rows = await _explanations(factory)
    assert (rows["e1"].status, rows["e1"].error) == ("failed", "publish_failed")
    assert rows["e2"].status == "pending"
    assert [m.episode_id for _, m in pub.calls] == ["e2"]


async def test_second_enqueue_is_noop(db, factory, pub, llm_on):
    await _seed(db, _episode("e1"))
    await _enqueue(db, ["e1"])
    await _enqueue(db, ["e1"])
    assert len(pub.calls) == 1
    assert len(await _explanations(factory)) == 1


async def test_other_tenants_episode_gets_no_row(db, factory, pub, llm_on):
    await _seed(db, _episode("x1", tenant=OTHER))
    await _enqueue(db, ["x1"])
    assert pub.calls == [] and await _explanations(factory) == {}


def _ep(start_min, *, severity="warning", channel="temperature"):
    s, e = T0 + timedelta(minutes=start_min), T0 + timedelta(minutes=start_min + 5)
    return AnomalyEpisodeSchema(
        channel=channel, detector="spike_mad", start_ts=s.isoformat(), end_ts=e.isoformat(),
        duration_seconds=300.0, peak_score=0.5, sample_count=3, severity=severity,
        detected_ts=None, is_ongoing=False,
    )


async def test_upload_skips_rows_owned_by_another_path(db, factory, pub, llm_on):
    first, second = _ep(0), _ep(60, severity="critical")
    live = AnomalyEpisodeRecord(
        id="live-id", tenant_id=TENANT, greenhouse_id=GH, channel="temperature", detector="spike_mad",
        fault_type="spike", onset_ts=T0, end_ts=T0 + timedelta(minutes=5), detected_ts=T0,
        severity="unclassified", is_ongoing=False, path="live",
    )
    await _seed(db, live)
    ids = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=[first, second])
    assert len(ids) == 1 and ids[0] != "live-id"
    row = (await db.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == ids[0]))).scalar_one()
    assert row.path == "upload"
    await db.commit()
    await _enqueue(db, ids)
    rows = await _explanations(factory)
    assert set(rows) == set(ids) and "live-id" not in rows


async def test_upload_ids_ordered_most_severe_first_and_stable_on_reupload(db):
    eps = [_ep(0, severity="warning"), _ep(60, severity="urgent"), _ep(120, severity="critical")]
    ids = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=eps)
    await db.commit()
    sev = {
        r.id: r.severity for r in (await db.execute(select(AnomalyEpisodeRecord))).scalars()
    }
    assert [sev[i] for i in ids] == ["urgent", "critical", "warning"]
    again = await persist_upload_episodes(db, tenant_id=TENANT, greenhouse_id=GH, episodes=eps)
    assert again == ids  # the existing rows' ids


# --- ADR-031 §1, §3, §8: the caller's session, the publish budget, the DB guard ---


def _site_channel(key="probe_temp"):
    return SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key=key, status="measured")


async def _site_channel_keys(factory) -> set[str]:
    async with factory() as s:
        return set((await s.execute(select(SiteChannel.channel_key))).scalars())


async def test_insert_failure_keeps_callers_session(db, factory, pub, llm_on, monkeypatch):
    """ADR-031 §1: a failing insert rolls back only its savepoint, never the caller's session."""
    calls: list[list[str]] = []

    async def boom(db_, _settings, *, episode_ids, **_kw):
        calls.append(list(episode_ids))
        # Fail mid-insert, after the first read, as the real one would.
        await db_.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.id.in_(episode_ids)))
        raise RuntimeError("insert failed")

    monkeypatch.setattr(explain_enqueue, "_insert_pending", boom)
    await _seed(db, _episode("e1"))
    loaded = (await db.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == "e1"))).scalar_one()
    db.add(_site_channel())  # the caller's pending, uncommitted work

    await _enqueue(db, ["e1"])  # returns, never raises

    assert calls == [["e1"]], "the patched _insert_pending was not reached"
    # A rolled-back session would have expired the instance; reading it would
    # then lazy-load outside the greenlet and raise.
    assert loaded.severity == "warning"
    assert loaded.channel == "air_temp"
    await db.commit()
    assert await _site_channel_keys(factory) == {"probe_temp"}
    assert await _explanations(factory) == {}
    assert pub.calls == []


async def test_malformed_setting_touches_no_session(db, factory, pub, llm_on, monkeypatch, caplog):
    """A malformed LLM_* value returns before the session is touched (no flush, no rollback)."""
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "abc")
    await _seed(db, _episode("e1"))
    loaded = (await db.execute(select(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == "e1"))).scalar_one()
    sc = _site_channel()
    db.add(sc)

    with caplog.at_level("WARNING", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1"])

    assert any("invalid LLM settings" in r.getMessage() for r in caplog.records), "settings path not reached"
    assert sc in db.new, "the session was flushed or rolled back"
    assert loaded.severity == "warning"
    await db.commit()
    assert await _site_channel_keys(factory) == {"probe_temp"}
    assert await _explanations(factory) == {}
    assert pub.calls == []


async def test_publish_timeout_marks_failed_and_stops_at_budget(db, factory, llm_on, monkeypatch):
    """ADR-031 §3: one budget for the whole publish loop; ids after it are not attempted."""
    monkeypatch.setenv("LLM_PUBLISH_TIMEOUT_SECONDS", "0.05")
    attempted: list[str] = []

    async def hangs(routing_key, payload, *, attempt=0):
        attempted.append(payload.episode_id)
        await asyncio.Event().wait()  # never returns

    monkeypatch.setattr(explain_enqueue, "publish_json", hangs)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))

    # Outer bound so an unbounded publish fails the test instead of hanging it.
    await asyncio.wait_for(_enqueue(db, ["e1", "e2"]), timeout=10)

    assert attempted == ["e1"]
    rows = await _explanations(factory)
    assert set(rows) == {"e1", "e2"}
    for eid in ("e1", "e2"):
        assert (rows[eid].status, rows[eid].error) == ("failed", "publish_failed"), eid


class _RecordingGuard:
    """Factory of an async context manager that records whether it is held."""

    def __init__(self) -> None:
        self.held = False
        self.entered = 0

    def __call__(self):
        guard = self

        @asynccontextmanager
        async def _cm():
            assert not guard.held, "db_guard re-entered while held"
            guard.entered += 1
            guard.held = True
            try:
                yield
            finally:
                guard.held = False

        return _cm()


async def test_db_guard_wraps_db_phases_not_publish(db, factory, llm_on, monkeypatch):
    """ADR-031 §8: db_guard is held around each DB phase, never while publish_json is awaited."""
    guard = _RecordingGuard()
    held_at_publish: list[bool] = []
    held_at_insert: list[bool] = []
    fail_for: set[str] = set()
    real_insert = explain_enqueue._insert_pending

    async def spy_insert(*args, **kwargs):
        held_at_insert.append(guard.held)
        return await real_insert(*args, **kwargs)

    async def publisher(routing_key, payload, *, attempt=0):
        held_at_publish.append(guard.held)
        if payload.episode_id in fail_for:
            raise ConnectionError("broker down")

    monkeypatch.setattr(explain_enqueue, "_insert_pending", spy_insert)
    monkeypatch.setattr(explain_enqueue, "publish_json", publisher)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10), _episode("e3", onset_min=20))

    async def enqueue(ids):
        await enqueue_explanations(
            db, tenant_id=TENANT, greenhouse_id=GH, episode_ids=ids, reason="live", db_guard=guard,
        )

    # All publishes succeed: one DB phase (the insert).
    await enqueue(["e1"])
    assert held_at_insert == [True]
    assert held_at_publish == [False]
    assert guard.entered == 1
    assert (await _explanations(factory))["e1"].status == "pending"

    # A failing publish: the publish_failed phase enters the guard again.
    fail_for.add("e2")
    await enqueue(["e2", "e3"])
    assert held_at_insert == [True, True]
    assert held_at_publish == [False, False, False]
    assert guard.entered == 3
    assert guard.held is False
    rows = await _explanations(factory)
    assert (rows["e2"].status, rows["e2"].error) == ("failed", "publish_failed")
    assert rows["e3"].status == "pending"


# --- ADR-031 §4: the enqueue filter is today's counted calls plus pending rows ---


async def test_enqueue_filters_by_calls_plus_pending(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "3")
    today = datetime.now(timezone.utc).date()
    await _seed(
        db,
        _episode("p0"), _episode("n1", onset_min=1), _episode("n2", onset_min=2), _episode("n3", onset_min=3),
        _episode("o1", tenant=OTHER), _episode("o2", tenant=OTHER, onset_min=1),
        _episode("o3", tenant=OTHER, onset_min=2),
        LlmDailyUsage(tenant_id=TENANT, day=today, calls=1),
    )
    await _seed(db, EpisodeExplanation(episode_id="p0", tenant_id=TENANT, greenhouse_id=GH, status="pending"))

    # 3 - (1 counted call + 1 pending row) leaves exactly one slot.
    await _enqueue(db, ["n1", "n2", "n3"])
    rows = await _explanations(factory)
    assert set(rows) == {"p0", "n1"}
    assert rows["n1"].status == "pending"
    assert [m.episode_id for _, m in pub.calls] == ["n1"]

    # Another tenant has no calls and no pending rows: all three fit.
    await _enqueue(db, ["o1", "o2", "o3"], tenant=OTHER)
    assert set(await _explanations(factory)) == {"p0", "n1", "o1", "o2", "o3"}


# --- ADR-035 §2: exactly one summary record per call ---

SUMMARY_PREFIX = "llm explain enqueue summary"


def _summaries(caplog) -> list:
    """The caplog records of the module's logger that are summary records."""
    return [
        r for r in caplog.records
        if r.name == explain_enqueue.logger.name and r.getMessage().startswith(SUMMARY_PREFIX)
    ]


def _fields(record) -> dict[str, str]:
    """Parse a summary record's rendered message: split on spaces, then on the first '='."""
    out: dict[str, str] = {}
    for token in record.getMessage().split(" "):
        if "=" in token:
            key, value = token.split("=", 1)
            out[key] = value
    return out


def _one_summary(caplog) -> tuple:
    recs = _summaries(caplog)
    assert len(recs) == 1, [r.getMessage() for r in recs]
    return recs[0], _fields(recs[0])


def _assert_fields(fields: dict[str, str], **expected) -> None:
    for key, value in expected.items():
        assert fields[key] == str(value), (key, fields[key], value)


async def _seed_daily_usage_and_pending(db, calls: int, *new_ids: str) -> None:
    today = datetime.now(timezone.utc).date()
    await _seed(
        db,
        _episode("p0"),
        *[_episode(eid, onset_min=i + 1) for i, eid in enumerate(new_ids)],
        LlmDailyUsage(tenant_id=TENANT, day=today, calls=calls),
    )
    await _seed(db, EpisodeExplanation(episode_id="p0", tenant_id=TENANT, greenhouse_id=GH, status="pending"))


async def test_summary_line_disabled(db, factory, pub, monkeypatch, caplog):
    monkeypatch.setenv("LLM_ENABLED", "false")
    await _seed(db, _episode("e1"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1"])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(
        f, tenant=TENANT, greenhouse=GH, reason="upload", outcome="disabled", enabled="false",
        offered=1, had_row="-", calls_today="-", inserted=0, published=0, publish_failed=0,
    )


async def test_summary_line_no_episodes(db, factory, pub, llm_on, caplog):
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, [])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="no_episodes", enabled="true", offered=0)


async def test_summary_line_all_had_row(db, factory, pub, llm_on, caplog):
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1", "e2"])
        caplog.clear()
        await _enqueue(db, ["e1", "e2"])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(
        f, outcome="nothing_new", offered=2, unknown_episode=0, had_row=2,
        cut_daily_cap="-", calls_today="-", pending="-", inserted=0,
    )


async def test_summary_line_daily_cap_reached(db, factory, pub, llm_on, monkeypatch, caplog):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "2")
    await _seed_daily_usage_and_pending(db, 1, "n1", "n2")
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["n1", "n2"], reason="upload")
    rec, f = _one_summary(caplog)
    assert rec.levelname == "WARNING"
    _assert_fields(
        f, outcome="daily_cap", offered=2, had_row=0, cut_daily_cap=2, calls_today=1, pending=1,
        daily_cap=2, inserted=0, published=0,
    )
    rows = await _explanations(factory)
    assert "n1" not in rows and "n2" not in rows
    assert pub.calls == []


async def test_summary_line_daily_cap_partial_cut(db, factory, pub, llm_on, monkeypatch, caplog):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "4")
    await _seed_daily_usage_and_pending(db, 2, "n1", "n2", "n3")
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["n1", "n2", "n3"])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "WARNING"
    _assert_fields(
        f, outcome="enqueued", cut_daily_cap=2, calls_today=2, pending=1, daily_cap=4,
        inserted=1, published=1,
    )


async def test_summary_line_normal_insert(db, factory, pub, llm_on, monkeypatch, caplog):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "50")
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1", "e2"], reason="live")
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(
        f, tenant=TENANT, greenhouse=GH, reason="live", outcome="enqueued", enabled="true", offered=2,
        unknown_episode=0, had_row=0, cut_upload_cap=0, cut_daily_cap=0, calls_today=0, pending=0,
        daily_cap=50, inserted=2, published=2, publish_failed=0,
    )


async def test_summary_line_upload_cap(db, factory, pub, llm_on, monkeypatch, caplog):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "1")
    await _seed(
        db, _episode("e1"), _episode("e2", onset_min=10), _episode("e3", onset_min=20), _episode("e4", onset_min=30),
    )
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1", "e2"], reason="upload")
        rec, f = _one_summary(caplog)
        assert rec.levelname == "INFO"
        _assert_fields(f, outcome="enqueued", cut_upload_cap=1, inserted=1)

        monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "0")
        caplog.clear()
        await _enqueue(db, ["e3", "e4"], reason="upload")
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="upload_cap", cut_upload_cap=2, cut_daily_cap=0, inserted=0)


async def test_summary_line_publish_failure(db, factory, llm_on, monkeypatch, caplog):
    pub = FakePublisher(fail_for={"e1"})
    monkeypatch.setattr(explain_enqueue, "publish_json", pub)
    await _seed(db, _episode("e1"), _episode("e2", onset_min=10))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1", "e2"])
    _rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="enqueued", inserted=2, published=1, publish_failed=1)

    # published != publish_failed: three inserted, one failing -> 2 vs 1.
    pub.fail_for.add("f1")
    await _seed(db, _episode("f1", onset_min=20), _episode("f2", onset_min=30), _episode("f3", onset_min=40))
    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1", "f2", "f3"])
    _rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="enqueued", inserted=3, published=2, publish_failed=1)


async def test_summary_line_unknown_episode(db, factory, pub, llm_on, caplog):
    await _seed(db, _episode("x1", tenant=OTHER))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["x1"])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="nothing_new", offered=1, unknown_episode=1, had_row=0)


async def test_summary_line_duplicate_ids_counted_once(db, factory, pub, llm_on, caplog):
    await _seed(db, _episode("e1"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1", "e1"])
    _rec, f = _one_summary(caplog)
    _assert_fields(f, offered=1, inserted=1)


async def test_summary_line_on_error_paths(db, factory, pub, llm_on, monkeypatch, caplog):
    await _seed(db, _episode("e1"))

    # Malformed settings: the WARNING stays, the summary follows at INFO.
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", "abc")
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1"])  # never raises
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="settings_invalid", enabled="-")
    assert any(
        r.levelname == "WARNING" and "invalid LLM settings" in r.getMessage() for r in caplog.records
    )

    # The insert phase raises: the WARNING stays, the summary follows at INFO.
    monkeypatch.delenv("LLM_MAX_SERIES_LEN")

    async def boom(db_, _settings, *, episode_ids, **_kw):
        await db_.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.id.in_(episode_ids)))
        raise RuntimeError("insert failed")

    monkeypatch.setattr(explain_enqueue, "_insert_pending", boom)
    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1"])  # never raises
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="insert_failed", inserted=0)
    assert any(
        r.levelname == "WARNING" and "llm explain enqueue failed" in r.getMessage() for r in caplog.records
    )


async def test_summary_line_carries_no_episode_ids(db, factory, llm_on, monkeypatch, caplog):
    marker = "ZZEPISODE"
    a, b, c, d = (f"{marker}-{n}" for n in ("a", "b", "c", "d"))
    pub = FakePublisher(fail_for={c})
    monkeypatch.setattr(explain_enqueue, "publish_json", pub)
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "3")
    await _seed(db, _episode(a), _episode(b, onset_min=1), _episode(c, onset_min=2), _episode(d, onset_min=3))

    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, [a])            # normal insert
        await _enqueue(db, [a])            # second enqueue of the same id
        await _enqueue(db, [b, c])         # publish failure for c (its row no longer pending)
        # Two pending rows (a, b) plus one counted call fill the cap of 3.
        await _seed(db, LlmDailyUsage(tenant_id=TENANT, day=datetime.now(timezone.utc).date(), calls=1))
        await _enqueue(db, [d])            # daily cap reached

    recs = _summaries(caplog)
    assert len(recs) == 4
    outcomes = [_fields(r)["outcome"] for r in recs]
    assert outcomes == ["enqueued", "nothing_new", "enqueued", "daily_cap"]
    assert _fields(recs[2])["publish_failed"] == "1"
    for r in recs:
        assert marker not in r.getMessage()
        assert marker not in repr(r.args)
    # The publish-failed WARNING does carry the id: it is not a summary record.
    assert any(marker in r.getMessage() for r in caplog.records if r not in recs)


# --- ADR-036 §2, §4: an upload re-queues failed and unknown rows ---


def _xrow(eid, status, **kw):
    return EpisodeExplanation(episode_id=eid, tenant_id=TENANT, greenhouse_id=GH, status=status, **kw)


async def _seed_five_rows(db):
    await _seed(
        db, _episode("f1"), _episode("f2", onset_min=1), _episode("u1", onset_min=2),
        _episode("x1", onset_min=3), _episode("p1", onset_min=4),
    )
    await _seed(
        db,
        _xrow("f1", "failed", error="boom"),
        _xrow("f2", "failed", error="publish_failed"),
        _xrow("u1", "unknown", evidence_hash="h1", unknown_reason="thin", raw_output="raw",
              evidence={"k": 1}, provider="anthropic", model="m"),
        _xrow("x1", "explained", likely_cause_code="sensor_fault", evidence_hash="h2"),
        _xrow("p1", "pending"),
    )


async def test_upload_requeues_failed_and_unknown_rows(db, factory, pub, llm_on):
    await _seed_five_rows(db)
    await _enqueue(db, ["f1", "f2", "u1", "x1", "p1"], reason="upload")
    rows = await _explanations(factory)
    for eid in ("f1", "f2", "u1"):
        assert (rows[eid].status, rows[eid].error) == ("pending", None), eid
    u1 = rows["u1"]
    assert (u1.evidence_hash, u1.unknown_reason, u1.raw_output, u1.evidence, u1.provider, u1.model) == (
        "h1", "thin", "raw", {"k": 1}, "anthropic", "m")
    x1 = rows["x1"]
    assert (x1.status, x1.likely_cause_code, x1.evidence_hash, x1.error) == (
        "explained", "sensor_fault", "h2", None)
    assert rows["p1"].status == "pending"
    assert [m.episode_id for _, m in pub.calls] == ["f1", "f2", "u1"]


async def test_live_enqueue_requeues_nothing(db, factory, pub, llm_on):
    await _seed_five_rows(db)
    before = {k: (r.status, r.error) for k, r in (await _explanations(factory)).items()}
    await _enqueue(db, ["f1", "f2", "u1", "x1", "p1"], reason="live")
    after = {k: (r.status, r.error) for k, r in (await _explanations(factory)).items()}
    assert after == before
    assert before["f1"] == ("failed", "boom") and before["u1"] == ("unknown", None)
    assert pub.calls == []


async def test_requeue_goes_after_new_rows_under_upload_cap(db, factory, pub, llm_on, monkeypatch):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "2")
    await _seed(db, *[_episode(e, onset_min=i) for i, e in enumerate(["r1", "n1", "r2", "n2"])])
    await _seed(db, _xrow("r1", "failed"), _xrow("r2", "failed"))
    await _enqueue(db, ["r1", "n1", "r2", "n2"])
    rows = await _explanations(factory)
    assert (rows["n1"].status, rows["n2"].status) == ("pending", "pending")
    assert (rows["r1"].status, rows["r2"].status) == ("failed", "failed")
    assert [m.episode_id for _, m in pub.calls] == ["n1", "n2"]

    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "3")
    pub.calls.clear()
    await _seed(db, *[_episode(e, onset_min=10 + i) for i, e in enumerate(["r3", "n3", "r4", "n4"])])
    await _seed(db, _xrow("r3", "failed"), _xrow("r4", "failed"))
    await _enqueue(db, ["r3", "n3", "r4", "n4"])
    rows = await _explanations(factory)
    assert [m.episode_id for _, m in pub.calls] == ["n3", "n4", "r3"]
    assert rows["r3"].status == "pending"
    assert rows["r4"].status == "failed"


async def test_requeue_respects_daily_filter_and_counts_as_pending(
    db, factory, pub, llm_on, monkeypatch, caplog,
):
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "3")
    await _seed_daily_usage_and_pending(db, 1, "r1", "r2")
    await _seed(db, _xrow("r1", "failed", error="boom"), _xrow("r2", "unknown"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["r1", "r2"])
    rows = await _explanations(factory)
    assert rows["r1"].status == "pending"
    assert rows["r2"].status == "unknown"
    assert [m.episode_id for _, m in pub.calls] == ["r1"]
    rec, f = _one_summary(caplog)
    assert rec.levelname == "WARNING"
    _assert_fields(f, cut_daily_cap=1, pending=1, requeued=1, inserted=0, outcome="enqueued")

    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["r2"])
    assert (await _explanations(factory))["r2"].status == "unknown"
    assert len(pub.calls) == 1
    _rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="daily_cap", pending=2, requeued=0)


async def test_requeue_publish_failure_marks_failed(db, factory, llm_on, monkeypatch, caplog):
    pub = FakePublisher(fail_for={"r1"})
    monkeypatch.setattr(explain_enqueue, "publish_json", pub)
    await _seed(db, _episode("r1"))
    await _seed(db, _xrow("r1", "unknown", evidence_hash="h1"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["r1"])
    row = (await _explanations(factory))["r1"]
    assert (row.status, row.error, row.evidence_hash) == ("failed", "publish_failed", "h1")
    _rec, f = _one_summary(caplog)
    _assert_fields(f, requeued=1, published=0, publish_failed=1)


async def test_summary_line_requeued_counts(db, factory, pub, llm_on, monkeypatch, caplog):
    await _seed(db, _episode("f1"), _episode("x1", onset_min=1), _episode("p1", onset_min=2),
                _episode("n1", onset_min=3))
    await _seed(db, _xrow("f1", "failed"), _xrow("x1", "explained"), _xrow("p1", "pending"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1", "x1", "p1", "n1"])
    rec, f = _one_summary(caplog)
    assert rec.levelname == "INFO"
    _assert_fields(f, outcome="enqueued", offered=4, had_row=2, inserted=1, requeued=1, published=2,
                   publish_failed=0)
    assert f["publish_failed"] == "0" and f["requeued"] == "1" and rec.getMessage().endswith("unknown_unchecked=0")

    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1", "x1", "p1", "n1"])
    _rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="nothing_new", had_row=4, inserted=0, requeued=0)

    monkeypatch.setenv("LLM_ENABLED", "false")
    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1", "x1", "p1", "n1"])
    _rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="disabled", requeued=0)


def _as_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


async def test_requeue_resets_created_at(db, factory, pub, llm_on):
    old = datetime.now(timezone.utc) - timedelta(days=2)
    await _seed(db, _episode("f1"), _episode("x1", onset_min=1))
    await _seed(db, _xrow("f1", "failed", created_at=old), _xrow("x1", "explained", created_at=old))
    await _enqueue(db, ["f1", "x1"])
    rows = await _explanations(factory)
    assert rows["f1"].status == "pending"
    now = datetime.now(timezone.utc)
    assert now - timedelta(minutes=5) <= _as_utc(rows["f1"].created_at) <= now + timedelta(minutes=1)
    assert abs(_as_utc(rows["x1"].created_at) - old) < timedelta(seconds=1)


async def test_requeue_skips_row_changed_since_the_read(db, factory, pub, llm_on, monkeypatch, caplog):
    """The UPDATE's status condition: a row that became explained after the read is not re-queued.

    SQLite allows one writer, so the concurrent change is run on the same
    connection, just before the re-queue UPDATE reaches the database.
    """
    from sqlalchemy import update as sa_update
    from sqlalchemy.sql.dml import Update

    await _seed(db, _episode("r1"))
    await _seed(db, _xrow("r1", "failed", error="boom"))
    real_execute = db.execute
    fired: list[bool] = []

    async def execute(stmt, *args, **kwargs):
        if isinstance(stmt, Update) and stmt.table.name == "episode_explanations" and not fired:
            fired.append(True)
            await real_execute(
                sa_update(EpisodeExplanation)
                .where(EpisodeExplanation.episode_id == "r1")
                .values(status="explained", likely_cause_code="sensor_fault", error=None)
            )
        return await real_execute(stmt, *args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["r1"])
    assert fired == [True], "the re-queue UPDATE was not reached"
    row = (await _explanations(factory))["r1"]
    assert (row.status, row.likely_cause_code) == ("explained", "sensor_fault")
    assert pub.calls == []
    _rec, f = _one_summary(caplog)
    _assert_fields(f, requeued=0, inserted=0, published=0)


# --- ADR-037 §2, §3: an unknown row is re-queued only when its evidence changed ---


async def _current_hash(factory, eid: str) -> str:
    """The evidence hash the consumer would compute now (real builder and hash)."""
    async with factory() as session:
        pack = await build_f1_evidence(session, episode_id=eid, tenant_id=TENANT, greenhouse_id=GH)
    return evidence_hash(pack.hash_json())


@pytest.fixture
def builds(monkeypatch) -> list[str]:
    """Replace explain_enqueue.build_f1_evidence with a recording wrapper of the real one."""
    seen: list[str] = []

    async def recording(db_, *, episode_id, tenant_id, greenhouse_id):
        seen.append(episode_id)
        return await build_f1_evidence(db_, episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)

    monkeypatch.setattr(explain_enqueue, "build_f1_evidence", recording)
    return seen


async def _seed_shape(db, factory, *, new=(), failed=(), unchanged=(), changed=(), start=0, **row_kw):
    """Seed episodes and rows: no row / failed / unknown with the current hash / unknown with 'stale'.

    Returns the seeded hash of each unchanged row.
    """
    all_ids = [*new, *failed, *unchanged, *changed]
    await _seed(db, *[_episode(eid, onset_min=start + i) for i, eid in enumerate(all_ids)])
    hashes = {eid: await _current_hash(factory, eid) for eid in unchanged}
    rows = [_xrow(eid, "failed", error="boom", **row_kw) for eid in failed]
    rows += [_xrow(eid, "unknown", evidence_hash=hashes[eid], **row_kw) for eid in unchanged]
    rows += [_xrow(eid, "unknown", evidence_hash="stale", **row_kw) for eid in changed]
    if rows:
        await _seed(db, *rows)
    return hashes


def _published(pub) -> list[str]:
    return [m.episode_id for _, m in pub.calls]


async def _change_episode(factory, eid: str) -> None:
    """Change the evidence: end_ts to onset + 3 hours (as the consumer tests do)."""
    from sqlalchemy import update as sa_update

    async with factory() as s:
        onset = (await s.execute(
            select(AnomalyEpisodeRecord.onset_ts).where(AnomalyEpisodeRecord.id == eid)
        )).scalar_one()
        await s.execute(
            sa_update(AnomalyEpisodeRecord).where(AnomalyEpisodeRecord.id == eid)
            .values(end_ts=onset + timedelta(hours=3))
        )
        await s.commit()


async def test_unknown_unchanged_evidence_is_not_requeued(db, factory, pub, llm_on, builds, caplog):
    old = datetime.now(timezone.utc) - timedelta(days=2)
    hashes = await _seed_shape(db, factory, unchanged=["uu"], created_at=old)
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["uu"])
    row = (await _explanations(factory))["uu"]
    assert (row.status, row.evidence_hash) == ("unknown", hashes["uu"])
    assert abs(_as_utc(row.created_at) - old) < timedelta(seconds=1)
    assert pub.calls == []
    assert builds == ["uu"]
    _rec, f = _one_summary(caplog)
    _assert_fields(
        f, outcome="nothing_new", requeued=0, skipped_unknown_unchanged=1, requeued_unknown_changed=0,
        had_row=0, cut_upload_cap=0, cut_daily_cap=0, unknown_unchecked=0,
    )


async def test_unknown_changed_evidence_is_requeued(db, factory, pub, llm_on, caplog):
    await _seed_shape(db, factory, unchanged=["uu"])
    await _enqueue(db, ["uu"])
    assert pub.calls == []

    await _change_episode(factory, "uu")
    # The setup _enqueue above logs its own summary when the logger is at INFO
    # outside this block (log level left by another test, -o log_level=INFO):
    # read only the measured call's record.
    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["uu"])
    assert (await _explanations(factory))["uu"].status == "pending"
    assert _published(pub) == ["uu"]
    _rec, f = _one_summary(caplog)
    _assert_fields(
        f, outcome="enqueued", requeued=1, requeued_unknown_changed=1, requeued_failed=0,
        skipped_unknown_unchanged=0,
    )


async def test_failed_row_requeued_without_hash_check(db, factory, pub, llm_on, builds, caplog):
    await _seed(db, _episode("f1"))
    await _seed(db, _xrow("f1", "failed", error="boom", evidence_hash=await _current_hash(factory, "f1")))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1"])
    assert (await _explanations(factory))["f1"].status == "pending"
    assert _published(pub) == ["f1"]
    assert builds == []
    _rec, f = _one_summary(caplog)
    _assert_fields(f, requeued=1, requeued_failed=1, requeued_unknown_changed=0)


async def test_requeue_order_new_then_failed_then_changed_unknown(db, factory, pub, llm_on, builds, monkeypatch):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "3")
    await _seed_shape(db, factory, new=["n1"], failed=["f1", "f2"], unchanged=["uu"], changed=["c1", "c2"])
    await _enqueue(db, ["c1", "f1", "uu", "n1", "c2", "f2"])
    assert _published(pub) == ["n1", "f1", "f2"]
    rows = await _explanations(factory)
    assert [rows[e].status for e in ("c1", "c2", "uu")] == ["unknown"] * 3
    assert builds == []

    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "5")
    pub.calls.clear()
    await _seed_shape(
        db, factory, new=["n2"], failed=["f3", "f4"], unchanged=["uu2"], changed=["c3", "c4"], start=100,
    )
    await _enqueue(db, ["c3", "f3", "uu2", "n2", "c4", "f4"])
    assert _published(pub) == ["n2", "f3", "f4", "c3", "c4"]
    assert (await _explanations(factory))["uu2"].status == "unknown"


async def test_unknown_rows_compared_only_while_a_slot_is_free(
    db, factory, pub, llm_on, builds, monkeypatch, caplog,
):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "2")
    await _seed_shape(db, factory, new=["n1"], changed=["c1", "c2", "c3"], start=100)
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["c1", "c2", "c3", "n1"])
    assert _published(pub) == ["n1", "c1"]
    assert builds == ["c1"]
    _rec, f = _one_summary(caplog)
    _assert_fields(f, cut_upload_cap=2, inserted=1, requeued=1)

    # Daily filter: n1 and c1 are pending now; p0 adds one more and one call is
    # counted, so a cap of 5 leaves exactly one slot.
    monkeypatch.delenv("LLM_EXPLAIN_MAX_PER_UPLOAD")
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "5")
    await _seed_daily_usage_and_pending(db, 1, "d1", "d2")
    await _seed(db, _xrow("d1", "unknown", evidence_hash="stale"), _xrow("d2", "unknown", evidence_hash="stale"))
    pub.calls.clear()
    builds.clear()
    caplog.clear()
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["d1", "d2"])
    assert _published(pub) == ["d1"]
    assert (await _explanations(factory))["d2"].status == "unknown"
    assert builds == ["d1"]
    rec, f = _one_summary(caplog)
    assert rec.levelname == "WARNING"
    _assert_fields(f, cut_daily_cap=1, pending=3, calls_today=1, requeued=1, requeued_unknown_changed=1)


async def test_production_case_76_episodes(db, factory, pub, llm_on, builds, monkeypatch, caplog):
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "20")
    us = [f"u{i:02d}" for i in range(30)]
    cs = [f"c{i:02d}" for i in range(20)]
    ns = [f"n{i:02d}" for i in range(26)]
    hashes = await _seed_shape(db, factory, new=ns, unchanged=us, changed=cs)
    offered = [lst[i] for i in range(30) for lst in (us, cs, ns) if i < len(lst)]
    assert len(offered) == 76 and len(set(offered)) == 76

    async def call() -> tuple[list[str], dict[str, str]]:
        pub.calls.clear()
        builds.clear()
        caplog.clear()
        with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
            await _enqueue(db, offered)
        rows = await _explanations(factory)
        for u in us:
            assert (rows[u].status, rows[u].evidence_hash) == ("unknown", hashes[u]), u
        _rec, f = _one_summary(caplog)
        assert f["offered"] == "76"
        return _published(pub), f

    published1, f = await call()
    assert published1 == ns[:20]
    assert builds == []
    _assert_fields(
        f, inserted=20, requeued=0, cut_upload_cap=56, skipped_unknown_unchanged=0, unknown_unchecked=0,
        outcome="enqueued",
    )

    published2, f = await call()
    assert published2 == ns[20:] + cs[:14]
    _assert_fields(
        f, had_row=20, inserted=6, requeued=14, requeued_unknown_changed=14, requeued_failed=0,
        skipped_unknown_unchanged=14, cut_upload_cap=22,
    )

    published3, f = await call()
    assert published3 == cs[14:]
    _assert_fields(
        f, had_row=40, inserted=0, requeued=6, skipped_unknown_unchanged=30, cut_upload_cap=0, outcome="enqueued",
    )

    published4, f = await call()
    assert published4 == []
    _assert_fields(f, outcome="nothing_new", had_row=46, skipped_unknown_unchanged=30, requeued=0)

    every = published1 + published2 + published3 + published4
    assert sorted(every) == sorted(ns + cs)  # each new and changed id exactly once
    assert not set(every) & set(us)


async def test_evidence_check_bound(db, factory, pub, llm_on, builds, monkeypatch, caplog):
    monkeypatch.setattr(explain_enqueue, "_MAX_EVIDENCE_CHECKS", 2)
    unchanged = ["uu1", "uu2", "uu3", "uu4"]
    await _seed_shape(db, factory, unchanged=unchanged, changed=["c1"])
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, [*unchanged, "c1"])
    assert builds == ["uu1", "uu2"]
    assert pub.calls == []
    rows = await _explanations(factory)
    assert [rows[e].status for e in (*unchanged, "c1")] == ["unknown"] * 5
    _rec, f = _one_summary(caplog)
    _assert_fields(f, skipped_unknown_unchanged=2, unknown_unchecked=3, requeued=0)


async def test_unknown_row_without_hash_requeued_without_build(db, factory, pub, llm_on, builds, caplog):
    await _seed(db, _episode("u1"))
    await _seed(db, _xrow("u1", "unknown", evidence_hash=None))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["u1"])
    assert (await _explanations(factory))["u1"].status == "pending"
    assert _published(pub) == ["u1"]
    assert builds == []
    _rec, f = _one_summary(caplog)
    _assert_fields(f, requeued_unknown_changed=1, requeued=1)


async def test_evidence_check_error_skips_only_that_row(db, factory, pub, llm_on, monkeypatch, caplog):
    async def flaky(db_, *, episode_id, tenant_id, greenhouse_id):
        if episode_id == "b1":
            raise RuntimeError("evidence build failed")
        return await build_f1_evidence(db_, episode_id=episode_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id)

    monkeypatch.setattr(explain_enqueue, "build_f1_evidence", flaky)
    await _seed_shape(db, factory, new=["n1"], changed=["b1", "c1"])
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["b1", "c1", "n1"])
    assert _published(pub) == ["n1", "c1"]
    b1 = (await _explanations(factory))["b1"]
    assert (b1.status, b1.evidence_hash) == ("unknown", "stale")
    rec, f = _one_summary(caplog)
    _assert_fields(f, outcome="enqueued", inserted=1, requeued=1, unknown_unchecked=1)
    assert any(r.levelname == "WARNING" and r is not rec and r.exc_info for r in caplog.records)


async def test_live_enqueue_builds_no_pack(db, factory, pub, llm_on, builds, caplog):
    await _seed_five_rows(db)
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["f1", "f2", "u1", "x1", "p1"], reason="live")
    assert builds == []
    _rec, f = _one_summary(caplog)
    _assert_fields(
        f, reason="live", requeued_failed=0, requeued_unknown_changed=0, skipped_unknown_unchanged=0,
        unknown_unchecked=0,
    )


async def test_summary_line_new_counts_on_disabled_path(db, factory, pub, monkeypatch, caplog):
    monkeypatch.setenv("LLM_ENABLED", "false")
    await _seed(db, _episode("e1"))
    with caplog.at_level("INFO", logger=explain_enqueue.logger.name):
        await _enqueue(db, ["e1"])
    _rec, f = _one_summary(caplog)
    _assert_fields(
        f, outcome="disabled", requeued_failed=0, requeued_unknown_changed=0, skipped_unknown_unchanged=0,
        unknown_unchecked=0,
    )
