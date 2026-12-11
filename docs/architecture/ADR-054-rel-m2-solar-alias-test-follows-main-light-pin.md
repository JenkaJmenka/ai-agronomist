# ADR-054: The release test for the solar aliases follows main's `light` pin (task `REL-M2`)

> **Renumbered 2026-12-11.** This ADR was written and first cited as **ADR-041**
> (`ADR-041-rel-m2-solar-alias-test-follows-main-light-pin.md`, branch `claude/project-thread-jzpdws`).
> `origin/main` has its own ADR-041; that one keeps the number. Mapping and reasons:
> `ADR-NUMBERING-2026-12-11.md`, which also answers §6.1 below. The text below is unchanged apart from this note,
> the title number and the renumbered cross-references (this checkout's ADR-035 → ADR-049, ADR-038 → ADR-052,
> ADR-039 → ADR-053). Every "main's ADR-038" (the `light` pin) keeps that number. The **Number** paragraph is kept
> as written on 2026-12-10.

- Status: Accepted for the test change (Eugene, card 2026-12-10 16:21); §3 and §4 are the architect's
- Date: 2026-12-10
- Deciders: Eugene (what the test must say); architect (how the task is cut)
- Related: this checkout's `ADR-053-main-into-release-merge-and-migration-renumber.md` (task `REL-M1`, addendum
  added today); main's ADR-038 §2 (`light` is `exogenous_weather` / `global_radiation`, PR 259); ADR-049 §2 (the
  alias tuples); `.agents/lessons.md` (T3: never merge a task branch into its base before the verifier PASS)
- Tasks: `REL-M2` (new). `REL-M1`: `notes`, one sentence of `spec` and one acceptance item extended; its
  `status`, `passes`, `attempts`, `files_scope` and `depends_on` are not changed.

**Number.** The next free number in this checkout is 040, but `main` already holds ADR-038 (light), ADR-039 (F1
minimum baseline) and ADR-040 (review queue): they are in `.claude/worktrees/REL-M1/docs/architecture/`. This
file takes 041 so that it does not collide when the plan branch meets `main`. This checkout's own ADR-038 (a8
float tolerance) and ADR-039 (the merge) do collide with main's; see §6.1. *(2026-12-11: `main` later took 041
too; this file is now ADR-054, the a8 ADR is ADR-052 and the merge ADR is ADR-053.)*

**What was read, what was not run.** The architect has no shell. Read on 2026-12-10 in
`.claude/worktrees/REL-M1` (the merged tree; the worker reports HEAD `96d7431` on top of merge `7b40440`, and the
architect cannot confirm a commit id): `tests/vendors/test_channel_roles.py:1-176`,
`src/vendors/channel_roles.py:1-185`, `src/config.py:1244-1261`, `src/models/cold_run_detector.py:62-70`,
`src/dashboard/components/sensor_columns.py:61-71`, main's ADR-038 (the lines on `light`). Also
`tasks/done/worker-REL-M1.json`, `scripts/agents/dispatch.sh:89-166`, `:232-243`,
`scripts/agents/affected-tests.sh`, `scripts/agents/tasktool.py:35-130`, `.claude/agents/verifier.md`,
`.claude/hooks/pre_tool_use.py`. No test, no git command and no `tasktool.py check` was run.

## 1. Situation

`REL-M1` merged `origin/main` into the release branch and renumbered the migration. Its worker stopped, as its
brief required, on one test that fails only on the merged tree (`worker-REL-M1.json`, `test_crit13_affected_full`):

- The release branch added `test_solar_aliases_get_no_role` (`test_channel_roles.py:166-171`). It asserts that
  every entry of `SOLAR_COLUMN_ALIASES` has the role `unclassified`. The tuple ends with `light`
  (`src/config.py:1254-1261`).
- `main` (ADR-038 §2, PR 259) set `INTERIM_ROLE_MAP["light"]` to
  `("exogenous_weather", "global_radiation", None, "meteo")` (`channel_roles.py:70`). The exact table is read
  first (`channel_roles.py:162-163`).

Git merged both without a conflict. The test passes on each branch alone and fails on the merge with
`assert 'exogenous_weather' == 'unclassified'` for `light`. The same file already carries main's pins of the new
value (`:26`, `:35`), so the file contradicts itself on the merged tree.

