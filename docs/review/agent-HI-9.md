NEEDS FIXES

# Code review: `agent/HI-9` against `origin/main`

- Reviewer: code-reviewer (claude-opus-5-5), 2026-12-22
- Input: `tasks/logs/review-agent-HI-9.diff` (4056 lines). The branch carries the whole ADR-090 line: HI-3 (`src/models/`, `src/config.py`), HI-4 (`src/api/services/site_detection_runner.py`), HI-5 (season rest read) and HI-9 (injected-fault check). This review covers all of it.
- Not run: the reviewer has no shell in this session, so no test or lint ran. Line numbers on the branch come from the diff hunk headers. Unchanged context was read on the main checkout (`site_detection_data.py`, `site_detection_timer.py`, `site_context.py`, `run_product_stuck.py`, `real_data_check.py`, `real_data_recheck.py`, `episode_repeats.py`).

## Verdict

One blocking finding, F1. HI-4 looks up the rest weeks before the keep-params gate and the calibrating gate. It does this for every `stuck_tolerant` binding, whatever its quantity. On a live site with a stored season map, every timer tick now scans up to about a year of `raw_readings` once per season for every `stuck_tolerant` binding. The scan runs even when the stored params are kept, which is the usual case, and even for bindings that can never get rest levels. The API runs as one replica, so this cost lands on the only API process. Behaviour stays correct. The fix leaves results unchanged and is small (see F1).

The HI-9 code itself, the HI-5 read and the HI-3 detector change are correct as far as reading can show. Their remaining findings are notes.

## Findings

### F1 (blocking, performance): the rest-week scan runs on every tick for every binding

`src/api/services/site_detection_runner.py:470-493` (branch) selects `rest_weeks` right after `n = len(weeks)` (`:468`). That is **before** the keep-params gate (`:505`, old `:449`) and the calibrating gate (`:522`, old `:466`). Facts read on main:

- `run_site_detectors` defaults to `calibrate=True` (`site_detection_runner.py:860`). The timer calls it with that default on every tick for every live scope (`site_detection_timer.py:121-129`). So `_calibrate_detector` runs on every tick.
- `select_clean_weeks` scans coverage in blocks of `max(max_weeks, 4)` weeks (`site_detection_data.py:329`). Each block is one `load_channel_frame` over `[min week start, max week end)` of the block (`:333-342`). `load_channel_frame` loads the full JSON `data` of every non-synthetic row in that span (`site_detection_data.py:116-128`).
- With `max_weeks=SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON` (52) and a season filter, one block covers up to 52 weeks of one season. Its span therefore includes the other season's rows in between. On a site with a year of history, one call loads about the whole year. It runs once per season name, so twice with the default map.
- The pooled call keeps a block of 8 weeks (`max(8, used + 4)`).

The result per tick and per `stuck_tolerant` binding (one per scorable channel):

1. When the stored params are kept (`n < used + 4`, the usual tick), `rest_weeks` is computed and thrown away.
2. When the binding is still `calibrating` (`n < 4`), the same happens.
3. For every quantity outside `SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` (all but relative humidity), `season_rest_levels` returns the params unchanged (`stuck_tolerant.py:1119-1120`). Even so, the runner selects the rest weeks and widens the calibration frame to their span (`site_detection_runner.py:533-539`). On a real recalibration that frame grows from about 8 weeks to up to two years of all-channel rows.

Before HI-4, a kept-params tick read about 8 weeks of rows per binding. After HI-4 it reads about 2 × 52 weeks per binding. On a site with dozens of channels and a stored season map, that is roughly a dozen times more `raw_readings` I/O and Python dict building per tick, on the single replica (CLAUDE.md, deployment constraint). It also adds two extra full scans of `_blocked_weeks`.

The ADR does not require this placement. ADR-090 D4 says rest weeks are "chosen apart from the pooled weeks". The HI-4 spec says "AFTER the pooled weeks are chosen … the gates … look only at the pooled weeks". Moving the block lower keeps every result the same.

**Fix (one change, results unchanged):** move the `rest_weeks` block (`:470-493`) below both gates, so it runs just before `since = min(...)` (`:531`). It then runs only when the binding is really recalibrated. Add a runner test: with stored params that the keep gate retains, and with `n < SITE_DETECTOR_MIN_CLEAN_WEEKS`, `select_clean_weeks` is never called with `max_weeks == SITE_DETECTOR_REST_LEVEL_MAX_WEEKS_PER_SEASON`. Use the spy pattern of `test_rest_weeks_are_selected_per_season_and_capped`.

