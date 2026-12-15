# Grovsen knowledge base (`kb/`)

Shared content for the agronomist knowledge base (ADR-066). Ingest builds the table `kb_chunks` from these
files; the files are the source of truth. This README and `SOURCES.md` hold no chunks and are skipped by name.

## Layout

| Directory | Collection | Content |
|---|---|---|
| `alert_playbooks/` | `alert_playbooks` | Per detector: what the alert means, what it cannot see, known false-alarm causes, what separates a fault from normal operation |
| `sensor_relations/` | `sensor_relations` | One chunk per relation of Grovsen's catalogue (ADR-064 §3); the slug is the catalogue id with `_` written as `-` |
| `fault_patterns/` | `fault_patterns` | How a sensor fault looks in the data, and how normal operation can look the same |
| `crop_climate/` | `crop_climate` | Climate rules for greenhouse crops in general (crop and stage empty) |

## Format (ADR-066 §4)

- One Markdown file = one flat front matter block between two `---` lines, then chunks. No nesting, no
  lists, no multi-line values in the front matter.
- A chunk starts at `## <title> {#<slug>}` and runs to the next such heading. The slug matches
  `^[a-z0-9][a-z0-9-]*$`. A body is at most 2000 characters and holds one statement a reviewer can accept or
  reject. Nothing splits text automatically.
- The front matter is per file, so a file holds the chunks of one source set and one scope.
- Every file sets: `collection`, `source`, `licence`, `licence_status`, `text_origin`, `language: en`, `crop:`
  and `stage:` (empty: any crop, any stage), `detector` and `sensor_type` as the file needs (`sensor_type` is a
  quantity of `src/vendors/channel_vocabulary.py`), `version: 1`, `review_status` set to `unreviewed`, and empty
  `reviewed_by`, `review_date`, `reviewed_sha256`.
- `source` is a list separated by `; `. Each item starts with a source code of `SOURCES.md` (capital letters,
  digits, hyphens), followed by the place: section, page, heading or table.
- Every chunk body ends with a line that starts with `Basis: ` and names, for what the chunk says, the source
  code and the place.

## Rules for authors (ADR-069 D2 to D6, in short)

1. **No invented facts.** A chunk states only what a source the author opened and read supports, or what a
   Grovsen document or committed result in this repository supports, at a place the chunk names. Anything
   the author is unsure of is left out. The author's own knowledge is not a source. A search excerpt, an
   abstract seen elsewhere, or a summary of a source is not reading it.
2. **Numbers** only with the conditions the source gives, never as a general rule from one measured case.
3. **Own words only.** No sentence is copied from an external source, whatever its licence;
   no file here sets `text_origin` to `verbatim`.
4. **Licence values per file:** only Grovsen's own documents and results: `licence: own`,
   `licence_status: checked`, `text_origin: own`. Any external source: the SPDX id the source page itself
   states, or `unknown`, with `licence_status: unchecked` and `text_origin: paraphrase`. The Wageningen book
   "Greenhouse Horticulture" and any paid or restricted source: `licence: cited-only`, `unchecked`,
   `paraphrase`. Only a person sets an external source to `checked`, after reading its licence and writing
   their name and the date into `SOURCES.md`: the steps are in the section "Licence check by a person" below.
5. **A relation chunk is a hypothesis and says so.** Its sign, lag range and condition are the catalogue's
   unverified values. It may carry one line `Grovsen measurement (one greenhouse, one year, 2026): ...`,
   copied from the committed result file, never with a tenant, greenhouse, channel key, vendor column name,
   channel level or file hash. "Not confirmed" is never written as "wrong".
6. **All chunks are written unreviewed.** A review happens on the review page, by a person; an AI review is
   never a reviewer's signature.
7. **Left out, with a record.** Every planned item that was not written is listed, with its reason, in the
   `Left out` section of `SOURCES.md`.
8. **A value of `src/config.py` quoted in a chunk is tied to it by a test.** A chunk that quotes a value held
   in `src/config.py` (a detector figure such as a minimum duration, a number of clean weeks, a hard limit or
   a saturation level) gets a row in the table of the test `test_detector_figures_in_chunks_match_config` in
   `tests/api/kb/test_seed_content.py`, so that a change of the constant fails the test. The chunk is then
   corrected by the owner of `kb/`; the constant is never changed to fit a chunk.

## Licence check by a person

Only a person does these steps; an agent never fills the column `Licence checked by` of `SOURCES.md`.

1. Read the source's licence on the source itself.
2. In `SOURCES.md`, set the row's kind to `open` when the licence allows reuse, and write the licence as the
   source states it.
3. Write `<name>, <YYYY-MM-DD>` (your name and the date) into the row's `Licence checked by` cell.
4. Then, in the files that name the source, set `licence` to that licence and `licence_status` to `checked`.

A file may be `checked` only when every external source it names is of kind `open` and signed in
`SOURCES.md`; until then it stays `unchecked`. A signed row does not force `checked`: the files may be changed
later. A source that stays `cited-only` stays `cited-only` and `unchecked` in every file that names it. The test
`tests/api/kb/test_seed_content.py` refuses a `checked` file whose external sources are not all open and
signed, and a cell that is not empty or of the form `<name>, <YYYY-MM-DD>`.

## Statements held by more than one chunk

For the reviewer: each statement below is held by every chunk listed with it. A statement that is rejected must
be changed in every chunk listed with it. Each chunk also adds something of its own, so they are not merged.

- An identity link of the humidity deficit is never used as evidence of a fault:
  `fault_patterns/sensor-faults.md#calculated-deficit-follows-its-probes`,
  `sensor_relations/humidity.md#air-temperature-raises-deficit`,
  `sensor_relations/humidity.md#rh-defines-deficit`.
- Since ADR-061 D1, a rest at saturation is cleared by day and by night with no explanation:
  `alert_playbooks/stuck-tolerant.md#rest-at-the-physical-limit`,
  `alert_playbooks/stuck-tolerant-relative-humidity.md#normal-saturation-rest`.

## Checking the files

Validate the whole directory with the ingest validator (no database, no embedder):

```
scripts/agents/venv-python.sh -m src.api.services.kb.ingest --check kb
```

It prints `ok: files=<F> chunks=<N>` or the first format error. The test
`tests/api/kb/test_seed_content.py` checks the rules above that a program can check (size, review state,
licence values, the source register, the `Basis:` lines, detector ids, relation slugs, no site identifiers,
measured lines against `relation_graph.md`, source codes named in a body, the chunk references above, and the
detector figures tied to `src/config.py`).
It cannot check that a chunk's words are supported by its source; a reviewer reads that.

## Review

Every chunk here has `review_status` set to `unreviewed`. Unreviewed chunks are stored but never shown to an
operator; search returns them only to the offline evaluation. A person reviews them on the review page
(ADR-066 §15), which signs one chunk at a time.
