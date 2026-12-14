## Summary per arm, stuck_tolerant (counts summed over modes)

| arm | side | true | false | unclear | total | true covered now | alert-mode episodes |
|---|---|---|---|---|---|---|---|
| no_config | REAL-1 | 41 | 364 | 13 | 418 | 17 | |
| no_config | ctx7 | 33 | 357 | 21 | 411 | 16 | |
| no_config | heating_rest | 35 | 283 | 21 | 339 | 27 | |
| no_config | limit_rest | 35 | 258 | 22 | 315 | 27 | |
| no_config | now | 30 | 34 | 5 | 69 | | 0 |
| day_window_only | REAL-1 | 41 | 364 | 13 | 418 | 17 | |
| day_window_only | ctx7 | 33 | 357 | 21 | 411 | 16 | |
| day_window_only | heating_rest | 35 | 283 | 21 | 339 | 27 | |
| day_window_only | limit_rest | 35 | 258 | 22 | 315 | 27 | |
| day_window_only | now | 30 | 34 | 5 | 69 | | 0 |
| season_map_only | REAL-1 | 41 | 364 | 13 | 418 | 17 | |
| season_map_only | ctx7 | 33 | 357 | 21 | 411 | 16 | |
| season_map_only | heating_rest | 35 | 283 | 21 | 339 | 27 | |
| season_map_only | limit_rest | 35 | 258 | 22 | 315 | 27 | |
| season_map_only | now | 30 | 34 | 5 | 69 | | 0 |
| full | REAL-1 | 41 | 364 | 13 | 418 | 17 | |
| full | ctx7 | 33 | 357 | 21 | 411 | 16 | |
| full | heating_rest | 35 | 283 | 21 | 339 | 27 | |
| full | limit_rest | 35 | 258 | 22 | 315 | 27 | |
| full | now | 30 | 34 | 5 | 69 | | 0 |

## False episodes per channel, stuck_tolerant (counts summed over modes)

| channel | arm | REAL-1 | ctx7 | heating_rest | limit_rest | now |
|---|---|---|---|---|---|---|
| humidity | no_config | 152 | 150 | 150 | 136 | 8 |
| humidity | day_window_only | 152 | 150 | 150 | 136 | 8 |
| humidity | season_map_only | 152 | 150 | 150 | 136 | 8 |
| humidity | full | 152 | 150 | 150 | 136 | 8 |
| measured_hd | no_config | 113 | 108 | 108 | 97 | 1 |
| measured_hd | day_window_only | 113 | 108 | 108 | 97 | 1 |
| measured_hd | season_map_only | 113 | 108 | 108 | 97 | 1 |
| measured_hd | full | 113 | 108 | 108 | 97 | 1 |
| measured_pipe_1_temp | no_config | 32 | 32 | 4 | 4 | 4 |
| measured_pipe_1_temp | day_window_only | 32 | 32 | 4 | 4 | 4 |
| measured_pipe_1_temp | season_map_only | 32 | 32 | 4 | 4 | 4 |
| measured_pipe_1_temp | full | 32 | 32 | 4 | 4 | 4 |
| measured_pipe_2_temp | no_config | 67 | 67 | 21 | 21 | 21 |
| measured_pipe_2_temp | day_window_only | 67 | 67 | 21 | 21 | 21 |
| measured_pipe_2_temp | season_map_only | 67 | 67 | 21 | 21 | 21 |
| measured_pipe_2_temp | full | 67 | 67 | 21 | 21 | 21 |
| temperature | no_config | 0 | 0 | 0 | 0 | 0 |
| temperature | day_window_only | 0 | 0 | 0 | 0 | 0 |
| temperature | season_map_only | 0 | 0 | 0 | 0 | 0 |
| temperature | full | 0 | 0 | 0 | 0 | 0 |

## Channel table, stuck_tolerant (counts summed over modes)

