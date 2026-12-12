# ADR-058: HR-2 review notes: the heating-rest losses get their own reason, the guards are tightened, and the heating-season losses are explained in a report

- Status: accepted (architect, 2026-12-11)
- Context: `docs/review/agent-HR-2.md` (code-reviewer, PASS WITH NOTES) on the stack HR-0, HR-1, HR-2 (ADR-055 §4)
- Eugene's standing rule: every review note is applied in the same pull request
- Tasks: HR-3 (qa-engineer), HR-4 (ml-engineer), HR-5 (qa-engineer), stacked on `agent/HR-2`

**Number.** 056 is on `main` (`ADR-056-f1-explains-site-detector-alerts.md`, present in every worktree), 057 is in the
main checkout (`ADR-057-lv-2-step-0-config-check-anchors-on-the-switch.md`). This session had no shell, so
`origin/main` itself was not listed; the orchestrator runs `git fetch origin && git ls-tree --name-only origin/main
docs/architecture/ | grep ADR-058` before committing this plan, and renumbers if it prints a line.

## 1. Context

HR-2 measured, on the real tenant_1 file with the code default document, arm `full` (all four arms equal):
pipe false episodes 99 (CTX-7) to 25, stuck_tolerant true episodes covered 32 of REAL-1's 41, pipe-only 7 of 16
(`heating_rest_check.md`, `heating_rest_check.json`, 2026-12-11). All 9 uncovered episodes are pipe episodes.

The review found:

- **N1**: `real_data_recheck._reason_base` (`tests/research/product/real_data_recheck.py:294-300`) returns
  `REASON_LIGHT` for every stuck_tolerant episode lost in `no_config`. That was right for CTX-5, when the light rule
  was the only no-config change. HR-1 added a second one. So the 9 pipe losses are written as "light rule of
  stuck_tolerant (ADR-048 D5)" in `real_data_recheck_heating_rest.md:116-124` and in the follow-up's
  `real_data_recheck_heating_rest_followup.md:51-59`. CTX-7 already had the light rule and still covered all 41.
  The follow-up's success test (`recheck_followup.py:292-294`) counts any stated reason, so it shows `met: yes` on a
  wrong reason.
  The same file also carries CTX-5's note `_NOTE_PIPE` (`real_data_recheck.py:98-101`, `:121`) on the 6 November
  00:45 loss (`real_data_recheck_heating_rest.md:120`). That note describes CTX-5's run ("in season_map_only and
  full ..."), not this one.
- **N2**: the Markdown summary has no pipe-only coverage column; 7 of 16 appears only in the JSON
  (`heating_rest_check.py:212-225`).
