"""Site-detector contracts (ADR-030 §4).

The data types and the protocol every site detector kind implements. Plain
values only: this module imports nothing from ``src.api``, ``src.db``,
``src.live`` or ``src.vendors`` and reads no clock.

A *frame* is a ``pandas.DataFrame`` indexed by UTC timestamp with one float
column per channel key. ``params`` (from ``calibrate``) and ``evidence`` (on an
``Episode``) are JSON values: ``assert_json_value`` checks them, and
``assert_params_value`` checks ``params`` with the longer list limit of
ADR-090 D3. ``evidence``
holds aggregates only (counts, means, quantiles, durations, verdict words),
never a series (ADR-030 §4).

Site context (ADR-048 D1). ``SiteContext`` carries the scope's stored
operational config parts (``day_window``, ``season_map``, ``setpoints``) and
the site's channel bindings, as plain values. A kind that sets the class
attribute ``accepts_site_context = True`` is calibrated with
``calibrate(bound, clean_frames_by_week, context=<SiteContext or None>)`` and
offers ``context_signature(bound, context) -> Optional[str]``; ``detect`` keeps
its signature (everything detection needs is frozen into ``params``). Every
other kind is called exactly as before. ``Bound.context_channels`` lists
channels a detector reads without being bound to them; ``Episode.shadow_only``
marks an episode the runner must never write as an alert (ADR-048 D4).

Calibration per season (ADR-048 section 9.3). A kind that sets the class
attribute ``calibrates_per_season = True`` is given, when the scope has a
stored season map and no explicit weeks, the newest clean weeks of each
season instead of the newest clean weeks overall.

Rest levels per season (ADR-090 D2, D4). A kind that sets the class attribute
``rest_levels_per_season = True`` offers
``season_rest_levels(bound, params, rest_frames_by_week, context=...,
week_levels_cache=...) -> dict``: the runner calls it after every
``calibrate`` call (the full calibration with all rest weeks, each fold with
the rest weeks other than its fold week) and uses what it returns as the
params. ``week_levels_cache`` is
an optional mapping the runner owns for one calibration of one binding; the
detector keeps no state between calls. Such a kind may also offer
``wants_season_rest_levels(bound, context) -> bool``: the runner asks it per
binding first and chooses rest weeks only when it is absent or returns
exactly ``True`` (ADR-090 section 9.5.2).

Regime periods (ADR-107 D2, D3). The ``regime_periods`` field of ``SiteContext`` holds the
user's marked periods (``RegimePeriod``, kind in ``REGIME_KINDS``) as plain
values. Only ``site_context`` reads them (``regime_at`` and its three forms);
no other module touches the field.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple, Union, runtime_checkable

import pandas as pd

from src.config import SITE_DETECTOR_EVIDENCE_MAX_LIST, SITE_DETECTOR_PARAMS_MAX_LIST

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
    """A planned binding: the detector runs on ``channels`` (channel keys).

    ``context_channels`` are channel keys the detector reads without being
    bound to them (e.g. a light channel, ADR-048 D1). They never count for
    clean-week coverage, for ``suspended``, or as episode channels.
    """

    binding_key: str
    channels: Tuple[str, ...]
    context_channels: Tuple[str, ...] = ()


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
    verdict words), never a series (ADR-030 §4). ``shadow_only`` True means the
    runner must never write this episode as an alert (ADR-048 D4).
    """

    channel: str
    channels: Tuple[str, ...]
    onset: pd.Timestamp
    detected: pd.Timestamp
    end: Any
    ongoing: bool
    evidence: Dict[str, Any] = field(default_factory=dict)
    shadow_only: bool = False


# Kinds of a marked regime period (ADR-107 D4): the house is empty, or it has
# no crop. A vocabulary, not a tuned value.
REGIME_EMPTY = "empty"
REGIME_NO_CROP = "no_crop"
REGIME_KINDS: Tuple[str, ...] = (REGIME_EMPTY, REGIME_NO_CROP)


