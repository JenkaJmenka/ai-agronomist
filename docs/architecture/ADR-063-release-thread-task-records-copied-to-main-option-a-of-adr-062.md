# ADR-063: Task records of the release thread copied to `main` (ADR-062 §3, option A) — first pass

- Status: Accepted for the part done here (2026-12-14). §4 lists what this pass did not copy; that part is open.
- Date: 2026-12-14
- Deciders: Eugene (2026-12-14: "Yes, copy records (option A)"); architect (which records differ, what "needed" means)
- Related: ADR-062 §2, §3; ADR-030 §15; ADR-043; ADR-044; ADR-049
- Tasks: text of `PR-1` and `PR-16` replaced by the release thread's text; `PR-16T` and `PR-16R` added; one
  sentence of the notes of `PR-2` … `PR-6` updated. No `status`, `passes` or `attempts` changed: the new records
  are `todo` / `false` / `0`, and the orchestrator sets the real values with `tasktool.py update`.

## 0. What was read, what was not run

The architect has no shell and no diff tool. Records were compared by reading both texts in full.

| File | Read |
|---|---|
| `tasks/logs/old-tasks-jzpdws.json` (release thread) | `RR-9` … `PR-17`, `PR-G1`, `PR-22`, `PR-8M`, `QA-A8`, `REL-M1`, `REL-M2`, `PR-16T`, `PR-16R` in full; of `RD-*`, `UI-DET-1`, `REAL-1`, `CTX-*` only title, `depends_on`, `base_ref`, assignee and the three state fields |
| `tasks/logs/old-tasks-release.json` | ids and state fields only. Every `PR-*` record there is `todo` / `false` / `0` and the file has none of the missing ids, so it adds nothing to the release thread's file |
| `.agents/tasks.json` (working tree) | `PR-G0` … `PR-17`, `PR-G1`, `PR-22` in full |

Not run: `scripts/agents/check-tasks.py`, any JSON parse. The copied text was typed from the read output, not
copied by a tool. §5 gives a check the orchestrator can run.

## 1. Decision: what counts as "already correct on main"

| Option | For | Against |
|---|---|---|
| A. Replace every built `PR-*` record by the release thread's text | Byte-equal to what each verifier judged | Overwrites 14 records whose only difference is one phrase; removes the ADR-062 state notes of `PR-2` … `PR-6` |
| **B. Replace a record only when its task content differs (chosen)** | Follows the brief ("do not overwrite a record that is already correct"); the diff shows the two records that really changed | The diff-base phrase of 14 records on `main` is not the one their verifier used (§2) |

A record is "correct" when title, spec, tests named, `files_scope`, `depends_on` and assignee equal the release
thread's. The phrase that names the diff base in an acceptance line is not task content: these tasks are built
and are not dispatched again, and on `main` neither phrase can be run as written.

## 2. Result per record

| Record | Difference between `main` and the release thread | Action |
|---|---|---|
| `PR-G1` | `main` has the 2026-12-14 note in spec, acceptance 7 and notes (ADR-062 §1) | Kept, as the brief says |
| `PR-1` | Title, spec, acceptance, `files_scope` (one more test file) and notes: `main` held the text of 2026-12-09, the thread held the ADR-049 re-scope | **Copied.** Notes: a state prefix of 2026-12-14, then the thread's notes after the word `COPIED:` |
| `PR-2`, `PR-11`, `PR-G3` | None, except the ADR-062 state prefix in the notes of `PR-2` | Kept |
| `PR-3`, `PR-4`, `PR-5`, `PR-6` | One acceptance line each: `git diff origin/main` on `main`, `git diff the base ref (AGENT_BASE_REF; origin/release/detection-v2 for these tasks)` in the thread; and the ADR-062 state prefix in the notes | Kept (§1) |
| `PR-7`, `PR-8`, `PR-9`, `PR-10`, `PR-12`, `PR-13`, `PR-14`, `PR-15`, `PR-22` | The same phrase in one acceptance line (`PR-15`, `PR-22`: two lines) | Kept (§1) |
| `PR-16` | Spec (base ref of the gate read; the ADR-043 addendum), acceptance 1, 3 and 5, notes (ADR-043, ADR-044 sequence) | **Copied**, with a state sentence of 2026-12-14 at the end of the notes |
| `PR-17` | `main` is newer (cancelled by ADR-056); the thread has it as `todo` | Kept |
| `PR-18` … `PR-21`, `PR-G2`, `PR-G4`, `PR-23` | Not built; `main` is the newer text (`PR-23`: re-scope of ADR-062 §4) | Not compared, kept |
| `PR-16T`, `PR-16R` | Missing on `main` | **Added** after `PR-16`, with a state sentence at the end of the notes |

