"""Knowledge-base review API through the app (ADR-066 section 15.3; task KB-5).

SQLite in memory, AUTH_ENABLED on. Keys: a reviewer key per tenant with the
scope ``kb_review``, one key of tenant_a without it, and one web key with it.
Every test inserts its own kb_chunks rows (vector NULL) and reads both tables
after the call.
"""

from __future__ import annotations

import datetime
from typing import Generator, Optional

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import (
    KB_REVIEW_SCOPE,
    clear_test_api_keys,
    register_test_api_key,
    register_test_web_api_key,
)
from src.api.main import app
from src.db.kb_search import KbFilters, fetch_kb_chunks_by_key
from src.db.models import Base, KbChunk, KbChunkReview
from src.db.session import get_db

T_A = "tenant_a"
T_B = "tenant_b"
REVIEWER_A = {"X-API-Key": "rev-a"}
PLAIN_A = {"X-API-Key": "plain-a"}
REVIEWER_A_KEY_ID = "test:tenant_a:rev-a"
REVIEWER_A_NAME = "kb-reviewer-a"
WEB_KEY = "web-rev"
REVIEWER_EMAIL = "agronomist@example.org"
HASH_1 = "1" * 64
HASH_2 = "2" * 64
LIST_URL = "/api/kb/review/chunks"


def chunk_url(row_id: str) -> str:
    return f"{LIST_URL}/{row_id}"


def decision_url(row_id: str) -> str:
    return f"{LIST_URL}/{row_id}/decision"


def make_row(
    row_id: str,
    *,
    tenant_id: Optional[str] = None,
    greenhouse_id: Optional[str] = None,
    collection: str = "crop_climate",
    review_status: str = "unreviewed",
    reviewed_by: Optional[str] = None,
    review_date: Optional[datetime.date] = None,
    licence_status: str = "checked",
    stale_review: bool = False,
    retired: bool = False,
    t_hash: str = HASH_1,
    chunk_id: Optional[str] = None,
) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    return KbChunk(
        id=row_id,
        scope_key=scope_key,
        chunk_id=chunk_id or f"{collection}/{row_id}#part",
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        collection=collection,
        title=f"Title {row_id}",
        body=f"Body text of {row_id}.",
        source="test fixture",
        licence="own" if licence_status == "checked" else "unknown",
        licence_status=licence_status,
        text_origin="own",
        language="en",
        version=1,
        review_status=review_status,
        reviewed_by=reviewed_by,
        review_date=review_date,
        stale_review=stale_review,
        content_hash="c" * 64,
        text_hash=t_hash,
        embedding=None,
        retired_at=(
            datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc) if retired else None
        ),
    )


@pytest_asyncio.fixture
async def db() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def client(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    async def override():
        yield db

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    scope = frozenset({KB_REVIEW_SCOPE})
    register_test_api_key(T_A, "rev-a", name=REVIEWER_A_NAME, scopes=scope)
    register_test_api_key(T_A, "plain-a", name="plain")
    register_test_api_key(T_B, "rev-b", name="kb-reviewer-b", scopes=scope)
    register_test_web_api_key(WEB_KEY, name="kb-review-web", scopes=scope)
    app.dependency_overrides[get_db] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


async def add(db: AsyncSession, *rows: KbChunk) -> None:
    db.add_all(rows)
    await db.commit()


async def fresh_row(db: AsyncSession, row_id: str) -> KbChunk:
    db.expire_all()
    return (
        await db.scalars(
            select(KbChunk).where(KbChunk.id == row_id).execution_options(populate_existing=True)
        )
    ).one()


async def records(db: AsyncSession) -> list[KbChunkReview]:
    db.expire_all()
    return list(
        (
            await db.scalars(
                select(KbChunkReview)
                .order_by(KbChunkReview.created_at)
                .execution_options(populate_existing=True)
            )
        ).all()
    )


async def record_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(KbChunkReview))


def decision_body(decision: str = "approve", t_hash: str = HASH_1, note: Optional[str] = None,
                  tenant_id: str = T_A) -> dict:
    body = {"tenant_id": tenant_id, "decision": decision, "text_hash": t_hash}
    if note is not None:
        body["note"] = note
    return body


