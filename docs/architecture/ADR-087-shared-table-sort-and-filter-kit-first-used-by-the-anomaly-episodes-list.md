# ADR-087: A shared table sort/filter kit in `web/components/ui/`, first used by the "Anomaly episodes" list

- Status: Accepted (2026-12-16, Eugene). Eugene answered the four open points of §7 on 2026-12-16 14:04
  ("1. Ok 2. Fine 3. Ok 4 also fine"); each is marked decided there.
- Date: 2026-12-16
- Deciders: Eugene (goal, "unified UI: one shared component", "options derived from the episodes, never a sensor
  list", one PR); architect (everything else)
- Tasks: TSF-1 .. TSF-5 in `.agents/tasks.json`, one linear stack, one pull request (§8); TSF-6 applies the
  code-review notes in the same pull request (§7.1)
- Related: ADR-077 (the `verdict` field on `/episodes`, D2; the hard rule "no dependence on specific sensors"),
  ADR-046 (record-backed episodes carry placeholder count and score), ADR-025 §5.1 (the explanation panel is
  independent of the list state)
- Number: 087. This plan was first written as number 085, the next free number in the main checkout at the time
  (`HEAD` = `refs/remotes/origin/main` = `d6868f2`, read from `.git/` on 2026-12-16; the highest ADR there was
  084). It was renumbered on 2026-12-16, before any code or commit of TSF-1..TSF-5 existed, because the
  agronomist-agent thread already uses number 085 on its branch; 086 is left free for that thread. Only the
  number changed: the file name, this heading and the citations in tasks TSF-1..TSF-5. No decision changed.
  The architect has no shell, so `git fetch` was not run.

## 1. Goal (Eugene, 2026-12-16)

Add sort and filter to the "Anomaly episodes" list of the Anomaly Detection page
(`web/features/anomalies/components/EpisodeTable.tsx`), used in the Graphical view (`AnomaliesView.tsx:225-243`) and
the Table view (`:309-322`). Rules:

- **Unified UI:** build ONE shared, reusable sort/filter component and hook in `web/components/ui/` that other
  tables can adopt later; use it in the episodes list now.
- **Hard rule (from ADR-077):** filter options are derived from the episodes of the window (detectors, channels),
  never from a hard-coded list of sensors.
- Filters apply before pagination; a change of sort or filter returns to page 1; a clear control and a result
  count; light and dark mode; keyboard accessible; vitest and e2e tests; one PR; no API change unless truly needed.

## 2. What exists (read 2026-12-16, main checkout = `origin/main`; nothing was run)

- **The rows are not a table.** Each episode is a `<details>` card (`EpisodeTable.tsx:210-256`) with an
  `EpisodeSummary` as its `<summary>` and, inside, a `DriftAlertCard`, a `DetectorEpisodeCard` or a sample list.
  There is no `<table>`, no `<th>` and so no place where `aria-sort` is valid.
- **Pagination** is client-side: `paginateItems(state.episodes, pageIndex, TABLE_PAGE_SIZE)` (`:169-173`), page
  size 10 (`TablePagination.tsx:6`); `pageIndex` is component state, reset on window or threshold change
  (`:128-131`).
- **No table in `web/` sorts or filters by user action today.** `DataTable.tsx` renders plain `<th>` text
  (`:169-178`) and uses only the core and pagination row models (`:97-117`); `AnomalyTable` sorts once in code
  (`AnomalyTable.tsx:204-213`); `GroupedAnomalies` has a group-by button row (`GroupedAnomalies.tsx:82-101`).
  The existing control styles to match are the bordered `<select>` of `DateRangeControls.tsx:24-25`
  (`h-8 rounded-[var(--radius-control)] border border-border-strong bg-bg-elevated px-2 text-sm text-text`) and
  `Button` (`secondary`, `ghost`, size `sm`; `Button.tsx:14-26`).
- **Today's order is the server's order, not start time.** Reading episodes arrive ranked by `peak_score`
  descending and cut at `ANOMALY_EPISODE_MAX` = 200 (`anomaly_episode_service.py:436-441`); drift-watch and
  site-detector episodes follow, each cut at the same limit (ADR-077 §2). The client shows that order as given.
  The brief says "sort by start time (default as today)"; these are two different orders (D3).
- **URL state.** The list keeps nothing in the URL: `pageIndex`, the view tab, `tableMode` and `chartMode` are
  component state (`EpisodeTable.tsx:128`, `AnomaliesView.tsx:57-59`). The only URL parameter of the list is
  `explanation` (`useOpenExplanation.ts:13`), which names an open panel, not a table setting.
- **Fields available per episode** (`api/episodes.ts:46-140`): `start_ts`, `duration_seconds` (nullable),
  `peak_score`, `severity` (free string), `detector`, `channel`, `headline`, `verdict` (ADR-077 D2; `null` or a
  missing key means no verdict, `:136-148`), `likely_cause_label`. Record-backed episodes send `peak_score: 0`
  and `sample_count: 0` as placeholders (`lib/episodeKind.ts:13-15`).
- **The headline is not on most rows.** `EpisodeSummary.tsx` never renders `headline`; only
  `DetectorEpisodeCard.tsx:73` does, inside the expanded card. It is a CSV column (`EpisodeTable.tsx:68`, `:96`).
- **CSV:** `buildExportRows(state.episodes)` exports every loaded episode, all pages, in server order (`:199-204`).
- **Sizes:** `EpisodeTable.tsx` is 282 lines; the limit is 300 (`web/AGENTS.md`). `AnomaliesView.tsx` is over the
  limit already and must not grow (ADR-077 D7).

## 3. Decisions

### D1. Client-side over the loaded list; no API change

Sorting and filtering run in the browser over `state.episodes`, which holds at most 200 episodes per source
(reading, drift-watch, site-detector). No endpoint, parameter or response field changes.

| Option | For | Against |
|---|---|---|
| **Client-side (chosen)** | No API change on a live page; instant; one code path for every table that adopts the kit | A window with more than 200 episodes of a source is filtered only within what was loaded |
| Server-side `sort`/`filter` parameters | Correct beyond the cap | A new contract on `/episodes`, cache keys (300 s cache), OpenAPI regeneration, a backend task; the cap is ranked by `peak_score` before any filter, so the service would need restructuring |

Consequence, accepted and visible: when the list is capped the existing line already says "top 200 by peak score
— more exist" (`EpisodeTable.tsx:184-192`). A filter on a capped list finds only loaded episodes; an episode
outside the cap cannot be found by any filter or search. The remedy is the one the page already gives: narrow the
period. The `verdict` on `/episodes` can be up to 300 s old (ADR-077 §4), so the verdict filter can lag the
review-status bar, which reads the uncached spans endpoint.

### D2. The shared kit: a pure module, a hook and one toolbar, all in `web/components/ui/`

| File | What |
|---|---|
| `tableView.ts` | Pure, generic over the row type `T`. Types `TableSort`, `TableSortOption<T>`, `TableFilterDef<T>`, `TableFilterOption`, `TableViewConfig<T>`, `TableViewState`. Functions `applyTableView`, `filterOptions`, `isTableViewFiltered`, `tableViewKey`, `ariaSortValue`. No React, no DOM. |
| `useTableView.ts` | `useTableView(rows, config)`: holds the `TableViewState` in component state; returns the filtered and sorted rows (memoised), the options per filter, `isFiltered`, `viewKey` and the setters `setSort`, `setFilter`, `setSearch`, `clearFilters`. |
| `TableViewBar.tsx` | The one toolbar every adopting table renders: search field, one `<select>` per filter, a "Sort by" `<select>` with a direction button, a "Clear filters" button and the result count. Presentational: it gets the hook's result and the config. |

The kit knows nothing about episodes, detectors, channels or sensors. A table adopts it by writing a config
(sort options, filter definitions, a search-text function) next to its own feature code and rendering the bar
above its rows. The filtered rows go to whatever renders them: a card list (episodes), `paginateItems`, or
`DataTable`.

Rules of the pure module (the contract the tests pin):

- **Filters** are AND across filter keys; one selected value per filter (`""`/absent = all). **Search** is
  case-insensitive; the text is trimmed and split on whitespace; every term must occur in the row's search text.
- **Sort** `null` returns the rows in input order. Otherwise by the option's value: numbers numerically, strings
  with `localeCompare` (`numeric: true`, `sensitivity: "base"`). A `null` value sorts **last in both directions**.
  Equal values keep input order (stable). The input array is never mutated.
- **Options** of a filter are the distinct values of the rows passed in, each with its row count over **all**
  rows (not narrowed by the other filters), ordered by the definition's comparator or by label. A definition may
  give `fixedOptions` (a closed set that is always listed, in the given order, count 0 allowed). A selected value
  that no longer occurs in the rows stays listed with count 0, so an empty result explains itself.
- `clearFilters` resets the filters and the search and **keeps the sort**. `isFiltered` is true when a filter or
  a non-blank search is set; a sort alone does not count.
- `viewKey` is a string that changes whenever sort, a filter or the search changes; a consumer puts it in the
  dependency list of its page reset.

Alternatives rejected:

- *TanStack Table's sorting/filtering row models inside `DataTable`.* It serves only tables that render through
  `DataTable`; the episodes list is cards and cannot use it. Two mechanisms would then exist, against the
  unified-UI rule.
- *Multi-select filters (chips or checkbox menus).* Friendlier for "A or B", but needs a custom popover with
  focus management; a native `<select>` is keyboard-accessible for free and matches the Period control. One value
  per filter covers the stated use; the state type keeps one string per key, and widening it later is a change
  inside the kit.
- *Faceted counts (each option's count under the other active filters).* More informative, more code and more
  ways to be wrong; not needed for ≤ 600 rows.

**`aria-sort`.** It is valid only on a column or row header. The episodes list has none, so its sort control is a
labelled `<select>` plus a direction button whose accessible name states the current direction; that is the
correct pattern for a list. For real tables the kit exports `ariaSortValue(sort, key)` (`"ascending"`,
`"descending"`, `"none"`), tested now, to be put on `<th>` when `DataTable` adopts the kit. Wiring `DataTable`,
`AnomalyTable`, `GroupedAnomalies` or `ReadingsTable` is **not** in this plan (§6).

### D3. Sort keys; the default stays the server's order

Sort options of the episodes list, with the direction first applied when the key is chosen:

| Key | Value | First direction | Null rule |
|---|---|---|---|
| start | `start_ts` as epoch milliseconds | newest first | — |
| duration | `duration_seconds` | longest first | unknown duration last |
| peak | `peak_score`; `null` for a record-backed episode (`hasNoSamples`) | highest first | placeholder 0 never ranks as a real score |
| severity | rank from `SEVERITY_ORDER` (`web/lib/severity.ts:17-24`); `null` for a string not in it | most severe first | unknown last |
| detector | raw `detector` string | A→Z | — |
| channel | raw `channel` string | A→Z | — |

**Default: no sort — the order the server sent, shown in the control as "Default order".** The brief's "default
as today" and "start time" disagree (§2). Keeping the server order changes nothing for operators on a live page
and keeps the capped-list wording true ("top 200 by peak score").

| Option | For | Against |
|---|---|---|
| **Default = server order (chosen)** | Nothing changes in production until the operator picks a sort | A seventh entry "Default order" in the sort control; the default is not one of the six keys |
| Default = start, newest first | Simple to explain; probably what an operator expects | Changes the order every user sees today; reading, drift and site-detector episodes interleave for the first time |

Switching later is one line in the episodes config (open point 1).

### D4. Filters

| Filter | Options | Label |
|---|---|---|
| detector | derived from the loaded episodes | `detectorLabel` (`lib/episodeOverview.ts:253-255`): `_` → space |
| severity | derived; ordered most severe first by `SEVERITY_ORDER`, unknown strings last | the value with a capital first letter |
| channel | derived | `formatChannel` (`lib/formatEpisode.ts:104-106`) |
| verdict | fixed: real, false, unclear, not reviewed | "Real", "False", "Unclear", "Not reviewed" — the words of the review-status bar (`ReviewStatusBar.tsx:19-24`) |

The verdict set is fixed because it is a closed vocabulary of the product (ADR-077 D3/D4), not a list of sensors
or detectors; `confirmed_anomaly` → real, `false_positive` → false, `unclear` → unclear, `null` or a missing key
→ not reviewed. No detector id, channel name or sensor name appears in the config or in the kit; a new detector
or channel shows up as an option with no frontend change.

### D5. State lives in the component, not in the URL

The list keeps no table setting in the URL today (§2), so sort, filters and search are component state inside
`useTableView`, like `pageIndex`.

Consequences, accepted: a reload returns to the default; and because `AnomaliesView` unmounts `EpisodeTable` when
the operator switches Graphical ↔ Table view or Episodes ↔ Samples/Grouped (`AnomaliesView.tsx:190-335`), the
settings are lost on such a switch, exactly as the page number is today. Keeping them would mean lifting state
into `AnomaliesView` (over its size limit) or into the URL. `TableViewState` is a plain serialisable object, so a
URL-backed variant of the hook can be added later without touching the bar or the pure module (open point 2).

### D6. The search reads the headline and the texts visible on the row

The brief asks for a text search on `headline`. The headline is not rendered on most rows (§2), so a search that
reads only it would match or miss on words the operator cannot see. The search text of an episode is therefore:
`headline`, the channel label, the detector label and `likely_cause_label` (the explanation line), joined.
Cost: a term can match through the headline alone (for example a bound value quoted there) with nothing visible
on the collapsed row explaining the match. Accepted; the alternative is in open point 3.

### D7. Layout and states in `EpisodeTable`

- Order inside the card: the toolbar, then the existing count line with the export button, then the rows, the
  pager, the drift-info section. The toolbar is shown whenever at least one episode is loaded; the loading, error,
  fallback and "No anomaly episodes in this window." states are unchanged and show no toolbar.
- **The existing count line keeps its text byte for byte** (`:181-197`; e2e specs assert it) and keeps counting
  the loaded episodes. The filtered count is the toolbar's own: "*m* of *n* episodes", in a `role="status"`
  element, shown only while a filter or search is active.
- **Filtered to nothing:** the toolbar stays, the rows are replaced by "No episodes match the filters." with a
  "Clear filters" button (`data-testid="episode-filter-empty"`); the drift-info section stays.
- **Page reset:** `viewKey` joins `windowStart`, `windowEnd`, `threshold` in the reset effect (`:129-131`);
  the pager's total is the filtered count.
- **Refetch:** the filters persist across a window or threshold change (the options are re-derived; a selected
  value that vanished stays listed with count 0, D2).
- An expanded `<details>` stays expanded when its row survives a re-sort or filter (React keeps the keyed
  element); it collapses when it leaves the page. Not treated specially.
- To stay under 300 lines, the `<details>` card (`:210-256`) moves unchanged into its own component
  `EpisodeRow.tsx`; the episodes config lives in `lib/episodeTableView.ts`. `AnomaliesView.tsx` is not edited.

### D8. CSV export: the filtered rows, in the shown order, all pages; three columns appended

The export button exports what the list shows across **all** pages: the filtered rows in the current sort order,
not only the current page. With no filter and the default order the file is the same as today, plus the columns
below.

`detector`, `severity` and `verdict` are appended **after** `headline`. Reason: once the operator can filter by
them, a file that cannot show why a row is in it is half a record. Existing columns keep their names and
positions, so a reader by position or by name is unaffected; a reader that checks the exact header row is not
(none is known). `verdict` is written as the API value (`confirmed_anomaly`, `false_positive`, `unclear`) or
empty. The file name stays `anomaly-episodes`. If Eugene wants the export untouched, the three columns are
dropped and nothing else changes (open point 4).

### D9. Design, themes, accessibility

- Only existing tokens and primitives: the `<select>` classes of `DateRangeControls.tsx:24-25`, `Button`
  (`secondary`/`ghost`, `sm`), `text-text-muted`, `border-border-strong`, `bg-bg-elevated`,
  `focus-visible:outline-focus-ring`. They resolve per theme in `globals.css`, so light and dark follow with no
  per-theme code. A new Tailwind utility would need its token in `globals.css` in the same task
  (lessons.md line 22); none is expected. `web/test/tokenAdoption.test.ts` guards raw colours.
- Every control has an accessible name (a visible `<label>` or `aria-label`): "Search episodes", "Detector",
  "Severity", "Channel", "Verdict", "Sort by", and the direction button ("Sort direction: descending. Switch to
  ascending"). The bar is a `role="group"` named "Sort and filter episodes". All controls are native elements,
  reachable by Tab and operable by keyboard. The direction button is disabled while the order is "Default order".
- The bar wraps (`flex-wrap`) on narrow screens; no horizontal scroll.

## 4. Consequences

- Three new files in `web/components/ui/` and one export line each in `index.ts`; two new files and one extracted
  component under `web/features/anomalies/`; no backend, OpenAPI or migration change; no new dependency.
- The kit exists with one consumer. Until a second table adopts it, "shared" is a promise, not a fact; the
  follow-ups are listed in §6.
- The CSV gains three trailing columns and follows the filter and sort.
- The e2e specs that read the list (`anomaly-episodes`, `anomaly-explanation`, `anomalies-setpoint`) keep passing
  unchanged by design: default order, same count line, same test ids. TSF-5 proves it and adds the new scenarios.

## 5. Not read, not run

- No command, test, build or `git fetch` was run (no shell). Line numbers are of the main checkout on 2026-12-16.
- `ReadingsTable` was not read (it renders through `DataTable`, which was). `web/app/globals.css` was not read;
  the token names in D9 are taken from classes already used in `Button.tsx` and `DateRangeControls.tsx`.
- Whether `@testing-library/user-event` is installed was not checked; the tasks allow `fireEvent`.
- Whether Playwright browsers are installed on the worker's machine is unknown; the CI job of `web-ci.yml` is the
  gate for TSF-5 either way.
- Sorting ≤ 600 rows on each state change was not measured; it is far below any budget of `perf.spec.ts`, which
  TSF-5 runs.

## 6. Not planned (follow-ups, each needs its own task)

- `DataTable` adoption: clickable `<th>` with `aria-sort` from `ariaSortValue`, and the bar above `AnomalyTable`,
  `ReadingsTable`, the Operator Feedback queue, Drift Watch and Coverage tables.
- Multi-value filters, faceted counts, a URL-backed hook.
- Server-side filtering beyond the 200-per-source cap.

## 7. Open points for Eugene

All four decided by Eugene on 2026-12-16 14:04 ("1. Ok 2. Fine 3. Ok 4 also fine").

1. **Default order (D3).** Kept as today (server order: reading episodes by peak score, then drift, then
   site-detector). Say so if "start time, newest first" should be the default instead; it is a one-line change.
   **Decided (Eugene, 2026-12-16, "Ok"): the default order stays the server order.**
2. **Settings are lost on a view switch and on reload (D5).** Same as the page number today. Keeping them needs
   URL parameters; not planned.
   **Decided (Eugene, 2026-12-16, "Fine"): the state stays in the component, not in the URL.**
3. **Search scope (D6).** Headline plus the visible labels. The strict reading of the brief (headline only) is a
   one-line change in the episodes config.
   **Decided (Eugene, 2026-12-16, "Ok"): the search reads the headline plus the visible labels.**
4. **CSV columns (D8).** `detector`, `severity`, `verdict` appended. Drop them if the export must stay as is.
   **Decided (Eugene, 2026-12-16, "also fine"): the three CSV columns are kept.**

### 7.1 Review notes applied (2026-12-16, task TSF-6)

Source: `docs/review/claude-project-thread-gqnydf.md` (code-reviewer, PASS WITH NOTES). Eugene asked for every note
to be applied in the same pull request. No decision of §3 is reversed, so there is no ADR-088; the points below
sharpen D2, D7 and D9 and are binding for TSF-6.

| Note | Applied as | Refines |
|---|---|---|
| N3 | `isTableViewFiltered(state, config)` and `tableViewKey(state, config)` take the config and use the same rule as `applyTableView`: a filter key with no definition is ignored; the search counts only when `config.searchText` is set; a sort whose key has no sort option counts as no sort. `setFilter` stays as it is. | D2 contract |
| N4 | While the sort is `null` the disabled direction button is named "Sort direction: none" and its visible text names no direction (glyph `↕` and the word "Direction"). The two named states for a set sort are unchanged. | D9 |
| N5 | `TableViewBar` gets an optional prop `hideClear` (default `false`). `EpisodeTable` passes `hideClear={view.rows.length === 0}`, so in the filtered-empty state only the empty state's "Clear filters" exists. | D7 (the toolbar stays; its clear button does not) |
| N6 | The filtered-empty branch sits inside the same `RefetchingBlock` as the rows and the pager. | D7 |
| N7 | The page index is derived during render from a reset key (window start, window end, threshold, `viewKey`); the reset `useEffect` is removed, so no frame shows the old page of a new list. Window and threshold changes still return to page 1. | D7 |
| T1 | The e2e sort test uses its own payload of three episodes whose server order differs from both start orders, and checks the full order at every step. | §4 |

**N3 — why the config goes to the helpers, not a guard in `setFilter`.** The rule then lives in the pure module,
next to `applyTableView`, and holds for any source of a `TableViewState`, including the URL-backed hook of §6,
which would parse arbitrary query keys. A guard in `setFilter` would protect only the hook. Cost: both exported
helpers change their signature; the only callers are `useTableView.ts` and the tests (`web/components/ui/index.ts`
re-exports the names and needs no edit).

**N5 — why a prop and not a rule inside the bar.** The bar cannot know whether its adopter renders a filtered-empty
state with its own clear control; an adopter without one must keep the toolbar's button. The adopter decides.

**Not applied by design** (for the pull-request body; Eugene decides):

- **N1** — the table state is not in the URL. D5 and open point 2 above; it deviates from `web/AGENTS.md` "URL is the
  state", so Eugene accepts it explicitly or asks for the URL-backed hook.
- **N2** — this ADR stays **Proposed** until Eugene answers open points 1–4. D8 (three CSV columns) changes an
  external output.
- **N8** — CSV formula injection in `web/lib/exportCsv.ts:3-10` (cells starting with `=`, `+`, `-`, `@` are not
  neutralised). Pre-existing and outside this change. Follow-up: a separate task for `web/lib/exportCsv.ts`
  (frontend-engineer). It is not entered in `docs/BACKLOG.md`: that file is a top-level `docs/*.md` file owned by
  backend-engineer, and the architect owns no backlog file. The orchestrator adds it there or asks Eugene.
- **T3** — `EpisodeRow` has no direct test; covered through `EpisodeTable.test.tsx`, optional by TSF-4.

## 8. Task plan (one stack, one pull request)

| Id | Owner | What | Base |
|---|---|---|---|
| TSF-1 | frontend-engineer | `tableView.ts` (pure) and `useTableView.ts` with vitest | origin/main |
| TSF-2 | frontend-engineer | `TableViewBar.tsx` with vitest; `index.ts` exports | agent/TSF-1 |
| TSF-3 | frontend-engineer | Episodes config `lib/episodeTableView.ts` with vitest | agent/TSF-2 |
| TSF-4 | frontend-engineer | Wire into `EpisodeTable` (extract `EpisodeRow`), page reset, filtered-empty state, CSV; vitest | agent/TSF-3 |
| TSF-5 | frontend-engineer | e2e scenarios in `anomaly-episodes.spec.ts`; the affected specs still pass | agent/TSF-4 |
| TSF-6 | frontend-engineer | Review notes N3–N7 and T1 (§7.1) | claude/project-thread-gqnydf (local) |

**TSF-6 base.** The local branch `claude/project-thread-gqnydf`, as ADR-083 D1 chose for EV-14. `dispatch.sh` takes a
task's `base_ref` as given (`scripts/agents/dispatch.sh:96-106`), fetches only refs that start with `origin/`
(`:244-246`) and creates `agent/TSF-6` from it (`:250`). The dependency check is
`git merge-base --is-ancestor agent/TSF-5 claude/project-thread-gqnydf` (`:143`); `.git/logs/HEAD` (read 2026-12-16)
shows `merge agent/TSF-5` (`4b83c8a`) and then `merge origin/main` (`cfa2e65`) on that branch, and the local branch and
`origin/claude/project-thread-gqnydf` both stand at `cfa2e65`. The local branch is chosen over the `origin/` ref
because it carries the plan commit of TSF-6 before any push. The orchestrator merges `agent/TSF-6` into it only after
the verifier PASS (lessons, T3).

Linear on purpose: the pull request is the head of the stack (agent/TSF-5). The orchestrator merges nothing into
a base before that task's verifier PASS (lessons.md, T3). Nothing here adds a background job, a writer or a
replica; the single-replica constraint is not touched.