**For the architect, not this fix:** item 3 (bindings whose quantity is not in the table) remains on real recalibrations. Closing it needs the runner to ask the detector per binding whether it wants rest weeks. One way is a public `stuck_tolerant` method built on `_season_rest_spec`, used next to `_rest_levels_per_season`. That changes D4's contract ("for a kind that opts in"), so it belongs in an ADR-090 amendment, not a reviewer's fix. Loading only the rest weeks' own spans, not the contiguous `load_weeks` span (`:533-539`), would also stop loading the other season's rows.

### N1 (performance, note): the rest levels are recomputed for every fold without a cache

`_calibrate_binding_sync` calls `season_rest_levels` once with all rest weeks and once per fold (`site_detection_runner.py:322-323`, `:329-331`). Each call runs `_core` on every rest week with no `rolled_cache` (`stuck_tolerant.py:1133`, through `_week_rest_levels`). With 8 pooled weeks and 2 × 52 rest weeks that is up to 9 × 104 ≈ 940 `_core` runs per humidity binding per recalibration. The pooled grid search does a similar amount of work, so this roughly doubles calibration time for that binding. The per-week levels depend only on `(min_hours, min_samples, tolerance, dwell_width)`. A fold's params often equal the full params, so the per-week lists could be cached under that key inside one `_calibrate_binding_sync` call. Nothing is kept between calls, so ADR-030 §3.2 still holds. Not required.

### N2 (test quality): the real-detector runner test compares only key names

`tests/api/test_site_detection_runner_season_rest.py:299`: `assert set(with_map.params) - {"dwell_values_by_season"} == set(no_map.params)` compares key **names** only. HI-4 asked that "the pooled keys equal those of a run without a stored season map". Both greenhouses get the same synthetic rows (`seed=90`, `:279`), so the pooled **values** must also match, except `site_context_signature`. A mutation that changed a pooled value (for example `tolerance` or `dwell_values`) whenever a season map is present would pass this test. Suggest: `for k in no_map.params: if k != "site_context_signature": assert with_map.params[k] == no_map.params[k], k`. The detector-level test `test_pooled_params_are_unchanged_by_season_rest_levels` covers `season_rest_levels` itself, but not the runner path.

### N3 (correctness, minor): the budget sum check also accepts `bool`

`tests/research/product/season_rest_fault.py:291-292`: `isinstance(budget["test"].get("sum"), int)` also accepts `True`/`False`. `run_product_stuck._summary` always writes an int, so this cannot happen with real arm files. Only a hand-made file could slip past "malformed". `type(x) is int` would be exact. The same applies to `humidity_bindings` (`:296`).

### N4 (maintainability): a private helper used from another module

`src/models/site_detection/stuck_tolerant.py:1130` calls `site_context._week_season_of`, a private function of another module. The HI-3 spec allowed this. Still, the detector now depends on a helper outside the module's public surface. Making it public (`week_season_of`) would make that dependency explicit. Not required.

### N5 (style): imports split for no reason

`tests/research/product/site_run_detector.py:83-84` has two `from collections.abc import …` lines (`Iterator, Sequence` and `Mapping`). `:97-98` has two `from src.db.models import …` lines. The repository has no ruff/isort config, so lint does not catch this. Merging them would be cleaner. HI-9's acceptance allows only "an import" plus the keyword, so leaving it as is is also within scope.

### N6 (docs): the `SiteDetector` contract docstring does not mention the new hook

`src/models/site_detection/contracts.py` docstring (`:13-22` on main) describes `accepts_site_context`. It does not mention the optional `rest_levels_per_season` / `season_rest_levels` pair that the runner now calls. `calibrates_per_season` is not documented there either. One sentence would help the next detector author.

## Checks by area

### Security
- No secrets, tokens or keys. No `eval`, `os.system` or `shell=True`. `test_season_rest_read.py:3991` uses `subprocess.run([...])` in list form with `sys.executable`. That is fine.
- `forbidden_keys` guards both new outputs: `season_rest_fault.read` raises before returning, and `run_arm` raises before writing. `FORBIDDEN_KEYS` adds `dwell_values_by_season` and `levels` to the recheck set. `season_levels_view` keeps counts only, and `test_forbidden_key_raises` covers a smuggled level.
- The recheck tools that HI-6 will run report only `_REPORTABLE_PARAMS` (`real_data_check.py:967`). The new `dwell_values_by_season` key cannot leak into committed results through them.
- No database query without `tenant_id`. The harness `OperationalConfig` row carries `tenant_id` and `greenhouse_id` (`site_run_detector.py`, `prepare`).

