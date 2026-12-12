## Summary per arm, stuck_tolerant (counts summed over modes)

| arm | pipe false CTX-7 | pipe false now | pipe_false_dropped | pipe true CTX-7 | pipe true now | true REAL-1 | true covered now | all_true_covered | pipe true REAL-1 | pipe true covered now |
|---|---|---|---|---|---|---|---|---|---|---|
| no_config | 99 | 25 | yes | 16 | 18 | 41 | 32 | no | 16 | 7 |
| day_window_only | 99 | 25 | yes | 16 | 18 | 41 | 32 | no | 16 | 7 |
| season_map_only | 99 | 25 | yes | 16 | 18 | 41 | 32 | no | 16 | 7 |
| full | 99 | 25 | yes | 16 | 18 | 41 | 32 | no | 16 | 7 |

## Pipe channels, stuck_tolerant (counts summed over modes)

| channel | arm | side | true | false | unclear | total |
|---|---|---|---|---|---|---|
| measured_pipe_1_temp | | REAL-1 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | no_config | CTX-7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | no_config | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | day_window_only | CTX-7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | day_window_only | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | season_map_only | CTX-7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | season_map_only | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | full | CTX-7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | full | now | 7 | 4 | 0 | 11 |
| measured_pipe_2_temp | | REAL-1 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | no_config | CTX-7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | no_config | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | day_window_only | CTX-7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | day_window_only | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | season_map_only | CTX-7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | season_map_only | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | full | CTX-7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | full | now | 11 | 21 | 0 | 32 |

## REAL-1 true stuck_tolerant episodes not covered now

| arm | detector | binding_key | onset | end | duration h | rule |
|---|---|---|---|---|---|---|
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.42 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.33 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.00 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.83 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.50 | S6 |
| no_config | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.50 | S6 |
| no_config | stuck_tolerant | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.58 | S6 |
| no_config | stuck_tolerant | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.50 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.42 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.33 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.00 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.83 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.50 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.50 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.58 | S6 |
| day_window_only | stuck_tolerant | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.50 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.42 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.33 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.00 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.83 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.50 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.50 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.58 | S6 |
| season_map_only | stuck_tolerant | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.50 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.42 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.33 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.00 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.83 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.50 | S6 |
| full | stuck_tolerant | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.50 | S6 |
| full | stuck_tolerant | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.58 | S6 |
| full | stuck_tolerant | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.50 | S6 |

## Limits

- the code default document is not the greenhouse's saved config
- the REAL-1 rules compare an episode with neighbouring days that hold no other episode of the binding, so the verdict of an unchanged episode can change when other episodes disappear
- a pipe probe that freezes while heating is not demanded cannot be told from a resting pipe by these readings (ADR-055 4.5)
- the success test is computed and reported; whether the drop is clear is Eugene's judgement
- the follow-up's met counts a REAL-1 true episode lost to the heating-rest rule as explained because a reason is stated (CTX-7's definition); true covered here counts only overlap
