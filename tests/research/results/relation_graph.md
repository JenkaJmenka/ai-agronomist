prior_informative: not met — catalogue (kind not identity) 4 of 19 confirmed, Wilson 95 % [0.085, 0.433]; control_other 15 of 92 confirmed, Wilson 95 % [0.101, 0.252]
catalogue adr-064.1: UNVERIFIED, 26 of 26 entries unreviewed (review sheet: docs/architecture/relation-catalogue-review.md)

Shown, not read by the line: catalogue identity 2 of 2 confirmed; control_reverse 5 of 19 confirmed.

# Relation graph (relation_graph)

- commit: 35c562bbb0f48b263b5d70ad71410d2d4d0dd48d (2026-12-15T07:01:22Z); tracked changes at run: no; run started 2026-12-15T08:53:33+00:00
- tenant file sha256 92261edb985315a6c63916f147a09ab62a8f7b38ac65c33a56f1e086f1e7f267, 105121 data lines
- light channel: light (exogenous_weather)
- calibration weeks [0, 1, 4, 5, 6, 8, 13, 16, 18, 20, 21, 23, 24]; test weeks [25, 26, 27, 28, 29, 30, 33, 34, 35, 37, 41, 42] (the test weeks are reported, never decide)
- hypothesis file relation_hypotheses_catalogue.json: source catalogue, variant None
- hypothesis file relation_hypotheses_control.json: source control, variant None

## Source catalogue

| driver | response | relation id | kind | review status / stratum | expected sign | status | reason | lag* (min) | r | sign share | margin over null | stable on test weeks |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculated_heating_temp | measured_pipe_1_temp | heating_setpoint_drives_pipe | control | unreviewed | positive | rejected | weak | 5 | 0.163 | 0.769 | 0.021 | no (rejected, wrong_sign) |
| calculated_heating_temp | measured_pipe_2_temp | heating_setpoint_drives_pipe | control | unreviewed | positive | rejected | weak | 60 | 0.128 | 0.692 | 0.046 | no (rejected, below_null) |
| calculated_heating_temp | temperature | heating_setpoint_lifts_air | control | unreviewed | positive | rejected | unstable | 90 | 0.374 | 0.769 | 0.155 | no (rejected, below_null) |
| humidity | measured_hd | rh_defines_deficit | identity | unreviewed | negative | confirmed | — | 0 | -0.910 | 1.000 | 0.569 | yes |
| light | measured_plant_temp | radiation_heats_canopy | physical | unreviewed | positive | confirmed | — | 0 | 0.410 | 0.846 | 0.207 | yes |
| light | measured_screen_1 | radiation_moves_screen | control | unreviewed | either | rejected | below_null | 30 | -0.017 | 0.500 | -0.071 | no (rejected, below_null) |
| light | temperature | radiation_heats_air | physical | unreviewed | positive | confirmed | — | 0 | 0.436 | 0.846 | 0.210 | yes |
| measured_leeward_vent_2 | humidity | vent_lowers_rh | physical | unreviewed | negative | confirmed | — | 10 | -0.337 | 0.846 | 0.148 | yes |
| measured_leeward_vent_2 | temperature | vent_cools_air | physical | unreviewed | negative | rejected | wrong_sign | 0 | 0.404 | 1.000 | 0.186 | no (rejected, wrong_sign) |
| measured_pipe_1_temp | humidity | pipe_dries_air | physical | unreviewed | negative | rejected | weak | 15 | -0.130 | 0.692 | 0.033 | no (rejected, wrong_sign) |
| measured_pipe_1_temp | temperature | pipe_heats_air | physical | unreviewed | positive | rejected | wrong_sign | 15 | -0.047 | 0.769 | -0.024 | no (rejected, below_null) |
| measured_pipe_2_temp | humidity | pipe_dries_air | physical | unreviewed | negative | rejected | weak | 45 | -0.193 | 0.923 | 0.013 | no (rejected, below_null) |
| measured_pipe_2_temp | temperature | pipe_heats_air | physical | unreviewed | positive | rejected | below_null | 15 | 0.113 | 0.769 | -0.029 | yes |
| measured_screen_1 | measured_plant_temp | screen_shades_canopy | physical | unreviewed | negative | rejected | wrong_sign | 30 | 0.097 | 0.917 | 0.002 | no (rejected, wrong_sign) |
| measured_screen_1 | temperature | screen_keeps_heat_at_night | physical | unreviewed | positive | rejected | below_null | 30 | 0.185 | 1.000 | -0.017 | no (rejected, below_null) |
| outdoor_temp | temperature | outdoor_drives_indoor_temperature | physical | unreviewed | positive | rejected | below_null | 0 | 0.171 | 0.846 | -0.046 | yes |
| temperature | humidity | air_temperature_lowers_rh | physical | unreviewed | negative | rejected | weak | 5 | -0.204 | 0.923 | 0.059 | no (rejected, below_null) |
| temperature | measured_hd | air_temperature_raises_deficit | identity | unreviewed | positive | confirmed | — | 5 | 0.478 | 1.000 | 0.271 | yes |
| temperature | measured_leeward_vent_2 | air_temperature_opens_vent | control | unreviewed | positive | rejected | weak | 10 | 0.278 | 0.923 | 0.081 | no (rejected, weak) |
| temperature | measured_plant_temp | canopy_follows_air | physical | unreviewed | positive | confirmed | — | 0 | 0.769 | 1.000 | 0.522 | yes |
| wind_speed | temperature | wind_cools_air | physical | unreviewed | negative | rejected | below_null | 60 | -0.107 | 0.692 | -0.015 | no (rejected, wrong_sign) |