### Correctness
- **Out of fold:** the rest frames of a fold leave out the fold week, matched by the same `_week_frames` key (`site_detection_runner.py:330`). `test_fold_leaves_its_week_out_of_the_rest_weeks` checks this exactly. Correct.
- **Pooled part unchanged:** `calibrated_from`, `calibrated_to` and `clean_weeks_used` stay on the pooled weeks (`:531-532`). `calibrate` and `_calibrate_weeks` change only by the shared `_week_rest_levels` helper (`stuck_tolerant.py` hunk at old `:939-946`). `_dwell_values` reads the module limit at call time on its default path. Correct.
- **Detection can only clear:** the season mask is OR-ed into `at_dwell` (`stuck_tolerant.py:326-330`), like `heating_explained`. Each sample gets its season by UTC month (`_season_dwell`, `:427-448`). The map comes from the stored params, not from the live context. A changed map changes the signature (D5), which leads to a recalibration. Correct.
- **Limits:** an over-limit season stores `[]` and `over_limit: true`, never a truncated list. `assert_params_value` and `assert_json_value` share one helper, and the evidence message is unchanged. `test_assert_params_value_reads_the_limit_at_call_time` confirms the limit is read at call time.
- **The read (HI-9):** `read` follows ADR-090 §9.3 (d). It defines `found = hit and not clean` and pairs only events whose before-arm `clean` is false. It runs eight not-readable checks before five conditions. All intervals use `wilson_interval`, and the per-variant rule is `run_product_stuck.detected`. An inert build (no `dwell_values_by_season`, or every `levels_count` 0) gives `not readable` (`_checks`, `build_active`). `n_test_expected` is derived in code, not typed. `wilson_interval(0, 0)` returns `(0, 1)`, so an empty `F_before` cannot raise. It fails `enough_found_before` instead.
- **Harness:** `arm_table` restores the table in `finally` and checks the build first. `run_arm` resets the config store before and after. `stored_config` is deep-copied, and the row is committed before `_upload`, which `test_prepare_stores_the_season_map_only_when_given` checks through an upload spy. Existing callers pass no `stored_config`, so `prepare` behaves exactly as before for them.

### Performance
F1 (blocking), N1. Detection adds one pass of `season_of` per call, a Python loop over the finite samples (`site_context.py:126`). That is negligible for live lookbacks and acceptable for the offline harness.

### Type hints
New `src/` functions are fully annotated: `_rest_levels_per_season`, `_calibrate_binding_sync(rest_weeks=…)`, `_season_dwell`, `_week_rest_levels`, `_season_rest_spec`, `season_rest_levels`, `assert_params_value` and `_assert_value`. In the research modules the public functions are annotated. `_identity(e) -> tuple` is unparameterised, a minor gap. The test fakes (`RestFake.calibrate`, `season_rest_levels`) are untyped, which is acceptable in tests.

### Test quality
- The tests are strong overall. Most "not vacuous" assertions pair each negative with a positive (for example, `test_a_winter_rest_level_clears_…` asserts the pooled params flag the same window, and `test_empty_table_gives_todays_detector` asserts that the listed table changes episodes).
- Every mutation listed in the HI-3, HI-4 and HI-9 acceptance criteria has a test that targets it.
- `test_no_count_is_typed` (both research modules) and `test_no_clock_is_read` guard the "fixed before the run" rule.
- Weak spot: N2. Missing test: the F1 regression test proposed above.
- `test_read_is_byte_identical_on_a_second_run` and `test_self_read_on_the_committed_reference_clears_nothing` depend on committed files under `tests/research/results/`. `product_stuck.json`, `real_data_recheck_deficit_min_duration.json` and `real_data_check.json` exist on main. That is fine.

## Guardrails, each by name

