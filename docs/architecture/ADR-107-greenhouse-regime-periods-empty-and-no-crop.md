# ADR-107: Greenhouse regime periods ("empty", "no_crop") — one stored fact, one read point, three readers

- Status: **Proposed, 2026-12-23.** Tasks `RP-1` .. `RP-6` in `.agents/tasks.json` (one stack, one PR).
  Amended the same day by ADR-109 (PR 387 review, tasks `RP-9` and `RP-8`): D7 (the kind declares its regimes;
  continuation is bounded and keeps the duration right) and D9 (passes of one greenhouse are serialised, so the
  sentence "a pass that overlaps … only repeats work" holds for the upsert and no longer needs to hold for
  reconcile between two passes).
- Date: 2026-12-23
- Deciders: Eugene (goal of 2026-12-23; the open points of §9); architect (the rest)
- Related: ADR-048 (site context: `day_window`, `season_map`), ADR-030 (site-detector layer, lifecycle, budget),
  ADR-081 (operator mute: the pattern of a small per-greenhouse table), ADR-101 (taxonomy thread, **not in this
  checkout**: read at `/mnt/project-files/analysis/detection-refactor/`; §5.1 evidence format), the root-cause
  trace of 2026-12-23 (same folder: "no operating regime" is cause 1 of 4).
- Number: 107. Written on 2026-12-23 under the number 102 and renumbered the same day, because the control-set ADR keeps 102 and the KB fix and retest ADR keeps 103 on main (ADR-106, task RP-7). 101 is the taxonomy thread (a proposed document outside this checkout).

## 0. What was read, what was not

Read (Read, Grep, Glob only; the architect has no shell, nothing was run, `origin/main` was not compared):
`site_context.py`, `contracts.py`, `registry.py`, `selection.py`, `budget.py` (all); `pair_checks.py:286-354` and
its class list; `stuck_tolerant.py:812-891`; `site_detection_runner.py`, `site_detection_data.py`,
`site_detection_alerts.py`, `site_detection_timer.py`, `site_detector_mutes.py` (all);
`site_detector_store.py:220-286`; `routes/operational_config.py`; `routes/site_channels.py` (route list);
`llm/site_detectors.py`; `channel_vocabulary.py:20-144`; `config.py:3011-3055`, `:3160-3226` (Grep);
migrations `044`, `047`; `web/features/configuration/*`, `web/components/ui/SidePanel.tsx`,
`web/features/coverage/components/ChannelEditSheet.tsx`, `web/app/configuration/page.tsx`; ADR-101 and the
root-cause trace in full.

Not read: `light_level.py` beyond its function list, the body of `stuck_tolerant` detection and its evidence keys,
`operational_config_service.py`, `tenant_data_wipe.py` beyond the model list, the foreign keys that point at
`anomaly_episodes`, the web page that mounts `ConfigurationView`, the production value of `SITE_DETECTORS_ENABLED`.
Each is a STEP 0 of the task that needs it.

## 1. Context

Detectors learned on production weeks run unchanged while a house is empty or has no crop, and the product then
reports the state of the house as many unrelated faults (root-cause trace, "No operating regime"). Nothing in the
product can know that a house is empty. Eugene's decision: the **user** states it, as a period on a greenhouse.

Hard limits from the goal: small; usable when merged (no flag, no switched-off code); past dates work; one read
point `regime_at(greenhouse, time)` next to `day_window` / `season_map`; exactly three readers; **no period is
marked for Eugene's real case** (12 Nov – 24 Dec, heating setpoint 18.00, air 8–17 °C): he does not know whether
the house was empty.

## 2. Decisions

### D1. Storage: a table `greenhouse_regime_periods`, not a key of `operational_config.config_json`

Columns: `id` (uuid string), `tenant_id`, `greenhouse_id`, `kind` (`empty` | `no_crop`, CHECK), `start_date`
(DATE), `end_date` (DATE, NULL = open), `created_at`, `updated_at`; CHECK `end_date IS NULL OR end_date >=
start_date`; index on (`tenant_id`, `greenhouse_id`, `start_date`). Migration `048` (revises `047`).

- Why not `config_json`: `PUT /api/config/operational` takes the **whole** document with a required `crop`
  (`routes/operational_config.py:58-75`) and the store merges code defaults into it. Create, edit and delete of
  one period would each rewrite the full profile and race with the profile form. A table gives each period an id.
- Cost: one migration and one more table in the tenant wipe. The pattern exists (`044_site_detector_mutes.py`).
- The period is still part of the **site context** for every reader (D3), so the reuse the goal asks for
  (SiteContext, next to `day_window` and `season_map`) holds where it matters: at the read point.

