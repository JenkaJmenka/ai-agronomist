"""PostgreSQL/pgvector integration tests for knowledge-base search (ADR-066 sections 5.3, 6.4; KB-3).

Opt-in: requires a live PostgreSQL with the pgvector extension.

Local:
  docker compose up -d postgres
  venv/bin/python -m pytest tests/integration/test_pgvector_kb_search.py -m postgres -q \\
    --override-ini="addopts="

CI: see .github/workflows/postgres-tests.yml
"""

from __future__ import annotations

import datetime
import math
import os
from typing import AsyncIterator, Optional

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.kb_search import KbFilters, fetch_kb_chunks_by_key, find_kb_chunks
from src.db.models import KB_EMBEDDING_DIM, Base, KbChunk
from src.db.vector_search import compute_cosine_distance, is_postgres_session

pytestmark = pytest.mark.postgres

DEFAULT_POSTGRES_URL = (
    "postgresql+asyncpg://postgres:postgres_dev_password@localhost:5432/"
    "greenhouse_monitoring"
)
MODEL = "hash-test"
COLLECTION = "sensor_relations"
PROFILE_COLLECTION = "greenhouse_profile"


def _postgres_url() -> str:
    return os.environ.get("POSTGRES_TEST_URL", DEFAULT_POSTGRES_URL)


def vector_at(degrees: float, second_axis: int = 1) -> list[float]:
    vector = [0.0] * KB_EMBEDDING_DIM
    vector[0] = math.cos(math.radians(degrees))
    vector[second_axis] = math.sin(math.radians(degrees))
    return vector


def make_chunk(
    chunk_id: str,
    embedding: list[float],
    tenant_id: Optional[str] = None,
    *,
    greenhouse_id: Optional[str] = None,
    detector: Optional[str] = None,
    sensor_type: Optional[str] = None,
    collection: str = COLLECTION,
) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    return KbChunk(
        scope_key=scope_key,
        chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id, collection=collection,
        detector=detector, sensor_type=sensor_type, title=chunk_id, body=f"body {chunk_id}", source="test fixture", licence="own",
        licence_status="checked", text_origin="own", language="en", version=1,
        review_status="reviewed", reviewed_by="reviewer", review_date=datetime.date(2026, 12, 1),
        stale_review=False, content_hash="0" * 64, text_hash="0" * 64,
        embedding=embedding, embedding_model=MODEL,
    )


@pytest_asyncio.fixture
async def postgres_session() -> AsyncIterator[AsyncSession]:
    """Async PostgreSQL session with the pgvector extension and every table."""
    url = _postgres_url()
    try:
        engine = create_async_engine(url, echo=False)
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:
        try:
            await engine.dispose()
        except Exception:
            pass
        pytest.skip(f"PostgreSQL setup failed: {exc}")

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def test_pgvector_order_equals_python_order(postgres_session: AsyncSession):
    assert is_postgres_session(postgres_session)
    # Distinct angles in two planes give distinct distances; inserted shuffled.
    angles = {"r_170": 170.0, "r_010": 10.0, "r_095": 95.0, "r_045": 45.0, "r_130": 130.0,
              "r_000": 0.0, "r_060": 60.0, "r_020": 20.0}
    rows = {
        chunk_id: vector_at(angle, second_axis=1 + index % 3)
        for index, (chunk_id, angle) in enumerate(angles.items())
    }
    postgres_session.add_all(make_chunk(chunk_id, vector) for chunk_id, vector in rows.items())
    await postgres_session.commit()

    query = vector_at(25.0)
    query_array = np.asarray(query, dtype=np.float64)
    python_distances = {
        chunk_id: compute_cosine_distance(query_array, np.asarray(vector, dtype=np.float64))
        for chunk_id, vector in rows.items()
    }
    python_order = sorted(python_distances, key=python_distances.__getitem__)

    pairs = await find_kb_chunks(
        postgres_session, tenant_id="tenant_a", greenhouse_id=None, embedding=query,
        embedding_model=MODEL, collections=[COLLECTION], filters=KbFilters(), k=len(rows),
    )
    assert [chunk.chunk_id for chunk, _ in pairs] == python_order
    for chunk, distance in pairs:
        assert distance == pytest.approx(python_distances[chunk.chunk_id], abs=1e-5)

    top3 = await find_kb_chunks(
        postgres_session, tenant_id="tenant_a", greenhouse_id=None, embedding=query,
        embedding_model=MODEL, collections=[COLLECTION], filters=KbFilters(), k=3,
    )
    assert [chunk.chunk_id for chunk, _ in top3] == python_order[:3]


