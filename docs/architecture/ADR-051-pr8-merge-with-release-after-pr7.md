# ADR-051: Bringing PR-8 onto `release/detection-v2` after PR-7 (task `PR-8M`)

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-037**
> (`ADR-037-pr8-merge-with-release-after-pr7.md`, branch `claude/project-thread-jzpdws`). `origin/main` has its own
> ADR-037 ("Re-queue only `unknown` rows whose evidence changed"); that one keeps the number. Mapping and reasons:
> `ADR-NUMBERING-2026-12-11.md`. The text below is unchanged apart from this note, the title number and the
> renumbered cross-reference (ADR-035 → ADR-049).

- Status: Proposed (2026-12-10) — two fields differ from the goal brief, see §3; Eugene or the orchestrator confirms
- Date: 2026-12-10
- Deciders: architect (for Eugene)
- Related: ADR-030 §6, §7, §9.1; ADR-049 §3; `.agents/lessons.md` (empty-diff lessons, T1 and T3)
- Tasks: `PR-8M` (new). `PR-7`, `PR-8`, `PR-9` unchanged.

**What was read, what was not run.** The architect has no shell. Read on 2026-12-10:
`.claude/worktrees/PR-8/src/config.py:2985-3037` (PR-8 side), `.claude/worktrees/PR-7/src/config.py:2995-3017`
(taken as the release side, because the brief says PR-7 is merged; the worktree was not compared with
`origin/release/detection-v2`), `scripts/agents/dispatch.sh`, `.claude/hooks/pre_tool_use.py`,
`.claude/agents/verifier.md`, the two brief templates. No git command and no `tasktool.py check` was run;
`dispatch.sh` runs the check after this session.

## 1. Situation

`agent/PR-8` (one commit, `9c2558d`, verifier PASS) and `origin/release/detection-v2` both add lines right after
`SITE_DETECTOR_ALERTING_ENABLED` in `src/config.py`:

| Side | The dict | Lines added after it |
|---|---|---|
| PR-8 (`9c2558d`) | `= {}` (unchanged) | banner comment, `RESIDUAL_RULE_WINDOW_MINUTES`, `RESIDUAL_RULE_SHARE`, `RESIDUAL_RULE_K_GRID`, `RESIDUAL_RULE_MAD_TO_SIGMA`, `RESIDUAL_RULE_SCALE_FLOOR_FRACTION`, `RESIDUAL_RULE_MIN_WINDOW_FILL`, `RESPONSE_MIN_SAMPLES`, `RESPONSE_SPREAD_RATIO_MAX` |
| release (PR-7) | `= {"stuck_tolerant": False}` | comment, `STUCK_TOLERANT_MIN_HOURS_GRID`, `STUCK_TOLERANT_TOLERANCE_FACTORS` |

The conflict is textual only: no name is defined on both sides and no value is disputed.

## 2. Decision: the resolution is the pure union, done as one small task

`src/config.py` after the merge: the dict with `"stuck_tolerant": False` (release), then the PR-8 block, then the
`STUCK_TOLERANT_*` block. No value, comment or name of either side changes. The other three files of PR-8 stay
byte-identical to `9c2558d`.

Order (PR-8 block before the `STUCK_TOLERANT_*` block) is the goal brief's. It has no effect on behaviour; the
acceptance checks pin it only so two workers do not produce two layouts.

The work is a task with a verifier, not an orchestrator edit: CLAUDE.md rule 1 forbids the orchestrator to edit
`src/config.py`, and a merge resolution is an edit of an ml-engineer file.

## 3. Decision: how the task fits `dispatch.sh` — two differences from the goal brief

The brief asks for: base ref `origin/release/detection-v2`, `depends_on: [PR-8]`, the merge run in the PR-8
worktree and committed on `agent/PR-8`, `files_scope` of two files. As written this cannot be dispatched or
verified:

1. **`depends_on: [PR-8]` with that base ref is refused.** `dispatch.sh:130-147` requires every dependency to be an
   ancestor of the base ref (`git merge-base --is-ancestor agent/PR-8 origin/release/detection-v2`). `agent/PR-8`
   is not merged — that is the reason for the task — so the worker would never start.
