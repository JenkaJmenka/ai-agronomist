# ADR-050: The RR-8 end-to-end tests must fit the CI timeout by doing less work, not by a longer limit

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-036**
> (`ADR-036-relation-spike-v2-test-time.md`, branch `claude/project-thread-jzpdws`). `origin/main` has its own
> ADR-036 ("An upload re-queues `failed` and `unknown` explanation rows"); that one keeps the number. Mapping and
> reasons: `ADR-NUMBERING-2026-12-11.md`. The text below is unchanged apart from this note and the title number.
> The comment in `tests/research/relation/test_run_spike_v2.py:21` still says "ADR-036" (listed there).

- Status: Accepted (2026-12-10, Eugene's goal brief)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-029 §7, §9A (RR-8); `.github/workflows/backend-tests.yml:79-86`
- Tasks: `RR-9`

**What was read, what was not run.** The architect has no shell. Files were read on the working tree on
2026-12-10; the tree was not compared with `origin/main`, nothing was timed or profiled, and
`tasktool.py check` was not run. Every duration below comes from the goal brief. Where the time goes inside the
tests is a reading of the code, not a measurement; `RR-9` measures it first.

## 1. Why

The CI full suite runs with `--timeout=300` (`backend-tests.yml:82`). The goal brief reports that
`tests/research/relation/test_run_spike_v2.py::test_v2_evaluate_and_response_figures` and
`::test_markdown_v2_renders_sections_in_order` failed with `Failed: Timeout (>300.0s)` on three CI runs in a row
(2026-12-10, 03:01 and 03:14 UTC), that the same test timed out once on PR 238 and passed on a re-run, and that
the whole relation folder takes about 283 s locally. The full suite is the merge gate, so every PR is blocked by
a test of a research spike that is closed (ADR-029 §9A.8, §10.1).

What the code shows (`tests/research/relation/test_run_spike_v2.py`):

- The two tests already share a module-scoped fixture, `sim_response` (`:96-100`). Sharing is not the missing
  step. pytest-timeout counts fixture setup into the test that first asks for the fixture, so the first test pays
  for `site` (`:22-24`, 14 simulated weeks at 5 minutes), for `pair` if no earlier test built it (`:27-29`), and
  for `sim_response`.
- `sim_response` calls `response_figures(..., families=list(FAMILIES))`
  (`tests/research/relation/run_spike_v2.py:259-299`). Likely costs, in the order the code runs them:
  `choose_response_window` walks every clean out-of-fold window for each (R, floor, target) in Python
  (`response_v2.py:177-188`, `:213-227`); `collect` injects and re-scores the whole site once per variant of
  every family (`response_report.py:112-115`); `clean_window_causes` walks the clean windows again, per target
  and phase (`response_report.py:144-170`).
- The first test then also runs `evaluate` on two families (`test_run_spike_v2.py:60`).
- The second test adds only `made_up_full_report` and the renderer. Its cost is the fixture when it runs alone,
  or when the fixture failed in the first test.

## 2. Decision

One task, `RR-9`, for ml-engineer, in `tests/research/relation/` only, base `origin/main`.

| Choice | Chosen | Alternative and its cost |
|---|---|---|
| How the tests get under the limit | Less work per test: measure first, then cut the measured cost | `@pytest.mark.timeout(N)` or a higher `--timeout`: the brief forbids it; it hides a test that takes minutes and still fails on a slower runner |
| Skip in CI, or mark slow | No | The RR-8 machinery would have no end-to-end test in the gate; the brief forbids it |
| What "not weaker" means | Every existing assertion stays or gets stricter; the first test still runs `evaluate` and `response_figures` on a simulated frame; the families the assertions range over stay `list(FAMILIES)`; five named mutations must still be caught (§3) | "Same test names pass": a smaller input can leave the same assertions with nothing to check (no alert window: `0 <= 0 <= 0`) |
| Committed JSON as test input | Allowed only as the response block fed to the renderer test | Using it in the first test: that test would no longer run the code it is there for |
| Changes to non-test modules of the folder | Allowed only as a speed-up with identical output, pinned by a test against the old implementation on the simulated site; test-only changes are preferred | Forbid them: if the cost is the pure-Python window walk, the worker would have no means left except cutting input. Cost of allowing: without the tenant file nobody can re-run the RR-8 reproduction, so the pin test is the only guard; the report must say whether the reproduction was run |
| Threshold | 60 s per test, setup + call + teardown, measured locally, for every test of the file | 300 s: no margin; the brief says CI is at least slower than local by the gap between 283 s for the folder and more than 300 s for one test |
| Scope of the fix | The two named tests and any fixture they use. Other tests of the folder above 60 s are reported, not changed | Speed up the whole folder: more change to closed research code than the failure needs |

`verdict.py`, the committed result files and `src/` are not touched. The brief also names `verifier.py`; the
folder has no such file, so the rule is read as `verdict.py`.

## 3. Mutation checks

The verifier applies each to the task branch, runs the named test, expects a failure, and reverts. Line numbers
are those of the files read (see the top); the worker's report gives the lines on its branch if they moved.

| # | Mutation | Test that must fail |
|---|---|---|
| M1 | `run_spike_v2.py:297`: `summary["k"] = k` becomes `k + 1` | `test_v2_evaluate_and_response_figures` |
| M2 | `response_report.py:164`: `verdicts[v] += 1` becomes `+= 0` | `test_v2_evaluate_and_response_figures` |
| M3 | `response_report.py:86`: `self.causes[key][cause] += 1` becomes `+= 2` | `test_v2_evaluate_and_response_figures`, if it fails on the base |
| M4 | `spike_v2_markdown.py:457`: the heading loses ", not the verdict" | `test_markdown_v2_renders_sections_in_order` |
| M5 | `spike_v2_markdown.py:512`: `## RR-4 beside RR-8` becomes `## RR-4` | `test_markdown_v2_renders_sections_in_order` |

M3 fails only when at least one alert window reads `undefined`. Whether the base has one was not measured, so
M3 is conditional: caught on the base means it must be caught after.

## 4. Open points

1. **CI time is not visible.** `backend-tests.yml` runs `pytest -q` without `--durations`, so the CI time of
   these tests after the fix can only be read from `junit.xml`. Adding `--durations=20` to the workflow would be
   a devops-lead task; it is not planned here because the goal asks for `RR-9` only. Recommended.
2. **The local threshold is a proxy.** A test that takes 60 s locally has an unknown time on a busy runner. The
   check that counts is the full suite on the PR; if a test of this file is still above about 150 s there, the
   task has not solved the problem even with a verifier PASS.
3. **Tenant reproduction.** If `RR-9` changes a non-test module, the RR-8 reproduction
   (`run_spike_v2 --only <selected> --compare`) should be re-run on a machine with the tenant file before merge.
