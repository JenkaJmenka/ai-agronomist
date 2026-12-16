# ADR-083: PR 334 — merging `origin/main` into the episode-views stack is a task (EV-14) on a branch from the PR branch; its scope check compares against the mechanical merge

- Status: Proposed (2026-12-16; architect's plan on the orchestrator's goal brief). §5 point 1 is for the orchestrator before dispatch. **Amended 2026-12-16 by §7** (D4: one line of `main`'s new test is rewritten; EV-14 resumes from its merge commit). §7 overrides D3 points 3 and 5 where they differ
- Date: 2026-12-16
- Deciders: architect (base ref, scope rule, conflict policy); Eugene may overrule D2; Eugene decided D4 (decision card, 2026-12-16)
- Relates to: ADR-077 D3 (EV-4, Unclear and the `verdict` field), ADR-078 (EV-4 e2e line), ADR-081 (EV-12), ADR-051 and ADR-053 (earlier merge tasks), `.agents/lessons.md` (T1, T3)
- Tasks: EV-14 (frontend-engineer) in `.agents/tasks.json`. No other task is edited

## 1. Context

PR 334 (branch `claude/project-thread-gqnydf`, tasks EV-1..EV-13) conflicts with `origin/main` after PRs 328 and 335
landed. By the goal brief, `git merge origin/main` stops on four files:

| File | Kind | This side (read) | `main` side (from the brief, not read) |
|---|---|---|---|
| `web/features/feedback/components/VerdictForm.tsx` | content | EV-4: one `verdict` state (`:36`), radios from `verdictOptions(kind)` (`:21-25`, `:60-73`), `verdict` in the submitted input (`:48`); still has the Operator ID state and input (`:37`, `:44`, `:49`, `:77-86`) | operator id comes from the session |
| `web/features/feedback/components/VerdictForm.test.tsx` | add/add | EV-4: tests `offers Unclear only for episodes` (`:16`) and `submits the chosen verdict` (`:30`) | `main` created its own file of that name |
| `web/test/e2e/feedback.spec.ts` | content | EV-4/ADR-078: `:178-179` assert `verdict: "false_positive"` and no `is_true_anomaly` | operator-id changes |
| `web/test/e2e/anomaly-explanation.spec.ts` | content | EV-12: spans mock in `beforeEach` (`:104-106`), dialog-only animation wait in `openDetail` (`:113-117`), the test `the detail opens while the episode overview is still loading` | side-panel changes |

Both sides also changed `web/openapi.json` and `web/lib/api-types.gen.ts`; they are generated and must be rebuilt after
the merge (`.github/workflows/openapi-drift.yml:74-88`).

**What was read, what was not.** The architect has no shell. Read on 2026-12-16 in the main checkout (on
`claude/project-thread-gqnydf`): the four files above, `web/features/feedback/api/feedback.ts` (grep),
`scripts/agents/dispatch.sh:86-275`, `.claude/hooks/pre_tool_use.py`, `.claude/agents/verifier.md`, both brief
templates, `scripts/dump_openapi.py`, `openapi-drift.yml`, `web/package.json:5-15`, the ref files under `.git/refs/`
and `.git/logs/HEAD`. **Nothing on `origin/main` was read**: no checkout or worktree holds it. `web/lib/operatorId.ts`
and `web/lib/auth/operatorBodyRewrite.ts` do not exist in this checkout. What `main` changed, in which files, and what
its `VerdictForm.test.tsx` asserts are known only from the brief. The task therefore makes the worker read `main`'s
side from git and copy, never retype, its lines. No command was run.

## 2. D1 — `base_ref` is the local branch `claude/project-thread-gqnydf`; `depends_on: [EV-13]`

`dispatch.sh` works with a base ref that is not an `agent/` branch:

- The task's `base_ref` is taken as it is (`dispatch.sh:93-106`) and used in
  `git worktree add -b agent/EV-14 .claude/worktrees/EV-14 <base_ref>` (`:247-251`). Any commit-ish works. A fetch is
  made only when the ref starts with `origin/` (`:244-246`).
- The dependency check is `git merge-base --is-ancestor agent/<dep> <base_ref>` (`:143`). `agent/EV-13` was merged into
  the branch (`.git/logs/HEAD`, last merge entry, tip `9e8a6f3`), so `depends_on: [EV-13]` passes.
- The local branch and `origin/claude/project-thread-gqnydf` both stand at `9e8a6f3` (ref files, 2026-12-16).
- The worker gets its own branch `agent/EV-14` and worktree; the PR branch itself is not touched by the worker.

| Option | For | Against |
|---|---|---|
| **`claude/project-thread-gqnydf`, local (chosen)** | What the brief asks; carries the plan commit (this ADR and EV-14 in `tasks.json`) that the orchestrator makes before dispatch, pushed or not | Exists only on this machine's clone until pushed; the main checkout is on this branch, so the orchestrator must not merge `agent/EV-14` into it before the verifier PASS (lessons, T3) |
| `origin/claude/project-thread-gqnydf` | Fetched by `dispatch.sh`; the same on every machine | Lacks the plan commit until the orchestrator pushes; then the worktree's `tasks.json` has no EV-14 |
| `agent/EV-13` (the stack pattern of EV-2..EV-13) | Same pattern as before | `agent/EV-13` lacks the two earlier `origin/main` merges and the plan commits that only the PR branch holds (`.git/logs/HEAD`); the conflict set could differ from the PR's |

If the local branch is missing where the task is dispatched, `origin/claude/project-thread-gqnydf` is the working
replacement: it needs the plan commit pushed first, and an architect edit of `base_ref`.

## 3. D2 — `files_scope` is the hand-edit scope; the verifier's scope check for this task is against the mechanical merge

`files_scope` is what the brief gives: the four conflicted files, the two generated files, `web/features/feedback/`
and `web/test/e2e/`. All of it is in frontend-engineer's `web/` row. The write guard enforces it for every Edit and
Write (`pre_tool_use.py:116-121`); `git merge` itself writes the files `main` brings, outside the guard.

The problem (ADR-051 §3 point 3, ADR-053 §3.2): the verifier reads `git diff <base>...HEAD` (`verifier-brief.md:17`)
and fails any changed path outside `files_scope` (`verifier.md:19`). For a merge of `main` that diff lists every file
PRs 328 and 335 changed, in any owner's area.

| Option | For | Against |
|---|---|---|
| **Narrow `files_scope` + an acceptance criterion that states the scope rule for this merge (chosen)** | The guard stays real; one owner; the rule is three commands the verifier runs: the merge commit differs from git's own merge result only inside `files_scope` (`git show --remerge-diff`), later commits touch only `files_scope`, and the named `main` files are byte-identical to `origin/main` | `verifier.md:19` is unconditional. A verifier that applies it to the plain diff FAILs with `scope`. That FAIL would come from the plan, not the work (the EV-4 / ADR-078 case); see §5 point 2 |
| Wide `files_scope` listing what the merge carries (ADR-053 §3.2) | No reading of `verifier.md` against the task | The architect cannot list `main`'s paths (no shell); a missed root file is a `scope` FAIL anyway; the guard stops protecting anything; the task spans every owner on paper |
| The orchestrator merges by hand | Fast | `CLAUDE.md` rule 1: a conflict resolution in `web/` is an edit |
| Rebase the stack onto `main` | Linear history | Rewrites thirteen commits that carry verifier PASSes; needs a force push |

**Commands.** The verifier's hook blocks every `git merge…` command, `git merge-base` included
(`pre_tool_use.py:31-34`, `:82`). The brief's check `git merge-base --is-ancestor origin/main HEAD` is therefore written
as `git rev-list --count HEAD..origin/main` printing `0` — the same fact. The worker is not under that rule and runs
both.

## 4. D3 — conflict policy: both sides' intent, `main`'s lines copied, one translation allowed

1. **Product code and specs:** the result holds EV-4's verdict handling (one `verdict` state, Unclear only for
   episodes, `verdict` in the submitted input and in the episode request body) and `main`'s operator-id and side-panel
   changes exactly as `main` wrote them. Where `main` removed something that EV-4 only carried along unchanged (for
   example the Operator ID field), it stays removed.
