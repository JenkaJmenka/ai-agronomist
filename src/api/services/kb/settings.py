"""Settings of the Voyage AI embedder of the knowledge base (ADR-068 D4).

Read from the environment in this module only, in the style of
``src/api/services/llm/settings.py``; not in ``src/config.py`` (ml-engineer's).
An empty value counts as unset. ``VOYAGE_API_KEY`` goes through
``normalise_api_key`` (ADR-071 A1): surrounding whitespace is removed, a key
that is then blank counts as unset, and a key with any other character than
printable ASCII without the space (a space, a control character or a non-ASCII
character inside) is refused with an error that names the variable only.
``from_env`` does not require the key; the embedder does, when it is built. The
key never appears in a ``repr`` or in an error message, not even in part or as
a length.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from src.api.services.kb.embedder import KbConfigError

DEFAULT_VOYAGE_MODEL = "voyage-3.5"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BATCH_SIZE = 64

MAX_TIMEOUT_SECONDS = 120.0
MIN_MAX_RETRIES, MAX_MAX_RETRIES = 0, 5
MIN_BATCH_SIZE, MAX_BATCH_SIZE = 1, 128
MODEL_NAME_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,100}")


def _raw(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    return value if value not in (None, "") else None


def normalise_api_key(raw: str | None) -> str | None:
    """The key without surrounding whitespace, or None when unset or blank.

    Raises ``KbConfigError`` when a character of the stripped key lies outside
    0x21 to 0x7E; the message is fixed words and holds nothing of the value.
    """
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None
    if not all(0x21 <= ord(char) <= 0x7E for char in key):
        raise KbConfigError(
            "VOYAGE_API_KEY must be printable ASCII with no space, control character "
            "or non-ASCII character inside (whitespace around it is removed)"
        )
    return key


def _int_in_range(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = _raw(env, name)
    if raw is None:
        return default
    allowed = f"{name} must be an integer from {low} to {high}"
    value: int | None
    try:
        value = int(raw.strip())
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        raise KbConfigError(allowed)
    return value


def _timeout(env: Mapping[str, str], name: str) -> float:
    raw = _raw(env, name)
    if raw is None:
        return DEFAULT_TIMEOUT_SECONDS
    allowed = f"{name} must be a number above 0 and at most {MAX_TIMEOUT_SECONDS:g}"
    value: float | None
    try:
        value = float(raw.strip())
    except ValueError:
        value = None
    if value is None or not math.isfinite(value) or not 0 < value <= MAX_TIMEOUT_SECONDS:
        raise KbConfigError(allowed)
    return value


def _model(env: Mapping[str, str], name: str) -> str:
    raw = _raw(env, name)
    if raw is None:
        return DEFAULT_VOYAGE_MODEL
    if not MODEL_NAME_PATTERN.fullmatch(raw):
        raise KbConfigError(
            f"{name} must be 1 to 100 characters of letters, digits, '.', '_' or '-'"
        )
    return raw


@dataclass(frozen=True)
class KbEmbedderSettings:
    voyage_api_key: str | None = field(default=None, repr=False)
    voyage_model: str = DEFAULT_VOYAGE_MODEL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    max_retries: int = DEFAULT_MAX_RETRIES
    batch_size: int = DEFAULT_BATCH_SIZE

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "KbEmbedderSettings":
        e = os.environ if env is None else env
        return cls(
            voyage_api_key=normalise_api_key(e.get("VOYAGE_API_KEY")),
            voyage_model=_model(e, "KB_VOYAGE_MODEL"),
            timeout_seconds=_timeout(e, "KB_VOYAGE_TIMEOUT_SECONDS"),
            max_retries=_int_in_range(
                e, "KB_VOYAGE_MAX_RETRIES", DEFAULT_MAX_RETRIES, MIN_MAX_RETRIES, MAX_MAX_RETRIES
            ),
            batch_size=_int_in_range(
                e, "KB_VOYAGE_BATCH_SIZE", DEFAULT_BATCH_SIZE, MIN_BATCH_SIZE, MAX_BATCH_SIZE
            ),
        )
