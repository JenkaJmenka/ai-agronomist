# ADR-066: Agronomist knowledge base for retrieval (RAG): collections, chunk format, pgvector hosting, ingest, retrieval with citations, and an A/B keep-gate

- Status: **Accepted for build on 2026-12-15: gate `KB-G0` is recorded in §13** (Eugene's answers to §12: five
  confirmed with the word 'Yes' at 13:10 Lisbon time, the others given in his own words earlier that day).
  `KB-1` to `KB-4` may be dispatched once the gate has its
  verifier PASS; the review function (`KB-5`, `KB-5a`, `KB-6a`, `KB-6`, §15) is planned in the same pass.
  Still design only: this update changes no code. Open items are listed in §17.
- Date: 2026-12-15 (first version and this update)
- Deciders: Eugene (the answers of §12, every merge, the keep-gate of §10); architect (design, tasks); an
  agronomist reviewer, **none exists yet** (§13 Q1): the review function is built first, and every chunk stays
  `unreviewed` until a person signs it (§4.3, §15)
- Number: ADR-065 is taken by the humidity plan (pull request 308, per the goal brief; that file is not in this
  checkout and was not read). This file is ADR-066.
- Related: ADR-018 (LLM layer: gateway, egress guard, one data processor, §4.3; grounding, §5.3; features F1,
  F2, F4, §9), ADR-040 (operator verdicts, `episode_verdicts`), ADR-041 (F2), ADR-056 (F1 explains site-detector
  alerts), ADR-061 §11 (the 136 false humidity episodes), ADR-064 (the relation catalogue, UNVERIFIED; §14
  outcome and §14.11 options), ADR-047 D5 (what a committed result may hold), `CLAUDE.md` (file ownership,
  single replica)
- Tasks: `KB-G0`, `KB-1`, `KB-2`, `KB-3`, `KB-4`, and since the update of 2026-12-15 `KB-5`, `KB-5a`, `KB-6a`,
  `KB-6`, in `.agents/tasks.json`. No task outside the `KB-` group is changed.
- **Nothing in this plan changes an alert, a detector, a switch, the F1 or F2 prompt, or anything an operator
  sees.** The knowledge base (KB) is a store, an ingest command, a search function, an offline evaluation and,
  since the update, a review page that only a person with the reviewer role can open (§15).
- **Update of 2026-12-15, what changed in this file:** the header; D2, D4, D6 and the new D11, D12 in §2; the
  licence fields in §4.1, §4.2; one bullet in §4.3; §6.1 (owner decided); two columns in §6.2; one paragraph
  in §6.3; the decision under the table of §7; steps 1 and 5 of §8; rule 3a in §9.1; M3 in §10; §11; §13; three
  risks in §14; the new §15, §16, §17. §0, §1, §3, §5 and §12 are unchanged and describe the state before the
  answers.
- **Correction of 2026-12-15 (pull request 309), record only:** §13 now says for each answer how Eugene gave
  it; the Status item above and item 6 of §17 follow it. No decision, no design section and no task other than
  `KB-G0` changed.
- **Amendment of 2026-12-15 (`KB-5` blocked), one paragraph:** §6.2 gained the paragraph "Column set in the
  test of `KB-1`"; task `KB-5` may change that one test file by two lines (Eugene, decision card, 16:06 Lisbon).
  No other section and no other task changed.
- **Amended by ADR-067 (2026-12-15, review notes of `KB-3`):** one paragraph under the steps of §8 (two added
  rules: detector rows first by key; the most specific scope wins and limits count distinct ids) and item 8
  of §17. No other section changed.
