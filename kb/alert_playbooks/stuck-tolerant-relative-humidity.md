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

When the air in the house holds the same amount of water vapour, warming it lowers its relative humidity and cooling it raises it, by a few percent for each degree. A humidity that stays flat while the air temperature clearly moves would need the water content of the air to change in exact step with the temperature. Vents, heating, screens and misting act in steps and with delay, so a humidity that the climate holds through a temperature change swings around its target rather than lying flat.

Applies when: the air temperature window spans clearly more between its `episode.min` and `episode.max` than between its `baseline.min` and `baseline.max`, while the episode's own humidity window stays flat.
Then: adds a reason for `fault`: at a steady water content the relative humidity has to move when the air temperature moves, and a humidity held by the climate swings around its target, so lying flat through a clear temperature change points to the probe.
Otherwise: this note adds nothing when the humidity rests near the top of the range, where condensation keeps it high while the air cools (that rest is read with the note `top-of-range-rest-through-sunrise`); when the air temperature window is flat as well; and when the temperature and the humidity come from one combined box that has stopped, which makes both flat together.
Basis: AGRO-KB1 S4 (statement, physical reason and counter-example).

## A rest near the top of the range that goes on through warming and sunrise points to a wet probe {#top-of-range-rest-through-sunrise}

Card fields read: the episode's own humidity window (`channel_windows[].episode.max`, `episode.min`, `episode.mean`); the air temperature window's `episode.slope_per_hour`; a radiation or outdoor channel in `weather[]` (`weather[].episode.max`, `weather[].episode.slope_per_hour`); and `episode.duration_minutes`.

Since ADR-061 D1 the detector clears a rest at saturation itself, so a rest near the top that reaches the card sits just below saturation. When the air warms after sunrise, its relative humidity drops unless water is added just as fast, and the climate computer usually starts drying the air as well. Saturated air therefore lifts in the first hours of light. A sensing element with water on it stays at the top until it has dried.

Applies when: the own humidity window rests near the top of the range (its `episode.max`, `episode.min` and `episode.mean`) and, over the `episode.duration_minutes` of that rest, the air temperature window's `episode.slope_per_hour` rises and a radiation or outdoor channel in `weather[]` rises strongly (`weather[].episode.max`, `weather[].episode.slope_per_hour`).
Then: adds a reason for `fault` (a wet probe): air near saturation lifts in the first hours of light as it warms and is dried, while a sensing element with water on it stays at the top until it has dried.
Otherwise: this note adds nothing on a dull, wet winter day with little sun or under deliberate fogging to a high level, either of which can keep a closed house near saturation all day; when the rest outlasts dawn by a short while only, which is normal (see the note `normal-saturation-rest`); and when `weather[]` holds no radiation or outdoor channel.
Basis: AGRO-KB1 S8 (statement, physical reason and counter-example); ADR-061 §3 (D1: a rest at saturation is cleared by the detector).

## A second, independent humidity probe of the same air that moves points to this probe {#second-humidity-probe-moves}

Card fields read: `inventory.items[].quantity`, `inventory.items[].location`, `inventory.items[].role` and `inventory.items[].status` of the other channels; and `channel_windows[].episode.min`, `episode.max` and `episode.slope_per_hour` of a second relative humidity channel, against the same values of the episode's own window.

Two working probes in one compartment sense the same air. When a second measured humidity probe of that air moves while the own window lies flat, the two disagree, and lying flat is the common way a humidity probe fails.

Applies when: the card lists a second channel that is a probe of its own (its `inventory.items[].quantity` is relative humidity, its `inventory.items[].location` is the compartment of the episode's channel, and its `inventory.items[].status` and `inventory.items[].role` show a measured channel), and that channel's `episode.min`, `episode.max` and `episode.slope_per_hour` move while the own window is flat.
Then: adds a reason for `fault` for the flat probe: two working probes of the same air move together, and lying flat is the common way a humidity probe fails.
Otherwise: this note adds nothing when the other channel is a humidity deficit or a dew point, which has another quantity, follows this probe and stays flat with it, so it would only seem to confirm a real rest; when the second probe sits in another compartment, beside a vent or a mist line, where it can move while this air is calm; and when the card lists no second relative humidity channel of the same `location`, as on the many sites with one humidity probe only.
Basis: AGRO-KB1 S6 (statement, physical reason and counter-example).

## How a normal rest at saturation looks in the data {#normal-saturation-rest}

When the air of a closed house has been saturated through the night, it can stay saturated for a while after sunrise, so a humidity rest at 100 % need not end as soon as light returns. ADR-048 D5 gives this as design reasoning for the detector, not as a measurement.

Grovsen's reading in ADR-061 D1 (unreviewed by an agronomist): saturated air by day in a wet winter house is the air, not the sensor. On that reasoning, since ADR-061 D1 stuck_tolerant clears a rest at saturation, a flat window whose median lies within the dwell width of 100 % on a channel measured in %, by day and by night. Such a rest never reaches the card; a card that does reach the reviewer shows a rest away from 100 %.

Applies when: the episode's own humidity window (`channel_windows[].episode.min` and `episode.max`) lies flat near the top of the range.
Then: no verdict from this note; a rest at 100 % is cleared by the detector before any card, and a rest near the top is read with the note `top-of-range-rest-through-sunrise`.
Otherwise: this note adds nothing for a sunrise that follows no night at saturation, since the slow lift after dawn depends on that night and is not a rule for each sunrise, and nothing for a rest away from the top of the range.
Basis: ADR-048 D5 (the dawn after a night at saturation; design reasoning, not measured); ADR-061 §3 (D1: the clearing by day and by night, and its reason).
