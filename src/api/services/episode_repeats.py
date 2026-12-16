"""Repeat facts of one persisted episode (ADR-085 §3.1-§3.4).

For one ``anomaly_episodes`` row ``E`` (detector ``d``, channel ``c``, onset
``t0``): how many other episodes of ``d`` on ``c`` have an onset within
``REPEAT_WINDOW_DAYS`` either side of ``t0``, how many of them before ``t0``,
the first and last of their onsets, and, for ``stuck_tolerant`` only, how many
of them rest at ``E``'s level.

Source (ADR-085 §3.2): ``site_detector_episodes`` (shadow and alert) when a
row there links to ``E``; ``anomaly_episodes`` otherwise. "Other" excludes
``E`` and every row with ``E``'s onset; counts are of distinct onset times.

Every query filters ``tenant_id`` and ``greenhouse_id``. The number of SQL
statements is fixed per case and never depends on how many other episodes
exist: counts are SQL aggregates, and the level scan is one bounded read of
one JSON column. No DB writes.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import AnomalyEpisodeRecord, SiteDetector, SiteDetectorEpisode
from src.db.provenance import non_synthetic_source

# ADR-085 §3.3: one year centred on the onset. Typed, not tuned: nothing was
# measured with it. A module constant (not src/config.py) so the API and the
# worker build the same pack.
REPEAT_WINDOW_DAYS = 180
# ADR-085 §3.4: above this many other rows in the window the level scan is not
# done (no_level_reason 'too_many_episodes'); the count is still given. Typed,
# not tuned.
REPEAT_LEVEL_SCAN_MAX = 2000

SOURCE_SITE = "site_detector_episodes"
SOURCE_ALERT = "anomaly_episodes"
LEVEL_DETECTOR = "stuck_tolerant"
LevelRule = Literal["frozen_level_within_dwell_width"]
LEVEL_RULE: LevelRule = "frozen_level_within_dwell_width"

RepeatSource = Literal["site_detector_episodes", "anomaly_episodes"]
NoLevelReason = Literal["detector_gives_no_level", "level_missing", "width_missing", "too_many_episodes"]


@dataclass(frozen=True)
class RepeatCountFacts:
    count: int
    earlier_count: int
    first_onset: dt.datetime | None
    last_onset: dt.datetime | None


@dataclass(frozen=True)
class RepeatFacts:
    detector_id: str
    channel: str
    window_start: dt.datetime
    window_end: dt.datetime
    source: RepeatSource
    includes_shadow: bool
    same_detector: RepeatCountFacts
    same_level: RepeatCountFacts | None
    level_rule: LevelRule | None
    no_level_reason: NoLevelReason | None
    others_without_level: int | None


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def _finite(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _level_of(evidence: Any) -> float | None:
    return _finite(evidence.get("frozen_level")) if isinstance(evidence, dict) else None


def _width_of(params: Any) -> float | None:
    if not isinstance(params, dict):
        return None
    w = params.get("dwell_width")
    if w is None:
        w = params.get("tolerance")
    w = _finite(w)
    return w if w is not None and w >= 0 else None


def _counts(onsets: set[dt.datetime], t0: dt.datetime) -> RepeatCountFacts:
    return RepeatCountFacts(
        count=len(onsets),
        earlier_count=sum(1 for o in onsets if o < t0),
        first_onset=min(onsets) if onsets else None,
        last_onset=max(onsets) if onsets else None,
    )


async def compute_repeat_facts(
    db: AsyncSession, *, record: AnomalyEpisodeRecord, tenant_id: str, greenhouse_id: str
) -> RepeatFacts:
    """The repeat facts of ``record`` (already loaded and tenant-checked by the caller)."""
    t0 = _utc(record.onset_ts)
    span = dt.timedelta(days=REPEAT_WINDOW_DAYS)
    lo, hi = t0 - span, t0 + span

    linked = (
        await db.execute(
            select(SiteDetectorEpisode.detector_id, SiteDetectorEpisode.binding_key, SiteDetectorEpisode.evidence)
            .where(
                SiteDetectorEpisode.tenant_id == tenant_id,
                SiteDetectorEpisode.greenhouse_id == greenhouse_id,
                SiteDetectorEpisode.anomaly_episode_id == record.id,
            )
            .order_by(SiteDetectorEpisode.id)
            .limit(1)
        )
    ).first()

    if linked is not None:
        model: type[SiteDetectorEpisode] | type[AnomalyEpisodeRecord] = SiteDetectorEpisode
        source: RepeatSource = SOURCE_SITE
        conds = [
            SiteDetectorEpisode.tenant_id == tenant_id,
            SiteDetectorEpisode.greenhouse_id == greenhouse_id,
            SiteDetectorEpisode.detector_id == record.detector,
            SiteDetectorEpisode.channel == record.channel,
        ]
    else:
        model = AnomalyEpisodeRecord
        source = SOURCE_ALERT
        conds = [
            AnomalyEpisodeRecord.tenant_id == tenant_id,
            AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            AnomalyEpisodeRecord.detector == record.detector,
            AnomalyEpisodeRecord.channel == record.channel,
            AnomalyEpisodeRecord.id != record.id,
        ]
        if record.source is None:
            conds.append(non_synthetic_source(AnomalyEpisodeRecord.source))
    onset_col = model.onset_ts
    conds += [onset_col >= lo, onset_col <= hi, onset_col != t0]

    agg = (
        await db.execute(
            select(
                func.count(distinct(onset_col)),
                func.count(distinct(case((onset_col < t0, onset_col)))),
                func.min(onset_col),
                func.max(onset_col),
                func.count(),
            ).where(*conds)
        )
    ).one()
    n_onsets, n_earlier, first, last, n_rows = agg
    same_detector = RepeatCountFacts(
        count=int(n_onsets or 0),
        earlier_count=int(n_earlier or 0),
        first_onset=_utc(first) if first is not None and n_onsets else None,
        last_onset=_utc(last) if last is not None and n_onsets else None,
    )

    def facts(
        reason: NoLevelReason | None,
        same_level: RepeatCountFacts | None = None,
        without: int | None = None,
    ) -> RepeatFacts:
        return RepeatFacts(
            detector_id=record.detector, channel=record.channel, window_start=lo, window_end=hi,
            source=source, includes_shadow=source == SOURCE_SITE, same_detector=same_detector,
            same_level=same_level, level_rule=LEVEL_RULE if reason is None else None,
            no_level_reason=reason, others_without_level=without,
        )

    if record.detector != LEVEL_DETECTOR or linked is None:
        return facts("detector_gives_no_level")
    level = _level_of(linked.evidence)
    if level is None:
        return facts("level_missing")
    params = (
        await db.execute(
            select(SiteDetector.params).where(
                SiteDetector.tenant_id == tenant_id,
                SiteDetector.greenhouse_id == greenhouse_id,
                SiteDetector.detector_id == linked.detector_id,
                SiteDetector.binding_key == linked.binding_key,
            )
        )
    ).scalar_one_or_none()
    width = _width_of(params)
    if width is None:
        return facts("width_missing")
    if int(n_rows or 0) > REPEAT_LEVEL_SCAN_MAX:
        return facts("too_many_episodes")

    rows = (
        await db.execute(
            select(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.evidence)
            .where(*conds)
            .limit(REPEAT_LEVEL_SCAN_MAX + 1)
        )
    ).all()
    at_level: set[dt.datetime] = set()
    without_level: set[dt.datetime] = set()
    for onset, evidence in rows:
        other = _level_of(evidence)
        if other is None:
            without_level.add(_utc(onset))
        elif abs(other - level) <= width:
            at_level.add(_utc(onset))
    # ADR-085 §3.1 'Shared onsets': an onset with any row at the level counts only at the level.
    without_level -= at_level
    return facts(None, _counts(at_level, t0), len(without_level))
