# Season rest-level read (ADR-090 section 6)

## Word of the read

**met** (failed parts: none)

Reference `tests/research/results/real_data_recheck_deficit_min_duration.json` (commit e250d1672b0eaf0d7967bc0ceaf3760605edec20), current `tests/research/results/real_data_recheck_season_rest.json` (commit 5f35f0a18b652145afcf0d94fef0f64bdac805d0, config source code default), inventory `tests/research/results/real_data_check.json`; arm `full`, humidity binding `humidity`.

## Line cleared

| side | cleared | reference count | Wilson 95 % low | Wilson 95 % high |
|---|---|---|---|---|
| false | 111 | 136 | 0.7427 | 0.8723 |
| true | 0 | 8 | 0.0000 | 0.3244 |
| unclear (shown, not read) | 0 | 11 | | |

Line cleared: **met**: the lower Wilson 95 % limit of f/n_false is above the upper limit of t/n_true.

## Guard no_new_span

Holds: **yes**; current humidity episodes that overlap no reference humidity episode: 0.

none

## Guard others_unchanged

Holds: **yes**.

Differences of stuck_tolerant (bindings other than humidity):

none

Differences of pair_air_canopy:

none

Verdict changes on an equal span (listed, not judged; they do not fail the guard):

none

## Beside, not read

Current counts by verdict:

| episodes | true | false | unclear | total |
|---|---|---|---|---|
| humidity | 12 | 18 | 13 | 43 |
| stuck_tolerant | 40 | 44 | 15 | 99 |

Reference true humidity episodes:

| onset | end | covered |
|---|---|---|
| 2026-02-01T21:45:00+00:00 | 2026-02-02T00:25:00+00:00 | yes |
| 2026-02-06T14:55:00+00:00 | 2026-02-06T16:55:00+00:00 | yes |
| 2026-04-26T23:25:00+00:00 | 2026-04-27T01:55:00+00:00 | yes |
| 2026-09-12T00:00:00+00:00 | 2026-09-12T02:15:00+00:00 | yes |
| 2026-11-17T12:10:00+00:00 | 2026-11-17T14:15:00+00:00 | yes |
| 2026-11-20T10:20:00+00:00 | 2026-11-20T14:15:00+00:00 | yes |
| 2026-12-28T06:40:00+00:00 | 2026-12-28T08:50:00+00:00 | yes |
| 2026-12-31T20:45:00+00:00 | 2026-12-31T23:00:00+00:00 | yes |

Alerting:

- stuck_tolerant bindings of arm full in state `alerting`: none
- current stuck_tolerant episodes in mode `alert`: 0

## Limits of the read

- one site
- one year (2025 data shifted into 2026, §4)
- 8 true episodes
- verdicts by rules (circular, ADR-065 §1 finding 4)
- in sample (§3 item 1)