| channel | arm | side | true | false | unclear | total |
|---|---|---|---|---|---|---|
| humidity | | REAL-1 | 13 | 152 | 5 | 170 |
| humidity | no_config | ctx7 | 8 | 150 | 10 | 168 |
| humidity | no_config | heating_rest | 8 | 150 | 10 | 168 |
| humidity | no_config | limit_rest | 8 | 136 | 11 | 155 |
| humidity | no_config | now | 2 | 8 | 3 | 13 |
| humidity | day_window_only | ctx7 | 8 | 150 | 10 | 168 |
| humidity | day_window_only | heating_rest | 8 | 150 | 10 | 168 |
| humidity | day_window_only | limit_rest | 8 | 136 | 11 | 155 |
| humidity | day_window_only | now | 2 | 8 | 3 | 13 |
| humidity | season_map_only | ctx7 | 8 | 150 | 10 | 168 |
| humidity | season_map_only | heating_rest | 8 | 150 | 10 | 168 |
| humidity | season_map_only | limit_rest | 8 | 136 | 11 | 155 |
| humidity | season_map_only | now | 2 | 8 | 3 | 13 |
| humidity | full | ctx7 | 8 | 150 | 10 | 168 |
| humidity | full | heating_rest | 8 | 150 | 10 | 168 |
| humidity | full | limit_rest | 8 | 136 | 11 | 155 |
| humidity | full | now | 2 | 8 | 3 | 13 |
| measured_hd | | REAL-1 | 3 | 113 | 8 | 124 |
| measured_hd | no_config | ctx7 | 0 | 108 | 11 | 119 |
| measured_hd | no_config | heating_rest | 0 | 108 | 11 | 119 |
| measured_hd | no_config | limit_rest | 0 | 97 | 11 | 108 |
| measured_hd | no_config | now | 1 | 1 | 2 | 4 |
| measured_hd | day_window_only | ctx7 | 0 | 108 | 11 | 119 |
| measured_hd | day_window_only | heating_rest | 0 | 108 | 11 | 119 |
| measured_hd | day_window_only | limit_rest | 0 | 97 | 11 | 108 |
| measured_hd | day_window_only | now | 1 | 1 | 2 | 4 |
| measured_hd | season_map_only | ctx7 | 0 | 108 | 11 | 119 |
| measured_hd | season_map_only | heating_rest | 0 | 108 | 11 | 119 |
| measured_hd | season_map_only | limit_rest | 0 | 97 | 11 | 108 |
| measured_hd | season_map_only | now | 1 | 1 | 2 | 4 |
| measured_hd | full | ctx7 | 0 | 108 | 11 | 119 |
| measured_hd | full | heating_rest | 0 | 108 | 11 | 119 |
| measured_hd | full | limit_rest | 0 | 97 | 11 | 108 |
| measured_hd | full | now | 1 | 1 | 2 | 4 |
| measured_pipe_1_temp | | REAL-1 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | no_config | ctx7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | no_config | heating_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | no_config | limit_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | no_config | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | day_window_only | ctx7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | day_window_only | heating_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | day_window_only | limit_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | day_window_only | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | season_map_only | ctx7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | season_map_only | heating_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | season_map_only | limit_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | season_map_only | now | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | full | ctx7 | 8 | 32 | 0 | 40 |
| measured_pipe_1_temp | full | heating_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | full | limit_rest | 7 | 4 | 0 | 11 |
| measured_pipe_1_temp | full | now | 7 | 4 | 0 | 11 |
| measured_pipe_2_temp | | REAL-1 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | no_config | ctx7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | no_config | heating_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | no_config | limit_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | no_config | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | day_window_only | ctx7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | day_window_only | heating_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | day_window_only | limit_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | day_window_only | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | season_map_only | ctx7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | season_map_only | heating_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | season_map_only | limit_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | season_map_only | now | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | full | ctx7 | 8 | 67 | 0 | 75 |
| measured_pipe_2_temp | full | heating_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | full | limit_rest | 11 | 21 | 0 | 32 |
| measured_pipe_2_temp | full | now | 11 | 21 | 0 | 32 |
| temperature | | REAL-1 | 9 | 0 | 0 | 9 |
| temperature | no_config | ctx7 | 9 | 0 | 0 | 9 |
| temperature | no_config | heating_rest | 9 | 0 | 0 | 9 |
| temperature | no_config | limit_rest | 9 | 0 | 0 | 9 |
| temperature | no_config | now | 9 | 0 | 0 | 9 |
| temperature | day_window_only | ctx7 | 9 | 0 | 0 | 9 |
| temperature | day_window_only | heating_rest | 9 | 0 | 0 | 9 |
| temperature | day_window_only | limit_rest | 9 | 0 | 0 | 9 |
| temperature | day_window_only | now | 9 | 0 | 0 | 9 |
| temperature | season_map_only | ctx7 | 9 | 0 | 0 | 9 |
| temperature | season_map_only | heating_rest | 9 | 0 | 0 | 9 |
| temperature | season_map_only | limit_rest | 9 | 0 | 0 | 9 |
| temperature | season_map_only | now | 9 | 0 | 0 | 9 |
| temperature | full | ctx7 | 9 | 0 | 0 | 9 |
| temperature | full | heating_rest | 9 | 0 | 0 | 9 |
| temperature | full | limit_rest | 9 | 0 | 0 | 9 |
| temperature | full | now | 9 | 0 | 0 | 9 |