- **N3**: `margin` (HR-1's calibrated air noise floor, `stuck_tolerant.py:699-714`) is in neither
  `rdc.FORBIDDEN_KEYS` (`real_data_check.py:159-162`) nor `rr.FORBIDDEN_KEYS` (`real_data_recheck.py:51`). The
  recheck also cannot show whether a binding had the rule (`params_facts`, `real_data_recheck.py:158-171`).
- **N4**: `run_heating_rest_check.py:39-40` and `run_recheck_followup.py:52-53` let the run go ahead when every
  report lacks `meta.tenant.sha256` (the set is `{None}`).
- **N6**: `tests/models/test_site_detection_stuck_heating.py` does not exercise three `None` returns of
  `_heating_rest_spec` / `_heating_rest` (`stuck_tolerant.py:694-695`, `:708-709`, `:712-713`).
- N5, N7 and N8 are recorded below and need no code.

Eugene also asked for a closer look at the heating-season losses: three on `measured_pipe_1_temp` on 6–7 November
2026 and one on `measured_pipe_2_temp` on 31 December 2026, all REAL-1 rule S6. He wants to know why the
heating-rest rule cleared them. Note on the count: the brief says "5", but it lists four spans, and the review names
the same four (N2: "The November and 31 December ones"). §2.5 covers all nine losses and marks those four, so no
episode is missed whichever count was meant.

## 2. Decisions

### 2.1 D1 (N1): a loss without config is attributed against a named baseline recheck

`_reason_base` stays a pure function. Called with its current arguments, it returns exactly what it returns today.
This keeps CTX-5's committed file and its test (`test_real_data_recheck.py:388-394`) valid. It gains two optional
keyword facts:

- `heating_rest: bool`: the binding's `params_has_heating_rest` in arm `no_config` (D3);
- `baseline_base: str | None`: `None` when no baseline recheck is named. When the baseline lost the same REAL-1
  episode in its own `no_config` arm, this is that entry's reason base (its reason text before the first `"; "`).
  Otherwise it is the empty string `""`.

For a stuck_tolerant episode with `"no_config"` in `lost_in`:

| baseline named | lost in the baseline's no_config too | heating_rest | reason base |
|---|---|---|---|
| no | – | false | `REASON_LIGHT` (today) |
| no | – | true | `REASON_LIGHT_OR_HEATING` = "light rule or heating-rest rule of stuck_tolerant (no baseline recheck named)" |
| yes | yes | any | the baseline's reason base |
| yes | no | true | `REASON_HEATING_REST` = "heating-rest rule of stuck_tolerant (ADR-055 section 4)" |
| yes | no | false | "UNEXPECTED: stuck_tolerant lost without a stored config since the baseline recheck, on a binding without heating_rest" |

The other detectors and the other arms keep today's logic. `attribute` and `build_recheck_report` gain the optional
inputs. The runner `run_real_data_recheck` gains an optional `--baseline <recheck json>`. When given, it must carry
the same tenant sha256 as REAL-1's committed file; a missing or different hash exits 3 and writes nothing (the D4
rule). The run then records `meta.baseline = {path, commit}`. It also attaches only the `pair_air_canopy` notes of
`rr.NOTES`, because CTX-5 wrote the stuck_tolerant notes about its own run.

Why a named baseline and not a fixed "heating-rest" label: the change between two code states is what a lost
episode is attributed to. The baseline (CTX-7) is the last run that had the light rule and not the heating rule.
`params_has_heating_rest` shows that the binding was actually subject to the new rule. Together they give the cause,
and the stored data shows it. The fallback `REASON_LIGHT_OR_HEATING` says plainly when the cause cannot be
separated.

Rejected alternatives:

- Rewrite the reasons after the run in the follow-up tool. That leaves a wrong reason in the recheck JSON, which is
  the source of truth.
- Change CTX-7's success definition so that a heating-rest loss counts as "not explained". That changes a committed
  tool and its committed CTX-7 follow-up. Instead, `heating_rest_check` states the difference (D2).

The follow-up tool (`recheck_followup.py`) stays as it is. It takes the reason from the current recheck's
`true_lost` (`:212-216`), so after regeneration it names the heating-rest rule. Its `met` keeps CTX-7's definition:
a stated reason counts.

**The decision figure for Eugene is `heating_rest_check`.** It reports true covered against REAL-1, with no credit
for a stated reason: 32 of 41, pipe 7 of 16, as measured on 2026-12-11. The figures are reported, never required.

### 2.2 D2 (N2 and the honesty of D1): `heating_rest_check.md` gets a pipe-only coverage column and one more limit

