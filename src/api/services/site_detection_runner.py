"""Run the site detectors on stored readings (ADR-030 §3.1, §4, §5).

- ``bindings_from_inventory``: the ``ChannelBinding`` list of one greenhouse,
  built from the rows of ``list_site_channels`` (the only inventory reader used
  here).
- ``calibrate_site_detectors``: plan every detector kind, store ``inactive`` /
  ``suspended`` / ``calibrating`` states, calibrate on clean weeks, compute the
  out-of-fold alert budget and decide ``shadow`` or ``alerting``.
- ``run_site_detectors``: calibrate (optional), detect over
  ``[span_start - lookback, span_end]``, upsert episodes, set ``evaluated_to``
  and demote an ``alerting`` binding that runs over budget; then write the
  ``anomaly_episodes`` rows of alert-mode episodes (``write_alert_rows``,
  ADR-030 §9.3).

Regime periods (ADR-107 D3, D5, D6, D7): the site context holds the scope's
``greenhouse_regime_periods`` rows as UTC day spans, read only through the
``site_context`` functions.

- Calibration: a week that overlaps a marked period is never a clean week
  (``select_clean_weeks(excluded_spans=...)``, and explicit clean weeks are
  filtered with ``week_in_regime``); stored params whose budget ``week_counts``
  name a week now marked are stale, so the binding is recalibrated on the
  weeks that remain, or goes to ``calibrating``.
- Detection: a kind for which ``site_context.detects_with_context`` is True
  gets ``context=`` in ``detect``; an episode for which
  ``site_context.assumes_crop`` is True and whose onset lies in a marked
  period is not written; a kind with ``continues_episodes = True`` extends its
  stored episode when the new one starts within ``episode_gap_hours`` of the
  stored row's reference time: its ``end_ts``, else its ``updated_at``
  (ADR-109 D7; ``updated_at`` is never earlier than the row's last firing
  sample, so a true continuation is never split). A kind whose class has
  ``continued_from`` rewrites the moved episode itself (ADR-109 D8). A kind
  whose class attribute ``private_lookback`` is exactly ``True`` gets the
  whole loaded frame, while every other kind gets it cut at ``span_start``
  minus the largest lookback of the non-private kinds (ADR-101 §11.8.9 D4).

Rules of this module:

- Every detector call (``plan``, ``calibrate``, ``detect``) runs in
  ``asyncio.to_thread``.
- All writes happen inside one SAVEPOINT (``db.begin_nested()``) and one
  nested SAVEPOINT per detector kind, so a failing detector fails only itself.
  Any exception is logged at WARNING and swallowed unless
  ``raise_on_error=True``; the caller's transaction is never broken and never
  committed here (the pattern of ``refresh_site_inventory`` and
  ``run_drift_watch_shadow``).
- Every ``params`` value passes ``assert_params_value`` and every ``evidence``
  value ``assert_json_value`` before it is written (ADR-090 D3).
- Nothing is kept between calls (ADR-030 §3.2, single replica): every input is
  read from the database on each call, and episodes are upserted on their key,
  so a second run over the same rows writes nothing new.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Optional, Sequence

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.site_detection_alerts import write_alert_rows
from src.api.services.site_detection_data import (
    WEEK,
    load_channel_frame,
    select_clean_weeks,
)
from src.api.services.site_detector_store import (
    set_evaluated_to,
    upsert_detector_state,
    upsert_episodes,
)
from src.api.services.site_detector_mutes import muted_detector_ids
from src.api.services.site_inventory import list_site_channels
from src.config import (
    SITE_DETECTOR_ALERTING_ENABLED,
    SITE_DETECTOR_BUDGET_P90,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
    SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON,
    SITE_DETECTOR_TARGET_CLEAN_WEEKS,
)
from src.db.models import (
    GreenhouseRegimePeriod,
    OperationalConfig,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.models.site_detection import site_context
from src.models.site_detection.budget import budget_stats, episodes_per_week, meets_budget
from src.models.site_detection.contracts import (
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    RegimePeriod,
    SiteContext,
    assert_json_value,
    assert_params_value,
)
from src.models.site_detection.registry import registered_detectors

logger = logging.getLogger(__name__)

_SUSPECT = "suspect"
_RUNNABLE_STATES = ("shadow", "alerting")
REASON_OVER_BUDGET = "shadow: over budget"
REASON_BUDGET_NOT_MET = "shadow: budget not yet met"
REASON_NOT_ENABLED = "shadow: alerting not enabled"
# An operator muted the kind at this greenhouse (site_detector_mutes): shadow,
# exactly as with the switch off. A mute never turns alerting on.
REASON_MUTED = "shadow: muted by operator"
# load_channel_frame reads [since, until); the detection frame includes span_end.
_INCLUSIVE_END = dt.timedelta(microseconds=1)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _utc(ts: Any) -> Optional[dt.datetime]:
    """Aware UTC datetime for a datetime / pandas Timestamp; None for None/NaT."""
    if ts is None:
        return None
    if isinstance(ts, pd.Timestamp):
        if pd.isna(ts):
            return None
        ts = ts.to_pydatetime()
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def _monday_floor(ts: dt.datetime) -> dt.datetime:
    t = _utc(ts)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - dt.timedelta(days=day.weekday())


def _week_key(ws: dt.datetime) -> str:
    return _utc(ws).isoformat()


def _calibrating_reason(n: int, m: int) -> str:
    return f"calibrating: {n} of {m} clean weeks"


@dataclass(frozen=True)
class _StoredState:
    """A plain snapshot of one ``site_detectors`` row (no ORM identity map)."""

    state: str
    reason: Optional[str]
    params: Any
    budget: Any
    clean_weeks_used: Optional[int]


@dataclass
class _Candidate:
    """A calibrated binding waiting for the shadow / alerting decision."""

    bound: Bound
    week_counts: dict[str, int]
    sticky_over_budget: bool = False
    params: Any = None
    budget: Any = None
    calibrated_from: Optional[dt.datetime] = None
    calibrated_to: Optional[dt.datetime] = None
    clean_weeks_used: Optional[int] = None


@dataclass
class _DetectorPlan:
    detector: Any
    entries: list = field(default_factory=list)


async def _stored_states(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, detector_id: str
) -> dict[str, _StoredState]:
    """Fresh column values of the detector's rows (column query: never stale ORM objects)."""
    rows = (
        await db.execute(
            select(
                SiteDetector.binding_key,
                SiteDetector.state,
                SiteDetector.state_reason,
                SiteDetector.params,
                SiteDetector.budget,
                SiteDetector.clean_weeks_used,
            ).where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id == detector_id,
            )
        )
    ).all()
    return {
        key: _StoredState(state=state, reason=reason, params=params, budget=budget, clean_weeks_used=used)
        for key, state, reason, params, budget, used in rows
    }


