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
   their name and the date into `SOURCES.md`.
5. **A relation chunk is a hypothesis and says so.** Its sign, lag range and condition are the catalogue's
   unverified values. It may carry one line `Grovsen measurement (one greenhouse, one season, 2026): ...`,
   copied from the committed result file, never with a tenant, greenhouse, channel key, vendor column name,
   channel level or file hash. "Not confirmed" is never written as "wrong".
6. **All chunks are written unreviewed.** A review happens on the review page, by a person; an AI review is
   never a reviewer's signature.
7. **Left out, with a record.** Every planned item that was not written is listed, with its reason, in the
   `Left out` section of `SOURCES.md`.

## Checking the files

Validate the whole directory with the ingest validator (no database, no embedder):

```
scripts/agents/venv-python.sh -m src.api.services.kb.ingest --check kb
```

It prints `ok: files=<F> chunks=<N>` or the first format error. The test
`tests/api/kb/test_seed_content.py` checks the rules above that a program can check (size, review state,
licence values, the source register, the `Basis:` lines, detector ids, relation slugs, no site identifiers).
It cannot check that a chunk's words are supported by its source; a reviewer reads that.

## Review

Every chunk here has `review_status` set to `unreviewed`. Unreviewed chunks are stored but never shown to an
operator; search returns them only to the offline evaluation. A person reviews them on the review page
(ADR-066 §15), which signs one chunk at a time.
