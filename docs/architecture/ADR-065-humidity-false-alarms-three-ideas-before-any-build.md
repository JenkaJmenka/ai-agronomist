# ADR-065: Humidity false alarms of `stuck_tolerant`: three ideas, compared before any build

- Status: **Step 1 measured; gate `HI-G1` recorded `build-B`** (Eugene, 2026-12-16, §12). Step 1 was accepted on
  2026-12-15 (Eugene: "Measure first, then build A"). The report of `HI-2` (commit `96323bc`, run
  2026-12-16T13:23:30+00:00) reads line A `not readable` (limits missing: no_file), line B `met`, line C `met`
  (circular). The architect plans the narrow form of idea B (§3) in a separate pass. §1 to §11 are unchanged.
- Deciders: Eugene (which idea, if any, becomes a plan); an agronomist (the questions of §8).
- Related: `docs/BACKLOG.md` BACKLOG-36; ADR-061 §1, §2, §11; ADR-047 D4, D5; ADR-048 D4, D5, §9; ADR-064 §14.
- **Alerting stays off.** Nothing here changes `SITE_DETECTOR_ALERTING_FORCE_OFF`.

**Number.** This checkout and its worktrees hold no ADR-065. The architect has no shell and did not list
`origin/main`. The orchestrator renumbers if 065 is taken.

## 0. What was read, what was not

Read on 2026-12-15 (Read and Grep only):

- `tests/research/results/real_data_recheck_deficit_min_duration.json` and `.md`, its follow-up, and
  `stuck_noise_check_deficit_min_duration.md` (task `SN-11`, run 2026-12-14, commit `e250d16`).
- `real_data_check.json` (channel inventory), `product_stuck.md` (injected faults, 2026-12-10).
- ADR-061, ADR-047 D4 and D5, ADR-048 D4, D5 and §9, `docs/BACKLOG.md`.
- `src/models/site_detection/stuck_tolerant.py:14-59, 100-139, 410-444, 578-607`; `src/config.py:3015, 3030, 3139,
  3167`; `site_context.py:84-88`; `src/vendors/channel_vocabulary.py:37`.
- ADR-064 §14. **Not read with `git show`** (no shell). Read in the worktree `.claude/worktrees/RG-G1/`. It can
  differ from `origin/claude/rg-gate`.

