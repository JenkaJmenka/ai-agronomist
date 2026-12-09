"""F1 evidence builder (ADR-018 §4.1, §4.3, §11 F1-b).

Reads one persisted ``AnomalyEpisodeRecord`` and its site context and fills an
``EvidencePack``. Nothing else leaves: no raw series, no tenant or greenhouse id,
no file name, no free text. Every query filters ``tenant_id`` and
``greenhouse_id``. The inventory is read only through ``list_site_channels``
(ADR-026 §6). No DB writes.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import (
    BaselineHypothesis,
    ChannelWindow,
    EpisodeEvidence,
    EvidencePack,
    Inventory,
    InventoryItem,
    LstmEvidence,
    RuleHit,
    Setpoint,
    WindowStats,
)
from src.api.services.site_inventory import list_site_channels
from src.db.models import AnomalyEpisodeRecord, Incident, OperationalConfig, RawReading
from src.models.cold_run_detector import is_exogenous_weather_column

BASELINE_CAP = dt.timedelta(hours=24)
MAX_EVIDENCE_STRING = 300
_HYPOTHESIS_TEXT_KEYS = ("reasoning", "pattern_explanation")


class EpisodeNotFound(LookupError):
    """No episode with this id for this tenant and greenhouse."""


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _stats(points: list[tuple[dt.datetime, float]]) -> WindowStats:
    n = len(points)
    if n == 0:
        return WindowStats(count=0)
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
        slope_per_hour=slope, count=n,
    )


def _window(
    rows: list[tuple[dt.datetime, dict[str, Any]]], channel: str, lo: dt.datetime, hi: dt.datetime
) -> WindowStats:
    pts: list[tuple[dt.datetime, float]] = []
    for ts, data in rows:
        if lo <= ts <= hi:
            v = _num(data.get(channel))
            if v is not None:
                pts.append((ts, v))
    return _stats(pts)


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


def _band(raw: Any) -> tuple[float | None, float | None]:
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        return _num(raw[0]), _num(raw[1])
    return None, None


def _is_day(cfg: dict[str, Any], onset: dt.datetime) -> bool:
    win = cfg.get("day_window")
    if isinstance(win, dict) and isinstance(win.get("start_hour"), int) and isinstance(win.get("end_hour"), int):
        s, e, h = win["start_hour"], win["end_hour"], onset.hour
        return s <= h < e if s < e else (h >= s or h < e)
    return True


def _evidence_strings(details: Any) -> list[str]:
    if not isinstance(details, dict):
        return []
    out: list[str] = []
    ev = details.get("evidence")
    if isinstance(ev, list):
        out += [s for s in ev if isinstance(s, str) and s.strip()]
    elif isinstance(ev, str) and ev.strip():
        out.append(ev)
    for key in _HYPOTHESIS_TEXT_KEYS:
        v = details.get(key)
        if isinstance(v, str) and v.strip():
            out.append(v)
    return [s.strip()[:MAX_EVIDENCE_STRING] for s in out]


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
    end = _utc(rec.end_ts) if rec.end_ts is not None else onset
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
    hit_channel = ",".join(channels)
    rule_hits = [
        RuleHit.model_construct(
            ref=refs.next(), detector_id=d, rule_id=rec.fault_type or d, channel=hit_channel,
            hit_count=None, first_offset_min=None, last_offset_min=None,
            reasoning=f"Detector {d} contributed to this episode",
        )
        for d in detectors[:cap]
    ]

    lstm = LstmEvidence(
        ref=refs.next(), peak_score=rec.peak_score,
        skip_reason="no_model" if rec.peak_score is None else None,
    )

    site_rows = await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    inv_items = [
        InventoryItem(
            ref=refs.next(), channel_key=c.channel_key, role=c.role, quantity=c.quantity,
            unit=c.unit, location=c.location, status=c.status,
        )
        for c in site_rows
    ]
    inventory = Inventory(items=inv_items)
    measured = [c.channel_key for c in site_rows if c.status == "measured"]
    unit_of = {c.channel_key: c.unit for c in site_rows}

    # Raw readings for baseline + episode, one tenant/greenhouse-scoped query.
    base_len = min(span, BASELINE_CAP)
    base_lo = onset - base_len
    reading_rows: list[tuple[dt.datetime, dict[str, Any]]] = []
    if measured:
        res = await db.execute(
            select(RawReading.timestamp, RawReading.data)
            .where(
                RawReading.tenant_id == tenant_id,
                RawReading.greenhouse_id == greenhouse_id,
                RawReading.timestamp >= base_lo,
                RawReading.timestamp <= end,
            )
            .order_by(RawReading.timestamp)
        )
        reading_rows = [(_utc(t), d) for t, d in res.all() if isinstance(d, dict)]

    def windows(chans: list[str]) -> list[ChannelWindow]:
        out = []
        for ch in chans[:cap]:
            out.append(
                ChannelWindow(
                    ref=refs.next(), channel=ch,
                    baseline=_window(reading_rows, ch, base_lo, onset - dt.timedelta(microseconds=1))
                    if base_len > dt.timedelta(0) else WindowStats(count=0),
                    episode=_window(reading_rows, ch, onset, end),
                )
            )
        return out

    plain = [c for c in measured if not is_exogenous_weather_column(c)]
    channel_windows = windows(_ordered(channels, plain))
    weather = windows([c for c in measured if is_exogenous_weather_column(c)])

    setpoints: list[Setpoint] = []
    cfg = await _load_setpoints(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    sp_cfg = cfg.get("setpoints") if cfg else None
    if isinstance(sp_cfg, dict):
        day = _is_day(cfg, onset)
        for ch in _ordered(channels, sorted(sp_cfg))[:cap]:
            periods = sp_cfg.get(ch)
            if not isinstance(periods, dict):
                continue
            lo, hi = _band(periods.get("day" if day else "night") or periods.get("day"))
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
            evidence=_evidence_strings(inc.root_cause_details)[:cap],
        )

    return EvidencePack(
        episode=episode, rule_hits=rule_hits, lstm=lstm, channel_windows=channel_windows,
        inventory=inventory, setpoints=setpoints, weather=weather, baseline_hypothesis=baseline,
    )
