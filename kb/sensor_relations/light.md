---
collection: sensor_relations
source: ADR-064 §3 (catalogue table, group light); ADR-064 §5 (validation rules); ADR-064 §15.2 (rows 20, 21, 22); RG-8 tests/research/results/relation_graph.md (table "Source catalogue")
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

## Hypothesis: a closed screen keeps heat in at night {#screen-keeps-heat-at-night}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a more closed screen raises the indoor air temperature at night.

The catalogue's unverified values: sign positive, lag 0 to 120 minutes, at night only, kind physical. No repository document gives a lag for any catalogue entry.

Repository support: none. No Grovsen document states this link.

Grovsen measurement (one greenhouse, one season, 2026): not confirmed (below the day-shift null: the correlation was not above every one of the 14 values with the driver shifted by whole days), r 0.185 at lag 30 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row screen keeps heat at night), §5 item 5 (reasons), §15.2 row 20; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: a closed screen shades the canopy by day {#screen-shades-canopy}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a more closed screen lowers the canopy temperature by day.

The catalogue's unverified values: sign negative, lag 0 to 60 minutes, by day only, kind physical. No repository document gives a lag for any catalogue entry.

Tension with a Grovsen document (Grovsen's unreviewed reading): the over-heating rule of the anomaly catalogue names screens stuck shut as a cause of too-warm air, so a screen closed by day can warm as well as shade, depending on the screen.

Grovsen measurement (one greenhouse, one season, 2026): not confirmed (opposite sign: the correlation was positive where a negative one was expected), r 0.097 at lag 30 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row screen shades canopy), §5 item 5 (reasons), §15.2 row 21; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: radiation moves the screen {#radiation-moves-screen}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that the climate computer moves the screen in response to weather-station radiation (global radiation or PAR), in either direction.

The catalogue's unverified values: sign either, lag 0 to 60 minutes, by day only, kind control. No repository document gives a lag for any catalogue entry.

Repository support: none for the existence of the link; with sign "either" no support is needed for a direction.

Grovsen measurement (one greenhouse, one season, 2026): not confirmed (below the day-shift null: the correlation was not above every one of the 14 values with the driver shifted by whole days), r -0.017 at lag 30 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row radiation moves screen), §5 item 5 (reasons), §15.2 row 22; RG-8 table "Source catalogue", row of this relation.
