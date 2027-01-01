"""Per-process cache of the drift series replay result (ADR-118 D2, task DP-2).

The drift series route (``GET /api/drift-watch/inputs/{tenant}/{gh}/{input}/series``)
replays the calibration cold over up to a year of hourly means. The same request
is sent again by the list's sparkline, the chart page, the side-panel thumbnail,
a reload and every label click. This module keeps the replay result (``points``,
the replayed onsets and ``reason``) of the most recent requests so a repeat does
not replay again.

The key is built by the route from every input of the replay, including a
fingerprint of the raw rows in the frame range; a hit therefore returns what the
same code built for the same inputs. An entry is dropped
``SERIES_CACHE_MAX_AGE_S`` seconds after it was stored, which bounds the one
case the key cannot see (a raw row rewritten in place; see
``docs/handoff/drift-watch-series-timing.md``).

The cache is per process by design: the API runs as a single replica
(CLAUDE.md, Deployment constraint; ADR-009 §0.3). Both bounds are module
constants, not settings: nothing outside this file changes them. No lock is
used. The cache is read and written on the event-loop thread only: the replay
runs in a worker thread (ADR-118 D9) but never touches the cache, so no two
calls here interleave. Between its first ``get`` and its ``put`` a request
does await (database calls, the replay turn, the replay thread), so another
request may store the same key meanwhile; a request therefore looks again
once it holds the replay turn, and when two still compute one key, the second
``put`` only replaces an equal value, which is harmless.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Hashable
from typing import Any

SERIES_CACHE_MAX_ENTRIES = 16
SERIES_CACHE_MAX_AGE_S = 600


def clock() -> float:
    """Seconds on a monotonic clock. A module function so a test can replace it."""
    return time.monotonic()


# key -> (stored_at, value); order = least recently used first.
_entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()


def get(key: Hashable) -> Any | None:
    """Return the value stored under ``key``, or ``None``.

    A hit marks the entry as the most recently used. An entry whose age has
    reached ``SERIES_CACHE_MAX_AGE_S`` is dropped and never returned.
    """
    entry = _entries.get(key)
    if entry is None:
        return None
    stored_at, value = entry
    if clock() - stored_at >= SERIES_CACHE_MAX_AGE_S:
        _entries.pop(key, None)
        return None
    _entries.move_to_end(key)
    return value


def put(key: Hashable, value: Any) -> None:
    """Store ``value`` under ``key`` as the most recently used entry.

    Drops the least recently used entries beyond ``SERIES_CACHE_MAX_ENTRIES``.
    """
    _entries[key] = (clock(), value)
    _entries.move_to_end(key)
    while len(_entries) > SERIES_CACHE_MAX_ENTRIES:
        _entries.popitem(last=False)


def clear() -> None:
    """Drop every entry."""
    _entries.clear()


def size() -> int:
    """Number of stored entries (expired ones included until a get drops them)."""
    return len(_entries)
