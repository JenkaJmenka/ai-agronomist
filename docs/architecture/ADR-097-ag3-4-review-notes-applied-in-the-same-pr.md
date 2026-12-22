# ADR-097: AG3-4 review notes N1 to N8 applied in the same PR (AG3-R4, PR 356)

- Status: **Accepted, 2026-12-22.** Planned as task `AG3-6`; N1 is applied in `.agents/tasks.json` by this plan.
- Date: 2026-12-22
- Deciders: Eugene (the goal: every review note goes in the same PR; the merge); architect (everything below)
- Amends: ADR-096 §7 (the `completeness.stop` field and the label of `unknown.all_records`) and §10 (the state of
  `AG3-2`).
- Review: `docs/review/claude-project-thread-75x6lh.md` (AG3-4, PASS WITH NOTES, 2026-12-22). The line references
  below are to the files in the working checkout, which carries the AG3-4 code, read on 2026-12-22.
- **Number.** 097 is the next free number: `docs/architecture/ADR-09*` here runs to 096, and the Glob
  `docs/architecture/ADR-1*` found nothing (2026-12-22). I had no shell to list `origin/main`. Before committing,
  the orchestrator runs `git ls-tree --name-only origin/main docs/architecture/ | grep ADR-097`. If that prints
  anything, this file takes the next free number.

## 1. Context

The review passed AG3-4 with eight notes. None of them blocks the merge. Eugene's rule is that every note goes in the
same PR. N2, N3, N4, N5 and N8 are edits under `tests/research/ai_review_eval/` (qa-engineer, the `tests/` row).
N1 is a state change in `.agents/tasks.json` (architect). N6 and N7 need no change. So the plan has one task,
`AG3-6`. It stacks on `agent/AG3-4` with no `depends_on`, which is the ADR-093 / ADR-095 pattern. The orchestrator
merges `agent/AG3-6` into the PR 356 branch only after the verifier passes it (lessons.md, T3).

`AG3-5`, the paid run, keeps `depends_on: ["AG3-4"]`. The goal says not to change other tasks. AG3-6 is merged
into the same PR before that PR reaches `origin/main`. So once AG3-4 is on `origin/main`, AG3-6's fixes are there
too, and the paid run uses them.

## 2. Decisions, note by note

