"""Embedder interface and the hash-test embedder (ADR-066 section 7, task KB-2)."""

from __future__ import annotations

import math

import pytest

from src.api.services.kb.embedder import (
    Embedder,
    HashTestEmbedder,
    KbConfigError,
    get_embedder,
)
from src.db.models import KB_EMBEDDING_DIM


def test_hash_embedder_is_deterministic_and_unit_length():
    embedder = get_embedder("hash-test")
    assert isinstance(embedder, HashTestEmbedder)
    assert isinstance(embedder, Embedder)
    assert embedder.model_id == "hash-test"

    first, second, other = embedder.embed_documents(["fixture text", "fixture text", "other"])
    assert first == second
    assert first != other
    assert embedder.embed_query("fixture text") == first
    # A fresh instance gives the same vector: nothing random, nothing stateful.
    assert HashTestEmbedder().embed_query("fixture text") == first
    for vector in (first, other):
        assert math.isclose(math.sqrt(sum(c * c for c in vector)), 1.0, rel_tol=1e-9)
        assert any(c < 0 for c in vector) and any(c > 0 for c in vector)


def test_hash_embedder_dim_is_kb_embedding_dim():
    embedder = HashTestEmbedder()
    assert embedder.dim == KB_EMBEDDING_DIM
    assert len(embedder.embed_query("")) == KB_EMBEDDING_DIM
    assert [len(v) for v in embedder.embed_documents(["a", "b" * 5000])] == [KB_EMBEDDING_DIM] * 2


@pytest.mark.parametrize("name", ["", "hash", "HASH-TEST", "some-provider"])
def test_unknown_embedder_name_raises(name):
    with pytest.raises(KbConfigError) as info:
        get_embedder(name)
    assert "hash-test" in str(info.value) and "voyage" in str(info.value)
