# ADR-018 — No test may leave a pending enrichment task

- Status: accepted; amended 2026-12-08 (rule 3b "spawned but never closed", deterministic revert check)
- Date: 2026-12-08
- Deciders: architect (for Eugene); amendment decided by Eugene
- Tasks: LEAK-1 in `.agents/tasks.json`

## Context

CI job 147152188923 on PR #207 failed with `IllegalStateChangeError` in the
setup of the `db_session` fixture, at
`tests/api/test_drift_watch_feedback_route.py:55` (the `await s.commit()` of a
private in-memory engine), on xdist worker gw3. The same log shows
`Task was destroyed but it is pending! ... _run_enrichment`. The failure is
intermittent and the drift-watch test does not touch live code.

**Suspected chain (a hypothesis, not proven — see "Measured" below).** A
live-scoring test on the same worker starts `EnrichmentRunner._run_enrichment`
as a task (`src/live/enrichment.py:104-111`) and never awaits `close()`
(`src/live/enrichment.py:175-181`). The task's event loop closes while the task
is still pending. Python reclaims the orphaned coroutine later, during whatever
code is running when the garbage collector fires. Closing the coroutine throws
`GeneratorExit` at its suspension point inside
`async with state.lock, AsyncSessionLocal() as session`
(`src/live/enrichment.py:217`). That means SQLAlchemy/greenlet cleanup runs in
the middle of another test's session work. Whether that cleanup really causes
the `IllegalStateChangeError` is not shown. The fix below holds either way: a
task left pending after its test ends, or a runner that started a task and was
never closed, is a defect in the test.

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
(`src/live/scoring.py:474-479`). `LiveScorer.close()` awaits the runner's
`close()` (`src/live/scoring.py:322-324`).

### Static inventory (from reading, before LEAK-1)

Likely leakers. Each has a real runner, a resolved mock detector, four
channels, `spawn` not patched, and no `close()`:

| Site | Why it can leak |
|---|---|
| `tests/live/test_vpd_wiring.py:230-288` (`test_same_score_with_and_without_extra_channels`) | Drives the scorer on a private `asyncio.new_event_loop()` and calls `loop.close()` at `:280` without `scorer.close()`. Any spawned task is left pending on a closed loop. |
| `tests/live/test_scoring.py:76-83` (`scorer` fixture, never closed) used by `:267`, `:304`, `:322`, `:517` | STREAM_PROFILE with a mock detector, no close |
| `tests/live/test_scoring.py:924`, `:970` (`TestForwardFillStaleness`) | Same: STREAM_PROFILE, real runner, no close |
| `tests/live/test_scoring.py:541`, `:573` | Real `spawn` with a short or failing `_run_enrichment`; never closed |

Ruled out by reading. None of these can leave a runner task:

- `tests/live/test_scope_pipelines.py:52` awaits `_run_enrichment` directly, so no task is created.
- `tests/live/test_rules_every_tick_b4.py:82-83`, `tests/live/test_live_partial_channels.py:43-44`: `spawn` is replaced by a mock, and the scorer is closed (`:111`, `:68`).
- `tests/live/test_ring_seed_race.py:62-69`, `tests/live/test_detector_state_and_paused_sources.py:274`: a stand-in enrichment is injected.
- `tests/parity/_golden_corpus.py:460-463`: gathers pending tasks, then closes.
- `tests/api/test_empty_tenant_live.py:536-566`: the resolver returns `None` and only one tick is fed, so `spawn` is unreachable.
- LSTM-gated tests in `tests/live/test_scoring.py` that patch `spawn` (`:370`, `:403`, `:453`, `:485`, `:621`, `:725`, `:814`, `:876`).
- `tests/live/test_scoring.py:999-1018` awaits `_run_enrichment` directly; no task.

### Measured (LEAK-1 first run, 2026-12-08)

Source: `tasks/done/worker-LEAK-1.json`, branch `agent/LEAK-1` at `1ea18cb`
(guard, fixes and guard tests committed; not pushed). These are the worker's
measurements, reported as measured.

- **Only one leaker was measured by the pending-task check:**
  `tests/live/test_vpd_wiring.py::TestScoringUnaffectedByExtraChannels::test_same_score_with_and_without_extra_channels`.
  Command: `scripts/agents/venv-python.sh -m pytest tests/live/ tests/parity/ tests/api/test_empty_tenant_live.py -q`
  (also with `-n 4`) on the origin/main test files with the guard in place.
- **It leaks intermittently.** Flagged in 2 of 6 serial runs and 1 of 3
  `-n 4` runs of that command; 0 of 3 for `tests/live/` alone; 0 of 8 for its
  class alone. With only the two reverted files run, 0 of 10.
