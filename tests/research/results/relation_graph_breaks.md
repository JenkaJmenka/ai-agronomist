# Relation graph breaks (relation_graph_breaks)

## Not testable (M3, ADR-064 §1 item 2)

| driver | response | relation id | kind | condition | state | calibration windows | calibration not testable | calibration driver_still | calibration coverage | test windows | test not testable | test driver_still | test coverage |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| humidity | measured_hd | rh_defines_deficit | identity | always | identity_excluded | 26208 | 1.000 | 0.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 |
| light | measured_plant_temp | radiation_heats_canopy | physical | day | unpowered | 26208 | 0.963 | 0.472 | 0.491 | 24192 | 0.972 | 0.547 | 0.425 |
| light | temperature | radiation_heats_air | physical | day | unpowered | 26208 | 0.963 | 0.472 | 0.491 | 24192 | 0.971 | 0.546 | 0.425 |
| measured_leeward_vent_2 | humidity | vent_lowers_rh | physical | always | unpowered | 26208 | 0.964 | 0.931 | 0.033 | 24192 | 0.967 | 0.967 | 0.000 |
| temperature | measured_hd | air_temperature_raises_deficit | identity | always | identity_excluded | 26208 | 1.000 | 0.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 |
| temperature | measured_plant_temp | canopy_follows_air | physical | always | unpowered | 26208 | 0.625 | 0.592 | 0.033 | 24192 | 0.674 | 0.674 | 0.000 |

| channel | powered link | calibration windows | calibration not testable | calibration driver_still | calibration coverage | calibration no_powered_link | calibration broken | test windows | test not testable | test driver_still | test coverage | test no_powered_link | test broken |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| humidity | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |
| light | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |
| measured_hd | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |
| measured_leeward_vent_2 | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |
| measured_plant_temp | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |
| temperature | no | 26208 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 | 24192 | 1.000 | 0.000 | 0.000 | 1.000 | 0.000 |

The reason no_powered_link of a channel is all or nothing since RG-3's second pass (an unpowered link is silent, ADR-064 §17.3): a channel without a powered link reads it in every window, so the shares of driver_still and coverage above are shares of the windows of a channel that has a powered link.

Nodes without a confirmed link (not scored): calculated_heating_temp, measured_pipe_1_temp, measured_pipe_2_temp, measured_screen_1, outdoor_temp, wind_speed.

## k and power

- k: —; usable: no; reason: no_powered_link_at_k; first k on both checks: 3.0 (all weeks 3.0, forward 2.5); power judged at k —
- links powered at k: 0 of 4 voting links
- channels with a powered link: 0 of 6
- channels without a powered link (they can never read broken; every episode on them reads not_testable, no_powered_link): humidity, light, measured_hd, measured_leeward_vent_2, measured_plant_temp, temperature

| k | links powered |
|---|---|
| 2.0 | 3 |
| 2.5 | 2 |
| 3.0 | 0 |
| 3.5 | 0 |
| 4.0 | 0 |
| 4.5 | 0 |
| 5.0 | 0 |
| 5.5 | 0 |
| 6.0 | 0 |
| 6.5 | 0 |
| 7.0 | 0 |
| 7.5 | 0 |
| 8.0 | 0 |
| 8.5 | 0 |
| 9.0 | 0 |
| 9.5 | 0 |
| 10.0 | 0 |
| 10.5 | 0 |
| 11.0 | 0 |
| 11.5 | 0 |
| 12.0 | 0 |

