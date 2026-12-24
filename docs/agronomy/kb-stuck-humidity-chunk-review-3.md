AI review, not a human agronomist's opinion.
Date: 2026-12-24. brief: KB2-2 (ADR-110). Files read: `.agents/rules/common.md`, `.agents/lessons.md`; `kb/alert_playbooks/stuck-tolerant-relative-humidity.md` (the file under review, after KB2-1); the ROUND-1 TEXT of the same file (given in the brief); `docs/agronomy/kb-stuck-humidity-knowledge.md` (KBR-1); `docs/agronomy/kb-stuck-humidity-chunk-review-2.md`; `kb/README.md`; `src/api/services/llm/types.py` (the `EvidencePack` types); ADR-110 sections 4.2 and 5 only; ADR-048 D5; ADR-061 section 3 (D1). No file under `tests/research/results/`, no other section of ADR-110, and no part of ADR-065, ADR-072, ADR-094 to ADR-097 or ADR-103 sections 2 and 8 was read.

# Third review of the humidity playbook chunks (stuck_tolerant, relative_humidity)

This is an AI review. It is not a reviewer's signature on the review page (`kb/README.md` rule 6). Eugene and the architect decide what follows (ADR-110 section 5.3). Every chunk was judged again from its text, as the model reads it under rule 6 of ADR-110 section 4.2. No verdict was copied from the second review.

## Summary

accept 4, revise 0, reject 0 of 4 chunks

| Check | Chunks with a problem |
|---|---|
| Does not match a KBR-1 statement | none required (three chunks match S4, S8, S6; `normal-saturation-rest` has no KBR-1 statement, as before) |
| Holds a count from a labelled set or a Grovsen run | 0 |
| States a repeat-count threshold that decides a verdict | 0 |
| Pushes the reader towards `cannot_tell` or abstaining under rule 6 | 0 |
| Not physically sound for any crop | 0 |
| `Then:` line names no single direction and no explicit "no verdict" | 0 |
| `Otherwise:` line does not say "adds nothing", or a sentence points to `cannot_tell`, abstaining or "neither way" | 0 |
| Statement, direction or card fields changed from the ROUND-1 TEXT | 0 |

The detector-label count of the agent rules ("false" items judged `fault` or `unclear`) does not apply: this brief has chunks, not detector episodes.

Checks made for every chunk:

- The words "points neither way", "says nothing" and "cannot be made" of the ROUND-1 TEXT are gone. Each case they described is now a case under `Otherwise:` where "this note adds nothing". No sentence names `cannot_tell`, abstaining, "undecided" or "neither way".
- The front matter, the four heading lines and the chunk order are the same as in the ROUND-1 TEXT.
- The `Card fields read:` lines of the first three chunks are word for word the same as in the ROUND-1 TEXT. `normal-saturation-rest` had no such line in round 1 and has none now.
- All card fields named exist in `EvidencePack` (`src/api/services/llm/types.py`): `channel_windows[].channel`, `.baseline` and `.episode` with `min`, `max`, `mean`, `slope_per_hour`; `inventory.items[]` with `channel_key`, `quantity`, `location`, `role`, `status`; `weather[]`; `episode.duration_minutes`. The allowed values of `role` and `status` are not in the evidence (the type is a free string).
- The body length (at most 2000 characters) was estimated by reading, not counted by a tool. All four bodies look to be under the limit. The exact counts are not in the evidence.

## One row per chunk