- **The `tests/live/test_scoring.py` sites were never flagged** (the `scorer`
  fixture, `:541`, `:573`, `:924`, `:970`). Cause, seen with a
  fixture-finalizer probe: pytest-asyncio 1.5 finalizes its
  `_function_scoped_runner` (`asyncio.Runner`) *before* the autouse guard's
  teardown, and `Runner.close()` cancels and drains tasks left on its own
  per-test loop. By the time the guard looks, those tasks are `done()`. The
  pending-task check therefore can only ever see tasks on loops that
  pytest-asyncio does not own (the private loop in the vpd test). The worker
  closed these sites anyway, as the spec required.
- **IllegalStateChangeError was NOT reproduced.** One-process repro (throwaway
  `-p` plugin forcing `gc.collect()` after the leaker; variant with
  `gc.collect()` inside every `AsyncSession.commit` of the drift test; variant
  with the full measure set plus the drift file): 25 runs, the leak occurred in
  3, `IllegalStateChangeError` 0 times, drift-watch tests passed every time. In
  none of these runs was the orphan reclaimed during drift-watch, so the chain
  was not exercised. In one measure run the orphaned `_run_enrichment` was
  reclaimed during a later, unrelated test
  (`tests/parity/test_clock_b1.py::test_inference_stamps_each_flagged_window_with_its_own_end`)
  with `RuntimeError: coroutine ignored GeneratorExit` inside SQLAlchemy engine
  `connect()`; that test still passed. So orphan cleanup does run SQLAlchemy
  code inside another test. **The causal link to `IllegalStateChangeError`
  remains unproven.**
- **The original revert check (AC4) cannot pass.** Reverting
  `tests/live/test_scoring.py` and `tests/live/test_vpd_wiring.py` to origin/main
  and running those two files: 42 passed, 0 guard errors, in 10 of 10 runs. A
  check that depends on test order and GC timing is not a usable acceptance
  criterion.
- No production path that drops a runner without `close()` was found.
- Guard detail: the fixture drops its task references before `pytest.fail`;
  otherwise the failure traceback pinned the orphan until interpreter exit.
  Known limit of the first version: the `WeakSet` can lose an unclosed runner
  if GC reclaims it before teardown (a false negative).

### Production code

No production defect has been shown. `LiveRuntime.stop()` closes every scope's
scorer and so its runner (`src/live/runtime.py:158-163`). `stop_scope`
deliberately keeps the scorer, so the scope can restart
(`src/live/runtime.py:192-206`). Production code under `src/` does not change.
If LEAK-1 finds a production path that drops a runner without `close()`, the
worker stops and reports it, and the fix becomes a separate task for its owner
(backend-engineer for `src/live/`).

## Decision

1. **Measure before fixing.** (Done in LEAK-1's first run; results above.)
   On re-run, the worker re-measures with rule 3b in place on the origin/main
   test files and reports the node IDs it flags.
2. **Fix each leaker at the test.** Every test that builds a real
   `EnrichmentRunner` and lets it spawn closes it, either through
   `await scorer.close()` or `await runner.close()`. The close runs in a fixture
   teardown or a `try/finally`, so it also happens when an assertion fails. The
   `scorer` fixture in `tests/live/test_scoring.py` becomes an async yield
   fixture that closes the scorer. A test that drives its own loop runs
   `loop.run_until_complete(scorer.close())` before `loop.close()`. Where a
   test is not about enrichment, injecting a no-op `spawn` is also acceptable.
   Assertions stay the same: no assertion is weakened or removed.
3. **Guard: an autouse fixture in `tests/conftest.py`**, logic in the helper
   `tests/enrichment_leak_guard.py`. During each test it registers every
   `EnrichmentRunner` built in that test by wrapping `EnrichmentRunner.__init__`
   through `monkeypatch` (registry: a `weakref.WeakSet`, reset per test). At
   teardown it fails the test with `pytest.fail(...)` if **either** rule fires:
   - **3a — pending task (as before).** A registered runner's `tasks`
     (`src/live/enrichment.py:79-82`) holds a task that is not `done()`. Catches
     tasks on loops pytest-asyncio does not drain (private loops).
   - **3b — spawned but never closed (new, Eugene 2026-12-08).** A runner whose
     real `spawn` returned (so a task was created) and whose `close()` has not
     completed since. The test-side wrapper, installed through the same
     `monkeypatch`, wraps `EnrichmentRunner.spawn` and `EnrichmentRunner.close`:
     after the original `spawn` returns it marks the runner spawned, clears its
     closed flag, and keeps a **strong** reference to it in a per-test list
     (so GC cannot drop it before teardown — this removes the WeakSet false
     negative for every runner that spawned); after the original `close()`
     returns it sets the runner's closed flag. The flag lives on the test side
     (an attribute set by the wrapper, or helper-module state); no change under
     `src/`. The per-test list is cleared at teardown after the check, and
     references are dropped before `pytest.fail`.
   - Rule 3b does not depend on test order, GC timing or on whether
     pytest-asyncio's `Runner.close()` already cancelled the task: it records a
     fact about the test's own code (it started a task and did not close its
     runner). That makes the revert check deterministic.
   - A runner whose `spawn` was patched out (`patch(...EnrichmentRunner.spawn)`,
     `tests/live/test_scoring.py:453`, `:485`, or an instance-level mock)
     replaces the wrapper while patched, creates no task and is not marked.
   - The message names the test nodeid, the runner's tenant/greenhouse, and
     which rule fired: for 3a the task's coroutine qualname (`_run_enrichment`),
     for 3b the fixed phrase `spawned but never closed`. Each rule's detection is
     a plain function in the helper module, so it can be unit-tested.
   - Why a registry on `__init__` and not `asyncio.all_tasks()`: a sync
     teardown has no running loop, the pytest-asyncio loop may be closed, and
     private loops (`test_vpd_wiring.py:252`) are not visible. Why wrap `spawn`
     for 3b rather than inspect `tasks`: completed tasks remove themselves
     (`_on_enrichment_done`, `src/live/enrichment.py:183-185`), so `tasks`
     cannot tell whether a task ever existed.
   - Safe across the module swaps some tests do to `src.live.scoring`
     (`tests/live/test_runtime.py:82-90`): no test reloads
     `src.live.enrichment`, so there is one class to hook.