| driver | response | relation id | kind | state | power_reason | gain_windows | gain_windows_min |
|---|---|---|---|---|---|---|---|
| humidity | measured_hd | rh_defines_deficit | identity | identity_excluded | — | 0 | 288 |
| light | measured_plant_temp | radiation_heats_canopy | physical | unpowered | graph_has_no_k | 1033 | 288 |
| light | temperature | radiation_heats_air | physical | unpowered | graph_has_no_k | 918 | 288 |
| measured_leeward_vent_2 | humidity | vent_lowers_rh | physical | unpowered | graph_has_no_k | 957 | 288 |
| temperature | measured_hd | air_temperature_raises_deficit | identity | identity_excluded | — | 0 | 288 |
| temperature | measured_plant_temp | canopy_follows_air | physical | unpowered | graph_has_no_k | 9855 | 288 |

## Lines

humidity_link_stable: not met — 0 of 2 confirmed links touching a relative_humidity node are non-identity, powered and stable on the test weeks (non-identity 1, powered 0) (no non-identity humidity link is powered at k)
separates_humidity_episodes: not met — true 0 of 8 broken, Wilson 95 % [0.000, 0.324]; false 0 of 136 broken, Wilson 95 % [0.000, 0.027]; unclear 0 of 11 broken (shown, not read)
budget: not met — episodes per clean test week median 0.000 (<= 1.000), p90 0.000 (<= 3.000), max 0 over 12 weeks; k —, links powered at k 0 of 4, channels with a powered link 0 of 6 (the graph is unusable (no_powered_link_at_k))

## M5: stuck_tolerant humidity episodes (BACKLOG-36)

From tests/research/results/real_data_recheck_deficit_min_duration.json (commit e250d1672b0eaf0d7967bc0ceaf3760605edec20), arm full, detector stuck_tolerant; channels with quantity relative_humidity by the inventory: humidity.

| verdict | broken | holds | not_testable: driver_still | not_testable: coverage | not_testable: no_powered_link | total |
|---|---|---|---|---|---|---|
| true | 0 | 0 | 0 | 0 | 8 | 8 |
| false | 0 | 0 | 0 | 0 | 136 | 136 |
| unclear | 0 | 0 | 0 | 0 | 11 | 11 |

Link measured_leeward_vent_2 -> humidity (vent_lowers_rh; powered: no):

| verdict | broken | holds | not_testable: driver_still | not_testable: coverage | not_testable: no_powered_link | total |
|---|---|---|---|---|---|---|
| true | 0 | 0 | 0 | 0 | 8 | 8 |
| false | 0 | 0 | 0 | 0 | 136 | 136 |
| unclear | 0 | 0 | 0 | 0 | 11 | 11 |

