"""The Voyage AI embedder of the knowledge base (ADR-068 D5, D7; ADR-071).

Plain ``httpx`` against one fixed address, ``VOYAGE_EMBEDDINGS_URL``; no
environment variable and no argument changes the host (ADR-068 D4). Every text
passes the egress check of ``egress.py`` before any request; one refused text
sends nothing of the call. A redirect is never followed: it is reported as
``voyage: HTTP 3xx``.

Every request asks for ``KB_EMBEDDING_DIM`` dimensions with truncation off, and
the answer is checked in full before any vector is returned. Timeouts,
connection errors, HTTP 429 and HTTP 5xx are retried with a growing pause (1 s,
2 s, 4 s, ...); any other status, any other ``httpx`` error and a failed answer
check are not. For a retried 429 or 5xx whose ``Retry-After`` header is 1 to 6
ASCII digits, the pause is the larger of the backoff and that number of
seconds, capped at ``MAX_RETRY_AFTER_SECONDS`` (ADR-071 A5); any other form of
the header is ignored. The pause is never varied at chance: there is one client.

Every failure raises ``KbEmbedderError`` whose message is fixed words plus an
HTTP status, the name of a check or, for an ``httpx`` error that is neither a
timeout nor a connection error, its class name only:
``voyage: request failed (<ClassName>)`` (ADR-071 A3). It is raised outside any
``except`` block so that no chained ``httpx`` exception (which holds the request
and its headers) travels with it (ADR-020 section 2.1). No message, log line or
``repr`` holds the key, a header, an input text or a response body.

The embedder is a context manager (ADR-071 A4): ``with`` closes its HTTP
client; ``close()`` may be called more than once; after it both embed methods
raise ``voyage: embedder is closed`` before any check or request.

Synchronous: the protocol is synchronous and both callers are commands. A call
blocks an event loop for its duration, which is not acceptable inside the API
process (ADR-068 D5).
"""

from __future__ import annotations

import logging
import math
import re
import time
from typing import Any, Callable

import httpx

from src.api.services.kb.egress import check_document_texts, check_query_text
from src.api.services.kb.embedder import KbConfigError, KbEmbedderError
from src.api.services.kb.settings import KbEmbedderSettings, normalise_api_key
from src.db.models import KB_EMBEDDING_DIM

VOYAGE_EMBEDDINGS_URL = "https://api.voyageai.com/v1/embeddings"
PROVIDER = "voyage"
MODEL_ID_PREFIX = "voyage:"
INPUT_TYPE_DOCUMENT = "document"
INPUT_TYPE_QUERY = "query"
MAX_RETRY_AFTER_SECONDS = 60

_RETRY_AFTER_SECONDS = re.compile(r"[0-9]{1,6}")
_ERROR_CLASS_NAME = re.compile(r"[A-Za-z]{1,40}")

logger = logging.getLogger("kb.embedder")


class _BadResponse(Exception):
    """Internal: the answer failed the check named ``check``. Holds no response data."""

    def __init__(self, check: str) -> None:
        super().__init__(check)
        self.check = check


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite_floats(embedding: list[Any]) -> list[float] | None:
    """The values as floats, or None when one is not a finite number.

    An integer too large for a float makes ``math.isfinite`` and ``float`` raise
    ``OverflowError``; that is a bad value like any other (ADR-071 A2).
    """
    try:
        if not all(_is_number(value) and math.isfinite(value) for value in embedding):
            return None
        return [float(value) for value in embedding]
    except OverflowError:
        return None


