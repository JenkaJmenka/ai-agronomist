# ADR-080: EV stack review notes N2–N7 and the shade duplication, applied in the same PR

- Status: Accepted (2026-12-16; Eugene: "all notes applied in the same PR", goal brief of 2026-12-16)
- Date: 2026-12-16
- Deciders: Eugene (all notes in this PR; N4 cheap part only; N6 generic wording); architect (how)
- Amends: ADR-077 (status, D4, D5, §5, §6)
- Input: `docs/review/claude-project-thread-gqnydf.md` (code-reviewer, PASS WITH NOTES, 2026-12-16)
- Tasks: EV-10 (backend-engineer), EV-11 (frontend-engineer) in `.agents/tasks.json`, stacked on agent/EV-9

## 1. Context

The review of the EV stack (EV-1..EV-9, ADR-077/078/079) found no blocker and seven notes plus one minor
duplication. EV-1..EV-9 are merged into `claude/project-thread-gqnydf`; that branch is the pull request. Eugene wants
every note applied in that same PR. Line numbers below are of the main checkout (which has that branch checked out),
read on 2026-12-16.

## 2. Decisions per note

| Note | Decision | Where |
|---|---|---|
| N1 EV-8/EV-9 state | Nothing for the architect: `.agents/tasks.json` already shows both `done`/`passes: true` (read 2026-12-16). Status fields are the orchestrator's (via `dispatch.sh`). | — |
| N2 ADR-077 still Proposed | Status set to **Accepted, by silence**: Eugene saw D3 and D6 in the thread on 2026-12-16 and did not object. Recorded as that, not as an explicit yes. | ADR-077 Status, §6 |
| N3 unscoped `DELETE` in migration 045 downgrade (the review calls it 044; renumbered by ADR-084) | No change. The reviewer judged it justified (a tenant-scoped delete would make the schema downgrade fail); ADR-077 D3 already requires it and the docstring states it. | — |
| N4 uncached spans route cost | **Cheap part only (EV-10):** skip `_apply_cross_channel_recovery_tags` on the spans path. **The real month-size timing is not measured**; ADR-077 §5 now says so. | EV-10, ADR-077 §5 |
| N5 spans before the window on the first day | Record the rule in ADR-077 D4 (deliberate; keeps sum A = total C). No code change. | ADR-077 D4 |
| N6 hard-coded 5000 in the card | **Drop the number from the text (EV-11)**; generic wording. | EV-11, ADR-077 D5 |
| N7 "first 5000" wording | ADR-077 D5 corrected: truncation is a biased sample (readings by `peak_score`, drift/site newest first). | ADR-077 D5 |
| Minor: `LEVEL_PERCENT` + shade in two components | Move into one small lib file (EV-11), behaviour unchanged. | EV-11 |

## 3. N4: skip the recovery tags on the spans path

**Read (2026-12-16).** `_build_reading_episodes` (`src/api/services/anomaly_episode_service.py:383-455`) always calls
`_apply_cross_channel_recovery_tags` (`:445-448`). That function (`:897-952`) issues one statement
(`_fetch_recovery_release_events`, `:806-853`) unless every episode is a stuck fault, and sets only
`episode["is_recovery"]`. It never reorders, never changes `peak_score`, and runs after the rank-and-cap (`:437-439`).
Downstream on the spans path: `_collect_episodes` (`:204-257`) and `_attach_record_and_explanation` (`:260-380`) do not
read `is_recovery`; `fetch_episode_spans` (`:171-201`) projects each episode to `_SPAN_FIELDS` (`:135-137`: episode_id,
record_id, channel, detector, start_ts, end_ts, verdict), which does not include `is_recovery`. So **the tag affects
no returned field of `/spans`**; skipping it is safe. `/episodes` returns `is_recovery`
(`src/api/schemas/anomaly_episodes.py:91`) and must keep the tagging.

**Decision.** Skip the call when `incidents is None` — the same flag the function already uses to mean "spans path"
for sample enrichment (`:450-452`). No new parameter.

| Option | For | Against |
|---|---|---|
| **Gate on `incidents is None` (chosen)** | One condition, matches the existing spans switch; no signature change | Couples "no samples" and "no tags" under one flag (documented in the docstring) |
| New `tag_recovery: bool` parameter | Explicit | Two flags that are always set together today; more surface |
| Leave it (reviewer: harmless) | No change | One wasted statement and an O(episodes × releases) loop per spans request; Eugene asked for it |

**Not done, and not measured.** This removes one statement and one loop; it does not bound the
O(reading episodes × records) matcher in `_attach_record_and_explanation` (`:341-370`) on up to `EPISODE_SPAN_MAX`
reading episodes. The size and time of `/episodes/spans` for a real month of the busiest tenant are **not measured**
(ADR-077 §5). A measurement, and any index or matcher change it calls for, is a separate decision.

## 4. N6: no number in the truncation note

The card text "Counts cover at most 5000 episodes per source…"
(`web/features/anomalies/components/EpisodeOverviewCard.tsx:131-133`) duplicates `EPISODE_SPAN_MAX`
(`anomaly_episode_service.py:132`).

| Option | For | Against |
|---|---|---|
| **Generic text, no number (chosen, Eugene)** | One-file frontend change; cannot drift; with N7 the number misleads anyway (the kept set is not "the first N") | The operator does not see the bound |
| Return the bound in `AnomalyEpisodeSpansResponse` | Exact | Schema, OpenAPI regeneration, backend + frontend tasks for a note |

New wording: "Counts cover only part of the period. Narrow it to see them all." (`data-testid` unchanged). The card
test (`EpisodeOverviewCard.test.tsx:149-158`) stops asserting the number and instead asserts the note holds no digit
and still says to narrow the period.

## 5. Shared shade of views B and D

`LEVEL_PERCENT = [0, 25, 45, 70, 95]` and the `color-mix(in srgb, var(--accent) <p>%, transparent)` string appear in
`DetectorWeekMatrix.tsx:12-19` and `EpisodeCalendarHeatmap.tsx:16-27`. They move to a new
`web/features/anomalies/lib/accentShade.ts` (exported `LEVEL_PERCENT` and `accentShade(level): string`), with its own
vitest. Not into `episodeOverview.ts`: that file already holds the bucketing (about 270 lines) and the 300-line limit of
`web/AGENTS.md` would be at risk. Each component keeps its own wrapper, because the return shapes differ (D returns
`undefined` for level 0; B returns a border-only style). The existing component tests are not edited and must pass
unchanged — that is the behaviour check.

## 6. Consequences

- `/episodes/spans` issues one statement fewer when any reading episode is not a stuck fault; its body is unchanged.
- `/episodes` is unchanged (still tagged; its 5-statement budget test is untouched).
- The truncation note no longer names a number; ADR-077 D5 explains what a truncated window holds.
- Single replica: no writer, job or scaling change.

## 7. Not run

No command was run in the planning session. File contents and line numbers come from reading the main checkout on
2026-12-16. Workers report what they measure.