### D2. A period is whole UTC days; periods of one greenhouse do not overlap

A period covers `[start_date 00:00 UTC, end_date + 1 day 00:00 UTC)`; an open period has no end. UTC is the
convention of `day_window` and `season_map` (`site_context.py:8-9`). Any date is accepted, past or future. A period
that overlaps another one of the same greenhouse is refused (409), whatever the kinds, so `regime_at` has one
answer. Cost: a greenhouse in another time zone marks a day that is shifted by its UTC offset; the same is true of
its day window today.

### D3. One read point: `site_context.regime_at(context, ts)`

`SiteContext` gains `regime_periods: Tuple[RegimePeriod, ...]` (plain values, built by `build_site_context`).
`regime_at(context, ts)` returns the period that holds `ts`, or None. Three more forms of the same interval rule
live in the same module and nowhere else: `in_regime` (a boolean array for an index), `week_in_regime` (a week
overlaps a period) and `regime_spans` (the spans, for the clean-week query). No other module reads
`context.regime_periods`; the runner only fills it from the table. "Greenhouse" in the goal's signature is the
context: a `SiteContext` is built per greenhouse on every run (`site_detection_runner.py:260-276`).

### D4. What the two kinds mean

Readers 1 and 2 treat both kinds the same. Reader 3 runs only in `empty`: a house marked `no_crop` may be heated,
lit, cleaned or aired on purpose, so activity there is not a finding. This is the only difference, and it is why
there are two kinds.

### D5. Reader 1 — calibration (also: marked periods never feed a learned band)

- A week that overlaps a marked period is not a clean week (`select_clean_weeks` gets `excluded_spans`).
- **"Does not block other weeks":** today an `anomaly_episodes` row that is ongoing or has no end blocks every
  later week (`site_detection_data.py:134-142`). A row whose onset lies in a marked period blocks no week: the
  weeks of the period are excluded anyway, and after the period the checks are on again and write their own rows.
  Cost: a real fault that starts in a marked period and continues after it no longer blocks the weeks after the
  period by that one row.
- Stored parameters that were learned on a week now marked are stale: the runner recalibrates such a binding
  (the stored week list is `budget.week_counts`, `site_detection_runner.py:494`). With fewer than
  `SITE_DETECTOR_MIN_CLEAN_WEEKS` left it goes to `calibrating`, as any binding without enough clean weeks.
- Scope: the site-detector calibration is the only learner wired here. Seasonal baselines
  (`routes/seasonal_baselines.py`), drift watch and LSTM training were not read and are not wired (§9 item 4).

### D6. Reader 2 — crop-assumption checks are silent, sensor checks stay on

A kind declares, per binding and episode, that it assumes a crop (`declares_crop_assumption = True` and
`assumes_crop(bound, context, episode)`). The runner does not write an episode of such a binding whose **onset**
is inside a marked period. Declared now:

| Goal's words | Code | Declared as |
|---|---|---|
| `pair_air_canopy` | `AirCanopyPairCheck` (`pair_checks.py:451`) | every episode |
| humidity plateau near 100 % | `stuck_tolerant` on a `relative_humidity` / `humidity_deficit` binding | only an episode whose flat level is in the limit-rest zone of that quantity (the saturation limit); a humidity sensor frozen elsewhere is a sensor fault and stays on |
| humidity shift | **no registered detector** (`registry.py:16-21`: the relation residual is not registered, the rest-level work `HI-*` is unmerged) | nothing to declare; the future owner declares it with the same two members |

Everything else is untouched: `stuck_tolerant` on air, canopy and pipes, and all legacy rules (gap, out of range,
spike, noise, exact stuck).

- Rule by onset, not by clipping: an episode that began before the period is written and runs on; one that begins
  inside is not written even if it outlasts the period. Clipping needs per-detector knowledge of what a masked
  sample means (`stuck_tolerant` bridges missing samples), which was not verified. Cost: a condition that starts in
  the period and persists after it is reported only when a later run finds a new onset.
- **Not covered: the legacy upload rules.** The exact `stuck_fault` rule on `humidity` and the rolling-z
  `statistical` rule run before the site detectors, have no site context, and wrote the 18 + 47 episodes of the
  browser check. They keep firing in a marked period. Wiring them is a second code path; ADR-101 §9 items 1 and 4
  propose to retire both. §9 item 1 asks Eugene.

### D7. Reader 3 — one episode type `activity_in_empty_house`

One new registered kind, `RegimeActivityDetector` (`detector_id = "activity_in_empty_house"`), four rules, each a
binding per channel so a missing sensor shows as `inactive` with its reason in the existing detectors list:

