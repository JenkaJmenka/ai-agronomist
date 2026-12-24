"""Comprehensive tests for LiveScorer and attribution (UNVERIFIED code).

These modules had ZERO tests prior — treat as potentially buggy.
Tests marked with @pytest.mark.xfail(reason="BUG: ...", strict=True) document
confirmed bugs without modifying implementation.

Coverage themes:
- Warmup gating incl. never-seen channel
- Forward-fill of missing channels
- Score attached and finite
- Rule-driven episodes: re-emit after LIVE_ANOMALY_REEMIT_SECONDS, end after
  RULE_EPISODE_QUIET_TICKS clean verdicts, re-cross
- Detector resolution failure -> baseline fallback (no crash)
- Enrichment: success path, exception swallowed, close() cancels in-flight
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Callable, Iterable, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis

from src.config import (
    LIVE_ANOMALY_REEMIT_SECONDS,
    LIVE_ANOMALY_THRESHOLD,
    RULE_EPISODE_QUIET_TICKS,
    SEQ_LEN,
)
from src.live.attribution import (
    CHANNEL_ORDER,
    _AFFECTED_CONTRIBUTION_FLOOR,
    compute_channel_attribution,
    forward_pass_sync,
)
from src.live.enrichment import RuleDecision
from src.live.events import LiveAnomalyEvent, LiveReadingEvent
from src.live.hub import LiveHub
from src.live.scoring import LiveScorer
from src.models.scoring import STREAM_PROFILE

from tests.live.conftest import GREENHOUSE, NOW, TENANT, _safe_redis_close, make_reading


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def redis_client() -> FakeRedis:
    client = FakeRedis()
    yield client
    await _safe_redis_close(client)


@pytest_asyncio.fixture
async def hub(redis_client: FakeRedis) -> LiveHub:
    return LiveHub(redis_client=redis_client, block_ms=100)


@pytest_asyncio.fixture
async def scorer(hub: LiveHub) -> AsyncIterator[LiveScorer]:
    # Closed at teardown: on STREAM_PROFILE a resolved detector and four
    # channels reach the real EnrichmentRunner.spawn (ADR-018).
    live_scorer = LiveScorer(
        tenant_id=TENANT,
        greenhouse_id=GREENHOUSE,
        hub=hub,
        threshold=0.5,
    )
    yield live_scorer
    await live_scorer.close()


@pytest_asyncio.fixture
async def close_scorers() -> AsyncIterator[Callable[[LiveScorer], LiveScorer]]:
    """Register an inline scorer; every registered scorer is closed at teardown.

    Teardown runs when an assertion fails too, so no enrichment task is left
    pending on the test's loop (ADR-018).
    """
    scorers: list[LiveScorer] = []

    def register(live_scorer: LiveScorer) -> LiveScorer:
        scorers.append(live_scorer)
        return live_scorer

    yield register
    for live_scorer in scorers:
        await live_scorer.close()


def _decision(is_anomaly: bool) -> RuleDecision:
    """A rule verdict with plain values."""
    return RuleDecision(
        is_anomaly=is_anomaly,
        fault_type="sensor_stuck" if is_anomaly else None,
        affected_sensors=("temperature",) if is_anomaly else (),
        detectors=("stuck",) if is_anomaly else (),
        reasoning="test verdict",
    )


class _StubEpisodes:
    """Episode sink without the database writer task of LiveEpisodeSink."""

    def __init__(self) -> None:
        self.opened = MagicMock()
        self.extended = MagicMock()
        self.observed = MagicMock()
        self.closed = MagicMock()

    async def aclose(self) -> None:
        return None


def _rules_scorer(
    hub: LiveHub, verdicts: Iterable[bool] = (), default: bool = True,
) -> LiveScorer:
    """A scorer on the default profile whose rule verdict the test controls.

    ``evaluate_rules`` returns one verdict per tick from ``verdicts``, then
    ``default``. The first rule run is on the SEQ_LEN-th reading (window full).
    """
    scorer = LiveScorer(
        tenant_id=TENANT, greenhouse_id=GREENHOUSE, hub=hub,
        episodes=_StubEpisodes(),  # type: ignore[arg-type]
    )
    script = list(verdicts)

    async def evaluate(*_a, **_k) -> RuleDecision:
        return _decision(script.pop(0) if script else default)

    scorer._enrichment.evaluate_rules = AsyncMock(side_effect=evaluate)
    return scorer


def _lstm_detector() -> MagicMock:
    """A detector whose forward pass scores every window (finite score)."""
    import torch

    detector = MagicMock()

    def model_fn(tensor):
        return torch.zeros_like(tensor), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
    detector.model = MagicMock(side_effect=model_fn)
    return detector


def _anomaly_seqs(entries) -> list[str]:
    """The ``seq`` of every anomaly event in a Redis stream range."""
    import json

    return [
        json.loads(fields[b"data"].decode())["seq"]
        for _, fields in entries
        if fields.get(b"type", b"").decode() == "anomaly"
    ]


def _full_channel_reading(
    step: int = 0,
    temp: float = 25.0,
    humidity: float = 65.0,
    co2: float = 400.0,
    light: float = 500.0,
    timestamp: datetime | None = None,
) -> LiveReadingEvent:
    """Build a reading with all 4 canonical channels."""
    return LiveReadingEvent(
        seq=f"seq-{step}",
        timestamp=timestamp or datetime(2026, 7, 18, 12, 0, step, tzinfo=timezone.utc),
        tenant_id=TENANT,
        greenhouse_id=GREENHOUSE,
        channels={
            "temperature": temp,
            "humidity": humidity,
            "co2": co2,
            "light": light,
        },
        sources={
            "temperature": "src",
            "humidity": "src",
            "co2": "src",
            "light": "src",
        },
    )


# ---------------------------------------------------------------------------
# Attribution tests
# ---------------------------------------------------------------------------


class TestComputeChannelAttribution:

    def test_single_dominant_channel(self) -> None:
        """Single channel with 100% error → reported as sole affected."""
        errors = np.array([0.9, 0.0, 0.0, 0.0])
        affected, reasoning = compute_channel_attribution(errors)
        assert affected == [CHANNEL_ORDER[0]]
        assert CHANNEL_ORDER[0] in reasoning

    def test_multiple_channels_above_floor(self) -> None:
        """Multiple channels above 20% floor are reported."""
        errors = np.array([0.4, 0.35, 0.15, 0.10])
        affected, reasoning = compute_channel_attribution(errors)
        # channels at >=20%: 0.4/(1.0)=40%, 0.35/1.0=35%
        assert CHANNEL_ORDER[0] in affected
        assert CHANNEL_ORDER[1] in affected
        # 15% and 10% should not be included
        assert CHANNEL_ORDER[2] not in affected

    def test_all_zeros_returns_empty(self) -> None:
        """All zeros → no affected channels."""
        errors = np.array([0.0, 0.0, 0.0, 0.0])
        affected, reasoning = compute_channel_attribution(errors)
        assert affected == []
        assert "normal range" in reasoning.lower()

    def test_near_zero_total(self) -> None:
        """Near-zero total error returns empty with normal message."""
        errors = np.array([1e-12, 1e-12, 1e-12, 1e-12])
        affected, reasoning = compute_channel_attribution(errors)
        assert affected == []

    def test_affected_channels_sorted_by_contribution(self) -> None:
        """Affected channels are ordered by contribution (highest first)."""
        # Channel 2 has highest error, channel 0 is second
        errors = np.array([0.25, 0.05, 0.6, 0.1])
        affected, _ = compute_channel_attribution(errors)
        # sorted_idx[0] should be index 2 (co2), then index 0 (temperature)
        assert affected[0] == CHANNEL_ORDER[2]

    def test_minimum_one_channel_always_reported(self) -> None:
        """Even if all channels are below the floor, at least one is returned."""
        # All four equal → each is 25% which is above 20%, but
        # let's test with one clearly below
        errors = np.array([0.01, 0.01, 0.01, 0.97])
        affected, _ = compute_channel_attribution(errors)
        assert len(affected) >= 1
        # The dominant channel should be light (index 3)
        assert affected[0] == CHANNEL_ORDER[3]

    def test_reasoning_format(self) -> None:
        """Reasoning mentions the top channel name and percentage."""
        errors = np.array([0.8, 0.1, 0.05, 0.05])
        _, reasoning = compute_channel_attribution(errors)
        assert "temperature" in reasoning
        assert "80%" in reasoning


class TestForwardPassSync:

    def test_forward_pass_returns_score_and_per_channel(self) -> None:
        """forward_pass_sync returns (scaled_score, per_channel_mse)."""
        import torch

        detector = MagicMock()
        # Model returns identical reconstruction → zero error
        def model_fn(tensor):
            return tensor.clone(), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        window = np.random.randn(SEQ_LEN, 4).astype(np.float32)
        score, per_channel = forward_pass_sync(detector, window)

        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0
        assert per_channel.shape == (4,)

    def test_high_error_produces_high_score(self) -> None:
        """When reconstruction is zeros, error is high → score near 1.0."""
        import torch

        detector = MagicMock()
        def model_fn(tensor):
            return torch.zeros_like(tensor), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        # Input with large values → large MSE
        window = np.ones((SEQ_LEN, 4), dtype=np.float32) * 2.0
        score, per_channel = forward_pass_sync(detector, window)

        assert score > 0.5


# ---------------------------------------------------------------------------
# LiveScorer — warmup gating
# ---------------------------------------------------------------------------


class TestWarmupGating:

    @pytest.mark.asyncio
    async def test_warmup_not_all_channels_seen(self, scorer: LiveScorer) -> None:
        """Before all 4 channels are seen, score() returns event unchanged."""
        # Only temperature seen
        event = LiveReadingEvent(
            seq="1", timestamp=NOW, tenant_id=TENANT,
            greenhouse_id=GREENHOUSE,
            channels={"temperature": 22.0},
            sources={"temperature": "src"},
        )
        result = await scorer.score(event)
        assert result.anomaly_score is None

    @pytest.mark.asyncio
    async def test_warmup_window_not_full(self, scorer: LiveScorer) -> None:
        """Even with all channels seen, need SEQ_LEN readings to warm up."""
        # Patch detector resolution to return a fake detector
        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock) as mock_det:
            mock_det.return_value = None
            for i in range(SEQ_LEN - 1):
                event = _full_channel_reading(step=i)
                result = await scorer.score(event)
            # Still not warm (window needs SEQ_LEN entries)
            assert result.anomaly_score is None

    @pytest.mark.asyncio
    async def test_never_seen_channel_blocks_warmup(self, scorer: LiveScorer) -> None:
        """If 'light' is never provided, warmup never completes."""
        for i in range(SEQ_LEN + 5):
            event = LiveReadingEvent(
                seq=str(i), timestamp=datetime(2026, 7, 18, 12, 0, i, tzinfo=timezone.utc),
                tenant_id=TENANT, greenhouse_id=GREENHOUSE,
                channels={"temperature": 22.0, "humidity": 65.0, "co2": 400.0},
                sources={"temperature": "s", "humidity": "s", "co2": "s"},
            )
            result = await scorer.score(event)
        assert result.anomaly_score is None


# ---------------------------------------------------------------------------
# LiveScorer — forward fill
# ---------------------------------------------------------------------------


class TestForwardFill:

    @pytest.mark.asyncio
    async def test_missing_channel_forward_filled(self, scorer: LiveScorer, hub: LiveHub) -> None:
        """After all channels seen, missing channels in subsequent readings
        are forward-filled with last known value."""
        import torch

        # Patch detector
        detector = MagicMock()
        def model_fn(tensor):
            return tensor.clone(), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            # First, send all 4 channels for SEQ_LEN readings
            for i in range(SEQ_LEN):
                event = _full_channel_reading(step=i)
                await scorer.score(event)

            # Now send only temperature+humidity — co2 and light should forward-fill
            partial = LiveReadingEvent(
                seq="partial", timestamp=datetime(2026, 7, 18, 12, 1, 0, tzinfo=timezone.utc),
                tenant_id=TENANT, greenhouse_id=GREENHOUSE,
                channels={"temperature": 26.0, "humidity": 70.0},
                sources={"temperature": "s", "humidity": "s"},
            )
            result = await scorer.score(partial)
            # Should have a score since forward-fill provides all channels
            assert result.anomaly_score is not None


# ---------------------------------------------------------------------------
# LiveScorer — score attached and finite
# ---------------------------------------------------------------------------


class TestScoreAttached:

    @pytest.mark.asyncio
    async def test_score_attached_after_warmup(self, scorer: LiveScorer) -> None:
        """After warmup, anomaly_score is attached and finite."""
        import torch

        detector = MagicMock()
        def model_fn(tensor):
            return tensor.clone(), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            for i in range(SEQ_LEN + 1):
                event = _full_channel_reading(step=i)
                result = await scorer.score(event)

            assert result.anomaly_score is not None
            assert np.isfinite(result.anomaly_score)

    @pytest.mark.asyncio
    async def test_nonfinite_score_not_attached(self, scorer: LiveScorer) -> None:
        """If the model produces NaN/Inf score, it's discarded."""
        import torch

        detector = MagicMock()
        def model_fn(tensor):
            # Return something that produces NaN MSE
            return torch.full_like(tensor, float('nan')), None, None, None
        detector.model = MagicMock(side_effect=model_fn)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            for i in range(SEQ_LEN + 1):
                event = _full_channel_reading(step=i)
                result = await scorer.score(event)

            # NaN score should be discarded
            assert result.anomaly_score is None


