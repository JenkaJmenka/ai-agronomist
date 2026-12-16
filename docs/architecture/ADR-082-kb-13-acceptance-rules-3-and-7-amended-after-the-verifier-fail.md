# ADR-082: `KB-13` acceptance rules 3 and 7 amended after the verifier FAIL of 2026-12-16 (a change that reached main after the run; the gate file's threshold keys)

- Status: Accepted (2026-12-16). Changes two acceptance lines of `KB-13` and nothing else: no step, cap,
  threshold, file, result or reading of ADR-072 changes. No paid call, no re-run.
- Date: 2026-12-16
- Deciders: architect. Eugene approves the merge of `agent/KB-13` as before (ADR-072 §9.1 (d)).
- Follows: ADR-072 §9.1 (the reading retire, accepted by Eugene; follow-up (d): `KB-13` passes only
  after a verifier PASS), ADR-047 D5 (what a committed result may hold), ADR-073 to ADR-076 (the run).
- Tasks: `KB-13` amended (acceptance lines 3 and 7, a note). No task is added or removed.
- **Number.** This record was first written as `ADR-077-kb-13-acceptance-rules-3-and-7-amended-after-the-verifier-fail.md`
  and renumbered to 082 on 2026-12-16 by the goal "Renumber ADR-077 to ADR-082" (077 is taken elsewhere;
  the goal names 082 as free). Only the number changed: the text of §0 to §4 is the text of the 077 file,
  word for word. The references were changed with it: ADR-072's header and, in `.agents/tasks.json`,
  acceptance lines 3 and 7 and the notes of `KB-13`. The architect had no shell in this pass: that 082 is
  free on `origin/main` is **not verified**. Before the commit the orchestrator runs `git fetch origin &&
  git ls-tree --name-only origin/main docs/architecture/ | grep -E 'ADR-082|ADR-077-kb-13'`; it must print
  nothing (otherwise stop and report to the architect: this file takes the next free number), and removes
  the old file in the same commit (`git rm` when it is tracked, `rm` when it is not).

## 0. What was read, what was not run

Read: the verdict `tasks/done/verifier-KB-13.json`; `KB-13` in `.agents/tasks.json` (spec, acceptance,
notes); `tests/research/kb_eval/gate.py` (whole file); the head of `tests/research/kb_eval/cards.py`
(`:45` imports `build_f1_evidence`); `src/api/services/llm/evidence.py:1-70` **in this checkout**, which
still has the local `_ANNOTATION_KEYS` at `:57`, so this checkout is older than `origin/main`;
`run_ab.py:1462-1464` (`started_utc`, `ended_utc` in the meta); ADR-072 header and §9.1.

Not run: the architect has no shell in this session. No git command ran; `origin/main` (0372479 per the
verdict) and commit #328 were **not** read. What #328 changes is taken from the verifier's evidence
(the local frozenset `{anomaly_columns, anomaly_detectors}` replaced by an import of
`reading_annotations.ANNOTATION_KEYS` with the same value; committed 10:39 UTC, the run ended 10:34:54
UTC). The new acceptance lines make the verifier check this itself.

## 1. The failure

The verifier (FAIL, `failure_type: acceptance`) found criteria 1, 2, 4, 5, 6 and 9 met and two not met,
and said that neither can be met by any re-run:

1. **Rule 3** asks that `git diff <meta.commit> origin/main --stat -- tests/research/kb_eval/ kb/
   src/api/services/kb/ src/api/services/llm/` prints nothing. It prints `evidence.py`: #328 reached
   main **after** the run ended. The rule as written is a race against every later merge on four busy
   paths; the result branch cannot control it, and a new paid run would only race again.
2. **Rule 7** asks that the card-field grep (`min|max|mean|slope_per_hour|band_low|band_high|setpoint` as
   JSON keys) prints 0 for `kb_eval_gate.json`. `gate.py` itself writes three such keys, all threshold
   constants, never card fields: `"max"` in K4's figures (`gate.py:139`, `TRUE_LFA_MAX`), `"min"` in K5's
   (`:145`, `M5_KEEP_MIN`), `"max"` in K6's (`:161`, `FORM_LOST_MAX`). No gate file the tool writes can
   meet the rule. The architect's acceptance line was wrong (lessons: "acceptance names the exact input
   that reaches the code path").

Both are defects of the acceptance, not of the work. The verdict is therefore to be treated as voided for
the attempt count (§4).