## 2. Decision (Eugene): the test changes, the source does not

The test keeps its name and says what main decided:

| Key | Assertion |
|---|---|
| `light` | `(role, quantity, unit, location) == ("exogenous_weather", "global_radiation", None, "meteo")` |
| every other entry of `SOLAR_COLUMN_ALIASES` | role `unclassified`, as today |

- Role, quantity and unit `None` are the card's words. The location `meteo` is the fourth field of the same map
  row (`channel_roles.py:70`) and is already pinned by main's own test (`test_channel_roles.py:26`); pinning
  three of the four fields here would leave the row half described.
- The test must not become vacuous: it asserts that `light` is in the tuple and that at least one other entry
  exists before the loop (lessons: vacuous tests). If someone later removes `light` from the tuple, the test
  fails and the question comes back to a person; it does not pass silently.
- The other entries (`i_solar`, `solar_radiation`, `radiation_wm2`, `solar`, `radiation`) reach the last branch
  of `declare_interim` on the merged tree: they are in no table, no pattern and no alias row, are not gas names,
  and contain none of the weather substrings. This is by reading; the worker measures it.

| Alternative | Cost |
|---|---|
| Remove `light` from `SOLAR_COLUMN_ALIASES` (`src/config.py`, ml-engineer) | The tuple feeds the solar explanation of over-heating (`config.py:1250-1253`); changing it changes detector behaviour to satisfy a test. Rejected by the card |
| Change `INTERIM_ROLE_MAP` back on the release side | Undoes main's ADR-038 §2 |
| Delete the test, or skip `light` in the loop without asserting anything about it | Loses the pin that the other solar names are unclassified, or leaves `light` unpinned in the one test that iterates the tuple |
| Rename the test (for example `test_solar_aliases_only_light_has_a_role`) | More accurate name, but the card, the REL-M1 report and REL-M1's failure evidence all identify the test by its node id. Kept; a comment in the test states the rule |

## 3. Decision: a separate task on a branch that starts at `agent/REL-M1`

`REL-M2` has `base_ref: "agent/REL-M1"`. `dispatch.sh` creates `.claude/worktrees/REL-M2` on a new branch
`agent/REL-M2` from that local branch (`:232-243`; a local base is not fetched). So the work continues on top of
`7b40440` + `96d7431`, and the verifier's diff `agent/REL-M1...HEAD` is one file.

| Alternative | Cost |
|---|---|
| **Own task, base `agent/REL-M1` (chosen)** | One extra branch and one fast-forward by the orchestrator. `files_scope` is one file, so the write guard and the verifier's scope check are exact, and the owner is qa-engineer as the card says |
| Fold the fix into `REL-M1` and re-dispatch its worker | `REL-M1`'s assignee is backend-engineer and its `files_scope` is the whole tree (ADR-053 §3.2); the card names qa-engineer and one test. A FAIL would also be booked on the merge task |
| Let the `REL-M2` worker write in the `REL-M1` worktree | `dispatch.sh` gives one task one worktree and one branch (`:113-114`); not possible without changing it |
| `base_ref: origin/release/detection-v2` for `REL-M2` | The new worktree would not contain the merge; the test passes there unchanged |

### 3.1 Order, and why `depends_on` stays empty on both tasks

The order is: `REL-M2` worker → `REL-M2` verifier PASS → fast-forward `agent/REL-M1` → `REL-M1` verifier.
It is written in the `notes` of both tasks, not in `depends_on`, because `dispatch.sh:130-147` gives that field
a meaning that fits neither direction:

- `REL-M2` depends on `REL-M1`: the dispatch requires `REL-M1` to have `passes: true`. It cannot pass before this
  fix. Deadlock.
- `REL-M1` depends on `REL-M2`: a worker dispatch of `REL-M1` requires `agent/REL-M2` to be an ancestor of
  `REL-M1`'s base, `origin/release/detection-v2`. `REL-M2` reaches the release branch only through `REL-M1`. A
  retry of the `REL-M1` worker would be refused for ever.

What keeps `REL-M1` blocked instead: its own acceptance item 13 (`affected-tests.sh --full` exits 0) stays red on
`agent/REL-M1` until the fast-forward brings the fix.

