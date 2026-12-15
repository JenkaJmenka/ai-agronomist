"""The Voyage AI embedder of the knowledge base (ADR-068 D5, D7).

Plain ``httpx`` against one fixed address, ``VOYAGE_EMBEDDINGS_URL``; no
environment variable and no argument changes the host (ADR-068 D4). Every text
passes the egress check of ``egress.py`` before any request; one refused text
sends nothing of the call.

Every request asks for ``KB_EMBEDDING_DIM`` dimensions with truncation off, and
the answer is checked in full before any vector is returned. Timeouts,
connection errors, HTTP 429 and HTTP 5xx are retried with a growing pause; any
other status and a failed answer check are not.

Every failure raises ``KbEmbedderError`` whose message is fixed words plus an
HTTP status or the name of a check, raised outside any ``except`` block so that
no chained ``httpx`` exception (which holds the request and its headers)
travels with it (ADR-020 section 2.1). No message, log line or ``repr`` holds
the key, a header, an input text or a response body.

Synchronous: the protocol is synchronous and both callers are commands. A call
blocks an event loop for its duration, which is not acceptable inside the API
process (ADR-068 D5).
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any, Callable, Optional

import httpx

from src.api.services.kb.egress import check_document_texts, check_query_text
from src.api.services.kb.embedder import KbConfigError, KbEmbedderError
from src.api.services.kb.settings import KbEmbedderSettings
from src.db.models import KB_EMBEDDING_DIM

VOYAGE_EMBEDDINGS_URL = "https://api.voyageai.com/v1/embeddings"
PROVIDER = "voyage"
MODEL_ID_PREFIX = "voyage:"
INPUT_TYPE_DOCUMENT = "document"
INPUT_TYPE_QUERY = "query"

logger = logging.getLogger("kb.embedder")


class _BadResponse(Exception):
    """Internal: the answer failed the check named ``check``. Holds no response data."""

    def __init__(self, check: str) -> None:
        super().__init__(check)
        self.check = check


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_answer(payload: Any, count: int, dim: int) -> tuple[list[list[float]], Optional[int]]:
    """The vectors in input order and usage.total_tokens (or None); raises _BadResponse."""
    if not isinstance(payload, dict):
        raise _BadResponse("not_object")
    data = payload.get("data")
    if not isinstance(data, list):
        raise _BadResponse("data")
    if len(data) != count:
        raise _BadResponse("vector_count")
    ordered: list[Optional[list[float]]] = [None] * count
    for item in data:
        if not isinstance(item, dict):
            raise _BadResponse("item")
        index = item.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
            raise _BadResponse("index")
        if ordered[index] is not None:
            raise _BadResponse("index")
        embedding = item.get("embedding")
        if not isinstance(embedding, list) or len(embedding) != dim:
            raise _BadResponse("vector_length")
        if not all(_is_number(value) and math.isfinite(value) for value in embedding):
            raise _BadResponse("vector_value")
        ordered[index] = [float(value) for value in embedding]
    # Every index 0..count-1 was seen exactly once: count items, all distinct, all in range.
    vectors = [vector for vector in ordered if vector is not None]
    if len(vectors) != count:
        raise _BadResponse("index")

    total_tokens: Optional[int] = None
    usage = payload.get("usage")
    if isinstance(usage, dict):
        tokens = usage.get("total_tokens")
        if isinstance(tokens, int) and not isinstance(tokens, bool):
            total_tokens = tokens
    return vectors, total_tokens


class VoyageEmbedder:
    """Embedder over the Voyage AI embeddings API; satisfies the ``Embedder`` protocol."""

    def __init__(
        self,
        settings: KbEmbedderSettings,
        *,
        transport: Optional[httpx.BaseTransport] = None,
        sleep: Callable[[float], Any] = time.sleep,
    ) -> None:
        if not settings.voyage_api_key:
            raise KbConfigError(
                "VOYAGE_API_KEY is not set: the voyage embedder needs it "
                "(set on the API service; see docs/handoff/kb-embedder.md)"
            )
        self._settings = settings
        self._api_key = settings.voyage_api_key
        self._sleep = sleep
        self.model_id: str = MODEL_ID_PREFIX + settings.voyage_model
        self.dim: int = KB_EMBEDDING_DIM
        self._client = httpx.Client(timeout=settings.timeout_seconds, transport=transport)

    def __repr__(self) -> str:
        return f"VoyageEmbedder(model={self._settings.voyage_model!r})"

    def close(self) -> None:
        self._client.close()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # Before any request: one refused text sends nothing of the call.
        check_document_texts(texts)
        size = self._settings.batch_size
        vectors: list[list[float]] = []
        for start in range(0, len(texts), size):
            vectors.extend(self._embed_batch(list(texts[start : start + size]), INPUT_TYPE_DOCUMENT))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        check_query_text(text)
        return self._embed_batch([text], INPUT_TYPE_QUERY)[0]

    def _embed_batch(self, texts: list[str], input_type: str) -> list[list[float]]:
        body = {
            "input": texts,
            "model": self._settings.voyage_model,
            "input_type": input_type,
            "output_dimension": KB_EMBEDDING_DIM,
            "truncation": False,
        }
        headers = {
            "Authorization": "Bearer " + self._api_key,
            "Content-Type": "application/json",
        }
        attempts = self._settings.max_retries + 1
        started = time.monotonic()
        vectors: Optional[list[list[float]]] = None
        total_tokens: Optional[int] = None
        message: Optional[str] = None
        outcome = "ok"

        for attempt in range(1, attempts + 1):
            retry_reason: Optional[str] = None
            response: Optional[httpx.Response] = None
            try:
                response = self._client.post(VOYAGE_EMBEDDINGS_URL, headers=headers, json=body)
            except httpx.TimeoutException:
                retry_reason = "timeout"
            except httpx.TransportError:
                retry_reason = "connection_error"
            except httpx.HTTPError:
                message, outcome = "voyage: request failed", "request_failed"

            if response is not None:
                status = response.status_code
                if status == 429 or 500 <= status <= 599:
                    retry_reason = f"http_{status}"
                elif status != 200:
                    message, outcome = f"voyage: HTTP {status}", f"http_{status}"
                else:
                    check: Optional[str] = None
                    try:
                        vectors, total_tokens = _parse_answer(response.json(), len(texts), self.dim)
                    except _BadResponse as bad:
                        check = bad.check
                    except ValueError:
                        check = "not_json"
                    if check is not None:
                        vectors = None
                        message, outcome = f"voyage: bad response ({check})", f"bad_response_{check}"

            if retry_reason is None:
                break
            if attempt < attempts:
                logger.warning(
                    "kb embed retry provider=%s model=%s attempt=%d of %d reason=%s",
                    PROVIDER, self._settings.voyage_model, attempt, attempts, retry_reason,
                )
                self._sleep(2 ** (attempt - 1))
                continue
            outcome = retry_reason
            reason_words = retry_reason.replace("http_", "HTTP ").replace("_", " ")
            message = f"voyage: {reason_words} after {attempts} attempts"

        latency_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "kb embed provider=%s model=%s input_type=%s texts=%d total_tokens=%s latency_ms=%d outcome=%s",
            PROVIDER, self._settings.voyage_model, input_type, len(texts), total_tokens,
            latency_ms, outcome,
        )
        if message is not None or vectors is None:
            # Outside every except block: no __cause__, no __context__ (ADR-020 section 2.1).
            raise KbEmbedderError(message or "voyage: no vectors")
        return vectors
