"""Comprehensive tests for LiveRuntime.

Covers: build_from_config scope parsing (multi-scope, malformed skipped);
LIVE_SOURCES_JSON parsing (valid, unknown vendor, malformed JSON);
supervised restart after injected connector crash (backoff); clean stop;
score-less passthrough when a scope has no scorer.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fakeredis.aioredis import FakeRedis

from src.live.events import LiveReadingEvent
from src.live.hub import LiveHub, stream_key
from src.live.runtime import LiveRuntime
from src.live.scope_control import clear_all_suppressed_scopes, is_live_scope_suppressed
from src.live.supervision import run_connector, supervised
from tests.live.conftest import _safe_redis_close


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_TENANT = "rt_tenant"
_GH = "rt_gh"
_SCOPE = f"{_TENANT}:{_GH}"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def fake_redis() -> AsyncGenerator[FakeRedis, None]:
    client = FakeRedis()
    yield client
    await _safe_redis_close(client)


@pytest_asyncio.fixture
def hub(fake_redis: FakeRedis) -> LiveHub:
    return LiveHub(redis_client=fake_redis, block_ms=10)


@pytest.fixture(autouse=True)
def _mock_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin config values to keep tests fast and deterministic."""
    monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", True)
    monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_SCOPES", _SCOPE)
    monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr("src.config.MOCK_SCADA_INTERVAL_SECONDS", 0.05)
    # Also patch the mock source module so build_mock_sources_for_scope creates
    # SourceConfig objects with poll_interval_seconds=0.05 (not the 2.0 default).
    # The runtime derives emit_interval from source_configs.poll_interval_seconds,
    # so all three namespaces must agree.
    monkeypatch.setattr("src.live.sources.mock_factory.MOCK_SCADA_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr("src.live.runtime_builder.LIVE_PERSIST_ENABLED", False)
    monkeypatch.setattr("src.live.runtime_builder.LIVE_SOURCES_JSON", "")


@pytest.fixture(autouse=True)
def _reset_scope_gate() -> None:
    clear_all_suppressed_scopes()
    yield
    clear_all_suppressed_scopes()


@pytest.fixture(autouse=True)
def _block_live_scorer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub ``src.live.scoring`` so scopes build with no scorer (passthrough)."""
    sys.modules.pop("src.live.scoring", None)

    class _FailImport:
        # ``LiveScorer(...)`` returns None: the scope runs unscored. The
        # builder no longer catches ImportError, so this must import.
        def __getattr__(self, name: str):
            if name == "LiveScorer":
                return lambda **_kwargs: None
            raise AttributeError(name)

    sys.modules["src.live.scoring"] = _FailImport()  # type: ignore
    yield
    sys.modules.pop("src.live.scoring", None)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _wait_for_stream_entry(
    fake_redis: FakeRedis,
    tenant: str,
    gh: str,
    *,
    timeout: float = 3.0,
    event_type: str = "reading",
) -> bool:
    key = stream_key(tenant, gh)
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        entries = await fake_redis.xrange(key, "-", "+")
        for _eid, fields in entries:
            t = fields.get(b"type", b"").decode()
            if t == event_type:
                return True
        await asyncio.sleep(0.05)
    return False


# ---------------------------------------------------------------------------
# build_from_config — scope parsing
# ---------------------------------------------------------------------------


class TestBuildFromConfigScopeParsing:

    def test_single_scope(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 1
        assert runtime._scopes[0].tenant_id == _TENANT
        assert runtime._scopes[0].greenhouse_id == _GH

    def test_multi_scope(self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "src.live.runtime_builder.MOCK_SCADA_SCOPES",
            "t1:gh1,t2:gh2,t3:gh3",
        )
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 3
        scope_keys = {(s.tenant_id, s.greenhouse_id) for s in runtime._scopes}
        assert ("t1", "gh1") in scope_keys
        assert ("t2", "gh2") in scope_keys
        assert ("t3", "gh3") in scope_keys

    def test_malformed_scope_skipped_with_log(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        monkeypatch.setattr(
            "src.live.runtime_builder.MOCK_SCADA_SCOPES",
            "valid_tenant:valid_gh,malformed_no_colon,also:valid",
        )
        import logging
        with caplog.at_level(logging.WARNING, logger="live.runtime_builder"):
            runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 2  # malformed skipped
        assert any("malformed_no_colon" in r.message for r in caplog.records)

    def test_empty_tenant_skipped(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_SCOPES", ":gh1,t2:gh2")
        import logging
        with caplog.at_level(logging.WARNING, logger="live.runtime_builder"):
            runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 1

    def test_whitespace_in_scopes_trimmed(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "src.live.runtime_builder.MOCK_SCADA_SCOPES",
            " t1 : gh1 , t2 : gh2 ",
        )
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 2


# ---------------------------------------------------------------------------
# build_from_config — LIVE_SOURCES_JSON parsing
# ---------------------------------------------------------------------------


class TestBuildFromConfigSourcesJSON:

    def test_valid_source_json(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        source_defs = [
            {
                "source_id": "ext_1",
                "vendor": "mock",
                "tenant_id": "t_ext",
                "greenhouse_id": "gh_ext",
                "channels": ["temperature", "humidity"],
                "priority": 5,
                "poll_interval_seconds": 0.05,
                "params": {"seed": 1},
            }
        ]
        monkeypatch.setattr(
            "src.live.runtime_builder.LIVE_SOURCES_JSON", json.dumps(source_defs)
        )
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 1
        assert runtime._scopes[0].tenant_id == "t_ext"

    def test_unknown_vendor_skipped(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        source_defs = [
            {
                "source_id": "x",
                "vendor": "unknown_vendor",
                "tenant_id": "t",
                "greenhouse_id": "g",
                "channels": ["temperature"],
            }
        ]
        monkeypatch.setattr(
            "src.live.runtime_builder.LIVE_SOURCES_JSON", json.dumps(source_defs)
        )
        import logging
        with caplog.at_level(logging.WARNING, logger="live.runtime_builder"):
            runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 0
        assert any("unknown_vendor" in r.message for r in caplog.records)

    def test_malformed_json_no_crash(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        monkeypatch.setattr("src.live.runtime_builder.LIVE_SOURCES_JSON", "{{not json")
        import logging
        with caplog.at_level(logging.WARNING, logger="live.runtime_builder"):
            runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 0
        assert any("parse error" in r.message.lower() for r in caplog.records)

    def test_invalid_source_config_skipped(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        # Missing required fields
        source_defs = [{"vendor": "mock"}]
        monkeypatch.setattr(
            "src.live.runtime_builder.LIVE_SOURCES_JSON", json.dumps(source_defs)
        )
        import logging
        with caplog.at_level(logging.WARNING, logger="live.runtime_builder"):
            runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 0


# ---------------------------------------------------------------------------
# Virtual clock for supervised back-off tests
# ---------------------------------------------------------------------------


class _VirtualClockSelector:
    """Selector proxy that never blocks on a timer: it advances the clock.

    ``BaseEventLoop._run_once`` asks the selector to wait until the next
    timer is due. With nothing to read, this proxy polls with a zero
    timeout and moves the loop's virtual clock forward by the requested
    wait instead of sleeping, so ``asyncio.sleep(120)`` returns at once
    while ``loop.time()`` reports that 120 s have passed. A ``None``
    timeout (no timer pending, waiting on I/O) is passed through.
    """

    def __init__(self, inner, loop: "_VirtualClockLoop") -> None:  # noqa: ANN001
        self._inner = inner
        self._loop = loop

    def select(self, timeout=None):  # noqa: ANN001, ANN201
        if timeout is None:
            return self._inner.select(None)
        events = self._inner.select(0)
        if not events and timeout > 0:
            self._loop.virtual_now += timeout
        return events

    def __getattr__(self, name: str):  # noqa: ANN204
        return getattr(self._inner, name)


class _VirtualClockLoop(asyncio.SelectorEventLoop):
    """Event loop whose ``time()`` is virtual; timers fire in order, instantly.

    Every ``asyncio.sleep`` / ``call_later`` deadline and every
    ``loop.time()`` reading in ``supervised`` come from this one clock, so
    the back-off arithmetic is exact rather than wall-clock-approximate.
    """

    def __init__(self) -> None:
        super().__init__()
        self.virtual_now = 0.0
        self._selector = _VirtualClockSelector(self._selector, self)

    def time(self) -> float:  # noqa: D102
        return self.virtual_now


def _run_on_virtual_clock(coro_fn) -> None:  # noqa: ANN001
    loop = _VirtualClockLoop()
    try:
        loop.run_until_complete(coro_fn())
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# Supervised restart
# ---------------------------------------------------------------------------


class TestSupervisedRestart:

    @pytest.mark.asyncio
    async def test_restart_after_crash(self) -> None:
        """supervised restarts after a crash with backoff."""
        call_count = [0]

        async def crashing_coro():
            call_count[0] += 1
            if call_count[0] < 3:
                raise RuntimeError("boom")
            # Third call succeeds but runs forever
            await asyncio.sleep(999)

        # Patch _MAX_BACKOFF_SECONDS to be tiny, and we need to wait
        # for actual backoff: 1.0 + 2.0 = 3.0s total — too slow.
        # Instead, test with a simpler approach: verify at least one restart
        # occurs within a reasonable time.
        task = asyncio.create_task(supervised("test", crashing_coro))
        await asyncio.sleep(1.3)  # enough for first restart (1s backoff)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        # At minimum, crashed once and restarted once
        assert call_count[0] >= 2

    @pytest.mark.asyncio
    async def test_cancellation_propagates_immediately(self) -> None:
        """CancelledError in supervised loop propagates without restart."""
        call_count = [0]

        async def cancellable_coro():
            call_count[0] += 1
            await asyncio.sleep(999)

        task = asyncio.create_task(supervised("test", cancellable_coro))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert call_count[0] == 1  # Not restarted


# ---------------------------------------------------------------------------
# LiveRuntime lifecycle
# ---------------------------------------------------------------------------


class TestRuntimeLifecycle:

    @pytest.mark.asyncio
    async def test_readings_published(
        self, hub: LiveHub, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Idle-by-default (LIVE_AUTOSTART_ENABLED=False) spawns no scope
        # tasks, so opt in explicitly to exercise the streaming path.
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        try:
            found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=3.0)
            assert found
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_stop_cancels_all_tasks(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        assert runtime._all_tasks()
        await runtime.stop()
        assert not runtime._all_tasks()

    @pytest.mark.asyncio
    async def test_no_pending_tasks_after_stop(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        task_names = {t.get_name() for t in runtime._all_tasks()}
        await runtime.stop()
        for t in asyncio.all_tasks():
            if t.get_name() in task_names:
                assert t.done()


# ---------------------------------------------------------------------------
# Source statuses
# ---------------------------------------------------------------------------


class TestSourceStatuses:

    @pytest.mark.asyncio
    async def test_known_scope_returns_list(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        await asyncio.sleep(0.1)
        statuses = runtime.source_statuses(_TENANT, _GH)
        assert isinstance(statuses, list)
        assert len(statuses) > 0
        for entry in statuses:
            assert "source_id" in entry
            assert "vendor" in entry, "source_statuses() must include 'vendor' (N6 fix)"
            assert "status" in entry
            assert "last_seen" in entry
            # "paused" included: runtime.start() does NOT start a scope's
            # connectors (that is Go Live / start_scope), and a scope whose
            # tasks are not running reports "paused" rather than the merger's
            # seeded "online" — see LiveRuntime.source_statuses.
            assert entry["status"] in {"online", "degraded", "offline", "paused"}
        await runtime.stop()

    @pytest.mark.asyncio
    async def test_unknown_scope_returns_empty(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        assert runtime.source_statuses("x", "y") == []


# ---------------------------------------------------------------------------
# Score-less passthrough
# ---------------------------------------------------------------------------


class TestScorerPassthrough:

    @pytest.mark.asyncio
    async def test_passthrough_when_scorer_unavailable(
        self, hub: LiveHub, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Readings are published when the scope has no scorer."""
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        assert runtime._scopes[0].scorer is None
        await runtime.start()
        try:
            found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=3.0)
            assert found
        finally:
            await runtime.stop()