# ---------------------------------------------------------------------------
# LiveScorer — anomaly episodes (threshold crossing + debounce)
# ---------------------------------------------------------------------------


class TestAnomalyEpisodes:

    @pytest.mark.asyncio
    async def test_reemit_after_reemit_seconds(self, hub: LiveHub, redis_client: FakeRedis) -> None:
        """After REEMIT_SECONDS, a second anomaly is re-emitted."""
        from src.live.hub import stream_key

        scorer = _rules_scorer(hub, default=True)  # every rule verdict anomalous
        detector = _lstm_detector()

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, 'spawn'):
                # Fill warmup window
                for i in range(SEQ_LEN):
                    event = _full_channel_reading(step=i)
                    await scorer.score(event)

                # First anomaly trigger
                event = _full_channel_reading(step=SEQ_LEN)
                await scorer.score(event)
                assert scorer._in_episode

                # Simulate time passing beyond REEMIT_SECONDS
                scorer._last_anomaly_emit = time.monotonic() - LIVE_ANOMALY_REEMIT_SECONDS - 1

                # Second scoring should re-emit
                event2 = _full_channel_reading(step=SEQ_LEN + 1)
                await scorer.score(event2)

        key = stream_key(TENANT, GREENHOUSE)
        entries = await redis_client.xrange(key, "-", "+")
        anomaly_count = sum(
            1 for _, fields in entries
            if fields.get(b"type", b"").decode() == "anomaly"
        )
        assert anomaly_count >= 2

    @pytest.mark.asyncio
    async def test_episode_ends_after_quiet_ticks(self, hub: LiveHub) -> None:
        """The episode ends after RULE_EPISODE_QUIET_TICKS clean rule verdicts."""
        # Two anomalous verdicts, then clean ones.
        scorer = _rules_scorer(hub, verdicts=[True, True], default=False)
        detector = _lstm_detector()

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch('src.live.enrichment.EnrichmentRunner.spawn'):
                step = 0
                for _ in range(SEQ_LEN + 1):  # the last two get anomalous verdicts
                    await scorer.score(_full_channel_reading(step=step))
                    step += 1
                assert scorer._in_episode

                for _ in range(RULE_EPISODE_QUIET_TICKS - 1):
                    await scorer.score(_full_channel_reading(step=step))
                    step += 1
                assert scorer._in_episode, "one quiet tick short: still in the episode"

                await scorer.score(_full_channel_reading(step=step))

                # After RULE_EPISODE_QUIET_TICKS clean verdicts, episode should end
                assert not scorer._in_episode


