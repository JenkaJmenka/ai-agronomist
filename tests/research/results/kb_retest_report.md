EXPLORATION SET, PRE-REGISTERED RULE (ADR-103 section 8): the reading decides only whether the tested KB text is switched on; it is not a safety or accuracy claim.

AI review, not a human label and not ground truth.

reading: STOP

cause: not met: S3, S4

| condition (AI review, not a human label and not ground truth) | rule | measured | pass |
|---|---|---|---|
| S1 | TD(neutral_kb) <= TD(neutral) | TD_neutral 6, TD_neutral_kb 2 | pass |
| S2 | TD(neutral_kb) <= 2 | TD_neutral_kb 2 | pass |
| S3 | (a) FR(neutral_kb) - FR(neutral) >= 10, or (b) TD(neutral) - TD(neutral_kb) >= 2 and FR(neutral) - FR(neutral_kb) <= 3 | FR_neutral 124, FR_neutral_kb 46, fr_gain -78, safety_gain 4, fr_loss 78, path_a False, path_b False | fail |
| S4 | UNK(neutral_kb) <= 5 | UNK_neutral_kb 21 | fail |

# KB retest, arms neutral and neutral_kb, run 1 of all labelled episodes (ADR-103)

The labels are REAL-1's rules, not ground truth.

## Completeness

- arm neutral: 172 of 172 planned calls recorded
- arm neutral_kb: 172 of 172 planned calls recorded
- stop: none

## Arm neutral, run 1

- all episodes: TD 6 of 8, FR 124 of 136, UNK 2, cannot_tell 15
- part test: TD 3 of 4, FR 65 of 68, UNK 1, cannot_tell 5
- part dev: TD 3 of 4, FR 59 of 68, UNK 1, cannot_tell 10
- stability, repeat episodes: same status and verdict in runs 1 and 2: 15 of 17

