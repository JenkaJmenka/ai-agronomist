"""GET /api/feedback/review-queue and POST /api/feedback/episode-verdict (ADR-040 section 2)."""

from __future__ import annotations

import datetime as dt
from typing import Any, AsyncIterator, Generator, Optional

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.config import LATENT_DIM
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    EpisodeExplanation,
    EpisodeVerdict,
    Incident,
    LearningState,
)
from src.db.session import get_db

TENANT = "tenant_x"
OTHER = "other_tenant"
GH = "gh_x"
GH2 = "gh_y"
T0 = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
KEY = {"X-API-Key": "secret-x"}
OTHER_KEY = {"X-API-Key": "secret-other"}
QUEUE = "/api/feedback/review-queue"
VERDICT = "/api/feedback/episode-verdict"


def _record(
    rec_id: str,
    *,
    onset: dt.datetime,
    minutes: int = 15,
    path: str = "upload",
    source: Optional[str] = None,
    peak_score: Optional[float] = None,
    tenant_id: str = TENANT,
    greenhouse_id: str = GH,
    channel: Optional[str] = None,
) -> AnomalyEpisodeRecord:
    end = onset + dt.timedelta(minutes=minutes)
    chan = channel or f"ch_{rec_id}"
    return AnomalyEpisodeRecord(
        id=rec_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id, channel=chan,
        detector="statistical", fault_type="unknown", onset_ts=onset, end_ts=end,
        detected_ts=end, severity="warning", is_ongoing=False, path=path,
        source=source, peak_score=peak_score, channels=[chan],
    )


def _incident(
    inc_id: str,
    *,
    detected_at: dt.datetime,
    resolved: bool = False,
    greenhouse_id: str = GH,
    tags: Optional[list[str]] = None,
) -> Incident:
    return Incident(
        id=inc_id, tenant_id=TENANT, greenhouse_id=greenhouse_id, detected_at=detected_at,
        sequence=[[1.0, 2.0]], sequence_length=1, anomaly_score=0.7,
        embedding=[0.0] * LATENT_DIM, embedding_uncertainty=0.1, fault_type="spike_fault",
        root_cause="heater_failure", root_cause_details={"why": inc_id},
        resolved=resolved, tags=tags if tags is not None else [],
    )


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


