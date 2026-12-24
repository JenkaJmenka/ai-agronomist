# ADR-110: HI-17 review notes N2, N3, N4 and N5.1 applied in the same PR (task HI-18); N1, N2's reading and N6 go to gate HI-G2

- Status: **Accepted, 2026-12-24.** Planned as task `HI-18`; the notes of gate task `HI-G2` are amended by this plan.
- Date: 2026-12-24
- Deciders: Eugene (the goal: which notes go into the same PR, the hard limits, what goes to `HI-G2`); architect
  (everything below)
- Relates to: ADR-090 §9.6.5 (the definition of fix A, **not changed here**), §9.6.6, §9.6.7, §9.6.8 item 4.
- Review: `docs/review/agent-HI-17.md` (PASS WITH NOTES, 2026-12-24).
- Code read for this plan: the worktree `.claude/worktrees/HI-17` (branch `agent/HI-17`, commit `e56890d9` as the
  review names it). The line numbers below are of that worktree. The main checkout does not hold the fix.
- **Number.** 110 is the next free number in this checkout: `docs/architecture/ADR-1*` runs to 109 (Glob,
  2026-12-24). I had no shell to list `origin/main` or other branches. Before committing, the orchestrator runs
  `git ls-tree --name-only origin/main docs/architecture/ | grep ADR-110`. If that prints anything, this file takes
  the next free number, and the three places in `.agents/tasks.json` that say ADR-110 follow.

## 1. Context

The review passed `HI-17` with six notes. None blocks. Eugene wants N2 (as a pinning test), N3, N4 and N5.1 applied
in the same pull request, and N1 and N6 handled at gate `HI-G2`. N5.2 (the runner test does not assert the list) is
in `tests/api/`, outside this goal, and stays a note.

All four applied notes edit the two files `HI-17` edited, both in one owner's row (ml-engineer: `src/models/`, and
the test file by exact path). So the plan is one task, `HI-18`, on base `agent/HI-17`.

## 2. Decisions, note by note