| channel | onset | end | duration (h) | verdict | status | reason | windows read | testable windows |
|---|---|---|---|---|---|---|---|---|
| humidity | 2026-01-01T04:30:00+00:00 | 2026-01-01T08:05:00+00:00 | 3.583 | false | not_testable | no_powered_link | 20 | 0 |
| humidity | 2026-01-01T20:30:00+00:00 | 2026-01-01T22:40:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-01-03T00:00:00+00:00 | 2026-01-03T02:05:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-01-03T09:15:00+00:00 | 2026-01-03T11:15:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-04T06:20:00+00:00 | 2026-01-04T09:10:00+00:00 | 2.833 | false | not_testable | no_powered_link | 11 | 0 |
| humidity | 2026-01-06T10:55:00+00:00 | 2026-01-06T12:55:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-08T04:45:00+00:00 | 2026-01-08T06:45:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-08T06:20:00+00:00 | 2026-01-08T08:45:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-01-09T06:10:00+00:00 | 2026-01-09T09:25:00+00:00 | 3.250 | false | not_testable | no_powered_link | 16 | 0 |
| humidity | 2026-01-13T12:40:00+00:00 | 2026-01-13T14:40:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-13T21:35:00+00:00 | 2026-01-13T23:45:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-01-14T07:35:00+00:00 | 2026-01-14T09:35:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-15T06:50:00+00:00 | 2026-01-15T08:50:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-15T08:25:00+00:00 | 2026-01-15T11:30:00+00:00 | 3.083 | false | not_testable | no_powered_link | 14 | 0 |
| humidity | 2026-01-16T07:30:00+00:00 | 2026-01-16T09:30:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-16T08:40:00+00:00 | 2026-01-16T11:10:00+00:00 | 2.500 | false | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-01-17T10:55:00+00:00 | 2026-01-17T12:55:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-18T22:00:00+00:00 | 2026-01-19T00:10:00+00:00 | 2.167 | unclear | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-01-18T23:40:00+00:00 | 2026-01-19T01:45:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-01-19T07:25:00+00:00 | 2026-01-19T09:35:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-01-22T06:45:00+00:00 | 2026-01-22T08:45:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-22T12:05:00+00:00 | 2026-01-22T14:15:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-01-22T21:35:00+00:00 | 2026-01-22T23:35:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-01-24T09:15:00+00:00 | 2026-01-24T11:40:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-01-24T22:25:00+00:00 | 2026-01-25T00:30:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-01-25T07:05:00+00:00 | 2026-01-25T09:40:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-01-25T08:50:00+00:00 | 2026-01-25T11:15:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-01-26T07:15:00+00:00 | 2026-01-26T11:35:00+00:00 | 4.333 | false | not_testable | no_powered_link | 29 | 0 |
| humidity | 2026-01-27T22:05:00+00:00 | 2026-01-28T00:40:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-01-31T06:20:00+00:00 | 2026-01-31T08:35:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | 2.667 | true | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-02-04T07:50:00+00:00 | 2026-02-04T10:00:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-02-05T04:55:00+00:00 | 2026-02-05T06:55:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-02-05T06:40:00+00:00 | 2026-02-05T09:30:00+00:00 | 2.833 | false | not_testable | no_powered_link | 11 | 0 |
| humidity | 2026-02-05T10:15:00+00:00 | 2026-02-05T12:25:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-02-06T08:05:00+00:00 | 2026-02-06T10:30:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | 2.000 | true | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-02-07T08:45:00+00:00 | 2026-02-07T11:30:00+00:00 | 2.750 | false | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-02-08T14:00:00+00:00 | 2026-02-08T16:25:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-02-09T04:55:00+00:00 | 2026-02-09T07:15:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-02-09T12:30:00+00:00 | 2026-02-09T15:15:00+00:00 | 2.750 | false | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-02-10T08:05:00+00:00 | 2026-02-10T10:25:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-02-11T20:35:00+00:00 | 2026-02-11T22:45:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-02-12T23:45:00+00:00 | 2026-02-13T01:50:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-02-15T08:45:00+00:00 | 2026-02-15T11:20:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-02-16T05:15:00+00:00 | 2026-02-16T07:30:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-02-17T06:00:00+00:00 | 2026-02-17T08:15:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-02-17T19:45:00+00:00 | 2026-02-17T21:55:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-02-18T04:35:00+00:00 | 2026-02-18T06:35:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-02-22T21:15:00+00:00 | 2026-02-22T23:55:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-02-23T03:05:00+00:00 | 2026-02-23T05:55:00+00:00 | 2.833 | false | not_testable | no_powered_link | 11 | 0 |
| humidity | 2026-02-26T23:05:00+00:00 | 2026-02-27T01:40:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-02-28T04:30:00+00:00 | 2026-02-28T06:50:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-02-28T06:50:00+00:00 | 2026-02-28T08:55:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-03-01T21:35:00+00:00 | 2026-03-02T00:40:00+00:00 | 3.083 | false | not_testable | no_powered_link | 14 | 0 |
| humidity | 2026-03-02T02:20:00+00:00 | 2026-03-02T04:25:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-03-02T06:55:00+00:00 | 2026-03-02T09:25:00+00:00 | 2.500 | false | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-03-03T22:25:00+00:00 | 2026-03-04T01:05:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-03-11T05:50:00+00:00 | 2026-03-11T08:00:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-03-21T21:50:00+00:00 | 2026-03-22T03:10:00+00:00 | 5.333 | false | not_testable | no_powered_link | 41 | 0 |
| humidity | 2026-03-24T05:35:00+00:00 | 2026-03-24T08:10:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-03-26T05:05:00+00:00 | 2026-03-26T07:05:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-03-28T22:25:00+00:00 | 2026-03-29T00:40:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-03-29T23:30:00+00:00 | 2026-03-30T01:40:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-04-02T06:00:00+00:00 | 2026-04-02T08:05:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-04-06T08:20:00+00:00 | 2026-04-06T10:20:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-04-07T06:50:00+00:00 | 2026-04-07T09:35:00+00:00 | 2.750 | false | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-04-09T05:45:00+00:00 | 2026-04-09T07:50:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-04-17T04:05:00+00:00 | 2026-04-17T06:20:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-04-18T03:00:00+00:00 | 2026-04-18T05:00:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | 2.500 | true | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-05-07T18:10:00+00:00 | 2026-05-07T20:15:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-05-10T05:35:00+00:00 | 2026-05-10T07:40:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-05-12T01:20:00+00:00 | 2026-05-12T04:10:00+00:00 | 2.833 | false | not_testable | no_powered_link | 11 | 0 |
| humidity | 2026-05-12T04:15:00+00:00 | 2026-05-12T06:35:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-05-16T04:30:00+00:00 | 2026-05-16T06:30:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-05-18T00:25:00+00:00 | 2026-05-18T02:45:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-05-19T01:05:00+00:00 | 2026-05-19T03:45:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-05-19T22:40:00+00:00 | 2026-05-20T01:10:00+00:00 | 2.500 | false | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-05-21T04:20:00+00:00 | 2026-05-21T06:25:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-06-02T02:20:00+00:00 | 2026-06-02T06:45:00+00:00 | 4.417 | false | not_testable | no_powered_link | 30 | 0 |
| humidity | 2026-06-17T05:25:00+00:00 | 2026-06-17T07:50:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-06-29T02:55:00+00:00 | 2026-06-29T05:05:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-06-30T00:35:00+00:00 | 2026-06-30T03:05:00+00:00 | 2.500 | false | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-07-12T01:30:00+00:00 | 2026-07-12T03:30:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-07-23T04:35:00+00:00 | 2026-07-23T07:10:00+00:00 | 2.583 | false | not_testable | no_powered_link | 8 | 0 |
| humidity | 2026-07-24T02:45:00+00:00 | 2026-07-24T04:45:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-08-02T02:15:00+00:00 | 2026-08-02T04:15:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-08-03T02:25:00+00:00 | 2026-08-03T04:45:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-08-06T01:45:00+00:00 | 2026-08-06T03:45:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-08-06T05:30:00+00:00 | 2026-08-06T07:45:00+00:00 | 2.250 | unclear | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-08-12T01:15:00+00:00 | 2026-08-12T03:20:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-09-06T02:35:00+00:00 | 2026-09-06T04:55:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | 2.250 | true | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-09-30T00:55:00+00:00 | 2026-09-30T02:55:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-10-13T23:00:00+00:00 | 2026-10-14T01:10:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-10-15T01:05:00+00:00 | 2026-10-15T04:05:00+00:00 | 3.000 | false | not_testable | no_powered_link | 13 | 0 |
| humidity | 2026-10-18T15:45:00+00:00 | 2026-10-18T17:45:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-10-20T20:15:00+00:00 | 2026-10-20T22:25:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-10-21T06:45:00+00:00 | 2026-10-21T09:10:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-10-21T20:20:00+00:00 | 2026-10-21T22:20:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-10-25T08:05:00+00:00 | 2026-10-25T10:25:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-10-26T00:40:00+00:00 | 2026-10-26T03:20:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-10-26T04:45:00+00:00 | 2026-10-26T08:50:00+00:00 | 4.083 | false | not_testable | no_powered_link | 26 | 0 |
| humidity | 2026-10-28T22:30:00+00:00 | 2026-10-29T03:20:00+00:00 | 4.833 | false | not_testable | no_powered_link | 35 | 0 |
| humidity | 2026-10-30T01:35:00+00:00 | 2026-10-30T05:55:00+00:00 | 4.333 | false | not_testable | no_powered_link | 29 | 0 |
| humidity | 2026-11-01T00:40:00+00:00 | 2026-11-01T03:35:00+00:00 | 2.917 | false | not_testable | no_powered_link | 12 | 0 |
| humidity | 2026-11-01T03:15:00+00:00 | 2026-11-01T06:00:00+00:00 | 2.750 | false | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-11-02T00:05:00+00:00 | 2026-11-02T03:20:00+00:00 | 3.250 | false | not_testable | no_powered_link | 16 | 0 |
| humidity | 2026-11-02T23:10:00+00:00 | 2026-11-03T01:15:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-11-03T02:05:00+00:00 | 2026-11-03T05:30:00+00:00 | 3.417 | false | not_testable | no_powered_link | 18 | 0 |
| humidity | 2026-11-06T06:25:00+00:00 | 2026-11-06T08:35:00+00:00 | 2.167 | false | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-11-06T21:15:00+00:00 | 2026-11-07T01:35:00+00:00 | 4.333 | false | not_testable | no_powered_link | 29 | 0 |
| humidity | 2026-11-08T00:35:00+00:00 | 2026-11-08T06:05:00+00:00 | 5.500 | false | not_testable | no_powered_link | 43 | 0 |
| humidity | 2026-11-08T06:20:00+00:00 | 2026-11-08T09:55:00+00:00 | 3.583 | false | not_testable | no_powered_link | 20 | 0 |
| humidity | 2026-11-09T01:00:00+00:00 | 2026-11-09T06:00:00+00:00 | 5.000 | false | not_testable | no_powered_link | 37 | 0 |
| humidity | 2026-11-10T06:30:00+00:00 | 2026-11-10T09:25:00+00:00 | 2.917 | false | not_testable | no_powered_link | 12 | 0 |
| humidity | 2026-11-11T06:40:00+00:00 | 2026-11-11T10:25:00+00:00 | 3.750 | false | not_testable | no_powered_link | 22 | 0 |
| humidity | 2026-11-12T18:00:00+00:00 | 2026-11-12T20:00:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-11-13T05:25:00+00:00 | 2026-11-13T08:05:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-11-14T02:20:00+00:00 | 2026-11-14T06:50:00+00:00 | 4.500 | false | not_testable | no_powered_link | 31 | 0 |
| humidity | 2026-11-14T17:30:00+00:00 | 2026-11-14T19:50:00+00:00 | 2.333 | false | not_testable | no_powered_link | 5 | 0 |
| humidity | 2026-11-14T23:00:00+00:00 | 2026-11-15T02:35:00+00:00 | 3.583 | false | not_testable | no_powered_link | 20 | 0 |
| humidity | 2026-11-15T03:00:00+00:00 | 2026-11-15T05:45:00+00:00 | 2.750 | false | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-11-15T05:15:00+00:00 | 2026-11-15T07:20:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-11-15T23:15:00+00:00 | 2026-11-16T07:50:00+00:00 | 8.583 | false | not_testable | no_powered_link | 80 | 0 |
| humidity | 2026-11-16T17:15:00+00:00 | 2026-11-16T19:20:00+00:00 | 2.083 | false | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-11-16T20:40:00+00:00 | 2026-11-16T23:40:00+00:00 | 3.000 | false | not_testable | no_powered_link | 13 | 0 |
| humidity | 2026-11-17T01:20:00+00:00 | 2026-11-17T05:00:00+00:00 | 3.667 | false | not_testable | no_powered_link | 21 | 0 |
| humidity | 2026-11-17T04:20:00+00:00 | 2026-11-17T07:45:00+00:00 | 3.417 | false | not_testable | no_powered_link | 18 | 0 |
| humidity | 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | 2.083 | true | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-11-17T22:35:00+00:00 | 2026-11-18T01:55:00+00:00 | 3.333 | false | not_testable | no_powered_link | 17 | 0 |
| humidity | 2026-11-18T02:30:00+00:00 | 2026-11-18T05:00:00+00:00 | 2.500 | false | not_testable | no_powered_link | 7 | 0 |
| humidity | 2026-11-18T22:00:00+00:00 | 2026-11-19T00:15:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-11-19T04:10:00+00:00 | 2026-11-19T07:20:00+00:00 | 3.167 | unclear | not_testable | no_powered_link | 15 | 0 |
| humidity | 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | 3.917 | true | not_testable | no_powered_link | 24 | 0 |
| humidity | 2026-11-20T23:25:00+00:00 | 2026-11-21T01:25:00+00:00 | 2.000 | false | not_testable | no_powered_link | 1 | 0 |
| humidity | 2026-11-21T03:35:00+00:00 | 2026-11-21T06:00:00+00:00 | 2.417 | false | not_testable | no_powered_link | 6 | 0 |
| humidity | 2026-11-21T20:50:00+00:00 | 2026-11-22T08:05:00+00:00 | 11.250 | false | not_testable | no_powered_link | 112 | 0 |
| humidity | 2026-11-22T18:05:00+00:00 | 2026-11-22T20:55:00+00:00 | 2.833 | false | not_testable | no_powered_link | 11 | 0 |
| humidity | 2026-11-22T20:50:00+00:00 | 2026-11-22T23:05:00+00:00 | 2.250 | false | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-11-23T01:55:00+00:00 | 2026-11-23T05:00:00+00:00 | 3.083 | false | not_testable | no_powered_link | 14 | 0 |
| humidity | 2026-11-23T05:15:00+00:00 | 2026-11-23T09:15:00+00:00 | 4.000 | false | not_testable | no_powered_link | 25 | 0 |
| humidity | 2026-11-23T15:30:00+00:00 | 2026-11-23T18:45:00+00:00 | 3.250 | false | not_testable | no_powered_link | 16 | 0 |
| humidity | 2026-11-23T22:10:00+00:00 | 2026-11-24T00:50:00+00:00 | 2.667 | false | not_testable | no_powered_link | 9 | 0 |
| humidity | 2026-11-28T18:45:00+00:00 | 2026-11-28T21:50:00+00:00 | 3.083 | unclear | not_testable | no_powered_link | 14 | 0 |
| humidity | 2026-12-02T09:15:00+00:00 | 2026-12-02T11:30:00+00:00 | 2.250 | unclear | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-12-25T20:55:00+00:00 | 2026-12-25T23:50:00+00:00 | 2.917 | unclear | not_testable | no_powered_link | 12 | 0 |
| humidity | 2026-12-25T23:35:00+00:00 | 2026-12-26T02:20:00+00:00 | 2.750 | unclear | not_testable | no_powered_link | 10 | 0 |
| humidity | 2026-12-26T21:35:00+00:00 | 2026-12-26T23:40:00+00:00 | 2.083 | unclear | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-12-26T23:55:00+00:00 | 2026-12-27T02:10:00+00:00 | 2.250 | unclear | not_testable | no_powered_link | 4 | 0 |
| humidity | 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | 2.167 | true | not_testable | no_powered_link | 3 | 0 |
| humidity | 2026-12-28T22:35:00+00:00 | 2026-12-29T02:10:00+00:00 | 3.583 | unclear | not_testable | no_powered_link | 20 | 0 |
| humidity | 2026-12-30T09:35:00+00:00 | 2026-12-30T11:40:00+00:00 | 2.083 | unclear | not_testable | no_powered_link | 2 | 0 |
| humidity | 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | 2.250 | true | not_testable | no_powered_link | 4 | 0 |

