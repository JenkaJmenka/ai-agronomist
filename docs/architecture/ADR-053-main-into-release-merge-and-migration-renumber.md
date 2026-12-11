# ADR-053: Merging `main` into `release/detection-v2` and renumbering `site_detectors` to 039 (task `REL-M1`)

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-039**
> (`ADR-039-main-into-release-merge-and-migration-renumber.md`, branch `claude/project-thread-jzpdws`).
> `origin/main` has its own ADR-039 ("F1 minimum baseline and tiny humidity-deficit episodes"); that one keeps the
> number. Mapping and reasons: `ADR-NUMBERING-2026-12-11.md`. The text below is unchanged apart from this note,
> the title number and the renumbered cross-references (ADR-037 → ADR-051, this checkout's ADR-038 → ADR-052,
> ADR-041 → ADR-054). Where the text says "ADR-038" for the `light` pin it means `main`'s ADR-038 and keeps that
> number. The **migration** numbers 037, 038 and 039 in this file are alembic revisions, not ADRs, and are
> unchanged.

- Status: Proposed (2026-12-10) — §5 has three points the orchestrator checks before dispatch
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-030 §5 (the `site_detectors` tables), ADR-051 (the previous merge task, `PR-8M`), ADR-052 §4
  (why `main` has to reach the release branch), `.agents/lessons.md` (scope, empty diff)
- Tasks: `REL-M1` (new). No other task is edited.

**What was read, what was not.** The architect has no shell and no worktree holds `origin/main` (`264305e`).
Read on 2026-12-10, as the release side, `.claude/worktrees/PR-14` (rebased onto release commit `ef7fd7f`; the
release tip is `1ae6123`, one fetch later, and was not read): `alembic/versions/038_site_detectors.py`,
`tests/db/test_site_detectors_migration.py`, `src/db/models.py:1414-1438`,
`src/api/services/site_detector_store.py:1-12`, `tests/api/test_connext_roles_f1_e2e.py:40-99`; a grep for `038`
over `src/`, `tests/`, `docs/`, `alembic/`. Also `scripts/agents/dispatch.sh:85-150`,
`.claude/hooks/pre_tool_use.py`, `.claude/agents/verifier.md`, `scripts/agents/affected-tests.sh`,
`tasks/done/verifier-PR-8M.json`.

**Not read: anything on `origin/main` that this checkout lacks.** `038_episode_verdicts.py`, its revision id, its
tests, the `light` pin of PR 259 and the list of files `main` changed are all taken from the goal brief. The task
therefore makes the worker read each of them from `origin/main` and copy, never type, the values. No git command
and no `tasktool.py check` was run.

## 1. Situation

Both branches added a migration numbered 038 on top of 037:

| Branch | File | `revision` / `down_revision` |
|---|---|---|
| `main` | `alembic/versions/038_episode_verdicts.py` | by the brief `038` / `037` (not read) |
| release | `alembic/versions/038_site_detectors.py` | `"038"` / `"037"` (`:18-19`) |

The two files have different names, so git merges them without a conflict and alembic then has two revisions
with the same id. The number 038 of `site_detectors` is also written in
`src/db/models.py:1416`, `:1434`, `:1486`, `:1538`, `src/api/services/site_detector_store.py:4` and
`tests/db/test_site_detectors_migration.py:1`, `:24`, `:70-74`, `:138-142`. No file under `docs/` on the release
side carries it (grep: no match), so `docs/handoff/` is in scope but probably unchanged.

The known textual conflict is `tests/api/test_connext_roles_f1_e2e.py`. The release side has
`"light": ("unclassified", None, "W/m²", None)` (`:76`) and status `unclassified` (`:88`, `:224`); by the brief
`main` pins `exogenous_weather` / `global_radiation` / unit `None` since PR 259.

## 2. Decision: `main` keeps 038; `site_detectors` becomes 039 on top of it

`alembic/versions/038_site_detectors.py` is renamed (`git mv`) to `039_site_detectors.py` with `revision = "039"`
and `down_revision` = the `revision` value of `main`'s `038_episode_verdicts.py`. Four lines of the file change
(`:3`, `:4`, `:18`, `:19`); the table definitions do not. `main`'s migration is not touched.

