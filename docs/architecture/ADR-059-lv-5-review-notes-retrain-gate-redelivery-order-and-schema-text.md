# ADR-059: LV-5 review notes: full retrain obeys the LSTM switch, the disabled guards run after the redelivery check, one shared reason constant, and the schema names `disabled`

- Status: Accepted (architect, 2026-12-11)
- Date: 2026-12-11
- Deciders: architect (design and task cut); Eugene (standing rule: every review note is applied in the same pull
  request; every merge)
- Context: `docs/review/agent-LV-5.md` (code-reviewer, PASS WITH NOTES) on the stack LV-1 .. LV-5 (ADR-055 §3)
- Related: ADR-055 §3 (D-B1 .. D-B7, §3.4, §6 Q4), ADR-057 (LV-2 STEP 0)
- Tasks: `LV-6` (ml-engineer), `LV-7` (backend-engineer), `LV-8` (frontend-engineer), stacked on `agent/LV-5`.
  Changed: the `status` and `passes` of `LV-2` and `LV-3` (N1). No other existing task is changed.

**Number.** 056 is on `main` (`ADR-056-f1-explains-site-detector-alerts.md`, present in every `.claude/worktrees/*`
checkout). 057 and 058 are in the main checkout and, by the orchestrator's brief, in the pipe pull request #296.
No ADR-059 or higher exists in this checkout or any worktree (Glob over `/home/user`, 2026-12-11). This session had
no shell, so `origin/main` itself was not listed: the orchestrator runs
`git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep -E 'ADR-059'` before committing,
and renumbers this file and the task texts that cite it if that prints a line.

**What was read, what was not run.** Read on 2026-12-11 in `.claude/worktrees/LV-5`:
`src/workers/training_consumer.py:1-183`, `src/workers/retrain_consumer.py:1-152`, `src/api/routes/models.py:1-209`,
`src/api/services/lstm_switch.py:1-20`, `src/api/services/upload_portions.py:172-192, 575-684`,
`src/api/schemas/live.py:45-168`, `src/db/jobs.py:100-125, 215-240, 281-318`, `tests/api/test_lstm_switch_learning.py:1-235`;
by Grep: `src/config.py` (LSTM lines 165-189), `src/live/scoring.py:35, 48, 309-332`,
`src/live/detector_resolver.py:35-68, 130-135, 210-212`, every `shadow_retrain` / `retrain_consumer` /
`handle_retrain_job` / `handle_online_portion` / `/train` reference under `tests/`, `src/`, `scripts/`, and every
`lstm_disabled` / `threshold_method` / detector_state description text in the worktree. Also `tasks/done/verifier-LV-2.json`
and `verifier-LV-3.json` (both `"verdict": "PASS"`). Not run: any command, test or git command.

## 1. The notes and where each goes

| note | what | decision | where |
|---|---|---|---|
| N1 | LV-2 `in_progress`/false, LV-3 `todo`/false, although both verdict files say PASS | set both to `done` / `passes: true`; `attempts` unchanged (LV-2: 1, LV-3: 0) | `.agents/tasks.json`, this plan's commit |
| N2 | `POST /api/models/{tenant_id}/train` still queues a full LSTM retrain with the switch off | D1 | LV-7 |
| N3 | `training_consumer` guard runs before the redelivery check and can flip `completed` to `failed` | D2 | LV-7 |
| N4 | an async upload job that spans the restart that flips the switch gets mixed scoring | D5, deploy note | ADR-055 §3.4 (edited), LV-8 `notes` |
| N5 | ADR-055 D-B5 says "skipped: lstm_disabled"; the code writes `failed` with `LSTM_DISABLED_DETAIL` | the code is right; the ADR text is corrected | ADR-055 D-B5 (edited) |
| N6 | the `detector_state` field description does not name `disabled` | D4 | LV-7 (text), LV-8 (regenerate) |
| Type hints, minor | `"lstm_disabled"` is a literal in `src/live/scoring.py:331` and a constant in `lstm_switch.py:13` | D3 | LV-6 (constant), LV-7 (use it) |
| Tests, gap | `upload_portions.py:657`, the `not lstm_enabled()` half, is caught by no test (LV-2 mutant 4) | one enabled-side test | LV-7 |
| Tests, `await_count >= 4` | loose, "acceptable" | no change asked; none made | – |
| Tests, subprocess timeout 300 s | "fine as a ceiling" | no change asked; none made | – |
| Security, Performance, Frontend | observations, no change asked | none | – |
| Frontend, deploy order | web before the variable | kept; restated in LV-8 `notes` | LV-8 |

