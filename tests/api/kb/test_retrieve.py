"""Retrieval for one alert: KbQuery, the query text, by-key and vector steps (ADR-066 sections 7, 8; KB-3)."""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from typing import Optional

import pytest
from pydantic import ValidationError

from src.api.services.kb.embedder import HashTestEmbedder
from src.api.services.kb.ingest import ingest_directory, load_directory
from src.api.services.kb.retrieve import (
    DEFAULT_MAX_PLAYBOOK,
    QUERY_TEMPLATE,
    UNKNOWN_VALUE,
    KbQuery,
    RetrievalResult,
    render_query_text,
    retrieve,
)
from src.db.models import KB_EMBEDDING_DIM, KbChunk

T_A = "tenant_a"
T_B = "tenant_b"
GH_1 = "gh_1"
GH_2 = "gh_2"
DETECTOR = "humidity_flatline"


def axis(index: int, sign: float = 1.0) -> list[float]:
    vector = [0.0] * KB_EMBEDDING_DIM
    vector[index] = sign
    return vector


class FixedEmbedder:
    """Returns one fixed query vector and records every text it is given."""

    def __init__(self, vector: Optional[list[float]] = None, model_id: str = "hash-test") -> None:
        self.model_id = model_id
        self.dim = KB_EMBEDDING_DIM
        self.vector = vector if vector is not None else axis(0)
        self.query_texts: list[str] = []
        self.document_texts: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_texts.extend(texts)
        return [self.vector for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        self.query_texts.append(text)
        return self.vector


def chunk(
    chunk_id: str,
    collection: str,
    *,
    tenant_id: Optional[str] = None,
    greenhouse_id: Optional[str] = None,
    detector: Optional[str] = None,
    sensor_type: Optional[str] = None,
    embedding: Optional[list[float]] = None,
    version: int = 1,
    updated_day: int = 1,
    body: Optional[str] = None,
    review_status: str = "reviewed",
    licence_status: str = "checked",
) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    return KbChunk(
        scope_key=scope_key, chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        collection=collection, title=f"title {chunk_id}",
        body=body if body is not None else f"PRIVATE body of {chunk_id}",
        source="test fixture", licence="own", licence_status=licence_status, text_origin="own",
        language="en", detector=detector, sensor_type=sensor_type, version=version,
        review_status=review_status,
        reviewed_by="reviewer" if review_status == "reviewed" else None,
        review_date=datetime.date(2026, 12, 1) if review_status == "reviewed" else None,
        stale_review=False, content_hash=f"{version:064d}", text_hash="0" * 64,
        embedding=embedding, embedding_model="hash-test" if embedding is not None else None,
        updated_at=datetime.datetime(2026, 12, updated_day, tzinfo=datetime.timezone.utc),
    )


async def add(session, *chunks: KbChunk) -> None:
    session.add_all(chunks)
    await session.commit()


def ids(result: RetrievalResult, collection: Optional[str] = None) -> list[str]:
    return [
        item.chunk_id for item in result.items if collection is None or item.collection == collection
    ]


QUERY = KbQuery(detector=DETECTOR, sensor_type="relative_humidity")


def test_query_text_uses_only_query_fields():
    query = KbQuery(
        detector="humidity_flatline", sensor_type="relative_humidity", fault_label="stuck",
        crop="tomato", stage="flowering", period="night", season="winter",
    )
    text = render_query_text(query)
    template_words = set(re.findall(r"[a-z_]+", re.sub(r"\{[a-z_]+\}", " ", QUERY_TEMPLATE)))
    field_values = {
        "humidity_flatline", "relative_humidity", "stuck", "tomato", "flowering", "night", "winter",
    }
    words = re.findall(r"[A-Za-z0-9_]+", text)
    assert words, text
    assert set(words) <= template_words | field_values
    assert field_values <= set(words)
    # Unknown fields render as UNKNOWN_VALUE, nothing else.
    sparse = render_query_text(KbQuery(detector="spike"))
    assert set(re.findall(r"[A-Za-z0-9_]+", sparse)) <= template_words | {"spike", UNKNOWN_VALUE}
    assert render_query_text(query) == text  # deterministic


@pytest.mark.parametrize(
    "fields",
    [
        {"detector": DETECTOR, "note": "the operator says the sensor was cleaned"},
        {"detector": DETECTOR, "channel_key": "RH_kas_3"},
        {"detector": DETECTOR, "value": 99.5},
        {"detector": "Humidity flat line since the morning"},
        {"detector": DETECTOR, "sensor_type": "humidity sensor in house 3"},
        {"detector": DETECTOR, "sensor_type": "not_a_quantity"},
        {"detector": DETECTOR, "fault_label": "stuck at 100 % since 04:00"},
        {"detector": DETECTOR, "crop": "Tomato (Merlice)"},
        {"detector": DETECTOR, "stage": "week 12"},
        {"detector": DETECTOR, "period": "evening"},
        {"detector": DETECTOR, "season": "autumn"},
        {"detector": DETECTOR, "crop": 7},
        {"sensor_type": "relative_humidity"},
    ],
)
def test_kbquery_rejects_extra_and_free_text_fields(fields):
    with pytest.raises(ValidationError):
        KbQuery(**fields)
    # The same query with only valid fields is accepted.
    KbQuery(detector=DETECTOR, sensor_type="relative_humidity", fault_label="stuck",
            crop="tomato", stage="flowering", period="day", season="summer")


async def test_playbook_fetched_by_detector_even_when_far_by_vector(db_session):
    await add(
        db_session,
        # The playbook's vector is opposite to the query: by vector it would rank last.
        chunk("alert_playbooks/flat#rest", "alert_playbooks", detector=DETECTOR,
              embedding=axis(0, -1.0)),
        chunk("alert_playbooks/spike#other", "alert_playbooks", detector="spike_detector",
              embedding=axis(0)),
        *[chunk(f"sensor_relations/near_{i}", "sensor_relations", embedding=axis(0))
          for i in range(8)],
    )
    embedder = FixedEmbedder(axis(0))
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                            embedder=embedder, k=2)
    assert ids(result, "alert_playbooks") == ["alert_playbooks/flat#rest"]
    playbook = result.items[0]
    assert playbook.distance is None
    assert playbook.citation == "alert_playbooks/flat#rest@1"
    assert len(ids(result, "sensor_relations")) == 2
    assert all(item.distance == pytest.approx(0.0) for item in result.items[1:])


