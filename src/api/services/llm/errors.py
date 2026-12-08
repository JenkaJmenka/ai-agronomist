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
    """HTTP status error. Retryable only for 429 and 5xx."""

    def __init__(self, status_code: int, message: str = "") -> None:
        self.status_code = status_code
        super().__init__(f"provider HTTP {status_code} {message}".strip())

    @property
    def retryable(self) -> bool:
        return self.status_code == 429 or self.status_code >= 500


class LlmSchemaError(LlmError):
    """The answer does not parse into the requested schema. Never retried."""