| chunk slug | verdict | matches KBR-1 statement | holds a count from a labelled set or a Grovsen run | states a repeat-count threshold that decides a verdict | pushes the reader towards cannot_tell or abstaining (rule 6) | physically sound for any crop | Then line names one verdict direction or explicitly no verdict | Otherwise line says the note adds nothing, no sentence to cannot_tell / abstaining / neither way | statement, direction and card fields unchanged from ROUND-1 TEXT | reason | what to change | confidence | what would change my mind |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `rh-flat-while-air-temperature-moves` | accept | S4 | no | no | no | yes | yes (`fault`) | yes | yes | At a steady water content, relative humidity must move when the air temperature moves, and stepwise, delayed actuators make a held humidity swing, not lie flat; the `Then:` line gives one reason for `fault` and the near-top, flat-temperature and shared-box cases are now "adds nothing" cases, which rule 6 reads as "changes nothing". Statement, direction and the card-field line are the same as in round 1. | Nothing required. Optional: the `Applies when:` line does not repeat the near-top exclusion; it is only under `Otherwise:`. A human may want "and the humidity does not rest near the top of the range" added to `Applies when:`, so that the condition alone is complete. | high | A model output that uses this note as a reason for `fault` on a near-top rest while the air cools; that would show that the exclusion must stand in `Applies when:`. |
| `top-of-range-rest-through-sunrise` | accept | S8 | no | no | no | yes | yes (`fault`, a wet probe) | yes | yes | Warming air after sunrise loses relative humidity unless water comes in at the same rate, and the climate computer usually starts drying, while water on the sensing element holds a probe at the top until it dries; the link to ADR-061 D1 (a rest at saturation is cleared, so a card rest sits just below it) is correct. The dull-day, fogging, short-outlast and no-light-channel cases are now "adds nothing" cases; none points to `cannot_tell`. | Nothing required. Optional: under `Otherwise:` the words "which is normal" give a second direction inside a line that should only stop the note; "this note adds nothing when the rest outlasts dawn by a short while only (see the note `normal-saturation-rest`)" would keep the case without a direction. The card has no series and no local time, so a model cannot see "a short while after dawn" on the card. | medium | A model output that cites this note as a reason for `normal`, or that hesitates because it cannot see the time after dawn; then the "which is normal" words must go. |
| `second-humidity-probe-moves` | accept | S6 | no | no | no | yes | yes (`fault` for the flat probe) | yes | yes | Two working probes of the same air move together, so a moving second probe against a flat one points to the flat one; the condition is checkable on the card (`quantity` relative humidity, same `location`, `status` and `role` of a measured channel). A deficit or dew point is correctly an "adds nothing" case, because it follows this probe, and the one-probe case no longer says "points neither way". | Nothing required. | medium | A site where a channel with quantity relative humidity, the same location and a measured status is in fact a calculated value that moves on its own; it would give a false `fault` reason. |
| `normal-saturation-rest` | accept | none | no | no | no | yes | yes (explicit "no verdict from this note") | yes | yes | The chunk keeps the README statement "since ADR-061 D1 a rest at saturation is cleared by day and by night", gives the dawn delay with its condition (after a night at saturation) and its source status (ADR-048 D5, design reasoning, not measured), and sends a near-top card rest to `top-of-range-rest-through-sunrise`. Its `Then:` line says "no verdict from this note", which rule 6 ("a note is never a reason for cannot_tell") reads as "this note does not vote", not as "undecided". | Nothing required. Optional, carried over from the second review: the quoted Grovsen reading "saturated air by day in a wet winter house is the air, not the sensor" is stronger than the physics, because a wet probe in such a house also reads 100 %. The chunk labels it as unreviewed reasoning for the clearing, so it does not act on the card. | medium | A model output that reads "no verdict from this note" as a reason to answer `cannot_tell`, or that uses this note as a reason for `normal` on a card rest below 100 %. |

## What a human agronomist should check first

1. `top-of-range-rest-through-sunrise`, `Otherwise:` line: the words "which is normal" for a rest that outlasts dawn by a short while. The card shows no series and no local time, so the reader cannot check this case. Decide if the words should go, so that the line only stops the note. The two notes also point to each other (`normal-saturation-rest` sends a near-top rest here, this note sends a short dawn outlast there); check that this loop does not leave the reader without a direction.
2. `normal-saturation-rest`, `Then:` line: whether "no verdict from this note" is safe for the model under rule 6, or whether it reads as "undecided". This is the form point that the round-1 notes failed on in general; the AI cannot test it without a run.
3. `rh-flat-while-air-temperature-moves`: whether the near-top exclusion must stand in `Applies when:` and not only in `Otherwise:`, and whether "a few percent for each degree" holds at the humidity levels of the sites (carried over).
4. `second-humidity-probe-moves`: which values of `inventory.items[].role` and `inventory.items[].status` mean "a measured channel" on the sites Grovsen serves. The values are not in the evidence.
5. `top-of-range-rest-through-sunrise`: how long air near saturation in a closed house goes on after sunrise, and how strong the light must be before the `fault` reason holds (carried over; the AI opened no source for it).
6. `normal-saturation-rest`: the quoted reasoning "saturated air by day in a wet winter house is the air, not the sensor", and whether the chunk should also say that a probe stuck at 100 % is cleared by the same rule (ADR-048 D5 names that risk for winter).