Counts: 21 hypotheses: confirmed 6, rejected 15, untestable 0; reasons: wrong_sign 3, below_null 5, weak 6, unstable 1, too_few_weeks 0.

| catalogue entry | total | confirmed | rejected | untestable |
|---|---|---|---|---|
| air_temperature_lowers_rh | 1 | 0 | 1 | 0 |
| air_temperature_opens_vent | 1 | 0 | 1 | 0 |
| air_temperature_raises_deficit | 1 | 1 | 0 | 0 |
| canopy_follows_air | 1 | 1 | 0 | 0 |
| heating_setpoint_drives_pipe | 2 | 0 | 2 | 0 |
| heating_setpoint_lifts_air | 1 | 0 | 1 | 0 |
| outdoor_drives_indoor_temperature | 1 | 0 | 1 | 0 |
| pipe_dries_air | 2 | 0 | 2 | 0 |
| pipe_heats_air | 2 | 0 | 2 | 0 |
| radiation_heats_air | 1 | 1 | 0 | 0 |
| radiation_heats_canopy | 1 | 1 | 0 | 0 |
| radiation_moves_screen | 1 | 0 | 1 | 0 |
| rh_defines_deficit | 1 | 1 | 0 | 0 |
| screen_keeps_heat_at_night | 1 | 0 | 1 | 0 |
| screen_shades_canopy | 1 | 0 | 1 | 0 |
| vent_cools_air | 1 | 0 | 1 | 0 |
| vent_lowers_rh | 1 | 1 | 0 | 0 |
| wind_cools_air | 1 | 0 | 1 | 0 |

Stability (M2): 6 of 6 confirmed links pass the same checks on the test weeks.

## Source control