def _make_client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-x")
    register_test_api_key(OTHER, "secret-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    yield from _make_client(session, monkeypatch)


def _queue(client: TestClient, **params: Any) -> dict[str, Any]:
    r = client.get(QUEUE, params={"tenant_id": TENANT, **params}, headers=KEY)
    assert r.status_code == 200, r.text
    return r.json()


def _verdict_body(episode_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "tenant_id": TENANT,
        "episode_id": episode_id,
        "is_true_anomaly": False,
        "operator_id": "op_1",
        "operator_confidence": 0.6,
        "pattern_type_observed": "sensor_glitch",
        "actual_root_cause": "loose cable",
    }
    body.update(overrides)
    return body


async def _verdict_rows(session: AsyncSession) -> list[EpisodeVerdict]:
    session.expire_all()
    return list((await session.execute(select(EpisodeVerdict))).scalars().all())


def _as_utc(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value)
    return parsed.replace(tzinfo=dt.timezone.utc) if parsed.tzinfo is None else parsed


@pytest.mark.asyncio
async def test_queue_lists_open_upload_episode_with_cause(session, client) -> None:
    session.add(_record("ep-1", onset=T0, peak_score=0.83))
    session.add(_record("ep-2", onset=T0 - dt.timedelta(hours=2)))
    await session.flush()
    session.add(
        EpisodeExplanation(
            episode_id="ep-1", tenant_id=TENANT, greenhouse_id=GH, status="explained",
            likely_cause_label="Vent stuck open", confidence="high",
        )
    )
    await session.commit()

    body = _queue(client)
    assert body["open_count"] == 2
    by_id = {item["id"]: item for item in body["items"]}
    assert set(by_id) == {"ep-1", "ep-2"}

    first = by_id["ep-1"]
    assert first["kind"] == "episode"
    assert _as_utc(first["detected_at"]) == T0
    assert _as_utc(first["end_ts"]) == T0 + dt.timedelta(minutes=15)
    assert first["anomaly_score"] == pytest.approx(0.83)
    assert first["explanation_status"] == "explained"
    assert first["likely_cause_label"] == "Vent stuck open"
    assert first["explanation_confidence"] == "high"
    assert first["channel"] == "ch_ep-1"
    assert first["detector"] == "statistical"

    second = by_id["ep-2"]
    assert second["anomaly_score"] is None
    assert second["explanation_status"] is None
    assert second["likely_cause_label"] is None
    assert second["explanation_confidence"] is None


@pytest.mark.asyncio
async def test_queue_excludes_live_drift_and_synthetic_rows(session, client) -> None:
    session.add_all([
        _record("live-1", onset=T0, path="live"),
        _record("drift-1", onset=T0, path="drift_watch"),
        _record("synth-1", onset=T0, source="synthetic:spike"),
        _record("ctrl-1", onset=T0 - dt.timedelta(hours=1), source="upload_csv"),
    ])
    await session.commit()

    body = _queue(client)
    assert [item["id"] for item in body["items"]] == ["ctrl-1"]
    assert body["open_count"] == 1


@pytest.mark.asyncio
async def test_queue_merges_incidents_and_episodes_newest_first(session, client) -> None:
    session.add_all([
        _incident("inc-a", detected_at=T0 + dt.timedelta(hours=4)),
        _incident("inc-b", detected_at=T0 + dt.timedelta(hours=2)),
        _incident("inc-resolved", detected_at=T0 + dt.timedelta(hours=5), resolved=True),
        _record("ep-a", onset=T0 + dt.timedelta(hours=3)),
        _record("ep-b", onset=T0 + dt.timedelta(hours=1)),
    ])
    await session.commit()

    body = _queue(client)
    items = body["items"]
    assert [item["id"] for item in items] == ["inc-a", "ep-a", "inc-b", "ep-b"]
    assert [item["kind"] for item in items] == ["incident", "episode", "incident", "episode"]
    times = [_as_utc(item["detected_at"]) for item in items]
    assert times == sorted(times, reverse=True)
    assert body["open_count"] == 4
    incident_items = [item for item in items if item["kind"] == "incident"]
    assert [item["root_cause_details"] for item in incident_items] == [
        {"why": "inc-a"}, {"why": "inc-b"},
    ]
    assert all(item["root_cause"] == "heater_failure" for item in incident_items)
    for item in items:
        assert "sequence" not in item
        assert "embedding" not in item


@pytest.mark.asyncio
async def test_queue_limit_and_open_count(session, client) -> None:
    # Times: episodes at 0..4 h, incidents at 2.5 h and 5 h.
    session.add_all([_record(f"ep-{i}", onset=T0 + dt.timedelta(hours=i)) for i in range(5)])
    session.add_all([
        _incident("inc-1", detected_at=T0 + dt.timedelta(hours=2, minutes=30)),
        _incident("inc-2", detected_at=T0 + dt.timedelta(hours=5)),
    ])
    await session.commit()

    body = _queue(client, limit=3)
    assert [item["id"] for item in body["items"]] == ["inc-2", "ep-4", "ep-3"]
    assert body["open_count"] == 7


@pytest.mark.asyncio
async def test_queue_greenhouse_filter(session, client) -> None:
    session.add_all([
        _record("ep-x", onset=T0, greenhouse_id=GH),
        _record("ep-y", onset=T0 + dt.timedelta(hours=1), greenhouse_id=GH2),
        _incident("inc-x", detected_at=T0, greenhouse_id=GH),
        _incident("inc-y", detected_at=T0, greenhouse_id=GH2),
    ])
    await session.commit()

    only_x = _queue(client, greenhouse_id=GH)
    assert {item["id"] for item in only_x["items"]} == {"ep-x", "inc-x"}
    assert {item["greenhouse_id"] for item in only_x["items"]} == {GH}
    assert only_x["open_count"] == 2

    both = _queue(client)
    assert {item["id"] for item in both["items"]} == {"ep-x", "ep-y", "inc-x", "inc-y"}
    assert both["open_count"] == 4


async def _count_queue_statements(session: AsyncSession, client: TestClient) -> tuple[int, int]:
    statements: list[str] = []

    def _on_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    sync_engine = session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _on_execute)
    try:
        body = _queue(client)
    finally:
        event.remove(sync_engine, "before_cursor_execute", _on_execute)
    return len(statements), len(body["items"])


async def _seed_with_explanations(session: AsyncSession, n: int, prefix: str) -> None:
    for i in range(n):
        session.add(_record(f"{prefix}-ep-{i}", onset=T0 + dt.timedelta(minutes=i)))
        session.add(_incident(f"{prefix}-inc-{i}", detected_at=T0 + dt.timedelta(minutes=i)))
    await session.flush()
    for i in range(n):
        session.add(
            EpisodeExplanation(
                episode_id=f"{prefix}-ep-{i}", tenant_id=TENANT, greenhouse_id=GH,
                status="explained", likely_cause_label="cause", confidence="low",
            )
        )
    await session.commit()


