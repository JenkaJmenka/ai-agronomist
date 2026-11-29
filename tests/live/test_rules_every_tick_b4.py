"""ADR-014 B4: live rules run on every tick, the LSTM gives a score only.

``STREAM_PROFILE.legacy_rules_behind_lstm`` is False since B4 converged
(2026-11-28); True is the legacy mode (rules only after an LSTM episode
starts). These tests build the profile both ways with ``dataclasses.replace``
so the flip in ``src/config.py`` changed no test.
The LSTM forward pass is patched to a fixed score; the rule pipeline is the
real one on real fixture rows (July clear-sky day, December stuck-humidity
file), with a scratch SQLite database.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import pytest_asyncio

from src.config import LIVE_ANOMALY_THRESHOLD, MOCK_SCADA_INTERVAL_SECONDS, SENSOR_NAMES
from src.live import scope_pipelines
from src.live.enrichment import EnrichmentRunner
from src.live.events import LiveReadingEvent
from src.live.scoring import LiveScorer
from src.models.scoring import STREAM_PROFILE
from tests.parity._golden_corpus import DEC_CSV, JULY_CSV, _climate_frame

RULES_EVERY_TICK = replace(STREAM_PROFILE, legacy_rules_behind_lstm=False)
LSTM_GATED = replace(STREAM_PROFILE, legacy_rules_behind_lstm=True)
HIGH_SCORE = LIVE_ANOMALY_THRESHOLD * 4.0  # an LSTM that would flag every tick today


class _Hub:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    async def publish(self, tenant_id: str, greenhouse_id: str, kind: str, event: Any) -> None:
        self.events.append((kind, event))

    def of(self, kind: str) -> list[Any]:
        return [e for k, e in self.events if k == kind]


class _Resolver:
    state = "ready"

    def __init__(self, detector: Any) -> None:
        self._detector = detector

    async def resolve(self) -> Any:
        return self._detector


@pytest_asyncio.fixture
async def scratch_db(tmp_path: Path):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from src.db.models import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'b4.db'}", poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    scope_pipelines.clear_scope_pipelines()
    with patch("src.db.session.AsyncSessionLocal", factory):
        yield
    scope_pipelines.clear_scope_pipelines()
    await engine.dispose()


async def _replay(frame, profile, tenant: str, *, ticks: int, score: float = HIGH_SCORE):
    """Feed ``ticks`` rows to a LiveScorer; returns (hub, scored events, spawn mock, ms/tick)."""
    hub = _Hub()
    detector = MagicMock()
    resolver = _Resolver(detector)
    enrichment = EnrichmentRunner(tenant_id=tenant, greenhouse_id="gh", hub=hub, resolver=resolver)
    spawn = MagicMock()
    enrichment.spawn = spawn  # the explain run needs a real model; count starts only
    evaluate = MagicMock(wraps=enrichment.evaluate_rules)
    enrichment.evaluate_rules = evaluate
    scorer = LiveScorer(
        tenant_id=tenant, greenhouse_id="gh", hub=hub, resolver=resolver,
        enrichment=enrichment, profile=profile,
    )
    rows = frame.iloc[:ticks]
    scored = []
    began = time.perf_counter()
    # Patch the globals of the class under test, not "src.live.scoring": another
    # test module may have re-imported that module, leaving a second copy.
    with patch.dict(
        LiveScorer.score.__globals__,
        {"forward_pass_sync": lambda *_a, **_k: (score, np.array([1.0, 0.0, 0.0, 0.0]))},
    ):
        for n, (ts, row) in enumerate(zip(rows["timestamp"], rows.loc[:, SENSOR_NAMES].to_numpy())):
            scored.append(
                await scorer.score(
                    LiveReadingEvent(
                        seq=f"{tenant}-{n}", timestamp=ts.to_pydatetime(), tenant_id=tenant,
                        greenhouse_id="gh",
                        channels={k: float(v) for k, v in zip(SENSOR_NAMES, row)},
                        sources={k: "b4" for k in SENSOR_NAMES},
                    )
                )
            )
    per_tick_ms = (time.perf_counter() - began) * 1000.0 / ticks
    await scorer.close()
    hub.evaluate = evaluate
    return hub, scored, spawn, per_tick_ms


@pytest.mark.asyncio
async def test_clean_window_no_event_but_lstm_score_still_published(scratch_db) -> None:
    """Rules on every tick: an LSTM score far above the old threshold alone makes no event."""
    hub, scored, spawn, per_tick_ms = await _replay(
        _climate_frame(JULY_CSV), RULES_EVERY_TICK, "b4-clean", ticks=80,
    )
    published = [e.anomaly_score for e in scored if e.anomaly_score is not None]
    assert len(published) == 80 - 19, "the score is a field of every warm reading"
    assert set(published) == {HIGH_SCORE}
    assert hub.of("anomaly") == [] and not spawn.called
    # The rules run on every tick for every scope: a tick must cost a small
    # share of the live interval. Generous bound, not a benchmark.
    assert per_tick_ms < 0.25 * MOCK_SCADA_INTERVAL_SECONDS * 1000.0, per_tick_ms


@pytest.mark.asyncio
async def test_stuck_freeze_is_one_event_not_one_per_tick(scratch_db) -> None:
    """A humidity freeze flags many consecutive ticks; the episode makes one event."""
    hub, scored, spawn, _ = await _replay(
        _climate_frame(DEC_CSV), RULES_EVERY_TICK, "b4-freeze", ticks=140,
    )
    anomalies = hub.of("anomaly")
    assert len(anomalies) == 1
    assert "humidity" in anomalies[0].affected_channels
    assert anomalies[0].score == HIGH_SCORE, "the LSTM score rides on the event as a field"
    assert spawn.call_count == 1, "explain starts once, with the episode"
    assert spawn.call_args.args[1] == anomalies[0].seq


@pytest.mark.asyncio
async def test_legacy_flag_keeps_the_lstm_gate(scratch_db) -> None:
    """legacy_rules_behind_lstm=True: today's behaviour, the LSTM score decides."""
    frame = _climate_frame(DEC_CSV)
    hub, _, spawn, _ = await _replay(frame, LSTM_GATED, "b4-legacy-hi", ticks=60)
    # Score above threshold from the first full window: one LSTM episode, one
    # explain run, and the rules were never run per tick.
    assert len(hub.of("anomaly")) == 1 and spawn.call_count == 1
    assert "reconstruction error" in hub.of("anomaly")[0].reasoning
    hub.evaluate.assert_not_called()

    # A freeze whose LSTM score stays under the threshold is invisible when the
    # rules sit behind the LSTM, and is the event above when they do not.
    low = LIVE_ANOMALY_THRESHOLD / 5.0
    hub_low, _, spawn_low, _ = await _replay(
        frame, LSTM_GATED, "b4-legacy-lo", ticks=140, score=low,
    )
    assert hub_low.of("anomaly") == [] and not spawn_low.called
    hub_new, _, _, _ = await _replay(
        frame, RULES_EVERY_TICK, "b4-new-lo", ticks=140, score=low,
    )
    assert len(hub_new.of("anomaly")) == 1


