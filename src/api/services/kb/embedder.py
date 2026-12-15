"""Embedder interface for the knowledge base (ADR-066 section 7).

Only the ``hash-test`` embedder exists: deterministic vectors from SHA-256 of
the text, for tests and dry runs. It carries no meaning, so a search over its
vectors gives no semantic order. A hosted embedder needs the provider and model
chosen first (ADR-066 section 12 Q5 and section 17); no provider package, key or
environment variable belongs here before then (ADR-018 section 4.3).
"""

from __future__ import annotations

import hashlib
import math
import struct
from typing import Protocol, runtime_checkable

from src.db.models import KB_EMBEDDING_DIM

HASH_TEST_MODEL_ID = "hash-test"


class KbConfigError(ValueError):
    """The knowledge-base ingest or embedder was configured wrongly."""


@runtime_checkable
class Embedder(Protocol):
    model_id: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashTestEmbedder:
    """Deterministic unit-length vectors from SHA-256 of the text; no network, no randomness."""

    model_id: str = HASH_TEST_MODEL_ID
    dim: int = KB_EMBEDDING_DIM

    def _vector(self, text: str) -> list[float]:
        data = text.encode("utf-8")
        components: list[float] = []
        block = 0
        while len(components) < self.dim:
            digest = hashlib.sha256(block.to_bytes(4, "big") + data).digest()
            # Eight unsigned 32-bit integers per digest, mapped onto [-1, 1].
            for value in struct.unpack(">8I", digest):
                components.append(value / 2147483647.5 - 1.0)
            block += 1
        components = components[: self.dim]
        norm = math.sqrt(sum(c * c for c in components))
        return [c / norm for c in components]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def get_embedder(name: str) -> Embedder:
    """Return the embedder registered under ``name``; only ``hash-test`` exists."""
    if name == HASH_TEST_MODEL_ID:
        return HashTestEmbedder()
    raise KbConfigError(
        f"unknown embedder {name!r}: only {HASH_TEST_MODEL_ID!r} exists. A hosted embedder "
        "waits for the provider and model to be chosen (ADR-066 section 12 Q5)."
    )
