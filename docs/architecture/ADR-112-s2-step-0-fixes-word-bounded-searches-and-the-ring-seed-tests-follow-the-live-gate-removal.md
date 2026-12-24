# ADR-112: S2 — STEP 0 fixes: word-bounded searches, and the ring-seed tests follow the live-gate removal

- Status: **Accepted, 2026-12-24.** Plan only: three tasks amended in `.agents/tasks.json`. This ADR changes no code.
- Date: 2026-12-24
- Deciders: Eugene (the brief `analysis/detection-refactor/s2-brief-fix-2026-12-24.md`: fix the three tasks,
  behaviour unchanged); architect (D1 to D4 below)
- Related: ADR-111 (the plan these tasks belong to; its D1 to D9 stand), `.agents/lessons.md` (vacuous tests;
  acceptance names the exact input)
- Amends: the tasks `S2-MAHAL-PIPE`, `S2-UPLOAD-DIURNAL`, `S2-LIVE-GATE`. No other task, no status field.
- Number: 112. Written on 2026-12-24 under the number 107 and renumbered the same day together with ADR-111
  (written under the number 106), because on main the regime-period thread keeps 106 and 107 (ADR-111 §10). No
  decision text changed.

## 1. What happened

The three workers stopped at STEP 0 on `origin/main` `4c362d3` and changed nothing, as their briefs told them to.
STEP 0 did what ADR-111 §1 built it for: the architect had planned without a shell, and three of the searches
it wrote were wrong.

| Task | What the worker found | Kind of error |
|---|---|---|
| `S2-MAHAL-PIPE` | The search for the block's names also matches inside longer names: `multivariate_mahalanobis_detector` (two test imports) and `test_history_before_min_baseline_reasks_nothing`. The search for the class name matches one docstring line of `mahalanobis_calibration.py`. The search for "the flag is assigned once" prints four lines: the assignment, the `if`, a docstring and a comment | Pattern too loose; no real user of the block exists |
| `S2-UPLOAD-DIURNAL` | `DIURNAL_RULE` matches inside `LEGACY_DIURNAL_RULE_ENABLED` (`src/config.py:2855`, `src/models/scoring/profiles.py:78`), which the task must keep | Pattern too loose; criterion 3 could never pass |
| `S2-LIVE-GATE` | `tests/live/test_ring_seed_race.py` calls `scorer._handle_episode` directly in its four tests and patches `scorer._publish_anomaly`. The file was outside `files_scope`, and criterion 2 ran it under a mutation that makes `_handle_episode` raise | A real caller in tests that the plan missed |

The architect repeated the searches with Grep on the working checkout on 2026-12-24. The lines and line numbers
are the ones the workers report for `4c362d3`. Nothing was run: the architect has no shell.

## 2. Decisions

### D1. `S2-MAHAL-PIPE`: whole-word searches; three accepted lines are named

The name searches use `git grep -w`. Measured on `4c362d3` by the worker and seen again by the architect: 16
lines in `src/api/services/comprehensive_pipeline.py`, 6 in `tests/api/test_review_findings.py`, none elsewhere.
These two numbers are a record in the spec, not a criterion.

"The flag is a literal `False`, assigned once" becomes two checks:

1. `git grep -nE '^_MAHALANOBIS_HISTORY_VOTE_ENABLED *[:=]'` prints one line, the module-level definition, and
   it ends with `= False`.
2. `git grep -nw '_MAHALANOBIS_HISTORY_VOTE_ENABLED'` is read line by line: the definition, a comment and the
   `if` in the pipeline; a docstring line, the import, a comment and `assert ... is False` in
   `tests/api/test_review_findings.py`. A line that assigns, patches or sets the flag is a stop.

The first check alone would miss an indented assignment or a `monkeypatch.setattr`; the second alone has no
fixed form. Together they say what the old criterion meant.

The docstring line `src/models/mahalanobis_calibration.py:38` names the class. It is accepted: the file is not
an importer, it is ml-engineer's, and `S2-MAHAL-MOD` deletes it. After this task the class-name search prints
two paths, not one.

Trade-off: the criteria are longer and one of them asks the verifier to read seven lines. The alternative,
widening `files_scope` to rename a test in `tests/workers/` and edit two ml-engineer test files, would change
files that have nothing to do with the block.

### D2. `S2-UPLOAD-DIURNAL`: `DIURNAL_RULE` as a whole name, written without `\b`

The brief allows `\bDIURNAL_RULE\b` or `[^_]DIURNAL_RULE[^_]`. The tasks use
`(^|[^_A-Za-z0-9])DIURNAL_RULE($|[^_A-Za-z0-9])`, which is the first option spelled out:

