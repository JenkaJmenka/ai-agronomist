# ADR-077: Anomaly Detection page — episode views and a review-status bar replace the score timeline

- Status: Accepted (2026-12-16), accepted by silence, flagged to Eugene in the thread: D3 (the third verdict
  `unclear`) and D6 (removing `ScoreTimeline`) went beyond his brief; he saw both in the thread on 2026-12-16 and did
  not object. This is not an explicit yes. Eugene decided the page design on 2026-12-16 (goal brief, quoted in §1).
  Was: Proposed (plan only, 2026-12-16). Review note N2 of `docs/review/claude-project-thread-gqnydf.md`.
- Date: 2026-12-16
- Deciders: Eugene (views A/B/D, bar C, hard rule, one PR); architect (data path, verdict, timeline, tasks)
- Tasks: EV-1 .. EV-7 in `.agents/tasks.json`, one stack, one pull request (§8); EV-8, EV-9 (ADR-079)
- Related: ADR-040 (episode verdicts, review queue), ADR-046 (site-detector episodes in the list), ADR-021 (list
  query budget), ADR-018 §7.2 (record/explanation join), ADR-030/ADR-055 (LSTM-VAE kept as a score, may be switched off)
- Amended by: ADR-078 (EV-4 scope), ADR-079 (renumbered from ADR-076, 2026-12-16), ADR-080 (review notes N2-N7,
  2026-12-16: status, D4 start-before-window rule, D5 truncation wording); ADR-093 (2026-12-16: "Show this day"
  keeps the overview on the period, D4 last bullet)

## 1. Goal (Eugene, 2026-12-16)

On `web/features/anomalies/AnomaliesView.tsx`, the card "Anomaly score timeline" (`:200-210`, `ScoreTimeline`) plots
only the LSTM-VAE `anomaly_score` and is empty while the LSTM-VAE is off. Replace it with:

- **C** a review-status bar above the views: the episodes of the window counted by Operator Feedback verdict —
  real / false / unclear / not reviewed;
- a toggle of three views, default **A**:
  - **A** episodes per day, stacked bars by detector;
  - **B** calendar heatmap, one square per day, shade = episode hours; a click on a day shows its episodes;
  - **D** detector × week matrix: rows = detectors, cells = episode count, coloured.
- **Hard rule:** the page must not depend on specific sensors. The views use only episodes, detectors and verdicts.
- Grovsen design, light and dark mode, loading / empty / error states, vitest tests, small tasks, one PR.

## 2. What exists (read 2026-12-16, main checkout; nothing was run)

| Need | Existing API `GET /api/anomalies/episodes` | Source |
|---|---|---|
| detector | yes, `detector` | `src/api/schemas/anomaly_episodes.py:26` |
| start / end | yes, `start_ts`, `end_ts` (stuck faults get the real span from `anomaly_episodes`) | `:33-34`, `anomaly_episode_service.py:443-485` |
| verdict | **no** | the response has `record_id` and the explanation summary only (`anomaly_episode_service.py:182-291`); verdicts live in `episode_verdicts` (`src/db/models.py:980-1017`) |
| every episode of the window | **no** | reading episodes are ranked by `peak_score` and cut at `ANOMALY_EPISODE_MAX` (200, `anomaly_episode_service.py:344-345`); drift and site-detector episodes are each cut at the same limit (`:160-169`, `:551-552`, `:663`). The page's window is the Period control (days to months), so a calendar of a month routinely exceeds 200 |
| cheap enough for a month | **no** | every reading episode carries its samples with enrichment (`_enrich_episode_samples`, `:356`); the response is cached 300 s (`routes/anomalies.py:121`), so a new verdict would show up to 5 minutes late |

The merged list is `reading_episodes + drift_episodes + site_episodes` (`anomaly_episode_service.py:173`); the
reading episodes come from flagged `sensor_readings` rows at the page threshold (LSTM-VAE and the upload rule
detectors), the other two from `anomaly_episodes` rows.

**Verdict values.** `episode_verdicts.verdict` allows only `confirmed_anomaly` and `false_positive` (check constraint,
`models.py:1008-1012`, migration `alembic/versions/038_episode_verdicts.py:48-51`); the request carries a bool
`is_true_anomaly` (`src/api/schemas/review_queue.py:47`), and the form offers two radios
(`web/features/feedback/components/VerdictForm.tsx:41-63`). **"Unclear" does not exist anywhere** (grep of `src/`,
`web/features`, `web/lib`, `web/app`: no match). Only `path = 'upload'`, non-synthetic rows can get a verdict
(`review_queue_service.py:179-196`).

