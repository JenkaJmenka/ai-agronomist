# ADR-066: Agronomist knowledge base for retrieval (RAG): collections, chunk format, pgvector hosting, ingest, retrieval with citations, and an A/B keep-gate

- Status: **Proposed (design only). Nothing is built until gate `KB-G0`** records Eugene's answers to §12.
- Date: 2026-12-15
- Deciders: Eugene (the answers of §12, every merge, the keep-gate of §10); architect (design, tasks); an
  agronomist reviewer, **not yet named** (the content of the knowledge base, §4.3)
- Number: ADR-065 is taken by the humidity plan (pull request 308, per the goal brief; that file is not in this
  checkout and was not read). This file is ADR-066.
- Related: ADR-018 (LLM layer: gateway, egress guard, one data processor, §4.3; grounding, §5.3; features F1,
  F2, F4, §9), ADR-040 (operator verdicts, `episode_verdicts`), ADR-041 (F2), ADR-056 (F1 explains site-detector
  alerts), ADR-061 §11 (the 136 false humidity episodes), ADR-064 (the relation catalogue, UNVERIFIED; §14
  outcome and §14.11 options), ADR-047 D5 (what a committed result may hold), `CLAUDE.md` (file ownership,
  single replica)
- Tasks: `KB-G0`, `KB-1`, `KB-2`, `KB-3`, `KB-4` in `.agents/tasks.json`. All new, all `todo`. No existing task
  is changed.
- **Nothing in this plan changes an alert, a detector, a switch, the F1 or F2 prompt, or anything an operator
  sees.** The knowledge base (KB) is a store, an ingest command, a search function and an offline evaluation.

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
| `licence` | yes | the licence of the **source**: `own`, an SPDX id such as `CC-BY-4.0`, or `cited-only` | `cited-only` means: no reuse right known, so `text_origin` must not be `verbatim` |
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
| `crop`, `stage`, `detector`, `sensor_type` | String(64), null | null = any |
| `version` | Integer, not null | |
| `review_status` | String(16), not null | check: one of the three values; check: `reviewed` needs `reviewed_by` and `review_date` |
| `reviewed_by`, `review_date`, `stale_review` | String(255) null, Date null, Boolean not null | |
| `content_hash` | String(64), not null | SHA-256 over the body and the metadata that affect meaning |
| `embedding` | `Vector(1024)` on PostgreSQL, JSON elsewhere, **null allowed** | null for per-site chunks (§6.4) and before the first embedding |
| `embedding_model` | String(128), null | the embedder id that produced the vector |
| `source_path` | String(512), null | repository path of the file, for shared chunks |
| `retired_at` | DateTime(tz), null | set when the chunk left its file; the row stays so that an old citation still resolves |
| `created_at`, `updated_at` | DateTime(tz), not null | |

Indexes: unique `(scope_key, chunk_id)`; `(collection, detector)`; `(tenant_id, greenhouse_id)`. No vector
index (§5.3).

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
   `review_status = 'reviewed'` unless `include_unreviewed`; never `rejected`.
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
   `distance` (null for step 3) and the text. The set of returned ids is the **retrieved set** of this call.

The limits 4, 12, 5 and 6 are typed defaults and arguments of the function. No distance cut-off in version 1:
a cut-off chosen without data would be a guess, and the evaluation reports the distances (§10).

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
| M3 | Arm `kb`: answers turned into `cannot_tell` by the validator, per reason; cited chunks per collection; how many cited chunks were `unreviewed` |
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

Not planned, each for a stated reason; the architect plans them in a pass after `KB-G0`:

| Work | Why not now |
|---|---|
| Seed content under `kb/` | No owner row (§6.1), no reviewer (§12 Q1), no first crop (Q3), no cleared source (Q8) |
| The real embedder (provider class or local model), its settings, the runbook, the CI step `ingest --check kb/` | The provider is not chosen (Q5); the spec differs completely between options A and B |
| The agronomist agent's prompt and its wiring to the search command | The agent file belongs to another thread and to the orchestrator's path `.claude/agents/` |
| The evaluation run on the Mac | Needs content, the embedder and the agent |
| The `operator_verdicts` sync, the feedback queue, any API route or page | After the keep-gate |
| F1 and F2 use | After the keep-gate (§9.3). F4: paused |

## 12. Questions for Eugene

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

Empty until the gate. `KB-G0` replaces this line with one row per question of §12.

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
