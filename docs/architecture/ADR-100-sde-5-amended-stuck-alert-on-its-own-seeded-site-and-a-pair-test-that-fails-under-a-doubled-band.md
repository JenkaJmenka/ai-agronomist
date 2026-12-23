# ADR-100: SDE-5 amended: the stuck alert comes from its own seeded site, and the pair test fails under a doubled band

- Status: proposed (2026-12-23)
- Goal owner: Eugene ("quality of the outcome first; choose the recommended option")
- Deciders: architect
- Amends: the test plan of ADR-099 (task `SDE-5` only). ADR-099 D1 to D7 are unchanged.
- Tasks: `SDE-5` in `.agents/tasks.json` (spec, acceptance, notes). `SDE-6` to `SDE-8` are unchanged.

## 0. What was read

Read on 2026-12-23: `tasks/done/worker-SDE-5.json`, `tasks/done/verifier-SDE-5.json`, and in the worktree
`.claude/worktrees/SDE-5` (branch `agent/SDE-5`, commit `45a1107a` by the reports):
`tests/api/test_detector_evidence_e2e.py`, `src/api/services/detector_evidence_service.py`,
`src/api/services/site_detection_runner.py:425-529`, `src/models/site_detection/stuck_tolerant.py`,
`src/models/site_detection/pair_checks.py:180-400`, `src/models/site_detection/residual_rule.py:126-186`,
`tests/models/test_site_detection_pair_checks.py:40-102`, `:148-150`, `:348-353`.
The architect has no shell: nothing below was run. Every figure quoted is the worker's or the verifier's
measurement of attempt 1, on that commit, on 2026-12-23.

## 1. What attempt 1 showed

1. **No stuck alert on the seeded site.** The runner decides `shadow` or `alerting` per detector kind from
   the per-week clean counts **summed over the kind's bindings at the site**
   (`site_detection_runner.py:504-523`). On the one seeded site the simulated canopy channel alone gives
   out-of-fold week counts `[2,3,2,3,3,1]` (median 2.5, above `SITE_DETECTOR_BUDGET_MEDIAN` 1.0), while the
   air and RH channels give `[0,0,0,0,0,0]`. So all three `stuck_tolerant` bindings are
   `shadow: budget not yet met`. The injected RH freeze **is** found (ch_03, spread 0.0, 146 samples), but
   as a shadow episode with no `anomaly_episodes` row, and both routes are keyed by that row.
   The detector behaves correctly: a kind that would alert about 2.5 times a clean week must not alert.
2. **The pair path works.** The real `pair_air_canopy` binding reaches `alerting`; mean residual and share
   beyond k agree with the stored evidence with difference 0.0.
3. **The share check was blind to a doubled band.** With a step of +3.0 the residual lies about twelve
   clean scales from the centre: the share beyond k, 2k and 3k is the same 0.966. Mutation 4(2) of the old
   acceptance passed unnoticed.

## 2. Decisions

### D1. The stuck alert is produced on a second seeded greenhouse whose inventory has no canopy channel

The module seeds two greenhouses of one tenant in one SQLite file, each run through `run_site_detectors`
with the default registered detectors:

- **pair site**: air, canopy, RH (as in attempt 1) with the canopy fault of D2; no RH freeze;
- **stuck site**: air and RH only, the same clean weeks, and the RH freeze of attempt 1 in the held-out week.

On the stuck site the kind's summed budget is that of the air and RH channels, which attempt 1 measured as
zero in every clean week, so the real calibration is expected to reach `alerting` and `write_alert_rows`
to write and link the alert row. The calibration of one `stuck_tolerant` binding reads only its own
channel (and a light channel, of which there is none on either site), so the params of ch_03 are expected
to be those measured in attempt 1.

