"""Site context helpers for site detectors (ADR-048 D1, D2, D4).

Pure functions: no database, no store, no clock, no environment. This module
imports nothing from ``src.api``, ``src.db``, ``src.live`` or ``src.vendors``.

- ``build_site_context`` keeps only the valid parts of the scope's **stored**
  operational config document (never the merged code defaults, ADR-048 D2).
- ``is_day``, ``season_of``, ``week_season`` and ``season_names`` read a
  timestamp's UTC hour or month, the convention of ``band_breach_detector``.
- ``calibrate_by_season`` and ``detect_by_season`` wrap a detector's own
  calibrate and detect: pooled params stay at the top level, per-season params
  sit under ``params["seasonal"]``, and an episode from the pooled params in a
  season without its own usable calibration is ``shadow_only`` (ADR-048 D4).
- ``context_signature`` is the stable digest a detector stores in its params
  so the runner can tell when the context changed (ADR-048 D1).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.models.site_detection.contracts import ChannelBinding, Episode, SiteContext

# Calendar facts, not tuned values: the months of a season map, the hours of a
# day, and the offset from a Monday week start to its Thursday (ADR-048 D4).
_MONTH_KEYS: Tuple[str, ...] = tuple(str(m) for m in range(1, 13))
_HOURS_PER_DAY = 24
_WEEK_START_TO_THURSDAY = pd.Timedelta(days=3)

CalibrateOne = Callable[[Mapping[Any, pd.DataFrame]], Dict[str, Any]]
DetectOne = Callable[[pd.DataFrame, Mapping[str, Any]], List[Episode]]


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_day_window(raw: Any) -> Optional[Dict[str, int]]:
    """``{'start_hour', 'end_hour'}`` when both are ints in 0..23 and differ, else None.

    The rule of ``operational_config_service._validate_day_window``.
    """
    if not isinstance(raw, Mapping):
        return None
    start = raw.get("start_hour")
    end = raw.get("end_hour")
    for hour in (start, end):
        if not _is_int(hour) or not 0 <= hour < _HOURS_PER_DAY:
            return None
    if start == end:
        return None
    return {"start_hour": int(start), "end_hour": int(end)}


def _valid_season_map(raw: Any) -> Optional[Dict[str, str]]:
    """The month -> season map with str keys when it covers months 1..12 with non-empty names."""
    if not isinstance(raw, Mapping):
        return None
    as_str = {str(k): v for k, v in raw.items()}
    if any(m not in as_str for m in _MONTH_KEYS):
        return None
    if any(not isinstance(v, str) or not v for v in as_str.values()):
        return None
    return {m: as_str[m] for m in _MONTH_KEYS}


def build_site_context(
    stored_config: Optional[Mapping[str, Any]],
    bindings: Sequence[ChannelBinding],
) -> SiteContext:
    """A ``SiteContext`` from the scope's stored ``config_json`` (or None) and its bindings.

    Each part is kept only when valid; a missing or malformed part is None and
    the other parts are kept. No code default is filled in (ADR-048 D2).
    """
    doc: Mapping[str, Any] = stored_config if isinstance(stored_config, Mapping) else {}
    setpoints = doc.get("setpoints")
    return SiteContext(
        day_window=_valid_day_window(doc.get("day_window")),
        season_map=_valid_season_map(doc.get("season_map")),
        setpoints=dict(setpoints) if isinstance(setpoints, Mapping) else None,
        bindings=tuple(bindings),
    )


def is_day(hours: Any, day_window: Mapping[str, int]) -> np.ndarray:
    """Boolean array: is each UTC hour (0..23) inside ``day_window``.

    ``start < end``: ``start <= h < end``; otherwise the day spans midnight:
    ``h >= start or h < end`` (``band_breach_detector._is_day``).
    """
    h = np.asarray(hours)
    start = int(day_window["start_hour"])
    end = int(day_window["end_hour"])
    if start < end:
        return np.asarray((h >= start) & (h < end), dtype=bool)
    return np.asarray((h >= start) | (h < end), dtype=bool)


def _str_map(season_map: Mapping[Any, Any]) -> Dict[str, str]:
    return {str(k): str(v) for k, v in season_map.items()}


def season_names(season_map: Mapping[Any, Any]) -> Tuple[str, ...]:
    """The distinct season names of ``season_map``, sorted."""
    return tuple(sorted({str(v) for v in season_map.values()}))


def _utc(ts: Any) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def season_of(index: Any, season_map: Mapping[Any, Any]) -> np.ndarray:
    """Array of season names, one per timestamp of ``index``, by UTC month."""
    idx = pd.DatetimeIndex(index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    smap = _str_map(season_map)
    return np.array([smap[str(m)] for m in idx.month], dtype=str)


def week_season(week_start: Any, season_map: Mapping[Any, Any]) -> str:
    """The season of a week: that of ``week_start`` + 3 days (its Thursday), UTC."""
    thursday = _utc(week_start) + _WEEK_START_TO_THURSDAY
    return _str_map(season_map)[str(thursday.month)]


def _week_season_of(week: Any, frame: pd.DataFrame, season_map: Mapping[str, str]) -> Optional[str]:
    """Season of a clean week by its key when it is a timestamp, else by its frame's first sample."""
    if isinstance(week, (datetime, pd.Timestamp)):
        return week_season(week, season_map)
    if frame is None or len(frame.index) == 0:
        return None
    first = _utc(frame.index[0]).normalize()
    monday = first - pd.Timedelta(days=first.weekday())
    return week_season(monday, season_map)


