# Onset check of the season rest levels (ADR-090 section 9.6)

**Word: confirmed**

Rule: ADR-090 section 9.6.3: refuted when far_lost >= 1; else confirmed when near_lost >= 1 and near_kept == 0; else mixed (test split only). Over the onsets the before arm finds in at least one variant; near = held_near_season_level, lost = lost in at least one variant.

Family `humidity_stuck`, channel `humidity`, commit `91ca264cef9cd9dd6579e5f1b8ad7826fee7517c`.

## test

| | lost | kept |
|---|---|---|
| near a season level | 1 | 0 |
| not near | 0 | 16 |

No sample in the hold window: 0.

## calibration

| | lost | kept |
|---|---|---|
| near a season level | 3 | 0 |
| not near | 0 | 13 |

No sample in the hold window: 0.

## Per onset

| week | day | split | season | no_sample | held_near_season_level | held_near_pooled_level | held_at_limit | clean_flat_before_onset | clean_flat_at_season_level_before_onset | variants | clean_before_variants | found_before_variants | lost_variants |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 3 | calibration | winter | no | yes | yes | no | yes | yes | 8 | 0 | 0 | 0 |
| 0 | 5 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 1 | 3 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 1 | 5 | calibration | winter | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 4 | 3 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 4 | 5 | calibration | winter | no | yes | yes | no | yes | yes | 8 | 0 | 0 | 0 |
| 5 | 3 | calibration | winter | no | yes | no | no | no | no | 8 | 0 | 8 | 8 |
| 5 | 5 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 6 | 3 | calibration | winter | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 6 | 5 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 8 | 3 | calibration | winter | no | yes | no | no | no | no | 8 | 0 | 8 | 8 |
| 8 | 5 | calibration | winter | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 13 | 3 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 13 | 5 | calibration | winter | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 16 | 3 | calibration | winter | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 16 | 5 | calibration | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 18 | 3 | calibration | summer | no | no | no | no | no | no | 8 | 8 | 0 | 0 |
| 18 | 5 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 20 | 3 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 20 | 5 | calibration | summer | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 21 | 3 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 21 | 5 | calibration | summer | no | yes | no | no | no | no | 8 | 0 | 8 | 8 |
| 23 | 3 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 23 | 5 | calibration | summer | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 24 | 3 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 24 | 5 | calibration | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 25 | 3 | test | summer | no | no | yes | no | no | no | 8 | 0 | 0 | 0 |
| 25 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 26 | 3 | test | summer | no | no | yes | no | no | no | 8 | 0 | 0 | 0 |
| 26 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 27 | 3 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 27 | 5 | test | summer | no | no | no | no | yes | no | 8 | 0 | 8 | 0 |
| 28 | 3 | test | summer | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 28 | 5 | test | summer | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 29 | 3 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 29 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 30 | 3 | test | summer | no | no | yes | no | no | no | 8 | 0 | 0 | 0 |
| 30 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 33 | 3 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 33 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 34 | 3 | test | summer | no | no | yes | no | no | no | 8 | 0 | 0 | 0 |
| 34 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 35 | 3 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 35 | 5 | test | summer | no | yes | no | no | no | no | 8 | 0 | 8 | 8 |
| 37 | 3 | test | summer | no | no | no | no | no | no | 8 | 4 | 4 | 0 |
| 37 | 5 | test | summer | no | no | no | no | no | no | 8 | 0 | 8 | 0 |
| 41 | 3 | test | winter | no | yes | yes | no | no | no | 8 | 8 | 0 | 0 |
| 41 | 5 | test | winter | no | yes | yes | no | no | no | 8 | 0 | 0 | 0 |
| 42 | 3 | test | winter | no | no | no | no | no | no | 8 | 8 | 0 | 0 |
| 42 | 5 | test | winter | no | no | no | no | yes | no | 8 | 0 | 8 | 0 |

## Clean samples of the test weeks near a level of their season

| season | samples | near a season level |
|---|---|---|
| summer | 20160 | 2493 |
| winter | 4032 | 1656 |

## Limits

- Booleans and counts only; no value, level or width is written.
- The flat test before the onset uses the spread only, not the persistence statistic of the detector.
- One site, one seed, levels from the 13 calibration weeks.