# ---------------------------------------------------------------------------
# LiveScorer — detector resolution
# ---------------------------------------------------------------------------


class TestDetectorResolution:

    @pytest.mark.asyncio
    async def test_detector_none_returns_unscored(self, scorer: LiveScorer) -> None:
        """When detector resolution returns None, event is returned unscored."""
        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=None):
            for i in range(SEQ_LEN + 1):
                event = _full_channel_reading(step=i)
                result = await scorer.score(event)
            assert result.anomaly_score is None

    @pytest.mark.asyncio
    async def test_forward_pass_exception_returns_unscored(self, scorer: LiveScorer) -> None:
        """When forward_pass raises, event is returned unscored (no crash)."""
        detector = MagicMock()
        detector.model = MagicMock(side_effect=RuntimeError("model crashed"))

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            for i in range(SEQ_LEN + 1):
                event = _full_channel_reading(step=i)
                result = await scorer.score(event)
            assert result.anomaly_score is None


# ---------------------------------------------------------------------------
# LiveScorer — enrichment
# ---------------------------------------------------------------------------


class TestEnrichment:

    @pytest.mark.asyncio
    async def test_enrichment_exception_swallowed(
        self, hub: LiveHub, caplog, close_scorers,
    ) -> None:
        """Enrichment exception is swallowed and logged, doesn't crash scorer."""
        scorer = close_scorers(_rules_scorer(hub, default=True))
        detector = _lstm_detector()

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            # Let enrichment run but make it fail
            with patch.object(
                scorer._enrichment, '_run_enrichment',
                new_callable=AsyncMock,
                side_effect=RuntimeError("enrichment failed"),
            ) as run_enrichment, caplog.at_level(logging.WARNING):
                for i in range(SEQ_LEN):
                    event = _full_channel_reading(step=i)
                    await scorer.score(event)
                assert run_enrichment.call_count == 1, "the episode spawned the explain run"

                # Give enrichment task time to complete
                await asyncio.sleep(0.1)

                # The scorer keeps scoring after the failure.
                result = await scorer.score(_full_channel_reading(step=SEQ_LEN))

        assert result.anomaly_score is not None
        assert len(scorer._enrichment.tasks) == 0
        raised = [
            r for r in caplog.records
            if r.levelno == logging.WARNING and "Enrichment task raised" in r.getMessage()
        ]
        assert raised and "enrichment failed" in raised[0].getMessage()

    @pytest.mark.asyncio
    async def test_enrichment_done_callback_cleans_task(
        self, hub: LiveHub, close_scorers,
    ) -> None:
        """_on_enrichment_done removes task from the set when it finishes."""
        scorer = close_scorers(_rules_scorer(hub, default=True))
        detector = _lstm_detector()
        ran: list[str] = []

        # Create enrichment that completes quickly
        async def fast_enrichment(
            window_array, anomaly_seq, noise_clean_windows=None, *, sequence_timestamp=None,
        ):
            ran.append(anomaly_seq)
            await asyncio.sleep(0.01)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, '_run_enrichment', fast_enrichment):
                for i in range(SEQ_LEN + 1):
                    event = _full_channel_reading(step=i)
                    await scorer.score(event)

                # Wait for enrichment to complete
                await asyncio.sleep(0.1)
                assert len(ran) == 1, "the episode spawned one enrichment task"
                # The done callback should have removed the task
                assert len(scorer._enrichment.tasks) == 0

    @pytest.mark.asyncio
    async def test_publish_anomaly_exception_swallowed(self, redis_client: FakeRedis) -> None:
        """If hub.publish raises during anomaly publish, it's caught (no crash)."""
        # Create hub that raises on publish
        hub = LiveHub(redis_client=redis_client, block_ms=100)
        scorer = _rules_scorer(hub, default=True)
        detector = _lstm_detector()
        failed: list[str] = []

        # After warmup, patch hub.publish to fail on anomaly events
        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, 'spawn'):
                original_publish = hub.publish

                async def failing_publish(t, g, event_type, payload):
                    if event_type == "anomaly":
                        failed.append(event_type)
                        raise RuntimeError("publish failed")
                    return await original_publish(t, g, event_type, payload)

                with patch.object(hub, 'publish', failing_publish):
                    for i in range(SEQ_LEN + 1):
                        event = _full_channel_reading(step=i)
                        result = await scorer.score(event)
                    # Should not crash — the exception is caught
                    assert result.anomaly_score is not None
        assert failed, "the anomaly publish was attempted"

    @pytest.mark.asyncio
    async def test_close_with_no_tasks(self, scorer: LiveScorer) -> None:
        """close() with no in-flight enrichment tasks is a no-op."""
        assert len(scorer._enrichment.tasks) == 0
        await scorer.close()
        assert len(scorer._enrichment.tasks) == 0

    @pytest.mark.asyncio
    async def test_close_cancels_inflight_enrichment(self, hub: LiveHub) -> None:
        """close() cancels in-flight enrichment tasks."""
        scorer = _rules_scorer(hub, default=True)
        detector = _lstm_detector()

        # Create a slow enrichment that will be in-flight
        async def slow_enrichment(
            window_array, anomaly_seq, noise_clean_windows=None, *, sequence_timestamp=None,
        ):
            await asyncio.sleep(999)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, '_run_enrichment', slow_enrichment):
                for i in range(SEQ_LEN + 1):
                    event = _full_channel_reading(step=i)
                    await scorer.score(event)

                # Give the task time to start
                await asyncio.sleep(0.05)
                assert len(scorer._enrichment.tasks) >= 1

        await scorer.close()
        assert len(scorer._enrichment.tasks) == 0