2. **A worker always runs in `.claude/worktrees/<id>` on `agent/<id>`** (`dispatch.sh:113-114`, `:232-243`), here
   `.claude/worktrees/PR-8M` on `agent/PR-8M`. The scope guard resolves `files_scope` against that worktree
   (`pre_tool_use.py:98-121`), so an Edit of `.claude/worktrees/PR-8/src/config.py` is blocked; and the verifier
   reads `git diff <base>...HEAD` in the PR-8M worktree (`verifier-brief.md:17`), so a commit made only on
   `agent/PR-8` is an empty diff and a FAIL (lessons, T1 and T3).
3. **The verifier fails any changed path outside `files_scope`** (`verifier.md:19`). The diff against the release
   branch lists the four files of PR-8, so all four must be in scope.

Chosen:

| Field | Brief | Chosen | Why |
|---|---|---|---|
| `base_ref` | `origin/release/detection-v2` | the same | The verifier's diff is then exactly PR-8's four files |
| `depends_on` | `[PR-8]` | `[]` | Point 1. PR-8's PASS is stated in the spec; the worker stops if `agent/PR-8` is not at `9c2558d` |
| Where the merge is made | PR-8 worktree, on `agent/PR-8` (release merged into PR-8) | PR-8M worktree, on `agent/PR-8M`: `git merge --no-ff agent/PR-8` (PR-8 merged into the release tip) | Point 2. Same conflict, same resolved tree; only the parent order of the merge commit differs |
| `files_scope` | `src/config.py`, the residual-rule test | those two plus `residual_rule.py` and `response.py` | Point 3. The worker edits only `src/config.py`; an acceptance check requires the other three to equal `9c2558d` |

Alternatives rejected:

| Alternative | Cost |
|---|---|
| `base_ref: agent/PR-8`, `depends_on: [PR-8]`, merge the release branch in (keeps the brief's dependency and merge direction) | The dependency check passes, but the verifier's diff `agent/PR-8...HEAD` is everything the release branch gained since PR-8 forked, and its scope check would fail on those paths |
| Worker in the PR-8M worktree runs `git -C ../PR-8 merge …`, then fast-forwards `agent/PR-8M` | Honours "commit on `agent/PR-8`", but the resolution edit is outside the scope guard's root and point 1 still blocks dispatch |
| Rebase `9c2558d` onto the release tip | Rewrites a commit that carries a verifier PASS; `agent/PR-8` would no longer contain what was verified |
| Re-run PR-8 from the new base | Repeats verified work to move nine constants |

## 4. Consequences

- **`agent/PR-8` itself does not move.** After a PASS on `PR-8M`, `agent/PR-8M` contains `9c2558d` and the release
  tip. Merging `agent/PR-8M` into `release/detection-v2` makes `agent/PR-8` an ancestor of the release branch, which
  is what `PR-9`'s dependency check needs (`depends_on: [PR-8, PR-7]`); `PR-9` is not edited. If the PR must come
  from `agent/PR-8`, the orchestrator can fast-forward it (`git -C .claude/worktrees/PR-8 merge --ff-only
  agent/PR-8M`) — after the verifier PASS, not before.
- **If the release branch moves again** before `agent/PR-8M` is merged, the acceptance checks still hold as long as
  the new commits do not touch the same lines; otherwise the task is re-dispatched (the worker merges the base ref
  again).
- The acceptance check on constant values names the values read in the two worktrees on 2026-12-10. They are
  configuration constants copied from the code, not measured figures.

## 5. Open points

1. Confirm the two differences of §3 (`depends_on: []`, merge on `agent/PR-8M`). If Eugene wants the brief's fields
   literally, `dispatch.sh`'s dependency check has to change first (devops-lead), which is a larger change than
   this task.
2. `src/config.py` will conflict the same way for `PR-9` (three more ids in the dict and possibly constants at the
   same place). `PR-9` already depends on both `PR-7` and `PR-8`, so it starts after this merge; later tasks that
   add constants there in parallel will meet the same conflict. A convention (each detector's constants in its own
   banner section, the dict edited on one line per id) would make such merges clean; not decided here.