| Rule | Subject (role / quantity) | Fires in an `empty` period when | Witnesses needed (else inactive) |
|---|---|---|---|
| `pipe` | `heating_circuit` / `pipe_temperature` | the pipe is warmer than indoor air by a margin for a minimum time | indoor air temperature |
| `opening` | `actuator_state` / `vent_position`, `screen_position` | the position changes by more than a step | none |
| `air_rise` | `indoor_sensor` / `air_temperature` | air rises by a set amount within a window **while** light is dark and outdoor air neither rose nor is warmer than indoor air | a light channel and outdoor air temperature: without both, "no outside reason" cannot be claimed |
| `light` | `indoor_sensor` / `par`, `global_radiation` | indoor light is above its dark level while outdoor light is dark | outdoor light |

- **Lamp state:** the inventory vocabulary has no lamp-state quantity (`channel_vocabulary.py:68`:
  `actuator_state` is vent and screen position only), so today no site "has one". The `light` rule separates lamp
  from sun by indoor against outdoor light instead. Adding `lamp_state` is a vocabulary change that also enters the
  F2 mapping prompt; it is §9 item 2, not built here (code for a quantity nobody can declare would be switched-off
  code).
- The heating **setpoint** is not a subject: a setpoint is a wish, not an action (Eugene's case: 18.00 constant
  with air at 8–17 °C).
- "Dark" is `light_level.dark_level` of the channel's clean weeks (ADR-048 D5): no radiation value is typed. This
  is the only learned part, so the kind uses the normal lifecycle (D8).
- The margins, steps and times are **defaults typed in `src/config.py`, not calibrated and not measured**
  (§9 item 3). The episode therefore carries the facts and makes no claim about the cause.
- Evidence in the ADR-101 §5.1 shape: `type`, `owner`, `subject`, `observed`, `expected`, `calibration`, `context`
  (the period id, kind and dates; the witness values) and `facts` = `{channel, value, time, rule}` (the peak
  sample).
- One condition, one episode: runs of one binding less than `SITE_REGIME_EPISODE_GAP_HOURS` (72) apart are one
  episode, across runs too (the runner continues the stored episode instead of opening a new onset at the frame
  start). With 72 h a binding can open at most 3 episodes in a week, so the over-budget demotion
  (`site_detection_runner.py:750`, more than 3 in each of two weeks) cannot switch the rule off silently.

### D8. The kind alerts from the merge on; no new lifecycle

`SITE_DETECTOR_ALERTING_ENABLED["activity_in_empty_house"] = True`. `config.py:3036-3038` asks for a recorded gate
for a True: **this ADR is the record, and the gate is the user's own mark** — the rule runs only inside periods a
user declared empty. There is no injected-fault measurement and no clean-week budget measurement for it; in clean
weeks it cannot fire by construction (a clean week is never in a marked period). The existing switches still
apply: `SITE_DETECTORS_ENABLED`, the operator mute (ADR-081) and `SITE_DETECTOR_ALERTING_FORCE_OFF`.

The kind goes through plan → calibrate → shadow / alerting like every other. Cost, accepted: a binding needs
`SITE_DETECTOR_MIN_CLEAN_WEEKS` clean weeks of its subject channel before it runs, also for the rules that learn
nothing. Rejected: a "calibration-free" branch in the runner (a second lifecycle for one kind).

The alert row is written by the existing `write_alert_rows` (`fault_type = "unknown"`), so the episode shows in
the Anomalies list with no new list code. The F1 prompt lists the registered ids (`llm/f1.py:98`), so its text
gains the new id; `PROMPT_VERSION` is left as it is (§9 item 5).

### D9. Past dates: a change is applied to stored data at once

After a period is created, edited or deleted, the API starts one background pass for the greenhouse (own session,
as the timer does, `site_detection_timer.py:102-130`): (1) delete the stored site-detector episodes that the new
marks contradict — crop-assumption episodes with onset inside a marked period, and `activity_in_empty_house`
episodes whose onset is no longer inside an `empty` period — with the `anomaly_episodes` row linked to each, only
when that row's detector is the episode's detector; (2) `calibrate_site_detectors(until = newest row)`;
(3) `run_site_detectors(calibrate=False, trigger="upload")` over the span the change touched, cut at the newest
row. Deleting a period therefore brings the silenced episodes back.

- Why delete and not hide: there is no "suppressed" state on either episode table, and a hidden row would still
  block clean weeks and count in every list. The rows are derived and the pass re-derives them.
- Cost: operator feedback, an explanation or an AI review attached to a deleted row is lost. The web form says so
  before the second confirm step. Legacy upload episodes are never deleted (D6).
