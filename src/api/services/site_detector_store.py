"""Storage of site detector state, state changes and episodes (ADR-030 section 5).

Tables ``site_detectors``, ``site_detector_events`` and
``site_detector_episodes`` (migration 038). Every statement filters
``tenant_id`` and ``greenhouse_id``. Nothing here ends the transaction: the
caller owns it.

Every stored value is a plain column or a JSON value; nothing is pickled or
binary (ADR-030 section 5). ``channels``, ``params`` and ``budget`` must be
JSON-serialisable without NaN; ``evidence`` must pass
``src.models.site_detection.contracts.assert_json_value``.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any, Iterable, Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import (
    SITE_DETECTOR_EPISODE_MODES,
    SITE_DETECTOR_EPISODE_TRIGGERS,
    SITE_DETECTOR_STATES,
    SiteDetector,
    SiteDetectorEpisode,
    SiteDetectorEvent,
)
from src.db.upsert import dialect_insert
from src.models.site_detection.contracts import Episode, assert_json_value

_EPISODE_KEY = ["tenant_id", "greenhouse_id", "detector_id", "binding_key", "onset_ts"]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _utc(ts: Any) -> dt.datetime | None:
    """Aware UTC ``datetime`` for a datetime / pandas Timestamp; None for None or NaT.

    A naive value counts as UTC.
    """
    if ts is None:
        return None
    to_py = getattr(ts, "to_pydatetime", None)
    if to_py is not None:
        # pandas NaT has to_pydatetime but is not a datetime value.
        if ts != ts:  # noqa: PLR0124 — NaT is the only value unequal to itself here
            return None
        ts = to_py()
    if not isinstance(ts, dt.datetime):
        raise TypeError(f"expected a datetime, got {type(ts).__name__}")
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def _json(value: Any, name: str) -> Any:
    """Return ``value`` unchanged when it is a JSON value without NaN/inf, else raise."""
    if value is None:
        return None
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a JSON value: {exc}") from exc
    return value


def _check_state(state: str) -> None:
    if state not in SITE_DETECTOR_STATES:
        raise ValueError(f"unknown detector state {state!r}; expected one of {SITE_DETECTOR_STATES}")


# --------------------------------------------------------------------------- #
# Detector state
# --------------------------------------------------------------------------- #


async def get_detector_states(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
) -> list[SiteDetector]:
    """Every detector row of one greenhouse, ordered by detector and binding."""
    result = await db.execute(
        select(SiteDetector)
        .where(
            SiteDetector.tenant_id == tenant_id,
            SiteDetector.greenhouse_id == greenhouse_id,
        )
        .order_by(SiteDetector.detector_id, SiteDetector.binding_key)
    )
    return list(result.scalars().all())


async def upsert_detector_state(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str,
    binding_key: str,
    state: str,
    reason: str | None,
    channels: Sequence[str] | None,
    params: Any = None,
    budget: Any = None,
    calibrated_from: Any = None,
    calibrated_to: Any = None,
    clean_weeks_used: int | None = None,
) -> bool:
    """Write the state of one detector binding; return True when the state changed.

    Inserts the row on first sight. A ``site_detector_events`` row is written
    only when the state changes; the first row of a detector has
    ``old_state`` NULL. ``state``, ``state_reason`` and ``channels`` are always
    written. ``params``, ``budget``, ``calibrated_from``, ``calibrated_to`` and
    ``clean_weeks_used`` left at None keep the stored value (a state change
    does not erase calibration results).
    """
    _check_state(state)
    channels_value = _json(list(channels) if channels is not None else None, "channels")
    optional: dict[str, Any] = {
        "params": _json(params, "params"),
        "budget": _json(budget, "budget"),
        "calibrated_from": _utc(calibrated_from),
        "calibrated_to": _utc(calibrated_to),
        "clean_weeks_used": clean_weeks_used,
    }
    optional = {k: v for k, v in optional.items() if v is not None}

    old_state = (
        await db.execute(
            select(SiteDetector.state).where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id == detector_id,
                SiteDetector.binding_key == binding_key,
            )
        )
    ).scalar_one_or_none()

    now = _now()
    changing = {
        "state": state,
        "state_reason": reason,
        "channels": channels_value,
        "updated_at": now,
        **optional,
    }
    stmt = (
        dialect_insert(db)(SiteDetector)
        .values(
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=binding_key,
            created_at=now,
            **changing,
        )
        .on_conflict_do_update(
            index_elements=["tenant_id", "greenhouse_id", "detector_id", "binding_key"],
            set_=changing,
        )
    )
    await db.execute(stmt)

    if old_state == state:
        return False
    db.add(
        SiteDetectorEvent(
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            detector_id=detector_id,
            binding_key=binding_key,
            old_state=old_state,
            new_state=state,
            reason=reason,
            occurred_at=now,
        )
    )
    await db.flush()
    return True


async def set_evaluated_to(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str,
    binding_key: str,
    evaluated_to: Any,
) -> bool:
    """Set ``evaluated_to`` of one detector binding; False when the row does not exist."""
    result = await db.execute(
        update(SiteDetector)
        .where(
            SiteDetector.tenant_id == tenant_id,
            SiteDetector.greenhouse_id == greenhouse_id,
            SiteDetector.detector_id == detector_id,
            SiteDetector.binding_key == binding_key,
        )
        .values(evaluated_to=_utc(evaluated_to), updated_at=_now())
        .execution_options(synchronize_session=False)
    )
    return (result.rowcount or 0) > 0


# --------------------------------------------------------------------------- #
# Episodes
# --------------------------------------------------------------------------- #


async def upsert_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str,
    binding_key: str,
    episodes: Iterable[Episode],
    mode: str,
    trigger: str,
) -> int:
    """Insert or update episodes of one detector binding; return how many were written.

    Keyed by (tenant_id, greenhouse_id, detector_id, binding_key, onset_ts).
    On conflict only ``end_ts``, ``is_ongoing``, ``evidence``, ``detected_ts``
    and ``updated_at`` change: ``mode``, ``id``, ``trigger``,
    ``anomaly_episode_id`` and ``created_at`` of an existing row are kept.
    """
    if mode not in SITE_DETECTOR_EPISODE_MODES:
        raise ValueError(f"unknown episode mode {mode!r}")
    if trigger not in SITE_DETECTOR_EPISODE_TRIGGERS:
        raise ValueError(f"unknown episode trigger {trigger!r}")

    insert_fn = dialect_insert(db)
    table = SiteDetectorEpisode.__table__
    written = 0
    for ep in episodes:
        onset = _utc(ep.onset)
        if onset is None:
            raise ValueError("episode onset must be a timestamp")
        evidence = dict(ep.evidence or {})
        assert_json_value(evidence)
        channels = _json(list(ep.channels), "channels")
        now = _now()
        values = {
            "id": str(uuid.uuid4()),
            "tenant_id": tenant_id,
            "greenhouse_id": greenhouse_id,
            "detector_id": detector_id,
            "binding_key": binding_key,
            "channel": ep.channel,
            "channels": channels,
            "mode": mode,
            "onset_ts": onset,
            "detected_ts": _utc(ep.detected),
            "end_ts": _utc(ep.end),
            "is_ongoing": bool(ep.ongoing),
            "evidence": evidence,
            "trigger": trigger,
            "anomaly_episode_id": None,
            "created_at": now,
            "updated_at": now,
        }
        stmt = insert_fn(table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=_EPISODE_KEY,
            set_={
                "end_ts": stmt.excluded.end_ts,
                "is_ongoing": stmt.excluded.is_ongoing,
                "evidence": stmt.excluded.evidence,
                "detected_ts": stmt.excluded.detected_ts,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await db.execute(stmt)
        written += 1
    return written


async def list_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    detector_id: str | None = None,
    mode: str | None = None,
    since: Any = None,
    limit: int = 100,
) -> list[SiteDetectorEpisode]:
    """Episodes of one greenhouse, newest onset first.

    ``since`` keeps episodes whose onset is at or after it.
    """
    stmt = select(SiteDetectorEpisode).where(
        SiteDetectorEpisode.tenant_id == tenant_id,
        SiteDetectorEpisode.greenhouse_id == greenhouse_id,
    )
    if detector_id is not None:
        stmt = stmt.where(SiteDetectorEpisode.detector_id == detector_id)
    if mode is not None:
        stmt = stmt.where(SiteDetectorEpisode.mode == mode)
    since_ts = _utc(since)
    if since_ts is not None:
        stmt = stmt.where(SiteDetectorEpisode.onset_ts >= since_ts)
    stmt = stmt.order_by(SiteDetectorEpisode.onset_ts.desc(), SiteDetectorEpisode.id).limit(limit)
    return list((await db.execute(stmt)).scalars().all())