async def test_profile_and_verdicts_are_scoped_to_the_site(db_session):
    await add(
        db_session,
        chunk("greenhouse_profile/house#a1", "greenhouse_profile", tenant_id=T_A, greenhouse_id=GH_1),
        chunk("greenhouse_profile/house#a_all", "greenhouse_profile", tenant_id=T_A),
        chunk("greenhouse_profile/house#a2", "greenhouse_profile", tenant_id=T_A, greenhouse_id=GH_2),
        chunk("greenhouse_profile/house#b1", "greenhouse_profile", tenant_id=T_B, greenhouse_id=GH_1),
        chunk("operator_verdicts/v_a1", "operator_verdicts", tenant_id=T_A, greenhouse_id=GH_1,
              detector=DETECTOR, sensor_type="relative_humidity"),
        chunk("operator_verdicts/v_a2", "operator_verdicts", tenant_id=T_A, greenhouse_id=GH_2,
              detector=DETECTOR, sensor_type="relative_humidity"),
        chunk("operator_verdicts/v_b1", "operator_verdicts", tenant_id=T_B, greenhouse_id=GH_1,
              detector=DETECTOR, sensor_type="relative_humidity"),
        chunk("operator_verdicts/v_a1_other_detector", "operator_verdicts", tenant_id=T_A,
              greenhouse_id=GH_1, detector="spike_detector", sensor_type="relative_humidity"),
        chunk("operator_verdicts/v_a1_other_quantity", "operator_verdicts", tenant_id=T_A,
              greenhouse_id=GH_1, detector=DETECTOR, sensor_type="co2"),
    )
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                            embedder=FixedEmbedder())
    assert ids(result, "greenhouse_profile") == [
        "greenhouse_profile/house#a1", "greenhouse_profile/house#a_all",
    ]
    assert ids(result, "operator_verdicts") == ["operator_verdicts/v_a1"]

    other = await retrieve(db_session, tenant_id=T_B, greenhouse_id=GH_1, query=QUERY,
                           embedder=FixedEmbedder())
    assert ids(other) == ["greenhouse_profile/house#b1", "operator_verdicts/v_b1"]


