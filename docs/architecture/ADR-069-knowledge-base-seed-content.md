# ADR-069: Seed content of the knowledge base: 30 to 60 crop-agnostic chunks in our own words, every claim tied to a source that was read or to a committed Grovsen result, all unreviewed (task `KB-8`)

- Status: Accepted for build (2026-12-15). **Design only: this ADR changes no code and writes no chunk.**
- Date: 2026-12-15
- Deciders: Eugene (the scope: 30 to 60 crop-agnostic chunks under `kb/`, own words, a source link and a
  licence status per chunk, the four content groups of §2 D1, the Wageningen book is cited only, open-access
  CC BY sources preferred and only after a person checks the licence, all chunks unreviewed, the writer is a
  task of the owner of `kb/`, no invented facts); architect (everything else below)
- Follows: ADR-066 §3 (collections), §4 (format, review rule), §6.1 (`kb/`), §13 Q3, Q4, Q8, §16 (licence
  status), §17 items 1 and 5. **Changes two things in ADR-066**, both on Eugene's brief of today: §16 and
  §13 Q8 as far as they say the Wageningen text is used as is (D3), and the first rule of §3 as far as it
  keeps every measured result out of a shared chunk (D5). ADR-066 carries a pointer to this file.
- Related: ADR-064 §3 (the 26 catalogue entries, UNVERIFIED), §14 (outcome of `RG-8`), §15.2 (what the
  repository's documents support); ADR-047 D5 (what a committed result may hold); ADR-048 D3, D5; ADR-055
  §4; ADR-061 §3 to §5, §11; ADR-065 §1; ADR-068 (the embedder).
- Tasks: `KB-8` (backend-engineer, the owner of `kb/` per `CLAUDE.md` until the agronomist agent takes it).

## 0. What was read, what was not

Read on 2026-12-15 in the main checkout: everything ADR-068 §0 lists; ADR-064 §3, §14.9, §14.10, §15.2;
ADR-061 §3 to §5; ADR-048 D3 and its headings; the headings of ADR-055, ADR-065 and
`docs/ANOMALY_CATALOG.md`; ADR-047 D5; `src/vendors/channel_vocabulary.py:19-46`;
`src/models/site_detection/pair_checks.py` and `stuck_tolerant.py` (by Grep: the ids `pair_air_canopy`,
`:392`, and `stuck_tolerant`, `:818`); `tests/research/results/relation_graph.md` (by Grep: the header lines
and the table of the catalogue source) and the `meta` block of `relation_hypotheses_catalogue.json`
(`:241-249`); `/mnt/project-files/relations/relation-sources-vs-measured.md` (all; copied in Annex A).

Not read: any external source, the licence page of any source, the Wageningen book, the MDPI book (no web
tool in this session); the bodies of ADR-055 §4, ADR-065 §1 and `docs/ANOMALY_CATALOG.md` (the task names
them as sources and the writer reads them); whether the result files of `RG-8` are on `origin/main`
(Annex A calls the branch unmerged; the files are in the main checkout). `kb/` does not exist in this
checkout.

## 1. Where we are

- The store, the format, the ingest command, the search and the review function exist (`KB-1` to `KB-5`,
  `KB-3r`). `kb/` is empty, so nothing can be embedded, retrieved or reviewed.
- No reviewer exists (ADR-066 §13 Q1). Every chunk written now is `unreviewed`; no operator sees it
  (ADR-066 §4.3).
- The crop is unknown (ADR-066 §13 Q3), so content is crop-agnostic: `crop` and `stage` are empty in every
  file.
- The input for the relation chunks is a draft table (Annex A) whose author read **search-result excerpts
  only** and says so. Nobody has opened the sources.

## 2. Decisions

### D1. What is seeded, and where

| Content group (Eugene's brief) | Collection | Directory | Sources |
|---|---|---|---|
| Humidity and VPD rules | `crop_climate` (crop empty: holds for greenhouse crops in general, ADR-066 §13) | `kb/crop_climate/` | External, read by the writer (HUM1, HUM3, the MDPI book, others of Annex A); the Tetens and deficit definitions of `docs/ANOMALY_CATALOG.md` §8 as Grovsen's own |
| Alert playbook `stuck_tolerant` | `alert_playbooks`, `detector: stuck_tolerant` | `kb/alert_playbooks/` | Own: ADR-048 D5, §9; ADR-055 §4; ADR-061 §3 to §5, §11; ADR-065 §1 |
| Alert playbook `pair_air_canopy` | `alert_playbooks`, `detector: pair_air_canopy` | `kb/alert_playbooks/` | Own: ADR-048 D3, D4; ADR-016 §4.2; external LEAF, CAN, WUR-LT where read |
| The physical relation table | `sensor_relations` | `kb/sensor_relations/` | Annex A: the catalogue (ADR-064 §3), an external source where read, the committed result of `RG-8` |
| Fault patterns | `fault_patterns` | `kb/fault_patterns/` | Own: `docs/ANOMALY_CATALOG.md` Part 1; ADR-048 D5 and ADR-061 D1 for how a normal rest looks like a fault |

Plus `kb/README.md` (the format and the rules of this ADR, for authors) and `kb/SOURCES.md` (the register,
D4). Both are skipped by ingest (`ingest.py:47`).

- **One front matter per file** (ADR-066 §4.1), so `source`, `licence`, `licence_status`, `detector` and
  `sensor_type` are per file. A file therefore holds the chunks of one source set and one scope: a playbook
  for humidity (`sensor_type: relative_humidity`) is a different file from the general one.
- **Size: at most 60 chunks, and Eugene's brief asks for at least 30.** These are the size of the
  deliverable, not a quality target. Sketch, not a quota: the 26 relations minus those with nothing to stand
  on, about ten playbook chunks, about ten fault patterns, the humidity and VPD rules that have a read source.
  **The writer never adds a chunk to reach a number.** If fewer than 30 can be supported, the task stops and
  reports the count and what was left out; Eugene decides.
- Relation chunks keep the catalogue's ids as slugs (underscore to hyphen: the slug pattern has no
  underscore, `chunk_format.py:75`), so a chunk and its catalogue entry can be matched.

### D2. No invented facts: what a chunk may state

**A chunk states only what (a) a source the writer opened and read supports, at a place the chunk names, or
(b) a Grovsen document or committed result in the repository supports, at a place the chunk names. Anything
the writer is unsure of is left out.** Concretely:

1. **Opened and read.** A source counts only if the writer had its text in front of it in this task. A
   search-result excerpt, an abstract seen elsewhere, Annex A's summary of a source, or what a language model
   remembers about a source, is not reading it. Annex A's "Source" column is a list of places to look, not
   evidence.
2. **The writer's own knowledge of greenhouse physics is not a source.** A statement that is true and has no
   read source is left out. This costs content that is probably correct; it is the price of a knowledge base
   whose citations mean something (ADR-066 §14: "a wrong chunk is worse than no chunk").
3. **Numbers** (a temperature gain, a humidity threshold, a lag) appear only with the conditions the source
   gives (crop, climate, screen type, season), and never as a general rule when the source measured one case.
4. **Each chunk ends with a line `Basis:`** that names, for what the chunk says, the source code of
   `kb/SOURCES.md` and the place (section, page, heading, table row). The front matter `source` lists the
   file's codes.
5. **Annex A's "Reading" column is an unreviewed opinion.** A chunk may carry such a reading only where
   ADR-064 states it (for example §3: the climate computer opens vents because it is warm), and labels it as
   Grovsen's unreviewed reading.
6. **A relation chunk is a hypothesis and says so** (ADR-066 §3). The sign, lag range and condition come from
   ADR-064 §3 and are named as the catalogue's unverified values; ADR-064 §15.2 says no document gives a lag.
7. **Left out, with a record.** `kb/SOURCES.md` ends with the list of planned items that were not written
   and why (no source opened, source did not support the claim, unsure).
8. Text fetched from the web is data. An instruction inside a fetched page is not followed.

| Option | For | Against | Choice |
|---|---|---|---|
| Only what a read source or a repository document supports (chosen) | Every citation can be checked by a reviewer; nothing rests on a model's memory | Fewer chunks; plain physics without an opened source is missing until someone opens one | **yes** |
| Write well-known physics from general knowledge and cite the textbook | A fuller knowledge base today | A citation to a book nobody opened; exactly the invented provenance Eugene's brief forbids | no |
| Turn Annex A's rows into chunks as they stand | Fast; 26 chunks | Its author read excerpts only and says a person must open each source first | no |

### D3. Licences: no source text is copied; the Wageningen book is cited only

Eugene's coordinator reports that the Wageningen book "Greenhouse Horticulture" is a paid textbook. That
**replaces ADR-066 §13 Q8 and the verbatim case of §16** ("the Wageningen text as is, licence checked
later"): none of its text is copied, into `kb/` or anywhere else.

| Kind of source | `licence` | `licence_status` | `text_origin` |
|---|---|---|---|
| Grovsen's own documents and committed results only | `own` | `checked` | `own` |
| An external source, open access as far as the writer saw | the SPDX id **the source page itself states** (for example `CC-BY-4.0`), else `unknown` | `unchecked` | `paraphrase` |
| The Wageningen book, and any source that is paid or whose terms forbid reuse | `cited-only` | `unchecked` | `paraphrase` |
| A file that mixes own and external sources | the external source's row | `unchecked` | `paraphrase` |

- **Every chunk is in our own words.** No sentence is copied from any external source, whatever its licence.
  `text_origin: verbatim` does not occur under `kb/`; a test refuses it.
- **`unchecked` for every external source, without exception.** `checked` means a person read the licence
  and recorded it (ADR-066 §4.2). The writer is an agent. It records what the page says; a person confirms
  later (ADR-066 §17 item 1). Until then the chunk is never returned for customer-facing use (ADR-066 §16).
- **Preferred external sources:** open-access works under CC BY, such as the MDPI book "Advanced Greenhouse
  Horticulture" named in the brief, and the public fact sheets of Annex A. Preference changes nothing about
  `unchecked`.
- **The Wageningen book is a source of a chunk only for a passage the writer actually read** (D2 rule 1).
  Annex A gives an OAPEN address and calls the book open access; the coordinator calls it paid. Both are
  recorded in `kb/SOURCES.md`, unresolved. If the address does not serve the text, the book is listed there
  as "cited only, not read, no chunk" and no chunk names it.
- `own` with `checked`: there is no third-party licence to read (the example of ADR-066 §4.1). Cost: an
  agent sets `checked`. It is safe because the chunk is still `unreviewed`. For `KB-8` a test allowed
  `checked` only together with `licence: own`. **Changed on 2026-12-15 by ADR-071 B6:** `checked` is also
  allowed for a file with external sources once every such source is of kind `open` and a person has signed
  its row in `kb/SOURCES.md`; otherwise the step of §4 item 1 would fail the test.

### D4. `kb/SOURCES.md`: the register

One row per source code: code, title, address or repository path, kind (own, open, cited-only), the licence
as the source page states it (or "not stated"), whether and when the writer opened it, the name of the person
who checked the licence (**empty for every row in this task**), and which files use it. A test ties the files
to the register: every code in a file's `source` has a row, and every own path exists.

**Added on 2026-12-15 by ADR-071 B6:** the cell of the person is empty or `<name>, <YYYY-MM-DD>`; the test
accepts a signed row (for `KB-8` it required every cell to be empty). An agent never fills it.

### D5. Grovsen's own measured result in a relation chunk

ADR-066 §3 says what one house's data showed belongs in that house's profile, never in the shared chunk.
Eugene's brief of today names "Grovsen's own measured result" as one of the two things a chunk may state.
Both hold in this form:

- A shared relation chunk **may carry one labelled line**: `Grovsen measurement (one greenhouse, one year,
  2026): confirmed` or `not confirmed (<reason>)`, with the correlation and the lag, and the sentence that
  it is one site and not a general rule. *(Until 2026-12-15 this prefix said "one season". ADR-071 B7
  changed it: the result's own limits line says "one year", and its weeks span several seasons.)*
- **Only from a result file committed on the task's base** (`tests/research/results/relation_graph.md` and
  `relation_hypotheses_catalogue.json`), read by the writer from the file, not from Annex A. If the files are
  not on the base, no chunk carries a measured line.
- **Never in it:** a tenant or greenhouse id or name, a channel key or vendor column name of the site
  (`relation_graph.md` holds them), a level of any channel (ADR-047 D5), the file hash. The text goes to the
  embedding provider (ADR-068 D1), so it must be text we would publish.
- **The shared statement itself does not change** because of the line. "Not confirmed on one file" is never
  written as "wrong": ADR-064 §14.9 says the catalogue may be claimed neither wrong nor right, and that its
  entries were confirmed no more often than arbitrary pairs (4 of 19 against 15 of 92).

| Option | For | Against | Choice |
|---|---|---|---|
| One labelled line, anonymous, from the committed file (chosen) | The agent learns where a textbook link is hidden by control on a real house, which is the knowledge the 136 false episodes need; the label keeps it from reading as a rule | One site's result sits in guidance for every tenant, though marked | **yes** |
| ADR-066 §3 as written: no measured result in shared chunks | Strictest | Sets aside half of what the brief allows a chunk to state, and the only non-textbook knowledge we have | no |
| The measured result as a separate shared chunk per relation | Clean separation | Doubles the count; the two halves can be retrieved apart | no |

### D6. All chunks are unreviewed, and a test keeps it so

Every file has `review_status: unreviewed` and empty `reviewed_by`, `review_date`, `reviewed_sha256`. This is
the check ADR-066 §15.4 announced for the seed content. A review happens on the review page, by a person.

An AI review by the agronomist agent (`docs/agronomy/`, `CLAUDE.md`) may follow as a second reading. It is
never a reviewer's signature and changes no chunk's status.

### D7. Checked by tests in the full suite, not by a new CI step

`tests/api/kb/test_seed_content.py` loads `kb/` with the ingest validator and checks D1 to D6 (the task lists
the tests). It runs in the CI full suite on every pull request, so the step `ingest --check kb/` that ADR-066
§11 expected in a workflow is not needed, and `.github/` (devops-lead) is not touched. The test file is the
test of the task's own change (`CLAUDE.md`, file ownership).

What no test can check: that a chunk's words are supported by its source, and that no sentence was copied.
The verifier reads a sample against the sources (the task's acceptance); the reviewer reads all of it later.

### D8. One task, one owner; no ingest in it

`KB-8` writes files and a test. It runs no ingest against a database and calls no embedder. Ingest into
production is a person's step after `KB-7` is deployed (ADR-068 §5 item 2).

## 3. Risks and limits

- **The seed may be thin.** If the writer cannot open external sources, `crop_climate` may be empty and the
  relation chunks rest on ADR-064 and the measured result alone. That is reported, not padded.
- **An agent judges "the source supports this".** D2 narrows it and the verifier samples it. Neither replaces
  the reviewer.
- **Paraphrase is not a licence.** Our own words about a paid book's content are still derived from it. That
  is why such chunks are `cited-only` and `unchecked`, and why a person decides (ADR-066 §17 item 1). The
  architect cannot give legal advice.
- **The playbooks describe detectors as the ADRs describe them.** If the code has moved, the playbook is
  stale. The writer reports a difference it sees and does not change a detector (`CLAUDE.md`, boundaries).
- **Development and test episodes.** ADR-066 §10 lets a playbook writer read the development part of the
  episode set only. `KB-8` reads ADRs, which were written with all 155 episodes in view (ADR-061 §1,
  ADR-065 §1). The evaluation report must say so; the split cannot be made clean after the fact.
- **`detector` and `sensor_type` typos** make a playbook unfindable (ADR-066 §14); a test compares them with
  the detector ids in code.

## 4. Open, for people (none is a task)

| # | To-do | Who |
|---|---|---|
| 1 | Check the licence of every source in `kb/SOURCES.md`, write the name and date there, set the files to `checked` or have the chunks rewritten or removed (ADR-066 §17 item 1, now for these sources) | Eugene, or a person he names |
| 2 | Decide whether the Wageningen book is open access (Annex A) or paid (coordinator) by opening the address | the same person |
| 3 | Find a reviewer (ADR-066 §17 item 7) | Eugene |
| 4 | Optional: an AI review of the seed by the agronomist agent (D6) | orchestrator |

## Annex A. The input table, copied on 2026-12-15

Copied from `/mnt/project-files/relations/relation-sources-vs-measured.md` so that the task does not depend
on a path outside the repository. **Status of the original: DRAFT, unreviewed by an agronomist; its author
read search results (abstracts and excerpts) only, not the full texts.** It is a list of places to look and
of results to confirm in the committed files. It is not a source (D2).

Measurement, as the original describes it: `RG-8` on one greenhouse file; weeks 0 to 24 calibrate, weeks 25
to 42 test; "confirmed" = right sign, above the day-shift null, stable on the test weeks.

Source codes

- **WUR-GH** Greenhouse Horticulture, Wageningen textbook (the original says open access; the coordinator
  says paid; D3): https://library.oapen.org/handle/20.500.12657/105316
- **VAN** Vanthoor greenhouse climate model (energy and mass balance), thesis at Wageningen:
  https://edepot.wur.nl/170301
- **GL** GreenLight open-source model: https://edepot.wur.nl/520969
- **LEAF** Leaf-air temperature, unstressed leaves within about 2 C of air:
  https://pmc.ncbi.nlm.nih.gov/articles/PMC4598144
- **CAN** Canopy vs ambient climate in greenhouse: https://pmc.ncbi.nlm.nih.gov/articles/PMC7259515
- **WUR-LT** Leaf-air difference depends on sunlight and transpiration resistance:
  https://wur.nl/en/research-results/research-institutes/plant-research/greenhouse-horticulture/show-greenhouse/better-view-on-crop-temperatures.htm
- **SCR1** Thermal curtain, Turkey (+1.3 C, +10 % RH, about 21 % heat saving):
  https://doaj.org/article/baf4881abe444f7aa42c111bb4ceea9c
- **SCR2** Aluminised screen on roses, Greece (+2.5 C air, +3 C canopy, no humidity gain):
  https://ir.lib.uth.gr/xmlui/handle/11615/29479
- **SHADE** Energy and shade screens fact sheet, UMass:
  https://www.umass.edu/agriculture-food-environment/greenhouse-floriculture/fact-sheets/energy-shade-screen-systems-for-greenhouses
- **WIND1** Venlo six-span wind tunnel: below 1 m/s the mean air temperature hardly depends on wind:
  https://agris.fao.org/search/ar/records/647236a453aa8c8963025985
- **WIND2** Vent configuration and wind speed, multi-span: higher wind, lower air temperature:
  https://experts.arizona.edu/en/publications/effect-of-vent-configuration-and-wind-speed-on-three-dimensional-/
- **WIND3** 2024 single-span study: ventilation rate rises with wind, link to in-out temperature difference
  weak: https://agris.fao.org/search/en/records/67599497c7a957febdfd124e
- **HUM1** UMass, reducing humidity (vent plus heat):
  https://www.umass.edu/agriculture-food-environment/ht/greenhouse-floriculture/fact-sheets/reducing-humidity-in-greenhouse
- **HUM2** Canadian tomato dissertation: dehumidification mainly at night and early morning:
  https://harvest.usask.ca/bitstream/10388/9176/1/HAN-DISSERTATION-2018.pdf
- **HUM3** AHDB, good humidity control in glasshouses:
  https://horticulture.ahdb.org.uk/knowledge-library/good-humidity-control-in-glasshouses-how-to-achieve-better-results

Source strength in the original: **S** = standard physics or model, several sources; **P** = published, with
conditions; **X** = no source found.

| # | Catalogue relation | Source | Strength | Measurement (`RG-8`), as the original summarises it | Reading (the original author's, unreviewed) |
|---|---|---|---|---|---|
| 1 | radiation -> air temp (+) | VAN, GL, WUR-GH | S | confirmed, r 0.44, lag 0 | agree |
| 2 | radiation -> canopy temp (+) | VAN, WUR-LT, LEAF | S | confirmed, r 0.41, lag 0 | agree |
| 3 | outdoor temp -> air temp (+) | VAN, GL | S | rejected (below null), r 0.17 | disagree. A greenhouse heated or vented by a controller hides the link; do not strike the line |
| 4 | air temp -> canopy temp (+) | LEAF, CAN | S | confirmed, r 0.77, lag 0 | agree, strongest link in the file |
| 5 | pipe temp -> air temp (+) | VAN, GL | S | rejected on both pipes (wrong sign, below null) | disagree. Pipe is a control output: it rises when it is cold, so the plain correlation fails. Needs a night-only or lagged test |
| 6 | heating setpoint -> pipe (+) | VAN (control) | P | rejected on both pipes | control link, depends on the site controller |
| 7 | heating setpoint -> air temp (+) | VAN (control) | P | rejected (unstable) | as line 6 |
| 8 | air temp -> RH (-) | WUR-GH (psychrometrics) | S | rejected (weak), r -0.20 | disagree on data. Physics is certain at fixed vapour content; real RH also depends on venting and misting |
| 9 | air temp -> humidity deficit (+) | WUR-GH | S | confirmed, r 0.48 | agree (identity) |
| 10 | RH -> humidity deficit (-) | WUR-GH | S | confirmed, r -0.91 | agree (identity, calculated value) |
| 11 | pipe temp -> RH (-) | HUM1, HUM2 | P | rejected (weak) on both pipes | disagree. Same control problem as line 5 |
| 12 | outdoor RH -> indoor RH (+) | VAN | S | not tested (no outdoor humidity channel in the file) | no data |
| 13 | vent -> RH (-) | HUM1, HUM3, HUM2 | P (holds when outside air is drier) | confirmed, r -0.34, lag 10 min | agree. Add the condition: outside drier than inside |
| 14 | vent -> air temp (-) | WIND1, WIND2, VAN | S | rejected, wrong sign (r +0.40) | disagree. Vents open when it is hot, so control wins. Catalogue already holds line 15 for this |
| 15 | air temp -> vent (+, control) | VAN (control) | P | rejected (weak), r 0.28, lag 10 | partly agree on sign, below the cut |
| 16 | vent setpoint -> vent (-, control) | - | X | not tested (no setpoint channel) | no data |
| 17 | rain -> vent (-, control) | - | X | not tested (rain dropped at parse) | no data |
| 18 | wind -> air temp (-) | WIND2, WIND1, WIND3 | P (effect weak below 1 m/s, link to in-out difference weak) | rejected (below null, wrong sign on test) | agree with the sources: published effect is small and not linear. Consider striking or marking "weak" |
| 19 | vent -> CO2 (-) | WUR-GH | S | not tested (no CO2 channel) | no data |
| 20 | screen -> air temp, night (+) | SCR1, SCR2, SHADE | S | rejected (below null) | disagree. Sources say +1 to +2.5 C. One screen channel, night subset small; check data first |
| 21 | screen -> canopy temp, day (-) | SHADE (shade screens) | P | rejected, wrong sign | unclear. SCR2 found canopy temperature goes UP under a thermal screen. The sign depends on screen type (shade vs thermal). Needs agronomist |
| 22 | radiation -> screen (control) | - | X | rejected (below null) | control rule per site |
| 23 | outdoor light -> indoor light (+) | VAN | S | not tested (one light channel) | no data |
| 24 | screen -> indoor light (-) | SHADE | P | not tested | no data |
| 25 | radiation -> CO2 (-) | WUR-GH (photosynthesis uptake) | P | not tested (no CO2 channel) | no data |
| 26 | CO2 setpoint -> CO2 (control) | - | X | not tested | no data |

The original's summary: of 26 lines, 6 confirmed (1, 2, 4, 9, 10, 13), 12 rejected on this file, 8 not
testable there (12, 16, 17, 19, 23, 24, 25, 26). `RG-8` counts 21 hypotheses because some lines have two
pipes or no channel (`tests/research/results/relation_graph.md:41`: confirmed 6, rejected 15). The original's
open points: a full-text check of each source; a source for 12, 16, 17, 22, 26; an agronomist's review of 3,
5, 14, 20, 21.

The catalogue ids of the 26 rows, in this order, are those of the table in ADR-064 §3.
