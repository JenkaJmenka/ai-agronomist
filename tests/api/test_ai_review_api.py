"""AI review routes (ADR-085 sections 5.2, 6, 12): POST and GET /api/feedback/episodes/{id}/ai-review.

``publish_json`` is faked (it records the message and the row status committed
at publish time). ``LlmGateway.complete`` is replaced by a counting fake in the
POST tests, so a provider call made anywhere during a request would be seen.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from typing import Any, AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.routes.ai_review import request_pending
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.db.models import Base, EpisodeAiReview
from src.db.session import get_db
from src.mq.schemas import LlmAiReviewMessage
from src.mq.topology import LLM_AI_REVIEW_QUEUE
from src.workers.llm_ai_review_consumer import handle_llm_ai_review
from tests.fixtures.llm.f1_harness import (
    GH,
    MAX_SERIES_LEN,
    TENANT,
    RecordingProvider,
    chan,
    episode,
    readings,
)

OTHER = "other_tenant"
GH2 = "gh_south_7"
EID = "ep-airapi-1"
KEY = {"X-API-Key": "secret-x"}
OTHER_KEY = {"X-API-Key": "secret-other"}
ROUTES = "src.api.routes.ai_review"
LABEL = "AI review, not a human agronomist"
MAX_AGE = LlmSettings().pending_max_age_seconds
ANSWER = {"verdict": "plausible_fault", "reason": "The reading stayed flat for an hour.",
          "confidence": "medium", "evidence_refs": ["ev1"]}
OLD_ANSWER = dict(verdict="likely_false_alarm", reason="An earlier answer.", confidence="high",
                  evidence_refs=["ev2"], model="old-model", prompt_version="old-prompt")
HIDDEN_KEYS = {"raw_output", "evidence", "evidence_hash"}


@pytest_asyncio.fixture
async def factory(tmp_path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # A file database: a second session sees only committed rows (publish-after-commit check).
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'air_api.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def session(factory) -> AsyncIterator[AsyncSession]:
    async with factory() as s:
        yield s


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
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


def _set_llm(monkeypatch, *, enabled: bool = True, review: bool = True) -> None:
    for name in ("LLM_PENDING_MAX_AGE_SECONDS", "LLM_PUBLISH_TIMEOUT_SECONDS", "LLM_DAILY_CALLS_PER_TENANT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_ENABLED", "true" if enabled else "false")
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", "true" if review else "false")
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(MAX_SERIES_LEN))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def llm_on(client, monkeypatch) -> None:
    """Both switches on, set after the app started (no reaper task in the test)."""
    _set_llm(monkeypatch)


@pytest.fixture
def provider_calls(monkeypatch) -> list[Any]:
    """Every ``LlmGateway.complete`` call made in the process while a test runs."""
    calls: list[Any] = []
    original = LlmGateway.complete

    async def counting_complete(self, request, *, tenant_id, greenhouse_id):
        calls.append(request)
        return await original(self, request, tenant_id=tenant_id, greenhouse_id=greenhouse_id)

    monkeypatch.setattr(LlmGateway, "complete", counting_complete)
    return calls


@pytest.fixture
def published(monkeypatch, factory) -> list[dict[str, Any]]:
    """Fake publish_json; records the message and the row status committed at publish time."""
    calls: list[dict[str, Any]] = []

    async def fake(routing_key, payload, *, attempt=0):
        async with factory() as other:
            row = (
                await other.execute(
                    select(EpisodeAiReview).where(EpisodeAiReview.episode_id == payload.episode_id)
                )
            ).scalar_one_or_none()
        calls.append({
            "routing_key": routing_key, "payload": payload,
            "committed_status": None if row is None else row.status,
        })

    monkeypatch.setattr(f"{ROUTES}.publish_json", fake)
    return calls


def _url(eid: str = EID) -> str:
    return f"/api/feedback/episodes/{eid}/ai-review"


def _params(tenant: str = TENANT, gh: str = GH) -> dict[str, str]:
    return {"tenant_id": tenant, "greenhouse_id": gh}


def _post(client: TestClient, eid: str = EID, headers: dict = KEY, **kw: str):
    return client.post(_url(eid), params=_params(**kw), headers=headers)


def _get(client: TestClient, eid: str = EID, headers: dict = KEY, **kw: str):
    return client.get(_url(eid), params=_params(**kw), headers=headers)


def _review(eid: str = EID, status: str = "pending", *, age_s: float = 0.0, **kw: Any) -> EpisodeAiReview:
    ts = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=age_s)
    return EpisodeAiReview(
        episode_id=eid, tenant_id=TENANT, greenhouse_id=GH, status=status,
        requested_at=kw.pop("requested_at", ts), created_at=ts, updated_at=ts, **kw,
    )


async def _seed(session: AsyncSession, *rows: Any, **episode_kw: Any) -> None:
    session.add_all([episode(id=EID, **episode_kw), *rows])
    await session.commit()


async def _rows(session: AsyncSession) -> list[EpisodeAiReview]:
    session.expire_all()
    return list((await session.execute(select(EpisodeAiReview))).scalars())


async def _row(session: AsyncSession, eid: str = EID) -> EpisodeAiReview | None:
    session.expire_all()
    return (
        await session.execute(select(EpisodeAiReview).where(EpisodeAiReview.episode_id == eid))
    ).scalar_one_or_none()


async def _age_row(session: AsyncSession, seconds: float, **values: Any) -> None:
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=seconds)
    await session.execute(
        update(EpisodeAiReview).where(EpisodeAiReview.episode_id == EID).values(updated_at=old, **values)
    )
    await session.commit()


# --------------------------------------------------------------------------- #
# POST
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("enabled", "review"), [(True, False), (False, True), (False, False)])
async def test_post_when_disabled_is_409_and_writes_nothing(
    session, client, published, provider_calls, monkeypatch, enabled, review
):
    await _seed(session)
    _set_llm(monkeypatch, enabled=enabled, review=review)

    r = _post(client)
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "ai_review_disabled"
    assert await _rows(session) == []
    assert published == []
    assert provider_calls == []

    # Precondition: with both switches on, the same request is accepted.
    _set_llm(monkeypatch)
    assert _post(client).status_code == 202
    assert len(published) == 1


async def test_post_when_disabled_keeps_an_existing_row(session, client, published, monkeypatch):
    await _seed(session, _review(status="failed", error="daily_cap"))
    _set_llm(monkeypatch, review=False)
    assert _post(client).status_code == 409
    row = await _row(session)
    assert (row.status, row.error) == ("failed", "daily_cap")
    assert published == []


async def test_post_creates_pending_and_publishes_once(
    session, client, llm_on, published, provider_calls, factory
):
    await _seed(session, chan("air_temp", quantity="air_temperature", unit="C"), *readings(["air_temp"]))
    before = dt.datetime.now(dt.timezone.utc)

    r = _post(client)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["label"] == LABEL
    assert (body["episode_id"], body["status"], body["error"]) == (EID, "pending", None)
    assert body["verdict"] is None and body["requested_at"] is not None
    # No provider call in the request (acceptance 2).
    assert provider_calls == []

    assert len(published) == 1
    call = published[0]
    assert call["routing_key"] == LLM_AI_REVIEW_QUEUE
    assert call["payload"] == LlmAiReviewMessage(episode_id=EID, tenant_id=TENANT, greenhouse_id=GH)
    assert call["committed_status"] == "pending"  # committed before the publish

    rows = await _rows(session)
    assert len(rows) == 1
    row = rows[0]
    assert (row.tenant_id, row.greenhouse_id, row.status) == (TENANT, GH, "pending")
    requested = row.requested_at.replace(tzinfo=dt.timezone.utc)
    assert before <= requested <= dt.datetime.now(dt.timezone.utc)

    # The consumer, not the request, makes the one call.
    provider = RecordingProvider(json.dumps(ANSWER))
    gw = LlmGateway(LlmSettings(enabled=True, pseudonym_key="k", max_series_len=MAX_SERIES_LEN, max_retries=0),
                    provider=provider)
    async with factory() as db:
        await handle_llm_ai_review(call["payload"], db, gateway=gw)
    assert provider.calls == 1 and len(provider_calls) == 1
    after = _get(client).json()
    assert (after["status"], after["verdict"]) == ("reviewed", "plausible_fault")


async def test_post_on_fresh_pending_does_not_publish_again(session, client, llm_on, published, provider_calls):
    await _seed(session)
    first = _post(client)
    assert first.status_code == 202
    row = await _row(session)
    before = (row.status, row.requested_at, row.updated_at)

    second = _post(client)
    assert second.status_code == 202
    assert second.json()["status"] == "pending"
    assert len(published) == 1
    row = await _row(session)
    assert (row.status, row.requested_at, row.updated_at) == before
    assert provider_calls == []


async def test_post_on_stale_pending_publishes_again(session, client, llm_on, published):
    await _seed(session)
    assert _post(client).status_code == 202
    await _age_row(session, MAX_AGE + 60)
    assert _get(client).json()["status"] == "failed"  # reads stale before the re-request

    r = _post(client)
    assert r.status_code == 202
    assert (r.json()["status"], r.json()["error"]) == ("pending", None)
    assert len(published) == 2
    row = await _row(session)
    assert row.status == "pending"
    age = dt.datetime.now(dt.timezone.utc) - row.updated_at.replace(tzinfo=dt.timezone.utc)
    assert age < dt.timedelta(seconds=60)


async def test_post_404_and_not_reviewable_409(session, client, llm_on, published, factory):
    session.add_all([
        episode(id=EID),
        episode(id="ep-drift", path="drift_watch", channel="c2"),
        episode(id="ep-synth", source=f"{SYNTHETIC_SOURCE_PREFIX}inject", channel="c3"),
    ])
    await session.commit()

    r = _post(client, eid="ep-unknown")
    assert r.status_code == 404
    r = _post(client, gh=GH2)  # the episode exists, in another greenhouse
    assert r.status_code == 404
    r = _post(client, eid="ep-drift")
    assert (r.status_code, r.json()["message"]) == (409, "not_reviewable")
    r = _post(client, eid="ep-synth")
    assert (r.status_code, r.json()["message"]) == (409, "not_reviewable")
    assert await _rows(session) == []
    assert published == []


@pytest.mark.parametrize("failure", ["raises", "times_out"])
async def test_publish_failure_marks_failed(session, client, llm_on, monkeypatch, failure):
    await _seed(session)
    monkeypatch.setenv("LLM_PUBLISH_TIMEOUT_SECONDS", "0.05")

    async def broken(routing_key, payload, *, attempt=0):
        if failure == "raises":
            raise ConnectionError("broker down")
        await asyncio.sleep(5)

    monkeypatch.setattr(f"{ROUTES}.publish_json", broken)
    r = _post(client)
    assert r.status_code == 503
    assert r.json()["message"] == "publish_failed"
    row = await _row(session)
    assert (row.status, row.error) == ("failed", "publish_failed")


async def test_publish_failure_does_not_overwrite_finished_row(session, client, llm_on, monkeypatch, factory):
    # The broker accepted the message before the publish failed for the route; the
    # consumer finished the row first. The publish_failed mark must leave it alone.
    await _seed(session)

    async def finished_then_broken(routing_key, payload, *, attempt=0):
        async with factory() as other:
            await other.execute(
                update(EpisodeAiReview)
                .where(EpisodeAiReview.episode_id == payload.episode_id)
                .values(status="reviewed", verdict=ANSWER["verdict"], reason=ANSWER["reason"], error=None)
            )
            await other.commit()
        raise ConnectionError("broker down")

    monkeypatch.setattr(f"{ROUTES}.publish_json", finished_then_broken)
    r = _post(client)
    assert r.status_code == 503
    assert r.json()["message"] == "publish_failed"
    row = await _row(session)
    assert (row.status, row.verdict, row.reason, row.error) == (
        "reviewed", ANSWER["verdict"], ANSWER["reason"], None
    )


async def test_publish_failure_mark_error_still_returns_503(session, client, llm_on, monkeypatch):
    # The publish_failed mark itself fails: the client still gets 503, never 500.
    await _seed(session)

    def broken_update(*args: Any, **kwargs: Any):
        raise SQLAlchemyError("mark write failed")

    async def broken(routing_key, payload, *, attempt=0):
        # request_pending has already run: only the mark write sees the broken update().
        monkeypatch.setattr(f"{ROUTES}.update", broken_update)
        raise ConnectionError("broker down")

    monkeypatch.setattr(f"{ROUTES}.publish_json", broken)
    r = _post(client)
    assert r.status_code == 503
    assert r.json()["message"] == "publish_failed"
    row = await _row(session)
    assert (row.status, row.error) == ("pending", None)


async def test_re_request_keeps_first_requested_at(session, client, llm_on, published):
    await _seed(session)
    first = _post(client)
    assert first.status_code == 202
    first_requested = (await _row(session)).requested_at
    assert first_requested is not None
    assert first.json()["requested_at"] is not None

    await _age_row(session, MAX_AGE + 60, status="reviewed", **{k: OLD_ANSWER[k] for k in ("verdict", "reason")})
    second = _post(client)
    assert second.status_code == 202
    assert second.json()["status"] == "pending"
    assert len(published) == 2
    row = await _row(session)
    assert row.requested_at == first_requested
    assert second.json()["requested_at"] == first.json()["requested_at"]


# --------------------------------------------------------------------------- #
# The pending transition, called directly (C5)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("seed_row", "expect_publish"),
    [
        ("fresh_pending", False),
        ("stale_pending", True),
        ("reviewed", True),
        ("failed", True),
        ("none", True),
    ],
)
async def test_pending_transition_is_conditional(session, seed_row, expect_publish):
    first = dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.timezone.utc)
    rows: list[Any] = []
    if seed_row == "fresh_pending":
        rows.append(_review(status="pending", age_s=10, requested_at=first))
    elif seed_row == "stale_pending":
        rows.append(_review(status="pending", age_s=MAX_AGE + 60, requested_at=first))
    elif seed_row == "reviewed":
        rows.append(_review(status="reviewed", age_s=10, requested_at=first, **OLD_ANSWER))
    elif seed_row == "failed":
        rows.append(_review(status="failed", age_s=10, requested_at=first, error="daily_cap"))
    await _seed(session, *rows)
    before = await _row(session)
    snap = None if before is None else {c.name: getattr(before, c.key) for c in EpisodeAiReview.__table__.columns}

    now = dt.datetime.now(dt.timezone.utc)
    publish = await request_pending(
        session, episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, now=now, pending_max_age_seconds=MAX_AGE
    )
    assert publish is expect_publish
    row = await _row(session)
    assert row.status == "pending"
    after = {c.name: getattr(row, c.key) for c in EpisodeAiReview.__table__.columns}
    if not expect_publish:
        assert after == snap  # nothing changed
        return
    assert row.error is None
    assert row.updated_at.replace(tzinfo=dt.timezone.utc) == now
    if seed_row == "none":
        assert row.requested_at.replace(tzinfo=dt.timezone.utc) == now
    else:
        assert row.requested_at.replace(tzinfo=dt.timezone.utc) == first  # never set by the UPDATE
    if seed_row == "reviewed":
        # The earlier answer stays in the row (the service restores it on unchanged evidence).
        assert (row.verdict, row.reason) == (OLD_ANSWER["verdict"], OLD_ANSWER["reason"])


async def test_pending_transition_ignores_another_tenant(session):
    await _seed(session, _review(status="reviewed", age_s=10))
    publish = await request_pending(
        session, episode_id=EID, tenant_id=OTHER, greenhouse_id=GH,
        now=dt.datetime.now(dt.timezone.utc), pending_max_age_seconds=MAX_AGE,
    )
    assert publish is False
    row = await _row(session)
    assert (row.tenant_id, row.status) == (TENANT, "reviewed")


# --------------------------------------------------------------------------- #
# GET
# --------------------------------------------------------------------------- #


async def test_get_returns_label_and_never_raw_output(session, client, llm_on, published):
    await _seed(session, _review(
        status="reviewed", raw_output="RAW MODEL TEXT", evidence={"episode": {"ref": "ev1"}},
        evidence_hash="a" * 64, **OLD_ANSWER,
    ))
    r = _get(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["label"] == LABEL
    assert HIDDEN_KEYS.isdisjoint(body)
    assert "RAW MODEL TEXT" not in r.text
    assert (body["verdict"], body["reason"], body["confidence"], body["evidence_refs"]) == (
        OLD_ANSWER["verdict"], OLD_ANSWER["reason"], OLD_ANSWER["confidence"], OLD_ANSWER["evidence_refs"])
    assert (body["model"], body["prompt_version"]) == ("old-model", "old-prompt")

    # The POST response is built by the same mapping.
    await _age_row(session, MAX_AGE + 60)
    p = _post(client)
    assert p.status_code == 202
    assert p.json()["label"] == LABEL
    assert HIDDEN_KEYS.isdisjoint(p.json())

    spec = client.get("/openapi.json").json()["components"]["schemas"]["AiReviewResponse"]["properties"]
    assert HIDDEN_KEYS.isdisjoint(spec)
    assert spec["label"]["default"] == LABEL


async def test_get_404_without_row(session, client, llm_on):
    await _seed(session)
    r = _get(client)
    assert r.status_code == 404
    # A row of the episode is not readable through another greenhouse.
    session.add(_review(status="reviewed", **OLD_ANSWER))
    await session.commit()
    assert _get(client).status_code == 200
    assert _get(client, gh=GH2).status_code == 404


@pytest.mark.parametrize(("status", "error"), [("failed", "daily_cap"), ("pending", None)])
async def test_get_failed_or_pending_row_hides_earlier_verdict(session, client, llm_on, status, error):
    await _seed(session, _review(status=status, error=error, unknown_reason="old reason", **OLD_ANSWER))
    body = _get(client).json()
    assert (body["status"], body["error"]) == (status, error)
    for key in ("verdict", "reason", "confidence", "evidence_refs", "model", "prompt_version", "unknown_reason"):
        assert body[key] is None, key
    assert body["label"] == LABEL

    # Precondition: the same answer is shown once the row is reviewed.
    await _age_row(session, 0, status="reviewed", error=None, unknown_reason=None)
    body = _get(client).json()
    assert body["status"] == "reviewed"
    assert (body["verdict"], body["reason"], body["confidence"], body["evidence_refs"]) == (
        OLD_ANSWER["verdict"], OLD_ANSWER["reason"], OLD_ANSWER["confidence"], OLD_ANSWER["evidence_refs"])


async def test_get_unknown_row_shows_reason_without_answer(session, client, llm_on):
    await _seed(session, _review(status="unknown", unknown_reason="ungrounded_output:schema",
                                 raw_output="not json", **OLD_ANSWER))
    body = _get(client).json()
    assert body["status"] == "unknown"
    assert body["unknown_reason"] == "ungrounded_output:schema"
    assert (body["model"], body["prompt_version"]) == ("old-model", "old-prompt")
    for key in ("verdict", "reason", "confidence", "evidence_refs"):
        assert body[key] is None, key


async def test_get_reports_stale_pending_as_failed(session, client, llm_on, published):
    await _seed(session, _review(status="pending", age_s=MAX_AGE + 60, **OLD_ANSWER))
    body = _get(client).json()
    assert (body["status"], body["error"]) == ("failed", "stale_pending")
    assert body["verdict"] is None
    row = await _row(session)
    assert (row.status, row.error) == ("pending", None)  # read only
    assert published == []

    # Precondition: a pending row inside the age reads pending.
    await _age_row(session, MAX_AGE - 60)
    assert _get(client).json()["status"] == "pending"


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #


async def test_routes_require_api_key_and_tenant_access(session, client, llm_on, published):
    await _seed(session, _review(status="reviewed", **OLD_ANSWER))
    for call in (_post, _get):
        assert call(client, headers={}).status_code == 401
        assert call(client, headers={"X-API-Key": "wrong"}).status_code == 401
        # A valid key of another tenant cannot reach this tenant's review.
        assert call(client, headers=OTHER_KEY).status_code == 403
    assert published == []
    row = await _row(session)
    assert row.status == "reviewed"
    # Precondition: the right key is accepted.
    assert _get(client).status_code == 200
