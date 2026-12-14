# ADR-061: SDX-3 review notes N1-N5 are applied in the same PR (task `SDX-6`)

- Status: Accepted (2026-12-14). Eugene's goal brief: every note of `docs/review/claude-sdx-3-e2e.md` is applied on
  branch `claude/sdx-3-e2e`, in the same PR; one small qa task.
- Date: 2026-12-14
- Deciders: Eugene (apply N2-N5 in one task `SDX-6`, its owner, its two files, its base; N1 is a status check only);
  architect (how each note is applied, below)
- Follows: ADR-056 (§2 D1-D7 are what SDX-3 tests; D9 created the shared helper module). No decision of ADR-056
  changes.
- Tasks: `SDX-6` (qa-engineer, tests only).
- **Number.** 060 is the highest ADR in this checkout, so this is 061. `origin/main` was not listed (the architect
  has no shell). Before the PR the orchestrator runs
  `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-061'`; it must print
  nothing, otherwise this file takes the next free number.

## 0. What was read

No shell; no command, test or git command ran. Read on 2026-12-14 in the main checkout, which is on branch
`claude/sdx-3-e2e` (`.git/HEAD`; the local and the remote ref both point at `91d13e1`):

- `docs/review/claude-sdx-3-e2e.md` (PASS WITH NOTES, N1-N5), `tasks/done/verifier-SDX-3.json` (PASS).
- `tests/api/llm/test_f1_site_detector_alerts_e2e.py` (whole file), `tests/api/_site_detection_helpers.py` (whole
  file), `tests/api/test_site_detection_enqueue.py:1-70`, `tests/api/test_anomaly_episode_persistence.py:51-55,
  122-130`, `tests/fixtures/llm/f1_harness.py` (whole file).
- `src/api/services/anomaly_episode_writer.py:282-325`, `src/api/services/llm/types.py:230-240`,
  `src/workers/llm_explain_consumer.py:100-164`, `src/api/services/llm/providers/anthropic.py:56` (grep).
- `.agents/tasks.json`: SDX-1 to SDX-5.

## 1. The five notes

| Note | What it says | Disposition |
|---|---|---|
| N1 | The branch diff sets SDX-3 to `in_review`; the task is `done` / `passes: true` | **D1.** Status only; no edit by the architect |
| N2 | The e2e file imports `_mock_detector`, `FIXTURE_A`, `GH_ID`, `TENANT` from another test module (`:51-54`) | **D2**, `SDX-6` |
| N3 | "Own episodes" are derived by excluding `stuck_tolerant` and `stuck_fault`; the writer also skips `lstm` (`:475-486`) | **D3**, `SDX-6` |
| N4 | The egress test scans only `payload_json` (`:412-419`) | **D4**, `SDX-6` |
| N5 | Unused loop variable `queue` (`:275`) | **D5**, `SDX-6` |

## 2. Decisions

**D1. N1 needs no task and no architect edit.** In this checkout `.agents/tasks.json` already shows SDX-3 with
`"status": "done"`, `"passes": true` (`:3885-3886`), and no task in the file is `in_review`. The architect does not
write `status` or `passes`; `dispatch.sh` does.

- Not checked: whether that state is committed. The architect cannot run git, so the `in_review` hunk the review saw
  may still be the committed content with the fix only in the working tree.
- The orchestrator checks before the PR: `git show HEAD:.agents/tasks.json` shows SDX-3 `done` / `passes: true`.
  The architect commit that adds `SDX-6` (trailer `agent-role: architect`) carries the file as it is now, so
  committing it settles N1.
- After this ADR, `.agents/tasks.json` differs from `origin/main` by the new task, on purpose. The review's remark
  that the file is outside SDX-3's `files_scope` stays true and is harmless: it is the orchestrator's commit, not the
  worker's.

**D2. N2: the e2e file takes the four names from `tests/api/_site_detection_helpers.py`.**
The helper already re-exports `FIXTURE_A`, `GH_ID` and `TENANT` (`_site_detection_helpers.py:40-45`); `SDX-6` adds
`_mock_detector` to that import, to `__all__` and to the docstring. The e2e file then has no `from tests.api.test_*`
import.

- **Named imports only.** The helper also re-exports the autouse fixture `_enabled` (it clears
  `SITE_DETECTORS_ENABLED` and `SITE_INVENTORY_ENABLED`), a `factory` fixture and `enqueue_spy`
  (`:50-57`, `:77-81`). The e2e file sets those two variables in its own `_env` fixture (`:194-199`) and defines its
  own `factory` (`:202-207`). Importing any of the three fixtures would change or shadow that set-up. The task
  forbids it and an AST check in the acceptance pins the exact four names.