In the notes of `PR-2` … `PR-6` the sentence "status/passes here were never brought over …; that is open with
Eugene" was replaced: it is answered by Eugene's yes.

One thing a reader of `PR-1` must know, and its notes now say: the copied text says `light` stays unclassified
and names `test_solar_aliases_get_no_role` with that meaning. On `main` `light` has a role (ADR-038) and `REL-M2`
changed that test. The record describes the release branch before that merge.

## 3. Decision: which missing records are "needed"

Needed in this pass = a record on `main` cannot be read or checked without it. `PR-16`'s acceptance 5 runs
`tasktool.py show PR-16T passes`, and its notes rest on `PR-16R`. So these two were added. Nothing on `main`
names any other missing id in `depends_on` (the file passed `check-tasks` before this pass).

## 4. Not copied in this pass

| Records | State in the thread's file | Why not now | Architect's advice |
|---|---|---|---|
| `REAL-1`, `CTX-1`, `CTX-2`, `CTX-3T`, `CTX-3`, `CTX-4T`, `CTX-4`, `CTX-5`, `CTX-6T`, `CTX-6`, `CTX-6R`, `CTX-7` | all `done` | Not read in full: together with the PR records they did not fit one architect pass | **Copy in a second pass.** The `LV-*`, `HR-*` and `SN-*` records on `main` and the top-level `goal` name `CTX-3` … `CTX-7` and `REAL-1` many times. `REAL-1` is not in ADR-062's list but `CTX-1` and `CTX-5` depend on it, so it must come with them |
| `RD-1` … `RD-5` | all `done` | As above | Copy with the second pass if the plan on `main` should account for the kill switch, the CI downgrade check and the two runbooks; no record on `main` names them |
| `PR-8M`, `REL-M1`, `REL-M2` | all `done` | Read in full, not typed: merge mechanics of a branch that is merged; `REL-M1` has a `files_scope` that spans every owner, which was accepted for a merge and should not look dispatchable on `main` | Copy only if Eugene wants the merge history in the plan. `PR-16T`, `PR-16R` and `PR-1`'s notes mention `REL-M2` by ADR number (ADR-054), which is enough to find it |
| `RR-9`, `QA-A8` | both `done` | Read in full, not typed. Both were built on `origin/main`, not on the release branch; nothing on `main` names them | Copy with the second pass |
| `UI-DET-1` | `done` | Not named by ADR-062; nothing depends on it | Eugene's call |

A second pass should be given the old file and this list only, so the room goes to the text.

## 5. Check for the orchestrator

Before the commit (trailer `agent-role: architect`), with a shell:

```bash
AGENT_ROLE=architect python3 scripts/agents/check-tasks.py
python3 - <<'EOF'
import json
old = {t["id"]: t for t in json.load(open("tasks/logs/old-tasks-jzpdws.json"))["tasks"]}
new = {t["id"]: t for t in json.load(open(".agents/tasks.json"))["tasks"]}
skip = {"status", "passes", "attempts"}
for i in ("PR-1", "PR-16", "PR-16T", "PR-16R"):
    for f in sorted((set(old[i]) | set(new[i])) - skip):
        a, b = old[i].get(f), new[i].get(f)
        if f == "notes":
            ok = a in b if i == "PR-1" else b.startswith(a)
        else:
            ok = a == b
        print(i, f, "ok" if ok else "DIFFERS")
EOF
```

Expected: every line `ok`. For `PR-1` the thread's notes are contained in the new notes; for the other three
the new notes start with the thread's notes. A `DIFFERS` line is a typing error of this pass and comes back to
the architect.

## 6. Consequences

- After the orchestrator sets the state fields, `PR-23`'s three dependencies (`PR-G1`, `PR-1`, `PR-6`) have
  `passes: true`. The second check of `dispatch.sh` (local `agent/<dep>` branch is an ancestor of the base) is
  untouched by this ADR (ADR-062 §3).
- `PR-16T` and `PR-16R` carry `base_ref: agent/PR-16`. Until their status is `done` they look dispatchable;
  their notes say "Do not dispatch".
- `passes: true` for these records will rest on verdicts recorded on another branch (ADR-062 §3, accepted by
  Eugene with option A).