## 2. Decisions

### D1 (N2): full retrain obeys the switch, in the route and in the worker

ADR-055 D-B1 says `False` skips "cold-start training and online learning", and the point of the switch is that no
LSTM runs. Full retrain is LSTM training, so it stops too; keeping it on purpose was the alternative the review
offered and is rejected: it burns worker CPU on torch and can register a model that nothing loads while the switch
is off.

- **Route** `train_customer_model` (`src/api/routes/models.py:46-87`): after `enforce_tenant_access` (`:58`) and
  before the lazy imports, the `ModelRegistry` query (`:64`), `create_job` (`:67`) and `publish_json` (`:73`):
  `if not lstm_enabled(): raise HTTPException(status_code=409, detail=LSTM_DISABLED_DETAIL)`, exactly D-B6. No job
  row is created, nothing is published. The other routes of `models.py` (read, rollback, activate, delete,
  training-status) only touch registry rows and stay as they are, like the read-only learner routes of D-B5.
- **Worker** `handle_retrain_job` (`src/workers/retrain_consumer.py:54-67`): after the claim
  (`try_transition(..., "pending", "running")`, `:56-61`, its redelivery check) and before `resolve_checkpoint`
  (`:64`) and `TransferLearner` (`:65`): when not `lstm_enabled()`, one info log and
  `set_job_result(db, msg.job_id, status="failed", error=LSTM_DISABLED_DETAIL)`, then return. A job that was
  queued before the restart that turned the switch off ends `failed` with the shared detail, as an online portion
  does (D-B5). A redelivered message whose job is no longer `pending` is skipped by the claim before the guard, so a
  finished job is never rewritten (the N3 rule, applied here from the start).
- Shadow retrain (`src/models/shadow_retrain.py`) is called only from operator scripts under `scripts/`
  (`shadow_retrain_cold_start.py`, `shadow_compare_cold_start.py`, `shadow_activate_cold_start.py`), never from the
  api or worker. It is not gated: an operator who runs it chose to. This answers ADR-055 §6 Q4 for the retrain
  worker; Eugene can still ask for the scripts to refuse.

### D2 (N3): the online-portion guard moves after the redelivery check

In `handle_online_portion` (`src/workers/training_consumer.py:75-111`) the disabled block (`:80-91`) moves to after
the `existing.scalar()` redelivery return (`:97-109`) and before `try_transition` (`:111`). The redelivery check reads
only `JobPortion` and loads no model, so D-B5 still holds: no `_get_manager`, no `_load_base_model`. A portion that
was recorded before the restart is ignored as today; a portion that was never recorded fails the job with the shared
detail. Alternative rejected: a status check inside the guard (`set_job_result` only when the job is not terminal);
it adds a query and duplicates the redelivery rule the function already has.

### D3 (type-hint note): one `LSTM_DISABLED_REASON`, in `src/config.py`

`src/live/` must not import `src.api` (`detector_resolver.py:35-43`), which is why `scoring.py:331` repeats the
literal. The constant moves next to the switch: `LSTM_DISABLED_REASON: str = "lstm_disabled"` in `src/config.py`
directly after `LSTM_VAE_ENABLED` (`:189`), ml-engineer's file (LV-6). `src/api/services/lstm_switch.py` keeps its
public name `LSTM_DISABLED_REASON` (its importers do not change) but binds it to `src.config.LSTM_DISABLED_REASON`;
`src/live/scoring.py` uses the config constant instead of the literal (LV-7). The value does not change, so no
response and no test expectation changes. `LSTM_DISABLED_DETAIL` stays in `lstm_switch.py`: only the API and workers
use it.

### D4 (N6): the `detector_state` description names `disabled`

One sentence is added to the `Field(description=...)` of `LiveStatusResponse.detector_state`
(`src/api/schemas/live.py:151-160`): "'disabled' = the LSTM-VAE is switched off (LSTM_VAE_ENABLED=false), no model is
looked up and the rules still run on every tick." (LV-7). The frontend then regenerates `web/openapi.json` and
`web/lib/api-types.gen.ts` with the repository generator (LV-8); the only expected change in both is that
description. The `openapi-drift` CI job is red on `agent/LV-7` until LV-8, the same arrangement as LV-3 → LV-5.

