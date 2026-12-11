# ADR-052: The a8 golden tests compare floats with a relative tolerance (task `QA-A8`)

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-038**
> (`ADR-038-a8-golden-float-tolerance.md`, branch `claude/project-thread-jzpdws`). `origin/main` has its own
> ADR-038 ("`light` is a measured weather channel, and annotation fields leave the F1 pack"); that one keeps the
> number. Mapping and reasons: `ADR-NUMBERING-2026-12-11.md`. The text below is unchanged apart from this note and
> the title number. `tests/api/test_a8_fault_type_column.py` (on `main` since `QA-A8`) still cites this decision
> as "ADR-038" in three places (listed there).

- Status: Proposed (2026-12-10)
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-014 A8 (the golden), ADR-023 (first record of the local failure), ADR-027 §2 (the "pre-existing
  failure" rule this ADR makes unnecessary for this test), `tasks/done/verifier-PR-6.json`
- Tasks: `QA-A8` (new). No other task is edited.

**What was read, what was not run.** The architect has no shell. Read on 2026-12-10:
`tests/api/test_a8_fault_type_column.py:1-121`, `src/api/services/anomaly_episode_trend.py:25-42`,
`tests/api/golden/a8_fault_labels.json` (the `slope_per_hour` lines), `.github/actions/python-deps/action.yml:21`,
`scripts/agents/affected-tests.sh`, `tasks/done/verifier-PR-6.json`. No test, no git command and no
`tasktool.py check` was run; `dispatch.sh` runs the check after this session. The cause in §1 is therefore a
reading, and the worker measures it.

## 1. Situation

`test_labels_match_pre_change_golden` (`test_a8_fault_type_column.py:82-95`) and
`test_pre_change_null_rows_keep_their_label` (`:98-101`) both assert `snapshot == json.loads(GOLDEN)`: exact
equality of the whole response tree, floats included.

In the local venv (Python 3.13.18) the first test fails on one value, on the base ref as well: golden
`slope_per_hour` `-3.4800000000000004` (`a8_fault_labels.json:1678`), computed `-3.480000000000001`. The PR-6
verifier saw both tests fail in its control run with every PR-6 trigger off (`verifier-PR-6.json`, evidence 3),
and PR-6 FAILed on `affected-tests.sh --full` for that reason alone. The same failure was recorded in ADR-023 and
ADR-027 §2 and worked around per task each time.

**Likely cause (by reading, to be measured by the worker).** `_slope_per_hour` sums floats with the builtin
`sum()` (`anomaly_episode_trend.py:34-37`). CI installs Python 3.11 (`python-deps/action.yml:21`); the local venv
is 3.13. Since Python 3.12 the builtin `sum()` over floats uses compensated summation, so the same inputs can
give a result that differs in the last digit. The golden was recorded with the older arithmetic, CI still runs
it, and both results are correct to within one unit in the last place. Neither is a defect of the product.

**The second test.** It makes the same comparison after setting `fault_type` to NULL, so the same float is
expected to differ there. That is expected, not shown: the PR-6 verdict gives its failure, not its diff. The
worker checks it first and stops if the differences are anything other than last-digit floats (§3).

## 2. Decision: tolerant on floats, exact on everything else, in the test only

The two golden assertions go through one comparison helper in the test file:

| Pair | Rule |
|---|---|
| dict / dict | the key sets must be equal; then each value recursively |
| list / list | the lengths must be equal; then element by element, in order |
| two numbers, at least one a `float` (a `bool` is not a number here) | `math.isclose(a, b, rel_tol=1e-9, abs_tol=0.0)` |
| anything else (strings, ints, bools, `None`, a container against a non-container) | `==`, as today |

- `rel_tol=1e-9` is the goal's value. The observed difference is about 2e-16 relative; a change of 1e-6 relative
  is rejected. So the test still catches any change of an output number that a reader could see.
- `abs_tol=0.0`: a golden `0.0` (`a8_fault_labels.json:1318`) must still be exactly zero. If the local run gives a
  non-zero value there, that is a second finding to report, not a reason to add an absolute tolerance.
- An int against a float (`2` against `2.0`) is compared by value, because `==` accepts that today and CI is
  green on it. Adding a type check would be a new assertion nobody asked for and could turn CI red.
- Labels, detector names, timestamps, counts, key sets and list lengths stay exact. "Not one byte of the labels"
  (the module docstring, `:1-7`) still holds; the docstring gets one sentence on the float rule.
- The golden file is not regenerated and not edited. The `A8_WRITE_GOLDEN` branch (`:84-85`) is unchanged and is
  not run by this task: on Python 3.13 it would write the new last digit into the golden and turn CI red.
- The helper is tested by itself (accepts the observed last-digit pair; rejects a 1e-6 relative change, a changed
  label, a missing key, an extra key, a changed list length, a changed int), so the tolerance cannot silently
  become "accept anything" (lessons: vacuous tests).

### Alternatives rejected

| Alternative | Cost |
|---|---|
| Regenerate the golden on Python 3.13 | The golden is by definition the output before migration 032; it would then fail in CI (3.11) on the same digit |
| `math.fsum` in `_slope_per_hour` | Changes product arithmetic under `src/` (backend-engineer), can change the last digit on 3.11 too, and so needs a new golden; the goal forbids a change under `src/` |
| Round floats before comparing (in the snapshot or with `pytest.approx` on the whole tree) | Rounding hides which values are floats and where; `pytest.approx` on nested data treats ints as approximate too and, in the versions that support nesting, does not check key sets the way the table above does |
| Keep the per-task "pre-existing on `origin/main`" rule (ADR-027 §2) | Every verifier run on an upload-path task pays a second run on a pristine copy, and `-x` hides the tests after the failure; PR-6 shows the rule is not in every task |
| Skip or xfail the tests locally, or key them on the Python version | The label check, the reason the tests exist, would stop running where agents work |
| Move the local venv to Python 3.11 | Would also work, and keeps local equal to CI; it is a devops and machine change with a wider effect than one test. Not decided here (§5) |

## 3. Decision: the task stops if the second test has another cause

Before editing, the worker runs both tests with `-vv` on its fresh worktree (`origin/main`) and reads the diff
of each. Both differ only in floats that agree within 1e-9 relative: same cause, go on. The second test differs
in a key, a label, a list length or a float beyond that tolerance: stop, report blocked with the output, change
nothing. A tolerant comparison would hide the float part and leave the task red for a reason this plan does not
cover.

## 4. Consequences

- `QA-A8` is built on `origin/main` (qa-engineer owns `tests/`; scope: the test file and `tests/api/golden/`).
  `tests/api/golden/` is in `files_scope` as the goal asks, but an acceptance check requires its diff to be
  empty.
- **PR-6 and the other release tasks do not see the fix until `main` is merged into
  `release/detection-v2`.** PR-6's base is the release branch (`verifier-PR-6.json`, evidence 1). After `QA-A8`
  passes and merges, the orchestrator brings `main` into the release branch before re-dispatching the PR-6
  verifier. PR-6 is not edited by this ADR; its `status: failed` and `attempts: 1` stay as recorded. Whether that
  attempt counts toward the retry limit is the orchestrator's call (ADR-027 §3 took the same view).
- The long ADR-027 §2 clause in existing tasks stays; it still covers other pre-existing failures.
- Any other test that compares this float exactly would fail the same way locally. By grep on 2026-12-10 no
  other test does (`tests/api/llm/test_f1_evidence.py:71` uses `approx`; `tests/api/test_anomaly_episodes.py`
  tests the sign only). The three `tests/fixtures/llm/*.json` packs carry `slope_per_hour` values from
  `src/api/services/llm/evidence.py`, a different function; the PR-6 full affected run did not report them.

## 5. Open points

1. The local venv (3.13) and CI (3.11) differ. This ADR removes one symptom. Aligning the two is a separate
   decision for Eugene (devops-lead: `.github/actions/python-deps/action.yml`, or the machine's venv).
2. The cause in §1 is a reading. If the worker's measurement contradicts it (for example the tests pass on
   `origin/main` in its venv), the worker reports what it measured and still delivers the comparison change.