def calibrate_by_season(
    calibrate_one: CalibrateOne,
    clean_frames_by_week: Mapping[Any, pd.DataFrame],
    season_map: Mapping[Any, Any],
) -> Dict[str, Any]:
    """Pooled params at the top level plus per-season params under ``seasonal``.

    Adds ``pooled_usable`` (the pooled ``usable``), ``seasonal`` =
    ``{'season_map': ..., 'seasons': {name: params}}`` and sets ``usable`` to
    pooled usable or any season usable. A season with no clean week is
    calibrated on an empty mapping.
    """
    smap = _str_map(season_map)
    pooled = dict(calibrate_one(clean_frames_by_week))
    by_season: Dict[str, Dict[Any, pd.DataFrame]] = {name: {} for name in season_names(smap)}
    for week, frame in clean_frames_by_week.items():
        name = _week_season_of(week, frame, smap)
        if name is not None:
            by_season[name][week] = frame
    seasons = {name: dict(calibrate_one(weeks)) for name, weeks in by_season.items()}
    pooled_usable = bool(pooled.get("usable"))
    result = dict(pooled)
    result["pooled_usable"] = pooled_usable
    result["seasonal"] = {"season_map": smap, "seasons": seasons}
    result["usable"] = pooled_usable or any(bool(p.get("usable")) for p in seasons.values())
    return result


def _tag(episodes: Sequence[Episode], name: str, months: set, calibration: str, shadow_only: bool) -> List[Episode]:
    return [
        replace(
            ep,
            evidence={**ep.evidence, "season": name, "calibration": calibration},
            shadow_only=shadow_only,
        )
        for ep in episodes
        if _utc(ep.onset).month in months
    ]


def detect_by_season(detect_one: DetectOne, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
    """Episodes per season of their onset (ADR-048 D4).

    Without ``seasonal`` in ``params``: ``detect_one(frame, params)``. With it,
    a season with usable own params keeps the episodes of those params;
    otherwise, when the pooled params are usable, it keeps the pooled episodes
    marked ``shadow_only``; otherwise nothing. Sorted by onset.
    """
    if "seasonal" not in params:
        return list(detect_one(frame, params))
    seasonal = params["seasonal"]
    smap = _str_map(seasonal["season_map"])
    seasons: Mapping[str, Any] = seasonal.get("seasons") or {}
    pooled_usable = bool(params.get("pooled_usable"))
    pooled_params = {k: v for k, v in params.items() if k != "seasonal"}
    pooled_params["usable"] = True
    pooled_episodes: Optional[List[Episode]] = None

    out: List[Episode] = []
    for name in season_names(smap):
        months = {int(m) for m, s in smap.items() if s == name}
        own = seasons.get(name)
        if isinstance(own, Mapping) and own.get("usable"):
            out.extend(_tag(detect_one(frame, own), name, months, "season", False))
        elif pooled_usable:
            if pooled_episodes is None:
                pooled_episodes = list(detect_one(frame, pooled_params))
            out.extend(_tag(pooled_episodes, name, months, "pooled", True))
    out.sort(key=lambda ep: _utc(ep.onset))
    return out


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def context_signature(parts: Mapping[str, Any]) -> Optional[str]:
    """sha256 hex of the JSON of ``parts`` without None values (sorted keys); None when nothing is left."""
    kept = {k: v for k, v in (parts or {}).items() if v is not None}
    if not kept:
        return None
    text = json.dumps(_plain(kept), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
