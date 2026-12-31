"""ADR-118 D9 (task DP-4): the drift series replay runs off the event loop.

``get_drift_watch_series`` awaits ``replay_series`` in a worker thread under a
per-process turn: one replay at a time, in arrival order, and a request that
waited looks in the series cache again before it replays.

Runs on the seeded scope of ``tests/api/test_drift_watch_series_route.py``
(``_rows`` + ``_upload`` of the alert-writer tests). Requests that are in flight
together need one database session each, so ``get_db`` here opens a new
session per request on one in-memory engine. Requests go through
``httpx.AsyncClient`` with ``ASGITransport`` on the app, all in the test's own
event loop. A parked replay waits on a ``threading.Event`` with a 10 s timeout,
so a wrong implementation fails the test instead of hanging it.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import AsyncGenerator, Callable, Generator
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.routes import drift_watch as route
from src.api.services import drift_watch_series_cache
from src.db.models import Base
from src.db.session import get_db
from src.models import drift_watch as drift_watch_model
from tests.api._drift_watch_series_helpers import field, timing_lines
from tests.api.test_drift_watch_alert_writer import T, _rows, _upload
from tests.api.test_drift_watch_series_route import KEY, URL

PARK_TIMEOUT_S = 10.0
REQUEST_TIMEOUT_S = 60.0
WINDOW_JULY = {"start": "2026-07-15T00:00:00Z"}


@pytest.fixture(autouse=True)
def _clear_series_cache() -> Generator[None, None, None]:
    """ADR-118 D2: no test reads a series cached by another test."""
    drift_watch_series_cache.clear()
    yield
    drift_watch_series_cache.clear()


@pytest_asyncio.fixture
async def session_factory() -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """One seeded in-memory engine; each caller opens its own session on it."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        s.add_all(_rows())
        await s.commit()
        await _upload(s)
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[AsyncClient, None]:
    """Authenticated client; ``get_db`` opens a new session for every request."""

    async def override() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as s:
            yield s

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(T, "secret-series")
    app.dependency_overrides[get_db] = override
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=KEY) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


@pytest.fixture
def fingerprints(monkeypatch: pytest.MonkeyPatch) -> list[threading.Event]:
    """Counts the route's fingerprint queries; event i is set when query i returned.

    After its fingerprint a request's next await is the replay turn, so a set
    event plus a short sleep means that request is at (or past) the turn.
    """
    events = [threading.Event() for _ in range(8)]
    done: list[int] = []
    real = route.raw_fingerprint

    async def counting(*args: Any, **kwargs: Any) -> Any:
        out = await real(*args, **kwargs)
        done.append(1)
        events[len(done) - 1].set()
        return out

    monkeypatch.setattr("src.api.routes.drift_watch.raw_fingerprint", counting)
    return events


def _patch_replay(monkeypatch: pytest.MonkeyPatch, fn: Callable[..., Any]) -> None:
    monkeypatch.setattr("src.api.routes.drift_watch.replay_series", fn)


async def _wait_for(event: threading.Event, what: str) -> None:
    """Wait for a thread-side event without blocking the event loop."""
    deadline = time.monotonic() + PARK_TIMEOUT_S
    while not event.is_set():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.01)


# --- off the loop -------------------------------------------------------------