def bindings_from_inventory(rows: Iterable[Any]) -> list[ChannelBinding]:
    """``ChannelBinding`` per inventory row of ``list_site_channels``.

    Missing descriptor fields become empty strings (the binding holds plain
    strings only); a missing role is ``unclassified``.
    """
    return [
        ChannelBinding(
            channel_key=str(r.channel_key),
            role=str(r.role or "unclassified"),
            quantity=str(r.quantity or ""),
            unit=str(r.unit or ""),
            location=str(r.location or ""),
            status=str(r.status or ""),
        )
        for r in rows
    ]


def _plan_entries(entries: Any) -> list:
    """Check the plan result: Bound / Inactive entries, first entry per binding key."""
    out: list = []
    seen: set[str] = set()
    for e in list(entries):
        if not isinstance(e, (Bound, Inactive)):
            raise TypeError(f"plan returned {type(e).__name__}, expected Bound or Inactive")
        if e.binding_key in seen:
            continue
        seen.add(e.binding_key)
        out.append(e)
    return out


def _week_frames(
    frame: pd.DataFrame, weeks: Sequence[tuple[dt.datetime, dt.datetime]]
) -> dict[pd.Timestamp, pd.DataFrame]:
    idx = frame.index
    return {
        pd.Timestamp(_utc(ws)): frame.loc[(idx >= _utc(ws)) & (idx < _utc(we))].copy()
        for ws, we in sorted(weeks)
    }


def _accepts_context(detector: Any) -> bool:
    """ADR-048 D1: only a kind whose class attribute is exactly ``True`` gets the context.

    Identity with True, so a MagicMock or any other test double is called as before.
    """
    return getattr(detector, "accepts_site_context", False) is True


def _calibrates_per_season(detector: Any) -> bool:
    """ADR-048 §9.3: a kind calibrates per season only when it accepts the context
    AND its class attribute ``calibrates_per_season`` is exactly ``True``.

    Identity with True, as for ``accepts_site_context``, so a MagicMock or any
    other test double gets the newest clean weeks overall, as before.
    """
    return _accepts_context(detector) and getattr(detector, "calibrates_per_season", False) is True


def _rest_levels_per_season(detector: Any) -> bool:
    """ADR-090 D4: a kind gets rest weeks per season only when it accepts the context
    AND its class attribute ``rest_levels_per_season`` is exactly ``True``.

    Identity with True, as for ``calibrates_per_season``, so a MagicMock or any
    other test double gets no rest weeks and today's calls.
    """
    return _accepts_context(detector) and getattr(detector, "rest_levels_per_season", False) is True


def _wants_rest_weeks(detector: Any, bound: Bound, ctx: SiteContext) -> bool:
    """ADR-090 section 9.5.2 A1: whether the detector wants rest weeks for this binding.

    A kind without ``wants_season_rest_levels`` gets rest weeks as before;
    otherwise only an answer that is exactly ``True`` counts. The runner asks
    only after ``_rest_levels_per_season`` and a stored season map, so a
    MagicMock or any other test double is never asked.
    """
    if not hasattr(detector, "wants_season_rest_levels"):
        return True
    return detector.wants_season_rest_levels(bound, ctx) is True


