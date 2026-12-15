"""Knowledge-base search on SQLite: isolation, state filters, metadata filters, vector order (KB-3).

ADR-066 sections 6.4 and 8. Every test inserts rows directly and asserts on the
chunk ids the search functions return.
"""

from __future__ import annotations

import datetime
import math
from typing import Optional

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.kb_search import (
    KbFilters,
    build_kb_scope_conditions,
    fetch_kb_chunks_by_key,
    find_kb_chunks,
)
from src.db.models import KB_EMBEDDING_DIM, Base, KbChunk

T_A = "tenant_a"
T_B = "tenant_b"
GH_1 = "gh_1"
GH_2 = "gh_2"
MODEL = "hash-test"
VECTOR_COLLECTION = "sensor_relations"
NO_FILTERS = KbFilters()


def axis(index: int, sign: float = 1.0) -> list[float]:
    vector = [0.0] * KB_EMBEDDING_DIM
    vector[index] = sign
    return vector


def at_angle(degrees: float) -> list[float]:
    """Unit vector in the plane of axes 0 and 1; cosine distance to axis(0) is 1 - cos(angle)."""
    vector = [0.0] * KB_EMBEDDING_DIM
    vector[0] = math.cos(math.radians(degrees))
    vector[1] = math.sin(math.radians(degrees))
    return vector


QUERY = axis(0)


def make_chunk(
    chunk_id: str,
    *,
    tenant_id: Optional[str] = None,
    greenhouse_id: Optional[str] = None,
    collection: str = VECTOR_COLLECTION,
    review_status: str = "reviewed",
    licence_status: str = "checked",
    embedding: Optional[list[float]] = None,
    embedding_model: Optional[str] = MODEL,
    retired: bool = False,
    crop: Optional[str] = None,
    stage: Optional[str] = None,
    detector: Optional[str] = None,
    sensor_type: Optional[str] = None,
    updated_at: Optional[datetime.datetime] = None,
) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    reviewed = review_status == "reviewed"
    vector = embedding if embedding is not None else QUERY
    return KbChunk(
        scope_key=scope_key,
        chunk_id=chunk_id,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        collection=collection,
        title=f"title {chunk_id}",
        body=f"body {chunk_id}",
        source="test fixture",
        licence="own",
        licence_status=licence_status,
        text_origin="own",
        language="en",
        crop=crop,
        stage=stage,
        detector=detector,
        sensor_type=sensor_type,
        version=1,
        review_status=review_status,
        reviewed_by="reviewer" if reviewed else None,
        review_date=datetime.date(2026, 12, 1) if reviewed else None,
        stale_review=False,
        content_hash="0" * 64,
        text_hash="0" * 64,
        embedding=vector if embedding_model is not None else None,
        embedding_model=embedding_model,
        retired_at=datetime.datetime(2026, 12, 2, tzinfo=datetime.timezone.utc) if retired else None,
        updated_at=updated_at or datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc),
    )


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        yield db
    await engine.dispose()


async def add(session: AsyncSession, *chunks: KbChunk) -> None:
    session.add_all(chunks)
    await session.commit()


async def by_key(
    session: AsyncSession,
    tenant_id: str = T_A,
    greenhouse_id: Optional[str] = None,
    *,
    collection: str = VECTOR_COLLECTION,
    filters: KbFilters = NO_FILTERS,
    limit: int = 100,
    **switches,
) -> list[str]:
    rows = await fetch_kb_chunks_by_key(
        session, tenant_id=tenant_id, greenhouse_id=greenhouse_id, collection=collection,
        filters=filters, limit=limit, **switches,
    )
    return [row.chunk_id for row in rows]


async def by_vector(
    session: AsyncSession,
    tenant_id: str = T_A,
    greenhouse_id: Optional[str] = None,
    *,
    embedding: Optional[list[float]] = None,
    model: str = MODEL,
    filters: KbFilters = NO_FILTERS,
    k: int = 100,
    **switches,
) -> list[str]:
    pairs = await find_kb_chunks(
        session, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        embedding=embedding if embedding is not None else QUERY, embedding_model=model,
        collections=[VECTOR_COLLECTION], filters=filters, k=k, **switches,
    )
    return [chunk.chunk_id for chunk, _ in pairs]


