# ADR numbering, 2026-12-11: this branch's ADRs that collide with `origin/main` move to 049..054

- Status: Accepted (Eugene, "yes push", 2026-12-11 13:21, for one docs-only PR from `origin/main`)
- Date: 2026-12-11
- Deciders: Eugene (push the ADRs of this thread to `main`); architect (numbers, what goes into the PR)
- Branch with the ADRs: `claude/project-thread-jzpdws` (the main checkout). Target: a new branch from
  `origin/main` (`b36afe6` in `.git/FETCH_HEAD` at the time of writing) that only **adds** files.
- Tasks: none. All edits are in the architect's own paths (`docs/architecture/`, `.agents/tasks.json`).

## 0. What was read, and what could not be

The architect has no shell. No git command ran; `git ls-tree origin/main` was **not** run.

- What `origin/main` holds under `docs/architecture/` was taken from two sources: the goal brief (`main` has other
  threads' ADR-035..ADR-041; our 042..048 do not collide) and the worktree `.claude/worktrees/CTX-7`, whose base is
  an earlier `origin/main` plus CTX commits that add no ADR. That worktree shows `main`'s ADR-035..ADR-040 by name
  (§1). **`main`'s ADR-041 was not seen in any worktree**: its file name is unknown here.
- `src/` and `tests/` citations (§5) were read in the same CTX-7 worktree. `origin/main` past its base was not read.
- The orchestrator runs the checks of §7.1 before building the PR. If one fails, stop: the numbers below assume
  `main`'s highest ADR number is 041.

## 1. Collisions

| Number | This branch (`claude/project-thread-jzpdws`) | `origin/main` |
|---|---|---|
| 035 | `ADR-035-pr1-rescope-after-adr-034-and-base-ref-in-acceptance.md` | `ADR-035-explain-enqueue-summary-log.md` |
| 036 | `ADR-036-relation-spike-v2-test-time.md` | `ADR-036-requeue-failed-and-unknown-explanations-on-upload.md` |
| 037 | `ADR-037-pr8-merge-with-release-after-pr7.md` | `ADR-037-requeue-only-unknown-rows-with-changed-evidence.md` |
| 038 | `ADR-038-a8-golden-float-tolerance.md` | `ADR-038-light-is-a-measured-weather-channel-and-annotation-fields-leave-the-f1-pack.md` |
| 039 | `ADR-039-main-into-release-merge-and-migration-renumber.md` | `ADR-039-f1-minimum-baseline-and-tiny-humidity-deficit-episodes.md` |
| 040 | none | `ADR-040-review-queue-from-anomaly-episodes.md` |
| 041 | `ADR-041-rel-m2-solar-alias-test-follows-main-light-pin.md` | an ADR-041 (per the goal brief; name not read) |
| 048 | **two files**: `ADR-048-site-detectors-use-the-operational-config.md` (in force, tasks `CTX-*`) and `ADR-048-site-detectors-use-the-greenhouse-operational-config.md` (draft, tasks `SC-1..SC-5`, which are in no task list) | none |

042 to 047 exist only on this branch. The second 048 collides with this branch's own 048, not with `main`.

## 2. Decisions

**D1. Our files move; `main`'s keep their numbers.** `main` is the shared record: its numbers are cited by its own
code (`src/vendors/channel_roles.py:8`, `src/api/services/llm/explain_enqueue.py`, the review-queue modules and
more, §5) and by other threads. Renumbering `main`'s files would break those citations and edit files the goal
forbids touching. Cost of the choice: the task texts and ADRs of this thread change, and six comments under
`src/`/`tests/` on `main` keep the old number of our ADRs (§5) until someone fixes them.

**D2. New numbers 049..054, in the order of the old numbers.** The first free number after `main`'s highest (041,
by the brief) *and* after this branch's highest (048) is 049. Keeping the old order keeps "earlier decision =
lower number" true inside this thread. Alternative: fill the gaps nobody uses — there are none between 035 and 048.

**D3. 042..048 keep their numbers.** They do not collide (brief). Renumbering them would only grow the change.