async def test_limits_respected(db_session):
    await add(
        db_session,
        *[chunk(f"alert_playbooks/p#{i}", "alert_playbooks", detector=DETECTOR) for i in range(7)],
        *[chunk(f"greenhouse_profile/h#{i:02d}", "greenhouse_profile", tenant_id=T_A,
                greenhouse_id=GH_1) for i in range(15)],
        *[chunk(f"operator_verdicts/v{i}", "operator_verdicts", tenant_id=T_A, greenhouse_id=GH_1,
                detector=DETECTOR, sensor_type="relative_humidity", updated_day=i + 1)
          for i in range(9)],
        *[chunk(f"fault_patterns/f#{i}", "fault_patterns", embedding=axis(0)) for i in range(10)],
    )
    defaults = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                              embedder=FixedEmbedder())
    assert len(ids(defaults, "alert_playbooks")) == 4
    assert len(ids(defaults, "greenhouse_profile")) == 12
    # Verdicts: the five newest, newest first.
    assert ids(defaults, "operator_verdicts") == [f"operator_verdicts/v{i}" for i in (8, 7, 6, 5, 4)]
    assert len(ids(defaults, "fault_patterns")) == 6

    small = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                           embedder=FixedEmbedder(), k=2, max_playbook=1, max_profile=3,
                           max_verdicts=2)
    assert len(ids(small, "alert_playbooks")) == 1
    assert len(ids(small, "greenhouse_profile")) == 3
    assert ids(small, "operator_verdicts") == ["operator_verdicts/v8", "operator_verdicts/v7"]
    assert len(ids(small, "fault_patterns")) == 2


async def test_no_duplicate_ids(db_session):
    # The same chunk_id in the shared scope and in the tenant's scope, and a
    # playbook that is also embedded: each id appears once in the result.
    await add(
        db_session,
        chunk("alert_playbooks/flat#rest", "alert_playbooks", detector=DETECTOR, embedding=axis(0)),
        chunk("fault_patterns/rh#stuck", "fault_patterns", embedding=axis(0)),
        chunk("fault_patterns/rh#stuck", "fault_patterns", tenant_id=T_A, embedding=axis(0)),
        chunk("greenhouse_profile/house#one", "greenhouse_profile", tenant_id=T_A, greenhouse_id=GH_1),
        chunk("greenhouse_profile/house#one", "greenhouse_profile", tenant_id=T_A),
    )
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                            embedder=FixedEmbedder())
    found = ids(result)
    assert sorted(found) == [
        "alert_playbooks/flat#rest", "fault_patterns/rh#stuck", "greenhouse_profile/house#one",
    ]
    assert len(found) == len(set(found))
    assert len({item.citation for item in result.items}) == len(result.items)


async def test_per_site_chunks_reach_no_embedder(db_session):
    await add(
        db_session,
        chunk("greenhouse_profile/house#a1", "greenhouse_profile", tenant_id=T_A, greenhouse_id=GH_1),
        chunk("operator_verdicts/v_a1", "operator_verdicts", tenant_id=T_A, greenhouse_id=GH_1,
              detector=DETECTOR, sensor_type="relative_humidity"),
        chunk("crop_climate/tomato#night", "crop_climate", embedding=axis(0)),
    )
    embedder = FixedEmbedder()
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                            embedder=embedder)
    assert "greenhouse_profile/house#a1" in ids(result)
    assert "operator_verdicts/v_a1" in ids(result)
    assert embedder.query_texts == [render_query_text(QUERY)]
    assert embedder.document_texts == []
    assert all("PRIVATE" not in text and T_A not in text and GH_1 not in text
               for text in embedder.query_texts)


async def test_retrieve_with_hash_test_embedder_runs(db_session):
    """The real hash-test embedder satisfies the interface retrieve() uses."""
    await add(db_session, chunk("sensor_relations/r#1", "sensor_relations", embedding=axis(3)))
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=None, query=QUERY,
                            embedder=HashTestEmbedder())
    assert ids(result) == ["sensor_relations/r#1"]
    assert result.items[0].distance is not None


# ADR-067 D1, D2 and D5: detector playbook first, greenhouse row wins, both switches reach every step.


async def test_detector_playbook_kept_among_five_generic_playbooks(db_session):
    generic = [f"alert_playbooks/a_generic#{i}" for i in range(5)]
    await add(
        db_session,
        *(chunk(chunk_id, "alert_playbooks") for chunk_id in generic),
        chunk("alert_playbooks/z_humidity#rest", "alert_playbooks", detector=DETECTOR),
    )
    result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                            embedder=FixedEmbedder())
    assert ids(result, "alert_playbooks") == ["alert_playbooks/z_humidity#rest", *generic[:3]]


