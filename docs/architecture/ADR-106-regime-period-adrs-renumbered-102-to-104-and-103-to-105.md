# ADR-106: The regime-period ADRs are renumbered (102 to 104, 103 to 105) by one text-only task, `RP-7`

- Status: proposed (2026-12-23)
- Deciders: Eugene (goal of 2026-12-23: the numbers, one task, its owner, its file list); architect (the rest)
- Tasks: `RP-7` in `.agents/tasks.json` (new). `RP-1` to `RP-6`: only the ADR numbers in `spec` and `notes` change.
- Related: the regime-period ADRs themselves (today `ADR-102-greenhouse-regime-periods-empty-and-no-crop.md` and
  `ADR-103-rp-1-scope-widened-…md`); `ADR-102-control-set-…md` and `ADR-103-kb-fix-and-retest-…md`, which keep
  their numbers; section 14 of the KB ADR, the same kind of renumbering one thread earlier.
- Number: 106. 104 and 105 are given to the two renamed files by this plan; Glob shows no `ADR-104*`, `ADR-105*`
  or `ADR-106*` file in this checkout.

## 0. What was read, what was not

Read on 2026-12-23 in the main checkout (branch `claude/project-thread-bzz2i1`, `.git/HEAD`), with Read, Grep and
Glob only: both regime-period ADRs in full; every line that holds `ADR-102`, `ADR-103`, `ADR-104` or `ADR-105`
under `src/`, `web/`, `alembic/`, `.github/`, `tests/api`, `tests/models`, `tests/db`, `tests/integration` and
`.agents/wip/`; the same lines of `.agents/tasks.json`; `.claude/hooks/pre_tool_use.py`;
`scripts/agents/dispatch.sh:85-160`; `.git/logs/HEAD`; `tasks/done/verifier-RP-6.json`.

The architect has no shell: nothing was run, `origin/main` was not compared, no branch other than the checked-out
one was read.

## 1. Context

Two threads wrote an ADR-102 on the same day, and two an ADR-103. The control-set ADR and the KB fix and retest ADR
are on `main` and keep 102 and 103. The regime-period thread (`RP-1` to `RP-6`, all passed) is not on `main` yet:
its branch `claude/project-thread-bzz2i1` holds `agent/RP-6` and a merge of `origin/main` (`.git/logs/HEAD:15-16`),
so this checkout has two files `ADR-102-*` and two files `ADR-103-*`.

What cites the regime-period ADRs by the old numbers (Grep, 2026-12-23): 36 files outside `docs/architecture/`
(14 under `src/`, 12 test files and 1 test helper, 7 under `web/` of which 2 are generated, 1 migration,
`.agents/wip/RP-1.md`), the two ADR files themselves, and `spec` and `notes` of `RP-1` to `RP-6`. In those 36 files
every `ADR-102` and every `ADR-103` means a regime-period ADR; each hit was read. All but one are comments or
docstrings; the one exception is a string value in a test,
`RECORDED_OUTSIDE_GATES = {"activity_in_empty_house": "ADR-102 D8"}` (`tests/models/test_site_detection_switch.py:28`),
of which the test uses only the keys (`:75`).

## 2. Decisions

### D1. Numbers: 102 becomes 104, 103 becomes 105 (Eugene's goal)

Both files keep their slugs. `ADR-102 D7` becomes `ADR-104 D7`, `ADR-103 D1` becomes `ADR-105 D1`, and so on.

**Open, and the reason for the dispatch guard on `RP-7`:** two places in this checkout already use the name
ADR-104 for something else, and neither was written by the regime-period thread.

- `.github/workflows/backend-tests.yml:102`: "PR 384 (ADR-104) deliberately deleted 126 tests of unused modules".
- The KB ADR, `:29` and `:566`: "ADR-104 is reserved for another thread" (quoted there as Eugene's goal of
  2026-12-23).

No `ADR-104*` file exists here, so there is no file collision today. But if "another thread" is the one of PR 384
and not this one, the new number repeats the problem this task removes, and the workflow comment would then point
at the regime-period ADR. The architect cannot tell which thread was meant. The plan follows the goal's numbers;
Eugene confirms them before the worker starts (section 5 item 1). If he names other numbers, the architect changes
them in this ADR and in the tasks; nothing else of the plan moves.

### D2. One task, one worker (backend-engineer), across five ownership rows (Eugene's goal)

The files belong to ml-engineer (`src/models/`, `src/config.py`), backend-engineer (`src/api/`, `src/db/`,
`alembic/`), qa-engineer (`tests/`), frontend-engineer (`web/`), the architect (`docs/architecture/`) and the
orchestrator (`.agents/wip/`). The architect's rule is one owner per task; the goal sets one task for all of them.
This is an exception made by the goal, recorded here, and not a precedent.