The summary table gains two columns, `pipe true REAL-1` and `pipe true covered now`. They are read from
`true_coverage[arm]["pipe"]` in the JSON, so `SUMMARY_KEYS` does not change. `LIMITS` gains one sentence:
"the follow-up's met counts a REAL-1 true episode lost to the heating-rest rule as explained because a reason is
stated (CTX-7's definition); true covered here counts only overlap".

### 2.3 D3 (N3): `margin` is a forbidden key, and the recheck records `params_has_heating_rest`

`"margin"` is added to `rdc.FORBIDDEN_KEYS`, so `rr.FORBIDDEN_KEYS` (a union) gets it too. No committed result file
holds the key today; a Grep of `tests/research/` for `margin` in HR-2's worktree finds nothing. `params_facts`,
`arm_binding` and `BINDING_KEYS` gain `params_has_heating_rest`.

CTX-5's and CTX-7's committed rechecks were written without that key and are never regenerated, because they record
past code states. So `rr.LEGACY_BINDING_KEYS` (today's tuple) is added. The CTX-5 committed-file test
(`test_real_data_recheck.py:374`) accepts that set, and the regenerated heating-rest recheck must have the full new
set.

### 2.4 D4 (N4): a missing tenant hash blocks

One helper, `run_recheck_followup.tenants_differ(shas) -> bool`, returns True when any value is `None` or the
values are not all equal. `run_recheck_followup.main` and `run_heating_rest_check.main` both use it (exit 3, one
stderr line, nothing written), and the new `--baseline` check of D1 uses the same rule.

### 2.5 D5 (Eugene's question): a report-only loss explanation for the pipe episodes

A new offline tool explains, for every REAL-1 true pipe episode that the heating-rest recheck lost, why the rule
cleared it. It covers all nine losses and marks the four heating-season spans named in §1. It changes no rule,
constant or threshold.

It takes calibrated params from the production path, the way `run_real_data_recheck.run_arm` does
(`run_real_data_recheck.py:99-132`): one REAL-1 `run` in arm `no_config`, with `params` captured in memory from
`_read_tables` and never written. It then evaluates HR-1's own `_heating_explained` read-only on the stored
readings of the span.

Per span it writes only:

- channel keys;
- shares of samples (setpoint decided, outdoor decided, no demand data, not demanded among known, heating
  explained);
- the first explained time relative to the onset, in hours;
- dimensionless medians of `(air - setpoint) / margin` and `(outdoor - air) / margin`.

It writes no level and no `margin` value (ADR-047 D5). The committed result is
`tests/research/results/heating_rest_losses.{json,md}`.

### 2.6 N5, N7, N8: recorded, no code

- **N5**: `_limit_rest_spec` (`stuck_tolerant.py:603-623`) now finds the light key through
  `context.bindings`. A non-pipe binding whose light key is missing there would lose `limit_rest.light`. The runner
  builds plan and context from the same inventory, and two HR-1 tests pin the normal path. Accepted as a behaviour
  change outside the pipe case.
- **N7**: a pipe binding's context signature changes, so it recalibrates on its next qualifying run
  (`site_detection_runner.py:433-445`, at least `SITE_DETECTOR_MIN_CLEAN_WEEKS` clean weeks), not at deploy. This
  is intended, and goes on the decision card.
- **N8**: the 2.3 MB recheck JSON follows the earlier rechecks. `run_heating_rest_check.main` duplicates two blocks
  of `run_recheck_followup.main`, which is below the threshold. D4's shared helper removes one of them.

## 3. Tasks and the pull request

| task | owner | base | what |
|---|---|---|---|
| HR-3 | qa-engineer | agent/HR-2 | D1–D4: reasons, `margin`, `params_has_heating_rest`, tenant guard, pipe column; one tenant run; regenerate the six heating-rest result files |
| HR-4 | ml-engineer | agent/HR-3 | N6: one parametrised test for the three `None` returns, its own HR-1 test file |
| HR-5 | qa-engineer | agent/HR-4 | D5: the loss report; one tenant run |

The tasks are stacked in a line so that every review note ends up on one branch. **The pull request becomes
`agent/HR-5` into `main`.** It replaces `agent/HR-2` and holds HR-0 to HR-5. The merge still needs a green CI full
suite and Eugene's yes on the decision card. The tenant runs of HR-3 and HR-5 run one after the other, in the
foreground, never next to a full suite.

HR-4 is ml-engineer's: the tests cover its own HR-1 change in the test file that HR-1 created and listed in its
`files_scope`, and the brief names that owner. It changes no source file.

Nothing here touches `src/` except HR-4, which only reads it. No alerting switch changes. Single replica: not
affected.

## 4. Questions for Eugene

None block these tasks. HR-5's report feeds the existing ADR-055 decision card: are the heating-season losses
acceptable before the rule goes live?