| Alternative | Cost |
|---|---|
| Renumber `main`'s migration instead | `main` deploys to Railway; a production database is, or will be, stamped with that id. The id that is deployed must not move |
| Keep both and add an alembic merge revision | Needs two distinct ids first, so a renumber is required anyway; the chain then has a branch for two independent tables, and every test that names a revision has to know which branch it is on |
| Rebase the release branch onto `main` | Rewrites commits that carry verifier PASSes and that every open `agent/PR-*` worktree is built on |

**Consequence for databases.** A database that was upgraded with the release branch's code is stamped `038` and
holds the `site_detectors` tables. After this change `038` means `episode_verdicts`: `alembic upgrade head` there
skips `episode_verdicts` and fails on 039 with "table already exists". Such a database has to be downgraded to
`037` with the old code first, or recreated. Production follows `main` and never ran the release migration, by
the pipeline in `CLAUDE.md`; whether any other persistent database did is not known to the architect (§5.3).

## 3. Decision: scope and checks of a merge task

**3.1 Hand edits have one owner.** Every path the worker edits by hand is backend-engineer's (`alembic/`,
`src/db/`, `src/api/`, `docs/handoff/`) or a test of that change (`tests/`, allowed when listed). No hand edit
point is without an owner.

**3.2 `files_scope` also lists what the merge carries, by prefix.** The verifier fails every path of
`git diff <base>...HEAD` outside `files_scope` (`verifier.md:19`), and for this task that diff is everything
`main` gained since the branches last met. Those files arrive byte-identical from `main`, where their owners
wrote them and CI passed them; the worker does not edit them. The architect cannot list them (no shell), so
`files_scope` holds top-level prefixes and the root files a merge is likely to carry.

This is wider than any earlier task and crosses owners on paper. Two things keep the ownership rule real:

- An acceptance check limits the paths where the result differs from git's own mechanical merge to
  backend-owned prefixes and `tests/`, and the verifier reads those hunks.
- The write guard (`pre_tool_use.py:116-121`) no longer protects much in this task. That is the cost of this
  choice; the check above replaces it after the fact.

| Alternative | Cost |
|---|---|
| Narrow `files_scope` (hand edits only), and tell the verifier in the acceptance text to skip carried paths | `verifier.md:19` is unconditional; a verifier that follows its agent file FAILs with `scope`, and an attempt is spent (ADR-051 §3 point 3 reached the same conclusion) |
| The orchestrator merges by hand | `CLAUDE.md` rule 1; a resolution in `tests/` and `alembic/` is an edit |
| Change `verifier.md` to compare a merge against the mechanical merge | The right long-term fix (devops-lead / orchestrator), larger than this task; see §5.4 |

**3.3 Conflict policy.** The worker may resolve a conflict only in a backend-owned path or under `tests/`, and
only in two ways: the `light` lines of the named test are copied from `main`; any other region is the union of
both sides with every line of `main` kept. A conflict in any other path, or one where the two sides give
different content for the same thing, ends with `git merge --abort` and a `blocked` report listing the paths.
Likely candidates the architect could not check: `web/openapi.json` and `web/lib/api-types.gen.ts`
(frontend-engineer; generated, `PR-11` regenerated them on the release side) and `.agents/tasks.json`.

**3.4 Two commits.** The merge commit holds conflict resolutions only; the renumber is a second, ordinary
commit. The merge commit alone has two alembic heads, but it is never a branch tip, and the renumber stays
readable as one rename.

