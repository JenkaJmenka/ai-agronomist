# ADR-056: F1 explains alert-mode site-detector episodes (tasks `SDX-1` to `SDX-3`)

- Status: Accepted (2026-12-11, Eugene's goal brief for the review round: every note of
  `docs/review/claude-project-thread-m5ig7t.md` is applied in the same PR, none deferred), pending merge: it takes
  effect when branch `claude/project-thread-m5ig7t` (SDX-1, SDX-2, SDX-4) merges into `main`. Until then `main` still
  behaves as before this ADR.
- Date: 2026-12-11 (§2 D2 corrected, D8, D9 and §5 items 4-5 added the same day after the code review; D10, §5
  item 6 and the number check added after review pass 2)
- Deciders: Eugene (goal: run F1 for `pair_air_canopy` and `stuck_tolerant` alerts, fixed pair text, confidence
  cap, unknown on thin evidence, no equipment claim from a pair check; review round: re-offer a site alert on later
  uploads, record the "explained once" limit, apply N3-N6 and both nits in one task SDX-4); architect (everything
  else below)
- Amends: ADR-030 §10 (the template text, the prompt, where the enqueue happens); ADR-018 §5.3 (three validator
  rules for site detectors). Keeps: ADR-018 §4 (pack allowlist, guard), §7.3 (commit before publish), ADR-031 §1
  (enqueue in its own savepoints after the caller's commit), ADR-035..ADR-037 (enqueue filters and summary log).
- Tasks: `SDX-1`, `SDX-2`, `SDX-4` (backend-engineer), `SDX-3`, `SDX-5` (qa-engineer). `PR-17` is cancelled (replaced by these);
  `PR-18` now depends on `SDX-1` and `SDX-2` and drops the two tests `SDX-3` writes (§7).
  The code-review notes on `SDX-3` (2026-12-14) are in ADR-061, task `SDX-6`; no decision here changes.
- **Number.** 055 is held for the draft ADR-048 (`ADR-NUMBERING-2026-12-11.md` D4), so this is 056. If `origin/main`
  already holds a 056, the orchestrator renumbers this file before the PR (the architect cannot run git).
  - *Checked 2026-12-11, review pass 2 (P2-3), without git, from the files in `.git/`.* The last fetch set
    `origin/main` to `6e31822` (`.git/logs/refs/remotes/origin/main`, 14:58 UTC). About 17 minutes later
    (15:15 UTC), `origin/main` was merged into the local branch `claude/project-thread-m5ig7t`
    (`.git/logs/refs/heads/claude/project-thread-m5ig7t`, line 3). So the checkout contains every file that
    `origin/main` had at `6e31822`. The checkout's `docs/architecture/` holds exactly one `ADR-056*` file (this one)
    and no `ADR-055*`. So `6e31822` holds no other 056, and the number stands.
  - What this check does not cover: `main` may have moved after `6e31822`. Just before opening the PR, the
    orchestrator runs `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep 'ADR-056'`.
    It must print nothing. If it prints a line, this file is renumbered to the next free number.

## 0. What was read

No shell; nothing was run. Read in the main checkout: `src/api/services/site_detection_runner.py:828-892`,
`site_detection_alerts.py:198-332`, `site_detection_timer.py:102-173`, `site_channel_declaration.py:200-254`,
`cold_run_upload.py:390-456`, `src/workers/upload_consumer.py:663-731`, `src/api/services/llm/explain_enqueue.py`,
`evidence.py`, `f1.py`, `types.py`, `src/workers/llm_explain_consumer.py:115-122,153,183`,
`src/live/episode_store.py:285-304`, `src/models/site_detection/registry.py`, `pair_checks.py:1-25,285-330`,
`stuck_tolerant.py:760-788`, `src/config.py:3003-3059`, the doubles in `tests/api/test_site_detection_triggers.py`,
`test_site_channel_declaration_api.py:493-561`, `tests/research/product/test_site_run_detector.py:55`,
`test_real_data_check.py:453`. Every task starts with a STEP 0 that checks its edit points on `origin/main` by content.

Review round (2026-12-11, D8, D9), read in the checkout of branch `claude/project-thread-m5ig7t` with SDX-1 and
SDX-2 on it: `docs/review/claude-project-thread-m5ig7t.md`; `site_detection_alerts.py:198-335`;
`cold_run_upload.py:390-471`; `upload_consumer.py:663-744`; `site_detection_timer.py:102-152`;
`site_channel_declaration.py:232-274`; `explain_enqueue.py` (whole file, the filters at `:316-471`);
`site_detection_data.py:226-245` (the alert-mode span-overlap query); `src/db/models.py:1716-1761`
(`SiteDetectorEpisode`); `llm/evidence.py:1-30`; `llm/f1.py:196-260`; `llm/site_detectors.py:17-26`;
`tests/api/llm/test_f1_site_detectors.py`; `tests/api/test_site_detection_enqueue.py`; the autouse fixtures of
`tests/api/test_site_detection_triggers.py:36-39` and `test_site_inventory_upload_hooks.py:33-35`.

Review pass 2 (2026-12-11, D10, §5 item 6), read in the same checkout with SDX-4 on it: the pass-2 report
(`docs/review/claude-project-thread-m5ig7t.md`, P2-1 to P2-3); `site_detection_alerts.py:335-389`;
`cold_run_upload.py:440-476`; `explain_enqueue.py:372-391`; `tests/api/test_site_detection_enqueue.py:1-64,
311-406`; `tests/api/_site_detection_helpers.py:112-157` (`_seed_anomaly`, `_seed_detector_episode`: add, not
flush); `tests/api/conftest.py:136-144` (`db_session` is in-memory SQLite through aiosqlite); `requirements.txt:18,20`
(SQLAlchemy 2.x).

## 1. Problem

`write_alert_rows` already returns the ids of the `anomaly_episodes` rows it inserted
(`site_detection_alerts.py:198-205`, `:315-332`). `run_site_detectors` calls it and drops the list
(`site_detection_runner.py:878-881`); it returns only the count of upserted detector episodes. No caller can pass
the new alert rows to `enqueue_explanations`, so no alert of `stuck_tolerant` or `pair_air_canopy` (both switched
on, `src/config.py:3011-3016`) is ever explained. ADR-030 §10 also planned reasoning strings with numbers and "no
new prompt"; the first conflicts with ADR-018 §4.3 (free text from templates, "never from raw values"), the second
with what a pair check can honestly claim.

## 2. Decisions

**D1. `run_site_detectors` hands the ids out through a keyword-only list; its `int` return stays.**
New parameter `alert_episode_ids: list[str] | None = None`. When given, the ids `write_alert_rows` returned are
appended to it after the run's outer SAVEPOINT closed without error; on any error (swallowed or raised) nothing is
appended. *Why not a result object:* about twelve assertions (`written == N` in `test_site_detection_runner.py`,
`_context.py`, `_agreement.py`), the timer's `int(written or 0)` and six test doubles (`**kw` → `int`) rely on the
int; the research spies forward `**kw` to the real function, so a keyword list passes through every one of them
unchanged and a double simply leaves it empty. *Why not enqueue inside `write_alert_rows`:* it runs inside the run's
SAVEPOINT, before the caller's commit (ADR-018 §7.3, ADR-031 §1 forbid publishing an uncommitted row). *Why not
re-query "alert rows without an explanation row" at the call site:* it would offer rows of other runs on every
upload, and it needs a new query for a gap this run already knows. (D8 adds one bounded query on uploads, but only
for alerts that already have a row. It does not replace this list.)

**D2. Who enqueues, with which reason and caps.** Unchanged `enqueue_explanations` (`explain_enqueue.py:170`),
so `LLM_ENABLED`, the per-upload cap, the daily cap, re-queue and the summary line behave as today.

| Call site | When | `reason` | Ids |
|---|---|---|---|
| `cold_run_upload.py` (sync upload) | the existing call after `persist_db.commit()` (`:449-456`) | `upload` | one call: `upload_episode_ids`, then the alert ids this run inserted, then (D8) the linked alert rows in the upload span; each id once, first position kept |
| `upload_consumer.py` (async finalize) | the existing call after `db.commit()` (`:724-731`) | `upload` | same |
| `site_detection_timer.py` `_run_scope` | after `await db.commit()` (`:128`), only when the list is non-empty | `live` | the alert ids |
| `site_channel_declaration.py` `_rerun_once` | after `await db.commit()` (`:254`), only when non-empty | `live` | the alert ids |

- One upload call, not two: `LLM_EXPLAIN_MAX_PER_UPLOAD` then bounds the upload as a whole ("same caps"). Exact-rule
  episodes come first because the pair check is still noisy (§5).
- *Corrected 2026-12-11 (review N1).* The first version of this bullet said that "an alert cut by the cap is offered
  again on a re-upload only if it has no row yet, as any other episode". That was wrong for SDX-1 as built.
  `write_alert_rows` returns only the rows it inserts (`site_detection_alerts.py:203-205`, `:330-332`). An alert
  that already has a row is linked, and its id is not returned. So with SDX-1 alone, a site alert reaches
  `enqueue_explanations` only once: on the run that creates its row. An alert cut by the per-upload or daily cap,
  written while `LLM_ENABLED` was off, or whose row ended `failed` / `publish_failed`, was never offered again.
  Exact-rule episodes differ: `persist_upload_episodes` returns their existing ids on a re-upload
  (`anomaly_episode_writer.py:314-315`), so the ADR-036/037 re-queue reaches them. D8 gives site alerts the same
  behaviour on uploads.
- `live` has no per-call cap, only the daily cap, exactly like the live sink (`episode_store.py:292-300`); the
  consumer's settle wait for `live` (`llm_explain_consumer.py:117-122`) applies. A new scope's first timer span (up
  to 7 days) can offer several alerts at once; the daily cap and the site's own alert budget bound it.
- The declaration re-run is **not in the goal's list**. It writes alert rows with trigger `timer` (ADR-041 §6); a row
  inserted there is linked at once, so no later run returns its id and it would never be explained. Same cause,
  same owner, four lines: included.
- The timer and the declaration re-run import `enqueue_explanations` inside the function, as the upload sites and the
  live sink do, and log-and-swallow any exception, so an enqueue problem never fails a scope or a re-run. Each
  site logs its own enqueue message. In SDX-1 the declaration re-run's enqueue sat in the re-run's outer `try`, so
  an enqueue error was logged as "re-run failed" after the run had already committed. SDX-4 gives it its own `try`
  and message, as the timer has (D9, review N3).

**D3. Pair-check reasoning is fixed text, no numbers, no extra query.** In `build_f1_evidence` the `RuleHit` of a
pair-check detector id gets, instead of `Detector {d} contributed to this episode` (`evidence.py:213-219`):

- every pair check: `Pair check {d}: two readings differ, the check cannot say which probe is wrong.`
- `pair_air_canopy` adds: ` This check still raises many false episodes at night.`

`{d}` is the registered detector id (an identifier token). No residual, band, share or regime value enters the text
(ADR-018 §4.3). Every other detector id, `stuck_tolerant` included, keeps today's sentence, so every exact-rule pack,
its golden fixture and its evidence hash are unchanged. *Rejected:* joining `site_detector_episodes` by
`anomaly_episode_id` to quote the stored evidence (PR-17's plan) — numbers in free text break §4.3, and the `regime`
word alone does not justify a new query path now; a follow-up may add the regime as a token.

**D4. One place names the site-detector ids.** New `src/api/services/llm/site_detectors.py`:
`SITE_DETECTOR_IDS` = the ids of `registered_detectors()` (`src/models/site_detection/registry.py:24`), read at
import, never copied (the `ALLOWED_CAUSE_CODES` pattern, `f1.py:22-25`); `PAIR_CHECK_IDS` = those starting with
`pair_` (ADR-030 §7 naming); `PAIR_CHECK_REASONING` = the sentence of D3 without the prefix; the night sentence. A
relation detector, once registered, is a site detector automatically and keeps the generic sentence.

**D5. The F1 prompt gets one rule for site detectors.** `F1_SYSTEM_PROMPT` (`f1.py:74-96`) gains rule 8, built from
D4's sets: when `episode.detector_ids` contains a site-detector id, every confidence is "low"; the likely cause
must cite at least one channel window or weather item that has readings in the episode window, otherwise the answer
is "unknown"; these checks only say that readings look wrong. When every detector id is a pair check, two readings
differ and the check cannot say which probe is wrong: the likely cause is `sensor_fault` (without naming one probe),
`external_weather` or `other_unlisted`, never an equipment, actuator or control fault; `pair_air_canopy` often raises
false episodes at night. `PROMPT_VERSION` changes (stored per row, `llm_explain_consumer.py:183`). No new cause code.

**D6. The validator enforces D5; it rejects, it never edits the answer.** After today's checks
(`f1.py:202-226`, unchanged order) and only when `pack.episode.detector_ids` contains a site-detector id:

| Rule (`ungrounded_output:<rule>`) | Fails when |
|---|---|
| `site_confidence_above_low` | any `likely_cause.confidence` or `hypotheses[].confidence` is not `"low"` (any status) |
| `site_thin_evidence` | status `explained` and the union of `supports` of the hypotheses whose `code` equals the likely cause's holds no ref of a `channel_windows` or `weather` item whose `episode` stats have `count > 0` |
| `pair_equipment_claim` | every detector id is a pair check, status `explained`, and the likely cause's code is not one of `sensor_fault`, `external_weather`, `other_unlisted` |

A failure becomes `unknown` with the raw answer kept, as every §5.3 rule. *Why reject, not clamp a "medium" to
"low":* the stored parsed answer would differ from the stored raw text, and a model that ignores rule 8 should not
be trusted on the rest of its answer either. *Why only the likely cause for `pair_equipment_claim`:* hypotheses are
ranked low-confidence alternatives; the grower is told the likely cause as the claim. Exact-rule episodes are
untouched: none of the three rules runs for them.

**D7. Rules that hold.** The LLM never detects: it is offered only rows that `write_alert_rows` wrote for an
`alerting` binding; shadow episodes have no `anomaly_episodes` row and are never offered. Only the typed
`EvidencePack` leaves: no new pack field, no change to `types.py`, `guard.py` or `explain_enqueue.py`, no series,
no tenant or greenhouse id.

**D8. An upload also offers the linked alert rows that overlap its span (review N1, Eugene's recommendation).**
New function in `src/api/services/site_detection_alerts.py`:
`linked_alert_episode_ids(db, *, tenant_id, greenhouse_id, span_start, span_end) -> list[str]`.

- **What it returns.** The distinct `anomaly_episode_id` values of `site_detector_episodes` rows of this scope with
  `mode = 'alert'`, `anomaly_episode_id IS NOT NULL`, and a span that overlaps the upload span:
  `onset_ts <= span_end` and (`is_ongoing` or `end_ts IS NULL` or `end_ts >= span_start`). The overlap test is
  the one `site_detection_data.py:237-242` already uses for alert episodes. The ids are ordered by `onset_ts`, then
  the detector episode `id`.
- **Errors.** The read runs in its own SAVEPOINT. An error rolls back only that SAVEPOINT, is logged at WARNING
  (tenant, greenhouse, `exc_info`) and returns `[]`. It never raises, so it can never fail an upload or leave the
  upload's transaction aborted before the commit.
- **Where it is called.** Both upload sites (`cold_run_upload.py`, `upload_consumer.py`) call it inside the
  existing `SiteDetectionSettings.from_env().enabled` block, after the `run_site_detectors` guard and before the
  commit, over the same `_inv_start` / `_inv_end` span. It reads the links that the run just wrote.
- **The one enqueue call.** The single `enqueue_explanations` call (`reason="upload"`, after the commit) gets
  `upload_episode_ids`, then the inserted alert ids (`site_alert_ids`), then the linked ids. Each id appears once,
  at its first position. The merge is order-preserving and hash-based (`dict.fromkeys`), which also fixes the
  review nit about the list scan. There is still exactly one enqueue call per upload.
- **What then happens to an offered row.** `enqueue_explanations` is unchanged, so its filters decide
  (`explain_enqueue.py:316-471`):

| Row state | Outcome |
|---|---|
| Linked alert with no explanation row (cut by a cap, or `LLM_ENABLED` was off) | A new candidate. Takes a slot behind the upload's own new ids |
| `failed` / `publish_failed` row | Re-queued (ADR-036 §2) |
| `unknown` row whose evidence changed | Re-queued (ADR-037 §2) |
| `explained` or `pending` row | Left alone; takes no slot |
| `unknown` row with unchanged evidence | Left alone; takes no slot. Costs one bounded evidence build (`_MAX_EVIDENCE_CHECKS`) |

- **Caps.** No LLM call happens outside `LLM_EXPLAIN_MAX_PER_UPLOAD` and the daily cap.
- **Why bound it to the upload span.** It matches exact-rule episodes: a re-upload offers the episodes of the data
  it covers again, not every episode the site ever had. It also keeps the `IN` list and the evidence checks bounded
  per upload. *Rejected:* offering every linked alert row of the scope on each upload. The list would grow without
  limit, and an upload of June would re-check January's unknown rows.
- **Why not change `write_alert_rows` to return linked ids too.** The timer and the declaration re-run would then
  offer every linked row of the scope, with no span bound, on every tick. Their `reason="live"` re-queues nothing
  anyway (ADR-036 §2 is upload-only). The D1 contract also stays "ids this run inserted", which SDX-1's tests pin.
- **Why not also in the timer and the declaration re-run.** `live` re-queues no row (`explain_enqueue.py:31-32`,
  `:354-358`), so a re-offer there helps only alerts that have no row yet. The timer span moves forward from the
  scope's mark, so it rarely covers an old alert anyway. §5 item 5 records what remains.

**D9. The other review notes, all in task SDX-4 (backend-engineer).**

- **N3.** `site_channel_declaration.py:258-267`: the enqueue gets its own inner `try` and its own WARNING message
  (`"Explanation enqueue after site detector re-run failed for tenant=%s greenhouse=%s"`, as the timer's
  `site_detection_timer.py:145-151`). It still runs only after the commit and only for a non-empty list. The outer
  message is then logged only when the re-run itself fails.
- **N4.** Keep the `pair_air_canopy` literal in `site_detectors.py:19` and `f1.py`. The night note is a statement
  about that one detector, and the review asks for a guard, not a removal.
  - The registry test `test_site_and_pair_ids_follow_the_registry` asserts `"pair_air_canopy" in
    sd.PAIR_CHECK_IDS` and `sd.PAIR_ALLOWED_CAUSES <= f1.ALLOWED_CAUSE_CODES`.
  - If ml-engineer renames or splits the detector, CI fails and the literal must be updated in the same PR.
- **N5.** A test pins that `site_confidence_above_low` applies whatever the status. A status-`unknown` answer with a
  `medium` hypothesis is stored with `ungrounded_output:site_confidence_above_low`. The same answer with every
  confidence `low` keeps the model's own `unknown_reason`.
- **N6, test coupling.** New `tests/api/_site_detection_helpers.py` (the repo's `tests/api/_*_fixtures.py`
  pattern; pytest does not collect it).
  - It is the one module that imports the private doubles of the other test modules. Each source module and name is
    listed in its docstring.
  - It holds the doubles that `test_site_detection_enqueue.py` defines today (`_EnqueueSpy`, `enqueue_spy`,
    `_FailingRelease`, `_UploadSpies`, `_AlertRun`, `_alert_ids`).
  - It re-exports the autouse `_enabled` fixture of `test_site_detection_triggers.py:36-39`. That fixture covers
    both variables that `test_site_inventory_upload_hooks.py:33-35` also clears. `test_site_detection_enqueue.py`
    imports it instead of keeping its own copy `_env`. The environment is then the same fixture, not a copy that
    must be kept in step.
  - `test_site_detection_enqueue.py` imports only from this module.
  - *Rejected:* moving the definitions out of the four source test modules. That would edit test modules of other,
    already merged changes. The CLAUDE.md "own change" rule lets the backend worker edit only the tests of this
    ADR's changes. The source modules are therefore left untouched.
- **N6, type hints.** Every non-test function, method and fixture in `test_f1_site_detectors.py`,
  `test_site_detection_enqueue.py` and the new helper module gets parameter and return hints.
- **Nit 1.** The `evidence.py:16` docstring cites D3 (the template), not D4.
- **Nit 2.** The `i not in _upload_ids` list scans are replaced by the D8 merge.
- **Test ownership.** The tests of N3, N4, N5, N6 and D8 sit in the two test files that SDX-1 and SDX-2 created for
  this ADR, plus the new helper. They are tests of this ADR's own backend change, so they are in SDX-4's
  `files_scope` under the CLAUDE.md rule. No other test module is edited.

**D10. A test pins the SAVEPOINT of `linked_alert_episode_ids` (review pass 2, P2-1; task SDX-5, qa-engineer).**
The docstring promises the lookup "never rolls the caller's session back" (`site_detection_alerts.py:352-354`). That
matters because both upload sites call it while the upload's rows are still uncommitted (`cold_run_upload.py:451`,
then the commit at `:464`). Today's error test (`test_site_detection_enqueue.py:372-405`) cannot fail for two
mutants: it raises a Python `RuntimeError` before any SQL runs, and it commits everything before the call. The two
mutants are removing `async with db.begin_nested():` (`:359`) and adding `await db.rollback()` to the `except`.

- **The test.** A new test, `test_linked_alert_ids_db_error_keeps_uncommitted_rows`. The existing test stays as it is.
  1. Commit one linked alert row, so the lookup has a row to find.
  2. Add a second `anomaly_episodes` row and `await db.flush()` it without committing. The row now sits in the
     open database transaction, as the upload's rows do at `cold_run_upload.py:451`.
  3. Patch `db.execute`. Its first call records `db.in_nested_transaction()` and then runs real SQL on a missing
     table (`await real_execute(text("SELECT * FROM no_such_table"))`). The database raises `OperationalError`.
  4. After the call, assert: the result is `[]`; the patched `execute` ran exactly once; the recorded value is
     `[True]`; and, after `await db.commit()`, a fresh `select` finds both rows.
- **Why the test records `in_nested_transaction()`.** The test database is SQLite (`tests/api/conftest.py:136-144`).
  On SQLite, a failed statement does not abort the open transaction, which Postgres does. So on SQLite the "row
  survives the commit" assertion alone kills only the `rollback` mutant. Without the SAVEPOINT, the row would
  survive there too. Recording `in_nested_transaction()` at the moment the failing SQL runs is what kills the "no
  `begin_nested`" mutant. Both assertions together pin the promise on the database CI uses.
  - *Rejected: a `postgres`-marked test.* The merge gate `backend-tests.yml` runs on SQLite (`:62-66`), so the
    test would be skipped there. Only `postgres-tests.yml` would run it (`pytest -m postgres`, `:234`). Eugene's
    brief also fixes the scope to this one SQLite test file. A Postgres twin can follow as its own task if wanted.
  - *Rejected: emulating Postgres' abort in the double* (calling `rollback` when no SAVEPOINT is open). The double
    would then encode the behaviour the test is supposed to check.
- **Scope.** Tests only, one file: `tests/api/test_site_detection_enqueue.py`, which the CLAUDE.md table gives to
  qa-engineer. No `src/` change. If the test exposes a defect (for example, aiosqlite mishandling the SAVEPOINT),
  the worker marks the test `xfail(strict=True)`, gives the reason, and reports it.

## 3. Edit points and owners

| Edit point | Owner (CLAUDE.md) | Task |
|---|---|---|
| `src/api/services/site_detection_runner.py` (`run_site_detectors`, D1) | backend-engineer | SDX-1 |
| `src/api/services/cold_run_upload.py`, `src/workers/upload_consumer.py` (D2) | backend-engineer | SDX-1 |
| `src/api/services/site_detection_timer.py`, `site_channel_declaration.py` (D2) | backend-engineer | SDX-1 |
| `src/api/services/site_detection_alerts.py` | backend-engineer | SDX-1: none (already returns the ids); SDX-4: new `linked_alert_episode_ids` (D8) |
| `cold_run_upload.py`, `upload_consumer.py` (D8 call and merge), `site_channel_declaration.py` (N3), `llm/evidence.py` (nit) | backend-engineer | SDX-4 |
| `tests/api/test_site_detection_enqueue.py`, `tests/api/llm/test_f1_site_detectors.py`, new `tests/api/_site_detection_helpers.py` (D8, N3-N6) | qa-engineer row; written by the backend worker for this ADR's own change (D9) | SDX-4 |
| `src/api/services/llm/site_detectors.py` (new), `evidence.py`, `f1.py` (D3-D6) | backend-engineer | SDX-2 |
| `src/models/site_detection/registry.py`, `pair_checks.py`, `src/config.py` | ml-engineer | none: read only |
| `tests/api/test_site_detection_enqueue.py` (new) and listed existing tests | qa-engineer row; written by the backend worker for its own change (CLAUDE.md "a worker may include the tests for its own change") | SDX-1 |
| `tests/api/llm/test_f1_site_detectors.py` (new) | same rule | SDX-2 |
| `tests/api/llm/test_f1_site_detector_alerts_e2e.py` (new) | qa-engineer | SDX-3 |
| `tests/api/test_site_detection_enqueue.py` (one new test, D10) | qa-engineer | SDX-5 |

No edit point is without an owner. `SDX-1` and `SDX-2` share no file and can run in parallel; `SDX-3` needs both
merged. `SDX-1` edits `cold_run_upload.py` and `upload_consumer.py`, like `PR-23` (ADR-031 §11.2): not in parallel
with it.

`SDX-4` (D8, D9) works on top of branch `claude/project-thread-m5ig7t`, where SDX-1 and SDX-2 already are. It
edits files of both, so it runs after them and alone. `SDX-3` (a new test file only) shares no file with SDX-4,
and none of its expected outcomes changes with D8: the alert that SDX-3's upload test expects is inserted by the
run and also linked, and the merge offers it once. So SDX-3 does not depend on SDX-4.

## 4. Consequences

- Every alert of an `alerting` site binding is offered to F1 when its row is written, inside the existing caps.
  With D8, an upload that overlaps the alert offers it again. That retry applies to an alert cut by a cap, an alert
  written with the LLM off, and a `failed` row; an `unknown` row is retried only when its evidence changed. An
  `explained` row is not offered again.
- One more read per upload, in the site-detector block only: one select on `site_detector_episodes`, filtered by scope and mode, for
  the upload span. With rule 8 and D6 most pair
  answers will be `unknown` or low-confidence `sensor_fault`; that is the honest answer for a pair check.
- `PROMPT_VERSION` changes for every F1 row written after the deploy. Rows already `explained` are not re-run
  (re-queue covers only `failed` and changed `unknown`, ADR-037).
- The pack of a pair-check episode differs from the generic one only in one `RuleHit.reasoning`; no such pack was
  ever built, so no stored hash changes.

## 5. Not solved here

1. `pair_air_canopy` is still noisy (many false night episodes). This ADR only makes F1 say so and stay low; the
   detector and its budget are ml-engineer's (ADR-048). If the noise must not reach growers at all, the kill switch
   `SITE_DETECTOR_ALERTING_FORCE_OFF=pair_air_canopy` (ADR-045 §5) stops its alerts, and with them its F1 calls,
   without a deploy. Eugene decides.
2. A regime token (`day`/`night`) in the pair reasoning (D3 rejected alternative) is a follow-up.
3. `PR-21`'s text says relation alerts get "PR-17's relation template"; after this ADR they get the generic sentence
   (D4) until a relation template is planned.
4. **An ongoing alert is explained once, at first sight (review N2).**
   - `write_alert_rows` copies `is_ongoing` from the episode (`site_detection_alerts.py:291`). `_extend_linked`
     (`:231`) extends linked rows later without handing their ids out.
   - So an alert first written while still ongoing gets its F1 explanation from a partial window. Nothing re-explains
     an `explained` row once the alert has ended.
   - For `live`, the consumer's settle wait (`llm_explain_consumer.py:117-122`) softens this. For an alert first
     offered with `reason="upload"`, nothing does.
   - D8 helps only partly. A later overlapping upload re-queues the row when it ended `unknown` with changed evidence
     (ADR-037), or `failed`. An `explained` row stays as it is.
   - Re-explaining a row whose window grew needs its own rule (for example "re-queue `explained` rows whose
     `end_ts` moved after the explanation"). That rule touches ADR-036/037 for every episode type, and Eugene
     decides it.
5. A site alert written only by the timer or the declaration re-run, and cut by the daily cap or written with
   `LLM_ENABLED` off, is offered again only by a later upload that overlaps it (D8). A site that only streams live
   data never re-offers it. This is the same as `reason="live"` everywhere: ADR-036 §2 re-queues only on uploads.
6. **The per-upload cap can starve a linked alert (review pass 2, P2-2).**
   - `enqueue_explanations` gives slots first to the ids with no row, then to the `failed` rows, each group in the
     order offered. It cuts the list at `LLM_EXPLAIN_MAX_PER_UPLOAD` (`explain_enqueue.py:381-385`). D8 puts the
     linked ids last in the offer (`cold_run_upload.py:473`, `upload_consumer.py:748`).
   - So on a site where every upload brings at least `LLM_EXPLAIN_MAX_PER_UPLOAD` new exact-rule episodes, a linked
     alert never gets a slot. This holds for a linked alert with no row, and for one whose row is `failed`. A
     changed `unknown` row is checked only while a slot is free (`:389-391`), so it is starved as well.
   - It is not silent: the ADR-035 summary line logs the cut at WARNING.
   - The order is deliberate (D2: exact-rule episodes first, because the pair check is noisy). This ADR changes no
     code for it.
   - If Eugene wants these alerts to get through, there are two levers. Raising the cap is a configuration change.
     Reserving a slot for site alerts changes the ADR-035 slot order for every episode type and needs its own ADR.

## 6. Alternatives (summary)

| Option | Why not chosen |
|---|---|
| **Keyword list out of `run_site_detectors`, enqueue at the trigger sites after commit (chosen)** | Keeps the int contract and every double; respects commit-before-publish |
| Result object returned by `run_site_detectors` | ~12 assertions and 6 doubles change for no behaviour gain |
| `write_alert_rows` enqueues itself | Publishes before the caller's commit (ADR-018 §7.3) |
| Numeric reasoning from stored evidence (ADR-030 §10, PR-17) | Numbers in free text break ADR-018 §4.3; needs a join |
| Clamp confidence to "low" in the validator | Stored parsed answer would differ from the raw text |
| A second prompt for site detectors | Two prompts to keep grounded; one conditional rule suffices |
| **Re-offer the linked alert rows that overlap the upload span, in the one upload enqueue call (D8, chosen)** | Same reach as exact-rule episodes; bounded per upload; caps unchanged |
| Re-offer every linked alert row of the scope on each upload | Grows without limit; re-checks old unknown rows on every upload |
| `write_alert_rows` also returns the linked ids | Timer and re-run would offer every linked row on each tick; breaks the D1 contract that SDX-1 pins |
| Only correct the ADR text, no re-offer | Leaves alerts cut by a cap, written with the LLM off, or `failed` unexplained forever; Eugene wants N1 fixed |
| Move the shared test doubles out of the four source test modules (N6) | Edits tests of other merged changes, which the "own change" rule does not cover |

## 7. Task changes

- New: `SDX-1` (D1, D2), `SDX-2` (D3-D6), `SDX-3` (end to end).
- `PR-17`: title marked CANCELLED, `status: failed`, not dispatched (the `F1-UPLOAD-CAP` convention). Other task
  texts that name PR-17 (`PR-16` notes, `PR-21`, `PR-23`, `F1R-B1` notes) now mean `SDX-1`/`SDX-2`.
- `PR-18`: `depends_on` `PR-17` → `SDX-1`, `SDX-2`; its tests `test_pair_alert_reaches_provider_once` and
  `test_shadow_episode_never_reaches_provider` are dropped (written by `SDX-3`); a note says so.
- Review round (2026-12-11): new `SDX-4` (D8, D9; backend-engineer). Its `base_ref` is
  `origin/claude/project-thread-m5ig7t`, and it has no `depends_on`: SDX-1 and SDX-2 are already on that branch, and
  its STEP 0 checks this by content. SDX-1, SDX-2 and SDX-3 are unchanged. SDX-3 does not depend on SDX-4 (§3).
- Review N7 (process): the Status line above now says Accepted pending merge. Recording the verifier PASS of SDX-1
  and SDX-2 (`status`, `passes`) is `dispatch.sh`'s job, and the commit trailer `agent-role: architect` is the
  orchestrator's. Neither is a task field the architect edits.
- Review pass 2 (2026-12-11; Eugene: none deferred, same PR):
  - P2-1: new task `SDX-5` (D10). Owner qa-engineer, tests only. `files_scope` is
    `tests/api/test_site_detection_enqueue.py`, and `base_ref` is `origin/claude/project-thread-m5ig7t`.
    `depends_on` is empty because SDX-4, which created the code under test, is already on that branch. STEP 0 checks
    this by content.
  - P2-2: covered by §5 item 6 (ADR text only).
  - P2-3: the number check is in the header. The SDX-4 status and the commit trailer are the orchestrator's.
  - SDX-1 to SDX-4 are unchanged.
