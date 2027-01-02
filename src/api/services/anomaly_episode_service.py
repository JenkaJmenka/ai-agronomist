"""Query-time anomaly episode merging — DB-facing entry point.

The upload path already merges contiguous alerts into episodes at detection
time (``src/models/episode_grouper.py``, inside ``finalize_scores``), but
that result is returned once in the upload response and never persisted or
queried again.  This module adds the same episode concept for historical
data, queried on demand by ``GET /api/anomalies/episodes``.

Grouping key: ``(channel, detector, direction)`` — mirrors the upload path's
``(channel, detector)`` key (a ``stuck_fault`` must never merge into a
``statistical`` episode on the same channel, see
``docs/architecture/episode_grouping.md``) plus a ``direction`` split (a
humidity drop and a humidity spike 20 minutes apart are different events).
``direction`` is query-side-only and is meaningless for a stuck fault (a
freeze has no direction, see ``_RowInfo.direction`` derivation) — this is
documented, not reconciled with the upload path, which has no direction
concept at all.
Contiguity uses the same gap rule as the upload path
(``ANOMALY_EPISODE_GAP_SECONDS``, defaulting to ``EPISODE_GAP_SECONDS``).

THE ONE CONSTRAINT THAT MUST NOT BE VIOLATED: episodes are built from EVERY
row with ``anomaly_score >= threshold`` in the window
(``_fetch_minimal_flagged_rows``), never from a top-N-by-score subset.
Grouping a top-N list manufactures gaps that do not exist in the data —
ranking and capping happen only *after* grouping.

The pure grouping core (no I/O, no pandas) lives in
``anomaly_episode_grouping.py`` and is re-exported here.

Not to be confused with the ``anomaly_episodes`` DB table (migration 026,
``src/db/models.py``'s ``AnomalyEpisodeRecord``): that table holds rows a
detector writes *at detection time*, one per fault window, and persists
them. This module computes its episodes fresh on every request from
already-flagged ``sensor_readings`` and persists nothing — same name on the
table, deliberately kept, opposite mechanism.

Stuck-fault exception: a freeze emits exactly ONE flagged ``sensor_readings``
row (the alert at ``onset_ts`` — see ``WallclockStuckDetector._check_gate``),
so the row-derived span for a stuck-fault episode is always a single-row
group: ``duration_seconds`` would always read 0.0 and the frozen/raw counts
would always be unknown. ``_augment_stuck_fault_episodes`` below replaces
those fields, for stuck-fault episodes only, by looking up the matching
``anomaly_episodes`` row and sourcing the real span from it. Every other
detector keeps the pure row-derived behaviour in
``anomaly_episode_grouping.py``.

Cross-channel recovery tagging (Task 5): ``is_recovery`` marks a
non-stuck-fault episode whose start falls no earlier than
``EPISODE_GAP_SECONDS`` before, and within ``RECOVERY_KNOCKON_WINDOW_HOURS``
after, a RELEASE of a stuck fault on a DIFFERENT channel -- a controller
response to the fault clearing (e.g. a heating setpoint excursion after a
humidity freeze releases), not an independent event. ``EPISODE_GAP_SECONDS``
rather than a dedicated grace constant: ``release_ts`` lags the true change
by up to one sample/gap, so an episode starting fractionally before the
release is within this pipeline's own measurement resolution, not a
separately-tuned fudge factor -- see ``docs/handoff/task5_spec.md`` for the
rejected overlap-based alternative and why. Tagging is informational only:
it never suppresses the hit or changes its score or rank. This lives here,
not in ``src/models/episode_grouper.py``, because the tagging needs
cross-upload reach -- ``stuck_carry`` (including its now-removed
``recovery_channels`` field, BACKLOG-5) is in-memory per upload and
cannot see a fault released by an earlier one, while this module already
reads the persisted ``anomaly_episodes`` table for the
stuck-fault-augmentation purpose above. See
``_apply_cross_channel_recovery_tags`` and
``docs/handoff/task5_spec.md``. A hit on the SAME channel as its own fault,
within the post-release suppression window, is handled independently and
earlier -- at upload time, by never persisting/flagging that row at all
(``COLD_RUN_STAT_POST_RELEASE_SUPPRESS_HOURS`` in
``src/api/services/upload_portions.py``) -- so it never reaches this module
to be tagged either way.

Limit-stay grouping (ADR-101 §11.23): when a page holds a ``pinned_at_limit``
alert row on one channel, the ``stuck_fault``, ``stuck_tolerant`` and ``noise``
rows of that channel inside the stay, or ending at most one day before its
start, are not listed as rows of their own. The rule lives in
``limit_stay_grouping.py`` and is applied once, in ``_collect_episodes``, so
the list and the spans agree. Stored rows, alert rows, explanations and
verdicts are untouched: the grouping happens at the read only.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.anomaly_episode_grouping import (  # noqa: F401
    build_episodes as build_episodes,
)
from src.api.services.anomaly_episode_writer import _PERSISTED_DETECTOR
from src.api.services.anomaly_group_queries import _fetch_minimal_flagged_rows
from src.api.services.limit_stay_grouping import (
    GroupRow,
    lead_window,
    members_of_limit_stays,
)
from src.api.services.sample_enrichment import (
    _build_sample,
    _build_sorted_incidents,
    _enrich_samples_fast,
    _row_dict_from_minimal,
    iso_or_none,
)
from src.config import (
    DRIFT_WATCH_QUIET_HOURS,
    SYNTHETIC_SOURCE_PREFIX,
    ANOMALY_EPISODE_GAP_SECONDS,
    ANOMALY_EPISODE_MAX,
    ANOMALY_TREND_FLAT_DEADBAND,
    EPISODE_GAP_SECONDS,
    RECOVERY_KNOCKON_WINDOW_HOURS,
)
from src.api.services.drift_watch_alerts import (
    ALERT_DETECTOR as _DRIFT_WATCH_DETECTOR,
    build_drift_alert_message,
    describe_alert_state,
)
from src.db.models import (
    DriftWatchFeedback,
    AnomalyEpisodeRecord,
    DriftWatchEpisode,
    DriftWatchInput,
    EpisodeExplanation,
    EpisodeVerdict,
)
from src.models.drift_watch import DriftInputSpec, InputKind
from src.models.episode_grouper import _parse_iso
from src.models.fault_classifier import FaultType
from src.models.site_detection.registry import registered_detectors

# Single source of truth for the detector name is FaultType — see
# fault_classification.py and anomaly_episode_writer.py, which both key off
# the same value rather than a second hardcoded literal.
_STUCK_FAULT_DETECTOR: str = FaultType.STUCK_FAULT.value


# ADR-077 D1: per-source bound of ``fetch_episode_spans``. A payload safety
# bound (about 0.6 MB of JSON at 5000 spans, architect's estimate), not a
# tuned value; ``truncated`` tells the client when a source hit it.
EPISODE_SPAN_MAX = 5000

# The seven fields of one span (ADR-077 D1), in response order.
_SPAN_FIELDS: tuple[str, ...] = (
    "episode_id", "record_id", "channel", "detector", "start_ts", "end_ts", "verdict",
)


async def fetch_anomaly_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    threshold: float,
    sample_limit: int,
    incidents: list[dict[str, Any]],
    gap_seconds: int = ANOMALY_EPISODE_GAP_SECONDS,
    deadband: float = ANOMALY_TREND_FLAT_DEADBAND,
    episode_max: int = ANOMALY_EPISODE_MAX,
) -> list[dict[str, Any]]:
    """Fetch every flagged row in the window, group, rank, cap, and enrich.

    Uses ``_fetch_minimal_flagged_rows`` — EVERY row with
    ``anomaly_score >= threshold``, never a top-N-by-score subset — so
    episodes reflect the true contiguity of the underlying data.  Never
    clamps the window to "now": readings can be future-dated
    (project_future_dated_readings).
    """
    episodes, _truncated = await _collect_episodes(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, threshold=threshold, sample_limit=sample_limit,
        gap_seconds=gap_seconds, deadband=deadband, limit=episode_max,
        incidents=incidents,
    )
    return episodes


async def fetch_episode_spans(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    threshold: float,
    span_max: int = EPISODE_SPAN_MAX,
) -> tuple[list[dict[str, Any]], bool]:
    """The episodes of ``fetch_anomaly_episodes`` as compact spans (ADR-077 D1).

    Same code path (grouping, gap, stuck-fault augmentation, drift and
    site-detector queries, record/explanation/verdict join), with two
    differences: each of the three sources is cut at ``span_max`` instead of
    ``ANOMALY_EPISODE_MAX``, and no samples are collected or enriched.
    Returns the spans (exactly ``_SPAN_FIELDS``) sorted by ``start_ts`` then
    ``episode_id``, and ``truncated``: True when any source had more than
    ``span_max`` episodes.
    """
    episodes, truncated = await _collect_episodes(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, threshold=threshold, sample_limit=0,
        gap_seconds=ANOMALY_EPISODE_GAP_SECONDS,
        deadband=ANOMALY_TREND_FLAT_DEADBAND, limit=span_max, incidents=None,
    )
    spans = [{field: ep[field] for field in _SPAN_FIELDS} for ep in episodes]
    # Compare parsed instants, not strings: a stuck-fault end/start and a
    # reading start may be formatted by different paths.
    spans.sort(key=lambda sp: (_parse_iso(sp["start_ts"]), sp["episode_id"]))
    return spans, truncated


async def _collect_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    threshold: float,
    sample_limit: int,
    gap_seconds: int,
    deadband: float,
    limit: int,
    incidents: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], bool]:
    """Build the merged episode list; each source cut at ``limit``.

    Shared by ``fetch_anomaly_episodes`` and ``fetch_episode_spans``.
    ``incidents=None`` skips sample enrichment (the samples are dropped).
    Returns the episodes and whether any source had more than ``limit``.
    """
    reading_episodes, reading_cut = await _build_reading_episodes(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, threshold=threshold, sample_limit=sample_limit,
        gap_seconds=gap_seconds, deadband=deadband, episode_max=limit,
        incidents=incidents,
    )
    # Drift-watch alerts come straight from ``anomaly_episodes``: no sensor
    # produced a flagged reading for them, so none is fabricated. They are
    # appended AFTER the peak_score ranking and cap above (they carry no
    # score), newest start first, and are not recovery-tagged.
    # Each source is read with ``limit + 1`` so an overflow is detectable.
    drift_episodes = await _fetch_drift_alert_episodes(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, limit=limit + 1,
    )
    # ADR-030 §9.3: site-detector alert rows, one statement per page, like
    # the drift alerts above (no flagged reading, no score, not ranked).
    site_episodes = await _fetch_site_detector_alert_episodes(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, limit=limit + 1,
    )
    truncated = reading_cut or len(drift_episodes) > limit or len(site_episodes) > limit
    drift_episodes = drift_episodes[:limit]
    site_episodes = site_episodes[:limit]
    reading_episodes, site_episodes = _without_limit_stay_members(
        reading_episodes, site_episodes,
    )
    # ADR-018 §7.2: one record/explanation join for the whole page. A drift
    # or site-detector episode IS its persisted row, so it matches by its own
    # id (site-detector episodes already carry ``record_id``).
    episodes = reading_episodes + drift_episodes + site_episodes
    for episode in drift_episodes:
        episode["record_id"] = episode["episode_id"].removeprefix("drift_watch:")
    await _attach_record_and_explanation(
        db, episodes, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
    )
    return episodes, truncated


def _without_limit_stay_members(
    reading_episodes: list[dict[str, Any]],
    site_episodes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Drop the rows that belong to a stay at the limit in this page (ADR-101 §11.23, D144, D147).

    The rule is ``limit_stay_grouping.members_of_limit_stays``; only the stays
    of this page are anchors. Order is kept, every other row is the same
    object, no field is added; drift episodes are never given here.
    """
    rows = [
        GroupRow(
            channels=(ep["channel"],),
            detectors=(ep["detector"],),
            start=_parse_iso(ep["start_ts"]),
            end=_parse_iso(ep["end_ts"]),
        )
        for ep in reading_episodes
    ] + [
        GroupRow(
            channels=tuple(ep["affected_sensors"]),
            detectors=(ep["detector"],),
            start=_parse_iso(ep["start_ts"]),
            end=_parse_iso(ep["end_ts"]),
        )
        for ep in site_episodes
    ]
    members = members_of_limit_stays(rows, window=lead_window())
    if not members:
        return reading_episodes, site_episodes
    n = len(reading_episodes)
    kept_reading = [ep for i, ep in enumerate(reading_episodes) if i not in members]
    kept_site = [ep for j, ep in enumerate(site_episodes) if n + j not in members]
    return kept_reading, kept_site