## Budget (M3, the graph's alerts on the clean frame)

| weeks | split | median | p90 | max per week | episodes |
|---|---|---|---|---|---|
| 12 | test | 0.000 | 0.000 | 0 | 0 |
| 13 | calibration | 0.000 | 0.000 | 0 | 0 |

## M4: injected faults (RR-1 harness)

- rules: copied from tests/research/results/baseline_rules.json (rules_upload), source commit 432ee570577152d32b23354efd1f7b5181860b46
- relation_spike_v2: copied from tests/research/results/relation_spike_v2.json (boosted_trees:S-roles:12h:m0.95:d0), source commit 9db5573e1186710a020214e9983fd2e20dacc2f3

Split test:

| family | variant | graph recall | graph clean coincidence | rules recall | rules clean coincidence | spike v2 recall | spike v2 clean coincidence |
|---|---|---|---|---|---|---|---|
| spike | default | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 24/24 [0.862, 1.000] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| temperature_stuck | default | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 22/24 [0.742, 0.977] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| noise | default | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 24/24 [0.862, 1.000] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| level_shift | default | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 24/24 [0.862, 1.000] | 0/24 [0.000, 0.138] | 24/24 [0.862, 1.000] | 0/24 [0.000, 0.138] |
| rh_offset | default | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 1/24 [0.007, 0.202] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| decouple_temp_up | delta_2 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| decouple_temp_up | delta_3 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 16/24 [0.467, 0.820] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| decouple_temp_up | delta_4 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 18/24 [0.551, 0.880] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| decouple_light_down | f_0.5 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| decouple_light_down | f_0.25 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_stuck | 8h_sigma_0 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 17/24 [0.508, 0.851] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_stuck | 8h_sigma_0.1 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_stuck | 8h_sigma_0.3 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_stuck | 8h_sigma_0.5 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_stuck | 24h_sigma_0 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 17/24 [0.508, 0.851] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] |
| humidity_stuck | 24h_sigma_0.1 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 21/24 [0.690, 0.957] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 0/24 [0.000, 0.138] |
| humidity_stuck | 24h_sigma_0.3 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 19/24 [0.595, 0.908] | 0/24 [0.000, 0.138] | 1/24 [0.007, 0.202] | 0/24 [0.000, 0.138] |
| humidity_stuck | 24h_sigma_0.5 | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 16/24 [0.467, 0.820] | 0/24 [0.000, 0.138] | 1/24 [0.007, 0.202] | 0/24 [0.000, 0.138] |
| humidity_offset | +10_12h | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 1/24 [0.007, 0.202] | 0/24 [0.000, 0.138] | 12/24 [0.314, 0.686] | 0/24 [0.000, 0.138] |
| humidity_offset | +10_72h | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 5/24 [0.092, 0.405] | 1/24 [0.007, 0.202] | 23/24 [0.798, 0.993] | 3/24 [0.043, 0.310] |
| humidity_offset | -10_12h | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 1/24 [0.007, 0.202] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] |
| humidity_offset | -10_72h | 0/24 [0.000, 0.138] | 0/24 [0.000, 0.138] | 2/24 [0.023, 0.258] | 1/24 [0.007, 0.202] | 8/24 [0.180, 0.533] | 3/24 [0.043, 0.310] |

