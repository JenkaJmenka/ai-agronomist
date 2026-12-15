# ADR-065: Humidity false alarms of `stuck_tolerant`: three ideas, compared before any build

- Status: Proposed (architect, 2026-12-15). A brainstorm. **No task, no code, no run.** `.agents/tasks.json` is not
  changed.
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