| driver | response | relation id | kind | review status / stratum | expected sign | status | reason | lag* (min) | r | sign share | margin over null | stable on test weeks |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| calculated_heating_temp | humidity | novel | physical | control_other | either | rejected | weak | 0 | -0.166 | 0.692 | 0.037 | no (rejected, weak) |
| calculated_heating_temp | light | novel | physical | control_other | either | rejected | below_null | 10 | 0.100 | 0.692 | -0.055 | yes |
| calculated_heating_temp | measured_hd | novel | physical | control_other | either | rejected | weak | 120 | 0.239 | 0.846 | 0.110 | no (rejected, weak) |
| calculated_heating_temp | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | below_null | 180 | -0.085 | 0.692 | -0.004 | no (rejected, below_null) |
| calculated_heating_temp | measured_plant_temp | novel | physical | control_other | either | rejected | unstable | 5 | 0.336 | 0.769 | 0.144 | no (rejected, weak) |
| calculated_heating_temp | measured_screen_1 | novel | physical | control_other | either | rejected | weak | 5 | 0.244 | 1.000 | 0.030 | no (rejected, below_null) |
| calculated_heating_temp | outdoor_temp | novel | physical | control_other | either | rejected | below_null | 15 | 0.091 | 0.538 | -0.075 | no (rejected, weak) |
| calculated_heating_temp | wind_speed | novel | physical | control_other | either | rejected | weak | 45 | 0.108 | 0.769 | 0.029 | no (rejected, below_null) |
| humidity | calculated_heating_temp | novel | physical | control_other | either | rejected | weak | 10 | -0.196 | 0.692 | 0.071 | no (rejected, weak) |
| humidity | light | novel | physical | control_other | either | rejected | weak | 0 | -0.248 | 0.846 | 0.102 | no (rejected, weak) |
| humidity | measured_leeward_vent_2 | novel | physical | control_reverse | either | confirmed | — | 0 | -0.325 | 0.846 | 0.157 | no (rejected, weak) |
| humidity | measured_pipe_1_temp | novel | physical | control_reverse | either | rejected | weak | 60 | 0.173 | 0.692 | 0.027 | no (rejected, weak) |
| humidity | measured_pipe_2_temp | novel | physical | control_reverse | either | rejected | below_null | 45 | 0.053 | 0.538 | -0.038 | no (rejected, below_null) |
| humidity | measured_plant_temp | novel | physical | control_other | either | rejected | weak | 90 | -0.146 | 0.769 | 0.011 | no (rejected, below_null) |
| humidity | measured_screen_1 | novel | physical | control_other | either | rejected | weak | 180 | -0.098 | 0.583 | 0.016 | no (rejected, below_null) |
| humidity | outdoor_temp | novel | physical | control_other | either | rejected | weak | 45 | -0.262 | 0.692 | 0.106 | no (rejected, below_null) |
| humidity | temperature | novel | physical | control_reverse | either | rejected | weak | 0 | -0.186 | 0.923 | 0.065 | no (rejected, below_null) |
| humidity | wind_speed | novel | physical | control_other | either | rejected | below_null | 60 | -0.077 | 0.692 | -0.029 | no (rejected, below_null) |
| light | calculated_heating_temp | novel | physical | control_other | either | rejected | weak | 90 | 0.163 | 0.692 | 0.084 | no (rejected, weak) |
| light | humidity | novel | physical | control_other | either | rejected | weak | 5 | -0.251 | 0.846 | 0.144 | no (rejected, weak) |
| light | measured_hd | novel | physical | control_other | either | confirmed | — | 5 | 0.300 | 0.923 | 0.161 | yes |
| light | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | weak | 5 | 0.271 | 0.846 | 0.113 | no (rejected, weak) |
| light | measured_pipe_1_temp | novel | physical | control_other | either | confirmed | — | 10 | -0.351 | 1.000 | 0.229 | no (rejected, weak) |
| light | measured_pipe_2_temp | novel | physical | control_other | either | rejected | weak | 30 | -0.252 | 0.769 | 0.105 | no (rejected, below_null) |
| light | outdoor_temp | novel | physical | control_other | either | rejected | weak | 120 | 0.237 | 0.769 | 0.078 | no (rejected, below_null) |
| light | wind_speed | novel | physical | control_other | either | rejected | below_null | 180 | 0.078 | 0.692 | -0.029 | no (rejected, below_null) |
| measured_hd | calculated_heating_temp | novel | physical | control_other | either | rejected | weak | 15 | 0.225 | 0.769 | 0.080 | no (rejected, weak) |
| measured_hd | humidity | novel | physical | control_reverse | either | confirmed | — | 0 | -0.910 | 1.000 | 0.607 | yes |
| measured_hd | light | novel | physical | control_other | either | rejected | weak | 0 | 0.293 | 0.923 | 0.144 | yes |
| measured_hd | measured_leeward_vent_2 | novel | physical | control_other | either | confirmed | — | 0 | 0.356 | 0.846 | 0.171 | no (rejected, weak) |
| measured_hd | measured_pipe_1_temp | novel | physical | control_other | either | rejected | weak | 90 | -0.165 | 0.846 | 0.010 | no (rejected, weak) |
| measured_hd | measured_pipe_2_temp | novel | physical | control_other | either | rejected | below_null | 120 | -0.058 | 0.692 | -0.029 | no (rejected, below_null) |
| measured_hd | measured_plant_temp | novel | physical | control_other | either | confirmed | — | 0 | 0.348 | 0.923 | 0.217 | no (rejected, weak) |
| measured_hd | measured_screen_1 | novel | physical | control_other | either | rejected | weak | 180 | 0.118 | 0.583 | 0.040 | no (rejected, below_null) |
| measured_hd | outdoor_temp | novel | physical | control_other | either | rejected | weak | 10 | 0.286 | 0.692 | 0.135 | no (rejected, unstable) |
| measured_hd | temperature | novel | physical | control_reverse | either | confirmed | — | 0 | 0.465 | 1.000 | 0.292 | yes |
| measured_hd | wind_speed | novel | physical | control_other | either | rejected | weak | 45 | 0.102 | 0.692 | 0.020 | no (rejected, below_null) |
| measured_leeward_vent_2 | calculated_heating_temp | novel | physical | control_other | either | rejected | below_null | 45 | -0.063 | 0.538 | -0.051 | no (rejected, weak) |
| measured_leeward_vent_2 | light | novel | physical | control_other | either | rejected | weak | 0 | 0.264 | 0.846 | 0.102 | no (rejected, weak) |
| measured_leeward_vent_2 | measured_hd | novel | physical | control_other | either | confirmed | — | 5 | 0.356 | 0.846 | 0.169 | no (rejected, weak) |
| measured_leeward_vent_2 | measured_pipe_1_temp | novel | physical | control_other | either | confirmed | — | 10 | -0.408 | 1.000 | 0.235 | no (rejected, weak) |
| measured_leeward_vent_2 | measured_pipe_2_temp | novel | physical | control_other | either | rejected | weak | 90 | -0.199 | 1.000 | 0.055 | no (rejected, weak) |
| measured_leeward_vent_2 | measured_plant_temp | novel | physical | control_other | either | rejected | weak | 180 | 0.279 | 0.846 | 0.152 | no (rejected, below_null) |
| measured_leeward_vent_2 | measured_screen_1 | novel | physical | control_other | either | rejected | below_null | 120 | -0.146 | 0.750 | -0.001 | no (rejected, below_null) |
| measured_leeward_vent_2 | outdoor_temp | novel | physical | control_other | either | confirmed | — | 30 | 0.503 | 0.923 | 0.175 | yes |
| measured_leeward_vent_2 | wind_speed | novel | physical | control_other | either | rejected | below_null | 0 | -0.094 | 0.692 | -0.041 | no (rejected, below_null) |
| measured_pipe_1_temp | calculated_heating_temp | novel | physical | control_reverse | either | rejected | below_null | 0 | 0.162 | 0.769 | -0.011 | no (rejected, below_null) |
| measured_pipe_1_temp | light | novel | physical | control_other | either | confirmed | — | 0 | -0.341 | 0.923 | 0.182 | no (rejected, below_null) |
| measured_pipe_1_temp | measured_hd | novel | physical | control_other | either | rejected | weak | 0 | -0.133 | 0.846 | 0.019 | no (rejected, below_null) |
| measured_pipe_1_temp | measured_leeward_vent_2 | novel | physical | control_other | either | confirmed | — | 0 | -0.398 | 1.000 | 0.206 | no (rejected, below_null) |
| measured_pipe_1_temp | measured_pipe_2_temp | novel | physical | control_other | either | confirmed | — | 0 | 0.367 | 0.923 | 0.153 | yes |
| measured_pipe_1_temp | measured_plant_temp | novel | physical | control_other | either | rejected | weak | 0 | -0.195 | 0.923 | 0.064 | no (rejected, below_null) |
| measured_pipe_1_temp | measured_screen_1 | novel | physical | control_other | either | rejected | below_null | 0 | 0.191 | 0.917 | -0.015 | no (rejected, weak) |
| measured_pipe_1_temp | outdoor_temp | novel | physical | control_other | either | confirmed | — | 120 | -0.334 | 1.000 | 0.079 | no (rejected, below_null) |
| measured_pipe_1_temp | wind_speed | novel | physical | control_other | either | rejected | weak | 30 | 0.123 | 0.692 | 0.032 | no (rejected, below_null) |
| measured_pipe_2_temp | calculated_heating_temp | novel | physical | control_reverse | either | rejected | below_null | 180 | -0.115 | 0.538 | -0.060 | no (rejected, below_null) |
| measured_pipe_2_temp | light | novel | physical | control_other | either | rejected | weak | 0 | -0.239 | 0.769 | 0.140 | no (rejected, weak) |
| measured_pipe_2_temp | measured_hd | novel | physical | control_other | either | rejected | below_null | 45 | 0.031 | 0.538 | -0.053 | no (rejected, below_null) |
| measured_pipe_2_temp | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | weak | 0 | -0.141 | 0.923 | 0.019 | no (rejected, below_null) |
| measured_pipe_2_temp | measured_pipe_1_temp | novel | physical | control_other | either | confirmed | — | 0 | 0.367 | 0.923 | 0.141 | yes |
| measured_pipe_2_temp | measured_plant_temp | novel | physical | control_other | either | rejected | below_null | 180 | -0.093 | 0.692 | -0.009 | no (rejected, weak) |
| measured_pipe_2_temp | measured_screen_1 | novel | physical | control_other | either | rejected | weak | 10 | 0.196 | 0.833 | 0.045 | no (rejected, weak) |
| measured_pipe_2_temp | outdoor_temp | novel | physical | control_other | either | rejected | weak | 120 | -0.229 | 1.000 | 0.010 | no (rejected, below_null) |
| measured_pipe_2_temp | wind_speed | novel | physical | control_other | either | rejected | below_null | 30 | -0.066 | 0.615 | -0.006 | no (rejected, below_null) |
| measured_plant_temp | calculated_heating_temp | novel | physical | control_other | either | rejected | unstable | 0 | 0.335 | 0.769 | 0.119 | no (rejected, weak) |
| measured_plant_temp | humidity | novel | physical | control_other | either | rejected | below_null | 60 | -0.106 | 0.538 | -0.016 | no (rejected, below_null) |
| measured_plant_temp | light | novel | physical | control_reverse | either | rejected | weak | 0 | 0.199 | 0.846 | 0.069 | no (rejected, weak) |
| measured_plant_temp | measured_hd | novel | physical | control_other | either | confirmed | — | 5 | 0.351 | 0.923 | 0.187 | no (rejected, weak) |
| measured_plant_temp | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | weak | 15 | 0.235 | 1.000 | 0.040 | no (rejected, weak) |
| measured_plant_temp | measured_pipe_1_temp | novel | physical | control_other | either | rejected | weak | 45 | -0.230 | 0.923 | 0.115 | no (rejected, weak) |
| measured_plant_temp | measured_pipe_2_temp | novel | physical | control_other | either | rejected | below_null | 120 | -0.055 | 0.538 | -0.038 | no (rejected, below_null) |
| measured_plant_temp | measured_screen_1 | novel | physical | control_reverse | either | rejected | below_null | 0 | 0.092 | 0.917 | -0.038 | no (rejected, below_null) |
| measured_plant_temp | outdoor_temp | novel | physical | control_other | either | rejected | below_null | 0 | 0.201 | 0.692 | -0.008 | yes |
| measured_plant_temp | temperature | novel | physical | control_reverse | either | confirmed | — | 5 | 0.781 | 1.000 | 0.567 | yes |
| measured_plant_temp | wind_speed | novel | physical | control_other | either | rejected | weak | 120 | -0.084 | 0.615 | 0.019 | no (rejected, below_null) |
| measured_screen_1 | calculated_heating_temp | novel | physical | control_other | either | rejected | weak | 15 | 0.242 | 1.000 | 0.032 | no (rejected, below_null) |
| measured_screen_1 | humidity | novel | physical | control_other | either | rejected | below_null | 0 | -0.078 | 0.667 | -0.063 | no (rejected, below_null) |
| measured_screen_1 | light | novel | physical | control_reverse | either | rejected | below_null | 120 | 0.064 | 0.750 | -0.057 | no (rejected, below_null) |
| measured_screen_1 | measured_hd | novel | physical | control_other | either | rejected | below_null | 180 | 0.087 | 0.667 | -0.023 | no (rejected, below_null) |
| measured_screen_1 | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | weak | 120 | -0.137 | 0.833 | 0.045 | no (rejected, below_null) |
| measured_screen_1 | measured_pipe_1_temp | novel | physical | control_other | either | rejected | weak | 60 | 0.227 | 0.917 | 0.077 | no (rejected, below_null) |
| measured_screen_1 | measured_pipe_2_temp | novel | physical | control_other | either | rejected | weak | 0 | 0.189 | 0.833 | 0.036 | no (rejected, weak) |
| measured_screen_1 | outdoor_temp | novel | physical | control_other | either | rejected | weak | 120 | -0.276 | 0.667 | 0.102 | no (rejected, below_null) |
| measured_screen_1 | wind_speed | novel | physical | control_other | either | rejected | weak | 120 | 0.113 | 0.583 | 0.014 | no (rejected, below_null) |
| outdoor_temp | calculated_heating_temp | novel | physical | control_other | either | rejected | below_null | 0 | 0.075 | 0.538 | -0.067 | no (rejected, weak) |
| outdoor_temp | humidity | novel | physical | control_other | either | rejected | weak | 0 | -0.256 | 0.692 | 0.091 | no (rejected, below_null) |
| outdoor_temp | light | novel | physical | control_other | either | rejected | below_null | 0 | 0.134 | 0.769 | -0.042 | no (rejected, below_null) |
| outdoor_temp | measured_hd | novel | physical | control_other | either | rejected | weak | 0 | 0.283 | 0.692 | 0.076 | no (rejected, unstable) |
| outdoor_temp | measured_leeward_vent_2 | novel | physical | control_other | either | confirmed | — | 0 | 0.491 | 0.923 | 0.151 | yes |
| outdoor_temp | measured_pipe_1_temp | novel | physical | control_other | either | confirmed | — | 0 | -0.329 | 1.000 | 0.057 | no (rejected, weak) |
| outdoor_temp | measured_pipe_2_temp | novel | physical | control_other | either | rejected | weak | 0 | -0.191 | 0.846 | 0.022 | no (rejected, below_null) |
| outdoor_temp | measured_plant_temp | novel | physical | control_other | either | rejected | weak | 120 | 0.211 | 0.615 | 0.004 | yes |
| outdoor_temp | measured_screen_1 | novel | physical | control_other | either | rejected | weak | 0 | -0.240 | 0.667 | 0.111 | no (rejected, below_null) |
| outdoor_temp | wind_speed | novel | physical | control_other | either | rejected | below_null | 60 | -0.065 | 0.538 | -0.107 | no (rejected, below_null) |
| temperature | calculated_heating_temp | novel | physical | control_reverse | either | confirmed | — | 0 | 0.344 | 1.000 | 0.107 | no (rejected, weak) |
| temperature | light | novel | physical | control_reverse | either | rejected | weak | 0 | 0.235 | 0.846 | 0.086 | no (rejected, weak) |
| temperature | measured_pipe_1_temp | novel | physical | control_reverse | either | rejected | weak | 30 | -0.289 | 1.000 | 0.181 | no (rejected, below_null) |
| temperature | measured_pipe_2_temp | novel | physical | control_reverse | either | rejected | below_null | 30 | 0.060 | 0.615 | -0.027 | no (rejected, weak) |
| temperature | measured_screen_1 | novel | physical | control_reverse | either | rejected | below_null | 0 | 0.075 | 0.833 | -0.066 | no (rejected, below_null) |
| temperature | outdoor_temp | novel | physical | control_reverse | either | rejected | below_null | 180 | 0.176 | 0.923 | -0.079 | yes |
| temperature | wind_speed | novel | physical | control_reverse | either | rejected | weak | 0 | -0.079 | 0.692 | 0.005 | no (rejected, below_null) |
| wind_speed | calculated_heating_temp | novel | physical | control_other | either | rejected | below_null | 0 | 0.092 | 0.692 | -0.008 | no (rejected, below_null) |
| wind_speed | humidity | novel | physical | control_other | either | rejected | below_null | 0 | -0.065 | 0.692 | -0.036 | no (rejected, below_null) |
| wind_speed | light | novel | physical | control_other | either | rejected | weak | 180 | -0.142 | 0.769 | 0.064 | no (rejected, below_null) |
| wind_speed | measured_hd | novel | physical | control_other | either | rejected | below_null | 0 | 0.086 | 0.692 | -0.023 | no (rejected, below_null) |
| wind_speed | measured_leeward_vent_2 | novel | physical | control_other | either | rejected | weak | 90 | -0.197 | 0.769 | 0.053 | no (rejected, below_null) |
| wind_speed | measured_pipe_1_temp | novel | physical | control_other | either | rejected | weak | 120 | 0.157 | 0.846 | 0.044 | no (rejected, below_null) |
| wind_speed | measured_pipe_2_temp | novel | physical | control_other | either | rejected | below_null | 180 | 0.042 | 0.769 | -0.072 | no (rejected, below_null) |
| wind_speed | measured_plant_temp | novel | physical | control_other | either | rejected | weak | 60 | -0.135 | 0.846 | 0.036 | no (rejected, below_null) |
| wind_speed | measured_screen_1 | novel | physical | control_other | either | rejected | below_null | 0 | 0.049 | 0.583 | -0.049 | no (rejected, below_null) |
| wind_speed | outdoor_temp | novel | physical | control_other | either | rejected | weak | 180 | -0.225 | 0.692 | 0.045 | no (rejected, below_null) |