**D4. The draft `ADR-048-site-detectors-use-the-greenhouse-operational-config.md` is left out of the PR, not
renumbered.** The ADR in force, `ADR-048-site-detectors-use-the-operational-config.md`, calls it "a draft of an
earlier run … not in force" twice (§7 and §9.8 item 7); its tasks `SC-1..SC-5` are in no `tasks.json`. Pushing it
to `main` under a new number would publish a superseded plan as a decision. Cost: the draft stays only in the
history of `claude/project-thread-jzpdws`. If Eugene wants it on `main`, it becomes ADR-055 with a "superseded by
ADR-048" status line; nothing cites it, so no other file changes.

**D5. Our edits to ADR-030, ADR-031 and ADR-034 are not in this PR** (§6): `main` changed all three since, and
copying this branch's file would delete `main`'s amendments. The goal forbids editing a file that exists on
`main`, so the architect does not merge them here.

**D6. Each renumbered file gets a short "Renumbered" note under its title; the rest of the text is kept.** Old
narrative ("this file takes 041") stays as written, with a dated note where it would now mislead. Cross-references
to a renumbered ADR change to the new number; references to `main`'s ADRs (for example "main's ADR-038 §2", the
`light` pin) keep theirs. Migration numbers (`037`, `038`, `039` in ADR-053 and ADR-045) are alembic revisions, not
ADRs, and are untouched. Alternative rejected: rewriting the history paragraphs — loses why the numbers were chosen.

**D7. `src/` and `tests/` are not edited; their citations are listed (§5)** for the orchestrator. They belong to
backend-engineer and qa-engineer, and the goal says list, not edit.

## 3. Mapping

| Old (this branch) | New | New file |
|---|---|---|
| ADR-035 | **ADR-049** | `ADR-049-pr1-rescope-after-adr-034-and-base-ref-in-acceptance.md` |
| ADR-036 | **ADR-050** | `ADR-050-relation-spike-v2-test-time.md` |
| ADR-037 | **ADR-051** | `ADR-051-pr8-merge-with-release-after-pr7.md` |
| ADR-038 | **ADR-052** | `ADR-052-a8-golden-float-tolerance.md` |
| ADR-039 | **ADR-053** | `ADR-053-main-into-release-merge-and-migration-renumber.md` |
| ADR-041 | **ADR-054** | `ADR-054-rel-m2-solar-alias-test-follows-main-light-pin.md` |
| ADR-048 (draft, "greenhouse") | not moved, not in the PR (D4) | — |
| ADR-042 .. ADR-048 (operational config) | unchanged | unchanged |

From now on, in this thread, a bare "ADR-035 .. ADR-041" means `main`'s document.

## 4. References updated on this branch

| File | What changed |
|---|---|
| `ADR-049` .. `ADR-054` (new files) | Title number, the "Renumbered" note; inside ADR-051: ADR-035→049; ADR-053: ADR-037→051, our ADR-038→052, ADR-041→054; ADR-054: ADR-035→049, ADR-039→053, our ADR-038 in §6.1 kept as history with a dated note |
| `ADR-042-gate-read-of-pr16-pr21-on-the-release-base-ref.md` | ADR-035 → ADR-049 (six places) |
| `ADR-043-pr16t-tests-follow-the-pr-g3-alerting-switch.md` | ADR-041 → ADR-054 (four places); a dated note on the "Number" paragraph |
| `ADR-044-pr16r-review-notes-of-pr16-applied-in-the-same-pr.md` | ADR-041 → ADR-054 (one place) |
| `ADR-045-release-detection-v2-to-production.md` | ADR-039 → ADR-053 (all places), "ADR-037, ADR-039, ADR-041" → "ADR-051, ADR-053, ADR-054"; a dated note on the "Number" paragraph. "`main` holds its own ADR-038 to ADR-040" kept |
| `ADR-048-site-detectors-use-the-operational-config.md` | A dated note on the §0 collision bullet. Its "ADR-038 … on `origin/main`" means `main`'s and is kept |
| `.agents/tasks.json` | `spec` / `notes` / `acceptance` text of `RR-9` (ADR-036→050), `PR-1` and `PR-23` (ADR-035→049), `PR-8M` (ADR-037→051), `QA-A8` (ADR-038→052), `REL-M1`, `RD-5` (ADR-039→053), `REL-M1`, `REL-M2`, `PR-16T`, `PR-16R`, `RD-5`, `CTX-3T` (ADR-041→054, incl. the file path). Where a task told a worker to write the old number into code (`PR-1`, `QA-A8`), the text says the delivered code carries the old number. `main`'s "ADR-038 section 2" in `REL-M2` and `REL-M1` kept. No `status`, `passes`, `attempts`, `files_scope` or `depends_on` changed; no task added or removed |

