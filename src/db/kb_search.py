"""Tenant-scoped search over the knowledge base ``kb_chunks`` (ADR-066 sections 6.4 and 8).

Retrieval filters by metadata first and then orders by cosine distance:

- ``build_kb_scope_conditions`` is the isolation and state filter. Every query of
  this module starts from it: a chunk of another tenant or greenhouse, a retired
  chunk, a rejected chunk, an unreviewed chunk (unless ``include_unreviewed``) and
  a chunk whose licence is not checked (unless ``include_unchecked_licence``) is
  never returned. The two switches are independent.
- ``build_kb_filter_conditions`` is the metadata filter of section 8 step 2.
- ``fetch_kb_chunks_by_key`` reads chunks without a vector.
- ``find_kb_chunks`` orders by cosine distance against rows of the same
  ``embedding_model`` only. On PostgreSQL it uses pgvector ``<=>`` as an exact
  scan (there is no vector index, section 5.3); elsewhere it scores in Python
  with ``compute_cosine_distance``, as ``vector_search.py`` does for incidents.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from sqlalchemy import ColumnElement, Float, String, bindparam, or_, select, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import KB_EMBEDDING_DIM, KbChunk
from src.db.vector_search import (
    PGVECTOR_COSINE_OPERATOR,
    SQLITE_CANDIDATE_LIMIT,
    compute_cosine_distance,
    is_postgres_session,
)

logger = logging.getLogger(__name__)

REVIEWED = "reviewed"
UNREVIEWED = "unreviewed"
LICENCE_CHECKED = "checked"

# On the JSON column of the non-PostgreSQL path a Python None is stored as the
# JSON text 'null', which is not SQL NULL; this literal excludes those rows too.
_JSON_NULL_TEXT = "null"

KbChunkDistancePair = tuple[KbChunk, float]


@dataclass(frozen=True)
class KbFilters:
    """The query's metadata; None means unknown (ADR-066 section 8 step 2)."""

    crop: Optional[str] = None
    stage: Optional[str] = None
    detector: Optional[str] = None
    sensor_type: Optional[str] = None


def build_kb_scope_conditions(
    tenant_id: str,
    greenhouse_id: Optional[str],
    *,
    include_unreviewed: bool = False,
    include_unchecked_licence: bool = False,
) -> list[ColumnElement[bool]]:
    """The conditions every knowledge-base query applies (ADR-066 sections 6.4, 8, 16).

    A shared chunk (tenant NULL) matches any tenant. With ``greenhouse_id`` None
    only chunks without a greenhouse match. ``rejected`` and retired chunks never
    match. Raises ``ValueError`` on an empty or None ``tenant_id``.
    """
    if not tenant_id or not isinstance(tenant_id, str):
        raise ValueError("tenant_id is required for a knowledge-base query")
    greenhouse_condition = (
        KbChunk.greenhouse_id.is_(None)
        if greenhouse_id is None
        else or_(KbChunk.greenhouse_id.is_(None), KbChunk.greenhouse_id == greenhouse_id)
    )
    review_condition = (
        KbChunk.review_status.in_((REVIEWED, UNREVIEWED))
        if include_unreviewed
        else KbChunk.review_status == REVIEWED
    )
    conditions: list[ColumnElement[bool]] = [
        or_(KbChunk.tenant_id.is_(None), KbChunk.tenant_id == tenant_id),
        greenhouse_condition,
        KbChunk.retired_at.is_(None),
        review_condition,
    ]
    if not include_unchecked_licence:
        conditions.append(KbChunk.licence_status == LICENCE_CHECKED)
    return conditions


def build_kb_filter_conditions(filters: KbFilters) -> list[ColumnElement[bool]]:
    """Per field: the chunk's value is NULL or equals the query's; unknown matches NULL only."""
    conditions: list[ColumnElement[bool]] = []
    for column, value in (
        (KbChunk.crop, filters.crop),
        (KbChunk.stage, filters.stage),
        (KbChunk.detector, filters.detector),
        (KbChunk.sensor_type, filters.sensor_type),
    ):
        if value is None:
            conditions.append(column.is_(None))
        else:
            conditions.append(or_(column.is_(None), column == value))
    return conditions