async def _attach_record_and_explanation(
    db: AsyncSession,
    episodes: list[dict[str, Any]],
    *,
    tenant_id: str,
    greenhouse_id: str,
) -> None:
    """Join persisted ``anomaly_episodes`` rows and their explanations, in place (ADR-018 §7.2).

    A record matches an episode when tenant and greenhouse agree, the record's
    ``channel`` equals the episode channel or is listed in the record's
    ``channels``, and the spans overlap. A reading episode never links to a
    drift-watch row (``path == 'drift_watch'``) or a synthetic row (``source``
    starting with ``SYNTHETIC_SOURCE_PREFIX``). Among the eligible matches a
    row of the episode's detector is preferred (``record.detector`` or any of
    ``record.detectors``; ``lstm+statistical`` is looked up as ``statistical``,
    the name the upload merge persists); with none, the other eligible rows are
    used. Within the chosen group the earliest ``onset_ts`` wins (ties broken
    by id). Sets ``record_id``, ``explanation_status``,
    ``likely_cause_label``, ``explanation_confidence`` and ``verdict`` (the
    matched row's ``episode_verdicts`` value, ADR-077 D2; None without a match
    or without a verdict).
    Drift episodes already carry their own ``record_id`` and match on it.
    One statement (records left-joined to explanations and verdicts); none
    without episodes.
    """
    for episode in episodes:
        episode.setdefault("record_id", None)
        episode.setdefault("explanation_status", None)
        episode.setdefault("likely_cause_label", None)
        episode.setdefault("explanation_confidence", None)
        episode.setdefault("verdict", None)
    if not episodes:
        return

    spans = [
        (_parse_iso(ep["start_ts"]), _parse_iso(ep["end_ts"])) for ep in episodes
    ]
    win_start = min(s for s, _ in spans)
    win_end = max(e for _, e in spans)
    stmt = select(
        AnomalyEpisodeRecord.id,
        AnomalyEpisodeRecord.channel,
        AnomalyEpisodeRecord.channels,
        AnomalyEpisodeRecord.onset_ts,
        AnomalyEpisodeRecord.end_ts,
        AnomalyEpisodeRecord.path,
        AnomalyEpisodeRecord.source,
        AnomalyEpisodeRecord.detector,
        AnomalyEpisodeRecord.detectors,
        EpisodeExplanation.status,
        EpisodeExplanation.likely_cause_label,
        EpisodeExplanation.confidence,
        EpisodeVerdict.verdict,
    ).outerjoin(
        EpisodeExplanation,
        (EpisodeExplanation.episode_id == AnomalyEpisodeRecord.id)
        & (EpisodeExplanation.tenant_id == tenant_id)
        & (EpisodeExplanation.greenhouse_id == greenhouse_id),
    ).outerjoin(
        # ADR-077 D2: the verdict rides on the same statement (page stays at 5).
        EpisodeVerdict,
        (EpisodeVerdict.episode_id == AnomalyEpisodeRecord.id)
        & (EpisodeVerdict.tenant_id == tenant_id),
    ).where(
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
        AnomalyEpisodeRecord.onset_ts <= win_end,
        AnomalyEpisodeRecord.end_ts >= win_start,
    )
    records = [
        (
            r.id, r.channel, set(r.channels or ()), _as_utc(r.onset_ts),
            _as_utc(r.end_ts), (r.status, r.likely_cause_label, r.confidence),
            r.path, r.source, r.detector, set(r.detectors or ()), r.verdict,
        )
        for r in (await db.execute(stmt)).all()
    ]
    records.sort(key=lambda r: (r[3], r[0]))  # earliest onset first
    by_id = {r[0]: r for r in records}

    for idx, (ep_start, ep_end) in enumerate(spans):
        episode = episodes[idx]
        hit = None
        if episode["record_id"] is not None:  # drift alert: its own row
            hit = by_id.get(episode["record_id"])
        else:
            channel = episode["channel"]
            wanted = _PERSISTED_DETECTOR.get(episode["detector"], episode["detector"])
            fallback = None
            for rec in records:  # earliest onset first, then id
                (
                    _id, rec_channel, rec_channels, onset, rec_end, _summary,
                    rec_path, rec_source, rec_detector, rec_detectors, _verdict,
                ) = rec
                if onset > ep_end or rec_end < ep_start:
                    continue
                if rec_path == "drift_watch" or (
                    rec_source is not None
                    and rec_source.startswith(SYNTHETIC_SOURCE_PREFIX)
                ):
                    continue
                if not (rec_channel == channel or channel in rec_channels):
                    continue
                if rec_detector == wanted or wanted in rec_detectors:
                    hit = rec
                    break
                if fallback is None:
                    fallback = rec
            if hit is None:
                hit = fallback
        if hit is None:
            continue
        episode["record_id"] = hit[0]
        episode["verdict"] = hit[10]
        if hit[5][0] is not None:
            (
                episode["explanation_status"],
                episode["likely_cause_label"],
                episode["explanation_confidence"],
            ) = hit[5]


