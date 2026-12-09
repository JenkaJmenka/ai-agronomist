# ADR-027: P1b-g acceptance fix (route check via OpenAPI, pre-existing local failures)

- Status: Accepted (2026-12-09, Eugene's goal brief)
- Date: 2026-12-09
- Deciders: architect (for Eugene)
- Source: verifier FAIL `tasks/done/verifier-P1b-g.json` (`failure_type: acceptance`). The verifier found the code,
  the scope and criteria 1, 3, 4, 5 met; criteria 2 and 6 failed for reasons outside the diff.
- Related: ADR-026 §6 (read API); ADR-025 §7 W6 (verifier checks must run without git state changes);
  `.agents/rules/common.md` rule 1 (re-run before calling a failure "pre-existing").
- Tasks: P1b-g, acceptance criteria 2 and 6 rewritten. Spec, `files_scope`, `depends_on`, `assignee` and the other
  four criteria are unchanged.

## 1. Criterion 2: check the routes through `app.openapi()["paths"]`

**Problem.** The criterion collected `{r.path for r in app.routes}`. With FastAPI 0.165.0 (pinned,
`requirements.txt:12`) `app.routes` holds one `_IncludedRouter` wrapper per `include_router` call, and those have no
`.path`, so the command raises `AttributeError` on any branch, including `origin/main`. It could never pass.

**Decision.** The criterion asserts that `app.openapi()["paths"]` has a `get` operation under both
`/api/greenhouses/{greenhouse_id}/channels` and `/api/greenhouses/{greenhouse_id}/channels/events`.

**Trade-offs.**
- *OpenAPI paths (chosen)*: this is the public contract that P1b-h snapshots into `web/openapi.json`, and it does not
  depend on how FastAPI stores routes internally. Checking `get` also catches a route registered with the wrong method.
- *Walking the `_IncludedRouter` wrappers (rejected)*: that relies on a private type that already changed once.
- *A route that is excluded from the schema would be missed.* The spec does not ask for `include_in_schema=False`,
  and criterion 1 exercises both routes through HTTP anyway, so nothing is lost.

## 2. Criterion 6: a failure that also fails on `origin/main` is pre-existing

**Problem.** `scripts/agents/affected-tests.sh` failed on
`tests/api/test_a8_fault_type_column.py::test_labels_match_pre_change_golden`: the last float digit of
`slope_per_hour` differs from the golden (`-3.4800000000000004` vs `-3.480000000000001`). The diff touches no
scoring or anomalies code, and the CI full suite passes this test on `main`. The worker cannot fix it inside its
`files_scope`. The script also runs pytest with `-x`, so every affected test after the failure did not run at all.

**Decision.** Criterion 6 still requires `affected-tests.sh` to exit 0. If it does not, each failing test counts as
pre-existing only when all of these are true:
1. its file is not in `git diff origin/main --name-only`;
2. it fails the same way (same test id, same assertion) on a pristine copy of `origin/main`, made with
   `git archive` into a temp directory and run with the main checkout's venv Python. That command is read-only for
   git, so the verifier can run it (ADR-025 W6; the PreToolUse hook blocks `checkout`, `stash`, `reset` and the like
   for the verifier);
3. every other affected test still passes: the verifier re-runs the `--list` output with each pre-existing test
   passed to `--deselect`, without `-x`.

The verifier lists every pre-existing failure in its evidence (test id, output on the branch and on `origin/main`).
These failures do not fail the task. Any other failure does, and so does an `origin/main` run that cannot be carried
out.

**Trade-offs.**
- *Reproduce on `origin/main` (chosen)* or exempt the named test by id. An id exemption would also hide a real
  regression in that test caused by the diff. Reproducing it on `origin/main` shows that the diff did not cause it.
- *Re-run without the failing test (chosen)*: otherwise `-x` would let the unrun tests through unchecked.
- *Not chosen: fixing the golden or the float in this task.* The test and the scoring path are outside P1b-g's
  `files_scope` and owner. The CI full suite stays the merge gate and passes this test on `main`, so the local
  difference does not block the merge. If it starts failing in CI, it needs its own task (qa-engineer for the golden,
  ml-engineer if the scoring arithmetic is the cause). Recorded here; no task is created now.

## 3. Consequences

- P1b-g can pass on its existing code. Re-dispatching the verifier is enough; the worker does not need another run.
- `attempts` is left as `dispatch.sh` recorded it. The FAIL came from the criteria, not the work, so the orchestrator
  may treat it as not counting toward the retry limit (`.agents/README.md`: attempts count FAILs caused by the work).
- Other tasks still carry a bare "`scripts/agents/affected-tests.sh` exits 0" (for example P1b-f). They are not
  changed by this ADR, which is limited to P1b-g by the brief. If the same local failure stops them, the §2 wording
  can be applied to them too.