@pytest.mark.parametrize("include_unreviewed", [False, True])
async def test_other_tenant_chunk_never_returned(session, include_unreviewed):
    await add(
        session,
        make_chunk("chunk_of_a", tenant_id=T_A),
        make_chunk("chunk_of_b", tenant_id=T_B),
    )
    switches = {"include_unreviewed": include_unreviewed}
    assert await by_key(session, T_A, **switches) == ["chunk_of_a"]
    assert await by_vector(session, T_A, **switches) == ["chunk_of_a"]
    assert await by_key(session, T_B, **switches) == ["chunk_of_b"]
    assert await by_vector(session, T_B, **switches) == ["chunk_of_b"]


async def test_other_greenhouse_chunk_never_returned(session):
    await add(
        session,
        make_chunk("tenant_wide", tenant_id=T_A),
        make_chunk("of_gh_1", tenant_id=T_A, greenhouse_id=GH_1),
        make_chunk("of_gh_2", tenant_id=T_A, greenhouse_id=GH_2),
    )
    for search in (by_key, by_vector):
        assert sorted(await search(session, T_A, GH_1)) == ["of_gh_1", "tenant_wide"]
        assert sorted(await search(session, T_A, GH_2)) == ["of_gh_2", "tenant_wide"]
        # No greenhouse given: only rows without a greenhouse match.
        assert await search(session, T_A, None) == ["tenant_wide"]


async def test_shared_chunk_returned_for_any_tenant(session):
    await add(session, make_chunk("shared_one"))
    for tenant in (T_A, T_B, "any_other_tenant"):
        for greenhouse in (None, GH_1):
            assert await by_key(session, tenant, greenhouse) == ["shared_one"]
            assert await by_vector(session, tenant, greenhouse) == ["shared_one"]


@pytest.mark.parametrize("tenant_id", [None, ""])
async def test_missing_tenant_raises(session, tenant_id):
    await add(session, make_chunk("shared_one"))
    with pytest.raises(ValueError):
        build_kb_scope_conditions(tenant_id, None)
    with pytest.raises(ValueError):
        await by_key(session, tenant_id)
    with pytest.raises(ValueError):
        await by_vector(session, tenant_id)
    with pytest.raises(TypeError):
        await fetch_kb_chunks_by_key(  # tenant_id is a required keyword argument
            session, greenhouse_id=None, collection=VECTOR_COLLECTION, filters=NO_FILTERS, limit=5,
        )


async def test_unreviewed_excluded_by_default_and_included_on_request(session):
    await add(
        session,
        make_chunk("reviewed_one"),
        make_chunk("unreviewed_one", review_status="unreviewed"),
    )
    for search in (by_key, by_vector):
        assert await search(session) == ["reviewed_one"]
        assert sorted(await search(session, include_unreviewed=True)) == [
            "reviewed_one", "unreviewed_one",
        ]


async def test_unchecked_licence_excluded_by_default_and_included_on_request(session):
    await add(
        session,
        make_chunk("licence_checked", licence_status="checked"),
        make_chunk("licence_unchecked", licence_status="unchecked"),
    )
    for search in (by_key, by_vector):
        assert await search(session) == ["licence_checked"]
        # The review switch does not open the licence gate.
        assert await search(session, include_unreviewed=True) == ["licence_checked"]
        assert sorted(await search(session, include_unchecked_licence=True)) == [
            "licence_checked", "licence_unchecked",
        ]
    # And the licence switch does not open the review gate.
    await add(session, make_chunk("unreviewed_unchecked", review_status="unreviewed",
                                  licence_status="unchecked"))
    for search in (by_key, by_vector):
        assert "unreviewed_unchecked" not in await search(session, include_unchecked_licence=True)
        assert "unreviewed_unchecked" in await search(
            session, include_unreviewed=True, include_unchecked_licence=True
        )


async def test_rejected_never_returned(session):
    await add(session, make_chunk("ok"), make_chunk("rejected_one", review_status="rejected"))
    for search in (by_key, by_vector):
        for include_unreviewed in (False, True):
            assert await search(
                session, include_unreviewed=include_unreviewed, include_unchecked_licence=True
            ) == ["ok"]


async def test_retired_never_returned(session):
    await add(
        session,
        make_chunk("current"),
        make_chunk("retired_one", retired=True),
        make_chunk("retired_unreviewed", retired=True, review_status="unreviewed"),
    )
    for search in (by_key, by_vector):
        assert await search(session) == ["current"]
        assert await search(
            session, include_unreviewed=True, include_unchecked_licence=True
        ) == ["current"]