# ---------------------------------------------------------------------------
# LiveScorer — episode_id correlation (Fix 2: anomaly↔detail)
# ---------------------------------------------------------------------------


class TestEpisodeIdCorrelation:
    """Tests that distinct episodes get distinct non-empty seq values,
    re-emits share the same episode's seq, and anomaly-detail's anomaly_seq
    equals the episode's seq."""

    @staticmethod
    def _reading(step: int) -> LiveReadingEvent:
        """A merger-realistic reading: empty seq (the actual production path)."""
        return LiveReadingEvent(
            seq="",
            timestamp=datetime(2026, 7, 18, 12, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=step),
            tenant_id=TENANT, greenhouse_id=GREENHOUSE,
            channels={"temperature": 25.0, "humidity": 65.0, "co2": 400.0, "light": 500.0},
            sources={"temperature": "s", "humidity": "s", "co2": "s", "light": "s"},
        )

    @pytest.mark.asyncio
    async def test_two_episodes_distinct_non_empty_seqs(
        self, hub: LiveHub, redis_client: FakeRedis,
    ) -> None:
        """Two separate anomaly episodes carry distinct non-empty seq values."""
        from src.live.hub import stream_key

        # Rule verdicts, one per tick from the SEQ_LEN-th reading (window just
        # became full): that first one is clean, then two anomalous
        # (episode 1), RULE_EPISODE_QUIET_TICKS clean (recovery), then
        # anomalous (episode 2).
        verdicts = [False] + [True] * 2 + [False] * RULE_EPISODE_QUIET_TICKS
        scorer = _rules_scorer(hub, verdicts=verdicts, default=True)
        detector = _lstm_detector()

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, 'spawn'):
                step = 0
                # Warm up window
                for _ in range(SEQ_LEN):
                    await scorer.score(self._reading(step))
                    step += 1

                # Episode 1: two anomalous verdicts
                for _ in range(2):
                    await scorer.score(self._reading(step))
                    step += 1

                # Recovery: episode ends
                for _ in range(RULE_EPISODE_QUIET_TICKS):
                    await scorer.score(self._reading(step))
                    step += 1

                assert not scorer._in_episode, "Should have ended the first episode"

                # Episode 2: new anomalous verdicts
                for _ in range(2):
                    await scorer.score(self._reading(step))
                    step += 1

        key = stream_key(TENANT, GREENHOUSE)
        anomaly_seqs = _anomaly_seqs(await redis_client.xrange(key, "-", "+"))

        assert len(anomaly_seqs) == 2, f"Expected 2 anomaly events, got {len(anomaly_seqs)}"
        # Both must be non-empty
        assert all(seq != "" for seq in anomaly_seqs), "All anomaly seqs must be non-empty"
        # Both must be distinct (different episodes)
        assert anomaly_seqs[0] != anomaly_seqs[1], "Different episodes must have distinct seqs"

    @pytest.mark.asyncio
    async def test_reemit_shares_episode_seq(
        self, hub: LiveHub, redis_client: FakeRedis,
    ) -> None:
        """Re-emitted anomaly events within one episode share the same seq."""
        from src.live.hub import stream_key

        scorer = _rules_scorer(hub, default=True)  # every rule verdict anomalous
        detector = _lstm_detector()

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, 'spawn'):
                for i in range(SEQ_LEN + 1):
                    await scorer.score(self._reading(i))

                # Force re-emit by advancing the last_anomaly_emit time
                scorer._last_anomaly_emit = time.monotonic() - LIVE_ANOMALY_REEMIT_SECONDS - 1

                await scorer.score(self._reading(SEQ_LEN + 1))

        key = stream_key(TENANT, GREENHOUSE)
        anomaly_seqs = _anomaly_seqs(await redis_client.xrange(key, "-", "+"))

        assert len(anomaly_seqs) == 2, f"Expected 2 anomaly events (initial + re-emit), got {len(anomaly_seqs)}"
        # Same episode → same seq
        assert anomaly_seqs[0] == anomaly_seqs[1]
        assert anomaly_seqs[0] != ""

    @pytest.mark.asyncio
    async def test_detail_anomaly_seq_matches_episode(self, hub: LiveHub, redis_client: FakeRedis) -> None:
        """AnomalyDetailEvent.anomaly_seq equals the episode's seq."""
        from src.live.hub import stream_key

        scorer = _rules_scorer(hub, default=True)  # every rule verdict anomalous
        detector = _lstm_detector()

        # Capture the anomaly_seq passed to enrichment
        episode_ids_passed: list[str] = []

        def capture_spawn(window_array, anomaly_seq, noise_clean_windows=None, *, sequence_timestamp=None):
            episode_ids_passed.append(anomaly_seq)

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            with patch.object(scorer._enrichment, 'spawn', capture_spawn):
                for i in range(SEQ_LEN + 1):
                    await scorer.score(self._reading(i))

        # The anomaly_seq passed to spawn should match the anomaly event's
        # seq in Redis
        key = stream_key(TENANT, GREENHOUSE)
        anomaly_seqs = _anomaly_seqs(await redis_client.xrange(key, "-", "+"))
        anomaly_seq_from_event = anomaly_seqs[0] if anomaly_seqs else None

        assert len(episode_ids_passed) == 1
        assert episode_ids_passed[0] != ""
        assert episode_ids_passed[0] == anomaly_seq_from_event


