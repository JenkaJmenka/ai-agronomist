"""Upload-only site -> review queue -> episode verdict, end to end (ADR-040 §2.1-§2.4, §2.6).

Every test uploads the real fixture ``native_dec_stuck_fault.csv`` (12 days at
5 minutes, the production Connext header) unmodified through the production
runner ``run_cold_run_upload`` with ``persist_db`` and the mock detector, into
one shared in-memory database per test (the setup of
``test_connext_roles_f1_e2e.py``). This file inserts no ``AnomalyEpisodeRecord``,
``Incident`` or ``EpisodeVerdict`` row: every episode row comes from the upload,
every verdict from ``POST /api/feedback/episode-verdict`` on ``src.api.main.app``.
``LLM_ENABLED`` stays unset, so the upload enqueues no explanation.

One upload takes about 1.5 s: one upload per test, two in the re-upload test.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.orchestrator_registry import clear_orchestrator_cache
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeVerdict, Incident, LearningState
from src.db.session import get_db
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import _mock_detector

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_dec_stuck_fault.csv"

# Ids of this file only (no other test uses them).
TENANT = "tenant_rq4_upload"
GH = "gh_rq4_north_3"
KEY = {"X-API-Key": "secret-rq4"}
QUEUE = "/api/feedback/review-queue"
VERDICT = "/api/feedback/episode-verdict"
QUEUE_PARAMS = {"tenant_id": TENANT, "greenhouse_id": GH, "limit": 200}
QUEUE_LIMIT = 200
# The fixture spans 14.12.2026 00:00 .. 26.12.2026 00:00 (test_connext_roles_f1_e2e.py:47).
PAGE_WINDOW = {
    "tenant_id": TENANT,
    "greenhouse_id": GH,
    "start": "2026-12-14T00:00:00+00:00",
    "end": "2026-12-26T23:59:59+00:00",
}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    monkeypatch.delenv("LLM_ENABLED", raising=False)  # the upload enqueues nothing


@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """One shared in-memory DB for the upload(s), the HTTP requests and the assertions."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def client(factory, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        async with factory() as s:
            yield s

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    clear_orchestrator_cache()
    register_test_api_key(TENANT, "secret-rq4")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()
    clear_orchestrator_cache()


async def _upload(factory) -> None:
    """The production upload path, fixture unmodified."""
    adapter = CSVAdapter({"filepath": str(FIXTURE)})
    adapter.connect()
    async with factory() as db:
        response, _ = await run_cold_run_upload(
            tmp_path=str(FIXTURE),
            adapter=adapter,
            detector=_mock_detector(),
            tenant_id=TENANT,
            greenhouse_id=GH,
            chunk_size=500,
            persist_db=db,
        )
        await db.commit()
    assert response.data_persisted is True