2. **`VerdictForm.test.tsx` (add/add):** every test of both sides is kept. One translation is allowed and each use is
   reported: where a test of `main` builds or asserts the old boolean (`isTrueAnomaly` / `is_true_anomaly`) for a value
   that EV-4 replaced, it is rewritten to the `verdict` value (`true` → `confirmed_anomaly`, `false` →
   `false_positive`). No assertion is dropped or weakened.
3. **`anomaly-explanation.spec.ts`:** EV-12's three parts survive (ADR-081 D1-D3). If `main` changed `openDetail`, the
   wait stays on the dialog element only.
4. **Generated files are never resolved by hand.** After the merge commit they are rebuilt:
   `scripts/agents/venv-python.sh scripts/dump_openapi.py`, then `corepack pnpm --dir web gen:api`
   (`web/package.json:13-14`; the EV-3 way).
5. **Three commits at most:** the merge commit (conflict resolutions only), the regeneration, and — only if a check
   needs it — follow-up edits inside `files_scope`. This keeps `git show --remerge-diff` readable as "what a person
   decided".
6. **Stop conditions.** A conflict in a fifth file; a failing check whose fix lies outside `files_scope` (for example
   in `web/lib/` or `src/`); two sides that give different content for the same thing and the brief does not say which
   wins. Then the worker reports `blocked` with the paths and the output, and edits nothing outside the scope.

