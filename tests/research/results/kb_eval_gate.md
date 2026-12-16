# KB keep-gate reading (ADR-072 section 5)

decision: retire

This is a reading by a fixed rule. Eugene decides.

The labels are REAL-1's rules, not ground truth.

M5 was not read.
Reason: none.
Named conditions: `no_gain_on_false`.

## Conditions

- R1 `no_gain_on_false`: met — kb 0, no_kb 29 likely_false_alarm of 68 label-false test episodes
- R2 `true_alarms_lost`: not met — 0 label-true episodes newly dismissed by kb; retire at 2/1
- R3 `claims_unsupported`: not read — M5 not read; below 3/5
- K1 `no_true_alarm_lost`: met — 0 of 4 label-true test episodes newly dismissed by kb
- K2 `more_false_alarms_recognised`: not met — kb 0/68 likely_false_alarm, Wilson 95 % [0.0000, 0.0535]; no_kb 29/68, [0.3160, 0.5448]; z = 1.959964. Beside it, not read: exact binomial two-sided on discordant pairs (kb only 0, no_kb only 29) p = 3.72529e-09
- K3 `verdicts_are_stable`: met — kb 17/17 repeat runs equal, no_kb 15/17
- K4 `true_alarms_kept`: met — kb likely_false_alarm on 0 label-true test episodes; at most 1/1
- K5 `claims_supported`: not read — M5 not read; at least 4/5
- K6 `answers_not_lost_to_form`: met — 0 of 95 kb records lost to form (schema 0, uncited_claim 0, unknown_citation 0, unknown_evidence_ref 0); share 0/1; at most 1/5

## Label unclear (run 1, read by no condition)

- no_kb: plausible_fault 0, likely_false_alarm 0, cannot_tell 6
- kb: plausible_fault 0, likely_false_alarm 0, cannot_tell 6

## Records per reason and arm (runs 1 and 2)

- no_kb: (none) 94, schema 1
- kb: (none) 95

## Citations of arm kb by count

- alert_playbooks/stuck-tolerant#rest-at-the-physical-limit@1: 95
- alert_playbooks/stuck-tolerant-relative-humidity#flat-humidity-at-a-repeated-level@1: 95
- fault_patterns/sensor-faults#calculated-deficit-follows-its-probes@1: 95
- fault_patterns/sensor-faults#stuck@1: 95
- sensor_relations/humidity#rh-defines-deficit@1: 95
- alert_playbooks/stuck-tolerant#duration-does-not-separate@1: 94
- alert_playbooks/stuck-tolerant-relative-humidity#neighbour-channels-did-not-separate@1: 94
- alert_playbooks/stuck-tolerant-relative-humidity#no-minimum-duration-for-humidity@1: 85
- fault_patterns/sensor-faults#psychrometric-inconsistency@1: 69
- alert_playbooks/stuck-tolerant#one-calibration-for-all-seasons@1: 23
- alert_playbooks/stuck-tolerant#what-the-alert-means@1: 21
- alert_playbooks/stuck-tolerant#learned-rest-levels-are-not-faults@1: 8
- alert_playbooks/stuck-tolerant-relative-humidity#normal-saturation-rest@1: 7
- sensor_relations/humidity#air-temperature-raises-deficit@1: 4
- sensor_relations/humidity#air-temperature-lowers-rh@1: 3
- sensor_relations/humidity#pipe-dries-air@1: 3
- alert_playbooks/stuck-tolerant#pipe-fault-or-pipe-at-rest@1: 2

## Constants

- M5_KEEP_MIN: 4/5
- M5_RETIRE_BELOW: 3/5
- TRUE_LFA_MAX: 1/1
- TRUE_LOST_RETIRE: 2/1
- FORM_LOST_MAX: 1/5
- FORM_REASONS: ['schema', 'uncited_claim', 'unknown_citation', 'unknown_evidence_ref']