async def _build_reading_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    threshold: float,
    sample_limit: int,
    gap_seconds: int,
    deadband: float,
    episode_max: int,
    incidents: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], bool]:
    """Group, rank, cap and enrich the flagged-reading episodes.

    Returns the episodes and whether the cap dropped any. ``incidents=None``
    skips sample enrichment and drops the raw sample rows (spans, ADR-077 D1),
    and also skips the cross-channel recovery tags: spans never return
    ``is_recovery`` (ADR-080 §3).
    """
    minimal_rows = await _fetch_minimal_flagged_rows(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, threshold=threshold,
    )
    if not minimal_rows:
        return [], False

    row_dicts = [
        _row_dict_from_minimal(
            r.timestamp, r.anomaly_score, r.temperature, r.humidity, r.co2, r.light,
            r.anomaly_type,
            trigger_channel=getattr(r, "trigger_channel", None),
            trigger_detector=getattr(r, "trigger_detector", None),
            detected_severity=getattr(r, "detected_severity", None),
            trigger_value=getattr(r, "trigger_value", None),
            stored_fault_type=getattr(r, "fault_type", None),
        )
        for r in minimal_rows
    ]

    episodes = build_episodes(
        row_dicts, gap_seconds=gap_seconds, deadband=deadband, sample_limit=sample_limit,
        window_start=start, window_end=end,
    )
    if not episodes:
        return [], False

    await _augment_stuck_fault_episodes(
        db, episodes, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end,
    )

    # Rank by peak_score and cap AFTER grouping — capping first would
    # fracture contiguous events that only look separate under a score
    # cutoff (the constraint this module must not violate).
    episodes.sort(key=lambda ep: ep["peak_score"], reverse=True)
    cut = len(episodes) > episode_max
    episodes = episodes[:episode_max]

    # Task 5: tag cross-channel recovery hits. Runs on the capped list --
    # tagging is informational only (never touches peak_score or the
    # ranking/cap above it just ran), so tagging episodes the cap already
    # dropped would be wasted work. Skipped on the spans path
    # (``incidents is None``, ADR-080 §3): spans never return
    # ``is_recovery``, the tag's only output, so the release-event
    # statement and its loop would be wasted there too.
    if incidents is not None:
        await _apply_cross_channel_recovery_tags(
            db, episodes, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
            start=start, end=end,
        )

    if incidents is None:
        for episode in episodes:
            episode.pop("sample_row_dicts", None)
    else:
        _enrich_episode_samples(episodes, incidents)
    return episodes, cut


