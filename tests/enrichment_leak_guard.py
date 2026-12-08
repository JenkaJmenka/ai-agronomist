"""Detect enrichment tasks a test leaves pending (ADR-018).

``EnrichmentRunner.spawn`` starts ``_run_enrichment`` with
``asyncio.create_task``; only ``EnrichmentRunner.close()`` cancels and awaits
it. A test that drops a runner without closing it leaves the task pending on a
loop that pytest-asyncio (or the test itself) then closes. Python reclaims the
orphan later, at an arbitrary point in some other test.

The guard has three parts:

* ``RUNNERS`` -- a ``weakref.WeakSet`` of runners built during the current test;
* ``install`` -- wraps ``EnrichmentRunner.__init__`` through a monkeypatch so
  every runner built while it is active is registered;
* ``pending_enrichment_tasks`` -- a pure function returning the registered
  runners' tasks that are not ``done()``.

Why a registry and not ``asyncio.all_tasks()``: a sync teardown has no running
loop, the per-test loop may already be closed, and private loops
(``asyncio.new_event_loop()`` inside a test) are invisible to it. A runner's
``tasks`` set sees pending tasks on any loop, open or closed.

``src.live.enrichment`` is imported lazily: ``tests/conftest.py`` imports this
module and must keep its environment setup ahead of any ``src`` import chain
it does not already have.
"""

from __future__ import annotations

import asyncio
import functools
import weakref
from typing import Any, Iterable, List, Optional, Tuple

RUNNERS: "weakref.WeakSet[Any]" = weakref.WeakSet()


def reset() -> None:
    """Forget every registered runner (call at the start of each test)."""
    RUNNERS.clear()


def install(monkeypatch: Any, registry: "Optional[weakref.WeakSet[Any]]" = None) -> None:
    """Wrap ``EnrichmentRunner.__init__`` so each new runner joins ``registry``.

    ``monkeypatch`` undoes the wrap at the end of the test. ``registry``
    defaults to the module-level ``RUNNERS``.
    """
    from src.live.enrichment import EnrichmentRunner

    target = RUNNERS if registry is None else registry
    original_init = EnrichmentRunner.__init__

    @functools.wraps(original_init)
    def _registering_init(self: Any, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        target.add(self)

    monkeypatch.setattr(EnrichmentRunner, "__init__", _registering_init)


def pending_enrichment_tasks(
    runners: Optional[Iterable[Any]] = None,
) -> List[Tuple[Any, "asyncio.Task[Any]"]]:
    """Return ``(runner, task)`` for every registered task not yet ``done()``.

    Reads each runner's public ``tasks`` property. ``runners`` defaults to the
    module-level ``RUNNERS``.
    """
    source = list(RUNNERS if runners is None else runners)
    pending: List[Tuple[Any, "asyncio.Task[Any]"]] = []
    for runner in source:
        for task in list(runner.tasks):
            if not task.done():
                pending.append((runner, task))
    return pending


def task_coro_qualname(task: "asyncio.Task[Any]") -> str:
    """The qualname of the coroutine a task wraps (``...._run_enrichment``)."""
    coro = task.get_coro()
    return getattr(coro, "__qualname__", None) or repr(coro)


def format_leak_report(
    nodeid: str, pending: Iterable[Tuple[Any, "asyncio.Task[Any]"]],
) -> str:
    """The pytest.fail message: test nodeid, runner scope, coroutine qualname."""
    lines = [
        f"{nodeid} left pending enrichment task(s); close the scorer/runner "
        "(await scorer.close() / await runner.close()) in teardown (ADR-018):",
    ]
    for runner, task in pending:
        lines.append(
            f"  tenant_id={getattr(runner, '_tenant_id', '?')!r} "
            f"greenhouse_id={getattr(runner, '_greenhouse_id', '?')!r} "
            f"coro={task_coro_qualname(task)}"
        )
    return "\n".join(lines)
