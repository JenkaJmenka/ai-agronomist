"""F1 evidence builder (ADR-018 §4.1, §4.3, §11 F1-b).

Reads one persisted ``AnomalyEpisodeRecord`` and its site context and fills an
``EvidencePack``. Nothing else leaves: no raw series, no tenant or greenhouse id,
no file name. The only free text in the pack (rule-hit reasoning, baseline
hypothesis evidence) is written from fixed templates whose slots hold
identifier tokens only (ADR-018 §4.3 amendment). Every query filters
``tenant_id`` and ``greenhouse_id``. The inventory is read only through
``list_site_channels`` (ADR-026 §6). No DB writes.
Per ADR-038 §3-§4 a measured channel joins ``weather`` by stored role
``exogenous_weather`` or by weather name, and the per-row anomaly annotation
fields are dropped from the inventory rows before anything is derived from them.
Per ADR-039 §2 the baseline window is the episode window length clamped
between ``BASELINE_MIN`` (6 h) and ``BASELINE_CAP`` (24 h), so a short or
zero-length episode still gets 6 h of history.
Per ADR-056 D3 a pair-check rule hit carries a fixed template from ``reasoning_for``.
Per ADR-085 §3.5 the optional ``repeats`` item (``episode_repeats``) is built last, so its ref is the highest.
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.episode_repeats import RepeatCountFacts, compute_repeat_facts
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.site_detectors import reasoning_for
from src.api.services.llm.types import (
    BaselineHypothesis,
    ChannelWindow,
    EpisodeEvidence,
    EvidencePack,
    Inventory,
    InventoryItem,
    LstmEvidence,
    RepeatCount,
    RepeatEvidence,
    RuleHit,
    Setpoint,
    WindowStats,
)
from src.api.services.reading_annotations import ANNOTATION_KEYS
from src.api.services.site_inventory import list_site_channels
from src.db.models import AnomalyEpisodeRecord, Incident, OperationalConfig, RawReading
from src.db.provenance import non_synthetic_source
from src.models.band_breach_detector import _is_day, _pick_band
from src.models.cold_run_detector import is_exogenous_weather_column

BASELINE_CAP = dt.timedelta(hours=24)
# ADR-039 §2: the baseline is never shorter than 6 h. A module constant, not an
# env setting: the API (enqueue, ADR-037) and the worker must build the same pack.
BASELINE_MIN = dt.timedelta(hours=6)
EPISODE_WINDOW_CAP = dt.timedelta(hours=24)
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")

logger = logging.getLogger(__name__)


class EpisodeNotFound(LookupError):
    """No episode with this id for this tenant and greenhouse."""


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _minutes(span: dt.timedelta) -> float:
    return round(span.total_seconds() / 60.0, 2)


def _stats(points: list[tuple[dt.datetime, float]], span_minutes: float) -> WindowStats:
    n = len(points)
    if n == 0:
        return WindowStats(count=0, span_minutes=span_minutes)
    vals = [v for _, v in points]
    slope: float | None = None
    if n >= 2:
        t0 = points[0][0]
        xs = [(t - t0).total_seconds() / 3600.0 for t, _ in points]
        mx = sum(xs) / n
        mv = sum(vals) / n
        den = sum((x - mx) ** 2 for x in xs)
        if den > 0:
            slope = round(sum((x - mx) * (v - mv) for x, v in zip(xs, vals)) / den, 4)
    return WindowStats(
        min=round(min(vals), 4), max=round(max(vals), 4), mean=round(sum(vals) / n, 4),
        slope_per_hour=slope, count=n, span_minutes=span_minutes,
    )


def _window(
    rows: list[tuple[dt.datetime, dict[str, Any]]], channel: str, lo: dt.datetime, hi: dt.datetime,
    span_minutes: float,
) -> WindowStats:
    pts: list[tuple[dt.datetime, float]] = []
    for ts, data in rows:
        if lo <= ts <= hi:
            v = _num(data.get(channel))
            if v is not None:
                pts.append((ts, v))
    return _stats(pts, span_minutes)


class _Refs:
    def __init__(self) -> None:
        self._n = 0

    def next(self) -> str:
        self._n += 1
        return f"ev{self._n}"


def _ordered(episode_channels: list[str], candidates: list[str]) -> list[str]:
    """Episode's own channels first (episode order), then the rest in the given order."""
    cand = set(candidates)
    first = [c for c in dict.fromkeys(episode_channels) if c in cand]
    return first + [c for c in candidates if c not in first]