## True episodes kept now, per arm, side and channel

| arm | side | channel | true | covered |
|---|---|---|---|---|
| no_config | REAL-1 | all | 41 | 17 |
| no_config | REAL-1 | humidity | 13 | 0 |
| no_config | REAL-1 | measured_hd | 3 | 1 |
| no_config | REAL-1 | measured_pipe_1_temp | 8 | 1 |
| no_config | REAL-1 | measured_pipe_2_temp | 8 | 6 |
| no_config | REAL-1 | temperature | 9 | 9 |
| no_config | ctx7 | all | 33 | 16 |
| no_config | ctx7 | humidity | 8 | 0 |
| no_config | ctx7 | measured_hd | 0 | 0 |
| no_config | ctx7 | measured_pipe_1_temp | 8 | 1 |
| no_config | ctx7 | measured_pipe_2_temp | 8 | 6 |
| no_config | ctx7 | temperature | 9 | 9 |
| no_config | heating_rest | all | 35 | 27 |
| no_config | heating_rest | humidity | 8 | 0 |
| no_config | heating_rest | measured_hd | 0 | 0 |
| no_config | heating_rest | measured_pipe_1_temp | 7 | 7 |
| no_config | heating_rest | measured_pipe_2_temp | 11 | 11 |
| no_config | heating_rest | temperature | 9 | 9 |
| no_config | limit_rest | all | 35 | 27 |
| no_config | limit_rest | humidity | 8 | 0 |
| no_config | limit_rest | measured_hd | 0 | 0 |
| no_config | limit_rest | measured_pipe_1_temp | 7 | 7 |
| no_config | limit_rest | measured_pipe_2_temp | 11 | 11 |
| no_config | limit_rest | temperature | 9 | 9 |
| day_window_only | REAL-1 | all | 41 | 17 |
| day_window_only | REAL-1 | humidity | 13 | 0 |
| day_window_only | REAL-1 | measured_hd | 3 | 1 |
| day_window_only | REAL-1 | measured_pipe_1_temp | 8 | 1 |
| day_window_only | REAL-1 | measured_pipe_2_temp | 8 | 6 |
| day_window_only | REAL-1 | temperature | 9 | 9 |
| day_window_only | ctx7 | all | 33 | 16 |
| day_window_only | ctx7 | humidity | 8 | 0 |
| day_window_only | ctx7 | measured_hd | 0 | 0 |
| day_window_only | ctx7 | measured_pipe_1_temp | 8 | 1 |
| day_window_only | ctx7 | measured_pipe_2_temp | 8 | 6 |
| day_window_only | ctx7 | temperature | 9 | 9 |
| day_window_only | heating_rest | all | 35 | 27 |
| day_window_only | heating_rest | humidity | 8 | 0 |
| day_window_only | heating_rest | measured_hd | 0 | 0 |
| day_window_only | heating_rest | measured_pipe_1_temp | 7 | 7 |
| day_window_only | heating_rest | measured_pipe_2_temp | 11 | 11 |
| day_window_only | heating_rest | temperature | 9 | 9 |
| day_window_only | limit_rest | all | 35 | 27 |
| day_window_only | limit_rest | humidity | 8 | 0 |
| day_window_only | limit_rest | measured_hd | 0 | 0 |
| day_window_only | limit_rest | measured_pipe_1_temp | 7 | 7 |
| day_window_only | limit_rest | measured_pipe_2_temp | 11 | 11 |
| day_window_only | limit_rest | temperature | 9 | 9 |
| season_map_only | REAL-1 | all | 41 | 17 |
| season_map_only | REAL-1 | humidity | 13 | 0 |
| season_map_only | REAL-1 | measured_hd | 3 | 1 |
| season_map_only | REAL-1 | measured_pipe_1_temp | 8 | 1 |
| season_map_only | REAL-1 | measured_pipe_2_temp | 8 | 6 |
| season_map_only | REAL-1 | temperature | 9 | 9 |
| season_map_only | ctx7 | all | 33 | 16 |
| season_map_only | ctx7 | humidity | 8 | 0 |
| season_map_only | ctx7 | measured_hd | 0 | 0 |
| season_map_only | ctx7 | measured_pipe_1_temp | 8 | 1 |
| season_map_only | ctx7 | measured_pipe_2_temp | 8 | 6 |
| season_map_only | ctx7 | temperature | 9 | 9 |
| season_map_only | heating_rest | all | 35 | 27 |
| season_map_only | heating_rest | humidity | 8 | 0 |
| season_map_only | heating_rest | measured_hd | 0 | 0 |
| season_map_only | heating_rest | measured_pipe_1_temp | 7 | 7 |
| season_map_only | heating_rest | measured_pipe_2_temp | 11 | 11 |
| season_map_only | heating_rest | temperature | 9 | 9 |
| season_map_only | limit_rest | all | 35 | 27 |
| season_map_only | limit_rest | humidity | 8 | 0 |
| season_map_only | limit_rest | measured_hd | 0 | 0 |
| season_map_only | limit_rest | measured_pipe_1_temp | 7 | 7 |
| season_map_only | limit_rest | measured_pipe_2_temp | 11 | 11 |
| season_map_only | limit_rest | temperature | 9 | 9 |
| full | REAL-1 | all | 41 | 17 |
| full | REAL-1 | humidity | 13 | 0 |
| full | REAL-1 | measured_hd | 3 | 1 |
| full | REAL-1 | measured_pipe_1_temp | 8 | 1 |
| full | REAL-1 | measured_pipe_2_temp | 8 | 6 |
| full | REAL-1 | temperature | 9 | 9 |
| full | ctx7 | all | 33 | 16 |
| full | ctx7 | humidity | 8 | 0 |
| full | ctx7 | measured_hd | 0 | 0 |
| full | ctx7 | measured_pipe_1_temp | 8 | 1 |
| full | ctx7 | measured_pipe_2_temp | 8 | 6 |
| full | ctx7 | temperature | 9 | 9 |
| full | heating_rest | all | 35 | 27 |
| full | heating_rest | humidity | 8 | 0 |
| full | heating_rest | measured_hd | 0 | 0 |
| full | heating_rest | measured_pipe_1_temp | 7 | 7 |
| full | heating_rest | measured_pipe_2_temp | 11 | 11 |
| full | heating_rest | temperature | 9 | 9 |
| full | limit_rest | all | 35 | 27 |
| full | limit_rest | humidity | 8 | 0 |
| full | limit_rest | measured_hd | 0 | 0 |
| full | limit_rest | measured_pipe_1_temp | 7 | 7 |
| full | limit_rest | measured_pipe_2_temp | 11 | 11 |
| full | limit_rest | temperature | 9 | 9 |