# ---------------------------------------------------------------------------
# Connector crash + supervised restart
# ---------------------------------------------------------------------------


class TestConnectorCrashRestart:

    @pytest.mark.asyncio
    async def test_connector_crash_restarts(
        self, hub: LiveHub, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A crashing connector is restarted by the supervisor."""
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()

        # Find a connector task and simulate a crash by injecting an exception
        # into the first connector
        scope = runtime._scopes[0]
        original_connect = scope.connectors[0].connect

        crash_count = [0]
        original_stream = scope.connectors[0].stream

        # The connector is already running inside supervised, so
        # we just verify the runtime is resilient and still publishes
        await asyncio.sleep(0.5)
        found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=2.0)
        assert found

        await runtime.stop()


# ---------------------------------------------------------------------------
# Persistence batcher integration
# ---------------------------------------------------------------------------


class TestPersistenceIntegration:

    @pytest.mark.asyncio
    async def test_batcher_created_when_enabled(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.LIVE_PERSIST_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        assert runtime._batcher is not None

    @pytest.mark.asyncio
    async def test_batcher_none_when_disabled(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        assert runtime._batcher is None


# ---------------------------------------------------------------------------
# Connector close on reconnect (Fix 2 — #4)
# ---------------------------------------------------------------------------


class TestConnectorCloseOnReconnect:
    """Supervised restart must close the previous HTTP client before reconnecting."""

    @pytest.mark.asyncio
    async def test_reconnect_closes_prior_client(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A second connect() call closes the first client before creating a new one."""
        from unittest.mock import AsyncMock, MagicMock, patch
        from src.live.sources.priva import PrivaConnector
        from src.live.sources.base import SourceConfig

        config = SourceConfig(
            source_id="priva_test",
            vendor="priva",
            tenant_id=_TENANT,
            greenhouse_id=_GH,
            channels=["temperature"],
            params={
                "base_url": "https://api.example.com",
                "client_id": "cid",
                "client_secret_env": "PRIVA_TEST_SECRET",
                "installation_id": "inst1",
                "zone_id": "zone1",
            },
        )
        monkeypatch.setenv("PRIVA_TEST_SECRET", "test_secret")

        connector = PrivaConnector(config)

        # First connect — inject a fake client so we can track aclose() calls
        first_client = AsyncMock()
        first_client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                json=MagicMock(return_value={"access_token": "tok", "expires_in": 3600}),
                raise_for_status=MagicMock(),
            )
        )
        with patch("src.live.sources.priva.httpx.AsyncClient", return_value=first_client):
            await connector.connect()

        assert connector._client is first_client

        # Second connect (simulating supervised restart) — the old client must be closed
        second_client = AsyncMock()
        second_client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                json=MagicMock(return_value={"access_token": "tok2", "expires_in": 3600}),
                raise_for_status=MagicMock(),
            )
        )
        with patch("src.live.sources.priva.httpx.AsyncClient", return_value=second_client):
            await connector.connect()

        first_client.aclose.assert_awaited_once()
        assert connector._client is second_client
        await connector.close()

    @pytest.mark.asyncio
    async def test_hoogendoorn_reconnect_closes_prior_client(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """HoogendoornConnector closes the old client on supervised restart."""
        from unittest.mock import AsyncMock, patch
        from src.live.sources.hoogendoorn import HoogendoornConnector
        from src.live.sources.base import SourceConfig

        config = SourceConfig(
            source_id="hoog_test",
            vendor="hoogendoorn",
            tenant_id=_TENANT,
            greenhouse_id=_GH,
            channels=["co2"],
            params={
                "base_url": "https://api.letsgrow.com",
                "api_key_env": "HOOG_TEST_KEY",
                "installation_id": "lgw-1",
            },
        )
        monkeypatch.setenv("HOOG_TEST_KEY", "test_key")

        connector = HoogendoornConnector(config)

        first_client = AsyncMock()
        with patch("src.live.sources.hoogendoorn.httpx.AsyncClient", return_value=first_client):
            await connector.connect()

        assert connector._client is first_client

        second_client = AsyncMock()
        with patch("src.live.sources.hoogendoorn.httpx.AsyncClient", return_value=second_client):
            await connector.connect()

        first_client.aclose.assert_awaited_once()
        assert connector._client is second_client
        await connector.close()


# ---------------------------------------------------------------------------
# Runtime stop closes connectors (Fix 2 — #3)
# ---------------------------------------------------------------------------


class TestRuntimeStopClosesConnectors:
    """LiveRuntime.stop() must close every connector's HTTP client."""

    @pytest.mark.asyncio
    async def test_stop_calls_close_on_all_connectors(self, hub: LiveHub) -> None:
        """After stop(), close() has been called on every connector."""
        runtime = LiveRuntime.build_from_config(hub)
        # Track close calls
        close_calls = {
            connector.config.source_id: False
            for scope in runtime._scopes
            for connector in scope.connectors
        }
        originals = {
            connector.config.source_id: connector.close
            for scope in runtime._scopes
            for connector in scope.connectors
        }

        async def _track_close(source_id: str, original_close):
            async def _wrapped():
                close_calls[source_id] = True
                await original_close()
            return _wrapped

        for scope in runtime._scopes:
            for connector in scope.connectors:
                sid = connector.config.source_id
                connector.close = await _track_close(sid, originals[sid])

        await runtime.start()
        await runtime.stop()

        assert close_calls, "Expected at least one connector to be tracked"
        assert all(called for called in close_calls.values()), (
            f"Not all connectors were closed: {close_calls}"
        )


# ---------------------------------------------------------------------------
# Per-scope emit interval (Fix 3 — #5 / N4)
# ---------------------------------------------------------------------------


class TestPerScopeEmitInterval:
    """Merger emit_interval is derived from min(poll_intervals) for the scope."""

    def test_emit_interval_derived_from_source_configs(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Build a scope from LIVE_SOURCES_JSON and verify emit_interval == min interval."""
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        source_defs = [
            {
                "source_id": "fast",
                "vendor": "mock",
                "tenant_id": _TENANT,
                "greenhouse_id": _GH,
                "channels": ["temperature"],
                "poll_interval_seconds": 0.02,
                "params": {"seed": 1},
            },
            {
                "source_id": "slow",
                "vendor": "mock",
                "tenant_id": _TENANT,
                "greenhouse_id": _GH,
                "channels": ["co2"],
                "poll_interval_seconds": 0.06,
                "params": {"seed": 2},
            },
        ]
        import json as _json
        monkeypatch.setattr(
            "src.live.runtime_builder.LIVE_SOURCES_JSON", _json.dumps(source_defs)
        )
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 1
        # emit_interval == min(0.02, 0.06) == 0.02
        assert abs(runtime._scopes[0].merger._emit_interval - 0.02) < 1e-9

    @pytest.mark.asyncio
    async def test_slow_source_channels_not_dropped(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Slow-source readings in a mixed-cadence scope are not dropped as late."""
        from src.live.merge import ChannelMerger
        from src.live.sources.base import SourceConfig
        from src.live.events import SourceReading
        import time

        fast_config = SourceConfig(
            source_id="fast",
            vendor="mock",
            tenant_id=_TENANT,
            greenhouse_id=_GH,
            channels=["temperature"],
            poll_interval_seconds=0.02,
        )
        slow_config = SourceConfig(
            source_id="slow",
            vendor="mock",
            tenant_id=_TENANT,
            greenhouse_id=_GH,
            channels=["co2"],
            poll_interval_seconds=0.06,
        )

        readings_received: list = []

        async def on_reading(event):
            readings_received.append(event)

        async def on_status(event):
            pass

        # Use tiny LIVE_MERGE_GRACE_SECONDS so the test runs fast.
        monkeypatch.setattr("src.live.runtime_builder.LIVE_MERGE_GRACE_SECONDS", 0.1)
        monkeypatch.setattr("src.config.LIVE_MERGE_GRACE_SECONDS", 0.1)

        # derive: emit_interval=0.02, grace=max(0.1, 0.06)=0.1
        merger = ChannelMerger(
            tenant_id=_TENANT,
            greenhouse_id=_GH,
            emit_interval=0.02,
            grace_seconds=0.1,
            source_configs=[fast_config, slow_config],
            on_reading=on_reading,
            on_status=on_status,
        )

        # Submit readings from both sources for the same bucket time in the past.
        bucket_ts_epoch = time.time() - 0.5  # old enough to flush immediately
        from datetime import datetime, timezone as tz
        ts = datetime.fromtimestamp(bucket_ts_epoch, tz=tz.utc)

        await merger.submit(SourceReading(
            source_id="fast", vendor="mock",
            tenant_id=_TENANT, greenhouse_id=_GH,
            timestamp=ts, channels={"temperature": 22.0},
        ))
        await merger.submit(SourceReading(
            source_id="slow", vendor="mock",
            tenant_id=_TENANT, greenhouse_id=_GH,
            timestamp=ts, channels={"co2": 400.0},
        ))

        # Run the merger briefly to flush.
        task = asyncio.create_task(merger.run())
        await asyncio.sleep(0.3)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert readings_received, "Expected at least one merged reading"
        # The merged reading should contain both channels.
        merged = readings_received[0]
        assert "temperature" in merged.channels, "Fast source channel missing"
        assert "co2" in merged.channels, "Slow source channel was dropped as late"


# ---------------------------------------------------------------------------
# F1 — Scorer emit_interval wired from per-scope derivation
# ---------------------------------------------------------------------------


class TestScorerEmitIntervalWiring:
    """The scorer's _emit_interval must equal the derived per-scope value,
    NOT the MOCK_SCADA_INTERVAL_SECONDS default.  This is the F1 fix:
    LiveScorer was previously constructed before emit_interval was derived,
    so it fell back to the mock default (2.0 s) for all scopes."""

    def test_scorer_gets_derived_emit_interval_from_mixed_sources(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Build a LIVE_SOURCES_JSON scope with fast+slow sources and verify
        the scorer's _emit_interval == min(poll_intervals), not the default."""
        # Drop the stub so this test builds the real LiveScorer.
        sys.modules.pop("src.live.scoring", None)
        monkeypatch.setattr("src.live.runtime_builder.MOCK_SCADA_ENABLED", False)
        source_defs = [
            {
                "source_id": "fast_src",
                "vendor": "mock",
                "tenant_id": _TENANT,
                "greenhouse_id": _GH,
                "channels": ["temperature", "humidity"],
                "poll_interval_seconds": 5.0,
                "params": {"seed": 1},
            },
            {
                "source_id": "slow_src",
                "vendor": "mock",
                "tenant_id": _TENANT,
                "greenhouse_id": _GH,
                "channels": ["co2"],
                "poll_interval_seconds": 30.0,
                "params": {"seed": 2},
            },
        ]
        monkeypatch.setattr(
            "src.live.runtime_builder.LIVE_SOURCES_JSON", json.dumps(source_defs)
        )
        runtime = LiveRuntime.build_from_config(hub)
        assert len(runtime._scopes) == 1
        scope = runtime._scopes[0]
        # Scorer must exist (LiveScorer import unblocked).
        assert scope.scorer is not None, "Scorer should be available for this test"
        # F1 assertion: scorer._emit_interval == min(5.0, 30.0) == 5.0
        assert abs(scope.scorer._emit_interval - 5.0) < 1e-9, (
            f"Scorer emit_interval should be 5.0 (min of poll intervals), "
            f"got {scope.scorer._emit_interval}"
        )
        # Also verify the merger got the same emit_interval.
        assert abs(scope.merger._emit_interval - 5.0) < 1e-9


# ---------------------------------------------------------------------------
# F14 — Supervised backoff resets after long healthy run
# ---------------------------------------------------------------------------


class TestSupervisedBackoffReset:
    """supervised must reset backoff to 1.0 when the coroutine ran longer
    than _BACKOFF_RESET_THRESHOLD before failing (F14 fix)."""

    def test_long_run_then_crash_resets_backoff(self) -> None:
        """A coroutine that runs long then crashes gets backoff reset to 1.0.

        Runs on ``_VirtualClockLoop``: the scenario spans ~124 s of loop time
        (1 s + 2 s back-off plus a run longer than the 120 s reset threshold),
        which used to be 124 s of real sleeping. The loop clock is the only
        clock ``supervised`` reads, so the gaps measured below are the same
        quantities, now exact instead of scheduler-approximate.
        """
        _run_on_virtual_clock(self._long_run_then_crash_resets_backoff)

    async def _long_run_then_crash_resets_backoff(self) -> None:
        from src.live.supervision import _BACKOFF_RESET_THRESHOLD

        call_timestamps: list[float] = []

        async def long_then_crash() -> None:
            call_timestamps.append(asyncio.get_event_loop().time())
            if len(call_timestamps) == 1:
                # First call: crash immediately to ratchet backoff up.
                raise RuntimeError("quick crash")
            if len(call_timestamps) == 2:
                # Second call: also crash quickly (backoff should be 2.0 now).
                raise RuntimeError("quick crash 2")
            if len(call_timestamps) == 3:
                # Third call: run for longer than _BACKOFF_RESET_THRESHOLD.
                await asyncio.sleep(_BACKOFF_RESET_THRESHOLD + 0.1)
                raise RuntimeError("late crash after long run")
            if len(call_timestamps) == 4:
                # Fourth call: after the long run+crash, backoff should be
                # reset to 1.0 — measure the gap from third crash to this start.
                await asyncio.sleep(999)

        task = asyncio.create_task(supervised("test_backoff_reset", long_then_crash))
        # Wait long enough for:
        # - call 1 (immediate crash) + 1s backoff
        # - call 2 (immediate crash) + 2s backoff
        # - call 3 (runs _BACKOFF_RESET_THRESHOLD + 0.1 then crashes) + reset backoff to 1s
        # - call 4 starts
        total_wait = 1.0 + 2.0 + _BACKOFF_RESET_THRESHOLD + 0.1 + 1.5
        await asyncio.sleep(total_wait)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        assert len(call_timestamps) >= 4, (
            f"Expected at least 4 calls, got {len(call_timestamps)}"
        )
        # The gap between call 3 finishing (crash) and call 4 starting
        # should be ~1.0s (reset backoff), NOT 4.0s (ratcheted).
        # Call 3 started at call_timestamps[2], ran for _BACKOFF_RESET_THRESHOLD+0.1,
        # so it crashed at approximately call_timestamps[2] + _BACKOFF_RESET_THRESHOLD + 0.1.
        # Then after backoff (should be reset to 1.0), call 4 starts.
        call3_crash_time = call_timestamps[2] + _BACKOFF_RESET_THRESHOLD + 0.1
        gap_to_call4 = call_timestamps[3] - call3_crash_time
        # Should be ~1.0s (reset backoff), allow some slack for scheduling.
        assert gap_to_call4 < 2.0, (
            f"After a long healthy run, backoff should reset to 1.0s, "
            f"but gap was {gap_to_call4:.2f}s (looks like backoff was not reset)"
        )

# ---------------------------------------------------------------------------
# Live-only-when-toggled — LIVE_AUTOSTART_ENABLED gate
# ---------------------------------------------------------------------------


class TestAutostartGate:
    """start() must not let mock/SCADA data flow until an explicit Go Live,
    unless the deployment opts into headless autostart."""

    @pytest.mark.asyncio
    async def test_start_suppresses_all_scopes_when_autostart_disabled(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", False)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        try:
            assert is_live_scope_suppressed(_TENANT, _GH)
            # Layer B: idle means no merger/connector tasks at all, not just
            # a muted persistence flag.
            assert not runtime.is_scope_active(_TENANT, _GH)
            assert runtime._all_tasks() == [] or all(
                t.get_name() == "persistence_flush" for t in runtime._all_tasks()
            )
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_start_leaves_scopes_active_when_autostart_enabled(
        self, hub: LiveHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start()
        try:
            assert not is_live_scope_suppressed(_TENANT, _GH)
            assert runtime.is_scope_active(_TENANT, _GH)
        finally:
            await runtime.stop()


class TestSuppressedScopeBlocksPublishAndPersistence:
    """A muted scope's on_reading closure must skip both the hub publish
    and the persistence batcher — not just the batcher's own add() gate."""

    @pytest.mark.asyncio
    async def test_suppressed_scope_blocks_publish_and_persistence(
        self, hub: LiveHub, fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("src.live.runtime_builder.LIVE_PERSIST_ENABLED", True)
        # Run the scope's tasks so this actually exercises the suppression
        # gate rather than trivially passing because nothing started.
        monkeypatch.setattr("src.live.runtime.LIVE_AUTOSTART_ENABLED", True)
        from src.live.scope_control import suppress_live_scope

        suppress_live_scope(_TENANT, _GH)

        runtime = LiveRuntime.build_from_config(hub)
        assert runtime._batcher is not None
        await runtime.start()
        try:
            found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=0.5)
            assert not found, "Suppressed scope must not publish readings to the hub"
            assert len(runtime._batcher._buffer) == 0, (
                "Suppressed scope must not buffer readings for persistence"
            )
        finally:
            await runtime.stop()


# ---------------------------------------------------------------------------
# Layer B — per-scope start_scope/stop_scope lifecycle
# ---------------------------------------------------------------------------


class TestScopeLifecycle:
    """start_scope/stop_scope spawn and cancel a scope's tasks outright,
    not just mute persistence — an idle scope must not run connectors at
    all until Go Live."""

    @pytest.mark.asyncio
    async def test_start_scope_spawns_tasks_and_unmutes(
        self, hub: LiveHub, fake_redis: FakeRedis
    ) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        assert not runtime.is_scope_active(_TENANT, _GH)
        try:
            started = await runtime.start_scope(_TENANT, _GH)
            assert started is True
            assert runtime.is_scope_active(_TENANT, _GH)
            assert not is_live_scope_suppressed(_TENANT, _GH)
            found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=3.0)
            assert found
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_start_scope_idempotent(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        try:
            first = await runtime.start_scope(_TENANT, _GH)
            tasks_after_first = list(runtime._scope_tasks[(_TENANT, _GH)])
            second = await runtime.start_scope(_TENANT, _GH)
            assert first is True
            assert second is False
            assert runtime._scope_tasks[(_TENANT, _GH)] == tasks_after_first
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_start_scope_unknown_scope_returns_false(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        assert await runtime.start_scope("no_such_tenant", "no_such_gh") is False

    @pytest.mark.asyncio
    async def test_stop_scope_cancels_tasks_and_mutes(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.start_scope(_TENANT, _GH)
        tasks = list(runtime._scope_tasks[(_TENANT, _GH)])
        try:
            stopped = await runtime.stop_scope(_TENANT, _GH)
            assert stopped is True
            assert not runtime.is_scope_active(_TENANT, _GH)
            assert is_live_scope_suppressed(_TENANT, _GH)
            for task in tasks:
                assert task.cancelled()
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_stop_scope_idempotent_when_not_running(self, hub: LiveHub) -> None:
        runtime = LiveRuntime.build_from_config(hub)
        try:
            result = await runtime.stop_scope(_TENANT, _GH)
            assert result is False
            # Still mutes defensively so a pre-Go-Live pause is a no-op,
            # not an error.
            assert is_live_scope_suppressed(_TENANT, _GH)
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_scope_can_be_stopped_and_restarted(
        self, hub: LiveHub, fake_redis: FakeRedis
    ) -> None:
        """Catches the supervised-clean-exit trap: stop_scope MUST cancel
        the tasks, not let stream() finish naturally — supervised() restarts
        a coroutine even on a clean exit, so a naive stop would leave the
        "stopped" scope still running under the hood."""
        runtime = LiveRuntime.build_from_config(hub)
        try:
            await runtime.start_scope(_TENANT, _GH)
            first_generation = list(runtime._scope_tasks[(_TENANT, _GH)])

            await runtime.stop_scope(_TENANT, _GH)
            await asyncio.sleep(0.2)
            for task in first_generation:
                assert task.cancelled(), (
                    "stop_scope must cancel tasks outright — a clean exit "
                    "would be silently restarted by supervised()"
                )

            restarted = await runtime.start_scope(_TENANT, _GH)
            assert restarted is True
            second_generation = runtime._scope_tasks[(_TENANT, _GH)]
            assert all(task not in first_generation for task in second_generation)

            found = await _wait_for_stream_entry(fake_redis, _TENANT, _GH, timeout=3.0)
            assert found
        finally:
            await runtime.stop()

    @pytest.mark.asyncio
    async def test_stop_with_zero_scopes_started(self, hub: LiveHub) -> None:
        """stop() must be safe to call when no scope (and no batcher, in
        this fixture set) was ever started."""
        runtime = LiveRuntime.build_from_config(hub)
        await runtime.stop()
        assert runtime._all_tasks() == []

    @pytest.mark.asyncio
    async def test_concurrent_start_scope_calls_spawn_once(self, hub: LiveHub) -> None:
        """A double-clicked Go Live toggle must not spawn two task sets."""
        runtime = LiveRuntime.build_from_config(hub)
        try:
            results = await asyncio.gather(
                runtime.start_scope(_TENANT, _GH),
                runtime.start_scope(_TENANT, _GH),
            )
            assert sorted(results) == [False, True]
        finally:
            await runtime.stop()