| # | Note | Decision | Trade-off |
|---|---|---|---|
| N3 | `_decisions` hints `caps_by_season` as `Mapping[str, Sequence[Optional[float]]]` (`stuck_tolerant.py:342`) and tests `if cap is not None` (`:353`), but `_season_caps` (`:479-489`) is all-or-nothing: a season has a list of floats or no entry | **Drop the branch and narrow the hint** to `Mapping[str, Sequence[float]]`; the docstring (`:316-317`) says a season without caps has no entry. The goal allowed "drop or document"; I chose drop | A dead branch that is documented stays untested code in the hot path. Without it, a future producer that hands `None` for one level fails loudly (`rested > None` raises) and does not silently clear without a bound. No behaviour changes for any value `_season_dwell` can produce |
| N4 | `_season_caps` rejects bool, non-numbers and NaN only (`:486`). A negative cap means the level never clears | **A negative value makes the whole list malformed: no cap for that season**, the same outcome as a wrong length or a NaN. Infinite values stay accepted | See §3 |
| N5.1 | No test pins that a sample near two levels of its season is cleared when either level allows it (`:351-355`) | **One new test**, on stored params the test writes itself (two levels of one season within `dwell_width` of one held value, different caps, both list orders). It must fail under an AND of the levels and under first-match-only | The params are hand-built, not calibrated. Calibration can produce such a pair (grouping is by distance from a group's first level, `:634-640`), but building one through calibration would make the test depend on the grouping, which is not what it pins. Stored params are the input contract of `detect` |
| N2 | Calibration measures a run across undecided samples (`_runs`, `:365-396`); detection restarts the clock at any position that is not at the level (`:354`, `_rest_start` `:679-686`) | **Pin today's behaviour with one test. No behaviour change.** Whether undecided samples should bridge the stretch is **not decided here**; it stays open for Eugene, and `HI-G2` says so in its reading of `HI-10R2` | See §4 |
| N1 | On a timer run the cap can never be passed when it is longer than the detection frame | **Not in `HI-18`.** `HI-G2` records Eugene's answer to ADR-090 §9.6.8 item 4 | A runner question (backend-engineer), not planned |
| N6 | The sentence in §7.1 of the branch copy of ADR-090 (`:312`) says section 9.6 is not yet in that copy | **Not in `HI-18`.** `HI-G2` corrects it; see §5 for how | |

## 3. N4: why "no cap for the season", and what it costs

- **Why this outcome.** `_season_caps` already answers every malformed list the same way: no cap for the season, so
  the season clears as params stored before fix A do. A negative number is one more malformed list. One rule is
  easier to reason about than two.
- **Cost, stated plainly.** The failure direction flips for this one case. Today a negative cap means the level
  never clears: more flags. After `HI-18` it means the season clears without a bound in time: a freeze at a level of
  that season stays hidden. Only hand-edited params can hold a negative cap: calibration takes the cap as a
  difference of timestamps of a run, and the `HI-17` verifier measured only finite values above 0 on the snapshot.
- **Rejected: drop the cap of that level only.** It would bring back a per-level "no cap" state, which N3 removes.
- **Rejected: reject infinite caps too.** `test_params_without_caps_detect_as_before` uses an infinite cap to stand
  for "before" (test file `:831`), and existing test bodies stay byte for byte. `assert_params_value` already rejects
  `inf` before storage.
- **Zero stays accepted.** The note and the goal name negative values only.
- **The hard limit "no typed number".** The sign check compares with zero. That zero is a validity check, like the
  NaN check beside it. It is not a margin, a factor or a minimum cap, and it is the only numeric literal `HI-18` may
  add under `src/`.
- **The definition of fix A is unchanged** (ADR-090 §9.6.5: "Stored params without the list behave as today"). The
  snapshot of every scenario, rule on and rule off, must be equal before and after `HI-18`.

## 4. N2: what the pinning test fixes in place, and what it does not decide

Read in the code, not run:

- `_finite_series` drops NaN samples, so the last sample before a delivery gap and the first after it are
  neighbouring positions.
- After a gap as long as the longest window of the grid, the first samples have fewer than `min_samples` samples in
  their window. They are flat and near the level but not at-level (`:354`), so the stretch breaks there, and the
  clock restarts at the first sample after the gap.
- In calibration the same samples are undecided, not cleared, so `_runs` joins the two pieces into one run and
  `_week_rests` (`:523-545`) measures it across the gap.

The test pins the detection side: a second piece after the gap, longer than the cap, is flagged only once the time
**since the first sample after the gap** passes the cap. It also pins the calibration side as read above. If the
worker measures something else there, the worker changes no code, leaves that assertion out and reports the
measured value; the architect then reads N2 again.

Trade-off of pinning: the test makes the asymmetry a tested property, so a later decision to bridge undecided
samples must change this test on purpose. That is the intent. The cost named by the review stays: a frozen probe
whose readings arrive with gaps can stay hidden past the cap.

## 5. What gate `HI-G2` does (its `notes` are amended; no other field)

1. **N1.** The decision card carries ADR-090 §9.6.8 item 4. Section 7 records Eugene's answer in his words. With no
   answer to item 4 in the `--decision` of the brief, the gate stops as blocked: the review asks that the merge is
   not made on silence.
2. **N6.** `HI-G2`'s acceptance keeps the block `### 7.1` of `HI-G3` byte for byte, and this goal lets me edit
   `HI-G2`'s notes only. So the correction is **a sentence that `HI-G2` adds in its own text under `## 7. Outcome`**,
   outside the block: it names the stale sentence and says where section 9.6 is in the file at that commit. A gate
   record is corrected by a dated addition, not by rewriting it. If Eugene wants the sentence itself rewritten, the
   acceptance criterion of `HI-G2` must be amended first.
3. **N2.** In its reading of `HI-10R2`, section 7 says that the injected faults have no gaps, so the fault check
   says nothing about a freeze whose readings arrive with gaps; that detection restarts the rest clock at a gap
   while calibration measures across it; that the pinning test of `HI-18` holds this in place; and that the
   question whether to bridge is open.

## 6. Order: `HI-18` must be on `agent/HI-17` before the join and the Mac runs

`CS-11`, `HI-6R2` and `HI-10R2` run on `agent/HI-17` after its join with `origin/main` (ADR-090 §9.6.6 item 4), and
the merged code must be the measured code (§9.5.5). So:

1. `HI-18` passes its verifier on `agent/HI-18`.
2. Only then the orchestrator merges `agent/HI-18` into `agent/HI-17` (never before the PASS: lessons.md, T3).
3. Then the join with `origin/main`, CI, and the Mac runs, as planned.

This goal adds one task and changes no other, so `CS-11` keeps `depends_on: ["HI-17", "CS-10"]` and `dispatch.sh`
does not enforce step 2. **The orchestrator holds this order.** If a Mac run was already made on `agent/HI-17`
without `HI-18`, it measured other code than the merge and is run again.

If the join was already made when `HI-18` is dispatched, line numbers in its spec are off; the worker finds each
place by content.

## 7. Consequences

- `src/` changes in `_decisions` (hint, one branch, docstring) and `_season_caps` (one condition, docstring). No
  constant, no import, no change to calibration, to `_beyond_cap` or to the signature mark: no binding recalibrates
  because of `HI-18`.
- Three tests are appended to `tests/models/test_site_detection_stuck_season_rest.py`. No existing line of that
  file changes.
- No measured number is expected to move. The snapshot comparison in `HI-18`'s acceptance checks it.

## 8. Not verified by the architect (no shell)

I ran no command: not `check-tasks.py`, no test, no snapshot, no `git`. Not checked:

- that `agent/HI-17` is still at `e56890d9` and not yet joined with `origin/main`;
- the calibration-side reading of §4 (the worker measures it);
- that the snapshot tool gives equal `default_table` scenarios on two runs of unchanged code (its docstring says a
  second run on the same machine and commit gives the same document, `run_season_rest_snapshot.py:31-32`);
- that no ADR-110 exists on `origin/main`.