async def fetch_kb_chunks_by_key(
    session: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: Optional[str],
    collection: str,
    filters: KbFilters,
    limit: int,
    include_unreviewed: bool = False,
    include_unchecked_licence: bool = False,
    newest_first: bool = False,
) -> list[KbChunk]:
    """Chunks of one collection by filter, no vector; by chunk_id or newest first."""
    conditions = build_kb_scope_conditions(
        tenant_id,
        greenhouse_id,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )
    conditions.append(KbChunk.collection == collection)
    conditions.extend(build_kb_filter_conditions(filters))
    order = (
        (KbChunk.updated_at.desc(), KbChunk.chunk_id)
        if newest_first
        else (KbChunk.chunk_id, KbChunk.scope_key)
    )
    statement = select(KbChunk).where(*conditions).order_by(*order).limit(limit)
    return list((await session.scalars(statement)).all())


async def find_kb_chunks(
    session: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: Optional[str],
    embedding: Sequence[float],
    embedding_model: str,
    collections: Sequence[str],
    filters: KbFilters,
    k: int,
    include_unreviewed: bool = False,
    include_unchecked_licence: bool = False,
) -> list[KbChunkDistancePair]:
    """The k nearest chunks by cosine distance, nearest first, as (chunk, distance).

    Only rows with an embedding of ``embedding_model`` are compared. Raises
    ``ValueError`` when the query vector does not have ``KB_EMBEDDING_DIM`` components.
    """
    query_embedding = [float(component) for component in embedding]
    if len(query_embedding) != KB_EMBEDDING_DIM:
        raise ValueError(
            f"query embedding has {len(query_embedding)} dimensions, expected {KB_EMBEDDING_DIM}"
        )
    conditions = build_kb_scope_conditions(
        tenant_id,
        greenhouse_id,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )
    conditions.append(KbChunk.collection.in_(list(collections)))
    conditions.extend(build_kb_filter_conditions(filters))
    conditions.append(KbChunk.embedding.is_not(None))
    conditions.append(KbChunk.embedding_model == embedding_model)
    if is_postgres_session(session):
        return await _find_pgvector(session, conditions, query_embedding, k)
    return await _find_python(session, conditions, query_embedding, k)


async def _find_pgvector(
    session: AsyncSession,
    conditions: list[ColumnElement[bool]],
    query_embedding: list[float],
    k: int,
) -> list[KbChunkDistancePair]:
    """Exact pgvector cosine-distance scan (PostgreSQL only, no index: ADR-066 section 5.3)."""
    # Lazy import: pgvector is only required on the PostgreSQL path.
    from pgvector.sqlalchemy import Vector

    query_param = bindparam(
        "query_embedding", value=query_embedding, type_=Vector(len(query_embedding))
    )
    distance_column = (
        KbChunk.embedding.op(PGVECTOR_COSINE_OPERATOR, return_type=Float)(query_param)
    ).label("distance")
    statement = (
        select(KbChunk, distance_column)
        .where(*conditions)
        .order_by(distance_column, KbChunk.chunk_id, KbChunk.scope_key)
        .limit(k)
    )
    rows = (await session.execute(statement)).all()
    return [(chunk, float(distance)) for chunk, distance in rows]


async def _find_python(
    session: AsyncSession,
    conditions: list[ColumnElement[bool]],
    query_embedding: list[float],
    k: int,
) -> list[KbChunkDistancePair]:
    """Numpy cosine-distance fallback over the filtered rows (SQLite et al.)."""
    statement = (
        select(KbChunk)
        .where(*conditions, type_coerce(KbChunk.embedding, String()) != _JSON_NULL_TEXT)
        .limit(SQLITE_CANDIDATE_LIMIT)
    )
    candidates = (await session.scalars(statement)).all()
    if len(candidates) == SQLITE_CANDIDATE_LIMIT:
        logger.warning(
            "SQLite vector search hit the %d-candidate cap; results may be "
            "approximate. Use PostgreSQL/pgvector for large datasets.",
            SQLITE_CANDIDATE_LIMIT,
        )
    query_vector = np.asarray(query_embedding, dtype=np.float64)
    scored = [
        (
            chunk,
            compute_cosine_distance(query_vector, np.asarray(chunk.embedding, dtype=np.float64)),
        )
        for chunk in candidates
        if chunk.embedding is not None
    ]
    scored.sort(key=lambda pair: (pair[1], pair[0].chunk_id, pair[0].scope_key))
    return scored[: max(k, 0)]
