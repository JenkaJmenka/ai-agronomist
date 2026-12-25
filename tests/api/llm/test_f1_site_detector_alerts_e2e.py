"""F1 explains site-detector alerts end to end (ADR-056 §2, D1-D7; task SDX-3).

Real path, nothing in it patched: a trigger (``run_timer_once`` or the sync
upload ``run_cold_run_upload``) -> ``run_site_detectors`` -> ``write_alert_rows``
-> ``enqueue_explanations`` -> ``handle_llm_explain`` -> ``build_f1_evidence``
-> ``LlmGateway`` (egress guard) -> ``validate_f1``.

Replaced only: the database (a SQLite file per test; the timer's
``AsyncSessionLocal`` points at it), the broker publish (captures messages),
the provider (``RecordingProvider`` of ``tests/fixtures/llm/f1_harness.py``,
answering from the pack it receives), ``registered_detectors`` of the runner
(one fake detector carrying a registered id), the alerting switch and env vars.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import pandas as pd
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services import site_detection_runner as runner_mod
from src.api.services import site_detection_timer as timer_mod
from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.llm import explain_enqueue
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse
from src.api.services.site_detector_store import upsert_detector_state
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    EpisodeExplanation,
    RawReading,
    SiteChannel,
    SiteDetectorEpisode,
)
from src.models.site_detection.contracts import Bound, Episode, Inactive
from src.mq.schemas import LlmExplainMessage
from src.mq.topology import LLM_EXPLAIN_QUEUE
from src.vendors.csv_adapter import CSVAdapter
from src.workers import llm_explain_consumer
from src.workers.llm_explain_consumer import handle_llm_explain
from tests._rolling_z_alert_list import every_scored_column_alerts
from tests.api._site_detection_helpers import FIXTURE_A
from tests.api._site_detection_helpers import GH_ID as UPLOAD_GH
from tests.api._site_detection_helpers import TENANT as UPLOAD_TENANT
from tests.api._site_detection_helpers import _mock_detector
from tests.fixtures.llm.f1_harness import GH, TENANT, RecordingProvider, llm_env, make_factory

UTC = dt.timezone.utc
AIR, CANOPY = "air_temperature", "canopy_temperature"
PAIR_ID, STUCK_ID = "pair_air_canopy", "stuck_tolerant"

# Timer scenario: readings every 10 min over 18 h; the episode at +8 h..+10 h,
# so the 6 h before it and the episode window both have readings.
T0 = dt.datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
READ_MINUTES = 18 * 60
EP_ONSET = T0 + dt.timedelta(hours=8)
EP_END = EP_ONSET + dt.timedelta(hours=2)
TIMER_NOW = T0 + dt.timedelta(days=1)  # every reading inside the timer's 7-day window

PAIR_REASONING = "two readings differ, the check cannot say which probe is wrong"
NIGHT_NOTE = "false episodes at night"


# --------------------------------------------------------------------------- #
# doubles: the fake detector and the pack-aware provider
# --------------------------------------------------------------------------- #


class _SiteDetector:
    """Fake site detector carrying a registered id.

    ``plan`` makes one ``Bound`` (key ``binding_key``) over the measured
    ``site_channels`` rows that ``choose`` picks from the inventory it is
    given; with none it is ``Inactive``. ``detect`` returns one episode at
    ``onset``..``end`` when the run frame covers ``onset``, else nothing.
    """

    lookback_hours = 6.0
    binding_key = "probe"

    def __init__(
        self, detector_id: str, choose: Callable[[list[str]], tuple[str, ...]],
        onset: dt.datetime, end: dt.datetime,
    ) -> None:
        self.detector_id = detector_id
        self.choose = choose
        self.onset = onset
        self.end = end
        self.bound_channels: list[tuple[str, ...]] = []
        self.detect_calls = 0

    def plan(self, bindings: list[Any]) -> list[Any]:
        measured = [b.channel_key for b in bindings if b.status == "measured"]
        channels = self.choose(measured)
        if channels and all(c in measured for c in channels):
            self.bound_channels.append(channels)
            return [Bound(self.binding_key, channels)]
        return [Inactive(self.binding_key, "missing: bound channel")]

    def calibrate(self, bound: Bound, frames: Any) -> dict[str, Any]:  # pragma: no cover - params are kept
        return {"fake": 1}

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Any) -> list[Episode]:
        self.detect_calls += 1
        onset = pd.Timestamp(self.onset)
        if len(frame) == 0 or not (frame.index.min() <= onset <= frame.index.max()):
            return []
        return [
            Episode(
                channel=bound.channels[0],
                channels=tuple(bound.channels),
                onset=onset,
                detected=onset,
                end=pd.Timestamp(self.end),
                ongoing=False,
                evidence={"n": 1},
            )
        ]


def _payload_refs(pack: dict[str, Any]) -> dict[str, Any]:
    windows = pack.get("channel_windows") or []
    with_data = [w["ref"] for w in windows if (w.get("episode") or {}).get("count", 0) > 0]
    return {
        "episode": pack["episode"]["ref"],
        "rule_hits": [h["ref"] for h in pack.get("rule_hits") or []],
        "windows_with_data": with_data,
    }


def _answer(
    *, code: str = "sensor_fault", confidence: str = "low", likely_confidence: str | None = None,
    supports: Callable[[dict[str, Any]], list[str]],
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """An answer built from the received pack (refs depend on the inventory order)."""

    def build(pack: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "explained",
            "likely_cause": {"code": code, "label": "Two probes disagree",
                             "confidence": likely_confidence or confidence},
            "hypotheses": [{"code": code, "label": "Two probes disagree", "confidence": confidence,
                            "supports": supports(_payload_refs(pack)), "contradicts": []}],
            "missing_data": [],
            "checks": [{"step": "Compare both probes with a handheld reading", "kind": "compare"}],
            "unknown_reason": None,
        }

    return build


def _cite_first_window_with_data(refs: dict[str, Any]) -> list[str]:
    assert refs["windows_with_data"], "the pack must hold a channel window with readings"
    return [refs["windows_with_data"][0]]


def _cite_only_detector(refs: dict[str, Any]) -> list[str]:
    return [refs["episode"], *refs["rule_hits"]]


class _PackProvider(RecordingProvider):
    """RecordingProvider whose answer is built from the payload it receives."""

    def __init__(self, build: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        super().__init__(answer="")
        self._build = build
        self.cited: list[list[str]] = []

    async def complete(self, req: LlmRequest) -> LlmResponse:
        answer = self._build(json.loads(req.payload_json))
        self.cited.append([r for h in answer["hypotheses"] for r in h["supports"]])
        self.answer = json.dumps(answer)
        return await super().complete(req)


# --------------------------------------------------------------------------- #
# fixtures and helpers
# --------------------------------------------------------------------------- #


async def _nosleep(_: float) -> None:
    return None


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    llm_env(monkeypatch)
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "true")
    monkeypatch.setenv("SITE_INVENTORY_ENABLED", "true")
    monkeypatch.setenv("LLM_EXPLAIN_MAX_PER_UPLOAD", "100")


@pytest_asyncio.fixture
async def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine, fac = await make_factory(tmp_path / "sdx3.db")
    monkeypatch.setattr(timer_mod, "AsyncSessionLocal", fac)
    yield fac
    await engine.dispose()


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, LlmExplainMessage]]:
    """Every message the enqueue (and the consumer's settle re-publish) would send."""
    out: list[tuple[str, LlmExplainMessage]] = []

    async def capture(routing_key: str, payload: LlmExplainMessage, *, attempt: int = 0) -> None:
        out.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", capture)
    monkeypatch.setattr(llm_explain_consumer, "publish_json", capture)
    return out


def _use_detector(monkeypatch: pytest.MonkeyPatch, detector: _SiteDetector, *, alerting: bool = True) -> None:
    monkeypatch.setattr(runner_mod, "registered_detectors", lambda: [detector])
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, detector.detector_id, alerting)


