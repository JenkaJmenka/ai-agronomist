"""Site channel inventory service (ADR-026 §2, §4, §5, §6).

Pure functions (``compute_channel_metrics``, ``classify``, ``apply_transition``)
plus the database entry points. ``refresh_site_inventory`` leaves the
transaction to its caller; ``declare_live_channels`` owns its own session.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import logging
import math
from collections import Counter
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.reading_annotations import ANNOTATION_KEYS
from src.api.services.site_inventory_settings import SiteInventorySettings
from src.config import OOB_LIMITS, SITE_INVENTORY_MIN_DECISION_SPAN_HOURS
from src.db.models import RawReading, SiteChannel, SiteChannelEvent
from src.db.provenance import non_synthetic_source
from src.vendors.channel_roles import ChannelDescriptor, declare_interim
from src.vendors.connext_headers import connext_vendor_fields

logger = logging.getLogger(__name__)

_CHECK_TRIGGERS = frozenset({"placeholder", "sparse", "flatlined", "duplicate"})

# ADR-028 §2 (review N2): the daily refresh touches a channel absent from the
# window only when its stored status is one of these. An absent 'imputed' or
# 'placeholder' channel would otherwise flip to 'sparse' on every daily run and
# lose its metrics; it is left untouched instead.
_DAILY_ABSENT_TOUCH_STATUSES = frozenset({"measured", "suspect", "calibrating"})

# ADR-041 §4: daily-cycle (diurnal) metrics. They describe the data and never
# decide anything: ``classify`` and no detector read these two constants, and
# the diurnal keys never change a status. They are therefore module constants
# here, not ml-engineer's ``src/config.py`` thresholds.
DIURNAL_MIN_SPAN_HOURS = 72.0
DIURNAL_MIN_HOURS = 20

DIURNAL_KEYS: tuple[str, ...] = (
    "diurnal_hours_covered",
    "diurnal_amplitude",
    "diurnal_peak_hour_utc",
    "diurnal_corr_light",
    "diurnal_corr_outdoor_temp",
    "diurnal_computed_to",
)

# reference name -> (effective role, effective quantity) of the reference key
_DIURNAL_REFERENCES: dict[str, tuple[str, str]] = {
    "light": ("exogenous_weather", "global_radiation"),
    "outdoor_temp": ("exogenous_weather", "air_temperature"),
}


# --------------------------------------------------------------------------- #
# Pure functions
# --------------------------------------------------------------------------- #


def _num(x: Any) -> float | None:
    """Float for a finite number, else None (JSON-safe)."""
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _aware(ts: dt.datetime) -> dt.datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def compute_channel_metrics(
    timestamps: Sequence[dt.datetime],
    values: Sequence[Any],
    *,
    row_count: int,
    oob_limits: tuple[float, float] | None,
) -> dict[str, Any]:
    """Metrics of one channel over a span (ADR-026 §4.2). Never holds NaN/inf."""
    pairs = []
    for ts, v in zip(timestamps, values):
        f = _num(v)
        if f is not None and ts is not None:
            pairs.append((_aware(ts), f))
    pairs.sort(key=lambda p: p[0])
    finite_count = len(pairs)

    metrics: dict[str, Any] = {
        "span_start": None,
        "span_end": None,
        "row_count": int(row_count),
        "finite_count": finite_count,
        "coverage_ratio": (finite_count / row_count) if row_count > 0 else None,
        "span_hours": 0.0,
        "distinct_values": 0,
        "mode_value": None,
        "mode_share": None,
        "longest_constant_run": 0,
        "min_nonzero_step": None,
        "diff_robust_std": None,
        "min": None,
        "max": None,
        "mean": None,
        "oob_share": None,
    }
    if finite_count == 0:
        return metrics

    ts_list = [p[0] for p in pairs]
    vals = np.array([p[1] for p in pairs], dtype=float)
    metrics["span_start"] = ts_list[0].isoformat()
    metrics["span_end"] = ts_list[-1].isoformat()

    if finite_count >= 2:
        secs = np.array([(b - a).total_seconds() for a, b in zip(ts_list, ts_list[1:])])
        positive = secs[secs > 0]
        median_step = float(np.median(positive)) if positive.size else 0.0
        total = (ts_list[-1] - ts_list[0]).total_seconds() + median_step
        metrics["span_hours"] = _num(total / 3600.0) or 0.0

    counts = Counter(vals.tolist())
    top = max(counts.values())
    mode_value = min(v for v, c in counts.items() if c == top)
    metrics["distinct_values"] = len(counts)
    metrics["mode_value"] = _num(mode_value)
    metrics["mode_share"] = _num(top / finite_count)

    run = longest = 1
    for a, b in zip(vals[:-1], vals[1:]):
        run = run + 1 if a == b else 1
        longest = max(longest, run)
    metrics["longest_constant_run"] = int(longest)

    if finite_count >= 2:
        diffs = np.diff(vals)
        nonzero = np.abs(diffs[diffs != 0])
        if nonzero.size:
            metrics["min_nonzero_step"] = _num(nonzero.min())
        mad = float(np.median(np.abs(diffs - np.median(diffs))))
        metrics["diff_robust_std"] = _num(1.4826 * mad)

    metrics["min"] = _num(vals.min())
    metrics["max"] = _num(vals.max())
    metrics["mean"] = _num(vals.mean())
    if oob_limits is not None:
        lo, hi = oob_limits
        outside = int(np.count_nonzero((vals < lo) | (vals > hi)))
        metrics["oob_share"] = _num(outside / finite_count)
    return metrics


def _utc_hours(timestamps: Sequence[dt.datetime | None]) -> list[int | None]:
    """UTC hour of day of each timestamp (None for a missing timestamp)."""
    return [None if ts is None else _aware(ts).hour for ts in timestamps]


def _profile_from_hours(
    hours: Sequence[int | None], values: Sequence[Any]
) -> list[float | None]:
    """24 hour-of-day means of the finite values, from precomputed UTC hours."""
    sums = [0.0] * 24
    counts = [0] * 24
    for h, v in zip(hours, values):
        f = _num(v)
        if f is None or h is None:
            continue
        sums[h] += f
        counts[h] += 1
    return [_num(sums[h] / counts[h]) if counts[h] else None for h in range(24)]


def hourly_profile(
    timestamps: Sequence[dt.datetime], values: Sequence[Any]
) -> list[float | None]:
    """24 UTC hour-of-day means of the finite values (None for an empty hour)."""
    return _profile_from_hours(_utc_hours(timestamps), values)


# A profile whose spread is below this fraction of its scale is flat: float
# rounding of per-bin means (uneven counts of a constant such as 21.3) leaves a
# spread of ~1e-15, which must not yield a correlation, amplitude or peak.
_FLAT_REL_TOL = 1e-9


def _is_flat(x: np.ndarray) -> bool:
    """True when the spread of ``x`` is negligible relative to its scale."""
    return float(np.ptp(x)) <= _FLAT_REL_TOL * max(1.0, float(np.max(np.abs(x))))


def _profile_corr(
    profile: Sequence[float | None], reference: Sequence[float | None] | None
) -> float | None:
    """Pearson over hours defined in both profiles (ADR-041 §4), else None."""
    if reference is None:
        return None
    pairs = [
        (a, b) for a, b in zip(profile, reference) if a is not None and b is not None
    ]
    if len(pairs) < DIURNAL_MIN_HOURS:
        return None
    x = np.array([p[0] for p in pairs], dtype=float)
    y = np.array([p[1] for p in pairs], dtype=float)
    if _is_flat(x) or _is_flat(y):
        return None
    dx = x - x.mean()
    dy = y - y.mean()
    sx = float(np.sqrt(np.sum(dx * dx)))
    sy = float(np.sqrt(np.sum(dy * dy)))
    if sx == 0.0 or sy == 0.0:
        return None
    r = float(np.sum(dx * dy)) / (sx * sy)
    if math.isfinite(r):
        r = max(-1.0, min(1.0, r))
    return _num(r)


def compute_diurnal_metrics(
    timestamps: Sequence[dt.datetime],
    values: Sequence[Any],
    *,
    span_hours: float,
    span_end_iso: str | None,
    references: Mapping[str, list[float | None] | None],
    is_reference: Mapping[str, bool],
) -> dict[str, Any]:
    """The six daily-cycle keys of ADR-041 §4 for one channel. Never holds NaN."""
    return _diurnal_from_profile(
        hourly_profile(timestamps, values),
        span_hours=span_hours,
        span_end_iso=span_end_iso,
        references=references,
        is_reference=is_reference,
    )


def _diurnal_from_profile(
    profile: Sequence[float | None],
    *,
    span_hours: float,
    span_end_iso: str | None,
    references: Mapping[str, Sequence[float | None] | None],
    is_reference: Mapping[str, bool],
) -> dict[str, Any]:
    """``compute_diurnal_metrics`` on an already built hourly profile."""
    defined = [v for v in profile if v is not None]
    out: dict[str, Any] = {
        "diurnal_hours_covered": len(defined),
        "diurnal_amplitude": None,
        "diurnal_peak_hour_utc": None,
        "diurnal_corr_light": None,
        "diurnal_corr_outdoor_temp": None,
        "diurnal_computed_to": None,
    }
    if (_num(span_hours) or 0.0) < DIURNAL_MIN_SPAN_HOURS or len(defined) < DIURNAL_MIN_HOURS:
        return out
    if _is_flat(np.array(defined, dtype=float)):
        # no daily cycle: rounding noise must not pick a peak hour
        out["diurnal_amplitude"] = 0.0
        out["diurnal_peak_hour_utc"] = next(h for h, v in enumerate(profile) if v is not None)
    else:
        top = max(defined)
        out["diurnal_amplitude"] = _num(top - min(defined))
        out["diurnal_peak_hour_utc"] = next(h for h, v in enumerate(profile) if v == top)
    for name, key in (("light", "diurnal_corr_light"), ("outdoor_temp", "diurnal_corr_outdoor_temp")):
        if is_reference.get(name):
            continue  # a reference's correlation with itself carries no information
        out[key] = _profile_corr(profile, references.get(name))
    out["diurnal_computed_to"] = span_end_iso
    return out


def resolve_diurnal_references(
    keys: Iterable[str],
    operator_descriptors: Mapping[str, tuple[str, str | None]],
) -> dict[str, str | None]:
    """{'light': key | None, 'outdoor_temp': key | None} (ADR-041 §4).

    The effective (role, quantity) of a key is the operator's when present in
    ``operator_descriptors``, else ``declare_interim``'s; each reference is the
    first sorted key whose effective descriptor matches.
    """
    effective: dict[str, tuple[str, str | None]] = {}
    for d in declare_interim(keys):
        effective[d.channel_key] = operator_descriptors.get(
            d.channel_key, (d.role, d.quantity)
        )
    out: dict[str, str | None] = {name: None for name in _DIURNAL_REFERENCES}
    for key in sorted(effective):
        for name, wanted in _DIURNAL_REFERENCES.items():
            if out[name] is None and effective[key] == wanted:
                out[name] = key
    return out


def classify(
    descriptor: ChannelDescriptor,
    metrics: dict[str, Any],
    *,
    imputed: bool,
    min_span_hours: float,
) -> str:
    """The seven rules of ADR-026 §4.1, first match wins."""
    if descriptor.role == "unclassified":
        return "unclassified"
    if descriptor.role == "derived":
        return "derived"
    if imputed:
        return "imputed"
    if not metrics.get("finite_count"):
        return "sparse"
    if (metrics.get("span_hours") or 0.0) < min_span_hours:
        return "calibrating"
    if metrics.get("distinct_values") == 1:
        return "placeholder"
    return "measured"


def apply_transition(current: str | None, computed: str) -> tuple[str, str | None, bool]:
    """ADR-026 §4.4: (stored status, reason, write event).

    ADR-034 §3: the calibrating hold keeps only a measurement-derived status.
    ``unclassified`` and ``derived`` come from the role (classifier rules 1-2),
    so a re-declared channel leaves them for the computed status.
    """
    if current is None:
        return computed, None, True
    if current == "absent":
        if computed == "measured":
            return "measured", None, True
        return "absent", None, False
    if (
        computed == "calibrating"
        and current != "calibrating"
        and current not in ("unclassified", "derived")
    ):
        return current, None, False
    if current in ("measured", "suspect"):
        if computed == "imputed":
            return current, None, False
        if computed in _CHECK_TRIGGERS:
            return "suspect", f"check:{computed}", current != "suspect"
    if current == "suspect" and computed == "measured":
        return "measured", "recovered", True
    return computed, None, computed != current


# --------------------------------------------------------------------------- #
# refresh
# --------------------------------------------------------------------------- #


def _compute_all(
    query_rows: Sequence[Any],
    extra_keys: Iterable[str],
    *,
    require_rows: bool,
    operator_descriptors: Mapping[str, tuple[str, str | None]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Metrics for every key found in the rows plus every key in ``extra_keys``.

    Runs in a worker thread (ADR-028 §4, review N3): all work that grows with
    rows x keys happens here, off the event loop. ``query_rows`` are the
    (timestamp, data) rows of the query; a row whose data is None is skipped.
    With ``require_rows``, no row with data left means no metrics ({}).

    ADR-041 §4: after the per-key metrics, the daily-cycle keys are merged into
    each key's metrics here, in the same thread, against the light and
    outdoor-temperature references resolved over every key of the span.
    """
    rows = [(ts, data) for ts, data in query_rows if data is not None]
    if require_rows and not rows:
        return {}
    keys: set[str] = set(extra_keys)
    for _, data in rows:
        keys.update(k for k in data if isinstance(k, str))
    # The per-row anomaly annotation (csv_persist.py) is not a channel.
    keys -= ANNOTATION_KEYS
    timestamps = [_aware(ts) for ts, _ in rows]
    row_count = len(rows)
    # timestamps are already UTC-aware: one hour per row, not one per row x key
    hours: list[int | None] = [ts.hour for ts in timestamps]
    all_metrics: dict[str, dict[str, Any]] = {}
    profiles: dict[str, list[float | None]] = {}
    for key in keys:
        values = [data.get(key) for _, data in rows]
        all_metrics[key] = compute_channel_metrics(
            timestamps,
            values,
            row_count=row_count,
            oob_limits=OOB_LIMITS.get(key),
        )
        profiles[key] = _profile_from_hours(hours, values)
    ref_keys = resolve_diurnal_references(keys, operator_descriptors or {})
    ref_profiles = {
        name: profiles[key] if key is not None else None
        for name, key in ref_keys.items()
    }
    for key, metrics in all_metrics.items():
        metrics.update(
            _diurnal_from_profile(
                profiles[key],
                span_hours=metrics["span_hours"],
                span_end_iso=metrics["span_end"],
                references=ref_profiles,
                is_reference={name: ref == key for name, ref in ref_keys.items()},
            )
        )
    return all_metrics