def _utc(value: dt.datetime) -> dt.datetime:
    """SQLite returns naive datetimes for timezone-aware columns; read them as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(dt.timezone.utc)


async def _upload_rows(factory) -> dict[str, AnomalyEpisodeRecord]:
    """Rows the queue must list (ADR-040 §2.2 minus the verdict rule), read from the DB."""
    async with factory() as db:
        rows = (
            await db.execute(
                select(AnomalyEpisodeRecord).where(
                    AnomalyEpisodeRecord.tenant_id == TENANT,
                    AnomalyEpisodeRecord.greenhouse_id == GH,
                    AnomalyEpisodeRecord.path == "upload",
                )
            )
        ).scalars().all()
    return {
        r.id: r for r in rows
        if r.source is None or not r.source.startswith(SYNTHETIC_SOURCE_PREFIX)
    }


async def _count(factory, model, column) -> int:
    async with factory() as db:
        return (
            await db.execute(select(func.count()).select_from(model).where(column == TENANT))
        ).scalar_one()


def _queue(client: TestClient) -> dict[str, Any]:
    r = client.get(QUEUE, params=QUEUE_PARAMS, headers=KEY)
    assert r.status_code == 200, r.text
    return r.json()


def _verdict(client: TestClient, episode_id: str) -> dict[str, Any]:
    r = client.post(
        VERDICT,
        json={
            "tenant_id": TENANT,
            "episode_id": episode_id,
            "is_true_anomaly": False,
            "operator_id": "op_rq4",
            "operator_confidence": 0.9,
            "pattern_type_observed": "stuck",
            "actual_root_cause": "sensor_cable",
        },
        headers=KEY,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["episode_id"] == episode_id
    assert body["verdict"] == "false_positive"
    return body


@pytest.mark.asyncio
async def test_upload_only_site_queue_lists_every_persisted_upload_episode(factory, client) -> None:
    await _upload(factory)

    # Premise (ADR-040 §2.4, ADR-014 row 23): upload writes no Incident.
    assert await _count(factory, Incident, Incident.tenant_id) == 0
    r = client.get(
        "/api/incidents/open", params={"tenant_id": TENANT, "greenhouse_id": GH}, headers=KEY
    )
    assert r.status_code == 200, r.text
    assert r.json() == []

    rows = await _upload_rows(factory)
    assert rows, "the upload persisted no upload episode row"
    if len(rows) > QUEUE_LIMIT:
        pytest.fail(
            f"fixture yields {len(rows)} upload episode rows, more than limit={QUEUE_LIMIT}: "
            "report the number, do not weaken the assertion"
        )

    body = _queue(client)
    items = body["items"]
    print(f"\n[RQ-4] review-queue items after one upload: {len(items)}")
    assert items
    assert {i["kind"] for i in items} == {"episode"}
    assert {i["id"] for i in items} == set(rows)
    assert len(items) == len(rows)
    assert body["open_count"] == len(rows)


@pytest.mark.asyncio
async def test_stuck_fault_episode_is_in_queue_without_a_score(factory, client) -> None:
    await _upload(factory)
    rows = await _upload_rows(factory)

    stuck = [i for i in _queue(client)["items"] if i["detector"] == "stuck_fault"]
    assert stuck, "no stuck_fault item in the queue"
    for item in stuck:
        assert item["anomaly_score"] is None, item
        assert item["severity"], item
        row = rows[item["id"]]
        assert row.detector == "stuck_fault"
        assert dt.datetime.fromisoformat(item["detected_at"]) == _utc(row.onset_ts), item


@pytest.mark.asyncio
async def test_page_record_ids_are_queue_ids(factory, client) -> None:
    await _upload(factory)

    queue_ids = {i["id"] for i in _queue(client)["items"]}
    r = client.get("/api/anomalies/episodes", params=PAGE_WINDOW, headers=KEY)
    assert r.status_code == 200, r.text
    record_ids = {e["record_id"] for e in r.json()["episodes"] if e.get("record_id") is not None}
    print(f"\n[RQ-4] page record_ids: {len(record_ids)}, queue ids: {len(queue_ids)}")
    assert record_ids, "the page shows no episode with a record_id"
    assert record_ids <= queue_ids, record_ids - queue_ids


@pytest.mark.asyncio
async def test_verdict_survives_reupload(factory, client) -> None:
    await _upload(factory)

    before = _queue(client)
    first_ids = {i["id"] for i in before["items"]}
    assert first_ids
    labelled = before["items"][0]["id"]
    _verdict(client, labelled)

    await _upload(factory)  # the same fixture again: upsert keeps the ids (ADR-040 §2.3)

    after = _queue(client)
    after_ids = {i["id"] for i in after["items"]}
    assert labelled not in after_ids
    assert first_ids - {labelled} <= after_ids, (first_ids - {labelled}) - after_ids
    async with factory() as db:
        verdicts = (await db.execute(select(EpisodeVerdict))).scalars().all()
    assert [v.episode_id for v in verdicts] == [labelled]
    assert after["open_count"] == before["open_count"] - 1


@pytest.mark.asyncio
async def test_episode_verdict_leaves_learning_untouched(factory, client) -> None:
    await _upload(factory)
    url = f"/api/feedback/learning-progress/{TENANT}"

    r_before = client.get(url, headers=KEY)
    assert r_before.status_code == 200, r_before.text
    items = _queue(client)["items"]
    assert items
    body = _verdict(client, items[0]["id"])
    assert body["learning_triggered"] is False
    r_after = client.get(url, headers=KEY)
    assert r_after.status_code == 200, r_after.text

    assert r_after.json() == r_before.json()
    assert await _count(factory, Incident, Incident.tenant_id) == 0
    assert await _count(factory, LearningState, LearningState.customer_id) == 0