So the client **cannot** compute bar C (no verdict, no `unclear`) and cannot count A/B/D correctly for a window with
more than 200 episodes of one source. A small server addition is needed (D1, D2), and the verdict needs a third value
(D3).

## 3. Decisions

### D1. One new read endpoint: `GET /api/anomalies/episodes/spans` — a compact, uncapped-in-practice list; the client aggregates

Request: the same query parameters as `/episodes` (`tenant_id`, `greenhouse_id`, `start`, `end`, optional
`threshold` with the same default, `routes/anomalies.py:122-161`), the same `enforce_tenant_access`.

Response `AnomalyEpisodeSpansResponse`:

```json
{
  "spans": [
    {"episode_id": "…", "record_id": "…|null", "channel": "…", "detector": "…",
     "start_ts": "ISO", "end_ts": "ISO",
     "verdict": "confirmed_anomaly|false_positive|unclear|null"}
  ],
  "span_count": 0,
  "truncated": false,
  "threshold": 0.5
}
```

- The spans are the **same episodes** the merged list holds, built by the **same code path** (same grouping, the same
  stuck-fault augmentation, the same drift and site-detector queries, the same record join), without samples, without
  sample enrichment, and with a limit per source of `EPISODE_SPAN_MAX = 5000` instead of 200. When any source has
  more than the limit, `truncated` is true and that source is cut. Order: `start_ts` ascending, then `episode_id`.
