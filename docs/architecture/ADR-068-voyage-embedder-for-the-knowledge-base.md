# ADR-068: Voyage AI is the embedding provider of the knowledge base: the embedder, its settings, its own egress check and its handoff document (task `KB-7`)

- Status: Accepted for build (2026-12-15). **Design only: this ADR changes no code.**
- Date: 2026-12-15
- Deciders: Eugene (the provider: 2026-12-15 17:10 Lisbon, his words: 'Ok Voyage it will be'; the key goes on
  the Railway API service as `VOYAGE_API_KEY` and never into the repository or a chat); architect (everything
  else below)
- Follows: ADR-066 §7 (D6: embedder behind an interface, option A, vector size 1024, what may be embedded),
  §6.4 (per-site chunks carry no vector), §17 item 4 (closed by this ADR); ADR-018 §4.2, §4.3 (data policy,
  egress guard, a second data processor needs an ADR and Eugene's approval); ADR-020 (error hygiene).
- Tasks: `KB-7` (backend-engineer). The seed content is ADR-069 and task `KB-8`.
- **Number.** 067 is the highest ADR in this checkout, so this is 068 and the seed-content ADR is 069.
  `origin/main` was not listed (the architect has no shell). Before the pull request the orchestrator runs
  `git fetch origin && git ls-tree --name-only origin/main docs/architecture/ | grep -E 'ADR-06[89]'`; it must
  print nothing, otherwise the two files take the next free numbers.

## 0. What was read, what was not, and one thing the brief asked for that could not be done

Read on 2026-12-15 in the main checkout: `CLAUDE.md`; `.agents/rules/common.md`, `lessons.md`, `progress.md`,
`README.md`; ADR-066 (all), ADR-067 (all), ADR-018 §4.1 to §4.3; `src/api/services/kb/embedder.py`,
`ingest.py`, `retrieve.py`, `search.py`, `chunk_format.py` (all); `src/api/services/llm/guard.py`,
`settings.py` (all); `tests/api/kb/test_embedder.py` (all) and the file list of `tests/api/kb/`;
`docs/runbooks/llm-gateway.md` (all); `requirements.txt` (by Grep: `httpx>=0.25` at `:52`, `respx` at `:72`,
`anthropic==0.125.0` at `:33`, no Voyage package); `.gitignore` (by Grep: `docs/handoff/**` is tracked,
`:96-97`); `scripts/agents/dispatch.sh:88-148`; the tasks `KB-G0` to `KB-3r` in `.agents/tasks.json`.

Not run: any command, test or git command. `origin/main` was not read.

**Not done: the web check of the Voyage API.** The goal asked the architect to confirm the current API shape
and the name of the current 1024-dimension model by web search. This session has no web tool (the agent file
gives Read, Write, Edit, Glob, Grep). **Every statement in §1 about Voyage is from the architect's memory and
unverified.** The design is built so that a wrong memory fails loudly and costs one variable or one small
edit, never a migration (§2 D2), and two people-steps close the gap (§5 items 1 and 2).

## 1. What the architect believes about the Voyage API (from memory, unverified)

| Fact | Believed value | If it is wrong |
|---|---|---|
| Endpoint | `POST https://api.voyageai.com/v1/embeddings` | Every call fails; one constant changes |
| Authentication | header `Authorization: Bearer <key>` | HTTP 401 on the first call |
| Request body | JSON: `input` (a string or a list of strings), `model`, `input_type` (`query`, `document` or null), `truncation` (boolean), `output_dimension` (integer) | HTTP 400 on the first call |
| Response body | `{"object": "list", "data": [{"object": "embedding", "embedding": [...], "index": 0}, ...], "model": "...", "usage": {"total_tokens": n}}` | The embedder raises on a shape it does not know (D5); nothing is stored |
| A general-purpose model with 1024 dimensions | `voyage-3.5`: default 1024, also 256, 512 and 2048 through `output_dimension`. A newer generation (`voyage-4`, `voyage-4-large`, `voyage-4-lite`) may be the current one on 2026-12-15 and, as remembered, also defaults to 1024 | A model name that does not exist is HTTP 400 on the first call; a model without 1024 fails the length check (D5). The name is an environment variable |
| Vectors | unit length, so cosine distance is meaningful | Cosine distance does not need unit length; no effect |
| Limits per request | at most 1000 texts and a token total in the order of 10^5 | The batch size of D4 is far below both as remembered |

## 2. Decisions

### D1. Voyage AI is the second data processor, within the limit ADR-066 §7 already set

ADR-018 §4.3 asks for an ADR and Eugene's approval before a second processor. ADR-066 §13 Q5 holds the
approval for "a hosted embedding API, for public text and enumerated alert fields only"; Eugene named the
provider on 2026-12-15 at 17:10. This ADR is the record. The limit does not move:

- **Sent at ingest:** the title and body of shared chunks (`ingest.py:136-137`), which are text from
  `kb/` in the public repository's own words.
- **Sent at search:** the one line `render_query_text` builds from a `KbQuery` (`retrieve.py:36-39`, `:69-83`):
  the fixed template and enumerated or pattern-checked codes.
- **Never sent:** a per-site chunk (profile, operator verdict), a channel key, a vendor header, a value, a
  tenant or greenhouse id, operator text, an alert card. Alert cards go to Anthropic only (ADR-066 §10).

### D2. Model: an environment variable with the default `voyage-3.5`; 1024 is asked for explicitly

- `KB_VOYAGE_MODEL`, default `voyage-3.5`.
- Every request carries `output_dimension: 1024` (`KB_EMBEDDING_DIM`, `src/db/models.py`), and the embedder
  checks that every returned vector has exactly that length. So the vector size never depends on a model's
  default, and a model that cannot give 1024 fails on the first call instead of writing rows of another size.
- The stored `embedding_model` is `voyage:<model name>`. Search compares only rows of the same value
  (ADR-066 §7), and ingest re-embeds every shared row when the configured model differs (`ingest.py:309-314`).
  So changing the model later is: set the variable, run ingest. No migration.

| Option | For | Against | Choice |
|---|---|---|---|
| Default `voyage-3.5`, overridable (chosen) | The model the architect is surest exists with 1024; the override costs nothing | May not be the newest generation on 2026-12-15 (unverified, §0) | **yes** |
| Default `voyage-4` | Possibly the current generation | The architect is less sure of the name; a wrong default fails every first run | no; Eugene sets the variable if he wants it |
| No default: the variable is required | Nothing unverified in code | The goal asks for a default; one more variable to forget | no |
| Rely on the model's default dimension | One field less in the request | A later model with another default writes nothing useful and fails only at the length check | no |

A corpus of 30 to 60 chunks is one request to re-embed, so the cost of a wrong first choice is small.

### D3. Plain `httpx`, no provider package

| Option | For | Against | Choice |
|---|---|---|---|
| `httpx` directly (chosen) | Already a dependency (`requirements.txt:52`); no new pin; the transport can be replaced in tests (`httpx.MockTransport`), so no test touches the network; retries, logging and error text are ours | We own the request and response shape (about one screen of code) | **yes** |
| The `voyageai` Python package | The provider keeps the shape current | A new pinned dependency with its own retry and logging behaviour to audit for key and text leaks; the `anthropic` pin (`requirements.txt:30-33`) shows what a provider package can cost | no |

`requirements*.txt` is not changed by `KB-7`.

### D4. Settings: five variables, read in the knowledge-base package

A new module `src/api/services/kb/settings.py` (not `src/config.py`, which is ml-engineer's; the pattern of
`src/api/services/llm/settings.py`). Empty counts as unset.

| Variable | Default | Allowed | Meaning |
|---|---|---|---|
| `VOYAGE_API_KEY` | unset | non-empty | Secret. Without it `get_embedder('voyage')` raises a configuration error that names the variable. Never logged, never in a `repr` |
| `KB_VOYAGE_MODEL` | `voyage-3.5` | 1 to 100 characters of `[A-Za-z0-9._-]` | Model name (D2) |
| `KB_VOYAGE_TIMEOUT_SECONDS` | `30.0` | above 0, at most 120 | Timeout of one HTTP request |
| `KB_VOYAGE_MAX_RETRIES` | `2` | 0 to 5 | Retries after the first attempt, for a timeout, a connection error, HTTP 429 and HTTP 5xx only |
| `KB_VOYAGE_BATCH_SIZE` | `64` | 1 to 128 | Texts per request at ingest |

- A value outside its range, or one that is not a number, is a configuration error that names the variable
  and never prints another variable's value.
- 64: a chunk is at most 2257 characters (D6), so a batch is far below the per-request limits of §1 as
  remembered, and the whole seed corpus (at most 60 chunks, ADR-069) is one request. That matters if the
  account has a low request-rate limit.
- 30 s and 2 retries are operational values typed here, as `LLM_TIMEOUT_SECONDS` and `LLM_MAX_RETRIES` were;
  no latency of the provider was measured.
- **Added on 2026-12-15 by ADR-071 A1 (review note S-1):** whitespace around `VOYAGE_API_KEY` is removed, a
  blank value counts as unset, and a key with any character outside printable ASCII without spaces is a
  configuration error that names the variable only.
- **The endpoint is a constant in code, not a variable.** A configurable base URL would be a way to send
  chunk text and the key to any host by changing one variable.
- **Which service.** Ingest and search are commands (`python -m src.api.services.kb.ingest`, `.search`), run
  in the environment of the API service, where Eugene sets the key. Nothing in the API process or the worker
  calls the embedder in this plan.

### D5. The embedder

A new module `src/api/services/kb/voyage.py` with `VoyageEmbedder`, which satisfies the `Embedder` protocol
(`embedder.py:26-33`) without changing it. `get_embedder('voyage')` builds it from the environment through a
lazy import; `hash-test` stays as it is.

- `embed_documents(texts)`: batches of `KB_VOYAGE_BATCH_SIZE` in input order, `input_type: "document"`;
  an empty list makes no request. `embed_query(text)`: one request, `input_type: "query"`.
- Every request: `model`, `input` as a list, `input_type`, `output_dimension: 1024`, `truncation: false` (a
  text too long for the model is an error, not a silently shortened vector).
- The answer is checked before anything is returned: HTTP 200; `data` holds exactly one item per text; the
  items are ordered by their `index`; each `embedding` has 1024 finite numbers. Anything else raises and no
  vector of the call is returned. Ingest is one transaction and rolls back on an error
  (`ingest.py:342-344`), so a failed batch stores nothing.
- Retries with a growing pause (1 s, 2 s, ...; the pause function is injectable for tests): timeout,
  connection error, 429, 5xx. Never 400, 401, 403 or any other 4xx. **Added on 2026-12-15 by ADR-071 A5
  (review note C-4):** a `Retry-After` header given in seconds lengthens the pause, up to 60 s; no jitter.
  ADR-071 A4 (note C-3) makes the embedder a context manager.
- **Synchronous.** The protocol is synchronous and both callers are commands. `ingest_directory` and
  `retrieve` are `async` and call the embedder inline (`ingest.py:329`, `retrieve.py:194`), so a call blocks
  the event loop for its duration. That is harmless in a command and **not acceptable inside the API
  process**: before any route or worker calls `retrieve`, the architect plans an async path. Recorded here
  so that the first product caller does not inherit it unseen.
- No cache of query vectors (ADR-066 §6.4: nothing cached per process in version 1).

### D6. Egress: no entry in the LLM guard; the embedder gets its own check at its own door

**How the LLM guard works (read: `guard.py`, ADR-018 §4.3).** It is not a list of hosts. It is a content check
inside `LlmGateway.complete`, before any provider call, on one serialised evidence pack: the pack's class must
be one of three registered types (`PACK_TYPES`, `guard.py:25`), every JSON key must be a field of that type,
and the text must hold no real tenant or greenhouse id of the request, no email and no long numeric array.
There is no host allowlist anywhere in `src/` (Grep for `allowlist`, `allowed_hosts`, `egress`).

**So Voyage needs no allowlist entry there, and gets none.** The embedder does not go through `LlmGateway`,
and a "KB pack" in `PACK_TYPES` would be wrong twice: the guard's rules are about evidence packs, and ADR-066
§7 already decided that a query is kept safe by its type (`KbQuery`), not by the pack guard (`guard.py:23-25`).
`src/api/services/llm/` is not touched by `KB-7`.

**What ADR-018 §4.3 does require is its principle: one choke point in front of the provider class.** Today the
two limits of D1 are kept by the callers only (`ingest.py:304-308` skips per-site chunks; `retrieve.py:194`
embeds only the rendered query). A second processor with no check of its own would rest on every future
caller remembering that. So `VoyageEmbedder` checks every text itself, before any request, in a new module
`src/api/services/kb/egress.py`:

| Rule | Applies to | Refuses |
|---|---|---|
| `query_shape` | `embed_query` | A text that is not exactly the fixed template of `retrieve.py:36-39` filled with allowed values: codes of `CODE_PATTERN` up to 64 characters, a `QUANTITIES` value, `day`/`night`, `winter`/`summer`, or `unknown`. Free text, an extra word, a number, another separator |
| `empty` | both | An empty or whitespace-only text |
| `too_long` | `embed_documents` | A text longer than a chunk can be: `MAX_TITLE_CHARS + 2 + MAX_CHUNK_CHARS` = 2257 characters (`chunk_format.py:26-27`, `ingest.py:137`). A file, a card or a series pasted in by a future caller is longer |
| `email` | both | An email-shaped string (the rule of `guard.py:27`, with its own pattern; no import of a private name) |

- A violation raises before any request; **no text of the call is sent**, also not the texts that would pass.
  The error names the rule and never the text.
- **What the check cannot see**, stated plainly: a short per-site text passed to `embed_documents` looks like a
  chunk. That limit stays structural: only `ingest_directory` embeds documents, and it never does for a
  per-site run. `KB-7` adds a test that runs a per-site ingest with the Voyage embedder on a recording
  transport and sees zero requests. A tenant id shaped like a code passes `query_shape`; `KbQuery` has no id
  field, and ADR-066 §17 item 8 keeps model output away from the arguments.
- The template is imported from `retrieve.py`, not copied, so the two cannot drift. `retrieve.py` imports only
  the protocol from `embedder.py`, and `voyage.py` is imported lazily, so there is no import cycle.

| Option | For | Against | Choice |
|---|---|---|---|
| A small check inside the Voyage embedder (chosen) | The limit of D1 holds for every caller, present and future; four rules, no configuration | A second guard module beside the LLM one | **yes** |
| Callers only, as today | Nothing to build | The approval is for "public text and enumerated fields only", and nothing at the provider's door would enforce it | no |
| Send embedder input through `check_egress` | One guard | Its rules need a registered pack type and JSON keys; a chunk body is prose and fails `not_json` | no |

### D7. The key and the logs

- The key is read from the environment when the embedder is built, kept in one private attribute, sent only
  as the `Authorization` header, and appears in no log line, no error text and no `repr` (the settings object
  and the embedder both hide it).
- Errors are built from fixed words, the HTTP status and the rule or check that failed. **Never the response
  body** (a provider's error text can echo the input or part of the key), never a header, never an input text.
  They are raised outside the `except` block, so that no chained `httpx` exception (which holds the request
  and its headers) travels with them: the form of ADR-020 §2.1, used in `guard.py:149-156`.
- A new error class `KbEmbedderError`, a subclass of `KbConfigError` (`embedder.py:22`). Reason: both commands
  already turn `KbConfigError` into one clean line and an exit code (`ingest.py:426-428`,
  `search.py:113-115`), so neither command file changes and no traceback is printed for an outage. Cost: an
  outage is reported under a class whose parent is named "config"; the message says what happened.
- One INFO line per HTTP attempt group, on the logger `kb.embedder`:
  `kb embed provider=voyage model=<model> input_type=<document|query> texts=<n> total_tokens=<n or None> latency_ms=<n> outcome=<ok|class or rule>`.
  Counts only. The provider's own bill stays the authority on cost.

### D8. The operations document is `docs/handoff/kb-embedder.md`

| Option | For | Against | Choice |
|---|---|---|---|
| `docs/handoff/kb-embedder.md` (chosen) | `docs/handoff/` is backend-engineer's row, so `KB-7` has one owner; tracked by `.gitignore:96-97` | Operators look in `docs/runbooks/` first | **yes** |
| A new `docs/runbooks/kb-embedder.md` | Beside `llm-gateway.md` | The row is devops-lead's; `CLAUDE.md` lets another agent add its own area's runbook, but a task that needs that sentence to justify its scope is one a hook or a reviewer can read the other way | no |
| A section in `docs/runbooks/llm-gateway.md` | One place for "what leaves the system" | The embedder is not the LLM gateway, and the file is devops-lead's | no |

Content: the five variables with defaults and the service; what is sent and what never is (D1); the first
run (`ingest --check`, `--dry-run`, then the real run) and what each failure looks like; key rotation; changing
the model; the log line; the single-replica rule. It states no way of running a command on Railway that
`docs/deployment/railway.md` does not document: if none is documented, it says so.

**Left stale by this plan:** `docs/runbooks/llm-gateway.md:13-20` says Anthropic is the only data processor.
After `KB-7` deploys that is true for customer evidence and false as a general sentence. One line that points
to the handoff document is devops-lead's to add (§5 item 4).

## 3. What `KB-7` changes, and what it does not

- New: `settings.py`, `egress.py`, `voyage.py` in `src/api/services/kb/`; three test files; the handoff
  document. Changed: `embedder.py` (the name `voyage` in `get_embedder`, the error class, the docstring) and
  one assertion of `tests/api/kb/test_embedder.py` whose message text goes stale.
- Not changed: the protocol, `ingest.py`, `retrieve.py`, `search.py`, `citations.py`, `review.py`, the table,
  any migration, any route, `src/api/services/llm/`, `src/config.py`, `requirements*.txt`, anything an
  operator sees.
- Tests use a fake HTTP transport only. No test needs the key or the network.

## 4. Risks and limits

- **The API shape is from memory** (§0, §1). The tests of `KB-7` pin the embedder against the architect's
  belief, not against Voyage. They cannot show that the real service agrees; the first real run does (§5).
- **A provider outage at search time** makes the search command fail with exit 2 and one line. The agronomist
  agent then has no retrieved set; by ADR-066 §9.1 that can only end in `cannot_tell`. Nothing falls back to
  `hash-test`: its vectors are never compared with Voyage rows (`embedding_model` differs).
- **The seed text reaches Voyage while its licences are unchecked** (ADR-066 §16, "what still leaves the
  system"). ADR-069 removes the worst case: no source text is copied.
- **Voyage's own terms** (retention, training on inputs) were not read. The text sent is public or ours, and
  the query holds codes; Eugene reads the terms when he creates the key (§5 item 3).
- **A blocked event loop** if someone calls `retrieve` from the API process (D5).

## 5. Open, for people (none is a task)

| # | To-do | Who | When |
|---|---|---|---|
| 1 | Open Voyage's API reference and model list; compare with the seven rows of §1. If a row differs, the architect amends `KB-7` (before dispatch) or plans a fix (after) | Eugene or the orchestrator | Before `KB-7` is dispatched, if possible. `KB-7` STEP 0 also tries, and reports what it could read |
| 2 | First real run after the deploy: the steps of the handoff document. A failure there is the real check of §1 | Eugene | After `KB-7` and `KB-8` are on main and deployed |
| 3 | Create the key, read the provider's data terms, set `VOYAGE_API_KEY` on the Railway API service. Never in the repository, a ticket or a chat | Eugene | Before item 2 |
| 4 | One pointer line in `docs/runbooks/llm-gateway.md` §1 to `docs/handoff/kb-embedder.md` | devops-lead, when the orchestrator asks | After `KB-7` merges |
