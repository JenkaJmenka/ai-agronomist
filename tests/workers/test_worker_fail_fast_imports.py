"""The queue worker imports every consumer at module load and fails fast.

Before: each consumer import in ``build_bindings`` sat behind
``try/except ImportError``, so a broken transitive import (torch, anthropic,
a renamed symbol) booted a healthy-looking worker whose queue had no consumer
and whose jobs stayed pending forever. Now a broken import stops
``import src.workers.main`` itself, which is the first thing
``docker/start-worker.sh`` (``python -m src.workers.main``) does.
"""

from __future__ import annotations

import importlib
import sys

import pytest

from src.mq.topology import (
    LLM_AI_REVIEW_QUEUE,
    LLM_EXPLAIN_QUEUE,
    LLM_MAP_QUEUE,
    TRAINING_ONLINE_QUEUE,
    TRAINING_RETRAIN_QUEUE,
    UPLOAD_FINALIZE_QUEUE,
    UPLOAD_PORTIONS_QUEUE,
    UPLOAD_PREPARE_QUEUE,
)

# queue -> (consumer module, handler name, terminal-hook name or None when the
# hook lives in src.workers.main itself)
_CONSUMERS = {
    UPLOAD_PORTIONS_QUEUE: ("src.workers.upload_consumer", "handle_upload_portion", None),
    UPLOAD_FINALIZE_QUEUE: ("src.workers.upload_consumer", "handle_upload_finalize", None),
    TRAINING_ONLINE_QUEUE: ("src.workers.training_consumer", "handle_online_portion", None),
    TRAINING_RETRAIN_QUEUE: ("src.workers.retrain_consumer", "handle_retrain_job", None),
    UPLOAD_PREPARE_QUEUE: (
        "src.workers.upload_prepare_consumer",
        "handle_upload_prepare",
        "_terminal_upload_prepare",
    ),
    LLM_EXPLAIN_QUEUE: (
        "src.workers.llm_explain_consumer",
        "handle_llm_explain",
        "_terminal_llm_explain",
    ),
    LLM_MAP_QUEUE: ("src.workers.llm_map_consumer", "handle_llm_map", "_terminal_llm_map"),
    LLM_AI_REVIEW_QUEUE: (
        "src.workers.llm_ai_review_consumer",
        "handle_llm_ai_review",
        "_terminal_llm_ai_review",
    ),
}

_CONSUMER_MODULES = sorted({module for module, _, _ in _CONSUMERS.values()})


def _clear_llm_numeric_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_MAX_SERIES_LEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("module_name", _CONSUMER_MODULES)
def test_every_consumer_module_imports(module_name: str) -> None:
    assert importlib.import_module(module_name) is sys.modules[module_name]


def test_bindings_use_the_consumer_modules_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every queue is bound, each to the handler of its consumer module."""
    _clear_llm_numeric_env(monkeypatch)
    from src.workers import main as worker_main

    by_name = {b.queue_name: b for b in worker_main.build_bindings()}
    assert set(by_name) == set(_CONSUMERS)
    for queue, (module_name, handler_name, hook_name) in _CONSUMERS.items():
        module = importlib.import_module(module_name)
        binding = by_name[queue]
        assert binding.handler is getattr(module, handler_name), queue
        if hook_name is not None:
            assert binding.on_terminal_failure is getattr(module, hook_name), queue
        else:
            assert binding.on_terminal_failure is not None, queue


@pytest.mark.parametrize("module_name", _CONSUMER_MODULES)
def test_broken_consumer_import_stops_worker_import(
    monkeypatch: pytest.MonkeyPatch, module_name: str
) -> None:
    """A consumer that cannot be imported makes the worker fail at boot."""
    # A fresh import of the worker module; monkeypatch puts the original back.
    monkeypatch.delitem(sys.modules, "src.workers.main", raising=False)
    # None in sys.modules makes `from <module> import ...` raise ImportError.
    monkeypatch.setitem(sys.modules, module_name, None)
    with pytest.raises(ImportError):
        importlib.import_module("src.workers.main")


def test_invalid_llm_setting_still_skips_only_llm_queues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one kept degradation (ADR-031 §7) is a settings check, not an import catch."""
    from src.workers.main import build_bindings

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "abc")
    names = {b.queue_name for b in build_bindings()}
    assert names == set(_CONSUMERS) - {LLM_EXPLAIN_QUEUE, LLM_MAP_QUEUE, LLM_AI_REVIEW_QUEUE}
