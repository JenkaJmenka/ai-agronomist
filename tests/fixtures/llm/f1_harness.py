"""Shared harness for the F1-d end-to-end tests (ADR-018 §4, §5, §7.3, §11).

Every run goes through the real F1 path: a persisted ``anomaly_episodes`` row ->
``enqueue_explanations`` (pending row + one ``LlmExplainMessage``) ->
``handle_llm_explain`` -> ``build_f1_evidence`` -> ``LlmGateway`` (egress guard)
-> a fake ``LlmProvider`` that records every payload it receives. Only the broker
publish is replaced (it captures the message); there is no network.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.services.llm import explain_enqueue
from src.api.services.llm.explain_enqueue import enqueue_explanations
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    EpisodeExplanation,
    Incident,
    RawReading,
    SiteChannel,
)
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE
from src.workers.llm_explain_consumer import handle_llm_explain

TENANT = "tenant_acme_77"
GH = "gh_north_42"
EPISODE_ID = "ep-f1d-1"
ONSET = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
END = ONSET + dt.timedelta(hours=2)
MAX_SERIES_LEN = 8  # pinned in env by llm_env(), so packs do not depend on the host

# Text the fake provider answers with. ev1 is always the episode item.
GROUNDED_ANSWER = json.dumps({
    "status": "explained",
    "likely_cause": {"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "low"},
    "hypotheses": [{"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "low",
                    "supports": ["ev1"], "contradicts": []}],
    "missing_data": [], "checks": [{"step": "Compare air temperature with a handheld reading", "kind": "compare"}],
    "unknown_reason": None,
})


def llm_env(monkeypatch) -> None:
    """LLM on (enqueue reads it from env) and the series cap pinned."""
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(MAX_SERIES_LEN))
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "20")
    monkeypatch.setenv("LLM_DAILY_CALLS_PER_TENANT", "200")


class RecordingProvider:
    """Fake LlmProvider: records every payload and request, answers with fixed text."""

    name = "anthropic"

    def __init__(self, answer: str = GROUNDED_ANSWER) -> None:
        self.answer = answer
        self.payloads: list[str] = []
        self.requests: list[LlmRequest] = []

    @property
    def calls(self) -> int:
        return len(self.payloads)

    async def complete(self, req: LlmRequest) -> LlmResponse:
        self.requests.append(req)
        self.payloads.append(req.payload_json)
        return LlmResponse(
            parsed=None, raw_text=self.answer, provider="anthropic", model="fake-model",
            input_tokens=10, output_tokens=5, latency_ms=3, finish_reason="end_turn",
        )


async def _nosleep(_: float) -> None:
    return None


async def make_factory(db_path: Path) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)


def episode(**kw: Any) -> AnomalyEpisodeRecord:
    base: dict[str, Any] = dict(
        id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, channel="air_temp", detector="statistical",
        fault_type="band_breach", onset_ts=ONSET, end_ts=END, detected_ts=ONSET, severity="warning",
        is_ongoing=False, path="upload", channels=["air_temp"], detectors=["statistical"], peak_score=0.8,
    )
    base.update(kw)
    return AnomalyEpisodeRecord(**base)


def chan(key: str, status: str = "measured", **kw: Any) -> SiteChannel:
    return SiteChannel(
        tenant_id=TENANT, greenhouse_id=GH, channel_key=key, status=status,
        role=kw.pop("role", "unclassified"), **kw,
    )


def readings(channels: list[str], *, start: dt.datetime = ONSET - dt.timedelta(hours=2),
             minutes: int = 240, step: int = 10) -> list[RawReading]:
    """Deterministic readings: channel i rises 1 unit/hour from 20 + i."""
    return [
        RawReading(
            tenant_id=TENANT, greenhouse_id=GH, timestamp=start + dt.timedelta(minutes=m),
            data={c: round(20.0 + i + m / 60.0, 4) for i, c in enumerate(channels)},
        )
        for m in range(0, minutes + 1, step)
    ]


def incident(detected: dt.datetime, *, root_cause: str = "ventilation_failure",
             details: dict[str, Any] | None = None, **kw: Any) -> Incident:
    dim = getattr(Incident.embedding.type, "dim", None) or 1
    return Incident(
        id=kw.pop("id", "inc-f1d-1"), tenant_id=TENANT, greenhouse_id=GH, detected_at=detected,
        sequence=[[1.0]], sequence_length=1, anomaly_score=0.9, embedding=[0.0] * dim,
        embedding_uncertainty=0.1, root_cause=root_cause, root_cause_confidence=0.7,
        root_cause_details=details if details is not None else {
            "reasoning": "Vents closed while temperature rose"},
        notes=kw.pop("notes", None),
    )


async def seed(factory: async_sessionmaker[AsyncSession], *rows: Any) -> None:
    async with factory() as db:
        db.add_all(rows)
        await db.commit()


async def run_pipeline(
    factory: async_sessionmaker[AsyncSession],
    monkeypatch,
    provider: RecordingProvider,
    *,
    episode_id: str = EPISODE_ID,
    reason: str = "upload",
) -> EpisodeExplanation:
    """enqueue -> captured message -> consumer -> stored row (read in a fresh session)."""
    published: list[tuple[str, LlmExplainMessage]] = []

    async def capture(routing_key: str, payload: LlmExplainMessage, *, attempt: int = 0) -> None:
        published.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", capture)
    async with factory() as db:
        await enqueue_explanations(
            db, tenant_id=TENANT, greenhouse_id=GH, episode_ids=[episode_id], reason=reason,
        )
    assert [(q, m.episode_id) for q, m in published] == [(LLM_EXPLAIN_QUEUE, episode_id)], (
        "enqueue_explanations must publish exactly one llm.explain message"
    )
    async with factory() as db:
        pending = (await db.execute(
            select(EpisodeExplanation.status).where(EpisodeExplanation.episode_id == episode_id)
        )).scalar_one()
    assert pending == "pending"

    gateway = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    async with factory() as db:
        await handle_llm_explain(published[0][1], db, gateway=gateway)
    async with factory() as db:
        return (await db.execute(
            select(EpisodeExplanation).where(EpisodeExplanation.episode_id == episode_id)
        )).scalar_one()