@dataclass(frozen=True)
class RegimePeriod:
    """One marked period of a greenhouse (ADR-107 D2).

    ``start`` is a UTC timestamp (inclusive), ``end`` a UTC timestamp
    (exclusive) or None for an open period. ``kind`` is one of
    ``REGIME_KINDS``. Read only through ``site_context.regime_at`` and its
    forms (ADR-107 D3).
    """

    period_id: str
    kind: str
    start: pd.Timestamp
    end: Optional[pd.Timestamp] = None


@dataclass(frozen=True)
class SiteContext:
    """The scope's stored operational config parts and the site's bindings (ADR-048 D1).

    Each config part is None when it is absent or malformed in the stored
    document; code defaults are never filled in. Built by
    ``site_context.build_site_context``. ``regime_periods`` are the valid
    marked periods sorted by start (ADR-107 D3); read them only through
    ``site_context.regime_at`` and its forms.
    """

    day_window: Optional[Mapping[str, int]] = None
    season_map: Optional[Mapping[str, str]] = None
    setpoints: Optional[Mapping[str, Any]] = None
    bindings: Tuple[ChannelBinding, ...] = ()
    regime_periods: Tuple[RegimePeriod, ...] = ()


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

    Optional site context (ADR-048 D1), deliberately not a member of this
    protocol: a kind that sets the class attribute
    ``accepts_site_context = True`` is calibrated with
    ``calibrate(bound, clean_frames_by_week, context=<SiteContext or None>)``
    and offers ``context_signature(bound, context) -> Optional[str]``.
    ``detect`` keeps its signature.
    """

    detector_id: str
    lookback_hours: float

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        ...

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        ...

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        ...


def _assert_value(obj: Any, path: str, max_list: int, limit_name: str) -> None:
    """The type rules of ``assert_json_value`` with the list limit ``max_list`` (named ``limit_name``)."""
    # bool and int first: exact builtin types only, so numpy scalars fail.
    t = type(obj)
    if obj is None or t in (bool, int, str):
        return
    if t is float:
        if not math.isfinite(obj):
            raise ValueError(f"{path}: non-finite float {obj!r}")
        return
    if t in (list, tuple):
        if len(obj) > max_list:
            raise ValueError(
                f"{path}: list of {len(obj)} items exceeds {limit_name}="
                f"{max_list} (aggregates only, never a series)"
            )
        for i, item in enumerate(obj):
            _assert_value(item, f"{path}[{i}]", max_list, limit_name)
        return
    if t is dict:
        for key, value in obj.items():
            if type(key) is not str:
                raise ValueError(f"{path}: non-str key {key!r}")
            _assert_value(value, f"{path}.{key}", max_list, limit_name)
        return
    raise ValueError(f"{path}: not a JSON value: {t.__module__}.{t.__qualname__}")


def assert_json_value(obj: Any, _path: str = "$") -> None:
    """Raise ``ValueError`` unless ``obj`` is a plain JSON value.

    Allowed: None, bool, int, finite float, str, list/tuple of allowed values
    of length at most ``SITE_DETECTOR_EVIDENCE_MAX_LIST``, and dict with str
    keys and allowed values. Rejected: NaN, inf, numpy scalars or arrays, and
    any other type. The list limit keeps ``evidence`` to aggregates: it holds
    counts, means, quantiles, durations and verdict words, never a series
    (ADR-030 §4).
    """
    _assert_value(obj, _path, SITE_DETECTOR_EVIDENCE_MAX_LIST, "SITE_DETECTOR_EVIDENCE_MAX_LIST")


def assert_params_value(obj: Any, _path: str = "$") -> None:
    """Raise ``ValueError`` unless ``obj`` is a plain JSON value fit for detector ``params``.

    The rules of ``assert_json_value`` with the list limit
    ``SITE_DETECTOR_PARAMS_MAX_LIST`` (read at call time) instead of
    ``SITE_DETECTOR_EVIDENCE_MAX_LIST`` (ADR-090 D3): a list of rest levels per
    season may be longer than an evidence list, and still cannot hold a series.
    Evidence is still checked with ``assert_json_value``.
    """
    _assert_value(obj, _path, SITE_DETECTOR_PARAMS_MAX_LIST, "SITE_DETECTOR_PARAMS_MAX_LIST")