| Option | For | Against |
|---|---|---|
| **A. One task for backend-engineer (chosen by the goal)** | One commit, so no state in which the code cites two numbers for one ADR; one verifier run; the change is the same substitution in every file | One agent writes in four other owners' rows |
| B. One task per owner (as `KBR-1r` / `KBR-2r`) | Follows the ownership table | Five branches and five verifier runs for one substitution; the generated web files depend on the backend docstrings, so two of the tasks would be ordered; the architect cannot rename files (no shell), so the ADR rename needs a worker anyway |

Why A is safe enough: the edit carries no judgment of another owner's domain, and the acceptance proves that for
every hand-edited file by comparing it with `sed` applied to the base version. The PreToolUse hook checks
`files_scope`, not the role (`.claude/hooks/pre_tool_use.py:116-121`), so the scope below is enforced as written.

### D3. Base of the task: `claude/project-thread-bzz2i1`, not `agent/RP-6` and not `origin/main`

The two ADR files and `.agents/wip/RP-1.md` were committed on the thread branch only (`.git/logs/HEAD:5-6`; the
`RP-6` worktree holds `ADR-100` as its highest ADR file). `agent/RP-6` is merged into the thread branch
(`.git/logs/HEAD:15`), which is what `dispatch.sh:143` asks of a dependency. The orchestrator commits this plan on
the thread branch before dispatch and does not merge `agent/RP-7` into it before the verifier PASS (`lessons.md`).

### D4. What is edited, by whom

| Where | Change | Who |
|---|---|---|
| The 34 hand-written files of `RP-7`'s `files_scope` | every `ADR-102` to `ADR-104`, every `ADR-103` to `ADR-105`; nothing else | `RP-7` |
| `web/openapi.json`, `web/lib/api-types.gen.ts` | regenerated after the route docstrings change, never hand-edited (the three descriptions of the POST, PUT and DELETE regime-period operations cite D9) | `RP-7` |
| The two ADR files | `git mv` to `ADR-104-…` and `ADR-105-…` (same slugs); the same substitution inside; the title; the "Number" bullet replaced by the text of D5 | `RP-7` |
| `.agents/tasks.json`, `RP-1` to `RP-6` | the ADR numbers and the two file paths in `spec` and `notes`; the `goal` text gains the regime-period plan under its new numbers. Status, passes, attempts, acceptance and scope unchanged | architect (this commit) |

Not edited, by anyone: `ADR-102-control-set-*`, `ADR-103-kb-*`, `tests/research/`, `src/db/kb_search.py`,
`tests/api/kb/`, `tests/db/test_kb_search.py`, `tests/integration/test_pgvector_kb_search.py`, `docs/agronomy/`
(their numbers name the control-set and KB ADRs) and `.github/` (see D1). Branches `agent/RP-1` to `agent/RP-6`
and their worktrees keep the old numbers; they are history.

### D5. The "Number" bullets of the two renamed ADRs

A plain substitution would leave "so this is 102" beside the new number. The worker replaces each bullet with this
text, which states the history without the old identifiers, so a search for them in these two files finds nothing:

- In `ADR-104-greenhouse-regime-periods-empty-and-no-crop.md` (today `:10-11`):
  `- Number: 104. Written on 2026-12-23 under the number 102 and renumbered the same day, because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7). 101 is the taxonomy thread (a proposed document outside this checkout).`
- In `ADR-105-rp-1-scope-widened-…md` (today `:9-10`):
  `- Number: 105. Written on 2026-12-23 under the number 103 and renumbered the same day together with ADR-104 (written under the number 102), because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7).`

No decision text of either ADR changes.

## 3. Consequences

- After the merge, `ADR-102` and `ADR-103` each name one file and one plan.
- This ADR keeps the old numbers in its text on purpose; it is the record of the change and is not in `RP-7`'s scope.
- A reader of the `agent/RP-*` branches or of commit messages before `RP-7` finds the old numbers; this ADR is the
  key.

## 4. Not verified (no shell)

That `origin/main` has no `ADR-104*` or `ADR-105*` file and that no open branch holds one; what "ADR-104" in
`backend-tests.yml:102` refers to; that the thread branch still holds what was read here when the worker starts;
every command in the acceptance list of `RP-7`. No test count and no metric is briefed.

## 5. Open points for Eugene

1. **Is 104 free?** See D1. `RP-7` carries a dispatch guard: it is not dispatched before this is answered.
2. The comment in `backend-tests.yml:102` stays as it is. If it means another document, its owner (devops-lead)
   may want to name that document there once the regime-period ADR is ADR-104.
