"""Tests for the worker message loop: bindings, dispatch, retry/DLQ routing."""

import inspect
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import MQ_MAX_RETRIES, MQ_PREFETCH_COUNT
from src.mq.schemas import UploadFinalizeMessage
from src.mq.topology import (
    ATTEMPT_HEADER,
    LLM_AI_REVIEW_QUEUE,
    LLM_EXPLAIN_QUEUE,
    LLM_MAP_QUEUE,
    TRAINING_ONLINE_QUEUE,
    TRAINING_RETRAIN_QUEUE,
    UPLOAD_FINALIZE_QUEUE,
    UPLOAD_PORTIONS_QUEUE,
    UPLOAD_PREPARE_QUEUE,
    dlq_queue,
    retry_queue,
)
from src.workers.main import (
    QueueBinding,
    _handle_message,
    _terminal_job_failure,
    _terminal_upload_portion,
    build_bindings,
)


def _incoming(payload: str, attempt: int | None = None) -> MagicMock:
    message = MagicMock()
    message.body = payload.encode()
    message.content_encoding = None
    message.headers = {ATTEMPT_HEADER: attempt} if attempt is not None else {}
    message.ack = AsyncMock()
    return message


def _binding(handler, on_terminal_failure=None) -> QueueBinding:
    return QueueBinding(
        queue_name=UPLOAD_FINALIZE_QUEUE,
        schema=UploadFinalizeMessage,
        handler=handler,
        on_terminal_failure=on_terminal_failure,
    )


# Every LLM_* variable LlmSettings.from_env parses as a number: a malformed
# value in any of them makes from_env raise ValueError.
_LLM_NUMERIC_ENV = (
    "LLM_TIMEOUT_SECONDS",
    "LLM_MAX_RETRIES",
    "LLM_MAX_OUTPUT_TOKENS",
    "LLM_MAX_SERIES_LEN",
    "LLM_DAILY_CALLS_PER_TENANT",
    "LLM_EXPLAIN_MAX_PER_UPLOAD",
    "LLM_LIVE_SETTLE_SECONDS",
)


def _clear_llm_numeric_env(monkeypatch) -> None:
    for name in _LLM_NUMERIC_ENV:
        monkeypatch.delenv(name, raising=False)