## True episodes not covered now

| arm | side | channel | onset | end | duration h | rule | level_position | min duration h | shorter than min |
|---|---|---|---|---|---|---|---|---|---|
| no_config | REAL-1 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.916667 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.75 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.583333 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | measured_hd | 2026-12-26T00:05:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | measured_hd | 2026-12-26T04:50:00+00:00 | 2026-12-26T07:00:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| no_config | REAL-1 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| no_config | ctx7 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | ctx7 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| no_config | ctx7 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| no_config | heating_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| no_config | heating_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| no_config | limit_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.916667 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.75 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.583333 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | measured_hd | 2026-12-26T00:05:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | measured_hd | 2026-12-26T04:50:00+00:00 | 2026-12-26T07:00:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| day_window_only | REAL-1 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| day_window_only | ctx7 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| day_window_only | ctx7 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| day_window_only | heating_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| day_window_only | heating_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| day_window_only | limit_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.916667 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.75 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.583333 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | measured_hd | 2026-12-26T00:05:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | measured_hd | 2026-12-26T04:50:00+00:00 | 2026-12-26T07:00:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| season_map_only | REAL-1 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| season_map_only | ctx7 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| season_map_only | ctx7 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| season_map_only | heating_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| season_map_only | heating_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| season_map_only | limit_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.916667 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.75 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.583333 | S6 | inside | 4.0 | yes |
| full | REAL-1 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | REAL-1 | measured_hd | 2026-12-26T00:05:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | REAL-1 | measured_hd | 2026-12-26T04:50:00+00:00 | 2026-12-26T07:00:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| full | REAL-1 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| full | REAL-1 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| full | ctx7 | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| full | ctx7 | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | ctx7 | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 2026-07-04T17:35:00+00:00 | 4.416667 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 2026-07-09T06:55:00+00:00 | 4.333333 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 2026-07-25T08:20:00+00:00 | 4.75 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 2026-08-11T16:45:00+00:00 | 7.0 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 2026-11-06T05:35:00+00:00 | 4.833333 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 2026-11-06T22:40:00+00:00 | 4.5 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 2026-11-07T03:00:00+00:00 | 4.5 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2026-08-09T07:15:00+00:00 | 2.583333 | S6 | inside | null | null |
| full | ctx7 | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2026-12-31T09:10:00+00:00 | 2.5 | S6 | inside | null | null |
| full | heating_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| full | heating_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.666667 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.0 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.5 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083333 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.916667 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.166667 | S6 | inside | 4.0 | yes |
| full | limit_rest | humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.25 | S6 | inside | 4.0 | yes |