### D5 (N4): in-flight async uploads at the flip

Not changed in code: the job does not fail and rule alerts are unaffected; a fix (a per-job switch snapshot in the
job payload) would add state for a one-time operator action. The deploy note goes into ADR-055 §3.4 and on the
decision card: let in-flight async upload jobs finish (none `running` or `pending` on the Operations page) before
setting or unsetting `LSTM_VAE_ENABLED` and restarting; a job that spans the restart mixes LSTM-scored and unscored
portions and calibrates its threshold over the partial score set. The same holds for online-learning and retrain
jobs: after D1 and D2 they end `failed` with the shared detail.

### Enabled-side test for `upload_portions.py:657`

A test with the switch on that calls `finalize_scores` over portions with no score (zero windows) and asserts that
`_calibrate_upload_threshold` was called once and `threshold_method != "lstm_disabled"`. Monkeypatching
`upload_portions._calibrate_upload_threshold` with a spy that returns a fixed pair makes the test independent of how
`calibrate_threshold` treats an empty array. It kills LV-2's mutant 4. It sits in LV-7: the line is backend's
LV-2 change, and `CLAUDE.md` lets a worker include tests for its own area's change when `files_scope` lists them;
no qa task is needed, because no note asks for a test of code outside the backend's change.

## 3. Pins searched (lessons: find pinned old tests first)

Grep over `tests/` of `.claude/worktrees/LV-5`, 2026-12-11:

- `tests/api/test_models.py:63-80` (`test_train_customer_model_endpoint`) posts `/api/models/test_cust/train` with
  the switch at its default (on): unchanged by D1.
- `tests/workers/test_training_consumers.py:145-165` (`handle_online_portion`, two portions and a redelivery) and
  `:170-225` (`handle_retrain_job`): switch on, unchanged by D1 and D2.
- `tests/api/test_lstm_switch_learning.py:203-234` (`test_disabled_training_consumer_loads_no_model`): a real
  SQLite session with no recorded portion, so the moved guard (D2) is still reached after the redelivery check and
  the job still ends `failed` with the detail. Stays green by reading; the LV-7 acceptance runs it.
- `tests/live/test_lstm_switch_live.py:165` and `tests/api/test_lstm_switch_upload.py:155, 213, 264, 295` assert
  the literal `"lstm_disabled"`: D3 keeps that value.
- No test asserts the text of the `detector_state` description (Grep for "resolution is failing" and "Whether this
  scope can score": only `src/api/schemas/live.py`, `web/openapi.json:13847`, `web/lib/api-types.gen.ts:4351`).

No pin found, so no fix task is planned. LV-7 is told to stop and report if an existing test fails.

## 4. Tasks and the pull request

| task | owner | base | what |
|---|---|---|---|
| LV-6 | ml-engineer | agent/LV-5 | D3: `LSTM_DISABLED_REASON` in `src/config.py` |
| LV-7 | backend-engineer | agent/LV-6 | D1, D2, D3 use, D4 text, the `:657` test, tests for D1 and D2 |
| LV-8 | frontend-engineer | agent/LV-7 | D4: regenerate `web/openapi.json` and `web/lib/api-types.gen.ts` |

The tasks are stacked in a line so that every note lands on one branch. **The pull request becomes `agent/LV-8`
into `main`** (LV-1 .. LV-8); it replaces `agent/LV-5`. It merges after LV-8's verifier PASS, a code review of
`agent/LV-8`, a green CI (backend full suite, web-ci, openapi-drift) and Eugene's yes on the decision card.

The architect-owned parts are done in this session and go into the same pull request through the orchestrator's
`agent-role: architect` commit: this ADR, the N1 status fix, and the ADR-055 edits (N4 deploy note in §3.4, N5
wording of D-B5, the retrain sentence of §3.4 and §6 Q4). ADR-055 is not on `agent/LV-5` today (it is in the main
checkout only), so the orchestrator commits ADR-055 together with this ADR on the pull-request branch, or, if
ADR-055 has meanwhile landed on `main` or in another open pull request, commits the ADR-055 edit where that file
lives and says so on the decision card.

Single replica (`CLAUDE.md`): no task adds a cache or per-process state; the guards read `src.config` at call time.

## 5. Questions for Eugene

None block these tasks. ADR-055 §6 Q4 is answered for the retrain worker by D1; shadow retrain stays an
operator-run script (D1, last point). Say so if the scripts should refuse too.
