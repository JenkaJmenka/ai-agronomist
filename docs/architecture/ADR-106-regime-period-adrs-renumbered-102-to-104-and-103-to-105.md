# ADR-106: The regime-period ADRs are renumbered (102 to 107, 103 to 108) by one text-only task, `RP-7`

- Status: proposed (2026-12-23); amended the same day (section 6): the target numbers were 104 and 105 and are
  now **107 and 108**; the dispatch guard on `RP-7` is removed. Amended again the same day (section 7):
  `.agents/wip/RP-1.md` is out of `RP-7`.
- Deciders: Eugene (goal of 2026-12-23: the numbers, one task, its owner, its file list; standing rule of
  2026-12-23, "choose the recommended option", applied to the amendment); architect (the rest)
- Tasks: `RP-7` in `.agents/tasks.json`. `RP-1` to `RP-6`: only the ADR numbers in `spec` and `notes` change.
- Related: the regime-period ADRs themselves (today `ADR-102-greenhouse-regime-periods-empty-and-no-crop.md` and
  `ADR-103-rp-1-scope-widened-…md`); `ADR-102-control-set-…md` and `ADR-103-kb-fix-and-retest-…md`, which keep
  their numbers; section 14 of the KB ADR, the same kind of renumbering one thread earlier.
- Number: 106. 107 and 108 are given to the two renamed files by this plan; ADR-104 is reserved for the clean-up
  thread (PR 384). Glob shows no `ADR-104*`, `ADR-105*`, `ADR-107*` or `ADR-108*` file in this checkout.
- File name: this file is still called `ADR-106-regime-period-adrs-renumbered-102-to-104-and-103-to-105.md`. The
  slug holds the first plan's numbers; the text is what counts. The architect cannot rename a file (no shell), and
  the amendment goal says to change nothing else (section 5 item 2).

## 0. What was read, what was not

Read on 2026-12-23 in the main checkout (branch `claude/project-thread-bzz2i1`, `.git/HEAD`), with Read, Grep and
Glob only: both regime-period ADRs in full; every line that holds `ADR-102`, `ADR-103`, `ADR-104` or `ADR-105`
under `src/`, `web/`, `alembic/`, `.github/`, `tests/api`, `tests/models`, `tests/db`, `tests/integration` and
`.agents/wip/`; the same lines of `.agents/tasks.json`; `.claude/hooks/pre_tool_use.py`;
`scripts/agents/dispatch.sh:85-160`; `.git/logs/HEAD`; `tasks/done/verifier-RP-6.json`.

For the amendment, the same day: every `ADR-104`, `ADR-105`, `ADR-107` and `ADR-108` in the checkout (Grep),
`.git/refs/remotes/origin/main`, `.git/logs/refs/remotes/origin/main`, `.git/FETCH_HEAD` and `.git/logs/HEAD`
(section 6).

The architect has no shell: nothing was run, no fetch was made, no branch other than the checked-out one was read.

## 1. Context

Two threads wrote an ADR-102 on the same day, and two an ADR-103. The control-set ADR and the KB fix and retest ADR
are on `main` and keep 102 and 103. The regime-period thread (`RP-1` to `RP-6`, all passed) is not on `main` yet:
its branch `claude/project-thread-bzz2i1` holds `agent/RP-6` and a merge of `origin/main` (`.git/logs/HEAD:15-16`),
so this checkout has two files `ADR-102-*` and two files `ADR-103-*`.

What cites the regime-period ADRs by the old numbers (Grep, 2026-12-23): 36 files outside `docs/architecture/`
(14 under `src/`, 12 test files and 1 test helper, 7 under `web/` of which 2 are generated, 1 migration,
`.agents/wip/RP-1.md`), the two ADR files themselves, and `spec` and `notes` of `RP-1` to `RP-6`. (Of the 36,
`.agents/wip/RP-1.md` is an untracked, gitignored note and is not renumbered: section 7.) In those 36 files
every `ADR-102` and every `ADR-103` means a regime-period ADR; each hit was read. All but one are comments or
docstrings; the one exception is a string value in a test,
`RECORDED_OUTSIDE_GATES = {"activity_in_empty_house": "ADR-102 D8"}` (`tests/models/test_site_detection_switch.py:28`),
of which the test uses only the keys (`:75`).