def reviewer_headers(base: dict = REVIEWER_A, reviewer: str = REVIEWER_EMAIL) -> dict:
    return {**base, "X-Reviewer-Id": reviewer}


def listed_ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


async def test_routes_need_a_key(client: TestClient, db: AsyncSession) -> None:
    await add(db, make_row("s1"))
    assert client.get(LIST_URL, params={"tenant_id": T_A}).status_code == 401
    assert client.get(chunk_url("s1"), params={"tenant_id": T_A}).status_code == 401
    r = client.post(decision_url("s1"), json=decision_body(),
                    headers={"X-Reviewer-Id": REVIEWER_EMAIL})
    assert r.status_code == 401
    assert await record_count(db) == 0
    assert (await fresh_row(db, "s1")).review_status == "unreviewed"


async def test_routes_need_the_kb_review_scope(client: TestClient, db: AsyncSession) -> None:
    await add(db, make_row("s1"))
    responses = [
        client.get(LIST_URL, params={"tenant_id": T_A}, headers=PLAIN_A),
        client.get(chunk_url("s1"), params={"tenant_id": T_A}, headers=PLAIN_A),
        client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers(PLAIN_A)),
    ]
    assert [r.status_code for r in responses] == [403, 403, 403]
    for r in responses:
        assert KB_REVIEW_SCOPE in r.json()["message"]
    assert await record_count(db) == 0
    row = await fresh_row(db, "s1")
    assert (row.review_status, row.reviewed_by, row.reviewed_text_hash) == ("unreviewed", None, None)


async def test_list_filters_by_status_collection_and_licence_status(
    client: TestClient, db: AsyncSession
) -> None:
    await add(
        db,
        make_row("u1", collection="crop_climate", review_status="unreviewed"),
        make_row("r1", collection="crop_climate", review_status="reviewed",
                 reviewed_by="x", review_date=datetime.date(2026, 12, 1)),
        make_row("j1", collection="alert_playbooks", review_status="rejected"),
        make_row("lu", collection="alert_playbooks", licence_status="unchecked"),
        make_row("st", collection="alert_playbooks", stale_review=True),
    )
    params = {"tenant_id": T_A}
    assert sorted(listed_ids(client.get(LIST_URL, params=params, headers=REVIEWER_A))) == [
        "j1", "lu", "r1", "st", "u1"]
    assert listed_ids(client.get(
        LIST_URL, params={**params, "status": "reviewed"}, headers=REVIEWER_A)) == ["r1"]
    assert listed_ids(client.get(
        LIST_URL, params={**params, "status": "rejected"}, headers=REVIEWER_A)) == ["j1"]
    assert sorted(listed_ids(client.get(
        LIST_URL, params={**params, "collection": "crop_climate"}, headers=REVIEWER_A))) == [
        "r1", "u1"]
    assert listed_ids(client.get(
        LIST_URL, params={**params, "licence_status": "unchecked"}, headers=REVIEWER_A)) == ["lu"]
    assert listed_ids(client.get(
        LIST_URL, params={**params, "stale_only": "true"}, headers=REVIEWER_A)) == ["st"]
    combined = client.get(
        LIST_URL,
        params={**params, "status": "unreviewed", "collection": "alert_playbooks",
                "licence_status": "checked"},
        headers=REVIEWER_A,
    )
    assert listed_ids(combined) == ["st"]
    assert combined.json()["total"] == 1
    # Unknown values of the typed filters are refused.
    assert client.get(
        LIST_URL, params={**params, "status": "approved"}, headers=REVIEWER_A).status_code == 422
    assert client.get(
        LIST_URL, params={**params, "licence_status": "maybe"}, headers=REVIEWER_A
    ).status_code == 422