Split calibration:

| family | variant | graph recall | graph clean coincidence | rules recall | rules clean coincidence | spike v2 recall | spike v2 clean coincidence |
|---|---|---|---|---|---|---|---|
| spike | default | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 26/26 [0.871, 1.000] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| temperature_stuck | default | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 22/26 [0.665, 0.938] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| noise | default | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 26/26 [0.871, 1.000] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| level_shift | default | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 26/26 [0.871, 1.000] | 0/26 [0.000, 0.129] | 26/26 [0.871, 1.000] | 0/26 [0.000, 0.129] |
| rh_offset | default | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 7/26 [0.137, 0.461] | 0/26 [0.000, 0.129] |
| decouple_temp_up | delta_2 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 5/26 [0.085, 0.379] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| decouple_temp_up | delta_3 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 24/26 [0.759, 0.979] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| decouple_temp_up | delta_4 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 24/26 [0.759, 0.979] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| decouple_light_down | f_0.5 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| decouple_light_down | f_0.25 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| humidity_stuck | 8h_sigma_0 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 19/26 [0.539, 0.863] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| humidity_stuck | 8h_sigma_0.1 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 3/26 [0.040, 0.290] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| humidity_stuck | 8h_sigma_0.3 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 3/26 [0.040, 0.290] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| humidity_stuck | 8h_sigma_0.5 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 3/26 [0.040, 0.290] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] |
| humidity_stuck | 24h_sigma_0 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 19/26 [0.539, 0.863] | 0/26 [0.000, 0.129] | 2/26 [0.021, 0.241] | 0/26 [0.000, 0.129] |
| humidity_stuck | 24h_sigma_0.1 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 25/26 [0.811, 0.993] | 0/26 [0.000, 0.129] | 2/26 [0.021, 0.241] | 0/26 [0.000, 0.129] |
| humidity_stuck | 24h_sigma_0.3 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 23/26 [0.710, 0.960] | 0/26 [0.000, 0.129] | 2/26 [0.021, 0.241] | 0/26 [0.000, 0.129] |
| humidity_stuck | 24h_sigma_0.5 | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 19/26 [0.539, 0.863] | 0/26 [0.000, 0.129] | 2/26 [0.021, 0.241] | 0/26 [0.000, 0.129] |
| humidity_offset | +10_12h | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 1/26 [0.007, 0.189] | 0/26 [0.000, 0.129] | 4/26 [0.062, 0.335] | 0/26 [0.000, 0.129] |
| humidity_offset | +10_72h | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 23/26 [0.710, 0.960] | 0/26 [0.000, 0.129] |
| humidity_offset | -10_12h | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 7/26 [0.137, 0.461] | 0/26 [0.000, 0.129] |
| humidity_offset | -10_72h | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 0/26 [0.000, 0.129] | 21/26 [0.621, 0.915] | 0/26 [0.000, 0.129] |

