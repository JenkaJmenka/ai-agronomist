"""Provider-neutral exceptions of the LLM gateway."""
from __future__ import annotations


class LlmError(Exception):
    """Base class for every gateway error."""


class LlmConfigError(LlmError):
    """Invalid configuration (unknown provider, missing key)."""


class LlmDisabled(LlmError):
    """LLM_ENABLED is false: no call is made."""


class EgressViolation(LlmError):
    """The serialised payload broke a data-policy rule (ADR-018 §4.3)."""

    def __init__(self, rule: str, detail: str = "") -> None:
        self.rule = rule
        super().__init__(f"egress violation: {rule}" + (f" ({detail})" if detail else ""))


class LlmTransientError(LlmError):
    """Retryable provider failure (timeout, connection error, 429, 5xx)."""


class LlmTimeout(LlmTransientError):
    pass


class LlmConnectionError(LlmTransientError):
    pass


class LlmHttpError(LlmError):
    """HTTP status error. Retryable only for 429 and 5xx.

    error_type and error_message keep the API's own error text for the caller
    (ADR-122 D1); they are never part of str(exc).
    """

    def __init__(
        self,
        status_code: int,
        message: str = "",
        *,
        error_type: str | None = None,
        error_message: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.error_type = error_type
        self.error_message = error_message
        super().__init__(f"provider HTTP {status_code} {message}".strip())

    @property
    def retryable(self) -> bool:
        return self.status_code == 429 or self.status_code >= 500


class LlmSchemaError(LlmError):
    """The answer does not parse into the requested schema. Never retried.

    raw_text is kept for the caller (DLQ, audit) but is NOT part of str(exc).
    """

    def __init__(
        self,
        message: str = "",
        *,
        raw_text: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        latency_ms: int | None = None,
    ) -> None:
        super().__init__(message)
        self.raw_text = raw_text
        self.provider = provider
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.latency_ms = latency_ms