async def test_list_shows_shared_and_own_tenant_chunks_only(
    client: TestClient, db: AsyncSession
) -> None:
    await add(
        db,
        make_row("shared", chunk_id="crop_climate/a#1"),
        make_row("own", tenant_id=T_A, greenhouse_id="gh_1", collection="greenhouse_profile",
                 chunk_id="greenhouse_profile/a#1"),
        make_row("other", tenant_id=T_B, greenhouse_id="gh_1", collection="greenhouse_profile",
                 chunk_id="greenhouse_profile/b#1"),
    )
    response = client.get(LIST_URL, params={"tenant_id": T_A}, headers=REVIEWER_A)
    assert listed_ids(response) == ["shared", "own"]  # crop_climate < greenhouse_profile
    assert response.json()["total"] == 2
    scopes = {item["id"]: item["scope"] for item in response.json()["items"]}
    assert scopes == {"shared": "shared", "own": "site"}


async def test_list_excludes_retired_and_operator_verdicts(
    client: TestClient, db: AsyncSession
) -> None:
    await add(
        db,
        make_row("live"),
        make_row("retired", retired=True),
        make_row("verdict", tenant_id=T_A, collection="operator_verdicts"),
    )
    response = client.get(LIST_URL, params={"tenant_id": T_A}, headers=REVIEWER_A)
    assert listed_ids(response) == ["live"]
    assert response.json()["total"] == 1


async def test_list_total_is_not_capped_by_limit(client: TestClient, db: AsyncSession) -> None:
    await add(db, *(make_row(f"r{i}", chunk_id=f"crop_climate/c#{i}") for i in range(5)))
    first = client.get(LIST_URL, params={"tenant_id": T_A, "limit": 2}, headers=REVIEWER_A)
    assert listed_ids(first) == ["r0", "r1"]
    assert first.json()["total"] == 5
    page = client.get(
        LIST_URL, params={"tenant_id": T_A, "limit": 2, "offset": 4}, headers=REVIEWER_A)
    assert listed_ids(page) == ["r4"]
    assert page.json()["total"] == 5
    assert client.get(
        LIST_URL, params={"tenant_id": T_A, "limit": 201}, headers=REVIEWER_A).status_code == 422


async def test_get_returns_body_and_history_and_no_embedding(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1"))
    approve = client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers())
    assert approve.status_code == 200, approve.text
    reject = client.post(
        decision_url("s1"),
        json=decision_body("reject", note="contradicts the climate guide"),
        headers=reviewer_headers(reviewer="second@example.org"),
    )
    assert reject.status_code == 200, reject.text

    response = client.get(chunk_url("s1"), params={"tenant_id": T_A}, headers=REVIEWER_A)
    assert response.status_code == 200
    data = response.json()
    chunk = data["chunk"]
    assert chunk["id"] == "s1"
    assert chunk["body"] == "Body text of s1."
    assert chunk["text_hash"] == HASH_1
    assert chunk["review_status"] == "rejected"
    for forbidden in ("embedding", "content_hash", "tenant_id", "reviewed_text_hash"):
        assert forbidden not in chunk
    assert [event["action"] for event in data["history"]] == ["reject", "approve"]
    assert [event["reviewer_id"] for event in data["history"]] == [
        "second@example.org", REVIEWER_EMAIL]
    assert data["history"][0]["note"] == "contradicts the climate guide"
    for event in data["history"]:
        assert "credential_key_id" not in event and "credential_name" not in event


async def test_get_other_tenant_chunk_is_404(client: TestClient, db: AsyncSession) -> None:
    await add(db, make_row("theirs", tenant_id=T_B, collection="greenhouse_profile"))
    response = client.get(chunk_url("theirs"), params={"tenant_id": T_A}, headers=REVIEWER_A)
    assert response.status_code == 404
    assert response.json()["message"] == "Chunk not found"
    # The owner sees it, so the 404 above is the tenant rule and not a missing row.
    own = client.get(chunk_url("theirs"), params={"tenant_id": T_B}, headers={"X-API-Key": "rev-b"})
    assert own.status_code == 200
    missing = client.get(chunk_url("nope"), params={"tenant_id": T_A}, headers=REVIEWER_A)
    assert missing.status_code == 404