The old files `ADR-035-pr1-…`, `ADR-036-relation-…`, `ADR-037-pr8-…`, `ADR-038-a8-…`, `ADR-039-main-into-…` and
`ADR-041-rel-m2-…` are **still in this checkout, unchanged**: the architect cannot delete files. The orchestrator
removes them on `claude/project-thread-jzpdws` with `git rm` in the same commit as the new files (§7.3). Until then
each old number names two documents in this checkout.

## 5. `src/` and `tests/` comments that cite a renumbered number (listed, not edited)

Read in `.claude/worktrees/CTX-7` (closest available tree to `origin/main`). Only citations that mean **this
branch's** ADR are listed; `main`'s ADR-035..040 are cited correctly in many more places and need nothing.

| Path:line (CTX-7 tree) | Cites | Means | Should read | Owner |
|---|---|---|---|---|
| `src/vendors/channel_roles.py:1` | "ADR-034, ADR-035" | PR-1 alias rows | ADR-049 | backend-engineer |
| `src/vendors/channel_roles.py:11` | "`INTERIM_ALIAS_ROLES` (ADR-035 §2)" | same | ADR-049 §2 | backend-engineer |
| `src/vendors/channel_roles.py:112` | "# ADR-035 §2: (alias tuple …" | same | ADR-049 §2 | backend-engineer |
| `src/vendors/channel_roles.py:153` | "Order (ADR-034 §2, ADR-035 §2)" | same | ADR-049 §2 | backend-engineer |
| `tests/vendors/test_channel_roles.py:106` | "# ADR-035 §2: keys equal to an entry of a src.config alias tuple." | same | ADR-049 §2 | qa-engineer |
| `tests/api/test_connext_roles_f1_e2e.py:65` | "the alias rows of ADR-035 §2 (outdoor_temp)" | same | ADR-049 §2 | qa-engineer |
| `tests/research/relation/test_run_spike_v2.py:21` | "(ADR-036, RR-9)" | RR-9 test time | ADR-050 | ml-engineer (research path, ownership table) |
| `tests/api/test_a8_fault_type_column.py:8` | "versions (ADR-038)" | a8 float tolerance | ADR-052 | qa-engineer |
| `tests/api/test_a8_fault_type_column.py:51` | "ADR-038 §2: one line per mismatch" | same | ADR-052 §2 | qa-engineer |
| `tests/api/test_a8_fault_type_column.py:169` | "# ADR-038: the comparison helper by itself" | same | ADR-052 | qa-engineer |