def _parse_iso(s: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(s) if s else None


def _apply_descriptor(row: SiteChannel, d: ChannelDescriptor) -> None:
    if row.declared_by == "operator":
        return
    row.role = d.role
    row.quantity = d.quantity
    row.unit = d.unit
    row.location = d.location
    row.vendor_field = d.vendor_field


async def refresh_site_inventory(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
    trigger: str,
    imputed_channels: Iterable[str] = (),
    header_columns: Iterable[str] = (),
    raise_on_error: bool = False,
) -> list[tuple[str, str | None, str]]:
    """Declare, measure and classify the channels of a greenhouse over a span.

    Returns (channel_key, old_status, new_status) per written event. Never
    commits: the caller owns the transaction. With the default
    ``raise_on_error=False`` it never raises: a failure is logged at WARNING,
    the SAVEPOINT rolls back and ``[]`` is returned (the upload call sites rely
    on this). With ``raise_on_error=True`` the exception is re-raised after the
    WARNING and the rollback, so the caller can count the failure; the daily
    run sets the flag (ADR-028 §3, review N5).

    ``header_columns`` (ADR-062 §4) are the upload's original column names; it
    is read only when ``trigger`` is 'upload'. A Connext header is kept as the
    ``vendor_field`` of its channel; a refresh without one keeps the stored
    ``vendor_field``.
    """
    try:
        if not SiteInventorySettings.from_env().enabled:
            return []
        # ADR-028 §4 (review N7): read the iterable once, so a generator is not
        # used up before the second use.
        imputed_touch = tuple(imputed_channels) if trigger == "upload" else ()
        vendor_fields = (
            connext_vendor_fields(tuple(header_columns)) if trigger == "upload" else {}
        )
        async with db.begin_nested():
            return await _refresh(
                db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                span_start=span_start,
                span_end=span_end,
                trigger=trigger,
                imputed=frozenset(imputed_touch),
                imputed_touch=imputed_touch,
                vendor_fields=vendor_fields,
            )
    except Exception:
        logger.warning(
            "site inventory refresh failed for tenant=%s greenhouse=%s trigger=%s",
            tenant_id,
            greenhouse_id,
            trigger,
            exc_info=True,
        )
        if raise_on_error:
            raise
        return []


async def _refresh(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    span_start: dt.datetime,
    span_end: dt.datetime,
    trigger: str,
    imputed: frozenset[str],
    imputed_touch: tuple[str, ...],
    vendor_fields: Mapping[str, str] | None = None,
) -> list[tuple[str, str | None, str]]:
    vendor_fields = vendor_fields or {}
    stmt = (
        select(RawReading.timestamp, RawReading.data)
        .where(
            RawReading.tenant_id == tenant_id,
            RawReading.greenhouse_id == greenhouse_id,
            RawReading.timestamp >= span_start,
            RawReading.timestamp <= span_end,
            non_synthetic_source(RawReading.source),
        )
        .order_by(RawReading.timestamp)
    )
    query_rows = (await db.execute(stmt)).all()
    if trigger == "daily" and not query_rows:
        return []

    existing_rows = (
        await db.execute(
            select(SiteChannel).where(
                SiteChannel.tenant_id == tenant_id,
                SiteChannel.greenhouse_id == greenhouse_id,
            )
        )
    ).scalars().all()
    existing = {r.channel_key: r for r in existing_rows}

    extra_keys: list[str] = list(imputed_touch)
    if trigger == "daily":
        # Keys in the rows are always visited. An existing channel absent from
        # the window is visited only when its stored status is measured,
        # suspect or calibrating (ADR-028 §2); any other existing
        # channel is left unchanged in every column and gets no event.
        extra_keys.extend(
            k for k, r in existing.items() if r.status in _DAILY_ABSENT_TOUCH_STATUSES
        )
    # A daily run whose rows all lack data returns nothing, as with no rows.
    operator_descriptors = {
        k: (r.role, r.quantity)
        for k, r in existing.items()
        if r.declared_by == "operator"
    }
    all_metrics = await asyncio.to_thread(
        _compute_all,
        query_rows,
        extra_keys,
        require_rows=trigger == "daily",
        operator_descriptors=operator_descriptors,
    )
    if not all_metrics:
        return []

    now = dt.datetime.now(dt.timezone.utc)
    events: list[tuple[str, str | None, str]] = []
    new_events: list[SiteChannelEvent] = []
    for d in declare_interim(all_metrics):
        key = d.channel_key
        metrics = all_metrics[key]
        row = existing.get(key)
        if row is not None and row.declared_by == "operator":
            d = ChannelDescriptor(
                key, row.role, row.quantity, row.unit, row.location,
                row.vendor_field, "operator",
            )  # an operator's role decides the status too
        else:
            # ADR-062 §4: the interim descriptor keeps its role, quantity, unit
            # and location; vendor_field is this upload's Connext header, else
            # the stored one, so a refresh without headers never clears it.
            d = dataclasses.replace(
                d,
                vendor_field=vendor_fields.get(key)
                or (row.vendor_field if row is not None else None),
            )
        computed = classify(
            d,
            metrics,
            imputed=key in imputed,
            min_span_hours=SITE_INVENTORY_MIN_DECISION_SPAN_HOURS,
        )
        old_status = row.status if row is not None else None
        stored, reason, write_event = apply_transition(old_status, computed)
        if reason is None and row is not None and stored == old_status and computed != stored:
            reason = row.status_reason  # a held status keeps its reason

        first = _parse_iso(metrics["span_start"])
        last = _parse_iso(metrics["span_end"])
        if row is None:
            row = SiteChannel(
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                channel_key=key,
                declared_by="adapter",
                status=stored,
                created_at=now,
            )
            db.add(row)
            existing[key] = row
        _apply_descriptor(row, d)
        if first is not None:
            prev = _aware(row.first_seen) if row.first_seen else None
            row.first_seen = first if prev is None else min(prev, first)
        if last is not None:
            prev = _aware(row.last_seen) if row.last_seen else None
            row.last_seen = last if prev is None else max(prev, last)
        stored_metrics = row.metrics if isinstance(row.metrics, dict) else {}
        if (
            metrics.get("diurnal_computed_to") is None
            and stored_metrics.get("diurnal_computed_to") is not None
        ):
            # ADR-041 §4: a span too short for the daily cycle (the 26 h daily
            # run) keeps the profile of the longer span it came from.
            for k in DIURNAL_KEYS:
                metrics[k] = stored_metrics.get(k)
        row.metrics = metrics
        row.calibrated_from = span_start
        row.calibrated_to = span_end
        row.status = stored
        row.status_reason = reason
        row.updated_at = now
        if write_event:
            new_events.append(
                SiteChannelEvent(
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    channel_key=key,
                    old_status=old_status,
                    new_status=stored,
                    reason=reason,
                    trigger=trigger,
                )
            )
            events.append((key, old_status, stored))
    await db.flush()
    db.add_all(new_events)
    await db.flush()
    return events


# --------------------------------------------------------------------------- #
# live connect
# --------------------------------------------------------------------------- #


async def declare_live_channels(
    tenant_id: str, greenhouse_id: str, channel_keys: Iterable[str]
) -> None:
    """Insert the missing channels of a live scope (own session, own commit)."""
    try:
        if not SiteInventorySettings.from_env().enabled:
            return
        keys = [
            k
            for k in set(channel_keys)
            if isinstance(k, str) and k and k not in ANNOTATION_KEYS
        ]
        if not keys:
            return
        from src.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            found = (
                await session.execute(
                    select(SiteChannel.channel_key).where(
                        SiteChannel.tenant_id == tenant_id,
                        SiteChannel.greenhouse_id == greenhouse_id,
                        SiteChannel.channel_key.in_(keys),
                    )
                )
            ).scalars().all()
            present = set(found)
            new_rows: list[SiteChannel] = []
            for d in declare_interim(k for k in keys if k not in present):
                status = (
                    d.role if d.role in ("unclassified", "derived") else "calibrating"
                )
                new_rows.append(
                    SiteChannel(
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        channel_key=d.channel_key,
                        role=d.role,
                        quantity=d.quantity,
                        unit=d.unit,
                        location=d.location,
                        vendor_field=d.vendor_field,
                        declared_by="adapter",
                        status=status,
                    )
                )
            if not new_rows:
                return
            session.add_all(new_rows)
            await session.flush()
            session.add_all(
                SiteChannelEvent(
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    channel_key=r.channel_key,
                    old_status=None,
                    new_status=r.status,
                    reason=None,
                    trigger="live_connect",
                )
                for r in new_rows
            )
            await session.commit()
    except Exception:
        logger.warning(
            "declare_live_channels failed for tenant=%s greenhouse=%s",
            tenant_id,
            greenhouse_id,
            exc_info=True,
        )


# --------------------------------------------------------------------------- #
# readers
# --------------------------------------------------------------------------- #


async def list_site_channels(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> list[SiteChannel]:
    """The channels of one greenhouse, ordered by key.

    Rows stored under an annotation key (``ANNOTATION_KEYS``) by an earlier
    refresh are hidden: they are not sensors. They stay in the table (no
    destructive migration); every reader of this function skips them.
    """
    result = await db.execute(
        select(SiteChannel)
        .where(
            SiteChannel.tenant_id == tenant_id,
            SiteChannel.greenhouse_id == greenhouse_id,
            SiteChannel.channel_key.notin_(sorted(ANNOTATION_KEYS)),
        )
        .order_by(SiteChannel.channel_key)
    )
    return list(result.scalars().all())


async def list_site_channel_events(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channel_key: str | None = None,
    limit: int = 100,
) -> list[SiteChannelEvent]:
    """Status changes of a greenhouse's channels, newest first.

    Events of annotation keys (``ANNOTATION_KEYS``) are hidden, like their
    channel rows in ``list_site_channels``.
    """
    stmt = select(SiteChannelEvent).where(
        SiteChannelEvent.tenant_id == tenant_id,
        SiteChannelEvent.greenhouse_id == greenhouse_id,
        SiteChannelEvent.channel_key.notin_(sorted(ANNOTATION_KEYS)),
    )
    if channel_key is not None:
        stmt = stmt.where(SiteChannelEvent.channel_key == channel_key)
    stmt = stmt.order_by(
        SiteChannelEvent.occurred_at.desc(), SiteChannelEvent.id.desc()
    ).limit(limit)
    return list((await db.execute(stmt)).scalars().all())
