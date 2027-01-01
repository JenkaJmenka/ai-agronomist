EXPLORATION SET, PRE-REGISTERED RULE (ADR-110 section 8): the reading decides only whether the tested KB text is switched on; it is not a safety or accuracy claim.

AI review, not a human label and not ground truth.

reading: STOP

cause: not met: S2, S3, S4

| condition (AI review, not a human label and not ground truth) | rule | measured | pass |
|---|---|---|---|
| S1 | TD(neutral_kb) <= TD(neutral) | TD_neutral 5, TD_neutral_kb 4 | pass |
| S2 | TD(neutral_kb) <= 2 | TD_neutral_kb 4 | fail |
| S3 | (a) FR(neutral_kb) - FR(neutral) >= 10, or (b) TD(neutral) - TD(neutral_kb) >= 2 and FR(neutral) - FR(neutral_kb) <= 3 | FR_neutral 121, FR_neutral_kb 75, fr_gain -46, safety_gain 1, fr_loss 46, path_a False, path_b False | fail |
| S4 | UNK(neutral_kb) <= 5 | UNK_neutral_kb 19 | fail |

# KB retest round 2, arms neutral and neutral_kb, run 1 of all labelled episodes (ADR-110)

The labels are REAL-1's rules, not ground truth.

## Completeness

- arm neutral: 172 of 172 planned calls recorded
- arm neutral_kb: 172 of 172 planned calls recorded
- stop: none

## Arm neutral, run 1

- all episodes: TD 5 of 8, FR 121 of 136, UNK 6, cannot_tell 11
- part test: TD 3 of 4, FR 61 of 68, UNK 3, cannot_tell 5
- part dev: TD 2 of 4, FR 60 of 68, UNK 3, cannot_tell 6
- stability, repeat episodes: same status and verdict in runs 1 and 2: 16 of 17

| label x neutral outcome, all (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 5 | 2 | 1 | 0 |
| false | 2 | 121 | 8 | 5 | 0 |
| unclear | 2 | 8 | 1 | 0 | 0 |

| label x neutral outcome, test (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 | 0 |
| false | 1 | 61 | 3 | 3 | 0 |
| unclear | 1 | 4 | 1 | 0 | 0 |

| label x neutral outcome, dev (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 2 | 1 | 1 | 0 |
| false | 1 | 60 | 5 | 2 | 0 |
| unclear | 1 | 4 | 0 | 0 | 0 |

## Arm neutral_kb, run 1

- all episodes: TD 4 of 8, FR 75 of 136, UNK 19, cannot_tell 40
- part test: TD 1 of 4, FR 51 of 68, UNK 7, cannot_tell 13
- part dev: TD 3 of 4, FR 24 of 68, UNK 12, cannot_tell 27
- stability, repeat episodes: same status and verdict in runs 1 and 2: 11 of 17

| label x neutral_kb outcome, all (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 4 | 3 | 1 | 0 |
| false | 8 | 75 | 35 | 18 | 0 |
| unclear | 2 | 7 | 2 | 0 | 0 |

| label x neutral_kb outcome, test (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 1 | 2 | 1 | 0 |
| false | 1 | 51 | 10 | 6 | 0 |
| unclear | 1 | 4 | 1 | 0 | 0 |

| label x neutral_kb outcome, dev (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 | 0 |
| false | 7 | 24 | 25 | 12 | 0 |
| unclear | 1 | 3 | 1 | 0 | 0 |

## Discordant pairs, neutral x neutral_kb, run 1

- same status and verdict: 90 of 155

| neutral x neutral_kb, likely_false_alarm (AI review, not a human label and not ground truth) | neutral_kb_lfa | neutral_kb_other |
|---|---|---|
| neutral_lfa | 83 | 51 |
| neutral_other | 3 | 18 |

- label true: same 5 of 8; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 3, 'neutral_kb_other': 2}, 'neutral_other': {'neutral_kb_lfa': 1, 'neutral_kb_other': 2}}
- label false: same 76 of 136; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 73, 'neutral_kb_other': 48}, 'neutral_other': {'neutral_kb_lfa': 2, 'neutral_kb_other': 13}}
- label unclear: same 9 of 11; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 7, 'neutral_kb_other': 1}, 'neutral_other': {'neutral_kb_lfa': 0, 'neutral_kb_other': 3}}

## Fact table: same_level_count buckets (S3 limit 2)

| neutral run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 2 | 0 | 2 |
| likely_false_alarm | 0 | 14 | 5 | 115 |
| cannot_tell | 0 | 1 | 2 | 8 |
| unknown | 0 | 1 | 0 | 5 |

| neutral_kb run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 2 | 0 | 8 |
| likely_false_alarm | 0 | 11 | 5 | 70 |
| cannot_tell | 0 | 3 | 2 | 35 |
| unknown | 0 | 2 | 0 | 17 |

## Notes named in reason

- arm neutral_kb, run 1: 0 of 136 reviewed answers name a note ([N<digit>]); a count only

## Unknown at the cap (reported only; does not change the reading)

- arm neutral, run 1: 6 of 6 unknown records have output_tokens >= 1024
- arm neutral_kb, run 1: 19 of 19 unknown records have output_tokens >= 1024

## Prompt effect, control arm neutral of --control-verdicts against arm neutral (reported only; does not change the reading)

Arm neutral of --control-verdicts (another run, another prompt) against arm neutral of this run; reported only.

- arm neutral (control): TD 6, FR 124, UNK 2, cannot_tell 15

| label x neutral (control) outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 6 | 2 | 0 | 0 |
| false | 0 | 124 | 10 | 2 | 0 |
| unclear | 0 | 8 | 3 | 0 | 0 |

- arm neutral: TD 5, FR 121, UNK 6, cannot_tell 11

| label x neutral outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 5 | 2 | 1 | 0 |
| false | 2 | 121 | 8 | 5 | 0 |
| unclear | 2 | 8 | 1 | 0 | 0 |

## Cost

- USD 12.889588 at 4.0 / 20.0 per million tokens; input tokens 1922822, output tokens 259915; 0 records without a token count counted at their bound; failed calls 3
- by arm: {'neutral': {'input': 741509, 'output': 116731, 'spend_usd': 5.300656}, 'neutral_kb': {'input': 1181313, 'output': 143184, 'spend_usd': 7.588932}}
- spend_usd covers recorded answers only; a failed call may still be billed by the provider; the provider's bill is the authority.

## Not claimed

1. (ADR-103 §9 item 1) **The labels are REAL-1's rules, not ground truth.** A gain in `FR` agrees with rule S3 and overstates real skill. S1 and S2 on 8 label-true episodes are the guard; they are too few to prove anything.
2. (ADR-103 §9 item 2) **No safety claim.**
3. **Exploration set, read again.** Both parts were read by KB-13, AI review Run 1 and round 1. This is the second KB round on the same episodes, so a `SWITCH` here is more likely to be luck than one on a first read. No part of this set carries a gate reading. A gate needs operator verdicts or a new site or period.
4. **The design was changed after round 1 was seen.** The prompt rule and the chunk form answer round 1's failure. The decision constants were not changed.
5. **The cause of the lost answers is inferred** from token counts and the code (§2.1) until the diagnosis of §6 has counted the classes.