def _parse_answer(payload: Any, count: int, dim: int) -> tuple[list[list[float]], int | None]:
    """The vectors in input order and usage.total_tokens (or None); raises _BadResponse."""
    if not isinstance(payload, dict):
        raise _BadResponse("not_object")
    data = payload.get("data")
    if not isinstance(data, list):
        raise _BadResponse("data")
    if len(data) != count:
        raise _BadResponse("vector_count")
    ordered: list[list[float] | None] = [None] * count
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
        values = _finite_floats(embedding)
        if values is None:
            raise _BadResponse("vector_value")
        ordered[index] = values
    # Every index 0..count-1 was seen exactly once: count items, all distinct, all in range.
    vectors = [vector for vector in ordered if vector is not None]
    if len(vectors) != count:
        raise _BadResponse("index")

    total_tokens: int | None = None
    usage = payload.get("usage")
    if isinstance(usage, dict):
        tokens = usage.get("total_tokens")
        if isinstance(tokens, int) and not isinstance(tokens, bool):
            total_tokens = tokens
    return vectors, total_tokens


def _retry_after_seconds(response: httpx.Response) -> int | None:
    """``Retry-After`` as whole seconds when it is 1 to 6 ASCII digits, else None.

    Only a count leaves this function, never the header text (ADR-068 D7).
    """
    value = response.headers.get("retry-after")
    if value is None or not _RETRY_AFTER_SECONDS.fullmatch(value):
        return None
    return int(value)


def _error_class_name(exc: BaseException) -> str:
    """The class name of an ``httpx`` error when it is 1 to 40 ASCII letters, else ``HTTPError``."""
    name = type(exc).__name__
    return name if _ERROR_CLASS_NAME.fullmatch(name) else "HTTPError"


class VoyageEmbedder:
    """Embedder over the Voyage AI embeddings API; satisfies the ``Embedder`` protocol."""

    def __init__(
        self,
        settings: KbEmbedderSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], Any] = time.sleep,
    ) -> None:
        # Again here: a settings object can be built without from_env (ADR-071 A1).
        key = normalise_api_key(settings.voyage_api_key)
        if key is None:
            raise KbConfigError(
                "VOYAGE_API_KEY is not set: the voyage embedder needs it "
                "(set on the API service; see docs/handoff/kb-embedder.md)"
            )
        self._settings = settings
        self._api_key = key
        self._sleep = sleep
        self._closed = False
        self.model_id: str = MODEL_ID_PREFIX + settings.voyage_model
        self.dim: int = KB_EMBEDDING_DIM
        self._client = httpx.Client(timeout=settings.timeout_seconds, transport=transport)

    def __repr__(self) -> str:
        return f"VoyageEmbedder(model={self._settings.voyage_model!r})"

    def __enter__(self) -> VoyageEmbedder:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._client.close()

    def _refuse_if_closed(self) -> None:
        if self._closed:
            raise KbEmbedderError("voyage: embedder is closed")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self._refuse_if_closed()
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
        self._refuse_if_closed()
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
        vectors: list[list[float]] | None = None
        total_tokens: int | None = None
        message: str | None = None
        outcome = "ok"

        for attempt in range(1, attempts + 1):
            retry_reason: str | None = None
            retry_after: int | None = None
            response: httpx.Response | None = None
            try:
                response = self._client.post(VOYAGE_EMBEDDINGS_URL, headers=headers, json=body)
            except httpx.TimeoutException:
                retry_reason = "timeout"
            except httpx.TransportError:
                retry_reason = "connection_error"
            except httpx.HTTPError as exc:
                # Only the class name; nothing else of the exception (ADR-071 A3).
                class_name = _error_class_name(exc)
                message = f"voyage: request failed ({class_name})"
                outcome = f"request_failed_{class_name}"

            if response is not None:
                status = response.status_code
                if status == 429 or 500 <= status <= 599:
                    retry_reason = f"http_{status}"
                    retry_after = _retry_after_seconds(response)
                elif status != 200:
                    message, outcome = f"voyage: HTTP {status}", f"http_{status}"
                else:
                    check: str | None = None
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
                pause = 2 ** (attempt - 1)
                if retry_after is not None:
                    pause = max(pause, min(retry_after, MAX_RETRY_AFTER_SECONDS))
                logger.warning(
                    "kb embed retry provider=%s model=%s attempt=%d of %d reason=%s pause_s=%d",
                    PROVIDER, self._settings.voyage_model, attempt, attempts, retry_reason, pause,
                )
                self._sleep(pause)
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