### `.claude/guardrails/universal-guardrails.md`
- **STOP: tight coupling between LSTM-VAE and API layer.** Not triggered. The LSTM-VAE is untouched.
- **STOP: secrets or API keys hardcoded.** Not triggered.
- **STOP: model checkpoint saved without metadata.** Not triggered. No checkpoint is written.
- **STOP: database schema without `tenant_id`.** Not triggered. There is no schema or migration change, and the harness row sets `tenant_id`.
- **STOP: test coverage below 80 % on critical paths.** Not triggered, judged by reading only, since no coverage run happened. Every new branch in `season_rest_levels`, `_season_dwell`, `_season_rest_spec`, the runner's rest-week path and `read` has a named test.
- **STOP: major design change without ADR.** Not triggered. ADR-090 (D1 to D6, §6, §9.3) covers every change.
- **WARN: hard-coded thresholds.** Not triggered for `src/`. The three new constants live in `src/config.py` with comments marking them as not tuned. `TAU = 0.10` sits in the research module, as ADR-090 §9.3 (d) fixes it. The existing `_DWELL_MIN_WEEKS = 2` is reused, not added.
- **WARN: missing error handling on external calls.** Not triggered. The only new external work is DB reads inside the runner's existing `raise_on_error` envelope. The CLIs map missing or malformed input to exit codes 2, 3 and 4.
- **WARN: code duplication (3+ identical blocks).** Not triggered. `_assert_value` removes the type-rule copy, and `_week_rest_levels` removes the per-week level copy. `repo_relative` is duplicated twice across the two read CLIs, below the threshold.
- **WARN: silent failures.** Not triggered. There is no bare `except` and no `pass`. `run_season_rest_fault_read` catches a named tuple of exceptions and prints them.

### `.claude/guardrails/ml-guardrails.md`
- **LSTM-VAE spec locked.** Not touched.
- **Sensor ranges.** No `src/` code hard-codes a range. The synthetic humidity in tests clips to 55–95 %, which is test data, not a detector bound.
- **STOP: checkpoint without metadata.** Not applicable.
- **STOP: NaN/Inf in model outputs with no detection.** Not triggered. Levels are `float(np.median(...))` of finite samples. `assert_params_value` rejects non-finite values before storage, which `test_assert_params_value_has_the_params_list_limit` covers.
- **STOP: training loop without early stopping.** Not applicable. There is no training loop.
- **STOP: hard-coded sensor ranges.** Not triggered in `src/`.
- **WARN: beta, dropout, learning rate.** Not applicable.

### `.claude/guardrails/red-flags.md`
1. **Writes outside ownership.** Not triggered. Each part matches its task's `files_scope` and the CLAUDE.md owner table: `src/models/` and `src/config.py` (HI-3, ml-engineer), `src/api/services/site_detection_runner.py` plus `tests/api/test_site_detection_runner_season_rest.py` (HI-4, backend-engineer), and `tests/research/product/*` (HI-5 and HI-9, qa-engineer). No result file is committed.
2. **`os.system`, `shell=True`, `eval()`.** Not triggered.
3. **Hardcoded password, token or key.** Not triggered.
4. **DELETE or DROP without `tenant_id`.** Not triggered.
5. **`model.save()` without metadata.** Not triggered.
6. **Test file that imports from and modifies implementation files.** Not triggered. Tests change module attributes with `monkeypatch`, which is restored. `run_season_rest_fault.arm_table` sets `stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES` in memory and restores it in `finally`. It edits no file, and an offline CLI owns the process. `test_before_arm_patches_the_rest_level_table_and_restores_it` checks the restore, including on an exception.
7. **Circular imports between `src/models/` and `src/api/`.** Not triggered. `stuck_tolerant` imports only `src.models.site_detection.site_context` and `src.config`. The runner imports from `src.models`, the existing direction.

### `.agents/rules/common.md` and `.agents/lessons.md`
- Rule 3 (no tuning toward a number): the research code types no count (`test_no_count_is_typed`). The new constants are fixed by the ADR. Nothing suggests a value moved after a result.
- Lesson "Vacuous tests passed review": each key negative test has its "not vacuous" counterpart. N2 is the one assertion weaker than its spec.
- Deployment constraint (single replica): no state is kept between calls, and `season_rest_levels` deep-copies its input. F1 is a load issue for that single replica, not a correctness issue.
- Alerting: no edit to `SITE_DETECTOR_ALERTING_ENABLED` or the force-off. Fewer out-of-fold humidity episodes can let a binding meet the budget. Production's force-off still holds it in shadow (ADR-090 §3 item 5).

## Required before merge
1. F1: move the rest-week selection below the keep-params and calibrating gates in `site_detection_runner.py`, and add the regression test described there. This touches HI-4's files and belongs to backend-engineer.

## Suggested, not required
N1 to N6, and the D4 amendment that F1 leaves to the architect.