- **Cost.** Importing the helper imports four other test modules at collection
  (`test_anomaly_episode_persistence`, `test_site_detection_runner`, `test_site_detection_triggers`,
  `test_site_inventory_upload_hooks`). `test_site_detection_enqueue.py` already does this in the same suite, so no
  new module is loaded per xdist worker. A run of the e2e file alone collects a little slower; not measured.
- **The aliases stay.** `GH_ID as UPLOAD_GH` and `TENANT as UPLOAD_TENANT`: the file's own `TENANT` and `GH` come
  from `tests/fixtures/llm/f1_harness.py` (`:55`).
- *Rejected: a second, smaller helper module for the e2e file.* Two modules would import private names of
  `test_anomaly_episode_persistence.py`; ADR-056 D9 wants one.
- *Rejected: moving `_mock_detector` out of its source module.* Five other test modules import it from there
  (grep), and ADR-056 D9 already declined to edit the source modules.
- Not solved: those five modules, and `tests/api/llm/test_explain_enqueue_upload_sites.py:24`, keep their direct
  cross-module imports. They are not in this review.

**D3. N3: the exclusion list adds `"lstm"`, and the comment names the writer's skip set.**
`persist_upload_episodes` skips `stuck_fault` and `lstm` (`anomaly_episode_writer.py:282-284`, `:310-311`), so
neither is ever one of the upload's own offered ids. The test's filter becomes
`not_in([STUCK_ID, "stuck_fault", "lstm"])`, and the comment says why each is excluded.

- Today nothing changes: `_mock_detector()` scores below the threshold (`test_anomaly_episode_persistence.py:122-130`)
  and LSTM is score-only since ADR-014 B9, so there is no `lstm` row. The worker reports the measured size of the
  set before and after.
- *Why the filter and not only the comment (the review allows either):* the filter then states the writer's contract.
  With the comment alone, a future `lstm` row that is correctly not offered would fail the test, and the fix would be
  this same edit.
- It hides no bug: the assertions stay equalities on the message ids and the explanation rows. An `lstm` row that
  is offered adds a message and fails; one that is not offered is the contract.
- The literal is written in the test, not imported from `_UPLOAD_SKIP_DETECTORS`. A test that reads the private
  constant would follow any change to it silently.

**D4. N4: the egress test also scans `req.system` of every recorded request.**
`RecordingProvider` records the full `LlmRequest` (`f1_harness.py:71`, `:78`). After the payload loop the test
asserts that requests were recorded, that each `system` is a non-empty string, and that it holds neither the tenant
nor the greenhouse id.

- Not vacuous: two verifier mutations at `llm_explain_consumer.py:153` (append `msg.tenant_id`, then
  `msg.greenhouse_id`, to the system text) must fail the test.
- What is still not scanned: `LlmRequest.tools` (the F1 consumer passes none, `llm_explain_consumer.py:151-158`),
  `output_schema` (a class), and what a real provider adds itself (`anthropic.py:56` appends a fixed instruction;
  the double does not run it). `req.evidence` is the pack whose guarded serialisation is `payload_json`, already
  scanned.
- No equality with `F1_SYSTEM_PROMPT`: the prompt text is pinned by `test_f1_site_detectors.py`; this test is about
  ids only.

**D5. N5: `for _, msg in ...` in `_drain`.** The queue name is already filtered in the comprehension (`:275`).

**D6. One task, no `depends_on`, base `origin/claude/sdx-3-e2e`.**
SDX-3 passed but is not merged into `origin/main`, and `dispatch.sh` starts a dependent task only when its
dependency is merged there. So `SDX-6` has no `depends_on` and checks in STEP 0, by content, that SDX-3's file and
the helper are on its base (the SDX-4 / SDX-5 pattern, ADR-056 §7). Both files are under `tests/`, qa-engineer's
row; there is no `src/` change.

## 3. Consequences

- The PR of `claude/sdx-3-e2e` gains one commit that changes two test files. No test is added, removed or renamed.
- The orchestrator does not merge `agent/SDX-6` into `claude/sdx-3-e2e` before the verifier PASS (lessons.md, T3).
- Whether the small change needs a second review pass is the orchestrator's and Eugene's call.

## 4. Open points

1. Whether SDX-3's `done` status is committed on the branch (D1): the orchestrator checks.
2. `origin/main` and `origin/claude/sdx-3-e2e` were not listed; `SDX-6` STEP 0 checks its base by content.
