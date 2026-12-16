# ADR-091: Drift Watch "Episodes to review" opens on "ongoing"

- Status: Accepted (2026-12-16; Eugene chose the default)
- Date: 2026-12-16
- Deciders: Eugene (default `ongoing`, deep link to a closed episode must still show it); architect (how)
- Amends: ADR-088 D6 (default `all` → `ongoing`) and answers ADR-088 §4 open point 1
- Task: DW-5 (frontend-engineer) in `.agents/tasks.json`, stacked on `agent/DW-4`

## 1. Context

ADR-088 D6 set the episode filter `driftShow` to default `all`, against the mockup's `ongoing`, and listed it
as open point 1. Eugene's answer (2026-12-16): the table opens on `ongoing` when the URL has no `driftShow`
key; `all` stays one click away; the URL stays the state; a deep link to a closed (ended) episode still opens
it and its row is not hidden by the default.

Read in the main checkout (DW-4 tree), 2026-12-16:
- `hooks/useDriftEpisodeFilters.ts:18` `withDefault("all")`; `:25` `setShow` drops the key for `all`; `:27`
  `reset` drops both keys.
- `lib/driftEpisodeFilter.ts:21-36` `filterAndSortEpisodes(episodes, { show, inputId })`: `show === "ongoing"`
  keeps only `ep.ongoing`.
- `components/DriftEpisodesCard.tsx:49-55` filters the rows; `:36` already receives `linkedKey` (episodeKey of
  the open / linked episode, from `hooks/useDriftPanelTarget.ts:96-99`); `:81-89` the filter-empty state with
  `filter-reset`.
- `components/DriftEpisodeFilters.tsx:13-16` buttons Ongoing / All (no change needed).
- `hooks/useDriftPanelTarget.ts:57-65` matches the link against the full page list (`episodes`, not the
  filtered rows), so the panel opens on a closed episode whatever the filter; only the row would vanish.

## 2. Decisions

**D1. Default `ongoing`; the non-default value is written.** `driftShow` parses with default `ongoing`.
Choosing Ongoing removes the key; choosing All writes `driftShow=all`. A URL with no key opens on ongoing; a
copied URL with `driftShow=all` reopens on all. "All" stays the button next to "Ongoing".

**D2. The linked episode is exempt from the show filter.** `filterAndSortEpisodes` takes the linked key
(`DriftEpisodeFilter.linkedKey: string | null`); an episode whose
`episodeKey(input_id, direction, first_detected_ts)` equals it passes the show filter even when it is not
ongoing. The input filter still applies to it (an explicit user choice; the deep link never writes
`driftInput`). The card passes its existing `linkedKey` prop. The row keeps `data-linked="true"`, so a band
jump (`focusEpisodeRow`, ADR-088 D8) still finds it.

| Option | For | Against |
|---|---|---|
| **Exempt the linked row from the show filter (chosen)** | The open episode is always in the table; no URL write; works for a row click and a deep link alike; one pure-function change, unit-testable | While the panel is open, the table holds one ended row under "Ongoing"; it leaves when the panel closes |
| Effective default `all` whenever the URL names an episode | No exemption rule | Closing the panel flips the whole table to ongoing; the default depends on another key |
| Write `driftShow=all` when a deep link arrives | Table and URL agree | Writes the URL on read (rejected for the same reason as ADR-089 D3); rewrites a link the user copied |

**D3. Reset shows everything; the no-ongoing case says so.** With default `ongoing`, clearing both keys would
leave the operator on the same empty view. `reset()` therefore writes `driftShow=all` and removes
`driftInput`. When the filtered list is empty with only the default filter (`show === "ongoing"`, no
`driftInput`) the card says `No ongoing episodes.` and the button (same `data-testid="filter-reset"`) reads
`Show all episodes`; with any other filter the text stays `No episodes match the filter.` / `Reset filters`.
The empty list case (`episodes-empty-state`) is unchanged.

## 3. Consequences

- An ended episode without a label (still needing review) is no longer in the first view; the "need review"
  tile (ADR-088 D5, computed from the full list) still counts it, and All is one click away. This is the
  trade-off ADR-088 D6 named; Eugene accepted it.
- Tiles, panel, deep-link lookup, charts and API are unchanged. No backend change; single replica untouched.
- A deep link to an episode outside the newest 50 opens the panel through the lookup and has no row, as before.

## 4. Not run

No command was run (the architect has no shell). The number 090 is free in the main checkout
(`docs/architecture/` holds up to ADR-089; no `ADR-09x` string anywhere in the working tree), but
**the remote branches were not listed** (`git ls-tree` is not available to the architect). The orchestrator
checks before committing: `for b in $(git branch -r --format='%(refname:short)'); do git ls-tree -r --name-only "$b" -- docs/architecture/ | grep -q 'ADR-091' && echo "$b"; done`
must print nothing; if it prints a branch, renumber this file and the references in DW-5 and ADR-088.
