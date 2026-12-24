---
collection: alert_playbooks
source: AGRO-KB1 S4; AGRO-KB1 S6; AGRO-KB1 S8; ADR-048 D5; ADR-061 §3 (D1)
licence: own
licence_status: checked
text_origin: own
language: en
crop:
stage:
detector: stuck_tolerant
sensor_type: relative_humidity
version: 1
review_status: unreviewed
reviewed_by:
review_date:
reviewed_sha256:
---

## Flat relative humidity while the air temperature moves points to the probe {#rh-flat-while-air-temperature-moves}

Card fields read: the air temperature window, found by matching `channel_windows[].channel` to `inventory.items[].channel_key` with `inventory.items[].quantity` of air temperature; its `episode.min`, `episode.max` and `episode.slope_per_hour`, set against its `baseline.min` and `baseline.max`; and the same values of the episode's own humidity window.

When the air in the house holds the same amount of water vapour, warming it lowers its relative humidity and cooling it raises it, by a few percent for each degree. A humidity that stays flat while the air temperature clearly moves would need the water content of the air to change in exact step with the temperature. Vents, heating, screens and misting act in steps and with delay, so a humidity that the climate holds through a temperature change swings around its target rather than lying flat. So, when the air temperature window spans clearly more than it does in its baseline and the humidity window stays flat, the card leans to `fault`.

This does not hold near the top of the range, where condensation keeps the humidity high while the air cools (see the chunk on a rest near the top through sunrise). It says nothing when the air temperature is flat as well, and a combined temperature and humidity box that stops makes both flat together.

Basis: AGRO-KB1 S4 (statement, physical reason and counter-example).

## A rest near the top of the range that goes on through warming and sunrise points to a wet probe {#top-of-range-rest-through-sunrise}

Card fields read: the episode's own humidity window (`channel_windows[].episode.max`, `episode.min`, `episode.mean`); the air temperature window's `episode.slope_per_hour`; a radiation or outdoor channel in `weather[]` (`weather[].episode.max`, `weather[].episode.slope_per_hour`); and `episode.duration_minutes`.

Since ADR-061 D1 the detector clears a rest at saturation itself, so a rest near the top that reaches the card sits just below saturation. When the air warms after sunrise, its relative humidity drops unless water is added just as fast, and the climate computer usually starts drying the air as well. Saturated air therefore lifts in the first hours of light. A sensing element with water on it stays at the top until it has dried. So, when the own humidity window rests near the top of the range and, in that window, the air temperature rises and a radiation channel in `weather[]` rises strongly, the card leans to `fault` (a wet probe).

A dull, wet winter day with little sun, or deliberate fogging to a high level, can keep a closed house near saturation all day. A rest that only outlasts dawn by a short while is normal (see the chunk on a normal rest at saturation). When `weather[]` has no radiation or outdoor channel, this check cannot be made and points neither way.

Basis: AGRO-KB1 S8 (statement, physical reason and counter-example); ADR-061 §3 (D1: a rest at saturation is cleared by the detector).

## A second, independent humidity probe of the same air that moves points to this probe {#second-humidity-probe-moves}

Card fields read: `inventory.items[].quantity`, `inventory.items[].location`, `inventory.items[].role` and `inventory.items[].status` of the other channels; and `channel_windows[].episode.min`, `episode.max` and `episode.slope_per_hour` of a second relative humidity channel, against the same values of the episode's own window.

Two working probes in one compartment sense the same air. If the card lists a second measured humidity channel with the same `location` and its window moves while the own window is flat, the two disagree, and lying flat is the common way a humidity probe fails. In that case the card leans to `fault` for the flat probe.

Before using it, check on the card that the second channel is a probe of its own: its `inventory.items[].quantity` is relative humidity, its `location` is the same compartment as the episode's channel, and its `status` and `role` show a measured channel. A humidity deficit or a dew point has another quantity and is not a second probe; a value of that kind follows this probe, stays flat with it and would only seem to confirm a real rest. A second probe in another compartment, beside a vent or a mist line, can move while this air is calm. Many sites have one humidity probe only; when the card lists no second relative humidity channel of the same `location`, this check cannot be made and points neither way.

Basis: AGRO-KB1 S6 (statement, physical reason and counter-example).

## How a normal rest at saturation looks in the data {#normal-saturation-rest}

When the air of a closed house has been saturated through the night, it can stay saturated for a while after sunrise, so a humidity rest at 100 % need not end as soon as light returns. This depends on that night at saturation and is not a rule for each sunrise; ADR-048 D5 gives it as design reasoning for the detector, not as a measurement.

Grovsen's reading in ADR-061 D1 (unreviewed by an agronomist): saturated air by day in a wet winter house is the air, not the sensor. On that reasoning stuck_tolerant now clears a flat window whose median lies within the dwell width of 100 %, on a channel measured in %, by day and by night.

Such a rest is therefore cleared by the detector and never reaches the card. A card that does reach the reviewer shows a rest away from 100 %; when that rest lies near the top of the range, the reader judges it with the chunk `top-of-range-rest-through-sunrise`.

Basis: ADR-048 D5 (the dawn after a night at saturation; design reasoning, not measured); ADR-061 §3 (D1: the clearing by day and by night, and its reason).