4. **The guard must be able to fail, deterministically.** Dedicated tests prove
   that rule 3a reports a pending task and nothing after `close()`, and that
   rule 3b reports a runner that spawned a task which finished on its own
   without `close()`, and nothing once it is closed. The revert check runs the
   origin/main versions of the changed `tests/live/` files with the branch's
   guard and must produce guard errors on **every** run, with the same set of
   node IDs each time, including the vpd test named above.

## Alternatives considered

| Option | For | Against |
|---|---|---|
| **Close at each site + autouse guard with rules 3a and 3b (chosen)** | Fixes the cause in the tests; 3a sees any loop, 3b is deterministic; test-only, one owner | Wraps three methods of `EnrichmentRunner`; relies on `tasks` staying a public introspection property |
| Pending-task rule only (first version) | Flags exactly the harmful state | Measured: order- and GC-dependent (vpd leak 0/10 alone), blind to pytest-asyncio loops; revert check cannot pass |
| Revert check on the broad measure set with repeats (worker option a) | No guard change | Still probabilistic (≈1 in 3); a verifier cannot rely on it |
| `filterwarnings = error` / fail on the "Task was destroyed" log | No new code | Emitted at GC time, often in a later test or at exit; blames the wrong test and stays intermittent |
| Session-wide `gc.collect()` after each test | Moves the GC to a predictable point | Hides the leak and does not remove it; slows every test |
| `asyncio.all_tasks()` check in an async autouse fixture | Simple | Misses tasks on private and closed loops — the case seen in CI |
| Production `closed` flag on `EnrichmentRunner` / cancel in `__del__` | Covers every caller | Production change with no production defect shown; Eugene ruled no change under `src/` |

## Consequences

- A new test that leaves an enrichment task pending, or that lets a real runner
  spawn and does not close it, fails at its own teardown with its own name. It
  no longer risks corrupting a random later test.
- Rule 3b is stricter than the harm: a test whose task finished on its own but
  never closed the runner now fails. That is intended — closing is cheap and the
  rule is what makes the guard deterministic. Tests that already close (or
  inject a stand-in, or patch `spawn`) are unaffected.
- The guard runs on every test in the suite. Cost: three `monkeypatch`
  wrappers and empty checks, except in tests that build runners. A test outside
  `tests/live/` that rule 3b flags in CI is out of LEAK-1's scope: the worker
  stops and reports, and the architect adds a task for its owner.
- The guard runs after pytest-asyncio's `Runner.close()` has cancelled tasks on
  its loop. Rule 3a therefore only catches tasks on other loops; rule 3b covers
  the rest.
- This ADR does not prove that the leak causes `IllegalStateChangeError`; the
  one-process repro did not reproduce it (25 runs). After LEAK-1 merges, watch
  `backend-tests.yml` runs on `main`. If the error comes back, the leak was not
  the cause (or not the only one), and the investigation reopens from the
  measured facts above.