Counts: 111 hypotheses: confirmed 20, rejected 91, untestable 0; reasons: wrong_sign 0, below_null 34, weak 55, unstable 2, too_few_weeks 0.

- control_reverse: 19 hypotheses: confirmed 5, rejected 14, untestable 0; reasons: wrong_sign 0, below_null 8, weak 6, unstable 0, too_few_weeks 0
- control_other: 92 hypotheses: confirmed 15, rejected 77, untestable 0; reasons: wrong_sign 0, below_null 26, weak 49, unstable 2, too_few_weeks 0

Stability (M2): 8 of 20 confirmed links pass the same checks on the test weeks.

## Limits (ADR-064 §12)

- One site, one vendor, one year: the calibration and test weeks are the ones every earlier study used; the test weeks are no longer unseen in general (ADR-029 §9A.9), though this method has not read them to decide.
- Typed levels: 0.3, 80 %, the 7-day profile and the lag grid were fixed in ADR-064 §5 without the data; a second run with other values is a new, in-sample decision.
- Multiplicity: 132 hypotheses were tested in this report; the day-shift null gives each about a 1 in 15 chance of passing its null check by accident, before the other checks. Line 1 exists for this.
- The control searches the whole lag grid, a catalogue hypothesis only its own range: this works against line 1, never for it.
- The catalogue is unverified (ADR-064 §3.1): a lag range that is too narrow rejects a true link as weak or below_null.