- **Amended by ADR-068 and ADR-069 (2026-12-15, tasks `KB-7`, `KB-8`), pointers only:** Eugene named Voyage AI
  as the embedding provider (17:10 Lisbon); ADR-068 is the embedder and closes §17 item 4. ADR-069 is the seed
  content and closes §17 item 5; it **replaces §13 Q8 and the verbatim case of §16** (the Wageningen book is a
  paid textbook per Eugene's coordinator: none of its text is copied, its chunks are `cited-only`) and
  **narrows the first rule of §3** (a shared relation chunk may carry one labelled, anonymous line with
  Grovsen's own committed measurement; ADR-069 D5). Rows 1, 4 and 5 of §17 follow. No other section changed.
- **Extended by ADR-072 (2026-12-15, tasks `KB-9` to `KB-13`, gate `KB-G1`), pointer only:** the plan of the
  evaluation run of §10. It keeps the three lines of §10 and adds three keep conditions, a hold rule and a
  retire rule, the by-key limit of the run, how the card is built for a shadow episode, and the cost. No
  section of this file changed.

## 0. What was read, what was not run

Read on 2026-12-15 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`, `progress.md`,
`README.md`; `scripts/agents/tasktool.py`; `.gitignore`; ADR-018 §2–§4, §9; ADR-040 §1–§2.3; ADR-064 header,
§1–§15.3; the headings and the "136" lines of ADR-061; ADR-NUMBERING; `src/db/vector_search.py`,
`embedding_type.py` (all), `incident_memory.py:1-120`, `models.py:206-244` (by Grep), `:648-682`, `:979-1016`;
`alembic/versions/002_add_incident_memory_tables.py`, `027_hnsw_incident_embedding_index.py`,
`038_episode_verdicts.py`, `041_channel_mapping_runs_pending_index.py` (all) and the file list of
`alembic/versions/`; `src/api/services/llm/guard.py`, `settings.py` (all) and the file list of that package;
`src/vendors/channel_vocabulary.py:15-49`; `requirements.txt` (by Grep: `pgvector`, `anthropic`, `torch`,
`numpy`, `httpx`, no YAML package); `docker/` (by Grep: `start-api.sh:21` runs `alembic upgrade head`);
`docs/deployment/railway.md` (resource table, by Grep); `.github/workflows/backend-tests.yml` and
`postgres-tests.yml` (database lines, by Grep); `tests/integration/test_pgvector_incident_memory.py:1-60`;
`tests/db/test_episode_verdicts_migration.py:1-50`; `tests/research/relation_graph/episode_table.py:1-110`;
`tests/research/results/real_data_recheck_deficit_min_duration.json` (its top-level structure and one episode
record); the file list of `.claude/agents/`.

Not run: any command, test or git command (the architect has no shell). `origin/main` itself was not read.

Not read, and not checked, because this session has no web access: the price list and the model list of any
embedding provider, the licence page of any handbook. Every statement below about a provider's model, vector
size or price, and about the licence of the Wageningen book, is **from memory and unverified**. Each is marked
where it is used, and the task that would rest on it does not exist yet (§11).

Two facts about the repository that shape the plan:

1. **No agronomist agent file exists in this checkout.** `.claude/agents/` holds nine files, none of them an
   agronomist. The goal says another thread adds it. This ADR names it "the agronomist agent", states the
   contract it must meet (§9) and creates no agent.
2. **The site model is `(tenant_id, greenhouse_id)`**, not one `site_id` (`models.py:660-669`,
   `vector_search.py:56-71`). Where the goal says `site_id`, this ADR uses that pair. The `greenhouses` table
   holds no crop, no greenhouse type and no growth stage (`models.py:648-682`).

## 1. Where we are

1. Alerts come from rules and detectors (`stuck_tolerant`, `pair_air_canopy`, the upload rules, the LSTM-VAE
   score). On tenant_1's real file, `stuck_tolerant` has 8 true, 136 false and 11 unclear humidity episodes
   (ADR-064 §14.6, from the committed recheck of 2026-12-14). The labels are rules of REAL-1, not ground truth.
2. Two attempts to remove the 136 with more detection logic failed or did not reach them (ADR-061 §11.3;
   ADR-064 §14). ADR-064 §14.11 lists what is left; several items are questions for a person who knows
   greenhouses.
3. The project has no agronomy source in the repository (ADR-064 §15) and no agronomist has reviewed any of its
   domain statements (ADR-064 §3.1).
4. The pieces for retrieval exist and are in production use for incidents: a pgvector column type with a JSON
   fallback (`embedding_type.py:21-59`), cosine search with a numpy fallback (`vector_search.py:74-158`), the
   `vector` extension created by migration 002 (`:46-47`) and required at 0.5.0 or later by migration 027
   (`:85-108`).
5. The LLM layer has one data processor, Anthropic. ADR-018 §4.3: "A second processor needs a new ADR and
   Eugene's approval before any code." An embedding provider would be that second processor. **This ADR is the
   place for that decision; it is open (§12 Q5).**

## 2. Decision summary

| # | Decision |
|---|---|
| D1 | **Six collections**, four shared and two per site. §3 |
| D2 | **One chunk format**: Markdown with flat front matter; one authored chunk is one reviewable unit. No chunk without a source. A chunk without a reviewer is stored as `unreviewed` and is not returned by default. A review is bound to the text by a hash. §4 |
| D3 | **Hosting: the existing PostgreSQL with pgvector**, one new table `kb_chunks`, exact search, no vector index in version 1. §5 |
| D4 | **Shared content lives in the repository as files; the database is a build product of them.** Per-site content never goes into the repository. §6 |
| D5 | **Tenant isolation in the one search function**: a chunk is returned only when it is shared or belongs to the caller's tenant and greenhouse. Per-site chunks are fetched by filter, never embedded by an outside provider. §6.4, §7 |
| D6 | **The embedder is behind an interface; the provider is Eugene's choice** (§12 Q5). Vector size 1024. Until the choice, only a deterministic test embedder exists in code. §7 |
| D7 | **Retrieval: filter by metadata first, then order by cosine distance; the playbook of the alert's detector is fetched by key, not by similarity.** §8 |
| D8 | **Citations by chunk id and version; a claim without a valid citation turns the whole answer into `cannot_tell`.** The check is deterministic code, not a prompt rule alone. §9 |
| D9 | **The agent labels; it never detects, hides, silences or ranks an alert.** §9 |
| D10 | **Keep-gate: an A/B on labelled episodes, with and without the KB, with lines fixed here before any run.** §10 |
| D11 | **Review function (2026-12-15): a role-gated API and a page on which a reviewer reads a chunk and approves or rejects it. The decision is bound to a hash of the text that was read, and every decision is an append-only record of who and when.** Review state made on the page lives in the database, not in the files. §15 |
| D12 | **Licence status (2026-12-15): every chunk carries `licence_status`, `unchecked` or `checked`. A chunk with an unchecked licence is never returned for customer-facing use, whatever its review status.** §16 |

Changed by the answers of §13: D2 gains a second way to sign (the page, §15) beside the file keys; D4 no longer
holds for review state, which the database now owns (§15.4); D6's provider question is answered with option A,
a hosted API, with the provider itself still to be named (§7, §17).

## 3. D1: collections

| Collection | Scope | Content | First source | Review state at start |
|---|---|---|---|---|
| `crop_climate` | shared | Per crop and growth stage: day and night ranges for air temperature, relative humidity, VPD or humidity deficit, CO2; what a value outside the range means | A handbook (§12 Q4, Q8) | none exists |
| `sensor_relations` | shared | One chunk per relation: driver, response, sign, typical lag, when it holds, what breaks it | The 26 entries of ADR-064 §3 and the notes of §15.2 | **UNVERIFIED** (ADR-064 §3.1): every chunk `unreviewed` |
| `fault_patterns` | shared | Per sensor type: how a fault looks (stuck, offset, drift, dropout, saturation), and how normal operation can look the same (a controlled rest, saturation at 100 %) | `docs/ANOMALY_CATALOG.md`, ADR-048 D5, ADR-061 D1 as starting text | `unreviewed` |
| `alert_playbooks` | shared | Per detector: what the alert means, what it cannot see, the checks that separate a fault from normal operation, known false-alarm causes | The detector's ADR (ADR-048, ADR-055, ADR-061; ADR-001 for the LSTM-VAE) | `unreviewed` |
| `greenhouse_profile` | per site | Crop, greenhouse type, equipment (screens, lamps, fogging, CO2 dosing), control habits ("humidity is held flat at night"), sensor notes ("`measured_hd` is calculated") | The grower or operator | per site |
| `operator_verdicts` | per site | One chunk per operator verdict on an episode (ADR-040): detector, quantity, verdict, pattern | `episode_verdicts` rows | the operator's verdict is the source |

Rules:

- **A relation chunk is a hypothesis, and says so.** On tenant_1 the catalogue's entries were not confirmed
  more often than arbitrary pairs (4 of 19 against 15 of 92, ADR-064 §14.3). What the data of one house showed
  for a relation is a `greenhouse_profile` chunk of that house, never a change to the shared chunk.
- **The feedback queue is a path into review, not into the KB.** Two inputs: an operator verdict that
  contradicts a check the agent made with the KB, and a `kb_gap` the agent reports (§9). Both become a candidate
  for a content change that the reviewer reads. No verdict changes a shared chunk by itself: one house's
  operator would otherwise change the guidance for every tenant (the same reason as ADR-064 §9.1 option C). The
  queue's storage is not planned here (§11).
- **`operator_verdicts` chunks are built from the enumerated fields only** (verdict, detector, quantity, times).
  `actual_root_cause` and `pattern_type_observed` are free text typed by an operator (`models.py:999-1000`), and
  ADR-018 §4.2 keeps free-text operator notes inside the system. Whether they may be shown to the agent is
  §12 Q9.
- Not a collection in version 1: a vendor glossary for F2 (§9.3), chat history (F4 is paused and is not
  planned here).

## 4. D2: chunk format, metadata, review

### 4.1 File format

One Markdown file holds one or more chunks that share one front matter block. The front matter is a block of
flat `key: value` lines between two `---` lines: no nesting, no lists, no multi-line values. It is read by a
small strict parser of our own; an unknown key, a missing required key or a duplicate key is an error.

```
---
collection: alert_playbooks
source: ADR-061 §3; ADR-048 D5
licence: own
licence_status: checked
text_origin: own
language: en
detector: stuck_tolerant
sensor_type: relative_humidity
crop:
stage:
version: 1
review_status: unreviewed
reviewed_by:
review_date:
reviewed_sha256:
---

## A flat humidity reading at the physical limit {#rest-at-limit}

Text of the chunk ...

## A flat humidity reading inside the range at night {#flat-at-night}

Text of the chunk ...
```

- A chunk starts at a level-2 heading that ends in `{#slug}` and runs to the next such heading. Text before the
  first heading is an error. The chunk id is `<collection>/<file stem>#<slug>`; it is what a citation names.
- A chunk is at most 2000 characters. The limit is a format rule, typed here: one chunk should hold one
  statement a reviewer can accept or reject. **Nothing splits text automatically**: an authored chunk is the
  reviewed unit, and a splitter would create units nobody reviewed.

| Option | For | Against | Choice |
|---|---|---|---|
| Flat front matter, our own strict parser (chosen) | No new dependency (`requirements.txt` has no YAML package); unknown keys fail loudly; trivial to test | No lists: a chunk that applies to two crops is two files or has an empty `crop` | **yes** |
| YAML front matter with PyYAML | Familiar; lists | A new pinned dependency for twelve flat keys; YAML's implicit typing (`no`, dates) is a known source of silent errors, and `no` is a quantity name here (`channel_vocabulary.py:39`) | no |
| One JSON or CSV file per collection | Machine-first | A reviewer who does not read code has to edit it (ADR-064 §3.1 chose a plain sheet for the same reason) | no |
| Automatic splitting of long handbook text | Fast to fill | Unreviewed units; copies handbook text (§12 Q8) | no |

### 4.2 Metadata

| Field | Required | Values | Notes |
|---|---|---|---|
| `collection` | yes | the six names of §3 | checked in code, not by a database constraint: by their file names, the fault-type constraint was added in migration 011 and changed again in 012, 016, 019 and 029 (the files were not opened) |
| `source` | **yes, never empty** | free text: document, edition, section or page | a chunk without a source is rejected at ingest and by a database check |
| `licence` | yes | the licence of the **source**: `own`, an SPDX id such as `CC-BY-4.0`, `cited-only`, or `unknown` | `cited-only` means: we know of no reuse right, so `text_origin` must not be `verbatim`. `unknown` (added 2026-12-15) means: nobody has read the licence yet; legal only with `licence_status: unchecked` (§16) |
| `licence_status` | yes (added 2026-12-15) | `unchecked`, `checked` | `checked` means a person read the source's licence and recorded it in `kb/SOURCES.md`; it needs a `licence` other than `unknown`. `unchecked` chunks are never returned for customer-facing use (§16) |
| `text_origin` | yes | `own`, `paraphrase`, `verbatim` | added to the goal's list, for §12 Q8 |
| `language` | yes | ISO 639-1 | version 1 content is `en` |
| `crop` | no | lowercase id; empty = any crop | |
| `stage` | no | lowercase id; empty = any stage | the stage list per crop comes with the first crop (§12 Q3) |
| `detector` | no | lowercase id as stored in `anomaly_episodes.detector`, or `lstm_vae`; empty = any | pattern-checked only in version 1 |
| `sensor_type` | no | a quantity of `QUANTITIES` (`channel_vocabulary.py:19-46`); empty = any | the project's word for sensor type is "quantity" |
| `tenant_id`, `greenhouse_id` | never in a file | set by the ingest command for per-site content (§6.4) | the goal's `site_id`; both null = shared |
| `version` | yes | integer ≥ 1 | raised by the author on a change of meaning |
| `review_status` | yes | `unreviewed`, `reviewed`, `rejected` | |
| `reviewed_by`, `review_date`, `reviewed_sha256` | when `reviewed` | role or name; ISO date; hash of the chunk bodies the reviewer read | |

### 4.3 Review rule

The goal asks for "no chunk without source and reviewer" and for "unreviewed content flagged". Both hold, in
this form:

- **No source: not stored.** Ingest fails for the file.
- **No reviewer: stored, flagged, and not used.** `review_status: unreviewed` is legal, because today nobody
  can review (§12 Q1) and an empty KB cannot be evaluated. An unreviewed chunk is never returned by a search
  unless the caller passes `include_unreviewed=True`. Only the offline evaluation of §10 does; its report then
  says how many of the cited chunks were unreviewed. This is ADR-064 §3.1's rule applied here: **nothing an
  operator sees may rest on an unreviewed chunk.**
- **A review is bound to the text.** `reviewed_sha256` is the SHA-256 of the file's chunk bodies as the
  reviewer read them (the ingest command prints it). When the bodies no longer hash to it, ingest stores every
  chunk of the file as `unreviewed` with `stale_review = true` and reports it. So an edit after the review
  cannot keep the reviewer's name.
- `rejected` chunks stay in the file for the record and are never returned (as `struck` in ADR-064 §3.1).
- **Two ways to sign since 2026-12-15.** The file keys above stay as `KB-2` builds them (a review made in a
  pull request, with git as its record). The review page of §15 is the second way, and the one Eugene asked
  for: it signs one chunk at a time, bound to that chunk's `text_hash`, and records who and when in a table.
  §15.4 says which of the two holds when both exist. Being reviewed is necessary and not sufficient to be shown
  to an operator: the licence must be `checked` as well (§16).

| Option | For | Against | Choice |
|---|---|---|---|
| Unreviewed chunks stored but excluded by default; review bound by hash (chosen) | The KB can be built and measured before a reviewer exists; no silent use; no stale signature | One more field for the reviewer's helper to fill | **yes** |
| Refuse every chunk without a reviewer | The strictest reading of the goal | Nothing can be ingested today; the evaluation of §10 could not run | no |
| A reviewer name without a hash | Simpler | The first later edit carries a review nobody made | no |

## 5. D3: hosting

### 5.1 What exists, checked

| Fact | Where |
|---|---|
| Column type: pgvector `Vector(dim)` on PostgreSQL, JSON elsewhere; callers read and write `list[float]` | `src/db/embedding_type.py:21-59` |
| Search: `<=>` cosine distance on PostgreSQL, numpy over at most 5000 filtered rows on SQLite; the tenant filter is built in one place | `src/db/vector_search.py:29`, `:56-71`, `:100-158` |
| The `vector` extension is created by a migration, and HNSW needs pgvector ≥ 0.5.0, checked in the migration | `002:46-47`, `027:85-108` |
| Migrations run at API start (`alembic upgrade head`); an index build blocks the deploy | `docker/start-api.sh:21`; `027:46-52` |
| CI: the full suite runs on SQLite; a separate workflow runs the `postgres`-marked tests against a PostgreSQL service | `backend-tests.yml:64-66`; `postgres-tests.yml`; `tests/integration/test_pgvector_incident_memory.py:32` |
| An index built on an empty table, or default search settings, lost recall silently (ivfflat 70 %, HNSW 98.3 % at defaults, measured on 30k rows of 8 dimensions) | `027:7-44` |
| The API is one replica | `CLAUDE.md`, deployment constraint |

Not checked: the pgvector version of the production database (migration 027 passed there, so it is ≥ 0.5.0),
and Railway's limits on the database volume. Neither matters at the size of §5.3.

### 5.2 Comparison

| Criterion | PostgreSQL + pgvector, new table (chosen) | A managed vector database (Pinecone, Qdrant Cloud, Weaviate Cloud or similar) |
|---|---|---|
| New data processor | none | one more, with the per-site chunks in it unless they are kept out; needs ADR-018 §4.3 approval |
| Tenant isolation | a `WHERE` clause in our one search function, tested like `build_incident_filters` | the vendor's namespaces or filters: a second isolation model to test and audit |
| Metadata and vectors | one row, one transaction: a retired or unreviewed chunk cannot be found through a stale vector | two stores to keep in step |
| Filtered search | exact, by SQL | supported, vendor-specific |
| Tests | the SQLite fallback and the `postgres` workflow exist | a mock or a paid test index |
| Operations, cost | none added: same database, same backup, same migration path | a new service, key, bill and failure mode |
| Scale | fine to at least tens of thousands of chunks without an index; an HNSW index after that | built for millions of vectors and many queries per second |
| What we would gain | — | hybrid search and reranking as a service. Not needed for a few hundred authored chunks |

**Decision: the existing database.** A managed store solves a scale we do not have and adds a processor and a
second isolation model. Revisit only if the KB passes about 100 000 chunks or needs a search feature PostgreSQL
cannot give.

### 5.3 No vector index in version 1

Expected size at the start, as arithmetic and **not a target**: 26 relation chunks, a few playbook chunks per
detector, some tens of fault patterns, and one crop with about five stages and four variables by day and night:
a few hundred chunks. Per query, the filters of §8 leave tens of rows.

- An exact scan over that many rows is correct by construction: no recall setting, no index built on an empty
  table (the two failures migration 027 records).
- An HNSW index is applied before the `WHERE` filter is complete, so a filtered query can return fewer than k
  rows. Avoiding that needs per-filter tuning that nothing here justifies yet.
- Cost: none now. When a count query shows more than about 20 000 current chunks, a later migration adds the
  index with the lesson of 027 (build on populated data, set `hnsw.ef_search`).

## 6. D4, D5: storage, update, isolation

### 6.1 Directory and owner: **no owner row exists**

Shared content needs a place in the repository. Proposed: a top-level directory **`kb/`**, with one
subdirectory per shared collection (`kb/crop_climate/`, `kb/sensor_relations/`, `kb/fault_patterns/`,
`kb/alert_playbooks/`), `kb/README.md` (the format of §4, for authors) and `kb/SOURCES.md` (the register of
sources with licence and who checked it).

- Not under `docs/`: `.gitignore` ignores `docs/*` and tracks named directories by negation; a new directory
  there is invisible until a negation is added, which already lost two documents (`.gitignore:20-96`). A
  top-level `kb/` needs no `.gitignore` change. The orchestrator still checks with `git check-ignore kb/README.md`
  (prints nothing, exit 1).
- **`kb/` has no row in the ownership table of `CLAUDE.md`.** The nearest rows do not fit: "root-level `*.md`
  docs" (backend-engineer) names files in the repository root, and `docs/architecture/` (architect) holds
  decisions, not reviewed domain content. The architect does not pick the nearest one (`CLAUDE.md`).
  **Proposal for Eugene and the orchestrator (§12 Q2): a new row "agronomist | `kb/`"** for the agronomist agent
  of the other thread, which drafts chunks as `unreviewed`; a person signs them (§4.3).
  Alternative: backend-engineer owns `kb/` until that agent exists.
- **Consequence: this plan has no task that writes under `kb/`.** The seed content (the 26 relation chunks, the
  first playbooks) is planned after `KB-G0` records the owner (§11).
- **Decided 2026-12-15 (§13 Q2): backend-engineer owns `kb/` until the agronomist agent exists.** The row is
  not in `CLAUDE.md` yet; the orchestrator adds it (the architect cannot edit that file). Until the row is
  there, no task may name `kb/` in its `files_scope`, and none of the tasks of this update does.

### 6.2 Table `kb_chunks` (task `KB-1`)

| Column | Type | Notes |
|---|---|---|
| `id` | String(36), primary key | UUID |
| `scope_key` | String(520), not null | `shared`, or `t:<tenant_id>`, or `t:<tenant_id>|g:<greenhouse_id>`; written by ingest |
| `chunk_id` | String(255), not null | `<collection>/<file stem>#<slug>`; unique together with `scope_key` |
| `tenant_id`, `greenhouse_id` | String(255), null | both null = shared; check: no greenhouse without a tenant |
| `collection` | String(64), not null | |
| `title`, `body` | String(255), Text, not null | |
| `source` | Text, not null | check: not empty |
| `licence`, `text_origin`, `language` | String, not null | |
| `licence_status` | String(16), not null | added 2026-12-15; check: `unchecked` or `checked` (§16) |
| `crop`, `stage`, `detector`, `sensor_type` | String(64), null | null = any |
| `version` | Integer, not null | |
| `review_status` | String(16), not null | check: one of the three values; check: `reviewed` needs `reviewed_by` and `review_date` |
| `reviewed_by`, `review_date`, `stale_review` | String(255) null, Date null, Boolean not null | |
| `content_hash` | String(64), not null | SHA-256 over everything ingest writes from the file (body, all metadata, licence and review keys). It answers one question: must the row be rewritten |
| `text_hash` | String(64), not null | added 2026-12-15. SHA-256 over what a reviewer judges: collection, title, body, source, language, crop, stage, detector, sensor_type, version. Not the licence fields and not the review fields, so a licence check does not undo a review (§15.2) |
| `reviewed_text_hash` | String(64), null | added by `KB-5`, not by `KB-1`. The `text_hash` a reviewer signed or rejected on the page; null when no decision was made there |
| `embedding` | `Vector(1024)` on PostgreSQL, JSON elsewhere, **null allowed** | null for per-site chunks (§6.4) and before the first embedding |
| `embedding_model` | String(128), null | the embedder id that produced the vector |
| `source_path` | String(512), null | repository path of the file, for shared chunks |
| `retired_at` | DateTime(tz), null | set when the chunk left its file; the row stays so that an old citation still resolves |
| `created_at`, `updated_at` | DateTime(tz), not null | |

Indexes: unique `(scope_key, chunk_id)`; `(collection, detector)`; `(tenant_id, greenhouse_id)`. No vector
index (§5.3).

**Column set in the test of `KB-1` (added 2026-12-15).** `tests/db/test_kb_chunks_migration.py` compares the
columns of `kb_chunks`, at the migration head and in the ORM, with a fixed set (`_COLUMNS`, and `_NULLABLE` for
the nullable ones) by equality. The table above is that set **including `reviewed_text_hash`** once `KB-5` is
on the branch: the first worker run of `KB-5` wrote blocked because the file was outside its scope and three
tests failed on the new column. Options: (a) `KB-5` adds the name to both sets; (b) the test of `KB-1` pins
itself to the `kb_chunks` revision instead of the head; (c) the comparison becomes "at least these columns".
**Choice (a), Eugene, 2026-12-15 16:06 Lisbon.** The test keeps catching any column that appears or disappears
without a task saying so; (b) would stop comparing the ORM with the real head, and (c) would let an unplanned
column pass. Cost of (a): every later task that adds a column to `kb_chunks` must have this file in its
`files_scope` and update the two sets, and the architect writes that into the task.

Why `scope_key`: a unique constraint over nullable `tenant_id` and `greenhouse_id` does not prevent two shared
rows with the same `chunk_id` (nulls are distinct in a unique index), and partial unique indexes behave
differently on SQLite. One derived, non-null column works on both.

The migration is additive, follows the dialect switch of migration 002 (`:33-42`) and imports nothing from
`src/` (`038:10-11`). Its number is the next free one at build time: the head in this checkout is `041`, and
pull request 308 may add a migration.

### 6.3 Ingest (task `KB-2`)

One command, `python -m src.api.services.kb.ingest`, in backend-engineer's path. It is not under `scripts/`:
`scripts/` outside `scripts/agents/` has no owner row.

- `--check <dir>`: parse and validate every file, write nothing, exit non-zero on the first invalid file. This
  is what CI will run on `kb/` once that directory exists.
- `--print-hash <file>`: print the `reviewed_sha256` value for the file's current chunk bodies.
- `--source-dir <dir>`: for every chunk compute `content_hash`. Unchanged hash: nothing is written and nothing
  is embedded again. New or changed: upsert the row and embed it. A current row of the same scope and source
  directory whose chunk is no longer in the files: set `retired_at`. One transaction per run; a failed run
  changes nothing. `--dry-run` prints the three counts without writing.
- The run prints counts: added, changed, unchanged, retired, unreviewed, stale reviews.

**The files are the source of truth for shared content; the table is rebuilt from them.** A shared chunk is
never edited in the database. Ingest runs as a deliberate step by a person (the runbook comes with the provider
task, §11), not at API start: an embedding call at boot would tie a deploy to an outside service, and the API
start already carries the migrations (`start-api.sh:21`).

**Amended 2026-12-15.** The sentence above still holds for a chunk's text and metadata. It no longer holds for
review state: a decision made on the review page is written to the row and to `kb_chunk_reviews`, and exists
nowhere else (§15.4). The second option of the table below was refused for *content*; it stays refused. What
is added edits no content: it records a decision about a text that came from a file.

| Option | For | Against | Choice |
|---|---|---|---|
| Files in the repository, hash per chunk, manual ingest (chosen) | Review happens in a pull request; history is git; a re-run is idempotent and embeds only what changed | A merged change is not live until someone runs ingest; the run prints what is behind | **yes** |
| Content edited in the database through an admin page | Live at once; no engineer | No review trail; the API has no user identity (ADR-041 §3.2); shared content changed by one click for every tenant | no |
| Ingest at API start | Always in step | Boot depends on an embedding provider; slower deploys | no |

### 6.4 Per-site content and tenant isolation

- **Per-site content is never in the repository.** A profile describes one customer's house. It is ingested
  from a directory outside the repository with `--tenant-id` (and `--greenhouse-id`), which the command writes
  into the rows; a file cannot set them. `operator_verdicts` chunks are written from `episode_verdicts` rows by
  a sync step that is not planned here (§11).
- **Per-site chunks carry no vector in version 1.** A site has a handful of profile chunks and its verdicts are
  found by detector, quantity and time. They are fetched by filter (§8). So no per-site text reaches an
  embedding provider, whichever is chosen.
- **Isolation is in the search function, not in the caller.** `tenant_id` is a required argument, as in
  `find_similar_incidents` (`vector_search.py:74-83`). The scope condition is always
  `(tenant_id IS NULL OR tenant_id = :tenant) AND (greenhouse_id IS NULL OR greenhouse_id = :greenhouse)`. There
  is no function that searches without it. `KB-3` pins it with tests on both database paths.
- **Single replica** (`CLAUDE.md`): the KB is rows; nothing is cached per process in version 1.

## 7. D6: embeddings

Anthropic offers no embedding model, so the vectors come from somewhere else.

| Option | Data leaving | Cost | Operations | Notes |
|---|---|---|---|---|
| A. An embedding API (Voyage AI is the usual pairing with Claude; others exist) | Shared chunk text at ingest (public or our own wording), and the **query text** at search time | By the arithmetic of §5.3, a few hundred chunks of at most 2000 characters are in the order of 10^5 tokens once, and a query is tens of tokens. **The price list was not read**; at any per-million-token price this is small change per year | One key, one HTTP call (`httpx` is already a dependency); a new failure mode at search time | **A second data processor: needs Eugene's yes under ADR-018 §4.3.** Model and vector size to be checked on the provider's page by the provider task |
| B. A local open model in our own process (a multilingual sentence-embedding model) | Nothing | No fee. Memory and image size instead: `torch` is already installed (`requirements.txt:38`), the model weights are not, and they would be loaded in the worker (8 GB per replica, `railway.md:56`), not in the API | Weights must be in the image or a volume; a new package to pin; slower ingest. Quality on agronomy text in several languages is unmeasured | No new processor |
| C. No vectors: metadata filter and PostgreSQL full-text search only | Nothing | None | No SQLite equivalent of the ranking: the test path would differ from production | Weakest on wording differences ("stuck" against "flat line"). Kept as the fallback if both A and B are refused |

**Recommendation: A, with the query built from enumerated fields only** (below). The privacy cost is small when
the rule holds, the operating cost of B is real, and the KB's size makes the fee irrelevant. It is Eugene's
decision (§12 Q5), because it adds a processor.

**Decided 2026-12-15 (§13 Q5): option A, a hosted embedding API, for public text and enumerated alert fields
only.** This is Eugene's approval of a second data processor under ADR-018 §4.3, limited to exactly that: the
text of shared chunks, and query text rendered from the enumerated fields of `KbQuery`. No per-site chunk, no
channel key, no value, no operator text. **Not decided: which provider and which model.** No provider is named
in the answer, and the architect has not read any provider's model list or price list (§0). So the real
embedder is still not a task (§11, §17 item 4); `KB-1` to `KB-3` keep the `hash-test` embedder and the vector
size 1024, which stays an unverified assumption until the provider's page is read.

Fixed now, whichever option is chosen:

- **An `Embedder` interface** (`embed_documents`, `embed_query`, `model_id`, `dim`). `KB-2` ships one
  implementation, `hash-test`: deterministic, from a hash of the text, for tests and dry runs. It gives no
  semantic order and its vectors are refused outside tests by the model check below. **No provider SDK, key or
  variable enters the code before `KB-G0`** (ADR-018 §4.3).
- **Vector size 1024.** From memory, unverified: the general-purpose models of option A default to 1024, and
  the larger multilingual open models of option B produce 1024. If the chosen model has another size, the
  architect changes `KB-1` before it is dispatched; after `KB-1` has merged, a change is a new migration and a
  full re-embedding.
- **One model per corpus.** Every row stores `embedding_model`. A search embeds the query with one model and
  compares only against rows of the same `embedding_model`; a different or missing value is never compared.
  Changing the model means re-embedding everything; ingest does it when the configured model differs from the
  stored one.
- **What may be embedded.** Documents: shared chunks only (§6.4). Queries: a text rendered by a fixed template
  from a typed `KbQuery` whose fields are enumerated codes (detector id, quantity, fault label, crop, stage,
  day or night, season). No channel key, no vendor header, no value, no id, no free text. This keeps the rule
  of ADR-018 §4.2 without sending the query through the pack guard, whose registry is for evidence packs
  (`guard.py:23-25`).

## 8. D7: retrieval

Input: `tenant_id`, `greenhouse_id`, a `KbQuery`, and the site's crop and stage when known.

1. **Scope and state filter (always):** the isolation condition of §6.4; `retired_at IS NULL`;
   `review_status = 'reviewed'` unless `include_unreviewed`; never `rejected`;
   `licence_status = 'checked'` unless `include_unchecked_licence` (added 2026-12-15, §16). The two switches
   are separate, and only the offline evaluation of §10 sets either.
2. **Metadata filter:** for each of `crop`, `stage`, `detector`, `sensor_type`: the chunk's value is null or
   equals the query's. A query field that is unknown matches only chunks whose value is null. So a
   stage-specific rule is not returned when the stage is unknown, and the answer has to say that it could not
   tell (§9).
3. **By key, no vector:** the `alert_playbooks` chunks of the alert's detector (at most 4), the site's
   `greenhouse_profile` chunks (at most 12), the site's most recent `operator_verdicts` for the same detector
   and quantity (at most 5).
4. **By vector:** over `crop_climate`, `sensor_relations` and `fault_patterns`, the 6 nearest chunks by cosine
   distance to the query vector, exact (§5.3), same `embedding_model` only.
5. **Output:** each chunk with `chunk_id`, `version`, `content_hash`, `collection`, `source`, `review_status`,
   `licence_status`, `distance` (null for step 3) and the text. The set of returned ids is the **retrieved set** of this call.

The limits 4, 12, 5 and 6 are typed defaults and arguments of the function. No distance cut-off in version 1:
a cut-off chosen without data would be a guess, and the evaluation reports the distances (§10).

**Amended 2026-12-15 by ADR-067 (task `KB-3r`), two rules the steps above left open.** (a) Step 1: among the
rows that pass every condition of a query, at most one row per `chunk_id` is returned, the one of the most
specific scope (greenhouse over tenant over shared); the limits count rows after this choice; a row that the
filters exclude hides nothing (ADR-067 D2). (b) Step 3: by key, a chunk whose `detector` is the alert's comes
before a chunk whose `detector` is null, then by `chunk_id`; the verdicts stay newest first (ADR-067 D1).
A limit below 1 is an error (ADR-067 D3).

| Option | For | Against | Choice |
|---|---|---|---|
| Filter, then playbook by key plus vector top-k (chosen) | The one chunk that must be present (the detector's playbook) cannot be lost to a similarity score; filters keep another crop's rule out | Two code paths | **yes** |
| Vector search over everything | One path | A playbook competes with 26 relations for six places; another crop's setpoint can rank first | no |
| Add keyword ranking (hybrid) | Better on exact terms | PostgreSQL-only; the SQLite test path would not exercise it | not in version 1 |
| A reranking model | Better order | A second outside call per query for a corpus of hundreds | no |

**How the agent reaches it.** The agronomist agent is a Claude Code agent, so in version 1 it calls a command,
`python -m src.api.services.kb.search`, that prints the output of step 5 as JSON. Which tools that agent has is
decided by the other thread (§12 Q7). No API route is planned.

## 9. D8, D9: citations, refusal, and what the agent may do

### 9.1 The contract the agronomist agent must meet

Input per alert: one alert card (the F1 evidence pack of the episode, ADR-018 §4.1, which already holds only
summaries) and the retrieved set.

Output, one JSON object:

- `verdict`: `plausible_fault`, `likely_false_alarm` or `cannot_tell`;
- `claims`: each with `text`, `chunk_ids` (at least one, each as `chunk_id@version`) and `evidence_refs` (the
  `evN` references of the card that the claim uses);
- `checks`: what a person should look at, each with `chunk_ids`;
- `kb_gap`: what the agent looked for and did not find (feeds the queue of §3).

**Rules, enforced by a deterministic validator (`KB-3`), as ADR-018 §5.3 does for F1:**

1. A claim or check with no `chunk_ids` → the stored result is `cannot_tell`, reason `uncited_claim`.
2. A cited id that is not in the retrieved set of this call, or whose version differs from the retrieved one →
   `cannot_tell`, reason `unknown_citation`. A chunk that exists in the KB but was not retrieved does not count:
   the agent cannot have read it.
3. A cited chunk that is `unreviewed` → `cannot_tell`, reason `unreviewed_citation`, unless the run is the
   evaluation of §10, where it is kept and counted.
   3a. (added 2026-12-15) A cited chunk whose `licence_status` is `unchecked` → `cannot_tell`, reason
   `unchecked_licence_citation`, with the same exception for the evaluation of §10 and the same counting.
4. An `evidence_ref` the card does not hold → `cannot_tell`, reason `unknown_evidence_ref`.
5. `plausible_fault` or `likely_false_alarm` with no claim → `cannot_tell`, reason `no_claim`.
6. The raw answer is kept. Nothing is repaired and nothing is asked again.

The agent's prompt carries the same rules ("say `cannot_tell` when the retrieved chunks do not support a
verdict"), but the validator is the control. What it cannot check: that the cited chunk really supports the
claim's words. The evaluation reads a sample for that (§10 M5).

### 9.2 What the agent may not do

It writes a label beside an alert. It never suppresses, silences, downgrades, reorders or raises an alert, and
no detector reads its output (ADR-018 title: "never detect"; §9.4). Where the label is stored and shown is not
planned here: this plan ends at the offline evaluation.

### 9.3 The same KB for F1 and F2 later (outline only, no tasks; F4 is paused and not planned)

- **F1 explainer.** The worker calls the same search function for the episode and adds the retrieved chunks to
  the evidence pack as a new typed field (references `kbN`, the chunk text, its id). That needs: a reviewed
  edit of the pack type and so of the guard's key allowlist (`guard.py:39-63`), a prompt version, a validator
  rule that a cause statement resting on domain knowledge cites a `kbN`, and the F1 golden packs. Only
  `reviewed` shared chunks are eligible: their text is ours or licensed, so it may go to Anthropic. A per-site
  chunk in an F1 pack needs its own look at ADR-018 §4.2.
- **F2 mapping.** The mapping prompt gets the `sensor_relations` and `fault_patterns` chunks of a candidate
  quantity ("a canopy temperature follows air temperature within minutes") as extra evidence for a proposal. A
  vendor glossary collection would help F2 most; it is not in version 1 because it has no source yet.
- Both are planned only after the keep-gate of §10 says the KB is worth keeping.

## 10. D10: evaluation and keep-gate (fixed here, before any run)

**Question:** does the agronomist agent judge labelled alerts better with the KB than without it?

**Episodes.**

- Set 1: the `stuck_tolerant` episodes on the relative-humidity channel in arm `full` of
  `tests/research/results/real_data_recheck_deficit_min_duration.json`: 8 true, 136 false, 11 unclear (measured
  2026-12-14, code `e250d16`; ADR-064 §14.6). The labels are REAL-1's rules, not ground truth.
- Set 2: every episode with a row in `episode_verdicts` (ADR-040). **Their number was not read** (production
  data). If there are fewer than about twenty, set 2 is reported and not read by a gate line.
- **A development part and a test part, split by time inside each label**: per label (true, false, unclear) the
  episodes are sorted by onset; the first half (rounded down) is the development part, the rest the test part.
  Set 1 then gives 4 + 4 true, 68 + 68 false and 5 + 6 unclear. The development part may be read by whoever
  writes playbooks and profile chunks; the test part is read only by the evaluation. Without the split, a
  playbook written by someone who has seen the 136 ("a flat humidity at night is the control holding it") is
  tested on the episodes it was written from. Splitting per label instead of at one date keeps true episodes
  in both parts; the cost is that the two parts overlap in calendar time, so a seasonal habit learned from the
  development part is not fully out of sample.

**Arms.** For each episode of the test part, the agent runs twice on the same alert card, same model, same
prompt: arm `no_kb` (the search returns nothing; the citation rules are off, since there is nothing to cite)
and arm `kb`. The order is random per episode with a fixed seed. One run per arm; a repeat run of both arms on
a fixed random fifth of the episodes measures how much a verdict changes between identical runs.

**Where it runs.** The alert cards need the tenant file, which exists only on Eugene's Mac, so the run is made
there by a person (the `RG-8` pattern). The cards go to Anthropic through the agent, in the shape ADR-018 §4.1
already allows.

**Reported, as measured:**

| | Content |
|---|---|
| M1 | Per arm and label (true, false, unclear): counts of `plausible_fault`, `likely_false_alarm`, `cannot_tell` |
| M2 | The paired table: per episode the two arms' verdicts; the discordant pairs |
| M3 | Arm `kb`: answers turned into `cannot_tell` by the validator, per reason; cited chunks per collection; how many cited chunks were `unreviewed`; how many had `licence_status: unchecked` (added 2026-12-15) |
| M4 | Agreement between the repeat runs, per arm |
| M5 | A reader's check: 20 random claims of arm `kb` with their cited chunks, each marked "the chunk supports the claim" or not, by the reviewer (or by Eugene, recorded as such) |
| M6 | Retrieval alone: for a list of questions the reviewer writes, each with the chunk that answers it, whether that chunk is in the retrieved set. Reported with the distances; no gate line |
| M7 | Tokens and calls per arm |

**Keep-gate: three lines, each `met` or `not met`.** They compare the arms with each other; none is a target
number.

1. `no_true_alarm_lost`: on the label-true episodes of the test part, arm `kb` gives `likely_false_alarm` to no
   episode to which arm `no_kb` did not give it.
2. `more_false_alarms_recognised`: on the label-false episodes of the test part, the lower Wilson 95 % bound of
   the share `likely_false_alarm` in arm `kb` is above the upper bound of that share in arm `no_kb` (the form
   of ADR-029 and ADR-064 §7). The exact paired test on the discordant pairs is printed beside it and is not
   read.
3. `verdicts_are_stable`: in M4, arm `kb` does not agree with itself less often than arm `no_kb` (shares
   compared as counts; equal is met).

All three met: keep, and the architect plans the next step (§9.3). Otherwise Eugene decides between hold and
stop on the report, as at `RG-G1`. M5 is read by Eugene beside the lines: a KB whose cited chunks do not
support the claims is not kept, whatever line 2 says.

**Limits, stated before the run:**

- With the split, line 1 reads 4 label-true episodes. It can only show a loss, never prove safety.
- Line 2 measures agreement with rules, not correctness. A person's verdict on a sample (ADR-064 §14.11 option
  3) would make it a measurement; it is the better use of the reviewer's first hours (§12 Q1).
- The model already knows general greenhouse physics. Arm `no_kb` may be as good as arm `kb` on shared
  knowledge; the gain, if any, is likelier to come from the playbook and the site profile. M3 shows which
  collections were cited.
- One site, one detector, one quantity. A met gate says nothing about `pair_air_canopy` or the LSTM-VAE.
- Unreviewed content is in the run (§4.3). A met gate on unreviewed content allows the review to start; it
  does not allow anything to be shown to an operator.

## 11. Tasks, and what is deliberately not a task

| Task | Owner | Depends on | What |
|---|---|---|---|
| `KB-G0` | architect | — | Gate: Eugene's answers to §12 written into §13. Nothing else starts before it |
| `KB-1` | backend-engineer | `KB-G0` | Migration and model `kb_chunks` (§6.2) |
| `KB-2` | backend-engineer | `KB-1` | Chunk format, validator, `Embedder` interface with `hash-test`, ingest command (§4, §6.3, §7) |
| `KB-3` | backend-engineer | `KB-2` | Search with isolation, `KbQuery`, the search command, the citation validator (§6.4, §8, §9.1) |
| `KB-4` | qa-engineer | `KB-G0` | Evaluation harness without an LLM: episode sets and split, the scorer with the three lines, on synthetic verdict files (§10) |

`KB-1` to `KB-3` are one stack and one pull request. `KB-4` shares no file with them.

Added 2026-12-15 for the review function (§15):

| Task | Owner | Depends on | What |
|---|---|---|---|
| `KB-5` | backend-engineer | `KB-3` (stacked on `agent/KB-3`) | Review API: the table `kb_chunk_reviews`, the scope `kb_review`, list, read, approve or reject with hash binding, the record of who and when, and the ingest rule that keeps or resets a decision (§15.2 to §15.4) |
| `KB-5a` | frontend-engineer | `KB-5` (stacked on `agent/KB-5`) | Regenerate `web/openapi.json` and the API types (the `RQ-2` pattern; the drift check is red without it) |
| `KB-6a` | frontend-engineer | — | The reviewer role in the web app and a guarded BFF route `/api/bff/kb/review/*` with its own API key (§15.5) |
| `KB-6` | frontend-engineer | `KB-6a` (stacked on `agent/KB-6a`) | The review page `/kb-review`: list, filter by collection and status, read a chunk with source and licence status, approve, reject (§15.6) |

`KB-5` and `KB-5a` join the pull request of `KB-1` to `KB-3`. `KB-6a` and `KB-6` are a second pull request that
is built against the contract of §15.3 with the BFF mocked and **merges only after the first one is on main
and deployed** (the `RQ-3` order). `KB-6` does not name `KB-5` in `depends_on`: `dispatch.sh` accepts a
dependency only when its branch is an ancestor of the task's base, and the two stacks have different bases.
The orchestrator keeps the order at merge time.

`KB-1` to `KB-4` were amended in the same pass, and only where an answer of §13 changed them: the column and
file key `licence_status`, the column and function `text_hash`, the licence gate in search and in the citation
validator, and one count in the scorer. Nothing else in those four tasks moved.

Not planned, each for a stated reason:

| Work | Why not now |
|---|---|
| Seed content under `kb/` | The owner is decided (§13 Q2) and the row is not in `CLAUDE.md` yet. The content itself needs Eugene's choice of what goes in first, and the Wageningen text has to be on disk: the architect has no web access and has not read the book (§16, §17 item 5) |
| The real embedder, its settings, the runbook, the CI step `ingest --check kb/` | Option A is chosen; the provider and the model are not named, and the model's vector size is unread (§7, §17 item 4) |
| The agronomist agent's prompt and its wiring to the search command | The agent file belongs to another thread and to the orchestrator's path `.claude/agents/` |
| The evaluation run on the Mac | Needs content, the embedder and the agent |
| A sidebar entry for the review page, a runbook for giving and removing the reviewer role | The entry would show to every operator; the runbook is devops-lead's path and follows the first deploy (§15.5, §17 item 3) |
| The `operator_verdicts` sync, the feedback queue | After the keep-gate |
| F1 and F2 use | After the keep-gate (§9.3). F4: paused |

## 12. Questions for Eugene

Answered on 2026-12-15; the answers are in §13. The table is kept as it was asked.

| # | Question | Recommendation |
|---|---|---|
| Q1 | **Who is the agronomist reviewer**, and how many hours? Without one, every chunk stays `unreviewed` and nothing may reach an operator (§4.3) | Name one person. First hours: verdicts on a sample of the 155 humidity episodes (§10 limits), then the playbook for `stuck_tolerant`, then the ADR-064 review sheet |
| Q2 | **Owner of `kb/`.** No row exists (§6.1) | A new row "agronomist | `kb/`"; until the agent exists, backend-engineer |
| Q3 | **Which crop first?** `crop_climate` is per crop and stage; the `greenhouses` table has no crop | The crop of tenant_1, since every labelled episode is from there. The architect does not know which crop that is |
| Q4 | **Where does a site's crop and current stage come from?** Nothing stores them today | Version 1: the site's `greenhouse_profile` states the crop; the stage is unknown, so stage-specific chunks are not returned (§8 step 2). A stored stage is a later product decision |
| Q5 | **Embedding provider**: an API (a second data processor, ADR-018 §4.3), a local model, or no vectors (§7) | The API, with queries from enumerated fields only |
| Q6 | **May tenant_1's profile be written at all**, and by whom? It is customer knowledge, kept outside the repository (§6.4) | Yes, by Eugene with the grower; it answers ADR-064 §14.11 option 2 (is `measured_hd` calculated?) at the same time |
| Q7 | **What can the agronomist agent do?** Can it run a command (§8), and does it see alert cards only, or raw data? | Command access to the search only; alert cards only (the F1 pack shape) |
| Q8 | **Copyright of handbooks.** The Wageningen book "Greenhouse Horticulture" (open access on OAPEN) is a candidate. **Its licence was not read in this session**; if it is a non-commercial licence, copying its text into a commercial product is not covered. The architect cannot give legal advice | Write every chunk in our own words with the source cited (`text_origin: paraphrase`), never `verbatim` unless the licence clearly allows commercial reuse; record each source and who checked its licence in `kb/SOURCES.md`; ask the publisher where unsure |
| Q9 | **May operators' free-text verdict notes be shown to the agent?** ADR-018 §4.2 keeps them inside the system | No in version 1: enumerated fields only (§3) |
| Q10 | **Go for `KB-1` to `KB-4`?** They build the store and the harness on test content; they need no reviewer | Yes after Q2 and Q5. If Q5 is "no vectors", the architect re-plans `KB-1` and `KB-3` first |

## 13. Answers (gate `KB-G0`)

Recorded by the architect on 2026-12-15; corrected the same day (pull request 309) so that each cell says how
Eugene gave the answer. The numbers are those of §12. There are two kinds of answer:

- **Confirmed with the word 'Yes'.** In the thread, on 2026-12-15 at 13:10 Lisbon time, Eugene answered 'Yes'
  to a list of five items: Q6 (the profile of tenant_1 is written by Eugene with the grower), Q7 (the search
  command only), Q9 (no operator free text), the owner row for `kb/` (backend-engineer until the agent exists;
  §12 Q2), and Q10 (go for `KB-1` to `KB-4`). The word is his; the wording of each item is the list's.
- **Answered in his own words**, earlier the same day: the reviewer (Q1), the crop (Q3), the embedding provider
  (Q5), the Wageningen text (Q8) and what the agent sees (the second half of Q7). The cells give what he said
  in substance.

The architect has both through its goal briefs of that day and did not read the thread, so nothing below
except 'Yes' is in quotation marks.

| # | Answer | Who, when |
|---|---|---|
| Q1 | In his own words: none yet; build the review function and a UI. | Eugene, 2026-12-15 |
| Q2 | 'Yes' to the listed item: backend-engineer owns `kb/` until the agronomist agent exists. | Eugene, 2026-12-15 |
| Q3 | In his own words: the crop is unknown. | Eugene, 2026-12-15 |
| Q4 | open | Eugene, 2026-12-15 |
| Q5 | In his own words: a hosted embedding API. | Eugene, 2026-12-15 |
| Q6 | 'Yes' to the listed item: the profile of tenant_1 is written by Eugene with the grower. | Eugene, 2026-12-15 |
| Q7 | Two answers. 'Yes' to the listed item: the search command only. In his own words: the agent sees alert cards only. | Eugene, 2026-12-15 |
| Q8 | In his own words: the Wageningen text as is; the licence check comes later. | Eugene, 2026-12-15 |
| Q9 | 'Yes' to the listed item: no operator free text. | Eugene, 2026-12-15 |
| Q10 | 'Yes' to the listed item: go for `KB-1` to `KB-4`. | Eugene, 2026-12-15 |

Owner of kb/: backend-engineer, until the agronomist agent exists. The orchestrator adds the row to CLAUDE.md (the architect cannot edit CLAUDE.md)

None of the other three consequence lines of the gate applies: Q5 chose an embedding API, no model of another
vector size was named, and Q10 is a yes.

What the architect made of the answers. Everything in this list is design, not Eugene's words:

- **Q1** became the review function of §15 and the tasks `KB-5`, `KB-5a`, `KB-6a`, `KB-6`. Until a reviewer
  signs, chunks stay `unreviewed` and are not shown to operators: that is the rule of §4.3, unchanged. The
  first hours recommended for a reviewer in §12 Q1 have nobody to spend them.
- **Q3 and Q4.** Q4 (where a site's crop and stage come from) has no answer in either group, and with Q3 it
  needs none in version 1: no stage list and no crop id is defined. `crop_climate` holds only statements that
  are true for greenhouse crops in general, with `crop` and `stage` empty. By §8 step 2 such chunks are
  returned for every site, and a chunk that someone later writes for one crop is returned for no site until a
  site's crop is known. Nothing in `KB-1` to `KB-4` changes for this.
- **Q5** names no provider and no model (§7). The limit "public text and enumerated alert fields only" is the
  recommendation of §12 Q5 and the rule of §7 ("What may be embedded"); it is the narrower use of the approval
  and is kept.
- **Q6, Q7 and Q9**, each read against its own question of §12. Q9 asks about operators' free-text verdict
  notes; they are not shown to the agent (§3: enumerated verdict fields only). Q6 allows the profile of
  tenant_1, written by Eugene with the grower; it is a `greenhouse_profile` chunk, fetched by key (§8 step 3).
  Q7 gives the agent the search command and alert cards, no raw data. The first version of this section put
  "no operator free text" under Q7 and therefore asked whether it forbids the profile; with that answer under
  Q9, where the list has it, the question does not arise (§17 item 6, closed). No task of this plan ingests a
  profile.
- **Q8 sets aside the recommendation of §12 Q8** ("never `verbatim` unless the licence clearly allows
  commercial reuse"). Q8 is not one of the five items confirmed with 'Yes', so no other answer contradicts it.
  The field `licence_status`, the ban on customer-facing use of unchecked chunks and the reminder are the
  controls of §16 and §17 item 1. The architect cannot give legal advice and has not read the licence.

## 14. Risks and limits

- **No reviewer, no product.** The plan can build and measure, and then stops at §4.3 until a person signs
  chunks. This is intended.
- **The KB may add nothing measurable** (§10 limits). Then the gate says so, at the cost of four tasks and the
  seed content.
- **A wrong chunk is worse than no chunk**: the agent will cite it with confidence. The controls are the
  source, the review bound to the text, and M5. None of them proves a chunk right.
- **A stale database.** Files merged but not ingested leave the old chunks live. Ingest prints what differs;
  nothing enforces a run.
- **Citations show provenance, not truth.** The validator checks that a cited chunk was retrieved, not that it
  supports the sentence.
- **Vector size and provider facts are from memory** (§0, §7). A wrong size costs one edit before `KB-1` runs
  and a migration after it.
- **Filter strictness.** An unknown stage hides every stage-specific rule (§8 step 2). That is safe and may
  leave `crop_climate` unused until the stage is known (Q4).
- **`detector` values are only pattern-checked.** A typo in a playbook's detector id makes it unfindable; the
  seed-content task gets a test against the detector ids in use.
- **Per-site files outside the repository have no history.** The profile of a house can be lost with a laptop.
  Acceptable for one site; a product path (an API with identity) is a later decision.

Added 2026-12-15:

- **Text of unknown licence is in the system.** Until the check of §17 item 1, the Wageningen chunks are held
  on Eugene's decision. The controls of §16 keep them from customers; they do not make holding or processing
  them lawful if the licence forbids it. If the check fails, the chunks are rewritten or retired, and every
  review of them is lost with the text.
- **Signatures made on the page exist only in the database.** A table rebuilt from the files alone comes back
  with every chunk at its file state. The record in `kb_chunk_reviews` survives as long as the database backup
  does (§15.4).
- **The reviewer is identified by the web session's email, passed by the BFF.** The API cannot verify it; it
  trusts the holder of the `kb_review` key, as it trusts the BFF for the tenant today (§15.5). A leaked review
  key can sign in any name.

## 15. D11: the review function (added 2026-12-15, tasks `KB-5`, `KB-5a`, `KB-6a`, `KB-6`)

### 15.1 What was read for it

`src/api/auth.py` (all): credentials have a caller type (`web` or `integration`), a tenant set and free-form
`scopes`; `require_scope` (`:179-216`) returns a `CallerIdentity` of key id and name, and `ADMIN_SCOPE`
(`:167`) is its one user, in `src/api/routes/drift_watch.py:519`, `:542`, with the audit as a log line
(`:487-499`). `src/config.py:966-1027` (by Grep): `scopes` is read from `API_CREDENTIALS_JSON` as a list of
strings, so a new scope needs no change in `src/config.py`. `src/api/routes/review_queue.py` (all) as the shape
of a tenant-checked route; `src/api/main.py:452-453` for the router list. In `web/`: `AGENTS.md`, `auth.ts`,
`proxy.ts`, `lib/auth/db.ts`, `lib/auth/routeAuthDecision.ts` (all), `lib/auth/schema.sql:55-84`,
`app/api/bff/[...path]/route.ts`, `app/api/bff/_lib/forwardToUpstream.ts`, `_lib/uploadRouteHandler.ts` (all),
`features/shell/nav.ts`, `app/feedback/page.tsx`, and the file lists of `app/`, `features/feedback/`,
`components/ui/`, `test/e2e/`.

Three facts decide the design:

1. **The API knows a credential, not a person.** The web app signs a person in by email and maps the email to
   one tenant (`auth.ts:32-38`, `schema.sql:64-68`). The BFF then calls the API with one key for everybody
   (`forwardToUpstream.ts:14`, `:38`) and stamps the tenant (`proxy.ts:96-101`). No role exists anywhere.
2. **The generic BFF route forwards any path** under `/api/bff/` with that one key
   (`[...path]/route.ts:64-73`). If that key carried the review scope, every signed-in operator of every
   tenant could call the review API.
3. **End-to-end tests mock every BFF call and have no auth database** (`AGENTS.md`, `playwright.config.ts:27-32`
   by Grep). A page that asks the database for a role while rendering cannot be tested there.

### 15.2 Decisions

| Question | Options | Choice and why |
|---|---|---|
| Where is a decision stored | (a) in the file, by a pull request; (b) in the row plus an append-only table; (c) written back into the file by the API | **(b).** A reviewer who does not use git is the case Eugene described. (a) stays possible (§4.3) and is not what a page can do. (c) needs the API to write to the repository, which it cannot and should not. Cost of (b): the files no longer hold the whole truth (§15.4) |
| What a decision is bound to | (a) `content_hash`; (b) the file hash of `KB-2`; (c) a new per-chunk `text_hash` | **(c).** `content_hash` includes the licence and review keys, so the licence check of §17 item 1 would undo every review. The file hash covers several chunks; the page signs one. `text_hash` covers what the reviewer judges: collection, title, body, source, language, crop, stage, detector, sensor_type, version. Cost: one more column and one more function (`KB-1`, `KB-2` amended) |
| How the binding is enforced | (a) the page sends the hash it showed and the server compares in the `UPDATE`; (b) the server signs whatever is current | **(a).** With (b) a chunk re-ingested between reading and clicking would be signed unread. The update is conditional on `text_hash`, so it is one atomic statement; a mismatch is a 409 and nothing is written |
| Who may decide | (a) anyone signed in; (b) a credential scope only; (c) a scope on a separate key, plus a reviewer list in the web app | **(c).** (a) lets a tenant's operator sign shared guidance for every tenant. (b) alone fails on fact 2 above. With (c) the general key never has the scope, so the API refuses a review call that arrives through the generic route, and the dedicated route checks the person |
| Who is recorded | (a) a name typed into the form (the `operator_id` pattern of `RQ-3`); (b) the session's email, set by the BFF | **(b).** A signature somebody typed is not a signature. The email is already the sign-in identity. Cost: an email address is stored in `kb_chunk_reviews`; it never leaves the database and is shown only on the review page |
| Reject | (a) delete; (b) status `rejected` with a required note | **(b).** The row stays so that the record reads. The note is the reviewer's reason; it is never part of a chunk, never embedded and never returned by the search |
| Does approving need a checked licence | (a) yes; (b) no, two separate gates | **(b).** The reviewer judges agronomy, someone else reads the licence, and the order is not known. An operator sees a chunk only when both are done (§16) |

### 15.3 API contract (task `KB-5`; the page is built against this)

All routes: prefix `/api/kb/review`, credential scope `kb_review` (403 without it), `tenant_id` required and
checked with `enforce_tenant_access` like every tenant route, never cached.

| Route | Input | Result |
|---|---|---|
| `GET /chunks` | `tenant_id`; optional `status` (`unreviewed`, `reviewed`, `rejected`), `collection`, `licence_status`, `stale_only`, `limit` (default 50, at most 200), `offset` | `{items: [summary], total}`. Ordered by collection, then chunk id. Retired chunks are left out |
| `GET /chunks/{id}` | `tenant_id` | `{chunk, history: [event]}`; 404 when the row does not exist **or belongs to another tenant** |
| `POST /chunks/{id}/decision` | body `{tenant_id, decision: approve or reject, text_hash, note}`; header `X-Reviewer-Id` | `{chunk, event}`. 400 without the header; 422 for a reject without a note; 404 as above; 409 with `detail.reason` one of `text_changed`, `retired`, `not_reviewable` |

- `summary`: `id`, `chunk_id`, `scope` (`shared` or `site`), `greenhouse_id`, `collection`, `title`, `source`,
  `licence`, `licence_status`, `text_origin`, `language`, `crop`, `stage`, `detector`, `sensor_type`, `version`,
  `review_status`, `reviewed_by`, `review_date`, `stale_review`, `text_hash`, `updated_at`.
- `chunk`: the summary plus `body`. Never the embedding.
- `event`: `action` (`approve`, `reject`, `ingest_reset`), `previous_status`, `new_status`, `reviewer_id`,
  `text_hash`, `note`, `created_at`.

**Tenant rules.** A caller acting for tenant T sees and decides shared chunks and the chunks of T, of every
greenhouse of T. A chunk of another tenant does not exist for it (404, not 403, so that ids cannot be probed).
Shared chunks are guidance for every tenant, so the reviewer role must be held by a person Eugene trusts with
that, whichever tenant the person signs in under. `operator_verdicts` chunks are not listed and cannot be
decided (`not_reviewable`): their source is the operator's own verdict (§3).

**The record.** `kb_chunk_reviews` gets one row per decision and is never updated or deleted by any code:
which row, its `chunk_id`, scope and version, the `text_hash` decided on, the action, the status before and
after, `reviewer_id`, the key id and name of the credential, the note, the time. The chunk row gets
`review_status`, `reviewed_by`, `review_date`, `reviewed_text_hash` and `stale_review = false` in the same
transaction. `content_hash` is not touched, so the next ingest of an unchanged file leaves the row alone.

### 15.4 A decision and a later ingest

| Case at ingest | Result |
|---|---|
| File unchanged | Row untouched (`KB-2`, unchanged hash). The decision stays |
| File changed, `text_hash` the same (a licence check, `text_origin`) and the row has a `reviewed_text_hash` equal to it | The row is rewritten from the file **except** the review columns. The decision stays |
| File changed and `text_hash` differs, and the row has a `reviewed_text_hash` | The file's state applies. When that state is `unreviewed`, `stale_review` is set. One record `ingest_reset` with `reviewer_id` `ingest`. The chunk has to be read again |
| Row never decided on the page (`reviewed_text_hash` null) | As `KB-2` builds it: the file's keys decide |

So a decision made on the page holds for exactly the text it was made on, and a file that signs itself in its
front matter cannot keep a page decision alive for a new text; it can replace it, through a pull request that
Eugene merges and with a record of the reset. Until content with a file signature exists, the rule for authors
is: chunks under `kb/` are written with `review_status: unreviewed`. A check that refuses anything else is
planned with the seed content.

Review state made on the page is not in the files. It is in the same database and the same backup as
everything else; a rebuild from files alone loses it and keeps the record table only if that table is kept.
An export of decisions into front matter lines is possible later and is not planned.

### 15.5 The gate in the web app (task `KB-6a`)

- A table `auth.kb_reviewers (email)` beside `auth.user_tenants`, filled out of band by Eugene, as tenants are.
- A dedicated route `app/api/bff/kb/review/[...path]`. It resolves the session, answers 401 without one, 503
  when `KB_REVIEW_API_KEY` is not set, 403 when the email is not in the table, and only then forwards, with
  that key (a credential that carries the scope `kb_review`), the session's tenant, and `X-Reviewer-Id` set to
  the session's email. It builds its headers from nothing, so a browser cannot send its own reviewer id. It
  never falls back to the general `API_KEY`.
- The role is looked up on every call and is not put into the session token: review calls are few, and a role
  removed from the table stops working at once instead of at the next token refresh.
- The page itself asks nothing of the database while rendering (fact 3 of §15.1). A person without the role
  can open the URL and sees one sentence; the list call answers 403. No chunk text reaches that browser.
- No sidebar entry in version 1: `nav.ts` is one static list for everybody, and an entry would send every
  operator to a page that refuses them. The reviewer gets the URL `/kb-review`.
- **Added 2026-12-15 by ADR-070 (task `KB-6r`, the review notes of `KB-6`):** a path segment is forwarded only
  when it is letters, digits, `_` and `-`; the generic route refuses a path that resolves to `/api/kb/review`
  or below; a failed reviewer lookup is logged by error name and code only; the reviewer email is matched
  trimmed and lowercased on both sides.

| Option | For | Against | Choice |
|---|---|---|---|
| Reviewer list in the web app and a separate key with the scope (chosen) | Two independent checks; the general key cannot review; removal is immediate | One more key and one more table to provision by hand | **yes** |
| Scope on the general BFF key, role checked in the web app only | One key | A mistake in one web route opens signing to every operator of every tenant | no |
| A role claim in the session token | No lookup per call | A removed role keeps working until the token is renewed | no |
| A reviewer credential used directly against the API, no page | No web work | Eugene asked for a UI | no |

### 15.6 The page (task `KB-6`)

A list on the left or top, one chunk open at a time. Filters for status (default `unreviewed`), collection and
licence status, kept in the URL like every other filter of the app. The open chunk shows its text, source,
licence and licence status, where it applies (crop, stage, detector, quantity), version, the current review
state, and the earlier decisions. A chunk with an unchecked licence carries a visible mark that says so and
that it is not for customer use; a chunk with `stale_review` says that its text changed after a review.
Approve and Reject are two-step actions (the convention of `web/AGENTS.md` for committing actions); Reject
needs a reason. The page sends the `text_hash` it displayed; on `text_changed` it says that the text changed
and loads the chunk again without deciding anything.

## 16. D12: licence status (added 2026-12-15)

**Eugene's decision (§13 Q8): the Wageningen text is used as is, and its licence is checked later.** The
architect has not read the licence and cannot say whether this use is allowed. What the design does is make
the state visible and keep such text away from customers until someone has checked.

- **Field.** `licence_status`: `unchecked` or `checked`, required in every file, stored per chunk (`KB-1`,
  `KB-2`). A chunk taken from the Wageningen book as is has `text_origin: verbatim`, `licence: unknown`,
  `licence_status: unchecked`. The format refuses `checked` together with `licence: unknown`. The older rule
  stays: `verbatim` with `cited-only` is an error, because `cited-only` says that we know of no right to copy.
- **"Customer-facing use" means** any use whose result a tenant's user can see or receive: a label or an
  explanation shown beside an alert, an F1 or F2 pack, a page, an export, a message, and any API response
  other than the review routes of §15.3.
- **Enforced in two places, both in `KB-3`.** The search returns only `licence_status = 'checked'` unless the
  caller passes `include_unchecked_licence=True` (§8 step 1). The citation validator turns an answer that
  cites an unchecked chunk into `cannot_tell` (§9.1 rule 3a). Only the offline evaluation of §10 sets the
  switch, and its report counts the unchecked chunks it cited (`KB-4`).
- **Not customer-facing, and allowed while unchecked:** ingest; the offline evaluation on Eugene's Mac; the
  review page, for people in `auth.kb_reviewers`. **Giving the reviewer role to a customer's user would make
  the review page customer-facing; it is not to be done while any chunk is `unchecked`.** Nothing in code
  enforces that sentence: the role list is filled by hand.
- **What still leaves the system while unchecked:** the text goes to the embedding provider at ingest (Q5:
  "public text") and to Anthropic in the evaluation's agent runs. Neither is customer-facing. Both are copies
  made by us of a text whose licence we have not read.
- **Two gates, not one.** `reviewed` and `checked` are independent, and an operator can be shown a chunk only
  when it is both.
- **After the check.** The person who read the licence writes the source, the licence, the date and their
  name into `kb/SOURCES.md` and sets `licence` and `licence_status: checked` in the files. `text_hash` does
  not change, so decisions made on the review page stay (§15.4). If the licence does not allow the use, the
  chunks are rewritten in our own words (`text_origin: paraphrase`, a new text, a new review) or removed.

| Option | For | Against | Choice |
|---|---|---|---|
| A separate `licence_status`, gated in search and validator (chosen) | The state of every chunk is a column; one default keeps unchecked text from customers; the review is not undone by the check | A second switch beside `include_unreviewed` | **yes** |
| Reuse `review_status`: unchecked text simply stays `unreviewed` | No new field | A reviewer's signature would release text whose licence nobody read; the two questions have different people and different answers | no |
| A licence value only (`licence: unknown`), no status | One field | "We read it and it is CC-BY" and "the file says CC-BY" look the same | no |
| Paraphrase everything now (the recommendation of §12 Q8) | No licence question for verbatim copies | Not what Eugene decided | no |

## 17. Open to-dos (reminders; none is a task yet)

| # | To-do | Who | Blocks |
|---|---|---|---|
| 1 | **Licence check of the Wageningen book "Greenhouse Horticulture"** (and of every other source with `licence_status: unchecked`): read the licence, record it in `kb/SOURCES.md`, set the files to `checked` or rewrite or remove the chunks (§16). Eugene's words of 2026-12-15: check the licence later. Since ADR-069 (same day): no text of the book is copied; the check now covers every external source the seed content cites (ADR-069 §4 items 1 and 2) | Eugene, or a person he names | **Any customer-facing use of those chunks.** Also to be done before the reviewer role is given to anyone outside Grovsen |
| 2 | Add the row for `kb/` (backend-engineer, until the agronomist agent exists) to the ownership table of `CLAUDE.md` | orchestrator | Any task that writes under `kb/` |
| 3 | Before the review page is used: create an API credential with the scope `kb_review`, set `KB_REVIEW_API_KEY` on the web service, apply the `auth.kb_reviewers` statement of `schema.sql`, add the reviewer's email. A runbook entry for this (devops-lead, `docs/runbooks/`). Two rules for that entry (ADR-070 D4, D5): the email is stored lowercase and without spaces around it; **the general web credential (`API_KEY`) must never carry the scope `kb_review`**, to be checked at every change of `API_CREDENTIALS_JSON` | Eugene; architect plans the runbook task with the first deploy | Use of the page. Until then it answers 503 or 403 |
| 4 | Closed 2026-12-15 by ADR-068 (task `KB-7`): Voyage AI, Eugene, 17:10 Lisbon. Still open there: the provider's page was not read by the architect (no web tool), so the model name and the API shape are from memory until a person or the first real run confirms them (ADR-068 §5 items 1 and 2) | Eugene or the orchestrator | Real retrieval; the evaluation run |
| 5 | Closed 2026-12-15 by ADR-069 (task `KB-8`): 30 to 60 crop-agnostic chunks in our own words; no source text on disk is needed because none is copied | — | The evaluation run |
| 6 | Closed 2026-12-15. It asked whether "no operator free text" forbids a site's profile text. That answer belongs to Q9 (verdict notes), and Q6 is confirmed: the profile of tenant_1 is written by Eugene with the grower (§13) | — | nothing |
| 7 | Find a reviewer | Eugene | Anything an operator sees (§4.3) |
| 8 | When the agronomist agent's tools are decided (§12 Q7): the tenant and greenhouse given to the search come from the alert, never from model output. The search command isolates against the tenant its caller names and cannot check that name (ADR-067 D7) | the thread that defines the agent; architect when it is wired | Wiring the agent to the search |