@pytest.mark.asyncio
async def test_rules_only_decision_equals_full_run_without_the_lstm(scratch_db) -> None:
    """``run_rules`` is the full pipeline's rule decision: same verdict, label, votes.

    The full run is made LSTM-blind (``lstm_flag`` False) so ``is_anomaly`` is the
    rule decision, on the golden windows (clean, spike, noise, level shift, OOB,
    stuck, night light, heat excursion).
    """
    from src.api.services import comprehensive_pipeline as cp
    from src.api.services.detector_cache import get_cached_detector
    from src.db.session import AsyncSessionLocal
    from src.models.data_utils import SENSOR_RANGES, normalize_data
    from tests.parity._golden_corpus import CHECKPOINT, build_corpus

    detector = get_cached_detector(str(CHECKPOINT))
    seen = {}
    with patch.object(cp, "lstm_flag", lambda *_a, **_k: False):
        async with AsyncSessionLocal() as session:
            for case in build_corpus():
                sequence = normalize_data(
                    case.window_array.astype(np.float32), SENSOR_RANGES
                ).tolist()
                kwargs = dict(
                    customer_id=f"b4-eq-{case.case_id}", sequence=sequence, db=session,
                    greenhouse_id="gh", sequence_timestamp=case.window_end.isoformat(),
                )
                full = await cp.ComprehensiveInferencePipeline(
                    detector=detector, profile=cp.PIPELINE_PROFILE
                ).run(**kwargs)
                lean = await cp.ComprehensiveInferencePipeline(
                    detector=detector, profile=cp.PIPELINE_PROFILE
                ).run_rules(**{**kwargs, "customer_id": f"b4-eq2-{case.case_id}"})
                votes = lambda r: sorted(  # noqa: E731
                    k for k in r["detector_scores"] if k in cp._RULE_VOTE_PROFILES
                )
                assert (lean["is_anomaly"], lean["fault_type"], votes(lean)) == (
                    full["is_anomaly"], full["fault_type"], votes(full),
                ), case.case_id
                assert lean["incident_id"] is None
                seen[case.case_id] = lean["is_anomaly"]
    assert not seen["clean_day"] and seen["stuck"] and seen["oob"] and seen["spike"]