Not read: the tenant file (it is only on Eugene's Mac), the levels of any channel, `origin/main`.

How the counts in §1 were made: Grep with a multi-line pattern over the whole JSON file. The four arms hold equal
`stuck_tolerant` episodes, so each count was divided by four. The month counts add up to 136.

## 1. What the 136 false humidity episodes look like

Channel `humidity` (relative humidity, %), arm `full`: **8 true, 136 false, 11 unclear** (155 episodes).

| Fact | False (136) | True (8) |
|---|---|---|
| Rule that gave the verdict | S3: 105 (same level in other episodes). S2: 31 (the same hours on other days are as flat) | S6: 8 (much flatter than the same hours on other days) |
| Other episodes at the same level (`same_level_episodes`) | 2 or more: **136 of 136** | 0 or 1: **8 of 8** |
| Position in the channel's range | `inside`: 136. None at 100 % (ADR-061 D1 removed those) | `inside`: 8 |
| Duration | under 4 h: 123. 4 h or more: 13 | 2.0 h to 3.9 h |
| Month | Jan to Mar: 61. Apr: 6. May: 9. Jun to Jul: 7. Aug to Sep: 6. Oct: 11. Nov: 36. Dec: 0 | Feb 2, Apr 1, Sep 1, Nov 2, Dec 2 |
| Season (default map: winter is Oct to Apr) | winter 114 (about 16 each month), summer 22 (about 4 each month) | winter 7, summer 1 |
| Start hour (UTC) | 22:00 to 05:59: 74. 06:00 to 21:59: 62 | night 2, day 6 |
| Other channels flat at the same time | 1 of 5: 125. 2 or more: 10. None: 1 | 1 of 5: 7. 2 of 5: 1 |

Four things follow.

1. **The false episodes are winter episodes at repeated levels.** The detector learned its "normal rest levels"
   from 8 clean weeks between 2026-08-10 and 2026-11-09 (the recheck's binding lines). It does not read the
   season map (`stuck_tolerant.py:34-36`, ADR-048 §9.2).
2. **The file has no humidity setpoint channel.** The inventory has one setpoint: `calculated_heating_temp`
   (heating). The vocabulary knows `relative_humidity_setpoint` (`channel_vocabulary.py:37`), but no column of
   this file has it. The recheck used the code default config, not the greenhouse's saved config.
3. **The neighbour channels do not help.** The air temperature was not flat in almost all episodes, true and
   false alike. The relation graph (ADR-064 §14.3, §14.4) judged 0 of 155: all were `not_testable`. The only
   non-identity link into humidity uses the vent, and the vent did not move in 96.7 % of the test windows. No
   idea below needs a neighbour to move.
4. **The yardstick is partly circular.** "False" means S2 or S3. "True" means flat against other days and *not*
   at a repeated level. A new rule that looks at repeated levels will agree with S3 by construction. ADR-047 D4
   says it too: `true` means "the readings support the detector". It does not mean "a person confirmed a fault".

Also known: duration does not separate true from false (ADR-061 §2). The injected-fault harness found 18 of 24
injected humidity freezes on test weeks (75 %, interval 55 to 88 %; `product_stuck.md`, 2026-12-10, before
ADR-061). That harness is the one yardstick here that does not use REAL-1's rules.

## 2. Idea A: check against the greenhouse humidity setpoint (named by Eugene's team)

**In plain words.** The climate computer holds the humidity at a limit that the grower set. If the humidity is
flat at that limit, the control is working. It is not a stuck sensor. Do not flag it.

- **Form.** Clear a flat window only when its level is at the *edge* of the stored humidity band (within the
  detector's `dwell_width`). Do not clear the whole inside of the band: most normal readings are inside it, so a
  stuck probe would be inside it too.
- **Evidence for.** 105 false episodes rest at a repeated level. Most are in winter and many start at night, when
  a closed house is humid and the control must hold a limit (the architect's reading; §8 question 1).
- **Evidence against.** Finding 2 of §1: this file has no humidity setpoint channel, and no run used the real
  config. Nothing in our files shows where the episodes rest against a setpoint. ADR-047 D5 forbids levels in
  committed files.
- **What exists.** The stored config already carries a humidity band for day and night to the detector
  (`site_context.py:84-88`, `stuck_tolerant.py:581-607`). Today it is used only for "the band reaches 100".
- **Cost.** (1) Eugene exports the greenhouse's saved config, or the grower gives the humidity limits. (2) One
  report task (§5). (3) If the read is met: one ml-engineer task (`src/models/site_detection/stuck_tolerant.py`,
  `src/config.py`, its tests under `tests/models/`), then one Mac run with the recheck runner (qa-engineer's
  files). No `src/api/` edit point was found by reading. A setpoint *channel* (limits that change in time) is a
  later step and needs a vendor export that has the column.
- **Risk for the 8 true episodes.** Not known until the report. A probe that sticks while the humidity is at the
  limit is never flagged. The air is at the limit for many hours, so this is a likely place to stick.
- **Agronomist.** §8 questions 1 to 4.

## 3. Idea B: rest levels for each season (named by Eugene's team)

**In plain words.** The detector knows the levels at which the humidity rests in late summer and autumn. Winter
has other rest levels. Teach it the rest levels of each season.

- **Form. Narrow on purpose.** Keep the one pooled tolerance and window of today. Only *add* rest levels (the
  code's "dwell values") that the clean weeks of each season show. A rule that only adds rest levels can clear a
  flagged window. It cannot flag a new one. (It can split one episode into two.)
- **Evidence for.** 114 of 136 false episodes are in winter months. The calibration weeks are August to early
  November. All 136 rest at a repeated level.
- **Evidence against.** The full form was built and measured: per-season calibration of *everything* made
  `stuck_tolerant` worse (false 357 to 509, ADR-048 §9.1) and Eugene removed it (§9.2). The narrow form is new
  and not measured. Second: the clean weeks of this file start on 2026-03-16 (ADR-048 §9.1). January to
  mid-March has no clean week, and 61 false episodes are there. Third: the list of rest levels is cut at 8
  (`src/config.py:3030`, `stuck_tolerant.py:444`), and humidity already had 8 in the harness run
  (`product_stuck.md`). A longer list may be a part of this idea.
- **Cost.** One backend-engineer task: the runner gives `stuck_tolerant` only the newest 8 weeks (ADR-048 §9.3,
  `src/api/services/site_detection_runner.py`). One ml-engineer task (`stuck_tolerant.py`, `src/config.py`,
  tests). One report task (§5) and one Mac run. Two owners, so at least two build tasks.
- **Risk for the 8 true episodes.** Low on this file by arithmetic: the 8 true episodes have 0 or 1 other
  episodes at their level. In general: a probe that sticks at a common winter level is not flagged. A new site
  has no winter weeks in its first winter, so the idea does nothing there.
- **Agronomist.** §8 questions 2 and 5.

## 4. Idea C: learn a rest level from repetition

**In plain words.** The first time the humidity is flat at a new level, report it. If the humidity left that
level by itself and later comes back to the same level, the level is a rest level. Stop reporting it.

- **Form.** A rest level is learned from the channel's own earlier episodes at this site (for example: two
  earlier episodes at the same level that ended by themselves). No config and no season map are necessary.
- **Evidence for.** 136 of 136 false episodes have 2 or more other episodes at their level. 8 of 8 true have
  fewer. It works in the first winter of a new site.
- **Evidence against.** Finding 4 of §1: this is rule S3 of the judge, used as a detector rule. The REAL-1
  counts cannot test it. Also S3 counts episodes of the whole year, before and after. A live rule sees only
  earlier ones, so the first episodes at each level stay.
- **Cost.** One ml-engineer task for the rule. One backend-engineer task, because the detector must read stored
  earlier episodes (`src/api/`; the edit point is not yet read). One report task (§5), one Mac run, and a blind
  check by an agronomist. This is the largest of the three.
- **Risk for the 8 true episodes.** Low on this file, but only because the judge uses the same rule. Real risk:
  a failing probe that sticks at the same value three times is then called normal, with no end.
- **Agronomist.** §8 question 6.

## 5. How each idea is measured, fixed here before any run

**Step 1 for all three: one report on Eugene's Mac. It changes no detector.** For each of the 155 humidity
episodes of the committed recheck it prints words and counts, never a level (ADR-047 D5):

- A: is the level at an edge of the stored humidity band, inside it, or outside it (needs the saved config);
- B: is the level within `dwell_width` of a rest level of the clean weeks of the same season;
- C: how many *earlier* episodes are at the same level;
- for ADR-061 §9 Q3: the distance from 100 % in units of `dwell_width`.

**The read, fixed now.** For each idea, count the episodes that the idea would clear: `f` of the 136 false and
`t` of the 8 true.

- An idea is **worth a build** when the lower 95 % Wilson limit of `f/136` is above the upper 95 % Wilson limit
  of `t/8`. For orientation: with `t = 0` the upper limit is 0.324 (the figure of ADR-064 §14.3), and `f` must
  then be about 55 or more (architect's arithmetic, not run). Each cleared true episode raises this quickly.
- Otherwise the idea **stops**. A second read with other limits is a new decision of Eugene.
- For C this read is not sufficient (circular). C also needs the agronomist's blind verdict on the 8 true and on
  a fixed sample of the false episodes.

**Step 2, only after a build: the numbers to compare with. They are not targets.**

| Measure | Compare with | Source, date |
|---|---|---|
| `humidity` true / false / unclear | 8 / 136 / 11 | `real_data_recheck_deficit_min_duration.md`, 2026-12-14 |
| All `stuck_tolerant` true / false / unclear | 36 / 162 / 13 | same |
| The 8 true humidity episodes still covered, named one by one | 8 of 8 | `stuck_noise_check_deficit_min_duration.md`, 2026-12-14 |
| Injected humidity freezes found (test weeks) | 18 of 24, clean coincidence 2 of 24 | `product_stuck.md`, 2026-12-10. Run it again on today's code first: ADR-061 changed the detector after that date |

Limits of every read: one site, one year, 8 true episodes, verdicts by rules. A verdict can change when
neighbouring episodes disappear (ADR-061 §5).

## 6. Comparison

| | A: setpoint | B: rest levels per season | C: learn from repetition |
|---|---|---|---|
| Uses | what the grower set | clean weeks of each season | the channel's own earlier episodes |
| Evidence in our files | indirect (S3, winter, night) | month counts; calibration dates | `same_level_episodes` (circular) |
| Data we do not have | the real humidity limits | clean weeks for January to mid-March | none |
| Build tasks (estimate) | 1 (ml-engineer) | 2 (backend-engineer, ml-engineer) | 2 or more, plus a blind check |
| Can it be tested on REAL-1 verdicts | yes | mostly | no |
| Works at a new site | yes, if the limits are stored | not in the first winter | yes, after some weeks |
| Main risk | a probe stuck at the limit is not seen | a probe stuck at a common level is not seen; the earlier season attempt made things worse | a repeated fault is learned as normal |
| The grower can understand the reason | yes: "at your setpoint" | partly | no |
| Tried before | no | yes, in a wider form (ADR-048 §9) | no |

## 7. Recommendation

1. **Do step 1 of §5 first: one report task and one Mac run.** It is small, it changes no detector, and it gives
   a number for A, B and C at the same time. It also answers ADR-061 §9 Q3, which is still open. Without it,
   each idea is a guess: no committed file holds a level.
2. **Get the real humidity limits before that run** (the saved config, or the grower's values). Without them the
   report has no column for A.
3. **Prefer A if its read is met.** Reasons: it uses a fact that the grower set and not a learned number; it is
   one build task with one owner; its reason can be shown to the grower; it is not circular.
4. **B is the second choice,** if the limits cannot be had or A's read is not met. Build only the narrow form.
5. **Do not build C as a rule that removes episodes.** Its good numbers come from the judge's own rule. It can
   come back if an agronomist's blind verdicts support it.

What stays true if no read is met: the 136 episodes stay, and humidity stays in shadow. A switch that lets the
other channels alert while humidity stays in shadow is a product decision of Eugene. It is not planned here.

## 8. Questions for an agronomist

The architect is not an agronomist. These decide A, B and C more than any run.

1. Does this climate computer control on relative humidity or on humidity deficit? If on deficit, idea A must
   use the deficit channel and its limit.
2. In winter nights, does the humidity of a closed, heated house stay within about 1 % for 2 to 4 hours? Or is
   that a sign of a fault?
3. Are the humidity limits fixed, or do they change with the hour, the light or the season? If they change, a
   stored band is not sufficient and a setpoint channel is necessary.
4. How near to its limit does a good control hold the humidity?
5. Is "October to April" one season for humidity, or are January and April too different?
6. How does a humidity probe usually fail: at one value again and again, at a new value each time, or at 100 %?
7. Look at the 8 true episodes on the Mac (dates in the recheck file). Are they faults?

## 9. Amendment 2026-12-15: Eugene's choice, and the report of step 1 fixed before any run

**Decision (Eugene, 2026-12-15): "Measure first, then build A".** The architect has these words from the goal of
that day. Step 1 of §5 is planned now. Nothing else is.

Read for this section on 2026-12-15 (Read and Grep only, branch `claude/humidity-ideas`; no command was run and
`origin/main` was not listed): `tests/research/product/run_real_data_recheck.py`, `run_real_data_check.py`,
`real_data_check.py:94-164, 411-512, 828-1073`, `real_data_recheck.py:49-212`, `recheck_followup.py`,
`src/models/site_detection/stuck_tolerant.py:249-309, 346-444, 553-609, 879-1024`, `site_context.py`,
`src/models/operational_config_store.py`, `src/api/routes/operational_config.py`,
`src/api/services/site_detection_data.py:277-339`, `src/config.py:2236-2294, 3015-3030, 3139-3183`,
`tests/research/injection/metrics.py:138-149`, and the head of the committed recheck JSON.

### 9.1 How the report gets a level without committing one

No committed file holds a level (ADR-047 D5), so the report must run on the tenant file. Chosen: **repeat the one
upload of arm `full` through the production path** (the pattern of `run_real_data_recheck.run_arm`, `:108-141`),
keep the channel frame, the detector's stored params and the clean weeks **in memory**, and stop with exit 3
unless the run reproduces the committed recheck:

- the `stuck_tolerant` episodes of the relative-humidity channel equal those of arm `full` of
  `real_data_recheck_deficit_min_duration.json` by binding, onset, end and verdict;
- for every episode, the number of other episodes at the same level, counted by the report, equals the committed
  `same_level_episodes`.

The verdicts are read from the committed file. The report judges no episode again.

| Alternative | Why not |
|---|---|
| Read the CSV and call the detector directly | A harness that skips the pipeline setup gave a phantom episode before (`.agents/lessons.md`, "phantom co2 episode"). The production path is the rule. |
| Commit the levels once and work from them | ADR-047 D5 forbids it. |
| Run with the greenhouse's saved config as the stored document | The episodes could then differ from the 155 that §1 and §5 count, and the verdicts of the committed file would not apply. The saved limits are read beside the run (§10), not stored in it. |

Cost of the choice: the report is tied to code that still gives the committed episodes. If a later detector change
moves them, the report stops with `blocked:` and a new recheck is necessary first.

### 9.2 The four columns, as rules

`L` is the median of the channel's finite samples in the episode's span (the level rule S3 uses,
`real_data_check.py:438-442`). `w` is the binding's calibrated `dwell_width`. The humidity channel is found by its
inventory quantity `relative_humidity`, never by its key.

- **A, position against the humidity limits.** Words: `at_lower_edge` or `at_upper_edge` (`L` within `w` of a
  limit), `inside`, `outside`, `not_at_edge` (only one limit is known), `limits_missing`. The band is the day or
  the night band by the regime that holds most of the episode's samples (UTC hours, `site_context.is_day`); a
  night band of null means the day band, as the store defines. **A clears an episode at an edge.** Shown beside
  it and not read: the count at an edge of the band of either regime (it shows the effect of a wrong hour).
- **B, rest levels of the same season.** Season of the onset month by the season map of the committed recheck
  (`meta.document.season_map`). Rest levels are computed as calibration computes them
  (`stuck_tolerant.py:941-947`, `_dwell_values`) with the binding's stored window and tolerance, over the clean
  weeks of that season that the production selector returns (`select_clean_weeks`), **without the weeks the
  episode itself lies in**, and **without the cut at 8**. **B clears an episode within `w` of such a level.** Shown
  beside it and not read: the same count with the cut at 8 (`src/config.py:3030`), the clean weeks per season, the
  number of rest levels per season, and the episodes whose season has fewer than two other clean weeks.
- **C, earlier episodes at the same level.** The number of other episodes of the binding that ended before this
  onset and whose level is within `w` of `L` (the sameness rule of `real_data_check.py:481-484`). **C clears an
  episode with two or more.** Shown beside it: the counts for one or more and for three or more.
- **Distance from 100 % (ADR-061 §9 Q3).** `(100 - L) / w`, given only as a table of counts per verdict in fixed
  bins (up to 1, 1 to 2, 2 to 4, 4 to 8, 8 to 16, above 16). No bin is written per episode.

| Choice | Trade-off |
|---|---|
| B leaves out the episode's own week | A false episode inside a clean week would otherwise help to define the rest level that clears it. Cost: one grouping per episode week. |
| B is read without the cut at 8 | §3 says a longer list may be a part of the idea, and humidity already had 8. The count with the cut is shown, so the difference is visible. Cost: a build of B would have to lift or replace the cut. |
| C counts earlier episodes only, threshold two | This is what a live rule can see (§4). The threshold is the example of §4 and is fixed now. One and three are shown and are not read. |
| The regime is the majority of the samples | An episode can cross the day boundary. The alternative (the regime at the onset) gives a night band to a rest that is mostly by day. |
| Bins, not distances | A distance in units of `w` together with `w` gives the level. `w` is never written. The bins are coarse on purpose. |

### 9.3 The read

As §5 fixed it. For each of A, B and C: `f` of the false and `t` of the true episodes cleared, both Wilson 95 %
intervals (`tests/research/injection/metrics.py:138`), and the word **met** when the lower limit of the false share
is above the upper limit of the true share, else **not met**. For A without usable limits the word is **not
readable**, with the reason. For C the line also says that the read is circular and not sufficient (§5). The
unclear episodes are shown and not read. The totals come from the committed file; no count is typed.

### 9.4 What the committed report may hold

Times, durations, verdicts and rules of the committed file, the words and counts above, the season, booleans, the
day window hours, and the facts about the limits of §10 (source, date, which limits are present). **Never**: a
level, a rest level, `w` or any other calibrated value, a limit value, a distance. The runner raises when a
forbidden key is present (the pattern of `run_real_data_recheck.py:238-240`).

## 10. What the report needs from Eugene: the real humidity limits

Column A needs the humidity limits the grower works with. **The code never supplies them.** The defaults of
`CROP_SETPOINT_PROFILES` (`src/config.py:2236`) are crop templates, not this greenhouse's limits, and the report
must not read them as limits.

### 10.1 What to read on the Mac, read-only

Scope: tenant_1's greenhouse, with the tenant and greenhouse ids Eugene used for the F2 eval. The ids are not
written into the repository.

**Source 1, the saved greenhouse config.** One of these two reads. Never `PUT`: it replaces the whole document.

- API: `GET /api/config/operational?tenant_id=<tenant>&greenhouse_id=<greenhouse>` with the header `X-API-Key`
  (`src/api/routes/operational_config.py:90-106`).
- Or the database, read-only: `SELECT config_json, updated_at FROM operational_config WHERE tenant_id = '<tenant>'
  AND greenhouse_id = '<greenhouse>';` (`src/db/models.py:598`).

| Key to read | Why |
|---|---|
| `sources.setpoints` (API) or: does `config_json` have a key `setpoints` (database) | `override` or present: the row holds its own setpoints. `default` or absent: the API filled in the crop template. Then there are **no saved limits**. |
| `config.setpoints.humidity.day` | `[low, high]` in % relative humidity. |
| `config.setpoints.humidity.night` | `[low, high]`, or null (null means: the day band also holds at night). |
| `config.day_window.start_hour`, `config.day_window.end_hour` and `sources.day_window` | The hours that divide day and night. The code reads them as **UTC** hours. |
| `config.crop` and `sources.crop` | To see whether the humidity band is only the template of that crop. |
| `config.setpoints.vpd.day`, `config.setpoints.vpd.night` | Only for §8 question 1 (control on deficit). The report does not use them. |
| `updated_at` (database only) | When the row was last saved. |

A saved band is not proof that the grower set it. The `PUT` body is the full document, so one save of any field
stores the template bands too. Therefore: if the saved humidity band equals the template of the saved crop, it
counts as limits only when the grower confirms the numbers.

**Source 2, the grower's values** (when there is no saved row, or the band is the template, or the grower's
climate computer uses other numbers):

| Value | Why |
|---|---|
| The relative humidity at which the climate computer starts to act against high humidity, by day and by night | The upper limit. |
| The relative humidity below which it acts (misting, screens), if there is such a limit, by day and by night | The lower limit. One limit alone is accepted. |
| The hours at which day and night settings change, and the time zone | The file is in UTC. |
| Does the computer control on relative humidity or on humidity deficit | §8 question 1. If only deficit limits exist, A cannot be read on the relative-humidity channel. |
| Are the limits fixed, or do they change with the hour, the light or the season | §8 question 3. |
| Who gave the values and on which date | The report states it. |

### 10.2 The file the Mac session writes

One JSON file **outside the repository** (the runner refuses a path inside it, as it does for
`REAL_CHECK_OPERATIONAL_CONFIG`), named by the environment variable `HUMIDITY_LIMITS_FILE`. It is never committed.

```json
{
  "source": "saved_config",
  "obtained_on": "2026-12-16",
  "setpoints_source": "override",
  "confirmed_by_grower": false,
  "controls_on": "unknown",
  "limits_vary": "unknown",
  "day_window": {"start_hour": 6, "end_hour": 22},
  "humidity": {"day": [null, null], "night": null}
}
```

- `source`: `saved_config` or `grower`. `setpoints_source`: `override`, `default` or null (only for
  `saved_config`). `controls_on`: `relative_humidity`, `humidity_deficit` or `unknown`. `limits_vary`: `fixed`,
  `by_hour`, `by_light`, `by_season` or `unknown`.
- `humidity.day` and `humidity.night` are `[low, high]`; either number may be null. The numbers in the example
  are left out on purpose: the architect does not know them.
- `day_window` in UTC hours.

### 10.3 When the limits are missing

The report says **limits missing** and gives the reason. It does not invent, estimate or default a limit. Column
A then reads `limits_missing` for every episode, and line A reads `not readable`. Columns B and C and the
distance table are still made. The limits are missing when:

1. `HUMIDITY_LIMITS_FILE` is unset or names no file;
2. `humidity` is null, or the day band holds no number;
3. `source` is `saved_config` and `setpoints_source` is not `override`;
4. the band equals the humidity band of a crop template and `confirmed_by_grower` is not true;
5. `controls_on` is `humidity_deficit` (the limits then belong to another channel);
6. a night band is given and the file has no valid `day_window`.

With `limits_vary` other than `fixed`, A is still read, and the line says that a fixed band was compared with
limits that move.

| Alternative | Why not |
|---|---|
| Fall back to the crop template when nothing is saved | That is an invented limit. A's number would then describe our default, not the greenhouse. |
| Let the runner call the production API itself | The research runner would need a production key and network. A file that a person wrote after a read-only look is simpler and leaves no key in a shell history of the repository. |
| Wait with the whole report until the limits exist | B, C and ADR-061 §9 Q3 do not need them. A second run with the limits is cheap (one upload). |

## 11. Tasks of step 1

| Task | Owner | What | Depends on |
|---|---|---|---|
| `HI-1` | qa-engineer | The report tool and its tests, three files under `tests/research/product/`. It changes no detector and nothing under `src/`. | none |
| `HI-2` | qa-engineer's files; **a person runs it on Eugene's Mac** (the `RG-8` pattern) | Read the limits (§10.1), write the limits file, run the report on the tenant file, commit the JSON and the Markdown. | `HI-1` |
| `HI-G1` | architect | Gate (the `RG-G1` pattern): record the numbers and Eugene's answer in §12. It plans nothing. | `HI-2` |

- Owner of `HI-1`: `tests/` is qa-engineer's (ownership table of `CLAUDE.md`). The tool calls two private
  functions of `stuck_tolerant.py` read-only. No ml-engineer file is edited, so there is one owner and one task.
- Effort: `HI-1` is M, not S. It is one tool, but it has four columns, a reproduction check and a check mode.
  `HI-2` is S for the person. `HI-G1` is S.
- Not verified by the architect: that `origin/main` holds SN-11's result files. `HI-1` checks it in its STEP 0.
- **Not planned here: the build of A** (the ml-engineer task and the second Mac run of §2). The architect plans
  it only after `HI-G1` records `build-A`.

Alerting stays off. No task of step 1 touches `SITE_DETECTOR_ALERTING_ENABLED`, a detector, a constant or
production data. The read of §10.1 is read-only.

## 12. Outcome

Recorded by gate `HI-G1` on 2026-12-16. Every figure and word below is copied from
`tests/research/results/humidity_ideas_report.json` (task `HI-2`). Nothing is adjusted.

### 12.1 Eugene's decision

| Gate | Decision | Who, date | His words |
|---|---|---|---|
| HI-G1 | build-B | Eugene, 2026-12-16 | Decision card HI-G1, 2026-12-16 13:27 UTC: "Plan B (rest levels per season)". Then approved the ADR-090 plan: "Approve plan plus fault check". |

`build-B` means: the architect plans the narrow form of idea B (§3) in a separate pass. Line B read `met` when
Eugene decided.

### 12.2 The run

- `meta.commit`: `96323bce5be960d9024c376ea63b319559ef07b8`
- `meta.run_started_utc`: `2026-12-16T13:23:30+00:00`
- Reference recheck: `tests/research/results/real_data_recheck_deficit_min_duration.json`, commit
  `e250d1672b0eaf0d7967bc0ceaf3760605edec20`, config source `code default`. Arm `full`, channel `humidity`
  (quantity `relative_humidity`).
- Reproduction (`reproduction`): episodes equal `true` (155 in the run, 155 in the reference, 0 only in the run, 0
  only in the reference); same-level counts equal `true` (155 checked, 0 differ).
- Counts (`counts`): true 8, false 136, unclear 11, total 155.

### 12.3 The three lines

| Line | f | n_false | t | n_true | Unclear cleared | False interval (Wilson 95 %) | True interval (Wilson 95 %) | Word |
|---|---|---|---|---|---|---|---|---|
| A | null | 136 | null | 8 | null | null | null | `not readable` |
| B | 77 | 136 | 0 | 8 | 0 | [0.482197, 0.64652] | [0.0, 0.324408] | `met` |
| C | 113 | 136 | 0 | 8 | 0 | [0.759003, 0.884583] | [0.0, 0.324408] | `met` |

- A: reason `limits missing: no_file`. No count was made for A.
- C: the file's note: "the read of C is circular and not sufficient: 'false' is partly rule S3, which counts
  episodes at the same level; C also needs an agronomist's blind verdicts (ADR-065 section 5)".

### 12.4 The limits

Status **missing**, reason `no_file`. Source: null. obtained_on: null. setpoints_source: null.
confirmed_by_grower: null. controls_on: null. limits_vary: null. Day window: null. Present: day lower no, day
upper no, night lower no, night upper no. Equals a crop template: no. No limit was assumed.

### 12.5 Counts beside the lines (shown, not read)

| Count | true | false | unclear |
|---|---|---|---|
| At an edge of either regime (A) | null (not computed: limits missing) | null | null |
| B with the list cut at 8 | 0 | 41 | 0 |
| C, one or more earlier episodes | 1 | 121 | 2 |
| C, three or more earlier episodes | 0 | 101 | 0 |

### 12.6 Distance from 100 % in units of `dwell_width`, counts per verdict

This table answers ADR-061 §9 Q3.

| Verdict | up to 1 | 1 to 2 | 2 to 4 | 4 to 8 | 8 to 16 | above 16 |
|---|---|---|---|---|---|---|
| true | 0 | 0 | 0 | 0 | 0 | 8 |
| false | 0 | 0 | 0 | 0 | 3 | 133 |
| unclear | 1 | 1 | 0 | 0 | 1 | 8 |

### 12.7 Seasons

| Season | Clean weeks | Rest levels | Rest levels with the cut at 8 | Episodes | Episodes with too few clean weeks |
|---|---|---|---|---|---|
| summer | 8 | 4 | 4 | 24 | 0 |
| winter | 11 | 13 | 8 | 131 | 0 |

### 12.8 Where the Markdown report and the JSON differ (the JSON wins)

No figure or word differs. The differences are of form only:

1. The Markdown rounds the intervals to three decimals (B: [0.482, 0.647], C: [0.759, 0.885], true: [0.000,
   0.324]) and the durations to one decimal. The JSON values are the ones above.
2. The Markdown has no `meta` block: it names neither `meta.commit` nor `meta.run_started_utc`. §12.2 takes them
   from the JSON.
3. The Markdown writes `not computed` where the JSON has null (line A, the count at an edge of either regime).
4. The Markdown has a table of cleared episodes per onset month. The JSON has no such table; it holds the
   episodes one by one.
