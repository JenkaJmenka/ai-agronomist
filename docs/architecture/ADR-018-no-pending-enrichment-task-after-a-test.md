# ADR-018 — No test may leave a pending enrichment task

- Status: accepted
- Date: 2026-12-08
- Deciders: architect (for Eugene)
- Tasks: LEAK-1 in `.agents/tasks.json`

## Context

CI job 147152188923 on PR #207 failed with `IllegalStateChangeError` in the
setup of the `db_session` fixture, at
`tests/api/test_drift_watch_feedback_route.py:55` (the `await s.commit()` of a
private in-memory engine), on xdist worker gw3. The same log shows
`Task was destroyed but it is pending! ... _run_enrichment`. The failure is
intermittent and the drift-watch test does not touch live code.

**Suspected chain (a hypothesis, not proven).** A live-scoring test on the same
worker starts `EnrichmentRunner._run_enrichment` as a task
(`src/live/enrichment.py:104-111`) and never awaits `close()`
(`src/live/enrichment.py:175-181`). The task's event loop closes while the task
is still pending. Python reclaims the orphaned coroutine later, during whatever
code is running when the garbage collector fires. Closing the coroutine throws
`GeneratorExit` at its suspension point inside
`async with state.lock, AsyncSessionLocal() as session`
(`src/live/enrichment.py:217`). That means SQLAlchemy/greenlet cleanup runs in
the middle of another test's session work. Whether that cleanup really causes
the `IllegalStateChangeError` is not shown. The fix below holds either way: a
task left pending after its test ends is a defect in the test.

### When a scorer spawns a real enrichment task

`LiveScorer` builds a real `EnrichmentRunner` unless a test injects one
(`src/live/scoring.py:141-146`). On the shipped `STREAM_PROFILE`
(`src/config.py:2569-2573`, `:2740-2744`: rules every tick, measured channels)
each tick goes through `_score_measured` → `_handle_rule_episode`. The real
`spawn` (`src/live/scoring.py:560-566`) is called when three things are true:
the rules flag the window, a detector resolved, and all four channels are
present (`explain=reason is None`, `:316-319`). The comment at
`tests/live/test_scoring.py:49-55` says a constant four-channel window is
flagged (`sensor_flatline`) on every tick on that profile. On the legacy
LSTM-gated profile, spawn runs when the mocked LSTM score crosses the threshold
(`src/live/scoring.py:474-479`).

### Static inventory (to be confirmed by measurement in LEAK-1)

Likely leakers. Each has a real runner, a resolved mock detector, four
channels, `spawn` not patched, and no `close()`:

| Site | Why it can leak |
|---|---|
| `tests/live/test_vpd_wiring.py:230-288` (`test_same_score_with_and_without_extra_channels`) | Drives the scorer on a private `asyncio.new_event_loop()` and calls `loop.close()` at `:280` without `scorer.close()`. Any spawned task is left pending on a closed loop, which is exactly what produces "Task was destroyed but it is pending". The strongest candidate. |
| `tests/live/test_scoring.py:76-83` (`scorer` fixture, never closed) used by `:267`, `:304`, `:322`, `:517` | STREAM_PROFILE with a mock detector; the task is still pending when pytest-asyncio's per-test loop ends |
| `tests/live/test_scoring.py:924`, `:970` (`TestForwardFillStaleness`) | Same: STREAM_PROFILE, real runner, no close |
| `tests/live/test_scoring.py:541`, `:573` | Real `spawn` with a short or failing `_run_enrichment`; probably done before teardown, but never closed |

Ruled out by reading. None of these can leave a runner task:

- `tests/live/test_scope_pipelines.py:52` awaits `_run_enrichment` directly, so no task is created.
- `tests/live/test_rules_every_tick_b4.py:82-83`, `tests/live/test_live_partial_channels.py:43-44`: `spawn` is replaced by a mock, and the scorer is closed (`:111`, `:68`).
- `tests/live/test_ring_seed_race.py:62-69`, `tests/live/test_detector_state_and_paused_sources.py:274`: a stand-in enrichment is injected.
- `tests/parity/_golden_corpus.py:460-463`: gathers pending tasks, then closes.
- `tests/api/test_empty_tenant_live.py:536-566`: the resolver returns `None` and only one tick is fed, so `spawn` is unreachable.
- LSTM-gated tests in `tests/live/test_scoring.py` that patch `spawn` (`:370`, `:403`, `:453`, `:485`, `:621`, `:725`, `:814`, `:876`).

This inventory comes from reading the code. LEAK-1 must replace it with a
measured list.

