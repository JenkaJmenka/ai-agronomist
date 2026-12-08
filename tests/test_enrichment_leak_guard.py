"""The ADR-018 leak guard reports a leaked enrichment task, and only then.

Rule 3a: a pending task. Rule 3b: a runner whose real ``spawn`` returned and
which was never closed. Every test builds a real ``EnrichmentRunner`` through
its constructor, so the autouse ``_no_pending_enrichment_task`` fixture
(tests/conftest.py) registers it and wraps its ``spawn``/``close``; the
detection functions then read the guard's own state. Each test leaves nothing
pending and closes every runner it spawned, or the autouse guard fails it at
teardown.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional, Sequence
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from tests import enrichment_leak_guard as guard


async def _run_enrichment(
    self,
    window_array: np.ndarray,
    anomaly_seq: str,
    noise_clean_windows: Optional[Sequence[np.ndarray]] = None,
    *,
    sequence_timestamp: datetime,
) -> None:
    """Stand-in for ``EnrichmentRunner._run_enrichment`` that never finishes."""
    await asyncio.sleep(3600)


def _spawning_runner(monkeypatch: pytest.MonkeyPatch):
    from src.live.enrichment import EnrichmentRunner

    monkeypatch.setattr(EnrichmentRunner, "_run_enrichment", _run_enrichment)
    runner = EnrichmentRunner(
        tenant_id="leak_tenant",
        greenhouse_id="leak_gh",
        hub=MagicMock(publish=AsyncMock()),
        resolver=MagicMock(resolve=AsyncMock(return_value=None)),
    )
    runner.spawn(
        np.zeros((4, 4), dtype=np.float32),
        "seq-1",
        sequence_timestamp=datetime(2026, 7, 2, 12, 0, tzinfo=timezone.utc),
    )
    return runner


async def test_guard_reports_pending_enrichment_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _spawning_runner(monkeypatch)
    try:
        await asyncio.sleep(0)  # let the loop start the task
        (task,) = tuple(runner.tasks)
        assert not task.done()
        assert runner in guard.RUNNERS

        pending = guard.pending_enrichment_tasks()

        assert pending == [(runner, task)]
        qualname = guard.task_coro_qualname(pending[0][1])
        assert "_run_enrichment" in qualname
        report = guard.format_leak_report("node::id", pending)
        assert "node::id" in report
        assert "leak_tenant" in report and "leak_gh" in report
        assert "_run_enrichment" in report
    finally:
        await runner.close()


async def test_guard_clean_after_close(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _spawning_runner(monkeypatch)
    await asyncio.sleep(0)  # let the loop start the task
    assert len(runner.tasks) == 1
    assert runner in guard.RUNNERS

    await runner.close()

    assert guard.pending_enrichment_tasks() == []


async def _run_enrichment_returns_at_once(
    self,
    window_array: np.ndarray,
    anomaly_seq: str,
    noise_clean_windows: Optional[Sequence[np.ndarray]] = None,
    *,
    sequence_timestamp: datetime,
) -> None:
    """Stand-in for ``EnrichmentRunner._run_enrichment`` that returns at once."""
    return None


async def test_guard_reports_spawned_runner_never_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.live.enrichment import EnrichmentRunner

    monkeypatch.setattr(
        EnrichmentRunner, "_run_enrichment", _run_enrichment_returns_at_once,
    )
    runner = EnrichmentRunner(
        tenant_id="leak_tenant",
        greenhouse_id="leak_gh",
        hub=MagicMock(publish=AsyncMock()),
        resolver=MagicMock(resolve=AsyncMock(return_value=None)),
    )
    assert guard.unclosed_spawned_runners() == []
    runner.spawn(
        np.zeros((4, 4), dtype=np.float32),
        "seq-1",
        sequence_timestamp=datetime(2026, 7, 2, 12, 0, tzinfo=timezone.utc),
    )
    (task,) = tuple(runner.tasks)
    await asyncio.wait_for(asyncio.shield(task), timeout=5)
    await asyncio.sleep(0)  # let the done callback run
    assert task.done()
    # The finished task removed itself: tasks cannot tell it ever existed.
    assert runner.tasks == set()
    assert guard.pending_enrichment_tasks() == []

    unclosed = guard.unclosed_spawned_runners()
    assert len(unclosed) == 1 and unclosed[0] is runner
    report = guard.format_unclosed_report("node::id", unclosed)
    assert "node::id" in report
    assert "leak_tenant" in report and "leak_gh" in report
    assert "spawned but never closed" in report
    del unclosed

    await runner.close()
    assert guard.unclosed_spawned_runners() == []