# ---------------------------------------------------------------------------
# LiveScorer — forward-fill staleness cutoff (Fix 4)
# ---------------------------------------------------------------------------


class TestForwardFillStaleness:

    @pytest.mark.asyncio
    async def test_channel_silent_pauses_scoring(self, hub: LiveHub, close_scorers) -> None:
        """When a channel goes silent beyond the staleness cutoff, scoring pauses."""
        import torch
        from src.config import LIVE_FORWARD_FILL_MAX_TICKS

        detector = MagicMock()

        def model_fn(tensor):
            return tensor.clone(), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        # Use a short emit_interval so staleness kicks in quickly
        emit_interval = 0.05  # 50ms
        scorer = close_scorers(LiveScorer(
            tenant_id=TENANT, greenhouse_id=GREENHOUSE,
            hub=hub, threshold=0.5,
            emit_interval=emit_interval,
        ))

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            # Warm up: all channels present
            for i in range(SEQ_LEN):
                event = _full_channel_reading(step=i)
                await scorer.score(event)

            # One more with all channels — should score
            event = _full_channel_reading(step=SEQ_LEN)
            result = await scorer.score(event)
            assert result.anomaly_score is not None

            # Simulate staleness by backdating the channel_last_update for 'co2'
            stale_time = time.monotonic() - (LIVE_FORWARD_FILL_MAX_TICKS + 1) * emit_interval
            scorer._channel_last_update["co2"] = stale_time

            # Now send a reading without co2 — forward-fill should be refused
            partial = LiveReadingEvent(
                seq="",
                timestamp=datetime(2026, 7, 18, 12, 1, 0, tzinfo=timezone.utc),
                tenant_id=TENANT, greenhouse_id=GREENHOUSE,
                channels={"temperature": 26.0, "humidity": 70.0, "light": 600.0},
                sources={"temperature": "s", "humidity": "s", "light": "s"},
            )
            result = await scorer.score(partial)
            # Scoring should have paused (returned unscored)
            assert result.anomaly_score is None

    @pytest.mark.asyncio
    async def test_channel_returns_resumes_scoring(self, hub: LiveHub, close_scorers) -> None:
        """When a silent channel returns, scoring resumes."""
        import torch
        from src.config import LIVE_FORWARD_FILL_MAX_TICKS

        detector = MagicMock()

        def model_fn(tensor):
            return tensor.clone(), torch.zeros(len(tensor), 8), torch.zeros(len(tensor), 8), None
        detector.model = MagicMock(side_effect=model_fn)

        emit_interval = 0.05
        scorer = close_scorers(LiveScorer(
            tenant_id=TENANT, greenhouse_id=GREENHOUSE,
            hub=hub, threshold=0.5,
            emit_interval=emit_interval,
        ))

        with patch.object(scorer._resolver, 'resolve', new_callable=AsyncMock, return_value=detector):
            # Warm up
            for i in range(SEQ_LEN + 1):
                event = _full_channel_reading(step=i)
                await scorer.score(event)

            # Make co2 stale
            stale_time = time.monotonic() - (LIVE_FORWARD_FILL_MAX_TICKS + 1) * emit_interval
            scorer._channel_last_update["co2"] = stale_time

            # Send reading with co2 present again — should resume scoring
            full_event = LiveReadingEvent(
                seq="",
                timestamp=datetime(2026, 7, 18, 12, 1, 1, tzinfo=timezone.utc),
                tenant_id=TENANT, greenhouse_id=GREENHOUSE,
                channels={"temperature": 26.0, "humidity": 70.0, "co2": 410.0, "light": 600.0},
                sources={"temperature": "s", "humidity": "s", "co2": "s", "light": "s"},
            )
            result = await scorer.score(full_event)
            assert result.anomaly_score is not None


