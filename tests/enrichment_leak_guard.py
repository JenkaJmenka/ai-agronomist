"""Detect enrichment tasks a test leaves pending (ADR-018).

``EnrichmentRunner.spawn`` starts ``_run_enrichment`` with
``asyncio.create_task``; only ``EnrichmentRunner.close()`` cancels and awaits
it. A test that drops a runner without closing it leaves the task pending on a
loop that pytest-asyncio (or the test itself) then closes. Python reclaims the
orphan later, at an arbitrary point in some other test.

The guard has two rules (ADR-018 §3):

* 3a, pending task -- ``pending_enrichment_tasks`` returns the registered
  runners' tasks that are not ``done()``. ``RUNNERS`` is a ``weakref.WeakSet``
  of runners built during the current test (wrapped ``__init__``).
* 3b, spawned but never closed -- ``unclosed_spawned_runners`` returns every
  runner whose real ``spawn`` returned and whose ``close()`` has not completed
  since. ``SPAWNED`` holds those runners by STRONG reference so GC cannot drop
  one before teardown. Needed because pytest-asyncio closes its own loop (and
  cancels the task) before this guard runs, and finished tasks remove
  themselves from ``tasks``: 3a alone is order- and GC-dependent.

``install`` wraps ``EnrichmentRunner.__init__``, ``spawn`` and ``close`` through
a monkeypatch. A test that patches ``spawn`` out replaces the wrapper while
patched, so a mocked spawn creates no task and marks nothing. The spawned and
closed flags are test-side attributes set on the instance; nothing under
``src/`` changes.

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
# Runners whose real spawn returned during the current test (strong refs).
SPAWNED: List[Any] = []

# Test-side instance attributes set by the spawn/close wrappers.
SPAWNED_ATTR = "_leak_guard_spawned"
CLOSED_ATTR = "_leak_guard_closed"

SPAWNED_NOT_CLOSED = "spawned but never closed"


def reset() -> None:
    """Forget every registered and spawned runner (start and end of each test)."""
    RUNNERS.clear()
    SPAWNED.clear()


def install(
    monkeypatch: Any,
    registry: "Optional[weakref.WeakSet[Any]]" = None,
    spawned: Optional[List[Any]] = None,
) -> None:
    """Wrap ``EnrichmentRunner.__init__``, ``spawn`` and ``close``.

    ``__init__`` adds each new runner to ``registry`` (rule 3a). ``spawn``
    marks the runner spawned and not closed, and appends it to ``spawned``,
    only after the original returns (a raising spawn marks nothing). ``close``
    marks the runner closed only after the original ``close()`` returns
    (rule 3b). ``monkeypatch`` undoes every wrap at the end of the test.
    ``registry`` and ``spawned`` default to ``RUNNERS`` and ``SPAWNED``.
    """
    from src.live.enrichment import EnrichmentRunner

    target = RUNNERS if registry is None else registry
    spawned_list = SPAWNED if spawned is None else spawned
    original_init = EnrichmentRunner.__init__
    original_spawn = EnrichmentRunner.spawn
    original_close = EnrichmentRunner.close

    @functools.wraps(original_init)
    def _registering_init(self: Any, *args: Any, **kwargs: Any) -> None:
        original_init(self, *args, **kwargs)
        target.add(self)

    @functools.wraps(original_spawn)
    def _marking_spawn(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = original_spawn(self, *args, **kwargs)
        setattr(self, SPAWNED_ATTR, True)
        setattr(self, CLOSED_ATTR, False)
        if not any(runner is self for runner in spawned_list):
            spawned_list.append(self)
        return result

    @functools.wraps(original_close)
    async def _marking_close(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = await original_close(self, *args, **kwargs)
        setattr(self, CLOSED_ATTR, True)
        return result

    monkeypatch.setattr(EnrichmentRunner, "__init__", _registering_init)
    monkeypatch.setattr(EnrichmentRunner, "spawn", _marking_spawn)
    monkeypatch.setattr(EnrichmentRunner, "close", _marking_close)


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


def unclosed_spawned_runners(runners: Optional[Iterable[Any]] = None) -> List[Any]:
    """Return every runner marked spawned whose closed flag is False (rule 3b).

    ``runners`` defaults to the per-test strong list ``SPAWNED``.
    """
    source = list(SPAWNED if runners is None else runners)
    return [
        runner for runner in source
        if getattr(runner, SPAWNED_ATTR, False)
        and not getattr(runner, CLOSED_ATTR, True)
    ]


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


def format_unclosed_report(nodeid: str, runners: Iterable[Any]) -> str:
    """The rule-3b message: one line per runner, nodeid and runner scope."""
    return "\n".join(
        f"{nodeid}: EnrichmentRunner "
        f"tenant_id={getattr(runner, '_tenant_id', '?')!r} "
        f"greenhouse_id={getattr(runner, '_greenhouse_id', '?')!r} "
        f"{SPAWNED_NOT_CLOSED}; await scorer.close() / await runner.close() "
        "in teardown (ADR-018 rule 3b)"
        for runner in runners
    )
