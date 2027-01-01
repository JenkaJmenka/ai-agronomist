# ADR-114: The season-rest snapshot test file gets its own time limit of 900 s (`HI-20`)

- Status: accepted (plan of 2026-12-24)
- Thread: ADR-090 (humidity rest levels per season), after the join `HI-19` (ADR-111)
- Written by the architect with Read and Grep only. **No command was run**, and the CI job log was not read (no
  shell; the GitHub connector did not connect). The CI facts in §1 are taken from the goal.
- Number: 112 and 113 are taken on `origin/main` (seen in `.claude/worktrees/HI-19/docs/architecture/`); this
  checkout stops at 111. 114 is the next free number in every tree I could read.

## 1. Context

The CI job `pytest (research)` of PR 418 failed twice (run 51609329011, jobs 159517660065 and 159527968773) with
three errors at setup, all in `tests/research/product/test_season_rest_snapshot.py`:
`test_snapshot_is_byte_identical_on_a_second_run`, `test_snapshot_reaches_both_runner_paths` and
`test_snapshot_changes_when_a_season_level_changes`, each `Failed: Timeout (>300.0s) from pytest-timeout`.

What I read (the file as on `agent/HI-19`, in `.claude/worktrees/HI-19`):

- The module-scoped fixture `runs` (`:26-31`) builds the full snapshot, six scenarios, twice through
  `snapshot.main`. `doc` (`:34-36`) reads its first result. The three failing tests are exactly the three that ask
  for `runs` or `doc`; the other two tests of the file do not.
- The limit comes from the workflow, not from the repository's pytest settings: `.github/workflows/research-tests.yml:94`
  passes `--timeout=300`. `pytest.ini` sets no timeout. The job itself is cut at 30 minutes (`:60`).
- `pytest-timeout` is in `requirements.txt:72` (`>=2.3,<3`), **not** in `requirements-dev.txt` (which holds only
  `pytest-xdist`). CI installs `requirements.txt` (`.github/actions/python-deps/action.yml:48`). The comment at
  `requirements.txt:72` already names `@pytest.mark.timeout(N)` as the way to set a limit per test.
- No test file in `tests/` uses a timeout mark today (Grep for `pytest.mark.timeout`: nothing).

How the time is counted, from what I know of pytest-timeout 2.x (not run here): the limit is per test item and,
by default (`timeout_func_only` false), covers the item's fixture setup, call and teardown. The setup of a
module-scoped fixture is charged to the first test that asks for it. pytest keeps the exception of a failed
module-scoped fixture and raises it again for every later test that asks for it. That gives the picture of the
log: one timeout in `runs`, three errors at setup. A `timeout` mark on the item takes precedence over `--timeout`
on the command line.

The slowness is not new with the join in kind, only in size: the verifier of `HI-19` measured five files that
include this one at 807 s on its machine (`tasks/done/verifier-HI-19.json`, criterion 8); the goal reports 74
passed in 191 s for the file with its neighbours on the orchestrator's machine. `main` registered a fifth detector
kind (`RP-1`), so every scenario calibrates more rows than before the join.

## 2. Decisions

### D1. Raise the limit for this file only, with a module-level mark

`pytestmark = pytest.mark.timeout(900)` in the test file, with a comment that says why. Nothing else changes.

| Option | For | Against |
|---|---|---|
| **Module-level mark in the file (chosen, asked by the goal)** | The smallest change. The limit stays 300 s for every other research test. The check "a second run is byte identical" keeps both full builds | The file may take up to 15 minutes of a 30-minute job before it is cut |
| Raise `--timeout` in `research-tests.yml` | One line | Loosens the limit for about a thousand tests; devops-lead's file; a hang elsewhere costs three times as long |
| Build the snapshot once, or fewer scenarios | Fast | Weakens `test_snapshot_is_byte_identical_on_a_second_run`, which is the point of ADR-090 §9.5.3 check 2 |
| Mark the tests `slow`, skip or xfail them | Green at once | Removes the check from CI. Excluded by the goal |
| Make the snapshot tool faster | Fixes the cause | A change to the tool and perhaps to `src/`; another task, another owner; not asked |
| `timeout_func_only` in `pytest.ini` | Setup would not count | Changes the rule for the whole suite and hides slow fixtures everywhere |

The mark sits on every test of the module, the fast ones included. That is accepted: a limit per fixture does not
exist in pytest-timeout, and a mark on the three tests alone would be three lines that must be kept in step with
who asks for `runs`.

### D2. N = 900

| Value | Why / why not |
|---|---|
| "From the CI log" | Not possible: the log says only that 300 s was not enough, not what would be |
| 600 | Twice the default. No measured ground that it is enough on the CI runner |
| **900 (chosen)** | Three times the default, the goal's "generous" figure. Half of the job's 30-minute cut, so a real hang in this file still ends as a named pytest-timeout error of this test and not as a cancelled job without a junit file |
| 1800 or no limit | The job's own cut would hit first; the failure would lose its name |

900 is a bound, not a target and not a measurement. Nobody tunes anything toward it. If CI needs more than 900 s
for the two builds, the error will say `>900.0s`, and the next step is a decision about the tool's speed (D1,
fifth row), not a second raise.

### D3. Owner and base

qa-engineer (`tests/` row of the ownership table; `tests/research/product/` is not one of the ml-engineer research
prefixes). `files_scope` is the one file by exact path. `base_ref` is `agent/HI-19`, where the file and the joined
code live; the file is not on `main`.

### D4. How it is checked without a slow runner

The verifier cannot make its machine as slow as CI. Two checks stand in:

- The file passes locally under the workflow's own option `--timeout=300`, all five tests, none skipped or xfailed.
- The mark is shown to be the thing that sets the limit: the file run with `--timeout=1` passes with the mark and,
  in a scratch copy without the mark, errors with the pytest-timeout message. This rests on "the mark takes
  precedence over the command line", which I did not run. If the first half fails on a correct mark, the verdict
  says so with the output and the architect amends the criterion; it is not a fault of the work.

There is no mutation check of a test: no assertion and no production line changes, so there is nothing a mutation
could kill. The proof that matters is the `pytest (research)` job of PR 418 after the branch is pushed, which is
the orchestrator's check after the verifier PASS.

## 3. Consequences

- After the verifier PASS (never before: lessons.md, T3) the orchestrator brings `agent/HI-20` into the branch of
  PR 418 and reads the `pytest (research)` job. That job is not a required check (`research-tests.yml:9`); the
  merge gate stays the full suite of `backend-tests.yml`.
- The xdist worker that gets this file can be busy for up to 15 minutes. The job's 30-minute cut is unchanged.

## 4. Open points

1. **Not measured:** how long `runs` takes on the CI runner. If 900 s is not enough, see D2.
2. **Not read:** the two job logs. If they show a cause other than the two builds (for example the timeout firing
   inside an import or a database wait), the mark hides it; the worker reports the slowest phases it measures
   locally (`--durations`) so that the orchestrator can compare.
3. The snapshot builds the same six scenarios twice only to compare bytes. Whether the tool can be made faster is
   a question for the thread's owner, outside this task.
