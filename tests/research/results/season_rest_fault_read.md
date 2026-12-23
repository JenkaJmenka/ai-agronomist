# Injected-fault check of the season rest levels (ADR-090 section 9)

**Word: not met**

Reasons: `loss`.

Rule: ADR-090 section 9.3 (d), τ = 0.1, m_min = 35. Family `humidity_stuck`, channel `humidity`. Seed before 0, after 0.

| arm | commit | tenant sha256 | rows | tracked changes at run |
|---|---|---|---|---|
| before | `5f35f0a18b652145afcf0d94fef0f64bdac805d0` | `92261edb985315a6…` | 105121 | False |
| after | `5f35f0a18b652145afcf0d94fef0f64bdac805d0` | `92261edb985315a6…` | 105121 | False |

## Build

Build active in the after arm: yes. Seasons with levels after: summer, winter.

| arm | season levels in params | rest-level table |
|---|---|---|
| before | no | () |
| after | yes | relative_humidity |

## Readable

| check | holds |
|---|---|
| `build_active` | yes |
| `before_without_build` | yes |
| `same_run_inputs` | yes |
| `same_events` | yes |
| `pooled_params_equal` | yes |
| `other_channels_equal` | yes |
| `one_humidity_binding` | yes |
| `enough_found_before` | yes |

## Counts and intervals

| count | value |
|---|---|
| n_test_expected | 192 |
| n_test_kept | 192 |
| n_paired | 164 |
| F_before | 124 |
| F_after | 116 |
| L | 8 |
| G | 0 |
| C_before | 28 |
| C_after | 28 |
| B_before | 27 |
| B_after | 26 |

- recall before F_before/|P|: 124/164 [68.5, 81.5] %
- recall after F_after/|P|: 116/164 [63.4, 77.2] %
- loss L/F_before: 8/124 [3.3, 12.2] %

## Conditions

| condition | holds |
|---|---|
| `loss` | no |
| `recall_intervals` | yes |
| `clean_coincidence` | yes |
| `budget` | yes |
| `variants_found` | yes |

## Beside, not read

G (not found before, found after): 0. L* at the measured F_before: 6.

### Per variant (test | calibration)

| arm | variant | test events | test hits | test clean | detected | calibration events | calibration hits | calibration clean |
|---|---|---|---|---|---|---|---|---|
| before | 24h_sigma_0 | 24 | 18 | 5 | yes | 26 | 17 | 4 |
| before | 24h_sigma_0.1 | 24 | 18 | 5 | yes | 26 | 17 | 4 |
| before | 24h_sigma_0.3 | 24 | 18 | 5 | yes | 26 | 17 | 4 |
| before | 24h_sigma_0.5 | 24 | 18 | 5 | yes | 26 | 17 | 4 |
| before | 8h_sigma_0 | 24 | 18 | 2 | yes | 26 | 17 | 1 |
| before | 8h_sigma_0.1 | 24 | 18 | 2 | yes | 26 | 17 | 1 |
| before | 8h_sigma_0.3 | 24 | 18 | 2 | yes | 26 | 17 | 1 |
| before | 8h_sigma_0.5 | 24 | 18 | 2 | yes | 26 | 17 | 1 |
| after | 24h_sigma_0 | 24 | 17 | 5 | yes | 26 | 14 | 3 |
| after | 24h_sigma_0.1 | 24 | 17 | 5 | yes | 26 | 14 | 3 |
| after | 24h_sigma_0.3 | 24 | 17 | 5 | yes | 26 | 14 | 3 |
| after | 24h_sigma_0.5 | 24 | 17 | 5 | yes | 26 | 14 | 3 |
| after | 8h_sigma_0 | 24 | 17 | 2 | yes | 26 | 14 | 1 |
| after | 8h_sigma_0.1 | 24 | 17 | 2 | yes | 26 | 14 | 1 |
| after | 8h_sigma_0.3 | 24 | 17 | 2 | yes | 26 | 14 | 1 |
| after | 8h_sigma_0.5 | 24 | 17 | 2 | yes | 26 | 14 | 1 |

### Per onset (paired events)

| week | day | paired | found before | lost (variants) |
|---|---|---|---|---|
| 25 | 3 | 8 | 0 | 0 |
| 25 | 5 | 8 | 8 | 0 |
| 26 | 3 | 8 | 0 | 0 |
| 26 | 5 | 8 | 8 | 0 |
| 27 | 3 | 8 | 8 | 0 |
| 27 | 5 | 8 | 8 | 0 |
| 28 | 3 | 4 | 4 | 0 |
| 28 | 5 | 4 | 4 | 0 |
| 29 | 3 | 8 | 8 | 0 |
| 29 | 5 | 8 | 8 | 0 |
| 30 | 3 | 8 | 0 | 0 |
| 30 | 5 | 8 | 8 | 0 |
| 33 | 3 | 8 | 8 | 0 |
| 33 | 5 | 8 | 8 | 0 |
| 34 | 3 | 8 | 0 | 0 |
| 34 | 5 | 8 | 8 | 0 |
| 35 | 3 | 8 | 8 | 0 |
| 35 | 5 | 8 | 8 | 8 |
| 37 | 3 | 4 | 4 | 0 |
| 37 | 5 | 8 | 8 | 0 |
| 41 | 5 | 8 | 0 | 0 |
| 42 | 5 | 8 | 8 | 0 |

### Per season (paired events)

| season | paired | F_before | L |
|---|---|---|---|
| summer | 148 | 116 | 8 |
| winter | 16 | 8 | 0 |

### Humidity binding per arm

| arm | binding | quantity | state | reason |
|---|---|---|---|---|
| before | humidity | relative_humidity | shadow | shadow: budget not yet met |
| after | humidity | relative_humidity | shadow | shadow: budget not yet met |

### After arm, per season (counts only)

| season | weeks | count | over limit | levels kept |
|---|---|---|---|---|
| summer | 5 | 2 | no | 2 |
| winter | 8 | 8 | no | 8 |

### product_stuck.json, from before ADR-061

humidity_stuck test hits and events per variant of tests/research/results/product_stuck.json (2026-12-10), from before ADR-061; shown beside, not part of the read.

| variant | test hits | test events |
|---|---|---|
| 24h_sigma_0 | 18 | 24 |
| 24h_sigma_0.1 | 18 | 24 |
| 24h_sigma_0.3 | 18 | 24 |
| 24h_sigma_0.5 | 18 | 24 |
| 8h_sigma_0 | 18 | 24 |
| 8h_sigma_0.1 | 18 | 24 |
| 8h_sigma_0.3 | 18 | 24 |
| 8h_sigma_0.5 | 18 | 24 |

## Limits of the rule

- The 8 variants share their 24 onsets and hold the same onset value, so the 192 events are not 192 independent trials. The Wilson interval is narrower than the truth, which `variants_found` and the per-onset table beside partly offset.
- One site, one seed, out-of-sample levels from 13 weeks: a lower bound for production (b).
- τ is a judgement, not a measured value.
