"""Env settings of the site channel inventory (ADR-026 §5.4).

Read at call time (not at import) so tests can monkeypatch the environment.
These live here, not in ``src/config.py`` (ml-engineer's), as the LLM
settings do.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

_OFF_VALUES = frozenset({"0", "false", "no", "off"})

DEFAULT_DAILY_INTERVAL_SECONDS = 86400.0
DEFAULT_DAILY_FIRST_DELAY_SECONDS = 600.0


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    # nan / inf / negative values would break asyncio.sleep: use the default.
    if value != value or value in (float("inf"), float("-inf")) or value < 0:
        return default
    return value


@dataclass(frozen=True)
class SiteInventorySettings:
    enabled: bool = True
    daily_interval_seconds: float = DEFAULT_DAILY_INTERVAL_SECONDS
    daily_first_delay_seconds: float = DEFAULT_DAILY_FIRST_DELAY_SECONDS

    @classmethod
    def from_env(cls) -> "SiteInventorySettings":
        raw = os.environ.get("SITE_INVENTORY_ENABLED")
        enabled = True if raw is None else raw.strip().lower() not in _OFF_VALUES
        return cls(
            enabled=enabled,
            daily_interval_seconds=_float_env(
                "SITE_INVENTORY_DAILY_INTERVAL_SECONDS", DEFAULT_DAILY_INTERVAL_SECONDS
            ),
            daily_first_delay_seconds=_float_env(
                "SITE_INVENTORY_DAILY_FIRST_DELAY_SECONDS", DEFAULT_DAILY_FIRST_DELAY_SECONDS
            ),
        )
