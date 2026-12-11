# Why the heating-rest rule cleared the lost REAL-1 true pipe episodes (HR-5, ADR-058 D5)

Recheck: `tests/research/results/real_data_recheck_heating_rest.json`; REAL-1: `tests/research/results/real_data_check.json`; arm `no_config`.

Readings: raw_readings of the run's own scratch database (the upload's stored readings of the tenant file), read with src.api.services.site_detection_data.load_channel_frame over the stored file span for the pipe channel and the heating_rest block's air, setpoint and outdoor channels; the explanation is stuck_tolerant._heating_explained over stuck_tolerant._finite_series of the pipe channel, with the window start indices of stuck_tolerant._rolling for the binding's min_hours

## 1. The spans

| binding | onset (UTC) | duration h | onset month | deciding source | samples | air finite | setpoint finite | outdoor finite | setpoint decided | outdoor decided | no demand data | not demanded of known | explained | explained at onset | first explained h | air - setpoint median units | air - setpoint min units | outdoor - air median units |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| measured_pipe_1_temp | 2026-07-04T13:10:00+00:00 | 4.416667 | 2026-07 | setpoint | 54 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 54.23 | 38.45 | n/a |
| measured_pipe_1_temp | 2026-07-09T02:35:00+00:00 | 4.333333 | 2026-07 | setpoint | 53 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 37.16 | 31.03 | n/a |
| measured_pipe_1_temp | 2026-07-25T03:35:00+00:00 | 4.75 | 2026-07 | setpoint | 58 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 28.36 | 18.21 | n/a |
| measured_pipe_1_temp | 2026-08-11T09:45:00+00:00 | 7.0 | 2026-08 | setpoint | 85 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 25.36 | 11.8 | n/a |
| measured_pipe_1_temp | 2026-11-06T00:45:00+00:00 | 4.833333 | 2026-11 | setpoint | 59 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 5.4 | 4.72 | n/a |
| measured_pipe_1_temp | 2026-11-06T18:10:00+00:00 | 4.5 | 2026-11 | setpoint | 55 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 8.09 | 7.42 | n/a |
| measured_pipe_1_temp | 2026-11-06T22:30:00+00:00 | 4.5 | 2026-11 | setpoint | 55 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 1.0 | 1.0 | yes | 0.0 | 6.07 | 4.72 | n/a |
| measured_pipe_2_temp | 2026-08-09T04:40:00+00:00 | 2.583333 | 2026-08 | setpoint | 32 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 0.75 | 1.0 | yes | 0.0 | 3.04 | -2.5 | n/a |
| measured_pipe_2_temp | 2026-12-31T06:40:00+00:00 | 2.5 | 2026-12 | setpoint | 31 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 | 0.0 | 0.742 | 1.0 | yes | 0.0 | 1.35 | 0.0 | n/a |

## 2. Demand keys per binding

| binding | air | setpoint | outdoor | params_has_heating_rest |
|---|---|---|---|---|
| measured_pipe_1_temp | temperature | calculated_heating_temp | outdoor_temp | yes |
| measured_pipe_2_temp | temperature | calculated_heating_temp | outdoor_temp | yes |

## 3. Limits

- values in units are (difference) / the calibrated heating-rest threshold of the air channel, dimensionless; no level and no calibrated value is written (ADR-047 D5)
- report only: no rule, constant or threshold changes (ADR-058 D5)
- arm no_config; all four arms have equal stuck_tolerant episodes in the heating-rest recheck
- the four spans of 6-7 November and 31 December 2026 are those Eugene and the HR-2 review asked about