- `trigger="upload"`: the store accepts only `upload` and `timer` (`db/models.py:1685`); this is a batch pass over
  stored rows, which is what `upload` means. The pass does not enqueue LLM explanations.
- Runs in the API process. The API is a single replica (`CLAUDE.md`); the timer already runs detectors there and
  the episode upsert is idempotent, so a pass that overlaps a timer tick only repeats work.

### D10. API

Under the existing prefix `/api/greenhouses` (`routes/site_channels.py:51`), in a new route file:
`GET /{greenhouse_id}/regime-periods?tenant_id=`, `POST /{greenhouse_id}/regime-periods`,
`PUT /{greenhouse_id}/regime-periods/{period_id}`, `DELETE /{greenhouse_id}/regime-periods/{period_id}?tenant_id=`.
Auth as the neighbours (`require_api_key`, `enforce_tenant_access`). 422 for an unknown kind or an end before the
start, 409 for an overlap, 404 for an id of another scope. `web/openapi.json` and the generated types are
regenerated in the same PR (RP-6).

### D11. Web

One section on the existing Greenhouse Profile page (`ConfigurationView`): a card with the list (kind, dates,
"open" for no end), an Add button, Edit and Delete per row. Add and Edit open the shared `SidePanel`; no new panel
component. Save and Delete use `TwoStepConfirm`. The section loads and fails by itself (an inline error, never the
page's error boundary). The detector label map of `DetectorEpisodeCard.tsx:11-24` gets the new kind.

### D12. Nothing is marked for anyone

No migration row, no seed, no backfill, no fixture with a real tenant's dates. The control cases (RP-5) use a
made-up tenant and include the case "the same data with no period marked changes nothing".

## 3. Tasks and order

One stack, one PR, so the feature lands whole (a period that is stored but read by nothing would be switched-off
behaviour): `RP-1` (ml-engineer: read point, declarations, the new kind) → `RP-2` (backend: table, API) → `RP-3`
(backend: the runner reads the periods) → `RP-4` (backend: apply a change to stored data) → `RP-5` (qa: control
cases) → `RP-6` (frontend: OpenAPI snapshot, the section). Each is based on the branch before it (`base_ref`);
`agent/RP-6` is the head. Never merge a stack branch into its base before its PASS (`lessons.md`, T3).

## 4. Left out on purpose

Automatic detection of an empty house; a period per compartment or per sensor; a note or author on a period;
time-of-day precision; wiring the legacy upload rules, seasonal baselines, drift watch or LSTM training; a
lamp-state quantity; a new episode list or card; clipping episodes at a period edge; any change to the budget or
lifecycle rules.

## 9. Open points for Eugene

| # | Point | Recommendation |
|---|---|---|
| 1 | The legacy upload rules (exact `stuck_fault` on humidity, rolling-z `statistical`) are not silenced in a marked period (D6). They produced most of the episodes of the 2026-12-23 browser check | Decide with ADR-101 §9 items 1 and 4. If those rules stay, one backend task filters them at the upload writer and in the pass of D9 |
| 2 | Lamp state: add `lamp_state` to the channel vocabulary so a site can declare one (D7) | Yes, as its own small task; it changes the F2 prompt text |
| 3 | The typed defaults of the four rules (D7) are not measured | Accept for the first version; the control-set thread measures them |
| 4 | Marked periods still feed seasonal baselines, drift watch and LSTM training (D5) | Check each when the ADR-101 prune reaches it |
| 5 | The F1 prompt text gains one detector id with no `PROMPT_VERSION` change (D8) | Leave; bump with the next F1 prompt edit |
| 6 | A change deletes derived episodes and what operators attached to them (D9) | Accept; the form warns |
| 7 | The `opening` rule compares consecutive finite samples with no time bound, so a position change across a data gap of days counts as a step (PR 387 review N8; added 2026-12-23) | Accept for the first version; bound it by time when the typed defaults are measured (item 3) |
| 8 | A timer run can still race a regime change; a failed pass is only logged (ADR-109 section 3 items 2 and 3) | See ADR-109 |
| 9 | A stored activity row can stay ongoing after its condition ended (ADR-109 D7, section 3 item 4) | See ADR-109 |
| 10 | The overlap check is not enforced by the database (PR 387 review N7; ADR-109 D9) | Accept |

## 10. Not verified (no shell)

The alembic head on `origin/main` (048 assumes 047); that no branch holds another ADR-107; the foreign keys on
`anomaly_episodes` (RP-4 STEP 0); the evidence keys `stuck_tolerant` writes for the flat level (RP-1 STEP 0); how
long the pass of D9 takes on a year of rows; every command in the tasks' acceptance lists. No number in this ADR
is a target.
