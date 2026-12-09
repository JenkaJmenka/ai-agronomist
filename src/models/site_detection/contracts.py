"""Site-detector contracts (ADR-030 §4).

The data types and the protocol every site detector kind implements. Plain
values only: this module imports nothing from ``src.api``, ``src.db``,
``src.live`` or ``src.vendors`` and reads no clock.

A *frame* is a ``pandas.DataFrame`` indexed by UTC timestamp with one float
column per channel key. ``params`` (from ``calibrate``) and ``evidence`` (on an
``Episode``) are JSON values: ``assert_json_value`` checks them. ``evidence``
holds aggregates only (counts, means, quantiles, durations, verdict words),
never a series (ADR-030 §4).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Protocol, Sequence, Tuple, Union, runtime_checkable

import pandas as pd

from src.config import SITE_DETECTOR_EVIDENCE_MAX_LIST

# Detector lifecycle states (ADR-030 §5, ADR-016 §4.2). The storage CHECK uses
# the same five values.
STATES: Tuple[str, ...] = ("inactive", "calibrating", "shadow", "alerting", "suspended")


@dataclass(frozen=True)
class ChannelBinding:
    """One site channel as the backend describes it (ADR-016 §2.1-§2.2).

    All fields are plain strings built from the site channel inventory.
    ``role``, ``quantity`` and ``status`` use the ADR-016 vocabulary
    (e.g. role ``indoor_sensor``, status ``measured``). ``channel_key`` is an
    opaque identifier: no detector selects a channel by its key.
    """

    channel_key: str
    role: str
    quantity: str
    unit: str
    location: str
    status: str


@dataclass(frozen=True)
class Bound:
    """A planned binding: the detector runs on ``channels`` (channel keys)."""

    binding_key: str
    channels: Tuple[str, ...]


@dataclass(frozen=True)
class Inactive:
    """A planned binding that cannot run, with an ADR-016 §3.2 reason."""

    binding_key: str
    reason: str


PlanEntry = Union[Bound, Inactive]


@dataclass(frozen=True)
class Episode:
    """One detected episode.

    ``channel`` is the channel the episode is attributed to; ``channels`` the
    bound channels it involved. ``onset``/``detected``/``end`` are UTC
    timestamps (``end`` is None while ``ongoing``). ``evidence`` is a JSON
    value holding aggregates only (counts, means, quantiles, durations,
    verdict words), never a series (ADR-030 §4).
    """

    channel: str
    channels: Tuple[str, ...]
    onset: pd.Timestamp
    detected: pd.Timestamp
    end: Any
    ongoing: bool
    evidence: Dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class SiteDetector(Protocol):
    """A site detector kind (ADR-030 §4).

    - ``plan(bindings)`` maps the site's channel bindings to ``Bound`` or
      ``Inactive`` entries.
    - ``calibrate(bound, clean_frames_by_week)`` learns ``params`` (a JSON
      value) from clean weekly frames only; there is deliberately no
      parameter through which fault data could enter.
    - ``detect(bound, frame, params)`` returns episodes whose ``evidence`` is a
      JSON value of aggregates only, never a series.
    """

    detector_id: str
    lookback_hours: float

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        ...

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        ...

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        ...


def assert_json_value(obj: Any, _path: str = "$") -> None:
    """Raise ``ValueError`` unless ``obj`` is a plain JSON value.

    Allowed: None, bool, int, finite float, str, list/tuple of allowed values
    of length at most ``SITE_DETECTOR_EVIDENCE_MAX_LIST``, and dict with str
    keys and allowed values. Rejected: NaN, inf, numpy scalars or arrays, and
    any other type. The list limit keeps ``evidence`` to aggregates: it holds
    counts, means, quantiles, durations and verdict words, never a series
    (ADR-030 §4).
    """
    # bool and int first: exact builtin types only, so numpy scalars fail.
    t = type(obj)
    if obj is None or t in (bool, int, str):
        return
    if t is float:
        if not math.isfinite(obj):
            raise ValueError(f"{_path}: non-finite float {obj!r}")
        return
    if t in (list, tuple):
        if len(obj) > SITE_DETECTOR_EVIDENCE_MAX_LIST:
            raise ValueError(
                f"{_path}: list of {len(obj)} items exceeds SITE_DETECTOR_EVIDENCE_MAX_LIST="
                f"{SITE_DETECTOR_EVIDENCE_MAX_LIST} (aggregates only, never a series)"
            )
        for i, item in enumerate(obj):
            assert_json_value(item, f"{_path}[{i}]")
        return
    if t is dict:
        for key, value in obj.items():
            if type(key) is not str:
                raise ValueError(f"{_path}: non-str key {key!r}")
            assert_json_value(value, f"{_path}.{key}")
        return
    raise ValueError(f"{_path}: not a JSON value: {t.__module__}.{t.__qualname__}")