async def test_pgvector_isolation_other_tenant_never_returned(postgres_session: AsyncSession):
    assert is_postgres_session(postgres_session)
    postgres_session.add_all([
        make_chunk("chunk_of_a", vector_at(30.0), tenant_id="tenant_a"),
        # Tenant B's chunk is the exact match of the query: it would rank first unscoped.
        make_chunk("chunk_of_b", vector_at(0.0), tenant_id="tenant_b"),
        make_chunk("shared_one", vector_at(60.0)),
    ])
    await postgres_session.commit()

    for include_unreviewed in (False, True):
        pairs = await find_kb_chunks(
            postgres_session, tenant_id="tenant_a", greenhouse_id=None, embedding=vector_at(0.0),
            embedding_model=MODEL, collections=[COLLECTION], filters=KbFilters(), k=10,
            include_unreviewed=include_unreviewed,
        )
        assert [chunk.chunk_id for chunk, _ in pairs] == ["chunk_of_a", "shared_one"]
        rows = await fetch_kb_chunks_by_key(
            postgres_session, tenant_id="tenant_a", greenhouse_id=None, collection=COLLECTION,
            filters=KbFilters(), limit=10, include_unreviewed=include_unreviewed,
        )
        assert [row.chunk_id for row in rows] == ["chunk_of_a", "shared_one"]

    pairs_b = await find_kb_chunks(
        postgres_session, tenant_id="tenant_b", greenhouse_id=None, embedding=vector_at(0.0),
        embedding_model=MODEL, collections=[COLLECTION], filters=KbFilters(), k=10,
    )
    assert [chunk.chunk_id for chunk, _ in pairs_b] == ["chunk_of_b", "shared_one"]


# ADR-067 D1 and D2 on PostgreSQL: the window function and the detector order run on pgvector too.