### 3.2 What the orchestrator does

1. Do not move `agent/REL-M1` (no commit, no merge, no worker re-dispatch of `REL-M1`) between the dispatch of
   the `REL-M2` worker and the `REL-M2` verifier PASS. It is `REL-M2`'s base; if it moves, the verifier's diff
   changes (lessons, T3).
2. After the `REL-M2` verifier PASS: fast-forward only,
   `git -C .claude/worktrees/REL-M1 merge --ff-only agent/REL-M2`. A fast-forward that is refused means
   `agent/REL-M1` moved: stop and report.
3. Dispatch the `REL-M1` verifier. `REL-M1`'s scope already contains `tests/`; its acceptance item 7 lists the
   new commit's path under `tests/`, which that item allows. One sentence was added to item 7 and to the spec so
   that the verifier does not read the `REL-M2` commit as a weakened assertion (ADR-053 addendum).
4. After the `REL-M1` verifier PASS, merge `agent/REL-M1` into `release/detection-v2` as ADR-053 §4 says. That
   merge carries `REL-M2`.

## 4. Decision: which affected-test run counts for `REL-M2`

The card's acceptance is "the full affected-tests exits 0". Inside the `REL-M2` worktree
`affected-tests.sh --full` compares with `AGENT_BASE_REF=agent/REL-M1` and so runs one test file. The run the
card means is the one that failed for `REL-M1`: against the release branch, over everything `main` brought. The
task therefore asks for both; the wide one is called with `AGENT_BASE_REF=origin/release/detection-v2` set on
the command line.

**One exception, written into the acceptance item.** The wide list contains `web/` files that `main` brought.
`affected-tests.sh:110-116` exits 1 when `web/` files changed and no `biome` binary exists in the worktree or the
main checkout, and it reaches that step only when pytest is green. The `REL-M1` worker saw that message in its
Stop hook (`worker-REL-M1.json`, `stop_hook_gate`). Whether the binaries are installed today is not known to the
architect. `REL-M2` changes one Python test, so for `REL-M2` an exit 1 whose only cause is that message is
reported by the verifier and judged on the pytest result line. `REL-M1`'s item 13 is not relaxed: it is the task
that carries the `web/` files. The orchestrator should run `pnpm --dir web install` in the main checkout before
either verifier if `web/node_modules/.bin/biome` is missing (§6.2).

The wide run covers about as many files as the `REL-M1` run did (the worker measured 63 files). It must not run
next to a local full suite.

## 5. Consequences

- No file under `src/` changes. An acceptance check requires an empty diff there.
- `src/vendors/channel_roles.py:15-16` still says `"light" stays unclassified` in the module docstring, eight
  lines below main's sentence that says the opposite (`:8-9`). The file is backend-engineer's and outside this
  task. It is drift in a comment, not in behaviour (§6.3).
- The verifier checks by mutation, in a scratch copy, that the test fails when `light` loses its role and when
  another solar name gains one.
- After the fast-forward `agent/REL-M2` and `agent/REL-M1` point to the same commit. `tasks.json` then shows
  `REL-M2` done before `REL-M1`; that is the intended order.

## 6. Open points

1. **ADR numbers collide with `main`.** This checkout's `ADR-038-a8-golden-float-tolerance.md` and
   `ADR-039-main-into-release-merge-and-migration-renumber.md` have the numbers of two ADRs on `main`. The file
   names differ, so git will not conflict, but "ADR-038" and "ADR-039" then each name two documents, and task
   texts (`QA-A8`, `REL-M1`) cite them by number. The architect has no rename tool. Recommendation: before the
   plan branch reaches `main`, renumber the two files to 042 and 043 with `git mv` and have the architect update
   the references in the same commit. Eugene decides. **Answered 2026-12-11** (Eugene, "yes push"): 042 and 043
   were taken by later ADRs of this branch in the meantime, so the two files became ADR-052 and ADR-053, and this
   file ADR-054; see `ADR-NUMBERING-2026-12-11.md`.
2. **`biome` binaries** in the main checkout (§4): not checked.
3. **Stale docstring** in `src/vendors/channel_roles.py:15-16` (§5): a one-line backend-engineer follow-up; no
   task is created here because the card limits this goal to one task.
