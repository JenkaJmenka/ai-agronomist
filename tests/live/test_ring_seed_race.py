"""Tests for the ring-seed race condition guard in LiveScorer.

Covers four scenarios:
1. Anomaly during seeding — seeding completes within the bound → enrichment
   receives the seeded windows.
2. Seeding hangs beyond the bound → enrichment proceeds after the timeout,
   warning logged.
3. Seeding raises → notify_seed_done() fires in finally → enrichment proceeds,
   no exception escapes from score().
4. Clean (non-anomalous) ticks wait for the seed at most once: the first rule
   run of a scorer waits, bounded, whatever the verdict; later ticks do not.

Tests call _handle_rule_episode directly, with a mocked rule verdict
(evaluate_rules), a mocked hub and a stub episode sink, to isolate the race
condition from the full forward-pass pipeline.  No real DB is needed.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from src.config import SEQ_LEN
from src.live.enrichment import RuleDecision
from src.live.events import LiveReadingEvent
from src.live.hub import LiveHub
from src.live.scoring import LiveScorer

from tests.live.conftest import GREENHOUSE, TENANT


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_EPOCH = datetime(2026, 7, 18, 12, 0, 0, tzinfo=timezone.utc)
_WINDOW_ARRAY = np.full((SEQ_LEN, 4), [25.0, 65.0, 400.0, 500.0], dtype=np.float32)
_FAKE_EVENT = LiveReadingEvent(
    seq="ev",
    timestamp=_EPOCH,
    tenant_id=TENANT,
    greenhouse_id=GREENHOUSE,
    channels={"temperature": 25.0, "humidity": 65.0, "co2": 400.0, "light": 500.0},
    sources={"temperature": "s", "humidity": "s", "co2": "s", "light": "s"},
)


def _patch_seed_timeout(monkeypatch, seconds: float) -> None:
    """Set _SEED_WAIT_TIMEOUT_SECONDS in the globals LiveScorer reads.

    Not by the "src.live.scoring" path: another test module may have
    re-imported that module, leaving a second copy the class does not read.
    """
    monkeypatch.setitem(
        LiveScorer._wait_for_seed_once.__globals__, "_SEED_WAIT_TIMEOUT_SECONDS", seconds,
    )


def _decision(is_anomaly: bool) -> RuleDecision:
    """A rule verdict with plain values."""
    return RuleDecision(
        is_anomaly=is_anomaly,
        fault_type="sensor_stuck" if is_anomaly else None,
        affected_sensors=("humidity",) if is_anomaly else (),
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


def _make_scorer(is_anomaly: bool = True, seed_started: bool = False):
    """Build a LiveScorer with mocked hub + enrichment and a fixed rule verdict.

    enrichment.evaluate_rules returns a RuleDecision with ``is_anomaly``.
    _window_timestamps is pre-populated so _publish_rule_anomaly can read
    window_start / window_end without an IndexError.
    """
    hub_mock = MagicMock(spec=LiveHub)
    hub_mock.publish = AsyncMock()
    enrichment_mock = MagicMock()
    enrichment_mock.spawn = MagicMock()
    enrichment_mock.close = AsyncMock(return_value=None)
    enrichment_mock.evaluate_rules = AsyncMock(return_value=_decision(is_anomaly))
    scorer = LiveScorer(
        tenant_id=TENANT,
        greenhouse_id=GREENHOUSE,
        hub=hub_mock,
        enrichment=enrichment_mock,
        episodes=_StubEpisodes(),
    )
    # Pre-populate the timestamp deque so _publish_rule_anomaly can read [0] and [-1].
    scorer._window_timestamps = deque([_EPOCH] * SEQ_LEN, maxlen=SEQ_LEN)
    if seed_started:
        scorer.mark_seeding_started()
    return scorer, enrichment_mock


# ---------------------------------------------------------------------------
# Test 1 — anomaly during seeding, seeding completes within the bound
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_anomaly_waits_for_seed_completion(monkeypatch) -> None:
    """Anomaly arriving while seeding is in progress gets the seeded windows
    once seeding completes within _SEED_WAIT_TIMEOUT_SECONDS."""
    _patch_seed_timeout(monkeypatch, 0.5)

    scorer, enrichment_mock = _make_scorer(is_anomaly=True, seed_started=True)

    # Constant-value window: zero variance → noise check passes → admitted to ring.
    seeded_window = np.full((SEQ_LEN, 4), [25.0, 65.0, 400.0, 500.0], dtype=np.float32)

    async def delayed_seed() -> None:
        """Complete seeding a little after the episode wait starts."""
        await asyncio.sleep(0.05)
        scorer.seed_clean_windows([seeded_window])
        scorer.notify_seed_done()

    seed_task = asyncio.create_task(delayed_seed())

    await scorer._handle_rule_episode(0.9, _FAKE_EVENT, _WINDOW_ARRAY)

    await seed_task

    # Enrichment must have received the seeded window in the snapshot.
    assert enrichment_mock.spawn.called, "Expected enrichment.spawn to be called"
    noise_windows = enrichment_mock.spawn.call_args.kwargs.get("noise_clean_windows")
    assert noise_windows is not None, (
        "noise_clean_windows should contain the seeded window, not None"
    )
    assert len(noise_windows) >= 1, "Expected at least one seeded window in snapshot"


# ---------------------------------------------------------------------------
# Test 2 — seeding hangs beyond the bound
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seed_timeout_proceeds_with_warning(monkeypatch, caplog) -> None:
    """Seeding that hangs beyond _SEED_WAIT_TIMEOUT_SECONDS: enrichment proceeds
    with the empty ring after the bound, and a warning is logged."""
    _patch_seed_timeout(monkeypatch, 0.1)

    scorer, enrichment_mock = _make_scorer(is_anomaly=True, seed_started=True)
    # Deliberately do NOT call notify_seed_done() — simulates a hung seed task.

    with caplog.at_level(logging.WARNING, logger="src.live.scoring"):
        await scorer._handle_rule_episode(0.9, _FAKE_EVENT, _WINDOW_ARRAY)

    # Enrichment must still be spawned (scoring was not blocked forever).
    assert enrichment_mock.spawn.called, (
        "Enrichment must proceed even when seeding times out"
    )

    # Ring was empty at timeout; enrichment should receive None.
    noise_windows = enrichment_mock.spawn.call_args.kwargs.get("noise_clean_windows")
    assert noise_windows is None, (
        "Empty ring after timeout should yield noise_clean_windows=None"
    )

    # A timeout warning must have been logged.
    timeout_records = [
        r for r in caplog.records
        if "timed out" in r.message.lower() or "timeout" in r.message.lower()
    ]
    assert timeout_records, "Expected a warning to be logged on seed timeout"


# ---------------------------------------------------------------------------
# Test 3 — seeding raises, no exception escapes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seed_exception_does_not_escape(caplog) -> None:
    """Seeding that raises must call notify_seed_done() (via finally) so enrichment
    proceeds and no exception escapes from _handle_rule_episode.

    _SEED_WAIT_TIMEOUT_SECONDS stays at its default (5 s) and the call must
    finish within 1 s without a timeout warning: the seed-done signal, not the
    timeout, ends the wait."""

    scorer, enrichment_mock = _make_scorer(is_anomaly=True, seed_started=True)

    async def failing_seed() -> None:
        """Mimic seed_scorer's behaviour: catch exception, signal done in finally."""
        try:
            raise RuntimeError("simulated DB failure")
        except Exception:
            pass
        finally:
            scorer.notify_seed_done()

    seed_task = asyncio.create_task(failing_seed())

    with caplog.at_level(logging.WARNING, logger="src.live.scoring"):
        # Must not raise even when the seed task fails.
        await asyncio.wait_for(
            scorer._handle_rule_episode(0.9, _FAKE_EVENT, _WINDOW_ARRAY),
            timeout=1.0,
        )

    await seed_task

    timeout_records = [r for r in caplog.records if "timed out" in r.message.lower()]
    assert not timeout_records, "The seed-done signal must end the wait, not the timeout"

    # Enrichment proceeds; ring was empty, so noise_clean_windows is None.
    assert enrichment_mock.spawn.called, "Enrichment must proceed after seed failure"
    noise_windows = enrichment_mock.spawn.call_args.kwargs.get("noise_clean_windows")
    assert noise_windows is None, "Ring was empty after seed failure; expected None"


