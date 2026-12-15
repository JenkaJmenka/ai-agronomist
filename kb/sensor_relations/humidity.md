---
collection: sensor_relations
source: ADR-064 §3 (catalogue table, group humidity, and its rules); ADR-064 §5 (validation rules); ADR-064 §12 (risks); ADR-064 §14.11 (item 2); ADR-064 §15.2 (rows 8 to 11); RG-8 tests/research/results/relation_graph.md (table "Source catalogue")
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

## Hypothesis: warmer air lowers relative humidity {#air-temperature-lowers-rh}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a rise in indoor air temperature lowers the indoor relative humidity.

The catalogue's unverified values: sign negative, lag 0 to 30 minutes, at all hours, kind physical. No repository document gives a lag for any catalogue entry.

Repository support for the direction: the upload section of Grovsen's anomaly catalogue describes air temperature dropping while relative humidity rises, in the way the Tetens equation predicts.

What can hide the link (Grovsen's unreviewed reading): it does not hold at saturation. A humidity probe at 100 % does not follow the temperature, so the link reads as "no response" there.

Grovsen measurement (one greenhouse, one season, 2026): not confirmed (weak: the absolute correlation stayed below the fixed level of 0.3), r -0.204 at lag 5 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row air temperature lowers RH), §5 item 5 (reasons), §12 (saturation), §15.2 row 8; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: warmer air raises the humidity deficit {#air-temperature-raises-deficit}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a rise in indoor air temperature raises the humidity deficit or vapour pressure deficit.

The catalogue's unverified values: sign positive, lag 0 to 30 minutes, at all hours. Its kind is identity (changed from physical on 2026-12-14): a deficit that the climate computer calculates from the temperature probe follows that probe even when the probe is stuck. No repository document gives a lag for any catalogue entry.

An identity link is never used as evidence of a fault in Grovsen's relation method; its result only shows whether the deficit behaves like a calculated channel.

Grovsen measurement (one greenhouse, one season, 2026): confirmed, r 0.478 at lag 5 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row air temperature raises deficit, and the rule on identity links), §15.2 row 9; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: relative humidity defines the humidity deficit {#rh-defines-deficit}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a rise in indoor relative humidity lowers the humidity deficit or vapour pressure deficit.

The catalogue's unverified values: sign negative, lag 0 to 15 minutes, at all hours, kind identity. No repository document gives a lag for any catalogue entry.

A deficit calculated from the same humidity probe follows that probe also when the probe is stuck, so this link is never used as evidence of a fault.

Whether the site's deficit channel is measured on its own or calculated from the humidity probe was not known when the result was recorded. If it is measured independently, flat humidity while the deficit moves would be a usable check; if it is calculated, the deficit adds nothing.

Grovsen measurement (one greenhouse, one season, 2026): confirmed, r -0.910 at lag 0 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row RH defines deficit, and the rule on identity links), §14.11 item 2, §15.2 row 10; RG-8 table "Source catalogue", row of this relation.

## Hypothesis: the heating pipe dries the air at night {#pipe-dries-air}

This is a hypothesis of Grovsen's relation catalogue, which no person with domain knowledge has reviewed. It says that a warmer heating pipe lowers the indoor relative humidity.

The catalogue's unverified values: sign negative, lag 15 to 180 minutes, at night only, kind physical. No repository document gives a lag for any catalogue entry, and none gives the night condition for this entry.

Repository support is weak: the dehumidification-failure advice of Grovsen's anomaly catalogue says to check the minimum-pipe temperature. Grovsen's check flags that the link acts mostly through the air temperature, which goes against the catalogue's rule of direct links only.

What can hide the link (Grovsen's unreviewed reading, ADR-064 §12): a control loop can reverse the sign that the data shows, because the climate computer heats the pipe more when the air is cold.

Grovsen measurement (one greenhouse, one season, 2026): not confirmed on either of two pipe channels, both weak (the absolute correlation stayed below the fixed level of 0.3): r -0.130 at lag 15 min, and r -0.193 at lag 45 min. This is one site and not a general rule.

Basis: ADR-064 §3 (row pipe dries air), §5 item 5 (reasons), §12 (control loops), §15.2 row 11; RG-8 table "Source catalogue", two rows of this relation.
