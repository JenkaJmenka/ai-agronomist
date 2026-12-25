"""Read-only data access for the site detectors (ADR-030 §3.1, §5).

- ``load_channel_frame``: the detection frame, one float column per channel key
  from ``RawReading.data``, at the stored cadence (never resampled).
- ``select_clean_weeks``: the UTC weeks (Monday 00:00) a site detector may
  calibrate on. ``excluded_spans`` (the scope's marked regime periods,
  ADR-107 D5) drops every week that overlaps a span, and an episode row whose
  onset lies inside a span blocks no week. ``exclude_frozen=True`` (condition
  (e), ADR-101 section 11.7.7) also drops a week in which a requested channel
  holds one exact value for ``min(STUCK_TOLERANT_MIN_HOURS_GRID)`` hours, with
  a refill from older weeks and a fallback to the unscreened weeks.
- ``newest_raw_timestamp`` and ``scopes_with_rows_after``: what the detection
  timer needs to decide which greenhouses have new rows.

Every query filters by ``tenant_id`` and greenhouse, and only non-synthetic
rows are read (``non_synthetic_source``, ADR-010). Nothing here writes.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import (
    SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
    STUCK_TOLERANT_MIN_HOURS_GRID,
)
from src.db.models import (
    AnomalyEpisodeRecord,
    RawReading,
    SiteChannelEvent,
    SiteDetectorEpisode,
)
from src.db.provenance import non_synthetic_source

WEEK = dt.timedelta(days=7)

_ALERT_MODE = "alert"
_SUSPECT_STATUS = "suspect"


# ----------------------------- helpers ------------------------------------ #


def _utc(ts: dt.datetime) -> dt.datetime:
    """A UTC-aware datetime. A naive value (SQLite returns those) is UTC."""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def _monday_floor(ts: dt.datetime) -> dt.datetime:
    """Monday 00:00 UTC of the week containing ``ts``."""
    t = _utc(ts)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - dt.timedelta(days=day.weekday())


def _to_float_or_nan(val: Any) -> float:
    """``val`` as a finite float, else NaN (missing, non-numeric, NaN, inf).

    A JSON boolean is not a reading: it maps to NaN, not to 0.0 / 1.0.
    """
    if val is None or isinstance(val, bool):
        return math.nan
    try:
        f = float(val)
    except (TypeError, ValueError):
        return math.nan
    return f if math.isfinite(f) else math.nan


def _empty_frame(channel_keys: Sequence[str]) -> pd.DataFrame:
    index = pd.DatetimeIndex([], tz="UTC", name="timestamp")
    return pd.DataFrame({k: pd.Series(dtype=float) for k in channel_keys}, index=index)


def _build_frame(
    rows: Sequence[tuple[dt.datetime, Any]], channel_keys: Sequence[str]
) -> pd.DataFrame:
    """Pure frame building; runs in a thread. ``rows`` are in timestamp order."""
    keys = list(dict.fromkeys(channel_keys))
    if not rows:
        return _empty_frame(keys)
    timestamps = [_utc(ts) for ts, _ in rows]
    columns: dict[str, list[float]] = {k: [] for k in keys}
    for _, data in rows:
        blob = data if isinstance(data, dict) else {}
        for k in keys:
            columns[k].append(_to_float_or_nan(blob.get(k)))
    index = pd.DatetimeIndex(pd.to_datetime(timestamps, utc=True), name="timestamp")
    frame = pd.DataFrame({k: np.asarray(v, dtype=float) for k, v in columns.items()}, index=index)
    # Stable sort, so "first" below is the first row in query order.
    frame = frame.sort_index(kind="mergesort")
    return frame[~frame.index.duplicated(keep="first")]


# ----------------------------- frame -------------------------------------- #


async def load_channel_frame(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    since: dt.datetime,
    until: dt.datetime,
    channel_keys: Sequence[str],
) -> pd.DataFrame:
    """Non-synthetic ``raw_readings`` of one scope in ``[since, until)``.

    Returns one float column per requested key (in the given order) indexed by
    UTC timestamp at the stored cadence. A value that is missing, non-numeric,
    NaN or inf is NaN. Duplicate timestamps keep the first row. An empty
    window gives an empty frame with the requested columns.
    """
    stmt = (
        select(RawReading.timestamp, RawReading.data)
        .where(
            RawReading.tenant_id == tenant_id,
            RawReading.greenhouse_id == greenhouse_id,
            RawReading.timestamp >= since,
            RawReading.timestamp < until,
            non_synthetic_source(RawReading.source),
        )
        .order_by(RawReading.timestamp, RawReading.id)
    )
    rows = [(ts, data) for ts, data in (await db.execute(stmt)).all()]
    return await asyncio.to_thread(_build_frame, rows, list(channel_keys))


# ----------------------------- clean weeks -------------------------------- #


def _overlaps(
    onset: dt.datetime, end: dt.datetime | None, ongoing: bool, ws: dt.datetime, we: dt.datetime
) -> bool:
    """``[onset, end]`` meets ``[ws, we)``; an ongoing or open row runs on from onset."""
    if _utc(onset) >= we:
        return False
    if ongoing or end is None:
        return True
    return _utc(end) >= ws


_Span = tuple[dt.datetime, dt.datetime | None]


def _spans(excluded_spans: Sequence[_Span] | None) -> list[_Span]:
    """``excluded_spans`` as UTC ``(start, end or None)``; [] for None."""
    return [(_utc(s), None if e is None else _utc(e)) for s, e in (excluded_spans or ())]


def _week_in_span(ws: dt.datetime, we: dt.datetime, spans: Sequence[_Span]) -> bool:
    """The half-open week ``[ws, we)`` overlaps a half-open span ``[start, end)`` (open end: no end)."""
    return any(s < we and (e is None or e > ws) for s, e in spans)


def _onset_in_span(onset: dt.datetime, spans: Sequence[_Span]) -> bool:
    """``start <= onset < end`` for some span (open end: no end)."""
    t = _utc(onset)
    return any(s <= t and (e is None or t < e) for s, e in spans)


def _week_has_coverage(
    frame: pd.DataFrame, ws: dt.datetime, we: dt.datetime, channel_keys: Sequence[str]
) -> bool:
    """Condition (a): each channel has finite samples for the coverage floor.

    The expected sample count is the week's length over the median interval of
    the week's own rows. Fewer than two rows: no interval, not clean.
    """
    week = frame.loc[(frame.index >= ws) & (frame.index < we)]
    if len(week) < 2:
        return False
    steps = np.diff(week.index.asi8)  # nanoseconds
    median_ns = float(np.median(steps))
    if median_ns <= 0:
        return False
    expected = (we - ws) / dt.timedelta(microseconds=median_ns / 1000.0)
    floor = SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE * expected
    for k in channel_keys:
        finite = int(np.isfinite(week[k].to_numpy(dtype=float)).sum())
        if finite < floor:
            return False
    return True


def _week_has_frozen_run(
    frame: pd.DataFrame,
    ws: dt.datetime,
    we: dt.datetime,
    channel_keys: Sequence[str],
    min_hours: float,
) -> bool:
    """Condition (e): some channel holds one exact value for ``min_hours`` or more.

    Per channel, the rows of ``[ws, we)`` in time order. A frozen run is a row
    of consecutive samples that are all finite and all equal (``==``, no
    tolerance) to the run's first sample; a non-finite value or a different
    value ends it. True when the first and last timestamps of one run are at
    least ``min_hours`` hours apart.
    """
    week = frame.loc[(frame.index >= ws) & (frame.index < we)]
    if len(week) < 2:
        return False
    times = week.index.asi8  # nanoseconds, ascending
    span_ns = pd.Timedelta(hours=min_hours).value
    for k in channel_keys:
        values = week[k].to_numpy(dtype=float)
        start: int | None = None
        for i, v in enumerate(values):
            if not math.isfinite(v):
                start = None
            elif start is None or v != values[start]:
                start = i
            elif times[i] - times[start] >= span_ns:
                return True
    return False


def _screen_flags(
    frame: pd.DataFrame,
    weeks: Sequence[tuple[dt.datetime, dt.datetime]],
    channel_keys: Sequence[str],
    min_hours: float,
) -> list[tuple[bool, bool]]:
    """``(coverage, frozen)`` per week, in one pass for one thread call."""
    return [
        (
            _week_has_coverage(frame, ws, we, channel_keys),
            _week_has_frozen_run(frame, ws, we, channel_keys, min_hours),
        )
        for ws, we in weeks
    ]


def _coverage_flags(
    frame: pd.DataFrame,
    weeks: Sequence[tuple[dt.datetime, dt.datetime]],
    channel_keys: Sequence[str],
) -> list[bool]:
    return [_week_has_coverage(frame, ws, we, channel_keys) for ws, we in weeks]


async def _oldest_raw_timestamp(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, before: dt.datetime
) -> dt.datetime | None:
    stmt = select(func.min(RawReading.timestamp)).where(
        RawReading.tenant_id == tenant_id,
        RawReading.greenhouse_id == greenhouse_id,
        RawReading.timestamp < before,
        non_synthetic_source(RawReading.source),
    )
    value = (await db.execute(stmt)).scalar_one_or_none()
    return _utc(value) if value is not None else None


async def _blocked_weeks(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channel_keys: Sequence[str],
    weeks: Sequence[tuple[dt.datetime, dt.datetime]],
    excluded_spans: Sequence[tuple[dt.datetime, dt.datetime | None]] | None = None,
) -> set[int]:
    """Indexes of ``weeks`` hit by conditions (b), (c) or (d).

    One query per table over the whole span of ``weeks``. An ``anomaly_episodes``
    or alert-mode ``site_detector_episodes`` row whose onset lies inside one of
    ``excluded_spans`` blocks no week (ADR-107 D5); None or [] keeps every row.
    """
    if not weeks:
        return set()
    spans = _spans(excluded_spans)
    span_start = min(ws for ws, _ in weeks)
    span_end = max(we for _, we in weeks)

    # (b) any anomaly_episodes row of the scope.
    anomaly_rows = (
        await db.execute(
            select(
                AnomalyEpisodeRecord.onset_ts,
                AnomalyEpisodeRecord.end_ts,
                AnomalyEpisodeRecord.is_ongoing,
            ).where(
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
                AnomalyEpisodeRecord.onset_ts < span_end,
                or_(
                    AnomalyEpisodeRecord.is_ongoing.is_(True),
                    AnomalyEpisodeRecord.end_ts >= span_start,
                ),
            )
        )
    ).all()

    # (c) alert-mode site detector episodes only; shadow never blocks a week.
    detector_rows = (
        await db.execute(
            select(
                SiteDetectorEpisode.onset_ts,
                SiteDetectorEpisode.end_ts,
                SiteDetectorEpisode.is_ongoing,
            ).where(
                SiteDetectorEpisode.tenant_id == tenant_id,
                SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                SiteDetectorEpisode.mode == _ALERT_MODE,
                SiteDetectorEpisode.onset_ts < span_end,
                or_(
                    SiteDetectorEpisode.is_ongoing.is_(True),
                    SiteDetectorEpisode.end_ts.is_(None),
                    SiteDetectorEpisode.end_ts >= span_start,
                ),
            )
        )
    ).all()

    # (d) a requested channel turned suspect inside the week.
    event_times: list[dt.datetime] = []
    if channel_keys:
        event_times = [
            _utc(ts)
            for (ts,) in (
                await db.execute(
                    select(SiteChannelEvent.occurred_at).where(
                        SiteChannelEvent.tenant_id == tenant_id,
                        SiteChannelEvent.greenhouse_id == greenhouse_id,
                        SiteChannelEvent.channel_key.in_(list(channel_keys)),
                        SiteChannelEvent.new_status == _SUSPECT_STATUS,
                        SiteChannelEvent.occurred_at >= span_start,
                        SiteChannelEvent.occurred_at < span_end,
                    )
                )
            ).all()
        ]

    if spans:
        anomaly_rows = [r for r in anomaly_rows if not _onset_in_span(r[0], spans)]
        detector_rows = [r for r in detector_rows if not _onset_in_span(r[0], spans)]

    blocked: set[int] = set()
    for i, (ws, we) in enumerate(weeks):
        if any(_overlaps(o, e, bool(g), ws, we) for o, e, g in anomaly_rows):
            blocked.add(i)
        elif any(_overlaps(o, e, bool(g), ws, we) for o, e, g in detector_rows):
            blocked.add(i)
        elif any(ws <= t < we for t in event_times):
            blocked.add(i)
    return blocked


async def select_clean_weeks(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channel_keys: Sequence[str],
    until: dt.datetime,
    max_weeks: int,
    week_filter: Callable[[dt.datetime, dt.datetime], bool] | None = None,
    excluded_spans: Sequence[tuple[dt.datetime, dt.datetime | None]] | None = None,
    exclude_frozen: bool = False,
) -> list[tuple[dt.datetime, dt.datetime]]:
    """Clean UTC weeks ``(monday_00:00, next_monday_00:00)``, newest first.

    A week is a candidate when it ends at or before ``until`` and starts on or
    after the Monday of the scope's oldest non-synthetic row. It is clean when
    (a) every requested channel has finite samples for at least
    ``SITE_DETECTOR_CLEAN_WEEK_MIN_COVERAGE`` of the week's expected samples
    (expected from the week's own median sample interval); (b) no
    ``anomaly_episodes`` row of the scope overlaps it; (c) no alert-mode
    ``site_detector_episodes`` row overlaps it (shadow rows do not count);
    (d) no ``site_channel_events`` row of a requested channel with
    ``new_status='suspect'`` falls in it. At most ``max_weeks`` are returned.

    ``week_filter`` (optional, ``(week_start, week_end) -> bool``): a candidate
    week is dropped before the blocked and coverage tests unless the filter
    returns True; ``max_weeks`` then counts the weeks that pass (ADR-048 D4,
    clean weeks per season). None: every candidate week is tested.

    ``excluded_spans`` (optional, ``(start, end or None)`` half-open spans, the
    marked regime periods of ADR-107 D5): a candidate week that overlaps a span
    is dropped before the blocked and coverage tests (``max_weeks`` counts the
    weeks that remain, as with ``week_filter``), and an ``anomaly_episodes`` or
    alert-mode ``site_detector_episodes`` row whose onset lies inside a span
    blocks no week. None or []: exactly the behaviour without it.

    ``exclude_frozen`` (default False, ADR-101 section 11.7.7): when True, a
    week is clean only if also (e) no requested channel holds a frozen run in
    it: consecutive finite samples all exactly equal to the run's first, whose
    first and last timestamps are at least ``min(STUCK_TOLERANT_MIN_HOURS_GRID)``
    hours apart (a non-finite or different value ends a run). Refill: the
    search goes on to older weeks until ``max_weeks`` weeks pass (a) to (e).
    Fallback: when every candidate is read and fewer than
    ``SITE_DETECTOR_MIN_CLEAN_WEEKS`` weeks pass (e), the call returns what it
    returns with False (the newest ``max_weeks`` weeks that pass (a) to (d)),
    so no binding goes to ``calibrating`` because of (e). False: exactly the
    behaviour without it.
    """
    if max_weeks <= 0:
        return []
    keys = list(dict.fromkeys(channel_keys))
    last_end = _monday_floor(until)
    oldest = await _oldest_raw_timestamp(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, before=last_end
    )
    if oldest is None:
        return []
    first_start = _monday_floor(oldest)
    n_weeks = int((last_end - first_start) / WEEK)
    # Newest first.
    weeks = [(last_end - (i + 1) * WEEK, last_end - i * WEEK) for i in range(n_weeks)]
    if week_filter is not None:
        weeks = [(ws, we) for ws, we in weeks if week_filter(ws, we)]
    spans = _spans(excluded_spans)
    if spans:
        weeks = [(ws, we) for ws, we in weeks if not _week_in_span(ws, we, spans)]
    if not weeks:
        return []

    blocked = await _blocked_weeks(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        channel_keys=keys,
        weeks=weeks,
        excluded_spans=spans,
    )
    candidates = [w for i, w in enumerate(weeks) if i not in blocked]

    # Coverage needs the rows; load them in blocks of weeks, newest first, and
    # stop as soon as enough clean weeks are found.
    block = max(max_weeks, 4)
    clean: list[tuple[dt.datetime, dt.datetime]] = []
    # Condition (e) only: the weeks the call returns without the screen (the
    # fallback), and the shortest window of the stuck_tolerant grid.
    unscreened: list[tuple[dt.datetime, dt.datetime]] = []
    min_hours = min(STUCK_TOLERANT_MIN_HOURS_GRID)
    for start in range(0, len(candidates), block):
        chunk = candidates[start : start + block]
        since = min(ws for ws, _ in chunk)
        upto = max(we for _, we in chunk)
        frame = await load_channel_frame(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            since=since,
            until=upto,
            channel_keys=keys,
        )
        if exclude_frozen:
            pairs = await asyncio.to_thread(_screen_flags, frame, chunk, keys, min_hours)
            for week, (covered, frozen) in zip(chunk, pairs):
                if not covered:
                    continue
                if len(unscreened) < max_weeks:
                    unscreened.append(week)
                if not frozen:
                    clean.append(week)
                    if len(clean) >= max_weeks:
                        return clean
            continue
        flags = await asyncio.to_thread(_coverage_flags, frame, chunk, keys)
        for week, ok in zip(chunk, flags):
            if ok:
                clean.append(week)
                if len(clean) >= max_weeks:
                    return clean
    if exclude_frozen and len(clean) < SITE_DETECTOR_MIN_CLEAN_WEEKS:
        return unscreened
    return clean


# ----------------------------- timer -------------------------------------- #


async def newest_raw_timestamp(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> dt.datetime | None:
    """Timestamp (UTC) of the scope's newest non-synthetic row, or None."""
    stmt = select(func.max(RawReading.timestamp)).where(
        RawReading.tenant_id == tenant_id,
        RawReading.greenhouse_id == greenhouse_id,
        non_synthetic_source(RawReading.source),
    )
    value = (await db.execute(stmt)).scalar_one_or_none()
    return _utc(value) if value is not None else None


async def scopes_with_rows_after(
    db: AsyncSession,
    *,
    after_by_scope: Mapping[tuple[str, str], dt.datetime | None],
) -> list[tuple[str, str]]:
    """Scopes ``(tenant_id, greenhouse_id)`` with a non-synthetic row after their mark.

    A mark of None means "never evaluated": any non-synthetic row counts. The
    result keeps the input order. One indexed existence query per scope.
    """
    out: list[tuple[str, str]] = []
    for (tenant_id, greenhouse_id), after in after_by_scope.items():
        conds: list[Any] = [
            RawReading.tenant_id == tenant_id,
            RawReading.greenhouse_id == greenhouse_id,
            non_synthetic_source(RawReading.source),
        ]
        if after is not None:
            conds.append(RawReading.timestamp > after)
        found = (await db.execute(select(RawReading.id).where(*conds).limit(1))).first()
        if found is not None:
            out.append((tenant_id, greenhouse_id))
    return out


__all__ = [
    "load_channel_frame",
    "newest_raw_timestamp",
    "scopes_with_rows_after",
    "select_clean_weeks",
]