class TestBuildBindings:
    def test_all_queues_bound(self, monkeypatch):
        _clear_llm_numeric_env(monkeypatch)
        bindings = build_bindings()
        names = [b.queue_name for b in bindings]
        assert names == [
            UPLOAD_PORTIONS_QUEUE,
            UPLOAD_FINALIZE_QUEUE,
            TRAINING_ONLINE_QUEUE,
            TRAINING_RETRAIN_QUEUE,
            UPLOAD_PREPARE_QUEUE,
            LLM_EXPLAIN_QUEUE,
            LLM_MAP_QUEUE,
            LLM_AI_REVIEW_QUEUE,
        ]

    def test_llm_explain_handler_timeout_covers_retries_and_backoff(self, monkeypatch):
        from src.api.services.llm import gateway
        from src.api.services.llm.settings import LlmSettings
        from src.config import MQ_HANDLER_TIMEOUT_SECONDS
        from src.workers.main import LLM_EXPLAIN_HANDLER_MARGIN_SECONDS

        _clear_llm_numeric_env(monkeypatch)
        # Non-default values whose worst case exceeds MQ_HANDLER_TIMEOUT_SECONDS,
        # so a binding that ignores the environment gets a different deadline.
        monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "250")
        monkeypatch.setenv("LLM_MAX_RETRIES", "3")

        s = LlmSettings.from_env()
        assert (s.timeout_seconds, s.max_retries) == (250.0, 3)
        worst = s.timeout_seconds * (s.max_retries + 1) + gateway.DEFAULT_BACKOFF_BASE_S * (
            2**s.max_retries - 1
        )
        # Precondition: the environment decides the deadline, not the floor.
        assert worst + LLM_EXPLAIN_HANDLER_MARGIN_SECONDS > MQ_HANDLER_TIMEOUT_SECONDS
        defaults = LlmSettings()
        default_worst = defaults.timeout_seconds * (
            defaults.max_retries + 1
        ) + gateway.DEFAULT_BACKOFF_BASE_S * (2**defaults.max_retries - 1)
        assert worst != default_worst

        by_name = {b.queue_name: b for b in build_bindings()}
        assert LLM_EXPLAIN_QUEUE in by_name
        assert by_name[LLM_EXPLAIN_QUEUE].handler_timeout == max(
            MQ_HANDLER_TIMEOUT_SECONDS, worst + LLM_EXPLAIN_HANDLER_MARGIN_SECONDS
        )

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("LLM_TIMEOUT_SECONDS", "abc"),
            ("LLM_MAX_RETRIES", "x"),
            ("LLM_MAX_SERIES_LEN", "1.5"),
        ],
    )
    def test_invalid_llm_setting_skips_only_the_llm_binding(
        self, monkeypatch, caplog, name, value
    ):
        """ADR-031 §7: one malformed LLM_* setting drops llm.explain only; the
        upload/training consumers still start, and the skip is logged."""
        _clear_llm_numeric_env(monkeypatch)
        monkeypatch.setenv(name, value)

        with caplog.at_level(logging.WARNING, logger="worker.main"):
            bindings = build_bindings()

        assert [b.queue_name for b in bindings] == [
            UPLOAD_PORTIONS_QUEUE,
            UPLOAD_FINALIZE_QUEUE,
            TRAINING_ONLINE_QUEUE,
            TRAINING_RETRAIN_QUEUE,
            UPLOAD_PREPARE_QUEUE,
        ]
        errors = [r for r in caplog.records if r.levelno == logging.ERROR]
        assert len(errors) == 1
        assert errors[0].name == "worker.main"
        assert LLM_EXPLAIN_QUEUE in errors[0].getMessage()
        assert LLM_MAP_QUEUE in errors[0].getMessage()

    def test_llm_map_timeout_equals_llm_explain_timeout(self, monkeypatch):
        from src.config import MQ_HANDLER_TIMEOUT_SECONDS
        from src.workers.main import _llm_explain_handler_timeout

        _clear_llm_numeric_env(monkeypatch)
        # A worst case above the floor, so both deadlines come from the settings.
        monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "250")
        monkeypatch.setenv("LLM_MAX_RETRIES", "3")
        expected = _llm_explain_handler_timeout()
        assert expected > MQ_HANDLER_TIMEOUT_SECONDS

        by_name = {b.queue_name: b for b in build_bindings()}
        assert by_name[LLM_MAP_QUEUE].handler_timeout == by_name[LLM_EXPLAIN_QUEUE].handler_timeout
        assert by_name[LLM_MAP_QUEUE].handler_timeout == expected

    def test_gateway_default_backoff_is_the_shared_constant(self):
        from src.api.services.llm import gateway
        from src.api.services.llm.settings import LlmSettings

        param = inspect.signature(gateway.LlmGateway.__init__).parameters["backoff_base_s"]
        assert param.default is not inspect.Parameter.empty
        assert param.default == gateway.DEFAULT_BACKOFF_BASE_S
        gw = gateway.LlmGateway(LlmSettings())
        assert gw._backoff_base_s == gateway.DEFAULT_BACKOFF_BASE_S

    def test_retrain_uses_prefetch_one(self):
        by_name = {b.queue_name: b for b in build_bindings()}
        assert by_name[TRAINING_RETRAIN_QUEUE].prefetch == 1
        assert by_name[UPLOAD_PORTIONS_QUEUE].prefetch == MQ_PREFETCH_COUNT

    def test_prepare_binding_is_long_running_prefetch_one(self):
        from src.config import MQ_PREPARE_HANDLER_TIMEOUT_SECONDS

        by_name = {b.queue_name: b for b in build_bindings()}
        prepare = by_name[UPLOAD_PREPARE_QUEUE]
        assert prepare.prefetch == 1
        assert prepare.handler_timeout == MQ_PREPARE_HANDLER_TIMEOUT_SECONDS


