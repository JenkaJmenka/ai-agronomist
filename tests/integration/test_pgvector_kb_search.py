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
from typing import Optional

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


def _postgres_url() -> str:
    return os.environ.get("POSTGRES_TEST_URL", DEFAULT_POSTGRES_URL)


def vector_at(degrees: float, second_axis: int = 1) -> list[float]:
    vector = [0.0] * KB_EMBEDDING_DIM
    vector[0] = math.cos(math.radians(degrees))
    vector[second_axis] = math.sin(math.radians(degrees))
    return vector


def make_chunk(chunk_id: str, embedding: list[float], tenant_id: Optional[str] = None) -> KbChunk:
    return KbChunk(
        scope_key="shared" if tenant_id is None else f"t:{tenant_id}",
        chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=None, collection=COLLECTION,
        title=chunk_id, body=f"body {chunk_id}", source="test fixture", licence="own",
        licence_status="checked", text_origin="own", language="en", version=1,
        review_status="reviewed", reviewed_by="reviewer", review_date=datetime.date(2026, 12, 1),
        stale_review=False, content_hash="0" * 64, text_hash="0" * 64,
        embedding=embedding, embedding_model=MODEL,
    )


@pytest_asyncio.fixture
async def postgres_session() -> AsyncSession:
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
