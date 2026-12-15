# ADR-048: `stuck_tolerant` and `pair_air_canopy` use the greenhouse's operational config (tasks `CTX-1` to `CTX-5`)

- Status: proposed (2026-12-11). Goal approved by Eugene, 2026-12-11
- Goal owner: Eugene
- Touches: ADR-030 §4 (detector protocol), §5 (clean weeks, lifecycle), §6 (`stuck_tolerant`), §7 (pair checks),
  §9 (shadow to alerts); ADR-047 (`REAL-1`, the measurement this plan answers); the ADR "`light` is a measured
  weather channel" (number 038 on `origin/main`, see §0)
- Tasks: `CTX-1` to `CTX-5` in `.agents/tasks.json`; `CTX-3T` (§7) and `CTX-4T` (§8) added on 2026-12-11;
  `CTX-6T`, `CTX-6`, `CTX-6R`, `CTX-7` (§9) added on 2026-12-11 after the `CTX-5` result. **§9 replaces D4 for
  `stuck_tolerant`.**
- Not changed here: `SITE_DETECTOR_ALERTING_ENABLED` and the kill switch (ADR-045 §5). Alerting of the two kinds
  stays Eugene's decision. The merge of this work needs his approval.

## 0. What was read, and where

The architect has no shell. Nothing was run. The tenant file was not opened.

- Code was read in `.claude/worktrees/REAL-1` (branch `agent/REAL-1`, `7d50cc9`). That branch starts at `dc17af5`
  and adds only files under `tests/research/`, so its `src/` is the tree of `origin/main` **as of `dc17af5`**.
- `origin/main` is now `81b2b93` (`.git/refs/remotes/origin/main`). The one commit range `dc17af5..81b2b93` was
  not read. Every task starts with a STEP 0 that checks the edit points by content.
- `REAL-1` is **not merged**: `agent/REAL-1` exists only locally (no `origin/agent/REAL-1`), the task is
  `in_review`, `passes: false`. Its result files were read in the worktree.
- **ADR numbers collide.** The main checkout (`claude/project-thread-jzpdws`) holds ADR-036 to ADR-047 of the
  release line (ADR-038 there is "a8 golden float tolerance"). `origin/main` holds a different ADR-036 to ADR-040
  (ADR-038 there is "`light` is a measured weather channel", which is the one the goal means, and which
  `src/vendors/channel_roles.py:8-9` cites). 048 is free in both. The collision itself is not solved here.
  *(Solved 2026-12-11: this branch's colliding ADRs are now ADR-049..054 — the "a8 golden float tolerance" ADR is
  ADR-052 — and every number of `origin/main` is unchanged; `ADR-NUMBERING-2026-12-11.md`.)*

## 1. What REAL-1 measured (the "before")

`tests/research/results/real_data_check.json` on `agent/REAL-1`, run 2026-12-11 on code `7925d76`, one upload of
the tenant_1 year file on an empty site, no stored operational config:

| detector | mode | true | false | unclear | total |
|---|---|---|---|---|---|
| `stuck_tolerant` | shadow | 41 | 364 | 13 | 418 |
| `pair_air_canopy` | alert | 41 | 19 | 58 | 118 |

Calibration used 8 clean weeks inside 2026-08-10 to 2026-11-09 for every binding.

Three facts from the same file that limit what this plan can do. They are stated before any task runs:

1. **Only 32 of the 418 `stuck_tolerant` episodes sit at the edge of the channel's range** (`level_position`
   `at_max` 16, `at_min` 16; all on `humidity` and `measured_hd`; all 32 have the verdict `false`, rule S3). They
   are the longest episodes (up to 164 h), but change 3 can remove at most these 32. The other humidity and
   humidity-deficit episodes rest `inside` the range.
2. **The pipe temperatures give 115 episodes, 99 of them `false`**, all `inside`. None of the three approved
   changes is aimed at them. Change 2 may move them (other dwell values per season); nothing here promises it.
3. **The `pair_air_canopy` detector already keeps a normal gap per hour of day** (24 UTC buckets, centre and
   scale, `residual_rule.py:62-89`; pinned by `test_air_canopy_ignores_the_normal_hourly_gap`,
   `tests/models/test_site_detection_pair_checks.py:248`). With a fixed `day_window`, "day" and "night" are sets
   of those hours. So change 1 cannot add a day/night *centre* that is not there already. D3 says what it adds.

## 2. The gap in the goal: the detectors cannot see the config

A site detector gets `plan(bindings)`, `calibrate(bound, clean_frames_by_week)` and
`detect(bound, frame, params)` (`contracts.py:86-109`). It never sees the operational config, the quantity of its
bound channel after `plan`, or any channel outside `bound.channels`: the runner loads and passes the bound
channels only (`site_detection_runner.py:241-243`, `:355-362`, `:651-664`).

The runner is `src/api/services/site_detection_runner.py`, owner **backend-engineer**. The goal names tasks for
ml-engineer only. The edit point has an owner, so this is not a stop: one backend task (`CTX-4`) is planned by
the ownership table. Without it the three detector changes are dead code in production.

## 3. Decisions

### D1. How the context reaches a detector

- `SiteContext` (new, `contracts.py`): `day_window`, `season_map`, `setpoints` (each `None` when absent or
  malformed) and the site's `bindings`. Plain values. Built by a pure function in `src/models/site_detection/`
  from the **stored** config document and the bindings, so the backend only fetches the row.
- `Bound` gets `context_channels: Tuple[str, ...] = ()`: channels a detector wants to *read* without being bound
  to them (the light channel). `plan` sets it. The runner loads them; they never count for clean-week coverage,
  for `suspended`, or as episode channels.
- `Episode` gets `shadow_only: bool = False`: this episode must never be an alert (D4).
- A detector that sets the class attribute `accepts_site_context = True` is calibrated with
  `calibrate(bound, frames, context=...)`. The runner tests `is True`, so every other kind and every test double
  is called exactly as today.
