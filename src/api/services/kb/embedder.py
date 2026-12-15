"""Embedder interface for the knowledge base (ADR-066 section 7, ADR-068).

Two embedders exist:

- ``hash-test``: deterministic vectors from SHA-256 of the text, for tests and
  dry runs. It carries no meaning, so a search over its vectors gives no
  semantic order.
- ``voyage``: the Voyage AI embeddings API (ADR-068), in
  ``src/api/services/kb/voyage.py`` with its settings in ``settings.py`` and its
  egress check in ``egress.py``. It is imported only when asked for, so this
  module (which ``retrieve.py`` imports) needs no key and makes no import cycle.
"""

from __future__ import annotations

import hashlib
import math
import struct
from typing import Protocol, runtime_checkable

from src.db.models import KB_EMBEDDING_DIM

HASH_TEST_MODEL_ID = "hash-test"
VOYAGE_EMBEDDER_NAME = "voyage"


class KbConfigError(ValueError):
    """The knowledge-base ingest or embedder was configured wrongly."""


class KbEmbedderError(KbConfigError):
    """The embedder could not produce vectors (provider error, bad answer, refused text).

    A subclass of KbConfigError so that both commands print one line and exit,
    with no traceback (ingest.py and search.py catch KbConfigError; ADR-068 D7).
    The message is built from fixed words and a status or rule, never from a text,
    a key, a header or a response body.
    """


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
    """Return the embedder registered under ``name``: ``hash-test`` or ``voyage``."""
    if name == HASH_TEST_MODEL_ID:
        return HashTestEmbedder()
    if name == VOYAGE_EMBEDDER_NAME:
        # Imported here: voyage.py imports retrieve.py (through egress.py), which imports this module.
        from src.api.services.kb.settings import KbEmbedderSettings
        from src.api.services.kb.voyage import VoyageEmbedder

        return VoyageEmbedder(KbEmbedderSettings.from_env())
    raise KbConfigError(
        f"unknown embedder {name!r}: the known names are "
        f"{HASH_TEST_MODEL_ID!r} and {VOYAGE_EMBEDDER_NAME!r}"
    )
