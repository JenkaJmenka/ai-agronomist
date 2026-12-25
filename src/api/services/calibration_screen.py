"""The rolling-z calibration screen (ADR-101 section 11.7.9).

The upload's rolling-z rule has two jobs. It alerts, and every week it flags
is kept out of the clean weeks the site detectors calibrate on (condition (b)
of ``site_detection_data.select_clean_weeks``, through the ``statistical``
rows of ``anomaly_episodes``). The alerts can be narrowed with
``src.config.ROLLING_Z_ALERT_COLUMNS``; the weeks must stay, or other weeks
teach ``stuck_tolerant`` its rest levels (Mac runs M1 to M3).

This module keeps the second job on its own: the spans of ALL the upload's
statistical high rows (every column, after the fault-window and pair
suppressions, before the allow-list) are stored in ``calibration_screen_spans``
and read by condition (e) of ``site_detection_data._blocked_weeks``.

The spans are built exactly as ``persist_upload_episodes`` builds the
``statistical`` rows: grouped with ``group_alerts_into_episodes`` (default gap)
and merged per channel where they overlap or touch. With every column allowed
the screen rows repeat the stored ``statistical`` rows (no LSTM alerts, B9).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.sensor_data import UploadHighAnomalyDetail
from src.db.models import CalibrationScreenSpan
from src.db.upsert import bulk_upsert_rows
from src.models.episode_grouper import group_alerts_into_episodes

# The ``source`` the upload writer stores (one writer today).
ROLLING_Z_SCREEN_SOURCE: str = "rolling_z"

# Unique key of calibration_screen_spans: the upsert's conflict target.
_SCREEN_CONFLICT_COLS: tuple[str, ...] = (
    "tenant_id", "greenhouse_id", "source", "channel", "onset_ts",
)


@dataclass(frozen=True)
class ScreenSpan:
    """One merged span of statistical high rows on one channel (UTC-aware)."""

    channel: str
    onset: datetime
    end: datetime


def _parse_iso_utc(ts: str) -> datetime:
    """Parse an ISO timestamp (possibly ``Z``-suffixed) to an aware UTC datetime."""
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def rolling_z_screen_spans(
    stat_high: Iterable[UploadHighAnomalyDetail],
) -> list[ScreenSpan]:
    """The screen spans of the upload's statistical high rows.

    Pure. Groups the rows with ``group_alerts_into_episodes`` (default gap, no
    stuck sources), then per channel merges the episodes whose spans overlap
    or touch, as ``persist_upload_episodes`` merges the rows it stores
    (``anomaly_episode_writer.py``). One span per merged span, sorted by
    (channel, onset).
    """
    episodes = group_alerts_into_episodes(list(stat_high))
    parsed = sorted(
        (ep.channel, _parse_iso_utc(ep.start_ts), _parse_iso_utc(ep.end_ts))
        for ep in episodes
    )
    merged: dict[str, list[list[datetime]]] = {}
    for channel, onset, end in parsed:
        spans = merged.setdefault(channel, [])
        if spans and onset <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([onset, end])
    return sorted(
        (
            ScreenSpan(channel=channel, onset=onset, end=end)
            for channel, spans in merged.items()
            for onset, end in spans
        ),
        key=lambda s: (s.channel, s.onset),
    )


async def persist_calibration_screen(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    spans: list[ScreenSpan],
) -> int:
    """Upsert one ``calibration_screen_spans`` row per span; returns rows written.

    One upsert on the unique key (scope, source, channel, onset_ts); the
    incoming ``end_ts`` replaces the stored one, as a re-upload rewrites the
    ``end_ts`` of an upload episode row. No commit: the caller owns the
    transaction. An empty list writes nothing.
    """
    if not spans:
        return 0
    rows = [
        {
            "id": str(uuid.uuid4()),
            "tenant_id": tenant_id,
            "greenhouse_id": greenhouse_id,
            "source": ROLLING_Z_SCREEN_SOURCE,
            "channel": span.channel,
            "onset_ts": span.onset,
            "end_ts": span.end,
        }
        for span in spans
    ]
    return await bulk_upsert_rows(
        db,
        CalibrationScreenSpan,
        rows,
        update_cols=("end_ts",),
        conflict_cols=_SCREEN_CONFLICT_COLS,
    )