- **`detect` keeps its signature.** Everything detection needs is frozen into `params` at calibration. A band
  learned under one day window is then never applied under another.
- A detector that accepts context exposes `context_signature(bound, context)` and stores the same value in
  `params["site_context_signature"]`. The runner recalibrates a binding when the two differ, also without new
  clean weeks. Without this, a config saved by the operator (or this release itself) would not take effect until
  4 more clean weeks exist (`site_detection_runner.py:331`).

| Option | For | Against | Choice |
|---|---|---|---|
| Context into `calibrate` only, frozen in `params`; opt-in attribute (chosen) | `detect` and all stored params keep working; psychrometric and redundant checks and all fakes untouched | A config change needs a recalibration: the signature rule above | **yes** |
| Context into `calibrate` and `detect` | Config changes act at once | Bands learned under the old window are applied under the new one; every detector and fake changes signature | no |
| Detector reads `OperationalConfigStore` itself | No runner change | `src/models/site_detection/` imports no database or store (`contracts.py:3-5`); the store is a per-process cache and returns code defaults for a site with no config (`operational_config_store.py:81-92`) | no |

### D2. What "no config" means, and the fallback

"Config" is the stored `operational_config.config_json` row of the scope, read from the database on every run
(the runner keeps nothing between calls). It is **not** `OperationalConfigStore.get()`, which fills in the tomato
profile, a 6 to 22 day window and the default season map for every site. Using those defaults would let a
northern-hemisphere season map and a typed day window drive a site that never set them.

Each part falls back on its own:

| Missing | Behaviour |
|---|---|
| No stored row, or `day_window` absent or malformed | Pair band as today (24 hourly centres and scales) |
| No stored row, or `season_map` absent or malformed | One calibration over all clean weeks, as today |
| No usable channel of quantity `global_radiation` or `par` | No light explanation |
| No stored humidity band that reaches 100 | No setpoint explanation |
| None of the above present | Params and episodes are equal to today's, key for key (pinned by tests in `CTX-2`, `CTX-3`) |

`day_window` hours are compared with the **UTC** hour, as `band_breach_detector.py:48-56`, `:123-124` already
does. This ADR keeps that convention and does not fix it.

Consequence for production: changes 1 and 2 act only at a greenhouse that has a saved config. Whether gh_A has
one was not read (no access). The light rule of change 3 needs no config.

### D3. Change 1: `pair_air_canopy`, a day band and a night band

With a valid `day_window`, the standardised residual becomes
`z = (gap - centre[hour]) / scale[regime of hour]`:

- `centre[hour]`: as today, the median clean gap of that UTC hour.
- `scale[day]`, `scale[night]`: the robust spread (1.4826 x MAD) of the clean gap around its hourly centre,
  pooled over the hours of the regime, with today's floor (`RESIDUAL_RULE_SCALE_FLOOR_FRACTION`).
- The stored `hour_scale` keeps its shape (24 centres, 24 scales; the scales now hold two distinct values), so
  `detect`, `standardise` and every reader are unchanged. `k` and the window are calibrated on the out-of-fold
  `z` of the same form, against the same budget.
- `params["regime"]` records the day window used and, per regime, the normal gap (median) and its spread; each
  episode's evidence says `regime` (`day` or `night`, by where most of its samples lie).

| Option | For | Against | Choice |
|---|---|---|---|
| Hourly centre, one spread per regime (chosen) | Keeps the diurnal shape the detector already learned; the spread of a quiet night hour is no longer estimated from that hour alone (a tiny hourly scale turns a small night offset into a large `z`); the regime is the operator's own control regime | Hours whose own scale was above the regime's become more sensitive; the net effect on tenant_1 is not known before `CTX-5` | **yes** |
| Two buckets only: one centre and one spread for day, one for night | The literal reading of the goal; simplest to explain | Throws away the hourly centre: the sun-driven shape of the day gap goes into the day spread, the day band widens, and real daytime offsets can be lost. The goal forbids lowering the true count without a reason | no |
| Leave the band, since hours already imply day and night | No risk | Does not use the config; ignores the approved change | no |

Only `AirCanopyPairCheck` accepts context. `pair_psychrometric` and `pair_redundant` behave as today.

### D4. Change 2: calibration per season; a season without its own calibration never alerts

Applies to both detectors, through one shared helper.