async def test_approve_sets_review_columns_and_writes_one_record(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1", stale_review=True))
    response = client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers(
        reviewer=f"  {REVIEWER_EMAIL}  "))
    assert response.status_code == 200, response.text
    today = datetime.datetime.now(datetime.timezone.utc).date()

    row = await fresh_row(db, "s1")
    assert row.review_status == "reviewed"
    assert row.reviewed_by == REVIEWER_EMAIL
    assert row.review_date == today
    assert row.reviewed_text_hash == HASH_1
    assert row.stale_review is False

    [record] = await records(db)
    assert record.chunk_row_id == "s1"
    assert record.action == "approve"
    assert record.previous_status == "unreviewed"
    assert record.new_status == "reviewed"
    assert record.reviewer_id == REVIEWER_EMAIL
    assert record.text_hash == HASH_1
    assert (record.scope_key, record.chunk_id, record.chunk_version) == (
        "shared", "crop_climate/s1#part", 1)

    data = response.json()
    assert data["chunk"]["review_status"] == "reviewed"
    assert data["chunk"]["reviewed_by"] == REVIEWER_EMAIL
    assert data["event"]["action"] == "approve"
    assert data["event"]["reviewer_id"] == REVIEWER_EMAIL


async def test_reject_without_note_is_422_and_with_note_sets_rejected(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1"))
    for body in (decision_body("reject"), decision_body("reject", note="   ")):
        response = client.post(decision_url("s1"), json=body, headers=reviewer_headers())
        assert response.status_code == 422
    assert await record_count(db) == 0
    assert (await fresh_row(db, "s1")).review_status == "unreviewed"

    response = client.post(
        decision_url("s1"), json=decision_body("reject", note="wrong threshold"),
        headers=reviewer_headers())
    assert response.status_code == 200, response.text
    row = await fresh_row(db, "s1")
    assert row.review_status == "rejected"
    assert row.reviewed_by == REVIEWER_EMAIL
    [record] = await records(db)
    assert (record.action, record.new_status, record.note) == (
        "reject", "rejected", "wrong threshold")


async def test_decision_with_other_text_hash_is_409_text_changed_and_writes_nothing(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1", t_hash=HASH_1))
    response = client.post(
        decision_url("s1"), json=decision_body(t_hash=HASH_2), headers=reviewer_headers())
    assert response.status_code == 409
    assert response.json()["message"] == {"reason": "text_changed"}
    row = await fresh_row(db, "s1")
    assert (row.review_status, row.reviewed_by, row.reviewed_text_hash, row.review_date) == (
        "unreviewed", None, None, None)
    assert await record_count(db) == 0


async def test_decision_without_reviewer_header_is_400_and_writes_nothing(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1"))
    for headers in (REVIEWER_A, reviewer_headers(reviewer="   "),
                    reviewer_headers(reviewer="x" * 256)):
        response = client.post(decision_url("s1"), json=decision_body(), headers=headers)
        assert response.status_code == 400
        assert "X-Reviewer-Id" in response.json()["message"]
    row = await fresh_row(db, "s1")
    assert (row.review_status, row.reviewed_by, row.reviewed_text_hash) == ("unreviewed", None, None)
    assert await record_count(db) == 0


async def test_decision_on_other_tenant_chunk_is_404_and_writes_nothing(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("theirs", tenant_id=T_B, collection="greenhouse_profile"))
    response = client.post(
        decision_url("theirs"), json=decision_body(), headers=reviewer_headers())
    assert response.status_code == 404
    assert response.json()["message"] == "Chunk not found"
    row = await fresh_row(db, "theirs")
    assert (row.review_status, row.reviewed_by, row.reviewed_text_hash) == ("unreviewed", None, None)
    assert await record_count(db) == 0


async def test_decision_on_retired_chunk_is_409_retired(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("old", retired=True))
    response = client.post(decision_url("old"), json=decision_body(), headers=reviewer_headers())
    assert response.status_code == 409
    assert response.json()["message"] == {"reason": "retired"}
    assert (await fresh_row(db, "old")).review_status == "unreviewed"
    assert await record_count(db) == 0


async def test_decision_on_operator_verdicts_chunk_is_409_not_reviewable(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("verdict", tenant_id=T_A, collection="operator_verdicts"))
    response = client.post(
        decision_url("verdict"), json=decision_body(), headers=reviewer_headers())
    assert response.status_code == 409
    assert response.json()["message"] == {"reason": "not_reviewable"}
    assert (await fresh_row(db, "verdict")).review_status == "unreviewed"
    assert await record_count(db) == 0


async def test_decision_leaves_content_hash_text_and_licence_untouched(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1", licence_status="unchecked"))
    before = await fresh_row(db, "s1")
    kept = ("content_hash", "text_hash", "body", "title", "source", "licence", "licence_status",
            "embedding", "embedding_model", "version", "collection")
    snapshot = {name: getattr(before, name) for name in kept}
    response = client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers())
    assert response.status_code == 200, response.text
    after = await fresh_row(db, "s1")
    assert after.review_status == "reviewed"
    assert {name: getattr(after, name) for name in kept} == snapshot
    assert snapshot["licence_status"] == "unchecked" and snapshot["content_hash"] == "c" * 64


async def test_second_decision_appends_a_second_record(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1"))
    first = client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers())
    assert first.status_code == 200, first.text
    second = client.post(
        decision_url("s1"), json=decision_body("reject", note="second thoughts"),
        headers=reviewer_headers())
    assert second.status_code == 200, second.text
    stored = await records(db)
    assert [(r.action, r.previous_status, r.new_status) for r in stored] == [
        ("approve", "unreviewed", "reviewed"),
        ("reject", "reviewed", "rejected"),
    ]
    assert len({r.id for r in stored}) == 2
    assert (await fresh_row(db, "s1")).review_status == "rejected"


async def test_record_holds_reviewer_credential_name_and_time(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1"))
    before = datetime.datetime.now(datetime.timezone.utc)
    response = client.post(
        decision_url("s1"), json=decision_body(note="fine"), headers=reviewer_headers())
    after = datetime.datetime.now(datetime.timezone.utc)
    assert response.status_code == 200, response.text
    [record] = await records(db)
    assert record.reviewer_id == REVIEWER_EMAIL
    assert record.credential_key_id == REVIEWER_A_KEY_ID
    assert record.credential_name == REVIEWER_A_NAME
    assert record.note == "fine"
    created = record.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=datetime.timezone.utc)
    assert before <= created <= after


async def test_approved_chunk_with_unchecked_licence_is_still_not_returned_by_search(
    client: TestClient, db: AsyncSession
) -> None:
    await add(db, make_row("s1", licence_status="unchecked"))
    response = client.post(decision_url("s1"), json=decision_body(), headers=reviewer_headers())
    assert response.status_code == 200, response.text
    db.expire_all()

    async def search(**switches) -> list[str]:
        found = await fetch_kb_chunks_by_key(
            db, tenant_id=T_A, greenhouse_id=None, collection="crop_climate",
            filters=KbFilters(), limit=10, **switches)
        return [row.id for row in found]

    assert await search() == []
    # Returned with the licence switch: the approve made it reviewed, so only the
    # licence gate holds it back.
    assert await search(include_unchecked_licence=True) == ["s1"]


async def test_web_credential_acts_for_the_tenant_of_x_tenant_id(
    client: TestClient, db: AsyncSession
) -> None:
    await add(
        db,
        make_row("site_a", tenant_id=T_A, collection="greenhouse_profile"),
        make_row("site_b", tenant_id=T_B, collection="greenhouse_profile"),
    )
    web_a = {"X-API-Key": WEB_KEY, "X-Tenant-Id": T_A}
    assert listed_ids(client.get(LIST_URL, params={"tenant_id": T_A}, headers=web_a)) == ["site_a"]

    mismatch = client.get(LIST_URL, params={"tenant_id": T_B}, headers=web_a)
    queue = client.get("/api/feedback/review-queue", params={"tenant_id": T_B}, headers=web_a)
    assert mismatch.status_code == queue.status_code
    assert mismatch.status_code == 403
