"""Retrieval for one alert: typed query, by-key chunks and vector top-k (ADR-066 sections 7 and 8).

The query is a ``KbQuery`` of enumerated or pattern-checked codes only. The text
that reaches an embedder is rendered from it by one fixed template, so no channel
key, value, id or free text, and no per-site chunk, is ever embedded at search
time (ADR-066 section 7, ADR-018 section 4.2).
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.kb.chunk_format import OPERATOR_VERDICTS_COLLECTION
from src.api.services.kb.embedder import Embedder
from src.db.kb_search import KbFilters, fetch_kb_chunks_by_key, find_kb_chunks
from src.db.models import KbChunk
from src.vendors.channel_vocabulary import QUANTITIES

PLAYBOOK_COLLECTION = "alert_playbooks"
PROFILE_COLLECTION = "greenhouse_profile"
VECTOR_COLLECTIONS: tuple[str, ...] = ("crop_climate", "sensor_relations", "fault_patterns")

CODE_PATTERN = r"^[a-z][a-z0-9_]*$"
MAX_CODE_CHARS = 64

DEFAULT_K = 6
DEFAULT_MAX_PLAYBOOK = 4
DEFAULT_MAX_PROFILE = 12
DEFAULT_MAX_VERDICTS = 5

# The one template the query text is rendered from. Every word of the rendered
# text is a word of this template, UNKNOWN_VALUE or a field value of the query.
QUERY_TEMPLATE = (
    "detector {detector}; sensor type {sensor_type}; fault label {fault_label}; "
    "crop {crop}; stage {stage}; period {period}; season {season}"
)
UNKNOWN_VALUE = "unknown"


class KbQuery(BaseModel):
    """What an alert asks the knowledge base: codes only, never free text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detector: str = Field(pattern=CODE_PATTERN, max_length=MAX_CODE_CHARS)
    sensor_type: Optional[str] = None
    fault_label: Optional[str] = Field(default=None, pattern=CODE_PATTERN, max_length=MAX_CODE_CHARS)
    crop: Optional[str] = Field(default=None, pattern=CODE_PATTERN, max_length=MAX_CODE_CHARS)
    stage: Optional[str] = Field(default=None, pattern=CODE_PATTERN, max_length=MAX_CODE_CHARS)
    period: Optional[Literal["day", "night"]] = None
    season: Optional[Literal["winter", "summer"]] = None

    @field_validator("sensor_type")
    @classmethod
    def _sensor_type_is_a_quantity(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and value not in QUANTITIES:
            raise ValueError(f"sensor_type {value!r} is not a quantity of QUANTITIES")
        return value

    def filters(self) -> KbFilters:
        return KbFilters(
            crop=self.crop, stage=self.stage, detector=self.detector, sensor_type=self.sensor_type
        )


def render_query_text(query: KbQuery) -> str:
    """The text embedded for ``query``: QUERY_TEMPLATE over the query's fields only."""
    values = {
        name: (value if value is not None else UNKNOWN_VALUE)
        for name, value in (
            ("detector", query.detector),
            ("sensor_type", query.sensor_type),
            ("fault_label", query.fault_label),
            ("crop", query.crop),
            ("stage", query.stage),
            ("period", query.period),
            ("season", query.season),
        )
    }
    return QUERY_TEMPLATE.format(**values)


class RetrievedItem(BaseModel):
    """One chunk of the retrieved set; ``citation`` is how an answer must cite it."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str
    version: int
    content_hash: str
    collection: str
    title: str
    body: str
    source: str
    licence: str
    licence_status: str
    review_status: str
    stale_review: bool
    distance: Optional[float]
    citation: str


class RetrievalResult(BaseModel):
    """The retrieved set of one call: by-key items first, then the vector items nearest first."""

    model_config = ConfigDict(frozen=True)

    items: list[RetrievedItem]


def citation_of(chunk_id: str, version: int) -> str:
    return f"{chunk_id}@{version}"


def _item(chunk: KbChunk, distance: Optional[float]) -> RetrievedItem:
    return RetrievedItem(
        chunk_id=chunk.chunk_id,
        version=chunk.version,
        content_hash=chunk.content_hash,
        collection=chunk.collection,
        title=chunk.title,
        body=chunk.body,
        source=chunk.source,
        licence=chunk.licence,
        licence_status=chunk.licence_status,
        review_status=chunk.review_status,
        stale_review=bool(chunk.stale_review),
        distance=distance,
        citation=citation_of(chunk.chunk_id, chunk.version),
    )


async def retrieve(
    session: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: Optional[str],
    query: KbQuery,
    embedder: Embedder,
    include_unreviewed: bool = False,
    include_unchecked_licence: bool = False,
    k: int = DEFAULT_K,
    max_playbook: int = DEFAULT_MAX_PLAYBOOK,
    max_profile: int = DEFAULT_MAX_PROFILE,
    max_verdicts: int = DEFAULT_MAX_VERDICTS,
) -> RetrievalResult:
    """The retrieved set for one alert (ADR-066 section 8 steps 1 to 5).

    By key: the detector's playbooks, the site's profile, the site's newest
    operator verdicts for the detector and quantity. By vector: the k nearest
    shared chunks of crop_climate, sensor_relations and fault_patterns, embedded
    with ``embedder`` and compared with rows of ``embedder.model_id`` only. The
    embedder sees ``render_query_text(query)`` and nothing else.
    """
    filters = query.filters()
    playbooks = await fetch_kb_chunks_by_key(
        session,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        collection=PLAYBOOK_COLLECTION,
        filters=filters,
        limit=max_playbook,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )
    profile = await fetch_kb_chunks_by_key(
        session,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        collection=PROFILE_COLLECTION,
        filters=filters,
        limit=max_profile,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )
    verdicts = await fetch_kb_chunks_by_key(
        session,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        collection=OPERATOR_VERDICTS_COLLECTION,
        filters=filters,
        limit=max_verdicts,
        newest_first=True,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )
    nearest = await find_kb_chunks(
        session,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        embedding=embedder.embed_query(render_query_text(query)),
        embedding_model=embedder.model_id,
        collections=VECTOR_COLLECTIONS,
        filters=filters,
        k=k,
        include_unreviewed=include_unreviewed,
        include_unchecked_licence=include_unchecked_licence,
    )

    items: list[RetrievedItem] = []
    seen: set[str] = set()
    candidates: list[tuple[KbChunk, Optional[float]]] = [
        *((chunk, None) for chunk in (*playbooks, *profile, *verdicts)),
        *nearest,
    ]
    for chunk, distance in candidates:
        if chunk.chunk_id in seen:
            continue
        seen.add(chunk.chunk_id)
        items.append(_item(chunk, distance))
    return RetrievalResult(items=items)
