"""LlmGateway (ADR-018 §3.1): guard -> one provider (with retries) -> schema parse."""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from src.api.services.llm.errors import (
    LlmConfigError,
    EgressViolation,
    LlmDisabled,
    LlmError,
    LlmHttpError,
    LlmSchemaError,
    LlmTransientError,
)
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import ONLY_PROVIDER, LlmSettings
from src.api.services.llm.types import LlmProvider, LlmRequest, LlmResponse, evidence_hash

logger = logging.getLogger(__name__)

# Base of the exponential backoff between provider retries: base * 2**attempt.
DEFAULT_BACKOFF_BASE_S = 0.5


def _build_anthropic(settings: LlmSettings) -> LlmProvider:
    # Lazy: importing the gateway must not load the anthropic SDK.
    from src.api.services.llm.providers.anthropic import AnthropicProvider

    return AnthropicProvider(
        api_key=settings.anthropic_api_key,
        model=settings.anthropic_model,
    )


# Exactly one entry (ADR-018 §0.6 (2)). A second provider needs a new ADR.
PROVIDER_REGISTRY: dict[str, Callable[[LlmSettings], LlmProvider]] = {ONLY_PROVIDER: _build_anthropic}


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, LlmTransientError):
        return True
    return isinstance(exc, LlmHttpError) and exc.retryable


class LlmGateway:
    def __init__(
        self,
        settings: LlmSettings | None = None,
        *,
        provider: LlmProvider | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        backoff_base_s: float = DEFAULT_BACKOFF_BASE_S,
    ) -> None:
        self._settings = settings or LlmSettings.from_env()
        if self._settings.provider not in PROVIDER_REGISTRY:
            raise LlmConfigError(f"unsupported LLM_PROVIDER {self._settings.provider!r}; only 'anthropic' is allowed")
        if self._settings.max_retries < 0:
            raise LlmConfigError(f"LLM_MAX_RETRIES must be >= 0, got {self._settings.max_retries}")
        self._provider = provider
        self._sleep = sleep
        self._backoff_base_s = backoff_base_s

    def _get_provider(self) -> LlmProvider:
        if self._provider is None:
            self._provider = PROVIDER_REGISTRY[self._settings.provider](self._settings)
        return self._provider

    async def complete(self, req: LlmRequest, *, tenant_id: str, greenhouse_id: str) -> LlmResponse:
        s = self._settings
        if not s.enabled:
            raise LlmDisabled("LLM_ENABLED is false")

        payload = req.evidence.to_json()  # serialised once
        ev_hash = evidence_hash(payload)
        started = time.monotonic()
        try:
            check_egress(
                payload, tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=s.max_series_len,
                pack_type=type(req.evidence),
            )
        except EgressViolation as exc:
            # exc.rule only: str(exc) can carry a key name.
            self._log(s.provider, None, started, f"EgressViolation:{exc.rule}", ev_hash)
            raise
        guarded = dataclasses.replace(req, payload_json=payload)  # same bytes on every attempt
        provider = self._get_provider()

        attempts = s.max_retries + 1
        for attempt in range(attempts):
            try:
                resp = await provider.complete(guarded)
            except LlmError as exc:
                if _retryable(exc) and attempt < attempts - 1:
                    logger.warning(
                        "llm call retry provider=%s model=%s attempt=%d outcome=%s evidence_hash=%s",
                        provider.name, s.anthropic_model, attempt + 1, type(exc).__name__, ev_hash,
                    )
                    await self._sleep(self._backoff_base_s * (2**attempt))
                    continue
                if isinstance(exc, LlmSchemaError):
                    self._log(
                        provider.name, None, started, type(exc).__name__, ev_hash,
                        model=exc.model, input_tokens=exc.input_tokens, output_tokens=exc.output_tokens,
                    )
                else:
                    self._log(provider.name, None, started, type(exc).__name__, ev_hash)
                raise
            except Exception as exc:  # not BaseException: CancelledError passes through
                self._log(provider.name, None, started, type(exc).__name__, ev_hash)
                raise
            parsed: BaseModel | None = None
            try:
                parsed = req.output_schema.model_validate_json(resp.raw_text)
            except ValidationError:
                # Record only; raising here would chain pydantic's error text (it carries the answer).
                pass
            if parsed is None:
                self._log(provider.name, resp, started, "schema_error", ev_hash)
                raise LlmSchemaError(
                    f"answer does not match {req.output_schema.__name__}",
                    raw_text=resp.raw_text,
                    provider=resp.provider,
                    model=resp.model,
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    latency_ms=resp.latency_ms,
                )
            self._log(provider.name, resp, started, "ok", ev_hash)
            return dataclasses.replace(resp, parsed=parsed)
        raise AssertionError("unreachable")  # pragma: no cover

    def _log(
        self,
        provider: str,
        resp: LlmResponse | None,
        started: float,
        outcome: str,
        ev_hash: str,
        *,
        model: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        if resp is not None:
            model, input_tokens, output_tokens = resp.model, resp.input_tokens, resp.output_tokens
        logger.info(
            "llm call provider=%s model=%s input_tokens=%s output_tokens=%s latency_ms=%d outcome=%s evidence_hash=%s",
            provider,
            model or self._settings.anthropic_model,
            input_tokens,
            output_tokens,
            int((time.monotonic() - started) * 1000),
            outcome,
            ev_hash,
        )