async def _seed_binding(
    fac: async_sessionmaker[AsyncSession], *, tenant: str, gh: str, detector: _SiteDetector,
    channels: tuple[str, ...] = (),
) -> None:
    """An ``alerting`` binding with params, used clean weeks and a budget it meets."""
    week_counts = {
        (dt.datetime(2026, 9, 7, tzinfo=UTC) + i * dt.timedelta(days=7)).isoformat(): 0 for i in range(8)
    }
    async with fac() as db:
        await upsert_detector_state(
            db, tenant_id=tenant, greenhouse_id=gh, detector_id=detector.detector_id,
            binding_key=detector.binding_key, state="alerting", reason=None, channels=list(channels),
            params={"fake": 1},
            budget={"median": 0.0, "p90": 0.0, "max": 0.0, "weeks": 8, "week_counts": week_counts},
            calibrated_from=dt.datetime(2026, 9, 7, tzinfo=UTC),
            calibrated_to=dt.datetime(2026, 11, 2, tzinfo=UTC),
            clean_weeks_used=8,
        )
        await db.commit()


async def _seed_timer_site(
    fac: async_sessionmaker[AsyncSession], detector: _SiteDetector, channels: tuple[str, ...]
) -> None:
    rows: list[Any] = [
        SiteChannel(tenant_id=TENANT, greenhouse_id=GH, channel_key=c, status="measured", role="indoor_sensor",
                    quantity=c, unit="C")
        for c in channels
    ]
    rows += [
        RawReading(
            tenant_id=TENANT, greenhouse_id=GH, timestamp=T0 + dt.timedelta(minutes=m), source="csv",
            data={c: round(20.0 + 2 * i + 0.5 * ((m // 10) % 3), 3) for i, c in enumerate(channels)},
        )
        for m in range(0, READ_MINUTES + 1, 10)
    ]
    async with fac() as db:
        db.add_all(rows)
        await db.commit()
    await _seed_binding(fac, tenant=TENANT, gh=GH, detector=detector, channels=channels)


async def _drain(
    fac: async_sessionmaker[AsyncSession], published: list[tuple[str, LlmExplainMessage]], provider: RecordingProvider
) -> None:
    """Run the consumer once for every captured ``llm.explain`` message."""
    gateway = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    for _, msg in [p for p in published if p[0] == LLM_EXPLAIN_QUEUE]:
        async with fac() as db:
            await handle_llm_explain(msg, db, gateway=gateway)


async def _site_alert_rows(fac: async_sessionmaker[AsyncSession], tenant: str, gh: str,
                           detector_id: str) -> list[AnomalyEpisodeRecord]:
    async with fac() as db:
        return list((await db.execute(
            select(AnomalyEpisodeRecord).where(
                AnomalyEpisodeRecord.tenant_id == tenant,
                AnomalyEpisodeRecord.greenhouse_id == gh,
                AnomalyEpisodeRecord.detector == detector_id,
            )
        )).scalars().all())


async def _explanations(fac: async_sessionmaker[AsyncSession]) -> list[EpisodeExplanation]:
    async with fac() as db:
        return list((await db.execute(select(EpisodeExplanation))).scalars().all())


async def _run_timer_pair(
    fac: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    published: list[tuple[str, LlmExplainMessage]],
    provider: RecordingProvider,
    *,
    alerting: bool = True,
) -> _SiteDetector:
    detector = _SiteDetector(PAIR_ID, lambda _measured: (AIR, CANOPY), EP_ONSET, EP_END)
    _use_detector(monkeypatch, detector, alerting=alerting)
    await _seed_timer_site(fac, detector, (AIR, CANOPY))
    assert await timer_mod.run_timer_once(TIMER_NOW) == 1, "the timer must run the seeded scope"
    assert detector.bound_channels == [(AIR, CANOPY)], "the plan must bind both measured channels"
    assert detector.detect_calls >= 1, "the runner never reached the fake detector"
    await _drain(fac, published, provider)
    return detector


async def _single_outcome(
    fac: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    published: list[tuple[str, LlmExplainMessage]],
    provider: _PackProvider,
) -> EpisodeExplanation:
    await _run_timer_pair(fac, monkeypatch, published, provider)
    (alert,) = await _site_alert_rows(fac, TENANT, GH, PAIR_ID)
    assert [(q, m.episode_id, m.reason) for q, m in published] == [(LLM_EXPLAIN_QUEUE, alert.id, "live")]
    assert provider.calls == 1
    (row,) = await _explanations(fac)
    assert row.episode_id == alert.id
    return row


# --------------------------------------------------------------------------- #
# timer, pair_air_canopy
# --------------------------------------------------------------------------- #


async def test_timer_pair_alert_is_explained_once_with_low_confidence(factory, monkeypatch, published):
    provider = _PackProvider(_answer(supports=_cite_first_window_with_data))
    await _run_timer_pair(factory, monkeypatch, published, provider)

    (alert,) = await _site_alert_rows(factory, TENANT, GH, PAIR_ID)
    assert alert.path == "live"
    assert sorted(alert.channels) == sorted([AIR, CANOPY])
    assert [(q, m.episode_id, m.reason) for q, m in published] == [(LLM_EXPLAIN_QUEUE, alert.id, "live")]
    assert provider.calls == 1

    (row,) = await _explanations(factory)
    assert row.episode_id == alert.id
    assert row.status == "explained", row.unknown_reason
    assert row.likely_cause_code == "sensor_fault"

    pack = json.loads(provider.payloads[0])
    assert pack["episode"]["detector_ids"] == [PAIR_ID]
    (hit,) = pack["rule_hits"]
    assert hit["detector_id"] == PAIR_ID
    assert PAIR_REASONING in hit["reasoning"]
    assert NIGHT_NOTE in hit["reasoning"]
    # The cited ref really is a channel window with readings in the episode window.
    windows = {w["ref"]: w for w in pack["channel_windows"]}
    (cited,) = provider.cited[0]
    assert cited in windows and windows[cited]["episode"]["count"] > 0
    assert windows[cited]["baseline"]["count"] > 0


async def test_pair_alert_medium_confidence_answer_stored_unknown(factory, monkeypatch, published):
    provider = _PackProvider(_answer(likely_confidence="medium", supports=_cite_first_window_with_data))
    row = await _single_outcome(factory, monkeypatch, published, provider)
    assert row.status == "unknown"
    assert row.unknown_reason == "ungrounded_output:site_confidence_above_low"


async def test_pair_alert_equipment_answer_stored_unknown(factory, monkeypatch, published):
    provider = _PackProvider(_answer(code="ventilation_failure", supports=_cite_first_window_with_data))
    row = await _single_outcome(factory, monkeypatch, published, provider)
    assert row.status == "unknown"
    assert row.unknown_reason == "ungrounded_output:pair_equipment_claim"


async def test_pair_alert_answer_citing_only_the_detector_stored_unknown(factory, monkeypatch, published):
    provider = _PackProvider(_answer(supports=_cite_only_detector))
    row = await _single_outcome(factory, monkeypatch, published, provider)
    assert provider.cited[0], "the answer must cite the episode and rule-hit refs"
    assert row.status == "unknown"
    assert row.unknown_reason == "ungrounded_output:site_thin_evidence"


async def test_shadow_site_episode_never_reaches_provider(factory, monkeypatch, published):
    provider = _PackProvider(_answer(supports=_cite_first_window_with_data))
    await _run_timer_pair(factory, monkeypatch, published, provider, alerting=False)

    async with factory() as db:
        site_eps = list((await db.execute(select(SiteDetectorEpisode))).scalars().all())
    assert [(e.detector_id, e.mode) for e in site_eps] == [(PAIR_ID, "shadow")]
    assert site_eps[0].anomaly_episode_id is None
    async with factory() as db:
        assert list((await db.execute(select(AnomalyEpisodeRecord))).scalars().all()) == []
    assert await _explanations(factory) == []
    assert published == []
    assert provider.calls == 0


async def test_llm_disabled_alert_gets_no_row(factory, monkeypatch, published):
    monkeypatch.setenv("LLM_ENABLED", "false")
    provider = _PackProvider(_answer(supports=_cite_first_window_with_data))
    await _run_timer_pair(factory, monkeypatch, published, provider)

    (alert,) = await _site_alert_rows(factory, TENANT, GH, PAIR_ID)
    assert alert.detector == PAIR_ID
    assert await _explanations(factory) == []
    assert published == []
    assert provider.calls == 0


async def test_payload_carries_no_tenant_or_greenhouse_id(factory, monkeypatch, published):
    provider = _PackProvider(_answer(supports=_cite_first_window_with_data))
    await _run_timer_pair(factory, monkeypatch, published, provider)
    assert provider.calls == 1 and provider.payloads, "no payload was recorded"
    for payload in provider.payloads:
        assert json.loads(payload)["episode"]["detector_ids"] == [PAIR_ID]
        assert TENANT not in payload
        assert GH not in payload
    assert len(provider.requests) == provider.calls
    for req in provider.requests:
        assert isinstance(req.system, str) and req.system, "the request carries no system text"
        assert TENANT not in req.system
        assert GH not in req.system


# --------------------------------------------------------------------------- #
# sync upload, stuck_tolerant
# --------------------------------------------------------------------------- #

# FIXTURE_A spans 2026-12-14..2026-12-26; its exact-rule stuck faults are on
# humidity, so the fake stuck alert sits on another measured channel.
UPLOAD_ONSET = dt.datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
UPLOAD_END = UPLOAD_ONSET + dt.timedelta(hours=3)


def _non_humidity_temperature(measured: list[str]) -> tuple[str, ...]:
    """One measured temperature channel the upload's inventory refresh stored, never humidity."""
    keys = sorted(k for k in measured if "humid" not in k and "temp" in k)
    return (keys[0],) if keys else ()


@pytest_asyncio.fixture
async def upload_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """In-memory SQLite on one shared connection (``StaticPool``).

    The upload gathers two queries on one session after each chunk commit; a
    ``NullPool`` session would open a new connection under them, which
    SQLAlchemy refuses. The upload tests use this pool for the same reason
    (``tests/api/test_site_detection_triggers.py`` ``factory``).
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


async def test_upload_stuck_alert_offered_with_upload_episodes(upload_factory, monkeypatch, published):
    factory = upload_factory
    detector = _SiteDetector(STUCK_ID, _non_humidity_temperature, UPLOAD_ONSET, UPLOAD_END)
    _use_detector(monkeypatch, detector)
    await _seed_binding(factory, tenant=UPLOAD_TENANT, gh=UPLOAD_GH, detector=detector)

    adapter = CSVAdapter({"filepath": str(FIXTURE_A)})
    adapter.connect()
    # T-ST-3: fixture A's exact-rule episodes are rolling z off the air
    # columns, so the upload runs on the path before the allow-list.
    async with factory() as db:
        with every_scored_column_alerts():
            response, _ = await run_cold_run_upload(
                tmp_path=str(FIXTURE_A), adapter=adapter, detector=_mock_detector(),
                tenant_id=UPLOAD_TENANT, greenhouse_id=UPLOAD_GH, chunk_size=500, persist_db=db,
            )
    assert response.data_persisted is True
    assert len(detector.bound_channels) == 1, f"the plan bound no channel: {detector.bound_channels}"
    (channel,) = detector.bound_channels[0]

    (alert,) = await _site_alert_rows(factory, UPLOAD_TENANT, UPLOAD_GH, STUCK_ID)
    assert alert.path == "upload" and alert.channel == channel
    # The upload's own offered episodes are the rows persist_upload_episodes
    # returns. That writer skips stuck_fault (persist_stuck_fault_episodes owns
    # it) and lstm (score only since ADR-014 B9): its _UPLOAD_SKIP_DETECTORS in
    # src/api/services/anomaly_episode_writer.py. Today _mock_detector() scores
    # below the threshold, so the run writes no lstm row (ADR-061 D3).
    async with factory() as db:
        own_ids = set((await db.execute(
            select(AnomalyEpisodeRecord.id).where(
                AnomalyEpisodeRecord.tenant_id == UPLOAD_TENANT,
                AnomalyEpisodeRecord.greenhouse_id == UPLOAD_GH,
                AnomalyEpisodeRecord.detector.not_in([STUCK_ID, "stuck_fault", "lstm"]),
            )
        )).scalars().all())
    assert own_ids, "FIXTURE_A must produce exact-rule episodes of its own"
    assert alert.id not in own_ids
    expected = own_ids | {alert.id}

    msgs = [(q, m.episode_id, m.reason) for q, m in published]
    assert all(q == LLM_EXPLAIN_QUEUE and r == "upload" for q, _, r in msgs), msgs
    assert sorted(i for _, i, _ in msgs) == sorted(expected), "each episode exactly one message"
    # ADR-056 D2: one enqueue call, the upload's own episodes first, then the alert.
    assert msgs[-1][1] == alert.id

    rows = await _explanations(factory)
    assert sorted(r.episode_id for r in rows) == sorted(expected), "each episode exactly one row"
    assert {r.status for r in rows} == {"pending"}