# ---------------------------------------------------------------------------
# Test 4 — clean ticks wait for the seed at most once
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_clean_ticks_wait_for_seed_at_most_once(monkeypatch, caplog) -> None:
    """The first rule run of a scorer waits once, bounded, for the seed; later
    clean ticks do not wait again.

    With _SEED_WAIT_TIMEOUT_SECONDS = 0.1 and SEQ_LEN calls, waiting on each
    call would take SEQ_LEN × 0.1 s = 2 s.  Wrapping the loop in a 1-second
    asyncio.wait_for proves only the first tick waits, even though _seed_ready
    is never set.
    """
    _patch_seed_timeout(monkeypatch, 0.1)

    # Clean rule verdict on every tick, so no episode starts.
    scorer, enrichment_mock = _make_scorer(is_anomaly=False, seed_started=True)
    # _seed_ready is NOT set and the seed never finishes.

    async def run_clean_ticks() -> None:
        for _ in range(SEQ_LEN):
            await scorer._handle_rule_episode(0.01, _FAKE_EVENT, _WINDOW_ARRAY)

    with caplog.at_level(logging.WARNING, logger="src.live.scoring"):
        # Must finish well under SEQ_LEN * _SEED_WAIT_TIMEOUT_SECONDS = 2 s.
        await asyncio.wait_for(run_clean_ticks(), timeout=1.0)

    # Every tick got its rule verdict.
    assert enrichment_mock.evaluate_rules.await_count == SEQ_LEN

    # The bounded wait ran once, on the first tick.
    timeout_records = [r for r in caplog.records if "timed out" in r.message.lower()]
    assert len(timeout_records) == 1, [r.message for r in timeout_records]

    # Confirm no anomaly episode was started.
    enrichment_mock.spawn.assert_not_called()

    # Event is still not set — nothing signalled seed completion.
    assert not scorer._seed_ready.is_set()