## 5. Open points

1. **Before dispatch (orchestrator):** `git fetch origin`, then
   `git merge-tree --write-tree --name-only claude/project-thread-gqnydf origin/main` (git 2.38+; no worktree is
   touched). If it lists a conflicted path other than the four, the task comes back to the architect first.
   `origin/main` stood at `6da73e2` in the ref file read on 2026-12-16; the task does not pin it.
2. **If the verifier FAILs with `scope` only for paths that `main` carried** (criterion 2 of EV-14 holds), that is a
   plan fault. The closest fix is an architect edit that adds the output of
   `git diff --name-only claude/project-thread-gqnydf...origin/main` to `files_scope` (the ADR-053 way); it needs that
   list from the orchestrator. The lasting fix — `verifier.md` compares a merge task against the mechanical merge — is
   the orchestrator's and devops-lead's (ADR-053 §3.2 said the same).
3. **ADR numbers.** `main` may hold its own ADR-083 or later from PRs 328 and 335 (not readable here). Two files with
   one number merge without a conflict. The worker reports `ls docs/architecture/ADR-08*`; a renumber is an architect
   task (the ADR-079 pattern), not part of EV-14.
4. **`web/proxy.ts`, `web/lib/operatorId.ts`, `web/lib/auth/operatorBodyRewrite.ts`** are named from the brief. If a
   path is different on `main`, the worker and the verifier report the real one; the byte-identity check then applies
   to it.
5. **The affected-test run** of this task sees every file `main` brought and may be as long as a full suite. It must
   not run beside another full run. The gates remain the CI jobs on PR 334: `web-ci` (whole Playwright suite),
   `openapi-drift`, `pytest (unit + integration)`.

## 6. Consequences

- After the verifier PASS the orchestrator fast-forwards or merges `agent/EV-14` into `claude/project-thread-gqnydf`
  and pushes; not before.
- If `main` moves again before that, the task is re-dispatched or a follow-up merge task is planned; EV-14's checks
  name `origin/main` as the ref stands when they run.
- Single replica: nothing here touches the API's writers or scaling.

## 7. Amendment (2026-12-16) — D4: one line of `main`'s new test moves to the dialog-only wait; EV-14 resumes from its merge commit

### 7.1 What happened

The first EV-14 run merged `origin/main` (`6da73e2`) and committed the merge as `9d7970e` on `agent/EV-14` (worktree
`.claude/worktrees/EV-14`): the four expected conflicts, resolved by D3. It then stopped by D3 point 6 and reported
`blocked` (`tasks/done/worker-EV-14.json`), before the regeneration. No verifier ran; no attempt was spent.

The cause is a plan fault. `main` added a test to `web/test/e2e/anomaly-explanation.spec.ts`,
`opening the panel does not change the page width: the panel overlaps it`. It merged without a conflict and holds the
document-wide wait (read on 2026-12-16 in the worktree at `9d7970e`, `:199-215`, the line at `:209`):

```ts
await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished)));
```

Acceptance criterion 5 ("every line `main` added is present") required that line. Criterion 6
("`grep -c 'document.getAnimations'` prints 0", one `getAnimations` call) forbade it. D3 allowed one translation only
(the verdict value), so the worker could not choose. The original plan could not see this: the architect had not read
`origin/main` (§1).

### 7.2 D4 — the line is rewritten to the dialog-only wait, as its own commit

Eugene allowed it on 2026-12-16 (decision card). The statement at `:209` becomes

```ts
await page.getByRole("dialog").evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
```

the same call as `openDetail` (`:115-117`, ADR-081 D2). Nothing else of `main`'s test changes: not its name, its
steps, or its three assertions.