async def _fetch_stuck_fault_episode_records(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channels: set[str],
    start: datetime,
    end: datetime,
) -> dict[tuple[str, datetime], AnomalyEpisodeRecord]:
    """Load persisted stuck-fault rows for this window, keyed by (channel, onset_ts).

    Restricted to ``channels`` actually present among this request's
    stuck-fault episodes. The window filter is an index-friendly narrowing,
    not a correctness requirement: the alert row that produced each episode
    is itself inside ``[start, end]``, and its ``onset_ts`` is that same
    timestamp (see module docstring), so a matching record's ``onset_ts`` is
    always inside the window too.
    """
    stmt = select(AnomalyEpisodeRecord).where(
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
        AnomalyEpisodeRecord.detector == _STUCK_FAULT_DETECTOR,
        AnomalyEpisodeRecord.channel.in_(channels),
        AnomalyEpisodeRecord.onset_ts >= start,
        AnomalyEpisodeRecord.onset_ts <= end,
    )
    result = await db.execute(stmt)
    return {
        (record.channel, _as_utc(record.onset_ts)): record
        for record in result.scalars().all()
    }


def _as_utc(value: datetime) -> datetime:
    """Normalize a possibly tz-naive datetime to tz-aware UTC.

    SQLite (every dev/test backend) returns a naive ``datetime`` from a
    ``DateTime(timezone=True)`` column; asyncpg (production Postgres)
    returns an aware one. Without this, the dict key built here from
    ``record.onset_ts`` only ever matched the tz-aware key built from
    ``_parse_iso(episode["start_ts"])`` on Postgres — every stuck fault
    fell through to the absent-record branch under SQLite, silently, since
    both branches return a valid-looking response. Mirrors ``_parse_iso``'s
    own naive-defaults-to-UTC assumption (``src/models/episode_grouper.py``)
    rather than inventing a second rule.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def _augment_stuck_fault_episodes(
    db: AsyncSession,
    episodes: list[dict[str, Any]],
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
) -> None:
    """Source stuck-fault episodes from ``anomaly_episodes``, in place.

    No-ops (no query issued) when no episode in this batch is a stuck
    fault. Every other detector's episode is untouched.
    """
    stuck_channels = {
        episode["channel"] for episode in episodes
        if episode["detector"] == _STUCK_FAULT_DETECTOR
    }
    if not stuck_channels:
        return

    records_by_key = await _fetch_stuck_fault_episode_records(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        channels=stuck_channels, start=start, end=end,
    )
    for episode in episodes:
        if episode["detector"] != _STUCK_FAULT_DETECTOR:
            continue
        key = (episode["channel"], _parse_iso(episode["start_ts"]))
        _augment_stuck_fault_episode(episode, records_by_key.get(key))


def _augment_stuck_fault_episode(
    episode: dict[str, Any],
    record: AnomalyEpisodeRecord | None,
) -> None:
    """Replace the row-derived span with the detector's persisted one, in place.

    The query-time grouper sees exactly one flagged row per freeze, so
    without ``record`` the episode's ``duration_seconds`` reads 0.0 — a
    frozen channel misreported as having recovered instantly. This is THE
    BUG described in the module docstring.

    ``record`` is ``None`` for a stuck fault whose alert row exists in
    ``sensor_readings`` but whose ``anomaly_episodes`` row does not — e.g.
    uploaded before migration 026, or persisted on the no-DB-write preview
    path (``persist_db is None``, see ``anomaly_episode_writer.py``). In
    that case the real span is simply not recoverable from what this
    request has: report ``duration_seconds`` (and the two sample counts) as
    ``None`` — unknown — rather than silently repeating the false 0.0, and
    without fabricating a row to fill the gap.

    ``sample_count`` is set unconditionally to 1 per the field contract: for
    a stuck-fault episode it is the alert count (always one alert fired at
    onset), never the flagged-row count — see
    ``AnomalyEpisodeSummary.sample_count``.
    """
    episode["sample_count"] = 1
    if record is None:
        episode["duration_seconds"] = None
        episode["frozen_sample_count"] = None
        episode["raw_slot_count"] = None
        return

    # end_ts and duration_seconds leave together, from the same record, so
    # the boundary and the duration can never describe different spans
    # (episode_grouper.py design decision 5 -- end_ts - start_ts ==
    # duration_seconds holds for every episode, every detector).
    episode["end_ts"] = iso_or_none(_as_utc(record.end_ts))
    episode["duration_seconds"] = (
        float(record.duration_seconds) if record.duration_seconds is not None else None
    )
    episode["severity"] = record.severity
    episode["frozen_sample_count"] = record.frozen_sample_count
    episode["raw_slot_count"] = record.raw_slot_count


async def _fetch_drift_alert_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    """One feed episode per persisted drift-watch alert row (ADR-013 §4).

    Exactly one query per page. It reads ``anomaly_episodes`` rows with
    detector ``drift_watch`` and joins each to its ``drift_watch_episodes``
    row on the writer's natural key (tenant, greenhouse, target channel =
    channel, ``first_detected_ts`` = ``detected_ts``) and to
    ``drift_watch_inputs`` for the spec: ``anomaly_episodes`` stores neither
    the input id nor its kind.

    Window rule: an alert is in the window when its span
    ``[detected_ts, end_ts]`` overlaps ``[start, end]``. ``start_ts`` is
    always ``detected_ts`` (never clipped), so an ongoing alert detected
    before the window still shows. Synthetic rows (``source`` starting with
    ``SYNTHETIC_SOURCE_PREFIX``) are excluded.
    """
    stmt = (
        select(AnomalyEpisodeRecord, DriftWatchEpisode, DriftWatchInput)
        .outerjoin(
            DriftWatchEpisode,
            (DriftWatchEpisode.tenant_id == AnomalyEpisodeRecord.tenant_id)
            & (DriftWatchEpisode.greenhouse_id == AnomalyEpisodeRecord.greenhouse_id)
            & (DriftWatchEpisode.target_channel == AnomalyEpisodeRecord.channel)
            & (DriftWatchEpisode.first_detected_ts == AnomalyEpisodeRecord.detected_ts),
        )
        .outerjoin(
            DriftWatchInput,
            (DriftWatchInput.tenant_id == DriftWatchEpisode.tenant_id)
            & (DriftWatchInput.greenhouse_id == DriftWatchEpisode.greenhouse_id)
            & (DriftWatchInput.input_id == DriftWatchEpisode.input_id),
        )
        .where(
            AnomalyEpisodeRecord.tenant_id == tenant_id,
            AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            AnomalyEpisodeRecord.detector == _DRIFT_WATCH_DETECTOR,
            AnomalyEpisodeRecord.detected_ts <= end,
            AnomalyEpisodeRecord.end_ts >= start,
            or_(
                AnomalyEpisodeRecord.source.is_(None),
                ~AnomalyEpisodeRecord.source.like(f"{SYNTHETIC_SOURCE_PREFIX}%"),
            ),
        )
        .order_by(
            AnomalyEpisodeRecord.detected_ts.desc(),
            AnomalyEpisodeRecord.id,
            DriftWatchEpisode.input_id,
        )
    )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record, dw_ep, dw_input in (await db.execute(stmt)).all():
        if record.id in seen:  # same natural key on two inputs: keep the first
            continue
        seen.add(record.id)
        out.append(_drift_episode_dict(record, dw_ep, dw_input))
        if len(out) >= limit:
            break
    return out


def _drift_episode_dict(
    record: AnomalyEpisodeRecord,
    dw_ep: DriftWatchEpisode | None,
    dw_input: DriftWatchInput | None,
) -> dict[str, Any]:
    """Feed-episode dict for one drift alert row; no readings, no score."""
    first = _as_utc(record.detected_ts)
    last = max(_as_utc(record.end_ts), first)
    episode: dict[str, Any] = {
        "episode_id": f"drift_watch:{record.id}",
        "channel": record.channel,
        "detector": _DRIFT_WATCH_DETECTOR,
        # A drift alert is not a band breach, so no drop/spike direction.
        "direction": None,
        "start_ts": iso_or_none(first),
        "end_ts": iso_or_none(last),
        "duration_seconds": (last - first).total_seconds(),
        "sample_count": 0,
        # No detector score exists for a drift alert; 0.0, not a fabricated one.
        "peak_score": 0.0,
        "peak_ts": iso_or_none(first),
        "severity": record.severity,
        "first_value": None,
        "last_value": None,
        "peak_value": None,
        "trend": "flat",
        "movement": "steady",
        "slope_per_hour": None,
        "affected_sensors": [record.channel],
        "headline": f"Calibration drift: {record.channel.replace('_', ' ')}",
        "is_truncated_start": False,
        "is_truncated_end": False,
        "samples": [],
    }
    _apply_drift_fields(episode, record, dw_ep, dw_input)
    if episode.get("drift_message"):
        episode["headline"] = episode["drift_message"]
    return episode


def _apply_drift_fields(
    episode: dict[str, Any],
    record: AnomalyEpisodeRecord,
    dw_ep: DriftWatchEpisode | None,
    dw_input: DriftWatchInput | None,
) -> None:
    """Fill the drift fields from one matched row triple, in place."""
    offset = float(record.trigger_value) if record.trigger_value is not None else None
    episode["drift_offset"] = offset
    episode["drift_first_detected_ts"] = iso_or_none(_as_utc(record.detected_ts))
    if dw_ep is None or dw_input is None:
        return
    episode["drift_input_id"] = dw_ep.input_id
    try:
        sd = json.loads(dw_input.spec_json)
        spec = DriftInputSpec(
            input_id=sd["input_id"],
            kind=InputKind(sd["kind"]),
            target_channel=sd["target_channel"],
            channels=list(sd["channels"]),
            min_shift=float(sd["min_shift"]),
        )
    except (KeyError, ValueError, TypeError):
        return
    episode["drift_input_kind"] = spec.kind.value
    if offset is not None:
        episode["drift_message"] = build_drift_alert_message(spec, dw_ep.direction, offset)


def _site_detector_ids() -> tuple[str, ...]:
    """Ids of the registered site detector kinds (ADR-030 §4)."""
    return tuple(d.detector_id for d in registered_detectors())


async def _fetch_site_detector_alert_episodes(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    """One feed episode per ``anomaly_episodes`` row of a site detector (ADR-030 §9.3).

    Exactly one query per page, modelled on ``_fetch_drift_alert_episodes``.
    It reads the rows whose detector is a registered site-detector id; only
    an alert-mode site episode ever gets such a row (``write_alert_rows``),
    so a shadow episode never shows. A row is in the window when its span
    ``[onset_ts, end_ts]`` overlaps ``[start, end]``; synthetic rows are
    excluded. Newest onset first, at most ``limit``. ``episode_id`` and
    ``record_id`` are the row id.
    """
    stmt = (
        select(AnomalyEpisodeRecord)
        .where(
            AnomalyEpisodeRecord.tenant_id == tenant_id,
            AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            AnomalyEpisodeRecord.detector.in_(_site_detector_ids()),
            AnomalyEpisodeRecord.onset_ts <= end,
            AnomalyEpisodeRecord.end_ts >= start,
            or_(
                AnomalyEpisodeRecord.source.is_(None),
                ~AnomalyEpisodeRecord.source.like(f"{SYNTHETIC_SOURCE_PREFIX}%"),
            ),
        )
        .order_by(AnomalyEpisodeRecord.onset_ts.desc(), AnomalyEpisodeRecord.id)
        .limit(limit)
    )
    return [_site_detector_episode_dict(r) for r in (await db.execute(stmt)).scalars().all()]


# Headline prefixes of the site-detector kinds shown in the episode list
# (ADR-101 §11.10): plain words, the hedge in the text, no number.
_SITE_DETECTOR_HEADLINE_PREFIX: dict[str, str] = {
    "pinned_at_limit": "Sensor probably faulty, reading held at its physical limit",
    "setpoint_not_reached": "Air below its heating setpoint, cause unknown",
}


def _site_detector_headline(detector: str, channel: str) -> str:
    """Headline of a site-detector alert row; other kinds keep ``Sensor check (<kind>)``."""
    words = channel.replace("_", " ")
    prefix = _SITE_DETECTOR_HEADLINE_PREFIX.get(detector)
    if prefix is None:
        prefix = f"Sensor check ({detector.replace('_', ' ')})"
    return f"{prefix}: {words}"


def _site_detector_episode_dict(record: AnomalyEpisodeRecord) -> dict[str, Any]:
    """Feed-episode dict for one site-detector alert row; no readings, no score."""
    first = _as_utc(record.onset_ts)
    last = max(_as_utc(record.end_ts), first)
    channels = list(record.channels or [record.channel])
    return {
        "episode_id": record.id,
        "record_id": record.id,
        "channel": record.channel,
        "detector": record.detector,
        "fault_type": record.fault_type,
        "is_ongoing": bool(record.is_ongoing),
        # A site-detector alert is not a band breach, so no drop/spike direction.
        "direction": None,
        "start_ts": iso_or_none(first),
        "end_ts": iso_or_none(last),
        "duration_seconds": (last - first).total_seconds(),
        "sample_count": 0,
        # No score exists for a site-detector alert; 0.0, not a fabricated one.
        "peak_score": 0.0,
        "peak_ts": iso_or_none(first),
        "severity": record.severity,
        "first_value": None,
        "last_value": None,
        "peak_value": None,
        "trend": "flat",
        "movement": "steady",
        "slope_per_hour": None,
        "affected_sensors": channels,
        "headline": _site_detector_headline(record.detector, record.channel),
        "is_truncated_start": False,
        "is_truncated_end": False,
        "is_recovery": False,
        "samples": [],
    }


async def _fetch_recovery_release_events(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    window_hours: float,
    gap_seconds: int,
) -> list[tuple[str, datetime]]:
    """Load released stuck-fault ``(channel, release_ts)`` pairs for tagging.

    An episode starting at ``start`` can only be tagged by a release at or
    after ``start - window_hours`` (the forward side of the tagging window,
    read backward); an episode starting at ``end`` can only be tagged by a
    release at or before ``end + gap_seconds`` (``gap_seconds`` -- reused
    from ``EPISODE_GAP_SECONDS`` -- lets a release arrive slightly AFTER an
    episode already underway still tag it; see ``_is_cross_channel_recovery_hit``
    for why this is a resolution bound, not a grace fudge factor). Both ends
    narrow the scan to every release that could matter for some episode in
    ``[start, end]`` without excluding one that could.

    Deliberately NOT restricted to channels already present in this batch
    (contrast ``_fetch_stuck_fault_episode_records`` above, which is): a
    release can tag a hit on a channel whose OWN stuck-fault alert row falls
    outside this window, or in a different upload entirely -- that
    cross-upload reach is the entire reason this lives at query time (see
    ``_apply_cross_channel_recovery_tags``).

    Filtered on tenant_id/greenhouse_id/detector, the leading columns shared
    with the existing ``anomaly_episodes`` indexes; ``release_ts`` itself
    carries no dedicated index -- see docs/handoff/task5_spec.md for the
    trade-off this accepts rather than adding one.
    """
    lower_bound = start - timedelta(hours=window_hours)
    upper_bound = end + timedelta(seconds=gap_seconds)
    stmt = select(
        AnomalyEpisodeRecord.channel, AnomalyEpisodeRecord.release_ts,
    ).where(
        AnomalyEpisodeRecord.tenant_id == tenant_id,
        AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
        AnomalyEpisodeRecord.detector == _STUCK_FAULT_DETECTOR,
        AnomalyEpisodeRecord.release_ts.is_not(None),
        AnomalyEpisodeRecord.release_ts >= lower_bound,
        AnomalyEpisodeRecord.release_ts <= upper_bound,
    )
    result = await db.execute(stmt)
    return [(channel, _as_utc(release_ts)) for channel, release_ts in result.all()]


def _is_cross_channel_recovery_hit(
    episode: dict[str, Any],
    releases: list[tuple[str, datetime]],
    window_hours: float,
    gap_seconds: int,
) -> bool:
    """True iff *episode* starts in [release - gap, release + window] on another channel.

    Never true for a stuck-fault episode: it IS the faulted channel, not a
    downstream hit on one (see module docstring and
    ``AnomalyEpisodeSummary.is_recovery`` for the full contract).

    The lower bound is ``EPISODE_GAP_SECONDS`` (``gap_seconds``), not a
    dedicated tuned constant: ``release_ts`` is "the first non-frozen
    sample after the freeze ends" (``AnomalyEpisodeRecord`` docstring,
    ``src/db/models.py``), so it can lag the true end of the fault by up to
    one sample/gap -- the same resolution the pipeline already uses to
    decide what counts as "contiguous" everywhere else. An episode starting
    fractionally before ``release_ts`` is within that resolution, not
    actually before the fault cleared. The upper bound
    (``RECOVERY_KNOCKON_WINDOW_HOURS``) is unrelated and unchanged.

    Overlap-based tagging (checking whether the episode's span overlaps
    the fault's span, rather than anchoring on the episode's start) was
    considered and rejected: it would tag a long pre-existing excursion on
    another channel -- one that started well before the fault and simply
    happens to still be running when it releases -- as a recovery response,
    which it is not.
    """
    if episode["detector"] == _STUCK_FAULT_DETECTOR:
        return False
    channel = episode["channel"]
    start_dt = _parse_iso(episode["start_ts"])
    gap = timedelta(seconds=gap_seconds)
    return any(
        release_channel != channel
        and -gap <= (start_dt - release_dt) <= timedelta(hours=window_hours)
        for release_channel, release_dt in releases
    )


async def _apply_cross_channel_recovery_tags(
    db: AsyncSession,
    episodes: list[dict[str, Any]],
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
    window_hours: float = RECOVERY_KNOCKON_WINDOW_HOURS,
    # Deliberately EPISODE_GAP_SECONDS, NOT ANOMALY_EPISODE_GAP_SECONDS --
    # this module's OWN query-time grouping default, on `fetch_anomaly_episodes`'s
    # `gap_seconds: int = ANOMALY_EPISODE_GAP_SECONDS` parameter above. The
    # two are intentionally separate knobs (see ANOMALY_EPISODE_GAP_SECONDS's
    # docstring in src/config.py) and this is not a copy-paste slip between
    # them: the grace here compensates for lag in `release_ts`, which the
    # stuck-fault detector writes at DETECTION time, so its resolution is
    # the detection-time cadence (EPISODE_GAP_SECONDS), not the query-side
    # regrouping knob that produced this episode's `start_ts`. Both
    # currently default to 600, so nothing misbehaves today either way --
    # the distinction only bites if someone sets ANOMALY_EPISODE_GAP_SECONDS
    # to something else, at which point using that constant here instead
    # would silently regroup episodes at one gap while granting recovery
    # grace at another.
    gap_seconds: int = EPISODE_GAP_SECONDS,
) -> None:
    """Set ``is_recovery`` on every episode in place (Task 5).

    Cross-upload by construction: reads every released stuck-fault
    ``anomaly_episodes`` row in range regardless of which upload wrote it --
    the whole reason this tagging lives here and not in
    ``src/models/episode_grouper.py``, whose ``stuck_carry`` (including its
    now-removed ``recovery_channels`` field, BACKLOG-5) is per-upload and
    cannot see a fault released by an earlier one.

    Purely additive: never reorders ``episodes`` or touches ``peak_score``,
    so it is safe to run after the rank-then-cap step in
    ``fetch_anomaly_episodes``.

    No-ops (no query issued) when every episode in this batch is itself a
    stuck fault -- there is no non-stuck-fault episode left to tag, and a
    stuck-fault episode is always ``is_recovery=False``.
    """
    if all(ep["detector"] == _STUCK_FAULT_DETECTOR for ep in episodes):
        for ep in episodes:
            ep["is_recovery"] = False
        return

    releases = await _fetch_recovery_release_events(
        db, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
        start=start, end=end, window_hours=window_hours,
        gap_seconds=gap_seconds,
    )
    for episode in episodes:
        episode["is_recovery"] = _is_cross_channel_recovery_hit(
            episode, releases, window_hours, gap_seconds,
        )


def _enrich_episode_samples(
    episodes: list[dict[str, Any]], incidents: list[dict[str, Any]],
) -> None:
    """Batch-enrich each episode's top-N sample rows in place.

    Enriches ONLY the collected sample rows (small N <= N_episodes x
    sample_limit), not every row in every episode — mirrors
    anomaly_group_service._collect_and_enrich_group_samples.
    """
    sorted_times, sorted_incidents = _build_sorted_incidents(incidents)

    sample_raw: dict[str, dict[str, Any]] = {}
    for episode in episodes:
        for row in episode["sample_row_dicts"]:
            ts = str(row.get("timestamp") or "")
            if ts and ts not in sample_raw:
                sample_raw[ts] = row

    enriched_list = (
        _enrich_samples_fast(list(sample_raw.values()), sorted_times, sorted_incidents)
        if sample_raw
        else []
    )
    enriched_by_ts = {str(e.get("timestamp") or ""): e for e in enriched_list}

    for episode in episodes:
        samples: list[dict[str, Any]] = []
        for row in episode.pop("sample_row_dicts"):
            ts = str(row.get("timestamp") or "")
            enriched = enriched_by_ts.get(
                ts, {"timestamp": ts, "anomaly_score": row.get("anomaly_score")},
            )
            samples.append(_build_sample(enriched))
        episode["samples"] = samples


# ---------------------------------------------------------------------------
# Informational drift items (ADR-013 "drift_info" cards)
# ---------------------------------------------------------------------------

_KIND_LABEL: dict[str, str] = {
    "paired_probes": "paired probes",
    "virtual_sensor": "virtual sensor",
    "physics": "physics",
}


def _drift_info_input_name(kind: str, target_channel: str) -> str:
    """Human-readable label, e.g. ``"Temperature (paired probes)"``."""
    kind_label = _KIND_LABEL.get(kind, kind.replace("_", " "))
    return f"{target_channel.replace('_', ' ')} ({kind_label})"


def build_drift_watch_link(
    tenant_id: str,
    greenhouse_id: str,
    *,
    input_id: str | None = None,
    episode: str | None = None,
    direction: str | None = None,
) -> str:
    """Deep link into the Drift Watch page for one input / episode.

    Mirrors ``web/features/drift-watch/lib/driftWatchLink.ts`` -- keep the
    two in step. ``tenant``/``gh`` are the app-wide scope params (the page
    and the greenhouse selector read those, not ``tenant_id``); ``episode``
    is the episode's ``first_detected_ts`` (ISO) and ``direction`` its
    ``+``/``-``. Values are URL-encoded, so a ``+`` survives.
    """
    params: dict[str, str] = {"tenant": tenant_id, "gh": greenhouse_id}
    if input_id:
        params["input_id"] = input_id
    if episode:
        params["episode"] = episode
    if direction:
        params["direction"] = direction
    return f"/drift-watch?{urlencode(params)}"


def _drift_info_dict(
    dw_ep: DriftWatchEpisode,
    dw_input: DriftWatchInput,
    label: str | None,
    tenant_id: str,
    greenhouse_id: str,
    reason: str,
) -> dict[str, Any]:
    """Build a DriftInfoItem payload dict (read-only composition)."""
    spec: dict[str, Any] = {}
    try:
        spec = json.loads(dw_input.spec_json)
    except (ValueError, TypeError):
        pass
    kind = spec.get("kind", "")
    target_channel = dw_ep.target_channel

    # ongoing: last_confirmed_ts within DRIFT_WATCH_QUIET_HOURS of input.updated_at
    last = _as_utc(dw_ep.last_confirmed_ts)
    upd = _as_utc(dw_input.updated_at)
    delta_hours = abs((upd - last).total_seconds()) / 3600.0
    ongoing = delta_hours <= DRIFT_WATCH_QUIET_HOURS

    first_iso = iso_or_none(_as_utc(dw_ep.first_detected_ts))
    drift_watch_link = build_drift_watch_link(
        tenant_id, greenhouse_id,
        input_id=dw_ep.input_id, episode=first_iso, direction=dw_ep.direction,
    )

    return {
        "kind": "drift_info",
        "input_id": dw_ep.input_id,
        "input_name": _drift_info_input_name(kind, target_channel),
        "target_channel": target_channel,
        "direction": dw_ep.direction,
        "first_detected_ts": first_iso,
        "last_confirmed_ts": iso_or_none(last),
        "ongoing": ongoing,
        "offset_robust": dw_ep.offset_robust,
        "input_status": dw_input.status,
        "alert_state": dw_input.alert_state,
        "alert_state_reason": reason,
        "label": label,
        "drift_watch_link": drift_watch_link,
    }


async def fetch_drift_info_items(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    """Informational drift items for inputs whose alert_state != 'enabled'.

    Reads ``drift_watch_episodes`` directly (not via ``anomaly_episodes``).
    Applies the same exclusion rules as the Drift Watch page:

    - Suppressed by stuck fault (``suppressed_by IS NOT NULL``) — excluded.
    - In-sample episodes (``first_detected_ts`` <= ``calibration_window_end``
      from the input's ``calibration_json``) — excluded.

    Inputs with ``alert_state == 'enabled'`` are excluded: their episodes
    already appear as alert cards via the ``anomaly_episodes`` table.

    Only ``status IN ('armed', 'shadow')`` inputs are included; ``uncalibrated``
    and ``derived`` inputs have no detectable drift episodes.

    Returns list[dict] matching the DriftInfoItem schema (kind="drift_info").
    Items are NOT counted toward anomaly_count or episode_count.
    """
    stmt = (
        select(DriftWatchEpisode, DriftWatchInput)
        .join(
            DriftWatchInput,
            (DriftWatchInput.tenant_id == DriftWatchEpisode.tenant_id)
            & (DriftWatchInput.greenhouse_id == DriftWatchEpisode.greenhouse_id)
            & (DriftWatchInput.input_id == DriftWatchEpisode.input_id),
        )
        .where(
            DriftWatchEpisode.tenant_id == tenant_id,
            DriftWatchEpisode.greenhouse_id == greenhouse_id,
            DriftWatchEpisode.first_detected_ts >= start,
            DriftWatchEpisode.first_detected_ts <= end,
            # Exclude episodes suppressed by stuck fault (same rule as drift page).
            DriftWatchEpisode.suppressed_by.is_(None),
            # Exclude inputs with alerts enabled (they appear as alert cards).
            DriftWatchInput.alert_state != "enabled",
            # Only scored inputs: armed and shadow have detectable episodes.
            DriftWatchInput.status.in_(["armed", "shadow"]),
        )
        .order_by(DriftWatchEpisode.first_detected_ts.desc())
    )
    rows = (await db.execute(stmt)).all()

    if not rows:
        return []

    # Load labels for all matching inputs.
    input_ids = {dw_ep.input_id for dw_ep, _ in rows}
    fb_stmt = select(DriftWatchFeedback).where(
        DriftWatchFeedback.tenant_id == tenant_id,
        DriftWatchFeedback.greenhouse_id == greenhouse_id,
        DriftWatchFeedback.input_id.in_(input_ids),
    )
    labels: dict[tuple[str, str, datetime], str] = {
        (f.input_id, f.direction, _as_utc(f.first_detected_ts)): f.label
        for f in (await db.execute(fb_stmt)).scalars().all()
    }

    out: list[dict[str, Any]] = []
    # One reason per input: several episodes of one input share it, and
    # deriving it costs two queries (describe_alert_state).
    reasons: dict[str, str] = {}
    for dw_ep, dw_input in rows:
        # Exclude in-sample episodes (same rule as the drift page and alert writer).
        if dw_input.calibration_json:
            try:
                cal = json.loads(dw_input.calibration_json)
                cal_end_str = cal.get("calibration_window_end")
                if cal_end_str:
                    cal_end = _as_utc(
                        datetime.fromisoformat(
                            cal_end_str.replace("Z", "+00:00")
                        )
                    )
                    if _as_utc(dw_ep.first_detected_ts) <= cal_end:
                        continue  # in-sample — excluded
            except (ValueError, KeyError, TypeError):
                pass  # unparseable calibration: include the episode

        label = labels.get(
            (dw_ep.input_id, dw_ep.direction, _as_utc(dw_ep.first_detected_ts))
        )
        if dw_input.input_id not in reasons:
            reasons[dw_input.input_id] = await describe_alert_state(db, dw_input)
        out.append(
            _drift_info_dict(
                dw_ep, dw_input, label, tenant_id, greenhouse_id,
                reasons[dw_input.input_id],
            )
        )

    return out