async def test_pgvector_most_specific_scope_wins_and_limits_count_distinct(
    postgres_session: AsyncSession,
):
    assert is_postgres_session(postgres_session)
    postgres_session.add_all([
        # By key, in the profile collection: one chunk_id in three scopes, another in
        # two, two more in one.
        make_chunk("key_a", vector_at(0.0), collection=PROFILE_COLLECTION),
        make_chunk("key_a", vector_at(0.0), tenant_id="tenant_a", collection=PROFILE_COLLECTION),
        make_chunk(
            "key_a", vector_at(0.0), tenant_id="tenant_a", greenhouse_id="gh_1",
            collection=PROFILE_COLLECTION,
        ),
        make_chunk("key_b", vector_at(0.0), collection=PROFILE_COLLECTION),
        make_chunk("key_b", vector_at(0.0), tenant_id="tenant_a", collection=PROFILE_COLLECTION),
        make_chunk("key_c", vector_at(0.0), collection=PROFILE_COLLECTION),
        make_chunk("key_d", vector_at(0.0), collection=PROFILE_COLLECTION),
    ])
    await postgres_session.commit()

    async def by_key(tenant: str, greenhouse: Optional[str], limit: int) -> list[tuple[str, str]]:
        rows = await fetch_kb_chunks_by_key(
            postgres_session, tenant_id=tenant, greenhouse_id=greenhouse,
            collection=PROFILE_COLLECTION, filters=KbFilters(), limit=limit,
        )
        return [(row.chunk_id, row.scope_key) for row in rows]

    assert await by_key("tenant_a", "gh_1", 3) == [
        ("key_a", "t:tenant_a|g:gh_1"), ("key_b", "t:tenant_a"), ("key_c", "shared"),
    ]
    assert await by_key("tenant_a", "gh_2", 1) == [("key_a", "t:tenant_a")]
    assert await by_key("tenant_a", None, 1) == [("key_a", "t:tenant_a")]
    assert await by_key("tenant_b", None, 1) == [("key_a", "shared")]

    # By vector, in the vector collection: the profile rows above are not compared.
    postgres_session.add_all([
        make_chunk("dup", vector_at(0.0)),
        make_chunk("dup", vector_at(60.0), tenant_id="tenant_a"),
        make_chunk("at_30", vector_at(30.0)),
        make_chunk("at_90", vector_at(90.0)),
    ])
    await postgres_session.commit()

    async def by_vector(tenant: str) -> list[tuple[str, str, float]]:
        pairs = await find_kb_chunks(
            postgres_session, tenant_id=tenant, greenhouse_id=None, embedding=vector_at(0.0),
            embedding_model=MODEL, collections=[COLLECTION], filters=KbFilters(), k=2,
        )
        return [(chunk.chunk_id, chunk.scope_key, distance) for chunk, distance in pairs]

    for_a = await by_vector("tenant_a")
    assert [(chunk_id, scope) for chunk_id, scope, _ in for_a] == [
        ("at_30", "shared"), ("dup", "t:tenant_a"),
    ]
    assert [distance for _, _, distance in for_a] == pytest.approx(
        [1 - math.cos(math.radians(30)), 0.5], abs=1e-5
    )
    for_b = await by_vector("tenant_b")
    assert [(chunk_id, scope) for chunk_id, scope, _ in for_b] == [
        ("dup", "shared"), ("at_30", "shared"),
    ]


async def test_pgvector_detector_rows_first_by_key(postgres_session: AsyncSession):
    assert is_postgres_session(postgres_session)
    generic = [f"a_generic_{n}" for n in range(5)]
    postgres_session.add_all([
        *(make_chunk(chunk_id, vector_at(0.0)) for chunk_id in generic),
        make_chunk("z_flatline", vector_at(0.0), detector="flatline"),
    ])
    await postgres_session.commit()

    rows = await fetch_kb_chunks_by_key(
        postgres_session, tenant_id="tenant_a", greenhouse_id=None, collection=COLLECTION,
        filters=KbFilters(detector="flatline"), limit=4,
    )
    assert [row.chunk_id for row in rows] == ["z_flatline", *generic[:3]]


async def test_pgvector_sensor_type_rows_first_by_key(postgres_session: AsyncSession):
    # ADR-103 section 6 on PostgreSQL: rows of the query's sensor_type come before
    # the detector's generic rows, though their chunk_ids sort later.
    assert is_postgres_session(postgres_session)
    generic = [f"playbooks/stuck#{slug}" for slug in ("a", "b", "c")]
    humidity = [f"playbooks/stuck-humidity#{slug}" for slug in ("a", "b")]
    assert max(generic) < min(humidity)
    postgres_session.add_all([
        *(make_chunk(chunk_id, vector_at(0.0), detector="stuck_tolerant") for chunk_id in generic),
        *(
            make_chunk(
                chunk_id, vector_at(0.0), detector="stuck_tolerant", sensor_type="relative_humidity"
            )
            for chunk_id in humidity
        ),
    ])
    await postgres_session.commit()

    async def by_key(limit: int) -> list[str]:
        rows = await fetch_kb_chunks_by_key(
            postgres_session, tenant_id="tenant_a", greenhouse_id=None, collection=COLLECTION,
            filters=KbFilters(detector="stuck_tolerant", sensor_type="relative_humidity"),
            limit=limit,
        )
        return [row.chunk_id for row in rows]

    assert await by_key(2) == humidity
    assert await by_key(5) == [*humidity, *generic]