@pytest.mark.asyncio
async def test_queue_statement_count_does_not_grow_with_items(session, client) -> None:
    await _seed_with_explanations(session, 1, "a")
    small, small_items = await _count_queue_statements(session, client)
    assert small_items == 2

    await _seed_with_explanations(session, 5, "b")
    large, large_items = await _count_queue_statements(session, client)
    assert large_items == 12

    assert small == large
    assert large <= 4


@pytest.mark.asyncio
async def test_verdict_removes_episode_from_queue_and_stores_row(session, client) -> None:
    session.add_all([
        _record("ep-1", onset=T0, greenhouse_id=GH2),
        _record("ep-2", onset=T0 - dt.timedelta(hours=1)),
    ])
    await session.commit()
    before = _queue(client)
    assert {item["id"] for item in before["items"]} == {"ep-1", "ep-2"}

    r = client.post(VERDICT, json=_verdict_body("ep-1"), headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "verdict_recorded"
    assert body["episode_id"] == "ep-1"
    assert body["verdict"] == "false_positive"
    assert body["operator_id"] == "op_1"
    assert body["learning_triggered"] is False
    assert body["updated_at"]

    rows = await _verdict_rows(session)
    assert len(rows) == 1
    row = rows[0]
    assert (row.episode_id, row.tenant_id, row.greenhouse_id) == ("ep-1", TENANT, GH2)
    assert row.verdict == "false_positive"
    assert row.operator_id == "op_1"
    assert row.operator_confidence == pytest.approx(0.6)
    assert row.pattern_type_observed == "sensor_glitch"
    assert row.actual_root_cause == "loose cable"

    after = _queue(client)
    assert [item["id"] for item in after["items"]] == ["ep-2"]
    assert after["open_count"] == before["open_count"] - 1


@pytest.mark.asyncio
async def test_verdict_repost_overwrites_single_row(session, client) -> None:
    session.add(_record("ep-1", onset=T0))
    await session.commit()

    first = client.post(VERDICT, json=_verdict_body("ep-1"), headers=KEY)
    assert first.status_code == 200, first.text
    rows = await _verdict_rows(session)
    assert len(rows) == 1
    created_first = rows[0].created_at
    updated_first = rows[0].updated_at

    second = client.post(
        VERDICT,
        json=_verdict_body(
            "ep-1", is_true_anomaly=True, operator_id="op_2", operator_confidence=0.95,
            pattern_type_observed=None, actual_root_cause="heater fault",
        ),
        headers=KEY,
    )
    assert second.status_code == 200, second.text
    assert second.json()["verdict"] == "confirmed_anomaly"
    assert second.json()["operator_id"] == "op_2"

    rows = await _verdict_rows(session)
    assert len(rows) == 1
    row = rows[0]
    assert row.verdict == "confirmed_anomaly"
    assert row.operator_id == "op_2"
    assert row.operator_confidence == pytest.approx(0.95)
    assert row.pattern_type_observed is None
    assert row.actual_root_cause == "heater fault"
    assert row.created_at == created_first
    assert row.updated_at >= updated_first


@pytest.mark.asyncio
async def test_verdict_404_for_unknown_and_other_tenant_episode(session, client) -> None:
    session.add(_record("ep-other", onset=T0, tenant_id=OTHER))
    await session.commit()

    unknown = client.post(VERDICT, json=_verdict_body("no-such-episode"), headers=KEY)
    assert unknown.status_code == 404
    assert unknown.json()["message"] == "Episode not found"

    foreign = client.post(VERDICT, json=_verdict_body("ep-other"), headers=KEY)
    assert foreign.status_code == 404
    assert foreign.json()["message"] == "Episode not found"

    assert await _verdict_rows(session) == []


@pytest.mark.parametrize(
    ("path", "source", "reason_word"),
    [
        ("live", None, "live"),
        ("drift_watch", None, "drift_watch"),
        ("upload", "synthetic:spike", "synthetic"),
    ],
)
@pytest.mark.asyncio
async def test_verdict_409_for_rows_outside_the_queue(
    session, client, path, source, reason_word
) -> None:
    session.add(_record("ep-1", onset=T0, path=path, source=source))
    await session.commit()

    r = client.post(VERDICT, json=_verdict_body("ep-1"), headers=KEY)
    assert r.status_code == 409
    assert reason_word in r.json()["message"]
    assert await _verdict_rows(session) == []


@pytest.mark.asyncio
async def test_verdict_touches_no_incident_and_no_learning_state(session, client) -> None:
    session.add(_incident("inc-1", detected_at=T0, tags=["needs_review"]))
    session.add(_record("ep-1", onset=T0))
    await session.commit()

    r = client.post(VERDICT, json=_verdict_body("ep-1", is_true_anomaly=True), headers=KEY)
    assert r.status_code == 200, r.text
    assert len(await _verdict_rows(session)) == 1

    session.expire_all()
    incident = (
        await session.execute(select(Incident).where(Incident.id == "inc-1"))
    ).scalar_one()
    assert incident.resolved is False
    assert incident.resolved_at is None
    assert incident.tags == ["needs_review"]
    learning_rows = (
        await session.execute(select(func.count()).select_from(LearningState))
    ).scalar_one()
    assert learning_rows == 0


@pytest.mark.asyncio
async def test_queue_and_verdict_enforce_tenant(session, client) -> None:
    session.add(_record("ep-1", onset=T0))
    await session.commit()

    reference = client.get(
        "/api/incidents/open", params={"tenant_id": TENANT}, headers=OTHER_KEY
    )
    assert reference.status_code in (401, 403)

    queue = client.get(QUEUE, params={"tenant_id": TENANT}, headers=OTHER_KEY)
    assert queue.status_code == reference.status_code
    assert "ep-1" not in queue.text

    post = client.post(VERDICT, json=_verdict_body("ep-1"), headers=OTHER_KEY)
    assert post.status_code == reference.status_code
    assert await _verdict_rows(session) == []


@pytest.mark.asyncio
async def test_incidents_open_route_unchanged(session, client) -> None:
    session.add(_incident("inc-1", detected_at=T0))
    session.add(_record("ep-1", onset=T0))
    await session.commit()

    r = client.get("/api/incidents/open", params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    assert [item["id"] for item in body] == ["inc-1"]
    assert "resolved" in body[0]
    assert body[0]["resolved"] is False


# --- ADR-077 D3: the third verdict 'unclear' -------------------------------------------


def _body_without_bool(episode_id: str, **overrides: Any) -> dict[str, Any]:
    body = _verdict_body(episode_id, **overrides)
    del body["is_true_anomaly"]
    return body


@pytest.mark.asyncio
async def test_unclear_verdict_is_stored_and_closes_the_queue_item(session, client) -> None:
    session.add_all([
        _record("ep-1", onset=T0),
        _record("ep-2", onset=T0 - dt.timedelta(hours=1)),
    ])
    await session.commit()
    before = _queue(client)
    assert {item["id"] for item in before["items"]} == {"ep-1", "ep-2"}

    body = _body_without_bool("ep-1", verdict="unclear")
    assert "is_true_anomaly" not in body
    r = client.post(VERDICT, json=body, headers=KEY)
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "unclear"
    assert r.json()["episode_id"] == "ep-1"

    rows = await _verdict_rows(session)
    assert [(row.episode_id, row.verdict) for row in rows] == [("ep-1", "unclear")]

    after = _queue(client)
    assert [item["id"] for item in after["items"]] == ["ep-2"]
    assert after["open_count"] == before["open_count"] - 1


@pytest.mark.asyncio
async def test_verdict_request_needs_exactly_one_of_verdict_and_is_true_anomaly(
    session, client
) -> None:
    session.add(_record("ep-1", onset=T0))
    await session.commit()

    neither = _body_without_bool("ep-1")
    both = _verdict_body("ep-1", verdict="unclear", is_true_anomaly=True)
    unknown = _body_without_bool("ep-1", verdict="maybe")
    for case, body in (("neither", neither), ("both", both), ("unknown", unknown)):
        r = client.post(VERDICT, json=body, headers=KEY)
        assert r.status_code == 422, (case, r.status_code, r.text)
        assert await _verdict_rows(session) == [], case

    # The episode is still open: no rejected request closed it.
    assert [item["id"] for item in _queue(client)["items"]] == ["ep-1"]


@pytest.mark.asyncio
async def test_verdict_field_and_bool_store_the_same_values(session, client) -> None:
    session.add_all([_record(f"ep-{i}", onset=T0 - dt.timedelta(hours=i)) for i in range(4)])
    await session.commit()

    posts = {
        "ep-0": _body_without_bool("ep-0", verdict="confirmed_anomaly"),
        "ep-1": _verdict_body("ep-1", is_true_anomaly=True),
        "ep-2": _body_without_bool("ep-2", verdict="false_positive"),
        "ep-3": _verdict_body("ep-3", is_true_anomaly=False),
    }
    responses = {}
    for episode_id, body in posts.items():
        r = client.post(VERDICT, json=body, headers=KEY)
        assert r.status_code == 200, r.text
        responses[episode_id] = r.json()["verdict"]

    stored = {row.episode_id: row.verdict for row in await _verdict_rows(session)}
    assert stored == {
        "ep-0": "confirmed_anomaly",
        "ep-1": "confirmed_anomaly",
        "ep-2": "false_positive",
        "ep-3": "false_positive",
    }
    assert responses == stored
    assert stored["ep-0"] == stored["ep-1"]
    assert stored["ep-2"] == stored["ep-3"]