async def test_greenhouse_profile_row_wins_over_tenant_wide_row(db_session):
    profile_id = "greenhouse_profile/house#heating"
    await add(
        db_session,
        chunk(profile_id, "greenhouse_profile", tenant_id=T_A, body="tenant-wide heating"),
        chunk(profile_id, "greenhouse_profile", tenant_id=T_A, greenhouse_id=GH_1,
              body="greenhouse 1 heating"),
    )

    async def profile_items(greenhouse_id: Optional[str], **limits):
        result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=greenhouse_id,
                                query=QUERY, embedder=FixedEmbedder(), **limits)
        return [item for item in result.items if item.collection == "greenhouse_profile"]

    with_greenhouse = await profile_items(GH_1)
    assert [(item.chunk_id, item.body) for item in with_greenhouse] == [
        (profile_id, "greenhouse 1 heating")
    ]
    without_greenhouse = await profile_items(None)
    assert [(item.chunk_id, item.body) for item in without_greenhouse] == [
        (profile_id, "tenant-wide heating")
    ]

    await add(
        db_session,
        chunk("greenhouse_profile/house#lighting", "greenhouse_profile", tenant_id=T_A),
        chunk("greenhouse_profile/house#screens", "greenhouse_profile", tenant_id=T_A,
              greenhouse_id=GH_1),
    )
    limited = await profile_items(GH_1, max_profile=2)
    assert [(item.chunk_id, item.body) for item in limited] == [
        (profile_id, "greenhouse 1 heating"),
        ("greenhouse_profile/house#lighting", "PRIVATE body of greenhouse_profile/house#lighting"),
    ]


async def test_switches_reach_every_step_independently(db_session):
    steps = {
        "alert_playbooks": {"detector": DETECTOR},
        "greenhouse_profile": {"tenant_id": T_A, "greenhouse_id": GH_1},
        "operator_verdicts": {"tenant_id": T_A, "greenhouse_id": GH_1, "detector": DETECTOR,
                              "sensor_type": "relative_humidity"},
        "crop_climate": {"embedding": axis(0)},
    }
    unchecked_licence: set[str] = set()
    unreviewed: set[str] = set()
    controls: set[str] = set()
    rows = []
    for collection, fields in steps.items():
        control = f"{collection}/control"
        licence = f"{collection}/licence_unchecked"
        review = f"{collection}/unreviewed"
        rows += [
            chunk(control, collection, **fields),
            chunk(licence, collection, licence_status="unchecked", **fields),
            chunk(review, collection, review_status="unreviewed", **fields),
        ]
        controls.add(control)
        unchecked_licence.add(licence)
        unreviewed.add(review)
    await add(db_session, *rows)

    async def found(**switches) -> set[str]:
        result = await retrieve(db_session, tenant_id=T_A, greenhouse_id=GH_1, query=QUERY,
                                embedder=FixedEmbedder(), **switches)
        return set(ids(result))

    # The control rows show that each of the four steps ran and returned rows.
    assert await found() == controls
    assert await found(include_unchecked_licence=True) == controls | unchecked_licence
    assert await found(include_unreviewed=True) == controls | unreviewed
    assert len(unchecked_licence) == len(unreviewed) == 4


# ADR-102 section 6: on the real kb/, the humidity query keeps the humidity playbook.

REPO_ROOT = Path(__file__).resolve().parents[3]
KB_DIR = REPO_ROOT / "kb"


async def test_real_kb_humidity_query_returns_only_the_humidity_playbook(db_session):
    await ingest_directory(db_session, KB_DIR, embedder=HashTestEmbedder())
    expected = {
        chunk.chunk_id
        for loaded in load_directory(KB_DIR, per_site=False)
        for chunk in loaded.chunks
        if chunk.collection == "alert_playbooks"
        and chunk.detector == "stuck_tolerant"
        and chunk.sensor_type == "relative_humidity"
    }
    assert expected, "kb/ has no stuck_tolerant relative_humidity playbook"
    assert len(expected) <= DEFAULT_MAX_PLAYBOOK

    result = await retrieve(
        db_session, tenant_id=T_A, greenhouse_id=None,
        query=KbQuery(detector="stuck_tolerant", sensor_type="relative_humidity"),
        embedder=HashTestEmbedder(), include_unreviewed=True,
    )
    playbook_ids = ids(result, "alert_playbooks")
    assert set(playbook_ids) == expected
    assert len(playbook_ids) == len(expected)
