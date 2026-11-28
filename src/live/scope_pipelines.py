"""One long-lived scoring pipeline per live scope (ADR-014 B2).

Before B2 every anomaly episode built a new ``ComprehensiveInferencePipeline``,
so the diurnal cache, Mahalanobis history, CUSUM and EMA all started cold and
CUSUM/EMA were re-read from ``LearningState`` each time. Now the pipeline for a
``(tenant_id, greenhouse_id)`` scope is created on first use and kept until the
scope stops, is suppressed (wipe / Go Live off), or falls out of a bounded LRU.

State is keyed by scope and never shared between scopes. The state lives in
this process, which deepens the single-replica dependency (CLAUDE.md,
ADR-009 section 0.3).

Runs inside one scope are serialised by a per-scope lock: two enrichment tasks
must not interleave their awaits over one CUSUM accumulator.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)

# TODO(ml-engineer): move to src/config.py as LIVE_SCOPE_PIPELINE_CACHE_SIZE.
# Module constant for now: src/config.py is outside this step's ownership.
MAX_LIVE_SCOPE_PIPELINES: int = 32

ScopeKey = tuple[str, str]


@dataclass
class ScopePipelineState:
    """A scope's pipeline and the lock that serialises runs on it."""

    pipeline: Any
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_states: "OrderedDict[ScopeKey, ScopePipelineState]" = OrderedDict()


def get_scope_pipeline_state(
    tenant_id: str,
    greenhouse_id: str,
    detector: Any,
    factory: Callable[[Any], Any],
) -> ScopePipelineState:
    """Return the scope's state, creating it on first use.

    A different ``detector`` object (a new checkpoint was deployed) replaces
    the pipeline: CUSUM residuals depend on the model that produced them.
    """
    key = (tenant_id, greenhouse_id)
    state = _states.get(key)
    if state is not None and state.pipeline.detector is not detector:
        logger.info("Live scope %s/%s: detector changed, resetting scorer state", *key)
        state = None
    if state is None:
        old = _states.pop(key, None)
        # Keep the existing lock so a run in flight and its successor still
        # exclude each other across the swap.
        state = ScopePipelineState(pipeline=factory(detector))
        if old is not None:
            state.lock = old.lock
        _states[key] = state
        while len(_states) > MAX_LIVE_SCOPE_PIPELINES:
            evicted, _ = _states.popitem(last=False)
            logger.info("Live scope pipeline cache full: evicted %s/%s", *evicted)
    else:
        _states.move_to_end(key)
    return state


def evict_scope_pipeline(tenant_id: str, greenhouse_id: str) -> bool:
    """Drop one scope's state. Other scopes are untouched."""
    return _states.pop((tenant_id, greenhouse_id), None) is not None


def has_scope_pipeline(tenant_id: str, greenhouse_id: str) -> bool:
    return (tenant_id, greenhouse_id) in _states


def clear_scope_pipelines() -> None:
    """Test helper and full-runtime teardown."""
    _states.clear()
