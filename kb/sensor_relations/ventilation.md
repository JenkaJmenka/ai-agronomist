---
collection: sensor_relations
source: ADR-064 §3 (catalogue table, group ventilation, and its rules); ADR-064 §5 (validation rules); ADR-064 §12 (risks); ADR-064 §15.2 (rows 13, 14, 15, 18); ADR-016 §4.2 (tier 2 relation T/RH vs vent); RG-8 tests/research/results/relation_graph.md (table "Source catalogue")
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

## Hypothesis: opening the vents lowers relative humidity {#vent-lowers-rh}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a wider vent position lowers the indoor relative humidity.

The catalogue's unverified values: sign negative, lag 0 to 60 minutes, at all hours, kind physical. No repository document gives a lag for any catalogue entry.

Repository support: ADR-016 §4.2 lists temperature and humidity against the vent as a relation to measure, which supports that the link exists. The same section reports from an earlier study that the vent "adds only a few picks", so Grovsen's check expects a weak link.

Grovsen measurement (one greenhouse, one year, 2026): confirmed, r -0.337 at lag 10 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row vent lowers RH), §15.2 row 13; ADR-016 §4.2 (T/RH vs vent, to be measured before building; "adds only a few picks"); RG-8 table "Source catalogue", row of this relation.

## Hypothesis: opening the vents cools the air by day {#vent-cools-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a wider vent position lowers the indoor air temperature.

The catalogue's unverified values: sign negative, lag 0 to 60 minutes, by day only, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: the over-heating rule of Grovsen's anomaly catalogue names vents stuck closed as a cause of too-warm air.

What can hide the link (Grovsen's unreviewed reading): the catalogue holds the opposite control link on purpose. Physics says open vents cool; the climate computer opens the vents because the air is warm. Which of the two a site's data shows is what the validation decides.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed (opposite sign: the correlation was positive where a negative one was expected), r 0.404 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row vent cools air, and the rule on contradicting entries), §5 item 5 (reasons), §15.2 row 14; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: warm air makes the climate computer open the vents {#air-temperature-opens-vent}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a rise in indoor air temperature leads the climate computer to open the vents wider.

The catalogue's unverified values: sign positive, lag 0 to 30 minutes, at all hours, kind control. No repository document gives a lag for any catalogue entry.

Repository support: no direct support. Grovsen's anomaly catalogue only says, in its noise rule, that vents are open in strong daylight.

This entry is the control counterpart of "opening the vents cools the air": the two name the same pair of channels with opposite signs, on purpose.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed (weak: the absolute correlation stayed below the fixed level of 0.3), r 0.278 at lag 10 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row air temperature opens vent, and the rule on contradicting entries), §5 item 5 (reasons), §15.2 row 15; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: wind cools the greenhouse air {#wind-cools-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a higher outdoor wind speed lowers the indoor air temperature.

The catalogue's unverified values: sign negative, lag 0 to 60 minutes, at all hours, kind physical. No repository document gives a lag for any catalogue entry.

Repository support: none. No Grovsen document states this link. The review sheet asks whether it holds only with open vents or with colder air outside.

Grovsen measurement (one greenhouse, one year, 2026): not confirmed (below the day-shift null: the correlation was not above every one of the 14 values with the driver shifted by whole days), r -0.107 at lag 60 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row wind cools air), §5 item 5 (reasons), §12 (entry 18), §15.2 row 18; RG-8 table "Source catalogue", row of this relation.