- The season of a clean week is the season of its Thursday (week start + 3 days, UTC month through `season_map`).
- With a valid `season_map`, `calibrate` runs once per season on that season's clean weeks and once on all weeks
  ("pooled", which is today's calibration). The pooled params stay at the top level of `params`, so every reader
  of today's keys keeps working; the per-season params sit under `params["seasonal"]`.
- A season is **calibrated** when its own params are usable, which needs at least
  `SITE_DETECTOR_MIN_CLEAN_WEEKS` (4) clean weeks of that season, as any calibration does (ADR-016 §4.2).
- `detect`: an episode belongs to the season of its onset. In a calibrated season it comes from that season's
  params. In any other season it comes from the pooled params and carries `shadow_only = True`; with no usable
  pooled params that season writes nothing. Evidence says `season` and `calibration` (`season` or `pooled`).
- The runner writes a `shadow_only` episode with `mode='shadow'` whatever the binding's state. It therefore gets
  no `anomaly_episodes` row and does not count toward demotion.
- Clean weeks are selected **per season** (the newest ones of each), not the newest overall: with today's
  newest-8 rule every week came from August to early November.
- The out-of-fold budget of the runner is unchanged and counts every episode, `shadow_only` or not. That is the
  conservative side: it can keep a binding in shadow longer, never promote it sooner.

The goal says "a season with no clean week". This ADR reads it as "a season with fewer than 4 clean weeks": one
to three weeks cannot be calibrated on, and guessing from them would be less safe than shadow. If Eugene wants
the literal reading, it is one sentence in `CTX-1`.

Limits, stated plainly:

- With the default map, October to April is one season. Tenant_1's winter clean weeks would be October and early
  November plus any clean week of January to April. Whether that removes the November to December block of
  REAL-1 is not known; `CTX-5` measures it. A finer map is the operator's to set.
- At a season change an episode can appear twice (once per season's params). At most one such pair per change.
- Calibration cost rises about (seasons + 1) times. REAL-1's whole run took 111 s; `CTX-5` reports the new time.

| Option | For | Against | Choice |
|---|---|---|---|
| Per-season params, pooled fallback in shadow (chosen) | An uncalibrated season still shows what the detector would say, and cannot alert | Three calibrations instead of one; nested params | **yes** |
| No detection at all in an uncalibrated season | Simplest | The goal says "stay in shadow", not "stay silent"; Eugene loses the shadow evidence | no |
| Whole binding to shadow while any season is uncalibrated | No per-episode mode | A site with a good summer calibration could never alert in summer | no |
| Season as a model input (month term in the band) | One calibration | A new model, not the approved change | no |

### D5. Change 3: `stuck_tolerant` and a rest at saturation

Scope of "physical limit": the **saturation state of air**, which two quantities show as a hard stop:
`relative_humidity` at 100 (only when the channel's unit is `%`) and `humidity_deficit` at 0. One table in
`src/config.py`, keyed by inventory quantity. Relative humidity at 0 is not in it: that is not a state a
greenhouse rests in. This is the first number per quantity in this detector (ADR-030 §6 had none). It is a
physical constant, not a threshold tuned to data, and it is used only together with an explanation.

A flat window whose median lies within `dwell_width` of that level is **not flagged** (treated like a dwell
value, `stuck_tolerant.py:229-234`) when one of two explanations holds:

- **Light.** A usable channel of quantity `global_radiation` or `par` exists. Over the current rest (the run of
  consecutive samples at the level, up to now) most light samples are dark: the dark share is at least 0.5, and
  light is known for at least half of the rest. "Dark" is at or below a level learned from the light channel's
  own clean weeks (its 10th percentile plus its noise floor); no radiation value is typed.
- **Setpoint range.** The stored humidity band in force at that hour (day or night by `day_window`; the day band
  when there is no night band or no window) has an upper bound of 100 or more: the operator runs the house up to
  saturation on purpose.

Why "most of the rest so far" and not "the trailing window is dark": saturation outlasts sunrise by an hour or
two every morning. A window rule would open a new short episode each dawn and could *raise* the count. With the
rest rule a night at saturation is never flagged, and a rest that goes on through a full day of light is flagged
from the moment light outweighs dark.

Risks, stated before measuring:

- In winter the nights are longer than the days, so a rest at 100 % that lasts for days stays "mostly dark" and
  is never flagged by this detector. A probe frozen at exactly 100 % is then left to the exact `stuck_fault`
  rule, which did flag those spans in REAL-1 (`old detectors in span: stuck_fault`). The REAL-1 worker read the
  long ones as "unclear, not false". This plan removes them from `stuck_tolerant` and says so.
- The setpoint explanation will rarely apply: every crop profile in `src/config.py:2201-2229` ends below 100.
- All 32 episodes this can remove are `false` by the REAL-1 rules, so it cannot lower the true count there.

| Option | For | Against | Choice |
|---|---|---|---|
| Saturation level + explanation over the rest so far (chosen) | Uses what the site has; no dawn artefacts; falls back cleanly | A winter freeze at 100 % is not seen by this detector | **yes** |
| Add 100 and 0 as dwell values always | Simplest, removes all 32 | The goal asks for an explanation; a site without light or config would silently change | no |
| Explanation per trailing window | Local, simple | A new episode every morning (above) | no |
| Night by `day_window` as the explanation | Needs no light channel | The day window is a setpoint schedule, 6 to 22 by habit, not darkness; the goal names the setpoint *range* and the light channel | no |

### D6. The acceptance measurement (`CTX-5`)

The REAL-1 run has no stored config (empty scratch database), so a plain re-run would show change 3's light
rule only. `CTX-5` therefore runs the same production path (one upload, read the tables, the fixed REAL-1 rules
of ADR-047 D4, unchanged) in five arms, each on its own scratch database:

| Arm | Stored config before the upload | Shows |
|---|---|---|
| `before` | none; **not run**: the committed REAL-1 file | the reference |
| `no_config` | none | the light rule alone; and that `pair_air_canopy` is unchanged without config |
| `day_window_only` | a document with `day_window` only | change 1 |
| `season_map_only` | a document with `season_map` only | change 2 |
| `full` | the whole document | all three |

The document is the file named by `REAL_CHECK_OPERATIONAL_CONFIG` when set, else the code default
(`default_operational_config()`), and the report says which. The default is **not** tenant_1's real config.

Per arm and detector the report gives true, false, unclear and total per mode, and for every REAL-1 `true`
episode whether an episode of the same binding still overlaps it. Each lost one is listed with the first arm in
which it disappears (that names the change) and a reason. A lower true count with an unexplained loss fails the
task. One limit is stated in the report: the REAL-1 rules compare an episode with neighbouring days that hold no
other episode, so removing episodes can change the verdict of an episode that did not itself change; those are
listed apart.

Owner: `tests/research/product/` and `tests/research/results/` have no ml-engineer row for this work; the table
gives `tests/` to qa-engineer, and an acceptance measured by someone other than the implementer is the better
check. New files only; REAL-1's modules are imported, not edited.

## 4. Tasks and order

One stack, one pull request (`agent/CTX-5` into `main`), each task based on the branch of the one before:

| Task | Owner | What | Base |
|---|---|---|---|
| `CTX-1` | ml-engineer | `SiteContext`, `Bound.context_channels`, `Episode.shadow_only`, day/season helpers, per-season calibrate and detect helpers, signature | `origin/main`, after `REAL-1` is merged |
| `CTX-2` | ml-engineer | `pair_air_canopy`: regime band (D3), per season (D4) | `agent/CTX-1` |
| `CTX-3` | ml-engineer | `stuck_tolerant`: saturation rest (D5), per season (D4), constants in `src/config.py` | `agent/CTX-2` |
| `CTX-4` | backend-engineer | Runner: stored config, context, context channels, per-season clean weeks, `shadow_only` mode, signature recalibration | `agent/CTX-3` |
| `CTX-5` | qa-engineer | The five-arm real-data check and its report | `agent/CTX-4` |

**What must come first: `REAL-1`.** `CTX-5` imports its modules and reads its result file. `CTX-1` therefore
depends on `REAL-1`, so that the whole stack is cut from an `origin/main` that contains it. `dispatch.sh:142`
tests `git merge-base --is-ancestor agent/REAL-1 origin/main`: a squash merge of REAL-1 would never satisfy it.

Tests travel with their change (new test files named in each `files_scope`). No task edits an existing test; a
red existing test is reported, not changed.

## 5. Consequences

- A greenhouse with a saved config gets a day and a night spread for the air-canopy gap and a calibration per
  season; a season it has not yet seen clean stays in shadow.
- A greenhouse with a light sensor no longer gets `stuck_tolerant` episodes for nights at saturation.
- A greenhouse with neither behaves as today.
- `params` of the two kinds become nested when a season map is stored. The API and the LLM pack do not read
  `params` (only the runner and the research harness do); `CTX-4` STEP 0 re-checks that on the current tree.
- After the deploy every binding of the two kinds whose context signature differs from the stored one
  recalibrates once on its next run. Its state is decided again from the new out-of-fold budget, as after any
  recalibration; a sticky "shadow: over budget" is re-decided too.

## 6. Open points for Eugene

1. **Backend task.** `CTX-4` is needed and was not in the goal's list of owners (§2).
2. **gh_A's stored config.** If production has no saved config, changes 1 and 2 do nothing there until one is
   saved. For a truer `CTX-5`, export the real document and name it in `REAL_CHECK_OPERATIONAL_CONFIG`.
3. **"No clean week" is read as "fewer than 4"** (D4).
4. **Change 3 reaches at most 32 of 418 episodes on this file; the pipes' 99 false episodes are not addressed**
   (§1). Recommendation: decide on a fourth change only after `CTX-5`, from its per-channel table.
5. **A probe frozen at 100 % in winter** is left to the exact `stuck_fault` rule (D5).
6. **Day window in UTC** (D2). A site far from UTC needs its window entered in UTC hours, as for band breach.
7. **ADR numbers collide** between the checkout branch and `origin/main` (§0).
8. Not read: `origin/main` at `81b2b93`. Not run: anything.

## 7. Addendum, 2026-12-11: the pinned `calibrate` signature (task `CTX-3T`)

Eugene approved the stack on 2026-12-11 06:36. The text above is left as decided; this section corrects one
sentence of §4 and adds one task.

**What happened.** §4 says "No task edits an existing test". That was wrong for one test, and the architect had
not checked it. `tests/models/test_site_detection_stuck_tolerant.py::test_calibrate_signature_has_no_fault_input`
(`:367-373`, read in `.claude/worktrees/CTX-3`) pins `StuckTolerantDetector.calibrate` to exactly
`[self, bound, clean_frames_by_week]`. D1 gives a kind that accepts context the signature
`calibrate(self, bound, clean_frames_by_week, context=None)`. The `CTX-3` worker implemented STEP 1 and STEP 2
(commit `b3913b8` on `agent/CTX-3`), measured `1 failed, 77 passed` on the files of its third criterion, changed
neither the test nor the spec, and parked the work with the revert `e9ab48a`. The verifier returned FAIL on an
empty diff. Both were right. D1 stands: the test follows it.

**Other pins, checked by reading `.claude/worktrees/CTX-3` (tree of `agent/CTX-2`).** A search of `tests/` for
`inspect.signature` and of `tests/api/test_site_detect*.py` and `tests/research/product/` for signature or call
pins found one more in the area: `tests/models/test_site_detection_residual_rule.py::
test_calibrate_k_signature_has_no_fault_input` (`:218-222`). It pins `calibrate_k`, which no task of this plan
changes (`CTX-2` added a keyword to `out_of_fold_z` only, and passed with that file green). No test pins the
`calibrate` of a pair check, `select_clean_weeks`, or anything in the scope of `CTX-4` or `CTX-5`. One test, one
task.

**Decision 1: one qa-engineer task, `CTX-3T`, on a branch from `agent/CTX-2`, changes only that test.** The test
keeps its name, place and intent (calibration takes clean data only, no fault or label input) and ties the
signature to the D1 opt-in:

- `StuckTolerantDetector.accepts_site_context is True`: the parameters are exactly
  `[self, bound, clean_frames_by_week, context]`, and `context` defaults to `None`;
- otherwise: exactly `[self, bound, clean_frames_by_week]`, as today;
- in both cases no parameter name contains `fault`, `inject`, `event`, `label` or `test` (the words the
  `calibrate_k` pin already uses).

**This differs from the goal's wording** ("pin `[self, bound, clean_frames_by_week, context]`") in one respect:
the four-name list is required only once the detector declares the opt-in. Reason: on `agent/CTX-2` the detector
has three parameters, so an unconditional four-name pin is red on the task's own branch. The qa worker could not
pass its Stop gate and its verifier could not see the test pass. After `CTX-3` the conditional form pins exactly
the list the goal names. It is not a form that accepts both: each state of the attribute has one exact list, and
the attribute without the parameter, or the parameter without the attribute, fails (mutation checks of `CTX-3T`).

| Option | For | Against | Choice |
|---|---|---|---|
| Pin tied to `accepts_site_context`, base `agent/CTX-2` (chosen) | Green before and after `CTX-3`; tests the D1 contract (attribute and parameter go together); `CTX-3`'s diff stays inside its `files_scope` | One `if` in a test; the three-name branch is unused once `CTX-3` is merged | **yes** |
| Unconditional four-name pin, base `agent/CTX-2` (the goal's wording) | Shortest test | Red on its own branch until `CTX-3` lands: no Stop gate, no verifier PASS | no |
| Unconditional pin on `agent/CTX-3` with `b3913b8` restored first (the exact `REL-M2` / `PR-16T` shape) | Shortest test; a true fast-forward afterwards | Someone must restore the WIP on `agent/CTX-3` before the qa task; `CTX-3`'s own diff then holds a file outside its `files_scope` (the problem of ADR-043 §4) | no |
| Add the test file to `CTX-3`'s `files_scope` | No second task | ml-engineer edits an existing qa-engineer test; not what was approved | no |
| `with_context()` or another way that keeps three parameters | Test untouched | Reopens D1 after two tasks passed on it | no |

**Decision 2: `CTX-3` continues from its WIP.** `base_ref` becomes `agent/CTX-3T` and `depends_on` gains
`CTX-3T`. The worker restores `b3913b8` with `git revert e9ab48a`, checks it against STEP 1 and STEP 2, and adds
STEP 3 (the new test file). It does not write the implementation again. With the new base, the verifier's diff
`agent/CTX-3T...HEAD` holds `CTX-3`'s three files and not the qa test.

**Order.** `CTX-3T` worker, verifier PASS; then the orchestrator merges `agent/CTX-3T` into the `CTX-3` worktree;
then `CTX-3` worker and verifier. **That merge cannot be a fast-forward**: `agent/CTX-3` already holds `b3913b8`
and `e9ab48a` on top of `agent/CTX-2`. It is a merge commit (`git merge --no-ff --no-edit agent/CTX-3T`); the two
sides touch different files. `CTX-4` keeps `base_ref: agent/CTX-3`, which then contains `CTX-3T`; the one pull
request carries the test change.

**Decision 3: a malformed night humidity band does not reach saturation.** The `CTX-3` spec covered a night band
that is `None` or absent (it takes the day band's answer). The worker chose, for a night band that is present but
not two finite numbers with `lo < hi`: `night_reaches = False`. Accepted: a band nobody can read is no evidence
that the operator runs the house to saturation, and "no explanation" is today's behaviour. `CTX-3` now states it
and pins it in `test_setpoint_band_that_reaches_saturation_explains_the_rest`.

**Not changed by the architect:** `status` and `attempts` of `CTX-3` (`failed`, 1). The FAIL came from the
plan's contradiction, not from the work; whether that attempt is given back is the orchestrator's or Eugene's
call. `dispatch.sh` accepts a worker run at 1.

**Not read, not run.** The architect has no shell. `b3913b8` was not read (the worktree is on `e9ab48a`, whose
tree equals `agent/CTX-2`); what it contains is the worker's report. The commit ids are from
`.git/logs/refs/heads/agent/CTX-3`. `CTX-3T`'s mutation check 7 runs the new test against the files of `b3913b8`
before `CTX-3` is dispatched.

**Found while reading, not solved:** a second file `ADR-048-site-detectors-use-the-greenhouse-operational-config.md`
is in this directory. It describes tasks `SC-1` to `SC-5` and a different D1 (`with_context`); no such task is in
`.agents/tasks.json`. It reads as a draft of an earlier run. This file (tasks `CTX-1` to `CTX-5`) is the one in
force. Eugene or the orchestrator decides whether the other is removed.

## 8. Addendum, 2026-12-11: the two-argument `calibrate` spy (task `CTX-4T`)

Same pattern as §7, under the same approval (Eugene, 2026-12-11 06:36). D1 stands; one existing test follows it.

**What happened.** `tests/research/product/test_site_run_detector.py` replaces `StuckTolerantDetector.calibrate`
(`:80`) by the spy `stuck_cal_spy(self_, bound, frames)` (`:67-75`), which records the weeks the calibration sees
and calls the real method. The class has `accepts_site_context = True` since `CTX-3`, so the runner of `CTX-4`
(commit `b9b450e`, `site_detection_runner.py:283-286`) calls it with `context=ctx`, as D1 says. The worker
measured `TypeError` in the module fixture: 8 errors and 2 passed, against 10 passed on `agent/CTX-3`. It changed
neither the test nor D1 and reported blocked. That was right. §7 said that no test pins anything in the scope of
`CTX-4`: its search looked for signature pins (`inspect.signature`), not for replaced methods. That was the gap.

**Decision 1: one qa-engineer task, `CTX-4T`, on a branch from `agent/CTX-3`, changes two lines of that spy.**
It takes `context=None` and passes it to the real `calibrate` as `context=context`. What it records is unchanged.

| Option | For | Against | Choice |
|---|---|---|---|
| Named `context=None`, passed on (chosen) | The real detector gets the greenhouse's context under the spy, as in production; the next signature change still fails loudly | None found | **yes** |
| `*args, **kwargs` on the spy | Never breaks again | Hides the next signature change, which is what a spy on a real method should show | no |
| Take `context` and drop it | Two lines as well | The test would calibrate without the context that production passes | no |
| The runner inspects the signature before it passes `context` | No test change | Reopens D1 (`is True` on the attribute, nothing else) after three tasks passed on it | no |
| Add the test file to `CTX-4`'s `files_scope` | No second task | backend-engineer edits a qa-engineer test | no |

**Decision 2: `CTX-4` keeps `b9b450e`.** `base_ref` becomes `agent/CTX-4T`, `depends_on` gains `CTX-4T`, and its
third criterion now runs the blocked test file. Order: `CTX-4T` worker and verifier PASS; the orchestrator runs
`git -C .claude/worktrees/CTX-4 merge --no-ff --no-edit agent/CTX-4T` (a merge commit: `agent/CTX-4` holds
`b9b450e` on top of `agent/CTX-3`); then the `CTX-4` worker re-measures and its verifier judges
`agent/CTX-4T...HEAD`, which holds `CTX-4`'s three files only.

**Limit of `CTX-4T`'s own run.** On `agent/CTX-3` the runner passes two arguments, so the file is green before and
after the edit. That the edit removes the error is checked by the `CTX-4T` verifier in a scratch copy with the two
runner files of `b9b450e` (and, with the old test file put back, that the error is reproduced), and finally by
`CTX-4`'s criteria after the merge. A failure there that does not name `context` is a finding about `b9b450e`,
not about `CTX-4T`.

**Other spies, stubs and pins.** Searched with the Grep tool over `tests/` of `.claude/worktrees/CTX-4` for
`setattr` / `patch.object` / assignment on `calibrate` or `detect`, every use of `StuckTolerantDetector` and
`AirCanopyPairCheck`, `inspect.signature`, and replacements of the runner's private functions and of
`select_clean_weeks`:

- the spy above is the only replacement of `calibrate` or `detect` of the two kinds;
- `tests/api/test_drift_watch_spec_version.py:196` patches `DriftWatch.calibrate`, another class;
- the two-argument fakes (`tests/api/test_site_detection_runner.py:146`,
  `tests/models/test_site_detection_contracts.py:144`) have no `accepts_site_context`, so D1 calls them as before;
- no test replaces `_calibrate_binding_sync`, `_detect_sync`, `_calibrate_detector` or `select_clean_weeks`.

The `CTX-4T` worker repeats the search and reports every hit.

**`CTX-5`, checked for the same trap.** It adds five new files and changes nothing existing, so no existing spy or
pin can turn red through it; scope, base and dependencies are unchanged (`agent/CTX-4` will contain `CTX-4T`).
One gap of the same kind was found and closed in its spec: it must report, per binding, whether params hold
`regime`, `seasonal` and `limit_rest`, but REAL-1's `run()` returns only the keys of `_REPORTABLE_PARAMS`
(`real_data_check.py:953-966`, `site_run_detector.py:112-116`) and deletes its database, and REAL-1's module may
not be edited. The spec now takes those booleans through a wrapper on `run_real_data_check._read_tables`, the same
way it already wraps `_upload`.

**Not changed by the architect:** `status` and `attempts` of `CTX-4`. **Not run:** any test or git command; commit
ids are from `.git/logs/refs/heads/agent/CTX-3` and `agent/CTX-4`.

## 9. Addendum, 2026-12-11: after `CTX-5`, `stuck_tolerant` does not calibrate per season (tasks `CTX-6T`, `CTX-6`, `CTX-6R`, `CTX-7`)

Eugene chose option A on 2026-12-11 10:01, after reading the `CTX-5` result. The text above is left as decided;
this section replaces D4 **for `stuck_tolerant` only** and adds four tasks on top of the stack.

### 9.1 What `CTX-5` measured

`tests/research/results/real_data_recheck.md` on `agent/CTX-5` (`9929c5d`), verifier PASS, tenant_1, one upload
per arm. **The stored document was the code default, not gh_A's saved config** (`config_source: code default`).

| arm | `stuck_tolerant` (shadow) true / false / unclear / total | `pair_air_canopy` (alert) true / false / unclear / total |
|---|---|---|
| before (REAL-1) | 41 / 364 / 13 / 418 | 41 / 19 / 58 / 118 |
| `no_config` | 33 / 357 / 21 / 411 | 41 / 19 / 58 / 118 |
| `day_window_only` | 33 / 357 / 21 / 411 | 26 / 5 / 47 / 78 |
| `season_map_only` | 49 / 509 / 54 / 612 | 28 / 0 / 39 / 67 |
| `full` | 49 / 509 / 54 / 612 | 23 / 3 / 36 / 62 |

- `pair_air_canopy` got quieter (false 19 to 3) and lost 20 REAL-1 true episodes in `full`, each with a reason.
- `stuck_tolerant` got **worse**, and only in the two arms with a season map: 194 more episodes than REAL-1
  (612 against 418), 145 of them false (509 against 364). *(Corrected on 2026-12-15, ADR-071 §5: this
  sentence said "194 more false episodes", against the table above.)* With a season map every binding was calibrated on 16 clean weeks (2026-03-16 to 2026-11-09), summer
  and winter both usable. Without one: 8 weeks, as in REAL-1.
- In `no_config` all 41 REAL-1 true `stuck_tolerant` episodes still have an overlapping episode
  (`true_still_covered` 41, lost 0), but the true count is 33: the light rule removed 7 episodes, and 8 episodes
  with an unchanged span changed verdict (the REAL-1 rules compare with neighbouring days; limit stated in the
  report). Which 8, and from which verdict, is not in the Markdown; `CTX-7` lists them.

### 9.2 Decision 1 (Eugene): one pooled calibration for `stuck_tolerant`

- `stuck_tolerant` keeps the saturation-rest rule (D5) and loses the per-season calibration (D4): one
  calibration over the clean weeks it is given, as before `CTX-3`. Its params have no `seasonal` and no
  `pooled_usable` key, its episodes are never `shadow_only` and carry no `season` / `calibration` evidence.
- `pair_air_canopy` keeps D3 and D4 unchanged.
- The `SiteContext` contract (D1) is unchanged: `stuck_tolerant` still takes `context=` and reads the bindings,
  the setpoints and the day window from it for D5. It does not read `season_map`.
- Its context signature is the digest of the `limit_rest` rule alone. A season map saved or edited by the
  operator no longer recalibrates `stuck_tolerant`. For a context without a season map the digest is the same
  value as before (the helper drops `None` parts, `site_context.py:226-232`).

Consequence, stated because D4 promised the opposite: **a `stuck_tolerant` episode in a season the site has
never seen clean is no longer forced to shadow.** That is the behaviour before ADR-048. `stuck_tolerant` is
`True` in `SITE_DETECTOR_ALERTING_ENABLED` (`src/config.py:3011-3016`); in every arm of `CTX-5` its bindings are
`shadow: budget not yet met`. Whether it may alert stays Eugene's decision at the kill switch.

### 9.3 Decision 2: the runner must stop handing per-season weeks to `stuck_tolerant` (task `CTX-6R`)

**This is an addition to the goal, which named an ml-engineer task only.** Found by reading
`site_detection_runner.py:385-415` on `agent/CTX-5`: for *every* kind that accepts context the runner selects
the newest `max_weeks` clean weeks **of each season** when a season map is stored (`:388-406`). That is where
the 16 weeks come from. If only the detector changes, `stuck_tolerant` with a season map is calibrated on one
pool of 16 weeks from March to November. That pool was never measured: in `CTX-5` both seasons were usable, so
the pooled params were never used for detection. It is neither REAL-1 (8 weeks) nor the 612-episode arm.

| Option | For | Against | Choice |
|---|---|---|---|
| Opt-in class attribute `calibrates_per_season = True` on `AirCanopyPairCheck`; the runner selects per season only for such a kind (tested with `is True`, like `accepts_site_context`) | `stuck_tolerant` with a season map gets exactly the weeks it gets without one: the measured `no_config` behaviour, and "ignores season" is true end to end. A future kind that forgets the attribute gets today's weeks, not a silently wider pool. The upload gets faster again for the six `stuck_tolerant` bindings | One backend task (`src/api/`), one more attribute in the D1 contract | **yes** |
| Detector only: pool whatever weeks the runner hands over | No backend task; the literal task list of the goal | Unmeasured 16-week pool; a season map still changes `stuck_tolerant`; the success test of `CTX-7` would rest on nothing measured | no |
| Detector trims to the newest 8 of the weeks it is given | No backend task; reproduces the first calibration | The runner's own rule is `max(8, used + 4)` weeks (`:385`), which the detector cannot know; `clean_weeks_used`, `calibrated_from` and the out-of-fold budget would describe 16 weeks while 8 were used | no |
| Opt-out attribute (per season unless a kind says no) | No edit to the fake detector of `CTX-4`'s test | The unsafe default is the one a new kind gets by forgetting | no |

The runner is backend-engineer's by the ownership table; the edit point has an owner, so this is not a stop.
`CTX-6R` also gives the accepting fake of `tests/api/test_site_detection_runner_context.py` the attribute for
`test_clean_weeks_are_selected_per_season`; that file is `CTX-4`'s own test file and is in the task's scope.

### 9.4 Decision 3: the review note of `CTX-2` (UTC hour of the regime centre) goes into `CTX-6`

The `CTX-2` verifier noted that `params["regime"][day|night]["centre"]` reads `pooled.index.hour`
(`pair_checks.py:442`) without the UTC conversion that `hour_scale` and `regime_scale` apply.

What reading shows: `pooled` is built from `self.residual(...)`, which builds its index with `_column`
(`pair_checks.py:93-101`: `pd.to_datetime(frame.index, utc=True)`). So for `AirCanopyPairCheck` the index is
already UTC and the value is, by reading, **not wrong today**; it is right only through a property of another
function. The note is applied as: the conversion is made explicit at the three places that hand index hours to
`is_day` (`pair_checks.py:442`, `:473`, `stuck_tolerant.py:491`, all the same pattern), and one test pins the
centre for a clean frame with a non-UTC tz-aware index. The worker reports whether that test fails on the
unchanged code; the architect expects that it does not. It is in `CTX-6`, not a task of its own: `CTX-6` edits
both files anyway, and Eugene wants review notes in the same pull request.

### 9.5 Decision 4: tests that pin what changes

Searched with the Grep tool over `tests/` of `.claude/worktrees/CTX-5` for `seasonal`, `season_map`,
`shadow_only`, `site_context_signature`, `accepts_site_context` and `context=`:

| Test | Pins | Answer |
|---|---|---|
| `tests/models/test_site_detection_stuck_context.py` `:289-310`, `:313-338`, `:341-359` | `seasonal` params, `shadow_only`, a signature that differs with a season map | `CTX-3`'s own test file (ml-engineer wrote it, it was in that task's scope): rewritten in `CTX-6`, same file |
| `tests/api/test_site_detection_runner_context.py::test_clean_weeks_are_selected_per_season` (`:411-424`) | per-season weeks for any accepting fake | `CTX-4`'s own test file: the fake gets the attribute in `CTX-6R` |
| `tests/research/product/test_real_data_recheck.py:335-337` | `any(params_has_seasonal)` over **all** bindings of arm `full` on a synthetic file | qa-engineer's file. It stays green only if the synthetic file's `pair_air_canopy` binding is calibrated; that was not provable by reading. **Task `CTX-6T` first** narrows the assertion to the `pair_air_canopy` bindings |
| `tests/research/product/test_site_run_detector.py:67-80` (the `calibrate` spy) | `calibrate(self, bound, frames, context=None)` | signature unchanged; nothing to do |
| `tests/models/test_site_detection_stuck_tolerant.py::test_calibrate_signature_has_no_fault_input` | the four-name signature while `accepts_site_context` is True | unchanged; nothing to do |
| committed-file tests of `test_real_data_recheck.py` (`:351-406`) | the committed `real_data_recheck.json` | the file is not rewritten (9.6); nothing to do |

### 9.6 Decision 5: the second measurement (`CTX-7`, qa-engineer)

- **`CTX-5`'s two result files stay as they are**: they are the "previous" side, as REAL-1's file is the
  "before" side. The new run writes `real_data_recheck_ctx7.json` / `.md` with the unchanged `CTX-5` runner
  (same four arms, same REAL-1 rules).
- A new pure tool reads the three committed JSON files (REAL-1, `CTX-5`, `CTX-7`) and writes the follow-up
  report. It needs no tenant file, so CI and the verifier can reproduce it byte for byte.
- The follow-up holds: counts per arm, detector and mode, previous next to current; two checks that are true by
  design and are reported first if they fail; every REAL-1 true episode that has no overlapping true episode
  now, with its kind and reason; and Eugene's success test, computed.

| Check | Meaning | If false |
|---|---|---|
| `stuck_season_ignored` | the `stuck_tolerant` episodes of `season_map_only` equal those of `no_config`, and those of `full` equal `day_window_only` (binding, onset, end, mode) | a finding against 9.2 / 9.3, first line of the report and of the verdict |
| `pair_unchanged_vs_previous` | per arm, the `pair_air_canopy` episodes equal `CTX-5`'s | a finding: `CTX-6` or `CTX-6R` changed the pair check |

**The success test, as Eugene worded it**, per arm for `stuck_tolerant`: false count not above REAL-1's, and
true count not below REAL-1's minus the episodes with a stated reason. The two REAL-1 figures (364 false, 41
true, measured 2026-12-11 on `7925d76`) are read from the committed file, never typed into the tool.

What to expect, said before the run and **not a target**: if 9.2 and 9.3 hold, every arm of `stuck_tolerant`
equals `CTX-5`'s `no_config` arm, measured at 33 true / 357 false / 21 unclear. So the true count will most
likely be 33, not 41, with all 41 REAL-1 true episodes still overlapped; the difference is then verdict changes
on unchanged spans, and each one is listed with its old and new rule. Whether those reasons are good enough to
merge is Eugene's reading, not the verifier's. The task passes on a complete and reproducible report, whatever
the test says; the worker changes no detector, constant or rule after seeing a number.

| Option | For | Against | Choice |
|---|---|---|---|
| New result files + a pure follow-up tool over committed files (chosen) | `CTX-5`'s evidence is kept; no existing file or test is edited; the comparison is reproducible without the tenant file | Two more result files | **yes** |
| Overwrite `real_data_recheck.json` / `.md` | One report | The result that led to option A exists only in git history; the committed-file tests then judge a different run | no |
| Make the success test an acceptance criterion | A red task when the result is bad | Pushes the measuring agent toward a number (rule 3 of `common.md`); the decision is Eugene's | no |

**gh_A's real saved config.** No agent has it. The run uses the code default unless
`REAL_CHECK_OPERATIONAL_CONFIG` names a JSON file outside the repository; the follow-up says which, for both
runs, in its first lines, and holds the instructions:

1. Export the **stored row**: `config_json` of table `operational_config` for gh_A's tenant and greenhouse. The
   API's `GET .../operational` returns the row merged with code defaults (`routes/operational_config.py:90-106`);
   its `sources` field says which keys are overrides. If there is no row, or `season_map` and `day_window` are
   both `default`, production behaves as arm `no_config` for those parts and no extra run is needed.
2. Save it outside the repository and run
   `REAL_CHECK_OPERATIONAL_CONFIG=<file> PASS1_TENANT_CSV=<tenant file> scripts/agents/venv-python.sh -m
   tests.research.product.run_real_data_recheck --out <out.json>`, then the follow-up tool on the result.
3. If the variable is set when `CTX-7` is dispatched, the worker makes that second run too and commits it as
   `real_data_recheck_ctx7_saved_config.*`. The code-default run is always made: only it is like for like with
   `CTX-5`.

### 9.7 Order, bases, merge

| Task | Owner | What | Base |
|---|---|---|---|
| `CTX-6T` | qa-engineer | one assertion of `test_real_data_recheck.py` narrowed to `pair_air_canopy` | `agent/CTX-5` |
| `CTX-6` | ml-engineer | `stuck_tolerant` pooled; `calibrates_per_season` on `AirCanopyPairCheck`; explicit UTC hours | `agent/CTX-6T` |
| `CTX-6R` | backend-engineer | runner: per-season weeks only for a kind with `calibrates_per_season` | `agent/CTX-6` |
| `CTX-7` | qa-engineer | the run, the follow-up report | `agent/CTX-6R` |

The attribute is added in `CTX-6` before the runner asks for it in `CTX-6R`; in the other order
`pair_air_canopy` would lose its per-season weeks for one commit. No task branch is merged into its base
before its verifier PASS. **One pull request, `agent/CTX-7` into `main`**, carrying REAL-1 and `CTX-1` to
`CTX-7`: code review, CI full suite green, then Eugene's approval. No task touches
`SITE_DETECTOR_ALERTING_ENABLED` or the kill switch.

### 9.8 Risks and open points for Eugene

1. **`CTX-6R` is a backend task the goal did not name** (9.3). Without it the plan does not do what option A
   says.
2. **The true count of `stuck_tolerant` will probably be 33, not 41** (9.6), each difference listed.
3. **`stuck_tolerant` loses the "uncalibrated season stays in shadow" guard** (9.2).
4. Both measurements use the code default document unless the saved config is exported (9.6).
5. `pair_air_canopy` is unchanged by this section: its 20 lost true episodes in `full` stand as `CTX-5` reported
   them, and its binding is `shadow: over budget` in every arm.
6. Stored params with a `seasonal` key for `stuck_tolerant` exist only in scratch databases (the stack was
   never merged), so no migration and no reader for the old shape is planned.
7. The draft `ADR-048-site-detectors-use-the-greenhouse-operational-config.md` (tasks `SC-1` to `SC-5`) is
   still in this directory and still not in force (§7).

**Not read, not run.** The architect has no shell: no test, no git command, no tenant file. Code and results
were read in `.claude/worktrees/CTX-5` (`agent/CTX-5`, `9929c5d` by `.git/refs/heads/agent/CTX-5`).
`origin/main` past `dc17af5` was not read. `tests/research/results/real_data_recheck.json` was not read, only
the Markdown and the two verdict files.