def _merged_spans(
    spans: Iterable[tuple[dt.datetime, dt.datetime]],
) -> list[tuple[dt.datetime, dt.datetime]]:
    """``[start, end)`` spans sorted, with spans that overlap or touch merged (ADR-090 section 9.5.2 A3)."""
    merged: list[tuple[dt.datetime, dt.datetime]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _continues_episodes(detector: Any) -> bool:
    """ADR-107 D7: a kind whose class attribute ``continues_episodes`` is exactly ``True``
    continues its stored episode across runs. Identity with True, as ``_accepts_context``.
    """
    return getattr(detector, "continues_episodes", False) is True


def _private_lookback(detector: Any) -> bool:
    """ADR-101 §11.8.9 D4: a kind whose CLASS attribute ``private_lookback`` is exactly ``True``
    keeps its lookback to itself: it does not widen the frame the other kinds get. Read from the
    type with identity to True, so an instance attribute or a MagicMock gives False (the rule of
    ``site_context.detects_with_context``).
    """
    return getattr(type(detector), "private_lookback", False) is True


def _parse_week_key(key: Any) -> Optional[dt.datetime]:
    """The UTC week start of a stored ``week_counts`` key, or None when it cannot be parsed."""
    try:
        return _utc(dt.datetime.fromisoformat(str(key)))
    except (TypeError, ValueError):
        return None


def _learned_on_marked_week(row: Optional[_StoredState], ctx: SiteContext) -> bool:
    """ADR-107 D5: True when a week of the row's stored budget ``week_counts`` is now marked.

    Such params were learned on a week that is no longer clean. A key that
    cannot be parsed is ignored.
    """
    if row is None or row.params is None or not isinstance(row.budget, dict):
        return False
    week_counts = row.budget.get("week_counts")
    if not isinstance(week_counts, dict):
        return False
    for key in week_counts:
        ws = _parse_week_key(key)
        if ws is not None and site_context.week_in_regime(ctx, ws, ws + WEEK):
            return True
    return False


def _context_channels(bound: Bound) -> tuple[str, ...]:
    return tuple(getattr(bound, "context_channels", ()) or ())


def _frame_channels(bound: Bound) -> list[str]:
    """Bound channels, then the context channels (ADR-048 D1), without duplicates."""
    return list(dict.fromkeys([*bound.channels, *_context_channels(bound)]))


def _context_signature(detector: Any, bound: Bound, ctx: SiteContext) -> Any:
    """The detector's signature of ``ctx`` when it accepts context and offers one, else None."""
    if not _accepts_context(detector):
        return None
    fn = getattr(detector, "context_signature", None)
    if fn is None:
        return None
    return fn(bound, ctx)


def _day_start(day: dt.date) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)