## 2. Decisions

### D1. Numbers: 102 becomes 107, 103 becomes 108 (Eugene's goal, as amended)

Both files keep their slugs. `ADR-102 D7` becomes `ADR-107 D7`, `ADR-103 D1` becomes `ADR-108 D1`, and so on.

Why not 104 and 105, the first plan's numbers: ADR-104 already names something else, and neither place was
written by the regime-period thread.

- `.github/workflows/backend-tests.yml:102`: "PR 384 (ADR-104) deliberately deleted 126 tests of unused modules".
- The KB ADR, `:29` and `:566`: "ADR-104 is reserved for another thread" (quoted there as Eugene's goal of
  2026-12-23).

The first plan left this open and put a dispatch guard on `RP-7`. The answer (orchestrator's goal of 2026-12-23):
ADR-104 is reserved for the clean-up thread, the one of PR 384. So the regime-period ADRs move past it.

| Option | For | Against |
|---|---|---|
| **A. 107 and 108 (chosen)** | Named free on `main` by the goal; no file and no text in the checkout uses them (section 6); the workflow comment and the KB ADR keep their meaning | Two unused numbers (104 until the clean-up thread writes its ADR, and 105) stay below them |
| B. 104 and 105 (first plan) | Next after 103 | ADR-104 would name two documents, the problem this task removes; the workflow comment would point at the wrong ADR |
| C. 105 and 106, this ADR moved | No gap but 104 | This ADR would be renumbered too, for no gain; the goal keeps it at 106 |

There is no guard on `RP-7` any more.

### D2. One task, one worker (backend-engineer), across five ownership rows (Eugene's goal)

The files belong to ml-engineer (`src/models/`, `src/config.py`), backend-engineer (`src/api/`, `src/db/`,
`alembic/`), qa-engineer (`tests/`), frontend-engineer (`web/`) and the architect (`docs/architecture/`). (The
first plan also listed the orchestrator's `.agents/wip/`; section 7 removes it.) The architect's rule is one owner per task; the goal sets one task for all of them.
This is an exception made by the goal, recorded here, and not a precedent.

| Option | For | Against |
|---|---|---|
| **A. One task for backend-engineer (chosen by the goal)** | One commit, so no state in which the code cites two numbers for one ADR; one verifier run; the change is the same substitution in every file | One agent writes in four other owners' rows |
| B. One task per owner (as `KBR-1r` / `KBR-2r`) | Follows the ownership table | Five branches and five verifier runs for one substitution; the generated web files depend on the backend docstrings, so two of the tasks would be ordered; the architect cannot rename files (no shell), so the ADR rename needs a worker anyway |

Why A is safe enough: the edit carries no judgment of another owner's domain, and the acceptance proves that for
every hand-edited file by comparing it with `sed` applied to the base version. The PreToolUse hook checks
`files_scope`, not the role (`.claude/hooks/pre_tool_use.py:116-121`), so the scope below is enforced as written.

### D3. Base of the task: `claude/project-thread-bzz2i1`, not `agent/RP-6` and not `origin/main`

The two ADR files were committed on the thread branch only (`.git/logs/HEAD:5-6`; the first plan said the same
of `.agents/wip/RP-1.md`, which was wrong: section 7; the
`RP-6` worktree holds `ADR-100` as its highest ADR file). `agent/RP-6` is merged into the thread branch
(`.git/logs/HEAD:15`), which is what `dispatch.sh:143` asks of a dependency. The orchestrator commits this plan on
the thread branch before dispatch and does not merge `agent/RP-7` into it before the verifier PASS (`lessons.md`).

### D4. What is edited, by whom

| Where | Change | Who |
|---|---|---|
| The 33 hand-written files of `RP-7`'s `files_scope` (34 before section 7) | every `ADR-102` to `ADR-107`, every `ADR-103` to `ADR-108`; nothing else | `RP-7` |
| `web/openapi.json`, `web/lib/api-types.gen.ts` | regenerated after the route docstrings change, never hand-edited (the three descriptions of the POST, PUT and DELETE regime-period operations cite D9) | `RP-7` |
| The two ADR files | `git mv` to `ADR-107-…` and `ADR-108-…` (same slugs); the same substitution inside; the title; the "Number" bullet replaced by the text of D5 | `RP-7` |
| `.agents/tasks.json`, `RP-1` to `RP-6` | the ADR numbers and the two file paths in `spec` and `notes`; the `goal` text names the regime-period plan under its new numbers. Status, passes, attempts, acceptance and scope unchanged | architect (first plan: 104 and 105; amendment: 107 and 108) |

Not edited, by anyone: `ADR-102-control-set-*`, `ADR-103-kb-*`, `tests/research/`, `src/db/kb_search.py`,
`tests/api/kb/`, `tests/db/test_kb_search.py`, `tests/integration/test_pgvector_kb_search.py`, `docs/agronomy/`
(their numbers name the control-set and KB ADRs) and `.github/` (its ADR-104 names the clean-up thread's ADR).
Branches `agent/RP-1` to `agent/RP-6` and their worktrees keep the old numbers; they are history.

### D5. The "Number" bullets of the two renamed ADRs

A plain substitution would leave "so this is 102" beside the new number. The worker replaces each bullet with this
text, which states the history without the old identifiers, so a search for them in these two files finds nothing:

- In `ADR-107-greenhouse-regime-periods-empty-and-no-crop.md` (today `:10-11`):
  `- Number: 107. Written on 2026-12-23 under the number 102 and renumbered the same day, because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7). 101 is the taxonomy thread (a proposed document outside this checkout).`
- In `ADR-108-rp-1-scope-widened-…md` (today `:9-10`):
  `- Number: 108. Written on 2026-12-23 under the number 103 and renumbered the same day together with ADR-107 (written under the number 102), because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7).`

No decision text of either ADR changes.

## 3. Consequences

- After the merge, `ADR-102` and `ADR-103` each name one file and one plan, and ADR-104 stays free for the
  clean-up thread.
- This ADR keeps the old numbers in its text on purpose; it is the record of the change and is not in `RP-7`'s scope.
- A reader of the `agent/RP-*` branches or of commit messages before `RP-7` finds the old numbers; this ADR is the
  key. The plan commit of the first version of this ADR (`.git/logs/HEAD:17`) says 104 and 105 in `RP-1` to `RP-7`;
  no worker built on it (the `RP-7` worker was stopped before it produced anything, per the goal).

## 4. Not verified (no shell)

A fresh fetch of `origin/main` (section 6 reads the last fetched state); that no open branch holds an `ADR-107*`
or `ADR-108*` file; that the thread branch still holds what was read here when the worker starts; every command
in the acceptance list of `RP-7`. No test count and no metric is briefed.

## 5. Open points for Eugene

1. Closed by the amendment: "Is 104 free?" No; see D1 and section 6. `RP-7` carries no guard.
2. This file's name still says "102-to-104-and-103-to-105". Recommended: leave it; a rename by whoever has a shell
   (`git mv` to `…-102-to-107-and-103-to-108.md`) is harmless, but then the path in `RP-7`'s `spec` must change in
   the same commit, by the architect.
3. The comment in `backend-tests.yml:102` stays as it is; it is correct once the clean-up thread's ADR-104 exists.

## 6. Amendment of 2026-12-23: 107 and 108 instead of 104 and 105; the guard is removed

Goal (orchestrator, 2026-12-23): ADR-104 is reserved for the clean-up thread (the PR 384 text on `main`), so the
regime-periods ADR becomes 107 and the scope-widening ADR becomes 108; this ADR stays 106; `RP-7` is not built yet
(its worker was stopped); the dispatch guard goes (Eugene's standing rule: choose the recommended option; 107 and
108 are free on `main`).

What changed:

- This ADR: title, header, D1 (with the options table), D4, D5, sections 0, 3, 4 and 5. D2 and D3 are unchanged.
- `RP-7`: title, `spec` (the substitution, the two `git mv` targets, the two "Number" texts, STEP 0 (b) now looks
  for `ADR-10[78]-`), `acceptance` (the two renamed paths, the `sed` expression, the two patterns that were
  `ADR-10[2-5]` are now `ADR-10[2378]`), `files_scope` (the two new paths) and `notes` (guard removed). Owner,
  base, dependency, the 34-file list and every other check are unchanged.
- `RP-1` to `RP-6` and the `goal` text of `.agents/tasks.json`: the numbers the first plan had written as 104 and
  105 are now 107 and 108, in `spec` and `notes` only. Without this the passed tasks would cite the clean-up
  thread's number for the regime-period ADR.

The re-check that 107 and 108 are free, and what it rests on:

- Glob over the whole checkout: no file named `ADR-107*` or `ADR-108*`. Grep: no text `ADR-107` or `ADR-108`
  outside `.agents/tasks.json` and this ADR.
- The checkout holds `origin/main` as last fetched: `.git/refs/remotes/origin/main` is `90d8dc5`, fetched at
  `.git/logs/refs/remotes/origin/main:6`; `.git/logs/HEAD:16` is "Merge origin/main" eight seconds later; and
  `.git/FETCH_HEAD`, written after the first plan commit (its line 1 is that commit, `51cd96f`), still lists `main`
  at `90d8dc5`.
- Not checked: commits that reached `main` after that fetch, and other branches. STEP 0 (b) of `RP-7` stops the
  worker if a file with either number is in its worktree.

## 7. Amendment 2 of 2026-12-23: `.agents/wip/RP-1.md` is out of `RP-7`

Goal (orchestrator, 2026-12-23): amend `RP-7` only; drop `.agents/wip/RP-1.md` from `files_scope`, from the
34-file list and from acceptance 2 and 3; change nothing else (Eugene's standing rule: choose the recommended
option).

What happened: the first `RP-7` worker stopped at STEP 0 (a) and changed nothing (`tasks/done/worker-RP-7.json`).
The file is not in its worktree and cannot be: `.gitignore:140` ignores `.agents/wip/`, and the worker measured
that no commit on any branch holds the file. The only copy is an untracked note in the main checkout. D3 of the
first plan said the file was committed on the thread branch; that was the architect's error (the file was seen
with Glob in the main checkout, and its tracking state was not checked).

### D6. The WIP note is not renumbered

| Option | For | Against |
|---|---|---|
| **A. Drop it from the task (chosen; the goal)** | The note is per machine and never reaches `main`, so it cannot make a number ambiguous there; STEP 0 and acceptance 2 can pass; no `.gitignore` exception | The untracked copy in the main checkout keeps the old numbers |
| B. Force-add it on the thread branch, then renumber it | Every text of the thread carries the new numbers | Puts a worker's scratch note into `main` against the ignore rule; the orchestrator's row, for a file no reader needs after `RP-1` passed |

The old numbers in that note are history, as on the `agent/RP-*` branches (D4); this ADR is the key.

What changed:

- `RP-7`: `spec` (STEP 0 (a) names the two ADR files only; the list of item (1) holds 33 files), `acceptance` 2
  ("33 files") and 3 (the path is gone from the `git grep`), `files_scope` (the entry is gone) and `notes` (the
  owner list and the base sentence no longer name the file; "36 files" is "35 files"; one paragraph for this
  amendment). Title, owner, model, base, dependency, every other check and `status`, `passes`, `attempts` are
  unchanged.
- This ADR: the header, one sentence each in section 1, D2 and D3, the count in D4, and this section.

The 33 files and the worker's own count agree: the worker's STEP 0 (c) found hits in 35 scoped files, 33
hand-written and 2 generated (`tasks/done/worker-RP-7.json`); its checks (b) and (c) passed.

Not verified (no shell): any command. `RP-7` stands at `status: failed`, `attempts: 0`; the architect did not
change it (the goal says nothing else changes), so the orchestrator decides whether dispatch needs it reset.
