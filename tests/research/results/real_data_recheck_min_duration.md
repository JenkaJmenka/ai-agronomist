| arm | detector | mode | true | false | unclear | total |
|---|---|---|---|---|---|---|
| before | stuck_tolerant | alert | 0 | 0 | 0 | 0 |
| before | stuck_tolerant | shadow | 41 | 364 | 13 | 418 |
| before | pair_air_canopy | alert | 41 | 19 | 58 | 118 |
| before | pair_air_canopy | shadow | 0 | 0 | 0 | 0 |
| no_config | stuck_tolerant | alert | 0 | 0 | 0 | 0 |
| no_config | stuck_tolerant | shadow | 30 | 34 | 5 | 69 |
| no_config | pair_air_canopy | alert | 41 | 19 | 58 | 118 |
| no_config | pair_air_canopy | shadow | 0 | 0 | 0 | 0 |
| day_window_only | stuck_tolerant | alert | 0 | 0 | 0 | 0 |
| day_window_only | stuck_tolerant | shadow | 30 | 34 | 5 | 69 |
| day_window_only | pair_air_canopy | alert | 26 | 5 | 47 | 78 |
| day_window_only | pair_air_canopy | shadow | 0 | 0 | 0 | 0 |
| season_map_only | stuck_tolerant | alert | 0 | 0 | 0 | 0 |
| season_map_only | stuck_tolerant | shadow | 30 | 34 | 5 | 69 |
| season_map_only | pair_air_canopy | alert | 28 | 0 | 39 | 67 |
| season_map_only | pair_air_canopy | shadow | 0 | 0 | 0 | 0 |
| full | stuck_tolerant | alert | 0 | 0 | 0 | 0 |
| full | stuck_tolerant | shadow | 30 | 34 | 5 | 69 |
| full | pair_air_canopy | alert | 23 | 3 | 36 | 62 |
| full | pair_air_canopy | shadow | 0 | 0 | 0 | 0 |

| detector | arm | true_before | true_still_covered | true_only_shadow_now | true_lost | unchanged_span_verdict_changed |
|---|---|---|---|---|---|---|
| stuck_tolerant | no_config | 41 | 17 | 0 | 24 | 18 |
| stuck_tolerant | day_window_only | 41 | 17 | 0 | 24 | 18 |
| stuck_tolerant | season_map_only | 41 | 17 | 0 | 24 | 18 |
| stuck_tolerant | full | 41 | 17 | 0 | 24 | 18 |
| pair_air_canopy | no_config | 41 | 41 | 0 | 0 | 0 |
| pair_air_canopy | day_window_only | 41 | 25 | 0 | 16 | 0 |
| pair_air_canopy | season_map_only | 41 | 20 | 0 | 21 | 1 |
| pair_air_canopy | full | 41 | 21 | 0 | 20 | 1 |

Bindings per arm:

