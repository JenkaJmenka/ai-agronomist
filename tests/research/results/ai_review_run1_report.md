EXPLORATION, not a gate reading (ADR-096 section 1; ADR-072 section 9.1 'One read, still'); dev and test parts are both read.

AI review, not a human label and not ground truth. Provisional labels from an AI review (ADR-096 section 6); never merged with the rule labels of REAL-1 or with human labels.

# AI review, two arms, on all labelled KB-13 episodes (ADR-096)

The labels are REAL-1's rules, not ground truth.

KB-13 (from ADR-072 section 9.1, not recomputed): arm kb 0 of 68 likely_false_alarm, cannot_tell for all 78; arm no_kb 29 of 68 likely_false_alarm (first run).

ADR-094's one-arm run (AG3-2) was not made; it is superseded by this run.

## Completeness

- arm with_repeats: 172 of 172 planned calls recorded; stop: none
- arm no_repeats: 172 of 172 planned calls recorded; stop: none

## Arm with_repeats, part test, run 1

- arm with_repeats, part test: label false called likely_false_alarm: 53 of 68 (Wilson 95 %: 66.7 % to 86.2 %); missing 0
- arm with_repeats, part test: label true called likely_false_alarm: humidity|2026-11-20T10:20:00+00:00, humidity|2026-12-28T06:40:00+00:00, humidity|2026-12-31T20:45:00+00:00
- arm with_repeats, part test: unknown: ungrounded_output:schema 2
- arm with_repeats, part test: answers with a verdict naming the repeats item: 44 of 76

| label x with_repeats test outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 | 0 |
| false | 0 | 53 | 13 | 2 | 0 |
| unclear | 0 | 2 | 4 | 0 | 0 |

## Arm with_repeats, part dev, run 1

- arm with_repeats, part dev: label false called likely_false_alarm: 46 of 68 (Wilson 95 %: 55.8 % to 77.6 %); missing 0
- arm with_repeats, part dev: label true called likely_false_alarm: humidity|2026-04-26T23:25:00+00:00
- arm with_repeats, part dev: unknown: none
- arm with_repeats, part dev: answers with a verdict naming the repeats item: 52 of 77

| label x with_repeats dev outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 1 | 3 | 0 | 0 |
| false | 0 | 46 | 22 | 0 | 0 |
| unclear | 0 | 2 | 3 | 0 | 0 |

- arm with_repeats, test part: same status and verdict in runs 1 and 2: 14 of 17

## Arm no_repeats, part test, run 1

- arm no_repeats, part test: label false called likely_false_alarm: 45 of 68 (Wilson 95 %: 54.3 % to 76.3 %); missing 0
- arm no_repeats, part test: label true called likely_false_alarm: humidity|2026-11-17T12:10:00+00:00, humidity|2026-12-28T06:40:00+00:00
- arm no_repeats, part test: unknown: none

| label x no_repeats test outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 2 | 2 | 0 | 0 |
| false | 2 | 45 | 21 | 0 | 0 |
| unclear | 0 | 1 | 5 | 0 | 0 |

## Arm no_repeats, part dev, run 1

- arm no_repeats, part dev: label false called likely_false_alarm: 38 of 68 (Wilson 95 %: 44.1 % to 67.1 %); missing 0
- arm no_repeats, part dev: label true called likely_false_alarm: humidity|2026-02-06T14:55:00+00:00, humidity|2026-04-26T23:25:00+00:00
- arm no_repeats, part dev: unknown: ungrounded_output:schema 1

| label x no_repeats dev outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 2 | 2 | 0 | 0 |
| false | 0 | 38 | 29 | 1 | 0 |
| unclear | 0 | 2 | 3 | 0 | 0 |

- arm no_repeats, test part: same status and verdict in runs 1 and 2: 13 of 17

- unknown, all records (summed over arms and parts, not a per-part figure): ungrounded_output:schema 4

## Agreement between the arms, part test

- part test: same status and verdict in both arms: 55 of 78 (true 1 of 4, false 49 of 68, unclear 5 of 6)

| with_repeats x no_repeats, test (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 43 | 15 | 0 |
| cannot_tell | 1 | 5 | 12 | 0 |
| unknown | 1 | 0 | 1 | 0 |

## Agreement between the arms, part dev

- part dev: same status and verdict in both arms: 64 of 77 (true 3 of 4, false 56 of 68, unclear 5 of 5)

| with_repeats x no_repeats, dev (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 39 | 9 | 1 |
| cannot_tell | 0 | 3 | 25 | 0 |
| unknown | 0 | 0 | 0 | 0 |

## Fact table: same_level_count buckets (S3 limit 2)

| rule label, test | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| true | 0 | 4 | 0 | 0 |
| false | 0 | 0 | 5 | 63 |
| unclear | 0 | 5 | 1 | 0 |

| with_repeats test run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 5 | 4 | 49 |
| cannot_tell | 0 | 4 | 2 | 12 |
| unknown | 0 | 0 | 0 | 2 |

| no_repeats test run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 2 |
| likely_false_alarm | 0 | 3 | 5 | 40 |
| cannot_tell | 0 | 6 | 1 | 21 |
| unknown | 0 | 0 | 0 | 0 |

| rule label, dev | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 |
| false | 0 | 1 | 0 | 67 |
| unclear | 0 | 5 | 0 | 0 |

| with_repeats dev run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 3 | 0 | 46 |
| cannot_tell | 0 | 6 | 1 | 21 |
| unknown | 0 | 0 | 0 | 0 |

| no_repeats dev run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 4 | 0 | 38 |
| cannot_tell | 0 | 5 | 1 | 28 |
| unknown | 0 | 0 | 0 | 1 |

## Cost

- calls 344, input tokens 1402938, output tokens 243284, USD 10.48 at 4 / 20 per million tokens; 0 records without a token count counted at their bound; failed calls 0
- by arm: arm with_repeats input 724309, output 119951, USD 5.30; arm no_repeats input 678629, output 123333, USD 5.18
- spend_usd covers recorded answers only; a failed call may still be billed by the provider; the provider's bill is the authority.
