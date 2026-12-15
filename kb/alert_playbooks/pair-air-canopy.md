---
collection: alert_playbooks
source: ADR-030 §7; ADR-030 §9 (item 3); ADR-016 §4.2; ADR-048 §1 (fact 3); ADR-048 D2; ADR-048 D3; ADR-048 D4
licence: own
licence_status: checked
text_origin: own
language: en
crop:
stage:
detector: pair_air_canopy
sensor_type:
version: 1
review_status: unreviewed
reviewed_by:
review_date:
reviewed_sha256:
---

## What a pair_air_canopy alert means {#what-the-alert-means}

The detector follows the gap between canopy temperature and air temperature at one location (canopy minus air). It standardises the gap by a normal value and spread learned per hour of day from out-of-fold clean weeks, and raises an episode when the standardised gap stays at or beyond a level k in a share of a window. k is the smallest level that keeps the clean weeks within the alert budget.

It needs an indoor air temperature and an indoor canopy temperature channel with status measured; without either it is inactive. ADR-016 lists this pair as the relation to build first and records that an earlier study found air against canopy temperature to be the only relationship tight enough.

Basis: ADR-030 §7 (one form for the pair checks; the air vs canopy row); ADR-016 §4.2 (air T vs canopy T, "build first").

## The alert does not say which probe is wrong {#cannot-say-which-probe}

A pair check cannot say which of the two probes is wrong: the episode lists both channels and its evidence carries the word "pair". Its alert rows carry the fault type unknown, not a sensor fault label.

A site that has no canopy temperature channel has no such check.

Basis: ADR-030 §7 (a pair check cannot say which probe is wrong; inactive when a channel is missing); ADR-030 §9 item 3 (fault type unknown for the pair detectors).

## The normal gap has a daily shape {#normal-gap-has-a-daily-shape}

The normal canopy-to-air gap is not one fixed value. The detector keeps a normal gap per hour of day (24 UTC buckets), and the day gap has a sun-driven shape.

With a valid day window in the operator's stored configuration, the hourly centres stay and the spread is pooled per control regime, day and night. This keeps a quiet night hour's small spread from turning a small night offset into a large standardised value. Each episode's evidence then names its regime, day or night, by where most of its samples lie. The day window is compared with the UTC hour.

Basis: ADR-048 §1 fact 3 (the hourly normal gap); ADR-048 D3 (day band and night band); ADR-048 D2 (day window compared with the UTC hour).

## A season without its own calibration never alerts {#uncalibrated-season-stays-in-shadow}

With a valid season map in the operator's stored configuration, the detector calibrates once per season on that season's clean weeks, and once on all weeks together. A season counts as calibrated only when it has at least 4 clean weeks of its own.

An episode belongs to the season of its onset. In a calibrated season it comes from that season's parameters. In any other season it comes from the pooled parameters and is shadow-only: it is never shown as an alert. Without a season map there is one calibration over all clean weeks.

Basis: ADR-048 D4 (calibration per season; a season without its own calibration never alerts).
