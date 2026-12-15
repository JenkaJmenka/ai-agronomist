---
collection: crop_climate
source: ANOMALY-CATALOG Part 1 §8 (Tetens HD check, unit note, requires); ANOMALY-CATALOG Part 2 (VPD paragraph)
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

## How Grovsen computes the humidity deficit {#humidity-deficit-definition}

Grovsen computes the humidity deficit (HD) from the air temperature T in °C and the relative humidity RH in % with the Tetens equation:

- saturation vapour pressure: e_s(T) = 0.61078 · exp(17.27·T / (T + 237.3)), in kPa;
- actual vapour pressure: e_a = e_s · RH / 100;
- humidity deficit: HD = 2167.0 · (e_s − e_a) / (T + 273.15), in g/m³.

A deficit computed this way rests on two probes, temperature and relative humidity.

Basis: ANOMALY-CATALOG Part 1 §8 (Tetens HD check).

## The units of the humidity deficit formula {#humidity-deficit-units}

The constant 2167.0 in Grovsen's deficit formula is 216.7 × 10. The coefficient 216.7 applies when the vapour pressure is in hPa; the formula takes it in kPa, so it is multiplied by 10. An earlier version of Grovsen's code used 216.7 with kPa and gave deficits ten times too small.

Before comparing a measured deficit with the computed one, check that the measured deficit is in g/m³ and the temperature in °C.

Basis: ANOMALY-CATALOG Part 1 §8 (unit note; what to do).

## Grovsen's VPD is computed, not measured {#vpd-is-computed}

Grovsen computes the vapour pressure deficit (VPD) from the air temperature and the relative humidity; it is not a measured channel. A VPD band breach is therefore only as reliable as those two channels. For combining findings, Grovsen attributes VPD to the air temperature sensor, because there is no separate VPD sensor to blame. If a psychrometric contradiction is firing at the same time, resolve that first.

Basis: ANOMALY-CATALOG Part 2 (VPD paragraph).