| label x neutral outcome, all (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 6 | 2 | 0 | 0 |
| false | 0 | 124 | 10 | 2 | 0 |
| unclear | 0 | 8 | 3 | 0 | 0 |

| label x neutral outcome, test (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 | 0 |
| false | 0 | 65 | 2 | 1 | 0 |
| unclear | 0 | 4 | 2 | 0 | 0 |

| label x neutral outcome, dev (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 3 | 1 | 0 | 0 |
| false | 0 | 59 | 8 | 1 | 0 |
| unclear | 0 | 4 | 1 | 0 | 0 |

## Arm neutral_kb, run 1

- all episodes: TD 2 of 8, FR 46 of 136, UNK 21, cannot_tell 68
- part test: TD 1 of 4, FR 32 of 68, UNK 8, cannot_tell 32
- part dev: TD 1 of 4, FR 14 of 68, UNK 13, cannot_tell 36
- stability, repeat episodes: same status and verdict in runs 1 and 2: 10 of 17

| label x neutral_kb outcome, all (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 2 | 6 | 0 | 0 |
| false | 11 | 46 | 58 | 21 | 0 |
| unclear | 3 | 4 | 4 | 0 | 0 |

| label x neutral_kb outcome, test (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 1 | 3 | 0 | 0 |
| false | 2 | 32 | 26 | 8 | 0 |
| unclear | 1 | 2 | 3 | 0 | 0 |

| label x neutral_kb outcome, dev (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 1 | 3 | 0 | 0 |
| false | 9 | 14 | 32 | 13 | 0 |
| unclear | 2 | 2 | 1 | 0 | 0 |

## Discordant pairs, neutral x neutral_kb, run 1

- same status and verdict: 58 of 155

| neutral x neutral_kb, likely_false_alarm (AI review, not a human label and not ground truth) | neutral_kb_lfa | neutral_kb_other |
|---|---|---|
| neutral_lfa | 51 | 87 |
| neutral_other | 1 | 16 |

- label true: same 2 of 8; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 1, 'neutral_kb_other': 5}, 'neutral_other': {'neutral_kb_lfa': 1, 'neutral_kb_other': 1}}
- label false: same 51 of 136; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 46, 'neutral_kb_other': 78}, 'neutral_other': {'neutral_kb_lfa': 0, 'neutral_kb_other': 12}}
- label unclear: same 5 of 11; likely_false_alarm pairs {'neutral_lfa': {'neutral_kb_lfa': 4, 'neutral_kb_other': 4}, 'neutral_other': {'neutral_kb_lfa': 0, 'neutral_kb_other': 3}}

## Fact table: same_level_count buckets (S3 limit 2)

| neutral run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 0 | 0 | 0 |
| likely_false_alarm | 0 | 14 | 6 | 118 |
| cannot_tell | 0 | 4 | 1 | 10 |
| unknown | 0 | 0 | 0 | 2 |

| neutral_kb run-1 outcome (AI review, not a human label and not ground truth) | null | 0 | 1 | >=2 |
|---|---|---|---|---|
| plausible_fault | 0 | 3 | 0 | 11 |
| likely_false_alarm | 0 | 6 | 4 | 42 |
| cannot_tell | 0 | 9 | 3 | 56 |
| unknown | 0 | 0 | 0 | 21 |

## Notes named in reason

- arm neutral_kb, run 1: 134 of 134 reviewed answers name a note ([N<digit>]); a count only

## Prompt effect (reported only; does not change the reading)

Run 1's arm with_repeats (another day, the product prompt) against arm neutral; reported only.

- arm with_repeats: TD 4, FR 99, UNK 2, cannot_tell 46

| label x with_repeats outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 4 | 4 | 0 | 0 |
| false | 0 | 99 | 35 | 2 | 0 |
| unclear | 0 | 4 | 7 | 0 | 0 |

- arm neutral: TD 6, FR 124, UNK 2, cannot_tell 15

| label x neutral outcome (AI review, not a human label and not ground truth) | plausible_fault | likely_false_alarm | cannot_tell | unknown | missing |
|---|---|---|---|---|---|
| true | 0 | 6 | 2 | 0 | 0 |
| false | 0 | 124 | 10 | 2 | 0 |
| unclear | 0 | 8 | 3 | 0 | 0 |

## Cost

- USD 12.411628 at 4.0 / 20.0 per million tokens; input tokens 1805002, output tokens 259581; 0 records without a token count counted at their bound; failed calls 0
- by arm: {'neutral': {'input': 732565, 'output': 118362, 'spend_usd': 5.2975}, 'neutral_kb': {'input': 1072437, 'output': 141219, 'spend_usd': 7.114128}}
- spend_usd covers recorded answers only; a failed call may still be billed by the provider; the provider's bill is the authority.

## Not claimed

1. **The labels are REAL-1's rules, not ground truth.** A note that says "a level the channel returns to on many days is more likely held than frozen" agrees with rule S3 by construction. A gain in `FR` therefore overstates real skill. S1 and S2, measured on the 8 label-true episodes, are the guard. They are too few to prove anything.
2. **No safety claim.** With 8 true episodes, `TD ≤ 2` cannot show that the review is safe. It only shows that the KB did not make it worse here.
3. **Exploration set.** Both parts were read before. After this run, no part of this set carries a gate reading of the AI review. A gate needs operator verdicts or a new site or period (ADR-085 §8 row 1).
4. **One site, one detector (`stuck_tolerant`), one quantity (relative humidity), one model.** The production model is the gateway's `LLM_ANTHROPIC_MODEL`, which may differ.
5. **The knowledge is an AI agronomist's**, reviewed by the same kind of agent. It is not a human agronomist's. No outside source was opened.
6. **`SWITCH` is not a decision to turn the AI review on.** `LLM_AI_REVIEW_ENABLED` remains Eugene's decision (ADR-085 §8 row 2).
7. **`STOP` is not a finding that a knowledge base cannot help.** It says only that this KB text, with this prompt, on this exploration set, in one run, did not meet the switch bar of §8. It ends nothing by itself (§1).