async def test_the_replay_runs_in_a_worker_thread(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = drift_watch_model.replay_series
    seen: list[str] = []

    def recording(*args: Any, **kwargs: Any) -> Any:
        try:
            asyncio.get_running_loop()
            seen.append("on the event loop")
        except RuntimeError:
            seen.append("no running loop")
        return real(*args, **kwargs)

    _patch_replay(monkeypatch, recording)
    r = await asyncio.wait_for(client.get(URL), REQUEST_TIMEOUT_S)
    assert r.status_code == 200, r.text
    assert r.json()["points"]
    assert seen == ["no running loop"]


async def test_another_request_is_answered_while_a_replay_runs(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = drift_watch_model.replay_series
    entered = threading.Event()
    release = threading.Event()

    def parked(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        if not release.wait(PARK_TIMEOUT_S):
            raise TimeoutError("parked replay was never released")
        return real(*args, **kwargs)

    _patch_replay(monkeypatch, parked)
    first = asyncio.ensure_future(client.get(URL))
    try:
        await _wait_for(entered, "the first replay to start")
        other = await asyncio.wait_for(
            client.get(URL.replace("temp_paired", "no_such_input")), 5.0
        )
        assert other.status_code == 404
        assert not first.done(), "the first request finished before the second was answered"
    finally:
        release.set()
    r = await asyncio.wait_for(first, REQUEST_TIMEOUT_S)
    assert r.status_code == 200, r.text
    assert r.json()["points"]


# --- one at a time ----------------------------------------------------------


async def test_replays_run_one_at_a_time(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    fingerprints: list[threading.Event],
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = drift_watch_model.replay_series
    guard = threading.Lock()
    inside = [0]
    highest = [0]
    calls: list[int] = []
    second_waiting = threading.Event()

    def counting(*args: Any, **kwargs: Any) -> Any:
        with guard:
            inside[0] += 1
            highest[0] = max(highest[0], inside[0])
            calls.append(1)
            first_call = len(calls) == 1
        try:
            t0 = time.monotonic()
            if first_call:
                # Stay inside until the second request is at its turn.
                if not second_waiting.wait(PARK_TIMEOUT_S):
                    raise TimeoutError("second request never reached its turn")
            out = real(*args, **kwargs)
            time.sleep(max(0.0, 0.3 - (time.monotonic() - t0)))
            return out
        finally:
            with guard:
                inside[0] -= 1

    _patch_replay(monkeypatch, counting)
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        a = asyncio.ensure_future(client.get(URL))
        b = asyncio.ensure_future(client.get(URL, params=WINDOW_JULY))
        try:
            await _wait_for(fingerprints[1], "both fingerprints")
            await asyncio.sleep(0.2)
        finally:
            second_waiting.set()
        ra, rb = await asyncio.wait_for(asyncio.gather(a, b), REQUEST_TIMEOUT_S)
    assert ra.status_code == 200, ra.text
    assert rb.status_code == 200, rb.text
    assert ra.json()["points"] and rb.json()["points"]
    assert len(calls) == 2
    assert highest[0] == 1
    lines = timing_lines(caplog)
    assert len(lines) == 2, lines
    assert [field(line, "cache") for line in lines] == ["miss", "miss"]
    queue = [int(field(line, "queue_ms")) for line in lines]
    assert max(queue) > 0, lines


# --- look again ---------------------------------------------------------------


async def test_two_identical_cold_requests_replay_once(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    fingerprints: list[threading.Event],
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = drift_watch_model.replay_series
    calls: list[int] = []
    entered = threading.Event()
    release = threading.Event()

    def parked(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        entered.set()
        if len(calls) == 1 and not release.wait(PARK_TIMEOUT_S):
            raise TimeoutError("parked replay was never released")
        return real(*args, **kwargs)

    _patch_replay(monkeypatch, parked)
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        first = asyncio.ensure_future(client.get(URL))
        try:
            await _wait_for(entered, "the first replay to start")
            second = asyncio.ensure_future(client.get(URL))
            await _wait_for(fingerprints[1], "the second request's fingerprint")
            await asyncio.sleep(0.2)
            assert not second.done()
        finally:
            release.set()
        r1, r2 = await asyncio.wait_for(asyncio.gather(first, second), REQUEST_TIMEOUT_S)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    assert r1.json()["points"]
    assert r1.json() == r2.json()
    assert len(calls) == 1
    lines = timing_lines(caplog)
    assert len(lines) == 2, lines
    states = sorted((field(line, "cache"), line) for line in lines)
    assert [s for s, _ in states] == ["hit", "miss"]
    hit_line = states[0][1]
    assert field(hit_line, "replay_ms") == "0"
    assert int(field(hit_line, "queue_ms")) > 0


# --- released -----------------------------------------------------------------


async def test_the_turn_is_free_after_a_failed_replay(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("replay failed on purpose")

    _patch_replay(monkeypatch, failing)
    r1 = await asyncio.wait_for(client.get(URL), REQUEST_TIMEOUT_S)
    assert r1.status_code == 500

    _patch_replay(monkeypatch, drift_watch_model.replay_series)
    r2 = await asyncio.wait_for(client.get(URL), REQUEST_TIMEOUT_S)
    assert r2.status_code == 200, r2.text
    assert r2.json()["points"]


# --- ADR-118 D10 (task DP-5) ---------------------------------------------------


async def test_a_request_queued_behind_a_woken_waiter_finds_the_stored_series(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """N1: a request that queued while the turn was free still looks again.

    Between a holder's release and its first waiter's wake-up the lock is not
    locked, yet ``acquire()`` queues a newcomer behind that waiter. The test
    builds exactly that moment. A (default window) holds the turn, its replay
    parked; B (July) waits for the turn; C (July) has run its fingerprint
    query and waits on ``gate``. ``gate`` opens inside A's ``put``, so C's
    wake-up is scheduled before B's (A releases the turn right after its put,
    in the same step). C runs first, finds no July series, sees a free lock
    with B still in its waiter list, and queues behind B. B replays July and
    stores it; C must then answer from the cache.
    """
    real = drift_watch_model.replay_series
    guard = threading.Lock()
    calls: list[int] = []
    entered = threading.Event()
    release = threading.Event()

    def parked(*args: Any, **kwargs: Any) -> Any:
        with guard:
            calls.append(1)
            first_call = len(calls) == 1
        t0 = time.monotonic()
        if first_call:
            entered.set()
            if not release.wait(PARK_TIMEOUT_S):
                raise TimeoutError("parked replay was never released")
        out = real(*args, **kwargs)
        time.sleep(max(0.0, 0.3 - (time.monotonic() - t0)))
        return out

    _patch_replay(monkeypatch, parked)

    gate = asyncio.Event()
    queried = [threading.Event() for _ in range(3)]
    fp_calls: list[int] = []
    real_fingerprint = route.raw_fingerprint

    async def gated_fingerprint(*args: Any, **kwargs: Any) -> Any:
        fp_calls.append(1)
        n = len(fp_calls)
        out = await real_fingerprint(*args, **kwargs)
        if n <= len(queried):
            queried[n - 1].set()
        if n == 3:
            # Same task, no extra hop: C wakes in the step gate.set() schedules.
            async with asyncio.timeout(PARK_TIMEOUT_S):
                await gate.wait()
        return out

    monkeypatch.setattr("src.api.routes.drift_watch.raw_fingerprint", gated_fingerprint)

    real_put = drift_watch_series_cache.put

    def put_then_open(key: Any, value: Any) -> None:
        real_put(key, value)
        gate.set()

    monkeypatch.setattr(drift_watch_series_cache, "put", put_then_open)

    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        tasks = [asyncio.ensure_future(client.get(URL))]
        try:
            await _wait_for(entered, "A's replay to start")
            tasks.append(asyncio.ensure_future(client.get(URL, params=WINDOW_JULY)))
            await _wait_for(queried[1], "B's fingerprint")
            await asyncio.sleep(0.2)
            tasks.append(asyncio.ensure_future(client.get(URL, params=WINDOW_JULY)))
            await _wait_for(queried[2], "C's fingerprint query")
            await asyncio.sleep(0.2)
            assert not any(t.done() for t in tasks)
            assert not gate.is_set()
        finally:
            release.set()
        ra, rb, rc = await asyncio.wait_for(asyncio.gather(*tasks), REQUEST_TIMEOUT_S)
    assert ra.status_code == 200, ra.text
    assert rb.status_code == 200, rb.text
    assert rc.status_code == 200, rc.text
    assert rb.json()["points"]
    assert rb.json() == rc.json()
    assert len(calls) == 2, f"replays: {len(calls)} (A and B expected)"
    lines = timing_lines(caplog)
    assert len(lines) == 3, lines
    states = sorted((field(line, "cache"), line) for line in lines)
    assert [s for s, _ in states] == ["hit", "miss", "miss"], lines
    hit_line = states[0][1]
    assert field(hit_line, "replay_ms") == "0"
    assert int(field(hit_line, "queue_ms")) > 0, hit_line


async def test_a_cancelled_request_passes_the_turn_on_when_its_replay_ends(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    fingerprints: list[threading.Event],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """N4: a request cancelled during its replay holds the turn until the thread ends."""
    real = drift_watch_model.replay_series
    calls: list[int] = []
    entered = threading.Event()
    release = threading.Event()

    def parked(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            if not release.wait(PARK_TIMEOUT_S):
                raise TimeoutError("parked replay was never released")
        return real(*args, **kwargs)

    _patch_replay(monkeypatch, parked)
    with caplog.at_level(logging.INFO, logger="src.api.routes.drift_watch"):
        first = asyncio.ensure_future(client.get(URL))
        try:
            await _wait_for(entered, "the first replay to start")
            first.cancel()
            await asyncio.wait({first}, timeout=5.0)
            assert first.cancelled(), "the first client task did not end cancelled"
            second = asyncio.ensure_future(client.get(URL, params=WINDOW_JULY))
            await _wait_for(fingerprints[1], "the second request's fingerprint")
            await asyncio.sleep(0.3)
            assert len(calls) == 1, "the second replay started while the first still ran"
            assert not second.done()
        finally:
            release.set()
        r2 = await asyncio.wait_for(second, REQUEST_TIMEOUT_S)
    assert r2.status_code == 200, r2.text
    assert r2.json()["points"]
    assert len(calls) == 2
    # A cancelled handler never reaches the log call: the one line is the second's.
    lines = timing_lines(caplog)
    assert len(lines) == 1, lines
    assert field(lines[0], "window_h") != str(13 * 168), lines
    assert field(lines[0], "cache") == "miss"
    assert int(field(lines[0], "queue_ms")) > 0, lines
