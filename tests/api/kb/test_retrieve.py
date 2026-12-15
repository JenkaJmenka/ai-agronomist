"""Retrieval for one alert: KbQuery, the query text, by-key and vector steps (ADR-066 sections 7, 8; KB-3)."""

from __future__ import annotations

import datetime
import re
from typing import Optional

import pytest
from pydantic import ValidationError

from src.api.services.kb.embedder import HashTestEmbedder
from src.api.services.kb.retrieve import (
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
) -> KbChunk:
    if tenant_id is None:
        scope_key = "shared"
    elif greenhouse_id is None:
        scope_key = f"t:{tenant_id}"
    else:
        scope_key = f"t:{tenant_id}|g:{greenhouse_id}"
    return KbChunk(
        scope_key=scope_key, chunk_id=chunk_id, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        collection=collection, title=f"title {chunk_id}", body=f"PRIVATE body of {chunk_id}",
        source="test fixture", licence="own", licence_status="checked", text_origin="own",
        language="en", detector=detector, sensor_type=sensor_type, version=version,
        review_status="reviewed", reviewed_by="reviewer", review_date=datetime.date(2026, 12, 1),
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