## Limits

- REAL-1's verdicts are rules, not ground truth; 8 true episodes is a small number (ADR-064 §7, §12).
- The levels are typed: the factor 2 of testability, the 120-minute window, the 7-day profile, 0.3, 80 % and the k grid were fixed in ADR-064 §5 and §6 without the data; a second run with other values is a new, in-sample decision.
- One site, one vendor, one year: the calibration and test weeks are the ones every earlier study used (ADR-029 §9A.9).
- k does two jobs: it is the level of |z| and the width of the power band, so a higher k also switches links off (ADR-064 §17.1); the powered counts stand beside k for this reason.
- A frozen response can still read holds: its anomaly is the held value minus a trailing profile, which can move with the driver (ADR-064 §12).
- M4 evaluated the detector once per family variant on the year: 22 variant(s) in 15.4 s.

## Run

- commit: 35c562bbb0f48b263b5d70ad71410d2d4d0dd48d (2026-12-15T07:01:22Z); tracked changes at run: no; run started 2026-12-15T08:53:57+00:00; 20.7 s
- tenant file sha256 92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267, 105121 data lines
- frame: interval 5 min, 105120 rows, 0 missing, 0 off grid, 24 samples per window, one dense window array 20.2 MB
- hypothesis file relation_hypotheses_catalogue.json: source catalogue, variant None (first answer read)
- light channel: light (exogenous_weather)
- calibration weeks [0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24] (decide); test weeks [25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42] (scored only)