async def test_unknown_query_field_matches_only_null_chunks(session):
    await add(
        session,
        make_chunk("generic"),
        make_chunk("tomato_any_stage", crop="tomato"),
        make_chunk("tomato_flowering", crop="tomato", stage="flowering"),
        make_chunk("for_detector", detector="flatline"),
        make_chunk("for_humidity", sensor_type="relative_humidity"),
    )
    for search in (by_key, by_vector):
        # Every field unknown: only the chunk with all four fields NULL.
        assert await search(session, filters=KbFilters()) == ["generic"]
        # Crop known, stage unknown: the stage-specific rule is not returned.
        assert sorted(await search(session, filters=KbFilters(crop="tomato"))) == [
            "generic", "tomato_any_stage",
        ]


async def test_given_query_field_matches_null_and_equal_chunks(session):
    await add(
        session,
        make_chunk("generic"),
        make_chunk("tomato", crop="tomato"),
        make_chunk("cucumber", crop="cucumber"),
        make_chunk("tomato_flowering", crop="tomato", stage="flowering"),
        make_chunk("tomato_fruiting", crop="tomato", stage="fruiting"),
        make_chunk("flatline", detector="flatline"),
        make_chunk("spike", detector="spike"),
        make_chunk("humidity", sensor_type="relative_humidity"),
        make_chunk("co2", sensor_type="co2"),
    )
    filters = KbFilters(
        crop="tomato", stage="flowering", detector="flatline", sensor_type="relative_humidity"
    )
    expected = ["flatline", "generic", "humidity", "tomato", "tomato_flowering"]
    assert await by_key(session, filters=filters) == expected
    assert sorted(await by_vector(session, filters=filters)) == expected


async def test_other_embedding_model_never_compared(session):
    await add(
        session,
        make_chunk("same_model_far", embedding=axis(1), embedding_model=MODEL),
        make_chunk("other_model_exact", embedding=QUERY, embedding_model="other-model"),
    )
    pairs = await find_kb_chunks(
        session, tenant_id=T_A, greenhouse_id=None, embedding=QUERY, embedding_model=MODEL,
        collections=[VECTOR_COLLECTION], filters=NO_FILTERS, k=10,
    )
    assert [chunk.chunk_id for chunk, _ in pairs] == ["same_model_far"]
    assert await by_vector(session, model="other-model") == ["other_model_exact"]
    assert await by_vector(session, model="no-such-model") == []


async def test_rows_without_embedding_skipped_by_vector_search(session):
    await add(
        session,
        make_chunk("with_vector"),
        make_chunk("without_vector", embedding_model=None),
    )
    assert await by_vector(session) == ["with_vector"]
    # The row itself is a valid chunk: by key it is returned.
    assert await by_key(session) == ["with_vector", "without_vector"]


async def test_nearest_first_and_k_respected(session):
    # Inserted out of order; distances to axis(0) are 0, 1 - cos 30, 0.5, 1 and 2.
    await add(
        session,
        make_chunk("d_orthogonal", embedding=axis(1)),
        make_chunk("e_opposite", embedding=axis(0, -1.0)),
        make_chunk("b_at_30", embedding=at_angle(30)),
        make_chunk("a_exact", embedding=axis(0)),
        make_chunk("c_at_60", embedding=at_angle(60)),
    )
    pairs = await find_kb_chunks(
        session, tenant_id=T_A, greenhouse_id=None, embedding=QUERY, embedding_model=MODEL,
        collections=[VECTOR_COLLECTION], filters=NO_FILTERS, k=5,
    )
    assert [chunk.chunk_id for chunk, _ in pairs] == [
        "a_exact", "b_at_30", "c_at_60", "d_orthogonal", "e_opposite",
    ]
    expected = [0.0, 1 - math.cos(math.radians(30)), 0.5, 1.0, 2.0]
    assert [distance for _, distance in pairs] == pytest.approx(expected, abs=1e-9)
    assert await by_vector(session, k=3) == ["a_exact", "b_at_30", "c_at_60"]
    assert await by_vector(session, k=1) == ["a_exact"]
    # A query along axis 1 reverses the order of the first and fourth rows.
    assert (await by_vector(session, embedding=axis(1), k=2)) == ["d_orthogonal", "c_at_60"]


@pytest.mark.parametrize("length", [KB_EMBEDDING_DIM - 1, KB_EMBEDDING_DIM + 1, 3, 0])
async def test_wrong_query_dimension_raises(session, length):
    await add(session, make_chunk("shared_one"))
    with pytest.raises(ValueError, match="dimensions"):
        await find_kb_chunks(
            session, tenant_id=T_A, greenhouse_id=None, embedding=[1.0] * length,
            embedding_model=MODEL, collections=[VECTOR_COLLECTION], filters=NO_FILTERS, k=5,
        )