### Production code

No production defect has been shown. `LiveRuntime.stop()` closes every scope's
scorer and so its runner (`src/live/runtime.py:158-163`). `stop_scope`
deliberately keeps the scorer, so the scope can restart
(`src/live/runtime.py:192-206`). Production code under `src/` does not change.
If LEAK-1 finds a production path that drops a runner without `close()`, the
worker stops and reports it, and the fix becomes a separate task for its owner
(backend-engineer for `src/live/`).

## Decision

1. **Measure before fixing.** First add the guard (point 3). Then run it on the
   origin/main versions of the live test files. This gives the measured list of
   leaking node IDs. Also try to reproduce the `IllegalStateChangeError` in one
   process: run a leaking test, force `gc.collect()`, then run
   `tests/api/test_drift_watch_feedback_route.py`. Report the result either
   way, including whether it reproduced. If it does not reproduce, the causal
   link stays a hypothesis and is reported as one. It is not called proven.
2. **Fix each leaker at the test.** Every test that builds a real
   `EnrichmentRunner` closes it, either through `await scorer.close()` or
   `await runner.close()`. The close runs in a fixture teardown or a
   `try/finally`, so it also happens when an assertion fails. The `scorer`
   fixture in `tests/live/test_scoring.py` becomes an async yield fixture that
   closes the scorer. A test that drives its own loop runs
   `loop.run_until_complete(scorer.close())` before `loop.close()`. Where a
   test is not about enrichment, injecting a no-op `spawn` is also acceptable.
   Assertions stay the same: no assertion is weakened or removed.
3. **Guard: an autouse fixture in `tests/conftest.py`.** During each test it
   registers every `EnrichmentRunner` built in that test, by wrapping
   `EnrichmentRunner.__init__` through `monkeypatch`. The registry is a
   `weakref.WeakSet`, reset per test. At teardown the fixture fails the test
   with `pytest.fail(...)` if any registered runner's `tasks`
   (`src/live/enrichment.py:79-82`) holds a task that is not `done()`. The
   message names the test, the runner's tenant/greenhouse and the task's
   coroutine name (`_run_enrichment`), so a future leak can be acted on
   straight away. The detection logic is a plain function in a helper module
   under `tests/`, so it can be unit-tested.
   - Why a registry on `__init__` and not `asyncio.all_tasks()`: a sync
     teardown has no running loop. The pytest-asyncio loop may already be
     closed by then, and private loops (`test_vpd_wiring.py:252`) are not
     visible at all. A runner registry sees pending tasks on any loop, open or
     closed.
   - Why `__init__` and not `spawn`: several tests patch `spawn` on the class
     or the instance (see the list above). A runner registry does not depend
     on which spawn path ran.
   - It is safe across the module swaps some tests do to `src.live.scoring`
     (`tests/live/test_runtime.py:82-90`): no test reloads
     `src.live.enrichment`, so there is one class to hook.
4. **The guard must be able to fail.** A dedicated test proves that the
   detection function reports a pending runner task, and reports nothing after
   `close()`. In addition, the guard must flag the measured leakers when it
   runs against their origin/main versions.

## Alternatives considered

| Option | For | Against |
|---|---|---|
| **Close at each site + autouse runner-registry guard (chosen)** | Fixes the cause in the tests; the guard sees any loop; test-only, one owner | Relies on `tasks` staying a public introspection property |
| `filterwarnings = error` / fail on the "Task was destroyed" log | No new code | That message is emitted at GC time, often in a later test or at exit, so it blames the wrong test and stays intermittent |
| Session-wide `gc.collect()` after each test | Moves the GC to a predictable point | Hides the leak and does not remove it; slows every test |
| `asyncio.all_tasks()` check in an async autouse fixture | Simple | Misses tasks on private loops and on loops already closed, which is the very case seen in CI |
| Make `EnrichmentRunner` cancel its tasks in `__del__` | Covers every caller | Production change with no production defect shown; `__del__` cannot await a cancel on a closed loop |

## Consequences

- A new test that leaves an enrichment task pending fails at its own teardown,
  with its own name. It no longer corrupts a random later test.
- The check runs on every test in the suite. Its cost is one `monkeypatch`
  and an empty-set check, except in tests that build runners.
- This ADR does not prove that the leak causes `IllegalStateChangeError`.
  After LEAK-1 merges, watch `backend-tests.yml` runs on `main`. If the error
  comes back, the leak was not the cause (or not the only one), and the
  investigation reopens with the measured inventory as its starting point.