@pytest.mark.asyncio
async def test_enrichment_passes_explicit_pipeline_profile() -> None:
    """ADR-014 A6: live enrichment names its profile instead of the default."""
    from src.api.services import comprehensive_pipeline as cp
    from src.live.enrichment import EnrichmentRunner

    runner = EnrichmentRunner(
        tenant_id=TENANT, greenhouse_id=GREENHOUSE, hub=MagicMock(publish=AsyncMock()),
        resolver=MagicMock(resolve=AsyncMock(return_value=MagicMock())),
    )
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    with patch("src.db.session.AsyncSessionLocal", return_value=session), \
            patch.object(cp, "ComprehensiveInferencePipeline") as pipeline_cls:
        pipeline_cls.return_value.run = AsyncMock(return_value={})
        await runner._run_enrichment(
            np.zeros((SEQ_LEN, 4), dtype=np.float32), "seq",
            sequence_timestamp=datetime(2026, 7, 2, 12, 0, tzinfo=timezone.utc),
        )
    assert pipeline_cls.call_args.kwargs["profile"] is cp.PIPELINE_PROFILE


def test_lstm_gated_profile_is_rejected() -> None:
    """ADR-106: the LSTM-gated live mode was removed; asking for it raises."""
    with pytest.raises(ValueError, match="LSTM-gated live mode"):
        LiveScorer(
            tenant_id=TENANT, greenhouse_id=GREENHOUSE, hub=MagicMock(spec=LiveHub),
            profile=replace(STREAM_PROFILE, legacy_rules_behind_lstm=True),
        )
