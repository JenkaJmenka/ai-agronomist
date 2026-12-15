---
collection: alert_playbooks
source: ADR-030 §6; ADR-030 §9 (item 3); ADR-048 D5; ADR-048 §9.1; ADR-048 §9.2; ADR-055 §4.1; ADR-055 §4.2; ADR-055 §4.4; ADR-055 §4.5; ADR-061 §1; ADR-061 §2 (finding 3); ADR-061 §3 (D1); ADR-061 §5; ADR-061 §11.1; ADR-061 §11.2; ADR-061 §11.3; ADR-065 §1 (point 4)
licence: own
licence_status: checked
text_origin: own
language: en
crop:
stage:
detector: stuck_tolerant
sensor_type:
version: 1
review_status: unreviewed
reviewed_by:
review_date:
reviewed_sha256:
---

## What a stuck_tolerant alert means {#what-the-alert-means}

The alert says that one channel has stayed flatter than is usual for it. Over a trailing wall-clock window, the robust spread of the channel's samples was at or below a tolerance. Both the window length and the tolerance are learned per channel from that channel's own clean weeks: the tolerance as a multiple of the channel's noise floor, the pair as the most sensitive one whose clean weeks stay within the alert budget. Window and tolerance are learned, not typed per quantity or vendor; the exceptions are the saturation levels (ADR-048 D5) and the minimum duration on humidity deficit (ADR-061 §11.2).

The detector is built to catch a frozen probe that still reports a little jitter, as well as an exact freeze, with one statistic. It runs on every channel with a scorable role and status measured or suspect, one binding per channel, and writes nothing before it is calibrated.

An alert row from this detector carries the fault type stuck_fault. No alert row is written when an existing exact-freeze (stuck_fault) episode on the same channel overlaps it.

Basis: ADR-030 §6 (test, learned parameters, before calibration); ADR-030 §9 item 3 (alert rows); ADR-048 D5 (the saturation level per quantity); ADR-061 §11.2 (the minimum duration on humidity deficit).

## Learned rest levels are not faults {#learned-rest-levels-are-not-faults}

Calibration also learns each channel's dwell values: levels at which the clean data itself rests for as long as the detector's window. The design names a light sensor at night and relative humidity at saturation as examples. A flat run at a dwell value is not flagged: the design treats it as a normal rest, not a fault.

Basis: ADR-030 §6 (dwell values; "a run at a dwell value is not a fault").

## A rest at the physical limit of humidity {#rest-at-the-physical-limit}

The physical limit here is the saturation state of air, which two quantities show as a hard stop: relative humidity at 100 (only when the channel's unit is %) and humidity deficit at 0. Relative humidity at 0 is not treated as such a limit, because a greenhouse does not rest there.

Under ADR-048 D5 a flat window whose median lies within the dwell width of that level was cleared only with an explanation: most of the rest so far was dark on a light channel, or the stored humidity band in force reaches 100. Since ADR-061 D1 such a rest is cleared for both quantities by day and by night with no explanation.

The cost, stated by Grovsen when it chose this: stuck_tolerant no longer sees a moisture probe stuck at exactly 100 % or at a deficit of exactly 0, at any hour and for any length. A wet probe that reads 100 % for days is such a fault. The exact-freeze rule stuck_fault is then the only cover left.

Basis: ADR-048 D5 (scope of the limit, the two explanations); ADR-061 §3 (D1); ADR-061 §5 (what the product loses).

## A heating pipe at rest while heating is not demanded {#heating-pipe-at-rest}

A heating pipe's temperature rests when its circuit is not asked for heat: the valve is closed or the pump stops, and the climate computer holds the pipe at its minimum or lets it settle. This controlled rest repeats at the same level. Heat is not demanded when the indoor air is warmer than the heating setpoint, or when it is warmer outside than inside.

For a heating-pipe channel the detector clears a flat window at any level when, over that same trailing window, at least half of the samples have demand data and at least half of those are "not demanded". A sample is not demanded when the indoor air is above the heating setpoint by more than the air channel's clean noise floor; without setpoint data at that sample, when the outdoor air is warmer than the indoor air by more than that margin. Air hovering at the setpoint therefore counts as demanded.

The trailing window is used, not the rest so far, so a pipe that stays flat after heat is demanded again is flagged within half the window length of the demand returning.

Basis: ADR-055 §4.1 (physics of the rest); ADR-055 §4.2 (decision C1).

## What separates a pipe fault from a pipe at rest {#pipe-fault-or-pipe-at-rest}

As Grovsen's design states it: a real freeze of a pipe probe while heating is demanded is still flagged. A pipe probe that freezes while heating is off cannot be told from a resting pipe by these readings, so such a true freeze can be cleared too.

The other heating circuit is not used as an explanation: a logger freeze freezes both circuits at once, which is the shared "whole site flat" fault. If the whole logger freezes, the indoor air channel freezes as well, and its own stuck_tolerant binding flags it.

Basis: ADR-055 §4.5 (what it can and cannot do); ADR-055 §4.4 (the other circuit, rejected).

## Episode length does not separate a fault from a rest {#duration-does-not-separate}

At the one site measured, the length of a flat episode did not separate true from false episodes in any channel class: all 8 true humidity episodes and 127 of the 150 false ones were shorter than 4 h; all 9 true air-temperature episodes were shorter than 4 h; on one pipe channel 7 of 11 true and 14 of 21 false episodes were shorter than 4 h. These counts are of the run made on 2026-12-11, before the rule of ADR-061 D1: the run whose result ADR-061 §1 reads as the evidence for that rule, and which ADR-061 §11.1 compares with the run of D1 alone. A minimum duration therefore removes short episodes, true and false alike.

"True" and "false" here are the verdicts of Grovsen's recheck rules, not a person's confirmation of a fault.

Basis: ADR-061 §2 finding 3 (with the duration table of ADR-061 §1); ADR-061 §1 (the run, 2026-12-11); ADR-061 §11.1 (that run against the run of D1 alone); ADR-065 §1 point 4 (what the verdicts mean).

## A minimum duration of 4 hours on humidity deficit {#deficit-minimum-duration}

On a channel of quantity humidity deficit, a flat run is reported only after it has lasted 4 h from its onset. A freeze shorter than 4 h is never reported by stuck_tolerant there, and a longer one is reported 4 h after onset. Relative humidity has no such minimum.

The 4 h value, and the choice of which quantity gets a minimum, were made on the same one-site file that the follow-up run then measured. On that file the deficit channel had no true episode of any length, so the value says nothing about how long a real deficit fault lasts.

Basis: ADR-061 §11.2 (the decision and what the narrowed rule still loses); ADR-061 §11.3 (the estimate is in-sample).

## One calibration for all seasons {#one-calibration-for-all-seasons}

stuck_tolerant is calibrated once, as one pool over the clean weeks it is given, and it does not read the site's season map. A per-season calibration was measured at the one site and made this detector worse. In the runs with a season map, where every binding was calibrated on 16 clean weeks instead of 8, it gave more episodes in total and more false ones than the run before the change (REAL-1): 612 against 418 in total, 509 against 364 false. The runs without a season map did not rise. The per-season calibration was then dropped for this detector.

The consequence, stated by Grovsen: an episode in a season the site has never seen clean is not forced to shadow, and a season map saved by the operator does not recalibrate this detector.

Basis: ADR-048 §9.1 (what was measured); ADR-048 §9.2 (decision 1 and its consequence).
