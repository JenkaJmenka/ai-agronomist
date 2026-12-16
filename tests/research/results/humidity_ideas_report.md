A: not readable (limits missing: no_file); false 136, true 8
B: clears f = 77 of 136 false (Wilson 95 % [0.482, 0.647]) and t = 0 of 8 true ([0.000, 0.324]), unclear cleared 0: met
C: clears f = 113 of 136 false (Wilson 95 % [0.759, 0.885]) and t = 0 of 8 true ([0.000, 0.324]), unclear cleared 0: met. Note: the read of C is circular and not sufficient: 'false' is partly rule S3, which counts episodes at the same level; C also needs an agronomist's blind verdicts (ADR-065 section 5)

## Limits

LIMITS MISSING: no_file.
Column A was not computed and no limit was assumed.
- source: null
- obtained_on: null
- setpoints_source: null
- confirmed_by_grower: null
- controls_on: null
- limits_vary: null
- day window (UTC hours): null
- present: day lower no, day upper no, night lower no, night upper no
- equals a crop template: no

## Reproduction of the reference recheck

- episodes_equal: yes
- episodes_in_run: 155
- episodes_in_reference: 155
- only_in_run: 0
- only_in_reference: 0
- same_level_equal: yes
- same_level_checked: 155
- same_level_differ: 0

## Beside the lines (not read)

| count | true | false | unclear |
|---|---|---|---|
| at_edge_any_regime | not computed | not computed | not computed |
| b_with_cut | 0 | 41 | 0 |
| c_1_or_more | 1 | 121 | 2 |
| c_3_or_more | 0 | 101 | 0 |

## Seasons

| season | clean weeks | week starts | rest level count | with the cut | episodes | too few clean weeks |
|---|---|---|---|---|---|---|
| summer | 8 | 2026-06-15, 2026-06-29, 2026-07-06, 2026-07-20, 2026-08-10, 2026-08-17, 2026-08-31, 2026-09-21 | 4 | 4 | 24 | 0 |
| winter | 11 | 2026-01-19, 2026-02-09, 2026-03-02, 2026-03-09, 2026-03-23, 2026-04-06, 2026-04-13, 2026-04-20, 2026-04-27, 2026-10-05, 2026-11-02 | 13 | 8 | 131 | 0 |

## Distance from saturation in units of dwell_width (counts)

| verdict | up_to_1 | 1_to_2 | 2_to_4 | 4_to_8 | 8_to_16 | above_16 |
|---|---|---|---|---|---|---|
| true | 0 | 0 | 0 | 0 | 0 | 8 |
| false | 0 | 0 | 0 | 0 | 3 | 133 |
| unclear | 1 | 1 | 0 | 0 | 1 | 8 |

## Cleared per onset month (false / true / unclear)

| month | episodes | A | B | C |
|---|---|---|---|---|
| 2026-01 | 30 | not computed | 21 / 0 / 0 | 12 / 0 / 0 |
| 2026-02 | 24 | not computed | 9 / 0 / 0 | 20 / 0 / 0 |
| 2026-03 | 10 | not computed | 5 / 0 / 0 | 9 / 0 / 0 |
| 2026-04 | 7 | not computed | 4 / 0 / 0 | 5 / 0 / 0 |
| 2026-05 | 9 | not computed | 1 / 0 / 0 | 9 / 0 / 0 |
| 2026-06 | 4 | not computed | 0 / 0 / 0 | 4 / 0 / 0 |
| 2026-07 | 3 | not computed | 0 / 0 / 0 | 2 / 0 / 0 |
| 2026-08 | 5 | not computed | 0 / 0 / 0 | 3 / 0 / 0 |
| 2026-09 | 3 | not computed | 0 / 0 / 0 | 2 / 0 / 0 |
| 2026-10 | 11 | not computed | 9 / 0 / 0 | 11 / 0 / 0 |
| 2026-11 | 40 | not computed | 28 / 0 / 0 | 36 / 0 / 0 |
| 2026-12 | 9 | not computed | 0 / 0 / 0 | 0 / 0 / 0 |

## Episodes