Not listed because they are right: `tests/vendors/test_channel_roles.py:34` and `:169`, and every other "ADR-038"
about `light` (`main`'s); every ADR-035/036/037 in `explain_enqueue.py`, `llm_explain_consumer.py` and their tests
(`main`'s summary log and re-queue ADRs); every ADR-039 about the F1 baseline (`main`'s). No `src/` or `tests/`
line in that tree cites this branch's ADR-037, ADR-039 or ADR-041. No file under `docs/` outside
`docs/architecture/`, nor `.agents/progress.md`, `.agents/lessons.md` or `docs/agents/`, cites any of the six
old numbers in this checkout (grep).

Inside `docs/architecture/` on `main`, our old numbers are cited only by our own edits to ADR-030 (§6).

## 6. ADR-030, ADR-031, ADR-034: `main` changed them since

Compared by reading this checkout's copies with the CTX-7 copies (an earlier `origin/main`):

| File | Changed on `main` since? | This branch's own edits found |
|---|---|---|
| `ADR-030-detection-product-plan.md` | **Yes.** `main` has the box "Amended by ADR-039 §10.3 (2026-12-10)" (`:191-192`), the "PR-G3 evidence (2026-12-10)" block (`:402-405`) and other additions: the same sentence is at `:562` on `main` and `:511` here | Two, both citing our old ADR-035: the "*Overtaken, 2026-12-10:*" paragraph (`:175-177` here, "ADR-035 §2", "ADR-035 §4") and "**Closed 2026-12-10 by ADR-035 §3**" (`:563` here). Neither is on `main` |
| `ADR-031-f1-review-fixes.md` | **Yes.** `main` has "Amended by ADR-039 §2.3, §10.1" (`:16-17`) and an amendment box in §5 (`:180-186`) | None found by reading the header and every ADR reference. A line-by-line diff was not possible |
| `ADR-034-interim-connext-role-map-and-f1-outcome-log.md` | **Yes.** `main` has "Amended by ADR-036" and "Amended by ADR-038" (`:10-13`) | None found by the same reading |

Consequence: this branch's copies of the three files must **not** go into the PR; they would delete `main`'s
amendments. If the two ADR-030 edits should reach `main`, that is a separate change applied onto `main`'s file,
with "ADR-035" written as **ADR-049**; Eugene decides. The orchestrator can see this branch's own hunks with
`git diff $(git merge-base origin/main claude/project-thread-jzpdws) claude/project-thread-jzpdws -- docs/architecture/ADR-030-detection-product-plan.md docs/architecture/ADR-031-f1-review-fixes.md docs/architecture/ADR-034-interim-connext-role-map-and-f1-outcome-log.md`.

## 7. The PR

### 7.1 Checks before building the branch (orchestrator)

1. `git fetch origin && git ls-tree -r --name-only origin/main docs/architecture | grep -E '/ADR-0(4[2-9]|5[0-5])-|/ADR-NUMBERING-'`
   prints nothing. If it prints a path, a number is taken: stop and send it back to the architect.
2. `git ls-tree -r --name-only origin/main docs/architecture | grep -E '/ADR-0(3[5-9]|4[01])-'` prints seven paths,
   the six of §1 plus `main`'s ADR-041. Any other count: stop and report.

### 7.2 Exact file list — add from `claude/project-thread-jzpdws`, all under `docs/architecture/`

New on `main` (14 files):

```
docs/architecture/ADR-042-gate-read-of-pr16-pr21-on-the-release-base-ref.md
docs/architecture/ADR-043-pr16t-tests-follow-the-pr-g3-alerting-switch.md
docs/architecture/ADR-044-pr16r-review-notes-of-pr16-applied-in-the-same-pr.md
docs/architecture/ADR-045-release-detection-v2-to-production.md
docs/architecture/ADR-046-site-detector-episodes-in-the-anomaly-list.md
docs/architecture/ADR-047-detection-v2-check-on-the-real-tenant-file.md
docs/architecture/ADR-048-site-detectors-use-the-operational-config.md
docs/architecture/ADR-049-pr1-rescope-after-adr-034-and-base-ref-in-acceptance.md
docs/architecture/ADR-050-relation-spike-v2-test-time.md
docs/architecture/ADR-051-pr8-merge-with-release-after-pr7.md
docs/architecture/ADR-052-a8-golden-float-tolerance.md
docs/architecture/ADR-053-main-into-release-merge-and-migration-renumber.md
docs/architecture/ADR-054-rel-m2-solar-alias-test-follows-main-light-pin.md
docs/architecture/ADR-NUMBERING-2026-12-11.md
```

**Changed on `main`: none. Deleted on `main`: none.** Left out on
purpose: our `ADR-035`..`ADR-039`, `ADR-041` (replaced by 049..054), the draft
`ADR-048-site-detectors-use-the-greenhouse-operational-config.md` (D4), and our copies of ADR-030, ADR-031,
ADR-034 (D5, §6).

### 7.3 Order (orchestrator)

1. On `claude/project-thread-jzpdws`: `git rm` the six old files of §4, commit them with the new files and
   `.agents/tasks.json` (trailer `agent-role: architect`, because `tasks.json` text changed).
2. `git switch -c <docs branch> origin/main`, then `git checkout claude/project-thread-jzpdws -- <the 14 paths>`.
3. Check that the PR adds exactly those 14 paths: `git diff --name-status origin/main...HEAD` shows 14 lines, all
   `A`, all under `docs/architecture/`.

The PR changes no code, so it does not change what CI tests; the merge still needs Eugene.

## 8. Open points

1. `main`'s ADR-041 was not read (§0). If §7.1 check 1 or 2 fails, the numbers here are wrong.
2. Ten comments under `src/` and `tests/` on `main` cite our old numbers (§5). Fixing them is a small
   backend-engineer task plus a qa-engineer task (two owners, so two tasks), or one note each in their next task.
   Not planned here: the goal asks for a list.
3. The two ADR-030 edits of this branch (§6) are not on `main` after this PR.
4. The draft ADR-048 (D4): keep it out, or add it as ADR-055 marked superseded. Eugene decides.
