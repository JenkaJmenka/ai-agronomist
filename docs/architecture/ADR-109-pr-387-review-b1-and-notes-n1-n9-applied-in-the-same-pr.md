# ADR-109: PR 387 review (regime periods): B1 and the notes N1 to N9 are applied in the same PR, by `RP-9` and `RP-8`

- Status: proposed (2026-12-23)
- Deciders: Eugene (standing rule: all review comments are applied in the same PR; the goal of 2026-12-23: two
  tasks, their owners, their order, N7 stays, N2 is wording only); architect (the design of each fix)
- Review: `docs/review/claude-project-thread-bzz2i1.md` (code-reviewer, 2026-12-23, verdict NEEDS FIXES for B1)
- Tasks: `RP-9` (backend-engineer), then `RP-8` (frontend-engineer), in `.agents/tasks.json`
- Amends: ADR-107 D7 (continuation, the activity kind's declaration) and D9 (passes are serialised); ADR-107
  section 9 gains items 7 to 10. ADR-107 D1 to D6, D8 and D10 to D12 are unchanged.
- Number: 109. Glob shows ADR-108 as the highest file; Grep finds no `ADR-109` text in the checkout. 104 stays
  reserved for the clean-up thread (ADR-106 D1); 105 is unused.

## 0. What was read, what was not

Read on 2026-12-23 in the main checkout (branch `claude/project-thread-bzz2i1`), with Read, Grep and Glob only:
the review in full; `regime_apply.py`, `routes/regime_periods.py`, `schemas/regime_periods.py`,
`regime_activity.py`, `contracts.py`, `site_context.py` (all in full); `site_detection_runner.py:1-135`,
`:143-200`, `:240-275`, `:319-380`, `:412-450`, `:706-712`, `:795-962`, `:1130-1141`;
`site_detector_store.py:220-286`; `db/models.py:1881-1950`; `tests/api/test_regime_apply.py:1-100`, `:250-481`;
`tests/api/test_site_detection_regime_runner.py:60-273`, `:420-490`; the test names of
`tests/api/test_regime_periods_api.py` and `tests/models/test_site_detection_regime_activity.py`;
`web/features/configuration/api/regimePeriods.ts`, its test, `RegimePeriodsSection.tsx`,
`RegimePeriodsSection.test.tsx:25-84`, `:112-174`, `RegimePeriodForm.tsx:40-89`,
`web/test/e2e/regime-periods.spec.ts:1-70`, `:84-170`; `scripts/agents/dispatch.sh:118-160`;
`src/config.py` (the `SITE_REGIME_*` lines).

Not read: `src/api/main.py:395-411` and the BFF proxy (the review's account of the `message` body is taken as
given; the backend test `tests/api/test_regime_periods_api.py:147` reads `r.json()["message"]`, which agrees);
`write_alert_rows`; the control-case tests; the Python version of the venv. The architect has no shell: nothing
was run and `origin/main` was not compared.

## 1. Decisions

### D1. Two tasks; `RP-9` is one task across four ownership rows (the goal)

| Task | Owner | Holds |
|---|---|---|
| `RP-9` | backend-engineer | N1, N3, N4, N5, N6, N8, N9, the type hints, `Literal` on `RegimePeriodItem.kind`, `period_id` bound to 36, the regenerated `web/openapi.json` and `web/lib/api-types.gen.ts` |
| `RP-8` | frontend-engineer | B1, the three mocked shapes, the N2 wording. Regenerates nothing |

Order: `RP-9`, then `RP-8` (`RP-8` depends on `RP-9`). Both are based on `claude/project-thread-bzz2i1` and
depend on `RP-7`. The orchestrator merges `agent/RP-9` into the thread branch after its verifier PASS, never
before (`lessons.md`, T3); `dispatch.sh:143` then lets `RP-8` start.

`RP-9` writes in the rows of backend-engineer (`src/api/`), ml-engineer (`src/models/`), qa-engineer (`tests/`)
and frontend-engineer (the two generated files). The architect's rule is one owner per task. The goal sets one
task ("backend-engineer + ml-engineer scope as needed, one task, files_scope listed per review file"). This is
an exception made by the goal, as `RP-7` was (ADR-106 D2), and not a precedent.

| Option | For | Against |
|---|---|---|
| **A. One task for backend-engineer (the goal)** | N3, N4, N6 and N9 each change a contract on both sides of the `src/api` / `src/models` line in one commit, so no state exists in which the runner calls a member the kind does not have; one verifier run; the hook enforces `files_scope`, not the role (`.claude/hooks/pre_tool_use.py:116-121`) | A backend agent edits the detector module and its tests |
| B. ml task, then backend task, then a frontend regen task | Follows the table | Three stacked branches for one review round; the ml branch would be red on the `tests/api` fakes until the backend branch lands |

The `tests/` files are the tests of the task's own change and are listed in its `files_scope` (`CLAUDE.md`).

### D2. B1: the client reads `message`, then `detail` (`RP-8`)

`ensureOk` (`regimePeriods.ts:49-56`) takes `body.message` when it is a non-empty string, else `body.detail`
when it is a non-empty string, else `Request failed (<status>)`. The fallback to `detail` stays because a
response that did not pass the global handler (a proxy error, a FastAPI validation body) may carry it.

The three mocks change to the shape the API sends, `{ message }`: `regimePeriods.test.ts:101-103`,
`RegimePeriodsSection.test.tsx:46`, `regime-periods.spec.ts:25`. One test is added at the level the user sees:
the form shows the overlap text of a 409. Without it the fix would again be pinned only by a test of the helper.

Not in this PR: the same `body.detail` read in `operationalConfig.ts`, `coverage.ts`, `mapping.ts`,
`feedback.ts` and `operations.ts` (section 3 item 1).

### D3. N1: passes of one greenhouse run one after the other

`run_regime_change_in_background` takes an `asyncio.Lock` per `(tenant_id, greenhouse_id)` from a module-level
dict. The lock is held from **before the session is opened until after the commit**, not only around
`apply_regime_change`: the second pass must read what the first one committed, and must see the periods as they
are after its own request.

| Option | For | Against |
|---|---|---|
| **A. In-process lock per scope (chosen; the review's suggestion)** | Enough on a single replica (`CLAUDE.md`); no schema; two greenhouses still run in parallel | One dict entry per scope ever changed, never removed (two strings and a lock each); a burst of edits runs its passes in sequence, each over its own span, with no coalescing |
| B. A database advisory lock | Would also hold across replicas | PostgreSQL only: the "no dialect branching" rule; the API is one replica and must stay one |
| C. Reconcile on the timer tick too | Also repairs a failed pass (N2) | A planning item, not a review fix (section 3 item 3) |

This is not a reason to scale out and does not make more than one replica safe.

Not closed by the lock: a **timer** run that read the context before a change was committed can still write an
activity episode after the change's pass has reconciled. The timer does not take the lock (section 3 item 2).

### D4. N2: wording only (`RP-8`)

After a save the status line reads: "Saved. The checks are being re-run in the background. If old alerts for
these dates are still shown after a few minutes, open the period and save it again." Saving an unchanged period
is possible (`RegimePeriodForm.tsx:64-76` has no dirty check) and schedules a pass over the same range, and the
reconcile is idempotent, so the advice is true.

After a delete the line reads "Deleted. The checks are being re-run in the background." Today a delete shows
"Saved."; the save advice would be wrong there, because no period is left to save. A failed pass after a delete
has no one-step remedy in the UI. Recording the outcome of a pass, or a retry, is not built (section 3 item 3).

### D5. N3: the kind declares the regimes it is active in; reconcile reads the declaration

- `contracts.py` names the two kinds once: `REGIME_EMPTY = "empty"`, `REGIME_NO_CROP = "no_crop"`,
  `REGIME_KINDS = (REGIME_EMPTY, REGIME_NO_CROP)`.
- `RegimeActivityDetector.active_only_in_regimes = (REGIME_EMPTY,)` replaces the module constant `_EMPTY_KINDS`;
  `detect` masks with the same attribute.
- `site_context.active_regime_kinds(detector)` returns the **class** attribute when it is a non-empty tuple of
  kinds from `REGIME_KINDS`, else None. Anything else (absent, a list, an unknown kind, set on the instance) is
  None.
- Reconcile rule (b) becomes: a stored episode of a kind with a declaration is deleted when its onset is in no
  period or in a period whose kind is not declared. `_ACTIVITY_KIND` and the use of `detects_with_context` in
  `regime_apply.py` go.

A kind without a declaration keeps its episodes whatever the periods are, also when it takes the context in
`detect`. A malformed declaration fails toward keeping the episodes.

| Option | For | Against |
|---|---|---|
| **A. A declared tuple of kinds, read through `site_context` (chosen; the review's suggestion)** | The deletion rule hangs on what it means; one literal; the read sits beside the other regime reads (ADR-107 D3) | One more optional class attribute in the kind contract |
| B. Keep `detects_with_context` as the trigger | No change | A future kind that wants the context for another reason loses every stored episode on each regime change |

The runner does not enforce the declaration at write time; the kind masks its own samples. The literals in the
request schema (`Literal["empty", "no_crop"]`) and in the database CHECK stay: they are the API and storage
vocabulary and cannot import from each other without a cycle of meaning.

### D6. N4: one definition of "detects with the context", read from the class

`site_context.detects_with_context(detector)` is the only definition:
`getattr(type(detector), "detects_with_context", False) is True`. The runner's `_detects_with_context` and the
copy in `regime_apply.py` are deleted; `_call_detect` uses the shared one. After D5 the regime pass no longer
needs the predicate at all.

Cost: a kind that sets the flag on the instance only is now called with three arguments by the runner. No
registered kind does that (`regime_activity.py:288` is a class attribute).

Not changed: `_accepts_context`, `_calibrates_per_season`, `_continues_episodes` and `assumes_crop` read through
the instance while their docstrings say "class attribute". Each has one definition, so they cannot disagree
with a second one. Left as is (section 3 item 6).

### D7. N5: a stored episode without an end is continued only within the gap of its last write

Today (`site_detection_runner.py:842`) a stored row that is ongoing or has no end qualifies with no limit. New
rule: the reference time of a stored row is `end_ts` when it is set, else `updated_at`; a new episode continues
the row only when `stored onset < onset <= reference + gap`.

Why `updated_at` and not `detected_ts`, which the review offers first: the activity kind sets `detected` to the
first firing sample of the run (`regime_activity.py:420`), and an ongoing row has no `end_ts`. A house that was
warm for ten days in one pass is stored with `detected_ts` = its onset. The next timer tick finds the tail at
its frame start, ten days after that `detected_ts`, and a bound on `detected_ts` would open a second episode for
one condition. That is the main case of ADR-107 D7 ("one condition, one episode") and the bound would break it.

`updated_at` is the wall-clock time of the row's last write (`site_detector_store.py:253`, `:281`). A reading
is never newer than the clock that stored it, so `updated_at` is never earlier than the row's last firing
sample. Hence the rule never splits a true continuation; it only ever refuses a link.

| Option | For | Against |
|---|---|---|
| **A. `updated_at` as the reference (chosen)** | Never splits a true continuation; no schema change; closes the live case the review describes (a row left ongoing, a firing weeks later) | An upper bound, not the last firing time: when old data is processed long after it was recorded (an upload of history, a regime pass over the past), `updated_at` is near now and the rule does not bind, as today |
| B. `detected_ts` as the reference | In data time | Splits a long ongoing episode at the next run (above) |
| C. Store the last firing sample of an ongoing row | Exact | A column and a migration, or `end_ts` set while `is_ongoing`, which every reader of the pair would have to be checked for |
| D. Close a stored ongoing row that a run does not continue | Also removes the stale "ongoing" flag | A new write path with effects on the linked alert row; not a review fix |

Left open: a stale row keeps `is_ongoing = True` (section 3 item 4).

### D8. N6: `duration_hours` of a continued episode counts from the final onset; the kind does the sum

A continuing kind may offer `continued_from(episode, onset) -> Episode`. When the runner moves an episode onto a
stored onset it calls that method if the kind's class has it, else it replaces the onset as today. The result
must be an `Episode` with exactly the stored onset and JSON evidence, or the run of that kind fails as for a bad
`detect` result.

`RegimeActivityDetector.continued_from` adds the hours between the given onset and the episode's own onset to
`observed.duration_hours`. Every other evidence value is unchanged.

| Option | For | Against |
|---|---|---|
| **A. An optional method of the kind (chosen)** | The kind owns its evidence shape; the runner stays free of evidence keys; other continuing kinds and the test fakes need nothing | One more optional member of the kind contract |
| B. The runner rewrites `evidence["observed"]["duration_hours"]` | No contract member | The runner would know one kind's evidence layout |
| C. Label the value "this run" | No arithmetic | An operator still reads a duration that does not match onset to end, under a new key every reader must learn |

Still of the latest run only, and documented so in the kind: `firing_samples`, the peak sample, the witnesses.
`detected_ts` still moves to the latest run's first firing sample (section 3 item 5).

### D9. N7 stays as documented

The overlap check is check-then-insert (ADR-107 D2; `services/regime_periods.py:61`, `:106`). No change: a
PostgreSQL exclusion constraint breaks the "no dialect branching" migration rule, and one replica with one form
makes the race unlikely.

### D10. N8: `_held` without a Python loop; one DELETE for the linked alert rows

- `_held` (`regime_activity.py:157-173`) is computed from the run boundaries of the mask (`np.diff`), with the
  same result for every input. A test compares it with a plain loop on seeded random masks and uneven
  timestamps.
- Reconcile sends one `DELETE` on `anomaly_episodes` for all doomed rows: tenant, greenhouse, and an OR over the
  detector ids of (`detector == id AND id IN (...)`). The detector condition stays per row, so a linked row of
  another detector is still kept. No tuple `IN`, so no dialect question.
- The opening rule compares consecutive finite samples with no time bound, so a position change across a data
  gap of days counts as a step. Per spec; now ADR-107 section 9 item 7.

### D11. N9: the regime pass imports public names of the runner

The runner exports four thin wrappers in `__all__`: `load_channel_bindings`, `load_site_context`,
`plan_detector`, `to_utc`. The private functions stay and the runner keeps using them. `regime_apply.py`
imports no name that starts with an underscore. Rejected: renaming the private functions (every call site and
several tests would move for no behaviour change).

### D12. Type hints, the `Literal`, the `period_id` bound

- `RegimePeriodItem.kind: Literal["empty", "no_crop"]`. The OpenAPI schema and the generated TypeScript type
  gain the enum. A stored row of another kind would fail the response; the CHECK of migration 048 prevents one.
- `period_id` is `Path(min_length=1, max_length=36)` on PUT and DELETE (the id column is `String(36)`); a longer
  id is a 422, not a lookup.
- `web/openapi.json` and `web/lib/api-types.gen.ts` are regenerated by `RP-9`, never hand-edited. Expected
  difference: the enum and the `maxLength`.
- Annotations only: the four `_rule_*` functions return a named alias; `witnesses:
  Sequence[Tuple[Optional[ChannelBinding], str]]`; `RegimePeriod.start: pd.Timestamp`,
  `end: Optional[pd.Timestamp]`, with the runner building its periods from `pd.Timestamp` so the annotation holds
  where the values are made; `_call_detect -> Iterable[Episode]`; the fakes of the two test files.
- The web form's work-around (`initial?.kind === "no_crop" ? … : "empty"`) stays: the list type comes from the
  loose zod schema (`kind: z.string()`), by the web rule "loose schemas at the BFF boundary", so an unknown kind
  from a newer API still renders.

## 2. Consequences

- The 409 overlap text reaches the user.
- Two quick edits of one greenhouse can no longer leave an activity episode that the last edit contradicts.
- A kind that takes the context for another reason keeps its stored episodes on a regime change.
- The kind contract has two more optional class members (`active_only_in_regimes`, `continued_from`); both are
  read by identity or type, so a test double without them behaves as before.
- No migration, no new table, no new configuration value, no new dependency.

## 3. Open points for Eugene

| # | Point | Recommendation |
|---|---|---|
| 1 | Five other web clients read `body.detail` and probably drop the server text the same way (review B1, context) | One backlog task for frontend-engineer: a shared `ensureOk` |
| 2 | A timer run can still race a regime change (D3) | Take the same lock in the timer's per-scope run, or let the timer reconcile; decide with item 3 |
| 3 | A failed pass is only logged; nothing retries (N2). After a delete the UI has no remedy (D4) | Plan "record the last pass outcome per scope, re-run on the next tick" as its own task |
| 4 | A stored row can stay `is_ongoing = True` after its condition ended; D7 stops it from swallowing later firings on a live site but does not close it, and does not bind when history is processed late | Option D of D7 as a follow-up, with the alert-row effects checked first |
| 5 | `detected_ts`, `firing_samples` and the peak of a continued episode describe the latest run (D8) | Accept; the kind's docstring says so |
| 6 | Four more predicates read "class attributes" through the instance (D6) | Leave until one of them gets a second reader |

## 4. Not verified (no shell)

Every command in the acceptance lists; that the fixed dates of the existing runner and control-case tests lie
before the wall clock of the machine that runs them (D7 relies on it; STEP 0 of `RP-9` checks); the Python
version, which decides whether an `asyncio.Lock` kept between tests can bind to a closed loop (the `RP-9` spec
tells the tests to start from an empty lock dict); that the regenerated web files differ only in the enum and
the `maxLength`; that web typecheck passes on the regenerated types; the body shape of `src/api/main.py:395-411`
beyond the review's account. No test count and no metric is briefed.
