---
collection: fault_patterns
source: ANOMALY-CATALOG Part 1 §1 (spike); ANOMALY-CATALOG Part 1 §2 (out-of-bounds); ANOMALY-CATALOG Part 1 §3 (stuck-at); ANOMALY-CATALOG Part 1 §4 (drift); ANOMALY-CATALOG Part 1 §5 (noise); ANOMALY-CATALOG Part 1 §6 (offset); ANOMALY-CATALOG Part 1 §7 (correlation breakdown); ANOMALY-CATALOG Part 1 §8 (psychrometric inconsistency); ANOMALY-CATALOG Part 1 §9 (diurnal deviation); ADR-030 §6; ADR-030 §7; ADR-048 D5; ADR-055 §4.1; ADR-064 §3 (rule on identity links)
licence: own
licence_status: checked
text_origin: own
language: en
crop:
stage:
detector:
sensor_type:
version: 1
review_status: unreviewed
reviewed_by:
review_date:
reviewed_sha256:
---

## A spike: a short jump that comes back {#spike}

How it looks in the data: one sample, or a very short burst, sits far from its neighbours and then returns to them. A jump that stays at the new level is a step, not a spike.

Causes Grovsen's anomaly catalogue names: electrical interference on the sensor loop, a loose connector, a door opened next to the probe, or a real short event such as a heating valve slamming open. Repeated spikes at regular intervals point to an interfering device on the same circuit.

How normal operation can look the same: spikes on several channels at the same moment are almost never sensor faults; look for a real event such as a vent opening or a screen moving.

Basis: ANOMALY-CATALOG Part 1 §1 (what it means, reversion confirmation, what to do).

## Out of bounds: a value the sensor cannot report {#out-of-bounds}

How it looks in the data: a reading outside what the sensor can physically report, such as relative humidity above 100 % or negative light. Grovsen's hard limits are temperature -40 to 80 °C, humidity 0 to 100 %, CO2 0 to 5000 ppm and light 0 to 2000 W/m².

It is almost always a sensor or transport fault: a sentinel value such as -999 or 65535 that was not filtered out, a unit mismatch such as °F fed into a °C channel, or a dead probe. Once a value is impossible, every statistic derived from it is meaningless.

Basis: ANOMALY-CATALOG Part 1 §2 (what it means, parameters, why it short-circuits, what to do).

## Stuck: a channel that stopped changing {#stuck}

How it looks in the data: the channel stays constant, or within a tiny range, for hours while a real greenhouse channel always shows some noise. Causes: a frozen probe, a polling loop that serves a cached value, or a transport that repeats the last good frame.

How normal operation can look the same: a well-controlled compartment on a stable night can look flat. Grovsen's jitter-tolerant detector also treats as normal a rest at a level the channel's clean data rests at, a humidity rest at saturation, and a heating pipe at rest while heat is not demanded.

What separates them: compare with a redundant sensor in the same compartment. If it still moves, the probe is dead; if both froze, suspect the gateway or the polling loop rather than the sensors.

Basis: ANOMALY-CATALOG Part 1 §3 (what it means, caveat, what to do); ADR-030 §6 (dwell values); ADR-048 D5 (rest at saturation); ADR-055 §4.1 (pipe at rest).

## Drift: a slow walk away from the true value {#drift}

How it looks in the data: nothing looks wrong from one sample to the next, but over days the reading moves further from the true value. Grovsen's catalogue calls it the most economically damaging sensor fault, because the climate computer then controls to a wrong number. It shows on a 7-day or 1-month chart and is invisible over 1 hour.

An abrupt level shift has other causes: a recalibration, a probe swap, or a sensor moved to another height; check the maintenance log for that date. How normal operation can look the same: one channel stepping to a new level on its own is usually a control action.

Drift does not resolve itself; calibrate against a reference instrument.

Basis: ANOMALY-CATALOG Part 1 §4 (what it means, why BOCPD requires multiple sensors, in the UI, what to do).

## Noise: the scatter grows while the average stays right {#noise}

How it looks in the data: the channel still tracks the right average, but the scatter from sample to sample has grown; on a chart the line turns furry while its centre stays put. Typical causes: a failing analogue front end, moisture getting into the sensor, or a degrading connector.

What to check: condensation in the sensor housing, and water or a corroded terminal in the wiring. A noisy sensor degrades every detector that reads it, so fix it before trusting other findings on that channel.

Basis: ANOMALY-CATALOG Part 1 §5 (what it means, in the UI, what to do).

## Offset: a fixed error that appears at once {#offset}

How it looks in the data: the sensor reads high or low by a fixed amount. Unlike drift, the offset appears at once and then stays. It can only be seen against a redundant sensor at the same place.

What separates the faulty sensor: a disagreement shows that the pair differs, not which one is wrong. Bring a reference instrument, or look for the sensor whose history shows a step change, and recalibrate that one.

Basis: ANOMALY-CATALOG Part 1 §6 (what it means, what to do).

## Two channels that usually move together stop doing so {#correlation-breakdown}

How it looks in the data: two channels that normally move together, such as temperature sensors in one compartment, or temperature and humidity, no longer do.

How normal operation can look the same: the space may really have split into two microclimates, for example because a screen closed or a vent is stuck. Then the sensors are fine and the problem is climate control; if it has not split, one of the two sensors is wrong. Walking the compartment separates the two.

Basis: ANOMALY-CATALOG Part 1 §7 (what it means, what to do).

## Temperature, humidity and measured deficit that cannot all be true {#psychrometric-inconsistency}

How it looks in the data: the measured humidity deficit differs from the deficit computed from the reported temperature and relative humidity by more than a tolerance. Then at least one of the three readings is wrong. Grovsen's catalogue calls this the only check that can prove a sensor fault without a redundant unit.

Check first that the deficit is in g/m³ and the temperature in °C, then look at the humidity sensor, the usual culprit. A separate heuristic (temperature and humidity both rising across the window) is not a physical proof and can fire when both really rise together, for example during active humidification.

Basis: ANOMALY-CATALOG Part 1 §8 (what it means, how it is detected, what to do).

## A value that is unusual for the hour of day {#diurnal-deviation}

How it looks in the data: the reading is normal in absolute terms but abnormal for this hour, measured against per-hour statistics of the channel's history. Grovsen's catalogue gives the example that 18 °C at 04:00 is unremarkable while 18 °C at 13:00 in a heated glasshouse is not.

How normal operation can look the same: a changed schedule, such as screens, lamp timing or a new setpoint programme. With no equipment fault, a diurnal deviation usually means the profile is stale, not the reading.

Basis: ANOMALY-CATALOG Part 1 §9 (what it means, what to do).

## A calculated deficit hides a fault of its own probes {#calculated-deficit-follows-its-probes}

A humidity deficit that the climate computer calculates from the temperature and humidity probes follows those probes also when one of them is stuck. A check of such a deficit against its own probes therefore has no power to find that fault.

For that reason Grovsen's relation catalogue marks both deficit links as identity links and never uses them as evidence of a fault, and Grovsen's psychrometric pair check reports itself inactive (reason "derived") when the clean residual spread shows that the deficit is computed from the same probes.

Basis: ADR-064 §3 (rule on identity links); ADR-030 §7 (psychrometric row, inactive when derived).
