# Rules for workers (domain agents)

- One task, one worktree. You work in the worktree your brief names.
- Append a few lines to `.agents/wip/<task-id>.md` after each step and commit
  WIP locally, so a replacement can continue if your session dies. (The
  directory is gitignored; it survives on the machine, not in the PR.)
- Before you finish: run the commands in your brief, then end your report with
  the raw output of `git status --short`, never a hand-written file list.
- Your "done" is not a pass. A verifier checks your diff against the acceptance
  criteria without your report. The Stop hook also runs the affected tests and
  blocks you from finishing while they fail.
- On a retry, your brief contains the verifier's FAIL evidence. Fix exactly
  that; do not widen scope.