**3.5 Commands the verifier can run.** The hook blocks `git merge-base` and `git merge-tree` for the verifier
(`pre_tool_use.py:31-34`: the word `merge` matches; seen in `verifier-PR-8M.json`). The acceptance checks
therefore use `git rev-list --count HEAD..origin/main` (0 means `main` is an ancestor, the same fact as the
brief's `git merge-base --is-ancestor origin/main HEAD`) and `git show --remerge-diff` (git 2.36 or newer).

## 4. Consequences

- After the verifier PASS the orchestrator merges `agent/REL-M1` into `release/detection-v2`, not before
  (lessons, T3). Open release worktrees then merge the release branch again.
- Any release task that adds a migration after this uses `down_revision = "039"`. No task in
  `.agents/tasks.json` names a migration number 038 or 039 today (grep).
- The affected-test run of this task covers every file `main` brought and may take as long as a full suite; it
  must not run next to another full run. The CI full suite on the release PR remains the gate.
- `QA-A8`'s fix reaches release tasks with this merge (ADR-052 §4), if it is not there already: the `PR-14`
  worktree already has that test file in its ADR-052 form.

## 5. Open points — the orchestrator checks 1 and 2 before dispatch

1. **Scope against the real file list.** Run
   `git diff --name-only origin/release/detection-v2...origin/main` and compare with `REL-M1`'s `files_scope`.
   Any path outside it, or under a prefix with no row in the ownership table (`src/dashboard/`, root
   `package.json`, `scripts/` outside `scripts/agents/`, `data/`, other root files), comes back to the architect
   or Eugene before the worker starts. Such paths are carried, not edited, but the scope must name them.
2. **Conflicts in advance.** `git merge-tree --write-tree --name-only origin/release/detection-v2 origin/main`
   (git 2.38 or newer; the orchestrator is not under the verifier's hook) prints the conflicted paths without
   touching a worktree. If it lists a path outside §3.3, the task needs an owner decision first.
3. **Databases stamped with the release `038`** (§2): does any persistent database exist that ran the release
   branch's migration? If yes it is fixed by hand before it meets the merged code.
4. **Two references in the brief do not match this checkout.** The brief cites "ADR-038" for the `light` pin;
   ADR-038 here (now ADR-052) is the a8 float tolerance and says nothing about `light`. ADR-030 `:187` gives
   `W/m²` for that row where the brief says unit `None`. The task copies `main`'s lines, so neither affects the
   result; if `main` holds another ADR-038 or an ADR-039, the ADR numbers collide and this file is renumbered
   (done 2026-12-11: this file is ADR-053).
5. **The verifier hook blocks read-only git commands** (`merge-base`, `merge-tree`, and by ADR-051's verdict
   `fetch`). A fix belongs to devops-lead (`.claude/hooks/`); not decided here.

## 6. Addendum (2026-12-10, after the first worker run): the solar-alias test, task `REL-M2`

The `REL-M1` worker committed the merge (`7b40440`) and the renumber (`96d7431`) on `agent/REL-M1` and reported
`blocked`: acceptance item 13 fails on `tests/vendors/test_channel_roles.py::test_solar_aliases_get_no_role`, a
release-side test that contradicts main's `light` pin only on the merged tree (`tasks/done/worker-REL-M1.json`).
Git reported no conflict there, so §3.3 never applied to it.

- **Decision (Eugene, card 2026-12-10 16:21):** the test follows `main`. The fix is **not** folded into `REL-M1`:
  it is the new task `REL-M2` (qa-engineer), built on `agent/REL-M1`. Reasons, order of the steps and the
  alternatives are in `ADR-054-rel-m2-solar-alias-test-follows-main-light-pin.md`.
- **`REL-M1` stays as it is until `REL-M2` has a verifier PASS.** Then the orchestrator fast-forwards
  `agent/REL-M1` to `agent/REL-M2` and dispatches the `REL-M1` verifier. No `depends_on` is set in either
  direction (ADR-054 §3.1: `dispatch.sh` would deadlock on both).
- **Edits to `REL-M1` today:** `notes` (the sequence); one sentence in `spec` and one in acceptance item 7,
  saying that the single commit of `REL-M2` on `tests/vendors/test_channel_roles.py` belongs to the branch and
  was judged by `REL-M2`'s verifier. Nothing else: the thirteen checks and the `files_scope` are unchanged.
- **§5 point 4 is answered.** `main` does hold its own ADR-038 (the `light` pin: unit `None`, location `meteo`),
  ADR-039 and ADR-040. The numbers of this file and of this checkout's ADR-038 collide with them; the renumber
  is open (ADR-054 §6.1). Done 2026-12-11: this file is ADR-053, the a8 ADR is ADR-052
  (`ADR-NUMBERING-2026-12-11.md`).
- **§5 points 1 and 2** were the orchestrator's checks before dispatch; the worker's run found one conflict, in
  the file §3.3 named.
