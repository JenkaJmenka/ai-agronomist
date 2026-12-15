---
collection: alert_playbooks
source: ADR-065 §1; ADR-061 §1; ADR-061 §3 (D1); ADR-061 §11.1; ADR-061 §11.3; ADR-048 D5; ADR-064 §12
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

## Flat humidity inside the range at a level that keeps returning {#flat-humidity-at-a-repeated-level}

At the one site studied (arm full of Grovsen's recheck), in the run made after the rule of ADR-061 D1, stuck_tolerant raised 155 episodes on relative humidity: 8 rated true, 136 false and 11 unclear. All 136 false episodes rested inside the channel's range, none at 100 %, and every one sat at a level that 2 or more other episodes also rested at. Each of the 8 true episodes shared its level with at most one other episode. 114 of the false episodes fell in the winter half of the default season map (October to April).

The detector had learned its normal rest levels from 8 clean weeks between August and early November and does not read the season.

The ratings are rule-made, not a person's verdict: "false" means as flat as the same hours on other days, or resting at a level the channel rests at in other episodes. A new rule about repeated levels agrees with them by construction.

Basis: ADR-065 §1 (table and points 1 and 4; none at 100 % because ADR-061 D1 removed those); ADR-061 §11.1 (run A, D1 alone: 136 false humidity episodes).

## Relative humidity has no minimum duration {#no-minimum-duration-for-humidity}

stuck_tolerant applies no minimum duration to relative humidity. At the one site the 8 true humidity episodes lasted 2.0 to 3.92 h. A 4 h minimum lost all 8 of them, and no lower minimum fitted: 2.5 h would lose 5 of the 8 and 3 h would lose 7 of the 8. On that file humidity was detected 2.0 h after onset, its calibrated window.

The 136 false humidity episodes of the run made after the rule of ADR-061 D1 (run A, D1 alone) therefore remain open work: neither the rule for a rest at 100 % nor a minimum duration reaches them.

Basis: ADR-061 §1 (duration and detection after onset); ADR-061 §11.1 (what was measured; run A is D1 alone); ADR-061 §11.3 (open work).

## The neighbouring channels did not separate a stuck humidity probe from a held humidity {#neighbour-channels-did-not-separate}

At the one site, nothing in the other channels separated true from false flat humidity. The air temperature was not flat in almost all episodes, true and false alike. The data had no humidity setpoint channel: its only setpoint was the heating setpoint. Grovsen's relation graph could test none of the 155 episodes, because its only non-identity link into humidity uses the vent, and the vent did not move in 96.7 % of the test windows.

Grovsen's relation design names the reason this is hard: when the humidity control holds humidity flat while the temperature moves, a test of the temperature-to-humidity link reads the episode as broken, exactly like a stuck probe.

Basis: ADR-065 §1 (points 2 and 3); ADR-064 §12 (the humidity noise may not be reachable this way).

## How a normal rest at saturation looks in the data {#normal-saturation-rest}

Saturation outlasts sunrise by an hour or two every morning, so a humidity rest at 100 % does not end when light returns. In winter a rest at 100 % can last for days; at the one site there were multi-day saturation rests in November and December.

Grovsen's reading in ADR-061 D1 (unreviewed by an agronomist): saturated air by day in a wet winter house is the air, not the sensor. On that reasoning stuck_tolerant now clears a flat window whose median lies within the dwell width of 100 %, on a channel measured in %, by day and by night.

Basis: ADR-048 D5 (dawn, and the winter risk); ADR-061 §3 (D1 and its reason).
