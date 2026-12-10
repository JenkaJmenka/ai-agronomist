"""Env settings of the site-detector triggers (ADR-030 §3.1, §3.2).

Read at call time (not at import) so tests can monkeypatch the environment.
These live here, not in ``src/config.py`` (ml-engineer's), as the site
inventory settings do.

- ``SITE_DETECTORS_ENABLED`` (default true): false makes the upload trigger
  and the timer return at once.
- ``SITE_DETECTOR_TIMER_SECONDS`` (default 900): sleep between timer ticks.
- ``SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS`` (default 300): sleep before the
  first tick.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

_OFF_VALUES = frozenset({"0", "false", "no", "off"})

DEFAULT_TIMER_SECONDS = 900.0
DEFAULT_TIMER_FIRST_DELAY_SECONDS = 300.0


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
class SiteDetectionSettings:
    enabled: bool = True
    timer_seconds: float = DEFAULT_TIMER_SECONDS
    timer_first_delay_seconds: float = DEFAULT_TIMER_FIRST_DELAY_SECONDS

    @classmethod
    def from_env(cls) -> "SiteDetectionSettings":
        raw = os.environ.get("SITE_DETECTORS_ENABLED")
        enabled = True if raw is None else raw.strip().lower() not in _OFF_VALUES
        return cls(
            enabled=enabled,
            timer_seconds=_float_env("SITE_DETECTOR_TIMER_SECONDS", DEFAULT_TIMER_SECONDS),
            timer_first_delay_seconds=_float_env(
                "SITE_DETECTOR_TIMER_FIRST_DELAY_SECONDS", DEFAULT_TIMER_FIRST_DELAY_SECONDS
            ),
        )
