---
collection: sensor_relations
source: ADR-064 §3 (catalogue table, group temperature); ADR-064 §5 (validation rules); ADR-064 §12 (risks); ADR-064 §15.2 (rows 1 to 7); ADR-016 §4.2 (tier 2 relations: air against canopy temperature, heating circuit); ADR-048 D3 (pair_air_canopy, the sun-driven day gap); ADR-055 §4.1 (when heating is not demanded); RG-8 tests/research/results/relation_graph.md (table "Source catalogue")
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

## Hypothesis: radiation heats the greenhouse air by day {#radiation-heats-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that weather-station radiation (global radiation or PAR) raises the indoor air temperature.

The catalogue's unverified values: sign positive, lag 0 to 120 minutes, by day only, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: Grovsen's anomaly catalogue uses solar radiation to explain an excess air temperature in its over-heating rule.

Grovsen measurement (one greenhouse, one year, 2026): confirmed, r 0.436 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row radiation heats air), §15.2 row 1; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: radiation heats the canopy by day {#radiation-heats-canopy}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that weather-station radiation (global radiation or PAR) raises the indoor canopy temperature.

The catalogue's unverified values: sign positive, lag 0 to 60 minutes, by day only, kind physical. No repository document gives a lag for any catalogue entry.

Repository support: none. Grovsen's check of its own documents found no document that states or encodes this direction.

Grovsen measurement (one greenhouse, one year, 2026): confirmed, r 0.410 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row radiation heats canopy), §15.2 row 2; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: outdoor air temperature drives indoor air temperature {#outdoor-drives-indoor-temperature}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the outdoor air temperature raises the indoor air temperature.

The catalogue's unverified values: sign positive, lag 0 to 180 minutes, at all hours, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: Grovsen's anomaly catalogue uses the outdoor temperature to explain an excess air temperature in its over-heating rule, and ADR-055 §4 uses "outside warmer than inside" as a reason heating is not demanded.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed (below the day-shift null: the correlation was not above every one of the 14 values with the driver shifted by whole days), r 0.171 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row outdoor drives indoor temperature), §5 item 5 (reasons), §15.2 row 3; ADR-055 §4.1 (outside warmer than inside: heating not demanded); RG-8 table "Source catalogue", row of this relation.

## Hypothesis: canopy temperature follows air temperature {#canopy-follows-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the indoor canopy temperature follows the indoor air temperature.

The catalogue's unverified values: sign positive, lag 0 to 30 minutes, at all hours, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: ADR-016 §4.2 calls air against canopy temperature the only relationship an earlier study found tight enough, and Grovsen's pair_air_canopy detector rests on it. ADR-048 D3 adds that the gap between the two has a sun-driven shape by day.

Grovsen measurement (one greenhouse, one year, 2026): confirmed, r 0.769 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row canopy follows air), §15.2 row 4; ADR-016 §4.2 (air T vs canopy T, "the only relationship tight enough"); ADR-048 D3 (pair_air_canopy; the sun-driven shape of the day gap); RG-8 table "Source catalogue", row of this relation.

## Hypothesis: the heating pipe heats the air {#pipe-heats-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the heating pipe temperature raises the indoor air temperature.

The catalogue's unverified values: sign positive, lag 15 to 180 minutes, at night only, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: ADR-016 §4.2 (heating circuit) and the under-heating rule of Grovsen's anomaly catalogue. The night condition is a stand-in: ADR-055 §4 says a pipe rests when heating is not demanded, which is not the same as "by day".

What can hide the link (Grovsen's unreviewed reading, ADR-064 §12): a control loop can reverse the sign that the data shows, because the climate computer heats the pipe more when the air is cold.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed on either of two pipe channels. One: opposite sign (negative where a positive one was expected), r -0.047 at lag 15 min. The other: below the day-shift null, r 0.113 at lag 15 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row pipe heats air), §12 (control loops), §15.2 row 5; ADR-016 §4.2 (heating circuit); ADR-055 §4.1 (a pipe rests when heating is not demanded); RG-8 table "Source catalogue", two rows of this relation.

## Hypothesis: the heating setpoint drives the pipe temperature {#heating-setpoint-drives-pipe}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the heating temperature setpoint raises the heating pipe temperature, through the climate computer.

The catalogue's unverified values: sign positive, lag 0 to 120 minutes, at all hours, kind control. No repository document gives a lag for any catalogue entry.

Repository support: ADR-016 §4.2 names the setpoint as part of the heating-circuit relation, which supports that the link exists. Grovsen's check notes that this setpoint is an air-temperature setpoint, so the pipe follows its distance from the air temperature, not the setpoint alone.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed on either of two pipe channels, both weak (the absolute correlation stayed below the fixed level of 0.3): r 0.163 at lag 5 min, and r 0.128 at lag 60 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row heating setpoint drives pipe), §5 item 5 (reasons), §15.2 row 6; ADR-016 §4.2 (heating circuit: air T vs pipe T and heating setpoint); RG-8 table "Source catalogue", two rows of this relation.

## Hypothesis: the heating setpoint lifts the air temperature at night {#heating-setpoint-lifts-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the heating temperature setpoint raises the indoor air temperature at night.

The catalogue's unverified values: sign positive, lag 0 to 180 minutes, at night only, kind control. No repository document gives a lag for any catalogue entry, and none gives the night condition for this entry.

Repository support for the direction: the under-heating rule of Grovsen's anomaly catalogue treats air below the heating setpoint as the fault. Grovsen's check flags that the link acts through the pipe (setpoint to pipe, pipe to air), which goes against the catalogue's own rule of direct links only; it is kept as a control link for the reviewer to judge.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed (unstable: the weekly correlations did not share one sign in at least 80 % of the counting weeks), r 0.374 at lag 90 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row heating setpoint lifts air), §5 item 5 (reasons), §15.2 row 7; RG-8 table "Source catalogue", row of this relation.