| onset | end | duration h | verdict | rule | season | regime | A | B | b_state | C earlier | in clean week |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-01-01T04:30:00+00:00 | 2026-01-01T08:05:00+00:00 | 3.6 | false | S3 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-01-01T20:30:00+00:00 | 2026-01-01T22:40:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-03T00:00:00+00:00 | 2026-01-03T02:05:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-03T09:15:00+00:00 | 2026-01-03T11:15:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 1 | no |
| 2026-01-04T06:20:00+00:00 | 2026-01-04T09:10:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-01-06T10:55:00+00:00 | 2026-01-06T12:55:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-08T04:45:00+00:00 | 2026-01-08T06:45:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-08T06:20:00+00:00 | 2026-01-08T08:45:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-09T06:10:00+00:00 | 2026-01-09T09:25:00+00:00 | 3.2 | false | S3 | winter | null | limits_missing | yes | ok | 2 | no |
| 2026-01-13T12:40:00+00:00 | 2026-01-13T14:40:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 2 | no |
| 2026-01-13T21:35:00+00:00 | 2026-01-13T23:45:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 1 | no |
| 2026-01-14T07:35:00+00:00 | 2026-01-14T09:35:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 1 | no |
| 2026-01-15T06:50:00+00:00 | 2026-01-15T08:50:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-01-15T08:25:00+00:00 | 2026-01-15T11:30:00+00:00 | 3.1 | false | S3 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-01-16T07:30:00+00:00 | 2026-01-16T09:30:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 3 | no |
| 2026-01-16T08:40:00+00:00 | 2026-01-16T11:10:00+00:00 | 2.5 | false | S3 | winter | null | limits_missing | yes | ok | 3 | no |
| 2026-01-17T10:55:00+00:00 | 2026-01-17T12:55:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 2 | no |
| 2026-01-18T22:00:00+00:00 | 2026-01-19T00:10:00+00:00 | 2.2 | unclear | S7 | winter | null | limits_missing | no | ok | 0 | yes |
| 2026-01-18T23:40:00+00:00 | 2026-01-19T01:45:00+00:00 | 2.1 | false | S3 | winter | null | limits_missing | yes | ok | 2 | yes |
| 2026-01-19T07:25:00+00:00 | 2026-01-19T09:35:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 0 | yes |
| 2026-01-22T06:45:00+00:00 | 2026-01-22T08:45:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 5 | yes |
| 2026-01-22T12:05:00+00:00 | 2026-01-22T14:15:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | no | ok | 3 | yes |
| 2026-01-22T21:35:00+00:00 | 2026-01-22T23:35:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 3 | yes |
| 2026-01-24T09:15:00+00:00 | 2026-01-24T11:40:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 6 | yes |
| 2026-01-24T22:25:00+00:00 | 2026-01-25T00:30:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | yes | ok | 1 | yes |
| 2026-01-25T07:05:00+00:00 | 2026-01-25T09:40:00+00:00 | 2.6 | false | S3 | winter | null | limits_missing | yes | ok | 0 | yes |
| 2026-01-25T08:50:00+00:00 | 2026-01-25T11:15:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 0 | yes |
| 2026-01-26T07:15:00+00:00 | 2026-01-26T11:35:00+00:00 | 4.3 | false | S3 | winter | null | limits_missing | yes | ok | 0 | no |
| 2026-01-27T22:05:00+00:00 | 2026-01-28T00:40:00+00:00 | 2.6 | false | S3 | winter | null | limits_missing | yes | ok | 2 | no |
| 2026-01-31T06:20:00+00:00 | 2026-01-31T08:35:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | yes | ok | 7 | no |
| 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.7 | true | S6 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-02-04T07:50:00+00:00 | 2026-02-04T10:00:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 8 | no |
| 2026-02-05T04:55:00+00:00 | 2026-02-05T06:55:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 4 | no |
| 2026-02-05T06:40:00+00:00 | 2026-02-05T09:30:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | yes | ok | 3 | no |
| 2026-02-05T10:15:00+00:00 | 2026-02-05T12:25:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | no | ok | 5 | no |
| 2026-02-06T08:05:00+00:00 | 2026-02-06T10:30:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 4 | no |
| 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | true | S6 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-02-07T08:45:00+00:00 | 2026-02-07T11:30:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | yes | ok | 5 | no |
| 2026-02-08T14:00:00+00:00 | 2026-02-08T16:25:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | no | ok | 1 | no |
| 2026-02-09T04:55:00+00:00 | 2026-02-09T07:15:00+00:00 | 2.3 | false | S3 | winter | null | limits_missing | yes | ok | 2 | yes |
| 2026-02-09T12:30:00+00:00 | 2026-02-09T15:15:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | no | ok | 2 | yes |
| 2026-02-10T08:05:00+00:00 | 2026-02-10T10:25:00+00:00 | 2.3 | false | S3 | winter | null | limits_missing | no | ok | 6 | yes |
| 2026-02-11T20:35:00+00:00 | 2026-02-11T22:45:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | no | ok | 1 | yes |
| 2026-02-12T23:45:00+00:00 | 2026-02-13T01:50:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | no | ok | 3 | yes |
| 2026-02-15T08:45:00+00:00 | 2026-02-15T11:20:00+00:00 | 2.6 | false | S3 | winter | null | limits_missing | no | ok | 2 | yes |
| 2026-02-16T05:15:00+00:00 | 2026-02-16T07:30:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | yes | ok | 7 | no |
| 2026-02-17T06:00:00+00:00 | 2026-02-17T08:15:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | no | ok | 6 | no |
| 2026-02-17T19:45:00+00:00 | 2026-02-17T21:55:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 8 | no |
| 2026-02-18T04:35:00+00:00 | 2026-02-18T06:35:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 9 | no |
| 2026-02-22T21:15:00+00:00 | 2026-02-22T23:55:00+00:00 | 2.7 | false | S3 | winter | null | limits_missing | no | ok | 4 | no |
| 2026-02-23T03:05:00+00:00 | 2026-02-23T05:55:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | no | ok | 7 | no |
| 2026-02-26T23:05:00+00:00 | 2026-02-27T01:40:00+00:00 | 2.6 | false | S3 | winter | null | limits_missing | no | ok | 3 | no |
| 2026-02-28T04:30:00+00:00 | 2026-02-28T06:50:00+00:00 | 2.3 | false | S3 | winter | null | limits_missing | no | ok | 10 | no |
| 2026-02-28T06:50:00+00:00 | 2026-02-28T08:55:00+00:00 | 2.1 | false | S3 | winter | null | limits_missing | yes | ok | 3 | no |
| 2026-03-01T21:35:00+00:00 | 2026-03-02T00:40:00+00:00 | 3.1 | false | S3 | winter | null | limits_missing | no | ok | 3 | yes |
| 2026-03-02T02:20:00+00:00 | 2026-03-02T04:25:00+00:00 | 2.1 | false | S3 | winter | null | limits_missing | no | ok | 4 | yes |
| 2026-03-02T06:55:00+00:00 | 2026-03-02T09:25:00+00:00 | 2.5 | false | S2 | winter | null | limits_missing | yes | ok | 10 | yes |
| 2026-03-03T22:25:00+00:00 | 2026-03-04T01:05:00+00:00 | 2.7 | false | S2 | winter | null | limits_missing | no | ok | 4 | yes |
| 2026-03-11T05:50:00+00:00 | 2026-03-11T08:00:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 11 | yes |
| 2026-03-21T21:50:00+00:00 | 2026-03-22T03:10:00+00:00 | 5.3 | false | S3 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-03-24T05:35:00+00:00 | 2026-03-24T08:10:00+00:00 | 2.6 | false | S3 | winter | null | limits_missing | yes | ok | 12 | yes |
| 2026-03-26T05:05:00+00:00 | 2026-03-26T07:05:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 4 | yes |
| 2026-03-28T22:25:00+00:00 | 2026-03-29T00:40:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 4 | yes |
| 2026-03-29T23:30:00+00:00 | 2026-03-30T01:40:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | no | ok | 9 | yes |
| 2026-04-02T06:00:00+00:00 | 2026-04-02T08:05:00+00:00 | 2.1 | false | S3 | winter | null | limits_missing | yes | ok | 13 | no |
| 2026-04-06T08:20:00+00:00 | 2026-04-06T10:20:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 2 | yes |
| 2026-04-07T06:50:00+00:00 | 2026-04-07T09:35:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | no | ok | 1 | yes |
| 2026-04-09T05:45:00+00:00 | 2026-04-09T07:50:00+00:00 | 2.1 | false | S3 | winter | null | limits_missing | yes | ok | 3 | yes |
| 2026-04-17T04:05:00+00:00 | 2026-04-17T06:20:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | no | ok | 9 | yes |
| 2026-04-18T03:00:00+00:00 | 2026-04-18T05:00:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 5 | yes |
| 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | true | S6 | winter | null | limits_missing | no | ok | 0 | yes |
| 2026-05-07T18:10:00+00:00 | 2026-05-07T20:15:00+00:00 | 2.1 | false | S3 | summer | null | limits_missing | no | ok | 2 | no |
| 2026-05-10T05:35:00+00:00 | 2026-05-10T07:40:00+00:00 | 2.1 | false | S3 | summer | null | limits_missing | no | ok | 4 | no |
| 2026-05-12T01:20:00+00:00 | 2026-05-12T04:10:00+00:00 | 2.8 | false | S3 | summer | null | limits_missing | no | ok | 6 | no |
| 2026-05-12T04:15:00+00:00 | 2026-05-12T06:35:00+00:00 | 2.3 | false | S3 | summer | null | limits_missing | no | ok | 3 | no |
| 2026-05-16T04:30:00+00:00 | 2026-05-16T06:30:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 10 | no |
| 2026-05-18T00:25:00+00:00 | 2026-05-18T02:45:00+00:00 | 2.3 | false | S3 | summer | null | limits_missing | no | ok | 5 | no |
| 2026-05-19T01:05:00+00:00 | 2026-05-19T03:45:00+00:00 | 2.7 | false | S3 | summer | null | limits_missing | no | ok | 4 | no |
| 2026-05-19T22:40:00+00:00 | 2026-05-20T01:10:00+00:00 | 2.5 | false | S3 | summer | null | limits_missing | no | ok | 10 | no |
| 2026-05-21T04:20:00+00:00 | 2026-05-21T06:25:00+00:00 | 2.1 | false | S3 | summer | null | limits_missing | yes | ok | 14 | no |
| 2026-06-02T02:20:00+00:00 | 2026-06-02T06:45:00+00:00 | 4.4 | false | S3 | summer | null | limits_missing | no | ok | 5 | no |
| 2026-06-17T05:25:00+00:00 | 2026-06-17T07:50:00+00:00 | 2.4 | false | S3 | summer | null | limits_missing | no | ok | 5 | yes |
| 2026-06-29T02:55:00+00:00 | 2026-06-29T05:05:00+00:00 | 2.2 | false | S3 | summer | null | limits_missing | no | ok | 7 | yes |
| 2026-06-30T00:35:00+00:00 | 2026-06-30T03:05:00+00:00 | 2.5 | false | S3 | summer | null | limits_missing | no | ok | 15 | yes |
| 2026-07-12T01:30:00+00:00 | 2026-07-12T03:30:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 5 | yes |
| 2026-07-23T04:35:00+00:00 | 2026-07-23T07:10:00+00:00 | 2.6 | false | S3 | summer | null | limits_missing | no | ok | 0 | yes |
| 2026-07-24T02:45:00+00:00 | 2026-07-24T04:45:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 6 | yes |
| 2026-08-02T02:15:00+00:00 | 2026-08-02T04:15:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 6 | no |
| 2026-08-03T02:25:00+00:00 | 2026-08-03T04:45:00+00:00 | 2.3 | false | S3 | summer | null | limits_missing | no | ok | 7 | no |
| 2026-08-06T01:45:00+00:00 | 2026-08-06T03:45:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 1 | no |
| 2026-08-06T05:30:00+00:00 | 2026-08-06T07:45:00+00:00 | 2.2 | unclear | S7 | summer | null | limits_missing | no | ok | 0 | no |
| 2026-08-12T01:15:00+00:00 | 2026-08-12T03:20:00+00:00 | 2.1 | false | S3 | summer | null | limits_missing | no | ok | 11 | yes |
| 2026-09-06T02:35:00+00:00 | 2026-09-06T04:55:00+00:00 | 2.3 | false | S3 | summer | null | limits_missing | no | ok | 16 | yes |
| 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.2 | true | S6 | summer | null | limits_missing | no | ok | 0 | no |
| 2026-09-30T00:55:00+00:00 | 2026-09-30T02:55:00+00:00 | 2.0 | false | S3 | summer | null | limits_missing | no | ok | 7 | no |
| 2026-10-13T23:00:00+00:00 | 2026-10-14T01:10:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 3 | no |
| 2026-10-15T01:05:00+00:00 | 2026-10-15T04:05:00+00:00 | 3.0 | false | S3 | winter | null | limits_missing | yes | ok | 8 | no |
| 2026-10-18T15:45:00+00:00 | 2026-10-18T17:45:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 8 | no |
| 2026-10-20T20:15:00+00:00 | 2026-10-20T22:25:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | yes | ok | 9 | no |
| 2026-10-21T06:45:00+00:00 | 2026-10-21T09:10:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 8 | no |
| 2026-10-21T20:20:00+00:00 | 2026-10-21T22:20:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | no | ok | 6 | no |
| 2026-10-25T08:05:00+00:00 | 2026-10-25T10:25:00+00:00 | 2.3 | false | S3 | winter | null | limits_missing | yes | ok | 9 | no |
| 2026-10-26T00:40:00+00:00 | 2026-10-26T03:20:00+00:00 | 2.7 | false | S3 | winter | null | limits_missing | yes | ok | 5 | no |
| 2026-10-26T04:45:00+00:00 | 2026-10-26T08:50:00+00:00 | 4.1 | false | S3 | winter | null | limits_missing | yes | ok | 12 | no |
| 2026-10-28T22:30:00+00:00 | 2026-10-29T03:20:00+00:00 | 4.8 | false | S2 | winter | null | limits_missing | yes | ok | 6 | no |
| 2026-10-30T01:35:00+00:00 | 2026-10-30T05:55:00+00:00 | 4.3 | false | S2 | winter | null | limits_missing | no | ok | 7 | no |
| 2026-11-01T00:40:00+00:00 | 2026-11-01T03:35:00+00:00 | 2.9 | false | S3 | winter | null | limits_missing | no | ok | 6 | no |
| 2026-11-01T03:15:00+00:00 | 2026-11-01T06:00:00+00:00 | 2.8 | false | S2 | winter | null | limits_missing | no | ok | 2 | no |
| 2026-11-02T00:05:00+00:00 | 2026-11-02T03:20:00+00:00 | 3.2 | false | S2 | winter | null | limits_missing | yes | ok | 5 | yes |
| 2026-11-02T23:10:00+00:00 | 2026-11-03T01:15:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | yes | ok | 10 | yes |
| 2026-11-03T02:05:00+00:00 | 2026-11-03T05:30:00+00:00 | 3.4 | false | S2 | winter | null | limits_missing | yes | ok | 10 | yes |
| 2026-11-06T06:25:00+00:00 | 2026-11-06T08:35:00+00:00 | 2.2 | false | S3 | winter | null | limits_missing | no | ok | 9 | yes |
| 2026-11-06T21:15:00+00:00 | 2026-11-07T01:35:00+00:00 | 4.3 | false | S2 | winter | null | limits_missing | yes | ok | 11 | yes |
| 2026-11-08T00:35:00+00:00 | 2026-11-08T06:05:00+00:00 | 5.5 | false | S2 | winter | null | limits_missing | yes | ok | 12 | yes |
| 2026-11-08T06:20:00+00:00 | 2026-11-08T09:55:00+00:00 | 3.6 | false | S3 | winter | null | limits_missing | yes | ok | 11 | yes |
| 2026-11-09T01:00:00+00:00 | 2026-11-09T06:00:00+00:00 | 5.0 | false | S2 | winter | null | limits_missing | yes | ok | 10 | no |
| 2026-11-10T06:30:00+00:00 | 2026-11-10T09:25:00+00:00 | 2.9 | false | S2 | winter | null | limits_missing | yes | ok | 11 | no |
| 2026-11-11T06:40:00+00:00 | 2026-11-11T10:25:00+00:00 | 3.8 | false | S3 | winter | null | limits_missing | yes | ok | 12 | no |
| 2026-11-12T18:00:00+00:00 | 2026-11-12T20:00:00+00:00 | 2.0 | false | S2 | winter | null | limits_missing | no | ok | 3 | no |
| 2026-11-13T05:25:00+00:00 | 2026-11-13T08:05:00+00:00 | 2.7 | false | S3 | winter | null | limits_missing | yes | ok | 7 | no |
| 2026-11-14T02:20:00+00:00 | 2026-11-14T06:50:00+00:00 | 4.5 | false | S3 | winter | null | limits_missing | yes | ok | 13 | no |
| 2026-11-14T17:30:00+00:00 | 2026-11-14T19:50:00+00:00 | 2.3 | false | S2 | winter | null | limits_missing | no | ok | 8 | no |
| 2026-11-14T23:00:00+00:00 | 2026-11-15T02:35:00+00:00 | 3.6 | false | S3 | winter | null | limits_missing | yes | ok | 13 | no |
| 2026-11-15T03:00:00+00:00 | 2026-11-15T05:45:00+00:00 | 2.8 | false | S2 | winter | null | limits_missing | yes | ok | 17 | no |
| 2026-11-15T05:15:00+00:00 | 2026-11-15T07:20:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | yes | ok | 12 | no |
| 2026-11-15T23:15:00+00:00 | 2026-11-16T07:50:00+00:00 | 8.6 | false | S3 | winter | null | limits_missing | yes | ok | 13 | no |
| 2026-11-16T17:15:00+00:00 | 2026-11-16T19:20:00+00:00 | 2.1 | false | S2 | winter | null | limits_missing | yes | ok | 18 | no |
| 2026-11-16T20:40:00+00:00 | 2026-11-16T23:40:00+00:00 | 3.0 | false | S2 | winter | null | limits_missing | yes | ok | 19 | no |
| 2026-11-17T01:20:00+00:00 | 2026-11-17T05:00:00+00:00 | 3.7 | false | S2 | winter | null | limits_missing | yes | ok | 14 | no |
| 2026-11-17T04:20:00+00:00 | 2026-11-17T07:45:00+00:00 | 3.4 | false | S3 | winter | null | limits_missing | yes | ok | 13 | no |
| 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.1 | true | S6 | winter | null | limits_missing | no | ok | 1 | no |
| 2026-11-17T22:35:00+00:00 | 2026-11-18T01:55:00+00:00 | 3.3 | false | S2 | winter | null | limits_missing | yes | ok | 17 | no |
| 2026-11-18T02:30:00+00:00 | 2026-11-18T05:00:00+00:00 | 2.5 | false | S2 | winter | null | limits_missing | yes | ok | 16 | no |
| 2026-11-18T22:00:00+00:00 | 2026-11-19T00:15:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | yes | ok | 6 | no |
| 2026-11-19T04:10:00+00:00 | 2026-11-19T07:20:00+00:00 | 3.2 | unclear | S7 | winter | null | limits_missing | no | ok | 1 | no |
| 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.9 | true | S6 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-11-20T23:25:00+00:00 | 2026-11-21T01:25:00+00:00 | 2.0 | false | S3 | winter | null | limits_missing | yes | ok | 20 | no |
| 2026-11-21T03:35:00+00:00 | 2026-11-21T06:00:00+00:00 | 2.4 | false | S3 | winter | null | limits_missing | yes | ok | 21 | no |
| 2026-11-21T20:50:00+00:00 | 2026-11-22T08:05:00+00:00 | 11.2 | false | S2 | winter | null | limits_missing | no | ok | 2 | no |
| 2026-11-22T18:05:00+00:00 | 2026-11-22T20:55:00+00:00 | 2.8 | false | S3 | winter | null | limits_missing | yes | ok | 14 | no |
| 2026-11-22T20:50:00+00:00 | 2026-11-22T23:05:00+00:00 | 2.2 | false | S2 | winter | null | limits_missing | yes | ok | 14 | no |
| 2026-11-23T01:55:00+00:00 | 2026-11-23T05:00:00+00:00 | 3.1 | false | S3 | winter | null | limits_missing | no | ok | 11 | no |
| 2026-11-23T05:15:00+00:00 | 2026-11-23T09:15:00+00:00 | 4.0 | false | S3 | winter | null | limits_missing | no | ok | 12 | no |
| 2026-11-23T15:30:00+00:00 | 2026-11-23T18:45:00+00:00 | 3.2 | false | S3 | winter | null | limits_missing | yes | ok | 22 | no |
| 2026-11-23T22:10:00+00:00 | 2026-11-24T00:50:00+00:00 | 2.7 | false | S3 | winter | null | limits_missing | yes | ok | 15 | no |
| 2026-11-28T18:45:00+00:00 | 2026-11-28T21:50:00+00:00 | 3.1 | unclear | S5 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-02T09:15:00+00:00 | 2026-12-02T11:30:00+00:00 | 2.2 | unclear | S4 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.9 | unclear | S5 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.8 | unclear | S5 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.1 | unclear | S5 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.2 | unclear | S5 | winter | null | limits_missing | no | ok | 1 | no |
| 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.2 | true | S6 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.6 | unclear | S5 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-30T09:35:00+00:00 | 2026-12-30T11:40:00+00:00 | 2.1 | unclear | S7 | winter | null | limits_missing | no | ok | 0 | no |
| 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.2 | true | S6 | winter | null | limits_missing | no | ok | 0 | no |

## Limits of the read

- one site, one year: one tenant file
- the verdicts are by the REAL-1 rules of the reference recheck, not by a person
- C is circular: rule S3 of the judge counts episodes at the same level (ADR-065 section 1, finding 4)
- the report is in-sample: the rest levels and the episodes come from the same file