| Option | For | Against |
|---|---|---|
| **Rewrite the one line (chosen, Eugene)** | One rule for the whole file: no wait reads the document's animations. The test opens the panel on a page whose overview card and tables can show pulsing skeletons, so the document-wide wait has the ADR-081 §2 fault (a skeleton removed during the slide rejects with `AbortError`); it passes today only because every mock answers at once. The test measures the table's width after the slide, and the dialog's own animation is that slide | A line of `main` is changed inside a merge task; it is kept reviewable by being a separate commit with nothing else in it |
| Narrow criterion 6 to `openDetail` | `main`'s test stays byte-identical | Leaves the fault ADR-081 removed in a second place of the same file; the next slow mock brings the CI failure back |
| Make that test call `openDetail` | No second copy of the wait | It cannot: the test measures the table before the click, and `openDetail` does `goto` and click in one step. A bigger change to `main`'s test than one line |

**Format.** With its two-space indent the statement is longer than biome's `lineWidth` of 100 (`web/biome.json:21`),
so biome (the pre-commit hook, or `corepack pnpm --dir web lint:fix`) breaks it into the three lines `openDetail`
already has: `await page` / `.getByRole("dialog")` / `.evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));`.
The committed form is biome's. No check of EV-14 looks for the one-line form.

### 7.3 Changes to D3

- **D3 point 3** now reads: no `document.getAnimations` anywhere in the file; the file holds two `getAnimations`
  calls, both on the dialog locator's element without `subtree`: in `openDetail` and in `main`'s page-width test.
- **D3 point 5** (commits) now reads, in first-parent order on `agent/EV-14`:
  1. `9d7970e` — the merge, conflict resolutions only. It exists. It is not redone, amended or rebased.
  2. The regeneration of `web/openapi.json` and `web/lib/api-types.gen.ts`, if the two commands change either file.
     If they change nothing there is no such commit, and the worker reports that.
  3. The D4 line: one file, one statement, nothing else.
  4. Only if a check then fails and the fix lies inside `files_scope`: one more commit, reported hunk by hunk.
- **D3 point 2** is unchanged. For the record, the first run used the verdict translation once, in
  `web/test/e2e/feedback.spec.ts`: `main`'s `toMatchObject({ episode_id: "ep-7", is_true_anomaly: false, operator_id: OPERATOR_ID })`
  became this side's `toMatchObject({ episode_id: "ep-7", verdict: "false_positive" })` and
  `not.toHaveProperty("is_true_anomaly")`, plus `expect(episodeBody).toMatchObject({ operator_id: OPERATOR_ID })` on
  its own line. `main`'s operator-id assertion is kept; this is inside D3 point 2. The verifier still checks it.

### 7.4 Where the re-dispatched worker resumes

`dispatch.sh` reuses an existing worktree (`scripts/agents/dispatch.sh:241-252`: a worktree is added only when the
directory is missing), so the worker starts in `.claude/worktrees/EV-14` on `agent/EV-14` at `9d7970e`. Its first step
is to confirm that (`git rev-parse HEAD`, an empty `git status --short`), then `git fetch origin main` and
`git rev-list --count HEAD..origin/main`:

- `0` → continue with commit 2, commit 3, then every check.
- not `0` → `main` moved after the merge. The worker stops and reports `blocked`. A second merge commit would break
  the scope rule of D2, which expects exactly one merge after `9e8a6f3`; that case needs a new plan (§6).

The worktree's own copies of this ADR and of `.agents/tasks.json` are from before the amendment (the plan commit is on
`claude/project-thread-gqnydf`, not on `agent/EV-14`). The dispatch brief is rendered from the main checkout and is
the binding text; the task spec repeats everything the worker needs from §7.

### 7.5 Open points

1. **Two files numbered ADR-081** after the merge: this stack's
   `ADR-081-pr-334-e2e-the-explanation-spec-waits-only-for-the-dialogs-own-animation.md` and `main`'s
   `ADR-081-per-detector-alerting-mute.md` (worker's report; seen in the worktree on 2026-12-16). By §5 point 3 a
   renumber is a separate architect task. It is not planned here: the goal of this amendment is EV-14 only. Eugene or
   the orchestrator decides which file keeps the number.
2. **Task status.** EV-14 stands at `status: "failed"`, `attempts: 0` (the run ended without a verdict). The
   architect did not change these three fields; `dispatch.sh` sets `in_progress` at the next worker dispatch
   (`:256`) and does not refuse a `failed` task.
3. **Not run.** The architect has no shell. Read on 2026-12-16: `tasks/done/worker-EV-14.json`, the spec file in the
   worktree (`:100-217`), `web/biome.json:21`, `dispatch.sh:108-157` and `:238-257`. The rewritten test was not run
   by anyone yet; the worker's local e2e result (18 passed) is with the document-wide line.
