# KB keep-gate report (ADR-066 section 10)
The labels are REAL-1's rules, not ground truth.
Cited chunks not reviewed: 888.
Cited chunks with licence_status not checked: 0.

Source: `tests/research/results/real_data_recheck_deficit_min_duration.json`, commit `e250d1672b0eaf0d7967bc0ceaf3760605edec20`, tenant sha256 `92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267`; seed 20261215.
Test episodes: true 4, false 68, unclear 6.

## Keep-gate

keep: false

- `no_true_alarm_lost`: met — 0 of 4 label-true test episodes newly dismissed by kb
- `more_false_alarms_recognised`: not met (reason: kb_lower_bound_not_above_no_kb_upper_bound) — kb 0/68 likely_false_alarm, Wilson 95 % [0.0000, 0.0535]; no_kb 29/68, [0.3160, 0.5448]; z = 1.959964. Beside it, not read: exact binomial two-sided on discordant pairs (kb only 0, no_kb only 29) p = 3.72529e-09
- `verdicts_are_stable`: met — kb 17/17 repeat runs equal, no_kb 15/17

## M1: run-1 verdicts per arm and label (test part)

| arm | label | plausible_fault | likely_false_alarm | cannot_tell |
|---|---|---|---|---|
| no_kb | true | 0 | 2 | 2 |
| no_kb | false | 0 | 29 | 39 |
| no_kb | unclear | 0 | 0 | 6 |
| kb | true | 0 | 0 | 4 |
| kb | false | 0 | 0 | 68 |
| kb | unclear | 0 | 0 | 6 |

## M2: paired run-1 verdicts (rows no_kb, columns kb)

### label true

| no_kb \ kb | plausible_fault | likely_false_alarm | cannot_tell |
|---|---|---|---|
| plausible_fault | 0 | 0 | 0 |
| likely_false_alarm | 0 | 0 | 2 |
| cannot_tell | 0 | 0 | 2 |

Discordant pairs: 2
- humidity|2026-12-28T06:40:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-12-31T20:45:00+00:00: no_kb likely_false_alarm, kb cannot_tell

### label false

| no_kb \ kb | plausible_fault | likely_false_alarm | cannot_tell |
|---|---|---|---|
| plausible_fault | 0 | 0 | 0 |
| likely_false_alarm | 0 | 0 | 29 |
| cannot_tell | 0 | 0 | 39 |

Discordant pairs: 29
- humidity|2026-05-12T01:20:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-05-12T04:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-05-19T01:05:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-07-12T01:30:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-08-02T02:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-08-03T02:25:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-08-06T01:45:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-09-06T02:35:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-09-30T00:55:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-10-13T23:00:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-10-15T01:05:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-10-20T20:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-10-28T22:30:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-01T03:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-02T23:10:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-06T21:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-08T00:35:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-09T01:00:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-13T05:25:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-14T17:30:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-15T03:00:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-16T17:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-17T01:20:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-20T23:25:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-21T03:35:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-23T01:55:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-23T05:15:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-23T15:30:00+00:00: no_kb likely_false_alarm, kb cannot_tell
- humidity|2026-11-23T22:10:00+00:00: no_kb likely_false_alarm, kb cannot_tell

### label unclear

| no_kb \ kb | plausible_fault | likely_false_alarm | cannot_tell |
|---|---|---|---|
| plausible_fault | 0 | 0 | 0 |
| likely_false_alarm | 0 | 0 | 0 |
| cannot_tell | 0 | 0 | 6 |

Discordant pairs: 0

## M3: arm kb (arm kb, every record of the verdict file (runs 1 and 2))

Records per reason: (none) 95
Cited chunks per collection: alert_playbooks 524, fault_patterns 259, sensor_relations 105 (total 888)
Cited chunks not reviewed: 888
Cited chunks with licence_status not checked: 0

## M4: agreement between run 1 and run 2

- no_kb: 15 equal of 17 compared
- kb: 17 equal of 17 compared

## M5, M6

M5 and M6: not computed by this tool

## M7: calls and tokens per arm

- no_kb: 95 calls, input tokens 410072, output tokens 131902 (missing: input 0, output 0)
- kb: 95 calls, input tokens 1025747, output tokens 194048 (missing: input 0, output 0)
