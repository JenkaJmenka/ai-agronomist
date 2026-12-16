# ADR-089: Drift Watch review notes N3–N8 and N10–N12, applied in the same PR

- Status: Accepted (2026-12-16; Eugene's rule: every review comment is applied in the same PR; goal brief of 2026-12-16)
- Date: 2026-12-16
- Deciders: Eugene (all notes in this PR; N11 wording "False alarms/mo (calibration)"; N9 not touched); architect (how)
- Amends: ADR-088 D2 (input mode only for a listed input), D3 (link note), D6 (unknown input filter), D7 (false-alarm column label)
- Input: `docs/review/claude-project-thread-1k4ery.md` (code-reviewer, PASS WITH NOTES, 2026-12-16)
- Task: DW-4 (frontend-engineer) in `.agents/tasks.json`, stacked on `agent/DW-3`

## 1. Context

The review of the DW stack (DW-1..DW-3, ADR-088) found no blocker. N3–N12 are code notes; Eugene wants them
applied in the same PR, except N9 (request volume, a measurement question), which stays out. N1 (task records)
and N2 (ADR-088 approval and the four §4 answers) are orchestrator/Eugene items and are not part of this ADR.
Line numbers are of the main checkout, which has the DW-3 tree, read on 2026-12-16.

## 2. Decisions per note

| Note | Decision |
|---|---|
| N3 link note vs open panel | The note is hidden whenever the page list holds the linked episode (D1 below). |
| N4 unknown `input_id` | Input mode opens only for an `input_id` that is in the loaded inputs list (D2). |
| N5 select shows "All inputs" while filtering | A disabled option for the unknown id is rendered and selected (D3). |
| N6 input texts twice, arrow twice, `DASH` x4 | One copy in `lib/driftFormat.ts` (D4). |
| N7 hook imports a type from a component | `DriftPanelMode` and `DriftPanelTarget` move to `hooks/driftPanelTypes.ts` (D5). |
| N8 link keys parsed twice | `useDriftDeepLink` returns the parsed keys; `useDriftPanelTarget` stops parsing (D5). |
| N9 request volume | **Not touched** (Eugene). ADR-088 D1/D4 "not measured" stays. |
| N10 armed assertion cannot fail | The Alerting `<dd>` gets a test id; the test asserts its exact text (D6). |
| N11 false-alarm rate reads as live | Label "False alarms/mo (calibration)" in the Input health header and the panel summary; the calibration assertion is restored (D7). |
| N12 loose test types | Typed `vi.fn<...>` fetch mocks; complete typed fixtures instead of partial-object casts (D8). |

## 3. Decisions

**D1 (N3). Gate the note on the list match.** Read: `hooks/useDriftPanelTarget.ts:68-80` prefers the list match;
`DriftWatchView.tsx:54` renders `<DriftLinkNote status={deepLink.status} />` regardless; `DriftLinkNote.tsx:8`
renders for `missing` and `error`. Every row click writes the link keys (`hooks/useDriftPanel.ts:30-39`), so every
click starts the narrow lookup (`hooks/useDriftDeepLink.ts:78-89`), and a failed or missed lookup shows the note
beside the panel that shows the episode. Decision: the hook returns `listMatched: boolean`
(`listMatch != null`); the view renders `DriftLinkNote` only when `!listMatched`. `DriftLinkNote.tsx` is unchanged.

| Option | For | Against |
|---|---|---|
| **Gate in the view on `listMatched` (chosen, reviewer's fix)** | One flag; the note keeps meaning "the page cannot show the link" | The lookup request still runs on every click (N9, out of scope) |
| Skip the lookup when the list matches | Also saves the request | Changes the lookup's enabling and query key behaviour (ADR-088 D3, "nothing else in the lookup changes"); a performance change belongs with N9 |
| Map the status inside `DriftLinkNote` | — | The note would need the list; it is a pure status display |

**D2 (N4). Input mode only for a listed input.** Read: `hooks/useDriftPanelTarget.ts:91-99` opens input mode for
any `input_id` once the lookup is `found`, with `input: null` for an unknown id, and `DriftWatchPanel.tsx:74` then
fetches `DriftSeriesCharts inputId=<URL value>`. Before ADR-088 an unknown id was ignored. Decision: input mode
opens only when `inputs` holds an input with that `input_id`. While the inputs list loads, `inputs` is empty, so
the panel appears once the list arrives; an unknown id (or a failed inputs request) opens no panel, sends no
series request and shows no note — the pre-ADR-088 behaviour. The URL is not rewritten (reading never writes).

| Option | For | Against |
|---|---|---|
| **Open only for a listed id; wait for the list (chosen)** | No error panel, no series request for an unknown id; no flash; no new hook parameter (an empty list while loading is "not listed") | An input-only link opens its panel one request later than today |
| Open while the list is loading, close if unknown | Panel a little sooner | A panel that opens and then vanishes; a wasted series request |
| Keep today's behaviour, tell Eugene | No change | Eugene asked for every note to be applied |

**D3 (N5). Show an unknown filter value honestly.** Read: `components/DriftEpisodeFilters.tsx:43-56` binds
`value={inputId ?? ""}` with options from `inputFilterOptions`; an id with no option makes the select show
"All inputs" while the table says "No episodes match the filter.". Decision: when `inputId` is not null and no
option has that value, the select renders one extra option `value={inputId}`, `disabled`, text
`Unknown input (<inputId>)`, `data-testid="filter-input-unknown"`, so the select shows what is filtered. The reset
button and choosing "All inputs" still clear the key.

| Option | For | Against |
|---|---|---|
| **Disabled option for the unknown id (chosen)** | Truthful display; no URL write during render; works while lists load | One more option in a stale-URL case |
| Clear `driftInput` when it matches no option | Self-healing URL | Writes the URL from a render effect; while the lists load every id "matches no option" and would be wiped |

The id is an opaque API value, not a channel name (ADR-088 D10 holds).

**D4 (N6). One copy of the shared display helpers.** Read: `falseAlarmText`, `detectionText`, `outOfSampleText` at
`components/DriftInputHealthCard.tsx:42-54` and `components/DriftInputSummary.tsx:15-27`; the arrow expression at
`components/DriftReviewRow.tsx:30` and `components/DriftWatchPanel.tsx:36`; `const DASH = "—"` in
`DriftInputHealthCard.tsx:19`, `DriftInputSummary.tsx:12`, `DriftEpisodeDetails.tsx:7`, and a literal `"—"` in
`DriftWatchPanel.tsx:39`. Decision: `lib/driftFormat.ts` (ADR-088 D9's home for display helpers) exports `DASH`,
`falseAlarmText`, `detectionText`, `outOfSampleText` and `directionArrow(direction): "↑" | "↓"`; all four
components import them. Same output. `lib/driftSeries.ts` (chart lib, unchanged by ADR-088 D8) is not used for this.

**D5 (N7, N8). Panel types out of the component; the link keys parsed once.** Read: `hooks/useDriftPanelTarget.ts:6`
imports `DriftPanelMode` from `components/DriftWatchPanel.tsx:15`; `useDriftPanelTarget.ts:63-66` parses the
three keys again although `useDriftDeepLink.ts:63-70` already does; `useDriftDeepLink` has one consumer
(`useDriftPanelTarget.ts:62`). Decisions:
- New `hooks/driftPanelTypes.ts` holds `DriftPanelMode` and `DriftPanelTarget` (it may import types from
  `api/` and `hooks/useDriftDeepLink.ts`). `DriftWatchPanel.tsx` and `useDriftPanelTarget.ts` import from it; no
  file under `hooks/` or `lib/` imports from `components/`. `hooks/` rather than `lib/`: `DriftPanelTarget`
  carries `DriftFocus`, a hook type, and `lib/` should not depend on `hooks/`.
- Every arm of `DriftDeepLinkState` gains `readonly link: DriftLinkKeys` (`{ inputId, episode, direction }`, each
  `string | null`, exported from `useDriftDeepLink.ts`) — the same pattern DW-3 used for `episode`.
  `useDriftPanelTarget` reads `deepLink.link` and no longer calls `useQueryStates`. The lookup itself (query key,
  slack, matching) is unchanged. `useDriftPanel.ts` keeps its own `useQueryStates`: it writes, it does not parse.

**D6 (N10). Assert the Alerting row itself.** Read: `components/DriftEpisodeDetails.tsx:21-44` renders the rows
as `[term, value]` pairs with an anonymous `<dd>`; `:30` is Alerting; `DriftWatchView.test.tsx:261` asserts
`details` contains "armed", which "Input status at detection" (`:28`, fixture `:56`) already satisfies.
Decision: the Alerting `<dd>` carries `data-testid="episode-alerting"`; the test asserts its text is exactly
`armed` (and the shadow test, where it reads the details, may assert `Shadow (informational)` on the same id).

**D7 (N11). Label the false-alarm rate as a calibration figure.** Read: `DriftInputHealthCard.tsx:26` header
`False alarms/mo`; `DriftInputSummary.tsx:41` term `False alarms/mo`; the old page labelled the figure
"(calibration)" and the old test asserted it (removed in DW-3 from "shows the out-of-sample figure against
budget", `DriftWatchView.test.tsx:500-505`). Decision (Eugene's wording): both labels read
`False alarms/mo (calibration)`; the cell text stays `0.55/mo`. The assertion comes back in that test: the Input
health table has a column header with exactly `False alarms/mo (calibration)`. `DriftInputHealthCard.test.tsx:86`
(header list) is updated to the new label. This amends ADR-088 D7's column name.

**D8 (N12). Typed test doubles.** Read: `components/DriftSparkline.test.tsx:38` and
`components/DriftSeriesCharts.test.tsx:78` declare `let fetchMock: ReturnType<typeof vi.fn>`;
`DriftSummaryTiles.test.tsx:7-19`, `lib/driftWatchSummary.test.ts:6-23` and `DriftInputHealthCard.test.tsx:7-16`
build fixtures with `as DriftWatchInput` / `as DriftWatchEpisode` casts. Decision: fetch mocks are
`vi.fn<(url: string, init?: RequestInit) => Promise<...>>` (the signature the tests use, as `DriftWatchView.test.tsx:80`
types its mock); fixtures are complete objects typed by annotation or `satisfies` (every required schema field of
`api/driftWatch.ts:5-48` present), so a schema change breaks the fixture at compile time. Out of scope:
`DriftFeedbackButtons.test.tsx:18` (pre-ADR-088 file, not in this PR's diff and not named by the review).

## 4. Consequences

- A row click never shows "Could not look up…" or "…not found…" next to the panel of that episode.
- An input-only link to an id that is not listed opens nothing (as before ADR-088); a listed id opens after the
  inputs list arrives.
- The page still sends the lookup per row click and the sparkline requests (N9, unchanged and not measured).
- No API, BFF, backend, chart or `SidePanel` change. Single replica: untouched.

## 5. Not run

No command was run in the planning session (the architect has no shell). Git state against `origin/main` and
`agent/DW-3` was not checked; file contents and line numbers come from reading the main checkout on 2026-12-16.
The worker and the verifier report what they measure.
