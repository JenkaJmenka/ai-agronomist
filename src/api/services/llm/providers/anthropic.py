"""Anthropic provider: the only module that touches the anthropic SDK (ADR-018 §3.1).

Structured output via a single tool whose input schema is the requested output
schema. Task ai_review gets the forced tool (tool_choice type "tool", name
"answer"; ADR-120); every other task keeps tool_choice "auto" (ADR-032: some
models reject type "tool"/"any"). The system prompt is extended with an instruction to answer only through the
tool. A response without that tool_use block is an LlmSchemaError. The SDK's own
retries are off: the gateway retries.
"""
from __future__ import annotations

import json
import time
from typing import Any

from src.api.services.llm.errors import LlmConfigError, LlmConnectionError, LlmHttpError, LlmSchemaError, LlmTimeout
from src.api.services.llm.types import LlmRequest, LlmResponse

_TOOL_NAME = "answer"
_TOOL_INSTRUCTION = (
    f"Give your answer only by calling the `{_TOOL_NAME}` tool, exactly once. "
    "The tool input is the answer object described above. "
    "Do not write any text outside the tool call."
)
# Tasks whose request forces the answer tool; every other task sends "auto" (ADR-120 D1).
FORCED_TOOL_TASKS: frozenset[str] = frozenset({"ai_review"})
# Longest API error type / message kept on LlmHttpError, in characters (ADR-122 D2).
API_ERROR_TEXT_MAX = 300


def _api_error_fields(body: Any) -> tuple[str | None, str | None]:
    """error.type and error.message of a decoded JSON error body, each cut; None when absent."""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return None, None
    fields = []
    for key in ("type", "message"):
        value = error.get(key)
        fields.append(value[:API_ERROR_TEXT_MAX] if isinstance(value, str) else None)
    return fields[0], fields[1]


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, *, api_key: str | None, model: str, client: Any = None) -> None:
        import anthropic  # lazy: `import src.api.main` must not load the SDK

        self._sdk = anthropic
        self._model = model
        if client is None:
            if not api_key:
                raise LlmConfigError("ANTHROPIC_API_KEY is not set")
            client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=0)
        self._client = client

    async def complete(self, req: LlmRequest) -> LlmResponse:
        if req.payload_json is None:
            raise LlmConfigError("request has no guarded payload; call it through LlmGateway")
        if req.tools:
            raise NotImplementedError("tool use is added with F4")
        sdk = self._sdk
        tool = {
            "name": _TOOL_NAME,
            "description": "Give the answer by calling this tool, with the input in this exact structure.",
            "input_schema": req.output_schema.model_json_schema(),
        }
        if req.task in FORCED_TOOL_TASKS:
            tool_choice = {"type": "tool", "name": _TOOL_NAME}
        else:
            tool_choice = {"type": "auto"}
        started = time.monotonic()
        try:
            msg = await self._client.messages.create(
                model=self._model,
                max_tokens=req.max_output_tokens,
                system=req.system + "\n\n" + _TOOL_INSTRUCTION,
                messages=[{"role": "user", "content": req.payload_json}],
                tools=[tool],
                tool_choice=tool_choice,
                timeout=req.timeout_s,
            )
        except sdk.APITimeoutError as exc:
            raise LlmTimeout(type(exc).__name__) from exc
        except sdk.APIConnectionError as exc:
            raise LlmConnectionError(type(exc).__name__) from exc
        except sdk.APIStatusError as exc:
            error_type, error_message = _api_error_fields(exc.body)
            raise LlmHttpError(
                exc.status_code, type(exc).__name__, error_type=error_type, error_message=error_message
            ) from exc

        raw = None
        for block in msg.content:
            if getattr(block, "type", None) == "tool_use" and block.name == _TOOL_NAME:
                raw = json.dumps(block.input)
                break
        usage = msg.usage
        if raw is None:
            text = "".join(
                getattr(b, "text", "") or "" for b in msg.content if getattr(b, "type", None) == "text"
            )
            raise LlmSchemaError(
                "provider returned no structured answer",
                raw_text=text,
                provider=self.name,
                model=msg.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        return LlmResponse(
            parsed=None,
            raw_text=raw,
            provider=self.name,
            model=msg.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
            finish_reason=msg.stop_reason,
        )