| # | Note | Decision | Trade-off |
|---|---|---|---|
| N1 | AG3-2 stays `todo` with its dependencies met, so a "ready tasks" listing shows a paid run that is superseded (`.agents/tasks.json`, AG3-2) | **AG3-2 is set to `status: "escalated"`, and its `notes` end with `superseded by AG3-5, never dispatch`.** The orchestrator never dispatches AG3-2. `escalated` is one of the allowed statuses (`.agents/README.md:40`; `STATUSES` in `scripts/agents/tasktool.py:49-51`). `status` is one of the fields any commit may change (`MUTABLE_FIELDS`, `tasktool.py:35`). The `notes` edit is accepted only from a commit with the trailer `agent-role: architect`, which this plan's commit carries (`tasktool.py:149-176`). The record is kept and not deleted. `passes` stays `false` and `attempts` stays `0`. | `escalated` normally means "3 FAILs, Eugene decides". Here it means "taken out of the loop by Eugene's decision", and the note says which. **It is a signal, not a mechanical lock:** `dispatch.sh` checks `attempts` and the dependencies (`dispatch.sh:124-144`), not `status`, so a deliberate `dispatch.sh worker AG3-2` would still start. A hard guard (a `superseded` status, or dispatch.sh refusing `escalated`) is a devops-lead change in `scripts/agents/`. This goal adds one task only, so that guard is **open for Eugene** and is not planned here. |
| N2 | `assert code == 0 or "stopped: ceiling" in err` (`test_run.py:381`), where the outcome is fixed | In `test_pre_check_refuses_an_arm_above_the_ceiling`, case 2 asserts `code == 3`, `"stopped: ceiling" in err` and `len(provider.requests) == <expected>`. The test computes `<expected>` itself, from the fake provider's reported tokens, `price2` and each call's bound by the ceiling rule (recorded spend plus the next call's bound must be at or below USD 20). It does not call the runner's helpers to do this. The reviewer's reading gives one call. The worker reports the measured count. If it differs from the independently computed value, the worker stops and reports; neither value is tuned. The `>= 1` and `!= 2` assertions are replaced by these stronger ones, not kept beside them. | None. The case is deterministic. |
| N3 | `completeness.stop` copies the run's stop line into both arms (`score.py:392-399`) | **`stop` is set only on an arm with `recorded < planned`; otherwise it is null.** The field keeps its name, so the report keys of ADR-096 §7 do not change. The Markdown completeness line (`score.py:496`) follows the field, so a complete arm shows `stop: none`. `test_ceiling_stop_report_counts_missing` (`test_score.py:410-414`) expects `stop: None` for arm `with_repeats` (14 of 14) and the ceiling line for arm `no_repeats` (7 of 14), and asserts the Markdown line of both arms. | The run-level stop line now appears only on the cut arm. The run's own stop is still in the meta, and the AG3-5 report quotes it from there. Renaming the field to `run_stop` was rejected: it would change a report key and still copy the line into a complete arm. |
| N4 | `unknown.all_records` adds arms and parts together (`score.py:408`, Markdown `:520`) | The JSON key stays as it is, because ADR-096 §7 asks for this figure. The Markdown line reads `- unknown, all records (summed over arms and parts, not a per-part figure): …`. A test asserts that this exact label is in the Markdown. | None. |
| N5 | `score.py:275` calls the private `runner._onset` | `run.py:204` `_onset` is renamed to the public `onset_of`. Every caller in `run.py` (`:214`) and `score.py` (`:275`) uses the new name, and no `_onset(` definition or call is left in either file. A test checks that score orders episodes as the runner plans them. It asserts that the episode order of the provisional file's run-1 entries for each arm and part equals the order of the run-1 calls of `run.plan_calls` for that arm and part, on a fixture where onset order differs from `episode_id` order. | Renaming a private helper later would now break code visibly at import, not silently. |
| N6 | `# type: ignore[arg-type]` for the duck-typed egress object (`run.py:684`, `score.py:313`, `:321`) | **Accepted, no change:** the duck typing is already accepted by ADR-095 N4 and ADR-096 §4.1, and a `Protocol` in `run_ab` would need a `kb_eval` change outside this goal. | — |
| N7 | Plan commit and worker change on one branch | Nothing to do (goal). The orchestrator checks the `agent-role: architect` trailer and the `check-tasks` CI job before the PR, as the review says. | — |
| N8 | `monkeypatch.undo()` in the middle of `test_cards_cover_dev_and_test_episodes` (`test_cards.py:554`) | **A separate test.** The blocked case (`test_cards.py:551-561`) moves, with its assertions unchanged, into its own test `test_cards_block_on_a_dev_episode_without_a_site_row`, which takes its own function `monkeypatch`. The `monkeypatch.undo()` call is removed. `test_cards_cover_dev_and_test_episodes` keeps everything above line 551. | One more test function. Each test now owns its patches, and a fixture added later cannot lose its patches silently. |

## 3. Consequences

- The report of AG3-5 shows a stop line only on the arm that was cut. The summed unknown figure carries its own
  warning, so it is not quoted as a per-part figure.
- `run.py`'s public surface gains `onset_of`. No `src/` code imports this package (AG3-4 acceptance 4 still holds).
- No constant, cap, prompt, price rule or ceiling changes. No paid call, no tenant file, no flag change.
- AG3-2 is `escalated` with the note. Until Eugene decides on a mechanical guard (N1), the orchestrator's rule
  is the only thing that stops a deliberate dispatch.

## 4. Tasks

| Id | Owner | Base | What |
|---|---|---|---|
| `AG3-6` | qa-engineer (claude-opus-5-5) | `agent/AG3-4`, no `depends_on` | N2, N3, N4, N5, N8 in `tests/research/ai_review_eval/` |

N1 is done in this plan's `tasks.json` edit (AG3-2: `status`, `notes`). No other task changes.

## 5. Not verified by the architect (no shell)

I ran no commands, and no test has been run against this plan. I have not checked that `origin/main` has no
ADR-097, or that the call count the reviewer gives for N2 is right; the worker measures it. I have also not checked
that the fixtures of `test_score.py` already give an onset order different from the `episode_id` order. If they do
not, the worker extends the fixture for the N5 test and does not weaken another test.