| Option | For | Against | Choice |
|---|---|---|---|
| Second site without the canopy channel (chosen) | The whole production path for the stuck kind: real calibration, real `alerting` decision, real alert row and link, then both routes. `has_difference_view false` and `no_difference_view` are tested where they matter. No detector, threshold, switch or registry is touched | A second calibration run in the module (run time measured by the worker). The inventory is chosen by the architect knowing attempt 1's counts: stated here, not hidden | **yes** |
| Assert `shadow` on the one site, plus a unit-level `build_evidence` check on a detector-made evidence dict | One site, fast | The route is never asked about a stuck episode a detector persisted; it pins an accident of the simulated canopy noise (a later change of that helper or of the stuck detector breaks the test for no product reason); mutation "has_difference_view always true" is shown only at unit level | no |
| Link the shadow episode to a hand-made `anomaly_episodes` row | One site | A state production never writes: `write_alert_rows` links alert-mode episodes only. The test would pass on the wrong trigger (lessons.md) | no |
| Make the canopy channel quieter, or force the state / the budget constant | One site, alert row | Tuning data toward a result, or changing detector behaviour: forbidden by the goal and by rules/common.md 3 | no |

Not asserted: the `stuck_tolerant` state on the pair site. It is reported as measured, because it is a
property of the simulated canopy noise, not of the feature.

If the stuck site does not reach `alerting`, or the freeze has no linked alert row, the worker reports
the state rows and week counts and the task is blocked for the architect. No fallback is taken by the
worker.

### D2. The canopy fault is a linear ramp from 0 to +3.0, not a step

Over the same span as before (day 3 of the held-out week, 08:00 to 19:55) the canopy offset grows
linearly from 0.0 to the helper's +3.0. A ramp passes through every distance from the band, so the
episode holds samples between k and 2k scales whatever k and scale the calibration gives. No fault size is
tuned to a measured scale, and the end of the ramp is as far out as the step was, so the alert is still
expected.

| Option | For | Against | Choice |
|---|---|---|---|
| Ramp 0 to +3.0 (chosen) | Sensitive to a wrong band without knowing the band; also a realistic drift shape | The evidence numbers differ from attempt 1 (new measurement) | **yes** |
| A smaller step chosen between k and 2k scales (about +0.7 on the measured scale 0.231, k 2.0) | Simple | A size fitted to one measurement; near the detection limit (the rule needs 80 % of an hour beyond k), so the alert itself becomes fragile | no |
| Keep the step, drop the share check | No data change | The check Eugene asked for stays blind | no |

The test asserts its own sensitivity: at least one point of the episode lies on or beyond the served band
and inside the band of twice the half-width. If that fails, the task is blocked for the architect.

### D3. The served band is also compared with the stored band directly

Independent of the fault, in a test of its own (`test_real_pair_alert_series_band_is_the_evidence_band`):
the served `k` equals the stored `k`; the mean of `centre` over the episode's points equals
`clean_band_median`; the mean of `(upper - lower) / 2` divided by `k` equals `clean_band_scale`
(tolerance 1e-6). The evidence stores exactly these means over the same samples
(`pair_checks.py:331-335`) and the view serves `centre -/+ k * scale` (`:393-396`).

Why both D2 and D3: D3 catches a wrong band on any data but not a wrong residual-versus-band comparison;
the share check of D2 compares the residual with the band as the detector did. Split into two tests so
that the verifier's doubled-band mutation must fail **each** of them, which shows the share check is no
longer blind by itself.

### D4. Mutation 2 is stated in two forms

(2a) the band served at `centre -/+ 2k * scale` with `k` unchanged (the verifier's mutation of attempt 1);
(2b) `k` doubled in both the served `k` and the band. 2a must fail both series tests; 2b at least the band
test (by `k`).

### D5. Task bookkeeping

Only `spec`, `acceptance` and `notes` of `SDE-5` change. `files_scope`, `depends_on`, `base_ref`,
assignee and model are unchanged; `status`, `passes` and `attempts` are left as dispatch wrote them.
The FAIL of attempt 1 came from the plan, not from the work (the worker stopped as its acceptance told
it to). Whether that attempt should count is the orchestrator's and Eugene's call, not the architect's.

## 3. Not changed

Detectors, thresholds, budgets, alerting switches, the registry, the two routes, `src/` as a whole,
the shared test helpers, `SDE-6` to `SDE-8` and the delivery plan of ADR-099 D7.

## 4. Not verified by the architect

No command was run. Expected, not measured: that the stuck site reaches `alerting` (D1); that the ramp
still gives a linked pair alert over the fault and at least one point between the band and the doubled
band (D2); that the three band comparisons hold at 1e-6 (D3); the module's run time with two sites; that
ADR-100 is free on other branches.