- `EPISODE_SPAN_MAX` is a module constant in `src/api/services/anomaly_episode_service.py` (backend-owned), not in
  `src/config.py` (ml-engineer's). It is a safety bound on payload size, not a tuned value: 5000 spans are about
  0.6 MB of JSON (the architect's estimate, ~120 bytes per span, not measured).
- **Not cached** (no `@cache`): a verdict given on Operator Feedback must show on the next read, as the review queue
  is not cached either (ADR-040 §2.5). Cost: the flagged-row grouping runs on every request; the client caches it
  with the page's `staleTime`.
- **The client aggregates** (per day, per week, per verdict). Server-side day buckets would need a time zone
  parameter and would fix one bucketing for every future view; a list of spans lets the three views and the
  day drill-down use one payload.

Alternatives rejected:

- *Compute everything from `/episodes`.* Wrong counts above 200 episodes per source, no verdict, heavy payload with
  samples, 300 s cache. Raising `ANOMALY_EPISODE_MAX` would make the list page slower for everyone and still cap.
- *A server aggregate (counts per day × detector, hours per day, counts per verdict).* Smaller payload, but needs a
  time-zone contract, three result shapes, and the drill-down of view B still needs the episodes of a day (a second
  endpoint). Rejected for size of change.

### D2. The verdict is joined in the existing record/explanation statement, and also appears on `/episodes`

`_attach_record_and_explanation` (`anomaly_episode_service.py:182-291`) already selects the matched
`anomaly_episodes` row per episode in **one** statement. It gains an outer join to `episode_verdicts`
(`episode_id = anomaly_episodes.id` and the tenant) and sets `episode["verdict"]` to the matched row's verdict or
`None`. The page budget stays 5 statements (`tests/api/test_anomaly_episode_drift_fields.py:163-164`; ADR-021).
`AnomalyEpisodeSummary` gains `verdict: Optional[Literal[...]] = None`, so the list can show it later; the web
schema reads it as nullish.

Consequences, accepted:

- A reading episode takes the verdict of the row it is linked to. When no row of its own detector overlaps, the
  existing fallback links it to another eligible row on the channel (`:276-282`) and it shows that row's verdict —
  the same rule that already gives it that row's explanation line.
- Drift-watch episodes are labelled on the Drift Watch page (`POST /api/drift-watch/feedback`, ADR-040 §2.2), not
  in `episode_verdicts`; they count as **not reviewed** here. Live (`path = 'live'`) site-detector rows and reading
  episodes without a row cannot get an Operator Feedback verdict at all; they also count as **not reviewed**. The
  bar says "Not reviewed", not "Open in the queue".

### D3. A third verdict `unclear` for upload episodes

Eugene's bar has four buckets; the store has two values. Options:

| Option | For | Against |
|---|---|---|
| **A. Add `unclear` to `episode_verdicts` (chosen)** | Bar C is what Eugene asked; the operator can record "looked, cannot tell"; one check-constraint change | A migration, an API field, a form change in Operator Feedback |
| B. Show three buckets only | No backend change | Not Eugene's design |
| C. Derive "unclear" (e.g. low `operator_confidence`) | No migration | Invented meaning; the operator never said "unclear" |

Details:

- **Migration `045`** (planned and first built as `044`, next after `043_kb_chunk_reviews.py`; renumbered on
  2026-12-16 by ADR-084 because `main` took `044` for `site_detector_mutes`; it now follows that one): replace the check
  constraint `ck_episode_verdicts_verdict` with `verdict IN ('confirmed_anomaly', 'false_positive', 'unclear')`
  (`batch_alter_table` for SQLite, as other constraint changes in the chain). Downgrade **deletes** rows with
  `verdict = 'unclear'` before restoring the two-value constraint (they would violate it); lossy by design, stated
  in the migration docstring. No existing row changes on upgrade. Single replica: a constraint swap on a small table.
- **Request:** `EpisodeVerdictRequest` gains `verdict: Optional[Literal['confirmed_anomaly','false_positive','unclear']] = None`;
  `is_true_anomaly` becomes `Optional[bool] = None`; exactly one of the two must be given (422 otherwise). Existing
  clients that send `is_true_anomaly` work unchanged. `EpisodeVerdictResponse.verdict` gains `'unclear'`.
- **Queue:** an `unclear` verdict is a verdict: the row leaves the open queue like the other two (the filter
  `~has_verdict`, `review_queue_service.py:69-85`, is unchanged). Reason: "unclear" is the operator's answer, and
  keeping it open would make the queue never shrink. To revisit an episode, the operator overwrites the verdict
  (re-post, ADR-040 §2.3) — today only via the API; a UI for that is not planned.
- **Downstream:** none. Like the other two values, it feeds no learner (ADR-040 §2.6). The KB sync step that ADR-066
  §6.4 plans to read from `episode_verdicts` is not built; when it is, it must treat `unclear` as "no label".
- **Incidents** (`POST /api/feedback/mark-anomaly`) keep their bool; the form offers "Unclear" only for
  `kind === 'episode'`.

### D4. Bucketing rules of the views (client, pure functions)

All in UTC, the zone every timestamp on the page is shown in (`web/lib/formatTime.ts:10-24`). A site far from UTC
sees its nights split across two days; accepted for consistency with the tables.

- **Days of the window:** every UTC day from the day of `windowStart` to the day of `windowEnd`, including days
  without episodes.
- **A — episodes per day:** an episode counts once, on the UTC day of its `start_ts`; stacked by `detector`. The
  sum of all bars equals the number of spans.
- **B — hours per day:** an episode contributes, to each UTC day it overlaps, the hours of `[start_ts, end_ts]`
  inside that day and inside the window. A day with at least one episode and 0 hours (single-row reading episodes,
  stuck faults without a record) gets the lightest non-empty shade, so it never looks empty. Shade levels: 0 for no
  episode, else 1..4 = `ceil(4 × hours / max_hours_of_the_window)` clamped to 1..4. A click selects the day and lists
  the spans that overlap it (detector, channel as plain text, start–end, verdict).
- **D — detector × week:** ISO weeks starting Monday 00:00 UTC; an episode counts in the week of its `start_ts`;
  rows sorted by total count descending, then name; the cell shade uses the same 0..4 rule on counts.
- **Spans that started before the window (A and D):** a span whose `start_ts` is before the first day of the window
  counts on the **first day** (A) and in the **first week** (D); one after the last day counts on the last day / last
  week. Drift-watch spans keep their real `detected_ts` as `start_ts` and are **not clipped** to the window
  (`anomaly_episode_service.py:604-607`), so a long-running alert lands here. Deliberate, not a bug: it keeps the sum
  of the bars of A equal to the number of spans and to the total of bar C. The first bar / first week can therefore
  look inflated by long-running alerts. Implemented by `clampedIndex` (`web/features/anomalies/lib/episodeOverview.ts:110-117`,
  used for A at `:129` and for D at `:208`) and tested in `episodeOverview.test.ts` ("Started before the window:
  counted on the first day, so the sum holds"). Do not "fix" it. Added 2026-12-16, review note N5 (ADR-080).
- **C — bar:** `confirmed_anomaly` → Real, `false_positive` → False, `unclear` → Unclear, `null` → Not reviewed; the
  four counts add up to the number of spans.
- **Detector names and colours:** the raw `detector` string with `_` shown as a space (the backend headline does the
  same, `anomaly_episode_service.py:697-700`); no list of detector ids anywhere in the client, so a new detector
  needs no frontend change. Colours: the detectors of the window sorted by name, the n-th gets `var(--chart-((n mod 8)+1))`
  (`web/app/globals.css:55-62`, dark `:114-121`; `web/lib/colors.ts` is the canvas twin). Beyond 8 detectors the
  palette wraps; the legend always names them.
- **Selection of a day (A and B):** selecting a day shows its episode list under the view; a "Show this day" button
  narrows the page window (URL `from`/`to`) to that UTC day through `useChartRangeSelect().onChartRangeSelect`
  (`web/lib/useChartRangeSelect.ts:45-51`) — the same path the timeline's drag-select used, so the tables below follow.
  **Amended by ADR-093 (2026-12-16, Eugene's bug report):** the card itself then re-bucketed to that one day. Now
  "Show this day" also pins the overview's window in the URL (`overviewFrom`/`overviewTo`), so A/B/D keep the whole
  period with the day selected while only the page window narrows; "Show whole period" restores it.

No sensor name, unit, channel list or reading value is read by any view. `channel` is displayed as text in the day
list only.

### D5. Rendering: HTML/SVG with CSS variables, no new dependency, no uPlot

The three views are small (≤ ~90 days × ≤ ~20 detectors) and discrete. Plain elements styled with CSS variables
follow light/dark automatically (the token guard `web/test/tokenAdoption.test.ts` forbids raw colours in `features/`).
Shades: `color-mix(in srgb, var(--accent) <p>%, transparent)` for B and D; verdict colours `--sev-critical` (Real),
`--sev-ok` (False), `--sev-warning` (Unclear), `--chart-8` (Not reviewed). Any new Tailwind utility gets its token in
`globals.css` in the same task (lessons.md line 22); inline `style` with `var(...)` needs none.

States: loading → `Skeleton`; error → an inline message in the card (never thrown to the page's error boundary:
e2e specs mock `**/api/bff/anomalies/**` with a generic body, `web/test/e2e/perf.spec.ts:58-60`, and the page must
still load); empty → "No episodes in this window"; truncated → a note that the counts cover only part of the period and the
period should be narrowed. The note names no number (ADR-080, review note N6), so it cannot drift from
`EPISODE_SPAN_MAX`.

**What a truncated window holds (corrected 2026-12-16, review note N7).** On overflow the kept spans are **not** "the
first 5000" in time. Each source is cut by its own order: reading episodes keep the highest `peak_score`
(`anomaly_episode_service.py:437-439`); drift-watch and site-detector episodes keep the newest first (the `ORDER BY`
of their queries, `:636-640` and `:760`). The per-day and per-week shape of a truncated window is therefore a
**biased sample**, skewed toward high-score and recent episodes, not a prefix of the period. The only correct
reading of a truncated window is "narrow the period", which is what the note says.

### D6. `ScoreTimeline`: remove it (recommended), not "keep only when LSTM-VAE scores exist"

| Option | For | Against |
|---|---|---|
| **Remove the card, the component and its test (chosen)** | Satisfies the hard rule outright; one layout for every site; less code; the LSTM-VAE keep-or-retire decision (ADR-030/ADR-055) is still open, so no new effort goes into an LSTM-only view; the peak score of each episode stays in the episode tables | The score-vs-threshold picture is gone; its drag-to-zoom is replaced by "Show this day" (D4) |
| Keep it only when the window has a non-null `anomaly_score` | Nothing lost for LSTM sites | The page changes shape by site and by the LSTM switch; a second chart above the new views on long windows; the rule "only episodes, detectors and verdicts" is kept only in spirit; the `rows` scan stays |

`ThresholdControl` stays: the threshold still selects which flagged readings form reading episodes, in the spans and
in the tables. Reintroducing the timeline later is a revert of one task's file deletions.

### D7. Where the views go on the page

Only the graphical view changes: the card at `AnomaliesView.tsx:200-210` is replaced by one `EpisodeOverviewCard`
(bar C, the A/B/D toggle, the selected-day list). The table view (`:291-346`) is unchanged. The new card gets the
same `windowStart`, `windowEnd`, `threshold` as the tables (`:68-69`) and is enabled under the same condition as the
enrichment queries (`rows.length > 0 && !isRefetching`, `:75`). The view toggle is local component state, default A,
not URL state (it changes no data; a reload showing A is acceptable). `AnomaliesView.tsx` is already 365 lines
(over the 300 of `web/AGENTS.md`); the change must not add lines to it (net ≤ 0), splitting it is not in scope.

## 4. Consequences

- One new endpoint, one new response field on `/episodes`, one migration, one new verdict value, one new form option.
- The page no longer reads `anomaly_score` for a chart; the readings query remains for the counts and tables.
- "Not reviewed" includes episodes nobody can review in Operator Feedback today (drift-watch, live rows, reading
  episodes without a row). The bar does not distinguish them (open point 2).
- The `/episodes` `verdict` field is subject to its 300 s cache; the spans endpoint is not.

## 5. Not read, not run

- No command, test or build was run; line numbers are of the main checkout on 2026-12-16.
- `build_episodes` with `sample_limit=0` was not read: the worker finds how to skip sample work without changing the
  `/episodes` output (or keeps the samples and drops them before serialising, if skipping is not clean).
- `tests/api/_alembic_chain.py` and the SQLite constraint-change precedent in the alembic chain were not read; the
  worker finds one (or uses `batch_alter_table` with `recreate='always'`).
- The e2e specs under `web/test/e2e/` were grepped, not read in full: no spec names the score timeline card.
- **Still not measured (2026-12-16):** the size and time of `/episodes/spans` for a real month of the busiest tenant.
  The record matcher in `_attach_record_and_explanation` is O(reading episodes × records) in Python and the route is
  uncached (review note N4). ADR-080 removes only the recovery-tag statement from the spans path; it does not bound
  this cost. Measure one month of the busiest tenant before relying on the views in production.

## 6. Open points for Eugene

1. **D3 `unclear`** goes beyond the brief's UI scope (migration + Operator Feedback form). If he prefers three
   buckets for now, EV-1 and EV-4 are dropped, and EV-2/EV-5 lose the `unclear` literal. *(2026-12-16: accepted by
   silence, flagged to Eugene in the thread; see Status.)*
2. Should "Not reviewed" be split into "open in the queue" and "cannot be reviewed here"? Needs a `reviewable` flag on
   each span; not planned.
3. **D6** removes the timeline; the alternative is in the table. *(2026-12-16: accepted by silence, flagged to
   Eugene in the thread; see Status.)*
4. UTC days (D4) versus the greenhouse's local day: no time zone exists per greenhouse in the client today.

## 7. Single-replica note

Nothing here adds a background job, a writer of live readings or a second replica. The migration is a constraint swap.

## 8. Task plan (one stack, one pull request)

| Id | Owner | What | Base |
|---|---|---|---|
| EV-1 | backend-engineer | `unclear` verdict: migration 045 (built as 044; renumbered by ADR-084, EV-15), model, request/response schema, service; tests | origin/main |
| EV-2 | backend-engineer | `verdict` in the record join and on `/episodes`; `GET /api/anomalies/episodes/spans`; tests | agent/EV-1 |
| EV-3 | frontend-engineer | Regenerate `web/openapi.json` and `web/lib/api-types.gen.ts` | agent/EV-2 |
| EV-4 | frontend-engineer | Operator Feedback: "Unclear" option for episodes, sent as `verdict` | agent/EV-3 |
| EV-5 | frontend-engineer | Spans fetch + hook, `verdict` on the episode schema, pure bucketing lib; vitest | agent/EV-4 |
| EV-6 | frontend-engineer | Components: review-status bar, views A, B, D; vitest | agent/EV-5 |
| EV-7 | frontend-engineer | `EpisodeOverviewCard` with toggle and day list; wire into `AnomaliesView`; delete `ScoreTimeline`; vitest | agent/EV-6 |
| EV-8 | backend-engineer | Renumber the ADR references under `src/`, `alembic/`, `tests/` of the stack (ADR-079) | agent/EV-7 |
| EV-9 | frontend-engineer | Renumber the ADR references under `web/` of the stack; regenerate the OpenAPI snapshot (ADR-079) | agent/EV-8 |

Linear on purpose: each step builds on the previous branch so the pull request is the head of the stack. The
orchestrator merges nothing into a base before that task's verifier PASS (lessons.md, T3). Since ADR-079 the head of
the stack is EV-9.