## 2. Decisions

### D1. Rule 3: "reviewed code" is the ancestry check; "the newest code when the run started" is read by date

What rule 3 must protect: the run used reviewed code (meta.commit on main) and did not run on code that
main had already replaced. It cannot ask that main never moves afterwards.

New wording of the diff part: `git log --first-parent --format='%H %cI' <meta.commit>..origin/main --
tests/research/kb_eval/ kb/ src/api/services/kb/ src/api/services/llm/` lists no commit whose committer
date is earlier than `started_utc` of `kb_eval_run_meta.json` (compared as datetimes, in UTC). A commit
dated after `started_utc` does not fail the task; the verifier lists each one with its date and says,
from its diff, whether it changes what the run's code path computes (the cards, the retrieval, the
runner, the scorer, the gate). That statement is information for Eugene's merge, not a criterion.

- `--first-parent`: on main's first-parent chain the committer date of a merge, squash or rebase commit
  is the time it landed; the commits inside a merged branch keep older dates and would give false fails.
- `started_utc`, not `ended_utc`: `--resume` refuses a changed commit (spec, step 7, exit 2), so the run
  used meta.commit from its first to its last call; what matters is that meta.commit was main's newest
  state of those paths when the run began.
- Rejected: (a) keep "prints nothing" and re-run (paid, races again, and the test part may be read only
  once, ADR-072 §5); (b) diff against `git merge-base origin/main HEAD` (depends on when the result
  branch was cut, which says nothing about the run); (c) an allow-list naming #328 (cannot cover the next
  merge, and it hides the check from the verifier).
- Risk accepted: a change that lands after the run and alters behaviour leaves a committed result that
  describes older code. meta.commit names that code, the verifier names the change, and Eugene decides
  at the merge. For a closed gate (retire, ADR-072 §9.1) this is enough.

### D2. Rule 7: the grep stays for three files; the gate file is checked by structure

The grep stays unchanged and must print 0 for `kb_eval_verdicts.jsonl`, `kb_eval_run_meta.json` and
`kb_eval_report.json`. For `kb_eval_gate.json` a few lines of Python walk the whole JSON object and
check that the seven key names occur **only** at `conditions.true_alarms_kept.figures.max`,
`conditions.claims_supported.figures.min` and `conditions.answers_not_lost_to_form.figures.max`, and
that each of these three values is a string equal to `constants.TRUE_LFA_MAX`, `constants.M5_KEEP_MIN`
and `constants.FORM_LOST_MAX` of the same file. Any other occurrence, at any depth, fails.

- Why structure and not a grep count: a count of 3 would also pass a card level that replaced a threshold
  key; the walk pins the exact place and the exact value, and `gate.py:62-66` writes the constants that
  the values must equal.
- Rejected: renaming the keys in `gate.py` (`tests/research/kb_eval/` is frozen by rule 9 for this task;
  a change there would be a new task and would move main again on a path rule 3 guards).

### D3. No other acceptance line changes

Rules 1, 2, 4, 5, 6, 8 and 9 stay as they are. Rule 8 (the worker's report against the files) was not
checked by the verifier, which may not read the worker's report; that remains as the task wrote it.

## 3. Noted, not decided here: absolute Mac paths in `inputs`

The verifier noted that `kb_eval_gate.json` and `kb_eval_report.json` hold absolute paths under the
Mac's home directory in `inputs` (`gate.py:325`, `score.py:330` write `str(path)` as given). No
acceptance line forbids it, and the spec's "never commit" list (keys, ids, tenant file, cards, raw
answers, M5 sheet) does not name it, so it does not fail `KB-13`. It shows the Mac user name and the
data directory's name. If Eugene wants them out before the merge, steps 8 and 10 are free and
deterministic: re-running them with relative paths from the result worktree changes only `inputs`
(rule 5 already shows the rest equal). That would be a new worker run on `KB-13` and is Eugene's choice;
the architect plans no task for it.

## 4. What the orchestrator does next

- The FAIL came from the acceptance (§1), so no attempt should count: `KB-13` goes back to `in_review`
  with `attempts` as before the verdict, the way `record-run.py` treats a voided verdict. The architect
  does not edit `status`, `passes` or `attempts`; that is the orchestrator's through its tools.
- Re-dispatch the **verifier** on the same branch `agent/KB-13` (commit `2f6f761`). No worker run and no
  paid step.