- `[^_]DIURNAL_RULE[^_]` needs a character on each side, so it does not match the definition
  `DIURNAL_RULE: str = "diurnal"` at the start of a line (`window_stages.py:138`). The "after" criterion would
  then pass with the constant still in the file.
- `\b` is an extension of the regex library, and inside `tasks.json` it needs a doubled backslash that is easy
  to lose on the way to a shell.

`LEGACY_DIURNAL_RULE_ENABLED` and its reader stay, and criterion 3 now checks that they do
(`git grep -l` prints `src/config.py` and `src/models/scoring/profiles.py`).

The spec gains one rule: no comment, docstring or test text written by the task contains a name of the "after"
search. The task writes a new comment above the kept dict; "the upload diurnal stage" is fine, the function
name is not.

The expected STEP 0 lines are the worker's list for `4c362d3`, written into the spec as a record.

### D3. `S2-LIVE-GATE`: the ring-seed tests are ported, and the fourth changes its claim

`tests/live/test_ring_seed_race.py` joins `files_scope` (it is a test of this change; the owner is still
backend-engineer). Its four tests are ported onto `_handle_rule_episode`, which calls `_wait_for_seed_once`
before the first rule run (`src/live/scoring.py:574`). The seed guard is machinery the shipped mode uses, so
deleting the tests would lose coverage of running code (ADR-111 D5 applies unchanged).

The two modes do not wait at the same moment, and the port must say what the shipped mode does:

| | LSTM-gate mode (removed) | Rules mode (shipped) |
|---|---|---|
| When the scorer waits for the seed | When an episode starts (`scoring.py:495-508`) | Once, before the first rule run, whatever the verdict (`:534-554`) |
| A clean tick while the seed is running | Never waits | The first one waits (bounded), later ones do not |

So three tests keep their names and assertions, and the fourth cannot: `test_normal_readings_not_delayed`
asserts something the shipped mode does not do. It becomes `test_clean_ticks_wait_for_seed_at_most_once`:
`SEQ_LEN` clean ticks with a seed that never finishes cost one bounded wait and one warning, not `SEQ_LEN`.
This is a test of today's behaviour of the shipped mode, not a change of behaviour.

`test_seed_exception_does_not_escape` passes today even if the "seed done" signal is lost (the scorer would
wait five seconds and go on). The ported test bounds the call at one second and asserts that no timeout warning
was logged, so it can fail.

Three mutations are added to the "each ported test can fail" criterion (m8 to m10), one or two tests each.

The ported helper passes an `episodes=` stub: the default `LiveEpisodeSink` starts a writer task that needs a
database (`src/live/episode_store.py:232`), and the old tests never reached it.

Criterion 2 (the never-ran mutation on `origin/main`) drops this file from its command. On `origin/main` the
file calls `_handle_episode` directly; that is a test caller, not a shipped path, and the criterion is about
shipped paths. The verifier checks that it is the only test file with such a call. The other files of the
command stay, so the mutation still shows that no shipped profile reaches the two methods.

Trade-off: one more file and four more tests in the largest task of the group. The alternative in the worker's
report, dropping the file from criterion 2 and leaving it alone, is not possible: the file would fail to run
once the methods are gone.

### D4. `_rules_every_tick` is searched as an attribute

The bare name matches the module name `test_rules_every_tick_b4` (`tests/live/test_live_partial_channels.py:24`,
an import outside `files_scope`, and `tests/live/test_scoring.py:55`). STEP 0 and criterion 3 now search
`[.]_rules_every_tick`. Without this, criterion 3 could not pass: the import line stays.

## 3. What did not change

- No behaviour, no snapshot, no owner. `files_scope` grows by one test file in one task.
- The never-ran mutations, the parity checks and the control-set checks of the three tasks.
- `status`, `passes`, `attempts`, `depends_on` of every task.
- No test count is a criterion. The two line counts in the `S2-MAHAL-PIPE` spec are a dated record.
- Collection floor (ADR-111 D9): the ring-seed file has four tests before and after.

## 4. Limits and one open point

- Nothing was run. The ported ring-seed tests are designed from a reading of `src/live/scoring.py:534-628`;
  the worker reports if one cannot be written as specified.
- The other S2 tasks were not re-read for the same kind of pattern error (the brief limits this change to three
  tasks). `S2-MAHAL-MOD`, `S2-BIAS-PIPE` and `S2-BIAS-MOD` have STEP 0 searches of the same style; their STEP 0
  will stop them if one is wrong.
- Open, for the orchestrator: ADR-111 D8 says these three tasks wait for `CS-BASELINE-G`, and ADR-111 §9 has no
  gate record. In `.agents/tasks.json` their `depends_on` is empty and they were dispatched. This ADR does not
  change `depends_on`; whether the gate still applies is Eugene's to say.