## Binding states now, stuck_tolerant

| arm | channel | state | state_reason | params_has_limit_always | params_has_min_duration | alert episodes | shadow episodes |
|---|---|---|---|---|---|---|---|
| no_config | humidity | shadow | shadow: budget not yet met | yes | yes | 0 | 13 |
| no_config | measured_hd | shadow | shadow: budget not yet met | yes | yes | 0 | 4 |
| no_config | measured_pipe_1_temp | shadow | shadow: budget not yet met | no | no | 0 | 11 |
| no_config | measured_pipe_2_temp | shadow | shadow: budget not yet met | no | no | 0 | 32 |
| no_config | measured_plant_temp | shadow | shadow: budget not yet met | no | no | 0 | 0 |
| no_config | temperature | shadow | shadow: budget not yet met | no | no | 0 | 9 |
| day_window_only | humidity | shadow | shadow: budget not yet met | yes | yes | 0 | 13 |
| day_window_only | measured_hd | shadow | shadow: budget not yet met | yes | yes | 0 | 4 |
| day_window_only | measured_pipe_1_temp | shadow | shadow: budget not yet met | no | no | 0 | 11 |
| day_window_only | measured_pipe_2_temp | shadow | shadow: budget not yet met | no | no | 0 | 32 |
| day_window_only | measured_plant_temp | shadow | shadow: budget not yet met | no | no | 0 | 0 |
| day_window_only | temperature | shadow | shadow: budget not yet met | no | no | 0 | 9 |
| season_map_only | humidity | shadow | shadow: budget not yet met | yes | yes | 0 | 13 |
| season_map_only | measured_hd | shadow | shadow: budget not yet met | yes | yes | 0 | 4 |
| season_map_only | measured_pipe_1_temp | shadow | shadow: budget not yet met | no | no | 0 | 11 |
| season_map_only | measured_pipe_2_temp | shadow | shadow: budget not yet met | no | no | 0 | 32 |
| season_map_only | measured_plant_temp | shadow | shadow: budget not yet met | no | no | 0 | 0 |
| season_map_only | temperature | shadow | shadow: budget not yet met | no | no | 0 | 9 |
| full | humidity | shadow | shadow: budget not yet met | yes | yes | 0 | 13 |
| full | measured_hd | shadow | shadow: budget not yet met | yes | yes | 0 | 4 |
| full | measured_pipe_1_temp | shadow | shadow: budget not yet met | no | no | 0 | 11 |
| full | measured_pipe_2_temp | shadow | shadow: budget not yet met | no | no | 0 | 32 |
| full | measured_plant_temp | shadow | shadow: budget not yet met | no | no | 0 | 0 |
| full | temperature | shadow | shadow: budget not yet met | no | no | 0 | 9 |

## Limits

- the code default document is not the greenhouse's saved config
- the REAL-1 rules compare an episode with neighbouring days that hold no other episode of the binding, so the verdict of an unchanged episode can change when other episodes disappear
- true kept counts overlap by a current episode of the same binding, whatever that episode's verdict
- the minimum duration of ADR-061 D2 was chosen on this tenant file, so this measurement is in-sample for it
- a moisture probe stuck at exactly its physical limit is not flagged by stuck_tolerant since ADR-061 D1
- the figures are reported; whether the trade is acceptable is Eugene's judgement
