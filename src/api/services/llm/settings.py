"""LLM environment settings (ADR-018 §3.1). Not in src/config.py (ml-engineer's)."""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

ONLY_PROVIDER = "anthropic"


def _bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    return int(raw) if raw not in (None, "") else default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    return float(raw) if raw not in (None, "") else default


@dataclass(frozen=True)
class LlmSettings:
    enabled: bool = False
    provider: str = ONLY_PROVIDER
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5-5"
    timeout_seconds: float = 30.0
    max_retries: int = 2
    max_output_tokens: int = 1024
    max_series_len: int = 8
    pseudonym_key: str | None = None
    daily_calls_per_tenant: int = 200
    explain_max_per_upload: int = 20
    live_settle_seconds: int = 300
    publish_timeout_seconds: float = 5.0
    pending_max_age_seconds: int = 3600
    pending_reap_interval_seconds: int = 600
    f2_enabled: bool = False
    # ADR-064 §4.3: effective only with `enabled`; no caller in the product in stage 1.
    relations_enabled: bool = False
    # ADR-064 §18.1: 8192 holds about sixty edges by the review's estimate (not a measurement).
    relations_max_output_tokens: int = 8192
    # ADR-064 §18.1: the call is not streamed, and timeout_seconds (30 s) is sized for answers of
    # 1024 tokens. An operational limit typed without a measured generation speed.
    relations_timeout_seconds: float = 180.0
    relations_max_channels: int = 40
    relations_max_edges: int = 60
    relations_max_novel: int = 10
    # ADR-085 D7: the AI review verdict is off by default; effective only with `enabled`.
    ai_review_enabled: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "LlmSettings":
        e = os.environ if env is None else env
        return cls(
            enabled=_bool(e.get("LLM_ENABLED")),
            provider=(e.get("LLM_PROVIDER") or ONLY_PROVIDER).strip(),
            anthropic_api_key=e.get("ANTHROPIC_API_KEY") or None,
            anthropic_model=e.get("LLM_ANTHROPIC_MODEL") or "claude-sonnet-5-5",
            timeout_seconds=_float(e, "LLM_TIMEOUT_SECONDS", 30.0),
            max_retries=_int(e, "LLM_MAX_RETRIES", 2),
            max_output_tokens=_int(e, "LLM_MAX_OUTPUT_TOKENS", 1024),
            max_series_len=_int(e, "LLM_MAX_SERIES_LEN", 8),
            pseudonym_key=e.get("LLM_PSEUDONYM_KEY") or None,
            daily_calls_per_tenant=_int(e, "LLM_DAILY_CALLS_PER_TENANT", 200),
            explain_max_per_upload=_int(e, "LLM_EXPLAIN_MAX_PER_UPLOAD", 20),
            live_settle_seconds=_int(e, "LLM_LIVE_SETTLE_SECONDS", 300),
            publish_timeout_seconds=_float(e, "LLM_PUBLISH_TIMEOUT_SECONDS", 5.0),
            pending_max_age_seconds=_int(e, "LLM_PENDING_MAX_AGE_SECONDS", 3600),
            pending_reap_interval_seconds=_int(e, "LLM_PENDING_REAP_INTERVAL_SECONDS", 600),
            f2_enabled=_bool(e.get("LLM_F2_ENABLED")),
            relations_enabled=_bool(e.get("LLM_RELATIONS_ENABLED")),
            relations_max_output_tokens=_int(e, "LLM_RELATIONS_MAX_OUTPUT_TOKENS", 8192),
            relations_timeout_seconds=_float(e, "LLM_RELATIONS_TIMEOUT_SECONDS", 180.0),
            relations_max_channels=_int(e, "LLM_RELATIONS_MAX_CHANNELS", 40),
            relations_max_edges=_int(e, "LLM_RELATIONS_MAX_EDGES", 60),
            relations_max_novel=_int(e, "LLM_RELATIONS_MAX_NOVEL", 10),
            ai_review_enabled=_bool(e.get("LLM_AI_REVIEW_ENABLED")),
        )