async def _regime_periods(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[RegimePeriod]:
    """The scope's ``greenhouse_regime_periods`` rows as UTC day spans (ADR-107 D2).

    ``start`` = ``start_date`` 00:00 UTC; ``end`` = the day after ``end_date``
    00:00 UTC, or None for a NULL ``end_date`` (an open period).
    """
    rows = (
        await db.execute(
            select(
                GreenhouseRegimePeriod.id,
                GreenhouseRegimePeriod.kind,
                GreenhouseRegimePeriod.start_date,
                GreenhouseRegimePeriod.end_date,
            )
            .where(
                GreenhouseRegimePeriod.tenant_id == tenant_id,
                GreenhouseRegimePeriod.greenhouse_id == greenhouse_id,
            )
            .order_by(GreenhouseRegimePeriod.start_date, GreenhouseRegimePeriod.id)
        )
    ).all()
    return [
        RegimePeriod(
            period_id=str(pid),
            kind=str(kind),
            start=pd.Timestamp(_day_start(start)),
            end=None if end is None else pd.Timestamp(_day_start(end) + dt.timedelta(days=1)),
        )
        for pid, kind, start, end in rows
    ]


async def _site_context(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, bindings: Sequence[ChannelBinding]
) -> SiteContext:
    """The scope's context from its STORED ``operational_config`` row (ADR-048 D2)
    and its marked regime periods (ADR-107 D2, D3).

    Read from the database on every call (column query; no store, no code
    defaults): a scope without a row gets a context whose config parts are None,
    a scope without periods a context without periods. The runner reads the
    periods only through the ``site_context`` functions.
    """
    stored = (
        await db.execute(
            select(OperationalConfig.config_json).where(
                OperationalConfig.tenant_id == tenant_id,
                OperationalConfig.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    periods = await _regime_periods(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    return site_context.build_site_context(
        stored if isinstance(stored, Mapping) else None, bindings, regime_periods=periods
    )


def _calibrate_binding_sync(
    detector: Any,
    bound: Bound,
    frame: pd.DataFrame,
    weeks: Sequence[tuple[dt.datetime, dt.datetime]],
    ctx: Optional[SiteContext] = None,
    rest_weeks: Optional[Sequence[tuple[dt.datetime, dt.datetime]]] = None,
) -> tuple[Any, dict[str, int]]:
    """Calibrate on every clean week, then count out-of-fold episodes per week.

    For each clean week the detector is calibrated on the OTHER weeks only and
    detects on that week: no week is ever detected on with parameters it
    helped to learn. A detector that accepts the site context gets
    ``context=ctx`` in every calibrate call; every other detector is called
    with two arguments. Runs in a thread.

    With ``rest_weeks`` (ADR-090 D4), ``detector.season_rest_levels`` follows
    every calibrate call: once with all rest weeks, and per fold with the rest
    weeks without the fold week (matched by week start). Without them the
    calls are those of before ADR-090. Every ``season_rest_levels`` call of
    one call of this function gets the same new ``week_levels_cache`` dict,
    which is dropped when it returns (ADR-090 section 9.5.2 A2).
    """
    frames = _week_frames(frame, weeks)
    accepts = _accepts_context(detector)
    rest_frames = _week_frames(frame, rest_weeks) if rest_weeks is not None else None
    week_levels_cache: Optional[dict[Any, Any]] = {} if rest_frames is not None else None

    def calibrate(weekly: Mapping[Any, pd.DataFrame]) -> Any:
        if accepts:
            return detector.calibrate(bound, weekly, context=ctx)
        return detector.calibrate(bound, weekly)

    params = calibrate(frames)
    if rest_frames is not None:
        params = detector.season_rest_levels(
            bound, params, rest_frames, context=ctx, week_levels_cache=week_levels_cache
        )
    assert_params_value(params)
    counts: dict[str, int] = {}
    for week in frames:
        others = {k: v for k, v in frames.items() if k != week}
        fold_params = calibrate(others)
        if rest_frames is not None:
            rest_others = {k: v for k, v in rest_frames.items() if k != week}
            fold_params = detector.season_rest_levels(
                bound, fold_params, rest_others, context=ctx, week_levels_cache=week_levels_cache
            )
        episodes = list(_call_detect(detector, bound, frames[week], fold_params, ctx))
        counts[_week_key(week.to_pydatetime())] = int(episodes_per_week(episodes, [week])[0])
    return params, counts


def _call_detect(
    detector: Any, bound: Bound, frame: pd.DataFrame, params: Any, ctx: Optional[SiteContext]
) -> Iterable[Episode]:
    """``detect(bound, frame, params, context=ctx)`` for a kind that detects with the context (ADR-107 D7), else the three-argument call."""
    if site_context.detects_with_context(detector):
        return detector.detect(bound, frame, params, context=ctx)
    return detector.detect(bound, frame, params)


def _detect_sync(
    detector: Any, bound: Bound, frame: pd.DataFrame, params: Any, ctx: Optional[SiteContext] = None
) -> list[Episode]:
    cols = [c for c in _frame_channels(bound) if c in frame.columns]
    episodes = list(_call_detect(detector, bound, frame[cols], params, ctx))
    for ep in episodes:
        if not isinstance(ep, Episode):
            raise TypeError(f"detect returned {type(ep).__name__}, expected Episode")
        assert_json_value(dict(ep.evidence or {}))
    return episodes


def _ends_at_or_after(ep: Episode, span_start: dt.datetime) -> bool:
    if ep.ongoing:
        return True
    end = _utc(ep.end) if ep.end is not None else None
    if end is None:
        return True
    return end >= _utc(span_start)


# --------------------------------------------------------------------------- #
# calibration
# --------------------------------------------------------------------------- #


async def _plan(detector: Any, bindings: Sequence[ChannelBinding]) -> list:
    return _plan_entries(await asyncio.to_thread(detector.plan, list(bindings)))


async def _calibrate_detector(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    until: dt.datetime,
    detector: Any,
    entries: list,
    bindings: Sequence[ChannelBinding],
    clean_weeks: Optional[Sequence[tuple[dt.datetime, dt.datetime]]],
    ctx: SiteContext,
    muted: frozenset[str],
) -> None:
    """Store the lifecycle state of every planned binding of one detector kind.

    ``muted`` is the run's snapshot of the kinds an operator muted at this
    greenhouse (``site_detector_mutes``), read once per run.

    ADR-048 for a detector that accepts the site context: ``ctx`` goes into
    every calibrate call; a changed context signature recalibrates a binding
    that has enough clean weeks, also without new ones. Only a kind that also
    declares ``calibrates_per_season = True`` (§9.3) gets, with a stored season
    map and no explicit clean weeks, the newest clean weeks of each season as
    one sorted union; every other kind, accepting or not, gets the newest
    clean weeks overall, with or without a stored season map.

    ADR-090 D4: a kind with ``rest_levels_per_season = True`` and a stored
    season map also gets rest weeks (the explicit weeks, else the newest
    ``SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON`` clean weeks of each
    season) for ``season_rest_levels``; its pooled weeks, gates and
    ``calibrated_from`` / ``calibrated_to`` / ``clean_weeks_used`` are unchanged.
    ADR-090 section 9.5: the rest weeks are chosen only after both gates, for a
    binding that is really recalibrated and that the detector wants them for
    (``_wants_rest_weeks``), and the frame is loaded over the pooled span and
    the rest weeks only.
    """
    detector_id = detector.detector_id
    per_season = _calibrates_per_season(detector)
    rest_per_season = _rest_levels_per_season(detector)
    status_by_key = {b.channel_key: b.status for b in bindings}
    stored = await _stored_states(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, detector_id=detector_id
    )
    # ADR-107 D5: a week that overlaps a marked period is never a clean week.
    excluded_spans = site_context.regime_spans(ctx)
    explicit = (
        sorted(
            (_utc(ws), _utc(we))
            for ws, we in clean_weeks
            if not site_context.week_in_regime(ctx, ws, we)
        )
        if clean_weeks is not None
        else None
    )

    async def write(key: str, channels: Sequence[str] | None, state: str, reason: str, **kw: Any) -> None:
        await upsert_detector_state(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=key,
            state=state,
            reason=reason,
            channels=channels,
            **kw,
        )

    candidates: list[_Candidate] = []
    for entry in entries:
        if isinstance(entry, Inactive):
            await write(entry.binding_key, None, "inactive", entry.reason)
            continue
        bound: Bound = entry
        channels = list(bound.channels)
        suspect = [c for c in channels if status_by_key.get(c) == _SUSPECT]
        if suspect:
            await write(bound.binding_key, channels, "suspended", f"suspended: channel {suspect[0]} suspect")
            continue

        row = stored.get(bound.binding_key)
        has_params = row is not None and row.params is not None
        used = (row.clean_weeks_used or 0) if has_params else 0
        max_weeks = max(SITE_DETECTOR_TARGET_CLEAN_WEEKS, used + SITE_DETECTOR_MIN_CLEAN_WEEKS)
        if explicit is not None:
            weeks = explicit
        elif per_season and ctx.season_map is not None:
            # ADR-048 D4, §9.3: only for a kind that calibrates per season, the
            # newest clean weeks of each season, as one sorted union.
            season_map = ctx.season_map
            selected: set[tuple[dt.datetime, dt.datetime]] = set()
            for name in site_context.season_names(season_map):
                selected.update(
                    await select_clean_weeks(
                        db,
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        channel_keys=channels,
                        until=until,
                        max_weeks=max_weeks,
                        week_filter=lambda ws, _we, name=name, smap=season_map: (
                            site_context.week_season(ws, smap) == name
                        ),
                        excluded_spans=excluded_spans,
                    )
                )
            weeks = sorted(selected)
        else:
            weeks = await select_clean_weeks(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                channel_keys=channels,
                until=until,
                max_weeks=max_weeks,
                excluded_spans=excluded_spans,
            )
        n = len(weeks)
        # ADR-107 D5: params learned on a week that is now marked are stale.
        stale = _learned_on_marked_week(row, ctx)

        # ADR-048 D1: a changed context signature means the stored params were
        # learned under another context.
        sig_now = _context_signature(detector, bound, ctx)
        sig_stored = (
            row.params.get("site_context_signature")
            if has_params and isinstance(row.params, dict)
            else None
        )
        context_changed = sig_now != sig_stored

        if (
            has_params
            and not stale
            and n < used + SITE_DETECTOR_MIN_CLEAN_WEEKS
            and not (context_changed and n >= SITE_DETECTOR_MIN_CLEAN_WEEKS)
        ):
            # Not enough new clean weeks: keep params and budget, re-decide the state.
            budget = row.budget if isinstance(row.budget, dict) else {}
            week_counts = budget.get("week_counts") if isinstance(budget.get("week_counts"), dict) else {}
            candidates.append(
                _Candidate(
                    bound=bound,
                    week_counts={str(k): int(v) for k, v in week_counts.items()},
                    sticky_over_budget=(row.state == "shadow" and row.reason == REASON_OVER_BUDGET),
                )
            )
            continue

        if n < SITE_DETECTOR_MIN_CLEAN_WEEKS:
            await write(
                bound.binding_key,
                channels,
                "calibrating",
                _calibrating_reason(n, SITE_DETECTOR_MIN_CLEAN_WEEKS),
            )
            continue

        # ADR-090 D4, section 9.5: rest weeks per season, chosen after and
        # apart from the pooled weeks, only for a binding that passed both
        # gates above and that the detector wants them for.
        rest_weeks: Optional[list[tuple[dt.datetime, dt.datetime]]] = None
        if rest_per_season and ctx.season_map is not None and _wants_rest_weeks(detector, bound, ctx):
            if explicit is not None:
                rest_weeks = list(explicit)
            else:
                rest_map = ctx.season_map
                rest_selected: set[tuple[dt.datetime, dt.datetime]] = set()
                for name in site_context.season_names(rest_map):
                    rest_selected.update(
                        await select_clean_weeks(
                            db,
                            tenant_id=tenant_id,
                            greenhouse_id=greenhouse_id,
                            channel_keys=channels,
                            until=until,
                            max_weeks=SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON,
                            week_filter=lambda ws, _we, name=name, smap=rest_map: (
                                site_context.week_season(ws, smap) == name
                            ),
                            excluded_spans=excluded_spans,
                        )
                    )
                rest_weeks = sorted(rest_selected)

        since = min(ws for ws, _ in weeks)
        upto = max(we for _, we in weeks)
        if rest_weeks is None:
            frame = await load_channel_frame(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                since=since,
                until=upto,
                channel_keys=_frame_channels(bound),
            )
        else:
            # ADR-090 section 9.5.2 A3: the pooled span and each rest week,
            # merged where they overlap or touch; one load per merged span,
            # oldest first, joined in time order. No row between them is read.
            span_frames = [
                await load_channel_frame(
                    db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    since=span_since,
                    until=span_until,
                    channel_keys=_frame_channels(bound),
                )
                for span_since, span_until in _merged_spans([(since, upto), *rest_weeks])
            ]
            frame = span_frames[0] if len(span_frames) == 1 else pd.concat(span_frames)
        params, week_counts = await asyncio.to_thread(
            _calibrate_binding_sync, detector, bound, frame, list(weeks), ctx, rest_weeks
        )
        stats = budget_stats(list(week_counts.values()))
        candidates.append(
            _Candidate(
                bound=bound,
                week_counts=week_counts,
                params=params,
                budget={**stats, "week_counts": week_counts},
                calibrated_from=since,
                calibrated_to=upto,
                clean_weeks_used=n,
            )
        )

    if not candidates:
        return

    # Budget of the kind at this site: per-week counts summed over its bindings.
    total: dict[str, int] = defaultdict(int)
    for c in candidates:
        for week, count in c.week_counts.items():
            total[week] += int(count)
    kind_meets_budget = meets_budget(budget_stats(list(total.values())))
    switch_on = SITE_DETECTOR_ALERTING_ENABLED.get(detector_id) is True
    is_muted = detector_id in muted

    for c in candidates:
        if c.sticky_over_budget:
            state, reason = "shadow", REASON_OVER_BUDGET
        elif not switch_on:
            state, reason = "shadow", REASON_NOT_ENABLED
        elif is_muted:
            state, reason = "shadow", REASON_MUTED
        elif not kind_meets_budget:
            state, reason = "shadow", REASON_BUDGET_NOT_MET
        else:
            state, reason = "alerting", None
        await write(
            c.bound.binding_key,
            list(c.bound.channels),
            state,
            reason,
            params=c.params,
            budget=c.budget,
            calibrated_from=c.calibrated_from,
            calibrated_to=c.calibrated_to,
            clean_weeks_used=c.clean_weeks_used,
        )


async def _plan_and_calibrate(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    until: dt.datetime,
    detectors: Sequence[Any],
    bindings: Sequence[ChannelBinding],
    calibrate: bool,
    clean_weeks: Optional[Sequence[tuple[dt.datetime, dt.datetime]]],
    raise_on_error: bool,
    ctx: SiteContext,
    muted: frozenset[str],
) -> list[_DetectorPlan]:
    """Plan (and calibrate) each detector in its own SAVEPOINT; return the plans that succeeded."""
    plans: list[_DetectorPlan] = []
    for detector in detectors:
        detector_id = getattr(detector, "detector_id", repr(detector))
        try:
            async with db.begin_nested():
                entries = await _plan(detector, bindings)
                if calibrate:
                    await _calibrate_detector(
                        db,
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        until=until,
                        detector=detector,
                        entries=entries,
                        bindings=bindings,
                        clean_weeks=clean_weeks,
                        ctx=ctx,
                        muted=muted,
                    )
            plans.append(_DetectorPlan(detector=detector, entries=entries))
        except Exception:
            logger.warning(
                "site detector %s calibration failed for tenant=%s greenhouse=%s",
                detector_id,
                tenant_id,
                greenhouse_id,
                exc_info=True,
            )
            if raise_on_error:
                raise
    return plans


async def _load_bindings(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[ChannelBinding]:
    rows = await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    return bindings_from_inventory(rows)


async def calibrate_site_detectors(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    until: dt.datetime,
    detectors: Optional[Sequence[Any]] = None,
    clean_weeks: Optional[Sequence[tuple[dt.datetime, dt.datetime]]] = None,
    raise_on_error: bool = False,
) -> None:
    """Plan and calibrate every detector kind of one greenhouse (ADR-030 §5 lifecycle).

    ``detectors`` defaults to ``registered_detectors()`` (a test seam).
    ``clean_weeks`` replaces ``select_clean_weeks`` with explicit
    ``(start, end)`` spans (the PR-12 harness passes its calibration weeks).
    Never commits; never raises unless ``raise_on_error=True``.
    """
    try:
        async with db.begin_nested():
            bindings = await _load_bindings(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            ctx = await _site_context(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, bindings=bindings)
            muted = await muted_detector_ids(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            await _plan_and_calibrate(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                until=until,
                detectors=list(registered_detectors() if detectors is None else detectors),
                bindings=bindings,
                calibrate=True,
                clean_weeks=clean_weeks,
                raise_on_error=raise_on_error,
                ctx=ctx,
                muted=muted,
            )
    except Exception:
        logger.warning(
            "site detector calibration failed for tenant=%s greenhouse=%s",
            tenant_id,
            greenhouse_id,
            exc_info=True,
        )
        if raise_on_error:
            raise


# --------------------------------------------------------------------------- #
# detection
# --------------------------------------------------------------------------- #


async def _alert_counts_by_week(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str,
    binding_key: str,
    weeks: Sequence[tuple[dt.datetime, dt.datetime]],
) -> list[int]:
    """Alert-mode episodes of one binding per week, counted by onset."""
    since = min(ws for ws, _ in weeks)
    upto = max(we for _, we in weeks)
    onsets = [
        _utc(ts)
        for (ts,) in (
            await db.execute(
                select(SiteDetectorEpisode.onset_ts).where(
                    SiteDetectorEpisode.tenant_id == tenant_id,
                    SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                    SiteDetectorEpisode.detector_id == detector_id,
                    SiteDetectorEpisode.binding_key == binding_key,
                    SiteDetectorEpisode.mode == "alert",
                    SiteDetectorEpisode.onset_ts >= since,
                    SiteDetectorEpisode.onset_ts < upto,
                )
            )
        ).all()
    ]
    return [sum(1 for o in onsets if ws <= o < we) for ws, we in weeks]


def _continued_sync(detector: Any, ep: Episode, onset: pd.Timestamp) -> Episode:
    """``detector.continued_from(ep, onset)``, checked as ``_detect_sync`` checks ``detect`` (ADR-109 D8)."""
    moved = detector.continued_from(ep, onset)
    if not isinstance(moved, Episode):
        raise TypeError(f"continued_from returned {type(moved).__name__}, expected Episode")
    if _utc(moved.onset) != _utc(onset):
        raise ValueError(f"continued_from returned onset {moved.onset}, expected {onset}")
    assert_json_value(dict(moved.evidence or {}))
    return moved


async def _continue_stored(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector: Any,
    detector_id: str,
    binding_key: str,
    episodes: Sequence[Episode],
    gap: dt.timedelta,
) -> list[Episode]:
    """ADR-107 D7, one condition one episode: continue the stored episode across runs.

    The reference time of a stored episode of the same binding is its
    ``end_ts``, else its ``updated_at`` (ADR-109 D7). A new episode continues
    the stored one only when ``stored onset < onset <= reference + gap``, and
    then takes the stored onset, so the upsert extends the stored row.
    ``updated_at`` is never earlier than the row's last firing sample, so a true
    continuation is never split; ``detected_ts`` is not a reference, because it
    is the first firing sample of a run and would split a long ongoing episode.
    Of several qualifying stored episodes, the newest onset wins. When the
    kind's class has a callable ``continued_from``, the moved episode is
    ``detector.continued_from(ep, stored onset)`` (in ``asyncio.to_thread``;
    it must be an ``Episode`` with exactly the stored onset and JSON evidence),
    else ``replace(ep, onset=stored onset)`` (ADR-109 D8). Every other episode
    is returned unchanged.
    """
    latest = max(_utc(ep.onset) for ep in episodes)
    stored = [
        (_utc(onset), _utc(end) if end is not None else _utc(updated))
        for onset, end, updated in (
            await db.execute(
                select(
                    SiteDetectorEpisode.onset_ts,
                    SiteDetectorEpisode.end_ts,
                    SiteDetectorEpisode.updated_at,
                ).where(
                    SiteDetectorEpisode.tenant_id == tenant_id,
                    SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                    SiteDetectorEpisode.detector_id == detector_id,
                    SiteDetectorEpisode.binding_key == binding_key,
                    SiteDetectorEpisode.onset_ts < latest,
                )
            )
        ).all()
    ]
    if not stored:
        return list(episodes)
    continued_from = getattr(type(detector), "continued_from", None)
    out: list[Episode] = []
    for ep in episodes:
        onset = _utc(ep.onset)
        qualifying = [
            s_onset
            for s_onset, reference in stored
            if s_onset < onset and reference is not None and onset <= reference + gap
        ]
        if not qualifying:
            out.append(ep)
            continue
        new_onset = pd.Timestamp(max(qualifying))
        if callable(continued_from):
            out.append(await asyncio.to_thread(_continued_sync, detector, ep, new_onset))
        else:
            out.append(replace(ep, onset=new_onset))
    return out


async def _detect_detector(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
    trigger: str,
    plan: _DetectorPlan,
    frame: pd.DataFrame,
    stored: Mapping[str, _StoredState],
    muted: frozenset[str],
    ctx: Optional[SiteContext],
) -> int:
    detector = plan.detector
    detector_id = detector.detector_id
    continues = _continues_episodes(detector)
    written = 0
    # A muted kind writes no new alert-mode episodes, whatever its stored state
    # (the calibration of this run already stored it as shadow). An alert-mode
    # episode that was open at mute time keeps its mode (upsert_episodes) and
    # runs out; write_alert_rows gives no muted kind a new row (ADR-081 §2).
    is_muted = detector_id in muted
    # Demotion weeks: the two newest complete UTC weeks ending at or before span_end.
    last_end = _monday_floor(span_end)
    demotion_weeks = [(last_end - 2 * WEEK, last_end - WEEK), (last_end - WEEK, last_end)]

    for entry in plan.entries:
        if not isinstance(entry, Bound):
            continue
        row = stored.get(entry.binding_key)
        if row is None or row.state not in _RUNNABLE_STATES:
            continue
        episodes = await asyncio.to_thread(_detect_sync, detector, entry, frame, row.params, ctx)
        keep = [ep for ep in episodes if _ends_at_or_after(ep, span_start)]
        # ADR-107 D6: an episode that assumes a crop and starts inside a marked
        # period is not written (rule by onset, in either mode).
        keep = [
            ep
            for ep in keep
            if not (
                site_context.assumes_crop(detector, entry, ctx, ep)
                and site_context.regime_at(ctx, ep.onset) is not None
            )
        ]
        if continues and keep:
            keep = await _continue_stored(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                detector=detector,
                detector_id=detector_id,
                binding_key=entry.binding_key,
                episodes=keep,
                gap=dt.timedelta(hours=float(detector.episode_gap_hours)),
            )
        # ADR-048 D4: a shadow_only episode is always written in shadow mode.
        shadow_only = [ep for ep in keep if getattr(ep, "shadow_only", False)]
        regular = [ep for ep in keep if not getattr(ep, "shadow_only", False)]
        groups = (
            (regular, "alert" if row.state == "alerting" and not is_muted else "shadow"),
            (shadow_only, "shadow"),
        )
        for group, mode in groups:
            if not group:
                continue
            written += await upsert_episodes(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                detector_id=detector_id,
                binding_key=entry.binding_key,
                episodes=group,
                mode=mode,
                trigger=trigger,
            )

    for entry in plan.entries:
        await set_evaluated_to(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=entry.binding_key,
            evaluated_to=span_end,
        )

    for entry in plan.entries:
        if not isinstance(entry, Bound):
            continue
        row = stored.get(entry.binding_key)
        if row is None or row.state != "alerting" or is_muted:
            continue
        counts = await _alert_counts_by_week(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=entry.binding_key,
            weeks=demotion_weeks,
        )
        if all(c > SITE_DETECTOR_BUDGET_P90 for c in counts):
            await upsert_detector_state(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                detector_id=detector_id,
                binding_key=entry.binding_key,
                state="shadow",
                reason=REASON_OVER_BUDGET,
                channels=list(entry.channels),
            )
    return written


async def _run(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
    trigger: str,
    calibrate: bool,
    detectors: Sequence[Any],
    raise_on_error: bool,
    muted: frozenset[str],
) -> int:
    bindings = await _load_bindings(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    ctx = await _site_context(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, bindings=bindings)
    plans = await _plan_and_calibrate(
        db,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        until=span_end,
        detectors=detectors,
        bindings=bindings,
        calibrate=calibrate,
        clean_weeks=None,
        raise_on_error=raise_on_error,
        ctx=ctx,
        muted=muted,
    )
    if not plans:
        return 0

    stored_by_detector: dict[str, dict[str, _StoredState]] = {}
    union: dict[str, None] = {}
    lookback_hours = 0.0
    shared_lookback_hours = 0.0
    any_private = False
    for p in plans:
        did = p.detector.detector_id
        stored = await _stored_states(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, detector_id=did)
        stored_by_detector[did] = stored
        kind_lookback = float(getattr(p.detector, "lookback_hours", 0.0) or 0.0)
        lookback_hours = max(lookback_hours, kind_lookback)
        if _private_lookback(p.detector):
            any_private = True
        else:
            shared_lookback_hours = max(shared_lookback_hours, kind_lookback)
        for e in p.entries:
            if isinstance(e, Bound) and e.binding_key in stored and stored[e.binding_key].state in _RUNNABLE_STATES:
                for c in _frame_channels(e):
                    union[c] = None

    if union:
        frame = await load_channel_frame(
            db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            since=_utc(span_start) - dt.timedelta(hours=lookback_hours),
            until=_utc(span_end) + _INCLUSIVE_END,
            channel_keys=list(union),
        )
    else:
        frame = pd.DataFrame(index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))

    # ADR-101 §11.8.9 D4: the non-private kinds get the frame of the shared
    # lookback; with no private kind (or no difference) the same object as before.
    shared_frame = frame
    if any_private and shared_lookback_hours != lookback_hours:
        shared_since = _utc(span_start) - dt.timedelta(hours=shared_lookback_hours)
        shared_frame = frame.loc[frame.index >= shared_since]

    written = 0
    for p in plans:
        did = p.detector.detector_id
        kind_frame = frame if _private_lookback(p.detector) else shared_frame
        try:
            async with db.begin_nested():
                written_here = await _detect_detector(
                    db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    span_start=span_start,
                    span_end=span_end,
                    trigger=trigger,
                    plan=p,
                    frame=kind_frame,
                    stored=stored_by_detector[did],
                    muted=muted,
                    ctx=ctx,
                )
            written += written_here
        except Exception:
            logger.warning(
                "site detector %s detection failed for tenant=%s greenhouse=%s trigger=%s",
                did,
                tenant_id,
                greenhouse_id,
                trigger,
                exc_info=True,
            )
            if raise_on_error:
                raise
    return written


async def run_site_detectors(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
    trigger: str,
    calibrate: bool = True,
    detectors: Optional[Sequence[Any]] = None,
    raise_on_error: bool = False,
    alert_episode_ids: list[str] | None = None,
) -> int:
    """Run the site detectors of one greenhouse over ``[span_start, span_end]``.

    Returns the number of episodes upserted (inserted or updated). With
    ``calibrate=True`` the detectors are first calibrated with
    ``until=span_end``. One frame ``[span_start - max lookback_hours,
    span_end]`` is loaded for the union of the bound and context channels of
    every ``shadow`` / ``alerting`` binding; a kind whose class attribute
    ``private_lookback`` is exactly ``True`` gets that whole frame, every
    other kind the frame cut at ``span_start`` minus the largest lookback of
    the non-private kinds (ADR-101 §11.8.9 D4). Episodes ending before
    ``span_start`` are not written; ``alerting`` bindings write
    ``mode='alert'``, ``shadow`` bindings ``mode='shadow'``, and a
    ``shadow_only`` episode is always ``mode='shadow'`` (ADR-048 D4; an
    existing row keeps its mode). The site context comes from the scope's
    stored ``operational_config`` row, read on every call (ADR-048 D2).
    ``evaluated_to`` is set to ``span_end`` for every planned binding. An
    ``alerting`` binding whose alert-mode episodes exceed
    ``SITE_DETECTOR_BUDGET_P90`` in each of the two newest complete UTC weeks
    before ``span_end`` goes back to ``shadow`` ("shadow: over budget").
    Last, inside the same SAVEPOINT, ``write_alert_rows`` gives every
    alert-mode episode of the scope its ``anomaly_episodes`` row (ADR-030
    §9.3); the returned count does not include those rows.

    ``detectors`` defaults to ``registered_detectors()`` (a test seam). Never
    commits; never raises unless ``raise_on_error=True`` (then 0 is not
    returned and the exception propagates after the WARNING).

    ADR-056 D1: when ``alert_episode_ids`` is a list, the ids of the
    ``anomaly_episodes`` rows ``write_alert_rows`` inserted are appended to it,
    in its order, only after the SAVEPOINT has been released without error; on
    any exception (swallowed, or re-raised with ``raise_on_error``) nothing is
    appended. The caller offers them to ``enqueue_explanations`` after its
    commit. The return value is unchanged (detector episodes upserted).
    """
    try:
        async with db.begin_nested():
            # One mute snapshot per run, shared by calibration, detection and
            # the alert rows (ADR-081 §2).
            muted = await muted_detector_ids(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            written = await _run(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                span_start=span_start,
                span_end=span_end,
                trigger=trigger,
                calibrate=calibrate,
                detectors=list(registered_detectors() if detectors is None else detectors),
                raise_on_error=raise_on_error,
                muted=muted,
            )
            # ADR-030 §9.3: alert-mode episodes get their anomaly_episodes row;
            # a muted kind gets no new one (ADR-081 §2).
            inserted_alert_ids = await write_alert_rows(
                db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, trigger=trigger, muted=muted
            )
    except Exception:
        logger.warning(
            "site detectors failed for tenant=%s greenhouse=%s trigger=%s",
            tenant_id,
            greenhouse_id,
            trigger,
            exc_info=True,
        )
        if raise_on_error:
            raise
        return 0
    # ADR-056 D1: the SAVEPOINT exited cleanly, so the rows are in the session.
    if alert_episode_ids is not None:
        alert_episode_ids.extend(inserted_alert_ids or ())
    return written


# --------------------------------------------------------------------------- #
# public names for the regime pass (ADR-109 D11)
# --------------------------------------------------------------------------- #


async def load_channel_bindings(db: AsyncSession, *, tenant_id: str, greenhouse_id: str) -> list[ChannelBinding]:
    """The scope's ``ChannelBinding`` list from its channel inventory."""
    return await _load_bindings(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)


async def load_site_context(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str, bindings: Sequence[ChannelBinding]
) -> SiteContext:
    """The scope's site context: stored operational config, bindings and marked regime periods."""
    return await _site_context(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id, bindings=bindings)


async def plan_detector(detector: Any, bindings: Sequence[ChannelBinding]) -> list:
    """The detector's plan entries for ``bindings``, with ``plan`` run in ``asyncio.to_thread``."""
    return await _plan(detector, bindings)


def to_utc(ts: Any) -> Optional[dt.datetime]:
    """Aware UTC datetime for a datetime / pandas Timestamp; None for None/NaT."""
    return _utc(ts)


__all__ = [
    "bindings_from_inventory",
    "calibrate_site_detectors",
    "load_channel_bindings",
    "load_site_context",
    "plan_detector",
    "run_site_detectors",
    "to_utc",
]