- no_config, pair_air_canopy `temperature|measured_plant_temp`: shadow, reason: shadow: over budget, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `humidity`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `measured_hd`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `measured_pipe_1_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `measured_pipe_2_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `measured_plant_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- no_config, stuck_tolerant `temperature`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, pair_air_canopy `temperature|measured_plant_temp`: shadow, reason: shadow: over budget, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `humidity`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `measured_hd`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `measured_pipe_1_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `measured_pipe_2_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `measured_plant_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- day_window_only, stuck_tolerant `temperature`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, pair_air_canopy `temperature|measured_plant_temp`: shadow, reason: shadow: over budget, clean weeks used: 16, usable seasons: summer, winter
- season_map_only, stuck_tolerant `humidity`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, stuck_tolerant `measured_hd`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, stuck_tolerant `measured_pipe_1_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, stuck_tolerant `measured_pipe_2_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, stuck_tolerant `measured_plant_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- season_map_only, stuck_tolerant `temperature`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, pair_air_canopy `temperature|measured_plant_temp`: shadow, reason: shadow: over budget, clean weeks used: 16, usable seasons: summer, winter
- full, stuck_tolerant `humidity`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, stuck_tolerant `measured_hd`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, stuck_tolerant `measured_pipe_1_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, stuck_tolerant `measured_pipe_2_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, stuck_tolerant `measured_plant_temp`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none
- full, stuck_tolerant `temperature`: shadow, reason: shadow: budget not yet met, clean weeks used: 8, usable seasons: none

Channels x verdict, before:

| detector | channels | true | false | unclear | total |
|---|---|---|---|---|---|
| pair_air_canopy | temperature,measured_plant_temp | 41 | 19 | 58 | 118 |
| stuck_tolerant | humidity | 13 | 152 | 5 | 170 |
| stuck_tolerant | measured_hd | 3 | 113 | 8 | 124 |
| stuck_tolerant | measured_pipe_1_temp | 8 | 32 | 0 | 40 |
| stuck_tolerant | measured_pipe_2_temp | 8 | 67 | 0 | 75 |
| stuck_tolerant | temperature | 9 | 0 | 0 | 9 |

Channels x verdict, full:

| detector | channels | true | false | unclear | total |
|---|---|---|---|---|---|
| pair_air_canopy | temperature,measured_plant_temp | 23 | 3 | 36 | 62 |
| stuck_tolerant | humidity | 2 | 8 | 3 | 13 |
| stuck_tolerant | measured_hd | 1 | 1 | 2 | 4 |
| stuck_tolerant | measured_pipe_1_temp | 7 | 4 | 0 | 11 |
| stuck_tolerant | measured_pipe_2_temp | 11 | 21 | 0 | 32 |
| stuck_tolerant | temperature | 9 | 0 | 0 | 9 |

Lost REAL-1 true episodes:

| detector | channels | onset | duration h | lost_in | reason | note |
|---|---|---|---|---|---|---|
| pair_air_canopy | temperature,measured_plant_temp | 2026-01-08T17:20:00+00:00 | 1.8 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -3.2, excess -1.12, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-01-18T16:45:00+00:00 | 1.5 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -3.3, excess -0.99, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-09T23:25:00+00:00 | 1.5 | season_map_only, full | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd 3.8, excess 1.31, coverage 1.00 | Lost once the season map is stored, also in full. The onset month is winter in the default map (October to April); in these arms the binding is calibrated on 16 clean weeks from 2026-03-16 to 2026-11-09 instead of 8 from 2026-08-10, with summer and winter both usable. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-11T17:15:00+00:00 | 1.8 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -3.7, excess -0.79, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-12T17:20:00+00:00 | 1.8 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -3.6, excess -0.60, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-12T22:45:00+00:00 | 1.4 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -5.0, excess -1.18, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-21T02:25:00+00:00 | 2.8 | full | day window and season map together; REAL-1 verdict true by P4: excess_in_ref_sd 4.9, excess 1.49, coverage 1.00 | Lost in full only: each single-part arm still has an episode of the binding overlapping it. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-02-24T12:20:00+00:00 | 1.3 | season_map_only, full | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd -3.6, excess -2.16, coverage 1.00 | Lost once the season map is stored, also in full. The onset month is winter in the default map (October to April); in these arms the binding is calibrated on 16 clean weeks from 2026-03-16 to 2026-11-09 instead of 8 from 2026-08-10, with summer and winter both usable. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-03-11T01:35:00+00:00 | 1.6 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -3.5, excess -0.94, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-02T16:35:00+00:00 | 1.2 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -5.6, excess -1.14, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-05T02:55:00+00:00 | 1.9 | season_map_only, full | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd 5.9, excess 1.26, coverage 1.00 | Lost once the season map is stored, also in full. The onset month is winter in the default map (October to April); in these arms the binding is calibrated on 16 clean weeks from 2026-03-16 to 2026-11-09 instead of 8 from 2026-08-10, with summer and winter both usable. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-09T19:30:00+00:00 | 1.2 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -6.0, excess -2.13, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-10T19:15:00+00:00 | 1.3 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -4.1, excess -1.58, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-13T06:55:00+00:00 | 1.5 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd 4.0, excess 2.07, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-14T16:40:00+00:00 | 1.4 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -4.1, excess -1.13, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-04-15T05:25:00+00:00 | 1.7 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd 3.7, excess 1.90, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-06-04T17:45:00+00:00 | 1.4 | day_window_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd 3.9, excess 1.80, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-06-06T13:00:00+00:00 | 1.2 | season_map_only | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd -3.3, excess -1.99, coverage 1.00 | Lost in season_map_only only: with the day window added (full) an episode of the binding overlaps it again. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-06-10T16:15:00+00:00 | 1.2 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd 5.0, excess 2.15, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-06-24T22:25:00+00:00 | 1.8 | day_window_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd -6.9, excess -1.12, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-07-28T13:00:00+00:00 | 1.7 | season_map_only | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd -7.2, excess -2.23, coverage 1.00 | Lost in season_map_only only: with the day window added (full) an episode of the binding overlaps it again. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-08-25T04:50:00+00:00 | 1.1 | season_map_only | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd -5.7, excess -1.28, coverage 1.00 | Lost in season_map_only only: with the day window added (full) an episode of the binding overlaps it again. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-09-11T09:45:00+00:00 | 1.2 | season_map_only | per-season calibration (ADR-048 D4); REAL-1 verdict true by P4: excess_in_ref_sd 5.4, excess 2.01, coverage 1.00 | Lost in season_map_only only: with the day window added (full) an episode of the binding overlaps it again. |
| pair_air_canopy | temperature,measured_plant_temp | 2026-10-16T18:15:00+00:00 | 1.2 | day_window_only, season_map_only, full | regime spread (ADR-048 D3); REAL-1 verdict true by P4: excess_in_ref_sd 3.6, excess 1.22, coverage 1.00 | Lost once the day window is stored. In day_window_only the nearest pair episode lies at least 16 h from this span. The report holds no regime spread (a calibrated value, ADR-047 D5), so this file cannot show whether the spread at this hour grew; the reason names the first arm in which it disappears, nothing more. |
| stuck_tolerant | humidity | 2026-02-01T21:45:00+00:00 | 2.7 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-02-06T14:55:00+00:00 | 2.0 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.21, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | humidity | 2026-04-26T23:25:00+00:00 | 2.5 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.09, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-09-12T00:00:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.23, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | humidity | 2026-11-17T12:10:00+00:00 | 2.1 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.24, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | humidity | 2026-11-20T10:20:00+00:00 | 3.9 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.11, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-25T20:55:00+00:00 | 2.9 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.09, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-25T23:35:00+00:00 | 2.8 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.19, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-26T21:35:00+00:00 | 2.1 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.06, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-26T23:55:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.06, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | humidity | 2026-12-28T06:40:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-28T22:35:00+00:00 | 3.6 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.05, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | humidity | 2026-12-31T20:45:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.16, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_hd | 2026-12-26T00:05:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.14, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_hd | 2026-12-26T04:50:00+00:00 | 2.2 | no_config, day_window_only, season_map_only, full | one of: limit rest without explanation of stuck_tolerant (ADR-061 D1), minimum-duration rule of stuck_tolerant (ADR-061 D2); REAL-1 verdict true by S6: flat_ratio 0.20, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 4.4 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.20, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 4.3 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.21, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 4.8 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.01, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 7.0 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 4.8 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 4.5 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.05, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 4.5 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 1, inside |  |
| stuck_tolerant | measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2.6 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 0, inside |  |
| stuck_tolerant | measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2.5 | no_config, day_window_only, season_map_only, full | heating-rest rule of stuck_tolerant (ADR-055 section 4); REAL-1 verdict true by S6: flat_ratio 0.00, coverage 1.00, same_level 0, inside |  |

pair_fallback_equal: yes
old_totals_differ: none

config_source: code default

Limits:

- 1. LSTM stand-in: the LSTM is the constant-score stand-in of tests/api/test_fixture_a_stuck_contract.py (_mock_detector); it gives a score only and cannot change a rule alert (ADR-014 B9), so LSTM-only rows are not old detectors.
- 2. Empty site, one upload: the site is empty before the upload and gets exactly one upload; production may hold other uploads, timer runs and states that already moved. This is what the code of the commit does with this file, not a read of production.
- 3. SQLite and the sync path: a scratch SQLite database, not PostgreSQL; the API sync upload path, not the worker. Both call the same run_site_detectors.
- 4. Alerting switch as merged: SITE_DETECTOR_ALERTING_FORCE_OFF must be unset (the run stops if it is set); the effective SITE_DETECTOR_ALERTING_ENABLED values are in meta.alerting.
- the code default document is not the greenhouse's real config
- the REAL-1 rules compare an episode with neighbouring days that hold no other episode of the binding, so the verdict of an unchanged episode can change when other episodes disappear
- the stored document can also change the old rule detectors and through them the clean weeks: old_totals per arm are listed, a difference between arms is flagged