class TestHandleMessage:
    async def test_success_path_acks(self):
        handler = AsyncMock()
        message = _incoming(json.dumps({"job_id": "j1"}))
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json", new=AsyncMock()
        ) as publish:
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(_binding(handler), message)
        handler.assert_awaited_once()
        message.ack.assert_awaited_once()
        publish.assert_not_awaited()

    async def test_failure_republishes_to_retry_with_incremented_attempt(self):
        handler = AsyncMock(side_effect=RuntimeError("boom"))
        message = _incoming(json.dumps({"job_id": "j1"}), attempt=0)
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json", new=AsyncMock()
        ) as publish:
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(_binding(handler), message)
        publish.assert_awaited_once()
        routing_key = publish.await_args.args[0]
        assert routing_key == retry_queue(UPLOAD_FINALIZE_QUEUE)
        assert publish.await_args.kwargs["attempt"] == 1
        message.ack.assert_awaited_once()  # original message always acked

    async def test_exhausted_retries_route_to_dlq_and_fire_terminal_hook(self):
        handler = AsyncMock(side_effect=RuntimeError("boom"))
        terminal = AsyncMock()
        message = _incoming(json.dumps({"job_id": "j1"}), attempt=MQ_MAX_RETRIES - 1)
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json", new=AsyncMock()
        ) as publish:
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(_binding(handler, terminal), message)
        assert publish.await_args.args[0] == dlq_queue(UPLOAD_FINALIZE_QUEUE)
        terminal.assert_awaited_once()
        # (db, parsed, error, attempt)
        assert terminal.await_args.args[2] == "boom"
        assert terminal.await_args.args[3] == MQ_MAX_RETRIES
        message.ack.assert_awaited_once()

    async def test_terminal_hook_failure_still_acks(self):
        handler = AsyncMock(side_effect=RuntimeError("boom"))
        terminal = AsyncMock(side_effect=RuntimeError("hook down"))
        message = _incoming(json.dumps({"job_id": "j1"}), attempt=MQ_MAX_RETRIES - 1)
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json", new=AsyncMock()
        ):
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(_binding(handler, terminal), message)
        message.ack.assert_awaited_once()

    async def test_unparseable_message_moves_to_dlq_and_acks(self):
        """Poison messages must never stay unacked — with prefetch=N, N of
        them permanently starve the consumer channel."""
        handler = AsyncMock()
        message = _incoming(json.dumps({"not_the_schema": True}))
        with patch("src.workers.main.publish_raw", new=AsyncMock()) as publish_raw:
            await _handle_message(_binding(handler), message)
        handler.assert_not_awaited()
        publish_raw.assert_awaited_once()
        assert publish_raw.await_args.args[0] == dlq_queue(UPLOAD_FINALIZE_QUEUE)
        message.ack.assert_awaited_once()

    async def test_unparseable_message_acked_even_when_dlq_publish_fails(self):
        handler = AsyncMock()
        message = _incoming(b"\x00garbage".decode("latin1"))
        with patch(
            "src.workers.main.publish_raw", new=AsyncMock(side_effect=RuntimeError("down"))
        ):
            await _handle_message(_binding(handler), message)
        message.ack.assert_awaited_once()

    async def test_retry_publish_failure_requeues_instead_of_starving(self):
        handler = AsyncMock(side_effect=RuntimeError("boom"))
        message = _incoming(json.dumps({"job_id": "j1"}), attempt=0)
        message.reject = AsyncMock()
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json",
            new=AsyncMock(side_effect=RuntimeError("broker down")),
        ):
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(_binding(handler), message)
        message.reject.assert_awaited_once_with(requeue=True)
        message.ack.assert_not_awaited()


class TestTerminalHooks:
    async def test_upload_portion_hook_records_failure(self):
        msg = MagicMock(job_id="j1", portion_idx=4)
        with patch(
            "src.workers.upload_consumer.record_portion_failure", new=AsyncMock()
        ) as record:
            await _terminal_upload_portion("db", msg, "err", 3)
        record.assert_awaited_once_with(
            "db", job_id="j1", portion_idx=4, error="err", attempt=3
        )

    async def test_job_failure_hook_sets_failed_status(self):
        msg = MagicMock(job_id="j9")
        with patch("src.db.jobs.set_job_result", new=AsyncMock()) as set_result:
            await _terminal_job_failure("db", msg, "err", 3)
        set_result.assert_awaited_once_with("db", "j9", status="failed", error="err")


class TestHandlerTimeout:
    async def test_hung_handler_times_out_to_retry(self):
        """A wedged handler (e.g. a hung DB call) must become a retry, never a
        silent prefetch-window jam — observed in production as a worker that
        consumed nothing for 26 minutes."""
        import asyncio

        async def hang(parsed, db):
            await asyncio.sleep(3600)

        binding = QueueBinding(
            queue_name=UPLOAD_FINALIZE_QUEUE,
            schema=UploadFinalizeMessage,
            handler=hang,
            handler_timeout=0.05,
        )
        message = _incoming(json.dumps({"job_id": "j1"}), attempt=0)
        with patch("src.workers.main.AsyncSessionLocal") as session_factory, patch(
            "src.workers.main.publish_json", new=AsyncMock()
        ) as publish:
            session_factory.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            session_factory.return_value.__aexit__ = AsyncMock(return_value=False)
            await _handle_message(binding, message)
        assert publish.await_args.args[0] == retry_queue(UPLOAD_FINALIZE_QUEUE)
        message.ack.assert_awaited_once()

    def test_retrain_binding_gets_long_timeout(self):
        from src.config import MQ_RETRAIN_HANDLER_TIMEOUT_SECONDS

        by_name = {b.queue_name: b for b in build_bindings()}
        assert by_name[TRAINING_RETRAIN_QUEUE].handler_timeout == MQ_RETRAIN_HANDLER_TIMEOUT_SECONDS


class TestTransportWatchdog:
    def test_transport_dead_detection(self):
        from src.workers.main import _transport_dead

        conn = MagicMock(is_closed=False)
        live = MagicMock(is_closed=False)
        dead = MagicMock(is_closed=True)
        assert not _transport_dead(conn, [live, live])
        assert _transport_dead(conn, [live, dead])
        assert _transport_dead(MagicMock(is_closed=True), [live])