async def _load_setpoints(
    db: AsyncSession, *, tenant_id: str, greenhouse_id: str
) -> dict[str, Any] | None:
    cfg = (
        await db.execute(
            select(OperationalConfig.config_json).where(
                OperationalConfig.tenant_id == tenant_id,
                OperationalConfig.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    return cfg if isinstance(cfg, dict) else None


def _is_token(v: Any) -> bool:
    return isinstance(v, str) and _TOKEN.fullmatch(v) is not None


def _tokens(v: Any, cap: int) -> list[str]:
    if not isinstance(v, list):
        return []
    return [s for s in v if _is_token(s)][:cap]


def _baseline_evidence(details: Any, cap: int) -> list[str]:
    """Template-only evidence strings from ``root_cause_details`` (ADR-018 §4.3).

    Reads only ``pattern_type``, ``fault_type``, ``rule_votes`` and
    ``affected_sensors``; every formatted value must be an identifier token.
    Free-text keys (reasoning, explanations, peak values) quote raw sensor
    values and are never read.
    """
    if not isinstance(details, dict):
        return []
    out: list[str] = []
    pattern_type = details.get("pattern_type")
    if _is_token(pattern_type):
        out.append(f"Rule-based pattern: {pattern_type}")
    fault_type = details.get("fault_type")
    if _is_token(fault_type):
        out.append(f"Rule-based fault type: {fault_type}")
    votes = details.get("rule_votes")
    if isinstance(votes, dict):
        for rule, sensors in votes.items():
            if not _is_token(rule):
                continue
            toks = _tokens(sensors, cap)
            out.append(f"Rule {rule} fired on: {', '.join(toks)}" if toks else f"Rule {rule} fired")
    affected = _tokens(details.get("affected_sensors"), cap)
    if affected:
        out.append(f"Affected sensors: {', '.join(affected)}")
    return out


async def build_f1_evidence(
    db: AsyncSession, *, episode_id: str, tenant_id: str, greenhouse_id: str
) -> EvidencePack:
    cap = LlmSettings.from_env().max_series_len
    rec = (
        await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.id == episode_id,
                AnomalyEpisodeRecord.tenant_id == tenant_id,
                AnomalyEpisodeRecord.greenhouse_id == greenhouse_id,
            )
        )
    ).scalar_one_or_none()
    if rec is None:
        raise EpisodeNotFound(episode_id)

    refs = _Refs()
    onset = _utc(rec.onset_ts)
    end = _utc(rec.end_ts)  # anomaly_episodes.end_ts is NOT NULL (src/db/models.py)
    span = max(end - onset, dt.timedelta(0))
    detectors = list(rec.detectors) if rec.detectors else [rec.detector]
    channels = list(rec.channels) if rec.channels else [rec.channel]

    episode = EpisodeEvidence(
        ref=refs.next(), path=rec.path if rec.path in ("upload", "live") else "upload",
        detector_ids=detectors, fault_label=rec.fault_type, channels=channels,
        onset=onset, end=end, duration_minutes=round(span.total_seconds() / 60.0, 2),
        ongoing=bool(rec.is_ongoing), severity=rec.severity, peak_score=rec.peak_score,
    )

    # No persisted per-tick source: count and offsets stay null, never invented.
    # rule_id is the detector id: no per-rule id is persisted. A multi-channel
    # episode has no single channel key, so channel is None there.
    hit_channel = channels[0] if len(channels) == 1 else None
    rule_hits = [
        RuleHit(
            ref=refs.next(), detector_id=d, rule_id=d, channel=hit_channel,
            reasoning=reasoning_for(d),
        )
        for d in detectors[:cap]
    ]

    lstm = LstmEvidence(
        ref=refs.next(), peak_score=rec.peak_score,
        skip_reason="no_model" if rec.peak_score is None else None,
    )

    site_rows = [
        c
        for c in await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
        # ADR-038 §4: annotation keys (reading_annotations.ANNOTATION_KEYS) are
        # not channels; list_site_channels already hides them, this stays as a guard.
        if c.channel_key not in ANNOTATION_KEYS
    ]
    inv_items = [
        InventoryItem(
            ref=refs.next(), channel_key=c.channel_key, role=c.role, quantity=c.quantity,
            unit=c.unit, location=c.location, status=c.status,
        )
        for c in site_rows
    ]
    inventory = Inventory(items=inv_items)
    measured = [c.channel_key for c in site_rows if c.status == "measured"]
    # ADR-038 §3: weather by stored role or by name; the order of `measured` is kept.
    weather_keys = {
        c.channel_key for c in site_rows
        if c.status == "measured" and (c.role == "exogenous_weather" or is_exogenous_weather_column(c.channel_key))
    }
    unit_of = {c.channel_key: c.unit for c in site_rows}

    # Raw readings for baseline + episode, one tenant/greenhouse-scoped query.
    # ADR-031 §5 (S3): the episode window is capped at 24 h, so one long merged
    # episode never loads days of raw rows. episode.end and duration_minutes
    # above still describe the whole episode. ADR-039 §2 (amends ADR-031 §5):
    # the baseline is the episode window length clamped to [BASELINE_MIN,
    # BASELINE_CAP], so it is always positive; span_minutes stays the requested
    # length, also when the data starts later (count says how many rows).
    ep_len = min(span, EPISODE_WINDOW_CAP)
    win_end = onset + ep_len
    base_len = min(max(ep_len, BASELINE_MIN), BASELINE_CAP)
    base_lo = onset - base_len
    ep_minutes = _minutes(ep_len)
    base_minutes = _minutes(base_len)
    reading_rows: list[tuple[dt.datetime, dict[str, Any]]] = []
    if measured:
        conds = [
            RawReading.tenant_id == tenant_id,
            RawReading.greenhouse_id == greenhouse_id,
            RawReading.timestamp >= base_lo,
            RawReading.timestamp <= win_end,
        ]
        # ADR-031 §5 (N3): a real episode reads only real rows; a synthetic
        # episode (rec.source set) reads all rows, its injected ones included.
        if rec.source is None:
            conds.append(non_synthetic_source(RawReading.source))
        res = await db.execute(
            select(RawReading.timestamp, RawReading.data)
            .where(*conds)
            .order_by(RawReading.timestamp)
        )
        reading_rows = [(_utc(t), d) for t, d in res.all() if isinstance(d, dict)]

    def windows(chans: list[str]) -> list[ChannelWindow]:
        out: list[ChannelWindow] = []
        for ch in chans[:cap]:
            out.append(
                ChannelWindow(
                    ref=refs.next(), channel=ch,
                    baseline=_window(
                        reading_rows, ch, base_lo, onset - dt.timedelta(microseconds=1), base_minutes
                    ),
                    episode=_window(reading_rows, ch, onset, win_end, ep_minutes),
                )
            )
        return out

    plain = [c for c in measured if c not in weather_keys]
    channel_windows = windows(_ordered(channels, plain))
    weather = windows([c for c in measured if c in weather_keys])

    setpoints: list[Setpoint] = []
    cfg = await _load_setpoints(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    sp_cfg = cfg.get("setpoints") if cfg else None
    if isinstance(sp_cfg, dict):
        # ADR-031 §5 (N2): the pack must show the band the detector used, so
        # day/night and band validation come from the band-breach detector's
        # own helpers (UTC hour, its default day window, finite lo < hi).
        # A malformed config the helpers reject yields no setpoints at all.
        try:
            is_day = _is_day(onset.hour, cfg.get("day_window") or {})
            picked: list[tuple[str, tuple[float, float]]] = []
            for ch in _ordered(channels, sorted(sp_cfg)):
                band = _pick_band(sp_cfg, ch, is_day=is_day)
                if band is not None:
                    picked.append((ch, band))
        except (TypeError, ValueError):
            picked = []
        for ch, (lo, hi) in picked[:cap]:
            setpoints.append(
                Setpoint(ref=refs.next(), channel=ch, band_low=lo, band_high=hi, unit=unit_of.get(ch))
            )

    baseline = None
    inc = (
        await db.execute(
            select(Incident.root_cause, Incident.root_cause_confidence, Incident.root_cause_details)
            .where(
                Incident.tenant_id == tenant_id,
                Incident.greenhouse_id == greenhouse_id,
                Incident.detected_at >= onset,
                Incident.detected_at <= end,
                Incident.root_cause.is_not(None),
            )
            .order_by(Incident.detected_at, Incident.id)
            .limit(1)
        )
    ).first()
    if inc is not None:
        baseline = BaselineHypothesis(
            ref=refs.next(), cause_code=inc.root_cause, confidence=_num(inc.root_cause_confidence),
            evidence=_baseline_evidence(inc.root_cause_details, cap)[:cap],
        )

    # ADR-085 §3.5: built after every other item, so its ref is the highest and
    # no other ref moves. A failed query leaves the fact out, never the pack; the
    # SAVEPOINT keeps a failed statement from aborting the caller's transaction.
    repeats = None
    try:
        async with db.begin_nested():
            facts = await compute_repeat_facts(
                db, record=rec, tenant_id=tenant_id, greenhouse_id=greenhouse_id
            )
    except SQLAlchemyError:
        logger.warning("f1 evidence: repeat facts query failed; repeats left out")
        facts = None
    if facts is not None:
        def _count(c: RepeatCountFacts) -> RepeatCount:
            return RepeatCount(
                count=c.count, earlier_count=c.earlier_count, first_onset=c.first_onset, last_onset=c.last_onset
            )

        repeats = RepeatEvidence(
            ref=refs.next(), detector_id=facts.detector_id, channel=facts.channel,
            window_start=facts.window_start, window_end=facts.window_end, source=facts.source,
            includes_shadow=facts.includes_shadow, same_detector=_count(facts.same_detector),
            same_level=_count(facts.same_level) if facts.same_level is not None else None,
            level_rule=facts.level_rule, no_level_reason=facts.no_level_reason,
            others_without_level=facts.others_without_level,
        )

    return EvidencePack(
        episode=episode, rule_hits=rule_hits, lstm=lstm, channel_windows=channel_windows,
        inventory=inventory, setpoints=setpoints, weather=weather, baseline_hypothesis=baseline,
        repeats=repeats,
    )
